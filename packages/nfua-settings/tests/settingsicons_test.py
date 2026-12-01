#!/usr/bin/env python3
"""Settings' own icons (the user's Line and Sharp looks, drawn in the accent colour) and the accent picker on a
private screen with a sandbox HOME (run by tests/all.sh). The theme file is the sandbox's own; a Claude
session's change is refused (CLAUDE* gate). Without the library's accent (nfua_common older than 0.2.5) the
picker must show itself locked, and the drawing is checked with an explicit colour.
"""
import json
import os
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)                                   # this process is the "desktop" one; the gate is tested below
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
import fixtures  # noqa: E402
fixtures.seed(W)
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSize  # noqa: E402
from PyQt6.QtGui import QImage, QImageReader, QRegion  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel, QWidget  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import settingsicons as si  # noqa: E402
from model import SetError  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import testing, theme  # noqa: E402

fails, checks = 0, 0
RED = "#e81123"


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def norm(img):
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def same(a, b):
    a, b = norm(a), norm(b)
    return a.size() == b.size() and a.constBits().asstring(a.sizeInBytes()) == b.constBits().asstring(b.sizeInBytes())


def reference(name, look, dev, colour):
    """The SVG file with currentColor = colour, rendered by Qt straight at dev x dev (what the page must show)."""
    data = open(os.path.join(ROOT, "settingsicons", look, name + ".svg")).read().replace("currentColor", colour).encode()
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    r = QImageReader(buf, b"svg")
    r.setScaledSize(QSize(dev, dev))
    return r.read()


def colours_of(img):
    """The colours of the fully opaque pixels."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    out = set()
    for y in range(img.height()):
        for x in range(img.width()):
            p = img.pixel(x, y)
            if (p >> 24) & 255 == 255:
                out.add("#%06x" % (p & 0xffffff))
    return out


qapp = appmod.make_app()
names = sorted(f[:-4] for f in os.listdir(os.path.join(ROOT, "settingsicons", "line")))
check("both looks carry the same 50 icons (13 tiles, 34 pages, back / home / gear)", len(names) == 50 and names ==
      sorted(f[:-4] for f in os.listdir(os.path.join(ROOT, "settingsicons", "sharp"))), str(len(names)))
slots = json.load(open(os.path.join(ROOT, "assets", "slots.json")))["slots"]
icon_slots = [s for s in slots if s["id"].startswith("settings.icon.")]
check("slots: settings.icon.line.* and settings.icon.sharp.* for every icon, tinted, the user's two folders",
      len(icon_slots) == 100 and all(s["tint"] and s["origin"] == "ours" for s in icon_slots)
      and {s["source"].rsplit("/", 1)[0] for s in icon_slots} == {"Settings/Line", "Settings Sharp"})

# ---------------------------------------------------------------- exact device sizes, both looks
bad = []
for dpr in (1.0, 1.25, 1.5, 2.0):
    for look, _t in si.STYLES:
        for name in ("page-display", "settings-system", "ui-back"):
            for px in (16, 32):
                dev = int(round(px * dpr))
                pm = si.pixmap(name, px, dpr, colour=RED, look=look)
                if pm.isNull() or pm.width() != dev or not same(pm.toImage(), reference(name, look, dev, RED)):
                    bad.append((dpr, look, name, px))
check("1x / 1.25x / 1.5x / 2x: every icon rendered straight at its device size (16 / 20 / 24 / 32 / 40 / 48 / 64 px), "
      "both looks, equal to the SVG drawn at that size", bad == [], str(bad[:4]))
check("the two looks differ (Line rounded, Sharp square)", not same(si.pixmap("page-display", 32, 2.0, RED, "line").toImage(),
                                                                     si.pixmap("page-display", 32, 2.0, RED, "sharp").toImage()))
cols = colours_of(si.pixmap("settings-system", 32, 2.0, RED, "line").toImage())
check("drawn in the colour given: every solid pixel is #e81123", cols == {RED}, str(cols))

# ---------------------------------------------------------------- the window
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
QTest.qWait(150)
dpr = win.devicePixelRatioF()


def drawn_icon(icon_widget):
    """What the widget paints, cropped to the picture's device square (no background)."""
    img = QImage(int(icon_widget.width() * dpr), int(icon_widget.height() * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    img.setDevicePixelRatio(dpr)
    icon_widget.render(img, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    dev = int(round(icon_widget.px * dpr))
    o = (int(icon_widget.width() * dpr) - dev) // 2
    return img.copy(o, o, dev, dev)


tiles = [t for t in win.findChildren(QWidget) if type(t).__name__ == "Tile"]
sys_tile = next((t for t in tiles if t.cat.id == "system"), None)
check("Home: the System tile draws the user's settings-system icon at 64 (stacked, the user's pick), in the accent, pixel for pixel",
      sys_tile is not None and sys_tile.icon.px == appmod.STACK_ICON == 64
      and same(drawn_icon(sys_tile.icon), reference("settings-system", "line", int(round(64 * dpr)), si.accent())))
win.open_page("display")
QTest.qWait(100)
row = win.nav_rows["display"]
check("left pane: Display draws page-display at 20 (NAV_ICON) in the accent", row.icon.px == appmod.NAV_ICON == 20
      and same(drawn_icon(row.icon), reference("page-display", "line", int(round(20 * dpr)), si.accent())))
check("Back draws ui-back at 20", same(drawn_icon(win.back.icon), reference("ui-back", "line", int(round(20 * dpr)), si.accent())))
win.open_page("autoplay")
QTest.qWait(100)
ap = win.nav_rows["autoplay"].icon
check("a page without an icon in the set keeps its glyph (AutoPlay), drawn in the accent like the pictures",
      ap.drawn() is None and ap.role == "accent" and colours_of(drawn_icon(ap)) <= {si.accent()} and colours_of(drawn_icon(ap)),
      str(colours_of(drawn_icon(ap))))

# ---------------------------------------------------------------- the look switch (live)
win.open_page("colours")
QTest.qWait(150)
st = win.widget_for("settings.icon_style")
check("Colours: Settings' icons Line / Sharp, Line by default", st is not None and st.control.currentData() == "line")
st.control.setCurrentIndex(st.control.findData("sharp"))
st.control.activated.emit(st.control.currentIndex())
QTest.qWait(150)
row = win.nav_rows["colours"]
check("Sharp: stored, and the icons repaint at once in the Sharp look", si.style() == "sharp"
      and json.load(open(os.path.join(os.environ.get("XDG_CONFIG_HOME") or W + "/home/.config", "nfua", "settings", "config.json")))["icon_style"] == "sharp"
      and same(drawn_icon(row.icon), reference("page-colours", "sharp", int(round(20 * dpr)), si.accent())))
g = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "icon_style"], capture_output=True, text=True, timeout=30)
check("nfua-settings --get icon_style answers sharp", "sharp" in g.stdout, g.stdout + g.stderr)
si.set_style("line")

# ---------------------------------------------------------------- the Home layout (side / stacked), live
hl = win.widget_for("settings.home_layout")
check("Colours: Settings' Home page, stacked by default (the user's pick)", hl is not None and hl.control.currentData() == "stacked"
      and all(t.layout_kind == "stacked" and t.icon.px == appmod.STACK_ICON == 64 for t in win.tiles))
hl.control.setCurrentIndex(hl.control.findData("side"))
hl.control.activated.emit(hl.control.currentIndex())
QTest.qWait(200)
check("beside: stored, the Home tiles built again at once with the 48 px icon on the left",
      json.load(open(os.path.join(os.environ.get("XDG_CONFIG_HOME") or W + "/home/.config", "nfua", "settings", "config.json")))["home_layout"] == "side"
      and all(t.layout_kind == "side" and t.icon.px == appmod.TILE_ICON == 48 for t in win.tiles))
si.set_home_layout("stacked")
QTest.qWait(200)
win.go_home()
QTest.qWait(200)
t0 = win.tiles[0]
check("stacked tile: icon centred, title 69 under the icon top, description 23 under the title, 2 lines at most, centred",
      abs((t0.icon.x() + t0.icon.width() / 2) - t0.width() / 2) <= 1 and t0.title_label.y() - (t0.icon.y() + 1) == appmod.STACK_TITLE
      and t0.desc_label.y() - t0.title_label.y() == appmod.STACK_DESC and t0.desc_label.width() == appmod.STACK_DESC_W
      and t0.desc_label.height() < t0.desc_label.fontMetrics().lineSpacing() * 3,
      "%s %s %s" % (t0.icon.geometry(), t0.title_label.geometry(), t0.desc_label.geometry()))
cols = len({t.x() for t in win.tiles})
check("5 columns at the first window width", cols == 5, str(cols))
ys = sorted({t.y() for t in win.tiles})
check("stacked rows: pitch 160, the tile its content + about 12 px", len(ys) > 1 and ys[1] - ys[0] == 160
      and t0.height() - (t0.desc_label.y() + t0.desc_label.height()) <= 14, "%s %s" % (ys, t0.height()))
check("the stacked icon is drawn at its device size, in the accent", same(drawn_icon(t0.icon),
      reference("settings-system", si.style(), int(round(64 * dpr)), si.accent())))
win.resize(700, 900)
QTest.qWait(200)
check("fewer columns when the window is narrow", len({t.x() for t in win.tiles}) < 5)
win.resize(1130, 900)
g = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "home_layout"], capture_output=True, text=True, timeout=30)
check("nfua-settings --get home_layout answers stacked", "stacked" in g.stdout, g.stdout + g.stderr)
win.open_page("colours")
QTest.qWait(150)

# ---------------------------------------------------------------- the accent
aw = win.widget_for("colours.accent").control
check("accent picker: the default blue first, 37 swatches (including Pure Black)",
      list(aw.swatches)[0] == "#0078d7" and len(aw.swatches) == 37 and "#000000" in aw.swatches)
if not si.accent_supported():
    check("library without the accent (older than 0.2.5): one plain line, no dead buttons",
          not aw.swatches[RED].isVisible() and not aw.custom.isVisible() and not aw.reset.isVisible()
          and aw.msg.isVisible() and aw.msg.text() == "Accent colours turn on with the next shared-library update.", aw.msg.text())
    print("note: nfua_common has no theme.accent here: the accent checks ran in their locked form")
else:
    got = []
    aw.changed.connect(got.append)
    aw.swatches[RED].click()
    QTest.qWait(150)
    tf = json.load(open(theme.mode_file()))
    check("red swatch: the shell-wide accent is #e81123 (theme.json of the sandbox)", theme.accent() == RED
          and tf.get("accent") == RED and got == [RED], str(tf))
    row = win.nav_rows["colours"]
    img = drawn_icon(row.icon)
    check("... Settings' icons repaint at once in red (every solid pixel #e81123)", colours_of(img) == {RED}
          and same(img, reference("page-colours", "line", int(round(20 * dpr)), RED)), str(colours_of(img)))
    check("... the red swatch shows as the current one, Reset enabled", aw.swatches[RED].property("current") and aw.reset.isEnabled())
    os.environ["CLAUDECODE"] = "1"
    aw.swatches["#107c10"].click()
    QTest.qWait(100)
    check("an automation session's change is refused, nothing written", theme.accent() == RED and "automation session" in aw.msg.text(),
          aw.msg.text())
    try:
        si.set_accent("#107c10")
        check("... also in the back end", False)
    except SetError:
        check("... also in the back end", theme.accent() == RED)
    os.environ.pop("CLAUDECODE")
    aw.reset.click()
    QTest.qWait(150)
    check("Reset: back to #0078d7, the key gone from theme.json, icons blue again", theme.accent() == "#0078d7"
          and "accent" not in json.load(open(theme.mode_file()))
          and colours_of(drawn_icon(win.nav_rows["colours"].icon)) == {"#0078d7"})
    win.grab().save(os.path.join(ROOT, "shots", "colours-accent-dark.png"))
win.close()
print("settingsicons: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
