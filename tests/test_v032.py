"""v0.3.2: select-all waypoints/quests, stat/skill reset, drop-legal affixes + Charm mode
(24 skill-tab grand charm prefixes incl. Warlock), runtime game art (.sprite -> PNG from a
SYNTHETIC CASC install), in-game style inventory and the banner. Synthetic data only."""
import json
import re
import struct
import zlib

import pytest

from casc_fixture import build_fake_install
from item_fixture import block
from test_m3 import BASE, _csrf, _ext, _reread
from hero_editor import __version__
from hero_editor import d2s as D
from hero_editor import gameart as GA
from hero_editor import gamedata as G
from hero_editor import itemgen as IG
from hero_editor import items as I
from hero_editor import itemtext as X
from hero_editor import rules as R
from hero_editor import sprite as S
from hero_editor.gamedata import GameData

CLASSES = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin", "Warlock"]
TAB_NAMES = {c: [f"%+d to {c[:3]}Tab{i} Skills" for i in range(3)] for c in CLASSES}
TAB_NAMES["Warlock"] = ["%+d to Demon Skills", "%+d to Eldritch Skills", "%+d to Chaos Skills"]
WARLOCK_PREFIX = {21: "Fiendish", 22: "Sullied", 23: "Chaotic"}       # names from the RotW reference copy


def _ext32():
    ext = _ext()
    ext["props"].update({"skilltab": [[10, "item_addskill_tab", 0, 0]], "hp": [[1, "maxhp", 0, 0]],
                         "res-all": ext["props"]["t-allres"], "mag%": [[1, "item_magicbonus", 0, 0]]})
    aff = lambda n, grp, mods, it, lv=1, rl=1, rare=1, sp=1, ml=0: {  # noqa: E731
        "n": n, "sp": sp, "rare": rare, "lv": lv, "ml": ml, "rl": rl, "cls": "", "grp": grp, "fr": 0,
        "mods": mods, "it": it, "et": []}
    pre = ext["prefix"]
    for tab in range(24):
        pre.append(aff(WARLOCK_PREFIX.get(tab, f"Tabber{tab}"), 125, [["skilltab", str(tab), 1, 1]], ["lcha"],
                       lv=50, rl=42, rare=0))
    pre.append(aff("Testshiny", 40, [["res-all", "", 3, 5]], ["scha"], lv=10, rl=8, rare=0))
    pre.append(aff("Testunspawn", 41, [["t-str", "", 1, 1]], ["char"], sp=0))
    pre.append(aff("Testlowonly", 42, [["t-dex", "", 1, 2]], ["char"], lv=1, ml=20))
    ext["suffix"].append(aff("of Testvita", 50, [["hp", "", 11, 20]], ["scha", "mcha", "lcha"], lv=1, rl=1))
    ext["suffix"].append(aff("of Testvita2", 50, [["hp", "", 21, 45]], ["lcha"], lv=60, rl=50))
    ext["suffix"].append(aff("of Testluck", 51, [["mag%", "", 5, 7]], ["scha"], lv=12, rl=10, rare=0))
    ext["uniques"].append({"n": "Testnihil", "code": "cm1", "lvl": 110, "rl": 70, "sp": 1, "dis": 0,
                           "props": [["t-str", "", 10, 20], ["res-all", "", 10, 20]]})
    return ext


@pytest.fixture
def T32():
    b = block()
    b["ext"] = _ext32()
    return I.ItemTables(b)


def _pid(T, kind, name):
    return next(i for i, a in enumerate(T.ext[kind]) if a and a["n"] == name)


# ------------------------------------------------------------------ drop-legal affixes
def test_affix_level_formula(T32):
    assert IG.affix_level(T32, "cm3", 99) == 99
    assert IG.affix_level(T32, "cm3", 50) == 50                 # qlvl 1: ilvl - 0
    info = T32.get("cm3")
    info["lv"] = 50
    assert IG.affix_level(T32, "cm3", 60) == 35 and IG.affix_level(T32, "cm3", 80) == 61
    info["lv"], info["mlv"] = 1, 10
    assert IG.affix_level(T32, "cm3", 85) == 95
    info["mlv"] = 0


def test_legal_options_filter_and_unrestricted(T32):
    names = lambda o: {x["n"] for x in o}   # noqa: E731
    p99 = IG.legal_affix_options(T32, "cm1", "prefix", ilvl=99)
    assert "Testshiny" in names(p99) and "Testunspawn" not in names(p99) and "Testlowonly" not in names(p99)
    assert "Sullied" not in names(p99)                           # grand charm only
    p15 = IG.legal_affix_options(T32, "cm1", "prefix", ilvl=15)
    assert "Testlowonly" in names(p15)                           # alvl 15 <= max level 20
    p5 = IG.legal_affix_options(T32, "cm1", "prefix", ilvl=5)
    assert "Testshiny" not in names(p5)                          # affix level 10 > 5
    allp = IG.legal_affix_options(T32, "cm1", "prefix", ilvl=5, unrestricted=True)
    bad = [o for o in allp if o["n"] == "Testunspawn"][0]
    assert not bad["legal"] and "spawnable" in bad["why"]
    shiny = [o for o in p99 if o["n"] == "Testshiny"][0]
    assert shiny["mods"][0]["lo"] == 3 and shiny["mods"][0]["hi"] == 5 and shiny["rl"] == 8
    assert "All Resistances +5" in shiny["text"]


def test_check_legal_rules(T32):
    sh, lv = _pid(T32, "prefix", "Testshiny"), _pid(T32, "suffix", "of Testvita")
    IG.check_legal(T32, "cm1", quality=4, prefixes=[sh], suffixes=[lv], ilvl=99)
    with pytest.raises(IG.ItemEditError, match="rare charms do not exist"):
        IG.check_legal(T32, "cm1", quality=6, prefixes=[sh], suffixes=[], ilvl=99)
    with pytest.raises(IG.ItemEditError, match="affix level"):
        IG.check_legal(T32, "cm1", quality=4, prefixes=[sh], suffixes=[], ilvl=5)
    eld = _pid(T32, "prefix", "Sullied")
    with pytest.raises(IG.ItemEditError, match="affix level 50 > item affix level 20"):
        IG.check_legal(T32, "cm3", quality=4, prefixes=[eld], suffixes=[], ilvl=20)
    with pytest.raises(IG.ItemEditError, match="at most 1 prefix"):
        IG.check_legal(T32, "rin", quality=4, prefixes=[1, 2], suffixes=[], ilvl=99)
    with pytest.raises(IG.ItemEditError, match="same affix group"):
        IG.check_legal(T32, "rin", quality=6, prefixes=[1, 3], suffixes=[], ilvl=99)   # both group 1
    with pytest.raises(IG.ItemEditError, match="magic only"):
        IG.check_legal(T32, "rin", quality=6, prefixes=[], suffixes=[_pid(T32, "suffix", "of Testnimble")], ilvl=99)
    with pytest.raises(IG.ItemEditError):
        IG.build_magic(T32, "cm1", prefix=sh, suffix=lv, ilvl=5, legal=True)
    it = IG.build_magic(T32, "cm1", prefix=sh, suffix=lv, ilvl=5)             # unrestricted (advanced)
    assert it.quality == 4


def test_jewels_max_four_affixes(T32):
    with pytest.raises(IG.ItemEditError, match="at most 4"):
        IG.check_legal(T32, "jew", quality=6, prefixes=[1, 1, 1], suffixes=[2, 2], ilvl=99)


# ------------------------------------------------------------------ skill tab grand charms
def test_24_skilltab_gc_prefixes_for_8_classes_incl_warlock(T32):
    st = IG.skilltab_affixes(T32, "cm3", ilvl=99, skill_tabs=TAB_NAMES)
    assert len(st) == 24
    assert sorted({(o["class_i"], o["tab"]) for o in st}) == [(c, t) for c in range(8) for t in range(3)]
    eld = [o for o in st if o["tab_id"] == 22][0]
    assert eld["n"] == "Sullied" and eld["class_i"] == 7 and eld["tab"] == 1 and eld["rl"] == 42
    assert eld["text"] == "+1 to Eldritch Skills (Warlock Only)"
    assert [o["text"] for o in st if o["class_i"] == 7] == [
        "+1 to Demon Skills (Warlock Only)", "+1 to Eldritch Skills (Warlock Only)", "+1 to Chaos Skills (Warlock Only)"]
    assert IG.skilltab_affixes(T32, "cm3", ilvl=40, skill_tabs=TAB_NAMES) == []      # alvl 40 < 50
    it = IG.build_magic(T32, "cm3", prefix=eld["id"], suffix=_pid(T32, "suffix", "of Testvita2"), ilvl=99,
                        legal=True, roll=IG.Roll("max"))
    back = _reread(T32, it)
    lines = X.prop_lines(T32, back.props, TAB_NAMES)
    assert "+1 to Eldritch Skills (Warlock Only)" in lines
    tab_param = [p for s, p, _v in back.props if s == 188][0]
    assert tab_param == (22 // 3) * 8 + 22 % 3                                         # saved param 57


def test_charm_bases_presets_and_unique_charms(T32):
    sizes = {b["type"]: b["code"] for b in IG.charm_bases(T32)}
    assert sizes == {"scha": "cm1", "mcha": "cm2", "lcha": "cm3"}
    p = IG.charm_preset(T32, "Skiller GC + life", tab_id=22)
    assert p["base"] == "cm3" and T32.ext["prefix"][p["prefix"]]["n"] == "Sullied"
    assert T32.ext["suffix"][p["suffix"]]["n"] == "of Testvita2"                       # best legal life roll
    p = IG.charm_preset(T32, "7 MF SC")
    assert p["base"] == "cm1" and T32.ext["suffix"][p["suffix"]]["n"] == "of Testluck" and p["prefix"] == 0
    with pytest.raises(IG.ItemEditError):
        IG.charm_preset(T32, "3/20/20 SC")                                             # no such rows here
    assert [u["n"] for u in IG.unique_charms(T32)] == ["Testnihil"]


def test_automagic_respects_alvl_window():
    from test_v031 import _block31
    T = I.ItemTables(_block31())
    names = lambda ilvl: {o["n"] for o in IG.automagic_options(T, "ob1", ilvl=ilvl)}   # noqa: E731
    assert "Testwyrm" in names(99)
    lo = names(10)
    assert "Testwyrm" not in lo and "Testsnake" in lo


def test_prop_lines_merge_all_resistances(T32):
    props = [(39, 0, [7]), (41, 0, [7]), (43, 0, [7]), (45, 0, [7])]
    assert X.prop_lines(T32, props) == ["All Resistances +7"]
    assert len(X.prop_lines(T32, [(39, 0, [7]), (41, 0, [6]), (43, 0, [7]), (45, 0, [7])])) == 4


# ------------------------------------------------------------------ stat / skill reset + quests + waypoints
def test_reset_stats_and_skills(template_bytes, gd):
    c = R.create_from_template(template_bytes, gd, name="Resetter", class_id=1, hardcore=False, mode=3)
    R.apply_edits(c, gd, level=30, auto_points=True)
    cs = gd.class_stats(c.class_name)
    c.set_stat("Strength", cs["str"] + 40)
    c.set_stat("Vitality", cs["vit"] + 20)
    c.set_stat("StatPoints", 0)
    c.skills[0], c.skills[5] = 10, 9
    c.set_stat("SkillPoints", 0)
    e = R.earned_points(c, gd)
    R.reset_stats(c, gd)
    assert c.get_stat("Strength") == cs["str"] and c.get_stat("Vitality") == cs["vit"]
    assert c.get_stat("StatPoints") == e["stat"] == 5 * 29
    R.reset_skills(c, gd)
    assert sum(c.skills) == 0 and c.get_stat("SkillPoints") == e["skill"] == 29
    D.D2S.parse(c.to_bytes())                                                        # still a valid save


def test_apply_quest_set_values(template_bytes, gd):
    c = R.create_from_template(template_bytes, gd, name="Quester", class_id=1, hardcore=False, mode=3)
    R.apply_quest_set(c, 2, {(s.act, s.slot) for s in R.QUEST_SLOTS})
    for s in R.QUEST_SLOTS:
        want = 0x1181 if (s.act, s.slot) == R.PRISON_OF_ICE else 0x1001
        assert c.quest_word(2, s.word) == want, (s.act, s.slot)
        assert c.quest_word(0, s.word) == 0
    R.apply_quest_set(c, 2, set())
    assert not any(R.quest_done(c, 2, s) for s in R.QUEST_SLOTS)


# ------------------------------------------------------------------ web
def _client32(env, art=None):
    from hero_editor.webapp import create_app
    from conftest import NOT_RUNNING
    app = create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    app.config["TESTING"] = True
    t = dict(env["gd"].t)
    b = block()
    b["ext"] = _ext32()
    t["item_tables"] = b
    t["skill_tabs"] = TAB_NAMES
    app.config["GAMEDATA"] = GameData(t)
    if art is not None:
        app.config["ART"] = art
    cl = app.test_client()
    tok = _csrf(cl)
    r = cl.post("/open", data={"csrf": tok, "filename": "Existing.d2s"}, base_url=BASE)
    return app, cl, tok, r.headers["Location"].rstrip("/").split("/")[-1]


def _saved(env, cl, tok, token):
    cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE)
    return D.D2S.parse((env["saves"] / "Existing.d2s").read_bytes())


def test_banner_on_every_page(env):
    app, cl, tok, token = _client32(env)
    for url in ("/", "/setup", "/create", f"/edit/{token}"):
        html = cl.get(url, base_url=BASE).get_data(as_text=True)
        assert 'class="banner"' in html and "banner.png" in html, url
    assert cl.get("/static/banner.png", base_url=BASE).data[:8] == b"\x89PNG\r\n\x1a\n"
    assert f"editor v{__version__}" in html and __version__.count(".") == 2


def test_select_all_markup_and_all_difficulty_waypoints(env):
    app, cl, tok, token = _client32(env)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert html.count('data-bulk="1"') >= 2 * (1 + 3 + 15) * 2                       # waypoints + quests
    assert 'id="wpform"' in html and 'id="qform"' in html and 'name="wp_2_38"' in html
    form = {"csrf": tok, "diff": "all"}
    form.update({f"wp_{d}_{i}": "1" for d in (0, 1) for i in range(R.WP_TOTAL)})
    cl.post(f"/edit/{token}/waypoints", data=form, base_url=BASE)
    c = _saved(env, cl, tok, token)
    full = (1 << R.WP_TOTAL) - 1
    assert c.waypoint_mask(0) & full == full and c.waypoint_mask(1) & full == full
    assert c.waypoint_mask(2) & full == 1                                            # only the town


def test_all_difficulty_quests_and_auto_points(env):
    app, cl, tok, token = _client32(env)
    form = {"csrf": tok, "diff": "all", "auto_points": "1"}
    form.update({f"q_{d}_{s.act}_{s.slot}": "1" for d in range(3) for s in R.QUEST_SLOTS})
    cl.post(f"/edit/{token}/quests", data=form, base_url=BASE)
    assert "Quests (all difficulties) updated" in cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    c = _saved(env, cl, tok, token)
    poi = next(s for s in R.QUEST_SLOTS if (s.act, s.slot) == R.PRISON_OF_ICE)
    assert all(c.quest_word(d, poi.word) == 0x1181 for d in range(3))
    den = next(s for s in R.QUEST_SLOTS if (s.act, s.slot) == (1, 1))
    assert all(c.quest_word(d, den.word) == 0x1001 for d in range(3))
    # level 1: 3 x (1 + 1 + 2) quest skill points, 3 x 5 quest stat points
    assert c.get_stat("SkillPoints") == 12 and c.get_stat("StatPoints") == 15


def test_reset_route(env):
    app, cl, tok, token = _client32(env)
    cl.post(f"/edit/{token}/sheet", data={"csrf": tok, "level": "20", "auto_points": "1"}, base_url=BASE)
    cl.post(f"/edit/{token}/skills", data={"csrf": tok, "action": "set_all", "all_value": "1", "auto_points": "0"},
            base_url=BASE)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert html.count('name="what"') >= 3 and "Reset all" in html
    r = cl.post(f"/edit/{token}/reset", data={"csrf": tok, "what": "all"}, base_url=BASE)
    assert "no token needed" in cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    c = _saved(env, cl, tok, token)
    assert sum(c.skills) == 0 and c.get_stat("SkillPoints") == 19 and c.get_stat("StatPoints") == 95
    assert cl.post(f"/edit/{token}/reset", data={"csrf": tok, "what": "bogus"}, base_url=BASE).status_code == 302


def test_charm_mode_page_eldritch_and_create(env):
    app, cl, tok, token = _client32(env)
    T = app.config["GAMEDATA"].item_tables
    eld, vita = _pid(T, "prefix", "Sullied"), _pid(T, "suffix", "of Testvita2")
    html = cl.get(f"/edit/{token}?mk=charm&cm=magic&size=cm3&cls=war", base_url=BASE).get_data(as_text=True)
    assert "+1 to Eldritch Skills (Warlock Only)" in html and "+1 to Chaos Skills (Warlock Only)" in html
    for lab, *_ in IG.CHARM_PRESETS:
        assert lab.split(" (")[0] in html, lab
    html = cl.get(f"/edit/{token}?mk=charm&cm=magic&size=cm3&cls=war&prefix={eld}&suffix={vita}",
                  base_url=BASE).get_data(as_text=True)
    assert f'name="prefix" value="{eld}"' in html and 'class="affslider"' in html
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', html).group(1)
    form = {"csrf": tok, "rev": rev, "kind": "magic", "base": "cm3", "prefix": str(eld), "suffix": str(vita),
            "ilvl": "99", "dest": "inventory"}
    for k in re.findall(r'<select name="(v_\d+)"', html):
        form[k] = re.search(r'<select name="%s"[^>]*>\s*<option value="(\d+)"' % k, html).group(1)
    pv = cl.post(f"/edit/{token}/items/preview", data=form, base_url=BASE).get_json()
    assert pv["ok"] and any("Eldritch" in ln for ln in pv["lines"]), pv
    bad = cl.post(f"/edit/{token}/items/preview", data=dict(form, ilvl="20"), base_url=BASE).get_json()
    assert not bad["ok"] and "affix level" in bad["error"]
    cl.post(f"/edit/{token}/items/create", data=form, base_url=BASE)
    c = _saved(env, cl, tok, token)
    blk = I.ItemBlock.parse(bytes(c.tail), T, expansion=True, has_merc=bool(c.merc_id))
    gc = [it for it in blk.player if it.code == "cm3"]
    assert len(gc) == 1 and X.item_name(T, gc[0])[0] == "Sullied Grand Charm of Testvita2"
    html = cl.get(f"/edit/{token}?mk=charm&cm=unique", base_url=BASE).get_data(as_text=True)
    assert "Testnihil" in html


def test_rare_charm_refused_on_web_unless_unrestricted(env):
    app, cl, tok, token = _client32(env)
    html = cl.get(f"/edit/{token}?mk=rare&base=cm1", base_url=BASE).get_data(as_text=True)
    assert "rare charms do not exist" in html.lower() or "magic only" in html.lower()


def test_inventory_in_game_layout_and_tooltips(env):
    app, cl, tok, token = _client32(env)
    T = app.config["GAMEDATA"].item_tables
    page = cl.get(f"/edit/{token}?mk=magic&base=cm1", base_url=BASE).get_data(as_text=True)
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', page).group(1)
    cl.post(f"/edit/{token}/items/create", data={"csrf": tok, "rev": rev, "kind": "magic", "base": "cm1",
                                                  "prefix": str(_pid(T, "prefix", "Testshiny")), "suffix": "0",
                                                  "ilvl": "99", "dest": "inventory"}, base_url=BASE)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    for m in ('class="d2doll"', 'class="wst on" data-ws="1"', 'data-ws="2"', 'class="stone stashpanel"',
              ">Personal<", 'class="stone cubepanel"', 'class="belt d2belt"', 'class="goldline"', "Stash gold",
              'class="tipsrc"', 'class="t-prop">All Resistances +5', 'id="ctxmenu"'):
        assert m in html, m
    for slot in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12):
        assert f'dslot s{slot}"' in html
    assert re.search(r'class="it q-magic[^"]*" href="\?sel=\d+#items"[^>]*data-uid="\d+"', html)
    assert "&dest=inventory&x=0&y=0" in html and "&dest=stash&x=" in html


# ------------------------------------------------------------------ .sprite decoder (synthetic)
def _rgba(w, h, color):
    return bytes(color) * (w * h)


def test_sprite_v31_decode_frames_png():
    a, b = _rgba(4, 3, (255, 0, 0, 255)), _rgba(4, 3, (0, 0, 255, 128))
    data = S.build([(4, 3, a), (4, 3, b)])
    hd, px = S.decode(data)
    assert hd == {"version": 31, "frame_w": 4, "width": 8, "height": 3, "frames": 2, "stride": 4}
    w, h, f1 = S.frame(hd, px, 1)
    assert (w, h) == (4, 3) and bytes(f1) == b
    p = S.png(w, h, f1)
    assert p[:8] == b"\x89PNG\r\n\x1a\n" and p[12:16] == b"IHDR"
    assert struct.unpack(">II", p[16:24]) == (4, 3)
    idat = p[p.index(b"IDAT") + 4:p.index(b"IEND") - 8]
    raw = zlib.decompress(idat)
    assert raw[:5] == b"\0" + bytes((0, 0, 255, 128))
    with pytest.raises(S.SpriteError):
        S.frame(hd, px, 2)
    with pytest.raises(S.SpriteError):
        S.decode(b"NOPE" + bytes(60))
    with pytest.raises(S.SpriteError):
        S.decode(data[:50])


def test_sprite_dxt5_block_and_shrink():
    blk = bytes([255, 0]) + bytes(6) + struct.pack("<HH", 0xF800, 0x001F) + struct.pack("<I", 0x55555555)
    hd = bytearray(S.HEADER)
    hd[0:4] = b"SpA1"
    struct.pack_into("<HHII", hd, 4, 61, 4, 4, 4)
    hd2, px = S.decode(bytes(hd) + blk)
    assert hd2["version"] == 61 and bytes(px[:4]) == bytes((0, 0, 255, 255))   # index 1 = blue, alpha a0
    blk0 = bytes([255, 0]) + bytes(6) + struct.pack("<HH", 0xF800, 0x001F) + bytes(4)
    _h, px0 = S.decode(bytes(hd) + blk0)
    assert bytes(px0[:4]) == bytes((255, 0, 0, 255))
    w, h, out = S.shrink(4, 4, bytes((10, 20, 30, 255)) * 8 + bytes(4) * 8, 2)
    assert (w, h) == (2, 2) and bytes(out[:4]) == bytes((10, 20, 30, 255)) and bytes(out[8:12]) == bytes(4)


# ------------------------------------------------------------------ runtime art from a synthetic CASC install
def _icon_sheet(n, color):
    return S.build([(8, 8, _rgba(8, 8, (i * 10 % 256, color, 0, 255))) for i in range(n)])


def _art_install(tmp_path):
    files = {
        "data/hd/global/ui/spells/warlock/wlskillicon.sprite": _icon_sheet(6, 200),
        "data/hd/global/ui/spells/sorceress/soskillicon.sprite": _icon_sheet(4, 50),
        "data/hd/global/ui/spells/sorceress/soskillicon.lowend.sprite": _icon_sheet(4, 99),
        "data/hd/items/items.json": json.dumps([{"cm3": {"asset": "charm/charm_large"}},
                                                {"rin": {"asset": "ring/ring"}},
                                                {"zzz": {"asset": "../escape"}}]).encode(),
        "data/hd/global/ui/items/misc/charm/charm_large.lowend.sprite": S.build([(64, 96, _rgba(64, 96, (1, 2, 3, 255)))]),
        "data/hd/global/ui/items/misc/ring/ring.sprite": b"broken",
    }
    return build_fake_install(tmp_path / "game", files)


def test_casc_session_and_extract_art(tmp_path):
    root = _art_install(tmp_path)
    sess = G.CascSession(root)
    assert sess.has("data/hd/items/items.json") and not sess.has("data/nope.txt")
    tables = {"skills": {"500": {"cls": "war", "ic": 2}, "501": {"cls": "war", "ic": 40},
                         "36": {"cls": "sor", "ic": 0}, "37": {"cls": "nec", "ic": 0}},
              "item_tables": {"items": {"cm3": {"c": "misc", "w": 1, "h": 3}, "rin": {"c": "misc", "w": 1, "h": 1}}}}
    key = G.build_key(root)
    man = GA.extract_art(sess, key, tmp_path / "cache", tables)
    assert man["skills"] == {"500": "skills/500.png", "36": "skills/36.png"}       # ic 40 out of range
    assert man["icon_files"]["sor"].endswith("soskillicon.sprite")                   # full size preferred
    assert man["items"] == {"cm3": "items/cm3.png"}                                  # ring sprite broken
    assert any("ring.sprite" in p for p in man["problems"]) and any("nec" in p for p in man["problems"])
    d = GA.art_dir(tmp_path / "cache", key)
    png = (d / "items" / "cm3.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (32, 48)   # 64x96 / 2
    ico = (d / "skills" / "500.png").read_bytes()
    assert struct.unpack(">II", ico[16:24]) == (8, 8)
    assert GA.load_manifest(tmp_path / "cache", key)["skills"]["500"] == "skills/500.png"
    assert GA.load_manifest(tmp_path / "cache", "otherbuild") is None
    assert not any(p.name.endswith(".png") for p in root.rglob("*"))                 # game folder untouched


def test_class_icon_file_matching():
    paths = ["data/hd/global/ui/spells/amazon/amskillicon.sprite", "data/hd/global/ui/spells/paskillicon.sprite",
             "data/hd/global/ui/spells/warlock/wlskillicon.lowend.sprite", "data/hd/global/ui/spells/x/xyz.sprite"]
    got = GA.class_icon_files(paths)
    assert set(got) == {"ama", "pal", "war"}


def test_web_skill_icons_items_and_art_route(env):
    app, cl, tok, token = _client32(env)        # created before the install exists: no auto art thread
    root = _art_install(env["tmp"])
    s = app.config["SETTINGS"]
    gd = app.config["GAMEDATA"]
    sk = gd.class_skills("Barbarian")
    # synthetic manifest pointing at a real PNG in the cache
    key = G.build_key(root)
    d = GA.art_dir(s.cache_dir, key)
    (d / "skills").mkdir(parents=True, exist_ok=True)
    (d / "skills" / "999.png").write_bytes(S.png(1, 1, b"\1\2\3\4"))
    man = {"schema": GA.ART_SCHEMA, "build_key": key, "skills": {"999": "skills/999.png"}, "items": {},
           "problems": []}
    (d / "art.json").write_text(json.dumps(man))
    app.config["ART"] = man
    r = cl.get("/art/skills/999.png", base_url=BASE)
    assert r.status_code == 200 and r.data[:4] == b"\x89PNG"
    assert cl.get("/art/skills/1000.png", base_url=BASE).status_code == 404
    assert cl.get("/art/other/999.png", base_url=BASE).status_code == 404
    assert cl.get("/art/skills/..%2Fart.json", base_url=BASE).status_code == 404
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Skill icons:" in html                                                    # fallback notice (no id 999 skill)
    html = cl.get("/setup", base_url=BASE).get_data(as_text=True)
    assert "Extract game art now" in html and "1 skill icons" in html
    assert not sk or all("id" in x for x in sk)


def test_skill_tile_uses_icon_when_present(env):
    app, cl, tok, token = _client32(env)
    gd = app.config["GAMEDATA"]
    t = dict(gd.t)
    t["skills"] = {str(100 + i): {"n": f"Skill{i}", "k": f"Skill{i}", "cls": "bar", "page": 1 + i // 10,
                                  "row": 1 + i % 10 // 3, "col": 1 + i % 3, "rl": 1, "ic": i * 2} for i in range(30)}
    app.config["GAMEDATA"] = GameData(t | {"item_tables": gd.t["item_tables"]})
    app.config["ART"] = {"skills": {"100": "skills/100.png"}, "items": {}, "problems": []}
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert 'class="sk-icon has-img"' in html and "/art/skills/100.png" in html
    assert html.count('class="sk-icon"') == 29


def test_background_art_extraction_end_to_end(env):
    import time
    app, cl, tok, token = _client32(env)
    root = _art_install(env["tmp"])
    s = app.config["SETTINGS"]
    assert s.game_dir == str(root)
    gd = app.config["GAMEDATA"]
    t = dict(gd.t)
    t["item_tables"] = dict(t["item_tables"], items={"cm3": {"c": "misc", "w": 1, "h": 3, "n": "Grand Charm"}})
    t["skills"] = {"500": {"cls": "war", "ic": 2}}
    app.config["GAMEDATA"] = GameData(t)
    cl.post("/art/extract", data={"csrf": tok}, base_url=BASE)
    for _ in range(200):
        if not GA.status().get("running"):
            break
        time.sleep(0.02)
    assert GA.status().get("done"), GA.status()
    man = GA.load_manifest(s.cache_dir, G.build_key(root))
    assert man and man["items"] == {"cm3": "items/cm3.png"}, man
    assert cl.get("/art/items/cm3.png", base_url=BASE).data[:4] == b"\x89PNG"
    assert cl.get("/art/skills/500.png", base_url=BASE).status_code == 200
    assert not (root / "data" / "art").exists()
    assert not any(p.suffix == ".png" for p in root.rglob("*"))


def test_auto_art_on_startup_when_install_present(env):
    import time
    _art_install(env["tmp"])
    from hero_editor.webapp import create_app
    from conftest import NOT_RUNNING
    for _ in range(100):
        if not GA.status().get("running"):
            break
        time.sleep(0.02)
    create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    assert GA.status().get("running") or GA.status().get("done")
    for _ in range(200):
        if not GA.status().get("running"):
            break
        time.sleep(0.02)
    assert GA.status().get("done"), GA.status()
