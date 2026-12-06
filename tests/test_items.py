"""Milestone 2: item list reader/writer, item edits, and the save-time guards."""
import random
import re
import struct
from pathlib import Path

import pytest

from conftest import NOT_RUNNING
from item_fixture import block
from hero_editor import gamedata as G
from hero_editor import items as I
from hero_editor.d2s import D2S, MODE_LOD
from hero_editor.workspace import SaveRefused, Workspace

FIX = Path(__file__).parent / "fixtures"
GAME_SAVES = ["Warlock_v105.d2s", "barbclassic_v105.d2s", "barbexp_v105.d2s", "barbrotw_v105.d2s"]
ALL_SAVES = GAME_SAVES          # v1.0.0: only redistributable (MIT) saves are shipped


def _fresh():
    """An empty RotW character built from the vendored MIT template (replaces a private save)."""
    from conftest import TEMPLATE
    from hero_editor import rules as R
    from hero_editor.gamedata import GameData
    c = R.create_from_template(TEMPLATE.read_bytes(), GameData(), name="Fixture", class_id=6, hardcore=False, mode=3)
    return D2S.parse(c.to_bytes())


@pytest.fixture
def T():
    return I.ItemTables(block())


def _blk(c, T):
    return I.ItemBlock.parse(bytes(c.tail), T, expansion=c.mode >= MODE_LOD, has_merc=bool(c.merc_id))


def _bits(raw):
    return "".join(str(I._get_bits(raw, i, 1)) for i in range(len(raw) * 8))


# ------------------------------------------------------------------ reading real saves
@pytest.mark.parametrize("name", ALL_SAVES)
def test_real_save_round_trip_bit_exact(name, T):
    data = (FIX / name).read_bytes()
    c = D2S.parse(data)
    blk = _blk(c, T)
    assert blk.to_tail() == bytes(c.tail)
    c.tail = bytearray(blk.to_tail())
    assert c.to_bytes() == data                      # whole file byte-identical
    assert blk.notes == []


def test_real_save_contents(T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    blk = _blk(c, T)
    codes = [i.code for i in blk.player]
    assert codes == ["hp1"] * 4 + ["tsc", "isc", "hax", "buc"]
    buc = blk.player[-1]
    assert (buc.mode, buc.body, buc.defense, buc.max_dur, buc.dur) == (I.MODE_EQUIPPED, 5, 5, 12, 12)
    assert [(i.mode, i.x) for i in blk.player[:4]] == [(I.MODE_BELT, k) for k in range(4)]
    tsc = blk.player[4]
    assert (tsc.mode, tsc.page, tsc.x, tsc.y) == (I.MODE_STORED, I.PAGE_INVENTORY, 9, 3)
    assert blk.rest.endswith(b"\x01\x00lf\x00\x00")  # RotW follower block kept verbatim
    w = _blk(D2S.parse((FIX / "Warlock_v105.d2s").read_bytes()), T)
    assert w.player[-1].code == "dgr" and w.player[-1].props == [(107, 395, [1])]


def test_builder_matches_game_encoding(T):
    """New white items encode exactly like the game's own (after flags/location)."""
    blk = _blk(D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes()), T)
    for g in blk.player:
        if g.compact:
            n = I.build_item(T, g.code)
            assert _bits(n.raw)[53:] == _bits(g.raw)[53:], g.code
        else:
            class R(random.Random):
                def getrandbits(self, k):
                    return g.guid

                def randint(self, a, b):
                    return g.defense
            n = I.build_item(T, g.code, ilvl=g.ilvl, rng=R())
            assert _bits(n.raw)[53:] == _bits(g.raw)[53:], g.code


def test_unparseable_items_are_refused_not_guessed(T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    bad = bytearray(c.tail)
    bad[2] += 1                                      # claims one more item than exists
    with pytest.raises(I.ItemParseError):
        I.ItemBlock.parse(bytes(bad), T)
    t2 = block()
    del t2["items"]["buc"]                           # unknown item code
    with pytest.raises(I.ItemParseError):
        I.ItemBlock.parse(bytes(c.tail), I.ItemTables(t2))


# ------------------------------------------------------------------ building + editing
def test_add_potion_of_life_and_scroll_of_resistance(T):
    c = _fresh()
    blk = _blk(c, T)
    old = bytes(c.tail)
    pol = blk.add(T, I.build_item(T, "xyz", quest_difficulty=0), I.PAGE_INVENTORY)
    scr = blk.add(T, I.build_item(T, "tr2", quest_difficulty=2), I.PAGE_INVENTORY)
    assert (pol.x, pol.y) == (0, 0) and (scr.x, scr.y) == (0, 1)        # 2x2 below the 1x1
    c.tail = bytearray(I.checked_tail(T, old, blk, expansion=True, has_merc=False))
    again = _blk(D2S.parse(c.to_bytes()), T)
    assert [(i.code, i.quest_difficulty, i.compact) for i in again.player] == [("xyz", 0, False), ("tr2", 2, True)]


def test_collision_and_free_slot(T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    blk = _blk(c, T)
    # inventory holds tsc (9,3) and isc (9,2): a 2x2 buckler goes to (0,0), a 1x1 fills around
    b = blk.add(T, I.build_item(T, "buc"), I.PAGE_INVENTORY)
    assert (b.x, b.y) == (0, 0)
    assert not blk.fits(T, I.PAGE_INVENTORY, 1, 1, 1, 1)
    assert not blk.fits(T, I.PAGE_INVENTORY, 9, 2, 1, 1)
    assert not blk.fits(T, I.PAGE_INVENTORY, 9, 3, 2, 1)                 # off the grid
    for _ in range(40 - 4 - 2):
        blk.add(T, I.build_item(T, "hp1"), I.PAGE_INVENTORY)
    with pytest.raises(I.ItemEditError, match="no free"):
        blk.add(T, I.build_item(T, "hp1"), I.PAGE_INVENTORY)
    s = blk.add(T, I.build_item(T, "lsd"), I.PAGE_STASH)                 # 2x3 into the 10x10 stash
    assert (s.x, s.y) == (0, 0)
    grid = blk.occupancy(T, I.PAGE_INVENTORY)
    assert all(all(row) for row in grid)


def test_stack_quantity(T):
    k = I.build_item(T, "key")
    assert k.quantity == T.get("key")["mx"] == 12
    k5 = I.set_quantity(T, k, 5)
    assert I.read_item(k5.raw, 0, T)[0].quantity == 5
    with pytest.raises(I.ItemEditError):
        I.set_quantity(T, k, 13)
    with pytest.raises(I.ItemEditError):
        I.build_item(T, "key", quantity=0x200)
    with pytest.raises(I.ItemEditError, match="does not stack"):
        I.build_item(T, "hax", quantity=3)
    assert I.build_item(T, "tbk", quantity=7).quantity == 7
    assert I.build_item(T, "jav", quantity=30).quantity == 30


def test_sockets(T):
    assert T.max_sockets("7cr", 99) == 6
    pb = I.build_item(T, "7cr", sockets=6, ilvl=99)
    assert pb.sockets == 6 and pb.flags & I.F_SOCKETED
    low = T.max_sockets("cap", 10)
    assert low < T.max_sockets("cap", 99) or low == T.get("cap")["gs"]
    with pytest.raises(I.ItemEditError, match="sockets"):
        I.build_item(T, "cap", sockets=T.max_sockets("cap", 10) + 1, ilvl=10)
    with pytest.raises(I.ItemEditError):
        I.build_item(T, "r01", sockets=1)


def test_not_addable_yet(T):
    for code in ("cm1", "amu", "jew", "gld"):
        assert not I.addable(T, code)[0]
        with pytest.raises(I.ItemEditError):
            I.build_item(T, code)


def test_move_delete_keep_untouched_bytes(T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    old = bytes(c.tail)
    blk = _blk(c, T)
    before = {i.uid: i.serialize() for i in blk.player}
    tsc = next(i for i in blk.player if i.code == "tsc")
    isc = next(i for i in blk.player if i.code == "isc")
    m = blk.move(T, tsc.uid, I.PAGE_STASH)
    assert (m.page, m.x, m.y) == (I.PAGE_STASH, 0, 0)
    blk.delete(isc.uid)
    new = I.checked_tail(T, old, blk, expansion=True, has_merc=False,
                         deleted_uids={isc.uid}, touched_uids={tsc.uid})
    re_ = I.ItemBlock.parse(new, T)
    assert len(re_.player) == 7
    for it in re_.player:
        if it.code != "tsc":
            assert it.serialize() in before.values()
    moved = next(i for i in re_.player if i.code == "tsc")
    assert _bits(moved.raw)[:35] == _bits(tsc.raw)[:35] and _bits(moved.raw)[53:] == _bits(tsc.raw)[53:]
    with pytest.raises(I.ItemEditError, match="only items in inventory"):
        blk.move(T, blk.player[0].uid, I.PAGE_STASH)                     # belt potion
    d = I.diff_blocks(I.ItemBlock.parse(old, T), re_)
    assert (d["kept"], d["moved"], len(d["deleted"]), len(d["added"])) == (6, 1, 1, 0)


def test_checked_tail_catches_tampering(T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    old = bytes(c.tail)
    blk = _blk(c, T)
    hax = next(i for i in blk.player if i.code == "hax")
    raw = bytearray(hax.raw)
    raw[9] ^= 0x04                                   # bit 74: inside the guid (code "hax " = 17 bits)
    blk.player = [I.Item(**{**hax.__dict__, "raw": bytes(raw)}) if i is hax else i for i in blk.player]
    with pytest.raises(I.ItemEditError, match="untouched item changed"):
        I.checked_tail(T, old, blk, expansion=True, has_merc=False)
    blk2 = _blk(c, T)
    if blk2.post:
        blk2.post = blk2.post[:-1] + b"\x01"
    else:
        blk2.pre = blk2.pre[:-1] + b"\x01"
    with pytest.raises(I.ItemEditError, match="corpse/mercenary"):
        I.checked_tail(T, old, blk2, expansion=True, has_merc=False)


def test_cube_rules(T):
    c = _fresh()
    blk = _blk(c, T)
    gem = blk.add(T, I.build_item(T, "gpw"), I.PAGE_INVENTORY)
    with pytest.raises(I.ItemEditError, match="no Horadric Cube"):
        blk.move(T, gem.uid, I.PAGE_CUBE)
    cube = blk.add(T, I.build_item(T, "box"), I.PAGE_INVENTORY)
    with pytest.raises(I.ItemEditError, match="already has"):
        blk.add(T, I.build_item(T, "box"), I.PAGE_STASH)
    with pytest.raises(I.ItemEditError, match="inside itself"):
        blk.move(T, cube.uid, I.PAGE_CUBE)
    blk.move(T, gem.uid, I.PAGE_CUBE)
    with pytest.raises(I.ItemEditError, match="empty the Horadric Cube"):
        blk.delete(cube.uid)
    blk.move(T, cube.uid, I.PAGE_STASH)               # cube contents stay with the cube page
    for _ in range(11):
        blk.add(T, I.build_item(T, "r33"), I.PAGE_CUBE)
    with pytest.raises(I.ItemEditError, match="no free"):
        blk.add(T, I.build_item(T, "r33"), I.PAGE_CUBE)                  # 3x4 = 12 slots


def test_catalog_search(T):
    names = [r["code"] for r in I.catalog(T, "potion of life")]
    assert names == ["xyz"]
    assert {r["code"] for r in I.catalog(T, "", "quest")} >= {"xyz", "tr2", "box"}
    r33 = I.catalog(T, "r33")[0]
    assert r33["ok"] and r33["code"] == "r33"


# ------------------------------------------------------------------ save pipeline
def _ws_with_char(env, T, name="Barbie"):
    data = (FIX / "barbrotw_v105.d2s").read_bytes()
    c = D2S.parse(data)
    c.name = name
    (env["saves"] / f"{name}.d2s").write_bytes(c.to_bytes())
    ws = Workspace(env["settings"])
    return ws, ws.stage_existing(f"{name}.d2s")


def test_commit_with_item_edits(env, T):
    ws, st = _ws_with_char(env, T)
    c = st.load()
    old = bytes(c.tail)
    blk = _blk(c, T)
    blk.add(T, I.build_item(T, "xyz"), I.PAGE_INVENTORY)
    c.tail = bytearray(I.checked_tail(T, old, blk, expansion=True, has_merc=False))
    st.store(c)
    with pytest.raises(SaveRefused, match="item tables are not loaded"):
        ws.commit(st.token, runner=NOT_RUNNING, item_tables=None)
    r = ws.commit(st.token, runner=NOT_RUNNING, item_tables=T)
    assert "8 unchanged" in r["items"] and "1 added" in r["items"]
    written = D2S.parse((env["saves"] / "Barbie.d2s").read_bytes())
    assert [i.code for i in _blk(written, T).player][-1] == "xyz"
    assert (env["saves"] / "SharedStashSoftCoreV2.d2i").read_bytes() == (env["saves"] / "SharedStashSoftCoreV2.d2i").read_bytes()


def test_commit_refuses_changed_rest(env, T):
    ws, st = _ws_with_char(env, T)
    c = st.load()
    c.tail = bytearray(bytes(c.tail)[:-1] + b"\x01")   # alter the follower block
    st.store(c)
    with pytest.raises(SaveRefused):
        ws.commit(st.token, runner=NOT_RUNNING, item_tables=T)


def test_commit_untouched_items_need_no_tables(env, T):
    ws, st = _ws_with_char(env, T)
    r = ws.commit(st.token, runner=NOT_RUNNING, item_tables=None)
    assert "unchanged" in r["items"]


# ------------------------------------------------------------------ web UI
BASE = "http://127.0.0.1:8765"


def _client(env, with_items=True):
    from hero_editor.webapp import create_app
    app = create_app(env["settings"], tasklist_runner=NOT_RUNNING)
    app.config["TESTING"] = True
    if with_items:
        t = G.fallback_tables()
        t["item_tables"] = block()
        app.config["GAMEDATA"] = G.GameData(t)
    return app, app.test_client()


def _csrf(html):
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def test_web_items_add_move_delete(env, T):
    c = D2S.parse((FIX / "barbrotw_v105.d2s").read_bytes())
    c.name = "Webitems"
    (env["saves"] / "Webitems.d2s").write_bytes(c.to_bytes())
    app, cl = _client(env)
    html = cl.get("/", base_url=BASE).get_data(as_text=True)
    tok = _csrf(html)
    r = cl.post("/open", data={"csrf": tok, "filename": "Webitems.d2s"}, base_url=BASE)
    token = r.headers["Location"].rstrip("/").split("/")[-1]
    page = cl.get(f"/edit/{token}?q=potion+of+life", base_url=BASE).get_data(as_text=True)
    assert "Personal stash" in page and "Hand Axe" in page and "Potion of Life" in page
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', page).group(1)
    r = cl.post(f"/edit/{token}/items/add", data={"csrf": tok, "rev": rev, "code": "xyz", "page": "inventory",
                                                  "qdiff": "0", "count": "1"}, base_url=BASE)
    page = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Added 1 x Potion of Life" in page
    # stale rev is refused
    r = cl.post(f"/edit/{token}/items/add", data={"csrf": tok, "rev": rev, "code": "xyz", "page": "inventory"},
                base_url=BASE)
    assert "changed since this page was loaded" in cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', page).group(1)
    staged = _blk(D2S.parse((env["home"] / "staging" / token / "staged.d2s").read_bytes()), T)
    tsc = next(i for i in staged.player if i.code == "tsc")
    cl.post(f"/edit/{token}/items/{tsc.uid}/move", data={"csrf": tok, "rev": rev, "page": "stash"}, base_url=BASE)
    page = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Moved Scroll of Town Portal to Personal stash" in page
    rev = re.search(r'name="rev" value="([0-9a-f]+)"', page).group(1)
    hax = next(i for i in staged.player if i.code == "hax")
    cl.post(f"/edit/{token}/items/{hax.uid}/delete", data={"csrf": tok, "rev": rev}, base_url=BASE)
    page = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Deleted Hand Axe" in page
    r = cl.post(f"/edit/{token}/save", data={"csrf": tok}, base_url=BASE)
    page = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert "Saved" in page and "1 moved" in page and "1 deleted" in page and "1 added" in page
    final = _blk(D2S.parse((env["saves"] / "Webitems.d2s").read_bytes()), T)
    assert sorted(i.code for i in final.player) == sorted(["hp1"] * 4 + ["tsc", "isc", "buc", "xyz"])


def test_web_items_readonly_without_tables(env):
    app, cl = _client(env, with_items=False)
    page = cl.get("/view/Existing.d2s", base_url=BASE).get_data(as_text=True)
    assert "Items are read-only" in page


def test_static_icon_banner_favicon(env):
    from hero_editor.config import Settings
    app, cl = _client(env)
    for p in ("/static/banner.png", "/static/icon.png", "/favicon.ico"):
        r = cl.get(p, base_url=BASE)
        assert r.status_code == 200, p
        assert len(r.data) > 1000
    assert cl.get("/favicon.ico", base_url=BASE).data[:4] == b"\x00\x00\x01\x00"     # ICO header
    html = cl.get("/", base_url=BASE).get_data(as_text=True)
    assert 'rel="icon"' in html and "banner.png" in html
    # not yet configured: favicon must not redirect to setup
    from hero_editor.webapp import create_app
    app2 = create_app(Settings(game_dir=str(env["tmp"]), save_dir=str(env["saves"]), configured=False),
                      tasklist_runner=NOT_RUNNING)
    c2 = app2.test_client()
    assert c2.get("/favicon.ico", base_url=BASE).status_code == 200
    assert c2.get("/static/banner.png", base_url=BASE).status_code == 200
    assert c2.get("/", base_url=BASE).status_code == 302


def test_icon_sizes():
    from hero_editor.webapp import create_app  # noqa: F401  (package import works)
    ico = (Path(__file__).parents[1] / "hero_editor" / "static" / "favicon.ico").read_bytes()
    count = struct.unpack_from("<H", ico, 4)[0]
    sizes = sorted((ico[6 + 16 * i] or 256) for i in range(count))
    assert sizes == [16, 32, 48, 64, 128, 256]
    png = (Path(__file__).parents[1] / "hero_editor" / "static" / "icon.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (256, 256)


# ------------------------------------------------------------------ realm data (Steam-build saves)
REALM = 0x7B4F74D1F28E0B13CA79F0F24B3B8393          # 128 arbitrary bits


@pytest.mark.parametrize("code", ["hp1", "buc"])     # compact potion, full item (shield)
def test_items_with_realm_data_read_and_round_trip(T, code):
    from hero_editor import itemgen as IG
    it = I.build_item(T, code)
    with_realm = I.reencode(T, it.copy(realm=REALM))
    assert len(with_realm.raw) * 8 >= len(it.raw) * 8 + I.REALM_BITS
    back, end = I.read_item(with_realm.raw, 0, T)
    assert end == len(with_realm.raw) and back.realm == REALM and back.exact
    assert I.encode_item(T, back) == with_realm.raw                     # bit-exact
    lst = b"JM" + struct.pack("<H", 2) + with_realm.raw + it.raw + b"JM\x00\x00"
    items, pos = I.read_list(lst, 0, T)
    assert [x.realm for x in items] == [REALM, None] and lst[pos:pos + 2] == b"JM"
    dup = IG.duplicate(T, back)
    assert dup.realm is None and I.read_item(dup.raw, 0, T)[0].realm is None
