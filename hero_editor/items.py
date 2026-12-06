"""v105 (D2R 3.x / Reign of the Warlock) item lists: lossless reader + minimal writer.

Design (safety first):
  * Every item keeps the exact bytes it was read from (`raw`, its own byte-aligned
    record; socketed children are separate records that follow it). Untouched
    items are written back from `raw`, never re-encoded, so they are bit-exact.
  * The reader decodes every field only to find where an item ends. After the
    player list the next bytes MUST be the corpse list 'JM'; everything from
    there on (corpse, mercenary 'jf', golem 'kf', RotW follower 'lf' block) is
    kept verbatim as `rest` and is never modified by the editor.
  * Anything the reader does not fully understand (ears, ground items, gold
    objects, compact items with chronicle data, unknown stats, non-zero
    padding) raises ItemParseError -> the item list is shown read-only
    and the editor refuses item edits for that character.
  * Moving an item only rewrites its 18 location bits (mode/body/x/y/page).
  * New items are built by `build_item`, then re-read through the same reader;
    the result must decode to exactly what was requested.

Bit layout implemented (cross-checked against d2rmm-d2s (dschu012 fork, MIT),
d2savior (MIT) and d2r-horadric-tools (MIT); see TESTING.md):
  flags 32 | version 3 | mode 3 | body 4 | x 4 | y 4 | page 3 | code (Huffman, 4 chars)
  compact: [quest difficulty, stat 356 bits, if quest && questdiffcheck] realm 1 [+128]
           [chronicle -> unsupported] | adv-stash flag 1 [+8] | align
  full:    sockets-used 3 (quest: qdiff + 1) | guid 32 | ilvl 7 | quality 4 | gfx 1[+3] |
           class 1[+11] | quality data | [runeword 16] | [personal name 8-bit chars]
           | [tome/scroll 5 | body part 10 | normal charm 12 (normal quality only)]
           | realm 1 [+128] | [armor: defense] | [armor/weapon: maxdur, dur if maxdur>0]
           | qty flag 1 [+9] | [socketed: sockets 4] | [set: 5 list flags]
           | props 0x1FF | [set lists] | [runeword list] | [chronicle] | adv-stash 1 [+8] | align
"""
from __future__ import annotations

import random
import secrets
import struct
from dataclasses import dataclass, field

# ------------------------------------------------------------------ constants
HUFFMAN = {' ': (1, 2), '0': (223, 8), '1': (31, 7), '2': (12, 6), '3': (91, 7), '4': (95, 8),
           '5': (104, 8), '6': (123, 7), '7': (30, 5), '8': (8, 6), '9': (14, 5), 'a': (15, 5),
           'b': (10, 4), 'c': (2, 5), 'd': (35, 6), 'e': (3, 6), 'f': (50, 6), 'g': (11, 5),
           'h': (24, 5), 'i': (63, 7), 'j': (232, 9), 'k': (18, 6), 'l': (23, 5), 'm': (22, 5),
           'n': (44, 6), 'o': (127, 7), 'p': (19, 5), 'q': (155, 8), 'r': (7, 5), 's': (4, 4),
           't': (6, 5), 'u': (16, 5), 'v': (59, 7), 'w': (0, 5), 'x': (28, 5), 'y': (40, 7),
           'z': (27, 8)}
_HUFF_DEC = {(bits, val): ch for ch, (val, bits) in HUFFMAN.items()}

F_IDENTIFIED = 1 << 4
F_SOCKETED = 1 << 11
F_NEW = 1 << 13
F_EAR = 1 << 16
F_STARTER = 1 << 17
F_COMPACT = 1 << 21
F_ETHEREAL = 1 << 22
F_ALWAYS = 1 << 23
F_PERSONALIZED = 1 << 24
F_RUNEWORD = 1 << 26
F_LOWQ_GAMBLE = 1 << 25
F_CHRONICLE = 1 << 28
F_CHRONICLE_COMPACT = 1 << 29

LOC_BIT = 35          # mode(3) body(4) x(4) y(4) page(3) = bits 35..52
MODE_STORED, MODE_EQUIPPED, MODE_BELT, MODE_CURSOR, MODE_SOCKETED = 0, 1, 2, 4, 6
PAGE_INVENTORY, PAGE_CUBE, PAGE_STASH = 1, 4, 5
GRIDS = {PAGE_INVENTORY: ("Inventory", 10, 4), PAGE_STASH: ("Personal stash", 10, 10),
         PAGE_CUBE: ("Horadric Cube", 3, 4)}
PAGE_KEYS = {"inventory": PAGE_INVENTORY, "stash": PAGE_STASH, "cube": PAGE_CUBE}
BODY_LOCS = {1: "Head", 2: "Amulet", 3: "Body armor", 4: "Right hand", 5: "Left hand",
             6: "Right ring", 7: "Left ring", 8: "Belt", 9: "Boots", 10: "Gloves",
             11: "Right hand (swap)", 12: "Left hand (swap)"}
QUALITIES = {1: "Low quality", 2: "Normal", 3: "Superior", 4: "Magic", 5: "Set", 6: "Rare",
             7: "Unique", 8: "Crafted", 9: "Tempered"}
# stats stored as one id followed by the values of the next ids
STAT_GROUPS = {17: (18,), 48: (49,), 50: (51,), 52: (53,), 54: (55, 56), 57: (58, 59)}
CUBE_CODE = "box"
MAX_QTY_BITS = 9
REALM_BITS = 128      # realm data block: every item of a Steam-build save carries one (kept verbatim)


class ItemParseError(ValueError):
    """The item list contains something this editor cannot read losslessly."""


class ItemEditError(ValueError):
    """A requested item edit is not allowed."""


# ------------------------------------------------------------------ bit io
class BitReader:
    def __init__(self, buf: bytes, bitpos: int = 0):
        self.buf, self.pos = buf, bitpos

    def read(self, n: int) -> int:
        if n <= 0:
            return 0
        end = self.pos + n
        if (end + 7) // 8 > len(self.buf):
            raise ItemParseError("item data truncated")
        v = 0
        for i in range(n):
            b, bi = divmod(self.pos + i, 8)
            v |= ((self.buf[b] >> bi) & 1) << i
        self.pos = end
        return v

    def huffman_code(self) -> str:
        out = ""
        for _ in range(4):
            v = length = 0
            while True:
                v |= self.read(1) << length
                length += 1
                ch = _HUFF_DEC.get((length, v))
                if ch is not None:
                    out += ch
                    break
                if length > 9:
                    raise ItemParseError("invalid Huffman item code")
        return out


class BitWriter:
    def __init__(self):
        self.bits: list[int] = []

    def write(self, value: int, n: int) -> None:
        if value < 0 or value >= (1 << n):
            raise ItemEditError(f"value {value} does not fit in {n} bits")
        self.bits.extend((value >> i) & 1 for i in range(n))

    def huffman_code(self, code: str) -> None:
        code = (code + "    ")[:4] if len(code) < 4 else code
        if len(code) != 4 or any(ch not in HUFFMAN for ch in code):
            raise ItemEditError(f"item code {code!r} cannot be Huffman-encoded")
        for ch in code:
            v, n = HUFFMAN[ch]
            self.write(v, n)

    def to_bytes(self) -> bytes:
        bits = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, len(bits), 8))


def _get_bits(buf: bytes, pos: int, n: int) -> int:
    return BitReader(buf, pos).read(n)


def _set_bits(buf: bytearray, pos: int, n: int, value: int) -> None:
    for i in range(n):
        b, bi = divmod(pos + i, 8)
        if (value >> i) & 1:
            buf[b] |= 1 << bi
        else:
            buf[b] &= ~(1 << bi) & 0xFF


# ------------------------------------------------------------------ tables
class ItemTables:
    def __init__(self, block: dict):
        self.items: dict[str, dict] = block["items"]
        self.types: dict[str, dict] = block["types"]
        self.stats: dict[str, dict] = block["stats"]
        self.ext: dict = block.get("ext") or {}
        self.ext_problems: list[str] = list(block.get("ext_problems") or [])
        self._anc: dict[str, set[str]] = {}
        self._stat_by_name = {v["s"].lower(): int(k) for k, v in self.stats.items() if v.get("s")}
        self._skill_by_name = {v["k"].lower(): int(k) for k, v in (self.ext.get("skills") or {}).items()}

    # ---- Milestone 3 lookups (all optional: None/[] when the table was not extracted)
    def has(self, *names: str) -> bool:
        return all(self.ext.get(n) for n in names)

    def stat_id(self, name: str) -> int | None:
        return self._stat_by_name.get((name or "").lower())

    def skill_id(self, ref) -> int | None:
        """Skill reference from a table 'par' column: a number or a skills.txt name."""
        ref = str(ref or "").strip()
        if not ref:
            return None
        if ref.lstrip("-").isdigit():
            return int(ref)
        return self._skill_by_name.get(ref.lower())

    def skill_name(self, sid: int) -> str:
        s = (self.ext.get("skills") or {}).get(str(sid))
        return s["n"] if s else f"skill #{sid}"

    def affix(self, kind: str, idx: int) -> dict | None:
        lst = self.ext.get(kind) or []
        return lst[idx] if 0 < idx < len(lst) else None

    def unique(self, idx: int) -> dict | None:
        lst = self.ext.get("uniques") or []
        return lst[idx] if 0 <= idx < len(lst) else None

    def setitem(self, idx: int) -> dict | None:
        lst = self.ext.get("setitems") or []
        return lst[idx] if 0 <= idx < len(lst) else None

    def runeword(self, rid: int) -> dict | None:
        for r in self.ext.get("runewords") or []:
            if r["id"] == rid:
                return r
        return None

    def rare_name(self, idx: int) -> str | None:
        lst = self.ext.get("rare_names") or []
        return lst[idx]["n"] if 0 < idx < len(lst) and lst[idx] else None

    def get(self, code: str) -> dict | None:
        return self.items.get(code.strip())

    def ancestors(self, type_code: str) -> set[str]:
        if type_code in self._anc:
            return self._anc[type_code]
        seen, todo = set(), [type_code]
        while todo:
            t = todo.pop()
            if not t or t in seen:
                continue
            seen.add(t)
            todo.extend(self.types.get(t, {}).get("eq", []))
        self._anc[type_code] = seen
        return seen

    def is_a(self, code: str, type_code: str) -> bool:
        it = self.get(code)
        if not it:
            return False
        return type_code in self.ancestors(it["t"]) or type_code in self.ancestors(it["t2"])

    def stat(self, sid: int) -> dict:
        s = self.stats.get(str(sid))
        if not s or not s.get("b"):
            raise ItemParseError(f"stat {sid} has no save layout in itemstatcost")
        return s

    def name(self, code: str) -> str:
        it = self.get(code)
        return it["n"] if it else f"Unknown item '{code.strip()}'"

    def quest_diff_bits(self, code: str) -> int:
        it = self.get(code)
        if it and it["q"] > 0 and it["qd"]:
            return self.stat(356)["b"]
        return 0

    def max_sockets(self, code: str, ilvl: int) -> int:
        it = self.get(code)
        if not it or it["c"] not in ("armor", "weapon"):
            return 0
        t = self.types.get(it["t"])
        if not t:
            return 0
        ms, mt = t["ms"], t["mt"]
        by_level = ms[0] if ilvl <= mt[0] else (ms[1] if ilvl <= mt[1] else ms[2])
        return max(0, min(it["gs"], by_level, 6))


# ------------------------------------------------------------------ item model
@dataclass
class Item:
    raw: bytes                       # exact bytes this record was read from / encoded to
    flags: int
    version: int
    mode: int
    body: int
    x: int
    y: int
    page: int
    code: str
    compact: bool
    socketed_count: int = 0          # number of child records that follow
    guid: int | None = None
    ilvl: int | None = None
    quality: int | None = None
    quest_difficulty: int | None = None
    gfx: int | None = None           # alternate graphic index (3 bits) if present
    class_affix: int | None = None   # class-specific auto affix (11 bits) if present
    qdata: dict = field(default_factory=dict)   # quality specific ids, see _read_qdata
    rw_id: int | None = None         # runeword id (12 bits) ...
    rw_extra: int = 0                # ... + 4 bits (5 in game-written items)
    pname: bytes = b""               # personalized name (8-bit chars)
    defense: int | None = None
    max_dur: int | None = None
    dur: int | None = None
    quantity: int | None = None
    quantity_bitpos: int | None = None   # bit offset of the 9-bit quantity inside raw
    sockets: int | None = None
    set_mask: int = 0
    props: list = field(default_factory=list)       # [(stat id, param, [values])]
    set_props: list = field(default_factory=list)   # one property list per set_mask bit
    rw_props: list | None = None
    chronicle: tuple | None = None   # raw chronicle words, preserved
    realm: int | None = None         # realm data (REALM_BITS) if present, preserved
    adv: int | None = None           # advanced-stash stack size (8 bits) if present
    children: list["Item"] = field(default_factory=list)
    uid: int = 0                     # editor-side identity, not saved
    exact: bool = True               # encode(fields) == raw (checked at read time)

    @property
    def ethereal(self) -> bool:
        return bool(self.flags & F_ETHEREAL)

    @property
    def runeword(self) -> bool:
        return bool(self.flags & F_RUNEWORD)

    def serialize(self) -> bytes:
        return self.raw + b"".join(ch.serialize() for ch in self.children)

    def copy(self, **changes) -> "Item":
        d = {**self.__dict__}
        for k in ("qdata",):
            d[k] = dict(d[k])
        for k in ("props", "set_props", "children"):
            d[k] = list(d[k])
        d.update(changes)
        return Item(**d)

    def with_location(self, mode: int, body: int, x: int, y: int, page: int) -> "Item":
        buf = bytearray(self.raw)
        for off, n, v in ((0, 3, mode), (3, 4, body), (7, 4, x), (11, 4, y), (15, 3, page)):
            _set_bits(buf, LOC_BIT + off, n, v)
        return self.copy(raw=bytes(buf), mode=mode, body=body, x=x, y=y, page=page)


def _read_props(r: BitReader, t: ItemTables) -> list:
    props = []
    for _ in range(512):
        sid = r.read(9)
        if sid == 0x1FF:
            return props
        s = t.stat(sid)
        param = r.read(s["p"]) if s["p"] else 0
        vals = [r.read(s["b"]) - (0 if s["e"] == 3 else s["a"])]
        for nxt in STAT_GROUPS.get(sid, ()):
            ns = t.stat(nxt)
            vals.append(r.read(ns["b"]) - ns["a"])
        props.append((sid, param, vals))
    raise ItemParseError("property list has no terminator")


def _write_props(w: "BitWriter", t: ItemTables, props: list) -> None:
    for sid, param, vals in props:
        s = t.stat(sid)
        group = STAT_GROUPS.get(sid, ())
        if len(vals) != 1 + len(group):
            raise ItemEditError(f"stat {sid} needs {1 + len(group)} values")
        w.write(sid, 9)
        if s["p"]:
            w.write(param, s["p"])
        elif param:
            raise ItemEditError(f"stat {sid} ({s['s']}) takes no parameter")
        w.write(vals[0] + (0 if s["e"] == 3 else s["a"]), s["b"])
        for nxt, v in zip(group, vals[1:]):
            ns = t.stat(nxt)
            w.write(v + ns["a"], ns["b"])
    w.write(0x1FF, 9)


def normal_data_kind(t: ItemTables, code: str) -> str | None:
    """Which extra field a normal-quality item of this type carries."""
    if t.is_a(code, "char"):
        return "charm"
    if t.is_a(code, "body") and not t.is_a(code, "play"):
        return "bodypart"
    if t.is_a(code, "book") or t.is_a(code, "scro"):
        return "spell"
    return None


def _read_qdata(r: BitReader, t: ItemTables, code: str, q: int) -> dict:
    if q in (1, 3):
        return {"file": r.read(3)}
    if q == 2:
        kind = normal_data_kind(t, code)
        if kind == "charm":
            has_prefix = r.read(1)
            return {"charm_prefix": has_prefix, "affix": r.read(11)}
        if kind == "bodypart":
            return {"monster": r.read(10)}
        if kind == "spell":
            return {"spell": r.read(5)}
        return {}
    if q == 4:
        return {"prefix": r.read(11), "suffix": r.read(11)}
    if q in (5, 7):
        return {"id": r.read(12)}
    if q in (6, 8):
        d = {"name1": r.read(8), "name2": r.read(8), "affixes": []}
        for _ in range(6):                      # prefix, suffix, prefix, suffix, prefix, suffix
            d["affixes"].append(r.read(11) if r.read(1) else 0)
        return d
    if q == 9:
        return {"name1": r.read(8), "name2": r.read(8)}
    raise ItemParseError(f"unknown item quality {q}")


def _write_qdata(w: "BitWriter", t: ItemTables, code: str, q: int, d: dict) -> None:
    if q in (1, 3):
        w.write(d.get("file", 0), 3)
    elif q == 2:
        kind = normal_data_kind(t, code)
        if kind == "charm":
            w.write(d.get("charm_prefix", 0), 1)
            w.write(d.get("affix", 0), 11)
        elif kind == "bodypart":
            w.write(d.get("monster", 0), 10)
        elif kind == "spell":
            w.write(d.get("spell", 0), 5)
    elif q == 4:
        w.write(d.get("prefix", 0), 11)
        w.write(d.get("suffix", 0), 11)
    elif q in (5, 7):
        w.write(d["id"], 12)
    elif q in (6, 8):
        w.write(d.get("name1", 0), 8)
        w.write(d.get("name2", 0), 8)
        aff = list(d.get("affixes", [])) + [0] * 6
        for a in aff[:6]:
            w.write(1 if a else 0, 1)
            if a:
                w.write(a, 11)
    elif q == 9:
        w.write(d.get("name1", 0), 8)
        w.write(d.get("name2", 0), 8)
    else:
        raise ItemEditError(f"unknown item quality {q}")


def read_item(buf: bytes, byte_pos: int, t: ItemTables, child: bool = False) -> tuple[Item, int]:
    """Read one item record (+ its socketed children). Returns (item, next byte pos)."""
    r = BitReader(buf, byte_pos * 8)
    flags = r.read(32)
    version = r.read(3)
    mode, body, x, y, page = r.read(3), r.read(4), r.read(4), r.read(4), r.read(3)
    if flags & F_EAR:
        raise ItemParseError("ear items are not supported")
    if flags & F_LOWQ_GAMBLE:
        raise ItemParseError("gamble-window items are not supported")
    if mode in (3, 5):
        raise ItemParseError("ground items are not supported")
    code = r.huffman_code().strip()
    info = t.get(code)
    if info is None:
        raise ItemParseError(f"item code {code!r} not in the game tables")
    if code == "gld":
        raise ItemParseError("gold item objects are not supported")
    compact = bool(flags & F_COMPACT)
    it = Item(raw=b"", flags=flags, version=version, mode=mode, body=body, x=x, y=y, page=page,
              code=code, compact=compact)
    qbits = t.quest_diff_bits(code)
    if compact:
        if qbits:
            it.quest_difficulty = r.read(qbits)
        if r.read(1):
            it.realm = r.read(REALM_BITS)
        if flags & F_CHRONICLE:
            raise ItemParseError("compact items with chronicle data are not supported")
    else:
        if qbits:
            it.quest_difficulty = r.read(qbits)
            it.socketed_count = r.read(3 - qbits) if qbits < 3 else 0
        else:
            it.socketed_count = r.read(3)
        it.guid = r.read(32)
        it.ilvl = r.read(7)
        q = it.quality = r.read(4)
        if r.read(1):
            it.gfx = r.read(3)
        if r.read(1):
            it.class_affix = r.read(11)
        it.qdata = _read_qdata(r, t, code, q)
        if flags & F_RUNEWORD:
            it.rw_id = r.read(12)
            it.rw_extra = r.read(4)
        if flags & F_PERSONALIZED:
            name = bytearray()
            for _ in range(16):
                ch = r.read(8)
                if ch == 0:
                    break
                name.append(ch)
            else:
                raise ItemParseError("personalized name not terminated")
            it.pname = bytes(name)
        if r.read(1):
            it.realm = r.read(REALM_BITS)
        if info["c"] == "armor":
            s = t.stat(31)
            it.defense = r.read(s["b"]) - s["a"]
        if info["c"] in ("armor", "weapon"):
            s = t.stat(73)
            it.max_dur = r.read(s["b"]) - s["a"]
            if it.max_dur > 0:
                s = t.stat(72)
                it.dur = r.read(s["b"]) - s["a"]
        if r.read(1):
            it.quantity_bitpos = r.pos - byte_pos * 8
            it.quantity = r.read(MAX_QTY_BITS)
        if flags & F_SOCKETED:
            it.sockets = r.read(t.stat(194)["b"])
        it.set_mask = r.read(5) if q == 5 else 0
        it.props = _read_props(r, t)
        for i in range(5):
            if it.set_mask >> i & 1:
                it.set_props.append(_read_props(r, t))
        if flags & F_RUNEWORD:
            it.rw_props = _read_props(r, t)
        if flags & F_CHRONICLE:
            cid = r.read(16)
            if flags & F_CHRONICLE_COMPACT:
                it.chronicle = (cid, None, [r.read(64)])
            else:
                ts = r.read(32)
                n = r.read(4)
                it.chronicle = (cid, ts, [r.read(64) for _ in range(n)])
    if r.read(1):
        it.adv = r.read(8)                          # advanced-stash stack size
    pad = -r.pos % 8
    if pad and r.read(pad) != 0:
        raise ItemParseError(f"non-zero padding after item {code!r}")
    end = r.pos // 8
    it.raw = bytes(buf[byte_pos:end])
    if child and mode != MODE_SOCKETED:
        raise ItemParseError("socketed child item is not in socket mode")
    for _ in range(it.socketed_count):
        ch, end = read_item(buf, end, t, child=True)
        it.children.append(ch)
    try:
        it.exact = encode_item(t, it) == it.raw
    except (ItemEditError, ItemParseError):
        it.exact = False
    return it, end


def encode_item(t: ItemTables, it: Item) -> bytes:
    """Encode an item record from its fields (children not included)."""
    info = t.get(it.code)
    if info is None:
        raise ItemEditError(f"unknown item code {it.code!r}")
    flags = it.flags
    if flags & (F_EAR | F_LOWQ_GAMBLE):
        raise ItemEditError("unsupported item kind")
    w = BitWriter()
    w.write(flags, 32)
    w.write(it.version, 3)
    w.write(it.mode, 3); w.write(it.body, 4); w.write(it.x, 4); w.write(it.y, 4); w.write(it.page, 3)
    w.huffman_code(it.code)
    qbits = t.quest_diff_bits(it.code)
    if flags & F_COMPACT:
        if qbits:
            w.write(it.quest_difficulty or 0, qbits)
        _write_realm(w, it.realm)
    else:
        filled = len(it.children) if it.children else it.socketed_count
        if qbits:
            w.write(it.quest_difficulty or 0, qbits)
            w.write(filled, 3 - qbits)
        else:
            w.write(filled, 3)
        w.write(it.guid or 0, 32)
        w.write(it.ilvl or 1, 7)
        q = it.quality or 2
        w.write(q, 4)
        w.write(1 if it.gfx is not None else 0, 1)
        if it.gfx is not None:
            w.write(it.gfx, 3)
        w.write(1 if it.class_affix is not None else 0, 1)
        if it.class_affix is not None:
            w.write(it.class_affix, 11)
        _write_qdata(w, t, it.code, q, it.qdata)
        if flags & F_RUNEWORD:
            w.write(it.rw_id or 0, 12)
            w.write(it.rw_extra, 4)
        if flags & F_PERSONALIZED:
            if not 1 <= len(it.pname) <= 15:
                raise ItemEditError("personalized name must be 1..15 characters")
            for ch in it.pname:
                w.write(ch, 8)
            w.write(0, 8)
        _write_realm(w, it.realm)
        if info["c"] == "armor":
            s = t.stat(31)
            w.write((it.defense or 0) + s["a"], s["b"])
        if info["c"] in ("armor", "weapon"):
            s = t.stat(73)
            w.write((it.max_dur or 0) + s["a"], s["b"])
            if (it.max_dur or 0) > 0:
                s = t.stat(72)
                w.write((it.dur or 0) + s["a"], s["b"])
        w.write(1 if it.quantity is not None else 0, 1)
        if it.quantity is not None:
            it.quantity_bitpos = len(w.bits)
            w.write(it.quantity, MAX_QTY_BITS)
        if flags & F_SOCKETED:
            w.write(it.sockets or 0, t.stat(194)["b"])
        if q == 5:
            w.write(it.set_mask, 5)
        _write_props(w, t, it.props)
        if q == 5:
            n = bin(it.set_mask).count("1")
            if len(it.set_props) != n:
                raise ItemEditError("set bonus lists do not match the set mask")
            for lst in it.set_props:
                _write_props(w, t, lst)
        if flags & F_RUNEWORD:
            _write_props(w, t, it.rw_props or [])
        if flags & F_CHRONICLE:
            cid, ts, rec = it.chronicle or (0, 0, [])
            w.write(cid, 16)
            if flags & F_CHRONICLE_COMPACT:
                w.write(rec[0] if rec else 0, 64)
            else:
                w.write(ts or 0, 32)
                w.write(len(rec), 4)
                for v in rec:
                    w.write(v, 64)
    w.write(1 if it.adv is not None else 0, 1)
    if it.adv is not None:
        w.write(it.adv, 8)
    return w.to_bytes()


def _write_realm(w: "BitWriter", realm: int | None) -> None:
    w.write(0 if realm is None else 1, 1)
    if realm is not None:
        w.write(realm, REALM_BITS)


def reencode(t: ItemTables, it: Item) -> Item:
    """Re-encode an edited item and prove it reads back with the same fields."""
    raw = encode_item(t, it)
    out = it.copy(raw=raw)
    data = out.serialize()
    back, end = read_item(data, 0, t)
    if end != len(data) or back.raw != raw:
        raise ItemEditError("internal check failed: the edited item does not read back")
    for k in ("code", "quality", "qdata", "props", "set_props", "rw_props", "sockets", "quantity", "class_affix",
              "defense", "max_dur", "dur", "flags", "rw_id", "mode", "body", "x", "y", "page", "realm"):
        if getattr(back, k) != getattr(out, k):
            raise ItemEditError(f"internal check failed: '{k}' does not read back as written")
    back.uid = it.uid
    back.children = [c for c in out.children]
    return back


def read_list(buf: bytes, pos: int, t: ItemTables) -> tuple[list[Item], int]:
    if buf[pos:pos + 2] != b"JM":
        raise ItemParseError(f"item list header 'JM' missing at byte {pos}")
    (count,) = struct.unpack_from("<H", buf, pos + 2)
    pos += 4
    out = []
    for i in range(count):
        try:
            it, pos = read_item(buf, pos, t)
        except ItemParseError as e:
            raise ItemParseError(f"item {i + 1}/{count}: {e}") from None
        out.append(it)
    return out, pos


# ------------------------------------------------------------------ the whole tail
MERC_UID_BASE = 1_000_000

@dataclass
class ItemBlock:
    """The item tail of a save.

    player   the player's item list (editable)
    pre      corpse list(s) + 'jf' header, verbatim
    merc     the hired mercenary's item list (editable) or None when there is none / it
             could not be decoded (then everything after the player list is in `pre`)
    post     'kf' + golem + anything after it, verbatim
    """
    player: list[Item]
    pre: bytes
    merc: list[Item] | None = None
    post: bytes = b""
    corpse: list[Item] = field(default_factory=list)
    golem: list[Item] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    _next_uid: int = 1

    @property
    def rest(self) -> bytes:
        """Everything after the player list, as it will be written."""
        return self.pre + self._merc_bytes() + self.post

    def _merc_bytes(self) -> bytes:
        if self.merc is None:
            return b""
        return b"JM" + struct.pack("<H", len(self.merc)) + b"".join(it.serialize() for it in self.merc)

    @property
    def merc_items(self) -> list[Item]:
        return self.merc or []

    @classmethod
    def parse(cls, tail: bytes, t: ItemTables, *, expansion: bool = True, has_merc: bool = False) -> "ItemBlock":
        tail = bytes(tail)
        player, end = read_list(tail, 0, t)
        rest = tail[end:]
        if rest[:2] != b"JM":
            raise ItemParseError("corpse list 'JM' does not follow the player items")
        blk = cls(player=player, pre=rest)
        blk._parse_rest(t, expansion, has_merc)
        for it in blk.player:
            blk._assign(it)
        # merc uids live in their own range so adding player items never renumbers them
        player_next, blk._next_uid = blk._next_uid, MERC_UID_BASE
        for it in blk.merc_items:
            blk._assign(it)
        blk._next_uid = player_next
        if blk.to_tail() != tail:
            raise ItemParseError("item list does not round-trip byte-identically")
        return blk

    def _assign(self, it: Item) -> None:
        it.uid = self._next_uid
        self._next_uid += 1
        for ch in it.children:
            self._assign(ch)

    def _parse_rest(self, t, expansion, has_merc) -> None:
        """Split `pre` into corpse+'jf' / merc list / 'kf'+golem. Falls back to keeping
        everything verbatim (merc not editable) when anything is unexpected."""
        b = self.pre
        corpse: list[Item] = []
        try:
            (n,) = struct.unpack_from("<H", b, 2)
            pos = 4
            for _ in range(n):
                pos += 12
                its, pos = read_list(b, pos, t)
                corpse += its
            self.corpse = corpse
            if not expansion:
                return
            if b[pos:pos + 2] != b"jf":
                raise ItemParseError("mercenary header 'jf' not found")
            pos += 2
            merc, mstart, mend = None, pos, pos
            if has_merc and b[pos:pos + 2] == b"JM":
                merc, mend = read_list(b, pos, t)
            if b[mend:mend + 2] != b"kf":
                raise ItemParseError("golem header 'kf' not found")
            if b[mend + 2] == 1:
                g, _ = read_item(b, mend + 3, t)
                self.golem = [g]
            if merc is not None:
                pre, post = b[:mstart], b[mend:]
                test = pre + b"JM" + struct.pack("<H", len(merc)) + b"".join(i.serialize() for i in merc) + post
                if test == b:
                    self.pre, self.merc, self.post = pre, merc, post
                else:
                    self.notes.append("mercenary items do not re-encode exactly; they are kept unchanged")
        except (ItemParseError, IndexError, struct.error) as e:
            self.notes.append(f"corpse/mercenary/golem items could not be decoded ({e}); "
                              "they are kept unchanged")

    def to_tail(self) -> bytes:
        return (b"JM" + struct.pack("<H", len(self.player)) +
                b"".join(it.serialize() for it in self.player) + self.rest)

    # -------------------------------------------------------------- queries
    def by_uid(self, uid: int) -> Item:
        for it in self.player + self.merc_items:
            if it.uid == uid:
                return it
        raise ItemEditError("item not found (top-level items only)")

    def owner(self, uid: int) -> str:
        if any(it.uid == uid for it in self.player):
            return "player"
        if any(it.uid == uid for it in self.merc_items):
            return "merc"
        raise ItemEditError("item not found")

    def replace(self, uid: int, new: Item) -> Item:
        """Swap an item in place (same list, same position); keeps its uid."""
        new.uid = uid
        if any(it.uid == uid for it in self.player):
            self.player = [new if o.uid == uid else o for o in self.player]
        elif any(it.uid == uid for it in self.merc_items):
            self.merc = [new if o.uid == uid else o for o in self.merc_items]
        else:
            raise ItemEditError("item not found")
        for ch in new.children:
            if not ch.uid:
                self._assign(ch)
        return new

    def has_cube(self) -> bool:
        return any(it.code == CUBE_CODE for it in self.player)

    def occupancy(self, t: ItemTables, page: int, ignore_uid: int | None = None) -> list[list[int]]:
        _n, w, h = GRIDS[page]
        grid = [[0] * w for _ in range(h)]
        for it in self.player:
            if it.mode != MODE_STORED or it.page != page or it.uid == ignore_uid:
                continue
            info = t.get(it.code) or {"w": 1, "h": 1}
            for yy in range(it.y, min(h, it.y + info["h"])):
                for xx in range(it.x, min(w, it.x + info["w"])):
                    grid[yy][xx] = it.uid
        return grid

    def fits(self, t, page, x, y, w, h, ignore_uid=None) -> bool:
        _n, gw, gh = GRIDS[page]
        if x < 0 or y < 0 or x + w > gw or y + h > gh:
            return False
        g = self.occupancy(t, page, ignore_uid)
        return all(g[yy][xx] == 0 for yy in range(y, y + h) for xx in range(x, x + w))

    def free_slot(self, t, page, w, h, ignore_uid=None) -> tuple[int, int] | None:
        _n, gw, gh = GRIDS[page]
        for x in range(gw - w + 1):            # column-first, like the game's auto-placement
            for y in range(gh - h + 1):
                if self.fits(t, page, x, y, w, h, ignore_uid):
                    return x, y
        return None

    # -------------------------------------------------------------- edits
    def _check_page(self, page: int, code: str) -> None:
        if page not in GRIDS:
            raise ItemEditError("unknown storage page")
        if page == PAGE_CUBE:
            if code == CUBE_CODE:
                raise ItemEditError("the Horadric Cube cannot go inside itself")
            if not self.has_cube():
                raise ItemEditError("this character has no Horadric Cube")

    def add(self, t: ItemTables, it: Item, page: int) -> Item:
        info = t.get(it.code)
        self._check_page(page, it.code)
        if it.code == CUBE_CODE and self.has_cube():
            raise ItemEditError("the character already has a Horadric Cube")
        slot = self.free_slot(t, page, info["w"], info["h"])
        if slot is None:
            raise ItemEditError(f"no free {info['w']}x{info['h']} space in {GRIDS[page][0]}")
        placed = it.with_location(MODE_STORED, 0, slot[0], slot[1], page)
        self._assign(placed)
        self.player.append(placed)
        return placed

    def delete(self, uid: int) -> Item:
        it = self.by_uid(uid)
        if it.code == CUBE_CODE and any(o.mode == MODE_STORED and o.page == PAGE_CUBE for o in self.player):
            raise ItemEditError("empty the Horadric Cube before deleting it")
        self.player = [o for o in self.player if o.uid != uid]
        if self.merc is not None:
            self.merc = [o for o in self.merc if o.uid != uid]
        return it

    def move(self, t: ItemTables, uid: int, page: int, x: int | None = None, y: int | None = None) -> Item:
        it = self.by_uid(uid)
        if it.mode != MODE_STORED:
            raise ItemEditError("only items in inventory, stash or cube can be moved in this version")
        self._check_page(page, it.code)
        # moving the cube itself between inventory and stash keeps its contents (page 4)
        info = t.get(it.code) or {"w": 1, "h": 1}
        if x is None or y is None:
            slot = self.free_slot(t, page, info["w"], info["h"], ignore_uid=uid)
            if slot is None:
                raise ItemEditError(f"no free {info['w']}x{info['h']} space in {GRIDS[page][0]}")
            x, y = slot
        elif not self.fits(t, page, x, y, info["w"], info["h"], ignore_uid=uid):
            raise ItemEditError("that position is occupied or outside the grid")
        moved = it.with_location(MODE_STORED, 0, x, y, page)
        self.player = [moved if o.uid == uid else o for o in self.player]
        return moved


# ------------------------------------------------------------------ building new items
ADDABLE_MISC_TYPES_EXCLUDED = ("char", "jewl", "amul", "ring", "gold")


def addable(t: ItemTables, code: str) -> tuple[bool, str]:
    """Which items Milestone 2 can create (white/normal bases, misc, quest items)."""
    it = t.get(code)
    if not it:
        return False, "unknown item code"
    if code == "gld":
        return False, "gold is edited on the character sheet"
    for ex in ADDABLE_MISC_TYPES_EXCLUDED:
        if t.is_a(code, ex):
            return False, "charms, jewels, rings and amulets only exist as magic or better (not in this version)"
    if t.is_a(code, "body") and not t.is_a(code, "play"):
        return False, "body parts are not supported"
    if not it["sp"] and not it["q"] and not t.is_a(code, "ques"):
        return False, "not a spawnable item"
    if len(code) > 4 or any(ch not in HUFFMAN for ch in code):
        return False, "code cannot be encoded"
    return True, ""


def build_item(t: ItemTables, code: str, *, quantity: int | None = None, sockets: int = 0,
               ilvl: int = 1, quest_difficulty: int = 0, ethereal: bool = False,
               rng: random.Random | None = None) -> Item:
    """Build a new white (normal quality) item, unplaced (inventory 0,0)."""
    ok, why = addable(t, code)
    if not ok:
        raise ItemEditError(f"{code}: {why}")
    info = t.get(code)
    rng = rng or random.Random(secrets.randbits(64))
    ilvl = max(1, min(99, int(ilvl)))
    qbits = t.quest_diff_bits(code)
    if qbits and not 0 <= quest_difficulty < (1 << qbits):
        raise ItemEditError("quest difficulty must be 0 (Normal), 1 (Nightmare) or 2 (Hell)")
    w = BitWriter()
    compact = bool(info["cs"])
    sockets = int(sockets or 0)
    if sockets:
        if compact:
            raise ItemEditError("this item cannot have sockets")
        mx = t.max_sockets(code, ilvl)
        if not 1 <= sockets <= mx:
            raise ItemEditError(f"{info['n']} allows 0..{mx} sockets at item level {ilvl}")
    if ethereal and info["c"] not in ("armor", "weapon"):
        raise ItemEditError("only weapons and armor can be ethereal")
    flags = F_IDENTIFIED | F_ALWAYS | (F_COMPACT if compact else 0) | \
        (F_SOCKETED if sockets else 0) | (F_ETHEREAL if ethereal else 0)
    w.write(flags, 32)
    w.write(5, 3)                         # item version 101 (D2R)
    w.write(MODE_STORED, 3); w.write(0, 4); w.write(0, 4); w.write(0, 4); w.write(PAGE_INVENTORY, 3)
    w.huffman_code(code)
    want_qty = None
    if compact:
        if qbits:
            w.write(quest_difficulty, qbits)
        w.write(0, 1)
        if quantity not in (None, 0, 1) and not info["st"]:
            raise ItemEditError(f"{info['n']} does not stack")
    else:
        if qbits:
            w.write(quest_difficulty, qbits)
            w.write(0, 3 - qbits)
        else:
            w.write(0, 3)
        w.write(rng.getrandbits(32), 32)  # guid
        w.write(ilvl, 7)
        w.write(2, 4)                     # normal quality
        w.write(0, 1)                     # no alternate graphic
        w.write(0, 1)                     # no class auto-affix
        if t.is_a(code, "book") or t.is_a(code, "scro"):
            w.write(0, 5)
        w.write(0, 1)                     # realm data
        if info["c"] == "armor":
            s = t.stat(31)
            lo, hi = sorted(info["ac"])
            w.write(rng.randint(lo, hi) + s["a"], s["b"])
        if info["c"] in ("armor", "weapon"):
            s73, s72 = t.stat(73), t.stat(72)
            md = 0 if info["nd"] else max(0, min(info["dur"], (1 << s73["b"]) - 1 - s73["a"]))
            w.write(md + s73["a"], s73["b"])
            if md > 0:
                w.write(md + s72["a"], s72["b"])
        if info["st"]:
            mx = max(1, min(info["mx"] or 1, (1 << MAX_QTY_BITS) - 1))
            want_qty = mx if quantity in (None, 0) else int(quantity)
            if not 1 <= want_qty <= mx:
                raise ItemEditError(f"{info['n']}: quantity must be 1..{mx}")
            w.write(1, 1)
            w.write(want_qty, MAX_QTY_BITS)
        else:
            if quantity not in (None, 0, 1):
                raise ItemEditError(f"{info['n']} does not stack")
            w.write(0, 1)
        if sockets:
            w.write(sockets, t.stat(194)["b"])
        w.write(0x1FF, 9)                 # empty property list
    w.write(0, 1)                         # no advanced-stash stack size
    raw = w.to_bytes()
    it, end = read_item(raw, 0, t)
    if end != len(raw) or it.code != code or it.compact != compact or it.quantity != want_qty \
            or (it.sockets or 0) != sockets or (qbits and it.quest_difficulty != quest_difficulty):
        raise ItemEditError("internal check failed: the new item does not read back as built")
    return it


def set_quantity(t: ItemTables, it: Item, qty: int) -> Item:
    info = t.get(it.code)
    if it.quantity_bitpos is None or not info or not info["st"]:
        raise ItemEditError("this item has no stack quantity")
    mx = max(1, min(info["mx"] or 1, (1 << MAX_QTY_BITS) - 1))
    if not 1 <= int(qty) <= mx:
        raise ItemEditError(f"quantity must be 1..{mx}")
    buf = bytearray(it.raw)
    _set_bits(buf, it.quantity_bitpos, MAX_QTY_BITS, int(qty))
    return Item(**{**it.__dict__, "raw": bytes(buf), "quantity": int(qty)})


# ------------------------------------------------------------------ presentation
def describe(t: ItemTables, it: Item) -> dict:
    info = t.get(it.code) or {"n": it.code, "w": 1, "h": 1, "c": "?"}
    name = info["n"]
    extra = []
    if it.quality and it.quality != 2:
        extra.append(QUALITIES.get(it.quality, f"quality {it.quality}"))
    if it.ethereal:
        extra.append("ethereal")
    if it.runeword:
        extra.append("runeword")
    if it.sockets:
        extra.append(f"{it.sockets} sockets" + (f", {len(it.children)} filled" if it.children else ""))
    if it.quantity is not None:
        extra.append(f"qty {it.quantity}")
    if it.defense is not None:
        extra.append(f"def {it.defense}")
    if it.max_dur:
        extra.append(f"dur {it.dur}/{it.max_dur}")
    if it.quest_difficulty is not None:
        extra.append(["Normal", "Nightmare", "Hell", "?"][min(it.quest_difficulty, 3)] + " quest item")
    if it.props:
        extra.append(f"{len(it.props)} properties")
    if it.mode == MODE_STORED and it.page in GRIDS:
        where = f"{GRIDS[it.page][0]} ({it.x},{it.y})"
    elif it.mode == MODE_EQUIPPED:
        where = "Equipped: " + BODY_LOCS.get(it.body, f"slot {it.body}")
    elif it.mode == MODE_BELT:
        where = f"Belt slot {it.x + 1}"
    else:
        where = f"mode {it.mode}"
    return {"uid": it.uid, "code": it.code, "name": name, "extra": ", ".join(extra), "where": where,
            "w": info["w"], "h": info["h"], "children": [t.name(ch.code) for ch in it.children],
            "movable": it.mode == MODE_STORED}


def catalog(t: ItemTables, query: str = "", category: str = "", limit: int = 200) -> list[dict]:
    q = (query or "").strip().lower()
    out = []
    for code, it in t.items.items():
        if category and it["c"] != category and not (category == "quest" and t.is_a(code, "ques")):
            continue
        tname = t.types.get(it["t"], {}).get("n", it["t"])
        if q and q not in it["n"].lower() and q != code.lower() and q not in tname.lower():
            continue
        ok, why = addable(t, code)
        out.append({"code": code, "name": it["n"], "type": tname, "cat": it["c"], "w": it["w"], "h": it["h"],
                    "stack": it["mx"] if it["st"] else 0, "quest": bool(t.quest_diff_bits(code)),
                    "sockets": t.max_sockets(code, 99), "ok": ok, "why": why, "tier": it["tier"],
                    "compact": bool(it["cs"])})
    out.sort(key=lambda d: (not d["ok"], d["name"].lower()))
    return out[:limit]


# ------------------------------------------------------------------ write guards
def _masked(it: Item) -> bytes:
    """Item bytes with the location bits (and stack quantity) zeroed: identity for matching."""
    buf = bytearray(it.raw)
    _set_bits(buf, LOC_BIT, 18, 0)
    if it.quantity_bitpos is not None:
        _set_bits(buf, it.quantity_bitpos, MAX_QTY_BITS, 0)
    return bytes(buf) + b"|" + b"".join(ch.serialize() for ch in it.children)


def diff_blocks(old: ItemBlock, new: ItemBlock) -> dict:
    """Match items by content (location/quantity bits ignored), over the player and the
    mercenary lists. Leftovers with the same GUID are reported as edited."""
    tagged_new = [("player", it) for it in new.player] + [("merc", it) for it in new.merc_items]
    tagged_old = [("player", it) for it in old.player] + [("merc", it) for it in old.merc_items]
    pool: dict[bytes, list] = {}
    for who, it in tagged_new:
        pool.setdefault(_masked(it), []).append((who, it))
    kept = moved = requantified = 0
    deleted = []
    for who, it in tagged_old:
        cands = pool.get(_masked(it))
        if not cands:
            deleted.append(it)
            continue
        exact = next((c for c in cands if c[0] == who and c[1].serialize() == it.serialize()), None)
        m = exact or cands[0]
        cands.remove(m)
        if exact:
            kept += 1
        elif m[1].quantity != it.quantity:
            requantified += 1
        else:
            moved += 1
    added = [it for lst in pool.values() for _w, it in lst]
    edited = []
    for it in list(deleted):
        if it.guid is None:
            continue
        twin = next((a for a in added if a.guid == it.guid and a.code == it.code), None)
        if twin is not None:
            deleted.remove(it)
            added.remove(twin)
            edited.append(twin)
    return {"kept": kept, "moved": moved, "requantified": requantified,
            "deleted": deleted, "added": added, "edited": edited}


def checked_tail(t: ItemTables, old_tail: bytes, blk: ItemBlock, *, expansion: bool, has_merc: bool,
                 deleted_uids=(), touched_uids=(), edited_uids=()) -> bytes:
    """Serialize an edited block and prove it is safe before it is staged.

    Raises ItemEditError unless:
      * the new tail re-parses and every record boundary is where the editor put it,
      * corpse/golem/follower bytes are unchanged (and the merc list stays editable),
      * every original item that was not deleted/moved/re-stacked/edited is byte-identical
        and still owned by the same character.
    """
    old = ItemBlock.parse(old_tail, t, expansion=expansion, has_merc=has_merc)
    new_tail = blk.to_tail()
    try:
        re = ItemBlock.parse(new_tail, t, expansion=expansion, has_merc=has_merc)
    except ItemParseError as e:
        raise ItemEditError(f"edited item list does not read back ({e}) - nothing was changed") from None
    for a, b in ((re.player, blk.player), (re.merc_items, blk.merc_items)):
        if [x.serialize() for x in a] != [x.serialize() for x in b]:
            raise ItemEditError("edited item list re-reads with different item boundaries - nothing was changed")
    if re.pre != old.pre or re.post != old.post or (re.merc is None) != (old.merc is None):
        raise ItemEditError("corpse/mercenary/golem data would change - nothing was changed")
    now_by = {it.uid: ("player", it) for it in blk.player}
    now_by.update({it.uid: ("merc", it) for it in blk.merc_items})
    olds = [("player", it) for it in old.player] + [("merc", it) for it in old.merc_items]
    for who, it in olds:
        if it.uid in deleted_uids:
            if it.uid in now_by:
                raise ItemEditError("internal: deleted item still present")
            continue
        got = now_by.get(it.uid)
        if got is None:
            raise ItemEditError("internal: an item disappeared that was not deleted - nothing was changed")
        nwho, now = got
        if it.uid in edited_uids:
            continue
        if it.uid not in touched_uids and (now.serialize() != it.serialize() or nwho != who):
            raise ItemEditError("internal: an untouched item changed - nothing was changed")
        if it.uid in touched_uids and _masked(now) != _masked(it):
            raise ItemEditError("internal: a moved item changed beyond its position - nothing was changed")
    return new_tail
