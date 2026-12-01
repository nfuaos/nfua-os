"""The shortcuts that start listening (hotkeys.py, install.py, `--set keys`) on the harness's private
xfconfd with a throwaway HOME: never the real keyboard settings.

A fresh desktop gets Super+C and Menu; on a desktop like this PC (Menu = the Claude app, the
physical Menu key = Multi_key running Voice's OLD command) Menu is left to its app, Multi_key stays
exactly as it was and Super+C is added; a key that runs something else is never taken over;
`--undo` puts back exactly what was there; `--set keys` binds at once and puts back the keys taken
off the list.
"""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("voice hotkeys")
HOME = os.environ.get("HOME", "")
if not (HOME.startswith("/tmp/") or "/.cache/" in HOME):
    print("FAIL not a throwaway HOME: %s" % HOME)
    sys.exit(1)

import wire  # noqa: E402
import hotkeys  # noqa: E402

BIN = os.path.join(HOME, ".local", "bin")
NEW = os.path.join(BIN, "nfua-voice")
OLD = [os.path.join(BIN, n) for n in wire.old_names()]
for k in [k for k in os.environ if k.startswith("NFUA_VOICE_")]:
    del os.environ[k]
ENV = dict(os.environ, NFUA_VOICE_CONFIG_TEST="1")


def key(accel):
    r = subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/" + accel],
                       capture_output=True, text=True)
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


def setkey(accel, command):
    subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/" + accel,
                    "-n", "-t", "string", "-s", command], capture_output=True)


def clear(*accels):
    for a in accels:
        subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/" + a, "-r", "-R"],
                       capture_output=True)


def run(script, *args):
    r = subprocess.run([sys.executable, os.path.join(ROOT, script), *args], env=ENV, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


t.ok(hotkeys.available(), "the private xfconfd answers")
t.eq(hotkeys.labels(hotkeys.parse("<Super>c,Menu")), ["Super+C", "Menu"], "default keys: Super+C, Menu")
clear("<Super>c", "Menu", "Multi_key", "<Super>k")

# 1. a fresh desktop: both defaults bound to the new command
rc, out = run("install.py")
t.ok(rc == 0, "install runs", out)
t.eq((key("<Super>c"), key("Menu")), (NEW, NEW), "fresh desktop: Super+C and Menu -> nfua-voice", out)
rc, out = run("install.py", "--undo")
t.eq((key("<Super>c"), key("Menu")), (None, None), "undo: both gone again", out)

# 2. this PC: Menu (Caps Lock) runs the Claude app, the Menu key's Multi_key runs the OLD command
old_cmd = OLD[0] if OLD else NEW                  # no old name left: the new command
setkey("Menu", "/usr/local/bin/claude-app")
setkey("Multi_key", old_cmd)
rc, out = run("install.py")
t.eq(key("Menu"), "/usr/local/bin/claude-app", "this PC: Menu stays the Claude app's (taken, left alone)", out)
t.eq(key("Multi_key"), old_cmd, "the Menu key (Multi_key) keeps running exactly what it ran")
t.eq(key("<Super>c"), NEW, "... and Super+C is added", out)
t.ok("Menu: taken by /usr/local/bin/claude-app" in out, "install says Menu is taken", out)
rc, out = run("install.py", "--status")
t.ok('"taken"' in out and '"bind"' not in out, "--status: Super+C kept (ours), Menu taken", out)
rc, out = run("install.py", "--undo")
t.eq((key("<Super>c"), key("Menu"), key("Multi_key")), (None, "/usr/local/bin/claude-app", old_cmd),
     "undo: Super+C gone, Menu and Multi_key as they were", out)

# 3. --set keys binds at once, puts back what it bound before and no longer lists
clear("Menu", "Multi_key")
run("install.py")
rc, out = run("nfua-voice", "--set", "keys", "<Super>k,Multi_key")
t.ok(rc == 0, "--set keys <Super>k,Multi_key", out)
t.eq((key("<Super>k"), key("Multi_key"), key("<Super>c"), key("Menu")), (NEW, NEW, None, None),
     "--set keys: Super+K and Multi_key bound, Super+C and Menu put back (they were free)", out)
rc, out = run("nfua-voice", "--set", "keys", "<Nope>k")
t.ok(rc == 1 and key("<Super>k") == NEW, "--set keys with a wrong combination: refused, nothing changed", out)
env = {k: v for k, v in ENV.items() if k != "NFUA_VOICE_CONFIG_TEST"}
r = subprocess.run([sys.executable, os.path.join(ROOT, "nfua-voice"), "--set", "keys", "<Super>c"], env=env,
                   capture_output=True, text=True)
t.ok(r.returncode == 1 and key("<Super>k") == NEW and key("<Super>c") is None,
     "from a Claude session / the harness --set keys is refused (nothing bound)", r.stderr)
run("install.py", "--undo")
t.eq((key("<Super>k"), key("Multi_key")), (None, None), "undo after --set: nothing of Voice's left")
sys.exit(t.finish())
