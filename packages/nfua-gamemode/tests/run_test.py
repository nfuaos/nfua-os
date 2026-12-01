#!/usr/bin/env python3
"""`--run` (the Steam launch wrapper) and `--auto` on stand-ins only (NFUA_GAMEMODE_TEST_ROOT =
this pid): Game Mode on while the stand-in game runs and off when it ends, crashes, is stopped
or the wrapper is killed; exit codes passed on; a Game Mode the user turned on stays on; two
games at once; nothing changes without a test root; the automatic mode turns it on for a new
game and respects the user's off.
"""
import os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()

t = check.Checks("run")
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
os.environ["NFUA_GAMEMODE_NO_SYSTEMD"] = "1"
os.environ["NFUA_GAMEMODE_AUTO_INTERVAL"] = "0.3"
BIN = os.path.join(W, "bin")
os.makedirs(BIN, exist_ok=True)
with open(os.path.join(BIN, "pactl"), "w") as f:
    f.write("#!/bin/sh\necho '[]'\n")
os.chmod(os.path.join(BIN, "pactl"), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]

import core, auto  # noqa: E402
import ctypes  # noqa: E402
# orphans (a game whose wrapper was killed) stay under this test, so they stay in its tree
ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)          # PR_SET_CHILD_SUBREAPER

RUN = [sys.executable, os.path.join(HERE, "run.py")]
kids = []
core.write_settings(dict(core.DEFAULTS, tiers={"plainapp": "freeze"}))


def spawn(argv, **kw):
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kw)
    kids.append(p)
    return p


def state_of(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            s = f.read()
        return s[s.rindex(")") + 2]
    except OSError:
        return "gone"


def wait_for(cond, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


src = os.path.join(W, "plainapp.py")
with open(src, "w") as f:
    f.write("from PyQt6.QtWidgets import QApplication, QLabel\na = QApplication(['plainapp']); "
            "w = QLabel('plain'); w.setWindowTitle('plain'); w.show(); a.exec()\n")
plain = spawn([sys.executable, src], env=dict(os.environ, QT_QPA_PLATFORM="xcb"))
t.ok(wait_for(lambda: any(plain.pid in a["pids"] for a in core.plan()["apps"]), 20), "the stand-in app is listed")
FLAG = os.path.join(W, "game-started")


def game(code):
    """A stand-in game: writes a flag, then runs CODE."""
    return RUN + ["--run", sys.executable, "-c",
                  "import os, sys, time, signal\nopen(%r, 'w').write(str(os.getpid()))\n%s" % (FLAG, code)]


def game_pid():
    try:
        return int(open(FLAG).read())
    except (OSError, ValueError):
        return 0


def fresh():
    if os.path.exists(FLAG):
        os.unlink(FLAG)
    core.off()


def sec_normal_exit():
    fresh()
    w = spawn(game("time.sleep(2); sys.exit(3)"))
    t.ok(wait_for(lambda: game_pid() and core.read_state().get("on")), "the game started through --run: Game Mode on")
    t.ok(wait_for(lambda: state_of(plain.pid) == "T", 5), "the app chosen for Freeze is frozen")
    t.ok(game_pid() in core.game_pids(), "the wrapped game is seen as the game (NFUA_GAMEMODE_GAME)")
    t.eq(w.wait(timeout=30), 3, "the game's exit code is passed on")
    t.ok(wait_for(lambda: not core.read_state().get("on")), "the game ended: Game Mode off")
    t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "the app runs again")
t.section(sec_normal_exit)


def sec_crash():
    fresh()
    w = spawn(game("time.sleep(1); os.kill(os.getpid(), signal.SIGKILL)"))
    t.ok(wait_for(lambda: core.read_state().get("on")), "on")
    t.eq(w.wait(timeout=30), 137, "a crashed game (killed): 128 + signal")
    t.ok(wait_for(lambda: not core.read_state().get("on")), "a crash ends Game Mode")
    t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "the app runs again")
t.section(sec_crash)


def sec_stopped():
    fresh()
    w = spawn(game("signal.signal(signal.SIGTERM, lambda *a: sys.exit(5))\ntime.sleep(60)"))
    t.ok(wait_for(lambda: game_pid() and core.read_state().get("on")), "on")
    w.send_signal(signal.SIGTERM)
    t.eq(w.wait(timeout=30), 5, "SIGTERM to the wrapper reaches the game (its handler's exit code)")
    t.ok(wait_for(lambda: not core.read_state().get("on")), "off afterwards")
t.section(sec_stopped)


def sec_wrapper_killed():
    fresh()
    w = spawn(game("time.sleep(3)"))
    t.ok(wait_for(lambda: game_pid() and core.read_state().get("on") and core.watcher_alive()), "on with its watcher")
    gp = game_pid()
    w.kill()
    w.wait()
    t.ok(core.alive(gp), "the wrapper killed: the game runs on")
    t.ok(core.read_state().get("on"), "...and Game Mode stays on while it runs")
    t.ok(wait_for(lambda: not core.read_state().get("on"), 20), "the game ended: the watcher turns Game Mode off")
    t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "the app runs again")
t.section(sec_wrapper_killed)


def sec_user_on_first():
    fresh()
    core.on()
    w = spawn(game("time.sleep(1)"))
    t.eq(w.wait(timeout=30), 0, "a game run while the user's Game Mode was on")
    time.sleep(0.3)
    t.ok(core.read_state().get("on"), "the user's Game Mode is not turned off by the wrapper")
    core.off()
t.section(sec_user_on_first)


def sec_two_games():
    fresh()
    a = spawn(game("time.sleep(1)"))
    b = spawn(RUN + ["--run", sys.executable, "-c", "import time; time.sleep(4)"])
    a.wait(timeout=30)
    time.sleep(0.3)
    t.ok(core.read_state().get("on"), "one of two games ended: Game Mode stays on")
    b.wait(timeout=30)
    t.ok(wait_for(lambda: not core.read_state().get("on")), "the second ended too: off")
t.section(sec_two_games)


def sec_nested():
    fresh()
    probe = ("import os, sys, time\nopen(%r, 'w').write('%%d %%s %%s' %% (os.getpid(), os.environ.get('NFUA_GAMEMODE_GAME'), "
             "os.environ.get('NFUA_GAMEMODE_WRAPPER')))\ntime.sleep(1.5)\nsys.exit(5)") % FLAG
    outer = spawn(RUN + ["--run"] + RUN + ["--run", sys.executable, "-c", probe])
    t.ok(wait_for(lambda: os.path.exists(FLAG) and open(FLAG).read().strip()), "a --run inside a --run starts the game")
    gpid, mark, wrapper = open(FLAG).read().split()
    t.eq(mark, "1", "the game carries the marker NFUA_GAMEMODE_GAME=1")
    t.eq(wrapper, str(outer.pid), "NFUA_GAMEMODE_WRAPPER is the OUTER wrapper's pid")
    t.ok(core.read_state().get("on"), "Game Mode is on")
    t.eq(core.read_state().get("runs"), [outer.pid], "only the outer wrapper is registered (the inner one passed through)")
    cmd = open("/proc/%s/cmdline" % gpid, "rb").read().split(b"\0")
    t.ok(b"run.py" not in b" ".join(cmd), "the inner wrapper exec'd the game (no second wrapper process)", cmd)
    t.eq(outer.wait(timeout=30), 5, "the game's exit code passes through both")
    t.ok(wait_for(lambda: not core.read_state().get("on")), "the game ended: Game Mode off once")
    import run as runmod
    t.ok(not runmod.nested({"NFUA_GAMEMODE_GAME": "1"}), "a marker without a wrapper pid does not count")
    dead = subprocess.Popen([sys.executable, "-c", "pass"]); dead.wait()
    t.ok(not runmod.nested({"NFUA_GAMEMODE_GAME": "1", "NFUA_GAMEMODE_WRAPPER": str(dead.pid)}),
         "a marker whose wrapper is gone does not count")
    t.ok(runmod.nested({"NFUA_GAMEMODE_GAME": "1", "NFUA_GAMEMODE_WRAPPER": str(plain.pid)}),
         "a marker with a live wrapper counts")
    t.ok(not runmod.nested({"NFUA_GAMEMODE_WRAPPER": str(plain.pid)}), "no marker: not nested")
    # a stale marker (wrapper gone) still gets wrapped: Game Mode turns on
    fresh()
    env = dict(os.environ, NFUA_GAMEMODE_GAME="1", NFUA_GAMEMODE_WRAPPER=str(dead.pid))
    w = spawn(game("time.sleep(1)"), env=env)
    t.ok(wait_for(lambda: game_pid() and core.read_state().get("on")), "a stale marker: the game is wrapped, Game Mode on")
    w.wait(timeout=30)
    t.ok(wait_for(lambda: not core.read_state().get("on")), "...and off afterwards")
t.section(sec_nested)


def sec_bench_normal_run():
    fresh()
    core.write_settings(dict(core.read_settings(), bench={"game": "python3", "per_mode": 2, "since": time.time()}))
    w = spawn(game("time.sleep(1)"))
    t.ok(wait_for(lambda: game_pid()), "a game during a guided comparison")
    time.sleep(0.5)
    t.ok(not core.read_state().get("on"), "the guided comparison wants a Normal run: the wrapper leaves Game Mode off")
    w.wait(timeout=30)
    core.write_settings(dict(core.read_settings(), bench=None))
t.section(sec_bench_normal_run)


def sec_errors():
    fresh()
    r = subprocess.run(RUN + ["--run"], capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 2, "--run without a command: usage error")
    r = subprocess.run(RUN + ["--run", os.path.join(W, "no-such-game")], capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 127, "a game that cannot start: 127")
    t.ok(not core.read_state().get("on"), "...and Game Mode is off again")
    env = dict(os.environ)
    env.pop("NFUA_GAMEMODE_TEST_ROOT")
    r = subprocess.run(RUN + ["--run", sys.executable, "-c", "import sys; sys.exit(4)"], env=env,
                       capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 4, "without a test root (harness): the game still runs")
    t.ok(not core.read_state().get("on"), "...but nothing is changed")
    r = subprocess.run(RUN + ["--launch-option"], capture_output=True, text=True, timeout=30)
    t.ok(r.stdout.strip().endswith("nfua-gamemode --run %command%") and "MANGOHUD=1" in r.stdout,
         "the launch option runs the game through the wrapper", r.stdout)
t.section(sec_errors)


def sec_auto():
    fresh()
    r = auto.enable(True)
    t.ok(r.get("ok") and os.path.isfile(auto.autostart_path()), "the option writes the autostart entry", r)
    t.ok("--auto" in open(auto.autostart_path()).read(), "...that starts --auto")
    t.ok(wait_for(lambda: auto.running(), 10), "the automatic mode runs")
    g = spawn([sys.executable, "-c", "import time; time.sleep(60)"], env=dict(os.environ, SteamGameId="440"))
    t.ok(wait_for(lambda: core.read_state().get("on"), 10), "a game starts: Game Mode turns on by itself")
    t.ok(wait_for(lambda: state_of(plain.pid) == "T", 5), "...and freezes the chosen app")
    core.off()
    time.sleep(1.5)
    t.ok(not core.read_state().get("on"), "the user turns it off during the game: it stays off")
    g.kill()
    g.wait()
    g2 = spawn([sys.executable, "-c", "import time; time.sleep(60)"], env=dict(os.environ, SteamGameId="441"))
    t.ok(wait_for(lambda: core.read_state().get("on"), 10), "the next game turns it on again")
    g2.kill()
    g2.wait()
    t.ok(wait_for(lambda: not core.read_state().get("on"), 20), "that game quits: off (the watcher)")
    r = subprocess.run(RUN + ["--auto"], capture_output=True, timeout=10)
    t.eq(r.returncode, 0, "a second copy of --auto ends at once (one per user)")
    r = auto.enable(False)
    t.ok(not os.path.exists(auto.autostart_path()), "switched off: the autostart entry is gone")
    t.ok(wait_for(lambda: not auto.running(), 10), "...and the automatic mode ends")
    env = dict(os.environ)
    env.pop("NFUA_GAMEMODE_TEST_ROOT")
    r = subprocess.run([sys.executable, "-c", "import auto, json; print(json.dumps(auto.enable(True)))"],
                       cwd=HERE, env=env, capture_output=True, text=True, timeout=30)
    t.ok('"dry_run": true' in r.stdout and not os.path.exists(auto.autostart_path()),
         "without a test root the option changes nothing", r.stdout + r.stderr[-200:])
t.section(sec_auto)

core.off()
auto.stop()
for p in kids:
    try:
        p.send_signal(signal.SIGCONT)
        p.kill()
    except OSError:
        pass
sys.exit(t.finish())
