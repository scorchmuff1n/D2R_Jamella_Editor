"""Builds a tiny SYNTHETIC CASC install (no Blizzard data) that the vendored
read-only reader can parse: .build.info, build config, one .idx, data.000
with BLTE blobs, and a TVFS manifest. Table contents are made-up numbers.
build_fake_steam_install builds the Steam layout instead (no .build.info, no .idx:
data/NN-XXXXXXXX.data with raw BLTE blobs and zlib TVFS manifests)."""
from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path

BUILD_KEY = "0123456789abcdef0123456789abcdef"


def _ekey(name: str) -> bytes:
    return hashlib.md5(name.encode()).digest()


def _blte(payload: bytes) -> bytes:
    return b"BLTE" + struct.pack(">I", 0) + b"N" + payload


def _tvfs(entries: list[tuple[str, bytes]], key_size: int = 9) -> bytes:
    """entries: (path, CFT entry bytes: ekey9, or a Steam key16 + size4). Flat path table,
    one span per file. key_size goes into the header's EKey size field."""
    hdr_size = 0x26
    path_tab = bytearray()
    vfs_tab = bytearray()
    cft_tab = bytearray()
    for path, ek in entries:
        nb = path.encode()
        assert len(nb) < 255
        vfs_off = len(vfs_tab)
        path_tab += bytes([len(nb)]) + nb + b"\xff" + struct.pack(">I", vfs_off)
        cft_off = len(cft_tab)
        cft_tab += ek
        vfs_tab += bytes([1]) + struct.pack(">II", 0, 0) + struct.pack(">H", cft_off)
    # cft_offs_size is derived from cft_table_size: keep it in the 2-byte range
    cft_tab = cft_tab.ljust(0x100, b"\x00")
    p_off = hdr_size
    v_off = p_off + len(path_tab)
    c_off = v_off + len(vfs_tab)
    h = bytearray(hdr_size)
    h[0:4] = b"TVFS"
    h[4] = 1
    h[5] = hdr_size
    h[6] = key_size
    h[7] = key_size
    struct.pack_into(">I", h, 8, 0)
    struct.pack_into(">I", h, 0x0C, p_off)
    struct.pack_into(">I", h, 0x10, len(path_tab))
    struct.pack_into(">I", h, 0x14, v_off)
    struct.pack_into(">I", h, 0x18, len(vfs_tab))
    struct.pack_into(">I", h, 0x1C, c_off)
    struct.pack_into(">I", h, 0x20, len(cft_tab))
    return bytes(h + path_tab + vfs_tab + cft_tab)


def synthetic_tables() -> dict[str, bytes]:
    classes = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin", "Warlock"]
    exp_rows = ["Level\t" + "\t".join(classes) + "\tExpRatio", "MaxLvl\t" + "\t".join(["99"] * 8) + "\t10"]
    for lvl in range(0, 100):
        v = 0 if lvl == 0 else 1000 * lvl * lvl + 1   # synthetic, NOT the game's curve
        exp_rows.append(f"{lvl}\t" + "\t".join([str(v)] * 8) + "\t1024")
    cs_cols = ["class", "str", "dex", "int", "vit", "stamina", "hpadd", "LifePerLevel", "StaminaPerLevel",
               "ManaPerLevel", "LifePerVitality", "StaminaPerVitality", "ManaPerMagic", "StatPerLevel", "SkillsPerLevel"]
    cs_rows = ["\t".join(cs_cols)]
    for i, c in enumerate(classes[:5] + ["Expansion"] + classes[5:]):
        if c == "Expansion":
            cs_rows.append("Expansion" + "\t" * (len(cs_cols) - 1))
            continue
        cs_rows.append("\t".join([c, str(11 + i), "12", "13", "14", "50", "40", "8", "4", "8", "8", "4", "8", "5", "1"]))
    lv = ["Name\tId\tLevelName\tWaypoint\tAct"]
    for i in range(39):
        lv.append(f"Lvl{i}\t{i + 1}\tSynthLevel{i}\t{i}\t0")
    lv.append("NoWp\t99\tSynthNoWp\t255\t0")
    strings = [{"id": 1, "Key": "SynthLevel3", "enUS": "Synthetic Wood"},
               {"id": 2, "Key": "qstsa1q3", "enUS": "Synthetic Quest A1S3"}]
    return {
        "data/global/excel/experience.txt": "\r\n".join(exp_rows).encode(),
        "data/global/excel/charstats.txt": "\r\n".join(cs_rows).encode(),
        "data/global/excel/levels.txt": "\r\n".join(lv).encode(),
        "data/global/excel/unrelated.txt": b"x\ty\r\n1\t2",
        "data/local/lng/strings/levels.json": json.dumps(strings).encode("utf-8"),
    }


def build_fake_install(root: Path, files: dict[str, bytes] | None = None) -> Path:
    files = files if files is not None else synthetic_tables()
    root.mkdir(parents=True, exist_ok=True)
    (root / ".build.info").write_text(
        "Branch!STRING:0|Active!DEC:1|Build Key!HEX:16|Version!STRING:0\n"
        f"us|1|{BUILD_KEY}|9.9.99999\n")
    entries = [(p, _ekey(p)[:9]) for p in files]
    blobs = [(ek, _blte(files[p])) for p, ek in entries]
    tv = _blte(_tvfs(entries))
    vfs_ekey_full = _ekey("vfs-2-manifest")
    blobs.append((vfs_ekey_full[:9], tv))
    data_dir = root / "data" / "data"
    data_dir.mkdir(parents=True)
    archive = bytearray()
    idx_entries = bytearray()
    for ek, blob in blobs:
        off = len(archive)
        archive += bytes(30) + blob            # 30-byte entry header precedes BLTE
        idx_entries += ek + off.to_bytes(5, "big") + struct.pack("<I", 30 + len(blob))
    (data_dir / "data.000").write_bytes(bytes(archive))
    idx = bytearray(0x28)
    struct.pack_into("<I", idx, 0x20, len(idx_entries))
    (data_dir / "0000000001.idx").write_bytes(bytes(idx + idx_entries))
    cfg_dir = root / "data" / "config" / BUILD_KEY[:2] / BUILD_KEY[2:4]
    cfg_dir.mkdir(parents=True)
    (cfg_dir / BUILD_KEY).write_text(
        f"# Build Configuration\nvfs-2 = {'ab' * 16} {vfs_ekey_full.hex()}\n")
    return root


def build_fake_steam_install(root: Path, files: dict[str, bytes] | None = None,
                             old_files: dict[str, bytes] | None = None) -> Path:
    """Steam layout. The current manifest (dataversionbuild 200) sits in 00-00000002.data; an
    optional older one (build 100, old_files) in 00-00000003.data, so that a higher file
    number alone must not win. Blobs go to bucket 10 (file name '10-...': decimal bucket)."""
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    archive = bytearray()

    def manifest(fs: dict[str, bytes], build: int) -> bytes:
        fs = {**fs, "data/global/dataversionbuild.txt": str(build).encode()}
        entries = []
        for p, payload in fs.items():
            blob = _blte(payload)
            key = _ekey(f"{build}:{p}")[:9] + bytes([10, 1]) + len(archive).to_bytes(5, "big")
            archive.extend(blob)
            entries.append((p, key + struct.pack(">I", len(blob))))
        return zlib.compress(_tvfs(entries, key_size=16)) + bytes(137)   # real ones have a trailer too

    files = files if files is not None else synthetic_tables()
    (data_dir / "00-00000002.data").write_bytes(manifest(files, 200))
    if old_files is not None:
        (data_dir / "00-00000003.data").write_bytes(manifest(old_files, 100))
    (data_dir / "10-00000001.data").write_bytes(bytes(archive))
    (root / "D2R.exe").write_bytes(b"")
    return root
