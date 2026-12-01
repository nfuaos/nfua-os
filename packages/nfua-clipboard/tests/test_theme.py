#!/usr/bin/env python3
"""Dark / light mode of the flyout and the tray glyph (nfua_common.theme, qt.mode), offscreen.

    nfua_offscreen python3 tests/test_theme.py            the harness pins dark: today's look
    NFUA_SHELL_THEME=light nfua_offscreen python3 ...     the light pass (contrast >= 4.5)

Both passes also run the live part: the mode file changes while the flyout is open."""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ.setdefault("QT_SCALE_FACTOR", "2")
START = os.environ.get("NFUA_SHELL_THEME", "dark")          # what the harness pinned
import wire                                                  # noqa: E402,F401  (library path)
from nfua_common import testing, theme                       # noqa: E402
from nfua_common.qt import mode as qmode                     # noqa: E402
from PyQt6.QtCore import QMimeData, QPoint, Qt               # noqa: E402
from PyQt6.QtGui import QColor                               # noqa: E402
from PyQt6.QtWidgets import QApplication                     # noqa: E402

app = QApplication(sys.argv[:1])
import capture                                               # noqa: E402
import popup as P                                            # noqa: E402
import store                                                 # noqa: E402
import trayicon                                              # noqa: E402

TMP = tempfile.mkdtemp(prefix="nfuaclip-theme-", dir=os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"))
SHOTS = os.environ.get("SHOTS") or TMP
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if not ok and detail != "" else ""), flush=True)


def pump(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.005)
    return bool(until and until())


def md(text):
    m = QMimeData()
    m.setText(text)
    return m


def add(st, m):
    it, pl, th, pending = capture.capture(m)
    return st.add(it, pl, th)


def hexof(c):
    return c.name()


def brightest_share(img, c):
    """How many pixels of the image are exactly colour c."""
    n = 0
    t = c.rgb()
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            if img.pixel(x, y) == t:
                n += 1
    return n


# ------------------------------------------------------------------ the table is today's dark look
OLD_DARK = dict(win="#202020", frame="#4a4a4a", card="#2d2d2d", card_hover="#393939", card_down="#454545",
                btn_hover="#4f4f4f", btn_down="#5c5c5c", text="#ffffff", dim="#a6a6a6", focus="#ffffff",
                scroll="#8a8a8a", sb_track="#2b2b2b", sb_hover="#a6a6a6", sb_drag="#d0d0d0")
check("dark values are exactly the old C_* table", all(P.PALETTE["dark"][k] == v for k, v in OLD_DARK.items()))
check("dark menu style is the old one", "background:#2b2b2b; color:#ffffff; border:1px solid #a0a0a0" in
      (P.restyle(P.table("dark"), "dark"), P.MENU_STYLE)[1] and "QMenu::item:selected { background:#414141; }" in P.MENU_STYLE)
check("both modes define the same roles", set(P.PALETTE["dark"]) == set(P.PALETTE["light"]))

# ------------------------------------------------------------------ the pinned mode
st = store.Store(os.path.join(TMP, "store")).load()
for t in ("first text", "second text with some more words in it", "third"):
    add(st, md(t))
pin = add(st, md("a pinned one"))
st.set_pinned(pin, True) if hasattr(st, "set_pinned") else None
pop = P.Popup(st)
state = {"mode": None}


def apply_apps(c, m):
    P.restyle(c, m)
    state["mode"] = m
    if hasattr(pop, "update"):
        pop.update()


stop = qmode.follow(app, apply_apps, which="apps", colours=P.table)
check(f"the flyout follows the pinned mode ({START})", state["mode"] == START and theme.mode("apps") == START, state)
pop.open_at(QPoint(20, 20))
pump(0.2)
img = pop.grab().toImage()
img.save(os.path.join(SHOTS, f"theme-{START}.png"))
want = P.PALETTE[START]
check("flyout background is the mode's window colour", brightest_share(img, QColor(want["win"])) > 100)
check("cards are the mode's card colour", brightest_share(img, QColor(want["card"])) > 100)
check("text pixels of the mode's text colour are drawn", brightest_share(img, QColor(want["text"])) > 20)
for a, b in (("text", "win"), ("text", "card"), ("dim", "win"), ("dim", "card"), ("text", "menu_bg"), ("text", "menu_sel")):
    r = theme.contrast(want[a], want[b])
    check(f"contrast {a} on {b} >= 4.5 ({START})", r >= 4.5, round(r, 2))
check("menu style carries the mode's colours", want["menu_bg"] in P.MENU_STYLE and want["menu_sep"] in P.MENU_STYLE)

# ------------------------------------------------------------------ tray glyph follows the SHELL mode
def glyph_pixel(colour):
    ic = trayicon.icon(colour)
    pm = ic.pixmap(32, 32).toImage()
    seen = set()
    for y in range(pm.height()):
        for x in range(pm.width()):
            c = pm.pixelColor(x, y)
            if c.alpha() > 200:
                seen.add(c.name())
    return seen


check("tray glyph in the shell's text colour (white on a dark shell, black on a light one)",
      glyph_pixel(theme.colours_now("shell")["text"]) <= {theme.colours_now("shell")["text"]} and
      glyph_pixel(theme.colours_now("shell")["text"]), glyph_pixel(theme.colours_now("shell")["text"]))
stop()

# ------------------------------------------------------------------ live: the file changes while the flyout is open
shutil.rmtree(os.path.join(TMP, "livecfg"), ignore_errors=True)
os.makedirs(os.path.join(TMP, "livecfg"))
FILE = os.path.join(TMP, "livecfg", "theme.json")
os.environ["NFUA_SHELL_THEME"] = ""
os.environ["NFUA_SHELL_THEME_FILE"] = FILE


def write(apps, shell):
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"apps": apps, "shell": shell}, f)
    os.replace(tmp, FILE)


write("dark", "dark")
state["mode"] = None
shell_seen = []
stop_a = qmode.follow(app, apply_apps, which="apps", colours=P.table)
stop_s = qmode.follow(app, lambda c, m: shell_seen.append((m, c["text"])), which="shell", set_palette=False)
pop.close()
pop.open_at(QPoint(20, 20))
pop.filter = "t" if hasattr(pop, "filter") else None
pump(0.2)
before = (pop.isVisible(), len(st.items()), getattr(pop, "scroll", 0))
check("live: starts dark from the file", state["mode"] == "dark" and P.C_WIN.name() == "#202020", (state, P.C_WIN.name()))
write("light", "dark")
ok = pump(3, lambda: state["mode"] == "light")
check("live: apps -> light with the flyout open", ok and P.C_WIN.name() == P.PALETTE["light"]["win"], (state, P.C_WIN.name()))
check("live: the shell part did not follow the apps key", shell_seen[-1][0] == "dark", shell_seen)
pump(0.2)
img2 = pop.grab().toImage()
img2.save(os.path.join(SHOTS, "theme-live-light.png"))
check("live: the open flyout is painted light now", brightest_share(img2, QColor(P.PALETTE["light"]["card"])) > 100)
check("live: flyout still open, same items and scroll", (pop.isVisible(), len(st.items()), getattr(pop, "scroll", 0)) == before)
write("light", "light")
ok = pump(3, lambda: shell_seen and shell_seen[-1][0] == "light")
check("live: shell -> light changes the tray glyph colour", ok and shell_seen[-1][1] == "#000000", shell_seen)
write("dark", "light")
ok = pump(3, lambda: state["mode"] == "dark")
check("live: apps back to dark, glyph stays for the light shell", ok and P.C_WIN.name() == "#202020" and
      glyph_pixel(theme.colours_now("shell")["text"]) <= {"#000000"}, (state, shell_seen[-1]))
os.remove(FILE)
ok = pump(3, lambda: shell_seen[-1][0] == "dark")
check("live: no file = dark again", ok and state["mode"] == "dark", shell_seen[-1])
stop_a()
stop_s()
pop.close()
shutil.rmtree(TMP, ignore_errors=True) if not os.environ.get("SHOTS") else None
bad = results.count(False)
print(f"\n{len(results) - bad}/{len(results)} passed", flush=True)
testing.qt_exit(1 if bad else 0)
