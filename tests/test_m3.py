"""Milestone 3: quality items, property lists, sockets/runewords, equipment/belt/merc,
round-trip safety, skills, rename and the tabbed UI."""
import random
import re
from pathlib import Path

import pytest

from conftest import NOT_RUNNING
from item_fixture import block
from hero_editor import equip as E
from hero_editor import itemgen as IG
from hero_editor import items as I
from hero_editor import itemtext as X
from hero_editor import rules as R
from hero_editor.d2s import D2S, MODE_LOD
from hero_editor.gamedata import GameData
from hero_editor import __version__

FIX = Path(__file__).parent / "fixtures"
ALL = sorted(FIX.glob("*.d2s")) + sorted((FIX / "d2s-rs").glob("*.d2s"))
RNG = random.Random(7)


# ------------------------------------------------------------------ synthetic extended tables
def _ext():
    """Invented affix / unique / set / runeword rows in the cache format (no game text)."""
    props = {
        "t-str": [[1, "strength", 0, 0]], "t-dex": [[1, "dexterity", 0, 0]], "t-life": [[1, "maxhp", 0, 0]],
        "t-ed": [[7, "", 0, 0]], "t-def": [[1, "armorclass", 0, 0]],
        "t-skill": [[21, "item_singleskill", 0, 0]], "t-charged": [[19, "item_charged_skill", 0, 0]],
        "t-ctc": [[11, "item_skillonattack", 0, 0]], "t-allres": [[1, "fireresist", 0, 0], [3, "lightresist", 0, 0],
                                                                 [3, "coldresist", 0, 0], [3, "poisonresist", 0, 0]],
        "t-fire": [[15, "firemindam", 0, 0], [16, "firemaxdam", 0, 0]],
    }
    aff = lambda n, grp, mods, it, rare=1: {"n": n, "sp": 1, "rare": rare, "lv": 1, "ml": 0, "rl": 1, "cls": "",
                                             "grp": grp, "fr": 0, "mods": mods, "it": it, "et": []}
    prefix = [None, aff("Testbright", 1, [["t-str", "", 5, 10]], ["ring", "amul", "char", "jewl", "weap", "armo"]),
              aff("Testsharp", 2, [["t-ed", "", 20, 40]], ["weap"]),
              aff("Testbrighter", 1, [["t-str", "", 11, 15]], ["ring", "amul"])]
    suffix = [aff("of Zero", 9, [["t-life", "", 1, 1]], ["ring"]),
              aff("of Testvigor", 3, [["t-life", "", 10, 20]], ["ring", "amul", "char", "jewl", "armo"]),
              aff("of Testnimble", 4, [["t-dex", "", 3, 6]], ["ring", "amul", "char"], rare=0)]
    rare_names = [None, {"n": "Testdoom", "k": "p", "it": ["ring", "amul"], "et": []},
                  {"n": "Testcoil", "k": "s", "it": ["ring", "amul"], "et": []}]
    uniques = [{"n": "Testbrand", "code": "lsd", "lvl": 20, "rl": 15, "sp": 1, "dis": 0,
                "props": [["t-ed", "", 100, 150], ["t-str", "", 10, 10], ["t-fire", "", 5, 12],
                          ["t-charged", "Fire Bolt", 20, 5], ["t-ctc", "Fire Bolt", 10, 3]]},
               {"n": "Testband", "code": "rin", "lvl": 30, "rl": 25, "sp": 1, "dis": 0,
                "props": [["t-allres", "", 10, 20], ["t-skill", "Fire Bolt", 1, 1]]}]
    setitems = [{"n": "Testhelm", "set": "Testset", "sn": "Testset", "code": "cap", "lvl": 5, "rl": 3, "sp": 1,
                 "dis": 0, "af": 1, "props": [["t-def", "", 15, 15], ["t-life", "", 20, 30]],
                 "aprops": [[["t-str", "", 5, 5]], [], [], [], []]}]
    runewords = [{"id": 40, "key": "RunewordTest", "row": 0, "n": "Testword", "ok": 1, "it": ["weap"], "et": [],
                  "runes": ["r08", "r09"], "props": [["t-ed", "", 50, 50], ["t-dex", "", 7, 7]]}]
    skills = {"36": {"k": "Fire Bolt", "n": "Fire Bolt", "cls": "sor", "page": 1, "row": 1, "col": 2, "rl": 1, "req": []}}
    return {"props": props, "prefix": prefix, "suffix": suffix, "rare_names": rare_names, "uniques": uniques,
            "setitems": setitems, "sets": {}, "runewords": runewords, "gems": {}, "skills": skills, "automagic": []}


@pytest.fixture
def T():
    return I.ItemTables(block())


@pytest.fixture
def TX():
    b = block()
    b["ext"] = _ext()
    return I.ItemTables(b)


def _blk(c, T):
    return I.ItemBlock.parse(bytes(c.tail), T, expansion=c.mode >= MODE_LOD, has_merc=bool(c.merc_id))


def _walk(lst):
    for it in lst:
        yield it
        yield from _walk(it.children)


def _reread(T, it):
    data = it.serialize()
    back, end = I.read_item(data, 0, T)
    assert end == len(data)
    return back


# ------------------------------------------------------------------ round trip
@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_every_fixture_item_reencodes_byte_identical(path, T):
    c = D2S.parse(path.read_bytes())
    blk = _blk(c, T)
    assert blk.to_tail() == bytes(c.tail)
    items = list(_walk(blk.player + blk.merc_items + blk.corpse + blk.golem))
    for it in items:
        assert it.exact, (path.name, it.code)
        assert I.encode_item(T, it) == it.raw


def test_d2s_rs_saves_have_quality_items_and_merc(T):
    c = D2S.parse((FIX / "d2s-rs" / "ChaosSC.d2s").read_bytes())
    blk = _blk(c, T)
    qualities = {it.quality for it in blk.player}
    assert {4, 5, 6, 7} <= qualities or {4, 7} <= qualities
    assert any(it.runeword for it in blk.player)
    assert blk.merc is not None and len(blk.merc_items) == 3
    assert all(it.uid >= I.MERC_UID_BASE for it in blk.merc_items)
    assert blk.rest == bytes(c.tail)[len(bytes(c.tail)) - len(blk.rest):]
    assert E.merc_act(c.merc_type) == 2


# ------------------------------------------------------------------ generation
def test_unique_rolls_max_min_fixed_and_validates(TX):
    it = IG.build_unique(TX, 0)
    assert it.quality == 7 and it.qdata == {"id": 0} and it.exact
    props = {sid: (p, v) for sid, p, v in it.props}
    assert props[17][1] == [150, 150]                      # enhanced damage (grouped 17/18) at max
    assert props[0][1] == [10]
    assert props[48][1] == [5, 12] or props[48][1][0] == 5   # fire min/max grouped
    assert props[204][0] == (36 << 6) | 5 and props[204][1] == [(20 << 8) | 20]   # charges
    assert props[195][0] == (36 << 6) | 3 and props[195][1] == [10]               # chance to cast
    lo = IG.build_unique(TX, 0, roll=IG.Roll("min"))
    assert {s: v for s, _p, v in lo.props}[17] == [100, 100]
    fx = IG.build_unique(TX, 0, roll=IG.Roll("max", {0: 123}))
    assert {s: v for s, _p, v in fx.props}[17] == [123, 123]
    with pytest.raises(I.ItemEditError):
        IG.build_unique(TX, 0, roll=IG.Roll("max", {0: 151}))
    back = _reread(TX, it)
    assert back.props == it.props and back.quality == 7


def test_unique_ring_gets_gfx_and_allres(TX):
    it = IG.build_unique(TX, 1, roll=IG.Roll("random", rng=RNG))
    sids = {s for s, _p, _v in it.props}
    assert {39, 41, 43, 45} <= sids and 107 in sids
    assert it.gfx is not None
    assert X.item_name(TX, it)[0] == "Testband"


def test_set_item_mask_zero_like_game(TX):
    it = IG.build_set(TX, 0)
    assert it.quality == 5 and it.set_mask == 0 and it.set_props == [] and it.exact
    assert it.defense is not None
    assert X.item_name(TX, it) == ("Testhelm", "Testset")


def test_magic_affixes_types_and_ids(TX):
    it = IG.build_magic(TX, "rin", 1, 1)
    assert it.quality == 4 and it.qdata == {"prefix": 1, "suffix": 1}
    assert X.item_name(TX, it)[0] == "Testbright Ring of Testvigor"
    with pytest.raises(I.ItemEditError, match="cannot roll"):
        IG.build_magic(TX, "rin", 2, 0)                    # weapon-only prefix on a ring
    with pytest.raises(I.ItemEditError):
        IG.build_magic(TX, "rin", 0, 0)
    ids = [o["id"] for o in IG.affix_options(TX, "rin", "suffix")]
    assert 0 not in ids                                     # suffix id 0 means "none" in the save


def test_rare_and_crafted(TX):
    it = IG.build_rare(TX, "rin", 1, 2, [1, 1, 0, 0, 0, 0], roll=IG.Roll("max"))
    assert it.quality == 6 and X.item_name(TX, it)[0] == "Testdoom Testcoil"
    assert _reread(TX, it).qdata == it.qdata
    with pytest.raises(I.ItemEditError, match="same affix group"):
        IG.build_rare(TX, "rin", 1, 2, [1, 0, 3, 0, 0, 0])
    with pytest.raises(I.ItemEditError, match="rare"):
        IG.build_rare(TX, "rin", 1, 2, [0, 2, 0, 0, 0, 0])  # magic-only suffix
    cr = IG.build_rare(TX, "amu", 1, 2, [0] * 6, crafted=True, extra_props=[(0, 0, [10])])
    assert cr.quality == 8 and (0, 0, [10]) in cr.props


def test_runeword_children_and_id(TX):
    bases = [b["code"] for b in IG.runeword_bases(TX, 40)]
    assert "lsd" in bases and "cap" not in bases
    it = IG.build_runeword(TX, 40, "lsd", ilvl=40)
    assert it.runeword and it.rw_id == 40 and it.sockets == 2
    assert [ch.code for ch in it.children] == ["r08", "r09"]
    assert all(ch.mode == I.MODE_SOCKETED for ch in it.children)
    assert {s for s, _p, _v in it.rw_props} == {2, 17}
    assert X.item_name(TX, it)[0] == "Testword"
    with pytest.raises(I.ItemEditError):
        IG.build_runeword(TX, 40, "cap")


def test_property_encode_decode_and_bit_ranges(TX):
    it = IG.build_magic(TX, "rin", 1, 0)
    lo, hi, _p = IG.stat_range(TX, 0)
    s = TX.stat(0)
    assert (lo, hi) == (-s["a"], (1 << s["b"]) - 1 - s["a"])
    new = IG.set_props(TX, it, [(0, 0, [hi]), (7, 0, [lo])])
    back = _reread(TX, new)
    assert back.props == [(0, 0, [hi]), (7, 0, [lo])]
    with pytest.raises(I.ItemEditError, match="outside"):
        IG.set_props(TX, it, [(0, 0, [hi + 1])])
    with pytest.raises(I.ItemEditError):
        IG.set_props(TX, IG.build_unique(TX, 1), [(0, 0, [1])])   # uniques are not freely editable
    lines = X.prop_lines(TX, new.props)
    assert len(lines) == 2


def test_socket_and_unsocket(TX, T):
    base = I.build_item(TX, "lsd", sockets=3, ilvl=40)
    one = IG.socket_into(TX, base, I.build_item(TX, "r10"))
    two = IG.socket_into(TX, one, I.build_item(TX, "gpw"))
    assert [c.code for c in two.children] == ["r10", "gpw"] and two.socketed_count == 2
    assert [c.x for c in two.children] == [0, 1]
    back = _reread(TX, two)
    assert back.socketed_count == 2
    parent, child = IG.unsocket_last(TX, two)
    assert child.code == "gpw" and len(parent.children) == 1
    with pytest.raises(I.ItemEditError):
        IG.socket_into(TX, I.build_item(TX, "cap"), I.build_item(TX, "r10"))


# ------------------------------------------------------------------ equipment / belt / merc
def _barb(T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    return c, _blk(c, T)


def test_game_layouts_pass_the_rules(T):
    for path in ALL:
        c = D2S.parse(path.read_bytes())
        blk = _blk(c, T)
        assert E.check_layout(T, blk, c.class_name, c.merc_type) == [], path.name
        for who in ("player", "merc") if blk.merc is not None else ("player",):
            for slot, it in E.equipped(blk, who).items():
                E.check_equip(T, blk, it, slot, who=who, char_class=c.class_name, merc_type=c.merc_type)


def test_equip_unequip_and_hand_rules(T):
    c, blk = _barb(T)
    old = bytes(c.tail)
    axe = E.equipped(blk)[4]
    E.unequip(T, blk, axe.uid, I.PAGE_STASH)
    assert blk.by_uid(axe.uid).mode == I.MODE_STORED
    shield = E.equipped(blk)[5]
    with pytest.raises(I.ItemEditError, match="right hand"):
        E.equip(T, blk, shield.uid, 4, char_class="Barbarian")
    blk.add(T, I.build_item(T, "2hs"), I.PAGE_STASH)
    two = blk.player[-1]
    # a barbarian may one-hand a 1-or-2-handed sword, so the shield may stay
    E.equip(T, blk, two.uid, 4, char_class="Barbarian")
    E.unequip(T, blk, two.uid, I.PAGE_STASH)
    with pytest.raises(I.ItemEditError, match="two-handed"):
        E.equip(T, blk, two.uid, 4, char_class="Paladin")
    blk.add(T, I.build_item(T, "ob1"), I.PAGE_STASH)
    with pytest.raises(I.ItemEditError, match="another class"):
        E.equip(T, blk, blk.player[-1].uid, 4, char_class="Barbarian")
    with pytest.raises(I.ItemEditError, match="cannot be worn"):
        E.equip(T, blk, axe.uid, 1, char_class="Barbarian")
    E.equip(T, blk, axe.uid, 11, char_class="Barbarian")        # swap weapon slot
    assert blk.by_uid(axe.uid).body == 11 and blk.by_uid(axe.uid).x == 11
    tail = I.checked_tail(T, old, blk, expansion=True, has_merc=False, touched_uids={axe.uid})
    re_blk = I.ItemBlock.parse(tail, T)
    assert any(it.mode == 1 and it.body == 11 and it.code == "hax" for it in re_blk.player)


def test_bow_quiver_and_dual_wield(T):
    c, blk = _barb(T)
    for code in ("sbw", "aqv", "cqv", "ktr"):
        blk.add(T, I.build_item(T, code), I.PAGE_STASH)
    sbw, aqv, cqv, ktr = blk.player[-4:]
    E.equip(T, blk, sbw.uid, 11, char_class="Amazon")
    with pytest.raises(I.ItemEditError):
        E.equip(T, blk, cqv.uid, 12, char_class="Amazon")      # bolts with a bow
    E.equip(T, blk, aqv.uid, 12, char_class="Amazon")
    axe = E.equipped(blk)[4]
    E.unequip(T, blk, axe.uid, I.PAGE_STASH)
    shield = E.equipped(blk)[5]
    E.unequip(T, blk, shield.uid, I.PAGE_STASH)
    E.equip(T, blk, axe.uid, 4, char_class="Barbarian")
    blk.add(T, I.build_item(T, "hax"), I.PAGE_STASH)
    E.equip(T, blk, blk.player[-1].uid, 5, char_class="Barbarian")    # barbarian dual wield
    E.unequip(T, blk, blk.player[-1].uid if blk.player[-1].mode == 1 else E.equipped(blk)[5].uid, I.PAGE_STASH)
    blk.add(T, I.build_item(T, "hax"), I.PAGE_STASH)
    with pytest.raises(I.ItemEditError, match="each hand"):
        E.equip(T, blk, blk.player[-1].uid, 5, char_class="Sorceress")
    E.unequip(T, blk, sbw.uid, I.PAGE_STASH)
    E.unequip(T, blk, aqv.uid, I.PAGE_STASH)
    E.equip(T, blk, ktr.uid, 11, char_class="Assassin")
    blk.add(T, I.build_item(T, "ktr"), I.PAGE_STASH)
    E.equip(T, blk, blk.player[-1].uid, 12, char_class="Assassin")      # two claws


def test_belt_capacity_and_placement(T):
    c, blk = _barb(T)
    assert E.belt_capacity(T, blk) == 4                    # no belt worn: one row
    blk.add(T, I.build_item(T, "hp1"), I.PAGE_STASH)
    pot = blk.player[-1]
    with pytest.raises(I.ItemEditError, match="full"):
        E.put_in_belt(T, blk, pot.uid)
    blk.add(T, I.build_item(T, "zmb"), I.PAGE_STASH)
    E.equip(T, blk, blk.player[-1].uid, 8, char_class="Barbarian")
    assert E.belt_capacity(T, blk) == 16
    moved = E.put_in_belt(T, blk, pot.uid)
    assert moved.mode == I.MODE_BELT and moved.x == 4
    with pytest.raises(I.ItemEditError, match="occupied"):
        blk.add(T, I.build_item(T, "hp1"), I.PAGE_STASH)
        E.put_in_belt(T, blk, blk.player[-1].uid, 4)
    blk.add(T, I.build_item(T, "hax"), I.PAGE_STASH)
    with pytest.raises(I.ItemEditError, match="cannot be placed in the belt"):
        E.put_in_belt(T, blk, blk.player[-1].uid)
    belt = E.equipped(blk)[8]
    with pytest.raises(I.ItemEditError, match="upper belt rows"):
        E.unequip(T, blk, belt.uid, I.PAGE_STASH)


def test_merc_equip_rules_and_guard(T):
    c = D2S.parse((FIX / "d2s-rs" / "ChaosSC.d2s").read_bytes())
    old = bytes(c.tail)
    blk = _blk(c, T)
    kw = {"who": "merc", "char_class": c.class_name, "merc_type": c.merc_type}
    helm = E.equipped(blk, "merc")[1]
    weapon = E.equipped(blk, "merc")[4]
    E.unequip(T, blk, weapon.uid, I.PAGE_STASH)
    assert blk.owner(weapon.uid) == "player"
    blk.add(T, I.build_item(T, "lsd"), I.PAGE_STASH)
    with pytest.raises(I.ItemEditError, match="polearms"):
        E.equip(T, blk, blk.player[-1].uid, 4, **kw)
    with pytest.raises(I.ItemEditError, match="helm, body armor"):
        E.equip(T, blk, blk.player[-1].uid, 6, **kw)
    E.equip(T, blk, weapon.uid, 4, **kw)
    assert blk.owner(weapon.uid) == "merc"
    tail = I.checked_tail(T, old, blk, expansion=True, has_merc=True, touched_uids={weapon.uid})
    assert len(I.ItemBlock.parse(tail, T, expansion=True, has_merc=True).merc_items) == 3
    # tampering with an untouched merc item is caught
    raw = bytearray(helm.raw)
    raw[9] ^= 0x04
    blk.merc = [I.Item(**{**helm.__dict__, "raw": bytes(raw)}) if i is helm else i for i in blk.merc]
    with pytest.raises(I.ItemEditError):
        I.checked_tail(T, old, blk, expansion=True, has_merc=True, touched_uids={weapon.uid})


def test_edited_item_needs_edited_uid(TX):
    c, blk = _barb(TX)
    old = bytes(c.tail)
    blk.add(TX, IG.build_magic(TX, "rin", 1, 1), I.PAGE_STASH)
    tail = I.checked_tail(TX, old, blk, expansion=True, has_merc=False)
    c.tail = bytearray(tail)
    old2 = bytes(c.tail)
    blk2 = _blk(c, TX)
    ring = blk2.player[-1]
    blk2.replace(ring.uid, IG.set_props(TX, ring, [(0, 0, [3])]))
    with pytest.raises(I.ItemEditError, match="untouched"):
        I.checked_tail(TX, old2, blk2, expansion=True, has_merc=False)
    tail2 = I.checked_tail(TX, old2, blk2, expansion=True, has_merc=False, edited_uids={ring.uid})
    d = I.diff_blocks(I.ItemBlock.parse(old2, TX), I.ItemBlock.parse(tail2, TX))
    assert len(d["edited"]) == 1 and not d["added"] and not d["deleted"]


# ------------------------------------------------------------------ skills / rename / tabs
def test_set_skills_and_points(template_bytes):
    gd = GameData()
    c = R.create_from_template(template_bytes, gd, name="Skilly", class_id=1, hardcore=False, mode=3)
    R.apply_edits(c, gd, level=30)
    notes = R.set_skills(c, gd, [1] * 30)
    assert list(c.skills) == [1] * 30
    assert c.get_stat("SkillPoints") == max(0, R.earned_points(c, gd)["skill"] - 30)
    with pytest.raises(Exception):
        R.set_skills(c, gd, [100] + [0] * 29)
    notes = R.set_skills(c, gd, [25] + [0] * 29)
    assert any("20" in n for n in notes)


def test_class_skills_fallback_grid():
    sk = GameData().class_skills("Sorceress")
    assert len(sk) == 30 and {s["tree"] for s in sk} == {0, 1, 2}
    assert len({(s["tree"], s["row"], s["col"]) for s in sk}) == 30


BASE = "http://127.0.0.1:8765"


def _client(env, with_items=True):
    from hero_editor.webapp import create_app
    import hero_editor.webapp as W
    app = create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    app.config["TESTING"] = True
    if with_items:
        t = dict(env["gd"].t)
        b = block()
        b["ext"] = _ext()
        t["item_tables"] = b
        app.config["GAMEDATA"] = GameData(t)
    return app, app.test_client()


def _csrf(cl):
    html = cl.get("/", base_url=BASE).get_data(as_text=True)
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


TABS = ("stats", "skills", "items", "waypoints", "quests", "merc")


def test_each_tab_renders_view_and_edit(env):
    app, cl = _client(env)
    html = cl.get("/view/Existing.d2s", base_url=BASE).get_data(as_text=True)
    for t in TABS:
        assert f'id="tab-{t}"' in html and f'data-tab="{t}"' in html
    assert "File info" in html and "Stat Points Left" in html and "Skill Points Remaining" in html
    assert "app.js" in html and "http://" not in html.replace(BASE, "")   # no external assets
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    token = r.headers["Location"].rstrip("/").split("/")[-1]
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    for t in TABS:
        assert f'id="tab-{t}"' in html
    for label in ("Save", "Reload", "Close", "Open…", "Level 99", "Max", "Rename", "Set all"):
        assert label in html, label
    assert "checksum" in html and f"editor v{__version__}" in html
    for mk in ("unique", "set", "runeword", "magic", "rare", "crafted"):
        page = cl.get(f"/edit/{token}?mk={mk}&base=rin&pick=0", base_url=BASE).get_data(as_text=True)
        assert 'class="on" href' in page and "Create item" in page


def test_web_create_unique_skills_rename_save(env):
    app, cl = _client(env)
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    token = r.headers["Location"].rstrip("/").split("/")[-1]
    page = cl.get(f"/edit/{token}?mk=unique&pick=0", base_url=BASE).get_data(as_text=True)
    assert 'name="v_0"' in page
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', page).group(1)
    cl.post(f"/edit/{token}/items/create", data={"csrf": tok, "rev": rev, "kind": "unique", "pick": "0",
                                                  "roll": "max", "v_0": "120", "page": "stash"}, base_url=BASE)
    page = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Created Testbrand (Unique)" in page
    cl.post(f"/edit/{token}/skills", data={"csrf": tok, "action": "set_all", "all_value": "1", "auto_points": "1"},
            base_url=BASE)
    assert "Skills updated" in cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    cl.post(f"/edit/{token}/rename", data={"csrf": tok, "name": "Renamed"}, base_url=BASE)
    assert "Save writes a NEW file Renamed.d2s" in cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    orig = (env["saves"] / "Existing.d2s").read_bytes()
    r = cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE)
    page = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Saved" in page and "original file left untouched" in page and "1 added" in page
    assert (env["saves"] / "Existing.d2s").read_bytes() == orig
    new = D2S.parse((env["saves"] / "Renamed.d2s").read_bytes())
    assert new.name == "Renamed" and list(new.skills) == [1] * 30
    T = app.config["GAMEDATA"].item_tables
    blk = _blk(new, T)
    u = [it for it in blk.player if it.quality == 7]
    assert len(u) == 1 and {s: v for s, _p, v in u[0].props}[17] == [120, 120]


def test_web_reload_drops_edits(env):
    app, cl = _client(env)
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    token = r.headers["Location"].rstrip("/").split("/")[-1]
    cl.post(f"/edit/{token}/sheet", data={"csrf": tok, "level": "50", "auto_points": "1"}, base_url=BASE)
    r = cl.post(f"/edit/{token}/reload", data={"csrf": tok}, base_url=BASE)
    new_token = r.headers["Location"].rstrip("/").split("/")[-1]
    assert new_token != token
    page = cl.get(f"/edit/{new_token}", base_url=BASE).get_data(as_text=True)
    assert "Reloaded Existing.d2s" in page and 'name="level" form="sheetform" type="number" min="1" max="99" value="1"' in page


def test_string_ids_and_skill_tabs_parsing():
    from hero_editor import gamedata as G
    import json
    files = {"data/local/lng/strings/item-runes.json": json.dumps(
        [{"id": 20519, "Key": "RunewordTest", "enUS": "Testword"}]).encode()}
    assert G._string_ids(files) == {"RunewordTest": 20519}
    cs = ("class\tStrSkillTab1\tStrSkillTab2\tStrSkillTab3\r\n"
          "Sorceress\tT1\tT2\tT3\r\nExpansion\t\t\t\r\n").encode()
    tabs = G.parse_skill_tabs(cs, {"T1": "%+d to Tree A", "T2": "+%d to Tree B", "T3": "%+d to Tree C"})
    assert tabs == {"Sorceress": ["%+d to Tree A", "+%d to Tree B", "%+d to Tree C"]}
    gd = GameData({**GameData().t, "skill_tabs": tabs})
    assert gd.skill_tree_names("Sorceress") == ["Tree A", "Tree B", "Tree C"]
