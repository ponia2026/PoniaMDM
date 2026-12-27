# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""Builds the arcade core pack for a GitHub release: one zip per core and the manifest the program reads.

    python build_addon.py --cores DIR --out DIR --base-url URL [--external id=URL ...]

DIR holds <name>_libretro.dll files. Each core becomes <id>_libretro_windows-x86_64.zip under --out and
is listed in arcade-pack.json with its SHA-256. A core hosted elsewhere (for example a PoniaCore release)
is given with --external id=URL: its zip is downloaded once to compute the hash and is not copied.
Upload everything in --out to the release whose tag is in --base-url.
"""
import argparse
import hashlib
import json
import os
import urllib.request
import zipfile

CORES = ("fbneo", "mame2003_plus", "mame2010", "mamearcade")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cores", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--version", default="")
    ap.add_argument("--external", action="append", default=[])
    a = ap.parse_args()
    external = dict(x.split("=", 1) for x in a.external)
    os.makedirs(a.out, exist_ok=True)
    items = []
    for cid in CORES:
        if cid in external:
            tmp = os.path.join(a.out, cid + ".external.tmp")
            urllib.request.urlretrieve(external[cid], tmp)
            items.append({"id": cid, "url": external[cid], "sha256": sha256_of(tmp), "size": os.path.getsize(tmp)})
            os.remove(tmp)
            continue
        lib = cid + "_libretro.dll"
        name = cid + "_libretro_windows-x86_64.zip"
        zpath = os.path.join(a.out, name)
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(os.path.join(a.cores, lib), lib)
        items.append({"id": cid, "url": a.base_url.rstrip("/") + "/" + name, "member": lib,
                      "sha256": sha256_of(zpath), "size": os.path.getsize(zpath)})
    with open(os.path.join(a.out, "arcade-pack.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"version": a.version, "cores": items}, f, indent=2)
        f.write("\n")
    for it in items:
        print(it["id"], it["size"], it["sha256"])


if __name__ == "__main__":
    main()
