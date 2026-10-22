"""'Is D2R running?' guard (Windows tasklist). Saving is refused while it runs."""
from __future__ import annotations

import os
import subprocess

PROCESS_NAME = "D2R.exe"


class GameRunningError(RuntimeError):
    pass


def _tasklist_output() -> str:
    return subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {PROCESS_NAME}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def is_game_running(runner=None) -> bool:
    """True if D2R.exe is listed by tasklist. On non-Windows hosts (dev/test box)
    there is no D2R, so it returns False unless a runner is injected (tests)."""
    if runner is None:
        if os.name != "nt":
            return False
        runner = _tasklist_output
    try:
        out = runner()
    except Exception as e:  # noqa: BLE001 - fail closed: unknown state = refuse
        raise GameRunningError(f"could not check for {PROCESS_NAME}: {e}") from e
    return f'"{PROCESS_NAME.lower()}"' in out.lower()


def ensure_not_running(runner=None) -> None:
    if is_game_running(runner):
        raise GameRunningError(f"{PROCESS_NAME} is running - close Diablo II: Resurrected before saving")
