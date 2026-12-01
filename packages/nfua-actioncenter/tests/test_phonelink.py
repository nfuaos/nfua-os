"""NFUA Phone Link as a notification sender (2026-11-20): a stand-in Phone Link on the harness's
PRIVATE session bus sends what the real daemon will send and records ActionInvoked /
NotificationClosed; the Notification Center runs in this process as the server.

    app_name "WhatsApp · Phone", the phone app's icon as image-path file://….png (and as app_icon),
    actions reply / a0 / a1 ("Reply" first), replaces_id for an update, urgency 0 for notifications
    already on the phone at connect.

Checks: name + picture in the toast and the center, one group per phone app, buttons and the keys
that come back, replace in place (one card, one toast), urgency 0 = history only, dismiss ->
NotificationClosed(2) after the Undo time, the phone dismissing one (CloseNotification) removes the
card, a 4th button is not shown.  Run inside the hidden test harness (see all.sh)."""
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

SENDER = r"""
import json, sys, time
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
c = Gio.DBusConnection.new_for_address_sync(
    Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
N, P = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"
def sig(conn, sender, path, iface, name, params):
    print("%s %s" % (name, json.dumps(list(params.unpack()))), flush=True)
c.signal_subscribe(None, N, "NotificationClosed", P, None, Gio.DBusSignalFlags.NONE, sig)
c.signal_subscribe(None, N, "ActionInvoked", P, None, Gio.DBusSignalFlags.NONE, sig)
def notify(a):
    hints = {"urgency": GLib.Variant("y", a["urgency"])}
    if a.get("image"):
        hints["image-path"] = GLib.Variant("s", a["image"])
    def done(conn, res):
        print("nid %d" % conn.call_finish(res).unpack()[0], flush=True)
    c.call(N, P, N, "Notify", GLib.Variant("(susssasa{sv}i)", (a["app"], a.get("replaces", 0), a.get("icon", ""),
           a["summary"], a["body"], a["actions"], hints, -1)), None, Gio.DBusCallFlags.NONE, 5000, None, done)
def close(nid):
    c.call(N, P, N, "CloseNotification", GLib.Variant("(u)", (nid,)), None, Gio.DBusCallFlags.NONE, 5000, None,
           lambda conn, res: (conn.call_finish(res), print("closed-sent %d" % nid, flush=True)))
def stdin(ch, cond):
    line = sys.stdin.readline()
    if not line:
        loop.quit()
        return False
    cmd, _, arg = line.strip().partition(" ")
    if cmd == "notify":
        notify(json.loads(arg))
    elif cmd == "close":
        close(int(arg))
    return True
GLib.io_add_watch(GLib.IOChannel.unix_new(sys.stdin.fileno()), GLib.IO_IN | GLib.IO_HUP, stdin)
print("ready", flush=True)
loop = GLib.MainLoop()
loop.run()
"""

os.environ.pop("NFUA_AC_NO_DBUS", None)
os.environ["NFUA_AC_NO_TRAY"] = "1"
import fcntl  # noqa: E402
import json  # noqa: E402
from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402

# the phone app's icon as Phone Link caches it: a 96 px green PNG
ICON = os.path.join(TMP, "phonelink-cache", "com.whatsapp.png")
os.makedirs(os.path.dirname(ICON), exist_ok=True)
img = QImage(96, 96, QImage.Format.Format_ARGB32)
img.fill(QColor("#25d366"))
img.save(ICON, "PNG")
URL = "file://" + ICON

d = actioncenter.Daemon(app)
d.settings["toasts_over_fullscreen"] = True    # no X server here to ask
d.start_watcher()
p = d.panel

sp = subprocess.Popen([sys.executable, "-c", SENDER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
fcntl.fcntl(sp.stdout, fcntl.F_SETFL, fcntl.fcntl(sp.stdout, fcntl.F_GETFL) | os.O_NONBLOCK)
lines = []


def spin(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        try:
            while True:
                ln = sp.stdout.readline()
                if not ln:
                    break
                lines.append(ln.strip())
        except (OSError, TypeError):
            pass
        if until and until():
            return True
        time.sleep(0.002)
    return until() if until else True


def notify(**a):
    a.setdefault("urgency", 1)
    a.setdefault("app", "WhatsApp · Phone")
    a.setdefault("image", URL)
    a.setdefault("actions", ["reply", "Reply", "a0", "Mark as read", "a1", "Mute"])
    a.setdefault("body", "See you at 8")
    n = sum(ln.startswith("nid ") for ln in lines)
    sp.stdin.write("notify " + json.dumps(a) + "\n")
    sp.stdin.flush()
    # (under load the id can be late: wait longer, and a missing one is a FAIL with its reason, not an IndexError)
    if not spin(10, lambda: sum(ln.startswith("nid ") for ln in lines) > n):
        check(False, "notify %r: the sender printed its notification id within 10 s (lines: %s)" % (a["summary"], lines[-3:]))
        sys.exit(done("phone link"))
    nid = int([ln for ln in lines if ln.startswith("nid ")][-1].split()[1])
    spin(10, lambda: any(e.get("nid") == nid and e.get("summary") == a["summary"] for e in d.store.entries))
    entry = next((e for e in d.store.entries if e.get("nid") == nid), None)
    if entry is None:
        check(False, "notify %r: id %d reached the Action Center store within 10 s" % (a["summary"], nid))
        sys.exit(done("phone link"))
    return nid, entry


def signals(name, nid):
    out = []
    for ln in lines:
        if ln.startswith(name + " "):
            v = json.loads(ln.split(" ", 1)[1])
            if v[0] == nid:
                out.append(v)
    return out


def toast_of(uid):
    return next((t for t in d.toasts.shown if t.entry and t.entry["uid"] == uid), None)


def click(w, pos):
    for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        b = Qt.MouseButton.LeftButton
        QApplication.sendEvent(w, QMouseEvent(k, QPointF(pos), QPointF(w.mapToGlobal(pos)), b,
                                              b if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                              Qt.KeyboardModifier.NoModifier))
    app.processEvents()


try:
    check(spin(5, lambda: "ready" in lines), "stand-in Phone Link on the private bus")
    check(spin(5, lambda: d.watcher.is_registered), "the Notification Center serves the private bus")

    # ---------------------------------------------------------- name + picture
    nid, e = notify(summary="Alice")
    check(e["app"] == "WhatsApp · Phone" and e["key"] == "WhatsApp · Phone", "app name kept, one group per phone app", e)
    check(e["image"] and os.path.isfile(d.store.image_path(e)), "file:// picture copied into the history", e)
    t = toast_of(e["uid"])
    check(t is not None and t.isVisible() and t.entry["app"] == "WhatsApp · Phone", "toast shows, named")
    pm = p._entry_pix(e)
    c = pm.toImage().pixelColor(pm.width() // 2, pm.height() // 2).name() if not pm.isNull() else ""
    check(c == "#25d366", "toast / card picture = the phone app's icon", c)
    g0 = p._group_pix(e["key"], e)
    check(g0.isNull() or g0.toImage().pixelColor(g0.width() // 2, g0.height() // 2).name() != "#25d366",
          "group header icon: generic without app_icon (Phone Link: pass the PNG as app_icon too)")
    nid_i, e_i = notify(app="Telegram · Phone", summary="Bob", icon=URL)
    gp = p._group_pix(e_i["key"], e_i)
    check(not gp.isNull() and gp.toImage().pixelColor(gp.width() // 2, gp.height() // 2).name() == "#25d366",
          "with app_icon = file:// PNG the group header and toast header show it")

    # ---------------------------------------------------------- buttons and keys
    t = toast_of(e["uid"])
    keys = [k for k, _l in t.layout_[3]] if t else []
    check(keys == ["reply", "a0", "a1"] and [x for _k, x in t.layout_[3]] == ["Reply", "Mark as read", "Mute"],
          "toast buttons Reply, then the app's own", t.layout_[3] if t else None)
    r = t._btn_rects()[1]
    check(t.hit(r.center()) == ("btn", "a0"), "button hit")
    click(t, r.center())
    check(spin(2, lambda: signals("ActionInvoked", nid)) and signals("ActionInvoked", nid)[0][1] == "a0",
          "ActionInvoked(nid, 'a0') reaches Phone Link", signals("ActionInvoked", nid))
    check(spin(2, lambda: signals("NotificationClosed", nid)) and signals("NotificationClosed", nid)[0][1] == 2
          and d.store.get(e["uid"]) is None,
          "a button = done: card out of the history, NotificationClosed(2) right after ActionInvoked")


    # ---------------------------------------------------------- replace in place
    nid2, e2 = notify(summary="Carol", body="first")
    n_entries, n_toasts = len(d.store.entries), len(d.toasts.shown)
    nid3, e3 = notify(summary="Carol", body="first\nsecond", replaces=nid2)
    spin(0.3)
    check(nid3 == nid2, "the server keeps the id on replace", (nid2, nid3))
    check(len(d.store.entries) == n_entries and sum(x["summary"] == "Carol" for x in d.store.entries) == 1
          and e3["body"] == "first\nsecond", "replaces_id: one card, updated")
    shown = [x.entry["summary"] for x in d.toasts.shown if x.entry]
    check(shown.count("Carol") <= 1 and len(d.toasts.shown) <= n_toasts + 0 + 1, "no second toast for the update", shown)

    # ---------------------------------------------------------- urgency 0
    n_shown = d.toasts.count
    nid4, e4 = notify(summary="Old message", urgency=0)
    spin(0.3)
    check(d.toasts.count == n_shown and toast_of(e4["uid"]) is None and d.store.get(e4["uid"]) is not None,
          "urgency 0: in the history, no toast")

    # ---------------------------------------------------------- 4 buttons
    nid5, e5 = notify(summary="Dave", actions=["reply", "Reply", "a0", "Like", "a1", "Mute", "a2", "Archive"])
    t5 = toast_of(e5["uid"])
    check(t5 is not None and len(t5.layout_[3]) == 3 and len(e5["actions"]) == 4,
          "a 4th button is kept in the entry but not shown (3 at most)", t5.layout_[3] if t5 else None)

    # ---------------------------------------------------------- clicking the card itself
    nid6, e6 = notify(summary="Frank")
    d.activate_entry(e6["uid"])
    check(spin(2, lambda: signals("NotificationClosed", nid6)) and signals("NotificationClosed", nid6)[0][1] == 2
          and not signals("ActionInvoked", nid6) and d.store.get(e6["uid"]) is None,
          "card click without a default action: card gone, NotificationClosed(2), no ActionInvoked")
    d.toasts.hide_all()                          # three at most on screen: room for the next one
    nid7, e7 = notify(summary="Gina", actions=["default", "Open", "reply", "Reply"])
    t7 = toast_of(e7["uid"])
    check(t7 is not None and [k for k, _l in t7.layout_[3]] == ["reply"], "a default action is not a button")
    d.activate_entry(e7["uid"])
    check(spin(2, lambda: signals("ActionInvoked", nid7)) and signals("ActionInvoked", nid7)[0][1] == "default"
          and signals("NotificationClosed", nid7)[0][1] == 2, "card click with a default action: ActionInvoked default, then 2")

    # ---------------------------------------------------------- dismiss / close
    d.toasts.hide_all()
    d.dismiss_entry(e5["uid"])
    spin(0.3)
    check(not signals("NotificationClosed", nid5), "dismiss: nothing yet (Undo time)")
    d._undo_expire()
    check(spin(2, lambda: signals("NotificationClosed", nid5)) and signals("NotificationClosed", nid5)[0][1] == 2,
          "after the Undo time: NotificationClosed(nid, 2)", signals("NotificationClosed", nid5))
    sp.stdin.write(f"close {nid4}\n")
    sp.stdin.flush()
    check(spin(3, lambda: d.store.get(e4["uid"]) is None), "the phone dismissed it (CloseNotification): card gone")
    check(signals("NotificationClosed", nid4) and signals("NotificationClosed", nid4)[0][1] == 3, "reason 3 back")
finally:
    sp.stdin.close()
    sp.kill()                                    # our own child, by pid
    sp.wait(5)
testing.qt_exit(done("phone link"))
