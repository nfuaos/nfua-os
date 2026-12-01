"""The command line and the background holder, end to end on a private screen and bus:
stand-in notification server, sound player, Notification Center and Voice Commands; the time
comes from a file (no real waiting). Signals only to our own processes, by pid."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_clock import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common import automation, instance  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("holder")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
BIN = os.path.join(W, "clock-bin")
os.makedirs(BIN, exist_ok=True)
LOGS = {k: os.path.join(W, k + ".log") for k in ("notes", "player", "dnd", "voice")}
CLOCK = os.path.join(W, "clock-now")
T0 = 1_800_000_000.0


def standin(name, log):
    p = os.path.join(BIN, name)
    with open(p, "w") as f:
        f.write('#!/bin/sh\necho "$*" >> "%s"\nexit 0\n' % log)
    os.chmod(p, 0o755)
    return p


standin("player", LOGS["player"])
SLOW = os.path.join(W, "slow-player")
with open(os.path.join(BIN, "player"), "w") as f:        # logs its pid; with the flag file it keeps playing
    f.write('#!/bin/sh\necho "$$ $*" >> "%s"\n[ -e "%s" ] && exec sleep 30\nexit 0\n' % (LOGS["player"], SLOW))
standin("nfua-actioncenter", LOGS["dnd"])
standin("nfua-voice", LOGS["voice"])
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["NFUA_CLOCK_PLAYER"] = os.path.join(BIN, "player")
os.environ["NFUA_CLOCK_TEST_CLOCK"] = CLOCK
for k in automation.keys():
    del os.environ[k]
SOCK = instance.socket_path("nfua-clock")


def set_time(v):
    with open(CLOCK, "w") as f:
        f.write(repr(float(v)))


def run(*args, env=None, timeout=30):
    e = dict(os.environ, **(env or {}))
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, env=e, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def js(text):
    try:
        return json.loads(text)
    except ValueError:
        return {"_raw": text}


def lines(name):
    try:
        with open(LOGS[name]) as f:
            return [x.rstrip("\n") for x in f]
    except OSError:
        return []


def notes():
    return [json.loads(x) for x in lines("notes")]


def wait_for(fn, secs=8.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return fn()


def tick():
    return instance.ask(SOCK, "TICK", timeout=5)


def status():
    return js(run("--status", "--json")[1])


def published():
    p = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "clock", "state.json")
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


set_time(T0)
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "standin_notify.py"), LOGS["notes"]])
t.ok(wait_for(lambda: any(n["m"] == "ready" for n in notes())), "stand-in notification server ready")


def basics():
    st = status()
    t.eq((st.get("running"), st.get("timers")), (False, []), "status while not running: nothing")
    rc, out, err = run("--timer", "abc")
    t.eq(rc, 2, "bad length: usage error", err)
    rc, out, err = run("--stopwatch", "fly")
    t.eq(rc, 2, "bad stopwatch word: usage error")
    rc, out, _ = run("--resume-saved")
    t.eq(rc, 0, "resume-saved with nothing saved exits at once")
    t.eq(instance.lock_pid("nfua-clock"), None, "... and starts nothing")


def timers():
    rc, out, err = run("--timer", "5m", "--label", "Tea")
    r = js(out)
    t.eq((rc, r.get("label"), r.get("ends_at"), r.get("total")), (0, "Tea", T0 + 300, 300.0), "--timer 5m --label Tea", err)
    t.ok(instance.lock_pid("nfua-clock"), "the background holder runs")
    rc, out, _ = run("--timer", "90s")
    t.eq(js(out).get("label"), "1 min 30 s timer", "--timer 90s: default name")
    st = status()
    t.eq((st.get("running"), [x["label"] for x in st.get("timers", [])]), (True, ["Tea", "1 min 30 s timer"]),
         "status lists both")
    t.eq(st.get("visible"), False, "no window")
    pub = published()
    t.eq((pub or {}).get("active", {}).get("label"), "1 min 30 s timer", "Start logo: soonest timer active")
    t.eq([i["label"] for i in (pub or {}).get("items", [])], ["1 min 30 s timer", "Tea"], "Start logo: items")
    set_time(T0 + 89)
    tick()
    t.eq([n for n in notes() if n["m"] == "Notify"], [], "nothing ends early")
    set_time(T0 + 90)
    tick()
    n = wait_for(lambda: [x for x in notes() if x["m"] == "Notify"])
    t.ok(n and n[0]["summary"] == "1 min 30 s timer is done", "notification at the end", n)
    if n:
        t.eq(n[0]["actions"], ["stop", "Stop", "snooze", "Snooze 5 min", "restart", "Restart", "default", "Open"],
             "notification actions: Stop first")
        t.eq((n[0]["app"], n[0]["hints"].get("urgency"), n[0]["hints"].get("desktop-entry")), ("Clock", 2, "nfua-clock"),
             "notification app, urgency, desktop entry")
    t.ok(wait_for(lambda: [x for x in lines("player") if "alarm-clock-elapsed" in x]), "end sound played", lines("player"))
    t.ok(wait_for(lambda: len(lines("player")) >= 2, 6), "the sound repeats", lines("player"))
    pub = published()
    t.eq([r["label"] for r in (pub or {}).get("ringing", [])], ["1 min 30 s timer"], "Start logo: ringing listed")
    nid = n[0]["id"] if n else 0
    subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
                    "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Invoke",
                    "uint32 %d" % nid, "snooze"], capture_output=True, timeout=5)

    def snoozed():
        x = [x for x in status().get("timers", []) if x["label"] == "1 min 30 s timer"]
        return x and x[0]["state"] == "running" and x[0]
    s = wait_for(snoozed)
    t.ok(s and s["ends_at"] == T0 + 90 + 300, "Snooze from the notification runs it 5 min again", s)
    played = len(lines("player"))
    time.sleep(2.0)
    t.ok(len(lines("player")) <= played + 1, "the sound stops after an action")
    rc, out, _ = run("--cancel")
    t.eq((rc, js(out).get("cancelled")), (0, ["Tea"]), "--cancel = the timer that ends first (Tea, 5:00 < 6:30)")
    rc, out, _ = run("--cancel", "nothing-like-this")
    t.eq(rc, 1, "--cancel unknown name refused")
    rc, out, _ = run("--pause", "1 min 30 s timer")
    t.eq((rc, js(out).get("paused")), (0, True), "--pause by name")
    rc, out, _ = run("--plus", "1 min 30 s timer", "30")
    t.eq(js(out).get("left"), 330.0, "--plus NAME 30")
    rc, out, _ = run("--cancel", "all")
    t.eq(rc, 0, "--cancel all")


def stopwatch():
    set_time(T0 + 1000)
    run("--stopwatch", "start")
    set_time(T0 + 1012.5)
    rc, out, _ = run("--stopwatch", "lap")
    t.eq(js(out).get("laps"), [{"lap": 1, "time": 12.5, "total": 12.5}], "--stopwatch lap")
    set_time(T0 + 1020)
    rc, out, _ = run("--stopwatch", "stop")
    r = js(out)
    t.eq((r.get("running"), r.get("elapsed")), (False, 20.0), "--stopwatch stop")
    t.eq(published().get("stopwatch", {}).get("running"), False, "Start logo file: stopwatch state")
    run("--stopwatch", "reset")
    t.eq(js(run("--list", "--json")[1]).get("stopwatch", {}).get("elapsed"), 0.0, "--stopwatch reset; --list --json")


def focus():
    rc, out, _ = run("--set", "focus_dnd=on")
    t.eq(rc, 0, "--set focus_dnd=on")
    rc, out, _ = run("--focus", "start")
    r = js(out)
    t.eq((rc, r.get("phase"), r.get("state")), (0, "focus", "running"), "--focus start")
    t.ok(wait_for(lambda: "--set focus_assist=+25" in lines("dnd")), "Do not disturb on for 25 min", lines("dnd"))
    pub = published()
    t.eq(((pub or {}).get("active") or {}).get("kind"), "focus", "Start logo: focus round active")
    rc, out, _ = run("--focus", "pause")
    t.ok(wait_for(lambda: "--set focus_assist=off" in lines("dnd")), "Do not disturb off while paused")
    run("--focus", "resume")
    set_time(T0 + 1020 + 25 * 60 + 1)
    tick()
    n = wait_for(lambda: [x for x in notes() if x["m"] == "Notify" and x["summary"] == "Focus is over"])
    t.ok(n and "Short break" in n[0]["body"] and "start" in n[0]["actions"], "focus end notification", n)
    t.ok(wait_for(lambda: lines("dnd")[-1:] == ["--set focus_assist=off"]), "Do not disturb off after the round")
    st = status().get("focus", {})
    t.eq((st.get("phase"), st.get("state"), st.get("today")), ("short", "waiting", 1), "break waits; today 1")
    if n:
        subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
                        "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Invoke",
                        "uint32 %d" % n[0]["id"], "start"], capture_output=True, timeout=5)
    t.ok(wait_for(lambda: status().get("focus", {}).get("state") == "running"), "Start break from the notification")
    run("--focus", "stop")
    run("--set", "focus_dnd=off")


CENTER_LOG = os.path.join(W, "center.log")


def center():
    try:
        with open(CENTER_LOG) as f:
            return [json.loads(x) for x in f]
    except OSError:
        return []


def start_center(mode):
    before = len([x for x in center() if x["m"] == "ready"])
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "standin_center.py"), CENTER_LOG, mode])
    wait_for(lambda: len([x for x in center() if x["m"] == "ready"]) > before)
    return p


def stop_center(p):
    p.terminate()
    p.wait(5)


def focus_hold():
    """Do not disturb as a HOLD on the Notification Center: the user's setting (--set) is never
    used while the method exists; new name first, old name second; a crash releases it."""
    run("--set", "focus_dnd=on")
    dnd_before = len(lines("dnd"))
    c = start_center("new")
    rc, out, _ = run("--focus", "start")
    h = wait_for(lambda: [x for x in center() if x["m"] == "hold"])
    t.ok(h and h[0]["mode"] == "new" and h[0]["who"] == "Clock focus", "hold on the new name", h)
    st = status()
    t.eq((st.get("dnd_on"), st.get("dnd_how")), (True, "hold"), "status: held")
    run("--focus", "pause")
    r = wait_for(lambda: [x for x in center() if x["m"] == "release"])
    t.ok(r and r[0]["ok"] and h and r[0]["cookie"] == h[0]["cookie"], "released with its cookie (uint) by the holder", r)
    t.ok(h and r and r[0]["sender"] == h[0]["sender"], "held and released on the holder's own connection")
    run("--focus", "resume")
    h2 = wait_for(lambda: [x for x in center() if x["m"] == "hold"][1:])
    t.ok(h2, "held again on resume")
    pid = instance.lock_pid("nfua-clock")
    if pid:
        os.kill(pid, signal.SIGKILL)
    g = wait_for(lambda: [x for x in center() if x["m"] == "gone"])
    t.ok(g and h2 and g[0]["cookie"] == h2[0]["cookie"], "a killed holder's hold goes with its bus name", g)
    t.ok(wait_for(lambda: instance.lock_pid("nfua-clock") is None), "holder gone (killed by pid)")
    stop_center(c)
    c = start_center("old")
    run("--focus", "stop")
    run("--focus", "start")
    h3 = wait_for(lambda: [x for x in center() if x["m"] == "hold" and x["mode"] == "old"])
    t.ok(h3, "without the new name: hold on the old name", h3)
    run("--focus", "stop")
    t.ok(wait_for(lambda: [x for x in center() if x["m"] == "release" and x["mode"] == "old"]), "released on stop")
    stop_center(c)
    t.eq(len(lines("dnd")), dnd_before, "the user's own setting (--set focus_assist) was never used")
    run("--set", "focus_dnd=off")


def idle_quit():
    """The case found live: the window was opened, timers started, the window closed, the timers
    rang and were never dismissed. The holder must wake when the ringing time ends and quit on
    its own (no TICK from the test), within the short grace."""
    set_time(T0 + 7000)
    win = subprocess.Popen([sys.executable, RUN])
    t.ok(wait_for(lambda: status().get("visible") is True), "window open")
    run("--timer", "1m")
    run("--timer", "3m")
    instance.ask(SOCK, "CLOSE", timeout=5)
    t.ok(wait_for(lambda: status().get("visible") is False), "window closed, holder stays (timers armed)")
    set_time(T0 + 7000 + 180)
    tick()
    st = status()
    done = sorted(x["done_at"] for x in st.get("timers", []) if x["state"] == "done")
    t.eq(len(done), 2, "both timers rang (not dismissed)")
    if len(done) == 2:
        t.eq(st.get("wake_at"), done[0] + 900, "armed for the end of the first ringing time")
        set_time(st["wake_at"] - 0.3)
        tick()                                   # re-arms ~0.3 s ahead in real time
        set_time(done[1] + 901)                  # ... and the clock passes both ring ends meanwhile
    t.ok(wait_for(lambda: win.poll() is not None, 8), "the holder quit by itself after the ringing time")
    if win.poll() is None:
        win.kill()
        win.wait(5)
    t.eq(win.returncode, 0, "clean exit")
    t.eq(len(js(run("--list", "--json")[1]).get("timers", [])), 2, "the finished timers stay listed")
    run("--cancel", "1 min timer")
    run("--cancel", "3 min timer")


def quit_cmd():
    rc, out, _ = run("--timer", "10m", "--label", "Kept")
    pid = instance.lock_pid("nfua-clock")
    rc, out, _ = run("--quit")
    r = js(out)
    t.eq((rc, r.get("was_running"), r.get("pid"), r.get("stopped")), (0, True, pid, True), "--quit stops the holder", out)
    t.eq(instance.lock_pid("nfua-clock"), None, "... and it is gone when --quit returns")
    t.ok([x for x in js(run("--list", "--json")[1]).get("timers", []) if x["label"] == "Kept"], "the timer stays saved")
    rc, out, _ = run("--quit")
    t.eq((rc, js(out).get("was_running"), js(out).get("stopped")), (0, False, True), "--quit when not running")
    run("--cancel", "Kept")
    run("--quit")


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(") ")[1][0] != "Z"
    except (OSError, IndexError):
        return False


def playing_pid(start_count):
    new = lines("player")[start_count:]
    for x in new:
        pid = int(x.split()[0])
        if alive(pid):
            return pid
    return None


def ring(label, secs=5):
    """Start a timer and let it end; returns (notification, player pid) while it is ringing."""
    run("--timer", "%ds" % secs, "--label", label)
    base = js(run("--list", "--json")[1])["now"]
    plays = len(lines("player"))
    nb = len(notes())
    set_time(base + secs)
    tick()
    n = wait_for(lambda: [x for x in notes()[nb:] if x["m"] == "Notify" and x["summary"] == "%s is done" % label])
    pid = wait_for(lambda: playing_pid(plays))
    return (n[0] if n else None), pid


def invoke(nid, action):
    subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
                    "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.Invoke",
                    "uint32 %d" % nid, action], capture_output=True, timeout=5)


def stop_action():
    open(SLOW, "w").close()
    try:
        n, pid = ring("Bell")
        t.ok(n and n["actions"][:2] == ["stop", "Stop"], "Stop is the first button", n and n["actions"])
        t.ok(pid, "the sound plays (stand-in player running)")
        if n and pid:
            t0 = time.monotonic()
            invoke(n["id"], "stop")
            while alive(pid) and time.monotonic() - t0 < 3:
                time.sleep(0.002)
            dt = time.monotonic() - t0
            t.ok(not alive(pid) and dt < 0.3, "Stop silences the player at once (%.0f ms incl. the D-Bus call)" % (dt * 1000))
            plays = len(lines("player"))
            time.sleep(1.6)
            t.eq(len(lines("player")), plays, "no repeat after Stop")
        st = status()
        b = [x for x in st.get("timers", []) if x["label"] == "Bell"]
        t.ok(b and b[0]["state"] == "done" and not b[0]["ringing"], "the timer is done and no longer ringing", b)
        t.ok(not st.get("sound_playing"), "nothing sounding (or the holder has already quit)", st.get("sound_playing"))
        t.ok(wait_for(lambda: instance.lock_pid("nfua-clock") is None, 6), "nothing armed: the holder quits after Stop")
        # --stop from the command line
        n, pid = ring("Kettle")
        rc, out, _ = run("--stop")
        t.eq((rc, js(out).get("stopped")), (0, ["Kettle"]), "--stop stops what rings")
        t.ok(pid and wait_for(lambda: not alive(pid), 1), "--stop silences the player")
        t.ok(wait_for(lambda: [x for x in notes() if x["m"] == "Close" and n and x["id"] == n["id"]], 3),
             "--stop closes the notification")
        rc, out, _ = run("--stop")
        t.eq(rc, 1, "--stop with nothing ringing: refused")
        run("--timer", "10m", "--label", "Pasta")
        rc, out, _ = run("--stop", "Pasta")
        t.eq((rc, [x["label"] for x in js(run("--list", "--json")[1])["timers"] if x["label"] == "Pasta"]),
             (0, []), "--stop NAME on a running timer removes it")
        run("--focus", "start")
        rc, out, _ = run("--stop", "focus")
        t.eq((rc, status().get("focus", {}).get("state")), (0, "idle"), "--stop focus")
        # an alarm: Stop silences it, a once alarm stays off
        import datetime as dt_
        now = js(run("--list", "--json")[1])["now"]
        at = dt_.datetime.fromtimestamp(now).replace(second=0, microsecond=0) + dt_.timedelta(minutes=2)
        run("--alarm", at.strftime("%H:%M"), "--label", "Wake")
        plays, nb = len(lines("player")), len(notes())
        set_time(at.timestamp() + 1)
        tick()
        na = wait_for(lambda: [x for x in notes()[nb:] if x["m"] == "Notify" and x["summary"] == "Wake"])
        pid = wait_for(lambda: playing_pid(plays))
        t.ok(na and na[0]["actions"][:2] == ["stop", "Stop"], "alarm notification: Stop first", na)
        t.eq([x["label"] for x in status().get("ringing_alarms", [])], ["Wake"],
             "a rung alarm is listed as ringing (the Alarm tab offers Stop / Snooze)")
        if na:
            invoke(na[0]["id"], "stop")
        t.ok(pid and wait_for(lambda: not alive(pid), 1), "alarm Stop silences")
        t.ok(wait_for(lambda: status().get("ringing_alarms") == [], 3), "... and it no longer rings",
             status().get("ringing_alarms"))
        a = [x for x in js(run("--list", "--json")[1])["alarms"] if x["label"] == "Wake"]
        t.ok(a and a[0]["on"] is False, "a once alarm is off after ringing")
        # Snooze from the notification: a snooze timer, the alarm no longer rings
        at2 = at + dt_.timedelta(minutes=3)
        run("--alarm", at2.strftime("%H:%M"), "--label", "Nap")
        nb = len(notes())
        set_time(at2.timestamp() + 1)
        tick()
        nn = wait_for(lambda: [x for x in notes()[nb:] if x["m"] == "Notify" and x["summary"] == "Nap"])
        if nn:
            invoke(nn[0]["id"], "snooze")
        t.ok(wait_for(lambda: [x for x in js(run("--list", "--json")[1])["timers"]
                               if x["label"] == "Nap (snoozed)" and x["state"] == "running"], 3),
             "alarm Snooze from the notification starts a snooze timer")
        t.eq(status().get("ringing_alarms"), [], "... and the alarm no longer rings")
        run("--cancel", "Nap (snoozed)")
        run("--quit")
    finally:
        os.remove(SLOW)


def gate():
    run("--timer", "30m", "--label", "GateBase")          # a running holder for the socket check
    before = len(status().get("timers", []))
    rc, out, _ = run("--timer", "1m", env={"CLAUDE_CODE_TEST": "1"})
    r = js(out)
    t.eq((rc, r.get("done")), (1, False), "--timer refused from a Claude session")
    t.ok("automation session" in (r.get("why") or ""), "the reason names the session")
    rc, out, _ = run("--status", "--json", env={"CLAUDE_CODE_TEST": "1"})
    t.eq(rc, 0, "--status allowed from a Claude session")
    rc, out, _ = run("--list", "--json", env={"CLAUDE_CODE_TEST": "1"})
    t.eq(rc, 0, "--list --json allowed from a Claude session")
    # a raw socket client from a Claude session is refused by the holder itself
    code = ("import sys; sys.path.insert(0, %r); from nfua_clock import wire; from nfua_common import instance;"
            "print(instance.ask(%r, 'CMD {\"op\": \"timer\", \"length\": 60}', timeout=5))" % (HERE, SOCK))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env=dict(os.environ, CLAUDECODE="1"), timeout=20)
    t.ok(r.stdout.startswith("ERR Started from an automation session"), "socket client with CLAUDE* refused", r.stdout)
    for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc2, out2, _ = run("--timer", "1m", env={marker: "1"})
        t.eq((rc2, js(out2).get("done")), (1, False), "--timer refused from %s" % marker)
        rc_set, _, err_set = run("--set", "focus_dnd=on", env={marker: "1"})
        t.eq(rc_set, 1, "--set refused from %s" % marker, err_set)
        t.eq(run("--get", "focus_dnd", env={marker: "1"})[0], 0, "--get allowed from %s" % marker)
        r2 = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env=dict(os.environ, **{marker: "1"}), timeout=20)
        t.ok(r2.stdout.startswith("ERR Started from an automation session"), "socket client with %s refused" % marker, r2.stdout)
        set_code = ("import sys; sys.path.insert(0, %r); from nfua_clock import wire; from nfua_common import instance;"
                    "print(instance.ask(%r, 'SET focus_dnd \"on\"', timeout=5))" % (HERE, SOCK))
        r_set = subprocess.run([sys.executable, "-c", set_code], capture_output=True, text=True,
                               env=dict(os.environ, **{marker: "1"}), timeout=20)
        t.ok(r_set.stdout.startswith("ERR Started from an automation session"),
             "socket SET with %s refused" % marker, r_set.stdout)
        many_code = ("import sys; sys.path.insert(0, %r); from nfua_clock import wire; from nfua_common import instance;"
                     "print(instance.ask(%r, 'SETMANY {\"focus_dnd\": \"on\"}', timeout=5))" % (HERE, SOCK))
        r_many = subprocess.run([sys.executable, "-c", many_code], capture_output=True, text=True,
                                env=dict(os.environ, **{marker: "1"}), timeout=20)
        t.ok(r_many.stdout.startswith("ERR Started from an automation session"),
             "socket SETMANY with %s refused" % marker, r_many.stdout)
    t.eq(len(status().get("timers", [])), before, "nothing was started")
    run("--cancel", "GateBase")
    # direct Holder.handle with invalid / missing pid fails closed (isolated XDG dirs)
    import tempfile
    with tempfile.TemporaryDirectory(dir=W) as tmp:
        h_env = dict(os.environ, XDG_CONFIG_HOME=os.path.join(tmp, "cfg"),
                     XDG_STATE_HOME=os.path.join(tmp, "st"), XDG_RUNTIME_DIR=os.path.join(tmp, "run"))
        os.makedirs(h_env["XDG_RUNTIME_DIR"], mode=0o700)
        h_code = ("import sys; sys.path.insert(0, %r); from nfua_clock import wire; from PyQt6.QtCore import QCoreApplication;"
                  "from nfua_clock.service import Holder; app = QCoreApplication([]); h = Holder();"
                  "print(h.handle('CMD {\"op\": \"timer\", \"length\": 60}', None));"
                  "print(h.handle('CMD {\"op\": \"timer\", \"length\": 60}', 'abc'));"
                  "print(h.handle('CMD {\"op\": \"timer\", \"length\": 60}', 0))" % HERE)
        rh = subprocess.run([sys.executable, "-c", h_code], env=h_env, capture_output=True, text=True, timeout=20)
        t.ok(rh.returncode == 0 and all(ln.startswith("ERR Started from an automation session") for ln in rh.stdout.splitlines())
             and len(rh.stdout.splitlines()) == 3, "Holder.handle(None/'abc'/0) fails closed", rh.stdout + rh.stderr)


def missed():
    set_time(T0 + 5000)
    rc, out, _ = run("--timer", "1m", "--label", "Missed")
    pid = instance.lock_pid("nfua-clock")
    t.ok(pid, "holder running")
    if pid:
        os.kill(pid, signal.SIGTERM)
        t.ok(wait_for(lambda: instance.lock_pid("nfua-clock") is None), "holder ends on SIGTERM (by pid)")
    set_time(T0 + 5200)
    before = len(notes())
    p = subprocess.Popen([sys.executable, RUN, "--resume-saved"])
    n = wait_for(lambda: [x for x in notes()[before:] if x["m"] == "Notify" and x["summary"] == "Missed is done"])
    t.ok(n and "while Clock was not running" in n[0]["body"], "a timer that ended while away is reported", n)
    st = status()
    m = [x for x in st.get("timers", []) if x["label"] == "Missed"]
    t.ok(m and m[0]["missed"] and m[0]["state"] == "done", "marked missed")
    # dismissed from the notification (closed by the user) -> quiet; then nothing keeps the holder
    if n:
        subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path",
                        "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.UserClose",
                        "uint32 %d" % n[0]["id"]], capture_output=True, timeout=5)
    t.ok(wait_for(lambda: p.poll() is not None, 10), "the holder quits when nothing is armed or ringing")
    if p.poll() is None:
        p.kill()
    t.eq(p.returncode, 0, "clean exit")
    pub = published()
    t.eq((pub or {}).get("active", "x"), None, "Start logo file: nothing active after the end")


def gone_within(pid, secs):
    t0 = time.monotonic()
    while alive(pid) and time.monotonic() - t0 < secs:
        time.sleep(0.01)
    return not alive(pid), time.monotonic() - t0


def signals_quick():
    """A unit stop / logout sends SIGTERM to a holder whose loop sleeps in C (no window, one
    timer armed far ahead, nothing else to do): it must end at once, the timer kept. Then the
    same while a timer rings: the sound ends with it, the timer stays rung."""
    set_time(T0 + 9000)
    for sig in (signal.SIGTERM, signal.SIGINT):
        run("--timer", "30m", "--label", "Idle")
        pid = instance.lock_pid("nfua-clock")
        t.ok(pid, "holder running with one timer (%s)" % sig.name)
        if not pid:
            continue
        ends = [x["ends_at"] for x in js(run("--list", "--json")[1])["timers"] if x["label"] == "Idle"]
        time.sleep(3.0)                          # the loop falls asleep: nothing at all to do
        os.kill(pid, sig)                        # our own holder, by pid
        ok, took = gone_within(pid, 10)
        t.ok(ok and took < 2.0, "%s on an idle holder: ends in %.2f s (< 2 s)" % (sig.name, took))
        t.ok(wait_for(lambda: instance.lock_pid("nfua-clock") is None, 2), "... the lock is free")
        after = [x for x in js(run("--list", "--json")[1])["timers"] if x["label"] == "Idle"]
        t.ok(after and after[0]["state"] == "running" and [after[0]["ends_at"]] == ends,
             "the timer is saved as it was", after)
        run("--cancel", "Idle")
        run("--quit")
    open(SLOW, "w").close()
    try:
        n, ppid = ring("Gong")
        pid = instance.lock_pid("nfua-clock")
        t.ok(n and ppid and pid, "a timer rings (stand-in player running)")
        if n and ppid and pid:
            time.sleep(2.0)
            os.kill(pid, signal.SIGTERM)
            ok, took = gone_within(pid, 10)
            t.ok(ok and took < 2.0, "SIGTERM while ringing: ends in %.2f s (< 2 s)" % took)
            t.ok(wait_for(lambda: not alive(ppid), 1), "the sound ends with it (player gone)")
            g = [x for x in js(run("--list", "--json")[1])["timers"] if x["label"] == "Gong"]
            t.ok(g and g[0]["state"] == "done", "the timer is saved as rung", g)
            if alive(ppid):
                os.kill(ppid, signal.SIGKILL)
        run("--cancel", "Gong")
        run("--quit")
    finally:
        os.remove(SLOW)


def voice():
    from nfua_clock import outputs
    argv = outputs.voice_argv()
    t.eq(argv, [os.path.join(BIN, "nfua-voice"), "--listen-once", "--for", "clock"], "voice: one listen of Voice Commands")


for fn in (basics, timers, stopwatch, focus, focus_hold, idle_quit, quit_cmd, stop_action, gate, missed, signals_quick, voice):
    t.section(fn)
pid = instance.lock_pid("nfua-clock")
if pid:
    instance.ask(SOCK, "QUIT", timeout=3)
    wait_for(lambda: instance.lock_pid("nfua-clock") is None, 5)
srv.terminate()
srv.wait(5)
sys.exit(t.finish())
