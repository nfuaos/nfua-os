#!/usr/bin/env python3
"""Game Mode + frame-time bench: frees the CPU for the game, and measures whether it helped.

    nfua-gamemode                 open the window (or bring the open one up)
    nfua-gamemode --toggle        Game Mode on / off (the hotkey, Win+G)
    nfua-gamemode --on | --off
    nfua-gamemode --status [--json]  JSON: on, frozen apps, split, cpu_mode, settings, game running
    nfua-gamemode --list          JSON: the plan (apps that would be frozen, game pids, CPU halves)
    nfua-gamemode --results       JSON: the measured runs and the Game Mode / Normal comparison
    nfua-gamemode --run CMD...    run a game with Game Mode on (Steam: nfua-gamemode --run %command%)
    nfua-gamemode --auto          (internal) turns Game Mode on by itself when a game starts
    nfua-gamemode --launch-option the Steam launch option (Game Mode + MangoHud recordings)
    nfua-gamemode --get KEY | --set KEY=VALUE | --set KEY VALUE | --keys [--json]
                                  settings for other programs (today: cpu_mode auto|manual|off)
    nfua-gamemode --watch TOKEN   (internal) the watcher while Game Mode is on

Game Mode freezes the ticked apps (SIGSTOP, undone with SIGCONT) and splits the CPU halves
(game on 0-7, the rest on 8-15). Off puts everything back. An automation session only plans.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire          # noqa: E402,F401  (finds the shared library)
from nfua_common import legacy  # noqa: E402

import core          # noqa: E402
import feedback      # noqa: E402
import mangolog      # noqa: E402

APP = core.APP


def start_watcher():
    """The watcher of the Game Mode just turned on: it ends Game Mode when the game quits, the
    screen locks, the session signs out or the computer shuts down, and keeps the CPU split up
    to date. Each start gets a new token; only the watcher holding the state's token may turn
    Game Mode off, so an old watcher that is stopped never ends a newer Game Mode."""
    if not core.read_state().get("on"):
        return
    token = core.new_watch_token()
    argv = [sys.executable, os.path.join(HERE, "run.py"), "--watch", token]
    if core.test_root() is not None or legacy.getenv("NFUA_GAMEMODE_NO_SYSTEMD") == "1":
        _detached(argv)
        return
    unit = core.APP + "-watch"
    for name in [unit] + [o + "-watch" for o in core.old_names()]:     # also a watcher from before the rename
        subprocess.run(["systemctl", "--user", "stop", name], capture_output=True, timeout=10)
    env = ["-E", "DISPLAY=" + os.environ.get("DISPLAY", ":0")]
    # killed outright (both processes at once): systemd still runs the thaw
    post = ["-p", "ExecStopPost=%s %s --off-token %s" % (sys.executable, os.path.join(HERE, "run.py"), token)]
    r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit=" + unit] + env + post + argv,
                       capture_output=True, timeout=10)
    if r.returncode != 0:            # no user manager: a detached child does the same
        _detached(argv)


def _detached(argv):
    subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def supervise(token):
    """`--watch TOKEN`: runs the watcher loop as a child and turns Game Mode off when the loop
    ends while its Game Mode is still on (crash, kill), or when this process is stopped."""
    import signal
    core.set_watcher(os.getpid())
    env = dict(os.environ, NFUA_GAMEMODE_SUPERVISOR=str(os.getpid()))
    child = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--watch-loop", token], env=env)

    stopping = False

    def stop(_sig, _frm):
        nonlocal stopping
        if stopping:
            return
        stopping = True
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        core.off_if_token(token, "the watcher was stopped")
        try:
            child.terminate()
        except OSError:
            pass
        sys.exit(0)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop)
    rc = child.wait()
    core.off_if_token(token, "the watcher stopped (exit %s)" % rc)
    return 0


def nested(environ=None):
    """True when this `--run` runs inside another one: NFUA_GAMEMODE_GAME=1 (the marker every
    `--run` child gets; launchers such as the Game Library read it too) and the outer wrapper
    (NFUA_GAMEMODE_WRAPPER) still runs. A marker without a live wrapper (left over in some
    environment) does not count, so the game is still wrapped then."""
    e = os.environ if environ is None else environ
    if e.get("NFUA_GAMEMODE_GAME") != "1":
        return False
    try:
        pid = int(e.get("NFUA_GAMEMODE_WRAPPER") or 0)
    except ValueError:
        return False
    return pid > 0 and pid != os.getpid() and core.alive(pid)


def run_game(argv):
    """`--run COMMAND...` (Steam: `nfua-gamemode --run %command%`): Game Mode on while the game
    runs, off when it ends, crashes or is killed. Signals reach the game; its exit code is ours."""
    import signal
    if not argv:
        print("%s: --run needs the game's command (Steam: %s --run %%command%%)" % (APP, APP), file=sys.stderr)
        return 2
    if nested():
        # another `--run` (or a launcher that runs the game through one) already wraps this game:
        # pass straight through, so Game Mode is not registered or switched a second time
        try:
            os.execvp(argv[0], argv)
        except OSError as e:
            print("%s: cannot start %s: %s" % (APP, argv[0], e), file=sys.stderr)
            return 127
    me = os.getpid()
    if core.run_begin(me):
        start_watcher()
    env = dict(os.environ, NFUA_GAMEMODE_GAME="1", NFUA_GAMEMODE_WRAPPER=str(me))
    try:
        child = subprocess.Popen(argv, env=env)
    except OSError as e:
        print("%s: cannot start %s: %s" % (APP, argv[0], e), file=sys.stderr)
        core.run_end(me)
        return 127

    def forward(sig, _frm):
        try:
            child.send_signal(sig)
        except OSError:
            pass

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
        signal.signal(sig, forward)
    while True:
        try:
            rc = child.wait()
            break
        except InterruptedError:
            continue
    core.run_end(me)
    return rc if rc >= 0 else 128 - rc


def results():
    folder = core.logs_dir()
    rs = mangolog.runs(folder, core.mode_at)
    return {"folder": folder, "runs": rs, "compare": mangolog.compare(rs)}


def say(d):
    print(json.dumps(d, indent=1, default=list))


def main():
    args = sys.argv[1:]
    if not args:
        import app
        return app.main()
    a = args[0]
    if a == "--toggle":
        r = core.toggle()
        if r.get("on"):
            start_watcher()
        feedback.show(r)
        say(r)
        return 0 if r.get("ok") else 1
    if a == "--on":
        r = core.on()
        if r.get("on"):
            start_watcher()
        feedback.show(r)
        say(r)
        return 0 if r.get("ok") else 1
    if a == "--off":
        r = core.off()
        feedback.show(r)
        say(r)
        return 0 if r.get("ok") else 1
    if a == "--status":
        say(core.status())
        return 0
    if a == "--list":
        say(core.plan())
        return 0
    if a == "--results":
        say(results())
        return 0
    if a == "--keys":
        if args[1:] == ["--json"]:
            say({k: {"kind": "word", "default": core.DEFAULTS.get(k), "help": words,
                     "takes": ", ".join(values), "choices": list(values)}
                 for k, (words, values) in core.SETTABLE.items()})
            return 0
        for k, (words, values) in core.SETTABLE.items():
            print("%s  (%s)  %s" % (k, " | ".join(values), words))
        return 0
    if a == "--get" and len(args) == 2:
        try:
            say(core.get_setting(args[1]))
            return 0
        except KeyError:
            print("%s: unknown setting %s (see --keys)" % (APP, args[1]), file=sys.stderr)
            return 1
    if a == "--set" and len(args) >= 2:
        items = args[1:]
        if len(items) == 2 and "=" not in items[0] and "=" not in items[1]:
            items = ["%s=%s" % (items[0], items[1])]
        pairs = []
        for item in items:
            k, eq, v = item.partition("=")
            if not eq:
                print("%s: --set KEY=VALUE" % APP, file=sys.stderr)
                return 2
            if k not in core.SETTABLE or v not in core.SETTABLE[k][1]:
                print("%s: %s=%s not allowed (see --keys)" % (APP, k, v), file=sys.stderr)
                return 1
            pairs.append((k, v))
        out = {"ok": True}
        for k, v in pairs:
            out["note"] = core.set_setting(k, v)
            out[k] = v
        say(out)
        return 0
    if a == "--launch-option":
        print(mangolog.launch_option(core.logs_dir(), wrapper=core.launcher_path() + " --run"))
        return 0
    if a == "--run":
        return run_game(args[1:])
    if a == "--auto":
        import auto
        return auto.main()
    if a == "--watch" and len(args) > 1:
        return supervise(args[1])
    if a == "--watch-loop" and len(args) > 1:
        import guard
        return guard.main(args[1])
    if a == "--off-token" and len(args) > 1:
        core.off_if_token(args[1], "the watcher stopped")
        return 0
    if a in ("-h", "--help"):
        print(__doc__)
        return 0
    print("%s: unknown option %s (see --help)" % (APP, a), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
