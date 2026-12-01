#!/usr/bin/env python3
"""Welcome (NFUA OS): the first sign-in setup (keyboard, look, optional components).

    nfua-welcome                       open Welcome (also when it was done before)
    nfua-welcome --first-sign-in       what the autostart entry runs: exits at once when this user
                                       was welcomed already (the marker) or in the live USB session
                                       (boot=casper), else opens Welcome
    nfua-welcome --reset               forget that this user was welcomed (shows at the next sign-in)
    nfua-welcome --plan [CHOICE]       what Finish would do (JSON, nothing changed); CHOICE:
        --layouts us,ua [--variants ,] [--switch keep|none|grp:...] [--system-keyboard]
        --mode light|dark  --accent '#rrggbb'  --accent-surfaces yes|no
        --style classic|modern  --folder-icons classic|esports  --corner-radius 0|4|8|12
        --extras ID[,ID...]  --apps ID[,ID...]  --browser ID [--default-browser] [--pin-browser]
    nfua-welcome --finish [CHOICE] --yes   do it without the window (refused from an automation session)
    nfua-welcome --list --json         what the three steps would show now
    nfua-welcome --status | --quit | --version

Changes are refused from an automation session: the window then opens as a
preview, and --plan shows what would happen.
"""
import os
import sys


def fast_path():
    """--first-sign-in with the marker present: one stat, no library, no toolkit. The path rule is
    nfua_welcome.marker's (a test checks the two agree)."""
    home = os.environ.get("HOME") or os.path.expanduser("~")
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.exists(os.path.join(cfg, "nfua", "welcome", "done"))


if sys.argv[1:2] == ["--first-sign-in"] and fast_path():
    sys.exit(0)

import json   # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_welcome import wire   # noqa: E402,F401  (finds the library)
from nfua_welcome import APP, CFG_APP, VERSION   # noqa: E402
from nfua_common import cli, instance, paths   # noqa: E402

SOCK = instance.socket_path(APP)
KEYS = {}


def fail(text, rc=2):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            raise SystemExit(fail("%s needs a value" % name))
        return args[i + 1]
    return default


def dump(d):
    print(json.dumps(d, indent=1, default=str))


def choice_from(args):
    """The choice of the command line (a step with no option given counts as skipped)."""
    c = {}
    if "--layouts" in args:
        c["keyboard"] = {"layouts": opt(args, "--layouts").split(","),
                         "variants": (opt(args, "--variants") or "").split(","),
                         "switch": opt(args, "--switch", "keep"), "system": "--system-keyboard" in args}
    look = {}
    if "--preset" in args:
        look["preset"] = opt(args, "--preset")
    if "--mode" in args:
        look["mode"] = opt(args, "--mode")
    if "--accent" in args:
        look["accent"] = opt(args, "--accent")
    if "--accent-surfaces" in args:
        v = opt(args, "--accent-surfaces")
        if v not in ("yes", "no"):
            raise SystemExit(fail("--accent-surfaces yes|no"))
        look["accent_surfaces"] = v == "yes"
    if "--style" in args:
        look["style"] = opt(args, "--style")
    if "--wallpaper" in args:
        look["wallpaper"] = opt(args, "--wallpaper")
    if "--folder-icons" in args:
        look["folder_icons"] = opt(args, "--folder-icons")
    if "--corner-radius" in args:
        look["corner_radius"] = opt(args, "--corner-radius")
    if look:
        c["look"] = look
    if "--extras" in args:
        c["extras"] = opt(args, "--extras")
    if "--apps" in args:
        c["apps"] = opt(args, "--apps")
    if "--browser" in args or "--default-browser" in args or "--pin-browser" in args:
        bid = opt(args, "--browser")
        if not bid:
            raise SystemExit(fail("--default-browser / --pin-browser needs --browser ID"))
        c["browser"] = {
            "id": bid,
            "set_default": "--default-browser" in args,
            "pin": "--pin-browser" in args,
        }
    return c


def live_session():
    """True on the live USB session (`boot=casper`, nfua_common.session.is_live)."""
    try:
        from nfua_common import session
    except ImportError:                  # a library older than 0.2.42: no live image used it
        return False
    return session.is_live()


def stopped_state():
    from nfua_welcome import marker, safety
    return {"visible": False, "marker": marker.read(), "gate": safety.gate()}


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, os.path.join(paths.config_dir(CFG_APP), "settings.json"),
                             stopped=stopped_state, strict=True, running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--quit"]:
        r = instance.ask(SOCK, "QUIT")
        print("OK" if r else "not running")
        return 0
    from nfua_welcome import finish, gpu, keyboard, marker, network, restore, safety, starter, studio, extras
    if args[:1] == ["--reset"]:
        why = safety.gate()
        if why:
            dump({"done": False, "why": why})
            return 1
        dump({"done": True, "was_there": marker.reset(), "marker": marker.path()})
        return 0
    if args[:1] == ["--list"]:
        if "--json" not in args:
            return fail("--list needs --json (the only output form)")
        kb = keyboard.now()
        dump({"marker": marker.read(), "marker_path": marker.path(), "gate": safety.gate(),
              "network": network.now(), "keyboard": kb, "switch_keys": keyboard.SWITCH_KEYS,
              "look": studio.now(), "styles": studio.STYLES, "folder_styles": studio.FOLDER_STYLES,
              "corner_radii": studio.CORNER_RADII, "wallpapers": studio.wallpapers(),
              "accents": studio.ACCENTS, "extras": extras.now(), "starter": starter.now(),
              "restore": restore.now(), "gpu": gpu.nvidia_driver_status()})
        return 0
    if args[:1] in (["--plan"], ["--finish"]):
        try:
            c = choice_from(args[1:])
            finish.normal(c)
        except ValueError as e:
            return fail(str(e))
        if args[0] == "--plan":
            p = finish.plan(c)
            p["text"] = finish.text(p)
            dump(p)
            return 0
        if "--yes" not in args:
            return fail("--finish changes your settings: add --yes")
        try:
            dump(finish.run(c))
            return 0
        except safety.Refused as e:
            dump({"done": False, "why": str(e)})
            return 1
    first = args[:1] == ["--first-sign-in"]
    rest = args[1:] if first else args
    if rest:
        return fail("unknown arguments: %s (see --help)" % " ".join(rest))
    if first:
        if safety.gate():
            print("%s: started from an automation session: no first sign-in setup here." % APP)
            return 0
        if live_session():
            print("%s: the live session: no first sign-in setup here (it shows after the installation)." % APP)
            return 0
        if not os.environ.get("DISPLAY"):
            return fail("no screen", 1)
    reply = instance.ask(SOCK, "SHOW")
    if reply:
        return 0
    if reply == "":
        return fail("the running copy does not answer", 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    from nfua_welcome.ui import app
    return app.main(first_sign_in=first)


if __name__ == "__main__":
    sys.exit(main())
