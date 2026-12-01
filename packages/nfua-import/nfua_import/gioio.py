"""The `gio` command: phones and cameras through GVfs (mtp://, afc://, gphoto2://) and GIO's
volume monitors. Every call goes through `run()`, so a test swaps the whole world by naming a
stand-in in $NFUA_IMPORT_GIO; inside a test harness the real `gio` is never used (no test can
reach a real phone).

No FUSE path is needed (gvfs-fuse is not installed): listing, copying, reading and removing use
`gio list / copy / cat / remove`.
"""
import hashlib
import os
import re
import shutil
import subprocess
import urllib.parse

from . import safety

GVFS_SCHEMES = ("mtp", "afc", "gphoto2")
LOCK_WORDS = ("password protected", "passcode", "locked", "trust", "pair", "lockdown", "unlock")


class GioError(Exception):
    def __init__(self, text, rc=1):
        super().__init__(text.strip() or "gio failed (%s)" % rc)
        self.rc = rc

    @property
    def locked(self):
        return is_locked_text(str(self))


def is_locked_text(text):
    t = (text or "").lower()
    return any(w in t for w in LOCK_WORDS)


def command():
    c = os.environ.get("NFUA_IMPORT_GIO")
    if c:
        return c
    if safety.in_harness():
        raise safety.Refused("test harness without a stand-in gio ($NFUA_IMPORT_GIO): no real device is used")
    c = shutil.which("gio")
    if not c:
        raise GioError("the gio command is missing")
    return c


def run(args, timeout=60, binary=False):
    try:
        p = subprocess.run([command()] + list(args), capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise GioError("gio %s did not answer in %d s" % (args[0], timeout)) from None
    except OSError as e:
        raise GioError("gio could not start: %s" % e) from None
    out = p.stdout if binary else p.stdout.decode("utf-8", "replace")
    return p.returncode, out, p.stderr.decode("utf-8", "replace")


def scheme(uri):
    return uri.split(":", 1)[0].lower() if "://" in uri else ""


def host(uri):
    """mtp://Google_Pixel_7_ABC/ -> Google_Pixel_7_ABC (percent decoded)."""
    rest = uri.split("://", 1)[1] if "://" in uri else uri       # not urlsplit: "[usb:001,005]" is no IP
    return urllib.parse.unquote(rest.split("/", 1)[0])


def child(uri, name):
    return uri.rstrip("/") + "/" + urllib.parse.quote(name)


def safe_name(name):
    """Validate a single decoded path component (reject empty, ., .., separators, NUL)."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("unsafe file name: %r" % name)
    return name


def basename(uri):
    raw = urllib.parse.unquote(uri.rstrip("/").rsplit("/", 1)[-1])
    return safe_name(raw)


# ---- the volume monitor --------------------------------------------------------------------

_HEAD = re.compile(r"^(\s*)(Drive|Volume|Mount)\((\d+)\):\s?(.*)$")
_TYPE = re.compile(r"^\s*Type:\s*(\S+)\s*\((\S+)\)")
_ID = re.compile(r"^\s+([a-z0-9-]+):\s*'(.*)'\s*$")
_KV = re.compile(r"^\s+([a-z_]+)=(.*)$")


def parse_mounts(text):
    """`gio mount -li` -> [entry]: one per Volume (with its Mount if it has one) and one per
    Mount without a Volume. entry: kind (volume | mount), name, monitor (MTP, AFC, GPhoto2,
    UDisks2 ...), uri (the mount's root, or ''), activation_root, uuid, unix_device, drive,
    can_mount, mounted, removable (the drive's)."""
    out, drive, vol, cur = [], None, None, None
    for line in text.splitlines():
        m = _HEAD.match(line)
        if m:
            indent, what, name = len(m.group(1)), m.group(2), m.group(4)
            if what == "Drive":
                drive = {"name": name, "removable": False}
                vol = None
                cur = drive
                continue
            if what == "Volume":
                if indent == 0:
                    drive = None
                vol = {"kind": "volume", "name": name, "monitor": "", "uri": "", "activation_root": "",
                       "uuid": "", "unix_device": "", "drive": drive["name"] if drive else "",
                       "can_mount": False, "mounted": False,
                       "removable": bool(drive and drive.get("removable"))}
                out.append(vol)
                cur = vol
                continue
            # Mount
            mname, _, uri = name.partition(" -> ")
            if indent == 0:
                drive, vol = None, None
            if vol is not None and indent > 0:
                vol["uri"], vol["mounted"] = uri.strip(), True
                cur = {"_mount_of": vol}
            else:
                ent = {"kind": "mount", "name": mname.strip(), "monitor": "", "uri": uri.strip(),
                       "activation_root": "", "uuid": "", "unix_device": "", "drive": "",
                       "can_mount": False, "mounted": True, "removable": False}
                out.append(ent)
                cur = ent
            continue
        if cur is None:
            continue
        target = cur.get("_mount_of") or cur
        m = _TYPE.match(line)
        if m:
            if "_mount_of" not in cur:
                mon = m.group(2)
                mon = mon[len("GProxyVolumeMonitor"):] if mon.startswith("GProxyVolumeMonitor") else mon
                target["monitor"] = target.get("monitor") or mon
            continue
        m = _ID.match(line)
        if m and cur is target and "kind" in cur:
            if m.group(1) == "uuid":
                target["uuid"] = m.group(2)
            elif m.group(1) == "unix-device":
                target["unix_device"] = m.group(2)
            continue
        m = _KV.match(line)
        if m:
            k, v = m.group(1), m.group(2).strip()
            if cur is drive and k == "is_removable":
                drive["removable"] = v == "1"
            elif "kind" in cur:
                if k == "activation_root":
                    cur["activation_root"] = v
                elif k == "uuid" and not cur["uuid"]:
                    cur["uuid"] = v
                elif k == "can_mount":
                    cur["can_mount"] = v == "1"
            elif "_mount_of" in cur and k == "default_location" and not target["uri"]:
                target["uri"] = v
    for e in out:
        if not e["monitor"]:
            e["monitor"] = {"mtp": "MTP", "afc": "AFC", "gphoto2": "GPhoto2"}.get(
                scheme(e["uri"] or e["activation_root"]), "")
    return out


def mounts():
    rc, out, err = run(["mount", "-li"], timeout=30)
    if rc != 0 and not out.strip():
        raise GioError(err, rc)
    return parse_mounts(out)


def mount(uri, timeout=60):
    """Mount a GVfs location (the volume's activation root). Already mounted counts as done."""
    rc, out, err = run(["mount", uri], timeout=timeout)
    if rc != 0 and "already mounted" not in err.lower():
        raise GioError(err or out, rc)
    return True


# ---- files ------------------------------------------------------------------------------------

def list_dir(uri, timeout=120):
    """[{uri, name, size, dir, mtime}] of one folder (hidden entries too)."""
    rc, out, err = run(["list", "-h", "-l", "-u", "-a", "standard::type,standard::size,time::modified",
                        uri], timeout=timeout)
    if rc != 0:
        raise GioError(err or out, rc)
    res = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or "://" not in parts[0]:
            continue
        u = parts[0]
        try:
            name = basename(u)
        except ValueError:
            continue
        try:
            size = int(parts[1])
        except ValueError:
            size = 0
        typ = parts[2].strip("()")
        mtime = None
        for a in parts[3:]:
            if a.startswith("time::modified="):
                try:
                    mtime = int(a.split("=", 1)[1])
                except ValueError:
                    pass
        res.append({"uri": u, "name": name, "size": size, "dir": typ == "directory", "mtime": mtime})
    return res


def copy(src, dest, timeout=1800):
    """One file to a local path (overwrites the path: callers give a fresh staging name)."""
    rc, out, err = run(["copy", "-T", "--preserve", src, "file://" + urllib.parse.quote(os.path.abspath(dest))],
                       timeout=timeout)
    if rc != 0:
        raise GioError(err or out, rc)
    if not os.path.isfile(dest):
        raise GioError("gio copy ended but %s is not there" % os.path.basename(dest))
    return dest


def remove(uri):
    rc, out, err = run(["remove", uri], timeout=120)
    if rc != 0:
        raise GioError(err or out, rc)
    return True


def read(uri, timeout=600):
    rc, out, err = run(["cat", uri], timeout=timeout, binary=True)
    if rc != 0:
        raise GioError(err, rc)
    return out


def head(uri, n, timeout=60):
    """The first n bytes of a file (stops reading early)."""
    try:
        p = subprocess.Popen([command(), "cat", uri], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
    except OSError as e:
        raise GioError("gio could not start: %s" % e) from None
    try:
        data = p.stdout.read(n)
    finally:
        p.stdout.close()
        try:
            p.kill()
        except OSError:
            pass
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass
    return data


def sha256(uri, timeout=1800):
    """Content hash read from the device (`gio cat` streamed)."""
    try:
        p = subprocess.Popen([command(), "cat", uri], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL)
    except OSError as e:
        raise GioError("gio could not start: %s" % e) from None
    h = hashlib.sha256()
    for chunk in iter(lambda: p.stdout.read(1 << 20), b""):
        h.update(chunk)
    err = p.stderr.read().decode("utf-8", "replace")
    rc = p.wait(timeout=timeout)
    if rc != 0:
        raise GioError(err, rc)
    return h.hexdigest()
