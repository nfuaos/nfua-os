"""The window on a private hidden screen (run through nfua_hidden, with xfwm4), fed by the
stand-in machine: tree, keyboard, menus, views, hidden devices, properties dialogs, hot-plug
through a stand-in udev monitor, window-manager checks, and the screenshots in shots/.
Never touches :0: Qt events are sent to the app's own widgets (QTest). Real X key presses
(both keyboard layouts) are in keys_test.py.

Every part is its own section: an exception counts as one failure and the next section still
runs, so every check is reported. Each section opens what it needs and waits until its window
is the active one before it types (the race behind the 2026-11-15 "Alt+D" failure). The locale
is set here (Ukrainian, as the session), not taken from the caller."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
os.environ["LC_ALL"] = os.environ["LANG"] = "uk_UA.UTF-8"     # the session's locale, set here

import fixture   # noqa: E402
import wire   # noqa: E402,F401  (finds the library)

W = os.environ["W"]
ROOT = fixture.build(os.path.join(W, "root"))
EVENTS = os.path.join(W, "udev-events")
open(EVENTS, "w").close()
os.environ["NFUA_DEVMGR_ROOT"] = ROOT
os.environ["NFUA_DEVMGR_MONITOR"] = "tail -n 0 -F %s" % EVENTS
os.environ["NFUA_DEVMGR_DEBOUNCE_MS"] = "150"
os.environ["NFUA_DEVMGR_SERVER"] = os.path.join(W, "devmgr-gui.sock")
# the regional format from a PRIVATE region file (never the user's real one)
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QLocale, Qt, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication, QStyle   # noqa: E402

from nfua_common import testing   # noqa: E402
from nfua_common.testing import wmcheck   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import hw   # noqa: E402
from nfua_common.qt import accesskeys   # noqa: E402

t = Checks("gui")
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
U = QStyle.StyleHint.SH_UnderlineShortcut


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


def activate(w):
    """Bring w to the front and wait until it really is the active window."""
    w.raise_()
    w.activateWindow()
    return until(lambda: QApplication.activeWindow() is w, 4)


def tabs_of(dlg):
    return [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]


def close_dialogs():
    for dlg in list(win.dialogs.values()):
        dlg.close()
    until(lambda: not win.dialogs, 2)
    while QApplication.activePopupWidget() is not None:
        QApplication.activePopupWidget().close()
        spin(30)
    accesskeys.set_shown(False)


def open_dev(name):
    """The Properties dialog of a device, open and active."""
    close_dialogs()
    r = app.find_and_open(win, name)
    if not r.startswith("OK"):
        raise AssertionError("cannot open %r: %s" % (name, r))
    until(lambda: len(win.dialogs) == 1, 3)
    dlg = list(win.dialogs.values())[0]
    t.ok(activate(dlg), "the %s dialog is active" % name)
    return dlg


def iter_items():
    out = []

    def walk(it):
        out.append(it)
        for i in range(it.childCount()):
            walk(it.child(i))
    walk(win.tree.topLevelItem(0))
    return out


def names():
    return [it.text(0) for it in iter_items()]


qa, win = app.build()
win.load_now()
win.show()
win.start_monitor()


def s_start():
    t.eq(win.look.s, 2.0, "scale factor 2 taken from the session (Qt scaling off)")
    t.ok(until(lambda: win.isVisible() and win.monitor is not None), "window up, monitor started")
    t.ok(activate(win), "the window is active")
    t.eq(win.windowTitle(), "Device Manager", "title")
    t.eq([m.title() for m in (a.menu() for a in win.menuBar().actions())],
         ["&File", "&Action", "&View", "&Help"], "menu bar File / Action / View / Help")
    root = win.tree.topLevelItem(0)
    t.eq(root.text(0), "test-pc", "root is the computer name")
    cats = [root.child(i).text(0) for i in range(root.childCount())]
    t.eq(cats, sorted(cats, key=str.lower), "categories in alphabetical order")
    t.eq(len(cats), 20, "20 categories shown")
    t.ok("Batteries" not in cats and "Bluetooth" not in cats, "empty categories hidden")
    other = win.find_item(lambda it: it.text(0) == "Other devices")
    t.ok(other.isExpanded(), "Other devices opened at start (it has problems)")
    t.ok(other.child(0).toolTip(0).endswith("(Code 28)"), "problem device carries the problem text")
    t.ok(not win.find_item(lambda it: it.text(0) == "Display adapters").isExpanded(), "other categories start closed")
    t.ok(not win.actions["update"].isEnabled() and not win.actions["disable"].isEnabled()
         and not win.actions["uninstall"].isEnabled(), "Update / Disable / Uninstall greyed out")
    t.ok(not win.actions["properties"].isEnabled(), "Properties greyed with the root selected")
    t.ok(not win.device_tb[0].isVisible() and not win.toolbar.widgetForAction(win.device_tb[0]).isVisible(),
         "device buttons hidden with no device selected")
    t.eq(os.environ.get("LC_ALL"), "uk_UA.UTF-8", "the test runs under the Ukrainian locale")
    t.eq(QLocale().name(), "uk_UA", "the window leaves Qt's locale alone (no setDefault)")


def s_underlines():
    """Access-key underlines: hidden until Alt; the keys always work."""
    close_dialogs()
    mb = win.menuBar()
    t.ok(activate(win), "window active before the Alt checks")
    win.tree.setFocus()
    t.eq(qa.style().styleHint(U, None, mb), 0, "no access-key underlines at rest")
    plain = mb.grab().toImage()
    QTest.keyPress(win.tree, Qt.Key.Key_Alt)
    spin(50)
    t.eq(qa.style().styleHint(U, None, mb), 1, "Alt held: underlines shown")
    t.ok(plain != mb.grab().toImage(), "the menu bar looks different with Alt held (underlines drawn)")
    QTest.keyRelease(win.tree, Qt.Key.Key_Alt)
    spin(100)
    if accesskeys.keyboard_menus_active():
        QTest.keyClick(qa.focusWidget() or win.tree, Qt.Key.Key_Escape)
        spin(100)
    t.ok(not accesskeys.shown() and mb.grab().toImage() == plain, "Alt released (no menu): underlines gone again")
    QTest.keyPress(win.tree, Qt.Key.Key_Alt)
    QTest.keyClick(win.tree, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
    t.ok(until(lambda: qa.activePopupWidget() is not None, 2), "Alt+A opens a menu")
    pop = qa.activePopupWidget()
    t.eq(pop.title() if pop else None, "&Action", "... the Action menu")
    QTest.keyRelease(pop or win.tree, Qt.Key.Key_Alt)
    spin(100)
    t.ok(accesskeys.shown(), "menu opened by keyboard: underlines stay while it is open")
    if pop is not None:
        QTest.keyClick(pop, Qt.Key.Key_Escape)
        spin(100)
        t.ok(accesskeys.shown() and mb.activeAction() is not None,
             "Esc in the menu: back to the highlighted menu bar, underlines still shown")
        QTest.keyClick(qa.focusWidget() or mb, Qt.Key.Key_Escape)
        spin(100)
    t.ok(qa.activePopupWidget() is None and not accesskeys.shown(), "menu closed: underlines gone",
         "popup=%r menubar active=%r" % (qa.activePopupWidget(), mb.activeAction() and mb.activeAction().text()))
    QTest.keyPress(win.tree, Qt.Key.Key_Alt)
    spin(30)
    QTest.mouseClick(win.tree.viewport(), Qt.MouseButton.LeftButton)
    spin(50)
    t.ok(not accesskeys.shown(), "a click ends the underlines")
    QTest.keyRelease(win.tree, Qt.Key.Key_Alt)
    spin(50)
    accesskeys.set_shown(False)


def s_keyboard():
    close_dialogs()
    t.ok(activate(win), "window active before typing")
    root = win.tree.topLevelItem(0)
    win.tree.setFocus()
    win.tree.setCurrentItem(root)
    QTest.keyClick(win.tree, Qt.Key.Key_Down)
    t.eq(win.tree.currentItem().text(0), "Audio inputs and outputs", "Down: first category")
    QTest.keyClick(win.tree, Qt.Key.Key_Plus)
    t.ok(win.tree.currentItem().isExpanded(), "+ opens a category")
    QTest.keyClick(win.tree, Qt.Key.Key_Minus)
    t.ok(not win.tree.currentItem().isExpanded(), "- closes it")
    QTest.keyClicks(win.tree, "Disp")
    t.eq(win.tree.currentItem().text(0), "Display adapters", "type-ahead finds Display adapters")
    QTest.keyClick(win.tree, Qt.Key.Key_Right)
    t.ok(win.tree.currentItem().isExpanded(), "Right opens it")
    QTest.keyClick(win.tree, Qt.Key.Key_Down)
    t.eq(win.tree.currentItem().text(0), "TestVendor Test Graphics 9000", "Down: the GPU")
    spin(50)
    t.ok(win.actions["properties"].isEnabled(), "Properties enabled on a device")
    t.ok(win.device_tb[0].isVisible() and not win.device_tb[0].isEnabled(),
         "device buttons shown (greyed) with a device selected")
    m = win.fill_action_menu(app.QMenu())
    items = [(a.text(), a.isEnabled()) for a in m.actions() if not a.isSeparator()]
    t.eq(items, [("&Update driver", False), ("&Disable device", False), ("U&ninstall device", False),
                 ("&Scan for hardware changes", True), ("P&roperties", True)], "context menu of a device")
    t.eq(m.defaultAction().text(), "P&roperties", "Properties is the default (bold) item")
    QTest.keyClick(win.tree, Qt.Key.Key_Return)
    t.ok(until(lambda: len(win.dialogs) == 1), "Enter opens the Properties dialog")
    close_dialogs()


def s_gpu_dialog():
    dlg = open_dev("TestVendor Test Graphics 9000")
    t.eq(dlg.windowTitle(), "TestVendor Test Graphics 9000 Properties", "dialog title")
    t.eq(tabs_of(dlg)[:3], ["General", "Driver", "Details"], "tabs General / Driver / Details")
    t.ok("Resources" in tabs_of(dlg), "Resources tab for a PCI device")
    t.ok(until(lambda: "Events" in tabs_of(dlg), 4), "Events tab appears (kernel log lines exist)")
    t.eq(dlg.events.topLevelItemCount(), 2, "two events, newest first")
    t.eq(dlg.events.topLevelItem(0).text(1), "testgpu 0000:01:00.0: enabling device", "event text")
    t.eq(dlg.general_values, {"Device type": "Display adapters", "Manufacturer": "TestVendor Corporation",
                              "Location": "PCI bus 1, device 0, function 0"}, "General tab values")
    t.eq(dlg.status_box.toPlainText(), "This device is working properly.", "device status")
    t.eq(dlg.driver_values["Driver Provider"], "Test Graphics Inc.", "Driver provider")
    t.eq(dlg.driver_values["Driver Version"], "9.8.7", "Driver version")
    t.eq(dlg.driver_values["Driver Date"], "01/02/2025", "Driver date (region pinned to en_US)")
    t.eq(dlg.driver_values["Digital Signer"], "Test Signing Key", "Digital signer")
    t.eq({k: b.isEnabled() for k, b in dlg.driver_buttons.items()},
         {"Driver Details": True, "Update Driver": False, "Roll Back Driver": False,
          "Disable Device": False, "Uninstall Device": False}, "only Driver Details is enabled")
    dlg.tabs.setCurrentIndex(1)
    spin(50)
    b = dlg.driver_buttons["Driver Details"]
    t.eq(b.text(), "Driver &Details", "Driver Details has its access key")
    b0 = b.grab().toImage()
    accesskeys.set_shown(True)
    spin(30)
    b1 = b.grab().toImage()
    accesskeys.set_shown(False)
    spin(30)
    t.ok(b0 != b1 and b.grab().toImage() == b0, "dialog button: underline only while Alt is used")
    t.ok(activate(dlg), "dialog active before Alt+D")
    QTest.keyClick(qa.focusWidget() or dlg, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
    t.ok(until(lambda: getattr(dlg, "driver_details", None) is not None and dlg.driver_details.isVisible(), 3),
         "Alt+D works with the underline hidden")
    dd = getattr(dlg, "driver_details", None)
    if dd is None:
        dlg.driver_buttons["Driver Details"].click()
        spin(50)
        dd = dlg.driver_details
    t.eq([dd.files.item(i).text() for i in range(dd.files.count())],
         ["/lib/modules/6.99.0-test/updates/testgpu.ko", "/lib/modules/6.99.0-test/updates/testcore.ko"],
         "Driver File Details lists the module files")
    t.eq(dd.labels["Description"].text(), "Test GPU driver", "file description")
    dd.accept()
    spin(50)
    dlg.tabs.setCurrentIndex(2)
    t.ok(dlg.select_property("Hardware Ids"), "Details: choose Hardware Ids")
    t.eq(dlg.values.item(0).text(), "PCI\\VEN_ABCD&DEV_0001&SUBSYS_ABCD1234&REV_A1", "Details value")
    dlg.values.setFocus()
    dlg.values.setCurrentRow(0)
    QGuiApplication.clipboard().clear()
    QTest.keyClick(dlg.values, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    spin(50)
    t.eq(QGuiApplication.clipboard().text(), "PCI\\VEN_ABCD&DEV_0001&SUBSYS_ABCD1234&REV_A1", "Ctrl+C copies the value")
    dlg.select_property("Driver")
    t.eq(dlg.values.item(0).text(), "testgpu", "Details: Driver")
    res = dlg.resources
    t.eq([res.topLevelItem(i).text(0) for i in range(res.topLevelItemCount())],
         ["Memory Range", "Memory Range", "I/O Range", "IRQ"], "Resources tab rows")
    dlg.tabs.setCurrentIndex(0)
    spin(100)
    dlg.grab().save(os.path.join(SHOTS, "devmgr-properties.png"))
    win.open_properties(dlg.dev.id)
    t.eq(len(win.dialogs), 1, "a second open raises the same dialog")
    dlg.close()
    t.ok(until(lambda: not win.dialogs), "closing the dialog forgets it")


def s_other_dialogs():
    dlg = open_dev("Mystery Gadget")
    t.ok(dlg.status_box.toPlainText().startswith(hw.PROBLEM_TEXT[28]), "status shows Code 28")
    t.eq(win.selected_device().name, "Nobody Mystery Gadget", "and the tree selects it")
    close_dialogs()
    r = app.find_and_open(win, "/sys/devices/pci0000:00/0000:00:05.0")
    t.ok(r.startswith("OK Realtek"), "--device by sysfs path", r)
    until(lambda: len(win.dialogs) == 1, 3)
    dlg = list(win.dialogs.values())[0]
    t.ok(until(lambda: "Events" in tabs_of(dlg), 3), "network Events tab")
    dlg = open_dev("TESTDISK 500GB")
    dlg.select_property("Capacity")
    t.eq(dlg.values.item(0).text(), "500.1 GB (500,107,862,016 bytes)", "Details: capacity in the English format")
    close_dialogs()
    t.ok(app.find_and_open(win, "no such device anywhere").startswith("ERR"), "unknown device: an error answer")


def s_region():
    """Settings > Region changes while the window is open: the texts follow after a re-read."""
    from nfua_common import fmt
    t.eq(fmt.region()["file"], REGION, "the private region file is in use")
    close_dialogs()
    n = win.region_changes
    with open(REGION, "w") as f:
        json.dump({"numbers": "uk_UA", "dates": "uk_UA"}, f)
    t.ok(until(lambda: win.region_changes > n, 5), "the window notices the region change")
    t.ok(until(lambda: dict(hw.details(win.scan, win.scan.find("TESTDISK 500GB"))).get("Capacity", [""])[0]
               .startswith("500,1 GB"), 5), "re-read with the new format")
    dlg = open_dev("TESTDISK 500GB")
    dlg.select_property("Capacity")
    t.eq(dlg.values.item(0).text(), "500,1 GB (500\xa0107\xa0862\xa0016 bytes)", "Details: capacity in uk_UA form")
    dlg = open_dev("TestVendor Test Graphics 9000")
    t.eq(dlg.driver_values["Driver Date"], "02.01.2025", "Driver date in uk_UA form")
    t.ok(until(lambda: "Events" in tabs_of(dlg), 4), "Events tab (uk_UA)")
    t.ok(dlg.events.topLevelItem(0).text(0).startswith("15.11.2026 "), "event time in uk_UA form",
         dlg.events.topLevelItem(0).text(0))
    t.eq(win.status()["region"], {"numbers": "uk_UA", "dates": "uk_UA"}, "--status shows the region in force")
    close_dialogs()
    n = win.region_changes
    with open(REGION, "w") as f:
        json.dump({"numbers": "en_US", "dates": "en_US"}, f)
    t.ok(until(lambda: win.region_changes > n, 5), "and back to en_US")
    t.ok(until(lambda: dict(hw.details(win.scan, win.scan.find("TESTDISK 500GB"))).get("Capacity", [""])[0]
               .startswith("500.1 GB"), 5), "texts back in en_US form")
    from nfua_common import paths as npaths
    rh = os.environ.get("REAL_HOME", "/nonexistent")
    real = npaths.shell_file("region.json", environ={"HOME": rh, "XDG_CONFIG_HOME": os.path.join(rh, ".config")})
    t.ok(REGION != real and not REGION.startswith(os.environ.get("REAL_HOME", "/nonexistent") + "/.config"),
         "the real region file was never used")


def s_shot_by_type():
    close_dialogs()
    root = win.tree.topLevelItem(0)
    for i in range(root.childCount()):
        root.child(i).setExpanded(True)
    win.tree.setCurrentItem(root)
    win.resize(win.look.px(640), win.look.px(820))
    spin(200)
    t.ok(win.grab().save(os.path.join(SHOTS, "devmgr-by-type.png")), "screenshot by type saved")


def s_views():
    win.set_view("connection")
    spin(50)
    gpu = win.find_item(lambda it: it.text(0) == "TestVendor Test Graphics 9000")
    t.ok(gpu is not None and gpu.parent().text(0) == "AMD Test GPP Bridge", "by connection: GPU under its bridge")
    t.eq(win.tree.topLevelItem(0).child(0).text(0), "ACPI x64-based PC", "by connection: the computer under the name")
    mon = win.find_item(lambda it: it.text(0) == "Goldstar TESTMON")
    t.ok(mon is not None and mon.parent() is gpu, "by connection: monitor under the GPU")
    kb = win.find_item(lambda it: it.text(0) == "Acme Combo Receiver Keyboard")
    chain = []
    p = kb.parent() if kb else None
    while p is not None:
        chain.append(p.text(0))
        p = p.parent()
    t.eq(chain[:4], ["Acme Combo Receiver (USB Input Device)", "USB Composite Device", "Generic USB Hub",
                     "USB Root Hub"], "by connection: hub chain")
    win.tree.expandAll()
    spin(100)
    win.grab().save(os.path.join(SHOTS, "devmgr-by-connection.png"))
    win.set_view("resources")
    spin(50)
    rr = win.tree.topLevelItem(0)
    t.eq([rr.child(i).text(0) for i in range(rr.childCount())],
         ["Input/output (IO)", "Interrupt request (IRQ)", "Memory"], "resources by type")
    irq = [rr.child(i) for i in range(rr.childCount()) if "IRQ" in rr.child(i).text(0)][0]
    t.ok(irq.child(0).text(0).startswith("(PCI) 0x00000028 (40)"), "IRQ entry", irq.child(0).text(0))
    win.set_view("type")
    t.eq(json.load(open(app.state_file())).get("view"), "type", "view saved")


def s_hidden():
    t.ok("ACPI device XYZ0001" not in names(), "hidden device not shown")
    win.actions["hidden"].trigger()
    spin(50)
    t.ok("ACPI device XYZ0001" in names() and "Loopback adapter (lo)" in names(), "Show hidden devices")
    t.ok(json.load(open(app.state_file())).get("show_hidden") is True, "show hidden saved")
    win.actions["hidden"].trigger()
    spin(50)
    t.ok("ACPI device XYZ0001" not in names(), "and hidden again")


def s_scan():
    t.ok(activate(win), "window active before F5")
    win.tree.setFocus()
    n = win.scans
    QTest.keyClick(win.tree, Qt.Key.Key_F5)
    t.ok(until(lambda: win.scans == n + 1), "F5 scans again")
    win.actions["scan"].trigger()
    t.ok(until(lambda: win.scans == n + 2), "Scan for hardware changes scans again")


def s_hotplug():
    usb = lambda: names().count("USB Mass Storage Device")   # noqa: E731
    t.eq(usb(), 1, "one mass storage device before")
    win.find_item(lambda it: it.text(0) == "Universal Serial Bus controllers").setExpanded(True)
    n = win.scans
    with open(EVENTS, "a") as f:
        f.write("UDEV  [100.1] change   /devices/virtual/misc/foo (misc)\n")
    spin(800)
    t.eq(win.scans, n, "an unrelated change event does not scan")
    fixture.plug(ROOT)
    with open(EVENTS, "a") as f:
        f.write("UDEV  [101.2] add      %s (usb)\nUDEV  [101.3] add      %s/1-3:1.0 (usb)\n"
                % (fixture.STICK, fixture.STICK))
    t.ok(until(lambda: usb() == 2, 6), "plugging a USB stick shows it by itself")
    t.ok(win.find_item(lambda it: it.text(0) == "Universal Serial Bus controllers").isExpanded(),
         "the open category stays open")
    fixture.unplug(ROOT)
    with open(EVENTS, "a") as f:
        f.write("UDEV  [102.0] remove   %s (usb)\n" % fixture.STICK)
    t.ok(until(lambda: usb() == 1, 6), "unplugging removes it by itself")
    t.ok(win.monitor_events >= 3, "monitor saw the events (%d)" % win.monitor_events)


def s_about():
    ab = win.about()
    spin(50)
    txt = " ".join(w.text() for w in ab.findChildren(app.QLabel))
    t.ok(ab.isVisible(), "About is shown")
    # H-40: Enable / Disable device exists (root helper, 2026-11-16) and drivers / firmware change
    # through App Installer / fwupd: the box no longer claims read-only or "never disabled"
    t.ok("read-only" not in txt and "never" not in txt, "About no longer claims read-only", txt)
    t.ok("Enable and Disable device" in txt and "drivers and firmware" in txt and "ask first" in txt,
         "About names what may change, with a warning first", txt)
    t.ok(ab.objectName() == "nfuaAboutDialog" and "Keyboard Shortcuts" in txt and "F5" in txt,
         "About uses shared AboutDialog with shortcuts", txt)
    ab.accept()


def s_wm():
    close_dialogs()
    win.tree.setCurrentItem(win.tree.topLevelItem(0))
    wmcheck.maximize_restore(t, win, tracker=win.track)
    wmcheck.raise_from_behind(t, win)

    def make():
        _qa, w2 = app.build()
        return w2
    wmcheck.save_restore(t, win, make, tracker=win.track)


def s_close():
    win.close()
    spin(100)
    t.ok(win.monitor is None, "the monitor process ends with the window")
    t.ok("geometry" in json.load(open(app.state_file())), "window place saved")


for fn in (s_start, s_underlines, s_keyboard, s_gpu_dialog, s_other_dialogs, s_region, s_shot_by_type, s_views,
           s_hidden, s_scan, s_hotplug, s_about, s_wm, s_close):
    t.section(fn, "section %s ran to the end" % fn.__name__[2:])
testing.qt_exit(t)
