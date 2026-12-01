"""Recycle Bin: send a file there (gio trash) and put it back (freedesktop Trash layout).

Putting back reads the Trash folders directly (home trash and the drive's .Trash-<uid>),
so it works without the gvfs trash daemon and is quick even with a full Recycle Bin."""

import os
import subprocess
import time
from urllib.parse import quote, unquote


class TrashError(Exception):
    pass


def move_to_trash(path):
    """Returns the time it was trashed."""
    t = time.time()
    r = subprocess.run(["gio", "trash", "--", path], capture_output=True, text=True)
    if r.returncode != 0 or os.path.lexists(path):
        raise TrashError((r.stderr or "").strip()[:300] or "The file could not be moved to the Recycle Bin.")
    return t


def _home_trash():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "Trash")


def _mount_of(path):
    p = os.path.realpath(os.path.dirname(path))
    while not os.path.ismount(p) and p != "/":
        p = os.path.dirname(p)
    return p


def _trash_dirs(path):
    """(trash dir, base for relative Path= entries) candidates for a file's original place."""
    out = [(_home_trash(), None)]
    top = _mount_of(path)
    uid = os.getuid()
    out.append((os.path.join(top, f".Trash-{uid}"), top))
    out.append((os.path.join(top, ".Trash", str(uid)), top))
    return out


def _read_info(p):
    path = date = None
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("Path="):
                    path = unquote(line[5:].strip())
                elif line.startswith("DeletionDate="):
                    date = line[13:].strip()
    except OSError:
        return None, None
    return path, date


def restore(path, trashed_at=None):
    """Move `path` back from the Recycle Bin (the newest copy, or the one trashed closest
    to `trashed_at`).  Raises TrashError."""
    if os.path.lexists(path):
        raise TrashError("A file with that name is already there.")
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    best = None
    for tdir, base in _trash_dirs(path):
        info_dir = os.path.join(tdir, "info")
        try:
            entries = os.listdir(info_dir)
        except OSError:
            continue
        for e in entries:
            if not e.endswith(".trashinfo") or not e.startswith(stem):
                continue
            orig, date = _read_info(os.path.join(info_dir, e))
            if orig is None:
                continue
            if base is not None and not orig.startswith("/"):
                orig = os.path.join(base, orig)
            if os.path.normpath(orig) != os.path.normpath(path) and not (
                os.path.basename(orig) == name
                and os.path.realpath(os.path.dirname(orig)) == os.path.realpath(os.path.dirname(path))
            ):
                continue
            try:
                ts = time.mktime(time.strptime(date, "%Y-%m-%dT%H:%M:%S")) if date else 0
            except ValueError:
                ts = 0
            score = -abs(ts - trashed_at) if trashed_at else ts
            if best is None or score > best[0]:
                best = (score, tdir, e[:-len(".trashinfo")])
    if best is None:
        raise TrashError("The picture was not found in the Recycle Bin.")
    _, tdir, tname = best
    src = os.path.join(tdir, "files", tname)
    try:
        os.rename(src, path)
    except OSError as e:
        raise TrashError(e.strerror or str(e))
    try:
        os.remove(os.path.join(tdir, "info", tname + ".trashinfo"))
    except OSError:
        pass
    _fix_size_cache(tdir, tname)


def _fix_size_cache(tdir, tname):
    """Drop the entry from the Trash's directorysizes cache (only folders are listed)."""
    p = os.path.join(tdir, "directorysizes")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return
    q = quote(tname)
    keep = [l for l in lines if l.rstrip("\n").split(" ", 2)[-1] != q]
    if len(keep) != len(lines):
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.writelines(keep)
        except OSError:
            pass
