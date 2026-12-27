# SPDX-License-Identifier: GPL-3.0-or-later
"""Arcade check: rows from engine answers, runs, and a person's verdict replacing the automatic one."""
import os
import stat
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import l3, settings, verify  # noqa: E402

KEY = {"romset": "sf2ce", "hash": "3f9a1c8e2b7d4a60", "hash_algo": "crc32-sorted-sha256-16@1"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PONIA_IDENTITY", str(tmp_path / "identity.json"))
    monkeypatch.setenv("PONIA_CORES_DIR", str(tmp_path / "cores"))
    monkeypatch.setenv("PONIA_L3_WORK", str(tmp_path / "work"))
    monkeypatch.setattr(settings, "folder", lambda: str(tmp_path))
    (tmp_path / "cores").mkdir()
    ext = ".dll" if sys.platform == "win32" else ".so"
    (tmp_path / "cores" / ("fbneo_libretro" + ext)).write_bytes(b"core")
    (tmp_path / "cores" / ("mame2003_plus_libretro" + ext)).write_bytes(b"core")
    script = tmp_path / "runner.py"
    script.write_text("#!%s\nimport sys, os\nd = sys.argv[sys.argv.index('--snapshot') + 1]\n"
                      "open(os.path.join(d, 's1.bmp'), 'wb').write(b'BM')\n"
                      "print('{\"result\":\"ok\",\"fail_stage\":\"\",\"reason\":\"\",\"frames\":600,\"evidence\":\"still\","
                      "\"first_frame_ms\":10,\"changes\":1,\"core_build\":\"x\"}')\n" % sys.executable)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PONIA_L3RUN_EXE", str(script))
    return tmp_path


def answer(path, confidence="certain", missing=(), needs=(), bios=False):
    return {"type": "archive", "path": path, "l3_key": KEY,
            "candidates": [{"set": "sf2ce", "title": "Street Fighter II'", "confidence": confidence,
                            "missing": list(missing), "needs": [{"set": n} for n in needs], "bios": bios}],
            "core_choice": {"options": [{"core": "fbneo"}, {"core": "mame2003_plus"}, {"core": "other"}]}}


def test_row_states():
    root = os.path.join("r")
    assert verify._row_from_answer(root, answer("r/a.zip"))["files"] == "complete"
    assert verify._row_from_answer(root, answer("r/a.zip", "probable", missing=["x.bin"]))["files"] == "missing"
    assert verify._row_from_answer(root, answer("r/a.zip", "probable", needs=["sf2"]))["files"] == "needs"
    assert verify._row_from_answer(root, answer("r/a.zip", bios=True))["files"] == "bios"
    row = verify._row_from_answer(root, {"path": "r/sub/b.zip"})
    assert row["files"] == "unknown" and row["folder"] == "sub" and row["set"] == ""
    assert verify._row_from_answer(root, answer("r/a.zip"))["cores"] == ["fbneo", "mame2003_plus"]


def wait(v):
    for _ in range(200):
        if not v.job["running"]:
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_run_then_person_overrides(isolated):
    v = verify.Verifier()
    v.root = str(isolated)
    p = str(isolated / "街機" / "sf2ce.zip")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write(b"game")
    v.rows[p] = verify._row_from_answer(str(isolated), answer(p))
    v._answers[p] = {"l3_key": KEY}
    assert v.run([p])
    wait(v)
    run = v.rows[p]["runs"]["fbneo"]
    assert run["auto"] == "ok" and run["evidence"] == "still" and run["shots"] == ["s1"]
    assert v.rows[p]["verdict"] == "ok" and v.rows[p]["review"] is True     # ran to the end, picture never moved
    assert v.shot(p, "fbneo", "s1") and v.shot(p, "fbneo", "../x") is None

    row = v.confirm(p, "fbneo", "fail")               # the person looked: it does not play
    assert row["verdict"] == "fail" and row["review"] is False and row["runs"]["fbneo"]["auto"] == "ok"
    row = v.confirm(p, "fbneo", "")                   # back to what the core did
    assert row["verdict"] == "ok"
    v.confirm(p, "fbneo", "ok")

    import json
    from ponia_mdm import ident
    def fake_scan(root, out):
        json.dump({"archives": [{"path": p, "l3_key": KEY}]}, open(out, "w", encoding="utf-8"))
    ident_scan, ident.scan_json = ident.scan_json, fake_scan
    try:
        out = v.export(str(isolated / "out"))
    finally:
        ident.scan_json = ident_scan
    assert out["runs"] == 1 and out["skipped"] == 0
    assert sorted(os.listdir(out["folder"])) == ["README.txt", "runs.csv", "scan.json"]
    assert "fbneo,ok,x" in open(os.path.join(out["folder"], "runs.csv"), encoding="utf-8").read()


def test_failure_with_missing_dependencies_is_no_run(isolated, monkeypatch):
    monkeypatch.setattr(l3, "run_core", lambda core, path, **kw: {"result": "fails", "fail_stage": "load",
                                                                   "evidence": "black", "frames": 0})
    v = verify.Verifier()
    v.root = str(isolated)
    a = answer(str(isolated / "mslug.zip"))
    a["dependencies"] = [{"name": "neogeo", "kind": "bios", "found": False, "needed": "likely"}]
    p = a["path"]
    v.rows[p] = verify._row_from_answer(str(isolated), a)
    assert v.run([p])
    wait(v)
    run = v.rows[p]["runs"]["fbneo"]
    assert run["auto"] == "none" and run["fail_stage"] == "deps" and v.rows[p]["verdict"] == ""


def test_second_round_skips_playable_files_and_tried_cores(isolated, monkeypatch):
    calls = []

    def fake(core, path, **kw):
        calls.append((os.path.basename(path), core))
        return {"result": "fails", "fail_stage": "load", "evidence": "black", "frames": 0}
    monkeypatch.setattr(l3, "run_core", fake)
    v = verify.Verifier()
    v.root = str(isolated)
    good, bad = str(isolated / "good.zip"), str(isolated / "bad.zip")
    for p in (good, bad):
        v.rows[p] = verify._row_from_answer(str(isolated), answer(p))
    v.rows[good]["runs"]["fbneo"] = {"auto": "ok", "human": ""}
    v.rows[bad]["runs"]["fbneo"] = {"auto": "fails", "human": ""}
    for p in (good, bad):
        verify._refresh(v.rows[p])
    assert v.run([good, bad], all_cores=True)
    wait(v)
    assert calls == [("bad.zip", "mame2003_plus")]            # good plays; fbneo was already tried on bad
    assert v.job["files"] == 1 and v.job["files_done"] == 1 and v.job["total"] == 1


def _bmp(path, pixels, w=8, h=8):
    """24-bit BMP; pixels(x, y) -> (r, g, b)."""
    import struct
    stride = (w * 3 + 3) & ~3
    body = b"".join(b"".join(bytes(pixels(x, y)[::-1]) for x in range(w)).ljust(stride, b"\0") for y in range(h))
    head = b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(body), 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(head + body)


def test_pictures_decide_what_needs_a_look(tmp_path):
    black, text = tmp_path / "black", tmp_path / "text"
    for d in (black, text):
        d.mkdir()
    _bmp(str(black / "s1.bmp"), lambda x, y: (0, 0, 0))
    _bmp(str(text / "s1.bmp"), lambda x, y: [(0, 0, 0), (255, 128, 0), (0, 255, 0), (255, 255, 255)][(x + y) % 4])
    def run(d):
        return {"auto": "ok", "human": "", "evidence": "still", "changes": 0, "shots": ["s1"], "shot_dir": str(d)}
    assert verify._needs_look(run(black)) is True          # nothing was drawn
    assert verify._needs_look(run(text)) is False          # a warning or title screen is an ordinary start


def test_missing_rom_is_not_a_failure_of_the_core(isolated, monkeypatch):
    monkeypatch.setattr(l3, "run_core", lambda core, path, **kw: {
        "result": "fails", "fail_stage": "load", "evidence": "black", "frames": 420,
        "reason": "[FBNeo] ROM at index 165 with name sm1.sm1 and CRC 0x94416d67 is required"})
    v = verify.Verifier()
    v.root = str(isolated)
    p = str(isolated / "bjourney.zip")
    v.rows[p] = verify._row_from_answer(str(isolated), answer(p))
    assert v.run([p])
    wait(v)
    run = v.rows[p]["runs"]["fbneo"]
    assert run["auto"] == "none" and run["fail_stage"] == "missing_rom" and v.rows[p]["verdict"] == "fail"
    assert v.export(str(isolated / "out"))["runs"] == 0      # nothing about the core to hand on


def test_resolution_order_l3_and_dependencies():
    a = answer("r/mslug.zip")
    a["resolution"] = {"confidence": "high", "options": [
        {"core": "mame2003_plus", "l3": "high", "l3_ok": 2, "l3_fails": 0, "l3_targets": ["android-v8a"],
         "l3_other_target": True},
        {"core": "fbneo", "l3": "", "l3_ok": 0, "l3_fails": 0}]}
    a["dependencies"] = [{"name": "neogeo", "kind": "bios", "found": False, "needed": "likely"},
                         {"name": "x", "kind": "device", "found": True, "needed": "no"}]
    row = verify._row_from_answer("r", a)
    assert row["cores"] == ["mame2003_plus", "fbneo"] and row["confidence"] == "high"
    assert row["l3"]["mame2003_plus"] == {"verdict": "high", "ok": 2, "fails": 0, "targets": ["android-v8a"],
                                          "other_target": True}
    assert row["files"] == "needs" and row["needs"] == ["neogeo"] and len(row["deps"]) == 1


def test_state_counts(isolated):
    v = verify.Verifier()
    p = str(isolated / "a.zip")
    row = dict(verify._row_from_answer(str(isolated), answer(p)),
               runs={"fbneo": {"auto": "ok", "human": "", "evidence": "black"}})
    verify._refresh(row)
    v.rows[p] = row
    s = v.state()
    assert s["files"]["complete"] == 1 and s["plays"]["ok"] == 1 and s["plays"]["review"] == 1


def _meta(folder, generator=True, extra=()):
    from ponia_mdm import metafile, ponia_rules
    head = ponia_rules.header("folder-scan") if generator else ponia_rules.HEADER
    (folder / "metadata.ponia.txt").write_text(
        metafile.dump([("collection", [("collection", "Arcade - MAME")]),
                       ("game", [("game", "SF2CE"), ("file", "sf2ce.zip")] + list(extra))], header=head),
        encoding="utf-8")
    return folder / "metadata.ponia.txt"


def test_writeback_writes_x_core_tested_and_the_confirmed_core(isolated):
    folder = isolated / "Arcade - MAME"
    folder.mkdir()
    meta = _meta(folder, extra=[("x-core-tested", "\nfbneo android-v8a ok 2026-12-20\nmame2010 windows-x64 fails 2026-12-01")])
    v = verify.Verifier()
    v.root = str(isolated)
    p = str(folder / "sf2ce.zip")
    v.rows[p] = dict(verify._row_from_answer(str(isolated), answer(p)),
                     runs={"fbneo": {"auto": "fails", "human": "", "date": "2026-12-26"},
                           "mame2003_plus": {"auto": "ok", "human": "ok", "date": "2026-12-26"},
                           "mamearcade": {"auto": "none", "human": "", "date": "2026-12-26"}})
    assert v.writeback() == {"written": 1, "no_meta": 0, "files": 1}
    text = meta.read_text(encoding="utf-8")
    assert "fbneo android-v8a ok 2026-12-20" in text and "mame2010 windows-x64 fails 2026-12-01" in text
    assert "fbneo %s fails 2026-12-26" % l3.TARGET in text
    assert "mame2003_plus %s ok 2026-12-26" % l3.TARGET in text
    assert "mamearcade" not in text                                   # no run: nothing is written
    assert "x-core: mame2003_plus" in text                            # the person's confirmation
    v.rows[p]["runs"]["fbneo"].update(auto="ok", date="2026-12-27")   # a later run replaces the line of that core
    v.writeback()
    text = meta.read_text(encoding="utf-8")
    assert "fbneo %s ok 2026-12-27" % l3.TARGET in text and "fbneo %s fails" % l3.TARGET not in text
    assert text.count("fbneo android-v8a ok") == 1


def test_merge_tested_rule():
    from ponia_mdm import writer
    out = writer.merge_tested(["fbneo - ok", "fbneo windows-x64 ok 2026-12-01", "odd line", "mame2010 linux-x86_64 fails"],
                              [("fbneo", "windows-x64", "fails", "2026-12-02"), ("fbneo", "windows-x64", "ok", "2026-12-03")])
    assert out == ["fbneo - ok", "odd line", "mame2010 linux-x86_64 fails", "fbneo windows-x64 ok 2026-12-03"]


def test_writeback_keeps_another_programs_generator(isolated):
    folder = isolated / "Other"
    folder.mkdir()
    meta = folder / "metadata.ponia.txt"
    meta.write_text("# Ponia metadata (Pegasus-compatible superset), one file per platform folder\r\n"
                    "# generator: PoniaEmu 1.1.0 pegasus-import\r\n\r\ngame: SF2CE\r\nfile: sf2ce.zip\r\n"
                    "x-core: fbneo\r\n", encoding="utf-8")
    v = verify.Verifier()
    v.root = str(isolated)
    p = str(folder / "sf2ce.zip")
    v.rows[p] = dict(verify._row_from_answer(str(isolated), answer(p)),
                     runs={"fbneo": {"auto": "ok", "human": "", "date": "2026-12-26"}})
    assert v.writeback()["written"] == 1
    text = meta.read_text(encoding="utf-8")
    assert "# generator: PoniaEmu 1.1.0 pegasus-import" in text and "x-core: fbneo" in text
    assert "fbneo %s ok 2026-12-26" % l3.TARGET in text


def test_generator_line_and_ownership(isolated):
    from ponia_mdm import inplace
    a = isolated / "a"
    a.mkdir()
    b = isolated / "b"
    b.mkdir()
    ours = _meta(a)
    legacy = _meta(b, generator=False,
                   extra=[("x-core", "fbneo"), ("x-core-tested", "\nfbneo windows-x64 ok 2026-12-25")])
    assert open(ours, encoding="utf-8").read().splitlines()[1].startswith("# generator: PoniaMDM ")
    assert inplace.is_ours(str(ours)) and inplace.written_by_us(str(ours))
    assert inplace.is_ours(str(legacy)) and not inplace.written_by_us(str(legacy))
    # a file without a generator line: its x-core may have meant anything, so it is not kept
    assert inplace.kept_fields(str(legacy)) == {"sf2ce.zip": [("x-core-tested", "\nfbneo windows-x64 ok 2026-12-25")]}
    _meta(a, extra=[("x-core", "mame2003_plus")])
    assert ("x-core", "mame2003_plus") in inplace.kept_fields(str(ours))["sf2ce.zip"]


def test_parent_in_another_folder_is_made_visible_to_the_cores(isolated, monkeypatch):
    monkeypatch.setattr(l3, "run_core", lambda core, path, **kw: {"result": "ok", "evidence": "moving", "frames": 60, "changes": 40})
    v = verify.Verifier()
    v.root = str(isolated)
    child, parent = isolated / "A" / "child.zip", isolated / "B" / "parent.zip"
    for f in (child, parent):
        f.parent.mkdir()
        f.write_bytes(b"zip")
    for f in (child, parent):
        v.rows[str(f)] = verify._row_from_answer(str(isolated), answer(str(f)))
    v.rows[str(child)]["needs"] = ["parent"]
    assert v.run([str(child)])
    wait(v)
    assert (l3.work_dir() and os.path.isfile(os.path.join(l3.work_dir(), "system", "parent.zip")))


def test_bios_flag_needs_a_name_match_or_certainty():
    a = answer("r/mslug3cq.zip", "probable")
    a["candidates"][0].update({"bios": True, "name_match": False})
    assert verify._row_from_answer("r", a)["files"] != "bios"
    a["candidates"][0].update({"name_match": True})
    assert verify._row_from_answer("r", a)["files"] == "bios"
    b = answer("r/tms32032.zip", "certain")
    b["candidates"][0].update({"bios": True, "name_match": False})
    assert verify._row_from_answer("r", b)["files"] == "bios"
