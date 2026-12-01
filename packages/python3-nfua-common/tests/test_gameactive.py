"""Unit tests for nfua_common.gameactive (0.2.53). Runs under nfua_noscreen."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nfua_common import gameactive, x11  # noqa: E402
from nfua_common.testing import require_harness  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

require_harness()
t = Checks("nfua_common.gameactive")
BASE = tempfile.mkdtemp(prefix="nfua-gameactive-test-")


def write_state(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(content, str):
            f.write(content)
        else:
            json.dump(content, f)
    return path


def test_stdlib_only_import():
    code = (
        "import sys; sys.path.insert(0, %r); "
        "import nfua_common.gameactive as ga; "
        "assert 'PyQt6' not in sys.modules and 'gi' not in sys.modules; "
        "print(ga.is_game_mode_active(environ={}))"
    ) % ROOT
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
    t.eq((r.returncode, r.stdout.strip()), (0, "False"), "gameactive imports cleanly with stdlib only", r.stderr)


def test_gamemode_state_file():
    gameactive.clear_cache()
    run_dir = os.path.join(BASE, "xdg-run")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    env = {"XDG_RUNTIME_DIR": run_dir, "NFUA_HARNESS": "noscreen"}

    expected = os.path.join(run_dir, "nfua", "gamemode", "state.json")
    t.eq(gameactive.gamemode_state_path(environ=env), expected, "gamemode_state_path matches nfua-gamemode path")
    t.eq(gameactive.gamemode_state_path(environ={"NFUA_HARNESS": "noscreen"}), None, "missing XDG_RUNTIME_DIR -> None")
    t.eq(gameactive.is_game_mode_active(environ={"NFUA_HARNESS": "noscreen"}), False, "missing XDG_RUNTIME_DIR -> False")
    t.eq(gameactive.is_game_mode_active(environ=env), False, "missing state file -> False")

    write_state(expected, "{not valid json")
    t.eq(gameactive.is_game_mode_active(environ=env), False, "corrupt JSON -> False")

    write_state(expected, "")
    t.eq(gameactive.is_game_mode_active(environ=env), False, "empty file -> False")

    write_state(expected, [1, 2, 3])
    t.eq(gameactive.is_game_mode_active(environ=env), False, "non-dict JSON -> False")

    write_state(expected, {"on": False})
    t.eq(gameactive.is_game_mode_active(environ=env), False, "on=False -> False")

    write_state(expected, {"on": True, "since": 1700000000.0})
    t.eq(gameactive.is_game_mode_active(environ=env), True, "on=True -> True")

    write_state(expected, {"on": False, "since": 1700000000.0})
    t.eq(gameactive.is_game_mode_active(environ=env), False, "on=False overrides since -> False")

    write_state(expected, {"active": True})
    t.eq(gameactive.is_game_mode_active(environ=env), True, "active=True -> True")

    write_state(expected, {"active": False, "since": 1700000000.0})
    t.eq(gameactive.is_game_mode_active(environ=env), False, "active=False -> False")

    write_state(expected, {"since": 1700000000.0})
    t.eq(gameactive.is_game_mode_active(environ=env), True, "since>0 without on/active -> True")

    write_state(expected, {"since": 0})
    t.eq(gameactive.is_game_mode_active(environ=env), False, "since=0 -> False")

    custom = os.path.join(BASE, "custom-state.json")
    write_state(custom, {"on": True})
    t.eq(gameactive.is_game_mode_active(state_file=custom), True, "explicit state_file -> True")
    os.unlink(custom)
    t.eq(gameactive.is_game_mode_active(state_file=custom), False, "deleted state_file invalidates cache -> False")


class _FakeWins:
    ATOMS = {
        "_NET_WM_WINDOW_TYPE_DESKTOP": 101,
        "_NET_WM_WINDOW_TYPE_DOCK": 102,
        "_NET_WM_STATE_FULLSCREEN": 201,
    }

    def __init__(self, ok=True, active=0x400001, wtypes=(), states=(), wm_class=("app", "App"),
                 geom=(0, 0, 1920, 1080, True), monitors=((0, 0, 1920, 1080),)):
        self.ok = ok
        self._active = active
        self._wtypes = list(wtypes)
        self._states = list(states)
        self._wm_class = wm_class
        self._geom = geom
        self._monitors = list(monitors)
        self.calls = 0

    def atom(self, name):
        return self.ATOMS.get(name, 999)

    def active_window(self):
        self.calls += 1
        return self._active

    def cardinals(self, _wid, prop):
        if prop == "_NET_WM_WINDOW_TYPE":
            return list(self._wtypes)
        if prop == "_NET_WM_STATE":
            return list(self._states)
        return []

    def wm_class(self, _wid):
        return self._wm_class

    def window_geometry(self, _wid):
        return self._geom

    def monitors(self):
        return list(self._monitors)


def test_active_window_fullscreen_and_ttl():
    gameactive.clear_cache()
    orig_cached_wins = x11.cached_wins
    orig_run = subprocess.run
    orig_popen = subprocess.Popen
    forks = []

    def deny_run(*a, **kw):
        forks.append(("run", a))
        raise AssertionError("unexpected subprocess.run")

    def deny_popen(*a, **kw):
        forks.append(("popen", a))
        raise AssertionError("unexpected subprocess.Popen")

    subprocess.run = deny_run
    subprocess.Popen = deny_popen
    try:
        # 1. No display / disconnected
        x11.cached_wins = lambda _d=None: None
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "no display -> False")

        # 2. No active window / invalid id
        x11.cached_wins = lambda _d=None: _FakeWins(active=0)
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "active=0 -> False")
        x11.cached_wins = lambda _d=None: _FakeWins(active=1)
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "active < MIN_CLIENT_XID -> False")

        # 3. Desktop & dock types ignored even if fullscreen/covering monitor
        x11.cached_wins = lambda _d=None: _FakeWins(wtypes=[101], states=[201])
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "DESKTOP window ignored")
        x11.cached_wins = lambda _d=None: _FakeWins(wtypes=[102], states=[201])
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "DOCK window ignored")

        # 4. Excluded WM_CLASS ignored
        x11.cached_wins = lambda _d=None: _FakeWins(wm_class=("nfua-desktop", "Nfua-desktop"), states=[201])
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "default excluded class ignored")
        x11.cached_wins = lambda _d=None: _FakeWins(wm_class=("my-hud", "MyHud"), states=[201])
        t.eq(gameactive.active_window_fullscreen(display=":199", exclude_classes=["MyHud"]), False, "custom excluded class ignored")
        t.eq(gameactive.active_window_fullscreen(display=":199", exclude_classes=()), True, "empty exclude_classes allows it")

        # 5. _NET_WM_STATE_FULLSCREEN on viewable vs unviewable
        x11.cached_wins = lambda _d=None: _FakeWins(states=[201], geom=(100, 100, 800, 600, True))
        t.eq(gameactive.active_window_fullscreen(display=":199"), True, "_NET_WM_STATE_FULLSCREEN on viewable -> True")
        x11.cached_wins = lambda _d=None: _FakeWins(states=[201], geom=(0, 0, 1920, 1080, False))
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "unviewable window -> False")

        # 6. Monitor coverage (multi-monitor, >=99%, vs normal/maximized)
        mons = [(0, 0, 1920, 1080), (1920, 0, 2560, 1440)]
        x11.cached_wins = lambda _d=None: _FakeWins(geom=(1920, 0, 2560, 1440, True), monitors=mons)
        t.eq(gameactive.active_window_fullscreen(display=":199"), True, "borderless covering 2nd monitor -> True")
        x11.cached_wins = lambda _d=None: _FakeWins(geom=(0, 0, 1920, 1070, True), monitors=mons)
        t.eq(gameactive.active_window_fullscreen(display=":199"), True, "window covering >=99% of monitor -> True")
        x11.cached_wins = lambda _d=None: _FakeWins(geom=(0, 28, 1920, 1004, True), monitors=mons)
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "maximized window with titlebar+taskbar -> False")
        x11.cached_wins = lambda _d=None: _FakeWins(geom=(50, 50, 800, 600, True), monitors=mons)
        t.eq(gameactive.active_window_fullscreen(display=":199"), False, "normal 800x600 window -> False")

        # 7. TTL cache & is_active alias
        fw = _FakeWins(states=[201], geom=(0, 0, 1920, 1080, True))
        x11.cached_wins = lambda _d=None: fw
        off_state = write_state(os.path.join(BASE, "ttl-state.json"), {"on": False})
        gameactive.clear_cache()
        t.eq(gameactive.is_game_in_front(display=":199", state_file=off_state, max_age=0.25), True, "is_game_in_front True")
        t.eq(fw.calls, 1, "first call queried X11 once")
        for _ in range(5):
            t.eq(gameactive.is_active(display=":199", state_file=off_state, max_age=0.25), True, "is_active alias cached True")
        t.eq(fw.calls, 1, "TTL cache avoided repeated X11 round trips")

        # Game mode state file triggers True even when window is small
        fw2 = _FakeWins(states=[], geom=(50, 50, 800, 600, True))
        x11.cached_wins = lambda _d=None: fw2
        on_state = write_state(os.path.join(BASE, "ttl-state-on.json"), {"on": True})
        t.eq(gameactive.is_game_in_front(display=":199", state_file=on_state, max_age=0), True,
             "Game Mode state active triggers is_game_in_front=True")

        # TTL expires after sleep
        gameactive.clear_cache()
        t.eq(gameactive.is_game_in_front(display=":199", state_file=off_state, max_age=0.05), False, "fresh check False")
        t.eq(fw2.calls, 1, "fresh check queried X11")
        time.sleep(0.06)
        t.eq(gameactive.is_game_in_front(display=":199", state_file=off_state, max_age=0.05), False, "after TTL expiry re-queries")
        t.eq(fw2.calls, 2, "re-queried after TTL expiry")
    finally:
        x11.cached_wins = orig_cached_wins
        subprocess.run = orig_run
        subprocess.Popen = orig_popen
        gameactive.clear_cache()
    t.eq(forks, [], "zero subprocesses spawned during gameactive checks")


for fn in (test_stdlib_only_import, test_gamemode_state_file, test_active_window_fullscreen_and_ttl):
    t.section(fn)

rc = t.finish()
if rc == 0:
    shutil.rmtree(BASE, ignore_errors=True)
else:
    print("kept:", BASE)
sys.exit(rc)
