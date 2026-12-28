# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Simplified -> Traditional (Taiwan) conversion, literal and conservative.

Engine: OpenCC `s2tw` (pure-python port, dictionaries bundled). It is
phrase-aware, so ambiguous characters resolve by context
(皇后 stays, 以后->以後, 放松->放鬆, 干杯->乾杯, 干部->幹部) and it does NOT
apply Taiwan wording swaps (that would be `s2twp`).

`zh_overrides.json` pins game-title terms the engine gets wrong
(e.g. 魂斗罗 must be 魂斗羅, not 魂鬥羅). Overrides win over the engine.
"""
import json
from functools import lru_cache
import os
import re

_HERE = os.path.dirname(__file__)
_cc = None
_over = None


def _load():
    global _cc, _over
    if _cc is None:
        from opencc import OpenCC
        _cc = OpenCC("s2tw")
        path = os.path.join(_HERE, "zh_overrides.json")
        with open(path, encoding="utf-8") as f:
            _over = json.load(f)
        _over["_rx"] = re.compile(
            "|".join(re.escape(k) for k in sorted(_over["terms"], key=len, reverse=True))
        ) if _over["terms"] else None
    return _cc, _over


_HAS_CJK = re.compile(r"[一-鿿]")


@lru_cache(maxsize=100000)
def to_trad(text):
    if not text or not _HAS_CJK.search(text):
        return text
    cc, over = _load()
    rx = over["_rx"]
    if rx is None:
        return cc.convert(text).replace("臺", "台")
    out, pos = [], 0
    for m in rx.finditer(text):
        out.append(cc.convert(text[pos:m.start()]))
        out.append(over["terms"][m.group(0)])
        pos = m.end()
    out.append(cc.convert(text[pos:]))
    return "".join(out).replace("臺", "台")        # everyday form of "tai", not the formal one


# fields that carry human text; everything else (file, paths, ids) is never touched
TEXT_KEYS = {"collection", "game", "description", "developer", "publisher", "genre"}


_t2s = None


def _t2s_engine():
    global _t2s
    if _t2s is None:
        from opencc import OpenCC
        _t2s = OpenCC("t2s")
    return _t2s


@lru_cache(maxsize=100000)
def to_simp(text):
    """Traditional -> Simplified. Many-to-one, so it is safe without phrase tables."""
    if not text or not _HAS_CJK.search(text):
        return text
    return _t2s_engine().convert(text)


def detect_script(text):
    """"trad" or "simp" when the text is clearly written in that script, else "" (also for mixed or tiny samples)."""
    if not text or not _HAS_CJK.search(text):
        return ""
    plain = _t2s_engine().convert(text)
    trad_marks = sum(1 for a, b in zip(text, plain) if a != b)       # characters that only exist in traditional
    cc, _over = _load()
    full = cc.convert(text)
    simp_marks = sum(1 for a, b in zip(text, full) if a != b)        # characters that only exist in simplified
    if trad_marks >= 3 and trad_marks > simp_marks:
        return "trad"
    if simp_marks >= 3 and simp_marks > trad_marks:
        return "simp"
    return ""


def mode_of(value):
    """Normalises the script option: "" (keep), "trad" or "simp"; True means "trad" (older callers)."""
    if value is True or value == "trad":
        return "trad"
    return "simp" if value == "simp" else ""


def convert_pairs(pairs, mode="trad"):
    fn = to_simp if mode == "simp" else to_trad
    return [(k, fn(v) if k in TEXT_KEYS else v) for k, v in pairs]
