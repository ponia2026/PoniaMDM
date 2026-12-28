# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Write metadata.ponia.txt next to existing metadata, never touching the originals.

Every file this tool writes starts with the Ponia header and a generator line naming this tool
(PoniaIdent METADATA.md), which is how it recognises its own output later (to overwrite it on
re-conversion, or to delete it).
"""
import os

from . import metafile, ponia_rules, review, zh

SRC_NAME = "metadata.pegasus.txt"
DST_NAME = "metadata.ponia.txt"


class MdmError(Exception):
    """A user-facing failure: `code` is a translation key, `arg` fills its placeholder."""

    def __init__(self, code, arg=""):
        super().__init__(f"{code}: {arg}")
        self.code, self.arg = code, arg


def _head(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read(4096)
    except OSError:
        return None, None
    lines = metafile.head_comments(text)
    return (lines[0] if lines else ""), metafile.generator(text)


def written_by_us(path):
    """True when the file's generator line names this tool."""
    _first, gen = _head(path)
    return bool(gen) and gen.split()[0] == ponia_rules.GENERATOR_APP


def is_ours(path):
    """True when this tool may rewrite or delete the file: its generator line names this tool, or it
    has the Ponia header and no generator line (files written before the generator line existed)."""
    first, gen = _head(path)
    if first != ponia_rules.HEADER:
        return False
    return gen is None or gen.split()[0] == ponia_rules.GENERATOR_APP


def kept_fields(target):
    """Fields of a file this tool is about to rewrite that must survive the rewrite, per game `file`:
    every `x-core-tested` (real runs, from any program), and `x-core` only when the file's generator
    line names this tool (in a file without one, `x-core` may have meant anything)."""
    if not os.path.exists(target) or not is_ours(target):
        return {}
    try:
        with open(target, encoding="utf-8-sig") as f:
            sections = metafile.parse(f.read())
    except OSError:
        return {}
    keep_core = written_by_us(target)
    out = {}
    for kind, pairs in sections:
        d = dict(pairs)
        if kind != "game" or not d.get("file"):
            continue
        kept = [(k, v) for k, v in pairs if k == "x-core-tested" or (k == "x-core" and keep_core)]
        if kept:
            out[d["file"]] = kept
    return out


def apply_kept(sections, kept):
    """Adds the kept fields back to the game blocks of `sections` (same `file`), without duplicates."""
    for kind, pairs in sections:
        if kind != "game":
            continue
        have = {k for k, _ in pairs}
        for k, v in kept.get(dict(pairs).get("file"), []):
            if k not in have:
                pairs.append((k, v))
    return sections


def pegasus_declarations(root):
    """The core every Pegasus game declares, read by PoniaIdent's `declare` (L0), per absolute game
    path (normcase): (core, "pegasus-game" | "pegasus-collection"). Empty when PoniaIdent is not there."""
    from . import ident
    out = {}
    try:
        d = ident.declare(root)
    except Exception:
        return out
    if d.get("layout") != "pegasus":
        return out
    for x in d.get("declarations") or []:
        if x.get("core") and x.get("game") and x.get("source") in ("pegasus-game", "pegasus-collection"):
            path = x["game"] if os.path.isabs(x["game"]) else os.path.join(root, x["game"])
            out[os.path.normcase(os.path.abspath(path))] = (x["core"], x["source"])
    return out


def add_declared_cores(sections, folder, declared):
    """`x-core` for a game whose own launch names a core, `x-core-default: <core> pegasus-collection`
    for a collection whose launch does (PoniaIdent METADATA.md section 3)."""
    collection = None
    for kind, pairs in sections:
        if kind == "collection":
            collection = pairs
            continue
        d = dict(pairs)
        files = [f.strip() for f in (d.get("file") or d.get("files") or "").split("\n") if f.strip()]
        for f in files:
            hit = declared.get(os.path.normcase(os.path.abspath(os.path.join(folder, f))))
            if not hit:
                continue
            core, source = hit
            if source == "pegasus-game" and "x-core" not in d:
                pairs.append(("x-core", core))
                d["x-core"] = core
            elif source == "pegasus-collection" and collection is not None \
                    and "x-core-default" not in dict(collection):
                collection.append(("x-core-default", core + " pegasus-collection"))
            break
    return sections


def find_pegasus_dirs(root):
    """Folders under root (and root itself) that hold a metadata.pegasus.txt."""
    hits = []
    for cur, _dirs, files in os.walk(root):
        if SRC_NAME in files:
            hits.append(cur)
    return sorted(hits)


def has_generated(root):
    """True when at least one metadata.ponia.txt written by this tool exists under root."""
    for cur, _dirs, files in os.walk(root):
        if DST_NAME in files and is_ours(os.path.join(cur, DST_NAME)):
            return True
    return False


def convert_pegasus(root, trad=False, log=None):
    """Write metadata.ponia.txt beside each metadata.pegasus.txt.

    Files written by an earlier run are overwritten; a metadata.ponia.txt that this tool did
    not write is left alone and reported.
    """
    log = log or (lambda it: print(review.format_item(it)))
    root = os.path.abspath(root)
    dirs = find_pegasus_dirs(root)
    if not dirs:
        raise MdmError("err.no_pegasus", root)
    stats = {"folders": 0, "games": 0, "warnings": 0, "skipped": 0}
    declared = pegasus_declarations(root)
    for folder in dirs:
        rel = os.path.relpath(folder, root)
        rel = "" if rel == "." else rel.replace(os.sep, "/")
        target = os.path.join(folder, DST_NAME)
        if os.path.exists(target) and not is_ours(target):
            log({"kind": "EXISTING", "path": target})
            stats["skipped"] += 1
            continue
        with open(os.path.join(folder, SRC_NAME), encoding="utf-8-sig", newline="") as f:
            sections = metafile.parse(f.read())

        def warn(kind, key, value, rel=rel):
            stats["warnings"] += 1
            log({"kind": kind, "rel": rel, "key": key, "value": value})

        ponia_rules.merge_arcade_collections(sections, os.path.basename(folder))   # needs `launch`, so before convert
        conv = ponia_rules.convert_sections(sections, warn)
        conv = apply_kept(add_declared_cores(conv, folder, declared), kept_fields(target))
        if zh.mode_of(trad):
            conv = [(k, zh.convert_pairs(p, zh.mode_of(trad))) for k, p in conv]
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(metafile.dump(conv, header=ponia_rules.header("pegasus-convert")))
        stats["folders"] += 1
        stats["games"] += sum(1 for k, _ in conv if k == "game")
    return stats


def remove_generated(root):
    """Delete every metadata.ponia.txt this tool wrote under root. Returns how many folders."""
    n = 0
    for cur, _dirs, files in os.walk(os.path.abspath(root)):
        if DST_NAME in files:
            p = os.path.join(cur, DST_NAME)
            if is_ours(p):
                os.remove(p)
                n += 1
    return n
