"""Equipped items, belt and mercenary placement rules (Milestone 3).

Locations in the save:
  equipped   mode 1, body = slot 1..12, x = slot, y 0, page 0
  belt       mode 2, x = belt slot 0..15 (row = x // 4, column = x % 4), page 0

The rules follow the game's item tables (itemtypes BodyLoc1/2, Class, Beltable,
weapons 2handed / 1or2handed, armor belt size). They are deliberately strict: when the
editor cannot tell that the game would accept a placement, it refuses.
"""
from __future__ import annotations

from .items import (BODY_LOCS, MODE_BELT, MODE_EQUIPPED, MODE_STORED, ItemBlock, ItemEditError, ItemTables,
                    Item, PAGE_INVENTORY)

SLOT_LOC = {1: "head", 2: "neck", 3: "tors", 4: "rarm", 5: "larm", 6: "rrin", 7: "lrin", 8: "belt",
            9: "feet", 10: "glov", 11: "rarm", 12: "larm"}
CLASS_CODES = {"Amazon": "ama", "Sorceress": "sor", "Necromancer": "nec", "Paladin": "pal",
               "Barbarian": "bar", "Druid": "dru", "Assassin": "ass", "Warlock": "war"}
# armor.txt "belt" column -> potion slots (rows x 4)
BELT_SLOTS = {0: 12, 1: 8, 2: 4, 3: 16, 4: 8, 5: 12, 6: 16}
NO_BELT_SLOTS = 4                       # without a belt the game gives one row
MERC_SLOTS = (1, 3, 4, 5)


# ------------------------------------------------------------------ type helpers
def _first_type_value(T: ItemTables, code: str, key: str):
    """Value of a type key on the item's type or the nearest ancestor that sets it."""
    info = T.get(code) or {}
    queue = [x for x in (info.get("t"), info.get("t2")) if x]
    seen = set()
    while queue:
        tc = queue.pop(0)
        if tc in seen:
            continue
        seen.add(tc)
        ty = T.types.get(tc) or {}
        v = ty.get(key)
        if v and v != ["", ""]:
            return v
        queue += [x for x in ty.get("eq", []) if x]
    return None


def body_locs(T: ItemTables, code: str) -> set[str]:
    v = _first_type_value(T, code, "bl")
    return {x for x in (v or []) if x}


def class_only(T: ItemTables, code: str) -> str:
    return _first_type_value(T, code, "cls") or ""


def beltable(T: ItemTables, code: str) -> bool:
    return bool(_first_type_value(T, code, "belt"))


def is_weapon(T: ItemTables, code: str) -> bool:
    return (T.get(code) or {}).get("c") == "weapon"


def is_quiver(T: ItemTables, code: str) -> bool:
    return T.is_a(code, "bowq") or T.is_a(code, "xboq")


def is_shield(T: ItemTables, code: str) -> bool:
    return T.is_a(code, "shld") if "shld" in T.types else T.is_a(code, "shie")


def two_handed(T: ItemTables, code: str, char_class: str) -> bool:
    info = T.get(code) or {}
    if not info.get("h2"):
        return False
    return not (info.get("h12") and char_class == "Barbarian")


def belt_capacity(T: ItemTables, blk: ItemBlock) -> int:
    belt = equipped(blk, "player").get(8)
    if belt is None:
        return NO_BELT_SLOTS
    return BELT_SLOTS.get(int((T.get(belt.code) or {}).get("bt") or 0), NO_BELT_SLOTS)


# ------------------------------------------------------------------ queries
def _items(blk: ItemBlock, who: str) -> list[Item]:
    if who == "merc":
        if blk.merc is None:
            raise ItemEditError("this save has no editable mercenary item list (no mercenary hired?)")
        return blk.merc
    return blk.player


def equipped(blk: ItemBlock, who: str = "player") -> dict[int, Item]:
    lst = blk.merc_items if who == "merc" else blk.player
    return {it.body: it for it in lst if it.mode == MODE_EQUIPPED}


def belt_items(blk: ItemBlock) -> dict[int, Item]:
    return {it.x: it for it in blk.player if it.mode == MODE_BELT}


def merc_act(merc_type: int) -> int | None:
    """Act of the hireling (community-documented hireling id ranges)."""
    if 0 <= merc_type <= 5:
        return 1
    if 6 <= merc_type <= 14:
        return 2
    if 15 <= merc_type <= 23:
        return 3
    if 24 <= merc_type <= 29:
        return 5
    return None


MERC_NAMES = {1: "Rogue Scout (Act 1)", 2: "Desert Mercenary (Act 2)", 3: "Iron Wolf (Act 3)",
              5: "Barbarian (Act 5)"}


# ------------------------------------------------------------------ rules
def check_equip(T: ItemTables, blk: ItemBlock, it: Item, slot: int, *, who: str = "player",
                char_class: str = "", merc_type: int | None = None) -> list[str]:
    """Raise ItemEditError if `it` cannot go into `slot`; return warnings otherwise."""
    warnings: list[str] = []
    if slot not in SLOT_LOC:
        raise ItemEditError("unknown equipment slot")
    info = T.get(it.code)
    if info is None:
        raise ItemEditError("unknown item")
    loc = SLOT_LOC[slot]
    if who == "merc" and slot not in MERC_SLOTS:
        raise ItemEditError("a mercenary can only wear a helm, body armor, a weapon and (Act 3) a shield")
    if loc not in body_locs(T, it.code):
        raise ItemEditError(f"{info['n']} cannot be worn in the {BODY_LOCS[slot]} slot")
    cur = {s: o for s, o in equipped(blk, who).items() if o.uid != it.uid}
    if slot in cur:
        raise ItemEditError(f"the {BODY_LOCS[slot]} slot is already occupied - unequip that item first")
    if who == "merc":
        if slot not in MERC_SLOTS:
            raise ItemEditError("a mercenary can only wear a helm, body armor, a weapon and (Act 3) a shield")
        cls = class_only(T, it.code)
        if cls:
            raise ItemEditError(f"{info['n']} is a class-specific item; mercenaries cannot use it")
        act = merc_act(merc_type if merc_type is not None else -1)
        if slot in (4, 5):
            _merc_hands(T, it, slot, act, warnings)
            other = cur.get(5 if slot == 4 else 4)
            if other is not None and slot == 4 and two_handed(T, it.code, "") and act == 3:
                raise ItemEditError("a two-handed weapon needs an empty shield hand")
        return warnings
    # player
    cls = class_only(T, it.code)
    if cls and cls != CLASS_CODES.get(char_class, "?"):
        raise ItemEditError(f"{info['n']} can only be used by another class")
    if slot in (4, 5, 11, 12):
        right_slot, left_slot = (4, 5) if slot in (4, 5) else (11, 12)
        right, left = cur.get(right_slot), cur.get(left_slot)
        if slot == right_slot:
            if not is_weapon(T, it.code):
                raise ItemEditError("the right hand holds the weapon; shields and quivers go in the left hand")
            if two_handed(T, it.code, char_class) and left is not None and \
                    not _quiver_matches(T, it.code, left.code):
                raise ItemEditError("a two-handed weapon needs the other hand empty (or a matching quiver for bows)")
        else:
            if is_weapon(T, it.code):
                if not _dual_wield_ok(T, it.code, right, char_class):
                    raise ItemEditError("only a Barbarian (any one-handed weapons) or an Assassin (two claws) "
                                        "can hold a weapon in each hand; put the weapon in the right hand")
            elif is_quiver(T, it.code):
                if right is not None and is_weapon(T, right.code) and not _quiver_matches(T, right.code, it.code):
                    raise ItemEditError("that quiver does not match the weapon (arrows for bows, bolts for crossbows)")
            if right is not None and two_handed(T, right.code, char_class) and \
                    not _quiver_matches(T, right.code, it.code):
                raise ItemEditError("the other hand holds a two-handed weapon")
    lvl = int(info.get("rl") or 0)
    if lvl > 1:
        warnings.append(f"base item requires level {lvl}")
    return warnings


def _quiver_matches(T, weapon_code: str, other_code: str) -> bool:
    if T.is_a(weapon_code, "bow") and T.is_a(other_code, "bowq"):
        return True
    if T.is_a(weapon_code, "xbow") and T.is_a(other_code, "xboq"):
        return True
    return False


def _dual_wield_ok(T, code: str, right: Item | None, char_class: str) -> bool:
    if char_class == "Barbarian":
        return not two_handed(T, code, char_class) and (right is None or not two_handed(T, right.code, char_class))
    if char_class == "Assassin":
        claw = T.is_a(code, "h2h")
        return claw and (right is None or T.is_a(right.code, "h2h"))
    return False


def _merc_hands(T, it: Item, slot: int, act: int | None, warnings: list[str]) -> None:
    code = it.code
    if act is None:
        warnings.append("unknown mercenary type - weapon rules could not be checked")
        if slot == 5 and is_weapon(T, code):
            raise ItemEditError("mercenaries hold one weapon")
        return
    if slot == 5:
        if act != 3 or not is_shield(T, code):
            raise ItemEditError("only the Act 3 mercenary can use a shield; the weapon goes in the right hand")
        return
    if not is_weapon(T, code):
        raise ItemEditError("the right hand holds the mercenary's weapon")
    ok = {1: lambda: T.is_a(code, "bow") and not T.is_a(code, "xbow"),
          2: lambda: T.is_a(code, "pole") or T.is_a(code, "spea"),
          3: lambda: T.is_a(code, "swor") and not two_handed(T, code, ""),
          5: lambda: T.is_a(code, "swor")}[act]()
    if not ok:
        need = {1: "bows", 2: "polearms and spears", 3: "one-handed swords", 5: "swords"}[act]
        raise ItemEditError(f"this mercenary can only use {need}")


# ------------------------------------------------------------------ edits
def _take(blk: ItemBlock, uid: int) -> tuple[Item, str]:
    it = blk.by_uid(uid)
    return it, blk.owner(uid)


def _put(blk: ItemBlock, old_who: str, new_who: str, uid: int, new: Item) -> Item:
    new.uid = uid
    if old_who == new_who:
        return blk.replace(uid, new)
    src, dst = _items(blk, old_who), _items(blk, new_who)
    src[:] = [o for o in src if o.uid != uid]
    dst.append(new)
    return new


def equip(T: ItemTables, blk: ItemBlock, uid: int, slot: int, *, who: str = "player", char_class: str = "",
          merc_type: int | None = None) -> tuple[Item, list[str]]:
    it, owner = _take(blk, uid)
    if it.mode not in (MODE_STORED, MODE_EQUIPPED):
        raise ItemEditError("only items in inventory, stash, cube or equipped can be equipped")
    if it.code == "box":
        raise ItemEditError("the Horadric Cube cannot be equipped")
    _items(blk, who)
    warnings = check_equip(T, blk, it, slot, who=who, char_class=char_class, merc_type=merc_type)
    moved = it.with_location(MODE_EQUIPPED, slot, slot, 0, 0)
    return _put(blk, owner, who, uid, moved), warnings


def unequip(T: ItemTables, blk: ItemBlock, uid: int, page: int = PAGE_INVENTORY) -> Item:
    """Equipped (player or merc) or belt item -> a free spot in the player's inventory/stash/cube."""
    it, owner = _take(blk, uid)
    if it.mode not in (MODE_EQUIPPED, MODE_BELT):
        raise ItemEditError("that item is not equipped or in the belt")
    if it.mode == MODE_EQUIPPED and it.body == 8 and owner == "player":
        extra = [b for b in belt_items(blk).values() if b.x >= NO_BELT_SLOTS]
        if extra:
            raise ItemEditError("empty the upper belt rows before removing the belt")
    blk._check_page(page, it.code)
    info = T.get(it.code) or {"w": 1, "h": 1}
    spot = blk.free_slot(T, page, info["w"], info["h"])
    if spot is None:
        raise ItemEditError(f"no free {info['w']}x{info['h']} space")
    moved = it.with_location(MODE_STORED, 0, spot[0], spot[1], page)
    return _put(blk, owner, "player", uid, moved)


def put_in_belt(T: ItemTables, blk: ItemBlock, uid: int, slot: int | None = None) -> Item:
    it, owner = _take(blk, uid)
    if owner != "player" or it.mode != MODE_STORED:
        raise ItemEditError("only items in the player's inventory, stash or cube can go into the belt")
    if not beltable(T, it.code):
        raise ItemEditError(f"{T.name(it.code)} cannot be placed in the belt (potions, scrolls and the like only)")
    if (it.quantity or 1) > 1 and (T.get(it.code) or {}).get("st"):
        raise ItemEditError("stacked items cannot go into the belt")
    cap = belt_capacity(T, blk)
    used = belt_items(blk)
    if slot is None:
        free = [s for s in range(cap) if s not in used]
        if not free:
            raise ItemEditError(f"the belt is full ({cap} slots)")
        slot = free[0]
    if not 0 <= slot < cap:
        raise ItemEditError(f"belt slot must be 1..{cap} with the current belt")
    if slot in used:
        raise ItemEditError("that belt slot is occupied")
    moved = it.with_location(MODE_BELT, 0, slot, 0, 0)
    return blk.replace(uid, moved)


def check_layout(T: ItemTables, blk: ItemBlock, char_class: str, merc_type: int | None = None) -> list[str]:
    """Problems with the current equipped/belt layout (for display; game-written saves should be clean)."""
    out = []
    for who in ("player", "merc") if blk.merc is not None else ("player",):
        eq = equipped(blk, who)
        for slot, it in eq.items():
            loc = SLOT_LOC.get(slot)
            if loc is None or loc not in body_locs(T, it.code):
                out.append(f"{who}: {T.name(it.code)} in an unexpected slot {slot}")
    cap = belt_capacity(T, blk)
    for x in belt_items(blk):
        if x >= cap:
            out.append(f"belt slot {x + 1} is beyond the belt's {cap} slots")
    return out
