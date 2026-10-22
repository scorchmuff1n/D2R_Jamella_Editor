"""Timestamped zip backup of the ENTIRE save folder (all files, recursively)."""
from __future__ import annotations

import datetime as _dt
import os
import zipfile
from pathlib import Path


def backup_save_folder(save_dir: str | os.PathLike, backup_dir: str | os.PathLike) -> Path:
    save_dir, backup_dir = Path(save_dir).resolve(), Path(backup_dir).resolve()
    if backup_dir == save_dir or save_dir in backup_dir.parents:
        raise ValueError("backup folder must not be inside the save folder")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = backup_dir / f"saves-{stamp}.zip"
    files = [p for p in save_dir.rglob("*") if p.is_file()]
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(save_dir).as_posix())
    with zipfile.ZipFile(target) as z:
        if z.testzip() is not None or len(z.namelist()) != len(files):
            raise OSError("backup zip verification failed")
    return target
