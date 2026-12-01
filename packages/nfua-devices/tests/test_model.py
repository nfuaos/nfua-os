#!/usr/bin/env python3
"""The model on the stand-in machine: one tile per physical device, the right kinds, sections,
merges, printers, Bluetooth states, --list --json. Runs inside the harness with tests/stand.py."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_devices import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_devices import actions, avahi, bluez, cups, gate, model, notify, phones, sysbus, udisks  # noqa: E402

t = Checks("model")


def head(s):
    print("--", s, flush=True)


page = model.Page()
by = {x.name: x for x in page.tiles}


class Missing:
    def __getattr__(self, k):
        raise KeyError("no such tile")


for _n in ("Acme Combo Receiver", "Nobody Mystery Gadget", "Phone Co Phone", "Radio Co BT Adapter", "BT Keyboard",
           "BT Headphones", "Office Laser", "PDF", "Print Co LaserJet 100", "Print Co InkJet 7",
           "Stick Co USB Flash", "Cam Co HD Webcam", "Fruit Co Phone", "Snap Co Camera", "Hall Printer"):
    by.setdefault(_n, Missing())

head("one tile per physical device")
t.eq(page.why, [], "Device Manager's hardware model found", "devmgr dir %s" % __import__("nfua_devices.peers").peers.devmgr_dir())
print("tiles:", [x.name for x in page.tiles], flush=True)
t.eq(page.counts(), {"devices": 14, "printers": 4, "found": 1, "unspecified": 2},
     "14 devices, 4 printers, 1 found on the network, 2 unspecified")
for name, kind in (("TEST-PC", "computer"), ("Acme Combo Receiver", "keyboard"),
                   ("Rodent Wireless Mouse Receiver", "mouse"), ("Sound Co USB Headset", "headset"),
                   ("Cam Co HD Webcam", "webcam"), ("Pad Co Gamepad", "gamepad"), ("Phone Co Phone", "phone"),
                   ("Stick Co USB Flash", "storage"), ("Goldstar TESTMON", "monitor"), ("Dell SECOND", "monitor"),
                   ("BT Keyboard", "keyboard"), ("BT Headphones", "headset"),
                   ("Nobody Mystery Gadget", "unknown"), ("Radio Co BT Adapter", "bluetooth_radio"),
                   ("Fruit Co Phone", "phone"), ("Snap Co Camera", "camera"), ("Hall Printer", "printer_found")):
    t.eq(by.get(name).kind if name in by else None, kind, "%s is a %s" % (name, kind))
t.eq(page.tiles[0].name, "TEST-PC", "this computer comes first")
t.ok(not any("hub" in x.name.lower() for x in page.tiles), "no hub has a tile")
t.ok(not any("TESTDISK" in x.name or "PS/2" in x.name or "HD Audio" in x.name for x in page.tiles),
     "internal disk, PS/2 keyboard and the internal sound card are part of the computer")
t.ok("monitor:" not in "".join(x.id for x in page.tiles if "DP-2" in x.id), "a disconnected monitor has no tile")
t.eq(len([x for x in page.tiles if x.name.startswith("Acme")]), 1, "the combo receiver's two functions are one tile")
acme = by["Acme Combo Receiver"]
t.eq(len(acme.functions) >= 2, True, "its keyboard and mouse functions are listed (%d)" % len(acme.functions))
t.ok(any(c == "Keyboards" for c, _n in acme.functions) and any(c.startswith("Mice") for c, _n in acme.functions),
     "functions: a keyboard and a mouse")
t.ok(len(by["Cam Co HD Webcam"].functions) >= 1, "the webcam's camera and microphone merge")
t.eq(by["Nobody Mystery Gadget"].section, "unspecified", "a device with no driver goes to Unspecified")
t.ok("Code 28" in by["Nobody Mystery Gadget"].problem, "and shows the driver problem")
t.eq(by["Phone Co Phone"].problem, "", "an MTP phone without a kernel driver is fine")
t.eq(by["Radio Co BT Adapter"].section, "unspecified", "the Bluetooth radio is Unspecified")
t.ok(all("/bluetooth/" not in (f or "") for f in [by["Radio Co BT Adapter"].devpath]), "radio devpath is its USB device")
t.ok(not any(n == "BT Keyboard" for _c, n in by["Radio Co BT Adapter"].functions),
     "the paired keyboard's input is not counted as the radio's")
t.ok(by["BT Keyboard"].functions, "the paired keyboard's input merges into its Bluetooth tile")
t.ok("devmgr" in by["BT Keyboard"].actions, "a connected Bluetooth keyboard can open Device Manager")
t.ok("Battery" in dict(by["BT Headphones"].details), "battery level from BlueZ")
t.eq(by["BT Headphones"].status, "Paired, not connected", "paired, not connected")

head("printers")
pr = page.section("printers")
t.eq([x.name for x in pr], ["Office Laser", "PDF", "Print Co InkJet 7", "Print Co LaserJet 100"], "printer tiles")
t.ok(by["Office Laser"].default, "the default printer is marked")
t.ok("set_default" not in by["Office Laser"].actions, "no 'Set as default' on the default printer")
t.ok("set_default" in by["PDF"].actions, "'Set as default' on the others")
t.eq(by["PDF"].kind, "printer_pdf", "a cups-pdf queue is the PDF printer")
t.ok("2 documents" in by["Office Laser"].status, "documents in the queue: %s" % by["Office Laser"].status)
lj = by["Print Co LaserJet 100"]
t.eq(lj.bus, "cups", "the USB LaserJet with a queue is the queue's tile")
t.ok(lj.devpath and lj.devpath.endswith("/1-7"), "and keeps its USB path for Device Manager")
t.eq(len([x for x in page.tiles if "LaserJet" in x.name]), 1, "only one LaserJet tile")
ij = by["Print Co InkJet 7"]
t.ok("add_printer" in ij.actions and ij.bus == "usb", "a USB printer without a queue offers Add a printer")

head("storage, eject")
st = by["Stick Co USB Flash"]
t.ok("eject" in st.actions, "the USB stick can be ejected")
t.eq(st.ref["drive"]["mounts"], ["/media/jdoe/STICK"], "udisks says where it is opened")
t.ok(any(k == "Capacity" for k, _v in st.details), "its capacity is shown")

head("JSON (--list --json)")
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "run.py"), "--list", "--json"],
                   capture_output=True, text=True, timeout=60)
t.eq(r.returncode, 0, "--list --json exits 0")
try:
    j = json.loads(r.stdout)
except ValueError:
    j = {}
t.eq(len(j.get("tiles", [])), 21, "21 tiles in the JSON")
t.eq(j.get("bluetooth", {}).get("state"), "on", "Bluetooth state in the JSON")
t.eq(j.get("print_service", {}).get("state"), "on", "print service state in the JSON")
t.eq(j.get("print_service", {}).get("default"), "Office_Laser", "default printer in the JSON")
t.ok(all(set(x) >= {"id", "name", "kind", "section", "slot", "status", "actions"} for x in j.get("tiles", [])),
     "every tile has id, name, kind, section, slot, status, actions")
r2 = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "run.py"), "--list"],
                    capture_output=True, text=True, timeout=60)
t.ok("Devices (14)" in r2.stdout and "Printers (4)" in r2.stdout and "Found on the network (1)" in r2.stdout,
     "--list prints the groups")
t.eq(j.get("print_service", {}).get("enabled"), True, "printing enabled (systemd units) in the JSON")
t.eq(j.get("zeroconf", {}).get("printers"), 4 - 1, "three printers announced (ipp + ipps of one are one)")

head("Found on the network (Avahi)")
z = avahi.state()
t.ok(z["ok"], "Avahi read through the stand-in bus: %s" % z.get("why"))
names = sorted(p["name"] for p in z["printers"])
t.eq(names, ["Hall Printer", "Office Laser", "Print Co InkJet 7 (USB)"], "announced printers, one each")
hall = next(p for p in z["printers"] if p["name"] == "Hall Printer")
t.ok(hall["secure"] and hall["uri"] == "dnssd://Hall%20Printer._ipps._tcp.local/?uuid=0000aaaa-0000-0000-0000-000000000001",
     "Hall Printer: ipps wins, CUPS' dnssd address with its UUID (%s)" % hall["uri"])
ink = next(p for p in z["printers"] if p["usb"])
t.eq(ink["uri"], "ipp://localhost:60000/ipp/print", "ipp-usb's USB printer: a localhost address")
hp = by["Hall Printer"]
t.eq(hp.section, "found", "Hall Printer is under Found on the network")
t.ok(hp.actions[0] == "add_found", "with one-click Add")
t.ok(("Location", "Hall") in hp.details and any(k == "Printer's web page" for k, _v in hp.details),
     "its location and web page from the announcement")
t.ok(not any(x.section == "found" and x.name == "Office Laser" for x in page.tiles),
     "Office Laser has a queue: not listed again")
t.ok("add_found" in ij.actions and "driverless" in ij.status, "the USB InkJet gets ipp-usb's address: %s" % ij.status)
t.eq(ij.ref["found"]["uri"], "ipp://localhost:60000/ipp/print", "and adds through it")
pl = actions.plan("add-found", hp, "", page)
t.ok(pl["possible"] and any("-m everywhere" in s and "dnssd://Hall" in s for s in pl["steps"]),
     "--plan add-found: a driverless queue %s" % pl["steps"])
t.ok("Not possible" not in str(pl) and pl["gate"] is None, "allowed against the stand-ins")

head("printing on / off (systemd)")
t.eq(page.printing["units"]["cups.socket"], {"file": "enabled", "active": "active"}, "cups.socket enabled + active")
p_on = actions.plan("printing-on", None, "", page)
t.ok(not p_on["possible"] and "on already" in p_on["why"], "Turn on printing: on already")
p_off = actions.plan("printing-off", None, "", page)
t.ok(p_off["possible"] and "2 waiting documents" in p_off["confirm"], "Turn off asks, says 2 documents wait")
t.ok(any("DisableUnitFiles" in s for s in p_off["steps"]) and any("StopUnit(cups.socket" in s for s in p_off["steps"]),
     "Turn off = StopUnit + DisableUnitFiles")
t.eq(cups.printing_enabled({}), None, "systemd unreadable: unknown")
t.eq(cups.printing_enabled({u: {"file": "disabled", "active": "inactive"} for u in cups.ALL_UNITS}), False,
     "everything disabled: off")

head("phones and cameras (GVfs)")
ph, ip, cam = by["Phone Co Phone"], by["Fruit Co Phone"], by["Snap Co Camera"]
t.eq(ph.ref.get("media", {}).get("uri"), "mtp://Phone_Co_Phone_PC0001/", "the MTP phone found by its USB device node")
t.eq(ph.actions[:2], ["import_media", "open_device"], "Import photos and videos, Open first")
t.eq(cam.ref.get("media", {}).get("kind"), "gphoto2", "the camera through gphoto2")
t.eq(ip.status, "Unlock the phone and tap Trust on it", "an AFC phone without a volume: unlock and trust")
t.ok("import_media" not in ip.actions, "nothing to import from it yet")
t.eq(len([x for x in page.tiles if "Documents on" in x.name]), 0, "the AFC phone's app document volumes get no tile")
os.environ["NFUA_DEVICES_IMPORT_CMD"] = "/nonexistent/nfua-import"
pi = actions.plan("import", ph, "", page)
t.ok(not pi["possible"] and "not installed" in pi["why"], "Import greyed while the import app is missing")
os.environ["NFUA_DEVICES_IMPORT_CMD"] = sys.executable
pi = actions.plan("import", ph, "", page)
t.ok(pi["possible"] and pi["steps"][0].endswith("--device mtp://Phone_Co_Phone_PC0001/"), "Import: --device URI")
del os.environ["NFUA_DEVICES_IMPORT_CMD"]
sys.path.insert(0, HERE)
import fixture  # noqa: E402
fixture.gio_state(os.environ["NFUA_DEVICES_STAND"], afc=True)
p3 = model.Page()
ip3 = p3.find("Fruit Co Phone")
t.eq(ip3.ref.get("media", {}).get("uri"), "afc://00008110-001A2B3C0E12401E/",
     "trusted: the phone's AFC volume matched by its serial (UDID)")
t.ok("import_media" in ip3.actions, "and it can be imported from")
fixture.gio_state(os.environ["NFUA_DEVICES_STAND"])
t.eq(phones.serial_of("mtp", "mtp://Some_Vendor_Model_ABC123/"), "ABC123", "MTP serial from the address")
text = open(os.path.join(HERE, "fixture_gio_real.txt")).read()
real = phones.parse(text)
t.eq([(v["kind"], v["mounted"]) for v in real], [("mtp", True), ("afc", False)],
     "gio's real layout (drives, volumes, mounts) parses")

head("Printer ready (--watch --once)")
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "run.py"), "--watch", "--once"],
                   capture_output=True, text=True, timeout=60)
t.eq(r.returncode, 0, "--watch --once exits 0 (%s)" % r.stderr.strip()[-200:])
log = os.environ["NFUA_DEVICES_NOTIFY_LOG"]
notes = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
t.eq(sorted(n["summary"] for n in notes), ["Printer ready: Hall Printer", "Printer ready: Office Laser",
                                           "Printer ready: Print Co InkJet 7 (USB)"],
     "first time: 'Printer ready: NAME' for each (cups-browsed runs, so the queued one too)")
t.ok(any("set up" in n["body"] for n in notes if "Office" in n["summary"]), "the queued one is 'set up'")
t.ok(any("add it with one click" in n["body"] for n in notes if "Hall" in n["summary"]), "the others: add with one click")
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "run.py"), "--watch", "--once"],
                   capture_output=True, text=True, timeout=60)
t.eq(len(open(log).readlines()), 3, "second time: no notification again")
t.ok(os.path.realpath(notify.seen_file()).startswith(os.path.realpath(os.environ["HOME"])), "seen list in the test HOME")

head("Bluetooth and print service states")
for mode, want in (("off", "off"), ("none", "no-adapter"), ("absent", "no-service")):
    t.eq(bluez.STATE_TEXT[want] != "", True, "text for %s" % want)
cups_off = dict(page.printing, service="off", printers=[], text=cups.SERVICE_TEXT["off"])
p2 = model.Page(bt={"state": "no-adapter", "text": bluez.STATE_TEXT["no-adapter"], "adapters": [], "devices": []},
                printing=cups_off, found={"ok": False, "why": "x", "printers": []})
t.eq(p2.counts()["printers"], 2, "print service off: only the two USB printers stay (no queues)")
t.eq(p2.as_json()["print_service"]["text"], "Printing is off", "and the page says 'Printing is off'")
t.eq(p2.as_json()["bluetooth"]["text"], "This PC has no Bluetooth adapter", "no adapter is said plainly")
t.ok(not any(x.bus == "bluetooth" for x in p2.tiles), "no Bluetooth tiles without BlueZ")

head("never the real system")
t.ok(sysbus.fake() and cups.fake(), "stand-ins in use (bus + print commands)")
saved = os.environ.pop("NFUA_DEVICES_SYSTEM_BUS")
sysbus.reset()
try:
    sysbus.connection()
    t.ok(False, "the real system bus is refused inside the harness")
except sysbus.BusRefused:
    t.ok(True, "the real system bus is refused inside the harness")
t.eq(bluez.state()["state"], "unreadable", "BlueZ reads as unreadable then")
t.eq(udisks.state()["ok"], False, "udisks reads as not available then")
t.eq(avahi.state()["ok"], False, "Avahi reads as not available then")
t.eq(cups.units(), {}, "systemd's units read as unknown then")
os.environ["NFUA_DEVICES_SYSTEM_BUS"] = saved
sysbus.reset()
saved = os.environ.pop("NFUA_DEVICES_CUPS_BIN")
t.eq(cups.service_state()[0], "unreadable", "real print commands are never run inside the harness")
os.environ["NFUA_DEVICES_CUPS_BIN"] = saved
saved = os.environ.pop("NFUA_DEVICES_GIO_BIN")
t.ok(not phones.state()["ok"], "the real gio is never run inside the harness")
os.environ["NFUA_DEVICES_GIO_BIN"] = saved
saved = os.environ.pop("NFUA_DEVICES_NOTIFY_LOG")
t.eq(notify.send("x", "y"), 0, "no notification reaches the real desktop inside the harness")
os.environ["NFUA_DEVICES_NOTIFY_LOG"] = saved
with open(os.path.join(os.path.dirname(HERE), "nfua_devices", "app.py"), encoding="utf-8") as _fh:
    t.ok("crash.install(app, APP)" in _fh.read(), "AUD-04: crash.install wired in nfua_devices/app.py")
sys.exit(t.finish())
