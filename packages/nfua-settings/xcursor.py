"""Cursor themes of this PC and their pictures, read straight from the Xcursor files. No Qt.

A theme is a folder <icons dir>/<name>/cursors with at least the arrow in it; the icons dirs are
the ones libXcursor searches (~/.local/share/icons, ~/.icons, /usr/share/icons, /usr/share/pixmaps).
System folders are read through NFUA_SETTINGS_ROOT (tests point it at a stand-in tree).
"""
import configparser
import os
import struct

IMAGE = 0xfffd0002
ARROW = ("default", "left_ptr", "arrow")
# Customize list: (role, Xcursor names tried in this order)
ROLES = [
    ("Normal Select", ARROW),
    ("Help Select", ("help", "question_arrow", "left_ptr_help", "whats_this")),
    ("Working In Background", ("progress", "left_ptr_watch", "half-busy")),
    ("Busy", ("wait", "watch")),
    ("Precision Select", ("crosshair", "cross", "tcross")),
    ("Text Select", ("text", "xterm", "ibeam")),
    ("Handwriting", ("pencil", "draft")),
    ("Unavailable", ("not-allowed", "crossed_circle", "forbidden", "circle", "no-drop")),
    ("Vertical Resize", ("ns-resize", "size_ver", "sb_v_double_arrow", "v_double_arrow", "row-resize")),
    ("Horizontal Resize", ("ew-resize", "size_hor", "sb_h_double_arrow", "h_double_arrow", "col-resize")),
    ("Diagonal Resize 1", ("nwse-resize", "size_fdiag", "bd_double_arrow", "top_left_corner")),
    ("Diagonal Resize 2", ("nesw-resize", "size_bdiag", "fd_double_arrow", "top_right_corner")),
    ("Move", ("move", "fleur", "all-scroll", "size_all")),
    ("Alternate Select", ("up-arrow", "center_ptr", "sb_up_arrow")),
    ("Link Select", ("pointer", "hand2", "hand1", "pointing_hand")),
]


def dirs():
    home = os.path.expanduser("~")
    root = os.environ.get("NFUA_SETTINGS_ROOT", "")
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return [os.path.join(data, "icons"), os.path.join(home, ".icons"),
            root + "/usr/share/icons", root + "/usr/share/pixmaps"]


def theme_dirs(name):
    """Every folder of that theme name, in search order."""
    if not name or "/" in name or name.startswith("."):
        return []
    return [os.path.join(d, name) for d in dirs() if os.path.isdir(os.path.join(d, name))]


def _index(name):
    """(shown name, [inherited themes]) from index.theme / cursor.theme."""
    shown, inherits = "", []
    for d in theme_dirs(name):
        for fn in ("index.theme", "cursor.theme"):
            cp = configparser.RawConfigParser(strict=False, interpolation=None)
            cp.optionxform = str
            try:
                cp.read(os.path.join(d, fn), encoding="utf-8")
            except (configparser.Error, OSError, UnicodeDecodeError):
                continue
            if cp.has_section("Icon Theme"):
                shown = shown or cp.get("Icon Theme", "Name", fallback="").strip()
                if not inherits:
                    inherits = [x.strip() for x in cp.get("Icon Theme", "Inherits", fallback="").split(",") if x.strip()]
    return shown, inherits


def chain(name):
    """The theme and what it inherits (cursor lookups go along this list)."""
    out, todo = [], [name]
    while todo and len(out) < 12:
        n = todo.pop(0)
        if n in out:
            continue
        out.append(n)
        todo.extend(_index(n)[1])
    return out


def find(name, names):
    """Path of the first cursor file of `names` in the theme or what it inherits; None."""
    for t in chain(name):
        for d in theme_dirs(t):
            for n in names:
                p = os.path.join(d, "cursors", n)
                if os.path.isfile(p):
                    return p
    return None


def has_cursors(name):
    """True when the theme's OWN folders hold the arrow (so it is a cursor theme)."""
    return any(os.path.isfile(os.path.join(d, "cursors", n)) for d in theme_dirs(name) for n in ARROW)


def themes():
    """[(name, shown name)] of the themes that really have cursors, by shown name."""
    seen = {}
    for d in dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if n == "default" or n in seen or not has_cursors(n):
                continue
            seen[n] = _index(n)[0] or n
    return sorted(seen.items(), key=lambda kv: kv[1].lower())


def _toc(data):
    if len(data) < 16 or data[:4] != b"Xcur":
        return []
    hs, _ver, ntoc = struct.unpack_from("<III", data, 4)
    out = []
    for i in range(min(ntoc, 4096)):
        off = hs + 12 * i
        if off + 12 > len(data):
            break
        typ, sub, pos = struct.unpack_from("<III", data, off)
        if typ == IMAGE:
            out.append((sub, pos))
    return out


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read(16 << 20)
    except OSError:
        return b""


def file_sizes(path):
    """The nominal sizes a cursor file holds."""
    return sorted(set(s for s, _ in _toc(_read(path))))


def sizes(name):
    """The sizes the theme's arrow comes in."""
    p = find(name, ARROW)
    return file_sizes(p) if p else []


def load(path, size):
    """First picture of the size nearest to `size`:
    {"size", "width", "height", "xhot", "yhot", "pixels"} (pixels: premultiplied BGRA bytes); None."""
    data = _read(path)
    toc = _toc(data)
    if not toc:
        return None
    best = min(set(s for s, _ in toc), key=lambda s: (abs(s - size), -s))
    pos = next(p for s, p in toc if s == best)
    if pos + 36 > len(data):
        return None
    _h, _t, _sub, _v, w, h, xhot, yhot, _delay = struct.unpack_from("<9I", data, pos)
    if not (0 < w <= 1024 and 0 < h <= 1024) or pos + 36 + 4 * w * h > len(data):
        return None
    return {"size": best, "width": w, "height": h, "xhot": xhot, "yhot": yhot,
            "pixels": data[pos + 36:pos + 36 + 4 * w * h]}


def roles(name, size):
    """[(role, file path or None, picture or None)] for the Customize list."""
    out = []
    for role, names in ROLES:
        p = find(name, names)
        out.append((role, p, load(p, size) if p else None))
    return out
