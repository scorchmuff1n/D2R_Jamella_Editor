"""Item tables used by the item editor, derived from the game's own excel files.

Source of truth is the user's D2R install (armor.txt, weapons.txt, misc.txt,
itemtypes.txt, itemstatcost.txt + item name strings), read read-only through
gamedata.extract() and cached as JSON. No Blizzard data ships with the editor:
without an extracted cache the item editor is read-only/disabled.

Compact per-code record (keys kept short because the cache holds ~700 items):
  n name, c category (armor|weapon|misc), t type, t2 type2, w/h inventory size,
  cs compactsave, st stackable, mn/mx min/max stack, ac (minac, maxac), dur,
  nd nodurability, gs gemsockets, q quest, qd questdiffcheck, sp spawnable,
  lv level, rl levelreq, tier (normal|exceptional|elite)
"""
from __future__ import annotations

import csv
import io

ITEM_FILES = ("armor.txt", "weapons.txt", "misc.txt")
TABLE_FILES = ITEM_FILES + ("itemtypes.txt", "itemstatcost.txt")
# optional tables for Milestone 3 (magic/rare/set/unique/runeword items, skills tab).
# Each one that is missing only disables the feature that needs it.
EXTENDED_FILES = ("properties.txt", "magicprefix.txt", "magicsuffix.txt", "rareprefix.txt",
                  "raresuffix.txt", "uniqueitems.txt", "setitems.txt", "sets.txt", "runes.txt",
                  "gems.txt", "skills.txt", "skilldesc.txt", "automagic.txt", "qualityitems.txt")
# stat ids whose save layout the item reader must know even with no property list
REQUIRED_STATS = (31, 72, 73, 194, 356)


def _rows(raw: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace")), delimiter="\t"))


def _i(v, default=0) -> int:
    v = (v or "").strip()
    try:
        return int(v)
    except ValueError:
        return default


def _str(strings: dict, key) -> str:
    key = (key or "").strip()
    return strings.get(key, key) if key else ""


def parse_item_tables(files: dict[str, bytes], strings: dict[str, str]) -> dict:
    """files: {lowercase excel filename: bytes}. Returns the 'items' cache block."""
    items: dict[str, dict] = {}
    for fname, cat in (("armor.txt", "armor"), ("weapons.txt", "weapon"), ("misc.txt", "misc")):
        for r in _rows(files[fname]):
            code = (r.get("code") or "").strip()
            if not code or code in items or len(code) > 4 or not code.isascii():
                continue
            namestr = (r.get("namestr") or "").strip()
            name = strings.get(namestr) or strings.get(code) or (r.get("name") or code).strip()
            tier = "normal"
            if code and code == (r.get("ubercode") or "").strip():
                tier = "exceptional"
            elif code and code == (r.get("ultracode") or "").strip():
                tier = "elite"
            items[code] = {
                "n": name, "c": cat, "t": (r.get("type") or "").strip(), "t2": (r.get("type2") or "").strip(),
                "w": _i(r.get("invwidth"), 1) or 1, "h": _i(r.get("invheight"), 1) or 1,
                "cs": _i(r.get("compactsave")), "st": _i(r.get("stackable")),
                "mn": _i(r.get("minstack")), "mx": _i(r.get("maxstack")),
                "ac": [_i(r.get("minac")), _i(r.get("maxac"))], "dur": _i(r.get("durability")),
                "nd": _i(r.get("nodurability")), "gs": _i(r.get("gemsockets")),
                "q": _i(r.get("quest")), "qd": _i(r.get("questdiffcheck")),
                "sp": _i(r.get("spawnable")), "lv": _i(r.get("level")), "rl": _i(r.get("levelreq")),
                "tier": tier,
                "rs": _i(r.get("reqstr")), "rd": _i(r.get("reqdex")),
                "dm": [_i(r.get("mindam")), _i(r.get("maxdam"))],
                "d2": [_i(r.get("2handmindam")), _i(r.get("2handmaxdam"))],
                "dt": [_i(r.get("minmisdam")), _i(r.get("maxmisdam"))],
                "h2": _i(r.get("2handed")), "h12": _i(r.get("1or2handed")),
                "cl": (r.get("class") or "").strip() if cat != "armor" else "",
                "bt": _i(r.get("belt"), 2) if cat == "armor" and (r.get("belt") or "").strip() != "" else 2,
                # v0.3.1: AutoMagic.txt group of the class base bonus ("auto prefix" column)
                "ap": _i(r.get("auto prefix")) if cat != "misc" else 0,
                "mlv": _i(r.get("magic lvl")),
            }
    types: dict[str, dict] = {}
    for r in _rows(files["itemtypes.txt"]):
        code = (r.get("Code") or "").strip()
        if not code:
            continue
        types[code] = {
            "n": (r.get("ItemType") or code).strip(),
            "eq": [e for e in ((r.get("Equiv1") or "").strip(), (r.get("Equiv2") or "").strip()) if e],
            "ms": [_i(r.get("MaxSockets1")), _i(r.get("MaxSockets2")), _i(r.get("MaxSockets3"))],
            "mt": [_i(r.get("MaxSocketsLevelThreshold1")), _i(r.get("MaxSocketsLevelThreshold2"))],
            "bl": [b for b in ((r.get("BodyLoc1") or "").strip(), (r.get("BodyLoc2") or "").strip()) if b],
            "cls": (r.get("Class") or "").strip(), "belt": _i(r.get("Beltable")),
            "gfx": _i(r.get("VarInvGfx")), "thr": _i(r.get("Throwable")),
            "mag": _i(r.get("Magic")), "rare": _i(r.get("Rare")), "norm": _i(r.get("Normal")),
            "sh": (r.get("Shoots") or "").strip(), "qv": (r.get("Quiver") or "").strip(),
            # v0.3.1: class whose skills white/superior items of this type can carry
            "sm": (r.get("StaffMods") or "").strip(),
        }
    stats: dict[str, dict] = {}
    for r in _rows(files["itemstatcost.txt"]):
        sid = (r.get("*ID") or r.get("ID") or "").strip()
        if not sid.isdigit():
            continue
        stats[sid] = {"s": (r.get("Stat") or "").strip(), "b": _i(r.get("Save Bits")),
                      "a": _i(r.get("Save Add")), "p": _i(r.get("Save Param Bits")),
                      "e": _i(r.get("Encode")), "sh": _i(r.get("ValShift")),
                      "dp": _i(r.get("descpriority")), "df": _i(r.get("descfunc")),
                      "dv": _i(r.get("descval")),
                      "ds": _str(strings, r.get("descstrpos")), "dn": _str(strings, r.get("descstrneg")),
                      "d2": _str(strings, r.get("descstr2"))}
    missing = [s for s in REQUIRED_STATS if str(s) not in stats or not stats[str(s)]["b"]]
    if missing:
        raise ValueError(f"itemstatcost.txt lacks save bits for stats {missing}")
    if not items:
        raise ValueError("no items found in armor/weapons/misc.txt")
    return {"items": items, "types": types, "stats": stats}


# ---------------------------------------------------------------- Milestone 3 tables
def _cols(r: dict, names) -> list:
    return [v for v in ((r.get(n) or "").strip() for n in names) if v]


def _affixes(raw: bytes, strings: dict) -> list:
    """Magic prefixes/suffixes. The save stores the 0-based data-row index (every row counts,
    including blank and 'Expansion' separator rows; verified against game-written items)."""
    out = []
    for r in _rows(raw):
        name = (r.get("Name") or "").strip()
        if not name or name == "Expansion":
            out.append(None)
            continue
        out.append({
            "n": strings.get(name, name), "sp": _i(r.get("spawnable")), "rare": _i(r.get("rare")),
            "lv": _i(r.get("level")), "ml": _i(r.get("maxlevel")), "rl": _i(r.get("levelreq")),
            "cls": (r.get("classspecific") or r.get("class") or "").strip(), "grp": _i(r.get("group")),
            "fr": _i(r.get("frequency")), "ccls": (r.get("class") or "").strip(), "crl": _i(r.get("classlevelreq")),
            "mods": [[(r.get(f"mod{i}code") or "").strip(), (r.get(f"mod{i}param") or "").strip(),
                      _i(r.get(f"mod{i}min")), _i(r.get(f"mod{i}max"))] for i in (1, 2, 3)
                     if (r.get(f"mod{i}code") or "").strip()],
            "it": _cols(r, [f"itype{i}" for i in range(1, 8)]),
            "et": _cols(r, [f"etype{i}" for i in range(1, 6)]),
        })
    return out


def _numbered(raw: bytes, key: str = "index") -> list[dict]:
    """Unique/set item rows. The save id is the index among real rows ('Expansion' rows skipped)."""
    return [r for r in _rows(raw) if (r.get(key) or "").strip() and (r.get(key) or "").strip() != "Expansion"]


def parse_extended_tables(files: dict[str, bytes], strings: dict[str, str],
                          string_ids: dict[str, int] | None = None) -> tuple[dict, list[str]]:
    """Optional tables. Returns (block, list of problems). Never raises for a missing file."""
    ext: dict = {}
    problems: list[str] = []
    string_ids = string_ids or {}

    def run(name, fn):
        need = [f for f in name.split("+")]
        miss = [f for f in need if f not in files]
        if miss:
            problems.append(f"{', '.join(miss)} not found")
            return
        try:
            fn()
        except Exception as e:  # a malformed optional table must not break the editor
            problems.append(f"{name}: {e}")

    def props():
        out = {}
        for r in _rows(files["properties.txt"]):
            code = (r.get("code") or "").strip()
            if not code or code == "Expansion":
                continue
            out[code] = [[_i(r.get(f"func{i}")), (r.get(f"stat{i}") or "").strip(), _i(r.get(f"set{i}")),
                          _i(r.get(f"val{i}"))] for i in range(1, 8)
                         if (r.get(f"func{i}") or "").strip()]
        ext["props"] = out

    def affixes():
        ext["prefix"] = _affixes(files["magicprefix.txt"], strings)
        ext["suffix"] = _affixes(files["magicsuffix.txt"], strings)

    def rare():
        # rare name ids: 1..N rare suffixes, then the rare prefixes (verified against game items)
        names = [None]
        for fname, kind in (("raresuffix.txt", "s"), ("rareprefix.txt", "p")):
            for r in _rows(files[fname]):
                n = (r.get("name") or "").strip()
                if n:
                    names.append({"n": strings.get(n, n), "k": kind,
                                  "it": _cols(r, [f"itype{i}" for i in range(1, 8)]),
                                  "et": _cols(r, [f"etype{i}" for i in range(1, 5)])})
        ext["rare_names"] = names

    def uniques():
        out = []
        for r in _numbered(files["uniqueitems.txt"]):
            idx = r["index"].strip()
            out.append({"n": strings.get(idx, idx), "code": (r.get("code") or "").strip(),
                        "lvl": _i(r.get("lvl")), "rl": _i(r.get("lvl req")), "sp": _i(r.get("spawnable")),
                        "dis": _i(r.get("disabled")), "props": [[(r.get(f"prop{i}") or "").strip(), (r.get(f"par{i}") or "").strip(),
                                 _i(r.get(f"min{i}")), _i(r.get(f"max{i}"))] for i in range(1, 13)
                                if (r.get(f"prop{i}") or "").strip()]})
        ext["uniques"] = out

    def setitems():
        out = []
        for r in _numbered(files["setitems.txt"]):
            idx = r["index"].strip()
            setkey = (r.get("set") or "").strip()
            ap = []
            for i in range(1, 6):
                lst = []
                for ab in "ab":
                    c = (r.get(f"aprop{i}{ab}") or "").strip()
                    if c:
                        lst.append([c, (r.get(f"apar{i}{ab}") or "").strip(), _i(r.get(f"amin{i}{ab}")),
                                    _i(r.get(f"amax{i}{ab}"))])
                ap.append(lst)
            out.append({"n": strings.get(idx, idx), "set": setkey, "sn": strings.get(setkey, setkey),
                        "code": (r.get("item") or "").strip(), "lvl": _i(r.get("lvl")),
                        "rl": _i(r.get("lvl req")), "sp": _i(r.get("spawnable")), "dis": _i(r.get("disabled")),
                        "af": _i(r.get("add func")),
                        "props": [[(r.get(f"prop{i}") or "").strip(), (r.get(f"par{i}") or "").strip(),
                                   _i(r.get(f"min{i}")), _i(r.get(f"max{i}"))] for i in range(1, 10)
                                  if (r.get(f"prop{i}") or "").strip()],
                        "aprops": ap})
        ext["setitems"] = out

    def sets():
        out = {}
        for r in _rows(files["sets.txt"]):
            idx = (r.get("index") or "").strip()
            if not idx or idx == "Expansion":
                continue
            partial = []
            for n in range(2, 6):
                for ab in "ab":
                    c = (r.get(f"PCode{n}{ab}") or "").strip()
                    if c:
                        partial.append([n, c, (r.get(f"PParam{n}{ab}") or "").strip(),
                                        _i(r.get(f"PMin{n}{ab}")), _i(r.get(f"PMax{n}{ab}"))])
            full = [[(r.get(f"FCode{i}") or "").strip(), (r.get(f"FParam{i}") or "").strip(),
                     _i(r.get(f"FMin{i}")), _i(r.get(f"FMax{i}"))] for i in range(1, 9)
                    if (r.get(f"FCode{i}") or "").strip()]
            out[idx] = {"n": strings.get(idx, idx), "partial": partial, "full": full}
        ext["sets"] = out

    def runewords():
        out = []
        for row, r in enumerate(_rows(files["runes.txt"])):
            key = (r.get("Name") or "").strip()
            if not key:
                continue
            # save id = low 12 bits of the string-table id of the 'RunewordN' name string
            # (verified on game-written items: Call to Arms 20519 -> 39, Delirium 10910 -> 2718,
            # Cure 27367 -> 2791). Without string ids the runeword cannot be created.
            sid = string_ids.get(key)
            out.append({"id": (sid & 0xFFF) if sid else None, "key": key, "row": row,
                        "n": strings.get(key) or (r.get("*Rune Name") or key).strip(),
                        "ok": _i(r.get("complete")),
                        "it": _cols(r, [f"itype{i}" for i in range(1, 7)]),
                        "et": _cols(r, [f"etype{i}" for i in range(1, 4)]),
                        "runes": _cols(r, [f"Rune{i}" for i in range(1, 7)]),
                        "props": [[(r.get(f"T1Code{i}") or "").strip(), (r.get(f"T1Param{i}") or "").strip(),
                                   _i(r.get(f"T1Min{i}")), _i(r.get(f"T1Max{i}"))] for i in range(1, 8)
                                  if (r.get(f"T1Code{i}") or "").strip()]})
        ext["runewords"] = out

    def gems():
        out = {}
        for r in _rows(files["gems.txt"]):
            code = (r.get("code") or "").strip()
            if not code:
                continue
            out[code] = {k: [[(r.get(f"{k}Mod{i}Code") or "").strip(), (r.get(f"{k}Mod{i}Param") or "").strip(),
                              _i(r.get(f"{k}Mod{i}Min")), _i(r.get(f"{k}Mod{i}Max"))] for i in (1, 2, 3)
                             if (r.get(f"{k}Mod{i}Code") or "").strip()]
                         for k in ("weapon", "helm", "shield")}
        ext["gems"] = out

    def skills():
        desc = {}
        for r in _rows(files["skilldesc.txt"]):
            k = (r.get("skilldesc") or "").strip()
            if k:
                desc[k] = {"page": _i(r.get("SkillPage")), "row": _i(r.get("SkillRow")),
                           "col": _i(r.get("SkillColumn")), "n": _str(strings, r.get("str name")),
                           "ic": _i(r.get("IconCel")) if (r.get("IconCel") or "").strip() else None}
        out = {}
        for r in _rows(files["skills.txt"]):
            sid = (r.get("*Id") or r.get("Id") or "").strip()
            name = (r.get("skill") or "").strip()
            if not sid.isdigit() or not name:
                continue
            d = desc.get((r.get("skilldesc") or "").strip(), {})
            out[sid] = {"k": name, "n": d.get("n") or name, "cls": (r.get("charclass") or "").strip(),
                        "page": d.get("page", 0), "row": d.get("row", 0), "col": d.get("col", 0),
                        "rl": _i(r.get("reqlevel")), "ic": d.get("ic"),
                        "req": _cols(r, ["reqskill1", "reqskill2", "reqskill3"])}
        ext["skills"] = out

    def automagic():
        ext["automagic"] = _affixes(files["automagic.txt"], strings)

    def quality():
        # superior items: the 3-bit 'file' field is the row of QualityItems.txt
        out = []
        for r in _rows(files["qualityitems.txt"]):
            mods = [[(r.get(f"mod{i}code") or "").strip(), (r.get(f"mod{i}param") or "").strip(),
                     _i(r.get(f"mod{i}min")), _i(r.get(f"mod{i}max"))] for i in (1, 2)
                    if (r.get(f"mod{i}code") or "").strip()]
            cats = [k for k in ("armor", "weapon", "shield", "scepter", "wand", "staff", "bow",
                                "boots", "gloves", "belt") if _i(r.get(k))]
            out.append({"mods": mods, "cats": cats})
        ext["quality"] = out

    run("properties.txt", props)
    run("magicprefix.txt+magicsuffix.txt", affixes)
    run("rareprefix.txt+raresuffix.txt", rare)
    run("uniqueitems.txt", uniques)
    run("setitems.txt", setitems)
    run("sets.txt", sets)
    run("runes.txt", runewords)
    run("gems.txt", gems)
    run("skills.txt+skilldesc.txt", skills)
    run("automagic.txt", automagic)
    run("qualityitems.txt", quality)
    return ext, problems
