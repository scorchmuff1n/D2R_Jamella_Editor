import struct

import pytest

from hero_editor import d2s as D
from hero_editor.d2s import D2S, D2SError, decode_stats, encode_stats
from hero_editor.vendor.horadric.save import calc_checksum


def independent_checksum(data: bytes) -> int:
    """Second, independent implementation of the documented D2S checksum."""
    cs = 0
    for i, b in enumerate(data):
        if 12 <= i < 16:
            b = 0
        carry = 1 if cs & 0x80000000 else 0
        cs = ((cs << 1) & 0xFFFFFFFF) + b + carry
        cs &= 0xFFFFFFFF
    return cs


def test_template_is_v105_rotw(template_bytes):
    magic, ver, size, csum = struct.unpack_from("<IIII", template_bytes, 0)
    assert (magic, ver, size) == (0xAA55AA55, 105, len(template_bytes))
    c = D2S.parse(template_bytes)
    assert c.mode == D.MODE_ROTW


def test_roundtrip_unmodified_template_byte_identical(template_bytes):
    assert D2S.parse(template_bytes).to_bytes() == template_bytes


def test_checksum_matches_header_and_independent_impl(template_bytes):
    stored = struct.unpack_from("<I", template_bytes, 12)[0]
    assert calc_checksum(template_bytes) == stored
    assert independent_checksum(template_bytes) == stored


def test_checksum_recomputed_after_edit(template_bytes):
    c = D2S.parse(template_bytes)
    c.set_stat("Strength", 77)
    out = c.to_bytes()
    assert struct.unpack_from("<I", out, 8)[0] == len(out)
    assert struct.unpack_from("<I", out, 12)[0] == independent_checksum(out)
    assert D2S.parse(out).get_stat("Strength") == 77


def test_corrupt_checksum_rejected(template_bytes):
    b = bytearray(template_bytes)
    b[-1] ^= 0xFF
    with pytest.raises(D2SError, match="checksum"):
        D2S.parse(bytes(b))


def test_wrong_version_rejected(template_bytes):
    b = bytearray(template_bytes)
    struct.pack_into("<I", b, 4, 99)
    struct.pack_into("<I", b, 12, 0)
    struct.pack_into("<I", b, 12, calc_checksum(b))
    with pytest.raises(D2SError, match="version"):
        D2S.parse(bytes(b))


def test_misplaced_section_rejected(template_bytes):
    b = bytearray(template_bytes)
    b[403:407] = b"Wxx!"
    struct.pack_into("<I", b, 12, 0)
    struct.pack_into("<I", b, 12, calc_checksum(b))
    with pytest.raises(D2SError, match="Woo"):
        D2S.parse(bytes(b))


def test_stats_bitstream_roundtrip():
    stats = {"Strength": 1023, "Energy": 1, "Dexterity": 55, "Vitality": 300, "StatPoints": 17,
             "SkillPoints": 255, "HP": 5000 * 256, "MaxHP": 5000 * 256, "Mana": 256, "MaxMana": 256,
             "Stamina": 300 * 256, "MaxStamina": 300 * 256, "Level": 99, "Experience": 3520485254,
             "Gold": 990000, "StashedGold": 2500000}
    enc = encode_stats(stats)
    dec, _order, n = decode_stats(enc)
    assert dec == stats and n == len(enc)


def test_stat_out_of_range(template_bytes):
    c = D2S.parse(template_bytes)
    with pytest.raises(D2SError):
        c.set_stat("Strength", 1024)
    with pytest.raises(D2SError):
        c.set_stat("Level", 128)


def test_tail_preserved_verbatim(template_bytes):
    c = D2S.parse(template_bytes)
    tail = bytes(c.tail)
    c.set_stat("Gold", 1)
    assert D2S.parse(c.to_bytes()).tail == tail
