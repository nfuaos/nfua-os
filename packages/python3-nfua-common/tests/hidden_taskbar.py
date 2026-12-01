#!/usr/bin/python3
"""nfua_common.taskbar (0.1.24) on a hidden screen with xfwm4: geometry(), workarea() and its
fallbacks, watch() in both flavours (GLib, Qt): missing folder, atomic replace, broken JSON, file
removed and back, folder removed and back, unchanged rewrite, close(); and no wake-ups while the
file is quiet (other files written next door)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import json
import os
import shutil
import subprocess
import sys
import time

from nfua_common.testing.check import Checks
from nfua_common import taskbar

t = Checks("taskbar")
W = os.environ["W"]
if not os.environ.get("XDG_RUNTIME_DIR", "").startswith(W):
    print("FAIL refusing: the runtime folder is not the sandbox's")
    sys.exit(2)

G1 = {"version": 1, "pid": 1, "scale": 2, "monitor": [0, 0, 3840, 2160], "edge": "bottom", "rect": [0, 2068, 3840, 92],
      "workarea": [0, 0, 3840, 2068], "popups_open": "up", "parts": {"start": [0, 2068, 104, 92]}, "future_key": {"x": 1}}
G2 = dict(G1, edge="left", rect=[0, 0, 120, 2160], workarea=[120, 0, 3720, 2160], popups_open="right",
          parts={"start": [0, 0, 120, 92], "search": [0, 92, 120, 92]})


def put(path, data):
    """As the taskbar writes it: a temp file in the same folder, then rename."""
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))
    os.replace(tmp, path)


# ---- geometry()
os.environ.pop(taskbar.ENV_FILE, None)
from nfua_common import legacy  # noqa: E402
t.eq(taskbar.geometry_file(), os.path.join(legacy.xdg_dir("runtime", "nfua/taskbar"), "geometry.json"),
     "the default path is $XDG_RUNTIME_DIR/nfua/taskbar/geometry.json (the taskbar's old folder while it is not moved)")
f0 = os.path.join(W, "g0", "geometry.json")
os.environ[taskbar.ENV_FILE] = f0
t.eq(taskbar.geometry_file(), f0, "NFUA_TASKBAR_GEOMETRY_FILE overrides the path")
t.eq(taskbar.geometry(), None, "no file: None (no taskbar)")
os.makedirs(os.path.dirname(f0))
for text, what in (("{broken", "broken JSON"), ("[1, 2]", "a list"), ('{"version": 2, "edge": "top"}', "version 2"), ("", "empty")):
    put(f0, text)
    t.eq(taskbar.geometry(), None, "%s: None" % what)
put(f0, G1)
t.eq(taskbar.geometry(), G1, "a good file: the dict, unknown keys kept")
t.eq((taskbar.edge(), taskbar.part("start"), taskbar.part("clock")), ("bottom", [0, 2068, 104, 92], None), "edge() / part()")
t.eq(taskbar.edge({}), "bottom", "edge() without a taskbar: bottom (today's)")

# ---- workarea() and its fallbacks
t.eq(taskbar.workarea(), [0, 0, 3840, 2068], "workarea(): the file's")
os.environ[taskbar.ENV_FILE] = os.path.join(W, "nothing", "geometry.json")
xp = subprocess.run(["xprop", "-root", "_NET_WORKAREA"], capture_output=True, text=True).stdout
want = [int(x) for x in xp.split("=")[1].replace(",", " ").split()][:4] if "=" in xp else None
t.ok(want is not None and taskbar.workarea() == want, "no file: _NET_WORKAREA of the hidden screen", (taskbar.workarea(), want))
r = subprocess.run([sys.executable, "-c", "from nfua_common import taskbar; print(taskbar.workarea())"], capture_output=True,
                   text=True, env={k: v for k, v in os.environ.items() if k != "DISPLAY"})
t.eq(r.stdout.strip(), "None", "no file, no display: None", r.stderr[-200:])
r = subprocess.run([sys.executable, "-c", "from nfua_common import taskbar\n"
                    "import subprocess\ntaskbar.x_workarea = lambda: None\nprint(taskbar.workarea())"],
                   capture_output=True, text=True, env=os.environ)
t.eq(r.stdout.strip(), "[0, 0, 3840, 2160]", "no file, no _NET_WORKAREA: the screen", r.stderr[-200:])


# ---- watch(), both flavours
def run_flavour(flavour, pump):
    base = os.path.join(W, "w-" + flavour)
    path = os.path.join(base, "run", "nfua-taskbar", "geometry.json")
    folder = os.path.dirname(path)
    got = []
    h = taskbar.watch(got.append, flavour=flavour, path=path)
    t.eq(h.flavour, flavour, "%s: the flavour asked for" % flavour)
    t.eq(h.watching, W, "%s: no folder yet: the nearest existing folder above is watched" % flavour)

    def step(what, action, want_calls, secs=1.0):
        before = len(got)
        action()
        end = time.time() + secs
        while time.time() < end and len(got) < before + len(want_calls):
            pump(0.05)
        pump(0.15)
        t.eq(got[before:], want_calls, "%s: %s" % (flavour, what))

    step("the folders appear (no file yet): nothing called", lambda: os.makedirs(folder), [])
    t.eq(h.watching, folder, "%s: then the taskbar's folder itself is watched" % flavour)
    step("the bar writes its file", lambda: put(path, G1), [G1])
    step("the same content again: not called", lambda: put(path, G1), [])
    step("moved to the left edge (atomic replace)", lambda: put(path, G2), [G2])
    step("broken JSON: None", lambda: put(path, "{oops"), [None])
    step("good again", lambda: put(path, G1), [G1])
    step("the taskbar quits (file removed): None", lambda: os.remove(path), [None])
    step("back", lambda: put(path, G2), [G2])

    def drop_folder():
        os.remove(path)
        os.rmdir(folder)
    step("the folder goes too: None", drop_folder, [None])
    step("folder and file back", lambda: (os.makedirs(folder), put(path, G1)), [G1], secs=2.0)
    # quiet: other files written next to the taskbar's folder and in the sandbox wake nothing
    noise = os.path.join(base, "run", "other-app")
    os.makedirs(noise)
    w0 = h.wakes
    end = time.time() + 2.0
    n = 0
    while time.time() < end:
        put(os.path.join(noise, "state.json"), {"n": n})
        put(os.path.join(W, "noise-%s.json" % flavour), {"n": n})
        n += 1
        pump(0.05)
    t.eq(h.wakes - w0, 0, "%s: 2 s of writes to other files: no wake-up (%d writes)" % (flavour, 2 * n))
    w0 = h.wakes
    pump(1.0)
    t.eq(h.wakes - w0, 0, "%s: a quiet second: no wake-up" % flavour)
    h.close()
    step("after close(): nothing called", lambda: put(path, G2), [])
    t.eq(h.ino.fd, -1, "%s: close() closed the inotify descriptor" % flavour)
    shutil.rmtree(base)


import gi  # noqa: E402
gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402
ctx = GLib.MainContext.default()


def glib_pump(secs):
    end = time.time() + secs
    while time.time() < end:
        if not ctx.iteration(False):
            time.sleep(0.01)


run_flavour("glib", glib_pump)

from PyQt6.QtCore import QCoreApplication, QEventLoop  # noqa: E402
app = QCoreApplication(sys.argv)


def qt_pump(secs):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.01)


h = taskbar.watch(lambda g: None, path=os.path.join(W, "auto", "geometry.json"))
t.eq(h.flavour, "qt", "with a Qt application running, the default flavour is Qt")
h.close()
run_flavour("qt", qt_pump)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
