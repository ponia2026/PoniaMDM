# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""L3 real runs on this computer: run one game on one core in its own process and read the verdict.

Results stay on this computer. They decide what "Write to metadata" writes, and they can be exported
as a CSV in the format PoniaIdent's `tools/l3_add_runs.py` reads, so a batch of runs made here can be
added to PoniaIdent's published results by its maintainers.
"""
import csv
import json
import os
import subprocess
import sys

from . import settings

SNAPSHOTS = ("s1", "s3", "s6", "s9", "s12", "s15", "s4", "s5", "s7", "last")   # pictures the runner saves at those seconds, and the last frame (s4, s5, s7: older runs)
RUN_FRAMES = 900             # most frames per run: 15 s at 60 fps (a run stops earlier once the picture clearly moves)
STOP_CHANGES = 30            # picture changes after which a run ends at the next whole second (the "moving" evidence)
WALL_TIMEOUT = 60            # wall-clock seconds before a run is given up (no result is written)
FAIL_STAGES = ("load", "core_init", "driver", "video", "timeout")
# PoniaIdent's name for the build the runs are made on; it is the `--target` of l3_add_runs.py.
TARGET = "windows-x64" if sys.platform == "win32" else "linux-x86_64"

# Core id -> library file name in the cores folder.
CORES = {
    "fbneo": "fbneo_libretro",
    "mame2003_plus": "mame2003_plus_libretro",
    "mame2010": "mame2010_libretro",
    "mamearcade": "mamearcade_libretro",
    # The official buildbot build of mamearcade; optional, used in place of "mamearcade" when chosen.
    "mamearcade_full": "mamearcade_full_libretro",
}


def _base():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", None) or os.path.join(os.path.dirname(sys.executable), "_internal")
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def cores_dir():
    return os.environ.get("PONIA_CORES_DIR") or os.path.join(_base(), "cores")


def _lib(core):
    ext = ".dll" if sys.platform == "win32" else ".so"
    return os.path.join(cores_dir(), CORES[core] + ext) if core in CORES else ""


def core_path(core):
    """Library file of a core. With the "mame_full" setting on and that build present, mamearcade
    resolves to the buildbot build."""
    if core == "mamearcade" and settings.load().get("mame_full") and os.path.isfile(_lib("mamearcade_full")):
        return _lib("mamearcade_full")
    return _lib(core)


def work_dir():
    path = os.environ.get("PONIA_L3_WORK") or os.path.join(settings.folder(), "l3work")
    os.makedirs(path, exist_ok=True)
    return path


def sync_bios(bios_dir):
    """Makes the files of a user's bios folder visible in the system folder the cores are given:
    hard links where possible, a copy otherwise. Files already there with the same size are kept."""
    if not bios_dir or not os.path.isdir(bios_dir):
        return 0
    dest = os.path.join(work_dir(), "system")
    os.makedirs(dest, exist_ok=True)
    n = 0
    for name in os.listdir(bios_dir):
        src = os.path.join(bios_dir, name)
        if os.path.isfile(src) and _link(src, os.path.join(dest, name)):
            n += 1
    return n


def _link(src, dst):
    """Hard link (or copy) src to dst unless a file of the same size is already there. True when it was made."""
    try:
        if os.path.isfile(dst) and os.path.getsize(dst) == os.path.getsize(src):
            return False
        if os.path.lexists(dst):
            os.remove(dst)
        try:
            os.link(src, dst)
        except OSError:
            import shutil
            shutil.copy2(src, dst)
        return True
    except OSError:
        return False


def link_into_system(src):
    """Makes one archive (a parent set found somewhere else in the scanned tree) visible to the cores."""
    dest = os.path.join(work_dir(), "system")
    os.makedirs(dest, exist_ok=True)
    return _link(src, os.path.join(dest, os.path.basename(src)))


def runner_path():
    env = os.environ.get("PONIA_L3RUN_EXE")
    if env:
        return env
    return os.path.join(_base(), "runner", "ponia-l3run.exe" if sys.platform == "win32" else "ponia-l3run")


def run_core(core, game_path, system_dir=None, frames=RUN_FRAMES, timeout=WALL_TIMEOUT, snapshot_dir=None):
    """Runs one game on one core in its own process (no fallback to another core). Returns the runner's
    verdict as a dict: result "ok" | "fails" | "none" (no run: nothing is written), fail_stage, reason,
    frames, evidence, core_build. PoniaIdent METADATA.md section 5:
      * the runner says ok / fails / none itself;
      * a core that stops (crash, exit) after it began loading the game is a refusal: fails;
      * a hang that has to be killed, or a core that could not be loaded at all: none.
    A core this program does not have gives missing_core."""
    lib = core_path(core)
    if not os.path.isfile(lib):
        return {"result": "none", "fail_stage": "core_init", "missing_core": True}
    if not os.path.isfile(game_path):       # a core that opens the game itself would report ok for a file that is not there
        return {"result": "none", "fail_stage": "game_missing"}
    # Cores write folders and default ini files into the working directory and the system folder:
    # both live in a work folder of this app, never next to the user's games or the program.
    work = work_dir()
    system_dir = system_dir or os.path.join(work, "system")
    os.makedirs(system_dir, exist_ok=True)
    cmd = [runner_path(), lib, game_path, "--frames", str(frames),
           "--system-dir", system_dir, "--save-dir", system_dir, "--stop-at-changes", str(STOP_CHANGES)]
    if snapshot_dir:
        os.makedirs(snapshot_dir, exist_ok=True)
        for name in SNAPSHOTS:
            try:
                os.remove(os.path.join(snapshot_dir, name + ".bmp"))
            except OSError:
                pass
        cmd += ["--snapshot", snapshot_dir]
    kw = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL, "cwd": work}
    if sys.platform == "win32":
        kw["creationflags"] = 0x08000000
    last_stage, verdict = "core_init", None
    try:
        proc = subprocess.run(cmd, timeout=timeout, **kw)
        lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        lines = (exc.stdout or b"").decode("utf-8", errors="replace").splitlines()
        timed_out = True
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if "stage" in obj:
            last_stage = obj["stage"]
        elif "result" in obj:
            verdict = obj
    if verdict is None:
        if timed_out:
            return {"result": "none", "fail_stage": "timeout"}
        if last_stage == "core_init":              # the core library itself did not get going
            return {"result": "none", "fail_stage": "core_init"}
        return {"result": "fails", "fail_stage": last_stage}   # stopped before the frames were done
    verdict["result"] = verdict.get("result") if verdict.get("result") in ("ok", "fails", "none") else "none"
    return verdict


def write_runs_csv(path, runs):
    """runs: [(archive path, core, "ok" | "fails", core_build[, frames, reason])] -> the runs.csv of l3_add_runs.py."""
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "core", "result", "core_build", "frames", "reason"])
        for file, core, result, build, *more in runs:
            frames = more[0] if more and more[0] else ""
            reason = " ".join(str(more[1]).split())[:200] if len(more) > 1 and more[1] else ""
            w.writerow([file, core, "ok" if result == "ok" else "fails", build or "", frames, reason])
