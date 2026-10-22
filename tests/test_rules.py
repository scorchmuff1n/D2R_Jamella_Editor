import pytest

from hero_editor import d2s as D
from hero_editor import rules as R
from hero_editor.d2s import D2S, D2SError
from hero_editor.vendor.horadric.save import _XP_THRESHOLDS


# ----------------------------------------------------------------- names
@pytest.mark.parametrize("name", ["Ab", "Hero", "Sir-Lancelot", "Night_Owl", "ABCDEFGHIJKLMNO"])
def test_valid_names(name):
    assert R.validate_name(name) == []


@pytest.mark.parametrize("name", ["", "A", "ABCDEFGHIJKLMNOP", "1abc", "-abc", "abc-", "a-b-c",
                                  "a_b-c", "ab cd", "Zoë", "abc1", "CON", "Lpt1", "ab.d2s", "../x"])
def test_invalid_names(name):
    assert R.validate_name(name) != []


def test_duplicate_name_case_insensitive():
    assert R.validate_name("hero", existing=["Hero"]) != []


# ----------------------------------------------------------------- create
def _new(template_bytes, gd, **kw):
    args = dict(name="Fresh", class_id=0, hardcore=False, mode=3)
    args.update(kw)
    c = R.create_from_template(template_bytes, gd, **args)
    return D2S.parse(c.to_bytes())


@pytest.mark.parametrize("class_id", range(8))
def test_create_each_class(template_bytes, gd, class_id):
    c = _new(template_bytes, gd, class_id=class_id)
    cs = gd.class_stats(D.CLASS_NAMES[class_id])
    assert c.class_id == class_id
    assert c.name == "Fresh"
    assert c.get_stat("Level") == 1 and c.header_level == 1 and c.get_stat("Experience") == 0
    assert c.get_stat("Strength") == cs["str"] and c.get_stat("Energy") == cs["int"]
    assert c.get_stat("MaxHP") == (cs["hpadd"] + cs["vit"]) * 256
    assert c.mode == D.MODE_ROTW
    assert c.progression == 0 and c.last_difficulty == (0, 0)
    assert all(c.waypoint_raw(d) == 1 for d in range(3))
    assert all(c.quest_word(d, w) == 0 for d in range(3) for w in range(48))
    assert c.merc_id == 0 and bytes(c.head[D.OFF_MERC:D.OFF_MERC + D.MERC_LEN]) == bytes(14)
    assert bytes(c.skills) == bytes(30)


def test_create_warlock_requires_rotw(template_bytes, gd):
    with pytest.raises(D2SError, match="Warlock"):
        R.create_from_template(template_bytes, gd, name="Wl", class_id=7, hardcore=False, mode=2)


def test_create_hardcore_and_softcore_status(template_bytes, gd):
    hc = _new(template_bytes, gd, hardcore=True)
    sc = _new(template_bytes, gd, hardcore=False)
    assert hc.hardcore and not hc.died
    assert not sc.hardcore and not sc.died


def test_create_lod_strips_rotw_block(template_bytes, gd):
    c = _new(template_bytes, gd, mode=2, class_id=5)
    assert c.mode == D.MODE_LOD
    assert not bytes(c.tail).endswith(b"\x01\x00lf\x00\x00")
    assert bytes(c.tail).endswith(b"kf\x00")


def test_create_rejects_bad_name(template_bytes, gd):
    with pytest.raises(D2SError):
        R.create_from_template(template_bytes, gd, name="x", class_id=0, hardcore=False, mode=3)


# ----------------------------------------------------------------- level / stats
def test_level_edit_syncs_header_stats_and_exp(template_bytes, gd):
    c = _new(template_bytes, gd, class_id=4)
    hp0, mana0, st0 = c.get_stat("MaxHP"), c.get_stat("MaxMana"), c.get_stat("MaxStamina")
    R.apply_edits(c, gd, level=50)
    c2 = D2S.parse(c.to_bytes())
    assert c2.header_level == 50 and c2.get_stat("Level") == 50
    assert c2.get_stat("Experience") == _XP_THRESHOLDS[50 - 2] == gd.exp_for_level(50)
    assert c2.get_stat("StatPoints") == 49 * 5 and c2.get_stat("SkillPoints") == 49
    cs = gd.class_stats("Barbarian")
    assert c2.get_stat("MaxHP") == hp0 + round(49 * cs["LifePerLevel"] / 4 * 256)
    assert c2.get_stat("MaxMana") == mana0 + round(49 * cs["ManaPerLevel"] / 4 * 256)
    assert c2.get_stat("MaxStamina") == st0 + round(49 * cs["StaminaPerLevel"] / 4 * 256)
    assert c2.get_stat("HP") == c2.get_stat("MaxHP")


def test_level_99_exp(template_bytes, gd):
    c = _new(template_bytes, gd)
    R.apply_edits(c, gd, level=99)
    assert D2S.parse(c.to_bytes()).get_stat("Experience") == 3520485254


def test_base_stats_points_gold_edit(template_bytes, gd):
    c = _new(template_bytes, gd, class_id=1)
    R.apply_edits(c, gd, level=30, strength=100, dexterity=60, vitality=90, energy=120,
                  stat_points=7, skill_points=3, gold=250000, stashed_gold=1000000,
                  auto_points=False)
    c2 = D2S.parse(c.to_bytes())
    got = {k: c2.get_stat(k) for k in ("Strength", "Dexterity", "Vitality", "Energy",
                                       "StatPoints", "SkillPoints", "Gold", "StashedGold")}
    assert got == {"Strength": 100, "Dexterity": 60, "Vitality": 90, "Energy": 120,
                   "StatPoints": 7, "SkillPoints": 3, "Gold": 250000, "StashedGold": 1000000}


def test_gold_limits(template_bytes, gd):
    c = _new(template_bytes, gd)
    with pytest.raises(D2SError):
        R.apply_edits(c, gd, gold=10001)            # level 1 -> max 10000
    with pytest.raises(D2SError):
        R.apply_edits(c, gd, stashed_gold=2_500_001)
    with pytest.raises(D2SError):
        R.apply_edits(c, gd, level=100)


def test_extracted_tables_used_for_exp(template_bytes):
    from hero_editor.gamedata import GameData, fallback_tables
    t = fallback_tables()
    t["experience"] = [0, 0] + [10 * i for i in range(2, 100)]
    t["build_key"] = "x"
    g = GameData(t)
    c = _new(template_bytes, g)
    R.apply_edits(c, g, level=10)
    assert D2S.parse(c.to_bytes()).get_stat("Experience") == 100


# ----------------------------------------------------------------- quests
def test_complete_up_to_act_sets_documented_words(template_bytes, gd):
    c = _new(template_bytes, gd)
    R.complete_up_to_act(c, 0, 3)
    c = D2S.parse(c.to_bytes())
    for s in R.QUEST_SLOTS:
        assert c.quest_word(0, s.word) == (R.QUEST_DONE if s.act <= 3 else 0)
    assert [c.quest_word(0, w) for w in (0, 7, 8, 15, 16, 23)] == [1] * 6
    assert c.quest_word(0, 24) == 0 and c.quest_word(0, 28) == 0
    assert all(c.quest_word(1, w) == 0 for w in range(48))      # other difficulty untouched
    # absolute byte check: Normal Act1 q1 (Den of Evil) is word 1 -> file offset 403+10+2
    raw = c.to_bytes()
    assert raw[403 + 10 + 2:403 + 10 + 4] == b"\x01\x10"


def test_quest_slot_layout_matches_halbu():
    words = {(s.act, s.slot): s.word for s in R.QUEST_SLOTS}
    assert words[(1, 1)] == 1 and words[(1, 6)] == 6
    assert words[(2, 1)] == 9 and words[(3, 6)] == 22
    assert words[(4, 1)] == 25 and words[(4, 3)] == 27
    assert words[(5, 1)] == 35 and words[(5, 6)] == 40 == R.BAAL_WORD
    assert len(R.QUEST_SLOTS) == 27


def test_akara_and_unknown_words_untouched(template_bytes, gd):
    c = _new(template_bytes, gd)
    for w in range(41, 48):
        c.set_quest_word(0, w, 0x1234)
    R.complete_up_to_act(c, 0, 5)
    R.complete_up_to_act(c, 0, 0)
    assert all(c.quest_word(0, w) == 0x1234 for w in range(41, 48))


def test_progression_consistent_with_quests(template_bytes, gd):
    c = _new(template_bytes, gd)
    R.complete_up_to_act(c, 0, 5)
    R.sync_progression(c)
    assert c.progression == 5 and R.unlocked_difficulties(c) == 1
    R.complete_up_to_act(c, 1, 5)
    R.sync_progression(c)
    assert c.progression == 10 and R.unlocked_difficulties(c) == 2
    R.complete_up_to_act(c, 2, 5)
    R.sync_progression(c)
    assert c.progression == 15
    c.set_last_difficulty(2, 4)
    R.complete_up_to_act(c, 1, 2)                     # Nightmare reverted -> Hell locked
    notes = R.sync_progression(c)
    assert c.progression == 5 + 2 and c.last_difficulty == (1, 0) and notes


def test_per_quest_toggle(template_bytes, gd):
    c = _new(template_bytes, gd)
    s = [q for q in R.QUEST_SLOTS if (q.act, q.slot) == (3, 4)][0]   # Golden Bird (save slot 4)
    R.set_quest(c, 2, s, True)
    c = D2S.parse(c.to_bytes())
    assert R.quest_done(c, 2, s) and c.quest_word(2, 20) == R.QUEST_DONE
    assert sum(R.quest_done(c, 2, q) for q in R.QUEST_SLOTS) == 1


# ----------------------------------------------------------------- waypoints
def test_waypoints_all_act_single(template_bytes, gd):
    c = _new(template_bytes, gd)
    R.set_waypoints_all(c, 1, True)
    assert c.waypoint_mask(1) == (1 << 39) - 1
    R.set_waypoints_act(c, 0, 4, True)
    assert c.waypoint_mask(0) == 1 | (0b111 << 27)
    R.set_waypoint(c, 2, 38, True)                      # Worldstone Keep lvl 2
    c = D2S.parse(c.to_bytes())
    assert c.waypoint_mask(2) == 1 | (1 << 38)
    # absolute bytes: Hell block starts at 701 + 8 + 48; mask after the 02 01 header
    raw = c.to_bytes()
    o = 701 + 8 + 48
    assert raw[o:o + 2] == b"\x02\x01"
    assert int.from_bytes(raw[o + 2:o + 7], "little") == 1 | (1 << 38)
    R.set_waypoints_all(c, 1, False)
    assert c.waypoint_mask(1) == 1


def test_waypoint_high_bits_preserved_on_existing(template_bytes):
    c = D2S.parse(template_bytes)                       # template has all 40 bits set
    R.set_waypoints_all(c, 0, False)
    assert c.waypoint_mask(0) == 1 and c.waypoint_raw(0) == 1 | (1 << 39)


def test_town_waypoint_kept(template_bytes, gd):
    c = _new(template_bytes, gd)
    R.set_waypoint(c, 0, 0, False)
    assert c.waypoint_mask(0) & 1


# ----------------------------------------------------------------- difficulty byte
def test_last_difficulty_encoding(template_bytes, gd):
    c = _new(template_bytes, gd)
    c.set_last_difficulty(1, 2)
    assert bytes(c.head[0x98:0x9B]) == b"\x00\x82\x00"
    assert c.last_difficulty == (1, 2)


# ----------------------------------------------------------------- quest rewards / point bank
def _q(act, slot):
    return next(q for q in R.QUEST_SLOTS if (q.act, q.slot) == (act, slot))


def test_auto_points_levels_only(template_bytes, gd):
    c = _new(template_bytes, gd, class_id=8 - 1)          # Warlock
    R.apply_edits(c, gd, level=99)
    c = D2S.parse(c.to_bytes())
    assert c.get_stat("StatPoints") == 490 and c.get_stat("SkillPoints") == 98


def test_auto_points_all_quests_all_difficulties(template_bytes, gd):
    c = _new(template_bytes, gd, class_id=1)
    R.apply_edits(c, gd, level=99)
    for d in range(3):
        R.complete_up_to_act(c, d, 5)
    R.recalc_points(c, gd)
    c = D2S.parse(c.to_bytes())
    # 98 levels + 3 x (Den 1 + Radament 1 + Izual 2) = 110; 490 + 3 x Lam Esen 5 = 505
    assert c.get_stat("SkillPoints") == 110 and c.get_stat("StatPoints") == 505


def test_auto_points_subtracts_allocated(template_bytes, gd):
    c = _new(template_bytes, gd, class_id=1)
    cs = gd.class_stats("Sorceress")
    R.apply_edits(c, gd, level=10, strength=cs["str"] + 20)
    R.set_quest(c, 0, _q(1, 1), True)
    c.skills[0] = 3
    R.recalc_points(c, gd)
    assert c.get_stat("StatPoints") == 45 - 20 and c.get_stat("SkillPoints") == 9 + 1 - 3


def test_golden_bird_does_not_touch_life(template_bytes, gd):
    c = _new(template_bytes, gd)
    hp0 = c.get_stat("MaxHP")
    R.complete_up_to_act(c, 0, 3)
    assert c.get_stat("MaxHP") == hp0 and R.quest_done(c, 0, _q(3, 4))


def test_prison_of_ice_scroll_flag(template_bytes, gd):
    c = _new(template_bytes, gd)
    R.complete_up_to_act(c, 0, 5)
    w = c.quest_word(0, _q(5, 3).word)
    assert w == 0x1181
    assert R.quest_rewards_summary(c)["res"] == 10
    R.complete_up_to_act(c, 0, 4)
    assert c.quest_word(0, _q(5, 3).word) == 0 and R.quest_rewards_summary(c)["res"] == 0
