#!/usr/bin/env python3
"""Stand-in for the `gio` command: a fake GVfs world in a test folder, never a real device.

$FAKE_GVFS is the folder:
  volumes.json   [{name, monitor, activation_root, uri, mounted, uuid, unix_device, removable,
                   locked: N (the next N mounts / listings fail as a locked iPhone),
                   hide_dcim: N (the next N listings of the top show no DCIM: trusted but locked)}]
  tree/<scheme>/<host>/...   the files of mtp://host/..., afc://host/..., gphoto2://host/...
  flags.json     {"short": [rel...] copy writes half the file, "differ": [rel...] cat gives other bytes,
                  "fail_remove": [rel...]}
  calls.log      every call
Only `mount -li`, `mount URI`, `list`, `copy`, `cat`, `remove`, `info` are known."""
import json
import os
import shutil
import sys
import urllib.parse

ROOT = os.environ.get("FAKE_GVFS") or sys.exit("fake gio: $FAKE_GVFS is not set")
TREE = os.path.join(ROOT, "tree")


def log(*a):
    with open(os.path.join(ROOT, "calls.log"), "a") as f:
        f.write(" ".join(a) + "\n")


def load(name, default):
    try:
        with open(os.path.join(ROOT, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, data):
    with open(os.path.join(ROOT, name), "w") as f:
        json.dump(data, f, indent=1)


def die(text, rc=2):
    sys.stderr.write("gio: %s\n" % text)
    sys.exit(rc)


def split(uri):
    u = urllib.parse.urlsplit(uri)
    return u.scheme, urllib.parse.unquote(u.netloc), urllib.parse.unquote(u.path).strip("/")


def _base(h):
    return h.rsplit(":", 1)[0] if h.rsplit(":", 1)[-1].isdigit() and ":" in h else h


def vol_of(uri):
    """The volume of a location. AFC: the phone's services (UDID, UDID:3) share one state, as on
    a real phone (locked is locked for every service); the media root needs no volume of its own."""
    sch, host, _ = split(uri)
    vols = load("volumes.json", [])
    for v in vols:
        r = v.get("activation_root") or v.get("uri") or ""
        s2, h2, _ = split(r)
        if s2 == sch and (h2 == host or (sch == "afc" and _base(h2) == _base(host))):
            return vols, v
    return vols, None


def local(uri):
    if uri.startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlsplit(uri).path)
    sch, host, path = split(uri)
    if sch not in ("mtp", "afc", "gphoto2"):
        die("Operation not supported for %s" % uri)
    p = os.path.realpath(os.path.join(TREE, sch, host, path))
    if not (p + "/").startswith(os.path.realpath(TREE) + "/"):
        die("outside the fake tree")
    return p


def rel_of(uri):
    sch, host, path = split(uri)
    return path


def afc_mounted():
    return load("afc_mounted.json", [])


def check_ready(uri, listing_top=False):
    vols, v = vol_of(uri)
    sch, host, _ = split(uri)
    if sch == "afc" and load("flags.json", {}).get("afc_broken"):
        die("%s: Operation not supported" % uri)
    if v is None:
        if sch == "afc" and host not in afc_mounted():
            die("%s: The specified location is not mounted" % uri)
        return None
    if v.get("locked", 0) > 0:
        v["locked"] -= 1
        save("volumes.json", vols)
        die("Unhandled Lockdown error (-17): the device is password protected")
    if sch == "afc" and host != split(v.get("activation_root") or "")[1]:
        if host not in afc_mounted():
            die("%s: The specified location is not mounted" % uri)
    elif not v.get("mounted"):
        die("%s: The specified location is not mounted" % uri)
    if listing_top and v.get("hide_dcim", 0) > 0:
        v["hide_dcim"] -= 1
        save("volumes.json", vols)
        return "hide"
    return v


def mount_list():
    out = []
    for i, v in enumerate(load("volumes.json", [])):
        mon = v.get("monitor", "MTP")
        out.append("Volume(%d): %s" % (i, v["name"]))
        out.append("  Type: GProxyVolume (GProxyVolumeMonitor%s)" % mon)
        out.append("  ids:")
        if v.get("unix_device"):
            out.append("   unix-device: '%s'" % v["unix_device"])
        if v.get("uuid"):
            out.append("   uuid: '%s'" % v["uuid"])
            out.append("  uuid=%s" % v["uuid"])
        if v.get("activation_root"):
            out.append("  activation_root=%s" % v["activation_root"])
        out.append("  themed icons:  [phone]  [phone-symbolic]")
        out.append("  can_mount=%d" % (0 if v.get("mounted") else 1))
        out.append("  can_eject=0")
        out.append("  should_automount=1")
        if v.get("mounted"):
            uri = v.get("uri") or v.get("activation_root")
            out.append("  Mount(0): %s -> %s" % (v["name"], uri))
            out.append("    Type: GProxyMount (GProxyVolumeMonitor%s)" % mon)
            out.append("    default_location=%s" % uri)
            out.append("    can_unmount=1")
    print("\n".join(out))


def main():
    a = sys.argv[1:]
    if not a:
        die("no command")
    log(*a)
    cmd, rest = a[0], a[1:]
    if cmd == "mount":
        if rest[:1] in (["-li"], ["-l"], ["-il"]):
            mount_list()
            return 0
        uri = rest[-1]
        vols, v = vol_of(uri)
        sch, host, _ = split(uri)
        if sch == "afc" and load("flags.json", {}).get("afc_broken"):
            die("%s: Operation not supported" % uri)
        if sch == "afc" and (v is None or host != split(v.get("activation_root") or "")[1]):
            # the media root of a phone GIO lists only as "Documents on ...": gvfs mounts it on request
            if v is not None and v.get("locked", 0) > 0:
                v["locked"] -= 1
                save("volumes.json", vols)
                die("Unhandled Lockdown error (-17): the device is password protected")
            if not os.path.isdir(local(uri)):
                die("%s: No such device" % uri)
            m = afc_mounted()
            if host in m:
                die("Location is already mounted")
            save("afc_mounted.json", m + [host])
            return 0
        if v is None:
            die("No volume for %s" % uri)
        if v.get("locked", 0) > 0:
            v["locked"] -= 1
            save("volumes.json", vols)
            die("Unhandled Lockdown error (-17): the device is password protected")
        if v.get("mounted"):
            die("Location is already mounted")
        v["mounted"] = True
        v["uri"] = v.get("activation_root")
        save("volumes.json", vols)
        return 0
    flags = load("flags.json", {})
    if cmd == "list":
        uri = rest[-1]
        top = split(uri)[2] == ""
        st = check_ready(uri, listing_top=top)
        p = local(uri)
        if not os.path.isdir(p):
            die("%s: Error opening directory: No such file or directory" % uri)
        for n in sorted(os.listdir(p)):
            if st == "hide" and n == "DCIM":
                continue
            q = os.path.join(p, n)
            s = os.stat(q)
            typ = "directory" if os.path.isdir(q) else "regular"
            print("%s\t%d\t(%s)\ttime::modified=%d" % (uri.rstrip("/") + "/" + urllib.parse.quote(n),
                                                        s.st_size, typ, int(s.st_mtime)))
        return 0
    if cmd == "copy":
        src, dest = [x for x in rest if not x.startswith("-")][-2:]
        check_ready(src)
        sp, dp = local(src), local(dest)
        if not os.path.isfile(sp):
            die("%s: No such file" % src)
        if rel_of(src) in flags.get("short", []):
            with open(sp, "rb") as f:
                data = f.read()
            with open(dp, "wb") as f:
                f.write(data[:len(data) // 2])
            return 0
        shutil.copy2(sp, dp)
        return 0
    if cmd == "cat":
        uri = rest[-1]
        check_ready(uri)
        p = local(uri)
        if not os.path.isfile(p):
            die("%s: No such file" % uri)
        with open(p, "rb") as f:
            data = f.read()
        if rel_of(uri) in flags.get("differ", []):
            data = data[:-1] + bytes([(data[-1] + 1) % 256]) if data else b"x"
        sys.stdout.buffer.write(data)
        return 0
    if cmd == "remove":
        uri = rest[-1]
        check_ready(uri)
        if rel_of(uri) in flags.get("fail_remove", []):
            die("%s: Operation not permitted" % uri)
        p = local(uri)
        if not os.path.isfile(p):
            die("%s: No such file" % uri)
        os.remove(p)
        return 0
    if cmd == "info":
        uri = rest[-1]
        p = local(uri)
        s = os.stat(p)
        print("uri: %s\nattributes:\n  standard::size: %d\n  time::modified: %d" % (uri, s.st_size, int(s.st_mtime)))
        return 0
    die("fake gio does not know %r" % cmd)


if __name__ == "__main__":
    sys.exit(main())
