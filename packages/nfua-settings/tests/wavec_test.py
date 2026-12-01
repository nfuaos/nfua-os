#!/usr/bin/env python3
"""Wave C follow-ups (2026-11-26), no screen, stand-ins only (run by tests/all.sh):

  - Devices > Bluetooth & other devices scans through the library (nfua_common.hw.bluetooth_adapters, 0.2.37):
    bluetooth.scan() is the library's answer for $NFUA_SETTINGS_ROOT, the app keeps no sysfs scan of its own, and
    on a fake tree it gives the same result the app's old copy gave (the page tests in tests/hwgap_test.py run the
    same trees through the whole page);
  - Settings requires library 0.2.37: wire.LIBRARY, and an older library copy makes the command line stop with the
    library's one clear line instead of failing later on a missing function.

Never the real /sys for writing, never the real screen: the library copy and the fake trees are in this test's folder.
"""
import ast
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
assert os.environ.get("NFUA_HARNESS"), "run through tests/all.sh"
T = tempfile.mkdtemp(prefix="nfua-settings-wavec-")
for k in ("DISPLAY", "WAYLAND_DISPLAY"):
    os.environ.pop(k, None)
sys.path.insert(0, ROOT)
fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def link(path, target):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.symlink(target, path)


try:
    import wire
    import bluetooth
    import nfua_common
    from nfua_common import hw

    # ------------------------------------------------------------------ the version the app needs
    check("wire.LIBRARY is 0.2.37 (bluetooth_adapters came with it)", getattr(wire, "LIBRARY", None) == "0.2.37",
          str(getattr(wire, "LIBRARY", None)))
    check("the library in use is new enough", nfua_common._tuple(nfua_common.__version__) >= (0, 2, 37),
          nfua_common.__version__)
    old = os.path.join(T, "oldlib")
    shutil.copytree(os.path.join(wire.LIB, "nfua_common"), os.path.join(old, "nfua_common"),
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    init = os.path.join(old, "nfua_common", "__init__.py")
    text = open(init, encoding="utf-8").read()
    w(init, text.replace('__version__ = "%s"' % nfua_common.__version__, '__version__ = "0.2.36"'))
    home = os.path.join(T, "home")
    run = os.path.join(T, "run")
    os.makedirs(home)
    os.makedirs(run, mode=0o700)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "SESSION_MANAGER")}
    env.update(NFUA_COMMON=old, HOME=home, XDG_RUNTIME_DIR=run, XDG_CONFIG_HOME=home + "/.config",
               DBUS_SESSION_BUS_ADDRESS="unix:path=" + run + "/no-bus", QT_QPA_PLATFORM="offscreen")
    p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--keys", "--json"], cwd=T, env=env,
                       capture_output=True, text=True, timeout=60)
    check("an older library (0.2.36): the command line stops with the library's line, not a traceback",
          p.returncode != 0 and "too old" in p.stderr and "0.2.37" in p.stderr and "Traceback" not in p.stderr,
          "rc %d: %s" % (p.returncode, p.stderr.strip()[-300:]))
    env["NFUA_COMMON"] = wire.LIB
    p = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--keys", "--json"], cwd=T, env=env,
                       capture_output=True, text=True, timeout=60)
    check("the library in use: the same command answers", p.returncode == 0 and "icon_style" in p.stdout,
          "rc %d: %s" % (p.returncode, p.stderr.strip()[-300:]))

    # ------------------------------------------------------------------ no own copy of the scan
    src = open(os.path.join(ROOT, "bluetooth.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    check("bluetooth.py keeps no sysfs scan of its own (no hci / function / rfkill readers, no glob)",
          not funcs & {"_hcis", "_functions", "_blocked", "_read", "_hex", "_driver"} and "import glob" not in src
          and "/sys/bus/" not in src.split('"""', 2)[2], str(sorted(funcs)))

    # ------------------------------------------------------------------ scan() = the library's answer for the root
    seen = []
    real_fn = hw.bluetooth_adapters

    def spy(root=""):
        seen.append(root)
        return {"working": [], "no_driver": [{"bus": "pci", "id": "1:2", "where": "x", "driver": None, "hci": [],
                                              "blocked": None}], "not_started": []}
    hw.bluetooth_adapters = spy
    try:
        os.environ["NFUA_SETTINGS_ROOT"] = "/some/fake/root"
        got = bluetooth.scan()
        check("scan() asks the library for $NFUA_SETTINGS_ROOT and gives its answer", seen == ["/some/fake/root"]
              and got["no_driver"][0]["id"] == "1:2", "%s %s" % (seen, got))
        check("present() follows it", bluetooth.present())
        os.environ.pop("NFUA_SETTINGS_ROOT")
        seen.clear()
        bluetooth.scan()
        check("no $NFUA_SETTINGS_ROOT: the library's own root (\"\" = $NFUA_SYSROOT, else the real one)", seen == [""],
              str(seen))
    finally:
        hw.bluetooth_adapters = real_fn

    # ------------------------------------------------------------------ the same results as before on a fake tree
    r = os.path.join(T, "tree")
    d = r + "/sys/devices/pci0000:00/0000:03:00.1"                  # a combo card's Bluetooth half, no driver
    for k, v in (("class", "0x0d1100"), ("vendor", "0x1234"), ("device", "0x0298")):
        w(d + "/" + k, v + "\n")
    link(r + "/sys/bus/pci/devices/0000:03:00.1", d)
    u = r + "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-4"         # a working USB adapter, soft-blocked
    w(u + "/idVendor", "1234\n")
    w(u + "/idProduct", "0005\n")
    link(r + "/sys/bus/usb/devices/1-4", u)
    for n in range(2):
        i = "%s/1-4:1.%d" % (u, n)
        for k, v in (("bInterfaceClass", "e0"), ("bInterfaceSubClass", "01"), ("bInterfaceProtocol", "01")):
            w(i + "/" + k, v + "\n")
        link(r + "/sys/bus/usb/devices/1-4:1.%d" % n, i)
        os.makedirs(r + "/sys/bus/usb/drivers/btdrv", exist_ok=True)
        link(i + "/driver", r + "/sys/bus/usb/drivers/btdrv")
    h = u + "/1-4:1.0/bluetooth/hci0"
    os.makedirs(h)
    link(h + "/device", u + "/1-4:1.0")
    w(h + "/rfkill0/soft", "1\n")
    w(h + "/rfkill0/hard", "0\n")
    link(r + "/sys/class/bluetooth/hci0", h)
    os.makedirs(r + "/sys/class/bluetooth/hci0:12", exist_ok=True)   # a connection, not an adapter
    os.environ["NFUA_SETTINGS_ROOT"] = r
    s = bluetooth.scan()
    os.environ.pop("NFUA_SETTINGS_ROOT")
    check("fake tree: the PCI function without a driver", s["no_driver"] == [
        {"bus": "pci", "id": "1234:0298", "where": "0000:03:00.1", "driver": None, "hci": [], "blocked": None}], str(s))
    check("... the USB adapter (two interfaces = one) works, soft-blocked, the connection hci0:12 is no adapter",
          s["working"] == [{"bus": "usb", "id": "1234:0005", "where": "1-4", "driver": "btdrv", "hci": ["hci0"],
                            "blocked": "soft"}] and s["not_started"] == [], str(s))
    check("... the page's lines as before", bluetooth.working_line(s["working"][0]) ==
          "hci0 (USB device 1234:0005 at 1-4, driver btdrv): turned off (airplane mode or the Bluetooth button)"
          and "PCI device 1234:0298 at 0000:03:00.1" in bluetooth.no_driver_line(s["no_driver"][0]))
    empty = os.path.join(T, "empty")
    os.makedirs(empty + "/sys")
    os.environ["NFUA_SETTINGS_ROOT"] = empty
    check("a tree with no Bluetooth at all: nothing, the page is left out", not bluetooth.present())
    os.environ.pop("NFUA_SETTINGS_ROOT")
finally:
    shutil.rmtree(T, ignore_errors=True)

print("wavec: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
