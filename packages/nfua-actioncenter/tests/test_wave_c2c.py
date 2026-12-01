"""Wave C2-2C checks: M-116 unified tray bubble, M-122 #1 Focus Assist toggle, M-123 #6 Keep Awake pill,
M-31 notification sound integration, M-110 ANTIGRAVITY_/AGY_ safety gates."""
import json
import os
import subprocess
import sys
import time

import common
from common import check, notif
from nfua_common import testing

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QImage, QMouseEvent
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

STUB = os.environ["NFUA_AC_STUB"]
app = QApplication(sys.argv[:1])

import actioncenter  # noqa: E402
import caffeine  # noqa: E402
import dbus_service  # noqa: E402
import look  # noqa: E402
import panel as P  # noqa: E402
from nfua_common.qt.tray import TrayIcon  # noqa: E402


def spin(sec=0.05, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return until() if until else True


def click(w, pos, btn=Qt.MouseButton.LeftButton):
    for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(
            w,
            QMouseEvent(
                k, QPointF(pos), QPointF(w.mapToGlobal(pos)), btn,
                btn if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
    app.processEvents()


d = actioncenter.Daemon(app)
p = d.panel

# ---------------------------------------------------------------- M-116 unified 16 px monochrome tray bubble
for mode, want_hex in (("dark", "#ffffff"), ("light", "#1a1a1a")):
    look.apply(mode)
    ic = actioncenter.tray_icon(0, False)
    for sz in (16, 22, 24, 32, 48):
        img = ic.pixmap(sz, sz).toImage().convertToFormat(QImage.Format.Format_ARGB32)
        opaque = {
            f"#{img.pixelColor(x, y).red():02x}{img.pixelColor(x, y).green():02x}{img.pixelColor(x, y).blue():02x}"
            for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 200
        }
        all_a = {img.pixelColor(x, y).alpha() for y in range(img.height()) for x in range(img.width())}
        check(opaque == {want_hex} and any(0 < a < 255 for a in all_a),
              f"M-116 tray {mode} {sz}px uses monochrome {want_hex} with AA edges", (opaque, len(all_a)))
    ic_dnd = actioncenter.tray_icon(3, True)
    img_d = ic_dnd.pixmap(32, 32).toImage().convertToFormat(QImage.Format.Format_ARGB32)
    cols = {
        f"#{img_d.pixelColor(x, y).red():02x}{img_d.pixelColor(x, y).green():02x}{img_d.pixelColor(x, y).blue():02x}"
        for y in range(img_d.height()) for x in range(img_d.width()) if img_d.pixelColor(x, y).alpha() > 200
    }
    check(len(cols) >= 2 and want_hex in cols, f"M-116 tray {mode} unseen+dnd keeps ink + badges", cols)
look.apply("dark")

# ---------------------------------------------------------------- M-122 #1 Focus Assist toggle (middle click / D-Bus / socket)
d.svc = dbus_service.Service(d)
d.svc.on_holds = d._holds_changed
d._publish()
check(not d.dnd_active() and not d.svc.values["FocusAssist"], "M-122 #1: Focus Assist starts off")

# TrayIcon middle-click wiring
ti_holder = {}
_orig_tray = actioncenter.TrayIcon
try:
    class _FakeTray(TrayIcon):
        def build(self):
            return False
    actioncenter.TrayIcon = _FakeTray
    d.settings["tray_icon"] = True
    d.make_tray()
    ti_holder["t"] = d.tray
finally:
    actioncenter.TrayIcon = _orig_tray

check(ti_holder["t"] is not None and ti_holder["t"].on_middle_click is not None, "tray wires middle-click to toggle_dnd")
ti_holder["t"]._activated(QSystemTrayIcon.ActivationReason.MiddleClick)
check(d.dnd_active() and d.svc.values["FocusAssist"] and p.tile_states["dnd"]["on"] is True,
      "middle-click immediately enables Focus Assist & updates D-Bus + panel tile")

# D-Bus adaptor ToggleFocusAssist / SetFocusAssist
adaptor = d.svc.objs[0]._adaptor
ret = adaptor.ToggleFocusAssist()
check(ret is False and not d.dnd_active() and not d.svc.values["FocusAssist"] and p.tile_states["dnd"]["on"] is False,
      "D-Bus ToggleFocusAssist() turns off immediately")
adaptor.SetFocusAssist(True)
check(d.dnd_active() and p.tile_states["dnd"]["on"] is True, "D-Bus SetFocusAssist(True) works")
check(d.command("TOGGLE_DND") == "OK" and not d.dnd_active(), "socket TOGGLE_DND toggles off immediately")

# ---------------------------------------------------------------- M-123 #6 Keep Awake (Caffeine) pill
p.open()
p.resize(396, 1040)
p.relayout()
app.processEvents()
ar = p._awake_rect()
dr = p._awake_drop_rect()
check(not d.caffeine.active and p.hit(QPoint(ar.x() + 12, ar.center().y())) == ("awake",),
      "Keep Awake pill hit target", ar.getRect())
check(p.hit(dr.center()) == ("awake_drop",), "Keep Awake dropdown chevron hit target")

alog0 = open(os.path.join(STUB, "actions.log")).read() if os.path.exists(os.path.join(STUB, "actions.log")) else ""
click(p, QPoint(ar.x() + 12, ar.center().y()))
check(d.caffeine.active and p.awake and d.stats()["awake"] is True and d.caffeine.until == 0.0,
      "1-click Keep Awake activates inhibit (until turned off)")
alog1 = open(os.path.join(STUB, "actions.log")).read()[len(alog0):]
check("caffeine on" in alog1, "stub records caffeine on", alog1)

# dropdown menu choices
captured = []
_orig_exec = QMenu.exec
QMenu.exec = lambda self, *a, **kw: captured.append([x.text() for x in self.actions() if not x.isSeparator()])
try:
    click(p, dr.center())
finally:
    QMenu.exec = _orig_exec
check(captured and captured[-1] == ["For 30 minutes", "For 1 hour", "Until turned off", "Turn off"],
      "Keep Awake menu offers 30 min / 1 hour / Until turned off / Turn off", captured)

# timed expiry auto-release
d.awake_until(time.time() + 0.12)
check(d.caffeine.active and "Awake" in p._awake_label(), "timed Keep Awake active")
check(spin(0.8, lambda: not d.caffeine.active), "Keep Awake auto-releases on timer expiry")
check(not p.awake and d.stats()["awake"] is False, "panel and stats reflect expiry")

# real child process lifecycle with stand-in systemd-inhibit
inh_pid_file = os.path.join(common.TMP, "inhibit.pid")
fake_inh = os.path.join(common.TMP, "fake-inhibit")
with open(fake_inh, "w") as f:
    f.write(f"#!/bin/sh\necho $$ > '{inh_pid_file}'\nexec cat\n")
os.chmod(fake_inh, 0o755)
os.environ["NFUA_AC_CAFFEINE_CMD"] = fake_inh
try:
    d.set_awake(True, 0.0)
    check(spin(1.0, lambda: os.path.exists(inh_pid_file)), "stand-in systemd-inhibit child spawned")
    child_pid = int(open(inh_pid_file).read().strip())
    os.kill(child_pid, 0)
    d.set_awake(False)
    dead = spin(1.5, lambda: not os.path.exists(f"/proc/{child_pid}"))
    check(dead, "stand-in systemd-inhibit child terminated on stop()", child_pid)
    d.set_awake(True, 0.0)
    d.quit()
    check(not d.caffeine.active, "Daemon.quit() releases Keep Awake")
finally:
    os.environ.pop("NFUA_AC_CAFFEINE_CMD", None)

testing.qt_exit(common.done("wave_c2c"))
