"""The import itself.

Per bundle (a photo with its Live Photo video / RAW / edit file, or a video):
1. every file is copied into a hidden staging folder next to its final place (same drive, so the
   last step is a rename), with the device's time kept;
2. the copy's size is checked against the device's listing and its sha256 is taken;
3. a copy whose content is already on this PC (an earlier import, or the same file anywhere in
   the destination folders) is a duplicate: the staged copy goes, nothing new is made;
4. the others are renamed into the group folder; a name that is taken by OTHER content gets
   " (2)" (the same number for every file of the bundle, so pairs stay pairs);
5. only when "Delete from device after importing" is on, and only after the device's file is
   read again and hashes the same as the copy on the PC, the bundle is removed from the device.

Runs with idle IO priority (the thread and the gio copies it starts). Refused from an agent
session; inside a test harness every write must be inside $NFUA_IMPORT_FENCE.
"""
import errno
import hashlib
import os
import shutil
import stat
import subprocess
import threading
import time

from . import gioio, plan as planmod, safety, settings, state as statemod

STAGE = ".nfua-import-partial"


class Stop(Exception):
    pass


def low_io():
    """Idle IO priority for this thread (and every process it starts)."""
    tool = shutil.which("ionice")
    if not tool:
        return False
    try:
        r = subprocess.run([tool, "-c", "3", "-p", str(threading.get_native_id())], capture_output=True, timeout=5)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _open_nofollow(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def sha256_file(p):
    h = hashlib.sha256()
    with _open_nofollow(p) as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class SizeIndex:
    """Files already in the destination folders, by size; hashed only when a size matches."""

    def __init__(self, roots):
        self.roots = list(dict.fromkeys(os.path.realpath(r) for r in roots if r))
        self.by_size = None
        self.hash_of = {}

    def _build(self):
        self.by_size = {}
        for root in self.roots:
            for cur, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d != STAGE and not d.startswith(".")]
                for f in files:
                    p = os.path.join(cur, f)
                    if os.path.islink(p):
                        continue
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    n = st.st_size
                    if n > 0:
                        self.by_size.setdefault(n, []).append(os.path.realpath(p))

    def find(self, size, digest, skip=()):
        if self.by_size is None:
            self._build()
        skip_real = {os.path.realpath(s) for s in skip if s}
        for p in self.by_size.get(size, []):
            if os.path.realpath(p) in skip_real:
                continue
            if p not in self.hash_of:
                try:
                    self.hash_of[p] = sha256_file(p)
                except OSError:
                    self.hash_of[p] = None
            if self.hash_of[p] == digest:
                return p
        return None

    def add(self, p, size, digest):
        rp = os.path.realpath(p)
        if self.by_size is not None:
            self.by_size.setdefault(size, []).append(rp)
        self.hash_of[rp] = digest


def _numbered(name, n):
    if n < 2:
        return name
    if "." in name:
        a, b = name.rsplit(".", 1)
        return "%s (%d).%s" % (a, n, b)
    return "%s (%d)" % (name, n)


def free_names(folder, names):
    """One number for the whole bundle: the first n at which no name is taken."""
    n = 1
    while any(os.path.lexists(os.path.join(folder, _numbered(x, n))) for x in names):
        n += 1
    return [_numbered(x, n) for x in names]


def _fsync_file(path):
    with _open_nofollow(path) as fh:
        fh.flush()
        os.fsync(fh.fileno())


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError as e:
        if e.errno in (errno.EINVAL, errno.EACCES, errno.EPERM, errno.EROFS):
            return
        raise
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.EBADF, errno.EROFS, errno.EOPNOTSUPP):
            raise
    finally:
        os.close(fd)


def copy_one(dev, f, dest):
    if dev.get("path") and f.get("path"):
        with _open_nofollow(f["path"]) as src, open(dest, "wb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        shutil.copystat(f["path"], dest, follow_symlinks=False)
    else:
        gioio.copy(f["uri"], dest)
        _fsync_file(dest)
    _fsync_dir(os.path.dirname(dest))


def source_hash(dev, f):
    if dev.get("path") and f.get("path"):
        return sha256_file(f["path"])
    return gioio.sha256(f["uri"])


def _same_local_file(a, b):
    if not a or not b:
        return False
    try:
        if os.path.realpath(a) == os.path.realpath(b):
            return True
    except OSError:
        pass
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _verify_before_delete(dev, staged):
    for x in staged:
        dest = x[4] if len(x) >= 5 else x[3]
        if not dest:
            return False, "destination file verification failed"
        if dev.get("kind") == "folder" and _same_local_file(dest, x[0].get("path")):
            return False, "destination is identical to source"
        _fsync_file(dest)
        _fsync_dir(os.path.dirname(dest))
        if sha256_file(dest) != x[2]:
            return False, "destination file verification failed"
        if source_hash(dev, x[0]) != x[2]:
            return False, None
    return True, None


def remove_source(dev, f):
    if dev.get("path") and f.get("path"):
        safety.check_write(f["path"])
        os.remove(f["path"])
    else:
        gioio.remove(f["uri"])


def run(dev, plan, s=None, progress=None, cancel=None, st=None, delete=None):
    """Import the selected bundles of `plan`. Returns the result dict:
    {done, cancelled, locked, imported, duplicates, failed, deleted, kept_on_device, files, bytes,
     folders, errors:[{item, why}], seconds}."""
    safety.require()
    s = settings.load() if s is None else s
    st = statemod.State() if st is None else st
    delete = bool(s.get("delete_after")) if delete is None else bool(delete)
    cancel = cancel or threading.Event()
    t0 = time.monotonic()
    low_io()
    work = [(g, b) for g in plan["groups"] for b in g["bundles"] if b.get("selected")]
    res = {"done": False, "cancelled": False, "locked": False, "imported": 0, "duplicates": 0, "failed": 0,
           "deleted": 0, "kept_on_device": 0, "files": 0, "bytes": 0, "folders": [], "errors": [],
           "device": dev["id"], "items": len(work)}
    total_bytes = sum(b["size"] for _g, b in work)
    sizes = SizeIndex(plan["dest"].values())
    stages = set()
    tg_cache = {}

    def tell(i, current):
        if progress:
            progress({"index": i, "items": len(work), "bytes": res["bytes"], "bytes_total": total_bytes,
                      "current": current, "imported": res["imported"], "duplicates": res["duplicates"],
                      "failed": res["failed"], "deleted": res["deleted"]})

    try:
        for i, (g, b) in enumerate(work):
            if cancel.is_set():
                res["cancelled"] = True
                break
            tell(i, b["main"]["name"])
            gid = id(g)
            if gid not in tg_cache:
                tg_cache[gid] = planmod.targets(g, s, plan["dest"])
            folder = tg_cache[gid][b["kind"]]
            staged = []
            try:
                safety.check_write(folder)
                os.makedirs(folder, exist_ok=True)
                stage = os.path.join(folder, STAGE)
                os.makedirs(stage, exist_ok=True)
                stages.add(stage)
                for n, f in enumerate(b["files"]):
                    if cancel.is_set():
                        raise Stop()
                    sp = os.path.join(stage, "%d-%d-%s" % (os.getpid(), n, f["name"]))
                    staged.append([f, sp, None, None])
                    copy_one(dev, f, sp)
                    got = os.path.getsize(sp)
                    if f["size"] and got != f["size"]:
                        raise OSError("copy of %s has %d bytes, the device says %d" % (f["name"], got, f["size"]))
                    digest = sha256_file(sp)
                    skip = {os.path.realpath(f["path"])} if dev.get("kind") == "folder" and f.get("path") else ()
                    dup = st.known(digest, skip=skip) or sizes.find(got, digest, skip=skip)
                    staged[-1][2:] = [digest, dup]
                    res["bytes"] += got
                    tell(i, f["name"])
                fresh = [x for x in staged if not x[3]]
                names = free_names(folder, [x[0]["name"] for x in fresh])
                for x, nm in zip(fresh, names):
                    final = os.path.join(folder, nm)
                    os.rename(x[1], final)
                    x[3] = None
                    x.append(final)
                    sz = os.path.getsize(final)
                    st.add_hash(x[2], final, sz)
                    sizes.add(final, sz, x[2])
                    res["files"] += 1
                for x in staged:
                    if len(x) == 4 and x[3]:           # duplicate: the staged copy goes
                        os.remove(x[1])
                    st.mark(dev, x[0]["rel"], x[0]["size"])
                if fresh:
                    _fsync_dir(folder)
                    res["imported"] += 1
                    if folder not in res["folders"]:
                        res["folders"].append(folder)
                else:
                    res["duplicates"] += 1
            except Stop:
                for x in staged:
                    if os.path.lexists(x[1]):
                        os.remove(x[1])
                res["cancelled"] = True
                break
            except (OSError, gioio.GioError, safety.Refused) as e:
                for x in staged:
                    if os.path.lexists(x[1]):
                        try:
                            os.remove(x[1])
                        except OSError:
                            pass
                res["failed"] += 1
                res["errors"].append({"item": b["key"], "why": str(e)})
                if isinstance(e, gioio.GioError) and e.locked and dev.get("kind") == "iphone":
                    res["locked"] = True
                    break
                if isinstance(e, safety.Refused):
                    break
                continue
            if delete:
                try:
                    ok, why = _verify_before_delete(dev, staged)
                    if not ok and why:
                        res["errors"].append({"item": b["key"], "why": "not deleted: %s" % why})
                except (OSError, gioio.GioError) as e:
                    ok = False
                    res["errors"].append({"item": b["key"], "why": "not deleted: %s" % e})
                if ok:
                    try:
                        for x in staged:
                            remove_source(dev, x[0])
                        res["deleted"] += 1
                    except (OSError, gioio.GioError, safety.Refused) as e:
                        res["kept_on_device"] += 1
                        res["errors"].append({"item": b["key"], "why": "not deleted: %s" % e})
                else:
                    res["kept_on_device"] += 1
            tell(i + 1, "")
    finally:
        for stage in stages:
            try:
                for f in os.listdir(stage):
                    if f.startswith("%d-" % os.getpid()):
                        os.remove(os.path.join(stage, f))
                os.rmdir(stage)
            except OSError:
                pass
        if res["imported"] or res["duplicates"]:
            st.finish(dev)
        try:
            st.save()
        except (OSError, safety.Refused) as e:
            res["errors"].append({"item": "", "why": "could not remember this import: %s" % e})
    res["done"] = not res["cancelled"] and not res["locked"] and res["failed"] == 0
    res["seconds"] = round(time.monotonic() - t0, 2)
    return res


def text(res):
    """One line for a notification / the done page."""
    parts = []
    n = res["imported"]
    parts.append("%d item%s imported" % (n, "" if n == 1 else "s"))
    if res["duplicates"]:
        parts.append("%d already on this PC" % res["duplicates"])
    if res["deleted"]:
        parts.append("%d deleted from the device" % res["deleted"])
    if res["kept_on_device"]:
        parts.append("%d kept on the device (copy not verified)" % res["kept_on_device"])
    if res["failed"]:
        parts.append("%d failed" % res["failed"])
    return ", ".join(parts)
