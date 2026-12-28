# PoniaMDM (Ponia Metadata Manager)

English | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md)

Windows desktop app that converts game metadata into Ponia metadata (`metadata.ponia.txt`) and checks arcade romsets
on your own computer.

Stack: Python (FastAPI + pywebview) / Vue 3 (Vite).

## Convert
- Pegasus Frontend (`metadata.pegasus.txt`)
- EmuELEC / EmulationStation (`gamelist.xml`)
- A folder of ROMs you organised yourself: the platform of each file comes from its extension, the contents of an
  archive, a disc header and the folder name. Keep one platform per folder; files that cannot be told apart follow
  the rest of the folder.

Each source gets a `metadata.ponia.txt` written next to the existing metadata; originals, images and ROMs are never
modified. A re-run overwrites only files this tool wrote, and "Delete data" removes only those. For a folder source
there is an option to replace a `metadata.ponia.txt` somebody else wrote (the old file is kept as `.bak`, and the
titles and descriptions in it are carried over).

Text can be kept as it is, written in Traditional Chinese, or written in Simplified Chinese (the script the source
already uses is disabled).

## Arcade check
Reads every arcade archive with [PoniaIdent](https://github.com/ponia2026/PoniaIdent) (included): complete sets,
missing files, missing parents and bios. It then runs the games on the libretro cores on this computer and lists
what plays. Files that PoniaIdent already has real runs of are listed as playing without running them again.

- A play button opens a game in a window with picture and sound, so you can judge by eye.
- A bios folder you name is used before anything found in the scanned tree; a warning says when a bios is short for a core.
- The runs you make can be exported as a batch (`runs.csv` + `scan.json`) for PoniaIdent. Nothing is uploaded.
- The cores are a separate download (the `arcade-pack` release), fetched the first time you open the check.

No ROM or bios file is included.

## Layout
- `backend/ponia_mdm/` - API, detection, converters, writer, arcade check
- `runner/` - `ponia-l3run`, the small program that loads a core and runs one game (also the play window)
- `frontend/` - Vue 3 UI (`src/locales/` holds the UI strings in nine languages, zh-TW is the source language)
- `docs/` - Ponia metadata definition and the PoniaGDB plan

## Run from source
```
cd frontend && npm install && npm run build
cd ../backend && python3 -m ponia_mdm.app            # native window (pywebview), browser fallback
python3 -m ponia_mdm.app --headless --lan            # server only, open http://<host>:8765/
python3 -m ponia_mdm convert pegasus <roms folder>   # command line: pegasus | emuelec | folder
```

## Windows portable build
Unzip `PoniaMDM-portable.zip` anywhere and run `PoniaMDM.exe`: no installer, settings are saved in the `_internal` folder next to the exe
(Windows 10/11; uses the built-in WebView2 runtime and falls back to the default browser).

The release package also carries `poniaident` with its data pack and `ponia-l3run.exe`; `packaging/` holds the
scripts (`build_pack.py` builds the data pack, `runner/Makefile` builds the runner with mingw-w64).
The workflow in `.github/workflows/build-windows.yml` only builds the exe by hand (it does not make the release package).

## License
GPL-3.0-or-later. The package as a whole must not be sold or bundled into a paid product (FBNeo and MAME
2003-Plus terms); see `NOTICE.md`.
