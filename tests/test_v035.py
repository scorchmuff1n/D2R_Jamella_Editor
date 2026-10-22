"""v0.3.5: real D2R 3.3 art paths, DC6 decoder + palette, sprite cell stride, classic
character-select portraits, game portrait frames. Synthetic data only - the real sample files
used to check the decoders on the build box are not part of the package."""
import json
import struct

from flask import render_template_string

from casc_fixture import build_fake_install
from test_m3 import BASE
from test_v032 import _client32, _rgba
from hero_editor import __version__
from hero_editor import dc6 as DC
from hero_editor import gameart as GA
from hero_editor import gamedata as G
from hero_editor import sprite as S


def test_version():
    assert __version__.count(".") == 2


# ------------------------------------------------------------------ DC6 + palette
def _pal():
    """BGR triplets: index i -> (r=i, g=255-i, b=i//2)."""
    return bytes(b for i in range(256) for b in (i // 2, 255 - i, i))


def test_palette_is_bgr():
    p = DC.palette(_pal())
    assert p[10] == (10, 245, 5) and len(p) == 256


def test_dc6_round_trip_rle_and_bottom_up():
    w, h = 140, 3                                             # > 127 to force split runs
    idx = bytes(((x + y * 7) % 200) + 1 if (x // 10) % 3 else 0 for y in range(h) for x in range(w))
    data = DC.build([(w, h, -5, 40, idx), (2, 2, 0, 0, bytes([1, 0, 0, 9]))])
    hd = DC.header(data)
    assert hd["directions"] == 1 and hd["frames"] == 2
    fi = DC.frame_info(data, hd, 0)
    assert (fi["w"], fi["h"], fi["ox"], fi["oy"]) == (140, 3, -5, 40)
    assert bytes(DC.indices(data, fi)) == idx                 # rows were stored bottom-up
    fi2, px = DC.frame_rgba(data, hd, 1, DC.palette(_pal()))
    assert px[0:4] == bytes((1, 254, 0, 255)) and px[4:8] == b"\0\0\0\0"   # index 0 transparent
    assert px[12:16] == bytes((9, 246, 4, 255))


def test_dc6_errors():
    import pytest
    with pytest.raises(DC.DC6Error):
        DC.header(b"\x05\0\0\0" + b"\0" * 30)
    with pytest.raises(DC.DC6Error):
        DC.frame_info(DC.build([(1, 1, 0, 0, b"\1")]), DC.header(DC.build([(1, 1, 0, 0, b"\1")])), 3)


def test_compose_offsets_and_additive_overlay():
    pal = DC.palette(_pal())
    a = DC.build([(4, 4, 0, 4, bytes([50] * 16))])
    b = DC.build([(2, 2, 3, 2, bytes([20] * 4))])            # overlaps the corner and sticks out
    fa, pa = DC.frame_rgba(a, DC.header(a), 0, pal)
    fb, pb = DC.frame_rgba(b, DC.header(b), 0, pal)
    W, H, out = DC.compose([(fa, pa, "normal"), (fb, pb, "add")])
    assert (W, H) == (5, 4)
    q = (0 * W + 3) * 4                                       # overlap: lightened
    assert out[q:q + 3] == bytes((70, 255, 35))
    q = (0 * W + 4) * 4                                       # glow on empty background
    assert out[q + 3] == max(20, 235, 10)
    w, h, c = DC.crop(W, H, out, pad=0)
    assert (w, h) == (5, 4)


# ------------------------------------------------------------------ sprite cell stride (real layout)
def test_sprite_cells_wider_than_frames():
    frames = [(6, 2, _rgba(6, 2, (i * 40, 0, 0, 255))) for i in range(5)]
    data = S.build(frames, gap=2)
    hd, px = S.decode(data)
    assert hd["frame_w"] == 6 and hd["stride"] == 8 and hd["width"] == 40 and S.count(hd) == 5
    for i in range(5):
        w, h, f = S.frame(hd, px, i)
        assert (w, h) == (6, 2) and f[0:4] == bytes((i * 40, 0, 0, 255))    # no drift
    # the old reading (frame i at i * frame_w) would have drifted into the divider
    assert px[(0 * 40 + 6) * 4:(0 * 40 + 6) * 4 + 4] == b"\x0a\x09\x09\xff"


# ------------------------------------------------------------------ real 3.3 path names (from the file list)
def test_real_skill_icon_names():
    paths = ["data/hd/global/ui/spells/" + n + ".sprite" for n in
             ("aamskillicon", "aasskillicon", "baskillicon", "drskillicon", "hrskillicon", "neskillicon",
              "paskillicon", "sskillicon", "ssoskillicon", "waskillicon", "aamskillicon.lowend")]
    got = GA.class_icon_files(paths)
    assert got == {"ama": paths[0], "ass": paths[1], "bar": paths[2], "dru": paths[3], "nec": paths[5],
                   "pal": paths[6], "sor": paths[8], "war": paths[9]}
    # older guesses still work
    assert GA.class_icon_files(["data/hd/global/ui/spells/amazon/amskillicon.sprite"]) == \
        {"ama": "data/hd/global/ui/spells/amazon/amskillicon.sprite"}


def test_real_item_sprite_paths():
    have = {"data/hd/global/ui/items/misc/charm_small.lowend.sprite", "data/hd/global/ui/items/misc/rring.sprite",
            "data/hd/global/ui/items/misc/ggold.sprite", "data/hd/global/ui/items/weapon/axe/hand_axe.sprite",
            "data/hd/global/ui/items/misc/amulet/amulet.lowend.sprite", "data/hd/global/ui/items/misc/amulet/amulet.sprite"}
    f = have.__contains__
    assert GA.item_sprite_path(f, "charm/charm_small", "misc") == "data/hd/global/ui/items/misc/charm_small.lowend.sprite"
    assert GA.item_sprite_path(f, "ring/ring", "misc") == "data/hd/global/ui/items/misc/rring.sprite"
    assert GA.item_sprite_path(f, "gold/gold", "misc") == "data/hd/global/ui/items/misc/ggold.sprite"
    assert GA.item_sprite_path(f, "axe/hand_axe", "weapon") == "data/hd/global/ui/items/weapon/axe/hand_axe.sprite"
    assert GA.item_sprite_path(f, "amulet/amulet", "misc").endswith("amulet/amulet.lowend.sprite")
    assert GA.item_sprite_path(f, "nope/nope", "misc") is None


# ------------------------------------------------------------------ classic character-select portraits
def _figure(w, h, color, head_x):
    """indices for a stick figure: head block at head_x, body below, a 'spear' at the far left top."""
    idx = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            if y < h // 6 and abs(x - head_x) < 4 or y >= h // 6 and abs(x - w // 2) < w // 4 or x == 0 and y < h // 3:
                idx[y * w + x] = color
    return bytes(idx)


def _dc6_install(tmp_path):
    fig = lambda c: DC.build([(40, 120, -20, 100, _figure(40, 120, c, 22))])
    nec = fig(30)
    files = {
        "data/global/palette/menupal.dat": _pal(),
        "data/global/ui/frontend/aamnu3.dc6": fig(10),
        "data/global/ui/frontend/nnenu3.dc6": nec,
        "data/global/ui/frontend/nnenu3s.dc6": DC.build([(60, 140, -30, 110, bytes([200] * 60 * 140))]),
        "data/global/ui/frontend/wwknu3.dc6": nec,                          # 3.3: a copy of the Necromancer's
        "data/global/ui/frontend/ssonu3.dc6": b"broken",
        "data/hd/global/ui/frontend/hd/final/frontend_portraitframe.sprite": S.build([(14, 18, _rgba(14, 18, (200, 200, 200, 255)))]),
        "data/hd/global/ui/panel/portraitframe.sprite": S.build([(12, 12, _rgba(12, 12, (200, 160, 60, 255)))]),
    }
    return build_fake_install(tmp_path / "game", files), files


def test_dc6_portraits_duplicate_refused_and_frames(tmp_path):
    root, files = _dc6_install(tmp_path)
    sess = G.CascSession(root)
    problems = []
    done, heads, used = GA.class_portraits(sess.read, list(sess.paths()), tmp_path / "out", problems, sess.has)
    assert set(done) == {"ama", "nec"} and set(heads) == {"ama", "nec"}
    assert used == {"ama": "data/global/ui/frontend/aamnu3.dc6", "nec": "data/global/ui/frontend/nnenu3.dc6"}
    assert any("wwknu3.dc6 is identical to the necromancer file" in p for p in problems)
    assert any("ssonu3.dc6" in p for p in problems)
    miss = next(p for p in problems if p.startswith("no class portrait found"))
    assert "warlock" in miss and "sorceress" in miss and "amazon" not in miss
    png = (tmp_path / "out" / "portraits" / "ama.png").read_bytes()
    w, h = struct.unpack(">II", png[16:24])
    assert h == int(120 * 0.66) and w == int(h * 147 / 180)               # portrait window from the head down
    hw, hh = struct.unpack(">II", (tmp_path / "out" / "portraits" / "ama_head.png").read_bytes()[16:24])
    assert hw == hh == int(120 * 0.24)
    fr = GA.portrait_frames(sess.read, sess.has, tmp_path / "out", problems)
    assert fr == {"portrait": "frames/portrait.png", "avatar": "frames/avatar.png"}
    assert struct.unpack(">II", (tmp_path / "out" / "frames" / "portrait.png").read_bytes()[16:24]) == (14, 18)
    assert not any(p.name.endswith(".png") for p in root.rglob("*"))


def test_figure_crop_centres_on_the_head_not_the_spear():
    w, h = 60, 120
    idx = _figure(w, h, 5, 40)
    px = bytearray(w * h * 4)
    for i, c in enumerate(idx):
        if c:
            px[i * 4:i * 4 + 4] = b"\xff\xff\xff\xff"
    (pw, ph, pic), (sw, sh, head) = GA.figure_crops(w, h, px)
    # head centre (x = 40) lands in the middle of the head window
    mid = sw // 2
    assert head[((sh // 3) * sw + mid) * 4 + 3] == 255


def test_manifest_and_web_use_frames_and_avatars(env, tmp_path):
    app, cl, tok, token = _client32(env)
    root, _f = _dc6_install(env["tmp"])
    key = G.build_key(root)
    s = app.config["SETTINGS"]
    man = GA.extract_art(G.CascSession(root), key, s.cache_dir, {"skills": {}, "item_tables": {"items": {}}})
    assert man["schema"] == GA.ART_SCHEMA == 3
    assert man["avatars"]["ama"] == "portraits/ama_head.png" and man["frames"]["avatar"] == "frames/avatar.png"
    app.config["ART"] = man
    assert cl.get("/art/frames/portrait.png", base_url=BASE).data[:4] == b"\x89PNG"
    assert cl.get("/art/portraits/ama_head.png", base_url=BASE).status_code == 200
    assert cl.get("/art/frames/other.png", base_url=BASE).status_code == 404
    tpl = '{% from "_portrait.html" import portrait with context %}{{ portrait(c) }}|{{ portrait(c, true) }}'
    with app.test_request_context(base_url=BASE):
        big, small = render_template_string(tpl, c="Amazon", art=man).split("|")
        war = render_template_string(tpl, c="Warlock", art=man)
    assert 'src="/art/portraits/ama.png"' in big and 'class="cp-frame" src="/art/frames/portrait.png"' in big
    assert 'src="/art/portraits/ama_head.png"' in small and "/art/frames/avatar.png" in small
    assert "cportrait gen" in war and "Warlock sigil" in war
    page = cl.get("/setup", base_url=BASE).get_data(as_text=True)
    assert "2/8 class portraits" in page and "copies of the Necromancer" in page
