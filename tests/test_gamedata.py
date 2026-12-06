import os
import stat

import pytest

from casc_fixture import BUILD_KEY, build_fake_install, build_fake_steam_install, synthetic_tables
from conftest import tree_hashes
from hero_editor import gamedata as G


def _make_readonly(root):
    for p in sorted(root.rglob("*"), reverse=True):
        p.chmod(stat.S_IREAD | (stat.S_IEXEC if p.is_dir() else 0))
    root.chmod(stat.S_IREAD | stat.S_IEXEC)


def _make_writable(root):
    for p in [root, *root.rglob("*")]:
        p.chmod(stat.S_IRWXU)


def test_extract_from_synthetic_casc_readonly(tmp_path):
    game = build_fake_install(tmp_path / "game")
    before = tree_hashes(game)
    _make_readonly(game)              # any write attempt into the game dir would fail
    try:
        t = G.extract(game, tmp_path / "cache")
    finally:
        _make_writable(game)
    assert tree_hashes(game) == before
    assert t["build_key"] == BUILD_KEY
    assert t["experience"][2] == 1001 and t["experience"][99] == 1000 * 98 * 98 + 1
    assert t["class_stats"]["Warlock"]["str"] == 19          # synthetic value
    assert "Expansion" not in t["class_stats"]
    assert t["waypoint_names"]["3"] == "Synthetic Wood"      # via strings json
    assert t["waypoint_names"]["5"] == "SynthLevel5"         # raw LevelName fallback
    assert "255" not in t["waypoint_names"]
    assert t["quest_names"] == {"1-3": "Synthetic Quest A1S3"}
    cache = G.cache_path(tmp_path / "cache", BUILD_KEY)
    assert cache.is_file()
    assert G.load_cache(tmp_path / "cache", BUILD_KEY) == t


def test_cache_reused_and_keyed_by_build(tmp_path, monkeypatch):
    game = build_fake_install(tmp_path / "game")
    G.extract(game, tmp_path / "cache")
    calls = []
    monkeypatch.setattr(G, "read_casc_files", lambda *a, **k: calls.append(1) or {})
    t = G.extract(game, tmp_path / "cache")     # served from cache, no CASC read
    assert calls == [] and t["build_key"] == BUILD_KEY
    assert G.load_cache(tmp_path / "cache", "deadbeef") is None


def test_cache_inside_game_dir_refused(tmp_path):
    game = build_fake_install(tmp_path / "game")
    with pytest.raises(G.ExtractionError, match="inside the game folder"):
        G.extract(game, game / "cache")


def test_missing_install_raises(tmp_path):
    with pytest.raises(G.ExtractionError):
        G.extract(tmp_path / "nope", tmp_path / "cache")


def test_missing_table_raises(tmp_path):
    files = synthetic_tables()
    del files["data/global/excel/charstats.txt"]
    game = build_fake_install(tmp_path / "game", files)
    with pytest.raises(G.ExtractionError, match="charstats"):
        G.extract(game, tmp_path / "cache")


def test_fallback_tables():
    g = G.GameData()
    assert g.is_fallback
    assert g.exp_for_level(1) == 0 and g.exp_for_level(2) == 500 and g.exp_for_level(99) == 3520485254
    assert set(g.t["class_stats"]) >= {"Amazon", "Warlock"}
    assert g.waypoint_name(0) == "Act 1 - waypoint 1"
    assert g.waypoint_name(29) == "Act 4 - waypoint 3"
    assert g.waypoint_name(38) == "Act 5 - waypoint 9"
    assert g.quest_name(3, 4) == "Act 3 - quest slot 4"


def test_experience_parser_row_offset():
    raw = synthetic_tables()["data/global/excel/experience.txt"]
    exp = G.parse_experience(raw)
    assert exp[1] == 0 and exp[2] == 1001     # level L uses row L-1


def test_no_blizzard_data_files_shipped():
    root = os.path.join(os.path.dirname(__file__), "..")
    shipped = [f for _d, _s, fs in os.walk(root) for f in fs if f.lower().endswith((".txt", ".json"))
               and f.lower() in {"experience.txt", "charstats.txt", "levels.txt", "quests.json", "levels.json",
                                     "armor.txt", "weapons.txt", "misc.txt", "itemtypes.txt",
                                     "itemstatcost.txt", "item-names.json"}]
    assert shipped == []


def test_extract_item_tables_from_synthetic_casc(tmp_path):
    from item_fixture import excel_files
    from hero_editor.items import ItemTables, build_item
    files = synthetic_tables() | excel_files()
    files["data/local/lng/strings/item-names.json"] = b'[{"id": 9, "Key": "xyz", "enUS": "Synthetic Potion"}]'
    game = build_fake_install(tmp_path / "game", files)
    before = tree_hashes(game)
    t = G.extract(game, tmp_path / "cache")
    assert tree_hashes(game) == before
    assert t["item_tables_error"] is None
    gd = G.GameData(G.load_cache(tmp_path / "cache", BUILD_KEY))
    T = gd.item_tables
    assert isinstance(T, ItemTables) and T.name("xyz") == "Synthetic Potion"
    assert T.get("key")["mx"] == 12 and T.quest_diff_bits("xyz") == 2
    assert build_item(T, "xyz").code == "xyz"


def test_extract_without_item_files_keeps_other_tables(tmp_path):
    game = build_fake_install(tmp_path / "game")
    t = G.extract(game, tmp_path / "cache")
    assert t["item_tables"] is None and "missing in CASC" in t["item_tables_error"]
    gd = G.GameData(t)
    assert gd.item_tables is None and gd.item_tables_error
    assert G.GameData().item_tables is None


# ------------------------------------------------------------------ Steam layout (no .build.info)
def test_extract_from_synthetic_steam_install_readonly(tmp_path):
    old = synthetic_tables()
    old["data/global/excel/charstats.txt"] = old["data/global/excel/charstats.txt"].replace(b"Warlock\t19", b"Warlock\t77")
    game = build_fake_steam_install(tmp_path / "game", old_files=old)
    before = tree_hashes(game)
    _make_readonly(game)
    try:
        key = G.build_key(game)
        t = G.extract(game, tmp_path / "cache")
    finally:
        _make_writable(game)
    assert tree_hashes(game) == before
    assert key.startswith("steam") and t["build_key"] == key
    assert t["class_stats"]["Warlock"]["str"] == 19          # the newer data build, not the older manifest
    assert t["waypoint_names"]["3"] == "Synthetic Wood"
    assert t["quest_names"] == {"1-3": "Synthetic Quest A1S3"}
    assert G.load_cache(tmp_path / "cache", key) == t


def test_casc_session_on_steam_install(tmp_path):
    game = build_fake_steam_install(tmp_path / "game")
    s = G.CascSession(game)
    assert s.steam and s.has("data/global/excel/levels.txt") and s.has("DATA/Global/Excel/Levels.txt")
    assert s.read("data/global/excel/unrelated.txt") == b"x\ty\r\n1\t2"
    assert not s.has("data/global/excel/nope.txt")
    with pytest.raises(KeyError):
        s.read("data/global/excel/nope.txt")


def test_build_key_names_both_layouts_when_nothing_found(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "00-00000001.data").write_bytes(b"BLTE" + bytes(20))   # blobs only, no manifest
    with pytest.raises(G.ExtractionError, match="neither .build.info nor Steam"):
        G.build_key(tmp_path)
