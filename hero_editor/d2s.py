"""D2R .d2s (v105) parser / serializer used by D2R Jamella Editor.

Design:
  * Sections are located at the fixed v105 offsets documented by halbu
    (header+character 0..403, quests 403, waypoints 701, NPC 781, stats 833)
    AND the section markers are verified at those offsets. Anything unexpected
    raises D2SError - the editor refuses to edit rather than guess.
  * Everything the editor does not understand (character-section unknown
    regions, NPC section, skills, the whole item/merc/golem/demon tail) is kept
    as raw bytes and written back verbatim.
  * Checksum / file size come from the vendored horadric calc_checksum.
  * Milestone 2: `tail` is decoded by items.py; the editor only ever replaces it with a
    tail that items.checked_tail() has verified (untouched items byte-identical).

Offsets (absolute, v105):
  0x00 magic 0x55AA55AA | 0x04 version (105) | 0x08 file size | 0x0C checksum
  0x14 status (bit2 hardcore, bit3 died, bit5 legacy-expansion, bit6 ladder)
  0x15 progression | 0x18 class id | 0x1B level
  0x68..0x77 left/right (+swap) mouse skills (u32 each)
  0x98..0x9A last difficulty/act (bit7 = active, low bits = act index)
  0xA1..0xAE mercenary block (dead u16, id u32, name u16, type u16, xp u32)
  0xF8 mode marker: 1 Classic, 2 Lord of Destruction, 3 Reign of the Warlock
  0x12B..0x15A character name (48 bytes, UTF-8, NUL padded)
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .vendor.horadric.save import calc_checksum, CHAR_STAT_DEFS

MAGIC = 0xAA55AA55          # bytes 55 AA 55 AA read little-endian
SUPPORTED_VERSION = 105

OFF_VERSION = 0x04
OFF_FILESIZE = 0x08
OFF_CHECKSUM = 0x0C
OFF_STATUS = 0x14
OFF_PROGRESSION = 0x15
OFF_CLASS = 0x18
OFF_LEVEL = 0x1B
OFF_MOUSE_SKILLS = 0x68     # 4 x u32
OFF_DIFFICULTY = 0x98       # 3 bytes
OFF_MERC = 0xA1             # 14 bytes
MERC_LEN = 14
OFF_MERC_ID = 0xA3
OFF_MODE = 0xF8
OFF_NAME = 0x12B
NAME_FIELD_LEN = 48

OFF_QUESTS = 403
QUESTS_LEN = 298
QUESTS_HEADER = bytes([0x57, 0x6F, 0x6F, 0x21, 0x06, 0x00, 0x00, 0x00, 0x2A, 0x01])
OFF_WAYPOINTS = 701
WAYPOINTS_LEN = 80
WAYPOINTS_HEADER = bytes([0x57, 0x53, 0x01, 0x00, 0x00, 0x00, 0x50, 0x00])
WAYPOINT_DIFF_HEADER = bytes([0x02, 0x01])
OFF_NPC = 781
NPC_LEN = 52
OFF_STATS = 833
SKILLS_LEN = 30

STATUS_HARDCORE = 0x04
STATUS_DIED = 0x08
STATUS_EXPANSION_LEGACY = 0x20
STATUS_LADDER = 0x40

MODE_CLASSIC, MODE_LOD, MODE_ROTW = 1, 2, 3
MODE_NAMES = {1: "Classic", 2: "Lord of Destruction", 3: "Reign of the Warlock"}

CLASS_NAMES = ["Amazon", "Sorceress", "Necromancer", "Paladin",
               "Barbarian", "Druid", "Assassin", "Warlock"]
CLASS_WARLOCK = 7
DIFFICULTIES = ["Normal", "Nightmare", "Hell"]

STAT_IDS = {name: sid for sid, (name, _bits) in CHAR_STAT_DEFS.items()}
STAT_BITS = {sid: bits for sid, (_name, bits) in CHAR_STAT_DEFS.items()}
FIXED_POINT_STATS = {"HP", "MaxHP", "Mana", "MaxMana", "Stamina", "MaxStamina"}
# stats written even when zero (mirrors vendored horadric set_character_stats)
ALWAYS_INCLUDE = {0, 1, 2, 3, 4, 5, 12, 13, 14, 15}


class D2SError(ValueError):
    """Raised when a file is not a save this editor can safely handle."""


def checksum(data: bytes) -> int:
    return calc_checksum(data)


def finalize(data: bytearray) -> bytearray:
    """Recompute file size + checksum in place (checksum computed with field = 0)."""
    struct.pack_into("<I", data, OFF_FILESIZE, len(data))
    struct.pack_into("<I", data, OFF_CHECKSUM, 0)
    struct.pack_into("<I", data, OFF_CHECKSUM, calc_checksum(data))
    return data


# ---------------------------------------------------------------- bit helpers
class _BitReader:
    def __init__(self, buf: bytes):
        self.buf, self.pos = buf, 0

    def read(self, n: int) -> int:
        v = 0
        for i in range(n):
            byte_i, bit_i = divmod(self.pos, 8)
            if byte_i >= len(self.buf):
                raise D2SError("stats bitstream truncated")
            v |= ((self.buf[byte_i] >> bit_i) & 1) << i
            self.pos += 1
        return v


def decode_stats(buf: bytes) -> tuple[dict[str, int], list[int], int]:
    """Decode the stats bitstream (after 'gf'). Returns (stats, order, byte_len)."""
    r = _BitReader(buf)
    stats: dict[str, int] = {}
    order: list[int] = []
    while True:
        sid = r.read(9)
        if sid == 0x1FF:
            break
        if sid not in CHAR_STAT_DEFS:
            raise D2SError(f"unknown character stat id {sid} - refusing to edit")
        if sid in order:
            raise D2SError(f"duplicate stat id {sid}")
        name, bits = CHAR_STAT_DEFS[sid]
        stats[name] = r.read(bits)
        order.append(sid)
    return stats, order, (r.pos + 7) // 8


def encode_stats(stats: dict[str, int]) -> bytes:
    bits: list[int] = []

    def push(v: int, n: int) -> None:
        for i in range(n):
            bits.append((v >> i) & 1)

    for sid in sorted(CHAR_STAT_DEFS):
        name, width = CHAR_STAT_DEFS[sid]
        v = int(stats.get(name, 0))
        if v < 0 or v >= (1 << width):
            raise D2SError(f"{name}={v} does not fit in {width} bits")
        if v == 0 and sid not in ALWAYS_INCLUDE:
            continue
        push(sid, 9)
        push(v, width)
    push(0x1FF, 9)
    while len(bits) % 8:
        bits.append(0)
    return bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, len(bits), 8))


# ---------------------------------------------------------------- model
@dataclass
class D2S:
    head: bytearray            # 0..403 (header + character section)
    quests: bytearray          # 298 bytes incl. 10-byte header
    waypoints: bytearray       # 80 bytes incl. 8-byte header
    npc: bytearray             # 52 bytes, verbatim
    stats: dict[str, int]
    stats_raw: bytes           # original encoded stats (for byte-identical round trip)
    stats_dirty: bool
    skills: bytearray          # 30 bytes after 'if'
    tail: bytearray            # everything after the skills, verbatim
    original_checksum: int = 0
    warnings: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ parsing
    @classmethod
    def parse(cls, data: bytes) -> "D2S":
        data = bytes(data)
        if len(data) < OFF_STATS + 4:
            raise D2SError("file too small to be a v105 .d2s")
        magic, version, size, csum = struct.unpack_from("<IIII", data, 0)
        if magic != MAGIC:
            raise D2SError("bad magic - not a .d2s file")
        if version != SUPPORTED_VERSION:
            raise D2SError(f"save version {version} not supported (need {SUPPORTED_VERSION} / D2R 3.x)")
        if size != len(data):
            raise D2SError(f"header file size {size} != actual {len(data)}")
        if calc_checksum(data) != csum:
            raise D2SError("checksum mismatch - file corrupt or modified elsewhere")
        if data[OFF_QUESTS:OFF_QUESTS + 10] != QUESTS_HEADER:
            raise D2SError("quest section header 'Woo!' not at expected offset 403")
        if data[OFF_WAYPOINTS:OFF_WAYPOINTS + 8] != WAYPOINTS_HEADER:
            raise D2SError("waypoint section header 'WS' not at expected offset 701")
        for d in range(3):
            o = OFF_WAYPOINTS + 8 + 24 * d
            if data[o:o + 2] != WAYPOINT_DIFF_HEADER:
                raise D2SError(f"waypoint difficulty block {d} header mismatch")
        if data[OFF_NPC:OFF_NPC + 2] != b"\x01\x77":
            raise D2SError("NPC section header not at expected offset 781")
        if data[OFF_STATS:OFF_STATS + 2] != b"gf":
            raise D2SError("stats section 'gf' not at expected offset 833")
        stats, _order, nbytes = decode_stats(data[OFF_STATS + 2:])
        if_pos = OFF_STATS + 2 + nbytes
        # Game-written saves have 'if' right after the padded terminator. Saves
        # produced by in-place writers (e.g. the vendored template) may carry
        # extra zero padding; accept up to 64 zero bytes and keep them verbatim.
        pad = 0
        while pad < 64 and data[if_pos + pad:if_pos + pad + 2] != b"if":
            if data[if_pos + pad] != 0:
                break
            pad += 1
        if_pos += pad
        if data[if_pos:if_pos + 2] != b"if":
            raise D2SError("skills section 'if' does not follow the stats terminator")
        sk_end = if_pos + 2 + SKILLS_LEN
        tail = data[sk_end:]
        if tail[:2] != b"JM":
            raise D2SError("item list 'JM' does not follow the skills section")
        obj = cls(
            head=bytearray(data[:OFF_QUESTS]),
            quests=bytearray(data[OFF_QUESTS:OFF_QUESTS + QUESTS_LEN]),
            waypoints=bytearray(data[OFF_WAYPOINTS:OFF_WAYPOINTS + WAYPOINTS_LEN]),
            npc=bytearray(data[OFF_NPC:OFF_NPC + NPC_LEN]),
            stats=stats,
            stats_raw=data[OFF_STATS + 2:if_pos],
            stats_dirty=False,
            skills=bytearray(data[if_pos + 2:sk_end]),
            tail=bytearray(tail),
            original_checksum=csum,
        )
        if stats.get("Level", 0) != data[OFF_LEVEL]:
            obj.warnings.append(
                f"header level {data[OFF_LEVEL]} != stats level {stats.get('Level')}")
        return obj

    # ------------------------------------------------------------ serialize
    def to_bytes(self) -> bytes:
        stats_bytes = encode_stats(self.stats) if self.stats_dirty else self.stats_raw
        out = bytearray()
        out += self.head + self.quests + self.waypoints + self.npc
        out += b"gf" + stats_bytes + b"if" + self.skills + self.tail
        assert len(self.head) == OFF_QUESTS
        return bytes(finalize(out))

    # ------------------------------------------------------------ header props
    @property
    def name(self) -> str:
        raw = bytes(self.head[OFF_NAME:OFF_NAME + NAME_FIELD_LEN])
        return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")

    @name.setter
    def name(self, value: str) -> None:
        enc = value.encode("utf-8")
        if len(enc) >= NAME_FIELD_LEN:
            raise D2SError("name too long")
        self.head[OFF_NAME:OFF_NAME + NAME_FIELD_LEN] = enc.ljust(NAME_FIELD_LEN, b"\x00")

    @property
    def class_id(self) -> int:
        return self.head[OFF_CLASS]

    @property
    def class_name(self) -> str:
        c = self.class_id
        return CLASS_NAMES[c] if c < len(CLASS_NAMES) else f"Unknown({c})"

    @property
    def status(self) -> int:
        return self.head[OFF_STATUS]

    @property
    def hardcore(self) -> bool:
        return bool(self.status & STATUS_HARDCORE)

    @property
    def died(self) -> bool:
        return bool(self.status & STATUS_DIED)

    @property
    def mode(self) -> int:
        return self.head[OFF_MODE]

    @property
    def mode_name(self) -> str:
        return MODE_NAMES.get(self.mode, f"Unknown({self.mode})")

    @property
    def progression(self) -> int:
        return self.head[OFF_PROGRESSION]

    @property
    def header_level(self) -> int:
        return self.head[OFF_LEVEL]

    @property
    def merc_id(self) -> int:
        return struct.unpack_from("<I", self.head, OFF_MERC_ID)[0]

    @property
    def merc_dead(self) -> bool:
        return bool(struct.unpack_from("<H", self.head, OFF_MERC)[0] & 1)   # merc flags bit 16

    @property
    def merc_name_id(self) -> int:
        return struct.unpack_from("<H", self.head, OFF_MERC + 6)[0]

    @property
    def merc_type(self) -> int:
        return struct.unpack_from("<H", self.head, OFF_MERC + 8)[0]

    @property
    def merc_xp(self) -> int:
        return struct.unpack_from("<I", self.head, OFF_MERC + 10)[0]

    @property
    def map_seed(self) -> int:
        return struct.unpack_from("<I", self.head, 0x9B)[0]

    @property
    def version(self) -> int:
        return struct.unpack_from("<I", self.head, OFF_VERSION)[0]

    @property
    def ladder(self) -> bool:
        return bool(self.status & 0x40)

    @property
    def last_difficulty(self) -> tuple[int, int]:
        """(difficulty index, act index) of the active difficulty byte."""
        b = self.head[OFF_DIFFICULTY:OFF_DIFFICULTY + 3]
        for d in range(3):
            if b[d] & 0x80:
                return d, b[d] & 0x07
        return 0, 0

    def set_last_difficulty(self, diff: int, act: int) -> None:
        if not (0 <= diff <= 2 and 0 <= act <= 4):
            raise D2SError("bad difficulty/act")
        b = [0, 0, 0]
        b[diff] = 0x80 | act
        self.head[OFF_DIFFICULTY:OFF_DIFFICULTY + 3] = bytes(b)

    # ------------------------------------------------------------ stats
    def set_stat(self, name: str, value: int) -> None:
        if name not in STAT_IDS:
            raise D2SError(f"unknown stat {name}")
        bits = STAT_BITS[STAT_IDS[name]]
        value = int(value)
        if value < 0 or value >= (1 << bits):
            raise D2SError(f"{name}={value} out of range for {bits}-bit field")
        if self.stats.get(name, 0) != value:
            self.stats[name] = value
            self.stats_dirty = True

    def get_stat(self, name: str) -> int:
        return int(self.stats.get(name, 0))

    # ------------------------------------------------------------ quests
    def quest_word(self, diff: int, word: int) -> int:
        o = 10 + 96 * diff + 2 * word
        return struct.unpack_from("<H", self.quests, o)[0]

    def set_quest_word(self, diff: int, word: int, value: int) -> None:
        if not (0 <= diff <= 2 and 0 <= word < 48 and 0 <= value <= 0xFFFF):
            raise D2SError("bad quest word index/value")
        struct.pack_into("<H", self.quests, 10 + 96 * diff + 2 * word, value)

    # ------------------------------------------------------------ waypoints
    WP_OWNED = (1 << 39) - 1

    def waypoint_raw(self, diff: int) -> int:
        o = 8 + 24 * diff + 2
        return int.from_bytes(self.waypoints[o:o + 5], "little")

    def waypoint_mask(self, diff: int) -> int:
        """The 39 documented waypoint bits (bit 0 = Rogue Encampment)."""
        return self.waypoint_raw(diff) & self.WP_OWNED

    def has_waypoint(self, diff: int, index: int) -> bool:
        return bool((self.waypoint_mask(diff) >> index) & 1)

    def set_waypoint_mask(self, diff: int, mask: int, preserve_high: bool = True) -> None:
        o = 8 + 24 * diff + 2
        high = (self.waypoint_raw(diff) & ~self.WP_OWNED) if preserve_high else 0
        self.waypoints[o:o + 5] = (high | (mask & self.WP_OWNED)).to_bytes(5, "little")


def parse_file(path) -> D2S:
    with open(path, "rb") as f:
        return D2S.parse(f.read())
