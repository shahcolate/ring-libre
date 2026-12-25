"""Shareable reports for testers. They hold counts and coverage, never readings.

``ringlibre report`` is what a tester pastes into a GitHub issue. It shows which
event types their ring sent, how many decoded and got a timestamp, and how
complete each nightly field is. Health values, dates, the serial number and
the MAC address stay out.
"""

from __future__ import annotations

import platform
from dataclasses import fields

from . import __version__, metrics
from .store import RingStore


def report(store: RingStore, tz: str | None = None) -> dict:
    status = store.sync_status()
    with store._connect() as conn:
        rows = conn.execute(
            "SELECT tag, name, COUNT(*) AS n, "
            "SUM(CASE WHEN decoded_json IS NULL THEN 0 ELSE 1 END) AS decoded "
            "FROM events GROUP BY tag, name ORDER BY n DESC"
        ).fetchall()
    raw_total = sum(r["n"] for r in rows)
    dated = len(store.events())

    nights = metrics.nights(store, tz)
    skip = {"day", "start_unix", "end_unix", "window_source", "hrv_samples"}
    coverage = {}
    for f in fields(metrics.Night):
        if f.name in skip:
            continue
        present = sum(1 for n in nights if getattr(n, f.name) is not None)
        coverage[f.name] = f"{present}/{len(nights)}"

    return {
        "ring_libre": __version__,
        "os": f"{platform.system()} {platform.release()}",
        "firmware": status.get("firmware"),
        "api_version": status.get("api_version"),
        "events_stored": raw_total,
        "metric_events_dated": dated,
        "event_types": [
            {"tag": f"0x{r['tag']:02x}", "name": r["name"], "count": r["n"],
             "decoded": r["decoded"]}
            for r in rows
        ],
        "nights_found": len(nights),
        "nights_with_bedtime_window": sum(1 for n in nights if n.window_source == "bedtime_period"),
        "field_coverage": coverage,
    }


def render(rep: dict) -> str:
    lines = [
        "### ring-libre tester report",
        f"- ring-libre {rep['ring_libre']} on {rep['os']}",
        f"- firmware {rep['firmware']}, API {rep['api_version']}",
        f"- {rep['events_stored']} events stored, {rep['metric_events_dated']} metric events dated",
        f"- {rep['nights_found']} nights found, {rep['nights_with_bedtime_window']} with a ring bedtime window",
        "",
        "| tag | name | count | decoded |",
        "| --- | --- | --- | --- |",
    ]
    for e in rep["event_types"]:
        lines.append(f"| {e['tag']} | {e['name']} | {e['count']} | {e['decoded']} |")
    lines += ["", "| nightly field | nights with a value |", "| --- | --- |"]
    for k, v in rep["field_coverage"].items():
        lines.append(f"| {k} | {v} |")
    lines.append("")
    lines.append("_Counts only. No readings, dates, serial or MAC._")
    return "\n".join(lines)


def accuracy_summary(results: dict) -> str:
    """The compare output as a markdown table, for testers who opt in."""
    if not results:
        return "_No overlapping nights with the export._"
    lines = ["| metric | nights | mean abs diff | bias | r |", "| --- | --- | --- | --- | --- |"]
    for f, r in results.items():
        corr = "-" if r["correlation"] is None else f"{r['correlation']:.2f}"
        lines.append(f"| {f} | {r['nights']} | {r['mean_abs_diff']} | {r['bias']} | {corr} |")
    return "\n".join(lines)

