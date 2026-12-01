"""The fresh-user preset (NFUA OS M3, image README 12: "the default preset for a fresh user, the live session's
look"): the built-in "NFUA default" is the look of a new account, so on a new account its plan changes nothing;
after the user changed mode, accent, a font role and an icon, applying it brings each of them back; the distro's
system file ($XDG_CONFIG_DIRS/nfua/studio/default-preset.json) is used when valid and named-and-ignored when not."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import qt_exit, require_harness   # noqa: E402
require_harness()
from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
qa = widgets.offscreen_gui_app("nfua-studio-test")

W = fixtures.World()
W.make_apps()
P = W.make_pictures()
for k in [k for k in os.environ if k.endswith("SHELL_THEME")]:
    del os.environ[k]                    # the mode comes from the (throwaway) file here
os.environ["XDG_CONFIG_DIRS"] = os.path.join(W.base, "no-system-config")       # no system preset yet
from nfua_common import fonts, theme   # noqa: E402
from nfua_studio import presets, userlayer   # noqa: E402

presets.HOOK_PARTS[:] = []               # only the library's parts and the icons (no stand-in apps)
t = Checks("fresh preset")

d = presets.builtin_default()
t.eq(d["name"], "NFUA default", "the built-in preset's name")
want = {"mode", "icons"} | ({"accent"} if hasattr(theme, "set_accent") else set()) | \
       ({"fonts"} if hasattr(fonts, "set_role") else set())
t.eq(set(d["parts"]), want, "its parts: mode, icons and the library's accent / fonts (when the library has them)")
t.eq(d["parts"]["mode"], {"apps": "dark", "shell": "dark"}, "dark mode (the library's default)")
if "accent" in d["parts"]:
    t.eq(d["parts"]["accent"], {"accent": None}, "the default accent")
if "fonts" in d["parts"]:
    t.eq(d["parts"]["fonts"], {r: None for r in presets.FontsPart.ROLES}, "every font role at its default")

# ---- a new account: nothing to change
plan = presets.plan(presets.builtin_default())
t.eq({pid: diff for pid, diff in plan["parts"].items() if diff}, {}, "a new account: the plan changes nothing", plan)
t.eq(plan["skipped"], {}, "nothing skipped")

# ---- the user changed the look: applying it brings the new account's look back
theme.set_mode(apps="light", shell="light")
if "accent" in d["parts"]:
    theme.set_accent("#c42b1c")
if "fonts" in d["parts"]:
    fonts.set_role("ui", "Fixture Sans", 11)
userlayer_file = os.environ["NFUA_ICONS_FILE"]
os.makedirs(os.path.dirname(userlayer_file), exist_ok=True)
from nfua_studio import store   # noqa: E402
store.save({"alpha.app": {"source": P["set_star"]}}, "test")
plan = presets.plan(presets.builtin_default())
changed = {pid for pid, diff in plan["parts"].items() if diff}
t.eq(changed, want, "after changes: the plan puts every part back", plan["parts"])
res = presets.apply(presets.builtin_default())
t.ok(res.ok, "apply NFUA default", res.as_dict())
t.eq((theme.mode("apps"), theme.mode("shell")), ("dark", "dark"), "dark mode again")
if "accent" in d["parts"]:
    t.eq(theme.accent_setting(), None, "the default accent again")
if "fonts" in d["parts"]:
    t.eq(presets.FontsPart().read(), {r: None for r in presets.FontsPart.ROLES}, "every font role at its default again")
t.eq(userlayer.user_choices(), {}, "every icon at its default again")
plan = presets.plan(presets.builtin_default())
t.eq({pid: diff for pid, diff in plan["parts"].items() if diff}, {}, "and the plan is empty again")
r2 = presets.roll_back()
t.ok(r2 is not None and r2.ok and theme.mode("apps") == "light", "roll back gives the user's look back")
presets.apply(presets.builtin_default(), backup=False)

# ---- the distro's system file
sysdir = tempfile.mkdtemp(prefix="sysconf-", dir=W.base)
os.environ["XDG_CONFIG_DIRS"] = os.path.join(W.base, "first-empty") + ":" + sysdir
f = os.path.join(sysdir, "nfua", "studio", "default-preset.json")
os.makedirs(os.path.dirname(f))
light = {"format": 1, "kind": "nfua-theme", "name": "NFUA default", "parts": {"mode": {"apps": "light", "shell": "dark"},
                                                                                "icons": {}}}
with open(f, "w") as fh:
    json.dump(light, fh)
d = presets.builtin_default()
t.eq((d["parts"], d.get("source")), (light["parts"], f), "a valid system file is the fresh-user preset", d)
t.eq(presets.find("NFUA default")[0]["parts"], light["parts"], "found by name with the system file's parts")
lst = presets.listing()
t.eq(lst["presets"][0], {"name": "NFUA default", "builtin": True, "parts": ["icons", "mode"]},
     "the list shows the system file's parts", lst["presets"][0])
with open(f, "w") as fh:
    fh.write("{not json")
d = presets.builtin_default()
t.ok(d["parts"] == presets.fresh_parts() and d.get("notes") and f in d["notes"][0],
     "a broken system file is named and not used (the built-in look)", d)
with open(f, "w") as fh:
    json.dump({"format": 1, "kind": "something-else", "parts": {}}, fh)
d = presets.builtin_default()
t.ok(d["parts"] == presets.fresh_parts() and d.get("notes"), "a file that is not a preset is not used", d)

t.eq(W.real_unchanged(), [], "the real icon / theme files are unchanged")
qt_exit(t)
