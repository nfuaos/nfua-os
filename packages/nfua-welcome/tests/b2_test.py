"""Wave B2 checks of the Welcome window on a private hidden 1366x768 screen at 100 % (run through
nfua_hidden --screen 1366x768 --scale 1), in the fenced fake world with stand-ins:

* X3: a '&' in a component's, a bundle's or a switcher's name shows as typed (check boxes escape
  it, labels without a buddy draw it), a label with a buddy keeps its access key, and no page has
  two controls with the same access key (Alt+U was on Move up and on the sign-in default tick);
* X5: on 1366x768 at 100 % the step bar, the column, every step's page and the bottom buttons fit
  inside the screen, the pages scroll instead of cutting off, and What Finish will do fits too.

    b2_test.py
Never touches :0, the real home, the real keyboard or the real look."""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
os.environ["NFUA_SHELL_THEME"] = "dark"

from nfua_welcome import wire   # noqa: E402,F401
from nfua_common import automation, scale, testing   # noqa: E402

testing.require_harness()
import world   # noqa: E402

world.check_harness()
BEFORE = world.fingerprint()
for k in automation.keys():
    del os.environ[k]
INSTALL = {"components": [{"id": "fc", "name": "Fonts & codecs", "state": "not installed", "detail": ""},
                          {"id": "rd", "name": "R & D tools", "state": "installed", "detail": ""},
                          {"id": "qa", "name": "Q & A", "state": "not available", "detail": "A & B missing"}],
           "bundles": [{"id": "pv", "name": "Photos & video", "parts": ["apt:x", "fc"]}]}
SWITCH = "[Desktop Entry]\nType=Application\nName=Tom & Jerry layout switch\nExec=/opt/x/tj-layout\n"
W1 = world.World(install=INSTALL, autostart={"tj.desktop": SWITCH},
                 network={"running": True, "state": "disconnected", "connectivity": "none",
                          "wifi_available": True, "wifi_enabled": True,
                          "networks": [{"in_use": False, "ssid": "Cafe & Tea", "signal": 80, "security": "WPA2"}]},
                 studio={"presets": ["NFUA default"], "parts": {"mode": {"apps": "dark", "shell": "dark"},
                                                                 "frames": {"accent_color": "#0078d7"},
                                                                 "taskbar": {"accent": False}},
                         "applied": []}).apply()
world.clear_home_state()
scale.qt_scaling_off("nfua-welcome")

from PyQt6.QtCore import QEventLoop, QPoint, QRect, Qt, QTimer   # noqa: E402
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QLabel, QPushButton,   # noqa: E402
                             QScrollArea, QTextEdit)

from nfua_common.qt import accesskeys   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
from nfua_welcome.ui import app as appmod   # noqa: E402

t = Checks("b2")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


app, win = appmod.build(first_sign_in=True)
win.showFullScreen()
until(lambda: win.painted and all(win.ready.values()), 30)
t.ok(win.painted and all(win.ready.values()), "the window is painted and all three steps are read")
t.eq(sorted(win.style_cards), ["classic", "modern"], "only Classic Desktop and Modern Centered cards exist")
t.ok(not hasattr(win, "preset"), "Studio preset dropdown removed")

# ---------------------------------------------------------------- X3
boxes = {cb.accessibleName(): cb for cb in win.findChildren(QCheckBox) if cb.accessibleName()}
for name in ("Photos & video", "Fonts & codecs", "R & D tools", "Q & A"):
    cb = boxes.get(name)
    t.ok(cb is not None and accesskeys.plain(cb.text()).startswith(name),
         "the check box shows %r as typed (text %r)" % (name, cb.text() if cb else None))
t.eq(accesskeys.plain(boxes["Q & A"].text()), "Q & A (not available: A & B missing)",
     "a not-available component's reason keeps its '&' too")
t.eq(accesskeys.plain(boxes["R & D tools"].text()), "R & D tools (installed)", "and an installed one's")


def look_same(a, b):
    la, lb = QLabel(a), QLabel(b)
    for lab in (la, lb):
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lab.resize(200, 30)
    return la.grab().toImage() == lb.grab().toImage()


t.ok(not look_same("Tom & Jerry", "Tom  Jerry"), "a label without a buddy draws its '&' (the library style hid it)")
t.ok(look_same("Tom & Jerry", "Tom & Jerry"), "(the picture comparison itself is stable)")
t.ok("Tom & Jerry layout switch" in win.kb_note.text() and win.kb_note.textFormat() == Qt.TextFormat.PlainText,
     "the other switcher's name is in the note as plain text")
t.ok(win.kb_info_btn.isVisibleTo(win.pages.widget(1)) and not win.kb_note.isVisibleTo(win.pages.widget(1)),
     "autostart note is tucked behind subtle info icon until clicked")
t.eq(win.kb_switch_label.buddy(), win.kb_switch, "the '&Switch layouts with:' label keeps its buddy")
buddy = QLabel("&Switch")
buddy.setBuddy(win.kb_search)
buddy.resize(200, 30)
plain = QLabel("Switch")
plain.resize(200, 30)
t.ok(buddy.grab().toImage() == plain.grab().toImage(),
     "a label with a buddy still draws its access key the classic way (no '&', underline only with Alt)")


def keys_of(widgets):
    out = []
    for w in widgets:
        txt = w.text() if hasattr(w, "text") else ""
        if isinstance(w, QLabel) and w.buddy() is None:
            continue
        k = txt.replace("&&", "")
        i = k.find("&")
        if i >= 0 and i + 1 < len(k):
            out.append((k[i + 1].lower(), txt))
    return out


bottom = [win.back_btn, win.skip_btn, win.next_btn]
for i in range(4):
    page = win.pages.widget(i)
    ws = [w for w in page.findChildren(QAbstractButton) + page.findChildren(QLabel)] + bottom
    ks = keys_of(ws)
    seen, dup = {}, []
    for k, txt in ks:
        if k in seen and seen[k] != txt:
            dup.append((k, seen[k], txt))
        seen.setdefault(k, txt)
    t.eq(dup, [], "step %d: every access key is used once (%s)" % (i + 1, ", ".join(sorted(seen))))
t.ok("&d" in win.kb_system.text().lower(), "the sign-in default tick now has Alt+D (Alt+U is Move up)")

# ---------------------------------------------------------------- X5 (1366x768 at 100 %)
g = win.geometry()
t.eq((g.width(), g.height()), (1366, 768), "full screen on the 1366x768 screen")
t.eq(win.pages.parentWidget().width(), 780, "the content column is 780 px at 100 %")
screen = QRect(0, 0, 1366, 768)


def inside(w, what):
    tl = w.mapTo(win, QPoint(0, 0))
    r = QRect(tl, w.size())
    t.ok(w.isVisible() and screen.contains(r), "%s fits (%d,%d %dx%d)" % (what, r.x(), r.y(), r.width(), r.height()))


for i, name in enumerate(("Internet", "Keyboard", "Look", "Components")):
    win.go(i)
    spin(150)
    for w, what in ((win.hello, "the greeting"), (win.skip_all_btn, "Skip setup"), (win.title, "the heading"),
                    (win.sub, "the line under it"), (win.pages, "the page"), (win.back_btn, "Back"),
                    (win.skip_btn, "Skip this step"), (win.next_btn, "Next / Finish"),
                    (win.plan_btn, "What Finish will do")):
        inside(w, "%s: %s" % (name, what))
    for lb in win.step_labels:
        inside(lb, "%s: the step bar's %r" % (name, lb.text()))
    page = win.pages.currentWidget()
    t.ok(isinstance(page, QScrollArea) and page.height() >= 200,
         "%s: the page scrolls inside %d px (nothing cut off)" % (name, page.height()))
    inner = page.widget()
    t.ok(inner.height() <= page.viewport().height() or page.verticalScrollBar().maximum() > 0,
         "%s: content taller than the page can be scrolled to" % name)
    for w in inner.findChildren(QPushButton) + inner.findChildren(QCheckBox):
        if w.isVisible():
            t.ok(w.mapTo(inner, QPoint(0, 0)).x() + w.width() <= inner.width() + 1,
                 "%s: %r is not cut off on the right" % (name, accesskeys.plain(w.text())))
# ---------------------------------------------------------------- X4 (a live Dark -> Light switch)
win.go(2)
spin(150)
tile = win.tiles["dark"]
before = tile.grab().toImage()
f = app._welcome_follow
f.set_pin("light")
f.apply(True)
spin(200)
after = tile.grab().toImage()
t.ok(before != after, "a drawn tile repaints with the new mode's colours")
t.eq(after.pixelColor(6, 6).name(), appmod.look.C["tile"], "its background is the light tile colour now")
t.eq(appmod.look.C["stage"], appmod.look.OWN["light"]["stage"], "the window's colours are the light ones")
f.set_pin("follow")
f.apply(True)
spin(100)
win.go(3)
win.show_plan()
dlg = win.plan_dialog
spin(300)
fg = dlg.frameGeometry()
t.ok(fg.width() <= 1366 and fg.height() <= 768, "What Finish will do fits (%dx%d)" % (fg.width(), fg.height()))
t.ok(dlg.findChild(QTextEdit) is not None, "with its plan text")
dlg.reject()
win.close()

world.clear_home_state()
t.eq(world.fingerprint(), BEFORE, "the real keyboard settings, Studio files and Welcome marker are unchanged")
testing.qt_exit(t)
