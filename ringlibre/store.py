"""Read-only access to the SQLite database that open_oura's ``oura sync`` writes.

ring-libre never writes to that database. It opens it read-only, dates each
decoded event with :class:`RingClock`, and hands back plain Python objects.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .clock import ANCHOR_TAGS, TAG_RING_START, RingClock

# Tags the metric layer reads. Names follow open_oura's decoder table.
TAG_HRV = 0x5D            # hrv_event: 5-minute (hr_bpm, rmssd_ms) pairs
TAG_TEMP = 0x46           # temp_event: temps_c, first channel is skin temp
TAG_SLEEP_TEMP = 0x75     # sleep_temp_event: packed ~30 s temperature samples
TAG_BEDTIME = 0x76        # bedtime_period: start/end in ring deciseconds
TAG_SLEEP_PERIOD = 0x6A   # sleep_period_information_2: breath, average_hr
TAG_ACTIVITY = 0x50       # activity_information: MET levels
TAG_GREEN_IBI = 0x80      # green_ibi_quality_event: daytime beats
TAG_SPO2_R = 0x8B         # spo2_r_pi_event: raw R ratio, not yet a percentage

METRIC_TAGS = {
    TAG_HRV, TAG_TEMP, TAG_SLEEP_TEMP, TAG_BEDTIME, TAG_SLEEP_PERIOD,
    TAG_ACTIVITY, TAG_GREEN_IBI, TAG_SPO2_R,
}


@dataclass(frozen=True)
class Event:
    id: int
    tag: int
    name: str
    ring_ts: int
    segment: int
    unix: float
    data: dict


class RingStore:
    def __init__(self, path: str | os.PathLike) -> None:
        self.path = Path(path).expanduser()
        if not self.path.exists():
            raise FileNotFoundError(
                f"No ring database at {self.path}. Run `ringlibre sync` first."
            )
        self._cache_key: tuple | None = None
        self._cache: tuple[list[Event], RingClock] | None = None

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _source(self, conn: sqlite3.Connection) -> str:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='view' AND name='events_with_anchors'"
        ).fetchone()
        return "events_with_anchors" if row else "events"

    def events(self, tags: Iterable[int] | None = None) -> list[Event]:
        """All dated events, oldest capture first. Cached until the file changes."""
        stat = self.path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        if self._cache_key != key:
            self._cache = self._load()
            self._cache_key = key
        assert self._cache is not None
        evs = self._cache[0]
        if tags is None:
            return list(evs)
        wanted = set(tags)
        return [e for e in evs if e.tag in wanted]

    def all_dated(self) -> list[Event]:
        """Every event of every type that has a wall-clock time, uncached.

        Used by export and forget, which must cover all event types, not only
        the ones the metric layer reads. Clock anchors and boot records are
        not included: they hold no readings."""
        return self._load(all_tags=True)[0]

    def _load(self, all_tags: bool = False) -> tuple[list[Event], RingClock]:
        with self._connect() as conn:
            src = self._source(conn)
            if all_tags:
                rows = conn.execute(
                    f"SELECT id, tag, name, ring_timestamp, decoded_json FROM {src} "
                    f"ORDER BY captured_unix, id"
                ).fetchall()
            else:
                wanted = METRIC_TAGS | ANCHOR_TAGS | {TAG_RING_START}
                placeholders = ",".join("?" * len(wanted))
                rows = conn.execute(
                    f"SELECT id, tag, name, ring_timestamp, decoded_json FROM {src} "
                    f"WHERE tag IN ({placeholders}) ORDER BY captured_unix, id",
                    sorted(wanted),
                ).fetchall()

        clock = RingClock()
        pending: list[tuple[sqlite3.Row, int, dict]] = []
        for row in rows:
            tag = row["tag"]
            if tag == TAG_RING_START:
                clock.note_ring_start()
                continue
            data = _parse(row["decoded_json"])
            seg = clock.current_segment
            if tag in ANCHOR_TAGS:
                unix_time = data.get("unix_time")
                if isinstance(unix_time, (int, float)):
                    clock.add_anchor(seg, row["ring_timestamp"], float(unix_time))
                continue
            if data or all_tags:
                pending.append((row, seg, data))

        out: list[Event] = []
        for row, seg, data in pending:
            unix = clock.to_unix(seg, row["ring_timestamp"])
            if unix is None:
                continue
            out.append(Event(row["id"], row["tag"], row["name"],
                             row["ring_timestamp"], seg, unix, data))
        return out, clock

    def clock(self) -> RingClock:
        self.events()
        assert self._cache is not None
        return self._cache[1]

    def sync_status(self) -> dict:
        with self._connect() as conn:
            status: dict = {}
            try:
                row = conn.execute(
                    "SELECT serial, last_sync_unix FROM sync_state "
                    "ORDER BY last_sync_unix DESC LIMIT 1"
                ).fetchone()
                if row:
                    status["last_sync_unix"] = row["last_sync_unix"]
            except sqlite3.Error:
                pass
            try:
                row = conn.execute(
                    "SELECT firmware, api_version, product_code FROM device "
                    "ORDER BY updated_unix DESC LIMIT 1"
                ).fetchone()
                if row:
                    status["firmware"] = row["firmware"]
                    status["api_version"] = row["api_version"]
                    finish = ring5_finish(row["api_version"], row["product_code"])
                    if finish:
                        status["finish"] = finish
            except sqlite3.Error:
                pass
            status["event_count"] = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        return status


# Ring 5 colour codes, from open_oura's device.rs (product code byte 8).
RING5_FINISHES = {1: "Silver", 2: "Gold", 3: "Deep Rose", 4: "Black", 5: "Stealth", 6: "Brushed Silver"}


def ring5_finish(api_version: str | None, product_code: bytes | None) -> str | None:
    """The ring's finish as it reports it. Ring 5 only, matched by device API 2.1.x;
    other models return None rather than a guess."""
    if not api_version or not str(api_version).startswith("2.1") or not product_code:
        return None
    code = bytes(product_code)
    return RING5_FINISHES.get(code[8]) if len(code) >= 9 else None


def _parse(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        val = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}
