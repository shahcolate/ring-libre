"""Where ring-libre keeps its files. Everything lives in one private folder."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("RING_LIBRE_HOME", "~/.ring-libre")).expanduser()


@dataclass
class Config:
    db: str = ""
    key_file: str = ""
    ring_name: str = "Oura Ring 5"
    oura_bin: str = "oura"
    tz: str | None = None
    web_dir: str = ""

    @classmethod
    def load(cls) -> "Config":
        h = home()
        defaults = cls(db=str(h / "ring.db"), key_file=str(h / "ring.key"))
        path = h / "config.json"
        if not path.exists():
            return defaults
        data = json.loads(path.read_text())
        merged = {**asdict(defaults), **{k: v for k, v in data.items() if k in asdict(defaults)}}
        return cls(**merged)

    def save(self) -> Path:
        h = home()
        h.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = h / "config.json"
        path.write_text(json.dumps(asdict(self), indent=2) + "\n")
        os.chmod(path, 0o600)
        return path
