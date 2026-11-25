from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
FSRS_VERSION = "6.3.3"


@dataclass(frozen=True)
class Paths:
    root: Path

    @classmethod
    def default(cls) -> "Paths":
        override = os.environ.get("VOCABCAST_DATA_DIR")
        if override:
            return cls(Path(override).expanduser().resolve())
        if sys.platform == "win32":
            base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        else:
            base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        return cls(base / "VocabCast")

    @property
    def db(self) -> Path:
        return self.root / "vocabcast.sqlite3"

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def temp(self) -> Path:
        return self.root / "temporary"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    def ensure(self) -> None:
        for p in (self.root, self.models, self.temp, self.backups):
            p.mkdir(parents=True, exist_ok=True)
