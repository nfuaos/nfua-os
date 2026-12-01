#!/usr/bin/env python3
"""The safety net on stand-ins only (NFUA_GAMEMODE_TEST_ROOT = this test's pid):

  - apps playing sound / using the microphone (stub pactl) and the clipboard owner (a stand-in
    Qt app that copies text) are never frozen;
  - the reminder after an hour without a game (stub notify-send);
  - the watcher: its loop killed, its supervisor killed or stopped -> Game Mode off, apps thawed;
    an old watcher never ends a newer Game Mode;
  - screen locked, signing out, shutdown, sleep -> off (stand-in logind on a private bus that
    plays the system bus, stand-in Xfce session manager on the harness's private session bus);
    the delay inhibitor is released afterwards.
"""
import json, os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()

t = check.Checks("safety")
W = os.environ.get("W") or os.environ["HOME"]
os.environ["W"] = W
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
os.environ["NFUA_GAMEMODE_NO_SYSTEMD"] = "1"

# stub programs: pactl answers from a file the test writes; notify-send records its arguments
BIN = os.path.join(W, "bin")
os.makedirs(BIN, exist_ok=True)
PACTL = os.path.join(W, "pactl.json")
NOTES = os.path.join(W, "notify.log")
with open(os.path.join(BIN, "pactl"), "w") as f:
    f.write('#!/bin/sh\ncase "$4" in\n sink-inputs) cat "%s.sink" 2>/dev/null || echo "[]";;\n'
            ' source-outputs) cat "%s.source" 2>/dev/null || echo "[]";;\n *) echo "[]";;\nesac\n' % (PACTL, PACTL))
with open(os.path.join(BIN, "notify-send"), "w") as f:
    f.write('#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\n' % NOTES)
for n in ("pactl", "notify-send"):
    os.chmod(os.path.join(BIN, n), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]

import core  # noqa: E402

kids = []


def spawn(argv, **kw):
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kw)
    kids.append(p)
    return p


def state_of(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            s = f.read()
        return s[s.rindex(")") + 2]
    except OSError:
        return "gone"


def wait_for(cond, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def standin(name, extra=""):
    src = os.path.join(W, name + ".py")
    with open(src, "w") as f:
        f.write("from PyQt6.QtWidgets import QApplication, QLabel\nfrom PyQt6.QtCore import QTimer\n"
                "a = QApplication([%r]); w = QLabel(%r); w.setWindowTitle(%r); w.show()\n%s\na.exec()\n"
                % (name, name, name, extra))
    return spawn([sys.executable, src], env=dict(os.environ, QT_QPA_PLATFORM="xcb"))


def write_pactl(sink=(), source=()):
    for suffix, items in ((".sink", sink), (".source", source)):
        with open(PACTL + suffix, "w") as f:
            json.dump(list(items), f)


music = standin("musicapp")
copier = standin("copierapp", "QTimer.singleShot(300, lambda: a.clipboard().setText('copied by the stand-in'))")
plain = standin("plainapp")
game = spawn([sys.executable, "-c", "import time; time.sleep(600)"], env=dict(os.environ, SteamGameId="730"))
write_pactl(sink=[{"index": 1, "corked": False, "properties": {"application.process.id": str(music.pid)}}])

S = dict(core.DEFAULTS, tiers={"plainapp": "freeze", "musicapp": "freeze", "copierapp": "freeze"})


def listed():
    return {a["key"]: a for a in core.plan(S)["apps"]}


def find(app_list, pid):
    return next((a for a in app_list.values() if pid in a["pids"]), None)


def sec_busy():
    ok = wait_for(lambda: all(find(listed(), p.pid) for p in (music, copier, plain)), 20)
    al = listed()
    t.ok(ok, "the three stand-in apps are listed", sorted(al))
    if not ok:
        return
    t.eq(find(al, music.pid)["busy"], "playing sound", "an app with an uncorked output stream is left running")
    t.ok(wait_for(lambda: copier.pid in core.clipboard_pids(), 10), "the clipboard owner is found (X-Resource)",
         core.clipboard_pids())
    al = listed()
    t.eq(find(al, copier.pid)["busy"], "holds the clipboard", "the clipboard owner is left running")
    t.eq(find(al, plain.pid)["busy"], "", "a quiet app may be frozen")
    t.ok(find(al, plain.pid)["key"] in core.plan(S)["freeze"], "...and is set to Freeze")
    t.ok(find(al, music.pid)["key"] not in core.plan(S)["freeze"], "the sound app is not in the freeze list")
    write_pactl(sink=[{"index": 1, "corked": True, "properties": {"application.process.id": str(music.pid)}}])
    t.eq(find(listed(), music.pid)["busy"], "", "a paused (corked) stream does not count")
    write_pactl(source=[{"index": 2, "properties": {"application.process.id": str(music.pid)}}])
    t.eq(find(listed(), music.pid)["busy"], "using the microphone", "a recording / microphone stream counts")
    r = core.on(S)
    t.ok(r.get("on"), "on() works", r)
    time.sleep(0.3)
    t.eq(state_of(plain.pid), "T", "the quiet app is frozen")
    t.ok(state_of(music.pid) != "T", "the app using the microphone runs on")
    t.ok(state_of(copier.pid) != "T", "the clipboard owner runs on")
    t.ok(set(core.status()["kept"].values()) >= {"using the microphone", "holds the clipboard"},
         "status lists what was left running and why", core.status()["kept"])
    core.on(S, freeze_keys=[find(al, copier.pid)["key"]])
    time.sleep(0.2)
    t.ok(state_of(copier.pid) != "T", "even when asked by name, the clipboard owner is not frozen")
    core.off()
    t.ok(state_of(plain.pid) != "T", "off thaws the quiet app")
t.section(sec_busy)


def sec_reminder():
    if os.path.exists(NOTES):
        os.unlink(NOTES)
    core.on(S)
    st = core.read_state()
    now = st["since"]
    t.ok(not core.remind(st, S, now=now + 59 * 60), "no reminder before an hour without a game")
    t.ok(core.remind(st, S, now=now + 61 * 60), "a reminder after an hour without a game")
    text = open(NOTES).read() if os.path.exists(NOTES) else ""
    t.ok("Game Mode is still on" in text and "61 minutes" in text, "the notification says why", text)
    st = core.read_state()
    t.ok(not core.remind(st, S, now=now + 90 * 60), "not again within the next hour")
    t.ok(core.remind(st, S, now=now + 122 * 60), "again an hour later")
    st = dict(core.read_state(), game_last=now + 120 * 60)
    t.ok(not core.remind(st, S, now=now + 125 * 60), "no reminder while a game ran recently")
    t.ok(not core.remind(st, dict(S, remind_after_min=0), now=now + 999 * 60), "reminder off when set to 0")
    core.off()
t.section(sec_reminder)

import run as front  # noqa: E402


def watcher_pids():
    st = core.read_state()
    sup = st.get("watcher")
    kids_of = []
    if sup:
        try:
            with open("/proc/%d/task/%d/children" % (sup, sup)) as f:
                kids_of = [int(x) for x in f.read().split()]
        except OSError:
            pass
    return sup, kids_of


def start():
    write_pactl()
    r = core.on(S)
    front.start_watcher()
    ok = wait_for(lambda: core.watcher_alive() and watcher_pids()[1], 15)
    time.sleep(0.5)                       # the loop subscribes to the buses
    return r.get("on") and ok


def sec_watcher_death():
    t.ok(start(), "Game Mode on with its watcher")
    t.eq(state_of(plain.pid), "T", "the quiet app is frozen")
    sup, loop = watcher_pids()
    os.kill(loop[0], signal.SIGKILL)
    t.ok(wait_for(lambda: not core.read_state().get("on")), "the loop killed: Game Mode turns off")
    t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "...and the app runs again")

    t.ok(start(), "on again")
    sup, loop = watcher_pids()
    os.kill(sup, signal.SIGKILL)
    t.ok(wait_for(lambda: not core.read_state().get("on")), "the supervisor killed: the loop turns Game Mode off")
    t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "...and the app runs again")

    t.ok(start(), "on again")
    sup, loop = watcher_pids()
    os.kill(sup, signal.SIGTERM)
    t.ok(wait_for(lambda: not core.read_state().get("on")), "the watcher stopped: Game Mode turns off")
    t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "...and the app runs again")

    t.ok(start(), "on again")
    old = core.read_state()["watch_token"]
    front.start_watcher()                 # a second watcher for the same Game Mode takes over
    t.ok(wait_for(lambda: core.read_state().get("watch_token") != old and core.watcher_alive()), "a new watcher takes over")
    r = core.off_if_token(old, "test")
    t.ok(core.read_state().get("on"), "an old watcher's token never ends the newer Game Mode", r)
    sup = core.read_state().get("watcher")
    core.off()
    t.ok(state_of(plain.pid) != "T", "off thaws")
    t.ok(wait_for(lambda: state_of(sup) in ("gone", "Z"), 10), "the watcher ends with Game Mode", state_of(sup))
t.section(sec_watcher_death)


# ---- stand-in logind on a private bus playing the system bus, stand-in Xfce session manager
bus_dir = os.path.join(W, "sysbus")
os.makedirs(bus_dir, exist_ok=True)
sock = os.path.join(bus_dir, "bus")
conf = os.path.join(bus_dir, "bus.conf")
with open(conf, "w") as f:
    f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
            '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n<busconfig><type>session</type>'
            '<listen>unix:path=%s</listen><auth>EXTERNAL</auth><policy context="default">'
            '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/>'
            '</policy></busconfig>\n' % sock)
sysd = spawn(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile"])
wait_for(lambda: os.path.exists(sock), 10)
ADDR = "unix:path=" + sock
os.environ["NFUA_GAMEMODE_SYSTEM_BUS"] = ADDR
fake = spawn([sys.executable, os.path.join(HERE, "tests", "fake_buses.py"), ADDR], stdout=subprocess.PIPE, text=True)
ready = fake.stdout.readline().strip() == "READY"
t.ok(ready, "stand-in logind and session manager are up")


def call(bus_args, dest, path, method, *args):
    return subprocess.run(["gdbus", "call"] + bus_args + ["--dest", dest, "--object-path", path,
                          "--method", method] + list(args), capture_output=True, text=True, timeout=10)


SYS = ["--address", ADDR]
SESS = ["--session"]


def inhibitors():
    r = call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1", "io.github.nfuaos.GameModeTest.Inhibitors")
    try:
        return int(r.stdout.strip().strip("(),").split()[-1])
    except (ValueError, IndexError):
        return -1


def sec_events():
    if not ready:
        return
    for name, fire, reason in (
            ("screen locked", lambda: call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1",
                                           "io.github.nfuaos.GameModeTest.Lock", "true"), "the screen was locked"),
            ("signing out", lambda: call(SESS, "org.xfce.SessionManager", "/org/xfce/SessionManager",
                                         "io.github.nfuaos.GameModeTest.SetState", "3"), "signing out"),
            ("shutdown", lambda: call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1",
                                      "io.github.nfuaos.GameModeTest.Prepare", "PrepareForShutdown", "true"),
             "the computer shuts down"),
            ("sleep", lambda: call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1",
                                   "io.github.nfuaos.GameModeTest.Prepare", "PrepareForSleep", "true"),
             "the computer goes to sleep")):
        call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1", "io.github.nfuaos.GameModeTest.Lock", "false")
        call(SESS, "org.xfce.SessionManager", "/org/xfce/SessionManager", "io.github.nfuaos.GameModeTest.SetState", "1")
        t.ok(start(), "%s: Game Mode on with its watcher" % name)
        t.ok(wait_for(lambda: inhibitors() == 1, 10), "%s: the watcher holds a delay inhibitor" % name, inhibitors())
        r = fire()
        t.eq(r.returncode, 0, "%s: event sent" % name, r.stderr[-200:])
        t.ok(wait_for(lambda: not core.read_state().get("on")), "%s: Game Mode turns off" % name)
        t.ok(wait_for(lambda: state_of(plain.pid) != "T"), "%s: the app runs again" % name)
        t.ok(wait_for(lambda: inhibitors() == 0, 10), "%s: the inhibitor is released" % name, inhibitors())
        log = open(core.modes_path()).read().splitlines()[-1]
        t.ok(reason in log, "%s: the journal names the reason" % name, log)
    # lock with the setting off: Game Mode stays on
    call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1", "io.github.nfuaos.GameModeTest.Lock", "false")
    core.write_settings(dict(core.read_settings(), off_on_lock=False))
    t.ok(start(), "on with off_on_lock = false")
    call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1", "io.github.nfuaos.GameModeTest.Lock", "true")
    time.sleep(1.5)
    t.ok(core.read_state().get("on"), "the screen locked, but the user chose to keep Game Mode on")
    core.off()
    core.write_settings(dict(core.read_settings(), off_on_lock=True))
    t.ok(wait_for(lambda: inhibitors() == 0, 10), "the watcher ends with Game Mode and lets the inhibitor go")
t.section(sec_events)

OSD_LOG = os.path.join(W, "osd.log")


def write_osd(supported=True):
    with open(os.path.join(BIN, "nfua-osd"), "w") as f:
        f.write('#!/bin/sh\nif [ "$1" = text ] && [ "$2" = --help ]; then exit %d; fi\n'
                'printf "%%s|" "$@" >> "%s"; echo >> "%s"\n' % (0 if supported else 2, OSD_LOG, OSD_LOG))
    os.chmod(os.path.join(BIN, "nfua-osd"), 0o755)


RUN = [sys.executable, os.path.join(HERE, "run.py")]


def holds():
    r = call(SESS, "io.github.nfuaos.ActionCenter1", "/io/github/nfuaos/ActionCenter1",
             "io.github.nfuaos.GameModeTest.Holds")
    return r.stdout.strip()


def sec_feedback():
    for f in (OSD_LOG, NOTES):
        if os.path.exists(f):
            os.unlink(f)
    write_osd(True)
    core.write_settings(dict(core.read_settings(), **S))
    r = subprocess.run(RUN + ["--toggle"], capture_output=True, text=True, timeout=60)
    t.eq(r.returncode, 0, "Win+G (--toggle) turns it on", r.stderr[-300:])
    log = open(OSD_LOG).read() if os.path.exists(OSD_LOG) else ""
    t.ok(log.startswith("text|Game Mode on|--sub|") and "frozen" in log and "--icon|nfua-gamemode|" in log,
         "the OSD shows Game Mode on, with what it did", log)
    subprocess.run(RUN + ["--toggle"], capture_output=True, text=True, timeout=60)
    log = open(OSD_LOG).read()
    t.ok("text|Game Mode off|" in log, "...and Game Mode off", log)
    write_osd(False)
    subprocess.run(RUN + ["--toggle"], capture_output=True, text=True, timeout=60)
    notes = open(NOTES).read() if os.path.exists(NOTES) else ""
    t.ok("Game Mode on" in notes and "transient" in notes, "an OSD without the text panel: a transient notification", notes)
    subprocess.run(RUN + ["--off"], capture_output=True, text=True, timeout=60)
    core.write_settings(dict(core.read_settings(), osd=False))
    os.unlink(NOTES)
    n0 = open(OSD_LOG).read()
    subprocess.run(RUN + ["--toggle"], capture_output=True, text=True, timeout=60)
    subprocess.run(RUN + ["--toggle"], capture_output=True, text=True, timeout=60)
    t.ok(open(OSD_LOG).read() == n0 and not os.path.exists(NOTES), "option off: nothing is shown")
    core.write_settings(dict(core.read_settings(), osd=True))
t.section(sec_feedback)


def sec_focus_assist():
    if not ready:
        return
    call(SYS, "org.freedesktop.login1", "/org/freedesktop/login1", "io.github.nfuaos.GameModeTest.Lock", "false")
    t.ok(start(), "on with its watcher")
    t.ok(wait_for(lambda: "Game Mode" in holds(), 10), "the watcher holds focus assist through the Notification Center", holds())
    core.off()
    t.ok(wait_for(lambda: "Game Mode" not in holds(), 10), "off: the hold is released", holds())
    t.ok(start(), "on again")
    t.ok(wait_for(lambda: "Game Mode" in holds(), 10), "held again")
    sup, loop = watcher_pids()
    os.kill(loop[0], signal.SIGKILL)
    t.ok(wait_for(lambda: "Game Mode" not in holds(), 10), "the watcher killed: the hold goes with its connection", holds())
    t.ok(wait_for(lambda: not core.read_state().get("on")), "...and Game Mode is off")
    core.write_settings(dict(core.read_settings(), focus_assist=False))
    t.ok(start(), "on with the option off")
    time.sleep(1.0)
    t.ok("Game Mode" not in holds(), "option off: no hold", holds())
    core.off()
    core.write_settings(dict(core.read_settings(), focus_assist=True))
t.section(sec_focus_assist)

core.off()
for p in kids:
    try:
        p.send_signal(signal.SIGCONT)
        p.kill()
    except OSError:
        pass
sys.exit(t.finish())
