#!/usr/bin/python3
"""Scale pass, inside the whole-shell sandbox (tests/shell.sh with W10SHELL_INNER=this file and
W10SHELL_SCALE=1|1.5|2|2.5): starts the shell apps as the whole-shell test does, opens their views
and saves pictures to $SCALE_SHOTS/<percent>/<view>.png (window + its xfwm4 frame, device pixels).
Report only: no app is changed; input = mouse clicks and the apps' own command lines / sockets.
Writes $SCALE_SHOTS/<percent>/views.json: per view, ok / error, geometry, and what was run."""
import json
import os
import re
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tests"))
sys.argv = [sys.argv[0]]                         # shell_inner reads its sections from argv
import shell_inner as S                          # noqa: E402  (helpers + app starters of the whole-shell test)
from nfua_common.testing import hidden           # noqa: E402

SCALE = os.environ.get("W10SHELL_SCALE", "2")
PCT = str(round(float(SCALE) * 100))
OUT = os.path.join(os.environ["SCALE_SHOTS"], PCT)
os.makedirs(OUT, exist_ok=True)
REC = {"scale": SCALE, "gtk_scale": os.environ.get("W10SHELL_GTK_SCALE"), "xft_dpi": os.environ.get("W10SHELL_XFT_DPI"),
       "cursor": os.environ.get("W10SHELL_CURSOR"), "views": {}}
PY = S.PY
C = S.C
BIN = os.path.join(os.environ["REAL_HOME"], ".local", "bin")


def save_rec():
    with open(os.path.join(OUT, "views.json"), "w") as f:
        json.dump(REC, f, indent=1)


def frame_geometry(wid):
    """(x, y, w, h) of the window INCLUDING its xfwm4 frame (_NET_FRAME_EXTENTS), root coordinates."""
    out = S.sh("xwininfo", "-frame", "-id", wid)
    g = {k: int(v) for k, v in re.findall(r"(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)", out)}
    try:
        x, y, w, h = g["Absolute upper-left X"], g["Absolute upper-left Y"], g["Width"], g["Height"]
    except KeyError:
        return None
    m = re.search(r"_NET_FRAME_EXTENTS\(CARDINAL\) = (\d+), (\d+), (\d+), (\d+)", S.sh("xprop", "-id", wid, "_NET_FRAME_EXTENTS"))
    if m:                                        # left, right, top, bottom: xwininfo gives the client only
        l, r, t, b = map(int, m.groups())
        x, y, w, h = x - l, y - t, w + l + r, h + t + b
    return x, y, w, h


def full_shot(name):
    p = os.path.join(OUT, name + ".png")
    hidden.shot(p)
    return p


def crop_shot(name, box, pad=0):
    from PIL import Image
    tmp = os.path.join(OUT, ".full.png")
    if not hidden.shot(tmp):
        return None
    im = Image.open(tmp)
    x, y, w, h = box
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(im.width, x + w + pad), min(im.height, y + h + pad)
    p = os.path.join(OUT, name + ".png")
    im.crop((x0, y0, x1, y1)).save(p)
    os.remove(tmp)
    return p


BASE_TOPS = {}        # viewable top-level windows right after the residents came up
BASE = set()          # managed windows of the resident apps (desktop, taskbar …): never closed


def clean():
    """Close every managed window a previous view left open (dialogs owned by a resident app do
    not go when the helper that asked for them exits), so each picture shows one view only."""
    if not BASE:                                 # still starting the residents: nothing to clean yet
        return [], []
    left = [w for w in S.windows() if w["id"] not in BASE]
    for w in left:
        S.close_window(w)
    if left:
        S.wait(lambda: not [w for w in S.windows() if w["id"] not in BASE], 6)
    still = [w["title"] for w in S.windows() if w["id"] not in BASE]
    import views
    tops = views.mapped_tops()
    extra = [k for k in tops if k not in BASE_TOPS]
    if extra:                                   # unmanaged popups still up: recorded, the picture may show them
        still += ["popup %s %s" % (k, tops[k]) for k in extra]
    return [w["title"] for w in left], still


def view(name, how):
    """Run how() -> dict; record ok / error. how() saves its own pictures."""
    closed, still = clean()
    t0 = time.time()
    try:
        r = how() or {}
        r.setdefault("ok", True)
    except Exception as e:
        r = {"ok": False, "error": "%s: %s" % (type(e).__name__, e), "trace": traceback.format_exc()[-800:]}
    r["seconds"] = round(time.time() - t0, 1)
    if closed or still:
        r["cleaned_before"] = closed
        r["left_open_before"] = still
    REC["views"][name] = r
    save_rec()
    print("%s %s %s" % ("VIEW" if r.get("ok") else "MISS", name, r.get("error", r.get("note", ""))), flush=True)
    return r


def new_window(before_ids, title=None, cls=None, timeout=25):
    def found():
        for w in S.windows():
            if w["id"] in before_ids:
                continue
            if (title is None or title.lower() in w["title"].lower()) and (cls is None or cls.lower() in w["cls"].lower()):
                return w
        return None
    return S.wait(found, timeout, 0.3)


def window_view(name, argv, title=None, cls=None, settle=1.5, env=None, close=True, timeout=25):
    """Start argv, wait for its new window, picture it with its frame; close it after."""
    def how():
        before = {w["id"] for w in S.windows()}
        p = S.spawn(name, *argv, env=env)
        w = new_window(before, title, cls, timeout)
        if not w:
            return {"ok": False, "error": "no window within %d s" % timeout, "log": S.log_tail(name, 4),
                    "exit": p.poll(), "argv": argv}
        hidden.wait_painted(int(w["id"], 16), 8)
        time.sleep(settle)
        box = frame_geometry(w["id"])
        crop_shot(name, box)
        r = {"argv": argv, "title": w["title"], "cls": w["cls"], "frame": box}
        if close:
            S.close_window(w)
            S.wait(lambda: p.poll() is not None, 5)
            if p.poll() is None:
                try:
                    os.killpg(p.pid, 15)
                except OSError:
                    pass
        return r
    return view(name, how)


# --------------------------------------------------------------- the views
def residents():
    for app in ("actioncenter", "taskbar", "desktop", "explorer", "startmenu", "clipboard", "flyout", "snip",
                "watcher", "taskmgr"):
        view("start-" + app, lambda app=app: {"ok": bool(S.need(app))})
    time.sleep(3)
    BASE.update(w["id"] for w in S.windows())
    REC["base_windows"] = [w["title"] for w in S.windows()]
    sys.path.insert(0, HERE)
    import views
    BASE_TOPS.update(views.mapped_tops())
    view("screen", lambda: {"file": full_shot("screen")})
    st = S.taskbar_state() or {}
    r = st.get("rect")
    if r:
        x, y, w, h = r if isinstance(r, list) else (r["x"], r["y"], r["w"], r["h"])
        view("taskbar", lambda: {"file": crop_shot("taskbar", (x, y, w, h)), "rect": r})


def main():
    print("scale %s: gtk %s, Xft/DPI %s, cursor %s" % (SCALE, REC["gtk_scale"], REC["xft_dpi"], REC["cursor"]), flush=True)
    # what the sandbox's X resources and XSETTINGS say (written by xfsettingsd from the sandbox's xsettings.xml)
    REC["xrdb"] = S.sh("xrdb", "-query")
    save_rec()
    residents()
    import views                                 # noqa: E402  (per-app views, tools/scale-audit/views.py)
    views.run(sys.modules[__name__])
    save_rec()
    for name, p in S.procs.items():
        if p.poll() is None:
            try:
                os.killpg(p.pid, 15)
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main())
