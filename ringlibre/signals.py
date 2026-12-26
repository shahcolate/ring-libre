"""Signals: patterns across recent nights, compared with your own baseline.

These are not diagnoses. Each one says what changed, for how long, and against
what, using only what the ring measures (HRV, heart rate, skin temperature and
breathing). There is nothing here about blood pressure or any condition: the
ring doesn't measure those, and guessing would be worse than silence.
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass

from .metrics import Night

BASELINE = 28          # nights of history the baseline is drawn from
MIN_BASELINE = 7       # no signals until there's this much history
LOOKBACK = 7           # signals look at the most recent week


@dataclass
class Signal:
    kind: str           # hrv_low | resting_hr_high | temp_high | breath_high | steady
    level: str          # calm | notice | watch
    title: str
    detail: str
    nights: int         # how many of the recent nights showed it
    metric: str         # the field it comes from, for grants

    def as_dict(self) -> dict:
        return asdict(self)


def _baseline(prior: list[Night], field: str) -> tuple[float, float] | None:
    vals = [getattr(n, field) for n in prior if getattr(n, field) is not None]
    if len(vals) < MIN_BASELINE:
        return None
    med = statistics.median(vals)
    mad = statistics.median([abs(v - med) for v in vals]) or 1e-9
    return med, mad


def _run_length(flags: list[bool]) -> int:
    """How many of the most recent nights in a row are flagged."""
    n = 0
    for f in reversed(flags):
        if not f:
            break
        n += 1
    return n


def detect(nights: list[Night]) -> list[Signal]:
    if len(nights) < MIN_BASELINE + 1:
        return []
    recent = nights[-LOOKBACK:]
    prior = nights[-LOOKBACK - BASELINE:-LOOKBACK] or nights[:-LOOKBACK]
    if len(prior) < MIN_BASELINE:
        prior = nights[:-1]
    out: list[Signal] = []

    b = _baseline(prior, "hrv_avg_ms")
    if b:
        med, mad = b
        flags = [n.hrv_avg_ms is not None and n.hrv_avg_ms < med - 1.5 * max(mad, med * 0.05) for n in recent]
        run, total = _run_length(flags), sum(flags)
        if run >= 3 or total >= 4:
            drop = round((1 - statistics.fmean(
                [n.hrv_avg_ms for n, f in zip(recent, flags) if f]) / med) * 100)
            out.append(Signal(
                "hrv_low", "watch" if run >= 4 or drop >= 25 else "notice",
                "HRV has been lower than usual",
                f"About {drop}% below your usual on {total} of the last {len(recent)} nights. "
                "Short sleep, alcohol, hard training or getting sick can all do this.",
                total, "hrv"))

    b = _baseline(prior, "hr_lowest")
    if b:
        med, mad = b
        flags = [n.hr_lowest is not None and n.hr_lowest > med + max(3.0, 2 * mad) for n in recent]
        run, total = _run_length(flags), sum(flags)
        if run >= 2 or total >= 3:
            up = round(statistics.fmean([n.hr_lowest for n, f in zip(recent, flags) if f]) - med)
            out.append(Signal(
                "resting_hr_high", "watch" if run >= 3 else "notice",
                "Resting heart rate is running high",
                f"Your lowest heart rate was about {up} bpm above usual on {total} of the last "
                f"{len(recent)} nights.",
                total, "heart_rate"))

    flags = [n.temp_deviation_c is not None and n.temp_deviation_c >= 0.5 for n in recent]
    run, total = _run_length(flags), sum(flags)
    if run >= 2:
        peak = max(n.temp_deviation_c for n, f in zip(recent, flags) if f)
        out.append(Signal(
            "temp_high", "watch" if run >= 3 or peak >= 1.0 else "notice",
            "Skin temperature has stayed warm",
            f"Up to {peak:+.1f} °C against your usual, {run} nights in a row. A warm room counts too.",
            run, "temperature"))

    b = _baseline(prior, "breath_avg")
    if b:
        med, mad = b
        flags = [n.breath_avg is not None and n.breath_avg > med + max(1.0, 2 * mad) for n in recent]
        total = sum(flags)
        if total >= 3:
            out.append(Signal(
                "breath_high", "notice",
                "Breathing rate is higher at night",
                f"Above your usual of about {med:.1f} a minute on {total} of the last {len(recent)} nights.",
                total, "breathing"))

    if not out:
        out.append(Signal(
            "steady", "calm", "Nothing out of your usual range",
            f"HRV, heart rate, temperature and breathing all sat near your baseline this week.",
            0, "hrv"))
    order = {"watch": 0, "notice": 1, "calm": 2}
    return sorted(out, key=lambda s: order[s.level])


def history(nights: list[Night], days: int = 30) -> list[dict]:
    """Signals that showed up over the last `days` nights and have since ended,
    newest first, each with the first and last day it was showing."""
    spans: dict[str, dict] = {}
    done: list[dict] = []
    start = max(MIN_BASELINE + 1, len(nights) - days)
    for end in range(start, len(nights) + 1):
        day = nights[end - 1].day
        found = {s.kind: s for s in detect(nights[:end]) if s.kind != "steady"}
        for kind in list(spans):
            if kind not in found:
                done.append(spans.pop(kind))
        for kind, s in found.items():
            if kind in spans:
                spans[kind]["to"] = day
                if s.level == "watch":
                    spans[kind].update(level="watch", title=s.title, detail=s.detail)
            else:
                spans[kind] = {**s.as_dict(), "from": day, "to": day}
    return sorted(done, key=lambda s: s["to"], reverse=True)
