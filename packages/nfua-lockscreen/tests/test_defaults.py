#!/usr/bin/env python3
"""The distro's lock picture (NFUA OS M3 W-DEFAULTS), no screen, own config files only:

- the package's copy (code under /usr/lib/nfua; played here by setting settings.ROOT) with the
  distro picture installed (a stand-in file): an account with no "background" of its own locks over
  /usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg; `--get background` / `--get picture` /
  `--status` say so; `--set background blue` is written and wins; the account's own keys win;
- the distro picture not installed: the built-in blue, exactly KEYS' defaults (today's look), and
  the drawing code's picture_for() also gives the built-in blue when the file goes away later;
- this PC (a local checkout): distro_defaults() is {} for this very copy, so its settings
  are KEYS' defaults merged with its own config.json (read through a copy; there may be none), the
  same as before; KEYS' defaults are the stored ones of e5a505f (no git at run time).
"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "ui"))
for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER"):
    os.environ.pop(k, None)
W = tempfile.mkdtemp(prefix="nfua-lockscreen-defaults-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(W, "xdg_cfg")
os.environ["NFUA_LOCKSCREEN_CONFIG"] = os.path.join(W, "cfg", "config.json")
import lockscreen  # noqa: E402,F401  (first: finds the library)
from lockscreen import settings as S  # noqa: E402
from nfua_common import cli  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-lockscreen distro picture")
PKG = "/usr/lib/nfua/nfua-lockscreen"
PIC = os.path.join(W, "nfua-crimson-chevron-4k.jpg")
with open(PIC, "wb") as f:
    f.write(b"\xff\xd8\xff\xd9")
# KEYS' defaults at e5a505f (the commit before this change)
BASE_DEFAULTS = {"background": "blue", "picture": "", "slideshow_folder": "", "slideshow_minutes": 30,
                 "signin_picture": True, "clock_24h": True, "show_date": True, "user_picture": "~/.face",
                 "smooth_text": True, "show_network": True, "show_power": True, "show_switch_user": True,
                 "idle_minutes": 10, "signin_idle_seconds": 60}


def user(data):
    p = os.environ["NFUA_LOCKSCREEN_CONFIG"]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if data is None:
        if os.path.exists(p):
            os.remove(p)
    else:
        with open(p, "w") as f:
            json.dump(data, f)


try:
    t.eq(S.DISTRO_PICTURE, "/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg",
         "the distro picture is nfua-backgrounds' crimson chevron")
    t.eq(S.DEFAULTS, BASE_DEFAULTS, "KEYS' defaults are the ones of e5a505f (built-in blue)")
    t.eq(S.distro_defaults(PKG, PIC), {"background": "picture", "picture": PIC},
         "the package's copy with the picture installed: background = that picture")
    t.eq(S.distro_defaults(PKG, os.path.join(W, "absent.jpg")), {},
         "the package's copy without the picture: nothing (the built-in blue)")
    t.eq(S.distro_defaults(os.path.join(os.path.expanduser("~"), "src", "nfua-lockscreen"), PIC), {},
         "a local checkout: nothing, also with the picture installed")
    t.eq(S.distro_defaults(), {}, "this very copy (%s) is a checkout: nothing" % S.ROOT)

    saved = S.ROOT, S.DISTRO_PICTURE
    S.ROOT, S.DISTRO_PICTURE = PKG, PIC
    try:
        user(None)
        eff = S.load()
        t.ok(eff["background"] == "picture" and eff["picture"] == PIC, "packaged, fresh account: locks over the picture",
             eff)
        t.eq({k: v for k, v in eff.items() if k not in ("background", "picture")},
             {k: v for k, v in BASE_DEFAULTS.items() if k not in ("background", "picture")},
             "... every other key at its default")
        user({"background": "blue"})
        t.eq(S.load()["background"], "blue", "the account's own background = blue wins")
        user({"background": "wallpaper"})
        t.eq(S.load()["background"], "wallpaper", "the account's own background = wallpaper wins")
        user({"picture": os.path.join(W, "own.png")})
        t.eq((S.load()["background"], S.load()["picture"]), ("picture", os.path.join(W, "own.png")),
             "an own picture without a background key: that picture")
        user(None)
        import lockui                         # the drawing code (the picture it shows; no window built)
        t.eq(lockui.picture_for(S.load()), PIC, "the drawing code shows the distro picture")
        os.rename(PIC, PIC + ".away")
        t.eq(lockui.picture_for({"background": "picture", "picture": PIC, "slideshow_folder": ""}), None,
             "the picture removed later: the drawing code falls back to the built-in blue")
        t.eq(S.load()["background"], "blue", "... and the settings say blue again")
        os.rename(PIC + ".away", PIC)
    finally:
        S.ROOT, S.DISTRO_PICTURE = saved

    # the command line of the package's copy (played by a runner that sets ROOT before main runs)
    runner = os.path.join(W, "runner.py")
    with open(runner, "w") as f:
        f.write("import sys\nsys.path.insert(0, %r)\nimport lockscreen\nfrom lockscreen import settings as S\n"
                "S.ROOT, S.DISTRO_PICTURE = %r, %r\nfrom lockscreen import main\nsys.exit(main.main(sys.argv[1:]))\n"
                % (ROOT, PKG, PIC))
    th = os.path.join(W, "home")
    env = dict(os.environ, NFUA_LOCKSCREEN_CONFIG=os.environ["NFUA_LOCKSCREEN_CONFIG"], HOME=th,
               XDG_CONFIG_HOME=th + "/.config", XDG_STATE_HOME=th + "/.local/state", XDG_CACHE_HOME=th + "/.cache",
               XDG_DATA_HOME=th + "/.local/share", XDG_RUNTIME_DIR=os.path.join(W, "run"))
    os.makedirs(env["HOME"])
    os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700)

    def cmd(*a):
        return subprocess.run([sys.executable, runner] + list(a), capture_output=True, text=True, env=env, timeout=60)

    user(None)
    r = cmd("--get", "background")
    t.ok(r.returncode == 0 and json.loads(r.stdout or "null") == "picture", "packaged --get background: picture",
         (r.returncode, r.stdout, r.stderr[-300:]))
    r = cmd("--get", "picture")
    t.ok(r.returncode == 0 and json.loads(r.stdout or "null") == PIC, "packaged --get picture: the distro picture",
         (r.stdout, r.stderr[-300:]))
    r = cmd("--status")
    try:
        st = json.loads(r.stdout)
    except ValueError:
        st = {}
    t.eq((st.get("settings") or {}).get("background"), "picture", "packaged --status settings: picture",
         r.stderr[-300:])
    r = cmd("--set", "background", "blue")
    t.ok(r.returncode == 0 and json.load(open(env["NFUA_LOCKSCREEN_CONFIG"])).get("background") == "blue",
         "packaged --set background blue: written to the account's file", (r.returncode, r.stderr[-300:]))
    r = cmd("--get", "background")
    t.eq(json.loads(r.stdout or "null"), "blue", "... and it wins over the distro picture")
    r = cmd("--set", "show_date=false", "clock_24h=false")
    t.ok(r.returncode == 0 and json.load(open(env["NFUA_LOCKSCREEN_CONFIG"])).get("show_date") is False,
         "packaged --set K1=V1 K2=V2: written", (r.returncode, r.stderr[-300:]))

    # this PC: its own copy, its own config.json (read through a copy)
    real = None
    home = pwd.getpwuid(os.getuid()).pw_dir
    for name in ("nfua/lockscreen", "win10lockscreen"):
        p = os.path.join(home, ".config", name, "config.json")
        if os.path.isfile(p):
            real = p
            break
    data = {}
    if real:
        with open(real, "rb") as f:
            raw = f.read()
        with open(os.environ["NFUA_LOCKSCREEN_CONFIG"], "wb") as f:
            f.write(raw)
        data = json.loads(raw)
    else:
        user(None)
    t.eq(S.load(), cli.effective(S.KEYS, data if isinstance(data, dict) else {}),
         "this PC: its settings are KEYS' defaults + its own file, as before (%s)" % (real or "no config.json"))
    if real:
        with open(real, "rb") as f:
            t.ok(f.read() == raw, "this PC's own config.json was not changed by the test")

    # AUD-12: idle_minutes defaults to 10 (or power's display_off), 0 in live session, honors explicit 0
    user(None)
    t.eq(S.load()["idle_minutes"], 10, "AUD-12: unset idle_minutes defaults to 10")
    pdir = os.path.dirname(S.power_config_path())
    os.makedirs(pdir, exist_ok=True)
    with open(S.power_config_path(), "w") as f:
        json.dump({"display_off": 15}, f)
    t.eq(S.load()["idle_minutes"], 15, "AUD-12: unset idle_minutes follows power display_off=15")
    user({"idle_minutes": 0})
    t.eq(S.load()["idle_minutes"], 0, "AUD-12: explicit idle_minutes=0 overrides default/power")
    user(None)
    with open(S.power_config_path(), "w") as f:
        json.dump({"display_off": 0}, f)
    t.eq(S.load()["idle_minutes"], 0, "AUD-12: power display_off=0 yields idle_minutes=0")
    sysroot = os.path.join(W, "sysroot")
    os.makedirs(os.path.join(sysroot, "proc"), exist_ok=True)
    with open(os.path.join(sysroot, "proc", "cmdline"), "w") as f:
        f.write("boot=casper quiet\n")
    with open(S.power_config_path(), "w") as f:
        json.dump({"display_off": 15}, f)
    old_sr = os.environ.get("NFUA_SYSROOT")
    os.environ["NFUA_SYSROOT"] = sysroot
    try:
        t.eq(S.load()["idle_minutes"], 0, "AUD-12: live session keeps idle_minutes=0 when unset")
    finally:
        if old_sr is None:
            os.environ.pop("NFUA_SYSROOT", None)
        else:
            os.environ["NFUA_SYSROOT"] = old_sr

    # Hardware P2-5: dynamic XKB layout names & labels from evdev.xml (cached + fallback)
    evdev_xml = os.path.join(W, "evdev.xml")
    with open(evdev_xml, "w") as f:
        f.write("""<xkbConfigRegistry>
  <layoutList>
    <layout><configItem><name>us</name><shortDescription>en</shortDescription><description>English (US)</description></configItem></layout>
    <layout><configItem><name>es</name><shortDescription>es</shortDescription><description>Spanish</description></configItem></layout>
    <layout><configItem><name>jp</name><shortDescription>ja</shortDescription><description>Japanese</description></configItem></layout>
  </layoutList>
</xkbConfigRegistry>""")
    S._CATALOG_CACHE.clear()
    t.eq(S.layout_name("es", evdev_xml), "Spanish", "P2-5: evdev.xml layout name parsed dynamically")
    t.eq(S.layout_name("jp", evdev_xml), "Japanese", "P2-5: another non-hardcoded layout parsed")
    t.eq(S.layout_label("es", evdev_xml), "ES", "P2-5: evdev.xml shortDescription used for badge")
    t.eq(S.layout_label("us", evdev_xml), "ENG", "P2-5: legacy override badge ENG preserved for us")
    os.remove(evdev_xml)
    t.eq(S.layout_name("es", evdev_xml), "Spanish", "P2-5: layout catalog is cached across calls")
    S._CATALOG_CACHE.clear()
    missing_xml = os.path.join(W, "missing-evdev.xml")
    t.eq(S.layout_name("ua", missing_xml), "Ukrainian", "P2-5: fallback names used when evdev.xml is absent")
    t.eq(S.layout_label("ua", missing_xml), "УКР", "P2-5: fallback label УКР preserved when evdev.xml absent")
finally:
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
