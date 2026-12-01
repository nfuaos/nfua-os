"""X on a CRITICAL toast (a ringing Clock alarm / timer) = dismiss: out of the history and
NotificationClosed(nid, 2) at once, so the app stops its sound (live bug 2026-11-19: "timer sound
when i push x on notification keeps sound not stopping it").  A normal toast's X only hides it
(entry kept, nothing sent).  Dismissing a critical entry in the PANEL also closes it at once
(no undo delay); a normal one is still told only when the undo time is over.

The daemon runs in this process as the notification server on the harness's PRIVATE session bus;
the stand-in app is a separate process with its own connection that records every
NotificationClosed with its arrival time.  Run inside the hidden test harness (see all.sh)."""
import os
import subprocess
import sys
import time

import common  # noqa: F401
from common import check, done, TMP
from nfua_common import testing

if os.environ.get("DBUS_SESSION_BUS_ADDRESS", "") in ("", f"unix:path=/run/user/{os.getuid()}/bus"):
    print("run me on a private bus (never on the real session bus)")
    sys.exit(2)

APP = r"""
import sys, time
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
c = Gio.DBusConnection.new_for_address_sync(
    Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
N, P = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"
def closed(conn, sender, path, iface, name, params):
    nid, reason = params.unpack()
    print("closed %d %d %.6f" % (nid, reason, time.time()), flush=True)
c.signal_subscribe(None, N, "NotificationClosed", P, None, Gio.DBusSignalFlags.NONE, closed)
def notify(summary, urgency):
    hints = {"urgency": GLib.Variant("y", urgency)}
    if urgency == 2:
        hints["resident"] = GLib.Variant("b", True)
        hints["category"] = GLib.Variant("s", "x-nfua.clock")
    def done(conn, res):
        print("nid %d" % conn.call_finish(res).unpack()[0], flush=True)
    c.call(N, P, N, "Notify", GLib.Variant("(susssasa{sv}i)", ("Clock", 0, "", summary, "body", [], hints, 0)),
           None, Gio.DBusCallFlags.NONE, 5000, None, done)
def stdin(ch, cond):
    line = sys.stdin.readline()
    if not line:
        loop.quit()
        return False
    cmd, _, arg = line.strip().partition(" ")
    if cmd == "notify":
        u, _, s = arg.partition(" ")
        notify(s, int(u))
    return True
GLib.io_add_watch(GLib.IOChannel.unix_new(sys.stdin.fileno()), GLib.IO_IN | GLib.IO_HUP, stdin)
print("ready", flush=True)
loop = GLib.MainLoop()
loop.run()
"""

os.environ.pop("NFUA_AC_NO_DBUS", None)       # this test needs the notification server
os.environ["NFUA_AC_NO_TRAY"] = "1"
from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import fcntl  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402

d = actioncenter.Daemon(app)
d.settings["toasts_over_fullscreen"] = True    # no X server here to ask
d.start_watcher()

ap = subprocess.Popen([sys.executable, "-c", APP], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
fl = fcntl.fcntl(ap.stdout, fcntl.F_GETFL)
lines = []


def spin(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        try:
            fcntl.fcntl(ap.stdout, fcntl.F_SETFL, fl | os.O_NONBLOCK)
            while True:
                ln = ap.stdout.readline()
                if not ln:
                    break
                lines.append(ln.strip())
        except (OSError, TypeError):
            pass
        if until and until():
            return True
        time.sleep(0.002)
    return until() if until else True


def send(cmd):
    ap.stdin.write(cmd + "\n")
    ap.stdin.flush()


def closes(nid):
    return [ln.split() for ln in lines if ln.startswith("closed %d " % nid)]


def notify(urgency, summary):
    n = len([ln for ln in lines if ln.startswith("nid ")])
    send(f"notify {urgency} {summary}")
    spin(5, lambda: len([ln for ln in lines if ln.startswith("nid ")]) > n)
    nid = int([ln for ln in lines if ln.startswith("nid ")][-1].split()[1])
    spin(5, lambda: any(e.get("nid") == nid for e in d.store.entries))
    e = next(e for e in d.store.entries if e.get("nid") == nid)
    return nid, e["uid"]


def toast_of(uid):
    return next((t for t in d.toasts.shown if t.entry and t.entry["uid"] == uid), None)


def click_x(t):
    pos = t._close_rect().center()
    for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        b = Qt.MouseButton.LeftButton
        QApplication.sendEvent(t, QMouseEvent(k, QPointF(pos), QPointF(t.mapToGlobal(pos)), b,
                                              b if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                              Qt.KeyboardModifier.NoModifier))


try:
    check(spin(5, lambda: "ready" in lines), "stand-in app on the private bus")
    check(spin(5, lambda: d.watcher.is_registered), "daemon owns org.freedesktop.Notifications (private bus)")

    # ---------------------------------------------------------- critical toast X
    nid, uid = notify(2, "Timer_is_up")
    t = toast_of(uid)
    check(t is not None and t.isVisible(), "ringing timer shows as a toast")
    check(t is not None and t.hit(t._close_rect().center()) == ("close",), "X hit")
    t0 = time.time()
    click_x(t)
    got = spin(1.0, lambda: closes(nid))
    c = closes(nid)
    dt = (float(c[0][3]) - t0) if c else 99
    check(got and c[0][2] == "2", "critical X: NotificationClosed reason 2", c)
    check(dt < 0.1, "... within 100 ms", round(dt * 1000, 1))
    check(toast_of(uid) is None and d.store.get(uid) is None, "critical X: toast gone, out of the history")
    check(not any(e.get("uid") == uid for e in d.store.trash) and d.panel.undo_n == 0,
          "critical dismiss is not undoable (the app already stopped)")
    spin(0.3)
    check(len(closes(nid)) == 1, "closed exactly once")

    # ---------------------------------------------------------- normal toast X
    nid2, uid2 = notify(1, "Hello")
    t = toast_of(uid2)
    check(t is not None, "normal toast shown")
    click_x(t)
    spin(0.5)
    check(toast_of(uid2) is None and d.store.get(uid2) is not None, "normal X: hidden, kept in the history")
    check(not closes(nid2), "normal X: nothing sent to the app", closes(nid2))

    # ---------------------------------------------------------- panel dismiss
    nid3, uid3 = notify(2, "Alarm_7_00")
    d.toasts.remove(uid3)                        # as if the panel took over
    t0 = time.time()
    d.dismiss_entry(uid3)                        # the panel's X / middle-click / swipe
    spin(1.0, lambda: closes(nid3))
    c = closes(nid3)
    check(c and c[0][2] == "2" and float(c[0][3]) - t0 < 0.1, "panel dismiss of a critical entry: closed at once", c)
    d.dismiss_entry(uid2)                        # a normal one: told after the undo time
    spin(0.5)
    check(not closes(nid2) and d.panel.undo_n == 1, "panel dismiss of a normal entry: waits for Undo")
    d._undo_expire()
    check(spin(1.0, lambda: closes(nid2)) and closes(nid2)[0][2] == "2", "... then closed (2) when Undo is over")

    # ---------------------------------------------------------- Clear all with a ringing alarm
    nid4, uid4 = notify(2, "Alarm_again")
    nid5, uid5 = notify(1, "Mail")
    d.clear_all()
    spin(0.5, lambda: closes(nid4))
    check(closes(nid4) and not closes(nid5), "Clear all: the alarm closes at once, the mail waits for Undo")
    d.undo()
    check(d.store.get(uid5) is not None and d.store.get(uid4) is None, "Undo brings the mail back, not the alarm")
finally:
    ap.stdin.close()
    ap.kill()                                    # our own child, by pid
    ap.wait(5)
testing.qt_exit(done("critical close"))
