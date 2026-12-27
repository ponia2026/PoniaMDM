# SPDX-License-Identifier: GPL-3.0-or-later
"""EmuELEC conversion keeps the cores the drive declares: x-core-default per system, x-core per game."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import ident, metafile, ops  # noqa: E402

GAMELIST = """<?xml version="1.0"?>
<gameList>
  <game><path>./sf2.zip</path><name>Street Fighter II</name><core>mame2003_plus</core></game>
  <game><path>./mslug.zip</path><name>Metal Slug</name></game>
</gameList>
"""


def drive(tmp_path):
    for name in ("mame", "snes", "bios", "savestates", "splash"):
        (tmp_path / name).mkdir()
    (tmp_path / "mame" / "gamelist.xml").write_text(GAMELIST, encoding="utf-8")
    (tmp_path / "mame" / "sf2.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    (tmp_path / "mame" / "mslug.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    return tmp_path


def blocks(path):
    return [(k, dict(p)) for k, p in metafile.parse(open(path, encoding="utf-8").read())]


def test_declared_cores_are_written(tmp_path, monkeypatch):
    root = drive(tmp_path)
    monkeypatch.setattr(ident, "declare", lambda r: {"layout": "emuelec", "declarations": [
        {"system": "mame", "game": "", "core": "mame2003_plus", "source": "upstream@v4.7"},
        {"system": "mame", "game": "mame/sf2.zip", "core": "fbneo", "source": "gamelist"},
        {"system": "snes", "game": "", "core": "snes9x", "source": "folder-only"}]})
    ops.convert("emuelec", str(root))
    out = blocks(root / "mame" / "metadata.ponia.txt")
    coll = [d for k, d in out if k == "collection"][0]
    games = {d["file"]: d for k, d in out if k == "game"}
    assert coll["x-core-default"] == "mame2003_plus emuelec@v4.7"
    assert games["sf2.zip"]["x-core"] == "fbneo" and "x-core" not in games["mslug.zip"]
    text = open(root / "mame" / "metadata.ponia.txt", encoding="utf-8").read()
    assert text.splitlines()[1].endswith(" emuelec-import")


def test_no_poniaident_writes_no_cores(tmp_path, monkeypatch):
    root = drive(tmp_path)

    def missing(r):
        raise ident.IdentError("poniaident not found")
    monkeypatch.setattr(ident, "declare", missing)
    ops.convert("emuelec", str(root))
    assert "x-core" not in open(root / "mame" / "metadata.ponia.txt", encoding="utf-8").read()


@pytest.mark.skipif(not os.environ.get("PONIA_IDENT_EXE"), reason="no poniaident tool")
def test_live_declare(tmp_path):
    root = drive(tmp_path)
    (root / "snes" / "Mario.sfc").write_bytes(b"\0" * 1024)
    ops.convert("emuelec", str(root))
    out = blocks(root / "mame" / "metadata.ponia.txt")
    games = {d["file"]: d for k, d in out if k == "game"}
    coll = [d for k, d in out if k == "collection"][0]
    assert games["sf2.zip"]["x-core"] == "mame2003_plus"           # the gamelist <core>
    assert "x-core-default" not in coll                             # EmuELEC's mame system names several cores
    snes = [d for k, d in blocks(root / "snes" / "metadata.ponia.txt") if k == "collection"][0]
    core, source = snes["x-core-default"].split()
    assert core == "snes9x" and source.startswith("emuelec@")
