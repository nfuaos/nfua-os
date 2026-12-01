#!/usr/bin/env python3
"""NFUA Cursors on a real X server: every shape of both themes becomes an X cursor (ARGB, the
busy ones animated) and is set on a window, with no X error. Runs only on the PRIVATE hidden
screen of nfua_hidden (:100 and up); refuses any other display. Reads the themes built by
test_build.py ($NFUA_CURSORS_WORK/build). The Unlicense: see LICENSE.
"""
import ctypes
import ctypes.util
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import build  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-cursors x")
WORK = os.environ.get("NFUA_CURSORS_WORK", "")
OUT = os.path.join(WORK, "build")
DATA = build.load_data()


def display_ok():
    m = re.fullmatch(r":(\d+)(\.\d+)?", os.environ.get("DISPLAY", ""))
    return bool(m) and int(m.group(1)) >= 100


def main():
    if not display_ok():
        t.ok(False, "runs on a private hidden screen (:100 and up)", os.environ.get("DISPLAY"))
        return t.finish()
    if not os.path.isdir(OUT):
        t.ok(False, "the themes were built first (%s)" % OUT)
        return t.finish()
    os.environ["XCURSOR_PATH"] = OUT
    x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
    xc = ctypes.CDLL(ctypes.util.find_library("Xcursor"))
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XCreateSimpleWindow.restype = ctypes.c_ulong
    x11.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                                        ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
    for f in ("XMapWindow", "XDefineCursor", "XFreeCursor", "XDestroyWindow"):
        getattr(x11, f).argtypes = [ctypes.c_void_p, ctypes.c_ulong] + ([ctypes.c_ulong] if f == "XDefineCursor" else [])
    x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    errors = []
    HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def on_error(_dpy, _ev):
        errors.append(1)
        return 0
    handler = HANDLER(on_error)
    x11.XSetErrorHandler(handler)
    xc.XcursorLibraryLoadImages.restype = ctypes.c_void_p
    xc.XcursorLibraryLoadImages.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    xc.XcursorImagesLoadCursor.restype = ctypes.c_ulong
    xc.XcursorImagesLoadCursor.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    xc.XcursorImagesDestroy.argtypes = [ctypes.c_void_p]
    xc.XcursorSupportsARGB.argtypes = [ctypes.c_void_p]
    xc.XcursorSupportsAnim.argtypes = [ctypes.c_void_p]

    dpy = x11.XOpenDisplay(None)
    t.ok(bool(dpy), "the hidden screen opens (%s)" % os.environ.get("DISPLAY"))
    if not dpy:
        return t.finish()
    t.ok(xc.XcursorSupportsARGB(dpy) and xc.XcursorSupportsAnim(dpy), "the screen takes colour and animated cursors")
    win = x11.XCreateSimpleWindow(dpy, x11.XDefaultRootWindow(dpy), 0, 0, 200, 200, 0, 0, 0xffffff)
    x11.XMapWindow(dpy, win)
    x11.XSync(dpy, 0)
    for variant in ("light", "dark"):
        theme = DATA["themes"][variant]["dir"]
        made, probs = 0, []
        for name in DATA["cursors"]:
            for size in (48, 64):
                imgs = xc.XcursorLibraryLoadImages(name.encode(), theme.encode(), size)
                if not imgs:
                    probs.append("%s@%d not found" % (name, size))
                    continue
                cur = xc.XcursorImagesLoadCursor(dpy, imgs)
                xc.XcursorImagesDestroy(imgs)
                if not cur:
                    probs.append("%s@%d: no cursor" % (name, size))
                    continue
                x11.XDefineCursor(dpy, win, cur)
                x11.XSync(dpy, 0)
                x11.XFreeCursor(dpy, cur)
                made += 1
        x11.XSync(dpy, 0)
        t.ok(not probs and not errors, "%s: %d X cursors made and set on a window, no X error" % (theme, made),
             (probs + ["%d X errors" % len(errors)])[:5])
    x11.XDestroyWindow(dpy, win)
    x11.XCloseDisplay(dpy)
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
