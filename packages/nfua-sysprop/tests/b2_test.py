"""Wave B2 (G14) checks on a private hidden screen with the stand-ins of guienv.py:
- Startup and Recovery: switching the hardware clock to UTC keeps the dialog open (its "Save registry
  file..." button is the next step; the reminder said "the button in this dialog" while the dialog had
  just closed), with or without a boot change; local time still closes it; a closed password window is
  said, never silent.
- Late callbacks: a background job whose window was closed and deleted (System Properties closed while
  its backups were read, Startup deleted while the clock call waited) drops its result: no RuntimeError
  reaches the slot (PyQt aborts the process on one).
- Access keys: every label with an access key ('Computer &description:') has a buddy; a label without
  one shows a typed '&' (a name, a path, a value); a dynamic name in a group title is escaped.
- Fonts by role (no fixed family); the monitor icon's outline reads on both pages; a live Dark <-> Light
  switch redraws the drawn icons."""

import os
import re
import sys
import time

import guienv
from guienv import FX

from nfua_common import scale
scale.qt_scaling_off("nfua-sysprop")
from PyQt6 import sip                                                  # noqa: E402
from PyQt6.QtCore import QEventLoop, QTimer                            # noqa: E402
from PyQt6.QtGui import QColor                                         # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton   # noqa: E402

from nfua_common.testing.check import Checks                          # noqa: E402

import app as appmod                                                   # noqa: E402
import envdlg                                                          # noqa: E402
import icons                                                           # noqa: E402
import look as looks                                                   # noqa: E402
import perf                                                            # noqa: E402
import props                                                           # noqa: E402
import startup                                                         # noqa: E402
import sysinfo                                                         # noqa: E402
import ui                                                              # noqa: E402

sysinfo.du = lambda path, timeout=300: 1234567890                     # never walk a real home in a test
t = Checks("b2")
ERRORS = []
sys.excepthook = lambda tp, v, tb: ERRORS.append("%s: %s" % (tp.__name__, v))   # PyQt calls it for slot errors


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def top(name):
    for w in QApplication.topLevelWidgets():
        if not sip.isdeleted(w) and w.objectName() == name and w.isVisible():
            return w
    return None


def answer(name, fn, seconds=6.0):
    end = time.monotonic() + seconds

    def poll():
        w = top(name)
        if w is not None:
            spin(120)
            fn(w)
            return
        if time.monotonic() < end:
            QTimer.singleShot(60, poll)
        else:
            print("FAIL no window %s appeared" % name)
    QTimer.singleShot(60, poll)


def close_messages():
    for m in A.live_dialogs():
        if m.objectName() == "message" and m.isVisible():
            m.press("ok")
    spin(100)


qa, A = appmod.build(scale_factor=2.0)
A.set_theme("dark")
P = A.open_props("advanced")
spin(300)


def open_startup():
    P.findChild(QPushButton, "btn_startup").click()
    until(lambda: top("startup") is not None)
    S = top("startup")
    until(lambda: S.state is not None and S.default.isEnabled() and S.clock is not None)
    return S


# --------------------------------------------------------------------------- the UTC switch
def utc_switch():
    S = open_startup()
    t.ok(S.rtc_local.isChecked(), "start: hardware clock in local time (stand-in timedated)")
    S.rtc_utc.setChecked(True)
    t.ok(S.isVisible(), "ticking UTC does not close the dialog")
    answer("clockWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: any("now keeps UTC" in m[1] for m in A.messages), 10), "UTC set: the .reg reminder")
    spin(300)
    t.ok(S.isVisible() and top("startup") is S, "UTC set: the Startup dialog stays open (its .reg button is the next step)")
    t.ok(S.reg_btn.isEnabled() and S.status.text() == getattr(startup, "UTC_NOW", "?"), "the status line points at Save registry file",
         S.status.text())
    t.eq(S.clock_change(), None, "the new mode is the starting point now (OK changes nothing more)")
    close_messages()
    if top("startup") is S:
        S.ok()
    t.ok(until(lambda: top("startup") is None), "OK then closes it")
    # back to local time: closes at once, as before
    S = open_startup()
    S.rtc_local.setChecked(True)
    answer("clockWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: top("startup") is None, 10), "local time set: the dialog closes")
    # UTC together with a boot change: stays open, the boot menu read again
    S = open_startup()
    S.list_time.setValue(S.list_time.value() + 3)
    S.rtc_utc.setChecked(True)
    answer("bootWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: any(m[1].startswith("The boot menu was rebuilt") for m in A.messages), 15), "boot change made")
    t.ok(until(lambda: S.state is not None and S.changed() == {} and S.status.text() == getattr(startup, "UTC_NOW", "?"), 10)
         and S.isVisible(), "UTC + boot change: stays open, the new boot menu is the starting point",
         (S.isVisible(), S.changed() if S.state else None, S.status.text()))
    close_messages()
    S = top("startup") or open_startup()
    S.rtc_local.setChecked(True)
    answer("clockWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: top("startup") is None, 10), "back to local time")
    close_messages()
    # a closed password window (the helper answers Dismissed) is said, the dialog stays
    FX.polkit(boot="dismissed")
    S = open_startup()
    S.list_time.setValue(S.list_time.value() + 1)
    answer("bootWarning", lambda w: w.go.click())
    S.ok()
    t.ok(until(lambda: S.status.text() == getattr(startup, "NOT_ASKED", "?"), 10) and S.isVisible(),
         "boot change, password window closed: 'Nothing was changed' in the dialog", S.status.text())
    FX.polkit()
    S.reject()
    spin(200)


# --------------------------------------------------------------------------- late callbacks
def late_callbacks():
    global P
    ERRORS.clear()
    # Startup deleted while the clock call still waits for polkit
    S = A.make("startup", P)
    S.show()
    until(lambda: S.clock is not None)
    keep = A.timedated.set_local_rtc
    A.timedated.set_local_rtc = lambda local: time.sleep(0.6)
    try:
        S.set_clock(False, then=lambda: None)
        sip.delete(S)
        spin(1200)
    finally:
        A.timedated.set_local_rtc = keep
    t.eq(ERRORS, [], "Startup deleted during the clock call: no error in the late callback")
    t.ok("clock" in getattr(ui.Job, "dropped", []), "its result was dropped")
    # System Properties closed while the backups are read
    keep_status = props.restore.status
    props.restore.status = lambda *a, **k: (time.sleep(0.6), keep_status(*a, **k))[1]
    try:
        P.show_tab("protection")
        P.refresh_protection()
        P.close()
        until(lambda: A.props is None)
        spin(1300)
    finally:
        props.restore.status = keep_status
    t.eq(ERRORS, [], "System Properties closed during the backups read: no error in the late callback")
    t.ok("backups" in getattr(ui.Job, "dropped", []), "its result was dropped")
    # a profile size counted after the User Profiles dialog is gone
    keep_du = sysinfo.du
    sysinfo.du = lambda path, timeout=300: (time.sleep(0.5), 1234)[1]
    try:
        P = A.open_props("advanced")
        spin(200)
        D = A.make("profiles", P)
        D.show()
        spin(50)
        sip.delete(D)
        spin(1000)
    finally:
        sysinfo.du = keep_du
    t.eq(ERRORS, [], "User Profiles deleted while sizes are counted: no error")


# --------------------------------------------------------------------------- access keys
MN = re.compile(r"&[^&\s]")


def mnemonic(text):
    return bool(MN.search(text.replace("&&", "")))


def buddies():
    seen = []

    def check(w):
        for lab in w.findChildren(QLabel):
            if mnemonic(lab.text()):
                seen.append(lab.text())
                t.ok(lab.buddy() is not None, "label %r has a buddy" % lab.text())
    P.show_tab("name")
    check(P)
    for kind in ("env", "startup", "performance", "profiles"):
        D = A.make(kind, P)
        D.show()
        spin(300)
        check(D)
        if kind == "env":
            e = envdlg.EditVar(A.look, D, "user", "X", "y", set())
            check(e)
            e.reject()
        if kind == "performance":
            v = perf.VirtualMemory(A.look, D, D.swap)
            check(v)
            v.reject()
        D.reject()
    d = props.NameChanges(A.look, P, A, sysinfo.computer())
    d.show()
    check(d)
    answer("dnsSuffix", lambda w: (check(w), w.reject()))
    d.more()
    d.reject()
    t.ok(len(seen) >= 8, "all the access-key labels were looked at", seen)


def ampersands():
    def img(lab):
        lab.setFixedSize(A.look.px(260), A.look.px(20))                 # the same size: only the drawn text differs
        lab.show()
        spin(60)
        return lab.grab().toImage()
    a, b = img(ui.label("Tom & Jerry")), img(ui.label("Tom  Jerry"))
    t.ok(a != b, "a label without a buddy shows a typed '&' (a name, a path, a value)")
    field = QLineEdit()
    c = ui.label("&Default operating system:")
    c.setBuddy(field)
    c = img(c)
    d = img(ui.label("Default operating system:"))
    t.ok(c == d, "a label with a buddy: its access-key '&' is not drawn (no Alt held)")
    keep = envdlg.user_name
    envdlg.user_name = lambda: "tom&jerry"
    try:
        E = envdlg.EnvVars(A.look, P, A)
        titles = [g.title() for g in E.findChildren(ui.QGroupBox)]
        t.ok(any(x.endswith("tom&&jerry") for x in titles), "a user name with '&' is escaped in the group title", titles)
        E.reject()
    finally:
        envdlg.user_name = keep


# --------------------------------------------------------------------------- fonts, looks
def lum(c):
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c.red()) + 0.7152 * ch(c.green()) + 0.0722 * ch(c.blue())


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def looks_and_fonts():
    asked = []
    keep = icons.fonts.family
    icons.fonts.family = lambda role: (asked.append(role), keep(role))[1]
    try:
        icons.image("question", 32)
    finally:
        icons.fonts.family = keep
    t.ok("ui" in asked, "the question icon's '?' uses the shell's UI font role", asked)
    src = "".join(open(os.path.join(guienv.ROOT, f)).read() for f in os.listdir(guienv.ROOT) if f.endswith(".py"))
    t.ok("Arial" not in src and "DejaVu Sans Mono" not in src, "no fixed font family in the app's code")
    t.ok(('"%s"' % (keep("mono") or "monospace")) in A.look.qss(), "monospace texts use the shell's mono role")
    for mode in ("dark", "light"):
        tab = looks.table(mode)
        im = icons.image("computer", 64, tab)
        edge = QColor(im.pixel(4, 26))
        t.ok(contrast(edge, QColor(tab["page"])) >= 3.0, "%s: the monitor's outline reads on the page (3:1)" % mode,
             (edge.name(), tab["page"], round(contrast(edge, QColor(tab["page"])), 2)))
    # a live switch redraws the drawn icons
    P.show_tab("name")
    spin(200)
    lab = [x for x in P.findChildren(QLabel) if x.property("nfuaIcon") == "computer"]
    t.ok(lab, "the Computer Name tab has the drawn computer icon")
    A.set_theme("light")
    spin(400)
    want = icons.pixmap("computer", int(lab[0].property("nfuaIconPx"))).toImage()
    t.ok(lab[0].pixmap().toImage() == want, "Dark -> Light: the computer icon is redrawn in the light colours")
    A.set_theme("dark")
    spin(400)
    want = icons.pixmap("computer", int(lab[0].property("nfuaIconPx"))).toImage()
    t.ok(lab[0].pixmap().toImage() == want, "Light -> Dark: and back")
    w = ui.Warning(A.look, P, "x", "heading", "text", name="probeWarning")
    w.show()
    spin(100)
    A.set_theme("light")
    spin(300)
    wl = [x for x in w.findChildren(QLabel) if x.property("nfuaIcon") == "warning"][0]
    t.ok(wl.pixmap().toImage() == icons.pixmap("warning", int(wl.property("nfuaIconPx"))).toImage(),
         "an open warning's icon follows the switch too")
    w.reject()
    A.set_theme("dark")


for fn in (utc_switch, late_callbacks, buddies, ampersands, looks_and_fonts):
    t.section(fn)
t.eq(ERRORS, [], "no error reached a slot in the whole run")
for w in QApplication.topLevelWidgets():
    if not sip.isdeleted(w):
        w.close()
spin(200)
guienv.finish(t)
rc = t.finish()
sys.stdout.flush()
os._exit(rc)
