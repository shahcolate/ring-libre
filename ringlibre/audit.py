"""Append-only, hash-chained log of every agent request.

Each line holds the SHA-256 of the line before it, so editing or deleting an
old entry breaks the chain and ``ringlibre audit --verify`` points at the
first bad line. This makes tampering visible after the fact. It cannot stop
someone with write access to your home folder from rewriting the whole file.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _last_hash(self) -> str:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return GENESIS
        with self.path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            pos = f.tell()
            buf = b""
            while pos > 0:
                step = min(4096, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + buf
                lines = buf.strip().splitlines()
                if len(lines) >= 2 or pos == 0:
                    return json.loads(lines[-1])["hash"]
        return GENESIS

    def record(self, client: str, tool: str, args: dict, decision: str,
               metrics: list[str] | None = None, rows: int | None = None,
               reason: str | None = None) -> dict:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        entry = {
            "ts": round(time.time(), 3),
            "client": client,
            "tool": tool,
            "args": args,
            "decision": decision,
            "metrics": metrics or [],
            "rows": rows,
            "reason": reason,
            "prev": self._last_hash(),
        }
        entry["hash"] = _digest(entry)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    def tail(self, n: int = 20) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text().splitlines()
        return [json.loads(line) for line in lines[-n:] if line.strip()]

    def verify(self) -> tuple[bool, int, str]:
        """Returns (ok, entries_checked, message)."""
        if not self.path.exists():
            return True, 0, "No audit log yet."
        prev = GENESIS
        count = 0
        for lineno, line in enumerate(self.path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                return False, count, f"Line {lineno} is not valid JSON."
            if entry.get("prev") != prev:
                return False, count, f"Line {lineno} doesn't link to the entry before it."
            if _digest(entry) != entry.get("hash"):
                return False, count, f"Line {lineno} was changed after it was written."
            prev = entry["hash"]
            count += 1
        return True, count, f"All {count} entries check out."
