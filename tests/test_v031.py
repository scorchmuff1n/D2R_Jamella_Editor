"""v0.3.1: searchable pickers, the direct Create panel, runeword bases (Malice on claws),
game-legal base bonuses (AutoMagic / StaffMods / superior), advanced properties and
click-to-edit item actions. Synthetic tables only (no game text)."""
import copy
import re

import pytest

from item_fixture import block
from test_m3 import BASE, _csrf, _ext, _reread
from hero_editor import __version__
from hero_editor import itemgen as IG
from hero_editor import items as I
from hero_editor import itemtext as X
from hero_editor.gamedata import GameData

ASS_SKILLS = {"251": ("Fire Blast", 1), "252": ("Claw Mastery", 2), "253": ("Psychic Hammer", 2),
              "264": ("Cloak of Shadows", 2), "278": ("Venom", 2), "254": ("Tiger Strike", 3)}


def _block31(lead_none=True):
    b = block()
    it, ty = b["items"], b["types"]
    claw = copy.deepcopy(it["ktr"])
    claw.update(n="Claws", lv=1, gs=3, ap=0)                         # h2h: no StaffMods
    it["clw"] = claw
    feral = copy.deepcopy(it["ktr"])
    feral.update(n="Feral Claws", t="h2h2", lv=50, gs=3, tier="elite", ap=0)
    it["7lw"] = feral
    eth = copy.deepcopy(it["r01"])
    eth.update(n="Eth Rune", lv=15, rl=15)
    it["r05"] = eth
    it["ob1"] = dict(it["ob1"], ap=303)
    ty["h2h"] = dict(ty["h2h"], sm="")
    h2 = copy.deepcopy(ty["h2h"])
    h2.update(n="Hand to Hand 2", eq=["h2h"], sm="ass")
    ty["h2h2"] = h2
    b["ext"] = ext = _ext()
    ext["props"].update({"t-ias": [[1, "item_fasterattackrate", 0, 0]], "t-mana": [[1, "maxmana", 0, 0]]})
    ext["runewords"].append({"id": 41, "key": "RunewordMalice", "row": 1, "n": "Malice", "ok": 1, "it": ["mele"],
                             "et": [], "runes": ["r06", "r01", "r05"], "props": [["t-ed", "", 33, 33]]})
    rows = [{"n": "Testsnake", "grp": 303, "lv": 1, "rl": 1, "mods": [["t-mana", "", 5, 10]], "it": ["orb"],
             "et": [], "fr": 0, "cls": "", "sp": 1, "rare": 0, "ml": 0},
            {"n": "Testwyrm", "grp": 303, "lv": 30, "rl": 20, "mods": [["t-mana", "", 11, 20]], "it": ["orb"],
             "et": [], "fr": 0, "cls": "", "sp": 1, "rare": 0, "ml": 0},
            {"n": "Testother", "grp": 999, "lv": 1, "rl": 1, "mods": [["t-str", "", 1, 2]], "it": ["weap"],
             "et": [], "fr": 0, "cls": "", "sp": 1, "rare": 0, "ml": 0}]
    ext["automagic"] = ([None] if lead_none else []) + rows
    ext["quality"] = [{"mods": [["t-ed", "", 5, 15]], "cats": ["weapon"]},
                      {"mods": [["t-def", "", 1, 3]], "cats": ["armor", "shield"]}]
    for k, (n, page) in ASS_SKILLS.items():
        ext["skills"][k] = {"k": n, "n": n, "cls": "ass", "page": page, "row": 1, "col": 1, "rl": 1, "req": []}
    return b


@pytest.fixture
def T31():
    return I.ItemTables(_block31())


# ------------------------------------------------------------------ runeword bases
def test_malice_valid_bases_are_claws_with_three_sockets(T31):
    rid = 41
    codes = {b["code"] for b in IG.runeword_bases(T31, rid)}
    assert {"clw", "7lw"} <= codes and "rin" not in codes and "cap" not in codes
    assert "ktr" not in codes                                          # Katar: max 2 sockets < 3 runes
    it = IG.build_runeword(T31, rid, "7lw", ilvl=85)
    assert it.runeword and it.sockets == 3 and it.flags & I.F_SOCKETED
    assert [ch.code for ch in it.children] == ["r06", "r01", "r05"]
    assert X.item_name(T31, it)[0] == "Malice"
    back = _reread(T31, it)
    assert back.rw_id == 41 and [c.code for c in back.children] == ["r06", "r01", "r05"]


def test_runeword_with_superior_ethereal_and_claw_skills(T31):
    it = IG.build_runeword(T31, 41, "7lw", ilvl=85, ethereal=True, superior=True,
                           bonuses={"sup_row": 0, "staff": [(252, 3), (278, 2)],
                                    "extra": [(93, 0, [20])]}, roll=IG.Roll("max"))
    back = _reread(T31, it)
    assert back.quality == 3 and back.ethereal and back.qdata == {"file": 0} and back.runeword
    p = {(s, q): v for s, q, v in back.props}
    assert p[(107, 252)] == [3] and p[(107, 278)] == [2] and p[(93, 0)] == [20]
    assert p[(17, 0)] == [15, 15]


# ------------------------------------------------------------------ base bonuses from the tables
def test_claw_staffmods_from_tables(T31):
    assert IG.base_options(T31, "clw")["staff_skills"] == []          # h2h has no StaffMods
    assert IG.base_options(T31, "clw")["auto"] == []                  # claws have no auto prefix
    bo = IG.base_options(T31, "7lw")
    assert bo["staff_class"] == "ass" and {s["id"] for s in bo["staff_skills"]} == {int(k) for k in ASS_SKILLS}
    assert bo["staff_max"] == 3 and bo["staff_lvl"] == 3
    with pytest.raises(I.ItemEditError, match="cannot carry class skills"):
        IG.build_base(T31, "clw", staff=[(252, 1)])
    with pytest.raises(I.ItemEditError, match="at most 3"):
        IG.build_base(T31, "7lw", staff=[(251, 1), (252, 1), (253, 1), (278, 1)])
    with pytest.raises(I.ItemEditError, match="1..3"):
        IG.build_base(T31, "7lw", staff=[(252, 4)])
    with pytest.raises(I.ItemEditError, match="not a ass skill"):
        IG.build_base(T31, "7lw", staff=[(36, 1)])                    # a sorceress skill


@pytest.mark.parametrize("lead_none,first_id", [(True, 1), (False, 1)])
def test_automagic_options_and_row_ids(lead_none, first_id):
    T = I.ItemTables(_block31(lead_none))
    opts = IG.automagic_options(T, "ob1")
    assert [o["n"] for o in opts] == ["Testsnake", "Testwyrm"]       # only group 303, only orb types
    assert opts[0]["id"] == first_id and opts[1]["id"] == first_id + 1
    assert opts[0]["mods"][0]["lo"] == 5 and opts[0]["mods"][0]["hi"] == 10
    it = IG.build_base(T, "ob1", auto_id=opts[1]["id"], roll=IG.Roll("min"))
    back = _reread(T, it)
    assert back.class_affix == opts[1]["id"] and {s: v for s, _p, v in back.props}[9] == [11]
    with pytest.raises(I.ItemEditError, match="not a legal base bonus"):
        IG.build_base(T, "7lw", auto_id=opts[0]["id"])


def test_superior_ethereal_round_trip_and_reapply(T31):
    white = IG.build_base(T31, "7lw", ilvl=85)
    assert white.quality == 2 and not white.ethereal
    sup = IG.apply_bonuses(T31, white, superior=True, sup_row=0, staff=[(253, 2)], ethereal=True,
                           roll=IG.Roll("max", {IG.SUP_OFFSET: 9}))
    back = _reread(T31, sup)
    assert back.quality == 3 and back.ethereal and back.qdata == {"file": 0}
    assert {(s, p): v for s, p, v in back.props}[(17, 0)] == [9, 9]
    assert back.max_dur == white.max_dur // 2 + 1
    cur = IG.current_bonuses(T31, back)
    assert cur["superior"] and cur["sup_row"] == 0 and cur["staff"] == [(253, 2)] and cur["vals"][100] == 9
    plain = IG.apply_bonuses(T31, back, superior=False, staff=[], ethereal=False)
    again = _reread(T31, plain)
    assert again.quality == 2 and not again.ethereal and again.props == [] and again.max_dur == white.max_dur
    with pytest.raises(I.ItemEditError, match="does not apply"):
        IG.build_base(T31, "7lw", superior=True, sup_row=1)          # armor row on a weapon


def test_advanced_property_round_trip(T31):
    it = IG.build_base(T31, "clw", extra=[(93, 0, [20])])
    back = _reread(T31, it)
    assert back.props == [(93, 0, [20])] and back.quality == 2
    sup = IG.build_base(T31, "7lw", superior=True, sup_row=0)
    added = IG.set_props(T31, sup, list(sup.props) + [(93, 0, [40])], allow_any=True)
    assert (93, 0, [40]) in _reread(T31, added).props
    with pytest.raises(I.ItemEditError):
        IG.set_props(T31, sup, list(sup.props) + [(93, 0, [40])])     # not without allow_any


def test_sockets_unsocket_duplicate_and_make_runeword(T31):
    base = IG.build_base(T31, "7lw", ilvl=85, staff=[(252, 3)])
    s3 = IG.set_sockets(T31, base, 3)
    assert s3.sockets == 3 and _reread(T31, s3).sockets == 3
    with pytest.raises(I.ItemEditError):
        IG.set_sockets(T31, base, 9)
    filled = IG.socket_into(T31, s3, I.build_item(T31, "r01"))
    filled = IG.socket_into(T31, filled, I.build_item(T31, "r06"))
    rest, out = IG.unsocket_at(T31, filled, 0)
    assert out.code == "r01" and [c.code for c in rest.children] == ["r06"] and rest.children[0].x == 0
    rest, _ = IG.unsocket_at(T31, rest, 0)
    assert {r["id"] for r in IG.runewords_for(T31, rest)} >= {41}
    rw = IG.make_runeword(T31, rest, 41)
    assert rw.runeword and [c.code for c in rw.children] == ["r06", "r01", "r05"]
    assert (107, 252, [3]) in rw.props                               # base bonuses kept
    two = IG.set_sockets(T31, base, 2)
    with pytest.raises(I.ItemEditError, match="exactly 3"):
        IG.make_runeword(T31, two, 41)
    dup = IG.duplicate(T31, rw)
    assert dup.guid != rw.guid and all(c.compact for c in dup.children)    # runes are simple items (no GUID)
    assert _reread(T31, dup).rw_id == 41


# ------------------------------------------------------------------ web
def _client31(env):
    from hero_editor.webapp import create_app
    from conftest import NOT_RUNNING
    app = create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    app.config["TESTING"] = True
    t = dict(env["gd"].t)
    t["item_tables"] = _block31()
    app.config["GAMEDATA"] = GameData(t)
    cl = app.test_client()
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    return app, cl, tok, r.headers["Location"].rstrip("/").split("/")[-1]


def _rev(html):
    return re.search(r'name="rev" value="([0-9a-f]+)"', html).group(1)


def test_pickers_render_on_every_create_mode(env):
    _app, cl, _tok, token = _client31(env)
    for mk in ("runeword", "unique", "set", "magic", "base", "misc"):
        html = cl.get(f"/edit/{token}?mk={mk}", base_url=BASE).get_data(as_text=True)
        assert re.search(r'<select[^>]*class="[^"]*combo', html), mk
        assert "data-k=" in html and "data-meta=" in html, mk
    html = cl.get(f"/edit/{token}?mk=runeword&pick=41", base_url=BASE).get_data(as_text=True)
    opts = re.findall(r'<option value="([^"]+)"[^>]*data-k="[^"]*"', html)
    assert "7lw" in opts and "clw" in opts and "rin" not in opts
    html = cl.get(f"/edit/{token}?mk=runeword&pick=41&base=7lw", base_url=BASE).get_data(as_text=True)
    assert "Venom" in html and "Claw Mastery" in html and 'name="sk"' in html and 'data-max="3"' in html
    assert "non-standard, may not survive in game" in html
    html = cl.get(f"/edit/{token}?mk=runeword&pick=41&base=clw", base_url=BASE).get_data(as_text=True)
    assert "Venom" not in html
    assert f"editor v{__version__}" in html and __version__.count(".") == 2
    for marker in ('id="ctxmenu"', 'id="actform"', "Make runeword", "Duplicate", "Esc", "Del"):
        assert marker in html, marker


def test_web_preview_create_edit_duplicate_move(env):
    app, cl, tok, token = _client31(env)
    page = cl.get(f"/edit/{token}?mk=runeword&pick=41&base=7lw", base_url=BASE).get_data(as_text=True)
    form = {"csrf": tok, "rev": _rev(page), "kind": "runeword", "pick": "41", "base": "7lw", "quality": "superior",
            "sup_row": "0", "sk": ["252", "278"], "skl_252": "3", "skl_278": "2", "adv_stat_0": "93",
            "adv_v0_0": "20", "roll": "max", "ilvl": "85", "dest": "inventory"}
    pv = cl.post(f"/edit/{token}/items/preview", data=form, base_url=BASE).get_json()
    assert pv["ok"] and pv["title"] == "Malice" and len(pv["children"]) == 3
    assert pv["children"][1:] == ["El Rune", "Eth Rune"]
    cl.post(f"/edit/{token}/items/create", data=form, base_url=BASE)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Created Malice" in html
    # a white claw: base bonuses, advanced property, duplicate and move
    form2 = {"csrf": tok, "rev": _rev(html), "kind": "base", "base": "clw", "quality": "normal", "roll": "max",
             "ilvl": "40", "dest": "stash"}
    r = cl.post(f"/edit/{token}/items/create", data=form2, base_url=BASE)
    uid = int(re.search(r"sel=(\d+)", r.headers["Location"]).group(1))
    html = cl.get(r.headers["Location"], base_url=BASE).get_data(as_text=True)
    assert 'id="itemedit"' in html and "Claws" in html, r.headers["Location"]
    assert re.search(r'class="it [^"]*\bsel"[^>]*data-uid="%d"' % uid, html)
    T = app.config["GAMEDATA"].item_tables
    cl.post(f"/edit/{token}/items/{uid}/props", data={"csrf": tok, "rev": _rev(html), "action": "add", "stat": "93",
                                                       "v0": "30", "sel": uid}, base_url=BASE)
    html = cl.get(f"/edit/{token}?sel={uid}", base_url=BASE).get_data(as_text=True)
    assert "non-standard property list" in html
    cl.post(f"/edit/{token}/items/{uid}/base", data={"csrf": tok, "rev": _rev(html), "quality": "superior",
                                                      "sup_row": "0", "ethereal": "1", "roll": "min"}, base_url=BASE)
    html = cl.get(f"/edit/{token}?sel={uid}", base_url=BASE).get_data(as_text=True)
    assert "base bonuses of" in html.lower() or "Quality / base bonuses" in html
    cl.post(f"/edit/{token}/items/{uid}/duplicate", data={"csrf": tok, "rev": _rev(html)}, base_url=BASE)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Duplicated" in html
    cl.post(f"/edit/{token}/items/{uid}/move", data={"csrf": tok, "rev": _rev(html), "page": "stash", "x": "8",
                                                      "y": "8"}, base_url=BASE)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "(8,8)" in html
    cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE)
    from hero_editor.d2s import D2S, MODE_LOD
    c = D2S.parse((env["saves"] / "Existing.d2s").read_bytes())
    blk = I.ItemBlock.parse(bytes(c.tail), T, expansion=c.mode >= MODE_LOD, has_merc=bool(c.merc_id))
    claws = [it for it in blk.player if it.code == "clw"]
    assert len(claws) == 2 and all(it.quality == 3 and it.ethereal for it in claws)
    assert all((93, 0, [30]) in it.props for it in claws)
    assert len({it.guid for it in claws}) == 2
    mal = [it for it in blk.player if it.runeword]
    assert len(mal) == 1 and (107, 278, [2]) in mal[0].props and (93, 0, [20]) in mal[0].props
