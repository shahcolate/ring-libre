"""Synthetic databases in open_oura's schema. No real ring data in the repo."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = "America/Los_Angeles"
SCHEMA = """
CREATE TABLE device (serial TEXT PRIMARY KEY, hardware_id TEXT, firmware TEXT,
  api_version TEXT, mac TEXT, updated_unix INTEGER NOT NULL, product_code BLOB);
CREATE TABLE sync_state (serial TEXT PRIMARY KEY, next_cursor INTEGER NOT NULL,
  last_sync_unix INTEGER NOT NULL);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, serial TEXT NOT NULL,
  tag INTEGER NOT NULL, name TEXT NOT NULL, ring_timestamp INTEGER NOT NULL,
  body BLOB NOT NULL, decoded_json TEXT, captured_unix INTEGER NOT NULL,
  UNIQUE(serial, tag, ring_timestamp, body));
CREATE TABLE phone_anchors (id INTEGER PRIMARY KEY AUTOINCREMENT, serial TEXT NOT NULL,
  ring_timestamp INTEGER NOT NULL, unix_time INTEGER NOT NULL, captured_unix INTEGER NOT NULL,
  UNIQUE(serial, ring_timestamp, unix_time));
CREATE VIEW events_with_anchors AS
SELECT id, serial, tag, name, ring_timestamp, body, decoded_json, captured_unix FROM events
UNION ALL
SELECT 4503599627370496 + id, serial, 66, 'time_sync', ring_timestamp, X'',
       '{"unix_time":' || unix_time || ',"source":"phone"}', captured_unix
FROM phone_anchors;
"""


class Builder:
    def __init__(self, path: Path, base: datetime) -> None:
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        self.base_unix = int(base.timestamp())
        self.offset_ds = 1000
        self.n = 0

    def ds(self, unix: float) -> int:
        return int((unix - self.base_unix) * 10) + self.offset_ds

    def add(self, tag: int, name: str, unix: float, data: dict | None, ring_ts: int | None = None):
        self.n += 1
        self.conn.execute(
            "INSERT INTO events (serial, tag, name, ring_timestamp, body, decoded_json, captured_unix) "
            "VALUES ('S1', ?, ?, ?, ?, ?, ?)",
            (tag, name, ring_ts if ring_ts is not None else self.ds(unix),
             self.n.to_bytes(4, "little"), json.dumps(data) if data is not None else None,
             1_800_000_000),
        )

    def close(self) -> None:
        self.conn.execute("INSERT INTO device VALUES ('S1','hw','2.2.14','2.1.0','',1800000000,NULL)")
        self.conn.execute("INSERT INTO sync_state VALUES ('S1', 0, 1800000000)")
        self.conn.commit()
        self.conn.close()


def build_week(path: Path, nights: int = 8, hrv_by_night=None) -> list[str]:
    """Nights ending 2026-12-11 .. 2026-12-(10+nights). Returns the wake days."""
    tz = ZoneInfo(TZ)
    base = datetime(2026, 12, 10, 12, 0, tzinfo=tz)
    b = Builder(path, base)
    b.add(0x42, "time_sync", base.timestamp(), {"unix_time": int(base.timestamp())},
          ring_ts=b.offset_ds)
    days = []
    for i in range(nights):
        bed = datetime(2026, 12, 10 + i, 23, 0, tzinfo=tz)
        wake = bed + timedelta(hours=7)
        days.append(wake.date().isoformat())
        rmssd = hrv_by_night[i] if hrv_by_night else 50 + i
        # one hrv_event per hour, 12 five-minute pairs each, ending on the hour
        t = bed + timedelta(hours=1)
        while t <= wake:
            b.add(0x5D, "hrv_event", t.timestamp(),
                  {"hr_bpm": [52] * 11 + [48], "rmssd_ms": [rmssd] * 12, "interval_min": 5})
            b.add(0x75, "sleep_temp_event", t.timestamp(), {"temps_c": [35.8 if i == nights - 1 else 35.0] * 7})
            b.add(0x6A, "sleep_period_information_2", t.timestamp(), {"breath": 14.0})
            t += timedelta(hours=1)
        b.add(0x76, "bedtime_period", wake.timestamp(),
              {"bedtime_start_ds": b.ds(bed.timestamp()), "bedtime_end_ds": b.ds(wake.timestamp()),
               "duration_hours": 7.0})
        noon = wake.replace(hour=13)
        b.add(0x50, "activity_information", noon.timestamp(), {"state": 1, "met": [1.2] * 50 + [4.0] * 10})
        b.add(0x80, "green_ibi_quality_event", noon.timestamp(),
              {"ibi_ms": [1000, 1000], "quality": [3, 3], "hr_bpm": [60, 60]})
    b.close()
    return days


def build_reboot(path: Path) -> None:
    """An anchored segment, then a reboot with no new anchor."""
    tz = ZoneInfo(TZ)
    base = datetime(2026, 12, 10, 12, 0, tzinfo=tz)
    b = Builder(path, base)
    b.add(0x42, "time_sync", base.timestamp(), {"unix_time": int(base.timestamp())}, ring_ts=1000)
    night = datetime(2026, 12, 11, 2, 0, tzinfo=tz).timestamp()
    b.add(0x5D, "hrv_event", night, {"hr_bpm": [50], "rmssd_ms": [60]})
    b.add(0x41, "ring_start", night, {"reason": 1})
    b.add(0x5D, "hrv_event", night, {"hr_bpm": [70], "rmssd_ms": [20]}, ring_ts=500)
    b.close()
