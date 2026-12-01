"""Presets offscreen, with stand-in apps (real nfua_common.cli hooks, files in the throwaway HOME):
parts, snapshot, apply (one call / one key per call / read-only keys / unknown parts), backup +
roll back, .nfua-theme files (icons and wallpaper bundled, unsafe files), the user's list,
the built-in default, the Claude gate, and the fence that keeps tests off the real apps."""
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
qa = widgets.offscreen_gui_app("nfua-studio-test")

W = fixtures.World()
P = W.make_pictures()
for k in [k for k in os.environ if k.endswith("SHELL_THEME")]:
    del os.environ[k]                    # the mode comes from the (throwaway) file here
bar_cfg = W.make_hook_app("nfua-fakebar")
menu_cfg = W.make_hook_app("nfua-fakemenu")
W.make_hook_app("nfua-fakero", refuse_all=True)
desk_cfg = W.make_desktop_app({"image": P["opaque.png"], "style": "fit", "color": "#102030"})
desk_log = os.path.join(W.base, "nfua-desktop-calls.txt")

from nfua_common import theme   # noqa: E402
from nfua_studio import catalog, gate, packs, presets, store, userlayer   # noqa: E402

presets.HOOK_PARTS[:] = [
    ("bar", "Bar", "nfua-fakebar", ("height", "colour", "lock", "items"), {"one_per_call": True}),
    ("menu", "Menu", "nfua-fakemenu", None, {}),
    ("ro", "Refusing", "nfua-fakero", None, {}),
    ("gone", "Not installed", "nfua-notthere", None, {}),
]
t = Checks("presets")
cat = catalog.Catalog()


def calls(name):
    p = os.path.join(W.base, name + "-calls.txt")
    return open(p).read().splitlines() if os.path.exists(p) else []


def reset_calls(name):
    p = os.path.join(W.base, name + "-calls.txt")
    if os.path.exists(p):
        os.unlink(p)


print("-- parts and snapshot")
ids = [p.id for p in presets.parts()]
t.eq([i for i in ids if i not in ("accent", "fonts")], ["mode", "icons", "iconlook", "bar", "menu", "ro", "wallpaper"],
     "the parts: mode, icons, installed apps, wallpaper")
t.eq("accent" in ids, hasattr(theme, "set_accent"), "the accent part only with the library's setter (0.2.5)")
theme.set_mode(apps="dark", shell="dark")
snap = presets.snapshot()
t.eq(snap["parts"]["bar"], {"height": 40, "colour": "#202020", "lock": True, "items": []}, "a stand-in app's settings by --status")
t.eq(snap["parts"]["mode"], {"apps": "dark", "shell": "dark"}, "the mode")
t.eq(snap["parts"]["wallpaper"], {"image": P["opaque.png"], "style": "fit", "color": "#102030", "mode": "picture"},
     "the wallpaper from the desktop's --status (mode \"\" = picture when there is one)")
t.ok("ro" in snap.get("unreadable", {}), "an app that refuses --status is listed as unreadable")
t.eq(presets.check(snap), [], "a snapshot is a valid preset")

print("-- apply")
store.save({"calc.app": {"source": P["set_star"]}}, "an icon before")
reset_calls("nfua-fakebar")
reset_calls("nfua-fakemenu")
night = {"format": 1, "kind": "nfua-theme", "name": "Night", "parts": {
    "mode": {"apps": "light", "shell": "dark"},
    "bar": {"height": 56, "colour": "#000000", "lock": False, "items": ["x"]},
    "menu": {"height": 30, "lock": False},
    "icons": {"alpha.app": {"source": P["set_star"]}},
    "wallpaper": {"color": "#000000", "image": P["good.svg"], "style": "center"},
    "nosuch": {"a": 1}}}
res = presets.apply(night)
r = res.as_dict()
t.ok(r["backup"] and os.path.isfile(r["backup"]), "a backup was written first")
t.eq(sorted(r["parts"]["bar"]["done"]), ["colour", "height", "lock"], "bar: the settable keys are done")
t.ok("items" in r["parts"]["bar"]["refused"], "bar: the read-only key is refused, the rest still done")
bc = calls("nfua-fakebar")
t.eq(sum(1 for c in bc if c.startswith("--set")), 4, "one key per call for an app that takes one key")
t.eq([c for c in calls("nfua-fakemenu") if c.startswith("--set")], ["--set height=30 lock=off"], "one call for an app that takes several")
with open(bar_cfg) as f:
    t.eq(json.load(f).get("height"), 56, "the stand-in app's file holds the new value")
t.eq(theme.mode("apps"), "light", "the apps mode is light")
t.eq(sorted(userlayer.user_choices()), ["alpha.app"], "icons: the preset's choices replace the old ones")
t.ok("not on this system" in r["parts"]["nosuch"]["error"], "an unknown part is skipped and named")
dl = [c for c in open(desk_log).read().splitlines() if c.startswith("--set")]
t.eq(dl, ["--set wallpaper.color=#000000 wallpaper.image=%s wallpaper.style=center" % P["good.svg"]],
     "the wallpaper through the desktop's own --set: ONE call, all or nothing")
with open(desk_cfg) as f:
    t.eq(json.load(f)["wallpaper"].get("style"), "center", "the stand-in desktop holds it")
wp = presets.WallpaperPart()
t.eq(wp.write({"image": "/no/such.png", "style": "fill", "mode": "nope"})["refused"].keys() >= {"image", "mode"}, True,
     "a missing picture and an unknown mode are refused before anything is sent")
r3 = wp.write({"mode": "color", "color": "#336699"})
t.eq(sorted(r3["done"]), ["color", "mode"], "mode and colour")
t.eq(wp.read()["mode"], "color", "read back: colour mode")
wp.write({"mode": "picture"})
t.ok(not res.ok, "the result says not everything went in")

print("-- roll back")
reset_calls("nfua-fakebar")
rb = presets.roll_back()
t.ok(rb is not None, "roll back applies the backup")
with open(bar_cfg) as f:
    t.eq(json.load(f).get("height"), 40, "the bar's height is back")
t.eq(theme.mode("apps"), "dark", "the mode is back")
t.eq(sorted(userlayer.user_choices()), ["calc.app"], "the icons are back")
t.eq(presets.backups(), [], "the used backup is gone")
t.eq(presets.roll_back(), None, "nothing more to roll back")

print("-- AUD-15: backup retention on roll_back error + unreadable before snapshot")
# 1. unreadable part in what the preset writes -> refused overwrite, not silently discarded
bar_before_ro = json.load(open(bar_cfg))
res_unr = presets.apply({"format": 1, "kind": "nfua-theme", "name": "Unreadable",
                         "parts": {"ro": {"height": 99}, "bar": {"height": 77}}})
t.ok(not res_unr.ok and "cannot read current settings for backup" in res_unr.parts["ro"]["error"],
     "unreadable part among preset writes is refused and reported", res_unr.parts.get("ro"))
t.eq(res_unr.parts["bar"]["done"], ["height"], "readable part still applied and backed up")
t.eq(json.load(open(bar_cfg)).get("height"), 77, "readable part written")
t.ok(not any(c.startswith("--set") for c in calls("nfua-fakero")), "unreadable part was never overwritten")
presets.roll_back()
t.eq(json.load(open(bar_cfg)), bar_before_ro, "rolled back cleanly")

# 2. roll_back error keeps the backup file intact; retry after fixing removes it
saved_hooks = list(presets.HOOK_PARTS)
presets.HOOK_PARTS[:] = [
    ("bar", "Bar", "nfua-fakebar", ("height", "colour", "lock"), {"one_per_call": True}),
    ("menu", "Menu", "nfua-fakemenu", ("height", "lock"), {}),
]
try:
    res_ok = presets.apply({"format": 1, "kind": "nfua-theme", "name": "TwoParts",
                            "parts": {"bar": {"height": 64}, "menu": {"height": 28}}})
    t.ok(res_ok.ok and len(presets.backups()) == 1, "backup written before apply", res_ok.parts)
    presets.HOOK_PARTS[:] = [
        ("bar", "Bar", "nfua-fakebar", ("height", "colour", "lock"), {"one_per_call": True}),
        ("menu", "Menu", "nfua-notthere", ("height", "lock"), {}),
    ]
    rb_err = presets.roll_back()
    t.ok(rb_err is not None and not rb_err.ok and "menu" in rb_err.parts and rb_err.parts["menu"].get("error"),
         "roll_back surfaces missing/failing part error", rb_err and rb_err.parts)
    t.eq(len(presets.backups()), 1, "AUD-15: failed roll_back keeps the backup file intact")
    presets.HOOK_PARTS[:] = [
        ("bar", "Bar", "nfua-fakebar", ("height", "colour", "lock"), {"one_per_call": True}),
        ("menu", "Menu", "nfua-fakemenu", ("height", "lock"), {}),
    ]
    rb_retry = presets.roll_back()
    t.ok(rb_retry is not None and rb_retry.ok, "retrying roll_back succeeds once part is back", rb_retry and rb_retry.parts)
    t.eq(presets.backups(), [], "AUD-15: successful roll_back unlinks the backup file")
finally:
    presets.HOOK_PARTS[:] = saved_hooks

print("-- files")
out = os.path.join(W.base, "presets-out")
os.makedirs(out, exist_ok=True)
pre = presets.snapshot(name="Mine")
pre["parts"]["wallpaper"]["image"] = P["opaque.png"]
f1 = presets.save_file(pre, os.path.join(out, "mine" + presets.EXT))
with zipfile.ZipFile(f1) as z:
    names = z.namelist()
t.ok(presets.LIST_NAME in names and "wallpaper/opaque.png" in names and any(n.startswith("icons/calc.app/") for n in names),
     "a .nfua-theme holds the list, the icons and the wallpaper")
loaded, notes = presets.load_file(f1, cat)
t.eq(loaded["name"], "Mine", "it loads")
t.ok(loaded["parts"]["icons"]["calc.app"]["source"].startswith(os.path.expanduser("~/.local/share/nfua/studio/icons")),
     "its icons are copied into the store")
t.ok(os.path.isfile(loaded["parts"]["wallpaper"]["image"]) and "/studio/wallpapers/" in loaded["parts"]["wallpaper"]["image"],
     "its wallpaper is copied into the Studio's folder")
plain = os.path.join(out, "plain.json")
with open(plain, "w") as f:
    json.dump({"format": 1, "kind": "nfua-theme", "name": "Plain", "parts": {"mode": {"apps": "light"}}}, f)
t.eq(presets.load_file(plain, cat)[0]["name"], "Plain", "a plain JSON preset loads")
bad = os.path.join(out, "bad" + presets.EXT)
with zipfile.ZipFile(bad, "w") as z:
    z.writestr(presets.LIST_NAME, json.dumps({"format": 1, "kind": "nfua-theme", "parts": {}}))
    z.writestr("../../evil", "x")
t.raises(packs.PackError, lambda: presets.load_file(bad, cat), "a preset zip with ../ names is refused")
bad2 = os.path.join(out, "bad2" + presets.EXT)
with zipfile.ZipFile(bad2, "w") as z:
    z.writestr(presets.LIST_NAME, json.dumps({"format": 1, "kind": "nfua-theme", "name": "X",
                                               "parts": {"wallpaper": {"image": "wallpaper/../../../etc/passwd"}}}))
d2, n2 = presets.load_file(bad2, cat)
t.eq(d2["parts"]["wallpaper"]["image"], "", "a wallpaper path out of the preset is dropped")
t.raises(packs.PackError, lambda: presets.load_file(P["good.svg"], cat), "a file that is no preset is refused")

print("-- the user's list, the built-in default")
p1 = presets.store_preset(loaded)
p2 = presets.store_preset(loaded)
t.ok(p1 != p2 and len(presets.user_presets()) == 2, "two presets of the same name are kept apart")
presets.delete_preset(p2)
t.eq(len(presets.user_presets()), 1, "delete one")
t.raises(ValueError, lambda: presets.delete_preset(plain), "a file outside the list is never deleted")
t.ok(os.path.exists(plain), "it is still there")
res = presets.apply(presets.builtin_default())
t.eq(userlayer.user_choices(), {}, "NFUA default: every icon back to its default")
t.eq(theme.mode("apps"), "dark", "NFUA default: dark")
presets.roll_back()
t.eq(sorted(userlayer.user_choices()), ["calc.app"], "and roll back after it")

print("-- accent colour and font roles (library 0.2.5; a stand-in of its functions while the library in use lacks them)")
from nfua_common import fonts   # noqa: E402
FAKE = {"accent": None, "roles": {}}
real_lib = hasattr(theme, "set_accent") and hasattr(fonts, "set_role")
if not real_lib:
    def _set_accent(v):
        if v is not None and not (isinstance(v, str) and len(v) == 7 and v[0] == "#"):
            raise ValueError("theme.set_accent: a colour \"#rrggbb\" or None, not %r" % (v,))
        FAKE["accent"] = v.lower() if v else None
        return FAKE["accent"] or "#0078d7"
    theme.set_accent, theme.accent_setting = _set_accent, lambda: FAKE["accent"]

    def _set_role(role, family, size=None):
        if role not in presets.FontsPart.ROLES:
            raise ValueError("unknown role %r" % role)
        if family is None:
            FAKE["roles"].pop(role, None)
        else:
            FAKE["roles"][role] = (family, size)
    fonts.set_role = _set_role
    fonts.size = lambda r: FAKE["roles"].get(r, (None, None))[1]
    fonts.choices = lambda: {r: ((FAKE["roles"][r][0], "file") if r in FAKE["roles"] else (None, None))
                             for r in presets.FontsPart.ROLES}
ids = [p.id for p in presets.parts()]
t.eq(ids[:3], ["mode", "accent", "fonts"], "with the setters: accent and fonts right after the mode")
snap = presets.snapshot(ids={"accent", "fonts"})
t.eq(snap["parts"]["accent"], {"accent": None}, "accent not chosen: null (the default)")
t.eq(snap["parts"]["fonts"], {"ui": None, "mono": None, "serif": None, "symbol": None}, "no role chosen: all null")
look = {"format": presets.FORMAT, "kind": presets.KIND, "name": "Accent and fonts", "parts": {
    "accent": {"accent": "#c42b1c"}, "fonts": {"ui": "DejaVu Sans", "mono": {"family": "DejaVu Sans Mono", "size": 10}}}}
pl = presets.plan(look)
t.eq(pl["parts"]["accent"], {"accent": [None, "#c42b1c"]}, "plan: the accent would change")
t.eq(sorted(pl["parts"]["fonts"]), ["mono", "ui"], "plan: two roles would change")
res = presets.apply(look)
t.ok(res.ok, "apply", res.as_dict())
t.eq(theme.accent_setting(), "#c42b1c", "the accent is set")
t.eq(presets.FontsPart().read()["mono"], {"family": "DejaVu Sans Mono", "size": 10}, "a role with its size")
t.eq(presets.FontsPart().read()["ui"], "DejaVu Sans", "a role without a size")
r2 = presets.apply({"format": presets.FORMAT, "kind": presets.KIND, "name": "Bad",
                    "parts": {"accent": {"accent": "red"}, "fonts": {"nope": "X"}}}, backup=False)
t.ok("accent" in r2.parts["accent"]["refused"] and "nope" in r2.parts["fonts"]["refused"],
     "a bad accent and an unknown role are refused", r2.as_dict())
presets.roll_back()
t.eq((theme.accent_setting(), presets.FontsPart().read()["ui"]), (None, None), "roll back: default accent, no role chosen")

print("-- the gate and the fence")
os.environ["CLAUDE_TEST_GATE"] = "1"
before = open(bar_cfg).read()
t.raises(gate.Refused, lambda: presets.apply(night), "a Claude session cannot apply")
t.raises(gate.Refused, lambda: presets.roll_back(), "nor roll back")
t.raises(gate.Refused, lambda: presets.store_preset(night), "nor keep a preset")
t.eq(open(bar_cfg).read(), before, "nothing changed")
del os.environ["CLAUDE_TEST_GATE"]
import pwd   # noqa: E402
real_bin = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "bin", "anything")
t.raises(presets.PartError, lambda: presets._not_real_in_test([real_bin, "--set"]), "a test never runs a program of the real home")
t.ok(not any(d.startswith(pwd.getpwuid(os.getuid()).pw_dir + "/.local") for d in os.environ["PATH"].split(":")),
     "the real ~/.local/bin is not on the tests' PATH")
t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
