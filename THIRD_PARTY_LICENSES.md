# Third-party notices and licenses

D2R Jamella Editor itself is MIT-licensed (see `LICENSE`). It contains or uses the following
third-party material. Nothing listed here is Blizzard Entertainment game data or art.

## 1. Included in this repository

| Component | Where | Origin | License |
|---|---|---|---|
| d2r-horadric-tools (`save.py`, `casc.py` with one import changed, `template.d2s`) | `hero_editor/vendor/horadric/` | https://github.com/crabsmadethis/d2r-horadric-tools, commit 87a100de | MIT, (c) 2026 d2r-tools contributors (text 1.1) |
| halbu test saves `Warlock_v105`, `barbclassic_v105`, `barbexp_v105`, `barbrotw_v105` | `tests/fixtures/` | https://github.com/feored/halbu `assets/test/` (files byte-identical to upstream) | MIT, (c) 2023 feor (text 1.2) |
| d2s-rs test saves `ChaosSC`, `Roka`, `Soska` | `tests/fixtures/d2s-rs/` | https://github.com/ResurrectedTrader/d2s-rs `tests/resources/105`, commit 435ea1c3 (byte-identical) | MIT, (c) 2026 ResurrectedTrader (text 1.3) |

Details of the vendored files and their upstream SHA-256 hashes: `hero_editor/vendor/horadric/ATTRIBUTION.md`.

**Format knowledge, no code copied:** the save layout (offsets, quest / waypoint structure, flag
bits) follows the documentation of halbu (MIT) and d2r-horadric-tools `docs/d2s_format.md`; the
item bit layout and item-code Huffman table were cross-checked against d2rmm-d2s (D2RMM fork of
dschu012/d2s, MIT, (c) 2022 Oleg Lokhvitsky), d2savior (MIT, (c) 2026 simshi) and d2s-rs (MIT).
`hero_editor/items.py` and the rest of the editor are original code.

**Test item layout data:** `tests/item_fixture.py` holds a small set of factual values (item
codes, English base names, inventory size, stack size, damage / durability numbers, save bit
widths of stats, item-type chains) for the items in the test saves, in the editor's cache
format. They are needed to decode the MIT test saves without a game install. They were derived
from published community copies of the game's item tables; no game file is included.

**Art:** the banner (`hero_editor/static/banner.png`), icon (`icon.png`, `favicon.ico`), class
sigils, ornaments and skill tiles are original and generated for this project (procedural
drawing / SVG / CSS). The banner lettering was rendered with the font **Cinzel** (c) The Cinzel
Project Authors, SIL Open Font License 1.1 (https://openfontlicense.org); the font itself is not
included. Any game art you see in the editor is decoded at run time from your own game install
into your local cache and is never part of this project.

## 2. Python packages installed by `run.bat` (not included, downloaded from PyPI)

| Package | Version | License |
|---|---|---|
| Flask | 3.1.3 | BSD-3-Clause |
| Werkzeug | 3.1.9 | BSD-3-Clause |
| Jinja2 | 3.1.6 | BSD-3-Clause |
| ItsDangerous | 2.2.0 | BSD-3-Clause |
| Click | 8.5.0 | BSD-3-Clause |
| Blinker | 1.9.0 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| colorama (Windows only) | 0.4.6 | BSD-3-Clause |

For the tests only (`requirements-dev.txt`): pytest 9.1.1 (MIT), pluggy 1.7.0 (MIT),
iniconfig 2.3.1 (MIT), packaging 26.3 (Apache-2.0 OR BSD-2-Clause), Pygments 2.21.0 (BSD-2-Clause).
`pip-audit` (2026-10-22) reported no known vulnerabilities for these versions.

## 3. Trademarks
Diablo and Diablo II: Resurrected are trademarks or registered trademarks of Blizzard
Entertainment, Inc. in the U.S. and/or other countries. This project is not affiliated with,
endorsed or sponsored by Blizzard Entertainment.

## License texts

### 1.1 d2r-horadric-tools
```
MIT License

Copyright (c) 2026 d2r-tools contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### 1.2 halbu
```
MIT License

Copyright (c) 2023 feor

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### 1.3 d2s-rs
```
MIT License

Copyright (c) 2026 ResurrectedTrader

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
