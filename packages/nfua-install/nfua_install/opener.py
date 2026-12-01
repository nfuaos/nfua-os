"""App Installer as the program that opens package files (.deb) and AppImages: the [Default Applications]
lines of ~/.config/mimeapps.list (the freedesktop file every file manager and `xdg-open` read). Only on
request (`install.py --default-opener`); the previous values are kept and `restore()` puts them back, each
line only while it still names App Installer (a choice the user made since is left alone)."""

import os

DESKTOP_ID = "nfua-install.desktop"
TYPES = ("application/vnd.debian.binary-package", "application/x-deb", "application/x-debian-package",
         "application/vnd.appimage", "application/x-iso9660-appimage")
SECTION = "[Default Applications]"


def path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ.get("HOME") or os.path.expanduser("~"),
                                                             ".config")
    return os.path.join(base, "mimeapps.list")


def _read():
    try:
        with open(path(), encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def _write(lines):
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".nfua-install.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, p)


def current():
    """{type: value or None} of the default lines for TYPES."""
    out = {t: None for t in TYPES}
    sect = None
    for line in _read():
        s = line.strip()
        if s.startswith("["):
            sect = s
        elif sect == SECTION and "=" in s:
            k, v = s.split("=", 1)
            if k.strip() in out and out[k.strip()] is None:
                out[k.strip()] = v.strip()
    return out


def _set(changes):
    """changes {type: value or None (remove the line)} inside [Default Applications]; the rest untouched."""
    lines = _read()
    todo = dict(changes)
    out, sect, start = [], None, None
    for line in lines:
        s = line.strip()
        if s.startswith("["):
            if sect == SECTION:
                for t, v in list(todo.items()):
                    if v is not None:
                        out.append("%s=%s" % (t, v))
                    del todo[t]
            sect = s
            out.append(line)
            if s == SECTION:
                start = len(out)
            continue
        if sect == SECTION and "=" in s and s.split("=", 1)[0].strip() in changes:
            k = s.split("=", 1)[0].strip()
            if k in todo:
                if todo[k] is not None:
                    out.append("%s=%s" % (k, todo[k]))
                del todo[k]
            continue                                     # a second line for the same type: dropped
        out.append(line)
    if todo:
        if start is None and sect != SECTION:
            if out and out[-1].strip():
                out.append("")
            out.append(SECTION)
        out += ["%s=%s" % (t, v) for t, v in todo.items() if v is not None]
    _write(out)


def make_default():
    """Set App Installer for every type; returns the previous values (to keep for restore)."""
    before = current()
    _set({t: DESKTOP_ID for t in TYPES})
    return before


def restore(before):
    """Put back the values from before, only where the line still names App Installer."""
    now = current()
    changes = {t: before.get(t) for t in TYPES if now.get(t) == DESKTOP_ID}
    if changes:
        _set(changes)
    return changes


def is_default():
    return all(v == DESKTOP_ID for v in current().values())
