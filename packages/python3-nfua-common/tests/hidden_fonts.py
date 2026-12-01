#!/usr/bin/python3
"""Inside a hidden session (private Xvfb, private bus with its own xfconfd + xfsettingsd, throwaway
HOME whose xsettings / fontconfig are copies of the real ones): font smoothing (0.1.22).

Proves with grey-level counts (2 = hard pixels, > 100 = smooth):
  * the library's crisp text follows the setting file live (on_change, no restart);
  * GTK follows the xsettings layer, Qt with its own scaling off (model B) follows fontconfig + X
    resources, and xfsettingsd carries xsettings into the Xft X resources.
Run by tests/test_hidden.sh with --xfsettingsd --env NFUA_SHELL_FONT_SMOOTHING= (the file is read)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os
import shutil
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("fonts")
HOME, REAL = os.environ["HOME"], os.environ["REAL_HOME"]
DISPLAY = os.environ.get("DISPLAY", "")
if DISPLAY in ("", ":0", ":0.0") or os.path.realpath(HOME).startswith(os.path.realpath(REAL) + "/.config") \
        or os.path.realpath(HOME) == os.path.realpath(REAL) or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""):
    print("FAIL refusing: not inside a hidden session (DISPLAY %s, HOME %s)" % (DISPLAY, HOME))
    sys.exit(2)

from nfua_common import fonts

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TODAY = os.path.join(ROOT, "tests", "fixtures", "fonts.conf.2026-11-16")
SAMPLE = "The quick brown fox jumps over the lazy dog 0123456789 Explorer Notepad"


def wait(cond, secs=6.0):
    end = time.time() + secs
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.05)
    return cond()


def xfconf_set(prop, kind, value):
    return subprocess.run(["xfconf-query", "-c", "xsettings", "-p", prop, "-n", "-t", kind, "-s", value],
                          capture_output=True, text=True, timeout=10).returncode


def subprocess_levels(code, env_changes):
    env = dict(os.environ)
    for k, v in env_changes.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=env)
    try:
        return int(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return "error: " + (r.stdout + r.stderr)[-400:]


GTK_SAMPLE = r'''
import gi, sys
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from gi.repository import Gdk
css = Gtk.CssProvider(); css.load_from_data(b"* { background: #ffffff; color: #000000; background-image: none; }")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 800)
w = Gtk.OffscreenWindow(); l = Gtk.Label(label=%r); w.add(l); w.show_all()
for _ in range(50):
    while Gtk.events_pending(): Gtk.main_iteration()
pb = w.get_pixbuf(); px = pb.get_pixels(); n = pb.get_n_channels(); rs = pb.get_rowstride()
seen = set()
for y in range(pb.get_height()):
    row = px[y * rs:y * rs + pb.get_width() * n]
    seen.update(row[i] for i in range(0, len(row), n))
print(len(seen))
''' % SAMPLE

QT_B_SAMPLE = r'''
import sys
sys.path.insert(0, %r)
from PyQt6.QtWidgets import QApplication, QLabel
from PyQt6.QtGui import QFont
app = QApplication([])
from nfua_common import fonts
from nfua_common.qt import crisp
l = QLabel(%r); f = QFont("Arial"); f.setPixelSize(24); l.setFont(fonts.qt_font(f))
l.setStyleSheet("background:#ffffff; color:#000000"); l.adjustSize()
print(crisp.grey_levels(l.grab().toImage()))
''' % (ROOT, SAMPLE)

GTK_1X = {"GDK_SCALE": "1"}     # an OffscreenWindow's pixbuf at scale 2 is a 2x2 average (fake greys)
MODEL_B = {"QT_ENABLE_HIGHDPI_SCALING": "0", "QT_SCREEN_SCALE_FACTORS": None, "QT_SCALE_FACTOR": None}

# ---------------------------------------------------------------- the sandbox mirrors today's layers
fc = fonts.fontconfig_file()
t.ok(os.path.realpath(fc).startswith(os.path.realpath(HOME) + "/"), "fonts.conf is the sandbox's", fc)
os.makedirs(os.path.dirname(fc), exist_ok=True)
shutil.copy(TODAY, fc)
t.eq(fonts.smoothing(), "off", "no setting file in the sandbox: off")
xr = wait(lambda: (fonts.xresources_values() or {}).get("Xft.antialias") and fonts.xresources_values())
t.eq((xr or {}).get("Xft.antialias"), "0", "xfsettingsd wrote Xft.antialias 0 from the copied xsettings", xr)
t.eq((xr or {}).get("Xft.hintstyle"), "hintfull", "and Xft.hintstyle hintfull (today's :0)", xr)
t.ok(fonts.xfsettingsd_running(), "xfsettingsd of this display found by /proc")
st = fonts.layers()
t.ok(not st["agree"] and not st["fontconfig"]["agree"] and st["fontconfig"]["values"].get("hintstyle") == "hintslight"
     and all(st[k]["agree"] for k in ("xsettings", "xresources")),
     "0.2.41: today's fonts.conf (hintslight under off): only fontconfig disagrees, until the next switch writes hintfull", st)
with open(fc) as f:
    _today0 = f.read()
with open(fc, "w") as f:
    f.write(fonts.fontconfig_with(_today0, fonts.WANT["off"]["fontconfig"]))
st = fonts.layers()
t.ok(st["agree"] and all(st[k]["agree"] for k in ("fontconfig", "xsettings", "xresources")),
     "layers(): all three agree with off once fonts.conf has the switch's off values (hintfull)", st)

# ---------------------------------------------------------------- crisp follows the setting live
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage, QPainter, QColor
from PyQt6.QtCore import QRect, Qt
app = QApplication([])
from nfua_common.qt import crisp


def crisp_levels():
    img = QImage(1400, 60, QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(2)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    crisp.draw_text(p, QRect(4, 4, 690, 22), Qt.AlignmentFlag.AlignVCenter, SAMPLE, "#000000", crisp.ui_font(9))
    p.end()
    return crisp.grey_levels(img)


t.eq(crisp_levels(), 2, "off: crisp.draw_text at ratio 2 = 2 grey levels (hard pixels)")
fired = []
stop = fonts.on_change(lambda: fired.append(fonts.smoothing()))
fonts.set_smoothing("on")
wait(lambda: (app.processEvents(), fired)[1], 4)
t.eq(fired[-1:], ["on"], "on_change told the app: on", fired)
n = crisp_levels()
t.ok(n > 100, "on: the same call now draws smooth text (> 100 grey levels), no restart", n)
t.eq(crisp.ui_font(9).styleStrategy(), crisp.QFont.StyleStrategy.PreferAntialias, "on: ui_font prefers antialias")
fonts.set_smoothing("off")
wait(lambda: (app.processEvents(), fired[-1:] == ["off"])[1], 4)
t.eq(fired[-1:], ["off"], "on_change told the app: off", fired)
t.eq(crisp_levels(), 2, "off again: hard pixels again")
stop()
fonts.set_smoothing("on")
time.sleep(0.4)
app.processEvents()
t.eq(fired[-1:], ["off"], "after stop() nothing more is called")
fonts.set_smoothing("off")

# ---------------------------------------------------------------- GTK and Qt model B follow the system layers
g0 = subprocess_levels(GTK_SAMPLE, GTK_1X)
t.eq(g0, 2, "GTK label, xsettings Antialias 0: 2 grey levels")
q0 = subprocess_levels(QT_B_SAMPLE, MODEL_B)
t.eq(q0, 2, "Qt label, Qt scaling off (model B), today's layers: 2 grey levels")

# the "on" values of each layer (what nfua-fonts will write); here set by hand in the sandbox
with open(fc) as f:
    today = f.read()
with open(fc, "w") as f:
    f.write(fonts.fontconfig_with(today, fonts.WANT["on"]["fontconfig"]))
t.eq(xfconf_set("/Xft/Antialias", "int", "1") or xfconf_set("/Xft/HintStyle", "string", "hintslight"), 0,
     "sandbox xfconf: Antialias 1, HintStyle hintslight")
xr = wait(lambda: (fonts.xresources_values() or {}).get("Xft.antialias") == "1" and fonts.xresources_values())
t.eq(((xr or {}).get("Xft.antialias"), (xr or {}).get("Xft.hintstyle")), ("1", "hintslight"),
     "xfsettingsd carried them into the X resources at once (no xrdb needed)", xr)
fonts.set_smoothing("on")
t.ok(fonts.layers()["agree"], "layers(): all agree with on", fonts.layers())
g1 = subprocess_levels(GTK_SAMPLE, GTK_1X)
t.ok(isinstance(g1, int) and g1 > 100, "GTK label, Antialias 1: smooth (> 100 grey levels)", g1)
q1 = subprocess_levels(QT_B_SAMPLE, dict(MODEL_B, NFUA_SHELL_FONT_SMOOTHING=None))
t.ok(isinstance(q1, int) and q1 > 100, "Qt model B label with fonts.qt_font, layers on: smooth (> 100)", q1)
q1b = subprocess_levels(QT_B_SAMPLE.replace("l.setFont(fonts.qt_font(f))", "l.setFont(f)"), MODEL_B)
t.ok(isinstance(q1b, int) and q1b > 100, "Qt model B label, plain font, layers on: smooth (a restarted Qt app follows)", q1b)

# back to today's values: byte-identical file, xsettings and resources as before
with open(fc) as f:
    back = fonts.fontconfig_with(f.read(), fonts.WANT["off"]["fontconfig"])
with open(fc, "w") as f:
    f.write(back)
t.eq(open(fc).read(), today, "fonts.conf back to the off bytes (today's file with hintfull, 0.2.41)")
xfconf_set("/Xft/Antialias", "int", "0")
xfconf_set("/Xft/HintStyle", "string", "hintfull")
fonts.set_smoothing("off")
xr = wait(lambda: (fonts.xresources_values() or {}).get("Xft.antialias") == "0" and fonts.xresources_values())
t.eq(((xr or {}).get("Xft.antialias"), (xr or {}).get("Xft.hintstyle")), ("0", "hintfull"), "X resources back to today's", xr)
t.eq(subprocess_levels(GTK_SAMPLE, GTK_1X), 2, "GTK hard pixels again")
t.eq(subprocess_levels(QT_B_SAMPLE, MODEL_B), 2, "Qt model B hard pixels again")
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
