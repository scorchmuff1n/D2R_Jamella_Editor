"""Runtime game art from the user's OWN install (read-only): skill icons and inventory item
graphics, decoded from D2R .sprite files into PNGs in the editor's cache folder.

Nothing is written to the game folder and no game art ships with the editor. Every step is
optional: if a file is missing or cannot be decoded, the UI keeps its lettered / coloured tiles.

Paths (v0.3.5: checked against the file list and sample files of a real D2R 3.3 install):
  skill icons  data/hd/global/ui/spells/<xx>skillicon.sprite, directly under spells/:
               aam = Amazon, sso = Sorceress, ne, pa, ba, dr, aas = Assassin, wa = Warlock
               (hr = hireling skills, s = general skills - not used). 60 frames each; the
               frame of a skill = SkillDesc.txt IconCel (even = normal, odd = pressed).
               A <class>/ sub folder and 2-letter names are still accepted (fuzzy fallback).
  item art     data/hd/items/items.json maps item code -> asset "<group>/<name>"; the sprite is
               data/hd/global/ui/items/<weapon|armor|misc>/<asset>.sprite for 684 of 692 codes;
               charms, torch, herb sit directly in misc/ (<name>.sprite), ring and gold use a
               doubled first letter (misc/rring.sprite, misc/ggold.sprite).
  portraits    D2R has no 2D HD class portraits (its character select uses 3D models). The
               classic character-select animations are used instead:
               data/global/ui/frontend/<aam|sso|nne|ppa|bba|ddz|aas|wwk>nu3.dc6 (selected idle,
               lit; + <..>nu3s.dc6 glow overlay where present), palette
               data/global/palette/menupal.dat. In 3.3 the Warlock files (wwk*) are byte-identical
               copies of the Necromancer's, so a class whose file equals another class's is
               refused and gets the generated sigil. If no DC6 exists the old fuzzy search of
               data/hd/global/ui/*.sprite for portrait-like names is tried.
  frames       data/hd/global/ui/frontend/hd/final/frontend_portraitframe.sprite (147x180) and
               data/hd/global/ui/panel/portraitframe.sprite (120x120) frame the pictures.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from . import dc6 as DC
from . import sprite as S

ART_SCHEMA = 3   # 2: + class portraits (v0.3.4); 3: real paths, DC6 portraits, frames, stride fix (v0.3.5)
SPELLS = "data/hd/global/ui/spells/"
ITEMS_JSON = "data/hd/items/items.json"
ITEM_UI = "data/hd/global/ui/items/"
CLASS_KEYS = {"ama": ("aam", "amazon", "am"), "sor": ("sso", "sorceress", "so"), "nec": ("ne", "necromancer"),
              "pal": ("pa", "paladin"), "bar": ("ba", "barbarian"), "dru": ("dr", "druid"),
              "ass": ("aas", "assassin", "as"), "war": ("wa", "warlock", "wl", "wr", "wk")}
FRONTEND = "data/global/ui/frontend/"
MENU_PAL = ("data/global/palette/menupal.dat", "data/global/palette/act1/pal.dat", "data/global/palette/pal.dat")
CLASS_DC6 = {"ama": "aam", "sor": "sso", "nec": "nne", "pal": "ppa", "bar": "bba", "dru": "ddz", "ass": "aas",
             "war": "wwk"}
FRAME_FILES = {"portrait": "data/hd/global/ui/frontend/hd/final/frontend_portraitframe.sprite",
               "avatar": "data/hd/global/ui/panel/portraitframe.sprite"}
PORTRAIT_ASPECT = 147 / 180
_ICON_RE = re.compile(r"^data/hd/global/ui/spells/(?:([a-z0-9_]+)/)?([a-z0-9_]*?)skillicon(\.lowend)?\.sprite$")
CAT_DIR = {"weapon": ("weapon", "weapons"), "armor": ("armor",), "misc": ("misc",)}
SKILL_PX, CELL_PX = 56, 32
PORTRAIT_PX = 240
CLASS_FULL = {"ama": "amazon", "sor": "sorceress", "nec": "necromancer", "pal": "paladin", "bar": "barbarian",
              "dru": "druid", "ass": "assassin", "war": "warlock"}
_PORTRAIT_WORDS = {"portrait": 6, "portraits": 6, "charselect": 4, "characterselect": 4, "classselect": 4,
                   "frontend": 3, "characterselection": 4, "selection": 2, "select": 2, "class": 1, "party": 1,
                   "classicon": 3, "icon": 1}
_PORTRAIT_BAD = ("skillicon", "skilltree", "spells/", "/items/", "hireling", "mercenar", "button", "tab")
_lock = threading.Lock()
_status: dict = {}


def art_dir(cache_dir, key: str) -> Path:
    safe = "".join(ch for ch in key if ch.isalnum())[:64] or "unknown"
    return Path(cache_dir) / safe / "art"


def load_manifest(cache_dir, key: str) -> dict | None:
    p = art_dir(cache_dir, key) / "art.json"
    try:
        m = json.loads(p.read_text("utf-8"))
        return m if m.get("schema") == ART_SCHEMA and m.get("build_key") == key else None
    except (OSError, ValueError):
        return None


def class_icon_files(paths) -> dict[str, str]:
    """{class code: sprite path} found in the install, full-size preferred over .lowend."""
    best: dict[str, tuple[int, str]] = {}
    for p in paths:
        m = _ICON_RE.match(p.lower())
        if not m:
            continue
        folder, pre, low = m.group(1) or "", m.group(2) or "", bool(m.group(3))
        for code, keys in CLASS_KEYS.items():
            if folder in keys or pre in keys:
                rank = (0 if pre == keys[0] else 1 if folder else 2) + (4 if low else 0)
                if code not in best or rank < best[code][0]:
                    best[code] = (rank, p)
    return {c: v[1] for c, v in best.items()}


def _fit(w: int, h: int, rgba, target_w: int):
    f = max(1, w // max(1, target_w))
    return S.shrink(w, h, rgba, f) if f > 1 else (w, h, rgba)


def skill_icons(read, paths, skills: dict, out: Path, problems: list) -> dict:
    """skills = {id: {"cls", "ic"}}; writes skills/<id>.png, returns {id: rel path}."""
    files = class_icon_files(paths)
    done = {}
    for cls, path in sorted(files.items()):
        try:
            hd, rgba = S.decode(read(path))
        except Exception as e:  # noqa: BLE001 - optional art
            problems.append(f"{path}: {e}")
            continue
        n = S.count(hd)
        for sid, v in skills.items():
            ic = v.get("ic")
            if v.get("cls") != cls or ic is None or not 0 <= int(ic) < n:
                continue
            w, h, px = S.frame(hd, rgba, int(ic))
            w, h, px = _fit(w, h, px, SKILL_PX)
            (out / "skills").mkdir(parents=True, exist_ok=True)
            (out / "skills" / f"{int(sid)}.png").write_bytes(S.png(w, h, px))
            done[str(int(sid))] = f"skills/{int(sid)}.png"
    missing = sorted(set(CLASS_KEYS) - set(files))
    if missing:
        problems.append("no skill icon sprite found for: " + ", ".join(missing))
    return done


def portrait_candidates(paths) -> dict[str, list[tuple[int, str]]]:
    """{class code: [(score, path), ...]} best first; only data/hd/global/ui/*.sprite paths."""
    out: dict[str, list] = {}
    for p in paths:
        low = p.lower()
        if not (low.startswith("data/hd/global/ui/") and low.endswith(".sprite")):
            continue
        if any(b in low for b in _PORTRAIT_BAD):
            continue
        toks = set(re.split(r"[/_.\-]+", low))
        words = sum(v for w, v in _PORTRAIT_WORDS.items() if w in toks or (len(w) > 6 and w in low))
        if not words:
            continue
        for code, name in CLASS_FULL.items():
            if name in low:
                score = words * 10 - (5 if ".lowend." in low else 0) - low.count("/")
                out.setdefault(code, []).append((score, p))
    for v in out.values():
        v.sort(key=lambda t: (-t[0], t[1]))
    return out


def _hd_portrait(read, cands, problems):
    for _score, path in cands[:4]:
        try:
            hd, rgba = S.decode(read(path))
            w, h, px = S.frame(hd, rgba, 0)
        except Exception as e:  # noqa: BLE001
            problems.append(f"{path}: {e}")
            continue
        if min(w, h) >= 32:
            return path, w, h, px
    return None


def _window(w, h, rgba, x0, y0, cw, ch):
    """Cut a cw x ch window at (x0, y0); outside the image is transparent."""
    out = bytearray(cw * ch * 4)
    for y in range(ch):
        sy = y0 + y
        if not 0 <= sy < h:
            continue
        a, b = max(0, x0), min(w, x0 + cw)
        if a < b:
            out[(y * cw + a - x0) * 4:(y * cw + b - x0) * 4] = rgba[(sy * w + a) * 4:(sy * w + b) * 4]
    return out


def figure_crops(w, h, rgba, base=None):
    """(portrait 147:180 window from the head down, square head window) of a composed figure.
    base = (w, h, rgba) of the figure without glow overlays, used to find the body."""
    bw, bh, bp = base or (w, h, rgba)
    ys = [y for y in range(bh) if any(bp[(y * bw + x) * 4 + 3] for x in range(bw))]
    if not ys:
        raise DC.DC6Error("empty figure")
    top, fh = ys[0], ys[-1] - ys[0] + 1
    y_a, y_b = top + fh * 3 // 100, top + max(2, fh * 14 // 100)
    head = sorted(x for y in range(y_a, y_b) for x in range(bw) if bp[(y * bw + x) * 4 + 3])
    if not head:
        head = [x for x in range(bw) if bp[(top * bw + x) * 4 + 3]]
    cx = head[len(head) // 2]                       # median: a spear tip or plume does not pull it
    ox, oy = (w - bw) // 2, (h - bh) // 2
    ph = max(32, int(fh * 0.66))
    pw = int(ph * PORTRAIT_ASPECT)
    py = top + oy - max(4, fh // 30)
    portrait = (pw, ph, _window(w, h, rgba, cx + ox - pw // 2, py, pw, ph))
    hs = max(24, int(fh * 0.24))
    av = (hs, hs, _window(w, h, rgba, cx + ox - hs // 2, top + oy - max(2, fh // 60), hs, hs))
    return portrait, av


def _dc6_frame(read, path, pal, i=0):
    data = read(path)
    hd = DC.header(data)
    return DC.frame_rgba(data, hd, min(i, len(hd["pointers"]) - 1), pal)


def class_portraits(read, paths, out: Path, problems: list, has=None) -> tuple[dict, dict, dict]:
    """Writes portraits/<class>.png (+ <class>_head.png); returns ({class: rel}, {class: head rel},
    {class: source path}). Classic DC6 character-select art first, fuzzy HD sprite search second."""
    pathset = set(paths)
    has = has or pathset.__contains__
    done, heads, used = {}, {}, {}
    pal, digests = None, {}
    for pp in MENU_PAL:
        if has(pp):
            try:
                pal = DC.palette(read(pp))
                break
            except Exception as e:  # noqa: BLE001
                problems.append(f"{pp}: {e}")
    if pal is None:
        problems.append("no menu palette (data/global/palette/menupal.dat) - classic class art not used")
    cands = portrait_candidates(paths)

    def save(code, pic, head, src):
        (out / "portraits").mkdir(parents=True, exist_ok=True)
        (out / "portraits" / f"{code}.png").write_bytes(S.png(*pic))
        done[code], used[code] = f"portraits/{code}.png", src
        if head:
            (out / "portraits" / f"{code}_head.png").write_bytes(S.png(*head))
            heads[code] = f"portraits/{code}_head.png"

    for code, pre in CLASS_DC6.items():
        path = f"{FRONTEND}{pre}nu3.dc6"
        if pal is not None and has(path):
            try:
                raw = read(path)
                dig = hashlib.sha1(raw).hexdigest()
                twin = digests.get(dig)
                if twin:
                    problems.append(f"{path} is identical to the {CLASS_FULL[twin]} file - the install has no "
                                    f"own character-select art for {CLASS_FULL[code]} (generated portrait used)")
                    continue
                digests[dig] = code
                fi, px = _dc6_frame(read, path, pal)
                layers = [(fi, px, "normal")]
                over = f"{FRONTEND}{pre}nu3s.dc6"
                if has(over):
                    try:
                        layers.append((*_dc6_frame(read, over, pal), "add"))
                    except Exception as e:  # noqa: BLE001
                        problems.append(f"{over}: {e}")
                W, H, comp = DC.compose(layers)
                bW, bH, bpx = DC.compose([(fi, px, "normal")])
                # the base figure inside the composed canvas: same offsets -> place it
                x0 = min(f["ox"] for f, _p, _m in layers)
                y0 = min(f["oy"] - f["h"] for f, _p, _m in layers)
                base = (W, H, _window(bW, bH, bpx, x0 - fi["ox"], y0 - (fi["oy"] - fi["h"]), W, H))
                pic, head = figure_crops(W, H, comp, base)
                save(code, pic, head, path)
                continue
            except Exception as e:  # noqa: BLE001
                problems.append(f"{path}: {e}")
        best = _hd_portrait(read, cands.get(code, []), problems)
        if best:
            path, w, h, px = best
            save(code, _fit(w, h, px, PORTRAIT_PX), None, path)
    missing = [CLASS_FULL[c] for c in CLASS_FULL if c not in done]
    if missing:
        problems.append("no class portrait found for: " + ", ".join(missing) + " (generated portraits are used)")
    return done, heads, used


def portrait_frames(read, has, out: Path, problems: list) -> dict:
    """The game's own HD portrait frames -> frames/<name>.png (optional)."""
    done = {}
    for name, path in FRAME_FILES.items():
        if not has(path):
            continue
        try:
            hd, rgba = S.decode(read(path))
            w, h, px = S.frame(hd, rgba, 0)
        except Exception as e:  # noqa: BLE001
            problems.append(f"{path}: {e}")
            continue
        (out / "frames").mkdir(parents=True, exist_ok=True)
        (out / "frames" / f"{name}.png").write_bytes(S.png(w, h, px))
        done[name] = f"frames/{name}.png"
    return done


def _items_json(raw: bytes) -> dict[str, str]:
    data = json.loads(raw.decode("utf-8-sig"))
    out = {}
    rows = data if isinstance(data, list) else [data]
    for row in rows:
        if isinstance(row, dict):
            for code, v in row.items():
                if isinstance(v, dict) and v.get("asset"):
                    out[code.strip()] = str(v["asset"]).strip().lower()
    return out


def item_sprite_path(has, asset: str, cat: str) -> str | None:
    name = asset.rsplit("/", 1)[-1]
    tries = []
    for d in CAT_DIR.get(cat, ("misc",)) + ("weapon", "armor", "misc", ""):
        pre = f"{ITEM_UI}{d + '/' if d else ''}"
        tries += [pre + asset, pre + name]
    tries.append(f"{ITEM_UI}misc/{name[:1]}{name}")        # ring -> rring, gold -> ggold (real 3.3 names)
    seen = set()
    for base in tries:
        if base in seen:
            continue
        seen.add(base)
        for suffix in (".lowend.sprite", ".sprite"):
            if has(base + suffix):
                return base + suffix
    return None


def item_art(read, has, items: dict, out: Path, problems: list) -> dict:
    """items = item table rows {code: {"c", "w", "h"}}; writes items/<code>.png."""
    try:
        assets = _items_json(read(ITEMS_JSON))
    except KeyError:
        problems.append(f"{ITEMS_JSON} not found in the install - item tiles stay text")
        return {}
    except Exception as e:  # noqa: BLE001
        problems.append(f"{ITEMS_JSON}: {e}")
        return {}
    done, miss = {}, 0
    for code, info in items.items():
        asset = assets.get(code)
        if not asset or not re.fullmatch(r"[a-z0-9_\-/]+", asset):
            continue
        path = item_sprite_path(has, asset, info.get("c", "misc"))
        if not path:
            miss += 1
            continue
        try:
            hd, rgba = S.decode(read(path))
            w, h, px = S.frame(hd, rgba, 0)
            w, h, px = _fit(w, h, px, CELL_PX * max(1, int(info.get("w") or 1)))
        except Exception as e:  # noqa: BLE001
            problems.append(f"{path}: {e}")
            continue
        safe = re.sub(r"[^a-z0-9]", "_", code.lower())
        (out / "items").mkdir(parents=True, exist_ok=True)
        (out / "items" / f"{safe}.png").write_bytes(S.png(w, h, px))
        done[code] = f"items/{safe}.png"
    if miss:
        problems.append(f"{miss} item codes from items.json had no sprite at the expected path")
    return done


def extract_art(session, key: str, cache_dir, tables: dict) -> dict:
    """Decode the art with an open read-only CascSession; write PNGs + art.json."""
    out = art_dir(cache_dir, key)
    out.mkdir(parents=True, exist_ok=True)
    problems: list = []
    paths = list(session.paths())
    skills = skill_icons(session.read, paths, tables.get("skills") or {}, out, problems)
    it = (tables.get("item_tables") or {}).get("items") or {}
    items = item_art(session.read, session.has, it, out, problems)
    portraits, avatars, portrait_files = class_portraits(session.read, paths, out, problems, session.has)
    frames = portrait_frames(session.read, session.has, out, problems)
    man = {"schema": ART_SCHEMA, "build_key": key, "time": int(time.time()), "skills": skills, "items": items,
           "portraits": portraits, "avatars": avatars, "frames": frames, "portrait_files": portrait_files,
           "icon_files": class_icon_files(paths), "problems": problems[:50]}
    (out / "art.json").write_text(json.dumps(man, indent=1), "utf-8")
    return man


def status() -> dict:
    with _lock:
        return dict(_status)


def start_background(game_dir, cache_dir, key: str, tables: dict, on_done=None) -> bool:
    """Run extract_art in a daemon thread (once at a time)."""
    from .gamedata import CascSession, _ensure_not_inside

    with _lock:
        if _status.get("running"):
            return False
        _status.clear()
        _status.update(running=True, started=time.time(), error=None)

    def run():
        try:
            _ensure_not_inside(Path(cache_dir), Path(game_dir))
            man = extract_art(CascSession(game_dir), key, cache_dir, tables)
            with _lock:
                _status.update(running=False, done=True, skills=len(man["skills"]), items=len(man["items"]))
            if on_done:
                on_done(man)
        except Exception as e:  # noqa: BLE001 - art is optional; report it
            with _lock:
                _status.update(running=False, done=False, error=str(e))
    threading.Thread(target=run, name="d2r-art", daemon=True).start()
    return True
