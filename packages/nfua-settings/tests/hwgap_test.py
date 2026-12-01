#!/usr/bin/env python3
"""Honest hardware-gap pages on a private screen with a sandbox HOME (run by tests/all.sh):
  - Devices > Bluetooth & other devices on fake sysfs trees: a Bluetooth function with no driver (PCI half of a combo
    card, USB), one whose driver started no adapter, a working adapter switched off, and a stand-in of this PC (no
    Bluetooth at all: the page is left out, Devices is as before); this PC's real /sys is only read;
  - System > Battery's charge limit rows: left out without a limit file (the page exactly as before), shown with the
    kernel's file and changed through the root helper's code on a private bus (stand-in polkit, fake root).
Never the real system bus, the real /sys for writing, or a real polkit prompt."""
import os
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
import fixtures  # noqa: E402
fixtures.seed(W)

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def link(path, target):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.symlink(target, path)


def pci(r, slot, cls, vendor, device, driver=None):
    d = r + "/sys/devices/pci0000:00/" + slot
    for k, v in (("class", cls), ("vendor", vendor), ("device", device)):
        fixtures.w(d + "/" + k, v + "\n")
    link(r + "/sys/bus/pci/devices/" + slot, d)
    if driver:
        os.makedirs(r + "/sys/bus/pci/drivers/" + driver, exist_ok=True)
        link(d + "/driver", r + "/sys/bus/pci/drivers/" + driver)
    return d


def usb(r, port, vid, pid, driver=None, ifaces=2):
    d = r + "/sys/devices/pci0000:00/0000:00:14.0/usb1/" + port
    fixtures.w(d + "/idVendor", vid + "\n")
    fixtures.w(d + "/idProduct", pid + "\n")
    link(r + "/sys/bus/usb/devices/" + port, d)
    for n in range(ifaces):
        i = "%s/%s:1.%d" % (d, port, n)
        for k, v in (("bInterfaceClass", "e0"), ("bInterfaceSubClass", "01"), ("bInterfaceProtocol", "01")):
            fixtures.w(i + "/" + k, v + "\n")
        link(r + "/sys/bus/usb/devices/%s:1.%d" % (port, n), i)
        if driver:
            os.makedirs(r + "/sys/bus/usb/drivers/" + driver, exist_ok=True)
            link(i + "/driver", r + "/sys/bus/usb/drivers/" + driver)
    return d


def hci(r, name, dev, soft="0", hard="0"):
    h = dev + "/bluetooth/" + name
    os.makedirs(h, exist_ok=True)
    link(h + "/device", dev)
    fixtures.w(h + "/rfkill0/type", "bluetooth\n")
    fixtures.w(h + "/rfkill0/soft", soft + "\n")
    fixtures.w(h + "/rfkill0/hard", hard + "\n")
    link(r + "/sys/class/bluetooth/" + name, h)


def pc(r):
    """A stand-in of this PC: a wired network card and a USB keyboard, no Bluetooth, no battery."""
    pci(r, "0000:05:00.0", "0x020000", "0x1234", "0x0001", driver="netdrv")
    d = r + "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-2"
    fixtures.w(d + "/idVendor", "1234\n")
    fixtures.w(d + "/idProduct", "0002\n")
    for k, v in (("bInterfaceClass", "03"), ("bInterfaceSubClass", "01"), ("bInterfaceProtocol", "01")):
        fixtures.w(d + "/1-2:1.0/" + k, v + "\n")
    link(r + "/sys/bus/usb/devices/1-2:1.0", d + "/1-2:1.0")
    fixtures.w(r + "/sys/class/power_supply/AC/type", "Mains\n")
    return r


import bluetooth  # noqa: E402
import pages  # noqa: E402

BEFORE_DEVICES = ["printers", "camera", "mouse", "autoplay", "typing", "keyboard-shortcuts"]
os.environ.pop("NFUA_SETTINGS_ROOT", None)
real = bluetooth.scan()
check("this PC (real /sys, read only): no Bluetooth adapter, none without a driver: the page is left out",
      not any(real.values()) and pages.registry().find("bluetooth") is None, str(real))

trees = {}
r = trees["pc"] = pc(W + "/bt-pc")
os.environ["NFUA_SETTINGS_ROOT"] = r
reg = pages.registry()
check("stand-in of this PC: no Bluetooth page; Devices exactly as before",
      reg.find("bluetooth") is None and [p.id for p in reg.categories[1].pages] == BEFORE_DEVICES,
      str([p.id for p in reg.categories[1].pages]))

r = trees["combo"] = pc(W + "/bt-combo")                  # a combo card: Wi-Fi half has a driver, Bluetooth half none
pci(r, "0000:03:00.0", "0x028000", "0x1234", "0x0290", driver="wifidrv")
pci(r, "0000:03:00.1", "0x0d1100", "0x1234", "0x0298")
os.environ["NFUA_SETTINGS_ROOT"] = r
s = bluetooth.scan()
check("combo card: the Bluetooth PCI function without a driver, no hci device", s["working"] == [] and s["not_started"] == []
      and [(a["bus"], a["id"], a["where"], a["driver"]) for a in s["no_driver"]] == [("pci", "1234:0298", "0000:03:00.1", None)],
      str(s))
check("... the hint names it honestly, with the device id",
      bluetooth.no_driver_line(s["no_driver"][0]).startswith("A Bluetooth adapter was found but has no working driver "
                                                             "(PCI device 1234:0298 at 0000:03:00.1)"))
reg = pages.registry()
check("... the page is shown, first in Devices (as in Windows)", reg.find("bluetooth") is not None and
      [p.id for p in reg.categories[1].pages] == ["bluetooth"] + BEFORE_DEVICES)

r = trees["usbnodriver"] = pc(W + "/bt-usb")
usb(r, "1-4", "1234", "0003")
os.environ["NFUA_SETTINGS_ROOT"] = r
s = bluetooth.scan()
check("a USB Bluetooth dongle without a driver: one adapter (its two interfaces merged)",
      [(a["bus"], a["id"], a["where"]) for a in s["no_driver"]] == [("usb", "1234:0003", "1-4")], str(s))

r = trees["notstarted"] = pc(W + "/bt-nostart")
usb(r, "1-4", "1234", "0004", driver="btdrv")
os.environ["NFUA_SETTINGS_ROOT"] = r
s = bluetooth.scan()
check("a driver bound but no hci device: 'did not start', with the driver's name",
      [a["driver"] for a in s["not_started"]] == ["btdrv"] and not s["no_driver"] and not s["working"]
      and "did not start" in bluetooth.not_started_line(s["not_started"][0]), str(s))

r = trees["working"] = pc(W + "/bt-ok")
dev = usb(r, "1-4", "1234", "0005", driver="btdrv")
hci(r, "hci0", dev + "/1-4:1.0", soft="1")
os.environ["NFUA_SETTINGS_ROOT"] = r
s = bluetooth.scan()
check("a working adapter: hci0 on its USB interface, soft-blocked", [a["hci"] for a in s["working"]] == [["hci0"]]
      and s["working"][0]["blocked"] == "soft" and not s["no_driver"] and not s["not_started"], str(s))
check("... its line", bluetooth.working_line(s["working"][0]) == "hci0 (USB device 1234:0005 at 1-4, driver btdrv): turned "
      "off (airplane mode or the Bluetooth button)", bluetooth.working_line(s["working"][0]))

# ---------------------------------------------------------------- the window
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel  # noqa: E402
import app as appmod  # noqa: E402
qapp = appmod.make_app()


def texts(w):
    return " ".join(lab.text() for lab in w.findChildren(QLabel)) if w is not None else ""


def window():
    win = appmod.SettingsWindow(pages.registry())
    win.resize(1130, 1000)
    win.show()
    QTest.qWaitForWindowExposed(win)
    return win


os.environ["NFUA_SETTINGS_ROOT"] = trees["combo"]
win = window()
check("combo: --page bluetooth opens it", win.open_page("bluetooth") and win.current.id == "bluetooth")
QTest.qWait(200)
hint = win.widget_for("bluetooth.nodriver.0")
check("the hint is on the page (not 'no Bluetooth'), with Device Manager to look at the device",
      "has no working driver" in texts(hint) and "1234:0298" in texts(hint) and win.widget_for("bluetooth.devmgr") is not None
      and win.widget_for("bluetooth.add") is None and "no Bluetooth" not in texts(win.view), texts(hint))
win.grab().save(os.path.join(ROOT, "shots", "bluetooth-nodriver-dark.png"))
win.close()
os.environ["NFUA_SETTINGS_ROOT"] = trees["working"]
win = window()
win.open_page("bluetooth")
QTest.qWait(200)
check("working: the adapter line and Add Bluetooth or other device, no hint", "hci0" in texts(win.widget_for("bluetooth.adapter.0"))
      and win.widget_for("bluetooth.add") is not None and win.widget_for("bluetooth.nodriver.0") is None)
win.close()

# ---------------------------------------------------------------- Battery: charge limit rows
import chargefix  # noqa: E402
BEFORE_BATTERY = ["Battery", "battery.level", "battery.health", "Battery saver", "battery.saver", "Battery usage",
                  "battery.usage"]
fixtures.w(W + "/ppd", "balanced\n")
fixtures.w(W + "/bin/powerprofilesctl", '#!/bin/bash\ncase "$1" in get) cat "$W/ppd";; set) echo "$2" > "$W/ppd";; '
           '*) exit 2;; esac\n', 0o755)
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
nolimit = chargefix.world(W + "/bat-nolimit", kind=None)
os.environ["NFUA_SETTINGS_ROOT"] = nolimit
reg = pages.registry()
check("a battery without a charge limit file: the Battery page exactly as before",
      [i.key for i in reg.find("batterysaver").build()] == BEFORE_BATTERY, str([i.key for i in reg.find("batterysaver").build()]))
lim = chargefix.world(W + "/bat-limit", kind="standard")
bus = chargefix.start(lim)
os.environ["NFUA_SETTINGS_CHARGE_BUS"] = bus.address
os.environ["NFUA_SETTINGS_ROOT"] = lim
try:
    keys = [i.key for i in pages.registry().find("batterysaver").build()]
    check("with the kernel's file: the charge limit rows between Battery saver and Battery usage", keys ==
          BEFORE_BATTERY[:5] + ["Charge limit", "battery.charge-limit", "battery.charge-limit.note"] + BEFORE_BATTERY[5:], str(keys))
    win = window()
    win.open_page("batterysaver")
    QTest.qWait(200)
    cl = win.widget_for("battery.charge-limit")
    check("the drop-down reads 100 % and explains 80 %", cl.control.currentData() == 100 and
          "80 % (recommended" in cl.control.itemText(cl.control.findData(80)))
    page_text = texts(win.view)
    check("the page says what 80 % means", "stopping at 80 % keeps more of its capacity" in page_text and
          "Each change asks for your password" in page_text)
    i = cl.control.findData(80)
    cl.control.setCurrentIndex(i)
    cl.control.activated.emit(i)
    QTest.qWait(300)
    check("80 % chosen: written through the helper (password asked), read back", chargefix.read(chargefix.end_file(lim)) == "80"
          and cl.control.currentData() == 80 and len(bus.polkit_calls()) == 1 and "stops charging at 80 %" in texts(cl),
          texts(cl))
    win.grab().save(os.path.join(ROOT, "shots", "battery-chargelimit-dark.png"))
    bus.polkit("dismissed")
    i = cl.control.findData(100)
    cl.control.setCurrentIndex(i)
    cl.control.activated.emit(i)
    QTest.qWait(300)
    check("the password prompt closed: still 80 %, said so", chargefix.read(chargefix.end_file(lim)) == "80"
          and cl.control.currentData() == 80 and "prompt was closed" in texts(cl), texts(cl))
    win.close()
finally:
    bus.stop()
print("hwgap: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
testing.qt_exit(1 if fails else 0)
