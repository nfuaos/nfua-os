#!/usr/bin/env python3
"""The classic Sound dialog (Control Panel > Sound, mmsys.cpl) for PipeWire / PulseAudio.

    nfua-sound                         open the dialog, or bring the open one to the front
    nfua-sound --tab playback|recording|sounds|communications
                                       open (or switch the open dialog to) that tab
    nfua-sound --device NAME           open the Properties of a device: its sink / source name,
                                       its title ("Speakers", "MON27Q") or part of its card name
    nfua-sound --play EVENT            play an enabled desktop event sound (non-blocking, silent
                                       if disabled, No Sounds, or no sink is available)
    nfua-sound --list                  print the devices as the dialog shows them (no window)
    nfua-sound --status [--json]       JSON: running or not, pid, tab, device counts, defaults,
                                       theme and sound settings (read-only, also when not running)
    nfua-sound --get KEY / --set KEY=VALUE
                                       theme, show_disabled, show_disconnected,
                                       enable_event_sounds, sound_scheme
    nfua-sound --quit                  close the open dialog

Not resident: the program lives while the window is open. Nothing changes the sound server
except a click of the user in the window (each change: ~/.config/nfua/sound/changes.log, with
the command that undoes it).
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
import sounds  # noqa: E402  (no Qt: scheme settings + fast --play)
from nfua_common import cli, config, instance, scale        # noqa: E402  (standard library only: no Qt here)

APP = wire.APP
SOCK = instance.socket_path(APP)
TABS = ("playback", "recording", "sounds", "communications")
ALIASES = {"mmsys.cpl": None, "sound": None, "sounds": "sounds", "playback": "playback", "recording": "recording",
           "communications": "communications"}
KEYS = sounds.KEYS


def cfg_file():
    return config.path(wire.CFG, "settings.json")


def old_socks():
    """Sockets of a dialog still running under an old name (started before the rename): asked
    when the new one has no listener, for one restart (none under a test's own $NFUA_SOUND_SERVER)."""
    if os.environ.get(instance.env_name(APP, "SERVER")):
        return []
    return [instance.socket_path(old) for old in wire.old_names()]


def ask(line, timeout):
    """The open dialog's reply (new socket first, then an old one), None when none is open."""
    reply = instance.ask(SOCK, line, timeout=timeout)
    for sock in ([] if reply is not None else old_socks()):
        reply = instance.ask(sock, line, timeout=timeout)
        if reply is not None:
            break
    return reply


def stopped_state():
    import pa
    from nfua_common import theme
    cfg = config.read(cfg_file())
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=cfg.get("theme", "follow")))
    try:
        s = pa.read()
        st.update(s.counts())
        st["default_playback"] = s.default["playback"]
        st["default_recording"] = s.default["recording"]
        st["server"] = s.server
    except Exception as e:                       # a status must answer, whatever the server says
        st["error"] = str(e)
    return st


def _write_stopped(values):
    """Persist --set changes while stopped and mirror event-sound settings to xfconf if real session."""
    patch = dict(values)
    if "sound_scheme" in patch and patch["sound_scheme"] not in ("none", "custom"):
        patch["sound_base"] = patch["sound_scheme"]
        patch["sound_overrides"] = {}
    config.merge_write(cfg_file(), patch)
    if "enable_event_sounds" in patch or "sound_scheme" in patch:
        sounds.sync_xfconf(
            enabled=patch.get("enable_event_sounds"),
            theme_name=patch.get("sound_scheme"),
        )


def list_devices():
    import pa
    try:
        s = pa.read()
    except pa.Missing as e:
        print(APP + ": %s" % e, file=sys.stderr)
        return 1
    print(s.server)
    for direction in ("playback", "recording"):
        print("  " + direction.capitalize())
        for d in s.devices[direction]:
            print("    %-24s %-40s %-15s %s" % (d.title, d.controller, d.status, d.name or d.key))
    return 0


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    wire.migrate()                               # once: the old settings folder copied to the new one
    if args[:1] == ["--play"]:
        rest = [a for a in args[1:] if a != "--wait"]
        if len(rest) != 1 or not rest[0].strip():
            print(APP + ": --play needs an event name", file=sys.stderr)
            return 2
        sounds.play_event(rest[0], blocking=("--wait" in args[1:]))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, cfg_file(),
                             write=lambda k, v: _write_stopped({k: v}),
                             write_many=_write_stopped,
                             stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        return list_devices()
    if args[:1] == ["--quit"]:
        ask("QUIT", 3)
        return 0
    tab = device = None
    if args[:1] == ["--tab"]:
        if len(args) != 2 or args[1].lower() not in TABS:
            print(APP + ": --tab needs one of %s" % ", ".join(TABS), file=sys.stderr)
            return 2
        tab = args[1].lower()
    elif args[:1] == ["--device"]:
        if len(args) < 2:
            print(APP + ": --device needs a device name", file=sys.stderr)
            return 2
        device = " ".join(args[1:])
    elif args and args[0].lower() in ALIASES:                # `nfua-sound mmsys.cpl` from the Run box
        tab = ALIASES[args[0].lower()]
    elif args:
        print(APP + ": unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    line = ("DEVICE\t" + device) if device else ("TAB\t" + tab) if tab else "SHOW"
    reply = ask(line, 5)
    if reply:
        if reply.startswith("ERR"):
            print(APP + ": %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print(APP + ": the open Sound dialog does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)                    # text 1:1 in device pixels; sizes scaled by the app
    sys.argv[0] = APP
    import app
    return app.main(tab=tab, device=device)


if __name__ == "__main__":
    sys.exit(main())
