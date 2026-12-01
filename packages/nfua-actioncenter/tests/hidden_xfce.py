"""Xfce end-to-end (run by run-hidden-xfce.sh): real xfwm4 on a private Xvfb, the Action
Center started by D-Bus activation as org.freedesktop.Notifications, real notify-send /
Gio clients, real X clicks with xdotool mouse calls and real keys through nfua_common.testing.keys
(inside the shared harness w10_hidden only; never xdotool key)."""
import json
import os
import signal
import subprocess
import sys
import time
import warnings
import pwd

sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common.testing import keys

warnings.filterwarnings("ignore", category=DeprecationWarning)
from gi.repository import Gio, GLib

OUT = sys.argv[1]
assert os.environ["DISPLAY"] not in (":0", ":0.0")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import run as runmod
import xwin

FAILS, PASS = [], [0]
STUB = os.environ["NFUA_AC_STUB"]


def check(c, name, detail=""):
    if c:
        PASS[0] += 1
        print("ok  ", name, flush=True)
    else:
        FAILS.append(name)
        print("FAIL", name, detail, flush=True)


bus = Gio.bus_get_sync(Gio.BusType.SESSION)
signals = []
bus.signal_subscribe(None, "org.freedesktop.Notifications", None, "/org/freedesktop/Notifications", None,
                     Gio.DBusSignalFlags.NONE, lambda c, s, p, i, n, params: signals.append((n, params.unpack())))


def pump(sec=0.0):
    ctx = GLib.MainContext.default()
    end = time.time() + sec
    while True:
        while ctx.pending():
            ctx.iteration(False)
        if time.time() >= end:
            return
        time.sleep(0.01)


def stats():
    r = runmod.ask("STATS")
    try:
        return json.loads(r) if r else None
    except ValueError:
        return None


def wait_for(fn, t=5.0):
    end = time.time() + t
    while time.time() < end:
        pump()
        v = fn()
        if v:
            return v
        time.sleep(0.03)
    pump()
    return fn()


def notify(summary, body="", actions=(), hints=None, app="XfceTest", timeout=-1):
    h = {k: (v if isinstance(v, GLib.Variant) else GLib.Variant("s", v)) for k, v in (hints or {}).items()}
    r = bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                      "org.freedesktop.Notifications", "Notify",
                      GLib.Variant("(susssasa{sv}i)", (app, 0, "", summary, body, list(actions), h, timeout)),
                      GLib.VariantType("(u)"), 0, 10000, None)
    return r.unpack()[0]


def owner():
    try:
        r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                          GLib.Variant("(s)", ("org.freedesktop.Notifications",)), None, 0, 2000, None)
        return r.unpack()[0]
    except GLib.Error:
        return ""


def xdo(*a):
    return subprocess.run(["xdotool", *a], capture_output=True, text=True).stdout.strip()


def key(*names):
    for n in names:
        keys.press(n)
        time.sleep(0.03)


SCALE = int(os.environ.get("NFUA_TEST_SCALE") or 2)       # run-hidden-xfce.sh: 2, --profile small: 1
_g = xdo("getdisplaygeometry").split()
SW, SH = (int(_g[0]) // SCALE, int(_g[1]) // SCALE) if len(_g) == 2 else (1920, 1080)   # logical px


def click(gx, gy, button="1"):
    xdo("mousemove", str(int(gx * SCALE) + 1), str(int(gy * SCALE) + 1))
    time.sleep(0.05)
    xdo("click", button)


def actions_log():
    try:
        return open(os.path.join(STUB, "actions.log")).read()
    except OSError:
        return ""


def daemon_pid():
    s = stats()
    return s["pid"] if s else 0


# ---------------------------------------------------------------- activation by the first notification
check(not owner(), "no notification server yet")
t0 = time.time()
nid = notify("First", "started by D-Bus activation")
act_s = time.time() - t0
check(nid > 0 and owner(), "notify-send starts the Action Center by D-Bus activation", (nid, owner()))
print(f"activation + first Notify: {act_s * 1000:.0f} ms")
st = wait_for(lambda: (lambda s: s if s and s["entries"] >= 1 else None)(stats()), 8)
check(st and st["registered"], "notification server registered", st and st["registered"])
info = bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                     "GetServerInformation", None, None, 0, 2000, None).unpack()
check(info[0] == "NFUA Notification Center", "server information", info)
r = subprocess.run(["notify-send", "-a", "Shell", "plain notify-send", "body"], capture_output=True, text=True)
check(r.returncode == 0 and wait_for(lambda: stats()["entries"] >= 2), "notify-send works", r.stderr)

# ---------------------------------------------------------------- toast + click → ActionInvoked
runmod.ask("HIDE")
pump(0.3)
nid = notify("Toast", "click me", ["default", "Open", "later", "Later"])
st = wait_for(lambda: (lambda s: s if s["toasts"] else None)(stats()), 3)
check(st and st["toasts"], "toast shown on xfwm4")
if st and st["toast_geom"]:
    x, y, w, h = st["toast_geom"][-1]
    check(x + w == SW - 12 and y + h == SH - 12, "toast bottom right", st["toast_geom"])
    subprocess.run(["import", "-window", "root", os.path.join(OUT, "toast.png")], capture_output=True) \
        if False else subprocess.run(["hidden-shot", os.path.join(OUT, "toast.png")], capture_output=True,
                                     env=dict(os.environ, HIDDEN_DISPLAY=os.environ["DISPLAY"]))
    # the "Later" button: bottom strip, 2 buttons? only 1 non-default → full width
    click(x + w / 2, y + h - 14 - 15)
    ok = wait_for(lambda: any(n == "ActionInvoked" and p == (nid, "later") for n, p in signals), 3)
    check(ok, "toast button → ActionInvoked(later)", signals[-3:])
    check(wait_for(lambda: any(n == "NotificationClosed" and p[0] == nid for n, p in signals), 2),
          "non-resident: closed after the action (spec)")

# ---------------------------------------------------------------- panel
t0 = time.perf_counter()
subprocess.run([os.path.join(OUT, "client")])
# visible AND painted: the socket answers STATS before xfwm4 has mapped and exposed the panel
st = wait_for(lambda: (lambda s: s if s["visible"] and s["open_ms"] else None)(stats()), 3)
print(f"client → panel visible: {(time.perf_counter() - t0) * 1000:.0f} ms, first paint {st['open_ms'][-1]} ms")
check(st and st["geometry"] == [SW - 396, 0, 396, SH], "panel right edge, full height", st and st["geometry"])
check(st and st["grabbed"], "keyboard grabbed")
import xwin as _xw
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from xgrab import HotkeyProbe, key_down
key("Escape")
wait_for(lambda: not stats()["visible"], 2)
_probe = HotkeyProbe("KP_Divide", mods=4)          # a Ctrl+KP_Divide global shortcut
time.sleep(0.2)
with keys.held("ctrl"):
    key("KP_Divide")
time.sleep(0.3)
check(_probe.poll() == 1, "control: the shortcut fires with the panel closed", _probe.count)
subprocess.run([os.path.join(OUT, "client")], env=dict(os.environ))
wait_for(lambda: stats()["visible"] and stats()["grabbed"], 2)
key("a")                                    # a plain key stays with the panel
time.sleep(0.2)
check(stats()["visible"], "plain keys don't close the panel")
keys.hold("ctrl"); time.sleep(0.05); keys.hold("KP_Divide"); time.sleep(0.15)
keys.release("KP_Divide"); time.sleep(0.05); keys.release("ctrl")
time.sleep(0.4)
check(_probe.poll() == 2, "global shortcut (Ctrl+key) fires while the panel is open", _probe.count)
check(not stats()["visible"] and stats()["forwarded"] >= 1, "the panel closes and hands the key on")
check(not key_down(_probe), "no key left stuck after the hand-over")
subprocess.run([os.path.join(OUT, "client")], env=dict(os.environ))
wait_for(lambda: stats()["visible"] and stats()["grabbed"], 2)
with keys.held("ctrl"):
    key("KP_Divide")      # a quick tap
time.sleep(0.4)
check(_probe.poll() == 3 and not key_down(_probe), "quick tap: fires once, nothing stuck", _probe.count)
subprocess.run([os.path.join(OUT, "client")], env=dict(os.environ))
wait_for(lambda: stats()["visible"], 2)
subprocess.run(["hidden-shot", os.path.join(OUT, "panel.png")], capture_output=True,
               env=dict(os.environ, HIDDEN_DISPLAY=os.environ["DISPLAY"]))
key("Escape")
check(wait_for(lambda: not stats()["visible"], 2), "Esc closes")

# ---------------------------------------------------------------- focus the app by pid (xfwm4)
term = subprocess.Popen(["xterm", "-T", "Target", "-geometry", "60x10+100+100", "-e", "sleep 120"])
other = subprocess.Popen(["xterm", "-T", "Other", "-geometry", "60x10+900+500", "-e", "sleep 120"])
time.sleep(1.5)
xdo("search", "--name", "^Other$", "windowactivate")
time.sleep(0.4)
notify("Focus me", "no default action", hints={"sender-pid": GLib.Variant("x", term.pid)})
runmod.ask("HIDE")
pump(0.2)
subprocess.run([os.path.join(OUT, "client")])
st = wait_for(lambda: (lambda s: s if s["visible"] else None)(stats()), 3)
row = next(r for r in st["rows"] if r[0] == "card" and r[2] == "Focus me")
click(st["geometry"][0] + 60, st["geometry"][1] + st["geom"]["list_top"] + row[3] + 20)
time.sleep(0.05)
act = wait_for(lambda: (lambda n: n if n == "Target" else None)(xdo("getactivewindow", "getwindowname")), 3)
check(act == "Target", "click focuses the sender's window (xfwm4)", act)

# ---------------------------------------------------------------- full screen: no toast
wid = int(xdo("search", "--name", "^Other$"))
xdo("windowactivate", str(wid))
time.sleep(0.3)
xwin.set_fullscreen(wid, True)
time.sleep(0.6)
check(xwin.is_fullscreen(wid), "xfwm4 made it full screen")
sup = stats()["toasts_suppressed"]
notify("while fullscreen")
pump(0.5)
st = stats()
check(not st["toasts"] and st["toasts_suppressed"] > sup, "no toast over a full-screen window")
xwin.set_fullscreen(wid, False)

# ---------------------------------------------------------------- Xfce-specific actions
log0 = actions_log()
subprocess.run([os.path.join(OUT, "client")])
st = wait_for(lambda: (lambda s: s if s["visible"] else None)(stats()), 3)
def tile_click(st, tid):
    x, y, w_, h_ = st["geom"]["tiles"][tid]
    click(st["geometry"][0] + x + w_ // 2, st["geometry"][1] + y + h_ // 2)


tile_click(st, "settings")
check(wait_for(lambda: "nfua-settings" in actions_log()[len(log0):], 2), "All settings → nfua-settings",
      actions_log()[len(log0):])
check("xfce4-panel --plugin-event=genmon-25:refresh:bool:true" in actions_log(), "panel button refreshed on count changes")

# ---------------------------------------------------------------- load, leaks, signals
def cpu_ticks(pid):
    with open(f"/proc/{pid}/stat") as f:
        v = f.read().rsplit(")", 1)[1].split()
    return int(v[11]) + int(v[12])


def rss(pid):
    for line in open(f"/proc/{pid}/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1])




def open_panel():
    subprocess.run([os.path.join(OUT, "client")])
    return wait_for(lambda: (lambda s: s if s and s["visible"] else None)(stats()), 3)


def card_y(st, title):
    row = next(r for r in st["rows"] if r[0] == "card" and r[2] == title)
    return st["geometry"][1] + st["geom"]["list_top"] + row[3]


runmod.ask("HIDE")
pump(0.3)
# open timing over 12 toggles
for i in range(12):
    subprocess.run([os.path.join(OUT, "client")])
    wait_for(lambda: stats()["visible"], 2)
    time.sleep(0.1)
    subprocess.run([os.path.join(OUT, "client")])
    wait_for(lambda: not stats()["visible"], 2)
ms = sorted(stats()["open_ms"][-12:])
print("request -> first paint ms:", ms)
check(ms[len(ms) // 2] < 50, f"open median {ms[len(ms) // 2]} ms < 50", ms)
# card click -> ActionInvoked default
nid = notify("Card", "click me", ["default", "Open"])
st = open_panel()
click(st["geometry"][0] + 60, card_y(st, "Card") + 20)
check(wait_for(lambda: any(n == "ActionInvoked" and p == (nid, "default") for n, p in signals), 3),
      "card click -> ActionInvoked(default)")
check(wait_for(lambda: not stats()["visible"], 1), "panel closed after the click")
# X dismisses one: NotificationClosed(2) to the app
nid = notify("Dismiss me", "x")
st = open_panel()
n0 = st["entries"]
cy = card_y(st, "Dismiss me")
click(st["geometry"][0] + 8 + 380 - 18, cy + 18)        # the move shows the X, the click hits it
check(wait_for(lambda: stats()["entries"] == n0 - 1, 2), "X dismisses one", (n0, stats()["entries"]))
check(stats()["undo"] == 1 and not any(n == "NotificationClosed" and p == (nid, 2) for n, p in signals),
      "dismissed: Undo offered, app not told yet")
check(wait_for(lambda: any(n == "NotificationClosed" and p == (nid, 2) for n, p in signals), 11),
      "undo time over -> NotificationClosed(2)")
# mic tile (stub) and focus assist tile
st = stats() if stats()["visible"] else open_panel()
was_mic = st["tiles"]["mic"]["on"]
tile_click(st, "mic")
check(wait_for(lambda: stats()["tiles"]["mic"]["on"] is (not was_mic), 2), "mic tile toggled (stub)")
tile_click(st, "dnd")
check(wait_for(lambda: stats()["dnd"], 2), "focus assist on")
key("Escape")
wait_for(lambda: not stats()["visible"], 2)
sup = stats()["toasts_suppressed"]
notify("quiet please", "x")
pump(0.4)
check(not stats()["toasts"] and stats()["toasts_suppressed"] > sup, "focus assist holds toasts back")
st = open_panel()
tile_click(st, "dnd")
check(wait_for(lambda: not stats()["dnd"], 2), "focus assist off")
# turn an app off from its group header menu
notify("spam 1", "x", app="Spammy")
runmod.ask("HIDE")
pump(0.2)
st = open_panel()
grp = next(r for r in st["rows"] if r[0] == "group" and r[1] == "Spammy")
click(st["geometry"][0] + 60, st["geometry"][1] + st["geom"]["list_top"] + grp[3] + 15, button="3")
time.sleep(0.4)
key("Down", "Down", "Down", "Return")
check(wait_for(lambda: [m[0] for m in stats()["muted"]] == ["Spammy"], 2), "app turned off from its menu",
      stats()["muted"])
hits = stats()["muted_hits"]
notify("spam 2", "x", app="Spammy")
check(wait_for(lambda: stats()["muted_hits"] == hits + 1, 2), "turned-off app: kept out")
# ---------------------------------------------------------------- v2: real keys and mouse
json.dump([{"bus": "org.mpris.MediaPlayer2.test", "name": "Player", "status": "Playing", "title": "Song",
            "artist": "Band", "art": "", "can_next": True, "can_prev": True, "can_play": True}],
          open(os.path.join(STUB, "media.json"), "w"))
for i in range(4):
    notify(f"Stack {i}", "stacked", app="Stacky")
notify("Needle", "find me by typing", app="Hay")
runmod.ask("HIDE")
pump(0.3)
st = open_panel()
st = wait_for(lambda: (lambda s: s if s["media"] else None)(stats()), 4)
check(bool(st) and st["geom"]["media"] is not None, "now playing card appears (stub player)")
check([r[2] for r in st["rows"] if r[1] == "Stacky" and r[0] != "group"] == ["2 older", "Stack 2", "Stack 3"],
      "long group is stacked", [r[2] for r in st["rows"] if r[1] == "Stacky"])
bx, by, bw, bh = st["geom"]["media_btns"]["mnext"]
click(st["geometry"][0] + bx + bw // 2, st["geometry"][1] + by + bh // 2)
check(wait_for(lambda: "media Next org.mpris.MediaPlayer2.test" in actions_log(), 2), "next track button")
wait_for(lambda: stats()["grabbed"], 3)
keys.type_text("need")
st = wait_for(lambda: (lambda s: s if s["filter"] == "need" else None)(stats()), 2)
check(bool(st) and [r[2] for r in st["rows"] if r[0] == "card"] == ["Needle"], "typing filters (real keys)",
      stats()["filter"])
key("Escape")
check(wait_for(lambda: stats()["filter"] == "" and stats()["visible"], 2), "Esc clears the filter, panel stays")
key("Up")
st = wait_for(lambda: (lambda s: s if s["sel"] else None)(stats()), 2)
n0 = st["entries"]
key("Delete")
check(wait_for(lambda: stats()["entries"] == n0 - 1 and stats()["undo"] == 1, 2), "Up + Delete dismisses")
st = stats()
ux, uy, uw, uh = st["geom"]["undo_link"]
click(st["geometry"][0] + ux + uw // 2, st["geometry"][1] + uy + uh // 2)
check(wait_for(lambda: stats()["entries"] == n0 and stats()["undo"] == 0, 2), "Undo link brings it back")
# swipe a card to the right with the real mouse
st = stats()
vx, vy, vw, vh = st["geom"]["view"]                # a card that is on screen (a short panel shows fewer)
uid, (cx, cy, cw, ch) = next(((u, r) for u, r in st["geom"]["cards"].items() if vy <= r[1] and r[1] + r[3] <= vy + vh),
                             next(iter(st["geom"]["cards"].items())))
gx, gy = st["geometry"][0] + cx + 40, st["geometry"][1] + cy + ch // 2
xdo("mousemove", str(gx * SCALE), str(gy * SCALE))
xdo("mousedown", "1")
for dx in (30, 80, 140, 200):
    xdo("mousemove", str((gx + dx) * SCALE), str(gy * SCALE))
    time.sleep(0.03)
xdo("mouseup", "1")
check(wait_for(lambda: uid not in stats()["geom"]["cards"] and stats()["visible"], 2), "swipe right dismisses")
# mixer chevron
st = stats()
mx, my, mw, mh = st["geom"]["mixchev"]
click(st["geometry"][0] + mx + mw // 2, st["geometry"][1] + my + mh // 2)
check(wait_for(lambda: stats()["mixer_open"], 2), "mixer opens")
click(st["geometry"][0] + mx + mw // 2, st["geometry"][1] + my + mh // 2)
check(wait_for(lambda: not stats()["mixer_open"], 2), "mixer closes")
os.unlink(os.path.join(STUB, "media.json"))
key("Escape")
wait_for(lambda: not stats()["visible"], 2)
# click outside closes
runmod.ask("SHOW")
wait_for(lambda: stats()["visible"], 2)
click(300, 300)
check(wait_for(lambda: not stats()["visible"], 1), "click outside closes")
# rapid toggles, memory, fds, idle CPU
for i in range(60):
    subprocess.Popen([os.path.join(OUT, "client")])
    time.sleep(0.01 if i % 3 else 0.12)
time.sleep(1.2)
check(stats() is not None, "alive after 60 rapid toggles")
runmod.ask("HIDE")
pid = daemon_pid()
for rnd in range(2):
    for i in range(150):
        runmod.ask("SHOW")
        time.sleep(0.02)
        runmod.ask("HIDE")
    time.sleep(1.0)
    if rnd == 0:
        r1 = rss(pid)
r2 = rss(pid)
print(f"RSS after 150 opens {r1} kB, after 300 {r2} kB")
check(r2 - r1 < 6000, "no RSS growth over the second 150 opens", (r1, r2))
st = stats()
check(st["fds"] < 60 and st["threads"] < 16, "fds/threads bounded", (st["fds"], st["threads"]))
c0 = cpu_ticks(pid)
time.sleep(10)
c1 = cpu_ticks(pid)
print(f"idle CPU: {c1 - c0} ticks in 10 s")
check(c1 - c0 <= 2, "idle CPU ~0", c1 - c0)

# ---------------------------------------------------------------- crash: next notification restarts it
pid = daemon_pid()
os.kill(pid, signal.SIGKILL)
time.sleep(0.5)
check(not owner(), "name freed after SIGKILL")
t0 = time.time()
nid = notify("After crash", "re-activated")
check(nid > 0 and wait_for(lambda: (stats() or {}).get("pid", pid) != pid, 8), "next notification re-activates it")
print(f"re-activation after a crash: {(time.time() - t0) * 1000:.0f} ms")
check(wait_for(lambda: any(r[2] == "After crash" for r in (stats() or {}).get("rows", [])) or
               (stats() or {}).get("entries", 0) >= 4, 5), "the notification that woke it was kept")

# SIGTERM: name released, clean exit
pid = daemon_pid()
os.kill(pid, signal.SIGTERM)
check(wait_for(lambda: not owner(), 4), "SIGTERM releases the name")
for p in (term, other):
    p.terminate()
print(f"hidden xfce e2e: {PASS[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
