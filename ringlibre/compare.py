"""Check ring-libre's numbers against your official Oura data export.

Request the export while your membership is active. Its exact layout can
change, so this reads any CSV or JSON with a date column, guesses the
matching columns by common names, and lets you override with
``--map ours=theirs``.
"""

from __future__ import annotations

import csv
import io
import json
import math
import statistics
import zipfile
from pathlib import Path

from .metrics import Night

DATE_KEYS = ["day", "date", "summary_date", "Date", "Day"]

# Our field -> candidate column names in an Oura export or API dump.
CANDIDATES: dict[str, list[str]] = {
    "hrv_avg_ms": ["average_hrv", "hrv", "Average HRV", "rmssd", "average_rmssd"],
    "hr_lowest": ["lowest_heart_rate", "Lowest Resting Heart Rate", "lowest_hr", "hr_lowest"],
    "hr_avg": ["average_heart_rate", "Average Resting Heart Rate", "hr_average"],
    "breath_avg": ["average_breath", "Respiratory Rate", "breath_average"],
    "duration_h": ["time_in_bed_h", "time_in_bed"],
}


def _records_from_json(data) -> list[dict]:
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        if isinstance(data.get("data"), list):
            return _records_from_json(data["data"])
        out: list[dict] = []
        for v in data.values():
            if isinstance(v, list):
                out.extend(_records_from_json(v))
        return out
    return []


def _records_from_text(name: str, text: str) -> list[dict]:
    if name.lower().endswith(".json"):
        return _records_from_json(json.loads(text))
    return list(csv.DictReader(io.StringIO(text)))


def load_export(path: str | Path) -> list[dict]:
    p = Path(path).expanduser()
    if p.suffix.lower() == ".zip":
        recs: list[dict] = []
        with zipfile.ZipFile(p) as z:
            for name in z.namelist():
                if name.lower().endswith((".csv", ".json")):
                    recs.extend(_records_from_text(name, z.read(name).decode("utf-8-sig")))
        return recs
    if p.is_dir():
        recs = []
        for f in sorted(p.rglob("*")):
            if f.suffix.lower() in (".csv", ".json"):
                recs.extend(_records_from_text(f.name, f.read_text(encoding="utf-8-sig")))
        return recs
    return _records_from_text(p.name, p.read_text(encoding="utf-8-sig"))


def _num(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _day(rec: dict) -> str | None:
    for k in DATE_KEYS:
        if rec.get(k):
            return str(rec[k])[:10]
    return None


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    try:
        return round(statistics.correlation(xs, ys), 3)
    except statistics.StatisticsError:
        return None


def compare(nights: list[Night], records: list[dict],
            mapping: dict[str, str] | None = None) -> dict:
    ours = {n.day: n for n in nights}
    results = {}
    for field, names in CANDIDATES.items():
        cols = [mapping[field]] if mapping and field in mapping else names
        theirs: dict[str, float] = {}
        used = None
        for rec in records:
            d = _day(rec)
            if not d:
                continue
            for c in cols:
                v = _num(rec.get(c))
                if v is not None:
                    theirs.setdefault(d, v)
                    used = used or c
                    break
        pairs = [(getattr(ours[d], field), v) for d, v in theirs.items()
                 if d in ours and getattr(ours[d], field) is not None]
        if not pairs:
            continue
        a, b = [p[0] for p in pairs], [p[1] for p in pairs]
        diffs = [x - y for x, y in pairs]
        results[field] = {
            "export_column": used,
            "nights": len(pairs),
            "mean_abs_diff": round(statistics.fmean(abs(d) for d in diffs), 2),
            "bias": round(statistics.fmean(diffs), 2),
            "correlation": _pearson(a, b),
        }
    return results


def render(results: dict) -> str:
    if not results:
        return ("No overlapping nights found. Check that the export covers nights you synced, "
                "or pass --map hrv_avg_ms=<column> to point at the right column.")
    lines = ["metric        nights  mean |diff|   bias    r     (export column)"]
    for f, r in results.items():
        corr = "-" if r["correlation"] is None else f"{r['correlation']:.2f}"
        lines.append(f"{f:<13} {r['nights']:>6}  {r['mean_abs_diff']:>10}  {r['bias']:>6}  "
                     f"{corr:>5}  ({r['export_column']})")
    lines.append("bias = ring-libre minus Oura. r near 1 means the two move together night to night.")
    return "\n".join(lines)
