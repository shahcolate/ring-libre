"""Local stdio MCP server. One process serves one named client.

Add it to an MCP client config like this (Claude Desktop example):

    "ring-libre": {"command": "ringlibre", "args": ["mcp", "--client", "claude"]}
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .access import AccessDenied, Gate
from .audit import AuditLog
from .config import Config, home
from .grants import GrantStore
from .store import RingStore

INSTRUCTIONS = (
    "Read-only access to the owner's Oura ring data, synced locally over Bluetooth. "
    "Every call is checked against the owner's grant and logged. Call permissions first. "
    "Values are estimates from raw ring data, not Oura's official scores, and are not "
    "medical advice. spo2_r_median is an uncalibrated optical ratio, not a percentage."
)


def build_server(client: str, cfg: Config | None = None) -> MCPServer:
    cfg = cfg or Config.load()
    h = home()
    gate = Gate(client, RingStore(cfg.db), GrantStore(h / "grants.json"),
                AuditLog(h / "audit.jsonl"), cfg.tz)
    server = MCPServer("ring-libre", instructions=INSTRUCTIONS)

    def guarded(fn, *args):
        try:
            return fn(*args)
        except AccessDenied as e:
            return {"error": str(e)}

    @server.tool(description="What this client may read: metric categories, how many days back, and expiry.")
    def permissions() -> dict:
        return gate.permissions()

    @server.tool(description="Nightly summaries (sleep window, heart rate, HRV, skin temperature, "
                             "breathing), newest last. Fields you aren't granted are left out.")
    def nights(days: int = 7) -> dict:
        res = guarded(gate.nights, days)
        return res if isinstance(res, dict) else {"nights": res}

    @server.tool(description="Daily activity estimates (MET average, active minutes) and daytime heart rate.")
    def activity(days: int = 7) -> dict:
        res = guarded(gate.activity, days)
        return res if isinstance(res, dict) else {"days": res}

    @server.tool(description="Last night compared with the owner's recent baseline. "
                             "Use this to write a short morning summary.")
    def morning_readout() -> dict:
        return guarded(gate.morning_readout)

    @server.tool(description="Patterns across the last week compared with the owner's baseline "
                             "(HRV low, resting heart rate high, skin temperature warm, breathing high). "
                             "Not diagnoses: describe them as patterns, never as conditions.")
    def signals() -> dict:
        res = guarded(gate.signals)
        return res if isinstance(res, dict) else {"signals": res}

    @server.tool(description="When the ring last synced, firmware version and event count.")
    def sync_status() -> dict:
        return guarded(gate.sync_status)

    return server


def run(client: str) -> None:
    build_server(client).run("stdio")
