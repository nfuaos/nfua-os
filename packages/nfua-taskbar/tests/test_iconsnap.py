#!/usr/bin/env python3
"""Icon sizes at fractional shell scales (iconsnap.py, widgets.native_size, config's tray slot), no display.

At 125 / 150 / 175 % GTK runs at the whole scale 1 and the bar's sizes grow by S: an app icon of 24
becomes 30 / 36 / 42 px and the tray slot 20 / 24 / 28, sizes icon themes do not ship as PNGs. They
move to the nearest size a picture really has (app: 32, 40 or 32, 40 / 48; tray: 20, 24, 32);
an SVG is drawn at the exact size; at 100 % and 200 % nothing moves. Checked here with:
  * the rule itself (iconsnap.nearest / snap / tray_slot) against the table of the brief,
  * config.effective() against the REAL library's shell scale (a throwaway scale.json): the tray
    slot and its padding at 1.0 / 1.25 / 1.5 / 1.75 / 2.0, the slot's pitch kept, nothing else moved,
  * widgets.native_size() against stand-in icon themes that hold only some PNG sizes (and an
    SVG-only icon, an inherited size the first theme lacks, a plain file), at every scale.
A throwaway HOME / config / runtime folder; never the real ones. Last line: "N checks, M failed"."""
import json
import os
import sys
import tempfile

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS", "NFUA_SHELL_SCALE"):
    os.environ.pop(k, None)
TMP = tempfile.mkdtemp(prefix="taskbar-iconsnap-test-")
os.environ["HOME"] = os.path.join(TMP, "home")
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "home", ".config")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(TMP, "run")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(TMP, "tbcfg")
os.environ["NFUA_SHELL_SCALE_DEFAULT"] = "2"
for d in ("home/.config", "run", "tbcfg"):
    os.makedirs(os.path.join(TMP, d), mode=0o700, exist_ok=True)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wire  # noqa: E402,F401  (the library on the path, as the taskbar does)
import config  # noqa: E402
import iconsnap  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)


SCALES = (1.0, 1.25, 1.5, 1.75, 2.0)
N = [0]


def at(s):
    N[0] += 1
    p = os.path.join(TMP, "scale-%d.json" % N[0])
    with open(p, "w") as f:
        json.dump({"scale": s}, f)
    os.environ["NFUA_SHELL_SCALE_FILE"] = p


def eff(gtk, **over):
    stored = json.loads(json.dumps(config.DEFAULTS))
    config._merge(stored, over)
    return config.effective(stored, gtk)


# ---------------------------------------------------------------- the rule
COMMON = (16, 20, 22, 24, 32, 40, 48, 64, 96, 128, 256)
check("125 %: app 30 -> 32 (a theme with the usual PNG sizes)", iconsnap.nearest(30, COMMON) == 32)
check("150 %: app 36 -> 40 when the theme has 40 (a tie with 32 goes to the larger)", iconsnap.nearest(36, COMMON) == 40)
check("150 %: app 36 -> 32 when the theme has no 40", iconsnap.nearest(36, (16, 24, 32, 48, 64)) == 32)
check("175 %: app 42 -> 40 when the theme has 40", iconsnap.nearest(42, COMMON) == 40)
check("175 %: app 42 -> 48 when the theme has no 40", iconsnap.nearest(42, (16, 24, 32, 48, 64)) == 48)
check("tray: 20 / 24 / 28 -> 20 / 24 / 32", [iconsnap.tray_slot(n, 1.5) for n in (20, 24, 28)] == [20, 24, 32])
check("nothing close enough (36 with only 16 / 64): the size stays", iconsnap.snap(36, (16, 64), 1.5) == 36)
check("a size 20 % off is not taken (30 with only 24 / 36: stays 30)", iconsnap.snap(30, (24, 36), 1.25) == 30)
check("at a whole scale (mult 1.0) nothing moves, whatever the sizes", all(iconsnap.snap(n, COMMON, 1.0) == n for n in range(8, 80)))
check("the limit is kept (42 with 48 over a 44 limit -> 40)", iconsnap.nearest(42, (32, 40, 48), limit=44) == 40)
check("... and with nothing under it the size stays", iconsnap.snap(42, (48,), 1.75, limit=44) == 42)

# ---------------------------------------------------------------- the tray slot in config.effective()
base = {}
for s in SCALES:
    at(s)
    gtk = int(s)
    for style in ("classic", "modern"):
        for size in ("small", "normal", "large"):
            d = eff(gtk, style=style, size=size)
            base[(s, style, size)] = d
want = {1.0: 16, 1.25: 20, 1.5: 24, 1.75: 32, 2.0: 16}
for s in SCALES:
    for style in ("classic", "modern"):
        tray = base[(s, style, "normal")]["tray"]
        check("%g, %s: the tray slot is %d px" % (s, style, want[s]), tray["icon_size"] == want[s], tray)
        cell = tray["icon_size"] + 2 * tray["padding"]
        pitch = tray["pitch_px"] - (int(round(4 * base[(s, style, "normal")]["_scale_mult"])) if style == "modern" else 0)
        check("%g, %s: ... in the same pitch as before (icon + padding = %d)" % (s, style, cell),
              abs(cell - pitch) <= 1, (tray, pitch))
# 100 % and 200 %: the effective settings are exactly the unsnapped ones (nothing at all moved)
orig = config._snap_tray
config._snap_tray = lambda data, mult: None
try:
    for s in (1.0, 2.0, 1.25, 1.5, 1.75):
        at(s)
        for style in ("classic", "modern"):
            for size in ("small", "normal", "large"):
                plain = eff(int(s), style=style, size=size)
                snapped = base[(s, style, size)]
                if s in (1.0, 2.0):
                    check("%g %s %s: every effective setting as without the snapping" % (s, style, size), plain == snapped)
                else:
                    diff = sorted(k for k in set(plain) | set(snapped) if plain.get(k) != snapped.get(k))
                    tdiff = sorted(k for k in plain["tray"] if plain["tray"][k] != snapped["tray"].get(k))
                    check("%g %s %s: only the tray slot's icon size and padding differ" % (s, style, size),
                          diff in ([], ["tray"]) and set(tdiff) <= {"icon_size", "padding"}, (diff, tdiff))
finally:
    config._snap_tray = orig

# ---------------------------------------------------------------- native_size() with stand-in themes
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, Gtk  # noqa: E402
from PIL import Image  # noqa: E402
import widgets  # noqa: E402

ROOT = os.path.join(TMP, "icons")


def theme_dir(name, dirs, inherits="hicolor"):
    d = os.path.join(ROOT, name)
    os.makedirs(d, exist_ok=True)
    lines = ["[Icon Theme]", "Name=%s" % name, "Inherits=%s" % inherits, "Directories=%s" % ",".join(k for k, _ in dirs)]
    for k, spec in dirs:
        lines += ["[%s]" % k] + ["%s=%s" % kv for kv in spec.items()]
        os.makedirs(os.path.join(d, k), exist_ok=True)
    with open(os.path.join(d, "index.theme"), "w") as f:
        f.write("\n".join(lines) + "\n")
    return d


fixed = lambda n: ("%dx%d/apps" % (n, n), {"Size": n, "Type": "Fixed"})          # noqa: E731
first = theme_dir("standin", [fixed(n) for n in (16, 24, 32, 40, 48, 64)] +
                  [("scalable/apps", {"Size": 48, "MinSize": 8, "MaxSize": 512, "Type": "Scalable"})])
low = theme_dir("hicolor", [fixed(n) for n in (16, 24, 32, 48, 64)], inherits="")


def png(theme, name, n):
    Image.new("RGBA", (n, n), (n, 128, 255 - n, 255)).save(os.path.join(theme, "%dx%d/apps" % (n, n), name + ".png"))


ICONS = {"only-32-48": [32, 48], "with-40": [32, 40, 48], "small-big": [16, 24, 64], "all": [16, 24, 32, 40, 48, 64]}
for name, sizes in ICONS.items():
    for n in sizes:
        png(first, name, n)
with open(os.path.join(first, "scalable/apps", "vector.svg"), "w") as f:
    f.write('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48"><rect width="48" height="48" fill="#08f"/></svg>')
png(low, "inherited", 32)                                # only in the inherited theme ...
png(first, "inherited", 48)                              # ... the first theme has 48 only: GTK always takes the first
plain = os.path.join(TMP, "plain-48.png")
Image.new("RGBA", (48, 48), (1, 2, 3, 255)).save(plain)
theme = Gtk.IconTheme.new()
theme.set_search_path([ROOT])
theme.set_custom_theme("standin")

# app icon 24 at normal size: device px 24 / 30 / 36 / 42 / 48 (GTK scale 1, 1, 1, 1, 2)
EXPECT = {      # icon -> {scale: logical size drawn}
    "only-32-48": {1.0: 24, 1.25: 32, 1.5: 32, 1.75: 48, 2.0: 24},
    "with-40": {1.0: 24, 1.25: 32, 1.5: 40, 1.75: 40, 2.0: 24},
    "small-big": {1.0: 24, 1.25: 30, 1.5: 36, 1.75: 42, 2.0: 24},     # nothing within 15 %: the exact size
    "all": {1.0: 24, 1.25: 32, 1.5: 40, 1.75: 40, 2.0: 24},
    "vector": {1.0: 24, 1.25: 30, 1.5: 36, 1.75: 42, 2.0: 24},       # SVG: the exact size
    "inherited": {1.0: 24, 1.25: 30, 1.5: 36, 1.75: 48, 2.0: 24},    # the inherited 32 is not what GTK draws
}
for name, per in EXPECT.items():
    got = {}
    for s in SCALES:
        gtk = int(s)
        mult = s / gtk if s != gtk else 1.0
        size = int(round(24 * mult))
        got[s] = widgets.native_size(Gio.ThemedIcon.new(name), size, gtk, mult, None, theme)
    check("%s: drawn at %s (scales %s)" % (name, [per[s] for s in SCALES], list(SCALES)), got == per, got)
    for s in SCALES:                                     # GTK draws exactly that file: its own size, 1:1
        gtk = int(s)
        if s == gtk or got[s] in (int(round(24 * s / gtk)),):
            continue
        info = theme.lookup_by_gicon_for_scale(Gio.ThemedIcon.new(name), got[s], gtk, 0)
        check("%s at %g: the file GTK picks for %d px is a %d px file (no rescale)" % (name, s, got[s], got[s]),
              info is not None and info.get_base_size() == got[s], info and info.get_filename())
f48 = Gio.FileIcon.new(Gio.File.new_for_path(plain))
check("a plain 48 px file (Icon=/path.png): 42 -> 48 at 175 %, 36 stays at 150 % (out of reach)",
      widgets.native_size(f48, 42, 1, 1.75, None, theme) == 48 and widgets.native_size(f48, 36, 1, 1.5, None, theme) == 36)
check("the button's limit wins (42 at 175 %% with a 44 px limit: 40)",
      widgets.native_size(Gio.ThemedIcon.new("only-32-48"), 42, 1, 1.75, 44, theme) == 42
      and widgets.native_size(Gio.ThemedIcon.new("with-40"), 42, 1, 1.75, 44, theme) == 40)
check("a picture handed over as pixels keeps its size", widgets.native_size(
    __import__("gi.repository.GdkPixbuf", fromlist=["Pixbuf"]).Pixbuf.new(0, True, 8, 30, 30), 30, 1, 1.25, None, theme) == 30)

failed = [n for n, ok in results if not ok]
print("\n%d checks, %d failed" % (len(results), len(failed)))
for n in failed:
    print("  FAILED:", n)
sys.exit(1 if failed else 0)
