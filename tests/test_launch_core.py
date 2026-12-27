# SPDX-License-Identifier: GPL-3.0-or-later
"""Pegasus conversion keeps the cores the launch commands name, as PoniaIdent's `declare` reads them:
x-core for a game's own launch, x-core-default for the collection's (PoniaIdent METADATA.md)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import ident, inplace, metafile  # noqa: E402

PEGASUS = ("collection: Arcade\nlaunch: retroarch -L /c/mame_libretro.so {file.path}\n\n"
           "game: Batman Forever\nfile: batmanfr.zip\n\n"
           "game: Metal Slug\nfile: mslug.zip\ncommand: retroarch -L /c/fbneo_libretro.so {file.path}\n")


def collection(tmp_path):
    folder = tmp_path / "arcade"
    folder.mkdir()
    (folder / "metadata.pegasus.txt").write_text(PEGASUS, encoding="utf-8")
    return folder


def converted(folder):
    text = (folder / "metadata.ponia.txt").read_text(encoding="utf-8")
    return text, [dict(p) for _k, p in metafile.parse(text)]


def test_cores_from_declare(tmp_path, monkeypatch):
    folder = collection(tmp_path)
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "pegasus", "declarations": [
        {"system": "Arcade", "game": "arcade/batmanfr.zip", "core": "mamearcade", "source": "pegasus-collection"},
        {"system": "Arcade", "game": "arcade/mslug.zip", "core": "fbneo", "source": "pegasus-game"}]})
    inplace.convert_pegasus(str(tmp_path), log=lambda it: None)
    text, (coll, batman, mslug) = converted(folder)
    assert text.splitlines()[1].startswith("# generator: PoniaMDM ") and text.splitlines()[1].endswith(" pegasus-convert")
    assert coll["x-core-default"] == "mamearcade pegasus-collection" and "launch" not in coll
    assert "x-core" not in batman                       # no launch of its own: the collection default applies
    assert mslug["x-core"] == "fbneo" and "command" not in mslug


def test_no_poniaident_no_cores(tmp_path, monkeypatch):
    folder = collection(tmp_path)

    def missing(r):
        raise ident.IdentError("poniaident not found")
    monkeypatch.setattr(ident, "declare", missing)
    inplace.convert_pegasus(str(tmp_path), log=lambda it: None)
    assert "x-core" not in converted(folder)[0]


@pytest.mark.skipif(not os.environ.get("PONIA_IDENT_EXE"), reason="no poniaident tool")
def test_live_declare(tmp_path):
    folder = collection(tmp_path)
    inplace.convert_pegasus(str(tmp_path), log=lambda it: None)
    _text, (coll, batman, mslug) = converted(folder)
    assert coll["x-core-default"] == "mamearcade pegasus-collection"
    assert "x-core" not in batman and mslug["x-core"] == "fbneo"


def test_reconvert_keeps_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "pegasus", "declarations": []})
    (tmp_path / "metadata.pegasus.txt").write_text("collection: Arcade\n\ngame: SF2\nfile: sf2.zip\n",
                                                   encoding="utf-8")
    inplace.convert_pegasus(str(tmp_path), log=lambda it: None)
    meta = tmp_path / "metadata.ponia.txt"
    meta.write_text(meta.read_text(encoding="utf-8").replace(
        "file: sf2.zip", "file: sf2.zip\r\nx-core-tested:\r\n  fbneo windows-x64 ok 2026-12-26"), encoding="utf-8")
    inplace.convert_pegasus(str(tmp_path), log=lambda it: None)
    assert "fbneo windows-x64 ok 2026-12-26" in meta.read_text(encoding="utf-8")


def test_pegasus_root_of(tmp_path):
    folder = collection(tmp_path)
    (folder / "sub").mkdir()
    assert ident.pegasus_root_of(str(tmp_path)) == str(tmp_path)
    assert ident.pegasus_root_of(str(folder / "sub")) == str(folder)
    other = tmp_path / "plain"
    other.mkdir()
    assert ident.pegasus_root_of(str(other)) is None or ident.pegasus_root_of(str(other)) != str(other)
