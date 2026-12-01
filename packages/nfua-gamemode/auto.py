"""`nfua-gamemode --auto`: turns Game Mode on by itself when a game starts (option "Turn Game
Mode on by itself when a game starts", off by default). Started at sign-in by an autostart entry
the option writes, and right away when the option is switched on.

Every few seconds it looks only at processes it has not seen before (a game is a process with
SteamGameId != 0, WINEPREFIX, NFUA_GAMEMODE_GAME=1 or the name cs2). A game found while Game Mode
is off turns it on (the normal watcher then turns it off when the game quits). When the user
turns Game Mode off while that game runs, it is not turned on again for the same game.
One copy per user (a lock in the runtime folder).
"""

import fcntl
import os
import signal
import subprocess
import sys
import time

import core

UNIT = core.APP + "-auto"


def autostart_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart", UNIT + ".desktop")


def pid_path():
    return os.path.join(core.runtime_dir(), "auto.pid")


def running():
    try:
        with open(pid_path()) as f:
            pid = int(f.read().strip() or 0)
    except (OSError, ValueError):
        return None
    return pid if pid and core.alive(pid) else None


def enable(on, launch=True):
    """The option: write / remove the autostart entry and start / stop the running copy. Only
    the user's own start may do this (an automation session or a harness without a test root only
    reports)."""
    if not core.may_act():
        return {"ok": False, "dry_run": True, "say": f"{core.automation.label()}: nothing changed"}
    s = core.read_settings()
    s["auto_on"] = bool(on)
    core.write_settings(s)
    p = core.fence(autostart_path())
    if on:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Game Mode (automatic)\n"
                    "Comment=Turns Game Mode on by itself when a game starts\n"
                    "Exec=%s --auto\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n"
                    "OnlyShowIn=XFCE;\nStartupNotify=false\nTerminal=false\n" % core.launcher_path())
        os.replace(p + ".tmp", p)
        if launch and not running():
            start()
    else:
        if os.path.exists(p):
            os.unlink(p)
        stop()
    return {"ok": True, "auto_on": bool(on), "running": bool(running())}


def start():
    argv = [sys.executable, os.path.join(os.path.dirname(os.path.realpath(__file__)), "run.py"), "--auto"]
    if core.test_root() is None and os.environ.get("NFUA_GAMEMODE_NO_SYSTEMD") != "1":
        r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit=" + UNIT,
                            "-E", "DISPLAY=" + os.environ.get("DISPLAY", ":0")] + argv,
                           capture_output=True, timeout=10)
        if r.returncode == 0:
            return
    subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop():
    pid = running()
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def main(interval=None):
    interval = interval or float(os.environ.get("NFUA_GAMEMODE_AUTO_INTERVAL") or 3.0)
    lock = open(os.path.join(core.runtime_dir(), "auto.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                                      # another copy runs
    with open(pid_path(), "w") as f:
        f.write(str(os.getpid()))
    signal.signal(signal.SIGTERM, lambda *_a: sys.exit(0))
    scan = Scan()
    declined = set()          # games running when the user turned Game Mode off
    was_on = core.read_state().get("on")
    while True:
        if not core.read_settings().get("auto_on"):
            return 0
        games = scan.games()
        on = bool(core.read_state().get("on"))
        if was_on and not on:
            declined |= games                         # turned off while these ran: leave them
        declined &= games
        if not on and (games - declined) and core.may_act() and core.bench_next() != "normal":
            r = core.on()
            if r.get("on"):
                import run
                run.start_watcher()
                core._feedback(r)
                on = True
        was_on = on
        time.sleep(interval)


class Scan:
    """Game pids, re-reading young processes (fork->exec) and recycled PIDs."""

    def __init__(self):
        self.known = {}       # pid -> start_ticks_str
        self.game = set()

    def games(self):
        if core.test_root() is not None:          # tests: only the test's own stand-ins
            return {p for p, v in core.processes().items() if v.game
                    and not core.is_game_helper(v.comm, v.argv)}
        try:
            pids = {int(n) for n in os.listdir("/proc") if n.isdigit()}
        except OSError:
            return set()
        try:
            up = float((core._read("/proc/uptime") or "0").split()[0])
        except (ValueError, IndexError):
            up = 0.0
        young = (up - core.YOUNG_S) * (os.sysconf("SC_CLK_TCK") or 100)
        new_known = {}
        for pid in pids:
            try:
                if os.stat("/proc/%d" % pid).st_uid != core.UID:
                    continue
            except OSError:
                continue
            stat = core._read("/proc/%d/stat" % pid)
            if not stat:
                continue
            try:
                start = stat[stat.rindex(")") + 2:].split()[19]
            except (ValueError, IndexError):
                continue
            new_known[pid] = start
            is_young = start.isdigit() and int(start) >= young
            if self.known.get(pid) == start and not is_young:
                continue
            comm = (core._read("/proc/%d/comm" % pid) or "").strip()
            raw = core._read("/proc/%d/cmdline" % pid, binary=True) or b""
            argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
            env = core._read("/proc/%d/environ" % pid, binary=True) or b""
            is_game = (comm == "cs2" or core._is_game_env(env)) and not core.is_game_helper(comm, argv)
            if is_game:
                self.game.add(pid)
            else:
                self.game.discard(pid)
        self.known = new_known
        self.game &= set(new_known)
        return set(self.game)
