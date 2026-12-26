"""ringlibre command line."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from . import compare as compare_mod
from . import metrics, readout
from .audit import AuditLog
from .config import Config, home
from .grants import CATEGORIES, Grant, GrantStore
from .store import RingStore

PLIST_LABEL = "ai.shahs.ringlibre.sync"


def _store(cfg: Config) -> RingStore:
    return RingStore(cfg.db)


def _print_rows(rows: list[dict], as_json: bool) -> None:
    if as_json or not rows:
        print(json.dumps(rows, indent=2))
        return
    cols = [c for c in rows[0] if any(r.get(c) is not None for r in rows)]
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    print("  ".join(c.ljust(widths[c]) for c in cols))
    for r in rows:
        print("  ".join(str("" if r.get(c) is None else r.get(c)).ljust(widths[c]) for c in cols))


def cmd_init(args, cfg: Config) -> int:
    if args.tz:
        cfg.tz = args.tz
    if args.oura_bin:
        cfg.oura_bin = args.oura_bin
    if args.ring_name:
        cfg.ring_name = args.ring_name
    path = cfg.save()
    print(f"Saved {path}")
    print(f"Database: {cfg.db}\nKey file: {cfg.key_file}\nRing name: {cfg.ring_name}")
    return 0


def cmd_sync(args, cfg: Config) -> int:
    binary = _oura_binary(cfg)
    if not binary:
        print(f"Can't find the open_oura binary ({cfg.oura_bin}). Run scripts/install.sh, "
              "or set it with `ringlibre init --oura-bin /path/to/oura`.", file=sys.stderr)
        return 2
    if not Path(cfg.key_file).expanduser().exists():
        print(f"No ring key at {cfg.key_file}. See 'Getting your ring key' in the README "
              "before syncing.", file=sys.stderr)
        return 2
    cmd = [binary, "--name", cfg.ring_name, "--key-file", str(Path(cfg.key_file).expanduser()),
           "--db", str(Path(cfg.db).expanduser()), "sync"]
    print("Running:", " ".join(cmd), file=sys.stderr)
    return subprocess.call(cmd)


def _oura_binary(cfg: Config) -> str | None:
    return shutil.which(cfg.oura_bin) or (cfg.oura_bin if Path(cfg.oura_bin).exists() else None)


def cmd_probe(args, cfg: Config) -> int:
    """Read-only check that works while the ring stays paired with the Oura app.

    Runs open_oura's `scan` and an unauthenticated `info`, which reads firmware
    and serial but no history. No key is passed, so nothing is installed,
    reset or synced. The scratch database keeps open_oura from picking up a
    key file sitting next to the real one.
    """
    binary = _oura_binary(cfg)
    if not binary:
        print("Can't find the open_oura binary. Run scripts/install.sh first.", file=sys.stderr)
        return 2
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        scratch = str(Path(tmp) / "probe.db")
        base = [binary, "--name", cfg.ring_name, "--db", scratch]
        print("Scanning. Turn your phone's Bluetooth off for a minute so the ring advertises.\n")
        rc = subprocess.call(base + ["scan"])
        if rc != 0:
            return rc
        print("\nReading device info without a key (firmware only, no history):\n")
        return subprocess.call(base + ["--key-file", "", "info"])


def cmd_report(args, cfg: Config) -> int:
    from . import diagnostics
    store = _store(cfg)
    rep = diagnostics.report(store, cfg.tz)
    if args.json:
        print(json.dumps(rep, indent=2))
        return 0
    print(diagnostics.render(rep))
    if args.accuracy:
        res = compare_mod.compare(metrics.nights(store, cfg.tz),
                                  compare_mod.load_export(args.accuracy))
        print("\n#### Accuracy against the Oura export\n")
        print(diagnostics.accuracy_summary(res))
    return 0


def cmd_doctor(args, cfg: Config) -> int:
    from . import privacy
    checks = privacy.doctor(cfg)
    print(privacy.render_doctor(checks))
    return 1 if any(c.ok is False for c in checks) else 0


def cmd_export(args, cfg: Config) -> int:
    from . import privacy
    passphrase = None
    if args.encrypt:
        import getpass
        passphrase = getpass.getpass("Passphrase for the export: ")
        if len(passphrase) < 10:
            print("Use a passphrase of at least 10 characters.", file=sys.stderr)
            return 2
        if getpass.getpass("Same passphrase again: ") != passphrase:
            print("The passphrases didn't match.", file=sys.stderr)
            return 2
    res = privacy.export(cfg, Path(args.out), passphrase)
    lock = "encrypted, " if res["encrypted"] else ""
    print(f"Wrote {res['path']} ({lock}{res['nights']} nights, {res['events']} events).")
    return 0


def cmd_decrypt(args, cfg: Config) -> int:
    from . import privacy
    import getpass
    try:
        raw = privacy.decrypt(Path(args.file).expanduser().read_bytes(), getpass.getpass("Passphrase: "))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    out = Path(args.out).expanduser()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    print(f"Wrote {out}")
    return 0


def cmd_forget(args, cfg: Config) -> int:
    from . import privacy
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end or args.start)
    n = privacy.forget(cfg, start, end, dry_run=True)
    if n == 0:
        print("Nothing stored in that range.")
        return 0
    if not args.yes:
        print(f"This permanently deletes {n} events from {start} to {end}. "
              "Run again with --yes to delete them.")
        return 1
    privacy.forget(cfg, start, end)
    print(f"Deleted {n} events from {start} to {end}. Back up or export first if you might want them.")
    return 0


def cmd_nights(args, cfg: Config) -> int:
    cutoff = (date.today() - timedelta(days=args.days - 1)).isoformat()
    rows = [n.as_dict() for n in metrics.nights(_store(cfg), cfg.tz) if n.day >= cutoff]
    if not args.json:
        for r in rows:
            r.pop("start_unix", None)
            r.pop("end_unix", None)
    _print_rows(rows, args.json)
    return 0


def cmd_activity(args, cfg: Config) -> int:
    cutoff = (date.today() - timedelta(days=args.days - 1)).isoformat()
    rows = [d.as_dict() for d in metrics.days(_store(cfg), cfg.tz) if d.day >= cutoff]
    _print_rows(rows, args.json)
    return 0


def cmd_readout(args, cfg: Config) -> int:
    res = readout.build(metrics.nights(_store(cfg), cfg.tz))
    print(json.dumps(res, indent=2) if args.json else readout.render(res))
    return 0


def cmd_connect(args, cfg: Config) -> int:
    from . import connect
    if args.app not in connect.APPS:
        print("Choose one of: " + ", ".join(connect.APPS), file=sys.stderr)
        return 2
    metrics_list = [m.strip() for m in (args.metrics or ",".join(connect.DEFAULT_METRICS)).split(",") if m.strip()]
    try:
        for line in connect.connect(args.app, metrics_list, args.days, args.expires, args.dry_run):
            print(line)
    except (ValueError, json.JSONDecodeError) as e:
        print(f"Couldn't update the app's settings: {e}", file=sys.stderr)
        return 2
    return 0


def cmd_disconnect(args, cfg: Config) -> int:
    from . import connect
    if args.app not in connect.APPS:
        print("Choose one of: " + ", ".join(connect.APPS), file=sys.stderr)
        return 2
    for line in connect.disconnect(args.app):
        print(line)
    return 0


def cmd_ask(args, cfg: Config) -> int:
    from . import ask
    from .access import AccessDenied, Gate
    client = f"api-{args.provider}"
    gate = Gate(client, _store(cfg), GrantStore(home() / "grants.json"), AuditLog(home() / "audit.jsonl"), cfg.tz)
    where = "on this Mac" if args.provider in ask.LOCAL else f"to {args.provider}"
    print(f"Sending only what {client} is granted, {where}.\n", file=sys.stderr)
    try:
        print(ask.ask(args.provider, " ".join(args.question), gate, args.model))
    except (ValueError, AccessDenied) as e:
        print(e, file=sys.stderr)
        return 2
    except OSError as e:
        print(f"Couldn't reach {args.provider}: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_serve(args, cfg: Config) -> int:
    from . import serve
    origins = set(args.allow_origin or [])
    if not origins:
        print("Add the address of your web app: --allow-origin https://your-site.netlify.app", file=sys.stderr)
        return 2
    token = serve.get_or_create_token(rotate=args.new_token)
    g = GrantStore(home() / "grants.json").get(serve.CLIENT)
    if g is None:
        print("The web app has no grant yet, so it will show nothing. Run, for example:\n"
              "  ringlibre grant web --metrics sleep,heart_rate,hrv,temperature,breathing,activity,device "
              "--days 60 --expires 2027-06-30", file=sys.stderr)
    srv = serve.make_server(cfg, args.port, origins, token)
    print(f"Serving on http://127.0.0.1:{args.port} for {', '.join(sorted(origins))}")
    print(f"Token (paste into the web app once): {token}")
    print(f"To reach it from your phone: tailscale serve --bg {args.port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_handback(args, cfg: Config) -> int:
    """Get ready to return the ring to the Oura app without losing anything."""
    from . import privacy
    print("1. Final sync, so nothing is left only on the ring.")
    rc = cmd_sync(args, cfg)
    if rc != 0:
        print("Sync didn't finish. Fix that before resetting: anything still on the ring would be lost.",
              file=sys.stderr)
        return rc
    out = Path(args.out).expanduser()
    print(f"\n2. Exporting everything to {out}.")
    passphrase = None
    if args.encrypt:
        import getpass
        passphrase = getpass.getpass("Passphrase for the export: ")
        if getpass.getpass("Same passphrase again: ") != passphrase:
            print("The passphrases didn't match.", file=sys.stderr)
            return 2
    res = privacy.export(cfg, out, passphrase)
    print(f"   {res['nights']} nights and {res['events']} events saved.")
    print(f"""
3. Reset the ring and set it up in the Oura app:
   - On the charger: follow Oura's factory reset steps, or run
     {cfg.oura_bin} --key-file {cfg.key_file} factory-reset --yes
   - Then open the Oura app and choose Set up a new ring, signed in to your usual account.

Your ring-libre history stays on this Mac and in {out}. Oura can't import it, so those
nights won't show in the Oura app. ring-libre can still show them, and Claude can still
read them if you've granted it.

To come back later: reset the ring again and pair with the same key file, so the
history stays with the same device:
   {cfg.oura_bin} --key-file {cfg.key_file} --name "" pair""")
    return 0


def cmd_signals(args, cfg: Config) -> int:
    from . import signals
    found = signals.detect(metrics.nights(_store(cfg), cfg.tz))
    if args.json:
        print(json.dumps([s.as_dict() for s in found], indent=2))
    elif not found:
        print(f"Not enough history yet. Signals start after {signals.MIN_BASELINE + 1} nights.")
    else:
        for s in found:
            print(f"[{s.level}] {s.title}\n  {s.detail}")
        print("Patterns compared with your own baseline. Not a diagnosis.")
    return 0


def cmd_compare(args, cfg: Config) -> int:
    mapping = {}
    for m in args.map or []:
        ours, _, theirs = m.partition("=")
        if not theirs:
            print(f"--map needs ours=theirs, got {m!r}", file=sys.stderr)
            return 2
        mapping[ours] = theirs
    res = compare_mod.compare(metrics.nights(_store(cfg), cfg.tz),
                              compare_mod.load_export(args.export), mapping)
    print(json.dumps(res, indent=2) if args.json else compare_mod.render(res))
    return 0


def cmd_grant(args, cfg: Config) -> int:
    metrics_list = [m.strip() for m in args.metrics.split(",") if m.strip()]
    store = GrantStore(home() / "grants.json")
    try:
        store.set(args.client, Grant(metrics_list, args.days, args.expires))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    print(f"{args.client} can read {', '.join(metrics_list)} for the last {args.days} days"
          + (f", until {args.expires}." if args.expires else "."))
    return 0


def cmd_revoke(args, cfg: Config) -> int:
    if args.all:
        from . import privacy
        names = privacy.revoke_all()
        print(f"Revoked {', '.join(names)}." if names else "No agent had access.")
        return 0
    if not args.client:
        print("Name a client, or use --all.", file=sys.stderr)
        return 2
    ok = GrantStore(home() / "grants.json").revoke(args.client)
    print(f"Revoked {args.client}." if ok else f"{args.client} had no grant.")
    return 0


def cmd_grants(args, cfg: Config) -> int:
    grants = GrantStore(home() / "grants.json").all()
    if not grants:
        print("No grants. Agents can't read anything yet.")
    for name, g in grants.items():
        state = "active" if g.is_active() else "expired"
        print(f"{name}: {', '.join(g.metrics)} | {g.max_days} days | "
              f"expires {g.expires or 'never'} | {state}")
    print(f"\nCategories: {', '.join(CATEGORIES)}")
    return 0


def cmd_audit(args, cfg: Config) -> int:
    log = AuditLog(home() / "audit.jsonl")
    if args.verify:
        ok, _, msg = log.verify()
        print(msg)
        return 0 if ok else 1
    for e in log.tail(args.n):
        from datetime import datetime
        when = datetime.fromtimestamp(e["ts"]).strftime("%Y-%m-%d %H:%M")
        extra = f" rows={e['rows']}" if e.get("rows") is not None else ""
        why = f" ({e['reason']})" if e.get("reason") else ""
        print(f"{when}  {e['client']:<12} {e['tool']:<16} {e['decision']}{why}{extra}")
    return 0


def cmd_mcp(args, cfg: Config) -> int:
    from .mcp_server import run
    run(args.client)
    return 0


def cmd_schedule(args, cfg: Config) -> int:
    exe = shutil.which("ringlibre") or sys.argv[0]
    logdir = home()
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{PLIST_LABEL}</string>
  <key>ProgramArguments</key>
  <array><string>{exe}</string><string>sync</string></array>
  <key>StartInterval</key><integer>{args.hours * 3600}</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{logdir}/sync.log</string>
  <key>StandardErrorPath</key><string>{logdir}/sync.log</string>
</dict>
</plist>
"""
    if not args.install:
        print(plist)
        return 0
    dest = Path("~/Library/LaunchAgents").expanduser() / f"{PLIST_LABEL}.plist"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(plist)
    print(f"Wrote {dest}\nStart it with: launchctl load {dest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ringlibre",
                                description="Your Oura ring data, on your machine, on your terms.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="write config.json")
    s.add_argument("--tz", help="IANA time zone, e.g. America/Los_Angeles")
    s.add_argument("--oura-bin", help="path to open_oura's `oura` binary")
    s.add_argument("--ring-name", help='Bluetooth name filter (default "Oura Ring 5")')
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("sync", help="pull new data from the ring over Bluetooth")
    s.set_defaults(fn=cmd_sync)

    s = sub.add_parser("probe", help="read-only check; keeps the ring paired with the Oura app")
    s.set_defaults(fn=cmd_probe)

    s = sub.add_parser("report", help="counts-only tester report to paste into an issue")
    s.add_argument("--accuracy", metavar="EXPORT", help="add the compare table for this Oura export")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_report)

    for name, fn, helptext in [("nights", cmd_nights, "nightly summaries"),
                               ("activity", cmd_activity, "daily activity")]:
        s = sub.add_parser(name, help=helptext)
        s.add_argument("--days", type=int, default=7)
        s.add_argument("--json", action="store_true")
        s.set_defaults(fn=fn)

    s = sub.add_parser("readout", help="last night against your baseline")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_readout)

    s = sub.add_parser("connect", help="let an AI app read your data: claude-desktop, lm-studio, cursor, claude-code, chatgpt")
    s.add_argument("app")
    s.add_argument("--metrics", help="comma list (default sleep,heart_rate,hrv,temperature)")
    s.add_argument("--days", type=int, default=30)
    s.add_argument("--expires", help="YYYY-MM-DD (default 90 days from today)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_connect)

    s = sub.add_parser("disconnect", help="remove an AI app and its grant")
    s.add_argument("app")
    s.set_defaults(fn=cmd_disconnect)

    s = sub.add_parser("ask", help="ask a model with your own key, or a local model")
    s.add_argument("provider", help="anthropic, openai, lm-studio or ollama")
    s.add_argument("question", nargs="+")
    s.add_argument("--model")
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("serve", help="read-only API for your own copy of the web app")
    s.add_argument("--allow-origin", action="append", metavar="URL")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--new-token", action="store_true", help="replace the token, signing out every browser")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("handback", help="final sync and export before returning the ring to the Oura app")
    s.add_argument("--out", default="~/ring-libre-handback.rlx")
    s.add_argument("--encrypt", action="store_true")
    s.set_defaults(fn=cmd_handback)

    s = sub.add_parser("signals", help="patterns this week against your baseline")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_signals)

    s = sub.add_parser("compare", help="check accuracy against your official Oura export")
    s.add_argument("export", help="export file (.csv, .json, .zip) or folder")
    s.add_argument("--map", action="append", metavar="OURS=THEIRS")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("grant", help="let an agent read some metrics")
    s.add_argument("client")
    s.add_argument("--metrics", required=True, help=f"comma list from: {', '.join(CATEGORIES)}")
    s.add_argument("--days", type=int, default=30, help="how far back it can look")
    s.add_argument("--expires", help="last day the grant works, YYYY-MM-DD")
    s.set_defaults(fn=cmd_grant)

    s = sub.add_parser("revoke", help="remove an agent's grant, or every grant with --all")
    s.add_argument("client", nargs="?")
    s.add_argument("--all", action="store_true")
    s.set_defaults(fn=cmd_revoke)

    s = sub.add_parser("doctor", help="check that your data is private on this Mac")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("export", help="write everything to one file you own")
    s.add_argument("out")
    s.add_argument("--encrypt", action="store_true", help="lock it with a passphrase")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("decrypt", help="open an encrypted export")
    s.add_argument("file")
    s.add_argument("out")
    s.set_defaults(fn=cmd_decrypt)

    s = sub.add_parser("forget", help="permanently delete readings in a date range")
    s.add_argument("start", help="YYYY-MM-DD")
    s.add_argument("end", nargs="?", help="YYYY-MM-DD, inclusive (default: same day)")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_forget)

    s = sub.add_parser("grants", help="list grants")
    s.set_defaults(fn=cmd_grants)

    s = sub.add_parser("audit", help="show or verify the agent access log")
    s.add_argument("-n", type=int, default=20)
    s.add_argument("--verify", action="store_true")
    s.set_defaults(fn=cmd_audit)

    s = sub.add_parser("mcp", help="run the MCP server for one client")
    s.add_argument("--client", required=True)
    s.set_defaults(fn=cmd_mcp)

    s = sub.add_parser("schedule", help="macOS LaunchAgent for background sync")
    s.add_argument("--hours", type=int, default=4)
    s.add_argument("--install", action="store_true")
    s.set_defaults(fn=cmd_schedule)

    args = p.parse_args(argv)
    try:
        return args.fn(args, Config.load())
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
