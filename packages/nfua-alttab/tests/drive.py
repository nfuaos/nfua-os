#!/usr/bin/env python3
"""Drives the switcher on the private hidden screen (run through the shared harness
nfua_common/testing, see all.sh).

Keys go through nfua_common.testing.keys (XTest, the harness's own Xvfb only); the mouse is
faked with XTest on the same PRIVATE display (this refuses :0). The windows are dummy windows
(fakewin.py). install.py / --undo run against the sandbox's own xfconf.
  drive.py [--only name,name]     sections: see SECTIONS at the bottom
"""
import ctypes
import ctypes.util
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import x as xmod  # noqa: E402
from nfua_common import restart as wrestart  # noqa: E402
from nfua_common import x11  # noqa: E402
from nfua_common.testing import keys, mouse  # noqa: E402

DISPLAY = os.environ.get("DISPLAY", "")
if DISPLAY in ("", ":0", ":0.0") or not os.environ.get("NFUA_COMMON_RESTART_TEST") \
        or os.environ.get("NFUA_HIDDEN_DISPLAY") != DISPLAY:
    sys.exit("drive.py: only on a private test display (use tests/all.sh)")
W = os.environ["W"]
COMPOSITOR = x11.compositor_running()           # all.sh's second pass: harness --compositor
os.environ.setdefault("NFUA_ALTTAB_STATE_DIR", os.path.join(W, "atstate"))
os.environ.setdefault("NFUA_ALTTAB_CONFIG", os.path.join(W, "atcfg", "config.json"))
os.environ.setdefault("NFUA_ALTTAB_LOG", os.path.join(W, "alttab.log"))
os.environ["NFUA_ALTTAB_BIN_DIR"] = os.path.join(W, "bin")
PY = sys.executable
CLI = os.path.join(ROOT, "nfua_alttab.py")
import oldnames  # noqa: E402
if oldnames.old_name() is None:
    _apps_dir = os.path.join(W, "legacy-apps")
    _shell_dir = os.path.join(_apps_dir, "nfua-shell")
    os.makedirs(_shell_dir, exist_ok=True)
    with open(os.path.join(_shell_dir, "legacy-names.txt"), "w", encoding="utf-8") as _f:
        _f.write("folder nfua-alttab legacyalttab\n")
    os.environ["NFUA_APPS_DIR"] = _apps_dir
OLD = oldnames.old_name() or "legacyalttab"         # the legacy name under test
OLD_ENV_CONFIG = (oldnames.old_env_prefix() or OLD.upper()) + "_CONFIG"
OLD_CLI = os.path.join(ROOT, OLD + ".py")         # the legacy stub path (removed in Phase 4)
INSTALL = os.path.join(ROOT, "install.py")

X = xmod.X()
keys.layouts("us,ua")                             # as the real session; US active
K = {"Tab": X.keycode(xmod.XK["Tab"])}            # for the grab checks below
passed, failed = 0, []
procs = []


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
        print("PASS %s" % name, flush=True)
    else:
        failed.append(name)
        print("FAIL %s %s" % (name, detail), flush=True)


def key(name, press):
    if press:
        keys.hold(name)
    else:
        keys.release(name)
    X.sync()


def tab_down_now():
    """Tab down as one bare event (keys.down: no pause), for the latency measurement."""
    keys.down("Tab")


def tap(name, pause=0.03):
    keys.press(name, step=0.01)
    X.sync()
    time.sleep(pause)


def pointer(px, py):
    mouse.move(int(px), int(py), settle=0.08)


def click(button=1):
    mouse.down(button)
    time.sleep(0.03)
    mouse.up(button)
    time.sleep(0.1)


def release_all():
    for n in ("Tab", "Shift_L", "Control_L", "Alt_L"):
        key(n, False)


def ask(cmd):
    r = subprocess.run([PY, "-c", "import sys,json; sys.path.insert(0,%r); import nfua_alttab as w; "
                        "print(json.dumps(w.ask(%r)))" % (ROOT, cmd)], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def state():
    return ask("state") or {}


def status():
    return ask("status") or {}


def wait(cond, timeout=3.0, step=0.02):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


def active():
    got = X.longs(X.root, "_NET_ACTIVE_WINDOW")
    return got[0] if got else 0


def activate(xid):
    X.root_message("_NET_ACTIVE_WINDOW", xid, [2, 0, 0])
    wait(lambda: active() == xid, 2)
    time.sleep(0.05)


def minimize(xid):
    X.root_message("WM_CHANGE_STATE", xid, [3])
    hidden = X.atom("_NET_WM_STATE_HIDDEN")
    wait(lambda: hidden in X.longs(xid, "_NET_WM_STATE"), 2)


def is_minimized(xid):
    return X.atom("_NET_WM_STATE_HIDDEN") in X.longs(xid, "_NET_WM_STATE")


def clients():
    return X.longs(X.root, "_NET_CLIENT_LIST", 8192)


def log_text():
    try:
        with open(os.environ["NFUA_ALTTAB_LOG"], errors="replace") as f:
            return f.read()
    except OSError:
        return ""


_MONITORS = []


class _MonitorInfo(ctypes.Structure):           # XRRMonitorInfo (the test's own copy)
    _fields_ = [("name", ctypes.c_ulong), ("primary", ctypes.c_int), ("automatic", ctypes.c_int),
                ("noutput", ctypes.c_int), ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int),
                ("height", ctypes.c_int), ("mwidth", ctypes.c_int), ("mheight", ctypes.c_int),
                ("outputs", ctypes.c_void_p)]


def set_monitors(rects):
    """RandR 1.5 monitors on the hidden screen (as two outputs side by side), made on this test's
    own X connection: the X server drops them when it closes. [] deletes the ones made here.
    Returns the monitors the server lists now."""
    xrr = ctypes.CDLL(ctypes.util.find_library("Xrandr") or "libXrandr.so.2")
    P = ctypes.POINTER(_MonitorInfo)
    xrr.XRRAllocateMonitor.restype, xrr.XRRAllocateMonitor.argtypes = P, [ctypes.c_void_p, ctypes.c_int]
    xrr.XRRSetMonitor.argtypes = [ctypes.c_void_p, ctypes.c_ulong, P]
    xrr.XRRDeleteMonitor.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    xrr.XRRGetMonitors.restype = P
    xrr.XRRGetMonitors.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    xrr.XRRFreeMonitors.argtypes = [P]
    while _MONITORS:
        xrr.XRRDeleteMonitor(X.d, X.root, _MONITORS.pop())
    X.sync()
    for i, (mx, my, mw, mh) in enumerate(rects):
        m = xrr.XRRAllocateMonitor(X.d, 0)
        m.contents.name, m.contents.x, m.contents.y = X.atom("TEST-%d" % i), mx, my
        m.contents.width, m.contents.height, m.contents.mwidth, m.contents.mheight = mw, mh, mw // 4, mh // 4
        xrr.XRRSetMonitor(X.d, X.root, m)
        _MONITORS.append(m.contents.name)
        xmod._x.XFree(m)
    X.sync()
    n = ctypes.c_int()
    m = xrr.XRRGetMonitors(X.d, X.root, 1, ctypes.byref(n))
    out = [(m[i].x, m[i].y, m[i].width, m[i].height) for i in range(n.value)] if m else []
    if m:
        xrr.XRRFreeMonitors(m)
    return out


def fakewin(n, *extra):
    p = subprocess.Popen([PY, os.path.join(HERE, "fakewin.py"), str(n)] + list(extra), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    procs.append(p)
    xids = []
    for line in p.stdout:
        if line.startswith("xid"):
            xids.append(int(line.split()[2]))
        if line.strip() == "ready":
            break
    wait(lambda: all(i in clients() for i in xids), 5)
    time.sleep(0.3)
    return p, xids


def stop(p):
    try:
        p.stdin.write("quit\n")
        p.stdin.close()
        p.wait(5)
    except Exception:                              # noqa: BLE001
        p.kill()
    if p in procs:
        procs.remove(p)


def daemon_pid():
    return (ask("ping") or {}).get("pid")


def set_config(**kv):
    p = os.environ["NFUA_ALTTAB_CONFIG"]
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(kv, f)
    ask("reload")
    wait(lambda: status().get("grab"), 5)


def open_panel(shift=False, ctrl=False):
    """Alt(+Shift/Ctrl) down, Tab tapped, Alt kept down; waits until the panel shows."""
    if ctrl:
        key("Control_L", True)
    key("Alt_L", True)
    if shift:
        key("Shift_L", True)
    time.sleep(0.02)
    tap("Tab")
    if shift:
        key("Shift_L", False)
    return wait(lambda: state().get("shown"), 3)


def cpu_ticks(pid):
    with open("/proc/%d/stat" % pid) as f:
        parts = f.read().rsplit(")", 1)[1].split()
    return int(parts[11]) + int(parts[12])


def ctx_switches(pid):
    n = 0
    with open("/proc/%d/status" % pid) as f:
        for line in f:
            if "ctxt_switches" in line:
                n += int(line.split()[1])
    return n


def xq(*args):
    r = subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts"] + list(args), capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def pixel(px, py):
    """One pixel of the PRIVATE test screen (r, g, b)."""
    img = xmod._x.XGetImage(X.d, X.root, int(px), int(py), 1, 1, 0xFFFFFFFF, 2)
    v = ctypes.string_at(img.contents.data, 4)
    xmod._x.XDestroyImage(img)
    return v[2], v[1], v[0]


def tile_colour(png, box, panel):
    """Middle colour of a tile's picture in a panel PNG (r, g, b 0..1)."""
    import cairo
    s = cairo.ImageSurface.create_from_png(png)
    data, stride = s.get_data(), s.get_stride()
    px = int(box[0] - panel[0] + box[2] * 0.75)
    py = int(box[1] - panel[1] + box[3] * 0.75)
    o = py * stride + px * 4
    return data[o + 2] / 255, data[o + 1] / 255, data[o] / 255


COLOURS = [(0.80, 0.20, 0.20), (0.20, 0.60, 0.20), (0.20, 0.35, 0.80), (0.80, 0.60, 0.10), (0.55, 0.25, 0.70),
           (0.10, 0.60, 0.65), (0.85, 0.40, 0.10), (0.45, 0.45, 0.45)]


def close_to(c, want, tol=0.06):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


# ================================================================================ sections
BASE = {}
DKEYS = {}                                         # the Win+Ctrl keys seeded before install


def sec_install():
    print("install")
    rc0, before_fwd = xq("-p", "/xfwm4/custom/<Alt>Tab")
    rc1, before_rev = xq("-p", "/xfwm4/custom/<Alt><Shift>Tab")
    BASE["before"] = (before_fwd, before_rev)
    check("sandbox xfwm4 has its own Alt+Tab bound first", rc0 == 0 and before_fwd == "cycle_windows_key", before_fwd)
    rc_super, super_before = xq("-p", "/xfwm4/custom/<Super>Tab")
    # the live state before the rename's install: the old command link and autostart entry
    old_link = os.path.join(W, "bin", OLD)
    old_auto = os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", OLD + ".desktop")
    os.makedirs(os.path.dirname(old_link), exist_ok=True)
    os.makedirs(os.path.dirname(old_auto), exist_ok=True)
    if not os.path.lexists(old_link):
        os.symlink(OLD_CLI, old_link)
    with open(old_auto, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Task switcher (Alt+Tab)\n"
                "Exec=/usr/bin/python3 %s --start\nNoDisplay=true\n" % OLD_CLI)
    # the Win+Ctrl desktop keys as the hotkey lines wrote them (old command) + one that is not ours
    dkeys = {"/commands/custom/<Primary><Super>d": old_link + " --desktop new",
             "/commands/custom/<Primary><Super>Left": "/usr/bin/true --somebody-else"}
    for prop, value in dkeys.items():
        xq("-p", prop, "-n", "-t", "string", "-s", value)
    DKEYS.update(dkeys)                            # (BASE is cleared by later sections)
    r = subprocess.run([PY, INSTALL], capture_output=True, text=True)
    check("install.py exits 0", r.returncode == 0, r.stdout + r.stderr)
    check("install: Win+Ctrl+D now runs nfua-alttab (old command moved, arguments kept)",
          xq("-p", "/commands/custom/<Primary><Super>d") == (0, os.path.join(W, "bin", "nfua-alttab") + " --desktop new"),
          str(xq("-p", "/commands/custom/<Primary><Super>d")))
    check("install: a desktop key running another program is left alone",
          xq("-p", "/commands/custom/<Primary><Super>Left") == (0, "/usr/bin/true --somebody-else"))
    check("install: a desktop key that does not exist is not made", xq("-p", "/commands/custom/<Primary><Super>F4")[0] != 0)
    env = {k: v for k, v in os.environ.items() if not k.endswith("ALTTAB_STATE_DIR")}
    r2 = subprocess.run([PY, "-c", "import sys; sys.path.insert(0, %r); import install; p = install.paths(); "
                         "print(p['backup']); print(p['keys_backup'])" % ROOT], capture_output=True, text=True, env=env)
    check("install: saved values never go into the repo folder (state folder of the HOME)",
          r2.returncode == 0 and len(r2.stdout.split()) == 2 and all(
              not os.path.realpath(x).startswith(os.path.realpath(ROOT) + os.sep)
              and "/nfua/alttab/" in x for x in r2.stdout.split()), r2.stdout + r2.stderr)
    check("rename: the new command link leads to nfua_alttab.py",
          os.path.realpath(os.path.join(W, "bin", "nfua-alttab")) == os.path.realpath(CLI))
    check("rename: no link of the old name is made or changed (an old one is left alone)",
          os.path.islink(old_link) and os.path.realpath(old_link) == os.path.realpath(OLD_CLI))
    check("rename: the old autostart entry is replaced by the new one", not os.path.exists(old_auto)
          and CLI in open(os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", "nfua-alttab.desktop")).read())
    check("xfwm4 Alt+Tab binding cleared", xq("-p", "/xfwm4/custom/<Alt>Tab")[0] != 0)
    check("xfwm4 Alt+Shift+Tab binding cleared", xq("-p", "/xfwm4/custom/<Alt><Shift>Tab")[0] != 0)
    check("Super+Tab untouched", xq("-p", "/xfwm4/custom/<Super>Tab") == (rc_super, super_before))
    b = json.load(open(os.path.join(os.environ["NFUA_ALTTAB_STATE_DIR"], "xfconf-before.json")))
    check("backup file holds the old values", b["props"].get("/xfwm4/custom/<Alt>Tab") == before_fwd
          and b["props"].get("/xfwm4/custom/<Alt><Shift>Tab") == before_rev, str(b))
    check("link and autostart entry made", os.path.islink(os.path.join(W, "bin", "nfua-alttab"))
          and os.path.exists(os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", "nfua-alttab.desktop")))
    st = status()
    check("daemon runs and holds Alt+Tab", bool(st.get("grab")), str(st)[:200])
    check("sticky Ctrl+Alt+Tab grabbed", bool(st.get("sticky_grab")))
    check("live pictures available (Composite + Damage)", bool(st.get("live_thumbnails")))
    r = subprocess.run([PY, CLI, "--status"], capture_output=True, text=True)
    check("--status prints JSON with a pid", r.returncode == 0 and json.loads(r.stdout).get("pid") == st.get("pid"))
    js = json.loads(r.stdout) if r.returncode == 0 else {}
    check("--status: theme always dark, no theme_wanted", js.get("theme") == "dark" and "theme_wanted" not in js, str(js.get("theme")))


def base_windows():
    if "xids" not in BASE:
        BASE["proc"], BASE["xids"] = fakewin(4, "--size", "1600x1000")
        for xid in BASE["xids"]:
            activate(xid)
    return BASE["xids"]


def sec_quicktap():
    print("quick tap")
    a, b, c, d = base_windows()
    activate(c)
    activate(d)
    shown0 = status()["stats"]["shown"]
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("quick tap switches to the previous window", wait(lambda: active() == c, 2), "%#x" % active())
    time.sleep(0.25)
    st = status()
    check("panel never shown on a quick tap", st["stats"]["shown"] == shown0 and not st["open"])
    check("nothing was redirected", st["redirected_now"] == 0)
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("second quick tap goes back", wait(lambda: active() == d, 2))
    key("Alt_L", True)
    tap("Tab", 0.01)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("two quick Tabs reach the third most recent window", wait(lambda: active() == b, 2), "%#x" % active())
    time.sleep(0.2)


def sec_stepping():
    print("stepping")
    a, b, c, d = base_windows()
    for xid in (a, b, c, d):
        activate(xid)
    check("panel shows while Alt is held", open_panel())
    s = state()
    order = [w["xid"] for w in s["wins"]]
    check("tiles are most recently used first", order[:4] == [d, c, b, a], str([hex(i) for i in order]))
    check("second tile selected at first", s["sel"] == 1)
    check("keyboard grabbed", s["grabbed"])
    tap("Tab")
    check("Tab steps forward", state()["sel"] == 2)
    key("Shift_L", True)
    tap("Tab")
    key("Shift_L", False)
    check("Shift+Tab steps back", state()["sel"] == 1)
    tap("Right")
    tap("Right")
    check("Right arrow moves", state()["sel"] == 3)
    tap("Right")
    check("wraps at the end", state()["sel"] == 0)
    tap("Left")
    check("Left arrow wraps back", state()["sel"] == 3)
    tap("Home")
    check("Home = first", state()["sel"] == 0)
    tap("End")
    check("End = last", state()["sel"] == 3)
    tap("Left")
    wait(lambda: len(state().get("watched", [])) == 4, 3)
    check("all 4 windows watched while open", len(state()["watched"]) == 4, str(state().get("watched")))
    key("Alt_L", False)
    check("releasing Alt switches to the selected window", wait(lambda: active() == b, 2), "%#x" % active())
    st = wait(lambda: (lambda v: v if not v.get("open") else None)(status()), 2) or {}
    check("panel closed, nothing left redirected", st.get("redirected_now") == 0 and not st.get("open"))
    # Alt+Shift+Tab opens backwards
    check("Alt+Shift+Tab opens", open_panel(shift=True))
    check("... on the last tile", state()["sel"] == 3)
    tap("Escape")
    check("Esc cancels", wait(lambda: not state().get("open"), 2) and active() == b)
    key("Alt_L", False)
    time.sleep(0.1)
    check("Esc left the window in front alone", active() == b)


def sec_mouse():
    print("mouse: hover, close button, middle click, click")
    base_windows()
    p, extra = fakewin(3, "--prefix", "Extra", "--size", "1200x800")
    n0 = len([c for c in clients()])
    check("panel shows", open_panel())
    s = state()
    n = len(s["tiles"])
    t = s["tiles"][2]
    pointer(t["box"][0] + t["box"][2] / 2, t["box"][1] + t["box"][3] / 2)
    check("hover marks the tile, close button not hot", state()["hover"] == [2, False], str(state()["hover"]))
    check("hover does not change the selection", state()["sel"] == s["sel"])
    c = t["close"]
    pointer(c[0] + c[2] / 2, c[1] + c[3] / 2)
    check("pointer on the X makes it hot", state()["hover"] == [2, True], str(state()["hover"]))
    victim = s["wins"][2]["xid"]
    click(1)
    check("click on X closes that window", wait(lambda: victim not in clients(), 3))
    s2 = wait(lambda: (lambda v: v if len(v.get("tiles", [])) == n - 1 else None)(state()), 3) or {}
    check("grid re-flows with one tile less", len(s2.get("tiles", [])) == n - 1 and s2.get("shown"))
    check("the tiles moved up (layout changed)", s2 and [t["box"] for t in s2["tiles"]] != [t["box"] for t in s["tiles"]][:n - 1])
    check("selection stays on the same window", s2 and s2["wins"][s2["sel"]]["xid"] == s["wins"][s["sel"]]["xid"])
    t = s2["tiles"][0]
    victim = s2["wins"][0]["xid"]
    pointer(t["box"][0] + t["box"][2] / 2, t["box"][1] + t["box"][3] / 2)
    click(2)
    check("middle click closes the window", wait(lambda: victim not in clients(), 3))
    s3 = wait(lambda: (lambda v: v if len(v.get("tiles", [])) == n - 2 else None)(state()), 3) or {}
    check("grid re-flowed again", len(s3.get("tiles", [])) == n - 2)
    victim = s3["wins"][s3["sel"]]["xid"]
    tap("Delete")
    check("Delete closes the selected window", wait(lambda: victim not in clients(), 3))
    s4 = wait(lambda: (lambda v: v if len(v.get("tiles", [])) == n - 3 else None)(state()), 3) or {}
    check("a selection remains after Delete", s4 and 0 <= s4["sel"] < len(s4["wins"]))
    last = len(s4["tiles"]) - 1
    t = s4["tiles"][last]
    target = s4["wins"][last]["xid"]
    pointer(t["box"][0] + t["box"][2] / 2, t["box"][1] + t["box"][3] / 2)
    click(1)
    check("click on a tile switches to it", wait(lambda: active() == target, 2), "%#x" % active())
    check("panel closed by the click", wait(lambda: not state().get("open"), 2))
    key("Alt_L", False)
    pointer(5, 5)
    BASE.pop("xids", None)                         # some base windows may be gone now
    for q in list(procs):
        stop(q)
    BASE.pop("proc", None)
    wait(lambda: len(clients()) == 0, 3)
    del n0


def sec_minimized():
    print("minimized windows")
    a, b, c, d = base_windows()
    for xid in (a, b, c, d):
        activate(xid)
    activate(b)
    wait(lambda: b in state().get("cached", []), 3)          # snapshot after 0.5 s in front
    check("a window in front for a moment gets a snapshot", b in state()["cached"])
    minimize(b)
    check("window is minimized", is_minimized(b))
    time.sleep(0.2)
    check("panel shows", open_panel())
    s = state()
    row = [w for w in s["wins"] if w["xid"] == b]
    check("minimized window has a tile", bool(row) and row[0]["minimized"])
    check("minimized window is not redirected", b not in state()["watched"])
    i = [w["xid"] for w in s["wins"]].index(b)
    png = os.path.join(W, "min.png")
    ask("shot " + png)
    col = tile_colour(png, s["tiles"][i]["box"], s["panel"])
    check("its tile shows the earlier picture (window colour)", close_to(col, COLOURS[1]), str(col))
    while state()["sel"] != i:
        tap("Tab")
    key("Alt_L", False)
    check("selecting it restores and activates it", wait(lambda: active() == b and not is_minimized(b), 3))
    # a window that never had a picture: big icon on the empty box
    p, (e,) = fakewin(1, "--prefix", "Never", "--size", "800x600")
    minimize(e)
    ask("reload")
    time.sleep(0.1)
    cached = state()["cached"]
    if e in cached:                                # it was in front long enough: fine, also valid
        check("(new window got a snapshot before minimizing)", True)
    else:
        check("panel shows", open_panel())
        s = state()
        i = [w["xid"] for w in s["wins"]].index(e)
        ask("shot " + png)
        col = tile_colour(png, s["tiles"][i]["box"], s["panel"])
        check("no picture yet: plain box with the app icon", close_to(col, (0.17, 0.17, 0.17), 0.03), str(col))
        tap("Escape")
        key("Alt_L", False)
    stop(p)


def sec_live():
    print("pictures: covered windows, live refresh")
    for q in list(procs):
        stop(q)
    BASE.clear()
    p, xids = fakewin(5, "--size", "1800x1100", "--animate", "1")
    for xid in xids:
        activate(xid)                              # all stacked on each other: only the last is visible
    time.sleep(0.2)
    check("panel shows", open_panel())
    wait(lambda: len(state().get("watched", [])) == 5 and state().get("queue") == 0, 4)
    time.sleep(0.8)
    s = state()
    png1, png2 = os.path.join(W, "live1.png"), os.path.join(W, "live2.png")
    ask("shot " + png1)
    ok = True
    detail = []
    for i, w in enumerate(s["wins"]):
        n = xids.index(w["xid"])
        col = tile_colour(png1, s["tiles"][i]["box"], s["panel"])
        detail.append((n, tuple(round(v, 2) for v in col)))
        ok = ok and close_to(col, COLOURS[n])
    check("every tile shows its OWN window, also the covered ones", ok, str(detail))
    time.sleep(0.5)
    ask("shot " + png2)
    import cairo
    a, b = cairo.ImageSurface.create_from_png(png1), cairo.ImageSurface.create_from_png(png2)
    i = [w["xid"] for w in s["wins"]].index(xids[0])
    box, panel = s["tiles"][i]["box"], s["panel"]
    stride = a.get_stride()
    da, db = bytes(a.get_data()), bytes(b.get_data())
    y0, x0 = int(box[1] - panel[1]), int(box[0] - panel[0])
    region_a = b"".join(da[(y0 + r) * stride + x0 * 4:(y0 + r) * stride + (x0 + int(box[2])) * 4] for r in range(int(box[3])))
    region_b = b"".join(db[(y0 + r) * stride + x0 * 4:(y0 + r) * stride + (x0 + int(box[2])) * 4] for r in range(int(box[3])))
    check("the animated window's picture changes while the panel is open", region_a != region_b)
    j = [w["xid"] for w in s["wins"]].index(xids[3])
    box = s["tiles"][j]["box"]
    region_a = b"".join(da[(int(box[1] - panel[1]) + r) * stride + int(box[0] - panel[0]) * 4:
                           (int(box[1] - panel[1]) + r) * stride + int(box[0] - panel[0] + box[2]) * 4] for r in range(int(box[3])))
    region_b = b"".join(db[(int(box[1] - panel[1]) + r) * stride + int(box[0] - panel[0]) * 4:
                           (int(box[1] - panel[1]) + r) * stride + int(box[0] - panel[0] + box[2]) * 4] for r in range(int(box[3])))
    check("a still window's tile stays the same", region_a == region_b)
    pid = daemon_pid()
    c0, t0 = cpu_ticks(pid), time.time()
    time.sleep(3)
    cpu_open = (cpu_ticks(pid) - c0) / os.sysconf("SC_CLK_TCK") / (time.time() - t0) * 100
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    st = status()
    print("  info daemon CPU with the panel open (1 animated + 4 still windows, software X): %.1f %%" % cpu_open)
    print("  info captures %s in %s ms open, %.1f ms total capture time"
          % (st["last"].get("captures"), st["last"].get("open_ms"), st["last"].get("capture_ms_total", 0)))
    check("captures happened and stayed under a third of the time",
          st["last"].get("captures", 0) > 5 and st["last"]["capture_ms_total"] < st["last"]["open_ms"] * 0.34, str(st["last"]))
    check("everything un-redirected after closing", st["redirected_now"] == 0)
    stop(p)


def sec_many():
    print("many windows, timing")
    for q in list(procs):
        stop(q)
    BASE.clear()
    set_config(show_delay_ms=0)
    p, xids = fakewin(15, "--size", "3000x1800")
    times = []
    for _ in range(5):
        check("panel shows (15 windows)", open_panel()) if not times else open_panel()
        wait(lambda: status()["last"].get("windows") == 15 and status()["shown"], 2)
        time.sleep(0.4)
        times.append(status()["last"])
        tap("Escape")
        key("Alt_L", False)
        wait(lambda: not state().get("open"), 2)
        time.sleep(0.2)
    work = sorted(t["work_ms"] for t in times)
    print("  info 15 windows, key press -> panel on screen (no delay): %s ms, median %.1f ms"
          % ([t["work_ms"] for t in times], work[2]))
    check("15 windows: panel up in under 50 ms of work (median)", work[2] < 50, str(work))
    # the same from outside: fake key press -> the panel's pixels are on the (private) screen
    open_panel()
    px, py = state()["panel"][0] + 8, state()["panel"][1] + 8
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    outside = []
    for _ in range(7):
        time.sleep(0.3)
        key("Alt_L", True)
        time.sleep(0.05)
        t0 = time.perf_counter()
        tab_down_now()                             # one event, no pause: the clock starts here
        while pixel(px, py) != (28, 28, 28) and time.perf_counter() - t0 < 1:
            pass
        outside.append((time.perf_counter() - t0) * 1000)
        key("Tab", False)
        tap("Escape")
        key("Alt_L", False)
        wait(lambda: not state().get("open"), 2)
    outside.sort()
    print("  info 15 windows, measured from outside (fake key -> panel pixels on screen): median %.1f ms, worst %.1f ms"
          % (outside[3], outside[-1]))
    check("15 windows: key press to panel on screen under 50 ms (median, measured from outside)", outside[3] < 50, str(outside))
    q, more = fakewin(45, "--size", "1000x700", "--prefix", "Many")
    check("panel shows (60 windows)", open_panel())
    time.sleep(0.5)
    s = state()
    check("60 tiles", len(s["tiles"]) == 60, str(len(s.get("tiles", []))))
    rows = max(t["row"] for t in s["tiles"]) + 1
    check("rows wrap", rows > 1)
    check("pictures shrank", s["thumb_h"] < 360, str(s["thumb_h"]))
    check("panel fits the screen", s["panel"][2] <= 3840 * 0.9 + 1 and s["panel"][3] <= 2160 * 0.9 + 1
          and s["panel"][0] >= 0 and s["panel"][1] >= 0, str(s["panel"]))
    check("panel is centred", abs((s["panel"][0] * 2 + s["panel"][2]) - 3840) <= 4
          and abs((s["panel"][1] * 2 + s["panel"][3]) - 2160) <= 4, str(s["panel"]))
    tap("Home")
    tap("Down")
    s2 = state()
    check("Down moves one row down", s2["tiles"][s2["sel"]]["row"] == 1, str(s2["sel"]))
    tap("Up")
    check("Up moves back to the first row", state()["tiles"][state()["sel"]]["row"] == 0)
    tap("Up")
    check("Up from the first row wraps to the last", state()["tiles"][state()["sel"]]["row"] == rows - 1)
    ask("shot " + os.path.join(W, "many.png"))
    print("  info 60 windows: work %.1f ms" % status()["last"]["work_ms"])
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    stop(q)
    stop(p)
    set_config()


def sec_filter():
    print("which windows get a tile")
    for q in list(procs):
        stop(q)
    BASE.clear()
    p, xids = fakewin(3, "--skip", "1", "--size", "900x600")
    check("panel shows", open_panel())
    s = state()
    ids = [w["xid"] for w in s["wins"]]
    check("skip-taskbar window has no tile", xids[2] not in ids and xids[0] in ids and xids[1] in ids, str(ids))
    check("titles are the window titles", sorted(w["title"] for w in s["wins"]) == ["Window 1", "Window 2"])
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    stop(p)
    wait(lambda: len(clients()) == 0, 3)
    time.sleep(0.2)
    key("Alt_L", True)
    tap("Tab")
    time.sleep(0.3)
    check("no windows: Alt+Tab does nothing", not state().get("open"))
    key("Alt_L", False)


def sec_fullscreen():
    print("fullscreen windows are left alone")
    for q in list(procs):
        stop(q)
    BASE.clear()
    p, xids = fakewin(3, "--size", "1400x900")
    for xid in xids:
        activate(xid)
    full = xids[2]
    X.root_message("_NET_WM_STATE", full, [1, X.atom("_NET_WM_STATE_FULLSCREEN"), 0, 2])
    wait(lambda: X.atom("_NET_WM_STATE_FULLSCREEN") in X.longs(full, "_NET_WM_STATE"), 2)
    time.sleep(0.8)
    check("no snapshot is taken of a fullscreen window while closed", full not in state()["cached"], str(state()["cached"]))
    check("panel shows", open_panel())
    wait(lambda: len(state().get("watched", [])) == 2 and state().get("queue") == 0, 3)
    time.sleep(0.3)
    s = state()
    check("the fullscreen window is never redirected", full not in s["watched"] and len(s["watched"]) == 2, str(s["watched"]))
    png = os.path.join(W, "full.png")
    ask("shot " + png)
    i = [w["xid"] for w in s["wins"]].index(full)
    col = tile_colour(png, s["tiles"][i]["box"], s["panel"])
    check("in front: its tile shows it (read once from the screen)", close_to(col, COLOURS[2]), str(col))
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    stop(p)
    # two monitors: a borderless window covering only the right one is a fullscreen game too
    # (it used to count only when it covered the whole X screen, both monitors)
    errs0 = X.errors
    mons = set_monitors([(0, 0, 1920, 2160), (1920, 0, 1920, 2160)])
    check("(two test monitors side by side)", (0, 0, 1920, 2160) in mons and (1920, 0, 1920, 2160) in mons
          and X.errors == errs0, str(mons))
    try:
        p, xids = fakewin(2, "--size", "1400x900")
        q, (game,) = fakewin(1, "--size", "1000x700", "--undecorated", "--prefix", "Game")
        X.root_message("_NET_MOVERESIZE_WINDOW", game, [1 | (0xF << 8) | (2 << 12), 1920, 0, 1920, 2160])
        X.sync()
        ok = wait(lambda: frame_rect(game) == (1920, 0, 1920, 2160), 3)
        check("(borderless window covers exactly the right monitor)", bool(ok), str(frame_rect(game)))
        for xid in xids:
            activate(xid)
        time.sleep(0.8)
        check("no snapshot of a borderless window covering one monitor", game not in state()["cached"],
              str(state()["cached"]))
        check("panel shows (two monitors)", open_panel())
        wait(lambda: len(state().get("watched", [])) >= 2 and state().get("queue") == 0, 3)
        time.sleep(0.3)
        s = state()
        check("a borderless window covering one monitor is never redirected",
              game not in s.get("watched", []) and len(s.get("watched", [])) == 2, str(s.get("watched")))
        tap("Escape")
        key("Alt_L", False)
        wait(lambda: not state().get("open"), 2)
        stop(q)
        stop(p)
    finally:
        set_monitors([])


def _damage_count(xid):
    """Damage objects the X client owning `xid` holds (X-Resource extension; the X server names
    their resource type "DamageExt")."""
    class XResType(ctypes.Structure):
        _fields_ = [("resource_type", ctypes.c_ulong), ("count", ctypes.c_uint)]
    res = ctypes.CDLL(ctypes.util.find_library("XRes") or "libXRes.so.1")
    res.XResQueryClientResources.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_int),
                                             ctypes.POINTER(ctypes.POINTER(XResType))]
    n, types = ctypes.c_int(), ctypes.POINTER(XResType)()
    if not res.XResQueryClientResources(X.d, xid, ctypes.byref(n), ctypes.byref(types)):
        return None
    want, got = X.atom("DamageExt"), 0
    for i in range(n.value):
        if types[i].resource_type == want:
            got = types[i].count
    xmod._x.XFree(types)
    return got


def sec_thumberr():
    """A watch the X server answers with an error: the redirect and the Damage handle made with it
    are both dropped again, nothing stays behind (it used to return with both still in place)."""
    print("thumbnail redirect refused")
    import thumbs as tmod
    import windows as wmod
    t = tmod.Thumbs(X)
    if not t.live:
        check("(Composite + Damage present on the test screen)", False)
        return
    p, (held,) = fakewin(1, "--size", "900x600", "--prefix", "Held")

    def tile_win(xid, frame):
        w = wmod.Win()
        w.xid, w.frame, w.mapped, w.fullscreen, w.bypass, w.w, w.h = xid, frame, True, False, False, 900, 600
        return w
    win = tile_win(held, X.frame_of(held))
    pix = xmod._x.XCreatePixmap(X.d, X.root, 1, 1, 24)    # a resource of this connection, to ask about it
    X.sync()
    try:
        n0 = _damage_count(pix)
        check("(X-Resource answers for this connection)", n0 is not None)
        # 1. the redirect is refused (the root window cannot be redirected), the Damage is made
        bad = tile_win(held + 0x10000, X.root)
        e0 = X.errors
        ok = t.watch(bad)
        check("redirect refused: watch says no", ok is False and X.errors > e0, "watch=%s errors %d->%d" % (ok, e0, X.errors))
        check("redirect refused: no Damage object stays behind", _damage_count(pix) == n0,
              "%s -> %s" % (n0, _damage_count(pix)))
        check("redirect refused: not kept as watched", bad.xid not in t.watched and X.root not in t.by_frame)
        # 2. an error from an earlier request arrives with the watch's sync: both requests worked,
        # the watch gives up, and must undo both
        xmod._x.XSelectInput(X.d, 1, 0)                    # no window has id 1: BadWindow, not synced
        ok = t.watch(win)
        X.sync()
        check("a stray error: watch says no", ok is False, "watch=%s" % ok)
        check("a stray error: its Damage object is dropped again", _damage_count(pix) == n0,
              "%s -> %s" % (n0, _damage_count(pix)))
        # 3. control: a clean watch keeps one Damage object, release drops it
        check("a clean watch works", t.watch(win) is True and _damage_count(pix) == n0 + 1,
              str(_damage_count(pix)))
        t.release()
        check("release drops the Damage object", _damage_count(pix) == n0)
        e1 = X.errors
        X.clear_root_area(0, 0, 120, 80)
        X.sync()
        check("clear_root_area runs without X errors", X.errors == e1, "%d -> %d" % (e1, X.errors))
    finally:
        xmod._x.XFreePixmap(X.d, pix)
        X.sync()
        stop(p)


def sec_layouts():
    print("keyboard layouts and locks")
    a, b, c, d = base_windows()
    activate(c)
    activate(d)
    keys.group(1)                                  # Ukrainian
    time.sleep(0.1)
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("Ukrainian layout: quick tap switches", wait(lambda: active() == c, 2))
    check("Ukrainian layout: panel opens", open_panel())
    tap("Tab")
    check("Ukrainian layout: Tab steps", state()["sel"] == 2)
    tap("Escape")
    key("Alt_L", False)
    keys.group(0)
    wait(lambda: not state().get("open"), 2)
    for lock in ("Num_Lock", "Caps_Lock"):
        tap(lock)
        time.sleep(0.1)
        before = active()
        key("Alt_L", True)
        tap("Tab", 0.01)
        key("Alt_L", False)
        check("%s on: Alt+Tab works" % lock, wait(lambda: active() != before, 2))
        time.sleep(0.15)
    tap("Num_Lock")
    tap("Caps_Lock")


def sec_sticky():
    print("Ctrl+Alt+Tab (stays open)")
    a, b, c, d = base_windows()
    for xid in (a, b, c, d):
        activate(xid)
    check("panel shows", open_panel(ctrl=True))
    key("Alt_L", False)
    key("Control_L", False)
    time.sleep(0.4)
    s = state()
    check("stays open with all keys up", s.get("shown") and s.get("sticky"))
    tap("Right")
    tap("Tab")
    check("arrows and Tab move", state()["sel"] == 3)
    tap("Return")
    check("Enter switches", wait(lambda: active() == a, 2), "%#x" % active())
    check("panel closed", wait(lambda: not state().get("open"), 2))
    check("panel shows again", open_panel(ctrl=True))
    key("Alt_L", False)
    key("Control_L", False)
    tap("Escape")
    check("Esc closes the sticky panel", wait(lambda: not state().get("open"), 2) and active() == a)


def sec_idle():
    print("work while closed")
    base_windows()
    time.sleep(1.5)                                # let the last focus snapshot pass
    pid = daemon_pid()
    c0, s0 = cpu_ticks(pid), ctx_switches(pid)
    time.sleep(6)
    c1, s1 = cpu_ticks(pid), ctx_switches(pid)
    print("  info closed for 6 s: CPU ticks %d, wake-ups %d" % (c1 - c0, s1 - s0))
    check("closed and idle: no CPU time, no wake-ups", c1 - c0 == 0 and s1 - s0 <= 2, "%d ticks %d switches" % (c1 - c0, s1 - s0))
    check("nothing redirected while closed", status()["redirected_now"] == 0)
    a, b = base_windows()[:2]
    activate(a)
    time.sleep(1.0)
    st = status()
    print("  info one focus change costs one snapshot: %s ms" % st["stats"].get("last_snapshot_ms"))


def sec_grabheld():
    """Another program holds Alt+Tab (Wave A 2026-11-27): the daemon tries again after 200 ms, 1 s,
    5 s, then every 30 s, not every 2 s forever; idle in between; back to the first wait on a keyboard
    mapping change; a new window manager makes it try at once and take the key once it is free."""
    print("Alt+Tab held by another program")
    base_windows()
    subprocess.run([PY, CLI, "--quit"], capture_output=True, text=True, timeout=20)
    check("daemon stopped", wait(lambda: daemon_pid() is None, 5))
    before = xmod.X.errors
    X.grab_key(K["Tab"], xmod.MOD1)                # the stand-in holder: this test's own X connection
    X.sync()
    check("stand-in holder took Alt+Tab", xmod.X.errors == before)
    t0 = time.monotonic()
    r = subprocess.run([PY, CLI, "--start"], capture_output=True, text=True, timeout=20)
    check("daemon starts while Alt+Tab is held", r.returncode == 0 and wait(lambda: daemon_pid() is not None, 5),
          r.stdout + r.stderr)
    st = status()
    check("--status: no grab, a retry pending", st.get("grab") is False and (st.get("grab_retry") or {}).get("next_ms"), str(st)[:300])
    time.sleep(max(0, t0 + 7.0 - time.monotonic()))   # the 200 ms, 1 s and 5 s tries are behind us now
    st = status()
    gr = st.get("grab_retry") or {}
    check("backoff: tries at the start, +200 ms, +1 s, +5 s (tries = 4), the next one in 30 s", gr.get("tries") == 4 and gr.get("next_ms") == 30000, str(gr))
    pid = daemon_pid()
    time.sleep(0.5)
    c0, s0 = cpu_ticks(pid), ctx_switches(pid)
    time.sleep(10)
    c1, s1 = cpu_ticks(pid), ctx_switches(pid)
    print("  info Alt+Tab held, 10 s: CPU ticks %d, wake-ups %d" % (c1 - c0, s1 - s0))
    check("Alt+Tab held by another program: idle for 10 s (no CPU time, at most 2 wake-ups; was ~50 with a try every 2 s)",
          c1 - c0 == 0 and s1 - s0 <= 2, "%d ticks %d switches" % (c1 - c0, s1 - s0))
    check("still no grab, still waiting 30 s", status().get("grab") is False
          and (status().get("grab_retry") or {}).get("next_ms") == 30000, str(status().get("grab_retry")))
    keys.layouts("us,ua")                          # a keyboard mapping change (MappingNotify)
    ok = wait(lambda: (status().get("grab_retry") or {}).get("next_ms") in (200, 1000), 3)
    check("a keyboard mapping change starts the backoff again (next try in 200 ms / 1 s, not 30 s)", ok,
          str(status().get("grab_retry")))
    wait(lambda: (status().get("grab_retry") or {}).get("next_ms") == 5000, 4)
    X.ungrab_key(K["Tab"], xmod.MOD1)              # the holder lets go; nothing tells the daemon ...
    X.sync()
    time.sleep(0.3)
    check("the holder let go: no grab yet (the next try is seconds away)", status().get("grab") is False)
    wm = subprocess.Popen(["xfwm4", "--replace", "--compositor=" + ("on" if COMPOSITOR else "off")],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs_wm.append(wm)                            # ... but a new window manager does: try at once
    check("a new window manager: the daemon tries at once and holds Alt+Tab (backoff reset)",
          wait(lambda: status().get("grab") is True, 4)
          and status().get("grab_retry") == {"tries": 0, "next_ms": 0}, str(status().get("grab_retry")))
    wait(lambda: len(clients()) >= 4, 5)
    a, b = BASE["xids"][:2]
    activate(a)
    activate(b)
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("Alt+Tab works after it was freed", wait(lambda: active() == a, 2), "%#x" % active())


def sec_restart():
    print("daemon restart")
    a, b, c, d = base_windows()
    activate(c)
    activate(d)
    pid = daemon_pid()
    wrestart.test_calls(clear=True)
    r = subprocess.run([PY, CLI, "--restart"], capture_output=True, text=True)
    pid2 = daemon_pid()
    check("--restart gives a new daemon", r.returncode == 0 and pid2 and pid2 != pid, r.stdout + r.stderr)
    calls = wrestart.test_calls(clear=True)
    starts = [c for c in calls if c["op"] == "start"]
    st = starts[-1] if starts else {}
    check("--restart: stops, then starts the fixed unit nfua-alttab (recorded, systemd untouched)",
          [c["op"] for c in calls][-1:] == ["start"] and any(c["op"] == "stop" for c in calls)
          and all(c["unit"] == "nfua-alttab" for c in calls) and st.get("fixed"), str(calls))
    check("--restart: Restart=on-failure, the daemon's own command line",
          st.get("restart_on_failure") and st.get("argv") == ["/usr/bin/python3", CLI, "--daemon"]
          and "Restart=on-failure" in st.get("command", []) and "RestartSec=1" in st.get("command", []),
          str(st))
    check("--restart: no Claude variable in the unit's environment",
          st and not any(n.startswith("CLAUDE") for n in st.get("env", [])))
    check("it holds Alt+Tab again", wait(lambda: status().get("grab"), 5))
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("Alt+Tab works after the restart", wait(lambda: active() == c, 2))
    time.sleep(0.2)
    # killed while the panel is open: the X server must undo redirects and the keyboard grab
    check("panel shows", open_panel())
    wait(lambda: len(state().get("watched", [])) == 4, 3)
    os.kill(pid2, signal.SIGKILL)
    key("Alt_L", False)
    wait(lambda: daemon_pid() is None, 3)
    check("daemon is gone after kill -9", daemon_pid() is None)
    before = xmod.X.errors
    X.grab_key(K["Tab"], xmod.MOD1)
    X.sync()
    free = xmod.X.errors == before
    X.ungrab_key(K["Tab"], xmod.MOD1)
    ok_kb = X.grab_keyboard()
    X.ungrab_keyboard()
    X.sync()
    check("its key grab and keyboard grab died with it", free and ok_kb)
    # H-29: stale runtime files of the old name (what a build before the rename left behind) are
    # removed once at the start; nobody holds the old lock here
    stale = old_runtime_files()
    for f in stale:
        if f.endswith(".sock"):
            import socket as _s
            so = _s.socket(_s.AF_UNIX)
            so.bind(f)
            so.close()                             # a socket file nobody listens on
        else:
            with open(f, "w") as fh:
                fh.write("closed\n" if f.endswith(".state") else "1\n")
    check("H-29: stale old-name runtime files seeded (socket, lock, Task View state)",
          len(stale) == 3 and all(os.path.lexists(f) for f in stale), str(stale))
    r = subprocess.run([PY, CLI, "--start"], capture_output=True, text=True)
    check("starts again", r.returncode == 0 and wait(lambda: status().get("grab"), 5), r.stdout + r.stderr)
    check("H-29: the start removed the stale old-name runtime files", not [f for f in stale if os.path.lexists(f)],
          str([f for f in stale if os.path.lexists(f)]))
    before = active()
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("Alt+Tab works after a crash + start", wait(lambda: active() != before, 2))
    time.sleep(0.2)
    r = subprocess.run([PY, CLI, "--start"], capture_output=True, text=True)
    check("a second --start leaves the running one alone", "already running" in r.stdout and daemon_pid() == status()["pid"])
    keep_pid = daemon_pid()
    r = subprocess.run([PY, CLI, "--daemon"], capture_output=True, text=True, timeout=20)
    check("a second --daemon finds the lifetime lock taken and leaves", r.returncode == 0 and daemon_pid() == keep_pid)
    os.makedirs(os.path.dirname(os.environ["NFUA_ALTTAB_CONFIG"]), exist_ok=True)
    r = subprocess.run([PY, CLI, "--set", "live_fps", "10"], capture_output=True, text=True)
    cfg_now = json.load(open(os.environ["NFUA_ALTTAB_CONFIG"]))
    check("--set while running: applied at once and saved", r.returncode == 0 and status()["config"]["live_fps"] == 10
          and cfg_now.get("live_fps") == 10, r.stdout + r.stderr)
    r = subprocess.run([PY, CLI, "--get", "live_fps"], capture_output=True, text=True)
    check("--get answers the value in force", r.returncode == 0 and r.stdout.strip() == "10", r.stdout + r.stderr)
    r = subprocess.run([PY, CLI, "--set", "live_fps", "999"], capture_output=True, text=True)
    check("--set out of range: refused with exit 1, nothing changed", r.returncode == 1 and status()["config"]["live_fps"] == 10,
          r.stdout + r.stderr)
    r = subprocess.run([PY, CLI, "--status"], capture_output=True, text=True)
    st = json.loads(r.stdout or "{}")
    check("--status while running: JSON, running, grab, settings", r.returncode == 0 and st.get("running") is True
          and st.get("grab") is True and st.get("settings", {}).get("live_fps") == 10, r.stdout[-300:])
    subprocess.run([PY, CLI, "--set", "live_fps", "15"], capture_output=True, text=True)
    r = subprocess.run([PY, CLI, "--quit"], capture_output=True, text=True)
    check("--quit stops it", r.returncode == 0 and daemon_pid() is None)
    r = subprocess.run([PY, CLI, "--status"], capture_output=True, text=True)
    st = json.loads(r.stdout or "{}")
    check("--status says not running, exit 0 (JSON)", r.returncode == 0 and st.get("running") is False
          and st.get("settings", {}).get("live_fps") == 15, r.stdout + r.stderr)
    r = subprocess.run([PY, CLI, "--set", "sticky", "off"], capture_output=True, text=True)
    check("--set while not running writes only that key", r.returncode == 0
          and json.load(open(os.environ["NFUA_ALTTAB_CONFIG"])).get("sticky") is False, r.stdout + r.stderr)
    subprocess.run([PY, CLI, "--set", "sticky", "on"], capture_output=True, text=True)
    # crash loop: the 4th start within a minute hands Alt+Tab back to xfwm4
    starts = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-alttab%s.starts" % DISPLAY.split(".")[0])
    with open(starts, "w") as f:
        f.write(" ".join("%.1f" % (time.time() - i) for i in range(3)))
    r = subprocess.run([PY, CLI, "--daemon"], capture_output=True, text=True, timeout=20)
    check("crash loop: the daemon gives up cleanly", r.returncode == 0 and daemon_pid() is None, r.stderr[-300:])
    check("crash loop: xfwm4's Alt+Tab binding is back",
          xq("-p", "/xfwm4/custom/<Alt>Tab") == (0, BASE["before"][0]) if "before" in BASE else xq("-p", "/xfwm4/custom/<Alt>Tab")[0] == 0)
    r = subprocess.run([PY, INSTALL], capture_output=True, text=True)
    check("install.py takes it over again", r.returncode == 0 and status().get("grab"), r.stdout + r.stderr)


def sec_wmrestart():
    print("window manager restart")
    a, b, c, d = base_windows()
    wm = subprocess.Popen(["xfwm4", "--replace", "--compositor=" + ("on" if COMPOSITOR else "off")],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs_wm.append(wm)
    time.sleep(2.0)
    wait(lambda: len(clients()) >= 4, 5)
    check("binding stays cleared after xfwm4 restarts", xq("-p", "/xfwm4/custom/<Alt>Tab")[0] != 0)
    check("the switcher still holds Alt+Tab", status().get("grab"))
    activate(a)
    activate(b)
    key("Alt_L", True)
    tap("Tab", 0.01)
    key("Alt_L", False)
    check("Alt+Tab works with the new xfwm4", wait(lambda: active() == a, 2), "%#x" % active())
    check("panel opens with the new xfwm4", open_panel())
    wait(lambda: len(state().get("watched", [])) == 4, 3)
    check("windows re-framed by the new xfwm4 are watched", len(state()["watched"]) == 4)
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)


procs_wm = []


def sec_undo():
    print("undo")
    base_windows()
    r = subprocess.run([PY, INSTALL, "--undo"], capture_output=True, text=True)
    check("install.py --undo exits 0", r.returncode == 0, r.stdout + r.stderr)
    check("daemon stopped", daemon_pid() is None)
    fwd, rev = BASE.get("before", ("cycle_windows_key", "cycle_reverse_windows_key"))
    check("xfwm4 Alt+Tab binding restored exactly", xq("-p", "/xfwm4/custom/<Alt>Tab") == (0, fwd))
    check("xfwm4 Alt+Shift+Tab binding restored exactly", xq("-p", "/xfwm4/custom/<Alt><Shift>Tab") == (0, rev))
    check("link and autostart entry removed", not os.path.lexists(os.path.join(W, "bin", "nfua-alttab"))
          and not os.path.exists(os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", "nfua-alttab.desktop")))
    dkeys = DKEYS
    check("undo: Win+Ctrl+D runs its old command again, the other key untouched",
          all(xq("-p", k) == (0, v) for k, v in dkeys.items()) and bool(dkeys), str([xq("-p", k) for k in dkeys]))
    check("old command link and old autostart entry removed too", not os.path.lexists(os.path.join(W, "bin", OLD))
          and not os.path.exists(os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", OLD + ".desktop")))
    # wave 2c: a fresh install (no old link there) makes no link of the old name; its undo again
    r = subprocess.run([PY, INSTALL], capture_output=True, text=True, timeout=120)
    check("fresh install makes nfua-alttab only, no link of the old name", r.returncode == 0
          and os.path.islink(os.path.join(W, "bin", "nfua-alttab")) and not os.path.lexists(os.path.join(W, "bin", OLD)),
          r.stdout + r.stderr)
    r = subprocess.run([PY, INSTALL, "--undo"], capture_output=True, text=True, timeout=120)
    check("and its undo exits 0", r.returncode == 0 and daemon_pid() is None, r.stdout + r.stderr)

    def xfwm4_has_it():
        before = xmod.X.errors
        X.grab_key(K["Tab"], xmod.MOD1)
        X.sync()
        taken = xmod.X.errors != before
        X.ungrab_key(K["Tab"], xmod.MOD1)
        X.sync()
        return taken
    check("xfwm4 holds Alt+Tab again (its own switcher is back)", wait(xfwm4_has_it, 5, 0.2))
    r = subprocess.run([PY, INSTALL], capture_output=True, text=True)
    check("install after undo works", r.returncode == 0 and status().get("grab"), r.stdout + r.stderr)
    r = subprocess.run([PY, INSTALL, "--undo"], capture_output=True, text=True)
    check("and undo again", r.returncode == 0 and xq("-p", "/xfwm4/custom/<Alt>Tab") == (0, fwd))


# ---------------------------------------------------------------- Snap Assist (edge-grab + xfwm4)
EDGE_GRAB = os.environ.get("EDGE_GRAB_BIN") or os.path.join(os.path.dirname(ROOT), "edge-grab", "edge-grab")
TASKBAR = 92


def frame_rect(xid):
    f = X.frame_of(xid)
    a = X.attributes(f) if f else None
    return (a.x, a.y, a.width + 2 * a.border_width, a.height + 2 * a.border_width) if a else None


def float_window(xid, x=300, y=300, w=1200, h=800):
    """Back to a loose window somewhere (not snapped)."""
    X.root_message("_NET_MOVERESIZE_WINDOW", xid, [1 | (0xF << 8) | (2 << 12), x, y, w, h])
    X.sync()
    wait(lambda: frame_rect(xid) and frame_rect(xid)[2] != 1920, 2)


def snap_key(xid, combo):
    """xfwm4's tile keys toggle: a window it still counts as tiled there (we moved it away with a
    plain move) comes back on the first press, so press again until it is not where it was."""
    activate(xid)
    was = frame_rect(xid)
    keys.press(combo, window=xid)
    X.sync()
    if not wait(lambda: frame_rect(xid) != was and frame_rect(xid)[2] == 1920, 0.6):
        activate(xid)
        keys.press(combo, window=xid)
        X.sync()


def snap_state():
    st = state()
    return st if st.get("shown") and st.get("snap") else None


def assist_count():
    return status().get("stats", {}).get("snap_assist", 0)


def sec_snap():
    print("snap assist")
    for xid in clients():                          # start from no windows (the dock is no client)
        X.root_message("_NET_CLOSE_WINDOW", xid, [0, 2])
    for p in list(procs):
        stop(p)
    BASE.clear()
    wait(lambda: not clients(), 3)
    dock = subprocess.Popen([PY, os.path.join(HERE, "strutdock.py"), str(TASKBAR)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)
    dock.stdout.readline()
    wa = tuple(X.longs(X.root, "_NET_WORKAREA")[:4])
    check("dock leaves a work area above a 92 px taskbar", wa == (0, 0, 3840, 2160 - TASKBAR), str(wa))
    left, right = (0, 0, 1920, wa[3]), (1920, 0, 1920, wa[3])
    eglog = open(os.path.join(W, "edge-grab.log"), "w")
    eg = subprocess.Popen([EDGE_GRAB], env=dict(os.environ, EDGE_GRAB_DEBUG="1"), stderr=eglog)
    time.sleep(0.3)
    try:
        p, (a, b, c) = fakewin(3, "--size", "1200x800", "--prefix", "Snap")
        for xid in (a, b, c):
            activate(xid)
        n0 = assist_count()
        # 1. keyboard snap left -> picker in the right half with the two others
        snap_key(c, "super+Left")
        st = wait(snap_state, 3)
        check("snap left: picker shows", bool(st), str(state())[:300])
        if st:
            check("picker fills the free right half", tuple(st["snap"]["free"]) == right and st["panel"][:2] == [1920, 0]
                  and st["panel"][2] >= 1918, str(st.get("panel")))
            check("picker offers the other windows, not the snapped one",
                  sorted(w["xid"] for w in st["wins"]) == sorted([a, b]), str(st["wins"]))
            from nfua_common.testing import hidden
            hidden.shot(os.path.join(W, "snap-assist.png"))
            check("snapped window kept its half", frame_rect(c) == left, str(frame_rect(c)))
            first = st["wins"][0]["xid"]
            tap("Return")
            check("Enter: picker closes", wait(lambda: not state().get("open"), 2))
            check("Enter: chosen window fills the right half", wait(lambda: frame_rect(first) == right, 2),
                  str(frame_rect(first)))
            check("both halves meet to the pixel", frame_rect(c)[0] + frame_rect(c)[2] == frame_rect(first)[0]
                  and frame_rect(c)[3] == frame_rect(first)[3])
            check("chosen window is active", wait(lambda: active() == first, 2))
            time.sleep(0.6)
            check("no second picker for our own placement", not state().get("open")
                  and assist_count() == n0 + 1, str(status().get("stats")))
            hidden.shot(os.path.join(W, "snap-assist-after.png"))
        # 2. the other half is taken by a snapped window -> no picker
        n1 = assist_count()
        other = ({a, b} - {first}).pop() if st else a
        snap_key(other, "super+Right")
        time.sleep(0.8)
        check("no picker when the opposite half is already snapped", assist_count() == n1 and not state().get("open"))
        for xid in (a, b, c):
            float_window(xid)
        # 3. Escape leaves things alone
        before = {xid: frame_rect(xid) for xid in (a, b)}
        snap_key(c, "super+Left")
        st = wait(snap_state, 3)
        check("snap again: picker shows", bool(st))
        tap("Escape")
        check("Escape: picker closes", wait(lambda: not state().get("open"), 2))
        time.sleep(0.3)
        check("Escape: no window moved", {xid: frame_rect(xid) for xid in (a, b)} == before and frame_rect(c) == left)
        float_window(c)
        # 3b. the snapped window moves away while the picker shows -> the picker closes (its frame's
        # ConfigureNotify; the event handler read ev.xany, which the event union lacked)
        snap_key(c, "super+Left")
        st = wait(snap_state, 3)
        check("snap again (move): picker shows", bool(st))
        if st:
            errs = log_text().count("event error")
            float_window(c)
            check("snapped window moved away: picker closes", bool(wait(lambda: not state().get("open"), 2)),
                  str(state())[:200])
            check("snapped window moved away: no event error logged", log_text().count("event error") == errs,
                  log_text()[-400:])
            check("snapped window moved away: nothing placed", {xid: frame_rect(xid) for xid in (a, b)} == before)
        float_window(c)
        # 4. click on no tile dismisses; arrows + Enter choose the second tile
        snap_key(c, "super+Right")
        st = wait(snap_state, 3)
        check("snap right: picker in the left half", bool(st) and tuple(st["snap"]["free"]) == left)
        if st:
            pointer(40, wa[3] - 40)
            click()
            check("click on no tile: picker closes", wait(lambda: not state().get("open"), 2))
            check("click on no tile: nothing placed", {xid: frame_rect(xid) for xid in (a, b)} == before)
        float_window(c)
        snap_key(c, "super+Right")
        st = wait(snap_state, 3)
        if st:
            second = st["wins"][1]["xid"]
            tap("Right")
            check("arrow moves the selection", wait(lambda: state().get("sel") == 1, 1))
            tap("Return")
            check("arrow + Enter: second window in the left half", wait(lambda: frame_rect(second) == left, 2),
                  str(frame_rect(second)))
        for xid in (a, b, c):
            float_window(xid)
        # 5. a click on a tile; the chosen window was minimized
        minimize(b)
        snap_key(c, "super+Left")
        st = wait(snap_state, 3)
        if st:
            mins = [w for w in st["wins"] if w["minimized"]]
            check("minimized window is offered", [w["xid"] for w in mins] == [b], str(st["wins"]))
            i = [w["xid"] for w in st["wins"]].index(b)
            bx, by, bw, bh = st["tiles"][i]["box"]
            pointer(bx + bw // 2, by + bh // 2)
            click()
            check("click on a tile: the minimized window is restored into the right half",
                  wait(lambda: frame_rect(b) == right and not is_minimized(b), 2), str(frame_rect(b)))
        else:
            check("picker with a minimized window", False)
        for xid in (a, b, c):
            float_window(xid)
        # 6. quarter snap -> the free right half
        snap_key(c, "super+KP_Home")
        st = wait(snap_state, 3)
        check("quarter snap: picker in the right half", bool(st) and tuple(st["snap"]["free"]) == right,
              str((st or {}).get("snap")))
        check("quarter snap: window in the top-left quarter", frame_rect(c) == (0, 0, 1920, wa[3] // 2),
              str(frame_rect(c)))
        if st:
            chosen = st["wins"][0]["xid"]
            tap("Return")
            check("quarter snap: chosen window fills the right half", wait(lambda: frame_rect(chosen) == right, 2))
        for xid in (a, b, c):
            float_window(xid)
        # 7. setting off
        r = subprocess.run([PY, CLI, "--set", "snap_assist", "false"], capture_output=True, text=True)
        check("--set snap_assist false", r.returncode == 0, r.stderr)
        r = subprocess.run([PY, CLI, "--get", "snap_assist"], capture_output=True, text=True)
        check("--get snap_assist", "false" in r.stdout.lower(), r.stdout)
        n2 = assist_count()
        snap_key(c, "super+Left")
        time.sleep(0.8)
        check("setting off: no picker", not state().get("open") and assist_count() == n2)
        subprocess.run([PY, CLI, "--set", "snap_assist", "true"], capture_output=True)
        float_window(c)
        # 8. drag the title bar to the left edge (xfwm4 tile_on_move) -> picker
        subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/wrap_windows", "-n", "-t", "bool", "-s", "false"])
        subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/tile_on_move", "-n", "-t", "bool", "-s", "true"])
        time.sleep(0.3)
        f = frame_rect(c)
        activate(c)
        pointer(f[0] + f[2] // 2, f[1] + 30)
        mouse.down(1)
        for i in range(1, 21):
            pointer(f[0] + f[2] // 2 - (f[0] + f[2] // 2) * i // 20, f[1] + 30 + (1000 - f[1] - 30) * i // 20)
        pointer(0, 1000)
        time.sleep(0.2)
        mouse.up(1)
        st = wait(snap_state, 3)
        check("drag snap to the left edge: picker shows", bool(st) and frame_rect(c) == left,
              "%s %s" % (frame_rect(c), (st or {}).get("snap")))
        if st:
            tap("Escape")
            wait(lambda: not state().get("open"), 2)
        float_window(c)
        # 9. one window only -> no picker
        stop(p)
        wait(lambda: not clients(), 3)
        p, (only,) = fakewin(1, "--size", "1200x800", "--prefix", "Alone")
        activate(only)
        n3 = assist_count()
        snap_key(only, "super+Left")
        time.sleep(0.8)
        check("one window: snapped, no picker", frame_rect(only) == left and assist_count() == n3
              and not state().get("open"))
        stop(p)
        sent = open(os.path.join(W, "edge-grab.log")).read().count("snap assist: snap ")
        check("edge-grab reported the snaps", sent >= 8, "%d reports" % sent)
    finally:
        eg.terminate()
        try:
            eg.wait(3)
        except subprocess.TimeoutExpired:
            print("note: edge-grab did not end on SIGTERM within 3 s (killed)")
            eg.kill()
            eg.wait(3)
        dock.stdin.close()
        dock.wait(3)
        eglog.close()


# ---------------------------------------------------------------------------------- Task View
ALLD = 0xFFFFFFFF


def tv():
    return state().get("tv") or {}


def desk_of(xid):
    got = X.longs(xid, "_NET_WM_DESKTOP")
    return (got[0] & 0xFFFFFFFF) if got else None


def ndesks():
    got = X.longs(X.root, "_NET_NUMBER_OF_DESKTOPS")
    return got[0] if got else 1


def curdesk():
    got = X.longs(X.root, "_NET_CURRENT_DESKTOP")
    return got[0] if got else 0


def centre(box):
    return box[0] + box[2] // 2, box[1] + box[3] // 2


def tv_click(box, button=1):
    x, y = centre(box)
    pointer(x, y)
    click(button)


def tv_open_cmd():
    if not tv().get("open"):
        ask("taskview")
    return wait(lambda: tv().get("open") and tv().get("visible"), 3)


def tv_close():
    if tv().get("open"):
        ask("taskview")
    wait(lambda: not tv().get("open"), 3)


def shot(name):
    d = os.environ.get("NFUA_ALTTAB_SHOTS") or os.path.join(W, "shots")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    r = ask("tvshot " + path)
    ok = bool(r and r.get("ok")) and os.path.exists(path)
    print("  info picture %s" % path)
    return path if ok else None


def png_pixel(path, px, py):
    import cairo
    srf = cairo.ImageSurface.create_from_png(path)
    data, stride = srf.get_data(), srf.get_stride()
    o = int(py) * stride + int(px) * 4
    return data[o + 2], data[o + 1], data[o]


def xfconf_names():
    r = subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/workspace_names"], capture_output=True, text=True)
    return [v for v in r.stdout.splitlines()[2:]] if r.returncode == 0 else []


def old_runtime_files():
    """The old name's socket + lock (from the daemon's own code) and its Task View state file."""
    code = ("import sys, json; sys.path.insert(0, %r); import nfua_alttab as m, oldnames as o; "
            "print(json.dumps(m.old_runtime_files() + o.old_state_paths()))" % ROOT)
    r = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=30)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return []


def tv_word(prefix="nfua-alttab"):
    """The taskbar button's state file: 'open' / 'closed', None = no file."""
    try:
        with open(os.path.join(os.environ["XDG_RUNTIME_DIR"], prefix + "-taskview.state")) as f:
            return f.read().strip()
    except OSError:
        return None


def set_desktops(n):
    X.root_message("_NET_NUMBER_OF_DESKTOPS", X.root, [n])
    wait(lambda: ndesks() == n, 3)


def sec_taskview():
    print("task view (Win+Tab) and virtual desktops")
    base = base_windows()
    extra_p, extra = fakewin(2, "--size", "1400x900", "--prefix", "Extra")
    six = base + extra
    for xid in six:
        activate(xid)
    set_desktops(1)
    X.root_message("_NET_CURRENT_DESKTOP", X.root, [0, 0])
    wait(lambda: curdesk() == 0, 2)
    # ---- Win+Tab: only when nobody else holds it (the sandbox xfwm4 has switch_window_key first)
    st = status().get("taskview") or {}
    check("tv: Win+Tab not taken while xfwm4 holds it", st.get("grab") is False, str(st)[:200])
    check("tv: --status follows the shell key (dark here, light look exists)",
          st.get("theme") == "dark" and st.get("theme_which") == "shell" and "theme_wanted" not in st, str(st)[:200])
    rc, before = xq("-p", "/xfwm4/custom/<Super>Tab")
    xq("-p", "/xfwm4/custom/<Super>Tab", "-r")    # what the user's hotkey line does
    got = wait(lambda: (ask("reload"), (status().get("taskview") or {}).get("grab"))[1], 6, 0.3)
    check("tv: Win+Tab taken after xfwm4's binding is removed + --reload", bool(got))
    try:
        _taskview_body(six, extra)
    finally:
        tv_close()
        for xid in six:
            if desk_of(xid) != 0:
                X.root_message("_NET_WM_DESKTOP", xid, [0, 2])
        X.root_message("_NET_CURRENT_DESKTOP", X.root, [0, 0])
        set_desktops(1)
        if rc == 0:
            xq("-p", "/xfwm4/custom/<Super>Tab", "-n", "-t", "string", "-s", before)
        stop(extra_p)
        time.sleep(0.3)
        ask("reload")


def _taskview_body(six, extra):
    activate(six[0])
    # ---- open with the key: grid of the 6 windows, timing
    keys.press("super+Tab", step=0.01)
    ok = wait(lambda: tv().get("visible"), 3)
    t = tv()
    check("tv: Win+Tab opens Task View", bool(ok), str(t)[:200])
    check("tv: grid holds the 6 windows of this desktop", len(t.get("tiles", [])) == 6
          and {v["xid"] for v in t["tiles"]} == set(six), str([v.get("title") for v in t.get("tiles", [])]))
    check("tv: keyboard grabbed while it shows", t.get("grabbed") is True)
    check("tv: state file says open (taskbar button pressed)", tv_word() == "open", str(tv_word()))
    check("tv: the old state file name is never written (H-29)", tv_word(OLD) is None, str(tv_word(OLD)))
    check("tv: one desktop = no desktop tiles, only '+ New desktop'", t.get("desks") == [] and t.get("new"))
    check("tv: covers the work area", t.get("area") and t["area"][2] > 1000)
    wait(lambda: len(tv().get("watched", [])) >= 6, 2)
    time.sleep(0.6)
    last = (status().get("taskview") or {}).get("last") or {}
    print("  info key -> Task View on screen: %s ms (prepare %s ms), %s windows" %
          (last.get("press_to_view_ms"), last.get("prepare_ms"), last.get("windows")))
    check("tv: on screen within 150 ms of the key", 0 < (last.get("press_to_view_ms") or 999) < 150, str(last))
    check("tv: windows of the current desktop redirected for live pictures", set(six) <= set(tv().get("watched", [])))
    p = shot("taskview-grid-6.png")
    check("tv: picture of the grid (6 windows)", p is not None)
    if p:
        tile = tv()["tiles"][0]
        ox, oy = tv()["area"][:2]
        bx, by, bw, bh = tile["pic"]
        r, g, b = png_pixel(p, bx - ox + bw * 3 // 4, by - oy + bh * 3 // 4)
        check("tv: a tile shows its window's picture (not the empty box)", (r, g, b) not in ((0x2b, 0x2b, 0x2b),), str((r, g, b)))
        check("tv: dark background", png_pixel(p, 4, tv()["strip_h"] + 4) == (0x1b, 0x1b, 0x1b))
    # ---- Win+Tab again closes, everything released
    keys.press("super+Tab", step=0.01)
    check("tv: Win+Tab again closes it", bool(wait(lambda: not tv().get("open"), 2)))
    check("tv: state file says closed", tv_word() == "closed", str(tv_word()))
    check("tv: the old state file name is still not written", tv_word(OLD) is None, str(tv_word(OLD)))
    check("tv: nothing redirected after it closed", status().get("redirected_now") == 0)
    check("tv: keyboard free again", bool(wait(lambda: X.grab_keyboard(0) and (X.ungrab_keyboard() or True), 2)))
    # ---- + New desktop twice: 3 desktops (the sandbox xfwm4's own workspaces)
    tv_open_cmd()
    tv_click(tv()["new"])
    wait(lambda: ndesks() == 2 and len(tv().get("desks", [])) == 2, 3)
    tv_click(tv()["new"])
    wait(lambda: ndesks() == 3 and len(tv().get("desks", [])) == 3, 3)
    t = tv()
    check("tv: '+ New desktop' twice = 3 desktops (xfwm4 count)", ndesks() == 3 and len(t.get("desks", [])) == 3,
          "%d %s" % (ndesks(), t.get("labels")))
    check("tv: names Desktop 1..3", t.get("labels") == ["Desktop 1", "Desktop 2", "Desktop 3"], str(t.get("labels")))
    check("tv: still open, still on desktop 1", t.get("open") and curdesk() == 0)
    r = subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/workspace_count"], capture_output=True, text=True)
    check("tv: xfwm4 saved the count in its (sandbox) xfconf", r.stdout.strip() == "3", r.stdout)
    pointer(5, t["area"][1] + t["area"][3] - 5)
    p = shot("taskview-strip-3.png")
    check("tv: picture of the strip with 3 desktops", p is not None)
    # ---- drag a window onto desktop 2
    t = tv()
    victim = t["tiles"][0]["xid"]
    sx, sy = centre(t["tiles"][0]["pic"])
    tx, ty = centre(t["desks"][1]["thumb"])
    pointer(sx, sy)
    mouse.down(1)
    time.sleep(0.05)
    mouse.glide(tx, ty, steps=12)
    time.sleep(0.15)
    t2 = tv()
    check("tv: dragging shows over the desktop tile", t2.get("drag") is True, str(t2.get("drag")))
    p = shot("taskview-drag.png")
    check("tv: picture while dragging", p is not None)
    mouse.up(1)
    time.sleep(0.1)
    check("tv: drop on desktop 2 moves the window there", bool(wait(lambda: desk_of(victim) == 1, 2)), str(desk_of(victim)))
    wait(lambda: victim not in [v["xid"] for v in tv().get("tiles", [])], 2)
    t = tv()
    check("tv: the grid lost it (5 left), Task View still open", t.get("open") and len(t.get("tiles", [])) == 5)
    # ---- hover desktop 2: its windows; back down: the current ones
    pointer(t["area"][0] + 10, t["area"][1] + t["area"][3] - 10)
    pointer(*centre(t["desks"][1]["thumb"]))
    ok = wait(lambda: tv().get("preview") == 1 and [v["xid"] for v in tv().get("tiles", [])] == [victim], 2)
    check("tv: hovering desktop 2 shows its window in the grid", bool(ok), str(tv().get("preview")))
    pointer(t["area"][0] + 10, t["area"][1] + t["area"][3] - 10)
    check("tv: leaving the strip shows the current desktop again",
          bool(wait(lambda: tv().get("preview") is None and len(tv().get("tiles", [])) == 5, 2)))
    # ---- keyboard: arrows, Tab to the strip and back
    tap("Right")
    check("tv: Right moves the selection", tv().get("sel") == 1)
    tap("Left")
    tap("Tab")
    t = tv()
    check("tv: Tab moves to the strip (current desktop selected)", t.get("focus") == "strip" and t.get("dsel") == 0, str(t.get("focus")))
    tap("Right")
    check("tv: Right in the strip previews desktop 2", tv().get("dsel") == 1 and tv().get("preview") == 1)
    tap("Tab")
    check("tv: Tab back to the grid", tv().get("focus") == "grid" and tv().get("preview") is None)
    # ---- Delete closes the selected window
    dp, dx = fakewin(1, "--prefix", "Doomed")
    wait(lambda: dx[0] in [v["xid"] for v in tv().get("tiles", [])], 3)
    idx = [v["xid"] for v in tv()["tiles"]].index(dx[0])
    for _ in range(idx):
        tap("Right")
    check("tv: selection on the new window", tv().get("sel") == idx)
    tap("Delete")
    check("tv: Delete closes the selected window, Task View stays",
          bool(wait(lambda: dx[0] not in clients(), 3)) and tv().get("open"))
    stop(dp)
    # ---- right-click menu: Show this window on all desktops, and back
    t = tv()
    pin = t["tiles"][0]["xid"]
    tv_click(t["tiles"][0]["pic"], 3)
    m = wait(lambda: tv().get("menu"), 2) or []
    check("tv: right-click opens the window menu", m[:4] == ["Snap left", "Snap right", "Move to",
                                                          "Show this window on all desktops"] and "Close" in m, str(m))
    check("tv: keyboard handed to the menu", tv().get("grabbed") is False)
    for _ in range(4):
        tap("Down")
    tap("Return")
    check("tv: 'Show this window on all desktops' pins it", bool(wait(lambda: desk_of(pin) == ALLD, 2)), str(desk_of(pin)))
    check("tv: keyboard grabbed again after the menu", bool(wait(lambda: tv().get("grabbed") is True and not tv().get("menu"), 2)))
    pointer(*centre(tv()["desks"][2]["thumb"]))
    check("tv: a pinned window shows on every desktop",
          bool(wait(lambda: tv().get("preview") == 2 and pin in [v["xid"] for v in tv().get("tiles", [])], 2)))
    pointer(t["area"][0] + 10, t["area"][1] + t["area"][3] - 10)
    wait(lambda: tv().get("preview") is None, 2)
    i = [v["xid"] for v in tv()["tiles"]].index(pin)
    tv_click(tv()["tiles"][i]["pic"], 3)
    m = wait(lambda: tv().get("menu"), 2) or []
    for _ in range(3):                            # "Move to" is disabled for a pinned window: Down skips it
        tap("Down")
    tap("Return")
    check("tv: unpinned again: back on the current desktop", bool(wait(lambda: desk_of(pin) == 0, 2)), str(desk_of(pin)))
    wait(lambda: tv().get("grabbed") is True, 2)
    # ---- rename desktop 3 by a click on its name
    tv_click(tv()["desks"][2]["name"])
    check("tv: click on a desktop's name edits it", bool(wait(lambda: tv().get("edit"), 2)), str(tv().get("edit")))
    keys.type_text("Mail")
    time.sleep(0.1)
    check("tv: typed text lands in the edit", (tv().get("edit") or {}).get("text") == "Mail", str(tv().get("edit")))
    tap("Return")
    ok = wait(lambda: tv().get("labels", [None] * 3)[2] == "Mail" and len(xfconf_names()) > 2 and xfconf_names()[2] == "Mail", 3)
    check("tv: rename stored in xfwm4's workspace names", bool(ok), str(xfconf_names()))
    check("tv: xfwm4 publishes the new name", bool(wait(lambda: b"Mail" in (X._get(X.root, "_NET_DESKTOP_NAMES") or (0, 0, b""))[2], 2)))
    check("tv: keyboard back to Task View after the rename", bool(wait(lambda: tv().get("grabbed") is True, 2)))
    # ---- close desktop 2 with its x: its window goes to the neighbour (desktop 1), names shift
    pointer(*centre(tv()["desks"][1]["thumb"]))
    time.sleep(0.15)
    tv_click(tv()["desks"][1]["close"])
    ok = wait(lambda: ndesks() == 2 and desk_of(victim) == 0, 3)
    check("tv: x on desktop 2 closes it, its window moves to desktop 1", bool(ok), "%d %s" % (ndesks(), desk_of(victim)))
    ok = wait(lambda: tv().get("labels") == ["Desktop 1", "Mail"], 2)
    check("tv: the desktops after it move down with their names", bool(ok), str(tv().get("labels")))
    check("tv: still open after closing a desktop", tv().get("open") is True)
    # ---- a desktop closed while another one is being renamed: the rename is dropped (it names the
    # desktop by position: Enter renamed the desktop that moved into that place, or failed)
    tv_click(tv()["new"])
    wait(lambda: ndesks() == 3 and len(tv().get("desks", [])) == 3, 3)
    names_before = tv().get("labels")
    tv_click(tv()["desks"][2]["name"])
    check("tv: rename of desktop 3 starts", bool(wait(lambda: (tv().get("edit") or {}).get("desk") == 2, 2)),
          str(tv().get("edit")))
    keys.type_text("Zed")
    time.sleep(0.1)
    pointer(*centre(tv()["desks"][1]["thumb"]))
    time.sleep(0.15)
    tv_click(tv()["desks"][1]["close"])
    wait(lambda: ndesks() == 2, 3)
    check("tv: closing a desktop while renaming drops the rename", bool(wait(lambda: tv().get("edit") is None, 2)),
          str(tv().get("edit")))
    check("tv: ... no desktop got the typed name", "Zed" not in (tv().get("labels") or [])
          and "Zed" not in xfconf_names(), "%s %s" % (tv().get("labels"), xfconf_names()))
    # the new third desktop starts unnamed (before, it took the stale "Mail" of the closed one back),
    # and an unnamed desktop is numbered by its place, as the original
    check("tv: ... the desktop after it moved down (unnamed: numbered by its new place)",
          names_before == ["Desktop 1", "Mail", "Desktop 3"] and tv().get("labels") == ["Desktop 1", "Desktop 2"],
          "%s -> %s" % (names_before, tv().get("labels")))
    check("tv: ... keyboard back to Task View", bool(wait(lambda: tv().get("grabbed") is True, 2)))
    # the same with a desktop removed from outside (the count drops while the name is edited)
    tv_click(tv()["desks"][1]["name"])
    wait(lambda: tv().get("edit"), 2)
    keys.type_text("Yon")
    time.sleep(0.1)
    set_desktops(1)
    check("tv: a desktop removed from outside while renaming drops the rename",
          bool(wait(lambda: tv().get("edit") is None, 2)), str(tv().get("edit")))
    check("tv: ... still open, keyboard back", tv().get("open") is True
          and bool(wait(lambda: tv().get("grabbed") is True, 2)))
    set_desktops(2)
    wait(lambda: len(tv().get("desks", [])) == 2, 2)
    # ---- a new desktop never takes the name of a closed one: xfwm4 keeps the trailing names of
    # desktops removed from outside in its xfconf list, and "+ New desktop" showed the old name
    tv_click(tv()["desks"][1]["name"])
    wait(lambda: tv().get("edit"), 2)
    keys.type_text("Gone")
    time.sleep(0.1)
    tap("Return")
    wait(lambda: (tv().get("labels") or [None, None])[1:2] == ["Gone"], 3)
    wait(lambda: tv().get("grabbed") is True, 2)
    set_desktops(1)                               # from outside: the count drops, the name stays
    wait(lambda: len(tv().get("desks", [])) == 1, 2)
    stale = "Gone" in xfconf_names()
    tv_click(tv()["new"])
    wait(lambda: ndesks() == 2 and len(tv().get("desks", [])) == 2, 3)
    time.sleep(0.3)                               # xfwm4 publishes the names after the count
    check("tv: + New desktop after one was removed from outside gets a fresh name, not the old one",
          stale and tv().get("labels") == ["Desktop 1", "Desktop 2"] and "Gone" not in xfconf_names(),
          "stale seeded %s, labels %s, xfconf %s" % (stale, tv().get("labels"), xfconf_names()))
    set_desktops(1)                               # the same through --desktop new (Win+Ctrl+D)
    wait(lambda: len(tv().get("desks", [])) == 1, 2)
    tv_close()
    subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/workspace_names",
                    "-t", "string", "-s", "Workspace 1", "-t", "string", "-s", "Gone"], capture_output=True)
    stale = "Gone" in xfconf_names()
    r = subprocess.run([PY, CLI, "--desktop", "new"], capture_output=True, text=True)
    wait(lambda: ndesks() == 2, 3)
    time.sleep(0.3)
    got = [n.decode("utf-8", "replace") for n in (X._get(X.root, "_NET_DESKTOP_NAMES", 4096) or (0, 0, b""))[2].split(b"\0")]
    check("tv: --desktop new names the new desktop by its number too",
          stale and r.returncode == 0 and "Gone" not in got and "Gone" not in xfconf_names(),
          "stale seeded %s, published %s, xfconf %s" % (stale, got, xfconf_names()))
    X.root_message("_NET_CURRENT_DESKTOP", X.root, [0, 0])
    wait(lambda: curdesk() == 0, 2)
    tv_open_cmd()
    wait(lambda: len(tv().get("desks", [])) == 2, 2)
    # ---- a desktop name with & stays literal in the window menu's "Move to" (no mnemonic)
    tv_click(tv()["desks"][1]["name"])
    wait(lambda: tv().get("edit"), 2)
    keys.type_text("R&D")
    time.sleep(0.1)
    tap("Return")
    wait(lambda: (tv().get("labels") or [None, None])[1:2] == ["R&D"], 3)
    wait(lambda: tv().get("grabbed") is True, 2)
    a = tv()["area"]
    pointer(a[0] + 10, a[1] + a[3] - 10)          # off the desktop strip: no preview of the empty desktop 2
    wait(lambda: tv().get("preview") is None and tv().get("tiles"), 2)
    tv_click(tv()["tiles"][0]["pic"], 3)
    wait(lambda: tv().get("move_to"), 2)
    check("tv: a desktop named R&D shows as R&D in Move to (the & escaped, no mnemonic)",
          (tv().get("move_to") or [None])[0] == "R&&D", str(tv().get("move_to")))
    tap("Escape")
    wait(lambda: not tv().get("menu") and tv().get("grabbed") is True, 2)
    # ---- the title font: no font named in the code, the shell's ui font role by default
    r = subprocess.run([PY, CLI, "--get", "font"], capture_output=True, text=True)
    from nfua_common import fonts as nfonts
    check("font: the default title font is the shell's ui font role (no family named in the code)",
          r.returncode == 0 and r.stdout.strip() in ("", '""') and state().get("font_family") == nfonts.family("ui"),
          "%r %s / %s" % (r.stdout.strip(), state().get("font_family"), nfonts.family("ui")))
    # ---- light look, followed live from the theme file while open
    tv_close()
    tfile = os.path.join(W, "themefile", "theme.json")
    os.makedirs(os.path.dirname(tfile), exist_ok=True)
    with open(tfile, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    env = dict(os.environ, NFUA_SHELL_THEME="", NFUA_SHELL_THEME_FILE=tfile)
    subprocess.run([PY, CLI, "--restart"], capture_output=True, env=env, timeout=30)
    wait(lambda: status().get("grab"), 5)
    tv_open_cmd()
    check("tv: dark by the file", tv().get("mode") == "dark")
    with open(tfile, "w") as f:
        json.dump({"apps": "dark", "shell": "light"}, f)
    check("tv: switches to light while open (shell key)", bool(wait(lambda: tv().get("mode") == "light", 3)), str(tv().get("mode")))
    pointer(5, tv()["area"][1] + tv()["area"][3] - 5)
    time.sleep(0.3)
    p = shot("taskview-light.png")
    if p:
        bg = png_pixel(p, 4, tv()["strip_h"] + 4)
        check("tv: light background", bg == (0xe3, 0xe3, 0xe3), str(bg))
        sys.path.insert(0, os.environ.get("NFUA_COMMON", ""))
        from nfua_common import theme as wtheme
        check("tv: light text contrast >= 4.5", wtheme.contrast("#000000", "#e3e3e3") >= 4.5
              and wtheme.contrast("#000000", "#ececec") >= 4.5)
    st = status().get("taskview") or {}
    check("tv: --status says light, shell", st.get("theme") == "light" and st.get("theme_which") == "shell", str(st)[:160])
    tv_close()
    with open(tfile, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    subprocess.run([PY, CLI, "--restart"], capture_output=True, timeout=30)
    wait(lambda: status().get("grab"), 5)
    wait(lambda: (ask("reload"), (status().get("taskview") or {}).get("grab"))[1], 5, 0.3)
    tv_open_cmd()
    p = shot("taskview-dark.png")
    check("tv: dark picture again after the restart", p is not None and tv().get("mode") == "dark")
    # ---- Snap left from the menu: left half, then Snap Assist for the right half
    t = tv()
    snapper = t["tiles"][0]["xid"]
    tv_click(t["tiles"][0]["pic"], 3)
    wait(lambda: tv().get("menu"), 2)
    tap("Down")
    tap("Return")
    check("tv: Snap left closes Task View", bool(wait(lambda: not tv().get("open"), 2)))
    wa = X.longs(X.root, "_NET_WORKAREA")[:4]
    want = (wa[0], wa[1], wa[2] // 2, wa[3])
    ok = wait(lambda: frame_rect(snapper) == want, 3)
    check("tv: the window takes the left half", bool(ok), "%s want %s" % (frame_rect(snapper), want))
    ok = wait(lambda: (state().get("snap") or {}).get("area") == "left", 3)
    check("tv: Snap Assist offers the others for the right half", bool(ok), str(state().get("snap")))
    tap("Escape")
    wait(lambda: not state().get("open"), 2)
    float_window(snapper)
    # ---- a click on a desktop switches to it and closes Task View
    tv_open_cmd()
    tv_click(tv()["desks"][1]["thumb"])
    check("tv: click on desktop 2 switches there and closes", bool(wait(lambda: curdesk() == 1 and not tv().get("open"), 2)),
          str(curdesk()))
    check("tv: state file closed after a desktop switch", tv_word() == "closed", str(tv_word()))
    # ---- the Win+Ctrl commands (what the Xfce shortcuts run)
    def cmd(*a):
        r = subprocess.run([PY, CLI, "--desktop"] + list(a), capture_output=True, text=True)
        return r.returncode, r.stdout
    rc, out = cmd("right")
    check("tv: --desktop right on the last desktop does nothing (no wrap, as the original)", rc == 1 and curdesk() == 1, out)
    rc, out = cmd("left")
    check("tv: --desktop left", rc == 0 and wait(lambda: curdesk() == 0, 2), out)
    rc, out = cmd("new")
    check("tv: --desktop new adds one and goes there", rc == 0 and wait(lambda: ndesks() == 3 and curdesk() == 2, 2), out)
    rc, out = cmd("close")
    check("tv: --desktop close closes the current one, left neighbour shown",
          rc == 0 and wait(lambda: ndesks() == 2 and curdesk() == 1, 2), out)
    X.root_message("_NET_CURRENT_DESKTOP", X.root, [0, 0])
    wait(lambda: curdesk() == 0, 2)
    # ---- in Task View: Win+Ctrl+D new desktop, Win+Ctrl+F4 close it
    tv_open_cmd()
    keys.press("ctrl+super+d", step=0.01)
    check("tv: Win+Ctrl+D in Task View: new desktop, switched, closed",
          bool(wait(lambda: ndesks() == 3 and curdesk() == 2 and not tv().get("open"), 2)), "%d %d" % (ndesks(), curdesk()))
    tv_open_cmd()
    keys.press("ctrl+super+F4", step=0.01)
    check("tv: Win+Ctrl+F4 closes the current desktop",
          bool(wait(lambda: ndesks() == 2 and curdesk() == 1 and not tv().get("open"), 2)), "%d %d" % (ndesks(), curdesk()))
    X.root_message("_NET_CURRENT_DESKTOP", X.root, [0, 0])
    wait(lambda: curdesk() == 0, 2)
    # ---- Enter switches to the selected window; Esc and a click on nothing close
    tv_open_cmd()
    target = tv()["tiles"][2]["xid"]
    tap("Right")
    tap("Right")
    tap("Return")
    check("tv: Enter activates the selected window", bool(wait(lambda: active() == target and not tv().get("open"), 2)))
    tv_open_cmd()
    check("tv: state file open again", tv_word() == "open", str(tv_word()))
    tap("Escape")
    check("tv: Esc closes", bool(wait(lambda: not tv().get("open"), 2)) and tv_word() == "closed", str(tv_word()))
    tv_open_cmd()
    a = tv()["area"]
    pointer(a[0] + 10, a[1] + a[3] - 10)
    click()
    check("tv: a click on nothing closes", bool(wait(lambda: not tv().get("open"), 2)) and tv_word() == "closed",
          str(tv_word()))
    # ---- quit removes the state file; a file left behind (kill -9) is cleared by the next start
    tv_open_cmd()
    subprocess.run([PY, CLI, "--quit"], capture_output=True, timeout=30)
    check("tv: --quit with Task View open removes the state file", wait(lambda: tv_word() is None, 3) is True, str(tv_word()))
    with open(os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-alttab-taskview.state"), "w") as f:
        f.write("open\n")
    subprocess.run([PY, CLI, "--start"], capture_output=True, timeout=30)
    wait(lambda: status().get("grab"), 5)
    check("tv: a stale 'open' file says closed after the start", tv_word() == "closed", str(tv_word()))
    wait(lambda: (ask("reload"), (status().get("taskview") or {}).get("grab"))[1], 5, 0.3)
    # ---- closed again: no work
    time.sleep(1.0)
    pid = daemon_pid()
    c0, s0 = cpu_ticks(pid), ctx_switches(pid)
    time.sleep(3)
    c1, s1 = cpu_ticks(pid), ctx_switches(pid)
    check("tv: closed = no CPU, no wake-ups, nothing redirected", c1 - c0 == 0 and s1 - s0 <= 2
          and status().get("redirected_now") == 0, "%d ticks %d switches" % (c1 - c0, s1 - s0))
    st = status().get("taskview") or {}
    print("  info task view stats: %s" % st.get("stats"))


def scale_of(env, cfg=None):
    """desktop_scale() of the daemon for this environment / config, from a fresh python."""
    code = ("import sys, json; sys.path.insert(0, %r); import nfua_alttab as m; "
            "v = m.desktop_scale(json.loads(sys.argv[1]), env=json.loads(sys.argv[2])); "
            "print(json.dumps([float(v), type(v).__name__, 25 * v, 100 // v, 1 // v if v < 1 else None]))" % ROOT)
    r = subprocess.run([PY, "-c", code, json.dumps(cfg or {}), json.dumps(env)], capture_output=True, text=True, timeout=20)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return r.stderr[-300:]


def sec_scales():
    print("scales 100 / 150 / 200 / 250 % (Qt's factor, not the GDK integer)")
    # ---- where the factor comes from
    got = scale_of({"QT_SCREEN_SCALE_FACTORS": "1.5", "GDK_SCALE": "1"})
    check("scale: Qt 1.5 / GDK 1 -> 1.5 (fractional, whole px: 25 * s = 38, 100 // s = 66)",
          got[:4] == [1.5, "Scale", 38, 66], str(got))
    got = scale_of({"QT_SCREEN_SCALE_FACTORS": "2.5", "GDK_SCALE": "2"})
    check("scale: Qt 2.5 / GDK 2 -> 2.5", got[:4] == [2.5, "Scale", 63, 40], str(got))
    got = scale_of({"QT_SCREEN_SCALE_FACTORS": "2", "GDK_SCALE": "2"})
    check("scale: Qt 2 -> plain int 2 (200 % runs the old integer code)", got[:4] == [2.0, "int", 50, 50], str(got))
    got = scale_of({"QT_SCREEN_SCALE_FACTORS": "HDMI-0=1"})
    check("scale: Qt 1 -> plain int 1", got[:2] == [1.0, "int"], str(got))
    got = scale_of({"GDK_SCALE": "2"})
    check("scale: no Qt factor -> GDK_SCALE 2", got[:2] == [2.0, "int"], str(got))
    got = scale_of({"QT_SCREEN_SCALE_FACTORS": "2"}, {"scale": 1.5})
    check("scale: the config's scale wins over the session's", got[:2] == [1.5, "Scale"], str(got))
    # ---- the daemon started with Qt's factor 1.5 (GDK integer 1) draws at 1.5
    cfg_path = os.environ["NFUA_ALTTAB_CONFIG"]
    cfg_before = open(cfg_path).read() if os.path.exists(cfg_path) else None
    subprocess.run([PY, CLI, "--quit"], capture_output=True, timeout=30)
    wait(lambda: daemon_pid() is None, 5)
    env = dict(os.environ, QT_SCREEN_SCALE_FACTORS="1.5", GDK_SCALE="1")
    env.pop("NFUA_ALTTAB_SCALE", None)
    d = subprocess.Popen([PY, CLI, "--daemon"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(d)
    wait(lambda: status().get("grab"), 8)
    check("scale: daemon with QT_SCREEN_SCALE_FACTORS=1.5 GDK_SCALE=1 draws at 1.5", status().get("scale") == 1.5,
          str(status().get("scale")))
    subprocess.run([PY, CLI, "--quit"], capture_output=True, timeout=30)
    try:
        d.wait(10)
    except subprocess.TimeoutExpired:
        d.kill()
    subprocess.run([PY, CLI, "--start"], capture_output=True, timeout=30)
    wait(lambda: status().get("grab"), 5)
    check("scale: back to the session's 2 after a normal start", status().get("scale") == 2, str(status().get("scale")))
    # ---- Alt+Tab and Task View at each scale (config override, live reload)
    base = base_windows()
    activate(base[-1])
    d_shots = os.environ.get("NFUA_ALTTAB_SHOTS") or os.path.join(W, "shots")
    os.makedirs(d_shots, exist_ok=True)
    log0 = os.path.getsize(os.environ["NFUA_ALTTAB_LOG"]) if os.path.exists(os.environ["NFUA_ALTTAB_LOG"]) else 0
    ref = {}
    pngs = {}
    boxes_at = {}
    for S in (1, 1.5, 2.5, 2, 0):
        tag = "%g" % S if S else "default"
        set_config(scale=S)
        want = S or 2
        check("scale %s: --status says %g" % (tag, want), status().get("scale") == want, str(status().get("scale")))
        ok = open_panel()
        st = state()
        path = os.path.join(d_shots, "scale-%s-alttab.png" % tag)
        r = ask("shot " + path) if ok else None
        tap("Escape")
        key("Alt_L", False)
        wait(lambda: not state().get("open"), 2)
        pngs[S] = path
        boxes_at[S] = (status().get("scale"), st.get("panel"), st.get("thumb_h"), st.get("tiles"))
        size = None
        if r and os.path.exists(path):
            import cairo
            srf = cairo.ImageSurface.create_from_png(path)
            size = [srf.get_width(), srf.get_height()]
        panel = st.get("panel") or [0, 0, 0, 0]
        if S == 1:
            ref["thumb"] = st.get("thumb_h")
        fits = panel[2] <= 3840 * 0.9 + 1 and panel[3] <= 2160 * 0.9 + 1 and panel[2] > 0
        check("scale %s: Alt+Tab opens, panel fits, picture = panel size" % tag,
              ok and fits and size == panel[2:], "%s %s" % (panel, size))
        if S and S != 1 and ref.get("thumb"):
            th = st.get("thumb_h") or 0
            check("scale %s: picture height = 100 %% height x %g (whole px)" % (tag, S),
                  th == int(ref["thumb"] * S + 0.5) or (S > 2 and 0 < th < ref["thumb"] * S), "%s vs %s" % (th, ref["thumb"]))
        print("  info picture %s" % path)
        tv_open_cmd()
        t = tv()
        if S == 1:
            ref["strip"] = t.get("strip_h")
        tvp = shot("scale-%s-taskview.png" % tag)
        boxes = [x["box"] for x in t.get("tiles", [])] + [x["box"] for x in t.get("desks", [])]
        whole = all(isinstance(v, int) for b in boxes for v in b) and isinstance(t.get("strip_h"), int)
        check("scale %s: Task View opens, whole-px boxes, strip = 100 %% strip x %g" % (tag, want),
              bool(t.get("open")) and tvp and whole and len(t.get("tiles", [])) >= 4
              and t.get("strip_h") == int(ref["strip"] * want + 0.5), "%s %s" % (t.get("strip_h"), ref))
        tv_close()
    check("scale: config 2 and the session's own 2 give the same scale, panel and tile boxes",
          boxes_at[2] == boxes_at[0] and boxes_at[2][1], "%s | %s" % (str(boxes_at[2])[:200], str(boxes_at[0])[:200]))
    log = open(os.environ["NFUA_ALTTAB_LOG"]).read()[log0:] if os.path.exists(os.environ["NFUA_ALTTAB_LOG"]) else ""
    check("scale: no error in the log while switching scales", "Traceback" not in log and "Error" not in log, log[-400:])
    if cfg_before is None:
        os.unlink(cfg_path)
    else:
        with open(cfg_path, "w") as f:
            f.write(cfg_before)
    ask("reload")
    wait(lambda: status().get("grab"), 5)


def screen_png(path, half=True):
    """The PRIVATE test screen as a PNG (half size by default): what the user would see."""
    import cairo
    w, h = 3840, 2160
    img = xmod._x.XGetImage(X.d, X.root, 0, 0, w, h, 0xFFFFFFFF, 2)
    data = bytearray(ctypes.string_at(img.contents.data, w * h * 4))
    xmod._x.XDestroyImage(img)
    srf = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, w, h, w * 4)
    if half:
        out = cairo.ImageSurface(cairo.FORMAT_RGB24, w // 2, h // 2)
        cr = cairo.Context(out)
        cr.scale(0.5, 0.5)
        cr.set_source_surface(srf, 0, 0)
        cr.paint()
        srf = out
    srf.write_to_png(path)
    return path


def geofile():
    from nfua_common import taskbar
    return taskbar.geometry_file()


def sec_edges():
    print("taskbar on any edge (notes/taskbar-geometry.md): Alt+Tab centred on the work area, Task View covers it")
    d_shots = os.environ.get("NFUA_ALTTAB_SHOTS") or os.path.join(W, "shots")
    os.makedirs(d_shots, exist_ok=True)
    base = base_windows()
    activate(base[-1])
    # ---- no taskbar file, no dock: as before (centred on the screen, Task View = the screen)
    if os.path.exists(geofile()):
        os.unlink(geofile())
    ok = open_panel()
    p0 = state().get("panel") or [0, 0, 0, 0]
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    c0 = (p0[0] + p0[2] / 2, p0[1] + p0[3] / 2)
    check("no taskbar file: Alt+Tab centred on the screen", ok and abs(c0[0] - 1920) <= 1 and abs(c0[1] - 1080) <= 1, str(p0))
    for edge, thick in (("bottom", 92), ("top", 92), ("left", 124), ("right", 124)):
        if os.path.exists(geofile()):
            os.unlink(geofile())
        dock = subprocess.Popen([PY, os.path.join(HERE, "strutdock.py"), str(thick), edge], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, text=True)
        dock.stdout.readline()
        rect = {"bottom": [0, 2160 - thick, 3840, thick], "top": [0, 0, 3840, thick],
                "left": [0, 0, thick, 2160], "right": [3840 - thick, 0, thick, 2160]}[edge]
        want = {"bottom": [0, 0, 3840, 2160 - thick], "top": [0, thick, 3840, 2160 - thick],
                "left": [thick, 0, 3840 - thick, 2160], "right": [0, 0, 3840 - thick, 2160]}[edge]
        wait(lambda: list(X.longs(X.root, "_NET_WORKAREA")[:4]) == want, 3)
        net = list(X.longs(X.root, "_NET_WORKAREA")[:4])
        # Task View with only the strut (no file yet): _NET_WORKAREA, as before
        tv_open_cmd()
        a_net = tv().get("area")
        tv_close()
        check("%s bar, no file: Task View covers _NET_WORKAREA" % edge, a_net == net, "%s vs %s" % (a_net, net))
        os.makedirs(os.path.dirname(geofile()), exist_ok=True)
        with open(geofile() + ".tmp", "w") as f:
            json.dump({"version": 1, "edge": edge, "rect": rect, "shown_rect": rect, "workarea": want, "scale": 2,
                       "monitor": [0, 0, 3840, 2160], "autohide": {"on": False, "shown": True}}, f)
        os.replace(geofile() + ".tmp", geofile())
        ok = open_panel()
        p = state().get("panel") or [0, 0, 0, 0]
        pic = screen_png(os.path.join(d_shots, "edge-%s-alttab.png" % edge))
        tap("Escape")
        key("Alt_L", False)
        wait(lambda: not state().get("open"), 2)
        cx, cy = p[0] + p[2] / 2, p[1] + p[3] / 2
        wcx, wcy = want[0] + want[2] / 2, want[1] + want[3] / 2
        inside = p[0] >= want[0] and p[1] >= want[1] and p[0] + p[2] <= want[0] + want[2] and p[1] + p[3] <= want[1] + want[3]
        check("%s bar: Alt+Tab centred on the work area, off the bar" % edge,
              ok and abs(cx - wcx) <= 1 and abs(cy - wcy) <= 1 and inside, "panel %s work area %s" % (p, want))
        print("  info picture %s" % pic)
        tv_open_cmd()
        t = tv()
        pic = screen_png(os.path.join(d_shots, "edge-%s-taskview.png" % edge))
        bar_px = (rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
        bar_seen = pixel(*bar_px)
        tv_close()
        boxes = [x["box"] for x in t.get("tiles", [])] + [x["box"] for x in t.get("desks", [])] + [t.get("new") or [0, 0, 0, 0]]
        boxes_in = all(b[0] >= want[0] and b[1] >= want[1] and b[0] + b[2] <= want[0] + want[2]
                       and b[1] + b[3] <= want[1] + want[3] for b in boxes)
        check("%s bar: Task View covers the work area, everything inside it" % edge,
              t.get("area") == want and boxes_in and len(t.get("tiles", [])) >= 4, "%s %s" % (t.get("area"), want))
        dark = max(bar_seen) < 0x30                 # Task View's dark background would be there
        check("%s bar: the bar stays visible while Task View is open" % edge, not dark, str(bar_seen))
        print("  info picture %s" % pic)
        dock.stdin.close()
        dock.wait(5)
        wait(lambda: list(X.longs(X.root, "_NET_WORKAREA")[:4]) == [0, 0, 3840, 2160], 3)
    os.unlink(geofile())
    # ---- a broken file = no taskbar
    os.makedirs(os.path.dirname(geofile()), exist_ok=True)
    with open(geofile(), "w") as f:
        f.write("{broken")
    ok = open_panel()
    p = state().get("panel") or [0, 0, 0, 0]
    tap("Escape")
    key("Alt_L", False)
    wait(lambda: not state().get("open"), 2)
    check("broken file: Alt+Tab as before (same box as with no file)", ok and p == p0, "%s vs %s" % (p, p0))
    os.unlink(geofile())


def sec_rename():
    """NFUA phase 4: no runtime file of the legacy name (H-29), the settings folder move and the
    legacy environment variables (all on stand-ins: the sandbox, its own runtime folders)."""
    print("rename")
    pid = daemon_pid()
    code = ("import sys, json; sys.path.insert(0, %r); import nfua_alttab as m; "
            "print(json.dumps([m.sock_path(), m.lock_path(), m.old_runtime_files()]))" % ROOT)
    r = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=30)
    try:
        new_sock, new_lock, olds = json.loads(r.stdout)
    except ValueError:
        new_sock = new_lock = None
        olds = []
    check("rename: socket and lock carry the new name",
          bool(new_sock) and os.path.basename(new_sock).startswith("nfua-alttab:") and os.path.exists(new_sock)
          and os.path.basename(new_lock).startswith("nfua-alttab:") and os.path.exists(new_lock), r.stdout + r.stderr)
    rt = os.environ["XDG_RUNTIME_DIR"]
    made = sorted(n for n in os.listdir(rt) if n.startswith(OLD))
    check("rename (H-29): no runtime file of the old name exists while the daemon runs (socket, lock, state)",
          len(olds) == 2 and all(os.path.basename(f).startswith(OLD + ":") for f in olds) and made == [],
          str((olds, made)))

    # the settings folder: copied once from the old name; config file / runtime of the sandbox's own
    m = os.path.join(W, "mig")
    cfg, run = os.path.join(m, "config"), os.path.join(m, "run")
    os.makedirs(os.path.join(cfg, OLD), exist_ok=True)
    os.makedirs(run, mode=0o700, exist_ok=True)
    with open(os.path.join(cfg, OLD, "config.json"), "w") as f:
        json.dump({"show_delay_ms": 333}, f)
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_ALTTAB_CONFIG", OLD_ENV_CONFIG)}
    env.update(XDG_CONFIG_HOME=cfg, XDG_RUNTIME_DIR=run)

    def get(e, key="show_delay_ms"):
        r = subprocess.run([PY, CLI, "--get", key], capture_output=True, text=True, env=e, timeout=30)
        try:
            return json.loads(r.stdout)
        except ValueError:
            return r.stdout + r.stderr
    v = get(env)
    new_file = os.path.join(cfg, "nfua", "alttab", "config.json")
    check("migrate: the old settings are read from the new folder", v == 333 and os.path.exists(new_file), str(v))
    check("migrate: the new folder says where it came from",
          os.path.exists(os.path.join(cfg, "nfua", "alttab", ".migrated-from")))
    check("migrate: the old folder is still there (copied, not moved)",
          os.path.exists(os.path.join(cfg, OLD, "config.json")))
    with open(os.path.join(cfg, OLD, "config.json"), "w") as f:
        json.dump({"show_delay_ms": 444}, f)
    check("migrate: only once (a later change of the old file is not copied)", get(env) == 333)
    r = subprocess.run([PY, CLI, "--set", "show_delay_ms", "200"], capture_output=True, text=True, env=env, timeout=30)
    check("migrate: --set writes the new file only", r.returncode == 0
          and json.load(open(new_file)).get("show_delay_ms") == 200
          and json.load(open(os.path.join(cfg, OLD, "config.json"))).get("show_delay_ms") == 444,
          r.stdout + r.stderr)
    code = ("import sys; sys.path.insert(0, %r); import install; print(install.migrate_config()); "
            "import os; print(sorted(os.listdir(%r))); print(install.unmigrate_config()); "
            "print(sorted(os.listdir(%r)))" % (ROOT, cfg, cfg))
    r = subprocess.run([PY, "-c", code], capture_output=True, text=True, env=env, timeout=30)
    lines = r.stdout.splitlines()
    check("install: the old settings folder is renamed <old>.migrated-<date>", len(lines) == 4
          and repr(OLD) not in lines[1] and OLD + ".migrated-" in lines[1], r.stdout + r.stderr)
    check("install --undo: the old settings folder gets its name back", len(lines) == 4
          and repr(OLD) in lines[3] and "migrated" not in lines[3], r.stdout + r.stderr)
    # the old environment variable is still read when the new one is not set
    old_env_file = os.path.join(m, "oldenv.json")
    with open(old_env_file, "w") as f:
        json.dump({"show_delay_ms": 555}, f)
    check("env: the old config variable is read when $NFUA_ALTTAB_CONFIG is not set",
          get(dict(env, **{OLD_ENV_CONFIG: old_env_file})) == 555)
    check("env: $NFUA_ALTTAB_CONFIG wins over the old name",
          get(dict(env, NFUA_ALTTAB_CONFIG=new_file, **{OLD_ENV_CONFIG: old_env_file})) == 200)


def sec_lock():
    """Own-window keyboard grab + LockWatch closing Switcher/Task View and blocking open while locked."""
    print("lockwatch and own-window grab")
    # 1. X.grab_keyboard(0, win): unmapped win falls back to root; mapped win holds grab on win itself
    libx = ctypes.CDLL(ctypes.util.find_library("X11"))
    libx.XCreateSimpleWindow.restype = ctypes.c_ulong
    libx.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
    libx.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    libx.XUnmapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    libx.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    win = libx.XCreateSimpleWindow(X.d, X.root, 0, 0, 100, 100, 0, 0, 0)
    X.sync()
    x2 = xmod.X()
    try:
        fb_ok = X.grab_keyboard(0, win)
        fb_busy = not x2.grab_keyboard(0)
        if not fb_busy:
            x2.ungrab_keyboard()
        X.ungrab_keyboard()
        X.sync()
        check("grab_keyboard(win): unmapped window falls back to root", fb_ok and fb_busy, str((fb_ok, fb_busy)))

        libx.XMapWindow(X.d, win)
        X.sync()
        mapped = wait(lambda: (a := X.attributes(win)) is not None and a.map_state == 2, 2)
        check("grab_keyboard(win): test window mapped", bool(mapped))
        own_ok = X.grab_keyboard(0, win)
        own_busy = not x2.grab_keyboard(0)
        if not own_busy:
            x2.ungrab_keyboard()
        libx.XUnmapWindow(X.d, win)
        X.sync()
        # Unmapping the grab window releases the keyboard automatically iff the grab was on `win` (not root)
        released_on_unmap = wait(lambda: x2.grab_keyboard(0), 2)
        if released_on_unmap:
            x2.ungrab_keyboard()
        X.ungrab_keyboard()
        X.sync()
        check("grab_keyboard(win): mapped window grabs win itself (unmap releases grab)",
              own_ok and own_busy and released_on_unmap, str((own_ok, own_busy, released_on_unmap)))
    finally:
        libx.XDestroyWindow(X.d, win)
        X.sync()

    # 2. LockWatch closes active Switcher and gates Switcher, Snap Assist, and Task View
    wins = base_windows()
    check("lockwatch: session-bus watcher ready",
          bool(wait(lambda: (status().get("lockwatch") or {}).get("lock_screen_signal"), 5)),
          str(status().get("lockwatch")))
    check("lockwatch: sticky switcher opens", open_panel(ctrl=True))
    key("Alt_L", False)
    key("Control_L", False)
    time.sleep(0.1)
    held_by_daemon = not X.grab_keyboard(0)
    if not held_by_daemon:
        X.ungrab_keyboard()
    check("lockwatch: switcher holds keyboard grab before lock", held_by_daemon)
    subprocess.run(["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
                    "--signal", "io.github.nfuaos.LockScreen.Locking"], check=True)
    check("lockwatch: Switcher closes immediately on lock signal",
          bool(wait(lambda: not state().get("open") and (status().get("lockwatch") or {}).get("locked"), 2)),
          str((state().get("open"), status().get("lockwatch"))))
    freed = wait(lambda: X.grab_keyboard(0) and (X.ungrab_keyboard() or True), 2)
    check("lockwatch: keyboard grab released on lock", bool(freed))

    check("lockwatch: Task View refused while locked",
          ask("taskview") == {"open": False, "why": "locked"}, str(ask("taskview")))
    snap_r = ask("snap %d left 0 0 3840 2068" % wins[0])
    check("lockwatch: Snap Assist refused while locked",
          snap_r == {"shown": False, "why": "locked"}, str(snap_r))
    key("Alt_L", True)
    tap("Tab")
    key("Alt_L", False)
    time.sleep(0.15)
    check("lockwatch: Alt+Tab refused while locked", not state().get("open"), str(state()))

    # 3. Restart unlocked, open Task View, and confirm LockWatch closes Task View on lock
    subprocess.run([PY, CLI, "--restart"], capture_output=True, text=True, timeout=20)
    wait(lambda: status().get("grab") and (status().get("lockwatch") or {}).get("lock_screen_signal"), 5)
    check("lockwatch: Task View opens when unlocked", bool(tv_open_cmd()) and tv().get("grabbed") is True, str(tv()))
    subprocess.run(["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
                    "--signal", "io.github.nfuaos.LockScreen.Locking"], check=True)
    check("lockwatch: Task View closes immediately on lock signal",
          bool(wait(lambda: not tv().get("open"), 2)), str(tv().get("open")))
    tv_freed = wait(lambda: X.grab_keyboard(0) and (X.ungrab_keyboard() or True), 2)
    check("lockwatch: Task View keyboard grab released on lock", bool(tv_freed))

    # Restore unlocked daemon for any later section
    subprocess.run([PY, CLI, "--restart"], capture_output=True, text=True, timeout=20)
    wait(lambda: status().get("grab") and (status().get("lockwatch") or {}).get("lock_screen_signal"), 5)


def sec_grableak():
    """R24 regression: X errors, vanished target windows, sticky cancel, empty workspace, and Task View
    close must never leave an active XGrabKeyboard held while open=false, shown=false."""
    print("grab leak regression (R24)")

    def raw_grab_rc(conn):
        rc = xmod._x.XGrabKeyboard(conn.d, conn.root, 0, 1, 1, 0)
        if rc == 0:
            xmod._x.XUngrabKeyboard(conn.d, 0)
            conn.sync()
        return rc

    x2 = xmod.X()
    try:
        # 1. BadWindow X error on grab_keyboard(win) falls back cleanly to root and ungrab frees immediately
        libx = ctypes.CDLL(ctypes.util.find_library("X11"))
        libx.XCreateSimpleWindow.restype = ctypes.c_ulong
        libx.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
        libx.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        dead = libx.XCreateSimpleWindow(X.d, X.root, 0, 0, 50, 50, 0, 0, 0)
        libx.XDestroyWindow(X.d, dead)
        X.sync()
        err0 = xmod.X.errors
        ok_bad = X.grab_keyboard(0, dead)
        err_bumped = xmod.X.errors > err0
        busy_rc = raw_grab_rc(x2)
        X.ungrab_keyboard()
        free_rc = raw_grab_rc(x2)
        check("R24 BadWindow grab_keyboard falls back to root and ungrab releases (rc==0)",
              ok_bad and err_bumped and X.grab_window == 0 and busy_rc == 1 and free_rc == 0,
              str((ok_bad, err_bumped, busy_rc, free_rc)))

        # 2. Target window vanishes mid-Alt+Tab grab -> commit/close immediately frees keyboard
        wins = base_windows()
        p_van, [w_van] = fakewin(1, "--size", "800x600")
        activate(w_van)
        activate(wins[0])
        check("R24 vanish mid-Alt+Tab: panel opens", open_panel())
        check("R24 vanish mid-Alt+Tab: daemon holds grab while open", raw_grab_rc(x2) == 1)
        p_van.kill()
        p_van.wait(5)
        if p_van in procs:
            procs.remove(p_van)
        wait(lambda: w_van not in clients(), 3)
        key("Alt_L", False)
        check("R24 vanish mid-Alt+Tab: switcher closes",
              bool(wait(lambda: not status().get("open") and not status().get("shown"), 2)),
              str(status()))
        st = status()
        rc = raw_grab_rc(x2)
        check("R24 vanish mid-Alt+Tab: another X11 client XGrabKeyboard rc==0 (not AlreadyGrabbed)",
              rc == 0 and st.get("keyboard_grabbed") is False, str((rc, st.get("keyboard_grabbed"))))

        # 3. Quick tap with target window vanishing before release -> grab released immediately
        p_qt, [w_qt] = fakewin(1, "--size", "800x600")
        activate(w_qt)
        activate(wins[0])
        key("Alt_L", True)
        tap("Tab", 0.01)
        p_qt.kill()
        p_qt.wait(5)
        if p_qt in procs:
            procs.remove(p_qt)
        key("Alt_L", False)
        check("R24 quick-tap vanish: switcher closes",
              bool(wait(lambda: not status().get("open") and not status().get("shown"), 2)),
              str(status()))
        st = status()
        rc = raw_grab_rc(x2)
        check("R24 quick-tap vanish: another X11 client XGrabKeyboard rc==0",
              rc == 0 and st.get("keyboard_grabbed") is False, str((rc, st.get("keyboard_grabbed"))))

        # 4. Sticky Ctrl+Alt+Tab + window vanishes + Esc cancel -> grab released immediately
        p_st, [w_st] = fakewin(1, "--size", "800x600")
        activate(w_st)
        check("R24 sticky cancel: sticky switcher opens", open_panel(ctrl=True))
        key("Alt_L", False)
        key("Control_L", False)
        time.sleep(0.08)
        check("R24 sticky cancel: daemon holds grab while open", raw_grab_rc(x2) == 1)
        p_st.kill()
        p_st.wait(5)
        if p_st in procs:
            procs.remove(p_st)
        wait(lambda: w_st not in clients(), 3)
        tap("Escape")
        check("R24 sticky cancel: switcher closes on Esc",
              bool(wait(lambda: not status().get("open") and not status().get("shown"), 2)),
              str(status()))
        st = status()
        rc = raw_grab_rc(x2)
        check("R24 sticky cancel: another X11 client XGrabKeyboard rc==0",
              rc == 0 and st.get("keyboard_grabbed") is False, str((rc, st.get("keyboard_grabbed"))))

        # 5. All windows vanish mid-sticky -> auto-cancel + 0-window Alt+Tab passive grab release
        if "proc" in BASE:
            stop(BASE.pop("proc"))
            BASE.pop("xids", None)
        wait(lambda: len(clients()) == 0, 5)
        p_last, [w_last] = fakewin(1, "--size", "800x600")
        activate(w_last)
        check("R24 all-vanish sticky: opens with 1 window", open_panel(ctrl=True))
        key("Alt_L", False)
        key("Control_L", False)
        time.sleep(0.08)
        check("R24 all-vanish sticky: daemon holds grab while open", raw_grab_rc(x2) == 1)
        p_last.kill()
        p_last.wait(5)
        if p_last in procs:
            procs.remove(p_last)
        check("R24 all-vanish sticky: switcher auto-cancels when last window dies",
              bool(wait(lambda: not status().get("open") and not status().get("shown"), 3)),
              str(status()))
        st = status()
        rc = raw_grab_rc(x2)
        check("R24 all-vanish sticky: another X11 client XGrabKeyboard rc==0",
              rc == 0 and st.get("keyboard_grabbed") is False, str((rc, st.get("keyboard_grabbed"))))

        # With 0 windows, passive Alt+Tab fires and begin() returns early -> must explicitly
        # release the passive grab even while Alt_L + Tab are still held down
        key("Alt_L", True)
        key("Tab", True)
        try:
            rc_held = wait(lambda: raw_grab_rc(x2) == 0, 2)
            st = status()
            check("R24 0-window Alt+Tab (while Alt+Tab held): open=False and XGrabKeyboard rc==0",
                  bool(rc_held) and not st.get("open") and st.get("keyboard_grabbed") is False,
                  str((rc_held, st.get("open"), st.get("keyboard_grabbed"))))
        finally:
            key("Tab", False)
            key("Alt_L", False)

        # 6. Task View open + Esc close -> grab released immediately
        base_windows()
        check("R24 Task View: opens", bool(tv_open_cmd()) and tv().get("grabbed") is True, str(tv()))
        check("R24 Task View: daemon holds grab while open", raw_grab_rc(x2) == 1)
        tap("Escape")
        check("R24 Task View: closes on Esc", bool(wait(lambda: not tv().get("open"), 2)), str(tv()))
        st = status()
        rc = raw_grab_rc(x2)
        check("R24 Task View: another X11 client XGrabKeyboard rc==0",
              rc == 0 and st.get("keyboard_grabbed") is False, str((rc, st.get("keyboard_grabbed"))))
    finally:
        release_all()
        x2.close()


SECTIONS = [("install", sec_install), ("rename", sec_rename), ("quicktap", sec_quicktap), ("stepping", sec_stepping),
            ("mouse", sec_mouse), ("minimized", sec_minimized), ("live", sec_live), ("many", sec_many),
            ("filter", sec_filter), ("fullscreen", sec_fullscreen), ("thumberr", sec_thumberr),
            ("layouts", sec_layouts), ("sticky", sec_sticky), ("snap", sec_snap), ("taskview", sec_taskview), ("scales", sec_scales), ("edges", sec_edges),
            ("idle", sec_idle), ("grabheld", sec_grabheld), ("lock", sec_lock), ("grableak", sec_grableak),
            ("restart", sec_restart), ("wmrestart", sec_wmrestart), ("undo", sec_undo)]


def compositor_on():
    """The second pass runs with the harness's --compositor: say so, and fail if it is not on."""
    print("info compositor of the sandbox xfwm4: on", flush=True)


def main():
    only = None
    if os.environ.get("NFUA_ALTTAB_COMPOSITOR") == "on" and not COMPOSITOR:
        failed.append("compositor did not come on")
    elif COMPOSITOR:
        compositor_on()
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1].split(",")
        if "install" not in only:
            only.insert(0, "install")
    try:
        for name, fn in SECTIONS:
            if only and name not in only:
                continue
            try:
                fn()
            except Exception:                      # noqa: BLE001
                import traceback
                traceback.print_exc()
                failed.append(name + " (exception)")
            release_all()
            st = status()
            if st.get("open"):
                tap("Escape")
        errs = status().get("x_errors")
    finally:
        release_all()
        subprocess.run([PY, CLI, "--quit"], capture_output=True)
        for p in list(procs):
            stop(p)
        for wm in procs_wm:
            wm.terminate()
    print("\n%d passed, %d failed%s" % (passed, len(failed), (": " + "; ".join(failed)) if failed else ""))
    print("daemon X errors at the end: %s" % errs)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
