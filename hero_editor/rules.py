"""Editing rules: name validation, quest/waypoint layout, level/stat sync,
template-based character creation. Pure functions on the D2S model."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import d2s as D
from .d2s import D2S, D2SError

# ------------------------------------------------------------------ names
_RESERVED_WIN = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                 *(f"LPT{i}" for i in range(1, 10))}
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z_-]{1,14}$")


def validate_name(name: str, existing: list[str] | None = None) -> list[str]:
    """Return a list of problems (empty = valid).

    D2R offline rules as implemented here (conservative subset):
      * 2-15 characters, ASCII letters only, plus at most ONE '-' or '_'
      * must start with a letter and must not end with '-' or '_'
      * no Windows reserved device names; unique (case-insensitive) in the save folder
    D2R also accepts some non-Latin letters for certain locales; Milestone 1
    deliberately allows ASCII only.
    """
    errs: list[str] = []
    if not isinstance(name, str) or not name:
        return ["name is empty"]
    if not (2 <= len(name) <= 15):
        errs.append("name must be 2-15 characters")
    if not _NAME_RE.match(name):
        errs.append("name must start with a letter and use only A-Z, a-z, '-' or '_'")
    if sum(name.count(c) for c in "-_") > 1:
        errs.append("name may contain at most one '-' or '_'")
    if name[-1] in "-_":
        errs.append("name must not end with '-' or '_'")
    if name.upper() in _RESERVED_WIN:
        errs.append("name is a reserved Windows device name")
    if existing and name.lower() in {e.lower() for e in existing}:
        errs.append("a character with this name already exists in the save folder")
    return errs


# ------------------------------------------------------------------ quests
# Per difficulty: 48 u16 words. Layout per halbu (src/quests/mod.rs, NOTES.md):
#   Act1 words 0-7  : prologue, q1..q6, completion
#   Act2 words 8-15 : prologue, q1..q6, completion
#   Act3 words 16-23: prologue, q1..q6, completion
#   Act4 words 24-31: prologue, q1..q3, completion, 3 unused
#   Act5 words 32-41: prologue, 2 unused, q1..q6, completion(+Akara respec)
#   words 42-47     : not owned by this editor (never touched)
# Quest slots are in SAVE order, which differs from the in-game log order for
# Acts I, III and IV (see halbu NOTES.md); IN_GAME_ORDER records that.
@dataclass(frozen=True)
class QuestSlot:
    act: int          # 1..5
    slot: int         # 1..6 (save order)
    word: int         # word index within the difficulty block
    log_pos: int      # position in the in-game quest log


QUEST_SLOTS: list[QuestSlot] = []
_LOG = {1: [1, 2, 5, 3, 4, 6], 2: [1, 2, 3, 4, 5, 6], 3: [4, 3, 2, 1, 5, 6],
        4: [1, 3, 2], 5: [1, 2, 3, 4, 5, 6]}
for _act, _base in ((1, 1), (2, 9), (3, 17), (4, 25), (5, 35)):
    for _i in range(6 if _act != 4 else 3):
        QUEST_SLOTS.append(QuestSlot(_act, _i + 1, _base + _i, _LOG[_act][_i]))

PROLOGUE_WORD = {1: 0, 2: 8, 3: 16, 4: 24, 5: 32}
COMPLETION_WORD = {1: 7, 2: 15, 3: 23, 4: 28}   # Act V completion (41) holds Akara respec -> untouched
BAAL_WORD = 40                                    # Act V q6 (Eve of Destruction)

# Flag values (bit numbers from halbu/D2MOO QFLAG_*):
#   bit0 REWARDGRANTED, bit12 UPDATEQUESTLOG, bit13 PRIMARYGOALDONE
QUEST_DONE = 0x1001        # bit0 reward granted + bit12 quest-log animation seen. D2R 3.3 was
                           # observed (a character saved by D2R 3.3, 2026-10-21) normalising 0x3001 -> 0x1001
                           # on load; bit13 means "completed in the current game" only.
FLAG_DONE_BIT = 0x0001


def quest_done(c: D2S, diff: int, slot: QuestSlot) -> bool:
    return bool(c.quest_word(diff, slot.word) & FLAG_DONE_BIT)


# Permanent quest rewards handled by the editor (save-order slots, per difficulty):
#   (1,1) Den of Evil       +1 skill point      -> unspent pool (recalc_points)
#   (2,1) Radament's Lair   +1 skill point      -> unspent pool
#   (3,1) Lam Esen's Tome   +5 stat points      -> unspent pool
#   (4,1) The Fallen Angel  +2 skill points     -> unspent pool
#   (3,4) The Golden Bird   +20 base life       -> NOT applied (needs the Potion of Life item; see set_quest)
#   (5,3) Prison of Ice     +10 all resistances -> QFLAG_CUSTOM3 (bit 7, "scroll read");
#                            the game derives the resists from this flag, nothing in stats
# All other quest rewards are items, gold, mercenaries or one-time NPC services
# (imbue, socket, personalize, free identify); marking them done consumes them.
GOLDEN_BIRD = (3, 4)
PRISON_OF_ICE = (5, 3)
GOLDEN_BIRD_LIFE = 20
ANYA_SCROLL_BIT = 1 << 7
ANYA_RESCUED_BIT = 1 << 8


def set_quest(c: D2S, diff: int, slot: QuestSlot, done: bool) -> None:
    val = QUEST_DONE if done else 0
    if done and (slot.act, slot.slot) == PRISON_OF_ICE:
        # bit7 = Scroll of Resistance read, bit8 = Anya rescued and Malah spoken to.
        # Experiment: 0x3081 (no bit8) kept its scroll bit only in a block the game did
        # not re-process; the full "story done" state is written here instead.
        val |= ANYA_SCROLL_BIT | ANYA_RESCUED_BIT
    c.set_quest_word(diff, slot.word, val)
    # Golden Bird: the +20 life comes from drinking the Potion of Life item. Writing it
    # straight into MaxHP was observed to be discarded by D2R 3.3 (108 base life after
    # load), so the editor no longer touches life here.


def apply_quest_set(c: D2S, diff: int, done: set) -> None:
    """Make exactly the quests in `done` ((act, slot) pairs) completed in this difficulty,
    using set_quest (verified values), then fix the act prologue / completion words."""
    for s in QUEST_SLOTS:
        want = (s.act, s.slot) in done
        if want != quest_done(c, diff, s):
            set_quest(c, diff, s, want)
    for a in range(1, 6):
        slots = [s for s in QUEST_SLOTS if s.act == a]
        all_done = all(quest_done(c, diff, s) for s in slots)
        c.set_quest_word(diff, PROLOGUE_WORD[a], 1 if any(quest_done(c, diff, s) for s in slots) else 0)
        if a in COMPLETION_WORD:
            c.set_quest_word(diff, COMPLETION_WORD[a], 1 if all_done else 0)


def quest_rewards_summary(c: D2S) -> dict:
    """Bonus life / resist from quests, for display."""
    life = 0   # not applied by the editor (see set_quest)
    res = sum(10 for d in range(3)
              if c.quest_word(d, next(s for s in QUEST_SLOTS if (s.act, s.slot) == PRISON_OF_ICE).word)
              & ANYA_SCROLL_BIT)
    return {"life": life, "res": res}


def set_act_complete(c: D2S, diff: int, act: int, done: bool) -> None:
    """Mark every quest of an act + its prologue/completion flags."""
    for s in QUEST_SLOTS:
        if s.act == act:
            set_quest(c, diff, s, done)
    c.set_quest_word(diff, PROLOGUE_WORD[act], 1 if done else 0)
    if act in COMPLETION_WORD:
        c.set_quest_word(diff, COMPLETION_WORD[act], 1 if done else 0)


def complete_up_to_act(c: D2S, diff: int, act: int) -> None:
    """Complete acts 1..act in `diff`; acts after it are reset. act=0 resets all."""
    if not 0 <= act <= 5:
        raise D2SError("act must be 0..5")
    for a in range(1, 6):
        set_act_complete(c, diff, a, a <= act)


def difficulty_completed(c: D2S, diff: int) -> bool:
    return bool(c.quest_word(diff, BAAL_WORD) & FLAG_DONE_BIT)


def acts_completed(c: D2S, diff: int) -> int:
    n = 0
    for a in range(1, 6):
        if a in COMPLETION_WORD:
            if c.quest_word(diff, COMPLETION_WORD[a]) & 1:
                n = a
            else:
                break
        elif difficulty_completed(c, diff):
            n = 5
    return n


def progression_from_quests(c: D2S) -> int:
    """Expansion progression: 5 per finished difficulty (0,5,10,15) + acts in the next."""
    prog = 0
    for d in range(3):
        if difficulty_completed(c, d):
            prog += 5
        else:
            prog += min(acts_completed(c, d), 4)
            break
    return min(prog, 15)


def unlocked_difficulties(c: D2S) -> int:
    """Highest playable difficulty index given the progression byte."""
    p = c.progression
    return 2 if p >= 10 else 1 if p >= 5 else 0


def sync_progression(c: D2S) -> list[str]:
    """Make header progression + last difficulty consistent with quests."""
    notes = []
    new = progression_from_quests(c)
    if new != c.progression:
        notes.append(f"progression {c.progression} -> {new}")
        c.head[D.OFF_PROGRESSION] = new
    diff, act = c.last_difficulty
    top = unlocked_difficulties(c)
    if diff > top:
        notes.append(f"last difficulty {D.DIFFICULTIES[diff]} not unlocked -> {D.DIFFICULTIES[top]} Act 1")
        c.set_last_difficulty(top, 0)
    else:
        max_act = acts_completed(c, diff)  # can travel to act index == acts completed
        if act > min(max_act, 4):
            notes.append(f"last act {act + 1} not reachable -> Act {min(max_act, 4) + 1}")
            c.set_last_difficulty(diff, min(max_act, 4))
    return notes


# ------------------------------------------------------------------ waypoints
WP_PER_ACT = [9, 9, 9, 3, 9]
WP_ACT_START = [0, 9, 18, 27, 30]
WP_TOTAL = 39


def wp_index(act: int, i: int) -> int:
    return WP_ACT_START[act - 1] + i


def set_waypoints_all(c: D2S, diff: int, on: bool) -> None:
    c.set_waypoint_mask(diff, ((1 << WP_TOTAL) - 1) if on else 1)


def set_waypoints_act(c: D2S, diff: int, act: int, on: bool) -> None:
    m = c.waypoint_mask(diff)
    for i in range(WP_PER_ACT[act - 1]):
        bit = 1 << wp_index(act, i)
        m = (m | bit) if on else (m & ~bit)
    c.set_waypoint_mask(diff, m | 1)   # Rogue Encampment always kept


def set_waypoint(c: D2S, diff: int, index: int, on: bool) -> None:
    if not 0 <= index < WP_TOTAL:
        raise D2SError("waypoint index out of range")
    m = c.waypoint_mask(diff)
    m = (m | (1 << index)) if on else (m & ~(1 << index))
    c.set_waypoint_mask(diff, m | 1)


# ------------------------------------------------------------------ level / stats
def _per_level(cs: dict, key: str) -> float:
    return cs.get(key, 0) / 4.0


def recompute_pools(c: D2S, gd, d_level: int, d_vit: int, d_en: int) -> None:
    """Shift MaxHP/Mana/Stamina by charstats deltas (quarter units), current = max.

    Using deltas preserves any permanent bonuses already baked into a real save.
    """
    cs = gd.class_stats(c.class_name)
    def shift(name_max: str, name_cur: str, delta_units: float):
        cur = c.get_stat(name_max) + int(round(delta_units * 256))
        cur = max(256, min(cur, (1 << 21) - 1))
        c.set_stat(name_max, cur)
        c.set_stat(name_cur, cur)
    shift("MaxHP", "HP", d_level * _per_level(cs, "LifePerLevel") + d_vit * _per_level(cs, "LifePerVitality"))
    shift("MaxMana", "Mana", d_level * _per_level(cs, "ManaPerLevel") + d_en * _per_level(cs, "ManaPerMagic"))
    shift("MaxStamina", "Stamina", d_level * _per_level(cs, "StaminaPerLevel") + d_vit * _per_level(cs, "StaminaPerVitality"))


def max_gold(level: int) -> int:
    return level * 10000


MAX_STASH_GOLD = 2_500_000


def apply_edits(c: D2S, gd, *, level: int | None = None, strength=None, dexterity=None,
                vitality=None, energy=None, stat_points=None, skill_points=None,
                gold=None, stashed_gold=None, auto_points: bool = True) -> list[str]:
    """Apply character-sheet edits. Returns notes. Raises D2SError on invalid input."""
    notes: list[str] = []
    old_level = c.get_stat("Level") or c.header_level
    old_vit, old_en = c.get_stat("Vitality"), c.get_stat("Energy")
    d_level = 0
    if level is not None:
        level = int(level)
        if not 1 <= level <= 99:
            raise D2SError("level must be 1..99")
        d_level = level - old_level
        c.set_stat("Level", level)
        c.head[D.OFF_LEVEL] = level
        c.set_stat("Experience", gd.exp_for_level(level))
        if d_level:
            notes.append(f"level {old_level} -> {level}, experience set to {gd.exp_for_level(level)}")
    for nm, v in (("Strength", strength), ("Dexterity", dexterity),
                  ("Vitality", vitality), ("Energy", energy)):
        if v is not None:
            v = int(v)
            if not 1 <= v <= 1023:
                raise D2SError(f"{nm} must be 1..1023")
            c.set_stat(nm, v)
    if not auto_points:
        if stat_points is not None:
            c.set_stat("StatPoints", int(stat_points))
        if skill_points is not None:
            c.set_stat("SkillPoints", int(skill_points))
    lvl = c.get_stat("Level")
    if gold is not None:
        gold = int(gold)
        if not 0 <= gold <= max_gold(lvl):
            raise D2SError(f"gold must be 0..{max_gold(lvl)} at level {lvl}")
        c.set_stat("Gold", gold)
    if stashed_gold is not None:
        sg = int(stashed_gold)
        if not 0 <= sg <= MAX_STASH_GOLD:
            raise D2SError(f"stashed gold must be 0..{MAX_STASH_GOLD}")
        c.set_stat("StashedGold", sg)
    if c.get_stat("Gold") > max_gold(lvl):
        c.set_stat("Gold", max_gold(lvl))
        notes.append("gold clamped to the new level's carry limit")
    d_vit = c.get_stat("Vitality") - old_vit
    d_en = c.get_stat("Energy") - old_en
    if d_level or d_vit or d_en:
        recompute_pools(c, gd, d_level, d_vit, d_en)
    if auto_points:
        notes += recalc_points(c, gd)
    return notes


# ------------------------------------------------------------------ creation
def create_from_template(template_bytes: bytes, gd, *, name: str, class_id: int,
                         hardcore: bool, mode: int, remove_template_merc: bool = True) -> D2S:
    """Build a fresh level-1 character from the vendored v105 template.

    Never builds a file from scratch: every byte not listed below comes from the
    template. Changed: name, class, status (SC/HC, died cleared), mode marker,
    progression/last difficulty, mouse skills (-> Attack), quests (reset),
    waypoints (town only, whole 5-byte mask), stats (class base), skills (0), mercenary (removed).
    """
    errs = validate_name(name)
    if errs:
        raise D2SError("; ".join(errs))
    if not 0 <= class_id <= 7:
        raise D2SError("unknown class id")
    if mode not in (D.MODE_LOD, D.MODE_ROTW):
        raise D2SError("Milestone 1 creates Lord of Destruction (2) or Reign of the Warlock (3) characters only")
    if class_id == D.CLASS_WARLOCK and mode != D.MODE_ROTW:
        raise D2SError("Warlock requires Reign of the Warlock mode")
    c = D2S.parse(template_bytes)
    if c.mode != D.MODE_ROTW:
        raise D2SError("template is not a Reign of the Warlock v105 save")
    c.name = name
    c.head[D.OFF_CLASS] = class_id
    status = c.status & ~(D.STATUS_HARDCORE | D.STATUS_DIED | D.STATUS_LADDER)
    if hardcore:
        status |= D.STATUS_HARDCORE
    c.head[D.OFF_STATUS] = status
    c.head[D.OFF_LEVEL] = 1
    c.head[D.OFF_MOUSE_SKILLS:D.OFF_MOUSE_SKILLS + 16] = bytes(16)
    for diff in range(3):
        for w in range(48):           # fresh character: no quest state at all
            c.set_quest_word(diff, w, 0)
        c.set_waypoint_mask(diff, 1, preserve_high=False)   # town only
    c.head[D.OFF_PROGRESSION] = 0
    c.set_last_difficulty(0, 0)
    c.skills[:] = bytes(D.SKILLS_LEN)
    if remove_template_merc and c.merc_id:
        _remove_empty_merc(c)
    if mode == D.MODE_LOD:
        _strip_rotw_tail(c)
    c.head[D.OFF_MODE] = mode
    cs = gd.class_stats(D.CLASS_NAMES[class_id])
    base = {"Strength": cs["str"], "Dexterity": cs["dex"], "Vitality": cs["vit"], "Energy": cs["int"]}
    hp = cs["hpadd"] + cs["vit"]
    mana = cs["int"]
    stamina = cs["stamina"]
    c.stats = {**base, "StatPoints": 0, "SkillPoints": 0,
               "HP": hp * 256, "MaxHP": hp * 256, "Mana": mana * 256, "MaxMana": mana * 256,
               "Stamina": stamina * 256, "MaxStamina": stamina * 256,
               "Level": 1, "Experience": 0, "Gold": 0, "StashedGold": 0}
    c.stats_dirty = True
    return c


def _item_tail_layout(tail: bytes) -> dict:
    """Locate jf/kf in an item tail that has 0 character and 0 corpse items."""
    if tail[:4] != b"JM\x00\x00" or tail[4:8] != b"JM\x00\x00" or tail[8:10] != b"jf":
        raise D2SError("template tail is not the expected empty-item layout")
    return {"jf": 8}


def _remove_empty_merc(c: D2S) -> None:
    """Zero the 14-byte merc block and drop its (empty) 'JM' item list after 'jf'."""
    _item_tail_layout(c.tail)
    if c.tail[10:14] != b"JM\x00\x00" or c.tail[14:16] != b"kf":
        raise D2SError("template merc item list is not empty - refusing to remove merc")
    del c.tail[10:14]
    c.head[D.OFF_MERC:D.OFF_MERC + D.MERC_LEN] = bytes(D.MERC_LEN)


def _strip_rotw_tail(c: D2S) -> None:
    """LoD (mode 2) saves have no RotW '\\x01\\x00lf' demon block after the golem 'kf'."""
    if not c.tail.endswith(b"\x01\x00lf\x00\x00"):
        raise D2SError("template does not end with an empty RotW demon block")
    del c.tail[-6:]


# ------------------------------------------------------------------ point bank
SKILL_QUESTS = ((1, 1, 1), (2, 1, 1), (4, 1, 2))   # (act, slot, points) per difficulty
STAT_QUESTS = ((3, 1, 5),)


def _slot(act: int, slot: int) -> QuestSlot:
    return next(s for s in QUEST_SLOTS if s.act == act and s.slot == slot)


def earned_points(c: D2S, gd) -> dict:
    cs = gd.class_stats(c.class_name)
    lvl = c.get_stat("Level") or c.header_level
    stat = (cs.get("StatPerLevel") or 5) * (lvl - 1)
    skill = (cs.get("SkillsPerLevel") or 1) * (lvl - 1)
    q_stat = sum(p for d in range(3) for a, sl, p in STAT_QUESTS if quest_done(c, d, _slot(a, sl)))
    q_skill = sum(p for d in range(3) for a, sl, p in SKILL_QUESTS if quest_done(c, d, _slot(a, sl)))
    return {"level_stat": stat, "level_skill": skill, "quest_stat": q_stat, "quest_skill": q_skill,
            "stat": stat + q_stat, "skill": skill + q_skill}


def spent_points(c: D2S, gd) -> dict:
    cs = gd.class_stats(c.class_name)
    base = cs["str"] + cs["dex"] + cs["int"] + cs["vit"]
    attrs = sum(c.get_stat(n) for n in ("Strength", "Dexterity", "Vitality", "Energy"))
    return {"stat": max(0, attrs - base), "skill": sum(c.skills)}


def recalc_points(c: D2S, gd) -> list[str]:
    """Unspent points = earned (levels + quest rewards) - already allocated."""
    e, s = earned_points(c, gd), spent_points(c, gd)
    sp, kp = e["stat"] - s["stat"], e["skill"] - s["skill"]
    notes = []
    if sp < 0 or kp < 0:
        notes.append("more points are allocated than earned; unspent clamped to 0")
    sp, kp = max(0, min(sp, 1023)), max(0, min(kp, 255))
    c.set_stat("StatPoints", sp)
    c.set_stat("SkillPoints", kp)
    notes.append(f"unspent points: {sp} stat ({e['level_stat']} levels + {e['quest_stat']} quests"
                 f" - {s['stat']} allocated), {kp} skill ({e['level_skill']} levels + "
                 f"{e['quest_skill']} quests - {s['skill']} allocated)")
    return notes


# ------------------------------------------------------------------ skills (Milestone 3)
SKILL_MAX = 99
SKILL_SOFT_CAP = 20


def set_skills(c: D2S, gd, levels: list[int], *, auto_points: bool = True) -> list[str]:
    """Set the 30 hard skill levels (save order = the class's skills by id)."""
    if len(levels) != D.SKILLS_LEN:
        raise D2SError(f"expected {D.SKILLS_LEN} skill levels")
    vals = []
    for i, v in enumerate(levels):
        v = int(v)
        if not 0 <= v <= SKILL_MAX:
            raise D2SError(f"skill {i + 1}: level must be 0..{SKILL_MAX}")
        vals.append(v)
    c.skills[:] = bytes(vals)
    notes = []
    over = sum(1 for v in vals if v > SKILL_SOFT_CAP)
    if over:
        notes.append(f"{over} skill(s) above {SKILL_SOFT_CAP}: the game's own limit for hard points is "
                     f"{SKILL_SOFT_CAP}; higher values were not tested in game")
    if auto_points:
        notes += recalc_points(c, gd)
    return notes


def reset_stats(c: D2S, gd) -> list[str]:
    """Akara-style respec of attributes: Strength/Dexterity/Vitality/Energy back to the class
    base (CharStats), every earned stat point back to Stat Points Left. Life/Mana/Stamina
    follow the Vitality/Energy change (same deltas as the sheet editor)."""
    cs = gd.class_stats(c.class_name)
    old_vit, old_en = c.get_stat("Vitality"), c.get_stat("Energy")
    for nm, key in (("Strength", "str"), ("Dexterity", "dex"), ("Vitality", "vit"), ("Energy", "int")):
        c.set_stat(nm, int(cs[key]))
    d_vit, d_en = c.get_stat("Vitality") - old_vit, c.get_stat("Energy") - old_en
    if d_vit or d_en:
        recompute_pools(c, gd, 0, d_vit, d_en)
    e = earned_points(c, gd)
    c.set_stat("StatPoints", max(0, min(e["stat"], 1023)))
    return [f"attributes reset to the {c.class_name} base ({cs['str']}/{cs['dex']}/{cs['vit']}/{cs['int']}),"
            f" {min(e['stat'], 1023)} stat points to spend"]


def reset_skills(c: D2S, gd) -> list[str]:
    """All 30 skills to 0 and every earned skill point back to Skill Points Left."""
    c.skills[:] = bytes(D.SKILLS_LEN)
    e = earned_points(c, gd)
    c.set_stat("SkillPoints", max(0, min(e["skill"], 255)))
    return [f"all skills reset to 0, {min(e['skill'], 255)} skill points to spend"]


def rename_check(new_name: str, existing_stems: list[str], current: str) -> list[str]:
    """Validation for a rename (the file is saved under the new name; the original file stays)."""
    others = [s for s in existing_stems if s.lower() != current.lower()]
    return validate_name(new_name, others)
