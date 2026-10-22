#!/usr/bin/env sh
# Non-Windows/dev launcher (the editor itself targets Windows).
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3 -m venv .venv
[ -f .venv/installed.ok ] || { .venv/bin/python -m pip install -q -r requirements.txt && touch .venv/installed.ok; }
exec .venv/bin/python -m hero_editor "$@"
