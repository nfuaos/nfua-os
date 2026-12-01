"""The public pointer-theme catalogue for Mouse Properties > Pointers > "Get more pointers…" (brief
settings-pointer-themes-add.md, M2). No Qt; standard library only.

The KDE store's OCS API (api.kde-look.org, category 107 "X11 Mouse Theme", checked 2026-11-20): a page of themes
by search text and sort (down = most downloaded, high = best rated, new = newest, alpha = by name; page from 0,
PAGE_SIZE per page), one theme by id (fresh download links: they carry a 48 h token, so they are never kept),
previews, and the file itself. Only on the user's click, https only, a generic User-Agent, nothing personal sent,
no account, no background requests; previews cached in ~/.cache/nfua/settings/pointer-store.

$NFUA_SETTINGS_POINTER_STORE replaces the API address (tests: a stand-in server on 127.0.0.1, plain http allowed
for 127.0.0.1 only).

    page(search="", sort="down", number=0) -> (items, total)       items: [Item]
    fresh(item_id) -> Item                                         with links valid now
    preview(url) -> local path of the picture (cached) or None
    download(item, fileno, folder, progress=None) -> path          size cap, md5 checked when given
"""
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import store

API = "https://api.kde-look.org/ocs/v1"
CATEGORY = 107
PAGE_SIZE = 20
SORTS = (("down", "Most downloaded"), ("high", "Best rated"), ("new", "Newest"), ("alpha", "Name"))
USER_AGENT = "NFUA-Settings/1.0"             # generic: no user, host or system names
TIMEOUT = 15
MAX_PREVIEW = 4 * 1024 * 1024
MAX_DOWNLOAD = 50 * 1024 * 1024
LICENCES = {"cc0": "CC0", "cc-by": "CC BY", "cc-by-sa": "CC BY-SA", "cc-by-nd": "CC BY-ND", "cc-by-nc": "CC BY-NC",
            "cc-by-nc-sa": "CC BY-NC-SA", "cc-by-nc-nd": "CC BY-NC-ND", "gplv2": "GPL 2", "gplv3": "GPL 3",
            "gpl": "GPL", "lgplv2": "LGPL 2", "lgplv3": "LGPL 3", "lgpl": "LGPL", "mit-license": "MIT", "mit": "MIT",
            "bsd": "BSD", "apache": "Apache", "agplv3": "AGPL 3", "artistic": "Artistic", "public-domain": "Public domain"}


class StoreError(Exception):
    """One plain sentence for the dialog."""


class Item:
    def __init__(self, d):
        self.id = str(d.get("id") or "")
        self.name = str(d.get("name") or "").strip() or "(no name)"
        self.author = str(d.get("personid") or "").strip()
        self.changed = str(d.get("changed") or "")[:10]
        try:
            self.downloads = int(d.get("downloads") or 0)
        except (TypeError, ValueError):
            self.downloads = 0
        self.summary = str(d.get("summary") or "").strip()
        self.preview = str(d.get("smallpreviewpic1") or d.get("previewpic1") or "")
        self.page = str(d.get("detailpage") or "")
        tags = d.get("tags") or ""
        tags = tags if isinstance(tags, list) else [t.strip() for t in str(tags).split(",")]
        lic = [LICENCES[t.lower()] for t in tags if t and t.lower() in LICENCES]
        self.licence = lic[0] if lic else None              # None: "Licence: not stated"
        self.files = []
        for n in range(1, 20):
            link = d.get("downloadlink%d" % n)
            if not link:
                continue
            try:
                kb = int(float(d.get("downloadsize%d" % n) or 0))
            except (TypeError, ValueError):
                kb = 0
            self.files.append({"n": n, "name": str(d.get("downloadname%d" % n) or "file%d" % n), "kb": kb,
                               "link": str(link), "md5": str(d.get("downloadmd5sum%d" % n) or "")})

    def size_text(self, fileno=None):
        f = self.file(fileno)
        if not f or not f["kb"]:
            return "size not stated"
        return "%d KB" % f["kb"] if f["kb"] < 1024 else "%.1f MB" % (f["kb"] / 1024.0)

    def file(self, fileno=None):
        """The chosen file, else the first that looks like a theme archive, else the first."""
        if fileno is not None:
            return next((f for f in self.files if f["n"] == fileno), None)
        for f in self.files:
            if f["name"].lower().endswith((".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tar", ".zip")):
                return f
        return self.files[0] if self.files else None


def base():
    return (os.environ.get("NFUA_SETTINGS_POINTER_STORE") or API).rstrip("/")


def _allowed(url):
    u = urllib.parse.urlparse(url)
    if u.scheme == "https" and u.hostname:
        return True
    return u.scheme == "http" and u.hostname == "127.0.0.1" and bool(os.environ.get("NFUA_SETTINGS_POINTER_STORE"))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed (https) address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise StoreError("the store sent the download to an address that is not secure")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def _get(url, limit, progress=None):
    if not _allowed(url):
        raise StoreError("only secure (https) addresses are used")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            if not _allowed(r.geturl()):
                raise StoreError("the store sent the download to an address that is not secure")
            size = int(r.headers.get("Content-Length") or 0)
            if size and size > limit:
                raise StoreError("the file is too big (%d MB)" % (size // 1048576))
            out, got = [], 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                got += len(chunk)
                if got > limit:
                    raise StoreError("the file is too big (more than %d MB)" % (limit // 1048576))
                out.append(chunk)
                if progress:
                    progress(got, size)
            return b"".join(out)
    except urllib.error.HTTPError as e:
        raise StoreError("the store answered %s" % e.code)
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise StoreError("the store cannot be reached (%s)" % reason)


def _json(url):
    data = _get(url, 8 * 1024 * 1024)
    try:
        d = json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        raise StoreError("the store's answer could not be read")
    if not isinstance(d, dict) or str(d.get("status", "ok")) != "ok":
        raise StoreError("the store refused the request (%s)" % (d.get("message") if isinstance(d, dict) else "?"))
    return d


def page(search="", sort="down", number=0):
    """(items, total) of one page of the catalogue."""
    q = {"categories": CATEGORY, "format": "json", "pagesize": PAGE_SIZE, "page": int(number),
         "sortmode": sort if sort in dict(SORTS) else "down"}
    if search.strip():
        q["search"] = search.strip()
    d = _json("%s/content/data?%s" % (base(), urllib.parse.urlencode(q)))
    items = [Item(x) for x in (d.get("data") or []) if isinstance(x, dict)]
    try:
        total = int(d.get("totalitems") or len(items))
    except (TypeError, ValueError):
        total = len(items)
    return items, total


def fresh(item_id):
    """The theme again, with download links valid now (they expire)."""
    if not str(item_id).isdigit():
        raise StoreError("not a store item")
    d = _json("%s/content/data/%s?format=json" % (base(), item_id))
    data = d.get("data") or []
    data = data[0] if isinstance(data, list) and data else data
    if not isinstance(data, dict):
        raise StoreError("the store has no such item any more")
    return Item(data)


def cache_dir():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or store.home(".cache"), "nfua", "settings", "pointer-store")


def preview(url):
    """The preview picture as a local file (cached by address); None when there is none or it fails."""
    if not url or not _allowed(url):
        return None
    d = cache_dir()
    path = os.path.join(d, hashlib.sha1(url.encode("utf-8")).hexdigest())
    if os.path.isfile(path):
        return path
    try:
        data = _get(url, MAX_PREVIEW)
    except StoreError:
        return None
    os.makedirs(d, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return path


def download(item, fileno, folder, progress=None):
    """Fetch the theme file (fresh link) into FOLDER; returns its path. md5 checked when the store gives one."""
    item = fresh(item.id)
    f = item.file(fileno)
    if not f:
        raise StoreError("this item has no file to download")
    data = _get(f["link"], MAX_DOWNLOAD, progress)
    if f["md5"] and hashlib.md5(data).hexdigest() != f["md5"].lower():
        raise StoreError("the downloaded file does not match the store's checksum")
    name = os.path.basename(f["name"]) or "theme"
    name = "".join(c if c.isalnum() or c in "._-+" else "_" for c in name)[:120]
    path = os.path.join(folder, name)
    with open(path, "wb") as out:
        out.write(data)
    return path
