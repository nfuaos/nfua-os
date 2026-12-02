"""Non-visual parts of the file explorer: settings, formatting,
icons, drive discovery, file listing and background file operations."""

import ctypes
import errno
import fcntl
import fnmatch
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import threading
import time
import weakref

import archive
import exwire                               # the library path lines, before any library import
from pathlib import Path

from nfua_common import config
from nfua_common import fmt as _fmt
from nfua_common import gameactive as _gameactive

from PyQt6.QtCore import QObject, QRunnable, QSize, QThread, QThreadPool, pyqtSignal
from PyQt6.QtCore import QPointF, QRect, Qt
from PyQt6.QtGui import QIcon, QIconEngine, QPixmap, QTransform

APP_DIR = Path(__file__).resolve().parent
ICON_DIR = APP_DIR / "icons"
# $NFUA_EXPLORER_CONFIG, else ~/.config/nfua/explorer/config.json (copied once from the old folder, exwire)
CFG_PATH = Path(exwire.config_file())
HOME = str(Path.home())
NBSP = " "

# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------

DEFAULTS = {
    # drive letters, keyed by "/" (system drive), volume label, or share source
    # (only the system drive by default; every other letter is the user's own, in config.json)
    "letters": {"/": "C"},
    # network host -> name shown for its shares ({"<ip>": "<NAME>"}); the user's own, in config.json
    "hosts": {},
    "pins": None,
    "show_hidden": False,
    "show_ext": True,
    "view": "details",
    "nav_width": 200,
    "nav_visible": True,
    "geometry": None,
    "maximized": False,
    "columns": [330, 130, 150, 90, 300],
    "sort": [0, 0],
    "folder_previews": True,   # show a picture of the contents on folder icons
    "folders": {},          # per-folder view and sort order, by path
    "native_frame": False,
    "drive_cache": None,
    "collapsed": [],
    "address_history": [],
    "hide_empty_drives": False,
    "double_click_up": True,
    "resolve_convert_menu": "auto",
    "trash_limits": {},
    # Send to > Start menu (pin): this command is run once per item with the item's path as the
    # last word.  It belongs to the Start menu (the nfua-startmenu app, its command through
    # nfua_common.apps); the Explorer never writes the Start menu's files itself.
    "start_pin_command": None,      # filled in below (_start_menu_pin)
}


def _start_menu_pin():
    """The Start menu's own pin command: its command (new name first), else its script."""
    try:
        from nfua_common import apps
        c = apps.command("nfua-startmenu")
        if c:
            return [c, "--pin"]
        d = apps.folder("nfua-startmenu")
    except Exception:
        d = None
    return ["python3", os.path.join(str(d or APP_DIR.parent / "nfua-startmenu"), "nfua-startmenu.py"), "--pin"]


DEFAULTS["start_pin_command"] = _start_menu_pin()


def start_pin_command(cfg):
    """The words of the Start menu's pin command (the ONE place that names it), or [] when the
    setting is not a list of words."""
    cmd = cfg.get("start_pin_command")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(w, str) and w for w in cmd):
        return []
    return [os.path.expanduser(w) for w in cmd]


def _default_pins():
    import hooks
    return hooks.default_pins()


# Saving (since 2026-11-15, nfua_common.config): the file is never written as a whole.  Every
# top-level key is one value; save_config writes the keys whose value changed since the settings
# were loaded or last saved, into a fresh read of the file, locked and atomic
# (config.save_changes -> merge_write).  So a value another program put into the file (run.py
# --set while no Explorer runs, the desktop, a second window process) is never written back
# by a running Explorer, neither at its next save nor when it closes.
_LOADED = [None, None]      # the dict load_config handed out last, and what it is compared against
_MISSING = object()


def load_config():
    cfg = json.loads(json.dumps(DEFAULTS))
    for k, v in config.read(str(CFG_PATH)).items():       # {} when missing or not valid JSON
        if k in ("letters", "hosts") and isinstance(v, dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    if cfg.get("pins") is None:
        cfg["pins"] = _default_pins()
    set_folder_icons(cfg.get("folder_icons", "classic"))     # the Desktop follows through this too
    # the file's values plus our own for keys it lacks: a default nobody touched is not written
    _LOADED[:] = [cfg, json.loads(json.dumps(cfg))]
    return cfg


def save_config(cfg):
    """Write what changed in `cfg` since it was loaded or last saved; nothing else in the file is
    touched.  A file that is not valid JSON is replaced by the whole state (its text is kept
    once as config.json.broken), as before.  The desktop replaces this function in its own
    process (the Desktop's bridge.py) and hands in a dict of its own: for such a dict the keys
    that differ from the file as it is now are written."""
    path = str(CFG_PATH)
    try:
        if cfg is _LOADED[0]:
            _LOADED[1] = config.save_changes(path, cfg, _LOADED[1], nested=(), replace_broken=True,
                                             remove_missing=True)
        else:
            now = config.read(path)
            changes = {k: v for k, v in cfg.items() if now.get(k, _MISSING) != v}
            if changes:
                config.merge_write(path, changes, replace_broken=True)
    except (OSError, ValueError, TypeError) as ex:
        try:
            import sys
            sys.stderr.write("nfua-explorer: settings not saved: %s\n" % (ex,))
        except Exception:
            pass


# --------------------------------------------------------------------------
# Formatting (the shell-wide regional format, nfua_common.fmt)
# --------------------------------------------------------------------------

# The shell-wide regional format: numbers, sizes, dates follow the shell's region.json (nfua_common.fmt),
# set on the Settings app's Region page.  The library is required (exwire.py), so there are no
# plain forms of our own here.  `FMT` is also read by explorer.py, the desktop and the tests.
FMT = _fmt


# Every number, size, percentage, date and time the Explorer shows comes from these.
def fmt_size(n):
    """Compact size, 3 significant digits, truncated: 1.13 TB / 662 GB / 14.9 GB."""
    return "" if n is None else FMT.size(n)


def fmt_kb(n):
    """Size column of the details view: '1,234 KB' (rounded up like Explorer)."""
    return FMT.size_kb(n)


def fmt_bytes(n):
    return FMT.byte_count(n)


def fmt_num(n, decimals=None, max_decimals=2):
    """A count or plain number: 12,345 / 29.97."""
    return FMT.num(n, decimals, True, max_decimals)


def fmt_pct(value):
    """63%"""
    return FMT.percent(value)


def fmt_date(ts):
    """Date and time as the list shows them (short date, short time); "" for a time that is none."""
    try:
        return FMT.datetime(ts)
    except Exception:
        return ""


def natural_key(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s.lower())]


# --------------------------------------------------------------------------
# File types and icons
# --------------------------------------------------------------------------

IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "bmp", "webp", "tif", "tiff", "ico", "svg", "heic", "avif", "jfif"}
AUDIO_EXT = {"mp3", "flac", "wav", "ogg", "m4a", "aac", "wma", "opus", "aiff", "mid"}
VIDEO_EXT = {"mp4", "mkv", "avi", "mov", "webm", "wmv", "flv", "m4v", "mpg", "mpeg", "ts", "m2ts", "3gp", "vob"}
TEXT_EXT = {"txt", "log", "md", "nfo", "csv", "json", "xml", "yml", "yaml", "srt", "py", "js", "c", "h",
            "cpp", "html", "htm", "css", "sh", "conf", "toml", "rs", "go", "java", "ts_", "bat", "cmd", "ps1"}
EXE_EXT = {"exe", "msi", "appimage", "run", "deb", "rpm", "com", "scr"}
SYS_EXT = {"dll", "so", "sys", "ini", "cfg", "inf", "dat", "bin", "drv", "ocx", "desktop"}
BATCH_EXT = {"bat", "cmd"}                                           # prompt/gears batch file icon
# File types with a drawn icon of their own: the blank page with a coloured label, made by
# draw_icons.py (icons/file_<name>_<size>.png).  name: (label, colour, style, extensions);
# style "badge" = a square with one letter (the Office look), "band" = a band with the label.
TYPE_ICONS = {
    "pdf":     ("PDF", "#d6281f", "band", ("pdf",)),
    "word":    ("W", "#2b579a", "badge", ("doc", "docx", "docm", "dot", "dotx", "rtf", "odt")),
    "excel":   ("X", "#217346", "badge", ("xls", "xlsx", "xlsm", "xlsb", "xlt", "xltx", "ods")),
    "ppt":     ("P", "#d24726", "badge", ("ppt", "pptx", "pptm", "pps", "ppsx", "odp")),
    "7z":      ("7Z", "#b9770e", "band", ("7z",)),
    "rar":     ("RAR", "#8e44ad", "band", ("rar",)),
    "tar":     ("TAR", "#b9770e", "band", ("tar", "gz", "tgz", "bz2", "tbz2", "xz", "txz", "zst", "tzst")),
    "py":      ("PY", "#3572a5", "band", ("py", "pyw")),
    "js":      ("JS", "#b59b00", "band", ("js", "mjs", "cjs")),
    "ts":      ("TS", "#3178c6", "band", ("ts_", "tsx")),
    "html":    ("HTML", "#e34c26", "band", ("html", "htm", "xhtml")),
    "css":     ("CSS", "#264de4", "band", ("css", "scss")),
    "json":    ("JSON", "#5f6b7a", "band", ("json",)),
    "xml":     ("XML", "#5f6b7a", "band", ("xml", "xsl")),
    "yaml":    ("YAML", "#5f6b7a", "band", ("yml", "yaml", "toml")),
    "md":      ("MD", "#3d4852", "band", ("md", "markdown")),
    "csv":     ("CSV", "#217346", "band", ("csv", "tsv")),
    "sh":      ("SH", "#2e7d32", "band", ("sh", "bash", "zsh")),
    "ps1":     ("PS", "#012456", "band", ("ps1", "psm1")),
    "c":       ("C", "#555f9c", "band", ("c",)),
    "cpp":     ("C++", "#00599c", "band", ("cpp", "cc", "cxx", "hpp")),
    "h":       ("H", "#555f9c", "band", ("h",)),
    "cs":      ("C#", "#178600", "band", ("cs",)),
    "java":    ("JAVA", "#b07219", "band", ("java",)),
    "jar":     ("JAR", "#b07219", "band", ("jar",)),
    "rs":      ("RS", "#a0522d", "band", ("rs",)),
    "go":      ("GO", "#00a7c7", "band", ("go",)),
    "php":     ("PHP", "#4f5d95", "band", ("php",)),
    "sql":     ("SQL", "#c0392b", "band", ("sql",)),
    "db":      ("DB", "#7b4f9d", "band", ("db", "sqlite", "sqlite3", "mdb", "accdb")),
    "font":    ("Aa", "#6c3483", "band", ("ttf", "otf", "woff", "woff2", "ttc", "fon")),
    "epub":    ("EPUB", "#6a8f1f", "band", ("epub", "mobi", "azw3", "fb2")),
    "djvu":    ("DJVU", "#8a5a2b", "band", ("djvu", "djv")),
    "torrent": ("BT", "#2e8b57", "band", ("torrent",)),
    "psd":     ("PSD", "#0c3c78", "band", ("psd", "psb")),
    "apk":     ("APK", "#5d9c2f", "band", ("apk",)),
    "sub":     ("SUB", "#3d4852", "band", ("srt", "ass", "ssa", "vtt")),
    "reg":     ("REG", "#1f7a8c", "band", ("reg",)),
    "lnk":     ("URL", "#0078d7", "band", ("url", "webloc")),
    "log":     ("LOG", "#3d4852", "band", ("log",)),
    "ini":     ("INI", "#5f6b7a", "band", ("ini",)),
    "cfg":     ("CFG", "#5f6b7a", "band", ("cfg", "conf")),
}
_TYPE_ICON_OF = {e: "file_" + n for n, (_l, _c, _s, exts) in TYPE_ICONS.items() for e in exts}
DISC_EXT = {"iso", "img", "mdf", "nrg"}
ARCHIVE_EXT = {"zip", "7z", "rar", "tar", "gz", "bz2", "xz", "zst", "tgz", "iso"}
THUMB_EXT = {"png", "jpg", "jpeg", "gif", "bmp", "webp", "tif", "tiff", "ico", "jfif", "svg"}

TYPE_NAMES = {
    "txt": "Text Document", "log": "Text Document", "ini": "Configuration settings",
    "cfg": "Configuration settings", "conf": "Configuration settings",
    "exe": "Application", "msi": "MSI Installer Package", "dll": "Application extension",
    "bat": "Batch File", "cmd": "Command Script", "sys": "System file",
    "lnk": "Shortcut", "url": "Internet Shortcut", "desktop": "Shortcut",
    "zip": "Compressed (zipped) Folder", "iso": "Disc Image File",
    "html": "HTML Document", "htm": "HTML Document", "pdf": "PDF Document",
    "doc": "DOC Document", "docx": "DOCX Document",
    "xls": "XLS Worksheet", "xlsx": "XLSX Worksheet",
    "pptx": "PPTX Presentation", "rtf": "Rich Text Format",
    "py": "Python File", "js": "JavaScript File", "json": "JSON File", "xml": "XML Document",
    "sh": "Shell Script", "appimage": "Application", "torrent": "Torrent File",
    "ttf": "TrueType font file", "otf": "OpenType font file", "reg": "Registration Entries",
    "wav": "Wave Sound", "mid": "MIDI Sequence", "bmp": "Bitmap image", "ico": "Icon",
    "jpg": "JPG File", "jpeg": "JPEG File", "png": "PNG File", "gif": "GIF File",
    "mp3": "MP3 File", "mp4": "MP4 File", "mkv": "MKV File", "avi": "AVI File",
    "srt": "SRT File", "md": "Markdown Source File", "csv": "CSV File",
}

SPECIAL_DIRS = {
    os.path.join(HOME, "Desktop"): "desktop",
    os.path.join(HOME, "Documents"): "documents",
    os.path.join(HOME, "Downloads"): "downloads",
    os.path.join(HOME, "Music"): "music",
    os.path.join(HOME, "Pictures"): "pictures",
    os.path.join(HOME, "Videos"): "videos",
    HOME: "home",
}
# the Quick access rows (nav pane, the Quick access page) have their own set (user, 2026-11-19)
QA_ICONS = {"desktop": "qa_desktop", "documents": "qa_documents", "downloads": "qa_downloads",
            "music": "qa_music", "pictures": "qa_pictures", "videos": "qa_videos"}


def qa_icon_name(path):
    """Icon of a folder pinned to Quick access: its own known-folder icon, else the QA folder."""
    return QA_ICONS.get(SPECIAL_DIRS.get(path), "qa_folder")


def ext_of(name):
    i = name.rfind(".")
    return name[i + 1:].lower() if i > 0 else ""


def type_name(name, is_dir):
    if is_dir:
        return "File folder"
    e = ext_of(name)
    if not e:
        return "File"
    return TYPE_NAMES.get(e) or f"{e.upper()} File"


def icon_name_for(path, is_dir):
    if is_dir:
        return SPECIAL_DIRS.get(path, "folder")
    e = ext_of(os.path.basename(path))
    if e == "zip":
        return "zip_folder"
    if e in IMAGE_EXT:
        return "file_image"
    if e in _TYPE_ICON_OF:
        return _TYPE_ICON_OF[e]
    if e in BATCH_EXT:
        return "file_bat"
    if e in DISC_EXT:
        return "disc_image"
    if e in AUDIO_EXT:
        return "file_media"
    if e in VIDEO_EXT:
        return "file_video"
    if e in TEXT_EXT:
        return "file_txt"
    if e in EXE_EXT:                  # EXE / MSI labels; packages and AppImages keep the grid mark
        return "file_msi" if e == "msi" else "file_app" if e in ("appimage", "run", "deb", "rpm") else "file_exe"
    if e in SYS_EXT:
        return "file_dll"
    return "file"


FOLDER_ICON_NAMES = ("folder", "folder_open", "home", "desktop", "documents", "downloads", "music", "pictures",
                     "videos", "zip_folder", "folder_media")
FOLDER_SETS = ("classic", "esports")          # the user's two folder sets (key folder_icons)
_FOLDER_SET = ["classic"]


def folder_icons():
    return _FOLDER_SET[0]


def set_folder_icons(name):
    """Switch the folder icon set (classic | esports).  Every folder icon already handed out
    follows at its next paint (the engines look the set up each time).  True when it changed."""
    name = name if name in FOLDER_SETS else "classic"
    if name == _FOLDER_SET[0]:
        return False
    _FOLDER_SET[0] = name
    return True


def folder_image(px, name="folder"):
    """A folder icon of the chosen set as a QImage of px x px (the svg above 256)."""
    return _Engine(name)._pm(px).toImage()


# names drawn with another name's files (the user's choice, 2026-11-20: image files = qa-pictures)
ICON_ALIASES = {"file_image": "qa_pictures", "file_video": "qa_videos", "file_media": "qa_music"}


def _icon_files(name):
    """(sizes and files, svg or None) of an icon: a folder name in the chosen set's folder,
    anything else in icons/; the svg (icons/svg/ or the set's svg/) draws sizes above the
    largest file."""
    name = ICON_ALIASES.get(name, name)
    stem = name
    if name == "app":                    # the File Explorer app icon (icons/app, SOURCE.txt)
        base, stem = ICON_DIR / "app", "nfua-explorer"
    elif name == "notepad_app":          # Notepad's own app icon files (New > Text Document)
        base, stem = notepad_dir(), "app-notepad"
    elif name in FOLDER_ICON_NAMES:
        base = ICON_DIR / "folders" / _FOLDER_SET[0]
    else:
        base = ICON_DIR
    files = []
    for f in base.glob(stem + "_*.png"):
        m = re.fullmatch(re.escape(stem) + r"_(\d+)\.png", f.name)
        if m:
            files.append((int(m.group(1)), str(f)))
    svg = (base / (stem + ".svg")) if name in ("app", "notepad_app") else base / "svg" / (name + ".svg")
    return sorted(files), (str(svg) if svg.is_file() else None)


def _render_svg(path, px):
    """The svg drawn at exactly px x px device pixels (Qt's svg image plugin)."""
    from PyQt6.QtGui import QImageReader
    r = QImageReader(path)
    r.setScaledSize(QSize(px, px))
    img = r.read()
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


class _Engine(QIconEngine):
    """Icon that draws each size from its own file: the file of that size when there is one
    (the user's sets have 16 ... 256), else the next larger one scaled DOWN, and above the
    largest file the set's svg rendered at that very size (never a PNG scaled up).

    Qt's own multi-size QIcon picked a 32 px source for a 192 px request,
    which made large folder icons blocky."""

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.cache = {}                  # (folder set, px) -> pixmap
        self._sets = {}                  # folder set -> (files, svg)

    @property
    def files(self):
        return self._source()[0]

    def _source(self):
        key = _FOLDER_SET[0] if self.name in FOLDER_ICON_NAMES else ""
        got = self._sets.get(key)
        if got is None:
            got = self._sets[key] = _icon_files(self.name)
        return got

    def _pm(self, px):
        px = max(int(px), 1)
        key = (_FOLDER_SET[0] if self.name in FOLDER_ICON_NAMES else "", px)
        pm = self.cache.get(key)
        if pm is None:
            files, svg = self._source()
            if not files and not svg:
                return QPixmap()
            pm = None
            if svg and (not files or px > files[-1][0]):
                pm = _render_svg(svg, px)
                if pm.isNull():
                    pm = None
            if pm is None:
                src = next((p for s, p in files if s >= px), files[-1][1])
                pm = QPixmap(src)
                if pm.width() != px:
                    pm = pm.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            self.cache[key] = pm
        return pm

    def pixmap(self, size, mode, state):
        return self._pm(min(size.width(), size.height()))

    def scaledPixmap(self, size, mode, state, scale):
        pm = QPixmap(self._pm(round(min(size.width(), size.height()) * scale)))
        pm.setDevicePixelRatio(scale)
        return pm

    def actualSize(self, size, mode, state):
        s = min(size.width(), size.height())
        return QSize(s, s)

    def paint(self, painter, rect, mode, state):
        dev = painter.device()
        dpr = dev.devicePixelRatioF() if dev is not None else 1.0
        side = min(rect.width(), rect.height())
        pm = self._pm(round(side * dpr))
        if pm.isNull():
            return
        target = QRect(rect.x() + (rect.width() - side) // 2, rect.y() + (rect.height() - side) // 2, side, side)
        t = painter.deviceTransform()           # world transform x the device pixel ratio
        if t.type().value <= QTransform.TransformationType.TxScale.value and t.m11() > 0 \
                and pm.width() == round(side * t.m11()) and pm.height() == round(side * t.m22()):
            # the file is exactly the device size: put it on whole device pixels with a net
            # scale of 1, so it lands byte for byte (never between pixels at 1.25x / 1.5x, never
            # through Qt's scaled blend, which rounds half-transparent pixels differently)
            o = t.map(QPointF(target.topLeft()))
            back, _inv = t.inverted()
            at = back.map(QPointF(round(o.x()), round(o.y())))
            one = QPixmap(pm)
            one.setDevicePixelRatio(t.m11())
            painter.drawPixmap(at, one)
            return
        painter.drawPixmap(target, pm)

    def clone(self):
        e = _Engine(self.name)
        e.cache = self.cache
        _ENGINES.add(e)          # Qt owns it; keep a weak ref so trimmed pixmaps can be cleared
        return e


_ICONS = {}
_ENGINES = weakref.WeakSet()


def clear_large_icon_cache(min_px=256):
    """Drop cached icon pixmaps at or above `min_px` when the resident process trims memory."""
    for eng in list(_ENGINES):
        for k in [k for k in eng.cache if k[1] >= min_px]:
            eng.cache.pop(k, None)


DEVICE_SLOTS = {"drive_phone": "explorer.device_phone", "drive_iphone": "explorer.device_phone_afc",
                "drive_camera": "explorer.device_camera"}
_MANIFEST = []
# Slot ids renamed to brand-free ones (audit H-39, 2026-11-26): old id -> new id.  The manifest
# keeps the slot's pictures; a choice the user saved under the old id moves with it at start.
SLOT_RENAMES = {"explorer.device_iphone": "explorer.device_phone_afc"}


def migrate_slot_choices(renames=None):
    """Move the user's icon choices (nfua_common.assets icons.json) saved under an old slot id of
    RENAMES (default SLOT_RENAMES) to the new id; a choice already made under the new id wins.
    Writes only when an old id is there.  Returns {slot: entry | None} of what was changed ({}
    when nothing was, or the file is broken / unwritable: then the old choice is simply unused)."""
    try:
        from nfua_common import assets
        chosen = assets.user_choices()
        changes = {}
        for old, new in (SLOT_RENAMES if renames is None else renames).items():
            if old in chosen:
                if new not in chosen:
                    changes[new] = chosen[old]
                changes[old] = None
        if changes:
            assets.write_user_choices(changes)
        return changes
    except Exception:
        return {}


def slot_icon(slot):
    """QIcon of one of the Explorer's icon slots (assets/slots.json through nfua_common.assets),
    or None when the slot resolves to nothing."""
    try:
        from nfua_common import assets
        from nfua_common.qt import assets as qa
        if not _MANIFEST:
            _MANIFEST.append(assets.load(str(APP_DIR / "assets" / "slots.json")))
        ic = qa.icon(_MANIFEST[0], slot)
        return None if ic.isNull() else ic
    except Exception:
        return None


def admin_shield():
    """The "needs admin rights" marker: the library's shared slot symbol.admin-shield (the user's
    shield; each size its own hand-snapped file, picked for the device size).  Empty when the
    library has no such slot."""
    try:
        from nfua_common.qt import assets as qa
        return qa.admin_shield_icon()
    except Exception:
        return QIcon()


def notepad_script():
    """Notepad's notepad.py (its folder through nfua_common.apps), else its command, else ""."""
    try:
        from nfua_common import apps
        f = apps.folder("nfua-notepad")
        if f and os.path.isfile(os.path.join(f, "notepad.py")):
            return os.path.join(f, "notepad.py")
        return apps.command("nfua-notepad") or ""
    except Exception:
        return ""


def notepad_dir():
    """Notepad's app-icon folder (its own files, slot notepad.app), next to this app."""
    try:
        from nfua_common import apps
        f = apps.folder("nfua-notepad")
    except Exception:
        f = None
    d = Path(f or APP_DIR.parent / "nfua-notepad") / "icons" / "app"
    return d if d.is_dir() else None


def drive_icon_name(d):
    """Icon name for a drive dict (shows padlock variant for locked encrypted drives)."""
    if d.get("locked"):
        return "drive_usb_locked" if d.get("kind") == "usb" else "drive_locked"
    return "drive_" + d["kind"] if d["kind"] != "fixed" else "drive"


def icon(name):
    if name == "notepad_app" and notepad_dir() is None:
        return icon("file_txt")           # Notepad missing: the text file icon
    if name == "admin_shield":
        ic = _ICONS.get(name)
        if ic is None:
            ic = _ICONS[name] = admin_shield()
        return ic
    if name in ("drive_locked", "drive_usb_locked"):
        ic = _ICONS.get(name)
        if ic is None:
            import encrypted_drives as _ed
            base = "drive_usb" if name == "drive_usb_locked" else "drive"
            ic = QIcon(_ed.LockedDriveEngine(icon, base))
            _ICONS[name] = ic
        return ic
    ic = _ICONS.get(name)
    if ic is None and name in DEVICE_SLOTS:          # phones and cameras: by slot, else a USB drive
        ic = slot_icon(DEVICE_SLOTS[name]) or icon("drive_usb")
        _ICONS[name] = ic
    if ic is None:
        eng = _Engine(name)
        _ENGINES.add(eng)
        ic = QIcon(eng)
        _ICONS[name] = ic
    return ic


# --------------------------------------------------------------------------
# Running work off the UI thread
# --------------------------------------------------------------------------

class _Bridge(QObject):
    done = pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.done.connect(self._deliver)

    @staticmethod
    def _deliver(cb, result):
        try:
            cb(result)
        except RuntimeError:
            pass  # the widget that asked is already gone


class _Task(QRunnable):
    def __init__(self, fn, cb):
        super().__init__()
        self.fn, self.cb = fn, cb

    def run(self):
        try:
            result = self.fn()
        except Exception as e:  # delivered to the caller as the result
            result = e
        try:
            _bridge.done.emit(self.cb, result)
        except RuntimeError:
            pass


_bridge = None
_pool = None
_thumb_pool = None
_size_pool = None

_MEM_TOTAL_CACHE = None
_FULLSCREEN_HOOK = None
_IOPRIO_NR = {"x86_64": 251, "amd64": 251, "aarch64": 30}.get(platform.machine().lower())


class StopEvent(threading.Event):
    """Real threading.Event stop signal whose truthiness matches is_set()."""

    def __bool__(self):
        return self.is_set()

    def append(self, _value=1):
        self.set()


def _stop_requested(stop):
    if stop is None:
        return False
    if isinstance(stop, threading.Event):
        return stop.is_set()
    if callable(stop):
        return bool(stop())
    return bool(stop)


def mem_total_bytes():
    """Physical RAM in bytes from /proc/meminfo (0 if unreadable)."""
    global _MEM_TOTAL_CACHE
    if _MEM_TOTAL_CACHE is not None:
        return _MEM_TOTAL_CACHE
    total = 0
    try:
        with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        total = int(parts[1]) * 1024
                    break
    except OSError:
        total = 0
    _MEM_TOTAL_CACHE = total
    return total


def set_idle_io_priority(nice_val=19):
    """Best-effort idle CPU and I/O priority for the current worker thread only."""
    if threading.current_thread() is threading.main_thread():
        return
    try:
        tid = threading.get_native_id()
    except AttributeError:
        return
    try:
        os.setpriority(os.PRIO_PROCESS, tid, int(nice_val))
    except OSError:
        pass
    if _IOPRIO_NR is not None:
        try:
            _libc.syscall(_IOPRIO_NR, 1, tid, 3 << 13)    # IOPRIO_WHO_PROCESS, IOPRIO_CLASS_IDLE
        except (OSError, NameError, AttributeError):
            pass


def is_gamemode_active():
    """True when NFUA Game Mode has an active state file."""
    try:
        return bool(_gameactive.is_game_mode_active())
    except Exception:
        return False


def is_fullscreen_active():
    """True when Game Mode is active or the active X11 window is fullscreen or covers a monitor.
    Delegates to `nfua_common.gameactive.is_game_in_front`; tests can override `_FULLSCREEN_HOOK`."""
    hook = _FULLSCREEN_HOOK
    if hook is not None:
        try:
            return bool(hook())
        except Exception:
            return False
    try:
        return bool(_gameactive.is_game_in_front())
    except Exception:
        return False


def init_async():
    global _bridge, _pool, _thumb_pool, _size_pool
    _bridge = _Bridge()
    _pool = QThreadPool()
    _pool.setMaxThreadCount(16)
    _thumb_pool = QThreadPool()
    _thumb_pool.setMaxThreadCount(4)
    _size_pool = QThreadPool()
    _size_pool.setMaxThreadCount(1)


def run_async(fn, cb, thumbs=False, size=False):
    """Run fn() on a worker thread, then cb(result) on the UI thread."""
    pool = _size_pool if size and _size_pool is not None else (_thumb_pool if thumbs else _pool)
    pool.start(_Task(fn, cb))


# --------------------------------------------------------------------------
# Drives
# --------------------------------------------------------------------------

LOCAL_FS = {"ntfs", "ntfs3", "ext2", "ext3", "ext4", "exfat", "vfat", "btrfs", "xfs", "f2fs",
            "udf", "iso9660", "hfsplus", "apfs", "fuseblk"}
ENCRYPTED_FS = {"bitlocker", "crypto_luks"}
NET_FS = {"cifs", "smb3", "nfs", "nfs4", "fuse.sshfs"}
SKIP_PARTTYPES = {
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",  # EFI system
    "e3c9e316-0b5c-4db8-817d-f92df00215ae",  # Microsoft reserved
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac",  # OS recovery
    "0xef",
}
FS_NAMES = {"ntfs": "NTFS", "ntfs3": "NTFS", "fuseblk": "NTFS", "vfat": "FAT32", "exfat": "exFAT",
            "cifs": "NTFS", "smb3": "NTFS"}

_net_busy = set()
_net_lock = threading.Lock()


def _unescape(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def _statvfs(path):
    st = os.statvfs(path)
    return st.f_frsize * st.f_blocks, st.f_frsize * st.f_bavail


def _stat_with_timeout(path, timeout=3.0):
    """statvfs that cannot hang the caller (a sleeping SMB server can take long)."""
    with _net_lock:
        if path in _net_busy:
            return None
        _net_busy.add(path)
    box = {}

    def work():
        try:
            box["r"] = _statvfs(path)
        except Exception:
            box["r"] = None
        finally:
            with _net_lock:
                _net_busy.discard(path)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    return box.get("r")


def _mounted_table():
    table = {}
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3:
                    mp = _unescape(p[1])
                    if p[2] != "autofs" or mp not in table:
                        table[mp] = (_unescape(p[0]), p[2])
    except Exception:
        pass
    return table


NO_LETTER = "-"      # cfg["letters"][key] of a drive whose letter was removed ("none")


def _assign_letter(cfg, key, used, network):
    letters = cfg["letters"]
    let = letters.get(key)
    if let == NO_LETTER:
        return None
    if let and let not in used:
        used.add(let)
        return let
    pool = "ZYXWVUTSRQPONMLKJIHGFED" if network else "DEFGHIJKLMNOPQRSTUVWXYZ"
    reserved = set(letters.values())
    for cand in pool:
        if cand not in used and cand not in reserved:
            letters[key] = cand
            used.add(cand)
            return cand
    return "?"


_INTERNAL_MOUNT_EXACT = {"[SWAP]", "/boot", "/boot/efi"}
_INTERNAL_MOUNT_PREFIXES = (
    "/boot/", "/var/lib/nfua-restore/", "/var/log", "/var/cache", "/var/tmp",
    "/snap/", "/run/timeshift/", "/sys/", "/proc/", "/dev/",
)


def _normalize_mountpoints(node):
    """Collect non-empty mountpoint strings from lsblk's `mountpoints` list and legacy `mountpoint`."""
    mps = []
    raw = node.get("mountpoints")
    if isinstance(raw, list):
        mps.extend(m for m in raw if isinstance(m, str) and m)
    elif isinstance(raw, str) and raw:
        mps.append(raw)
    mp_single = node.get("mountpoint")
    if isinstance(mp_single, str) and mp_single and mp_single not in mps:
        mps.append(mp_single)
    return mps


def _pick_mountpoint(mps):
    """Pick the primary mountpoint for a partition (e.g. btrfs with multiple subvolumes):
    always '/' if present, else /run/media or /mnt, else shortest non-internal mount."""
    if not mps:
        return None
    if "/" in mps:
        return "/"

    def _rank(m):
        if m in _INTERNAL_MOUNT_EXACT:
            return (4, len(m), m)
        if m == "/var/lib/nfua-restore":
            return (3, len(m), m)
        if m.startswith(("/run/media/", "/mnt/", "/media/")) or m in ("/run/media", "/mnt", "/media"):
            return (0, len(m), m)
        if m.startswith(_INTERNAL_MOUNT_PREFIXES):
            return (2, len(m), m)
        return (1, len(m), m)

    return min(mps, key=_rank)


def _probe_drives(cfg):
    """(local, network) drive dicts without letters: lsblk, the mount table, fstab shares."""
    local, network = [], []
    mounts = _mounted_table()
    tree = []
    for col in ("MOUNTPOINTS", "MOUNTPOINT"):
        try:
            r = subprocess.run(
                ["lsblk", "-J", "-b", "-o",
                 f"NAME,PATH,LABEL,FSTYPE,SIZE,{col},RM,PARTTYPE,TYPE,UUID,TRAN"],
                capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip():
                tree = json.loads(r.stdout).get("blockdevices", [])
                break
        except Exception:
            break

    nodes = []

    def walk(n, parent):
        n["_tran"] = n.get("tran") or (parent or {}).get("_tran")
        n["_rm"] = bool(n.get("rm")) or bool((parent or {}).get("_rm"))
        n["_parent"] = (parent or {}).get("path")
        nodes.append(n)
        for c in n.get("children") or []:
            walk(c, n)

    for n in tree:
        walk(n, None)

    for n in nodes:
        fs = (n.get("fstype") or "").lower()
        mp = _pick_mountpoint(_normalize_mountpoints(n))
        is_rom = n.get("type") == "rom"
        has_disc = is_rom and fs in ("iso9660", "udf")
        optical = is_rom
        is_enc = fs in ENCRYPTED_FS
        if is_enc:
            if n.get("type") in ("loop",):
                continue
            if (n.get("parttype") or "").lower() in SKIP_PARTTYPES:
                continue
            size = int(n.get("size") or 0)
            if size < 64 * 1024 * 1024:
                continue
            children = n.get("children") or []
            # Skip locked container once unlocked (cleartext child shows normally; zero duplicates)
            if any(c.get("type") == "crypt"
                   or (c.get("fstype") or "").lower() in LOCAL_FS
                   or _normalize_mountpoints(c)
                   for c in children):
                continue
            usb = n["_tran"] == "usb" or n["_rm"]
            kind = "usb" if usb else "fixed"
            enc_type = "bitlocker" if fs == "bitlocker" else "luks"
            label = n.get("label") or ("USB Drive" if usb else "Local Disk")
            uuid = n.get("uuid") or ""
            dev_path = n.get("path")
            legacy_key = n.get("label") or uuid or dev_path
            key = uuid or dev_path or label
            clear_key = False
            if enc_type == "bitlocker" and dev_path:
                try:
                    import encrypted_drives as _ed
                    clear_key = _ed.probe_bitlocker_clear_key(dev_path, uuid=uuid)
                except Exception:
                    clear_key = False
            local.append({
                "key": key, "legacy_key": legacy_key, "uuid": uuid, "label": label, "mount": None,
                "dev": dev_path, "parent": n["_parent"],
                "fstype": "BitLocker" if enc_type == "bitlocker" else "LUKS",
                "kind": kind, "total": size, "free": None,
                "mounted": False, "network": False, "optical_empty": False,
                "encrypted": True, "locked": True, "enc_type": enc_type, "clear_key": clear_key,
            })
            continue
        if (fs not in LOCAL_FS and not optical) or n.get("type") in ("loop",):
            continue
        if is_rom and not has_disc and not mp and cfg.get("hide_empty_drives"):
            continue
        if (n.get("parttype") or "").lower() in SKIP_PARTTYPES:
            continue
        if mp in ("/boot", "/boot/efi", "[SWAP]") or (fs == "vfat" and (n.get("label") or "").upper().startswith("EFI")):
            continue
        size = int(n.get("size") or 0)
        if size < 64 * 1024 * 1024 and not optical:
            continue
        usb = n["_tran"] == "usb" or n["_rm"]
        kind = "os" if mp == "/" else ("optical" if optical else "usb" if usb else "fixed")
        label = n.get("label") or ("DVD Drive" if optical else "USB Drive" if usb else "Local Disk")
        uuid = n.get("uuid") or ""
        legacy_key = "/" if mp == "/" else (n.get("label") or uuid or n.get("path"))
        key = "/" if mp == "/" else (uuid or n.get("label") or n.get("path"))
        total, free = (size if (has_disc or mp or not optical) else 0), None
        if mp:
            try:
                total, free = _statvfs(mp)
            except Exception:
                pass
        local.append({
            "key": key, "legacy_key": legacy_key, "uuid": uuid, "label": label, "mount": mp,
            "dev": n.get("path"), "parent": n["_parent"],
            "fstype": FS_NAMES.get(fs, fs) if fs else "", "kind": kind, "total": total, "free": free,
            "mounted": bool(mp), "network": False, "optical_empty": bool(is_rom and not has_disc and not mp),
        })


    shares = {}
    try:
        with open("/etc/fstab", encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3 and not p[0].startswith("#") and p[2] in NET_FS:
                    shares[_unescape(p[1])] = (_unescape(p[0]), p[2])
    except Exception:
        pass
    for mp, (src, fs) in mounts.items():
        if fs in NET_FS:
            shares[mp] = (src, fs)

    for mp, (src, fs) in shares.items():
        if src.startswith("//"):
            host, _, share = src[2:].partition("/")
        else:
            host, _, rest = src.partition(":")
            share = os.path.basename(rest.rstrip("/")) or rest
        hostname = cfg["hosts"].get(host, host).split(".")[0]
        st = _stat_with_timeout(mp)
        network.append({
            "key": src, "label": share, "host": hostname, "mount": mp, "dev": src, "parent": None,
            "fstype": FS_NAMES.get(fs, fs.upper()), "kind": "net" if st else "disconnected",
            "total": st[0] if st else None, "free": st[1] if st else None,
            "mounted": bool(st), "network": True,
        })
    return local, network



def list_drives(cfg, unlettered=False):
    """Returns (local, network) lists of drive dicts.  Safe to call off-thread.  A drive whose
    letter was removed (NO_LETTER) is left out of This PC, unless
    `unlettered` (the --letters / --set-letter interface needs to see it).
    Tests: NFUA_EXPLORER_FAKE_DRIVES=<json file> {"local": [...], "network": [...]} replaces the probe."""
    import devices                          # imports core itself
    fake = exwire.env("FAKE_DRIVES")
    if fake:
        with open(fake, encoding="utf-8") as f:
            data = json.load(f)
        local, network = [dict(d) for d in data.get("local", [])], [dict(d) for d in data.get("network", [])]
        phones = data.get("devices")           # "gio" = ask the (stand-in) gio; absent = none
        phones = devices.list_devices() if phones == "gio" else [dict(d) for d in phones or []]
    else:
        local, network = _probe_drives(cfg)
        # phones: never from a test (its throwaway HOME / the harness): the real gio would start
        # gvfs volume monitors on a private test bus; device tests use the fake drives' "gio"
        phones = [] if devices.in_test() else devices.list_devices()
    import netmap                           # mapped network drives and folders (Map network drive)
    known = {d["key"].lower() for d in local + network}
    ml, mn = netmap.drives(cfg, known)
    local, network = local + ml, network + mn
    if cfg.get("hide_empty_drives"):
        local = [d for d in local if not (d.get("kind") == "optical" and not d.get("mounted") and not d.get("total"))]
    locked_local = [d for d in local if d.get("locked")]
    local = [d for d in local if not d.get("locked")]
    letters = cfg.setdefault("letters", {"/": "C"})
    names = cfg.get("drive_names")
    for d in local:
        if d["key"] == "/" or d.get("kind") == "os":
            letters["/"] = "C"
            for stale in (d.get("uuid"), d.get("dev")):
                if stale and stale != "/":
                    letters.pop(stale, None)
        lk = d.get("legacy_key")
        if lk and lk != d["key"] and d["key"] not in letters and lk in letters:
            letters[d["key"]] = letters.pop(lk)
        if isinstance(names, dict) and lk and lk != d["key"] and d["key"] not in names and lk in names:
            names[d["key"]] = names.pop(lk)
    used = set()
    # letters: keep the configured ones first so auto-assignment never steals them
    for d in sorted(local, key=lambda d: (d["key"] not in letters, d["kind"] != "os")):
        d["letter"] = _assign_letter(cfg, d["key"], used, False)
    local.sort(key=lambda d: d["letter"] or "~")
    for d in sorted(network, key=lambda d: d["key"] not in letters):
        d["letter"] = _assign_letter(cfg, d["key"], used, True)
    network.sort(key=lambda d: d["letter"] or "~")

    import features
    names = cfg.get("drive_names", {}) if features.on(cfg, "sidebar_edit") else {}
    for d in local + locked_local + network:
        if names.get(d["key"]):
            d["fs_label"], d["label"] = d["label"], names[d["key"]]   # the user's own name
    for d in local:
        d["name"] = f"{d['label']} ({d['letter']}:)" if d["letter"] else d["label"]
    for d in locked_local:
        d["letter"] = None
        d["name"] = d["label"]
    for d in network:
        d["name"] = f"{d['label']} (\\\\{d['host']}) ({d['letter']}:)" if d["letter"] else f"{d['label']} (\\\\{d['host']})"
    if not unlettered:
        local = [d for d in local if d["letter"]]
        network = [d for d in network if d["letter"]]
        local += locked_local + phones     # locked encrypted drives, then phones and cameras (no letter)
    return local, network


# --------------------------------------------------------------------------
# Drive letters from outside (run.py --letters / --set-letter; Disk Management)
# --------------------------------------------------------------------------

def letter_entry(d, configured=True):
    return {"letter": d.get("letter"), "key": d["key"], "label": d.get("label"), "mount": d.get("mount") or None,
            "dev": d.get("dev"), "network": bool(d.get("network")), "mounted": bool(d.get("mounted")),
            "kind": d.get("kind"), "configured": bool(configured)}


def letter_table(cfg):
    """{"drives": [...], "free": [...]}: every drive (also one without a letter) and the letters
    no present drive uses (C: is never free: the system drive keeps it)."""
    before = set(cfg["letters"])
    local, network = list_drives(cfg, unlettered=True)
    drives = [letter_entry(d, d["key"] in before) for d in local + network]
    used = {d["letter"] for d in drives if d["letter"]} | {"C"}
    return {"drives": drives, "free": [c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c not in used]}


def parse_letter(text):
    """"D" / "d:" -> "D"; "none" -> None; anything else -> ValueError (a usage error)."""
    t = (text or "").strip()
    if t.lower() == "none":
        return None
    t = t[:-1] if t.endswith(":") else t
    if len(t) == 1 and "A" <= t.upper() <= "Z":
        return t.upper()
    raise ValueError("a drive letter is A to Z (or none), not %r" % text)


def find_drive(drives, target):
    """The one drive `target` names: a letter ("D", "D:"), a device (/dev/...), a share source
    (//host/share), a mount point (/run/media/...), or its key / label.  (drive, error)."""
    t = (target or "").strip()
    if not t:
        return None, "no drive named"
    if len(t) <= 2 and t[0].isalpha() and t[1:] in ("", ":"):
        hits = [d for d in drives if d.get("letter") == t[0].upper()]
    elif t.startswith("/dev/"):
        hits = [d for d in drives if d.get("dev") == t]
    elif t.startswith("//"):
        hits = [d for d in drives if d["key"] == t or d.get("dev") == t]
    elif t.startswith("/"):
        rt = os.path.realpath(t)
        hits = [d for d in drives if d["key"] == t or (d.get("mount") and os.path.realpath(d["mount"]) == rt)]
    else:
        hits = [d for d in drives if d["key"] == t or d.get("uuid") == t or d.get("label") == t or d.get("fs_label") == t]
    if not hits:
        return None, "no drive matches %r" % target
    if len(hits) > 1:
        return None, "%r matches more than one drive (%s): name it by its mount point or device" % (
            target, ", ".join(d.get("dev") or d["key"] for d in hits))
    return hits[0], None


def set_drive_letter(cfg, target, letter, swap=False):
    """Give the drive `target` names the letter (None = no letter).  Changes cfg["letters"] only
    (the caller saves).  When `swap=True` and another non-system drive holds `letter`, the two
    swap letters in one step.  (entry, None) or (None, the reason it was refused)."""
    local, network = list_drives(cfg, unlettered=True)
    drives = local + network
    d, err = find_drive(drives, target)
    if d is None:
        return None, err
    if d["key"] == "/" or d.get("kind") == "os":
        if letter == "C":
            return letter_entry(d), None
        return None, "C: is the system drive and keeps its letter"
    if letter == "C":
        return None, "C: is the system drive's letter"
    old_letter = d.get("letter")
    if letter is not None:
        other = next((o for o in drives if o is not d and o.get("letter") == letter), None)
        if other is not None:
            if not swap:
                return None, "The drive letter %s: is in use by %s" % (letter, other.get("label") or other["key"])
            if other["key"] == "/" or other.get("kind") == "os":
                return None, "C: is the system drive's letter"
            cfg["letters"][other["key"]] = old_letter or NO_LETTER
        for k, v in list(cfg["letters"].items()):     # an absent drive that had it gets a new one when it is back
            if v == letter and k != d["key"] and (not swap or other is None or k != other["key"]):
                del cfg["letters"][k]
    cfg["letters"][d["key"]] = letter or NO_LETTER
    local, network = list_drives(cfg, unlettered=True)
    new = next((x for x in local + network if x["key"] == d["key"]), d)
    return letter_entry(new), None


NTFS_TYPES = ("ntfs", "ntfs3", "ntfs-3g", "fuseblk")
NTFS_NOTE_STATES = ("hibernated", "unclean", "dirty")
NTFS_RO_OPTIONS = [{"fstype": "ntfs", "options": "ro"}, {"options": "ro"}]


def ntfs_state(target):
    """Disk Management's read-only hook for an unclean/hibernated NTFS volume (Fast Startup /
    hibernation, not shut down cleanly, marked dirty): `nfua-diskmgmt --ntfs-state DRIVE --json`
    through nfua_common.apps.  Returns its JSON dict, or None (no such volume, the tool missing,
    any failure: quiet)."""
    if not target:
        return None
    try:
        from nfua_common import apps
        argv = apps.run_args("nfua-diskmgmt", "--ntfs-state", target, "--json")
    except Exception:
        return None
    if not argv:
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            return None
        d = json.loads(r.stdout)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def open_diskmgmt_properties(target):
    """Open Disk Management's Properties of a partition (Check/Repair and Mount options)."""
    if not target:
        return False
    try:
        from nfua_common import apps
        argv = apps.run_args("nfua-diskmgmt", "--properties", target)
    except Exception:
        argv = None
    return bool(argv) and _spawn(argv, cwd=HOME)


def ntfs_repair(target):
    """Open Disk Management's Properties of the volume (its Check and Repair...)."""
    return open_diskmgmt_properties(target)


def _hibernation_error(text):
    return bool(re.search(r"hibernat|unclean|not cleanly|fast start|windows is hibernated", text or "", re.I))


def mount_ntfs(d):
    """Mount an unmounted NTFS drive the way Disk Management says (read-only when hibernated or
    not cleanly shut down).  Returns (path, error, state dict or None)."""
    info = ntfs_state(d.get("dev"))
    options = info.get("mount_options") if info else None
    if not isinstance(options, list) or not options:
        options = [{}]
    err = None
    for opt in options:
        path, err = mount_drive(d["dev"], opt or {})
        if path:
            return path, None, info
    if _hibernation_error(err):              # still refused for hibernation: read-only then
        for opt in NTFS_RO_OPTIONS:
            path, e2 = mount_drive(d["dev"], opt)
            if path:
                return path, None, info
    return None, err, info


def mount_drive(dev, opt=None):
    """Mount an unmounted partition through udisks.  Returns (path, error).  `opt`: a udisks
    Mount option dict {"fstype": ..., "options": ...} (Disk Management's mount_options)."""
    args = ["udisksctl", "mount", "-b", dev]
    if opt and opt.get("fstype"):
        args += ["-t", str(opt["fstype"])]
    if opt and opt.get("options"):
        args += ["-o", str(opt["options"])]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except Exception as e:
        return None, str(e)
    m = re.search(r" at (.+?)\.?\s*$", r.stdout.strip())
    if r.returncode == 0 and m:
        return m.group(1), None
    return None, (r.stderr or r.stdout).strip() or "Could not mount the drive."


def unmount_drive(drive):
    dev = drive.get("dev")
    try:
        if drive.get("kind") == "optical":
            if drive.get("mounted") and dev:
                r = subprocess.run(["udisksctl", "unmount", "-b", dev],
                                   capture_output=True, text=True, timeout=30)
                if r.returncode != 0:
                    return (r.stderr or r.stdout).strip()
            return eject_optical(drive)
        r = subprocess.run(["udisksctl", "unmount", "-b", dev],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return (r.stderr or r.stdout).strip()
        if drive["kind"] == "usb" and drive.get("parent"):
            subprocess.run(["udisksctl", "power-off", "-b", drive["parent"]],
                           capture_output=True, text=True, timeout=30)
    except Exception as e:
        return str(e)
    return None


def eject_optical(drive):
    """Pop an optical drive tray (mounted or empty)."""
    dev = drive.get("dev")
    if not dev:
        return "No device path."
    try:
        r = subprocess.run(["eject", dev], capture_output=True, text=True, timeout=20)
        if r.returncode == 0:
            return None
        return (r.stderr or r.stdout).strip() or "Could not eject the optical drive."
    except FileNotFoundError:
        return "The eject utility is not installed."
    except Exception as e:
        return str(e)


_CRITICAL_HANDLE_NAMES = frozenset({
    "xfce4-session", "xfwm4", "lightdm", "systemd", "systemd-logind", "dbus-daemon",
    "xorg", "xorg.bin", "init", "login", "sshd", "pipewire", "wireplumber", "pulseaudio",
    "gvfsd", "gvfsd-fuse", "xsecurelock", "nfua-explorer", "nfua-taskbar",
    "nfua-desktop", "nfua-lockscreen",
})


def _read_proc_info(pid):
    """Return (comm, starttime_str) from /proc/<pid>, or (None, None) if gone/unreadable."""
    try:
        comm = open("/proc/%d/comm" % pid, encoding="utf-8", errors="replace").read().strip()
        stat_txt = open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace").read()
        after = stat_txt.rsplit(")", 1)[1].split()
        starttime = after[19] if len(after) > 19 else ""
        return comm, starttime
    except (OSError, IndexError, ValueError):
        return None, None


def _uid_to_name(uid_str):
    try:
        import pwd
        return pwd.getpwuid(int(uid_str)).pw_name
    except Exception:
        return uid_str


def find_open_handles(target, run_cmd=None, mount_eject=False):
    """Inspect processes holding open handles under `target` via lsof / fuser.
    Returns [{"pid": int, "comm": str, "user": str, "starttime": str}]."""
    if not target:
        return []
    runner = run_cmd or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=8,
                                                     stdin=subprocess.DEVNULL))
    abs_target = os.path.abspath(target)
    found = {}
    is_dedicated_mount = False
    try:
        norm = os.path.realpath(abs_target)
        is_dedicated_mount = (
            bool(mount_eject)
            and norm not in ("/", os.path.realpath(HOME))
            and (run_cmd is not None or os.path.ismount(norm))
        )
    except OSError:
        norm = abs_target

    try:
        lsof_cmd = ["lsof", "-F", "pcuLn"] + (["+f"] if is_dedicated_mount else []) + ["--", abs_target]
        r = runner(lsof_cmd)
        if getattr(r, "returncode", 1) in (0, 1) and getattr(r, "stdout", ""):
            cur = None
            for line in r.stdout.splitlines():
                if line.startswith("p"):
                    try:
                        pid = int(line[1:])
                    except ValueError:
                        cur = None
                        continue
                    cur = found.setdefault(pid, {"pid": pid, "comm": "", "user": "", "starttime": ""})
                elif cur is not None and line.startswith("c"):
                    cur["comm"] = line[1:]
                elif cur is not None and line.startswith("L"):
                    cur["user"] = line[1:]
                elif cur is not None and line.startswith("u") and not cur["user"]:
                    cur["user"] = _uid_to_name(line[1:])
    except Exception:
        pass
    if not found:
        try:
            # psmisc fuser rejects "--"; abs_target always starts with "/" preventing option injection
            fuser_cmd = ["fuser", "-m", abs_target] if is_dedicated_mount else ["fuser", abs_target]
            r = runner(fuser_cmd)
            if getattr(r, "returncode", 1) == 0:
                out = "\n".join(x for x in (getattr(r, "stdout", "") or "", getattr(r, "stderr", "") or "") if x)
                for line in out.splitlines():
                    # fuser writes "<path>:  1234c 5678m"; never scan digits before ":" (like /media/1000/)
                    body = line.split(":", 1)[1] if ":" in line else line
                    for tok in re.findall(r"(?<![/\d])(\d+)(?=[cmrfe]|\s|$)", body):
                        pid = int(tok)
                        if pid not in found:
                            found[pid] = {"pid": pid, "comm": "", "user": "", "starttime": ""}
        except Exception:
            pass
    my_pid = os.getpid()
    found.pop(my_pid, None)
    out_list = list(found.values())
    for item in out_list:
        comm, starttime = _read_proc_info(item["pid"])
        if not item["comm"]:
            item["comm"] = comm or ("PID %d" % item["pid"])
        item["starttime"] = starttime or ""
    out_list.sort(key=lambda x: (x["comm"].lower(), x["pid"]))
    return out_list


def terminate_handle_pids(pids, force=False, kill_fn=None, expected_starttimes=None, proc_info_fn=None):
    """Send SIGTERM (or SIGKILL when force=True) to explicit PIDs after guarding critical names
    and verifying /proc/<pid> starttime/comm (fail closed).  Returns {pid: error_or_None}."""
    import devices
    import signal
    sig = signal.SIGKILL if force else signal.SIGTERM
    if kill_fn is None and devices.in_test():
        return {int(p): "Refused real kill in test mode" for p in pids}
    sender = kill_fn or os.kill
    reader = proc_info_fn or _read_proc_info
    exp_map = expected_starttimes or {}
    res = {}
    for pid in pids:
        try:
            pid_i = int(pid)
        except (TypeError, ValueError):
            continue
        if pid_i <= 1 or pid_i == os.getpid():
            res[pid_i] = "Protected process"
            continue
        comm, starttime = reader(pid_i)
        if not comm:
            res[pid_i] = "Process exited or unreadable"
            continue
        if comm.lower() in _CRITICAL_HANDLE_NAMES:
            res[pid_i] = "Protected system process (%s)" % comm
            continue
        exp_st = exp_map.get(pid_i)
        if exp_st and starttime != exp_st:
            res[pid_i] = "Process PID was reused"
            continue
        try:
            sender(pid_i, sig)
            res[pid_i] = None
        except OSError as e:
            res[pid_i] = str(e)
    return res


# --------------------------------------------------------------------------
# Folder listing
# --------------------------------------------------------------------------

class Entry:
    __slots__ = ("name", "path", "is_dir", "size", "mtime", "type", "link", "icon", "_nat_key")

    def __init__(self, name, path, is_dir, size, mtime, link=False, type_=None, icon_=None):
        self.name, self.path, self.is_dir = name, path, is_dir
        self.size, self.mtime, self.link = size, mtime, link
        self.type = type_ or type_name(name, is_dir)
        self.icon = icon_ or icon_name_for(path, is_dir)
        self._nat_key = None

    @property
    def hidden(self):
        return self.name.startswith(".")


def natural_key_of(e):
    k = getattr(e, "_nat_key", None)
    if k is None:
        k = natural_key(e.name)
        try:
            e._nat_key = k
        except AttributeError:
            pass
    return k


def make_entry(path, de=None):
    name = os.path.basename(path.rstrip("/")) or path
    try:
        if de is not None:
            link = de.is_symlink()
            is_dir = de.is_dir()
            st = de.stat()
        else:
            link = os.path.islink(path)
            st = os.stat(path)
            is_dir = stat.S_ISDIR(st.st_mode)
        return Entry(name, path, is_dir, 0 if is_dir else st.st_size, st.st_mtime, link)
    except OSError:  # broken link, vanished file
        return Entry(name, path, False, 0, 0, True)


def list_dir(path):
    """List a folder.  Raises OSError; meant to be called off the UI thread."""
    out = []
    with os.scandir(path) as it:
        for de in it:
            out.append(make_entry(de.path, de))
    return out


def list_subdirs(path, show_hidden=False):
    out = []
    try:
        with os.scandir(path) as it:
            for de in it:
                try:
                    if de.is_dir() and (show_hidden or not de.name.startswith(".")):
                        out.append(de.path)
                except OSError:
                    pass
    except OSError:
        pass
    out.sort(key=lambda p: natural_key(os.path.basename(p)))
    return out


def unique_path(folder, name):
    """'New folder' -> 'New folder (2)' ... first name that is free."""
    cand = os.path.join(folder, name)
    if not os.path.lexists(cand):
        return cand
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    i = 2
    while True:
        cand = os.path.join(folder, f"{stem} ({i})" + (("." + ext) if ext else ""))
        if not os.path.lexists(cand):
            return cand
        i += 1


_RENAMEAT2 = []


def rename_noreplace(src, dst):
    """os.rename that never replaces what is at dst (FileExistsError instead): renameat2 with
    RENAME_NOREPLACE; where the kernel or the file system cannot do that, a check just before."""
    if not _RENAMEAT2:
        try:
            _RENAMEAT2.append(ctypes.CDLL(None, use_errno=True).renameat2)
        except (OSError, AttributeError):
            _RENAMEAT2.append(None)
    fn = _RENAMEAT2[0]
    if fn is not None:
        if fn(-100, os.fsencode(src), -100, os.fsencode(dst), 1) == 0:      # AT_FDCWD, RENAME_NOREPLACE
            return
        e = ctypes.get_errno()
        if e not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
            raise OSError(e, os.strerror(e), src, None, dst)
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), dst)
    os.rename(src, dst)


def is_case_only_rename(src, target):
    """True when `target` already exists solely because of case-insensitive lookup of `src`
    itself (FAT32/exFAT/NTFS/SMB), never when `target` is another file or separate hardlink."""
    s_name = os.path.basename(src)
    t_name = os.path.basename(target)
    if s_name == t_name or s_name.casefold() != t_name.casefold():
        return False
    try:
        st_src = os.lstat(src)
        st_dst = os.lstat(target)
    except OSError:
        return False
    if not os.path.samestat(st_src, st_dst):
        return False
    try:
        with os.scandir(os.path.dirname(src) or ".") as it:
            return not any(de.name == t_name for de in it)
    except OSError:
        return False


def rename_pairs(pairs, tag=None):
    """Batch rename [(old, new)] in two steps (each item first to a free hidden name, then to its
    new name), so a name that moves to another item's old name does not collide.  Nothing is
    ever replaced: when an item cannot take its new name it goes back to its old one, and when
    that name is taken by now (another item of the batch got it) it keeps a free name beside it
    ("x (2)") instead of overwriting anything.  Returns (done [(old, new)], errors)."""
    tag = tag or "%d" % os.getpid()
    done, errors, temps = [], [], []
    for o, n in pairs:
        t = os.path.join(os.path.dirname(o), f".nfxren-{tag}-{len(temps)}")
        try:
            rename_noreplace(o, t)
            temps.append((o, t, n))
        except OSError as ex:
            errors.append(f"{os.path.basename(o)}: {ex.strerror or ex}")
    for o, t, n in temps:
        try:
            rename_noreplace(t, n)
            done.append((o, n))
            continue
        except OSError as ex:
            why = ex.strerror or str(ex)
        try:
            rename_noreplace(t, o)
            errors.append(f"{os.path.basename(o)}: {why}")
        except OSError:
            try:
                alt = unique_path(os.path.dirname(o), os.path.basename(o))
                rename_noreplace(t, alt)
                errors.append(f"{os.path.basename(o)}: {why}; its old name is taken now, so it is "
                              f"called '{os.path.basename(alt)}'")
            except OSError as ex2:
                errors.append(f"{os.path.basename(o)}: {why}; it is kept as '{os.path.basename(t)}' "
                              f"({ex2.strerror or ex2})")
    return done, errors


def copy_name(folder, name, is_dir):
    """'a.txt' -> 'a - Copy.txt' -> 'a - Copy (2).txt'."""
    stem, ext = (name, "") if is_dir else os.path.splitext(name)
    if not stem:
        stem, ext = name, ""
    return unique_path(folder, f"{stem} - Copy{ext}")


class SearchThread(QThread):
    found = pyqtSignal(list)

    def __init__(self, roots, query, show_hidden, parent=None):
        super().__init__(parent)
        self.roots, self.query, self.show_hidden = roots, query.strip().lower(), show_hidden
        self.stop = False
        self.count = 0

    def run(self):
        q = self.query
        wild = any(c in q for c in "*?")
        batch, last = [], time.time()
        stack = list(reversed(self.roots))
        while stack and not self.stop and self.count < 20000:
            folder = stack.pop()
            try:
                with os.scandir(folder) as it:
                    for de in it:
                        if self.stop:
                            return
                        name = de.name
                        if not self.show_hidden and name.startswith("."):
                            continue
                        low = name.lower()
                        if fnmatch.fnmatchcase(low, q) if wild else q in low:
                            batch.append(make_entry(de.path, de))
                            self.count += 1
                        try:
                            if de.is_dir(follow_symlinks=False):
                                stack.append(de.path)
                        except OSError:
                            pass
            except OSError:
                continue
            if batch and (len(batch) >= 200 or time.time() - last > 0.25):
                self.found.emit(batch)
                batch, last = [], time.time()
        if batch and not self.stop:
            self.found.emit(batch)


# --------------------------------------------------------------------------
# Copy / move / delete / zip in the background
# --------------------------------------------------------------------------

# (NTFS_TYPES, the NTFS file system names, is defined once, with the drive code above: a second
# set here used to replace it and dropped "ntfs-3g")
# Read-only NTFS folders opened by running jobs: folder -> [original mode, jobs using it].
# Shared, so a job never relocks a folder another job is still writing into.
_UNLOCKED = {}
_UNLOCK_LOCK = threading.Lock()

# sync_file_range(2): start / wait for writeback of part of a file (not in Python's os)
_SFR_WAIT_BEFORE, _SFR_WRITE, _SFR_WAIT_AFTER = 1, 2, 4
try:
    _libc = ctypes.CDLL(None, use_errno=True)
    _sfr = _libc.sync_file_range
    _sfr.argtypes = (ctypes.c_int, ctypes.c_longlong, ctypes.c_longlong, ctypes.c_uint)
    _sfr.restype = ctypes.c_int
except (OSError, AttributeError):
    _sfr = None
try:
    _syncfs = _libc.syncfs                  # syncfs(2): write out one file system
    _syncfs.argtypes = (ctypes.c_int,)
    _syncfs.restype = ctypes.c_int
except (NameError, AttributeError):
    _syncfs = None


def sync_fs(path):
    """Write everything cached for the file system holding path to the disk."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        if _syncfs is None:
            os.sync()
        elif _syncfs(fd) != 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))
    finally:
        os.close(fd)


def sync_range(fd, offset, length, flags):
    if _sfr is None:
        raise OSError(errno.ENOSYS, "sync_file_range not available")
    if _sfr(fd, offset, length, flags) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def desktop_is(name):
    """True when XDG_CURRENT_DESKTOP names this desktop ("XFCE")."""
    return name.upper() in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")


def _first(*cmds, cwd=None):
    """Start the first of these commands whose program is installed."""
    for cmd in cmds:
        if shutil.which(cmd[0]) and _spawn(cmd, cwd=cwd):
            return True
    return False


def open_settings():
    """The desktop's settings app."""
    return _first(["xfce4-settings-manager"])


def _app_args(name, *args):
    """[another app's command, *args] through nfua_common.apps (its new name, else its old one), or
    None.  Inside a test harness a command of the account's real ~/.local/bin is never used: a
    test starts stand-ins only (the real Settings, Computer Management ... count as not installed)."""
    try:
        from nfua_common import apps, paths
        argv = apps.run_args(name, *args)
        if argv and paths.in_test():
            import pwd
            real_bin = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "bin") + os.sep
            if os.path.realpath(argv[0]).startswith(real_bin) or argv[0].startswith(real_bin):
                return None
        return argv
    except Exception:
        return None


def _command(name):
    """Another app's command (nfua_common.apps: its new name first, else its old one), or ""."""
    a = _app_args(name)
    return a[0] if a else ""


SYSTEM_PAGE = ""     # tests: a stand-in; else Settings (This PC > Properties: its --system page), found when used
COMPMGMT = ""        # tests: a stand-in; else Computer Management (This PC > Manage), found when used


def system_page():
    return SYSTEM_PAGE or _command("nfua-settings")


def compmgmt():
    return COMPMGMT or _command("nfua-compmgmt")


def pick_folder(parent, title, start=None):
    """Select Folder through the shell's own dialog (nfua_common.qt.filedialog: the file chooser
    portal = nfua-filedialog in its own process, Qt's dialog only when there is no portal).
    "" when cancelled."""
    try:
        from nfua_common.qt import filedialog
    except ImportError:                        # an older library
        from PyQt6.QtWidgets import QFileDialog
        return QFileDialog.getExistingDirectory(parent, title, start or HOME)
    return filedialog.folder(parent, title, folder=start or HOME) or ""


def pick_file(parent, title, start=None, filters=None):
    """Open (one file) through the shell's own dialog, as pick_folder.  "" when cancelled."""
    try:
        from nfua_common.qt import filedialog
    except ImportError:
        from PyQt6.QtWidgets import QFileDialog
        return QFileDialog.getOpenFileName(parent, title, start or HOME, filters or "")[0]
    return filedialog.open(parent, title, folder=start or HOME, filters=filters) or ""


def format_target(d):
    """What Disk Management is told for a drive: its device, else its mount point."""
    return d.get("dev") or d.get("mount") or ""


def format_plan(d):
    """Disk Management's answer for "Format..." on this drive (nfua-diskmgmt --plan format X
    --json: allowed / tier / reason; read only, nothing is sent), or None while Disk Management is
    missing or did not answer (the item is left out then)."""
    if not d or d.get("network") or d.get("device") or d.get("mapped"):
        return None
    target = format_target(d)
    argv = _app_args("nfua-diskmgmt", "--plan", "format", target, "--json") if target else None
    if not argv:
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=4, stdin=subprocess.DEVNULL)
        plan = json.loads(r.stdout)
    except Exception:
        return None
    if not isinstance(plan, dict):
        return None
    plan.setdefault("allowed", not plan.get("refused"))
    return plan


def format_drive(d):
    """Open Disk Management's Format dialog for this one volume (its own process, its tier rules
    and warnings).  Waits for it (call off the GUI thread); returns None or the refusal line."""
    argv = _app_args("nfua-diskmgmt", "--format", format_target(d))
    if not argv:
        return "Disk Management is not installed."
    try:
        r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    except OSError as ex:
        return str(ex)
    if r.returncode == 0:
        return None
    lines = [l for l in (r.stderr or "").splitlines() if l.strip()]
    return lines[-1] if lines else "The drive could not be formatted."


USB_IMAGE_EXT = (".iso", ".img")


def usbwriter_args(path):
    """nfua-usbwriter FILE for an .iso / .img, or None (another type, or the writer missing)."""
    if not path.lower().endswith(USB_IMAGE_EXT):
        return None
    return _app_args("nfua-usbwriter", path)


def is_wireguard_conf(path):
    """True when PATH is a regular .conf file that looks like a WireGuard config (bounded read)."""
    if not path or not path.lower().endswith(".conf"):
        return False
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > 1024 * 1024:
            return False
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(16384)
    except OSError:
        return False
    return "[Interface]" in head and "PrivateKey" in head


def vpn_import_args(path):
    """[nfua-network, --import-vpn, FILE] for .ovpn or WireGuard .conf, or None."""
    if not path:
        return None
    low = path.lower()
    if not (low.endswith(".ovpn") or is_wireguard_conf(path)):
        return None
    return _app_args("nfua-network", "--import-vpn", path)


def play_event_sound(event="empty_trash"):
    """Play an event sound non-blockingly via nfua-sound --play <event>; safe no-op if unavailable."""
    if not event:
        return False
    argv = _app_args("nfua-sound", "--play", event)
    if not argv:
        return False
    headless = (os.environ.get("QT_QPA_PLATFORM") == "offscreen"
                or (not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")))
    if headless and argv[0].startswith(("/usr/", "/bin/")):
        return False
    return _spawn(argv, cwd=HOME)


def cleanup_args(mount):
    """[nfua-cleanup, --drive, mount] for a drive's "Disk Cleanup", or None when Disk Cleanup is
    not installed (found the one way: nfua_common.apps, new name or old)."""
    if not mount:
        return None
    try:
        from nfua_common import apps
        return apps.run_args("nfua-cleanup", "--drive", mount)
    except Exception:                       # an older library without apps
        return None


def can_clean(d):
    """Disk Cleanup is offered for a mounted local drive while nfua-cleanup is installed."""
    return bool(d and d.get("mounted") and d.get("mount") and not d.get("network") and cleanup_args(d["mount"]))


def disk_cleanup(mount):
    """Disk Cleanup for that drive: its own process."""
    argv = cleanup_args(mount)
    return bool(argv) and _spawn(argv, cwd=HOME)


def can_manage():
    """This PC > Manage is offered only while Computer Management is installed."""
    c = compmgmt()
    return bool(c) and os.access(c, os.X_OK)


def open_manage():
    """This PC > Manage: Computer Management, its own process (on demand)."""
    return can_manage() and _spawn([compmgmt()], cwd=HOME)


def system_info():
    """The "System" page (This PC > Properties): the classic Control Panel page of the
    Settings app (its own window, single instance); xfce4-about when that is not installed."""
    page = system_page()
    if page and os.access(page, os.X_OK) and _spawn([page, "--system"]):
        return True
    return _first(["xfce4-about"])


def fs_type(path):
    """File system type of the mount holding path ('' if unknown)."""
    try:
        real = os.path.realpath(path)
        best, kind = "", ""
        with open("/proc/self/mounts") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                mp = parts[1].replace("\\040", " ").replace("\\011", "\t").replace("\\134", "\\")
                if (real == mp or real.startswith(mp.rstrip("/") + "/")) and len(mp) >= len(best):
                    best, kind = mp, parts[2]
        return kind
    except OSError:
        return ""


class Cancelled(Exception):
    pass


class MountBoundaryError(OSError):
    """Raised when a delete or move encounters a mounted filesystem boundary."""


def _rm_path(fn, path, onexc):
    try:
        fn(path)
    except OSError as exc:
        if onexc is not None:
            onexc(fn, path, exc)
        else:
            raise


_OCTAL_ESC = re.compile(r"\\([0-7]{3})")
MOUNTINFO = "/proc/self/mountinfo"


def _mount_points():
    """Set of exact mountpoint paths (and their realpaths) from /proc/self/mountinfo."""
    mounts = set()
    try:
        with open(MOUNTINFO, encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 5:
                    continue
                mp = os.path.normpath(_OCTAL_ESC.sub(lambda m: chr(int(m.group(1), 8)), parts[4]))
                mounts.add(mp)
                try:
                    mounts.add(os.path.realpath(mp))
                except OSError:
                    pass
    except OSError:
        pass
    return mounts


def _is_mount(path, mounts=None):
    """True if non-symlink path is a mountpoint by /proc/self/mountinfo or os.path.ismount."""
    np = os.path.normpath(path)
    if os.path.ismount(np):
        return True
    if mounts is None:
        mounts = _mount_points()
    if np in mounts:
        return True
    parent = os.path.dirname(np)
    if parent and parent != np:
        try:
            rp = os.path.join(os.path.realpath(parent), os.path.basename(np))
            if rp in mounts or os.path.ismount(rp):
                return True
        except OSError:
            pass
    return False


def safe_rmtree(root, onexc=None):
    """Device-fenced recursive remove using dir_fd + O_NOFOLLOW: never follows symlinks and
    never crosses into a mounted filesystem (st_dev != root_dev, /proc/self/mountinfo, or
    os.path.ismount) for directories or bind-mounted files. Siblings outside any submount are
    deleted; the submount and its ancestors up to `root` are kept, and MountBoundaryError is raised."""
    clean = os.path.normpath(root.rstrip("/") or "/")
    try:
        root_st = os.lstat(clean)
    except OSError as exc:
        if onexc is not None:
            onexc(os.lstat, clean, exc)
            return
        raise
    if stat.S_ISLNK(root_st.st_mode):
        _rm_path(os.unlink, clean, onexc)
        return
    mounts = _mount_points()
    if _is_mount(clean, mounts):
        raise MountBoundaryError(errno.EXDEV, f"Skipped mounted filesystem: {clean}", clean)
    if not stat.S_ISDIR(root_st.st_mode):
        _rm_path(os.unlink, clean, onexc)
        return

    open_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        root_fd = os.open(clean, open_flags)
    except PermissionError as exc:
        if onexc is None:
            raise
        onexc(os.open, clean, exc)
        root_fd = os.open(clean, open_flags)
    except OSError as exc:
        if onexc is not None:
            onexc(os.open, clean, exc)
            return
        raise

    skipped_mounts = []
    root_kept = False
    try:
        fd_st = os.fstat(root_fd)
        root_dev = fd_st.st_dev
        if fd_st.st_dev != root_st.st_dev or _is_mount(clean, mounts):
            raise MountBoundaryError(errno.EXDEV, f"Skipped mounted filesystem: {clean}", clean)

        def _open_sub(name, parent_fd, full_path):
            try:
                return os.open(name, open_flags, dir_fd=parent_fd)
            except PermissionError as exc:
                if onexc is None:
                    raise
                onexc(os.open, full_path, exc)
                return os.open(name, open_flags, dir_fd=parent_fd)

        def _scan_fd(fd, dirpath):
            try:
                with os.scandir(fd) as it:
                    return list(it)
            except PermissionError as exc:
                if onexc is None:
                    raise
                onexc(os.scandir, dirpath, exc)
                with os.scandir(fd) as it:
                    return list(it)

        def _unlink_at(name, parent_fd, full_path):
            def _do(_p=None):
                os.unlink(name, dir_fd=parent_fd)

            try:
                _do()
            except OSError as exc:
                if onexc is not None:
                    onexc(_do, full_path, exc)
                else:
                    raise

        def _rmdir_at(name, parent_fd, full_path):
            def _do(_p=None):
                os.rmdir(name, dir_fd=parent_fd)

            try:
                _do()
            except OSError as exc:
                if onexc is not None:
                    onexc(_do, full_path, exc)
                else:
                    raise

        def _walk_fd(fd, dirpath):
            kept = False
            entries = _scan_fd(fd, dirpath)
            for entry in entries:
                entry_path = os.path.join(dirpath, entry.name)
                try:
                    if entry.is_symlink():
                        _unlink_at(entry.name, fd, entry_path)
                        continue
                    st = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                except OSError as exc:
                    if exc.errno == errno.ENOENT:
                        continue
                    if onexc is not None:
                        onexc(os.lstat, entry_path, exc)
                        continue
                    raise
                if stat.S_ISLNK(st.st_mode):
                    _unlink_at(entry.name, fd, entry_path)
                    continue
                if st.st_dev != root_dev or _is_mount(entry_path, mounts):
                    skipped_mounts.append(entry_path)
                    kept = True
                    continue
                if stat.S_ISDIR(st.st_mode):
                    try:
                        sub_fd = _open_sub(entry.name, fd, entry_path)
                    except OSError as exc:
                        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                            try:
                                cur_st = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                            except OSError as st_exc:
                                if st_exc.errno == errno.ENOENT:
                                    continue
                                raise
                            if not stat.S_ISDIR(cur_st.st_mode):
                                if stat.S_ISLNK(cur_st.st_mode) or (
                                    cur_st.st_dev == root_dev and not _is_mount(entry_path, mounts)
                                ):
                                    _unlink_at(entry.name, fd, entry_path)
                                else:
                                    skipped_mounts.append(entry_path)
                                    kept = True
                                continue
                        if exc.errno == errno.ENOENT:
                            continue
                        raise
                    sub_kept = False
                    try:
                        sub_st = os.fstat(sub_fd)
                        if sub_st.st_dev != root_dev or _is_mount(entry_path, mounts):
                            skipped_mounts.append(entry_path)
                            sub_kept = True
                        else:
                            sub_kept = _walk_fd(sub_fd, entry_path)
                    finally:
                        os.close(sub_fd)
                    if sub_kept:
                        kept = True
                    else:
                        _rmdir_at(entry.name, fd, entry_path)
                else:
                    _unlink_at(entry.name, fd, entry_path)
            return kept

        root_kept = _walk_fd(root_fd, clean)
    finally:
        os.close(root_fd)

    if not root_kept:
        _rm_path(os.rmdir, clean, onexc)

    if skipped_mounts:
        raise MountBoundaryError(
            errno.EXDEV,
            f"Skipped mounted filesystem: {', '.join(skipped_mounts)}",
            skipped_mounts[0],
        )


class FileJob(QThread):
    """mode: copy | move | trash | delete | zip | unzip"""
    progress = pyqtSignal(float, str, str)   # fraction (-1 = unknown), headline, detail
    conflict = pyqtSignal(str, str)          # source, destination -> answer()
    finished_job = pyqtSignal(list, list)    # created paths, error strings

    VERBS = {"copy": "Copying", "move": "Moving", "trash": "Recycling", "delete": "Deleting",
             "zip": "Compressing", "unzip": "Extracting"}

    def __init__(self, mode, sources, dest=None, parent=None):
        super().__init__(parent)
        self.mode, self.sources, self.dest = mode, list(sources), dest
        self.cancelled = False
        self.errors, self.created = [], []
        self.created_mtimes = {}
        self.no_undo = False
        self.arc = {}            # options of an "unzip" job (see _run_unzip)
        self.targets = []        # unzip: the folder each archive went into
        self.pairs = []          # (source, destination) of each top-level item, for Undo
        self.started = time.time()
        self._ev = threading.Event()
        self._answer = None
        self._always = None
        self.total = self.done = 0
        self.items_total = self.items_done = 0   # files (copy/move) or entries (trash/delete)
        self.by_bytes = mode in ("copy", "move", "zip", "unzip")
        self.cur_name = ""
        self.paused = False      # set from the UI; the worker waits in _check()
        self.asking = False      # a Replace or Skip question is on screen
        self.measured = False    # total / items_total are final (counting phase over)
        self.write_step_mb = 64     # see WRITE_STEPS / WRITE_DEPTHS; the copy window
        self.write_depth = 3        # may change both while the copy runs (64 MB x 3 chosen
                                    # 2026-11-11: as fast as bigger steps on SATA, flattest graph)
        # move between drives: originals are deleted only after their copies are on disk,
        # in batches (FLUSH_FILES / FLUSH_BYTES); False = delete each right after copying
        self.flush_moves = True
        self._pending, self._pending_dirs, self._pending_bytes = [], [], 0
        self._pace_queue, self._pace_inflight = [], []
        self._pace_bytes = self._pace_inflight_bytes = 0
        self._late, self._netdev = [], {}      # network copies whose times are set later
        self._late_cv, self._late_busy = threading.Condition(), 0
        self._unlocked = {}      # read-only NTFS folders opened for this job -> their old mode
        self._wchecked = set()
        self._last_emit = 0.0
        self._t0 = time.time()

    # ---- conversation with the UI thread
    def answer(self, choice, always=False):
        if always:
            self._always = choice
        self._answer = choice
        self._ev.set()

    def cancel(self):
        self.cancelled = True
        self.paused = False
        self._answer = "skip"
        self._ev.set()

    def _ask(self, src, dst):
        if self._always:
            return self._always
        self._ev.clear()
        self.asking = True
        self.conflict.emit(src, dst)
        while not self._ev.wait(0.25):          # cancel() sets the event; this also covers a
            if self.cancelled:                  # cancel that raced with the clear() above
                break
        self.asking = False
        self._check()
        return self._answer

    def _check(self):
        while self.paused and not self.cancelled:
            time.sleep(0.05)
        if self.cancelled:
            raise Cancelled()

    def _tick(self, name, force=False):
        self.cur_name = name
        now = time.time()
        if not force and now - self._last_emit < 0.05:
            return
        self._last_emit = now
        frac = (self.done / self.total) if self.total else -1.0
        speed = self.done / max(now - self._t0, 0.001)
        detail = f"Name: {name}"
        if self.mode in ("copy", "move", "zip", "unzip") and self.total:
            detail += f"\nItems remaining: {fmt_size(max(self.total - self.done, 0))}   Speed: {fmt_size(speed)}/s"
        self.progress.emit(frac, self.headline(), detail)

    def headline(self):
        n = len(self.sources)
        what = f"{n} item{'s' if n != 1 else ''}"
        verb = self.VERBS[self.mode]
        if self.mode in ("copy", "move") and self.sources:
            src = os.path.basename(os.path.dirname(self.sources[0])) or "/"
            dst = os.path.basename(self.dest.rstrip("/")) or "/"
            return f"{verb} {what} from {src} to {dst}"
        return f"{verb} {what}"

    # ---- helpers
    def _writable(self, folder):
        """Folder read-only attributes are treated as special markers on NTFS, which Linux's ntfs3
        turns into 'no write permission'.  Let the job write there: clear it for the job's
        lifetime, _relock() puts it back."""
        folder = folder or "/"
        if folder in self._wchecked:
            return
        self._wchecked.add(folder)
        with _UNLOCK_LOCK:
            try:
                held = _UNLOCKED.get(folder)
                if held is not None:               # another job opened it: share it
                    held[1] += 1
                    self._unlocked[folder] = held[0]
                    return
                if os.access(folder, os.R_OK | os.W_OK | os.X_OK):
                    return
                st = os.stat(folder)
                if st.st_uid != os.getuid() or not stat.S_ISDIR(st.st_mode) or fs_type(folder) not in NTFS_TYPES:
                    return
                os.chmod(folder, stat.S_IMODE(st.st_mode) | stat.S_IRWXU)
                _UNLOCKED[folder] = [stat.S_IMODE(st.st_mode), 1]
                self._unlocked[folder] = stat.S_IMODE(st.st_mode)
            except OSError:
                pass

    def _relock(self):
        with _UNLOCK_LOCK:
            for folder in reversed(list(self._unlocked)):
                held = _UNLOCKED.get(folder)
                if held is None:
                    continue
                held[1] -= 1
                if held[1] <= 0:                   # the last job using it: put the flag back
                    del _UNLOCKED[folder]
                    try:
                        os.chmod(folder, held[0])
                    except OSError:
                        pass
            self._unlocked.clear()

    def _measure(self, paths, skip_mounts=False, mounts=None):
        """Total bytes of paths; the number of files is kept in self._counted."""
        total = files_n = 0
        if skip_mounts and mounts is None:
            mounts = _mount_points()
        for p in paths:
            self._check()
            try:
                st_p = os.lstat(p)
                if stat.S_ISDIR(st_p.st_mode):
                    if skip_mounts and _is_mount(p, mounts):
                        continue
                    root_dev = st_p.st_dev if skip_mounts else None
                    for root, dirs, files in os.walk(p):
                        self._check()
                        if skip_mounts:
                            for d in list(dirs):
                                sub = os.path.join(root, d)
                                try:
                                    st = os.lstat(sub)
                                except OSError:
                                    continue
                                if not stat.S_ISLNK(st.st_mode) and (st.st_dev != root_dev or _is_mount(sub, mounts)):
                                    dirs.remove(d)
                            for f in list(files):
                                sub = os.path.join(root, f)
                                try:
                                    st = os.lstat(sub)
                                except OSError:
                                    continue
                                if not stat.S_ISLNK(st.st_mode) and (st.st_dev != root_dev or _is_mount(sub, mounts)):
                                    files.remove(f)
                        files_n += len(files)
                        for f in files:
                            try:
                                total += os.lstat(os.path.join(root, f)).st_size
                            except OSError:
                                pass
                else:
                    if skip_mounts and not stat.S_ISLNK(st_p.st_mode) and _is_mount(p, mounts):
                        continue
                    total += st_p.st_size
                    files_n += 1
            except OSError:
                pass
        self._counted = files_n
        return total

    COPY_CHUNK = 16 * 1024 * 1024     # kernel copy step (progress / cancel granularity)
    STEADY_MIN = 32 * 1024 * 1024     # files this big are paced within the file; smaller ones across files
    STEADY_WINDOW = 64 * 1024 * 1024  # ... in steps of this size
    # How big files reach the disk (both switchable while copying):
    #   write_step_mb  size of each step sent to the disk; 0 = Linux's own RAM write cache
    #                  (fast start, then stalls; up to ~20 % of RAM unwritten);
    #                  -1 = plain copier: plain read/write in 512 KB blocks, RAM cache
    #   write_depth    steps being written at once before the copy waits for the oldest
    #                  (1 = wait for the previous step; RAM held <= step x (depth + 1))
    FLUSH_FILES, FLUSH_BYTES = 500, 256 << 20   # batch for flush_moves

    def _moved(self, src, dst, size):
        """src was copied to dst on another drive; delete it now or after the next flush."""
        if not self.flush_moves:
            self._writable(os.path.dirname(src))
            os.unlink(src)
            return
        self._pending.append((src, os.path.dirname(dst)))
        self._pending_bytes += size
        if len(self._pending) >= self.FLUSH_FILES or self._pending_bytes >= self.FLUSH_BYTES:
            self._flush_moved()

    def _flush_moved(self):
        """Put the copies of the pending moves on disk, then delete their originals
        (and the emptied source folders).  If the copies can't be flushed, the
        originals stay: the move then left a copy, never a loss."""
        files, dirs = self._pending, self._pending_dirs
        self._pending, self._pending_dirs, self._pending_bytes = [], [], 0
        if not files and not dirs:
            return
        if files:
            done = set()
            try:
                for _, folder in files:
                    dev = os.stat(folder).st_dev
                    if dev not in done:
                        done.add(dev)
                        sync_fs(folder)
            except OSError as e:
                self.errors.append(f"The copies could not be written to the disk ({e.strerror or e}); "
                                   f"{len(files)} original(s) were kept")
                return
        for src, _ in files:
            try:
                self._writable(os.path.dirname(src))
                os.unlink(src)
            except OSError as e:
                self.errors.append(f"{src}: copied, but the original could not be deleted: {e.strerror or e}")
        for d in dirs:
            try:
                self._writable(os.path.dirname(d))
                os.rmdir(d)
            except OSError:
                pass

    WRITE_STEPS = (64, 128, 256, 512, 1024, 0, -1)
    PLAIN_CHUNK = 512 * 1024          # small blocks, like most file managers: copy_file_range
                                      # in 512 KB within one file system, read/write 512 KB across
    WRITE_DEPTHS = (1, 2, 3, 4, 5, 6, 7, 8)
    READ_CHUNK = 4 * 1024 * 1024      # fallback read/write step
    _NO_CFR = {errno.EXDEV, errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EBADF,
               errno.ETXTBSY, errno.EPERM}

    def _effective_window(self, step):
        base = self.STEADY_WINDOW
        if base == 64 * 1024 * 1024:
            mem = mem_total_bytes()
            if mem > 0:
                base = min(base, max(16 * 1024 * 1024, mem // 128))
        return max(1, base * step // 64)

    @staticmethod
    def _close_pace_item(fi_d, fo_d, drop_cache=True):
        if drop_cache:
            for fd in (fo_d, fi_d):
                try:
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                except OSError:
                    pass
        for fd in (fo_d, fi_d):
            try:
                os.close(fd)
            except OSError:
                pass

    def _pace_add(self, fi, fo, size, net):
        """Pace smaller files across the job by cumulative bytes written so multi-file copies
        cannot fill the page cache unbounded."""
        step = self.write_step_mb
        if step <= 0 or _sfr is None or size <= 0:
            return
        try:
            fi_d = fcntl.fcntl(fi, fcntl.F_DUPFD_CLOEXEC, 0)
            try:
                fo_d = fcntl.fcntl(fo, fcntl.F_DUPFD_CLOEXEC, 0)
            except BaseException:
                os.close(fi_d)
                raise
        except OSError:
            return
        self._pace_queue.append((fi_d, fo_d, size, net))
        self._pace_bytes += size
        window = self._effective_window(step)
        depth = max(1, min(8, self.write_depth))
        if self._pace_bytes >= window:
            while self._pace_queue:
                q_fi, q_fo, q_sz, q_net = self._pace_queue.pop(0)
                self._pace_bytes = max(0, self._pace_bytes - q_sz)
                if not q_net:
                    try:
                        sync_range(q_fo, 0, q_sz, _SFR_WRITE)
                    except OSError as e:
                        if e.errno not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.ESPIPE):
                            self._close_pace_item(q_fi, q_fo, drop_cache=False)
                            raise
                        self._close_pace_item(q_fi, q_fo, drop_cache=True)
                        continue
                self._pace_inflight.append((q_fi, q_fo, q_sz, q_net))
                self._pace_inflight_bytes += q_sz
        while len(self._pace_queue) > 24:
            q_fi, q_fo, q_sz, _q_net = self._pace_queue.pop(0)
            self._pace_bytes = max(0, self._pace_bytes - q_sz)
            self._close_pace_item(q_fi, q_fo, drop_cache=True)
        while self._pace_inflight and (self._pace_inflight_bytes > window * depth or len(self._pace_inflight) > 24):
            o_fi, o_fo, o_sz, o_net = self._pace_inflight.pop(0)
            self._pace_inflight_bytes = max(0, self._pace_inflight_bytes - o_sz)
            try:
                if not o_net:
                    try:
                        sync_range(o_fo, 0, o_sz, _SFR_WAIT_BEFORE | _SFR_WRITE | _SFR_WAIT_AFTER)
                    except OSError as e:
                        if e.errno not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.ESPIPE):
                            raise
            finally:
                self._close_pace_item(o_fi, o_fo, drop_cache=True)

    def _drain_pace(self, wait=True):
        while self._pace_inflight:
            o_fi, o_fo, o_sz, o_net = self._pace_inflight.pop(0)
            self._pace_inflight_bytes = max(0, self._pace_inflight_bytes - o_sz)
            try:
                if wait and not o_net and self.write_step_mb > 0 and _sfr is not None:
                    try:
                        sync_range(o_fo, 0, o_sz, _SFR_WAIT_BEFORE | _SFR_WRITE | _SFR_WAIT_AFTER)
                    except OSError as e:
                        if e.errno not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.ESPIPE):
                            raise
            finally:
                self._close_pace_item(o_fi, o_fo, drop_cache=True)
        while self._pace_queue:
            q_fi, q_fo, q_sz, _q_net = self._pace_queue.pop(0)
            self._pace_bytes = max(0, self._pace_bytes - q_sz)
            self._close_pace_item(q_fi, q_fo, drop_cache=True)

    def _copy_data(self, fi, fo, size, name, sparse=False, net=False):
        """Copy everything from fd fi to fd fo.  copy_file_range first: the kernel moves
        the data (no copy through Python; a server-side copy within one SMB share);
        plain read/write when the file system can't (measured 2026-11-11: sendfile is
        no faster, and slower from ntfs3).
        sparse=True: the source has holes (VM disks, half-downloaded torrents); only
        its data is copied and the holes are recreated, like cp does."""
        use_cfr = hasattr(os, "copy_file_range")
        copied = 0                 # bytes handled so far = current offset in both files
        buf = view = None
        # Steady write: without it Linux keeps up to ~20 % of RAM (11 GB here) of the
        # copy unwritten, so a big copy first races at read speed, then stalls while
        # the kernel flushes, and pushes everything else out of the page cache.  Here
        # each window is sent to the disk right away (in the background), the one
        # before it is waited for, and both copies of it are dropped from RAM.
        # write_step_mb / write_depth are read on every step: the window can change them live.
        steady = size >= self.STEADY_MIN and _sfr is not None
        plain_hinted = False
        kicked = 0                 # writeback started up to here
        pending = []               # windows being written, oldest first: (offset, length)
        seg_end = 0                # sparse: end of the data segment being copied
        while True:
            self._check()
            limit = None
            if sparse:
                if copied >= seg_end:              # find the next piece of real data
                    try:
                        data = os.lseek(fi, copied, os.SEEK_DATA)
                    except OSError as e:
                        if e.errno != errno.ENXIO:     # file system can't tell: plain copy
                            sparse = False
                            os.lseek(fi, copied, os.SEEK_SET)
                            continue
                        data = -1                      # only a hole is left
                    if data < 0:
                        end = os.fstat(fi).st_size
                        if end > copied:
                            self.done += end - copied
                            copied = end
                        os.ftruncate(fo, copied)       # a hole at the end: just set the size
                        break
                    if data > copied:                  # a hole: skip it in both files
                        self.done += data - copied
                        copied = data
                        os.lseek(fo, copied, os.SEEK_SET)
                    seg_end = os.lseek(fi, copied, os.SEEK_HOLE)
                    os.lseek(fi, copied, os.SEEK_SET)
                    if seg_end <= copied:              # file changed under us: plain copy
                        sparse = False
                        continue
                limit = seg_end - copied
            n = 0
            plain = self.write_step_mb < 0
            if plain and not plain_hinted:              # tell the kernel both files go in order
                plain_hinted = True
                for fd in (fi, fo):
                    try:
                        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_SEQUENTIAL)
                    except OSError:
                        pass
            if use_cfr:                               # KIO in one file system: the same, 512 KB steps
                chunk = self.PLAIN_CHUNK if plain else self.COPY_CHUNK
                try:
                    n = os.copy_file_range(fi, fo, chunk if limit is None else min(chunk, limit))
                except OSError as e:
                    if e.errno not in self._NO_CFR:
                        raise
                    use_cfr = False
                    continue
                if n == 0 and copied < size:      # some file systems report 0 instead of failing
                    use_cfr = False
                    continue
            else:                                     # across file systems (KIO: 512 KB blocks)
                chunk = self.PLAIN_CHUNK if plain else self.READ_CHUNK
                if buf is None or len(buf) != chunk:
                    buf = bytearray(chunk)
                    view = memoryview(buf)
                n = os.readv(fi, [buf if limit is None or limit >= chunk else view[:limit]])
                off = 0
                while off < n:
                    off += os.write(fo, view[off:n])
            if n == 0:
                break
            copied += n
            self.done += n
            step = self.write_step_mb
            if steady and step > 0:
                window = self._effective_window(step)
                depth = max(1, min(8, self.write_depth))
                if copied - kicked >= window:
                    try:
                        sync_range(fo, kicked, copied - kicked, _SFR_WRITE)     # start, don't wait
                        pending.append((kicked, copied - kicked))
                        kicked = copied
                        while len(pending) > depth:                           # wait for the oldest
                            o, ln = pending.pop(0)
                            sync_range(fo, o, ln, _SFR_WAIT_BEFORE | _SFR_WRITE | _SFR_WAIT_AFTER)
                            os.posix_fadvise(fo, o, ln, os.POSIX_FADV_DONTNEED)
                            os.posix_fadvise(fi, o, ln, os.POSIX_FADV_DONTNEED)
                    except OSError as e:
                        if e.errno not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.ESPIPE):
                            raise                  # a real write error (EIO, ENOSPC...): fail the file
                        steady = False         # file system can't: plain copy from here on
            self._tick(name)
        if steady and self.write_step_mb > 0:
            # The last windows are still on their way: wait for them, so "done" means the
            # whole big file is on the disk and a write error in the tail is not missed
            # (a move across drives deletes the source right after this).
            # Not on a network share: there each window is already sent when sync_range
            # returns, and fdatasync becomes an SMB FLUSH that makes the other PC write
            # the whole file to its own disk first (~4.5 s per 1 GB file on the 2nd PC,
            # the "stops after each file" of 2026-11-12); errors still come at close().
            try:
                if not net:
                    os.fdatasync(fo)
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.ENOSYS, errno.EROFS):
                    raise
            for fd in (fo, fi):
                try:
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                except OSError:
                    pass

    @staticmethod
    def _copy_meta(fi, fo, st, net=False):
        """Permissions, xattrs (Explorer tags live there) and times, like shutil.copystat.
        net: the copy is on a network share.  Its times are then set later by the caller
        (_late_time): setting them on a file with unsent data makes the client send the
        whole file and wait for the server (~30 ms a file on the SMB share, the "pause
        after every file"), and SMB overwrote them at close anyway.  The share fixes the
        mode itself (file_mode=), so only a read-only source is passed on."""
        mode = stat.S_IMODE(st.st_mode)
        if st.st_uid != os.geteuid():       # like cp -p: a copy of somebody else's setuid /
            mode &= ~(stat.S_ISUID | stat.S_ISGID)   # setgid program must not keep those bits
        try:
            if not net or not mode & stat.S_IWUSR:
                os.fchmod(fo, mode)
        except OSError:
            pass
        try:
            for k in os.listxattr(fi):
                try:
                    os.setxattr(fo, k, os.getxattr(fi, k))
                except OSError:
                    pass
        except OSError:
            pass
        if net:
            return
        try:
            os.utime(fo, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass

    LATE_AFTER = 2.0       # s: by then the share's client has sent the data (closetimeo=1)

    def _on_net(self, fd, folder):
        dev = os.fstat(fd).st_dev
        net = self._netdev.get(dev)
        if net is None:
            net = self._netdev[dev] = fs_type(folder) in NET_FS
        return net

    def _late_time(self, path, st):
        self._late.append((time.monotonic(), path, (st.st_atime_ns, st.st_mtime_ns)))
        self._apply_late()

    def _apply_late(self, final=False):
        """Set the times of network copies written LATE_AFTER seconds ago, on a helper
        thread so the copy never waits for the share (final: all the rest, and wait
        until they are done; waiting for the newest to age first measured slower)."""
        late = self._late
        now = time.monotonic()
        n = 0
        for t, _, _ in late:
            if not final and now - t < self.LATE_AFTER:
                break
            n += 1
        if n and (final or self._late_busy == 0):     # one helper at a time takes all due
            due = late[:n]
            del late[:n]
            with self._late_cv:
                self._late_busy += 1
            threading.Thread(target=self._set_times_bg, args=(due,), daemon=True,
                             name="nfxtimes").start()
        if final:
            # The newest copy's time can block for seconds while the other PC is still
            # writing it to its disk: wait a moment, then let it finish on its own.
            with self._late_cv:
                self._late_cv.wait_for(lambda: self._late_busy == 0, timeout=1.0)

    def _set_times_bg(self, items):
        try:
            self._set_times(items)
        finally:
            with self._late_cv:
                self._late_busy -= 1
                self._late_cv.notify_all()

    @staticmethod
    def _set_times(items):
        for _, path, ns in items:
            try:
                os.utime(path, ns=ns, follow_symlinks=False)
            except OSError:
                pass

    @staticmethod
    def _part_name(dst):
        """Hidden temporary name next to dst.  Short and random: '.<name>.nfxpart' would
        be too long for names near the 255-byte limit."""
        return os.path.join(os.path.dirname(dst), "." + os.urandom(6).hex() + ".nfxpart")

    def _copy_file(self, src, dst, st=None, replace=False):
        """Copy one file, symlink or named pipe to dst.  replace=False: dst must not exist
        (FileExistsError tells the caller to ask).  replace=True: the copy is written
        next to dst and renamed over it at the end, so a cancelled or failed copy
        leaves the old file untouched."""
        if st is None:
            st = os.lstat(src)
        name = os.path.basename(src)
        self._writable(os.path.dirname(dst))
        if not stat.S_ISREG(st.st_mode):
            # Never open these: opening a named pipe blocks until somebody writes to it
            # (the job would hang and could not even be cancelled), a device has no end.
            if stat.S_ISLNK(st.st_mode):
                target = os.readlink(src)
                make = lambda p: os.symlink(target, p)
            elif stat.S_ISFIFO(st.st_mode):
                make = lambda p: os.mkfifo(p, stat.S_IMODE(st.st_mode))
            else:
                kind = "socket" if stat.S_ISSOCK(st.st_mode) else "device"
                raise OSError(f"it is a {kind}, not a file, and can't be copied")
            if replace:
                tmp = self._part_name(dst)
                make(tmp)
                try:
                    os.replace(tmp, dst)
                except BaseException:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                    raise
            else:
                make(dst)
            self.items_done += 1
            return
        out = self._part_name(dst) if replace else dst
        # O_NOFOLLOW / O_NONBLOCK + the check below: if the file is swapped for a symlink
        # or a pipe after the lstat, the open fails or returns at once instead of
        # following the link or hanging.
        fi = os.open(src, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fi).st_mode):
                raise OSError("it changed while copying and is no longer a regular file")
            fcntl.fcntl(fi, fcntl.F_SETFL, fcntl.fcntl(fi, fcntl.F_GETFL) & ~os.O_NONBLOCK)
            sparse = st.st_size - st.st_blocks * 512 >= 1 << 20      # at least 1 MiB of holes
            fo = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            try:
                net = self._on_net(fo, os.path.dirname(dst))
                self._copy_data(fi, fo, st.st_size, name, sparse, net)
                self._copy_meta(fi, fo, st, net)
                if self.write_step_mb > 0 and _sfr is not None and st.st_size < self.STEADY_MIN and st.st_size > 0:
                    self._pace_add(fi, fo, st.st_size, net)
                fo, fd = -1, fo
                os.close(fd)            # network shares report delayed write errors here
            except BaseException:
                if fo >= 0:
                    try:
                        os.close(fo)
                    except OSError:
                        pass
                try:
                    os.unlink(out)      # never leave a half-written file behind
                except OSError:
                    pass
                raise
        finally:
            os.close(fi)
        if replace:
            try:
                os.replace(out, dst)
            except BaseException:
                try:
                    os.unlink(out)
                except OSError:
                    pass
                raise
        if net:
            self._late_time(dst, st)
        self.items_done += 1

    def _record(self, src, dst, new):
        """For Undo: dst holds what this job put there.  Only a path the job newly made goes
        into self.created (Undo of a copy sends it to the Recycle Bin); a replaced file is only
        a move pair (Undo of a move puts it back)."""
        if new:
            self.created.append(dst)
        self.pairs.append((src, dst))

    def _transfer(self, src, dst, move, top=False, kind=None, rec=False, src_dev=None, mounts=None):
        """Copy or move src to the exact path dst, merging folders.
        kind: 'dir' / 'other' when the caller already knows (from scandir), else None.
        rec: record the result for Undo (self._record), only once the item has really
        arrived and only what this job made: never a skipped conflict, never an existing
        folder merged into (its new items are recorded one by one instead), never after an
        exception (the item never arrived, and dst may be someone else's)."""
        self._check()
        if mounts is None:
            mounts = _mount_points()
        st = os.lstat(src)
        kind = "dir" if stat.S_ISDIR(st.st_mode) else "other"
        if move and not stat.S_ISLNK(st.st_mode):
            if (src_dev is not None and st.st_dev != src_dev) or _is_mount(src, mounts):
                raise MountBoundaryError(errno.EXDEV, f"Skipped mounted filesystem: {src}", src)
        if kind == "dir":
            cur_dev = st.st_dev if src_dev is None else src_dev
            merge = os.path.lexists(dst)
            if merge:
                if os.path.islink(dst) or not os.path.isdir(dst):
                    raise OSError(f"A file named '{os.path.basename(dst)}' is in the way")
                if os.path.samefile(src, dst):     # reached through a symlinked path
                    raise OSError("The source and the destination are the same folder")
            self._writable(os.path.dirname(dst))
            if move and not os.path.lexists(dst):
                self._writable(os.path.dirname(src))
                if src in self._sizes:
                    size, count = self._sizes[src], self._counts.get(src, 0)
                else:                              # a subfolder moved whole during a merge
                    size, count = self._measure([src], skip_mounts=True, mounts=mounts), self._counted
                try:
                    os.rename(src, dst)
                    self.done += size
                    self.items_done += count
                    if rec:
                        self._record(src, dst, True)
                    return True
                except OSError:
                    pass
            try:
                fd = os.open(src, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    st = os.lstat(src)
                    if not stat.S_ISDIR(st.st_mode):
                        kind = "other"
                    else:
                        raise
                else:
                    raise
            if kind == "dir":
                try:
                    fd_st = os.fstat(fd)
                    if move and ((src_dev is not None and fd_st.st_dev != src_dev) or _is_mount(src, mounts)):
                        raise MountBoundaryError(errno.EXDEV, f"Skipped mounted filesystem: {src}", src)
                    with os.scandir(fd) as it:
                        entries = [(de.name, "dir" if de.is_dir(follow_symlinks=False) else "other") for de in it]
                finally:
                    os.close(fd)
                os.makedirs(dst, exist_ok=True)
                if os.path.islink(dst):
                    raise OSError(f"A file named '{os.path.basename(dst)}' is in the way")
                if not merge and rec:            # a folder this job made: its content is all ours
                    self._record(src, dst, True)
                ok = True
                for n, k in entries:
                    try:
                        if not self._transfer(os.path.join(src, n), os.path.join(dst, n), move, kind=k,
                                              rec=rec and merge, src_dev=cur_dev, mounts=mounts):
                            ok = False
                    except Cancelled:
                        raise
                    except Exception as e:
                        ok = False
                        self.errors.append(f"{os.path.join(src, n)}: {e}")
                try:
                    shutil.copystat(src, dst)
                except OSError:
                    pass
                if move and ok:
                    if self._pending or self._pending_dirs:   # its files are deleted at the next flush
                        self._pending_dirs.append(src)
                        return True
                    self._writable(os.path.dirname(src))
                    try:
                        os.rmdir(src)
                    except OSError:
                        pass
                return ok
        replace = False
        if move:
            exists = os.path.lexists(dst)
        else:
            try:                                  # common case: no conflict, one open
                self._copy_file(src, dst, st)
                if rec:
                    self._record(src, dst, True)
                return True
            except FileExistsError:
                exists = True
        if exists:
            # a folder in the way: asked too, but it can only be skipped or kept beside
            # (the question shows just those two; "Replace" from "do this for all" -> error)
            if not (os.path.isdir(dst) and not os.path.islink(dst)):
                try:
                    same = os.path.samefile(src, dst)  # same file via a symlinked path or a hard link
                except OSError:
                    same = False
                if same:
                    raise OSError("The source and the destination are the same file")
            choice = self._ask(src, dst)
            if choice == "skip":
                self.done += st.st_size
                self.items_done += 1
                return False
            if choice == "keep":
                dst = unique_path(os.path.dirname(dst), os.path.basename(dst))
                exists = False
            elif os.path.isdir(dst) and not os.path.islink(dst):
                raise OSError(f"A folder named '{os.path.basename(dst)}' is in the way")
            else:
                replace = True
        if move:
            self._writable(os.path.dirname(src))
            self._writable(os.path.dirname(dst))
            try:
                os.replace(src, dst)
                self.done += st.st_size
                self.items_done += 1
                self._tick(os.path.basename(src))
                if rec:
                    self._record(src, dst, not exists)
                return True
            except OSError:
                pass
        self._copy_file(src, dst, st, replace=replace)
        if move:
            self._moved(src, dst, st.st_size)
        if rec:
            self._record(src, dst, not exists)
        return True

    # ---- modes
    def _run_transfer(self, move):
        dest = self.dest
        self._sizes, self._counts = {}, {}
        todo = []
        real_dest = os.path.realpath(dest)
        for src in self.sources:
            src = src.rstrip("/") or "/"
            name = os.path.basename(src)
            # by real location: a folder reached through a symlink and the folder itself are the same
            same_folder = os.path.realpath(os.path.dirname(src)) == real_dest
            if move and same_folder:
                continue
            if same_folder:
                dst = copy_name(dest, name, os.path.isdir(src))
            else:
                dst = os.path.join(dest, name)
            real_src = os.path.realpath(src)
            src_prefix = real_src.rstrip(os.sep) + os.sep
            if os.path.isdir(src) and not os.path.islink(src):
                bad_sub = False
                for cand in (real_dest, os.path.realpath(dst)):
                    if cand == real_src or cand.startswith(src_prefix):
                        bad_sub = True
                        break
                if bad_sub:
                    self.errors.append(f"{name}: The destination folder is a subfolder of the source folder.")
                    continue
            todo.append((src, dst))
        self.progress.emit(-1.0, self.headline(), "Calculating...")
        mounts = _mount_points()
        for src, _ in todo:
            self._sizes[src] = self._measure([src], skip_mounts=move, mounts=mounts)
            self._counts[src] = self._counted
        self.total = sum(self._sizes.values())
        self.items_total = sum(self._counts.values())
        self.measured = True
        self._t0 = time.time()
        try:
            for src, dst in todo:
                try:
                    self._transfer(src, dst, move, top=True, rec=True, mounts=mounts)
                except Cancelled:
                    raise
                except Exception as e:
                    self.errors.append(f"{os.path.basename(src)}: {e}")
        finally:                     # also on cancel: what was fully copied is finished
            self._drain_pace(wait=not self.cancelled)
            self._apply_late(final=True)
            if self._pending or self._pending_dirs:
                self._flush_moved()

    def _run_trash(self):
        self.total = self.items_total = len(self.sources)
        self.measured = True
        for i in range(0, len(self.sources), 50):
            self._check()
            chunk = self.sources[i:i + 50]
            for p in chunk:
                self._writable(os.path.dirname(p.rstrip("/")))
            self._tick(os.path.basename(chunk[0]), True)
            r = subprocess.run(["gio", "trash", "--"] + chunk, capture_output=True, text=True)
            if r.returncode != 0:
                for p in chunk:
                    if os.path.lexists(p):
                        self.errors.append(f"{os.path.basename(p)}: could not be moved to the Recycle Bin")
            self.done += len(chunk)
            self.items_done = self.done

    def _run_delete(self):
        self.total = self.items_total = len(self.sources)
        self.measured = True
        for p in self.sources:
            self._check()
            self._tick(os.path.basename(p), True)
            self._writable(os.path.dirname(p.rstrip("/")))
            try:
                def unlock_retry(fn, path, exc):
                    if not isinstance(exc, PermissionError):
                        raise exc
                    if fn in (os.open, os.scandir):
                        self._writable(path)
                        return
                    self._writable(os.path.dirname(path))
                    if fn is os.rmdir or fn is os.unlink or getattr(fn, "__qualname__", "").startswith("safe_rmtree."):
                        fn(path)
                    else:
                        raise exc
                safe_rmtree(p, onexc=unlock_retry)
            except Exception as e:
                self.errors.append(f"{os.path.basename(p)}: {e}")
            self.done += 1
            self.items_done = self.done

    def _run_zip(self):
        self.total = self._measure(self.sources)
        self.items_total = self._counted
        self.measured = True
        self._t0 = time.time()
        self._writable(os.path.dirname(self.dest))
        # only the archive this job really wrote (create_zip picks a free name when dest is
        # taken; a failure leaves nothing): never a file that was there before
        self.created.append(archive.create_zip(self, self.sources, self.dest))

    def _run_unzip(self):
        """self.arc: how = "folder" (into <dest>/<archive name>, Extract All default),
        "smart" (Extract here: a new folder in dest, archive.here_target says which) or
        "exact" (straight into dest); members / strip / pwd as archive.extract_zip takes them."""
        opts = getattr(self, "arc", None) or {}
        self.no_undo = (opts.get("undo") is False)
        how = opts.get("how", "folder")
        self._writable(self.dest)
        self._t0 = time.time()
        for src in self.sources:
            self._check()
            target, made, strip = self.dest, [], opts.get("strip", "")
            if how == "smart":
                target, strip = archive.here_target(archive.inspect(src, opts.get("pwd"))["entries"], self.dest,
                                                    os.path.basename(src), unique_path)
                made = [target]
            elif how == "folder":
                target = os.path.join(self.dest, archive.stem(os.path.basename(src)))
                if os.path.lexists(target) and (os.path.islink(target) or not os.path.isdir(target)):
                    target = unique_path(self.dest, os.path.basename(target))
                made = [target]
            elif how == "exact":
                if os.path.islink(target):
                    raise OSError(f"A file named '{os.path.basename(target)}' is in the way")
            target_existed = os.path.lexists(target)
            if made and not target_existed:
                self.created.extend(made)
            self.targets.append(target)
            new_items = [] if (target_existed or how == "exact") else None
            archive.extract(self, src, target, opts.get("members"), opts.get("pwd"), strip,
                            allow_bomb=bool(opts.get("allow_bomb")), created_out=new_items)
            if how == "exact" and not target_existed and os.path.lexists(target):
                self.created.append(target)
            elif new_items and (how != "exact" or target_existed):
                self.created.extend(new_items)

    def run(self):
        set_idle_io_priority(10)
        try:
            if self.mode in ("copy", "move"):
                self._run_transfer(self.mode == "move")
            elif self.mode == "trash":
                self._run_trash()
            elif self.mode == "delete":
                self._run_delete()
            elif self.mode == "zip":
                self._run_zip()
            elif self.mode == "unzip":
                self._run_unzip()
        except Cancelled:
            pass
        except Exception as e:
            self.errors.append(str(e))
        finally:
            self._drain_pace(wait=False)
            self._relock()
        if not self.no_undo and self.created:
            mtimes = {}
            for p in self.created:
                try:
                    st = os.lstat(p)
                    if stat.S_ISREG(st.st_mode):
                        mtimes[p] = st.st_mtime_ns
                except OSError:
                    pass
            self.created_mtimes = mtimes
        self.finished_job.emit(self.created, self.errors)


def _net_mount_roots():
    """Set of mounted network filesystem roots from /proc/self/mounts."""
    out = set()
    for mp, (_src, fs) in _mounted_table().items():
        if fs in NET_FS or fs == "autofs":
            out.add(os.path.normpath(mp))
    return out


def _is_skipped_stats_path(path, net_mounts):
    np = os.path.normpath(path)
    if np in ("/proc", "/sys", "/dev") or np.startswith(("/proc/", "/sys/", "/dev/")):
        return True
    for m in net_mounts:
        if np == m or np.startswith(m.rstrip("/") + "/"):
            return True
    return False


def _wait_if_fullscreen(stop=None):
    while is_fullscreen_active():
        if _stop_requested(stop):
            return True
        if isinstance(stop, threading.Event):
            stop.wait(0.25)
        else:
            time.sleep(0.25)
    return _stop_requested(stop)


def folder_stats(paths, stop=None):
    """(bytes, files, folders) below the given paths.
    `stop` may be a threading.Event / StopEvent or a legacy list flag.
    Bounded to each top-level folder's st_dev, skips /proc, /sys, /dev, and network paths,
    runs with idle worker priority, and pauses while a fullscreen app/game is active."""
    set_idle_io_priority(19)
    size = files = folders = 0
    net_mounts = _net_mount_roots()
    mounts = _mount_points()
    for p in paths:
        if _stop_requested(stop) or _wait_if_fullscreen(stop):
            return size, files, folders
        if _is_skipped_stats_path(p, net_mounts):
            continue
        try:
            st_p = os.lstat(p)
            if stat.S_ISDIR(st_p.st_mode) and not stat.S_ISLNK(st_p.st_mode):
                root_dev = st_p.st_dev
                for root, dirs, names in os.walk(p):
                    if _stop_requested(stop) or _wait_if_fullscreen(stop):
                        return size, files, folders
                    kept_dirs = []
                    for d in dirs:
                        sub = os.path.join(root, d)
                        if _is_skipped_stats_path(sub, net_mounts):
                            continue
                        try:
                            st_d = os.lstat(sub)
                        except OSError:
                            continue
                        if stat.S_ISLNK(st_d.st_mode):
                            continue
                        if st_d.st_dev != root_dev or sub in mounts or os.path.normpath(sub) in mounts:
                            continue
                        kept_dirs.append(d)
                    dirs[:] = kept_dirs
                    folders += len(kept_dirs)
                    files += len(names)
                    for n in names:
                        if _stop_requested(stop):
                            return size, files, folders
                        try:
                            st_n = os.lstat(os.path.join(root, n))
                            if stat.S_ISLNK(st_n.st_mode) or st_n.st_dev == root_dev:
                                size += st_n.st_size
                        except OSError:
                            pass
            else:
                size += st_p.st_size
                files += 1
        except OSError:
            pass
    return size, files, folders


# --------------------------------------------------------------------------
# Launching things
# --------------------------------------------------------------------------

def _spawn(args, cwd=None):
    try:
        subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except Exception:
        return False


_SKIP_RECENT = set()


def record_recent_file(path):
    """Record an opened local file in freedesktop recently-used.xbel via nfua_common.recent."""
    if not path or not os.path.isfile(path):
        return False
    try:
        from nfua_common import recent
        return bool(recent.record(path, app_name="nfua-explorer"))
    except Exception:
        return False


def open_file(path, record=True):
    cwd = os.path.dirname(path) or None
    gio = shutil.which("gio")
    ok = bool(gio and _spawn([gio, "open", path], cwd=cwd))
    if not ok:
        ok = _spawn(["xdg-open", path], cwd=cwd)
    if ok and record and path not in _SKIP_RECENT:
        record_recent_file(path)
    return ok


def open_terminal(path):
    """A terminal window in path: xfce4-terminal, else the system's default terminal."""
    return _first(["xfce4-terminal", "--working-directory", path], ["x-terminal-emulator"], cwd=path)


def _desktop_file(app_id):
    dirs = [os.path.join(HOME, ".local/share")] + \
        os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    for d in dirs:
        p = os.path.join(d, "applications", app_id)
        if os.path.isfile(p):
            return p
    return None


def apps_for(mime):
    """[(name, desktop file path)] of the applications registered for a MIME type."""
    try:
        out = subprocess.run(["gio", "mime", mime], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return []
    apps, seen = [], set()
    for line in out.splitlines():
        app_id = line.strip()
        if not app_id.endswith(".desktop") or app_id in seen:
            continue
        seen.add(app_id)
        path = _desktop_file(app_id)
        if not path:
            continue
        name = None
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for l in f:
                    if l.startswith("Name=") and name is None:
                        name = l[5:].strip()
                    if l.startswith("NoDisplay=true"):
                        pass
        except OSError:
            continue
        apps.append((name or app_id[:-8], path))
    return apps[:12]


def launch_with(desktop_path, path):
    return _spawn(["gio", "launch", desktop_path, path])


def is_trusted_desktop(path):
    """True only for .desktop files inside standard trusted application dirs or directly on
    Desktop with an executable bit and owned by current uid or root."""
    if not path or not isinstance(path, str):
        return False
    try:
        rp = os.path.realpath(path)
        st = os.stat(rp)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    home = os.path.expanduser("~")
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    app_dirs = ["/usr/share/applications", "/usr/local/share/applications",
                os.path.join(data_home, "applications")]
    for d in os.environ.get("XDG_DATA_DIRS", "").split(":"):
        if d:
            app_dirs.append(os.path.join(d, "applications"))
    for ad in app_dirs:
        try:
            rad = os.path.realpath(ad)
            if os.path.commonpath([rad, rp]) == rad and rp != rad:
                return True
        except ValueError:
            continue
    desk_dirs = [os.path.join(home, "Desktop")]
    xdg_desk = os.environ.get("XDG_DESKTOP_DIR")
    if xdg_desk:
        desk_dirs.append(os.path.expanduser(xdg_desk))
    parent = os.path.dirname(rp)
    uid = os.geteuid()
    for dd in desk_dirs:
        try:
            if parent == os.path.realpath(dd):
                return bool(st.st_mode & 0o111) and st.st_uid in (uid, 0)
        except OSError:
            continue
    return False


def parse_desktop_entry(path):
    """Safely parse Type=, Name=, Exec=, and URL= from the [Desktop Entry] group of a .desktop file."""
    out = {"type": "", "name": "", "exec": "", "url": ""}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read(65536)
    except OSError:
        return out
    in_entry = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if in_entry:
                break
            in_entry = (line == "[Desktop Entry]")
            continue
        if not in_entry or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k in ("Type", "Name", "Exec", "URL"):
            key = k.lower()
            if not out[key]:
                out[key] = v.strip()
    return out


# --------------------------------------------------------------------------
# .AppImage support (R29)
# --------------------------------------------------------------------------

_APPIMAGE_SPAWN = None


def is_appimage_name(name):
    """True when `name` (filename or path) ends with .appimage (case-insensitive)."""
    if not name or not isinstance(name, str):
        return False
    base = os.path.basename(name.rstrip("/"))
    return len(base) > len(".appimage") and base.lower().endswith(".appimage")


def resolve_appimage(path):
    """Verify `path` is a regular .AppImage file (or safe symlink to one) and return
    (real_path, error_message). On failure returns (None, friendly_error)."""
    if not path or not isinstance(path, str) or not is_appimage_name(path):
        return None, "Not an AppImage file."
    name = os.path.basename(path.rstrip("/"))
    try:
        lst = os.lstat(path)
    except OSError as ex:
        return None, f"Cannot access {name}: {ex.strerror or ex}."
    if stat.S_ISDIR(lst.st_mode):
        return None, "Not an AppImage file."
    is_link = stat.S_ISLNK(lst.st_mode)
    if not is_link and not stat.S_ISREG(lst.st_mode):
        return None, f"Cannot run {name}: not a regular file."
    try:
        real = os.path.realpath(path)
        st = os.lstat(real)
    except OSError:
        if is_link:
            return None, f"Cannot run {name}: symbolic link target is missing or inaccessible."
        return None, f"Cannot access {name}: target is missing or inaccessible."
    if not stat.S_ISREG(st.st_mode):
        if is_link:
            return None, f"Cannot run {name}: symbolic link target is not a regular file."
        return None, f"Cannot run {name}: not a regular file."
    if not is_appimage_name(real):
        return None, (
            f"Refusing to run {name}: target is a non-AppImage file "
            f"({os.path.basename(real)})."
        )
    if st.st_uid not in (os.geteuid(), 0):
        return None, f"Refusing to run {name}: target is owned by another user."
    fence = exwire.env("FENCE")
    if fence:
        rf = os.path.realpath(fence)
        try:
            if os.path.commonpath([rf, real]) != rf:
                return None, f"Refusing to run {name}: target is outside the allowed folder."
        except ValueError:
            return None, f"Refusing to run {name}: target is outside the allowed folder."
    return real, ""


def is_appimage(path):
    """True when `path` is a regular .AppImage file (case-insensitive, non-dir, safe target)."""
    real, err = resolve_appimage(path)
    return bool(real) and not err


def is_noexec_mount(path):
    """True when `path` resides on a filesystem mounted with the noexec flag."""
    flag = getattr(os, "ST_NOEXEC", 0)
    if not flag:
        return False
    try:
        return bool(os.statvfs(path).f_flag & flag)
    except OSError:
        return False


def _fd_is_noexec(fd, path=None):
    """True when open file descriptor `fd` (or `path`) sits on a noexec mount."""
    flag = getattr(os, "ST_NOEXEC", 0)
    if not flag:
        return False
    try:
        if bool(os.fstatvfs(fd).f_flag & flag):
            return True
    except OSError:
        pass
    if path:
        return is_noexec_mount(path)
    return False


def _open_pinned_appimage(path, expected=None, check_noexec=True):
    """Resolve `path` and open the canonical target with O_NOFOLLOW|O_NONBLOCK, validating
    regular file, ownership, optional expected=(real, st_dev, st_ino), and noexec on the fd.
    Returns (fd, real, st, error_message)."""
    real, err = resolve_appimage(path)
    if err or not real:
        return None, None, None, err or "Not an AppImage file."
    name = os.path.basename(path.rstrip("/"))
    if expected is not None:
        exp_real, _exp_dev, _exp_ino = expected
        if real != exp_real:
            return None, None, None, (
                f"Refusing to run {name}: the file changed while waiting for confirmation."
            )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(real, flags)
    except OSError as ex:
        if ex.errno == errno.ELOOP:
            return None, None, None, f"Refusing to access {name}: target became a symbolic link."
        return None, None, None, f"Cannot access {name}: {ex.strerror or ex}."
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return None, None, None, f"Cannot run {name}: target is not a regular file."
        if st.st_uid not in (os.geteuid(), 0):
            os.close(fd)
            return None, None, None, f"Refusing to run {name}: target is owned by another user."
        if expected is not None:
            _exp_real, exp_dev, exp_ino = expected
            if (st.st_dev, st.st_ino) != (exp_dev, exp_ino):
                os.close(fd)
                return None, None, None, (
                    f"Refusing to run {name}: the file was replaced while waiting for confirmation."
                )
        if check_noexec and _fd_is_noexec(fd, real):
            os.close(fd)
            return None, None, None, _appimage_noexec_error(name)
    except OSError as ex:
        os.close(fd)
        return None, None, None, f"Cannot access {name}: {ex.strerror or ex}."
    return fd, real, st, ""


def is_appimage_executable(path):
    """True when `path` is a valid .AppImage file that can currently be executed."""
    fd, real, st, err = _open_pinned_appimage(path, check_noexec=True)
    if err or fd is None:
        return False
    try:
        if st.st_uid == os.geteuid() and not (st.st_mode & stat.S_IXUSR):
            return False
        return bool(st.st_mode & 0o111) and os.access(real, os.X_OK)
    finally:
        os.close(fd)


def appimage_info(path):
    """Return metadata dict for a .AppImage file: name, path, real, st_dev, st_ino,
    size, mode, executable, noexec, error."""
    name = os.path.basename(path.rstrip("/")) if isinstance(path, str) else ""
    info = {
        "name": name,
        "path": path or "",
        "real": "",
        "st_dev": None,
        "st_ino": None,
        "size": None,
        "mode": 0,
        "executable": False,
        "noexec": False,
        "error": "",
    }
    fd, real, st, err = _open_pinned_appimage(path, check_noexec=False)
    if err or fd is None:
        info["error"] = err or "Not an AppImage file."
        return info
    try:
        info["real"] = real
        info["st_dev"] = st.st_dev
        info["st_ino"] = st.st_ino
        info["size"] = st.st_size
        info["mode"] = stat.S_IMODE(st.st_mode)
        info["noexec"] = _fd_is_noexec(fd, real)
        if not info["noexec"]:
            uid_ok = (st.st_uid != os.geteuid()) or bool(st.st_mode & stat.S_IXUSR)
            info["executable"] = uid_ok and bool(st.st_mode & 0o111) and os.access(real, os.X_OK)
    finally:
        os.close(fd)
    return info


def _appimage_noexec_error(name):
    return (
        f"Cannot run {name} because it is on a drive mounted without execute permission (noexec).\n\n"
        "Move the AppImage to your home folder or another executable drive and try again."
    )


def _appimage_chmod_error(name, ex):
    err_no = getattr(ex, "errno", None)
    if err_no == errno.EROFS:
        return (
            f"Cannot mark {name} as executable because it is on a read-only drive or folder.\n\n"
            "Copy the AppImage to a writable folder (such as your home folder) and try again."
        )
    if isinstance(ex, PermissionError) or err_no in (errno.EACCES, errno.EPERM):
        return (
            f"Permission denied while marking {name} as executable.\n\n"
            "Check that you own this file and that its drive allows changing permissions."
        )
    return f"Could not mark {name} as executable: {getattr(ex, 'strerror', None) or ex}."


def _appimage_launch_error(name, ex):
    err_no = getattr(ex, "errno", None)
    if isinstance(ex, PermissionError) or err_no == errno.EACCES:
        return (
            f"Could not run {name}: permission denied.\n\n"
            "The file may be on a drive mounted with noexec, or lack execute permission. "
            "Move it to your home folder and try again."
        )
    if err_no == errno.ENOEXEC:
        return (
            f"Could not run {name}: the file is not a valid executable for this system "
            "(unsupported architecture or corrupted AppImage)."
        )
    if err_no == errno.ENOENT:
        return (
            f"Could not run {name}: the file or a required runtime loader was not found "
            "(older AppImages may require libfuse2)."
        )
    return f"Could not run {name}: {getattr(ex, 'strerror', None) or ex}."


def _path_within(root, target):
    """True when canonical `target` is strictly inside canonical `root`."""
    try:
        r = os.path.realpath(root)
        t = os.path.realpath(target)
        return os.path.commonpath([r, t]) == r and t != r
    except (OSError, ValueError):
        return False


def _automation_blocks_chmod(real):
    """True when running inside an automation session and `real` is not strictly inside
    FENCE or a throwaway sandbox HOME distinct from the real user HOME."""
    from nfua_common import automation
    if not automation.in_environ():
        return False
    fence = exwire.env("FENCE")
    if fence and _path_within(fence, real):
        return False
    import pwd
    try:
        real_home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return True
    cur_home = os.path.realpath(os.path.expanduser("~"))
    if cur_home != real_home and _path_within(cur_home, real):
        return False
    return True


def make_appimage_executable(path, expected=None):
    """Set the owner execute bit (0o100) on a pinned regular .AppImage via fchmod without
    altering group/other bits. Optional `expected=(real, st_dev, st_ino)` refuses target swaps.
    Returns (True, "") on success or (False, friendly_error) on failure."""
    fd, real, st, err = _open_pinned_appimage(path, expected=expected, check_noexec=True)
    if err or fd is None:
        return False, err or "Not an AppImage file."
    name = os.path.basename(path.rstrip("/"))
    try:
        if _automation_blocks_chmod(real):
            from nfua_common import automation
            return False, f"Changing file permissions is disabled in an {automation.label()}."
        mode = stat.S_IMODE(st.st_mode)
        new_mode = mode | stat.S_IXUSR
        if new_mode != mode:
            os.fchmod(fd, new_mode)
    except OSError as ex:
        return False, _appimage_chmod_error(name, ex)
    finally:
        os.close(fd)
    return True, ""


def launch_appimage(path, record=True, spawn=None, expected=None):
    """Launch an already-executable .AppImage file cleanly detached (never via gio open).
    Optional `expected=(real, st_dev, st_ino)` refuses target swaps before execution.
    Returns (True, "") on success or (False, friendly_error) on failure."""
    fd, real, st, err = _open_pinned_appimage(path, expected=expected, check_noexec=True)
    if err or fd is None:
        return False, err or "Not an AppImage file."
    name = os.path.basename(path.rstrip("/"))
    try:
        uid_ok = (st.st_uid != os.geteuid()) or bool(st.st_mode & stat.S_IXUSR)
        if not (uid_ok and bool(st.st_mode & 0o111) and os.access(real, os.X_OK)):
            return False, _appimage_launch_error(name, PermissionError(errno.EACCES, "Permission denied"))
        cwd = os.path.dirname(real) or HOME
        if not os.path.isdir(cwd):
            cwd = HOME if os.path.isdir(HOME) else None
        launcher = spawn if spawn is not None else _APPIMAGE_SPAWN
        try:
            if launcher is not None:
                launcher([real], cwd=cwd)
            else:
                from nfua_common import automation
                if automation.in_environ():
                    return False, f"Launching AppImages is disabled in an {automation.label()}."
                subprocess.Popen(
                    [real],
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
        except OSError as ex:
            return False, _appimage_launch_error(name, ex)
        except Exception as ex:
            return False, f"Could not run {name}: {ex}."
    finally:
        os.close(fd)
    if record and path not in _SKIP_RECENT:
        record_recent_file(path)
    return True, ""
