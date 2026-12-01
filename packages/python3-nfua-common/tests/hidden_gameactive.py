#!/usr/bin/python3
"""Hidden Xvfb + xfwm4 tests for nfua_common.gameactive and x11.XWins (0.2.53)."""
import ctypes
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from nfua_common.testing import qt_exit, require_harness  # noqa: E402

require_harness()

from PyQt6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
from nfua_common import gameactive, x11  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("hidden gameactive")
app = QApplication(["hidden-gameactive"])


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def _set_x_atom_prop(win_id, prop_name, atom_names):
    lib = x11._x()
    lib.XChangeProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
    ]
    with x11.Display() as d:
        prop = d.atom(prop_name)
        atype = d.atom("ATOM")
        vals = (ctypes.c_ulong * len(atom_names))(*[d.atom(n) for n in atom_names])
        lib.XChangeProperty(d.d, win_id, prop, atype, 32, 0, vals, len(atom_names))
        lib.XSync(d.d, 0)


def _set_wm_class(win_id, res_name, res_class):
    lib = x11._x()
    lib.XChangeProperty.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
        ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
    ]
    blob = (res_name + "\0" + res_class + "\0").encode("utf-8")
    with x11.Display() as d:
        prop = d.atom("WM_CLASS")
        stype = d.atom("STRING")
        buf = ctypes.create_string_buffer(blob, len(blob))
        lib.XChangeProperty(d.d, win_id, prop, stype, 8, 0, buf, len(blob))
        lib.XSync(d.d, 0)


def run_tests():
    # Persistent XWins connection and RandR monitor query + fallback
    xw1 = x11.cached_wins()
    xw2 = x11.cached_wins()
    t.ok(xw1 is not None and xw1.ok, "cached_wins() connects to hidden X server")
    t.ok(xw1 is xw2, "cached_wins() reuses single persistent connection")
    mons = xw1.monitors()
    t.ok(len(mons) >= 1 and mons[0][2] > 0 and mons[0][3] > 0, "XWins.monitors() returns RandR monitor(s)", mons)

    orig_xrr = x11._xrr
    orig_randr15 = xw1._randr15
    try:
        x11._xrr = lambda: None
        xw1._randr15 = False
        fb_mons = xw1.monitors()
        t.eq(fb_mons, [(0, 0, mons[0][2], mons[0][3])], "XWins.monitors() degrades cleanly without libXrandr")
    finally:
        x11._xrr = orig_xrr
        xw1._randr15 = orig_randr15

    mx, my, mw, mh = mons[0]

    # Guard against any subprocess calls during gameactive checks
    orig_run = subprocess.run
    orig_popen = subprocess.Popen
    forks = []

    def deny_run(*a, **kw):
        forks.append(("run", a))
        raise AssertionError("unexpected subprocess.run: %r" % (a,))

    def deny_popen(*a, **kw):
        forks.append(("popen", a))
        raise AssertionError("unexpected subprocess.Popen: %r" % (a,))

    subprocess.run = deny_run
    subprocess.Popen = deny_popen
    try:
        # 1. Normal window -> False
        normal = QWidget()
        normal.setWindowTitle("Normal")
        normal.resize(800, 600)
        normal.move(mx + 40, my + 40)
        normal.show()
        nid = int(normal.winId())
        x11.activate(nid)
        t.ok(until(lambda: x11.active_window() == nid), "normal window becomes active")
        t.eq(gameactive.active_window_fullscreen(), False, "normal 800x600 window -> False")
        t.eq(gameactive.is_game_in_front(max_age=0), False, "is_game_in_front False for normal window")

        # 2. _NET_WM_STATE_FULLSCREEN window -> True
        fs = QWidget()
        fs.setWindowTitle("Fullscreen")
        fs.showFullScreen()
        fsid = int(fs.winId())
        x11.activate(fsid)
        t.ok(until(lambda: x11.active_window() == fsid and xw1.atom("_NET_WM_STATE_FULLSCREEN") in xw1.cardinals(fsid, "_NET_WM_STATE")),
             "fullscreen window active with _NET_WM_STATE_FULLSCREEN")
        t.eq(gameactive.active_window_fullscreen(), True, "_NET_WM_STATE_FULLSCREEN window -> True")
        t.eq(gameactive.is_game_in_front(max_age=0), True, "is_game_in_front True for fullscreen window")
        fs.close()

        # 3. Borderless monitor-covering window -> True
        borderless = QWidget(None, Qt.WindowType.FramelessWindowHint)
        borderless.setWindowTitle("Borderless")
        borderless.setGeometry(mx, my, mw, mh)
        borderless.show()
        bid = int(borderless.winId())
        x11.activate(bid)
        t.ok(until(lambda: x11.active_window() == bid), "borderless monitor-covering window active")
        t.eq(gameactive.active_window_fullscreen(), True, "borderless monitor-covering window -> True")
        t.eq(gameactive.is_game_in_front(max_age=0), True, "is_game_in_front True for borderless fullscreen")

        # 4. Excluded WM_CLASS on monitor-covering window -> False
        _set_wm_class(bid, "nfua-desktop", "Nfua-desktop")
        t.eq(gameactive.active_window_fullscreen(), False, "excluded WM_CLASS ignored even when covering monitor")
        t.eq(gameactive.active_window_fullscreen(exclude_classes=()), True, "exclude_classes=() does not exclude it")
        _set_wm_class(bid, "game-bin", "GameBin")
        t.eq(gameactive.active_window_fullscreen(), True, "non-excluded WM_CLASS returns True again")

        # 5. _NET_WM_WINDOW_TYPE_DOCK / _DESKTOP covering monitor -> False
        dock = QWidget(None, Qt.WindowType.FramelessWindowHint)
        dock_id = int(dock.winId())
        _set_x_atom_prop(dock_id, "_NET_WM_WINDOW_TYPE", ["_NET_WM_WINDOW_TYPE_DOCK"])
        dock.setGeometry(mx, my, mw, mh)
        dock.show()
        x11.activate(dock_id)
        spin(200)
        if x11.active_window() == dock_id:
            t.eq(gameactive.active_window_fullscreen(), False, "_NET_WM_WINDOW_TYPE_DOCK ignored")
        else:
            # Even if WM refuses to focus dock, verify direct type check via a normal window mutated after map
            _set_x_atom_prop(bid, "_NET_WM_WINDOW_TYPE", ["_NET_WM_WINDOW_TYPE_DOCK"])
            t.eq(gameactive.active_window_fullscreen(), False, "_NET_WM_WINDOW_TYPE_DOCK ignored on active window")
        dock.close()

        _set_x_atom_prop(bid, "_NET_WM_WINDOW_TYPE", ["_NET_WM_WINDOW_TYPE_DESKTOP"])
        t.eq(gameactive.active_window_fullscreen(), False, "_NET_WM_WINDOW_TYPE_DESKTOP ignored on active window")
        borderless.close()

        # 6. Normal window active + Game Mode state file active -> True
        x11.activate(nid)
        t.ok(until(lambda: x11.active_window() == nid), "normal window active again")
        t.eq(gameactive.is_game_in_front(max_age=0), False, "normal window without Game Mode -> False")

        gm_path = gameactive.gamemode_state_path()
        t.ok(bool(gm_path), "gamemode_state_path resolved in hidden session", gm_path)
        os.makedirs(os.path.dirname(gm_path), mode=0o700, exist_ok=True)
        with open(gm_path, "w", encoding="utf-8") as f:
            json.dump({"on": True, "since": time.time()}, f)
        t.eq(gameactive.is_game_mode_active(), True, "is_game_mode_active True when state.json has on=True")
        t.eq(gameactive.is_game_in_front(max_age=0), True, "Game Mode state file triggers is_game_in_front=True")
        with open(gm_path, "w", encoding="utf-8") as f:
            json.dump({"on": False}, f)
        t.eq(gameactive.is_game_in_front(max_age=0), False, "Game Mode off + normal window -> False")
        normal.close()
    finally:
        subprocess.run = orig_run
        subprocess.Popen = orig_popen
        gameactive.close()
    t.eq(forks, [], "zero subprocesses spawned in hidden Xvfb gameactive test")


t.section(run_tests)
qt_exit(t)
