import hashlib
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from hero_editor.d2s import D2S  # noqa: E402
from hero_editor.gamedata import GameData  # noqa: E402
from hero_editor import rules as R  # noqa: E402

TEMPLATE = ROOT / "hero_editor" / "vendor" / "horadric" / "data" / "template.d2s"


@pytest.fixture
def template_bytes() -> bytes:
    return TEMPLATE.read_bytes()


@pytest.fixture
def gd() -> GameData:
    return GameData()   # fallback tables


def tree_hashes(root: Path) -> dict:
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@pytest.fixture
def env(tmp_path, monkeypatch, template_bytes):
    """Isolated editor home + a save folder containing one real-format char,
    a .d2i stash and companion files."""
    home = tmp_path / "home"
    saves = tmp_path / "saves"
    saves.mkdir()
    monkeypatch.setenv("D2RHE_HOME", str(home))
    gd = GameData()
    c = R.create_from_template(template_bytes, gd, name="Existing", class_id=4, hardcore=False, mode=3)
    (saves / "Existing.d2s").write_bytes(c.to_bytes())
    for comp in ("Existing.ma0", "Existing.map", "Existing.key", "Existing.ctl",
                 "SharedStashSoftCoreV2.d2i", "Settings.json"):
        (saves / comp).write_bytes(os.urandom(64))
    from hero_editor.config import Settings
    s = Settings(game_dir=str(tmp_path / "game"), save_dir=str(saves), configured=True)
    return {"tmp": tmp_path, "home": home, "saves": saves, "settings": s, "gd": gd}


NOT_RUNNING = lambda: 'INFO: No tasks are running which match the specified criteria.\r\n'  # noqa: E731
RUNNING = lambda: '"D2R.exe","12345","Console","1","1,234,567 K"\r\n'  # noqa: E731
