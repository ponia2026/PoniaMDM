# SPDX-License-Identifier: GPL-3.0-or-later
"""EmuELEC and Pegasus conversion rules shared with PoniaEmu: lenient gamelist reading, media named
by convention, blank description lines, ambiguous cores, engine collections of arcade packs."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import ident, inplace, metafile, ponia_rules  # noqa: E402
from ponia_mdm.converters import emuelec  # noqa: E402

GAMELIST = """<?xml version="1.0"?>
<gameList>
  <game><path>./a.nes</path><name>Tom &amp; Jerry</name><desc>one

two &#33;</desc><thumbnail>./images/a-thumb.png</thumbnail></game>
  <game><path>./b.nes</path><name>Bad & Bold</name><developer><![CDATA[A <B>]]></developer></game>
  <game><path>./c.nes</path><name>Hidden</name><hidden>true</hidden></game>
  <game><path>./d.nes</path><name>After</name><image>./images/gone.png</image></game>
</gameList>"""


def drive(tmp_path):
    sysdir = tmp_path / "nes"
    (sysdir / "images").mkdir(parents=True)
    (sysdir / "videos").mkdir()
    for n in ("a.nes", "b.nes", "c.nes", "d.nes", "e.nes"):
        (sysdir / n).write_bytes(b"x")
    (sysdir / "gamelist.xml").write_text(GAMELIST, encoding="utf-8")
    for n in ("a-thumb.png", "D-IMAGE.PNG", "d-marquee.jpg", "e-image.png"):
        (sysdir / "images" / n).write_bytes(b"x")
    (sysdir / "videos" / "d-video.mp4").write_bytes(b"x")
    return sysdir


def build(tmp_path, monkeypatch):
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "emuelec", "declarations": []})
    entries, _review = emuelec.EmuelecConverter().build(str(tmp_path))
    return {e.file: e for e in entries}


def test_lenient_gamelist_keeps_games_after_a_bare_ampersand(tmp_path, monkeypatch):
    drive(tmp_path)
    games = build(tmp_path, monkeypatch)
    assert games["a.nes"].title == "Tom & Jerry"
    assert games["b.nes"].title == "Bad & Bold" and dict(games["b.nes"].pairs)["developer"] == "A <B>"
    assert "c.nes" not in games                       # hidden
    assert "d.nes" in games                           # listed after the bare "&"


def test_tag_match_uses_a_real_backreference():
    got = emuelec._read_gamelist("<game><name>x</name><path>p</path></game>")
    assert got == [{"name": "x", "path": "p"}]


def test_blank_description_lines_become_dots(tmp_path, monkeypatch):
    drive(tmp_path)
    assert dict(build(tmp_path, monkeypatch)["a.nes"].pairs)["description"] == "one\n.\ntwo !"


def test_media_by_convention(tmp_path, monkeypatch):
    sysdir = drive(tmp_path)
    games = build(tmp_path, monkeypatch)
    assert games["a.nes"].media["boxFront"] == str(sysdir / "images" / "a-thumb.png")
    d = games["d.nes"].media                           # gamelist names a missing file: the convention file is used
    assert os.path.basename(d["boxFront"]) == "D-IMAGE.PNG" and d["logo"].endswith("d-marquee.jpg")
    assert d["video"].endswith("d-video.mp4")
    assert os.path.basename(games["e.nes"].media["boxFront"]) == "e-image.png"   # not in the gamelist at all


def test_ambiguous_declaration_writes_no_core(monkeypatch):
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "emuelec", "declarations": [
        {"system": "nes", "game": "", "core": "nestopia", "source": "upstream@v4.8", "ambiguous": True},
        {"system": "snes", "game": "", "core": "snes9x", "source": "upstream@v4.8", "ambiguous": False}]})
    defaults, _games = emuelec._declared_cores("x")
    assert defaults == {"snes": "snes9x emuelec@v4.8"}


def convert_pack(tmp_path, folder, text):
    d = tmp_path / folder
    d.mkdir()
    (d / "metadata.pegasus.txt").write_text(text, encoding="utf-8")
    inplace.convert_pegasus(str(d), log=lambda it: None)
    return [dict(p) for _k, p in metafile.parse((d / "metadata.ponia.txt").read_text(encoding="utf-8"))]


def test_engine_prefixed_folders_join_the_engine_collection(tmp_path, monkeypatch):
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "pegasus", "declarations": []})
    for folder, name in (("FBNEO ACT", "FBNEO ACT"), ("FBNEO STG V", "Shooting"), ("fbneo hack", "Mods")):
        coll = convert_pack(tmp_path, folder, "collection: %s\nlaunch: retroarch -L fbneo_libretro.dll {file.path}\n"
                                              "\ngame: G\nfile: g.zip\n" % name)[0]
        want = "Arcade - FBNeo hack" if "hack" in folder else "Arcade - FBNeo"
        assert coll["collection"] == want and coll["sort-by"] == ("013" if "hack" in folder else "012")
        assert "launch" not in coll


def test_genre_split_arcade_and_plain_collections(tmp_path, monkeypatch):
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "pegasus", "declarations": []})
    coll = convert_pack(tmp_path, "packs", "collection: 射击 街机\nlaunch: retroarch -L mame_libretro.dll {file.path}\n")[0]
    assert coll["collection"] == "Arcade - MAME" and coll["shortname"] == "MAME" and coll["sort-by"] == "010"
    other = convert_pack(tmp_path, "nes", "collection: Nintendo\nlaunch: retroarch -L fceumm_libretro.dll {file.path}\n")[0]
    assert other["collection"] == "Nintendo"


def test_empty_value_keys_dropped():
    got = ponia_rules.convert_pairs([("game", "x"), ("developer", " "), ("genre", "RPG")], lambda *a: None)
    assert got == [("game", "x"), ("genre", "RPG")]
