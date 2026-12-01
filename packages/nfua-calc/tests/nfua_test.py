#!/usr/bin/env python3
"""The move to the new names (run only through tests/all.sh: private screen, throwaway HOME):
the settings folder of the old name is copied once to ~/.config/nfua/calc (copy, never move; a
second start copies nothing and keeps the new values), and install.py in the sandbox home puts
the new launcher, menu entry and icons, does not create the old command (phase 4 wave 2c; a
leftover old link is left alone and --status still says installed), removes the old menu entry /
icons, and --undo removes exactly what it installed."""

import json
import os
import subprocess
import sys

D = os.environ.get("DISPLAY", "")
W = os.environ.get("W", "")
HOME = os.environ.get("HOME", "")
if D in ("", ":0", ":0.0") or not W or not HOME.startswith(W):
    sys.exit("refusing: run through tests/all.sh (shared hidden-screen harness, sandbox HOME)")

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401
from nfua_common import apps  # noqa: E402

RUN = [sys.executable, os.path.join(ROOT, "run.py")]
CFGH = os.environ["XDG_CONFIG_HOME"]
OLD = apps.names("nfua-calc", "command")[1:]
NEW_DIR = os.path.join(CFGH, "nfua", "calc")
PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL", what, flush=True)


def calc(*args, env=None):
    e = dict(os.environ)
    e.pop("NFUA_CALC_CONFIG_DIR", None)
    e.update(env or {})
    return subprocess.run(RUN + list(args), capture_output=True, text=True, timeout=30, env=e)


ok(bool(OLD), "the transition table knows the old name (%r)" % OLD)
old_dir = os.path.join(CFGH, OLD[0]) if OLD else os.path.join(CFGH, "missing")
os.makedirs(old_dir, exist_ok=True)
with open(os.path.join(old_dir, "settings.json"), "w") as f:
    json.dump({"mode": "programmer", "programmer": {"word": "WORD"}}, f)
with open(os.path.join(old_dir, "rates.json"), "w") as f:
    json.dump({"date": "01.01.2026", "rates": {}}, f)

# first start: copied
r = calc("--get", "mode")
ok(r.returncode == 0 and json.loads(r.stdout or "null") == "programmer", "first start reads the old settings: %r %r" % (r.stdout, r.stderr))
ok(os.path.isfile(os.path.join(NEW_DIR, "settings.json")), "settings.json copied to ~/.config/nfua/calc")
ok(os.path.isfile(os.path.join(NEW_DIR, "rates.json")), "the rates cache copied too")
ok(os.path.isfile(os.path.join(NEW_DIR, ".migrated-from")), "the copy is marked")
ok(os.path.isfile(os.path.join(old_dir, "settings.json")), "the old folder stays (copy, never move)")

# a change lands in the new folder only; a second start copies nothing
r = calc("--set", "mode", "scientific")
ok(r.returncode == 0, "--set works after the move: %r" % r.stderr)
with open(os.path.join(NEW_DIR, "settings.json")) as f:
    ok(json.load(f).get("mode") == "scientific", "the change is in the new file")
with open(os.path.join(old_dir, "settings.json")) as f:
    ok(json.load(f).get("mode") == "programmer", "the old file is untouched")
r = calc("--get", "mode")
ok(json.loads(r.stdout or "null") == "scientific", "second start keeps the new value (no second copy)")
r = calc("--get", "programmer.word")
ok(json.loads(r.stdout or "null") == "WORD", "nested values came along")

# --eval needs no settings and no Qt
r = calc("--eval", "2+3*4")
ok(r.returncode == 0 and json.loads(r.stdout).get("exact") == "14", "--eval: %r" % r.stdout)

# install.py in the sandbox home
bin_dir = os.path.join(HOME, ".local", "bin")
apps_dir = os.path.join(HOME, ".local", "share", "applications")
os.makedirs(apps_dir, exist_ok=True)
for o in OLD:                                   # an old install: menu entry + icon
    open(os.path.join(apps_dir, o + ".desktop"), "w").write("[Desktop Entry]\nName=old\n")
    ip = os.path.join(HOME, ".local/share/icons/hicolor/48x48/apps", o + ".png")
    os.makedirs(os.path.dirname(ip), exist_ok=True)
    open(ip, "wb").write(b"x")
e = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME)
r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")], capture_output=True, text=True, timeout=120, env=e)
ok(r.returncode == 0, "install.py installs: %r" % r.stderr[-500:])
launcher = os.path.join(bin_dir, "nfua-calc")
ok(os.access(launcher, os.X_OK), "the launcher nfua-calc")
desk = os.path.join(apps_dir, "nfua-calc.desktop")
txt = open(desk).read() if os.path.exists(desk) else ""
ok("Name=Calculator\n" in txt and "Icon=nfua-calc\n" in txt and "StartupWMClass=nfua-calc\n" in txt, "the menu entry")
ok(os.path.getsize(os.path.join(HOME, ".local/share/icons/hicolor/48x48/apps/nfua-calc.png")) > 100, "the icon drawn")
for o in OLD:
    link = os.path.join(bin_dir, o)
    ok(not os.path.lexists(link), "the old command %s is not created" % o)
    ok(not os.path.exists(os.path.join(apps_dir, o + ".desktop")), "the old menu entry is gone")
    ok(not os.path.exists(os.path.join(HOME, ".local/share/icons/hicolor/48x48/apps", o + ".png")), "the old icon is gone")
r = subprocess.run([launcher, "--eval", "1+1"], capture_output=True, text=True, timeout=30)
ok(r.returncode == 0 and '"2"' in r.stdout, "the new command runs")
r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--status"], capture_output=True, text=True, timeout=30, env=e)
ok(r.returncode == 0 and json.loads(r.stdout)["installed"], "--status says installed (no old link)")
# a leftover old link from an earlier install: a re-run leaves it alone, --status is not bothered
for o in OLD:
    os.symlink("nfua-calc", os.path.join(bin_dir, o))
r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")], capture_output=True, text=True, timeout=120, env=e)
ok(r.returncode == 0, "re-run with a leftover old link: %r" % r.stderr[-500:])
ok(all(os.path.islink(os.path.join(bin_dir, o)) and os.readlink(os.path.join(bin_dir, o)) == "nfua-calc" for o in OLD),
   "the leftover old link is left alone")
r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--status"], capture_output=True, text=True, timeout=30, env=e)
ok(r.returncode == 0 and json.loads(r.stdout)["installed"], "--status says installed (leftover old link)")
r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--undo"], capture_output=True, text=True, timeout=60, env=e)
ok(r.returncode == 0, "--undo runs")
ok(not os.path.lexists(launcher) and not os.path.exists(desk), "--undo removed launcher and menu entry")
ok(all(not os.path.lexists(os.path.join(bin_dir, o)) for o in OLD), "--undo removed the old link")

print("nfua: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
