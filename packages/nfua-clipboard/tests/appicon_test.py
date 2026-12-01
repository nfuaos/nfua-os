#!/usr/bin/env python3
"""The app icon is the user's "Apps & Admin Tools Carbon Unified" picture (run only through tests/all.sh: sandbox HOME).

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

# ---- what this app installs
THEME = "nfua-clipboard"                       # theme icon name of the menu entry / launcher
SIZES = (16, 22, 24, 32, 44, 48, 64, 96, 128, 256, 512)   # pixel sizes `trayicon.py --install` puts (1x and @2 folders)
SCALABLE = False                   # also scalable/apps/<THEME>.svg
import trayicon  # noqa: E402
SPECS = trayicon.APP_ICON_SPECS          # "16", "16@2" ...: hicolor folders of `trayicon.py --install`
# its app-icon step (the same function; the tray PNGs are written only by --write-tray)
INSTALL = [sys.executable, os.path.join(ROOT, "appicon.py"), "--install", THEME] + SPECS
UNDO = [sys.executable, os.path.join(ROOT, "appicon.py"), "--undo", THEME] + SPECS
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
        print("FAIL:", what)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def png_size(p):
    with open(p, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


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
ok(sorted({int(sp.split("@")[0]) * (2 if "@" in sp else 1) for sp in SPECS}) == sorted(SIZES), "SIZES = the pixel sizes of SPECS")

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
for spec in SPECS:
    z, _, k = spec.partition("@")
    px = int(z) * int(k or 1)
    p = os.path.join(hicolor, "%sx%s%s" % (z, z, "@" + k if k else ""), "apps", THEME + ".png")
    ok(os.path.isfile(p) and sha(p) == sha(appicon.files()[px]), "installed %sx%s%s/apps/%s.png = the set's %s_%d.png" % (z, z, "@" + k if k else "", THEME, appicon.NAME, px))
sp = os.path.join(hicolor, "scalable", "apps", THEME + ".svg")
if SCALABLE:
    ok(os.path.isfile(sp) and sha(sp) == sha(appicon.svg()), "installed scalable/apps/%s.svg = the set's SVG" % THEME)
else:
    ok(not os.path.exists(sp), "no scalable icon of an older install shadows the PNGs")
r = subprocess.run(UNDO, capture_output=True, text=True, timeout=180, env=env)
ok(r.returncode == 0, "install.py --undo runs: %r" % (r.stderr or r.stdout)[-800:])
left = [sp for sp in SPECS if os.path.exists(os.path.join(hicolor, sp.replace("@", "x%s@" % sp.split("@")[0]) if "@" in sp else "%sx%s" % (sp, sp), "apps", THEME + ".png"))]
ok(not left, "--undo removed the icons (left: %s)" % left)

# trayicon.py --install must not write into the app folder (the tray PNGs are tracked renders)
import glob
import tempfile
TRAY = sorted(glob.glob(os.path.join(ROOT, "icons", "tray-*.png")))
before = {p: (sha(p), os.stat(p).st_mtime_ns) for p in TRAY}
r = subprocess.run([sys.executable, os.path.join(ROOT, "trayicon.py"), "--install"], capture_output=True, text=True,
                   timeout=180, env=env)
ok(r.returncode == 0 and "installed" in r.stdout and "tray icons" not in r.stdout, "trayicon.py --install runs: %r" % (r.stderr or r.stdout)[-300:])
ok(TRAY and before == {p: (sha(p), os.stat(p).st_mtime_ns) for p in TRAY}, "--install left icons/tray-*.png untouched")
subprocess.run(UNDO, capture_output=True, text=True, timeout=180, env=env)
with tempfile.TemporaryDirectory(dir=HOME) as td:
    r = subprocess.run([sys.executable, os.path.join(ROOT, "trayicon.py"), "--write-tray", td], capture_output=True,
                       text=True, timeout=180, env=env)
    made = sorted(os.listdir(td))
    ok(r.returncode == 0 and made == sorted(os.path.basename(p) for p in TRAY), "--write-tray DIR renders the tray PNGs there: %s" % made)
ok(before == {p: (sha(p), os.stat(p).st_mtime_ns) for p in TRAY}, "--write-tray DIR left icons/ untouched too")

print("appicon: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
