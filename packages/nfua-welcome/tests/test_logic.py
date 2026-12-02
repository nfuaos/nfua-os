"""Welcome's logic without a screen (run through nfua_noscreen): marker, rules file, other
switchers, the keyboard plan and apply, the look through Studio, components through App
Installer, Finish, the Claude-session gate, the harness fence, the command line. Every program
is a stand-in; the real keyboard settings and Studio files are fingerprinted before and after."""
import json
import os
import subprocess
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_welcome import wire   # noqa: E402,F401
from nfua_common import automation, paths, testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

testing.require_harness()
import world   # noqa: E402

world.check_harness()
BEFORE = world.fingerprint()
for k in automation.keys():
    del os.environ[k]
from nfua_welcome import extras, finish, gpu, keyboard, marker, network, restore, safety, studio   # noqa: E402

t = Checks("logic")
RUN = os.path.join(HERE, "run.py")


def cli(w, *args, extra=None):
    p = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=60,
                       env=w.child_env(**(extra or {})))
    return p.returncode, p.stdout, p.stderr


# ------------------------------------------------------------------ marker
def t_marker():
    w = world.World().apply()
    world.clear_home_state()
    t.eq(marker.path(), os.path.join(paths.config_dir("welcome"), "done"), "the marker is in ~/.config/nfua/welcome")
    t.eq(marker.path(), os.path.join(os.environ["HOME"], ".config", "nfua", "welcome", "done"),
         "the marker path rule of run.py's fast path is the same")
    t.ok(not marker.exists(), "no marker in a fresh home")
    marker.write("shown")
    t.eq(marker.read()["how"], "shown", "marker written (shown)")
    t.raises(ValueError, lambda: marker.write("bogus"), "an unknown marker kind is refused")
    t.ok(marker.reset() and not marker.exists(), "reset removes the marker")
    t.ok(marker.reset() is False, "reset without a marker says so")
    base = os.path.join(os.environ["HOME"], ".config", "nfua")
    os.makedirs(os.path.join(base, "welcome"), exist_ok=True)
    t.eq(marker.existing_setup(), [], "Welcome's own folder is not an existing setup")
    os.makedirs(os.path.join(base, "studio"), exist_ok=True)
    t.eq(marker.existing_setup(), ["studio"], "another NFUA settings folder is an existing setup")
    os.rmdir(os.path.join(base, "studio"))
    w.clean()


# ------------------------------------------------------------------ keyboard
def t_rules():
    world.World().apply()
    cat = keyboard.catalog()
    t.ok(("ua", "Ukrainian") in cat["layouts"], "layouts read from the rules file")
    t.ok(("phonetic", "Ukrainian (phonetic)") in cat["variants"]["ua"], "variants read per layout")
    t.ok(any(k == "grp:alt_shift_toggle" for k, _n in cat["switch"]), "switch-key options read")
    t.eq(keyboard.layout_name("us", "intl", cat), "English (US, intl., with dead keys)", "a variant's name")
    t.eq(keyboard.layout_name("xx", "", cat), "xx", "an unknown layout keeps its id")
    import tempfile
    rf = os.path.join(tempfile.gettempdir(), "nfua-test-rules.lst")
    with open(rf, "w") as f:
        f.write("! layout\n  zz Zzz\n  custom A user-defined custom Layout\n  ua Ukrainian\n  us English (US)\n")
    try:
        c2 = keyboard.catalog(rf)
        t.ok(all(k != "custom" for k, _n in c2["layouts"]), "custom layout noise stripped from catalog")
        ord_ids = [k for k, _n in keyboard.ordered_layouts(c2["layouts"])]
        t.eq(ord_ids, ["us", "ua", "zz"], "popular-first ordering puts us, ua before zz")
    finally:
        os.unlink(rf)


SWITCHER = "[Desktop Entry]\nType=Application\nName=Ctrl+Shift layout switch\nExec=/opt/x/shift-layout\n"
TOOL = "[Desktop Entry]\nType=Application\nName=Keyboard layouts at sign-in\nExec=setxkbmap us,de\n"
HIDDEN = "[Desktop Entry]\nType=Application\nName=xxkb\nExec=xxkb\nHidden=true\n"
OTHER_DESKTOP = "[Desktop Entry]\nType=Application\nName=kbdd\nExec=kbdd\nOnlyShowIn=KDE;\n"


def t_switchers():
    world.World().apply()
    t.eq(keyboard.switchers(), [], "a clean world has no other switcher")
    w = world.World(autostart={"a.desktop": SWITCHER, "b.desktop": TOOL, "c.desktop": HIDDEN,
                               "d.desktop": OTHER_DESKTOP}, procs={4242: "gxkb", 4243: "bash"}).apply()
    sw = keyboard.switchers()
    names = sorted((o["kind"], o["where"], o["name"]) for o in sw)
    t.ok(("switcher", "autostart", "Ctrl+Shift layout switch") in names, "an autostart layout switcher is found")
    t.ok(("tool", "autostart", "Keyboard layouts at sign-in") in names, "an autostart layout tool is found")
    t.ok(("switcher", "running", "gxkb") in names, "a running switcher program is found")
    t.ok(not any(o["name"] in ("xxkb", "kbdd") for o in sw), "hidden and other-desktop entries are left out")
    home_auto = os.path.join(os.environ["HOME"], ".config", "autostart")
    os.makedirs(home_auto, exist_ok=True)
    with open(os.path.join(home_auto, "a.desktop"), "w") as f:
        f.write(SWITCHER + "Hidden=true\n")
    t.ok(not any(o["name"] == "Ctrl+Shift layout switch" for o in keyboard.switchers()),
         "a user entry of the same name hides the system one")
    os.remove(os.path.join(home_auto, "a.desktop"))
    w.clean()


def t_kb_plan():
    w = world.World(xkb={"model": "pc105", "layout": "us", "variant": "", "options": "caps:menu,compose:menu"},
                    xfconf={"/Default/XkbDisable": "true"}).apply()
    st = keyboard.now()
    t.eq(st["session"]["layouts"], ["us"], "the session's layouts are read (setxkbmap -query)")
    t.ok(not st["xfce_manages"], "XkbDisable=true: the desktop settings do not manage the keyboard yet")
    p = keyboard.plan({"layouts": ["us", "ua"], "switch": "grp:alt_shift_toggle"}, st)
    argvs = [s["argv"] for s in p["steps"]]
    t.ok(["xfconf-query", "-c", "keyboard-layout", "-p", "/Default/XkbDisable", "-s", "false"] in argvs,
         "the desktop settings take the keyboard over (existing property: -s only)")
    t.ok(["xfconf-query", "-c", "keyboard-layout", "-p", "/Default/XkbLayout", "-n", "-t", "string", "-s", "us,ua"]
         in argvs, "layouts stored for every sign-in (new property: -n -t)")
    t.ok(any(a[-1] == "grp:alt_shift_toggle" and "/Default/XkbOptions/Group" in a for a in argvs), "switch key stored")
    t.ok(any(a[-1] == "compose:menu" and "/Default/XkbOptions/Compose" in a for a in argvs), "Compose key carried over")
    live = [a for a in argvs if a[0] == "setxkbmap"][0]
    t.eq(live[-1], "caps:menu,compose:menu,grp:alt_shift_toggle", "the session keeps its other options now")
    t.ok(any("caps:menu" in r for r in p["red"]), "options the desktop settings cannot keep are named in red")
    t.ok(not any(s.get("dbus") for s in p["steps"]), "no system default unless ticked")
    p2 = keyboard.plan({"layouts": ["us", "ua"], "switch": "grp:alt_shift_toggle", "system": True}, st)
    lc = [(s["dbus"], s["args"]) for s in p2["steps"] if s.get("dbus")]
    t.eq(lc, [("locale1.SetX11Keyboard", ["us,ua", "pc105", ",", "grp:alt_shift_toggle"])],
         "the ticked system default goes to localed's SetX11Keyboard (layouts, model, variants, switch key)")
    t.ok(not any(s["argv"][0] == "localectl" for s in p2["steps"]), "no localectl (it asks no password without a terminal)")
    t.ok(any("administrator password" in r for r in p2["red"]), "the system default carries a red note")
    w.clean()
    w = world.World(xkb={"model": "pc105", "layout": "us", "variant": "", "options": ""},
                    autostart={"a.desktop": SWITCHER}).apply()
    st = keyboard.now()
    p = keyboard.plan({"layouts": ["us", "ua"], "switch": "grp:ctrl_shift_toggle"}, st)
    t.ok(not any("grp:" in " ".join(s["argv"]) for s in p["steps"]),
         "another switcher present: no switch-key option is added")
    t.ok(any("left alone" in n for n in p["notes"]), "and the plan says why")
    w.clean()
    w = world.World(xfconf={"/Default/XkbDisable": "false", "/Default/XkbLayout": "us",
                            "/Default/XkbOptions/Group": "grp:caps_toggle"},
                    xkb={"model": "pc105", "layout": "us", "variant": "", "options": "grp:caps_toggle"}).apply()
    st = keyboard.now()
    t.ok(st["xfce_manages"], "XkbDisable=false: the desktop settings already manage the keyboard")
    p = keyboard.plan({"layouts": ["us", "de"], "variants": ["", "nodeadkeys"], "switch": "keep"}, st)
    argvs = [s["argv"] for s in p["steps"]]
    t.ok(not any("/Default/XkbDisable" in a for a in argvs), "no takeover step when it already manages it")
    t.eq(p["switch"], "grp:caps_toggle", "keep = the switch key in force")
    t.ok(any(a[-1] == ",nodeadkeys" for a in argvs), "variants stored per layout")
    t.eq(p["red"], [], "nothing red for a plain change")
    for bad in ({"layouts": []}, {"layouts": ["us;rm -rf /"]}, {"layouts": ["us"], "switch": "grp:x; y"},
                {"layouts": ["a", "b", "c", "d", "e"]}):
        t.raises(ValueError, lambda b=bad: keyboard.normal(b), "refused: %s" % json.dumps(bad))
    w.clean()


def t_kb_apply():
    w = world.World(xkb={"model": "pc105", "layout": "us", "variant": "", "options": "compose:menu"},
                    xfconf={"/Default/XkbDisable": "true"}, locale1="ok").apply()
    r = keyboard.apply({"layouts": ["us", "ua"], "switch": "grp:alt_shift_toggle", "system": True})
    t.ok(r["ok"], "keyboard applied through the stand-ins (%s)" % r["failed"])
    x = w.read("xfconf-keyboard-layout.json")
    t.eq((x.get("/Default/XkbDisable"), x.get("/Default/XkbLayout"), x.get("/Default/XkbOptions/Group")),
         ("false", "us,ua", "grp:alt_shift_toggle"), "xfconf holds the layouts and the switch key")
    k = w.read("xkb.json")
    t.eq((k["layout"], k["options"]), ("us,ua", "compose:menu,grp:alt_shift_toggle"), "the session uses them now")
    lc = w.calls("locale1")
    t.eq([c["args"] for c in lc], [["us,ua", "pc105", ",", "grp:alt_shift_toggle", False, True]],
         "localed asked once: layouts, model, variants, switch key, convert=false, interactive=true")
    t.ok(lc and lc[0]["allow_interactive"], "the call carries ALLOW_INTERACTIVE_AUTHORIZATION (polkit may show its dialog)")
    t.eq(r.get("system"), "ok", "system default: ok")
    t.eq(w.calls("localectl"), [], "localectl is never run")
    w.clean()
    w = world.World(programs=["setxkbmap"]).apply()
    r = keyboard.apply({"layouts": ["us", "ua"], "switch": "none"})
    t.ok(not r["ok"] and any("sign-in" in f["what"] and "not a stand-in" in f["error"] for f in r["failed"]),
         "a program outside the stand-ins is reported as a failed step, never started")
    w.clean()


def t_kb_system():
    """The system default's other answers: the password dialog closed / password refused (systemd
    answers AccessDenied), no agent (InteractiveAuthorizationRequired), no localed at all, and a
    harness whose system bus is the real one (refused before any call)."""
    from nfua_welcome import locale1
    choice = {"layouts": ["us", "de"], "switch": "keep", "system": True}
    for mode, kind, words in (("denied", "denied", "password dialog was closed"),
                              ("noagent", "noagent", "no password dialog could be shown")):
        w = world.World(xfconf={"/Default/XkbDisable": "true"}, locale1=mode).apply()
        r = keyboard.apply(choice)
        f = [x for x in r["failed"] if "System default" in x["what"]]
        t.ok(not r["ok"] and f and f[0].get("kind") == kind and words in f[0]["error"],
             "localed says %s: a clear message, the step failed" % mode, r["failed"])
        t.ok("nothing" in f[0]["error"].lower() or "not changed" in f[0]["error"] if f else False,
             "%s: the message says nothing was changed" % mode)
        t.eq(r.get("system"), kind, "%s: the result names it" % mode)
        t.ok(any("Layouts for every sign-in" in d for d in r["done"]), "%s: the user's own layouts were still set" % mode)
        t.eq(len(w.calls("locale1")), 1, "%s: localed asked once" % mode)
        w.clean()
    w = world.World(xfconf={"/Default/XkbDisable": "true"}).apply()           # no stand-in localed on the bus
    r = keyboard.apply(choice)
    f = [x for x in r["failed"] if "System default" in x["what"]]
    t.ok(f and f[0].get("kind") == "error" and "not changed" in f[0]["error"], "no localed: an error, nothing changed", r["failed"])
    w.clean()
    w = world.World(xfconf={"/Default/XkbDisable": "true"}, locale1="ok").apply()
    saved = os.environ["DBUS_SYSTEM_BUS_ADDRESS"]
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/run/dbus/system_bus_socket"
    try:
        t.raises(safety.Refused, lambda: locale1.check_bus(), "in a harness the real system bus is refused")
        r = keyboard.apply(choice)
        f = [x for x in r["failed"] if "System default" in x["what"]]
        t.ok(f and "stand-in system bus" in f[0]["error"], "keyboard.apply reports it, nothing called", r["failed"])
    finally:
        os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = saved
    t.eq(w.calls("locale1"), [], "the stand-in localed got no call then")
    # why the old way failed (a note, not a check: systemd's own behaviour): the REAL localectl, with
    # no terminal, against the stand-in localed on this private bus
    import shutil
    import subprocess
    lc = shutil.which("localectl")
    bus = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "")
    if lc and bus and "/run/dbus" not in bus and bus == os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        n = len(w.calls("locale1"))
        subprocess.run([lc, "--no-convert", "set-x11-keymap", "us", "pc105", "", ""], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=30, env=dict(os.environ))
        new = w.calls("locale1")[n:]
        print("NOTE localectl without a terminal: interactive argument %s, ALLOW_INTERACTIVE_AUTHORIZATION flag %s"
              % (new[0]["args"][-1] if new else "?", new[0]["allow_interactive"] if new else "?"))
    t.ok("closed" in locale1.message("denied") and "not changed" in locale1.message("denied"),
         "the cancel / denied text: the dialog closed or the password refused, nothing changed")
    w.clean()


# ------------------------------------------------------------------ look
def t_look():
    w = world.World().apply()
    now = studio.now()
    t.ok(now["available"] and now["presets"] == ["NFUA default", "Night"], "Studio's presets are read")
    t.eq((now["mode"], now["accent"], now["accent_surfaces"]), ("dark", "#0078d7", False), "the look now is read")
    p = studio.plan({"mode": "light", "accent": "#E81123"})
    t.eq(p["changes"].get("mode"), {"apps": "light", "shell": "light"}, "plan: mode change (Studio's dry run)")
    t.eq(p["changes"].get("frames"), {"accent_color": "#e81123"}, "plan: accent change")
    t.ok(not w.read("studio.json"), "a plan writes nothing in Studio")
    t.eq(studio.plan({})["nothing"], True, "an empty look choice is nothing to do")
    t.ok(not [f for f in os.listdir(os.environ["W"]) if f.startswith("nfua-welcome-look-")], "plan's temp folder removed")
    r = studio.apply({"mode": "light", "accent": "#e81123", "accent_surfaces": True})
    st = w.read("studio.json")
    t.ok(r["ok"] and st["parts"]["mode"]["apps"] == "light", "mode applied through Studio")
    t.eq((st["parts"]["frames"]["accent_color"], st["parts"]["frames"]["accent_border"], st["parts"]["taskbar"]["accent"]),
         ("#e81123", True, True), "accent and accent surfaces applied")
    t.eq(len(st["applied"]), 1, "ONE apply (one Roll back in Studio takes it back)")
    t.ok(r["file"].startswith(paths.state_dir("welcome")), "the preset file is kept in Welcome's state folder")
    w = world.World().apply()
    r = studio.apply({"preset": "Night", "mode": "light"})
    st = w.read("studio.json")
    t.ok(r["ok"], "a Studio preset plus a mode applied (%s)" % r.get("error"))
    t.eq(st["parts"]["mode"]["apps"], "light", "the mode on top of the preset wins")
    t.eq(st["parts"].get("alttab", {}).get("thumb_height"), 120, "the preset's own parts are applied")
    t.ok("icons/x.app/x.svg" in st["applied"][0]["files"], "the preset's pictures travel with it")
    t.ok(st["applied"][0]["name"].startswith("Welcome look (Night)"), "the applied file names its preset")
    r = studio.plan({"preset": "Missing"})
    t.ok("error" in r, "a preset Studio does not know is reported")
    t.raises(ValueError, lambda: studio.normal({"accent": "red"}), "accent must be #rrggbb")
    t.raises(ValueError, lambda: studio.normal({"mode": "blue"}), "mode must be light or dark")
    t.raises(ValueError, lambda: studio.normal({"style": "bogus"}), "invalid style refused")
    t.raises(ValueError, lambda: studio.normal({"style": "dock"}), "removed dock style refused")
    t.raises(ValueError, lambda: studio.normal({"folder_icons": "neon"}), "invalid folder_icons refused")
    for bad_cr in (5, -1, 16, True, "bogus"):
        t.raises(ValueError, lambda v=bad_cr: studio.normal({"corner_radius": v}),
                 "invalid corner_radius %r refused" % (bad_cr,))
    w = world.World().apply()
    # R16: Crimson Chevron is index 0 and DEFAULT_WALLPAPER_ID
    t.eq(studio.DEFAULT_WALLPAPER_ID, "nfua-crimson-chevron-4k", "R16: DEFAULT_WALLPAPER_ID is nfua-crimson-chevron-4k")
    t.eq(studio.BUNDLED_WALLPAPERS[0][0], "nfua-crimson-chevron-4k", "R16: Crimson Chevron is index 0 of BUNDLED_WALLPAPERS")
    wp_dir = os.path.join(w.root, "bgs")
    os.makedirs(wp_dir, exist_ok=True)
    for wid, _title, _sub in studio.BUNDLED_WALLPAPERS:
        with open(os.path.join(wp_dir, wid + ".jpg"), "wb") as f:
            f.write(b"\xff\xd8\xff\xd9")
    os.environ["NFUA_WELCOME_BACKGROUNDS"] = wp_dir
    try:
        ws = studio.wallpapers()
        t.eq(ws[0]["id"], "nfua-crimson-chevron-4k", "R16: wallpapers()[0] is nfua-crimson-chevron-4k")
        t.ok((studio.default_wallpaper_path() or "").endswith("nfua-crimson-chevron-4k.jpg"),
             "R16: default_wallpaper_path() resolves to nfua-crimson-chevron-4k.jpg")
    finally:
        os.environ.pop("NFUA_WELCOME_BACKGROUNDS", None)

    t.eq([s["id"] for s in studio.STYLES], ["classic", "modern"], "only classic and modern styles remain")
    t.eq(studio.startmenu_layout_for_style("classic"), "classic", "R36: classic style pairs with layout=classic")
    t.eq(studio.startmenu_layout_for_style("modern"), "modern", "R36: modern style pairs with layout=modern")
    t.eq(studio.icon_style_for_folder_style("classic"), "line", "R15: classic maps to icon_style=line")
    t.eq(studio.icon_style_for_folder_style("esports"), "sharp", "R15: esports maps to icon_style=sharp")
    now = studio.now()
    t.ok(now["style"] == "classic" and now["startmenu_layout_available"] and now["startmenu_layout"] == "classic",
         "R36: current style and startmenu_layout read")
    t.ok(now["folder_icons_available"] and now["folder_icons"] == "classic", "folder_icons read")
    t.ok(now["icon_style_available"] and now["icon_style"] == "line", "R15: icon_style read")
    t.ok(now["corner_radius_available"] and now["corner_radius"] == 0, "corner_radius read")
    p_mod = studio.plan({"style": "modern"})
    t.ok(not p_mod["nothing"] and p_mod["startmenu_layout"]["value"] == "modern"
         and p_mod["startmenu_layout"]["command"] == ["nfua-startmenu", "--set", "layout=modern"]
         and p_mod["changes"].get("taskbar", {}).get("alignment") == "center",
         "R36: plan(style=modern) pairs Studio modern taskbar with nfua-startmenu --set layout=modern")
    p_cls = studio.plan({"style": "classic"})
    t.ok(not p_cls["nothing"] and p_cls["startmenu_layout"]["value"] == "classic"
         and p_cls["startmenu_layout"]["command"] == ["nfua-startmenu", "--set", "layout=classic"],
         "R36: plan(style=classic) pairs Studio classic taskbar with nfua-startmenu --set layout=classic")
    t.eq([c for c in w.calls() if "--set" in c["args"]], [], "R36: plan(style) runs no mutating --set commands")
    t.ok(w.read("startmenu.json") is None, "R36: plan(style) leaves startmenu.json untouched")
    r = studio.apply({"style": "modern"})
    st = w.read("studio.json")
    t.ok(r["ok"] and st["parts"]["frames"]["button_layout"] == "O|HMC"
         and st["parts"]["taskbar"]["style"] == "modern" and st["parts"]["taskbar"]["alignment"] == "center",
         "style modern applies Modern Centered layout to frames & taskbar")
    t.eq((w.read("startmenu.json") or {}).get("layout"), "modern",
         "R36: style modern applies nfua-startmenu --set layout=modern")
    t.ok(r["startmenu_layout"]["ok"] and r["startmenu_layout"]["done"] and r["startmenu_layout"]["value"] == "modern",
         "R36: apply(style=modern) reports startmenu_layout result")
    now_mod = studio.now()
    t.eq((now_mod["style"], now_mod["startmenu_layout"]), ("modern", "modern"),
         "R36: snapshot reflects modern style and startmenu_layout after apply")
    r_cls = studio.apply({"style": "classic"})
    st_cls = w.read("studio.json")
    t.ok(r_cls["ok"] and st_cls["parts"]["taskbar"]["style"] == "classic"
         and st_cls["parts"]["taskbar"]["alignment"] == "left"
         and st_cls["parts"]["frames"]["button_layout"] == "O|HMC",
         "R36: style classic applies Classic Desktop layout to frames & taskbar")
    t.eq((w.read("startmenu.json") or {}).get("layout"), "classic",
         "R36: style classic applies nfua-startmenu --set layout=classic")
    t.ok(r_cls["startmenu_layout"]["ok"] and r_cls["startmenu_layout"]["done"]
         and r_cls["startmenu_layout"]["value"] == "classic",
         "R36: apply(style=classic) reports startmenu_layout result")
    w_no_sm = world.World(programs=["xfconf-query", "setxkbmap", "nfua-studio", "nfua-explorer",
                                    "nfua-settings", "nfua-frames", "nfua-install"]).apply()
    n_no_sm = studio.now()
    t.ok(n_no_sm["available"] and not n_no_sm["startmenu_layout_available"],
         "R36: missing nfua-startmenu reported gracefully without breaking Studio")
    p_no_sm = studio.plan({"style": "modern"})
    t.ok(not p_no_sm["startmenu_layout"]["available"]
         and any("NFUA Start menu" in x for x in p_no_sm["notes"]),
         "R36: plan notes missing nfua-startmenu while still planning Studio style")
    r_no_sm = studio.apply({"style": "modern"})
    t.ok(r_no_sm["ok"] and r_no_sm["startmenu_layout"].get("skipped")
         and (w_no_sm.read("studio.json") or {})["parts"]["taskbar"]["alignment"] == "center",
         "R36: apply degrades gracefully when nfua-startmenu is missing and still applies Studio style")
    w_no_sm.clean()
    w = world.World().apply(NFUA_WELCOME_STANDIN_FAIL="startmenu")
    r_sm_fail = studio.apply({"style": "modern"})
    t.ok(not r_sm_fail["ok"] and "Start menu layout" in r_sm_fail.get("error", ""),
         "R36: nfua-startmenu failure reported")
    os.environ.pop("NFUA_WELCOME_STANDIN_FAIL", None)
    w = world.World().apply()
    p_fc = studio.plan({"folder_icons": "esports", "corner_radius": 8})
    t.ok(not p_fc["nothing"] and p_fc["folder_icons"]["value"] == "esports"
         and p_fc["icon_style"]["value"] == "sharp"
         and p_fc["icon_style"]["command"] == ["nfua-settings", "--set", "icon_style=sharp"]
         and p_fc["corner_radius"]["value"] == 8, "plan reports folder_icons, icon_style, and corner_radius")
    t.eq([c for c in w.calls() if "--set" in c["args"]], [], "plan runs no mutating --set commands")
    r_fc = studio.apply({"folder_icons": "esports", "corner_radius": 8})
    t.ok(r_fc["ok"] and r_fc["done"], "folder_icons, icon_style, and corner_radius applied")
    t.eq((w.read("explorer.json") or {}).get("folder_icons"), "esports", "nfua-explorer --set folder_icons=esports ran")
    t.eq((w.read("settings.json") or {}).get("icon_style"), "sharp", "R15: nfua-settings --set icon_style=sharp ran")
    t.eq((w.read("frames.json") or {}).get("corner_radius"), 8, "nfua-frames --set corner_radius=8 ran")
    r_cl = studio.apply({"folder_icons": "classic"})
    t.ok(r_cl["ok"] and r_cl["done"], "R15: classic/rounded applied")
    t.eq((w.read("explorer.json") or {}).get("folder_icons"), "classic", "R15: nfua-explorer --set folder_icons=classic ran")
    t.eq((w.read("settings.json") or {}).get("icon_style"), "line", "R15: nfua-settings --set icon_style=line ran")
    for cr in (0, 4, 8, 12):
        rc_cr = studio.apply({"corner_radius": cr})
        t.ok(rc_cr["ok"] and (w.read("frames.json") or {}).get("corner_radius") == cr,
             "corner_radius=%d applied" % cr)
    w = world.World(programs=["xfconf-query", "setxkbmap", "nfua-studio", "nfua-settings", "nfua-frames", "nfua-install"]).apply()
    n_no_exp = studio.now()
    t.ok(n_no_exp["available"] and not n_no_exp["folder_icons_available"]
         and n_no_exp["icon_style_available"] and n_no_exp["corner_radius_available"],
         "missing nfua-explorer reported gracefully without breaking Studio/Settings/Frames")
    p_no_exp = studio.plan({"folder_icons": "esports", "corner_radius": 4})
    t.ok(not p_no_exp["folder_icons"]["available"] and p_no_exp["icon_style"]["available"]
         and any("NFUA Explorer" in x for x in p_no_exp["notes"]),
         "plan notes missing nfua-explorer while still planning Settings icon_style")
    r_no_exp = studio.apply({"folder_icons": "esports", "corner_radius": 4})
    t.ok(r_no_exp["ok"] and r_no_exp["folder_icons"].get("skipped")
         and (w.read("settings.json") or {}).get("icon_style") == "sharp"
         and (w.read("frames.json") or {}).get("corner_radius") == 4,
         "apply degrades gracefully when nfua-explorer is missing and still applies icon_style and corner_radius")
    w = world.World(programs=["xfconf-query", "setxkbmap", "nfua-studio", "nfua-explorer", "nfua-frames", "nfua-install"]).apply()
    n_no_set = studio.now()
    t.ok(n_no_set["folder_icons_available"] and not n_no_set["icon_style_available"],
         "R15: missing nfua-settings reported gracefully without breaking Explorer")
    r_no_set = studio.apply({"folder_icons": "esports"})
    t.ok(r_no_set["ok"] and r_no_set["icon_style"].get("skipped")
         and (w.read("explorer.json") or {}).get("folder_icons") == "esports",
         "R15: apply degrades gracefully when nfua-settings is missing and still applies folder_icons")
    w = world.World().apply(NFUA_WELCOME_STANDIN_FAIL="explorer")
    t.ok(not studio.apply({"folder_icons": "esports"})["ok"], "explorer failure reported")
    os.environ["NFUA_WELCOME_STANDIN_FAIL"] = "settings"
    r_set_fail = studio.apply({"folder_icons": "esports"})
    t.ok(not r_set_fail["ok"] and "Settings icon style" in r_set_fail.get("error", ""),
         "R15: settings icon_style failure reported")
    os.environ["NFUA_WELCOME_STANDIN_FAIL"] = "frames"
    t.ok(not studio.apply({"corner_radius": 8})["ok"], "frames failure reported")
    os.environ.pop("NFUA_WELCOME_STANDIN_FAIL", None)
    w = world.World(studio=None).apply(NFUA_WELCOME_STANDIN_FAIL="studio")
    r = studio.apply({"mode": "light"})
    t.ok(not r["ok"] and "could not write" in r["error"], "a Studio failure is reported with its words")
    os.environ.pop("NFUA_WELCOME_STANDIN_FAIL", None)
    w = world.World(programs=["xfconf-query", "setxkbmap", "nfua-install"]).apply()
    n = studio.now()
    t.ok(not n["available"] and "not installed" in n["error"], "Studio missing: the step says so")
    t.ok("error" in studio.plan({"mode": "light"}), "Studio missing: no plan, no crash")


# ------------------------------------------------------------------ extras
def t_extras():
    w = world.World().apply()
    n = extras.now()
    t.eq([c["id"] for c in n["components"]], ["overlay", "vkcapture", "studio"], "components read from App Installer")
    t.eq([b["id"] for b in n["bundles"]], ["gamer"], "bundles read")
    p = extras.plan(["gamer"])
    t.eq(p["apt"], ["mangohud"], "App Installer's own plan for the ticked ids")
    t.eq(extras.launch_argv(["gamer"])[1:], ["--page", "extras"], "without --select: only the page opens")
    r = extras.launch(["gamer", "overlay"])
    time.sleep(1.0)
    t.ok(r["ok"] and not r["handed"], "launched without handing the ids (App Installer lacks --select)")
    t.eq((w.read("install-opened.json") or {}).get("args"), ["--page", "extras"], "App Installer opened on its page")
    w = world.World(select=True).apply()
    r = extras.launch(["gamer", "overlay"])
    time.sleep(1.0)
    t.ok(r["handed"], "with --select the ids are handed over")
    t.eq((w.read("install-opened.json") or {}).get("args"), ["--page", "extras", "--select", "gamer", "overlay"],
         "App Installer got the ticked ids")
    t.raises(ValueError, lambda: extras.normal(["ok", "bad id;x"]), "a bad component id is refused")
    t.eq(extras.normal("a, b a"), ["a", "b"], "ids from text, no doubles")
    world.World(programs=["xfconf-query"]).apply()
    n = extras.now()
    t.ok(not n["available"] and "not installed" in n["error"], "App Installer missing: the step says so")
    # the photo import (no menu entry of its own on NFUA OS): opened from this step, stand-in only
    w = world.World().apply()
    t.ok(extras.import_command() and extras.import_command().endswith("/nfua-import"),
         "the photo import is found (nfua-import)", extras.import_command())
    r = extras.open_import()
    time.sleep(1.0)
    t.ok(r["ok"], "Import photos and videos starts", r)
    t.eq((w.read("import-opened.json") or {}).get("args"), [], "nfua-import was started, no arguments")
    w = world.World(programs=["xfconf-query", "nfua-install"]).apply()
    t.eq(extras.import_command(), None, "nfua-import not installed: not found")
    r = extras.open_import()
    t.ok(not r["ok"] and "not installed" in r["error"] and w.read("import-opened.json") is None,
         "... and nothing starts, the step says so", r)
    w = world.World().apply()
    os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"      # after apply(): the world clears CLAUDE* names
    try:
        t.raises(safety.Refused, extras.open_import, "a Claude session: the import is not started")
        t.eq(w.read("import-opened.json"), None, "... nothing was started")
    finally:
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)


# ------------------------------------------------------------------ network
def t_network():
    w = world.World().apply()
    st = network.now()
    t.ok(st["available"] and st["online"] is True, "online state read from nmcli stand-in", st)
    t.ok(st["wifi_available"] and st["network_app"], "Wi-Fi adapter and Network Settings detected", st)
    w.clean()

    w = world.World(network={
        "running": True, "state": "disconnected", "connectivity": "none",
        "wifi_available": True, "wifi_enabled": True,
        "networks": [{"in_use": False, "ssid": "Home:WiFi", "signal": 90, "security": "WPA2", "password": "secret"},
                     {"in_use": False, "ssid": "Guest", "signal": 45, "security": "Open"}],
    }).apply()
    st = network.now()
    t.ok(st["available"] and st["online"] is False, "offline state detected", st)
    t.eq([n["ssid"] for n in st["networks"]], ["Home:WiFi", "Guest"], "networks parsed with escaped colons")
    r_bad = network.connect("Home:WiFi", "wrong")
    t.ok(not r_bad["ok"], "wrong password fails cleanly", r_bad)
    t.ok("Secrets were required" not in r_bad["error"] and "password" in r_bad["error"].lower(),
         "M-185: wrong password translates raw nmcli stderr to friendly message", r_bad)

    # M-185: is_secured_security & raw nmcli error translations
    t.ok(network.is_secured_security("WPA2") and network.is_secured_security("WPA3"),
         "M-185: WPA2/WPA3 recognized as secured")
    t.ok(not network.is_secured_security("") and not network.is_secured_security("--")
         and not network.is_secured_security("Open") and not network.is_secured_security("none"),
         "M-185: Open/--/empty/none recognized as unsecured")
    for raw, must_have, must_not_have in (
        ("Error: 802-11-wireless-security.psk: property is missing.",
         "password", ("802-11-wireless-security", ".psk", "property is missing")),
        ("Error: Connection activation failed: (7) Secrets were required, but not provided.",
         "password", ("Secrets were required", "(7)")),
        ("Error: No network with SSID 'CafeWiFi' found.",
         "CafeWiFi", ("No network with SSID", "Error:")),
        ("Error: Timeout 90 sec expired.",
         "timed out", ("90 sec expired", "Error:")),
        ("nmcli: no answer after 30 s",
         "timed out", ("nmcli:",)),
        ("Error: Connection activation failed.",
         "Could not connect", ("Connection activation failed", "Error:")),
        ("Error: Connection activation failed: (5) IP configuration could not be reserved (no available address, timeout, etc.).",
         "IP address", ("(5)", "reserved")),
        ("Error: Wi-Fi is disabled.",
         "turned off", ("Error:",)),
        ("Usage: nmcli device wifi connect <SSID> --ask",
         "Could not connect", ("nmcli", "--ask", "Usage:")),
    ):
        msg = network.translate_error(raw, "CafeWiFi")
        t.ok(must_have.lower() in msg.lower() and all(bad not in msg for bad in must_not_have),
             "M-185 translate_error(%r) -> %r" % (raw, msg))

    # End-to-end nmcli stand-in error translation for missing SSID / activation failed / raw psk stderr
    r_missing = network.connect("NoSuchNet", "secret")
    t.ok(not r_missing["ok"] and "NoSuchNet" in r_missing["error"] and "Refresh" in r_missing["error"]
         and "No network with SSID" not in r_missing["error"],
         "M-185: missing SSID translated end-to-end", r_missing)
    os.environ["NFUA_WELCOME_STANDIN_FAIL"] = "network"
    try:
        r_act = network.connect("Home:WiFi", "secret")
    finally:
        os.environ.pop("NFUA_WELCOME_STANDIN_FAIL", None)
    t.ok(not r_act["ok"] and "Could not connect to Home:WiFi" in r_act["error"]
         and "Connection activation failed" not in r_act["error"],
         "M-185: activation failed translated end-to-end", r_act)
    w.write("network.json", {
        "running": True, "state": "disconnected", "connectivity": "none",
        "wifi_available": True, "wifi_enabled": True,
        "connect_error": "Error: 802-11-wireless-security.psk: property is missing.",
        "networks": [{"in_use": False, "ssid": "Home:WiFi", "signal": 90, "security": "WPA2", "password": "secret"}],
    })
    r_psk = network.connect("Home:WiFi", "secret")
    t.ok(not r_psk["ok"] and "password" in r_psk["error"].lower() and "802-11" not in r_psk["error"],
         "M-185: 802-11-wireless-security.psk translated end-to-end", r_psk)
    w.write("network.json", {
        "running": True, "state": "disconnected", "connectivity": "none",
        "wifi_available": True, "wifi_enabled": True,
        "networks": [{"in_use": False, "ssid": "Home:WiFi", "signal": 90, "security": "WPA2", "password": "secret"},
                     {"in_use": False, "ssid": "Guest", "signal": 45, "security": "Open"}],
    })

    r_ok = network.connect("Home:WiFi", "secret")
    t.ok(r_ok["ok"], "connects with right password", r_ok)
    t.ok(network.now()["online"] is True, "state becomes online after connecting")
    r_app = network.open_settings()
    time.sleep(0.5)
    t.ok(r_app["ok"], "Network Settings launches", r_app)
    t.eq((w.read("network-opened.json") or {}).get("args"), ["--page", "wifi"], "opened on Wi-Fi page")
    os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
    try:
        t.raises(safety.Refused, lambda: network.connect("Guest"), "Claude gate blocks Wi-Fi connect")
        t.raises(safety.Refused, network.open_settings, "Claude gate blocks Network Settings launch")
    finally:
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
    w.clean()

    w = world.World(programs=["xfconf-query", "setxkbmap"]).apply()
    st_no = network.now()
    t.ok(not st_no["available"] and st_no["online"] is None and not st_no["network_app"],
         "missing nmcli/nfua-network degrades cleanly", st_no)
    w.clean()


# ------------------------------------------------------------------ finish, gate, fence
def t_finish():
    w = world.World(select=True).apply()
    world.clear_home_state()
    c = {"keyboard": {"layouts": ["us", "ua"], "switch": "grp:alt_shift_toggle"},
         "look": {"mode": "light", "style": "modern", "folder_icons": "esports", "corner_radius": 12}, "extras": ["gamer"]}
    p = finish.plan(c)
    txt = "\n".join(finish.text(p))
    t.ok("Layouts for every sign-in: us,ua" in txt and "mode" in txt and "mangohud" in txt
         and "layout=modern" in txt and "Modern Grid" in txt
         and "folder_icons=esports" in txt and "icon_style=sharp" in txt and "corner_radius=12" in txt,
         "the plan text names all three steps including startmenu layout, folder_icons, icon_style, and corner_radius")
    t.ok(not w.calls("nfua-install") or all("--page" not in c_["args"] for c_ in w.calls("nfua-install")),
         "planning opens nothing")
    seen = []
    r = finish.run(c, on_step=lambda part, text: seen.append(part))
    time.sleep(1.0)
    t.ok(r["ok"], "Finish did all three (%s)" % json.dumps(r)[:300])
    t.eq((w.read("startmenu.json") or {}).get("layout"), "modern", "R36: Finish applied Start menu layout=modern")
    t.eq((w.read("explorer.json") or {}).get("folder_icons"), "esports", "Finish applied folder_icons")
    t.eq((w.read("settings.json") or {}).get("icon_style"), "sharp", "R15: Finish applied Settings icon_style=sharp")
    t.eq((w.read("frames.json") or {}).get("corner_radius"), 12, "Finish applied corner_radius")
    t.eq(sorted(set(seen)), ["extras", "keyboard", "look"], "progress was reported for each step")
    m = marker.read()
    t.eq((m["how"], m["parts"]), ("finished", {"keyboard": "done", "look": "done", "extras": "done"}),
         "the marker says finished, step by step")
    world.clear_home_state()
    w = world.World().apply()
    r = finish.run({"keyboard": None, "look": None, "extras": None})
    t.eq(marker.read()["parts"], {"keyboard": "skipped", "look": "skipped", "extras": "skipped"},
         "everything skipped: nothing run, marker still written")
    t.eq([c_ for c_ in w.calls() if c_["prog"] != "nfua-install" or "--page" in c_["args"]], [],
         "and no program was asked to change anything")
    world.clear_home_state()
    finish.skip_all()
    t.eq(marker.read()["how"], "skipped", "Skip setup writes the marker")


def t_gate():
    w = world.World().apply()
    world.clear_home_state()
    for var in ("CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[var] = "test"
        try:
            t.ok(safety.gate() is not None, "%s closes the gate" % var)
            t.raises(safety.Refused, lambda: finish.run({"look": {"mode": "light"}}), "Finish is refused (%s)" % var)
            t.raises(safety.Refused, lambda: keyboard.apply({"layouts": ["de"]}), "keyboard changes are refused (%s)" % var)
            t.raises(safety.Refused, lambda: studio.apply({"mode": "light"}), "look changes are refused (%s)" % var)
            t.raises(safety.Refused, lambda: studio.apply({"style": "modern"}),
                     "R36: style/startmenu changes are refused (%s)" % var)
            t.raises(safety.Refused, lambda: studio.apply({"folder_icons": "esports", "corner_radius": 8}),
                     "folder_icons/corner_radius changes are refused (%s)" % var)
            t.raises(safety.Refused, lambda: extras.launch(["gamer"]), "starting App Installer is refused (%s)" % var)
            t.raises(safety.Refused, finish.skip_all, "even Skip setup writes no marker (%s)" % var)
            p = finish.plan({"keyboard": {"layouts": ["us", "ua"]},
                             "look": {"mode": "light", "style": "modern", "folder_icons": "esports", "corner_radius": 8}})
            t.ok(p["gate"] and p["parts"]["look"]["changes"]
                 and p["parts"]["look"]["startmenu_layout"]["value"] == "modern"
                 and p["parts"]["look"]["folder_icons"]["value"] == "esports"
                 and p["parts"]["look"]["corner_radius"]["value"] == 8, "but --plan still works (%s)" % var)
        finally:
            del os.environ[var]
    changing = [c for c in w.calls() if c["prog"] in ("setxkbmap", "xfconf-query", "localectl", "locale1")
                and "-query" not in c["args"] and "-lv" not in c["args"]]
    t.eq(changing, [], "no stand-in got a changing call under the gate")
    t.ok(not marker.exists(), "no marker under the gate")
    t.ok(not w.read("studio.json"), "Studio's state untouched under the gate")
    os.environ["NFUA_WELCOME_READONLY"] = "1"
    t.ok(safety.gate() is not None, "$NFUA_WELCOME_READONLY closes the gate too")
    del os.environ["NFUA_WELCOME_READONLY"]


def t_fence():
    world.World().apply()
    saved = os.environ.pop("NFUA_WELCOME_STANDINS")
    rc, _o, err = safety.run(["setxkbmap", "-query"], read_only=True)
    t.ok(rc == 126 and "STANDINS" in err, "in a harness without stand-ins no program is started")
    os.environ["NFUA_WELCOME_STANDINS"] = saved
    rc, _o, err = safety.run(["/usr/bin/env", "true"], read_only=True)
    t.ok(rc == 126 and "not a stand-in" in err, "a real program is refused in a harness")
    t.raises(safety.Refused, lambda: safety.check_program("/usr/bin/setxkbmap"), "check_program refuses it too")
    t.raises(safety.Refused, lambda: safety.check_write("/tmp/elsewhere/x"), "a write outside the fence is refused")
    saved = os.environ.pop("NFUA_WELCOME_FENCE")
    t.raises(safety.Refused, lambda: marker.write("shown"), "no fence: no marker write")
    os.environ["NFUA_WELCOME_FENCE"] = saved


def t_cli():
    w = world.World(select=True)
    world.clear_home_state()
    rc, out, err = cli(w, "--version")
    t.ok(rc == 0 and out.startswith("nfua-welcome "), "--version")
    rc, out, err = cli(w, "--plan", "--layouts", "us,ua", "--switch", "grp:alt_shift_toggle", "--mode", "light",
                       "--accent", "#10893e", "--style", "modern", "--folder-icons", "esports", "--corner-radius", "8",
                       "--extras", "gamer,overlay")
    p = json.loads(out) if rc == 0 else {}
    t.ok(rc == 0 and p["parts"]["extras"]["opens"][-3:] == ["--select", "gamer", "overlay"], "--plan as JSON (%s)" % err)
    t.ok(any("Look (through NFUA Studio" in x for x in p.get("text", [])), "--plan carries the plain text too")
    t.ok(p["parts"]["look"].get("startmenu_layout", {}).get("value") == "modern"
         and p["parts"]["look"].get("folder_icons", {}).get("value") == "esports"
         and p["parts"]["look"].get("icon_style", {}).get("value") == "sharp"
         and p["parts"]["look"].get("corner_radius", {}).get("value") == 8
         and any("layout=modern" in x for x in p.get("text", []))
         and any("folder_icons=esports" in x for x in p.get("text", []))
         and any("icon_style=sharp" in x for x in p.get("text", []))
         and any("corner_radius=8" in x for x in p.get("text", [])),
         "--plan reports exact startmenu_layout, folder_icons, icon_style, and corner_radius actions")
    t.ok(not w.read("startmenu.json") and not w.read("explorer.json")
         and not w.read("settings.json") and not w.read("frames.json"),
         "--plan writes nothing to startmenu, explorer, settings, or frames")
    rc_cls_p, out_cls_p, _err_cls_p = cli(w, "--plan", "--style", "classic")
    p_cls_cli = json.loads(out_cls_p) if rc_cls_p == 0 else {}
    t.ok(rc_cls_p == 0 and p_cls_cli["parts"]["look"].get("startmenu_layout", {}).get("value") == "classic"
         and any("layout=classic" in x and "Classic 2-column" in x for x in p_cls_cli.get("text", [])),
         "R36: --plan --style classic reports nfua-startmenu --set layout=classic")
    rc, out, err = cli(w, "--plan", "--corner-radius", "5")
    t.eq(rc, 2, "--plan with invalid corner_radius: usage error")
    rc, out, err = cli(w, "--plan", "--layouts", "us;x")
    t.eq(rc, 2, "--plan with a bad layout: usage error")
    rc, out, err = cli(w, "--finish", "--mode", "light")
    t.eq(rc, 2, "--finish without --yes is refused")
    for var in ("CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, out, err = cli(w, "--finish", "--mode", "light", "--yes", extra={var: "x"})
        t.ok(rc == 1 and "automation session" in out, "--finish from %s: refused" % var, out)
        t.ok(not w.read("studio.json"), "and nothing changed (%s)" % var)
    rc, out, err = cli(w, "--finish", "--mode", "light", "--style", "modern", "--folder-icons", "esports",
                       "--corner-radius", "8", "--yes")
    t.ok(rc == 0 and w.read("studio.json")["parts"]["mode"]["apps"] == "light"
         and (w.read("studio.json")["parts"].get("taskbar") or {}).get("alignment") == "center"
         and (w.read("startmenu.json") or {}).get("layout") == "modern"
         and (w.read("explorer.json") or {}).get("folder_icons") == "esports"
         and (w.read("settings.json") or {}).get("icon_style") == "sharp"
         and (w.read("frames.json") or {}).get("corner_radius") == 8,
         "--finish --yes applies look, style+startmenu layout=modern, folder_icons, icon_style, corner_radius")
    rc2, _out2, _err2 = cli(w, "--finish", "--style", "classic", "--folder-icons", "classic", "--yes")
    t.ok(rc2 == 0 and (w.read("studio.json")["parts"].get("taskbar") or {}).get("alignment") == "left"
         and (w.read("startmenu.json") or {}).get("layout") == "classic"
         and (w.read("explorer.json") or {}).get("folder_icons") == "classic"
         and (w.read("settings.json") or {}).get("icon_style") == "line",
         "R15+R36: --finish --style classic --folder-icons classic --yes applies classic + layout=classic + icon_style=line")
    t.eq(marker.read()["how"], "finished", "--finish writes the marker")
    for var in ("CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, out, err = cli(w, "--reset", extra={var: "x"})
        t.ok(rc == 1 and marker.exists(), "--reset from %s: refused" % var)
    rc, out, err = cli(w, "--reset")
    t.ok(rc == 0 and json.loads(out)["was_there"] and not marker.exists(), "--reset removes the marker")
    rc, out, err = cli(w, "--list", "--json")
    d = json.loads(out) if rc == 0 else {}
    t.ok(rc == 0 and d["look"]["available"] and d["extras"]["bundles"] and d["keyboard"]["session"]["layouts"]
         and "gpu" in d, "--list --json shows all three steps plus gpu status")
    rc, out, err = cli(w, "--status")
    t.ok(rc == 0 and json.loads(out).get("running") is False, "--status of a closed Welcome")
    rc, out, err = cli(w, "--bogus")
    t.eq(rc, 2, "an unknown argument: usage error")


def t_fast_path():
    w = world.World()
    world.clear_home_state()
    marker.write("finished")
    env = w.child_env(DISPLAY=":12345")
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, "-X", "importtime", RUN, "--first-sign-in"], capture_output=True, text=True,
                       env=env, timeout=30)
    dt = time.monotonic() - t0
    t.eq(p.returncode, 0, "--first-sign-in with the marker: exit 0")
    imported = [ln.split("|")[-1].strip() for ln in p.stderr.splitlines() if ln.startswith("import time:")]
    t.ok(not any(m.startswith(("PyQt6", "nfua_common", "nfua_welcome", "json")) for m in imported),
         "the fast path imports no toolkit, no library, not even json")
    t.ok(dt < 1.0, "and is quick (%.0f ms with -X importtime)" % (dt * 1000))
    world.clear_home_state()
    for var in ("CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        p = subprocess.run([sys.executable, RUN, "--first-sign-in"], capture_output=True, text=True,
                           env=w.child_env(**{var: "x"}), timeout=30)
        t.ok(p.returncode == 0 and not marker.exists(), "--first-sign-in from %s: no window, no marker" % var)
    p = subprocess.run([sys.executable, RUN, "--first-sign-in"], capture_output=True, text=True,
                       env=w.child_env(DISPLAY=None), timeout=30)
    t.ok(p.returncode == 1 and not marker.exists(), "--first-sign-in without a screen: no window, no marker")


def t_speech_hotkeys():
    voice_install = {
        "components": [{"id": "voice", "name": "Voice commands", "state": "not installed", "detail": "",
                        "steps": [{"kind": "module", "module": "nfua-voice"}]},
                       {"id": "overlay", "name": "Game overlay", "state": "not installed", "detail": ""}],
        "bundles": [],
    }
    w = world.World(install=voice_install, shortcuts={}).apply()
    world.clear_home_state()
    # Fresh install without speech keeps Menu unbound
    r_no = finish.run({"extras": ["overlay"]})
    t.ok(r_no["ok"], "non-speech finish succeeds")
    t.eq(w.read("xfconf-xfce4-keyboard-shortcuts.json"), {}, "non-speech extras never bind Menu or speech hotkeys")

    # Planning voice includes speech hotkeys
    p = finish.plan({"extras": ["voice"]})
    hk_plan = p["parts"]["extras"].get("speech_hotkeys", [])
    t.eq([(x["keys"], x["command"], x["do"]) for x in hk_plan],
         [("<Super>c", "nfua-voice", "bind"), ("Menu", "nfua-voice", "bind"),
          ("<Super>h", "nfua-dictate", "bind"), ("Scroll_Lock", "nfua-dictate", "bind")],
         "N-16: plan lists all 4 free speech hotkeys")
    t.ok(any("Menu -> nfua-voice" in ln for ln in finish.text(p)), "plan text mentions binding Menu")

    # Taken Menu is respected while free keys are bound
    w2 = world.World(install=voice_install,
                     shortcuts={"/commands/custom/Menu": "/usr/bin/other-app"}).apply()
    r_yes = finish.run({"extras": ["voice"]})
    t.ok(r_yes["ok"], "voice finish succeeds with taken Menu")
    sc = w2.read("xfconf-xfce4-keyboard-shortcuts.json")
    t.eq(sc.get("/commands/custom/Menu"), "/usr/bin/other-app", "taken Menu shortcut is left alone")
    t.eq((sc.get("/commands/custom/<Super>c"), sc.get("/commands/custom/<Super>h"),
          sc.get("/commands/custom/Scroll_Lock")),
         ("nfua-voice", "nfua-dictate", "nfua-dictate"), "free speech hotkeys are bound")
    t.eq(sc.get("/commands/custom/<Super>c/startup-notify"), "false", "startup-notify disabled on bound shortcut")
    w.clean()
    w2.clean()

    # Fresh install with free Menu binds all 4
    w3 = world.World(install=voice_install, shortcuts={}).apply()
    r3 = finish.run({"extras": ["voice"]})
    sc3 = w3.read("xfconf-xfce4-keyboard-shortcuts.json")
    t.eq((sc3.get("/commands/custom/Menu"), sc3.get("/commands/custom/<Super>c"),
          sc3.get("/commands/custom/<Super>h"), sc3.get("/commands/custom/Scroll_Lock")),
         ("nfua-voice", "nfua-voice", "nfua-dictate", "nfua-dictate"),
         "N-16: all 4 speech hotkeys bound when free", r3)
    os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
    try:
        t.raises(safety.Refused, lambda: extras.bind_speech_hotkeys(["voice"]), "speech hotkey bind refused under gate")
    finally:
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
    w3.clean()


def t_restore():
    w = world.World(restore={"points": 0, "enabled": False, "protection": False,
                             "helper": {"installed": True}, "created": []}).apply()
    st = restore.now()
    t.ok(st["available"] and st["points"] == 0 and st["offer"] is True,
         "N-24: 0 points with helper installed offers initial restore point", st)
    os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
    try:
        t.raises(safety.Refused, lambda: restore.create("Initial setup"), "N-24: restore create refused under gate")
    finally:
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
    t.eq(w.calls("nfua-restore"), [{"prog": "nfua-restore", "args": ["--status", "--json"], "claude": False}],
         "gate never calls nfua-restore --configure or --create")
    r = restore.create("Initial setup")
    t.ok(r["ok"] and r.get("id") == "20261129-000001", "N-24: restore.create enables protection and makes first point", r)
    st2 = restore.now()
    t.ok(st2["points"] == 1 and st2["enabled"] is True and st2["offer"] is False,
         "N-24: once a point exists, offer becomes False", st2)
    w.clean()

    w_no_helper = world.World(restore={"points": 0, "enabled": False, "helper": {"installed": False}}).apply()
    t.ok(restore.now()["offer"] is False, "N-24: missing helper does not offer restore point creation")
    w_no_helper.clean()

    w_missing = world.World(programs=["xfconf-query", "setxkbmap"]).apply()
    t.ok(restore.now()["available"] is False and restore.now()["offer"] is False, "N-24: missing nfua-restore degrades")
    w_missing.clean()


def t_gpu():
    # 1. NVIDIA 0x10de with driver=nvidia -> no warning
    w_ok = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                              "device": "0x2786", "driver": "nvidia"}]).apply()
    st_ok = gpu.nvidia_driver_status()
    t.ok(len(st_ok["nvidia_gpus"]) == 1 and not st_ok["warning"] and st_ok["drivers"] == [],
         "B3b: NVIDIA 0x10de with driver=nvidia raises no warning", st_ok)
    w_ok.clean()

    # 2. NVIDIA 0x10de with driver=nouveau + Secure Boot -> warning with Secure Boot MOK & Pascal guidance
    w_nv = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                              "device": "0x1c03", "driver": "nouveau"}], secure_boot=True).apply()
    st_nv = gpu.nvidia_driver_status()
    t.ok(st_nv["warning"] and st_nv["drivers"] == ["nouveau"] and st_nv["secure_boot"] is True,
         "B3b: NVIDIA 0x10de with driver=nouveau raises warning", st_nv)
    msg_nv = gpu.banner_message(st_nv)
    t.ok("nouveau" in msg_nv and "Secure Boot" in msg_nv and "MOK" in msg_nv and "Pascal" in msg_nv,
         "B3b: nouveau banner explains Secure Boot MOK and Pascal closed-module requirement", msg_nv)
    gtxt = gpu.guide_text(st_nv)
    t.ok("Secure Boot" in gtxt and "MOK" in gtxt and "GTX 10-series" in gtxt and "nfua-devmgr" in gtxt,
         "B3b: guide text covers Secure Boot MOK and GTX 10-series Pascal")
    r_dm = gpu.open_devmgr()
    time.sleep(0.5)
    t.ok(r_dm["ok"] and (w_nv.read("devmgr-opened.json") or {}).get("args") == ["--view", "drivers"],
         "B3b: open_devmgr launches nfua-devmgr --view drivers via stand-in", r_dm)
    t.eq([c for c in w_nv.calls() if c["prog"] == "sudo"], [], "B3b: never calls sudo")
    os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
    try:
        t.raises(safety.Refused, gpu.open_devmgr, "B3b: automation gate blocks open_devmgr")
    finally:
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
    w_nv.clean()

    # 3. NVIDIA 0x10de 3D controller (0x030200) unbound + efifb -> warning
    w_unb = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030200",
                               "device": "0x1b80", "driver": ""}]).apply()
    st_unb = gpu.nvidia_driver_status()
    t.ok(st_unb["warning"] and st_unb["drivers"] == ["unbound"],
         "B3b: unbound NVIDIA 3D controller raises warning", st_unb)
    t.ok("unbound" in gpu.banner_message(st_unb), "B3b: unbound message names unbound state")
    w_unb.clean()

    w_efi = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                               "device": "0x2786", "driver": "efifb"}]).apply()
    st_efi = gpu.nvidia_driver_status()
    t.ok(st_efi["warning"] and st_efi["drivers"] == ["efifb"],
         "B3b: efifb NVIDIA VGA controller raises warning", st_efi)
    w_efi.clean()

    # 4. Non-NVIDIA GPUs (Intel, AMD) and non-display NVIDIA audio function (0x040300) -> no warning
    w_non = world.World(gpus=[
        {"slot": "0000:00:02.0", "vendor": "0x8086", "class": "0x030000", "device": "0x9a49", "driver": "i915"},
        {"slot": "0000:03:00.0", "vendor": "0x1002", "class": "0x030000", "device": "0x73df", "driver": "amdgpu"},
        {"slot": "0000:01:00.1", "vendor": "0x10de", "class": "0x040300", "device": "0x22bc", "driver": "snd_hda_intel"},
    ]).apply()
    st_non = gpu.nvidia_driver_status()
    t.ok(not st_non["warning"] and st_non["nvidia_gpus"] == [],
         "B3b: non-NVIDIA GPU and NVIDIA audio function do not trigger warning", st_non)
    w_non.clean()

    # 5. Missing nfua-devmgr degrades gracefully
    w_nodm = world.World(programs=["xfconf-query", "setxkbmap"],
                         gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                                "device": "0x1c03", "driver": "nouveau"}]).apply()
    st_nodm = gpu.nvidia_driver_status()
    t.ok(st_nodm["warning"] and not st_nodm["devmgr_app"], "B3b: missing nfua-devmgr reported cleanly")
    r_nodm = gpu.open_devmgr()
    t.ok(not r_nodm["ok"] and "not installed" in r_nodm["error"], "B3b: open_devmgr fails cleanly when missing")
    w_nodm.clean()


for fn in (t_marker, t_rules, t_switchers, t_kb_plan, t_kb_apply, t_kb_system, t_look, t_extras, t_network, t_gpu,
           t_finish, t_speech_hotkeys, t_restore, t_gate, t_fence, t_cli, t_fast_path):
    t.section(fn)
world.clear_home_state()
t.eq(world.fingerprint(), BEFORE, "the real keyboard settings, Studio files and Welcome marker are unchanged")
sys.exit(t.finish())
