"""v0.3.4: class portraits (runtime extraction + generated fallback), magic-writing banner border,
gold / silver theme, rename to "D2R Jamella Editor". Synthetic data only - no game art."""
import json
import re
import struct

import pytest
from flask import render_template_string

from casc_fixture import build_fake_install
from test_m3 import BASE
from test_v032 import _client32, _rgba
from hero_editor import APP_NAME, __version__
from hero_editor import gamedata as G
from hero_editor import gameart as GA
from hero_editor import ornament as ORN
from hero_editor import sprite as S

CLASSES = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin", "Warlock"]
CODES = ["ama", "sor", "nec", "pal", "bar", "dru", "ass", "war"]


def test_version_and_name():
    assert __version__.count(".") == 2 and APP_NAME == "D2R Jamella Editor"


# ------------------------------------------------------------------ portrait discovery
PATHS = ["data/hd/global/ui/frontend/portraits/amazon_portrait.sprite",
         "data/hd/global/ui/frontend/portraits/amazon_portrait.lowend.sprite",
         "data/hd/global/ui/spells/amazon/amskillicon.sprite",                # skill icons: never a portrait
         "data/hd/global/ui/hireling/amazon_portrait.sprite",                 # mercenary: refused
         "data/hd/global/ui/charselect/warlock.sprite",
         "data/hd/global/ui/panel/sorceress_button.sprite",                   # button: refused
         "data/hd/global/ui/misc/druid.sprite",                               # no portrait-like word
         "data/hd/items/portrait_paladin.sprite"]                             # not under global/ui


def test_portrait_candidates_heuristic():
    got = GA.portrait_candidates(PATHS)
    assert set(got) == {"ama", "war"}
    assert [p for _s, p in got["ama"]] == [PATHS[0], PATHS[1]]                  # full size before .lowend
    assert got["war"][0][1] == PATHS[4]


def test_class_portraits_extract_and_fallback(tmp_path):
    files = {PATHS[0]: S.build([(120, 120, _rgba(120, 120, (200, 150, 60, 255))),
                                (120, 120, _rgba(120, 120, (1, 1, 1, 255)))]),
             PATHS[1]: S.build([(60, 60, _rgba(60, 60, (9, 9, 9, 255)))]),
             PATHS[4]: b"broken",
             "data/hd/global/ui/frontend/portraits/paladin_portrait.sprite": S.build([(8, 8, _rgba(8, 8, (5, 5, 5, 255)))])}
    root = build_fake_install(tmp_path / "game", files)
    sess = G.CascSession(root)
    problems = []
    done, _heads, used = GA.class_portraits(sess.read, list(files), tmp_path / "out", problems)
    assert done == {"ama": "portraits/ama.png"} and used["ama"] == PATHS[0]
    png = (tmp_path / "out" / "portraits" / "ama.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (120, 120)
    assert any("warlock.sprite" in p for p in problems)                         # broken sprite reported
    miss = next(p for p in problems if p.startswith("no class portrait"))
    assert "paladin" in miss and "warlock" in miss and "amazon" not in miss     # 8x8 is too small
    assert not any(p.name.endswith(".png") for p in root.rglob("*"))          # game folder untouched


def test_extract_art_manifest_has_portraits(tmp_path):
    files = {PATHS[0]: S.build([(120, 120, _rgba(120, 120, (200, 150, 60, 255)))])}
    root = build_fake_install(tmp_path / "game", files)
    key = G.build_key(root)
    man = GA.extract_art(G.CascSession(root), key, tmp_path / "cache", {"skills": {}, "item_tables": {"items": {}}})
    assert man["schema"] == GA.ART_SCHEMA >= 2
    assert man["portraits"] == {"ama": "portraits/ama.png"} and man["portrait_files"]["ama"] == PATHS[0]
    assert GA.load_manifest(tmp_path / "cache", key)["portraits"]["ama"] == "portraits/ama.png"
    old = json.loads((GA.art_dir(tmp_path / "cache", key) / "art.json").read_text())
    old["schema"] = 1
    (GA.art_dir(tmp_path / "cache", key) / "art.json").write_text(json.dumps(old))
    assert GA.load_manifest(tmp_path / "cache", key) is None                     # v0.3.3 cache re-extracts


# ------------------------------------------------------------------ portrait rendering
TPL = '{% from "_portrait.html" import portrait with context %}{{ portrait(c) }}|{{ portrait(c, true) }}'


@pytest.mark.parametrize("i", range(8))
def test_fallback_portrait_renders_per_class(env, i):
    app, cl, tok, token = _client32(env)
    with app.test_request_context(base_url=BASE):
        html = render_template_string(TPL, c=CLASSES[i], art={"portraits": {}})
    big, small = html.split("|")
    assert f'data-class="{CODES[i]}"' in big and "cportrait gen" in big and "<svg" in big
    assert f"{CLASSES[i]} sigil (generated portrait)" in big and CLASSES[i].upper() in big
    assert "cportrait small gen" in small and "<img" not in html
    # each class has its own sigil drawing
    assert re.search(r"<g fill=\"none\"[^>]*>(<path|<circle)", big)


def test_sigils_differ_between_classes(env):
    app, *_ = _client32(env)
    with app.test_request_context(base_url=BASE):
        out = {c: render_template_string('{% from "_portrait.html" import sigil %}{{ sigil(c) }}', c=c) for c in CODES}
    assert len(set(out.values())) == 8


def test_extracted_portrait_used_and_served(env):
    app, cl, tok, token = _client32(env)        # app first, then the install (no auto art thread)
    root = build_fake_install(env["tmp"] / "game", {"data/x.txt": b"x"})
    s = app.config["SETTINGS"]
    key = G.build_key(root)
    d = GA.art_dir(s.cache_dir, key)
    (d / "portraits").mkdir(parents=True, exist_ok=True)
    (d / "portraits" / "bar.png").write_bytes(S.png(1, 1, b"\1\2\3\4"))
    man = {"schema": GA.ART_SCHEMA, "build_key": key, "skills": {}, "items": {},
           "portraits": {"bar": "portraits/bar.png"}, "problems": []}
    (d / "art.json").write_text(json.dumps(man))
    app.config["ART"] = man
    r = cl.get("/art/portraits/bar.png", base_url=BASE)
    assert r.status_code == 200 and r.data[:4] == b"\x89PNG"
    assert cl.get("/art/portraits/ama.png", base_url=BASE).status_code == 404
    with app.test_request_context(base_url=BASE):
        html = render_template_string(TPL, c="Barbarian", art=man)
        other = render_template_string(TPL, c="Druid", art=man)
    assert '<img class="cp-pic" src="/art/portraits/bar.png"' in html and "has-img" in html
    assert "cportrait gen" in other
    page = cl.get("/setup", base_url=BASE).get_data(as_text=True)
    assert "1/8 class portraits" in page and "generated sigil" in page


def test_stats_tab_and_index_show_portraits(env):
    app, cl, tok, token = _client32(env)
    html = cl.get(f"/edit/{token}", base_url=BASE).get_data(as_text=True)
    assert re.search(r'class="panel portrait">\s*<div class="cportrait gen"', html)
    idx = cl.get("/", base_url=BASE).get_data(as_text=True)
    assert "cportrait small" in idx


# ------------------------------------------------------------------ banner border + theme
def test_magic_border_generator():
    a, b = ORN.magic_border(), ORN.magic_border()
    assert a == b and len(a["script"]) >= 12 and a["runes"]                    # deterministic
    nums = [float(x) for d in a["script"] + a["runes"] for x in re.findall(r"-?\d+\.\d", d)]
    xs, ys = nums[0::2], nums[1::2]
    assert min(xs) > -8 and max(xs) < ORN.W + 8 and min(ys) > -8 and max(ys) < ORN.H + 8
    # strokes hug the edge: no point deep inside the key art
    inner = [(x, y) for x, y in zip(xs, ys) if 14 < x < ORN.W - 14 and 14 < y < ORN.H - 14]
    assert not inner


def test_banner_border_theme_and_name_on_pages(env):
    app, cl, tok, token = _client32(env)
    for url in ("/", "/setup", "/create", f"/edit/{token}"):
        html = cl.get(url, base_url=BASE).get_data(as_text=True)
        assert 'class="banner-art"' in html and 'class="magic-border"' in html, url
        assert 'aria-hidden="true"' in html and "feGaussianBlur" in html
        assert f"/static/theme.css?v={__version__}" in html and f"/static/style.css?v={__version__}" in html
        assert html.index("style.css") < html.index("theme.css")                 # theme overrides
        assert "D2R Jamella Editor" in html and "D2R Hero Editor" not in html
        assert f'alt="{APP_NAME} - offline character editor"' in html
    css = cl.get(f"/static/theme.css?v={__version__}", base_url=BASE).get_data(as_text=True)
    assert "--gold:#c9a45c" in css and "#4cc9ff" in css and "#9be8ff" in css
    assert "prefers-reduced-motion" in css and "pointer-events:none" in css
    assert "--teal:#3cc2b4" not in css


def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def test_theme_contrast_wcag_aa():
    css = open(GA.__file__.replace("gameart.py", "static/theme.css"), encoding="utf-8").read()
    var = dict(re.findall(r"--([a-z0-9]+):(#[0-9a-f]{6})", css))
    for fg in ("text", "muted", "gold", "gold2", "silver"):
        for bg in ("bg", "bg2", "panel", "panel2"):
            hi, lo = sorted((_lum(var[fg]), _lum(var[bg])), reverse=True)
            assert (hi + 0.05) / (lo + 0.05) >= 4.5, (fg, bg)


def test_data_folder_unchanged_for_carry_over(monkeypatch, tmp_path):
    """the rename keeps %LOCALAPPDATA%\\D2RHeroEditor so settings / cache carry over"""
    import os
    import types
    from hero_editor import config
    fake = types.SimpleNamespace(name="nt", environ={"LOCALAPPDATA": str(tmp_path)}, path=os.path)
    monkeypatch.setattr(config, "os", fake)
    assert config.app_home() == tmp_path / "D2RHeroEditor"
