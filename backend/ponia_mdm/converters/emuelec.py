# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""EmuELEC / EmulationStation: <roms>/<system>/gamelist.xml (+ images/, videos/)."""
import os
import re

from .base import Converter
from .folder import entry_from_item, review_lines
from .. import detect, platforms as P
from ..writer import Entry

SKIP_DIRS = {"bios", "bezels", "downloads", "savestates", "screenshots", "splash", "bgm",
             "system volume information", "$recycle.bin"}
HACK_DIRS = {"ips", "hack", "hacks"}
_DATE = re.compile(r"^(\d{4})(\d{2})(\d{2})")


_RX_GAME = re.compile(r"<game(?:\s[^>]*)?>(.*?)</game>", re.S)
_RX_TAG = re.compile(r"<([A-Za-z_][\w.\-]*)(?:\s[^>]*)?>(.*?)</\1>", re.S)
_RX_ENTITY = re.compile(r"&(#x[0-9A-Fa-f]+|#[0-9]+|lt|gt|quot|apos|amp);")
_RX_CDATA = re.compile(r"(<!\[CDATA\[.*?\]\]>)", re.S)
_NAMED = {"lt": "<", "gt": ">", "quot": '"', "apos": "'", "amp": "&"}


def _entity(m):
    name = m.group(1)
    if name in _NAMED:
        return _NAMED[name]
    try:
        return chr(int(name[2:], 16) if name[1] in "xX" else int(name[1:]))
    except (ValueError, OverflowError):
        return m.group(0)


def _xml_text(raw):
    """Element text as PoniaIdent decodes it: the five named entities, numeric references and
    CDATA; anything else stays as written."""
    out = []
    for part in _RX_CDATA.split(raw):
        out.append(part[9:-3] if part.startswith("<![CDATA[") else _RX_ENTITY.sub(_entity, part))
    return "".join(out)


def _read_gamelist(text):
    """The games of a gamelist.xml, one dict of tag -> text each. Read leniently: a hand-edited
    list often holds a bare "&" or an entity XML does not know, which a strict parser stops at,
    losing every game after it."""
    games = []
    for block in _RX_GAME.findall(text):
        tags = {}
        for name, value in _RX_TAG.findall(block):
            tags[name] = _xml_text(value).strip()
        games.append(tags)
    return games


def _text(g, tag):
    return g.get(tag) or None


def _description(v):
    """Each line trimmed, a blank line kept as "." (an empty line inside a value ends it in the Pegasus format)."""
    if not v:
        return None
    return "\n".join(l.strip() or "." for l in v.strip().split("\n"))


class _Conventional:
    """Media named by the EmuELEC drive convention: images/<game>-image|thumb|marquee.<ext> and
    videos/<game>-video.<ext>. Each folder is listed once (a card is slow), not stat-ed per game."""
    PICTURE = ("png", "jpg", "jpeg", "webp")
    MOVIE = ("mp4", "mkv", "avi", "webm", "mov")

    def __init__(self, sysdir):
        self.files = {}
        for sub in ("images", "videos"):
            folder = os.path.join(sysdir, sub)
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for n in names:
                self.files[n.lower()] = os.path.join(folder, n)

    def find(self, stem, kind):
        base = f"{stem.lower()}-{kind}."
        for ext in (self.MOVIE if kind == "video" else self.PICTURE):
            hit = self.files.get(base + ext)
            if hit:
                return hit
        return None


def _rating(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f"{round(f * 100)}%" if 0 < f <= 1 else None


def _release(v):
    m = _DATE.match(v or "")
    if not m or m.group(1) == "1970":           # ES writes 1970-01-01 for "unknown"
        return None
    y, mo, d = m.groups()
    if d != "01" or mo != "01":
        return f"{y}-{mo}-{d}"
    return y


def _players(v):
    return v.replace(" ", "") if v and re.fullmatch(r"\d+([\-–]\d+)?", v.replace(" ", "")) else None


def _media_dict(thumb, image, marquee, video):
    return {k: v for k, v in {
        "boxFront": thumb or image,
        "screenshot": image if thumb else None,
        "logo": marquee,
        "video": video,
    }.items() if v}


def _media(sysdir, g, conv, stem):
    """What the gamelist names when the file is there, else the file the naming convention gives."""
    def p(tag, kind):
        t = _text(g, tag)
        if t:
            f = os.path.normpath(os.path.join(sysdir, t.replace("\\", "/")))
            if os.path.isfile(f):
                return f
        return conv.find(stem, kind)
    return _media_dict(p("thumbnail", "thumb"), p("image", "image"), p("marquee", "marquee"), p("video", "video"))


def _declared_cores(src):
    """The cores the EmuELEC drive declares, read by PoniaIdent's `declare` (L0):
    ({system folder (lower case): "<core> emuelec@<tag>" or "<core> emuelec-folder"},
     {absolute game path (normcase): core from its gamelist <core>}).
    Empty when PoniaIdent is not there or does not see an EmuELEC layout."""
    from .. import ident
    defaults, games = {}, {}
    try:
        d = ident.declare(src)
    except Exception:
        return defaults, games
    if d.get("layout") != "emuelec":
        return defaults, games
    for x in d.get("declarations") or []:
        core = (x.get("core") or "").strip()      # as PoniaIdent gives it
        if not core or x.get("ambiguous"):        # no single core: the platform index decides at launch
            continue
        source = x.get("source") or ""
        if source == "gamelist" and x.get("game"):
            path = x["game"] if os.path.isabs(x["game"]) else os.path.join(src, x["game"])
            games[os.path.normcase(os.path.abspath(path))] = core
        elif source.startswith("upstream@") and x.get("system"):
            defaults[x["system"].lower()] = "%s emuelec@%s" % (core, source[len("upstream@"):])
        elif source == "folder-only" and x.get("system"):
            defaults[x["system"].lower()] = "%s emuelec-folder" % core
    return defaults, games


class EmuelecConverter(Converter):
    key = "emuelec"

    def build(self, src, arcade_engine="MAME", **_):
        src = os.path.abspath(src)
        entries, review = [], []
        declared_defaults, declared_games = _declared_cores(src)
        for sysname in sorted(os.listdir(src)):
            sysdir = os.path.join(src, sysname)
            if not os.path.isdir(sysdir) or sysname.lower() in SKIP_DIRS:
                continue
            plat = P.platform_from_folder(sysname)
            hack_sys = P.is_hack(sysname)
            if plat is None:
                plat = sysname.upper()
            listed, missing = set(), []
            conv = _Conventional(sysdir)
            gl = os.path.join(sysdir, "gamelist.xml")
            if os.path.isfile(gl):
                try:
                    with open(gl, encoding="utf-8-sig", errors="replace") as fh:
                        games = _read_gamelist(fh.read())
                except OSError as e:
                    review.append({"kind": "BADXML", "path": f"{sysname}/gamelist.xml", "error": str(e)})
                    games = []
                for g in games:
                    path = _text(g, "path")
                    if not path:
                        continue
                    rel = os.path.normpath(path.replace("\\", "/"))
                    full = os.path.join(sysdir, rel)
                    listed.add(os.path.normcase(os.path.abspath(full)))
                    if (_text(g, "hidden") or "").lower() == "true":   # hidden stays hidden: not picked up by the folder pass either
                        continue
                    if not os.path.isfile(full):
                        missing.append(f"{sysname}/{rel}")
                        continue
                    parts = [x.lower() for x in rel.split(os.sep)[:-1]]
                    hack = hack_sys or bool(HACK_DIRS & set(parts)) or P.is_hack(detect.stem_of(os.path.basename(rel)))
                    ent = Entry(platform=plat, hack=hack,
                                title=_text(g, "name") or detect.title_from(os.path.basename(rel)),
                                file=rel.replace(os.sep, "/"), src=full,
                                media=_media(sysdir, g, conv, detect.stem_of(os.path.basename(rel))),
                                archive=detect.ext_of(rel) in P.ARCHIVE_EXT,
                                conf="high", reason="emuelec_list", base_dir=sysdir)
                    stem = detect.stem_of(os.path.basename(rel)).lower()
                    if ent.title.lstrip().upper().startswith("[BIOS]") or (plat in ("MAME", "FBNeo") and stem in detect.ARCADE_BIOS):
                        ent.bios = True             # a system or device romset, not a game: left out of the output
                    pairs = {
                        "developer": _text(g, "developer"), "publisher": _text(g, "publisher"),
                        "genre": _text(g, "genre"), "players": _players(_text(g, "players")),
                        "release": _release(_text(g, "releasedate")),
                        "rating": _rating(_text(g, "rating")), "description": _description(_text(g, "desc")),
                    }
                    ent.pairs = [(k, v) for k, v in pairs.items() if v]
                    entries.append(ent)
            if missing:
                review.append({"kind": "MISSING", "system": sysname, "n": len(missing), "examples": missing[:3]})
            # files the gamelist does not know: classify them like a user folder
            hint_items = []
            for fn in sorted(os.listdir(sysdir)):
                full = os.path.join(sysdir, fn)
                if not os.path.isfile(full) or os.path.normcase(os.path.abspath(full)) in listed:
                    continue
                ext = detect.ext_of(fn)
                if ext not in P.UNIQUE_EXT and ext not in P.AMBIGUOUS_EXT:
                    continue
                it = detect.Item(path=full, rel=f"{sysname}/{fn}", name=fn)
                if ext in ("cue", "gdi", "m3u"):
                    it.companions = detect._companions(full, ext)
                detect.classify(it, plat if plat in P.PLATFORMS else None, hack_sys, arcade_engine)
                hint_items.append(it)
            owned = {c for it in hint_items for c in it.companions}
            hint_items = [i for i in hint_items if i.name not in owned]
            # keep EmuELEC's own system as the platform for generic containers
            for it in hint_items:
                if it.platform is None and plat in P.PLATFORMS:
                    it.platform, it.conf, it.reason = plat, "low", "sysfolder"
            for i in hint_items:
                ent = entry_from_item(i)
                stem = detect.stem_of(i.name)
                ent.media = _media_dict(conv.find(stem, "thumb"), conv.find(stem, "image"),
                                        conv.find(stem, "marquee"), conv.find(stem, "video"))
                entries.append(ent)
            review += review_lines(hint_items, [])
            for e in entries:
                if e.base_dir == sysdir:
                    e.core_default = e.core_default or declared_defaults.get(sysname.lower(), "")
                    if e.src:
                        e.core = e.core or declared_games.get(os.path.normcase(os.path.abspath(e.src)), "")
        return entries, review
