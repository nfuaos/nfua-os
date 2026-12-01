"""Settings from outside: --status / --get / --set / --keys, merge on save, open windows follow."""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import SANDBOX, QColor, app, check, summary, window  # noqa: E402

import cfgcli  # noqa: E402
import paint  # noqa: E402

CFG = paint.CONFIG
ENV = dict(os.environ, NFUA_PAINT_CONFIG=CFG, NFUA_PAINT_RUN=cfgcli.RUN_DIR, QT_QPA_PLATFORM="offscreen")
ENV.pop("DISPLAY", None)
PAINT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "paint.py")


def cli(*args):
    t = time.time()
    p = subprocess.run([sys.executable, PAINT, *args], env=ENV, capture_output=True, text=True, timeout=20)
    return p.returncode, p.stdout, p.stderr, time.time() - t


def disk():
    with open(CFG, encoding="utf-8") as f:
        return json.load(f)


def wait(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    app.processEvents()
    return bool(cond())


def main():
    for p in (CFG, CFG + ".lock"):
        if os.path.exists(p):
            os.unlink(p)
    # ---- --status: read-only, fast, also with no config file and nothing running
    rc, out, err, dt = cli("--status")
    st = json.loads(out)
    check("status: exit 0, quick", rc == 0 and dt < 1.0, f"{rc} {dt:.2f}s {err}")
    check("status says not running", st["running"] is False and st["pids"] == [])
    check("status has every setting + settable list", st["settings"]["opts"]["brush"]["size"] == 10
          and "grid" in st["settable"] and "opts.brush.size" in st["settable"] and st["settings"]["palette"] == [])
    check("status writes nothing", not os.path.exists(CFG) and not os.path.exists(CFG + ".lock"))
    check("crop options and state keys are not settable",
          not any(k.startswith("opts.crop") for k in st["settable"]) and "geometry" not in st["settable"]
          and "recent" not in st["settable"])
    # ---- --keys [--json] (audit H-30): no window, no display (xcb without DISPLAY would fail a GUI start)
    kenv = dict(ENV, QT_QPA_PLATFORM="xcb")

    def kcli(*args):
        t = time.time()
        try:
            p = subprocess.run([sys.executable, PAINT, *args], env=kenv, capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            return None, "", "timeout (a window started?)", 10.0
        return p.returncode, p.stdout, p.stderr, time.time() - t
    from nfua_common import cli as wcli
    rc, out, err, dt = kcli("--keys")
    check("keys: exit 0, quick, no display", rc == 0 and dt < 1.0, f"{rc} {dt:.2f}s {err[-300:]}")
    check("keys: the common table form", out.strip() == wcli.markdown_table(cfgcli.KEYS)
          and out.startswith("| key | values | default | what it does |"), out[:200])
    check("keys: every settable key listed", all(f"| `{k}` |" in out for k in cfgcli.KEYS)
          and "| `opts.brush.size` |" in out and "opts.crop" not in out and "`geometry`" not in out)
    rc, out, err, dt = kcli("--keys", "--json")
    try:
        j = json.loads(out)
    except ValueError:
        j = {}
    check("keys --json: every key, kinds and limits", rc == 0 and list(j) == list(cfgcli.KEYS)
          and j["jpeg_quality"]["kind"] == "int" and j["jpeg_quality"]["min"] == 1 and j["jpeg_quality"]["max"] == 100
          and j["opts.rect.mode"]["choices"] == ["outline", "both", "fill"] and j["grid"]["kind"] == "bool", out[:300])
    rc, out, err, _ = kcli("--keys", "extra")
    check("keys: stray word -> exit 2 + one line", rc == 2 and out == "" and err.count("\n") == 1, err)
    check("keys writes nothing", not os.path.exists(CFG) and not os.path.exists(CFG + ".lock"))
    # ---- --get
    rc, out, err, _ = cli("--get", "opts.brush.size")
    check("get: default brush 10", rc == 0 and out.strip() == "10", out + err)
    rc, out, _, _ = cli("--get", "grid")
    check("get: grid false", out.strip() == "false")
    rc, out, err, _ = cli("--get", "nonsense")
    check("get: unknown key -> exit 2 + one line", rc == 2 and out == "" and err.count("\n") == 1, err)
    # ---- --set, good values
    rc, out, err, _ = cli("--set", "grid=on", "jpeg_quality=70", "new_size=800x600", "color2=#102030",
                          "opts.rect.mode=both", "opts.text.bold=yes")
    d = disk()
    check("set: several values at once", rc == 0 and d["grid"] is True and d["jpeg_quality"] == 70
          and d["new_size"] == [800, 600] and d["color2"] == "#ff102030" and d["opts"]["rect"]["mode"] == "both"
          and d["opts"]["text"]["bold"] is True, f"{rc} {err} {d}")
    rc, out, err, _ = cli("--set", "opts.brush.size", "22")
    check("set: KEY VALUE form", rc == 0 and disk()["opts"]["brush"]["size"] == 22, err)
    check("set: file is valid JSON, no temp file left",
          not [n for n in os.listdir(os.path.dirname(CFG)) if ".tmp" in n])
    # ---- bad values change nothing
    before = open(CFG).read()
    for args, why in ((("grid=maybe",), "bad bool"), (("jpeg_quality=0",), "range"), (("jpeg_quality=abc",), "not a number"),
                      (("new_size=0x5",), "size"), (("color1=red",), "colour"), (("tool=crop",), "crop start tool"),
                      (("tool=zzz",), "tool name"), (("geometry=[1,2,3,4]",), "state key"), (("opts.crop.tol=5",), "crop opt"),
                      (("opts.brush.size=9999",), "huge size"), (("opts.rect.mode=wavy",), "mode word"),
                      (("grid=on", "jpeg_quality=500"), "one bad value: nothing written"), ((), "no arguments")):
        rc, out, err, _ = cli("--set", *args)
        check(f"set rejects: {why}", rc == 2 and err.count("\n") == 1 and open(CFG).read() == before, f"{rc} {err!r}")
    # ---- a running window follows
    w = window()
    w.watch_settings()
    cfgcli.register()
    rc, out, _, dt = cli("--status")
    st = json.loads(out)
    check("status sees the running Paint", st["running"] and os.getpid() in st["pids"], out[:200])
    cli("--set", "grid=false", "statusbar=false", "tool=pencil", "color1=#00ff00", "opts.pencil.size=5")
    check("window follows: grid menu check + view", wait(lambda: not w.act_grid.isChecked() and not w.view.grid))
    check("window follows: status bar hidden + menu", wait(lambda: not w.status.isVisible() and not w.act_status.isChecked()))
    check("window follows: tool", wait(lambda: w._tool_name == "pencil"))
    check("window follows: colour 1", wait(lambda: w.color1 == QColor("#00ff00")))
    check("window follows: option", wait(lambda: w.opts("pencil")["size"] == 5))
    cli("--set", "grid=true", "statusbar=true", "tool=brush", "opts.brush.size=14")
    check("window follows again (menu check on)", wait(lambda: w.act_grid.isChecked() and w.view.grid
                                                      and w.status.isVisible() and w._tool_name == "brush"))
    check("window follows: brush size", wait(lambda: w.opts("brush")["size"] == 14))
    # a second set on a key the user changed locally still wins
    w.set_tool("line")
    cli("--set", "tool=eraser")
    check("external set wins over an earlier local change", wait(lambda: w._tool_name == "eraser"))
    # ---- nobody writes old values back
    w.s["last_dir"] = "/tmp/somewhere"
    w.opts("line")["size"] = 8
    cli("--set", "jpeg_quality=33", "webp_quality=44")
    w.s.save()                                          # before the window noticed (no event loop run)
    d = disk()
    check("save keeps the outside change", d["jpeg_quality"] == 33 and d["webp_quality"] == 44, d)
    check("save keeps this window's own changes", d["last_dir"] == "/tmp/somewhere" and d["opts"]["line"]["size"] == 8)
    other = paint.Settings()                            # a second window, started now
    cli("--set", "grid=false")
    other["last_dir"] = "/tmp/other"
    other.save()
    d = disk()
    check("second window saving does not undo --set", d["grid"] is False and d["last_dir"] == "/tmp/other", d)
    w.s.save()
    d = disk()
    check("first window saving later keeps both", d["grid"] is False and d["last_dir"] == "/tmp/other"
          and d["jpeg_quality"] == 33, d)
    # ---- palette round trip (custom colours come back)
    w.colorbox.palette_[3] = "#123456"
    w.s["palette"] = list(w.colorbox.palette_)
    w.s.save()
    check("palette is saved and loaded", paint.Settings()["palette"][3] == "#123456")
    cfgcli.unregister()
    rc, out, _, _ = cli("--status")
    check("status: not running after unregister", json.loads(out)["running"] is False)
    # a crashed Paint's leftover pid file is ignored and cleaned
    os.makedirs(cfgcli.RUN_DIR, exist_ok=True)
    open(os.path.join(cfgcli.RUN_DIR, "999999"), "w").close()
    rc, out, _, _ = cli("--status")
    check("stale pid file ignored", json.loads(out)["running"] is False
          and not os.path.exists(os.path.join(cfgcli.RUN_DIR, "999999")))
    # ---- a broken settings file is replaced (the broken text is kept), then --set works again
    with open(CFG, "w") as f:
        f.write("{ not json")
    rc, out, err, _ = cli("--set", "grid=on")
    check("broken file: --set replaces it", rc == 0 and disk()["grid"] is True and os.path.exists(CFG + ".broken"), err)
    # ---- window place: kept when on screen, pulled back when saved off-screen
    from nfua_common.qt import winstate as qws
    areas = qws.work_areas()
    ax, ay, aw, ah = areas[0]
    w2 = window()
    mw, mh = w2.minimumSize().width(), w2.minimumSize().height()     # the test screen is small
    paint.place_window(w2, [ax + 5, ay + 6, mw, mh])
    g = w2.geometry()
    check("window place: on-screen place kept", (g.x(), g.y(), g.width(), g.height()) == (ax + 5, ay + 6, mw, mh),
          (g.x(), g.y(), g.width(), g.height()))
    for bad in ([ax + 90000, ay + 90000, mw, mh], [ax - 90000, ay - 5000, mw, mh], [ax + aw + 5, ay, mw, mh]):
        paint.place_window(w2, bad)
        g = w2.geometry()
        inside = ax <= g.x() < ax + aw - 40 and ay <= g.y() < ay + ah - 20      # the title bar can be grabbed
        check(f"window saved off-screen {bad[:2]} comes back inside the screen", inside,
              (g.x(), g.y(), g.width(), g.height(), areas[0]))
    paint.place_window(w2, None)
    want = paint.fit_to_screen(paint.DEFAULT_SIZE, w2)
    check("no saved place: default size fitted to the screen", (w2.width(), w2.height()) == want,
          (w2.width(), w2.height(), want, areas[0]))
    ms = (mw, mh)
    for area, exp in (((3840, 2064), (1800, 1100)),        # fits in 90 %: unchanged
                      ((1920, 1032), (1519, 928)),          # 4K at 200 % (logical): 90 % of the height
                      ((1366, 728), (1072, 655)),           # a laptop at 100 %
                      ((1280, 770), (1134, 693))):
        got = paint.fit_to_screen(paint.DEFAULT_SIZE, None, area=area)
        check(f"fit_to_screen on {area[0]}x{area[1]}: {exp}", got == exp, got)
        g2 = paint.fit_to_screen(paint.DEFAULT_SIZE, w2, area=area)
        check(f"  with the window's minimum {ms}: inside the area, not below the minimum",
              g2[0] <= max(area[0], ms[0]) and g2[1] <= max(area[1], ms[1]) and g2[0] >= ms[0] and g2[1] >= ms[1], g2)
    got = paint.fit_to_screen(paint.DEFAULT_SIZE, w2, area=(200, 150))
    check("a screen smaller than the window's minimum: the minimum", got == ms, got)
    w2.close()
    w.s["tool"] = "brush"
    w.close()
    return summary("settings from outside")


if __name__ == "__main__":
    from common import leave
    leave(main())
