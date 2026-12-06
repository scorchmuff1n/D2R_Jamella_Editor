"""Read-only extraction of the few game tables the editor needs.

Source: the user's own D2R install via the vendored, read-only horadric CASC
reader: the Battle.net layout (.build.info, Data/data/*.idx + data.NNN) or the
Steam layout (no .build.info; Data/NN-XXXXXXXX.data with zlib TVFS manifests).
Nothing is ever written to the game folder: files are read into memory, parsed,
and only the derived numbers/names are cached as JSON under the editor's own
data folder, keyed by the CASC build key.

If extraction is unavailable, a minimal fallback is used:
  * experience thresholds + class base stats: numeric tables that ship inside
    the vendored MIT-licensed horadric save.py (no Blizzard data files shipped)
  * waypoint / quest names: generic labels ("Act 1 - waypoint 3")
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import zlib
from pathlib import Path

from . import itemtables as _it
from .vendor.horadric import casc as _casc
from .vendor.horadric.save import _XP_THRESHOLDS, _CLASS_STATS

EXCEL = "data/global/excel/"
NEEDED_EXCEL = ("experience.txt", "charstats.txt", "levels.txt")
ITEM_EXCEL = _it.TABLE_FILES          # optional: item editor tables
EXT_EXCEL = _it.EXTENDED_FILES        # optional: Milestone 3 tables
STRINGS_PREFIX = "data/local/lng/strings/"
CACHE_SCHEMA = 5   # 5: + affix classspecific, skill IconCel (v0.3.2); 4: + auto prefix, StaffMods, QualityItems (v0.3.1); 2: + item tables (Milestone 2); 3: + affix/unique/set/runeword/skill tables


class ExtractionError(RuntimeError):
    pass


# ----------------------------------------------------------------- fallback
def _fallback_class_stats() -> dict[str, dict]:
    out = {}
    for cls, v in _CLASS_STATS.items():
        out[cls.capitalize()] = {
            "str": v["base_str"], "dex": v["base_dex"], "vit": v["base_vit"], "int": v["base_en"],
            "stamina": v["base_stamina"], "hpadd": v["hpadd"],
            "LifePerLevel": v["life_per_level"], "ManaPerLevel": v["mana_per_level"],
            "StaminaPerLevel": v["stamina_per_level"], "LifePerVitality": v["life_per_vit"],
            "ManaPerMagic": v["mana_per_magic"], "StaminaPerVitality": v["stamina_per_vit"],
            "StatPerLevel": 5, "SkillsPerLevel": 1,
        }
    return out


def fallback_tables() -> dict:
    return {
        "schema": CACHE_SCHEMA,
        "source": "fallback (vendored horadric numeric tables; generic labels)",
        "build_key": None,
        "experience": [0, 0] + list(_XP_THRESHOLDS),   # index = level
        "class_stats": _fallback_class_stats(),
        "waypoint_names": {},
        "quest_names": {},
        "item_tables": None,
        "item_tables_error": "item tables need the game install (Setup -> read game tables)",
    }


# ----------------------------------------------------------------- parsing
def _read_tsv(raw: bytes) -> list[dict[str, str]]:
    text = raw.decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(text), delimiter="\t"))


def parse_experience(raw: bytes) -> list[int]:
    """experience.txt: row N holds the experience needed to reach level N+1,
    so the threshold for level L is row L-1 (row 0 = 0, row 1 = level 2)."""
    rows = _read_tsv(raw)
    by_row: dict[int, int] = {}
    for r in rows:
        lvl = (r.get("Level") or "").strip()
        col = (r.get("Amazon") or "").strip()
        if lvl.isdigit() and col.isdigit():
            by_row[int(lvl)] = int(col)
    exp = [0] * 100
    for level in range(2, 100):
        if level - 1 not in by_row:
            raise ExtractionError(f"experience.txt has no row {level - 1}")
        exp[level] = by_row[level - 1]
    if any(exp[i] >= exp[i + 1] for i in range(1, 99)):
        raise ExtractionError("experience.txt thresholds are not strictly increasing")
    return exp


_CS_COLS = ("str", "dex", "int", "vit", "stamina", "hpadd", "LifePerLevel", "StaminaPerLevel",
            "ManaPerLevel", "LifePerVitality", "StaminaPerVitality", "ManaPerMagic",
            "StatPerLevel", "SkillsPerLevel")


def parse_charstats(raw: bytes) -> dict[str, dict]:
    out = {}
    for r in _read_tsv(raw):
        cls = (r.get("class") or "").strip()
        if not cls or cls.lower() == "expansion":
            continue
        try:
            out[cls.capitalize()] = {k: int((r.get(k) or "0").strip() or 0) for k in _CS_COLS}
        except ValueError:
            continue
    if "Amazon" not in out:
        raise ExtractionError("charstats.txt has no Amazon row")
    return out


def _strings_lookup(strings_files: dict[str, bytes]) -> dict[str, str]:
    table: dict[str, str] = {}
    # item-*.json first so item codes (e.g. "hp1") resolve to item names
    order = sorted(strings_files, key=lambda p: (not p.lower().rsplit("/", 1)[-1].startswith("item-"), p))
    for _path in order:
        raw = strings_files[_path]
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except Exception:
            continue
        if isinstance(data, list):
            for e in data:
                if isinstance(e, dict) and "Key" in e and isinstance(e.get("enUS"), str):
                    table.setdefault(e["Key"], e["enUS"])
    return table


def _string_ids(strings_files: dict[str, bytes]) -> dict[str, int]:
    """Key -> numeric string id (the save stores runeword names by this id)."""
    ids: dict[str, int] = {}
    for _path in sorted(strings_files):
        try:
            data = json.loads(strings_files[_path].decode("utf-8-sig"))
        except Exception:
            continue
        if isinstance(data, list):
            for e in data:
                if isinstance(e, dict) and isinstance(e.get("id"), int) and e.get("Key"):
                    ids.setdefault(e["Key"], e["id"])
    return ids


def parse_skill_tabs(charstats_raw: bytes, strings: dict[str, str]) -> dict[str, list[str]]:
    out = {}
    for r in _read_tsv(charstats_raw):
        cls = (r.get("class") or "").strip()
        if cls and cls != "Expansion":
            out[cls.capitalize()] = [strings.get((r.get(f"StrSkillTab{i}") or "").strip(), "") for i in (1, 2, 3)]
    return out


def parse_waypoints(levels_raw: bytes, strings: dict[str, str]) -> dict[str, str]:
    names = {}
    for r in _read_tsv(levels_raw):
        wp = (r.get("Waypoint") or "").strip()
        if wp.isdigit() and int(wp) < 255:
            key = (r.get("LevelName") or r.get("Name") or "").strip()
            names[wp] = strings.get(key, key)
    return names


def parse_quest_names(strings: dict[str, str]) -> dict[str, str]:
    """Quest titles keyed 'act-slot' from string keys qstsa<act>q<slot>.

    NOTE: the mapping string-number -> save slot is assumed to be save order;
    this is unverified against a real install (see TESTING.md)."""
    out = {}
    for act in range(1, 6):
        for slot in range(1, 7):
            v = strings.get(f"qstsa{act}q{slot}")
            if v:
                out[f"{act}-{slot}"] = v
    return out


# ----------------------------------------------------------------- CASC (read-only)
def _ensure_not_inside(path: Path, game_dir: Path) -> None:
    p, g = path.resolve(), game_dir.resolve()
    if p == g or g in p.parents:
        raise ExtractionError("refusing to place editor data inside the game folder")


# ---- Steam layout. Data/NN-XXXXXXXX.data (NN decimal bucket, XXXXXXXX hex file number) hold
# raw BLTE blocks; a few of them are instead zlib-compressed TVFS manifests (one per data build).
# There are no .idx files: the 16-byte key of each manifest entry is EKey[9] + bucket[1] +
# file[1] + offset[5, big-endian], and the 4 bytes after it are the encoded (BLTE) size.
_STEAM_RE = re.compile(r"(\d{2})-([0-9a-f]{8})\.data", re.I)
_STEAM_KEY = 20
_steam_memo: dict = {}


def _steam_data_dir(game_dir: str) -> str | None:
    for sub in ("data", "Data"):
        d = os.path.join(game_dir, sub)
        if os.path.isdir(d):
            return d
    return None


def _steam_read(data_dir: str, key: bytes) -> bytes:
    name = f"{key[9]:02d}-{key[10]:08x}.data"
    off, size = int.from_bytes(key[11:16], "big"), int.from_bytes(key[16:20], "big")
    with open(os.path.join(data_dir, name), "rb") as f:
        f.seek(off)
        blob = f.read(size)
    if len(blob) != size:
        raise ValueError(f"{name}: short read at 0x{off:x}")
    return _casc._decompress_blte(blob)


def _steam_load_manifest(path: str) -> tuple[bytes, dict[str, bytes]] | None:
    """(compressed bytes, {path: 20-byte key}) if the file is a zlib TVFS manifest, else None."""
    with open(path, "rb") as f:
        head = f.read(2)
        if len(head) < 2 or head[0] != 0x78 or (head[0] << 8 | head[1]) % 31:
            return None
        raw = head + f.read()
    try:
        tvfs = zlib.decompressobj().decompress(raw)
    except zlib.error:
        return None
    if tvfs[:4] != b"TVFS":
        return None
    return raw, _casc._parse_tvfs(tvfs, key_size=_STEAM_KEY)


def _steam_manifest(game_dir: str) -> tuple[str, str] | None:
    """(build key, manifest path) of a Steam-layout install, or None. The newest data build wins
    (data/global/dataversionbuild.txt); remembered until the data files change."""
    data_dir = _steam_data_dir(game_dir)
    if not data_dir:
        return None
    try:
        names = sorted(n for n in os.listdir(data_dir) if _STEAM_RE.fullmatch(n))
        sig = (data_dir, tuple((n, st.st_size, st.st_mtime_ns)
                               for n in names for st in [os.stat(os.path.join(data_dir, n))]))
    except OSError:
        return None
    if not names:
        return None
    if sig in _steam_memo:
        return _steam_memo[sig]
    best = None
    for n in names:
        path = os.path.join(data_dir, n)
        try:
            got = _steam_load_manifest(path)
        except (OSError, ValueError):
            continue
        if not got:
            continue
        raw, files = got
        build = 0
        try:
            dv = files.get("data/global/dataversionbuild.txt")
            build = int(_steam_read(data_dir, dv).strip() or 0) if dv else 0
        except (OSError, ValueError):
            pass
        rank = (build, n)
        if best is None or rank > best[0]:
            best = (rank, "steam" + hashlib.sha1(raw).hexdigest(), path)
    result = (best[1], best[2]) if best else None
    _steam_memo.clear()
    _steam_memo[sig] = result
    return result


def build_key(game_dir: str | os.PathLike) -> str:
    game_dir = str(game_dir)
    try:
        return _casc._parse_build_info(game_dir)
    except FileNotFoundError as e:
        steam = _steam_manifest(game_dir)
        if steam:
            return steam[0]
        raise ExtractionError(f"no D2R game data in {game_dir} (neither .build.info nor Steam "
                              "data/*.data files): is this the folder that contains D2R.exe?") from e
    except Exception as e:  # noqa: BLE001
        raise ExtractionError(f"cannot read .build.info: {e}") from e


def is_steam_layout(game_dir: str | os.PathLike) -> bool:
    return not os.path.isfile(os.path.join(str(game_dir), ".build.info")) and \
        _steam_manifest(str(game_dir)) is not None


def read_casc_files(game_dir: str | os.PathLike, wanted) -> dict[str, bytes]:
    """Return {tvfs_path: bytes} for paths where wanted(path) is True. Read-only."""
    game_dir = str(game_dir)
    if is_steam_layout(game_dir):
        s = CascSession(game_dir)
        try:
            return {p: s.read(p) for p in s.paths() if wanted(p)}
        except Exception as e:  # noqa: BLE001
            raise ExtractionError(f"Steam data read failed: {e}") from e
    data_dir = os.path.join(game_dir, "data", "data")
    try:
        config = _casc._parse_build_config(game_dir)
        index = _casc._build_index(data_dir)
        ek = bytes.fromhex(config["vfs-2"][1])[:9]
        if ek not in index:
            raise ExtractionError("vfs-2 manifest not found in CASC index")
        a, off, size = index[ek]
        file_map = _casc._parse_tvfs(_casc._read_blte(data_dir, a, off, size))
    except ExtractionError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ExtractionError(f"CASC read failed: {e}") from e
    out = {}
    for path, ekey in file_map.items():
        if wanted(path) and ekey in index:
            a, off, size = index[ekey]
            out[path] = _casc._read_blte(data_dir, a, off, size)
    return out


class CascSession:
    """One read-only view of the install's CASC storage: every VFS manifest of the build
    config merged (the HD art may sit in another manifest than the excel files)."""

    def __init__(self, game_dir: str | os.PathLike):
        self.game_dir = str(game_dir)
        self.steam = is_steam_layout(self.game_dir)
        if self.steam:
            self._init_steam()
            return
        self.data_dir = os.path.join(self.game_dir, "data", "data")
        try:
            config = _casc._parse_build_config(self.game_dir)
            self.index = _casc._build_index(self.data_dir)
            self.files: dict[str, bytes] = {}
            keys = sorted((k for k in config if re.fullmatch(r"vfs-\d+", k)), key=lambda k: int(k[4:]))
            for k in keys:
                vals = config[k]
                if len(vals) < 2:
                    continue
                ek = bytes.fromhex(vals[1])[:9]
                if ek not in self.index:
                    continue
                try:
                    a, off, size = self.index[ek]
                    for path, ekey in _casc._parse_tvfs(_casc._read_blte(self.data_dir, a, off, size)).items():
                        self.files.setdefault(path.lower(), ekey)
                except Exception:  # noqa: BLE001 - not every vfs-N is a TVFS manifest
                    continue
        except Exception as e:  # noqa: BLE001
            raise ExtractionError(f"CASC read failed: {e}") from e
        if not self.files:
            raise ExtractionError("no TVFS manifest found in the CASC build config")

    def _init_steam(self) -> None:
        self.data_dir = _steam_data_dir(self.game_dir)
        try:
            _, path = _steam_manifest(self.game_dir)
            _, files = _steam_load_manifest(path)
        except Exception as e:  # noqa: BLE001
            raise ExtractionError(f"Steam data read failed: {e}") from e
        self.files = {p.lower(): k for p, k in files.items() if len(k) == _STEAM_KEY}
        self.index = None
        if not self.files:
            raise ExtractionError("the Steam data manifest lists no files")

    def paths(self):
        return self.files.keys()

    def has(self, path: str) -> bool:
        ek = self.files.get(path.lower())
        return ek is not None and (self.steam or ek in self.index)

    def read(self, path: str) -> bytes:
        ek = self.files.get(path.lower())
        if ek is not None and self.steam:
            return _steam_read(self.data_dir, ek)
        if ek is None or ek not in self.index:
            raise KeyError(path)
        a, off, size = self.index[ek]
        return _casc._read_blte(self.data_dir, a, off, size)


def extract(game_dir: str | os.PathLike, cache_dir: str | os.PathLike) -> dict:
    """Extract + cache. Returns the tables dict. Never writes to game_dir."""
    game_dir, cache_dir = Path(game_dir), Path(cache_dir)
    _ensure_not_inside(cache_dir, game_dir)
    key = build_key(game_dir)
    cached = load_cache(cache_dir, key)
    if cached:
        return cached

    def wanted(p: str) -> bool:
        lp = p.lower()
        return (lp.startswith(EXCEL) and lp[len(EXCEL):] in NEEDED_EXCEL + ITEM_EXCEL + EXT_EXCEL) or \
               (lp.startswith(STRINGS_PREFIX) and lp.endswith(".json"))

    files = read_casc_files(game_dir, wanted)
    by_name = {p.lower()[len(EXCEL):]: b for p, b in files.items() if p.lower().startswith(EXCEL)}
    missing = [n for n in NEEDED_EXCEL if n not in by_name]
    if missing:
        raise ExtractionError(f"missing in CASC: {', '.join(missing)}")
    strings_files = {p: b for p, b in files.items() if p.lower().startswith(STRINGS_PREFIX)}
    strings = _strings_lookup(strings_files)
    tables = {
        "schema": CACHE_SCHEMA,
        "source": f"extracted from game install (build key {key})",
        "build_key": key,
        "experience": parse_experience(by_name["experience.txt"]),
        "class_stats": parse_charstats(by_name["charstats.txt"]),
        "waypoint_names": parse_waypoints(by_name["levels.txt"], strings),
        "quest_names": parse_quest_names(strings),
        "item_tables": None,
        "item_tables_error": None,
    }
    try:
        miss = [n for n in ITEM_EXCEL if n not in by_name]
        if miss:
            raise ValueError(f"missing in CASC: {', '.join(miss)}")
        tables["item_tables"] = _it.parse_item_tables(by_name, strings)
    except Exception as e:  # noqa: BLE001 - items are optional; the rest still works
        tables["item_tables_error"] = f"item tables could not be read: {e}"
    try:
        ext, problems = _it.parse_extended_tables(by_name, strings, _string_ids(strings_files))
    except Exception as e:  # noqa: BLE001
        ext, problems = {}, [str(e)]
    tables["skills"] = ext.get("skills") or {}
    tables["skill_tabs"] = parse_skill_tabs(by_name["charstats.txt"], strings)
    if tables["item_tables"] is not None:
        tables["item_tables"]["ext"] = ext
        tables["item_tables"]["ext_problems"] = problems
    save_cache(cache_dir, key, tables)
    return tables


def cache_path(cache_dir: Path, key: str) -> Path:
    safe = "".join(ch for ch in key if ch.isalnum())[:64] or "unknown"
    return Path(cache_dir) / safe / "gamedata.json"


def load_cache(cache_dir, key: str) -> dict | None:
    p = cache_path(Path(cache_dir), key)
    if p.is_file():
        try:
            t = json.loads(p.read_text("utf-8"))
            if t.get("schema") == CACHE_SCHEMA and t.get("build_key") == key:
                return t
        except Exception:  # noqa: BLE001
            return None
    return None


def save_cache(cache_dir, key: str, tables: dict) -> Path:
    p = cache_path(Path(cache_dir), key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(tables, indent=1), "utf-8")
    return p


# ----------------------------------------------------------------- facade
class GameData:
    def __init__(self, tables: dict | None = None):
        self.t = tables or fallback_tables()
        fb = fallback_tables()
        # classes missing from an extracted charstats fall back individually
        for k, v in fb["class_stats"].items():
            self.t["class_stats"].setdefault(k, v)

    @property
    def source(self) -> str:
        return self.t["source"]

    @property
    def is_fallback(self) -> bool:
        return self.t.get("build_key") is None

    @property
    def item_tables(self):
        """ItemTables for the item editor, or None (fallback / extraction problem)."""
        if not hasattr(self, "_items"):
            from .items import ItemTables
            blk = self.t.get("item_tables")
            self._items = ItemTables(blk) if blk else None
        return self._items

    @property
    def item_tables_error(self) -> str | None:
        if self.item_tables is not None:
            return None
        return self.t.get("item_tables_error") or "item tables are not loaded (Setup -> read game tables)"

    def exp_for_level(self, level: int) -> int:
        level = max(1, min(99, int(level)))
        return 0 if level == 1 else int(self.t["experience"][level])

    def class_skills(self, class_name: str) -> list[dict]:
        """The class's 30 skills in save order (byte i of the 'if' block), each with
        name/page/row/col when the extracted skill tables are available, else a generic list."""
        code = {"Amazon": "ama", "Sorceress": "sor", "Necromancer": "nec", "Paladin": "pal",
                "Barbarian": "bar", "Druid": "dru", "Assassin": "ass", "Warlock": "war"}.get(class_name.capitalize())
        sk = self.t.get("skills") or {}
        rows = sorted((int(k), v) for k, v in sk.items() if code and v.get("cls") == code)
        tabs = (self.t.get("skill_tabs") or {}).get(class_name.capitalize()) or []
        out = []
        for i in range(30):
            if len(rows) >= 30 and rows[i][1].get("page"):
                sid, v = rows[i]
                page = int(v["page"])
                out.append({"i": i, "id": sid, "name": v.get("n") or v.get("k") or f"Skill {i + 1}",
                            "page": page, "row": int(v.get("row") or 0), "col": int(v.get("col") or 0),
                            "rl": int(v.get("rl") or 0), "ic": v.get("ic")})
            else:
                out.append({"i": i, "id": None, "name": f"Skill {i + 1}", "page": 0, "row": 0, "col": 0, "rl": 0})
        if all(o["page"] for o in out):
            for o in out:
                o["tree"] = o["page"] - 1        # SkillPage 1..3 = charstats StrSkillTab1..3
        else:
            for o in out:
                o["tree"], o["row"], o["col"] = o["i"] // 10, o["i"] % 10 + 1, 1
        return out

    def skill_tree_names(self, class_name: str) -> list[str]:
        import re
        tabs = (self.t.get("skill_tabs") or {}).get(class_name.capitalize()) or []
        if len(tabs) != 3 or not all(tabs):
            return ["Tree 1", "Tree 2", "Tree 3"]
        return [re.sub(r"^\s*[%+d]+\s*to\s+", "", t).strip() or f"Tree {i + 1}" for i, t in enumerate(tabs)]

    def class_stats(self, class_name: str) -> dict:
        cs = self.t["class_stats"].get(class_name.capitalize())
        if cs is None:
            raise KeyError(f"no class stats for {class_name}")
        return cs

    def waypoint_name(self, index: int) -> str:
        from .rules import WP_ACT_START
        n = self.t["waypoint_names"].get(str(index))
        if n:
            return n
        act = max(a for a in range(5) if WP_ACT_START[a] <= index)
        return f"Act {act + 1} - waypoint {index - WP_ACT_START[act] + 1}"

    def quest_name(self, act: int, slot: int) -> str:
        return self.t["quest_names"].get(f"{act}-{slot}") or f"Act {act} - quest slot {slot}"
