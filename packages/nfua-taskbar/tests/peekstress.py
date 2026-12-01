#!/usr/bin/env python3
"""Peek (Show desktop on hover) stress test: run inside tests/hidden.sh (private Xvfb with xfwm4).
    tests/hidden.sh <workdir> python3 tests/peekstress.py [cycles] [--root TASKBAR_DIR]
Starts the taskbar and tests/peekwins.py, then drives the pointer over the Show desktop strip in
mixed patterns (slow, fast, out just as the peek starts, back in quickly, hover -> click -> hover ->
click) and after each cycle checks that the same stand-in windows are shown, in the same stacking
order, with the same window focused. Last line: "N cycles, M bad" (+ the kinds)."""
import json, os, random, subprocess, sys, time
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv else os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
W = os.environ["W"]
N = int(next((a for a in sys.argv[1:] if a.isdigit()), "200"))
XDO = "/usr/bin/xdotool"
random.seed(int(os.environ.get("PEEK_SEED", "7")))


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout


def ids(prop, xid="-root"):
    out = sh("xprop", *(["-root"] if xid == "-root" else ["-id", str(xid)]), prop)
    return [int(v, 16) for v in out.split("#", 1)[1].replace(",", " ").split()] if "#" in out else []


def snapshot():
    mine = set(int(x) for x in sh(XDO, "search", "--class", "Peekwin").split())
    stack = [w for w in ids("_NET_CLIENT_LIST_STACKING") if w in mine]
    shown = [w for w in stack if "_NET_WM_STATE_HIDDEN" not in sh("xprop", "-id", str(w), "_NET_WM_STATE")]
    active = (ids("_NET_ACTIVE_WINDOW") or [0])[0]
    return {"shown": shown, "active": active if active in mine else 0,
            "desktop": "= 1" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP")}


cfgdir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
os.makedirs(cfgdir, exist_ok=True)
with open(os.path.join(cfgdir, "config.json"), "w") as f:
    json.dump({"items": ["start", "tasks", "clock", "peek"], "start": {"command": "true", "drag_command": ""}}, f)
tb = subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(3)
wins = subprocess.Popen([sys.executable, os.path.join(HERE, "peekwins.py")])
time.sleep(4)
st = json.loads(sh(sys.executable, TASKBAR, "--status"))
peek = st["parts"]["peek"]
PX, PY = peek[0] + peek[2] // 2, peek[1] + peek[3] // 2
AWAY = (1900, 1000)          # over the windows, off the strip


def move(x, y):
    subprocess.run([XDO, "mousemove", str(x), str(y)])


def cycle(kind):
    if kind == "slow":
        move(PX, PY); time.sleep(0.9); move(*AWAY)
    elif kind == "fast":                        # in and out before the peek starts
        move(PX, PY); time.sleep(random.uniform(0.05, 0.4)); move(*AWAY)
    elif kind == "edge":                        # out right as the peek starts (hover_ms 500)
        move(PX, PY); time.sleep(random.uniform(0.47, 0.6)); move(*AWAY)
    elif kind == "bounce":                      # peek, out, quickly back in, out again
        move(PX, PY); time.sleep(0.7); move(*AWAY); time.sleep(random.uniform(0.02, 0.15))
        move(PX, PY); time.sleep(random.uniform(0.3, 0.8)); move(*AWAY)
    elif kind == "jitter":                      # several quick ins and outs while peeking
        move(PX, PY); time.sleep(0.7)
        for _ in range(random.randint(2, 5)):
            move(PX - 30, PY); time.sleep(random.uniform(0.01, 0.12)); move(PX, PY); time.sleep(random.uniform(0.05, 0.6))
        move(*AWAY)
    elif kind == "click":                       # hover, click (keeps the desktop), hover, out, click again
        move(PX, PY); time.sleep(0.8)
        subprocess.run([XDO, "click", "1"]); time.sleep(0.3)
        move(*AWAY); time.sleep(0.3); move(PX, PY); time.sleep(0.8)
        subprocess.run([XDO, "click", "1"]); time.sleep(0.2); move(*AWAY)
    elif kind == "toast":                       # a notification pops up during the peek
        move(PX, PY); time.sleep(0.75); os.kill(wins.pid, 10); time.sleep(0.4); move(*AWAY)
        time.sleep(1.0)
    elif kind == "steal":                       # an app raises a window during the peek: the
        move(PX, PY); time.sleep(0.75)          # peek ends there (Windows too); after it the
        os.kill(wins.pid, 12); time.sleep(0.4)  # windows must still all be back
        move(*AWAY)
    time.sleep(0.9)                             # settle (the restore's own delays)


base = snapshot()
print("start:", len(base["shown"]), "shown, active", hex(base["active"]), "desktop", base["desktop"], flush=True)
kinds = (sys.argv[sys.argv.index("--kinds") + 1].split(",") if "--kinds" in sys.argv
         else ["slow", "fast", "edge", "bounce", "jitter", "click", "toast", "steal"])
bad = {}
for i in range(N):
    k = random.choice(kinds)
    cycle(k)
    now = snapshot()
    want = base
    if k == "steal":                            # expected: everything back, the raised window on top + focused
        raised = int(sh(XDO, "search", "--name", "^pk-normal-2$").split()[0])
        order = [w for w in base["shown"] if w != raised] + [raised]
        want = {"shown": order, "active": raised, "desktop": False}
    if now != want:
        what = ("missing" if set(now["shown"]) < set(want["shown"]) else
                "set" if set(now["shown"]) != set(want["shown"]) else
                "order" if now["shown"] != want["shown"] else "focus" if now["active"] != want["active"] else "desktop")
        bad.setdefault(k, {}).setdefault(what, 0)
        bad[k][what] += 1
        print("cycle %d %s: %s  shown %d/%d, desktop %s" % (i, k, what, len(now["shown"]), len(want["shown"]), now["desktop"]), flush=True)
        if "-v" in sys.argv:
            name = lambda w: sh("xprop", "-id", str(w), "WM_NAME").split("=", 1)[-1].strip().strip('"')   # noqa: E731
            print("    want", [name(w) for w in want["shown"]], name(want["active"]) if want["active"] else "-")
            print("    now ", [name(w) for w in now["shown"]], name(now["active"]) if now["active"] else "-", flush=True)
        # put everything back for the next cycle: show-desktop off, restore by hand
        for w in base["shown"]:
            subprocess.run([XDO, "windowactivate", "--sync", str(w)], timeout=5, capture_output=True)
        if base["active"]:
            subprocess.run([XDO, "windowactivate", "--sync", str(base["active"])], timeout=5, capture_output=True)
        time.sleep(0.5)
        base = snapshot()
    elif k == "steal":
        base = now
total = sum(sum(v.values()) for v in bad.values())
wins.terminate()
subprocess.run([sys.executable, TASKBAR, "--quit"])
tb.wait(5)
print("%d cycles, %d bad  %s" % (N, total, json.dumps(bad)))
sys.exit(1 if total else 0)
