"""Drivers: what drives each device that has a choice, the drivers the distribution offers for it,
the one used before (Roll Back), firmware (fwupd), and the plan for a change.

Read-only. Nothing here installs anything: a package change is handed to App Installer and a
firmware update to fwupd (drvjob.py), both only on the user's click and never from an automation
session. No Qt here (the command line and the tests use it without a screen).

Every outside program is found by tool() and runs through run(). With $NFUA_DEVMGR_DRIVERS_BIN
set, tools are taken ONLY from that folder (the tests' stand-in `ubuntu-drivers`, `dpkg-query`,
`fwupdmgr`, `nfua-install`, `nfua-restore`); inside a test harness without it no tool is found at
all, so a test can never reach the real ones. $NFUA_DEVMGR_DRIVERS_ROOT points the files read
(proc/driver/nvidia/version, sys/module, etc/X11/xorg.conf.d, var/log/apt) at a fake tree.
"""

import glob
import gzip
import json
import os
import re
import stat
import subprocess
import time

TOOLS = ("ubuntu-drivers", "dpkg-query", "fwupdmgr", "dkms", "apt-cache")
NV_FAMILY = re.compile(r"^(nvidia|libnvidia|linux-(modules|objects|signatures)-nvidia|xserver-xorg-video-nvidia)-")
NV_DRIVER = re.compile(r"^nvidia-driver-(\d+)((?:-server)?)((?:-open)?)$")
BOOT_KEY_PLUGINS = ("uefi_db", "uefi_dbx", "uefi_kek", "uefi_pk", "uefi_sbat")
RESTORE_TYPE = "driver"
VAAPI = "nvidia-vaapi-driver"   # hardware video decode bridge (VA-API on the NVIDIA driver), M-16
BACKUP_DIR = "/var/backups/nfua-devmgr"
HYBRID_XCONF = "/etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf"
HYBRID_XCONF_MARKER = "# nfua-hwsetup, hybrid GPU sleep"
HYBRID_XCONF_BACKUP = BACKUP_DIR + "/31-nfua-hybrid-gpu-sleep.conf"
POWER_LIMIT_PATH = "/etc/systemd/system/gpu-power-limit.service"
POWER_LIMIT_BACKUP = BACKUP_DIR + "/gpu-power-limit.service"
IGPU_DRIVERS = ("i915", "xe", "amdgpu")


def root():
    return os.environ.get("NFUA_DEVMGR_DRIVERS_ROOT") or "/"


def rp(path):
    return os.path.join(root(), path.lstrip("/"))


def in_harness():
    return any(os.environ.get(k) for k in ("NFUA_COMMON_RESTART_TEST", "NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY",
                                           "NFUA_HARNESS"))


def tool(name):
    """Absolute path of an outside program, or None (see the module text for the test rule)."""
    only = os.environ.get("NFUA_DEVMGR_DRIVERS_BIN")
    if only:
        dirs = [only]
    elif in_harness():
        return None
    else:
        dirs = [d for d in (os.environ.get("PATH") or os.defpath).split(os.pathsep) if d]
        home = os.path.expanduser("~/.local/bin")
        if home not in dirs:
            dirs.append(home)
    for d in dirs:
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def run(argv, timeout=60):
    """(returncode, stdout, stderr); None when the program is not installed."""
    env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")
    exe = tool(argv[0])
    if exe is None:
        return None
    try:
        p = subprocess.run([exe] + list(argv[1:]), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return (124, "", "%s did not answer within %d s" % (argv[0], timeout))
    return (p.returncode, p.stdout, p.stderr)


def have(name):
    return tool(name) is not None


def _read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return None


# ------------------------------------------------------------------ names of driver packages
def describe(pkg):
    """What a driver package is: {package, family, branch, open, server, builtin, label}."""
    m = NV_DRIVER.match(pkg or "")
    if m:
        branch, server, opn = m.group(1), bool(m.group(2)), bool(m.group(3))
        label = "NVIDIA driver %s%s (%s kernel modules)" % (branch, " for servers" if server else "",
                                                           "open" if opn else "proprietary")
        return {"package": pkg, "family": "nvidia", "branch": branch, "server": server, "open": opn,
                "builtin": False, "tag": pkg[len("nvidia-driver-"):], "label": label}
    if pkg == "xserver-xorg-video-nouveau":
        return {"package": pkg, "family": "nouveau", "branch": None, "server": False, "open": True,
                "builtin": True, "tag": None, "label": "Free driver nouveau (part of the system)"}
    return {"package": pkg, "family": "other", "branch": None, "server": False, "open": None,
            "builtin": False, "tag": None, "label": pkg}


def share_key(tag):
    """The part of a driver's tag its libraries carry: 595-open -> 595, 595-server-open -> 595-server."""
    return tag[:-len("-open")] if tag and tag.endswith("-open") else tag


def flavour_packages(tag, names):
    """Installed packages that belong only to this flavour of a branch (the driver package, its
    kernel modules and module sources), not the libraries the open and proprietary flavours share."""
    out = []
    mod = re.compile(r"^linux-(modules|objects|signatures)-nvidia-%s-(?!open|server)" % re.escape(tag))
    exact = {"nvidia-driver-" + tag, "nvidia-dkms-" + tag, "nvidia-kernel-source-" + tag}
    for n in names:
        if n in exact or mod.match(n):
            out.append(n)
    return out


def branch_packages(share, names):
    """Installed NVIDIA packages of one library set (595, 595-server): libraries, utilities,
    firmware, kernel common files, and every flavour's driver and modules."""
    pat = re.compile(r"-%s($|-(\d|open|generic|lowlatency))" % re.escape(share))
    out = []
    for n in names:
        if not NV_FAMILY.match(n) or not pat.search(n):
            continue
        # 595 must not take 595-server's packages
        if not share.endswith("-server") and re.search(r"-%s-server" % re.escape(share), n):
            continue
        out.append(n)
    return out


# ------------------------------------------------------------------ reading the system
def vaapi_state(names):
    """The NVIDIA video decode bridge: {package, installed, available, candidate}. available = installed, or
    apt has a candidate for it (`apt-cache policy`, read only); apt-cache missing or no candidate = not
    available (a driver change then leaves it out instead of failing on it)."""
    inst = VAAPI in names
    cand = None
    r = run(["apt-cache", "policy", VAAPI], timeout=30)
    if r and r[0] == 0:
        m = re.search(r"^\s*Candidate:\s*(\S+)", r[1], re.M)
        cand = m.group(1) if m and m.group(1) != "(none)" else None
    return {"package": VAAPI, "installed": inst, "available": inst or cand is not None, "candidate": cand}


def parse_devices(text):
    """`ubuntu-drivers devices` -> [{syspath, id, modalias, vendor, model, choices: [..]}]."""
    out, cur = [], None
    for line in (text or "").splitlines():
        m = re.match(r"^== (.+) ==\s*$", line)
        if m:
            sp = m.group(1).strip()
            cur = {"syspath": sp, "id": sp[4:] if sp.startswith("/sys/") else sp, "modalias": "",
                   "vendor": "", "model": "", "choices": []}
            out.append(cur)
            continue
        if cur is None or ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        if k in ("modalias", "vendor", "model"):
            cur[k] = v
        elif k == "driver":
            parts = [p.strip() for p in v.split(" - ", 1)]
            pkg = parts[0]
            flags = parts[1].split() if len(parts) > 1 else []
            c = describe(pkg)
            c.update({"free": "free" in flags and "non-free" not in flags, "recommended": "recommended" in flags,
                      "builtin": "builtin" in flags or c["builtin"], "source": flags[0] if flags else ""})
            cur["choices"].append(c)
    return out


def parse_list(text):
    """`ubuntu-drivers list` -> {driver package: its kernel modules package}."""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"^\s*([a-z0-9.+-]+)\s*,?\s*(?:\(kernel modules provided by ([a-z0-9.+-]+)\))?", line)
        if m and m.group(1):
            out[m.group(1)] = m.group(2)
    return out


def installed():
    """[(name, arch, version)] of installed NVIDIA and nouveau packages (dpkg-query)."""
    r = run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${Package}\t${Architecture}\t${Version}\n",
             "nvidia-*", "libnvidia-*", "linux-modules-nvidia-*", "linux-objects-nvidia-*",
             "linux-signatures-nvidia-*", "xserver-xorg-video-nouveau"])
    out = []
    if not r:
        return out
    for line in r[1].splitlines():
        f = line.split("\t")
        if len(f) == 4 and f[0].startswith("ii"):
            out.append((f[1], f[2], f[3]))
    return out


def loaded_nvidia():
    """The NVIDIA kernel module now in memory: {version, open, text} or None."""
    t = _read(rp("/proc/driver/nvidia/version"))
    if t:
        first = t.splitlines()[0] if t.splitlines() else ""
        m = re.search(r"\s(\d+\.\d+(?:\.\d+)?)\s", first)
        return {"version": m.group(1) if m else "", "open": "Open Kernel Module" in first, "text": first.strip()}
    v = _read(rp("/sys/module/nvidia/version"))
    if v:
        return {"version": v.strip(), "open": None, "text": ""}
    return None


def nouveau_loaded():
    return os.path.isdir(rp("/sys/module/nouveau"))


def vrr_state():
    """Is variable refresh (G-SYNC / FreeSync) kept off from the first frame by an X settings file?
    {off: bool, file: name or None, note}."""
    for f in sorted(glob.glob(rp("/etc/X11/xorg.conf.d/*.conf"))):
        t = _read(f) or ""
        body = "\n".join(l for l in t.splitlines() if not l.lstrip().startswith("#"))
        if re.search(r"AllowGSYNCCompatible\s*=\s*Off", body, re.I) or \
                re.search(r'Option\s+"VariableRefresh"\s+"(false|off|0)"', body, re.I):
            return {"off": True, "file": os.path.basename(f),
                    "note": "Off from the first frame (X settings file %s); it applies to every NVIDIA "
                            "driver, so a driver change keeps it off." % os.path.basename(f)}
    return {"off": False, "file": None, "note": "Not kept off by an X settings file."}


def dkms_state():
    if not have("dkms"):
        return {"present": False, "modules": [],
                "note": "Not installed: the distribution's prebuilt kernel modules are used."}
    r = run(["dkms", "status"])
    mods = [l.strip() for l in (r[1] if r else "").splitlines() if l.strip()]
    return {"present": True, "modules": mods,
            "note": ("%d module build(s)." % len(mods)) if mods else "Installed, no modules built."}


_PKG = re.compile(r"([a-z0-9][a-z0-9.+-]*):([a-z0-9]+) \(([^)]*)\)")


def apt_history():
    """Driver package changes from apt's history (rotated files too), oldest first:
    [{date, command, installed: [pkg], removed: [pkg]}] (driver packages only)."""
    files = sorted(glob.glob(rp("/var/log/apt/history.log.*.gz")),
                   key=lambda p: -int(re.search(r"\.(\d+)\.gz$", p).group(1)) if re.search(r"\.(\d+)\.gz$", p) else 0)
    files += [rp("/var/log/apt/history.log")]
    events = []
    for f in files:
        try:
            if f.endswith(".gz"):
                with gzip.open(f, "rt", errors="replace") as fh:
                    text = fh.read()
            else:
                text = _read(f) or ""
        except OSError:
            continue
        for block in re.split(r"\n\s*\n", text):
            ev = {"date": "", "command": "", "installed": [], "removed": []}
            for line in block.splitlines():
                k, _s, v = line.partition(": ")
                if k == "Start-Date":
                    ev["date"] = " ".join(v.split())
                elif k == "Commandline":
                    ev["command"] = v.strip()
                elif k in ("Install", "Remove", "Purge", "Upgrade", "Downgrade", "Reinstall"):
                    names = [m.group(1) for m in _PKG.finditer(v)]
                    drv = [n for n in names if NV_DRIVER.match(n) or n == "xserver-xorg-video-nouveau"]
                    (ev["installed"] if k in ("Install", "Reinstall") else
                     ev["removed"] if k in ("Remove", "Purge") else ev["installed"]).extend(drv)
            if ev["installed"] or ev["removed"]:
                events.append(ev)
    return events


def previous_driver(current, events):
    """The driver package used before `current`: the one removed when `current` came in.
    {package, date} or None."""
    if not current:
        return None
    for ev in reversed(events):
        if current in ev["installed"]:
            gone = [p for p in ev["removed"] if p != current and NV_DRIVER.match(p)]
            if gone:
                return {"package": gone[0], "date": ev["date"]}
            return None
    return None


def state():
    """Everything the Drivers view and the Driver tab show (no firmware: see firmware())."""
    tools = {t: have(t) for t in TOOLS}
    st = {"tools": tools, "devices": [], "errors": [], "read_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    devs, mods = [], {}
    if tools["ubuntu-drivers"]:
        r = run(["ubuntu-drivers", "devices"], timeout=90)
        if r and r[0] == 0:
            devs = parse_devices(r[1])
        else:
            st["errors"].append("ubuntu-drivers devices: %s" % ((r[2] or r[1]).strip()[:300] if r else "missing"))
        r = run(["ubuntu-drivers", "list"], timeout=90)
        if r and r[0] == 0:
            mods = parse_list(r[1])
    else:
        st["errors"].append("ubuntu-drivers is not installed: no list of offered drivers.")
    inst = installed()
    names = {n for n, _a, _v in inst}
    st["installed"] = [{"package": n, "arch": a, "version": v} for n, a, v in inst]
    loaded = loaded_nvidia()
    events = apt_history()
    for d in devs:
        display = any(c["family"] in ("nvidia", "nouveau") for c in d["choices"]) or \
            d["modalias"].startswith("pci:") and "bc03" in d["modalias"]
        d["display"] = display
        for c in d["choices"]:
            c["modules"] = mods.get(c["package"])
            c["installed"] = c["package"] in names
        in_use = None
        if display:
            if loaded:
                nv = [c for c in d["choices"] if c["family"] == "nvidia" and c["installed"]]
                pick = [c for c in nv if loaded["open"] is None or c["open"] == loaded["open"]]
                in_use = (pick or nv or [None])[0]
                if in_use is None:
                    have_pkg = sorted(n for n in names if NV_DRIVER.match(n))
                    if have_pkg:
                        in_use = describe(have_pkg[0])
            elif nouveau_loaded():
                in_use = next((c for c in d["choices"] if c["family"] == "nouveau"), describe("xserver-xorg-video-nouveau"))
        else:
            inst_c = [c for c in d["choices"] if c["installed"]]
            in_use = inst_c[0] if inst_c else None
        d["in_use"] = in_use["package"] if in_use else None
        d["in_use_label"] = in_use["label"] if in_use else "No extra driver (the kernel's own, if any)"
        for c in d["choices"]:
            c["in_use"] = c["package"] == d["in_use"]
        d["loaded"] = loaded if display else None
        prev = previous_driver(d["in_use"], events) if display else None
        if prev:
            prev["label"] = describe(prev["package"])["label"]
            prev["offered"] = any(c["package"] == prev["package"] for c in d["choices"])
        d["previous"] = prev
        st["devices"].append(d)
    st["history"] = events[-20:]
    st["vrr"] = vrr_state()
    st["dkms"] = dkms_state()
    st["vaapi"] = vaapi_state(names)
    st["display"] = next((d for d in st["devices"] if d["display"]), None)
    try:
        os.lstat(rp(HYBRID_XCONF_BACKUP))
    except PermissionError:
        st["driver_backups"] = _read_helper_backups()
    except OSError:
        pass
    return st


def empty_state(why):
    """A state with nothing read (test harness without stand-ins, or a failure)."""
    return {"tools": {}, "devices": [], "errors": [why], "installed": [], "history": [],
            "vrr": {"off": False, "file": None, "note": "Not read."},
            "dkms": {"present": False, "modules": [], "note": "Not read."}, "display": None}


def device(st, dev_id):
    """The entry of one device (Device Manager id = sysfs path without /sys)."""
    for d in (st or {}).get("devices", []):
        if d["id"] == dev_id:
            return d
    return None


# ------------------------------------------------------------------ firmware (fwupd)
def _risk(x):
    flags = x.get("Flags") or []
    if x.get("Plugin") in BOOT_KEY_PLUGINS:
        return "boot-keys"
    if "require-ac" in flags or "needs-reboot" in flags:
        return "restart"
    return None


def firmware():
    """{present, devices: [{id, name, vendor, version, plugin, serial, updatable, risk, updates}], error}."""
    out = {"present": have("fwupdmgr"), "devices": [], "error": None}
    if not out["present"]:
        out["error"] = "fwupd is not installed: firmware is not shown."
        return out
    r = run(["fwupdmgr", "get-devices", "--json"], timeout=60)
    if not r or r[0] != 0:
        out["error"] = "fwupd did not answer: %s" % ((r[2] or r[1]).strip()[:300] if r else "")
        return out
    try:
        devs = json.loads(r[1]).get("Devices", [])
    except ValueError:
        out["error"] = "fwupd answered something unreadable."
        return out
    ups = {}
    r = run(["fwupdmgr", "get-updates", "--json", "--no-metadata-check"], timeout=60)
    if r and r[0] == 0 and r[1].strip():
        try:
            for x in json.loads(r[1]).get("Devices", []):
                ups[x.get("DeviceId")] = x.get("Releases") or []
        except ValueError:
            pass
    for x in devs:
        if not x.get("Name"):
            continue
        flags = x.get("Flags") or []
        rel = ups.get(x.get("DeviceId"), [])
        out["devices"].append({
            "id": x.get("DeviceId", ""), "name": x.get("Name", ""), "vendor": x.get("Vendor") or "",
            "version": x.get("Version") or "", "plugin": x.get("Plugin", ""), "serial": x.get("Serial") or "",
            "updatable": "updatable" in flags, "flags": flags, "risk": _risk(x),
            "updates": [{"version": u.get("Version", ""), "summary": u.get("Summary", ""),
                         "size": u.get("Size") or 0, "urgency": u.get("Urgency") or ""} for u in rel]})
    out["devices"].sort(key=lambda d: (not d["updates"], not d["updatable"], d["name"].lower()))
    return out


def firmware_for(fw, dev):
    """The fwupd entry of one Device Manager device (serial number, else the same name)."""
    if not fw or not dev:
        return None
    serial = (dev.props or {}).get("ID_SERIAL_SHORT") or ""
    for x in fw.get("devices", []):
        if serial and x["serial"] and x["serial"] == serial:
            return x
    for x in fw.get("devices", []):
        if x["name"] and x["name"].lower() in (dev.name or "").lower() and x["plugin"] not in BOOT_KEY_PLUGINS:
            return x
    return None


# ------------------------------------------------------------------ plans
def _arch_name(n, a):
    return n + ":i386" if a == "i386" else n


def _read_helper_backups():
    try:
        import devctl
        b = devctl.Client().state().get("driver_backups")
        return b if isinstance(b, dict) else {}
    except Exception:
        return {}


def _backup_exists(backup_path, key, st=None):
    """True when BACKUP_PATH exists. Falls back to st['driver_backups'] / helper GetState on EACCES."""
    p = rp(backup_path)
    try:
        return stat.S_ISREG(os.lstat(p).st_mode)
    except FileNotFoundError:
        return False
    except PermissionError:
        db = (st or {}).get("driver_backups")
        if isinstance(db, dict) and key in db:
            return bool(db[key])
        return bool(_read_helper_backups().get(key))
    except OSError:
        return False


def is_hybrid_dgpu(dev_id):
    """True when an integrated GPU (i915/xe/amdgpu) drives a display next to discrete GPU DEV_ID."""
    drm = rp("/sys/class/drm")
    try:
        entries = sorted(os.listdir(drm))
    except OSError:
        return False
    sys_base = os.path.realpath(rp("/sys"))
    for name in entries:
        if not re.match(r"^card\d+$", name):
            continue
        dev_dir = os.path.join(drm, name, "device")
        real_dev = os.path.realpath(dev_dir)
        c_id = real_dev[len(sys_base):] if real_dev.startswith(sys_base + os.sep) else None
        if dev_id and c_id and (c_id == dev_id or dev_id.startswith(c_id + "/")):
            continue
        try:
            drv = os.path.basename(os.readlink(os.path.join(dev_dir, "driver")))
        except OSError:
            drv = ""
            for line in (_read(os.path.join(dev_dir, "uevent")) or "").splitlines():
                if line.startswith("DRIVER="):
                    drv = line.split("=", 1)[1].strip()
                    break
        if drv not in IGPU_DRIVERS:
            continue
        if (_read(os.path.join(dev_dir, "boot_vga")) or "").strip() == "1":
            return True
        prefix = name + "-"
        for conn in entries:
            if not conn.startswith(prefix):
                continue
            cd = os.path.join(drm, conn)
            if (_read(os.path.join(cd, "status")) or "").strip() == "connected" or \
                    (_read(os.path.join(cd, "enabled")) or "").strip() == "enabled":
                return True
    return False


def plan_switch(st, dev_id, target, now=None):
    """What a change of driver would do. Pure: no program runs. Keys: device, from, to, labels,
    install, remove, display, restart, red, refused, recovery (text)."""
    d = device(st, dev_id)
    plan = {"device": d["model"] if d else dev_id, "device_id": dev_id, "from": d["in_use"] if d else None,
            "to": target, "install": [], "remove": [], "display": bool(d and d["display"]), "restart": True,
            "red": [], "refused": None, "recovery": "",
            "hybrid_dgpu": False, "hybrid_xconf": None, "gpu_power_limit": None, "system_actions": []}
    to = describe(target)
    fr = describe(plan["from"]) if plan["from"] else None
    plan["from_label"] = fr["label"] if fr else "No extra driver"
    plan["to_label"] = to["label"]
    if d is None:
        plan["refused"] = "Device Manager has no driver list for this device."
        return plan
    choice = next((c for c in d["choices"] if c["package"] == target), None)
    if choice is None:
        plan["refused"] = "%s is not offered for this device by the distribution." % target
        return plan
    if target == plan["from"]:
        plan["refused"] = "%s is already in use." % to["label"]
        return plan
    inst = [(r["package"], r["arch"]) for r in st.get("installed", [])]
    names = list(dict.fromkeys(n for n, _a in inst))
    arch_of = {}
    for n, a in inst:
        arch_of.setdefault(n, set()).add(a)
    install, remove = [], []
    if to["family"] == "nvidia":
        install.append(target)
        if choice.get("modules"):
            install.append(choice["modules"])
        va = st.get("vaapi") or {}
        if not to["server"] and va.get("available") and not va.get("installed"):
            install.append(VAAPI)       # a desktop driver: video decode in browsers / players (the ISO's set)
    elif not choice["installed"]:
        install.append(target)
    if fr and fr["family"] == "nvidia":
        old_share, new_share = share_key(fr["tag"]), share_key(to["tag"]) if to["family"] == "nvidia" else None
        gone = set(flavour_packages(fr["tag"], names))
        if old_share != new_share:
            gone |= set(branch_packages(old_share, names))
            if new_share:           # 32-bit libraries (games, Steam) come along in the new branch
                for n in names:
                    if "i386" in arch_of.get(n, ()) and n.startswith("libnvidia-") and n.endswith("-" + old_share):
                        install.append(n[:-len(old_share)] + new_share + ":i386")
        if to["family"] == "nouveau" and (VAAPI in names or (st.get("vaapi") or {}).get("installed")):
            gone.add(VAAPI)         # user decision 2026-11-27: the bridge only works on the NVIDIA driver
        for n in sorted(gone):
            for a in sorted(arch_of.get(n, {"amd64"})):
                remove.append(_arch_name(n, a))
    plan["install"] = install
    plan["remove"] = remove
    hybrid = (not plan["display"]) or is_hybrid_dgpu(dev_id)
    plan["hybrid_dgpu"] = hybrid
    if to["family"] == "nvidia":
        if hybrid:
            xconf = rp(HYBRID_XCONF)
            if os.path.isfile(xconf) and not os.path.islink(xconf) and HYBRID_XCONF_MARKER in (_read(xconf) or ""):
                plan["hybrid_xconf"] = "backup"
                plan["system_actions"].append(
                    "Back up and remove %s (to %s) for PRIME render offload." % (HYBRID_XCONF, HYBRID_XCONF_BACKUP))
        if _backup_exists(POWER_LIMIT_BACKUP, "power_limit", st) and not os.path.lexists(rp(POWER_LIMIT_PATH)):
            plan["gpu_power_limit"] = "restore"
            plan["system_actions"].append("Restore %s from %s." % (POWER_LIMIT_PATH, POWER_LIMIT_BACKUP))
    elif to["family"] == "nouveau":
        if fr and fr["family"] == "nvidia":
            pl_src = rp(POWER_LIMIT_PATH)
            if os.path.isfile(pl_src) and not os.path.islink(pl_src):
                plan["gpu_power_limit"] = "disable_backup"
                plan["system_actions"].append(
                    "Disable and move %s to %s." % (POWER_LIMIT_PATH, POWER_LIMIT_BACKUP))
        if _backup_exists(HYBRID_XCONF_BACKUP, "hybrid_xconf", st) and not os.path.lexists(rp(HYBRID_XCONF)):
            plan["hybrid_xconf"] = "restore"
            plan["system_actions"].append("Restore %s from %s." % (HYBRID_XCONF, HYBRID_XCONF_BACKUP))
    if plan["display"]:
        plan["red"].append("The screen runs on this driver. If the new one does not start, the desktop "
                           "may not come back after the restart: keep the recovery note below.")
        if to["family"] == "nouveau":
            plan["red"].append("The free driver gives far lower 3D speed; most games and video "
                               "acceleration will not work well with it.")
        if fr and to["family"] == "nvidia" and fr["family"] == "nvidia" and int(to["branch"]) < int(fr["branch"]):
            plan["red"].append("This is an older driver than the one in use (%s -> %s)." % (fr["branch"], to["branch"]))
        if to["family"] == "nvidia" and not to["open"]:
            plan["red"].append("Proprietary kernel modules: the module is closed source; Secure Boot "
                               "needs the distribution's signed build.")
    if remove:
        plan["red"].append("%d package(s) are removed." % len(remove))
    plan["restart"] = True
    plan["recovery"] = recovery_note(plan, now=now)
    return plan


def plan_rollback(st, dev_id, now=None):
    d = device(st, dev_id)
    prev = d.get("previous") if d else None
    if not prev:
        p = plan_switch(st, dev_id, d["in_use"] if d else "", now=now)
        p["refused"] = "No earlier driver is known for this device (apt's history names none)."
        return p
    if not prev.get("offered"):
        p = plan_switch(st, dev_id, prev["package"], now=now)
        p["refused"] = "%s was used before, but the distribution no longer offers it." % prev["label"]
        return p
    p = plan_switch(st, dev_id, prev["package"], now=now)
    p["rollback"] = prev
    return p


def restore_helper():
    """nfua-restore's root helper as the recovery note names it: the package's /usr/libexec/nfua copy on an
    installed system, this PC's /usr/local copy otherwise (nfua_common.paths.helper_path)."""
    from nfua_common import paths
    return paths.helper_path("restore", "nfua-restore-helper")


def recovery_note(plan, restore_id=None, now=None):
    """The console steps that put the old driver back (plain text, saved before the change)."""
    when = now or time.strftime("%Y-%m-%d %H:%M")
    back = []
    if plan.get("from"):
        fr = describe(plan["from"])
        back.append(plan["from"])
        if fr["family"] == "nvidia":
            meta = "linux-modules-nvidia-%s-generic" % fr["tag"]
            back += [meta] if meta in plan.get("remove", []) else []
            back += [p for p in plan.get("remove", []) if p.endswith(":i386")]
            back += [p for p in plan.get("remove", []) if p.split(":")[0] == VAAPI]
    undo_new = [p.split(":")[0] + ("" if not p.endswith(":i386") else ":i386") + "-"
                for p in plan.get("install", []) if p not in back]
    lines = ["Driver change of %s: %s -> %s" % (when, plan.get("from_label", "?"), plan.get("to_label", "?")),
             "Device: %s" % plan.get("device", "?"), "",
             "If the desktop does not come back after the restart:",
             "  1. Press Ctrl+Alt+F3 for a text console and sign in.",
             "     (Black there too: restart, hold Shift or press Esc for the boot menu, pick",
             "      Advanced options > recovery mode, then 'network' and 'root'.)"]
    n = 2
    if restore_id:
        lines += ["  %d. Go back to the restore point made before the change (%s):" % (n, restore_id),
                  "       sudo %s --restore %s" % (restore_helper(), restore_id),
                  "     (or the boot menu entry 'NFUA OS: restore points'), then step %d;" % (n + 1),
                  "     or, if that is not possible:"]
    else:
        lines += ["  %d. Put the previous driver back:" % n]
    if back:
        lines.append("       sudo apt-get install %s" % " ".join(back + undo_new))
    else:
        lines.append("       sudo apt-get remove %s" % " ".join(p.split(":")[0] for p in plan.get("install", [])))
    lines += ["  %d. Restart:  sudo reboot" % (n + 1), "",
              "This note is kept in ~/.local/share/nfua/devmgr/driver-recovery.txt."]
    return "\n".join(lines) + "\n"


def plan_firmware(fw, fw_id):
    x = next((d for d in (fw or {}).get("devices", []) if d["id"] == fw_id), None)
    plan = {"device": x["name"] if x else fw_id, "fw_id": fw_id, "red": [], "refused": None, "restart": False}
    if x is None:
        plan["refused"] = "fwupd does not list this device."
        return plan
    if not x["updates"]:
        plan["refused"] = "No firmware update is waiting for %s." % x["name"]
        return plan
    up = x["updates"][0]
    plan.update({"from": x["version"], "to": up["version"], "summary": up["summary"], "risk": x["risk"],
                 "restart": "needs-reboot" in x["flags"]})
    if x["risk"] == "boot-keys":
        plan["red"].append("This changes the list of signatures the firmware trusts at start-up. Other "
                           "systems on this PC, older boot sticks or an older boot loader may be refused "
                           "when Secure Boot is on, and it cannot simply be undone.")
    if "require-ac" in x["flags"]:
        plan["red"].append("Do not switch the PC off while the update runs: the device could stop working.")
    if plan["restart"]:
        plan["red"].append("The update finishes at the next restart.")
    return plan


def summary_lines(st):
    """`nfua-devmgr --drivers` without --json."""
    out = []
    d = st.get("display")
    if d:
        out.append("Display adapter: %s" % d["model"])
        out.append("  Driver in use: %s" % d["in_use_label"])
        if d.get("loaded"):
            out.append("  Loaded module: %s (%s)" % (d["loaded"]["version"], "open" if d["loaded"]["open"]
                                                     else "proprietary" if d["loaded"]["open"] is False else "?"))
        if d.get("previous"):
            out.append("  Used before: %s (%s)" % (d["previous"]["label"], d["previous"]["date"]))
        out.append("  Variable refresh: %s" % st["vrr"]["note"])
        out.append("  Offered:")
        for c in d["choices"]:
            tags = [t for t, on in (("in use", c["in_use"]), ("recommended", c["recommended"]),
                                    ("installed", c["installed"] and not c["in_use"])) if on]
            out.append("    %s  [%s]%s" % (c["package"], c["label"], ("  (" + ", ".join(tags) + ")") if tags else ""))
    for x in st.get("devices", []):
        if x is d:
            continue
        out.append("%s: %s" % (x["model"] or x["id"], x["in_use_label"]))
        for c in x["choices"]:
            out.append("    %s" % c["package"])
    out.append("Kernel module builds: %s" % st["dkms"]["note"])
    out += ["Note: %s" % e for e in st.get("errors", [])]
    return out
