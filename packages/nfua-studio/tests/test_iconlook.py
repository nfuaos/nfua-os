"""Icon look offscreen: the families file (built in + the user's), variants of a slots family
(stand-in sets in the concept-set layout) and of key families (stand-in apps, one reachable only
through its run.py like the Explorer), the variant in force, apply (one icons.json change, one call
per app), missing pictures, roll back, built-in looks, the CLI and the Claude gate."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
qa = widgets.offscreen_gui_app("nfua-studio-test")

W = fixtures.World()
W.make_apps()
t = Checks("iconlook")
UF = os.environ["NFUA_ICONS_FILE"]

# stand-in sets in the concept-set layout (svg/<name>.svg)
sets = os.path.join(W.base, "concepts")
for setname, names in (("Blue", ("app-calculator", "app-alpha")), ("Red", ("app-calculator",))):
    d = os.path.join(sets, setname, "svg")
    os.makedirs(d, exist_ok=True)
    for n in names:
        with open(os.path.join(d, n + ".svg"), "w") as f:
            f.write(fixtures.SVG_GOOD)
# key apps: a stand-in on PATH and one reachable only through its run.py (like the Explorer)
W.make_hook_app("nfua-fakemenu", keys='{"category_icons": cli.Word("nfua", ("nfua", "multi"))}')
fm = os.path.join(W.apps, "nfua-fakefm")
os.makedirs(fm, exist_ok=True)
calls_fm = os.path.join(W.base, "fakefm-calls.txt")
with open(os.path.join(fm, "run.py"), "w") as f:
    f.write("""import os, sys
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import cli
open(%r, "a").write(" ".join(sys.argv[1:]) + "\\n")
KEYS = {"folder_icons": cli.Word("classic", ("classic", "esports"))}
sys.exit(cli.run_hooks(sys.argv[1:], "nfua-fakefm", KEYS, None, %r))
""" % (calls_fm, os.path.join(W.home, ".config", "standins", "nfua-fakefm.json")))

from nfua_common import paths   # noqa: E402
from nfua_studio import SHORT, gate, iconlook, presets, userlayer   # noqa: E402
presets.HOOK_PARTS[:] = []
fam_file = iconlook.user_file()
os.makedirs(os.path.dirname(fam_file), exist_ok=True)
with open(fam_file, "w") as f:
    json.dump({"format": 1, "kind": "nfua-icon-families", "roots": [sets], "families": {
        "apps": {"title": "Apps (test)", "kind": "slots", "map": {"app-calculator": "calc.app", "app-alpha": "alpha.app"},
                 "variants": {"default": {"title": "The apps' own"}, "blue": {"title": "Blue", "folder": "Blue"},
                              "red": {"title": "Red", "folder": "Red"}, "gone": {"title": "Gone", "folder": "Nowhere"}}},
        "folders": {"title": "Folders", "kind": "key", "app": "nfua-fakefm", "key": "folder_icons",
                    "variants": {"classic": {"value": "classic"}, "esports": {"value": "esports"}}},
        "startcats": {"title": "Start categories", "kind": "key", "app": "nfua-fakemenu", "key": "category_icons",
                      "variants": {"nfua": {"value": "nfua"}, "multi": {"value": "multi"}}},
        "settings": {"title": "Not here", "kind": "key", "app": "nfua-notthere", "key": "icon_style",
                     "variants": {"line": {"value": "line"}}},
        "broken": {"kind": "slots", "variants": {}}},
        "looks": {"Night blue": {"apps": "blue", "folders": "esports", "startcats": "multi"}}}, f)

print("-- the families file")
d = iconlook.load()
t.ok({"apps", "folders", "startcats", "settings"} <= set(d["families"]), "the user's families replace the built-in ones by id")
t.ok("startbutton" in d["families"], "built-in families the user's file does not name stay")
t.ok(any("broken" in p for p in d["problems"]), "a broken family is left out and named", d["problems"])
t.eq(iconlook.folder(d, "apps", "blue"), os.path.realpath(os.path.join(sets, "Blue")), "a variant folder is found in the roots")
t.eq(iconlook.folder(d, "apps", "gone"), None, "a missing set folder: None")
lst = iconlook.listing()
apps_row = next(f for f in lst["families"] if f["id"] == "apps")
t.eq([v["available"] for v in apps_row["variants"]], [True, True, True, False], "listing: the missing set is not available")

print("-- the look in force")
part = presets.IconLookPart()
now = part.read()
t.eq((now["apps"], now["folders"], now["startcats"]), ("default", "classic", "nfua"), "read: defaults, from the apps' --status")
t.ok("settings" not in now, "a family whose app is not here is left out")
t.ok(os.path.exists(calls_fm) and "--status" in open(calls_fm).read(), "the app without a command was asked through its run.py")

print("-- apply")
res = presets.apply({"format": 1, "kind": "nfua-theme", "name": "Look", "parts": {"iconlook": {
    "apps": "blue", "folders": "esports", "startcats": "multi"}}})
t.ok(res.ok, "apply blue / esports / multi", res.as_dict())
ch = userlayer.user_choices()
t.eq(sorted(ch), ["alpha.app", "calc.app"], "both slots of the family are in the user's icon file")
t.ok(ch["calc.app"]["source"].endswith("Blue/app-calculator"), "as the set's folder + name", ch["calc.app"])
t.eq([l for l in open(calls_fm).read().splitlines() if l.startswith("--set")], ["--set folder_icons=esports"], "the key app got its --set")
now = part.read()
t.eq((now["apps"], now["folders"], now["startcats"]), ("blue", "esports", "multi"), "read back: the new look")
r2 = presets.apply({"format": 1, "kind": "nfua-theme", "name": "Red", "parts": {"iconlook": {"apps": "red"}}}, backup=False)
t.ok("apps.missing" in r2.parts["iconlook"]["refused"] and "app-alpha" in r2.parts["iconlook"]["refused"]["apps.missing"],
     "a set without a picture for a name says so", r2.as_dict())
t.ok("alpha.app" not in userlayer.user_choices(), "that slot keeps the app's own picture")
t.eq(part.read()["apps"], "red", "and the family reads as red")
r3 = presets.apply({"format": 1, "kind": "nfua-theme", "name": "Bad", "parts": {"iconlook": {
    "apps": "gone", "folders": "nope", "nosuch": "x"}}}, backup=False)
rf = r3.parts["iconlook"]["refused"]
t.ok({"apps", "folders", "nosuch"} <= set(rf), "a missing set folder, an unknown variant and family are refused", rf)
userlayer.write_user_choices({"calc.app": {"source": os.path.join(W.pics, "elsewhere", "x")}})
t.eq(part.read()["apps"], None, "a picture of the user's own in the family: mixed (None)")
t.ok(part.write({"apps": None})["done"] == [], "mixed is never written back")
presets.roll_back()
now = part.read()
t.eq((now["apps"], now["folders"], now["startcats"]), ("default", "classic", "nfua"), "Roll back: the look before the first apply")
t.eq(userlayer.user_choices(), {}, "and the icon file is empty again")

print("-- launcher icons (the library renders them, 0.2.12) and the Start menu reload")
from nfua_common import launchers   # noqa: E402
from nfua_studio import apply as applymod   # noqa: E402
from PyQt6.QtGui import QColor, QImage   # noqa: E402
t.ok(os.path.realpath(launchers.hicolor()).startswith(os.path.realpath(os.environ["HOME"]) + os.sep),
     "the hicolor folder is in the test's HOME", launchers.hicolor())
t.ok(applymod.library_renders_launchers(), "the library in use renders launcher icons")
hic = os.path.join(launchers.hicolor(), "48x48", "apps")
os.makedirs(hic, exist_ok=True)
installed_png = os.path.join(hic, "nfua-calc.png")
img = QImage(48, 48, QImage.Format.Format_ARGB32)
img.fill(QColor("#ff0000"))
img.save(installed_png, "PNG")
original = open(installed_png, "rb").read()
menu_log = os.path.join(W.base, "menu-reload-calls.txt")
with open(os.path.join(W.base, "bin", "nfua-startmenu"), "w") as f:      # a stand-in Start menu
    f.write('#!/bin/sh\n[ "$1" = --restart ] && echo reload >> "%s"\n' % menu_log)
os.chmod(os.path.join(W.base, "bin", "nfua-startmenu"), 0o755)
look_blue = {"format": 1, "kind": "nfua-theme", "name": "Blue", "parts": {"iconlook": {"apps": "blue"}}}
pl = presets.plan(look_blue)
t.eq(pl.get("launchers", {}).get("apps"), ["alpha", "calc"], "the plan names the apps whose launcher changes")
t.ok("Start menu" in pl["launchers"]["then"], "and the Start menu reload after it", pl["launchers"])
t.eq(open(installed_png, "rb").read(), original, "the plan wrote nothing")
res = presets.apply(look_blue)
lr = res.launchers
t.ok(lr and lr["changed"] >= 1 and installed_png in lr["written"], "Apply icon look: the calc launcher icon is rendered", lr)
t.ok(open(installed_png, "rb").read() != original, "the hicolor file holds the set's picture now")
t.eq(lr["menu_reload"], True, "files changed: the Start menu was reloaded")
t.eq(open(menu_log).read().split(), ["reload"], "one reload")
t.ok(applymod.summary(lr).startswith("Launcher icons: "), "a line for the user", applymod.summary(lr))
again = applymod.after_change(userlayer.user_choices(), userlayer.user_choices())
t.eq(again, None, "nothing changed: no refresh, no reload")
res = presets.apply(look_blue, backup=False)
t.eq(res.launchers, None, "the same look again: no launcher work")
rb = presets.roll_back()
t.ok(rb.launchers and installed_png in rb.launchers["restored"], "Roll back: the installed launcher icon comes back", rb.launchers)
t.eq(open(installed_png, "rb").read(), original, "byte for byte")
t.eq(open(menu_log).read().split(), ["reload", "reload"], "and the Start menu reloads again")
os.unlink(menu_log)

print("-- built-in looks, CLI, gate")
names = [p["name"] for p in presets.listing()["presets"]]
t.ok("Night blue" in names, "a named look of the families file is a built-in preset", names)
pre, _n = presets.find("Night blue")
t.eq(pre["parts"], {"iconlook": {"apps": "blue", "folders": "esports", "startcats": "multi"}}, "holding only the icon look")
RUN = os.path.join(fixtures.HERE, "run.py")


from nfua_common import automation   # noqa: E402


def run(*args, claude=False, marker="CLAUDE_TEST_GATE"):
    env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    if claude:
        env[marker] = "1"
    p = subprocess.run([sys.executable, RUN] + list(args), env=env, capture_output=True, text=True, timeout=60)
    try:
        return p.returncode, json.loads(p.stdout)
    except ValueError:
        return p.returncode, p.stdout + p.stderr


rc, out = run("--icon-looks", "--json", claude=True)
t.ok(rc == 0 and next(f for f in out["families"] if f["id"] == "apps")["current"] == "default",
     "--icon-looks --json (also from a Claude session) with the variant in force", out if rc else "")
rc, out = run("--apply-look", "apps=blue", "--plan", claude=True)
t.eq((rc, out["parts"]["iconlook"]), (0, {"apps": ["default", "blue"]}), "--apply-look --plan: what would change")
t.eq(userlayer.user_choices(), {}, "the plan wrote nothing")
for marker in ("CLAUDE_TEST_GATE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    t.eq(run("--apply-look", "apps=blue", claude=True, marker=marker)[0], 1,
         "--apply-look from %s is refused" % marker)
t.eq(userlayer.user_choices(), {}, "nothing written")
t.eq(run("--apply-look", "apps")[0], 2, "FAMILY=VARIANT is needed")
rc, out = run("--apply-look", "apps=blue", "startcats=multi")
t.ok(rc == 0 and out["ok"], "--apply-look apps=blue startcats=multi", out)
t.eq(part.read()["startcats"], "multi", "applied")
rc, out = run("--roll-back")
t.eq((rc, part.read()["apps"]), (0, "default"), "--roll-back undoes it")
os.environ["CLAUDE_TEST_GATE"] = "1"
t.raises(gate.Refused, lambda: presets.apply(pre), "a Claude session cannot apply a look")
del os.environ["CLAUDE_TEST_GATE"]
import pwd   # noqa: E402
real_claude = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-explorer", "run.py")
t.raises(presets.PartError, lambda: presets._not_real_in_test([sys.executable, real_claude, "--set"]),
         "a test never runs a real app's run.py")
t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
