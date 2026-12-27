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


def test_forget_deletes_range_and_keeps_anchors(tmp_path, week, monkeypatch):
    import sqlite3
    from ringlibre import privacy
    from ringlibre.config import Config
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path))
    store, days = week
    cfg = Config(db=str(store.path), tz=TZ)
    before = len(metrics.nights(RingStore(store.path), TZ))
    # the night ending days[2] starts the evening before
    d = date.fromisoformat(days[2])
    n = privacy.forget(cfg, d - timedelta(days=1), d)
    assert n > 0
    after = metrics.nights(RingStore(store.path), TZ)
    assert days[2] not in [x.day for x in after] and len(after) < before
    conn = sqlite3.connect(store.path)
    assert conn.execute("SELECT COUNT(*) FROM events WHERE tag = 66").fetchone()[0] == 1
    assert AuditLog(tmp_path / "audit.jsonl").tail()[-1]["tool"] == "forget"


def test_export_round_trip_encrypted(tmp_path, week, monkeypatch):
    from ringlibre import privacy
    from ringlibre.config import Config
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path))
    store, days = week
    cfg = Config(db=str(store.path), tz=TZ)
    out = tmp_path / "x.rlx"
    res = privacy.export(cfg, out, "correct horse battery")
    blob = out.read_bytes()
    assert blob[:4] == b"RLX2" and b"hrv_event" not in blob
    doc = json.loads(privacy.decrypt(blob, "correct horse battery"))
    assert len(doc["nights"]) == len(days) and doc["events"]
    with pytest.raises(ValueError):
        privacy.decrypt(blob, "wrong passphrase!!")
    assert oct(out.stat().st_mode & 0o777) == "0o600"


def test_revoke_all_and_doctor(tmp_path, monkeypatch, week):
    from ringlibre import privacy
    from ringlibre.config import Config
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path))
    gs = GrantStore(tmp_path / "grants.json")
    gs.set("claude", Grant(["hrv"]))
    gs.set("cursor", Grant(["sleep"], expires="2030-01-01"))
    store, _ = week
    checks = {c.name: c for c in privacy.doctor(Config(db=str(store.path), key_file=str(tmp_path / "k"), tz=TZ))}
    assert checks["Agent grants expire"].ok is False
    assert checks["Sends nothing"].ok is True
    assert sorted(privacy.revoke_all()) == ["claude", "cursor"]
    assert gs.all() == {}


def test_ring5_finish_decoding():
    from ringlibre.store import ring5_finish
    assert ring5_finish("2.1.0", bytes([0] * 8 + [2])) == "Gold"
    assert ring5_finish("2.1.0", bytes([0] * 8 + [9])) is None
    assert ring5_finish("1.9.0", bytes([0] * 8 + [2])) is None
    assert ring5_finish("2.1.0", None) is None


def _nights(hrv, low=None, temp=None, breath=None):
    from ringlibre.metrics import Night
    out = []
    for i, h in enumerate(hrv):
        out.append(Night(day=f"2026-11-{i + 1:02d}", window_source="bedtime_period", start_unix=None,
                         end_unix=None, duration_h=7.0, hr_avg=52.0,
                         hr_lowest=(low[i] if low else 48.0), hrv_avg_ms=h, hrv_max_ms=h,
                         skin_temp_c=35.0, temp_deviation_c=(temp[i] if temp else 0.0),
                         breath_avg=(breath[i] if breath else 14.0), spo2_r_median=None, hrv_samples=80))
    return out


def test_signals_quiet_week_is_calm():
    from ringlibre import signals
    found = signals.detect(_nights([55, 57, 54, 56, 55, 58, 54, 56, 55, 57, 56, 54, 55, 57, 56]))
    assert [s.kind for s in found] == ["steady"]


def test_signals_hrv_drop_and_warm_streak():
    from ringlibre import signals
    hrv = [55, 57, 54, 56, 55, 58, 54, 56, 55, 57, 40, 39, 41, 38, 40]
    temp = [0.0] * 12 + [0.6, 0.7, 0.9]
    found = signals.detect(_nights(hrv, temp=temp))
    kinds = {s.kind: s for s in found}
    assert "hrv_low" in kinds and "temp_high" in kinds and "steady" not in kinds
    assert kinds["hrv_low"].level == "watch"
    assert "diagnos" not in " ".join(s.detail.lower() for s in found)


def test_signals_need_history():
    from ringlibre import signals
    assert signals.detect(_nights([50, 40, 30])) == []


def test_gate_filters_signals_by_grant(tmp_path, week):
    store, days = week
    gate, log = _gate(tmp_path, store, Grant(["temperature"], max_days=60))
    rows = gate.signals()
    assert all(r["metric"] == "temperature" for r in rows)
    assert log.tail()[-1]["tool"] == "signals"


def test_connect_json_app_keeps_other_servers(tmp_path, monkeypatch):
    from ringlibre import connect
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path / "home"))
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}))
    monkeypatch.setitem(connect.APPS, "claude-desktop",
                        connect.App("claude-desktop", "Claude Desktop", "json", str(cfg)))
    lines = connect.connect("claude-desktop", ["sleep", "hrv"], 30, None)
    data = json.loads(cfg.read_text())
    assert data["theme"] == "dark" and "other" in data["mcpServers"]
    assert data["mcpServers"]["ring-libre"]["args"] == ["mcp", "--client", "claude-desktop"]
    assert list(tmp_path.glob("claude_desktop_config.json.bak-*"))
    g = GrantStore(tmp_path / "home" / "grants.json").get("claude-desktop")
    assert g.metrics == ["sleep", "hrv"] and g.expires
    connect.disconnect("claude-desktop")
    assert "ring-libre" not in json.loads(cfg.read_text())["mcpServers"]
    assert GrantStore(tmp_path / "home" / "grants.json").get("claude-desktop") is None


def test_ask_sends_only_granted_data(tmp_path, week):
    from ringlibre import ask
    store, _ = week
    gs = GrantStore(tmp_path / "grants.json")
    gs.set("api-ollama", Grant(["sleep"], max_days=400))
    gate = Gate("api-ollama", store, gs, AuditLog(tmp_path / "audit.jsonl"), TZ)
    seen = {}
    def fake_post(url, body, headers):
        seen.update(url=url, body=body, headers=headers)
        return {"choices": [{"message": {"content": "ok"}}]}
    assert ask.ask("ollama", "how did I sleep?", gate, post=fake_post) == "ok"
    assert seen["url"].startswith("http://127.0.0.1")
    sent = seen["body"]["messages"][1]["content"]
    assert "duration_h" in sent and "hrv_avg_ms" not in sent and "hr_lowest" not in sent
    assert "authorization" not in seen["headers"]


def test_ask_needs_key_for_cloud(tmp_path, week, monkeypatch):
    from ringlibre import ask
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    store, _ = week
    gate, _ = _gate(tmp_path, store, Grant(["sleep"]))
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        ask.ask("anthropic", "hi", gate, post=lambda *a: {})


def test_serve_requires_token_and_allowed_origin(tmp_path, week, monkeypatch):
    import threading, urllib.request, urllib.error
    from ringlibre import serve
    from ringlibre.config import Config
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path))
    store, _ = week
    GrantStore(tmp_path / "grants.json").set("web", Grant(["sleep", "hrv"], max_days=400))
    srv = serve.make_server(Config(db=str(store.path), tz=TZ), 0, {"https://me.example"}, "tok")
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def get(headers):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/snapshot", headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, dict(r.headers), json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), json.loads(e.read())
    try:
        assert get({})[0] == 401
        assert get({"Authorization": "Bearer tok", "Origin": "https://evil.example"})[0] == 403
        code, headers, body = get({"Authorization": "Bearer tok", "Origin": "https://me.example"})
        assert code == 200 and headers["Access-Control-Allow-Origin"] == "https://me.example"
        assert body["nights"] and "hr_lowest" not in body["nights"][0]
        assert body["days"] is None
    finally:
        srv.shutdown()


def test_private_mode_serves_app_and_guards_data(tmp_path, week, monkeypatch):
    import threading, urllib.request, urllib.error
    from pathlib import Path as P
    from ringlibre import serve
    from ringlibre.config import Config
    monkeypatch.setenv("RING_LIBRE_HOME", str(tmp_path))
    store, _ = week
    web = P(__file__).resolve().parents[1] / "web"
    GrantStore(tmp_path / "grants.json").set("web", Grant(["sleep"], max_days=400))
    (tmp_path / "secret.txt").write_text("nope")
    srv = serve.make_server(Config(db=str(store.path), tz=TZ), 0, set(), "tok", web)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def get(path, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers or {})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()
    try:
        code, headers, body = get("/")
        assert code == 200 and b"ring-libre" in body
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert json.loads(get("/api/mode")[2]) == {"mode": "private"}
        assert get("/app.js")[0] == 200
        assert get("/../ringlibre/serve.py")[0] == 404
        assert get("/%2e%2e/pyproject.toml")[0] == 404
        assert get("/api/snapshot")[0] == 401
        code, _, body = get("/api/snapshot", {"Authorization": "Bearer tok"})
        assert code == 200 and json.loads(body)["nights"]
    finally:
        srv.shutdown()
