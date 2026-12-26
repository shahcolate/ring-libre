"""Owner-side privacy tools: a privacy check, full export, deleting a date
range, and revoking every agent at once.

ring-libre itself sends nothing over the network. The ring talks to your Mac
over Bluetooth through open_oura, and the MCP server talks only to the agent
that started it, over stdin and stdout.
"""

from __future__ import annotations

import json
import os
import platform
import sqlite3
import stat
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from . import __version__, metrics
from .audit import AuditLog
from .config import Config, home
from .grants import GrantStore
from .store import RingStore

SYNCED_FOLDER_HINTS = (
    "Library/Mobile Documents",      # iCloud Drive
    "Library/CloudStorage",          # Dropbox, Google Drive, OneDrive on macOS
    "/Dropbox/", "/Google Drive/", "/OneDrive/", "/iCloud Drive/",
)


@dataclass
class Check:
    name: str
    ok: bool | None          # None: couldn't tell
    detail: str


def _mode(path: Path) -> int | None:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return None


def _filevault() -> bool | None:
    if platform.system() != "Darwin":
        return None
    try:
        out = subprocess.run(["fdesetup", "status"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if "FileVault is On" in out:
        return True
    if "FileVault is Off" in out:
        return False
    return None


def doctor(cfg: Config) -> list[Check]:
    h = home()
    checks: list[Check] = []

    fv = _filevault()
    checks.append(Check(
        "Disk encryption", fv,
        {True: "FileVault is on, so your ring data is encrypted at rest.",
         False: "FileVault is off. Turn it on in System Settings > Privacy & Security.",
         None: "Couldn't check. On a Mac this uses `fdesetup status`."}[fv]))

    m = _mode(h)
    checks.append(Check(
        "Private folder", None if m is None else m & 0o077 == 0,
        f"{h} is readable only by you." if m is not None and m & 0o077 == 0
        else f"Run: chmod 700 {h}" if m is not None else f"{h} doesn't exist yet."))

    for label, path in (("Ring database", Path(cfg.db).expanduser()),
                        ("Ring key", Path(cfg.key_file).expanduser())):
        m = _mode(path)
        if m is None:
            checks.append(Check(label, None, f"Not found at {path}."))
        else:
            ok = m & 0o077 == 0
            checks.append(Check(label, ok, "Readable only by you." if ok else f"Run: chmod 600 {path}"))

    synced = [str(p) for p in (h, Path(cfg.db).expanduser())
              if any(hint in str(p.resolve()) for hint in SYNCED_FOLDER_HINTS)]
    checks.append(Check(
        "Not in a cloud-synced folder", not synced,
        "Your data isn't inside iCloud Drive, Dropbox, Google Drive or OneDrive."
        if not synced else f"Move it out of the synced folder: {', '.join(synced)}"))

    ok, n, msg = AuditLog(h / "audit.jsonl").verify()
    checks.append(Check("Access log intact", ok, msg))

    grants = GrantStore(h / "grants.json").all()
    open_ended = [name for name, g in grants.items() if not g.expires]
    checks.append(Check(
        "Agent grants expire", not open_ended,
        "Every agent grant has an end date." if not open_ended
        else f"No end date on: {', '.join(open_ended)}. Add --expires when you grant."))

    checks.append(Check(
        "Sends nothing", True,
        "ring-libre has no analytics, no crash reports and no cloud. Only your agent's own "
        "process talks to the MCP server."))
    return checks


def render_doctor(checks: list[Check]) -> str:
    mark = {True: "ok   ", False: "FIX  ", None: "?    "}
    return "\n".join(f"{mark[c.ok]}{c.name}: {c.detail}" for c in checks)


# ---------------------------------------------------------------- export

MAGIC = b"RLX2"          # PBKDF2-SHA256 + AES-256-GCM, so a browser can open it with WebCrypto
LEGACY = b"RLX1"         # scrypt + AES-256-GCM, still readable here
PBKDF2_ITERATIONS = 600_000


def _pbkdf2(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    return PBKDF2HMAC(hashes.SHA256(), 32, salt, PBKDF2_ITERATIONS).derive(passphrase.encode())


def _encrypt(data: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_pbkdf2(passphrase, salt)).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    head, salt, nonce, body = blob[:4], blob[4:20], blob[20:32], blob[32:]
    if head == MAGIC:
        key = _pbkdf2(passphrase, salt)
    elif head == LEGACY:
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
        key = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())
    else:
        raise ValueError("Not a ring-libre encrypted export.")
    try:
        return AESGCM(key).decrypt(nonce, body, head)
    except Exception as e:
        raise ValueError("Wrong passphrase, or the file was changed.") from e


def export(cfg: Config, out: Path, passphrase: str | None = None) -> dict:
    store = RingStore(cfg.db)
    h = home()
    events = store.all_dated()
    doc = {
        "format": "ring-libre-export",
        "version": 1,
        "ring_libre": __version__,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "nights": [n.as_dict() for n in metrics.nights(store, cfg.tz)],
        "days": [d.as_dict() for d in metrics.days(store, cfg.tz)],
        "events": [{"tag": e.tag, "name": e.name, "ring_timestamp": e.ring_ts,
                    "unix": round(e.unix, 1), "data": e.data} for e in events],
        "grants": {k: v.__dict__ for k, v in GrantStore(h / "grants.json").all().items()},
        "audit_log": AuditLog(h / "audit.jsonl").tail(10**9),
    }
    raw = json.dumps(doc, indent=1, ensure_ascii=False).encode()
    data = _encrypt(raw, passphrase) if passphrase else raw
    out = out.expanduser()
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    AuditLog(h / "audit.jsonl").record("owner", "export", {"encrypted": bool(passphrase)},
                                       "done", rows=len(events))
    return {"path": str(out), "events": len(events), "nights": len(doc["nights"]),
            "encrypted": bool(passphrase)}


# ---------------------------------------------------------------- forget

def forget(cfg: Config, start: date, end: date, dry_run: bool = False) -> int:
    """Delete every reading from start to end, inclusive, in local time.

    Clock anchors stay, because later events need them to be dated. They hold
    the ring's clock, not readings. Deleted rows can't be brought back.
    """
    if end < start:
        raise ValueError("The end date is before the start date.")
    tz = metrics.resolve_tz(cfg.tz)
    lo = datetime.combine(start, datetime.min.time(), tz).timestamp() if tz else \
        datetime.combine(start, datetime.min.time()).astimezone().timestamp()
    hi_day = end + timedelta(days=1)
    hi = datetime.combine(hi_day, datetime.min.time(), tz).timestamp() if tz else \
        datetime.combine(hi_day, datetime.min.time()).astimezone().timestamp()

    store = RingStore(cfg.db)
    ids = [e.id for e in store.all_dated() if lo <= e.unix < hi and e.id < 4503599627370496]
    if dry_run or not ids:
        return len(ids)
    conn = sqlite3.connect(store.path)
    try:
        with conn:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                conn.execute(f"DELETE FROM events WHERE id IN ({','.join('?' * len(chunk))})", chunk)
        conn.execute("VACUUM")  # so deleted rows don't linger in free pages
    finally:
        conn.close()
    AuditLog(home() / "audit.jsonl").record(
        "owner", "forget", {"from": start.isoformat(), "to": end.isoformat()}, "done", rows=len(ids))
    return len(ids)


def revoke_all() -> list[str]:
    gs = GrantStore(home() / "grants.json")
    names = list(gs.all())
    for n in names:
        gs.revoke(n)
    AuditLog(home() / "audit.jsonl").record("owner", "revoke_all", {}, "done", rows=len(names))
    return names

