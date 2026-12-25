"""Per-agent permissions: which metrics, how far back, and until when.

With no grant an agent sees nothing. Grants live in ``grants.json`` in the
ring-libre folder and are managed with ``ringlibre grant`` / ``revoke``.

Each MCP server process runs for one named client (``ringlibre mcp --client
claude``). That name comes from your own MCP config, so it decides which
grant applies. It's a policy you set for well-behaved agents, not a security
boundary against malicious software already running as you.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

# Metric categories, and the summary fields each one unlocks.
CATEGORIES: dict[str, list[str]] = {
    "sleep": ["start_unix", "end_unix", "duration_h", "window_source"],
    "heart_rate": ["hr_avg", "hr_lowest", "daytime_hr_median", "daytime_beats"],
    "hrv": ["hrv_avg_ms", "hrv_max_ms", "hrv_samples"],
    "temperature": ["skin_temp_c", "temp_deviation_c"],
    "breathing": ["breath_avg"],
    "spo2": ["spo2_r_median"],
    "activity": ["met_avg", "active_minutes"],
    "device": [],
}
ALWAYS_VISIBLE = {"day"}


@dataclass
class Grant:
    metrics: list[str] = field(default_factory=list)
    max_days: int = 30
    expires: str | None = None   # ISO date, inclusive

    def is_active(self, today: date | None = None) -> bool:
        if not self.expires:
            return True
        return (today or date.today()) <= date.fromisoformat(self.expires)

    def allowed_fields(self) -> set[str]:
        out = set(ALWAYS_VISIBLE)
        for m in self.metrics:
            out.update(CATEGORIES.get(m, []))
        return out


class GrantStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, dict]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text()).get("clients", {})

    def _write(self, clients: dict[str, dict]) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"clients": clients}, indent=2, sort_keys=True) + "\n")
        os.chmod(self.path, 0o600)

    def get(self, client: str) -> Grant | None:
        raw = self._read().get(client)
        return Grant(**raw) if raw else None

    def all(self) -> dict[str, Grant]:
        return {k: Grant(**v) for k, v in self._read().items()}

    def set(self, client: str, grant: Grant) -> None:
        unknown = [m for m in grant.metrics if m not in CATEGORIES]
        if unknown:
            raise ValueError(f"Unknown metric(s): {', '.join(unknown)}. "
                             f"Choose from {', '.join(CATEGORIES)}.")
        if grant.max_days < 1:
            raise ValueError("max_days must be at least 1.")
        if grant.expires:
            date.fromisoformat(grant.expires)
        clients = self._read()
        clients[client] = asdict(grant)
        self._write(clients)

    def revoke(self, client: str) -> bool:
        clients = self._read()
        if client not in clients:
            return False
        del clients[client]
        self._write(clients)
        return True


def filter_rows(rows: list[dict], grant: Grant) -> list[dict]:
    allowed = grant.allowed_fields()
    return [{k: v for k, v in r.items() if k in allowed} for r in rows]
