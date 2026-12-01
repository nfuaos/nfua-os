#!/usr/bin/env python3
"""The app icon is the user's "Apps & Admin Tools" picture (run only through tests/all.sh: sandbox HOME).

- icons/app/SOURCE.txt lists every carried file with its sha256 and they match; each PNG has the
  pixel size its name says; every size install.py puts in hicolor is carried.
- assets/slots.json: the app slot names the set as its source, current = its carried 256 px file,
  origin ours,
  and the library's manifest check finds no problem.
- the set itself, when it can be reached (the slot's source under the source roots, e.g.
  $NFUA_ASSETS_DIR): its files equal the carried ones byte for byte.
- install.py in the sandbox HOME puts every size in hicolor with the carried bytes (so the set's);
  --undo takes them away."""
import hashlib
import json
import os
import pwd
import struct
import subprocess
import sys

HOME = os.environ.get("HOME", "")
if not HOME or os.path.realpath(HOME) == os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir):
    sys.exit("refusing: run through tests/all.sh (sandbox HOME)")

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
try:
    import wire  # noqa: E402,F401  (finds the library)
except ImportError:                     # an app not yet on the new names: the harness's PYTHONPATH / $NFUA_COMMON
    if os.environ.get("NFUA_COMMON"):
        sys.path.insert(0, os.environ["NFUA_COMMON"])
import appicon  # noqa: E402
from nfua_common import assets  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402

# ---- what this app installs
THEME = "nfua-taskmgr"                       # theme icon name of the menu entry / launcher
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)                         # hicolor sizes install.py puts
SCALABLE = False                   # also scalable/apps/<THEME>.svg
# install.py's icon step (the same appicon.install_files call; a real install.py run also builds and
# copies the binaries, which tests/test_install.py never does): checked below to be what install.py runs
INSTALL = [sys.executable, os.path.join(ROOT, "appicon.py"), "--install", THEME] + [str(z) for z in SIZES]
UNDO = [sys.executable, os.path.join(ROOT, "appicon.py"), "--undo", THEME] + [str(z) for z in SIZES]
# ----

PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
        print("PASS", what)
    else:
        FAIL.append(what)
        print("   FAIL", what)                # the style tests/all.sh shows


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def png_size(p):
    with open(p, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


# install.py names the theme icon and installs it through appicon at these sizes
with open(os.path.join(ROOT, "install.py"), encoding="utf-8") as f:
    _ins = f.read()
ok('ICON = "%s"' % THEME in _ins and "ICON_SIZES = (%s)" % ", ".join('"%d"' % z for z in SIZES) in _ins,
   "install.py: theme icon %s at %s" % (THEME, SIZES))
ok(_ins.count("Icon={ICON}") == 2 and "appicon.install(i, ICON, [int(z) for z in ICON_SIZES])" in _ins
   and "i.undo()" in _ins, "install.py: launcher and login entry name it; install puts it through the installer, --undo takes it back")

ok("Windows 10" not in _ins and "Autoruns Tuner" not in _ins, "install.py: launcher, login entry and messages carry no old names")

# the window icon: the PNGs embedded as Qt resources (CMakeLists.txt) -> the binary's own picture
BIN = os.environ.get("TM_BIN") or os.path.join(os.environ.get("TM_BUILD") or os.path.join(ROOT, "build"), "nfua-taskmgr")
shot = os.path.join(HOME, "appicon-256.png")
env0 = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
r = subprocess.run([BIN, "--save-icon", shot], capture_output=True, text=True, timeout=60, env=dict(env0, QT_QPA_PLATFORM="offscreen"))
ok(r.returncode == 0 and os.path.isfile(shot), "the binary saves its icon (%s): %r" % (BIN, r.stderr[-300:]))
if os.path.isfile(shot):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt6.QtGui import QImage
    # compared premultiplied, the form a QPixmap holds (saving it unpremultiplies a few faint edge
    # pixels by one step; the embedded resource itself is the set's file byte for byte)
    F = QImage.Format.Format_ARGB32_Premultiplied
    a = QImage(shot).convertToFormat(F)
    b = QImage(os.path.join(appicon.FOLDER, "%s_256.png" % appicon.NAME)).convertToFormat(F)
    ok(a.size() == b.size() and a == b, "the window icon at 256 px is the set's app-taskmgr_256.png pixel for pixel")

# carried files and their record
rows = {}
with open(os.path.join(appicon.FOLDER, "SOURCE.txt"), encoding="utf-8") as f:
    for line in f:
        if line.strip() and not line.startswith("#"):
            h, name, made = line.rstrip("\n").split("  ", 2)
            rows[name] = (h, made)
carried = sorted(n for n in os.listdir(appicon.FOLDER) if n != "SOURCE.txt")
ok(sorted(rows) == carried, "SOURCE.txt lists exactly the carried files: %s vs %s" % (sorted(rows), carried))
for name, (h, made) in rows.items():
    p = os.path.join(appicon.FOLDER, name)
    ok(os.path.isfile(p) and sha(p) == h, "%s has the sha256 SOURCE.txt records" % name)
for z, p in appicon.files().items():
    ok(png_size(p) == (z, z), "%s is %d x %d px (%r)" % (os.path.basename(p), z, z, png_size(p)))
    made = rows.get(os.path.basename(p), ("", ""))[1]
    ok(made == "png-full/%s_%d.png" % (appicon.NAME, z) or made.startswith("rendered from svg/%s.svg at %d px" % (appicon.NAME, z)),
       "%s comes from the set's own file for that size or its SVG, never another PNG (%r)" % (os.path.basename(p), made))
ok(os.path.isfile(appicon.svg()), "the set's SVG is carried")
for z in SIZES:
    ok(z in appicon.files(), "size %d (installed) is carried" % z)

# the slot
mf = os.path.join(ROOT, "assets", "slots.json")
with open(mf, encoding="utf-8") as f:
    data = json.load(f)
slot = next((s for s in data["slots"] if s["id"] == appicon.SLOT), None)
ok(slot is not None, "slot %s in assets/slots.json" % appicon.SLOT)
slot = slot or {}
ok(slot.get("source") == appicon.SOURCE, "the slot's source is the set's picture: %r" % slot.get("source"))
ok(slot.get("current") == "icons/app/%s_256.png" % appicon.NAME, "the slot's current picture is the carried 256 px file: %r" % slot.get("current"))
r = assets.load(mf).resolve(appicon.SLOT, 256)
ok(r.kind == "file" and os.path.isfile(r.path) and sha(r.path) == sha(appicon.files()[256]), "the slot resolves to the set's 256 px picture: %r" % r)
ok(slot.get("origin") == "ours", "origin ours")
ok(not str(slot.get("source", "")).startswith("/"), "the source is relative to the source roots")
res = assets.check(mf)
ok(not res["problems"], "manifest check: %r" % res["problems"])
ok(not [w for w in res["warnings"] if w.startswith(appicon.SLOT + ":")], "no warning for the app slot: %r" % res["warnings"])

# the set itself, when reachable
seen = 0
for cand in assets.source_candidates(appicon.SOURCE):
    pngdir = os.path.dirname(cand)
    if not os.path.isfile(os.path.join(pngdir, "%s_256.png" % appicon.NAME)):
        continue
    setdir = os.path.dirname(pngdir)
    for name, (h, made) in rows.items():
        if made.startswith(("png-full/", "svg/")):
            src = os.path.join(setdir, made)
            ok(os.path.isfile(src) and sha(src) == h, "%s equals the set's %s" % (name, made))
            seen += 1
    break
print("set reachable: %s (%d files compared)" % ("yes" if seen else "no", seen))

# install in the sandbox HOME
data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
hicolor = os.path.join(data_home, "icons", "hicolor")
env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME)
r = subprocess.run(INSTALL, capture_output=True, text=True, timeout=180, env=env)
ok(r.returncode == 0, "install.py runs: %r" % (r.stderr or r.stdout)[-800:])
for z in SIZES:
    p = os.path.join(hicolor, "%dx%d" % (z, z), "apps", THEME + ".png")
    ok(os.path.isfile(p) and sha(p) == sha(appicon.files()[z]), "installed %dx%d/apps/%s.png = the set's %s_%d.png" % (z, z, THEME, appicon.NAME, z))
sp = os.path.join(hicolor, "scalable", "apps", THEME + ".svg")
if SCALABLE:
    ok(os.path.isfile(sp) and sha(sp) == sha(appicon.svg()), "installed scalable/apps/%s.svg = the set's SVG" % THEME)
else:
    ok(not os.path.exists(sp), "no scalable icon of an older install shadows the PNGs")
r = subprocess.run(UNDO, capture_output=True, text=True, timeout=180, env=env)
ok(r.returncode == 0, "install.py --undo runs: %r" % (r.stderr or r.stdout)[-800:])
left = [z for z in SIZES if os.path.exists(os.path.join(hicolor, "%dx%d" % (z, z), "apps", THEME + ".png"))]
ok(not left, "--undo removed the icons (left: %s)" % left)

print("== appicon: %d passed, %d failed" % (PASS, len(FAIL)))
qt_exit(1 if FAIL else 0)
