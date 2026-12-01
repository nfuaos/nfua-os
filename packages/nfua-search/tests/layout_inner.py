#!/usr/bin/env python3
"""Runs inside nfua_hidden at one screen size and scale (tests/all.sh layout): the real flyout window,
Full or Compact (config flyout.layout, Wave A item 5, 2026-11-27), next to a stand-in bottom taskbar.
No searchd (the flyout runs offline: apps, settings, the web), 16 stand-in apps "Zqlay Tool NN" in the
throwaway HOME, a dry run.  Real key presses (nfua_common.testing.keys) and clicks (xdotool mouse) on
the private screen only.

    python3 tests/layout_inner.py CASE          CASE: pc fhd hd wuxga short (see CASES)
    python3 tests/layout_inner.py --golden DIR  (by hand, against an older tree in $LAYOUT_TREE) only
                                                take the Full pictures the "pc" case compares with

Checked per case: auto picks the layout for the logical work area (screen / scale minus the bar);
the window's size in logical and in screen px; Compact: the list alone 440 px wide, at most 78 % of
the work area high, 8 or more results visible in the Apps tab, the preview pane hidden until Right
Arrow or a click on > (Left / Esc / the pane's < / the same > again hide it), Esc on the bare list
closes; the layout is chosen again at the next opening (setting changed by `--set`, work area
changed by the bar).  "pc" (this PC: 3840 x 2160 at 200 %): Full, and the picture of the window is
pixel-identical to the one the build before the layouts drew (tests/fixtures/layout-full-pc-*.png,
made with --golden from commit ce77a1b; the caret blinks, so either of its two pictures).
Pictures for the report: $LAYOUT_SHOTS (the repo's git-ignored shots/ folder from all.sh).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.environ.get("LAYOUT_TREE") or os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.dirname(TESTS))
from harness import Check                       # noqa: E402
from test_place import qt_px                    # noqa: E402
import libpath                                  # noqa: E402,F401
from nfua_common import testing                 # noqa: E402
from nfua_common.testing import keys            # noqa: E402  (real keys, private screen only)
from nfua_common.testing.hidden import shot as hshot   # noqa: E402

# name: (screen px w, h, scale, bar thickness in screen px, the layout auto must pick, the logical work area)
CASES = {
    "pc":    (3840, 2160, 2.0, 92, "full", (1920, 1034)),       # this PC: one 4K display at 200 %
    "fhd":   (1920, 1080, 1.0, 46, "full", (1920, 1034)),       # 1920 x 1080 at 100 %
    "hd":    (1366, 768, 1.25, 58, "compact", (1093, 568)),     # 1366 x 768 at 125 % (logical 1093 x 614)
    "wuxga": (1920, 1200, 1.75, 80, "compact", (1097, 640)),    # 1920 x 1200 at 175 % (logical 1097 x 686)
    "short": (1280, 612, 1.0, 46, "compact", (1280, 566)),      # a work area of 566 px height
}
FULL = (790, 646)
GOLDEN = os.path.join(TESTS, "fixtures")
QUERY = "zqlay"

check = Check()
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "refusing to run on the real display"
assert os.environ["HOME"] != os.environ.get("REAL_HOME"), "refusing the real HOME"
golden_dir = sys.argv[2] if sys.argv[1:2] == ["--golden"] else None
CASE = "pc" if golden_dir else sys.argv[1]
SW, SH, K, BAR, WANT, WORK = CASES[CASE]
SHOTS = os.environ.get("LAYOUT_SHOTS")
SB = os.path.join(os.environ.get("W") or os.environ["HOME"], "layout-sandbox")
for d in ("cfg", "cache", "data", "run"):
    os.makedirs(os.path.join(SB, d), exist_ok=True)
with open(os.path.join(SB, ".nfua-search-sandbox"), "w"):
    pass
CFG = os.path.join(SB, "cfg", "config.json")
with open(CFG, "w") as f:
    json.dump({"locations": [], "pause": {"fullscreen": False, "cpu_percent": 0}, "nightly": ""}, f)
apps = os.path.join(os.environ["HOME"], ".local", "share", "applications")
os.makedirs(apps, exist_ok=True)
for n in range(1, 17):                          # stand-in apps: enough results for a full list
    with open(os.path.join(apps, "zqlay-tool-%02d.desktop" % n), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Zqlay Tool %02d\nExec=/bin/true\nIcon=zqlay-none\n" % n)
GEO = os.path.join(SB, "taskbar-geometry.json")
env = dict(os.environ, NFUA_SEARCH_CONFIG_DIR=SB + "/cfg", NFUA_SEARCH_CACHE_DIR=SB + "/cache",
           NFUA_SEARCH_DATA_DIR=SB + "/data", NFUA_SEARCH_LOG=SB + "/log.txt", NFUA_SEARCH_DRYRUN="1",
           NFUA_SEARCH_FENCE=SB, NFUA_SEARCH_RUNTIME_DIR=SB + "/run", NFUA_TASKBAR_GEOMETRY_FILE=GEO,
           NFUA_SEARCH_SOCKET=SB + "/run/no-searchd.sock")
env.pop("QT_SCALE_FACTOR", None)
if CASE == "pc":
    # this PC's "ui" font role, read (read only) from the real home's settings: the flyout takes its font by role
    # since Wave B2 (X2) and the throwaway HOME has no desktop font of its own, so the PC's choice goes in as a
    # stand-in roles file: the picture must stay what the build before drew on this PC
    real = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_CONFIG", "XDG_DATA", "NFUA_SHELL_"))}
    real["HOME"] = os.environ["REAL_HOME"]
    fam = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import libpath; "
                          "from nfua_common import fonts; print(fonts.family('ui'))" % W],
                         capture_output=True, text=True, timeout=20, env=real).stdout.strip()
    ROLES = os.path.join(SB, "font-roles.json")
    with open(ROLES, "w") as f:
        json.dump({"ui": fam} if fam else {}, f)
    env["NFUA_SHELL_FONT_ROLES_FILE"] = ROLES
PY = sys.executable


def bar(thick=BAR, sw=SW, sh=SH):
    """The stand-in taskbar's file: a bottom bar THICK screen px high on a SW x SH screen, Start +
    Search at its left."""
    sb = int(round(52 * K))
    return {"version": 1, "scale": K, "gtk_scale": int(K), "monitor": [0, 0, sw, sh], "edge": "bottom",
            "rect": [0, sh - thick, sw, thick], "shown_rect": [0, sh - thick, sw, thick],
            "autohide": {"on": False, "shown": True},
            "parts": {"start": [0, sh - thick, sb, thick], "search": [sb, sh - thick, sb, thick]}}


def write_bar(thick=BAR, sw=SW, sh=SH):
    with open(GEO + ".tmp", "w") as f:
        json.dump(bar(thick, sw, sh), f)
    os.replace(GEO + ".tmp", GEO)


def xrandr(*args):
    return subprocess.run(["xrandr"] + list(args), capture_output=True, text=True, timeout=10)


def run(*argv, timeout=20):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


def fly(*args):
    return run(PY, os.path.join(W, "run.py"), *args).stdout.strip()


def stats():
    out = fly("--stats")
    return json.loads(out[3:]) if out.startswith("OK ") else {}


def wait(fn, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:                       # noqa: BLE001
            pass
        time.sleep(0.1)
    return False


def window(pid):
    """(X id, [x, y, w, h] in screen px) of the flyout's visible window."""
    ids = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], capture_output=True,
                         text=True, timeout=5).stdout.split()
    for wid in ids:
        out = subprocess.run(["xwininfo", "-id", wid], capture_output=True, text=True, timeout=5).stdout
        v = {k: int(n) for k, n in re.findall(r"(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)", out)}
        if len(v) == 4 and v["Width"] > 200 and v["Height"] > 200:
            return int(wid), [v["Absolute upper-left X"], v["Absolute upper-left Y"], v["Width"], v["Height"]]
    return None, None


def key(*names, settle=0.35):
    for n in names:
        keys.press(n)
    time.sleep(settle)


def mouse_away():
    subprocess.run(["xdotool", "mousemove", str(SW - 2), "2"], check=True)
    time.sleep(0.2)


def click_hit(kind, val=None):
    """Click the middle of the flyout's hit area KIND (VAL) by its logical rectangle (stats)."""
    st = stats()
    for k, v, x, y, w, h in st.get("hits", []):
        if k == kind and (val is None or v == val):
            gx, gy = st["geometry"][:2]
            subprocess.run(["xdotool", "mousemove", str(qt_px(gx + x + w // 2, K)), str(qt_px(gy + y + h // 2, K))],
                           check=True)
            time.sleep(0.15)
            subprocess.run(["xdotool", "click", "1"], check=True)
            time.sleep(0.45)
            return True
    return False


def shoot(wid, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return hshot(path, wid)


def pixels(path):
    from PyQt6.QtGui import QImage
    img = QImage(path).convertToFormat(QImage.Format.Format_RGB32)
    return (img.width(), img.height(), bytes(img.constBits().asarray(img.sizeInBytes()))) if not img.isNull() else None


def shots_of(wid, prefix, n=6):
    """N pictures of the window 0.23 s apart (the caret blinks every 0.53 s: both of its looks)."""
    out = []
    for i in range(n):
        f = os.path.join(SB, "%s-%d.png" % (prefix, i))
        if shoot(wid, f):
            out.append(f)
        time.sleep(0.23)
    return out


check.section("%s: %d x %d at %g %%, bar %d px" % (CASE, SW, SH, K * 100, BAR))
write_bar()
log = open(os.path.join(SB, "flyout.log"), "w")
p = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], stdout=log, stderr=subprocess.STDOUT, env=env)
check(wait(lambda: "geometry" in stats(), 25), "the flyout daemon answers")
check(abs((stats().get("scale") or 0) - K) < 1e-6, "Qt's device pixel ratio is %g" % K, stats().get("scale"))


def open_query(text=QUERY):
    fly("--query", text)
    ok = wait(lambda: stats().get("visible") and any(i["name"].startswith("Zqlay") for i in stats().get("items", [])), 8)
    time.sleep(0.4)
    return ok


def close():
    fly("--toggle")
    wait(lambda: not stats().get("visible"), 5)
    time.sleep(0.3)


if golden_dir:                                  # by hand: the pictures of an older build (no checks)
    mouse_away()
    open_query()
    wid, _r = window(p.pid)
    for f in shots_of(wid, "golden", 8):
        shutil.copyfile(f, os.path.join(golden_dir, os.path.basename(f)))
    close()
    fly("--quit")
    p.wait(10)
    testing.qt_exit(0)

# ---------------------------------------------------------------------------- auto picks
mouse_away()
check(open_query(), "opens with the stand-in apps found")
st = stats()
wid, r = window(p.pid)
want_wh = FULL if WANT == "full" else (440, min(FULL[1], int(WORK[1] * 0.78)))
check(st.get("layout") == WANT and st.get("layout_setting") == "auto",
      "auto picks %s for the logical work area %d x %d" % (WANT, WORK[0], WORK[1]), (st.get("layout"), st.get("work")))
check(st.get("work", [0, 0])[2:] == list(WORK), "the work area is the screen minus the bar: %d x %d" % WORK, st.get("work"))
check(st.get("geometry", [0, 0])[2:] == list(want_wh), "the flyout is %d x %d logical px" % want_wh, st.get("geometry"))
check(r is not None and r[2:] == [qt_px(want_wh[0], K), qt_px(want_wh[1], K)],
      "the X window is %d x %d screen px" % (qt_px(want_wh[0], K), qt_px(want_wh[1], K)), r)
check(r is not None and r[1] + r[3] == SH - BAR and r[0] == int(round(52 * K)),
      "it opens at the Search button, flush on the bar", (r, SH - BAR))

if WANT == "full":
    check(st.get("pane_shown") is True and st.get("row_h") == 36 and st.get("list_rect", [0])[2] == int(790 * 0.47),
          "Full: the preview pane beside the list, today's 36 px rows, list 371 px", (st.get("list_rect"), st.get("row_h")))
    key("Right")
    st2 = stats()
    check(st2.get("pane_focus") is True and st2.get("geometry") == st.get("geometry") and st2.get("expanded") is False,
          "Full: Right Arrow goes to the pane's actions, the window keeps its size", st2.get("geometry"))
    key("Escape")
    check(not stats().get("visible"), "Full: Esc closes at once (as before)")
    if CASE == "pc":                            # pixel-identical to the build before the layouts
        mouse_away()
        open_query()
        wid, r = window(p.pid)
        golden = [pixels(os.path.join(GOLDEN, n)) for n in sorted(os.listdir(GOLDEN)) if n.startswith("layout-full-pc-")]
        golden = [g for g in golden if g]
        mine = [pixels(f) for f in shots_of(wid, "now")]
        check(len(golden) == 2, "two pictures of the build before (caret on / off) in tests/fixtures", len(golden))
        same = [m is not None and m in golden for m in mine]
        check(mine and all(same), "this PC (auto = Full): every picture of the window is pixel-identical to the build "
              "before the layouts (commit ce77a1b)", same)
        check(len(set(m for m in mine if m)) <= 2, "only the caret differs between the pictures", len(set(mine)))
        if SHOTS:
            shoot(wid, os.path.join(SHOTS, "layout-full-pc.png"))
        # the screen changes while the flyout is open (a smaller monitor mode, as on a laptop dock /
        # a resolution change): the layout is chosen again at once, and back
        mouse_away()
        xrandr("--newmode", "qhd", "240", "2560", "2600", "2650", "2700", "1440", "1443", "1448", "1480")
        xrandr("--addmode", "screen", "qhd")
        write_bar(BAR, 2560, 1440)                 # the bar follows the screen (it rewrites its file)
        r1 = xrandr("--output", "screen", "--mode", "qhd")
        ok = wait(lambda: stats().get("layout") == "compact", 5)
        st = stats()
        _w, r = window(p.pid)
        want_h = int((720 - 46) * 0.78)
        check(r1.returncode == 0 and ok and st.get("visible") and st.get("geometry", [0, 0])[2:] == [440, want_h],
              "open flyout, the screen turns 2560 x 1440 (logical 1280 x 720): Compact at once, 440 x %d" % want_h,
              (r1.stderr.strip(), st.get("layout"), st.get("work"), st.get("geometry")))
        check(r is not None and r[1] + r[3] == 1440 - BAR and r[0] + r[2] <= 2560, "... still flush on the bar, on the screen",
              r)
        write_bar()
        xrandr("--output", "screen", "--mode", "3840x2160")
        ok = wait(lambda: stats().get("layout") == "full", 5)
        st = stats()
        check(ok and st.get("geometry", [0, 0])[2:] == list(FULL), "the screen back to 3840 x 2160: Full again, 790 x 646",
              (st.get("layout"), st.get("geometry")))
        close()
    else:
        # the setting is read at the next opening (no restart): compact, then auto again
        fly("--set", "flyout.layout", "compact")
        open_query()
        st2 = stats()
        check(st2.get("layout") == "compact" and st2.get("geometry", [0, 0])[2:] == [440, 646],
              "flyout.layout compact (--set, no restart): Compact at the next opening, 440 x 646 (78 % of 1034 = 806)",
              (st2.get("layout"), st2.get("geometry")))
        close()
        fly("--set", "flyout.layout", "auto")
        # a work area under 800 px high (a 300 px bar): auto turns Compact at the next opening
        write_bar(300)
        open_query()
        st2 = stats()
        check(st2.get("layout") == "compact" and st2.get("work", [0, 0])[3] == SH - 300 and
              st2.get("geometry", [0, 0])[3] == int((SH - 300) * 0.78),
              "a smaller work area (780 px high) at the next opening: Compact, %d px high" % int((SH - 300) * 0.78),
              (st2.get("layout"), st2.get("work"), st2.get("geometry")))
        close()
        write_bar()
        open_query()
        check(stats().get("layout") == "full" and stats().get("geometry", [0, 0])[2:] == list(FULL),
              "the bar back to 46 px: Full again", stats().get("geometry"))
        if SHOTS:
            wid, r = window(p.pid)
            shoot(wid, os.path.join(SHOTS, "layout-full-fhd.png"))
        close()
else:
    work_h = WORK[1]
    check(st.get("geometry", [0, 0, 0, 0])[3] <= work_h * 0.78, "height %d <= 78 %% of the work area (%d)"
          % (st.get("geometry", [0, 0, 0, 0])[3], int(work_h * 0.78)))
    check(st.get("pane_shown") is False and st.get("expanded") is False and st.get("list_rect", [0, 0, 0])[2] == 440,
          "Compact: one list 440 px wide, no preview pane", (st.get("pane_shown"), st.get("list_rect")))
    check(not any(h[0] == "act" for h in st.get("hits", [])), "Compact: no pane actions drawn while it is hidden")
    check(st.get("row_h") == 30, "Compact: tighter rows (30 px, Full 36)", st.get("row_h"))
    tabs = [h[1] for h in st.get("hits", []) if h[0] == "tab"]
    more = [h for h in st.get("hits", []) if h[0] in ("tabmore", "more")]
    check(tabs and tabs == list(range(len(tabs))) and len(tabs) < 9 and len(more) == 2,
          "Compact: the tabs that fit, the rest behind More, then ...", (tabs, [m[0] for m in more]))
    check(all(h[2] + h[4] <= 440 for h in st.get("hits", []) if h[0] in ("tab", "tabmore", "more")),
          "Compact: the tab row fits in 440 px")
    if SHOTS:
        shoot(wid, os.path.join(SHOTS, "layout-compact-%s-collapsed.png" % CASE))
    # 8-10 results: the Apps tab lists all 16 stand-in apps
    key("Tab")
    wait(lambda: stats().get("tab") == "apps" and len(stats().get("items", [])) > 10, 5)
    st = stats()
    vis = st.get("visible_results", 0)
    check(vis >= 8, "Compact: %d results visible in the Apps tab (8 or more)" % vis, st.get("list_rect"))
    lr_h = st.get("list_rect", [0, 0, 0, 0])[3]
    full_vis = 1 + max(0, (lr_h - 6 - 32 - 66 - 32) // 36)       # what Full's rows would fit in the same list
    check(vis > full_vis, "Compact rows fit more than Full's rows would (%d > %d)" % (vis, full_vis))
    key("shift+Tab")
    wait(lambda: stats().get("tab") == "all", 5)
    # ---------------------------------------------------------------- expand / collapse by key
    key("Right")
    st = stats()
    wid, r = window(p.pid)
    ew = min(FULL[0], WORK[0])
    check(st.get("expanded") is True and st.get("pane_focus") is True and st.get("pane_shown") is True,
          "Right Arrow: the preview pane comes out, the keyboard is on its actions",
          (st.get("expanded"), st.get("pane_focus")))
    check(st.get("geometry", [0, 0])[2:] == [ew, want_wh[1]] and r is not None and r[2] == qt_px(ew, K)
          and r[0] == int(round(52 * K)) and r[1] + r[3] == SH - BAR,
          "expanded: %d px wide (the list keeps 440, the pane beside it), still at the bar" % ew, (st.get("geometry"), r))
    check(any(h[0] == "act" for h in st.get("hits", [])), "expanded: the pane's actions are drawn")
    if SHOTS:
        shoot(wid, os.path.join(SHOTS, "layout-compact-%s-expanded.png" % CASE))
    key("Down")
    check(stats().get("act_sel") == 1 and stats().get("expanded"), "Down moves among the pane's actions")
    key("Left")
    st = stats()
    _w, r = window(p.pid)
    check(st.get("expanded") is False and st.get("pane_focus") is False and st.get("geometry", [0, 0])[2] == 440
          and r is not None and r[2] == qt_px(440, K), "Left Arrow: the pane goes, 440 px again", (st.get("geometry"), r))
    key("Right")
    check(stats().get("expanded") is True, "Right Arrow again: expanded")
    key("Escape")
    st = stats()
    check(st.get("visible") and st.get("expanded") is False, "Esc: the pane goes first, the flyout stays open")
    key("Escape")
    check(not stats().get("visible"), "Esc on the bare list: closed")
    # ---------------------------------------------------------------- expand / collapse by click
    mouse_away()
    open_query()
    st = stats()
    check(st.get("expanded") is False, "reopened: the list alone again")
    sel = next((i for i, it in enumerate(st.get("items", [])) if it["kind"] in ("best", "item")), None)
    check(click_hit("chev", sel), "the > of the selected result is there")
    st = stats()
    check(st.get("expanded") is True and st.get("pane_focus") is False and st.get("visible"),
          "click on >: the pane comes out (nothing opened)", (st.get("expanded"), st.get("launched")))
    check(click_hit("collapse"), "the pane's < is there")
    check(stats().get("expanded") is False and stats().get("visible"), "click on the pane's <: the pane goes")
    other = next((i for i, it in enumerate(stats().get("items", [])) if it["kind"] == "item" and i != sel), None)
    click_hit("chev", other)
    st = stats()
    check(st.get("expanded") is True and st.get("selected_name", "").startswith(("Zqlay", "zqlay")),
          "click on another row's >: that row in the pane", st.get("selected_name"))
    click_hit("chev", other)
    check(stats().get("expanded") is False, "click on the same > again (now <): the pane goes")
    check(not stats().get("launched"), "no click opened anything", stats().get("launched"))
    mouse_away()
    close()

fly("--quit")
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
text = open(os.path.join(SB, "flyout.log")).read()
check("Traceback" not in text, "no tracebacks", text[-800:])
testing.qt_exit(check.done())
