"""Wave B2 polish, inside tests/sandbox.sh on a 1366x768 screen at 100 % (REGEDIT_SCREEN /
REGEDIT_SCALE): every window and dialog fits the work area (X5), labels with a mnemonic have a
buddy and dynamic menu text keeps its "&" (X3), no fixed font family in the code (X2).
Never touches :0, the real settings or the real theme file."""

import os
import re
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
W = os.environ["W"]
os.environ["NFUA_REGEDIT_JOURNAL"] = os.path.join(W, "polish-journal.jsonl")
os.environ["NFUA_SHELL_THEME"] = "light"

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-regedit")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402
import guards   # noqa: E402
import registry as R   # noqa: E402

t = Checks("polish")
XF = (R.HKCU, "Software", "Xfce")
TT = XF + ("regedit-test", "types")
MNEMONIC = re.compile(r"(?<!&)&(?!&)")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


qa, win = app.build(scale_factor=1)
win.show()
t.ok(until(lambda: win.isVisible()), "window up")
spin(300)
avail = QApplication.primaryScreen().availableGeometry()
t.ok(avail.width() <= 1366 and avail.height() <= 768, "work area is the small screen", (avail.width(), avail.height()))


def fits(w, what):
    spin(200)
    fg = w.frameGeometry()
    t.ok(fg.width() <= avail.width() and fg.height() <= avail.height() and avail.contains(fg),
         "X5 %s fits 1366x768 at 100 %%" % what, (fg.x(), fg.y(), fg.width(), fg.height()))


def buddies(w, what):
    bad = [lab.text() for lab in w.findChildren(QLabel)
           if MNEMONIC.search(lab.text().replace("&&", "")) and lab.textFormat().name != "RichText"
           and lab.buddy() is None]
    t.ok(not bad, "X3 %s: every label with a mnemonic has a buddy" % what, bad)


fits(win, "main window (no saved size)")

win.go(TT)
spin(200)
for name in ("a_string", "an_int", "a_bool"):
    dlg = win.edit_dialog(name)
    t.ok(dlg is not None, "edit box for %s" % name)
    if dlg is None:
        continue
    dlg.show()
    fits(dlg, "edit box %s" % name)
    buddies(dlg, "edit box %s" % name)
    dlg.reject()

for what, dlg in (("Find", dialogs.FindDialog(win, win.look, {})),
                  ("Add to Favorites", dialogs.AddFavorite(win, win.look, "types")),
                  ("Remove Favorites", dialogs.RemoveFavorites(win, win.look, ["one & two", "three"])),
                  ("Changes", dialogs.ChangesDialog(win, win.look, R.journal_read(), lambda _d: None)),
                  ("Import preview", dialogs.ImportPreview(win, win.look, [
                      {"path": "HKEY_CURRENT_USER\\Software\\Xfce\\regedit-test\\types\\deep\\deeper\\deepest",
                       "name": "value_%d" % i, "old": "s:'%s'" % ("x" * 120), "new": "s:'y'", "note": ""}
                      for i in range(200)], "big-export.reg"))):
    dlg.show()
    fits(dlg, what)
    buddies(dlg, what)
    dlg.reject()

seen_about = []


def check_about_fit():
    w = QApplication.activeModalWidget()
    if w is not None and w.objectName() == "nfuaAboutDialog" and w.isVisible():
        seen_about.append(w.windowTitle())
        fits(w, "About Registry Editor")
        w.accept()
        return
    QTimer.singleShot(40, check_about_fit)


QTimer.singleShot(40, check_about_fit)
win.about()
t.eq(seen_about, ["About Registry Editor"], "About dialog fits 1366x768")

rule = guards.rule_for("xfconf:xfce4-keyboard-shortcuts/commands/custom/<Super>r")
m = dialogs.Message(win, "Edit Value", "Changing <Super>r can break the setup. Are you sure?", "danger", win.look,
                    (("&Export key first...", "export"), ("Yes", "yes"), ("No", "no")),
                    detail=rule.text() + "\n\n" + rule.text(), default="no", confirm_word="<Super>r")
m.show()
fits(m, "red warning with a typed name")
details = [lab for lab in m.findChildren(QLabel) if lab.objectName() == "detail"]
t.ok(details and details[0].textFormat().name == "PlainText" and "<Super>Tab" in details[0].text(),
     "X3 the warning's detail is plain text (<Super>Tab stays text)")
m.reject()

# ---- X3: a favorite named with "&" stays that text in the Favorites menu
t.eq(win.add_favorite("Tom & Jerry"), "Tom & Jerry", "favorite with & added")
texts = [a.text() for a in win.fav_menu.actions()]
t.ok("Tom && Jerry" in texts, "X3 the menu entry escapes & (shows 'Tom & Jerry', no mnemonic)", texts)
win.remove_favorites(["Tom & Jerry"])

# ---- X2: fonts only by role, never a fixed family literal in the code
src = {}
for fn in sorted(os.listdir(HERE)):
    if fn.endswith(".py"):
        with open(os.path.join(HERE, fn)) as f:
            src[fn] = f.read()
lit = [(fn, m.group(0)) for fn, s in src.items() for m in re.finditer(r'QFont\(\s*"[^"]+"', s)]
t.ok(not lit, "X2 no QFont(\"<family>\") literal (fonts.family(role) instead)", lit)
fam = "Ari" + "al"
t.ok(not [fn for fn, s in src.items() if fam in s], "X2 no fixed UI font family name in the code")
import icons   # noqa: E402
from nfua_common import fonts   # noqa: E402
t.eq(icons._ui_family(), fonts.family("ui"), "value marks use the ui font role")

win.close()
from nfua_common.qt import leave   # noqa: E402
leave.leave(t.finish())            # through os._exit: no PyQt teardown crash at exit
