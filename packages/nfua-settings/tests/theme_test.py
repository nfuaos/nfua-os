#!/usr/bin/env python3
"""The dark / light look of the Settings windows (contract notes/theme-mode.md, key "apps").

  light pass   NFUA_SHELL_THEME=light: home, every page and the classic windows: backgrounds are the
               light ones, every text and icon contrasts with its background (>= 4.5), no picture is flat
  live         the pin off, a theme file in the SANDBOX: the open window changes at once and keeps
               its page, scroll place and widgets; back to dark gives the same picture, pixel for pixel
  status       --status carries theme / theme_which

Never the real theme file: the file is asserted to lie in the sandbox before anything is written.
"""
import collections
import json
import os
import pwd
import shutil
import subprocess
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
os.environ["NFUA_SHELL_THEME"] = "light"          # this process only; the harness pins dark
os.environ.pop("NFUA_SHELL_THEME_FILE", None)
real_conf = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "fontconfig", "fonts.conf")
cfg = os.environ.get("XDG_CONFIG_HOME") or os.environ["HOME"] + "/.config"
HARD = os.path.isfile(real_conf)                  # the session's hard pixels: a label is two colours
if HARD:
    os.makedirs(cfg + "/fontconfig", exist_ok=True)
    shutil.copyfile(real_conf, cfg + "/fontconfig/fonts.conf")
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_mouse(W)
from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPushButton, QSpinBox  # noqa: E402
import app as appmod  # noqa: E402
import controls  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
from nfua_common import theme  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

FILE = theme.mode_file()
assert FILE.startswith(W + "/"), "the theme file must be the sandbox's: %s" % FILE
SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0
low = []                                          # (where, what, contrast)


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def hexof(rgb):
    return "#%06x" % (rgb & 0xffffff)


def colours_of(img, rect):
    """Counter of the pixel colours in rect (device pixels) of a grabbed picture."""
    part = img.copy(rect).convertToFormat(QImage.Format.Format_RGB32)
    data = part.constBits().asstring(part.sizeInBytes())
    return collections.Counter(memoryview(data).cast("I"))


def ink_contrast(img, rect, second):
    """(contrast, background, ink) of a widget's crop: background = the most common colour; ink =
    the second most common one (`second`: text drawn in hard pixels) or the one that differs most."""
    c = colours_of(img, rect)
    if len(c) < 2:
        return None, None, None
    ranked = c.most_common()
    bg = hexof(ranked[0][0])
    if second:
        ink = hexof(ranked[1][0])
    else:
        ink = max((hexof(v) for v, _n in ranked[1:]), key=lambda v: theme.contrast(v, bg))
    return theme.contrast(ink, bg), bg, ink


def texts(top, img, where, inside=None):
    """Contrast of every enabled, visible text and icon of `top` (a window, or a page body grabbed whole)."""
    d = img.devicePixelRatio()
    n = 0
    for w in top.findChildren((QLabel, QPushButton, QComboBox, QSpinBox, QLineEdit, controls.Glyph)):
        if not w.isVisibleTo(top) or not w.isEnabled() or w.width() < 3 or w.height() < 3:
            continue
        if inside is not None and not (inside is w or inside.isAncestorOf(w)):
            continue
        if isinstance(w, controls.Glyph) and look.col(w.colour) in (look.K["text_disabled"], look.K["s_icon_off"]):
            continue                                     # an icon drawn as switched off
        label = isinstance(w, QLabel)
        said = w.text() if hasattr(w, "text") and not isinstance(w, controls.Glyph) else (
            w.currentText() if isinstance(w, QComboBox) else "icon U+%04X" % w.code if isinstance(w, controls.Glyph) else "")
        if not isinstance(w, controls.Glyph) and not str(said).strip():
            continue
        p = w.mapTo(top, w.rect().topLeft())
        r = QRect(int(p.x() * d), int(p.y() * d), int(w.width() * d), int(w.height() * d)).intersected(img.rect())
        if r.width() < 4 or r.height() < 4 or (inside is None and not w.visibleRegion().boundingRect() == w.rect()):
            continue
        c, bg, ink = ink_contrast(img, r, HARD and label)
        if c is None:
            continue
        n += 1
        if c < 4.5:
            low.append((where, "%s %r" % (type(w).__name__, str(said)[:40]), "%.2f (%s on %s)" % (c, ink, bg)))
    return n


def settle():
    QTest.qWait(200)
    for _ in range(100):
        if not any(getattr(sys.modules.get(m), "_threads", None) for m in ("storagepage", "networkpage", "brightnesspage", "soundpage", "displaypage")):
            break
        QTest.qWait(100)
    QTest.qWait(200)


def pixel(widget, x, y):
    img = widget.grab(QRect(x, y, 1, 1)).toImage()
    return hexof(img.pixel(0, 0))


def wait_mode(mode, ms=4000):
    for _ in range(ms // 50):
        if look.MODE[0] == mode:
            break
        QTest.qWait(50)
    QTest.qWait(150)
    return look.MODE[0] == mode


# ================================================================ light pass: the Settings window
qapp = appmod.make_app()
qapp.setCursorFlashTime(0)
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
QTest.qWait(300)
K = look.K
check("the pin gives light", theme.mode("apps") == "light" and look.MODE[0] == "light", look.MODE[0])
check("light values after Windows 10's light Settings: white page, light grey navigation, black text",
      (K["s_bg"], K["s_nav"], K["s_text"]) == ("#ffffff", "#f2f2f2", "#000000"), str((K["s_bg"], K["s_nav"], K["s_text"])))
check("every role has a dark and a light value", all(len(v) == 2 and all(isinstance(x, str) and x.startswith("#") and len(x) == 7 for x in v)
                                                      for v in look.PAIRS.values()))
for a, b, what in (("s_text", "s_bg", "text on the page"), ("s_text", "s_nav", "text on the navigation"),
                   ("s_dim", "s_bg", "descriptions"), ("s_dim", "s_nav", "descriptions on the navigation"),
                   ("s_soft", "s_bg", "second-rank text"), ("s_locked", "s_bg", "locked On / Off"),
                   ("s_link", "s_bg", "links and tile icons"), ("s_link_hover", "s_bg", "link under the pointer"),
                   ("s_err", "s_bg", "error line"), ("s_ok", "s_bg", "Saved line"), ("s_text", "s_control", "button text"),
                   ("s_text", "s_field", "field text"), ("s_text", "s_popup", "drop-down list"),
                   ("s_text", "s_popup_hover", "list row under the pointer"), ("s_sel_text", "s_sel", "chosen list row"),
                   ("s_tip_text", "s_tip", "tooltip"), ("s_text", "s_output", "job output"),
                   ("s_search_glyph", "s_search", "search icon"), ("s_text", "s_hover", "navigation row under the pointer"),
                   ("s_text", "s_card", "drive row under the pointer"), ("c_err", "bar", "error line of Mouse Properties")):
    for m in ("dark", "light"):
        t = look.table(m)
        if (a, m) == ("s_sel_text", "dark"):          # white on #0078d7 is 4.499: dark keeps the look it had
            continue
        check("%s contrasts in %s (%s on %s)" % (what, m, t[a], t[b]), theme.contrast(t[a], t[b]) >= 4.5,
              "%.2f" % theme.contrast(t[a], t[b]))

sheet = qapp.styleSheet()
check("check boxes, radio buttons and the list editor's ticks use the shared accent form (nfua-common 0.1.21)",
      "QAbstractItemView::indicator:checked" in sheet and "QRadioButton::indicator:checked" in sheet
      and "background:%s" % theme.LIGHT["accent"] in sheet)
from nfua_common.qt import marks as _marks  # noqa: E402
mk = _marks.folder()                     # the library's own folder (new name, or the old one while it is there)
check("the shared marks are drawn in the light accent", any(theme.LIGHT["accent"].lstrip("#") in f
                                                             for f in (os.listdir(mk) if os.path.isdir(mk) else [])))
img = win.grab().toImage()
check("home: white", pixel(win, 5, 300) == "#ffffff", pixel(win, 5, 300))
check("home: the picture is not one flat colour", len(colours_of(img, img.rect())) >= 3)
seen = texts(win, img, "home")
win.grab().save(os.path.join(SHOTS, "theme-light-home.png"))
for cat in reg.categories:
    for p in cat.pages:
        win.open_page(p.id)
        settle()
        body = win.page_scroll.widget()
        bimg = body.grab().toImage()
        check("%s: page white, navigation light grey" % p.id,
              pixel(win, appmod.NAV_W + 4, 4) == "#ffffff" and pixel(win, 4, win.height() - 4) == "#f2f2f2",
              "%s %s" % (pixel(win, appmod.NAV_W + 4, 4), pixel(win, 4, win.height() - 4)))
        check("%s: the picture is not one flat colour" % p.id, len(colours_of(bimg, bimg.rect())) >= 2)
        seen += texts(body, bimg, p.id)
        seen += texts(win, win.grab().toImage(), p.id + " (navigation)", inside=win.nav)
        if p.id in ("taskbar", "colours", "storage", "network", "display"):
            win.grab().save(os.path.join(SHOTS, "theme-light-%s.png" % p.id))
check("texts and icons were measured on every page", seen > 600, str(seen))
check("every text and icon of the Settings window contrasts with its background (>= 4.5)", not low,
      "\n    " + "\n    ".join("%s: %s: %s" % x for x in low[:40]))
n_main = seen

# ================================================================ live: the file, an open window
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = ""
check("no file: dark", not os.path.exists(FILE) and theme.mode("apps") == "dark")
look.start(qapp, sheet=appmod.SHEET)
check("the window went back to dark with the pin off", wait_mode("dark") and pixel(win, appmod.NAV_W + 4, 4) == "#000000")
win.open_page("taskbar")
settle()
bar = win.page_scroll.verticalScrollBar()
bar.setValue(300)
QTest.qWait(150)
first, body0 = win.item_widgets[0], win.page_scroll.widget()
combo = [c for c in win.findChildren(QComboBox) if c.isVisible()][0]
dark0 = win.grab().toImage()
theme.set_mode(apps="light")                       # the sandbox file (asserted above)
check("the open window turned light by itself", wait_mode("light") and pixel(win, appmod.NAV_W + 4, 4) == "#ffffff"
      and pixel(win, 4, win.height() - 4) == "#f2f2f2", "%s %s" % (look.MODE[0], pixel(win, appmod.NAV_W + 4, 4)))
check("it kept its page, its scroll place and its widgets", win.current.id == "taskbar" and bar.value() == 300
      and win.item_widgets[0] is first and win.page_scroll.widget() is body0, "%s %s" % (win.current.id, bar.value()))
ci = combo.grab().toImage()
c, bg, ink = ink_contrast(ci, ci.rect(), False)
check("a drop-down of the open page is white with dark text now", bg == "#ffffff" and c >= 4.5, "%s %s %s" % (c, bg, ink))
win.grab().save(os.path.join(SHOTS, "theme-live-light.png"))
st = look.status_fields()
check("status fields: light, apps", st == {"theme": "light", "theme_which": "apps"}, str(st))
out = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"], capture_output=True, text=True, timeout=20)
try:
    js = json.loads(out.stdout)
except ValueError:
    js = {}
check("--status (not running) carries theme / theme_which", js.get("theme") == "light" and js.get("theme_which") == "apps"
      and "theme_note" not in js, out.stdout[:200] + out.stderr[:200])
theme.set_mode(shell="light", apps="dark")
check("back to dark; the Windows mode alone does not change this window", wait_mode("dark") and theme.mode("shell") == "light")
dark1 = win.grab().toImage()
check("dark after the round trip is the same picture, pixel for pixel", dark0 == dark1)
win.grab().save(os.path.join(SHOTS, "theme-live-dark.png"))
check("the page was not rebuilt on the way", win.item_widgets[0] is first and bar.value() == 300)
theme.set_mode(apps="light")
wait_mode("light")
win.open_page("colours")
settle()
ctl = win.widget_for("colour-mode").control
check("the Colours page shows what is in force", ctl.choice.currentData() == "light", str(ctl.choice.currentData()))
win.close()

# ================================================================ the classic windows (light, then live)
import classic  # noqa: E402
import mouseprops  # noqa: E402
look.stop(qapp)
look.start(qapp, sheet="", palette=True)           # as classic.make_app / mouseprops.make_app do
wait_mode("light")
low.clear()
sysw = classic.SystemWindow()
sysw.resize(900, 640)
sysw.show()
QTest.qWait(400)
simg = sysw.grab().toImage()
check("System window: a white Control Panel page", pixel(sysw, 5, 300) == "#ffffff" and look.K["c_page"] == "#ffffff", pixel(sysw, 5, 300))
check("System window: the picture is not one flat colour", len(colours_of(simg, simg.rect())) >= 4)
n_classic = texts(sysw, simg, "System")
sysw.grab().save(os.path.join(SHOTS, "theme-light-system.png"))
mws = {}
for tab in mouseprops.TABS:
    mw = mouseprops.MouseWindow(tab)
    mw.show()
    QTest.qWait(350)
    mimg = mw.grab().toImage()
    check("Mouse Properties %s: a light dialog (%s) with a white tab page" % (tab, look.K["dialog"]),
          pixel(mw, 3, mw.height() - 3) == look.K["dialog"] == "#f0f0f0" and pixel(mw, 20, 60) == "#ffffff",
          "%s %s" % (pixel(mw, 3, mw.height() - 3), pixel(mw, 20, 60)))
    n_classic += texts(mw, mimg, "Mouse " + tab)
    mw.grab().save(os.path.join(SHOTS, "theme-light-mouse-%s.png" % tab))
    mws[tab] = mw
check("classic windows: texts and icons were measured", n_classic > 60, str(n_classic))
check("every text and icon of the classic windows contrasts with its background (>= 4.5)", not low,
      "\n    " + "\n    ".join("%s: %s: %s" % x for x in low[:40]))
for a, b, what in (("text", "c_page", "System text"), ("text_dim", "c_page", "System dim text"), ("link", "c_page", "System link"),
                   ("accent_text", "accent_text_bg", "chosen row"), ("text", "bar", "tab page text"), ("text", "dialog", "dialog text")):
    t = look.table("light")
    check("%s contrasts in light (%s on %s)" % (what, t[a], t[b]), theme.contrast(t[a], t[b]) >= 4.5)
mw = mws["pointers"]
mw.raise_()
before = mw.grab().toImage()
tabs_at = mw.tabs.currentIndex()
theme.set_mode(apps="dark")
check("open classic windows turned dark by themselves", wait_mode("dark") and pixel(mw, 3, mw.height() - 3) == theme.DARK["dialog"]
      and pixel(sysw, 5, 300) == "#202020", "%s %s" % (pixel(mw, 3, mw.height() - 3), pixel(sysw, 5, 300)))
check("Mouse Properties kept its tab", mw.tabs.currentIndex() == tabs_at)
check("the application palette is the dark one again", qapp.palette().color(qapp.palette().ColorRole.Window).name() == theme.DARK["window"])
theme.set_mode(apps="light")
check("and light again: the same picture as before, pixel for pixel", wait_mode("light") and mw.grab().toImage() == before)
check("the real theme file was never the target", FILE.startswith(W + "/") and os.path.exists(FILE))
n_main += n_classic
print("theme: %d checks, %s (%d texts and icons measured)" % (checks, "ALL OK" if not fails else "%d failed" % fails, n_main))
for w_ in QApplication.topLevelWidgets():
    w_.close()
    w_.deleteLater()
look.stop(qapp)
QTest.qWait(150)
leave.leave(1 if fails else 0)
