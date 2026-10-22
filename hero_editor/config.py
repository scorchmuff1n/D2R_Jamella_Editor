"""Settings + per-user editor data folder (never inside the game or save folder)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_GAME_DIR = r"C:\Program Files (x86)\Diablo II Resurrected"


def default_save_dir() -> str:
    override = os.environ.get("D2R_SAVES")
    if override:
        return override
    return str(Path(os.path.expanduser("~")) / "Saved Games" / "Diablo II Resurrected")


def app_home() -> Path:
    """%LOCALAPPDATA%\\D2RHeroEditor on Windows; ~/.d2r_hero_editor elsewhere.
    Override with D2RHE_HOME (used by the tests)."""
    if os.environ.get("D2RHE_HOME"):
        p = Path(os.environ["D2RHE_HOME"])
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        p = Path(os.environ["LOCALAPPDATA"]) / "D2RHeroEditor"
    else:
        p = Path.home() / ".d2r_hero_editor"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Settings:
    game_dir: str = DEFAULT_GAME_DIR
    save_dir: str = ""
    configured: bool = False

    @classmethod
    def load(cls) -> "Settings":
        f = app_home() / "settings.json"
        if f.is_file():
            try:
                d = json.loads(f.read_text("utf-8"))
                for k in ("game_dir", "save_dir"):
                    if isinstance(d.get(k), str):
                        d[k] = d[k].strip().strip('"\'').strip()
                return cls(**{k: d[k] for k in ("game_dir", "save_dir", "configured") if k in d})
            except Exception:  # noqa: BLE001
                pass
        return cls(save_dir=default_save_dir())

    def save(self) -> None:
        (app_home() / "settings.json").write_text(json.dumps(asdict(self), indent=1), "utf-8")

    @property
    def cache_dir(self) -> Path:
        return app_home() / "cache"

    @property
    def backup_dir(self) -> Path:
        return app_home() / "backups"

    @property
    def staging_dir(self) -> Path:
        return app_home() / "staging"
