#!/usr/bin/python3 -I
"""Stand-in udisks2 for the tests, on a PRIVATE dbus-daemon (never the system bus, never the real
udisksd, never a disk or loop device). Its disks are the stand-in lsblk JSON in $NFUA_DISKMGMT_FAKE:
every change edits that JSON, so the window sees it on its next read, as with real udisks.

    standin_udisks.py --bus ADDRESS --fake FOLDER     prints READY when serving

Files in FOLDER it reads / writes:
    lsblk.json          the disks (read on every call, written after every change)
    fstab               configuration items (Block.Configuration / Add / RemoveConfigurationItem)
    polkit.json         {"deny": [methods], "dismiss": [methods], "busy": [methods], "fail": {method: text}}
                        → NotAuthorizedCanObtain / NotAuthorizedDismissed / DeviceBusy / Failed
    udisks-calls.jsonl  one line per call: method, device, arguments, result
    devs/<kname>        an NTFS image (tests/ntfsimage.py) behind that volume: Mount reads it with
                        the helper's reader and refuses a read-write mount of a volume Windows did
                        not shut down (as ntfs-3g does); Repair (ntfsfix) resets its journal and its
                        dirty mark, and refuses a hibernated one
    mountinfo           the stand-in mounts with their options (ro / rw) and driver, written by
                        Mount / Unmount, read by the window as /proc/self/mountinfo
    devs/<disk kname>   the whole drive for the image writer: Block.OpenForRestore / OpenForBackup
                        hand out a file descriptor of this file (created sparse, the disk's size)
    polkit.json         also {"pull_after": N}: OpenForRestore hands out a pipe that takes N bytes
                        into the drive file, then closes and the drive vanishes (stick pulled);
                        {"corrupt": true}: OpenForBackup flips a byte first (verify mismatch)
    polkit.json         also {"ntfs3_ro_fails": true}: a read-only mount without fstype fails
                        (the kernel driver refusing to replay a journal)
"""

import argparse
import json
import os
import pwd
import sys
import uuid as uuidlib

sys.path = [p for p in sys.path if p]           # -I: no script folder imports
_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.join(os.path.dirname(_HERE), "service"), _HERE]
import dmservice                                 # noqa: E402  (the helper's reader)
import ntfsimage                                 # noqa: E402
import dbus                                      # noqa: E402
import dbus.mainloop.glib                        # noqa: E402
import dbus.service                              # noqa: E402
from gi.repository import GLib                   # noqa: E402

ROOT = "/org/freedesktop/UDisks2"
I = "org.freedesktop.UDisks2."
ERR = "org.freedesktop.UDisks2.Error."
SEC = 512
MOUNTABLE = {"ntfs", "vfat", "exfat", "ext2", "ext3", "ext4", "btrfs", "xfs", "iso9660"}
OFFLINE_RESIZE = {"ntfs", "vfat", "ext2"}         # shrink of ext3/4 is offline too (checked below)
FAKE = ""


class Err(dbus.exceptions.DBusException):
    def __init__(self, short, text):
        super().__init__(text, name=ERR + short)


def ay(s):
    return dbus.Array([dbus.Byte(c) for c in (s.encode() + b"\0")], signature="y")


def from_ay(v):
    return bytes(bytearray(int(x) for x in v)).rstrip(b"\0").decode(errors="replace")


def load():
    with open(os.path.join(FAKE, "lsblk.json")) as f:
        return json.load(f)


def save(data):
    p = os.path.join(FAKE, "lsblk.json")
    with open(p + ".tmp", "w") as f:
        json.dump(data, f, indent=1)
    os.replace(p + ".tmp", p)


def fstab():
    try:
        with open(os.path.join(FAKE, "fstab")) as f:
            return [ln.split() for ln in f if ln.strip() and not ln.startswith("#")]
    except OSError:
        return []


def save_fstab(rows):
    with open(os.path.join(FAKE, "fstab"), "w") as f:
        for r in rows:
            f.write(" ".join(r) + "\n")


def log(method, dev, args, result):
    def plain(x):
        if isinstance(x, dbus.Array) and getattr(x, "signature", "") == "y":
            return from_ay(x)
        if isinstance(x, (dict, dbus.Dictionary)):
            return {str(k): plain(v) for k, v in x.items()}
        if isinstance(x, (list, tuple, dbus.Array, dbus.Struct)):
            return [plain(v) for v in x]
        if isinstance(x, (dbus.Boolean, bool)):
            return bool(x)
        if isinstance(x, (int, dbus.UInt64, dbus.Int32, dbus.UInt32)):
            return int(x)
        return str(x)
    with open(os.path.join(FAKE, "udisks-calls.jsonl"), "a") as f:
        f.write(json.dumps({"method": method, "device": dev, "args": plain(list(args)), "result": result}) + "\n")


def polkit(method, dev, args):
    try:
        with open(os.path.join(FAKE, "polkit.json")) as f:
            pk = json.load(f)
    except (OSError, ValueError):
        pk = {}
    opts = args[-1] if args and isinstance(args[-1], (dict, dbus.Dictionary)) else {}
    if bool(opts.get("auth.no_user_interaction", True)):
        log(method, dev, args, "refused: no user interaction allowed")
        raise Err("NotAuthorizedCanObtain", "Not authorized to perform operation (no user interaction)")
    for key, short, text in (("deny", "NotAuthorizedCanObtain", "Not authorized to perform operation"),
                             ("dismiss", "NotAuthorizedDismissed", "The authentication dialog was dismissed"),
                             ("busy", "DeviceBusy", "Error: target is busy")):
        if method in pk.get(key, []):
            log(method, dev, args, "refused: " + short)
            raise Err(short, text)
    if method in (pk.get("fail") or {}):
        log(method, dev, args, "failed")
        raise Err("Failed", pk["fail"][method])


def _pk():
    try:
        with open(os.path.join(FAKE, "polkit.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def image_of(n):
    p = os.path.join(FAKE, "devs", n.get("kname") or n["name"])
    return p if os.path.isfile(p) else None


def image_state(n):
    p = image_of(n)
    if not p:
        return None
    with open(p, "rb") as f:
        return dmservice.probe_ntfs(f)["state"]


def _mountinfo(mp, add=None):
    p = os.path.join(FAKE, "mountinfo")
    try:
        lines = [ln for ln in open(p) if ln.split()[4:5] != [mp.replace(" ", "\\040")]]
    except OSError:
        lines = []
    if add:
        opts, fstype, dev = add
        lines.append("100 1 8:1 / %s %s,nosuid,nodev shared:1 - %s %s rw\n" % (mp.replace(" ", "\\040"), opts, fstype, dev))
    with open(p, "w") as f:
        f.writelines(lines)


def walk(nodes, parent=None):
    for n in nodes:
        yield n, parent
        yield from walk(n.get("children") or [], n)


def find(data, kname):
    for n, parent in walk(data["blockdevices"]):
        if (n.get("kname") or n.get("name")) == kname:
            return n, parent
    raise Err("NotFound", "No such object %s" % kname)


def mounted(n):
    mps = n.get("mountpoints")
    if mps is None:
        mp = n.get("mountpoint")
        mps = [mp] if mp else []
    return [m for m in mps if m]


def drive_of(n):
    return ROOT + "/drives/" + (n.get("kname") or n["name"]) + "_drive"


def managed():
    data = load()
    out = dbus.Dictionary({}, signature="oa{sa{sv}}")
    conf = fstab()
    for n, parent in walk(data["blockdevices"]):
        k = n.get("kname") or n["name"]
        if n.get("type") not in ("disk", "part", "rom"):
            continue
        disk = n if parent is None else parent
        ifaces = dbus.Dictionary({}, signature="sa{sv}")
        items = dbus.Array([], signature="(sa{sv})")
        for r in conf:
            if r and n.get("uuid") and r[0] == "UUID=" + n["uuid"]:
                items.append(dbus.Struct(("fstab", dbus.Dictionary({
                    "fsname": ay(r[0]), "dir": ay(r[1].replace("\\040", " ")), "type": ay(r[2]),
                    "opts": ay(r[3]), "freq": dbus.Int32(int(r[4])), "passno": dbus.Int32(int(r[5]))},
                    signature="sv")), signature="sa{sv}"))
        ifaces[I + "Block"] = dbus.Dictionary({
            "Device": ay(n.get("path") or "/dev/" + k), "Size": dbus.UInt64(int(n.get("size") or 0)),
            "Drive": dbus.ObjectPath(drive_of(disk)), "IdType": n.get("fstype") or "",
            "IdLabel": n.get("label") or "", "IdUUID": n.get("uuid") or "", "Configuration": items},
            signature="sv")
        if parent is None and n.get("pttype"):
            ifaces[I + "PartitionTable"] = dbus.Dictionary({"Type": n["pttype"]}, signature="sv")
        if parent is not None:
            ifaces[I + "Partition"] = dbus.Dictionary({
                "Number": dbus.UInt32(int("".join(c for c in k[len(parent['kname']):] if c.isdigit()) or 0)),
                "Offset": dbus.UInt64(int(n.get("start") or 0) * SEC), "Size": dbus.UInt64(int(n.get("size") or 0)),
                "Table": dbus.ObjectPath(ROOT + "/block_devices/" + parent["kname"]),
                "Flags": dbus.UInt64(int(n.get("partflags") or "0", 16) if str(n.get("partflags") or "0").startswith("0x") else 0),
                "Type": n.get("parttype") or ""}, signature="sv")
        if n.get("fstype") in MOUNTABLE:
            ifaces[I + "Filesystem"] = dbus.Dictionary({
                "MountPoints": dbus.Array([ay(m) for m in mounted(n)], signature="ay"),
                "Size": dbus.UInt64(int(n.get("fssize") or 0))}, signature="sv")
        out[dbus.ObjectPath(ROOT + "/block_devices/" + k)] = ifaces
        if parent is None:
            out[dbus.ObjectPath(drive_of(n))] = dbus.Dictionary({I + "Drive": dbus.Dictionary({
                "Model": n.get("model") or "", "Serial": n.get("serial") or "",
                "Removable": bool(n.get("rm")) or bool(n.get("hotplug"))}, signature="sv")}, signature="sa{sv}")
    return out


class Manager(dbus.service.Object):
    @dbus.service.method(I + "Manager", in_signature="s", out_signature="(bs)")
    def CanFormat(self, t):
        return (t in ("ntfs", "vfat", "exfat", "ext4", "gpt", "dos"), "" if t != "xfs" else "mkfs.xfs")

    @dbus.service.method(I + "Manager", in_signature="s", out_signature="(bts)")
    def CanResize(self, t):
        ok = t in ("ntfs", "vfat", "ext4", "ext3", "ext2", "xfs", "btrfs")
        return (ok, dbus.UInt64(30 if ok else 0), "" if ok else "")

    @dbus.service.method(I + "Manager", in_signature="s", out_signature="(bs)")
    def CanRepair(self, t):
        return (t == "ntfs", "" if t == "ntfs" else "")

    @dbus.service.method(I + "Manager", in_signature="s", out_signature="(bs)")
    def CanCheck(self, t):
        return (t == "ntfs", "")

    @dbus.service.method("io.github.nfuaos.diskmgmt.StandIn", in_signature="", out_signature="s")
    def Hello(self):
        return "stand-in udisks2 for nfua-diskmgmt tests"


class Root(dbus.service.Object):
    @dbus.service.method("org.freedesktop.DBus.ObjectManager", in_signature="", out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return managed()


def _user_mount(n):
    user = os.environ.get("NFUA_DISKMGMT_USER") or pwd.getpwuid(os.getuid()).pw_name
    for r in fstab():
        if n.get("uuid") and r[0] == "UUID=" + n["uuid"]:
            return r[1]
    return "/run/media/%s/%s" % (user, n.get("label") or n.get("uuid"))


def _node(rel):
    data = load()
    n, parent = find(data, rel.strip("/"))
    return data, n, parent


class PartitionResize:
    """Partition.Resize (a mixin: dbus-python looks a method up by name per class, and Filesystem
    has a Resize too)."""
    _node = staticmethod(_node)

    @dbus.service.method(I + "Partition", in_signature="ta{sv}", out_signature="", rel_path_keyword="rel")
    def Resize(self, size, o, rel=None):
        data, n, parent = self._node(rel)
        polkit("Partition.Resize", n["path"], [size, o])
        size = int(size)
        start = int(n["start"])
        nxt = min([int(c["start"]) for c in parent["children"] if int(c.get("start") or 0) > start] +
                  [int(parent["size"]) // SEC - 34])
        if start + size // SEC > nxt:
            raise Err("Failed", "Error resizing partition: no room after it")
        if size < int(n.get("fs_size") or 0):
            raise Err("Failed", "Error resizing partition: smaller than its file system")
        n["size"] = size
        save(data)
        log("Partition.Resize", n["path"], [size, o], "ok")



class Blocks(dbus.service.FallbackObject, PartitionResize):
    """Every /org/freedesktop/UDisks2/block_devices/<kname>."""
    _node = staticmethod(_node)

    # --- Block: the image writer's file descriptors
    def _drive_file(self, n):
        p = os.path.join(FAKE, "devs", n.get("kname") or n["name"])
        if not os.path.exists(p):
            with open(p, "wb") as f:
                f.truncate(int(n.get("size") or 0))
        return p

    @dbus.service.method(I + "Block", in_signature="a{sv}", out_signature="h", rel_path_keyword="rel")
    def OpenForRestore(self, o, rel=None):
        data = load()
        n, parent = find(data, rel.strip("/"))
        polkit("OpenForRestore", n["path"], [o])
        if any(mounted(c) for c, _ in walk([n])):
            log("OpenForRestore", n["path"], [o], "refused: DeviceBusy")
            raise Err("DeviceBusy", "Error opening %s: a file system on it is mounted" % n["path"])
        path = self._drive_file(n)
        pk = _pk()
        n["children"] = []                       # what was on it is gone (udev re-reads it after close)
        n["pttype"] = None
        n["fstype"] = None
        n["label"] = None
        save(data)
        if pk.get("pull_after") is not None:
            rfd, wfd = os.pipe()
            limit = int(pk["pull_after"])

            def drain():
                got = 0
                with open(path, "r+b") as f:
                    while got < limit:
                        b = os.read(rfd, min(65536, limit - got))
                        if not b:
                            break
                        f.write(b)
                        got += len(b)
                os.close(rfd)
                d2 = load()
                d2["blockdevices"] = [d for d in d2["blockdevices"] if (d.get("kname") or d["name"]) != n["kname"]]
                save(d2)
            import threading
            threading.Thread(target=drain, daemon=True).start()
            log("OpenForRestore", n["path"], [o], "ok (pipe, pulled after %d)" % limit)
            out = dbus.types.UnixFd(wfd)
            os.close(wfd)
            return out
        fd = os.open(path, os.O_WRONLY)
        log("OpenForRestore", n["path"], [o], "ok")
        out = dbus.types.UnixFd(fd)
        os.close(fd)
        return out

    @dbus.service.method(I + "Block", in_signature="a{sv}", out_signature="h", rel_path_keyword="rel")
    def OpenForBackup(self, o, rel=None):
        data = load()
        n, parent = find(data, rel.strip("/"))
        polkit("OpenForBackup", n["path"], [o])
        path = self._drive_file(n)
        if _pk().get("corrupt"):
            with open(path, "r+b") as f:
                f.seek(1000)
                b = f.read(1)
                f.seek(1000)
                f.write(bytes([(b[0] if b else 0) ^ 0xFF]))
        fd = os.open(path, os.O_RDONLY)
        log("OpenForBackup", n["path"], [o], "ok")
        out = dbus.types.UnixFd(fd)
        os.close(fd)
        return out

    # --- Filesystem
    @dbus.service.method(I + "Filesystem", in_signature="a{sv}", out_signature="s", rel_path_keyword="rel")
    def Mount(self, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("Mount", n["path"], [o])
        if mounted(n):
            log("Mount", n["path"], [o], "refused: AlreadyMounted")
            raise Err("AlreadyMounted", "Device %s is already mounted at `%s'." % (n["path"], mounted(n)[0]))
        opts = str(o.get("options", ""))
        ro = "ro" in opts.split(",")
        fstype = str(o.get("fstype", ""))
        state = image_state(n)
        if state in ("hibernated", "unclean") and not ro:
            log("Mount", n["path"], [o], "refused: Windows owns it")
            raise Err("Failed", "Error mounting %s: wrong fs type, bad option, bad superblock: %s" % (
                n["path"], "Windows is hibernated, refused to mount." if state == "hibernated" else
                "The disk contains an unclean file system (0, 0). Metadata kept in Windows cache, refused to mount."))
        if ro and not fstype and state in ("hibernated", "unclean") and _pk().get("ntfs3_ro_fails"):
            log("Mount", n["path"], [o], "refused: ntfs3 cannot replay")
            raise Err("Failed", "Error mounting %s: ntfs3: failed to replay log file. Can't mount rw!" % n["path"])
        mp = _user_mount(n)
        n["mountpoints"] = [mp]
        if n.get("fstype") == "ntfs":
            _mountinfo(mp, ("ro" if ro else "rw", "fuseblk" if fstype == "ntfs" else "ntfs3", n["path"]))
        n["fssize"] = n.get("fs_size") or (n["size"] - 4096)
        n["fsavail"] = n["fssize"] // 3
        n["fsused"] = n["fssize"] - n["fsavail"]
        save(data)
        log("Mount", n["path"], [o], "ok " + mp)
        return mp

    @dbus.service.method(I + "Filesystem", in_signature="a{sv}", out_signature="", rel_path_keyword="rel")
    def Unmount(self, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("Unmount", n["path"], [o])
        if not mounted(n):
            raise Err("NotMounted", "Device `%s' is not mounted" % n["path"])
        _mountinfo(mounted(n)[0])
        n["mountpoints"] = []
        n["fsavail"] = n["fssize"] = n["fsused"] = None
        save(data)
        log("Unmount", n["path"], [o], "ok")

    @dbus.service.method(I + "Filesystem", in_signature="a{sv}", out_signature="b", rel_path_keyword="rel")
    def Repair(self, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("Repair", n["path"], [o])
        if mounted(n):
            raise Err("DeviceBusy", "Error repairing %s: the file system is mounted" % n["path"])
        img = image_of(n)
        if img and image_state(n) == "hibernated":
            log("Repair", n["path"], [o], "refused: hibernated")
            raise Err("Failed", "Error repairing %s: Windows is hibernated, refused to mount." % n["path"])
        if img:
            ntfsimage.rebuild(img, unclean=False, dirty=False, chkd=False)
        log("Repair", n["path"], [o], "ok")
        return True

    @dbus.service.method(I + "Filesystem", in_signature="ta{sv}", out_signature="", rel_path_keyword="rel")
    def Resize(self, size, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("Filesystem.Resize", n["path"], [size, o])
        fs = n.get("fstype")
        new = int(size) or int(n["size"])
        cur = int(n.get("fs_size") or n["size"])
        if mounted(n) and (fs in OFFLINE_RESIZE or (new < cur and fs in ("ext3", "ext4"))):
            raise Err("Failed", "Error resizing filesystem on %s: the file system must be unmounted" % n["path"])
        if new > int(n["size"]):
            raise Err("Failed", "Error resizing filesystem: bigger than the partition")
        if new < int(n.get("min_size") or 0):
            raise Err("Failed", "Error resizing filesystem: too small (minimum %d)" % int(n["min_size"]))
        n["fs_size"] = new
        save(data)
        log("Filesystem.Resize", n["path"], [size, o], "ok")

    @dbus.service.method(I + "Filesystem", in_signature="sa{sv}", out_signature="", rel_path_keyword="rel")
    def SetLabel(self, label, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("SetLabel", n["path"], [label, o])
        if mounted(n) and n.get("fstype") in ("ntfs", "vfat", "exfat"):
            raise Err("Failed", "Error setting label: the file system must be unmounted")
        n["label"] = str(label) or None
        save(data)
        log("SetLabel", n["path"], [label, o], "ok")

    # --- Block
    @dbus.service.method(I + "Block", in_signature="sa{sv}", out_signature="", rel_path_keyword="rel")
    def Format(self, t, o, rel=None):
        data, n, parent = self._node(rel)
        polkit("Format", n["path"], [t, o])
        pk = _pk()
        want = int((pk.get("busy_times") or {}).get("Format", 0))
        if want:
            cp = os.path.join(FAKE, "busy-count.json")
            try:
                got = json.load(open(cp))
            except (OSError, ValueError):
                got = 0
            if got < want:
                json.dump(got + 1, open(cp, "w"))
                again = pk.get("remount_on_busy")
                if again:                         # a desktop automounter mounts it again meanwhile
                    for c, _p in walk(n.get("children") or []):
                        if c.get("kname") == again and not mounted(c):
                            c["mountpoints"] = ["/run/media/user/" + (c.get("label") or c["kname"])]
                    save(data)
                log("Format", n["path"], [t, o], "refused: busy")
                raise Err("Failed", "Error wiping device: Failed to open the device '%s': Device or resource busy"
                          % n["path"])
        if mounted(n) or any(mounted(c) for c, _ in walk(n.get("children") or [])):
            raise Err("DeviceBusy", "Error formatting %s: device is mounted" % n["path"])
        t = str(t)
        if t in ("gpt", "dos"):
            n["children"] = []
            n["pttype"] = t
            n["ptuuid"] = str(uuidlib.uuid4()) if t == "gpt" else "%08x" % (uuidlib.uuid4().int & 0xffffffff)
            n["fstype"] = None
            n["label"] = None
            n["uuid"] = None
        else:
            n["fstype"] = t
            n["label"] = str(o.get("label", "")) or None
            n["uuid"] = str(uuidlib.uuid4()) if t.startswith("ext") else uuidlib.uuid4().hex[:16].upper()
            n["fs_size"] = n["size"]
            n.pop("min_size", None)
            if parent is not None and o.get("update-partition-type"):
                if parent.get("pttype") == "dos":
                    n["parttype"] = {"ntfs": "0x7", "exfat": "0x7", "vfat": "0xc"}.get(t, "0x83")
                else:
                    n["parttype"] = ("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7" if t in ("ntfs", "vfat", "exfat")
                                     else "0fc63daf-8483-4772-8e79-3d69d8477de4")
        save(data)
        log("Format", n["path"], [t, o], "ok")

    @dbus.service.method(I + "Block", in_signature="(sa{sv})a{sv}", out_signature="", rel_path_keyword="rel")
    def AddConfigurationItem(self, item, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("AddConfigurationItem", n["path"], [item, o])
        kind, d = item
        if kind != "fstab":
            raise Err("Failed", "only fstab items in the stand-in")
        rows = fstab()
        rows.append([from_ay(d["fsname"]), from_ay(d["dir"]).replace(" ", "\\040"), from_ay(d["type"]),
                     from_ay(d["opts"]), str(int(d["freq"])), str(int(d["passno"]))])
        save_fstab(rows)
        log("AddConfigurationItem", n["path"], [item, o], "ok")

    @dbus.service.method(I + "Block", in_signature="(sa{sv})a{sv}", out_signature="", rel_path_keyword="rel")
    def RemoveConfigurationItem(self, item, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("RemoveConfigurationItem", n["path"], [item, o])
        kind, d = item
        rows = fstab()
        keep = [r for r in rows if not (r[0] == from_ay(d["fsname"]) and r[1].replace("\\040", " ") == from_ay(d["dir"]))]
        if len(keep) == len(rows):
            raise Err("Failed", "no such configuration item")
        save_fstab(keep)
        log("RemoveConfigurationItem", n["path"], [item, o], "ok")

    # --- Partition
    @dbus.service.method(I + "Partition", in_signature="a{sv}", out_signature="", rel_path_keyword="rel")
    def Delete(self, o, rel=None):
        data, n, parent = self._node(rel)
        polkit("Delete", n["path"], [o])
        if parent is None:
            raise Err("Failed", "not a partition")
        if mounted(n):
            raise Err("DeviceBusy", "Error deleting partition %s: device is mounted" % n["path"])
        parent["children"] = [c for c in parent["children"] if c is not n]
        save(data)
        log("Delete", n["path"], [o], "ok")

    @dbus.service.method(I + "Partition", in_signature="ta{sv}", out_signature="", rel_path_keyword="rel")
    def SetFlags(self, flags, o, rel=None):
        data, n, _p = self._node(rel)
        polkit("SetFlags", n["path"], [flags, o])
        n["partflags"] = "0x%x" % int(flags) if int(flags) else None
        save(data)
        log("SetFlags", n["path"], [flags, o], "ok")

    # --- PartitionTable
    @dbus.service.method(I + "PartitionTable", in_signature="ttssa{sv}sa{sv}", out_signature="o", rel_path_keyword="rel")
    def CreatePartitionAndFormat(self, offset, size, ptype, name, o, fs, fo, rel=None):
        data, n, _p = self._node(rel)
        polkit("CreatePartitionAndFormat", n["path"], [offset, size, ptype, name, o, fs, fo])
        if not n.get("pttype"):
            raise Err("Failed", "Error creating partition on %s: no partition table" % n["path"])
        kids = n.setdefault("children", [])
        start = -(-int(offset) // SEC // 2048) * 2048
        end = start + int(size) // SEC
        for c in kids:
            cs, ce = int(c["start"]), int(c["start"]) + int(c["size"]) // SEC
            if start < ce and cs < end:
                raise Err("Failed", "Error creating partition: overlaps %s" % c["name"])
        nums = {int("".join(ch for ch in c["kname"][len(n["kname"]):] if ch.isdigit()) or 0) for c in kids}
        num = next(i for i in range(1, 129) if i not in nums)
        k = "%s%s%d" % (n["kname"], "p" if n["kname"][-1].isdigit() else "", num)
        fs = str(fs)
        kids.append({"name": k, "kname": k, "path": "/dev/" + k, "type": "part", "size": int(size),
                     "fstype": fs, "fsver": None, "label": str(fo.get("label", "")) or None,
                     "uuid": str(uuidlib.uuid4()) if fs.startswith("ext") else uuidlib.uuid4().hex[:16].upper(),
                     "partuuid": str(uuidlib.uuid4()), "parttype": str(ptype), "parttypename": None,
                     "partlabel": None, "partflags": None, "pttype": None, "ptuuid": None, "mountpoints": [],
                     "fsavail": None, "fssize": None, "fsused": None, "pkname": n["kname"], "start": start,
                     "log-sec": SEC})
        if _pk().get("automount_new"):           # a desktop automounter mounts the new volume at once
            kids[-1]["mountpoints"] = ["/run/media/user/" + (kids[-1]["label"] or k)]
        save(data)
        log("CreatePartitionAndFormat", n["path"], [offset, size, ptype, name, o, fs, fo], "ok " + k)
        return dbus.ObjectPath(ROOT + "/block_devices/" + k)


class Drives(dbus.service.FallbackObject):
    @dbus.service.method(I + "Drive", in_signature="a{sv}", out_signature="", rel_path_keyword="rel")
    def PowerOff(self, o, rel=None):
        data = load()
        k = rel.strip("/").rsplit("_drive", 1)[0]
        n, _p = find(data, k)
        polkit("PowerOff", n["path"], [o])
        if not (n.get("rm") or n.get("hotplug")):
            raise Err("Failed", "Error powering off drive: not removable")
        if any(mounted(c) for c, _ in walk([n])):
            raise Err("DeviceBusy", "Error powering off: a file system on it is mounted")
        data["blockdevices"] = [d for d in data["blockdevices"] if d is not n]
        save(data)
        log("PowerOff", n["path"], [o], "ok")


def main():
    global FAKE
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", required=True)
    ap.add_argument("--fake", required=True)
    a = ap.parse_args()
    if "system_bus_socket" in a.bus:
        sys.exit("stand-in udisks refuses the system bus")
    FAKE = a.fake
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.bus.BusConnection(a.bus)
    name = dbus.service.BusName("org.freedesktop.UDisks2", bus)
    objs = [Root(bus, ROOT), Manager(bus, ROOT + "/Manager"), Blocks(bus, ROOT + "/block_devices"),
            Drives(bus, ROOT + "/drives")]
    print("READY", flush=True)
    loop = GLib.MainLoop()
    bus.call_on_disconnection(lambda *_: loop.quit())
    loop.run()
    del name, objs


if __name__ == "__main__":
    main()
