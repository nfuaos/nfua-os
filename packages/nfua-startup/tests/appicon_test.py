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
THEME = "nfua-startup"                        # theme icon name of the menu entry / launcher
OLD = "autorunstuner"                          # the name before the rename
SIZES = (16, 24, 32, 48, 64, 96, 128, 192, 256)                        # hicolor sizes install.sh puts
OLD_SIZES = (22,)                  # an older install's sizes the set lacks: install.sh removes them
ALL_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)              # the set's png-full sizes, all carried
SCALABLE = False                   # also scalable/apps/<THEME>.svg
INSTALL = ["bash", os.path.join(ROOT, "install.sh")]
UNDO = INSTALL + ["--undo"]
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


def read_rows(folder):
    out = {}
    with open(os.path.join(folder, "SOURCE.txt"), encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                h, name, made = line.rstrip("\n").split("  ", 2)
                out[name] = (h, made)
    return out


# the No Margins set for the taskbar button: every size, byte for byte from the set's No Margins folder
trows = read_rows(appicon.TASKBAR_FOLDER)
tcarried = sorted(n for n in os.listdir(appicon.TASKBAR_FOLDER) if n != "SOURCE.txt")
ok(sorted(trows) == tcarried, "taskbar SOURCE.txt lists exactly the carried files")
for name, (h, made) in trows.items():
    p = os.path.join(appicon.TASKBAR_FOLDER, name)
    ok(os.path.isfile(p) and sha(p) == h, "taskbar %s has the sha256 SOURCE.txt records" % name)
    ok(made == "No Margins/" + ("svg/" if name.endswith(".svg") else "png-full/") + name, "taskbar %s comes from the No Margins set's own file (%r)" % (name, made))
tf = appicon.files(appicon.TASKBAR_FOLDER)
ok(sorted(tf) == list(ALL_SIZES), "taskbar set carries all 11 sizes: %s" % sorted(tf))
for z, p in tf.items():
    ok(png_size(p) == (z, z), "taskbar %s is %d x %d px" % (os.path.basename(p), z, z))
ok(os.path.isfile(appicon.svg(appicon.TASKBAR_FOLDER)), "the No Margins SVG is carried")
for z in tf:
    ok(sha(tf[z]) != sha(appicon.files()[z]), "taskbar %d px differs from the normal picture (the No Margins one)" % z)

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
    ok(made == "png-full/%s_%d.png" % (appicon.NAME, z),
       "%s is the set's own file for that size, never rendered or resampled (%r)" % (os.path.basename(p), made))
ok(sorted(appicon.files()) == list(ALL_SIZES), "all 11 sizes of the set are carried: %s" % sorted(appicon.files()))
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
ts = next((s for s in data["slots"] if s["id"] == appicon.TASKBAR_SLOT), {})
ok(ts.get("source") == appicon.TASKBAR_SOURCE and ts.get("origin") == "ours", "taskbar slot names the No Margins set: %r" % ts)
r = assets.load(mf).resolve(appicon.TASKBAR_SLOT, 256)
ok(r.kind == "file" and sha(r.path) == sha(tf[256]), "the taskbar slot resolves to the No Margins 256 px picture: %r" % r)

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
    for name, (h, made) in trows.items():
        src = os.path.join(setdir, made)
        ok(os.path.isfile(src) and sha(src) == h, "taskbar %s equals the set's %s" % (name, made))
        seen += 1
    break
print("set reachable: %s (%d files compared)" % ("yes" if seen else "no", seen))

# install in the sandbox HOME
data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
hicolor = os.path.join(data_home, "icons", "hicolor")
env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME)
for z in OLD_SIZES:                    # what an older install left (the old picture)
    d = os.path.join(hicolor, "%dx%d" % (z, z), "apps")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, THEME + ".png"), "wb") as f:
        f.write(b"old")
# an older install's state: settings under the old name, its login check and command
cfg_home = os.path.join(HOME, ".config")
old_cfg = os.path.join(cfg_home, OLD)
os.makedirs(old_cfg)
with open(os.path.join(old_cfg, "config.json"), "w") as f:
    f.write('{"version": 1, "choices": {"snipwatch": false}}')
os.makedirs(os.path.join(cfg_home, "autostart"), exist_ok=True)
old_hook = os.path.join(cfg_home, "autostart", OLD + "-check.desktop")
with open(old_hook, "w") as f:
    f.write("[Desktop Entry]\nType=Application\nExec=true\n")
r = subprocess.run(INSTALL, capture_output=True, text=True, timeout=180, env=env)
ok(r.returncode == 0, "install.py runs: %r" % (r.stderr or r.stdout)[-800:])
for z in SIZES:
    p = os.path.join(hicolor, "%dx%d" % (z, z), "apps", THEME + ".png")
    ok(os.path.isfile(p) and sha(p) == sha(appicon.files()[z]), "installed %dx%d/apps/%s.png = the set's %s_%d.png" % (z, z, THEME, appicon.NAME, z))
for z in OLD_SIZES:
    ok(not os.path.exists(os.path.join(hicolor, "%dx%d" % (z, z), "apps", THEME + ".png")), "the old picture's %d px file is gone" % z)
new_cfg = os.path.join(cfg_home, "nfua", "startup")
moved = [n for n in os.listdir(cfg_home) if n.startswith(OLD + ".migrated-")]
ok(os.path.isfile(os.path.join(new_cfg, "config.json")) and "snipwatch" in open(os.path.join(new_cfg, "config.json")).read(),
   "settings copied to ~/.config/nfua/startup")
ok(not os.path.exists(old_cfg) and len(moved) == 1, "the old settings folder renamed, not deleted: %s" % moved)
hook = os.path.join(cfg_home, "autostart", THEME + "-check.desktop")
ok(os.path.isfile(hook) and not os.path.exists(old_hook), "login check under the new name, the old one gone (never two)")
bin_dir = os.path.join(HOME, ".local", "bin")
ok(os.path.realpath(os.path.join(bin_dir, THEME)) == os.path.join(ROOT, "run.py"), "command nfua-startup")
ok(os.path.realpath(os.path.join(bin_dir, OLD)) == os.path.join(ROOT, "run.py"), "old command kept for outside callers")
alias = os.path.join(data_home, "applications", OLD + ".desktop")
atxt = open(alias, encoding="utf-8").read() if os.path.isfile(alias) else ""
ok("NoDisplay=true" in atxt and "Icon=nfua-startup" in atxt, "old launcher kept as a hidden alias: %r" % atxt[-120:])
ok(not any(os.path.exists(os.path.join(hicolor, "%dx%d" % (z, z), "apps", OLD + ".png")) for z in SIZES),
   "no icon installed under the old name")
r2 = subprocess.run(INSTALL, capture_output=True, text=True, timeout=180, env=env)
ok(r2.returncode == 0 and os.path.isdir(new_cfg) and
   len([n for n in os.listdir(cfg_home) if n.startswith(OLD + ".migrated-")]) == 1, "install again over the new state: fine, nothing moved twice")
entry = os.path.join(data_home, "applications", THEME + ".desktop")
txt = open(entry, encoding="utf-8").read() if os.path.isfile(entry) else ""
ok("\nName=NFUA Startup\n" in txt and "autoruns;" not in txt.lower() and "StartupWMClass=nfua-startup" in txt and "NoDisplay" not in txt,
   "the menu entry: Name=NFUA Startup, class nfua-startup, no 'autoruns' keyword: %r" % txt[:240])
sp = os.path.join(hicolor, "scalable", "apps", THEME + ".svg")
if SCALABLE:
    ok(os.path.isfile(sp) and sha(sp) == sha(appicon.svg()), "installed scalable/apps/%s.svg = the set's SVG" % THEME)
else:
    ok(not os.path.exists(sp), "no scalable icon of an older install shadows the PNGs")
r = subprocess.run(UNDO, capture_output=True, text=True, timeout=180, env=env)
ok(r.returncode == 0, "install.py --undo runs: %r" % (r.stderr or r.stdout)[-800:])
left = [z for z in SIZES if os.path.exists(os.path.join(hicolor, "%dx%d" % (z, z), "apps", THEME + ".png"))]
ok(not left, "--undo removed the icons (left: %s)" % left)
ok(os.path.isfile(os.path.join(old_cfg, "config.json")) and not [n for n in os.listdir(cfg_home) if n.startswith(OLD + ".migrated-")],
   "--undo put the old settings folder back")
ok(not any(os.path.lexists(p) for p in (hook, alias, entry, os.path.join(bin_dir, THEME), os.path.join(bin_dir, OLD))),
   "--undo removed launchers, commands and the login check")

print("appicon: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
