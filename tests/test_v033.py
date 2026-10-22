"""v0.3.3: Hellfire Torch - property function 36 (randclassskill) with a class picker, unique
charms listed regardless of table flags, Torch / Annihilus quick buttons. Synthetic tables only
(the property and unique rows below are invented in the cache format, no game text)."""
import re

import pytest

from item_fixture import block
from test_m3 import BASE, _csrf, _reread
from test_v032 import _ext32, TAB_NAMES
from hero_editor import __version__
from hero_editor import itemgen as IG
from hero_editor import items as I
from hero_editor import itemtext as X
from hero_editor.gamedata import GameData

CLASSES = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin", "Warlock"]


def _ext33(cls_max=7, dis=1, sp=0):
    ext = _ext32()
    ext["props"].update({"randclassskill": [[36, "item_addclassskills", 0, 3]],
                         "all-stats": [[1, "strength", 0, 0], [3, "energy", 0, 0], [3, "dexterity", 0, 0],
                                       [3, "vitality", 0, 0]],
                         "light": [[1, "item_lightradius", 0, 0]],
                         "allskills": [[1, "item_allskills", 0, 0]]})
    # flags that a table could carry and that must not hide the charm
    ext["uniques"] += [
        {"n": "Hellfire Torch", "code": "cm2", "lvl": 110, "rl": 75, "sp": sp, "dis": dis,
         "props": [["randclassskill", "", 0, cls_max], ["all-stats", "", 10, 20], ["res-all", "", 10, 20],
                   ["light", "", 8, 8]]},
        {"n": "Annihilus", "code": "cm1", "lvl": 110, "rl": 70, "sp": sp, "dis": dis,
         "props": [["allskills", "", 1, 1], ["all-stats", "", 10, 20], ["res-all", "", 10, 20]]}]
    return ext


def _T(**kw):
    b = block()
    b["ext"] = _ext33(**kw)
    return I.ItemTables(b)


def _uid(T, name):
    return next(i for i, u in enumerate(T.ext["uniques"]) if u["n"] == name)


def test_torch_and_annihilus_listed_despite_flags():
    T = _T(dis=1, sp=0)
    names = {u["n"]: u for u in IG.unique_charms(T)}
    assert names["Hellfire Torch"]["ok"] and names["Annihilus"]["ok"]
    assert "created anyway" in names["Hellfire Torch"]["why"]
    assert [u["n"] for u in IG.unique_options(T, "torch")] == ["Hellfire Torch"]
    assert [u["n"] for u in IG.unique_options(T, "hellfire")] == ["Hellfire Torch"]
    labels = [lab for lab, _i in IG.unique_charm_presets(IG.unique_charms(T))]
    assert labels == ["Hellfire Torch", "Annihilus"]
    # a disabled non-charm unique stays refused
    T.ext["uniques"][0]["dis"] = 1
    assert not IG.unique_options(T, "Testbrand")[0]["ok"]


def test_func36_supported_and_needs_val():
    T = _T()
    assert IG.property_supported(T, "randclassskill") == (True, "")
    T.ext["props"]["randclassskill"] = [[36, "item_addclassskills", 0, 0]]
    ok, why = IG.property_supported(T, "randclassskill")
    assert not ok and "val column" in why


@pytest.mark.parametrize("cls", range(8))
def test_each_class_encodes_stat83_param_and_round_trips(cls):
    T = _T()
    it = IG.build_unique(T, _uid(T, "Hellfire Torch"), roll=IG.Roll("max", {0: cls}))
    assert (83, cls, [3]) in it.props and not any(s == 127 for s, _p, _v in it.props)
    back = _reread(T, it)
    assert (83, cls, [3]) in back.props and back.qdata == {"id": _uid(T, "Hellfire Torch")}
    assert f"+3 to {CLASSES[cls]} Skill Levels" in X.prop_lines(T, back.props)
    vals = {s: v[0] for s, _p, v in back.props}
    assert vals[0] == vals[1] == vals[2] == vals[3] == 20 and vals[89] == 8


def test_random_class_and_range_limits():
    T = _T(cls_max=6)
    seen = set()
    for seed in range(60):
        import random
        it = IG.build_unique(T, _uid(T, "Hellfire Torch"), roll=IG.Roll("max", rng=random.Random(seed)))
        seen |= {p for s, p, _v in it.props if s == 83}
    assert seen <= set(range(7)) and len(seen) > 3          # random within 0..6, Warlock not in range
    with pytest.raises(IG.ItemEditError, match="class range 0..6"):
        IG.build_unique(T, _uid(T, "Hellfire Torch"), roll=IG.Roll("max", {0: 7}))


def test_stat83_bit_layout_matches_game_written_amulet():
    """Roka.d2s / Soska.d2s (game-written v105 saves) carry a unique amulet with stat 83
    param 1 value 2; the editor's encoder must reproduce such a record bit for bit."""
    from pathlib import Path
    from hero_editor.d2s import D2S
    T = I.ItemTables(block())
    c = D2S.parse((Path(__file__).parent / "fixtures" / "d2s-rs" / "Roka.d2s").read_bytes())
    blk = I.ItemBlock.parse(bytes(c.tail), T, expansion=True, has_merc=bool(c.merc_id))
    amu = [it for it in blk.player if it.code == "amu" and any(s == 83 for s, _p, _v in it.props)][0]
    assert (83, 1, [2]) in amu.props
    raw = bytes(amu.raw)
    amu.exact = False
    assert I.encode_item(T, amu) == raw


def _client33(env):
    from hero_editor.webapp import create_app
    from conftest import NOT_RUNNING
    app = create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    app.config["TESTING"] = True
    t = dict(env["gd"].t)
    b = block()
    b["ext"] = _ext33()
    t["item_tables"] = b
    t["skill_tabs"] = TAB_NAMES
    app.config["GAMEDATA"] = GameData(t)
    cl = app.test_client()
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    return app, cl, tok, r.headers["Location"].rstrip("/").split("/")[-1]


def test_web_charm_mode_torch_class_picker_and_create(env):
    app, cl, tok, token = _client33(env)
    T = app.config["GAMEDATA"].item_tables
    tid = _uid(T, "Hellfire Torch")
    html = cl.get(f"/edit/{token}?mk=charm&cm=magic", base_url=BASE).get_data(as_text=True)
    assert f'cm=unique&pick={tid}#items">Hellfire Torch<' in html and ">Annihilus<" in html
    html = cl.get(f"/edit/{token}?mk=charm&cm=unique&pick={tid}", base_url=BASE).get_data(as_text=True)
    assert 'class="clspick"' in html and '<option value="">Random class</option>' in html
    for k, n in enumerate(CLASSES):
        assert f'<option value="{k}">+3 to {n} Skill Levels</option>' in html
    assert re.search(r'<select name="v_1">\s*<option value="20">', html)              # attributes, max first
    assert 'name="v_3"' not in html                                                    # light radius fixed
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', html).group(1)
    form = {"csrf": tok, "rev": rev, "kind": "unique", "pick": str(tid), "v_0": "7", "v_1": "15", "v_2": "20",
            "dest": "inventory"}
    pv = cl.post(f"/edit/{token}/items/preview", data=form, base_url=BASE).get_json()
    assert pv["ok"] and "+3 to Warlock Skill Levels" in pv["lines"], pv
    cl.post(f"/edit/{token}/items/create", data=form, base_url=BASE)
    cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE)
    from hero_editor.d2s import D2S
    c = D2S.parse((env["saves"] / "Existing.d2s").read_bytes())
    blk = I.ItemBlock.parse(bytes(c.tail), T, expansion=True, has_merc=bool(c.merc_id))
    torch = [it for it in blk.player if it.code == "cm2"]
    assert len(torch) == 1 and torch[0].quality == 7 and (83, 7, [3]) in torch[0].props
    assert {s: v[0] for s, _p, v in torch[0].props}[0] == 15
    assert __version__.count(".") == 2
