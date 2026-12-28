# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Write metadata.ponia.txt next to the ROMs, without moving or copying anything."""
import os
import shutil
from dataclasses import dataclass, field

from . import metafile, platforms as P, ponia_rules, zh
from .inplace import apply_kept, is_ours, kept_fields, written_by_us


@dataclass
class Entry:
    platform: str
    hack: bool
    title: str
    file: str                       # path of the ROM relative to base_dir
    src: str | None = None          # absolute path of the ROM
    extra_src: list = field(default_factory=list)   # companion files (same folder as src)
    pairs: list = field(default_factory=list)       # extra metadata pairs (developer, ...)
    media: dict = field(default_factory=dict)       # kind -> source path
    bios: bool = False              # not a game: never written
    archive: bool = False
    conf: str = "high"              # how sure the detection is: high / medium / low / none
    reason: str = ""                # evidence for the platform (see review.REASONS)
    notes: list = field(default_factory=list)
    base_dir: str | None = None     # folder that holds the metadata file
    core: str = ""                  # x-core: a core chosen for this game by the source (PoniaIdent METADATA.md)
    core_default: str = ""          # x-core-default of its collection: "<core> <source>"


ORDER = ["developer", "publisher", "genre", "players", "release", "rating", "description"]
MEDIA_KEYS = (("boxFront", "box_front"), ("screenshot", "screenshot"), ("logo", "logo"), ("video", "video"))


def merge_tested(current, runs):
    """The new value of `x-core-tested`: `current` (its lines) with `runs` ([(core, target, "ok"|"fails",
    date)]) written in, as PoniaIdent's merge_tested() does: a run replaces the lines of the same core on
    the same build (the latest run is the one that counts there; of two new runs for the same core and
    build the later one is kept), every other line, readable or not, stays as written."""
    latest = {}
    for core, target, result, date in runs:
        latest[(core, "" if target == "-" else target)] = (core, target or "-", result, date)
    out = []
    for line in current:
        bare = line.strip()
        parts = bare.split()
        if not bare:
            continue
        if len(parts) >= 3 and (parts[0], "" if parts[1] == "-" else parts[1]) in latest:
            continue
        out.append(bare)
    for core, target, result, date in latest.values():
        out.append(" ".join(x for x in (core, target, result, date) if x))
    return out


def set_runs(target, games):
    """Writes what happened to games into a metadata.ponia.txt: `games` is {file: (runs, chosen)} with
    `runs` as for merge_tested() and `chosen` a core a person confirmed plays ("" for none), which
    becomes the game's `x-core`. Allowed in any program's file (PoniaIdent METADATA.md section 2): the
    file keeps its own header and generator line and nothing else is touched.
    Returns the number of games changed, or None when there is no such file."""
    if not os.path.exists(target):
        return None
    with open(target, encoding="utf-8-sig") as f:
        text = f.read()
    sections = metafile.parse(text)
    n = 0
    for kind, pairs in sections:
        if kind != "game":
            continue
        hit = games.get(dict(pairs).get("file"))
        if not hit:
            continue
        runs, chosen = hit
        changed = False
        old = []
        for k, v in pairs:
            if k == "x-core-tested":
                old += v.split("\n")
        old = [l.strip() for l in old if l.strip()]
        lines = merge_tested(old, runs) if runs else old
        if lines != old:
            pairs[:] = [(k, v) for k, v in pairs if k != "x-core-tested"] + [("x-core-tested", "\n" + "\n".join(lines))]
            changed = True
        if chosen and dict(pairs).get("x-core") != chosen:
            pairs[:] = [(k, v) for k, v in pairs if k != "x-core"] + [("x-core", chosen)]
            changed = True
        n += 1 if changed else 0
    if n:
        head = "\r\n".join(metafile.head_comments(text)) or None
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(metafile.dump(sections, header=head))
    return n


def _foreign_games(target):
    """{file: {key: value}} of the games in a metadata file someone else wrote: what is worth keeping
    when it is replaced (the title and the descriptive fields)."""
    try:
        with open(target, encoding="utf-8-sig") as f:
            sections = metafile.parse(f.read())
    except OSError:
        return {}
    out = {}
    for kind, pairs in sections:
        d = dict(pairs)
        if kind == "game" and d.get("file"):
            out[d["file"]] = d
    return out


def write_inplace(entries, trad=False, mode="folder-scan", overwrite=False):
    """One metadata.ponia.txt per folder.

    Each platform in a folder gets its own collection that lists its files explicitly (`files:`),
    every game carries `x-system`, and images are referenced where they are (`assets.*` paths
    relative to the metadata file). Files not written by this tool are never overwritten.
    Returns {"folders": {dir: games}, "warnings": [review items]}.
    """
    by_dir, skipped_unsorted = {}, 0
    for e in entries:
        if e.bios or not e.base_dir:
            continue
        if e.platform == P.UNSORTED:
            skipped_unsorted += 1
            continue
        by_dir.setdefault(e.base_dir, []).append(e)
    report = {"warnings": [], "folders": {}}
    for d, es in sorted(by_dir.items()):
        target = os.path.join(d, "metadata.ponia.txt")
        if os.path.exists(target) and not is_ours(target):
            if not overwrite:
                report["warnings"].append({"kind": "EXISTING", "path": target})
                continue
            backup = target + ".bak"                # the file someone else wrote is kept once, then replaced
            if not os.path.exists(backup):
                shutil.copyfile(target, backup)
            kept = {}
            old = _foreign_games(target)
        else:
            # A file with the Ponia header but no generator line may be hand-made: its descriptions are kept too.
            old = _foreign_games(target) if os.path.exists(target) and not written_by_us(target) else {}
            kept = kept_fields(target)
        groups = {}
        for e in es:
            groups.setdefault((e.platform, e.hack), []).append(e)
        sections, n = [], 0
        for (plat, hack), ges in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            head = [(k, v) for k, v in P.collection_pairs(plat, hack) if k not in ("extensions", "shortname")]
            head.append(("files", "\n" + "\n".join(sorted({g.file for g in ges}))))
            default = next((g.core_default for g in ges if g.core_default), "")
            if default:
                head.append(("x-core-default", default))
            sections.append(("collection", head))
            seen = set()
            for e in sorted(ges, key=lambda x: x.title.lower()):
                if e.file in seen:
                    report["warnings"].append({"kind": "DUPLICATE", "folder": d, "file": e.file})
                    continue
                seen.add(e.file)
                prev = old.get(e.file, {})
                pairs = [("game", prev.get("game") or e.title), ("file", e.file)]
                have = {**{k: prev[k] for k in ORDER if prev.get(k)}, **dict(e.pairs)}
                pairs += [(k, have[k]) for k in ORDER if have.get(k)]
                if plat in P.PLATFORMS:
                    pairs.append(("x-system", P.PLATFORMS[plat].get("merged") or plat.lower()))
                if e.core:
                    pairs.append(("x-core", e.core))
                for kind, key in MEDIA_KEYS:
                    s = e.media.get(kind)
                    if s and os.path.isfile(s):
                        pairs.append((f"assets.{key}", os.path.relpath(s, d).replace(os.sep, "/")))
                sections.append(("game", pairs))
                n += 1
        if zh.mode_of(trad):
            sections = [(k, zh.convert_pairs(p, zh.mode_of(trad))) for k, p in sections]
        apply_kept(sections, kept)
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(metafile.dump(sections, header=ponia_rules.header(mode)))
        report["folders"][d] = n
    if skipped_unsorted:
        report["warnings"].append({"kind": "UNSORTED_SKIPPED", "n": skipped_unsorted})
    return report
