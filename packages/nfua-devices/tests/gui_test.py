#!/usr/bin/env python3
"""The window on a hidden screen with the stand-ins: groups, selection, command bar, menus, and
every change by "clicking" (each lands at the stand-in: calls.log / cups.json), dialogs,
dark / light pictures at scale 2.

    python3 tests/gui_test.py full | service-off | printing-deny | no-avahi | deny | no-adapter |
                              no-service | bt-off                    (inside with_stand.sh)"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_devices import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog  # noqa: E402

from nfua_devices import app as dapp  # noqa: E402
from nfua_devices import dialogs  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "full"
t = Checks("gui-" + MODE)
STAND = os.environ["NFUA_DEVICES_STAND"]
SHOTS = os.environ.get("NFUA_DEVICES_SHOTS") or os.path.join(os.environ["W"], "shots")
os.makedirs(SHOTS, exist_ok=True)
REC = os.path.join(STAND, "devmgr-calls")
with open(os.path.join(STAND, "devmgr.sh"), "w") as f:
    f.write("#!/bin/sh\necho \"$@\" >> %s\n" % REC)
os.chmod(os.path.join(STAND, "devmgr.sh"), 0o755)
os.environ["NFUA_DEVICES_DEVMGR_CMD"] = os.path.join(STAND, "devmgr.sh")
for _app in ("import", "explorer"):
    _rec = os.path.join(STAND, _app + "-calls")
    with open(os.path.join(STAND, _app + ".sh"), "w") as f:
        f.write("#!/bin/sh\necho \"$@\" >> %s\n" % _rec)
    os.chmod(os.path.join(STAND, _app + ".sh"), 0o755)
    os.environ["NFUA_DEVICES_%s_CMD" % _app.upper()] = os.path.join(STAND, _app + ".sh")


def recorded(app_name):
    try:
        return open(os.path.join(STAND, app_name + "-calls")).read()
    except OSError:
        return ""
real_lpoptions = os.path.join(os.environ.get("REAL_HOME", "/nonexistent"), ".cups", "lpoptions")
real_before = os.path.exists(real_lpoptions) and os.stat(real_lpoptions).st_mtime


def pump(sec=0.05):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def until(cond, sec=10.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def calls():
    try:
        with open(os.environ["FAKESYS_LOG"]) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def cups():
    with open(os.environ["FAKESYS_CUPS_STATE"]) as f:
        return json.load(f)


def idle():
    return until(lambda: not win.loading and win.jobs.running == 0, 15)


def shot(name):
    pump(0.3)
    win.grab().save(os.path.join(SHOTS, name))


app, win = dapp.build(2.0)
answers = []
win.ask = lambda text, title="": (answers.append(text), True)[1]
told = []
win.tell = lambda text, error=False: told.append((text, error))
win.resize(1700, 1250)
win.show()
win.refresh()
t.ok(idle(), "the page reads the devices")
t.ok(until(lambda: win.paint_watch.painted, 5), "the window is painted")
counts = {k: g.count for k, g in win.groups.items()}

def accent_share(img):
    """Share of the opaque pixels of IMG in the look's accent colour."""
    from PyQt6.QtGui import QColor
    from nfua_common import theme
    acc = QColor(theme.named(which="apps")["accent"])
    opaque = near = 0
    for x in range(img.width()):
        for y in range(img.height()):
            c = img.pixelColor(x, y)
            if c.alpha() < 200:
                continue
            opaque += 1
            near += abs(c.red() - acc.red()) + abs(c.green() - acc.green()) + abs(c.blue() - acc.blue()) <= 24
    return near / opaque if opaque else 0.0


def run():
    if MODE == "full":
        sh = accent_share(app.windowIcon().pixmap(32, 32).toImage())
        t.ok(sh >= 0.5, "the window icon is drawn in the accent colour like the other apps (M-52, %.0f %%)" % (sh * 100))
        t.eq(counts, {"devices": 14, "printers": 4, "found": 1, "unspecified": 2}, "the four groups")
        t.ok(not win.groups["printers"].banner.isVisible(), "no banner while printing is on")
        t.ok(win.groups["printers"].off_btn.isVisible(), "'Turn off printing' on the Printers header")
        t.ok(win.groups["found"].isVisible(), "'Found on the network' shows")
        t.ok(win.pane_name.text() == "21 items" and win.statusBar().currentMessage() == "",
             "nothing selected: the count once, in the details pane")
        shot("main-dark.png")
        t.ok(win.select("printer:Office_Laser"), "select the default printer")
        t.eq(win.selected_id, "printer:Office_Laser", "it is selected")
        vis = [k for k, b in win.cmd.items() if b.isVisible()]
        t.ok({"see_printing", "prefs", "remove"} <= set(vis), "printer commands: %s" % vis)
        for k in vis:
            b = win.cmd[k]
            t.ok(b.width() >= b.sizeHint().width(), "command %s is not squeezed (%d < %d)" % (
                k, b.width(), b.sizeHint().width()))
        t.ok("set_default" not in vis and "eject" not in vis, "no Set as default / Eject on the default printer")
        t.ok("Office Laser" in win.pane_name.text(), "the details pane names it")
        t.ok("items" not in win.pane_name.text() and "items" not in win.statusBar().currentMessage(),
             "no item count while a tile is selected")
        g = win.groups["printers"]
        it = g.list.findItems("Office Laser", Qt.MatchFlag.MatchExactly)[0]
        win.tile_menu(g.list, g.list.visualItemRect(it).center())
        t.ok("See &what's printing" in win.last_menu and "P&roperties" in win.last_menu, "printer context menu: %s" % win.last_menu)
        QApplication.activePopupWidget() and QApplication.activePopupWidget().close()
        # Set as default
        win.select("printer:PDF")
        t.ok(win.cmd["set_default"].isVisible(), "Set as default printer offered on PDF")
        win.cmd["set_default"].click()
        t.ok(idle(), "set default done")
        t.eq(cups()["default"], "PDF", "lpoptions -d PDF reached the print service")
        t.ok(win.page.by_id["printer:PDF"].default, "the page shows PDF as default now")
        # Eject
        t.ok(win.select("usb:/devices/pci0000:00/0000:00:02.0/usb1/1-2"), "select the USB stick")
        stick = win.page.by_id["usb:/devices/pci0000:00/0000:00:02.0/usb1/1-2"]
        was, stick.name = stick.name, "Tom & Jerry Stick"      # X3: a name with & is no access key
        g = win.groups["devices"]
        it = [i for i in (g.list.item(n) for n in range(g.list.count())) if i.data(dapp.ROLE) is stick][0]
        win.tile_menu(g.list, g.list.visualItemRect(it).center())
        t.ok("E&ject Tom && Jerry Stick" in win.last_menu, "Eject's menu entry escapes the & of the name: %s"
             % win.last_menu)
        QApplication.activePopupWidget() and QApplication.activePopupWidget().close()
        stick.name = was
        t.ok(win.cmd["eject"].isVisible(), "Eject offered")
        win.cmd["eject"].click()
        t.ok(idle(), "eject done")
        names = [c["call"] for c in calls()]
        t.ok("Unmount" in names and "PowerOff" in names and names.index("Unmount") < names.index("PowerOff"),
             "eject: unmount, then power off (%s)" % names)
        t.ok(any("safe to remove" in m for m, e in told), "the user is told it is safe to remove")
        t.ok("eject" not in win.page.by_id["usb:/devices/pci0000:00/0000:00:02.0/usb1/1-2"].actions,
             "after power-off the disk service no longer offers Eject")
        # Remove a Bluetooth device
        t.ok(win.select("bt:AA:BB:CC:DD:EE:02"), "select BT Headphones")
        win.cmd["remove"].click()
        t.ok(idle(), "remove done")
        t.ok(any("remove this device" in a for a in answers), "asked before removing")
        t.ok(any(c["call"] == "RemoveDevice" and c["device"].endswith("EE_02") for c in calls()), "BlueZ RemoveDevice")
        t.ok("bt:AA:BB:CC:DD:EE:02" not in win.page.by_id, "the tile is gone")
        # queue window
        win.select("printer:Office_Laser")
        q = dialogs.open_queue(win, win.current())
        pump(0.2)
        t.eq(q.table.topLevelItemCount(), 2, "two documents in the queue")
        t.eq([q.table.topLevelItem(i).text(1) for i in range(2)], ["Printing", "Paused"], "printing + paused")
        t.eq(q.table.topLevelItem(0).text(0), "letter.txt", "document names from lpq")
        q.table.topLevelItem(1).setSelected(True)
        t.ok(q.a_release.isEnabled() and not q.a_hold.isEnabled(), "Resume offered for the paused one")
        q.a_release.trigger()
        t.ok(idle(), "resume done")
        t.ok(["lp", "-i", "Office_Laser-13", "-H", "resume"] in cups()["calls"], "lp -H resume")
        q2 = win.dialogs.get(("queue", "printer:Office_Laser"))
        t.ok(q2 is not None and q2.table.topLevelItemCount() == 2, "the queue window reloads")
        q2.table.topLevelItem(0).setSelected(True)
        q2.a_cancel.trigger()
        t.ok(idle(), "cancel done")
        t.ok(["cancel", "Office_Laser-12"] in cups()["calls"], "cancel Office_Laser-12")
        t.eq(q2.table.topLevelItemCount(), 1, "one document left")
        shot("queue-dark.png") if False else q2.grab().save(os.path.join(SHOTS, "queue-dark.png"))
        q2.a_pause.trigger()
        t.ok(idle(), "pause printer done")
        t.ok(["cupsdisable", "Office_Laser"] in cups()["calls"], "cupsdisable")
        t.ok(q2.windowTitle().endswith("Paused"), "title says Paused")
        q2.close()
        # preferences
        pr = dialogs.open_prefs(win, win.page.by_id["printer:Office_Laser"])
        t.ok(until(lambda: pr.ok.isEnabled(), 5), "preferences read")
        c, _was = pr.combos["PageSize"]
        c.setCurrentText("Letter")
        pr.combos["ColorModel"][0].setCurrentText("RGB")
        n_lp = len([x for x in cups()["calls"] if x[:1] == ["lpoptions"]])
        pr.accept()
        t.ok(idle(), "preference saved")
        lp = [x for x in cups()["calls"] if x[:1] == ["lpoptions"]][n_lp:]
        t.ok(["lpoptions", "-p", "Office_Laser", "-o", "PageSize=Letter", "-o", "ColorModel=RGB"] in lp
             and len([x for x in lp if "-o" in x]) == 1,
             "two changed options: ONE lpoptions call with both -o (parallel calls lose one): %s" % lp)
        t.eq(cups()["printers"]["Office_Laser"].get("options"), {"PageSize": "Letter", "ColorModel": "RGB"},
             "both options reached the print service")
        # lpoptions changes never run at the same time (each rewrites the user's whole lpoptions file)
        from nfua_devices import cups as dcups
        real_run, inflight, peak = dcups.run, [0], [0]

        def slow_run(name, *a, **kw):
            if name == "lpoptions" and ("-o" in a or "-d" in a):       # the changes, not the reads
                inflight[0] += 1
                peak[0] = max(peak[0], inflight[0])
                time.sleep(0.3)
                try:
                    return real_run(name, *a, **kw)
                finally:
                    inflight[0] -= 1
            return real_run(name, *a, **kw)
        dcups.run = slow_run
        try:
            win.change("set-option", None, name="Office_Laser", options=["PageSize=A4"])
            win.change("set-default", win.page.by_id["printer:Office_Laser"])
            t.ok(idle(), "two lpoptions changes done")
        finally:
            dcups.run = real_run
        t.eq(peak[0], 1, "two lpoptions changes asked at once run one after the other")
        t.eq((cups()["default"], cups()["printers"]["Office_Laser"]["options"]["PageSize"]), ("Office_Laser", "A4"),
             "both landed")
        win.change("set-default", win.page.by_id["printer:PDF"])
        t.ok(idle(), "PDF default again")
        # X3: an option label from the driver is the combo's buddy: its & is a character
        pr = dialogs.open_prefs(win, win.page.by_id["printer:Office_Laser"])
        t.ok(until(lambda: pr.ok.isEnabled(), 5), "preferences read again")
        pr.got([{"key": "Finish", "label": "Paper & Finish", "choices": ["None"], "current": "None"}], None)
        lab = pr.form.labelForField(pr.combos["Finish"][0])
        t.ok(lab is not None and lab.text() == "Paper && Finish:", "an option label with & is escaped: %r"
             % (lab and lab.text()))
        from PyQt6.QtCore import QCoreApplication, QEvent
        pr.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        t.ok(until(lambda: ("prefs", "printer:Office_Laser") not in win.dialogs, 3), "Printing preferences closed")
        # a dialog closed while its worker runs does not get the late answer (no crash)
        errs, old_hook = [], sys.excepthook
        sys.excepthook = lambda *a: errs.append(a)
        real_options = dcups.options
        dcups.options = lambda name: (time.sleep(0.5), real_options(name))[1]     # a slow print service
        try:
            pr = dialogs.open_prefs(win, win.page.by_id["printer:Office_Laser"])
            gone = []
            pr.destroyed.connect(lambda *_a: gone.append(1))
            pr.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            t.ok(gone and win.jobs.running == 1, "the dialog is gone while its read still runs")
            t.ok(idle(), "its read finished after the dialog was gone")
        finally:
            sys.excepthook = old_hook
            dcups.options = real_options
        t.eq(errs, [], "no error from the late answer of a closed Printing preferences")
        # one-click Add of a printer found on the network
        hall = "found:0000aaaa-0000-0000-0000-000000000001"
        t.ok(win.select(hall), "select Hall Printer under Found on the network")
        t.ok(win.cmd["add_found"].isVisible(), "'Add this printer' offered")
        shot("found-dark.png")
        win.cmd["add_found"].click()
        t.ok(idle(), "added")
        t.ok(any(c[:3] == ["lpadmin", "-p", "Hall_Printer"] and "everywhere" in c and
                 "dnssd://Hall%20Printer._ipps._tcp.local/?uuid=0000aaaa-0000-0000-0000-000000000001" in c
                 for c in cups()["calls"]), "lpadmin -p Hall_Printer -v dnssd://... -m everywhere")
        t.ok("printer:Hall_Printer" in win.page.by_id and hall not in win.page.by_id,
             "Hall Printer moved from Found to Printers")
        t.eq(win.page.by_id["printer:Hall_Printer"].name, "Hall Printer", "shown by its own name (lpadmin -D)")
        t.ok(not win.groups["found"].isVisible(), "the Found group hides when empty")
        t.ok(not any(c["call"] == "EnableUnitFiles" for c in calls()), "printing was on: no systemd call")
        # add a printer (dialog): the USB InkJet through ipp-usb
        ink = "usb:/devices/pci0000:00/0000:00:02.0/usb1/1-8"
        t.ok(win.select(ink), "select the USB InkJet (no queue)")
        ap = win.command("add_printer")
        t.ok(until(lambda: ap.list.count() == 2, 8), "the dialog lists ipp-usb's InkJet + the network search")
        t.ok(ap.list.selectedItems() and "InkJet" in ap.list.selectedItems()[0].text(),
             "the selected USB printer is preselected")
        ap.next_page()
        t.eq(ap.pname.text(), "Print_Co_InkJet_7_USB", "name proposed")
        ap.grab().save(os.path.join(SHOTS, "add-printer-dark.png"))
        ap.next_page()
        t.ok(idle(), "printer added")
        t.ok(any(c[:3] == ["lpadmin", "-p", "Print_Co_InkJet_7_USB"] and "ipp://localhost:60000/ipp/print" in c
                 for c in cups()["calls"]), "lpadmin ... -v ipp://localhost:60000/ipp/print -m everywhere")
        t.ok(ink not in win.page.by_id and win.page.by_id["printer:Print_Co_InkJet_7_USB"].devpath.endswith("/1-8"),
             "the USB tile and its new queue are one tile")
        # test page
        win.select("printer:Office_Laser")
        win.command("test_page")
        t.ok(idle(), "test page sent")
        t.ok(any(c[:4] == ["lp", "-d", "Office_Laser", "-t"] for c in cups()["calls"]), "lp -d Office_Laser -t ...")
        # phones and cameras
        phone = "usb:/devices/pci0000:00/0000:00:02.0/usb1/1-6"
        t.ok(win.select(phone), "select the MTP phone")
        t.ok(win.cmd["import_media"].isVisible() and win.cmd["import_media"].isEnabled(), "Import offered")
        t.ok(win.cmd["open_device"].isVisible(), "Open offered")
        shot("phone-dark.png")
        win.cmd["import_media"].click()
        t.ok(until(lambda: "--device mtp://Phone_Co_Phone_PC0001/" in recorded("import"), 5),
             "nfua-import --device mtp://... started")
        win.cmd["open_device"].click()
        t.ok(until(lambda: "mtp://Phone_Co_Phone_PC0001/" in recorded("explorer"), 5), "the Explorer opens it")
        win.select("usb:/devices/pci0000:00/0000:00:02.0/usb1/1-10")
        t.ok(not win.cmd["import_media"].isVisible() and "Trust" in win.current().status,
             "the AFC phone asks to unlock and tap Trust")
        os.environ["NFUA_DEVICES_IMPORT_CMD"] = "/nonexistent/nfua-import"
        win.select(phone)
        t.ok(win.cmd["import_media"].isVisible() and not win.cmd["import_media"].isEnabled(),
             "Import greyed while the import app is missing")
        t.ok("not installed" in win.cmd["import_media"].toolTip(), "its tip says why")
        os.environ["NFUA_DEVICES_IMPORT_CMD"] = os.path.join(STAND, "import.sh")
        # add a device (Bluetooth)
        ad = dialogs.open_add_device(win)
        t.ok(until(lambda: ad.list.count() >= 1, 8), "searching finds BT Speaker")
        t.ok(any(c["call"] == "StartDiscovery" for c in calls()), "BlueZ StartDiscovery")
        ad.list.item(0).setSelected(True)
        ad.grab().save(os.path.join(SHOTS, "add-device-dark.png"))
        ad.add()
        t.ok(idle(), "pairing done")
        t.ok(any(c["call"] == "Pair" and c["path"].endswith("EE_03") for c in calls()), "BlueZ Pair")
        t.ok(any(c["call"] == "Set" and c["name"] == "Trusted" for c in calls()), "trusted after pairing")
        t.ok("bt:AA:BB:CC:DD:EE:03" in win.page.by_id, "BT Speaker is a tile now")
        # properties + Device Manager hand-over
        tile = win.page.by_id["usb:/devices/pci0000:00/0000:00:02.0/usb1/1-1/1-1.1"]
        pd = dialogs.open_properties(win, tile)
        t.eq(pd.tabs.count(), 2, "General + Hardware")
        t.ok(pd.funcs.topLevelItemCount() >= 2, "Hardware lists the functions")
        pd.tabs.setCurrentIndex(1)
        pd.grab().save(os.path.join(SHOTS, "properties-dark.png"))
        pd.devmgr_btn.click()
        t.ok(until(lambda: os.path.exists(REC), 5), "Device Manager started")
        t.ok(until(lambda: "--device /devices/pci0000:00/0000:00:02.0/usb1/1-1/1-1.1" in open(REC).read(), 3),
             "with --device and the USB path")
        pd.close()
        # troubleshoot
        tr = dialogs.open_troubleshoot(win, win.page.by_id["printer:Office_Laser"])
        bad = [r["check"] for r in tr.results if not r["ok"]]
        t.ok("Printer paused" in bad, "troubleshoot finds the paused printer (%s)" % bad)
        tr.close()
        # light look
        from nfua_common.qt import mode as qmode  # noqa: F401
        app._nfua_devices_follow.set_pin("light")
        pump(0.3)
        win.select("printer:Office_Laser")
        shot("main-light.png")
        t.eq(dapp.MODE["now"], "light", "light look applied")
        t.ok(real_before == (os.path.exists(real_lpoptions) and os.stat(real_lpoptions).st_mtime),
             "the real ~/.cups/lpoptions is unchanged")

    elif MODE == "service-off":
        t.eq(counts["printers"], 2, "only the two USB printers while printing is off")
        t.eq(counts["found"], 2, "printers found on the network show while printing is off")
        b = win.groups["printers"].banner
        t.ok(b.isVisible() and "Printing is off" in b.text.text(), "the banner says 'Printing is off'")
        t.ok(b.button.isVisible() and "Turn on printing" in b.button.text().replace("&", ""),
             "with 'Turn on printing'")
        t.ok(not win.groups["printers"].off_btn.isVisible(), "no 'Turn off printing' while off")
        shot("printing-off-dark.png")
        b.button.click()
        t.ok(idle(), "turned on")
        en = [c for c in calls() if c["call"] == "EnableUnitFiles"]
        t.ok(en and en[0]["files"] == ["cups.socket", "cups.path", "cups-browsed.service"] and not en[0]["runtime"],
             "systemd EnableUnitFiles(cups.socket, cups.path, cups-browsed.service)")
        t.eq([c["unit"] for c in calls() if c["call"] == "StartUnit"], ["cups.socket", "cups.path", "cups-browsed.service"],
             "then StartUnit of each")
        t.eq(win.groups["printers"].count, 4, "the printers show once printing is on")
        t.ok(not b.isVisible() and win.groups["printers"].off_btn.isVisible(), "banner gone, 'Turn off printing' shown")
        t.eq(win.groups["found"].count, 1, "Office Laser has a queue: only Hall Printer is left under Found")
        win.groups["printers"].off_btn.click()
        t.ok(idle(), "turned off")
        t.ok(any("Turn off printing?" in a for a in answers), "asked first")
        t.eq([c["unit"] for c in calls() if c["call"] == "StopUnit"],
             ["cups-browsed.service", "cups.path", "cups.socket", "cups.service"], "StopUnit of every CUPS unit")
        t.ok(any(c["call"] == "DisableUnitFiles" for c in calls()), "DisableUnitFiles")
        t.ok(all(u["file"] == "disabled" and u["active"] == "inactive" for u in cups()["units"].values()),
             "every unit disabled and stopped")
        t.ok(b.isVisible(), "the banner is back")
        # one click Add while printing is off: turns it on, then adds
        t.ok(win.select("found:0000aaaa-0000-0000-0000-000000000001"), "select Hall Printer")
        t.ok("turns printing on" in win.current().status, "its status says Add turns printing on")
        win.cmd["add_found"].click()
        t.ok(idle(), "added")
        t.eq(len([c for c in calls() if c["call"] == "EnableUnitFiles"]), 2, "printing turned on again")
        t.ok(any(c[:3] == ["lpadmin", "-p", "Hall_Printer"] for c in cups()["calls"]), "then lpadmin -p Hall_Printer")
        t.ok("printer:Hall_Printer" in win.page.by_id, "Hall Printer is a printer now")

    elif MODE == "printing-deny":
        b = win.groups["printers"].banner
        b.button.click()
        t.ok(idle(), "answered")
        t.ok(any(e and "Not authorized" in m for m, e in told), "polkit's 'no' is shown: %s" % told)
        t.ok(all(u["file"] == "disabled" for u in cups()["units"].values()), "nothing was enabled")
        t.ok(b.isVisible(), "printing stays off")

    elif MODE == "no-avahi":
        t.eq(counts["found"], 0, "no zero-config service: nothing found")
        t.ok(not win.groups["found"].isVisible(), "the Found group hides")
        ij = win.page.by_id["usb:/devices/pci0000:00/0000:00:02.0/usb1/1-8"]
        t.ok("No print queue" in ij.status and "add_found" not in ij.actions, "the USB InkJet: no print queue")

    elif MODE == "deny":
        win.select("bt:AA:BB:CC:DD:EE:02")
        win.cmd["remove"].click()
        t.ok(idle(), "remove answered")
        t.ok(any(e and "Not authorized" in m for m, e in told), "polkit's 'no' is shown as an error: %s" % told)
        t.ok("bt:AA:BB:CC:DD:EE:02" in win.page.by_id, "the device stays")
        from PyQt6.QtCore import QCoreApplication, QEvent
        # a failed pairing (polkit / BlueZ said no) keeps Add a device open, says so, Next works again
        ad = dialogs.open_add_device(win)
        t.ok(until(lambda: ad.list.count() >= 1, 8), "searching finds BT Speaker")
        ad.list.item(0).setSelected(True)
        n = len(told)
        ad.add()
        t.ok(not ad.next.isEnabled(), "Next is greyed while pairing")
        t.ok(idle(), "pairing answered")
        t.ok(("add_device",) in win.dialogs and ad.isVisible() and ad.result() != QDialog.DialogCode.Accepted,
             "pairing failed: the dialog stays open, not closed as done")
        t.ok("could not be added" in ad.state.text() and ad.next.isEnabled(), "it says so and Next works again: %r"
             % ad.state.text())
        t.ok(any(e for _m, e in told[n:]), "the error is shown: %s" % told[n:])
        t.ok("bt:AA:BB:CC:DD:EE:03" not in win.page.by_id, "nothing was added")
        # closed while pairing: the late answer goes nowhere (no crash)
        errs, old_hook = [], sys.excepthook
        sys.excepthook = lambda *a: errs.append(a)
        try:
            ad.add()
            ad.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            t.ok(idle(), "pairing answered after the dialog was gone")
        finally:
            sys.excepthook = old_hook
        t.eq(errs, [], "no error from the late answer of a closed Add a device")
        # a failed lpadmin keeps Add a printer open on its last page; Add again works
        def set_fail(f):
            st = cups()
            st["fail"] = f
            with open(os.environ["FAKESYS_CUPS_STATE"] + ".tmp", "w") as fh:
                json.dump(st, fh)
            os.replace(os.environ["FAKESYS_CUPS_STATE"] + ".tmp", os.environ["FAKESYS_CUPS_STATE"])
        set_fail({"lpadmin": "Unable to connect to the printer"})
        ap = dialogs.open_add_printer(win)
        ap.show_page(1)
        ap.uri.setText("ipp://192.0.2.10/ipp/print")
        ap.next_page()
        n = len(told)
        ap.next_page()
        t.ok(not ap.next.isEnabled(), "Add is greyed while adding")
        t.ok(idle(), "add answered")
        t.ok(("add_printer",) in win.dialogs and ap.isVisible() and ap.result() != QDialog.DialogCode.Accepted
             and ap.pages.currentIndex() == 2, "adding failed: the dialog stays open on its last page")
        t.ok(any(e and "Unable to connect" in m for m, e in told[n:]), "the error is shown: %s" % told[n:])
        t.ok(ap.next.isEnabled(), "Add works again")
        set_fail({})
        ap.next_page()
        t.ok(idle(), "added the second time")
        t.ok(until(lambda: ("add_printer",) not in win.dialogs, 5), "then the dialog closes as done")
        t.ok(any(x.startswith("printer:Printer_192") for x in win.page.by_id), "the printer is there")

    elif MODE in ("no-adapter", "no-service"):
        t.eq(win.page.bt["state"], MODE, "Bluetooth state %s" % MODE)
        t.ok(not any(x.bus == "bluetooth" for x in win.tiles), "no Bluetooth tiles")
        ad = dialogs.open_add_device(win)
        t.ok(until(lambda: "Bluetooth" in ad.state.text(), 5), "Add a device explains: %s" % ad.state.text())
        want = "no Bluetooth adapter" if MODE == "no-adapter" else "not running"
        t.ok(want in ad.state.text(), "it says '%s'" % want)
        t.ok(not ad.next.isEnabled(), "nothing to add")
        ad.grab().save(os.path.join(SHOTS, "add-device-%s.png" % MODE))
        ad.close()

    elif MODE == "bt-off":
        ad = dialogs.open_add_device(win)
        t.ok(until(lambda: ad.power.isVisible(), 5), "Bluetooth is off: 'Turn on Bluetooth' offered")
        ad.power.click()
        t.ok(idle(), "power on done")
        t.ok(any(c["call"] == "Set" and c["name"] == "Powered" and c["value"] for c in calls()), "Adapter Powered = true")
        t.ok(until(lambda: ad.list.count() >= 1, 8), "then it searches")
        ad.close()



try:
    run()
except Exception:
    import traceback
    traceback.print_exc()
    t.ok(False, "the test ran to its end", traceback.format_exc().strip().splitlines()[-1])
idle()
t.ok(win.jobs.running == 0, "no worker left running")
testing.qt_exit(t)
