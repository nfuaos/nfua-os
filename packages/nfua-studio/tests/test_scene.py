"""The live editor's model offscreen, with stand-ins named like the real look apps (on this test's
PATH only): load, values kinds, set / undo / redo / merged drags, pending, sync (backup only on
the first sync, roll back to before editing), parts not installed, save as preset, the gate."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks   # noqa: E402

W = fixtures.World()
for k in [k for k in os.environ if k.endswith("SHELL_THEME")]:
    del os.environ[k]
F = W.make_desktop_standins()
from nfua_studio import gate, presets, scene   # noqa: E402

t = Checks("scene")


def file_val(part, key):
    """KEY in the stand-in's file (a dotted key reaches into nested objects, as the library stores it)."""
    try:
        with open(F[part]) as f:
            d = json.load(f)
    except FileNotFoundError:
        return None
    if key in d:
        return d[key]
    for k in key.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


s = scene.Scene.load()
t.eq(set(s.values), set(scene.DEFAULTS), "every part has values")
t.ok(all(s.editable(p) for p in ("taskbar", "frames", "alttab", "startmenu", "wallpaper", "mode")),
     "the stand-ins are readable, so editable")
t.eq(s.get("taskbar", "height"), 40, "values come from the apps' --status")
t.eq(s.get("wallpaper", "color"), "#203040", "the wallpaper from the desktop's settings")
t.eq(s.taskbar_thickness(), 40, "the bar's thickness")
t.eq(s.pending(), {}, "nothing pending after loading")

t.eq((s.get("startmenu", "width"), s.get("startmenu", "row_height"), s.get("startmenu", "font_role")), (407, 30, "ui"),
     "the Start menu's size keys are read")
t.eq(scene.pair_problem(s.values, "startmenu", "icon_size", 29) is not None, True, "an icon larger than its row - 2 is refused")
t.eq(scene.pair_problem(s.values, "startmenu", "icon_size", 28), None, "row - 2 is fine")
t.ok(scene.pair_problem(s.values, "startmenu", "row_height", 20) is not None, "a row too small for the icon is refused")

print("-- kinds")
t.eq(scene.valid("colour", None, "#A0B0C0"), "#a0b0c0", "a colour is kept in lower case")
t.raises(ValueError, lambda: scene.valid("colour", None, "red"), "a colour needs #rrggbb")
t.raises(ValueError, lambda: scene.valid("int", (40, 120), 30), "a number out of range")
t.eq(scene.valid("int", (24, 200), "56"), 56, "a number as text")
t.raises(ValueError, lambda: scene.valid("choice", ("a", "b"), "c"), "a choice outside the list")
t.ok(all(p[0] in scene.DEFAULTS and p[1] in scene.DEFAULTS[p[0]] for el in scene.ELEMENTS.values() for p in el[1]),
     "every element property has a default value")

print("-- undo")
t.ok(s.set("frames", "title_height", 62), "set a value")
s.set("frames", "title_height", 66, merge=True)
s.set("frames", "title_height", 70, merge=True)
t.eq(len(s.undo_stack), 1, "a drag (merged changes) is one undo step")
s.set("frames", "title_active", "#123456")
t.eq(len(s.undo_stack), 2, "another key is a new step")
t.ok(not s.set("frames", "title_active", "#123456"), "setting the same value is no step")
s.undo()
t.eq(s.get("frames", "title_active"), "#000000", "undo the colour")
s.undo()
t.eq(s.get("frames", "title_height"), 60, "undo the whole drag")
s.redo()
t.eq(s.get("frames", "title_height"), 70, "redo the drag")
heard = []
s.listeners.append(lambda p, k: heard.append((p, k)))
s.set("taskbar", "height", 56)
t.eq(heard[-1], ("taskbar", "height"), "listeners hear every change")
t.eq(s.taskbar_thickness(), 56, "the thickness follows the height")
t.eq(s.pending(), {"frames": {"title_height": 70}, "taskbar": {"height": 56}}, "pending: what is not on the desktop")

print("-- sync and roll back")
r = s.sync()
t.ok(r is not None and r.ok, "sync writes the pending values")
t.eq(file_val("frames", "title_height"), 70, "the stand-in frames got title_height 70")
t.eq(file_val("taskbar", "height"), 56, "the stand-in taskbar got height 56")
t.eq(s.pending(), {}, "nothing pending after the sync")
t.eq(len(presets.backups()), 1, "the first sync kept a backup")
s.set("alttab", "thumb_height", 220)
s.sync()
t.eq(len(presets.backups()), 1, "later syncs keep no new backup (roll back = before editing)")
t.eq(file_val("alttab", "thumb_height"), 220, "the task switcher got 220")
presets.roll_back()
t.eq((file_val("frames", "title_height"), file_val("taskbar", "height")), (60, 40), "roll back: as before editing")
t.eq(file_val("alttab", "thumb_height"), 180, "the task switcher too")

if os.path.exists(os.path.join(W.base, "nfua-startmenu-calls.txt")):
    os.unlink(os.path.join(W.base, "nfua-startmenu-calls.txt"))
s.set("startmenu", "width", 520)
s.set("startmenu", "height", 600)
s.set("startmenu", "font_px", 15)
s.sync()
sets = [c for c in open(os.path.join(W.base, "nfua-startmenu-calls.txt")).read().splitlines() if c.startswith("--set")]
t.eq(sets, ["--set font_px=15 height=600 width=520"], "the Start menu takes its three sizes in ONE --set")
t.eq((file_val("startmenu", "width"), file_val("startmenu", "height")), (520, 600), "and holds them")
presets.roll_back()
t.eq(file_val("startmenu", "width"), 407, "roll back: the old width")

fcalls = os.path.join(W.base, "nfua-frames-calls.txt")
if os.path.exists(fcalls):
    os.unlink(fcalls)
s.set("frames", "corner_radius", 8)
s.set("frames", "button_style", "flat")
s.set("frames", "accent_border", True)
s.set("frames", "title_font", "role:serif")
s.set("frames", "title_font_size", 11)
s.sync()
sets = [c for c in open(fcalls).read().splitlines() if c.startswith("--set")]
t.eq(len(sets), 1, "the frames take five keys in ONE --set-json call (one rebuild)")
t.ok(sets and sets[0].startswith("--set-json {"), "as JSON", sets)
t.eq((file_val("frames", "corner_radius"), file_val("frames", "button_style"), file_val("frames", "accent_border"),
      file_val("frames", "title_font"), file_val("frames", "title_font_size")), (8, "flat", True, "role:serif", 11),
     "and hold them")
t.eq(scene.valid("font", None, "role:mono"), "role:mono", "a font role")
t.raises(ValueError, lambda: scene.valid("font", None, ""), "an empty font is refused")
presets.roll_back()
t.eq(file_val("frames", "corner_radius"), 0, "roll back: square corners again")

print("-- taskbar colours")
t.eq({k: s.get("taskbar", "colors." + k) for k in scene.BAR_COLOURS}, {k: None for k in scene.BAR_COLOURS},
     "the colour keys are read: null = the look's own")
t.eq(s.bar_colour("background"), scene.BAR_LOOK[s.get("mode", "shell")]["background"], "drawn in the look's colour")
t.eq(scene.valid("colour_opt", "background", None), None, "null is a value")
t.eq(scene.valid("colour_opt", "background", "#ABCDEF"), "#abcdef", "a colour is a value")
t.raises(ValueError, lambda: scene.valid("colour_opt", "background", "blue"), "a word is not")
t.ok(all(p[1] in scene.DEFAULTS["taskbar"] for p in scene.ELEMENTS["taskbuttons"][1]), "the buttons' keys are the taskbar's")
tcalls = os.path.join(W.base, "nfua-taskbar-calls.txt")
if os.path.exists(tcalls):
    os.unlink(tcalls)
s.set("taskbar", "colors.background", "#112233")
s.set("taskbar", "colors.active", "#ff8000")
s.set("taskbar", "colors.text", "#eeeeee")
t.eq(s.bar_colour("background"), "#112233", "drawn in the user's colour")
s.sync()
sets = [c for c in open(tcalls).read().splitlines() if c.startswith("--set")]
t.eq(sets, ["--set colors.active=#ff8000 colors.background=#112233 colors.text=#eeeeee"],
     "three colours in ONE --set (the taskbar: all or nothing, one rebuild)")
t.eq((file_val("taskbar", "colors.background"), file_val("taskbar", "colors.active")), ("#112233", "#ff8000"), "and holds them")
s.set("taskbar", "colors.background", None)
s.sync()
t.eq(open(tcalls).read().splitlines()[-1], "--set colors.background=null", "back to the look's own: written as null")
t.eq(file_val("taskbar", "colors.background"), None, "stored as null")
presets.roll_back()
t.eq((file_val("taskbar", "colors.active"), file_val("taskbar", "colors.text")), (None, None), "roll back: the look's own again")
pre = {"format": presets.FORMAT, "kind": presets.KIND, "name": "Bar", "parts": {"taskbar": {
    "colors.background": "#000000", "colors.edge": "nope", "height": 44}}}
r = presets.apply(pre, backup=False)
t.eq(sorted(r.parts["taskbar"]["refused"]), ["colors.edge"], "a preset with one bad colour: only that key is refused")
t.eq((file_val("taskbar", "colors.background"), file_val("taskbar", "height")), ("#000000", 44),
     "the rest is applied (key by key after the all-or-nothing call was refused)")
presets.roll_back()

print("-- the desktop: background and icons through its own --set")
t.eq((s.get("wallpaper", "mode"), s.get("desktop", "icon_size")), ("color", 48), "read from the desktop's --status")
dcalls = os.path.join(W.base, "nfua-desktop-calls.txt")
if os.path.exists(dcalls):
    os.unlink(dcalls)
pic = os.path.join(W.base, "wall.png")
open(pic, "wb").write(b"not really a picture, the stand-in only checks the file is there")
s.set("wallpaper", "image", pic)
s.set("wallpaper", "mode", "picture")
s.set("wallpaper", "style", "center")
s.set("desktop", "icon_size", 96)
s.set("desktop", "label.shadow", False)
s.sync()
sets = [c for c in open(dcalls).read().splitlines() if c.startswith("--set")]
t.eq(sorted(sets), sorted(["--set icon_size=96 label.shadow=off",
                           "--set wallpaper.image=%s wallpaper.mode=picture wallpaper.style=center" % pic]),
     "one --set for the background, one for the icons")
wpf = json.load(open(F["wallpaper"]))
t.eq((wpf["wallpaper"].get("mode"), wpf["wallpaper"].get("image"), wpf.get("icon_size")), ("picture", pic, 96),
     "the stand-in desktop holds them")
presets.roll_back()
wpf = json.load(open(F["wallpaper"]))
t.eq((wpf["wallpaper"].get("image"), wpf["wallpaper"].get("mode"), wpf.get("icon_size")), ("", "color", 48),
     "roll back: colour background, medium icons")

print("-- the Notification Center: its look keys in one --set")
t.eq((s.get("notes", "panel_width"), s.get("notes", "toast_corner")), (396, "auto"), "read from its --status settings")
t.eq(s.toast_corner(), "bottom-right", "auto with the bar at the bottom: bottom right (next to the clock)")
s.set("taskbar", "edge", "top")
t.eq(s.toast_corner(), "top-right", "a top bar: top right")
s.set("taskbar", "edge", "left")
t.eq(s.toast_corner(), "bottom-left", "a left bar: bottom left")
s.set("taskbar", "edge", "bottom")
ncalls = os.path.join(W.base, "nfua-actioncenter-calls.txt")
if os.path.exists(ncalls):
    os.unlink(ncalls)
s.set("notes", "panel_width", 480)
s.set("notes", "tile_columns", 3)
s.set("notes", "accent_tiles", False)
s.set("notes", "toast_corner", "top-left")
t.eq(s.toast_corner(), "top-left", "a chosen corner wins")
s.sync()
sets = [c for c in open(ncalls).read().splitlines() if c.startswith("--set")]
t.eq(sets, ["--set accent_tiles=off panel_width=480 tile_columns=3 toast_corner=top-left"], "ONE --set (all or nothing)")
t.eq((file_val("notes", "panel_width"), file_val("notes", "toast_corner")), (480, "top-left"), "the stand-in holds them")
t.ok("toast_ms" not in presets.part_map()["notes"].keys, "behaviour keys (toast time) stay out of presets")
presets.roll_back()
t.eq((file_val("notes", "panel_width"), file_val("notes", "accent_tiles")), (396, True), "roll back")

print("-- a part that is not installed, a preset, the gate")
os.unlink(os.path.join(W.base, "bin", "nfua-alttab"))
s2 = scene.Scene.load()
t.eq(s2.readable["alttab"], "not installed", "a missing app: not installed")
t.ok(not s2.editable("alttab") and s2.get("alttab", "thumb_height") == 180, "shown with its default, not editable")
s2.set("alttab", "thumb_height", 300)
t.ok("alttab" not in s2.pending(), "its changes never go to the desktop")
pre = s2.to_preset("Edited")
t.ok("alttab" not in pre["parts"] and "frames" in pre["parts"] and presets.check(pre) == [], "save as preset: the editable parts")
os.environ["CLAUDE_TEST_GATE"] = "1"
s2.set("frames", "border", 4)
t.raises(gate.Refused, lambda: s2.sync(), "a Claude session cannot sync")
t.ok(file_val("frames", "border") != 4, "nothing written")
del os.environ["CLAUDE_TEST_GATE"]
# X2 (Wave B2): no fixed font name: the desktop icon names' default and suggestion are the UI role's family
from nfua_common import fonts   # noqa: E402
fam = fonts.family("ui")
t.eq(scene.DEFAULTS["desktop"]["label.font"], fam, "the desktop names' default font is the UI role's family")
sug = [e for e in scene.ELEMENTS["desktopicons"][1] if e[1] == "label.font"][0][4]
t.eq(sug, (fam,), "... and the editor's suggestion")
pkg = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "nfua_studio")
fixed = []
for d, _ds, fs in os.walk(pkg):
    for f in fs:
        if f.endswith(".py"):
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                if "Arial" in fh.read():
                    fixed.append(f)
t.eq(fixed, [], "no fixed font name in the package's code")
t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
sys.exit(t.finish())
