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


def make_handler(cfg: Config, token: str, origins: set[str]):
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

        def do_GET(self):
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


def make_server(cfg: Config, port: int, origins: set[str], token: str) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(cfg, token, origins))
