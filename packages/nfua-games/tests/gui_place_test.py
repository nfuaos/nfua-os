"""The Game Library's windows reopen where they were left (hidden 4K screen at 200 % with a window manager):
the main window, the install window, Settings and Connect your Steam library. Per window: the
first open lies inside the work area; moved + resized + closed + opened again = the same place
and size; a saved place off every screen comes back inside the work area. Questions (Uninstall)
are not remembered."""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
W = os.environ["W"]
import fixtures  # noqa: E402
import pebuild as B  # noqa: E402

P = fixtures.build(os.path.join(W, "lib-place"))
fixtures.apply(P)

from nfua_common import config, scale, winstate  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-games")
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from nfua_games.ui import app as appmod, places  # noqa: E402

t = Checks("gui-place")
sh = appmod.Shell(scale_factor=2)
qa = sh.app
win = sh.win
win.worker.sync = True
win.loader.sync = True
PROG = B.write(os.path.join(W, "prog.exe"), B.pe(64, {"ProductName": "Place Test"}))


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def area():
    return QGuiApplication.primaryScreen().availableGeometry()


def inside(w, slack=4):
    a, f = area(), w.frameGeometry()
    return (f.left() >= a.left() - slack and f.top() >= a.top() - slack and f.right() <= a.right() + slack
            and f.bottom() <= a.bottom() + slack)


def stored(key):
    return (config.read(places.file_path()) or {}).get(key)


def check(name, key, opener, closer):
    w = opener()
    spin(400)
    t.ok(w.isVisible() and inside(w), "%s: the first open lies inside the work area" % name,
         (w.frameGeometry(), area()))
    a = area()
    x, y = a.left() + win.lk.px(60), a.top() + win.lk.px(40)
    nw, nh = w.width() + win.lk.px(50), w.height() + win.lk.px(30)
    w.resize(nw, nh)
    w.move(x, y)
    spin(400)
    got = (w.x(), w.y(), w.width(), w.height())
    closer(w)
    spin(300)
    t.ok(stored(key) is not None, "%s: its place is saved on close" % name)
    w2 = opener()
    spin(400)
    back = (w2.x(), w2.y(), w2.width(), w2.height())
    t.ok(all(abs(a_ - b_) <= 2 for a_, b_ in zip(back, got)), "%s: opened again at the same place and size" % name,
         (got, back))
    closer(w2)
    spin(200)
    config.merge_write(places.file_path(), {key: winstate.pack(40000, 30000, nw, nh, False)})
    w3 = opener()
    spin(400)
    t.ok(inside(w3), "%s: a saved place off every screen comes back inside" % name, w3.frameGeometry())
    closer(w3)
    spin(200)


def main_window():
    def opener():
        sh.show("")
        return sh.win

    def closer(w):
        w.hide()

    check("main window", "main", opener, closer)
    # a new window of the next start (a new Shell) takes the saved place too
    sh.show("")
    spin(300)
    win.resize(win.lk.px(1300), win.lk.px(800))
    a = area()
    win.move(a.left() + win.lk.px(30), a.top() + win.lk.px(20))
    spin(300)
    saved = (win.x(), win.y(), win.width(), win.height())
    win.hide()
    spin(200)
    from nfua_games.ui.window import LibraryWindow
    w2 = LibraryWindow(win.lk, sh.follow)
    places.remember(w2, "main", (win.lk.px(1480), win.lk.px(920)))
    w2.show()
    spin(400)
    t.ok(all(abs(a_ - b_) <= 2 for a_, b_ in zip((w2.x(), w2.y(), w2.width(), w2.height()), saved)),
         "the next start: the main window where it was left", ((w2.x(), w2.y(), w2.width(), w2.height()), saved,
                                                                stored("main")))
    w2.hide()
    sh.show("")
    spin(200)


def dialogs():
    check("install window", "installer", lambda: win.open_installer(PROG), lambda w: w.close())
    check("Settings", "settings", win.open_settings, lambda w: w.close())
    check("Connect your Steam library", "connect", win.connect_steam, lambda w: w.close())


def questions_centred():
    from nfua_games.ui.installer import UninstallDialog
    d = UninstallDialog(win.lk, {"name": "X"}, {"trash": ["/x"], "keeps": []}, win)
    d.show()
    spin(200)
    t.ok(not hasattr(d, "place_saver"), "a question (Uninstall) is not remembered")
    d.reject()
    spin(100)
    t.ok("uninstall" not in (config.read(places.file_path()) or {}), "... nothing saved for it")


for fn in (main_window, dialogs, questions_centred):
    t.section(fn)
from nfua_common.qt import leave  # noqa: E402
leave.leave(t.finish())
