"""Window commands for real on a private hidden screen with xfwm4 (never :0): two test apps with
their own WM_CLASS, then close / minimize / maximize / switch through the Executor."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from nfua_common import x11  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import actions  # noqa: E402
import catalog  # noqa: E402
import parse  # noqa: E402

t = Checks("voice x11")
assert os.environ.get("DISPLAY") not in ("", ":0", ":0.0"), "only on the hidden screen"
os.environ["NFUA_VOICE_TEST_REAL_X"] = "1"

WIN = r'''
import sys
from PyQt6.QtWidgets import QApplication, QWidget
app = QApplication(["%s"])
w = QWidget(); w.setWindowTitle(sys.argv[1]); w.resize(300, 200); w.show()
app.exec()
'''


def spawn(cls, title):
    return subprocess.Popen([sys.executable, "-c", WIN % cls, title], env=dict(os.environ, QT_QPA_PLATFORM="xcb", QT_LOGGING_RULES="qt.qpa.*=false"))


def wait(cond, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


procs = [spawn("voicetesta", "Alpha Window"), spawn("voicetestb", "Beta Window"), spawn("voicetesta", "Alpha Two")]
try:
    t.ok(wait(lambda: len(actions.list_windows()) >= 3), "three test windows are managed",
         [w.as_dict() for w in actions.list_windows()])
    apps = [catalog.App("voicetesta", "Alpha", ["voicetesta"], wm_class="voicetesta"),
            catalog.App("voicetestb", "Beta", ["voicetestb"], wm_class="voicetestb")]
    cat = catalog.Catalog(apps, {})

    def run(text):
        ex = actions.Executor()
        return ex.run(parse.plan(text, cat), cat)

    t.ok(actions.Executor().dry_run and actions.Executor().real_x, "programs stay a dry run; window requests are real here")

    # switch to Beta -> it becomes active
    r = run("Switch to Beta")
    beta = [w for w in actions.list_windows() if w.instance == "voicetestb"][0]
    t.ok(wait(lambda: x11.active_window() == beta.xid), "switch to beta -> beta is the active window", r)

    # maximize the active (beta) window
    run("Maximize the window")
    with x11.Display() as d:
        vert = d.atom("_NET_WM_STATE_MAXIMIZED_VERT")
        t.ok(wait(lambda: vert in d.cardinals(beta.xid, "_NET_WM_STATE")), "maximize -> _NET_WM_STATE maximized")
        run("Restore the window")
        t.ok(wait(lambda: vert not in d.cardinals(beta.xid, "_NET_WM_STATE")), "restore -> not maximized")
        run("Minimize")
        hidden = d.atom("_NET_WM_STATE_HIDDEN")
        t.ok(wait(lambda: hidden in d.cardinals(beta.xid, "_NET_WM_STATE")), "minimize -> hidden (iconic)")

    # step 1: desktop by number on the real (hidden) window manager
    with x11.Display() as d:
        ndesk = lambda: (d.cardinals(d.root, "_NET_NUMBER_OF_DESKTOPS") or [0])[0]  # noqa: E731
        cur = lambda: (d.cardinals(d.root, "_NET_CURRENT_DESKTOP") or [-1])[0]  # noqa: E731
        if ndesk() < 2:                                  # a fresh xfwm4 here has one: ask for two, as a pager does
            d.root_message("_NET_NUMBER_OF_DESKTOPS", d.root, [2])
            x11._x().XSync(d.d, 0)
        t.ok(wait(lambda: ndesk() >= 2), "the hidden xfwm4 has more than one desktop", ndesk())
        count = ndesk()
        r = run("Switch to desktop 2")
        t.ok(r["ok"] and wait(lambda: cur() == 1), "switch to desktop 2 -> the second desktop is shown", r)
        r = run("Desktop %d" % (count + 1))
        t.ok(not r["ok"] and "no desktop" in r["say"] and cur() == 1, "a desktop that does not exist: says so", r)
        run("Go to desktop 1")
        t.ok(wait(lambda: cur() == 0), "back to desktop 1")

    # step 4: snap, move to a desktop, keyboard layout - for real on the hidden xfwm4
    import ctypes

    def client_box(xid):
        lib = x11._x()
        with x11.Display() as d2:
            root, child = ctypes.c_ulong(), ctypes.c_ulong()
            x, y = ctypes.c_int(), ctypes.c_int()
            w, h, bw, depth = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
            lib.XGetGeometry(d2.d, ctypes.c_ulong(xid), ctypes.byref(root), ctypes.byref(x), ctypes.byref(y),
                             ctypes.byref(w), ctypes.byref(h), ctypes.byref(bw), ctypes.byref(depth))
            rx, ry = ctypes.c_int(), ctypes.c_int()
            lib.XTranslateCoordinates(d2.d, ctypes.c_ulong(xid), root, 0, 0, ctypes.byref(rx), ctypes.byref(ry),
                                      ctypes.byref(child))
            return rx.value, ry.value, w.value, h.value

    run("Switch to Beta")
    wait(lambda: x11.active_window() == beta.xid)
    ex = actions.Executor()
    area = ex.workarea()
    t.ok(area and area[2] > 100, "the work area is known", area)
    left, right, top, bottom = ex.frame_extents(beta.xid)
    r = run("Snap left")
    want_w = area[2] // 2 - left - right
    t.ok(r["ok"] and wait(lambda: abs(client_box(beta.xid)[2] - want_w) <= 2 and abs(client_box(beta.xid)[0] - area[0] - left) <= 2),
         "snap left -> the left half of the work area", (client_box(beta.xid), area, (left, right, top, bottom)))
    run("Snap right")
    t.ok(wait(lambda: abs(client_box(beta.xid)[0] - (area[0] + area[2] - area[2] // 2 + left)) <= 2),
         "snap right -> the right half", (client_box(beta.xid), area))
    with x11.Display() as d:
        r = run("Move this window to desktop 2")
        t.ok(r["ok"] and wait(lambda: (d.cardinals(beta.xid, "_NET_WM_DESKTOP") or [-1])[0] == 1),
             "move this window to desktop 2 -> its _NET_WM_DESKTOP is 1", r)
        d.root_message("_NET_WM_DESKTOP", beta.xid, [0, 2])         # back, for the checks below
        x11._x().XSync(d.d, 0)
        wait(lambda: (d.cardinals(beta.xid, "_NET_WM_DESKTOP") or [-1])[0] == 0)
    from nfua_common.testing import keys as tkeys
    tkeys.layouts("us,ua")

    def group():
        state = (ctypes.c_ubyte * 32)()
        with x11.Display() as d3:
            x11._x().XkbGetState(d3.d, 0x100, ctypes.byref(state))
        return state[0]

    tkeys.group(0)
    r = run("Switch the keyboard to Ukrainian")
    t.ok(r["ok"] and wait(lambda: group() == 1), "switch the keyboard to Ukrainian -> group 2 of us,ua", (r, group()))
    run("Switch layout")
    t.ok(wait(lambda: group() == 0), "switch layout -> the next one (back to us)", group())

    # close Alpha: both Alpha windows go, Beta stays
    r = run("Close Alpha")
    t.ok(r["ok"], "close alpha: ok", r)
    t.ok(wait(lambda: procs[0].poll() is not None and procs[2].poll() is not None), "both Alpha windows closed (their apps quit)")
    t.ok(procs[1].poll() is None, "Beta still runs")
    r = run("Close Alpha")
    t.ok(not r["ok"] and "isn't open" in r["say"], "closing it again: isn't open", r)
    # close this window with Beta active
    run("Switch to Beta")
    wait(lambda: x11.active_window() == beta.xid)
    run("Close this window")
    t.ok(wait(lambda: procs[1].poll() is not None), "close this window -> the active Beta closed")
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
            p.wait()

sys.exit(t.finish())
