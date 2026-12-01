#!/usr/bin/env python3
"""Default apps by file type / by protocol (defaultsby.py) on a private screen.

A throwaway world: HOME, XDG_CONFIG_HOME and XDG_DATA_HOME in the sandbox, XDG_DATA_DIRS = a sandbox
folder holding the system's MIME database (read only, linked) and stand-in desktop entries; the
choice is written by the real `xdg-mime` into the SANDBOX mimeapps.list. The real mimeapps.list is
never the target (checked before and after).
"""
import os
import pwd
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
SHARE = W + "/share"
os.makedirs(SHARE + "/applications", exist_ok=True)
if not os.path.exists(SHARE + "/mime"):
    os.symlink("/usr/share/mime", SHARE + "/mime")             # the MIME database: data, read only
for name, title, mimes in (("fakebrowser", "Fake Browser", "x-scheme-handler/http;x-scheme-handler/https;"
                                                           "x-scheme-handler/mailto;x-scheme-handler/fakeproto;text/html;"),
                           ("otherbrowser", "Other Browser", "x-scheme-handler/http;x-scheme-handler/https;"),
                           ("fakeviewer", "Fake Viewer", "image/png;image/jpeg;")):
    fixtures.w("%s/applications/%s.desktop" % (SHARE, name),
               "[Desktop Entry]\nType=Application\nName=%s\nExec=/bin/true %%u\nMimeType=%s\n" % (title, mimes))
import subprocess  # noqa: E402
subprocess.run(["update-desktop-database", SHARE + "/applications"], check=False)
os.environ["XDG_DATA_DIRS"] = SHARE                             # before Gio is first asked
real_list = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "mimeapps.list")


def stamp(p):
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


REAL_BEFORE = stamp(real_list)
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import defaultsby  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
from pages import apps as appspage  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
LIST = appspage.MIMEAPPS()
assert LIST.startswith(W + "/"), "the mimeapps.list written must be the sandbox's: %s" % LIST
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def text(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ""


def pump(ms=80):
    QTest.qWait(ms)


asked = []
_current = defaultsby.current


def counted(mime):
    asked.append(mime)
    return _current(mime)


defaultsby.current = counted

# ---------------------------------------------------------------- the lists
exts = dict(defaultsby.extensions())
check("file types: every extension of the MIME database (hundreds), one type each",
      len(exts) > 500 and exts.get(".txt") == "text/plain" and exts.get(".png") == "image/png" and
      exts.get(".jpg") == "image/jpeg", str(len(exts)))
check("only plain *.ext patterns (no Makefile, no wildcards)", all(e.startswith(".") and not set("*?[]") & set(e) for e in exts))
prot = defaultsby.protocols()
check("protocols: those a program registers and Windows' everyday ones", {"http", "https", "mailto", "fakeproto", "magnet"} <= set(prot)
      and all(p == p.lower() for p in prot), str(prot))

qapp = appmod.make_app()
qapp.setCursorFlashTime(0)
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
pump(300)
check("Default apps has Windows' two links at the bottom", win.open_page("defaultapps") and
      win.widget_for("default-by-type") is not None and win.widget_for("default-by-protocol") is not None)
win.widget_for("default-by-type").control.click()
pump(300)
check("'Choose default apps by file type' opens its page", win.current.id == "defaultapps-filetype")
bw = win.widget_for("default-by-type").control
check("the page holds the whole list", bw.model.rowCount() == len(exts), "%d / %d" % (bw.model.rowCount(), len(exts)))
check("lazy: only the rows on screen asked Gio for their program (%d of %d)" % (len(set(asked)), len(exts)),
      0 < len(set(asked)) < 60, str(len(set(asked))))
win.grab().save(os.path.join(SHOTS, "defaults-bytype-dark.png"))

# ---------------------------------------------------------------- search, current program, chooser
bw.search.setText(".txt")
pump(150)
rows = [bw.row_mime(r) for r in range(bw.proxy.rowCount())]
# The expected rows come from the model itself, not from a fixed list: the MIME database is the
# machine's, and a package may add compound extensions that also hold ".txt" (KDE's *.kcrash.txt
# sorts before .txt). Those are real file types with their own default, so the list keeps them in its
# alphabetical order; the search must show exactly the rows whose text (or program) holds ".txt".
M = bw.model
want = [lab for i, (lab, mime, _s) in enumerate(M.rows)
        if ".txt" in M.data(M.index(i), defaultsby.ROLE_TEXT) or ".txt" in M.program(mime)[1].lower()]
got = [r[0] for r in rows]
check("search by extension: .txt shown, exactly the matching rows, in the list's order",
      ".txt" in got and got == want and got == sorted(got),
      "%s / %s" % (got[:5], want[:5]))
check(".txt opens with Fake Pad now (the sandbox mimeapps.list)", bw.model.program("text/plain") == ("fakepad.desktop", "Fake Pad"),
      str(bw.model.program("text/plain")))
bw.search.setText("fake pad")
pump(150)
check("search by program name finds its types", ".txt" in [bw.row_mime(r)[0] for r in range(bw.proxy.rowCount())])
bw.search.setText(".txt")
pump(100)
row = [bw.row_mime(r)[0] for r in range(bw.proxy.rowCount())].index(".txt")
bw.choose(row)
pump(150)
acts = [a.text() for a in bw._menu.actions() if not a.isSeparator()]
check("the program button lists the registered programs, then 'Look for an app…'; never Paint",
      "Fake Pad   (current)" in acts and "Other Pad" in acts and acts[-1] == "Look for an app…" and
      not any("Paint" in a for a in acts), str(acts))
mbg = bw._menu.grab().toImage()
check("its menu is drawn in the mode (dark)", mbg.pixelColor(mbg.width() - 3, mbg.height() // 2).name() == look.K["bar"],
      mbg.pixelColor(mbg.width() - 3, mbg.height() // 2).name())
next(a for a in bw._menu.actions() if a.text() == "Other Pad").trigger()
bw._menu.close()
pump(200)
check("choosing writes it with xdg-mime into the sandbox mimeapps.list", "text/plain=otherpad.desktop" in text(LIST), text(LIST))
check("the row shows the new program, and says so", bw.model.program("text/plain")[0] == "otherpad.desktop" and
      "Other Pad" in bw.message.text(), bw.message.text())
dlg = bw.look_for("text/plain", ".txt")
pump(200)
from PyQt6.QtWidgets import QListWidget  # noqa: E402
lst = dlg.findChild(QListWidget)
names = [lst.item(i).text() for i in range(lst.count())]
check("'Look for an app…' lists every installed program, Paint left out", {"Fake Browser", "Fake Viewer", "Fake Pad"} <= set(names)
      and not any("Paint" in n for n in names), str(names))
lst.setCurrentRow(names.index("Fake Viewer"))
lst.itemActivated.emit(lst.currentItem())
pump(200)
check("... and its choice is written too", "text/plain=fakeviewer.desktop" in text(LIST) and
      bw.model.program("text/plain")[0] == "fakeviewer.desktop", text(LIST))
bw.apply("nfua-paint.desktop", "text/plain", ".txt")
pump(100)
check("Paint is refused with the reason, nothing written", "Paint is never a default app" in bw.message.text() and
      "nfua-paint" not in text(LIST), bw.message.text())

# ---------------------------------------------------------------- by protocol
win.open_page("defaultapps-protocol")
pump(300)
pw = win.widget_for("default-by-protocol").control
check("protocols page: http, https, mailto, the stand-in's own", {"HTTP", "HTTPS", "MAILTO", "FAKEPROTO"} <=
      {pw.model.rows[i][0] for i in range(pw.model.rowCount())})
pw.search.setText("https")
pump(150)
check("search by protocol", [pw.row_mime(r)[0] for r in range(pw.proxy.rowCount())] == ["HTTPS"])
pw.choose(0)
pump(150)
acts = [a.text() for a in pw._menu.actions() if not a.isSeparator()]
check("https lists the two browsers", "Fake Browser" in " ".join(acts) and "Other Browser" in " ".join(acts), str(acts))
next(a for a in pw._menu.actions() if a.text().startswith("Other Browser")).trigger()
pw._menu.close()
pump(200)
check("https now opens with Other Browser (x-scheme-handler/https in mimeapps.list)",
      "x-scheme-handler/https=otherbrowser.desktop" in text(LIST) and pw.model.program("x-scheme-handler/https")[0] == "otherbrowser.desktop",
      text(LIST))
pw.search.clear()
pump(100)
win.grab().save(os.path.join(SHOTS, "defaults-byprotocol-dark.png"))

# ---------------------------------------------------------------- light look
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.open_page("defaultapps-filetype")
pump(300)
check("light: the page follows the mode", look.MODE[0] == "light")
win.grab().save(os.path.join(SHOTS, "defaults-bytype-light.png"))
win.open_page("defaultapps-protocol")
pump(300)
win.grab().save(os.path.join(SHOTS, "defaults-byprotocol-light.png"))
check("the real mimeapps.list was never touched", stamp(real_list) == REAL_BEFORE)
look.stop(qapp)
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("defaults: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTimer.singleShot(0, lambda: None)
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
