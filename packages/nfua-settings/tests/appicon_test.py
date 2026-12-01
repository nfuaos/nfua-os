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

# ---- what this app installs
THEME = "nfua-settings"                        # theme icon name of the main launcher / menu entry
SIZES = appicon.LAUNCHER_SIZES                 # what install.py puts in hicolor (16 ... 256)
SCALABLE = False
SPECS = [str(z) for z in SIZES]
INSTALL = [sys.executable, os.path.join(ROOT, "install.py")]          # the real installer, in the sandbox HOME
UNDO = [sys.executable, os.path.join(ROOT, "install.py"), "--undo"]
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
import cpitems  # noqa: E402
themed = cpitems.theme_icons()                       # P2 (Wave B2 M-46): the names --list-pages gives other programs
cp_missing = [(n, z) for n, files in themed.items() for z in SIZES if z in files and not (
    os.path.isfile(os.path.join(hicolor, "%dx%d" % (z, z), "apps", n + ".png")) and
    sha(os.path.join(hicolor, "%dx%d" % (z, z), "apps", n + ".png")) == sha(files[z]))]
ok(len(themed) >= 20 and not cp_missing, "each Control Panel item's picture installed as nfua-settings-cp-<name>, byte for "
   "byte (%d names; missing %s)" % (len(themed), cp_missing[:4]))
r = subprocess.run(UNDO, capture_output=True, text=True, timeout=180, env=env)
ok(r.returncode == 0, "install.py --undo runs: %r" % (r.stderr or r.stdout)[-800:])
cp_left = [n for n in themed if any(os.path.exists(os.path.join(hicolor, "%dx%d" % (z, z), "apps", n + ".png")) for z in SIZES)]
ok(not cp_left, "--undo removed the Control Panel item icons (left: %s)" % cp_left[:4])
left = [sp for sp in SPECS if os.path.exists(os.path.join(hicolor, sp.replace("@", "x%s@" % sp.split("@")[0]) if "@" in sp else "%sx%s" % (sp, sp), "apps", THEME + ".png"))]
ok(not left, "--undo removed the icons (left: %s)" % left)

# ---- the System launcher + window: the user's pick cp-system-03-carbon (2026-11-20), every file as is
import pwd  # noqa: E402
import struct  # noqa: E402
sysfiles = appicon.files(appicon.SYSTEM)
ok(appicon.SYSTEM == "cp-system-03-carbon" and sorted(sysfiles) == [16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256],
   "System picture cp-system-03-carbon in its 11 sizes: %s" % sorted(sysfiles))


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


ok(all(png_size(p) == (z, z) for z, p in sysfiles.items()), "each System file is exactly its size")
vsrc = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Desktop", "NFUA concepts", "Control Panel", "System Pill Variants")
if os.path.isdir(vsrc):                                  # read only, when present
    ok(all(sha(p) == sha(os.path.join(vsrc, "png-full", "cp-system-03-carbon_%d.png" % z)) for z, p in sysfiles.items())
       and sha(appicon.svg(appicon.SYSTEM)) == sha(os.path.join(vsrc, "svg", "cp-system-03-carbon.svg")),
       "each System file = the user's source byte for byte")
sl = next((x for x in data["slots"] if x["id"] == "settings.system-app"), {})
ok(sl.get("source") == "Control Panel/System Pill Variants/cp-system-03-carbon"
   and sl.get("current") == "icons/app/cp-system-03-carbon_256.png", "slot settings.system-app: %r" % sl)

print("appicon: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
