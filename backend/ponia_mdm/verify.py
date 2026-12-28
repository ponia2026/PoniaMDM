# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Arcade check: L2 file check of a folder tree, L3 real runs, and a person's confirmation.

One job runs at a time, on a background thread; the UI polls `state()`. Rows are kept per archive
path and saved to a small cache file per root, so reopening the page shows the last results.

Row fields (sent to the UI as they are):
  path, file, folder           where the archive is (folder relative to the root)
  set, title                   identified set ("" when nothing was identified)
  files                        complete | missing | needs | unknown | bios
  missing, needs               rom names missing; parent / bios sets not found next to the archive
  cores                        cores to try, best first (PoniaIdent's resolution; only cores this program ships)
  confidence                   how sure that first core is (high | medium | low | none)
  l3                           {core: {verdict, ok, fails, targets, other_target}} from PoniaIdent's published runs
  runs                         {core: {auto, human, fail_stage, reason, evidence, first_frame_ms, frames, changes,
                                       core_build, date, shots}}
                               auto: "ok" | "fails" | "none" (no run: nothing is written anywhere), as
                               PoniaIdent METADATA.md section 5 defines them; human: "" | "ok" | "partial" | "fail",
                               a person's look at the picture
  verdict                      what the list shows: a person's word when given, else the automatic result
  review                       a run went to the end but its picture stayed black or still, and nobody looked
"""
import hashlib
import json
import os
import re
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import ident, l3, platforms as P, writer

FILES_ORDER = ("complete", "missing", "needs", "unknown", "bios")
VERDICTS = ("ok", "partial", "fail")
CACHE_VERSION = 2
STILL_CHANGES = 3             # fewer picture changes than this count as a picture that did not move
PARALLEL_RUNS = 3            # games run at the same time (each in its own process)


# A core's own words for "a ROM of this game is not there (or is the wrong one)": the game could not be
# started because of the files, which says nothing about whether the core can play it.
MISSING_ROM = re.compile(r"NOT FOUND|is required|WRONG CHECKSUM|\bmissing\b", re.I)
DRAWN_NONBLACK = 0.005        # share of non-black pixels that counts as something drawn
DRAWN_COLOURS = 3             # distinct colours (4 bits per channel) in a picture that was drawn


def _reclassify(run):
    """A refusal that is only about missing ROM files is not a result about the core."""
    if run.get("auto") == "fails" and run.get("fail_stage") in ("load", "") and MISSING_ROM.search(run.get("reason") or ""):
        run["auto"], run["fail_stage"] = "none", "missing_rom"


def _lacks_own_files(row, reason):
    """True when a core's "file missing" message is about a ROM of the set itself (a failure of the set under
    that core); False when it is about a parent / bios / device the program did not supply (no run)."""
    other = {n.lower() for n in row.get("missing_other") or []}
    own = {n.lower() for n in row.get("missing_own") or []}
    if not own and not other:
        return False                # no ownership information (older PoniaIdent): not recorded
    names = set(re.findall(r"[\w.\-]+\.\w+", (reason or "").lower()))
    if names & other:
        return False
    if names & own:
        return True
    return not other


def _short_dependency(row, core, reason):
    """True when the file a core reports missing is one that a supplied bios lacks for that very core
    (PoniaIdent `incomplete_for`): the setup was short, which says nothing about the core (METADATA.md section 5)."""
    names = {n.lower() for files in (row.get("incomplete") or {}).get(core, {}).values() for n in files}
    if not names:
        return False
    return bool(names & set(re.findall(r"[\w.\-]+\.\w+", (reason or "").lower())))


def _picture(path):
    """(share of non-black pixels, set of coarse colours, fingerprint) of a 24-bit BMP, from a sample of its
    pixels; None when the file cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        off, = struct.unpack_from("<I", data, 10)
        w, h, _planes, bpp = struct.unpack_from("<iiHH", data, 18)
        if bpp != 24 or w <= 0 or h == 0:
            return None
        h = abs(h)
        stride = (w * 3 + 3) & ~3
        sx, sy = max(1, w // 96), max(1, h // 64)
        total = dark = 0
        colours, fp = set(), []
        for y in range(0, h, sy):
            row = off + y * stride
            for x in range(0, w, sx):
                b, g, r = data[row + x * 3: row + x * 3 + 3]
                total += 1
                fp.append((r >> 4, g >> 4, b >> 4))
                if r > 24 or g > 24 or b > 24:
                    dark += 1
                    colours.add((r >> 4, g >> 4, b >> 4))
        return (dark / total if total else 0.0), colours, hash(tuple(fp))
    except (OSError, struct.error, IndexError, ValueError):
        return None


def _drawn(run):
    """Whether the pictures of a run show something: True / False, or None when there is nothing to look at.
    Something is drawn when a picture is not (nearly) black with at least a few colours, or when the pictures
    differ from each other."""
    if "drawn" in run:
        return run["drawn"]
    stats = []
    for n in run.get("shots") or []:
        s = _picture(os.path.join(run.get("shot_dir") or "", n + ".bmp"))
        if s:
            stats.append(s)
    if not stats:
        return None
    drawn = any(nb >= DRAWN_NONBLACK and len(cols) >= DRAWN_COLOURS for nb, cols, _ in stats) \
        or (len({fp for _, _, fp in stats}) > 1 and any(nb >= DRAWN_NONBLACK for nb, _, _ in stats))
    run["drawn"] = drawn
    return drawn


def _in_bios_dir(bios_dir, name):
    if not bios_dir or not name:
        return False
    return any(os.path.isfile(os.path.join(bios_dir, name + ext)) for ext in ("", ".zip"))


def _cache_path(root):
    key = hashlib.sha256(os.path.normcase(os.path.abspath(root)).encode("utf-8")).hexdigest()[:16]
    return os.path.join(l3.work_dir(), "verify-%s.json" % key)


def _row_from_answer(root, a):
    path = a.get("path", "")
    cands = a.get("candidates") or []
    best = cands[0] if cands else {}
    choice = a.get("core_choice") or {}
    if not best:
        files = "unknown"
    elif a["is_bios"] if "is_bios" in a else (
            best.get("bios") and (best.get("name_match") or best.get("confidence") == "certain")):
        files = "bios"          # a game that carries bios files is also matched to the bios set, by content only
    elif best.get("confidence") == "certain":
        files = "complete"
    elif best.get("confidence") == "probable":
        needs = [n.get("set") for n in best.get("needs") or [] if n.get("set") and n.get("set") != best.get("set")]
        files = "needs" if needs and not best.get("missing") else "missing"
    else:
        files = "unknown"
    # The core order comes from the resolution (every layer); core_choice is L2 alone.
    res = a.get("resolution") or {}
    options = res.get("options") or choice.get("options") or []
    shipped = [o.get("core") for o in options if os.path.isfile(l3.core_path(o.get("core")))]
    l3info = {}
    for o in options:
        if o.get("core") in shipped and (o.get("l3") or o.get("l3_verdict")):
            l3info[o["core"]] = {"verdict": o.get("l3") or o.get("l3_verdict"), "ok": o.get("l3_ok", 0),
                                 "fails": o.get("l3_fails", 0), "targets": o.get("l3_targets") or [],
                                 "other_target": bool(o.get("l3_other_target"))}
    # Sets the archive needs that are nowhere near it; "likely" = a bios (games do not start without it).
    deps = [{"name": d.get("name"), "kind": d.get("kind"), "needed": d.get("needed")}
            for d in a.get("dependencies") or [] if not d.get("found") and d.get("needed") in ("likely", "maybe")]
    if files == "complete" and any(d["needed"] == "likely" for d in deps):
        files = "needs"
    # Dependencies PoniaIdent found in a neighbouring folder: the cores get them next to the game's own files.
    links = [d["found_at"] for d in a.get("dependencies") or [] if d.get("found") and d.get("found_at")]
    # Per core, the files of a bios that was found but that core's list wants and the found zip does not hold.
    incomplete = {}
    for d in a.get("dependencies") or []:
        if d.get("found"):
            for core, names in (d.get("incomplete_for") or {}).items():
                if names:
                    incomplete.setdefault(core, {})[d.get("name") or ""] = list(names)[:40]
    # Which set each missing ROM belongs to: the set's own files, or a parent / bios that was not supplied.
    mb = best.get("missing_by") or []
    prefers = (a.get("resolution") or {}).get("l2_prefers")
    if isinstance(prefers, dict):
        prefers = prefers.get("core")
    rel = os.path.relpath(os.path.dirname(path), root) if root else os.path.dirname(path)
    return {
        "path": path,
        "file": os.path.basename(path),
        "folder": "" if rel == "." else rel,
        "set": best.get("set", "") if files != "unknown" else "",
        "title": best.get("title", ""),
        "files": files,
        "missing": list(best.get("missing") or [])[:50],
        "needs": [d["name"] for d in deps if d["needed"] == "likely"]
                 or [n.get("set") for n in best.get("needs") or [] if n.get("set") and n.get("set") != best.get("set")],
        "deps": deps,
        "links": links[:20],
        "incomplete": incomplete,
        "missing_own": [m.get("name", "") for m in mb if m.get("own")][:200],
        "missing_other": [m.get("name", "") for m in mb if not m.get("own")][:200],
        "l2_prefers": prefers if isinstance(prefers, str) else "",
        "cores": shipped,
        "confidence": res.get("confidence", ""),
        "l3": l3info,
        "l3_key": ident.l3_key(a),
        "runs": {},
        "verdict": "",
        "proven": "",
        "review": False,
    }


def _proven_core(row):
    """The core PoniaIdent's published real runs show playing this very content on this kind of computer
    (at least one run, no failure), else "". Such a file needs no run of its own."""
    for core in row.get("cores") or []:
        x = (row.get("l3") or {}).get(core) or {}
        if x.get("ok", 0) > 0 and not x.get("fails", 0) and not x.get("other_target"):
            return core
    return ""


def _shown(run):
    """What the list shows for one run: the person's word, else the automatic result."""
    if run.get("fail_stage") == "missing_rom":
        return run.get("human") or "fail"     # it was run and could not be played; only the export leaves it out
    return run.get("human") or {"ok": "ok", "fails": "fail"}.get(run.get("auto"), "")


def _final(row):
    picks = [_shown(r) for r in (row.get("runs") or {}).values()]
    for v in VERDICTS:
        if v in picks:
            return v
    return ""


def _needs_look(run):
    """An ok run is worth a person's look when nothing was drawn, or the picture hardly ever changed
    (a frozen error or warning screen). A picture that changed a few times is an ordinary start-up."""
    ev = run.get("evidence")
    if not (ev == "black" or (ev == "still" and run.get("changes", 0) < STILL_CHANGES)):
        return False
    return _drawn(run) is not True      # a picture that shows something is an ordinary start-up screen


def _refresh(row):
    for r in (row.get("runs") or {}).values():
        _reclassify(r)
    row["verdict"] = _final(row)
    row["proven"] = "" if row["verdict"] else _proven_core(row)
    if row["proven"]:
        row["verdict"] = "ok"
    runs = (row.get("runs") or {}).values()
    # Nothing to look at when some core clearly played it (or a person already said so).
    sure = any(r.get("human") == "ok" or (r.get("auto") == "ok" and not r.get("human") and not _needs_look(r))
               for r in runs)
    row["review"] = not sure and any(r.get("auto") == "ok" and not r.get("human") and _needs_look(r)
                                     for r in runs)


# Folder names that never hold games of the arcade check (bios sets, samples, artwork).
NOT_GAME_DIRS = {"bios", "samples", "artwork", "artworks", "hash", "hi", "nvram"}


def _not_arcade_folder(folder):
    """True when a folder of the scanned tree is a bios folder or belongs to another platform (snes, famicom ...)."""
    for part in (folder or "").split(os.sep):
        if not part:
            continue
        if part.lower() in NOT_GAME_DIRS:
            return True
        plat = P.platform_from_folder(part)
        if plat and not str(P.PLATFORMS.get(plat, {}).get("collection", "")).startswith("Arcade"):
            return True
    return False


class Verifier:
    def __init__(self):
        self._lock = threading.Lock()
        self.ignored = 0
        self.root = ""
        self.rows = {}
        self.job = {"kind": "", "running": False, "done": 0, "total": 0, "current": "", "error": ""}
        self._cancel = False
        self._thread = None
        self._answers = {}            # path -> content key, kept with the runs

    # ---- persistence ----
    def open(self, root):
        with self._lock:
            if self.job["running"]:
                return
            self.root = root
            self.rows, self._answers = {}, {}
            try:
                with open(_cache_path(root), encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("version") != CACHE_VERSION:      # results of an older rule are not reused
                    raise ValueError("old cache")
                self.rows = {r["path"]: r for r in data.get("rows", [])}
                for r in self.rows.values():            # the review rule may have changed since it was saved
                    _refresh(r)
                self._answers = data.get("answers", {})
            except (OSError, ValueError, KeyError):
                pass

    def _save(self):
        try:
            tmp = _cache_path(self.root) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": CACHE_VERSION, "root": self.root, "rows": list(self.rows.values()), "answers": self._answers},
                          f, ensure_ascii=False)
            os.replace(tmp, _cache_path(self.root))
        except OSError:
            pass

    # ---- state for the UI ----
    def state(self, since=0):
        with self._lock:
            rows = sorted(self.rows.values(), key=lambda r: (r["folder"].lower(), r["file"].lower()))
            counts = {k: 0 for k in FILES_ORDER}
            plays = {"ok": 0, "partial": 0, "fail": 0, "untested": 0, "review": 0}
            for r in rows:
                counts[r["files"]] = counts.get(r["files"], 0) + 1
                plays[r.get("verdict") or "untested"] += 1
                if r.get("review"):
                    plays["review"] += 1
            return {"root": self.root, "job": dict(self.job), "files": counts, "plays": plays, "ignored": self.ignored,
                    "ident": ident.available(), "runner": os.path.isfile(l3.runner_path()),
                    "cores": [c for c in l3.CORES if c != "mamearcade_full" and os.path.isfile(l3.core_path(c))],
                    "rows": rows}

    # ---- jobs ----
    def _start(self, kind, total, target, files=0):
        with self._lock:
            if self.job["running"]:
                return False
            self._cancel = False
            self.job = {"kind": kind, "running": True, "done": 0, "total": total, "current": "", "error": "",
                        "started": time.time(), "files": files, "files_done": 0}
        self._thread = threading.Thread(target=self._wrap, args=(target,), daemon=True)
        self._thread.start()
        return True

    def _wrap(self, target):
        try:
            target()
        except Exception as e:                      # shown in the status card, never a dialog
            self.job["error"] = str(e)
        finally:
            with self._lock:
                self.job["running"] = False
                self._save()

    def cancel(self):
        self._cancel = True

    def scan(self, root, system=None):
        self.open(root)

        def work():
            found = {}
            self.ignored = 0

            def line(o):
                if o.get("type") == "archive":
                    row = _row_from_answer(root, o)
                    if _not_arcade_folder(row["folder"]):
                        with self._lock:
                            self.ignored += 1
                        return
                    old = self.rows.get(row["path"])
                    if old and old.get("l3_key") == row["l3_key"]:
                        row["runs"] = old.get("runs", {})
                    _refresh(row)
                    with self._lock:
                        self.rows[row["path"]] = row
                        self._answers[row["path"]] = {"l3_key": o.get("l3_key")}
                        self.job["done"] += 1
                        self.job["current"] = row["file"]
                    found[row["path"]] = True
            ident.scan(root, line, recursive=True, system=system, cancel=lambda: self._cancel,
                       pegasus_root=ident.pegasus_root_of(root))
            if not self._cancel:
                with self._lock:            # archives that are gone from disk leave the list
                    for p in [p for p in self.rows if p not in found]:
                        self.rows.pop(p, None)
                        self._answers.pop(p, None)
        return self._start("scan", 0, work)

    def run(self, paths, all_cores=False, bios_dir=""):
        todo = []
        proven = 0
        for p in paths:
            row = self.rows.get(p)
            if not row or not row["cores"] or row["files"] == "bios":
                continue
            if row.get("proven") and not row.get("runs"):
                proven += 1
                continue                    # PoniaIdent already has real runs of this content
            if all_cores and row.get("verdict") == "ok":
                continue                    # already known to play: nothing left to find out
            for core in (row["cores"] if all_cores else row["cores"][:1]):
                old = (row.get("runs") or {}).get(core)
                if all_cores and old and old.get("auto") in ("ok", "fails"):
                    continue                # this core was already tried on this file
                todo.append((p, core))
        left = {}
        for p, _core in todo:
            left[p] = left.get(p, 0) + 1
        by_name = {}                    # archive file name (lower case) -> paths of that name in the scanned tree
        for q in self.rows:
            by_name.setdefault(os.path.basename(q).lower(), []).append(q)

        def parents_of(p):
            """Archives of the sets this one needs that sit in another folder of the scanned tree."""
            row = self.rows[p]
            here = os.path.dirname(p)
            top = row["folder"].split(os.sep)[0] if row["folder"] else ""
            found = [q for q in row.get("links") or [] if os.path.isfile(q) and os.path.dirname(q) != here]
            for name in {n for n in (row.get("needs") or []) + [d.get("name") for d in row.get("deps") or []] if n}:
                key = name.lower() + ".zip"
                if os.path.isfile(os.path.join(here, name + ".zip")) or key not in by_name:
                    continue
                same_top = [q for q in by_name[key] if self.rows[q]["folder"].split(os.sep)[0] == top]
                found.append((same_top or by_name[key])[0])
            return found

        def one(p, core):
            if self._cancel:
                return
            row = self.rows[p]
            with self._lock:
                self.job["current"] = "%s · %s" % (row["file"], core)
            if True:
                shots = os.path.join(l3.work_dir(), "shots",
                                     hashlib.sha256((p + "\0" + core).encode("utf-8")).hexdigest()[:16])
                verdict = l3.run_core(core, p, snapshot_dir=shots)
                if verdict.get("missing_core"):
                    return

                def build(v):
                    auto, why = v.get("result", "none"), v.get("fail_stage") or ""
                    if auto == "fails" and any(not (_in_bios_dir(bios_dir, d.get("name"))
                                                    or (d.get("name") or "").lower() + ".zip" in by_name)
                                               for d in row.get("deps") or []):
                        # Dependencies (a bios or a parent) that are nowhere near the archive were not part of
                        # the setup: such a failure is not a result about the core (METADATA.md section 5).
                        auto, why = "none", "deps"
                    return {"auto": auto, "human": "", "reason": (v.get("reason") or "")[:200],
                            "evidence": v.get("evidence") or "", "fail_stage": why,
                            "first_frame_ms": v.get("first_frame_ms", -1),
                            "frames": v.get("frames", 0), "changes": v.get("changes", 0),
                            "core_build": (v.get("core_build") or "")[:64],
                            "date": time.strftime("%Y-%m-%d"),
                            "shots": [n for n in l3.SNAPSHOTS if os.path.isfile(os.path.join(shots, n + ".bmp"))],
                            "shot_dir": shots}
                run = build(verdict)
                _reclassify(run)
                if run.get("fail_stage") == "missing_rom" and _lacks_own_files(row, run.get("reason")):
                    run["auto"] = "fails"       # the set's own files are not all there: recorded as a failure
                if run.get("auto") == "fails" and _short_dependency(row, core, run.get("reason")):
                    run["auto"], run["fail_stage"] = "none", "deps"     # a bios that was supplied but is short for this core
                extra = ""
                with self._lock:
                    row["runs"][core] = run
                    _refresh(row)
                    prefer = row.get("l2_prefers") or ""
                    if (not all_cores and run["auto"] == "fails" and run["fail_stage"] not in ("missing_rom", "deps")
                            and core == row["cores"][0] and prefer != core and prefer in row["cores"]
                            and prefer not in row["runs"]):
                        extra = prefer          # the first core really failed: the core L2 prefers is next
                        self.job["total"] += 1
                        left[p] += 1
                    self.job["done"] += 1
                    left[p] -= 1
                    if not left[p]:
                        self.job["files_done"] += 1
                if extra:
                    one(p, extra)

        def work():
            l3.sync_bios(bios_dir)
            for p in left:                      # parents kept in another folder are made visible to the cores
                for src in parents_of(p):
                    l3.link_into_system(src)
            with ThreadPoolExecutor(max_workers=PARALLEL_RUNS) as pool:
                for f in [pool.submit(one, p, core) for p, core in todo]:
                    f.result()
        started = self._start("run", len(todo), work, files=len(left))
        with self._lock:
            self.job["proven"] = proven
        return started

    def play(self, path, core, bios_dir=""):
        """Opens the game on one core in a window, so a person can look at it and listen to it."""
        with self._lock:
            row = self.rows.get(path)
            if not row or core not in (row.get("cores") or []):
                return {"started": False, "stage": "missing", "reason": ""}
            by_name = {}
            for q in self.rows:
                by_name.setdefault(os.path.basename(q).lower(), q)
            wanted = list(row.get("links") or [])
            for name in (row.get("needs") or []) + [d.get("name") for d in row.get("deps") or []]:
                q = by_name.get((name or "").lower() + ".zip")
                if q:
                    wanted.append(q)
            title = "%s · %s" % (row.get("title") or row["file"], core)
        l3.sync_bios(bios_dir)
        for src in wanted:
            if os.path.isfile(src):
                l3.link_into_system(src)
        return l3.play(core, path, title)

    def confirm(self, path, core, verdict):
        """A person's look at one run ("ok" plays, "partial" stuck on a start screen, "fail" does not play,
        "" to clear). It decides what the list shows; "ok" is also what write-back turns into `x-core`.
        The run itself (`auto`) stays as the core did it."""
        if verdict not in VERDICTS and verdict != "":
            raise ValueError("bad verdict")
        with self._lock:
            row = self.rows.get(path)
            run = row and row["runs"].get(core)
            if not run:
                return None
            run["human"] = verdict
            _refresh(row)
            self._save()
            return row

    def _metadata_of(self, path):
        """Folder of the nearest metadata.ponia.txt between an archive and the root, or None."""
        root = os.path.abspath(self.root)
        d = os.path.dirname(os.path.abspath(path))
        while True:
            if os.path.isfile(os.path.join(d, "metadata.ponia.txt")):
                return d
            if d == root or os.path.dirname(d) == d or not d.startswith(root):
                return None
            d = os.path.dirname(d)

    def writeback(self):
        """Writes what happened here into the metadata.ponia.txt of each game's folder:
          * every run the core made (auto ok / fails; "none" is not a run) as a line of `x-core-tested`:
            `<core> <target> ok|fails <date>`; one line per core and build, the latest, other lines stay
            (PoniaIdent METADATA.md sections 3 and 5);
          * the core a person confirmed plays ("ok") as `x-core` (section 3: a person's confirmation).
        Returns counts for the status card."""
        by_meta, no_meta = {}, 0
        with self._lock:
            rows = list(self.rows.values())
        for r in rows:
            runs = r.get("runs") or {}
            tested = [(c, l3.TARGET, x["auto"], x.get("date") or time.strftime("%Y-%m-%d"))
                      for c, x in runs.items() if x.get("auto") in ("ok", "fails")]
            chosen = next((c for c in r["cores"] if (runs.get(c) or {}).get("human") == "ok"), "")
            if not tested and not chosen:
                continue
            meta = self._metadata_of(r["path"])
            if not meta:
                no_meta += 1
                continue
            rel = os.path.relpath(os.path.abspath(r["path"]), meta).replace(os.sep, "/")
            by_meta.setdefault(meta, {})[rel] = (tested, chosen)
        written = 0
        for meta, games in by_meta.items():
            written += writer.set_runs(os.path.join(meta, "metadata.ponia.txt"), games) or 0
        return {"written": written, "no_meta": no_meta, "files": len(by_meta)}

    def export(self, out_dir):
        """Writes the runs made here as a batch PoniaIdent's tools/l3_add_runs.py reads: runs.csv
        (file, core, result, core_build) and scan.json (`poniaident scan --json` of the same archives, for
        their content keys). Only runs the core made are written (ok / fails, METADATA.md section 5);
        a person's look at the picture is not a run. Returns {"folder", "runs", "skipped"}."""
        with self._lock:
            rows = [r for r in self.rows.values() if r.get("runs")]
            root = self.root
        runs, skipped = [], 0
        for r in rows:
            for core, x in r["runs"].items():
                if x.get("auto") not in ("ok", "fails") or not r.get("l3_key") or r.get("files") == "unknown":
                    skipped += 1                # no run, or nothing identified (a bios, no fingerprint): not recorded upstream
                    continue
                runs.append((r["path"], core, x["auto"], x.get("core_build", ""), x.get("frames") or "",
                             x.get("reason") if x["auto"] == "fails" else ""))
        if not runs:
            return {"folder": "", "runs": 0, "skipped": skipped}
        stamp = time.strftime("%Y%m%d-%H%M%S")
        folder = os.path.join(out_dir, "l3-runs-" + stamp)
        os.makedirs(folder, exist_ok=True)
        l3.write_runs_csv(os.path.join(folder, "runs.csv"), runs)
        ident.scan_json(root, os.path.join(folder, "scan.json"))
        with open(os.path.join(folder, "README.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write("Real runs made with PoniaMDM on %s.\n\n"
                    "Add them to PoniaIdent with:\n"
                    "  python prototype/tools/l3_add_runs.py dat/l3/l3_results.tsv scan.json runs.csv "
                    "--source <batch name> --target %s\n" % (l3.TARGET, l3.TARGET))
        return {"folder": folder, "runs": len(runs), "skipped": skipped}

    def shot(self, path, core, name):
        """File of one snapshot, or None. Only names the runner writes, only from this work folder."""
        row = self.rows.get(path)
        run = row and row["runs"].get(core)
        if not run or name not in l3.SNAPSHOTS:
            return None
        f = os.path.join(run.get("shot_dir", ""), name + ".bmp")
        work = os.path.abspath(l3.work_dir())
        if not os.path.abspath(f).startswith(work + os.sep) or not os.path.isfile(f):
            return None
        return f


VERIFIER = Verifier()
