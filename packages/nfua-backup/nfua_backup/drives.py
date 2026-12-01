"""Where a folder lives: its mount, filesystem type, the filesystem UUID (or the network source)
and the folder inside it. Read from /proc/self/mountinfo and /dev/disk/by-uuid only (no programs
started). Tests point $NFUA_BACKUP_MOUNTINFO and $NFUA_BACKUP_BYUUID at stand-ins.

A chosen target is remembered by its UUID (or source) + the folder inside the filesystem, so a USB
drive is found again under a new mount point, and an empty mount folder left behind on the system
disk is never taken for the drive.
"""
import os
import shutil

NETWORK = ("cifs", "smb3", "smbfs", "nfs", "nfs4", "sshfs", "fuse.sshfs", "davfs", "fuse.rclone")
NO_LINKS = ("vfat", "msdos", "exfat", "fat", "fuse.exfat")


def _unescape(s):
    return s.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def mounts():
    """[{mount, fstype, source}] longest mount point first."""
    p = os.environ.get("NFUA_BACKUP_MOUNTINFO") or "/proc/self/mountinfo"
    out = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                a, sep, b = line.partition(" - ")
                if not sep:
                    continue
                left, right = a.split(), b.split()
                if len(left) < 5 or len(right) < 2:
                    continue
                out.append({"mount": _unescape(left[4]), "fstype": right[0], "source": _unescape(right[1])})
    except OSError:
        pass
    out.sort(key=lambda m: len(m["mount"]), reverse=True)
    return out


def uuids():
    """{device real path: uuid}."""
    d = os.environ.get("NFUA_BACKUP_BYUUID") or "/dev/disk/by-uuid"
    out = {}
    try:
        for n in os.listdir(d):
            out[os.path.realpath(os.path.join(d, n))] = n
    except OSError:
        pass
    return out


def labels():
    """{device real path: label}."""
    d = os.environ.get("NFUA_BACKUP_BYLABEL") or "/dev/disk/by-label"
    out = {}
    try:
        for n in os.listdir(d):
            out[os.path.realpath(os.path.join(d, n))] = _unescape(n.replace("\\x20", " "))
    except OSError:
        pass
    return out


def mount_of(path, table=None):
    real = os.path.realpath(path)
    for m in table if table is not None else mounts():
        mp = m["mount"]
        if real == mp or real.startswith(mp.rstrip("/") + "/") or mp == "/":
            return m
    return None


def identify(path):
    """{path, mount, fstype, source, uuid, subpath, network, links} of an existing folder."""
    real = os.path.realpath(path)
    m = mount_of(real) or {"mount": "/", "fstype": "", "source": ""}
    src = m["source"]
    dev = os.path.realpath(src) if src.startswith("/") else None
    uid = uuids().get(dev) if dev else None
    label = labels().get(dev) if dev else None
    sub = os.path.relpath(real, m["mount"])
    return {"path": real, "mount": m["mount"], "fstype": m["fstype"], "source": src, "uuid": uid, "label": label,
            "subpath": "" if sub == "." else sub, "network": m["fstype"] in NETWORK,
            "links": m["fstype"] not in NO_LINKS}


def same_drive(info, remembered):
    if not remembered:
        return True
    if remembered.get("uuid"):
        return info.get("uuid") == remembered["uuid"]
    if remembered.get("source"):
        return info.get("source") == remembered["source"] and info.get("fstype") == remembered.get("fstype")
    return True


def resolve(target, remembered):
    """(folder, None) when the remembered drive is here, else (None, why)."""
    if not target:
        return None, "No backup location chosen yet."
    if os.path.isdir(target):
        info = identify(target)
        if same_drive(info, remembered) and (not remembered or info["subpath"] == remembered.get("subpath", info["subpath"])):
            return target, None
    if remembered and remembered.get("uuid"):
        for m in mounts():
            src = m["source"]
            if src.startswith("/") and uuids().get(os.path.realpath(src)) == remembered["uuid"]:
                cand = os.path.join(m["mount"], remembered.get("subpath", ""))
                if os.path.isdir(cand):
                    return cand, None
        label = remembered.get("label") or remembered["uuid"]
        return None, "The backup drive (%s) is not connected." % label
    if remembered and remembered.get("source"):
        return None, "The network location %s is not connected." % remembered["source"]
    return None, "The backup folder %s is not there." % target


def free_bytes(path):
    v = os.environ.get("NFUA_BACKUP_FREE")          # tests: a drive that is "full"
    if v:
        return int(v)
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def links_work(folder):
    """True when hard links can be made in `folder` (tested, not guessed from the type)."""
    if os.environ.get("NFUA_BACKUP_NOLINKS"):        # tests: a FAT-like drive
        return False
    a, b = os.path.join(folder, ".nfua-link-test-a"), os.path.join(folder, ".nfua-link-test-b")
    try:
        with open(a, "w") as f:
            f.write("x")
        os.link(a, b)
        return True
    except OSError:
        return False
    finally:
        for p in (a, b):
            try:
                os.unlink(p)
            except OSError:
                pass
