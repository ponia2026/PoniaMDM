# SPDX-License-Identifier: GPL-3.0-or-later
"""Real runs on this computer: the runner's verdict, crashes, hangs, and the runs.csv export format."""
import csv
import os
import stat
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import l3, settings  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PONIA_CORES_DIR", str(tmp_path / "cores"))
    monkeypatch.setenv("PONIA_L3_WORK", str(tmp_path / "work"))
    monkeypatch.setattr(settings, "folder", lambda: str(tmp_path))
    (tmp_path / "cores").mkdir()
    return tmp_path


def fake_runner(tmp_path, monkeypatch, body):
    script = tmp_path / "runner.py"
    script.write_text("#!%s\nimport sys\n%s\n" % (sys.executable, body))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PONIA_L3RUN_EXE", str(script))
    ext = ".dll" if sys.platform == "win32" else ".so"
    (tmp_path / "cores" / ("fbneo_libretro" + ext)).write_bytes(b"core bytes")
    (tmp_path / "x.zip").write_bytes(b"game")


def test_run_core_reads_verdict(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, 'print(\'{"stage":"core_init"}\')\n'
                'print(\'{"result":"ok","fail_stage":"","first_frame_ms":500,"frames":120,"changes":40,'
                '"core_build":"v1"}\')')
    v = l3.run_core("fbneo", str(isolated / "x.zip"))
    assert v["result"] == "ok" and v["first_frame_ms"] == 500 and v["core_build"] == "v1"


def test_run_core_crash_keeps_last_stage(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, 'print(\'{"stage":"core_init"}\')\nprint(\'{"stage":"load"}\')\n'
                'sys.stdout.flush()\nimport os\nos._exit(3)')
    assert l3.run_core("fbneo", str(isolated / "x.zip")) ["fail_stage"] == "load"      # stopped while loading


def test_run_core_crash_before_the_core_got_going_is_no_run(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, 'print(\'{"stage":"core_init"}\')\nsys.stdout.flush()\nimport os\nos._exit(3)')
    assert l3.run_core("fbneo", str(isolated / "x.zip"))["fail_stage"] == "core_init"


def test_run_core_hang_is_timeout(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, 'import time\ntime.sleep(30)')
    assert l3.run_core("fbneo", str(isolated / "x.zip"), timeout=1)["fail_stage"] == "timeout"   # no run


def test_missing_core():
    v = l3.run_core("mame2010", "x.zip")
    assert v.get("missing_core") and v["result"] == "none"


def test_runs_csv_format(isolated):
    out = isolated / "runs.csv"
    l3.write_runs_csv(str(out), [("D:/街機/a.zip", "fbneo", "ok", "v1"), ("b.zip", "mamearcade", "fails", ""),
                                 ("c.zip", "fbneo", "fails", None)])
    rows = list(csv.DictReader(open(out, encoding="utf-8", newline="")))
    assert [r["result"] for r in rows] == ["ok", "fails", "fails"]
    assert rows[0]["file"] == "D:/街機/a.zip" and rows[0]["core_build"] == "v1"
    assert list(rows[0]) == ["file", "core", "result", "core_build", "frames", "reason"]


def test_missing_game_file_is_no_run(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, "print(" + repr('{"result":"ok"}') + ")")
    assert l3.run_core("fbneo", str(isolated / "gone.zip")) == {"result": "none", "fail_stage": "game_missing"}


def test_play_window_closed_by_the_person_is_not_a_failure(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, "import os\nos._exit(0)")
    assert l3.play("fbneo", str(isolated / "x.zip")) == {"started": True}


def test_play_refused_by_the_core_says_why(isolated, monkeypatch):
    fake_runner(isolated, monkeypatch, 'print(\'{"stage":"load"}\')\nprint(\'{"result":"fails","fail_stage":"load"}\')\n'
                'sys.stdout.flush()\nimport os\nos._exit(0)')
    out = l3.play("fbneo", str(isolated / "x.zip"))
    assert out["started"] is False and out["stage"] == "load"
