"""Backups of profiles before a change, and the change log.

    folder()                         ~/.local/share/nfua/network (made 0700 on first write)
    save_backup(profile)             backup/<uuid>-<YYYYmmdd-HHMMSS>.gvariant (profile text WITHOUT secrets); path
    backups(uuid=None)               [(path, time)] newest first
    load_backup(path)                nm.Profile
    log(action, target, result, detail="")    one tab-separated line in changes.log (never a secret)
    lines(n=50)                      the last lines of changes.log
"""
import os
import time

from . import ID


def folder(create=False):
    from nfua_common import paths
    return paths.data_dir(ID, create=create)


def _backup_dir(create=False):
    d = os.path.join(folder(create), "backup")
    if create:
        os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def save_backup(profile, now=None):
    p = profile.without_secrets()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now or time.time()))
    d = _backup_dir(create=True)
    base = os.path.join(d, "%s-%s" % (p.uuid or "noid", stamp))
    path, n = base + ".gvariant", 1
    while os.path.exists(path):
        n += 1
        path = "%s-%d.gvariant" % (base, n)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(p.text() + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def backups(uuid=None):
    d = _backup_dir()
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".gvariant") or (uuid and not n.startswith(uuid + "-")):
            continue
        p = os.path.join(d, n)
        try:
            out.append((p, os.path.getmtime(p)))
        except OSError:
            pass
    out.sort(key=lambda x: (-x[1], x[0]))
    return out


def load_backup(path, profile_path=None):
    from .nm import parse_profile_text
    with open(path) as f:
        return parse_profile_text(f.read(), profile_path)


def log(action, target, result, detail=""):
    def clean(s):
        return str(s).replace("\t", " ").replace("\n", " ")[:400]
    line = "\t".join((time.strftime("%Y-%m-%d %H:%M:%S"), clean(action), clean(target), clean(result), clean(detail)))
    try:
        d = folder(create=True)
        with open(os.path.join(d, "changes.log"), "a") as f:
            f.write(line + "\n")
    except OSError:
        pass
    return line


def lines(n=50):
    try:
        with open(os.path.join(folder(), "changes.log")) as f:
            return f.read().splitlines()[-n:]
    except OSError:
        return []
