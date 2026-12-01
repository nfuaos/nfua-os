"""The drives Disk Cleanup offers: mounted local Linux file systems (read from mountinfo), with their
label as the file manager shows it. Network shares, NTFS / FAT drives, snaps and pseudo file systems
are never offered. A category belongs to the drive its folder lives on; a folder on a memory file
system (/tmp on tmpfs) counts for the system drive."""

import os

LOCAL = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "jfs", "reiserfs", "zfs", "bcachefs", "nilfs2"}


def unescape(s):
    """mountinfo / by-label escapes: \\040 (octal) and \\x20 (hex)."""
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and s[i + 1:i + 2] == "x" and len(s) >= i + 4:
            try:
                out.append(chr(int(s[i + 2:i + 4], 16)))
                i += 4
                continue
            except ValueError:
                pass
        if s[i] == "\\" and s[i + 1:i + 4].isdigit():
            out.append(chr(int(s[i + 1:i + 4], 8)))
            i += 4
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def labels(ctx):
    """{device path: label} from /dev/disk/by-label."""
    folder = ctx.at("/dev/disk/by-label")
    out = {}
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for n in names:
        try:
            target = os.path.normpath(os.path.join("/dev/disk/by-label", os.readlink(os.path.join(folder, n))))
        except OSError:
            continue
        out[target] = unescape(n)
    return out


def mounts(ctx):
    """[(mount point, fstype, source)] of local Linux file systems, the shortest mount point per source."""
    try:
        with open(os.path.join(ctx.proc, "self", "mountinfo"), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    seen = {}
    for line in lines:
        left, _, right = line.partition(" - ")
        lf, rf = left.split(), right.split()
        if len(lf) < 5 or len(rf) < 2:
            continue
        mp, fstype, src = unescape(lf[4]), rf[0], unescape(rf[1])
        if fstype not in LOCAL or mp.startswith(("/snap/", "/var/snap/", "/proc", "/sys", "/run/user/")):
            continue
        key = (src, lf[2])                      # device and major:minor
        if key not in seen or len(mp) < len(seen[key][0]):
            seen[key] = (mp, fstype, src)
    return sorted(seen.values(), key=lambda m: (m[0] != "/", m[0]))


def drives(ctx):
    """[{"mount", "path" (under ctx.root), "fstype", "source", "label", "name", "dev", "size", "free"}]."""
    lab = labels(ctx)
    out = []
    for mp, fstype, src in mounts(ctx):
        path = ctx.at(mp)
        try:
            dev = os.stat(path).st_dev
            vfs = os.statvfs(path)
        except OSError:
            continue
        label = lab.get(src, "")
        out.append({"mount": mp, "path": path, "fstype": fstype, "source": src, "label": label,
                    "name": "%s (%s)" % (label or ("System" if mp == "/" else "Local Disk"), mp),
                    "dev": dev, "size": vfs.f_blocks * vfs.f_frsize, "free": vfs.f_bavail * vfs.f_frsize})
    # the same file system mounted twice (bind mounts): keep the first
    uniq, devs = [], set()
    for d in out:
        if d["dev"] not in devs:
            devs.add(d["dev"])
            uniq.append(d)
    return uniq


def system_drive(ds):
    return next((d for d in ds if d["mount"] == "/"), ds[0] if ds else None)


def drive_for_path(ds, path):
    """The drive that holds `path` (its file system), else the system drive."""
    try:
        dev = os.stat(path).st_dev
    except OSError:
        return system_drive(ds)
    return next((d for d in ds if d["dev"] == dev), system_drive(ds))


def find(ds, wanted):
    """A drive by mount point, by a path on it, or by label; None when there is no such drive."""
    if not wanted:
        return None
    for d in ds:
        if wanted in (d["mount"], d["label"], d["name"]):
            return d
    if os.path.exists(wanted):
        try:
            dev = os.stat(wanted).st_dev
        except OSError:
            return None
        return next((d for d in ds if d["dev"] == dev), None)
    return None
