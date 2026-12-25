"""A plain-language morning readout, compared with your own recent baseline.

The readout only compares last night with your earlier nights. It never
invents a 0-100 score. An agent with MCP access can take the structured
version and write its own summary.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from .metrics import Night

BASELINE_NIGHTS = 14
MIN_BASELINE = 3


@dataclass
class Signal:
    metric: str
    value: float
    baseline: float
    change_pct: float | None
    direction: str          # "better", "worse" or "steady"

    def as_dict(self) -> dict:
        return self.__dict__.copy()


# For each metric: field name, label, unit, and whether a higher value is better.
_TRACKED = [
    ("hrv_avg_ms", "HRV", "ms", True),
    ("hr_lowest", "Lowest heart rate", "bpm", False),
    ("hr_avg", "Average sleeping heart rate", "bpm", False),
    ("breath_avg", "Breathing rate", "/min", None),
]


def build(nights: list[Night]) -> dict:
    if not nights:
        return {"day": None, "signals": [], "notes": ["No nights in the database yet."]}
    last = nights[-1]
    prior = nights[-1 - BASELINE_NIGHTS:-1]
    signals: list[Signal] = []
    notes: list[str] = []

    for field, _label, _unit, higher_better in _TRACKED:
        v = getattr(last, field)
        base_vals = [getattr(n, field) for n in prior if getattr(n, field) is not None]
        if v is None or len(base_vals) < MIN_BASELINE:
            continue
        base = statistics.median(base_vals)
        pct = None if base == 0 else round((v - base) / base * 100, 1)
        if pct is None or abs(pct) < 5 or higher_better is None:
            direction = "steady" if pct is None or abs(pct) < 5 else "changed"
        else:
            direction = "better" if (pct > 0) == higher_better else "worse"
        signals.append(Signal(field, v, round(base, 1), pct, direction))

    if last.temp_deviation_c is not None:
        dev = last.temp_deviation_c
        direction = "steady" if abs(dev) < 0.4 else "changed"
        signals.append(Signal("temp_deviation_c", dev, 0.0, None, direction))
        if dev >= 0.5:
            notes.append(
                "Skin temperature ran warm compared with your recent nights. "
                "This can follow late meals, alcohol, a warm room or getting sick."
            )

    if len(prior) < MIN_BASELINE:
        notes.append(
            f"Still building a baseline: {len(prior)} earlier night(s) on record, "
            f"comparisons start at {MIN_BASELINE}."
        )
    if last.window_source == "clock_window":
        notes.append("The ring didn't report a bedtime window, so 18:00 to 12:00 was used.")

    return {
        "day": last.day,
        "duration_h": last.duration_h,
        "signals": [s.as_dict() for s in signals],
        "notes": notes,
    }


def render(readout: dict) -> str:
    if readout["day"] is None:
        return readout["notes"][0]
    labels = {f: (lab, unit) for f, lab, unit, _ in _TRACKED}
    labels["temp_deviation_c"] = ("Skin temperature vs your median", "°C")
    lines = [f"Night ending {readout['day']}"]
    if readout.get("duration_h"):
        lines.append(f"In bed about {readout['duration_h']:.1f} h")
    for s in readout["signals"]:
        label, unit = labels[s["metric"]]
        if s["metric"] == "temp_deviation_c":
            lines.append(f"{label}: {s['value']:+.2f} {unit}")
            continue
        tail = ""
        if s["change_pct"] is not None:
            tail = f", {s['change_pct']:+.0f}% against your median of {s['baseline']:g}"
        lines.append(f"{label}: {s['value']:g} {unit}{tail} ({s['direction']})")
    lines.extend(readout["notes"])
    lines.append("Estimates from raw ring data. Not Oura's scores, not medical advice.")
    return "\n".join(lines)
