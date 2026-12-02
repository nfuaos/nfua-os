#!/usr/bin/python3
"""nfua-cad on a hidden screen: the resident daemon, real XTest keys and clicks, stand-in
commands for every action, stand-in games that grab / hang / answer. Run through tests/all.sh."""
import json
import os
import signal
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from nfua_cad import lib  # noqa: E402,F401  (finds nfua_common)
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from nfua_common import testing                       # noqa: E402
from nfua_common.testing import hidden, keys, mouse   # noqa: E402
from nfua_common.testing.check import Checks          # noqa: E402

testing.require_harness()
D = os.environ.get("DISPLAY", "")
assert D.startswith(":") and int(D[1:].split(".")[0]) >= 100, "hidden screens :100+ only"
W = os.environ["W"]
SHOTS = os.environ.get("NFUA_CAD_SHOTS") or os.path.join(HERE, "shots")
LOOK = os.environ.get("NFUA_SHELL_THEME", "dark") or "dark"
ONLY = set(filter(None, os.environ.get("NFUA_CAD_ONLY", "").split(",")))
GAME = os.path.join(HERE, "build", "fakegame")
STAND = os.path.join(W, "standins")
CALLS = os.path.join(W, "standin-calls")
ACTLOG = os.path.join(W, "actions.jsonl")
t = Checks("nfua-cad gui (%s)" % LOOK)
procs_ = []

# ---------------------------------------------------------------- stand-ins for every command
os.makedirs(STAND, exist_ok=True)
for name in ("loginctl", "dm-tool", "xfce4-session-logout", "nfua-accounts", "nfua-taskmgr", "shutdown-countdown",
             "nfua-taskbar", "nfua-shell", "xfwm4", "display-fix"):
    with open(os.path.join(STAND, name), "w") as f:
        f.write('#!/bin/bash\necho "%s $*" >> %s\n'
                'v=$(cat %s/standin-%s.mode 2>/dev/null)\n'
                'case "$v" in hang) sleep 30;; fail) exit 3;; esac\nexit 0\n' % (name, CALLS, W, name))
    os.chmod(os.path.join(STAND, name), 0o755)
FAKE = os.path.join(W, "fakebin")
os.makedirs(FAKE, exist_ok=True)
for link, target in (("reaper", "/bin/bash"), ("wineserver", os.path.realpath(sys.executable)), ("xfsettingsd", GAME),
                     ("xsecurelock", GAME), ("game.exe", GAME), ("standinguard", os.path.realpath(sys.executable)),
                     ("standinwin", GAME), ("GTAIV.exe", os.path.realpath(sys.executable)),
                     ("headless.exe", os.path.realpath(sys.executable)),
                     ("services.exe", os.path.realpath(sys.executable))):
    p = os.path.join(FAKE, link)
    if not os.path.lexists(p):
        os.symlink(target, p)

# a stand-in shell-wide protected list: the library's names + two added for the test
from nfua_common import protected as shared            # noqa: E402
PROT = os.path.join(W, "protected.txt")
with open(PROT, "w") as f:
    f.write(open(shared.FILE).read() + "\nstandinguard   # test: added\nstandinwin     # test: added\n")
ENV = dict(os.environ, NFUA_CAD_TEST="1", NFUA_CAD_STANDINS=STAND, NFUA_CAD_ACTION_LOG=ACTLOG,
           NFUA_CAD_PROTECTED_FILE=PROT, PATH=STAND + ":" + os.environ["PATH"])
os.environ.update(NFUA_CAD_TEST="1")

sys.path.insert(0, HERE)
from nfua_cad import wire, model as modelmod, cadx   # noqa: E402
from nfua_common import instance                      # noqa: E402


def mode_file(name, mode):
    p = os.path.join(W, "standin-%s.mode" % name)
    if mode:
        open(p, "w").write(mode)
    elif os.path.exists(p):
        os.remove(p)


def calls():
    try:
        return [c.strip() for c in open(CALLS).read().splitlines()]
    except OSError:
        return []


def ask(line, timeout=3.0):
    return instance.ask(wire.SOCK, line, timeout=timeout)


def status():
    r = ask("STATUS")
    try:
        return json.loads(r)
    except (TypeError, ValueError):
        return {}


def wait(cond, sec=3.0, step=0.03):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    try:
        return bool(cond())
    except Exception:
        return False


def st_is(**kw):
    def c():
        s = status()
        return all(s.get(k) == v for k, v in kw.items())
    return c


def shot(name):
    if ONLY and "shots" not in ONLY:
        return
    time.sleep(0.15)
    hidden.shot(os.path.join(SHOTS, "%s-%s.png" % (name, LOOK)))


def tap(name):
    keys.down(name)
    keys.up(name)
    time.sleep(0.04)


def game(*args, env=None, exe=GAME):
    p = subprocess.Popen([exe, *args], stdout=subprocess.PIPE, text=True, env=env)
    procs_.append(p)
    line = p.stdout.readline().split()
    assert line and line[0] == "READY", line
    return p, int(line[1], 16)


def kill(p):
    if p.poll() is None:
        p.kill()
        p.wait(5)


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


def center_of(win):
    g = cadx.X().geometry(win)
    return g["x"] + g["w"] // 2, g["y"] + g["h"] // 2


def model_for(s):
    m = modelmod.Model(3840, 2160, s.get("scale", 2.0), tuple(s.get("monitor") or (0, 0, 3840, 2160)))
    return m


def click_item(iid, setup=None):
    s = status()
    m = model_for(s)
    if setup:
        setup(m)
    for it in m.layout():
        if it.id == iid:
            x, y, w, h = it.rect
            mouse.click(x + w // 2, y + h // 2)
            return True
    return False


def show(src="test"):
    r = ask("SHOW " + src)
    wait(st_is(visible=True), 2)
    return r


def hide():
    ask("HIDE")
    wait(st_is(visible=False), 2)


def section(name):
    return not ONLY or name in ONLY


# ---------------------------------------------------------------- the daemon
daemon = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=ENV,
                          stdout=open(os.path.join(W, "daemon.log"), "w"), stderr=subprocess.STDOUT)
try:
    t.ok(wait(lambda: status().get("running"), 10), "resident started and answers STATUS")
    s0 = status()
    SW, SH = (s0.get("monitor") or [0, 0, 3840, 2160])[2:]      # the test windows fit any screen (--profile small)

    def sx(v):
        return int(v * SW / 3840)

    def sy(v):
        return int(v * SH / 2160)
    t.ok(s0.get("xi2") and s0.get("xres"), "XInput 2 and X-Resource available")
    t.eq(s0.get("visible"), False, "pre-built window is not shown at start")
    t.eq(s0.get("look"), LOOK, "look follows the shell theme")

    # ---- timing + protocol
    if section("show"):
        times = []
        for i in range(10):
            t0 = time.monotonic()
            r = ask("SHOW keys mono=%d wait=300" % (time.monotonic() * 1000))
            times.append((time.monotonic() - t0) * 1000)
            if i == 0:
                t.ok(r and r.startswith("OK shown"), "SHOW answers OK shown <ms> <mode> after the paint", r)
            if i == 1:
                r2 = ask("SHOW xfconf")
                t.ok(r2 and r2.startswith("OK already"), "a second SHOW while shown: OK already (idempotent)", r2)
            hide()
        st = status()
        inner = st.get("show_ms", [])
        med = statistics.median(inner) if inner else 999
        print("INFO SHOW -> painted + on top, inside nfua-cad: median %.1f ms, max %.1f ms; client round trip "
              "median %.1f ms, max %.1f ms; end to end (sender's clock) %s"
              % (med, max(inner or [0]), statistics.median(times), max(times), st.get("end_to_end_ms", [])[-5:]))
        t.ok(med <= 50, "SHOW to visible median %.1f ms (target <= 50)" % med)
        t.ok(statistics.median(times) <= 80, "client round trip median %.1f ms" % statistics.median(times))
        r = ask("SHOW keys mono=%d wait=300" % (time.monotonic() * 1000 - 500))
        t.eq(r, "LATE", "a SHOW whose sender gave up already is not shown (LATE)")
        t.eq(status().get("visible"), False, "late SHOW left the page hidden")
        t.eq(ask("PING"), "OK %d" % daemon.pid, "PING answers OK <pid>")

    # ---- keys in grab mode + session actions
    if section("session"):
        show()
        t.ok(wait(st_is(mode="grab"), 2), "no other grab: grab mode", status().get("mode"))
        shot("main")
        tap("Down")
        t.ok(wait(lambda: status().get("focus") == "lock"), "first Down shows the focus frame on Lock")
        tap("Down")
        t.ok(wait(lambda: status().get("focus") == "switch"), "Down moves to Switch user")
        tap("Return")
        t.ok(wait(lambda: "dm-tool switch-to-greeter" in calls()), "Enter on Switch user runs dm-tool switch-to-greeter (stand-in)")
        t.ok(wait(st_is(visible=False)), "page hides before the action")
        for letter, call in (("l", "loginctl lock-session"), ("p", "nfua-accounts --dialog password"),
                             ("t", "nfua-taskmgr --show")):
            show()
            tap(letter)
            t.ok(wait(lambda: call in calls()), "%s runs %s (stand-in)" % (letter.upper(), call))
        show()
        click_item("lock")
        t.ok(wait(lambda: calls().count("loginctl lock-session") == 2), "a click on Lock runs it")
        # sign out: waits for the answer
        show()
        mode_file("xfce4-session-logout", "hang")
        tap("o")
        t.ok(wait(lambda: status().get("status_line") == "Signing out…", 1), "Sign out shows Signing out…")
        t.ok(wait(lambda: "didn't answer" in status().get("status_line", ""), 5),
             "no answer in 3 s: the page says so (nothing forced)")
        t.eq(status().get("visible"), True, "page stays up after a sign-out that didn't answer")
        shot("signout-no-answer")
        mode_file("xfce4-session-logout", None)
        tap("o")
        t.ok(wait(st_is(visible=False), 4), "Sign out that answers: page hides")
        t.ok(calls().count("xfce4-session-logout --logout") == 2, "xfce4-session-logout --logout called (stand-in)")
        # Esc and Cancel
        show()
        tap("Escape")
        t.ok(wait(st_is(visible=False)), "Esc hides the page (Cancel)")
        show()
        click_item("cancel")
        t.ok(wait(st_is(visible=False)), "click on Cancel hides the page")

    # ---- power menu
    if section("power"):
        show()
        tap("u")
        t.ok(wait(lambda: status().get("focus") == "power:shutdown"), "U opens the power menu, Shut down focused")
        shot("power-menu")
        tap("Return")
        t.ok(wait(lambda: "shutdown-countdown" in calls()),
             "Shut down runs the taskbar's shutdown command (stand-in shutdown-countdown)")
        show()
        click_item("power")
        t.ok(wait(lambda: status().get("focus") == "power:shutdown"), "click on the power icon opens the menu")
        mode_file("nfua-taskbar", "fail")
        click_item("power:dialog", setup=lambda m: setattr(m, "power_open", True))
        t.ok(wait(lambda: "nfua-taskbar --shutdown-dialog" in calls()), "Shut down or sign out… asks the taskbar's box")
        t.ok(wait(lambda: "didn't answer" in status().get("status_line", ""), 4),
             "taskbar box failed: the page comes back with its own power menu")
        mode_file("nfua-taskbar", None)
        tap("Escape")
        tap("Escape")
        wait(st_is(visible=False))

    # ---- troubleshoot
    if section("troubleshoot"):
        show()
        tap("r")
        t.ok(wait(st_is(page="troubleshoot")), "R opens Troubleshoot")
        shot("troubleshoot")
        for letter, call in (("b", "nfua-shell --restart taskbar"), ("d", "nfua-shell --restart desktop"),
                             ("x", "nfua-shell --restart explorer"), ("w", "xfwm4 --replace"), ("y", "display-fix")):
            tap(letter)
            t.ok(wait(lambda: call in calls(), 4), "%s runs %s (stand-in)" % (letter.upper(), call))
        t.ok(wait(lambda: status().get("status_line", "").endswith("done.")), "status line reports the result",
             status().get("status_line"))
        t.eq(status().get("visible"), True, "page stays up during restarts")
        shot("troubleshoot-status")
        tap("Escape")
        t.ok(wait(st_is(page="main")), "Esc goes back to the main page")
        log = [json.loads(l) for l in open(ACTLOG)] if os.path.exists(ACTLOG) else []
        t.ok(any(e.get("action") == "ts:wm" and e.get("result") == "unit" for e in log),
             "xfwm4 --replace goes through a transient user unit (test mode: recorded, started detached)")
        hide()

    # ---- raw mode: a full-screen game holds keyboard + pointer and hangs
    if section("raw"):
        g, gwin = game("--grab", "both", "--hang", "--title", "Hung Game", "--class", "HungGame")
        time.sleep(0.3)
        show()
        t.ok(wait(st_is(mode="raw"), 2), "grabs refused: raw mode after settling", status().get("mode"))
        t.ok(wait(lambda: status().get("checking_windows", 0) >= 1, 2), "first missed ping: the game is only 'checking'")
        s = status()
        t.ok(not any(r["kind"] == "hung" for r in s.get("rows", [])), "not listed as Not responding before 5 s",
             s.get("rows"))
        t.eq((s.get("focus"), s.get("focus_visible")), ("lock", False),
             "no confirmed culprit yet: focus on Lock, not drawn (no default-looking button)")
        t0 = time.monotonic()
        t.ok(wait(lambda: any(r["win"] == gwin and r["kind"] == "hung" for r in status().get("rows", [])), 8),
             "after ~5 s without an answer the game is listed as Not responding")
        el = time.monotonic() - t0
        s = status()
        t.ok(4.0 <= el + 1.0 and s["rows"][0].get("age", 0) >= 5, "the row states its age (%s s)" % s["rows"][0].get("age"))
        t.ok(s.get("rows") and s["rows"][0]["win"] == gwin and s["rows"][0]["culprit"], "the game is the culprit (first row)")
        t.eq(s.get("focus"), "force:0", "culprit's Force kill has the focus (one key ends it)")
        t.ok(s["rows"][0]["pid"] == g.pid, "row pid from XRes = the game's pid")
        shot("raw-not-responding")
        tap("Down")
        t.ok(wait(lambda: status().get("focus") != "force:0"), "raw keys move the focus while the game holds the keyboard")
        f1 = status().get("focus")
        tap("Up")
        t.ok(wait(lambda: status().get("focus") == "force:0"), "and back", (f1, status().get("focus"), status().get("keylog")))
        tap("f")
        t.ok(wait(lambda: not alive(g.pid), 3), "F force-kills the game (SIGKILL + XKillClient)")
        g.wait(3)
        t.ok(wait(lambda: status().get("grab_keyboard") and status().get("grab_mouse"), 2),
             "the grab is ours at once afterwards")
        t.ok(wait(st_is(mode="grab"), 2), "page leaves raw mode")
        t.ok(wait(lambda: not status().get("rows"), 2), "the row is gone")
        t.ok(not any(r.get("protection") == "critical" for r in s.get("rows", [])),
             "no guessed rows for protected owners (the window manager's own popups)", s.get("rows"))
        hide()
        # raw click on Cancel while a game holds the pointer
        g2, g2win = game("--grab", "both", "--hang", "--title", "Hung Again")
        time.sleep(0.2)
        show()
        wait(st_is(mode="raw"), 2)
        click_item("cancel")
        t.ok(wait(st_is(visible=False)), "raw click on Cancel works during the game's pointer grab")
        out = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json"], env=ENV,
                             capture_output=True, text=True, timeout=20).stdout
        data = json.loads(out)
        me = [w for w in data["windows"] if w["window"] == g2win]
        t.ok(me and me[0]["hung"] and me[0]["pid"] == g2.pid and me[0]["pid_from_xres"],
             "--list --json: the hung game, its pid from XRes", me)
        kill(g2)
        # End task on a game that answers (raw mode, not hung)
        g3, g3win = game("--grab", "both", "--answer", "--title", "Busy Game", "--class", "BusyGame")
        time.sleep(0.3)
        show()
        t.ok(wait(st_is(mode="raw"), 2), "answering game holding the grabs: raw mode")
        t.ok(wait(lambda: any(r["win"] == g3win for r in status().get("rows", [])), 2),
             "it is offered (last active / full screen)", status().get("rows"))
        t.eq((status().get("focus"), status().get("focus_visible")), ("lock", False),
             "an answering program is offered but never preselected")
        shot("raw-warning")
        tap("e")
        t.ok(wait(lambda: g3.poll() is not None, 4), "E = End task: the close request ends it (WM_DELETE_WINDOW)")
        t.ok(wait(st_is(mode="grab"), 2), "grab is ours after End task")
        hide()

    # ---- keep on top
    if section("top"):
        show()
        r0 = status().get("raised", 0)
        pop, popwin = game("--override", "--grab", "none", "--answer", "--size", "600x400+200+200")
        t.ok(wait(lambda: status().get("raised", 0) > r0, 1.5), "a popup mapped over the page is put under it again")
        x = cadx.X()
        t.eq(x.top(), status().get("window"), "the page is the topmost window")
        kill(pop)
        hide()

    # ---- passive chord grab (xfsettingsd's shortcut) settles into grab mode
    if section("chord"):
        ps, pswin = game("--passive-cad", "--size", "200x200+0+0")
        time.sleep(0.2)
        raw0 = status().get("raw_shows", 0)
        keys.down("ctrl")
        keys.down("alt")
        keys.down("Delete")
        time.sleep(0.05)
        r = ask("SHOW keys")
        s = status()
        t.ok(r and r.startswith("OK shown") and s.get("mode") == "settling",
             "SHOW during the chord (passive grab active): page up, mode settling", (r, s.get("mode")))
        time.sleep(0.3)
        t.eq(status().get("mode"), "settling", "still settling while the keys are held (no raw warning)")
        keys.up("Delete")
        keys.up("alt")
        keys.up("ctrl")
        t.ok(wait(st_is(mode="grab"), 1.0), "keys released: our grab succeeds, grab mode")
        t.eq(status().get("raw_shows", 0), raw0, "never showed the raw warning")
        hide()
        kill(ps)

    # ---- Proton / Wine game group
    if section("game"):
        prefix = os.path.join(W, "pfx")
        script = ('WINEPREFIX=%s %s/game.exe --grab both --hang --title "Proton Game" --class steam_app_1 & '
                  'WINEPREFIX=%s %s/wineserver -c "import time; time.sleep(300)" & '
                  'WINEPREFIX=%s %s/wineserver -c "import time; time.sleep(301)" & '
                  'WINEPREFIX=%s setsid %s/standinguard -c "import time; time.sleep(302)" & wait'
                  % (prefix, FAKE, prefix, FAKE, prefix, FAKE, prefix, FAKE))
        reaper = subprocess.Popen([os.path.join(FAKE, "reaper"), "-c", script, "SteamLaunch", "AppId=1"],
                                  stdout=subprocess.PIPE, text=True, start_new_session=True)
        procs_.append(reaper)
        line = reaper.stdout.readline().split()
        pgwin = int(line[1], 16)
        pgpid = int(line[4].split("=")[1])
        time.sleep(0.3)
        show()
        t.ok(wait(lambda: any(r["win"] == pgwin for r in status().get("rows", [])), 3), "the Proton game is listed")
        tap("g")
        t.ok(wait(st_is(page="confirm"), 2), "G = Kill game asks first, listing what ends",
             {k: status().get(k) for k in ("page", "mode", "focus", "status_line", "rows", "keylog", "cands")})
        shot("kill-game-confirm")
        def has_prefix(p):
            try:
                return ("WINEPREFIX=%s" % prefix).encode() in open("/proc/%s/environ" % p, "rb").read()
            except OSError:
                return False
        group = [int(p) for p in os.listdir("/proc") if p.isdigit() and has_prefix(p)]
        t.ok(len(group) >= 3, "fake group: game.exe + 2 wineserver with the prefix", group)
        guard = [p for p in group if open("/proc/%d/comm" % p).read().strip() == "standinguard"]
        t.ok(len(guard) == 1, "a protected process (added to the stand-in list) shares the prefix", group)
        t.ok(any("Not ended (protected): standinguard" in l for l in status().get("confirm_lines", [])),
             "the confirm page lists it as not ended", status().get("confirm_lines"))
        t.ok(any("The game launcher itself keeps running." == l for l in status().get("confirm_lines", []))
             and not any("Steam" in l for l in status().get("confirm_lines", [])),
             "the confirm page names no launcher brand", status().get("confirm_lines"))
        tap("Return")
        rest = [p for p in group if p not in guard]
        t.ok(wait(lambda: not any(alive(p) for p in rest + [pgpid, reaper.pid]), 4),
             "Enter: the group ends (reaper, game.exe, wineservers)")
        t.ok(guard and alive(guard[0]), "the protected member is still running")
        if guard:
            os.kill(guard[0], signal.SIGKILL)
        t.ok(wait(st_is(mode="grab"), 2), "grab is ours again")
        hide()

        # R25: withdrawn / windowless Steam reaper AppId=4850 + child .exe + wineserver (NO X11 window)
        hpfx = os.path.join(W, "hidden-pfx")
        hscript = (
            'WINEPREFIX=%s STEAM_GAME=4850 %s/headless.exe -c '
            '"import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); '
            'print(\'READY\', flush=True); time.sleep(300)" & '
            'WINEPREFIX=%s %s/wineserver -c "import time; time.sleep(300)" & wait'
            % (hpfx, FAKE, hpfx, FAKE)
        )
        hreaper = subprocess.Popen([os.path.join(FAKE, "reaper"), "-c", hscript, "AppId=4850"],
                                   stdout=subprocess.PIPE, text=True, start_new_session=True)
        procs_.append(hreaper)
        t.eq(hreaper.stdout.readline().strip(), "READY", "R25: headless game child started")
        def has_hpfx(p):
            try:
                return ("WINEPREFIX=%s" % hpfx).encode() in open("/proc/%s/environ" % p, "rb").read()
            except OSError:
                return False
        t.ok(wait(lambda: len([int(p) for p in os.listdir("/proc") if p.isdigit() and has_hpfx(p)]) >= 2, 3),
             "R25: headless game + wineserver running in prefix")
        hgroup = [int(p) for p in os.listdir("/proc") if p.isdigit() and has_hpfx(p)]
        # Verify --list --json catches the windowless game in hidden_games
        hout = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json"], env=ENV,
                              capture_output=True, text=True, timeout=20).stdout
        hdata = json.loads(hout)
        hfound = [g for g in hdata.get("hidden_games", []) if g.get("appid") == "4850"]
        t.ok(hfound and hfound[0].get("window_hidden") and hfound[0].get("label") == "Window hidden"
             and hreaper.pid in hfound[0].get("game_group", []),
             "R25 --list --json: catches withdrawn/windowless reaper AppId=4850 in hidden_games", hfound)
        show()
        t.ok(wait(lambda: any(r.get("kind") == "hidden_game" and r.get("appid") == "4850"
                              for r in status().get("rows", [])), 3),
             "R25 page: lists withdrawn game (kind=hidden_game, AppId=4850)", status().get("rows"))
        hrow = next(r for r in status().get("rows", []) if r.get("appid") == "4850")
        t.ok(hrow.get("window_hidden") and "4850" in hrow.get("title", "") and hreaper.pid in hrow.get("group", []),
             "R25 row: carries title with AppId, window_hidden=True, and full reaper group", hrow)
        tap("g")
        t.ok(wait(st_is(page="confirm"), 2), "R25: G opens Kill game confirmation for withdrawn game")
        t.ok(any("Window hidden" in l for l in status().get("confirm_lines", [])),
             "R25 confirm: explains game window is hidden", status().get("confirm_lines"))
        tap("Return")
        t.ok(wait(lambda: not any(alive(p) for p in hgroup + [hreaper.pid]), 4),
             "R25 Kill game: terminates reaper + SIGTERM-ignoring headless.exe + wineserver cleanly")
        t.ok(wait(lambda: not any(r.get("appid") == "4850" for r in status().get("rows", [])), 3),
             "R25: withdrawn game row disappears after Kill game")
        hide()

    # ---- a hung Wine game started from a script (GTA IV under Proton, 2026-11-20): the window's
    # X client is a loader, its _NET_WM_PID names the child Wine program; it never answers
    if section("wine"):
        wpfx = os.path.join(W, "wine-pfx")
        opfx = os.path.join(W, "other-pfx")
        wenv = dict(os.environ, WINEPREFIX=wpfx)
        helpers = [subprocess.Popen(["bash", "-c", 'exec -a "C:\\windows\\system32\\services.exe" %s/services.exe -c "import time; time.sleep(600)"' % FAKE],
                                    env=wenv),
                   subprocess.Popen([os.path.join(FAKE, "wineserver"), "-c", "import time; time.sleep(600)"], env=wenv)]
        other = subprocess.Popen([os.path.join(FAKE, "wineserver"), "-c", "import time; time.sleep(600)"],
                                 env=dict(os.environ, WINEPREFIX=opfx))
        procs_.extend(helpers + [other])
        wg = subprocess.Popen([GAME, "--grab", "none", "--hang", "--child", os.path.join(FAKE, "GTAIV.exe"),
                               "--size", "%dx%d+100+100" % (min(1600, SW - 200), min(900, SH - 200)), "--title", "GTAIV", "--class", "gtaiv.exe"],
                              stdout=subprocess.PIPE, text=True, env=wenv)
        procs_.append(wg)
        line = wg.stdout.readline().split()
        wwin, wchild = int(line[1], 16), int(line[5].split("=")[1])
        time.sleep(0.3)
        t0 = time.monotonic()
        show()
        t.ok(wait(st_is(mode="grab"), 2), "Wine game without grabs: grab mode")
        mine = lambda: [r for r in status().get("rows", []) if r["win"] == wwin]   # noqa: E731
        t.ok(wait(lambda: bool(mine()), 2.5), "the not-answering Wine window gets a row at once (no endless Waiting…)",
             {k: status().get(k) for k in ("rows", "cands", "checking_windows")})
        r0 = (mine() or [{}])[0]
        t.eq((r0.get("pid"), r0.get("app")), (wchild, "GTAIV.exe"),
             "the row names the Wine program (the child _NET_WM_PID names, not the loader)", r0)
        t.ok(wait(lambda: (mine() or [{}])[0].get("kind") == "hung", 7.5),
             "Not responding within the limit (%.1f s)" % (time.monotonic() - t0), mine())
        shot("wine-not-responding")
        tap("1")
        tap("e")
        t.ok(wait(lambda: not alive(wchild) and wg.poll() is not None, 6),
             "E = End task: the program (SIGTERM ignored) is killed after a short grace, and its loader",
             (alive(wchild), wg.poll(), status().get("last_kill"), status().get("rows")))
        t.ok(wait(lambda: all(h.poll() is not None for h in helpers), 3),
             "its prefix's Wine helpers (services.exe, wineserver) end with it", [h.poll() for h in helpers])
        t.eq(other.poll(), None, "another prefix's wineserver is left alone")
        t.ok(wait(lambda: not mine(), 2), "the row is gone")
        hide()
        if alive(wchild):
            os.kill(wchild, signal.SIGKILL)
        # a game that answers only every third ping: offered at once, Not responding soon, Force kill works
        rg = subprocess.Popen([GAME, "--grab", "none", "--answer-every", "3", "--size", "800x600+200+200",
                               "--title", "Rare Answers", "--class", "rare.exe"], stdout=subprocess.PIPE, text=True)
        procs_.append(rg)
        rwin = int(rg.stdout.readline().split()[1], 16)
        time.sleep(0.3)
        t0 = time.monotonic()
        show()
        rare = lambda: [r for r in status().get("rows", []) if r["win"] == rwin]   # noqa: E731
        t.ok(wait(lambda: (rare() or [{}])[0].get("kind") == "hung", 9),
             "a window answering 1 ping in 3 becomes Not responding (%.1f s), never stuck on 'Waiting'"
             % (time.monotonic() - t0), {k: status().get(k) for k in ("rows", "cands")})
        tap("1")
        tap("f")
        t.ok(wait(lambda: rg.poll() is not None, 4), "F = Force kill ends it")
        hide()
        other.kill()

    # ---- every program window is listed (2026-11-20, user: "ctrl alt del must catch those windows"):
    # many answering windows + a hung override-redirect full-screen game; the list scrolls
    if section("many"):
        apps = [game("--grab", "none", "--answer", "--size", "300x200+%d+%d" % (sx(100 + 320 * i), sy(1500)),
                     "--title", "App %d" % (i + 1), "--class", "app%d" % (i + 1)) for i in range(7)]
        og, ogwin = game("--override", "--grab", "none", "--hang", "--size", "%dx%d+0+0" % (sx(3200), sy(1900)), "--title", "Override Game")
        time.sleep(0.4)
        show()
        want = {w for _p, w in apps} | {ogwin}
        t.ok(wait(lambda: want <= {r["win"] for r in status().get("rows", [])}, 3),
             "all 7 answering windows and the override-redirect game have rows",
             [(r["win"], r["kind"]) for r in status().get("rows", [])])
        s = status()
        kinds = {r["win"]: r["kind"] for r in s.get("rows", [])}
        t.ok(all(kinds.get(w) == "window" for _p, w in apps), "answering programs: listed as running", kinds)
        t.ok(kinds.get(ogwin) in ("fullscreen", "window"), "the override-redirect game is listed", kinds.get(ogwin))
        t.eq(s.get("top"), 0, "the list starts at the top")
        m = model_for(s)
        m.rows = s.get("rows", [])
        pr = m.panel_rect()
        lay = {it.id: it.rect for it in m.layout()}
        t.ok(pr[1] + pr[3] < lay["lock"][1] and lay["taskmgr"][1] + lay["taskmgr"][3] < lay["cancel"][1],
             "this screen (%dx%d): list, links and Cancel do not overlap" % (SW, SH), (pr, lay["taskmgr"], lay["cancel"]))
        mouse.scroll(-2, pr[0] + pr[2] // 3, pr[1] + pr[3] // 2)
        t.ok(wait(lambda: status().get("top", 0) >= 2, 2), "the wheel scrolls the list", status().get("top"))
        mouse.scroll(5)
        t.ok(wait(lambda: status().get("top") == 0, 2), "and back up")
        shot("many-programs")
        idx = [r["win"] for r in status().get("rows", [])].index(ogwin)
        tap("1")
        for _ in range(2 * len(status().get("rows", [])) + 2):
            if status().get("focus") == "force:%d" % idx:
                break
            tap("Tab")
        t.eq(status().get("focus"), "force:%d" % idx, "Tab walks down the list to the game's Force kill (scrolling)",
             (status().get("top"), status().get("focus")))
        t.ok(idx in range(status().get("top", 0), status().get("top", 0) + 5), "its row is on screen")
        tap("Return")
        t.ok(wait(lambda: og.poll() is not None, 4), "Enter = Force kill ends the override-redirect game")
        t.ok(all(p_.poll() is None for p_, _w in apps), "the other programs keep running")
        # End task on an answering program: the graceful close request
        time.sleep(1.2)                                # a new round after the kill
        s = status()
        first = s.get("rows", [{}])[s.get("top", 0)].get("win")      # 1 = the first row on screen
        hit = [p_ for p_, w in apps if w == first]
        tap("1")
        tap("e")
        t.ok(hit and wait(lambda: hit[0].poll() is not None, 4), "E = End task closes an answering program (WM_DELETE_WINDOW)",
             (first, status().get("focus"), status().get("page"), status().get("keylog")[-4:], status().get("status_line")))
        hide()
        for p_, _w in apps:
            kill(p_)

    # ---- pick mode, session part, protected process
    if section("pick"):
        xs, xswin = game("--grab", "none", "--answer", "--size", "500x400+300+300", "--title", "Settings daemon",
                         exe=os.path.join(FAKE, "xfsettingsd"))
        time.sleep(0.3)
        show()
        tap("k")
        t.ok(wait(st_is(picking=True), 2), "K starts pick mode (page hidden, banner)")
        shot("pick-banner")
        mouse.click(*center_of(xswin))
        t.ok(wait(st_is(page="confirm"), 2), "a click picks the window under the pointer")
        sl = status()
        t.ok(wait(lambda: status().get("focus") == "confirm:force"), "confirm page, Force kill preselected", sl.get("focus"))
        shot("pick-confirm-session")
        click_item("confirm:end", setup=lambda m: setattr(m, "page", "confirm") or
                   setattr(m, "confirm", {"group": False}))
        t.ok(wait(lambda: xs.poll() is not None, 4), "End task on the picked session part closes it")
        tap("k")
        t.ok(wait(st_is(picking=True), 2), "pick again")
        tap("Escape")
        t.ok(wait(st_is(picking=False, page="main"), 2), "Esc cancels pick mode, page back")
        # protected
        pr, prwin = game("--grab", "none", "--answer", "--size", "500x400+300+300", "--title", "Lock screen",
                         exe=os.path.join(FAKE, "xsecurelock"))
        time.sleep(0.3)
        tap("k")
        wait(st_is(picking=True), 2)
        mouse.click(*center_of(prwin))
        t.ok(wait(lambda: "xsecurelock is part of the system" in status().get("status_line", ""), 2),
             "a protected process (xsecurelock) is never offered", status().get("status_line"))
        t.ok(pr.poll() is None, "it is still running")
        shot("protected")
        kill(pr)
        # a name added to the stand-in shell-wide list: never offered, also as the hung active window
        sw, swwin = game("--grab", "both", "--hang", "--title", "Guarded", exe=os.path.join(FAKE, "standinwin"))
        time.sleep(0.3)
        tap("k")
        wait(st_is(picking=True), 2)
        mouse.click(*center_of(swwin))
        t.ok(wait(lambda: "standinwin is part of the system" in status().get("status_line", ""), 2),
             "pick: a name added to the stand-in protected.txt is refused", status().get("status_line"))
        hide()
        show()
        wait(lambda: any(r["win"] == swwin for r in status().get("rows", [])), 7)     # hung after ~5 s, if listed
        rows = [r for r in status().get("rows", []) if r["win"] == swwin]
        t.ok(not rows or rows[0]["protection"] == "critical", "if listed at all, it is marked protected", rows)
        tap("f"); tap("e"); tap("g")
        time.sleep(1.0)
        t.ok(sw.poll() is None, "E / F / G never end it (no button is offered)")
        kill(sw)
        hide()

    # ---- real Qt windows (normal, minimized, hidden, desktop, dock) + a truly hung stand-in
    if section("qt"):
        qt = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "qtwins.py")], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, env=dict(os.environ, QT_QPA_PLATFORMTHEME="generic"))
        procs_.append(qt)
        line = ""
        while not line.startswith("READY"):
            line = qt.stdout.readline()
        qwins = {k: int(v, 16) for k, v in (kv.split("=") for kv in line.split()[1:])}
        hg, hgwin = game("--grab", "none", "--hang", "--size", "400x300+%d+200" % min(900, SW - 500), "--title", "Truly Hung", "--class", "TrulyHung")
        time.sleep(0.5)
        out = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json"], env=ENV,
                             capture_output=True, text=True, timeout=20).stdout
        lst = {w["window"]: w for w in json.loads(out)["windows"]}
        if os.environ.get("NFUA_CAD_LISTS"):
            open(os.path.join(os.environ["NFUA_CAD_LISTS"], "after-%s.json" % LOOK), "w").write(out)
            old = os.path.join(os.path.dirname(HERE), "nfua-cad", "run.py")   # the live folder next to this tree
            before = subprocess.run([sys.executable, old, "--list", "--json"], env=ENV, capture_output=True,
                                    text=True, timeout=20).stdout
            open(os.path.join(os.environ["NFUA_CAD_LISTS"], "before-%s.json" % LOOK), "w").write(before)
        t.ok(lst.get(qwins["normal"], {}).get("answered"), "--list: a real Qt window answers our ping (StructureNotify)")
        t.ok(lst.get(qwins["desktop"], {}).get("answered"), "--list: the Qt desktop-type window answers too")
        t.ok(lst.get(hgwin, {}).get("hung"), "--list: the hung stand-in does not answer")
        t.eq([n for n, w in qwins.items() if lst.get(w, {}).get("considered")], ["normal"],
             "--list: only the normal window is considered (not minimized, hidden, desktop, dock)")
        show()
        t.ok(wait(lambda: any(r["win"] == hgwin and r["kind"] == "hung" for r in status().get("rows", [])), 8),
             "the truly hung window is listed after ~5 s")
        s = status()
        kinds = {r["win"]: r["kind"] for r in s.get("rows", [])}
        t.eq(s.get("rows", [{}])[0].get("win"), hgwin, "the hung window is the first row")
        t.eq([w for w, k in kinds.items() if k == "hung"], [hgwin], "it is the ONLY Not responding row (the Qt window answers)")
        t.eq(kinds.get(qwins["normal"]), "window", "the answering Qt window is listed as a running program (End task / Force kill)")
        t.ok(not any(w in kinds for n, w in qwins.items() if n != "normal"),
             "minimized / hidden / desktop / dock windows get no row")
        qc = {c["win"]: c for c in s.get("cands", [])}
        t.ok(qc.get(qwins["normal"], {}).get("answered"), "the page sees the Qt window's answer")
        t.ok(not any(w in qc for n, w in qwins.items() if n != "normal"),
             "minimized / hidden / desktop / dock windows are not even pinged")
        t.eq((s.get("focus"), s.get("focus_visible")), ("lock", False), "grab mode: focus stays on Lock, not drawn")
        shot("qt-and-hung")
        hide()
        kill(hg)
        kill(qt)

    # ---- locked session refusal + hide on event (AUD-02)
    if section("locked"):
        import tempfile
        with tempfile.TemporaryDirectory(prefix="nfua-cad-locked-") as lrt:
            lenv = dict(ENV, XDG_RUNTIME_DIR=lrt, NFUA_CAD_LOCKED="1",
                        NFUA_CAD_SERVER=os.path.join(lrt, "cad.sock"))
            ld = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=lenv,
                                  stdout=open(os.path.join(W, "locked-daemon.log"), "w"), stderr=subprocess.STDOUT)
            try:
                lsock = os.path.join(lrt, "cad.sock")
                t.ok(wait(lambda: instance.ask(lsock, "PING", timeout=1) is not None, 10),
                     "locked-test resident started")
                r = instance.ask(lsock, "SHOW keys mono=%d wait=300" % (time.monotonic() * 1000), timeout=3.0)
                t.eq(r, "REFUSED locked", "NFUA_CAD_LOCKED=1: SHOW returns REFUSED locked", r)
                lst_ = json.loads(instance.ask(lsock, "STATUS", timeout=3.0) or "{}")
                t.eq((lst_.get("visible"), lst_.get("blocked_locked")), (False, 1),
                     "NFUA_CAD_LOCKED=1: page stays hidden and blocked_locked incremented", lst_)
            finally:
                instance.ask(os.path.join(lrt, "cad.sock"), "QUIT", timeout=2.0)
                try:
                    ld.wait(5)
                except subprocess.TimeoutExpired:
                    ld.kill()
        # LockWatch proactive hide/ungrab on session bus LockScreen.Locking signal (isolated session bus)
        with tempfile.TemporaryDirectory(prefix="nfua-cad-lw-") as lwrt:
            lwbus = subprocess.Popen(
                ["dbus-daemon", "--session", "--nopidfile", "--nofork", "--print-address=1"],
                stdout=subprocess.PIPE,
                env=dict(ENV, XDG_RUNTIME_DIR=lwrt, XDG_DATA_DIRS="/nonexistent"),
                text=True,
            )
            lw_addr = lwbus.stdout.readline().strip()
            lwenv = dict(ENV, XDG_RUNTIME_DIR=lwrt, NFUA_CAD_SERVER=os.path.join(lwrt, "cad.sock"),
                         DBUS_SESSION_BUS_ADDRESS=lw_addr)
            lwd = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=lwenv,
                                   stdout=open(os.path.join(W, "lockwatch-daemon.log"), "w"), stderr=subprocess.STDOUT)
            try:
                lwsock = os.path.join(lwrt, "cad.sock")
                t.ok(wait(lambda: instance.ask(lwsock, "PING", timeout=1) is not None, 10),
                     "lockwatch-test resident started")
                t.ok(wait(lambda: (json.loads(instance.ask(lwsock, "STATUS", timeout=2.0) or "{}")
                                   .get("lockwatch") or {}).get("lock_screen_signal"), 5),
                     "lockwatch session-bus subscription ready")
                r_show = instance.ask(lwsock, "SHOW keys mono=%d wait=500" % (time.monotonic() * 1000), timeout=3.0)
                t.ok(r_show and r_show.startswith("OK"), "lockwatch-test SHOW succeeds while unlocked", r_show)
                t.ok(wait(lambda: json.loads(instance.ask(lwsock, "STATUS", timeout=2.0) or "{}").get("grab_keyboard")
                          and json.loads(instance.ask(lwsock, "STATUS", timeout=2.0) or "{}").get("grab_mouse"), 2),
                     "lockwatch-test daemon grabbed keyboard and mouse before lock")
                subprocess.run(["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
                                "--signal", "io.github.nfuaos.LockScreen.Locking"], env=lwenv, check=True)
                t.ok(wait(lambda: (lambda s: not s.get("visible") and not s.get("grab_keyboard")
                                   and not s.get("grab_mouse") and (s.get("lockwatch") or {}).get("locked"))
                          (json.loads(instance.ask(lwsock, "STATUS", timeout=2.0) or "{}")), 2),
                     "LockScreen.Locking immediately drops grabs and hides Cad")
                r_ref = instance.ask(lwsock, "SHOW keys mono=%d wait=500" % (time.monotonic() * 1000), timeout=3.0)
                t.eq(r_ref, "REFUSED locked", "SHOW refused while LockWatch reports locked", r_ref)
            finally:
                instance.ask(os.path.join(lwrt, "cad.sock"), "QUIT", timeout=2.0)
                try:
                    lwd.wait(5)
                except subprocess.TimeoutExpired:
                    lwd.kill()
                lwbus.terminate()
                try:
                    lwbus.wait(2)
                except subprocess.TimeoutExpired:
                    lwbus.kill()
        # live lockscreen marker on the main test daemon: SHOW refused, raw 'o' drops and hides
        ldir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "lockscreen")
        os.makedirs(ldir, mode=0o700, exist_ok=True)
        marker = os.path.join(ldir, "locked-%d" % daemon.pid)
        open(marker, "w").close()
        try:
            b0 = status().get("blocked_locked", 0)
            r = ask("SHOW keys")
            t.eq(r, "REFUSED locked", "lockscreen marker: SHOW refused", r)
            t.eq((status().get("visible"), status().get("blocked_locked")), (False, b0 + 1),
                 "lockscreen marker: visible remains False and blocked_locked increments")
        finally:
            if os.path.exists(marker):
                os.unlink(marker)
        show()
        t.ok(wait(st_is(visible=True), 2), "page shown while unlocked")
        signout_calls_before = calls().count("xfce4-session-logout --logout")
        open(marker, "w").close()
        try:
            tap("o")
            t.ok(wait(st_is(visible=False), 2), "locked during page: key 'o' hides the page")
            t.eq(calls().count("xfce4-session-logout --logout"), signout_calls_before,
                 "locked during page: 'o' never executes sign out")
        finally:
            if os.path.exists(marker):
                os.unlink(marker)

    # ---- idle cost
    if section("idle"):
        hide()
        time.sleep(0.5)

        def switches():
            n = 0
            for tid in os.listdir("/proc/%d/task" % daemon.pid):
                with open("/proc/%d/task/%s/status" % (daemon.pid, tid)) as f:
                    for line in f:
                        if line.startswith(("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")):
                            n += int(line.split()[1])
            return n
        a = switches()
        time.sleep(3)
        b = switches()
        print("INFO idle (hidden, 3 s, no input): %d context switches" % (b - a))
        t.ok(b - a <= 6, "idle while hidden: no wake-ups (%d context switches in 3 s)" % (b - a))
finally:
    for p in procs_:
        try:
            kill(p)
        except Exception:
            pass
    ask("QUIT")
    try:
        daemon.wait(5)
    except subprocess.TimeoutExpired:
        daemon.kill()
    t.ok(daemon.returncode == 0, "resident quits cleanly on QUIT", daemon.returncode)
    print("INFO stand-in calls: %s" % calls())
sys.exit(t.finish())
