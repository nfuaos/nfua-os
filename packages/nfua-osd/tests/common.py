"""Shared bits of the suites: a throwaway stand-in sink, settings folder and command runner.
Never the real volume: wpctl / pactl / ddcutil are the stand-ins in tests/stubs (first on
PATH and named by NFUA_OSD_WPCTL / NFUA_OSD_PACTL), the settings live in a throwaway folder."""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
STUBS = os.path.join(HERE, "stubs")
sys.path.insert(0, ROOT)

assert os.environ.get("DISPLAY") not in (":0", ":0.0"), "never on the real screen"
assert os.path.realpath(os.environ.get("XDG_RUNTIME_DIR") or "/") != "/run/user/%d" % os.getuid(), \
    "private runtime folder only (the real one holds the live panel's socket)"

WORK = tempfile.mkdtemp(prefix="nfua-osd-test-")
STUB = os.path.join(WORK, "stub")
os.makedirs(STUB)
os.environ.update({
    "PATH": STUBS + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
    "NFUA_OSD_STUB": STUB,
    "NFUA_OSD_WPCTL": os.path.join(STUBS, "wpctl"),
    "NFUA_OSD_PACTL": os.path.join(STUBS, "pactl"),
    "NFUA_OSD_MEDIA_STUB": STUB,
    "XDG_CONFIG_HOME": os.path.join(WORK, "config"),
    # the taskbar's geometry file: a throwaway path (absent unless a test writes it)
    "NFUA_TASKBAR_GEOMETRY_FILE": os.path.join(WORK, "taskbar", "geometry.json"),
    # brightness: an empty fake sysfs (a desktop), a logind address nobody serves, the
    # logging-and-failing ddcutil; test_backlight.py fills them in
    "NFUA_OSD_SYSFS": os.path.join(WORK, "sys"),
    "NFUA_OSD_LOGIND_BUS": "unix:path=" + os.path.join(WORK, "no-logind"),
    "NFUA_OSD_DDCUTIL": os.path.join(STUBS, "ddcutil"),
})
os.environ.pop("XDG_SESSION_ID", None)
TASKBAR_FILE = os.environ["NFUA_TASKBAR_GEOMETRY_FILE"]
if not os.path.isdir(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent"):
    os.environ["XDG_RUNTIME_DIR"] = os.path.join(WORK, "run")
    os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
RUN = [sys.executable, os.path.join(ROOT, "run.py")]


def sink(level=None, muted=False):
    """Set the stand-in sink, or read it back as (level, muted)."""
    path = os.path.join(STUB, "sink")
    if level is not None:
        with open(path, "w") as f:
            f.write("%d %d\n" % (level, 1 if muted else 0))
        return level, muted
    with open(path) as f:
        a, b = f.read().split()
    return int(a), b == "1"


def calls():
    try:
        with open(os.path.join(STUB, "calls.log")) as f:
            return f.read().splitlines()
    except OSError:
        return []


def actions():
    try:
        with open(os.path.join(STUB, "actions.log")) as f:
            return [l.split(" ", 1)[1] for l in f.read().splitlines()]
    except OSError:
        return []


def set_media(players):
    path = os.path.join(STUB, "media.json")
    if players is None:
        try:
            os.unlink(path)
        except OSError:
            pass
        return
    with open(path, "w") as f:
        json.dump(players, f)


PLAYER = {"bus": "org.mpris.MediaPlayer2.mpv", "name": "mpv", "status": "Playing",
          "title": "Night Drive", "artist": "The Test Band", "art": "",
          "can_prev": True, "can_next": True, "can_play": True}


def run(*args, timeout=20):
    r = subprocess.run(RUN + list(args), capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def status():
    rc, out, err = run("--status")
    return json.loads(out)


def wait(cond, seconds=5.0, step=0.05):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    try:
        return bool(cond())
    except Exception:
        return False
