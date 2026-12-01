"""Walk a device for photos and videos: local folders with os.walk (memory cards, folders),
GVfs devices with `gio list`. Folders that never hold the user's photos (Android/, thumbnails,
trash) are skipped. The result is a flat list of files; `media.bundles` groups them."""
import os
import stat
import urllib.parse

from . import gioio, media

MAX_DEPTH = 14


class Cancelled(Exception):
    pass


def _tick(progress, n, where):
    if progress is not None and progress(n, where) is False:
        raise Cancelled()


def walk_local(root, progress=None):
    root = os.path.realpath(root)
    out = []
    for cur, dirs, files in os.walk(root):
        rel_dir = os.path.relpath(cur, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs if not media.skip_dir(d) and depth < MAX_DEPTH
                         and not os.path.islink(os.path.join(cur, d)))
        for f in sorted(files):
            if not media.kind(f):
                continue
            p = os.path.join(cur, f)
            if os.path.islink(p):
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            rel = f if rel_dir == "." else rel_dir.replace(os.sep, "/") + "/" + f
            it = {"rel": rel, "name": f, "size": st.st_size, "mtime": st.st_mtime, "path": p,
                  "uri": "file://" + urllib.parse.quote(p)}
            t, src = media.local_time(p, f)
            if t:
                it["time"], it["time_src"] = t, src
            out.append(it)
        _tick(progress, len(out), rel_dir)
    return out


def _safe_rel(raw):
    if not raw or "\x00" in raw or "\\" in raw or raw.startswith("/"):
        return None
    parts = raw.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    return "/".join(parts)


def walk_gio(root, progress=None, only=None):
    """only: top folders to walk (an iPhone: ["DCIM"]; its other folders hold app data)."""
    root = root.rstrip("/") + "/"
    out = []
    todo = [(gioio.child(root, d) + "/", 1) for d in only] if only else [(root, 0)]
    while todo:
        uri, depth = todo.pop(0)
        for e in gioio.list_dir(uri):
            try:
                name = gioio.safe_name(e["name"])
            except ValueError:
                continue
            if not e["uri"].startswith(root):
                raw_rel = name
            else:
                raw_rel = urllib.parse.unquote(e["uri"][len(root):])
                if e["dir"]:
                    raw_rel = raw_rel.rstrip("/")
            rel = _safe_rel(raw_rel)
            if rel is None:
                continue
            if e["dir"]:
                if not media.skip_dir(name) and depth < MAX_DEPTH:
                    todo.append((e["uri"], depth + 1))
                continue
            if not media.kind(name):
                continue
            out.append({"rel": rel, "name": name, "size": e["size"], "mtime": e["mtime"], "uri": e["uri"]})
        _tick(progress, len(out), urllib.parse.unquote(uri[len(root):]) if uri.startswith(root) else uri)
    return out


def scan(dev, progress=None):
    """[file] of one device (raises gioio.GioError, Cancelled)."""
    if dev.get("path"):
        return walk_local(dev["path"], progress)
    only = dev.get("scan") or (["DCIM"] if dev.get("kind") == "iphone" else None)
    return walk_gio(dev.get("uri") or dev["activation_root"], progress, only=only)
