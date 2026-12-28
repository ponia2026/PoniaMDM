# NOTICE

## PoniaMDM (Ponia Metadata Manager)

Copyright (C) 2026 Equuleus Works.

Licensed under the GNU General Public License, version 3 or (at your option) any later version
(`SPDX-License-Identifier: GPL-3.0-or-later`). The full license text is in `LICENSE.md`.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.

The name "Ponia" and the Ponia logo (`frontend/public/ponia_mark.svg`, `packaging/ponia_mark.png`,
`packaging/ponia.ico`) are the property of Equuleus Works. All rights reserved. The GPL grants no
trademark rights.

## Relationship to other projects

PoniaMDM is an independent tool. It reads the text metadata format used by Pegasus Frontend
(https://github.com/mmatyas/pegasus-frontend, Copyright (C) 2017-2020 Mátyás Mustoha) and by
EmulationStation / EmuELEC (`gamelist.xml`), and writes the Ponia format. It contains no code from those
projects and is not affiliated with, or endorsed by, their authors. All product, platform and game names
mentioned or produced by the tool belong to their respective owners.

## Third-party components bundled in the Windows executable

| Component | License |
|---|---|
| Python (CPython) | PSF License |
| Vue.js | MIT |
| FastAPI, Starlette, Pydantic, AnyIO, h11, idna, annotated-types, typing-extensions | MIT / BSD-3-Clause / PSF |
| Uvicorn, httptools, Click | BSD-3-Clause |
| pywebview, proxy_tools, bottle | BSD-3-Clause / MIT |
| pythonnet, clr_loader, cffi, pycparser | MIT / BSD-3-Clause |
| opencc-python-reimplemented and the OpenCC dictionaries | Apache-2.0 |
| py7zr, pybcj, pyppmd, inflate64, multivolumefile | LGPL-2.1-or-later |
| pyzstd, Brotli, pycryptodomex, psutil, texttable | BSD-3-Clause / MIT / BSD-2-Clause / public domain |
| watchfiles, websockets, PyYAML, setuptools, tzdata | MIT / BSD-3-Clause / MIT / MIT / Apache-2.0 |
| PyInstaller bootloader | GPL-2.0-or-later with the bootloader exception |

Each component keeps its own license; their license texts are available from the upstream projects.

## Arcade check components (in `_internal`)

| Folder | What | License |
|---|---|---|
| `poniaident/` | PoniaIdent 1.0.0-rc12, unmodified release build. Source: https://github.com/ponia2026/PoniaIdent/tree/v1.0.0-rc12 | AGPL-3.0-or-later (`poniaident/LICENSE`, `poniaident/LICENSING.md`) |
| `poniaident/dat/` | data pack built from the FBNeo, MAME 2003-Plus, MAME 2010 and MAME 0.289 lists, plus PoniaIdent's L1 index and published real-run results (`l3_results.tsv`, AGPL-3.0-or-later like PoniaIdent) | see `poniaident/dat/licenses/PACK-LICENSE.md` and `ATTRIBUTION.md`; non-commercial as a whole |
| `cores/` | libretro cores fbneo, mame2003_plus, mamearcade (libretro buildbot binaries) | see `cores/CORES.txt`: FBNeo license and MAME 0.78 license (non-commercial), GPL-2.0-or-later |
| `runner/` | ponia-l3run, built from `runner/` in this repository; `runner/libretro.h` is MIT (The RetroArch team) | GPL-3.0-or-later |

PoniaMDM is distributed free of charge. Because of the FBNeo and MAME 2003-Plus / 2010 terms, this package as a whole
must not be sold or bundled into a paid product. No ROM is included; the tool only reads the user's own files.
MAME, FinalBurn Neo, libretro and Neo Geo are names of their owners, used only to describe compatibility.
