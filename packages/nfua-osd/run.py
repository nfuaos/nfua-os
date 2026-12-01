#!/usr/bin/env python3
"""Volume / brightness indicator (OSD).

    nfua-osd volume up|down|mute   change the default sink's volume (classic steps: to the next
                                   multiple of `step`, 0..100; up unmutes) and show the panel
    nfua-osd brightness N|up|down [--device ID] [--no-show]
                                   set the screen brightness (0..100 or one `brightness_step`)
                                   and show the panel. Without --device it acts on the
                                   `brightness_device` setting, by default the laptop panel
                                   (/sys/class/backlight, written through logind: no root).
                                   With no laptop panel (a desktop) `brightness N` only shows N,
                                   as before: the DDC/CI monitor is brightness-toggle's; up /
                                   down then refuse (exit 1). --device ddc:BUS sets an external
                                   monitor over DDC/CI. --no-show: set only (sliders).
    nfua-osd screen-off [--dry-run]
                                   turn the screens off: the `screen_off_command` setting when
                                   set (a per-user override), else DPMS force off (`xset dpms
                                   force off`, after 0.5 s so the key's release does not wake
                                   it). --dry-run prints the command only. Refused (exit 1)
                                   from an automation session. Exit 0 done / 1 failed / 2 usage
    nfua-osd nightlight on|off|toggle | status [--json] | --daemon | --quit | --restore
                                   night light (warmer colour through XRandR gamma ramps):
                                   on / off now (holds until the schedule's next change), the
                                   state, the resident process `nfua-nightlight` (on / off /
                                   toggle start it when needed), --restore writes back the
                                   ramps a killed copy left. Settings: nightlight_* keys
    nfua-osd airplane key | toggle | on | off | status [--json]
                                   airplane mode (nfua_common.airplane: every radio, saved and
                                   put back as it was) and the panel "Airplane mode on / off".
                                   `key` is what XF86RFKill runs: when the kernel's rfkill input
                                   handler already toggled the radios (it does on this distro's
                                   kernels) it only shows the state, else it toggles; the
                                   `airplane_key` setting (auto | toggle | show) overrides that.
                                   No radios at all (a desktop): says so, changes nothing, exit 1
    nfua-osd media prev|play|next|stop|pause
                                   the media keys: Previous / PlayPause / Next / Stop / Pause to
                                   the playing (else paused, else any) MPRIS player, then the
                                   wide volume panel with the track. No player: exit 1
    nfua-osd touchpad toggle | on | off | status [--json]
                                   every touchpad on / off through xinput ("Device Enabled", also
                                   a switched-off one is found) + the saved xfconf pointers copy,
                                   and the panel "Touchpad on / off". No touchpad (a desktop):
                                   says so, changes nothing, exit 1
    nfua-osd --get-brightness [--json] [--ddc]
                                   the brightness devices, best first: laptop panels, and with
                                   --ddc the DDC/CI monitors (slow, ~1 s); `default` = what
                                   plain `brightness` changes (null: none)
    nfua-osd text TEXT [--sub TEXT] [--icon NAME] [--ms N]
                                   a message panel (top-left like the others): title TEXT, an
                                   optional smaller second line, an icon-theme name or an
                                   absolute PNG path, N ms on screen (default: the timeout);
                                   replaces whatever shows; exit 0 shown, 1 not shown
                                   (panel off or cannot start), 2 usage
    nfua-osd --status              JSON: running, shown or not, what it shows, every setting
    nfua-osd --get KEY | --set KEY=VALUE [KEY=VALUE ...] | --keys (the keys as a table)
    nfua-osd --daemon              start the resident panel without showing it (autostart)
    nfua-osd --quit | --restart    end it / start a clean copy as the user unit nfua-osd

The volume is changed by this process itself (no Qt is loaded on that path: about 40 ms per
key), under a lock so repeated keys never lose a step; then the request goes to the resident
panel over its socket. The first press of a session starts the panel (about 0.4 s to the
first picture); it stays resident with no timer, thread or child process while hidden.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import wire                                            # library path first
from nfua_common import automation, cli, instance, theme           # noqa: E402

APP = wire.APP
TEXT_USAGE = "usage: nfua-osd text TEXT [--sub TEXT] [--icon NAME|/path.png] [--ms N (200..60000)]"
USAGE = "usage: nfua-osd volume up|down|mute | brightness N|up|down [--device ID] [--no-show] | airplane key|toggle|on|off|status [--json] | media prev|play|next|stop|pause | touchpad toggle|on|off|status [--json] | --get-brightness [--json] [--ddc] | screen-off [--dry-run] | nightlight on|off|toggle|status [--json]|--daemon|--quit|--restore | text TEXT [--sub T] [--icon I] [--ms N] | --status | --get K | --set K=V | --keys | --daemon | --quit | --restart"


def stopped():
    return {"visible": False, "config_file": wire.config_file(), **theme.status_fields("shell")}


def start_daemon(first):
    """Start the panel detached (setsid) with the session's own environment, showing `first`."""
    from nfua_common import restart
    argv = [sys.executable, os.path.realpath(__file__), "--daemon"]
    if first:
        argv += ["--show", first]
    restart.start_detached(argv, restart.clean_env(os.environ))


def request(line):
    """'SHOW volume L M' / 'SHOW brightness N' / 'TEXT {json}' as sent to the panel."""
    return line if line.startswith("TEXT ") else "SHOW " + line


def show(line):
    """Hand 'volume L M' / 'brightness N' / 'TEXT {json}' to the panel; start it when nobody
    listens."""
    r = instance.ask(wire.SOCK, request(line), timeout=2.5)
    if r is None:
        if instance.lock_pid(APP):              # a copy is starting: it takes the line soon
            r = instance.hand_over(wire.SOCK, request(line), wait=5)
            if r:
                return 0 if r.startswith("OK") else 1
        try:
            start_daemon(line)
        except Exception as e:
            print("nfua-osd: cannot start the panel: %s" % e, file=sys.stderr)
            return 1
        return 0
    if r == "OFF":
        return 1
    if r == "":
        print(instance.hung_text(APP), file=sys.stderr)
        return 1
    if not r.startswith("OK"):
        print("nfua-osd: %s" % r, file=sys.stderr)
        return 1
    return 0


def volume(action):
    if action not in ("up", "down", "mute"):
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    r = instance.ask(wire.SOCK, "KEY " + action, timeout=2.5)
    if r is not None:
        if r.startswith(("OK", "OFF")):
            return 0
    import audio
    s = wire.settings()
    r = audio.key(action, s["step"])
    if r is None:
        # no sound server, no output device, headphones unplugged with nothing else: say so
        print("nfua-osd: no audio output device (wpctl / pactl gave no default sink)",
              file=sys.stderr)
        if s["enabled"]:
            import json
            show("TEXT " + json.dumps({"title": "No audio output device", "sub": "",
                                       "icon": "audio-volume-muted", "ms": None}))
        return cli.REFUSED
    if not s["enabled"]:
        return 0
    return show("volume %d %d" % (r[0], 1 if r[1] else 0))


def brightness(args):
    """brightness N|up|down [--device ID] [--no-show]."""
    value, dev_id, quiet, i = None, None, False, 0
    while i < len(args):
        a = args[i]
        if a == "--device" and i + 1 < len(args):
            dev_id, i = args[i + 1], i + 2
        elif a == "--no-show":
            quiet, i = True, i + 1
        elif value is None and not a.startswith("--"):
            value, i = a, i + 1
        else:
            print(USAGE, file=sys.stderr)
            return cli.USAGE
    step = value in ("up", "down")
    if not step:
        try:
            n = int(value)
        except (TypeError, ValueError):
            n = -1
        if not 0 <= n <= 100:
            print("nfua-osd: brightness wants a number 0..100, up or down", file=sys.stderr)
            return cli.USAGE
    s = wire.settings()
    import backlight
    pref = dev_id or s["brightness_device"]
    if pref != "auto":
        dev = backlight.find(pref)
        if dev is None and dev_id:
            print("nfua-osd: no brightness device %s" % dev_id, file=sys.stderr)
            return cli.REFUSED
    else:
        dev = None
    if dev is None:
        dev = backlight.choose(backlight.panels())
    if dev is None:
        if step:
            print("nfua-osd: no laptop panel here (DDC/CI monitors: --device ddc:BUS)",
                  file=sys.stderr)
            return cli.REFUSED
        # a desktop: show only, exactly as before (brightness-toggle set the monitor itself)
        if quiet or not s["enabled"]:
            return 0
        return show("brightness %d" % n)
    if step:
        import audio
        n = audio.next_level(dev["level"], s["brightness_step"], value == "up")
        n = max(0, min(100, n))
    if dev["kind"] == "internal":
        n = max(backlight.MIN_PERCENT, n)       # a laptop panel stays readable (5 %); DDC/CI monitors as asked
    if n != dev["level"] or not step:
        ok, detail = backlight.set_level(dev, n)
        if not ok:
            print("nfua-osd: %s" % detail, file=sys.stderr)
            return cli.REFUSED
    if quiet or not s["enabled"]:
        return 0
    return show("brightness %d" % n)


def screen_off(args):
    if any(a != "--dry-run" for a in args):
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    import shlex
    import subprocess
    import time
    from nfua_common import restart
    own = wire.settings()["screen_off_command"].strip()
    try:
        argv = shlex.split(own) if own else [os.environ.get("NFUA_OSD_XSET") or "xset",
                                              "dpms", "force", "off"]
    except ValueError as e:
        print("nfua-osd: screen_off_command: %s" % e, file=sys.stderr)
        return cli.REFUSED
    if "--dry-run" in args:
        print(shlex.join(argv))
        return 0
    if automation.in_environ(os.environ) and not os.environ.get("NFUA_OSD_XSET"):
        print("nfua-osd: screen-off refused from an %s (--dry-run shows the command)" % automation.label(),
              file=sys.stderr)
        return cli.REFUSED
    if own:                                   # the override runs on its own (it may block)
        try:
            restart.start_detached(argv, restart.clean_env(os.environ))
        except Exception as e:
            print("nfua-osd: cannot start %s: %s" % (argv[0], e), file=sys.stderr)
            return cli.REFUSED
        return 0
    time.sleep(float(os.environ.get("NFUA_OSD_SCREEN_OFF_DELAY", "0.5")))
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        print("nfua-osd: %s: %s" % (argv[0], e), file=sys.stderr)
        return cli.REFUSED
    if r.returncode != 0:
        print("nfua-osd: %s failed: %s" % (argv[0], (r.stderr or "").strip()), file=sys.stderr)
        return cli.REFUSED
    return 0


def nightlight(args):
    import json
    import nightlight as nl
    from nfua_common import restart
    sub = args[0] if args else ""
    if sub not in ("on", "off", "toggle", "status", "--daemon", "--quit", "--restore") or \
            (sub != "status" and len(args) > 1) or args[1:] not in ([], ["--json"]):
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    disp = nl.display_id()
    real_screen = not disp.isdigit() or int(disp) < 100
    if sub in ("on", "off", "toggle", "--daemon", "--restore") and real_screen and \
            automation.in_environ(os.environ):
        print("nfua-osd: night light changes are refused from an %s on a real "
              "screen (tests use :100 and up)" % automation.label(), file=sys.stderr)
        return cli.REFUSED
    if sub == "--daemon":
        return nl.run_daemon()
    if sub == "--quit":
        r = nl.ask("QUIT", timeout=5)
        print("nfua-osd: night light %s" % ("stopped, ramps restored" if r else "not running"))
        return 0
    if sub == "--restore":
        try:
            print("nfua-osd: night light: %s" % nl.restore_now())
        except OSError as e:
            print("nfua-osd: %s" % e, file=sys.stderr)
            return cli.REFUSED
        return 0
    s = wire.settings()
    if sub == "status":
        r = nl.ask("STATUS")
        try:
            st = json.loads(r) if r else None
        except ValueError:
            st = None
        if st is None:
            on, why, nxt = nl.wanted(s)
            st = {"running": False, "on": on, "why": why, "level": None,
                  "strength": s["nightlight_strength"], "schedule": s["nightlight_schedule"],
                  "next_change": nxt.isoformat(timespec="minutes") if nxt else None}
        if "--json" in args:
            print(json.dumps(st))
        else:
            print("night light %s (%s)%s" % ("on" if st["on"] else "off", st["why"],
                  ", next change %s" % st["next_change"] if st.get("next_change") else ""))
        return 0
    if sub == "toggle":
        on = not nl.wanted(s)[0]
    else:
        on = sub == "on"
    nl.write_state(on, s)
    if nl.ask("WAKE") is None:
        try:
            restart.start_detached([sys.executable, os.path.realpath(__file__), "nightlight",
                                    "--daemon"], restart.clean_env(os.environ))
        except Exception as e:
            print("nfua-osd: cannot start the night light: %s" % e, file=sys.stderr)
            return cli.REFUSED
    print("nfua-osd: night light %s" % ("on" if on else "off"))
    return 0


def get_brightness(args):
    if any(a not in ("--json", "--ddc") for a in args):
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    import backlight
    devs = backlight.devices(ddc="--ddc" in args)
    pref = wire.settings()["brightness_device"]
    dflt = None
    if pref != "auto" and not any(d["id"] == pref for d in devs):
        dflt = backlight.find(pref)               # e.g. ddc:5 without --ddc
    dflt = dflt or backlight.choose(devs, pref)
    data = {"devices": [backlight.public(d) for d in devs],
            "default": dflt["id"] if dflt else None, "level": dflt["level"] if dflt else None,
            "preferred": pref}
    if "--json" in args:
        import json
        print(json.dumps(data))
    else:
        for d in devs:
            print("%s%s\t%s\t%s\t%d%%" % ("*" if dflt and d["id"] == dflt["id"] else " ",
                                          d["id"], d["kind"], d["type"], d["level"]))
        if not devs:
            print("no brightness device")
    return 0


def text(args):
    if args[:1] in (["-h"], ["--help"]):
        print(TEXT_USAGE)
        return 0
    title, opts, i = None, {"sub": "", "icon": "", "ms": None}, 0
    while i < len(args):
        a = args[i]
        if a in ("--sub", "--icon", "--ms"):
            if i + 1 >= len(args):
                print(TEXT_USAGE, file=sys.stderr)
                return cli.USAGE
            opts[a[2:]] = args[i + 1]
            i += 2
        elif title is None and not a.startswith("--"):
            title = a
            i += 1
        else:
            print(TEXT_USAGE, file=sys.stderr)
            return cli.USAGE
    if not title or not title.strip():
        print(TEXT_USAGE, file=sys.stderr)
        return cli.USAGE
    if opts["ms"] is not None:
        try:
            opts["ms"] = int(opts["ms"])
        except ValueError:
            opts["ms"] = -1
        if not 200 <= opts["ms"] <= 60000:
            print("nfua-osd: --ms wants 200..60000", file=sys.stderr)
            return cli.USAGE
    one = lambda v: " ".join(str(v).split())       # one line each
    if not wire.settings()["enabled"]:
        return 1
    import json
    return show("TEXT " + json.dumps({"title": one(title), "sub": one(opts["sub"]),
                                      "icon": opts["icon"].strip(), "ms": opts["ms"]}))


def _guarded(what):
    """An automation session never switches the real radios, touchpad or player: only inside a test
    harness (stand-ins). Returns an exit code to give up with, else None."""
    from nfua_common import paths
    if automation.in_environ(os.environ) and not paths.in_test():
        print("nfua-osd: %s refused from an %s (status is read-only and allowed)"
              % (what, automation.label()), file=sys.stderr)
        return cli.REFUSED
    return None


def show_state(title, slot):
    """The text panel with an OSD slot glyph: 'Airplane mode on', 'Touchpad off' ..."""
    if not wire.settings()["enabled"]:
        return 0
    import json
    return show("TEXT " + json.dumps({"title": title, "sub": "", "icon": "slot:" + slot, "ms": None}))


def airplane(args):
    import json
    import radios
    sub = args[0] if args else ""
    if sub not in ("key", "toggle", "on", "off", "status") or \
            args[1:] not in ([], ["--json"]) or (args[1:] and sub != "status"):
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    s = wire.settings()
    if sub == "status":
        st = radios.state()
        data = {"on": st, "radios": radios.radios(), "kernel_handles_key": radios.kernel_handles(),
                "key_does": radios.decide(s["airplane_key"]) if st is not None else "nothing",
                "airplane_key": s["airplane_key"]}
        if "--json" in args:
            print(json.dumps(data))
        else:
            print("airplane mode %s; the key %s" % (
                "unavailable (no radios)" if st is None else ("on" if st else "off"),
                {"show": "is handled by the kernel (shown only)", "toggle": "toggles here",
                 "nothing": "does nothing"}[data["key_does"]]))
        return 0
    before = radios.state()
    if before is None:
        print("nfua-osd: no radios here (no Wi-Fi, Bluetooth or mobile broadband device): "
              "airplane mode changes nothing", file=sys.stderr)
        return cli.REFUSED
    how = radios.decide(s["airplane_key"]) if sub == "key" else "toggle"
    if how == "show":                         # the kernel toggled the radios itself
        now = radios.settle(before)
        show_state("Airplane mode %s" % ("on" if now else "off"),
                   "osd.airplane-%s" % ("on" if now else "off"))
        return 0
    stop = _guarded("airplane mode")
    if stop is not None:
        return stop
    want = (not before) if sub in ("key", "toggle") else sub == "on"
    try:
        r = radios.set_mode(want)
    except Exception as e:                    # NetworkManager's client raised
        print("nfua-osd: airplane mode: %s" % e, file=sys.stderr)
        r = {"on": radios.state()}
    now = r.get("on")
    if now is None:
        now = radios.state()
    show_state("Airplane mode %s" % ("on" if now else "off"), "osd.airplane-%s" % ("on" if now else "off"))
    if bool(now) != want:
        print("nfua-osd: airplane mode is still %s (a radio refused: hardware switch?)" %
              ("on" if now else "off"), file=sys.stderr)
        return cli.REFUSED
    return 0


MEDIA = {"prev": "Previous", "play": "PlayPause", "next": "Next", "stop": "Stop", "pause": "Pause"}


def media_key(args):
    if len(args) != 1 or args[0] not in MEDIA:
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    import media
    stop = None if media.STUB else _guarded("media keys")   # the stub file never reaches a player
    if stop is not None:
        return stop
    p = media.target()
    if p is None:
        print("nfua-osd: no media player (MPRIS) on the session bus", file=sys.stderr)
        return cli.REFUSED
    what = MEDIA[args[0]]
    if not media.command(p["bus"], what):
        print("nfua-osd: %s refused %s" % (p.get("name") or p["bus"], what), file=sys.stderr)
        return cli.REFUSED
    s = wire.settings()
    if not s["enabled"] or not s["show_media"]:
        return 0
    if what == "Stop":                        # a stopped player has no track to show any more
        import json
        return show("TEXT " + json.dumps({"title": "Stopped", "sub": " ".join(
            ("%s - %s" % (p.get("title") or "", p.get("name") or "")).strip(" -").split()),
            "icon": "", "ms": None}))
    import audio
    v = audio.read()
    level, muted = v if v else (0, False)
    return show("media %d %d" % (level, 1 if muted else 0))


def touchpad_cmd(args):
    import json
    import touchpad
    sub = args[0] if args else ""
    if sub not in ("toggle", "on", "off", "status") or \
            args[1:] not in ([], ["--json"]) or (args[1:] and sub != "status"):
        print(USAGE, file=sys.stderr)
        return cli.USAGE
    try:
        pads = touchpad.touchpads()
    except touchpad.Error as e:
        print("nfua-osd: %s" % e, file=sys.stderr)
        return cli.REFUSED
    if sub == "status":
        data = {"touchpads": pads, "on": (all(d["enabled"] for d in pads) if pads else None)}
        if "--json" in args:
            print(json.dumps(data))
        else:
            print("no touchpad" if not pads else "\n".join(
                "%s\t%s\t%s" % (d["id"], "on" if d["enabled"] else "off", d["name"]) for d in pads))
        return 0
    if not pads:
        print("nfua-osd: no touchpad", file=sys.stderr)
        return cli.REFUSED
    stop = _guarded("touchpad on / off")
    if stop is not None:
        return stop
    want = (not all(d["enabled"] for d in pads)) if sub == "toggle" else sub == "on"
    ok, detail, after = touchpad.set_enabled(want)
    now = all(d["enabled"] for d in after) if after else want
    show_state("Touchpad %s" % ("on" if now else "off"), "osd.touchpad-%s" % ("on" if now else "off"))
    if not ok:
        print("nfua-osd: touchpad: %s" % detail, file=sys.stderr)
        return cli.REFUSED
    return 0


def restart_daemon():
    from nfua_common import restart
    ok, detail = restart.restart([sys.executable, os.path.realpath(__file__), "--daemon"], APP,
                                 quit=lambda: (wire.quit_old(), instance.ask(wire.SOCK, "QUIT"))[1],
                                 alive=lambda: instance.ask(wire.SOCK, instance.PING) is not None
                                 or bool(wire.OLD_SOCK and instance.ask(wire.OLD_SOCK, instance.PING) is not None),
                                 ready=lambda: instance.ask(wire.SOCK, instance.PING) is not None,
                                 restart_on_failure=True,
                                 description="Volume / brightness indicator")
    print("nfua-osd: %s: %s" % ("restarted" if ok else "restart failed", detail),
          file=sys.stdout if ok else sys.stderr)
    return cli.OK if ok else cli.REFUSED


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if args else cli.USAGE
    if args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, wire.KEYS, wire.SOCK, wire.config_file(), stopped=stopped,
                             running=lambda: instance.lock_pid(APP), strict=True)
    if args[0] == "--keys":
        print(cli.markdown_table(wire.KEYS))
        return 0
    if args[0] == "volume" and len(args) == 2:
        return volume(args[1])
    if args[0] == "brightness" and len(args) >= 2:
        return brightness(args[1:])
    if args[0] == "nightlight":
        return nightlight(args[1:])
    if args[0] == "airplane":
        return airplane(args[1:])
    if args[0] == "media":
        return media_key(args[1:])
    if args[0] == "touchpad":
        return touchpad_cmd(args[1:])
    if args[0] == "screen-off":
        return screen_off(args[1:])
    if args[0] == "--get-brightness":
        return get_brightness(args[1:])
    if args[0] == "text":
        return text(args[1:])
    if args[0] == "--quit":
        r = instance.ask(wire.SOCK, "QUIT", timeout=3)
        old = wire.quit_old()                   # a panel of the old build (until its restart)
        print("nfua-osd: %s" % ("stopped" if r or old else "not running"))
        return 0
    if args[0] == "--restart":
        return restart_daemon()
    if args[0] == "--daemon":
        first = None
        if args[1:2] == ["--show"] and len(args) >= 3:
            first = " ".join(args[2:])
        elif len(args) > 1:
            print(USAGE, file=sys.stderr)
            return cli.USAGE
        if instance.ask(wire.SOCK, instance.PING, timeout=1) is not None:
            if first:
                instance.ask(wire.SOCK, request(first))
            return 0
        import osd
        return osd.main(first)
    print(USAGE, file=sys.stderr)
    return cli.USAGE


if __name__ == "__main__":
    sys.exit(main())
