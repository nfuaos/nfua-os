"""Shell-wide dark / light mode (contract <notes>/theme-mode.md, key "shell").

    python3 tests/test_theme.py light   # under NFUA_SHELL_THEME=light: light look, contrast
    python3 tests/test_theme.py live    # NFUA_SHELL_THEME empty, a throwaway theme.json is
                                        # changed while the panel is open and a toast shows

Screenshots: shots/theme-dark.png, shots/theme-light.png, shots/toast-dark.png,
shots/toast-light.png (written by the live pass)."""
import common
from common import check, notif
from nfua_common import testing
import json
import os
import sys
import time

WHAT = sys.argv[1] if len(sys.argv) > 1 else "light"
STUB = os.environ["NFUA_AC_STUB"]
THEME_FILE = os.path.join(common.TMP, "theme.json")
if WHAT == "live":
    os.environ["NFUA_SHELL_THEME"] = ""                # the file decides (never the real one)
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME_FILE
json.dump([{"bus": "org.mpris.MediaPlayer2.test", "name": "Player", "status": "Playing", "title": "Song",
            "artist": "Band", "art": "", "can_next": True, "can_prev": False, "can_play": True}],
          open(os.path.join(STUB, "media.json"), "w"))
open(os.path.join(STUB, "glance"), "w").write('{"temp": 21.5, "hum": 40, "co2": 1200}')
open(os.path.join(STUB, "brightness.value"), "w").write("60")
open(os.path.join(STUB, "load"), "w").write('{"cpu": 12, "ram": 31, "gpu": 5}')

from PyQt6.QtWidgets import QApplication  # noqa: E402
from PyQt6.QtGui import QImage  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import look  # noqa: E402
import panel as P  # noqa: E402
import toasts as T  # noqa: E402
from nfua_common import theme  # noqa: E402

SHOTS = os.path.join(common.ROOT, "shots")


def spin(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return until() if until else True


class FakeWatcher:
    owner = ":1.7"
    is_registered = True
    rejected = 0

    def invoke_action(self, nid, key="default"):
        pass

    def close_notification(self, nid):
        pass

    def inhibited(self):
        return False

    def unregister(self):
        pass


def colours_of(img):
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    seen = set()
    for y in range(0, img.height(), 7):
        for x in range(0, img.width(), 5):
            seen.add(img.pixel(x, y) & 0xffffff)
    return seen


def lum_mean(img):
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    tot = n = 0
    for y in range(0, img.height(), 9):
        for x in range(0, img.width(), 9):
            c = img.pixel(x, y)
            tot += ((c >> 16) & 255) + ((c >> 8) & 255) + (c & 255)
            n += 1
    return tot / n / 3


def hexs(c):
    return c.name()


def contrast_checks(tag):
    """Text against every background it is drawn on, in the mode now in force."""
    pairs = [("C_TEXT", "C_BG"), ("C_TEXT", "C_CARD"), ("C_TEXT", "C_CARD_HOVER"), ("C_TEXT", "C_TILE"),
             ("C_TEXT", "C_TILE_HOVER"), ("C_DIM", "C_BG"), ("C_DIM", "C_CARD"), ("C_ON_ACCENT", "C_ACCENT"),
             ("C_ON_ACCENT", "C_ACCENT_HOVER"), ("C_ON_ACCENT", "C_ACCENT_DOWN"), ("C_TEXT", "C_BTN"),
             ("C_URL", "C_CARD"), ("C_WARN", "C_TILE"), ("C_ON_ACCENT", "C_CRIT")]
    for a, b in pairs:
        r = theme.contrast(hexs(getattr(P, a)), hexs(getattr(P, b)))
        check(round(r, 2) >= 4.5, f"{tag} panel {a} on {b} >= 4.5", round(r, 2))
    for a, b in [("C_TEXT", "C_BG"), ("C_TEXT", "C_BG_HOVER"), ("C_DIM", "C_BG"), ("C_DIM", "C_HEAD"),
                 ("C_ON_ACCENT", "C_ACCENT"), ("C_TEXT", "C_BTN"), ("C_ON_ACCENT", "C_CRIT")]:
        r = theme.contrast(hexs(getattr(T, a)), hexs(getattr(T, b)))
        check(round(r, 2) >= 4.5, f"{tag} toast {a} on {b} >= 4.5", round(r, 2))
    m = look.pick(look.MENU, look.current)
    check(theme.contrast(m["text"], m["bg"]) >= 4.5 and theme.contrast(m["text"], m["selected"]) >= 4.5,
          f"{tag} menu text contrast")


def tray_glyph_luma():
    ic = actioncenter.tray_icon(0, False)
    img = ic.pixmap(32, 32).toImage().convertToFormat(QImage.Format.Format_ARGB32)
    vals = [img.pixel(x, y) for y in range(32) for x in range(32) if (img.pixel(x, y) >> 24) > 200]
    return max(((v >> 16) & 255) for v in vals) if vals else -1


DARK_BEFORE = {"C_BG": "#1f1f1f", "C_CARD": "#2b2b2b", "C_TEXT": "#ffffff", "C_TILE": "#3a3a3a",
               "C_ACCENT": "#0078d7", "C_DIM": "#a8a8a8", "C_URL": "#4cc2ff"}

d = actioncenter.Daemon(app)
d.watcher = FakeWatcher()
p = d.panel
d.settings["toast_ms"] = 60000


def open_panel():
    p.open()
    p.resize(396, 1040)
    p.relayout()
    p.scroll = p._max_scroll()
    d._shown()
    spin(1.5, lambda: p.media and p.brightness == 60)


def toast():
    d.on_notify(notif(900 + int(time.time() * 1000) % 1000, app="Mail", summary="Build finished",
                      body="All 412 checks passed", actions=["default", "Open", "later", "Later"]))
    spin(0.1)
    return d.toasts.shown[-1] if d.toasts.shown else None


for i in range(4):
    d.on_notify(notif(800 + i, app="Telegram" if i % 2 else "Mail", summary=f"Message {i}",
                      body="See https://example.com for more" if i == 1 else "Hello there"))
spin(0.1)
d.toasts.hide_all()

if WHAT == "light":
    check(theme.mode("shell") == "light" and look.current == "light", "pinned light reaches the panel")
    check(d.status()["theme"] == "light" and d.status()["theme_which"] == "shell", "status fields", d.status())
    contrast_checks("light")
    t = toast()
    check(t is not None, "toast shows")
    ti = t.grab().toImage()
    check(len(colours_of(ti)) > 3 and lum_mean(ti) > 150, "light toast: not flat, light", lum_mean(ti))
    d.toasts.hide_all()
    open_panel()
    img = p.grab().toImage()
    check(len(colours_of(img)) > 6 and lum_mean(img) > 150, "light panel: not flat, light", lum_mean(img))
    check(tray_glyph_luma() == 0x1a, "tray glyph dark (#1a1a1a) for a light taskbar", tray_glyph_luma())
    check("background:#f2f2f2" in P.MENU_STYLE, "light menu style")
    testing.qt_exit(common.done("theme light"))

# ------------------------------------------------------------------ live: the file changes
check(theme.mode("shell") == "dark" and look.current == "dark", "no file = dark")
check(all(getattr(P, k).name() == v for k, v in DARK_BEFORE.items()), "no file = exactly the old colours",
      {k: getattr(P, k).name() for k in DARK_BEFORE})
check(d.status()["theme"] == "dark" and "theme_wanted" not in d.status(), "status: dark, nothing wanted")
check(tray_glyph_luma() == 255, "tray glyph white for a dark taskbar")
os.makedirs(SHOTS, exist_ok=True)


def write_theme(shell):
    with open(THEME_FILE + ".tmp", "w") as f:
        json.dump({"apps": "dark", "shell": shell, "accent": "kept"}, f)
    os.replace(THEME_FILE + ".tmp", THEME_FILE)


# a toast is showing (the panel is closed: no toasts over it)
t = toast()
check(t is not None, "toast shows")
t.grab().save(os.path.join(SHOTS, "toast-dark.png"))
dt = lum_mean(t.grab().toImage())
write_theme("light")
check(spin(3, lambda: look.current == "light"), "file change reaches the showing toast", look.current)
spin(0.2)
check(t.isVisible() and t in d.toasts.shown, "toast still showing")
t.grab().save(os.path.join(SHOTS, "toast-light.png"))
check(dt < 80 < 150 < lum_mean(t.grab().toImage()), "showing toast went light", (dt, lum_mean(t.grab().toImage())))
check(tray_glyph_luma() == 0x1a, "tray glyph follows shell")
write_theme("dark")
check(spin(3, lambda: look.current == "dark"), "and back to dark")
d.toasts.hide_all()

# the panel is open
open_panel()
dark_img = p.grab().toImage()
dark_img.save(os.path.join(SHOTS, "theme-dark.png"))
paints, restyles, scroll = p.paints, d.restyles, p.scroll
write_theme("light")
check(spin(3, lambda: look.current == "light"), "file change reaches the open panel", look.current)
spin(0.2)
check(d.restyles == restyles + 1, "one restyle", d.restyles - restyles)
check(p.isVisible() and p.scroll == scroll, "panel stays open, scroll kept")
check(p.paints > paints, "panel repainted")
light_img = p.grab().toImage()
light_img.save(os.path.join(SHOTS, "theme-light.png"))
check(lum_mean(dark_img) < 80 < 150 < lum_mean(light_img), "panel went from dark to light",
      (lum_mean(dark_img), lum_mean(light_img)))
check(d.status()["theme"] == "light", "status follows")
check(json.load(open(THEME_FILE)).get("accent") == "kept", "theme file untouched by the app")
contrast_checks("live light")

# the apps key alone changes nothing here
r0 = d.restyles
with open(THEME_FILE, "w") as f:
    json.dump({"apps": "light", "shell": "light"}, f)
spin(1)
check(d.restyles == r0, "apps key ignored")
# back to dark: the exact old colours again
os.remove(THEME_FILE)
check(spin(3, lambda: look.current == "dark"), "file removed = dark again")
check(all(getattr(P, k).name() == v for k, v in DARK_BEFORE.items()), "old colours restored")
check(p.isVisible(), "still open")
testing.qt_exit(common.done("theme live"))
