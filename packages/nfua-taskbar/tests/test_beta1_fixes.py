#!/usr/bin/env python3
"""Beta 1 regression tests on the hidden screen (run through tests/hidden.sh; never :0):

  M-189  Modern taskbar search pill vertical inset (positive, balanced top/bottom margins inside
         bar height across 100%/150%/200%, small/normal/large, dark/light, P1 BOX x y w h preserved)
  M-197  Start 9-cube 0-px shift when Clock timer activates at 100%, 150%, and 200% HiDPI
         (classic & modern, square_rects and rendered pixel coordinates match idle with 0-px shift)

Last line: "N checks, M failed"."""
import json
import os
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)

from PIL import Image  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
SHOT = os.path.join(HERE, "shot.py")
W = os.environ["W"]
sys.path.insert(0, ROOT)
import startlogo  # noqa: E402

count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]), flush=True)
    return bool(ok)


def run_tb(*a, env=None):
    return subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, env=env, timeout=20)


def state(env=None):
    for _ in range(5):
        try:
            return json.loads(run_tb("--status", env=env).stdout)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.2)
    return {}


def wait(cond, timeout=8.0, step=0.12):
    end = time.monotonic() + timeout
    v = None
    while time.monotonic() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def start_bar(cfg, env):
    cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    p = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(p)
    st = wait(lambda: state(env).get("rect") and state(env), 12)
    return p, st


def stop_bar(p, env):
    run_tb("--quit", env=env)
    if not wait(lambda: p.poll() is not None, 6):
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    if p in procs:
        procs.remove(p)


try:
    # ================================================================ M-189: Modern search pill vertical inset
    want_bar = {
        (1.0, "small"): 30, (1.0, "normal"): 48, (1.0, "large"): 60,
        (1.5, "small"): 45, (1.5, "normal"): 72, (1.5, "large"): 90,
        (2.0, "small"): 60, (2.0, "normal"): 96, (2.0, "large"): 120,
    }
    for theme in ("dark", "light"):
        for sc, gtk in ((1.0, 1), (1.5, 1), (2.0, 2)):
            for sz in ("normal", "small", "large"):
                if theme == "light" and sz != "normal":
                    continue
                env = dict(os.environ, NFUA_SHELL_SCALE=str(sc), GDK_SCALE=str(gtk), NFUA_SHELL_THEME=theme)
                p, st = start_bar({"style": "modern", "size": sz, "search": {"mode": "box"},
                                   "start": {"command": "true"}}, env)
                bar = st.get("rect") if st else None
                sbox = (st.get("search") or {}).get("box", {}).get("rect") if st else None
                top_m = (sbox[1] - bar[1]) if (bar and sbox) else -1
                bot_m = ((bar[1] + bar[3]) - (sbox[1] + sbox[3])) if (bar and sbox) else -1
                min_inset = 6 if sz == "normal" and sc == 1.0 else (10 if sz == "normal" and sc == 1.5 else
                            (12 if sz == "normal" and sc == 2.0 else 4))
                check("M-189 %s %d%% %s: bar=%s pill=%s has positive balanced vertical inset (top=%d, bot=%d)"
                      % (theme, round(sc * 100), sz, bar and bar[3], sbox, top_m, bot_m),
                      bool(bar and sbox) and bar[3] == want_bar[(sc, sz)]
                      and top_m >= min_inset and bot_m >= min_inset and abs(top_m - bot_m) <= 1,
                      (bar, sbox, top_m, bot_m))
                stop_bar(p, env)

    # Verify P1 BOX x y w h sends the inset pill rect at 200%
    sock = os.path.join(W, "beta1-flyout.sock")
    flog = os.path.join(W, "beta1-flyout.log")
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "fakesearchbox.py"), sock, flog, "ok"],
                           stdout=subprocess.PIPE, text=True)
    procs.append(srv)
    check("M-189 P1 stand-in flyout ready", srv.stdout.readline().strip() == "ready")
    env_p1 = dict(os.environ, NFUA_SHELL_SCALE="2.0", GDK_SCALE="2", NFUA_SHELL_THEME="dark",
                  NFUA_SEARCH_FLYOUT_SOCKET=sock)
    p, st = start_bar({"style": "modern", "size": "normal", "search": {"mode": "box"},
                       "start": {"command": "true"}}, env_p1)
    sbox = (st.get("search") or {}).get("box", {}).get("rect")
    bar = st.get("rect")
    from nfua_common.testing import keys as kb, mouse  # noqa: E402
    mouse.click(sbox[0] + sbox[2] // 2, sbox[1] + sbox[3] // 2)
    wait(lambda: ((state(env_p1).get("search") or {}).get("box") or {}).get("typing"), 4)
    lines = open(flog, encoding="utf-8").read().splitlines() if os.path.exists(flog) else []
    check("M-189 P1: BOX x y w h matches inset pill inside bar height",
          bool(lines) and lines[0] == "BOX %d %d %d %d" % tuple(sbox)
          and sbox[1] > bar[1] and sbox[1] + sbox[3] < bar[1] + bar[3],
          (lines, sbox, bar))
    kb.press("Escape")
    wait(lambda: not ((state(env_p1).get("search") or {}).get("box") or {}).get("typing"), 3)
    stop_bar(p, env_p1)
    srv.terminate()
    srv.wait(5)
    procs.remove(srv)

    # ================================================================ M-197: Start 9-cube 0-px shift on timer start
    clock_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "clock")
    os.makedirs(clock_dir, exist_ok=True)
    clock_file = os.path.join(clock_dir, "state.json")

    for style in ("classic", "modern"):
        for sc, gtk in ((1.0, 1), (1.5, 1), (2.0, 2)):
            if os.path.exists(clock_file):
                os.remove(clock_file)
            env = dict(os.environ, NFUA_SHELL_SCALE=str(sc), GDK_SCALE=str(gtk), NFUA_SHELL_THEME="dark")
            p, st0 = start_bar({"style": style, "size": "normal", "start": {"command": "true", "logo_clock": True}}, env)
            time.sleep(0.2)
            st0 = state(env)
            sr0 = st0["parts"]["start"]
            shot0 = os.path.join(W, "m197-%s-%s-idle.png" % (style, sc))
            subprocess.run([sys.executable, SHOT, shot0, str(sr0[0]), str(sr0[1]), str(sr0[2]), str(sr0[3])], check=True)
            im0 = Image.open(shot0).convert("RGB")
            bg0 = im0.getpixel((1, sr0[3] // 2))
            pts0 = [(x, y) for y in range(2, sr0[3] - 2) for x in range(2, sr0[2] - 2)
                    if max(abs(a - b) for a, b in zip(im0.getpixel((x, y)), bg0)) > 20]
            bb0 = (min(x for x, _ in pts0), min(y for _, y in pts0), max(x for x, _ in pts0), max(y for _, y in pts0))
            px = st0["start"]["logo"]["px"]
            rects = startlogo.square_rects(px)
            ox, oy = bb0[0] - rects[0][0], bb0[1] - rects[0][1]

            for tname, payload, pred in (
                ("timer-lit8", {"active": {"kind": "timer", "id": "t1", "label": "Tea", "total": 16.0,
                                           "ends_at": time.time() + 15.5, "paused": False}},
                 lambda st: "clock" in ((st.get("start") or {}).get("logo", {}).get("engine", {}).get("active") or [])
                            and ((st.get("start") or {}).get("logo", {}).get("squares") or []).count("off") == 0),
                ("timer-lit4", {"active": {"kind": "timer", "id": "t1", "label": "Tea", "total": 16.0,
                                           "ends_at": time.time() + 7.5, "paused": False}},
                 lambda st: ((st.get("start") or {}).get("logo", {}).get("squares") or []).count("off") == 4),
                ("ringing", {"active": None, "ringing": [{"kind": "timer", "id": "t1", "label": "Tea",
                                                          "done_at": time.time()}]},
                 lambda st: "clock-ringing" in ((st.get("start") or {}).get("logo", {}).get("engine", {}).get("active") or [])),
            ):
                with open(clock_file + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(dict({"version": 1, "app": "nfua-clock", "show_on_logo": True,
                                    "ringing": [], "items": []}, **payload), f)
                os.replace(clock_file + ".tmp", clock_file)
                wait(lambda: (lambda s: pred(s) and s)(state(env)), 5)
                time.sleep(0.15)
                st1 = state(env)
                sr1 = st1["parts"]["start"]
                shot1 = os.path.join(W, "m197-%s-%s-%s.png" % (style, sc, tname))
                subprocess.run([sys.executable, SHOT, shot1, str(sr1[0]), str(sr1[1]), str(sr1[2]), str(sr1[3])], check=True)
                im1 = Image.open(shot1).convert("RGB")
                sq_spec = st1["start"]["logo"]["squares"]
                bad = []
                for idx, ((rx, ry, rs), sp) in enumerate(zip(rects, sq_spec)):
                    if sp == "off":
                        c_mid = im1.getpixel((ox + rx + rs // 2, oy + ry + rs // 2))
                        if max(abs(a - b) for a, b in zip(c_mid, bg0)) > 5:
                            bad.append((idx, "off-lit", c_mid))
                    else:
                        for kx, ky in ((ox + rx, oy + ry), (ox + rx + rs - 1, oy + ry),
                                       (ox + rx, oy + ry + rs - 1), (ox + rx + rs - 1, oy + ry + rs - 1)):
                            if max(abs(a - b) for a, b in zip(im1.getpixel((kx, ky)), bg0)) <= 10:
                                bad.append((idx, "corner-miss", (kx, ky), im1.getpixel((kx, ky))))
                check("M-197 %s %d%% %s: Start rect & 9-cube pixels match idle with 0-px shift"
                      % (style, round(sc * 100), tname),
                      sr0 == sr1 and st0["start"]["logo"]["geometry"] == st1["start"]["logo"]["geometry"] and not bad,
                      (sr0, sr1, bad[:4]))
            stop_bar(p, env)

    # Verify --logo-render supports 1.5x HiDPI cleanly
    pat_p = os.path.join(W, "m197-pat.json")
    out_p = os.path.join(W, "m197-btn-150.png")
    with open(pat_p, "w", encoding="utf-8") as f:
        json.dump({"builtin": "builtin:base"}, f)
    r = run_tb("--logo-render", pat_p, "--scale", "1.5", "--look", "dark", "--out", out_p,
               "--button", "--style", "modern", "--bar-size", "normal")
    im_r = Image.open(out_p).convert("RGB") if r.returncode == 0 and os.path.exists(out_p) else None
    check("M-197 --logo-render --scale 1.5 --button modern normal produces 66x72 button",
          r.returncode == 0 and im_r is not None and im_r.size == (66, 72), (r.returncode, r.stdout, r.stderr))

    # ================================================================ Tray overflow grid compaction on removal / column change
    import gi  # noqa: E402
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk  # noqa: E402
    import tray  # noqa: E402

    def grid_pos(grid, icons):
        return [(grid.child_get_property(ic, "left-attach"), grid.child_get_property(ic, "top-attach"))
                for ic in icons]

    class FakeItem:
        def __init__(self, iid):
            self.service = "svc-" + iid
            self.id = "id-" + iid
            self.ready = True
            self.icon = Gtk.EventBox()
            self.icon.item = self
            self.destroyed = False

        def text(self, _k):
            return "Active"

        def destroy(self):
            self.destroyed = True

    tr = tray.Tray.__new__(tray.Tray)
    tr.bar = type("B", (), {"cfg": type("C", (), {"error": "readonly"})()})()
    tr.cfg = {
        "order": ["id-" + ch for ch in "abcdef"],
        "shown": [],
        "new_icons": "overflow",
        "hide_passive": False,
        "show_all": False,
        "flyout_columns": 4,
    }
    tr.items = {}
    tr.renamed = []
    tr._dragging = None
    tr.gap = Gtk.Box()
    tr.icons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    tr.grid = Gtk.Grid()
    tr.empty = Gtk.Label()
    tr.chevron = type("Ch", (), {"set_visible": lambda *a: None, "set_class": lambda *a: None})()
    tr.flyout = type("Fl", (), {"get_visible": lambda self: False})()

    items_map = {}
    for ch in "abcdef":
        it = FakeItem(ch)
        tr.items[it.service] = it
        items_map[ch] = it
    tr.arrange()
    init_pos = grid_pos(tr.grid, [items_map[ch].icon for ch in "abcdef"])
    check("tray overflow initial 4-column grid places 6 hidden icons across 2 horizontal rows",
          init_pos == [(0, 0), (1, 0), (2, 0), (3, 0), (0, 1), (1, 1)], init_pos)

    # Quit early icon 'a': remaining icons including row-1 'e' and 'f' must compact left/up
    tr._removed("svc-a")
    after_quit_pos = grid_pos(tr.grid, [items_map[ch].icon for ch in "bcdef"])
    check("tray overflow compacts remaining icons after _removed() of early hidden icon",
          after_quit_pos == [(0, 0), (1, 0), (2, 0), (3, 0), (0, 1)], after_quit_pos)

    # Move 'b' to the bar and remove 'c', 'd': former row-1 icons 'e', 'f' must compact to row 0
    tr.move_icon("id-b", shown=True)
    tr._removed("svc-c")
    tr._removed("svc-d")
    after_bar_pos = grid_pos(tr.grid, [items_map[ch].icon for ch in "ef"])
    check("tray overflow compacts former lower-row icons horizontally into row 0 after move/removal",
          after_bar_pos == [(0, 0), (1, 0)], after_bar_pos)

    # Changing flyout_columns re-wraps existing hidden icons cleanly
    for ch in "gh":
        it = FakeItem(ch)
        tr.items[it.service] = it
        tr.cfg["order"].append(it.id)
        items_map[ch] = it
    tr.arrange()
    tr.cfg["flyout_columns"] = 2
    tr.arrange()
    rewrap_pos = grid_pos(tr.grid, [items_map[ch].icon for ch in "efgh"])
    check("tray overflow re-wraps existing hidden icons when flyout_columns changes",
          rewrap_pos == [(0, 0), (1, 0), (0, 1), (1, 1)], rewrap_pos)
finally:
    for p in list(procs):
        p.terminate()
    for p in list(procs):
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
