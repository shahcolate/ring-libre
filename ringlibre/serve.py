"""A small read-only API on your Mac, for your own copy of the ring-libre web app.

The web app is static: wherever it's hosted, it holds no data. It asks this
server for your data, with a token only you have. The server:

* listens on 127.0.0.1 only. Reach it from your phone through `tailscale serve`
  (HTTPS on your own tailnet) rather than opening it to your network;
* answers only origins you allow (your web app's address);
* answers through the "web" grant like any other client, so `ringlibre grant web`
  decides what the app can show, and every request is in the access log.
"""

from __future__ import annotations

import hmac
import json
import mimetypes
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .access import AccessDenied, Gate
from .audit import AuditLog
from .config import Config, home
from .grants import GrantStore
from .store import RingStore

CLIENT = "web"

# Same rules the hosted copy gets from netlify.toml.
APP_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "X-Content-Type-Options": "nosniff",
}
TYPES = {".webmanifest": "application/manifest+json", ".js": "text/javascript", ".css": "text/css",
         ".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png",
         ".jpg": "image/jpeg", ".svg": "image/svg+xml"}


def find_web_dir(cfg: Config) -> Path | None:
    """Where the web app's files are: config, then next to the source tree."""
    for cand in (cfg.web_dir, os.environ.get("RING_LIBRE_WEB"), Path(__file__).resolve().parents[1] / "web"):
        if cand and (Path(cand) / "index.html").is_file():
            return Path(cand).resolve()
    return None


def token_path() -> Path:
    return home() / "web-token"


def get_or_create_token(rotate: bool = False) -> str:
    p = token_path()
    if p.exists() and not rotate:
        return p.read_text().strip()
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok + "\n")
    return tok


def snapshot(gate: Gate) -> dict:
    """Everything the web grant allows, in one response."""
    out: dict = {"client": CLIENT}
    parts = (("permissions", gate.permissions),
             ("readout", gate.morning_readout),
             ("nights", lambda: gate.nights(60)),
             ("days", lambda: gate.activity(30)),
             ("signals", gate.signals),
             ("signal_history", gate.signal_history),
             ("status", gate.sync_status))
    for name, fn in parts:
        try:
            out[name] = fn()
        except AccessDenied:
            out[name] = None
    return out


def make_handler(cfg: Config, token: str, origins: set[str], app_dir: Path | None = None):
    gate = Gate(CLIENT, RingStore(cfg.db), GrantStore(home() / "grants.json"),
                AuditLog(home() / "audit.jsonl"), cfg.tz)

    class Handler(BaseHTTPRequestHandler):
        server_version = "ring-libre"

        def log_message(self, fmt, *args):  # the access log is the record; keep stderr quiet
            pass

        def _cors(self) -> bool:
            origin = self.headers.get("Origin")
            if origin and origin in origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization")
                self.send_header("Access-Control-Allow-Methods", "GET")
                return True
            return origin is None

        def _json(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self.send_response(204 if self._cors() else 403)
            self.end_headers()

        def _static(self) -> None:
            rel = self.path.split("?")[0].split("#")[0].lstrip("/") or "index.html"
            target = (app_dir / rel).resolve()
            inside = app_dir in target.parents
            hidden = any(part.startswith(".") for part in Path(rel).parts)
            if not inside or hidden or not target.is_file():
                return self._json(404, {"error": "Not found."})
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", TYPES.get(target.suffix, mimetypes.guess_type(target.name)[0]
                                                       or "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            for k, v in APP_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/mode":
                return self._json(200, {"mode": "private" if app_dir else "api"})
            if app_dir and not path.startswith("/api/"):
                return self._static()
            origin = self.headers.get("Origin")
            if origin and origin not in origins:
                return self._json(403, {"error": "This web app's address isn't allowed. Run: "
                                                 f"ringlibre serve --allow-origin {origin}"})
            auth = self.headers.get("Authorization", "")
            if not (auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), token)):
                return self._json(401, {"error": "Missing or wrong token."})
            if self.path.split("?")[0] != "/api/snapshot":
                return self._json(404, {"error": "Not found."})
            try:
                return self._json(200, snapshot(gate))
            except FileNotFoundError as e:
                return self._json(503, {"error": str(e)})

        do_POST = do_PUT = do_DELETE = do_PATCH = lambda self: self._json(405, {"error": "Read-only."})

    return Handler


def make_server(cfg: Config, port: int, origins: set[str], token: str,
                app_dir: Path | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(cfg, token, origins, app_dir))


def tailnet_name() -> str | None:
    """This Mac's private HTTPS name on your tailnet, if Tailscale is running."""
    import shutil
    import subprocess
    exe = shutil.which("tailscale") or "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    try:
        out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=5).stdout
        name = json.loads(out).get("Self", {}).get("DNSName", "").rstrip(".")
        return name or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
