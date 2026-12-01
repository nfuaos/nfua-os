"""The panel process's windows in one process on the harness's hidden screen: Recording >
Browse... (the shell's folder picker returns a str, "" when cancelled: a stand-in through the
library's own test hook, choose and cancel), the settings window's own style sheet follows a
Dark <-> Light switch while it is open (the library's mode pin), and the idle quit never ends an
open Benchmarks window (closing Settings over it, or the idle time running out while it is open).
The quit itself is a stand-in here: nothing leaves the test."""
import os
import sys
import time
import types

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
W = os.environ["W"]
IDLE_MS = 400
os.environ.update({"NFUA_SHELL_THEME": "dark", "NFUA_OVERLAY_PANEL_IDLE_MS": str(IDLE_MS),
                   "NFUA_OVERLAY_BENCH": os.path.join(W, "Benchmarks"), "NFUA_OVERLAY_IDLE_EXIT": "3",
                   "NFUA_OVERLAY_GSR": "/nonexistent/gpu-screen-recorder"})

from nfua_common import scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-overlay")
from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QPushButton  # noqa: E402
from nfua_common.qt import filedialog as fdmod  # noqa: E402
from nfua_overlay import settings  # noqa: E402
from nfua_overlay.ui import app as appmod  # noqa: E402
from nfua_overlay.ui import look  # noqa: E402

t = Checks("shell life")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


quits = []
appmod.leave = types.SimpleNamespace(quit_loop=lambda rc=0: quits.append(rc))   # the quit stand-in
sh = appmod.Shell(scale_factor=2)
try:
    # ---------------------------------------------------------------- Recording > Browse...
    sh.open_settings("recording")
    sw = sh.settings_win
    t.ok(until(sw.isVisible), "the settings window opens")
    chosen = os.path.join(W, "Chosen clips")
    os.makedirs(chosen, exist_ok=True)
    asked = []

    def fake_qt(mode, **kw):             # the library's test hook: a real QFileDialog waits for a person
        asked.append((mode, kw.get("title"), kw.get("folder")))
        return fdmod.Result(via="qt", cancelled=True) if fake_qt.cancel else fdmod.Result(paths=[chosen], via="qt")
    fake_qt.cancel = False
    os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"
    real_qt, fdmod.qt_dialog = fdmod.qt_dialog, fake_qt
    try:
        browse = [b for b in sw.findChildren(QPushButton) if b.text().replace("&", "") == "Browse…"]
        t.eq(len(browse), 1, "Recording has one Browse… button")
        before = settings.load().get("folder")
        fake_qt.cancel = True
        browse[0].click()
        t.eq(settings.load().get("folder"), before, "cancelled: the clips folder stays", asked)
        t.ok(asked and asked[-1][0] == "folder" and asked[-1][2], "a folder picker that starts in a folder", asked)
        fake_qt.cancel = False
        browse[0].click()
        t.eq(sw.w["folder"].text(), chosen, "chosen: the field shows the folder", asked)
        t.eq(settings.load().get("folder"), chosen, "chosen: the clips folder is saved at once")
    finally:
        fdmod.qt_dialog = real_qt
        os.environ.pop("NFUA_COMMON_FILEDIALOG", None)

    # ---------------------------------------------------------------- Dark <-> Light while open
    dark_sheet = sw.styleSheet()
    t.ok("#000000" in dark_sheet, "dark: the page is black")
    os.environ["NFUA_SHELL_THEME"] = "light"
    sh.follow.apply()
    spin(100)
    t.eq(look.MODE["now"], "light", "the app switched to light")
    light_qss = look.Look(1).qss()
    t.ok("background:#f9d0d4;\n    color:#8b111c;" in light_qss,
         "light mode rec stateBadge uses dark high-contrast text on pale pink background")
    t.ok(sw.styleSheet() != dark_sheet, "the settings window's own sheet changed with the mode")
    t.eq(sw.styleSheet(), sw.sheet(), "it is the light sheet now")
    t.ok("background:#ffffff" in sw.styleSheet().replace(" ", "") or "#ffffff" in sw.styleSheet(),
         "light: the page is white")
    os.environ["NFUA_SHELL_THEME"] = "dark"
    sh.follow.apply()
    spin(100)
    t.eq(sw.styleSheet(), dark_sheet, "back to dark: the dark sheet again")

    # ---------------------------------------------------------------- idle quit vs Benchmarks
    sh.open_bench()
    t.ok(until(sh.bench_win.isVisible), "the benchmarks window opens")
    sw.close()
    t.ok(not sw.isVisible(), "Settings closed")
    spin(IDLE_MS * 3)
    t.eq(quits, [], "closing Settings over an open Benchmarks window does not quit later")
    t.ok(sh.bench_win.isVisible(), "the benchmarks window is still open")
    sh.idle.start()                       # the idle time running out anyway (a panel closed meanwhile)
    spin(IDLE_MS * 3)
    t.eq(quits, [], "the idle time ran out while Benchmarks is open: no quit")
    sh.open_settings()
    sh.bench_win.close()
    spin(IDLE_MS * 3)
    t.eq(quits, [], "closing Benchmarks while Settings is open: no quit")
    sh.settings_win.close()
    t.ok(until(lambda: quits == [0], IDLE_MS / 1000.0 * 6), "both closed: the idle quit comes", quits)
finally:
    for w in (sh.settings_win, sh.bench_win):
        try:
            if w is not None:
                w.on_close = None
                w.close()
        except Exception:                 # noqa: BLE001
            pass
testing.qt_exit(t)
