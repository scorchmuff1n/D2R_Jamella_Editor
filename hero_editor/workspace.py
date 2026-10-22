"""Staging copies + the guarded save pipeline.

Load:   a .d2s from the save folder is read (read-only) and copied into a staging
        folder under the editor's data dir. All edits go to that staging copy.
Save:   1. refuse if D2R.exe is running (tasklist)
        2. re-validate the staged bytes (full parse, size, checksum)
        3. target must be <save_dir>/<Name>.d2s (no other names/extensions/folders)
        4. existing char: refuse if the on-disk file changed since it was loaded
           new char: refuse if any file with that stem already exists
        5. timestamped zip backup of the ENTIRE save folder (verified)
        6. atomic write (temp file in the save folder + os.replace)
        7. read back from disk: byte-identical + full re-parse; on failure the
           previous file is restored (or the new file removed)
        Item edits (Milestone 2): if the staged item list differs from the original,
        the item tables must be loaded, the staged list must parse losslessly, the
        corpse/merc/golem/follower bytes must be identical, and every original item
        must be either byte-identical, moved/re-stacked only, or deleted.
Never touched: .d2i stash files and companion .ma*/.map/.key/.ctl files.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import d2s as D
from .backup import backup_save_folder
from .d2s import D2S, D2SError
from .guard import ensure_not_running
from .rules import validate_name


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class SaveRefused(RuntimeError):
    pass


def list_characters(save_dir) -> list[dict]:
    out = []
    p = Path(save_dir)
    if not p.is_dir():
        return out
    for f in sorted(p.glob("*.d2s"), key=lambda x: x.name.lower()):
        info = {"file": f.name, "stem": f.stem}
        try:
            c = D.parse_file(f)
            info.update(name=c.name, cls=c.class_name, level=c.get_stat("Level") or c.header_level,
                        mode=c.mode_name, hardcore=c.hardcore, ok=True)
        except (D2SError, OSError) as e:
            info.update(ok=False, error=str(e))
        out.append(info)
    return out


def safe_target(save_dir, name: str) -> Path:
    if validate_name(name):
        raise SaveRefused(f"invalid character name {name!r}")
    root = Path(save_dir).resolve()
    t = (root / f"{name}.d2s").resolve()
    if t.parent != root or t.suffix != ".d2s":
        raise SaveRefused("target escapes the save folder")
    return t


@dataclass
class Staged:
    token: str
    folder: Path
    meta: dict

    @property
    def path(self) -> Path:
        return self.folder / "staged.d2s"

    def load(self) -> D2S:
        return D2S.parse(self.path.read_bytes())

    def store(self, c: D2S) -> None:
        b = c.to_bytes()
        D2S.parse(b)  # never stage something we cannot read back
        self.path.write_bytes(b)


class Workspace:
    def __init__(self, settings):
        self.s = settings
        self.s.staging_dir.mkdir(parents=True, exist_ok=True)

    # -------------------------------------------------- staging
    def _new(self, meta: dict, data: bytes) -> Staged:
        token = secrets.token_hex(8)
        folder = self.s.staging_dir / token
        folder.mkdir(parents=True)
        st = Staged(token, folder, meta)
        (folder / "meta.json").write_text(json.dumps(meta), "utf-8")
        st.path.write_bytes(data)
        return st

    def get(self, token: str) -> Staged:
        if not token.isalnum():
            raise KeyError(token)
        folder = self.s.staging_dir / token
        meta = json.loads((folder / "meta.json").read_text("utf-8"))
        return Staged(token, folder, meta)

    def stage_existing(self, filename: str) -> Staged:
        root = Path(self.s.save_dir).resolve()
        src = (root / filename).resolve()
        if src.parent != root or src.suffix.lower() != ".d2s":
            raise SaveRefused("only .d2s files directly inside the save folder can be opened")
        data = src.read_bytes()             # read-only access to the user's save
        c = D2S.parse(data)
        return self._new({"source": src.name, "orig_sha256": sha256(data), "orig_name": c.name}, data)

    def stage_new(self, c: D2S) -> Staged:
        return self._new({"source": None, "orig_sha256": None, "orig_name": None}, c.to_bytes())

    def discard(self, token: str) -> None:
        shutil.rmtree(self.get(token).folder, ignore_errors=True)

    # -------------------------------------------------- commit
    def commit(self, token: str, runner=None, item_tables=None) -> dict:
        ensure_not_running(runner)
        st = self.get(token)
        data = st.path.read_bytes()
        c = D2S.parse(data)                          # validates size + checksum
        orig_tail = None
        if st.meta.get("source"):
            src = Path(self.s.save_dir).resolve() / st.meta["source"]
            if src.is_file():
                orig_tail = bytes(D2S.parse(src.read_bytes()).tail)
        item_report = verify_items(c, orig_tail, item_tables)
        root = Path(self.s.save_dir).resolve()
        if not root.is_dir():
            raise SaveRefused(f"save folder does not exist: {root}")
        target = safe_target(root, c.name)
        previous: bytes | None = None
        renamed = bool(st.meta["source"]) and c.name != st.meta["orig_name"]
        if renamed:
            # rename = save under the new name; the original file is left untouched
            src = root / st.meta["source"]
            if src.is_file() and sha256(src.read_bytes()) != st.meta["orig_sha256"]:
                raise SaveRefused("the save changed on disk since it was loaded (game played?) - reload it")
            stems = {p.stem.lower() for p in root.iterdir()}
            if c.name.lower() in stems:
                raise SaveRefused("a character/file with the new name already exists in the save folder")
        elif st.meta["source"]:
            if target.name != st.meta["source"]:
                raise SaveRefused("target file does not match the loaded file")
            if not target.is_file():
                raise SaveRefused("the original file is gone")
            previous = target.read_bytes()
            if sha256(previous) != st.meta["orig_sha256"]:
                raise SaveRefused("the save changed on disk since it was loaded (game played?) - reload it")
        else:
            stems = {p.stem.lower() for p in root.iterdir()}
            if c.name.lower() in stems:
                raise SaveRefused("a character/file with this name already exists in the save folder")
        backup = backup_save_folder(root, self.s.backup_dir)
        tmp = root / f".{c.name}.d2s.d2rhe-tmp"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
        try:
            back = target.read_bytes()
            if back != data:
                raise SaveRefused("read-back differs from the written bytes")
            again = D2S.parse(back)
            if again.name != c.name or again.stats != D2S.parse(data).stats:
                raise SaveRefused("read-back re-parse mismatch")
        except Exception:
            if previous is not None:
                target.write_bytes(previous)
            else:
                target.unlink(missing_ok=True)
            raise
        renamed_from = st.meta["source"] if renamed else None
        st.meta.update(source=target.name, orig_sha256=sha256(data), orig_name=c.name)
        (st.folder / "meta.json").write_text(json.dumps(st.meta), "utf-8")
        return {"target": str(target), "renamed_from": renamed_from, "backup": str(backup), "size": len(data),
                "sha256": sha256(data), "checksum": f"0x{c.original_checksum:08X}",
                "items": item_report}


def verify_items(c: D2S, orig_tail: bytes | None, item_tables) -> str:
    """Independent pre-write check of the item list (see module docstring)."""
    from . import items as I
    tail = bytes(c.tail)
    if orig_tail is not None and tail == orig_tail:
        return "item list unchanged (written verbatim)"
    empty_new = orig_tail is None and tail[:4] == b"JM\x00\x00"
    if empty_new:
        return "no items"
    if item_tables is None:
        raise SaveRefused("the item list was changed but the item tables are not loaded, so it cannot be verified")
    kw = {"expansion": c.mode >= D.MODE_LOD, "has_merc": bool(c.merc_id)}
    try:
        new = I.ItemBlock.parse(tail, item_tables, **kw)
    except I.ItemParseError as e:
        raise SaveRefused(f"staged item list does not verify: {e}") from None
    if orig_tail is None:
        return f"{len(new.player)} items (new character)"
    try:
        old = I.ItemBlock.parse(orig_tail, item_tables, **kw)
    except I.ItemParseError as e:
        raise SaveRefused(f"original item list cannot be read, item edits refused: {e}") from None
    if new.pre != old.pre or new.post != old.post or (new.merc is None) != (old.merc is None):
        raise SaveRefused("corpse/golem/follower data differs from the original - refusing to write")
    bad = [it for it in new.player + new.merc_items if not it.exact]
    if bad:
        raise SaveRefused(f"{len(bad)} staged item(s) do not re-encode exactly - refusing to write")
    d = I.diff_blocks(old, new)
    merc = f", mercenary {len(new.merc_items)} items" if new.merc is not None else ""
    return (f"items: {d['kept']} unchanged, {d['moved']} moved, {d['requantified']} re-stacked, "
            f"{len(d['edited'])} edited, {len(d['deleted'])} deleted, {len(d['added'])} added{merc}")
