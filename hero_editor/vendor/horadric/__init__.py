"""Vendored subset of crabsmadethis/d2r-horadric-tools (MIT License).

Upstream: https://github.com/crabsmadethis/d2r-horadric-tools
Commit:   87a100deb92abe977265fa9b84c495f37abeb3c7 (2026-05-27)
See LICENSE (upstream MIT license) and ATTRIBUTION.md in this folder.

Only these files are vendored:
  save.py           (d2r_chargen/save.py, unmodified)
  casc.py           (d2r_mod/casc.py, read-only CASC reader; 1 import line changed)
  data/template.d2s (d2r_chargen/data/template.d2s, unmodified, v105 template)
Deploy / inject / CASC-write / verify / game-launch code is NOT vendored.
"""
