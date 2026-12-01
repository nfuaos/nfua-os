#!/usr/bin/env python3
"""Wave B2 X5: every Settings window and dialog fits a 1366 x 768 work area at 100 % (run by tests/all.sh on a
private 1366x768 screen at scale 1, sandbox HOME, stand-in programs). Each window runs in its own process with its
own make_app() (its real look and fonts). For each: its first size and its smallest size fit the free area of the
screen; for the main window every page is opened and its content is no wider than the page area (it scrolls down,
never sideways)."""
import os
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
PARTS = {"settings": "app", "system": "classic", "control": "controlpanel", "mouse": "mouseprops",
         "flyout": "projectflyout", "dialogs": "app"}
PART = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--part" else None

sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
if PART is None:                                       # the parent: stand-ins once, one process per window
    import fixtures
    fixtures.seed(W)
    os.environ.update(fixtures.seed_storage(W))
    fixtures.seed_control(W)
    fixtures.seed_mouse(W)
    total = bad = 0
    for part in PARTS:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--part", part], capture_output=True, text=True,
                           timeout=300)
        lines = r.stdout.splitlines()
        for ln in lines:
            if ln.startswith(("FAIL", "note:")):
                print(ln)
        res = [ln for ln in lines if ln.startswith("part %s:" % part)]
        if not res or r.returncode not in (0, 1):
            print("FAIL part %s ended without its summary (code %s): %s" % (part, r.returncode, r.stderr[-400:]))
            total, bad = total + 1, bad + 1
            continue
        n, f = (int(x) for x in res[0].split(":", 1)[1].split())
        total, bad = total + n, bad + f
    print("smallscreen: %d checks, %s" % (total, "ALL OK" if not bad else "%d failed" % bad))
    sys.exit(1 if bad else 0)

from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


qapp = __import__(PARTS[PART]).make_app()
scr = QGuiApplication.primaryScreen()
area = scr.availableGeometry()
check("the test screen is 1366 x 768 at 100 %", (scr.geometry().width(), scr.geometry().height()) == (1366, 768)
      and scr.devicePixelRatio() == 1.0, "%s x %s @ %s" % (scr.geometry().width(), scr.geometry().height(),
                                                            scr.devicePixelRatio()))


def fits(name, w):
    w.show()
    QTest.qWaitForWindowExposed(w)
    QTest.qWait(120)
    g = w.frameGeometry()
    mn = w.minimumSizeHint().expandedTo(w.minimumSize())
    check("%s: %d x %d fits the 1366 x 768 work area" % (name, g.width(), g.height()),
          g.width() <= area.width() and g.height() <= area.height(), "area %d x %d" % (area.width(), area.height()))
    check("%s: its smallest size (%d x %d) fits too" % (name, mn.width(), mn.height()),
          mn.width() <= area.width() and mn.height() <= area.height())
    fixed = w.minimumSize() == w.maximumSize()
    if fixed:                                          # a fixed-size window: its content must fit in it
        hint = w.layout().minimumSize() if w.layout() is not None else mn
        check("%s: its fixed size holds its content (%d x %d)" % (name, hint.width(), hint.height()),
              hint.width() <= w.width() and hint.height() <= w.height())
    return w


if PART == "settings":
    import app as appmod
    import pages
    reg = pages.registry()
    win = appmod.SettingsWindow(reg)
    win._restore_geometry()
    fits("Settings", win)
    wide = []
    for c in reg.categories:
        for p in c.pages:
            if not win.open_page(p.id):
                continue
            QTest.qWait(30)
            body = win.page_scroll.widget()
            vp = win.page_scroll.viewport().width()
            need = body.minimumSizeHint().width() if body is not None else 0
            if need > vp + 1:
                wide.append("%s needs %d > %d" % (p.id, need, vp))
    check("every page fits the page area's width at this size (it scrolls down, never sideways)", not wide,
          str(wide[:6]))
    mn = win.minimumSizeHint().expandedTo(win.minimumSize())
    check("... and no page makes the window bigger than the screen (%d x %d)" % (mn.width(), mn.height()),
          mn.width() <= area.width() and mn.height() <= area.height())
elif PART == "system":
    import classic
    sw = classic.SystemWindow()
    sw._restore_geometry()
    fits("System (classic)", sw)
elif PART == "control":
    import controlpanel
    cp = controlpanel.ControlPanel("home", None)
    cp._restore_geometry()
    fits("Control Panel (Category)", cp)
    cp.navigate("all")
    QTest.qWait(80)
    fits("Control Panel (All items)", cp)
elif PART == "mouse":
    import mouseprops
    for tab in ("buttons", "pointers", "options", "wheel", "hardware"):
        fits("Mouse Properties (%s)" % tab, mouseprops.MouseWindow(tab)).hide()
    import pointerstoredialog
    fits("Get more pointers", pointerstoredialog.StoreDialog(None, install_path=lambda p: []))
elif PART == "flyout":
    import projectflyout
    fly = projectflyout.Flyout(resident=True)
    fly.place()
    fits("Win+P flyout", fly)
elif PART == "dialogs":
    import displaypage
    import regionpage
    import shortcutspage
    fits("Add a format", regionpage.AddFormatDialog(None)).hide()
    fits("Add a shortcut", shortcutspage.EditDialog(None)).hide()
    fits("Keep these display settings?", displaypage.KeepDialog(None, 15)).hide()

print("part %s: %d %d" % (PART, checks, fails))
sys.stdout.flush()
leave.leave(1 if fails else 0)
