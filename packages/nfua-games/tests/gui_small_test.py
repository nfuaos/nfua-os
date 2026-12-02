"""X5: the Game Library on a hidden 1366x768 screen at 100 % with the stand-in libraries: the main
window opens inside the work area and its minimum fits, and so do Settings, Connect your
library, the install window, the Play question and the Uninstall question (with a long game
name). Nothing starts: no program runs."""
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

P = fixtures.build(os.path.join(W, "lib-small"))
fixtures.apply(P)

from nfua_common import config, scale  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-games")
from nfua_games import store  # noqa: E402
from nfua_games.ui import app as appmod  # noqa: E402

config.merge_write(store.settings_path(), {"theme": "dark"})
t = Checks("gui-small")
sh = appmod.Shell(scale_factor=1)
qa = sh.app
win = sh.win
win.worker.sync = True
win.loader.sync = True
sh.show("")


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


spin(500)
area = qa.primaryScreen().availableGeometry()
t.ok(area.width() <= 1366 and area.height() <= 768, "the hidden screen is 1366x768", (area.width(), area.height()))


def fits(what, w, shown=True):
    spin(80)
    ms = w.minimumSizeHint().expandedTo(w.minimumSize())
    t.ok(ms.width() <= area.width() and ms.height() <= area.height(),
         "%s: minimum %dx%d fits %dx%d" % (what, ms.width(), ms.height(), area.width(), area.height()))
    if shown:
        f = w.frameGeometry()
        t.ok(area.contains(f.topLeft()) and f.right() <= area.right() + 1 and f.bottom() <= area.bottom() + 1,
             "%s: shown inside the work area (%d,%d %dx%d)" % (what, f.x(), f.y(), f.width(), f.height()))


t.eq(win.lk.s, 1.0, "draws at 100 %")
fits("main window", win)
t.ok(win.search.width() >= win.lk.px(160), "the search box keeps at least 160 px", win.search.width())
dlg = win.open_settings()
fits("Settings", dlg)
dlg.close()
win.connect_steam()
fits("Connect your library", win.connect_dlg)
win.connect_dlg.close()
from nfua_games.ui.installer import InstallWindow, PendingSteamPlayDialog, PlayDialog, UninstallDialog  # noqa: E402
iw = InstallWindow(win.lk, parent=win, choose=True)
from nfua_games.ui import places  # noqa: E402
places.remember(iw, "installer", (win.lk.px(680), win.lk.px(520)))
iw.show()
fits("install window", iw)
iw.close()
long_game = {"id": "local:long", "name": "A Game With A Really Long Name: The Definitive Anniversary Edition Remastered",
             "source": "local"}
pd = PlayDialog(win.lk, long_game, win)
pd.show()
fits("Play question", pd)
drawn = pd.band.drawn_text()
t.ok(drawn.endswith("\u2026") and len(drawn) < len(pd.band.text) and pd.band.toolTip() == pd.band.text,
     "a long game name in the band is cut with … (whole name in the tooltip)", drawn)
from PyQt6.QtCore import Qt  # noqa: E402
from nfua_games.ui import installer as inst  # noqa: E402
labs = [inst._dim("<b>Bold</b> & Brave.exe"), inst._heading(win.lk, "<b>Bold</b> & Brave")]
t.ok(all(x.textFormat() == Qt.TextFormat.PlainText for x in labs), "dialog labels: game and file names as plain text",
     [x.textFormat() for x in labs])
pd.close()
ppd = PendingSteamPlayDialog(win.lk, long_game,
                             {"running": [("100", "Alpha Strike")], "downloads": [("620", "Big Download")]}, win)
ppd.show()
fits("Pending Steam play dialog", ppd)
ppd.close()
try:
    from nfua_games.setup import uninstall
    games = [g for g in win.lib["games"] if g.get("source") == "local"]
    pl = None
    for g in games:
        try:
            pl = uninstall.plan(g)
            game = dict(g, name=long_game["name"])
            break
        except uninstall.Refused:
            continue
    if pl is not None:
        ud = UninstallDialog(win.lk, game, pl, win)
        ud.show()
        fits("Uninstall question", ud)
        ud.close()
    else:
        print("NOT TESTED: no removable stand-in game for the Uninstall question")
except ImportError as e:
    print("NOT TESTED: %s" % e)
win.close()
testing.qt_exit(t, app=qa)
