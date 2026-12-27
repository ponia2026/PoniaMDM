# License of the data folder shipped with PoniaMDM

This applies to `poniaident.pidb` and the other files in this `dat` folder, not to the PoniaMDM program
(GPL-3.0-or-later, `LICENSE.md`) and not to the PoniaIdent program (AGPL-3.0-or-later, `poniaident/LICENSE`).

## What the pack is

A compiled table of facts read from four lists: set names, parents, titles, driver ratings, ROM file names, sizes and
CRC32 values. It holds no ROM data and no emulator. `pack_manifest.json` records each input with its size, SHA-256 and
set count. Unlike the pack published with PoniaIdent, this one also contains the FBNeo and MAME 2010 lists.

| List | Source | Terms |
|---|---|---|
| FBNeo 1.0.0.03 (`fbneo -listinfo`) | https://github.com/finalburnneo/FBNeo | FBNeo license, **non-commercial only**; full text in `FBNeo-license.txt` |
| MAME 2003-Plus list | libretro-database `metadat/mame/MAME 2003-Plus XML.xml` | CC BY-SA 4.0 (file); MAME 0.78 terms (`MAME2003-Plus-LICENSE.md`) |
| MAME 2010 list | libretro-database `metadat/mame/MAME 2010 XML.xml` | MAME 0.139 terms, **non-commercial only** |
| MAME 0.289 (`mame -listxml`) | https://github.com/mamedev/mame | program output of GPL-2.0-or-later code (`MAME-COPYING.txt`, `GPL-2.0.txt`) |

## Terms

1. The parts that come from the MAME 2003-Plus list are offered under
   [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/): credit the sources in `ATTRIBUTION.md` and share
   changed or derived versions under the same license.
2. Because the pack also holds the FBNeo and MAME 2010 lists, **the pack as a whole may only be used and passed on
   non-commercially**, for free. It may not be sold or bundled into a paid product.
3. Do not add terms to the pack or lock it with technical measures.

Not legal advice and not reviewed by a lawyer.
