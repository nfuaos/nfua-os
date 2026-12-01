#!/usr/bin/env python3
"""Sharp icons at every shell scale and the accent-coloured bar, on a real taskbar (tests/hidden.sh;
never :0).   hidden.sh <workdir> python3 tests/scaleicons.py [icons] [accent]

icons: the taskbar signed in at 100 / 125 / 150 / 175 / 200 % (NFUA_SHELL_SCALE, GTK at its whole
scale), stand-in app icons in the test's own hicolor folder that exist only in some PNG sizes (each
size its own solid colour) plus an SVG-only one, and a stand-in tray app offering 16 / 20 / 24 / 32 /
48 px pictures. Each app button's picture is measured on the screen: its drawn size must be the
native size of the rule (125 %: 32, 150 %: 32 / 36, 175 %: 48 / 36 ...), its colour the colour of
that very file (drawn 1:1, not another size scaled), the SVG at the exact size; the tray icon 20 / 24
/ 32 px from the picture of that size, its cell as wide as before. At 100 % and 200 % every size is
the one the bar always had.

accent: Show accent colour on the taskbar at 200 %: classic (line and button running looks) and
modern, dark and light look, a mid, a very light and a very dark accent: the bar's colour, the
hairline, the active / running lines and pills and the hover / active tiles on the screen equal
accent.py's colours (translucent overlays composited over the bar's tint: no opaque grey fill), the
lines' measured contrast >= 4.5 / 3 against the pixels beside them; with the accent off the bar is
the colour it always had.

TB_ROOT = another checkout (the "before" pictures). SHOTS = a folder to copy the crops to.
Last line: "N checks, M failed"."""
import json
import os
import shutil
import subprocess
import sys
import time

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.environ.get("TB_ROOT") or os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
XDO = "/usr/bin/xdotool"            # mouse only
SHOTS = os.environ.get("SHOTS")
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
results = []
procs = []

# one solid colour per source size: a screenshot tells which file was drawn
COLOURS = {16: (255, 0, 0), 20: (255, 160, 0), 22: (255, 255, 0), 24: (128, 255, 0), 32: (0, 200, 0),
           36: (0, 255, 200), 40: (0, 128, 255), 48: (0, 0, 255), 64: (255, 0, 255)}
# app icon name -> PNG sizes in the stand-in hicolor ("svg" = an SVG only); hicolor has no 40 folder
APPS = {"snapa": [32, 48], "snapb": [24, 32, 64], "snapc": ["svg"], "snapd": [36], "snape": [16, 22, 24, 32, 36, 48, 64]}
SCALES = (1.0, 1.25, 1.5, 1.75, 2.0)
# what each icon must be drawn at (device px) at each scale (normal classic bar: tasks.icon_size 24)
WANT = {
    "snapa": {1.0: 24, 1.25: 32, 1.5: 32, 1.75: 48, 2.0: 48},
    "snapb": {1.0: 24, 1.25: 32, 1.5: 32, 1.75: 42, 2.0: 48},
    "snapc": {1.0: 24, 1.25: 30, 1.5: 36, 1.75: 42, 2.0: 48},
    "snapd": {1.0: 24, 1.25: 30, 1.5: 36, 1.75: 36, 2.0: 48},
    "snape": {1.0: 24, 1.25: 32, 1.5: 36, 1.75: 48, 2.0: 48},
}
TRAY_WANT = {1.0: 16, 1.25: 20, 1.5: 24, 1.75: 32, 2.0: 32}


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)
    return bool(ok)


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw).stdout.strip()


def spawn(*argv, **kw):
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    procs.append(p)
    return p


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


def state(env=None):
    try:
        return json.loads(sh(sys.executable, TASKBAR, "--status", env=env, timeout=15) or "{}")
    except (ValueError, subprocess.TimeoutExpired):
        return {}


def run(env, *args):
    return subprocess.run([sys.executable, TASKBAR, *args], capture_output=True, text=True, env=env, timeout=15)


def shot(name, rect):
    path = os.path.join(W, name)
    sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(int(v)) for v in rect])
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        shutil.copy(path, os.path.join(SHOTS, name))
    return im


def setup():
    from PIL import Image
    data = os.path.join(W, "data")
    for name, sizes in APPS.items():
        for n in sizes:
            if n == "svg":
                d = os.path.join(data, "icons", "hicolor", "scalable", "apps")
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, name + ".svg"), "w") as f:
                    f.write('<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 48 48">'
                            '<rect width="48" height="48" fill="#c040c0"/></svg>')
                continue
            d = os.path.join(data, "icons", "hicolor", "%dx%d" % (n, n), "apps")
            os.makedirs(d, exist_ok=True)
            Image.new("RGBA", (n, n), COLOURS[n] + (255,)).save(os.path.join(d, name + ".png"))
        os.makedirs(os.path.join(data, "applications"), exist_ok=True)
        with open(os.path.join(data, "applications", name + ".desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=true\nIcon=%s\n" % (name, name))
    os.environ["XDG_DATA_HOME"] = data
    with open(os.path.join(W, "trayspec.json"), "w") as f:
        json.dump([{"id": "snaptray", "pixmap": [[16, 16], [20, 20], [24, 24], [32, 32], [48, 48]]}], f)


def write_config(over=None):
    cfg = {"items": ["start", "tasks", "tray", "clock", "peek"],
           "start": {"command": "true", "drag_command": ""}, "clock": {"time": "10:00"},
           "tasks": {"pinned": list(APPS)}, "tray": {"shown": ["snaptray"], "order": ["snaptray"]},
           "search": {"mode": "hidden"}, "taskview": {"shown": False},
           "volume": {"media_keys": False, "osd": False}}
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    d = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "config.json"), "w") as f:
        json.dump(cfg, f)


def start(env):
    p = spawn(sys.executable, TASKBAR, env=env)
    ok = wait(lambda: state(env).get("rect"), 15)
    return p, ok


def stop(p, env):
    sh(sys.executable, TASKBAR, "--quit", env=env)
    if not wait(lambda: p.poll() is not None, 6):
        p.terminate()
        wait(lambda: p.poll() is not None, 3)


def box(im, rect, bg=None):
    """(x, y, w, h) of what differs from the background inside RECT (relative to the image), and
    the colour at its centre; the background = the colour at the rect's left middle."""
    x0, y0, w, h = rect
    bg = bg or im.getpixel((x0 + 1, y0 + h // 2))
    pts = [(x, y) for y in range(y0 + 1, y0 + h - 1) for x in range(x0, x0 + w)
           if max(abs(a - b) for a, b in zip(im.getpixel((x, y)), bg)) > 40]
    if not pts:
        return None, None
    xa, xb = min(p[0] for p in pts), max(p[0] for p in pts)
    ya, yb = min(p[1] for p in pts), max(p[1] for p in pts)
    return (xa, ya, xb - xa + 1, yb - ya + 1), im.getpixel(((xa + xb) // 2, (ya + yb) // 2))


def near(c, want, tol=3):
    return c is not None and max(abs(a - b) for a, b in zip(c[:3], want[:3])) <= tol


# ------------------------------------------------------------------ icons at every scale
def icons_part():
    for s in SCALES:
        gtk = 2 if s >= 2 else 1
        env = dict(os.environ, NFUA_SHELL_SCALE=str(s), GDK_SCALE=str(gtk), NFUA_SHELL_THEME="dark")
        write_config()
        tb, up = start(env)
        tag = "%d %%" % round(s * 100)
        if not check("%s: the taskbar starts (shell scale %g, GTK %d)" % (tag, s, gtk), up):
            stop(tb, env)
            continue
        tray_prog = spawn(sys.executable, os.path.join(HERE, "fakeicons.py"), os.path.join(W, "trayspec.json"))
        st = wait(lambda: (lambda x: x if "snaptray" in (x.get("tray") or {}).get("icons", {})
                           and len(x.get("tasks", {}).get("buttons", [])) >= len(APPS) else None)(state(env)), 12) or state(env)
        sh(XDO, "mousemove", "1900", "700")
        time.sleep(0.8)
        st = state(env)
        bar = st.get("rect") or [0, 0, 0, 0]
        im = shot("scale-%d-bar.png" % round(s * 100), bar)
        buttons = {b["key"].split(":", 1)[-1]: b for b in st.get("tasks", {}).get("buttons", [])}
        for name, per in WANT.items():
            b = next((v for k, v in buttons.items() if name in k), None)
            if b is None:
                check("%s: %s has a button" % (tag, name), False, sorted(buttons))
                continue
            r = b["rect"]
            rel = (r[0] - bar[0], r[1] - bar[1], r[2], r[3])
            got, colour = box(im, rel)
            want = per[s]
            native = want if want in APPS[name] else None
            ok = got is not None and got[2] == want and got[3] == want
            detail = "drawn %s, icon_px %s, from %s, colour %s" % (got and got[2:], b.get("icon_px"), b.get("icon_from"), colour)
            if native is not None and s not in (1.0, 2.0):
                ok = ok and near(colour, COLOURS[native], 2)
                what = "the %d px file 1:1" % native
            elif APPS[name] == ["svg"]:
                what = "the SVG at the exact size"
            elif s in (1.0, 2.0):
                what = "as at this scale before (no size moves)"
            else:
                what = "the exact size (no PNG within 15 %)"
            check("%s: %s drawn %d x %d px, %s" % (tag, name, want, want, what), ok, detail)
        tr = (st.get("tray") or {}).get("icons", {}).get("snaptray")
        if check("%s: the stand-in tray icon is on the bar" % tag, tr is not None, (st.get("tray") or {}).get("icons")):
            rel = (tr[0] - bar[0], tr[1] - bar[1], tr[2], tr[3])
            got, colour = box(im, rel)
            want = TRAY_WANT[s]
            src = want                                   # the stand-in offers 16 / 20 / 24 / 32 / 48
            from fakeicons import colour_of               # (the stand-in tray app's own colours)
            check("%s: tray icon %d x %d px from its %d px picture (1:1)" % (tag, want, want, src),
                  got is not None and got[2:] == (want, want) and near(colour, colour_of(src), 2),
                  (got, colour, tr))
            pitch = int(round(24 * s)) if s < 2 else 48     # classic tray pitch 24 logical px
            check("%s: the tray cell keeps its pitch (%d px wide)" % (tag, pitch), tr[2] == pitch, tr)
        tray_prog.terminate()
        stop(tb, env)


# ------------------------------------------------------------------ the accent bar
def accent_part():
    import accent
    P = accent.parse
    wins = [spawn(sys.executable, os.path.join(HERE, "fakewin.py"), "Accone", "accent one"),
            spawn(sys.executable, os.path.join(HERE, "fakewin.py"), "Acctwo", "accent two")]
    for look_ in ("dark", "light"):
        env = dict(os.environ, NFUA_SHELL_SCALE="2", GDK_SCALE="2", NFUA_SHELL_THEME=look_)
        write_config({"tasks": {"pinned": ["snapa"]}, "tray": {"shown": [], "order": []}})
        tb, up = start(env)
        if not check("accent, %s look: the taskbar starts" % look_, up):
            stop(tb, env)
            continue

        def btn(cls):
            st = state(env)
            return next((b for b in st.get("tasks", {}).get("buttons", []) if cls in b["key"].lower()), None)
        wait(lambda: btn("accone") and btn("acctwo"), 10)
        sh(XDO, "search", "--class", "Acctwo", "windowactivate")
        wait(lambda: "active" in (btn("acctwo") or {}).get("classes", []), 5)
        sh(XDO, "mousemove", "1900", "700")
        time.sleep(0.5)
        st = state(env)
        bar = st["rect"]
        im = shot("accent-off-%s.png" % look_, bar)
        off = {"dark": (0x10, 0x10, 0x10), "light": (0xcc, 0xcc, 0xcc)}[look_]
        free = (bar[2] - 700, bar[3] // 2)
        check("accent off, %s: the bar keeps its own colour %s" % (look_, accent.hexa(off)),
              near(im.getpixel(free), off, 0), im.getpixel(free))
        cases = [("classic", "line"), ("classic", "button"), ("modern", "line")]
        for acc in ("#0078d7", "#ffff00", "#101010"):
            for style, running in cases:
                r = run(env, "--set", "accent=true", "colors.accent=%s" % acc, "style=%s" % style,
                        "tasks.running_style=%s" % running)
                p = accent.palette(acc, look_ == "light")
                tag = "accent %s, %s, %s%s" % (acc, look_, style, "" if style == "modern" else " (%s)" % running)
                got = wait(lambda: (state(env).get("accent_bar") or {}).get("bar") == p["bar"]
                           and state(env).get("settings", {}).get("style") == style and state(env), 8)
                if not check("%s: --set taken, the status names the palette" % tag, r.returncode == 0 and got,
                             (r.stderr, (state(env).get("accent_bar") or {}).get("bar"), p["bar"])):
                    continue
                sh(XDO, "search", "--class", "Acctwo", "windowactivate")
                wait(lambda: "active" in (btn("acctwo") or {}).get("classes", []), 4)
                sh(XDO, "mousemove", "1900", "700")
                time.sleep(0.6)
                st = state(env)
                bar = st["rect"]
                name = "accent-%s-%s-%s-%s.png" % (acc[1:], look_, style, running)
                im = shot(name, bar)
                barc, ov = P(p["bar"]), P(p["overlay"])
                free = (bar[2] - 700, bar[3] // 2)
                check("%s: the bar is the accent tint %s" % (tag, p["bar"]), near(im.getpixel(free), barc, 1), im.getpixel(free))
                edge_row = 0
                check("%s: the top-edge hairline is %s (%.2f:1 against the bar)" % (tag, p["edge"],
                      accent.contrast(P(p["edge"]), barc)), near(im.getpixel((free[0], edge_row)), P(p["edge"]), 1),
                      im.getpixel((free[0], edge_row)))
                one, two = btn("accone"), btn("acctwo")
                if not (one and two):
                    check("%s: both windows have buttons" % tag, False)
                    continue
                a = [two["rect"][0] - bar[0], two["rect"][1] - bar[1], two["rect"][2], two["rect"][3]]
                rr = [one["rect"][0] - bar[0], one["rect"][1] - bar[1], one["rect"][2], one["rect"][3]]
                cols_a = {im.getpixel((x, y)) for x in range(a[0], a[0] + a[2]) for y in range(a[1], a[1] + a[3])}
                cols_r = {im.getpixel((x, y)) for x in range(rr[0], rr[0] + rr[2]) for y in range(rr[1], rr[1] + rr[3])}
                act, runl = P(p["active_line"]), P(p["running_line"])
                check("%s: the active app's line / pill is drawn in %s" % (tag, p["active_line"]),
                      any(near(c, act, 1) for c in cols_a), sorted(cols_a)[:8])
                check("%s: the running app's line / pill is drawn in %s" % (tag, p["running_line"]),
                      any(near(c, runl, 1) for c in cols_r), sorted(cols_r)[:8])
                if style == "classic":
                    a_bg = accent.over(barc, ov, p["alpha"]["active_bg"])
                    inside = im.getpixel((a[0] + 2, a[1] + a[3] // 2))
                    check("%s: the active button is the bar's tint under a %d %% %s overlay (%s), not an opaque grey"
                          % (tag, p["alpha"]["active_bg"] * 100, p["overlay_kind"], accent.hexa(a_bg)),
                          near(inside, a_bg, 2), inside)
                    r_bg = barc if running == "line" else accent.over(barc, ov, p["alpha"]["run_bg"])
                    inside = im.getpixel((rr[0] + 2, rr[1] + rr[3] // 2))
                    check("%s: the running button: %s" % (tag, "no fill (the line look)" if running == "line" else
                          "a %d %% overlay (%s)" % (p["alpha"]["run_bg"] * 100, accent.hexa(r_bg))), near(inside, r_bg, 2), inside)
                    ln = [c for c in cols_a if near(c, act, 1)]
                    ratio = accent.contrast(ln[0], im.getpixel((a[0] + 2, a[1] + a[3] // 2))) if ln else 0
                    check("%s: on the screen the active line stands %.2f:1 against its button (>= 4.5)" % (tag, ratio), ratio >= 4.5)
                # hover over Start: the same overlay as every part
                sp = st["parts"]["start"]
                sh(XDO, "mousemove", str(sp[0] + 3), str(sp[1] + sp[3] // 2))
                time.sleep(0.5)
                im2 = shot("hover-" + name, bar)
                want = accent.over(barc, ov, p["alpha"]["w11_hover" if style == "modern" else "hover_bg"])
                spr = (sp[0] - bar[0], sp[1] - bar[1], sp[2], sp[3])
                cols = {im2.getpixel((x, spr[1] + spr[3] // 2)) for x in range(spr[0], spr[0] + spr[2])}
                check("%s: Start hovered = the bar's tint under the %s overlay (%s)" % (tag, p["overlay_kind"], accent.hexa(want)),
                      any(near(c, want, 2) for c in cols), sorted(cols)[:6])
                old = {(0x26, 0x26, 0x26), (0x2b, 0x2b, 0x2b), (0x2d, 0x2d, 0x2d), (0x2a, 0x2a, 0x2a), (0x1c, 0x1c, 0x1c),
                       (0xe0, 0xe0, 0xe0), (0xd9, 0xd9, 0xd9)}
                def sides(img, r):                       # the tile's background beside the picture (no icon pixels)
                    xs = list(range(r[0] + 1, r[0] + 7)) + list(range(r[0] + r[2] - 7, r[0] + r[2] - 1))
                    return {img.getpixel((x, y)) for x in xs for y in range(r[1] + 2, r[1] + r[3] - 2)}
                seen = old & (sides(im2, spr) | sides(im, a) | sides(im, rr))
                ours = [barc, P(p["edge"]), act, runl] + [accent.over(barc, ov, v) for v in p["alpha"].values()]
                seen = {c for c in seen if not any(near(c, o, 2) for o in ours)}    # (a grey accent's own tints)
                check("%s: no opaque grey tile fill of the plain bar anywhere (#262626 / #2b2b2b / #2d2d2d ...)" % tag, not seen, seen)
                sh(XDO, "mousemove", "1900", "700")
        r = run(env, "--set", "accent=false", "colors.accent=null", "style=classic", "tasks.running_style=line")
        time.sleep(0.8)
        st = state(env)
        im = shot("accent-off-again-%s.png" % look_, st["rect"])
        check("accent off again, %s: the bar is back to %s, no accent palette" % (look_, accent.hexa(off)),
              near(im.getpixel((st["rect"][2] - 700, st["rect"][3] // 2)), off, 0) and st.get("accent_bar") is None,
              (im.getpixel((st["rect"][2] - 700, st["rect"][3] // 2)), st.get("accent_bar")))
        stop(tb, env)
    for w in wins:
        w.terminate()


def main():
    setup()
    parts = [a for a in sys.argv[1:] if a in ("icons", "accent")] or ["icons", "accent"]
    try:
        if "icons" in parts:
            icons_part()
        if "accent" in parts:
            accent_part()
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
    log = ""
    try:
        log = open(os.environ["NFUA_TASKBAR_LOG"], encoding="utf-8", errors="replace").read()
    except OSError:
        pass
    bad = [ln for ln in log.split("\n") if "Traceback" in ln or "style error" in ln]
    check("no errors (tracebacks, style sheet errors) in the taskbar log", not bad, "; ".join(bad[:3]))
    failed = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    for n in failed:
        print("  FAILED:", n)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
