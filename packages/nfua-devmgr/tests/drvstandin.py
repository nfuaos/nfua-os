"""Stand-ins for the driver tools: ubuntu-drivers, dpkg-query, apt-cache (policy), fwupdmgr, App Installer
(nfua-install) and nfua-restore, as small scripts in <root>/standin-bin, plus a fake tree under
<root> (proc/driver/nvidia/version, sys/module, etc/X11/xorg.conf.d, var/log/apt). Nothing real is
run or read. Every stand-in call is appended to <root>/calls.jsonl.

The fake machine: one display adapter at the fixture's GPU slot (0000:01:00.0) running driver 590
with open kernel modules (32-bit libraries installed: games), 570 used before it (rotated apt
history), 600-open newer, 590-server variants, the free nouveau; one other device (a Wi-Fi card)
with one extra driver; fwupd with a disk (serial TD123, as the fixture's SATA disk) that has an
update and a boot signature list with one."""

import gzip
import json
import os
import stat
import sys

GPU_SYS = "/sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0"
GPU_ID = GPU_SYS[4:]
WIFI_SYS = "/sys/devices/pci0000:00/0000:00:07.0"
BOOTKEY_ID = "b00f0000000000000000000000000000000000aa"
DISK_FW_ID = "d15c0000000000000000000000000000000000bb"

DEVICES = """== %s ==
modalias : pci:v0000ABCDd00000001sv00000000sd00000000bc03sc00i00
vendor   : TestVendor Corporation
model    : TV100 [Test Graphics 9000]
driver   : nvidia-driver-600-open - distro non-free
driver   : nvidia-driver-590 - distro non-free
driver   : nvidia-driver-590-open - distro non-free recommended
driver   : nvidia-driver-590-server-open - distro non-free
driver   : nvidia-driver-570-open - distro non-free
driver   : xserver-xorg-video-nouveau - distro free builtin

== %s ==
modalias : pci:v000014E4d000043A0sv00000000sd00000000bc02sc80i00
vendor   : Example Wireless Inc.
model    : EW-200 Wireless Adapter
driver   : example-wl-dkms - distro non-free

""" % (GPU_SYS, WIFI_SYS)

LIST = """nvidia-driver-600-open, (kernel modules provided by linux-modules-nvidia-600-open-generic)
nvidia-driver-590-open, (kernel modules provided by linux-modules-nvidia-590-open-generic)
nvidia-driver-590, (kernel modules provided by linux-modules-nvidia-590-generic)
nvidia-driver-590-server-open, (kernel modules provided by linux-modules-nvidia-590-server-open-generic)
nvidia-driver-570-open, (kernel modules provided by linux-modules-nvidia-570-open-generic)
example-wl-dkms
"""

INSTALLED = [
    ("nvidia-driver-590-open", "amd64"), ("linux-modules-nvidia-590-open-generic", "amd64"),
    ("linux-modules-nvidia-590-open-7.0.0-1-generic", "amd64"), ("nvidia-kernel-source-590-open", "amd64"),
    ("nvidia-kernel-common-590", "amd64"), ("nvidia-utils-590", "amd64"), ("nvidia-compute-utils-590", "amd64"),
    ("nvidia-firmware-590-590.10.01", "amd64"), ("libnvidia-common-590", "all"), ("libnvidia-cfg1-590", "amd64"),
    ("libnvidia-gl-590", "amd64"), ("libnvidia-gl-590", "i386"), ("libnvidia-compute-590", "amd64"),
    ("libnvidia-compute-590", "i386"), ("libnvidia-extra-590", "amd64"),
    ("libnvidia-gl-590-server", "amd64"),                    # a stray server library: not part of 590
    ("nvidia-settings", "amd64"), ("nvidia-prime", "all"), ("xserver-xorg-video-nouveau", "amd64"),
]

HISTORY_OLD = """Start-Date: 2026-10-01  10:00:00
Commandline: apt-get install nvidia-driver-570-open
Install: nvidia-driver-570-open:amd64 (570.1-0ubuntu1), libnvidia-gl-570:amd64 (570.1-0ubuntu1, automatic)
End-Date: 2026-10-01  10:01:00
"""
HISTORY_NEW = """Start-Date: 2026-11-02  11:00:00
Commandline: apt-get install nvidia-driver-590-open linux-modules-nvidia-590-open-generic
Install: nvidia-driver-590-open:amd64 (590.10.01-0ubuntu1), libnvidia-gl-590:i386 (590.10.01-0ubuntu1)
Remove: nvidia-driver-570-open:amd64 (570.1-0ubuntu1), libnvidia-gl-570:amd64 (570.1-0ubuntu1)
End-Date: 2026-11-02  11:02:00

Start-Date: 2026-11-03  09:00:00
Commandline: apt-get install example-tool
Install: example-tool:amd64 (1.0)
End-Date: 2026-11-03  09:00:05
"""


def fw_devices():
    return {"Devices": [
        {"Name": "Test SSD 1TB", "DeviceId": DISK_FW_ID, "Vendor": "TestDisk", "Version": "FW01",
         "Serial": "TD123", "Plugin": "ata", "Flags": ["internal", "updatable", "require-ac", "needs-reboot"]},
        {"Name": "Boot Signature List", "DeviceId": BOOTKEY_ID, "Vendor": "Example CA", "Version": "20240101",
         "Plugin": "uefi_dbx", "Flags": ["internal", "updatable", "needs-reboot"]},
        {"Name": "Test CPU", "DeviceId": "c9u0000000000000000000000000000000000cc", "Vendor": "TestVendor",
         "Version": "0x01", "Plugin": "cpu", "Flags": ["internal"]},
        {"DeviceId": "nameless000000000000000000000000000000dd", "Plugin": "linux_display"},
    ]}


def fw_updates():
    return {"Devices": [
        {"DeviceId": DISK_FW_ID, "Releases": [{"Version": "FW02", "Summary": "Disk firmware", "Size": 1000}]},
        {"DeviceId": BOOTKEY_ID, "Releases": [{"Version": "20260101", "Summary": "Forbidden signatures",
                                                "Size": 2000}]},
    ]}


SCRIPT = r'''#!%(py)s
import json, os, sys, time
R = %(root)r
NAME = %(name)r
argv = sys.argv[1:]
cfg = json.load(open(os.path.join(R, "standin", "cfg.json")))
note = os.environ.get("NFUA_STANDIN_NOTE") or ""
with open(os.path.join(R, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"tool": NAME, "argv": argv, "note_exists": bool(note) and os.path.isfile(note),
                        "t": time.time()}) + "\n")
PTS = os.path.join(R, "standin", "points.json")
def points():
    return json.load(open(PTS)) if os.path.isfile(PTS) else []
def add_point(kind, description):
    pts = points()
    p = {"id": time.strftime("%%Y%%m%%d-%%H%%M%%S") + "-%%d" %% len(pts), "type": kind, "description": description,
         "time": int(time.time())}
    json.dump(pts + [p], open(PTS, "w"))
    return p
def out(name):
    sys.stdout.write(open(os.path.join(R, "standin", name)).read())
if NAME == "ubuntu-drivers":
    out("devices.txt" if argv[:1] == ["devices"] else "list.txt")
elif NAME == "apt-cache":
    if argv[:1] == ["policy"]:
        for n in argv[1:]:
            c = cfg.get("vaapi_candidate", "0.0.14-1") if n == "nvidia-vaapi-driver" else None
            print("%%s:\n  Installed: (none)\n  Candidate: %%s\n" %% (n, c or "(none)"))
elif NAME == "dpkg-query":
    for n, a, v in json.load(open(os.path.join(R, "standin", "dpkg.json"))):
        print("ii \t%%s\t%%s\t%%s" %% (n, a, v))
elif NAME == "fwupdmgr":
    if argv[:1] == ["get-devices"]:
        out("fw-devices.json")
    elif argv[:1] == ["get-updates"]:
        out("fw-updates.json")
    elif argv[:1] == ["update"]:
        print("Downloading..."); print("Writing..."); print("Successfully installed firmware")
        sys.exit(cfg.get("fw_exit", 0))
elif NAME == "nfua-install":
    if argv[:1] == ["--help"]:
        print("nfua-install --packages ..." if cfg.get("jobs", True) else "nfua-install --plan ...")
        sys.exit(0)
    if argv[:1] == ["--packages"]:
        mode = cfg.get("installer", "done")
        reason = argv[argv.index("--reason") + 1] if "--reason" in argv else ""
        if cfg.get("restore") and not cfg.get("restore_fail") and mode != "confirm":
            # nfua-restore's apt hook makes the point as root before dpkg (no prompt, always exit 0)
            add_point("Driver", reason)
        if cfg.get("installer_restore_line"):   # an App Installer that makes the point itself and says so
            print(json.dumps({"phase": "restore", "restore": "made", "message": "Restore point made",
                              "output": json.dumps({"ok": True, "id": "20261120-090000"})}))
        acc = argv[argv.index("--accept-remove") + 1].split(",") if "--accept-remove" in argv else []
        if mode == "confirm" and "extra-pkg" not in acc:
            print(json.dumps({"phase": "confirm", "red": ["extra-pkg"], "unaccepted": ["extra-pkg"],
                              "message": "Also removes extra-pkg"}))
            sys.exit(3)
        for i, ph in enumerate(("plan", "authorize", "download", "install", "hooks")):
            print(json.dumps({"phase": ph, "overall": i * 20, "message": "step " + ph}))
            sys.stdout.flush()
            time.sleep(float(cfg.get("delay", 0)))
        if mode == "fail":
            print(json.dumps({"phase": "error", "kind": "Failed", "message": "apt failed (stand-in)"}))
            sys.exit(1)
        print(json.dumps({"phase": "done", "ok": True, "overall": 100, "message": "Installed (stand-in)."}))
        sys.exit(0)
    sys.exit(2)
elif NAME == "nfua-restore":
    if "--status" in argv:
        pts = points()
        print(json.dumps({"enabled": bool(cfg.get("restore", False)), "used_bytes": 0, "limit_bytes": 10 ** 10,
                          "last_point": pts[-1] if pts else None, "disk": {"total": 10 ** 12, "free": 10 ** 11,
                          "floor": 10 ** 10}, "points": len(pts), "pending": None, "last_result": None}))
    elif "--create" in argv:              # nfua-restore's own interface (Device Manager does not call it)
        if cfg.get("restore_fail"):
            print(json.dumps({"ok": False, "error": "Busy", "message": "busy (stand-in)"}))
            sys.exit(4)
        d = argv[argv.index("--description") + 1] if "--description" in argv else ""
        p = add_point("Driver", d)
        print(json.dumps(dict(p, ok=True)))
'''

TOOLS = ("ubuntu-drivers", "dpkg-query", "fwupdmgr", "nfua-install", "nfua-restore", "apt-cache")


def w(root, rel, text):
    p = os.path.join(root, rel.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return p


def configure(root, **cfg):
    cur = {}
    p = os.path.join(root, "standin", "cfg.json")
    if os.path.isfile(p):
        cur = json.load(open(p))
    cur.update(cfg)
    w(root, "standin/cfg.json", json.dumps(cur))


def build(root, tools=TOOLS, loaded=True, **cfg):
    os.makedirs(root, exist_ok=True)
    w(root, "standin/devices.txt", DEVICES)
    w(root, "standin/list.txt", LIST)
    w(root, "standin/dpkg.json", json.dumps([[n, a, "590.10.01-0ubuntu1"] for n, a in INSTALLED]))
    w(root, "standin/fw-devices.json", json.dumps(fw_devices()))
    w(root, "standin/fw-updates.json", json.dumps(fw_updates()))
    configure(root, **cfg)
    if loaded:
        w(root, "proc/driver/nvidia/version",
          "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  590.10.01  Release Build  (builder@test)\n"
          "GCC version:  gcc version 15.2.0\n")
        w(root, "sys/module/nvidia/version", "590.10.01\n")
    w(root, "etc/X11/xorg.conf.d/20-test-vrr.conf",
      '# test\nSection "OutputClass"\n    Identifier "no-vrr"\n    MatchDriver "nvidia-drm"\n'
      '    Option "MetaModes" "HDMI-0: nvidia-auto-select +0+0 {AllowGSYNCCompatible=Off}"\nEndSection\n')
    w(root, "var/log/apt/history.log", HISTORY_NEW)
    os.makedirs(os.path.join(root, "var/log/apt"), exist_ok=True)
    with gzip.open(os.path.join(root, "var/log/apt/history.log.1.gz"), "wt") as f:
        f.write(HISTORY_OLD)
    b = os.path.join(root, "standin-bin")
    os.makedirs(b, exist_ok=True)
    for name in TOOLS:
        p = os.path.join(b, name)
        if name in tools:
            with open(p, "w") as f:
                f.write(SCRIPT % {"py": sys.executable, "root": root, "name": name})
            os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
        elif os.path.exists(p):
            os.unlink(p)
    return root


def env(root):
    """Environment entries for a test: driver tools ONLY from the stand-in folder (drivers.tool
    looks nowhere else), the fake tree, stand-in mode on."""
    return {"NFUA_DEVMGR_DRIVERS_BIN": os.path.join(root, "standin-bin"), "NFUA_DEVMGR_DRIVERS_ROOT": root,
            "NFUA_DEVMGR_DRIVERS_STAND_IN": "1"}


def calls(root, tool=None):
    p = os.path.join(root, "calls.jsonl")
    if not os.path.isfile(p):
        return []
    out = [json.loads(l) for l in open(p) if l.strip()]
    return [c for c in out if tool is None or c["tool"] == tool]


def clear_calls(root):
    p = os.path.join(root, "calls.jsonl")
    if os.path.isfile(p):
        os.unlink(p)
