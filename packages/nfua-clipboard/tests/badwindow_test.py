#!/usr/bin/env python3
"""xutil.window_class() on a window that is gone (run through tests/all.sh on a private hidden
screen): the BadWindow error must not reach Xlib's default handler, which prints it and exits the
whole daemon (a copy while an excluded app was set and the focused window closed).

- a window destroyed before the read: [] and the process lives on;
- windows that vanish while they are read: a second process makes and destroys windows as fast as
  it can while this one reads their WM_CLASS; every answer is the class or [];
- the daemon's own path: _NET_ACTIVE_WINDOW names a window that is gone (no window manager here,
  so the root property is ours to set) and xutil.window_class(xutil.active_window()) is [].
Each case runs in a child process: without the fix the child dies with exit code 1."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not d.startswith(":") or int(d[1:].split(".")[0] or 0) < 100:
    sys.exit("FAIL not on a private hidden screen :100+ (DISPLAY=%r)" % d)

fails = 0


def check(name, ok, info=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + str(info)), flush=True)
    fails += 0 if ok else 1


MAKER = r'''
import ctypes, ctypes.util, random, sys, time
x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XCreateSimpleWindow.restype = ctypes.c_ulong
x.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 2 + [ctypes.c_uint] * 3 + [ctypes.c_ulong] * 2
x.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XInternAtom.restype = ctypes.c_ulong
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                              ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XFlush.argtypes = [ctypes.c_void_p]
dpy = x.XOpenDisplay(None)
root = x.XDefaultRootWindow(dpy)
cls = x.XInternAtom(dpy, b"WM_CLASS", 0)
mode, count = sys.argv[1], int(sys.argv[2])
val = b"vanish\0Vanish\0"
for i in range(count):
    w = x.XCreateSimpleWindow(dpy, root, 0, 0, 10, 10, 0, 0, 0)
    x.XChangeProperty(dpy, w, cls, 31, 8, 0, val, len(val))
    x.XSync(dpy, 0)
    print(w, flush=True)            # the reader may read it now
    if mode == "race":              # the reader says "now" just before it asks; the window is
        sys.stdin.readline()        # destroyed at once or a moment later: some reads find it,
        if random.random() < 0.5:   # others find it gone while they ask
            time.sleep(random.random() * 0.0002)
    x.XDestroyWindow(dpy, w)
    x.XSync(dpy, 0)
x.XSync(dpy, 0)
if mode == "active":
    a = x.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 0)
    ids = (ctypes.c_ulong * 1)(w)
    x.XChangeProperty(dpy, root, a, 33, 32, 0, ctypes.cast(ids, ctypes.c_char_p), 1)   # XA_WINDOW
    x.XSync(dpy, 0)
    print("active", flush=True)
'''

READER = r'''
import os, subprocess, sys
sys.path.insert(0, %r)
import xutil
mode, count = sys.argv[1], int(sys.argv[2])
maker = subprocess.Popen([sys.executable, "-c", %r, mode, str(count)], stdout=subprocess.PIPE,
                         stdin=subprocess.PIPE, text=True)
seen = {"class": 0, "empty": 0, "other": []}
for line in maker.stdout:
    line = line.strip()
    if line == "active":
        r = xutil.window_class(xutil.active_window())
        print("ACTIVE %%r" %% (r,), flush=True)
        continue
    if mode == "race":
        maker.stdin.write("now\n")
        maker.stdin.flush()
    r = xutil.window_class(int(line))
    if r == ["vanish", "vanish"]:
        seen["class"] += 1
    elif r == []:
        seen["empty"] += 1
    else:
        seen["other"].append(r)
maker.wait()
print("SEEN %%r" %% (seen,), flush=True)
print("ALIVE", flush=True)
''' % (ROOT, MAKER)


def child(mode, count):
    env = dict(os.environ)
    r = subprocess.run([sys.executable, "-c", READER, mode, str(count)], capture_output=True, text=True,
                       timeout=120, env=env)
    return r.returncode, r.stdout, r.stderr


rc, out, err = child("stale", 20)
check("a destroyed window: window_class() is [] and the process lives on",
      rc == 0 and "ALIVE" in out and "'empty': 20" in out, (rc, out[-300:], err[-300:]))
check("...and no X error is printed", "BadWindow" not in err and "X Error" not in err, err[-300:])

rc, out, err = child("race", 3000)
seen = next((ln for ln in out.splitlines() if ln.startswith("SEEN")), "")
check("windows that vanish while they are read (3000): the reader lives on",
      rc == 0 and "ALIVE" in out, (rc, out[-300:], err[-300:]))
check("...every answer is the class or []", "'other': []" in seen, seen)
print("     " + seen)

rc, out, err = child("active", 1)
check("the daemon's path: the active window is gone -> window_class(active_window()) == []",
      rc == 0 and "ACTIVE []" in out and "ALIVE" in out, (rc, out[-300:], err[-300:]))

print("badwindow: %d failed" % fails)
sys.exit(1 if fails else 0)
