"""Readable item names and property lines (display only; never used for writing).

ItemStatCost descriptions in D2R are printf-style strings ("%+d to Strength",
"%d%% Chance to cast level %d %s on attack"); this module fills them in.
"""
from __future__ import annotations

import re

from .items import QUALITIES, Item, ItemTables

_SPEC = re.compile(r"%(\+?)(d|s|i|%)")
CLASS_NAMES = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin", "Warlock"]


def _fmt(fmt: str, args: list) -> str:
    args = list(args)

    def sub(m):
        if m.group(2) == "%":
            return "%"
        v = args.pop(0) if args else ""
        if m.group(2) in ("d", "i"):
            try:
                v = int(v)
            except (TypeError, ValueError):
                return str(v)
            return f"{v:+d}" if m.group(1) else str(v)
        return str(v)
    try:
        return _SPEC.sub(sub, fmt)
    except Exception:  # noqa: BLE001 - display only
        return fmt


_RANGES = {21: "Damage", 23: "Damage", 159: "Damage", 48: "Fire Damage", 50: "Lightning Damage",
           52: "Magic Damage", 54: "Cold Damage"}


def prop_line(T: ItemTables, sid: int, param: int, vals: list[int], skill_tabs: dict | None = None) -> str:
    s = T.stat(sid) or {}
    name = s.get("s") or f"stat {sid}"
    v = vals[0] if vals else 0
    df = int(s.get("df") or 0)
    fmt = s.get("ds") if v >= 0 or not s.get("dn") else s.get("dn")
    fmt = fmt or ""
    d2 = s.get("d2") or ""
    try:
        if sid == 57 and len(vals) >= 3:
            ln = vals[2] or 1
            lo, hi = round(vals[0] * ln / 256), round(vals[1] * ln / 256)
            rng = f"{lo}-{hi}" if lo != hi else f"{lo}"
            return f"Adds {rng} Poison Damage over {ln / 25:g} Seconds"
        if sid == 54 and len(vals) >= 3:
            lo, hi = vals[0], vals[1]
            return f"Adds {lo}-{hi} Cold Damage ({vals[2] / 25:g}s chill)" if lo != hi else \
                f"+{lo} Cold Damage ({vals[2] / 25:g}s chill)"
        if sid == 17:
            return f"+{v}% Enhanced Damage"
        if sid in _RANGES and len(vals) >= 2:
            lo, hi = vals[0], vals[1]
            return f"Adds {lo}-{hi} {_RANGES[sid]}".replace("  ", " ").strip() if lo != hi else \
                f"+{lo} {_RANGES[sid]}".strip()
        if df == 15:                                    # chance to cast
            return _fmt(fmt, [v, param & 63, T.skill_name(param >> 6)]) or f"{name}"
        if df == 24:                                    # charges
            return _fmt(fmt, [param & 63, T.skill_name(param >> 6), v & 255, v >> 8])
        if df == 16:                                    # aura
            return _fmt(fmt, [v, T.skill_name(param)])
        if df == 27:                                    # +x to skill (class only)
            sk = (T.ext.get("skills") or {}).get(str(param)) or {}
            cls = {"ama": 0, "sor": 1, "nec": 2, "pal": 3, "bar": 4, "dru": 5, "ass": 6, "war": 7}.get(sk.get("cls"))
            return _fmt(fmt, [v, T.skill_name(param), f"({CLASS_NAMES[cls]} Only)" if cls is not None else ""])
        if df == 28:
            return _fmt(fmt, [v, T.skill_name(param)])
        if df == 13:                                    # class skills: string per class
            cls = CLASS_NAMES[param] if 0 <= param < len(CLASS_NAMES) else f"class {param}"
            return f"{v:+d} to {cls} Skill Levels"
        if df == 14:                                    # skill tab
            cls_i, tab = param // 8, param % 8
            cls = CLASS_NAMES[cls_i] if 0 <= cls_i < len(CLASS_NAMES) else f"class {cls_i}"
            tabs = (skill_tabs or {}).get(cls) or []
            if 0 <= tab < len(tabs) and tabs[tab]:
                return _fmt(tabs[tab], [v]) + f" ({cls} Only)"
            return f"{v:+d} to {cls} skill tree {tab + 1} ({cls} Only)"
        if "Based on Character Level" in d2:
            per = v / 8
            return _fmt(fmt.replace("%+d", "+{}").replace("%d", "{}"), []).format(f"{per:g}/level") + " " + d2
        if fmt:
            n = len([m for m in _SPEC.finditer(fmt) if m.group(2) != "%"])
            out = _fmt(fmt, ([v] + list(vals[1:]))[:max(n, 1)])
            return (out + (" " + d2 if d2 else "")).strip()
    except Exception:  # noqa: BLE001
        pass
    extra = f" [{param}]" if param else ""
    return f"{name}{extra}: {', '.join(str(x) for x in vals)}"


_RES = (39, 41, 43, 45)          # fire / lightning / cold / poison resist
_DUP_DMG = {22: (24, 160), 21: (23, 159)}   # max / min damage: secondary + throw copies


def prop_lines(T: ItemTables, props: list, skill_tabs: dict | None = None) -> list[str]:
    """Display lines like the game's tooltip: equal four resistances -> 'All Resistances +N';
    the secondary / throw copies of +min / +max damage are not repeated."""
    props = list(props)
    val = {sid: v[0] for sid, _p, v in props if v}
    hide, extra = set(), []
    if all(r in val for r in _RES) and len({val[r] for r in _RES}) == 1:
        hide |= set(_RES)
        extra.append(f"All Resistances {val[39]:+d}")
    for main, copies in _DUP_DMG.items():
        if main in val:
            hide |= {c for c in copies if val.get(c) == val[main]}
    order = sorted((p for p in props if p[0] not in hide), key=lambda p: -int((T.stat(p[0]) or {}).get("dp") or 0))
    return [prop_line(T, sid, param, vals, skill_tabs) for sid, param, vals in order] + extra


def item_name(T: ItemTables, it: Item) -> tuple[str, str]:
    """(title, subtitle) as the game would show them (best effort)."""
    base = T.name(it.code)
    q, d = it.quality, it.qdata or {}
    title = base
    try:
        if it.runeword and T.runeword(it.rw_id or 0):
            title = T.runeword(it.rw_id)["n"]
            return (f"{it.pname}'s " if it.pname else "") + title, base
        if q == 4:
            p = T.affix("prefix", d.get("prefix", 0) or 0)
            sf = T.affix("suffix", d.get("suffix", 0) or 0)
            title = " ".join(x for x in ((p or {}).get("n"), base, (sf or {}).get("n")) if x)
        elif q in (6, 8):
            n1, n2 = T.rare_name(d.get("name1", 0) or 0), T.rare_name(d.get("name2", 0) or 0)
            if n1 or n2:
                return (f"{it.pname}'s " if it.pname else "") + " ".join(x for x in (n1, n2) if x), base
        elif q == 7:
            u = T.unique(d.get("id", -1))
            if u:
                return (f"{it.pname}'s " if it.pname else "") + u["n"], base
        elif q == 5:
            si = T.setitem(d.get("id", -1))
            if si:
                return (f"{it.pname}'s " if it.pname else "") + si["n"], si.get("sn") or base
        elif q == 1:
            title = f"Low Quality {base}"
        elif q == 3:
            title = f"Superior {base}"
    except Exception:  # noqa: BLE001
        pass
    return (f"{it.pname}'s " if it.pname else "") + title, ""


def quality_class(it: Item) -> str:
    if it.runeword:
        return "q-rw"
    return {1: "q-low", 3: "q-sup", 4: "q-magic", 5: "q-set", 6: "q-rare", 7: "q-unique", 8: "q-craft"}.get(
        it.quality or 2, "q-normal")


def quality_name(it: Item) -> str:
    return "Runeword" if it.runeword else QUALITIES.get(it.quality or 2, "Normal")
