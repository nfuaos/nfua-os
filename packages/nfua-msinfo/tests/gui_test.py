"""The window on a private hidden screen (run through nfua_hidden), fed by the stand-in machine.

    gui_test.py dark|light    the whole window in that look (pinned), screenshots at 200 %
    gui_test.py live          the mode from a PRIVATE theme file, changed while the window is open
Never touches :0 or the real theme file."""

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
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"

import fixture   # noqa: E402

W = os.environ["W"]
ROOT = fixture.build(os.path.join(W, "root-" + PASS))
os.environ["NFUA_MSINFO_ROOT"] = ROOT
os.environ["NFUA_MSINFO_ENV_FILE"] = os.path.join(ROOT, "env.txt")
THEME = os.path.join(W, "theme-%s.json" % PASS)
if PASS == "live":
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME
else:
    os.environ["NFUA_SHELL_THEME"] = PASS

from nfua_common import scale, testing, theme   # noqa: E402
scale.qt_scaling_off("nfua-msinfo")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import info   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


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


def rows():
    tb = win.table
    return [tuple(tb.topLevelItem(i).text(c) for c in range(tb.columnCount())) for i in range(tb.topLevelItemCount())]


def value(item):
    for r in rows():
        if r[0] == item:
            return r[1]
    return None


def shot(name):
    spin(150)
    p = os.path.join(SHOTS, "msinfo-%s-%s.png" % (app.MODE["now"], name))
    t.ok(win.grab().save(p), "screenshot %s saved" % os.path.basename(p))


qa, win = app.build(scale_factor=2)
win.show()
t.ok(until(lambda: win.isVisible()), "window up")
win.resize(win.look.px(900), win.look.px(600))


def check_colours(mode):
    c = app.C
    t.eq(app.MODE["now"], mode, "look in force: %s" % mode)
    t.eq(win.status()["theme"], mode, "--status theme %s" % mode)
    for fg, bg, what in (("table_text", "table", "table text"), ("text", "window", "menu text"),
                         ("text", "find_bar", "find bar text"), ("field_text", "field", "find box"),
                         ("text_dim", "table", "column headers")):
        r = theme.contrast(c[fg], c[bg])
        t.ok(r >= 4.5, "%s: %s contrast %.1f >= 4.5" % (mode, what, r))
    if mode == "light":
        t.ok(theme.contrast(c["row_sel_text"], c["row_sel"]) >= 4.5, "light: selected row contrast")
    img = win.grab().toImage()
    pt = win.table.mapTo(win, win.table.rect().bottomRight())
    t.eq(img.pixelColor(pt.x() - win.look.px(20), pt.y() - win.look.px(8)).name(), c["table"],
         "%s: the table is painted in its colour" % mode)
    y = win.menuBar().height() // 2
    t.ok(len({img.pixel(x, y) for x in range(0, win.look.px(200))}) > 1, "%s: the menu bar is not one flat colour" % mode)


def s_layout():
    top = [win.cats.topLevelItem(i).text(0) for i in range(win.cats.topLevelItemCount())]
    t.eq(top, ["System Summary"], "one root: System Summary")
    root = win.cats.topLevelItem(0)
    t.eq([root.child(i).text(0) for i in range(root.childCount())],
         ["Hardware Resources", "Components", "Software Environment"], "the three branches")
    hr = root.child(0)
    t.eq([hr.child(i).text(0) for i in range(hr.childCount())],
         ["Conflicts/Sharing", "DMA", "Forced Hardware", "I/O", "IRQs", "Memory"], "Hardware Resources pages")
    comp = [root.child(1).child(i).text(0) for i in range(root.child(1).childCount())]
    t.eq(comp, ["Multimedia", "Display", "Infrared", "Input", "Network", "Ports", "Storage", "Printing",
                "Problem Devices", "USB"], "Components pages")
    sw = [root.child(2).child(i).text(0) for i in range(root.child(2).childCount())]
    t.ok("Environment Variables" in sw and "Error Reporting" in sw and len(sw) == 10, "Software Environment pages")
    t.eq([a.text() for a in win.menuBar().actions()], ["&File", "&Edit", "&View", "&Help"], "menus File Edit View Help")
    t.eq(win.find_edit.isVisible(), True, "the Find bar is shown")
    t.eq((win.only_selected.text(), win.only_names.text()),
         ("&Search selected category only", "Search category names o&nly"), "the two Find options")
    t.eq(win.current_path(), ("System Summary",), "starts at System Summary")
    t.eq([win.table.headerItem().text(i) for i in range(2)], ["Item", "Value"], "Item / Value columns")


def s_summary():
    win.show_page(("System Summary",))
    t.eq(value("OS Name"), "Testix 1.0 LTS", "OS Name")
    t.eq(value("System Name"), "test-pc", "System Name")
    t.eq(value("Processor"), "Test CPU 3000 4-Core Processor, 4000 Mhz, 3 Core(s), 3 Logical Processor(s)", "Processor")
    t.eq(value("BIOS Mode"), "UEFI", "BIOS Mode")
    t.eq(value("Secure Boot State"), "Off", "Secure Boot State")
    t.eq(value("Installed Physical Memory (RAM)"), "64 GB", "installed RAM")
    t.eq(value("Desktop"), "Xfce 4.20 on X11", "desktop")
    t.ok("mitigations=off" in value("Kernel Command Line"), "kernel command line")
    t.eq(value("System SKU"), "Not Available", "placeholder DMI text shown as Not Available")
    check_colours(app.MODE["now"])
    shot("summary")


def s_components():
    win.show_page(("System Summary", "Components", "Display"))
    t.eq(value("Name"), "TestVendor Test Graphics 9000", "Display: the GPU")
    t.eq(value("Resolution (HDMI-0)"), "3840 x 2160, 160.00 Hz", "Display: resolution and refresh from xrandr")
    shot("display")
    win.show_page(("System Summary", "Components", "Problem Devices"))
    names = [r[0] for r in rows()]
    t.ok("Nobody Mystery Gadget" in names and all("Code" in r[2] for r in rows()), "Problem Devices with codes")
    win.show_page(("System Summary", "Hardware Resources", "Memory"))
    t.ok(all(r[0] == info.NEEDS_ROOT for r in rows()) and rows(), "Memory: zero addresses explained, not shown")
    win.show_page(("System Summary", "Hardware Resources", "Conflicts/Sharing"))
    t.eq(rows(), [("IRQ 27", "PME | aerdrv")], "shared IRQ line")


def s_software():
    win.show_page(("System Summary", "Software Environment", "Environment Variables"))
    env = dict((r[0], r[1]) for r in rows())
    for k in ("GITHUB_TOKEN", "MY_PASSWORD", "SOME_API_KEY", "PLAIN_LONG", "HINT"):
        t.eq(env.get(k), info.HIDDEN, "secret-looking %s hidden" % k)
    t.eq(env.get("EDITOR"), "notepad", "a plain value is shown")
    t.ok("supersecret" not in json.dumps(rows()) and "hunter2" not in json.dumps(rows()), "no secret text in the table")
    win.show_page(("System Summary", "Software Environment", "Startup Programs"))
    progs = [r[0] for r in rows()]
    t.ok("Tray Helper" in progs and "Clipboard history" in progs and "KDE Thing" not in progs
         and "nfua-search.service" in progs, "startup programs (Xfce only, + user units)")
    win.show_page(("System Summary", "Software Environment", "Running Tasks"))
    t.ok(any(r[0] == "testapp" and r[2] == "4242" for r in rows()), "running tasks")
    win.show_modules("4242")
    t.eq(win.current_path()[-1], "Loaded Modules", "Show loaded modules switches page")
    t.eq([r[0] for r in rows()], ["libtest.so.1", "libc.so.6"], "loaded modules of the task, once each")
    win.show_page(("System Summary", "Software Environment", "Services"))
    t.ok(("Regular background program processing daemon", "cron.service", "Running", "Active", "Enabled", "System") in rows(),
         "services with state and start mode")
    win.show_page(("System Summary", "Software Environment", "Error Reporting"))
    t.ok(rows() and "crashy" in rows()[0][2], "crash list")


def s_find():
    win.close_find()
    win.only_selected.setChecked(False)
    win.only_names.setChecked(False)
    win.show_page(("System Summary",))
    win.find_edit.setText("aerdrv")
    hit = win.find_next()
    t.eq(hit and hit[0][-1], "Conflicts/Sharing", "Find: first hit in tree order (Conflicts/Sharing)")
    t.eq(win.table.currentItem().text(1), "PME | aerdrv", "the matching row is selected")
    t.eq(win.find_btn.text(), "&Find Next", "button turns into Find Next")
    hit = win.find_next()
    t.eq(hit and hit[0][-1], "IRQs", "Find Next goes on to IRQs")
    t.eq(win.table.currentItem().text(1), "aerdrv", "... and selects that row")
    shot("find")
    win.only_names.setChecked(True)
    win.find_edit.setText("display")
    hit = win.find_next()
    t.eq(hit, (("System Summary", "Components", "Display"), None), "category names only: the Display page")
    t.eq(win.find_next(), None, "category names only: no row matches")
    win.only_names.setChecked(False)
    win.show_page(("System Summary", "Components"))
    win.only_selected.setChecked(True)
    win.find_edit.setText("aerdrv")
    t.eq(win.find_next(), None, "selected category only: IRQs is outside Components")
    win.only_selected.setChecked(False)
    win.close_find()
    t.eq(win.find_edit.text(), "", "Close Find clears the box")


def s_find_keys():
    """Wave B2: Close Find hides the bar (it stayed), Edit > Find / Ctrl+F brings it back; Ctrl+C / Ctrl+A
    (and Edit > Copy / Select All) in the Find box act on the box, not on the table behind it."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    win.show_page(("System Summary",))
    win.activateWindow()
    win.open_find()
    spin(50)
    t.ok(win.findbar.isVisible() and win.find_edit.hasFocus(), "Find: the bar is shown, the box has the focus")
    win.close_find()
    spin(50)
    t.ok(not win.findbar.isVisible(), "Close Find hides the Find bar")
    t.ok(win.table.hasFocus(), "... and the focus goes back to the table")
    win.actions["find"].trigger()
    spin(50)
    t.ok(win.findbar.isVisible() and win.find_edit.hasFocus(), "Edit > Find brings the bar back")
    QTest.keyClick(win.find_edit, Qt.Key.Key_Escape)
    spin(50)
    t.ok(not win.findbar.isVisible(), "Esc in the Find box closes it like Close Find")
    win.open_find()
    win.table.clearSelection()
    win.find_edit.setText("Processor")
    win.find_edit.deselect()
    QApplication.clipboard().setText("before")
    QTest.keyClick(win.find_edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    spin(30)
    t.eq(win.find_edit.selectedText(), "Processor", "Ctrl+A in the Find box selects its text")
    t.eq(len(win.table.selectedItems()), 0, "... not the table rows")
    QTest.keyClick(win.find_edit, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    spin(30)
    t.eq(QApplication.clipboard().text(), "Processor", "Ctrl+C in the Find box copies its text")
    win.find_edit.deselect()
    QApplication.clipboard().setText("before")
    win.actions["selectall"].trigger()
    spin(30)
    t.eq((win.find_edit.selectedText(), len(win.table.selectedItems())), ("Processor", 0),
         "Edit > Select All with the focus in the Find box: the box")
    win.actions["copy"].trigger()
    spin(30)
    t.eq(QApplication.clipboard().text(), "Processor", "Edit > Copy with the focus in the Find box: the box")
    win.table.setFocus()
    spin(30)
    win.actions["selectall"].trigger()
    t.ok(len(win.table.selectedItems()) > 3, "Edit > Select All with the focus on the table: the rows")
    t.ok(win.copy().startswith("OS Name"), "Edit > Copy with the focus on the table: the rows")
    win.find_edit.setText("R&D lab")
    win.find_next()
    t.ok('"R&&D lab"' in win.note.text(), "a searched text with & is doubled in the note label", win.note.text())
    win.close_find()
    win.open_find()
    win.table.setFocus()


def s_edit_export():
    win.show_page(("System Summary",))
    win.select_all()
    text = win.copy()
    t.ok(text.startswith("OS Name\tTestix 1.0 LTS"), "Copy: tab-separated rows")
    t.eq(QApplication.clipboard().text(), text, "Copy: on the clipboard")
    fn = win.export(os.path.join(W, "export-%s.txt" % PASS), ("System Summary", "Software Environment"))
    body = open(fn).read()
    t.ok("[Environment Variables]" in body and "[System Summary]" not in body, "Export: the selected category only")
    t.ok("hunter2" not in body and "ghp_" not in body, "Export: no secrets")
    n = win.cache.copy()
    win.refresh()
    t.ok(len(win.cache) <= 1 and n, "Refresh drops the read data")
    seen_about = []

    def check_about():
        w = QApplication.activeModalWidget()
        if w is not None and w.objectName() == "nfuaAboutDialog" and w.isVisible():
            seen_about.append((w.windowTitle(), len(w.shortcuts_list)))
            w.accept()
            return
        QTimer.singleShot(40, check_about)

    QTimer.singleShot(40, check_about)
    win.about()
    t.ok(seen_about and seen_about[-1][0] == "About System Information" and seen_about[-1][1] == 5,
         "About dialog shows title and shortcuts", seen_about)


def s_live():
    win.show_page(("System Summary", "Components", "Display"))
    sel_before = win.current_path()
    open_before = [p for p, it in win.items_by_path.items() if it.isExpanded()]
    for m in ("light", "dark", "light"):
        with open(THEME, "w") as f:
            json.dump({"apps": m, "shell": "dark"}, f)
        t.ok(until(lambda: app.MODE["now"] == m, 5), "file -> %s: the open window follows" % m)
        check_colours(m)
        t.eq(win.current_path(), sel_before, "file -> %s: category kept" % m)
        t.eq([p for p, it in win.items_by_path.items() if it.isExpanded()], open_before, "file -> %s: tree kept" % m)
        t.ok(("branch-closed-%s.png" % m) in qa.styleSheet(), "file -> %s: chevrons of this mode" % m)


if PASS == "live":
    t.section(s_live, "section live ran to the end")
else:
    for fn in (s_layout, s_summary, s_components, s_software, s_find, s_find_keys, s_edit_export):
        t.section(fn, "section %s ran to the end" % fn.__name__[2:])
win.close()
testing.qt_exit(t)
