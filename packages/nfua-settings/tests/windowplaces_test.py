#!/usr/bin/env python3
"""System > Multitasking > Remembered window places (2026-11-20), sandbox only: stand-in window-memory state files
in a fake state folder, a stand-in /proc with one open window (window-memory track parsec), a launcher in the sandbox
for one name. Empty state = one grey line; rows by the launcher's name (else the stored one), size and place only in
a tooltip; Forget; an open window is not touched; Forget all with Undo (10 s); a link out of the folder is never
listed nor followed. Look sheets in the harness line's mode."""
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["XDG_STATE_HOME"] = W + "/state"
os.environ["WINDOWPLACES_PROC"] = W + "/proc"
import fixtures  # noqa: E402
fixtures.seed(W)
import windowplaces as wp  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


F = wp.folder()
check("the state folder is the sandbox's", F.startswith(W + "/"), F)
check("the spots folder is nfua-window-memory's (state/nfua/window-memory/spots)",
      F == W + "/state/nfua/window-memory/spots", F)
os.makedirs(W + "/oldstate/window-memory")
os.environ["XDG_STATE_HOME"] = W + "/oldstate"
check("only the old folder there (not migrated yet): that one is read", wp.folder() == W + "/oldstate/window-memory",
      wp.folder())
os.makedirs(W + "/oldstate/nfua/window-memory/spots")
check("both there: the new one", wp.folder() == W + "/oldstate/nfua/window-memory/spots", wp.folder())
os.environ["XDG_STATE_HOME"] = W + "/state"
check("no folder: no places", wp.places() == [])

from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
qapp = appmod.make_app()
MODE = look.MODE[0]
SHOTS = os.path.join(ROOT, "shots")
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("multitasking")
QTest.qWait(150)
pw = win.widget_for("multitasking.places").control
texts = [l.text() for l in pw.findChildren(__import__("PyQt6.QtWidgets", fromlist=["QLabel"]).QLabel) if l.isVisibleTo(win)]
check("empty: one grey line, no README hint, no Forget all", "No app windows are remembered yet." in texts
      and not any("README" in t or "delete its file" in t for t in texts) and not pw.all.isVisibleTo(win), str(texts))
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "places-empty-%s.png" % MODE))

for name, vals in (("parsec", "742 274 2230 1278 2 62"), ("media-playlist", "100 120 1280 720 2 62"),
                   ("camera-stream", "50 60 640 480 2 62"), ("home-assistant", "0 0 1600 900 2 62")):
    fixtures.w(os.path.join(F, name), vals + "\n")
fixtures.w(os.path.join(F, "media-playlist.lock"), "")
fixtures.w(W + "/outside-file", "1 2 3 4\n")
os.symlink(W + "/outside-file", os.path.join(F, "linked"))
fixtures.w(W + "/home/.local/share/applications/media-playlist.desktop",
           "[Desktop Entry]\nType=Application\nName=Media playlist\nIcon=multimedia-player\nExec=true\n")
fixtures.w(W + "/proc/4242/cmdline", "/usr/bin/python3\0/home/u/.local/bin/window-memory\0track\0parsec\0--pid\0"
                                   "99\0")
names = [p.name for p in wp.places()]
check("places: the state files only (no .lock, no link out of the folder)", sorted(names) ==
      ["camera-stream", "home-assistant", "media-playlist", "parsec"], str(names))
check("a launcher's own name where there is one, else the stored name", {p.name: p.title for p in wp.places()}
      ["media-playlist"] == "Media playlist" and {p.name: p.title for p in wp.places()}["parsec"] == "parsec")
check("the open window is seen (window-memory track parsec)", wp.tracked() == {"parsec"})
fixtures.w(W + "/proc/4243/cmdline", "/usr/bin/python3\0/home/u/.local/bin/nfua-window-memory\0track\0media-playlist\0")
check("a window tracked under the new launcher name is seen too", wp.tracked() == {"parsec", "media-playlist"}, str(wp.tracked()))
os.unlink(W + "/proc/4243/cmdline")
win.refresh()
QTest.qWait(150)
pw = win.widget_for("multitasking.places").control
b = pw.buttons
check("rows with Forget; the open one says Forget after the window closes", set(b) == set(names)
      and not b["parsec"].isEnabled() and b["parsec"].text() == "Forget after the window closes"
      and b["camera-stream"].isEnabled())
lab = [l for l in pw.findChildren(__import__("PyQt6.QtWidgets", fromlist=["QLabel"]).QLabel) if l.text() == "Media playlist"]
check("size and place only in a tooltip", lab and "1280 × 720" in lab[0].toolTip() and "1280" not in lab[0].text())
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "places-rows-%s.png" % MODE))
b["camera-stream"].click()
QTest.qWait(80)
check("Forget: that file only", not os.path.exists(os.path.join(F, "camera-stream")) and os.path.exists(os.path.join(F, "parsec"))
      and "Forgotten" in pw.msg.text())
try:
    wp.forget("parsec")
    ok = False
except ValueError as e:
    ok = "open" in str(e)
check("the back end too refuses a place whose window is open", ok and os.path.exists(os.path.join(F, "parsec")))
try:
    wp.forget("../outside-file")
    ok = False
except ValueError:
    ok = True
check("a name with a path is refused", ok and os.path.exists(W + "/outside-file"))
pw.all.click()
QTest.qWait(80)
check("Forget all: the closed ones moved aside, the open one kept, Undo for 10 s", sorted(os.listdir(F)) ==
      sorted([".forgotten-" + pw.batch.aside.rsplit("-", 1)[1], "linked", "media-playlist.lock", "parsec"])
      and pw.undo.isVisibleTo(win) and pw.timer.interval() == 10000 and "1 still open" in pw.msg.text(),
      str(sorted(os.listdir(F))) + pw.msg.text())
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "places-forgetall-%s.png" % MODE))
pw.undo.click()
QTest.qWait(80)
check("Undo puts them back, the aside folder is gone", sorted(n for n in os.listdir(F) if not n.startswith(".")) ==
      ["home-assistant", "linked", "media-playlist", "media-playlist.lock", "parsec"] and
      not [n for n in os.listdir(F) if n.startswith(".forgotten-")])
pw.all.click()
QTest.qWait(50)
pw._undo_gone()                                   # the 10 s passed
check("after the 10 s the forgotten ones are deleted for good", not [n for n in os.listdir(F) if n.startswith(".forgotten-")]
      and not os.path.exists(os.path.join(F, "home-assistant")) and os.path.exists(W + "/outside-file"))
win.close()
print("windowplaces: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.stdout.flush()
os._exit(1 if fails else 0)
