# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""DOS archives are programs, not arcade romsets; and rules for missing ROMs of a set versus its parent."""
import os
import zipfile

from ponia_mdm import detect, verify


def _zip(path, names):
    with zipfile.ZipFile(path, "w") as z:
        for n in names:
            z.writestr(n, b"x")


def test_dos_archive_is_not_arcade(tmp_path):
    _zip(str(tmp_path / "RD.zip"), ["RD/RICK.COM", "RD/START.BAT", "RD/RICK.EGA"])
    items, _ = detect.scan(str(tmp_path))
    assert [(i.platform, i.reason.split("|")[0]) for i in items] == [("DOS", "arch_ext")]


def test_chosen_folder_name_is_a_platform_hint(tmp_path):
    d = tmp_path / "DOS"
    d.mkdir()
    _zip(str(d / "game.zip"), ["g/data.dat"])
    items, _ = detect.scan(str(d))
    assert items[0].platform == "DOS" and items[0].reason == "folder"


def test_missing_rom_ownership():
    row = {"missing_own": ["a.rom"], "missing_other": ["sm1.sm1"]}
    assert verify._lacks_own_files(row, "File a.rom not found")
    assert not verify._lacks_own_files(row, "sm1.sm1 is required")
    assert not verify._lacks_own_files({}, "x.rom missing")
    assert verify._lacks_own_files({"missing_own": ["a.rom"], "missing_other": []}, "something is missing")


def test_folder_follows_its_clear_majority(tmp_path):
    d = tmp_path / "mix"
    d.mkdir()
    _zip(str(d / "a.zip"), ["a/GO.EXE"])
    _zip(str(d / "b.zip"), ["b/RUN.BAT"])
    _zip(str(d / "odd.zip"), ["x/data1.bin2", "x/data2.bin3"])      # nothing to tell what it is
    items, _ = detect.scan(str(d))
    by = {i.name: i for i in items}
    assert by["odd.zip"].platform == "DOS" and by["odd.zip"].reason == "folder_vote"
    assert by["a.zip"].reason.startswith("arch_ext")


def test_no_vote_without_strong_evidence(tmp_path):
    d = tmp_path / "arc"
    d.mkdir()
    _zip(str(d / "g1.zip"), ["g1/a.bin2"])
    _zip(str(d / "g2.zip"), ["g2/b.bin3"])
    items, _ = detect.scan(str(d))
    assert {i.reason for i in items} == {"arcade_guess"}


def test_overwrite_replaces_foreign_metadata(tmp_path):
    from ponia_mdm.writer import Entry, write_inplace
    (tmp_path / "metadata.ponia.txt").write_text("collection: DOS\n\ngame: X\nfile: a.zip\n", encoding="utf-8")
    e = Entry(platform="DOS", hack=False, title="A", file="a.zip", base_dir=str(tmp_path), src=str(tmp_path / "a.zip"))
    kept = write_inplace([e])
    assert kept["warnings"] and kept["warnings"][0]["kind"] == "EXISTING"
    done = write_inplace([e], overwrite=True)
    assert done["folders"][str(tmp_path)] == 1 and not done["warnings"]
    assert (tmp_path / "metadata.ponia.txt.bak").exists()


def test_overwrite_keeps_what_the_old_file_knew(tmp_path):
    from ponia_mdm.writer import Entry, write_inplace
    t = tmp_path / "metadata.ponia.txt"
    t.write_text("collection: DOS\n\ngame: Rick Dangerous\nfile: RD.zip\ndeveloper: Core Design\nrelease: 1989\n", encoding="utf-8")
    e = Entry(platform="DOS", hack=False, title="RD", file="RD.zip", base_dir=str(tmp_path), src=str(tmp_path / "RD.zip"))
    write_inplace([e], overwrite=True)
    text = t.read_text(encoding="utf-8")
    assert "game: Rick Dangerous" in text and "developer: Core Design" in text and "release: 1989" in text


def test_hand_made_file_with_ponia_header_keeps_its_descriptions(tmp_path):
    from ponia_mdm import ponia_rules
    from ponia_mdm.writer import Entry, write_inplace
    t = tmp_path / "metadata.ponia.txt"
    t.write_text(ponia_rules.HEADER + "\ncollection: DOS\n\ngame: Rick Dangerous\nfile: RD.zip\ndeveloper: Core Design\n",
                 encoding="utf-8")
    e = Entry(platform="DOS", hack=False, title="RD", file="RD.zip", base_dir=str(tmp_path), src=str(tmp_path / "RD.zip"))
    write_inplace([e])
    assert "game: Rick Dangerous" in t.read_text(encoding="utf-8")


def test_tree_parent_never_replaces_a_bios_folder_file(tmp_path, monkeypatch):
    from ponia_mdm import l3
    monkeypatch.setenv("PONIA_L3_WORK", str(tmp_path / "work"))
    sysdir = tmp_path / "work" / "system"
    sysdir.mkdir(parents=True)
    (sysdir / "pgm.zip").write_bytes(b"from the bios folder")
    other = tmp_path / "tree" / "pgm.zip"
    other.parent.mkdir()
    other.write_bytes(b"a different copy")
    assert l3.link_into_system(str(other)) is False
    assert (sysdir / "pgm.zip").read_bytes() == b"from the bios folder"


def test_play_needs_a_known_core_and_game(tmp_path, monkeypatch):
    from ponia_mdm import l3
    monkeypatch.setenv("PONIA_L3_WORK", str(tmp_path / "work"))
    assert l3.play("nosuchcore", str(tmp_path / "x.zip"))["started"] is False


def test_sync_bios_clears_stale_files_only_when_the_folder_changed(tmp_path, monkeypatch):
    from ponia_mdm import l3
    monkeypatch.setenv("PONIA_L3_WORK", str(tmp_path / "work"))
    a = tmp_path / "a"
    a.mkdir()
    (a / "neogeo.zip").write_bytes(b"1111")
    l3.sync_bios(str(a))
    sysdir = tmp_path / "work" / "system"
    (sysdir / "sub").mkdir()
    (sysdir / "linked.zip").write_bytes(b"parent from the tree")
    l3.sync_bios(str(a))                          # nothing changed: nothing is cleared
    assert (sysdir / "linked.zip").exists()
    (a / "pgm.zip").write_bytes(b"22")
    l3.sync_bios(str(a))                          # a file was added: stale files go, folders stay
    assert not (sysdir / "linked.zip").exists() and (sysdir / "sub").is_dir()
    assert (sysdir / "neogeo.zip").exists() and (sysdir / "pgm.zip").exists()
    b = tmp_path / "b"
    b.mkdir()
    (b / "x.zip").write_bytes(b"3")
    l3.sync_bios(str(b))                          # another folder
    assert not (sysdir / "neogeo.zip").exists() and (sysdir / "x.zip").exists()


def test_short_bios_for_this_core_is_not_a_failure_of_the_core():
    row = {"incomplete": {"fbneo": {"pgm": ["ddp3_bios.u37", "bios.u42"]}}}
    assert verify._short_dependency(row, "fbneo", "[FBNeo] ROM with name ddp3_bios.u37 and CRC 0x1 is required")
    assert not verify._short_dependency(row, "mame2003_plus", "ddp3_bios.u37 NOT FOUND")
    assert not verify._short_dependency(row, "fbneo", "kov.p1 NOT FOUND")
    assert not verify._short_dependency({}, "fbneo", "anything")


def test_incomplete_for_is_read_from_the_dependencies():
    a = {"path": "x.zip", "candidates": [{"set": "kov", "confidence": "certain"}],
         "dependencies": [{"name": "pgm", "kind": "bios", "found": True, "needed": "no",
                           "incomplete_for": {"fbneo": ["ddp3_bios.u37"], "mame": []}}]}
    row = verify._row_from_answer("", a)
    assert row["incomplete"] == {"fbneo": {"pgm": ["ddp3_bios.u37"]}}


def test_bios_and_other_platform_folders_are_not_arcade():
    assert verify._not_arcade_folder("bios") and verify._not_arcade_folder("bios/mame/samples".replace("/", __import__("os").sep))
    assert verify._not_arcade_folder("snes") and verify._not_arcade_folder("famicom")
    for ok in ("", "arcade", "mame", "fbneo", "pgm2", "FBNEO ACT hack", "MAME FLY V"):
        assert not verify._not_arcade_folder(ok), ok


def test_proven_by_published_runs_needs_no_run(tmp_path, monkeypatch):
    row = {"cores": ["fbneo", "mamearcade"], "l3": {"fbneo": {"ok": 3, "fails": 0, "other_target": False}}}
    assert verify._proven_core(row) == "fbneo"
    row["l3"]["fbneo"]["fails"] = 1
    assert verify._proven_core(row) == ""
    assert verify._proven_core({"cores": ["fbneo"], "l3": {"fbneo": {"ok": 2, "fails": 0, "other_target": True}}}) == ""
    r = {"cores": ["fbneo"], "l3": {"fbneo": {"ok": 2, "fails": 0}}, "runs": {}, "verdict": "", "files": "complete"}
    verify._refresh(r)
    assert r["verdict"] == "ok" and r["proven"] == "fbneo"
