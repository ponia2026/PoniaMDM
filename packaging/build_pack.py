#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds the data folder PoniaMDM ships next to poniaident.exe.

    build_pack.py --poniaident <poniaident> --out <folder>
                  --fbneo fbneo_arcade.dat --mame2003plus mame2003-plus.xml
                  [--mame2010 mame2010.xml] --mame mame.xml
                  --index romset_to_sourcefile.pidx --emuelec emuelec_systems.tsv
                  --licenses <PoniaIdent>/licenses --attribution <PoniaIdent>/ATTRIBUTION.md [--l3 l3_results.tsv]

The output folder is what PONIA_DAT_DIR points at:
  poniaident.pidb              one L2 pack built from every list, so no xml is parsed at scan time
  romset_to_sourcefile.pidx    L1 index
  emuelec_systems.tsv          L0 EmuELEC table
  l3_results.tsv               PoniaIdent's published real runs, when given
  licenses/                    license texts of every list
  pack_manifest.json           inputs with sizes, hashes and set counts

The engine names the core of each list from its file name (fbneo..., mame2003-plus..., mame2010...,
mame...), so the inputs are copied under those names before packing. List order is the tie-break
order of the engine: an earlier list wins a tie. The light cores come first, the current MAME last.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

# Pack name of each list: the file name is how the engine tells which core the list belongs to.
LISTS = (
    ("fbneo", "fbneo_arcade.dat", "FBNeo list (non-commercial license, see licenses/FBNeo-license.txt)"),
    ("mame2003plus", "mame2003-plus.xml", "MAME 2003-Plus list (CC BY-SA 4.0)"),
    ("mame2010", "mame2010.xml", "MAME 2010 list (MAME license, non-commercial)"),
    ("mame", "mame.xml", "MAME -listxml output (GPL-2.0-or-later)"),
)

LICENSE_FILES = ("FBNeo-license.txt", "MAME-COPYING.txt", "GPL-2.0.txt", "README.md")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def count_sets(path):
    pattern = re.compile(rb'<(?:game|machine)\b')
    count = 0
    with open(path, "rb") as handle:
        for line in handle:
            count += len(pattern.findall(line))
    return count


def describe(path, note):
    return {
        "file": os.path.basename(path),
        "bytes": os.path.getsize(path),
        "sha256": sha256(path),
        "sets": count_sets(path),
        "note": note,
    }


def copy(src, out_dir, name=None):
    dst = os.path.join(out_dir, name or os.path.basename(src))
    shutil.copyfile(src, dst)
    return dst


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--poniaident", required=True, help="poniaident command line tool that runs on this machine")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fbneo", required=True)
    ap.add_argument("--mame2003plus", required=True)
    ap.add_argument("--mame2010")
    ap.add_argument("--mame", required=True)
    ap.add_argument("--index", required=True)
    ap.add_argument("--emuelec", required=True)
    ap.add_argument("--licenses", required=True, help="licenses folder of PoniaIdent")
    ap.add_argument("--attribution", required=True, help="ATTRIBUTION.md of PoniaIdent")
    ap.add_argument("--l3")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="mdm_pack_")
    try:
        given = {"fbneo": args.fbneo, "mame2003plus": args.mame2003plus,
                 "mame2010": args.mame2010, "mame": args.mame}
        inputs = []
        sources = []
        for key, name, note in LISTS:
            path = given[key]
            if not path:
                continue
            staged = copy(path, work, name)
            inputs.append(staged)
            sources.append(describe(staged, note))

        pack = os.path.join(args.out, "poniaident.pidb")
        cmd = [args.poniaident, "pack", pack]
        for path in inputs:
            cmd += ["--dat", path]
        subprocess.run(cmd, check=True)
        version = subprocess.run([args.poniaident, "--version"], capture_output=True, text=True).stdout.strip()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    copy(args.index, args.out, "romset_to_sourcefile.pidx")
    copy(args.emuelec, args.out, "emuelec_systems.tsv")
    if args.l3:
        copy(args.l3, args.out, "l3_results.tsv")

    lic_out = os.path.join(args.out, "licenses")
    os.makedirs(lic_out, exist_ok=True)
    for name in LICENSE_FILES:
        src = os.path.join(args.licenses, name)
        if os.path.exists(src):
            copy(src, lic_out)
    copy(args.attribution, lic_out)
    # this program's own statement for the pack (it holds lists the PoniaIdent pack leaves out)
    own = os.path.join(os.path.dirname(os.path.abspath(__file__)), "licenses")
    for name in ("PACK-LICENSE.md", "MAME2003-Plus-LICENSE.md"):
        copy(os.path.join(own, name), lic_out)

    manifest = {
        "schema": 1,
        "built_with": version,
        "built_at": time.strftime("%Y-%m-%d"),
        "pack": {
            "file": "poniaident.pidb",
            "bytes": os.path.getsize(pack),
            "sha256": sha256(pack),
            "sources": sources,
            "sets": sum(s["sets"] for s in sources),
        },
        "index": describe(os.path.join(args.out, "romset_to_sourcefile.pidx"), "L1 index"),
        "emuelec": {"file": "emuelec_systems.tsv",
                    "sha256": sha256(os.path.join(args.out, "emuelec_systems.tsv"))},
    }
    manifest["index"].pop("sets", None)
    with open(os.path.join(args.out, "pack_manifest.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(json.dumps(manifest["pack"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
