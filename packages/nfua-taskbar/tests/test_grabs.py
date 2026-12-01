#!/usr/bin/env python3
"""Flyouts, menus and the Shut Down box versus keys and the lock screen, on the hidden screen with a real
taskbar (tests/hidden.sh). Real-Hardware Polish pass, items 6 + 7:

  hardware keys   while a flyout holds the keyboard, XF86MonBrightness* / XF86Audio* reach their normal
                  owner (tests/keyowner.py: passive grabs on the root window, as an Xfce shortcut or a
                  media player has them) or the taskbar's own volume keys; other keys still go to the flyout
  lock / sleep    a stand-in logind (tests/fakelogind.py) on the PRIVATE bus $NFUA_TASKBAR_LOGIND_BUS sends
                  PrepareForSleep(true) / Session.Lock (each closes within 1 s; Lock twice in a row as a Win+L
                  lock sends it: idempotent); the lock screen's session-bus signal; the
                  ReleaseGrabs hook. After each, tests/grabprobe.py (what xsecurelock does) must get both
                  grabs. A Lock of another session and PrepareForSleep(false) change nothing.
  standalone      `nfua-taskbar --shutdown-dialog` with no taskbar running closes on a Lock.

Never :0, never the system bus, never a real key to a real window (keys go through
nfua_common.testing.keys on the harness's own Xvfb only)."""
import json
import os
import signal
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
ADDR = os.environ.get("NFUA_TASKBAR_LOGIND_BUS", "")
if not ADDR.startswith("unix:path=") or "/run/dbus/" in ADDR:
    print("NFUA_TASKBAR_LOGIND_BUS must be a private test bus (hidden.sh sets it)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
W = os.environ["W"]
from nfua_common.testing import keys as kb, mouse  # noqa: E402

count = fails = 0
procs = []
SID = "t1"
OWN = "/org/freedesktop/login1/session/" + SID
OWNER_LOG = os.path.join(W, "keyowner.log")


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:500]), flush=True)
    return ok


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, timeout=30, **kw)


def state():
    for _ in range(5):
        try:
            return json.loads(sh(sys.executable, TASKBAR, "--status").stdout)
        except ValueError:
            time.sleep(0.3)
    return {}


def wait(cond, timeout=6.0, step=0.1):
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


def probe():
    """(keyboard, pointer) grab status another program gets: 0 = success, 1 = already grabbed."""
    out = sh(sys.executable, os.path.join(HERE, "grabprobe.py")).stdout.split()
    return (int(out[1]), int(out[3])) if len(out) == 4 else None


def owner_presses():
    try:
        with open(OWNER_LOG) as f:
            return [l.split()[1] for l in f if l.startswith("press ")]
    except OSError:
        return []


def centre(r):
    return r[0] + r[2] // 2, r[1] + r[3] // 2


def flyout_open():
    return bool(state().get("volume", {}).get("flyout"))


def open_volume():
    if flyout_open():
        return True
    mouse.click(*centre(state()["parts"]["volume"]))
    return wait(flyout_open, 4)


def tap(name, hold=0.08):
    kb.down(name)
    time.sleep(hold)
    kb.up(name)
    time.sleep(0.3)


logind = None
bus = None
try:
    # ---- the private "system" bus with the stand-in logind
    path = ADDR[len("unix:path="):]
    conf = os.path.join(W, "logind-bus.conf")
    with open(conf, "w") as f:
        f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" '
                '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>system</type>'
                '<listen>unix:path=%s</listen><policy context="default"><allow send_destination="*"/>'
                '<allow own="*"/><allow eavesdrop="false"/></policy></busconfig>' % path)
    bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--print-address"],
                           stdout=subprocess.PIPE, text=True)
    procs.append(bus)
    check("private bus for the stand-in logind", bus.stdout.readline().strip().startswith("unix:path=" + path))
    logind = subprocess.Popen([sys.executable, os.path.join(HERE, "fakelogind.py"), ADDR], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
    procs.append(logind)
    check("stand-in logind up", logind.stdout.readline().strip() == "ready")

    def logind_says(line):
        logind.stdin.write(line + "\n")
        logind.stdin.flush()
        return logind.stdout.readline().strip() == "ok"

    # ---- the owner of the brightness / media keys (an Xfce shortcut, a player)
    owner = subprocess.Popen([sys.executable, os.path.join(HERE, "keyowner.py"), OWNER_LOG,
                              "XF86MonBrightnessUp", "XF86MonBrightnessDown", "XF86AudioPlay", "XF86AudioMicMute"])
    procs.append(owner)
    check("stand-in key owner holds the brightness and media keys",
          wait(lambda: os.path.exists(OWNER_LOG) and "XF86MonBrightnessUp" in open(OWNER_LOG).read(), 5))

    # ---- a real taskbar: own volume keys on (it holds XF86Audio*Volume / Mute itself)
    cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "config.json"), "w") as f:
        json.dump({"items": ["start", "tasks", "volume", "layout", "clock"],
                   "volume": {"media_keys": True, "osd": False, "step": 5},
                   "start": {"command": "true"},
                   "winx": [["P_ower Options", "touch %s/winx-power" % W]],
                   "power": {k: "touch %s/power-ran-%s" % (W, k) for k in ("shutdown", "restart", "signout")}}, f)
    env = dict(os.environ, XDG_SESSION_ID=SID)
    tb = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    check("taskbar up", wait(lambda: state().get("rect"), 15))
    lw = wait(lambda: (state().get("lock_watch") or {}).get("session_path") and state()["lock_watch"], 6) or {}
    check("lock watch: on the stand-in logind, this session's object found (GetSession of $XDG_SESSION_ID)",
          lw.get("logind") and lw.get("session_path") == OWN and lw.get("lock_screen_signal"), lw)

    # ================================================================ hardware keys (item 7)
    check("volume flyout opens on a click", open_volume())
    check("... and holds the keyboard and pointer (a lock screen would fail now)", probe() == (1, 1), probe())
    n = len(owner_presses())
    tap("XF86MonBrightnessUp")
    check("brightness up while the flyout is open: its owner gets it (once)",
          wait(lambda: owner_presses()[n:] == ["XF86MonBrightnessUp"], 3), owner_presses()[n:])
    check("... the flyout closed and let the keyboard go", not flyout_open() and probe() == (0, 0), probe())

    check("flyout open again", open_volume())
    level = state()["volume"]["level"]
    tap("XF86AudioRaiseVolume")
    check("volume up while the flyout is open: the taskbar's own volume key works (+5)",
          wait(lambda: state()["volume"]["level"] == level + 5, 3), (level, state()["volume"]["level"]))
    check("... and the flyout stays open (its slider follows)", flyout_open())
    tap("XF86AudioMute")
    check("mute while open: the taskbar's own mute key", wait(lambda: state()["volume"]["muted"], 3), state()["volume"])
    tap("XF86AudioMute")
    wait(lambda: not state()["volume"]["muted"], 3)

    n = len(owner_presses())
    tap("a")
    check("an ordinary key still goes to the flyout (nobody else gets it, it stays open)",
          flyout_open() and owner_presses()[n:] == [], owner_presses()[n:])
    tap("XF86AudioPlay")
    check("play / pause while open: the player gets it, the flyout closes",
          wait(lambda: owner_presses()[n:] == ["XF86AudioPlay"], 3) and not flyout_open(), owner_presses()[n:])
    # a key held down (it repeats): without a flyout the owner gets the press and the repeats; with the
    # flyout open it must get them too (the flyout lets go at the first press), never twice as many
    m = len(owner_presses())
    tap("XF86MonBrightnessDown", hold=0.9)
    time.sleep(0.5)
    plain = owner_presses()[m:]
    check("flyout open again", open_volume())
    m = len(owner_presses())
    tap("XF86MonBrightnessDown", hold=0.9)
    time.sleep(0.5)
    held = owner_presses()[m:]
    check("a key held down while open: the owner gets it and its repeats (%d; %d with no flyout), none doubled"
          % (len(held), len(plain)), held and set(held) == {"XF86MonBrightnessDown"} and not flyout_open()
          and len(held) <= len(plain) + 1, (held, plain))
    check("flyout open again", open_volume())
    tap("Escape")
    check("Esc still closes it", wait(lambda: not flyout_open(), 2))

    # ================================================================ lock / sleep (item 6)
    check("flyout open", open_volume())
    logind_says("sleep false")
    time.sleep(0.5)
    check("PrepareForSleep(false) (woke up): nothing closes", flyout_open())
    logind_says("lock /org/freedesktop/login1/session/other")
    time.sleep(0.5)
    check("a Lock of another session: nothing closes", flyout_open())
    t0 = time.time()
    logind_says("sleep true")
    check("PrepareForSleep(true): the flyout closes within 1 s (the lock screen's contract)",
          wait(lambda: not flyout_open(), 3) and time.time() - t0 < 1.0, time.time() - t0)
    check("... and the lock screen gets the keyboard and the pointer", probe() == (0, 0), probe())

    check("flyout open", open_volume() and probe() == (1, 1))
    t0 = time.time()
    logind_says("lock " + OWN)
    check("Session.Lock of this session: the flyout closes within 1 s, both grabs free",
          wait(lambda: not flyout_open(), 3) and time.time() - t0 < 1.0 and probe() == (0, 0), (time.time() - t0, probe()))

    # a Win+L lock sends Session.Lock twice: the second one finds nothing and changes nothing
    sh(sys.executable, TASKBAR, "--shutdown-dialog")
    check("flyout and Shut Down box open", wait(lambda: state()["power"]["dialog"], 4) and open_volume())
    before = len((state().get("lock_watch") or {}).get("released") or [])
    t0 = time.time()
    logind_says("lock " + OWN)
    logind_says("lock " + OWN)
    check("Lock twice in a row: flyout and box closed within 1 s, both grabs free",
          wait(lambda: not flyout_open() and not state()["power"]["dialog"], 3) and time.time() - t0 < 1.0
          and probe() == (0, 0), (time.time() - t0, state()["power"], probe()))
    rel = ((state().get("lock_watch") or {}).get("released") or [])
    new_rel = [r["closed"] for r in rel][-2:] if len(rel) >= before + 2 else None
    check("... the first closed them, the second found nothing (idempotent)",
          new_rel is not None and "VolumeFlyout" in new_rel[0] and "shutdown-dialog" in new_rel[0] and new_rel[1] == [],
          rel[-3:])
    check("... nothing run, and the flyout opens again afterwards", (not os.path.exists(os.path.join(W, "power.log"))
          or not open(os.path.join(W, "power.log")).read().strip()) and open_volume())
    logind_says("lock " + OWN)
    check("... and the next Lock closes it again", wait(lambda: not flyout_open(), 3) and probe() == (0, 0))

    # a menu (right click on the speaker) holds a grab too
    mouse.click(*centre(state()["parts"]["volume"]), button=3)
    check("speaker menu open and holding the keyboard", wait(lambda: state()["volume"].get("menu"), 3) and probe() == (1, 1),
          state()["volume"].get("menu"))
    sh("gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
       "--signal", "io.github.nfuaos.LockScreen.Locking")
    check("the lock screen's own signal (session bus io.github.nfuaos.LockScreen.Locking): the menu closes, grabs free",
          wait(lambda: not state()["volume"].get("menu"), 3) and probe() == (0, 0), (state()["volume"].get("menu"), probe()))

    # the Win+X menu (a GTK menu with its own grab)
    sh(sys.executable, TASKBAR, "--winx")
    check("Win+X menu open, holding the keyboard", wait(lambda: state()["power"]["menu"], 3) and probe() == (1, 1))
    logind_says("sleep true")
    check("sleep: the Win+X menu closes, grabs free", wait(lambda: not state()["power"]["menu"], 3) and probe() == (0, 0),
          (state()["power"]["menu"], probe()))

    # the Shut Down box, and the ReleaseGrabs hook (what the lock screen can call and wait for)
    sh(sys.executable, TASKBAR, "--shutdown-dialog")
    check("Shut Down box open", wait(lambda: state()["power"]["dialog"], 4))
    check("flyout open over it", open_volume())
    r = sh("gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path", "/io/github/nfuaos/Taskbar",
           "--method", "io.github.nfuaos.Taskbar.Hooks.ReleaseGrabs", "test lock")
    check("ReleaseGrabs answers with what it closed", r.returncode == 0 and "VolumeFlyout" in r.stdout
          and "shutdown-dialog" in r.stdout, (r.returncode, r.stdout, r.stderr))
    check("... the box and the flyout are gone, grabs free right after the answer",
          not state()["power"]["dialog"] and not flyout_open() and probe() == (0, 0), (state()["power"], probe()))
    check("... and nothing was run (no shut down)", not os.path.exists(os.path.join(W, "power.log"))
          or not open(os.path.join(W, "power.log")).read().strip(), open(os.path.join(W, "power.log")).read()
          if os.path.exists(os.path.join(W, "power.log")) else "")
    r = sh("gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path", "/io/github/nfuaos/Taskbar",
           "--method", "io.github.nfuaos.Taskbar.Hooks.ReleaseGrabs", "")
    check("ReleaseGrabs with nothing open: an empty list", r.returncode == 0 and r.stdout.strip() == "(@as [],)", r.stdout)
    rel = (state().get("lock_watch") or {}).get("released") or []
    check("--status lists the last releases and why",
          [x["why"] for x in rel][-2:] == ["test lock", "ReleaseGrabs"], rel)
    check("taskbar still fine after all of it", state().get("running") is True and open_volume())
    tap("Escape")

    # a drag of the unlocked bar when the screen locks: it ends as with Esc (mover.kind reset), the bar where
    # it was, and a later pointer motion moves nothing
    sh(sys.executable, TASKBAR, "--set", "locked", "false")
    wait(lambda: state().get("settings", {}).get("locked") is False, 4)
    bar = state()["rect"]
    rect0 = state()["rect"]
    spot = (bar[0] + bar[2] // 2, bar[1] + bar[3] // 2)              # the free middle of the task row
    mouse.move(*spot)
    mouse.down(1)
    for dy in range(1, 6):
        mouse.move(spot[0], spot[1] - 8 * dy)                    # past the threshold: the drag is live
        time.sleep(0.05)
    check("unlocked bar: a press and a small motion on a free spot start a drag",
          wait(lambda: (state().get("mover") or {}).get("kind") == "move", 3), state().get("mover"))
    logind_says("lock " + OWN)
    check("Session.Lock during the drag: the drag ends (mover kind None), grabs free",
          wait(lambda: (state().get("mover") or {}).get("kind") is None, 3) and probe() == (0, 0),
          (state().get("mover"), probe()))
    mouse.move(spot[0], 40)                                        # far up: a live drag would jump to the top
    time.sleep(0.6)
    mouse.up(1)
    time.sleep(0.4)
    check("... the bar stays on its edge, a later motion moves nothing", state().get("rect") == rect0
          and (state().get("mover") or {}).get("kind") is None, (state().get("rect"), rect0, state().get("mover")))
    sh(sys.executable, TASKBAR, "--set", "locked", "true")

    # ================================================================ the Shut Down box on its own
    sh(sys.executable, TASKBAR, "--quit")
    check("taskbar quit", wait(lambda: tb.poll() is not None, 8))
    box = subprocess.Popen([sys.executable, TASKBAR, "--shutdown-dialog"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(box)
    found = wait(lambda: sh("xdotool", "search", "--name", "^Shut Down NFUA OS$").stdout.strip(), 8)
    time.sleep(1.5)                                      # its lock watch connects
    check("the Shut Down box runs on its own (no taskbar), still open after 1.5 s",
          found and box.poll() is None and sh("xdotool", "search", "--name", "^Shut Down NFUA OS$").stdout.strip())
    logind_says("lock " + OWN)
    logind_says("lock " + OWN)
    check("Session.Lock (twice, as Win+L sends it): the box on its own closes (its process ends)",
          wait(lambda: box.poll() is not None, 5), box.poll())
    check("... nothing run", not os.path.exists(os.path.join(W, "power.log"))
          or not open(os.path.join(W, "power.log")).read().strip())
    if box.poll() is None:                               # (it did not close: end it, the next box needs the name)
        box.terminate()
        box.wait(5)
    box = subprocess.Popen([sys.executable, TASKBAR, "--shutdown-dialog"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(box)
    wait(lambda: sh("xdotool", "search", "--name", "^Shut Down NFUA OS$").stdout.strip(), 8)
    time.sleep(1.5)
    check("a second box on its own, open", box.poll() is None
          and sh("xdotool", "search", "--name", "^Shut Down NFUA OS$").stdout.strip())
    logind_says("sleep true")
    check("PrepareForSleep(true): the box on its own closes", wait(lambda: box.poll() is not None, 5), box.poll())
    check("... nothing run either", not os.path.exists(os.path.join(W, "power.log"))
          or not open(os.path.join(W, "power.log")).read().strip())
finally:
    for p in reversed(procs):
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
