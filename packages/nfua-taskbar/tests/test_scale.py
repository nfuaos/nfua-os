#!/usr/bin/env python3
"""Fractional shell scale (H-20): config.effective() against the REAL library API
(nfua_common.scale.shell_scale(), found the way the taskbar finds it, through wire.py), no
stand-in of the scale module. The shell scale comes from a throwaway scale.json
($NFUA_SHELL_SCALE_FILE); no display, a throwaway HOME / config / runtime folder, never the real ones.

At a fractional scale S the sign-in step gives GTK the whole scale floor(S), so the bar's logical
px sizes must grow by S / floor(S): the modern bar (48) is 72 at 1.5 and 84 at 1.75."""
import json
import math
import os
import sys
import tempfile

for k in ("DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS", "NFUA_SHELL_SCALE"):
    os.environ.pop(k, None)
TMP = tempfile.mkdtemp(prefix="taskbar-scale-test-")
os.environ["HOME"] = os.path.join(TMP, "home")
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "home", ".config")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(TMP, "run")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(TMP, "tbcfg")
os.environ["NFUA_SHELL_SCALE_DEFAULT"] = "2"          # no file: never read the real screen
for d in ("home/.config", "run", "tbcfg"):
    os.makedirs(os.path.join(TMP, d), mode=0o700, exist_ok=True)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wire  # noqa: E402,F401  (puts the library on the path, as the taskbar does)
import config  # noqa: E402
from nfua_common import scale  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


N = [0]


def at(s):
    """Point the library at a new scale.json holding S (a new file each time: no cached read)."""
    N[0] += 1
    p = os.path.join(TMP, "scale-%d.json" % N[0])
    with open(p, "w") as f:
        f.write(s if isinstance(s, str) else json.dumps({"scale": s}))
    os.environ["NFUA_SHELL_SCALE_FILE"] = p


def eff(gtk_scale=None, **over):
    stored = json.loads(json.dumps(config.DEFAULTS))
    config._merge(stored, over)
    return config.effective(stored, gtk_scale)


check("the library the taskbar loads has the shell scale (no stand-in)",
      callable(getattr(scale, "shell_scale", None)), scale.__file__)
check("... and it is the real module, from the library folder", "nfua_common" in scale.__file__, scale.__file__)

at(1.5)
check("the library reads 1.5 from the file", scale.shell_scale() == 1.5, scale.shell_scale())
check("fractional_scale at 1.5 = 1.5 (GTK scale 1)", config.fractional_scale() == 1.5, config.fractional_scale())
m = eff(style="modern")
check("modern, normal at 1.5: height 72 (48 x 1.5)", m["height"] == 72, m["height"])
c = eff()
check("classic, normal at 1.5: height 60 (40 x 1.5)", c["height"] == 60, c["height"])
at(1)
base = eff()
at(1.5)
check("... the Start logo, app icons and tray icons grow by 1.5 too",
      all(c[s][k] == int(round(base[s][k] * 1.5)) for s, k in (("start", "logo"), ("tasks", "icon_size"), ("tray", "icon_size")))
      and base["tray"]["icon_size"] > 0, [(c[s][k], base[s][k]) for s, k in (("start", "logo"), ("tasks", "icon_size"), ("tray", "icon_size"))])
check("the factor in force is kept for geometry.json", c.get("_scale_mult") == 1.5, c.get("_scale_mult"))
check("GTK at its whole scale 1 (as signed in at 1.5): scaled", eff(gtk_scale=1, style="modern")["height"] == 72)
g2 = eff(gtk_scale=2, style="modern")
check("GTK still at 2 (1.5 chosen after this sign-in): unscaled until the next sign-in",
      g2["height"] == 48 and g2["_scale_mult"] == 1.0, (g2["height"], g2["_scale_mult"]))

at(1.75)
m = eff(style="modern")
check("modern, normal at 1.75: height 84 (48 x 1.75)", m["height"] == 84, m["height"])

at(1.25)
check("classic at 1.25: height 50", eff()["height"] == 50, eff()["height"])

for whole in (1, 2):
    at(whole)
    c = eff()
    check("a whole scale %d: nothing changes (height 40, factor 1)" % whole,
          c["height"] == 40 and c["_scale_mult"] == 1.0 and config.fractional_scale() == 1.0, (c["height"], c["_scale_mult"]))

at(3.5)
check("3.5: GTK draws at 3, the rest 3.5 / 3", math.isclose(config.fractional_scale(3), 3.5 / 3), config.fractional_scale(3))

at("{broken")
check("a broken scale.json: the library's default (2 here), no scaling", config.fractional_scale() == 1.0)

# the user's own parts ("custom"), H-20: they grew nowhere before
at(1.5)
custom = {"search": {"type": "launcher", "icon": "x.png", "icon_size": 20, "padding": 14, "command": "true"},
          "bare": {"type": "launcher", "icon": "y.png", "command": "true"},
          "cpu": {"type": "script", "command": "true", "margin_left": 4},
          "vol2": {"type": "volume", "icon_size": 16},
          "junk": "not a part"}
c = eff(custom=custom)["custom"]
check("custom launcher (the Search button: icon 20, padding 14) at 1.5: 30 / 21",
      (c["search"]["icon_size"], c["search"]["padding"]) == (30, 21), c["search"])
check("custom launcher without sizes: the defaults 24 / 4, scaled: 36 / 6",
      (c["bare"]["icon_size"], c["bare"]["padding"]) == (36, 6), c["bare"])
check("custom script margins scaled", c["cpu"]["margin_left"] == 6, c["cpu"])
check("a second copy of a built-in part: its own sizes scaled", c["vol2"]["icon_size"] == 24, c["vol2"])
check("anything else in custom is left alone", c["junk"] == "not a part")
check("the stored settings are not changed (only what the bar uses)", custom["bare"] == {"type": "launcher", "icon": "y.png", "command": "true"})
at(2)
c = eff(custom=custom)["custom"]
check("at a whole scale custom sizes stay as written", (c["search"]["icon_size"], c["search"]["padding"]) == (20, 14), c["search"])

# a wrong call must not hide: the scaling code no longer swallows every error (H-20)
real = scale.shell_scale
try:
    def gone():
        raise AttributeError("module has no attribute")
    scale.shell_scale = gone
    try:
        config.fractional_scale()
        check("an error inside the library call is not swallowed", False)
    except AttributeError:
        check("an error inside the library call is not swallowed", True)
finally:
    scale.shell_scale = real

import shutil  # noqa: E402
if os.path.basename(TMP).startswith("taskbar-scale-test-"):
    shutil.rmtree(TMP, ignore_errors=True)
print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
