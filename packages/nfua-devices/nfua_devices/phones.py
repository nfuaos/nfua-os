"""Phones and cameras as the desktop's file layer (GVfs) sees them: phones (MTP),
phones / tablets that share files over AFC (through usbmuxd) and cameras (PTP, gphoto2). Read-only: `gio mount -li`
lists the volumes the GVfs volume monitors have for them; nothing is mounted here (the Explorer
and the import app open the address themselves).

Stand-in (tests): $NFUA_DEVICES_GIO_BIN = a folder with a stand-in `gio`; inside a test harness
without it nothing is run.

    state()  {"ok", "why", "devices": [{"name", "kind": "mtp" | "afc" | "gphoto2", "uri",
                                         "unix_device", "serial", "mounted", "mount_uri"}]}
"""

import os
import re
import shutil
import subprocess

from nfua_devices import gate

ENV = "NFUA_DEVICES_GIO_BIN"
MONITORS = {"mtp": "mtp", "afc": "afc", "gphoto2": "gphoto2"}
KIND_TEXT = {"mtp": "Phone (media transfer)", "afc": "Phone / tablet", "gphoto2": "Camera (picture transfer)"}


class Unavailable(Exception):
    pass


def fake():
    return bool(os.environ.get(ENV))


def gio():
    d = os.environ.get(ENV)
    if d:
        p = os.path.join(d, "gio")
        if not os.access(p, os.X_OK):
            raise Unavailable("no stand-in gio")
        return p
    if gate.in_harness():
        raise Unavailable("inside a test harness the real gio is never run")
    p = shutil.which("gio")
    if not p:
        raise Unavailable("gio is not installed")
    return p


def _kind(type_line, uri):
    m = re.search(r"GProxyVolumeMonitor(\w+)", type_line or "")
    mon = (m.group(1).lower() if m else "")
    for k in MONITORS:
        if mon == k or uri.startswith(k + "://"):
            return k
    return None


def parse(text):
    """`gio mount -li` -> the phone / camera volumes (one per device; an AFC phone's per-app
    document volumes `afc://UDID:N/` are left out)."""
    vols, cur, mounts = [], None, {}
    mcur = None
    for line in text.splitlines():
        m = re.match(r"^\s*Volume\(\d+\):\s*(.*)$", line)
        if m:
            cur = {"name": m.group(1).strip(), "type": "", "unix_device": "", "uri": "", "uuid": ""}
            vols.append(cur)
            mcur = None
            continue
        m = re.match(r"^\s*Mount\(\d+\):\s*(.*?)\s*->\s*(\S+)\s*$", line)
        if m:
            mcur = {"name": m.group(1), "uri": m.group(2), "type": ""}
            mounts[m.group(2)] = mcur
            cur = None
            continue
        if re.match(r"^\s*Drive\(\d+\):", line):
            cur = mcur = None
            continue
        tgt = cur if cur is not None else mcur
        if tgt is None:
            continue
        s = line.strip()
        if s.startswith("Type:"):
            tgt["type"] = s
        elif s.startswith("unix-device:") and cur is not None:
            cur["unix_device"] = s.split(":", 1)[1].strip().strip("'")
        elif s.startswith("uuid:") and cur is not None:
            cur["uuid"] = s.split(":", 1)[1].strip().strip("'")
        elif s.startswith("activation_root=") and cur is not None:
            cur["uri"] = s.split("=", 1)[1].strip()
    out = []
    for v in vols:
        kind = _kind(v["type"], v["uri"])
        if not kind or not v["uri"]:
            continue
        if kind == "afc" and re.match(r"^afc://[^/]+:\d+/", v["uri"]):
            continue
        mnt = mounts.get(v["uri"]) or next((mm for u, mm in mounts.items() if u.startswith(v["uri"])), None)
        out.append({"name": v["name"], "kind": kind, "uri": v["uri"], "unix_device": v["unix_device"],
                    "serial": serial_of(kind, v["uri"]), "mounted": mnt is not None,
                    "mount_uri": mnt["uri"] if mnt else ""})
    return out


def serial_of(kind, uri):
    """The device's serial from its address (MTP: Vendor_Model_SERIAL; AFC: the UDID)."""
    host = re.sub(r"^\w+://", "", uri).split("/", 1)[0]
    if kind == "afc":
        return host.split(":", 1)[0]
    if kind == "mtp":
        return host.rsplit("_", 1)[-1] if "_" in host else host
    return ""


def norm_serial(s):
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


def state():
    try:
        exe = gio()
    except Unavailable as e:
        return {"ok": False, "why": str(e), "devices": []}
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        r = subprocess.run([exe, "mount", "-li"], capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "why": "gio did not answer: %s" % e, "devices": []}
    return {"ok": True, "why": "", "devices": parse(r.stdout)}
