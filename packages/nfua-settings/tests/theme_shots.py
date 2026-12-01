#!/usr/bin/env python3
"""Pictures of every page and window of Settings with fixed content, to prove a change of the
colour code leaves a look untouched (the Explorer's method, notes/theme-mode.md).

    theme_shots.py <dir>            save the pictures into <dir> (through the hidden harness)
    theme_shots.py --compare A B    compare two such folders file by file (no screen needed)

Run it from a `git archive` copy of the old commit and from the working tree with the SAME
sandbox folder name, never two at once. The mode is the harness's (pinned dark; a light pass
sets NFUA_SHELL_THEME=light). Uses only what the window had before the theme work, so it runs
on old code too.
"""
import os
import sys

if len(sys.argv) >= 4 and sys.argv[1] == "--compare":
    from PyQt6.QtGui import QImage
    a, b = sys.argv[2], sys.argv[3]
    na, nb = sorted(os.listdir(a)), sorted(os.listdir(b))
    differ = [n for n in na if n in nb and QImage(os.path.join(a, n)) != QImage(os.path.join(b, n))]
    only = sorted(set(na) ^ set(nb))
    for n in differ:
        print("DIFFERS", n)
    for n in only:
        print("ONLY IN ONE", n)
    print("%d pictures, %d differ, %d only in one folder" % (len(set(na) & set(nb)), len(differ), len(only)))
    sys.exit(1 if differ or only else 0)

OUT = os.path.abspath(sys.argv[1])
W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import pwd  # noqa: E402
import shutil  # noqa: E402
real_conf = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "fontconfig", "fonts.conf")
cfg = os.environ.get("XDG_CONFIG_HOME") or os.environ["HOME"] + "/.config"
if os.path.isfile(real_conf):                     # the session's font rendering, before Qt starts
    os.makedirs(cfg + "/fontconfig", exist_ok=True)
    shutil.copyfile(real_conf, cfg + "/fontconfig/fonts.conf")
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_mouse(W)
from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QEnterEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QComboBox  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402

os.makedirs(OUT, exist_ok=True)
count = 0


def shot(widget, name):
    global count
    QApplication.processEvents()
    widget.grab().save(os.path.join(OUT, name + ".png"))
    count += 1


def hover(w, on=True):
    if on:
        p = QPointF(5, 5)
        QApplication.sendEvent(w, QEnterEvent(p, p, p))
    else:
        QApplication.sendEvent(w, QEvent(QEvent.Type.Leave))


qapp = appmod.make_app()
qapp.setCursorFlashTime(0)
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
QTest.qWait(300)
shot(win, "00-home")
hover(win.tiles[1])
shot(win, "00-home-tile-hover")
hover(win.tiles[1], False)
win.home_search.setFocus()
win.home_search.setText("mouse")
win._search(win.home_search, "mouse")
shot(win, "00-home-search")
win._hide_results()
win.setFocus()
for cat in reg.categories:
    for p in cat.pages:
        win.open_page(p.id)
        QTest.qWait(250)
        for _ in range(100):                                # pages that read in the background: until they are done
            if not any(getattr(sys.modules.get(m), "_threads", None) for m in ("storagepage", "networkpage", "brightnesspage", "soundpage", "displaypage")):
                break
            QTest.qWait(100)
        QTest.qWait(250)
        shot(win, "page-%s" % p.id)
        shot(win.page_scroll.widget(), "body-%s" % p.id)
        if p.id == "taskbar":                               # states that pages do not show by themselves
            hover(win.home_row)
            shot(win.nav, "state-nav-hover")
            hover(win.home_row, False)
            said = 0
            for iw in win.item_widgets:
                if getattr(iw, "msg", None) is not None and said < 2:
                    iw.say("Saved." if said == 0 else "The change did not stick (value is still 3).", ok=said == 0)
                    said += 1
            shot(win.page_scroll.widget(), "state-messages")
            combos = [c for c in win.findChildren(QComboBox) if c.isVisible()]
            if combos:
                combos[0].showPopup()
                QTest.qWait(250)
                shot(combos[0].view().window(), "state-dropdown-list")
                combos[0].hidePopup()
                QTest.qWait(100)
            win.nav_search.setFocus()
            win.nav_search.setText("clock")
            win._search(win.nav_search, "clock")
            shot(win, "state-nav-search")
            win._hide_results()
            win.setFocus()
        if p.id == "colours":
            ctl = win.widget_for("colour-mode")
            w = ctl.control if ctl is not None else None
            if w is not None and hasattr(w, "choice"):
                w.choice.setCurrentIndex(w.choice.findData("custom"))
                w._chosen("custom")
                QTest.qWait(150)
                shot(win.page_scroll.widget(), "state-colours-custom")
win.close()

# ---------------------------------------------------------------- the classic windows
import classic  # noqa: E402
import mouseprops  # noqa: E402
if hasattr(appmod, "look"):                          # as classic.make_app / mouseprops.make_app do
    appmod.look.start(qapp, sheet="", palette=True)
else:
    qapp.setStyleSheet("")
    qapp.setPalette(appmod.widgets.dark_palette())
sysw = classic.SystemWindow()
sysw.resize(900, 640)
sysw.show()
QTest.qWait(400)
shot(sysw, "classic-system")
for key, link in list(sysw.links.items())[:1]:
    hover(link)
    shot(sysw, "classic-system-link-hover")
    hover(link, False)
sysw.close()
for tab in mouseprops.TABS:
    mw = mouseprops.MouseWindow(tab)
    mw.show()
    QTest.qWait(400)
    shot(mw, "classic-mouse-%s" % tab)
    mw.close()
for w_ in QApplication.topLevelWidgets():
    w_.close()
    w_.deleteLater()
win = sysw = mw = None
QTest.qWait(150)
print("theme shots: %d pictures in %s" % (count, OUT))
try:
    from nfua_common.qt import leave
    leave.leave(0)
except ImportError:
    sys.exit(0)
