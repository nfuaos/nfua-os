"""Runtime 48x48 application icon resolver and procedural NFUA category glyph fallback.

Resolution order (pure runtime, zero third-party logos in git/ISO):
1. Local installed icon theme / .desktop / APT AppStream (/var/cache/swcatalog/icons,
   /var/lib/swcatalog/icons, /var/lib/app-info/icons) + local Flathub AppStream
2. Disk cache under ~/.cache/nfua/install/icons/ (<safe_id>.png and <safe_key>_<size>.png)
3. Asynchronous background fetch strictly from Flathub's official AppStream API / CDN
   when the interactive window is open and online (gated off in tests/offscreen/offline/automation)
4. Crisp procedural QPainter NFUA category glyph fallback (Gamepad, Video/Audio, Graphics, Internet, Tools)
"""

import glob
import json
import os
import re
import ssl
import threading
import urllib.error
import urllib.request
from urllib.parse import urlparse

from nfua_common import automation
from nfua_install import aptread, gate

ICON_SIZE = 48
MAX_ICON_BYTES = 262144       # 256 KiB cap for fetched PNG icons
MAX_API_BYTES = 524288        # 512 KiB cap for AppStream JSON response
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
FLATHUB_API_PREFIX = "https://flathub.org/"
FLATHUB_DL_PREFIX = "https://dl.flathub.org/"
FLATHUB_API_BASE = "https://flathub.org/api/v2/appstream/"
FETCH_TIMEOUT = 10
UA = "nfua-install"
_SAFE_KEY = re.compile(r"[^A-Za-z0-9._-]+")
_APPID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+){2,}$")
_THEME_EXTS = (".png", ".svg", ".xpm")
_THEME_SIZES = ("48x48", "64x64", "128x128", "96x96", "32x32", "scalable", "256x256")
_SWCATALOG_ROOTS = ("/var/cache/swcatalog/icons", "/var/lib/swcatalog/icons", "/var/lib/app-info/icons")
_MEM_FALLBACK = {}
_NEG_LOCK = threading.Lock()
_NEG_CACHE = set()

_ARCHIVE_TO_FLATHUB = {
    "steam-installer": "com.valvesoftware.Steam",
    "steam": "com.valvesoftware.Steam",
    "lutris": "net.lutris.Lutris",
    "goverlay": "io.github.benjamimgois.goverlay",
    "obs-studio": "com.obsproject.Studio",
    "obs": "com.obsproject.Studio",
    "kdenlive": "org.kde.kdenlive",
    "shotcut": "org.shotcut.Shotcut",
    "handbrake": "fr.handbrake.ghb",
    "vlc": "org.videolan.VLC",
    "mpv": "io.mpv.Mpv",
    "audacity": "org.audacityteam.Audacity",
    "gimp": "org.gimp.GIMP",
    "inkscape": "org.inkscape.Inkscape",
    "krita": "org.kde.krita",
    "blender": "org.blender.Blender",
    "darktable": "org.darktable.Darktable",
    "rawtherapee": "com.rawtherapee.RawTherapee",
    "flameshot": "org.flameshot.Flameshot",
    "libreoffice": "org.libreoffice.LibreOffice",
    "keepassxc": "org.keepassxc.KeePassXC",
    "qbittorrent": "org.qbittorrent.qBittorrent",
    "transmission-gtk": "com.transmissionbt.Transmission",
    "filezilla": "org.filezillaproject.Filezilla",
    "remmina": "org.remmina.Remmina",
    "gparted": "org.gparted.GParted",
    "wireshark": "org.wireshark.Wireshark",
    "gnome-disk-utility": "org.gnome.DiskUtility",
    "gnome-boxes": "org.gnome.Boxes",
    "thunderbird": "org.mozilla.Thunderbird",
    "firefox": "org.mozilla.firefox",
    "chromium": "org.chromium.Chromium",
    "ungoogled-chromium": "io.github.ungoogled_software.ungoogled_chromium",
    "brave": "com.brave.Browser",
    "discord": "com.discordapp.Discord",
    "google-chrome-stable": "com.google.Chrome",
    "chrome": "com.google.Chrome",
    "code": "com.visualstudio.code",
    "vscode": "com.visualstudio.code",
    "zoom": "us.zoom.Zoom",
    "parsec": "com.parsecgaming.parsec",
    "moonlight": "com.moonlight_stream.Moonlight",
    "sunshine": "dev.lizardbyte.app.Sunshine",
    "piper": "org.freedesktop.Piper",
    "openrgb": "org.openrgb.OpenRGB",
    "protontricks": "com.github.Matoking.protontricks",
    "mumble": "info.mumble.Mumble",
}


class IconFetchError(Exception):
    """Raised when an icon API/CDN response fails strict origin, size, or format checks."""


def _is_valid_flathub_id(appid):
    return isinstance(appid, str) and len(appid) < 256 and bool(_APPID.match(appid))


def _catalog_flathub_map():
    merged = dict(_ARCHIVE_TO_FLATHUB)
    try:
        from nfua_install import catalog
        meta = (catalog.raw() or {}).get("meta") or {}
        for pkg, info in meta.items():
            if isinstance(info, dict) and _is_valid_flathub_id(info.get("flathub")):
                merged[pkg] = info["flathub"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return merged


def flathub_id_for(pkg_name=None, app_id=None, icon_hint=None, flathub_id=None):
    """Return the official Flathub AppStream ID for a card/app spec, or None if unmapped."""
    for direct in (flathub_id, app_id):
        if _is_valid_flathub_id(direct):
            return direct
    mapping = _catalog_flathub_map()
    for cand in (pkg_name, icon_hint):
        if cand and cand in mapping and _is_valid_flathub_id(mapping[cand]):
            return mapping[cand]
    return None


def online_fetch_allowed(env=None):
    """True only when running interactively with network fetching permitted.
    NEVER runs network fetches in tests, offscreen mode, offline mode, or automation sessions."""
    e = os.environ if env is None else env
    if (e.get("NFUA_HARNESS") or e.get("NFUA_TEST_NO_ROOT")
            or e.get("TEST_HARNESS") or e.get("PYTEST_CURRENT_TEST")
            or e.get("NFUA_SHELL_INSIDE_TEST")):
        return False
    if e.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    if str(e.get("NFUA_INSTALL_OFFLINE", "")).strip().lower() in ("1", "true", "yes"):
        return False
    if automation.in_environ(e) or gate.refusal(e):
        return False
    return True


def is_negative_cached(flathub_id):
    with _NEG_LOCK:
        return flathub_id in _NEG_CACHE


def mark_negative_cached(flathub_id):
    if flathub_id:
        with _NEG_LOCK:
            _NEG_CACHE.add(flathub_id)


def clear_negative_cache():
    with _NEG_LOCK:
        _NEG_CACHE.clear()


def cache_dir():
    """Return ~/.cache/nfua/install/icons (respecting XDG_CACHE_HOME / HOME)."""
    try:
        from nfua_common import paths
        d = paths.cache_dir("install", "icons")
    except Exception:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        d = os.path.join(base, "nfua", "install", "icons")
    return d


def _safe_name(key):
    s = _SAFE_KEY.sub("_", (key or "app").strip()).strip("._-")
    return (s or "app")[:96]


def _desktop_dirs(root_prefix=None, home=None):
    r = aptread.root() if root_prefix is None else root_prefix
    h = os.path.expanduser("~") if home is None else home
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.join(h, ".local", "share")
    dirs = [
        os.path.join(xdg_data, "applications"),
        os.path.join(xdg_data, "flatpak", "exports", "share", "applications"),
        r + "/usr/local/share/applications",
        r + "/usr/share/applications",
        r + "/var/lib/flatpak/exports/share/applications",
    ]
    return [d for d in dirs if d and os.path.isdir(d)]


def _theme_dirs(root_prefix=None, home=None):
    r = aptread.root() if root_prefix is None else root_prefix
    h = os.path.expanduser("~") if home is None else home
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.join(h, ".local", "share")
    dirs = [
        os.path.join(xdg_data, "icons", "hicolor"),
        os.path.join(xdg_data, "flatpak", "exports", "share", "icons", "hicolor"),
        r + "/usr/local/share/icons/hicolor",
        r + "/usr/share/icons/hicolor",
        r + "/var/lib/flatpak/exports/share/icons/hicolor",
        r + "/usr/share/pixmaps",
    ]
    return [d for d in dirs if d and os.path.isdir(d)]


def _desktop_icon_name(candidates, desktop_dirs):
    """Inspect local .desktop files matching any candidate name/id and return its Icon= value."""
    wanted = [c.lower() for c in candidates if c]
    if not wanted:
        return None
    for d in desktop_dirs:
        for cand in wanted:
            for stem in (cand, cand.replace("-", "_")):
                p = os.path.join(d, stem + ".desktop")
                if os.path.isfile(p):
                    ic = _parse_desktop_icon(p)
                    if ic:
                        return ic
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for fname in entries:
            if not fname.endswith(".desktop"):
                continue
            low = fname[:-8].lower()
            if any(low == w or low.endswith("." + w) for w in wanted):
                ic = _parse_desktop_icon(os.path.join(d, fname))
                if ic:
                    return ic
    return None


def _parse_desktop_icon(path):
    in_entry = False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    in_entry = (line == "[Desktop Entry]")
                    continue
                if in_entry and line.startswith("Icon="):
                    val = line[5:].strip()
                    if val:
                        return val
    except OSError:
        return None
    return None


def _find_in_themes(icon_names, theme_dirs):
    """Find an icon file in hicolor/pixmap theme folders (preferring 48x48 / 64x64 / scalable)."""
    for name in icon_names:
        if not name:
            continue
        if os.path.isabs(name) and os.path.isfile(name):
            return name
        for base in theme_dirs:
            if os.path.basename(base) == "pixmaps":
                for ext in _THEME_EXTS:
                    p = os.path.join(base, name + ext if not name.endswith(_THEME_EXTS) else name)
                    if os.path.isfile(p):
                        return p
                continue
            for sz in _THEME_SIZES:
                sub = os.path.join(base, sz, "apps")
                if not os.path.isdir(sub):
                    continue
                for ext in _THEME_EXTS:
                    p = os.path.join(sub, name + ext if not name.endswith(_THEME_EXTS) else name)
                    if os.path.isfile(p):
                        return p
    return None


def _find_in_swcatalog(candidates, sw_dirs=None, flatpak_dirs=None, root_prefix=None, home=None):
    """Search Ubuntu swcatalog/app-info icon caches and Flatpak AppStream icon caches."""
    r = aptread.root() if root_prefix is None else root_prefix
    h = os.path.expanduser("~") if home is None else home
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.join(h, ".local", "share")
    roots = list(sw_dirs) if sw_dirs is not None else [r + d for d in _SWCATALOG_ROOTS]
    roots = [d for d in roots if d and os.path.isdir(d)]
    cand_low = [c.lower() for c in candidates if c]
    if not cand_low:
        return None

    # Ubuntu /var/cache/swcatalog/icons/<origin>/<size>/<pkg>_<desktop>.png
    for base in roots:
        try:
            origins = sorted(os.listdir(base))
        except OSError:
            continue
        for origin in origins:
            odir = os.path.join(base, origin)
            if not os.path.isdir(odir):
                continue
            for sz in ("48x48", "64x64", "128x128", "64x64@2"):
                sdir = os.path.join(odir, sz)
                if not os.path.isdir(sdir):
                    continue
                for c in cand_low:
                    for pat in (c + ".png", c + "_*.png", "*_" + c + ".png", "*." + c + ".png"):
                        hits = sorted(glob.glob(os.path.join(sdir, pat)))
                        if hits and os.path.isfile(hits[0]):
                            return hits[0]

    # Flatpak AppStream icon caches (~/.local/share/flatpak/appstream/*/x86_64/active/icons/<size>/<appid>.png)
    fp_bases = list(flatpak_dirs) if flatpak_dirs is not None else [
        os.path.join(xdg_data, "flatpak", "appstream"),
        r + "/var/lib/flatpak/appstream",
    ]
    for fb in fp_bases:
        if not fb or not os.path.isdir(fb):
            continue
        for sz in ("128x128", "64x64", "48x48"):
            for c in candidates:
                if not c:
                    continue
                hits = sorted(glob.glob(os.path.join(fb, "*", "*", "active", "icons", sz, c + ".png")))
                if hits and os.path.isfile(hits[0]):
                    return hits[0]
    return None


def _store_cache(src_path, cache_path, size=ICON_SIZE):
    """Store a normalized 48x48 PNG copy into cache_path (atomic write)."""
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    tmp = "%s.%d.tmp" % (cache_path, os.getpid())
    try:
        try:
            from PyQt6.QtCore import Qt
            from PyQt6.QtGui import QImage
            from PyQt6.QtWidgets import QApplication
            if src_path.lower().endswith(".svg") and QApplication.instance() is not None:
                from PyQt6.QtGui import QIcon
                pm = QIcon(src_path).pixmap(size, size)
                if not pm.isNull() and pm.save(tmp, "PNG"):
                    os.replace(tmp, cache_path)
                    return cache_path
            img = QImage(src_path)
            if not img.isNull():
                if img.width() != size or img.height() != size:
                    img = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                if img.save(tmp, "PNG"):
                    os.replace(tmp, cache_path)
                    return cache_path
        except Exception:
            pass
        if src_path.lower().endswith(".png"):
            with open(src_path, "rb") as fin:
                data = fin.read()
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                with open(tmp, "wb") as fout:
                    fout.write(data)
                os.replace(tmp, cache_path)
                return cache_path
    except OSError:
        pass
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
    return src_path if os.path.isfile(src_path) else None


def _cache_candidates(keys, cdir, size):
    """Return first existing non-empty cached PNG matching <safe_key>_<size>.png or <safe_id>.png."""
    if not cdir or not os.path.isdir(cdir):
        return None
    for k in keys:
        if not k:
            continue
        safe = _safe_name(k)
        for fname in ("%s_%d.png" % (safe, size), "%s.png" % safe):
            p = os.path.join(cdir, fname)
            if os.path.isfile(p) and os.path.getsize(p) > 0:
                return p
    return None


def resolve_path(pkg_name=None, app_id=None, icon_hint=None, appstream_icon=None, flathub_id=None,
                 desktop_dirs=None, theme_dirs=None, sw_dirs=None, flatpak_dirs=None,
                 root_prefix=None, home=None, use_cache=True, size=ICON_SIZE):
    """Resolve a runtime icon file path, caching local hits and reading ~/.cache/nfua/install/icons/.
    Returns a file path or None (never ships or bundles third-party icons)."""
    mapped_fid = flathub_id_for(pkg_name=pkg_name, app_id=app_id, icon_hint=icon_hint, flathub_id=flathub_id)
    key = app_id or pkg_name or icon_hint or mapped_fid
    if not key:
        return None
    cdir = cache_dir()
    cf = os.path.join(cdir, "%s_%d.png" % (_safe_name(key), size))

    candidates = []
    for c in (app_id, pkg_name, icon_hint, mapped_fid):
        if c and c not in candidates:
            candidates.append(c)
        if c and c.endswith("-installer"):
            stem = c[:-len("-installer")]
            if stem and stem not in candidates:
                candidates.append(stem)

    src = None
    if appstream_icon and os.path.isfile(appstream_icon):
        src = appstream_icon

    if src is None:
        ddirs = desktop_dirs if desktop_dirs is not None else _desktop_dirs(root_prefix, home)
        tdirs = theme_dirs if theme_dirs is not None else _theme_dirs(root_prefix, home)
        desk_ic = _desktop_icon_name(candidates, ddirs)
        icon_names = ([desk_ic] if desk_ic else []) + candidates
        src = _find_in_themes(icon_names, tdirs)

    if src is None:
        src = _find_in_swcatalog(candidates, sw_dirs=sw_dirs, flatpak_dirs=flatpak_dirs,
                                 root_prefix=root_prefix, home=home)

    if src and os.path.isfile(src):
        if use_cache:
            try:
                if (os.path.isfile(cf) and os.path.getsize(cf) > 0
                        and os.path.getmtime(cf) >= os.path.getmtime(src)):
                    return cf
            except OSError:
                pass
            return _store_cache(src, cf, size=size) or src
        return src

    if use_cache:
        hit = _cache_candidates((app_id, pkg_name, icon_hint, mapped_fid), cdir, size)
        if hit:
            return hit
    return None


def _validate_url(url, allowed_prefix, expected_host):
    if not isinstance(url, str) or not url.startswith(allowed_prefix):
        raise IconFetchError("URL outside allowlist: %r" % (url,))
    pu = urlparse(url)
    if pu.scheme != "https" or pu.hostname != expected_host or pu.port is not None:
        raise IconFetchError("URL host/scheme rejected: %r" % (url,))
    return url


class _StrictPrefixRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject any HTTP redirect that leaves the strict https:// allowlist prefix."""

    def __init__(self, allowed_prefix, expected_host):
        super().__init__()
        self.allowed_prefix = allowed_prefix
        self.expected_host = expected_host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl, self.allowed_prefix, self.expected_host)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener(allowed_prefix, expected_host):
    ctx = ssl.create_default_context()
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _StrictPrefixRedirectHandler(allowed_prefix, expected_host),
    )


def _read_capped(resp, limit):
    cl = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
    if cl is not None:
        try:
            if int(str(cl).strip()) > limit:
                raise IconFetchError("response exceeds %d byte limit" % limit)
        except ValueError:
            pass
    chunks = []
    total = 0
    while True:
        chunk = resp.read(32768)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise IconFetchError("response exceeds %d byte limit" % limit)
        chunks.append(chunk)
    return b"".join(chunks)


def _extract_flathub_icon_url(payload):
    """Extract a strict https://dl.flathub.org/ PNG icon URL from Flathub AppStream JSON."""
    if not isinstance(payload, dict):
        return None
    direct = payload.get("icon")
    if isinstance(direct, str) and direct.startswith(FLATHUB_DL_PREFIX):
        try:
            _validate_url(direct, FLATHUB_DL_PREFIX, "dl.flathub.org")
            return direct
        except IconFetchError:
            pass
    icons = payload.get("icons")
    if isinstance(icons, list):
        ranked = []
        for entry in icons:
            if not isinstance(entry, dict):
                continue
            url = entry.get("url")
            if not isinstance(url, str) or not url.startswith(FLATHUB_DL_PREFIX):
                continue
            try:
                _validate_url(url, FLATHUB_DL_PREFIX, "dl.flathub.org")
            except IconFetchError:
                continue
            is_png = url.lower().endswith(".png")
            try:
                h = int(entry.get("height") or entry.get("width") or 0)
            except (TypeError, ValueError):
                h = 0
            ranked.append((1 if is_png else 0, 1 if h == 128 else 0, h, url))
        if ranked:
            ranked.sort(reverse=True)
            return ranked[0][3]
    return None


def fetch_flathub_icon(flathub_id, cache_root=None, opener_factory=None, check_gate=True, timeout=FETCH_TIMEOUT):
    """Fetch an official PNG icon from Flathub AppStream API + CDN into ~/.cache/nfua/install/icons/<id>.png.
    Strictly gated off in tests, offscreen mode, offline mode, and automation/agent sessions.
    Returns cached path on success or None on gate/failure (negative-cached in memory)."""
    if check_gate and not online_fetch_allowed():
        return None
    if not _is_valid_flathub_id(flathub_id):
        return None
    cdir = cache_root or cache_dir()
    dest = os.path.join(cdir, "%s.png" % _safe_name(flathub_id))
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        return dest
    if is_negative_cached(flathub_id):
        return None

    mk_opener = opener_factory or _build_opener
    api_url = _validate_url(FLATHUB_API_BASE + flathub_id, FLATHUB_API_PREFIX, "flathub.org")
    tmp = "%s.%d.%d.tmp" % (dest, os.getpid(), threading.get_ident())
    try:
        api_opener = mk_opener(FLATHUB_API_PREFIX, "flathub.org")
        req = urllib.request.Request(api_url, headers={"User-Agent": UA, "Accept": "application/json"})
        with api_opener.open(req, timeout=timeout) as resp:
            raw_json = _read_capped(resp, MAX_API_BYTES)
        payload = json.loads(raw_json.decode("utf-8"))
        icon_url = _extract_flathub_icon_url(payload)
        if not icon_url:
            raise IconFetchError("no dl.flathub.org icon URL in AppStream response")
        _validate_url(icon_url, FLATHUB_DL_PREFIX, "dl.flathub.org")

        dl_opener = mk_opener(FLATHUB_DL_PREFIX, "dl.flathub.org")
        ireq = urllib.request.Request(icon_url, headers={"User-Agent": UA})
        with dl_opener.open(ireq, timeout=timeout) as resp:
            png_bytes = _read_capped(resp, MAX_ICON_BYTES)
        if len(png_bytes) < 8 or png_bytes[:8] != PNG_MAGIC:
            raise IconFetchError("response is not a PNG (missing magic bytes)")

        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QImageReader
        buf = QBuffer()
        buf.setData(png_bytes)
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buf, b"png")
        reader.setDecideFormatFromContent(False)
        img = reader.read()
        if img.isNull() or img.width() <= 0 or img.height() <= 0:
            raise IconFetchError("QImageReader failed to decode PNG")

        os.makedirs(cdir, mode=0o700, exist_ok=True)
        if not img.save(tmp, "PNG"):
            raise IconFetchError("failed to write PNG cache")
        os.replace(tmp, dest)
        return dest
    except (IconFetchError, urllib.error.URLError, ValueError, OSError, UnicodeDecodeError):
        mark_negative_cached(flathub_id)
        return None
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def category_key(category_id):
    c = (category_id or "").lower()
    if c in ("games", "gaming", "launchers", "mods", "performance", "devices", "voice"):
        return "games"
    if c in ("video", "audio", "recording", "media"):
        return "video"
    if c in ("graphics", "photos", "design"):
        return "graphics"
    if c in ("internet", "web", "network"):
        return "internet"
    if c in ("office", "fonts", "curated", "recommended"):
        return "office"
    return "tools"


def fallback_pixmap(category="tools", size=ICON_SIZE, dark=True, ratio=1.0):
    """Crisp procedural QPainter NFUA category glyph (48x48 by default) for CLI tools or offline apps."""
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

    cat = category_key(category)
    key = (cat, size, bool(dark), round(float(ratio or 1.0), 2))
    cached = _MEM_FALLBACK.get(key)
    if cached is not None and not cached.isNull():
        return QPixmap(cached)

    palettes = {
        "games":    ("#4f46e5", "#7c3aed"),
        "video":    ("#dc2626", "#ea580c"),
        "graphics": ("#0891b2", "#2563eb"),
        "internet": ("#0284c7", "#0d9488"),
        "office":   ("#2563eb", "#4f46e5"),
        "tools":    ("#475569", "#334155") if dark else ("#64748b", "#475569"),
    }
    c1, c2 = palettes.get(cat, palettes["tools"])
    px = max(1, int(round(size * (ratio or 1.0))))
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(ratio or 1.0)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pad = 2.0
    box = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)
    grad = QLinearGradient(box.topLeft(), box.bottomRight())
    grad.setColorAt(0.0, QColor(c1))
    grad.setColorAt(1.0, QColor(c2))
    p.setPen(QPen(QColor(255, 255, 255, 45), 1.0))
    p.setBrush(grad)
    r = size * 0.22
    p.drawRoundedRect(box, r, r)

    fg = QColor(255, 255, 255, 235)
    pen = QPen(fg, max(1.6, size * 0.045), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx, cy = size * 0.5, size * 0.5

    if cat == "games":
        # Clean gamepad silhouette + D-pad + action dots
        body = QRectF(size * 0.21, size * 0.34, size * 0.58, size * 0.32)
        p.drawRoundedRect(body, size * 0.14, size * 0.14)
        p.drawLine(QPointF(size * 0.32, cy), QPointF(size * 0.42, cy))
        p.drawLine(QPointF(size * 0.37, cy - size * 0.05), QPointF(size * 0.37, cy + size * 0.05))
        p.setBrush(fg)
        p.drawEllipse(QPointF(size * 0.62, cy - size * 0.035), size * 0.025, size * 0.025)
        p.drawEllipse(QPointF(size * 0.67, cy + size * 0.035), size * 0.025, size * 0.025)
    elif cat == "video":
        # Media frame + crisp play triangle
        p.drawRoundedRect(QRectF(size * 0.22, size * 0.27, size * 0.56, size * 0.46), size * 0.08, size * 0.08)
        tri = QPainterPath()
        tri.moveTo(size * 0.43, size * 0.38)
        tri.lineTo(size * 0.63, cy)
        tri.lineTo(size * 0.43, size * 0.62)
        tri.closeSubpath()
        p.setBrush(fg)
        p.drawPath(tri)
    elif cat == "graphics":
        # Overlapping vector diamond + circle
        p.drawEllipse(QPointF(size * 0.40, size * 0.44), size * 0.16, size * 0.16)
        p.drawRoundedRect(QRectF(size * 0.42, size * 0.42, size * 0.30, size * 0.30), size * 0.06, size * 0.06)
    elif cat == "internet":
        # Globe circle + equator + meridian
        rad = size * 0.24
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.drawEllipse(QPointF(cx, cy), rad * 0.48, rad)
        p.drawLine(QPointF(cx - rad, cy), QPointF(cx + rad, cy))
    elif cat == "office":
        # Crisp document page with lines
        p.drawRoundedRect(QRectF(size * 0.27, size * 0.21, size * 0.46, size * 0.58), size * 0.06, size * 0.06)
        for y in (0.37, 0.49, 0.61):
            p.drawLine(QPointF(size * 0.36, size * y), QPointF(size * 0.64, size * y))
    else:
        # Tools: crisp terminal prompt ">_"
        p.drawRoundedRect(QRectF(size * 0.21, size * 0.25, size * 0.58, size * 0.50), size * 0.08, size * 0.08)
        p.drawLine(QPointF(size * 0.33, size * 0.41), QPointF(size * 0.44, cy))
        p.drawLine(QPointF(size * 0.44, cy), QPointF(size * 0.33, size * 0.59))
        p.drawLine(QPointF(size * 0.49, size * 0.59), QPointF(size * 0.65, size * 0.59))

    p.end()
    if len(_MEM_FALLBACK) > 64:
        _MEM_FALLBACK.clear()
    _MEM_FALLBACK[key] = pm
    return QPixmap(pm)


def pixmap(pkg_name=None, app_id=None, icon_hint=None, appstream_icon=None, flathub_id=None,
           category="tools", size=ICON_SIZE, dark=True, ratio=1.0, **kw):
    """Return a crisp 48x48 QPixmap for the app: real cached runtime icon if found, else procedural glyph."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QIcon, QPixmap

    path = resolve_path(pkg_name=pkg_name, app_id=app_id, icon_hint=icon_hint,
                        appstream_icon=appstream_icon, flathub_id=flathub_id, size=size, **kw)
    if path and os.path.isfile(path):
        pm = QPixmap(path)
        if not pm.isNull():
            target = max(1, int(round(size * (ratio or 1.0))))
            if pm.width() != target or pm.height() != target:
                pm = pm.scaled(target, target, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(ratio or 1.0)
            return pm

    # Try active Qt icon theme before falling back to procedural glyph
    for cand in (app_id, pkg_name, icon_hint):
        if cand and QIcon.hasThemeIcon(cand):
            ic = QIcon.fromTheme(cand)
            pm = ic.pixmap(size, size)
            if not pm.isNull():
                return pm

    return fallback_pixmap(category=category, size=size, dark=dark, ratio=ratio)
