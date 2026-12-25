"""Nightly and daily summaries built from dated ring events.

Everything here is an estimate built from the ring's own streams. None of it
reproduces Oura's proprietary Readiness, Sleep or Activity scores, and the
numbers are not fit for medical decisions. Use ``ringlibre compare`` against
your official Oura export to see how close they land for you.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

from .store import (
    TAG_ACTIVITY, TAG_BEDTIME, TAG_GREEN_IBI, TAG_HRV, TAG_SLEEP_PERIOD,
    TAG_SLEEP_TEMP, TAG_SPO2_R, TAG_TEMP, Event, RingStore,
)

HRV_INTERVAL_S = 300
SLEEP_TEMP_INTERVAL_S = 30
MET_BIN_S = 60            # activity_information bins are about one minute
ACTIVE_MET = 3.0
NIGHT_START_HOUR = 18     # a night runs 18:00 to 12:00 and is named for the wake day
NIGHT_END_HOUR = 12


def resolve_tz(name: str | None) -> tzinfo | None:
    return ZoneInfo(name) if name else None


def local_dt(unix: float, tz: tzinfo | None) -> datetime:
    return datetime.fromtimestamp(unix, tz) if tz else datetime.fromtimestamp(unix).astimezone()


def wake_day(unix: float, tz: tzinfo | None) -> date | None:
    dt = local_dt(unix, tz)
    if dt.hour >= NIGHT_START_HOUR:
        return dt.date() + timedelta(days=1)
    if dt.hour < NIGHT_END_HOUR:
        return dt.date()
    return None


@dataclass
class Night:
    day: str
    window_source: str                 # "bedtime_period" or "clock_window"
    start_unix: float | None
    end_unix: float | None
    duration_h: float | None
    hr_avg: float | None
    hr_lowest: float | None
    hrv_avg_ms: float | None
    hrv_max_ms: float | None
    skin_temp_c: float | None
    temp_deviation_c: float | None
    breath_avg: float | None
    spo2_r_median: float | None
    hrv_samples: int

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Day:
    day: str
    met_avg: float | None
    active_minutes: int | None
    daytime_hr_median: float | None
    daytime_beats: int

    def as_dict(self) -> dict:
        return asdict(self)


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def _mean(xs: list[float]) -> float | None:
    return statistics.fmean(xs) if xs else None


def _median(xs: list[float]) -> float | None:
    return statistics.median(xs) if xs else None


def _backfill(ev: Event, values: list, step_s: float) -> list[tuple[float, object]]:
    """Samples in a packed event end at the event time, oldest first."""
    n = len(values)
    return [(ev.unix - (n - 1 - i) * step_s, v) for i, v in enumerate(values)]


def _bedtimes(store: RingStore, tz: tzinfo | None) -> dict[date, tuple[float, float]]:
    """Longest ring-reported bedtime period per wake day."""
    clock = store.clock()
    best: dict[date, tuple[float, float]] = {}
    for ev in store.events([TAG_BEDTIME]):
        s_ds, e_ds = ev.data.get("bedtime_start_ds"), ev.data.get("bedtime_end_ds")
        if not isinstance(s_ds, int) or not isinstance(e_ds, int) or e_ds <= s_ds:
            continue
        s, e = clock.to_unix(ev.segment, s_ds), clock.to_unix(ev.segment, e_ds)
        if s is None or e is None:
            continue
        d = wake_day(e, tz) or wake_day(s, tz)
        if d is None:
            continue
        if d not in best or (e - s) > (best[d][1] - best[d][0]):
            best[d] = (s, e)
    return best


def nights(store: RingStore, tz_name: str | None = None) -> list[Night]:
    tz = resolve_tz(tz_name)
    bed = _bedtimes(store, tz)

    hr: dict[date, list[tuple[float, float]]] = defaultdict(list)
    rmssd: dict[date, list[tuple[float, float]]] = defaultdict(list)
    temp: dict[date, list[tuple[float, float]]] = defaultdict(list)
    breath: dict[date, list[tuple[float, float]]] = defaultdict(list)
    spo2: dict[date, list[tuple[float, float]]] = defaultdict(list)

    def put(bucket, t: float, v) -> None:
        if not isinstance(v, (int, float)):
            return
        d = wake_day(t, tz)
        if d is not None:
            bucket[d].append((t, float(v)))

    for ev in store.events([TAG_HRV]):
        for t, v in _backfill(ev, ev.data.get("hr_bpm") or [], HRV_INTERVAL_S):
            if isinstance(v, (int, float)) and 25 <= v <= 200:
                put(hr, t, v)
        for t, v in _backfill(ev, ev.data.get("rmssd_ms") or [], HRV_INTERVAL_S):
            if isinstance(v, (int, float)) and 0 < v < 255:
                put(rmssd, t, v)

    for ev in store.events([TAG_SLEEP_TEMP]):
        for t, v in _backfill(ev, ev.data.get("temps_c") or [], SLEEP_TEMP_INTERVAL_S):
            if isinstance(v, (int, float)) and 25 <= v <= 42:
                put(temp, t, v)
    if not temp:
        for ev in store.events([TAG_TEMP]):
            temps = ev.data.get("temps_c") or []
            if temps and isinstance(temps[0], (int, float)) and 25 <= temps[0] <= 42:
                put(temp, ev.unix, temps[0])

    for ev in store.events([TAG_SLEEP_PERIOD]):
        b = ev.data.get("breath")
        if isinstance(b, (int, float)) and 4 <= b <= 40:
            put(breath, ev.unix, b)

    for ev in store.events([TAG_SPO2_R]):
        r = ev.data.get("r")
        if isinstance(r, (int, float)) and 0.2 < r < 2.0:
            put(spo2, ev.unix, r)

    days = sorted(set(hr) | set(rmssd) | set(temp) | set(bed))
    out: list[Night] = []
    for d in days:
        window = bed.get(d)

        def clip(samples: list[tuple[float, float]]) -> list[float]:
            if window is None:
                return [v for _, v in samples]
            s, e = window
            return [v for t, v in samples if s <= t <= e]

        hr_v, hrv_v = clip(hr.get(d, [])), clip(rmssd.get(d, []))
        tmp_v, br_v, sp_v = clip(temp.get(d, [])), clip(breath.get(d, [])), clip(spo2.get(d, []))
        if not hr_v and not hrv_v and window is None:
            continue
        out.append(Night(
            day=d.isoformat(),
            window_source="bedtime_period" if window else "clock_window",
            start_unix=window[0] if window else None,
            end_unix=window[1] if window else None,
            duration_h=_r((window[1] - window[0]) / 3600, 2) if window else None,
            hr_avg=_r(_mean(hr_v)),
            hr_lowest=_r(min(hr_v)) if hr_v else None,
            hrv_avg_ms=_r(_mean(hrv_v)),
            hrv_max_ms=_r(max(hrv_v)) if hrv_v else None,
            skin_temp_c=_r(_median(tmp_v), 2),
            temp_deviation_c=None,
            breath_avg=_r(_mean(br_v)),
            spo2_r_median=_r(_median(sp_v), 3),
            hrv_samples=len(hrv_v),
        ))

    # Temperature deviation against the median of up to 14 earlier nights.
    for i, n in enumerate(out):
        if n.skin_temp_c is None:
            continue
        prior = [p.skin_temp_c for p in out[max(0, i - 14):i] if p.skin_temp_c is not None]
        if len(prior) >= 3:
            n.temp_deviation_c = _r(n.skin_temp_c - statistics.median(prior), 2)
    return out


def days(store: RingStore, tz_name: str | None = None) -> list[Day]:
    tz = resolve_tz(tz_name)
    mets: dict[date, list[float]] = defaultdict(list)
    beats: dict[date, list[float]] = defaultdict(list)

    for ev in store.events([TAG_ACTIVITY]):
        for t, v in _backfill(ev, ev.data.get("met") or [], MET_BIN_S):
            if isinstance(v, (int, float)) and 0 <= v <= 30:
                mets[local_dt(t, tz).date()].append(float(v))

    for ev in store.events([TAG_GREEN_IBI]):
        dt = local_dt(ev.unix, tz)
        if not 8 <= dt.hour < 22:
            continue
        for v in ev.data.get("hr_bpm") or []:
            if isinstance(v, (int, float)) and 30 <= v <= 200:
                beats[dt.date()].append(float(v))

    out = []
    for d in sorted(set(mets) | set(beats)):
        m, b = mets.get(d, []), beats.get(d, [])
        out.append(Day(
            day=d.isoformat(),
            met_avg=_r(_mean(m), 2),
            active_minutes=sum(1 for v in m if v >= ACTIVE_MET) if m else None,
            daytime_hr_median=_r(_median(b)),
            daytime_beats=len(b),
        ))
    return out
