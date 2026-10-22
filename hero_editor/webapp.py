"""Flask UI. Bound to 127.0.0.1 only (see __main__.py)."""
from __future__ import annotations

import secrets
from pathlib import Path

import hashlib

from flask import (Flask, abort, flash, redirect, render_template, request, send_from_directory,
                   session, url_for)

from . import d2s as D
from . import gamedata as G
from . import equip as E
from . import itemgen as IG
from . import items as I
from . import itemtext as X
from . import gameart as GA
from . import ornament as ORN
from . import rules as R
from . import __version__, APP_NAME
from .config import Settings, app_home
from .d2s import D2SError
from .guard import GameRunningError
from .workspace import SaveRefused, Workspace, list_characters

TEMPLATE_PATH = Path(__file__).parent / "vendor" / "horadric" / "data" / "template.d2s"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MAX_BODY = 1024 * 1024          # 1 MiB: the editor only receives small forms
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; "
       "object-src 'none'")


def _host_of(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        return (urlsplit(url).hostname or "").strip("[]").lower()
    except ValueError:
        return ""


def load_gamedata(settings: Settings, auto_extract: bool = True) -> G.GameData:
    """Cached tables for this game build; if the cache is missing or from an older
    editor version (e.g. no item tables yet), re-read them from the install (read-only)."""
    try:
        key = G.build_key(settings.game_dir)
        t = G.load_cache(settings.cache_dir, key)
        if t:
            return G.GameData(t)
        if auto_extract and settings.configured:
            return G.GameData(G.extract(settings.game_dir, settings.cache_dir))
    except G.ExtractionError:
        pass
    return G.GameData()


def create_app(settings: Settings | None = None, tasklist_runner=None) -> Flask:
    app = Flask(__name__)
    secret_file = app_home() / "secret.key"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32), "utf-8")
    app.secret_key = secret_file.read_text("utf-8").strip()
    # v1.0.0 hardening: session cookie never sent cross-site, small request bodies only (no uploads)
    app.config.update(SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True,
                      MAX_CONTENT_LENGTH=MAX_BODY, MAX_FORM_MEMORY_SIZE=MAX_BODY)
    app.config["SETTINGS"] = settings or Settings.load()
    app.config["TASKLIST_RUNNER"] = tasklist_runner
    app.config["GAMEDATA"] = load_gamedata(app.config["SETTINGS"])

    def S() -> Settings:
        return app.config["SETTINGS"]

    # ------------------------------------------------------------ v0.3.2 runtime game art
    def _art_key() -> str | None:
        try:
            return G.build_key(S().game_dir)
        except G.ExtractionError:
            return None

    def ART() -> dict:
        """{'skills': {...}, 'items': {...}, 'status': {...}, 'ok': bool}; never raises. Cached per request."""
        from flask import g
        hit = getattr(g, "_art", None)
        if hit is not None:
            return hit
        man = app.config.get("ART")
        if man is None:
            key = _art_key()
            man = GA.load_manifest(S().cache_dir, key) if key else None
            if man:
                app.config["ART"] = man
        st = GA.status()
        g._art = {"skills": (man or {}).get("skills", {}), "items": (man or {}).get("items", {}),
                  "portraits": (man or {}).get("portraits", {}), "avatars": (man or {}).get("avatars", {}),
                  "frames": (man or {}).get("frames", {}),
                  "problems": (man or {}).get("problems", []), "ok": bool(man), "status": st}
        return g._art

    def _start_art(force=False) -> str:
        key = _art_key()
        if not key:
            return "no D2R install found in the game folder (.build.info missing)"
        if not force and GA.load_manifest(S().cache_dir, key):
            return "already extracted"
        t = GD().t
        if not GA.start_background(S().game_dir, S().cache_dir, key, t,
                                   on_done=lambda man: app.config.__setitem__("ART", man)):
            return "already running"
        app.config["ART"] = None
        return "started"


    def GD() -> G.GameData:
        return app.config["GAMEDATA"]

    def WS() -> Workspace:
        return Workspace(S())

    @app.before_request
    def _guards():
        host = (request.host or "").rsplit(":", 1)[0].strip("[]")
        if host not in ALLOWED_HOSTS:
            abort(403)  # blocks DNS-rebinding style access
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            # requests from other web sites: the browser names them in Origin / Referer
            origin = request.headers.get("Origin")
            ref = request.headers.get("Referer")
            if origin is not None and _host_of(origin) not in ALLOWED_HOSTS:
                abort(403)
            if origin is None and ref and _host_of(ref) not in ALLOWED_HOSTS:
                abort(403)
            want, got = session.get("csrf") or "", request.form.get("csrf") or ""
            if not want or not secrets.compare_digest(str(want), str(got)):
                abort(400, "stale form - reload the page")
        if not S().configured and request.endpoint not in ("setup", "static", "favicon"):
            return redirect(url_for("setup"))

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        return resp

    @app.context_processor
    def _ctx():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return {"csrf": session["csrf"], "settings": S(), "gd": GD(), "D": D, "R": R, "version": __version__, "app_name": APP_NAME,
                "art": ART()}

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(Path(app.static_folder), "favicon.ico", mimetype="image/vnd.microsoft.icon")

    # ------------------------------------------------------------ setup
    @app.route("/setup", methods=["GET", "POST"])
    def setup():
        if request.method == "POST":
            s = S()
            s.game_dir = request.form.get("game_dir", "").strip().strip('"\'').strip() or s.game_dir
            s.save_dir = request.form.get("save_dir", "").strip().strip('"\'').strip() or s.save_dir
            if not Path(s.save_dir).is_dir():
                flash(f"Save folder not found: {s.save_dir}", "error")
                return render_template("setup.html")
            s.configured = True
            s.save()
            if request.form.get("extract"):
                return _do_extract()
            app.config["GAMEDATA"] = load_gamedata(s)
            return redirect(url_for("index"))
        return render_template("setup.html")

    def _do_extract():
        try:
            t = G.extract(S().game_dir, S().cache_dir)
            app.config["GAMEDATA"] = G.GameData(t)
            flash(f"Game data loaded: {t['source']}", "ok")
            _start_art()
        except G.ExtractionError as e:
            app.config["GAMEDATA"] = G.GameData()
            flash(f"Extraction unavailable ({e}); using fallback tables.", "error")
        return redirect(url_for("index"))

    @app.post("/extract")
    def extract():
        return _do_extract()

    @app.post("/art/extract")
    def art_extract():
        r = _start_art(force=True)
        flash(f"Game art (skill icons, item graphics) from your install, read-only: {r}. "
              "It runs in the background; reload the page in a minute.", "ok" if r in ("started", "already running") else "error")
        return redirect(request.form.get("next") or url_for("setup"))

    @app.get("/art/<kind>/<name>")
    def art_file(kind, name):
        key = _art_key()
        man = GA.load_manifest(S().cache_dir, key) if key else None
        rel = f"{kind}/{name}"
        listed = {v for k in ("skills", "items", "portraits", "avatars", "frames") for v in (man or {}).get(k, {}).values()}
        if not man or kind not in ("skills", "items", "portraits", "frames") or rel not in listed:
            abort(404)
        return send_from_directory(GA.art_dir(S().cache_dir, key) / kind, name, mimetype="image/png",
                                   max_age=86400)

    # ------------------------------------------------------------ list / view
    @app.get("/")
    def index():
        return render_template("index.html", chars=list_characters(S().save_dir))

    @app.get("/view/<path:filename>")
    def view(filename):
        root = Path(S().save_dir).resolve()
        f = (root / filename).resolve()
        if f.parent != root or f.suffix.lower() != ".d2s" or not f.is_file():
            abort(404)
        try:
            c = D.parse_file(f)
        except D2SError as e:
            flash(f"{filename}: {e}", "error")
            return redirect(url_for("index"))
        return render_template("char.html", c=c, token=None, filename=filename, meta={},
                               fileinfo=_fileinfo(f, c), **_items_ctx(c), **_skills_ctx(c))

    @app.post("/open")
    def open_char():
        try:
            st = WS().stage_existing(request.form["filename"])
        except (D2SError, SaveRefused, OSError) as e:
            flash(str(e), "error")
            return redirect(url_for("index"))
        flash("Staging copy created - edits do not touch your save until you press Save.", "ok")
        return redirect(url_for("edit", token=st.token))

    # ------------------------------------------------------------ create
    @app.route("/create", methods=["GET", "POST"])
    def create():
        if request.method == "POST":
            f = request.form
            try:
                existing = [c["stem"] for c in list_characters(S().save_dir)]
                errs = R.validate_name(f.get("name", ""), existing)
                if errs:
                    raise D2SError("; ".join(errs))
                c = R.create_from_template(
                    TEMPLATE_PATH.read_bytes(), GD(), name=f["name"], class_id=int(f["class_id"]),
                    hardcore=f.get("hardcore") == "1", mode=int(f.get("mode", D.MODE_ROTW)))
                st = WS().stage_new(c)
            except (D2SError, ValueError, KeyError) as e:
                flash(str(e), "error")
                return render_template("create.html", form=f)
            flash("New character staged. Edit it, then press Save to write it to the save folder.", "ok")
            return redirect(url_for("edit", token=st.token))
        return render_template("create.html", form={})

    # ------------------------------------------------------------ edit
    def _staged(token):
        try:
            st = WS().get(token)
            return st, st.load()
        except (KeyError, OSError, ValueError):
            abort(404)

    @app.get("/edit/<token>")
    def edit(token):
        st, c = _staged(token)
        src = Path(S().save_dir) / st.meta["source"] if st.meta.get("source") else None
        return render_template("char.html", c=c, token=token, meta=st.meta, filename=None,
                               fileinfo=_fileinfo(src, c, staged=st.path), **_items_ctx(c), **_skills_ctx(c))

    def _fileinfo(path, c, staged=None) -> dict:
        data = Path(staged).read_bytes() if staged else (Path(path).read_bytes() if path else c.to_bytes())
        return {"path": str(path) if path else "(new character - not saved yet)",
                "size": len(data), "checksum": f"0x{int.from_bytes(data[12:16], 'little'):08X}",
                "version": int.from_bytes(data[4:8], "little"), "map_seed": f"0x{c.map_seed:08X}",
                "staged": bool(staged)}

    def _skills_ctx(c) -> dict:
        skills = GD().class_skills(c.class_name)
        for sk in skills:
            sk["lvl"] = c.skills[sk["i"]] if sk["i"] < len(c.skills) else 0
        trees = [[sk for sk in skills if sk["tree"] == t] for t in range(3)]
        return {"skill_trees": trees, "tree_names": GD().skill_tree_names(c.class_name),
                "skills_generic": not any(sk["id"] is not None for sk in skills)}

    # ------------------------------------------------------------ items
    def _block(c):
        T = GD().item_tables
        if T is None:
            raise I.ItemParseError(GD().item_tables_error)
        return T, I.ItemBlock.parse(bytes(c.tail), T, expansion=c.mode >= D.MODE_LOD, has_merc=bool(c.merc_id))

    def _rev(c) -> str:
        return hashlib.sha256(bytes(c.tail)).hexdigest()[:16]

    # ---- options for the searchable pickers (app.js "combo"): v value, t text, k extra search keys, m meta
    def o_bases(lst):
        return [{"v": b["code"], "t": b["n"], "k": f"{b['code']} {b.get('type', '')} {b.get('tier', '')}",
                 "m": b.get("meta", "")} for b in lst]

    def o_uniques(lst):
        return [{"v": o["id"], "t": o["n"], "k": f"{o.get('base', '')} {o.get('code', '')} {o.get('set', '')}",
                 "m": " · ".join(x for x in [o.get("set", ""), o.get("base", ""), o.get("code", ""),
                                            f"req lvl {o['rl']}" if o.get("rl") else "",
                                            "" if o["ok"] else "unavailable: " + o["why"]] if x),
                 "dis": not o["ok"]} for o in lst]

    def o_runewords(lst):
        return [{"v": o["id"], "t": o["n"], "k": " ".join(o["rune_names"] + o["it"]),
                 "m": " · ".join(x for x in [" + ".join(o["rune_names"]), f"{len(o['runes'])} sockets",
                                            "in: " + ", ".join(o["it"]),
                                            "" if o["ok"] else "unavailable: " + o["why"]] if x),
                 "dis": not o["ok"]} for o in lst]

    CLASS_CODE_NAMES = {"ama": "Amazon", "sor": "Sorceress", "nec": "Necromancer", "pal": "Paladin",
                        "bar": "Barbarian", "dru": "Druid", "ass": "Assassin", "war": "Warlock"}

    def o_affixes(lst):
        out = []
        for a in lst:
            text = a.get("text") or a.get("desc", "")
            meta = " · ".join(x for x in [a.get("ranges") or a.get("desc", ""), f"alvl {a.get('lv', 0)}",
                                          f"req lvl {a['rl']}" if a.get("rl") else "",
                                          "" if a.get("legal", True) else "NOT drop-legal: " + a.get("why", "")] if x)
            out.append({"v": a["id"], "t": f"{a['n']} - {text}" if text else a["n"],
                        "k": f"{text} {a.get('desc', '')} {CLASS_CODE_NAMES.get(a.get('cls', ''), '')}",
                        "m": meta, "dis": False})
        return out

    def o_names(lst):
        return [{"v": n["id"], "t": n["n"], "k": "", "m": ""} for n in lst]

    ALIASES = {93: "ias increased attack speed", 99: "fhr faster hit recovery", 105: "fcr faster cast rate",
               96: "frw faster run walk", 102: "fbr faster block", 80: "mf magic find", 79: "gf gold find",
               60: "ll life leech steal", 62: "ml mana leech steal", 39: "res fire resist", 41: "res lightning resist",
               43: "res cold resist", 45: "res poison resist", 127: "all skills", 83: "class skills",
               188: "skill tab tree", 107: "single skill oskill", 97: "oskill non-class skill", 194: "sockets"}

    import re as _re

    def _clean_label(t: str) -> str:
        t = _re.sub(r"%[+]?d%%|%[+]?d", "#", t or "").replace("%%", "%").replace("%s", "…")
        return _re.sub(r"\s+", " ", t).strip()

    def o_stats(lst):
        return [{"v": s["id"], "t": _clean_label(s["label"]), "k": f"{s['s']} {s['id']} {ALIASES.get(s['id'], '')}",
                 "m": f"{s['s']} · {s['lo']}..{s['hi']}" + (f" · param 0..{s['pmax']}" if s["pmax"] else "")
                      + (f" · {s['n']} values" if s["n"] > 1 else "")} for s in lst]

    def o_misc(lst):
        return [{"v": r["code"], "t": r["name"], "k": f"{r['code']} {r['type']}", "m": r.get("meta", "")} for r in lst]

    def o_sock(lst):
        return [{"v": r["code"], "t": r["n"], "k": f"{r['code']} {r['type']}", "m": f"{r['type']} · {r['code']}"}
                for r in lst]

    _border = ORN.magic_border()
    app.jinja_env.globals.update(magic_border=lambda: _border)
    app.jinja_env.globals.update(o_bases=o_bases, o_uniques=o_uniques, o_runewords=o_runewords,
                                 o_affixes=o_affixes, o_names=o_names, o_stats=o_stats, o_misc=o_misc, o_sock=o_sock)

    PAGE_NAMES = {v: k for k, v in I.PAGE_KEYS.items()}

    def _items_ctx(c) -> dict:
        ctx = {"items_error": None, "blk": None, "T": None, "rev": _rev(c), "I": I, "IG": IG,
               "q": request.args.get("q", ""), "cat": request.args.get("cat", ""), "results": None}
        try:
            T, blk = _block(c)
        except I.ItemParseError as e:
            ctx["items_error"] = str(e)
            return ctx
        ctx.update(T=T, blk=blk)
        grids = {}
        for page, (label, w, h) in I.GRIDS.items():
            cells = []
            for it in blk.player:
                if it.mode == I.MODE_STORED and it.page == page:
                    cells.append(I.describe(T, it) | {"x": it.x, "y": it.y})
            occ = blk.occupancy(T, page)
            grids[page] = {"label": label, "w": w, "h": h, "cells": cells, "key": PAGE_NAMES.get(page, ""),
                           "free": [[occ[yy][xx] == 0 for xx in range(w)] for yy in range(h)],
                           "usable": page != I.PAGE_CUBE or blk.has_cube()}
        ctx["grids"] = grids
        ctx["equipped"] = [I.describe(T, it) for it in blk.player if it.mode == I.MODE_EQUIPPED]
        ctx["belt"] = [I.describe(T, it) for it in blk.player if it.mode == I.MODE_BELT]
        ctx["other"] = [I.describe(T, it) for it in blk.player
                        if it.mode not in (I.MODE_STORED, I.MODE_EQUIPPED, I.MODE_BELT)]
        ctx["corpse"] = [I.describe(T, it) for it in blk.corpse]
        ctx["merc"] = [I.describe(T, it) for it in blk.merc_items]
        ctx["golem"] = [I.describe(T, it) for it in blk.golem]
        ctx["slots"] = {s: _card(T, it) for s, it in E.equipped(blk, "player").items()}
        ctx["merc_slots"] = {s: _card(T, it) for s, it in E.equipped(blk, "merc").items()} if blk.merc is not None else None
        ctx["belt_cap"] = E.belt_capacity(T, blk)
        ctx["belt_slots"] = {x: _card(T, it) for x, it in E.belt_items(blk).items()}
        ctx["layout_problems"] = E.check_layout(T, blk, c.class_name, c.merc_type)
        ctx["merc_label"] = E.MERC_NAMES.get(E.merc_act(c.merc_type), f"type {c.merc_type}") if c.merc_id else None
        ctx["ext_ok"] = T.has("uniques") or T.has("prefix")
        ctx["ext_problems"] = T.ext_problems
        sel = request.args.get("sel", type=int)
        ctx["sel"] = None
        if sel:
            try:
                it = blk.by_uid(sel)
                ctx["sel"] = _card(T, it, full=True) | {"owner": blk.owner(sel)}
            except I.ItemEditError:
                pass
        for g in grids.values():
            g["cells"] = [cell | _card(T, blk.by_uid(cell["uid"])) for cell in g["cells"]]
        if ctx["q"] or ctx["cat"]:
            ctx["results"] = I.catalog(T, ctx["q"], ctx["cat"])
        ctx["mk"] = _maker_ctx(T, c, blk)
        ctx["socketables"] = [_card(T, it) for it in blk.player if it.mode == I.MODE_STORED and
                              (T.is_a(it.code, "gem") or T.is_a(it.code, "rune") or T.is_a(it.code, "jewl"))]
        ctx["socket_codes"] = _socket_codes(T)
        ctx["magic_bases"] = _magic_bases(T)
        ctx["stats_all"] = IG.editable_stats(T)
        ctx["dests"] = _dests(blk)
        return ctx

    def _dests(blk) -> list:
        out = [("inventory", "Inventory (first free spot)"), ("stash", "Personal stash (first free spot)")]
        if blk.has_cube():
            out.append(("cube", "Horadric Cube (first free spot)"))
        for s in range(1, 13):
            out.append((f"equip:{s}", f"Equip: {I.BODY_LOCS[s]}"))
        if blk.merc is not None:
            for s in E.MERC_SLOTS:
                out.append((f"merc:{s}", f"Mercenary: {I.BODY_LOCS[s]}"))
        return out

    def _cached(key, T, fn):
        hit = app.config.get(key)
        if hit is None or hit[0] != id(T):
            hit = (id(T), fn())
            app.config[key] = hit
        return hit[1]

    CLASS_BY_CODE = {v: k for k, v in E.CLASS_CODES.items()} if isinstance(E.CLASS_CODES, dict) else {}

    def _bo(T, code, ilvl=99) -> dict:
        bo = IG.base_options(T, code, ilvl)
        cls = CLASS_BY_CODE.get(bo["staff_class"])
        if cls:
            try:
                bo["tree_names"] = list(GD().skill_tree_names(cls))
            except Exception:  # names are cosmetic
                bo["tree_names"] = []
        return bo

    def _base_entry(T, code, it) -> dict:
        tname = T.types.get(it["t"], {}).get("n", it["t"])
        if T.is_a(code, "h2h"):
            tname += " (claw)"
        ap = it.get("ap") or 0
        sm = IG.staff_class(T, code)
        flags = []
        if ap and T.ext.get("automagic"):
            flags.append("AutoMagic bonuses")
        if sm:
            flags.append(f"+{sm} skills")
        return {"code": code, "n": it["n"], "type": tname, "tier": it.get("tier", ""), "rl": it.get("rl", 0),
                "max": T.max_sockets(code, 99), "flags": flags,
                "meta": " · ".join(x for x in [tname, it.get("tier", ""), f"req lvl {it.get('rl', 0)}" if it.get("rl") else "",
                                               f"max {T.max_sockets(code, 99)} sockets" if T.max_sockets(code, 99) else "",
                                               ", ".join(flags)] if x)}

    def _all_bases(T) -> list[dict]:
        def mk():
            out = [_base_entry(T, code, it) for code, it in T.items.items()
                   if it["c"] in ("armor", "weapon") and not T.quest_diff_bits(code) and it.get("sp")]
            out.sort(key=lambda d: d["n"].lower())
            return out
        return _cached("_bases", T, mk)

    def _misc_items(T) -> list[dict]:
        def mk():
            out = []
            for r in I.catalog(T, "", "", limit=100000):
                if r["ok"] and r["cat"] == "misc" or (r["ok"] and r["quest"]):
                    out.append(r | {"meta": " · ".join(x for x in [r["type"], f"stack {r['stack']}" if r["stack"] else "",
                                                                   "quest item" if r["quest"] else ""] if x)})
            return out
        return _cached("_misc", T, mk)

    def _socket_codes(T) -> list[dict]:
        def mk():
            out = [{"code": code, "n": it["n"], "type": T.types.get(it["t"], {}).get("n", it["t"])}
                   for code, it in T.items.items()
                   if (T.is_a(code, "gem") or T.is_a(code, "rune")) and it.get("sp") is not None]
            out.sort(key=lambda d: (d["type"], d["n"]))
            return out
        return _cached("_sockcodes", T, mk)

    def _magic_bases(T) -> list[dict]:
        def mk():
            out = []
            for code, it in T.items.items():
                if T.quest_diff_bits(code) or not it.get("sp"):
                    continue
                if it["c"] in ("armor", "weapon") or any(T.is_a(code, x) for x in ("ring", "amul", "jewl", "char")):
                    out.append(_base_entry(T, code, it))
            out.sort(key=lambda d: d["n"].lower())
            return out
        return _cached("_mb", T, mk)

    def _card(T, it, full=False) -> dict:
        title, sub = X.item_name(T, it)
        d = I.describe(T, it) | {"title": title, "sub": sub, "qcls": X.quality_class(it), "qname": X.quality_name(it),
                                 "quality": it.quality}
        # game-style hover tooltip
        tb = []
        if it.defense is not None:
            tb.append(f"Defense: {it.defense}")
        if it.max_dur:
            tb.append(f"Durability: {it.dur} of {it.max_dur}")
        if it.quantity is not None:
            tb.append(f"Quantity: {it.quantity}")
        d["tipbase"] = tb
        try:
            d["tip"] = X.prop_lines(T, (it.props or []) + (it.rw_props or []), GD().t.get("skill_tabs"))
        except Exception:  # noqa: BLE001 - display only
            d["tip"] = []
        d["tipflags"] = [x for x in ("Ethereal (Cannot be Repaired)" if it.ethereal else "",
                                     f"Socketed ({it.sockets})" if it.flags & I.F_SOCKETED and it.sockets else "") if x]
        d["tipkids"] = [(T.get(ch.code) or {}).get("n", ch.code) for ch in it.children]
        d["img"] = ART()["items"].get(it.code)
        if full:
            tabs = GD().t.get("skill_tabs")
            d["lines"] = X.prop_lines(T, (it.props or []) + (it.rw_props or []), tabs)
            d["base_lines"] = X.prop_lines(T, it.props or [], tabs)
            d["rw_lines"] = X.prop_lines(T, it.rw_props or [], tabs) if it.runeword else []
            d["props"] = [{"i": i, "sid": sid, "param": p, "vals": v, "s": (T.stat(sid) or {}).get("s"),
                           "line": X.prop_line(T, sid, p, v, tabs)}
                          for i, (sid, p, v) in enumerate(it.props or [])]
            d["exact"] = it.exact
            d["compact"] = it.compact
            d["standard_props"] = it.quality in IG.EDITABLE_QUALITIES
            d["editable"] = it.exact and not it.compact and it.quality in (2, 3, 4, 5, 6, 7, 8)
            d["children_cards"] = [_card(T, ch) | {"lines": X.prop_lines(T, ch.props or [])} for ch in it.children]
            d["socketable"] = bool(it.flags & I.F_SOCKETED and it.sockets and not it.runeword
                                   and len(it.children) < it.sockets)
            d["can_unsocket"] = bool(it.children and not it.runeword)
            d["sockets_n"] = it.sockets if it.flags & I.F_SOCKETED else 0
            d["empty_sockets"] = max(0, d["sockets_n"] - len(it.children)) if not it.runeword else 0
            info = T.get(it.code) or {}
            d["armor_weapon"] = info.get("c") in ("armor", "weapon")
            d["max_sockets_now"] = T.max_sockets(it.code, it.ilvl or 1) if d["armor_weapon"] else 0
            d["can_set_sockets"] = (it.exact and d["armor_weapon"] and not it.runeword and not it.compact
                                    and not T.quest_diff_bits(it.code) and d["max_sockets_now"] > 0)
            d["locs"] = sorted(E.body_locs(T, it.code))
            d["equip_slots"] = [s for s, loc in E.SLOT_LOC.items() if loc in d["locs"]]
            d["beltable"] = E.beltable(T, it.code)
            d["mode"] = it.mode
            d["ilvl"] = it.ilvl
            d["ethereal"] = it.ethereal
            d["runeword"] = it.runeword
            d["guid"] = f"{it.guid:08X}" if it.guid is not None else None
            d["class_affix"] = it.class_affix
            d["bo"] = d["cur"] = None
            if it.quality in (2, 3) and d["armor_weapon"] and it.exact and not T.quest_diff_bits(it.code):
                d["bo"] = _bo(T, it.code, it.ilvl or 99)
                d["cur"] = IG.current_bonuses(T, it)
            d["rw_fit"] = IG.runewords_for(T, it) if it.exact and T.has("runewords") else []
            d["affixes"] = d["names"] = None
            d["qd"] = dict(it.qdata or {}) if isinstance(it.qdata, dict) else {}
            if it.quality in (4, 6, 8) and it.exact and T.has("prefix"):
                rare = it.quality != 4
                d["affixes"] = {k: IG.legal_affix_options(T, it.code, k, rare=rare, ilvl=it.ilvl or 99,
                                                          skill_tabs=GD().t.get("skill_tabs"))
                                for k in ("prefix", "suffix")}
                if rare:
                    d["names"] = IG.rare_name_options(T, it.code)
            d["rows"] = []
            if it.quality == 7 and T.unique((it.qdata or {}).get("id", -1)):
                d["rows"] = _rows_ui(T, T.unique(it.qdata["id"])["props"])
            elif it.quality == 5 and T.setitem((it.qdata or {}).get("id", -1)):
                d["rows"] = _rows_ui(T, T.setitem(it.qdata["id"])["props"])
        return d

    def _maker_ctx(T, c, blk=None) -> dict:
        a = request.args
        mk = a.get("mk", "")
        if mk in ("rare", "crafted"):          # v0.3.0 links
            mk, mq_default = "magic", mk
        else:
            mq_default = "magic"
        out = {"mk": mk, "base": a.get("base", "").strip(), "pick": a.get("pick", type=int),
               "mq": a.get("mq", ""), "mkq": a.get("mkq", mq_default) if a.get("mkq") in ("magic", "rare", "crafted") else mq_default,
               "dest": a.get("dest", ""), "x": a.get("x", type=int), "y": a.get("y", type=int),
               "options": [], "rows": [], "affixes": {}, "names": {}, "bases": [], "err": None, "bo": None, "rw": None,
               "size": a.get("size", "").strip(), "cls": a.get("cls", "").strip(), "cm": a.get("cm", "magic"),
               "prefix": a.get("prefix", type=int), "suffix": a.get("suffix", type=int),
               "ilvl": max(1, min(99, a.get("ilvl", 99, type=int) or 99)), "unr": a.get("unr", "") == "1",
               "chosen": [], "charm_bases": [], "uniques": [], "skilltabs": [], "presets": [], "unique_presets": []}
        try:
            if mk == "unique":
                out["options"] = IG.unique_options(T, "")
                if out["pick"] is not None and T.unique(out["pick"]):
                    out["rows"] = _rows_ui(T, T.unique(out["pick"])["props"])
            elif mk == "set":
                out["options"] = IG.set_options(T, "")
                if out["pick"] is not None and T.setitem(out["pick"]):
                    out["rows"] = _rows_ui(T, T.setitem(out["pick"])["props"])
            elif mk == "runeword":
                out["options"] = IG.runeword_options(T, "")
                if out["pick"] is not None:
                    out["rw"] = next((o for o in out["options"] if o["id"] == out["pick"]), None)
                    out["bases"] = [_base_entry(T, b["code"], T.get(b["code"])) for b in IG.runeword_bases(T, out["pick"])]
                    if out["base"] and out["base"] not in {b["code"] for b in out["bases"]}:
                        raise I.ItemEditError(f"{T.name(out['base'])} is not a valid base for this runeword")
                    if out["base"]:
                        out["bo"] = _bo(T, out["base"])
            elif mk == "base":
                out["bases"] = _all_bases(T)
                if out["base"]:
                    if not T.get(out["base"]):
                        raise I.ItemEditError(f"unknown base item code '{out['base']}'")
                    out["bo"] = _bo(T, out["base"])
            elif mk == "magic":
                out["bases"] = _magic_bases(T)
                if out["base"]:
                    if not T.get(out["base"]):
                        raise I.ItemEditError(f"unknown base item code '{out['base']}'")
                    rare = out["mkq"] != "magic"
                    if rare and T.is_a(out["base"], "char") and not out["unr"]:
                        raise I.ItemEditError("charms are magic only - rare charms do not exist (use Magic or the Charm mode)")
                    _affix_ctx(T, out, out["base"], rare)
                    if rare:
                        out["names"] = IG.rare_name_options(T, out["base"])
            elif mk == "charm":
                out["charm_bases"] = IG.charm_bases(T)
                out["presets"] = [p[0] for p in IG.CHARM_PRESETS]
                out["uniques"] = IG.unique_charms(T)
                out["unique_presets"] = IG.unique_charm_presets(out["uniques"])
                if out["cm"] == "unique":
                    if out["pick"] is not None and T.unique(out["pick"]):
                        out["rows"] = _rows_ui(T, T.unique(out["pick"])["props"])
                else:
                    if a.get("preset"):
                        pr = IG.charm_preset(T, a["preset"], tab_id=a.get("tab", type=int), ilvl=out["ilvl"])
                        out["size"], out["prefix"], out["suffix"] = pr["base"], pr["prefix"] or None, pr["suffix"] or None
                    sizes = {b["code"] for b in out["charm_bases"]}
                    if not out["size"] or out["size"] not in sizes:
                        out["size"] = next((b["code"] for b in out["charm_bases"] if b["type"] == "lcha"),
                                           next(iter(sizes), ""))
                    if out["size"]:
                        out["base"] = out["size"]
                        _affix_ctx(T, out, out["size"], False)
                        if T.is_a(out["size"], "lcha"):
                            out["skilltabs"] = IG.skilltab_affixes(T, out["size"], ilvl=out["ilvl"],
                                                                   skill_tabs=GD().t.get("skill_tabs"))
                    cur = next((o for o in out["skilltabs"] if o["id"] == out["prefix"]), None)
                    cur = cur or next((o for o in out["skilltabs"] if not out["cls"] or o["cls"] == out["cls"]), None)
                    out["skiller_tab"] = cur["tab_id"] if cur else 0
            elif mk == "misc":
                out["bases"] = _misc_items(T)
        except (I.ItemEditError, KeyError, ValueError) as e:
            out["err"] = str(e)
        out["stats"] = IG.editable_stats(T)
        return out

    def _affix_ctx(T, out, code, rare):
        """Drop-legal prefix / suffix lists (or every row with 'unrestricted'), and the chosen
        affixes with their value rows (v_<row>: prefix mods first, then suffix mods)."""
        tabs = GD().t.get("skill_tabs")
        out["affixes"] = {k: IG.legal_affix_options(T, code, k, rare=rare, ilvl=out["ilvl"], unrestricted=out["unr"],
                                                    cls=out["cls"] if k == "prefix" else "", skill_tabs=tabs)
                          for k in ("prefix", "suffix")}
        off = 0
        for k in ("prefix", "suffix"):
            pid = out.get(k)
            if not pid:
                continue
            o = next((x for x in out["affixes"][k] if x["id"] == pid), None)
            if o is None:
                o = next((x for x in IG.legal_affix_options(T, code, k, rare=rare, ilvl=out["ilvl"], unrestricted=True,
                                                            skill_tabs=tabs) if x["id"] == pid), None)
                if o is None:
                    raise I.ItemEditError(f"{k} #{pid} does not fit {T.name(code)}")
            out["chosen"].append({"kind": k, "o": o, "off": off})
            off += len((T.affix(k, pid) or {}).get("mods") or [])

    def _rows_ui(T, rows) -> list[dict]:
        out = []
        for i, (code, par, mn, mx) in enumerate(rows):
            if not code or code.startswith("*"):
                continue
            lo, hi = sorted((_safe_int(mn), _safe_int(mx)))
            d = {"row": i, "code": code, "par": par, "lo": lo, "hi": hi, "var": lo != hi and IG.row_rolls(T, code),
                 "cls": None}
            lv = IG.class_choice(T, code)
            if lv is not None:          # random class skills (Hellfire Torch): pick the class
                d["lv"] = lv
                d["cls"] = [(k, X.CLASS_NAMES[k] if 0 <= k < len(X.CLASS_NAMES) else f"class {k}")
                            for k in range(max(lo, 0), hi + 1)]
                d["var"] = True
            out.append(d)
        return out

    def _item_edit(token, fn):
        """Run fn(T, blk) -> (message, deleted_uids, touched_uids[, edited_uids[, focus]]) on the staged copy."""
        st, c = _staged(token)
        new_sel = None
        try:
            if request.form.get("rev") != _rev(c):
                raise I.ItemEditError("the item list changed since this page was loaded - reload and try again")
            T, blk = _block(c)
            old_tail = bytes(c.tail)
            res = fn(T, blk)
            msg, deleted, touched = res[:3]
            edited = res[3] if len(res) > 3 else ()
            new_tail = I.checked_tail(T, old_tail, blk, expansion=c.mode >= D.MODE_LOD,
                                      has_merc=bool(c.merc_id), deleted_uids=deleted, touched_uids=touched,
                                      edited_uids=edited)
            c.tail = bytearray(new_tail)
            st.store(c)
            flash(msg + " (staging copy - press Save to write it)", "ok")
            focus = res[4] if len(res) > 4 else None
            if focus is not None:      # follow the item to its uid in the re-read list
                _T, again = _block(c)
                raw = focus.serialize()
                hit = next((x for x in again.player + again.merc_items if x.serialize() == raw), None)
                if hit is not None:
                    new_sel = hit.uid
        except (I.ItemEditError, I.ItemParseError, D2SError, ValueError, KeyError) as e:
            flash(f"Item edit refused: {e}", "error")
        q = {k: request.form[k] for k in ("q", "cat", "sel", "mk", "base", "pick", "mq", "mkq", "size", "cls", "cm",
                                          "prefix", "suffix", "ilvl", "unr") if request.form.get(k)}
        if new_sel is not None:
            q["sel"] = new_sel
        return redirect(url_for("edit", token=token, **q) + "#items")

    def _page(name: str) -> int:
        if name not in I.PAGE_KEYS:
            raise I.ItemEditError("choose inventory, stash or cube")
        return I.PAGE_KEYS[name]

    def _place(T, blk, it, token):
        """Put a new item at the chosen destination: a grid page (first free spot, or the
        clicked cell x/y when it fits), an equipment slot or a mercenary slot."""
        f = request.form
        dest = (f.get("dest") or f.get("page") or "inventory").strip()
        if dest.startswith(("equip:", "merc:")):
            who, slot = dest.split(":", 1)
            try:
                placed = blk.add(T, it, I.PAGE_INVENTORY)
            except I.ItemEditError:
                placed = blk.add(T, it, I.PAGE_STASH)
            _st, c = _staged(token)
            eq, warns = E.equip(T, blk, placed.uid, int(slot), who="merc" if who == "merc" else "player",
                                char_class=c.class_name, merc_type=c.merc_type)
            w = (" Note: " + "; ".join(warns)) if warns else ""
            return eq, ("the mercenary's " if who == "merc" else "") + I.BODY_LOCS[eq.body] + w
        page = _page(dest)
        placed = blk.add(T, it, page)
        x, y = _int("x"), _int("y")
        if x is not None and y is not None and (placed.x, placed.y) != (x, y):
            info = T.get(it.code)
            if blk.fits(T, page, x, y, info["w"], info["h"], ignore_uid=placed.uid):
                placed = blk.move(T, placed.uid, page, x, y)
        return placed, f"{I.GRIDS[page][0]} at ({placed.x},{placed.y})"

    @app.post("/edit/<token>/items/add")
    def items_add(token):
        f = request.form

        def fn(T, blk):
            code = f["code"].strip()
            count = max(1, min(40, int(f.get("count") or 1)))
            added, where = [], []
            for _ in range(count):
                it = I.build_item(T, code, quantity=_int("quantity"), sockets=_int("sockets") or 0,
                                  ilvl=_int("ilvl") or 1, quest_difficulty=_int("qdiff") or 0,
                                  ethereal=f.get("ethereal") == "1")
                placed, w = _place(T, blk, it, token)
                added.append(placed)
                where.append(w)
            return f"Added {count} x {T.name(code)}: {'; '.join(where)}.", (), ()
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/delete")
    def items_delete(token, uid):
        def fn(T, blk):
            it = blk.delete(uid)
            return f"Deleted {T.name(it.code)}.", {uid}, ()
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/move")
    def items_move(token, uid):
        def fn(T, blk):
            page = _page(request.form.get("page", "inventory"))
            x, y = _int("x"), _int("y")
            it = blk.move(T, uid, page, x, y)
            return f"Moved {T.name(it.code)} to {I.GRIDS[page][0]} ({it.x},{it.y}).", (), {uid}, (), it
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/quantity")
    def items_quantity(token, uid):
        def fn(T, blk):
            it = blk.by_uid(uid)
            new = I.set_quantity(T, it, _int("quantity") or 0)
            blk.replace(uid, new)
            return f"{T.name(it.code)} quantity set to {new.quantity}.", (), {uid}
        return _item_edit(token, fn)

    def _int(name):
        v = request.form.get(name, "").strip()
        return int(v) if v != "" else None

    def _safe_int(v) -> int:
        try:
            return int(v)
        except (TypeError, ValueError):
            return 0

    # ------------------------------------------------------------ Milestone 3 / v0.3.1 items
    def _roll():
        mode = request.form.get("roll", "max")
        if mode not in ("max", "min", "random"):
            raise I.ItemEditError("roll must be max, min or random")
        fixed = {}
        f = request.form
        for k, v in f.items():
            if k.startswith("v_") and v.strip() != "":
                fixed[int(k[2:])] = int(v)
        # base bonus values: sv_<superior row>_<j> / av_<automagic id>_<j> of the chosen option only
        for prefix, field, off in (("sv", "sup_row", IG.SUP_OFFSET), ("av", "auto_id", IG.AUTO_OFFSET)):
            chosen = f.get(field, "").strip()
            if field == "sup_row" and f.get("quality") != "superior":
                continue
            if chosen:
                for j in range(3):
                    v = f.get(f"{prefix}_{chosen}_{j}", "").strip()
                    if v:
                        fixed[off + j] = int(v)
        return IG.Roll(mode, fixed)

    def _adv_rows() -> list:
        """'Advanced: add any property' rows adv_stat_k / adv_param_k / adv_v{0,1,2}_k."""
        f = request.form
        out = []
        for k in range(6):
            sid = f.get(f"adv_stat_{k}", "").strip()
            if not sid:
                continue
            sid = int(sid)
            n = len(I.STAT_GROUPS.get(sid, ())) + 1
            vals = [_int(f"adv_v{j}_{k}") or 0 for j in range(n)]
            out.append((sid, _int(f"adv_param_{k}") or 0, vals))
        return out

    def _staff_choice() -> list:
        f = request.form
        return [(int(sid), int(f.get(f"skl_{sid}") or 1)) for sid in f.getlist("sk") if sid.strip()]

    def _bonus_choice() -> dict:
        f = request.form
        return {"superior": f.get("quality") == "superior",
                "sup_row": _int("sup_row") if f.get("quality") == "superior" else None,
                "auto_id": _int("auto_id"), "staff": _staff_choice(), "extra": _adv_rows()}

    def _build_from_form(T):
        """The item described by a create form, not yet placed (shared by Create and Preview)."""
        f = request.form
        kind = f.get("kind", "")
        roll = _roll()
        ilvl = _int("ilvl")
        if kind == "unique":
            return IG.build_unique(T, int(f["pick"]), roll=roll, ilvl=ilvl)
        if kind == "set":
            return IG.build_set(T, int(f["pick"]), roll=roll, ilvl=ilvl)
        if kind == "runeword":
            if not f.get("base", "").strip():
                raise I.ItemEditError("choose a base item for the runeword")
            b = _bonus_choice()
            sup = b.pop("superior") or f.get("superior") == "1"
            return IG.build_runeword(T, int(f["pick"]), f["base"].strip(), roll=roll, ilvl=ilvl or 85,
                                     ethereal=f.get("ethereal") == "1", superior=sup, bonuses=b)
        if kind == "base":
            if not f.get("base", "").strip():
                raise I.ItemEditError("choose a base item")
            b = _bonus_choice()
            return IG.build_base(T, f["base"].strip(), ilvl=ilvl or 85, ethereal=f.get("ethereal") == "1",
                                 sockets=_int("sockets") or 0, roll=roll, **b)
        legal = f.get("unrestricted") != "1"
        if kind == "magic":
            it = IG.build_magic(T, f["base"].strip(), _int("prefix") or 0, _int("suffix") or 0, roll=roll,
                                ilvl=ilvl or 99, legal=legal)
            adv = _adv_rows()
            return IG.set_props(T, it, IG.merge_props(T, it.props, adv)) if adv else it
        if kind in ("rare", "crafted"):
            aff = [_int(f"a{i}") or 0 for i in range(6)]
            extra = _adv_rows()
            if kind == "crafted" and f.get("x_stat"):
                extra.append((int(f["x_stat"]), _int("x_param") or 0, [_int("x_v0") or 0]))
            return IG.build_rare(T, f["base"].strip(), _int("name1") or 0, _int("name2") or 0, aff, roll=roll,
                                 crafted=kind == "crafted", extra_props=extra, ilvl=ilvl or 99, legal=legal)
        if kind == "misc":
            return I.build_item(T, f["code"].strip(), quantity=_int("quantity"), ilvl=ilvl or 1,
                                quest_difficulty=_int("qdiff") or 0)
        raise I.ItemEditError("choose what to create")

    @app.post("/edit/<token>/items/create")
    def items_create(token):
        f = request.form

        def fn(T, blk):
            count = max(1, min(40, int(f.get("count") or 1))) if f.get("kind") == "misc" else 1
            msgs = []
            last = None
            for _ in range(count):
                it = _build_from_form(T)
                placed, where = _place(T, blk, it, token)
                last = placed
                msgs.append(where)
            title, _sub = X.item_name(T, last)
            n = f"{count} x " if count > 1 else ""
            return f"Created {n}{title} ({X.quality_name(last)}): {'; '.join(msgs)}.", (), (), (), last
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/preview")
    def items_preview(token):
        """Live preview of a create form: builds the item exactly like Create, without placing it."""
        st, c = _staged(token)
        try:
            T, _blk = _block(c)
            it = _build_from_form(T)
            title, sub = X.item_name(T, it)
            tabs = GD().t.get("skill_tabs")
            d = I.describe(T, it)
            return {"ok": True, "title": title, "sub": sub, "qname": X.quality_name(it), "qcls": X.quality_class(it),
                    "extra": d["extra"], "size": f"{d['w']}x{d['h']}",
                    "lines": X.prop_lines(T, (it.props or []) + (it.rw_props or []), tabs),
                    "children": [T.name(ch.code) for ch in it.children]}
        except (I.ItemEditError, I.ItemParseError, ValueError, KeyError, TypeError) as e:
            return {"ok": False, "error": str(e)}

    @app.post("/edit/<token>/items/<int:uid>/props")
    def items_props(token, uid):
        f = request.form

        def fn(T, blk):
            it = blk.by_uid(uid)
            props = [list(p) for p in (it.props or [])]
            action = f.get("action", "")
            if action == "remove":
                i = int(f["index"])
                if not 0 <= i < len(props):
                    raise I.ItemEditError("no such property")
                del props[i]
            elif action == "set":
                i = int(f["index"])
                if not 0 <= i < len(props):
                    raise I.ItemEditError("no such property")
                n = len(props[i][2])
                props[i][2] = [int(f.get(f"v{k}", props[i][2][k])) for k in range(n)]
            elif action == "add":
                sid = int(f["stat"])
                n = len(I.STAT_GROUPS.get(sid, ())) + 1
                vals = [_int(f"v{k}") or 0 for k in range(n)]
                if any(p[0] == sid and p[1] == (_int("param") or 0) for p in props):
                    raise I.ItemEditError("the item already has that property - edit it instead")
                props.append([sid, _int("param") or 0, vals])
            else:
                raise I.ItemEditError("unknown property action")
            new = IG.set_props(T, it, [tuple(p) for p in props], allow_any=True)
            blk.replace(uid, new)
            note = "" if it.quality in IG.EDITABLE_QUALITIES else " (non-standard property list - may not survive in game)"
            return f"Properties of {X.item_name(T, new)[0]} updated{note}.", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/base")
    def items_base(token, uid):
        def fn(T, blk):
            it = blk.by_uid(uid)
            b = _bonus_choice()
            b.pop("extra")
            new = IG.apply_bonuses(T, it, ethereal=request.form.get("ethereal") == "1", roll=_roll(), **b)
            blk.replace(uid, new)
            return f"Quality / base bonuses of {X.item_name(T, new)[0]} updated.", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/ethereal")
    def items_ethereal(token, uid):
        def fn(T, blk):
            new = IG.set_ethereal(T, blk.by_uid(uid), request.form.get("ethereal") == "1")
            blk.replace(uid, new)
            return f"{X.item_name(T, new)[0]}: ethereal {'on' if new.ethereal else 'off'}.", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/sockets")
    def items_sockets(token, uid):
        def fn(T, blk):
            new = IG.set_sockets(T, blk.by_uid(uid), _int("sockets") or 0)
            blk.replace(uid, new)
            return f"{X.item_name(T, new)[0]} now has {new.sockets or 0} socket(s).", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/runeword")
    def items_runeword(token, uid):
        def fn(T, blk):
            new = IG.make_runeword(T, blk.by_uid(uid), int(request.form["rw"]), roll=_roll())
            blk.replace(uid, new)
            return f"Made {X.item_name(T, new)[0]} ({len(new.children)} sockets, runes inserted).", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/affixes")
    def items_affixes(token, uid):
        def fn(T, blk):
            it = blk.by_uid(uid)
            new = IG.reaffix(T, it, prefix=_int("prefix") or 0, suffix=_int("suffix") or 0,
                             name1=_int("name1") or 0, name2=_int("name2") or 0,
                             affixes=[_int(f"a{i}") or 0 for i in range(6)], roll=_roll(),
                             legal=request.form.get("unrestricted") != "1")
            blk.replace(uid, new)
            return f"Affixes changed: {X.item_name(T, new)[0]}.", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/reroll")
    def items_reroll(token, uid):
        def fn(T, blk):
            new = IG.reroll_fixed(T, blk.by_uid(uid), _roll())
            blk.replace(uid, new)
            return f"Rolls of {X.item_name(T, new)[0]} updated.", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/duplicate")
    def items_duplicate(token, uid):
        def fn(T, blk):
            it = blk.by_uid(uid)
            page = it.page if it.mode == I.MODE_STORED and it.page in I.GRIDS else I.PAGE_INVENTORY
            copy = IG.duplicate(T, it)
            try:
                placed = blk.add(T, copy, page)
            except I.ItemEditError:
                placed = blk.add(T, copy, I.PAGE_STASH if page != I.PAGE_STASH else I.PAGE_INVENTORY)
            return (f"Duplicated {X.item_name(T, placed)[0]} to {I.GRIDS[placed.page][0]} ({placed.x},{placed.y}).",
                    (), (), (), placed)
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/socket")
    def items_socket(token, uid):
        f = request.form

        def fn(T, blk):
            parent = blk.by_uid(uid)
            deleted = set()
            if f.get("child"):
                cid = int(f["child"])
                child = blk.by_uid(cid)
                if blk.owner(cid) != "player" or child.mode != I.MODE_STORED:
                    raise I.ItemEditError("pick a gem, rune or jewel from the inventory, stash or cube")
                deleted.add(cid)
            else:
                if not f.get("code", "").strip():
                    raise I.ItemEditError("choose a gem, rune or jewel")
                child = I.build_item(T, f["code"].strip())
            new = IG.socket_into(T, parent, child)
            if deleted:
                blk.delete(cid)
            blk.replace(uid, new)
            return f"Socketed {T.name(child.code)} into {X.item_name(T, new)[0]}.", deleted, (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/unsocket")
    def items_unsocket(token, uid):
        def fn(T, blk):
            idx = _int("index")
            if idx is None:
                parent, child = IG.unsocket_last(T, blk.by_uid(uid))
            else:
                parent, child = IG.unsocket_at(T, blk.by_uid(uid), idx)
            blk.replace(uid, parent)
            placed = blk.add(T, child, _page(request.form.get("page", "inventory")))
            return f"Removed {T.name(placed.code)} from the socket ({placed.x},{placed.y}).", (), (), {uid}
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/equip")
    def items_equip(token, uid):
        def fn(T, blk):
            st, c = _staged(token)
            who = request.form.get("who", "player")
            it, warns = E.equip(T, blk, uid, int(request.form["slot"]), who=who, char_class=c.class_name,
                                merc_type=c.merc_type)
            who_s = "mercenary" if who == "merc" else "character"
            w = (" Note: " + "; ".join(warns)) if warns else ""
            return f"Equipped {T.name(it.code)} on the {who_s}: {I.BODY_LOCS[it.body]}.{w}", (), {uid}, (), it
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/unequip")
    def items_unequip(token, uid):
        def fn(T, blk):
            it = E.unequip(T, blk, uid, _page(request.form.get("page", "inventory")))
            return f"Moved {T.name(it.code)} to {I.GRIDS[it.page][0]} ({it.x},{it.y}).", (), {uid}, (), it
        return _item_edit(token, fn)

    @app.post("/edit/<token>/items/<int:uid>/belt")
    def items_belt(token, uid):
        def fn(T, blk):
            slot = _int("slot")
            it = E.put_in_belt(T, blk, uid, None if slot is None else slot - 1)
            return f"Put {T.name(it.code)} into belt slot {it.x + 1}.", (), {uid}
        return _item_edit(token, fn)

    # ------------------------------------------------------------ Milestone 3 character
    @app.post("/edit/<token>/skills")
    def edit_skills(token):
        st, c = _staged(token)
        f = request.form
        try:
            if f.get("action") == "set_all":
                n = int(f.get("all_value") or 0)
                levels = [n] * D.SKILLS_LEN
            else:
                levels = [int(f.get(f"s_{i}", c.skills[i]) or 0) for i in range(D.SKILLS_LEN)]
            notes = R.set_skills(c, GD(), levels, auto_points=f.get("auto_points") == "1")
            st.store(c)
            flash("Skills updated (staging). " + " ".join(notes), "ok")
        except (D2SError, ValueError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + "#skills")

    @app.post("/edit/<token>/reset")
    def edit_reset(token):
        st, c = _staged(token)
        what = request.form.get("what", "")
        try:
            if what not in ("stats", "skills", "all"):
                raise D2SError("reset what? (stats, skills or all)")
            notes = []
            if what in ("stats", "all"):
                notes += R.reset_stats(c, GD())
            if what in ("skills", "all"):
                notes += R.reset_skills(c, GD())
            st.store(c)
            flash("Reset (staging, like Akara's respec - no token needed): " + "; ".join(notes) + ".", "ok")
        except (D2SError, ValueError, KeyError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + ("#skills" if what == "skills" else "#stats"))

    @app.post("/edit/<token>/rename")
    def edit_rename(token):
        st, c = _staged(token)
        new = request.form.get("name", "").strip()
        try:
            stems = [ch["stem"] for ch in list_characters(S().save_dir)]
            errs = R.rename_check(new, stems, st.meta.get("orig_name") or c.name)
            if errs:
                raise D2SError("; ".join(errs))
            old = c.name
            c.name = new
            st.store(c)
            msg = f"Renamed {old} -> {new} (staging)."
            if st.meta.get("source"):
                msg += (" Save writes a NEW file " + new + ".d2s; the original " + st.meta["source"] +
                        " is left untouched (delete it yourself after checking the new one in game).")
            flash(msg, "ok")
        except (D2SError, ValueError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + "#stats")

    @app.post("/edit/<token>/reload")
    def reload(token):
        st, _c = _staged(token)
        src = st.meta.get("source")
        if not src:
            flash("A new character has no file to reload from - use Close to discard it.", "error")
            return redirect(url_for("edit", token=token))
        WS().discard(token)
        try:
            st2 = WS().stage_existing(src)
        except (D2SError, SaveRefused, OSError) as e:
            flash(str(e), "error")
            return redirect(url_for("index"))
        flash(f"Reloaded {src} from disk; unsaved staging edits were dropped.", "ok")
        return redirect(url_for("edit", token=st2.token))

    @app.post("/edit/<token>/sheet")
    def edit_sheet(token):
        st, c = _staged(token)
        try:
            notes = R.apply_edits(
                c, GD(), level=_int("level"), strength=_int("strength"), dexterity=_int("dexterity"),
                vitality=_int("vitality"), energy=_int("energy"), stat_points=_int("stat_points"),
                skill_points=_int("skill_points"), gold=_int("gold"), stashed_gold=_int("stashed_gold"),
                auto_points=request.form.get("auto_points") == "1")
            st.store(c)
            flash("Character sheet updated (staging). " + " ".join(notes), "ok")
        except (D2SError, ValueError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + "#stats")

    @app.post("/edit/<token>/quests")
    def edit_quests(token):
        st, c = _staged(token)
        f = request.form
        try:
            every = f["diff"] == "all"
            diffs = range(3) if every else [int(f["diff"])]
            if f.get("action") == "up_to_act":
                R.complete_up_to_act(c, diffs[0], int(f["act"]))
            else:
                for diff in diffs:
                    pre = f"q_{diff}_" if every else "q_"
                    R.apply_quest_set(c, diff, {(s.act, s.slot) for s in R.QUEST_SLOTS
                                                if f.get(f"{pre}{s.act}_{s.slot}") == "1"})
            notes = R.sync_progression(c)
            if f.get("auto_points") == "1":
                notes += R.recalc_points(c, GD())
            st.store(c)
            label = "all difficulties" if every else D.DIFFICULTIES[diffs[0]]
            flash(f"Quests ({label}) updated. " + "; ".join(notes), "ok")
        except (D2SError, ValueError, KeyError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + "#quests")

    @app.post("/edit/<token>/waypoints")
    def edit_waypoints(token):
        st, c = _staged(token)
        f = request.form
        try:
            if f["diff"] == "all":
                for diff in range(3):
                    for i in range(R.WP_TOTAL):
                        R.set_waypoint(c, diff, i, f.get(f"wp_{diff}_{i}") == "1")
                st.store(c)
                flash("Waypoints (all difficulties) updated.", "ok")
                return redirect(url_for("edit", token=token) + "#waypoints")
            diff = int(f["diff"])
            action = f.get("action", "custom")
            if action == "all":
                R.set_waypoints_all(c, diff, True)
            elif action == "none":
                R.set_waypoints_all(c, diff, False)
            elif action.startswith("act"):
                R.set_waypoints_act(c, diff, int(action[3:]), True)
            else:
                for i in range(R.WP_TOTAL):
                    R.set_waypoint(c, diff, i, f.get(f"wp_{i}") == "1")
            st.store(c)
            flash(f"Waypoints ({D.DIFFICULTIES[diff]}) updated.", "ok")
        except (D2SError, ValueError, KeyError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + "#waypoints")

    @app.post("/edit/<token>/difficulty")
    def edit_difficulty(token):
        st, c = _staged(token)
        try:
            diff, act = int(request.form["diff"]), int(request.form["act"])
            if diff > R.unlocked_difficulties(c):
                raise D2SError(f"{D.DIFFICULTIES[diff]} is not unlocked - complete the previous difficulty's quests first")
            reachable = min(R.acts_completed(c, diff), 4)
            if act > reachable:
                raise D2SError(f"Act {act + 1} is not reachable in {D.DIFFICULTIES[diff]} with the current quests")
            c.set_last_difficulty(diff, act)
            st.store(c)
            flash(f"Starting point set to {D.DIFFICULTIES[diff]} Act {act + 1}.", "ok")
        except (D2SError, ValueError, KeyError) as e:
            flash(str(e), "error")
        return redirect(url_for("edit", token=token) + "#stats")

    @app.post("/edit/<token>/save")
    def save(token):
        try:
            r = WS().commit(token, runner=app.config["TASKLIST_RUNNER"], item_tables=GD().item_tables)
            ren = f" Renamed from {r['renamed_from']} (original file left untouched)." if r.get("renamed_from") else ""
            flash(f"Saved {r['target']} ({r['size']} bytes, checksum {r['checksum']}; {r['items']}). "
                  f"Backup: {r['backup']}.{ren}", "ok")
        except (GameRunningError, SaveRefused, D2SError, OSError) as e:
            flash(f"Save refused: {e}", "error")
        return redirect(url_for("edit", token=token))

    @app.post("/edit/<token>/discard")
    def discard(token):
        WS().discard(token)
        flash("Staging copy discarded.", "ok")
        return redirect(url_for("index"))

    if app.config["SETTINGS"].configured and app.config.get("AUTO_ART", True):
        try:
            _start_art()
        except Exception:  # noqa: BLE001 - optional
            pass
    return app
