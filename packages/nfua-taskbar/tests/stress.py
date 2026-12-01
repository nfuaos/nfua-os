#!/usr/bin/env python3
"""Stress, leak and hostile-input test of the taskbar on the private display of tests/hidden.sh.
    tests/hidden.sh <workdir> python3 tests/stress.py [rounds] [section ...]
In the sweep: tests/stress.sh (3 rounds, about 4 minutes). Last line: "N checks, M failed".
Sections: windows reload tray flyouts fuzz hostile dbus mishaps
Each round does everything; memory, file descriptors, threads and child processes are compared
between round 2 and the last round (round 1 warms caches). Never runs on :0.
"""
import json
import os
import random
import subprocess
import sys
import time

DISPLAY = os.environ.get("DISPLAY")
assert DISPLAY not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
XDO = "/usr/bin/xdotool"            # mouse only; keys go through nfua_common.testing.keys
from nfua_common.testing import keys as kb  # noqa: E402  (PYTHONPATH is set by the harness)
args = sys.argv[1:]
ROUNDS = int(args.pop(0)) if args and args[0].isdigit() else 5
ONLY = set(args)
results = []
random.seed(20261113)


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw).stdout.strip()


def spawn(*argv):
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def state(tries=4):
    out = ""
    for _ in range(tries):
        try:
            out = subprocess.run([sys.executable, TASKBAR, "--status"], capture_output=True, text=True, timeout=8).stdout
            return json.loads(out)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.4)
    raise RuntimeError("the taskbar does not answer: %r" % out[:200])


def wait(cond, timeout=8.0, step=0.1):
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


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   [%s]" % (detail,)), flush=True)
    return ok


def want(s):
    return not ONLY or s in ONLY


def centre(r):
    return r[0] + r[2] // 2, r[1] + r[3] // 2


def move(x, y):
    sh(XDO, "mousemove", str(int(x)), str(int(y)))


def click(r, button=1):
    x, y = centre(r) if len(r) == 4 else r
    move(x, y)
    sh(XDO, "click", str(button))


def key(k):
    kb.press(k)


def gaction(name, arg):
    return subprocess.run(["gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path",
                           "/io/github/nfuaos/Taskbar", "--method", "org.gtk.Actions.Activate", name,
                           "[<%s>]" % json.dumps(arg) if arg is not None else "[]", "{}"],
                          capture_output=True, text=True, timeout=10)


# ------------------------------------------------------------------ the load
def r_windows():
    ps = [spawn(sys.executable, os.path.join(HERE, "fakewin.py"), "Stress%d" % (i % 6), "win %d é <b>&amp; %s" % (i, "x" * (i * 9)))
          for i in range(18)]
    wait(lambda: sum(len(b["windows"]) for b in state()["tasks"]["buttons"]) >= 18, 20)
    st = state()
    for b in st["tasks"]["buttons"][:8]:
        move(*centre(b["rect"]))
        time.sleep(0.12)
    for b in st["tasks"]["buttons"][:4]:
        click(b["rect"])
        time.sleep(0.15)
        key("Escape")
    for p in ps[::2]:
        p.kill()                       # die without closing properly
    for p in ps[1::2]:
        p.terminate()
    for p in ps:
        p.wait()
    wait(lambda: not any(b["key"].startswith("win:stress") or "stress" in b["key"] for b in state()["tasks"]["buttons"]), 15)


def r_reload():
    for i in range(12):
        sh(sys.executable, TASKBAR, "--reload")
        if i % 4 == 0:
            st = state()
            click(st["parts"]["volume"])
    time.sleep(0.3)
    key("Escape")


def r_tray():
    log = W + "/stress-sni.log"
    ps = [spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "s%d" % i, "qbittorrent", log, *(["--pixmap"] if i % 2 else []))
          for i in range(10)]
    xs = [spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "legacy%d" % i, "dialog-information", log) for i in range(4)]
    wait(lambda: len(state()["tray"]["icons"]) >= 12, 20)
    st = state()
    if st["tray"]["chevron"] and st["tray"]["chevron"][2] > 0:
        click(st["tray"]["chevron"])
    time.sleep(0.3)
    st = state()
    for name, r in list(st["tray"]["icons"].items())[:6]:
        if r and r[2] > 0:
            click(r, random.choice((1, 2, 3)))
            time.sleep(0.15)
            key("Escape")
    key("Escape")
    for p in ps[::2] + xs[::2]:
        p.kill()
    for p in ps[1::2] + xs[1::2]:
        p.terminate()
    for p in ps + xs:
        p.wait()
    wait(lambda: not state()["tray"]["icons"] or all(not k.startswith(("s", "legacy")) or k == "alpha" for k in state()["tray"]["icons"]), 15)


def r_flyouts():
    st = state()
    for _ in range(6):
        for part in ("volume", "layout", "solarclock", "clock", "actioncenter"):
            r = st["parts"].get(part)
            if r:
                click(r, random.choice((1, 1, 3)))
                time.sleep(0.05)
        key("Escape")
        key("Escape")
    st = state()
    if st["tray"]["chevron"] and st["tray"]["chevron"][2] > 0:
        for _ in range(5):
            click(st["tray"]["chevron"])
    key("Escape")


def r_fuzz(n=350):
    st = state()
    bx, by, bw, bh = st["rect"]
    held = None
    for _ in range(n):
        a = random.random()
        x, y = random.randint(bx, bx + bw - 1), random.randint(by - 300, by + bh - 1)
        if a < 0.45:
            move(x, y)
        elif a < 0.70:
            move(x, y)
            sh(XDO, "click", str(random.choice((1, 1, 1, 2, 3, 4, 5))))
        elif a < 0.80 and held is None:
            move(random.randint(bx, bx + bw - 1), by + bh // 2)
            held = random.choice((1, 3))
            sh(XDO, "mousedown", str(held))
        elif a < 0.90 and held is not None:
            sh(XDO, "mouseup", str(held))
            held = None
        else:
            key(random.choice(("Escape", "Escape", "Up", "Down", "Return", "Home", "Next", "super+1", "super+3")))
    if held is not None:
        sh(XDO, "mouseup", str(held))
    for _ in range(4):
        key("Escape")
    move(bx + bw // 2, by - 600)


def r_hostile():
    p = spawn(sys.executable, os.path.join(HERE, "hostile.py"), W + "/hostile.log")
    time.sleep(3.5)
    st = state()
    if st["tray"]["chevron"] and st["tray"]["chevron"][2] > 0:
        click(st["tray"]["chevron"])
        time.sleep(0.4)
        st = state()
    for name, r in list(st["tray"]["icons"].items())[:8]:
        if r and r[2] > 0:
            for b in (1, 3, 2):
                click(r, b)
                time.sleep(0.25)
                key("Escape")
            move(r[0] + 3, r[1] - 40)
            time.sleep(0.2)
    key("Escape")
    try:
        p.wait(timeout=40)
    except subprocess.TimeoutExpired:
        p.kill()
    wait(lambda: not any(k in state()["tray"]["icons"] for k in ("liar", "huge")), 10)


def r_dbus():
    bad = [("tray-set", "not json"), ("tray-set", '{"shown": 5, "order": {"a": 1}, "new_icons": ["x"]}'),
           ("tray-set", json.dumps({"shown": ["x" * 20000] * 4, "order": [None, 1, {}, []]})),
           ("items-set", "[[[[[["), ("items-set", json.dumps(["tray"] * 5000 + ["../../etc/passwd", "start", 7, None])),
           ("items-set", json.dumps([])), ("items-set", json.dumps({"a": 1})),
           ("pin", "../../../tmp/evil"), ("pin", "a/b\x01c;rm -rf ~"), ("unpin", "$(touch %s/pwned)" % W),
           ("pin", "`touch %s/pwned`" % W), ("refresh", "nothing-like-this"), ("refresh", "tray"), ("dump", "/proc/self/mem"),
           ("dump", "zzz"), ("no-such-action", "x")]
    for name, arg in bad:
        try:
            gaction(name, arg)
        except subprocess.TimeoutExpired:
            check("D-Bus action %s answers" % name, False, arg[:40])
    time.sleep(0.5)
    # the junk list above left a short but valid bar: put the full one back (the real API use)
    gaction("items-set", json.dumps(ITEMS))
    wait(lambda: "tasks" in state()["items"], 8)


def r_mishaps():
    """Things going away in the middle of a drag, an old-style icon inside the overflow, speed."""
    log = W + "/mishap.log"
    gaction("tray-set", json.dumps({"shown": ["s1"], "order": ["s1"]}))
    # 1. a tray icon's program dies while its icon is being dragged
    p = spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "s1", "qbittorrent", log)
    r = wait(lambda: state()["tray"]["icons"].get("s1"), 10)
    if check("mishap: tray icon shows on the bar", bool(r) and "s1" in state()["tray"]["shown"], state()["tray"]["shown"]):
        x, y = centre(r)
        move(x, y)
        sh(XDO, "mousedown", "1")
        for i in range(1, 7):
            move(x - i * 12, y)
            time.sleep(0.04)
        dragging = state()["tray"]["gap"] is not None
        p.kill()
        p.wait()
        time.sleep(0.8)
        sh(XDO, "mouseup", "1")
        time.sleep(0.4)
        st = state()
        # the drag may have rested on the chevron long enough (250 ms) to spring the overflow open,
        # as any drag does: that is not stuck as long as Esc closes it
        if st["flyout"] is not None and "tray-flyout" in st["flyout"]["classes"]:
            key("Escape")
            wait(lambda: state()["flyout"] is None, 3)
        st2 = state()
        check("mishap: the program quit in mid-drag (drag had started: %s): nothing stays stuck" % dragging,
              st["tray"]["gap"] is None and "s1" not in st["tray"]["icons"] and st2["flyout"] is None,
              (st["tray"]["gap"], st["flyout"], st2["flyout"]))
    else:
        p.kill()
    key("Escape")
    # 2. a window closes while its taskbar button is being dragged; hover lists must still work after
    a = spawn(sys.executable, os.path.join(HERE, "fakewin.py"), "Dragged", "dragged")
    b = spawn(sys.executable, os.path.join(HERE, "fakewin.py"), "Stays", "stays")
    def btn(name):
        return next((x for x in state()["tasks"]["buttons"] if name in x["key"]), None)
    if check("mishap: two test windows get buttons", wait(lambda: btn("dragged") and btn("stays"), 10)):
        x, y = centre(btn("dragged")["rect"])
        move(x, y)
        sh(XDO, "mousedown", "1")
        for i in range(1, 6):
            move(x + i * 10, y)
            time.sleep(0.04)
        a.kill()
        a.wait()
        wait(lambda: btn("dragged") is None, 6)
        sh(XDO, "mouseup", "1")
        move(x, y - 700)
        time.sleep(0.3)
        move(*centre(btn("stays")["rect"]))
        shown = wait(lambda: state()["tasks"]["list"]["visible"], 4)
        check("mishap: its button went away in mid-drag: the hover list of another button still opens", shown)
        move(x, y - 700)
        wait(lambda: not state()["tasks"]["list"]["visible"], 4)
    for q in (a, b):
        q.kill()
        q.wait()
    # 3. an old-style (XEmbed) icon that sits in the overflow: a click must reach its program
    gaction("tray-set", json.dumps({"new_icons": "overflow"}))
    e = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "overflowed", "dialog-information", log)
    if check("mishap: old-style icon lands in the overflow", wait(lambda: "overflowed" in state()["tray"]["hidden"], 10), state()["tray"]):
        wait(lambda: state()["tray"]["xembed"]["icons"] and state()["tray"]["xembed"]["icons"][0]["picture"], 5)
        click(state()["tray"]["chevron"])
        r = wait(lambda: state()["flyout"] and state()["tray"]["icons"].get("overflowed"), 5)
        if r:
            click(r)
        ok = wait(lambda: "overflowed activate" in open(log).read() if os.path.exists(log) else False, 5)
        check("mishap: clicking it inside the overflow reaches the program", ok, open(log).read()[-200:] if os.path.exists(log) else "")
    key("Escape")
    e.kill()
    e.wait()
    gaction("tray-set", json.dumps({"new_icons": "bar"}))
    # 4. speed: mouse click on Start -> its command runs
    stamp = W + "/start-stamp"
    gaction("reload", None)
    times = []
    r = state()["parts"]["start"]
    move(*centre(r))
    time.sleep(0.3)
    for _ in range(12):
        if os.path.exists(stamp):
            os.remove(stamp)
        subprocess.run([XDO, "mousedown", "1"])
        t0 = time.monotonic()
        q = subprocess.Popen([XDO, "mouseup", "1"])
        while not os.path.exists(stamp) and time.monotonic() - t0 < 2:
            time.sleep(0.0003)
        times.append((time.monotonic() - t0) * 1000)
        q.wait()
        time.sleep(0.15)
    times.sort()
    check("speed: mouse release on Start to its program running: median %.0f ms, slowest %.0f ms (includes starting the test's click tool and the program)"
          % (times[len(times) // 2], times[-1]), times[len(times) // 2] < 40 and times[-1] < 150, times)
    # ... and a new window to its button on the bar
    t0 = time.monotonic()
    q = spawn(sys.executable, os.path.join(HERE, "fakewin.py"), "Speedy", "speedy")
    xid = wait(lambda: sh(XDO, "search", "--class", "Speedy"), 10, 0.01)
    t1 = time.monotonic()
    wait(lambda: btn("speedy"), 6, 0.01)
    took = (time.monotonic() - t1) * 1000
    check("speed: a new window has its button within a moment (%.0f ms, incl. one status round trip of ~60 ms)" % took, took < 400, took)
    q.kill()
    q.wait()


ITEMS = ["start", "tasks", "tray", "volume", "layout", "solarclock", "clock", "actioncenter", "peek"]
SECTIONS = (("windows", r_windows), ("reload", r_reload), ("tray", r_tray), ("flyouts", r_flyouts),
            ("fuzz", r_fuzz), ("hostile", r_hostile), ("dbus", r_dbus), ("mishaps", r_mishaps))


# How long a round's health may take to come to rest: gdk-pixbuf's image loaders (glycin) keep a
# loader process (a `gly-hdl-loader` thread, a socket, two pipes) for a while after a decode, and
# GLib lets idle worker threads go after about 15 s. Measured 2026-11-18 on this PC (5 decodes on a
# hidden screen): the loader leaves 30.3-30.5 s after a decode. SETTLE_CAP = 30.5 s x 1.5.
SETTLE_CAP = 46.0


def settled(h, base, most=None):
    """The round's health at rest. Sample once a second; pass on the first reading that is flat
    against `base` (the first measured round's), so the normal case adds nothing. Without a base
    (the first measured round) wait the whole cap and keep the lowest reading; at the cap judge the
    lowest reading as before. A real leak never comes to rest, so it still fails."""
    most = SETTLE_CAP if most is None else most
    best = dict(h)
    end = time.time() + most
    extra = 45.0                    # an image loader still alive at the cap (a busy machine: another
    n = dict(h)                     # suite beside this one): wait for it to leave, at most this long more
    while True:
        if base is not None and best["fds"] <= base["fds"] and best["threads"] <= base["threads"]:
            break
        if time.time() >= end:
            if n.get("loaders") and extra > 0:
                end, extra = time.time() + extra, 0
            else:
                break
        time.sleep(1.0)
        try:
            n = state()["health"]
        except Exception:
            break
        if (n["fds"], n["threads"]) < (best["fds"], best["threads"]):
            best = dict(n)
    return best


def main():
    cfg = {"start": {"command": "touch %s/start-stamp" % W}, "actioncenter": {"command": "true"},
           "taskview": {"command": "true"},                  # random clicks may land on it: never the real one
           "search": {"command": "true"},
           "items": ITEMS,
           "tasks": {"pinned": ["stresspin"], "hover_delay_ms": 80},     # a stand-in launcher (below), no real app
           "tray": {"shown": ["s1", "s2", "legacy1"], "order": []},
           "menu": {"task_manager": "true", "settings_editor": "true", "taskbar_settings": "touch %s/settings-page" % W,
                 "datetime_settings": "touch %s/datetime-page" % W, "tray_settings": "true"}}
    for k, v in json.loads(os.environ.get("STRESS_CFG") or "{}").items():      # e.g. '{"tasks": {"previews": false}}'
        cfg.setdefault(k, {}).update(v) if isinstance(v, dict) else cfg.__setitem__(k, v)
    os.makedirs(os.environ["NFUA_TASKBAR_CONFIG_DIR"], exist_ok=True)
    with open(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json"), "w") as f:
        json.dump(cfg, f)
    os.environ["XDG_DATA_HOME"] = os.path.join(W, "data")        # never the real ~/.local/share
    os.makedirs(os.path.join(W, "data", "applications"), exist_ok=True)
    with open(os.path.join(W, "data", "applications", "stresspin.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Stress Pin\nExec=true\nIcon=folder\nStartupWMClass=Stresspin\n")
    env = dict(os.environ, NFUA_TASKBAR_STALL="1")
    tb = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not check("taskbar starts", wait(lambda: state().get("rect"), 15)):
        return 1
    pid = state()["pid"]
    saved_cfg = None
    health = []
    # Round 0 is an unmeasured warm-up with the same actions: one-time lazy setup (gdk-pixbuf's loaders,
    # helper children, inotify watches) happens before the baseline, so the measured rounds judge only growth.
    for rnd in range(0, ROUNDS + 1):
        for name, fn in SECTIONS:
            if not want(name):
                continue
            t0 = time.time()
            try:
                fn()
            except Exception as e:
                check("round %d %s runs" % (rnd, name), False, repr(e)[:200])
            alive = tb.poll() is None
            st = state() if alive else {}
            ok = alive and st.get("pid") == pid
            if not check("round %d: %-8s taskbar alive and answering (%.0f s)" % (rnd, name, time.time() - t0), ok,
                         tb.returncode):
                return finish(tb)
        for _ in range(3):
            key("Escape")
        time.sleep(1.5)
        st = state()
        h = settled(st["health"], health[0] if health else None) if rnd else st["health"]
        if rnd == 0:
            print("      round 0 (warm-up, not measured): %s" % h, flush=True)
            continue
        health.append(h)
        print("      round %d: %s  buttons=%d tray=%d flyout=%s" % (
            rnd, h, len(st["tasks"]["buttons"]), len(st["tray"]["icons"]), st["flyout"] and st["flyout"]["classes"]), flush=True)
    st = state()
    check("nothing left open or stuck (no flyout, no window list, no tray drag, no edge drag)",
          st["flyout"] is None and not st["tasks"]["list"]["visible"] and st["tray"]["gap"] is None
          and st["edge"]["drag"] is None, (st["flyout"], st["tasks"]["list"]["visible"], st["tray"]["gap"], st["edge"]["drag"]))
    left = [b["key"] for b in st["tasks"]["buttons"] if "stress" in b["key"].lower() and not b["pinned"]]
    check("no buttons of closed test windows are left", not left, left)
    check("no tray icons of dead programs are left", not st["tray"]["icons"] and not st["tray"]["xembed"]["icons"],
          (list(st["tray"]["icons"]), st["tray"]["xembed"]["icons"]))
    if len(health) >= 3:
        a, b = health[1], health[-1]
        grow = (b["rss_mb"] - a["rss_mb"]) / (len(health) - 2)
        # Few rounds (the sweep runs 3): the resident size sits on one of two levels about 11 MB apart
        # (87 / 98 MB here), in any order from round to round (measured in three runs: high in round
        # 2 twice, in round 3 once): the allocator keeps or returns one block after the hostile tray
        # program's huge pictures. So a short run only fails on more than one such step; the rate
        # (1.5 MB a round) is judged from 5 rounds on.
        low = min(x["rss_mb"] for x in health)
        if len(health) >= 5:
            check("memory is flat: %.1f -> %.1f MB (%.2f MB per round after round 2)" % (a["rss_mb"], b["rss_mb"], grow),
                  grow < 1.5, health)
        else:
            check("memory stays on its level: lowest %.1f MB, last round %.1f MB (at most 15 MB apart)" % (low, b["rss_mb"]),
                  b["rss_mb"] - low < 15, health)
        f = health[0]                                  # the first measured round (after the warm-up)
        check("open files are flat: %d -> %d" % (f["fds"], b["fds"]), all(x["fds"] <= f["fds"] + 1 for x in health), health)
        check("threads are flat: %d -> %d" % (f["threads"], b["threads"]), all(x["threads"] <= f["threads"] + 1 for x in health), health)
        check("no child processes pile up: %d" % b["children"], all(x["children"] <= f["children"] for x in health), health)
    h = health[-1] if health else {}
    check("the main loop never froze for 0.25 s or more (longest %.0f ms, %d over 50 ms)" % (
        h.get("max_stall_ms", -1), h.get("stalls_over_50ms", -1)), 0 <= h.get("max_stall_ms", 999) < 250, h)
    check("no command injected through D-Bus ran", not os.path.exists(W + "/pwned"))
    run = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar")
    n = len(os.listdir(run)) if os.path.isdir(run) else 0
    check("picture files do not pile up (%d)" % n, n < 40, n)
    apps = os.path.join(os.environ.get("XDG_DATA_HOME", ""), "applications")
    evil = [f for f in (os.listdir(apps) if os.path.isdir(apps) else []) if "evil" in f or ".." in f]
    check("no launcher file written outside its folder", not evil and not os.path.exists("/tmp/evil.desktop"), evil)
    return finish(tb)


def finish(tb):
    log = ""
    try:
        with open(os.environ["NFUA_TASKBAR_LOG"]) as f:
            log = f.read()
    except OSError:
        pass
    bad = [ln for ln in log.split("\n") if "Traceback" in ln or "unhandled error" in ln or "Fatal Python" in ln]
    check("no errors in the taskbar log (%d)" % len(bad), not bad, "; ".join(bad[:3]))
    if bad:
        i = log.find("Traceback")
        print(log[max(0, i - 200):i + 2500])
    crit = [ln for ln in log.split("\n") if "CRITICAL" in ln or "Gtk-WARNING" in ln or "GLib-GObject" in ln]
    if crit:
        print("      toolkit warnings: %d, e.g. %s" % (len(crit), crit[0][:160]))
    if tb.poll() is None:
        tb.terminate()
        try:
            tb.wait(5)
        except subprocess.TimeoutExpired:
            tb.kill()
    check("it ends cleanly on SIGTERM", tb.returncode in (0, -15), tb.returncode)
    failed = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    for n in failed:
        print("  FAILED:", n)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
