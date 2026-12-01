"""The start / stop shortcuts (hotkeys.py, install.py, `--set keys`) on the harness's private xfconfd
with a throwaway HOME: never the real keyboard settings.

A fresh desktop gets Super+H and Scroll Lock; a desktop where Scroll Lock already runs Dictation's
OLD command (this PC) keeps it exactly as it was; a key that runs something else is never taken
over; `--undo` puts back exactly what was there; `--set keys` binds at once and puts back the
keys taken off the list. Plus the parser, the labels and the flush keys a laptop has.
"""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate hotkeys")
HOME = os.environ.get("HOME", "")
if not (HOME.startswith("/tmp/") or "/.cache/" in HOME):
    print("FAIL not a throwaway HOME: %s" % HOME)
    sys.exit(1)

import wire  # noqa: E402
import hotkeys  # noqa: E402
import dictated  # noqa: E402

BIN = os.path.join(HOME, ".local", "bin")
NEW = os.path.join(BIN, "nfua-dictate")
OLD = [os.path.join(BIN, n) for n in wire.old_names()]
for k in [k for k in os.environ if k.startswith("NFUA_DICTATE_")]:
    del os.environ[k]
ENV = dict(os.environ, NFUA_DICTATE_CONFIG_TEST="1")


def xq(*args):
    r = subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", *args], capture_output=True, text=True)
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


def key(accel):
    return xq("-p", "/commands/custom/" + accel)


def setkey(accel, command):
    subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/" + accel,
                    "-n", "-t", "string", "-s", command], capture_output=True)


def clear(*accels):
    for a in accels:
        subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/" + a, "-r", "-R"],
                       capture_output=True)


def install(*args):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), *args], env=ENV, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def client(*args):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "nfua-dictate"), *args], env=ENV, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


# the parser and the labels
t.eq(hotkeys.parse("<Super>h, Scroll_Lock"), ["<Super>h", "Scroll_Lock"], "keys: Xfce combinations, comma separated")
t.eq(hotkeys.parse("<Control><Super>H,<Primary><Super>h"), ["<Primary><Super>H"], "Control = Primary; one combination once")
for bad in ("<Hyper>h", "Super+H", "<Super>nosuchkey"):
    try:
        hotkeys.parse(bad)
        t.ok(False, "refused: %r" % bad)
    except ValueError as e:
        t.ok(True, "refused: %r (%s)" % (bad, e))
t.eq([hotkeys.label(a) for a in ("<Super>h", "Scroll_Lock", "<Super>Return", "KP_0", "KP_Decimal")],
     ["Super+H", "Scroll Lock", "Super+Enter", "Num 0", "Del"], "labels a person reads")
t.ok(hotkeys.runs("env DISPLAY=:0.0 /home/u/.local/bin/old-dictate", {"nfua-dictate", "old-dictate"}),
     "an `env VAR=… /path/old-command` shortcut counts as this app")
# flush keys a laptop has: Super+Enter (Mod4) next to the number pad's keys
fk = dictated.flush_keys()
t.ok((0xff0d, 64) in fk and (0xffb0, 0) in fk, "flush keys: Num 0 and Super+Enter (Return + Mod4Mask)", fk)

t.ok(hotkeys.available(), "the private xfconfd answers")
clear("<Super>h", "Scroll_Lock", "<Super>j")
t.eq(key("<Super>h"), None, "the private screen starts with no Super+H shortcut")

# 1. a fresh desktop: both defaults bound to the new command
rc, out = install()
t.ok(rc == 0, "install runs", out)
t.eq((key("<Super>h"), key("Scroll_Lock")), (NEW, NEW), "fresh desktop: Super+H and Scroll Lock -> nfua-dictate", out)
t.ok("Super+H: bound" in out, "install says what it bound", out)
rc, out = install("--undo")
t.eq((key("<Super>h"), key("Scroll_Lock")), (None, None), "undo: both gone again", out)

# 2. this PC: Scroll Lock already runs the OLD command, Alt+Scroll Lock something else
old_cmd = OLD[0] if OLD else NEW                  # no old name left: the new command
setkey("Scroll_Lock", old_cmd)
setkey("<Alt>Scroll_Lock", "/usr/local/bin/brightness-toggle 0")
rc, out = install()
t.eq(key("Scroll_Lock"), old_cmd, "this PC: Scroll Lock keeps running exactly what it ran", out)
t.eq(key("<Super>h"), NEW, "... and Super+H is added", out)
t.eq(key("<Alt>Scroll_Lock"), "/usr/local/bin/brightness-toggle 0", "Alt+Scroll Lock untouched")
t.ok("Scroll Lock: already runs it (kept)" in out, "install says Scroll Lock was kept", out)
rc, out = install("--status")
t.ok('"keep"' in out and "Scroll_Lock" in out, "--status lists the shortcuts and what they do", out)
rc, out = install("--undo")
t.eq((key("<Super>h"), key("Scroll_Lock")), (None, old_cmd), "undo: Super+H gone, Scroll Lock as it was", out)

# 3. a key that runs something else is never taken over
setkey("<Super>h", "/usr/bin/some-other-app")
rc, out = install()
t.eq(key("<Super>h"), "/usr/bin/some-other-app", "Super+H taken by another app: left alone", out)
t.ok("taken by /usr/bin/some-other-app" in out, "... and reported as taken", out)
install("--undo")
t.eq(key("<Super>h"), "/usr/bin/some-other-app", "undo leaves the other app's key alone")
clear("<Super>h")
subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/xfwm4/custom/<Super>h", "-n", "-t", "string",
                "-s", "hide_window_key"], capture_output=True)
t.eq([p["do"] for p in hotkeys.plan(["<Super>h"], {"nfua-dictate"})], ["taken"], "a window-manager shortcut counts as taken")
subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/xfwm4/custom/<Super>h", "-r"], capture_output=True)

# 4. --set keys binds at once and puts back what it bound before and no longer lists
clear("Scroll_Lock")
install()
t.eq((key("<Super>h"), key("Scroll_Lock")), (NEW, NEW), "before --set: the two defaults")
rc, out = client("--set", "keys", "<Super>j")
t.ok(rc == 0, "--set keys <Super>j", out)
t.eq((key("<Super>j"), key("<Super>h"), key("Scroll_Lock")), (NEW, None, None),
     "--set keys: Super+J bound, Super+H and Scroll Lock put back (they were free)", out)
rc, out = client("--set", "keys", "Super+J")
t.ok(rc == 1 and key("<Super>j") == NEW, "--set keys with a wrong combination: refused, nothing changed", out)
rc, out = client("--get", "keys")
t.eq(out.strip(), '"<Super>j"', "--get keys")
install("--undo")
t.eq(key("<Super>j"), None, "undo after --set: nothing of Dictation's left")
clear("Scroll_Lock", "<Alt>Scroll_Lock")
sys.exit(t.finish())
