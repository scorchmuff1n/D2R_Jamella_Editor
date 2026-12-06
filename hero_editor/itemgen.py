"""Milestone 3: building magic / rare / crafted / set / unique / runeword items and
editing item properties.

Everything here produces an `items.Item` whose fields are then encoded by
`items.encode_item` and immediately re-read by the reader (`items.reencode`), so a
generated item is only ever accepted if it decodes to exactly what was requested.

Property semantics follow the game's Properties.txt functions. The behaviour of the
functions used below was checked against game-written items (d2s-rs v105 test saves,
MIT): e.g. 'dmg-min' writes mindamage + secondary_mindamage + item_throw_mindamage,
'dmg%' writes item_maxdamage_percent + item_mindamage_percent, event skills store
(skill << 6 | level) in the parameter, charges store (max << 8 | current) as value,
and the property list is written sorted by stat id. Functions this module does not
implement (by-time, random-affix, random-tab properties) make an item "not creatable"
rather than being guessed.
"""
from __future__ import annotations

import random
import secrets

from . import items as I
from .items import ItemEditError, ItemTables

# Properties.txt functions handled here
SUPPORTED_FUNCS = {1, 2, 3, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 17, 19, 20, 21, 22, 23, 24, 36}
# 36 (random class skills, e.g. Hellfire Torch) is not supported: a game-written Torch stores
# a different stat than the table suggests, so it would be a guess.
LENGTH_STATS = ("coldlength", "poisonlength")
STAT_INDESTRUCT = 152
DMG_MIN = (21, 23, 159)      # mindamage, secondary_mindamage, item_throw_mindamage
DMG_MAX = (22, 24, 160)
CLASS_CODES = ["ama", "sor", "nec", "pal", "bar", "dru", "ass", "war"]

QUALITY_KEYS = {"low": 1, "normal": 2, "superior": 3, "magic": 4, "set": 5, "rare": 6, "unique": 7, "crafted": 8}


class Roll:
    """How values inside a [min, max] range are chosen.

    mode: "max" (default), "min", "random"; `fixed` overrides per property row index
    ({row: value}) for user-chosen values (validated to stay inside the range)."""

    def __init__(self, mode: str = "max", fixed: dict | None = None, rng: random.Random | None = None):
        self.mode, self.fixed = mode, dict(fixed or {})
        self.rng = rng or random.Random(secrets.randbits(64))

    def __call__(self, lo: int, hi: int, row=None) -> int:
        lo, hi = (lo, hi) if lo <= hi else (hi, lo)
        if row is not None and row in self.fixed and self.fixed[row] is not None:
            v = int(self.fixed[row])
            if not lo <= v <= hi:
                raise ItemEditError(f"value {v} is outside the allowed range {lo}..{hi}")
            return v
        if self.mode == "min":
            return lo
        if self.mode == "random":
            return self.rng.randint(lo, hi)
        return hi


# ------------------------------------------------------------------ property engine
def _prop_blocks(T: ItemTables, code: str):
    props = T.ext.get("props") or {}
    if code in props:
        return props[code]
    low = code.lower()
    for k, v in props.items():          # the game matches property codes case-insensitively
        if k.lower() == low:
            return v
    return None


def property_supported(T: ItemTables, code: str, par: str = "-") -> tuple[bool, str]:
    blocks = _prop_blocks(T, code)
    if blocks is None:
        return False, f"property '{code}' not in Properties.txt"
    if not blocks:
        return False, f"property '{code}' has no stat functions"
    for func, stat, _set, val in blocks:
        if func not in SUPPORTED_FUNCS:
            return False, f"property '{code}' uses function {func} (not supported)"
        if func == 10 and val:
            return False, f"property '{code}' picks a random skill tab (not supported)"
        if func == 36 and not val:
            return False, f"property '{code}' (random class skills) has no skill level in its val column"
        if stat and T.stat_id(stat) is None and func not in (5, 6, 7, 20, 23):
            return False, f"property '{code}' uses unknown stat '{stat}'"
        if func == 17 and stat in LENGTH_STATS and not str(par).strip():
            return False, f"property '{code}' has no duration in the table (the game's default is unknown)"
    return True, ""


def _int(v, default=0) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def apply_property(T: ItemTables, code: str, par: str, mn: int, mx: int, roll: Roll, row=None) -> list:
    """One table property -> effects: ("stat", sid, param, value) / ("eth",) / ("sockets", n)."""
    ok, why = property_supported(T, code, par)
    if not ok:
        raise ItemEditError(why)
    out: list = []
    prev_val = prev_param = None
    for func, stat, _set, val in _prop_blocks(T, code):
        sid = T.stat_id(stat) if stat else None
        p = 0
        if func in (1, 2, 8, 13):
            v = roll(mn, mx, row)
            if sid is not None and T.stats[str(sid)]["p"]:
                p = T.skill_id(par) or 0
            out.append(("stat", sid, p, v))
        elif func == 3:
            v = prev_val if prev_val is not None else roll(mn, mx, row)
            out.append(("stat", sid, prev_param or 0, v))
        elif func == 5:
            v = roll(mn, mx, row)
            out += [("stat", s, 0, v) for s in DMG_MIN]
        elif func == 6:
            v = roll(mn, mx, row)
            out += [("stat", s, 0, v) for s in DMG_MAX]
        elif func == 7:
            v = roll(mn, mx, row)
            out += [("stat", 17, 0, v), ("stat", 18, 0, v)]
        elif func == 10:          # skill tab: table par = 3 * class + tab, saved as class * 8 + tab
            v = roll(mn, mx, row)
            tab = _int(par)
            out.append(("stat", sid, (tab // 3) * 8 + tab % 3, v))
        elif func == 11:          # event skill: par = skill, min = chance %, max = skill level
            sk = T.skill_id(par)
            if sk is None:
                raise ItemEditError(f"unknown skill '{par}'")
            out.append(("stat", sid, (sk << 6) | (mx & 63), mn))
        elif func == 12:          # random skill in [min, max] at level par
            sk = roll(mn, mx, row)
            out.append(("stat", sid, sk, _int(par)))
        elif func == 14:
            out.append(("sockets", roll(mn, mx, row)))
        elif func == 15:
            out.append(("stat", sid, 0, mn))
        elif func == 16:
            out.append(("stat", sid, 0, mx))
        elif func == 17:          # per-level / duration value: par, or the range when par is empty
            out.append(("stat", sid, 0, _int(par) if str(par).strip() else roll(mn, mx, row)))
        elif func == 19:          # charges: par = skill, min = charges, max = level
            sk = T.skill_id(par)
            if sk is None:
                raise ItemEditError(f"unknown skill '{par}'")
            out.append(("stat", sid, (sk << 6) | (mx & 63), ((mn & 255) << 8) | (mn & 255)))
        elif func == 20:
            out.append(("stat", STAT_INDESTRUCT, 0, 1))
        elif func == 21:          # +class / element skills: param from the 'val' column
            out.append(("stat", sid, val, roll(mn, mx, row)))
        elif func == 22:          # single skill / aura / oskill: par = skill
            sk = T.skill_id(par)
            if sk is None:
                raise ItemEditError(f"unknown skill '{par}'")
            out.append(("stat", sid, sk, roll(mn, mx, row)))
        elif func == 23:
            out.append(("eth",))
        elif func == 24:
            out.append(("stat", sid, _int(par), roll(mn, mx, row)))
        elif func == 36:          # random class skills (Hellfire Torch): param = class id in [min, max],
            lo, hi = sorted((mn, mx))     # value = val column (+3). The class is picked by the user,
            if row is not None and roll.fixed.get(row) is not None:   # else random like a drop
                cls = int(roll.fixed[row])
                if not lo <= cls <= hi:
                    raise ItemEditError(f"class {cls} is outside the item's class range {lo}..{hi}")
            else:
                cls = roll.rng.randint(lo, hi)
            out.append(("stat", sid, cls, int(val)))
        if out and out[-1][0] == "stat":
            prev_val, prev_param = out[-1][3], out[-1][2]
    return out


def assemble(T: ItemTables, effects: list) -> list:
    """Merge stat effects into a save-ready property list (sorted by stat id, paired stats
    grouped, same stat+param summed)."""
    acc: dict[tuple[int, int], int] = {}
    order = []
    for e in effects:
        if e[0] != "stat":
            continue
        _k, sid, p, v = e
        key = (sid, p)
        if key not in acc:
            order.append(key)
            acc[key] = 0
        acc[key] += v
    partners = {n: lead for lead, grp in I.STAT_GROUPS.items() for n in grp}
    out = []
    for sid, p in sorted(acc):
        if sid in partners and (partners[sid], 0) in acc:
            continue                       # written inside its lead stat's group
        vals = [acc[(sid, p)]]
        if sid in I.STAT_GROUPS:
            vals += [acc.get((n, 0), 0) for n in I.STAT_GROUPS[sid]]
        out.append((sid, p, vals))
    for sid, p, vals in out:
        validate_stat(T, sid, p, vals)
    return out


def stat_range(T: ItemTables, sid: int) -> tuple[int, int, int]:
    """(min value, max value, max param) storable for a stat."""
    s = T.stat(sid)
    add = 0 if s["e"] == 3 else s["a"]
    return -add, (1 << s["b"]) - 1 - add, (1 << s["p"]) - 1 if s["p"] else 0


def validate_stat(T: ItemTables, sid: int, param: int, vals: list) -> None:
    try:
        s = T.stat(sid)
    except I.ItemParseError:
        raise ItemEditError(f"stat {sid} cannot be saved on items") from None
    group = I.STAT_GROUPS.get(sid, ())
    if len(vals) != 1 + len(group):
        raise ItemEditError(f"{s['s']} needs {1 + len(group)} values")
    lo, hi, pmax = stat_range(T, sid)
    if not 0 <= param <= pmax:
        raise ItemEditError(f"{s['s']}: parameter {param} outside 0..{pmax}")
    if not lo <= vals[0] <= hi:
        raise ItemEditError(f"{s['s']}: value {vals[0]} outside {lo}..{hi} ({s['b']} save bits)")
    for n, v in zip(group, vals[1:]):
        nlo, nhi, _ = stat_range(T, n)
        if not nlo <= v <= nhi:
            raise ItemEditError(f"{T.stat(n)['s']}: value {v} outside {nlo}..{nhi}")


def class_choice(T: ItemTables, code: str) -> int | None:
    """Skill levels granted when this property is a random-class-skill roll (func 36), else None."""
    for func, _stat, _set, val in (_prop_blocks(T, code) or []):
        if func == 36:
            return int(val or 0)
    return None


_FIXED_FUNCS = {11, 15, 16, 19, 20, 23}   # min/max are chance/level/charges, not a rolled range


def row_rolls(T: ItemTables, code: str) -> bool:
    """False when the row's min..max is not a rolled value (event skills, charges, ...)."""
    blocks = _prop_blocks(T, code) or []
    return not blocks or any(f not in _FIXED_FUNCS for f, *_x in blocks)


def live_rows(rows: list) -> list:
    """Table rows whose property code starts with '*' are comments the game ignores."""
    return [r for r in rows if r and r[0] and not r[0].startswith("*")]


def props_from_rows(T: ItemTables, rows: list, roll: Roll, offset: int = 0) -> tuple[list, dict]:
    """Table rows [[code, par, min, max], ...] -> (property list, extra effects)."""
    effects, extra = [], {"eth": False, "sockets": None}
    for i, (code, par, mn, mx) in enumerate(rows):
        if code.startswith("*"):
            continue
        for e in apply_property(T, code, par, mn, mx, roll, row=offset + i):
            if e[0] == "eth":
                extra["eth"] = True
            elif e[0] == "sockets":
                extra["sockets"] = e[1]
            else:
                effects.append(e)
    return assemble(T, effects), extra


def rows_supported(T: ItemTables, rows: list) -> tuple[bool, str]:
    for code, par, *_rest in live_rows(rows):
        ok, why = property_supported(T, code, par)
        if not ok:
            return False, why
    return True, ""


# ------------------------------------------------------------------ base item
def _gfx(T: ItemTables, code: str, rng) -> int | None:
    info = T.get(code)
    n = 0
    for t in (info["t"], info["t2"]):
        if t:
            n = max(n, (T.types.get(t) or {}).get("gfx", 0))
    return rng.randrange(n) if n else None


def new_item(T: ItemTables, code: str, quality: int, *, ilvl: int = 85, ethereal: bool = False,
             sockets: int = 0, rng: random.Random | None = None, max_defense: bool = False) -> I.Item:
    """A full (non-compact) item skeleton with base fields filled like the game does."""
    info = T.get(code)
    if info is None:
        raise ItemEditError(f"unknown item code {code!r}")
    if info["cs"]:
        raise ItemEditError(f"{info['n']} is a simple item and cannot have a quality")
    rng = rng or random.Random(secrets.randbits(64))
    ilvl = max(1, min(99, int(ilvl)))
    if ethereal and info["c"] not in ("armor", "weapon"):
        raise ItemEditError("only weapons and armor can be ethereal")
    if sockets:
        mx = T.max_sockets(code, ilvl)
        if not 1 <= sockets <= max(mx, 0):
            raise ItemEditError(f"{info['n']} allows 0..{mx} sockets at item level {ilvl}")
    flags = I.F_IDENTIFIED | I.F_ALWAYS | (I.F_SOCKETED if sockets else 0) | (I.F_ETHEREAL if ethereal else 0)
    it = I.Item(raw=b"", flags=flags, version=5, mode=I.MODE_STORED, body=0, x=0, y=0, page=I.PAGE_INVENTORY,
                code=code, compact=False, guid=rng.getrandbits(32), ilvl=ilvl, quality=quality)
    it.gfx = _gfx(T, code, rng)
    if quality in (1, 3):
        it.qdata = {"file": 0}
    elif quality == 2:
        kind = I.normal_data_kind(T, code)
        it.qdata = {"charm": {"charm_prefix": 0, "affix": 0}, "bodypart": {"monster": 0},
                    "spell": {"spell": 0}}.get(kind, {})
    if info["c"] == "armor":
        lo, hi = sorted(info["ac"])
        d = hi if max_defense or quality in (3, 5, 7) else rng.randint(lo, hi)
        if ethereal:
            d = d * 3 // 2
        s31 = T.stat(31)
        it.defense = min(d, (1 << s31["b"]) - 1 - s31["a"])
    if info["c"] in ("armor", "weapon"):
        md = 0 if info["nd"] else info["dur"]
        if ethereal and md:
            md = md // 2 + 1
        it.max_dur = md
        it.dur = md if md else None
    if info["st"]:
        it.quantity = max(1, min(info["mx"] or 1, (1 << I.MAX_QTY_BITS) - 1))
    if sockets:
        it.sockets = sockets
    return it


def _finish(T: ItemTables, it: I.Item, extra: dict | None = None) -> I.Item:
    extra = extra or {}
    if extra.get("eth") and not it.flags & I.F_ETHEREAL:
        info = T.get(it.code)
        if info["c"] in ("armor", "weapon"):
            it.flags |= I.F_ETHEREAL
            if it.defense:
                it.defense = it.defense * 3 // 2
            if it.max_dur:
                it.max_dur = it.max_dur // 2 + 1
                it.dur = it.max_dur
    if extra.get("sockets"):
        n = min(int(extra["sockets"]), 6)
        mx = T.max_sockets(it.code, 99) or T.get(it.code)["gs"]
        n = min(n, max(mx, 1))
        it.flags |= I.F_SOCKETED
        it.sockets = n
        # game-written socketed magic/set/unique items also list item_numsockets as a property
        it.props = merge_props(T, [p for p in it.props if p[0] != 194], [(194, 0, [n])])
    return I.reencode(T, it)


# ------------------------------------------------------------------ affix helpers
def _fits_types(T: ItemTables, code: str, itypes: list, etypes: list) -> bool:
    if itypes and not any(T.is_a(code, t) for t in itypes):
        return False
    return not any(T.is_a(code, t) for t in etypes)


def affix_options(T: ItemTables, code: str, kind: str, *, rare: bool = False, ilvl: int = 99) -> list[dict]:
    """Magic prefixes/suffixes that can roll on this base (by item type, level, rare flag)."""
    out = []
    for idx, a in enumerate(T.ext.get(kind) or []):
        if idx == 0 or not a or not a["mods"] or not _fits_types(T, code, a["it"], a["et"]):
            continue
        if rare and not a["rare"]:
            continue
        if not a["sp"]:
            continue
        ok, why = rows_supported(T, a["mods"])
        out.append({"id": idx, "n": a["n"], "lv": a["lv"], "rl": a["rl"], "grp": a["grp"],
                    "mods": a["mods"], "ok": ok, "why": why, "hi_lvl": a["lv"] > ilvl,
                    "desc": ", ".join(f"{m[0]} {m[2]}" + (f"-{m[3]}" if m[3] != m[2] else "") for m in a["mods"])})
    return out


def _affix_rows(T: ItemTables, kind: str, idx: int, code: str, rare: bool) -> list:
    a = T.affix(kind, idx)
    if a is None:
        raise ItemEditError(f"unknown magic {kind} #{idx}")
    if not _fits_types(T, code, a["it"], a["et"]):
        raise ItemEditError(f"'{a['n']}' cannot roll on {T.name(code)}")
    if rare and not a["rare"]:
        raise ItemEditError(f"'{a['n']}' cannot appear on rare items")
    return a["mods"]


def build_magic(T: ItemTables, code: str, prefix: int = 0, suffix: int = 0, *, roll: Roll | None = None,
                ilvl: int = 85, ethereal: bool = False, sockets: int = 0, legal: bool = False) -> I.Item:
    if not (prefix or suffix):
        raise ItemEditError("a magic item needs a prefix or a suffix")
    if legal:
        check_legal(T, code, quality=4, prefixes=[prefix], suffixes=[suffix], ilvl=ilvl)
    roll = roll or Roll()
    it = new_item(T, code, 4, ilvl=ilvl, ethereal=ethereal, sockets=sockets, rng=roll.rng)
    rows = (_affix_rows(T, "prefix", prefix, code, False) if prefix else []) + \
           (_affix_rows(T, "suffix", suffix, code, False) if suffix else [])
    it.qdata = {"prefix": prefix, "suffix": suffix}
    it.props, extra = props_from_rows(T, rows, roll)
    return _finish(T, it, extra)


def rare_name_options(T: ItemTables, code: str) -> dict:
    out = {"p": [], "s": []}
    for idx, r in enumerate(T.ext.get("rare_names") or []):
        if r and _fits_types(T, code, r["it"], r["et"]):
            out[r["k"]].append({"id": idx, "n": r["n"]})
    return out


def build_rare(T: ItemTables, code: str, name1: int, name2: int, affixes: list[int], *,
               crafted: bool = False, roll: Roll | None = None, ilvl: int = 85, ethereal: bool = False,
               sockets: int = 0, extra_props: list | None = None, legal: bool = False) -> I.Item:
    """Rare (6) or crafted (8): two rare-name ids + up to 3 prefixes / 3 suffixes
    (list order prefix, suffix, prefix, suffix, prefix, suffix; 0 = empty)."""
    if legal:
        a6 = (list(affixes) + [0] * 6)[:6]
        check_legal(T, code, quality=8 if crafted else 6, prefixes=a6[0::2], suffixes=a6[1::2], ilvl=ilvl)
    names = T.ext.get("rare_names") or []
    for nid, kind in ((name1, "p"), (name2, "s")):
        if not 0 < nid < len(names) or not names[nid] or names[nid]["k"] != kind:
            raise ItemEditError(f"invalid rare {'first' if kind == 'p' else 'second'} name id {nid}")
    aff = (list(affixes) + [0] * 6)[:6]
    if not crafted and not any(aff):
        raise ItemEditError("a rare item needs at least one affix")
    roll = roll or Roll()
    it = new_item(T, code, 8 if crafted else 6, ilvl=ilvl, ethereal=ethereal, sockets=sockets, rng=roll.rng)
    rows, groups = [], set()
    for i, a in enumerate(aff):
        if a:
            kind = "prefix" if i % 2 == 0 else "suffix"
            rows += _affix_rows(T, kind, a, code, not crafted)
            g = T.affix(kind, a)["grp"]
            if g and g in groups:
                raise ItemEditError(f"'{T.affix(kind, a)['n']}' is in the same affix group as another chosen affix")
            groups.add(g)
    it.qdata = {"name1": name1, "name2": name2, "affixes": aff}
    props, extra = props_from_rows(T, rows, roll)
    if extra_props:
        props = merge_props(T, props, extra_props)
    it.props = props
    return _finish(T, it, extra)


def merge_props(T: ItemTables, base: list, more: list) -> list:
    eff = []
    for sid, p, vals in list(base) + list(more):
        eff.append(("stat", sid, p, vals[0]))
        for n, v in zip(I.STAT_GROUPS.get(sid, ()), vals[1:]):
            eff.append(("stat", n, 0, v))
    return assemble(T, eff)


def unique_options(T: ItemTables, query: str = "") -> list[dict]:
    q = (query or "").strip().lower()
    out = []
    for idx, u in enumerate(T.ext.get("uniques") or []):
        base = T.get(u["code"])
        if not base or (q and q not in u["n"].lower() and q not in base["n"].lower()):
            continue
        ok, why = rows_supported(T, u["props"])
        if u["dis"] and ok:
            if T.is_a(u["code"], "char"):     # Torch / Annihilus / Gheed's: never hidden by table flags
                why = "flagged disabled in these tables - created anyway"
            else:
                ok, why = False, "disabled in the game tables"
        out.append({"id": idx, "n": u["n"], "base": base["n"], "code": u["code"], "lvl": u["lvl"],
                    "rl": u["rl"], "ok": ok, "why": why, "kind": "unique"})
    return out


def set_options(T: ItemTables, query: str = "") -> list[dict]:
    q = (query or "").strip().lower()
    out = []
    for idx, si in enumerate(T.ext.get("setitems") or []):
        base = T.get(si["code"])
        if not base or (q and q not in si["n"].lower() and q not in si["sn"].lower() and q not in base["n"].lower()):
            continue
        ok, why = rows_supported(T, si["props"] + [r for lst in si["aprops"] for r in lst])
        if si["dis"]:
            ok, why = False, "disabled in the game tables"
        out.append({"id": idx, "n": si["n"], "set": si["sn"], "base": base["n"], "code": si["code"],
                    "lvl": si["lvl"], "rl": si["rl"], "ok": ok, "why": why, "kind": "set"})
    return out


def build_unique(T: ItemTables, uid: int, *, roll: Roll | None = None, ilvl: int | None = None) -> I.Item:
    u = T.unique(uid)
    if u is None:
        raise ItemEditError(f"unknown unique item #{uid}")
    ok, why = rows_supported(T, u["props"])
    if not ok:
        raise ItemEditError(f"{u['n']}: {why}")
    roll = roll or Roll()
    it = new_item(T, u["code"], 7, ilvl=ilvl or max(u["lvl"], 1), rng=roll.rng)
    it.qdata = {"id": uid}
    it.props, extra = props_from_rows(T, u["props"], roll)
    return _finish(T, it, extra)


def build_set(T: ItemTables, sid: int, *, roll: Roll | None = None, ilvl: int | None = None) -> I.Item:
    si = T.setitem(sid)
    if si is None:
        raise ItemEditError(f"unknown set item #{sid}")
    ok, why = rows_supported(T, si["props"])
    if not ok:
        raise ItemEditError(f"{si['n']}: {why}")
    roll = roll or Roll()
    it = new_item(T, si["code"], 5, ilvl=ilvl or max(si["lvl"], 1), rng=roll.rng)
    it.qdata = {"id": sid}
    it.props, extra = props_from_rows(T, si["props"], roll)
    # Game-written v105 set items store no partial-set bonus lists (set mask 0): the game
    # applies the setitems.txt aprop bonuses itself. Verified on 9 game-written set items.
    ok, why = rows_supported(T, [r for lst in si["aprops"] for r in lst])
    if not ok:
        raise ItemEditError(f"{si['n']}: {why}")
    it.set_mask, it.set_props = 0, []
    return _finish(T, it, extra)


# ------------------------------------------------------------------ runewords / sockets
def runeword_options(T: ItemTables, query: str = "") -> list[dict]:
    q = (query or "").strip().lower()
    out = []
    for r in T.ext.get("runewords") or []:
        if not r["ok"] or not r["runes"]:
            continue
        if q and q not in r["n"].lower():
            continue
        ok, why = rows_supported(T, r["props"])
        if r["id"] is None:
            ok, why = False, "runeword id not found in the game's strings"
        out.append({"id": r["id"], "n": r["n"], "runes": r["runes"],
                    "rune_names": [T.name(x) for x in r["runes"]], "it": r["it"], "et": r["et"],
                    "ok": ok, "why": why})
    return out


def runeword_bases(T: ItemTables, rid: int) -> list[dict]:
    r = T.runeword(rid)
    if not r:
        return []
    n = len(r["runes"])
    out = []
    for code, it in T.items.items():
        if it["c"] not in ("armor", "weapon") or not _fits_types(T, code, r["it"], r["et"]):
            continue
        if T.max_sockets(code, 99) < n or T.quest_diff_bits(code):
            continue
        out.append({"code": code, "n": it["n"], "tier": it["tier"], "max": T.max_sockets(code, 99)})
    out.sort(key=lambda d: d["n"])
    return out


def build_runeword(T: ItemTables, rid: int, base_code: str, *, roll: Roll | None = None, ilvl: int = 85,
                   ethereal: bool = False, superior: bool = False, bonuses: dict | None = None) -> I.Item:
    """Runeword in a new base. `bonuses` = base choices for build_base (superior row and
    values, AutoMagic id, class skills, advanced properties)."""
    r = T.runeword(rid)
    if r is None or not r["ok"]:
        raise ItemEditError("unknown or disabled runeword")
    roll = roll or Roll()
    b = dict(bonuses or {})
    b["superior"] = superior or bool(b.get("superior"))
    base = build_base(T, base_code, ilvl=ilvl, ethereal=ethereal, roll=roll, **b)
    return make_runeword(T, base, rid, roll=roll)


def make_runeword(T: ItemTables, base: I.Item, rid: int, *, roll: Roll | None = None) -> I.Item:
    """Turn a normal/superior base (no socketed items) into the runeword: sockets are set to
    the rune count and the runes are inserted in order. Base properties are kept."""
    r = T.runeword(rid)
    if r is None or not r["ok"]:
        raise ItemEditError("unknown or disabled runeword")
    if r["id"] is None:
        raise ItemEditError(f"{r['n']}: runeword id not found in the game's strings")
    ok, why = rows_supported(T, r["props"])
    if not ok:
        raise ItemEditError(f"{r['n']}: {why}")
    code = base.code
    if base.quality not in (2, 3):
        raise ItemEditError("runewords need a normal or superior base")
    if base.runeword:
        raise ItemEditError("the item already is a runeword")
    if base.children:
        raise ItemEditError("remove the socketed items first")
    if not _fits_types(T, code, r["it"], r["et"]):
        raise ItemEditError(f"{r['n']} cannot be made in {T.name(code)}")
    n = len(r["runes"])
    if T.quest_diff_bits(code):
        raise ItemEditError("quest items cannot hold runewords")
    ilvl = base.ilvl or 1
    if T.max_sockets(code, ilvl) < n:
        raise ItemEditError(f"{T.name(code)} cannot have {n} sockets at item level {ilvl} "
                            f"(max {T.max_sockets(code, ilvl)})")
    if base.flags & I.F_SOCKETED and base.sockets and base.sockets != n:
        raise ItemEditError(f"{r['n']} needs exactly {n} sockets; the item has {base.sockets}")
    roll = roll or Roll()
    it = base.copy()
    it.flags |= I.F_RUNEWORD | I.F_SOCKETED
    it.sockets = n
    it.rw_id, it.rw_extra = r["id"], 5
    it.rw_props, _extra = props_from_rows(T, r["props"], roll)
    it.children = [I.build_item(T, rc, rng=roll.rng).with_location(I.MODE_SOCKETED, 0, i, 0, 0)
                   for i, rc in enumerate(r["runes"])]
    it.socketed_count = n
    return I.reencode(T, it)


def socket_into(T: ItemTables, parent: I.Item, child: I.Item) -> I.Item:
    """Return a copy of `parent` with `child` (gem, rune or jewel) in the next free socket."""
    if not parent.flags & I.F_SOCKETED or not parent.sockets:
        raise ItemEditError(f"{T.name(parent.code)} has no sockets")
    if parent.runeword:
        raise ItemEditError("runeword items cannot take more socketables")
    if T.quest_diff_bits(parent.code):
        raise ItemEditError("quest items keep only one bit for socketed items; not supported")
    if len(parent.children) >= parent.sockets:
        raise ItemEditError("all sockets are filled")
    if not (T.is_a(child.code, "gem") or T.is_a(child.code, "rune") or T.is_a(child.code, "jewl")):
        raise ItemEditError(f"{T.name(child.code)} cannot be socketed")
    if child.children:
        raise ItemEditError("that item has items in its own sockets")
    if not parent.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode; sockets cannot be changed")
    placed = child.with_location(I.MODE_SOCKETED, 0, len(parent.children), 0, 0)
    out = parent.copy(children=parent.children + [placed])
    out.socketed_count = len(out.children)
    return I.reencode(T, out)


def unsocket_last(T: ItemTables, parent: I.Item) -> tuple[I.Item, I.Item]:
    if parent.runeword:
        raise ItemEditError("runes cannot be removed from a runeword item")
    if not parent.children:
        raise ItemEditError("nothing is socketed")
    if not parent.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    child = parent.children[-1]
    out = parent.copy(children=parent.children[:-1])
    out.socketed_count = len(out.children)
    return I.reencode(T, out), child.with_location(I.MODE_STORED, 0, 0, 0, I.PAGE_INVENTORY)


# ------------------------------------------------------------------ property editing
EDITABLE_QUALITIES = (4, 6, 8)


def set_props(T: ItemTables, it: I.Item, props: list, *, allow_any: bool = False) -> I.Item:
    """Replace the property list of a magic / rare / crafted item (validated).
    allow_any: also normal / superior / set / unique items (non-standard, 'Advanced')."""
    if it.quality not in EDITABLE_QUALITIES and not (allow_any and it.quality in (2, 3, 5, 7)):
        raise ItemEditError("properties can be edited on magic, rare and crafted items only")
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    clean = []
    for sid, p, vals in props:
        validate_stat(T, int(sid), int(p), [int(v) for v in vals])
        clean.append((int(sid), int(p), [int(v) for v in vals]))
    clean.sort(key=lambda e: e[0])
    return I.reencode(T, it.copy(props=clean))


def editable_stats(T: ItemTables) -> list[dict]:
    """Stats offered in the 'add property' list: every stat with a save layout and a tooltip."""
    out = []
    partners = {n for grp in I.STAT_GROUPS.values() for n in grp}
    for k, s in T.stats.items():
        sid = int(k)
        if not s.get("b") or sid in partners or sid in (31, 72, 73, 194, 356):
            continue
        lo, hi, pmax = stat_range(T, sid)
        out.append({"id": sid, "s": s["s"], "lo": lo, "hi": hi, "pmax": pmax,
                    "n": len(I.STAT_GROUPS.get(sid, ())) + 1, "label": (s.get("ds") or s["s"])})
    out.sort(key=lambda d: d["label"].lower())
    return out


# ================================================================== v0.3.1: base items
# Class base bonuses come from two places in the game tables:
#  * AutoMagic.txt rows whose 'group' equals the base's "auto prefix" (Weapons/Armor.txt).
#    The chosen row is saved in the 11-bit class auto-affix field; its properties are in the
#    property list. Id = data-row index, counting a blank first row like MagicPrefix.txt;
#    a file without that blank row is counted from 1. (One game-written item to check against:
#    a Sacred Globe, ilvl 14, auto-affix 17, "+6 to Mana" -> row 16 "Snake's" 5-10.)
#  * ItemTypes.txt "StaffMods": the class whose single skills (+1..+3, up to 3 skills) a
#    normal/superior item of that type can carry, saved as item_singleskill (stat 107).
#    Checked on a game-written Warlock dagger (knife type, +1 to skill 395).
STAT_SINGLESKILL = 107
STAFF_MAX_SKILLS = 3
STAFF_MAX_LEVEL = 3
SUP_OFFSET, AUTO_OFFSET = 100, 200       # Roll.fixed keys for superior / automagic rows


def _automagic_base(T: ItemTables) -> int:
    am = T.ext.get("automagic") or []
    return 0 if am and am[0] is None else 1


def automagic_row(T: ItemTables, aid: int) -> dict | None:
    am = T.ext.get("automagic") or []
    i = aid - _automagic_base(T)
    return am[i] if 0 <= i < len(am) else None


def staff_class(T: ItemTables, code: str) -> str:
    info = T.get(code) or {}
    for t in (info.get("t"), info.get("t2")):
        sm = (T.types.get(t) or {}).get("sm") if t else ""
        if sm:
            return sm
    return ""


def class_skills(T: ItemTables, cls: str) -> list[dict]:
    out = []
    for k, v in (T.ext.get("skills") or {}).items():
        if cls and v.get("cls") == cls and v.get("page"):
            out.append({"id": int(k), "n": v["n"], "tree": v.get("page", 0), "rl": v.get("rl", 0)})
    out.sort(key=lambda d: (d["tree"], d["rl"], d["n"]))
    return out


def automagic_options(T: ItemTables, code: str, ilvl: int = 99) -> list[dict]:
    """AutoMagic rows of the base's group that can roll at this item level (v0.3.2: same
    affix-level window as magic affixes: level <= alvl <= maxlevel)."""
    info = T.get(code) or {}
    grp = info.get("ap") or 0
    if not grp:
        return []
    base = _automagic_base(T)
    alvl = affix_level(T, code, ilvl)
    out = []
    for i, a in enumerate(T.ext.get("automagic") or []):
        if not a or a["grp"] != grp or not a["mods"]:
            continue
        if not _fits_types(T, code, a["it"], a["et"]):
            continue
        if a.get("lv", 0) > alvl or (a.get("ml") and alvl > a["ml"]):
            continue
        ok, why = rows_supported(T, a["mods"])
        out.append({"id": i + base, "n": a["n"], "lv": a["lv"], "rl": a["rl"], "grp": grp, "ok": ok, "why": why,
                    "mods": [{"row": AUTO_OFFSET + j, "code": m[0], "par": m[1], "lo": min(m[2], m[3]),
                              "hi": max(m[2], m[3])} for j, m in enumerate(a["mods"])],
                    "desc": ", ".join(f"{m[0]} {m[2]}" + (f"-{m[3]}" if m[3] != m[2] else "") for m in a["mods"])})
    return out


def superior_category(T: ItemTables, code: str) -> str:
    info = T.get(code) or {}
    if info.get("c") == "weapon":
        for t, cat in (("scep", "scepter"), ("wand", "wand"), ("staf", "staff"), ("miss", "bow")):
            if T.is_a(code, t):
                return cat
        return "weapon"
    if info.get("c") == "armor":
        for t, cat in (("shld", "shield"), ("boot", "boots"), ("glov", "gloves"), ("belt", "belt")):
            if T.is_a(code, t):
                return cat
        return "armor"
    return ""


def superior_options(T: ItemTables, code: str) -> list[dict]:
    cat = superior_category(T, code)
    out = []
    for i, r in enumerate(T.ext.get("quality") or []):
        if not cat or cat not in r["cats"] or i > 7:
            continue
        ok, why = rows_supported(T, r["mods"])
        out.append({"id": i, "ok": ok, "why": why,
                    "mods": [{"row": SUP_OFFSET + j, "code": m[0], "par": m[1], "lo": min(m[2], m[3]),
                              "hi": max(m[2], m[3])} for j, m in enumerate(r["mods"])],
                    "desc": " + ".join(f"{m[0]} {m[2]}-{m[3]}" for m in r["mods"])})
    return out


def base_options(T: ItemTables, code: str, ilvl: int = 99) -> dict:
    """Everything the UI offers for a normal/superior base: game-legal choices only."""
    sm = staff_class(T, code)
    return {"auto": automagic_options(T, code, ilvl), "auto_group": (T.get(code) or {}).get("ap") or 0,
            "staff_class": sm, "staff_skills": class_skills(T, sm) if sm else [], "tree_names": [],
            "staff_max": STAFF_MAX_SKILLS, "staff_lvl": STAFF_MAX_LEVEL,
            "superior": superior_options(T, code), "superior_cat": superior_category(T, code),
            "max_sockets": T.max_sockets(code, 99), "eth_ok": (T.get(code) or {}).get("c") in ("armor", "weapon"),
            "has_quality_table": bool(T.ext.get("quality")), "has_automagic_table": bool(T.ext.get("automagic"))}


def _bonus_effects(T: ItemTables, code: str, *, superior: bool, sup_row, auto_id, staff, roll: Roll,
                   ilvl: int = 99) -> tuple[list, dict]:
    rows_eff: list = []
    used = {"sup_row": None, "auto_id": None}
    if superior and sup_row is not None and str(sup_row) != "":
        sup_row = int(sup_row)
        opts = {o["id"]: o for o in superior_options(T, code)}
        if sup_row not in opts:
            raise ItemEditError(f"superior row {sup_row} does not apply to {T.name(code)}")
        if not opts[sup_row]["ok"]:
            raise ItemEditError(opts[sup_row]["why"])
        mods = T.ext["quality"][sup_row]["mods"]
        for j, (c, par, mn, mx) in enumerate(mods):
            rows_eff += apply_property(T, c, par, mn, mx, roll, row=SUP_OFFSET + j)
        used["sup_row"] = sup_row
    if auto_id is not None and str(auto_id) != "":
        auto_id = int(auto_id)
        opts = {o["id"]: o for o in automagic_options(T, code, ilvl)}
        if auto_id not in opts:
            raise ItemEditError(f"AutoMagic #{auto_id} is not a legal base bonus for {T.name(code)}")
        if not opts[auto_id]["ok"]:
            raise ItemEditError(opts[auto_id]["why"])
        for j, (c, par, mn, mx) in enumerate(automagic_row(T, auto_id)["mods"]):
            rows_eff += apply_property(T, c, par, mn, mx, roll, row=AUTO_OFFSET + j)
        used["auto_id"] = auto_id
    staff = [(int(a), int(b)) for a, b in (staff or []) if int(b)]
    if staff:
        cls = staff_class(T, code)
        legal = {s["id"] for s in class_skills(T, cls)} if cls else set()
        if not legal:
            raise ItemEditError(f"{T.name(code)} cannot carry class skills (no StaffMods class for its type)")
        if len(staff) > STAFF_MAX_SKILLS:
            raise ItemEditError(f"at most {STAFF_MAX_SKILLS} class skills on a base item")
        if len({a for a, _ in staff}) != len(staff):
            raise ItemEditError("the same skill was chosen twice")
        for sid, lvl in staff:
            if sid not in legal:
                raise ItemEditError(f"{T.skill_name(sid)} is not a {cls} skill")
            if not 1 <= lvl <= STAFF_MAX_LEVEL:
                raise ItemEditError(f"class skill level must be 1..{STAFF_MAX_LEVEL}")
            rows_eff.append(("stat", STAT_SINGLESKILL, sid, lvl))
    return [e for e in rows_eff if e[0] == "stat"], used


def _extra_effects(T: ItemTables, extra) -> list:
    eff = []
    for sid, p, vals in extra or []:
        sid, p, vals = int(sid), int(p), [int(v) for v in vals]
        validate_stat(T, sid, p, vals)
        eff.append(("stat", sid, p, vals[0]))
        for n, v in zip(I.STAT_GROUPS.get(sid, ()), vals[1:]):
            eff.append(("stat", n, 0, v))
    return eff


def build_base(T: ItemTables, code: str, *, superior: bool = False, sup_row=None, auto_id=None,
               staff=(), extra=(), ilvl: int = 85, ethereal: bool = False, sockets: int = 0,
               roll: Roll | None = None) -> I.Item:
    """White (normal) or superior weapon/armor with game-legal base bonuses and optional
    advanced (non-standard) properties."""
    info = T.get(code)
    if info is None:
        raise ItemEditError(f"unknown item code {code!r}")
    if info["c"] not in ("armor", "weapon"):
        raise ItemEditError("normal / superior bases with bonuses are weapons and armor; use Misc for other items")
    if T.quest_diff_bits(code):
        raise ItemEditError("quest items are added from the Misc mode")
    roll = roll or Roll()
    it = new_item(T, code, 3 if superior else 2, ilvl=ilvl, ethereal=ethereal, sockets=int(sockets or 0), rng=roll.rng)
    eff, used = _bonus_effects(T, code, superior=superior, sup_row=sup_row, auto_id=auto_id, staff=staff, roll=roll,
                               ilvl=ilvl)
    if superior:
        it.qdata = {"file": used["sup_row"] or 0}
    if used["auto_id"] is not None:
        it.class_affix = used["auto_id"]
    it.props = assemble(T, eff + _extra_effects(T, extra))
    return I.reencode(T, it)


def _bonus_stats(T: ItemTables, code: str) -> set:
    """Stat ids that the base-bonus choices of this base can produce (replaced on re-apply)."""
    out = set()
    rows = [m for o in superior_options(T, code) for m in T.ext["quality"][o["id"]]["mods"]]
    rows += [m for o in automagic_options(T, code) for m in automagic_row(T, o["id"])["mods"]]
    for c, par, mn, mx in rows:
        try:
            for e in apply_property(T, c, par, mn, mx, Roll("max")):
                if e[0] == "stat":
                    out.add(e[1])
        except ItemEditError:
            pass
    return out


def current_bonuses(T: ItemTables, it: I.Item) -> dict:
    """Pre-fill for the item panel: what the item has now."""
    cls = staff_class(T, it.code)
    legal = {s["id"] for s in class_skills(T, cls)} if cls else set()
    staff = [(p, v[0]) for sid, p, v in (it.props or []) if sid == STAT_SINGLESKILL and p in legal]
    pv = {}
    for sid, p, v in it.props or []:
        pv.setdefault(sid, v[0])
    vals = {}
    row_sets = []
    if it.quality == 3 and isinstance(it.qdata, dict) and (T.ext.get("quality") or []):
        r = it.qdata.get("file", 0)
        if r < len(T.ext["quality"]):
            row_sets.append((SUP_OFFSET, T.ext["quality"][r]["mods"]))
    if it.class_affix is not None and automagic_row(T, it.class_affix):
        row_sets.append((AUTO_OFFSET, automagic_row(T, it.class_affix)["mods"]))
    for off, mods in row_sets:
        for j, (c, par, mn, mx) in enumerate(mods):
            try:
                eff = [e for e in apply_property(T, c, par, mn, mx, Roll("max")) if e[0] == "stat"]
            except ItemEditError:
                continue
            if eff and eff[0][1] in pv:
                vals[off + j] = pv[eff[0][1]]
    return {"superior": it.quality == 3, "sup_row": (it.qdata or {}).get("file") if it.quality == 3 else None,
            "auto_id": it.class_affix, "staff": staff, "vals": vals}


def apply_bonuses(T: ItemTables, it: I.Item, *, superior: bool, sup_row=None, auto_id=None, staff=(),
                  ethereal: bool | None = None, roll: Roll | None = None) -> I.Item:
    """Re-apply quality (normal/superior), base bonuses and ethereal on an existing
    normal/superior item (also a runeword base). Properties that are not base bonuses
    (e.g. advanced ones) are kept; identity, location and sockets are kept."""
    if it.quality not in (2, 3):
        raise ItemEditError("base bonuses apply to normal and superior items")
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    info = T.get(it.code)
    if info["c"] not in ("armor", "weapon"):
        raise ItemEditError("only weapons and armor have base bonuses")
    roll = roll or Roll()
    eff, used = _bonus_effects(T, it.code, superior=superior, sup_row=sup_row, auto_id=auto_id, staff=staff, roll=roll,
                               ilvl=it.ilvl or 99)
    replaced = _bonus_stats(T, it.code)
    cls = staff_class(T, it.code)
    legal = {s["id"] for s in class_skills(T, cls)} if cls else set()
    keep = [(sid, p, v) for sid, p, v in (it.props or [])
            if sid not in replaced and not (sid == STAT_SINGLESKILL and p in legal)]
    new = it.copy()
    new.quality = 3 if superior else 2
    if superior:
        new.qdata = {"file": used["sup_row"] or 0}
    else:
        kind = I.normal_data_kind(T, it.code)
        new.qdata = {"charm": {"charm_prefix": 0, "affix": 0}, "bodypart": {"monster": 0},
                     "spell": {"spell": 0}}.get(kind, {})
    new.class_affix = used["auto_id"]
    new.props = merge_props(T, keep, assemble(T, eff)) if (keep or eff) else []
    if ethereal is not None and bool(ethereal) != it.ethereal:
        new = _set_ethereal(T, new, bool(ethereal))
    return I.reencode(T, new)


def _set_ethereal(T: ItemTables, it: I.Item, on: bool) -> I.Item:
    info = T.get(it.code)
    if info["c"] not in ("armor", "weapon"):
        raise ItemEditError("only weapons and armor can be ethereal")
    new = it.copy()
    if on:
        new.flags |= I.F_ETHEREAL
        if new.defense:
            new.defense = new.defense * 3 // 2
        if new.max_dur:
            new.max_dur = new.max_dur // 2 + 1
            new.dur = min(new.dur or new.max_dur, new.max_dur)
    else:
        new.flags &= ~I.F_ETHEREAL
        if new.defense:
            new.defense = new.defense * 2 // 3
        if new.max_dur:
            md = info["dur"] if not info["nd"] else 0
            new.max_dur = md or new.max_dur
            new.dur = new.max_dur
    return new


def set_ethereal(T: ItemTables, it: I.Item, on: bool) -> I.Item:
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    if it.ethereal == bool(on):
        return it
    return I.reencode(T, _set_ethereal(T, it, bool(on)))


def set_sockets(T: ItemTables, it: I.Item, n: int) -> I.Item:
    """Change the socket count of a weapon/armor (not runewords; not below the filled count)."""
    n = int(n)
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    if it.runeword:
        raise ItemEditError("a runeword's sockets are fixed")
    if it.compact or (T.get(it.code) or {}).get("c") not in ("armor", "weapon"):
        raise ItemEditError("only weapons and armor have sockets")
    if T.quest_diff_bits(it.code):
        raise ItemEditError("quest items keep their sockets")
    mx = T.max_sockets(it.code, it.ilvl or 1)
    if not 0 <= n <= mx:
        raise ItemEditError(f"{T.name(it.code)} allows 0..{mx} sockets at item level {it.ilvl}")
    if n < len(it.children):
        raise ItemEditError("remove socketed items first")
    new = it.copy()
    props = [p for p in (new.props or []) if p[0] != 194]
    had194 = any(p[0] == 194 for p in (it.props or []))
    if n:
        new.flags |= I.F_SOCKETED
        new.sockets = n
        if had194 or it.quality in (4, 5, 6, 7, 8):
            props = merge_props(T, props, [(194, 0, [n])])
    else:
        new.flags &= ~I.F_SOCKETED
        new.sockets = None
    new.props = props
    return I.reencode(T, new)


def unsocket_at(T: ItemTables, parent: I.Item, index: int) -> tuple[I.Item, I.Item]:
    if parent.runeword:
        raise ItemEditError("runes cannot be removed from a runeword item")
    if not 0 <= index < len(parent.children):
        raise ItemEditError("no item in that socket")
    if not parent.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    kids = list(parent.children)
    child = kids.pop(index)
    kids = [k.with_location(I.MODE_SOCKETED, 0, i, 0, 0) for i, k in enumerate(kids)]
    out = parent.copy(children=kids)
    out.socketed_count = len(kids)
    return I.reencode(T, out), child.with_location(I.MODE_STORED, 0, 0, 0, I.PAGE_INVENTORY)


def duplicate(T: ItemTables, it: I.Item, rng: random.Random | None = None) -> I.Item:
    """A copy with fresh GUIDs (socketed items included), unplaced. Realm data is dropped
    (it looks like a per-item identity; items the editor builds carry none either)."""
    rng = rng or random.Random(secrets.randbits(64))
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode; it cannot be duplicated")

    def fresh(x: I.Item) -> I.Item:
        y = x.copy(children=[I.reencode(T, fresh(k)) for k in x.children])
        if not y.compact and y.guid is not None:
            y.guid = rng.getrandbits(32)
        y.realm = None
        return y
    new = fresh(it).with_location(I.MODE_STORED, 0, 0, 0, I.PAGE_INVENTORY)
    return I.reencode(T, new)


def runewords_for(T: ItemTables, it: I.Item) -> list[dict]:
    """Runewords that fit this item: type, rune count <= max sockets at its item level,
    and the exact count if it already has sockets."""
    if it.quality not in (2, 3) or it.runeword or it.children or T.quest_diff_bits(it.code):
        return []
    mx = T.max_sockets(it.code, it.ilvl or 1)
    have = it.sockets if it.flags & I.F_SOCKETED else 0
    out = []
    for o in runeword_options(T):
        n = len(o["runes"])
        if n > mx or (have and have != n) or not _fits_types(T, it.code, o["it"], o["et"]):
            continue
        out.append(o)
    return out


def reroll_fixed(T: ItemTables, it: I.Item, roll: Roll) -> I.Item:
    """Unique / set item: rebuild the property list from its table row with the given
    roll (typed values must stay in range). Identity, location, sockets are kept."""
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    if it.quality == 7:
        row = T.unique((it.qdata or {}).get("id", -1))
    elif it.quality == 5:
        row = T.setitem((it.qdata or {}).get("id", -1))
    else:
        raise ItemEditError("roll values apply to unique and set items")
    if row is None:
        raise ItemEditError("the item's table row is not loaded")
    ok, why = rows_supported(T, row["props"])
    if not ok:
        raise ItemEditError(why)
    props, _extra = props_from_rows(T, row["props"], roll)
    props = [p for p in props if p[0] != 194]
    old194 = [p for p in (it.props or []) if p[0] == 194]
    return I.reencode(T, it.copy(props=merge_props(T, props, old194) if old194 else props))


def reaffix(T: ItemTables, it: I.Item, *, prefix: int = 0, suffix: int = 0, name1: int = 0, name2: int = 0,
            affixes=None, roll: Roll | None = None, legal: bool = False) -> I.Item:
    """Magic / rare / crafted: choose new affixes (rebuilt from the tables, identity kept).
    For crafted items the extra (non-affix) properties are lost; re-add them afterwards."""
    if not it.exact:
        raise ItemEditError("this item uses fields the editor cannot re-encode")
    roll = roll or Roll()
    if it.quality == 4:
        tmp = build_magic(T, it.code, prefix, suffix, roll=roll, ilvl=it.ilvl or 85, legal=legal)
    elif it.quality in (6, 8):
        tmp = build_rare(T, it.code, name1, name2, list(affixes or []), crafted=it.quality == 8, roll=roll,
                         ilvl=it.ilvl or 85, legal=legal)
    else:
        raise ItemEditError("affixes apply to magic, rare and crafted items")
    props = [p for p in tmp.props if p[0] != 194] + [p for p in (it.props or []) if p[0] == 194]
    return I.reencode(T, it.copy(qdata=tmp.qdata, props=merge_props(T, [], props) if props else []))


# ================================================================== v0.3.2: drop-legal affixes
# What the game can actually roll on a base (MagicPrefix / MagicSuffix):
#  * itype1..7 must contain a type of the item's chain (ItemTypes Equiv1/Equiv2 parents,
#    e.g. lcha -> char -> misc), etype1..5 must not;
#  * spawnable = 1; rare = 1 for rare / crafted items;
#  * affix level 'level' <= the item's affix level (alvl) and, when set, alvl <= 'maxlevel';
#  * one affix per 'group'; magic = 1 prefix + 1 suffix; rare = 3 + 3, jewels 4 in total;
#    charms are magic only (rare charms do not exist).
# alvl (D2 / D2R item generation): qlvl = base level; ilvl capped at 99;
#   alvl = ilvl - qlvl // 2 if ilvl < 99 - qlvl // 2 else 2 * ilvl - 99   (then 1..99).
# Bases with a 'magic lvl' (wands, staves, orbs, circlets...) use alvl = ilvl + magic lvl.
def affix_level(T: ItemTables, code: str, ilvl: int) -> int:
    info = T.get(code) or {}
    q = int(info.get("lv") or 0)
    ilvl = max(1, min(99, int(ilvl)))
    if int(info.get("mlv") or 0) > 0:
        alvl = ilvl + int(info["mlv"])
    else:
        alvl = ilvl - q // 2 if ilvl < 99 - q // 2 else 2 * ilvl - 99
    return max(1, min(99, alvl))


def affix_why_not(T: ItemTables, code: str, a: dict, *, rare: bool, ilvl: int) -> str:
    """'' when the affix row can spawn on this base at this item level, else the reason."""
    if not a or not a.get("mods"):
        return "empty row"
    if not _fits_types(T, code, a["it"], a["et"]):
        return f"cannot roll on {T.name(code)} (item types)"
    if not a.get("sp"):
        return "not spawnable (spawnable = 0)"
    if rare and not a.get("rare"):
        return "magic only (rare = 0)"
    alvl = affix_level(T, code, ilvl)
    if a.get("lv", 0) > alvl:
        return f"affix level {a['lv']} > item affix level {alvl} (ilvl {ilvl})"
    if a.get("ml") and alvl > a["ml"]:
        return f"item affix level {alvl} > affix max level {a['ml']}"
    return ""


def legal_affix_options(T: ItemTables, code: str, kind: str, *, rare: bool = False, ilvl: int = 99,
                        unrestricted: bool = False, cls: str = "", skill_tabs: dict | None = None) -> list[dict]:
    """Affix choices for a base with rendered property text and per-mod value ranges.
    Default: only rows that can drop on that base at that item level. unrestricted=True lists
    every row of the type (flagged), like v0.3.1."""
    from . import itemtext as X
    out = []
    for idx, a in enumerate(T.ext.get(kind) or []):
        if idx == 0 or not a or not a.get("mods"):
            continue
        if not _fits_types(T, code, a["it"], a["et"]):
            continue
        why = affix_why_not(T, code, a, rare=rare, ilvl=ilvl)
        if why and not unrestricted:
            continue
        if cls and a.get("cls") and a["cls"] != cls:
            continue
        ok, bad = rows_supported(T, a["mods"])
        if not ok:
            continue
        try:
            props, _x = props_from_rows(T, a["mods"], Roll("max"))
            lines = X.prop_lines(T, props, skill_tabs)
        except ItemEditError:
            lines = []
        mods = []
        for j, (c, par, mn, mx) in enumerate(a["mods"]):
            lo, hi = sorted((int(mn), int(mx)))
            mods.append({"j": j, "code": c, "par": par, "lo": lo, "hi": hi, "var": lo != hi and c != "skilltab"
                         and not c.startswith("*")})
        rng = "; ".join(f"{m['code']} {m['lo']}" + (f"-{m['hi']}" if m["hi"] != m["lo"] else "") for m in mods)
        out.append({"id": idx, "n": a["n"], "lv": a["lv"], "ml": a.get("ml", 0), "rl": a["rl"], "grp": a["grp"],
                    "cls": a.get("cls", ""), "mods": mods, "lines": lines, "text": "; ".join(lines) or rng,
                    "ranges": rng, "legal": not why, "why": why, "ok": True, "desc": rng})
    out.sort(key=lambda o: (not o["legal"], o["text"].lower(), o["lv"]))
    return out


def check_legal(T: ItemTables, code: str, *, quality: int, prefixes: list[int], suffixes: list[int],
                ilvl: int) -> None:
    """Raise ItemEditError unless this affix combination can drop on this base."""
    rare = quality in (6, 8)
    if quality == 6 and T.is_a(code, "char"):
        raise ItemEditError("charms are magic only - rare charms do not exist in the game")
    p = [x for x in prefixes if x]
    s = [x for x in suffixes if x]
    if quality == 4 and (len(p) > 1 or len(s) > 1):
        raise ItemEditError("a magic item has at most 1 prefix and 1 suffix")
    if rare:
        if len(p) > 3 or len(s) > 3:
            raise ItemEditError("a rare item has at most 3 prefixes and 3 suffixes")
        if T.is_a(code, "jewl") and len(p) + len(s) > 4:
            raise ItemEditError("rare jewels have at most 4 affixes")
    groups = set()
    for kind, ids in (("prefix", p), ("suffix", s)):
        for i in ids:
            a = T.affix(kind, i)
            why = affix_why_not(T, code, a, rare=rare, ilvl=ilvl)
            if why:
                raise ItemEditError(f"'{(a or {}).get('n', i)}' cannot drop on {T.name(code)}: {why}")
            if a["grp"] and a["grp"] in groups:
                raise ItemEditError(f"'{a['n']}' is in the same affix group as another chosen affix")
            groups.add(a["grp"])


# ------------------------------------------------------------------ charms
CHARM_TYPES = (("scha", "Small"), ("mcha", "Large"), ("lcha", "Grand"))


def charm_bases(T: ItemTables) -> list[dict]:
    """The charm base for each size, from the tables (type scha / mcha / lcha)."""
    out = []
    for t, label in CHARM_TYPES:
        for code, info in T.items.items():
            if info.get("t") == t and info.get("sp", 1):
                out.append({"code": code, "type": t, "size": label, "n": T.name(code)})
                break
    return out


def unique_charms(T: ItemTables) -> list[dict]:
    return [o for o in unique_options(T, "") if o.get("code") and T.is_a(o["code"], "char")]


UNIQUE_CHARM_PRESETS = ("Hellfire Torch", "Annihilus", "Gheed's Fortune")


def unique_charm_presets(uniques: list[dict]) -> list[tuple[str, int]]:
    """Quick buttons: (label, unique row id) for Torch / Annihilus / Gheed's when the tables have them."""
    out = []
    for label in UNIQUE_CHARM_PRESETS:
        key = label.lower().replace("'", "")
        hit = next((u for u in uniques if u["n"].lower().replace("'", "") == key), None)
        if hit:
            out.append((label, hit["id"]))
    return out


def skilltab_affixes(T: ItemTables, code: str, *, ilvl: int = 99, skill_tabs: dict | None = None) -> list[dict]:
    """Every '+x to <class> <tab> Skills' prefix that can drop on this base, with class index
    and tab from the table param (param = 3 * class + tab, any number of classes)."""
    out = []
    for o in legal_affix_options(T, code, "prefix", ilvl=ilvl, skill_tabs=skill_tabs):
        for m in o["mods"]:
            if m["code"] == "skilltab" and str(m["par"]).strip().isdigit():
                tab = int(m["par"])
                out.append(o | {"class_i": tab // 3, "tab": tab % 3, "tab_id": tab})
                break
    out.sort(key=lambda o: o["tab_id"])
    return out


# presets: (label, size type, prefix property codes, suffix property codes)
CHARM_PRESETS = (
    ("Skiller GC", "lcha", ("skilltab",), ()),
    ("Skiller GC + life", "lcha", ("skilltab",), ("hp",)),
    ("3/20/20 SC", "scha", ("dmg-max", "att"), ("hp",)),
    ("5/20 SC (5 all res, 20 life)", "scha", ("res-all",), ("hp",)),
    ("20 life SC", "scha", (), ("hp",)),
    ("5 all res SC", "scha", ("res-all",), ()),
    ("7 MF SC", "scha", (), ("mag%",)),
)


def _best_affix(opts: list[dict], want: tuple, tab_id=None) -> int:
    best, score = 0, None
    for o in opts:
        codes = {m["code"] for m in o["mods"]}
        if not set(want) <= codes or len(codes) != len(set(want)):
            continue
        if tab_id is not None and not any(m["code"] == "skilltab" and str(m["par"]) == str(tab_id) for m in o["mods"]):
            continue
        sc = sum(m["hi"] for m in o["mods"])
        if score is None or sc > score:
            best, score = o["id"], sc
    return best


def charm_preset(T: ItemTables, label: str, *, tab_id: int | None = None, ilvl: int = 99) -> dict:
    """Base code + prefix/suffix ids for a preset (best legal roll at this item level)."""
    pre = next((p for p in CHARM_PRESETS if p[0] == label), None)
    if pre is None:
        raise ItemEditError(f"unknown preset {label!r}")
    _label, t, pw, sw = pre
    base = next((b["code"] for b in charm_bases(T) if b["type"] == t), None)
    if base is None:
        raise ItemEditError(f"no {t} charm in the tables")
    p = _best_affix(legal_affix_options(T, base, "prefix", ilvl=ilvl), pw, tab_id if "skilltab" in pw else None) if pw else 0
    s = _best_affix(legal_affix_options(T, base, "suffix", ilvl=ilvl), sw) if sw else 0
    if (pw and not p) or (sw and not s):
        raise ItemEditError(f"{label}: no matching legal affix in the tables at item level {ilvl}")
    return {"base": base, "prefix": p, "suffix": s}
