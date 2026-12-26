"""Choose which AI can read your ring data, and wire it up in one step.

Apps that run MCP servers get ring-libre added to their own config file, with
a backup of the old file. Each app gets its own grant name, so you can give
Claude Desktop sleep and HRV but keep a local model to sleep only.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DEFAULT_METRICS = ["sleep", "heart_rate", "hrv", "temperature"]
DEFAULT_DAYS = 30
DEFAULT_EXPIRY_DAYS = 90


@dataclass
class App:
    key: str
    label: str
    kind: str                    # "json" (we edit a file) or "cli" (we run the app's own command)
    path: str | None = None      # config file for "json" apps
    cli: list[str] | None = None # command for "cli" apps; {exe} is ringlibre
    note: str = ""


APPS: dict[str, App] = {
    "claude-desktop": App("claude-desktop", "Claude Desktop", "json",
                          "~/Library/Application Support/Claude/claude_desktop_config.json",
                          note="Quit and reopen Claude Desktop to load it."),
    "lm-studio": App("lm-studio", "LM Studio (local models)", "json", "~/.lmstudio/mcp.json",
                     note="Nothing leaves your Mac. LM Studio asks you to approve each tool call."),
    "cursor": App("cursor", "Cursor", "json", "~/.cursor/mcp.json"),
    "claude-code": App("claude-code", "Claude Code", "cli",
                       cli=["claude", "mcp", "add", "ring-libre", "-s", "user", "--",
                            "{exe}", "mcp", "--client", "claude-code"]),
    "chatgpt": App("chatgpt", "ChatGPT desktop (through Codex)", "cli",
                   cli=["codex", "mcp", "add", "ring-libre", "--",
                        "{exe}", "mcp", "--client", "chatgpt"],
                   note="ChatGPT desktop shares its MCP setup with Codex, so this adds it to both."),
}


def _exe() -> str:
    return shutil.which("ringlibre") or str(Path(sys.argv[0]).resolve())


def server_entry(client: str) -> dict:
    return {"command": _exe(), "args": ["mcp", "--client", client]}


def write_json_config(path: Path, client: str) -> Path | None:
    """Add or replace the ring-libre entry, keeping everything else. Returns the backup path."""
    path = path.expanduser()
    data: dict = {}
    backup = None
    if path.exists():
        text = path.read_text() or "{}"
        data = json.loads(text)
        backup = path.with_name(path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
    data.setdefault("mcpServers", {})["ring-libre"] = server_entry(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, path)
    return backup


def remove_json_config(path: Path) -> bool:
    path = path.expanduser()
    if not path.exists():
        return False
    data = json.loads(path.read_text() or "{}")
    if "ring-libre" not in data.get("mcpServers", {}):
        return False
    del data["mcpServers"]["ring-libre"]
    path.write_text(json.dumps(data, indent=2) + "\n")
    return True


def connect(app_key: str, metrics: list[str], days: int, expires: str | None,
            dry_run: bool = False) -> list[str]:
    """Wire the app and create its grant. Returns lines to show the person."""
    from .config import home
    from .grants import Grant, GrantStore

    app = APPS[app_key]
    expires = expires or (date.today() + timedelta(days=DEFAULT_EXPIRY_DAYS)).isoformat()
    lines = []
    if app.kind == "json":
        path = Path(app.path).expanduser()
        if dry_run:
            lines.append(f"Would add ring-libre to {path}")
        else:
            backup = write_json_config(path, app_key)
            lines.append(f"Added ring-libre to {path}" + (f" (backup: {backup.name})" if backup else ""))
    else:
        cmd = [part.replace("{exe}", _exe()) for part in app.cli]
        if dry_run or not shutil.which(cmd[0]):
            lines.append(("Run this to finish: " if not dry_run else "Would run: ") + " ".join(cmd))
        else:
            res = subprocess.run(cmd, capture_output=True, text=True)
            lines.append("Added to " + app.label if res.returncode == 0
                         else f"{cmd[0]} said: {(res.stderr or res.stdout).strip()[:300]}")
    if not dry_run:
        GrantStore(home() / "grants.json").set(app_key, Grant(metrics, days, expires))
    lines.append(f"{app.label} can read {', '.join(metrics)} from the last {days} days, until {expires}.")
    if app.note:
        lines.append(app.note)
    return lines


def disconnect(app_key: str) -> list[str]:
    from .config import home
    from .grants import GrantStore
    app = APPS[app_key]
    lines = []
    if app.kind == "json" and remove_json_config(Path(app.path)):
        lines.append(f"Removed ring-libre from {Path(app.path).expanduser()}")
    elif app.kind == "cli":
        lines.append(f"To remove it from {app.label}, run: {app.cli[0]} mcp remove ring-libre")
    GrantStore(home() / "grants.json").revoke(app_key)
    lines.append(f"{app.label} can no longer read anything.")
    return lines
