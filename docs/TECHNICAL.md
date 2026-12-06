# Technical notes

## Game data read from your install (read-only)
On Setup the editor reads these tables from the game's CASC storage into memory and caches the
derived numbers / names as JSON in `%LOCALAPPDATA%\D2RHeroEditor\cache\<build>\`, keyed by
game build: `experience.txt`, `charstats.txt`, `levels.txt`, `armor.txt`, `weapons.txt`,
`misc.txt`, `itemtypes.txt`, `itemstatcost.txt`, and (optional) `properties.txt`,
`magicprefix.txt`, `magicsuffix.txt`, `rareprefix.txt`, `raresuffix.txt`, `uniqueitems.txt`,
`setitems.txt`, `sets.txt`, `runes.txt`, `gems.txt`, `skills.txt`, `skilldesc.txt`,
`automagic.txt`, `qualityitems.txt` and the English string tables. A missing optional table
only disables the feature that needs it. Without tables the character sheet uses bundled
fallback numbers and the item editor is read-only.

Two storage layouts are recognised (`hero_editor/gamedata.py`):
- **Battle.net**: `.build.info` -> build config -> `Data/data/*.idx` + `data.NNN`, TVFS manifests
  from the build config. Cache key = the build key.
- **Steam** (no `.build.info`): `Data/NN-XXXXXXXX.data` (`NN` decimal bucket, `XXXXXXXX` hex file
  number). Most hold raw, back-to-back BLTE blocks; a few are zlib-compressed TVFS manifests, one
  per data build (the newest `data/global/dataversionbuild.txt` wins). There is no index: each
  manifest CFT entry is a 16-byte key `EKey[9] + bucket[1] + file[1] + offset[5, BE]` followed by
  the 4-byte encoded size. Cache key = `steam` + SHA-1 of the chosen manifest file.

Optional art: skill icons (`data/hd/global/ui/spells/<class>/*skillicon.sprite`), item
graphics (`data/hd/items/items.json` -> `data/hd/global/ui/items/...sprite`) and the classic
character-select portraits (`data/global/ui/frontend/*.dc6`) are decoded to PNG into
`cache\<build>\art\`. Nothing is ever written to the game folder.

## What Save does
1. Refuses if `D2R.exe` is running (Windows `tasklist`); if that check fails, Save is refused.
2. Re-parses the staged file (size, checksum, section markers).
3. **Items:** if the item list changed, the staged list must decode losslessly and re-encode
   exactly; corpse / golem / Warlock follower bytes must be identical to the original; every
   original item must be byte-identical, moved / re-stacked, edited on purpose (same GUID) or
   deleted. Each item edit is also checked when it is made.
4. Only `<save folder>\<Name>.d2s` is accepted as target; refuses if the file changed on disk
   since you opened it. A renamed character must not collide with an existing file.
5. Makes a timestamped, verified zip of the entire save folder in `backups\`.
6. Atomic write (temp file + rename), then read-back: byte-identical + full re-parse, else rollback.

Never written or deleted: `.d2i` shared-stash files, companion `.ma*` / `.map` / `.key` /
`.ctl` files, anything in the game folder.

## How items are kept safe
Every item is read field by field (quality data, affix / unique / set ids, runeword id,
personalized name, defense / durability, quantity, sockets, property lists incl. set and
runeword lists, chronicle data, socketed children) and the reader proves for each item that
encoding those fields gives back the exact original bytes. Untouched items are written from
their original bytes; a move rewrites only the location bits; "set quantity" only the quantity
bits. New and edited items are encoded, read back and compared field by field. If anything in a
character's item list cannot be decoded with certainty (ears, unknown stats or item codes, ...)
the whole item list is read-only and kept verbatim.

## Equipment rules
Slot types from the game tables, class-only items, two-handed weapons (Barbarians may one-hand
1-or-2-handed swords), dual wield only for Barbarian and Assassin (two claws), bows with arrows /
crossbows with bolts, belt capacity and potion / scroll-only belt slots. Mercenary: Act 1 bows,
Act 2 polearms / spears, Act 3 one-handed swords + shields, Act 5 swords; no class items.

## Code layout
See `MANIFEST.md` (file list with SHA-256). Core: `hero_editor/d2s.py` (save parse / write),
`items.py` (item records and write guards), `itemgen.py` (item generation), `equip.py`
(equipment, belt, mercenary rules), `itemtext.py` (names and property lines), `itemtables.py`,
`rules.py`, `workspace.py` (staging + save pipeline), `gamedata.py` / `gameart.py` / `dc6.py`
(read-only extraction), `webapp.py` + `templates/` + `static/` (UI; no external assets).
