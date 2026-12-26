"""The one gate every agent request goes through: check the grant, trim the
data to what it allows, and write an audit entry either way."""

from __future__ import annotations

from datetime import date, timedelta

from . import metrics, readout, signals
from .audit import AuditLog
from .grants import CATEGORIES, Grant, GrantStore, filter_rows
from .store import RingStore


class AccessDenied(Exception):
    pass


class Gate:
    def __init__(self, client: str, store: RingStore, grants: GrantStore,
                 audit: AuditLog, tz: str | None = None) -> None:
        self.client = client
        self.store = store
        self.grants = grants
        self.audit = audit
        self.tz = tz

    def _grant(self, tool: str, args: dict, needs: set[str]) -> Grant:
        grant = self.grants.get(self.client)
        reason = None
        if grant is None:
            reason = "no grant for this client"
        elif not grant.is_active():
            reason = f"grant expired on {grant.expires}"
        elif needs and not needs & set(grant.metrics):
            reason = f"needs one of: {', '.join(sorted(needs))}"
        if reason:
            self.audit.record(self.client, tool, args, "denied", reason=reason)
            raise AccessDenied(
                f"Access denied ({reason}). The owner can run "
                f"`ringlibre grant {self.client} --metrics ...` to allow it."
            )
        assert grant is not None
        return grant

    def _window(self, grant: Grant, days: int) -> tuple[int, str]:
        days = max(1, min(int(days), grant.max_days))
        cutoff = (date.today() - timedelta(days=days - 1)).isoformat()
        return days, cutoff

    def permissions(self) -> dict:
        grant = self.grants.get(self.client)
        self.audit.record(self.client, "permissions", {}, "allowed")
        if grant is None:
            return {"client": self.client, "granted": False}
        return {
            "client": self.client,
            "granted": grant.is_active(),
            "metrics": grant.metrics,
            "max_days": grant.max_days,
            "expires": grant.expires,
            "all_categories": list(CATEGORIES),
        }

    def nights(self, days: int = 7) -> list[dict]:
        args = {"days": days}
        needs = {"sleep", "heart_rate", "hrv", "temperature", "breathing", "spo2"}
        grant = self._grant("nights", args, needs)
        days, cutoff = self._window(grant, days)
        rows = [n.as_dict() for n in metrics.nights(self.store, self.tz) if n.day >= cutoff]
        rows = filter_rows(rows, grant)
        self.audit.record(self.client, "nights", {"days": days}, "allowed",
                          sorted(set(grant.metrics) & needs), len(rows))
        return rows

    def activity(self, days: int = 7) -> list[dict]:
        args = {"days": days}
        needs = {"activity", "heart_rate"}
        grant = self._grant("activity", args, needs)
        days, cutoff = self._window(grant, days)
        rows = [d.as_dict() for d in metrics.days(self.store, self.tz) if d.day >= cutoff]
        rows = filter_rows(rows, grant)
        self.audit.record(self.client, "activity", {"days": days}, "allowed",
                          sorted(set(grant.metrics) & needs), len(rows))
        return rows

    def morning_readout(self) -> dict:
        needs = {"hrv", "heart_rate"}
        grant = self._grant("morning_readout", {}, needs)
        _, cutoff = self._window(grant, readout.BASELINE_NIGHTS + 1)
        recent = [n for n in metrics.nights(self.store, self.tz) if n.day >= cutoff]
        result = readout.build(recent)
        allowed = grant.allowed_fields()
        result["signals"] = [s for s in result["signals"] if s["metric"] in allowed]
        if "sleep" not in grant.metrics:
            result.pop("duration_h", None)
        self.audit.record(self.client, "morning_readout", {}, "allowed",
                          sorted(set(grant.metrics) & (needs | {"temperature", "breathing", "sleep"})),
                          len(result["signals"]))
        return result

    def signals(self) -> list[dict]:
        needs = {"hrv", "heart_rate", "temperature", "breathing"}
        grant = self._grant("signals", {}, needs)
        _, cutoff = self._window(grant, signals.BASELINE + signals.LOOKBACK)
        found = signals.detect([n for n in metrics.nights(self.store, self.tz) if n.day >= cutoff])
        rows = [s.as_dict() for s in found if s.metric in grant.metrics]
        self.audit.record(self.client, "signals", {}, "allowed",
                          sorted(set(grant.metrics) & needs), len(rows))
        return rows

    def signal_history(self) -> list[dict]:
        needs = {"hrv", "heart_rate", "temperature", "breathing"}
        grant = self._grant("signal_history", {}, needs)
        _, cutoff = self._window(grant, signals.BASELINE + 30)
        rows = [h for h in signals.history([n for n in metrics.nights(self.store, self.tz) if n.day >= cutoff])
                if h["metric"] in grant.metrics]
        self.audit.record(self.client, "signal_history", {}, "allowed",
                          sorted(set(grant.metrics) & needs), len(rows))
        return rows

    def sync_status(self) -> dict:
        self._grant("sync_status", {}, {"device"})
        status = self.store.sync_status()
        self.audit.record(self.client, "sync_status", {}, "allowed", ["device"], 1)
        return status
