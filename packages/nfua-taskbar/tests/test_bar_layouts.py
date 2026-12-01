#!/usr/bin/env python3
"""Bar layouts of Wave B2 on a real taskbar on the hidden screen (tests/hidden.sh; never :0):

  M-54  a wide side bar (left, modern, 300 px): the running app's pill hugs its rounded tile
  M-53  the modern style, centred, a full row: the leading spacer gives way (nothing cut off), pages count
        only the buttons that fit in front of the pager, every button ends before the pager, the pager is
        drawn last
  M-50  a bar of three rows: Start, Search, Task View and the system icons one row high at the top; the tray
        icons wrap into the rows; the ^ one row high
  pager the bar's line on the pager only where the bar has its line, on its inner side (no stray line)
Last line: "N checks, M failed"."""
import json
import os
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
W = os.environ["W"]
count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]), flush=True)
    return ok


def run(*a):
    return subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=30)


def state():
    for _ in range(5):
        try:
            return json.loads(run("--status").stdout)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.3)
    return {}


def wait(cond, timeout=8.0, step=0.15):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def setv(*pairs):
    r = run("--set", *pairs)
    time.sleep(1.2)
    return r.returncode == 0


def buttons():
    return ((state().get("tasks") or {}).get("buttons")) or []


def shot(name, r):
    path = os.path.join(W, name)
    subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path] + [str(v) for v in r], capture_output=True)
    from PIL import Image
    return Image.open(path).convert("RGB")


try:
    cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "config.json"), "w") as f:
        json.dump({"items": ["start", "search", "taskview", "tasks", "tray", "network", "volume", "clock",
                             "actioncenter", "peek"],
                   "start": {"command": "true"}, "tray": {"shown": ["layapp"]}, "accent": False}, f)
    tb = subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    check("taskbar up on the hidden screen", wait(lambda: state().get("rect"), 15))
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "fakexembed.py"), "layapp", "dialog-information",
                                   os.path.join(W, "xembed.log"), "layapp"], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL))
    procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "fakewins.py"), "Lay", "1"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    check("a window's button is there", wait(lambda: any(b["windows"] for b in buttons()), 10), buttons())

    # ================================================================ M-54 wide side bar, modern
    setv("style=modern", "edge=left", "vertical_width=300")
    b = wait(lambda: next((x for x in buttons() if x["windows"] and x.get("pill_rect") and x.get("tile_rect")), None), 8)
    if check("modern, left, 300 px: the running button has a pill and a tile", bool(b), buttons()):
        p, t = b["pill_rect"], b["tile_rect"]
        gap = t[0] - (p[0] + p[2])
        check("the pill hugs the tile (on its screen side, at most 6 px away), not the bar's edge 100+ px away "
              "(gap %d px)" % gap, -p[2] <= gap <= 6, (p, t))
    setv("edge=bottom", "vertical_width=80")

    # ================================================================ M-53 modern, centred, a full row
    setv("style=modern", "alignment=center")
    crowd = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewins.py"), "Crowd", "70"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(crowd)
    st = wait(lambda: (state().get("tasks") or {}).get("pages", 1) > 1 and len(buttons()) >= 70 and state(), 20)
    if check("modern + centred + 70 windows: the row pages", bool(st), (state().get("tasks") or {}).get("pages")):
        time.sleep(1.0)
        st = state()
        ts = st["tasks"]
        pager = ts["pager"]["rect"]
        shown = [x for x in ts["buttons"] if x["page"] == ts["page"]]
        print("     (page %d: %d buttons, %d with a rect)" % (ts["page"], len(shown), sum(1 for x in shown if x["rect"] and x["rect"][2] > 0)), flush=True)
        shown = [x for x in shown if x["rect"] and x["rect"][2] > 0]
        strip = st["parts"].get("tasks")
        check("the page's buttons all end in front of the pager (%d buttons, pager at %s)" % (len(shown), pager),
              bool(shown) and pager is not None and all(x["rect"][0] + x["rect"][2] <= pager[0] for x in shown),
              [(x["rect"], pager) for x in shown[-3:]])
        check("... and inside the row's own room (none cut off at its end)", strip is not None and
              all(x["rect"][0] + x["rect"][2] <= strip[0] + strip[2] for x in shown), (strip, [x["rect"] for x in shown[-2:]]))
        check("... the pager inside the row too", strip is not None and pager[0] + pager[2] <= strip[0] + strip[2] + 1,
              (strip, pager))
        print("     (modern, centred: %d buttons a page, row %s)" % (ts["per_page"], strip), flush=True)
        check("the pager is drawn after every button (no button paints over it)", ts.get("pager_last") is True, ts.get("pager_last"))
        tray = st["parts"].get("tray") or st["parts"].get("network")
        check("the row does not run under the notification area", strip[0] + strip[2] <= tray[0] + 1, (strip, tray))
    crowd.terminate()
    crowd.wait(5)
    procs.remove(crowd)
    wait(lambda: (state().get("tasks") or {}).get("pages") == 1, 10)

    # ================================================================ the pager's line (classic)
    def pager_lines(name):
        """(pixel at the up arrow's outer edge, pixel at the down arrow's inner edge) of a crowded bar."""
        st = wait(lambda: (state().get("tasks") or {}).get("pages", 1) > 1 and state(), 20)
        if not st:
            return None
        time.sleep(1.0)
        st = state()
        up, down, bar = st["tasks"]["pager"]["up"], st["tasks"]["pager"]["down"], st["rect"]
        im = shot(name, bar)
        top = st.get("settings", {}).get("edge") == "top" or bar[1] == 0
        ux = up[0] - bar[0] + up[2] // 2 - 6
        dx = down[0] - bar[0] + down[2] // 2 - 6
        if top:
            return im.getpixel((ux, 0)), im.getpixel((dx, bar[3] - 1)), im.getpixel((3, bar[3] - 1))
        return im.getpixel((ux, 0)), im.getpixel((dx, bar[3] - 1)), im.getpixel((3, 0))

    setv("style=classic")
    crowd = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewins.py"), "Crowd", "70"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(crowd)
    px = pager_lines("pager-bottom.png")
    if check("classic bottom bar (running look \"windows\": no line along the bar), crowded: pager shown", px is not None):
        check("no stray line on top of the up arrow: the same as the bar beside it (%s, bar %s)" % (px[0], px[2]),
              px[0] == px[2], px)
    setv("tasks.running_style=button", "edge=top")
    px = pager_lines("pager-top.png")
    if check("classic top bar with the bar's line (running look \"button\"), crowded: pager shown", px is not None):
        check("no line along the screen edge on the up arrow", px[0] != px[2], px)
        check("the bar's line on the inner side, under the down arrow, like the bar beside it", px[1] == px[2], px)
    crowd.terminate()
    crowd.wait(5)
    procs.remove(crowd)
    wait(lambda: (state().get("tasks") or {}).get("pages") == 1, 10)
    setv("edge=bottom", "tasks.running_style=line")

    # ================================================================ M-50 three rows
    setv("style=classic", "rows=3")
    st = wait(lambda: state()["rect"][3] > 200 and state(), 8)
    if check("classic, rows 3: the bar is three rows high", bool(st), state().get("rect")):
        row = st["rect"][3] // 3
        parts = st["parts"]
        for name in ("start", "search", "taskview", "network", "volume", "actioncenter"):
            r = parts.get(name)
            check("%s: one row high (%s px) at the top of the bar" % (name, r and r[3]),
                  r is not None and r[3] <= row and r[1] == st["rect"][1], (r, row, st["rect"]))
        tr = st.get("tray") or {}
        check("the tray icons wrap into the bar's rows (tray rows %s)" % tr.get("rows"), tr.get("rows") == 3, tr.get("rows"))
        icons = tr.get("icons") or {}
        check("... every tray icon one row high", icons and all(r[3] <= row for r in icons.values()), (icons, row))
        ch = tr.get("chevron")
        check("... the ^ (when shown) one row high", ch is None or ch[3] <= row, ch)
    setv("rows=1")

    # ================================================================ only the shell's accent changes (theme.json)
    theme = os.path.join(os.environ["HOME"], ".config", "nfua", "shell", "theme.json")
    try:
        with open(theme) as f:
            tj = json.load(f)
    except (OSError, ValueError):
        tj = {}
    pid0, mode0 = state().get("pid"), tj.get("mode")
    os.makedirs(os.path.dirname(theme), exist_ok=True)
    for colour in ("#e81123", "#107c10"):
        with open(theme + ".tmp", "w") as f:
            json.dump(dict(tj, accent=colour), f)
        os.replace(theme + ".tmp", theme)
        check("theme.json's accent alone -> %s: the bar follows at once, accent bar off (no rebuild, same process)" % colour,
              wait(lambda: state().get("accent_in_force") == colour, 6) and state().get("pid") == pid0,
              (state().get("accent_in_force"), state().get("accent_bar")))
    with open(theme, "w") as f:
        json.dump(tj, f)

    # ================================================================ M-38 the small bar's pitch and logo
    setv("style=modern", "size=small", "alignment=left")
    st = wait(lambda: state()["rect"][3] == 60 and state(), 8)
    if check("modern small: a 30 px bar (60 px at 200 %)", bool(st), state().get("rect")):
        p = st["parts"]
        cx = [p[n][0] + p[n][2] / 2.0 for n in ("start", "search", "taskview")]
        check("Start, Search, Task View on one 28 px pitch (56 px at 200 %%): centres %s" % cx,
              [round(b - a) for a, b in zip(cx, cx[1:])] == [56, 56], cx)
        lg = (st.get("start") or {}).get("logo") or {}
        check("the Start logo is 16 px (32 at 200 %%): %s" % lg.get("px"), lg.get("px") == 32, lg.get("px"))
        se = st.get("search") or {}
        check("the magnifier drawn in code at its exact size (%s)" % se.get("icon_file"),
              str(se.get("icon_file") or "").startswith("glyphs.magnifier:"), se)
    setv("size=normal", "style=classic")
finally:
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
