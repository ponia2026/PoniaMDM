# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Bridge to the PoniaIdent command line tool (L0 declare, L1 platform, L2 scan / identify, L3 results).

PoniaIdent runs as its own program: its output is JSON, read here. Nothing of the engine is linked in,
so a crash in it ends one call, not the app.

Where things are looked for:
  program   $PONIA_IDENT_EXE, else poniaident/poniaident(.exe) in the program's data folder
  data      $PONIA_DAT_DIR, else poniaident/dat next to the program (see packaging/build_pack.py)
"""
import json
import os
import subprocess
import sys
import tempfile

# Build target passed to every L2 call; the engine's default is a 32-bit Android build.
TARGET = os.environ.get("PONIA_IDENT_TARGET") or ("windows-x64" if sys.platform == "win32" else "linux-x64")
# Families a folder can be pinned to with --system.
SYSTEMS = ("fbneo", "mame")
# PoniaMDM ships every core, so notes about a core that must be downloaded first do not apply.
_BUNDLED_NOTES = {"core_first_download"}


class IdentError(RuntimeError):
    """The tool is missing, exited with an error, or wrote something that is not JSON."""


def _base():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", None) or os.path.join(os.path.dirname(sys.executable), "_internal")
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def exe_path():
    env = os.environ.get("PONIA_IDENT_EXE")
    if env:
        return env
    name = "poniaident.exe" if sys.platform == "win32" else "poniaident"
    return os.path.join(_base(), "poniaident", name)


def dat_dir():
    return os.environ.get("PONIA_DAT_DIR") or os.path.join(_base(), "poniaident", "dat")


def available():
    return os.path.isfile(exe_path()) and os.path.isfile(os.path.join(dat_dir(), "poniaident.pidb"))


def version():
    """The tool's version line ("poniaident 1.0.0-rc4"), or "" when it is missing."""
    try:
        proc = subprocess.run([exe_path(), "--version"], timeout=10, **_popen_kwargs())
        line = proc.stdout.decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""
    # Show the product name in its proper spelling.
    return "PoniaIdent" + line[len("poniaident"):] if line.lower().startswith("poniaident") else line


def pack_date():
    """Build date of the shipped data folder (its pack_manifest.json), or ""."""
    try:
        with open(os.path.join(dat_dir(), "pack_manifest.json"), encoding="utf-8") as f:
            return json.load(f).get("built_at", "")
    except (OSError, ValueError):
        return ""


def _env():
    env = dict(os.environ)
    env["PONIA_DAT_DIR"] = dat_dir()
    return env


def _popen_kwargs():
    kw = {"env": _env(), "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if sys.platform == "win32":
        kw["creationflags"] = 0x08000000   # CREATE_NO_WINDOW: no console flashes up
    return kw


def _l3_args(use_l3):
    return [] if use_l3 else ["--no-l3"]


def _system_args(system):
    if not system:
        return []
    if system not in SYSTEMS:
        raise ValueError("unknown system: %s" % system)
    return ["--system", system]


def _run_json(args, timeout=None):
    cmd = [exe_path()] + args
    try:
        proc = subprocess.run(cmd, timeout=timeout, **_popen_kwargs())
    except FileNotFoundError as exc:
        raise IdentError("poniaident not found: %s" % cmd[0]) from exc
    except subprocess.TimeoutExpired as exc:
        raise IdentError("poniaident timed out: %s" % " ".join(args[:1])) from exc
    out = proc.stdout.decode("utf-8", errors="replace")
    if proc.returncode != 0 and not out.strip():
        raise IdentError(proc.stderr.decode("utf-8", errors="replace").strip() or "exit %d" % proc.returncode)
    try:
        return json.loads(out)
    except ValueError as exc:
        raise IdentError("poniaident wrote no JSON") from exc


def clean_choice(obj):
    """Drops the 'download this core first' notes from an identify / scan answer, in place."""
    choice = obj.get("core_choice") if isinstance(obj, dict) else None
    if isinstance(choice, dict):
        notes = choice.get("notes") or []
        kept = [n for n in notes if n.get("code") not in _BUNDLED_NOTES]
        if len(kept) != len(notes):
            choice["notes"] = kept
            choice.pop("note", None)
        for opt in choice.get("options") or []:
            opt["first_download"] = False
    res = obj.get("resolution") if isinstance(obj, dict) else None
    if isinstance(res, dict):
        res["notes"] = [n for n in res.get("notes") or [] if n.get("code") not in _BUNDLED_NOTES]
        for opt in res.get("options") or []:
            opt["first_download"] = False
    return obj


def declare(root, timeout=60):
    """L0: what the front end in `root` declares (Pegasus or EmuELEC layout).
    Layout is "pegasus", "emuelec" or "bare" (declares nothing); only a path that is no folder fails."""
    return _run_json(["declare", root, "--json"], timeout)


def platform(path, timeout=120):
    """L1: platform and cores to try for every archive in a folder, by name only."""
    return _run_json(["platform", path, "--json"], timeout)


def identify(path, system=None, use_l3=True, full_mame=False, timeout=300):
    """L2 (+L3 results) for one archive. Reads every zip in the same folder, so never call it in a loop."""
    args = ["identify", path, "--json", "--target", TARGET] + _system_args(system) + _l3_args(use_l3)
    if full_mame:
        args.append("--full-mame")
    out = _run_json(args, timeout)
    archives = out.get("archives") or []
    if not archives:
        raise IdentError("poniaident returned no archive for %s" % os.path.basename(path))
    return clean_choice(archives[0])


def pegasus_root_of(path):
    """The Pegasus collection root for `path`: the path itself when a metadata.pegasus.txt sits in it or
    below it, else the nearest folder above it that holds one. None when there is no Pegasus metadata."""
    path = os.path.abspath(path)
    for _cur, _dirs, files in os.walk(path):
        if "metadata.pegasus.txt" in files:
            return path
    d = os.path.dirname(path)
    while d and d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "metadata.pegasus.txt")):
            return d
        d = os.path.dirname(d)
    return None


def scan(root, on_line, recursive=True, system=None, use_l3=True, full_mame=False, cancel=None,
         pegasus_root=None):
    """L2 scan of a folder tree, streamed: `on_line(obj)` gets each NDJSON object as it arrives
    (header, archive, folder, skipped, summary). `cancel()` returning True stops the tool.
    `pegasus_root` adds the cores the Pegasus collection declares (L0) to every resolution.
    Returns the summary object, or None when cancelled."""
    args = ["scan", root, "--ndjson", "--target", TARGET] + _system_args(system) + _l3_args(use_l3)
    if pegasus_root:
        args += ["--pegasus-root", pegasus_root]
    if recursive:
        args.append("-r")
    if full_mame:
        args.append("--full-mame")
    # stderr goes to a file: a pipe nobody reads during the scan could fill up and stall the tool.
    errfile = tempfile.TemporaryFile()
    kw = dict(_popen_kwargs(), stderr=errfile)
    try:
        proc = subprocess.Popen([exe_path()] + args, **kw)
    except FileNotFoundError as exc:
        errfile.close()
        raise IdentError("poniaident not found: %s" % exe_path()) from exc
    summary = None
    try:
        for raw in proc.stdout:
            if cancel and cancel():
                proc.kill()
                return None
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("type") == "archive":
                clean_choice(obj)
            elif obj.get("type") == "summary":
                summary = obj
            on_line(obj)
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        errfile.seek(0)
        err = errfile.read().decode("utf-8", errors="replace").strip()
        errfile.close()
    if proc.returncode != 0 and summary is None:
        raise IdentError(err or "exit %d" % proc.returncode)
    return summary


def scan_json(root, out_path, timeout=900):
    """Writes `poniaident scan <root> -r --json` to out_path (the scan l3_add_runs.py reads)."""
    args = ["scan", root, "-r", "--json", "--target", TARGET]
    peg = pegasus_root_of(root)
    if peg:
        args += ["--pegasus-root", peg]
    try:
        with open(out_path, "wb") as out:
            proc = subprocess.run([exe_path()] + args, timeout=timeout, **dict(_popen_kwargs(), stdout=out))
    except FileNotFoundError as exc:
        raise IdentError("poniaident not found: %s" % exe_path()) from exc
    except subprocess.TimeoutExpired as exc:
        raise IdentError("poniaident timed out: scan") from exc
    if proc.returncode != 0:
        raise IdentError(proc.stderr.decode("utf-8", errors="replace").strip() or "exit %d" % proc.returncode)


def l3_key(answer):
    """The content key an L3 run of this archive is reported under, or None when it must not be reported."""
    key = (answer or {}).get("l3_key") or {}
    if not key.get("romset") or not key.get("hash") or not key.get("hash_algo"):
        return None
    return {"romset": key["romset"], "hash_algo": key["hash_algo"], "crc_set_hash": key["hash"]}
