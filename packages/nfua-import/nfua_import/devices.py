"""The devices photos can come from: phones (MTP), iPhones (AFC), cameras (gphoto2) seen by GIO's
volume monitors, memory cards and camera drives mounted by udisks (a DCIM folder at the top),
and any folder named on the command line.

Every device gets a STABLE id that stays the same across plug-ins (never the name alone and
never the USB port): mtp:<vendor_model_serial>, afc:<UDID>, gphoto2:<model[_serial]>,
uuid:<filesystem uuid>, path:<folder>.
"""
import os
import re
import urllib.parse

from . import gioio

KIND_TEXT = {"phone": "Phone", "iphone": "Phone", "camera": "Camera", "card": "Memory card", "folder": "Folder"}
LOCKED_TEXT = "Unlock your phone and tap Trust"
LOCKED_MORE = ("Connected, but the phone does not share its photos yet. Unlock it; if it asks "
               "\"Trust this computer?\", tap Trust. This window tries again by itself.")


def _local(uri):
    if uri.startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlsplit(uri).path)
    return None


def _gphoto_id(host, name):
    if not host or re.fullmatch(r"\[?usb:[0-9,]+\]?", host):
        return "gphoto2:" + re.sub(r"\s+", "_", name.strip())
    return "gphoto2:" + host


def from_entry(e):
    """A volume monitor entry -> device dict, or None when it holds no photos."""
    root = e.get("activation_root") or e.get("uri") or ""
    sch = gioio.scheme(root)
    mon = (e.get("monitor") or "").lower()
    dev = {"name": e.get("name") or "", "mounted": bool(e.get("mounted")), "uri": e.get("uri") or root,
           "activation_root": root, "path": None, "monitor": e.get("monitor") or "", "locked": False}
    if sch == "mtp" or mon == "mtp":
        dev.update(kind="phone", id="mtp:" + gioio.host(root))
    elif sch == "afc" or mon == "afc":
        h = gioio.host(root)
        udid = re.sub(r":\d+$", "", h)
        # "Documents on NAME" (afc://UDID:3/) is often the ONLY entry GIO shows for an iPhone (the
        # gphoto2 monitor claims the phone): it still names the phone, whose photos are at afc://UDID/
        name = re.sub(r"^Documents on\s+", "", dev["name"])
        dev.update(kind="iphone", id="afc:" + udid, name=name, activation_root="afc://%s/" % udid,
                   uri="afc://%s/" % udid, mounted=bool(e.get("mounted")) and udid == h)
    elif sch == "gphoto2" or mon == "gphoto2":
        udid = apple_udid(gioio.host(root))
        if udid:
            # an iPhone seen through PTP: its PTP tree is often empty; it is read over AFC and the
            # gphoto2 location is only the fallback
            dev.update(kind="iphone", id="afc:" + udid, activation_root="afc://%s/" % udid,
                       uri="afc://%s/" % udid, mounted=False, fallback=root)
        else:
            dev.update(kind="camera", id=_gphoto_id(gioio.host(root), dev["name"]))
    else:
        p = _local(e.get("uri") or "")
        if not p or not e.get("mounted"):
            return None
        if not os.path.isdir(os.path.join(p, "DCIM")):
            return None
        dev.update(kind="card", path=p, uri="file://" + urllib.parse.quote(p),
                   id=("uuid:" + e["uuid"]) if e.get("uuid") else "path:" + os.path.realpath(p))
    if not dev["name"]:
        dev["name"] = KIND_TEXT[dev["kind"]]
    return dev


def apple_udid(host):
    """gphoto2 host of an Apple device (Apple_Inc._iPhone_<serial>) -> the AFC UDID, else None.
    The PTP serial is the UDID without its dash (24 hex digits: 8-16 form) or the old 40 digits."""
    m = re.match(r"Apple_Inc\.?_.*_([0-9A-Fa-f]{24}|[0-9A-Fa-f]{40})$", host or "")
    if not m:
        return None
    s = m.group(1)
    return "%s-%s" % (s[:8], s[8:]) if len(s) == 24 else s


def _merge(a, b):
    """Two views of one phone: keep a mounted media root, a real name, a gphoto2 fallback."""
    if b.get("mounted") and not a.get("mounted"):
        a["mounted"] = True
    if b.get("fallback") and not a.get("fallback"):
        a["fallback"] = b["fallback"]
    weak = ("", "iPhone", KIND_TEXT["iphone"])      # the device's own placeholder name, then ours
    if a["name"] in weak and b["name"] not in weak:
        a["name"] = b["name"]
    if b.get("monitor") == "Afc" or (b.get("monitor") or "").upper() == "AFC":
        a["monitor"] = b["monitor"]


def discover():
    """[device] connected now, each phone once (an iPhone seen by the AFC and the gphoto2
    monitors, or only by one of them, is ONE device read over AFC)."""
    out, by_id = [], {}
    for e in gioio.mounts():
        d = from_entry(e)
        if not d:
            continue
        if d["id"] in by_id:
            _merge(by_id[d["id"]], d)
            continue
        by_id[d["id"]] = d
        out.append(d)
    return out


def folder_device(p):
    p = os.path.realpath(os.path.expanduser(p))
    return {"id": "path:" + p, "name": os.path.basename(p) or p, "kind": "folder", "mounted": True,
            "uri": "file://" + urllib.parse.quote(p), "activation_root": "", "path": p, "monitor": "",
            "locked": False}


def resolve(spec, devices=None):
    """--device URI | ID | name | folder -> device or None."""
    if not spec:
        return None
    devices = discover() if devices is None else devices
    s = spec.strip()
    for d in devices:
        if s == d["id"]:
            return d
    if s.startswith("gphoto2:") and apple_udid(s[len("gphoto2:"):]):
        s = "afc:" + apple_udid(s[len("gphoto2:"):])          # an old id of an iPhone seen over PTP
        for d in devices:
            if s == d["id"]:
                return d
    if "://" in s:
        loc = _local(s)
        if loc and os.path.isdir(loc):
            for d in devices:
                if d.get("path") and os.path.realpath(d["path"]) == os.path.realpath(loc):
                    return d
            return folder_device(loc)
        key = s.rstrip("/")
        for d in devices:
            for u in (d.get("activation_root"), d.get("uri"), d.get("fallback")):
                if u and (key == u.rstrip("/") or key.startswith(u.rstrip("/") + "/")):
                    return d
        hs = gioio.host(s)
        if gioio.scheme(s) == "afc":
            hs = re.sub(r":\d+$", "", hs)            # afc://UDID:3/ is the same phone
        if gioio.scheme(s) == "gphoto2" and apple_udid(hs):
            hs = apple_udid(hs)
        for d in devices:
            if gioio.host(d.get("activation_root") or d.get("uri") or "") == hs:
                return d
        return None
    if os.path.isdir(os.path.expanduser(s)):
        for d in devices:
            if d.get("path") and os.path.realpath(d["path"]) == os.path.realpath(os.path.expanduser(s)):
                return d
        return folder_device(s)
    low = s.lower()
    named = [d for d in devices if d["name"].lower() == low]
    return named[0] if len(named) == 1 else None


def probe(dev):
    """Make the device readable: mount a GVfs volume if needed and look at its top.
    Returns "ready", "locked" (an iPhone that is locked or does not trust this PC yet) or an
    error text."""
    if dev.get("path"):
        return "ready" if os.path.isdir(dev["path"]) else "The %s is not connected any more." % KIND_TEXT[dev["kind"]].lower()
    if dev["kind"] == "iphone":
        return _probe_iphone(dev)
    root = dev.get("activation_root") or dev.get("uri")
    try:
        if not dev.get("mounted"):
            gioio.mount(root)
            dev["mounted"] = True
            dev["uri"] = root
        gioio.list_dir(dev["uri"] or root)
    except gioio.GioError as e:
        return str(e)
    dev["locked"] = False
    return "ready"


def _has_dcim(uri):
    return any(t["dir"] and t["name"] == "DCIM" for t in gioio.list_dir(uri))


def _probe_iphone(dev):
    """AFC first (afc://UDID/, mounted here when GIO did not); the photos are under DCIM.
    Locked / not trusted -> "locked" (the window asks and retries). Only when AFC fails for
    another reason, the gphoto2 location is tried (when it shows a DCIM)."""
    root = dev.get("activation_root") or dev.get("uri")
    dev.pop("via", None)
    try:
        try:
            gioio.mount(root)                # already mounted counts as done
        except gioio.GioError as e:
            if e.locked:
                raise
        dev["mounted"] = True
        dev["uri"] = root
        if _has_dcim(root):
            dev["locked"] = False
            dev["scan"] = ["DCIM"]
            dev["via"] = "afc"
            return "ready"
        afc_err = None                       # trusted but locked: DCIM is not shared yet
    except gioio.GioError as e:
        if e.locked:
            dev["locked"] = True
            return "locked"
        afc_err = str(e)
    fb = dev.get("fallback")
    if fb:
        try:
            if _has_dcim(fb):
                dev["uri"] = fb
                dev["scan"] = ["DCIM"]
                dev["via"] = "gphoto2"
                dev["locked"] = False
                return "ready"
        except gioio.GioError:
            pass
    if afc_err and not fb:
        return afc_err
    dev["locked"] = True
    return "locked"


def public(d):
    return {k: d.get(k) for k in ("id", "name", "kind", "uri", "path", "mounted", "locked", "monitor", "fallback", "via")}
