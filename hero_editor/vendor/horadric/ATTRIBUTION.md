# Vendored code: d2r-horadric-tools (MIT)

- Upstream: https://github.com/crabsmadethis/d2r-horadric-tools
- Commit: `87a100deb92abe977265fa9b84c495f37abeb3c7` (2026-05-27)
- License: MIT, Copyright (c) 2026 d2r-tools contributors. Full text in `LICENSE` (this folder).

| File here | Upstream path | Upstream SHA-256 | Changes |
|---|---|---|---|
| `save.py` | `d2r_chargen/save.py` | `14bb2acd902dae9cd2a2c0b7db3535efd185d7577d874f743efd52711e3fb873` | none |
| `casc.py` | `d2r_mod/casc.py` | `30994dc3b8cf262dab85e5a0cbb59510d4bb3e28a94e2154d774d32c5048cc46` | `from d2r_mod.build import DEFAULT_GAME_DIR` replaced by a local constant; docstring note added; `_parse_tvfs` takes an optional `key_size` (read the Steam build's 20-byte CFT keys) |
| `data/template.d2s` | `d2r_chargen/data/template.d2s` | `3b3636524b29f782fbebefcb6c5f672b54fdffea80953bcd29880ddd475fc8e3` | none |

What D2R Jamella Editor (formerly D2R Hero Editor) uses from them:
- `save.calc_checksum`, `save.CHAR_STAT_DEFS` (stat ids/bit widths), and - only as the
  fallback when the game install cannot be read - `save._XP_THRESHOLDS` and `save._CLASS_STATS`.
  Other functions in `save.py` (e.g. `set_difficulty`, `create_new_character`, `rebuild_items`)
  are NOT called: the editor has its own offset-verified writers (see `hero_editor/d2s.py`, `rules.py`).
- `casc._parse_build_info`, `_parse_build_config`, `_build_index`, `_read_blte`, `_parse_tvfs`
  (read-only CASC access). `casc.extract_vanilla` / `extract_single` are not used.
- `template.d2s` - the v105 Reign of the Warlock base for new characters.

NOT vendored (deliberately): `d2r_mod/deploy.py`, `casc_write.py`, `casc_tvfs.py` (CASC patching /
inject), any verify / game-launch / build pipeline code.
