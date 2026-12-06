# D2R Jamella Editor

An **offline character editor for Diablo II: Resurrected** (single-player save format v105,
patch 3.x incl. *Reign of the Warlock*). It runs as a small local web page on your own PC at
`http://127.0.0.1:8765/` - nothing is uploaded anywhere and no other computer can connect to it.

**Version 1.0.1** - Windows 10 / 11 - Python 3.11+ - MIT license

> **Disclaimer - please read.**
> D2R Jamella Editor is an **unofficial fan-made tool**. It is **not affiliated with, endorsed
> or supported by Blizzard Entertainment**. "Diablo" and "Diablo II: Resurrected" are trademarks
> of Blizzard Entertainment, Inc.
> - Use it for **offline / single-player characters only.** Using edited characters online
>   (Battle.net), on ladder, or for **trading** is **not supported** and may break Blizzard's
>   terms of use and get your account actioned. You use it at your own risk.
> - **Back up your saves** before editing. The editor makes a verified zip backup before every
>   save, but keep your own copy too.
> - The editor **never touches the game process, its memory or its network traffic**, and never
>   writes or modifies game files. It only reads your own installed game data (read-only) to get
>   names, tables and optional icons, and it only writes the `.d2s` character file you press *Save* on.
> - No Blizzard game files or art are included in this download.

## Contents
- [Features](#features) - [Screenshots](#screenshots) - [Requirements](#requirements)
- [Install (step by step)](#install-step-by-step) - [First-run setup](#first-run-setup)
- [Editing a character](#editing-a-character) - [Backups and restoring](#backups-and-restoring)
- [Where settings live](#where-settings-live) - [Updating](#updating) - [Uninstalling](#uninstalling)
- [Troubleshooting](#troubleshooting) - [FAQ](#faq) - [Known limitations](#known-limitations)
- [Credits and license](#credits-and-license)

## Features
- **Character sheet:** name (rename), level (with a *Level 99* button; experience follows),
  attributes, stat / skill points left (auto-calculated from level + quest rewards), life / mana /
  stamina, gold (person + stash), difficulty and starting town, Hardcore / Died / Ladder flags.
- **Respec like Akara** (reset stats, skills or both - no token needed).
- **Skills:** the class's three skill trees with a number box per skill, *Set all to N*.
- **Waypoints and quests** per act and difficulty, with *Select all / Clear all*.
- **Items:** an in-game-style inventory, paper doll (both weapon sets), belt, personal stash,
  Horadric Cube and mercenary equipment. Move, equip, duplicate, delete, socket / unsocket,
  re-roll values, edit properties.
- **Create items:** runewords (only valid bases offered), uniques, set items, magic / rare /
  crafted, charms (incl. Hellfire Torch, Annihilus, Gheed's Fortune, skill grand charms), normal
  and superior bases, potions, gems, runes and misc. Drop-legal limits by default; searchable
  pickers everywhere; live item preview.
- **Create a new level-1 character** of any class (incl. Warlock), softcore or hardcore.
- **All 8 classes**, including the *Reign of the Warlock* Warlock.
- **Safe saving:** you always edit a *staging copy*; your real file is only written when you
  press *Save*, after a verified zip backup of the save folder, an atomic write and a read-back
  check. Save is refused while `D2R.exe` is running.
- Optional: skill icons, item pictures and class portraits decoded **from your own game install**
  (read-only) - otherwise the editor shows generated sigils and lettered tiles.

## Screenshots
Screenshots use the MIT-licensed test characters shipped in `tests/fixtures` and the editor's
generated art (no game art).

| Character list | Stats |
|---|---|
| ![Character list](docs/screenshots/characters.png) | ![Stats tab](docs/screenshots/stats.png) |
| **Skills** | **Inventory** |
| ![Skills tab](docs/screenshots/skills.png) | ![Inventory tab](docs/screenshots/inventory.png) |

![Setup page](docs/screenshots/setup.png)

## Requirements
- **Windows 10 or 11** (64-bit).
- **Python 3.11 or newer** from **[python.org](https://www.python.org/downloads/windows/)**.
  During install tick **"Add python.exe to PATH"**. (The Microsoft Store "python" shortcut
  that opens the Store is not enough.)
- **Diablo II: Resurrected** installed (Battle.net or Steam), patch 3.x, so the editor can read item and
  skill tables. Without the game the character sheet still works, but the item editor is off.
- Internet **once**, on the first start, to download the editor's Python packages (Flask and its
  helpers, pinned in `requirements.txt`) into a private folder next to the editor.

## Install (step by step)
1. **Install Python** (see Requirements). Check it: open *Command Prompt* and type
   `py --version` or `python --version` - it should print 3.11 or newer.
2. **Download the editor:**
   - from the GitHub **Releases** page, download `D2R_Jamella_Editor-v1.0.1.zip`
     (optionally check it against `SHA256SUMS.txt`: `certutil -hashfile D2R_Jamella_Editor-v1.0.1.zip SHA256`),
     right-click the zip -> **Properties** -> tick **Unblock** if shown -> OK, then
     **Extract All...** to a folder of your choice, e.g. `C:\Users\<you>\Documents\D2R_Jamella_Editor`;
   - or clone it: `git clone https://github.com/scorchmuff1n/D2R_Jamella_Editor.git`.

   Do **not** put it inside the game folder or the save folder.
3. **Double-click `run.bat`.** On the first run it:
   - checks for Python 3.11+,
   - creates a private environment in the `.venv` folder next to it (nothing is installed
     system-wide),
   - installs the pinned packages from `requirements.txt` (about 1 minute),
   - starts the editor and opens your browser at `http://127.0.0.1:8765/`.

   Keep the black console window open while you use the editor; close it or press **Ctrl+C**
   in it to stop the editor. Later starts skip the setup and take a few seconds.
4. *Optional:* double-click **`create_shortcut.bat`** to get one desktop shortcut
   "D2R Jamella Editor" (with the editor icon) that starts `run.bat`. Delete the shortcut to undo.

## First-run setup
The first start opens the **Setup** page:

| Field | Default | Example |
|---|---|---|
| Game install folder (read only) | `C:\Program Files (x86)\Diablo II Resurrected` | `D:\Games\Diablo II Resurrected`, Steam: `C:\Program Files (x86)\Steam\steamapps\common\Diablo II Resurrected` |
| Save folder | `%USERPROFILE%\Saved Games\Diablo II Resurrected` | `C:\Users\<you>\Saved Games\Diablo II Resurrected` |

- Paste folder paths **without quotes** (Windows "Copy as path" adds quotes; the editor strips
  them, but plain is safest). The game folder is the one that contains `D2R.exe`.
- Leave **"Read game tables"** ticked and press **Save settings**. The editor reads the game's
  tables (experience, class stats, skills, items, affixes, names) from your install into its own
  cache. This is read-only and takes a few seconds; it is redone automatically after a game patch.
- **Game art (optional):** press **Extract game art now** to decode skill icons, item pictures
  and class portraits from your install into the editor's cache (read-only, in the background,
  takes up to a minute). Reload the page (Ctrl+F5) afterwards. Without it you get generated
  sigils and lettered tiles - everything still works.

## Editing a character
1. **Close Diablo II: Resurrected** (the editor refuses to save while `D2R.exe` runs, and the
   game would overwrite your changes anyway).
2. On **Characters**, click **edit (staging copy)** next to a character (*view* is read-only).
3. Change things in the tabs **Stats, Skills, Inventory, Waypoints, Quests, Mercenary**. Each
   panel has its own **Apply** button; applied changes go to the staging copy only.
   - Inventory: hover an item for its tooltip, click it to edit, right-click for Move /
     Duplicate / Make runeword / Delete, click an empty cell to create an item there.
   - **Reload** throws away your staged edits; **Close** leaves without saving.
4. Press **Save**. The editor backs up the whole save folder, writes the file safely and reads it
   back to verify. Then start the game and load the character.
5. **Rename** writes a *new* `.d2s` under the new name and leaves the original file alone -
   delete the old one yourself after checking the new one in game.

## Backups and restoring
- Before **every** save the editor zips your **entire save folder** (verified) to
  `%LOCALAPPDATA%\D2RHeroEditor\backups\` with a timestamp in the file name.
- **To restore:** close the game and the editor, open that folder (paste
  `%LOCALAPPDATA%\D2RHeroEditor\backups` into the Explorer address bar), open the zip from before
  the change and copy the `.d2s` file (and its companion files with the same name) back into
  your save folder, replacing the edited ones.
- Making your own copy of `Saved Games\Diablo II Resurrected` before your first edit is
  strongly recommended. Old backups are not deleted automatically - remove them when you like.

## Where settings live
Everything the editor writes (besides the `.d2s` you save) is in
`%LOCALAPPDATA%\D2RHeroEditor\` (e.g. `C:\Users\<you>\AppData\Local\D2RHeroEditor\`):

| Item | What |
|---|---|
| `settings.json` | game and save folder |
| `secret.key` | random key for the local session (never leaves your PC) |
| `cache\` | tables and optional art read from your game install |
| `staging\` | working copies of characters being edited |
| `backups\` | zip backups made before each save |

(The folder keeps the editor's original name so existing setups carry over.) The `.venv\`
folder inside the editor folder holds its Python packages. The editor does not use the
registry and installs nothing else.

## Updating
1. Stop the editor (close the console window).
2. Download the new zip and extract it **over** the old folder (or to a new folder).
3. Start `run.bat`. If `requirements.txt` changed it reinstalls the packages automatically.
   Settings, cache and backups carry over. Press **Ctrl+F5** once in the browser.

With git: `git pull`, then `run.bat`.

## Uninstalling
1. Stop the editor.
2. Delete the editor folder (this includes `.venv`).
3. Optional: delete `%LOCALAPPDATA%\D2RHeroEditor\` (settings, cache, staging copies and
   **backups** - keep the backups if you might need them).
4. Delete the desktop shortcut if you made one. Python itself can stay or be removed via
   *Settings -> Apps*.

Your characters in `Saved Games` and the game itself are not touched by uninstalling.

## Troubleshooting
| Problem | Fix |
|---|---|
| **"Python 3.11 or newer was not found"** / `'python' is not recognized` | Install Python from python.org with **"Add python.exe to PATH"** ticked (or re-run the installer -> *Modify* -> *Add Python to environment variables*). Open a **new** window and run `run.bat` again. If typing `python` opens the Microsoft Store, turn off *Settings -> Apps -> Advanced app settings -> App execution aliases -> python.exe / python3.exe*. |
| **"Port 8765 is already in use"** | The editor is probably already running - open `http://127.0.0.1:8765/`. Otherwise start it on another port from Command Prompt in the editor folder: `run.bat --port 8766`. |
| **Windows Defender SmartScreen: "Windows protected your PC"** when starting `run.bat` | Normal for downloaded `.bat` files. Click **More info -> Run anyway**, or right-click the zip -> Properties -> **Unblock** before extracting. `run.bat` is a short plain-text script - open it in Notepad to read what it does. |
| Setup fails while installing packages | Needs internet on the first run. Behind a proxy/firewall allow `pypi.org` and `files.pythonhosted.org`. Delete the `.venv` folder and run `run.bat` again. |
| **"Save folder not found"** | Use the folder that contains your `.d2s` files (default `C:\Users\<you>\Saved Games\Diablo II Resurrected`; start the game once offline so it exists), without quotes. If OneDrive moved *Saved Games*, the path may be under `C:\Users\<you>\OneDrive\...`. |
| Item editor disabled / "fallback" game data | Use the folder that contains `D2R.exe`, without quotes, e.g. `C:\Program Files (x86)\Diablo II Resurrected`. Press **Re-read game data** on Characters afterwards. |
| Page looks broken or old after an update | Press **Ctrl+F5** in the browser. |
| **Art extraction fails** / icons stay as letters | Optional feature. Make sure the game folder is right and the game is patched/installed completely (Battle.net -> Scan and Repair; Steam -> Properties -> Installed Files -> Verify integrity), then Setup -> *Extract game art now* and Ctrl+F5. Setup shows the reason. Everything else works without art. |
| "D2R.exe is running - close Diablo II: Resurrected before saving" | Close the game completely, then Save again. |
| "the save changed on disk since it was loaded" | The game saved the character after you opened it. Press **Reload** and redo the edit. |
| Character shows "cannot read" | Only v105 saves (D2R patch 3.x) are supported; the file is left alone. |
| Browser does not open | Open `http://127.0.0.1:8765/` yourself. Use `127.0.0.1` or `localhost` - other addresses are refused on purpose. |

## FAQ
**Is this safe for my Battle.net account?** Online characters live on Blizzard's servers; this
editor only edits offline `.d2s` files on your PC and has no online features. Do not try to use
edited characters online or for trading - that is unsupported and may violate Blizzard's terms.

**Does it read or change the game while it runs?** No. It never attaches to the game process,
reads its memory or network traffic, or changes game files. It only checks (with Windows
`tasklist`) whether `D2R.exe` is running so it can refuse to save.

**Does it need the internet?** Only once, to install its Python packages. The editor itself
works offline and listens only on `127.0.0.1` (your own PC).

**Why a web page?** It needs no installer or extra GUI libraries; your browser is the window.

**Will my edited items survive in game?** Items created in the default (drop-legal) modes follow
the game's own tables. *Advanced / unrestricted* options are marked non-standard and may be
changed or removed by the game.

**Can I edit the shared stash?** Not yet - see limitations.

**Does it run on Linux / macOS?** The editor targets Windows. `run.sh` exists for developers;
the save-safety check for a running game only works on Windows.

**How do I run the tests?** Double-click `run_tests.bat` (installs pytest into `.venv` on first
use). See [TESTING.md](TESTING.md).

## Known limitations
- **v105 saves only** (D2R patch 3.x). Older saves are shown as "cannot read" and never modified.
- **Some uniques / runewords cannot be generated:** a small number whose properties cannot be
  encoded with certainty (e.g. RotW-only properties missing from the property table, cold
  damage rows without a duration). The editor lists them as *unavailable* with the reason.
- **No shared stash (`.d2i`) editing.** Shared stash files are never written.
- **Mercenaries cannot be hired or dismissed** - you can edit an existing merc's type,
  experience and equipment.
- **Warlock portrait:** D2R 3.3 ships no own character-select art for the Warlock, so the
  Warlock always gets the generated sigil portrait.
- Hard skill points above 20 and *Advanced* properties are written but not guaranteed to be kept
  by the game.
- Names: ASCII letters, 2-15 characters, at most one `-` or `_`.
- If anything in a character's item list cannot be decoded with certainty, the whole item list
  is shown read-only and kept exactly as it was.

More details (save pipeline, item handling, file layout): [docs/TECHNICAL.md](docs/TECHNICAL.md).

## Credits and license
- **D2R Jamella Editor** - MIT License, (c) 2026 D2R Jamella Editor contributors - see [LICENSE](LICENSE).
- Save-format code and template from **d2r-horadric-tools** (MIT); test characters from
  **halbu** (MIT) and **d2s-rs** (MIT); format knowledge cross-checked against d2s / d2rmm-d2s,
  d2savior and d2s-rs (MIT). Python packages: Flask, Werkzeug, Jinja2, ItsDangerous, Click,
  Blinker, MarkupSafe (BSD/MIT). Full list and license texts: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
- Named after Jamella, the Act 4 healer and merchant in the Pandemonium Fortress.
- Diablo and Diablo II: Resurrected are trademarks of Blizzard Entertainment, Inc. This project
  is not affiliated with or endorsed by Blizzard Entertainment.

Security issues: see [SECURITY.md](SECURITY.md). Contributions: [CONTRIBUTING.md](CONTRIBUTING.md).
Changes: [CHANGELOG.md](CHANGELOG.md).
