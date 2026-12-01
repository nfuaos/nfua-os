"""Widescreen / 4K fixes for older games, offered after an install (never fetched on its own):

1. Look (the user's click): ThirteenAG's WidescreenFixesPack release list on GitHub (one release per
   game) is read and matched against the game's name and program. Nothing is downloaded.
2. Download and add (a second click on a shown match): the asset is downloaded only when GitHub
   publishes its sha256 digest, checked against it, unpacked into the game program's folder;
   every file it replaces is backed up first (`.nfua-fix-backup/<time>/` in the game folder).
   An ASI loader DLL in it (dinput8.dll, d3d9.dll ...) gets its override in launch.sh
   (`WINEDLLOVERRIDES=<dll>=n,b`, a variable set before it still wins).
3. Remove: the backed-up files come back, the added ones go, launch.sh loses the override.

PCGamingWiki is only a link (a search page opened in the browser); it is never read here.
"""
import hashlib
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from nfua_common import config, paths

from .. import SHORT, VERSION, launch
from . import write

API = "https://api.github.com/repos/ThirteenAG/WidescreenFixesPack/releases"
RELEASES_PAGE = "https://github.com/ThirteenAG/WidescreenFixesPack/releases"
WIKI_SEARCH = "https://www.pcgamingwiki.com/w/index.php?search=%s"
TIMEOUT = 20
MAX_ZIP = 200 * 1024 * 1024
LOADER_DLLS = ("dinput8", "d3d9", "d3d8", "d3d11", "dxgi", "winmm", "dsound", "vorbisfile", "xlive", "version",
               "wininet", "binkw32", "msacm32", "msvfw32", "ddraw")
BACKUP = ".nfua-fix-backup"
STOP = {"the", "of", "a", "an", "and", "fix", "fixes", "widescreen", "edition", "goty", "game", "hd",
        "definitive", "remastered", "complete", "collection", "gold", "deluxe"}


class Error(Exception):
    pass


def api_base():
    if paths.in_test():
        b = os.environ.get("NFUA_GAMES_FIXES_API")
        if not b:
            raise Error("test harness without a stand-in release list: no network")
        return b.rstrip("/")
    return API


def wiki_url(name):
    return WIKI_SEARCH % urllib.parse.quote(name)


def _get(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "nfua-games/%s" % VERSION})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read(MAX_ZIP + 1)
    except urllib.error.HTTPError as e:
        raise Error("the server answered %d" % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise Error("no connection (%s)" % getattr(e, "reason", e))


def cache_file():
    return os.path.join(paths.cache_dir(SHORT), "fixes-releases.json")


def releases(max_pages=5, max_age=6 * 3600):
    """[{tag, name, page, assets: [{name, url, size, sha256}]}]; cached a few hours."""
    why = launch.gate()
    if why:
        raise launch.Refused(why)
    c = config.read(cache_file()) or {}
    if c.get("fetched", 0) > time.time() - max_age and isinstance(c.get("releases"), list) and not paths.in_test():
        return c["releases"]
    out = []
    for page in range(1, max_pages + 1):
        data = _get("%s?per_page=100&page=%d" % (api_base(), page))
        try:
            items = json.loads(data.decode("utf-8"))
        except ValueError:
            raise Error("the release list could not be read")
        if not isinstance(items, list):
            raise Error("the release list could not be read")
        for r in items:
            if not isinstance(r, dict):
                continue
            assets = []
            for a in r.get("assets") or []:
                if not isinstance(a, dict) or not str(a.get("name", "")).lower().endswith(".zip"):
                    continue
                dg = str(a.get("digest") or "")
                assets.append({"name": a.get("name"), "url": a.get("browser_download_url"), "size": a.get("size") or 0,
                               "sha256": dg[7:].lower() if dg.startswith("sha256:") else ""})
            out.append({"tag": r.get("tag_name") or "", "name": r.get("name") or r.get("tag_name") or "",
                        "page": r.get("html_url") or RELEASES_PAGE, "assets": assets})
        if len(items) < 100:
            break
    config.atomic_write(cache_file(), json.dumps({"fetched": int(time.time()), "releases": out}) + "\n")
    return out


def _words(text):
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return [w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in STOP]


def _initials(words):
    return "".join(w[0] for w in words if not w.isdigit()) + "".join(w for w in words if w.isdigit())


def match(name, exe=None, rels=None, limit=3):
    """The releases that fit the game, best first: [{score, release, asset}]."""
    want = _words(name)
    stem = os.path.splitext(os.path.basename(exe or ""))[0]
    if not want:
        return []
    out = []
    for r in rels or []:
        for a in r["assets"]:
            have = set(_words(r["name"]) + _words(r["tag"]) + _words(os.path.splitext(a["name"] or "")[0]))
            common = len(set(want) & have)
            score = common / max(1, len(set(want)))
            tag = (r["tag"] or "").lower()
            if tag and tag in (_initials(want), "".join(want), stem.lower()):
                score += 1.0
            if stem and stem.lower() in (a["name"] or "").lower().replace(".", ""):
                score += 0.5
            nums_w = {w for w in want if w.isdigit()}
            nums_h = {w for w in have if w.isdigit()}
            if nums_w != nums_h and (nums_w or nums_h):
                score -= 0.6                      # "Max Payne 2" is not "Max Payne 3"
            if score >= 0.75:
                out.append({"score": round(score, 3), "release": r["name"], "tag": r["tag"], "page": r["page"],
                            "asset": a})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


# ---------------------------------------------------------------------------- download / add
def download(asset):
    """The asset's bytes, checked against GitHub's published sha256 (no digest: refused)."""
    why = launch.gate()
    if why:
        raise launch.Refused(why)
    if not asset.get("sha256"):
        raise Error("GitHub publishes no checksum for %s: it is not downloaded (open the release page "
                    "instead)" % asset.get("name"))
    url = asset.get("url") or ""
    if paths.in_test():
        base = api_base()
        url = base + "/download/" + urllib.parse.quote(asset["name"])
    elif not url.startswith("https://github.com/ThirteenAG/WidescreenFixesPack/releases/download/"):
        raise Error("unexpected download address")
    data = _get(url, accept="application/octet-stream")
    if len(data) > MAX_ZIP:
        raise Error("the file is larger than %d MB" % (MAX_ZIP // 1024 // 1024))
    got = hashlib.sha256(data).hexdigest()
    if got != asset["sha256"]:
        raise Error("the checksum does not match (published %s, got %s): not added" % (asset["sha256"][:16], got[:16]))
    return data


def _safe_members(zf):
    out = []
    for info in zf.infolist():
        n = info.filename.replace("\\", "/")
        if info.is_dir():
            continue
        parts = [p for p in n.split("/") if p not in ("", ".")]
        if not parts or n.startswith("/") or ".." in parts or re.match(r"^[A-Za-z]:", n):
            raise Error("the archive has an unsafe path (%s): not added" % info.filename)
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise Error("the archive holds a link (%s): not added" % info.filename)
        out.append((info, "/".join(parts)))
    return out


def _strip_top(members, exe_name):
    """A zip that holds one folder around everything (or the game's own folder name): unpack its
    contents next to the program."""
    tops = {m[1].split("/", 1)[0] for m in members}
    if len(tops) == 1 and all("/" in m[1] for m in members):
        return [(i, n.split("/", 1)[1]) for i, n in members]
    return members


def _launcher_ok(rec):
    """launch.sh is written again after a fix: refuse before any file is changed when it could not
    be (a sandboxed game while bwrap is not installed)."""
    try:
        write.check_launcher(rec)
    except write.Failed as e:
        raise Error("%s; nothing was changed" % e)


def add(folder, data, name, exe=None):
    """Unpack a downloaded fix into the folder of the game's program (backups first); writes the
    record and launch.sh. Returns the fix entry."""
    why = launch.gate()
    if why:
        raise launch.Refused(why)
    rec = write.read_record(folder)
    if not rec or rec.get("state") != "done":
        raise Error("only games added by the Game Library get fixes here")
    exe = exe or rec.get("exe")
    if not exe or not os.path.isfile(exe):
        raise Error("the game's program is missing")
    _launcher_ok(rec)
    target = os.path.dirname(exe)
    import io
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Error("the download is not a zip archive")
    members = _strip_top(_safe_members(zf), os.path.basename(exe))
    if not members:
        raise Error("the archive is empty")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = os.path.join(folder, BACKUP, stamp)
    added, replaced = [], []
    for info, rel in members:
        dest = os.path.join(target, rel)
        real_t = os.path.realpath(target)
        if not (os.path.realpath(os.path.dirname(dest)) + os.sep).startswith(real_t + os.sep) and \
                os.path.realpath(os.path.dirname(dest)) != real_t:
            raise Error("unsafe path %s" % rel)
        if os.path.lexists(dest):
            b = os.path.join(backup, rel)
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(dest, b)
            replaced.append(rel)
        else:
            added.append(rel)
    for info, rel in members:
        dest = os.path.join(target, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with zf.open(info) as src, open(dest + ".nfua-part", "wb") as out:
            shutil.copyfileobj(src, out)
        os.replace(dest + ".nfua-part", dest)
    dlls = sorted({os.path.splitext(r)[0].lower() for r in added + replaced
                   if "/" not in r and r.lower().endswith(".dll") and os.path.splitext(r)[0].lower() in LOADER_DLLS})
    entry = {"name": name, "time": stamp, "target": target, "added": added, "replaced": replaced,
             "backup": backup if replaced else "", "dlls": dlls}
    fixes = list(rec.get("fixes") or []) + [entry]
    rec = write.write_record(folder, dict(rec, fixes=fixes))
    write.rewrite_launcher(rec)
    return entry


def remove(folder):
    """Undo the fixes (newest first): replaced files back, added files gone, overrides gone."""
    why = launch.gate()
    if why:
        raise launch.Refused(why)
    rec = write.read_record(folder)
    if not rec or not rec.get("fixes"):
        raise Error("no fix was added here by the Game Library")
    _launcher_ok(rec)
    n = len(rec["fixes"])
    for fx in reversed(rec["fixes"]):
        t = fx["target"]
        for rel in fx.get("added") or []:
            p = os.path.join(t, rel)
            if os.path.isfile(p) and (os.path.realpath(p) + os.sep).startswith(os.path.realpath(t) + os.sep):
                os.remove(p)
        for rel in fx.get("replaced") or []:
            b = os.path.join(fx["backup"], rel)
            if os.path.isfile(b):
                shutil.copy2(b, os.path.join(t, rel))
        if fx.get("backup") and os.path.isdir(fx["backup"]):
            shutil.rmtree(fx["backup"], ignore_errors=True)
    bdir = os.path.join(folder, BACKUP)
    if os.path.isdir(bdir) and not os.listdir(bdir):
        os.rmdir(bdir)
    rec = write.write_record(folder, dict(rec, fixes=[]))
    write.rewrite_launcher(rec)
    return {"removed": n}
