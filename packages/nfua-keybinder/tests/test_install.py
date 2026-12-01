#!/usr/bin/python3
"""install.py in a throwaway home with the installer's fence: launcher, menu entry, icons, undo."""
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common.testing import offscreen  # noqa: E402
TMP = offscreen.setup(app="nfua-keybinder")
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("install")
home = os.environ["HOME"]
t.ok(home.startswith(TMP), "throwaway home", home)
env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=home)
run = lambda *a: subprocess.run([sys.executable, os.path.join(REPO, "install.py"), *a], capture_output=True, text=True,
                                env=env, timeout=120)
r = run()
t.eq(r.returncode, 0, "install", r.stderr[-300:])
binp = os.path.join(home, ".local", "bin", "nfua-keybinder")
desk = os.path.join(os.environ["XDG_DATA_HOME"], "applications", "nfua-keybinder.desktop")
t.ok(os.access(binp, os.X_OK) and "run.py" in open(binp).read(), "launcher", binp)
d = open(desk).read() if os.path.isfile(desk) else ""
t.ok("Name=Key Binder" in d and "Exec=%s" % binp in d and "Icon=nfua-keybinder" in d, "menu entry", d[:200])
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
ICONS = os.path.join(REPO, "icons", "app")
icons = [os.path.join(os.environ["XDG_DATA_HOME"], "icons", "hicolor", "%dx%d" % (s, s), "apps", "nfua-keybinder.png")
         for s in SIZES]
t.ok(all(os.path.isfile(p) for p in icons), "icons in all 11 hicolor sizes")
for s, p in zip(SIZES, icons):
    src = os.path.join(ICONS, "png-full", "cp-keyboard_%d.png" % s)
    same = os.path.isfile(p) and os.path.isfile(src) and open(p, "rb").read() == open(src, "rb").read()
    t.ok(same, "installed %dx%d = the user's picture byte for byte" % (s, s), p)
# the repo's copies are the picked files: SOURCE.txt hashes match
import hashlib  # noqa: E402
rows = [ln.split() for ln in open(os.path.join(ICONS, "SOURCE.txt")) if ln.strip() and not ln.startswith("#")]
t.eq(len(rows), 12, "SOURCE.txt: 11 PNGs + the SVG")
bad = [r[1] for r in rows if hashlib.sha256(open(os.path.join(ICONS, r[1]), "rb").read()).hexdigest() != r[0]]
t.eq(bad, [], "SOURCE.txt sha256 match the files")
# the slot points at the picture for every size (window icon follows), nothing drawn
from nfua_common import assets  # noqa: E402
m = assets.load(os.path.join(REPO, "assets", "slots.json"))
res = [m.resolve("keybinder.app", s) for s in SIZES]
t.ok(all(r.kind == "file" and os.path.dirname(os.path.dirname(r.path)) == ICONS for r in res),
     "slot keybinder.app resolves to icons/app for every size", [(r.kind, r.path) for r in res])
t.ok(all(r.path.endswith("cp-keyboard_%d.png" % s) for s, r in zip(SIZES, res)), "the PNG of each size")
from nfua_common.qt import assets as qassets  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
qa = widgets.offscreen_gui_app()
ic = qassets.icon(m, "keybinder.app")
sizes = sorted(s.width() for s in ic.availableSizes())
t.ok(not ic.isNull() and sizes == list(SIZES), "window icon from the slot: one pixmap per size", sizes)
inst = open(os.path.join(REPO, "install.py")).read()
t.ok("pixmap" not in inst and "QPainter" not in inst and "icon_file" in inst, "install.py copies, never draws")
r = subprocess.run([binp, "--version"], capture_output=True, text=True, env=env, timeout=60)
t.ok(r.returncode == 0 and r.stdout.startswith("nfua-keybinder"), "launcher runs", r.stdout + r.stderr)
r = run("--status")
t.ok(r.returncode == 0 and "installed" in r.stdout, "--status")
r = run("--undo")
t.eq(r.returncode, 0, "undo", r.stderr[-300:])
t.ok(not os.path.exists(binp) and not os.path.exists(desk) and not any(os.path.exists(p) for p in icons), "undo removes everything")
r = run("--bogus")
t.eq(r.returncode, 2, "unknown flag -> 2")
testing.qt_exit(t, app=qa)
