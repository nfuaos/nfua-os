"""The dark / light switch (contract notes/theme-mode.md of the shell, key "apps") on a private
hidden screen, on the stand-in machine. Two passes:

  theme_test.py light   NFUA_SHELL_THEME=light (pinned): the light look, contrast of every text
                        role against its background, glyphs visible, a picture shots/light.png
                        (and shots/dark.png from the dark table for comparison)
  theme_test.py file    NFUA_SHELL_THEME empty + NFUA_SHELL_THEME_FILE in the sandbox: the file
                        is changed while the window is open; the window follows at once and keeps
                        its selection, sort and dialog. Never the real theme.json."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
W = os.environ["W"]
HOME = os.environ["HOME"]
if HOME == os.environ.get("REAL_HOME") or not os.path.realpath(HOME).startswith(os.path.realpath(W)):
    sys.exit("FAIL the HOME of this test is not the sandbox's")
PASS = sys.argv[1] if len(sys.argv) > 1 else "light"
MFILE = os.path.join(W, "theme-test", "theme.json")
if PASS == "file":
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = MFILE
    os.makedirs(os.path.dirname(MFILE), exist_ok=True)
    with open(MFILE, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)

import fixture   # noqa: E402

ROOT = os.path.join(W, "root")
fixture.build(ROOT, HOME)
os.environ.update(NFUA_PROGRAMS_ROOT=ROOT, NFUA_PROGRAMS_BIN=ROOT + "/bin", NFUA_PROGRAMS_SHELL_DIR=HOME + "/shell",
                  NFUA_PROGRAMS_SERVER=os.path.join(W, "programs-theme.sock"), FAKE_STEP_DELAY="0.02")
os.environ.pop("NFUA_PROGRAMS_READONLY", None)

import wire   # noqa: E402,F401
from nfua_common import scale, theme   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QSize, Qt, QTimer   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import look   # noqa: E402

t = Checks("theme-" + PASS)
SHOTS = os.path.join(HERE, "shots")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return cond()


def bg_of(widget):
    """The colour most of a widget's picture has (its background)."""
    img = widget.grab().toImage()
    counts = {}
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            c = img.pixelColor(x, y).name()
            counts[c] = counts.get(c, 0) + 1
    return max(counts, key=counts.get), len(counts)


def glyph_seen(icon, bg):
    """An icon drawn on bg: some of its pixels contrast with bg."""
    img = icon.pixmap(QSize(32, 32)).toImage()
    best = 1.0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                best = max(best, theme.contrast(c.name(), bg))
    return best


qa, win = app.build()
win.resize(1200, 800)
win.show()
widgets.raise_window(win)
win.reload()
t.ok(until(lambda: win.inv is not None and not win.loading), "the window reads the stand-in machine")
win.tree.setCurrentItem(win.tree.topLevelItem(2))
spin(200)

TEXT_PAIRS = [("text", "window"), ("text", "list_bg"), ("text", "bar"), ("text", "header"), ("text_dim", "window"),
              ("title_text", "window"), ("link", "window"), ("warn", "window"), ("row_selected_text", "row_selected"),
              ("row_selected_text", "row_selected_inactive"), ("text", "row_hover"), ("text", "cmd_hover"),
              ("text", "dialog"), ("text_dim", "dialog"), ("warn", "dialog"), ("field_text", "field"), ("text", "pressed")]


def contrast_checks(c, label):
    bad = [(a, b, round(theme.contrast(c[a], c[b]), 2)) for a, b in TEXT_PAIRS if theme.contrast(c[a], c[b]) < 4.5]
    t.eq(bad, [], "%s: every text role contrasts >= 4.5 with its background" % label)
    t.ok(theme.contrast(c["glyph"], c["window"]) >= 4.5 and theme.contrast(c["glyph_faint"], c["pane"]) >= 3.0,
         "%s: glyph colours stand out on their backgrounds" % label)


if PASS == "light":
    t.eq(theme.mode("apps"), "light", "the harness pins light for this pass")
    t.eq(look.MODE[0], "light", "the window took the light table")
    t.eq(win.status().get("theme"), "light", "--status: theme light")
    t.eq(win.status().get("theme_which"), "apps", "--status: theme_which apps")
    t.ok("theme_wanted" not in win.status(), "--status: no 'no light look yet' note")
    contrast_checks(look.table("light"), "light")
    contrast_checks(look.table("dark"), "dark")
    bg, n = bg_of(win.tree)
    t.eq(bg, "#ffffff", "the list is white")
    t.ok(n > 3, "the list is not one flat colour (text is drawn)", n)
    bar_bg, _ = bg_of(win.findChild(type(win.centralWidget()), "cmdbar"))
    t.eq(bar_bg, look.C["bar"], "the command bar is the blue-grey bar")
    t.eq(qa.palette().window().color().name(), look.C["window"], "the application palette is the light one")
    t.ok(glyph_seen(win.nav["back"].icon(), look.C["window"]) >= 3.0 or not win.nav["back"].isEnabled(),
         "nav arrows visible on white")
    t.ok(glyph_seen(win.nav["up"].icon(), look.C["window"]) >= 1.3, "the Up arrow is drawn (enabled or dim)")
    t.ok(glyph_seen(win.search_glyph.icon(), look.C["pane"]) >= 3.0, "search glyph visible in the white field")
    t.ok(glyph_seen(win.cmd["view"].icon(), look.C["bar"]) >= 3.0, "the View button's glyph is visible on the light bar",
         glyph_seen(win.cmd["view"].icon(), look.C["bar"]))
    t.ok("#ffd24c" not in win.d_warn.styleSheet(), "the warning text is not the dark look's yellow")
    # 1366 x 768 at 100 %: the window and a confirmation fit (sizes here are device px at the harness scale)
    sc = win.look.s
    ms = win.minimumSizeHint().expandedTo(win.minimumSize())
    t.ok(ms.width() / sc <= 1366 and ms.height() / sc <= 728, "1366 x 768: the window can be made small enough "
         "(%d x %d at 100 %%)" % (ms.width() / sc, ms.height() / sc))
    t.ok(win.look.px(1010) / sc <= 1366 and win.look.px(640) / sc <= 728, "1366 x 768: the first-open size fits")
    it = next(win.tree.topLevelItem(i) for i in range(win.tree.topLevelItemCount())
              if not win.tree.topLevelItem(i).isHidden())
    win.tree.setCurrentItem(it)
    it.setSelected(True)
    spin(100)
    sel = win.selected()
    asked = win.request_uninstall(sel)
    t.ok(until(lambda: win.dialog is not None, 8), "a confirmation (or refusal) opens",
         (asked, sel and sel.name, win.planning, win.job))
    if win.dialog is not None:
        dl = win.dialog
        spin(100)
        hs = dl.sizeHint().expandedTo(dl.minimumSize())
        t.ok(hs.width() / sc <= 1366 and hs.height() / sc <= 728, "1366 x 768: the %s dialog fits (%d x %d at 100 %%)"
             % (dl.kind, hs.width() / sc, hs.height() / sc))
        dl.reject()
        until(lambda: win.dialog is None, 3)
    hidden.shot(os.path.join(SHOTS, "light.png"))
    t.ok(os.path.exists(os.path.join(SHOTS, "light.png")), "screenshot shots/light.png")
    # the dark picture, same window, for the comparison
    os.environ["NFUA_SHELL_THEME"] = "dark"
    from nfua_common.qt import mode as qmode
    qmode.follow(qa, lambda c, m: (look.set_mode(m), qa.setStyleSheet(win.look.qss()), win.restyle()),
                 which="apps", colours=look.table)
    spin(300)
    t.eq(bg_of(win.tree)[0], look.table("dark")["list_bg"], "dark again: the list is the dark one")
    hidden.shot(os.path.join(SHOTS, "dark.png"))
    t.ok(os.path.exists(os.path.join(SHOTS, "dark.png")), "screenshot shots/dark.png")
else:
    t.eq(theme.mode("apps"), "dark", "the sandbox file says dark")
    t.eq(bg_of(win.tree)[0], look.table("dark")["list_bg"], "the list starts dark")
    win.tree.sortByColumn(1, Qt.SortOrder.DescendingOrder)
    win.tree.setCurrentItem(win.tree.topLevelItem(3))
    win.search.setText("")
    spin(100)
    sel = win.selected().key
    sort = (win.tree.sortColumn(), win.tree.header().sortIndicatorOrder())
    before = win.nav["back"].icon().cacheKey()
    with open(MFILE + ".tmp", "w") as f:
        json.dump({"apps": "light", "shell": "dark", "accent_later": 1}, f)
    os.replace(MFILE + ".tmp", MFILE)
    t.ok(until(lambda: look.MODE[0] == "light", 3), "the open window follows the file at once (no restart)")
    spin(200)
    t.eq(bg_of(win.tree)[0], "#ffffff", "... the list is white now")
    t.eq(win.selected().key, sel, "... the selection is kept")
    t.eq((win.tree.sortColumn(), win.tree.header().sortIndicatorOrder()), sort, "... the sort is kept")
    t.ok(win.nav["back"].icon().cacheKey() != before, "... the arrows are redrawn")
    t.ok(glyph_seen(win.cmd["view"].icon(), look.C["bar"]) >= 3.0, "... the View button's glyph is redrawn for the light bar",
         glyph_seen(win.cmd["view"].icon(), look.C["bar"]))
    t.eq(win.status().get("theme"), "light", "... --status says light")
    with open(MFILE) as f:
        t.eq(json.load(f).get("accent_later"), 1, "the app never writes the file")
    os.replace  # noqa
    with open(MFILE + ".tmp", "w") as f:
        f.write("not json")
    os.replace(MFILE + ".tmp", MFILE)
    t.ok(until(lambda: look.MODE[0] == "dark", 3), "a broken file means dark")
    t.eq(win.selected().key, sel, "... selection still kept")

win.close()
spin(100)
from nfua_common import testing as nfua_testing   # noqa: E402
nfua_testing.qt_exit(t)            # clean Qt exit (library 0.1.26): no segfault at exit
