# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""HTTP API for the Vue UI (local, single user)."""
import os
import sys

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, addon, ident, l3, ops, platforms as P, settings
from .inplace import MdmError
from .verify import VERIFIER

app = FastAPI(title="PoniaMDM")


class PathReq(BaseModel):
    source: str
    path: str = ""
    quick: bool = False


class ConvertReq(PathReq):
    trad: bool | str = False         # False or "" keeps, True or "trad" = traditional, "simp" = simplified
    engine: str = "MAME"
    overrides: dict = {}
    overwrite: bool = False


def _fail(e):
    return HTTPException(400, f"{e.code}|{e.arg}")


@app.get("/api/settings")
def get_settings():
    return settings.load()


@app.post("/api/settings")
def post_settings(data: dict):
    return settings.save(data)


@app.get("/api/platforms")
def platforms():
    out = [{"key": k, "collection": v["collection"]} for k, v in P.PLATFORMS.items()]
    return out + [{"key": P.UNSORTED, "collection": "Unsorted"}]


@app.get("/api/about")
def about():
    try:
        from . import buildinfo
        release = buildinfo.RELEASE
    except ImportError:
        release = ""
    return {"version": __version__, "release": release, "ident": ident.version(), "pack": ident.pack_date()}


@app.post("/api/status")
def status(req: PathReq):
    try:
        return ops.status(req.source, req.path, req.quick)
    except MdmError as e:
        raise _fail(e)


@app.post("/api/convert")
def convert(req: ConvertReq):
    try:
        return ops.convert(req.source, req.path, req.trad, req.engine, req.overrides, req.overwrite)
    except MdmError as e:
        raise _fail(e)


@app.post("/api/delete")
def delete(req: PathReq):
    try:
        return {"removed": ops.delete(req.source, req.path)}
    except MdmError as e:
        raise _fail(e)


# ---- arcade check (L2 files, L3 real runs, a person's confirmation) ----

class VerifyPath(BaseModel):
    path: str
    system: str = ""


class VerifyRun(BaseModel):
    paths: list
    all_cores: bool = False
    bios_dir: str = ""


class VerifyConfirm(BaseModel):
    path: str
    core: str
    verdict: str


@app.post("/api/verify/open")
def verify_open(req: VerifyPath):
    VERIFIER.open(req.path)
    return VERIFIER.state()


@app.get("/api/verify/state")
def verify_state():
    return VERIFIER.state()


@app.post("/api/verify/scan")
def verify_scan(req: VerifyPath):
    if not os.path.isdir(req.path):
        raise HTTPException(400, "err.folder_missing|" + req.path)
    if not ident.available():
        raise HTTPException(400, "err.no_ident|")
    return {"started": VERIFIER.scan(req.path, req.system or None)}


@app.post("/api/verify/run")
def verify_run(req: VerifyRun):
    return {"started": VERIFIER.run([str(p) for p in req.paths], req.all_cores, req.bios_dir)}


class VerifyPlay(BaseModel):
    path: str
    core: str
    bios_dir: str = ""


@app.post("/api/verify/play")
def verify_play(req: VerifyPlay):
    return {"started": VERIFIER.play(req.path, req.core, req.bios_dir)}


@app.post("/api/verify/cancel")
def verify_cancel():
    VERIFIER.cancel()
    return {"ok": True}


@app.post("/api/verify/confirm")
def verify_confirm(req: VerifyConfirm):
    try:
        row = VERIFIER.confirm(req.path, req.core, req.verdict)
    except ValueError:
        raise HTTPException(400, "err.bad_verdict|" + req.verdict)
    if row is None:
        raise HTTPException(404, "err.no_run|")
    return row


@app.post("/api/verify/writeback")
def verify_writeback():
    return VERIFIER.writeback()


@app.get("/api/verify/shot")
def verify_shot(path: str, core: str, name: str):
    f = VERIFIER.shot(path, core, name)
    if not f:
        raise HTTPException(404, "err.no_shot|")
    return FileResponse(f, media_type="image/bmp", headers={"Cache-Control": "no-store"})


# ---- exporting real runs (for PoniaIdent's l3_add_runs.py) ----

@app.post("/api/verify/export")
def verify_export():
    try:
        return VERIFIER.export(os.path.join(settings.folder(), "l3-export"))
    except ident.IdentError as e:
        raise HTTPException(400, "err.raw|" + str(e))


@app.get("/api/addon/status")
def addon_status():
    return addon.status()


@app.post("/api/addon/install")
def addon_install():
    return {"started": addon.start()}


class AddonFull(BaseModel):
    on: bool


@app.post("/api/addon/mame_full")
def addon_mame_full(req: AddonFull):
    """Choose the buildbot build of mamearcade; it is downloaded first when it is not there yet."""
    started = False
    if req.on and not os.path.isfile(l3._lib(addon.FULL_ID)):
        started = addon.start(full=True)
    settings.save({"mame_full": req.on})
    return {"started": started}


@app.post("/api/addon/open_page")
def addon_open_page():
    import webbrowser
    webbrowser.open(addon.RELEASE_PAGE)
    return {"ok": True}


@app.post("/api/addon/cancel")
def addon_cancel():
    addon.cancel()
    return {"ok": True}


@app.post("/api/open_folder")
def open_folder(req: VerifyPath):
    """Shows a folder this program wrote in Explorer (only folders inside its own data folder)."""
    bases = [os.path.abspath(settings.folder()), os.path.abspath(l3.cores_dir())]
    f = os.path.abspath(req.path)
    if not any(f == b or f.startswith(b + os.sep) for b in bases) or not os.path.isdir(f):
        raise HTTPException(400, "err.folder_missing|" + req.path)
    if sys.platform == "win32":
        os.startfile(f)
    return {"ok": True}


def _dist_dir():
    base = getattr(sys, "_MEIPASS", None)          # PyInstaller: unpacked resources
    if base:
        return os.path.join(base, "frontend_dist")
    return os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")


_DIST = _dist_dir()
if os.path.isdir(_DIST):
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="ui")   # after all /api routes
