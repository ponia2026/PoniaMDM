# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""User settings as one small JSON file.

Portable first: lives in the program's own data folder (_internal next to the exe, which keeps
the exe folder tidy) when that folder is writable, otherwise in %APPDATA%\\PoniaMDM.
Delete the file to reset everything.
"""
import json
import os
import sys
import threading

NAME = "PoniaMDM.settings.json"
# theme / lang / tab follow the user automatically. `slots` holds, per source
# (pegasus / emuelec / folder), the latest data folder and options; it is also what
# File > Save file / Open file exchange.
DEFAULTS = {"theme": "system", "lang": "", "tab": "pegasus", "slots": {},     # lang "" = follow the OS
            # verify: arcade check page (folder, which layers, how many cores per game)
            "mame_full": False,       # use the buildbot build of mamearcade (downloaded separately)
            "verify": {"path": "", "l2": True, "l3": True, "cores": "first"}}


_DIR = None
_DIR_LOCK = threading.Lock()


def _dir():
    # Decided once per run: probing on every call lets two threads race over the probe file, and a
    # lost race would move the settings to the other folder for the rest of the run.
    global _DIR
    with _DIR_LOCK:
        if _DIR is None:
            _DIR = _pick_dir()
        return _DIR


def _pick_dir():
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or os.path.join(os.path.dirname(sys.executable), "_internal")
    else:
        base = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    try:
        probe = os.path.join(base, ".w%d" % os.getpid())
        with open(probe, "w"):
            pass
        os.remove(probe)
        return base
    except OSError:
        d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PoniaMDM")
        os.makedirs(d, exist_ok=True)
        return d


def folder():
    """Folder holding the settings file; also the default folder for File > Save file."""
    return _dir()


def path():
    return os.path.join(_dir(), NAME)


def load():
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}


_SAVE_LOCK = threading.Lock()


def save(data):
    with _SAVE_LOCK:
        merged = {**load(), **{k: v for k, v in data.items() if k in DEFAULTS}}
        tmp = path() + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(merged, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path())
        except OSError:
            pass
        return merged
