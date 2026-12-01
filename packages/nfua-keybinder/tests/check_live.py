#!/usr/bin/python3
"""Checks of the --list --json output read from the private xfconfd and the hidden screen."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("live")
try:
    d = json.load(open(sys.argv[1]))
except Exception as e:
    t.ok(False, "--list --json gives JSON", e)
    sys.exit(t.finish())
src = {s["id"]: s for s in d["sources"]}
t.eq(src["xfconf-commands"]["how"], "xfconf-query", "read through the private xfconfd")
t.eq(d["xkb"]["origin"], "display", "XKB names read from the hidden screen")
t.eq(d["xkb"]["layout"], "us,ua", "layouts of the hidden screen")
t.eq(d["xkb"]["options"], ["caps:menu"], "option of the hidden screen")
b = {x["combo"]: x for x in d["bindings"] if x["state"] == "active"}
t.ok("Alt+K" in b and b["Alt+K"]["keys"] == ["AC08"] and b["Alt+K"]["kind"] == "program", "Alt+K from the private xfconfd", b.get("Alt+K"))
t.ok("Super+Space" in b and b["Super+Space"]["kind"] == "disabled", "disabled binding")
t.ok("Menu" in b and b["Menu"]["keys"] == ["CAPS", "COMP"], "Menu shortcut on Caps Lock and the Menu key (caps:menu alone)", [x for x in d["bindings"] if "CAPS" in x["keys"] or x["keysym"] == "Menu"])
t.ok("Mute" in b and b["Mute"]["label"] == "Mute" and b["Mute"]["kind"] == "shell", "media key = shell action")
t.ok("Super+Left" in b and b["Super+Left"]["label"] == "Snap left", "window manager key")
t.ok("Caps Lock" in b and b["Caps Lock"]["kind"] == "remap", "caps:menu remap")
t.eq(d["errors"], [], "no reader errors")
sys.exit(t.finish())
