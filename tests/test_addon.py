# SPDX-License-Identifier: GPL-3.0-or-later
"""The arcade core pack: manifest, download with hash check, extraction, status."""
import hashlib
import json
import os
import pathlib
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ponia_mdm import addon, l3  # noqa: E402

EXT = ".dll" if sys.platform == "win32" else ".so"


@pytest.fixture
def pack(tmp_path, monkeypatch):
    cores = tmp_path / "cores"
    monkeypatch.setenv("PONIA_CORES_DIR", str(cores))
    src = tmp_path / "src"
    src.mkdir()
    items = []
    for cid in addon.REQUIRED:
        z = src / (cid + ".zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr(l3.CORES[cid] + EXT, b"core " + cid.encode())
        items.append({"id": cid, "url": z.as_uri(), "sha256": hashlib.sha256(z.read_bytes()).hexdigest(),
                      "size": z.stat().st_size})
    manifest = src / "arcade-pack.json"
    manifest.write_text(json.dumps({"version": "t", "cores": items}), encoding="utf-8")
    monkeypatch.setenv("PONIA_ADDON_MANIFEST", manifest.as_uri())
    return pathlib.Path(cores), manifest, items


def run_install():
    assert addon.start()
    addon.wait()
    return addon.status()


def test_install_then_status(pack):
    cores, _m, _items = pack
    assert addon.status()["installed"] is False and len(addon.status()["missing"]) == len(addon.REQUIRED)
    st = run_install()
    assert st["state"] == "done" and st["installed"] is True and st["error"] == ""
    assert (cores / (l3.CORES["fbneo"] + EXT)).read_bytes() == b"core fbneo"
    assert not [n for n in os.listdir(cores) if n.endswith((".part", ".download"))]


def test_optional_full_build_only_when_asked(pack):
    cores, manifest, items = pack
    z = manifest.parent / "full.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("mamearcade_libretro" + EXT, b"core full")
    items.append({"id": "mamearcade_full", "optional": True, "member": "mamearcade_libretro" + EXT, "url": z.as_uri(),
                  "sha256": hashlib.sha256(z.read_bytes()).hexdigest(), "size": z.stat().st_size})
    manifest.write_text(json.dumps({"cores": items}), encoding="utf-8")
    run_install()
    assert not (cores / (l3.CORES["mamearcade_full"] + EXT)).exists()
    assert addon.start(full=True)
    addon.wait()
    assert (cores / (l3.CORES["mamearcade_full"] + EXT)).read_bytes() == b"core full"
    assert (cores / (l3.CORES["mamearcade"] + EXT)).read_bytes() == b"core mamearcade"


def test_hash_mismatch_installs_nothing_for_that_core(pack):
    cores, manifest, items = pack
    items[1]["sha256"] = "0" * 64
    manifest.write_text(json.dumps({"cores": items}), encoding="utf-8")
    st = run_install()
    assert st["state"] == "error" and st["error"] == "hash"
    assert not (cores / (l3.CORES["mame2003_plus"] + EXT)).exists()
    assert not [n for n in os.listdir(cores) if n.endswith((".part", ".download"))]


def test_unreachable_manifest_is_offline(pack, monkeypatch):
    monkeypatch.setenv("PONIA_ADDON_MANIFEST", pack[1].with_name("nothing.json").as_uri())
    st = run_install()
    assert st["state"] == "error" and st["error"] == "offline"


def test_bad_manifest(pack):
    pack[1].write_text("[1, 2]", encoding="utf-8")
    assert run_install()["error"] == "manifest"
    pack[1].write_text(json.dumps({"cores": [{"id": "nope", "url": "u", "sha256": "x"}]}), encoding="utf-8")
    assert run_install()["error"] == "manifest"


def test_installed_cores_are_not_downloaded_again(pack):
    cores, manifest, items = pack
    run_install()
    items[0]["sha256"] = "0" * 64                  # would fail if fetched again
    manifest.write_text(json.dumps({"cores": items}), encoding="utf-8")
    assert run_install()["state"] == "done"
