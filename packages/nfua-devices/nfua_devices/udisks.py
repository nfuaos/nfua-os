"""USB storage through udisks2 (org.freedesktop.UDisks2): which drive is behind a disk, and
Eject (unmount every file system on it, then power it off, or eject the medium).
The user's click only; polkit asks for a password where udisks' policy wants one."""

from nfua_devices import gate, sysbus

DEST = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
DRIVE = "org.freedesktop.UDisks2.Drive"
BLOCK = "org.freedesktop.UDisks2.Block"
FS = "org.freedesktop.UDisks2.Filesystem"


def _opts():
    return {"auth.no_user_interaction": sysbus.GLib.Variant("b", False)}


def _bytes(v):
    if isinstance(v, (bytes, bytearray)):
        b = bytes(v)
    else:
        b = bytes(bytearray(v or []))
    return b.rstrip(b"\0").decode("utf-8", "replace")


def state():
    """{"ok": bool, "drives": {device node: {...}}}: every drive by the device node of its disk."""
    out = {"ok": False, "drives": {}, "fake": sysbus.fake()}
    try:
        if not sysbus.has_owner(DEST):
            out["why"] = "the disk service (udisks2) is not running"
            return out
        objs = sysbus.managed_objects(DEST, ROOT)
    except (sysbus.BusRefused, sysbus.BusError) as e:
        out["why"] = str(e)
        return out
    drives = {p: i[DRIVE] for p, i in objs.items() if DRIVE in i}
    blocks = {p: i for p, i in objs.items() if BLOCK in i}
    for bp, ifs in sorted(blocks.items()):
        b = ifs[BLOCK]
        dpath = b.get("Drive", "/")
        if dpath not in drives:
            continue
        node = _bytes(b.get("Device"))
        d = drives[dpath]
        rec = out["drives"].setdefault(dpath, {
            "path": dpath, "vendor": d.get("Vendor", ""), "model": d.get("Model", ""),
            "bus": d.get("ConnectionBus", ""), "removable": bool(d.get("Removable")),
            "ejectable": bool(d.get("Ejectable")), "can_power_off": bool(d.get("CanPowerOff")),
            "size": int(d.get("Size") or 0), "nodes": [], "mounts": [], "filesystems": []})
        rec["nodes"].append(node)
        if FS in ifs:
            mps = [_bytes(m) for m in ifs[FS].get("MountPoints", [])]
            rec["filesystems"].append({"block": bp, "node": node, "label": b.get("IdLabel", ""),
                                       "type": b.get("IdType", ""), "mounts": mps})
            rec["mounts"] += mps
    out["ok"] = True
    by_node = {}
    for rec in out["drives"].values():
        for n in rec["nodes"]:
            by_node[n] = rec
    out["by_node"] = by_node
    return out


class Refused(Exception):
    pass


def eject(drive):
    """Unmount every mounted file system of the drive, then power it off (or eject)."""
    why = gate.check(sysbus.fake())
    if why:
        raise Refused(why)
    for fs in drive["filesystems"]:
        if fs["mounts"]:
            sysbus.call(DEST, fs["block"], FS, "Unmount", (_opts(),), "(a{sv})", auth=True)
    if drive["can_power_off"]:
        sysbus.call(DEST, drive["path"], DRIVE, "PowerOff", (_opts(),), "(a{sv})", auth=True)
    elif drive["ejectable"]:
        sysbus.call(DEST, drive["path"], DRIVE, "Eject", (_opts(),), "(a{sv})", auth=True)


def plan(drive):
    steps = ["Filesystem.Unmount %s (%s)" % (f["node"], ", ".join(f["mounts"]))
             for f in drive["filesystems"] if f["mounts"]]
    steps.append("Drive.%s %s" % ("PowerOff" if drive["can_power_off"] else "Eject", drive["path"]))
    return steps
