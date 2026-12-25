import json
from datetime import date, timedelta

import pytest

from ringlibre import compare, metrics, readout
from ringlibre.access import AccessDenied, Gate
from ringlibre.audit import AuditLog
from ringlibre.grants import Grant, GrantStore
from ringlibre.store import RingStore

from .fixtures import TZ, build_reboot, build_week


@pytest.fixture
def week(tmp_path):
    db = tmp_path / "ring.db"
    days = build_week(db)
    return RingStore(db), days


def test_nights_use_bedtime_window(week):
    store, days = week
    ns = metrics.nights(store, TZ)
    assert [n.day for n in ns] == days
    n = ns[0]
    assert n.window_source == "bedtime_period"
    assert n.duration_h == 7.0
    assert n.hr_lowest == 48
    assert n.hrv_avg_ms == 50
    assert n.breath_avg == 14.0
    # 7 hourly events x 12 samples, all inside 23:00-06:00
    assert n.hrv_samples == 7 * 12


def test_temperature_deviation_needs_baseline(week):
    store, _ = week
    ns = metrics.nights(store, TZ)
    assert ns[0].temp_deviation_c is None
    assert ns[-1].temp_deviation_c == pytest.approx(0.8)


def test_reboot_without_anchor_is_skipped(tmp_path):
    db = tmp_path / "r.db"
    build_reboot(db)
    ns = metrics.nights(RingStore(db), TZ)
    assert len(ns) == 1
    assert ns[0].hrv_avg_ms == 60  # the post-reboot 20 ms sample has no clock


def test_daily_activity(week):
    store, days = week
    ds = metrics.days(store, TZ)
    assert ds[0].active_minutes == 10
    assert ds[0].daytime_hr_median == 60


def test_readout_flags_warm_night(tmp_path):
    db = tmp_path / "ring.db"
    build_week(db, hrv_by_night=[50, 52, 49, 51, 50, 50, 51, 70])
    res = readout.build(metrics.nights(RingStore(db), TZ))
    hrv = next(s for s in res["signals"] if s["metric"] == "hrv_avg_ms")
    assert hrv["direction"] == "better"
    assert any("warm" in n for n in res["notes"])
    text = readout.render(res)
    assert "HRV: 70 ms" in text and "\u2014" not in text


def _gate(tmp_path, store, grant=None):
    gs = GrantStore(tmp_path / "grants.json")
    if grant:
        gs.set("claude", grant)
    log = AuditLog(tmp_path / "audit.jsonl")
    return Gate("claude", store, gs, log, TZ), log


def test_no_grant_denies_and_logs(tmp_path, week):
    store, _ = week
    gate, log = _gate(tmp_path, store)
    with pytest.raises(AccessDenied):
        gate.nights(7)
    assert log.tail()[-1]["decision"] == "denied"


def test_grant_filters_fields_and_clamps_days(tmp_path, week, monkeypatch):
    store, days = week
    gate, log = _gate(tmp_path, store, Grant(["hrv"], max_days=3))
    # pretend today is the last wake day so the fixture is "recent"
    import ringlibre.access as access
    last = date.fromisoformat(days[-1])

    class FakeDate(date):
        @classmethod
        def today(cls):
            return last
    monkeypatch.setattr(access, "date", FakeDate)

    rows = gate.nights(30)
    assert len(rows) == 3
    assert set(rows[0]) == {"day", "hrv_avg_ms", "hrv_max_ms", "hrv_samples"}
    entry = log.tail()[-1]
    assert entry["args"] == {"days": 3} and entry["rows"] == 3


def test_expired_grant(tmp_path, week):
    store, _ = week
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    gate, _ = _gate(tmp_path, store, Grant(["hrv"], expires=yesterday))
    with pytest.raises(AccessDenied, match="expired"):
        gate.nights()


def test_unknown_metric_rejected(tmp_path):
    with pytest.raises(ValueError):
        GrantStore(tmp_path / "g.json").set("x", Grant(["dreams"]))


def test_audit_chain_detects_edits(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    for i in range(5):
        log.record("claude", "nights", {"days": i}, "allowed", ["hrv"], i)
    assert log.verify()[0]
    lines = log.path.read_text().splitlines()
    tampered = json.loads(lines[2])
    tampered["rows"] = 999
    lines[2] = json.dumps(tampered, sort_keys=True)
    log.path.write_text("\n".join(lines) + "\n")
    ok, checked, msg = log.verify()
    assert not ok and checked == 2 and "Line 3" in msg


def test_compare_against_export(tmp_path, week):
    store, days = week
    csv_path = tmp_path / "sleep.csv"
    rows = ["day,average_hrv,lowest_heart_rate"]
    for i, d in enumerate(days):
        rows.append(f"{d},{50 + i + 2},{47}")
    csv_path.write_text("\n".join(rows) + "\n")
    res = compare.compare(metrics.nights(store, TZ), compare.load_export(csv_path))
    assert res["hrv_avg_ms"]["nights"] == len(days)
    assert res["hrv_avg_ms"]["bias"] == -2
    assert res["hrv_avg_ms"]["correlation"] == 1.0
    assert res["hr_lowest"]["bias"] == 1


def test_mcp_server_builds(tmp_path, week, monkeypatch):
    store, _ = week
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path))
    from ringlibre.config import Config
    from ringlibre.mcp_server import build_server
    server = build_server("claude", Config(db=str(store.path), tz=TZ))
    assert server is not None


def test_report_has_counts_not_readings(week):
    from ringlibre import diagnostics
    store, days = week
    rep = diagnostics.report(store, TZ)
    assert rep["nights_found"] == len(days)
    assert rep["field_coverage"]["hrv_avg_ms"] == f"{len(days)}/{len(days)}"
    text = diagnostics.render(rep) + str(rep)
    for leak in ["2026-12", "S1", "35.8", "48.0"]:
        assert leak not in text
