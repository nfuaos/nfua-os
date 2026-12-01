#!/usr/bin/env python3
"""NFUA Overlay: instant replay, recording, screenshots and FPS / GPU numbers over games.

    nfua-overlay                      open the overlay panel
    nfua-overlay --settings [PAGE]    open the settings window (PAGE: start replay recording capture sound
                                      hotkeys fps storage)
    nfua-overlay --benchmarks         open the benchmark results (runs, charts, live frame cap / V-Sync)
    nfua-overlay --bench start|stop|toggle
                                      a benchmark run (MangoHud logs in a game started with the launch option)
    nfua-overlay --bench-live CAP [game|off|on]
                                      frame cap (0 = none) and V-Sync for the next frames / runs
    nfua-overlay --results            every saved benchmark run as JSON (read only)
    nfua-overlay --hotkeys            the hotkeys in force as JSON (read only; for the Key Binder)
    nfua-overlay --launch-option      the game's launch option (Game Mode's line; read only)
    nfua-overlay --key-helper [--restart]
                                      the resident helper: hotkeys over games, status dot, toasts;
                                      runs as the user unit nfua-overlay-keys ("Overlay hotkeys"),
                                      --restart replaces a running one
                                      (a bare `--keys` still starts it: older sign-in steps;
                                      `--keys --json` is the library's settings key table)
    nfua-overlay --hotkey ACTION      what a hotkey does (panel save_replay replay record mic screenshot
                                      open_last fps bench)
    nfua-overlay --replay on|off|toggle
                                      instant replay (the last minutes kept in memory)
    nfua-overlay --save-replay [SECONDS] [--wait]
                                      save the replay (all of it, or the newest SECONDS)
    nfua-overlay --record start|stop|toggle
    nfua-overlay --mic mute|unmute|toggle
                                      silence the microphone track (the device is untouched)
    nfua-overlay --status [--json]    state of the capture daemon and the settings (read only)
    nfua-overlay --plan               what a capture would run: screen, encoder, sound tracks,
                                      the ffmpeg command (read only, nothing starts)
    nfua-overlay --events [SEQ]       recent events (saved clips, errors) after SEQ (read only)
    nfua-overlay --get KEY | --set KEY=VALUE ...
    nfua-overlay --hud | --hud-items  the Performance overlay: what it shows, the MangoHud lines / every item
    nfua-overlay --hud-env [PRESET]   one game's choice as a MANGOHUD_CONFIG fragment (PRESET: current,
                                      minimal, pro, detailed, custom; read only)
    nfua-overlay --signin             at sign-in: turn the replay on when that option is set
    nfua-overlay --daemon             the capture daemon itself (started on demand)
    nfua-overlay --quit               stop the daemon (a running recording is saved first)
    nfua-overlay --version

Everything that captures, saves or changes something is refused from an agent session.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_overlay import wire   # noqa: E402,F401  (finds the library)
from nfua_overlay import APP, VERSION, gate  # noqa: E402
from nfua_common import cli, instance  # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=cli.USAGE):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def arg_after(args, flag, choices=None, optional=False):
    i = args.index(flag)
    v = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else None
    if v is None and not optional:
        raise SystemExit(fail("%s needs %s" % (flag, "|".join(choices) if choices else "a value")))
    if v is not None and choices and v not in choices:
        raise SystemExit(fail("%s takes %s" % (flag, "|".join(choices))))
    return v


def stopped_state():
    from nfua_overlay import settings
    return {"replay": False, "recording": False, "capturing": False, "daemon": False,
            "mic_muted": settings.mic_muted()}


def send(line, start=True, timeout=10):
    """Print the daemon's answer as JSON; (exit code, result)."""
    from nfua_overlay import client
    rc, res = client.send(line, start=start, timeout=timeout)
    print(json.dumps(res, ensure_ascii=False))
    return (cli.OK if rc == 0 else cli.REFUSED), (res if rc == 0 else None)


def wait_saved(path, limit=600):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        r = instance.ask(SOCK, "STATUS", timeout=3)
        try:
            st = json.loads(r) if r else None
        except ValueError:
            st = None
        if not st or path not in st.get("busy", {}):
            return os.path.exists(path)
        time.sleep(0.2)
    return False


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if args[:1] == ["--status"] and args[1:] == ["--json"]:
        args = ["--status"]
    if args == ["--keys"]:                       # sign-in steps written before 2026-11-20
        args = ["--key-helper"]
    if args[:1] and args[0] in cli.HOOKS:
        from nfua_overlay import settings
        if args[0] not in ("--status", "--get", "--keys") and gate.gate():
            print(json.dumps({"done": False, "why": gate.gate()}))
            return cli.REFUSED
        rc = cli.run_hooks(args, APP, settings.KEYS, SOCK, settings.path(), stopped=stopped_state,
                           strict=True)
        if args[0] == "--set" and rc == cli.OK:
            from nfua_overlay import stats
            stats.sync([a.split("=", 1)[0] for a in args[1:] if "=" in a])
        return rc
    if args[:1] == ["--hud-env"]:                # read only, also from an agent session (Game Library)
        from nfua_overlay import hud, settings, stats
        preset = args[1] if len(args) > 1 else "current"
        if preset not in hud.ENV_PRESETS:
            return fail("unknown preset %r (one of: %s)" % (preset, ", ".join(hud.ENV_PRESETS)))
        print(hud.env_line(settings.load(), preset, *stats.hud_context()))
        return 0
    if args[:1] in (["--hud"], ["--hud-items"]):
        from nfua_overlay import hud, settings, stats
        s = settings.load()
        caps = hud.caps()
        m = hud.model(s)
        on = hud.shown(m, caps)
        items = [{"item": i, "group": g, "label": lab, "chosen": i in m["items"], "shown": i in on,
                  "unavailable": caps.get(i), "needs": need, "help": hlp}
                 for i, (g, lab, _k, need, hlp) in hud.ITEMS.items()]
        if args[0] == "--hud-items":
            print(json.dumps(items, indent=1, ensure_ascii=False))
            return 0
        print(json.dumps({"preset": m["preset"], "items": sorted(on, key=hud.ORDER.index),
                          "look": {k: m[k] for k in hud.LOOK_KEYS}, "position": m["hud_position"],
                          "start": m["hud_start"], "unavailable": caps, "file": stats.mango_conf(),
                          "lines": stats.block_lines(s, caps)}, indent=1, ensure_ascii=False))
        return 0
    if args[:1] == ["--plan"]:
        from nfua_overlay import plan, ring, settings
        print(json.dumps(plan.describe(settings.load(), ring=ring.ram_dir()), indent=1, ensure_ascii=False))
        return 0
    if args[:1] == ["--events"]:
        r = instance.ask(SOCK, "EVENTS %d" % int(arg_after(args, "--events", optional=True) or 0), timeout=3)
        print(r[3:] if r and r.startswith("OK ") else "[]")
        return 0
    if args[:1] == ["--daemon"]:
        if gate.gate():
            return fail(gate.gate(), cli.REFUSED)
        from nfua_overlay import engine
        return engine.serve()
    if args[:1] == ["--quit"]:
        if gate.gate():
            return fail(gate.gate(), cli.REFUSED)
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    if args[:1] == ["--key-helper"]:
        if gate.gate():
            return fail(gate.gate(), cli.REFUSED)
        from nfua_overlay import hotkeys, settings
        if not hotkeys.inside_unit():          # inside its own unit (any start path): run right here
            # the sign-in step / a restart: hand the helper to its fixed unit (one name, no number)
            from nfua_common import restart
            if restart.test_file() or restart.have_user_manager():
                ok, detail = hotkeys.start_helper_unit(restart_running="--restart" in args)
                if detail == "running":
                    print("%s: the key helper is already running (pid %s)" % (APP, hotkeys.helper_pid()),
                          file=sys.stderr)
                    return 0
                if ok:
                    print("%s: key helper started as %s (%s)" % (APP, hotkeys.UNIT, detail), file=sys.stderr)
                    return 0
                print("%s: %s; running the helper here" % (APP, detail), file=sys.stderr)
        from nfua_overlay import stats
        stats.ensure_initialized()
        if not os.environ.get("NFUA_OVERLAY_X_LOCKFD") and settings.load()["replay_at_signin"]:
            import subprocess                   # first start (not a reload): the sign-in replay step
            subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--signin"], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        argv = hotkeys.helper_argv()
        if not os.access(argv[0], os.X_OK):
            return fail("the helper %s is missing: run build.sh (install.py does)" % argv[0], cli.REFUSED)
        os.execv(argv[0], argv)
    if args[:1] == ["--hotkey"]:
        if gate.gate():
            return fail(gate.gate(), cli.REFUSED)
        from nfua_common import lockwatch
        if lockwatch.is_session_locked():
            return fail("session is locked", cli.REFUSED)
        from nfua_overlay import client, hotkeys, settings
        action = arg_after(args, "--hotkey", settings.HOTKEY_ACTIONS + ("replay_off", "hud_help"))
        return hotkeys.dispatch(action, lambda line, start=True: client.send(line, start=start))
    if args[:1] == ["--signin"]:
        from nfua_overlay import settings, stats
        if gate.gate():
            return 0
        stats.ensure_initialized()
        if not settings.load()["replay_at_signin"]:
            return 0
        return send("REPLAY on")[0]
    if "--replay" in args:
        return send("REPLAY " + arg_after(args, "--replay", ("on", "off", "toggle")))[0]
    if "--record" in args:
        how = arg_after(args, "--record", ("start", "stop", "toggle"))
        return send("RECORD " + how, start=how != "stop")[0]
    if "--mic" in args:
        return send("MIC " + arg_after(args, "--mic", ("mute", "unmute", "toggle")))[0]
    if "--save-replay" in args:
        secs = arg_after(args, "--save-replay", optional=True)
        if secs is not None:
            try:
                float(secs)
            except ValueError:
                return fail("--save-replay takes a number of seconds")
        rc, res = send("SAVE" + (" " + secs if secs else ""), start=False)
        if rc == cli.OK and "--wait" in args and res:
            return cli.OK if wait_saved(res["saving"]) else cli.REFUSED
        return rc
    if args[:1] == ["--benchmarks"]:
        from nfua_overlay import panel_entry
        return panel_entry.main([], "BENCH")
    if args[:1] == ["--hotkeys"]:
        from nfua_overlay import hotkeys
        print(json.dumps(hotkeys.table(), ensure_ascii=False, indent=1))
        return 0
    if args[:1] == ["--results"]:
        from nfua_overlay import bench
        print(json.dumps([{k: v for k, v in r.items() if k != "path"} for r in bench.runs()], ensure_ascii=False, indent=1))
        return 0
    if args[:1] == ["--launch-option"]:
        from nfua_overlay import stats
        print(stats.launch_option())
        return 0
    if args[:1] == ["--bench"]:
        if gate.gate():
            return fail(gate.gate(), cli.REFUSED)
        from nfua_overlay import bench, hotkeys
        how = arg_after(args, "--bench", ("start", "stop", "toggle"))
        if how == "toggle" or (how == "start") != bool(bench.running()):
            bench.hotkey(hotkeys.toast)
        print(json.dumps({"running": bool(bench.running())}))
        return 0
    if args[:1] == ["--bench-live"]:
        if gate.gate():
            return fail(gate.gate(), cli.REFUSED)
        from nfua_overlay import bench
        cap, vs = arg_after(args, "--bench-live"), args[2] if len(args) > 2 else None
        print(json.dumps(bench.set_live(fps_limit=int(cap), vsync=vs)))
        return 0
    if args[:1] == ["--settings"]:
        from nfua_overlay import panel_entry
        page = args[1] if len(args) > 1 and not args[1].startswith("-") else ""
        return panel_entry.main([], ("SETTINGS " + page).strip())
    for a in args:
        if a.startswith("-"):
            return fail("unknown argument %s (see --help)" % a)
    from nfua_overlay import panel_entry
    return panel_entry.main(args)


if __name__ == "__main__":
    sys.exit(main())
