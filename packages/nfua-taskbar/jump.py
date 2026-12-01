"""The "Recent" part of a taskbar button's jump list: the files an application opened lately.

Read from the desktop's own list, $XDG_DATA_HOME/recently-used.xbel (written by GTK and Qt file
dialogs and by programs that register what they open), only at the moment a jump list opens:
nothing is watched or kept, so it costs nothing while the bar is idle. No GTK in this file.

    recent(names, exe, mimes, limit, skip)   -> [{"uri", "path", "name", "mime"}], newest first
    clean_pins(value)                        -> the saved pinned files of one app, checked
"""
import os
import urllib.parse
import xml.etree.ElementTree as ET

MAX_BYTES = 16 * 1024 * 1024          # a list larger than this is not read
MAX_CHECKED = 80                      # files looked at on disk for one list, at most
PIN_LIMIT = 20
NS_BOOKMARK = "{http://www.freedesktop.org/standards/desktop-bookmarks}"
NS_MIME = "{http://www.freedesktop.org/standards/shared-mime-info}"
# Places where asking the disk can hang for a long time (a network share that went away): files
# there are listed without looking whether they still exist.
SLOW = ("/mnt/", "/media/", "/run/media/", "/run/user/")


def data_file():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "recently-used.xbel")


def path_of(uri):
    """The local path of a file:// address, or None."""
    if not isinstance(uri, str) or not uri.startswith("file://"):
        return None
    p = urllib.parse.urlsplit(uri)
    if p.netloc not in ("", "localhost"):
        return None
    path = urllib.parse.unquote(p.path)
    return path if path.startswith("/") and "\0" not in path else None


def there(path):
    if path.startswith(SLOW):
        return True
    try:
        return os.path.exists(path)
    except OSError:
        return False


def entry(uri, mime=""):
    path = path_of(uri)
    if path is None:
        return None
    return {"uri": uri, "path": path, "name": os.path.basename(path.rstrip("/")) or path, "mime": mime}


def _command(text):
    """The program of an exec line as the list writes it ('gwenview %u', "'/usr/bin/x' %f")."""
    word = (text or "").strip().split(" ")[0].strip("'\"")
    return os.path.basename(word).lower()


def read(path=None):
    """Every local file of the list: [(when, uri, mime, {application names}, {programs})]."""
    path = path or data_file()
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return []
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, ValueError):
        return []
    out = []
    for b in root.iter("bookmark"):
        uri = b.get("href") or ""
        if not uri.startswith("file://"):
            continue
        when = max(b.get("modified") or "", b.get("visited") or "", b.get("added") or "")
        mime, names, programs = "", set(), set()
        for m in b.iter(NS_MIME + "mime-type"):
            mime = m.get("type") or ""
        for a in b.iter(NS_BOOKMARK + "application"):
            if a.get("name"):
                names.add(a.get("name").lower())
            if _command(a.get("exec")):
                programs.add(_command(a.get("exec")))
            when = max(when, a.get("modified") or "")
        out.append((when, uri, mime, names, programs))
    return out


def recent(names, exe, mimes=(), limit=10, skip=(), path=None):
    """The files this application opened, newest first, `limit` at most, without those in `skip`
    (the pinned ones) and without files that are gone.

    names: what the application may be called in the list (launcher id, its name); exe: its
    program. mimes: its file types, used only when the list holds nothing under its own name
    (programs that never register what they open, like the shell's own Notepad or Paint): then
    the files of those types count, whoever opened them."""
    names = {n.lower() for n in names if n}
    exe = os.path.basename(exe or "").lower()
    rows = read(path)
    mine = [r for r in rows if r[3] & names or (exe and exe in r[4])]
    if not mine and mimes:
        kinds = set(mimes)
        mine = [r for r in rows if r[2] in kinds]
    mine.sort(key=lambda r: r[0], reverse=True)
    out, seen, checked = [], set(skip), 0
    for _when, uri, mime, _n, _p in mine:
        if len(out) >= limit or checked >= MAX_CHECKED:
            break
        if uri in seen:
            continue
        seen.add(uri)
        e = entry(uri, mime)
        if e is None:
            continue
        checked += 1
        if there(e["path"]):
            out.append(e)
    return out


def clean_pins(value):
    """What config.json holds for one application's pinned files -> a clean list of addresses."""
    if not isinstance(value, list):
        return []
    out = []
    for uri in value:
        if isinstance(uri, str) and len(uri) <= 4096 and path_of(uri) and uri not in out:
            out.append(uri)
    return out[:PIN_LIMIT]
