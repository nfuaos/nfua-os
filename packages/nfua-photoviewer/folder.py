"""The pictures of a folder, in the order the Explorer clone shows them.

The order follows the sort choice the Explorer clone remembers for that folder
(its settings file: "folders"[path]["sort"], else "sort"), with its
natural name order (img2 before img10), and hidden files only when Explorer shows them.
"""

import json
import os
import re

import wire

# what the viewer offers to flip through (anything else still opens when asked for directly)
IMAGE_EXT = {
    "jpg", "jpeg", "jpe", "jfif", "pjpeg", "pjp", "png", "apng", "gif", "webp", "avif", "avifs",
    "heic", "heif", "hif", "jxl", "tif", "tiff", "bmp", "dib", "ico", "cur", "icns", "svg", "svgz",
    "tga", "icb", "vda", "vst", "psd", "psb", "pdd", "psdt", "xcf", "kra", "ora", "jp2", "j2k", "jpf",
    "jpx", "jpm", "j2c", "qoi", "exr", "hdr", "pic", "dds", "pcx", "pbm", "pgm", "ppm", "pnm", "pam",
    "pfm", "phm", "xbm", "xpm", "sgi", "rgb", "rgba", "bw", "ras", "sun", "iff", "ilbm", "lbm", "pxr",
    "sct", "wbmp", "mng", "eps", "epsf", "epsi", "ani", "im", "msp", "dcx", "fli", "flc", "blp",
    "ftc", "ftu", "gbr", "mpo", "wal", "spider", "fits", "fit", "dpx", "cin", "xwd",
}
RAW_EXT = {
    "3fr", "ari", "arw", "bay", "braw", "cap", "cr2", "cr3", "crw", "cs1", "dcr", "dcs", "dng", "drf",
    "eip", "erf", "fff", "gpr", "iiq", "k25", "kdc", "mdc", "mef", "mos", "mrw", "nef", "nrw", "obm",
    "orf", "pef", "ptx", "pxn", "r3d", "raf", "raw", "rw2", "rwl", "rwz", "sr2", "srf", "srw", "sti",
    "x3f",
}
VIDEO_EXT = {"mp4", "mov", "m4v", "mkv", "webm", "avi", "3gp", "3g2", "mts", "m2ts", "wmv", "mpg", "mpeg",
             "ogv", "flv"}
ALL_EXT = IMAGE_EXT | RAW_EXT

EXPLORER_CONFIG = None             # a test points this at its own file; None = where the Explorer keeps its settings
_cfg_cache = [None, None]          # (mtime, data)

TYPE_NAMES = {"bmp": "Bitmap image", "ico": "Icon", "jpg": "JPG File", "jpeg": "JPEG File",
              "png": "PNG File", "gif": "GIF File"}


def ext_of(name):
    i = name.rfind(".")
    return name[i + 1:].lower() if i > 0 else ""


def is_image_name(name):
    return ext_of(name) in ALL_EXT


def natural_key(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s.lower())]


def type_name(name):
    e = ext_of(name)
    if not e:
        return "File"
    return TYPE_NAMES.get(e) or f"{e.upper()} File"


def explorer_config_file():
    """The Explorer's settings file: the new place once it exists, else legacy if configured."""
    if EXPLORER_CONFIG:
        return EXPLORER_CONFIG
    from nfua_common import paths
    new = paths.config_dir("explorer", "config.json")
    if os.path.exists(new) or not wire.OLD_EXPLORER_CONFIG:
        return new
    return wire.OLD_EXPLORER_CONFIG


def explorer_config():
    path = explorer_config_file()
    try:
        mt = (path, os.stat(path).st_mtime_ns)
    except OSError:
        return {}
    if _cfg_cache[0] != mt:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        _cfg_cache[0], _cfg_cache[1] = mt, data if isinstance(data, dict) else {}
    return _cfg_cache[1]


def sort_order(folder):
    """(column, descending, show_hidden) the Explorer clone uses for this folder."""
    cfg = explorer_config()
    col, desc = 0, False
    try:
        col, desc = int(cfg.get("sort", [0, 0])[0]), bool(cfg.get("sort", [0, 0])[1])
    except (TypeError, ValueError, IndexError):
        pass
    st = (cfg.get("folders") or {}).get(folder)
    if isinstance(st, dict) and isinstance(st.get("sort"), list) and len(st["sort"]) == 2:
        try:
            col, desc = int(st["sort"][0]), bool(st["sort"][1])
        except (TypeError, ValueError):
            pass
    return col, desc, bool(cfg.get("show_hidden", False))


def _tags(path):
    try:
        raw = os.getxattr(path, "user.xdg.tags").decode("utf-8", "replace")
        return ", ".join(t.strip() for t in raw.split(",") if t.strip()).lower()
    except OSError:
        return ""


def _rating(path):
    try:
        return max(0, min(10, int(os.getxattr(path, "user.baloo.rating").decode() or 0)))
    except (OSError, ValueError):
        return 0


def list_images(folder, include=None, videos=False):
    """Sorted paths of the pictures in `folder` (and video clips when `videos`).  `include`
    (a path) is kept in the list even when its name does not look like a picture."""
    col, desc, show_hidden = sort_order(folder)
    allowed = ALL_EXT | VIDEO_EXT if videos else ALL_EXT
    rows = []
    try:
        with os.scandir(folder) as it:
            for de in it:
                name = de.name
                if not show_hidden and name.startswith(".") and de.path != include:
                    continue
                if ext_of(name) not in allowed and de.path != include:
                    continue
                try:
                    if not de.is_file():
                        continue
                    st = de.stat() if col in (1, 3) else None
                except OSError:
                    continue
                rows.append((name, de.path, st))
    except OSError:
        pass
    if include and not any(r[1] == include for r in rows) and os.path.isfile(include):
        try:
            rows.append((os.path.basename(include), include, os.stat(include)))
        except OSError:
            pass
    if col == 1:
        key = lambda r: r[2].st_mtime if r[2] else 0
    elif col == 2:
        key = lambda r: (type_name(r[0]).lower(), natural_key(r[0]))
    elif col == 3:
        key = lambda r: (r[2].st_size if r[2] else 0, natural_key(r[0]))
    elif col == 5:
        key = lambda r: (_tags(r[1]), natural_key(r[0]))
    elif col == 6:
        key = lambda r: (_rating(r[1]), natural_key(r[0]))
    else:
        key = lambda r: natural_key(r[0])
    rows.sort(key=key, reverse=desc)
    return [r[1] for r in rows]


def folder_stamp(folder):
    try:
        return os.stat(folder).st_mtime_ns
    except OSError:
        return None
