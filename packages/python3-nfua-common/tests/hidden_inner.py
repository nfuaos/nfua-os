#!/usr/bin/python3
"""Runs INSIDE the hidden session (tests/test_hidden.sh starts it through hidden.py): the
session itself, the X11 raise, the tray icon against a stand-in tray, hard pixels on real X."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
import nfua_common                                   # found through PYTHONPATH set by the harness
from nfua_common import instance, scale, x11
from nfua_common.testing.check import Checks

t = Checks("hidden inner")
W, REAL_HOME = os.environ["W"], os.environ["REAL_HOME"]
uid = os.getuid()

# ---------------------------------------------------------------------------- the session
e = os.environ
t.ok(e["DISPLAY"] not in (":0", ":0.0") and e["DISPLAY"].startswith(":"), "private display", e["DISPLAY"])
t.ok(e["HOME"] == W + "/home" and e["XDG_CONFIG_HOME"].startswith(W) and e["XDG_DATA_HOME"].startswith(W)
     and e["XDG_CACHE_HOME"].startswith(W), "throwaway HOME and XDG folders")
t.eq((e.get("XDG_STATE_HOME"), e.get("XDG_BIN_HOME")), (W + "/home/.local/state", W + "/home/.local/bin"),
     "0.2.2: XDG_STATE_HOME and XDG_BIN_HOME in the throwaway HOME too")
t.eq(e["XDG_RUNTIME_DIR"], W + "/run", "private runtime folder")
t.ok("/run/user/" not in e.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"), "private session bus",
     e.get("DBUS_SESSION_BUS_ADDRESS"))
leaked = [k for k in e if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) or k in ("SESSION_MANAGER", "DESKTOP_STARTUP_ID", "XAUTHORITY",
                                                           "QT_QPA_PLATFORMTHEME", "WAYLAND_DISPLAY")]
t.eq(leaked, [], "nothing of the calling shell's session leaked in")
t.eq((e.get("QT_NO_XDG_DESKTOP_PORTAL"), e.get("GTK_USE_PORTAL")), ("1", "0"), "portals are switched off")
t.eq(os.path.realpath(os.path.dirname(os.path.dirname(nfua_common.__file__))), os.path.realpath(ROOT),
     "the library is importable inside the sandbox")
t.eq(scale.desktop_scale(ask_xfconf=False), 2.0, "the session is at 200 %")
t.ok(x11.wm_running(), "a window manager runs on the hidden screen")
from nfua_common import restart as _restart
t.eq(_restart.test_file(), W + "/restart-calls", "restart is in test mode in the hidden session")
from nfua_common import fmt
t.eq((e.get("NFUA_SHELL_REGION"), fmt.num(1234.5), fmt.region()["pinned"]), ("en_US:en_US", "1,234.5", True),
     "the regional format is pinned to en_US in the hidden session")
r = subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-l"], capture_output=True, text=True)
t.ok("/commands/custom/<" not in r.stdout and "/xfwm4/custom/<" not in r.stdout and "/commands/custom/override" in r.stdout,
     "no custom Xfce keyboard shortcuts on the hidden screen", r.stdout[:200])
subprocess.run(["shutdown", "-h", "now"])
subprocess.run(["systemctl", "poweroff"])
subprocess.run(["xfce4-session-logout", "--logout"])
calls = open(W + "/power-calls").read().splitlines()
t.eq(calls, ["shutdown -h now", "systemctl poweroff", "xfce4-session-logout --logout"],
     "power commands reach only the stand-ins")
os.unlink(W + "/power-calls")

# ---------------------------------------------------------------------------- Qt on the hidden screen
from PyQt6.QtCore import QEventLoop, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QMainWindow, QMenu, QWidget

from nfua_common.qt import crisp, widgets
from nfua_common.qt.instance import QtLineServer
from nfua_common.qt.tray import TrayIcon

app = QApplication(["hidden-inner"])


def spin(ms):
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


def test_raise():
    a, b = QMainWindow(), QMainWindow()
    a.setWindowTitle("A"); b.setWindowTitle("B")
    a.resize(300, 200); b.resize(300, 200)
    a.show(); spin(300)
    b.show(); spin(300)
    ida, idb = int(a.winId()), int(b.winId())
    t.ok(until(lambda: x11.active_window() == idb), "(B, shown last, is the active window)", hex(x11.active_window()))
    t.ok(x11.activate(ida), "x11.activate() sends the request")
    t.ok(until(lambda: x11.active_window() == ida), "x11.activate brings a background window to the front")
    # the real case: a second process asks the first to show itself
    path = instance.socket_path("hiddentest")
    srv = QtLineServer(path, lambda line, pid: ("OK", lambda: widgets.raise_window(b)) if line == "SHOW" else "ERR")
    srv.listen()
    b.showMinimized(); spin(300)
    t.ok(until(lambda: x11.active_window() != idb), "(B is minimized)")
    p = subprocess.Popen([sys.executable, "-c", "import sys\nfrom nfua_common import instance\n"
                          "print(instance.ask(%r, 'SHOW'))" % path], stdout=subprocess.PIPE, text=True)
    until(lambda: p.poll() is not None)
    t.eq(p.stdout.read().strip(), "OK", "a second process hands SHOW to the running one")
    t.ok(until(lambda: x11.active_window() == idb and not b.isMinimized()),
         "raise_window: the minimized window is back in front with the focus", hex(x11.active_window()))
    srv.close()
    a.close(); b.close()


class Canvas(QWidget):
    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#202020"))
        crisp.draw_text(p, QRect(6, 6, 280, 30), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        "Hard pixel text 0123", "#ffffff", crisp.ui_font(9))
        p.end()


def test_crisp():
    c = Canvas()
    c.resize(300, 44)
    c.show(); spin(300)
    t.eq(c.devicePixelRatioF(), 2.0, "widgets are at ratio 2 on the hidden screen")
    img = c.grab().toImage()
    t.eq((img.width(), img.height()), (600, 88), "the grab is in device pixels")
    t.eq(crisp.grey_levels(img), 2, "text on a real X screen at 200 %: two grey levels")
    c.close()


def test_shot():
    from PyQt6.QtGui import QImage
    from nfua_common.testing import hidden
    w = QWidget()
    w.setStyleSheet("background:#0078d7;")
    w.setWindowTitle("Shot")
    w.resize(300, 200)
    w.show(); spin(500)
    full, one = W + "/shots/screen.png", W + "/shots/window.png"
    t.ok(hidden.shot(full), "hidden.shot() writes a picture of the hidden screen (folder made)")
    img = QImage(full)
    t.eq((img.width(), img.height()), (3840, 2160), "...in device pixels, the whole screen")
    blue = sum(1 for x in range(0, 3840, 16) for y in range(0, 2160, 16) if img.pixelColor(x, y).name() == "#0078d7")
    t.ok(blue > 300, "...and the test window is on it", blue)
    t.ok(hidden.shot(one, window=int(w.winId())), "hidden.shot(window=id) pictures one window")
    img = QImage(one)
    t.eq((img.width(), img.height(), img.pixelColor(300, 200).name()), (600, 400, "#0078d7"), "...its own size and content")
    r = subprocess.run(["bash", "-c", '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_shot "$1"', "x", W + "/shots/bash.png"])
    t.ok(r.returncode == 0 and QImage(W + "/shots/bash.png").width() == 3840, "nfua_shot FILE from bash")
    w.close()


def test_tray():
    log = W + "/sni.log"
    clicks = []
    pm = QPixmap(22, 22)
    pm.fill(QColor("#0078d7"))
    menu = QMenu()
    menu.addAction("Quit")
    tr = TrayIcon(icon=lambda: QIcon(pm), tooltip=lambda: "Common test", menu=menu,
                  on_click=lambda: clicks.append("left"), on_middle_click=lambda: clicks.append("middle"), parent=app)
    t.ok(tr.tray is None and tr.builds == 0, "no tray host yet: no icon")
    fake = [sys.executable, os.path.join(ROOT, "nfua_common", "testing", "fake_sni_watcher.py"), log]
    w1 = subprocess.Popen(fake)
    t.ok(until(lambda: tr.builds == 1 and os.path.exists(log) and open(log).read().count("\n") == 1, 8),
         "the icon registers when the tray host appears", tr.builds)
    who, path = open(log).read().split()[1], "/StatusNotifierItem"
    for method, want in (("Activate", "left"), ("SecondaryActivate", "middle")):
        p = subprocess.Popen(["gdbus", "call", "--session", "--dest", who, "--object-path", path, "--method",
                              "org.kde.StatusNotifierItem." + method, "10", "10"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, text=True)
        until(lambda: p.poll() is not None)
        t.ok(until(lambda: clicks[-1:] == [want], 3), "%s from the host calls the %s-click handler" % (method, want),
             (clicks, p.stderr.read()[:200]))
    w1.terminate(); w1.wait()
    spin(300)
    w2 = subprocess.Popen(fake)
    t.ok(until(lambda: tr.builds == 2 and open(log).read().count("\n") >= 2, 8),
         "after a restart of the tray host the icon registers again", (tr.builds, open(log).read()))
    spin(500)
    n = open(log).read().count("\n")
    tr.set_visible(False)
    t.ok(tr.tray is None, "set_visible(False) removes the icon")
    tr.set_visible(True)
    t.ok(until(lambda: open(log).read().count("\n") == n + 1, 5), "set_visible(True) brings it back")
    tr.hide()
    w2.terminate(); w2.wait()


def test_normal_tracker():
    """xfwm4 sends the maximized size before the maximized state: the tracker must still know
    the normal place, and a saved maximized window must come back to it."""
    from nfua_common import winstate as ws
    from nfua_common.qt import winstate as qws
    w = QMainWindow()
    w.setWindowTitle("T")
    w.resize(700, 500)
    w.show(); spin(400)
    w.move(300, 200); spin(400)
    tr = qws.NormalTracker(w)
    w.resize(720, 520); spin(400)
    normal = (w.x(), w.y(), w.width(), w.height())
    t.eq(tr.rect, normal, "tracker has the normal place")
    w.showMaximized()
    t.ok(until(lambda: qws.is_big(w) and w.width() > 1500), "(the window is maximized)", (w.width(), w.height()))
    spin(500)
    t.eq(tr.rect, normal, "after maximizing under xfwm4 the tracker still has the normal place")
    s = qws.save(w, tr)
    t.eq((ws.to_list(s), s["max"]), (list(normal), True), "save() of a maximized window = normal place + max")
    w.showNormal()
    t.ok(until(lambda: not qws.is_big(w) and w.width() == 720), "(back to normal)")
    spin(400)
    here = qws.save(w, tr)
    w.close(); spin(200)
    w2 = QMainWindow()
    w2.setWindowTitle("T2")
    qws.restore(w2, here)
    w2.show(); spin(600)
    t.eq(ws.to_list(qws.save(w2)), ws.to_list(here), "save -> restore under xfwm4: same frame place, same size")
    w2.close()


def test_wmcheck():
    """The ready-made checks apps can call: they pass for a plain window with a tracker."""
    from nfua_common.qt import winstate as qws
    from nfua_common.testing import wmcheck
    w = QMainWindow()
    w.setWindowTitle("W")
    w.resize(640, 420)
    w.move(260, 180)
    tr = qws.NormalTracker(w)
    w.show(); spin(400)
    before = (t.passed, t.failed)
    t.ok(wmcheck.maximize_restore(t, w, tr), "wmcheck.maximize_restore passes")
    t.ok(wmcheck.raise_from_behind(t, w), "wmcheck.raise_from_behind passes")
    t.ok(wmcheck.save_restore(t, w, QMainWindow), "wmcheck.save_restore passes")
    t.ok(t.passed - before[0] >= 10 and t.failed == before[1], "the ready-made checks add their own lines")
    w.showMinimized(); spin(400)
    t.eq(qws.save(w, tr)["w"], 640, "a window minimized when saved gives its normal size")
    w.close()


def test_bus_is_private():
    """Whatever this bus activated must live in the private runtime folder."""
    bus = os.environ["DBUS_SESSION_BUS_ADDRESS"].encode()
    bad = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            env = open("/proc/%s/environ" % pid, "rb").read().split(b"\0")
            comm = open("/proc/%s/comm" % pid).read().strip()
        except OSError:
            continue
        if b"DBUS_SESSION_BUS_ADDRESS=" + bus in env and ("XDG_RUNTIME_DIR=%s/run" % W).encode() not in env:
            bad.append(comm)
    t.eq(bad, [], "every process on the private bus has the private runtime folder")
    t.ok(not os.path.exists(W + "/run/doc") and not os.path.exists(W + "/run/keyring"),
         "no document portal and no keyring were started", os.listdir(W + "/run"))


for fn in (test_raise, test_crisp, test_shot, test_normal_tracker, test_wmcheck, test_tray, test_bus_is_private):
    t.section(fn)
# a left-over the harness must clean up: a detached child that outlives this test
subprocess.Popen(["setsid", "sleep", "600"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
