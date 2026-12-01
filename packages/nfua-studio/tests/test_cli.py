"""The command line in the stand-in world: --list --json, --check, --assign, --reset, --undo,
--guide, --export-pack, --import-pack (--plan), --status, and the Claude gate (refused, nothing
written)."""
import json
import os
import subprocess
import zipfile
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.qt import widgets   # noqa: E402
from nfua_common import automation   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
qa = widgets.offscreen_gui_app("nfua-studio-test")

W = fixtures.World()
P = W.make_pictures()
RUN = os.path.join(fixtures.HERE, "run.py")
t = Checks("cli")
UF = os.environ["NFUA_ICONS_FILE"]


def run(*args, claude=False, marker="CLAUDE_TEST_GATE"):
    env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    if claude:
        env[marker] = "1"
    p = subprocess.run([sys.executable, RUN] + list(args), env=env, capture_output=True, text=True, timeout=60)
    try:
        data = json.loads(p.stdout) if p.stdout.strip() else None
    except ValueError:
        data = None
    return p.returncode, data, p.stdout + p.stderr


rc, d, txt = run("--list", "--json")
t.eq(rc, 0, "--list --json works", txt[-300:])
t.ok(d and d["counts"]["slots"] >= 6 and any(r["id"] == "alpha.app" for r in d["slots"]), "every slot is listed")
t.eq(d and d["file"], UF, "the listing names the user file")
rc, d, _ = run("--list", "--json", "--filter", "thirdparty")
t.eq([r["id"] for r in d["slots"]], ["calc.old"], "--filter thirdparty")
rc, d, _ = run("--list", "--json", "--app", "calc")
t.eq(sorted(r["id"] for r in d["slots"]), ["calc.app", "calc.menu", "calc.old"], "--app calc")
t.eq(run("--list")[0], 2, "--list without --json is a usage error")
t.eq(run("--list", "--json", "--filter", "nope")[0], 2, "an unknown filter is a usage error")

rc, d, _ = run("--check", P["good.svg"], "--slot", "alpha.glyph")
t.eq((rc, d and d["result"]), (0, "ok"), "--check a good SVG for a tinted slot")
rc, d, _ = run("--check", P["script.svg"], "--slot", "alpha.glyph")
t.eq((rc, d and d["result"]), (1, "error"), "--check a scripted SVG: error, exit 1")
t.eq(run("--check", P["good.svg"], "--slot", "no.such")[0], 1, "--check an unknown slot")

for marker in ("CLAUDE_TEST_GATE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    rc, d, txt = run("--assign", "alpha.app", P["set_star"], claude=True, marker=marker)
    t.eq(rc, 1, "--assign from %s is refused" % marker, txt[-300:])
    t.ok(d and d["saved"] is False and "automation session" in d["why"], "the refusal says why (%s)" % marker)
    t.ok(not os.path.exists(UF), "nothing was written by the refused --assign (%s)" % marker)
    for args in (("--reset", "alpha.app"), ("--reset-all",), ("--undo",), ("--import-pack", os.path.join(W.pics, "x"))):
        t.eq(run(*args, claude=True, marker=marker)[0], 1, "%s from %s is refused" % (args[0], marker))
t.ok(not os.path.exists(UF), "still nothing written")

rc, d, txt = run("--assign", "alpha.app", P["set_star"])
t.eq((rc, d and d["saved"]), (0, True), "--assign a set icon", txt[-300:])
t.ok(d and d["copied"] >= 10, "its forms were copied into the store")
rc, d, _ = run("--assign", "calc.menu", P["colour.svg"], "--tint", "no")
t.eq((rc, d and d["saved"]), (0, True), "--assign a colour SVG with --tint no")
rc, d, _ = run("--assign", "calc.app", P["empty.png"])
t.eq((rc, d and d["saved"]), (1, False), "--assign an empty picture is refused by the checks")
with open(UF) as f:
    ch = json.load(f)["slots"]
t.eq(sorted(ch), ["alpha.app", "calc.menu"], "the file holds the two choices")
t.eq(ch["calc.menu"].get("tint"), False, "with the tint override")
rc, d, _ = run("--list", "--json", "--filter", "user")
t.eq(sorted(r["id"] for r in d["slots"]), ["alpha.app", "calc.menu"], "--filter user shows them")
t.eq(next(r for r in d["slots"] if r["id"] == "alpha.app")["draws"]["step"], "user", "the lookup draws the user's choice")

out = os.path.join(W.base, "cli-out")
os.makedirs(out, exist_ok=True)
rc, d, _ = run("--export-pack", os.path.join(out, "mine.zip"), "--name", "Mine", "--author", "jdoe")
t.eq((rc, d and d["slots"]), (0, 2), "--export-pack to a zip")
rc, d, _ = run("--guide", os.path.join(out, "guide.html"))
t.eq(rc, 0, "--guide writes the page")
t.ok(os.path.getsize(os.path.join(out, "guide.html")) > 1000, "the guide page has content")

rc, d, _ = run("--reset", "alpha.app")
t.eq(rc, 0, "--reset one icon")
rc, d, _ = run("--undo")
t.eq((rc, d and d["undone"]), (0, "Reset alpha.app"), "--undo the reset")
rc, d, _ = run("--reset-all")
t.eq(rc, 0, "--reset-all")
with open(UF) as f:
    t.eq(json.load(f)["slots"], {}, "no choices left")
rc, d, _ = run("--import-pack", os.path.join(out, "mine.zip"), "--plan")
t.eq((rc, d and d["usable"]), (0, 2), "--import-pack --plan: both usable, nothing saved")
with open(UF) as f:
    t.eq(json.load(f)["slots"], {}, "the plan saved nothing")
rc, d, _ = run("--import-pack", os.path.join(out, "mine.zip"))
t.eq((rc, d and sorted(d["set"])), (0, ["alpha.app", "calc.menu"]), "--import-pack sets both")
rc, d, _ = run("--undo")
t.ok(rc == 0 and d["undone"].startswith("Import icon pack"), "--undo the import")

print("-- presets")
rc, d, _ = run("--presets", "--json")
t.eq(rc, 0, "--presets --json")
t.eq([x["name"] for x in d["presets"]], ["NFUA default"], "the built-in preset is listed")
t.eq([x["id"] for x in d["parts"] if x["id"] not in ("accent", "fonts")], ["mode", "icons", "iconlook"],
     "no real app is reachable from the test (clean PATH): mode and icons only (+ the library's accent / fonts)")
rc, d, _ = run("--snapshot", "--json")
t.ok(rc == 0 and d["kind"] == "nfua-theme" and "mode" in d["parts"], "--snapshot --json")
t.eq(run("--save-preset", "Mine", claude=True)[0], 1, "--save-preset from a Claude session is refused")
t.eq(run("--apply-preset", "NFUA default", claude=True)[0], 1, "--apply-preset from a Claude session is refused")
t.eq(run("--roll-back", claude=True)[0], 1, "--roll-back from a Claude session is refused")
rc, d, _ = run("--save-preset", "Mine")
t.ok(rc == 0 and os.path.isfile(d["saved"]), "--save-preset keeps the look now")
run("--assign", "alpha.app", P["set_star"])
rc, d, _ = run("--apply-preset", "NFUA default", "--plan")
t.ok(rc == 0 and "alpha.app" in d["parts"]["icons"], "--plan says the default would reset the chosen icon")
t.ok("alpha.app" in json.load(open(UF))["slots"], "the plan changed nothing")
rc, d, _ = run("--apply-preset", "NFUA default")
t.eq((rc, d and d["ok"]), (0, True), "--apply-preset NFUA default")
t.eq(json.load(open(UF))["slots"], {}, "the icons are reset")
rc, d, _ = run("--roll-back")
t.eq(rc, 0, "--roll-back")
t.ok("alpha.app" in json.load(open(UF))["slots"], "the icon is back")
rc, d, _ = run("--export-preset", "Mine", os.path.join(out, "mine.nfua-theme"))
t.ok(rc == 0 and zipfile.is_zipfile(os.path.join(out, "mine.nfua-theme")), "--export-preset writes a .nfua-theme")
rc, d, _ = run("--import-preset", os.path.join(out, "mine.nfua-theme"))
t.ok(rc == 0 and os.path.isfile(d["saved"]), "--import-preset keeps it in the list")
rc, d, _ = run("--presets", "--json")
t.eq(len(d["presets"]), 3, "the list: built-in + two of the user's")
t.eq(run("--apply-preset", "No such")[0], 1, "an unknown preset is refused")

print("-- the short forms of the brief: --apply, --export, --import (--plan), --list with presets, --reset-area")
from nfua_studio import picture, presets   # noqa: E402
store_dir = picture.store_dir()


def store_files():
    return sorted(os.path.join(r, f) for r, _d, fs in os.walk(store_dir) for f in fs) if os.path.isdir(store_dir) else []


rc, d, _ = run("--list", "--json")
t.ok(rc == 0 and [x["name"] for x in d["presets"]][:1] == ["NFUA default"] and len(d["presets"]) == 3,
     "--list --json also lists the presets")
look_file = os.path.join(out, "look-now.nfua-theme")
rc, d, txt = run("--export", look_file, "--name", "Look now")
t.ok(rc == 0 and zipfile.is_zipfile(look_file), "--export DEST: the look now as a bundle", txt[-300:])
with zipfile.ZipFile(look_file) as z:
    names = z.namelist()
    theme_json = json.loads(z.read("theme.json"))
t.ok(theme_json["name"] == "Look now" and "icons" in theme_json["parts"], "named, with the icons part")
t.ok(any(n.startswith("icons/") for n in names), "the chosen icon's files are inside", names)
rc, d, _ = run("--export", os.path.join(out, "mine2.nfua-theme"), "--preset", "Mine")
t.ok(rc == 0 and d["name"] == "Mine", "--export DEST --preset NAME")
before = store_files()
rc, d, txt = run("--import", look_file, "--plan", claude=True)
t.ok(rc == 0 and d["name"] == "Look now" and d["icons"] >= 1 and d["name_taken"] is False,
     "--import FILE --plan (also from a Claude session): name, icons, name not taken", txt[-300:])
t.eq(store_files(), before, "the plan kept no icon files")
t.eq(len(json.loads(run("--presets", "--json")[2])["presets"]), 3, "and added no preset")
rc, d, txt = run("--apply", look_file, "--plan", claude=True)
t.ok(rc == 0 and "parts" in d, "--apply FILE --plan (a Claude session may)", txt[-300:])
t.eq(store_files(), before, "a plan of a bundle keeps nothing either")
t.eq(run("--apply", "NFUA default", claude=True)[0], 1, "--apply from a Claude session is refused")
t.eq(run("--import", look_file, claude=True)[0], 1, "--import from a Claude session is refused")
rc, d, _ = run("--import", look_file)
t.ok(rc == 0 and os.path.isfile(d["saved"]), "--import keeps it")
rc, d, _ = run("--import", look_file, "--plan")
t.eq(d["name_taken"], True, "a second --plan says the name is taken")
rc, d, _ = run("--apply", "Look now")
t.eq((rc, d and d["ok"]), (0, True), "--apply NAME")
run("--assign", "calc.app", P["set_star"])
run("--assign", "calc.menu", P["good.svg"])
chosen = sorted(json.load(open(UF))["slots"])
t.ok({"calc.app", "calc.menu", "alpha.app"} <= set(chosen), "three icons chosen in two apps", chosen)
t.eq(run("--reset-area", "calc", claude=True)[0], 1, "--reset-area from a Claude session is refused")
rc, d, _ = run("--reset-area", "calc")
t.eq((rc, d and d["reset"]), (0, ["calc.app", "calc.menu"]), "--reset-area calc: only that app's icons")
t.ok("alpha.app" in json.load(open(UF))["slots"] and "calc.app" not in json.load(open(UF))["slots"], "the others are kept")
t.eq(run("--reset-area", "nowhere")[0], 1, "an unknown area")
rc, d, _ = run("--undo")
t.ok("calc.app" in json.load(open(UF))["slots"], "--undo brings them back")

rc, d, _ = run("--status")
t.eq((rc, d and d.get("running")), (0, False), "--status when not running")
rc, _d, txt = run("--version")
t.ok(rc == 0 and txt.startswith("nfua-studio "), "--version")
t.eq(run("--bogus")[0], 2, "an unknown argument is a usage error")
t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
