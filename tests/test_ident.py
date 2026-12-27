# SPDX-License-Identifier: GPL-3.0-or-later
"""PoniaIdent bridge. The live tests run when PONIA_IDENT_EXE, PONIA_DAT_DIR and PONIA_IDENT_SAMPLE
(a folder of arcade zips) are set; the rest needs nothing."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import ident  # noqa: E402

SAMPLE = os.environ.get("PONIA_IDENT_SAMPLE")
live = pytest.mark.skipif(not (SAMPLE and ident.available()), reason="no poniaident tool or sample folder")


def test_clean_choice_drops_download_notes():
    ans = {"core_choice": {"note": "first download only", "notes": [{"code": "core_first_download", "args": []},
                                                                    {"code": "other", "args": []}],
                           "options": [{"core": "fbneo", "first_download": True}]}}
    ident.clean_choice(ans)
    assert [n["code"] for n in ans["core_choice"]["notes"]] == ["other"]
    assert "note" not in ans["core_choice"]
    assert ans["core_choice"]["options"][0]["first_download"] is False


def test_l3_key_empty_means_do_not_report():
    assert ident.l3_key({"l3_key": {"romset": "", "hash": "", "hash_algo": ""}}) is None
    assert ident.l3_key({}) is None
    key = ident.l3_key({"l3_key": {"romset": "sf2ce", "hash": "0123456789abcdef",
                                   "hash_algo": "crc32-sorted-sha256-16@1"}})
    assert key == {"romset": "sf2ce", "crc_set_hash": "0123456789abcdef", "hash_algo": "crc32-sorted-sha256-16@1"}


def test_unknown_system_is_refused():
    with pytest.raises(ValueError):
        ident.identify("x.zip", system="snes")


@live
def test_scan_streams_and_summarises():
    seen = []
    summary = ident.scan(SAMPLE, seen.append, recursive=False)
    archives = [o for o in seen if o.get("type") == "archive"]
    assert summary and summary["archives"] == len(archives) > 0
    assert all(n.get("code") != "core_first_download"
               for a in archives for n in (a.get("core_choice") or {}).get("notes", []))


@live
def test_scan_cancel():
    assert ident.scan(SAMPLE, lambda o: None, recursive=False, cancel=lambda: True) is None


@live
def test_identify_one_and_system_pin():
    path = os.path.join(SAMPLE, sorted(f for f in os.listdir(SAMPLE) if f.endswith(".zip"))[0])
    ans = ident.identify(path)
    assert "core_choice" in ans and "l3_key" in ans
    assert all(n.get("code") != "core_first_download" for n in ans["core_choice"].get("notes", []))
    ident.identify(path, system="fbneo")


@live
def test_platform_and_declare():
    assert ident.platform(SAMPLE)
    assert ident.declare(SAMPLE)["layout"] == "bare"
    with pytest.raises(ident.IdentError):
        ident.declare(os.path.join(SAMPLE, "no-such-folder"))
