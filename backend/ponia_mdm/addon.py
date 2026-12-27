# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Equuleus Works
"""The arcade core pack: libretro cores that are downloaded on demand instead of shipped in the program.

A manifest (JSON, published next to the pack) lists each core's download URL, its SHA-256 and the
file to extract. The cores go to the program's cores folder, which is where the runs look for them.
Nothing is installed without a matching hash. Downloading happens in a background thread; the page
polls `status()` for progress.
"""
import hashlib
import json
import os
import shutil
import threading
import urllib.request
import zipfile

from . import l3, settings

MANIFEST_URL = "https://github.com/ponia2026/PoniaMDM/releases/download/arcade-pack/arcade-pack.json"
RELEASE_PAGE = "https://github.com/ponia2026/PoniaMDM/releases/tag/arcade-pack"
REQUIRED = ("fbneo", "mame2003_plus", "mame2010", "mamearcade")      # the arcade page is usable when all of these are present
FULL_ID = "mamearcade_full"     # optional manifest entry: the buildbot build of mamearcade
CHUNK = 256 * 1024
NET_TIMEOUT = 20

_LOCK = threading.Lock()
_STATE = {"state": "idle", "core": "", "done": 0, "total": 0, "error": "", "detail": ""}
_CANCEL = threading.Event()
_THREAD = None


class AddonError(Exception):
    """`code` is a translation key suffix; `detail` is free text for the log line."""

    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail))
        self.code, self.detail = code, detail


def manifest_url():
    return os.environ.get("PONIA_ADDON_MANIFEST") or MANIFEST_URL


def _writable(folder):
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, ".w%d" % os.getpid())
        with open(probe, "w"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def missing():
    return [c for c in REQUIRED if not os.path.isfile(l3._lib(c))]


def status():
    with _LOCK:
        out = dict(_STATE)
    miss = missing()
    out.update(installed=not miss, missing=miss, dir=l3.cores_dir(), page=RELEASE_PAGE,
               writable=_writable(l3.cores_dir()), full_installed=os.path.isfile(l3._lib(FULL_ID)),
               full_on=bool(settings.load().get("mame_full")))
    return out


def _set(**kw):
    with _LOCK:
        _STATE.update(kw)


def _open(url):
    req = urllib.request.Request(url, headers={"User-Agent": "PoniaMDM"})
    try:
        return urllib.request.urlopen(req, timeout=NET_TIMEOUT)
    except OSError as e:
        raise AddonError("offline", str(e))


def load_manifest():
    with _open(manifest_url()) as r:
        try:
            data = json.loads(r.read().decode("utf-8"))
        except (ValueError, OSError) as e:
            raise AddonError("manifest", str(e))
    cores = data.get("cores") if isinstance(data, dict) else None
    if not isinstance(cores, list) or not all(isinstance(c, dict) and c.get("id") in l3.CORES and c.get("url")
                                              and c.get("sha256") for c in cores):
        raise AddonError("manifest", "unexpected content")
    return data


def _download(item, dest):
    """Download `item["url"]` to `dest`, checking the SHA-256; raises AddonError, removes a partial file."""
    digest = hashlib.sha256()
    try:
        with _open(item["url"]) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or item.get("size") or 0)
            _set(core=item["id"], done=0, total=total, state="downloading")
            done = 0
            while True:
                if _CANCEL.is_set():
                    raise AddonError("cancelled")
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                _set(done=done)
    except AddonError:
        _discard(dest)
        raise
    except OSError as e:
        _discard(dest)
        raise AddonError("write" if isinstance(e, PermissionError) else "offline", str(e))
    if digest.hexdigest().lower() != item["sha256"].lower():
        _discard(dest)
        raise AddonError("hash", item["id"])


def _discard(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _extract(item, archive, folder):
    """Put the core's library into `folder` under its final name (written beside it, then renamed)."""
    final = l3._lib(item["id"])
    _set(state="extracting")
    part = final + ".part"
    try:
        with zipfile.ZipFile(archive) as z:
            want = item.get("member")
            names = [n for n in z.namelist() if not n.endswith("/")]
            if want not in names:
                ext = os.path.splitext(final)[1].lower()
                libs = [n for n in names if n.lower().endswith((ext, ".so", ".dll"))]
                if len(libs) != 1:
                    raise AddonError("manifest", "no library in the archive of " + item["id"])
                want = libs[0]
            with z.open(want) as src, open(part, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
        os.replace(part, final)
    except zipfile.BadZipFile as e:
        _discard(part)
        raise AddonError("hash", str(e))
    except OSError as e:
        _discard(part)
        raise AddonError("write", str(e))


def _install(full=False):
    try:
        folder = l3.cores_dir()
        if not _writable(folder):
            raise AddonError("write", folder)
        manifest = load_manifest()
        # An "optional" core is fetched only when asked for.
        items = [c for c in manifest["cores"]
                 if (full or not c.get("optional")) and (not c.get("optional") or c["id"] == FULL_ID)
                 and not os.path.isfile(l3._lib(c["id"]))]
        need = sum(int(c.get("size") or 0) * 4 for c in items)      # archive plus the library it holds
        if need and shutil.disk_usage(folder).free < need:
            raise AddonError("space", folder)
        for item in items:
            archive = os.path.join(folder, item["id"] + ".download")
            try:
                _download(item, archive)
                _extract(item, archive, folder)
            finally:
                _discard(archive)
        _set(state="done", core="", error="", detail="")
    except AddonError as e:
        _set(state="cancelled" if e.code == "cancelled" else "error", core="",
             error="" if e.code == "cancelled" else e.code, detail=e.detail)
    except Exception as e:                      # a thread must never die silently
        _set(state="error", core="", error="unknown", detail=str(e))


def start(full=False):
    """Start the download (with `full`, the optional buildbot mamearcade); False when one is already running."""
    global _THREAD
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return False
        _CANCEL.clear()
        _STATE.update(state="downloading", core="", done=0, total=0, error="", detail="")
        _THREAD = threading.Thread(target=_install, args=(full,), daemon=True)
        _THREAD.start()
    return True


def cancel():
    _CANCEL.set()


def wait(timeout=30):
    """For tests: block until the running download ends."""
    t = _THREAD
    if t is not None:
        t.join(timeout)
