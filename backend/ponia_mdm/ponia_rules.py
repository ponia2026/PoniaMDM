# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Pegasus -> Ponia field rules (see Ponia.Roms/README.ponia-format.md).

Only mechanical, lossless-in-meaning rewrites live here. Anything we cannot
interpret is kept as-is and reported as a warning.
"""
import datetime
import re

HEADER = "# Ponia metadata (Pegasus-compatible superset), one file per platform folder"
GENERATOR_APP = "PoniaMDM"


def header(mode):
    """The two comment lines every file this tool writes starts with (PoniaIdent METADATA.md section 1)."""
    from . import __version__
    return HEADER + "\r\n# generator: %s %s %s" % (GENERATOR_APP, __version__, mode)

_DATE8 = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_DATE = re.compile(r"^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?$")
_DATE_YY = re.compile(r"^(\d{2})-(\d{1,2})-(\d{1,2})$")      # 96-5-24 (two-digit year)
_PCT = re.compile(r"^\d{1,3}%$")
_FLOAT = re.compile(r"^(?:0?\.\d+|1(?:\.0+)?|0)$")
_INT = re.compile(r"^\d{1,3}$")

# launch itself is dropped (the player is chosen from the platform); the core it names is read by
# PoniaIdent (`declare`) and kept as x-core / x-core-default (PoniaIdent METADATA.md section 3).
DROP_KEYS = {"launch", "command"}   # Ponia picks the player from the platform (command = launch):
EMPTY_VALUES = {"n/a", "na", "none", "unknown"}


def norm_date(v):
    v = v.strip()
    m = _DATE8.match(v)
    if m:
        return "-".join(m.groups())
    m = _DATE.match(v)
    if m:
        y, mo, d = m.groups()
        return y + (f"-{int(mo):02d}" if mo else "") + (f"-{int(d):02d}" if d else "")
    m = _DATE_YY.match(v)                      # two-digit year: only the full YY-M-D shape
    if m:
        yy, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            # a year not later than the current one is 20yy, otherwise 19yy (retro games: 96 -> 1996, 04 -> 2004)
            century = 2000 if yy <= datetime.date.today().year % 100 else 1900
            return f"{century + yy}-{mo:02d}-{d:02d}"
    return None


def norm_rating(v):
    v = v.strip()
    if _PCT.match(v):
        return v
    if _FLOAT.match(v):
        return f"{round(float(v) * 100)}%"
    if _INT.match(v) and int(v) <= 100:
        return f"{int(v)}%"
    return None


def convert_pairs(pairs, warn):
    out = []
    for k, v in pairs:
        if k in DROP_KEYS:
            continue
        if v.strip().lower() in EMPTY_VALUES:
            continue
        if not v.strip() and k not in ("collection", "game"):   # a key with nothing behind it
            continue
        if k in ("release", "releasedate"):
            n = norm_date(v)
            if n is None:
                warn("unparsed", k, v)
                if k == "releasedate":
                    continue
                out.append((k, v))
                continue
            k, v = "release", n
        elif k == "rating":
            n = norm_rating(v)
            if n is None:
                warn("unparsed", "rating", v)
            else:
                v = n
        out.append((k, v))
    # releasedate may collide with an existing release; keep the first one
    seen, res = set(), []
    for k, v in out:
        if k == "release":
            if "release" in seen:
                continue
            seen.add("release")
        res.append((k, v))
    return res


def convert_sections(sections, warn=lambda *a: None):
    return [(kind, convert_pairs(pairs, warn)) for kind, pairs in sections]


def _set(pairs, key, value):
    for i, (k, _v) in enumerate(pairs):
        if k == key:
            pairs[i] = (key, value)
            return
    pairs.append((key, value))


def arcade_family_of(launch):
    """"FBNeo" or "MAME" when a launch command runs a core of that family, else ""."""
    low = (launch or "").lower()
    if "fbneo" in low or "fbalpha" in low or "fba_libretro" in low:
        return "FBNeo"
    if "mame" in low:
        return "MAME"
    return ""


def merge_arcade_collections(sections, folder_name):
    """A pack that splits its arcade games by genre ("<genre> arcade") or whose folder is named after
    an engine ("FBNEO ACT", "FBNEO STG V", "MAME FTG hack") belongs to that engine's collection of the
    Ponia folder scheme: "Arcade - FBNeo" / "Arcade - MAME" (" hack" for a modified-games folder), with
    the matching shortname and sort-by. The genre stays in each game's `genre`. The engine is read from
    the collection's `launch` (call this before convert_sections drops it) or, when that names none,
    from the folder's name prefix."""
    folder = folder_name.lower()
    for kind, pairs in sections:
        if kind != "collection":
            continue
        d = dict(pairs)
        name = d.get("collection", "")
        family = arcade_family_of(d.get("launch", ""))
        by_prefix = next((f for f in ("FBNeo", "MAME") if folder.startswith(f.lower())), "")
        family = family or by_prefix
        if not family or not name or name.startswith("Arcade - "):
            continue
        genre_split = name.endswith("街机") or name.endswith("街機") or name.lower().endswith("arcade")
        if not genre_split and not folder.startswith(family.lower()):
            continue
        hack = "hack" in folder or "hack" in name.lower()
        target = family + (" hack" if hack else "")
        sort = (11 if hack else 10) if family == "MAME" else (13 if hack else 12)
        _set(pairs, "collection", "Arcade - " + target)
        _set(pairs, "shortname", target)
        _set(pairs, "sort-by", "%03d" % sort)
    return sections
