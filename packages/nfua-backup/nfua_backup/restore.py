"""Bringing files back from one version.

Items are paths inside the version (`home/Documents/a.txt`, `home/.config`, `root/srv/data`).
To the original place: `home/X` -> <home>/X, `root/X` -> /X. To another folder: <folder>/X
(the path below `home/` or `root/` is kept, so nothing of the same name collides).

When a file is already there: identical (same size and time) -> left alone; else by the choice:
`keep_both` (default: the restored copy gets " (restored <date>)" in its name), `replace`
(written beside it, then put in its place in one step), `skip`.
"""
import os
import shutil
import tempfile
import time

from . import safety, settings

CONFLICTS = ("keep_both", "replace", "skip")
# Never put back into their original place: this program's own settings, drive and timer (an old
# version would move the backup target or the schedule back in time).
OWN = (".config/nfua/backup", ".local/state/nfua/backup", ".config/systemd/user/nfua-backup.timer",
       ".config/systemd/user/nfua-backup.service", ".config/systemd/user/nfua-backup.timer.d")


def own_file(dst, home):
    if not dst.startswith(home + os.sep):
        return False
    rel = os.path.relpath(dst, home)
    return any(rel == o or rel.startswith(o + "/") for o in OWN)


def check_item(item):
    if not isinstance(item, str) or "\x00" in item:
        raise safety.Refused("not a path inside a version: %r" % item)
    item = item.strip("/")
    parts = item.split("/")
    if not item or parts[0] not in ("home", "root") or any(p in ("", ".", "..") for p in parts):
        raise safety.Refused("not a path inside a version: %r" % item)
    return item


def destination(item, to=None, home=None):
    """Where `item` goes."""
    item = check_item(item)
    kind, _, rest = item.partition("/")
    if to:
        sub = os.path.join(to, kind)
        return os.path.join(sub, rest) if rest else sub
    if kind == "home":
        h = home or settings.home()
        return os.path.join(h, rest) if rest else h
    return "/" + rest


def _inside(root_real, path):
    real = os.path.realpath(path)
    prefix = root_real if root_real.endswith(os.sep) else root_real + os.sep
    return real == root_real or real.startswith(prefix)


def _check_dest_safety(dest_root, dst, is_dir, walk_root=None):
    if "\x00" in dst:
        raise safety.Refused("invalid NUL byte in destination path")
    parent = os.path.dirname(dst)
    if not _inside(dest_root, parent) or (is_dir and not _inside(dest_root, dst)):
        raise safety.Refused("destination escapes restore root: %s" % dst)
    if is_dir and os.path.islink(dst):
        raise safety.Refused("destination is a symlink: %s" % dst)
    # Reject any symlink along parent components (and dst itself for directories)
    root_walk = walk_root or dest_root
    rel = os.path.relpath(dst if is_dir else parent, root_walk)
    if rel != "." and not rel.startswith(".."):
        cur = root_walk
        for part in rel.split(os.sep):
            if part and part != ".":
                cur = os.path.join(cur, part)
                if os.path.islink(cur):
                    raise safety.Refused("destination parent is a symlink: %s" % cur)


def both_name(path, when):
    d, n = os.path.split(path)
    stem, ext = os.path.splitext(n)
    if n.startswith(".") and stem == n:
        ext = ""
    tag = time.strftime("%Y-%m-%d", time.localtime(when))
    cand = os.path.join(d, "%s (restored %s)%s" % (stem, tag, ext))
    i = 2
    while os.path.lexists(cand):
        cand = os.path.join(d, "%s (restored %s %d)%s" % (stem, tag, i, ext))
        i += 1
    return cand


def _same(a, b):
    try:
        x, y = os.lstat(a), os.lstat(b)
    except OSError:
        return False
    return x.st_size == y.st_size and abs(x.st_mtime - y.st_mtime) < 2


def walk(snap, items):
    """(source file, item-relative path) for every file / link below the items."""
    for item in items:
        src = os.path.join(snap, check_item(item))
        if os.path.islink(src) or not os.path.isdir(src):
            if os.path.lexists(src):
                yield item, src, ""
            continue
        yield item, src, "."          # the folder itself
        for root, dirs, files in os.walk(src):
            dirs.sort()
            for d in dirs:
                p = os.path.join(root, d)
                if os.path.islink(p):
                    yield item, p, os.path.relpath(p, src)
            for f in sorted(files):
                p = os.path.join(root, f)
                yield item, p, os.path.relpath(p, src)
            for d in list(dirs):
                p = os.path.join(root, d)
                if not os.path.islink(p):
                    yield item, p, os.path.relpath(p, src)


def run(snap, items, to=None, conflict="keep_both", when=None, dry=False, home=None, stop=None,
        progress=None, save_to=None):
    """Restore; returns counts {new, replaced, both, skipped, same, failed, errors[]}.

    dry=True: only counts what would happen (no gate, nothing written).
    save_to: a folder where every file that `replace` overwrites is copied first (the undo of a
    settings restore); its path below the home folder (or the root) is kept there."""
    if conflict not in CONFLICTS:
        raise safety.Refused("conflict must be one of %s" % ", ".join(CONFLICTS))
    if not dry:
        safety.require()
    when = when or time.time()
    out = {"new": 0, "replaced": 0, "both": 0, "skipped": 0, "same": 0, "failed": 0, "folders": 0,
           "bytes": 0, "errors": [], "examples": []}
    n = 0
    for item, src, rel in walk(snap, items):
        if stop and stop():
            out["errors"].append("cancelled")
            break
        item_clean = check_item(item)
        kind = item_clean.split("/", 1)[0]
        h = home or settings.home()
        to_real = os.path.realpath(to) if to else None
        base = destination(item_clean, to_real, h)
        dst = base if rel in ("", ".") else os.path.join(base, rel)
        dst = os.path.normpath(dst)
        if not to and own_file(dst, h):
            continue
        n += 1
        if progress and n % 50 == 0:
            progress(n)
        try:
            if to_real:
                subtree = os.path.join(to_real, kind)
                if os.path.islink(subtree) or not _inside(to_real, subtree):
                    raise safety.Refused("destination subtree escapes target: %s" % subtree)
                dest_root = os.path.realpath(subtree)
                walk_root = dest_root
            elif kind == "home":
                dest_root = os.path.realpath(h)
                walk_root = h
            else:
                dest_root = "/"
                walk_root = "/"
            is_dir = os.path.isdir(src) and not os.path.islink(src)
            _check_dest_safety(dest_root, dst, is_dir, walk_root=walk_root)
            if os.path.islink(src):
                link_target = os.readlink(src)
                if "\x00" in link_target:
                    raise safety.Refused("invalid symlink target")
                if to or kind == "home":
                    resolved_target = os.path.join(os.path.realpath(os.path.dirname(dst)), link_target)
                    if not _inside(dest_root, resolved_target):
                        raise safety.Refused("symlink escapes restore destination: %s -> %s" % (dst, link_target))
            if is_dir:
                if not dry:
                    safety.check_write(dst)
                    os.makedirs(dst, exist_ok=True)
                out["folders"] += 1
                continue
            parent = os.path.dirname(dst)
            if not dry:
                safety.check_write(dst)
                os.makedirs(parent, exist_ok=True)
            if os.path.lexists(dst):
                if _same(src, dst):
                    out["same"] += 1
                    continue
                if conflict == "skip":
                    out["skipped"] += 1
                    continue
                if conflict == "keep_both":
                    target = both_name(dst, when)
                    if len(out["examples"]) < 20:
                        out["examples"].append({"from": src, "to": target, "what": "keep_both"})
                    if not dry:
                        safety.check_write(target)
                        _atomic_copy(src, target)
                    out["both"] += 1
                else:
                    if os.path.isdir(dst) and not os.path.islink(dst):
                        out["skipped"] += 1
                        out["errors"].append("a folder is in the way: %s" % dst)
                        continue
                    if not dry and save_to:
                        rel_save = os.path.relpath(dst, h) if dst.startswith(h + os.sep) else dst.lstrip("/")
                        keep = os.path.join(save_to, rel_save)
                        safety.check_write(keep)
                        os.makedirs(os.path.dirname(keep), exist_ok=True)
                        _atomic_copy(dst, keep)
                        out["saved_to"] = save_to
                    if not dry:
                        _atomic_copy(src, dst)
                    out["replaced"] += 1
            else:
                if not dry:
                    _atomic_copy(src, dst)
                out["new"] += 1
            if not os.path.islink(src):
                out["bytes"] += os.lstat(src).st_size
        except (OSError, safety.Refused) as e:
            out["failed"] += 1
            if len(out["errors"]) < 50:
                out["errors"].append("%s: %s" % (dst, e))
    return out


def _atomic_copy(src, dst):
    parent = os.path.dirname(dst)
    base = os.path.basename(dst)[:40] or "file"
    fd, tmp = tempfile.mkstemp(prefix="." + base + ".", suffix=".nfua-restore", dir=parent)
    try:
        if os.path.islink(src):
            os.close(fd)
            os.unlink(tmp)
            os.symlink(os.readlink(src), tmp)
        else:
            with os.fdopen(fd, "wb") as df:
                with open(src, "rb") as sf:
                    shutil.copyfileobj(sf, df, 1024 * 1024)
                df.flush()
                os.fsync(df.fileno())
            shutil.copystat(src, tmp)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _copy(src, dst):
    _atomic_copy(src, dst)


def settings_items(snap, exists=None):
    """The settings parts present in a version (for "Restore settings"). exists(rel) -> bool for a
    version that is not a folder (encrypted)."""
    exists = exists or (lambda rel: os.path.lexists(os.path.join(snap, rel)))
    out = []
    for p in settings.SETTINGS_ITEMS + tuple(v[0] for v in settings.SETTINGS_EXTRA.values()):
        if exists("home/" + p):
            out.append("home/" + p)
    return out
