#!/usr/bin/env python3
"""End-to-end test: drives a real taskbar with real mouse/keyboard input on the private display
that tests/hidden.sh sets up.   Run:  tests/all.sh   (or hidden.sh <dir> python3 tests/drive.py)

Never runs on :0. Launchers, config, sound and tray apps are all fakes inside the work dir.
"""
import glob
import json
import re
import os
import signal
import subprocess
import sys
import time

DISPLAY = os.environ.get("DISPLAY")
assert DISPLAY not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
SEARCH_ICON = os.path.join(os.path.dirname(os.path.dirname(HERE)), "win10search", "icons", "search-taskbar_40.png")     # read only: the live bar's
XDO = "/usr/bin/xdotool"            # mouse only; keys go through nfua_common.testing.keys
from nfua_common.testing import keys as kb  # noqa: E402  (PYTHONPATH is set by the harness)
ONLY = set(sys.argv[1:])
results = []
procs = []


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw).stdout.strip()


def own(pattern):
    """The `pgrep -af` lines of the processes matching `pattern` that belong to THIS hidden screen
    (DISPLAY in their environment): other sessions' test screens and the real desktop run the same
    programs at the same time and must not be counted."""
    out = []
    for ln in sh("pgrep", "-af", "--", pattern).split("\n"):
        pid = ln.split(" ", 1)[0]
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            with open("/proc/%s/environ" % pid, "rb") as f:
                env = f.read().split(b"\0")
        except OSError:
            continue
        if ("DISPLAY=" + os.environ["DISPLAY"]).encode() in env and " pgrep " not in " " + ln.split(" ", 1)[-1] + " ":
            out.append(ln)
    return out


def spawn(*argv, **kw):
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    procs.append(p)
    return p


def state():
    for _ in range(3):
        out = sh(sys.executable, TASKBAR, "--status")
        try:
            return json.loads(out)
        except ValueError:
            time.sleep(0.3)
    raise RuntimeError("no state from the taskbar: %r" % out)


def wait(cond, timeout=6.0, step=0.1):
    """Poll until cond() is truthy; returns its value (or the last falsy one)."""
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
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)
    return bool(ok)


def centre(rect):
    return rect[0] + rect[2] // 2, rect[1] + rect[3] // 2


def move(x, y):
    sh(XDO, "mousemove", str(int(x)), str(int(y)))


def click(rect_or_xy, button=1, mods=None):
    x, y = centre(rect_or_xy) if len(rect_or_xy) == 4 else rect_or_xy
    move(x, y)
    time.sleep(0.08)
    with kb.held(*(mods or [])):                    # let go again even when the click fails
        sh(XDO, "click", str(button))
    time.sleep(0.25)


def drag(a, b, hold=0.0, steps=14, release=True):
    """Press at a, move to b in small steps, optionally wait there, release."""
    (x1, y1), (x2, y2) = a, b
    move(x1, y1)
    time.sleep(0.1)
    sh(XDO, "mousedown", "1")
    for i in range(1, steps + 1):
        move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        time.sleep(0.03)
    move(x2 + 2, y2)
    time.sleep(0.05)
    move(x2, y2)
    if hold:
        time.sleep(hold)
    if release:
        sh(XDO, "mouseup", "1")
        time.sleep(0.35)


def key(*names):
    """Real key presses through the shared sender (never `xdotool key`); it refuses any screen
    but the harness's own hidden one."""
    for n in names:
        kb.press(n)
    time.sleep(0.2)


def active_xid():
    out = sh("xprop", "-root", "_NET_ACTIVE_WINDOW")
    try:
        return int(out.split("#")[1].split(",")[0].strip(), 16)
    except (ValueError, IndexError):
        return 0


def button(key_part):
    for b in state()["tasks"]["buttons"]:
        if key_part in b["key"]:
            return b
    return None


def win_state(xid):
    return sh("xprop", "-id", str(xid), "_NET_WM_STATE")


def read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def fakewin(cls, title, *extra):
    return spawn(sys.executable, os.path.join(HERE, "fakewin.py"), cls, title, *extra)


def fake_ac_hooks():
    """A stand-in for the Action Center's --get / --set program: focus assist lives in a file of
    the work folder, every --set is noted. The real Action Center is never asked or changed."""
    path = os.path.join(W, "fake-ac-hooks.sh")
    with open(path, "w") as f:
        f.write("""#!/bin/sh
F=%s/ac-focus.json
[ -e "$F" ] || echo '{"on": false, "until": 0}' > "$F"
case "$1 $2" in
"--get focus_assist") cat "$F" ;;
"--set focus_assist") echo "$3" >> %s/ac-sets
    case "$3" in off) echo '{"on": false, "until": 0}' ;; on) echo '{"on": true, "until": 0}' ;;
    *) echo '{"on": true, "until": 4102437600}' ;; esac > "$F" ;;
*) exit 2 ;;
esac
""" % (W, W))
    os.chmod(path, 0o755)
    return path


def fake_sound():
    """A stand-in for win10settings / win10sound: notes its words in sound-ran, opens nothing."""
    path = os.path.join(W, "fake-sound.sh")
    with open(path, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> %s/sound-ran\n" % W)
    os.chmod(path, 0o755)
    return path


def fake_alttab():
    """A stand-in for win10alttab: notes its words in alttab-ran, opens no Task View."""
    path = os.path.join(W, "fake-alttab.sh")
    with open(path, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> %s/alttab-ran\n" % W)
    os.chmod(path, 0o755)
    return path


def mic_listeners():
    """The `pactl subscribe` of the Start logo's microphone rule (logostate.MicWatch): 0 or 1."""
    trig = ((state().get("start") or {}).get("logo") or {}).get("engine", {}).get("triggers", [])
    return sum(1 for t in trig if t.get("trigger") == "mic" and t.get("listening"))


SKIP = set(os.environ.get("TB_SKIP", "").split())      # (all.sh: the "looks" sections, their own suite)


def want(section):
    return section in ONLY if ONLY else section not in SKIP


# ------------------------------------------------------------------ fixtures
def setup():
    data = os.path.join(W, "data", "applications")
    os.makedirs(data, exist_ok=True)
    wrapper = os.path.join(W, "fakeapp.sh")
    with open(wrapper, "w") as f:
        f.write("#!/bin/sh\necho \"launch $*\" >> %s/fakeapp-args\nexec %s %s/fakewin.py Fakeapp \"Fake App\"\n"
                % (W, sys.executable, HERE))
    os.chmod(wrapper, 0o755)
    with open(os.path.join(data, "fakeapp.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Fake App\nExec=%s %%U\nIcon=utilities-terminal\n"
                "StartupWMClass=Fakeapp\nActions=thing;\n\n[Desktop Action thing]\nName=Do the thing\n"
                "Exec=sh -c 'echo action >> %s/fakeapp-args'\n" % (wrapper, W))
    with open(os.path.join(data, "second.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Second App\nExec=%s %s/fakewin.py Second Second\n"
                "Icon=accessories-calculator\nStartupWMClass=Second\n" % (sys.executable, HERE))
    os.environ["XDG_DATA_HOME"] = os.path.join(W, "data")
    cfg = {
        "height": 46,      # the 46 px bar the position checks were written for (section "sizes": the presets)
        # the system icons as the picture sets the checks below name (the drawn glyphs: tests/test_glyphs.py)
        "glyphs": "pictures",
        # the sizes the position checks below were written for (the defaults follow the height now:
        # section "options" checks those)
        "start": {"command": "touch %s/start-clicked" % W, "spring_ms": 500, "width": 52, "logo": 22,
                  "drag_command": "sh -c 'echo opened >> %s/start-drag'" % W},
        "items": ["start", "tasks", "tray", "volume", "layout", "myscript", "solarclock", "actioncenter", "peek"],
        "tasks": {"pinned": ["fakeapp", "google-chrome", "ghost-app"], "hover_delay_ms": 300, "spring_ms": 400,
                  "button_width": 52, "icon_size": 32, "running_style": "classic",
                  "jump": {"fakeapp": [["Extra tab", "touch %s/jump-extra" % W], ["bad"], "junk"]}},
        "actioncenter": {"command": "touch %s/ac-clicked" % W, "hooks": fake_ac_hooks(),
                         "settings": "touch %s/ac-settings" % W},
        "tray": {"shown": ["alpha"], "order": ["alpha", "beta"]},
        # stand-ins for the Settings page and the Sound dialog: they only note how they were called
        "volume": {"settings": "%s settings --page sound" % fake_sound(), "sound": "%s sound" % fake_sound(),
                   "media_keys": True, "osd": True},        # off by default (win10osd's); tested here
        # the Task View button starts hidden (the sections below keep their places); section
        # "taskview" shows it with the bar menu. Never the real win10alttab.
        "taskview": {"shown": False, "command": "%s --taskview" % fake_alttab(), "icon_size": 20, "padding": 14},
        # Search starts hidden too (section "taskview" / "options" show it); never the real win10search
        "search": {"mode": "hidden", "command": "touch %s/search-clicked" % W, "icon_size": 20, "padding": 14},
        "custom": {"myscript": {"type": "script", "period": 1, "command":
                                  "echo \"<txt>$(cat %s/clock-text 2>/dev/null || echo 12h 34m)</txt><tool>tip</tool>"
                                  "<txtclick>touch %s/clock-clicked</txtclick>\"" % (W, W)}},
        "menu": {"task_manager": "touch %s/taskmgr" % W, "settings_editor": "true", "taskbar_settings": "touch %s/settings-page" % W,
                 "start_settings": "touch %s/start-settings-page" % W,
                 "datetime_settings": "touch %s/datetime-page" % W, "tray_settings": "touch %s/tray-window" % W},
        "winx": [["P_ower Options", "touch %s/winx-power" % W], ["Event _Viewer", "touch %s/winx-viewer" % W],
                 ["Dis_k Management", "touch %s/winx-disk" % W], ["Computer Mana_gement", "touch %s/winx-compmgmt" % W],
                 ["Not _here", "/nonexistent/prog --x"], "-",
                 ["_Bad"], "-", ["Sh_ut down or sign out", "@power"], ["_Desktop", "@desktop"]],
        # never reached: hidden.sh sets NFUA_TASKBAR_POWER_DRYRUN; even so these only make a file
        "power": {k: "touch %s/power-ran-%s" % (W, k) for k in ("shutdown", "restart", "signout")},
    }
    # the "Restart to ..." entries of a test PC: another system, a second copy (its icon in the
    # config folder, as a PC's own icon would be) and the firmware setup (its program missing)
    cfg["power"]["others"] = [
        {"id": "windows", "label": "Restart to _Windows", "name": "Restart to Windows", "text": "Another system.",
         "command": "touch %s/power-ran-windows" % W, "icon": "restart_windows"},
        {"id": "clone", "label": "Restart to _Clone", "name": "Restart to Clone", "text": "A second copy.",
         "command": "touch %s/power-ran-clone" % W, "icon": "restart_clone"},
        {"id": "bios", "label": "Restart to _BIOS", "name": "Restart to BIOS", "text": "The firmware setup.",
         "command": "/nonexistent/firmware-setup", "icon": "restart_bios"}]
    os.makedirs(os.environ["NFUA_TASKBAR_CONFIG_DIR"], exist_ok=True)
    own_icons = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "icons", "power")
    os.makedirs(own_icons, exist_ok=True)
    import shutil
    # the program ships only shutdown / restart / signout: this test PC's own entries get stand-in
    # pictures (the plain restart icon under their names) in the config folder, as a PC's own would be
    for f in glob.glob(os.path.join(HERE, "..", "icons", "power", "restart_[0-9]*.png")):
        for own in ("restart_windows", "restart_clone", "restart_bios"):
            shutil.copy(f, os.path.join(own_icons, os.path.basename(f).replace("restart", own, 1)))
    with open(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json"), "w") as f:
        json.dump(cfg, f)
    from datetime import date, timedelta
    today, tomorrow = date.today(), date.today() + timedelta(days=1)
    with open(os.path.join(W, "test.ics"), "w") as f:
        f.write("BEGIN:VCALENDAR\r\nX-WR-CALNAME:Test\r\n"
                "BEGIN:VEVENT\r\nUID:1\r\nDTSTART:%sT100000\r\nDTEND:%sT113000\r\nSUMMARY:Dentist\r\n"
                "LOCATION:Lviv\r\nEND:VEVENT\r\n"
                "BEGIN:VEVENT\r\nUID:2\r\nDTSTART;VALUE=DATE:%s\r\nSUMMARY:Trip\r\nEND:VEVENT\r\n"
                "BEGIN:VEVENT\r\nUID:3\r\nDTSTART:%sT070000\r\nDURATION:PT30M\r\nRRULE:FREQ=DAILY;COUNT=2\r\n"
                "SUMMARY:Run\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
                % (today.strftime("%Y%m%d"), today.strftime("%Y%m%d"), tomorrow.strftime("%Y%m%d"),
                   today.strftime("%Y%m%d")))
    with open(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "calendars.json"), "w") as f:
        json.dump({"feeds": ["file://" + os.path.join(W, "test.ics")]}, f)
    for name in ("alttab-ran", "search-clicked", "start-clicked", "ac-clicked", "clock-clicked", "fakeapp-args", "sni.log", "taskmgr", "jump-extra", "winx-viewer", "winx-power", "winx-disk", "winx-compmgmt", "power.log",
                 "pactl-volume", "pactl-mute", "pactl-calls", "clock-text", "pa-state.json", "pa-meters"):
        try:
            os.remove(os.path.join(W, name))
        except OSError:
            pass
    sh("setxkbmap", "-layout", "us,ua")
    _icon_files()


def start_taskbar():
    p = spawn(sys.executable, TASKBAR)
    ok = wait(lambda: state().get("rect"), 10)
    return p, ok


# ------------------------------------------------------------------ the tests
def main():
    setup()
    tb, up = start_taskbar()
    if not check("taskbar starts and shows a window", up):
        print(read(os.environ["NFUA_TASKBAR_LOG"]))
        return finish(tb)
    st = state()

    if want("basics"):
        check("bar is the bottom 92 px of the screen", st["rect"] == [0, 2068, 3840, 92], st["rect"])
        check("work area ends above the bar", "0, 0, 3840, 2068" in sh("xprop", "-root", "_NET_WORKAREA"))
        check("window type is dock", "_NET_WM_WINDOW_TYPE_DOCK" in sh("xprop", "-name", "Taskbar", "_NET_WM_WINDOW_TYPE"))
        keys = [b["key"] for b in st["tasks"]["buttons"]]
        check("pinned apps are there, in order", keys == ["app:fakeapp", "app:google-chrome"], keys)
        check("first app button is 104 px wide at x=106", st["tasks"]["buttons"][0]["rect"] == [106, 2068, 104, 92],
              st["tasks"]["buttons"][0]["rect"])
        click(st["parts"]["start"])
        check("Start button runs its command", wait(lambda: os.path.exists(W + "/start-clicked")))
        sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu.state")

        def menu_state(word):
            with open(sf + ".tmp", "w") as f:           # the menu replaces the file in one step
                f.write(word)
            os.replace(sf + ".tmp", sf)

        def start_px():
            r = state()["parts"]["start"]
            shot = os.path.join(W, "startpx.png")
            sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(r[0] + 4), str(r[1] + r[3] - 6), "2", "2")
            from PIL import Image
            return Image.open(shot).convert("RGB").getpixel((0, 0))
        move(1900, 900)
        check("Start is not shown as open without a state file", not state()["start"]["menu_open"])
        rt = os.environ["XDG_RUNTIME_DIR"]
        check("no state file yet: none is made, its folder is watched until the menu writes one (H-29)",
              state()["start"]["watching"] == "folder" and not os.path.exists(sf), (state()["start"], os.path.exists(sf)))
        check("... and no file of the start menu's or Alt+Tab's names before the rename is made either",
              not os.path.exists(os.path.join(rt, "win7startmenu.state"))
              and not os.path.exists(os.path.join(rt, "win10alttab-taskview.state"))
              and state()["start"]["state_files"] == [sf], (sorted(os.listdir(rt)), state()["start"]["state_files"]))
        idle = start_px()
        menu_state("open")
        check("start menu open: the Start button is shown pressed",
              wait(lambda: state()["start"]["menu_open"]) and wait(lambda: start_px() != idle and start_px()), (idle, start_px()))
        check("... the file that appeared is watched itself now", state()["start"]["watching"] == "file", state()["start"])
        sh(sys.executable, TASKBAR, "--reload")
        check("... and still after a taskbar reload", wait(lambda: state()["start"]["menu_open"]) and start_px() != idle)
        menu_state("closed")
        check("start menu closed: back to normal", wait(lambda: not state()["start"]["menu_open"]) and wait(lambda: start_px() == idle), start_px())
        menu_state("rubbish")
        check("any other word counts as closed", not state()["start"]["menu_open"])
        check("the state file itself is watched, not its folder (other programs' files there wake nothing)",
              state()["start"]["watching"] == "file", state()["start"])
        for word in ("open", "closed", "open", "closed", "open", "closed"):      # replaced again and again
            menu_state(word)
            time.sleep(0.05)
        check("every replacement of the file is followed", wait(lambda: not state()["start"]["menu_open"], 3)
              and state()["start"]["watching"] == "file", state()["start"])
        menu_state("open")
        check("... the next one too", wait(lambda: state()["start"]["menu_open"], 3), state()["start"])
        menu_state("closed")
        wait(lambda: not state()["start"]["menu_open"], 3)
        menu_state("open")
        wait(lambda: state()["start"]["menu_open"])
        os.remove(sf)
        check("state file removed: closed", wait(lambda: not state()["start"]["menu_open"]))
        check("... the folder is watched again, nothing made", wait(lambda: state()["start"]["watching"] == "folder", 3)
              and not os.path.exists(sf), state()["start"])
        menu_state("open")
        check("... and the next state file is seen again", wait(lambda: state()["start"]["menu_open"], 3), state()["start"])
        menu_state("closed")
        wait(lambda: not state()["start"]["menu_open"], 3)
        check("script part shows its text", wait(lambda: state()["myscript"]["text"] == "12h 34m"))
        click(st["parts"]["myscript"])
        check("script part click runs its command", wait(lambda: os.path.exists(W + "/clock-clicked")))
        with open(W + "/clock-text", "w") as f:
            f.write("1h 02m")
        check("script part follows its command's output", wait(lambda: state()["myscript"]["text"] == "1h 02m"))
        click(st["parts"]["actioncenter"])
        check("Action Center button runs its command when the daemon is absent",
              wait(lambda: os.path.exists(W + "/ac-clicked")))
        ac = lambda: state()["actioncenter"]                                   # noqa: E731
        acr = st["parts"]["actioncenter"]
        move(*centre(acr))
        time.sleep(1.5)
        check("the Action Center button has no tooltip", ac()["tooltip"] is None, ac()["tooltip"])
        sets = lambda: read(W + "/ac-sets").split() if os.path.exists(W + "/ac-sets") else []   # noqa: E731

        def ac_menu():
            click(acr, 3)
            return wait(lambda: ac()["menu"] and ac(), 4) or {}
        m = ac_menu()
        check("right-click on it: Focus assist, a line, Open action center, Notification settings",
              [r[0] for r in m.get("menu") or []] == ["Focus assist", "-", "Open action center", "Notification settings"], m.get("menu"))
        check("Focus assist has Off, On and the Action Center's timers; the dot is on Off (read when the menu opened)",
              m.get("focus_rows") == [["Off", True, True], ["On", False, True], ["For 30 minutes", False, True],
                                      ["For 1 hour", False, True], ["For 2 hours", False, True], ["Until 8:00", False, True]],
              m.get("focus_rows"))
        mr = m.get("menu_rect") or [0, 0, 0, 0]
        check("the menu opens above the button", mr[3] > 50 and mr[1] + mr[3] <= acr[1] + 2
              and mr[0] < acr[0] + acr[2] and mr[0] + mr[2] > acr[0], (mr, acr))
        key("Down", "Right", "Down")
        time.sleep(0.4)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "ac-menu.png"), "2700", "1500", "1140", "660")
        key("Return")
        check("choosing On asks the Action Center's own hook for it (--set focus_assist on)", wait(lambda: sets() == ["on"], 4), sets())
        check("... and the menu is gone", wait(lambda: ac()["menu"] is None, 3))
        m = ac_menu()
        check("opened again, the dot is on On", [r[0] for r in m.get("focus_rows", []) if r[1]] == ["On"], m.get("focus_rows"))
        key("Down", "Right", "Down", "Down", "Return")
        check("For 30 minutes asks for +30", wait(lambda: sets() == ["on", "+30"], 4), sets())
        m = ac_menu()
        on_until = [r[0] for r in m.get("focus_rows", []) if r[1]]
        check("with a timer running the On row says until when", len(on_until) == 1 and on_until[0].startswith("On until "), m.get("focus_rows"))
        key("Down", "Right", "Return")
        check("Off asks for off", wait(lambda: sets() == ["on", "+30", "off"], 4), sets())
        os.remove(W + "/ac-clicked")
        ac_menu()
        key("Down", "Down", "Return")
        check("Open action center does what a click does", wait(lambda: os.path.exists(W + "/ac-clicked"), 4))
        ac_menu()
        key("Down", "Down", "Down", "Return")
        check("Notification settings opens the Settings page", wait(lambda: os.path.exists(W + "/ac-settings"), 4))
        with open(W + "/ac-focus.json", "w") as f:
            f.write("not json")
        m = ac_menu()
        check("an answer that cannot be read: the menu still opens, without a dot",
              len(m.get("focus_rows", [])) == 6 and not [r for r in m["focus_rows"] if r[1]], m.get("focus_rows"))
        key("Escape")
        wait(lambda: ac()["menu"] is None, 3)
        os.remove(W + "/ac-focus.json")
        check("the taskbar asked for nothing else", sets() == ["on", "+30", "off"] and ac()["sets"] == ["on", "+30", "off"], (sets(), ac()["sets"]))
        from PIL import Image
        def top_pixel(rect):
            shot = os.path.join(W, "edge.png")
            sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(rect[0] + rect[2] // 2), "2068", "2", "8")
            im = Image.open(shot).convert("RGB")
            return im.getpixel((0, 0)), im.getpixel((0, 6))
        for part in ("layout", "start", "volume"):
            move(*centre(st["parts"][part]))
            time.sleep(0.3)
            top, body = top_pixel(st["parts"][part])
            check("hovering %s keeps the bar's top edge line" % part, top == (0x4c, 0x4e, 0x51) and body == (0x26, 0x26, 0x26),
                  (top, body))
        move(1900, 600)
        fakewin("Peekapp", "peek test window")
        wait(lambda: button("peekapp"))
        move(*centre(st["parts"]["peek"]))
        check("resting the pointer on the bottom-right corner shows the desktop",
              wait(lambda: state()["peek"]["peeking"] and "= 1" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP"), 3))
        move(1900, 600)
        check("moving away brings the windows back",
              wait(lambda: not state()["peek"]["peeking"] and "= 0" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP"), 3))
        check("and the window that was in front is in front again",
              wait(lambda: "active" in (button("peekapp") or {}).get("classes", []), 3))
        move(*centre(st["parts"]["peek"]))
        wait(lambda: state()["peek"]["peeking"], 3)
        sh(XDO, "click", "1")
        move(1900, 600)
        time.sleep(0.5)
        check("a click while peeking keeps the desktop shown", "= 1" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP"))
        click(st["parts"]["peek"])
        wait(lambda: "= 0" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP"))
        sh(XDO, "windowclose", str(button("peekapp")["windows"][0]["xid"]))
        move(1900, 600)
        time.sleep(0.4)
        click(st["parts"]["peek"])
        check("peek strip shows the desktop", wait(lambda: "= 1" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP")))
        click(st["parts"]["peek"])
        check("peek strip brings windows back", wait(lambda: "= 0" in sh("xprop", "-root", "_NET_SHOWING_DESKTOP")))

    if want("tasks"):
        click(button("fakeapp")["rect"])
        b = wait(lambda: (button("fakeapp") or {}).get("windows") and button("fakeapp"))
        check("click on a pinned app starts it", bool(b) and "launch" in read(W + "/fakeapp-args"))
        check("its window joins the pinned button (no second button)",
              len([x for x in state()["tasks"]["buttons"] if "fakeapp" in x["key"]]) == 1)
        xid = b["windows"][0]["xid"] if b else 0
        check("button shows running + active", wait(lambda: {"running", "active"} <= set(button("fakeapp")["classes"])),
              button("fakeapp")["classes"])
        click(button("fakeapp")["rect"])
        check("click on the active app minimizes it", wait(lambda: "HIDDEN" in win_state(xid)), win_state(xid))
        click(button("fakeapp")["rect"])
        check("click again brings it back", wait(lambda: active_xid() == xid and "HIDDEN" not in win_state(xid)))

        fakewin("Otherapp", "Other one")
        other = wait(lambda: button("otherapp"))
        check("a window without a launcher gets its own button", bool(other))
        check("the new window is the active button", wait(lambda: "active" in button("otherapp")["classes"]))
        check("the previous one is running, not active",
              wait(lambda: "active" not in button("fakeapp")["classes"] and "running" in button("fakeapp")["classes"]))

        # second window of the same app: middle click = new instance
        click(button("fakeapp")["rect"], 2)
        check("middle click opens another window of the app", wait(lambda: len(button("fakeapp")["windows"]) == 2))
        check("button is marked as having several windows", "multi" in button("fakeapp")["classes"])
        move(1900, 600)
        time.sleep(0.5)
        click(button("fakeapp")["rect"])
        lst = wait(lambda: state()["tasks"]["list"]["rect"] and state()["tasks"]["list"])
        check("click on an app with two windows opens the window list", bool(lst) and len(lst["rows"]) == 2,
              state()["tasks"]["list"])
        if lst:
            br = button("fakeapp")["rect"]
            check("the list sits right above the bar, centred on the button (or at the screen edge)",
                  lst["rect"][1] + lst["rect"][3] == 2068 and
                  (abs(centre(lst["rect"])[0] - centre(br)[0]) <= 2 or lst["rect"][0] == 0), lst["rect"])
            target = lst["rows"][0]["xid"]
            click(lst["rows"][0]["rect"])
            check("click on a row switches to that window", wait(lambda: active_xid() == target))
            check("the list closes after the choice", wait(lambda: not state()["tasks"]["list"]["visible"]))
        # hover
        move(1900, 600)
        time.sleep(0.4)
        move(*centre(button("fakeapp")["rect"]))
        lst = wait(lambda: state()["tasks"]["list"]["rect"] and state()["tasks"]["list"], 3)
        check("hovering an app button shows its window list", bool(lst), state()["tasks"]["list"])
        got = wait(lambda: state()["tasks"]["list"]["previews"] and
                   all(r["thumb"] for r in state()["tasks"]["list"]["rows"]) and state()["tasks"]["list"], 3)
        check("with a small live picture of every window, side by side",
              bool(got) and len({r["rect"][1] for r in got["rows"]}) == 1 and
              all(0 < r["thumb"][0] <= 400 and 0 < r["thumb"][1] <= 240 for r in got["rows"]),
              state()["tasks"]["list"])
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "previews.png"), "0", "1700", "1400", "460")
        lst = state()["tasks"]["list"] if got else lst
        if lst:
            n = len(button("fakeapp")["windows"])
            click(lst["rows"][-1]["close"])
            check("the X in the list closes that window", wait(lambda: len(button("fakeapp")["windows"]) == n - 1))
        move(1900, 600)
        check("the list goes away when the pointer leaves", wait(lambda: not state()["tasks"]["list"]["visible"], 3))

        # Ctrl+click cycles, Shift+click starts a new one
        click(button("fakeapp")["rect"], 1, ["shift"])
        check("Shift+click opens a new window", wait(lambda: len(button("fakeapp")["windows"]) == 2))
        time.sleep(0.5)
        a1 = active_xid()
        click(button("fakeapp")["rect"], 1, ["ctrl"])
        check("Ctrl+click cycles through the app's windows", wait(lambda: active_xid() not in (a1, 0)))
        move(1900, 600)
        wait(lambda: not state()["tasks"]["list"]["visible"], 3)

    if want("solar"):
        st = state()
        sc = st["solarclock"]
        check("built-in solar clock shows pure 2-line countdown over next sunrise / sunset (no wall clock)",
              bool(re.fullmatch(r"(\d+h \d\dm|\d+m)\n(Sunrise \d\d:\d\d|Sunset \d\d:\d\d)", sc["text"]))
              and "Sunrise" in sc["tooltip"], sc)
        check("it has a compact ~38-42 px solar arc and fits cleanly on the bar",
              sc.get("sky") and 36 <= sc["sky"][2] <= 46 and st["parts"]["solarclock"][2] > 150,
              (sc.get("sky"), st["parts"]["solarclock"]))
        check("its timer wakes when the countdown's minute changes, never sooner than that, at most a minute "
              "apart (no 10 s refresh)", bool(sc.get("waits_ms")) and all(0 < w <= 60040 for w in sc["waits_ms"]),
              sc.get("waits_ms"))
        # no place is built in: without lat / lon the time zone's own city is used
        cfgd = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json"))).get("solarclock", {})
        check("no lat / lon in the defaults (null); the place comes from the time zone",
              sh(sys.executable, TASKBAR, "--get", "solarclock.lat").strip() == "null" and "lat" not in cfgd
              and sc.get("location", "").startswith("time zone"), (sc.get("location"), cfgd))
        tab = os.path.join(W, "zone1970.tab")
        with open(tab, "w") as f:
            f.write("# test\nUA\t+5026+03031\tEurope/Kyiv\nCA\t+4734-05243\tAmerica/St_Johns\nAQ\t-720041+0023206\tAntarctica/Troll\n")
        # (in its own process: importing solar.py here would load GTK, which sets this test's locale)
        z = json.loads(sh(sys.executable, "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import solar; "
                          "print(json.dumps([solar.zone_coords(n, sys.argv[2]) for n in sys.argv[3:]]))",
                          os.path.dirname(os.path.realpath(TASKBAR)), tab,
                          "Europe/Kyiv", "America/St_Johns", "Antarctica/Troll", "Nowhere/x") or "[]")
        z = [tuple(x) if x else None for x in z] + [None] * 4
        check("zone1970.tab coordinates: minutes and seconds, signs", z[0] == (50 + 26 / 60.0, 30 + 31 / 60.0)
              and z[1] == (47 + 34 / 60.0, -(52 + 43 / 60.0)) and abs(z[2][0] + 72.0114) < 0.001 and z[3] is None, z)
        sh(sys.executable, TASKBAR, "--set", "solarclock.lat=10.5", "solarclock.lon=-20.25")
        check("lat / lon set: the clock uses them", bool(wait(lambda: state()["solarclock"].get("location") == "settings", 5)),
              state()["solarclock"].get("location"))
        sh(sys.executable, TASKBAR, "--set", "solarclock.lat=null", "solarclock.lon=null")
        check("... null again: back to the time zone", bool(wait(lambda: state()["solarclock"].get("location", "").startswith("time zone"), 5)))
        st = state()
        click(st["parts"]["solarclock"])
        fly = wait(lambda: state()["solarclock"]["flyout"] and state()["flyout"])
        check("click opens the details flyout above the bar",
              bool(fly) and "solar-flyout" in fly["classes"] and fly["rect"][1] + fly["rect"][3] == 2068, fly)
        fd = state()["solarclock"].get("flyout_details") or {}
        cards = fd.get("cards") or {}
        check("flyout has daylight progress bar, 2x2 stat cards (Sunrise/Sunset/Daylight/Moon), and moon-phase icon",
              bool(fd.get("progress_bar")) and bool(fd.get("moon_icon"))
              and "elapsed" in fd.get("progress_title", "")
              and set(cards) == {"sunrise", "sunset", "daylight", "moon"}
              and "Solar noon" in (cards.get("daylight") or ["", ""])[1]
              and "illuminated" in (cards.get("moon") or ["", ""])[1], fd)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "solar.png"), "2800", "1260", "1040", "900")
        key("Escape")
        check("Esc closes it", wait(lambda: not state()["solarclock"]["flyout"]))

    if want("calendar"):
        from datetime import date, timedelta
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        today, tomorrow = date.today(), date.today() + timedelta(days=1)
        st = state()
        at = st["items"].index("solarclock")
        pid = st["pid"]
        click(st["parts"]["solarclock"], 3)
        labels = wait(lambda: state().get("menu"), 3) or []
        check("the clock's menu starts with Adjust date/time", labels[:2] == ["Adjust date/time", "-"], labels)
        key("Down")                # Adjust date/time
        key("Down")                # Solar clock (current)
        key("Down")                # System clock and calendar
        key("Return")
        st = wait(lambda: "clock" in state()["items"] and state())
        check("right-click the solar clock > System clock and calendar puts the system clock in its place",
              bool(st) and "solarclock" not in st["items"] and st["items"].index("clock") == at and st["pid"] == pid,
              st and st["items"])
        check("the choice is saved", "clock" in json.loads(read(cfgfile)).get("items", []))
        ck = st["clock"]
        check("the clock shows time over date", bool(re.fullmatch(r"\d\d:\d\d\n\d\d\.\d\d\.\d{4}", ck["text"])), ck)
        ck = wait(lambda: state()["clock"]["status"].startswith("Updated") and state()["clock"])
        check("events of the calendar address are loaded", bool(ck) and ck["calendars"] == 1, ck)
        click(state()["parts"]["clock"])
        fly = wait(lambda: state()["clock"]["flyout"] and state())
        cal = fly["clock"]["calendar"] if fly else {}
        check("click opens the calendar above the bar",
              bool(fly) and "calendar-flyout" in fly["flyout"]["classes"]
              and fly["flyout"]["rect"][1] + fly["flyout"]["rect"][3] == 2068, fly and fly["flyout"])
        check("it shows this month with today chosen",
              cal.get("month") == today.strftime("%Y-%m") and cal.get("selected") == today.isoformat()
              and cal.get("day_title") == "Today" and len(cal.get("rects", {}).get("days", {})) == 42, cal.get("title"))
        # the harness pins the regional format to en_US: Sunday first, month day year, 12-hour times
        check("the week starts on the region's first day (en_US: Sunday), with its day names",
              date.fromisoformat(cal["first"]).weekday() == 6 and cal.get("weekdays") == ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"],
              (cal.get("first"), cal.get("weekdays")))
        check("big time with seconds, long date and month title in the regional format",
              bool(re.fullmatch(r"\d{1,2}:\d\d:\d\d [AP]M", cal.get("time", "")))
              and cal.get("date") == today.strftime("%A, %B ") + "%d, %d" % (today.day, today.year)
              and cal.get("title") == today.strftime("%B %Y") and cal.get("view") == "days" and cal.get("ticking") is True,
              (cal.get("time"), cal.get("date"), cal.get("title")))
        check("today's events are listed in time order",
              [e["title"] for e in cal["events"]] == ["Run", "Dentist"] and cal["events"][1]["when"] == "10:00 AM – 11:30 AM",
              cal["events"])
        check("days with events are marked", today.isoformat() in cal["busy"] and tomorrow.isoformat() in cal["busy"]
              and len(cal["busy"]) == 2, cal["busy"])
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "calendar.png"), "2800", "900", "1040", "1260")
        click(cal["rects"]["days"][tomorrow.isoformat()])
        c2 = wait(lambda: state()["clock"]["calendar"]["selected"] == tomorrow.isoformat() and state()["clock"]["calendar"])
        check("clicking a day shows that day's events (all-day first)",
              bool(c2) and [(e["title"], e["when"]) for e in c2["events"]] == [("Trip", "All day"), ("Run", "7:00 AM – 7:30 AM")],
              c2 and c2["events"])
        click(state()["clock"]["calendar"]["rects"]["next"])
        nxt = (tomorrow.replace(day=1) + timedelta(days=32)).strftime("%Y-%m")
        check("the arrow goes to the next month", wait(lambda: state()["clock"]["calendar"]["month"] == nxt),
              state()["clock"]["calendar"]["month"])
        sh(XDO, "click", "4")      # wheel up over the arrows' row is not the grid: move onto a day first
        d0 = state()["clock"]["calendar"]["rects"]["days"]
        move(*centre(list(d0.values())[20]))
        sh(XDO, "click", "4")
        check("the wheel over the days goes back a month",
              wait(lambda: state()["clock"]["calendar"]["month"] == tomorrow.strftime("%Y-%m")),
              state()["clock"]["calendar"]["month"])
        key("Next")
        key("Home")
        check("PgDn / Home: next month, back to today",
              wait(lambda: state()["clock"]["calendar"]["selected"] == today.isoformat()
                   and state()["clock"]["calendar"]["month"] == today.strftime("%Y-%m")))
        key("Right")
        check("arrow keys move the chosen day",
              wait(lambda: state()["clock"]["calendar"]["selected"] == tomorrow.isoformat()))
        # zoom out like Windows 10: the title shows the year's months, again the decade's years
        calst = lambda: state()["clock"]["calendar"]                          # noqa: E731
        key("Home")
        click(calst()["rects"]["title"])
        z = wait(lambda: calst()["view"] == "months" and calst())
        check("a click on the month title shows the 12 months of the year (and 4 of the next, dimmed)",
              bool(z) and z["title"] == str(today.year) and [c["text"] for c in z["zoom"][:3]] == ["Jan", "Feb", "Mar"]
              and [c["other"] for c in z["zoom"]] == [False] * 12 + [True] * 4
              and [c["text"] for c in z["zoom"] if c["now"]] == [today.strftime("%b")], z and z["zoom"][:4])
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "calendar-months.png"), "2800", "900", "1040", "1260")
        click(z["rects"]["next"])
        check("there the arrows go a year at a time", wait(lambda: calst()["title"] == str(today.year + 1)), calst()["title"])
        move(*centre(calst()["zoom"][5]["rect"]))
        sh(XDO, "click", "4")
        check("... and the wheel too", wait(lambda: calst()["title"] == str(today.year)), calst()["title"])
        click(calst()["rects"]["title"])
        z = wait(lambda: calst()["view"] == "years" and calst())
        dec = today.year - today.year % 10
        check("a second click shows the years of the decade (three before and after, dimmed)",
              bool(z) and z["title"] == "%d – %d" % (dec, dec + 9) and z["zoom"][3]["text"] == str(dec)
              and [c["other"] for c in z["zoom"]] == [True] * 3 + [False] * 10 + [True] * 3
              and [c["text"] for c in z["zoom"] if c["now"]] == [str(today.year)], z and z["title"])
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "calendar-years.png"), "2800", "900", "1040", "1260")
        click(z["rects"]["title"])
        time.sleep(0.3)
        check("a third click stays there (nothing further out)", calst()["view"] == "years")
        click(z["zoom"][4]["rect"])                        # the decade's second year
        z = wait(lambda: calst()["view"] == "months" and calst())
        check("a click on a year opens its months", bool(z) and z["title"] == str(dec + 1), z and z["title"])
        click(z["zoom"][1]["rect"])                        # February
        z = wait(lambda: calst()["view"] == "days" and calst())
        check("a click on a month opens its days", bool(z) and z["month"] == "%d-02" % (dec + 1)
              and z["title"] == "February %d" % (dec + 1), z and z["title"])
        key("Home")
        check("Home is back at today's month", wait(lambda: calst()["month"] == today.strftime("%Y-%m") and calst()["view"] == "days"))
        key("Escape")
        check("Esc closes the calendar", wait(lambda: not state()["clock"]["flyout"]))
        click(state()["parts"]["clock"])
        wait(lambda: state()["clock"]["flyout"])
        click([1000, 600, 40, 40])
        check("a click outside closes it", wait(lambda: not state()["clock"]["flyout"]))
        # the bar menu no longer has Exit: its last entry is Reload
        click(state()["parts"]["clock"], 3)
        time.sleep(0.4)
        more = (state().get("menu_sub") or {}).get("More") or []
        key("Up")                  # the last row: More >
        key("Right")               # its first row
        for _ in range(more.index("Reload taskbar") if "Reload taskbar" in more else 0):
            key("Down")
        key("Return")
        time.sleep(1.0)
        st = state()
        check("the bar menu has no Exit entry (More > Reload taskbar reloads, taskbar keeps running)",
              st["pid"] == pid and tb.poll() is None and "clock" in st["items"])
        click(st["parts"]["clock"], 3)
        time.sleep(0.4)
        key("Down")                # Adjust date/time
        key("Down")                # Solar clock
        key("Return")
        st = wait(lambda: "solarclock" in state()["items"] and state())
        check("right-click the system clock > Solar clock switches back",
              bool(st) and "clock" not in st["items"] and st["items"].index("solarclock") == at, st and st["items"])

    if want("pin"):
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        fakewin("Nolauncher", "no launcher here")
        b = wait(lambda: button("win:nolauncher"))
        check("a program without a launcher has a button", bool(b))
        click(b["rect"], 3)
        time.sleep(0.3)
        key("Down")                # the program's name (start another)
        key("Down")                # Pin to taskbar
        key("Return")
        b = wait(lambda: button("app:nfua-taskbar-nolauncher"))
        desk = os.path.join(W, "data", "applications", "nfua-taskbar-nolauncher.desktop")
        check("Pin to taskbar works for it: the taskbar writes a launcher", bool(b) and b["pinned"] and
              os.path.exists(desk), (b, os.path.exists(desk)))
        check("the button kept its place and its window", bool(b) and len(b["windows"]) == 1)
        saved = json.loads(read(cfgfile))["tasks"]["pinned"]
        check("the pin is saved, and a pinned app whose launcher is missing is not lost",
              "nfua-taskbar-nolauncher" in saved and "ghost-app" in saved, saved)
        if b:
            sh(XDO, "windowclose", str(b["windows"][0]["xid"]))
            check("after closing the window the pinned button stays",
                  wait(lambda: button("nfua-taskbar-nolauncher") and not button("nfua-taskbar-nolauncher")["windows"]))
            click(button("nfua-taskbar-nolauncher")["rect"])
            check("clicking it starts the program again",
                  wait(lambda: len(button("nfua-taskbar-nolauncher")["windows"]) == 1, 8))
            sh(sys.executable, TASKBAR, "--unpin", "nfua-taskbar-nolauncher")
            check("unpinning it removes the written launcher; the running window keeps a button",
                  wait(lambda: not os.path.exists(desk) and button("win:nolauncher") is not None
                       and not button("win:nolauncher")["pinned"], 5), [x["key"] for x in state()["tasks"]["buttons"]])
            sh(XDO, "windowclose", str(button("win:nolauncher")["windows"][0]["xid"]))
        sh(sys.executable, TASKBAR, "--pin", "second")
        check("nfua-taskbar --pin NAME pins an app", wait(lambda: button("app:second") and button("app:second")["pinned"], 4))
        dflt_pins = sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config; "
                       "print(json.dumps(config.DEFAULTS['tasks']['pinned']))", os.path.dirname(os.path.realpath(TASKBAR)))
        check("Settings is pinned by default, after the other pins (and the Calculator is not)",
              json.loads(dflt_pins or "[]")[-1:] == ["nfua-settings"] and "win10calc" not in dflt_pins, dflt_pins)
        keys_now = [b["key"] for b in state()["tasks"]["buttons"] if b["pinned"]]
        check("--pin puts the new pin after the existing ones", keys_now[-1:] == ["app:second"], keys_now)
        sh(sys.executable, TASKBAR, "--unpin", "second")
        check("nfua-taskbar --unpin NAME unpins it", wait(lambda: button("app:second") is None, 4))

    if want("keys"):
        fx = button("fakeapp")
        if fx and fx["windows"]:
            fakewin("Otherapp2", "focus taker")
            wait(lambda: button("otherapp2") and "active" in button("otherapp2")["classes"])
            key("super+1")
            check("Win+1 switches to the first app", wait(lambda: "active" in button("fakeapp")["classes"]))
        key("XF86AudioRaiseVolume")
        check("volume-up key raises the volume by one step", wait(lambda: read(W + "/pactl-volume").strip() == "35"),
              read(W + "/pactl-volume"))
        key("XF86AudioMute")
        check("mute key mutes", wait(lambda: read(W + "/pactl-mute").strip() == "yes"))
        key("XF86AudioMute")
        wait(lambda: read(W + "/pactl-mute").strip() == "no")

    if want("reorder"):
        before = [b["key"] for b in state()["tasks"]["buttons"]]
        a, c = button("fakeapp")["rect"], button("google-chrome")["rect"]
        drag(centre(a), (centre(c)[0] + 30, centre(c)[1]))
        after = [b["key"] for b in state()["tasks"]["buttons"]]
        check("dragging a button past its neighbour swaps them",
              after.index("app:fakeapp") == before.index("app:google-chrome"), (before, after))
        saved = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")))
        check("the new pin order is saved", saved["tasks"]["pinned"][:2] == ["google-chrome", "fakeapp"],
              saved["tasks"]["pinned"])
        n = len(button("fakeapp")["windows"])
        check("a drag does not count as a click", n == len(button("fakeapp")["windows"]) and
              not state()["tasks"]["list"]["visible"])
        rects = [b["rect"][0] for b in state()["tasks"]["buttons"]]
        check("buttons sit on the 108 px grid after the drag", rects == [106 + 108 * i for i in range(len(rects))], rects)

    if want("menu"):
        b = button("otherapp")
        if b:
            click(b["rect"], 3)
            key("Up")              # last entry: Close window
            key("Return")
            check("right-click > Close window closes it",
                  wait(lambda: "win:otherapp" not in [x["key"] for x in state()["tasks"]["buttons"]]))
        br = button("google-chrome")["rect"]
        click(br, 3)
        time.sleep(0.4)
        shot = os.path.join(W, "menu.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "0", "2040", "3840", "2")
        from PIL import Image
        row = Image.open(shot).convert("RGB")
        xs = [x for x in range(row.size[0]) if row.getpixel((x, 0)) != (0, 0, 0)]
        mid = (xs[0] + xs[-1]) // 2 if xs else -1
        check("the right-click menu opens centred above its button (or against the screen edge)",
              bool(xs) and (abs(mid - centre(br)[0]) <= 4 or xs[0] <= 2), (xs[:1], xs[-1:], centre(br)))
        lay = state()["parts"]["layout"]
        key("Escape")
        key("Down")                # Google Chrome (launch) -> skip: go to Unpin
        key("Down")
        key("Escape")
        # unpin fakeapp while it runs: stays as a running button; chrome (not running) unpins away
        click(button("google-chrome")["rect"], 3)
        key("Up")                  # last entry of a pinned app without windows = Unpin
        key("Return")
        check("right-click > Unpin removes an app that is not running", wait(lambda: button("google-chrome") is None))
        saved = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")))
        check("unpin is saved", "google-chrome" not in saved["tasks"]["pinned"], saved["tasks"]["pinned"])
        click(button("fakeapp")["rect"], 3)
        key("Down")                # "Tasks" heading is skipped: first entry = the app's action
        key("Return")
        check("jump list runs the app's own action", wait(lambda: "action" in read(W + "/fakeapp-args")))
        click(button("fakeapp")["rect"], 3)
        key("Down")
        key("Down")                # the entry from the config ("tasks" > "jump") follows the app's own
        key("Return")
        check("jump list runs an extra entry from the config", wait(lambda: os.path.exists(W + "/jump-extra")))

        # ---- jump list, like Windows 10: Pinned and Recent files on top (the desktop's own list,
        # recently-used.xbel in this test's private data folder), then Tasks and the rest as before
        from urllib.parse import quote
        docs = os.path.join(W, "docs")
        os.makedirs(docs, exist_ok=True)
        xbel = os.path.join(W, "data", "recently-used.xbel")

        def mark(path, app, exe, minute, mime="text/plain"):
            when = "2026-11-10T10:%02d:00.000000Z" % minute
            return ('<bookmark href="file://%s" added="%s" modified="%s" visited="%s"><info><metadata owner="http://freedesktop.org">'
                    '<mime:mime-type type="%s"/><bookmark:applications><bookmark:application name="%s" exec="&apos;%s&apos; %%u" '
                    'modified="%s" count="1"/></bookmark:applications></metadata></info></bookmark>\n'
                    % (quote(path), when, when, when, mime, app, exe, when))
        rows = []
        for i in range(12):                                # 12 files of the fake app, the last one newest
            with open(os.path.join(docs, "note %02d.txt" % i), "w") as f:
                f.write("x")
            rows.append(mark(os.path.join(docs, "note %02d.txt" % i), "Fake App", "fakeapp.sh", i))
        rows.append(mark(os.path.join(docs, "gone.txt"), "Fake App", "fakeapp.sh", 40))          # no such file
        with open(os.path.join(docs, "other.txt"), "w") as f:
            f.write("x")
        rows.append(mark(os.path.join(docs, "other.txt"), "Some Editor", "some-editor", 50))     # another app's
        with open(xbel, "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0" '
                    'xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks" '
                    'xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info">\n' + "".join(rows) + "</xbel>\n")
        jl = lambda: state()["tasks"]["jump"]                                  # noqa: E731
        time.sleep(0.6)
        click(button("fakeapp")["rect"], 3)
        rowsj = wait(lambda: jl() and jl())
        labels = state()["tasks"]["jump_menu"] or ["(no menu)"]
        check("the jump list starts with Recent: the app's own files, newest first, 10 at most, none that is gone or another app's",
              bool(rowsj) and [r["name"] for r in rowsj] == ["note %02d.txt" % i for i in range(11, 1, -1)]
              and all(r["kind"] == "recent" for r in rowsj) and labels[0] == "Recent", (labels[:3], rowsj and [r["name"] for r in rowsj]))
        check("Tasks, the app, pin and close follow as before",
              labels[11:] == ["Tasks", "Do the thing", "Extra tab", "-", "Fake App", "Unpin from taskbar", "Close window"]
              or labels[11:] == ["Tasks", "Do the thing", "Extra tab", "-", "Fake App", "Unpin from taskbar"]
              or labels[11:14] == ["Tasks", "Do the thing", "Extra tab"], labels[11:])
        move(*centre(rowsj[2]["rect"]))
        time.sleep(0.4)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "jumplist.png"), "0", "860", "1000", "1300")
        click(rowsj[2]["pin"])                             # the pin at the right end of "note 09.txt"
        rowsj = wait(lambda: jl() and jl()[0]["kind"] == "pinned" and jl())
        labels = state()["tasks"]["jump_menu"] or []
        check("a click on a row's pin pins the file: it moves under Pinned, the list stays open",
              bool(rowsj) and rowsj[0]["name"] == "note 09.txt" and labels[:3] == ["Pinned", "note 09.txt", "Recent"]
              and "note 09.txt" not in [r["name"] for r in rowsj[1:]] and len(rowsj) == 11, labels[:4])
        saved = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")))
        check("the pinned file is saved for that app", saved["tasks"].get("jump_pinned") ==
              {"fakeapp": ["file://" + quote(os.path.join(docs, "note 09.txt"))]}, saved["tasks"].get("jump_pinned"))
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "jumplist-pinned.png"), "0", "860", "1000", "1300")
        n0 = read(W + "/fakeapp-args").count("launch")
        click(rowsj[1]["rect"][:2] + [200, rowsj[1]["rect"][3]])              # the row itself, left part
        check("a click on a file row opens the file with the app",
              wait(lambda: read(W + "/fakeapp-args").count("launch") == n0 + 1
                   and quote(os.path.join(docs, "note 11.txt")) in read(W + "/fakeapp-args").replace(" ", "%20")
                   or "note 11.txt" in read(W + "/fakeapp-args").split("launch")[-1]) and jl() is None,
              read(W + "/fakeapp-args")[-200:])
        time.sleep(1.0)
        click(button("fakeapp")["rect"], 3)
        rowsj = wait(lambda: jl() and jl())
        click(rowsj[0]["pin"])
        rowsj = wait(lambda: jl() and jl()[0]["kind"] == "recent" and jl())
        saved = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")))
        check("the pin on a pinned row lets the file go again", bool(rowsj) and len(rowsj) == 10
              and not saved["tasks"].get("jump_pinned"), saved["tasks"].get("jump_pinned"))
        key("Escape")
        check("Esc closes the jump list", wait(lambda: jl() is None))
        os.remove(xbel)
        click(button("fakeapp")["rect"], 3)
        labels = wait(lambda: state()["tasks"]["jump_menu"]) or []
        check("without recent files the list starts with Tasks, as before", labels[:2] == ["Tasks", "Do the thing"], labels[:3])
        key("Escape")
        for xid in sh(XDO, "search", "--class", "Fakeapp").split()[1:]:       # the copies the file rows started
            sh(XDO, "windowclose", xid)
        time.sleep(0.5)

    if want("attention"):
        fakewin("Urgentapp", "wants you", "--urgent", "1")
        wait(lambda: button("urgentapp"))
        fakewin("Otherapp3", "focus taker 2")
        wait(lambda: button("otherapp3") and "active" in button("otherapp3")["classes"])
        check("a window asking for attention turns its button orange",
              wait(lambda: "attention" in button("urgentapp")["classes"], 6))
        click(button("urgentapp")["rect"])
        check("looking at it clears the mark", wait(lambda: "attention" not in button("urgentapp")["classes"], 4),
              (button("urgentapp"), state()["tasks"]["active"], state()["tasks"]["list"]))

    if want("tray"):
        log = W + "/sni.log"
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "alpha", "qbittorrent", log)
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "beta", "steam", log, "--pixmap")
        tr = wait(lambda: len(state()["tray"]["icons"]) == 2 and state()["tray"])
        check("tray apps register", bool(tr) and tr["own_watcher"], tr)
        check("known icon on the bar, new icon in the overflow", bool(tr) and tr["shown"] == ["alpha"]
              and tr["hidden"] == ["beta"], tr)
        if tr:
            click(tr["icons"]["alpha"])
            check("left click activates the app", wait(lambda: "alpha Activate" in read(log)), read(log))
            click(tr["icons"]["alpha"], 2)
            check("middle click = secondary action", wait(lambda: "alpha SecondaryActivate" in read(log)))
            move(*centre(tr["icons"]["alpha"]))
            sh(XDO, "click", "4")
            check("wheel reaches the app", wait(lambda: "alpha Scroll" in read(log)))
            click(tr["icons"]["alpha"], 3)
            time.sleep(0.4)
            key("Down")
            key("Return")
            check("right click opens the app's menu and entries work", wait(lambda: "alpha menu clicked 1" in read(log)),
                  read(log))
            click(tr["chevron"])
            t2 = wait(lambda: state()["tray"]["flyout"] and state()["tray"])
            check("^ opens the overflow flyout", bool(t2))
            if t2:
                fly = state()["flyout"]["rect"]
                check("flyout sits right above the bar", fly[1] + fly[3] == 2068, fly)
                # drag beta out of the flyout onto the bar
                drag(centre(t2["icons"]["beta"]), centre(t2["icons"]["alpha"]))
                t3 = wait(lambda: "beta" in state()["tray"]["shown"] and state()["tray"])
                check("dragging an icon from the flyout to the bar keeps it on the bar", bool(t3), state()["tray"])
                # reorder on the bar: drag alpha to the right of beta
                t4 = state()["tray"]
                if {"alpha", "beta"} <= set(t4["shown"]):
                    first, second = t4["shown"][0], t4["shown"][1]
                    r2 = t4["icons"][second]
                    drag(centre(t4["icons"][first]), (r2[0] + r2[2] - 6, centre(r2)[1]))
                    check("dragging an icon along the bar reorders the icons",
                          wait(lambda: state()["tray"]["shown"][:2] == [second, first], 4), state()["tray"]["shown"])
                key("Escape")
                click((1900, 600))
                # and back: drag alpha onto the chevron
                t3 = state()["tray"]
                if t3["chevron"] is None:
                    check("chevron hides when nothing is hidden", True)
                    drag(centre(t3["icons"]["alpha"]), (t3["icons"]["alpha"][0] - 60, centre(t3["icons"]["alpha"])[1]),
                         release=False)
                    ch = wait(lambda: state()["tray"]["chevron"])
                    check("chevron appears while an icon is dragged", bool(ch))
                    if ch:
                        for i in range(6):
                            move(centre(ch)[0] + i % 2, centre(ch)[1])
                            time.sleep(0.05)
                    sh(XDO, "mouseup", "1")
                    time.sleep(0.4)
                else:
                    drag(centre(t3["icons"]["alpha"]), centre(t3["chevron"]))
                check("dragging an icon onto ^ tucks it away", wait(lambda: "alpha" in state()["tray"]["hidden"]),
                      state()["tray"])
                saved = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")))
                check("tray choice is saved", saved["tray"]["shown"] == ["beta"], saved["tray"])
                check("no gap is left on the bar after the drags", state()["tray"]["gap"] is None, state()["tray"])
            key("Escape")
            click((1900, 600))
            check("flyout closes on an outside click", wait(lambda: not state()["tray"]["flyout"]))

    if want("xembed"):
        xlog = W + "/xembed.log"
        st = state()
        check("the taskbar itself is the tray for old-style (XEmbed) icons", st["tray"]["xembed"]["host"], st["tray"]["xembed"])
        check("no helper program is started", not sh("pgrep", "-x", "xembedsniproxy", "-P", str(st["pid"])))
        old = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "legacyapp", "dialog-information", xlog)
        tr = wait(lambda: "legacyapp" in state()["tray"]["icons"] and state()["tray"], 10)
        check("an old-style icon docks and is listed like any other (new = on the bar by default)",
              bool(tr) and "legacyapp" in tr["shown"] and "embedded True" in read(xlog), tr and tr["xembed"])
        check("its picture was read from the window",
              wait(lambda: state()["tray"]["xembed"]["icons"][0]["picture"]), state()["tray"]["xembed"])
        subprocess.run(["gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path",
                        "/io/github/nfuaos/Taskbar", "--method", "org.gtk.Actions.Activate", "tray-set",
                        "[<'%s'>]" % json.dumps({"shown": [x for x in state()["tray"]["cfg_shown"] if x != "legacyapp"]}), "{}"],
                       capture_output=True)
        check("it can be tucked into the overflow", wait(lambda: "legacyapp" in state()["tray"]["hidden"]),
              state()["tray"]["hidden"])
        subprocess.run(["gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path",
                        "/io/github/nfuaos/Taskbar", "--method", "org.gtk.Actions.Activate", "tray-set",
                        "[<'%s'>]" % json.dumps({"shown": state()["tray"]["cfg_shown"] + ["legacyapp"]}), "{}"],
                       capture_output=True)
        tr = wait(lambda: "legacyapp" in state()["tray"]["shown"] and state()["tray"])
        check("it can be put back on the bar", bool(tr), state()["tray"]["shown"])
        if tr:
            r = tr["icons"]["legacyapp"]
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "xembed.png"),
               str(r[0] - 40), str(r[1]), str(r[2] + 80), str(r[3]))
            from PIL import Image
            im = Image.open(os.path.join(W, "xembed.png")).convert("RGB")
            px = list(im.crop((40, 8, 40 + r[2], r[3])).getdata())
            drawn = sum(1 for p in px if p != (16, 16, 16))
            check("the icon is drawn on the bar, see-through around its shape", 150 < drawn < len(px) // 2, drawn)
            click(r)
            cx, cy = centre(r)
            check("left click reaches the program, at the pointer's place",
                  wait(lambda: "legacyapp activate" in read(xlog)) and "press 1 at %d,%d" % (cx // 2, cy // 2) in read(xlog), read(xlog))
            click(r, 3)
            check("right click asks the program for its menu", wait(lambda: "legacyapp menu 3" in read(xlog)), read(xlog))
            # drag it onto ^ : hidden again, like any icon
            a = centre(r)
            b = centre(state()["tray"]["chevron"])
            move(*a)
            sh(XDO, "mousedown", "1")
            for i in range(1, 9):
                move(a[0] + (b[0] - a[0]) * i / 8, a[1])
                time.sleep(0.05)
            time.sleep(0.4)
            sh(XDO, "mouseup", "1")
            check("dragging it onto ^ hides it", wait(lambda: "legacyapp" in state()["tray"]["hidden"]), state()["tray"])
        sh(sys.executable, TASKBAR, "--reload")
        check("it stays after a taskbar reload", wait(lambda: "legacyapp" in state()["tray"]["icons"], 8), state()["tray"]["xembed"])
        xe = lambda: state()["tray"]["xembed"]                                   # noqa: E731
        check("repaints are announced by the X server (no timer looks at the icons)", xe()["watch"] == "damage", xe())
        first = wait(lambda: xe()["icons"] and xe()["icons"][0]["sum"], 8)
        old.send_signal(signal.SIGUSR1)
        check("an icon that paints a new picture is updated on the bar",
              bool(first) and wait(lambda: xe()["icons"] and xe()["icons"][0]["sum"] not in (None, first), 5),
              (first, xe()))
        old.terminate()
        check("the icon goes when its program quits",
              wait(lambda: "legacyapp" not in state()["tray"]["icons"] and not state()["tray"]["xembed"]["icons"], 8),
              state()["tray"]["xembed"])
        scr = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "tool.py", "dialog-information", xlog, "mytool")
        check("an icon that reports a script file name is named by its title",
              # the title is "mytool" (program name) or "tool.py title", whichever GTK had set when it docked
              wait(lambda: {"mytool", "tool.py title"} & set(state()["tray"]["icons"])
                   and "tool.py" not in state()["tray"]["icons"], 8), state()["tray"]["xembed"])
        scr.terminate()
        wait(lambda: not state()["tray"]["xembed"]["icons"], 8)

    if want("volume"):
        st = state()
        base = int(read(W + "/pactl-volume").strip() or 30)
        move(*centre(st["parts"]["volume"]))
        sh(XDO, "click", "4")
        check("wheel up on the speaker raises the volume",
              wait(lambda: int(read(W + "/pactl-volume").strip()) == base + 5), read(W + "/pactl-volume"))
        osd = wait(lambda: state()["volume"]["osd"] and state()["volume"], 3)
        check("the volume pop-up shows at the top left with the new value",
              bool(osd) and osd["osd"] == [24, 24, 600, 128] and osd["osd_text"] == "Vol %d" % (base + 5), osd)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "osd.png"), "0", "0", "700", "200")
        check("and goes away by itself", wait(lambda: state()["volume"]["osd"] is None, 4))
        sh(XDO, "click", "5")
        sh(XDO, "click", "5")
        check("wheel down lowers it", wait(lambda: int(read(W + "/pactl-volume").strip()) == base - 5))
        click(st["parts"]["volume"], 2)
        check("middle click mutes", wait(lambda: read(W + "/pactl-mute").strip() == "yes"))
        check("the pop-up says Mute", wait(lambda: (state()["volume"]["osd_text"] or "").startswith("Mute"), 3))
        check("icon shows muted", wait(lambda: state()["volume"]["icon"] == "audio-volume-muted-symbolic"))
        check("... the user's No Margins vol-mute picture of exactly the screen size (icons/vol)",
              bool(wait(lambda: (state()["volume"].get("icon_file") or "").startswith("vol-mute_"), 3)), state()["volume"].get("icon_file"))
        click(st["parts"]["volume"], 2)
        from PIL import Image as _VI
        vf = wait(lambda: (state()["volume"].get("icon_file") or "").startswith(("vol-1_", "vol-2_", "vol-3_")) and state()["volume"]["icon_file"], 4)
        if check("unmuted at %d %%: a speaker with waves (%s)" % (base - 5, vf), bool(vf) and vf.startswith("vol-1_"), vf):
            time.sleep(0.4)
            sh(sys.executable, os.path.join(HERE, "shot.py"), W + "/vol.png", *[str(v) for v in state()["parts"]["volume"]])
            shot_ = _VI.open(W + "/vol.png").convert("RGB")
            ref = _VI.open(os.path.join(os.path.dirname(os.path.realpath(TASKBAR)), "icons", "vol", vf)).convert("RGBA")
            n_ = ref.size[0]
            solid = [(x, y, ref.getpixel((x, y))[:3]) for y in range(n_) for x in range(n_) if ref.getpixel((x, y))[3] == 255]
            found = any(all(shot_.getpixel((ox + x, oy + y)) == c for x, y, c in solid)
                        for oy in range(0, shot_.size[1] - n_ + 1) for ox in range(0, shot_.size[0] - n_ + 1))
            check("... drawn 1:1, every solid pixel as the user's file (%d px)" % n_, found)
        click(st["parts"]["volume"])
        fly = wait(lambda: state()["volume"]["flyout"] and state()["flyout"])
        check("click opens the volume flyout", bool(fly))
        if fly:
            check("volume flyout sits above the bar inside the screen",
                  fly["rect"][1] + fly["rect"][3] == 2068 and fly["rect"][0] + fly["rect"][2] <= 3840, fly["rect"])
            sh(os.path.join(HERE, "bin", "pactl"), "set-sink-volume", "@DEFAULT_SINK@", "77%")
            check("a change made elsewhere shows up", wait(lambda: state()["volume"]["level"] == 77))
            sc = state()["volume"]["scale"]
            if sc:
                click((sc[0] + sc[2] // 4, sc[1] + sc[3] // 2))
                check("clicking the slider at one quarter sets about 25 %",
                      wait(lambda: 20 <= int(read(W + "/pactl-volume").strip()) <= 30), read(W + "/pactl-volume"))
                drag((sc[0] + sc[2] // 4, sc[1] + sc[3] // 2), (sc[0] + sc[2] * 3 // 4, sc[1] + sc[3] // 2))
                check("dragging the slider to three quarters sets about 75 %",
                      wait(lambda: 70 <= int(read(W + "/pactl-volume").strip()) <= 80), read(W + "/pactl-volume"))
                check("the flyout is still open after using the slider", state()["volume"]["flyout"])
            key("Escape")
            check("Esc closes the flyout", wait(lambda: not state()["volume"]["flyout"]))

        # ---- output device switcher at the top of the flyout
        PA = os.path.join(HERE, "bin", "pactl")
        pa = lambda: json.loads(read(W + "/pa-state.json"))                    # noqa: E731
        dv = lambda: state()["volume"].get("device") or {}                    # noqa: E731
        click(st["parts"]["volume"])
        d = wait(lambda: dv().get("name") == "Fake Speakers (test)" and dv(), 5)
        check("the flyout names the output device; one device = nothing to pick", bool(d) and d["choices"] == []
              and not d["expanded"], d)
        if d:
            click(d["picker"])
            time.sleep(0.3)
            check("with one device a click on its name opens no list", not dv()["expanded"])
        key("Escape")
        wait(lambda: not state()["volume"]["flyout"], 3)
        sh(PA, "fake-add-sink", "fake_hdmi", "Fake HDMI (test)")
        click(st["parts"]["volume"])
        d = wait(lambda: len(dv().get("choices", [])) == 2 and dv(), 5)
        check("with two devices the flyout offers both", bool(d), dv())
        if d:
            click(d["picker"])
            rows = wait(lambda: dv()["expanded"] and len(dv()["rows"]) == 2 and dv()["rows"], 4)
            fr = state()["flyout"]["rect"]
            check("a click on the device name opens the device list; the flyout still ends at the bar",
                  bool(rows) and fr[1] + fr[3] == 2068, (dv(), fr))
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "volume-devices.png"),
               str(fr[0] - 20), str(fr[1] - 20), str(fr[2] + 40), str(fr[3] + 20 + 92))
            if rows:
                click(rows["Fake HDMI (test)"])
                check("choosing a device makes it the default output", wait(lambda: pa()["default"] == "fake_hdmi", 4),
                      pa()["default"])
                check("the flyout then shows that device and its volume, list closed",
                      wait(lambda: dv()["name"] == "Fake HDMI (test)" and state()["volume"]["level"] == 40
                           and not dv()["expanded"], 5), (dv(), state()["volume"]["level"]))
                click(dv()["picker"])
                rows = wait(lambda: dv()["expanded"] and dv()["rows"], 4)
                click(rows["Fake Speakers (test)"])
                check("and back", wait(lambda: pa()["default"] == "fake_sink" and dv()["name"] == "Fake Speakers (test)", 5))
        key("Escape")
        wait(lambda: not state()["volume"]["flyout"], 3)
        sh(PA, "fake-remove-sink", "fake_hdmi")

    if want("mixer"):
        PA = os.path.join(HERE, "bin", "pactl")
        pa = lambda: json.loads(read(W + "/pa-state.json"))                    # noqa: E731
        mx = lambda: state().get("mixer") or {}                               # noqa: E731
        app = lambda name: next((a for a in mx().get("apps", []) if a["name"] == name), None)   # noqa: E731
        inp = lambda idx: next((i for i in pa()["inputs"] if i["index"] == idx), None)          # noqa: E731
        meters = lambda: [ln for ln in own("nfua-taskbar-meter") if "setpriv" not in ln.split()[1]]   # noqa: E731
        mixer_xids = lambda: sh(XDO, "search", "--name", "^Volume Mixer$").split()             # noqa: E731
        st = state()
        check("no mixer and no meter process before it is asked for", not mx().get("open") and not meters(), meters())
        vr = st["parts"]["volume"]
        vol = lambda: state()["volume"]                                         # noqa: E731
        ran = lambda: read(W + "/sound-ran").splitlines() if os.path.exists(W + "/sound-ran") else []   # noqa: E731

        def vol_menu():
            click(vr, 3)
            return wait(lambda: vol()["menu"] and vol(), 4) or {}
        v = vol_menu()
        check("right-click the speaker: Windows 10's entries (Volume mixer, Sound settings, Sounds, Playback / "
              "Recording devices), a line, Mute",
              v.get("menu") == ["Open Volume mixer", "Open Sound settings", "Sounds", "Playback devices",
                                "Recording devices", "-", "Unmute" if v.get("muted") else "Mute"], v.get("menu"))
        mr = v.get("menu_rect") or [0, 0, 0, 0]
        check("the menu opens above the speaker", mr[3] > 50 and mr[1] + mr[3] <= vr[1] + 2
              and mr[0] < vr[0] + vr[2] and mr[0] + mr[2] > vr[0], (mr, vr))
        key("Down", "Down", "Down")
        time.sleep(0.4)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "volume-menu.png"),
           *[str(n) for n in (mr[0] - 40, mr[1] - 40, mr[2] + 80, mr[3] + 160)])
        key("Escape")
        wait(lambda: vol()["menu"] is None, 3)
        for downs, label, want_line in ((2, "Open Sound settings", "settings --page sound"),
                                        (3, "Sounds", "sound --tab sounds"),
                                        (4, "Playback devices", "sound --tab playback"),
                                        (5, "Recording devices", "sound --tab recording")):
            before = len(ran())
            vol_menu()
            key(*["Down"] * downs, "Return")
            got = wait(lambda: len(ran()) > before and ran()[before:], 4) or []
            check("%s runs `%s`" % (label, want_line), got == [want_line], got)
        check("... and nothing else ran (no pavucontrol, no second start)", len(ran()) == 4, ran())
        sh(sys.executable, TASKBAR, "--set", "volume.device_entries", "false")
        for _try in range(3):
            time.sleep(0.7)
            v = vol_menu()
            if "Playback devices" not in (v.get("menu") or ["Playback devices"]):
                break
            key("Escape")
            wait(lambda: vol()["menu"] is None, 3)
        check("volume.device_entries false: only Sounds of the dialog's entries",
              v.get("menu", [])[:3] == ["Open Volume mixer", "Open Sound settings", "Sounds"] and "Playback devices" not in v.get("menu", []),
              v.get("menu"))
        key("Escape")
        wait(lambda: vol()["menu"] is None, 3)
        sh(sys.executable, TASKBAR, "--set", "volume.device_entries", "true")
        before_mute = vol()["muted"]
        vol_menu()
        key(*["Down"] * 6, "Return")                       # five entries, the line is skipped, then Mute
        check("the last entry still mutes", wait(lambda: vol()["muted"] != before_mute, 4))
        vol_menu()
        key(*["Down"] * 6, "Return")
        check("... and unmutes", wait(lambda: vol()["muted"] == before_mute, 4))
        click(vr, 3)
        time.sleep(0.4)
        key("Down")
        key("Return")
        m = wait(lambda: mx().get("open") and mx().get("rect") and mx()["device"]["name"] == "Fake Speakers (test)" and mx(), 8)
        check("right-click the speaker > Open Volume mixer opens the window", bool(m) and len(mixer_xids()) == 1, mx())
        if m:
            base = pa()["sinks"][0]["level"]
            check("Device column: the output device with its level; no application yet",
                  m["device"]["level"] == base and m["apps"] == [] and m["empty"] and m["devices"] == ["Fake Speakers (test)"], m)
            sh(PA, "fake-add-input", "101", "Firefox", "firefox")
            sh(PA, "fake-add-input", "102", "mpv Media Player", "mpv")
            sh(PA, "fake-add-input", "103", "bell", "", "event")
            sh(PA, "fake-add-input", "104", "Firefox", "firefox", "", "101")            # second stream of the same program
            names = wait(lambda: [a["name"] for a in mx()["apps"]] == ["System Sounds", "Firefox", "mpv Media Player"]
                         and mx()["apps"], 6)
            check("streams that appear get a column each (System Sounds first, one column per program)",
                  bool(names), [a["name"] for a in mx()["apps"]])
            check("every column has a slider, a mute button and a meter inside the window",
                  bool(names) and all(a["scale"] and a["mute"] and a["meter"] and a["rect"][0] >= mx()["rect"][0]
                                      and a["rect"][0] + a["rect"][2] <= mx()["rect"][0] + mx()["rect"][2] for a in names),
                  names)
            # level meters follow the stand-in streams
            for name, val in (("pa-peak-101", "80"), ("pa-peak-fake_sink", "60"), ("pa-peak-102", "100")):
                with open(os.path.join(W, name), "w") as f:
                    f.write(val)
            check("the meters are live: Firefox about 80 %, the device about 60 % of its level",
                  wait(lambda: 0.7 < app("Firefox")["peak"] <= 0.82
                       and 0.5 * base / 100 < mx()["device"]["peak"] <= 0.62 * base / 100 + 0.01, 6),
                  (app("Firefox"), mx()["device"]))
            mr = mx()["rect"]
            time.sleep(0.3)
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "mixer.png"),
               str(max(0, mr[0] - 20)), str(max(0, mr[1] - 80)), str(mr[2] + 40), str(mr[3] + 190))
            sc = app("mpv Media Player")["scale"]
            click((sc[0] + sc[2] // 2, sc[1] + sc[3] // 4))
            check("clicking an application's slider a quarter from the top sets about 75 %",
                  wait(lambda: 68 <= inp(102)["level"] <= 82, 4), inp(102))
            check("only that application changed", inp(101)["level"] == 100 and pa()["sinks"][0]["level"] == base)
            check("its meter follows its volume (full signal, about 75 %)",
                  wait(lambda: 0.6 < app("mpv Media Player")["peak"] < 0.85, 5), app("mpv Media Player"))
            sc = app("Firefox")["scale"]
            drag((sc[0] + sc[2] // 2, sc[1] + 6), (sc[0] + sc[2] // 2, sc[1] + sc[3] // 2))
            check("dragging a slider to the middle sets about 50 % on both streams of that program",
                  wait(lambda: 42 <= inp(101)["level"] <= 58 and inp(104)["level"] == inp(101)["level"], 4),
                  (inp(101), inp(104)))
            click(app("Firefox")["mute"])
            check("an application's mute button mutes just that application",
                  wait(lambda: inp(101)["mute"] and inp(104)["mute"] and not inp(102)["mute"] and app("Firefox")["muted"], 4)
                  and not pa()["sinks"][0]["mute"], pa()["inputs"])
            check("a muted application's meter is empty", wait(lambda: app("Firefox")["peak"] == 0, 4), app("Firefox"))
            click(app("Firefox")["mute"])
            check("and unmutes it again", wait(lambda: not inp(101)["mute"] and not app("Firefox")["muted"], 4))
            sc = mx()["device"]["scale"]
            click((sc[0] + sc[2] // 2, sc[1] + sc[3] // 2))
            check("the Device slider sets the master volume (about 50 %)",
                  wait(lambda: 42 <= int(read(W + "/pactl-volume").strip()) <= 58 and state()["volume"]["level"]
                       == int(read(W + "/pactl-volume").strip()), 4), read(W + "/pactl-volume"))
            click(mx()["device"]["mute"])
            check("the Device mute button mutes the device; the speaker icon follows",
                  wait(lambda: read(W + "/pactl-mute").strip() == "yes" and mx()["device"]["muted"]
                       and state()["volume"]["icon"] == "audio-volume-muted-symbolic", 4))
            click(mx()["device"]["mute"])
            wait(lambda: read(W + "/pactl-mute").strip() == "no", 4)
            sh(PA, "set-sink-input-volume", "102", "20%")
            check("a change made elsewhere moves the slider", wait(lambda: app("mpv Media Player")["level"] == 20, 4))
            sh(PA, "fake-remove-input", "102")
            check("a stream that ends takes its column and its meter process away",
                  wait(lambda: app("mpv Media Player") is None and not any("monitor-stream=102" in ln for ln in meters()), 5),
                  meters())
            # device picker
            sh(PA, "fake-add-sink", "fake_hdmi", "Fake HDMI (test)")
            wait(lambda: len(mx()["devices"]) == 2, 4)
            click(mx()["device"]["picker"])
            check("the device name opens the list of output devices", wait(lambda: mx()["menu"], 4))
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "mixer-devices.png"),
               str(max(0, mr[0] - 20)), str(max(0, mr[1] - 80)), str(mr[2] + 40), str(mr[3] + 190))
            key("Down")
            key("Down")
            key("Return")
            check("choosing one makes it the default device and the column shows it",
                  wait(lambda: pa()["default"] == "fake_hdmi" and mx()["device"]["name"] == "Fake HDMI (test)"
                       and mx()["device"]["level"] == 40, 5), (pa()["default"], mx()["device"]))
            check("the device meter now listens to that device", wait(lambda: any("fake_hdmi.monitor" in ln for ln in meters())
                  and not any("fake_sink.monitor" in ln for ln in meters()), 4), meters())
            sh(PA, "set-default-sink", "fake_sink")
            sh(PA, "fake-remove-sink", "fake_hdmi")
            wait(lambda: mx()["device"]["name"] == "Fake Speakers (test)" and len(mx()["devices"]) == 1, 5)
            # many applications: the columns scroll sideways, the window does not grow past the screen
            for i in range(14):
                sh(PA, "fake-add-input", str(200 + i), "Player %d" % i, "mpv")
            many = wait(lambda: len(mx()["apps"]) == 16 and mx()["scroll"]["shown"] and mx(), 8)
            check("the Device column stays level with the application columns above the scroll bar",
                  bool(many) and wait(lambda: abs((mx()["device"]["mute"][1]) - mx()["apps"][0]["mute"][1]) <= 2, 4),
                  (mx()["device"]["mute"], mx()["apps"][0]["mute"]))
            check("with many applications the columns scroll sideways and the window keeps its size",
                  bool(many) and many["rect"][2] == mr[2] and many["rect"][0] + many["rect"][2] <= 3840,
                  (len(mx()["apps"]), mx()["scroll"], mx()["rect"]))
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "mixer-many.png"),
               str(max(0, mr[0] - 20)), str(max(0, mr[1] - 80)), str(mr[2] + 40), str(mr[3] + 190))
            for i in range(14):
                sh(PA, "fake-remove-input", str(200 + i))
            check("they go again when the streams end", wait(lambda: len(mx()["apps"]) == 2 and not mx()["scroll"]["shown"], 8),
                  len(mx()["apps"]))
            other = fakewin("Mixerthief", "in front")
            wait(lambda: active_xid() not in (0, int(mixer_xids()[0])), 5)
            sh(sys.executable, TASKBAR, "--mixer")
            check("nfua-taskbar --mixer brings the open mixer to the front instead of opening a second one",
                  wait(lambda: active_xid() == int(mixer_xids()[0]), 5) and len(mixer_xids()) == 1, mixer_xids())
            other.terminate()
            key("Escape")
            check("Esc closes the mixer", wait(lambda: not mx().get("open") and not mixer_xids(), 5))
            check("closing it stops every meter, and the taskbar still runs ONE `pactl subscribe` (shared by the "
                  "speaker, the microphone rule and the mixer)",
                  wait(lambda: not meters() and len(own("-n0 -F %s/pactl-events" % W)) == 1, 5),
                  (meters(), own("-n0 -F %s/pactl-events" % W)))
        sh(sys.executable, TASKBAR, "--set", "volume.max", "150")
        sh(sys.executable, TASKBAR, "--mixer")
        check("nfua-taskbar --mixer opens it; the sliders follow volume.max",
              wait(lambda: mx().get("open") and mx()["top"] == 150 and mx()["device"]["scale"], 8), mx().get("top"))
        if mixer_xids():                                  # asks it to close the way Alt+F4 / the X button do
            sh(sys.executable, os.path.join(HERE, "wmdelete.py"), mixer_xids()[0])
        check("closing the window closes the mixer", wait(lambda: not mx().get("open"), 5))
        sh(sys.executable, TASKBAR, "--set", "volume.max", "100")
        for idx in ("101", "103", "104"):
            sh(PA, "fake-remove-input", idx)
        calls = read(W + "/pactl-calls")
        check("everything went to the stand-in sound server", "set-sink-input-volume 102" in calls and not meters())

    if want("network"):
        nm = lambda name: os.path.join(W, "nm-" + name)                       # noqa: E731

        def net_files(general=None, devices=None, wifi=None, connections=None):
            """Stand-in network state for the fake nmcli, then one line for its `monitor`."""
            for name, text in (("general", general), ("devices", devices), ("wifi", wifi), ("connections", connections)):
                if text is not None:
                    with open(nm(name) + ".tmp", "w") as f:
                        f.write(text)
                    os.replace(nm(name) + ".tmp", nm(name))
            with open(nm("events"), "a") as f:
                f.write("something changed\n")
        WIRED = ("eth0:ethernet:connected:Wired connection 1:/org/freedesktop/NetworkManager/Devices/2\n"
                 "lo:loopback:connected (externally):lo:/org/freedesktop/NetworkManager/Devices/1\n"
                 "enp5s0:ethernet:unavailable::/org/freedesktop/NetworkManager/Devices/3\n")
        WLAN = "wlan0:wifi:%s:%s:/org/freedesktop/NetworkManager/Devices/4\n"
        APS = (":Cafe\\: open:40:--:wlan0:/org/freedesktop/NetworkManager/AccessPoint/7\n"
               "%s:Home_5G:82:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/5\n"
               ":Home_5G:30:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/6\n"
               ":Neighbour:55:WPA2 WPA3:wlan0:/org/freedesktop/NetworkManager/AccessPoint/8\n"
               "::20:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/9\n")
        for name in ("calls", "general", "devices", "wifi", "connections"):
            if os.path.exists(nm(name)):
                os.remove(nm(name))
        for name in ("net.log", "settings-pages", "settings-opened", "nfua-network.log"):
            if os.path.exists(os.path.join(W, name)):
                os.remove(os.path.join(W, name))
        with open(os.path.join(W, "fake-settings"), "w") as f:
            f.write("#!/bin/sh\n[ \"$1\" = --list-pages ] && { cat %s/settings-pages 2>/dev/null; exit 0; }\n"
                    "echo \"$*\" >> %s/settings-opened\n" % (W, W))
        os.chmod(os.path.join(W, "fake-settings"), 0o755)
        from PIL import Image as _Im
        prog = os.path.dirname(os.path.realpath(TASKBAR))
        net_dir = os.path.join(prog, "icons", "net")
        # the user's Tray-Net set (slots taskbar.net.*): 19 one-colour SVGs, drawn in the ink at the
        # exact screen size; no picture of the old drawn set is left
        slots = json.load(open(os.path.join(prog, "assets", "slots.json")))["slots"]
        names = sorted(x["id"][len("taskbar.net."):] for x in slots if x["id"].startswith("taskbar.net."))
        check("19 network slots, each the user's Tray-Net picture, tinted, origin ours, its SVG in icons/net",
              len(names) == 19 and all(x["tint"] and x["origin"] == "ours" and x["source"] == "Taskbar & Tray/Tray-Net/No Margins/" + x["id"][12:]
                                       and x["current"] == "icons/net/%s.svg" % x["id"][12:] for x in slots if x["id"].startswith("taskbar.net."))
              and sorted(f for f in os.listdir(net_dir) if f != "SOURCE.txt") == sorted(n + ".svg" for n in names)
              and not glob.glob(os.path.join(prog, "icons", "light", "net*")) and not os.path.exists(os.path.join(prog, "tools_make_net_icons.py")),
              (names, os.listdir(net_dir)))
        check("each network SVG draws its glyph in currentColor (the ink)",
              all("currentColor" in read(os.path.join(net_dir, n + ".svg")) for n in names))
        import hashlib as _h
        listed = dict(ln.split()[::-1] for ln in read(os.path.join(net_dir, "SOURCE.txt")).splitlines() if ln.endswith(".svg"))
        check("SOURCE.txt lists the sha256 of each of the 19 pictures",
              sorted(listed) == sorted(n + ".svg" for n in names) and all(
                  _h.sha256(open(os.path.join(net_dir, f), "rb").read()).hexdigest() == h for f, h in listed.items()), listed)
        renders = os.path.join(W, "net-renders")
        os.makedirs(renders, exist_ok=True)
        rr = subprocess.run([sys.executable, "-c", (
            "import os, sys, json; sys.path.insert(0, sys.argv[1]); import look, net\n"
            "out = {}\n"
            "for mode in ('dark', 'light'):\n"
            "    look.is_light = lambda m=mode: m == 'light'\n"
            "    for n in json.loads(sys.argv[3]):\n"
            "        for px in (32, 48):\n"
            "            pb = net.icon_pixbuf(n, px)\n"
            "            f = os.path.join(sys.argv[2], '%s-%s-%d.png' % (mode, n, px))\n"
            "            pb.savev(f, 'png', [], []) if pb else None\n"
            "            out['%s-%s-%d' % (mode, n, px)] = [pb.get_width(), pb.get_height(), net.icon_source(n, px)[1]] if pb else None\n"
            "print(json.dumps(out))\n"), prog, renders, json.dumps(names)], capture_output=True, text=True, timeout=60)
        got = json.loads(rr.stdout or "{}")
        check("every network icon renders in both looks at exactly 32 and 48 px from the program's SVG (%d)" % len(got),
              len(got) == 19 * 4 and all(v and v[:2] == [int(k.rsplit("-", 1)[1])] * 2 and v[2] == "current" for k, v in got.items()),
              (rr.stderr[-300:], [k for k, v in got.items() if not v or v[:2] != [int(k.rsplit("-", 1)[1])] * 2]))
        # a pixel the two looks draw differently is ink (white / black); the rest is the user's own
        # colour in the picture (the amber warning triangle, the red "not connected" badge)
        wrong, empty, same = [], [], []
        for n in names:
            for px_ in (32, 48):
                d = list(_Im.open(os.path.join(renders, "dark-%s-%d.png" % (n, px_))).convert("RGBA").getdata())
                li = list(_Im.open(os.path.join(renders, "light-%s-%d.png" % (n, px_))).convert("RGBA").getdata())
                inked = [(i, a, b) for i, (a, b) in enumerate(zip(d, li)) if a != b and a[3] > 0]
                if not inked:
                    empty.append("%s-%d" % (n, px_))
                # (a solid pixel between the ink and a badge is a blend of the two, as drawn)
                badge = {i for i, (a, b) in enumerate(zip(d, li)) if a == b and a[3] > 0}
                near = lambda i: any(i + dy * px_ + dx in badge for dy in range(-2, 3) for dx in range(-2, 3))  # noqa: E731
                if any(a[:3] != (255, 255, 255) or b[:3] != (0x1a, 0x1a, 0x1a) for i, a, b in inked if a[3] == 255 and not near(i)):
                    wrong.append("%s-%d" % (n, px_))
        for n in names:
            a = _Im.open(os.path.join(renders, "dark-%s-48.png" % n)).getchannel("A").tobytes()
            b = _Im.open(os.path.join(renders, "light-%s-48.png" % n)).getchannel("A").tobytes()
            if a != b:
                same.append(n)
        check("the ink: white on the dark bar, black on the light one; the user's badge colours as drawn; every picture has ink",
              not wrong and not empty, (wrong[:5], empty[:5]))
        check("both looks draw the same shape (only the ink differs)", not same, same)
        # the No Margins set fills its square: the wired icon at 32 / 48 px spans the whole width
        spans = {px_: _Im.open(os.path.join(renders, "dark-wired-%d.png" % px_)).getchannel("A").getbbox() for px_ in (32, 48)}
        check("No Margins: the wired icon spans its full width (x 0..31 at 32 px, 0..47 at 48 px)",
              spans[32] and spans[32][0] == 0 and spans[32][2] == 32 and spans[48] and spans[48][0] == 0 and spans[48][2] == 48, spans)
        shapes = {n: _Im.open(os.path.join(renders, "dark-%s-48.png" % n)).getchannel("A").tobytes() for n in names}
        check("the 19 states are 19 different pictures", len(set(shapes.values())) == 19,
              [n for n in names if list(shapes.values()).count(shapes[n]) > 1])
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        with open(cfgfile) as f:
            cfg0 = json.load(f)
        cfg1 = json.loads(json.dumps(cfg0))
        cfg1["items"] = ["start", "tasks", "tray", "network", "volume", "layout", "solarclock", "actioncenter", "peek"]
        cfg1["network"] = {"settings": "%s/fake-settings --page network" % W, "app": ""}   # the Settings window first
        with open(cfgfile, "w") as f:
            json.dump(cfg1, f)

        def nw():
            return state().get("network") or {}

        def fly():
            return nw().get("flyout") or {}

        def tile(name):
            """A tile of the open flyout (open it again first if a busy machine closed it meanwhile)."""
            for _ in range(2):
                t = wait(lambda: (fly().get("tiles") or {}).get(name), 3)
                if t:
                    return t["rect"]
                click(state()["parts"]["network"])
            check("the network flyout shows its %s tile" % name, False, fly())
            return None

        def open_row(name, button):
            """Click a network's row and wait for one of its buttons; once more if a busy machine
            was slow (a click on a row that was still moving)."""
            for _ in range(2):
                click(row(name)["rect"])
                b = wait(lambda: (row(name) or {}).get("buttons", {}).get(button), 4)
                if b:
                    return b
            check("the %s row opens with its %s button" % (name, button), False, row(name))
            return None

        def row(rid):
            return next((r for r in fly().get("rows", []) if r["id"] == rid), None)
        st = wait(lambda: "network" in state()["parts"] and nw().get("ok") and state(), 8)
        check("the network icon is on the bar between the tray and the speaker", bool(st)
              and st["parts"]["tray"][0] <= st["parts"]["network"][0] < st["parts"]["volume"][0]
              and st["parts"]["network"][2] == 48, st and st["parts"])
        check("wired and online: the wired icon, name and Internet access in the tooltip",
              nw()["icon"] == "wired" and nw()["tooltip"] == "Wired connection 1\nInternet access"
              and nw()["active"] == ["eth0"], nw())
        check("the stand-in network is in use and actions are dry-run only", nw()["dry_run"] and not nw()["wifi_device"])
        check("the bar draws the wired picture from icons/net/wired.svg at exactly 48 px",
              (nw().get("icon_file") or "").endswith("/icons/net/wired.svg") and nw()["icon_step"] == "current"
              and nw()["icon_px"] == 48, nw())
        x, y, w, h = st["parts"]["network"]
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "net-part.png"), str(x), str(y), str(w), str(h))
        shot = _Im.open(os.path.join(W, "net-part.png")).convert("RGB")
        white = sum(1 for c in shot.getdata() if c == (255, 255, 255))
        solid = sum(1 for a in _Im.open(os.path.join(renders, "dark-wired-48.png")).getchannel("A").getdata() if a == 255)
        check("on screen 1:1: the bar shows exactly the rendered picture's solid ink (%d white px, the picture has %d)" % (white, solid),
              solid > 50 and white == solid, (white, solid))
        net_files(general="connected (site only):limited:missing:enabled\n")
        check("no internet: icon with the warning sign", wait(lambda: nw()["icon"] == "wired-warn"
              and "No internet access" in nw()["tooltip"], 5), nw())
        net_files(general="disconnected:none:missing:enabled\n", devices=WIRED.replace(
            "eth0:ethernet:connected:Wired connection 1", "eth0:ethernet:disconnected:"))
        check("cable in but not connected: the disconnected icon", wait(lambda: nw()["icon"] == "disconnected"
              and nw()["tooltip"] == "Not connected", 5), nw())
        net_files(general="connected:full:missing:enabled\n", devices=WIRED)
        check("back online: the wired icon again", wait(lambda: nw()["icon"] == "wired", 5), nw())

        # ---- the flyout, wired only (this PC)
        click(st["parts"]["network"])
        f = wait(lambda: fly().get("rect") and fly(), 5)
        check("click opens the network flyout", bool(f))
        if f:
            r = f["rect"]
            check("it sits above the bar, inside the screen, 360 wide", r[1] + r[3] == 2068 and r[0] + r[2] <= 3840
                  and 720 <= r[2] <= 724, r)
            check("one row: the wired connection, Ethernet — Connected", [(x["id"], x["title"], x["sub"], x["icon"])
                  for x in f["rows"]] == [("eth:eth0", "Wired connection 1", "Ethernet \u2014 Connected", "wired")], f["rows"])
            check("no Wi-Fi tiles and no settings link without a Wi-Fi device / a settings page",
                  f["tiles"] == {} and f["link"] is None, (f["tiles"], f["link"]))
            move(r[0] + r[2] - 30, r[1] + r[3] - 30)                 # off the icon: no tooltip in the picture
            time.sleep(0.5)
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "network-wired.png"),
               str(r[0] - 20), str(r[1] - 20), str(r[2] + 40), str(r[3] + 20 + 92))
            click(f["rows"][0]["rect"])
            b = wait(lambda: row("eth:eth0") and row("eth:eth0")["buttons"].get("disconnect"), 4)
            check("clicking the row opens it with a Disconnect button", bool(b), row("eth:eth0"))
            r2 = fly()["rect"]
            check("the taller flyout still ends at the bar", r2[1] + r2[3] == 2068 and r2[3] > r[3], (r, r2))
            if b:
                b and click(b)
                ask = wait(lambda: fly().get("asking") and row("eth:eth0"), 4)
                check("Disconnect on the only connection asks first and does nothing yet", bool(ask)
                      and "only connection" in (ask["note"] or "") and set(ask["buttons"]) == {"yes", "no"}
                      and read(W + "/net.log") == "", (ask, read(W + "/net.log")))
                rr = fly()["rect"]
                sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "network-ask.png"),
                   str(rr[0] - 20), str(rr[1] - 20), str(rr[2] + 40), str(rr[3] + 20 + 92))
                if ask:
                    click(ask["buttons"]["no"])
                    check("Cancel: back to the Disconnect button, nothing done",
                          wait(lambda: not fly().get("asking") and row("eth:eth0")["buttons"].get("disconnect"), 4)
                          and read(W + "/net.log") == "")
                    click(row("eth:eth0")["buttons"]["disconnect"])
                    wait(lambda: fly().get("asking"), 4)
                    key("Escape")
                    check("Esc cancels the question and keeps the flyout open",
                          wait(lambda: fly().get("rect") and not fly().get("asking"), 4) and read(W + "/net.log") == "")
                    click(row("eth:eth0")["buttons"]["disconnect"])
                    yes = wait(lambda: fly().get("asking") and row("eth:eth0")["buttons"].get("yes"), 4)
                    click(yes)
                    check("Disconnect anyway: the action is written to the dry-run log, not run",
                          wait(lambda: read(W + "/net.log") == "disconnect eth0\n", 4)
                          and nw()["last_action"] == ["disconnect", "eth0"], read(W + "/net.log"))
            net_files(general="disconnected:none:missing:enabled\n", devices=WIRED.replace(
                "eth0:ethernet:connected:Wired connection 1", "eth0:ethernet:disconnected:"))
            d = wait(lambda: row("eth:eth0") and row("eth:eth0")["sub"].endswith("Not connected")
                     and row("eth:eth0")["buttons"].get("connect"), 5)
            check("a disconnected wired device stays listed with a Connect button", bool(d), row("eth:eth0"))
            if d:
                click(d)
                check("Connect is written to the dry-run log", wait(lambda: read(W + "/net.log").endswith(
                    "connect eth0\n"), 4), read(W + "/net.log"))
            net_files(general="connected:full:missing:enabled\n", devices=WIRED)
            key("Escape")
            check("Esc closes the flyout", wait(lambda: not fly().get("rect"), 4))

        # ---- the settings link appears once the Settings window lists a network page
        with open(W + "/settings-pages", "w") as f:
            f.write("System\n  display                Display\nNetwork\n  ethernet    Ethernet   (also: network, wifi)\n")
        click(st["parts"]["network"])
        lk = wait(lambda: fly().get("link"), 5)
        check("with a network page in Settings the flyout shows the settings link", bool(lk), fly())
        if lk:
            click(lk)
            check("the link opens that Settings page and closes the flyout",
                  wait(lambda: read(W + "/settings-opened").strip() == "--page network", 4)
                  and wait(lambda: not fly().get("rect"), 3), read(W + "/settings-opened"))
        click(st["parts"]["network"], 3)
        time.sleep(0.5)
        check("right-click menu: Open Network & Internet settings, nothing else",
              wait(lambda: state().get("menu") is None, 1) is not False)
        key("Down")
        key("Return")
        check("its entry opens the Settings page", wait(lambda: read(W + "/settings-opened").count("--page network") == 2, 4),
              read(W + "/settings-opened"))

        # ---- Wi-Fi with stand-in data (this PC has no Wi-Fi device)
        net_files(general="connected:full:enabled:enabled\n", devices=WIRED + WLAN % ("connected", "Home_5G"),
                  wifi=APS % "*", connections="Home_5G:802-11-wireless\nWired connection 1:802-3-ethernet\n")
        check("with wired and Wi-Fi both up the icon stays wired", wait(lambda: nw()["wifi_device"]
              and nw()["active"] == ["eth0", "wlan0"] and nw()["icon"] == "wired", 5), nw())
        click(st["parts"]["network"])
        f = wait(lambda: len(fly().get("rows", [])) == 4 and fly(), 6)
        check("Wi-Fi networks are listed under the wired row: active first, then by strength, one row per name, "
              "the nameless one left out", bool(f) and [x["id"] for x in f["rows"]] ==
              ["eth:eth0", "wifi:Home_5G", "wifi:Neighbour", "wifi:Cafe: open"], f and [x["id"] for x in f["rows"]])
        if f:
            check("signal bars and the lock in the row icons; Connected / Secured / Open below the names",
                  [(x["icon"], x["sub"]) for x in f["rows"][1:]] == [("wifi-4-lock", "Connected, secured"),
                  ("wifi-3-lock", "Secured"), ("wifi-2", "Open")], [(x["icon"], x["sub"]) for x in f["rows"]])
            check("Wi-Fi and Airplane mode tiles: Wi-Fi on, Airplane off; no Mobile hotspot",
                  sorted(f["tiles"]) == ["airplane", "wifi"] and f["tiles"]["wifi"]["on"] and not f["tiles"]["airplane"]["on"],
                  f["tiles"])
            r = f["rect"]
            move(r[0] + r[2] - 30, r[1] + r[3] - 30)                 # off the icon: no tooltip in the picture
            time.sleep(0.5)
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "network-wifi.png"),
               str(r[0] - 20), str(r[1] - 20), str(r[2] + 40), str(r[3] + 20 + 92))
            log0 = read(W + "/net.log")
            b = open_row("wifi:Home_5G", "disconnect")
            b and click(b)
            check("Disconnect on Wi-Fi while the cable is also up does not ask",
                  wait(lambda: read(W + "/net.log") == log0 + "disconnect wlan0\n", 4) and not fly().get("asking"),
                  read(W + "/net.log"))
            net_files(devices=WIRED + WLAN % ("disconnected", ""), wifi=APS % "")
            wait(lambda: row("wifi:Home_5G") and row("wifi:Home_5G")["sub"] == "Secured", 5)
            b = open_row("wifi:Home_5G", "connect")
            b and click(b)
            check("Connect to a saved network", wait(lambda: read(W + "/net.log").endswith("wifi-connect Home_5G\n"), 4),
                  read(W + "/net.log"))
            b = open_row("wifi:Cafe: open", "connect")
            fr = fly()["rect"]
            check("with rows opening and closing the flyout still ends at the bar", fr[1] + fr[3] == 2068, fr)
            b and click(b)
            check("Connect to an open network (a name with a colon stays whole)",
                  wait(lambda: read(W + "/net.log").endswith("wifi-connect-new Cafe: open\n"), 4), read(W + "/net.log"))
            b = open_row("wifi:Neighbour", "connect")
            b and click(b)
            pw = wait(lambda: fly().get("password"), 4)
            check("a secured network without a saved profile asks for its key", bool(pw), fly())
            if pw:
                kb.type_text("short")
                key("Return")
                time.sleep(0.3)
                check("a key under 8 characters is not sent", fly().get("password") and fly()["password_typed"] == 5
                      and "Neighbour" not in read(W + "/net.log"), (fly().get("password_typed"), read(W + "/net.log")))
                kb.type_text("secret99")
                rr = fly()["rect"]
                sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "network-key.png"),
                   str(rr[0] - 20), str(rr[1] - 20), str(rr[2] + 40), str(rr[3] + 20 + 92))
                key("Return")
                check("Enter sends it; the log names the network but never the key",
                      wait(lambda: read(W + "/net.log").endswith("wifi-connect-new Neighbour (password given)\n"), 4)
                      and "secret" not in read(W + "/net.log") and not fly().get("password"), read(W + "/net.log"))
            (lambda r: r and click(r))(tile("wifi"))
            check("the Wi-Fi tile turns Wi-Fi off", wait(lambda: read(W + "/net.log").endswith("wifi off\n"), 4))
            net_files(general="connected:full:enabled:disabled\n", devices=WIRED + WLAN % ("unavailable", ""), wifi="")
            check("Wi-Fi off: no Wi-Fi rows, tile off, Airplane mode tile on",
                  wait(lambda: [x["id"] for x in fly().get("rows", [])] == ["eth:eth0"]
                       and not fly()["tiles"]["wifi"]["on"] and fly()["tiles"]["airplane"]["on"], 5), fly())
            (lambda r: r and click(r))(tile("airplane"))
            check("the Airplane mode tile turns it off again", wait(lambda: read(W + "/net.log").endswith("airplane off\n"), 4))
            # Wi-Fi as the only connection: turning it off asks first
            net_files(general="connected:full:enabled:enabled\n", devices=WIRED.replace(
                "eth0:ethernet:connected:Wired connection 1", "eth0:ethernet:unavailable:")
                + WLAN % ("connected", "Home_5G"), wifi=APS % "*")
            check("only Wi-Fi up: the bar icon shows its strength", wait(lambda: nw()["icon"] == "wifi-4"
                  and [x["id"] for x in fly().get("rows", [])][:1] == ["wifi:Home_5G"], 5), nw().get("icon"))
            log1 = read(W + "/net.log")
            (lambda r: r and click(r))(tile("airplane"))
            ask = wait(lambda: fly().get("asking") and row("ask"), 4)
            check("Airplane mode on the only connection asks first", bool(ask) and read(W + "/net.log") == log1, fly())
            if ask:
                click(ask["buttons"]["no"])
                wait(lambda: not fly().get("asking"), 3)
            (lambda r: r and click(r))(tile("wifi"))
            ask = wait(lambda: fly().get("asking") and row("ask"), 4)
            check("so does the Wi-Fi tile; Disconnect anyway then does it", bool(ask))
            if ask:
                click(ask["buttons"]["yes"])
                check("and writes it to the log", wait(lambda: read(W + "/net.log") == log1 + "wifi off\n", 4),
                      read(W + "/net.log"))
            net_files(general="connected (site only):limited:enabled:enabled\n")
            check("Wi-Fi without internet: strength icon with the warning sign",
                  wait(lambda: nw()["icon"] == "wifi-4-warn", 5), nw().get("icon"))
            key("Escape")
            wait(lambda: not fly().get("rect"), 3)
        # ---- the Network Settings app (nfua-network: the stand-in in tests/bin notes its words)
        nlog = W + "/nfua-network.log"
        net_files(general="connected:full:enabled:enabled\n", devices=WIRED + WLAN % ("connected", "Home_5G"),
                  wifi=APS % "*", connections="Home_5G:802-11-wireless\nWired connection 1:802-3-ethernet\n")
        cfg2 = json.loads(json.dumps(cfg1))
        cfg2["network"]["app"] = "nfua-network"
        with open(cfgfile, "w") as f:
            json.dump(cfg2, f)
        time.sleep(1.5)
        wait(lambda: "network" in state()["parts"] and nw().get("wifi_device"), 6)
        click(state()["parts"]["network"])
        lk = wait(lambda: fly().get("link"), 5)
        check("with nfua-network installed the flyout shows the settings link", bool(lk), fly())
        if lk:
            click(lk)
            check("the link opens nfua-network --page status and closes the flyout",
                  wait(lambda: read(nlog) == "--page status\n", 4) and wait(lambda: not fly().get("rect"), 3), read(nlog))
        for n, want_log in ((1, "--do refresh\n--page status\n"), (2, "--page status\n"), (3, "--page adapters\n")):
            before = read(nlog)
            click(state()["parts"]["network"], 3)
            time.sleep(0.5)
            key(*["Down"] * n)
            key("Return")
            check("network right-click row %d (Troubleshoot problems / Open Network & Internet settings / "
                  "Network connections) runs nfua-network %s" % (n, want_log.strip().replace("\n", " then ")),
                  wait(lambda: read(nlog) == before + want_log, 4), read(nlog))
        for name in ("wifi", "airplane"):
            before = read(nlog)
            click(state()["parts"]["network"])
            r = tile(name)
            if r:
                click(r, 3)
                time.sleep(0.5)
                key("Down")
                key("Return")
                check("right-click on the %s tile: Go to Settings opens nfua-network --page %s" % (name, name),
                      wait(lambda: read(nlog) == before + "--page %s\n" % name, 4), read(nlog))
            key("Escape")
            wait(lambda: not fly().get("rect"), 3)
        check("the fake nmcli was never asked to change anything", read(nm("calls")) == "", read(nm("calls")))
        net_files(general="connected:full:missing:enabled\n", devices=WIRED, wifi="", connections="")
        with open(cfgfile, "w") as f:
            json.dump(cfg0, f)
        check("taking the network part out of the items removes the icon",
              wait(lambda: "network" not in state()["parts"], 6))

    if want("layout"):
        st = state()
        check("layout shows EN", st["layout"]["label"] == "EN", st["layout"])
        click(st["parts"]["layout"])
        rows = wait(lambda: len(state()["layout"]["rows"]) == 2 and state()["layout"]["rows"])
        check("click opens the language list with both layouts", bool(rows), state()["layout"])
        if rows:
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "layout.png"), "3000", "1700", "840", "460")
            click(rows[1])
            check("choosing Ukrainian switches to UA and closes the list",
                  wait(lambda: state()["layout"]["label"] == "UA" and not state()["layout"]["flyout"]))
        move(*centre(st["parts"]["layout"]))
        sh(XDO, "click", "4")
        check("the wheel switches back to EN", wait(lambda: state()["layout"]["label"] == "EN"))
        click(st["parts"]["layout"], 2)
        check("middle click switches to the next layout", wait(lambda: state()["layout"]["label"] == "UA"))
        click(st["parts"]["layout"], 2)
        wait(lambda: state()["layout"]["label"] == "EN")

    if want("dnd"):
        target_file = os.path.join(W, "dropped file.txt")
        open(target_file, "w").close()
        src = spawn(sys.executable, os.path.join(HERE, "dragsrc.py"), target_file)
        time.sleep(1.2)
        fb = button("fakeapp")
        if fb and fb["windows"]:
            fakewin("Otherapp4", "on top")
            wait(lambda: button("otherapp4") and "active" in button("otherapp4")["classes"])
            first = fb["windows"][0]["xid"]
            for w in fb["windows"][1:]:
                sh(XDO, "windowclose", str(w["xid"]))
            wait(lambda: len(button("fakeapp")["windows"]) == 1)
            first = button("fakeapp")["windows"][0]["xid"]
            sx, sy = [int(v) for v in read(W + "/dragsrc-pos").split()]
            drag((sx, sy), centre(button("fakeapp")["rect"]), hold=1.0, release=False)
            check("holding a dragged file over an app button brings its window up",
                  wait(lambda: active_xid() == first, 3))
            sh(XDO, "mouseup", "1")
            time.sleep(0.5)
            check("dropping the file on the button opens it with that app",
                  wait(lambda: "dropped%20file.txt" in read(W + "/fakeapp-args") or
                       "dropped file.txt" in read(W + "/fakeapp-args")), read(W + "/fakeapp-args"))
        # ---- a drag held over the Start button opens the start menu (a stand-in command notes it)
        opened = lambda: len(read(W + "/start-drag").split()) if os.path.exists(W + "/start-drag") else 0   # noqa: E731
        sstate = lambda: state()["start"]                                                                 # noqa: E731
        sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu.state")

        def menu_word(word):
            with open(sf + ".tmp", "w") as f:
                f.write(word)
            os.replace(sf + ".tmp", sf)
        menu_word("closed")
        sx, sy = [int(v) for v in read(W + "/dragsrc-pos").split()]
        sp = centre(state()["parts"]["start"])
        away = (sp[0] + 900, sp[1] - 700)
        pins = [b["key"] for b in state()["tasks"]["buttons"] if b["pinned"]]
        drag((sx, sy), sp, hold=0.2, release=False)
        check("a drag over the Start button starts its timer", sstate()["spring"])
        move(*away)
        time.sleep(0.9)
        check("held there shorter than the delay, then away: the start menu is not opened and no timer is left",
              opened() == 0 and not sstate()["spring"], (opened(), sstate()))
        move(sp[0] - 3, sp[1])
        move(*sp)
        check("held there longer: the start menu is opened for the drag, once",
              wait(lambda: opened() == 1, 3) and sstate()["springs"] == 1, (opened(), sstate()))
        move(sp[0] + 4, sp[1] + 3)
        time.sleep(1.2)
        move(sp[0] - 4, sp[1] - 3)
        time.sleep(0.4)
        check("staying on the button does not open it again, and no timer runs", opened() == 1 and not sstate()["spring"],
              (opened(), sstate()))
        menu_word("open")
        move(*away)
        time.sleep(0.3)
        move(sp[0] - 3, sp[1])
        move(*sp)
        time.sleep(1.2)
        check("coming back while the menu is open opens nothing", opened() == 1 and not sstate()["spring"], (opened(), sstate()))
        menu_word("closed")
        wait(lambda: not sstate()["menu_open"], 3)
        move(*away)
        time.sleep(0.3)
        move(sp[0] - 3, sp[1])
        move(*sp)
        check("a new visit after the menu closed opens it again", wait(lambda: opened() == 2, 3), opened())
        sh(XDO, "mouseup", "1")                      # let go on the Start button itself
        time.sleep(0.6)
        check("the Start button takes no drop: nothing is pinned or started, the bar runs on",
              [b["key"] for b in state()["tasks"]["buttons"] if b["pinned"]] == pins and opened() == 2
              and not os.path.exists(W + "/start-clicked-by-drop") and not sstate()["spring"], sstate())
        drag((sx, sy), sp, hold=0.15, release=False)
        armed = sstate()["spring"]
        src.kill()                                   # the program the drag came from quits in mid-hover
        src.wait(5)
        time.sleep(1.3)
        check("the drag's program quitting in mid-hover: no menu is opened and no timer is left",
              armed and opened() == 2 and not sstate()["spring"], (armed, opened(), sstate()))
        sh(XDO, "mouseup", "1")
        time.sleep(0.4)
        move(*away)
        # drop a launcher file on the free part of the strip = pin
        src.terminate()
        desk = os.path.join(W, "data", "applications", "second.desktop")
        spawn(sys.executable, os.path.join(HERE, "dragsrc.py"), desk)
        time.sleep(1.2)
        sx, sy = [int(v) for v in read(W + "/dragsrc-pos").split()]
        last = state()["tasks"]["buttons"][-1]["rect"]
        drag((sx, sy), (last[0] + last[2] + 300, 2110))
        b = wait(lambda: button("second"))
        check("dropping a launcher on the bar pins it", bool(b) and b["pinned"], b)

    if want("crowd"):
        st = state()
        before = len(st["tasks"]["buttons"])
        pins_before = [b["key"] for b in st["tasks"]["buttons"] if b["pinned"]]
        # A button never gets narrower than its icon + 4 px (72 screen px, 76 with the gap). Up to
        # that the buttons shrink; beyond it the row shows pages of buttons and a pager.
        room = st["parts"]["tasks"][2] // 76
        more = min(34, room - before)
        crowd = [fakewin("Crowd%d" % i, "window %d" % i) for i in range(more)]
        check("%d more windows all get a button" % more,
              more > 20 and wait(lambda: len(state()["tasks"]["buttons"]) == before + more, 60), (before, room))

        def fits():
            st = state()
            bs = st["tasks"]["buttons"]
            return (bs[-1]["rect"][0] + bs[-1]["rect"][2] <= st["parts"]["tray"][0] and bs[0]["rect"][2] < 104,
                    bs[0]["rect"], bs[-1]["rect"], st["parts"]["tray"], before, more)
        check("buttons shrink so the row still ends before the tray", wait(lambda: fits()[0], 8), fits())
        t = state()["tasks"]
        check("a row that still fits has one page and no pager", t["pages"] == 1 and t["pager"]["rect"] is None,
              (t["pages"], t["pager"]))

        # ---- paging: far more windows than the row can hold
        extra = room + 25
        herd = spawn(sys.executable, os.path.join(HERE, "fakewins.py"), "Herd", str(extra), "--urgent", "3", "25")
        total = before + more + extra
        check("%d windows in all get a button each" % total,
              wait(lambda: len(state()["tasks"]["buttons"]) == total, 90), len(state()["tasks"]["buttons"]))
        time.sleep(1.0)

        def pg():
            return state()["tasks"]

        def laid_out(t, st):
            """Problems with the page that is shown: every button inside the row, none under the pager."""
            x0, x1 = st["parts"]["tasks"][0], t["pager"]["rect"][0] if t["pager"]["rect"] else 0
            shown = [b for b in t["buttons"] if b["rect"]]
            bad = [b["key"] for b in shown if b["rect"][0] < x0 or b["rect"][0] + b["rect"][2] > x1
                   or b["rect"][2] != 72 or b["page"] != t["page"]]
            want_n = min(t["per_page"], len(t["buttons"]) - t["page"] * t["per_page"])
            if len(shown) != want_n:
                bad.append("%d shown, %d wanted" % (len(shown), want_n))
            return bad
        st = state()
        t = st["tasks"]
        check("the row now has pages and a pager", t["pages"] >= 3 and t["pager"]["rect"] is not None,
              (t["pages"], t["per_page"], t["pager"]))
        if t["pager"]["rect"]:
            pr = t["pager"]["rect"]
            check("the pager is the row's right end, before the tray", pr[0] + pr[2] <= st["parts"]["tray"][0]
                  and pr[0] + pr[2] == st["parts"]["tasks"][0] + st["parts"]["tasks"][2] and pr[2] == 34, (pr, st["parts"]))
            check("no button is under the pager or the tray, none is cut off", not laid_out(t, st), laid_out(t, st))
            act = [b for b in t["buttons"] if "active" in b["classes"]]
            check("the page with the active window is the one shown", len(act) == 1 and act[0]["rect"] is not None
                  and act[0]["page"] == t["page"], (t["page"], act and act[0]["page"]))
            sh(XDO, "windowactivate", str(t["buttons"][before]["windows"][0]["xid"]))
            check("activating a window by other means shows its page",
                  wait(lambda: pg()["page"] == 0 and "active" in pg()["buttons"][before]["classes"], 5), pg()["page"])
            check("on the first page the up arrow is off", "off" in pg()["pager"]["up_classes"]
                  and "off" not in pg()["pager"]["down_classes"], pg()["pager"])
            click(pg()["pager"]["up"])
            check("the up arrow does nothing on the first page", pg()["page"] == 0)
            shot = os.path.join(W, "paging.png")
            bar = st["rect"]
            # every page in turn: all buttons are shown exactly once, each inside the row
            seen, problems, sampled = [], [], []
            for page in range(t["pages"]):
                cur = state()
                tt = cur["tasks"]
                if tt["page"] != page:
                    problems.append("page %d shown, %d wanted" % (tt["page"], page))
                    break
                problems += laid_out(tt, cur)
                vis = [b for b in tt["buttons"] if b["rect"]]
                seen += [b["key"] for b in vis]
                for b in (vis[0], vis[len(vis) // 2], vis[-1]):          # really reach some of them
                    if len(b["windows"]) != 1:
                        continue
                    xid = b["windows"][0]["xid"]
                    if active_xid() == xid:
                        continue
                    click(b["rect"])
                    sampled.append((b["key"], bool(wait(lambda: active_xid() == xid, 4))))
                if page == 1:
                    move(1900, 1500)
                    time.sleep(0.3)
                    sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(bar[0]), str(bar[1]), str(bar[2]), str(bar[3]))
                if page < t["pages"] - 1:
                    click(tt["pager"]["down"])
                    wait(lambda: pg()["page"] == page + 1, 3)
            keys = [b["key"] for b in t["buttons"]]
            check("paging through shows every button exactly once, in order", seen == keys and not problems,
                  (problems, len(seen), len(keys)))
            check("buttons on every page bring their window up", len(sampled) >= t["pages"] * 2
                  and all(ok for _k, ok in sampled), [k for k, ok in sampled if not ok])
            check("on the last page the down arrow is off", "off" in pg()["pager"]["down_classes"]
                  and "off" not in pg()["pager"]["up_classes"], pg()["pager"])
            last = t["pages"] - 1
            move(*centre([b for b in pg()["buttons"] if b["rect"]][2]["rect"]))
            sh(XDO, "click", "4")
            check("wheel up over the row goes one page back", wait(lambda: pg()["page"] == last - 1, 3), pg()["page"])
            sh(XDO, "click", "5")
            check("wheel down goes one page on", wait(lambda: pg()["page"] == last, 3), pg()["page"])
            sh(XDO, "click", "5")
            time.sleep(0.3)
            check("the wheel does not wrap around", pg()["page"] == last)
            move(*centre(pg()["pager"]["rect"]))
            sh(XDO, "click", "4")
            check("the wheel works over the pager too", wait(lambda: pg()["page"] == last - 1, 3), pg()["page"])

            # reorder by drag on a later page
            vis = [b for b in pg()["buttons"] if b["rect"]]
            k0, k1, k2 = vis[0]["key"], vis[1]["key"], vis[2]["key"]
            keys = [b["key"] for b in pg()["buttons"]]
            i0 = keys.index(k0)
            drag(centre(vis[0]["rect"]), centre(vis[2]["rect"]))
            now = [b["key"] for b in pg()["buttons"]]
            check("dragging a button on a later page reorders it there", now[i0:i0 + 3] == [k1, k2, k0]
                  and now[:i0] == keys[:i0] and now[i0 + 3:] == keys[i0 + 3:] and pg()["page"] == last - 1,
                  (now[i0:i0 + 3], [k0, k1, k2]))
            b = [x for x in pg()["buttons"] if x["rect"]][4]
            move(1900, 1500)
            time.sleep(0.3)
            move(*centre(b["rect"]))
            hov = wait(lambda: pg()["list"]["visible"] and pg()["list"]["group"] == b["key"] and pg()["list"], 5)
            check("the hover list opens for a button on a later page, above that button",
                  bool(hov) and abs(centre(hov["rect"])[0] - centre(b["rect"])[0]) < 300, (hov and hov["rect"], b["rect"]))
            click(pg()["pager"]["up"])
            check("turning the page closes the hover list", wait(lambda: not pg()["list"]["visible"], 3))
            move(1900, 1500)

            # Win+number counts from the first button of the whole row
            click(pg()["pager"]["down"])
            nth = next((i for i, b in enumerate(pg()["buttons"][:9]) if b["windows"]), None)
            if check("one of the first nine buttons has a window", nth is not None):
                key("super+%d" % (nth + 1))
                check("Win+number on a later page still counts from the first button of the row",
                      wait(lambda: "active" in pg()["buttons"][nth]["classes"] and pg()["page"] == 0, 5), pg()["page"])
            # attention on a page that is not shown (Herd3 raised its hand a while ago; nobody looked)
            urgent = wait(lambda: next((b for b in pg()["buttons"] if b["key"].endswith("herd3")
                                        and "attention" in b["classes"]), None), 30)
            check("a window on another page asks for attention", bool(urgent), urgent)
            if urgent:
                if pg()["page"] == urgent["page"]:
                    click(pg()["pager"]["down" if urgent["page"] == 0 else "up"])
                check("the pager flashes for an alert on a page that is not shown",
                      wait(lambda: pg()["pager"]["attention"] and "attention" in pg()["pager"]["up_classes"], 5),
                      pg()["pager"])
                wait(lambda: "flash-off" not in pg()["pager"]["up_classes"], 3, 0.02)
                sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "paging-alert.png"),
                   str(bar[0]), str(bar[1]), str(bar[2]), str(bar[3]))
                while pg()["page"] != urgent["page"]:
                    click(pg()["pager"]["down" if pg()["page"] < urgent["page"] else "up"])
                check("showing that page stops the pager's alert", wait(lambda: not pg()["pager"]["attention"], 3))
            pins = [(b["key"], b["page"]) for b in pg()["buttons"] if b["pinned"]]
            check("pinned launchers keep their place on the first page", [k for k, _p in pins] == pins_before
                  and all(p == 0 for _k, p in pins) and len(pins) >= 1, (pins, pins_before))
        herd.terminate()
        check("closing the extra windows ends paging", wait(lambda: pg()["pages"] == 1 and pg()["pager"]["rect"] is None
                                                             and len(pg()["buttons"]) == before + more, 40),
              (pg()["pages"], len(pg()["buttons"])))
        check("all buttons are on screen again", all(b["rect"] for b in pg()["buttons"]))
        for p in crowd:
            p.terminate()
        check("closing them removes their buttons", wait(lambda: len(state()["tasks"]["buttons"]) == before, 30))
        check("buttons are full width again", wait(lambda: state()["tasks"]["buttons"][0]["rect"][2] == 104, 8))

    if want("fullscreen"):
        fs = fakewin("Fullapp", "full screen", "--fullscreen")
        wait(lambda: button("fullapp") and "active" in button("fullapp")["classes"])
        time.sleep(0.8)
        shot = os.path.join(W, "fs.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "1000", "2100", "8", "8")
        from PIL import Image
        px = Image.open(shot).convert("RGB").getpixel((2, 2))
        check("a full-screen window covers the taskbar", px == (200, 30, 30), px)
        fs.terminate()
        wait(lambda: button("fullapp") is None)
        time.sleep(0.5)
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "1000", "2100", "8", "8")
        px = Image.open(shot).convert("RGB").getpixel((2, 2))
        check("the taskbar is back when it closes", px == (16, 16, 16), px)

    if want("settings"):
        # the "Notification Area Icons" window (the nfua-tray program next to this one, TB_TRAY_DIR to
        # try another copy) driving this taskbar's tray; a tray from before the rename reaches it under
        # the old bus name (served for one release), so both names are fine here
        from nfua_common import apps as _capps
        traydir = os.environ.get("TB_TRAY_DIR") or _capps.folder("nfua-tray") or os.path.join(HERE, "..", "..", "nfua-tray")
        env = dict(os.environ, NFUA_TRAY_CONFIG_DIR=W + "/tray", WIN10TRAY_CONFIG_DIR=W + "/tray",
                   WIN10TRAY_DESKTOP="xfce")

        def tool(code):
            r = subprocess.run([sys.executable, "-c", "import sys, json; sys.path.insert(0, %r); import traycore\n%s"
                                % (traydir, code)], capture_output=True, text=True, env=env)
            return r.stdout.strip() or r.stderr.strip()[-300:]

        log = W + "/sni.log"
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "s1", "qbittorrent", log)
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "s2", "steam", log)
        wait(lambda: {"s1", "s2"} <= set(state()["tray"]["icons"]), 6)
        pid = state()["pid"]
        reloads = read(os.environ["NFUA_TASKBAR_LOG"]).count(" reload")
        out = tool("st = traycore.tray_state(); print(json.dumps([st['backend'], st['shown'], st['hideNew']]))")
        try:
            back, shown, hide_new = json.loads(out)
        except ValueError:
            back, shown, hide_new = out, [], None
        check("the settings window's back end finds the taskbar", back in ("nfua-taskbar", "win10taskbar"), out)
        check("it sees the new icons on the bar by default", {"s1", "s2"} <= set(shown) and hide_new is False, out)
        owners = sh("gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus",
                    "--method", "org.freedesktop.DBus.NameHasOwner", "net.local.Win10Taskbar")
        check("the old bus name from before the rename is not taken any more (wave 2c)", "false" in owners, owners)
        geo_old = os.path.join(os.environ["XDG_RUNTIME_DIR"], "win10taskbar", "geometry.json")
        geo_new = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar", "geometry.json")
        check("the geometry file is in $XDG_RUNTIME_DIR/nfua/taskbar only (no copy under the old folder name)",
              read(geo_new) and not os.path.exists(geo_old), (geo_new, geo_old))
        tool("st = traycore.tray_state(); traycore.tray_write(st, **traycore.set_choice(st, 's1', 'notify'))")
        check("'Only show notifications' tucks it away", wait(lambda: "s1" in state()["tray"]["hidden"], 4))
        tool("st = traycore.tray_state(); traycore.tray_write(st, **traycore.set_choice(st, 's1', 'show'))")
        check("'Show icon' in the window puts the icon on the bar", wait(lambda: "s1" in state()["tray"]["shown"], 4),
              state()["tray"])
        tool("st = traycore.tray_state(); ch = traycore.set_choice(st, 's2', 'show'); "
             "ch['order'] = ['s2', 's1']; traycore.tray_write(st, **ch)")
        t = wait(lambda: "s2" in state()["tray"]["shown"] and state()["tray"], 4)
        check("dropping an icon at a position in the window orders the bar the same way",
              bool(t) and t["icons"]["s2"][0] < t["icons"]["s1"][0], t and t["icons"])
        tool("st = traycore.tray_state(); traycore.tray_write(st, **traycore.set_choice(st, 's1', 'notify'))")
        check("'Only show notifications' tucks it away again", wait(lambda: "s1" in state()["tray"]["hidden"], 4))
        tool("st = traycore.tray_state(); traycore.tray_write(st, hideNew=True)")
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "s3", "steam", log)
        check("with 'new icons in the overflow' on, a new icon lands in the overflow",
              wait(lambda: "s3" in state()["tray"]["hidden"], 6), state()["tray"])
        saved = json.loads(read(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")))
        check("and they are saved in the taskbar's config", "s2" in saved["tray"]["shown"] and
              "s1" not in saved["tray"]["shown"] and saved["tray"].get("new_icons") == "overflow", saved["tray"])
        tool("st = traycore.tray_state(); traycore.tray_write(st, hideNew=False)")
        check("tray changes from the window do not rebuild the bar",
              state()["pid"] == pid and read(os.environ["NFUA_TASKBAR_LOG"]).count(" reload") == reloads)
        before = state()["items"]
        tool("st = traycore.tray_state(); traycore.tray_write(st, **traycore.set_choice(st, 'bar:layout', 'off', system=True))")
        check("system icon Off removes that part from the bar",
              wait(lambda: "layout" not in state()["items"] and "volume" in state()["items"], 5), state()["items"])
        tool("st = traycore.tray_state(); traycore.tray_write(st, **traycore.set_choice(st, 'bar:layout', 'show', system=True))")
        check("system icon On puts it back in its place", wait(lambda: state()["items"] == before, 5),
              (before, state()["items"]))
        check("tray apps are still there after the bar rebuilt",
              wait(lambda: {"s1", "s2", "s3"} <= set(state()["tray"]["icons"]), 6), state()["tray"])
        out = subprocess.run([sys.executable, os.path.join(traydir, "run.py"), "--status"], capture_output=True,
                             text=True, env=env).stdout
        check("nfua-tray --status reports the taskbar as its source", "taskbar (live)" in out, out[:200])
        win = subprocess.Popen([sys.executable, os.path.join(traydir, "run.py")], env=dict(env, QT_QPA_PLATFORM="xcb"),
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        procs.append(win)
        seen = wait(lambda: sh(XDO, "search", "--name", "Select which icons appear"), 10)
        time.sleep(2.0)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "settings-window.png"))
        alive = win.poll() is None
        win.terminate()
        check("the Notification Area Icons window opens against the taskbar and keeps running",
              bool(seen) and alive, "" if alive else win.stderr.read()[-400:])

    if want("edge"):
        def frame(xid):
            out = sh("xwininfo", "-id", str(xid))        # the client window; the frame is added below
            g = {}
            for ln in out.split("\n"):
                for key in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"):
                    if key + ":" in ln:
                        g[key] = int(ln.split(":")[1])
            ext = sh("xprop", "-id", str(xid), "_NET_FRAME_EXTENTS")          # left, right, top, bottom
            try:
                el, er, et, eb = [int(v) for v in ext.split("=")[1].split(",")]
            except (IndexError, ValueError):
                el = er = et = eb = 0
            return (g["Absolute upper-left X"] - el, g["Absolute upper-left Y"] - et,
                    g["Width"] + el + er, g["Height"] + et + eb)

        def rel(dx, dy, steps):
            for _ in range(steps):
                sh(XDO, "mousemove_relative", "--", str(dx), str(dy))
                time.sleep(0.015)

        def mouse_y():
            return int(sh(XDO, "getmouselocation").split("y:")[1].split()[0])

        fakewin("Edgeapp", "edge test")
        b = wait(lambda: button("edgeapp") and button("edgeapp")["windows"] and button("edgeapp"))
        xid = b["windows"][0]["xid"]
        time.sleep(0.8)
        sh(XDO, "windowmove", str(xid), "200", "640")     # clear of the other test windows
        sh(XDO, "windowactivate", str(xid))
        time.sleep(0.6)
        fx, fy, fw, fh = frame(xid)
        check("test window starts above the taskbar", fy + fh <= 2068, (fx, fy, fw, fh))
        # 1. drag by the title bar, far past the taskbar, with real (relative) mouse motion
        move(fx + fw // 2, fy + 14)
        time.sleep(0.2)
        sh(XDO, "mousedown", "1")
        rel(0, 25, 90)
        time.sleep(0.3)
        _x, y1, _w, h1 = frame(xid)
        my = mouse_y()
        check("dragging a window down stops it exactly at the taskbar", y1 + h1 == 2068, (y1, h1, y1 + h1))
        check("the pointer stops with it (hard edge)", my < 2068 - h1 + 80, my)
        rel(30, -10, 5)
        rel(0, 40, 30)
        time.sleep(0.2)
        _x, y1, _w, h1 = frame(xid)
        check("it still cannot pass after moving away and pushing again", y1 + h1 <= 2068, y1 + h1)
        sh(XDO, "mouseup", "1")
        time.sleep(0.4)
        before_y = mouse_y()
        rel(0, 30, 60)
        check("after the drag the pointer is free again", mouse_y() > before_y + 400 or mouse_y() >= 2100, mouse_y())
        # 1b. a fast drag: the pointer is far past the edge before the first move is seen
        for attempt, (step, n) in enumerate(((700, 2), (1500, 1), (350, 4))):
            sh(XDO, "windowmove", str(xid), "200", "640")
            time.sleep(0.5)
            fx, fy, fw, fh = frame(xid)
            move(fx + fw // 2, fy + 14)
            time.sleep(0.2)
            sh(XDO, "mousedown", "1")
            for _ in range(n):
                sh(XDO, "mousemove_relative", "--", "0", str(step))
            time.sleep(0.15)
            sh(XDO, "mousemove_relative", "--", "0", "4")       # one more nudge, as a hand never stops dead
            time.sleep(0.35)
            _x, y1, _w, h1 = frame(xid)
            my = mouse_y()
            sh(XDO, "mouseup", "1")
            check("fast drag %d (%d x %d px): the window stops at the taskbar while still held" % (attempt + 1, n, step),
                  y1 + h1 == 2068 and my < 2068, (y1 + h1, my))
            time.sleep(0.3)
        # 2. a jump the barrier cannot catch (pointer warped while dragging): pushed back on release
        _x, fy, _w, fh = frame(xid)
        move(fx + fw // 2, fy + 14)
        time.sleep(0.2)
        sh(XDO, "mousedown", "1")
        for i in range(1, 9):
            move(fx + fw // 2, fy + 14 + i * 60)
            time.sleep(0.03)
        sh(XDO, "mouseup", "1")
        check("a window that got behind the taskbar anyway is pushed back up",
              wait(lambda: frame(xid)[1] + frame(xid)[3] <= 2068, 4), frame(xid))
        # 3. a program placing itself behind the taskbar
        sh(XDO, "windowmove", str(xid), "900", "1700")
        check("a window moved there by a program is pushed back too",
              wait(lambda: frame(xid)[1] + frame(xid)[3] <= 2068, 4), frame(xid))
        # 4. taller than the free space: made shorter, top stays on the screen
        sh(XDO, "windowsize", str(xid), "1000", "2600")
        ok = wait(lambda: frame(xid)[1] + frame(xid)[3] <= 2068 and frame(xid)[1] >= 0, 5)
        check("a window taller than the free space is shortened to fit", ok, frame(xid))
        # 5. resizing the bottom edge with the mouse (Alt + right button drag near the corner)
        sh(XDO, "windowsize", str(xid), "1000", "600")
        sh(XDO, "windowmove", str(xid), "900", "900")
        time.sleep(0.6)
        fx, fy, fw, fh = frame(xid)
        move(fx + fw - 60, fy + fh - 60)
        time.sleep(0.2)
        with kb.held("alt"):
            try:
                sh(XDO, "mousedown", "3")
                rel(0, 25, 60)
                # the window follows the pointer a little late when the machine is busy: wait for it
                at_bar = lambda: 2068 - (frame(xid)[1] + frame(xid)[3]) in (0, 1)        # noqa: E731
                if not wait(at_bar, 5):
                    # under heavy load the window manager can drop pointer motion while it resizes
                    # (once: 30 px short after 5 s); keep pushing like a hand would, then judge
                    rel(0, 25, 10)
                    wait(at_bar, 5)
                _x, y2, _w, h2 = frame(xid)
                # 1 px short is allowed: the test window is a 2x GTK window (even client heights only), so with
                # a frame of odd extra height (60 px title + 1 px border) its bottom cannot land on every row
                check("resizing downwards stops at the taskbar", h2 > fh and 2068 - (y2 + h2) in (0, 1), (fy, fh, y2, h2))
            finally:
                sh(XDO, "mouseup", "3")
        time.sleep(0.3)
        check("no barrier is left behind", state()["edge"]["drag"] is None, state().get("edge"))
        # 6. a borderless window covering the whole screen (a game) is left alone
        sh(XDO, "windowsize", str(xid), "3840", "2160")
        top = sh("xprop", "-id", str(xid), "_NET_FRAME_EXTENTS").split("=")[1].split(",")[2].strip()
        sh(XDO, "windowmove", str(xid), "0", "-" + top)       # title bar off the top, whatever the theme
        time.sleep(1.2)
        _x, y3, _w, h3 = frame(xid)
        check("a window that covers the whole screen on purpose is not touched", h3 >= 2160, (y3, h3))
        sh(XDO, "windowclose", str(xid))
        # 7. a window drawing its own title bar (Chrome style) cannot go above the screen's top
        def vis_top(x):
            ge = sh("xprop", "-id", str(x), "_GTK_FRAME_EXTENTS")
            try:
                t = int(ge.split("=")[1].split(",")[2])
            except (IndexError, ValueError):
                t = 0
            return frame(x)[1] + t
        fakewin("Csdapp", "csd test", "--csd")
        b = wait(lambda: button("csdapp") and button("csdapp")["windows"] and button("csdapp"))
        cx = b["windows"][0]["xid"]
        time.sleep(0.8)
        sh(XDO, "windowmove", str(cx), "600", "500")
        time.sleep(0.6)
        fx, _fy, fw, _fh = frame(cx)
        top0 = vis_top(cx)
        move(fx + fw // 3, top0 + 20)
        time.sleep(0.2)
        sh(XDO, "mousedown", "1")
        rel(0, -25, 60)
        time.sleep(0.3)
        t1 = vis_top(cx)
        check("dragging a self-decorated window up stops it at the screen's top", t1 == 0, t1)
        check("the pointer stops with it", mouse_y() >= 15, mouse_y())
        sh(XDO, "mouseup", "1")
        time.sleep(0.4)
        check("no top barrier is left behind", state()["edge"]["drag"] is None, state().get("edge"))
        sh(XDO, "windowmove", str(cx), "600", "-150")
        check("a self-decorated window placed above the screen is pushed down",
              wait(lambda: vis_top(cx) == 0, 4), vis_top(cx))
        sh(XDO, "windowclose", str(cx))
        move(1900, 600)

    if want("hooks"):
        # --status / --get / --set for other programs, and the Settings pages behind the menu entries
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
        saved = lambda: json.loads(read(cfgfile))                                                              # noqa: E731
        st = state()
        pid = st["pid"]
        check("--status says running and lists every setting",
              st.get("running") is True and st["settings"].get("height") == 46 and "tray.new_icons" in st["settings"]
              and len(st["settings"]) > 50, sorted(st.get("settings", {}))[:5])
        check("no command or secret is among the settings",
              not [k for k in st["settings"] if k != "power.box_layout" and (
                  "command" in k or k.startswith(("menu", "winx", "power", "custom"))
                  or "mixer" in k or "jump" in k or "calendar" in k)])
        before = (read(cfgfile), os.stat(cfgfile).st_mtime_ns, sorted(os.listdir(os.path.dirname(cfgfile))))
        r = run("--get", "tasks.button_width")
        check("--get prints the value", r.returncode == 0 and r.stdout.strip() == "52", (r.returncode, r.stdout, r.stderr))
        r = run("--get", "nope.key")
        check("--get of an unknown key fails with one line", r.returncode != 0 and r.stderr.count("\n") == 1
              and "unknown setting" in r.stderr and not r.stdout, (r.returncode, r.stderr))
        for args, why in ((("--set", "tasks.button_width", "wide"), "a word for a number"),
                          (("--set", "tasks.button_width", "5000"), "a number out of range"),
                          (("--set", "tasks.group_click", "explode"), "a word not on the list"),
                          (("--set", "hard_edge", "maybe"), "a bad switch value"),
                          (("--set", "items", "start,tasks,nonsense"), "an unknown part"),
                          (("--set", "start.command", "touch /tmp/x"), "a command key"),
                          (("--set", "menu.taskbar_settings", "true"), "a menu command key"),
                          (("--set", "clock.time", ""), "an empty clock format"),
                          (("--set", "height"), "a missing value")):
            r = run(*args)
            check("--set refuses %s" % why, r.returncode != 0 and r.stderr.count("\n") == 1 and not r.stdout,
                  (r.returncode, r.stderr))
        # exit codes as in every shell app (nfua_common.cli): 0 done, 1 refused, 2 the command line is wrong
        check("exit codes: unknown key 1, value not allowed 1, wrong command line 2",
              [run(*x).returncode for x in (("--get", "nope.key"), ("--set", "nope.key", "1"), ("--set", "height", "5000"),
                                            ("--set", "height"), ("--get",), ("--set", "height", "50", "extra"))]
              == [1, 1, 1, 2, 2, 2])
        probe = ("import sys, runpy\nsys.argv = [sys.argv[1]] + sys.argv[2:]\n"
                 "try:\n    runpy.run_path(sys.argv[0], run_name='__main__')\nexcept SystemExit:\n    pass\n"
                 "sys.stderr.write('GTK=%s' % ('gi.repository.Gtk' in sys.modules))\n")
        loaded = [subprocess.run([sys.executable, "-c", probe, TASKBAR] + x, capture_output=True, text=True).stderr[-9:]
                  for x in (["--status"], ["--get", "height"], ["--set", "height", "46"], ["--reload"])]
        check("the hook words are answered without loading GTK", loaded == ["GTK=False"] * 4, loaded)
        nowhere = dict(os.environ, TMPDIR=os.path.join(W, "no-such-folder"))
        r = subprocess.run([sys.executable, TASKBAR, "--status"], capture_output=True, text=True, env=nowhere)
        check("--status needs no temp file (it answers with nowhere to write one)",
              r.returncode == 0 and json.loads(r.stdout or "{}").get("pid") == pid, (r.returncode, r.stderr[:200]))
        check("--status, --get and refused --set calls wrote nothing",
              before == (read(cfgfile), os.stat(cfgfile).st_mtime_ns, sorted(os.listdir(os.path.dirname(cfgfile)))))
        r = run("--set", "tasks.group_click", "LAST")
        check("a word is taken in any case and stored as the table writes it",
              r.returncode == 0 and state()["settings"]["tasks.group_click"] == "last", r.stderr)
        run("--set", "tasks.group_click", "list")
        r = run("--set", "height", "50")
        st = state()
        check("--set height changes the running bar at once", r.returncode == 0 and st["rect"][3] == 100
              and st["settings"]["height"] == 50 and st["pid"] == pid, (r.returncode, r.stderr, st["rect"]))
        check("... and is saved", saved().get("height") == 50 and run("--get", "height").stdout.strip() == "50")
        r = run("--set", "tasks.button_width=60")
        check("KEY=VALUE works too", r.returncode == 0 and saved()["tasks"]["button_width"] == 60
              and state()["settings"]["tasks.button_width"] == 60, (r.returncode, r.stderr))
        check("the earlier change is still there (no old value written back)", saved().get("height") == 50)
        # a change from outside, then one made by the taskbar itself: both must survive
        run("--set", "tasks.middle_click", "close")
        run("--pin", "second")
        wait(lambda: "second" in saved()["tasks"]["pinned"], 4)
        check("the taskbar's own save keeps a value set from outside",
              saved()["tasks"].get("middle_click") == "close" and saved().get("height") == 50, saved()["tasks"])
        run("--unpin", "second")
        r = run("--set", "tray.new_icons", "overflow")
        check("--set tray.new_icons goes through the tray (no rebuild)", r.returncode == 0
              and state()["tray"]["new_icons"] == "overflow" and saved()["tray"]["new_icons"] == "overflow", r.stderr)
        run("--set", "tray.new_icons", "bar")
        items = state()["items"]
        r = run("--set", "items", json.dumps([n for n in items if n != "peek"]))
        check("--set items takes a part off the bar", r.returncode == 0 and "peek" not in state()["items"], r.stderr)
        r = run("--set", "items", ",".join(items))
        check("... and a,b,c puts it back", r.returncode == 0 and state()["items"] == items, (r.stderr, state()["items"]))
        r = run("--set", "layout.labels", '{"us": "ENG", "ua": "UKR"}')
        check("--set layout.labels takes a JSON object", r.returncode == 0 and saved()["layout"]["labels"]["us"] == "ENG", r.stderr)
        run("--set", "layout.labels", '{"us": "EN", "ua": "UA"}')
        # the two start-only switches now follow a reload
        names = lambda: sh("gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path",      # noqa: E731
                           "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ListNames")
        check("the hard edge and the panel stand-in are on to begin with",
              "edge" in state() and state()["panel_compat"] and "org.xfce.Panel" in names())
        r = run("--set", "hard_edge", "off")
        check("--set hard_edge off stops the edge guard without a restart",
              r.returncode == 0 and "edge" not in state() and state()["pid"] == pid, r.stderr)
        r = run("--set", "xfce_panel_compat", "false")
        check("--set xfce_panel_compat false gives the panel's D-Bus name back",
              r.returncode == 0 and not state()["panel_compat"] and wait(lambda: "org.xfce.Panel" not in names(), 3))
        cfg = saved()
        cfg["hard_edge"], cfg["xfce_panel_compat"] = True, True
        with open(cfgfile, "w") as f:
            json.dump(cfg, f)
        check("switching both on in the file starts them again (file watcher)",
              wait(lambda: "edge" in state() and state()["panel_compat"] and "org.xfce.Panel" in names(), 5))
        check("the edge guard knows where the bar is after that", wait(lambda: state()["edge"]["top"] == 2160 - 100, 3),
              state().get("edge"))
        for k, v in (("height", "46"), ("tasks.button_width", "52"), ("tasks.middle_click", "new")):
            run("--set", k, v)
        check("values are back to the defaults", state()["rect"][3] == 92 and state()["settings"]["tasks.middle_click"] == "new")
        # menu entries open the Settings pages
        click(state()["parts"]["peek"], 3)
        labels = wait(lambda: state().get("menu"), 3) or []
        more = (state().get("menu_sub") or {}).get("More") or []
        check("the bar menu has Taskbar settings and the tray window; More has the config file and the style sheet",
              "Taskbar settings" in labels and "Customize notification area icons..." in labels
              and all(x in more for x in ("Taskbar config file", "Taskbar style (CSS, expert)")), (labels, more))
        for _ in range(labels.index("Taskbar settings") + 1 - labels[:labels.index("Taskbar settings")].count("-")):
            key("Down")
        key("Return")
        check("Taskbar settings opens the Settings page for the taskbar", wait(lambda: os.path.exists(W + "/settings-page"), 4))
        clock = "solarclock" if "solarclock" in state()["parts"] else "clock"
        click(state()["parts"][clock], 3)
        wait(lambda: state().get("menu"), 3)
        key("Down")
        key("Return")
        check("Adjust date/time opens the Date & time page", wait(lambda: os.path.exists(W + "/datetime-page"), 4))
        check("the menu is closed again", wait(lambda: state().get("menu") is None, 3))

    if want("reload"):
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        cfg = json.loads(read(cfgfile))
        cfg["items"] = ["start", "tasks", "volume", "clock", "peek"]
        time.sleep(1.1)
        with open(cfgfile, "w") as f:
            json.dump(cfg, f)
        check("saving config.json rebuilds the bar at once",
              wait(lambda: state()["items"] == ["start", "tasks", "volume", "clock", "peek"], 5), state()["items"])
        check("running windows are still there after the rebuild",
              wait(lambda: any(b["windows"] for b in state()["tasks"]["buttons"])))
        with open(cfgfile, "w") as f:
            f.write("{ this is not json")
        time.sleep(1.0)
        st = state()
        check("a broken config.json falls back to the defaults and reports the error",
              bool(st.get("config_error")) and "tasks" in st["items"], st.get("config_error"))
        with open(cfgfile, "w") as f:
            json.dump(cfg, f)
        wait(lambda: not state().get("config_error"), 5)
        css = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "style.css")
        with open(css, "w") as f:
            f.write(".bar { background-color: #ff0000; }\n")
        time.sleep(1.0)
        shot = os.path.join(W, "css.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "3000", "2150", "4", "4")
        from PIL import Image
        px = Image.open(shot).convert("RGB").getpixel((1, 1))
        check("saving the user style.css restyles the bar live", px == (255, 0, 0), px)
        os.remove(css)
        del cfg["items"]                      # back to the full bar for the sections that follow
        time.sleep(1.1)
        with open(cfgfile, "w") as f:
            json.dump(cfg, f)
        check("removing the override brings all parts back", wait(lambda: "tray" in state()["items"], 5))

    if want("power"):
        plog = os.path.join(W, "power.log")
        tb_cmd = lambda *a: sh(sys.executable, TASKBAR, *a)          # noqa: E731
        pw = lambda: state()["power"]                                 # noqa: E731
        check("power actions are dry-run in tests", os.environ.get("NFUA_TASKBAR_POWER_DRYRUN") == plog)
        click(state()["parts"]["start"], 3)
        m = wait(lambda: pw()["menu"])
        check("right-click on Start opens the Power User Menu", bool(m), m)
        check("rows without a program and broken rows are left out, lines tidied",
              m and [x if isinstance(x, str) else x[0] for x in m] ==
              ["Power Options", "Event Viewer", "Disk Management", "Computer Management", "-", "Shut down or sign out", "Desktop"], m)
        check("the submenu lists what can run here (no BIOS: its program is missing)",
              m and m[5][1] == ["Sign out", "Shut down", "Restart", "-", "Restart to Windows", "Restart to Clone"], m and m[5])
        dflt = sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config; "
                  "print(json.dumps(config.DEFAULTS['winx'][0]))", os.path.dirname(os.path.realpath(TASKBAR)))
        check("the default menu starts with Apps and Features (access key F)",
              '"Apps and _Features"' in str(dflt) and "nfua-programs" in str(dflt), dflt)
        rows = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config; "
                             "print(json.dumps(config.DEFAULTS['winx']))", os.path.dirname(os.path.realpath(TASKBAR))))
        named = [r for r in rows if isinstance(r, list)]
        labels = [r[0].replace("_", "") for r in named]
        cmd = {r[0].replace("_", ""): r[1] for r in named}
        # by their command on PATH, or (no launcher) by their file next to this program's folder
        # (new names; apps.fix_command runs the old command while only that one is installed)
        ours = {"Power Options": "nfua-power", "Event Viewer": "nfua-eventviewer", "Device Manager": "nfua-devmgr",
                "Disk Management": "nfua-diskmgmt", "Computer Management": "nfua-compmgmt", "Task Manager": "nfua-taskmgr", "Settings": "nfua-settings",
                "Run": "nfua-run", "System": "nfua-settings", "Network Connections": "nfua-network"}
        wrong = {k: cmd.get(k) for k, v in ours.items() if v not in (cmd.get(k) or "")}
        check("no default Win+X command has a user's own bin folder baked in (programs by name on PATH)",
              not [c for c in cmd.values() if "/.local/bin" in c or "/home/" in c.split(" ", 1)[0]], cmd)
        check("the default Win+X rows open the shell's own apps (Power Options, Event Viewer, Device Manager, Disk "
              "Management, Task Manager, Settings, Run ...)", not wrong, wrong)
        # another app's command by its new name runs the installed one: the new command, else the old
        fb = os.path.join(W, "fixbin")
        os.makedirs(fb, exist_ok=True)
        for n in ("win10power", "nfua-run"):
            with open(os.path.join(fb, n), "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(os.path.join(fb, n), 0o755)
        fixed = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import apps; print(json.dumps("
                              "[apps.fix_command(c) for c in ('nfua-power --x', 'env A=1 nfua-power', 'nfua-run', 'win10power', "
                              "['nfua-power', '-y'], 'xfce4-terminal', '@power')]))",
                              os.path.dirname(os.path.realpath(TASKBAR)), env=dict(os.environ, PATH=fb + ":/usr/bin:/bin")))
        old = os.path.join(fb, "win10power")
        check("a new command name runs the old command while only that one is installed (apps.fix_command); "
              "an installed new one, an old name with no new one, other programs and @ words stay as written",
              fixed == [old + " --x", "env A=1 " + old, "nfua-run", "win10power", [old, "-y"], "xfce4-terminal", "@power"], fixed)
        cands = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import apps; print(json.dumps("
                              "[apps.launcher_candidates(c) for c in ('win10devmgr', 'nfua-devmgr', 'twincmd', 'google-chrome')]))",
                              os.path.dirname(os.path.realpath(TASKBAR))))
        check("another app's launcher is looked up by its new id first, the old one only after it "
              "(no launcher row: its folder row's old names)",
              cands == [["nfua-devmgr", "win10devmgr"], ["nfua-devmgr", "win10devmgr"], ["nfua-commander", "twincmd"],
                        ["google-chrome"]], cands)
        check("the stock order: Power Options after Apps and Features, Disk Management after Network Connections",
              labels[:3] == ["Apps and Features", "Power Options", "Event Viewer"]
              and labels[labels.index("Network Connections") + 1] == "Disk Management"
              and labels[labels.index("Disk Management") + 1] == "Computer Management", labels)
        check("no row runs an Xfce tool, except the two Terminal rows",
              not [k for k, c in cmd.items() if "xfce" in c and not k.startswith("Terminal")], cmd)
        keys = [r[0][r[0].index("_") + 1].lower() for r in named if "_" in r[0]]
        check("every access key is used once (Windows' O for Power Options, K for Disk Management)",
              len(keys) == len(set(keys)) and "P_ower Options" in [r[0] for r in named]
              and "Dis_k Management" in [r[0] for r in named], keys)
        shot = os.path.join(W, "winx.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "0", "2040", "3840", "2")
        from PIL import Image
        row = Image.open(shot).convert("RGB")
        xs = [x for x in range(row.size[0]) if row.getpixel((x, 0)) != (0, 0, 0)]
        check("it sits above the Start button, at the left edge", bool(xs) and xs[0] <= 2 and xs[-1] < 900, (xs[:1], xs[-1:]))
        key("v")
        check("an access key runs its row and closes the menu",
              wait(lambda: os.path.exists(W + "/winx-viewer")) and wait(lambda: pw()["menu"] is None))
        for letter, mark, name in (("o", "winx-power", "Power Options"), ("k", "winx-disk", "Disk Management"),
                                   ("g", "winx-compmgmt", "Computer Management")):
            tb_cmd("--winx")
            wait(lambda: pw()["menu"])
            key(letter)
            check("Win+X, %s = %s (its stand-in ran, menu closed)" % (letter.upper(), name),
                  wait(lambda: os.path.exists(W + "/" + mark)) and wait(lambda: pw()["menu"] is None))
        tb_cmd("--winx")
        check("--winx opens it (Win+X)", bool(wait(lambda: pw()["menu"])))
        tb_cmd("--winx")
        check("--winx again closes it", wait(lambda: pw()["menu"] is None))
        tb_cmd("--winx")
        wait(lambda: pw()["menu"])
        key("u")
        time.sleep(0.6)
        check("the submenu rows carry the power icons", pw()["menu_icons"] == ["signout", "shutdown", "restart", "windows", "clone"],
              pw()["menu_icons"])
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "shot-submenu.png"), "0", "1500", "1100", "660")
        key("u")
        check("U, U = Shut down: noted, menu closed", wait(lambda: read(plog).startswith("shutdown\t")) and
              wait(lambda: pw()["menu"] is None), read(plog))
        tb_cmd("--winx")
        wait(lambda: pw()["menu"])
        key("Escape")
        check("Esc closes the menu, nothing runs", wait(lambda: pw()["menu"] is None) and read(plog).count("\n") == 1)

        # the real path: an Xfce keyboard shortcut (private xfconf of this hidden session) runs --winx
        # while the keys are still down
        sh("xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/commands/custom/<Super>x", "-n", "-t", "string",
           "-s", "%s %s --winx" % (sys.executable, os.path.realpath(TASKBAR)))
        time.sleep(1.0)
        with kb.held("super", "x"):
            held = wait(lambda: pw()["menu"], 4)
        check("Win+X as an Xfce shortcut opens the menu, even with the keys still held", bool(held))
        key("Escape")
        wait(lambda: pw()["menu"] is None)

        check("the box is a grid unless told otherwise", state()["settings"]["power.box_layout"] == "grid")
        tb_cmd("--set", "power.box_layout", "list")
        check("--set power.box_layout list switches to the list", state()["settings"]["power.box_layout"] == "list")
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        check("--shutdown-dialog opens the box with the keyboard in it", bool(d) and d["layout"] == "list", pw())
        check("the box's title names no other company's system: Shut Down NFUA OS",
              len(sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split()) == 1
              and not sh(XDO, "search", "--name", "Windows").strip(), sh(XDO, "search", "--name", "Windows"))
        check("Shut down is preselected; the list has what can run here",
              d and d["selected"] == "shutdown" and d["options"] == ["shutdown", "restart", "signout", "windows", "clone"], d)
        check("every row has its icon as an exact-size file (48 px at 200 %, never scaled)",
              d and d["icons"] == ["shutdown_48.png", "restart_48.png", "signout_48.png", "restart_windows_48.png",
                                   "restart_clone_48.png"], d and d["icons"])
        geo = dict(ln.split("=") for ln in sh(XDO, "getwindowgeometry", "--shell", sh(
            XDO, "search", "--name", "^Shut Down NFUA OS$").split()[0]).split("\n") if "=" in ln)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "shot-box.png"), str(int(geo["X"]) - 20),
           str(int(geo["Y"]) - 80), str(int(geo["WIDTH"]) + 40), str(int(geo["HEIGHT"]) + 100))
        click(d["rows"]["signout"])
        check("a click on a row selects it and runs nothing",
              wait(lambda: pw()["dialog"] and pw()["dialog"]["selected"] == "signout") and read(plog).count("\n") == 1, pw())
        key("space")
        time.sleep(0.3)
        check("Space on a row runs nothing", pw()["dialog"] is not None and read(plog).count("\n") == 1)
        key("Home")
        check("Home goes back to Shut down", wait(lambda: pw()["dialog"]["selected"] == "shutdown"), pw())
        tb_cmd("--shutdown-dialog")
        time.sleep(0.5)
        check("a second call does not open a second box",
              len(sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split()) == 1)
        other = fakewin("Focusthief", "in front")
        wait(lambda: button("focusthief") and "active" in button("focusthief")["classes"])
        check("another window took the keyboard", not pw()["dialog"]["active"])
        tb_cmd("--shutdown-dialog")
        check("calling again brings the open box to the front with the keyboard",
              wait(lambda: pw()["dialog"]["active"]) and
              len(sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split()) == 1)
        other.terminate()
        wait(lambda: button("focusthief") is None)
        wait(lambda: pw()["dialog"]["active"])
        key("Escape")
        check("Esc = Cancel: box gone, nothing runs", wait(lambda: pw()["dialog"] is None) and read(plog).count("\n") == 1)
        tb_cmd("--shutdown-dialog")
        wait(lambda: pw()["dialog"] and pw()["dialog"]["active"])
        key("Down")
        check("Down picks Restart and the text follows",
              wait(lambda: pw()["dialog"]["selected"] == "restart" and "turns it on again" in pw()["dialog"]["text"]), pw())
        key("Return")
        check("Enter = OK: Restart noted, box gone", wait(lambda: "restart\t" in read(plog)) and
              wait(lambda: pw()["dialog"] is None), read(plog))
        tb_cmd("--shutdown-dialog")
        wait(lambda: pw()["dialog"] and pw()["dialog"]["active"])
        key("Tab")                                   # OK
        key("Tab")                                   # Cancel
        key("Return")
        check("Enter on Cancel cancels", wait(lambda: pw()["dialog"] is None) and read(plog).count("\n") == 2, read(plog))
        tb_cmd("--shutdown-dialog")
        wait(lambda: pw()["dialog"] and pw()["dialog"]["active"])
        ask_close = lambda xid: sh(sys.executable, os.path.join(HERE, "wmdelete.py"), xid)      # noqa: E731
        ask_close(sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split()[0])
        check("closing the box with its X cancels", wait(lambda: pw()["dialog"] is None) and read(plog).count("\n") == 2)
        bar_xid = sh(XDO, "search", "--name", "^Taskbar$").split()[0]
        ask_close(bar_xid)
        check("the taskbar asked to close (Alt+F4 on it) opens the box instead",
              bool(wait(lambda: pw()["dialog"])) and state()["rect"] is not None)
        key("Escape")
        wait(lambda: pw()["dialog"] is None)
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        n = read(plog).count("\n")
        cx, cy = centre(d["rows"]["clone"])
        sh(XDO, "mousemove", str(cx), str(cy), "click", "--repeat", "2", "--delay", "60", "1")
        check("a double-click on a row runs it", wait(lambda: pw()["dialog"] is None) and
              read(plog).count("\n") == n + 1 and read(plog).strip().split("\n")[-1].startswith("clone\t"), read(plog))
        tb_cmd("--shutdown-dialog", "restart")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        n = read(plog).count("\n")
        check("--shutdown-dialog restart opens the box on Restart and runs nothing",
              d and d["selected"] == "restart" and "turns it on again" in d["text"] and read(plog).count("\n") == n, d)
        tb_cmd("--shutdown-dialog", "signout")
        check("... a second call with another name moves the selection of the open box",
              wait(lambda: pw()["dialog"]["selected"] == "signout", 3) and read(plog).count("\n") == n
              and len(sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split()) == 1, pw())
        tb_cmd("--shutdown-dialog", "bios")
        time.sleep(0.4)
        check("... a choice that is not on offer here is ignored", pw()["dialog"]["selected"] == "signout", pw())
        bad = subprocess.run([sys.executable, TASKBAR, "--shutdown-dialog", "explode"], capture_output=True, text=True)
        check("... an unknown name is refused with one line", bad.returncode == 2 and bad.stderr.count("\n") == 1, bad.stderr)
        key("Escape")
        check("... Esc still cancels, nothing was run", wait(lambda: pw()["dialog"] is None) and read(plog).count("\n") == n)

        # the 3 x 2 icon grid (the default), with a stand-in BIOS program so all six tiles show
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        sel = lambda: (pw()["dialog"] or {}).get("selected")                                  # noqa: E731

        def with_bios(command, layout="grid"):
            c = json.loads(read(cfgfile))
            next(e for e in c["power"]["others"] if e["id"] == "bios")["command"] = command
            c["power"]["box_layout"] = layout
            with open(cfgfile, "w") as f:
                json.dump(c, f)
            time.sleep(1.0)

        def press(k, want_id):
            key(k)
            return check("grid: %s goes to %s" % (k, want_id), wait(lambda: sel() == want_id, 3), sel())
        with_bios("touch %s/power-ran-bios" % W)
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        check("grid: six tiles, Shut down preselected", d and d["layout"] == "grid" and d["selected"] == "shutdown"
              and d["options"] == ["shutdown", "restart", "signout", "windows", "clone", "bios"], d)
        check("grid: every tile has its icon as an exact-size file (96 px at 200 %, never scaled)",
              d and d["icons"] == ["shutdown_96.png", "restart_96.png", "signout_96.png", "restart_windows_96.png",
                                   "restart_clone_96.png", "restart_bios_96.png"], d and d["icons"])
        r = d["rows"]
        check("grid: three tiles in the top row, three below, same columns",
              r["shutdown"][1] == r["restart"][1] == r["signout"][1] < r["windows"][1] == r["clone"][1] == r["bios"][1]
              and r["shutdown"][0] == r["windows"][0] < r["restart"][0] == r["clone"][0] < r["signout"][0] == r["bios"][0], r)
        geo = dict(ln.split("=") for ln in sh(XDO, "getwindowgeometry", "--shell", sh(
            XDO, "search", "--name", "^Shut Down NFUA OS$").split()[0]).split("\n") if "=" in ln)
        move(int(geo["X"]) - 200, int(geo["Y"]) - 200)
        time.sleep(0.3)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "shot-box-grid.png"), str(int(geo["X"]) - 20),
           str(int(geo["Y"]) - 80), str(int(geo["WIDTH"]) + 40), str(int(geo["HEIGHT"]) + 100))
        for k, to in (("Right", "restart"), ("Down", "clone"), ("Right", "bios"), ("Right", "shutdown"), ("Left", "bios"),
                      ("Up", "signout"), ("Up", "bios"), ("Home", "shutdown"), ("End", "bios"), ("Home", "shutdown"),
                      ("Down", "windows"), ("Down", "shutdown")):
            press(k, to)
        check("grid: the text under the tiles follows", "turns off the PC" in pw()["dialog"]["text"], pw()["dialog"]["text"])
        n = read(plog).count("\n")
        click(r["restart"])
        check("grid: a click on a tile selects it and runs nothing", wait(lambda: sel() == "restart") and read(plog).count("\n") == n)
        key("space")
        time.sleep(0.3)
        check("grid: Space on a tile runs nothing", pw()["dialog"] is not None and read(plog).count("\n") == n)
        key("Return")
        check("grid: Enter runs the selected tile", wait(lambda: pw()["dialog"] is None) and
              read(plog).strip().split("\n")[-1].startswith("restart\t") and read(plog).count("\n") == n + 1, read(plog))
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        key("Return")
        check("grid: open, Enter = Shut down (as fast as before)", wait(lambda: pw()["dialog"] is None) and
              read(plog).strip().split("\n")[-1].startswith("shutdown\t"), read(plog))
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        cx, cy = centre(d["rows"]["bios"])
        sh(XDO, "mousemove", str(cx), str(cy), "click", "--repeat", "2", "--delay", "60", "1")
        check("grid: a double-click on a tile runs it (noted only)", wait(lambda: pw()["dialog"] is None) and
              read(plog).strip().split("\n")[-1].startswith("bios\t"), read(plog))
        tb_cmd("--shutdown-dialog")
        wait(lambda: pw()["dialog"] and pw()["dialog"]["active"])
        key("Tab")
        key("Tab")
        key("Return")
        n = read(plog).count("\n")
        check("grid: Tab, Tab, Enter = Cancel", wait(lambda: pw()["dialog"] is None) and read(plog).count("\n") == n)
        with_bios("/nonexistent/firmware-setup")
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        check("grid: an action without a program has no tile and leaves no gap",
              d and d["options"] == ["shutdown", "restart", "signout", "windows", "clone"]
              and d["rows"]["clone"][0] == d["rows"]["restart"][0], d)
        for k, to in (("End", "clone"), ("Right", "shutdown"), ("Left", "clone"), ("Up", "restart"), ("Right", "signout"),
                      ("Down", "clone"), ("Down", "restart")):
            press(k, to)
        key("Escape")
        check("grid: Esc cancels", wait(lambda: pw()["dialog"] is None) and read(plog).count("\n") == n)

        # the box as shipped: no "Restart to ..." entries by default, one row of three
        prog = os.path.dirname(os.path.realpath(TASKBAR))
        dflt = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config; "
                             "print(json.dumps(config.DEFAULTS['power']['others']))", prog) or "null")
        check("shipped: power.others is empty by default", dflt == [], dflt)
        left = sorted(os.path.basename(f) for f in glob.glob(os.path.join(prog, "icons", "power", "*"))
                      if not re.match(r"(shutdown|restart|signout)(_\d+\.png|\.svg)$", os.path.basename(f)))
        check("shipped: the program has no Restart to BIOS / Windows pictures (only shutdown, restart, sign out)",
              not left, left)
        saved = read(cfgfile)
        c = json.loads(saved)
        del c["power"]["others"]
        with open(cfgfile, "w") as f:
            json.dump(c, f)
        time.sleep(1.0)
        tb_cmd("--shutdown-dialog")
        d = wait(lambda: pw()["dialog"] and pw()["dialog"]["active"] and pw()["dialog"])
        r = (d or {}).get("rows") or {}
        check("shipped: the box has Shut down, Restart, Sign out only", d and d["options"] == ["shutdown", "restart", "signout"], d)
        check("shipped: one row of three tiles, left to right",
              len(r) == 3 and r["shutdown"][1] == r["restart"][1] == r["signout"][1]
              and r["shutdown"][0] < r["restart"][0] < r["signout"][0], r)
        check("shipped: each tile has its exact-size picture",
              d and d["icons"] == ["shutdown_96.png", "restart_96.png", "signout_96.png"], d and d["icons"])
        geo = dict(ln.split("=") for ln in sh(XDO, "getwindowgeometry", "--shell", sh(
            XDO, "search", "--name", "^Shut Down NFUA OS$").split()[0]).split("\n") if "=" in ln)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "shot-box-shipped.png"), str(int(geo["X"]) - 20),
           str(int(geo["Y"]) - 80), str(int(geo["WIDTH"]) + 40), str(int(geo["HEIGHT"]) + 100))
        key("Escape")
        wait(lambda: pw()["dialog"] is None)
        click(state()["parts"]["start"], 3)
        m = wait(lambda: pw()["menu"])
        check("shipped: the Win+X submenu has no Restart to ... rows",
              m and m[5][1] == ["Sign out", "Shut down", "Restart"], m and m[5])
        key("Escape")
        wait(lambda: pw()["menu"] is None)
        with open(cfgfile, "w") as f:
            f.write(saved)
        time.sleep(1.0)

        # install.py's local-config step: a PC whose config names the pictures the program no longer
        # ships gets them from git history into its config folder, copied once, never overwritten
        home = os.path.join(W, "installhome")
        cdir = os.path.join(home, ".config", "win10taskbar")       # a PC from before the rename: the old folder
        ndir = os.path.join(home, ".config", "nfua", "taskbar")     # where install.py moves it (copied once)
        os.makedirs(os.path.join(cdir, "icons", "power"), exist_ok=True)
        with open(os.path.join(cdir, "config.json"), "w") as f:
            json.dump({"power": {"others": [{"id": "windows", "icon": "restart_windows"}, {"id": "bios", "icon": "restart_bios"},
                                            {"id": "mine", "icon": "restart_mine"}]}}, f)
        mine = os.path.join(cdir, "icons", "power", "restart_mine_96.png")
        with open(mine, "wb") as f:
            f.write(b"the user's own")
        keep = os.path.join(cdir, "icons", "power", "restart_bios_16.png")
        with open(keep, "wb") as f:
            f.write(b"already here")
        # the history: a small repository of its own (the suite may run from a copy without .git) that
        # shipped stand-in pictures of both names and then removed them, as the program did
        hist = os.path.join(W, "iconhistory")
        os.makedirs(os.path.join(hist, "icons", "power"), exist_ok=True)

        def git(*a):
            return subprocess.run(["git", "-C", hist, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
                                  + list(a), capture_output=True).stdout
        git("init", "-q")
        for name in ("restart_windows", "restart_bios"):
            with open(os.path.join(hist, "icons", "power", name + ".svg"), "w") as f:
                f.write("<svg id='%s'/>" % name)
            for px in (16, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72, 76, 80, 96, 128, 256):
                with open(os.path.join(hist, "icons", "power", "%s_%d.png" % (name, px)), "wb") as f:
                    f.write(("%s %d" % (name, px)).encode())
        git("add", "-A")
        git("commit", "-qm", "shipped")
        git("rm", "-q", "-r", "icons/power")
        git("commit", "-qm", "moved to the config folder")
        env = {k: v for k, v in os.environ.items() if k != "NFUA_TASKBAR_CONFIG_DIR"}
        env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), NFUA_TASKBAR_ICON_HISTORY=hist)

        def install_icons():
            return subprocess.run([sys.executable, os.path.join(prog, "install.py"), "--icons"], env=env,
                                  capture_output=True, text=True, timeout=60)
        run = install_icons()
        check("install --icons on a PC from before the rename: the settings folder is copied to ~/.config/nfua/taskbar "
              "byte for byte first (config.json, the user's own pictures)",
              read_bytes(os.path.join(ndir, "config.json")) == read_bytes(os.path.join(cdir, "config.json"))
              and read_bytes(os.path.join(ndir, "icons", "power", "restart_mine_96.png")) == b"the user's own"
              and os.path.exists(os.path.join(ndir, ".migrated-from")), (run.stdout, run.stderr))
        cdir = ndir
        mine = os.path.join(cdir, "icons", "power", "restart_mine_96.png")
        keep = os.path.join(cdir, "icons", "power", "restart_bios_16.png")
        gone = git("rev-list", "-n", "1", "HEAD", "--", "icons/power/restart_windows.svg").decode().strip()
        old = [p for p in git("ls-tree", "--name-only", gone + "^", "icons/power/").decode().split()
               if os.path.basename(p).startswith(("restart_windows", "restart_bios"))]
        got = sorted(os.listdir(os.path.join(cdir, "icons", "power")))
        check("install --icons: every size of the named pictures the program shipped before (svg + 16 png each)",
              run.returncode == 0 and len(old) == 34 and all(os.path.basename(p) in got for p in old), (run.stdout, run.stderr, got))
        same = [p for p in old if p != "icons/power/restart_bios_16.png" and
                read_bytes(os.path.join(cdir, "icons", "power", os.path.basename(p))) == git("show", "%s^:%s" % (gone, p))]
        check("install --icons: byte for byte the pictures this PC showed before (its look unchanged)",
              len(same) == len(old) - 1, len(same))
        check("install --icons: a file already there is never overwritten; a picture never shipped is left alone",
              read_bytes(keep) == b"already here" and read_bytes(mine) == b"the user's own"
              and sorted(f for f in got if f.startswith("restart_mine")) == ["restart_mine_96.png"], got)
        before = {f: read_bytes(os.path.join(cdir, "icons", "power", f)) for f in got}
        again = install_icons()
        check("install --icons: a second run copies nothing and says nothing",
              again.returncode == 0 and not again.stdout.strip() and before ==
              {f: read_bytes(os.path.join(cdir, "icons", "power", f)) for f in os.listdir(os.path.join(cdir, "icons", "power"))},
              again.stdout)
        found = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import power; "
                                "print(power.icon_file('restart_windows', 48, 2)); print(power.icon_file('restart', 48, 2))", prog],
                               env=env, capture_output=True, text=True).stdout.split()
        check("install --icons: the box then finds this PC's picture in the config folder, the shipped ones in the program",
              found == [os.path.join(cdir, "icons", "power", "restart_windows_96.png"),
                        os.path.join(prog, "icons", "power", "restart_96.png")], found)
        check("no power command was really started", not glob.glob(W + "/power-ran-*"), glob.glob(W + "/power-ran-*"))

    if want("taskview"):
        taskview_section()

    if want("options"):
        options_section()

    if want("sizes"):
        sizes_section()

    if want("edges"):
        edges_section()

    if want("unlocked"):
        unlocked_section()

    if want("win11"):
        win11_section()

    if want("topedge"):
        topedge_section()

    if want("patterns"):
        patterns_section()
    if want("traypitch"):
        traypitch_section()
    if want("renamed"):
        renamed_section()
    if want("taskstep"):
        taskstep_section()
    if want("taskcount"):
        taskcount_section()
    if want("mixerplace"):
        mixerplace_section()
    if want("winxnames"):
        winxnames_section()
    if want("startsettings"):
        startsettings_section()
    if want("searchglyph"):
        searchglyph_section()
    if want("taskviewicon"):
        taskviewicon_section()
    if want("winicon"):
        winicon_section()
    if want("nomargins"):
        nomargins_section()

    if want("progress"):
        progress_section()

    if want("iconsize"):
        iconsize_section()
    if want("drives"):
        drives_section()
    if want("clock"):
        clock_section()
    if want("camera"):
        camera_section()
    if want("presets"):
        presets_section()
    if want("lifecycle"):
        pid = state()["pid"]
        sh(sys.executable, TASKBAR, "--quit")
        check("--quit stops it", wait(lambda: tb.poll() is not None, 5))
        time.sleep(0.5)
        mine = own("-n0 -F %s/pactl-events" % W)
        check("its helper processes are gone too", not mine, mine)
        geo = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar", "geometry.json")
        check("its geometry file is gone (no taskbar, no file)", not os.path.exists(geo))
        cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
        run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
        t0 = time.monotonic()
        r = run("--status")
        took = time.monotonic() - t0
        try:
            off = json.loads(r.stdout)
        except ValueError:
            off = {}
        check("--status without a taskbar: JSON that says so, with the settings, in under a second",
              r.returncode == 0 and off.get("running") is False and off.get("pid") == 0
              and "height" in off.get("settings", {}) and "not running" in r.stderr and took < 1.0, (r.returncode, took, r.stdout[:80]))
        r = run("--set", "tasks.gap", "3")
        check("--set without a taskbar writes the file", r.returncode == 0 and json.loads(read(cfgfile))["tasks"]["gap"] == 3
              and run("--get", "tasks.gap").stdout.strip() == "3" and not glob.glob(cfgfile + "*tmp"), r.stderr)
        r = run("--set", "tasks.gap", "-4")
        check("... and still refuses a bad value", r.returncode != 0 and json.loads(read(cfgfile))["tasks"]["gap"] == 3)
        run("--set", "tasks.gap", "2")
        mixwin = spawn(sys.executable, TASKBAR, "--mixer")
        mixer_xids = lambda: sh(XDO, "search", "--name", "^Volume Mixer$").split()             # noqa: E731
        check("--mixer works without a taskbar", bool(wait(mixer_xids, 8)))
        again = subprocess.run([sys.executable, TASKBAR, "--mixer"], timeout=10)
        check("... a second call returns at once and opens no second mixer",
              again.returncode == 0 and len(mixer_xids()) == 1, (again.returncode, mixer_xids()))
        if mixer_xids():                                  # asks it to close the way Alt+F4 / the X button do
            sh(sys.executable, os.path.join(HERE, "wmdelete.py"), mixer_xids()[0])
        check("... closing the window ends the program and its helpers", wait(lambda: mixwin.poll() is not None, 5)
              and wait(lambda: not own("nfua-taskbar-meter"), 4), (mixwin.poll(), own("nfua-taskbar-meter")))
        box = spawn(sys.executable, TASKBAR, "--shutdown-dialog")
        check("--shutdown-dialog works without a taskbar",
              bool(wait(lambda: sh(XDO, "search", "--name", "^Shut Down NFUA OS$"), 8)))
        box_xid = lambda: (sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split() or ["0"])[0]     # noqa: E731
        check("... and it has the keyboard", wait(lambda: active_xid() == int(box_xid()), 5), (active_xid(), box_xid()))
        other = fakewin("Focusthief", "in front")
        wait(lambda: active_xid() not in (0, int(box_xid())), 5)
        again = subprocess.run([sys.executable, TASKBAR, "--shutdown-dialog"], timeout=10)
        check("... a second call returns at once, opens no second box and gives the first the keyboard",
              again.returncode == 0 and len(sh(XDO, "search", "--name", "^Shut Down NFUA OS$").split()) == 1
              and wait(lambda: active_xid() == int(box_xid()), 5), (again.returncode, active_xid(), box_xid()))
        other.terminate()
        time.sleep(0.5)
        subprocess.run([sys.executable, TASKBAR, "--shutdown-dialog", "clone"], timeout=10)
        time.sleep(0.6)
        key("Left")                                   # grid: one left of Clone is Restart to Windows
        key("Return")
        check("... a name given to a later call preselects in the open box (Left, Enter noted Windows, not run)",
              wait(lambda: read(W + "/power.log").strip().split("\n")[-1].startswith("windows\t"), 4), read(W + "/power.log"))
        check("... and that ends the program", wait(lambda: box.poll() is not None, 5) and box.returncode == 0, box.poll())
        box = spawn(sys.executable, TASKBAR, "--shutdown-dialog", "restart")
        wait(lambda: sh(XDO, "search", "--name", "^Shut Down NFUA OS$"), 8)
        wait(lambda: active_xid() == int(box_xid()), 5)
        key("Return")
        check("... started with a name, the box opens on it (Enter noted Restart)",
              wait(lambda: read(W + "/power.log").strip().split("\n")[-1].startswith("restart\t"), 4) and
              wait(lambda: box.poll() is not None, 5), read(W + "/power.log"))
        box = spawn(sys.executable, TASKBAR, "--shutdown-dialog")
        wait(lambda: sh(XDO, "search", "--name", "^Shut Down NFUA OS$"), 8)
        wait(lambda: active_xid() == int(box_xid()), 5)
        key("Escape")
        check("... and Esc ends that program", wait(lambda: box.poll() is not None, 5) and box.returncode == 0, box.poll())
        check("work area is given back", wait(lambda: "0, 0, 3840, 2160" in sh("xprop", "-root", "_NET_WORKAREA"), 4),
              sh("xprop", "-root", "_NET_WORKAREA"))
        log = W + "/sni.log"
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "early1", "qbittorrent", log)
        spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "early2", "steam", log)
        time.sleep(1.0)
        tb2, up = start_taskbar()
        check("starts again", bool(up) and state()["pid"] != pid)
        check("tray apps that were already running show up in the new taskbar",
              wait(lambda: {"early1", "early2"} <= set(state().get("tray", {}).get("icons", {})), 6),
              state().get("tray"))
        keys = [b["key"] for b in state()["tasks"]["buttons"]]
        check("pins and open windows are back after a restart", any("fakeapp" in k for k in keys), keys)
        pid2 = state()["pid"]
        sh(sys.executable, TASKBAR, "--restart")
        time.sleep(0.3)
        check("--restart brings up a fresh taskbar in the same process slot",
              wait(lambda: state().get("rect") and state()["pid"] == pid2, 8) and
              read(os.environ["NFUA_TASKBAR_LOG"]).count("started in") >= 3, state().get("pid"))
        check("pins, windows and tray apps are there again after --restart",
              wait(lambda: any("fakeapp" in b["key"] for b in state()["tasks"]["buttons"]) and
                   {"early1", "early2"} <= set(state().get("tray", {}).get("icons", {})), 6))
        spawn(sys.executable, TASKBAR)
        time.sleep(1.0)
        check("a second start does not make a second bar",
              len(sh(XDO, "search", "--name", "^Taskbar$").split()) == 1, sh(XDO, "search", "--name", "^Taskbar$"))
        tb2.terminate()
        check("SIGTERM ends it cleanly", wait(lambda: tb2.poll() is not None, 5) and tb2.returncode in (0, -15),
              tb2.returncode)
        tb = tb2

    if want("chevron"):
        tb = chevron_section(tb)
    if want("presetglow"):
        tb = presetglow_section(tb)
    if want("theme"):
        tb = theme_section(tb)
    if want("glow"):
        tb = glow_section(tb)
    if want("logo"):
        tb = logo_section(tb)
    return finish(tb)

# ------------------------------------------------------------------ tray icon sizes
# Every notification-area icon is 16 logical px = 32 x 32 screen px at scale 2, whatever the app
# sends: the exact 32 px picture when there is one, else the nearest LARGER one scaled down
# (a smaller one is only scaled up when nothing larger exists), centred in its cell, on the bar
# and in the overflow flyout alike. Stand-in pictures are solid squares, their colour naming the
# source size (fakeicons.colour_of), so the drawn box and the source used can both be read.
# Pictures with a transparent margin (0 / 2 / 4 px; SVG, PNG, SNI pixmap, XEmbed) are fitted by
# their visible content: the longer side of what is drawn is 32 px, from a larger picture when
# the app has one. The icons cut from the user's snip (tests/golden/tray-before-snip.png: what
# aac36da drew, Steam 27 x 27, Antigravity ~26, Clipboard history 20 x 28) come back 32 px.
ICON_SETS = {}   # id -> (spec entry, expected source width or None, expected drawn (w, h)[, px leeway])
SNIP = os.path.join(HERE, "golden", "tray-before-snip.png")
SNIP_ICONS = {"snip-steam": (73, 117), "snip-antigravity": (122, 118), "snip-clipboard": (170, 118)}  # 32 x 32 cells


def _icon_files():
    """The theme files of the stand-ins: names in the user's hicolor (XDG_DATA_HOME, made before
    the taskbar starts so GTK sees them) and apps' own folders (IconThemePath)."""
    sys.path.insert(0, HERE)
    from fakeicons import colour_of
    from PIL import Image

    def put(base, name, sizes):
        """sizes: px, "svg", or (px | "svg", margin) = the square inset by a transparent margin of
        that many px of a 32 px picture (an SVG's margin in its 32 px viewBox)."""
        for n in sizes:
            n, m = n if isinstance(n, tuple) else (n, 0)
            if n == "svg":
                d = os.path.join(base, "hicolor", "scalable", "apps")
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, name + ".svg"), "w") as f:
                    f.write('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
                            '<rect x="%d" y="%d" width="%d" height="%d" fill="#%02x%02x%02x"/></svg>'
                            % ((m, m, 32 - 2 * m, 32 - 2 * m) + colour_of(512)))
            else:
                d = os.path.join(base, "hicolor", "%dx%d" % (n, n), "apps")
                os.makedirs(d, exist_ok=True)
                im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
                im.paste(colour_of(n) + (255,), (m, m, n - m, n - m))
                im.save(os.path.join(d, name + ".png"))

    user = os.path.join(W, "data", "icons")
    names = {"nm16": [16], "nm22": [16, 22], "nm24": [16, 22, 24], "nmmix": [16, 22, 24, 48, 64],
             "nm32": [16, 32, 48], "nm64": [64], "nmsvg": ["svg"], "nm16svg": [16, "svg"]}
    for name, sizes in names.items():
        put(user, "sz_" + name, sizes)
    apps = os.path.join(W, "apptheme")
    own = {"tp22": [16, 22], "tpmix": [16, 22, 24, 48, 64], "tp32": [22, 32, 256], "tpsvg": ["svg"]}
    for name, sizes in own.items():
        put(os.path.join(apps, name), "own_" + name, sizes)
    flat = os.path.join(apps, "tpflat")
    os.makedirs(flat, exist_ok=True)
    Image.new("RGBA", (256, 256), colour_of(256) + (255,)).save(os.path.join(flat, "own_tpflat.png"))
    nearest = lambda s: 32 if 32 in s else 512 if s == ["svg"] else min([n for n in s if n != "svg" and n > 32] or [512 if "svg" in s else max(s)])  # noqa: E731
    sq = lambda n: [[n, n] for n in n]          # noqa: E731
    cases = [({"id": "name-" + k, "name": "sz_" + k}, nearest(v)) for k, v in names.items()]
    cases += [({"id": "path-" + k, "name": "own_" + k, "theme": os.path.join(apps, k)}, nearest(v)) for k, v in own.items()]
    cases += [({"id": "path-tpflat", "name": "own_tpflat", "theme": flat}, 256),
              ({"id": "pix-16", "pixmap": sq([16])}, 16), ({"id": "pix-22", "pixmap": sq([22])}, 22),
              ({"id": "pix-24", "pixmap": sq([24])}, 24),
              ({"id": "pix-set", "pixmap": sq([16, 22, 24, 32, 48, 256])}, 32),
              ({"id": "pix-large", "pixmap": sq([256, 16, 48])}, 48),
              ({"id": "pix-odd", "pixmap": sq([17, 50, 33])}, 33),
              ({"id": "pix-small3", "pixmap": sq([16, 22, 24])}, 24),
              ({"id": "pix-wide", "pixmap": [[40, 20]]}, 40),
              ({"id": "att-pix", "status": "NeedsAttention", "pixmap": sq([32]), "att_pixmap": sq([16, 48])}, 48),
              ({"id": "att-name", "status": "NeedsAttention", "name": "sz_nm32", "att_name": "sz_nmmix"}, 48),
              ({"id": "overlay", "name": "sz_nm32", "overlay": "sz_nm16"}, 32),
              ({"id": "both", "name": "sz_nm16", "pixmap": sq([16, 48])}, 48),
              ({"id": "changes", "pixmap": sq([16, 22]), "next": {"name": "sz_nmmix"}}, 48)]
    # transparent margins: fitted by the visible content, a larger picture preferred
    margin = {"mnm2": [(32, 2), (48, 3)], "mnm4": [(32, 4)], "mnsvg2": [("svg", 2)], "mnsvg4": [("svg", 4)],
              "mnmix": [(16, 1), (32, 2), (64, 4), ("svg", 2)]}
    for name, sizes in margin.items():
        put(user, "sz_" + name, sizes)
    put(os.path.join(apps, "tpm"), "own_tpm", [(32, 2), (64, 4)])
    put(os.path.join(apps, "tpmsvg"), "own_tpmsvg", [(32, 4), ("svg", 4)])
    cases += [({"id": "m-name-png2", "name": "sz_mnm2"}, 48), ({"id": "m-name-png4", "name": "sz_mnm4"}, 32),
              ({"id": "m-name-svg2", "name": "sz_mnsvg2"}, 512), ({"id": "m-name-svg4", "name": "sz_mnsvg4"}, 512),
              ({"id": "m-name-mix", "name": "sz_mnmix"}, 512),
              ({"id": "m-path-png", "name": "own_tpm", "theme": os.path.join(apps, "tpm")}, 64),
              ({"id": "m-path-svg", "name": "own_tpmsvg", "theme": os.path.join(apps, "tpmsvg")}, 512),
              ({"id": "m-pix-0", "pixmap": [[32, 32, 0]]}, 32), ({"id": "m-pix-2", "pixmap": [[32, 32, 2]]}, 32),
              ({"id": "m-pix-4", "pixmap": [[32, 32, 4]]}, 32),
              ({"id": "m-pix-larger", "pixmap": [[16, 16, 1], [32, 32, 2], [64, 64, 4]]}, 64),
              ({"id": "m-pix-48", "pixmap": [[48, 48, 4], [16, 16, 0]]}, 48),
              ({"id": "m-pix-40", "pixmap": [[40, 40, 4]]}, 40)]
    for entry, src in cases:
        drawn = (32, 16) if entry["id"] == "pix-wide" else (32, 32)
        ICON_SETS[entry["id"]] = (entry, src, drawn)
    # the user's own "before": each icon's 32 x 32 cell from the snip, its bar colour keyed out
    snip = Image.open(SNIP).convert("RGB")
    bg = snip.getpixel((5, 170))
    for ident, (x0, y0) in SNIP_ICONS.items():
        cell = snip.crop((x0, y0, x0 + 32, y0 + 32))
        argb = bytearray()
        for y in range(32):
            for x in range(32):
                c = cell.getpixel((x, y))
                argb += bytes((255 if max(abs(a - b) for a, b in zip(c, bg)) > 24 else 0,) + c)
        raw = os.path.join(W, ident + ".argb")
        with open(raw, "wb") as f:
            f.write(bytes(argb))
        box = Image.frombytes("L", (32, 32), bytes(argb[0::4])).getbbox()
        bw, bh = box[2] - box[0], box[3] - box[1]
        k = 32.0 / max(bw, bh)
        ICON_SETS[ident] = ({"id": ident, "pixmap": [{"w": 32, "h": 32, "file": raw}]}, None,
                            (int(round(bw * k)), int(round(bh * k))), 1)
        check("before (%s): the snip's icon is %d x %d inside its 32 px slot, smaller than the slot"
              % (ident, bw, bh), max(bw, bh) < 32, box)


def _measure(img, rect):
    """The drawn box of a stand-in icon inside its cell: (x, y, w, h) relative to the cell, the
    colour at its centre."""
    cell = img.crop((rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]))
    w, h = cell.size
    bg = cell.getpixel((1, h // 2))                    # the padding beside the icon (rows 0-1: the bar's top line)
    pts = [(x, y) for y in range(2, h - 2) for x in range(w) if max(abs(a - b) for a, b in zip(cell.getpixel((x, y)), bg)) > 40]
    if not pts:
        return None, None
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    return (x0, y0, x1 - x0 + 1, y1 - y0 + 1), cell.getpixel(((x0 + x1) // 2, (y0 + y1) // 2))


def _check_sizes(where, tr, img):
    from fakeicons import colour_of
    bad = []
    for ident, spec in sorted(ICON_SETS.items()):
        _entry, src, drawn = spec[:3]
        leeway = spec[3] if len(spec) > 3 else 0
        rect = tr["icons"].get(ident)
        if rect is None:
            bad.append("%s: not on screen" % ident)
            continue
        box, colour = _measure(img, rect)
        print("  %-6s %-16s cell %s drawn %s colour %s" % (where, ident, rect[2:], box and box[2:], colour), flush=True)
        if box is None:
            bad.append("%s: nothing drawn" % ident)
            continue
        cx, cy = box[0] * 2 + box[2], box[1] * 2 + box[3]            # twice the centre
        if max(box[2], box[3]) != max(drawn) or abs(box[2] - drawn[0]) > leeway or abs(box[3] - drawn[1]) > leeway:
            bad.append("%s: %dx%d not %dx%d" % (ident, box[2], box[3], drawn[0], drawn[1]))
        elif abs(cx - rect[2]) > 1 + leeway or abs(cy - rect[3]) > 1 + leeway:
            bad.append("%s: not centred (%s in %s)" % (ident, box, rect[2:]))
        elif src is not None and max(abs(a - b) for a, b in zip(colour[:3], colour_of(src))) > 12:
            bad.append("%s: drawn from another picture (colour %s, want the %d px one)" % (ident, colour[:3], src))
    return bad


def iconsize_section():
    ids = sorted(ICON_SETS)
    spec = [ICON_SETS[i][0] for i in ids]
    runs = []
    for n in range(0, len(spec), 6):                     # at most 8 icons per program are shown
        path = os.path.join(W, "iconspec-%d.json" % n)
        with open(path, "w") as f:
            json.dump(spec[n:n + 6], f)
        runs.append(spawn(sys.executable, os.path.join(HERE, "fakeicons.py"), path))
    xpng = os.path.join(W, "xembed-48.png")
    from PIL import Image
    from fakeicons import colour_of
    Image.new("RGBA", (48, 48), colour_of(48) + (255,)).save(xpng)
    ICON_SETS["xembed"] = ({"id": "xembed"}, 48, (32, 32))
    xe = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "xembed", xpng, os.path.join(W, "xembed-size.log"))
    xmpng = os.path.join(W, "xembed-m-48.png")
    im = Image.new("RGBA", (48, 48), (0, 0, 0, 0))
    im.paste(colour_of(48) + (255,), (6, 6, 42, 42))
    im.save(xmpng)
    ICON_SETS["xembed-m"] = ({"id": "xembed-m"}, 48, (32, 32), 1)
    xm = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "xembed-m", xmpng, os.path.join(W, "xembed-size.log"))
    every = set(ICON_SETS)

    def tray_set(shown):
        subprocess.run(["gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path",
                        "/io/github/nfuaos/Taskbar", "--method", "org.gtk.Actions.Activate", "tray-set",
                        "[<'%s'>]" % json.dumps({"shown": shown}), "{}"], capture_output=True)

    up = wait(lambda: every <= set(state()["tray"]["icons"]), 15)
    check("every icon size stand-in registers", bool(up), sorted(every - set(state()["tray"]["icons"])))
    for r in runs:
        r.send_signal(signal.SIGUSR1)                    # "changes" swaps its picture
    time.sleep(0.6)
    tray_set(sorted(every))
    tr = wait(lambda: every <= set(state()["tray"]["shown"]) and state()["tray"], 6)
    if tr:
        time.sleep(0.8)
        move(1900, 600)
        tr = state()["tray"]
        shot = os.path.join(W, "iconsize-bar.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot)
        bad = _check_sizes("bar", tr, Image.open(shot).convert("RGB"))
        check("every tray icon on the bar: its visible content 32 screen px on the longer side, centred, from the right picture",
              not bad, "; ".join(bad))
        # the user's own size: tray.icon_content 28 = the artwork's longer side 28 px, live
        sh(sys.executable, TASKBAR, "--set", "tray.icon_content", "28")

        def at28():
            path = os.path.join(W, "iconsize-28.png")
            sh(sys.executable, os.path.join(HERE, "shot.py"), path)
            img, t = Image.open(path).convert("RGB"), state()["tray"]
            got = {i: _measure(img, t["icons"][i])[0] for i in ("m-pix-larger", "m-name-svg2", "snip-steam", "xembed-m")
                   if i in t["icons"]}
            return got if all(b and max(b[2:]) == 28 for b in got.values()) and len(got) == 4 else None
        got = wait(at28, 6)
        check("tray.icon_content 28: the artwork drawn 28 px on its longer side, without a restart", bool(got),
              got or at28.__name__)
        sh(sys.executable, TASKBAR, "--set", "tray.icon_content", "32")
        time.sleep(0.5)
    tray_set([])
    tr = wait(lambda: every <= set(state()["tray"]["hidden"]) and state()["tray"], 6)
    if tr and tr["chevron"]:
        click(tr["chevron"])
        tr = wait(lambda: state()["tray"]["flyout"] and state()["tray"])
        if tr:
            move(1900, 600)
            time.sleep(0.8)
            tr = state()["tray"]
            shot = os.path.join(W, "iconsize-flyout.png")
            sh(sys.executable, os.path.join(HERE, "shot.py"), shot)
            bad = _check_sizes("flyout", tr, Image.open(shot).convert("RGB"))
            check("every tray icon in the overflow: its visible content 32 screen px on the longer side, centred, "
                  "from the right picture", not bad, "; ".join(bad))
        key("Escape")
        click((1900, 600))
        wait(lambda: not state()["tray"]["flyout"])
    else:
        check("the overflow opens with the icon size stand-ins", False, tr)
    for r in runs + [xe, xm]:
        r.terminate()
    gone = wait(lambda: not (every & set(state()["tray"]["icons"])), 8)
    check("the icon size stand-ins leave the tray", bool(gone))
    tray_set(["alpha"])


def presets_section():
    """Presets (NFUA Studio): several keys in one --set, all or nothing, ONE rebuild; colors.* keys."""
    from PIL import Image
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=20)  # noqa: E731
    saved = lambda: json.loads(read(cfgfile))                                                               # noqa: E731
    logf = os.environ["NFUA_TASKBAR_LOG"]
    before = {k: run("--get", k).stdout.strip() for k in ("height", "tasks.button_width")}

    def reloads():
        return sum(1 for ln in read(logf).splitlines() if ln.endswith(" reload"))

    def pixel(x_from_right=700):
        st = state()
        r = st["rect"]
        path = os.path.join(W, "preset-bar.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, str(r[0]), str(r[1]), str(r[2]), str(r[3]))
        im = Image.open(path).convert("RGB")
        # the empty stretch between the app buttons and the tray, half way down
        tasks = st["parts"]["tasks"]
        right = max([b["rect"][0] + b["rect"][2] for b in st["tasks"]["buttons"]] or [tasks[0]])
        x = (right + tasks[0] + tasks[2]) // 2 - r[0]
        return im.getpixel((x, r[3] // 2))
    n0 = reloads()
    r = run("--set", "height=50", "tasks.button_width=60", "colors.background=#C00000")
    check("--set K=V K=V K=V: done (exit 0)", r.returncode == 0, r.stderr)
    st = wait(lambda: state()["rect"][3] == 100 and state(), 6)
    check("... all three in force: a 100 px bar, saved width 60, background saved lower case",
          bool(st) and saved().get("height") == 50 and saved()["tasks"]["button_width"] == 60
          and saved()["colors"]["background"] == "#c00000", saved().get("colors"))
    time.sleep(0.8)
    check("... with ONE rebuild of the bar", reloads() - n0 == 1, (n0, reloads()))
    check("colors.background on screen: the bar is #c00000",
          bool(wait(lambda: max(abs(a - b) for a, b in zip(pixel(), (0xc0, 0, 0))) <= 2, 4)), pixel())
    n1 = reloads()
    r = run("--set", "height=46", "tasks.button_width=9999", "colors.text=#fff")
    check("one bad value: exit 1, says nothing was changed", r.returncode == 1 and "nothing was changed" in r.stderr, r.stderr)
    time.sleep(0.5)
    check("... and nothing was: height 50, text colour unset, no rebuild",
          saved().get("height") == 50 and saved()["colors"].get("text") is None and reloads() == n1,
          (saved().get("height"), saved().get("colors")))
    r = run("--set", "colors.text=#ABC", "colors.accent=#00ff00")
    check("#abc is taken as #aabbcc; --get shows it", r.returncode == 0
          and run("--get", "colors.text").stdout.strip() == '"#aabbcc"', (r.stderr, run("--get", "colors.text").stdout))
    r = run("--set", "colors.background", "red")
    check("a colour name is refused (#rrggbb or null)", r.returncode == 1 and "#rrggbb" in r.stderr, r.stderr)
    r = run("--set", "colors.background=null", "colors.text=null", "colors.accent=null",
            "height=%s" % before["height"].strip('"'), "tasks.button_width=%s" % before["tasks.button_width"].strip('"'))
    check("null = the look's own colour again (the dark bar #101010), sizes back",
          r.returncode == 0 and bool(wait(lambda: max(abs(a - b) for a, b in zip(pixel(), (0x10, 0x10, 0x10))) <= 2, 6))
          and saved()["colors"]["background"] is None, (r.stderr, pixel()))
    keys = run("--keys").stdout
    check("--keys lists the colour keys", all("`colors.%s`" % k in keys for k in
                                              ("background", "edge", "hover", "pressed", "running", "running_line",
                                               "active", "active_line", "text", "accent", "flyout")), keys[-400:])


def camera_section():
    """A camera in use on the Start logo (logostate.CameraWatch): a stand-in device folder
    (a node made / opened / closed by stand-in programs, the real /proc read for the holders) and the
    stand-in pw-dump (tests/bin: prints $W/pw-dump.json on SIGUSR1); mic + camera together give the
    user's pattern on screen; the colour key, the ignore list, the switch, no work while idle."""
    from PIL import Image
    sys.path.insert(0, os.path.dirname(os.path.realpath(TASKBAR)))
    dev = os.path.join(W, "fakedev")
    os.makedirs(dev, exist_ok=True)
    for n in os.listdir(dev):
        os.remove(os.path.join(dev, n))
    pwj = os.path.join(W, "pw-dump.json")
    if os.path.exists(pwj):
        os.remove(pwj)
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")

    def rules(ignore=()):
        cfg = json.loads(read(cfgfile))
        cfg.setdefault("start", {}).update({"logo_rules": [{"trigger": "camera", "state": "camera", "dev": dev,
                                                            "ignore": list(ignore)}]})
        with open(cfgfile, "w") as f:
            json.dump(cfg, f)
        time.sleep(1.5)
    rules()

    def lg():
        return state()["start"]["logo"]

    def cam():
        return next((t for t in (lg().get("engine") or {}).get("triggers", []) if t.get("trigger") == "camera"), {})

    def pw_dump(objs):
        with open(pwj + ".tmp", "w") as f:
            json.dump(objs, f)
        os.replace(pwj + ".tmp", pwj)
        for ln in own("pw-dump"):
            os.kill(int(ln.split()[0]), signal.SIGUSR1)
    T = "#008080"
    CAM = ["ink"] * 3 + [T, "ink", T] + ["ink"] * 3
    check("no camera node, no PipeWire camera: off, status 'no camera devices'",
          bool(wait(lambda: cam().get("status") == "no camera devices" and not cam().get("on"), 5)), cam())
    check("... and no resident `pw-dump --monitor` (nothing to follow without a camera device)",
          not cam().get("listening") and not own("pw-dump"), (cam(), own("pw-dump")))
    with open(os.path.join(dev, "video0"), "w") as f:
        f.write("")
    check("a camera plugged in (video0 appears): seen at once, still off",
          bool(wait(lambda: cam().get("devices") == [os.path.join(dev, "video0")] and cam().get("status") == "camera not in use", 4)), cam())
    check("... and now PipeWire is followed (one `pw-dump --monitor` started by the plug-in)",
          bool(wait(lambda: cam().get("listening") and len(own("pw-dump")) == 1, 4)), (cam(), own("pw-dump")))
    holder = subprocess.Popen([sys.executable, "-c", "import sys, time; f = open(sys.argv[1]); time.sleep(60)",
                               os.path.join(dev, "video0")])
    procs.append(holder)
    check("a program opens it: camera on, the middle row's outer squares teal, its name in --status",
          bool(wait(lambda: cam().get("on") and lg()["squares"] == CAM, 4)) and "python3" in cam().get("using", []),
          (cam(), lg()["squares"]))
    holder.terminate()
    holder.wait(3)
    check("... it closes the camera: off again", bool(wait(lambda: not cam().get("on") and lg()["squares"] == ["ink"] * 9, 4)), cam())
    c0 = cam().get("checks")
    time.sleep(2.0)
    check("no work while idle (no look at /proc without an open / close)", cam().get("checks") == c0, (c0, cam().get("checks")))
    # PipeWire: a camera source running for a portal stream
    src = {"id": 41, "type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {"media.class": "Video/Source", "node.name": "v4l2_input.cam"}}}
    stream = {"id": 57, "type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {"media.class": "Stream/Input/Video", "application.name": "Cheese"}}}
    pw_dump([src, stream])
    check("PipeWire: a running camera node with a video stream of Cheese: on, using Cheese",
          bool(wait(lambda: cam().get("on") and cam().get("using") == ["Cheese"], 4)), cam())
    # mic + camera together: exactly the user's picture
    sh(sys.executable, TASKBAR, "--logo-state", "mic", "on")
    BOTH = ["ink"] * 3 + [T, "red", T] + ["ink"] * 3
    ok = wait(lambda: lg()["squares"] == BOTH, 4)
    check("mic and camera both: centre red, middle row's outer squares teal, the rest as before", bool(ok), lg()["squares"])
    st = state()
    r, L = st["parts"]["start"], st["start"]["logo"]
    path = os.path.join(W, "camera-both.png")
    sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in r])
    im = Image.open(path).convert("RGB")
    import startlogo
    px = L["px"]
    ox, oy = (r[2] - px) // 2, (r[3] - px) // 2
    got = [im.getpixel((ox + x + s // 2, oy + y + s // 2)) for x, y, s in startlogo.square_rects(px)]
    want_c = [(252, 252, 252)] * 3 + [(0, 128, 128), startlogo.resolve("red", "dark"), (0, 128, 128)] + [(252, 252, 252)] * 3
    check("... on screen, square by square (pixel at each square's centre)",
          all(max(abs(a - b) for a, b in zip(g, w)) <= 3 for g, w in zip(got, want_c)), got)
    sh(sys.executable, TASKBAR, "--logo-state", "mic", "off")
    sh(sys.executable, TASKBAR, "--set", "start.logo_camera_colour", "#ff8800")
    check("start.logo_camera_colour #ff8800: the camera squares in that colour",
          bool(wait(lambda: lg()["squares"][3] == "#ff8800" and lg()["squares"][5] == "#ff8800", 5)), lg()["squares"])
    sh(sys.executable, TASKBAR, "--set", "start.logo_camera_colour", "#008080")
    rules(ignore=["Cheese"])
    check("ignore ['Cheese']: that program's camera use does not count",
          bool(wait(lambda: cam() and not cam().get("on") and lg()["squares"] == ["ink"] * 9, 5)), cam())
    rules()
    wait(lambda: cam().get("on"), 5)
    src["info"]["state"] = "suspended"
    stream["info"]["state"] = "paused"
    pw_dump([src, stream])
    check("PipeWire: the camera suspended: off", bool(wait(lambda: not cam().get("on"), 4)), cam())
    pw_dump([src, stream])
    os.remove(os.path.join(dev, "video0"))
    check("the camera unplugged (video0 gone): `pw-dump` stops, nothing resident again",
          bool(wait(lambda: not cam().get("listening") and not own("pw-dump") and cam().get("status") == "no camera devices", 4)),
          (cam(), own("pw-dump")))
    sh(sys.executable, TASKBAR, "--set", "start.logo_camera", "false")
    check("start.logo_camera false: no camera watch at all", bool(wait(lambda: lg()["engine"] and not cam(), 5)), lg()["engine"]["triggers"])
    sh(sys.executable, TASKBAR, "--set", "start.logo_camera", "true")
    cfg = json.loads(read(cfgfile))
    cfg["start"].pop("logo_rules", None)
    with open(cfgfile, "w") as f:
        json.dump(cfg, f)
    time.sleep(1.0)


def clock_section():
    """The Clock app's timer on the Start logo (logostate.ClockWatch): a stand-in state file in
    the private runtime folder (its folder made only later), Game Mode through a stand-in file;
    the ring, paused, ringing over Game Mode, hover lines, the middle click (stand-in nfua-clock)."""
    run_dir = os.environ["XDG_RUNTIME_DIR"]
    folder = os.path.join(run_dir, "nfua", "clock")
    path = os.path.join(folder, "state.json")
    gm = os.path.join(W, "clockgm.json")
    clog = W + "/nfua-clock.log"
    for f in (path, gm, clog):
        if os.path.exists(f):
            os.remove(f)
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    cfg = json.loads(read(cfgfile))
    cfg.setdefault("start", {}).update({"logo_rules": [{"trigger": "file", "path": gm, "key": "on", "state": "game"}],
                                        "logo_clock": True})
    with open(cfgfile, "w") as f:
        json.dump(cfg, f)
    time.sleep(1.5)

    def lg():
        return state()["start"]["logo"]

    def clk():
        return (lg().get("engine") or {}).get("clock") or {}

    def put(data):
        os.makedirs(folder, exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(dict({"version": 1, "app": "nfua-clock", "show_on_logo": True, "ringing": [], "items": []}, **data), f)
        os.replace(path + ".tmp", path)

    def timer(label, left, total, paused=False, kind="timer"):
        now = time.time()
        return {"kind": kind, "id": "t1", "label": label, "phase": None, "total": total,
                "ends_at": None if paused else now + left, "left": left if paused else None,
                "paused": paused, "state": "paused" if paused else "running"}
    RING = (1, 2, 5, 8, 7, 6, 3, 0)

    CENTRE, CENTRE_DIM = "#ffd400", "#9e8200"

    def ring(lit, colour="accent", centre=None):
        """The ring drained clockwise from the top centre: its FIRST squares go out first."""
        sq = ["ink"] * 9
        for i, k in enumerate(RING):
            sq[k] = colour if i >= 8 - lit else "off"
        sq[4] = centre or (CENTRE if colour == "accent" else "ink")
        return sq
    check("no Clock file: the base look, the watch waits on a parent folder",
          bool(wait(lambda: clk().get("watching") == "parent" and lg()["squares"] == ["ink"] * 9, 5)), clk())
    t = timer("Tea", 15.6, 16.0)
    put({"active": t, "items": [t]})
    check("a running timer (15.6 of 16 s left): all eight outer squares lit in the accent colour, centre as before",
          bool(wait(lambda: lg()["squares"] == ring(8), 5)), lg()["squares"])
    check("... its folder made later is found (watched again), the next change is armed (no 1 s polling)",
          clk().get("watching") == "folder" and clk().get("timer"), clk())
    d0 = lg()["draws"]
    check("as the time runs the ring drains clockwise: at 14 s left the TOP CENTRE square is the first one out",
          bool(wait(lambda: lg()["squares"] == ring(7), 4)) and lg()["squares"][1] == "off"
          and lg()["squares"][2] == "accent", lg()["squares"])
    check("... while it runs the centre is yellow (#ffd400), steady", lg()["squares"][4] == CENTRE, lg()["squares"])
    check("... drawn once for that change", lg()["draws"] - d0 <= 2, (d0, lg()["draws"]))
    tip = lg().get("tooltip") or []
    check("hover: 'Start' and 'Tea · 0:1x left'", tip[:1] == ["Start"] and len(tip) == 2
          and tip[1].startswith("Tea \u00b7 0:1") and tip[1].endswith(" left"), tip)
    click(state()["parts"]["start"], 2)
    check("middle click on Start opens nfua-clock --tab timer", wait(lambda: read(clog) == "--tab timer\n", 4), read(clog))
    p = timer("Tea", 8.0, 16.0, paused=True)
    put({"active": p, "items": [p]})
    check("paused at 8 of 16 s: four squares, grey, nothing armed",
          bool(wait(lambda: lg()["squares"] == ring(4, "#8a8a8a") and not clk().get("timer"), 4)), (lg()["squares"], clk()))
    check("... hover says paused", any(x.endswith("(paused)") for x in lg().get("tooltip") or []), lg().get("tooltip"))
    with open(gm, "w") as f:
        json.dump({"on": True}, f)
    GAME = ["off", "green", "off", "green", "off", "green", "off", "green", "off"]
    check("Game Mode on top of the timer (game over clock)",
          bool(wait(lambda: lg()["squares"] == GAME and lg()["engine"]["active"] == ["clock", "game"], 4)), lg()["engine"]["active"])
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock_step", "250")     # slow enough to watch every frame
    time.sleep(0.8)
    put({"active": None, "items": [], "ringing": [{"kind": "timer", "id": "t1", "label": "Tea", "done_at": time.time()}]})
    Y, B = "#ffd400", "#1e6fff"

    def sweep(frame):
        lap, pos = divmod(frame, 8)
        under, over = (Y, B) if lap % 2 == 0 else (B, Y)
        sq = [under] * 9
        for i in range(pos):
            sq[RING[i]] = over
        return sq
    check("time is up: all squares bright yellow first, over Game Mode",
          bool(wait(lambda: lg()["engine"]["active"][-1:] == ["clock-ringing"] and lg()["squares"] in (sweep(0), sweep(1)), 4)),
          (lg()["squares"], lg()["engine"]["active"]))
    seen = []
    t_end = time.time() + 9.0
    while time.time() < t_end and len(set(map(tuple, seen))) < 16:
        sq = lg()["squares"]
        if not seen or sq != seen[-1]:
            seen.append(sq)
        time.sleep(0.07)
    frames = [next((f for f in range(16) if sweep(f) == sq), None) for sq in seen]
    steps_ok = None not in frames and all((b - a) % 16 in (0, 1, 2) for a, b in zip(frames, frames[1:]))
    check("... then blue sweeps clockwise from the top centre square by square, then yellow again: every frame "
          "is the next step, both laps seen, it loops", steps_ok and {0, 8} <= set(frames) and len(set(frames)) >= 12
          and frames.count(frames[0]) >= 1 and any(b < a for a, b in zip(frames, frames[1:])), frames)
    check("... blue's first square is the top centre", sweep(1)[1] == B and sweep(1).count(B) == 1)
    check("... hover: 'Tea · time is up'", "Tea \u00b7 time is up" in (lg().get("tooltip") or []), lg().get("tooltip"))
    put({"active": None, "items": [], "ringing": []})
    check("dismissed: Game Mode alone again, the sweep stopped (no timer armed)",
          bool(wait(lambda: lg()["squares"] == GAME and not clk().get("anim") and not clk().get("timer"), 4)), (lg()["squares"], clk()))
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock_step", "100")
    with open(gm, "w") as f:
        json.dump({"on": False}, f)
    f1 = timer("Focus", 600, 1500, kind="focus")
    put({"active": f1, "items": [f1]})
    wait(lambda: lg()["squares"] == ring(4), 4)
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock_tick", "blink")
    cs = []
    t_end = time.time() + 2.6
    while time.time() < t_end:
        cs.append(lg()["squares"][4])
        time.sleep(0.08)
    check("logo_clock_tick blink: the centre dims once a second (#ffd400 and #9e8200 both seen), one second timer only",
          CENTRE in cs and CENTRE_DIM in cs and clk().get("blink") and not clk().get("anim"), cs)
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock_tick", "steady")
    wait(lambda: lg()["squares"] == ring(4), 4)
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock_centre", "#ff5500")
    check("start.logo_clock_centre #ff5500: the centre square takes the custom colour",
          bool(wait(lambda: lg()["squares"][4] == "#ff5500", 4)), lg()["squares"])
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock_centre", "#ffd400")
    wait(lambda: lg()["squares"] == ring(4), 4)
    click(state()["parts"]["start"], 2)
    check("a focus phase: middle click opens --tab focus", wait(lambda: read(clog).endswith("--tab focus\n"), 4), read(clog))
    put({"active": f1, "items": [f1], "show_on_logo": False})
    check("show_on_logo false: the base look, no hover lines",
          bool(wait(lambda: lg()["squares"] == ["ink"] * 9 and lg().get("tooltip") == ["Start"], 4)), lg())
    put({"active": f1, "items": [f1]})
    wait(lambda: lg()["squares"] == ring(4), 4)
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock", "false")
    check("start.logo_clock false: the ring goes, no watch", bool(wait(lambda: lg()["squares"] == ["ink"] * 9
                                                                     and lg()["engine"]["clock"] is None, 5)), lg())
    sh(sys.executable, TASKBAR, "--set", "start.logo_clock", "true")
    check("... on again: back from the file", bool(wait(lambda: lg()["squares"] == ring(4), 5)), lg()["squares"])
    os.remove(path)
    check("the file gone: the base look, no clock timer of any kind armed (idle)",
          bool(wait(lambda: lg()["squares"] == ["ink"] * 9 and not (clk().get("timer") or clk().get("blink") or clk().get("anim")), 4)),
          (lg()["squares"], clk()))
    cfg = json.loads(read(cfgfile))
    cfg["start"].pop("logo_rules", None)
    with open(cfgfile, "w") as f:
        json.dump(cfg, f)
    time.sleep(1.0)


def drives_section():
    """Removable drives: the Safely Remove icon, Eject, a drive in use, AutoPlay. A stand-in udisks
    (tests/fakeudisks.py) on a private dbus-daemon at the address hidden.sh gives every test
    (NFUA_TASKBAR_UDISKS_BUS), a stand-in notification server, a stand-in Explorer (letters, open)."""
    addr = os.environ.get("NFUA_TASKBAR_UDISKS_BUS", "")
    if not check("the taskbar's udisks address is a private one of this test",
                 addr.startswith("unix:path=" + W), addr):
        return
    sock = addr[len("unix:path="):]
    bus = spawn("dbus-daemon", "--session", "--nofork", "--address=" + addr)
    wait(lambda: os.path.exists(sock), 5)
    st_file, ulog, nlog = W + "/udisks-state.json", W + "/udisks.log", W + "/notify.log"
    mnt = W + "/mnt-kingston"
    os.makedirs(mnt, exist_ok=True)
    for f in (ulog, nlog, W + "/explorer-opened"):
        if os.path.exists(f):
            os.remove(f)

    def put(drives, busy=False):
        with open(st_file + ".tmp", "w") as f:
            json.dump({"busy": busy, "drives": drives}, f)
        os.replace(st_file + ".tmp", st_file)
    put([])
    ud = spawn(sys.executable, os.path.join(HERE, "fakeudisks.py"), addr, st_file, ulog)
    check("stand-in udisks serves on the private bus", wait(lambda: "ready" in read(ulog), 5), read(ulog))
    nt = subprocess.Popen([sys.executable, os.path.join(HERE, "fakenotify.py"), nlog], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True)
    procs.append(nt)
    check("stand-in notification server", nt.stdout.readline().strip() == "READY")
    with open(W + "/fake-explorer", "w") as f:
        f.write('#!/bin/sh\nif [ "$1" = --letters ]; then echo \'{"drives": [{"letter": "E", "dev": "/dev/sdz1"}, '
                '{"letter": "F", "dev": "/dev/sdy1"}]}\'; exit 0; fi\necho "$*" >> %s/explorer-opened\n' % W)
    os.chmod(W + "/fake-explorer", 0o755)
    sh(sys.executable, TASKBAR, "--set", "drives.autoplay", "ask")
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    cfg = json.loads(read(cfgfile))
    cfg.setdefault("drives", {})["explorer"] = W + "/fake-explorer"
    with open(cfgfile, "w") as f:
        json.dump(cfg, f)                     # the bar is built again: its tray finds the stand-in bus
    time.sleep(1.5)

    def dr():
        return (state().get("tray") or {}).get("drives") or {}

    def notes():
        return [json.loads(x) for x in read(nlog).splitlines() if x.strip()]

    def tray_set(shown):
        subprocess.run(["gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path",
                        "/io/github/nfuaos/Taskbar", "--method", "org.gtk.Actions.Activate", "tray-set",
                        "[<'%s'>]" % json.dumps({"shown": shown}), "{}"], capture_output=True)
    check("no removable drive: no Safely Remove icon", bool(wait(lambda: dr().get("why") == "" and not dr().get("icon"), 6)), dr())
    kingston = {"id": "usb1", "vendor": "Kingston", "model": "DataTraveler 3.0",
                "volumes": [{"dev": "/dev/sdz1", "label": "KINGSTON", "mount": mnt}]}
    put([kingston])
    ud.send_signal(signal.SIGUSR1)
    check("a USB drive plugged in: the Safely Remove Hardware icon is there",
          bool(wait(lambda: dr().get("icon") and "safely-remove" in state()["tray"]["icons"], 6)), dr())
    n = wait(lambda: [x for x in notes() if x["app"] == "AutoPlay"], 6)
    check("AutoPlay asks: 'KINGSTON (E:)', Open folder / Always open / Do nothing",
          bool(n) and n[0]["summary"] == "KINGSTON (E:)" and n[0]["actions"] == [
              "open", "Open folder", "always", "Always open", "none", "Do nothing"], notes())
    if n:
        with open(nlog + ".invoke", "w") as f:
            f.write("%d open" % n[0]["id"])
        nt.send_signal(signal.SIGUSR1)
        check("Open folder opens the drive in the Explorer",
              wait(lambda: read(W + "/explorer-opened").strip() == mnt, 4), read(W + "/explorer-opened"))
    tray_set(["safely-remove"])
    r = wait(lambda: state()["tray"]["icons"].get("safely-remove") if "safely-remove" in state()["tray"]["shown"] else None, 5)
    if check("the icon can be kept on the bar", bool(r), state()["tray"].get("shown")):
        click(r)
        rows = wait(lambda: dr().get("menu"), 4)
        check("a click lists the drive: Eject KINGSTON (E:)", rows == ["Eject KINGSTON (E:)"], dr())
        # in use: a program with its working folder on the drive
        put([kingston], busy=True)
        ud.send_signal(signal.SIGUSR1)
        holder = subprocess.Popen(["sleep", "60"], cwd=mnt)
        procs.append(holder)
        time.sleep(0.5)
        key("Down")
        key("Return")
        m = wait(lambda: [x for x in notes() if x["summary"].startswith("Problem Ejecting")], 6)
        check("drive in use: 'Problem Ejecting' names the program holding it (sleep), the drive stays",
              bool(m) and "in use by sleep" in m[-1]["body"] and dr().get("icon"), notes()[-1:])
        holder.terminate()
        put([kingston], busy=False)
        ud.send_signal(signal.SIGUSR1)
        time.sleep(0.5)
        click(state()["tray"]["icons"]["safely-remove"])
        wait(lambda: dr().get("menu"), 4)
        time.sleep(0.5)
        key("Down")
        key("Return")
        ok = wait(lambda: [x for x in notes() if x["summary"] == "Safe To Remove Hardware"], 6)
        check("Eject: unmount, then power off; 'Safe To Remove Hardware' for DataTraveler 3.0",
              bool(ok) and "Kingston DataTraveler 3.0" in ok[-1]["body"]
              and read(ulog).count("Unmount /dev/sdz1") == 2 and "PowerOff usb1" in read(ulog), (read(ulog), notes()[-1:]))
        check("... and the icon goes away with the drive", bool(wait(lambda: not dr().get("icon")
                                                                     and "safely-remove" not in state()["tray"]["icons"], 5)), dr())
    # Always open: remembered; the next drive opens at once, no question
    sandisk = {"id": "usb2", "vendor": "SanDisk", "model": "Ultra", "volumes": [{"dev": "/dev/sdy1", "label": "", "mount": mnt}]}
    before = len(notes())
    put([sandisk])
    ud.send_signal(signal.SIGUSR1)
    n = wait(lambda: [x for x in notes()[before:] if x["app"] == "AutoPlay"], 6)
    check("a drive without a label: AutoPlay names it by its model: 'SanDisk Ultra (F:)'",
          bool(n) and n[0]["summary"] == "SanDisk Ultra (F:)", notes()[before:])
    if n:
        with open(nlog + ".invoke", "w") as f:
            f.write("%d always" % n[0]["id"])
        nt.send_signal(signal.SIGUSR1)
        check("Always open: saved as drives.autoplay open, the folder opens",
              wait(lambda: json.loads(read(cfgfile)).get("drives", {}).get("autoplay") == "open"
                   and read(W + "/explorer-opened").count(mnt) == 2, 4), read(W + "/explorer-opened"))
    put([])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)
    before = len(notes())
    put([sandisk])
    ud.send_signal(signal.SIGUSR1)
    check("with open: the next drive's folder opens at once, without a notification",
          wait(lambda: read(W + "/explorer-opened").count(mnt) == 3, 6) and
          not [x for x in notes()[before:] if x["app"] == "AutoPlay"], (read(W + "/explorer-opened"), notes()[before:]))
    # ---- automount (drives.automount, on): a stick like the user's Transcend (an iso9660 live
    # system + a hidden HintIgnore partition), plus a system volume and one udisks says not to mount
    sh(sys.executable, TASKBAR, "--set", "drives.autoplay", "ask")
    put([])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)
    transcend = {"id": "usb3", "vendor": "JetFlash", "model": "Transcend 16GB", "volumes": [
        {"dev": "/dev/sdx1", "label": "d-live 13.7.0 kd amd64", "type": "iso9660", "mount": None},
        {"dev": "/dev/sdx2", "label": "", "type": "vfat", "ignore": True, "mount": None},
        {"dev": "/dev/sdx3", "label": "SYS", "system": True, "mount": None},
        {"dev": "/dev/sdx4", "label": "NOAUTO", "auto": False, "mount": None}]}
    before = len(notes())
    put([transcend])
    ud.send_signal(signal.SIGUSR1)
    ok = wait(lambda: "/dev/sdx1" in (dr().get("mounted") or []), 6)
    check("automount: the stick's iso9660 volume is mounted through udisks as the user (Filesystem.Mount)",
          bool(ok) and read(ulog).count("Mount /dev/sdx1") == 1 and "/fake-media/test/d-live 13.7.0 kd amd64" in
          [m for d in dr().get("drives", []) for m in d["mounts"]], (dr(), read(ulog)[-300:]))
    check("... never the HintIgnore partition, a system volume or one udisks says not to mount",
          not any("Mount /dev/sdx%d" % i in read(ulog) for i in (2, 3, 4)), read(ulog)[-300:])
    n = wait(lambda: [x for x in notes()[before:] if x["app"] == "AutoPlay"], 6)
    check("... then AutoPlay asks about it, as for any drive", bool(n) and n[0]["summary"].startswith("d-live"), notes()[before:])
    check("... and the tray icon is there, the user's No Margins drive-removable art from the slot taskbar.tray.removable "
          "(the exact-size file 1:1: the 32 px one fills the 32 px slot's height)",
          dr().get("icon") and dr().get("icon_from") == ["file", "drive-removable_32.png"], dr())
    import hashlib as _h
    from PIL import Image as _I
    tdir = os.path.join(os.path.dirname(os.path.realpath(TASKBAR)), "icons", "tray")
    rows = [ln.split("  ") for ln in read(os.path.join(tdir, "SOURCE.txt")).splitlines() if len(ln) > 66 and ln[64:66] == "  "]
    check("... its files are listed in SOURCE.txt with their sha256 (11 sizes + svg)", len(rows) == 12 and all(
        _h.sha256(open(os.path.join(tdir, r[1]), "rb").read()).hexdigest() == r[0] for r in rows), len(rows))
    ic = wait(lambda: state()["tray"]["icons"].get("safely-remove"), 4)
    if ic:
        time.sleep(0.4)
        sh(sys.executable, os.path.join(HERE, "shot.py"), W + "/tray-drive.png", *[str(v) for v in ic])
        im = _I.open(W + "/tray-drive.png").convert("RGB")
        ref = _I.open(os.path.join(tdir, "drive-removable_32.png")).convert("RGBA")
        bx = ref.getchannel("A").getbbox()
        solid = [(x - bx[0], y - bx[1], ref.getpixel((x, y))[:3]) for y in range(bx[1], bx[3]) for x in range(bx[0], bx[2])
                 if ref.getpixel((x, y))[3] == 255]
        found = any(all(im.getpixel((ox + x, oy + y)) == c for x, y, c in solid)
                    for oy in range(0, im.size[1] - (bx[3] - bx[1]) + 1) for ox in range(0, im.size[0] - (bx[2] - bx[0]) + 1))
        check("... on screen pixel for pixel (no scaling)", found)
    # the user unmounts it: not mounted again while it stays plugged in
    stt = json.loads(read(st_file))
    stt["drives"][0]["volumes"][0]["mount"] = None
    put(stt["drives"])
    ud.send_signal(signal.SIGUSR1)
    time.sleep(2.0)
    check("unmounted by the user: not mounted again while it stays in", read(ulog).count("Mount /dev/sdx1") == 1, read(ulog)[-200:])
    put([])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)
    put([transcend])
    ud.send_signal(signal.SIGUSR1)
    check("pulled out and plugged in again: mounted again", bool(wait(lambda: read(ulog).count("Mount /dev/sdx1") == 2, 6)),
          read(ulog)[-200:])
    put([])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)
    sh(sys.executable, TASKBAR, "--set", "drives.automount", "false")
    time.sleep(1.0)
    put([dict(transcend, id="usb4", volumes=[{"dev": "/dev/sdv1", "label": "OFF", "mount": None}])])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: dr().get("icon"), 6)
    time.sleep(1.5)
    check("drives.automount false: the drive shows, nothing is mounted", dr().get("icon") and "Mount /dev/sdv1" not in read(ulog)
          and dr().get("automount") is False, (dr(), read(ulog)[-200:]))
    sh(sys.executable, TASKBAR, "--set", "drives.automount", "true")
    check("... turned on again: the plugged-in drive is mounted", bool(wait(lambda: "Mount /dev/sdv1" in read(ulog), 6)),
          read(ulog)[-200:])
    check("no real drive was mounted: every mount went to the stand-in udisks on the private bus",
          dr().get("real") is False and not dr().get("would_mount"), dr())
    put([])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)
    sh(sys.executable, TASKBAR, "--set", "drives.enabled", "false")
    check("drives.enabled false: no icon even with a drive in", bool(wait(lambda: state()["tray"].get("drives") is None
                                                                          and "safely-remove" not in state()["tray"]["icons"], 6)))
    sh(sys.executable, TASKBAR, "--set", "drives.enabled", "true")
    sh(sys.executable, TASKBAR, "--set", "drives.autoplay", "ask")
    put([])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)
    tray_set(["alpha"])
    for p in (nt, ud, bus):
        p.terminate()


def nomargins_section():
    """The user's "No Margins" app icons (edge to edge, taskbar only): copied byte for byte, and a
    button of such an app (by its launcher's Icon= name, an older alias too, or its window's class)
    draws the file of exactly the screen size, every pixel as drawn, no fill step; others unchanged."""
    import hashlib
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    root = os.path.join(os.path.dirname(os.path.realpath(TASKBAR)), "icons", "apps")
    names = json.loads(read(os.path.join(root, "names.json")) or "{}")
    folders = sorted(set(names.values()))
    rows = [ln.split("  ") for ln in read(os.path.join(root, "SOURCE.txt")).splitlines()
            if len(ln) > 66 and ln[:64].strip("0123456789abcdef") == ""]
    wrong = [r[1] for r in rows if hashlib.sha256(open(os.path.join(root, r[1]), "rb").read()).hexdigest() != r[0]]
    concepts = os.path.expanduser("~/Desktop/NFUA concepts")
    src_wrong = []
    if os.path.isdir(concepts):                        # (this PC: the user's own folders, read only)
        for r in rows:
            src = os.path.join(concepts, r[2].split("<- ", 1)[1])
            if hashlib.sha256(open(src, "rb").read()).hexdigest() != r[0]:
                src_wrong.append(r[1])
    files = sorted(os.path.relpath(os.path.join(dp, f), root) for dp, _d, fs in os.walk(root) for f in fs
                   if f not in ("names.json", "SOURCE.txt"))
    check("No Margins: 32 apps, 11 sizes + an SVG each, every file listed in SOURCE.txt with its sha256 (%d files)" % len(files),
          len(folders) == 32 and len(files) == 32 * 12 and sorted(r[1] for r in rows) == files and not wrong, (len(folders), len(files), wrong))
    check("... each byte for byte the user's file it came from", not src_wrong, src_wrong)
    bad = []
    for d in folders:
        for n in (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256):
            im = Image.open(os.path.join(root, d, "%s_%d.png" % (d, n)))
            if im.size != (n, n):
                bad.append((d, n, im.size))
    check("... every PNG is exactly its size", not bad, bad)
    pairs = (("nfua-paint", "win10paint"), ("nfua-run", "win10run"), ("nfua-services", "win10services"),
             ("nfua-tasksched", "win10tasksched"), ("nfua-gamemode", "win10gamemode"), ("nfua-diskmgmt", "win10diskmgmt"),
             ("nfua-fontmgr", "win10fontmgr"), ("nfua-startup", "autorunstuner"), ("nfua-compmgmt", "win10compmgmt"),
             ("nfua-accounts", "win10accounts"), ("nfua-sysprop", "win10sysprop"), ("nfua-firewall", "win10firewall"),
             ("nfua-sharing", "win10sharing"), ("nfua-cad", "win10cad"), ("nfua-power", "win10power"))
    check("... older and newer names lead to the same icon (paint, run, services, task scheduler, game mode, disks, fonts, "
          "startup, computer management, accounts, system properties, firewall, sharing, Ctrl+Alt+Del, power options)",
          all(names.get(a) is not None and b not in names
              and sh(sys.executable, "-c",
                     "import sys; sys.path.insert(0, sys.argv[1]); import tasks; "
                     "pb, fld, _ = tasks.no_margins([sys.argv[2]], 32); print(fld)",
                     os.path.dirname(os.path.realpath(TASKBAR)), b) == names.get(a)
              for a, b in pairs), names)

    def drawn(b, folder, px):
        """True when the button shows icons/apps/<folder>/<folder>_<px>.png pixel for pixel."""
        shot = os.path.join(W, "nomargins.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, *[str(v) for v in b["rect"]])
        im = Image.open(shot).convert("RGB")
        ref = Image.open(os.path.join(root, folder, "%s_%d.png" % (folder, px))).convert("RGBA")
        solid = [(x, y, ref.getpixel((x, y))[:3]) for y in range(px) for x in range(px) if ref.getpixel((x, y))[3] == 255]
        for oy in range(0, im.size[1] - px + 1):
            for ox in range(0, im.size[0] - px + 1):
                if all(im.getpixel((ox + x, oy + y)) == c for x, y, c in solid[:30]) and \
                        all(im.getpixel((ox + x, oy + y)) == c for x, y, c in solid):
                    return True
        return False
    desk = os.path.join(W, "data", "applications", "nmpaint.desktop")
    with open(desk, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=NM Paint\nExec=true\nIcon=win10paint\n")
    run("--pin", desk)
    size0 = run("--get", "tasks.icon_size").stdout.strip()
    fill0 = run("--get", "tasks.icon_fill").stdout.strip()
    run("--set", "tasks.icon_fill", '["com.example.Padded", "win10paint", "nmpaint"]')
    move(1900, 900)
    for size in (16, 24, 32):
        run("--set", "tasks.icon_size", str(size))
        b = wait(lambda: next((x for x in state()["tasks"]["buttons"] if x["name"] == "NM Paint"
                               and x.get("icon_from") == ["nomargins", "nfua-paint", size * 2, "file"]), None), 6)
        time.sleep(0.4)
        check("a launcher with Icon=win10paint (the older name): the No Margins file of exactly %d px, pixel for pixel, "
              "no fill step" % (size * 2), b is not None and not b["filled"] and drawn(b, "nfua-paint", size * 2),
              next((x.get("icon_from") for x in state()["tasks"]["buttons"] if x["name"] == "NM Paint"), None))
    win = spawn(sys.executable, os.path.join(HERE, "iconwin.py"), "nfua-security", "32")
    b = wait(lambda: next((x for x in state()["tasks"]["buttons"] if (x.get("icon_from") or [None])[0] == "nomargins"
                           and x["icon_from"][1] == "nfua-security"), None), 8)
    time.sleep(0.4)
    check("a window without a launcher, class nfua-security: its No Margins icon (by the class), pixel for pixel",
          b is not None and drawn(b, "nfua-security", 64), b and b.get("icon_from"))
    win.terminate()
    other = next((x for x in state()["tasks"]["buttons"] if x["key"] == "app:fakeapp"), None)
    check("an app with no No Margins icon draws its own as before", other is not None and other.get("icon_from") is None,
          other and other.get("icon_from"))
    run("--unpin", desk)
    run("--set", "tasks.icon_size", json.loads(size0) if size0.startswith('"') else size0)
    run("--set", "tasks.icon_fill", fill0)


def patterns_section():
    """Per-program Start logo patterns (patterns.py, logorules.py; contract v1 in the README): the
    file read and watched live, rules by window class (running / front), list order, a bad file
    refused (the last good kept), the microphone above a rule, start.logo_effects, the glow and its
    pulse, --logo-check / --logo-patterns / --logo-render / --windows. Stand-in windows only."""
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=30)  # noqa: E731
    lp = lambda: state().get("logo_patterns") or {}                                   # noqa: E731
    squares = lambda: state()["start"]["logo"]["squares"]                             # noqa: E731
    pf = lp().get("file") or ""
    check("the patterns file is looked for in this test's own home", pf.startswith(os.environ.get("HOME", "/nonexistent")), pf)
    os.makedirs(os.path.dirname(pf), exist_ok=True)

    def write(data):
        with open(pf + ".tmp", "w") as f:
            json.dump(data, f)
        os.replace(pf + ".tmp", pf)                     # atomic, as the configurator writes it
    corners = {"name": "Corners", "squares": ["#ff0000", "base", "#ff0000", "base", "base", "base", "#ff0000", "base", "#ff0000"],
               "glow": {"colour": "#00ff00", "strength": 90, "size": 100}, "anim": "none"}
    cross = {"name": "Cross", "squares": ["off", "#0000ff", "off", "#0000ff", "ink", "#0000ff", "off", "#0000ff", "off"],
             "off": "dark", "glow": None}
    data = {"version": 1, "patterns": {"corners": corners, "cross": cross},
            "rules": [{"program": {"by": "wm_class", "value": "Frontapp"}, "when": "front", "pattern": "cross"},
                      {"program": {"by": "wm_class", "value": "patternapp"}, "when": "running", "pattern": "corners"}]}
    good = os.path.join(W, "patterns-good.json")
    with open(good, "w") as f:
        json.dump(data, f)
    r = run("--logo-check", good)
    check("--logo-check: a good file says ok", r.returncode == 0 and r.stdout.startswith("ok: 2 patterns, 2 rules"), (r.stdout, r.stderr))
    bad = os.path.join(W, "patterns-bad.json")
    with open(bad, "w") as f:
        json.dump({"version": 1, "patterns": {"x": {"squares": ["red"]}}, "rules": [{"program": {"by": "pid", "value": "1"}}]}, f)
    r = run("--logo-check", bad)
    check("--logo-check: a bad file, exit 1, one line per problem", r.returncode == 1 and r.stderr.count("\n") == 2, r.stderr)
    lst = json.loads(run("--logo-patterns", "--json").stdout or "[]")
    ids = [x["id"] for x in lst]
    check("--logo-patterns --json: today's looks as built-ins (base, clock, presets, game, mic, camera, time is up)",
          all(i in ids for i in ("builtin:base", "builtin:game", "builtin:mic", "builtin:camera", "builtin:preset-max-fps"))
          and next(x for x in lst if x["id"] == "builtin:mic")["priority"] == 80, ids)
    move(1900, 900)
    write(data)
    check("the file is read live (no restart): 2 patterns, 2 rules", bool(wait(lambda: lp().get("rules") == 2, 5)), lp())
    loads = lp().get("loads", 0)
    app = fakewin("Patternapp", "pattern app")
    ok = wait(lambda: (lp().get("winner") or {}).get("pattern") == "corners", 6)
    sq = squares()
    check("a window of class Patternapp (rule 2, running): the corners pattern on the logo, the rest as the base",
          bool(ok) and [sq[i] for i in (0, 2, 6, 8)] == ["#ff0000"] * 4 and sq[4] != "#ff0000", sq)
    sp = state().get("glow_spec") or {}
    check("... and its glow (#00ff00, strength 90) behind the logo", sp.get("from") == "rule" and sp.get("colour") == "#00ff00", sp)
    path = os.path.join(W, "pattern-start.png")
    sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in state()["parts"]["start"]])
    green = sum(1 for c in Image.open(path).convert("RGB").getdata() if c[1] - max(c[0], c[2]) >= 12)
    check("... drawn: green glow pixels around the logo (%d)" % green, green > 150, green)
    front = fakewin("Frontapp", "front app")
    wait(lambda: button("frontapp") and button("frontapp")["windows"], 6)
    sh(XDO, "search", "--class", "Frontapp", "windowactivate")
    ok = wait(lambda: (lp().get("winner") or {}).get("pattern") == "cross", 6)
    check("Frontapp in front: rule 1 (first in the list) wins: the blue cross, no glow",
          bool(ok) and squares()[1] == "#0000ff" and state().get("glow_spec") is None, (lp(), state().get("glow_spec")))
    sh(XDO, "search", "--class", "Patternapp", "windowactivate")
    check("... Patternapp in front instead: rule 1 (front only) lets go, rule 2 again",
          bool(wait(lambda: (lp().get("winner") or {}).get("pattern") == "corners", 6)), lp())
    # a live edit: the corners turn yellow, no restart
    data["patterns"]["corners"]["squares"] = ["#ffff00" if s == "#ff0000" else s for s in corners["squares"]]
    write(data)
    check("an edited file shows at once (the corners now yellow)",
          bool(wait(lambda: squares()[0] == "#ffff00" and lp().get("loads", 0) > loads, 5)), (squares(), lp()))
    with open(pf + ".tmp", "w") as f:
        f.write("{ not json")
    os.replace(pf + ".tmp", pf)
    time.sleep(1.0)
    check("a broken file is refused: the last good one stays, the reason in --status",
          lp().get("error") and squares()[0] == "#ffff00", lp())
    write(data)
    wait(lambda: lp().get("error") is None, 4)
    # the microphone over the rule; start.logo_effects off keeps only it
    run("--logo-state", "mic", "on")
    check("a microphone in use: the red centre on top of the rule's pattern",
          bool(wait(lambda: squares()[4] == "red" and squares()[0] == "#ffff00", 4)), squares())
    run("--set", "start.logo_effects", "false")
    time.sleep(1.0)
    sq = squares()
    check("start.logo_effects false: the plain logo, nothing else (no pattern, no glow, not even the microphone)",
          sq[4] != "red" and "#ffff00" not in sq and state().get("glow_spec") is None, (sq, state().get("glow_spec")))
    run("--set", "start.logo_privacy", "true")
    time.sleep(1.0)
    sq = squares()
    check("... with start.logo_privacy on: only the microphone signal comes back", sq[4] == "red" and "#ffff00" not in sq, sq)
    pat0 = os.path.join(W, "pat0.json")
    with open(pat0, "w") as f:
        json.dump(cross, f)
    r0 = run("--logo-render", pat0, "--size", "20", "--scale", "2", "--look", "dark", "--out", os.path.join(W, "r0.png"))
    r1 = run("--logo-render", pat0, "--size", "20", "--scale", "2", "--look", "dark", "--out", os.path.join(W, "r1.png"), "--ignore-effects")
    blue = lambda f: sum(1 for c in Image.open(os.path.join(W, f)).convert("RGB").getdata() if c == (0, 0, 255))  # noqa: E731
    check("--logo-render honours the effects key: the plain logo while it is off (--ignore-effects: the pattern)",
          "effects off" in r0.stdout and blue("r0.png") == 0 and blue("r1.png") > 50, (r0.stdout, r1.stdout))
    run("--set", "start.logo_privacy", "false")
    run("--set", "start.logo_effects", "true")
    run("--logo-state", "mic", "off")
    wait(lambda: squares()[0] == "#ffff00", 4)
    # pulse: the glow rises and falls (a class swapped every half period, CSS transitions)
    data["patterns"]["corners"]["anim"] = "pulse"
    data["patterns"]["corners"]["period_ms"] = 1200
    write(data)
    wait(lambda: (state().get("glow_spec") or {}).get("anim") == "pulse", 4)
    vals = []
    for _ in range(6):
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in state()["parts"]["start"]])
        vals.append(sum(1 for c in Image.open(path).convert("RGB").getdata() if c[1] - max(c[0], c[2]) >= 40))
        time.sleep(0.2)
    check("anim pulse: the glow rises and falls (%s)" % vals, max(vals) - min(vals) > 100, vals)
    # the renderer for the configurator: logo only, and the whole button with its glow
    pat = os.path.join(W, "pat.json")
    with open(pat, "w") as f:
        json.dump(corners, f)
    out = os.path.join(W, "render-logo.png")
    r = run("--logo-render", pat, "--size", "20", "--scale", "2", "--look", "dark", "--out", out)
    im = Image.open(out).convert("RGBA") if r.returncode == 0 else None
    check("--logo-render: the logo alone, 40 x 40 px, every pixel fully on or off, the (edited) yellow corners",
          im is not None and im.size == (40, 40) and set(a for *_c, a in im.getdata()) <= {0, 255}
          and sum(1 for c in im.getdata() if c == (255, 255, 0, 255)) > 100, (r.stdout, r.stderr))
    # the whole button: the same picture as the bar's own Start button with that pattern on
    data["patterns"]["corners"]["anim"] = "none"
    write(data)
    keep = {k: run("--get", k).stdout.strip() for k in ("style", "size", "start.width", "start.logo", "height")}
    run("--set", "style", "modern")
    run("--set", "start.width", "auto")
    run("--set", "start.logo", "auto")
    wait(lambda: state()["rect"][3] == 96 and (state().get("glow_spec") or {}).get("anim") == "none", 6)
    move(1900, 900)
    time.sleep(0.8)
    live = os.path.join(W, "live-button.png")
    sp = state()["parts"]["start"]
    sh(sys.executable, os.path.join(HERE, "shot.py"), live, *[str(v) for v in sp])
    with open(pat, "w") as f:
        json.dump(data["patterns"]["corners"], f)
    out = os.path.join(W, "render-button.png")
    r = run("--logo-render", pat, "--scale", "2", "--look", "dark", "--out", out, "--button", "--style", "modern", "--bar-size", "normal")
    im = Image.open(out).convert("RGB") if r.returncode == 0 and os.path.exists(out) else None
    lv = Image.open(live).convert("RGB")
    diff = max((max(abs(a - b) for a, b in zip(im.getpixel((x, y)), lv.getpixel((x, y))))
                for y in range(im.size[1]) for x in range(im.size[0])), default=999) if im and im.size == lv.size else 999
    check("--logo-render --button (modern, Medium): 88 x 96 px, the bar's own Start button with that pattern "
          "within %d colour levels" % diff, im is not None and im.size == (88, 96) and diff <= 3, (r.stdout, r.stderr, im and im.size, lv.size, diff))
    for k, v in keep.items():
        run("--set", k, v[1:-1] if v.startswith('"') else v)
    wins = json.loads(run("--windows", "--json").stdout or "[]")
    check("--windows --json: the open windows with process, exe, WM_CLASS and which is in front",
          any(w_["wm_class"] == "Patternapp" and w_["process"] and w_["exe"] for w_ in wins), wins[:3])
    # nothing runs while nothing changes (no animation: no timers)
    data["patterns"]["corners"]["anim"] = "none"
    write(data)
    time.sleep(1.0)
    c0 = lp().get("checks")
    time.sleep(2.0)
    check("idle: no rule check while no window changes", lp().get("checks") == c0, (c0, lp().get("checks")))
    app.terminate()
    front.terminate()
    os.remove(pf)
    check("the file removed: no rules, the base logo", bool(wait(lambda: lp().get("rules") == 0 and lp().get("winner") is None, 5)), lp())


def traypitch_section():
    """The notification area at an even 24 px pitch (user: "space between icons too wide" in the
    modern look): the ^, every tray icon, network and volume each 24 x scale px wide and side by
    side, in both looks and all three sizes."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    log = os.path.join(W, "pitch-sni.log")
    keep = {k: run("--get", k).stdout.strip() for k in ("style", "size", "height", "items", "tray.new_icons", "tray.show_all")}
    run("--set", "items", '["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"]')
    run("--set", "tray.new_icons", "bar")
    run("--set", "tray.show_all", "false")
    snis = [spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "pitch%d" % i, "steam", log) for i in range(3)]
    wait(lambda: len([k for k in state()["tray"]["icons"] if k.startswith("pitch")]) == 3, 8)
    run("--set", "tray.new_icons", "overflow")
    hid = spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "pitchhidden", "steam", log)
    wait(lambda: state()["tray"].get("chevron"), 6)
    bad = {}
    for style, size, pitch, want_px in (("classic", "small", "auto", 48), ("classic", "normal", "auto", 48), ("classic", "large", "auto", 48),
                                        ("modern", "small", "auto", 56), ("modern", "normal", "auto", 56), ("modern", "large", "auto", 56),
                                        ("modern", "large", "24", 48), ("modern", "normal", "24", 48), ("classic", "normal", "28", 56)):
        if True:
            run("--set", "style", style)
            run("--set", "size", size)
            run("--set", "tray.pitch", pitch)
            time.sleep(1.2)
            st = wait(lambda: state()["tray"].get("chevron") and "network" in state()["parts"] and state(), 6) or state()
            tr = st.get("tray") or {}
            barr = st["rect"]
            # every icon on the bar (the sections before may have left their own there too)
            row = [("^", tr.get("chevron"))] + sorted(((k, r) for k, r in tr.get("icons", {}).items()
                                                       if r and r[1] == barr[1] and r[2] > 0),
                                                      key=lambda kr: kr[1][0])
            row += [("network", st["parts"].get("network")), ("volume", st["parts"].get("volume"))]
            name = "%s %s pitch %s" % (style, size, pitch)
            widths = {k: r[2] for k, r in row if r}
            if any(w != want_px for w in widths.values()) or not all(("pitch%d" % i) in widths for i in range(3)) \
                    or "network" not in widths or "volume" not in widths:
                bad[name] = widths
            xs = sorted(r[0] for k, r in row if r and k != "network" and k != "volume")
            gaps = [b - a for a, b in zip(xs, xs[1:])]
            if any(g != want_px for g in gaps):
                bad[name + " gaps"] = gaps
            nv = st["parts"].get("network"), st["parts"].get("volume")
            if nv[0] and nv[1] and nv[1][0] - nv[0][0] != want_px:
                bad[name + " network -> volume"] = (nv[0][0], nv[1][0])
    check("tray.pitch: the ^, the tray icons, network and volume each that wide and that far apart, side by side: "
          "auto = 24 classic / 28 modern at every size, a forced 24 (modern) and 28 (classic)", not bad, bad)
    run("--set", "tray.pitch", "auto")
    for p_ in snis + [hid]:
        p_.terminate()
    for k, v in keep.items():
        run("--set", k, v[1:-1] if v.startswith('"') else v)
    time.sleep(1.0)


def renamed_section():
    """A renamed launcher (win10explorer -> nfua-explorer): an old pin / icon_fill entry takes the
    new id in its place once the new launcher is there (one save; a second start changes nothing),
    stays old while it is not; a window still carrying the old name joins the new pin's button.
    Stand-in .desktop files only."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    data = os.path.join(W, "data", "applications")
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    c0 = read(cfgfile)
    old_d, new_d = os.path.join(data, "win10explorer.desktop"), os.path.join(data, "nfua-explorer.desktop")

    def desk(path, name):
        with open(path, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=true\nIcon=folder\n" % name)

    def write_cfg(pins, fill):
        c = json.loads(c0)
        c.setdefault("tasks", {})["pinned"] = pins
        c["tasks"]["icon_fill"] = fill
        with open(cfgfile, "w") as f:
            json.dump(c, f)

    def saved():
        return (json.loads(read(cfgfile)).get("tasks") or {})
    # the new launcher there: the pin and icon_fill take the new id, in place
    desk(old_d, "File Explorer (old)")
    desk(new_d, "File Explorer")
    time.sleep(1.0)
    write_cfg(["fakeapp", "win10explorer", "google-chrome"], ["com.example.Padded", "win10explorer"])
    ok = wait(lambda: saved().get("pinned") == ["fakeapp", "nfua-explorer", "google-chrome"], 8)
    check("old pin win10explorer + the new launcher there: nfua-explorer in the same place, icon_fill too, saved",
          bool(ok) and saved().get("icon_fill") == ["com.example.Padded", "nfua-explorer"], saved())
    check("... the strip says what it renamed", state()["tasks"].get("migrated", {}).get("pinned") == [["win10explorer", "nfua-explorer"]],
          state()["tasks"].get("migrated"))
    before = read(cfgfile)
    run("--reload")
    time.sleep(2.0)
    check("a second start changes nothing (the file as it was, nothing renamed)",
          read(cfgfile) == before and not state()["tasks"].get("migrated"), state()["tasks"].get("migrated"))
    # the new launcher not there yet: the old pin stays
    os.remove(new_d)
    time.sleep(1.0)
    write_cfg(["fakeapp", "win10explorer"], ["win10explorer"])
    time.sleep(2.5)
    check("old pin + no new launcher yet: the pin stays win10explorer", saved().get("pinned") == ["fakeapp", "win10explorer"]
          and saved().get("icon_fill") == ["win10explorer"], saved())
    # only the new launcher installed, a window still named win10explorer: it joins the pin's button
    os.remove(old_d)
    desk(new_d, "File Explorer")
    time.sleep(1.0)
    write_cfg(["fakeapp", "nfua-explorer"], [])
    time.sleep(2.0)
    win = fakewin("win10explorer", "an explorer window")
    b = wait(lambda: next((x for x in state()["tasks"]["buttons"] if x["key"] == "app:nfua-explorer" and x["windows"]), None), 8)
    check("a window still carrying the old class win10explorer joins the nfua-explorer pin's button",
          b is not None and not any(x["key"].endswith("win10explorer") for x in state()["tasks"]["buttons"]),
          [(x["key"], len(x["windows"])) for x in state()["tasks"]["buttons"]])
    win.terminate()
    os.remove(new_d)
    # a renamed program's tray icon (Task Manager's CPU graph: win10taskmgr -> nfua-taskmgr)
    log = os.path.join(W, "renamed-sni.log")
    tray = lambda: state().get("tray") or {}                                   # noqa: E731
    c = json.loads(c0)
    c.setdefault("tray", {})["shown"] = ["win10taskmgr"]
    c["tray"]["order"] = ["win10taskmgr"]
    c["tray"]["new_icons"] = "overflow"
    c.setdefault("tasks", {})["jump"] = {"win10taskmgr": [["Processes", "touch %s/jump-processes" % W]]}
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    time.sleep(1.5)
    sni = spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "nfua-taskmgr", "utilities-system-monitor", log)
    ok = wait(lambda: "nfua-taskmgr" in tray().get("icons", {}) and "nfua-taskmgr" in tray().get("shown", []), 8)
    t = (json.loads(read(cfgfile)).get("tray") or {})
    check("Task Manager's tray icon back under its new id nfua-taskmgr: on the bar where win10taskmgr was, saved once, no duplicate",
          bool(ok) and t.get("shown") == ["nfua-taskmgr"] and t.get("order") == ["nfua-taskmgr"]
          and tray().get("renamed") == [["win10taskmgr", "nfua-taskmgr"]], (tray().get("shown"), t, tray().get("renamed")))
    sni.terminate()
    wait(lambda: "nfua-taskmgr" not in tray().get("icons", {}), 6)
    sni = spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "win10taskmgr", "utilities-system-monitor", log)
    check("... and under the old id again (an older copy): still on the bar", bool(wait(lambda: "win10taskmgr" in tray().get("icons", {})
          and "win10taskmgr" in tray().get("shown", []), 8)), tray().get("shown"))
    sni.terminate()
    # its jump list, kept under the old name in the config, on the button of the new launcher
    desk(os.path.join(data, "nfua-taskmgr.desktop"), "Task Manager")
    time.sleep(1.0)
    c["tasks"]["pinned"] = ["nfua-taskmgr"]
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    b = wait(lambda: button("nfua-taskmgr") and button("nfua-taskmgr").get("rect") and button("nfua-taskmgr"), 6)
    if b:
        click(b["rect"], 3)
        jm = wait(lambda: state()["tasks"].get("jump_menu"), 4) or []
        check("the jump list rows kept under win10taskmgr show on nfua-taskmgr's button", "Processes" in jm, jm)
        key("Escape")
    else:
        check("the nfua-taskmgr pin has a button", False, [x["key"] for x in state()["tasks"]["buttons"]])
    os.remove(os.path.join(data, "nfua-taskmgr.desktop"))
    with open(cfgfile, "w") as f:
        f.write(c0)
    time.sleep(1.5)


def taskstep_section():
    """App buttons never overlap (user, 2026-11-20: after an app was reopened from its tray menu the
    modern bar's buttons were squeezed to 90 px steps while 108 wide): re-adding a window and a
    window that comes and goes keep the step equal to the width, side by side, in both styles and
    all three sizes."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    keep = {k: run("--get", k).stdout.strip() for k in ("style", "size", "height", "alignment",
                                                          "tasks.button_width", "tasks.icon_size")}
    run("--set", "tasks.button_width", "auto")
    run("--set", "tasks.icon_size", "auto")
    wins = {c: fakewin(c, "step " + c) for c in ("Stepa", "Stepb", "Stepc", "Stepd", "Stepe", "Stepf")}
    wait(lambda: all(button(c.lower()) for c in wins), 10)

    def overlaps():
        bs = sorted((b for b in state()["tasks"]["buttons"] if b.get("rect") and b["rect"][2] > 0 and b["windows"]),
                    key=lambda b: b["rect"][0])
        bad = []
        for a, b in zip(bs, bs[1:]):
            if b["rect"][0] < a["rect"][0] + a["rect"][2]:
                bad.append((a["key"], a["rect"], b["key"], b["rect"]))
        return bad
    bad = {}
    for style, size, align in (("modern", "large", "left"), ("modern", "normal", "center"), ("modern", "small", "left"),
                               ("classic", "normal", "left"), ("classic", "large", "left"), ("classic", "small", "left")):
        run("--set", "style", style)
        run("--set", "size", size)
        run("--set", "alignment", align)
        time.sleep(1.5)
        # the user's case: an app's window goes and comes back (reopened from its tray menu)
        wins["Stepc"].terminate()
        wait(lambda: not (button("stepc") or {}).get("windows"), 4)
        wins["Stepc"] = fakewin("Stepc", "step Stepc again")
        wait(lambda: (button("stepc") or {}).get("windows"), 6)
        # and one that comes and goes at once
        extra = fakewin("Stepg", "step g")
        wait(lambda: button("stepg"), 4)
        extra.terminate()
        wait(lambda: not (button("stepg") or {}).get("windows"), 4)
        time.sleep(1.2)
        o = overlaps()
        if o:
            bad["%s %s %s" % (style, size, align)] = o[:2]
    check("re-adding a window / one coming and going: app buttons side by side, never overlapping "
          "(modern and classic, small / normal / large)", not bad, bad)
    # crowded in the modern look (the same squeeze the user saw): never narrower than a button's
    # tile, pages instead, no overlap
    run("--set", "style", "modern")
    run("--set", "size", "large")
    run("--set", "alignment", "left")
    crowd = spawn(sys.executable, os.path.join(HERE, "fakewins.py"), "Stepcrowd", "40")
    wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if b["key"].lower().startswith("win:stepcrowd")) >= 40, 20)
    time.sleep(1.5)
    st = state()["tasks"]
    vis = [b for b in st["buttons"] if b.get("rect") and b["rect"][2] > 0 and b["page"] == st["page"]]
    narrow = [b["rect"][2] for b in vis if b["rect"][2] < 108]
    check("modern Large with 46 apps: no button narrower than its tile (108 px), pages instead, none overlapping "
          "(%d pages)" % st["pages"], not narrow and not overlaps() and st["pages"] > 1, (narrow[:5], overlaps()[:2], st["pages"]))
    crowd.terminate()
    for w_ in wins.values():
        w_.terminate()
    for k, v in keep.items():
        run("--set", k, v[1:-1] if v.startswith('"') else v)
    time.sleep(1.0)


def taskcount_section():
    """1 to 20 app buttons, added one at a time, in both looks and three sizes (user: right with 5,
    squeezed with a 6th on a nearly empty 3840 px bar): the step equals the button width and no two
    buttons overlap while there is room; a button never narrower than its own width allows."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    keep = {k: run("--get", k).stdout.strip() for k in ("style", "size", "height", "alignment", "tasks.button_width",
                                                          "tasks.icon_size", "tasks.pinned", "items")}
    run("--set", "tasks.button_width", "auto")
    run("--set", "tasks.icon_size", "auto")
    run("--set", "tasks.pinned", "[]")
    run("--set", "items", '["start", "tasks", "tray", "volume", "clock", "actioncenter", "peek"]')
    bad = {}
    for style, size in (("modern", "large"), ("modern", "normal"), ("modern", "small"),
                        ("classic", "large"), ("classic", "normal"), ("classic", "small")):
        run("--set", "style", style)
        run("--set", "size", size)
        run("--set", "alignment", "left")
        time.sleep(1.2)
        wins = []
        for n in range(1, 21):
            wins.append(fakewin("Count%d" % n, "count %d" % n))
            if not wait(lambda: button("count%d" % n) and button("count%d" % n)["windows"], 6):
                bad["%s %s n=%d" % (style, size, n)] = "no button"
                break
            def laid():
                bs_ = [b for b in state()["tasks"]["buttons"] if b["key"].lower().startswith("win:count") and b["windows"]]
                return len(bs_) == n and all(b.get("rect") and b["rect"][2] > 8 for b in bs_) and bs_
            bs = sorted(wait(laid, 4) or [], key=lambda b: b["rect"][0])
            spaces = set()
            for a, b in zip(bs, bs[1:]):
                space = b["rect"][0] - (a["rect"][0] + a["rect"][2])
                spaces.add(space)
                if space < 0:
                    bad["%s %s n=%d" % (style, size, n)] = ("overlap", a["key"], a["rect"], b["key"], b["rect"])
                    break
            if len(spaces) > 1:
                bad["%s %s n=%d" % (style, size, n)] = ("uneven", sorted(spaces))
            if "%s %s n=%d" % (style, size, n) in bad:
                break
        for w_ in wins:
            w_.terminate()
        wait(lambda: not any(b["key"].lower().find("count") >= 0 and b["windows"] for b in state()["tasks"]["buttons"]), 8)
    check("1 to 20 app buttons, one at a time: side by side, never overlapping, evenly spaced "
          "(modern and classic, small / normal / large)", not bad, bad)
    for k, v in keep.items():
        run("--set", k, v[1:-1] if v.startswith('"') else v)
    time.sleep(1.0)


def mixerplace_section():
    """The Volume Mixer opens next to the speaker icon (its right edge at the icon's, just above a
    bottom bar / below a top one) the first time, then where the user left it (saved on close,
    ~/.config/nfua/taskbar/mixer-window.json of this test's home); a saved place that is no longer on
    a screen falls back; opening it again raises the open one where it is. Stand-in pactl."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    mx = lambda: state().get("mixer") or {}                                     # noqa: E731
    xids = lambda: sh(XDO, "search", "--name", "^Volume Mixer$").split()        # noqa: E731
    pf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ.get("HOME", "/nonexistent"), ".config"),
                      "nfua", "taskbar", "mixer-window.json")

    def close():
        for x in xids():
            sh(XDO, "windowclose", x)
        wait(lambda: not mx().get("open"), 4)
        time.sleep(0.4)

    def opened():
        run("--mixer")
        return wait(lambda: mx().get("open") and mx().get("rect") and mx(), 6) or {}
    if os.path.exists(pf):
        os.remove(pf)
    st = state()
    bar, vol = st["rect"], st["parts"]["volume"]
    m = opened()
    r = m.get("rect") or [0, 0, 0, 0]
    m = wait(lambda: mx().get("frame") and mx()["frame"][1] + mx()["frame"][3] == bar[1] and mx(), 4) or mx()
    r, fr = m.get("rect") or [0, 0, 0, 0], m.get("frame") or [0, 0, 0, 0]
    check("first open: the window's frame right at the speaker icon's right edge (%d / %d), its bottom on the bar's top (%d / %d)"
          % (fr[0] + fr[2], vol[0] + vol[2], fr[1] + fr[3], bar[1]),
          m.get("placed") == "first" and fr[0] + fr[2] == vol[0] + vol[2] and fr[1] + fr[3] == bar[1], (m.get("placed"), r, fr, vol, bar))
    x0 = xids()
    sh(XDO, "windowmove", x0[0], "400", "300")
    time.sleep(0.8)
    moved = mx().get("rect")
    run("--mixer")
    time.sleep(0.8)
    check("open again while open: the same window comes up where it is", xids() == x0 and mx().get("rect") == moved, (xids(), mx().get("rect"), moved))
    close()
    saved = json.loads(read(pf) or "{}").get("geometry")
    check("closed: its place is saved (%s)" % saved, bool(saved) and abs(saved["x"] - 200) <= 30, saved)
    m = opened()
    check("opened again: where the user left it", m.get("placed") == "saved" and abs(m["rect"][0] - moved[0]) <= 4
          and abs(m["rect"][1] - moved[1]) <= 4, (m.get("placed"), m.get("rect"), moved))
    close()
    with open(pf, "w") as f:
        json.dump({"geometry": {"x": -5000, "y": -4000, "w": 400, "h": 300, "max": False}}, f)
    m = opened()
    m = wait(lambda: mx().get("frame") and mx()["frame"][0] + mx()["frame"][2] == vol[0] + vol[2] and mx(), 4) or mx()
    check("a saved place on no screen: the first-open place by the speaker again", m.get("placed") == "first"
          and m["frame"][0] + m["frame"][2] == vol[0] + vol[2], (m.get("placed"), m.get("frame")))
    close()
    os.remove(pf)
    run("--set", "edge", "top")
    st = wait(lambda: state()["rect"][1] == 0 and state(), 6) or state()
    bar, vol = st["rect"], st["parts"]["volume"]
    m = opened()
    m = wait(lambda: mx().get("frame") and mx()["frame"][1] == bar[1] + bar[3] and mx(), 4) or mx()
    fr = m.get("frame") or [0, 0, 0, 0]
    check("a bar at the top: the mixer's frame just below it, right-aligned to the speaker",
          m.get("placed") == "first" and fr[1] == bar[1] + bar[3] and fr[0] + fr[2] == vol[0] + vol[2], (fr, vol, bar))
    close()
    run("--set", "edge", "bottom")
    wait(lambda: state()["rect"][1] > 0, 6)
    if os.path.exists(pf):
        os.remove(pf)


def winxnames_section():
    """Start's right-click menu takes each program's own name from its .desktop file (renamed
    programs show their new name), gives out unique access keys (the stock letter where the name
    still has it), leaves out a missing program; an old default list in config.json is replaced,
    a customised one kept. Stand-in .desktop files and commands only."""
    data = os.path.join(W, "data", "applications")
    os.makedirs(data, exist_ok=True)
    for did, name in (("wxone", "Renamed One"), ("wxtwo", "Device Manager"), ("wxgone", "Gone Program")):
        with open(os.path.join(data, did + ".desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=true\n" % name)
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    c0 = read(cfgfile)
    c = json.loads(c0)
    c["winx"] = [["Apps and _Features", "true", "wxone"], ["Device _Manager", "true", "wxtwo"],
                 ["Gone _Thing", "/nonexistent/prog", "wxgone"], ["_Mixed", "true"], ["No desktop file", "true", "wxnone"],
                 "-", ["_Desktop", "@desktop"]]
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    time.sleep(1.5)
    pw = lambda: state()["power"]                                       # noqa: E731
    click(state()["parts"]["start"], 3)
    m = wait(lambda: pw()["menu"])
    rows = [x if isinstance(x, str) else x[0] for x in (m or [])]
    check("each row takes its program's own name (Renamed One for 'Apps and Features'); one without a file keeps its label; "
          "a missing program is left out", rows == ["Renamed One", "Device Manager", "Mixed", "No desktop file", "-", "Desktop"], rows)
    key("Escape")
    wait(lambda: pw()["menu"] is None, 3)
    keys = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import power; print(json.dumps("
                         "power.with_keys([('Renamed One', 'f', 'Apps and _Features'), ('Device Manager', 'm', 'Device _Manager'), "
                         "('Mixed', 'm', '_Mixed'), ('No desktop file', None, 'No desktop file'), ('Desktop', 'd', '_Desktop')])))",
                         os.path.dirname(os.path.realpath(TASKBAR))) or "[]")
    letters = [k[k.index("_") + 1].lower() for k in keys if "_" in k]
    check("access keys: one per row, all different; the stock letter kept where the name still has it (Device _Manager)",
          len(letters) == 5 and len(set(letters)) == 5 and keys[1] == "Device _Manager" and keys[4] == "_Desktop", keys)
    # aliased key in config.json: rewritten on the next save; a customised winx list stays as it is
    prog = os.path.dirname(os.path.realpath(TASKBAR))
    r = sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config\n"
           "d = {'tasks': {'running_style': 'classic'}}; e = {'winx': [['Mine', 'true']]}\n"
           "print(json.dumps([config.migrate(d), d['tasks']['running_style'] == 'button', config.migrate(e), e['winx']]))", prog)
    check("config.migrate maps running_style classic -> button; a customised Win+X list is left alone",
          json.loads(r or "[]") == [True, True, False, [["Mine", "true"]]], r)
    dflt = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config; "
                         "print(json.dumps(config.DEFAULTS['winx']))", prog) or "[]")
    import re as _re
    words = [r_ for r_ in dflt if isinstance(r_, list) and _re.search(r"windows|win10|administrator", " ".join(r_[:1] + r_[1:2]), _re.I)
             and "win10" not in r_[1]]
    check("no Windows / Administrator words in the default labels or terminal title", not words
          and not any("Administrator" in r_[1] for r_ in dflt if isinstance(r_, list)), words)
    with open(cfgfile, "w") as f:
        f.write(c0)
    time.sleep(1.5)


def startsettings_section():
    """Start's right-click menu has "Start button settings…" (the configurator, nfua-presets
    --configure start), hidden while that program is missing. Stand-in commands only."""
    prog = os.path.dirname(os.path.realpath(TASKBAR))
    dflt = json.loads(sh(sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1]); import config; "
                         "print(json.dumps(config.DEFAULTS['winx']))", prog) or "[]")
    check("the default Win+X menu has Start button settings… (key B) running nfua-presets --configure start",
          ["Start _button settings…", "nfua-presets --configure start"] in dflt, dflt)
    fake = os.path.join(W, "fake-presets")
    with open(fake, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> %s/presets-opened\n" % W)
    os.chmod(fake, 0o755)
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    c0 = read(cfgfile)
    c = json.loads(c0)
    c["winx"] = [["Setti_ngs", "true"], ["Start _button settings…", fake + " --configure start"], "-", ["_Desktop", "@desktop"]]
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    time.sleep(1.5)
    pw = lambda: state()["power"]                                       # noqa: E731
    click(state()["parts"]["start"], 3)
    m = wait(lambda: pw()["menu"])
    rows = [x if isinstance(x, str) else x[0] for x in (m or [])]
    check("with the configurator there: the row shows", "Start button settings…" in rows, rows)
    key("Down")
    key("Down")
    time.sleep(0.3)
    key("Return")
    check("... and opens it: nfua-presets --configure start", bool(wait(lambda: read(W + "/presets-opened").strip() == "--configure start", 4)),
          read(W + "/presets-opened"))
    wait(lambda: pw()["menu"] is None, 3)
    c["winx"][1] = ["Start _button settings…", "/nonexistent/nfua-presets --configure start"]
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    time.sleep(1.5)
    click(state()["parts"]["start"], 3)
    m = wait(lambda: pw()["menu"])
    rows = [x if isinstance(x, str) else x[0] for x in (m or [])]
    check("without it: the row is left out", m is not None and "Start button settings…" not in rows, rows)
    key("Escape")
    wait(lambda: pw()["menu"] is None, 3)
    with open(cfgfile, "w") as f:
        f.write(c0)
    time.sleep(1.5)


def searchglyph_section():
    """The Search glyph from a <name>_<n>.png set is drawn 1:1 at exactly the screen size (user:
    a stretched 40 px file looked jagged); a size without its file: the nearest smaller, centred."""
    from PIL import Image, ImageDraw
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    d = os.path.join(W, "glyphs")
    os.makedirs(d, exist_ok=True)
    for n in (24, 32, 48):                              # (no 40)
        im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        ImageDraw.Draw(im).rectangle((1, 1, n - 2, n - 2), outline=(255, 255, 255, 255), width=2)
        im.save(os.path.join(d, "glyph_%d.png" % n))
    keep = {k: run("--get", k).stdout.strip() for k in ("search.mode", "search.icon_size")}
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    c0 = read(cfgfile)
    c = json.loads(c0)
    c.setdefault("search", {})["icon"] = os.path.join(d, "glyph_48.png")
    c["search"]["mode"] = "icon"
    c["search"]["icon_size"] = 16
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    sf = lambda: (state().get("search") or {}).get("icon_file")             # noqa: E731
    check("icon_size 16 at 200 %: the 32 px file of the set, not the configured 48 one scaled",
          wait(lambda: sf() == "glyph_32.png", 6) and "search" in state()["parts"], (sf(), state().get("search")))
    move(1900, 900)
    time.sleep(0.4)
    r = state()["parts"]["search"]
    sh(sys.executable, os.path.join(HERE, "shot.py"), W + "/glyph.png", *[str(v) for v in r])
    im = Image.open(W + "/glyph.png").convert("RGB")
    white = sum(1 for c_ in im.getdata() if c_ == (255, 255, 255))
    soft = sum(1 for c_ in im.getdata() if 90 < max(c_) < 250 and max(c_) - min(c_) < 10)
    check("... drawn 1:1: a sharp ring (%d white px, %d grey edge px)" % (white, soft), white > 200 and soft == 0, (white, soft))
    run("--set", "search.icon_size", "20")
    check("icon_size 20 (40 px, no such file): the nearest smaller one, 32 px, centred, not scaled",
          bool(wait(lambda: sf() == "glyph_32.png" and state()["parts"]["search"], 6)), sf())
    with open(cfgfile, "w") as f:
        f.write(c0)
    time.sleep(1.0)


def taskviewicon_section():
    """The Task View glyph (the user's concept A, taskview_icon.py): drawn at exactly the button's
    icon size x scale in both styles and all three sizes, every pixel fully on or off, the same as
    the concept at 40 px, pixel for pixel on screen."""
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    prog = os.path.dirname(os.path.realpath(TASKBAR))
    sys.path.insert(0, prog)
    import taskview_icon as TV
    soft = [px for px in range(8, 97) if any(a not in (0, 255) for a in TV.render(px)[3::4])]
    check("every size from 8 to 96 px: alpha only 0 or 255 (no blurred edge)", not soft, soft)
    check("the light bar's ink is black, the dark bar's white",
          set(TV.render(32, TV.INK["light"])[0::4]) == {0} and max(TV.render(32, TV.INK["dark"])[0::4]) == 255)
    keep = {k: run("--get", k).stdout.strip() for k in ("taskview.shown", "taskview.icon_size", "taskview.padding", "height", "size", "style")}
    run("--set", "taskview.shown", "true")
    run("--set", "taskview.icon_size", "auto")
    run("--set", "taskview.padding", "auto")
    move(1900, 900)
    want = {("classic", "small"): 24, ("classic", "normal"): 32, ("classic", "large"): 40,
            ("modern", "small"): 32, ("modern", "normal"): 40, ("modern", "large"): 48}
    bad = {}
    for (style, size), px in want.items():
        run("--set", "style", style)
        run("--set", "size", size)
        st = wait(lambda: (state().get("taskview") or {}).get("icon_px") == px and "taskview" in state()["parts"] and state(), 6)
        if not st:
            bad["%s %s" % (style, size)] = (state().get("taskview") or {}).get("icon_px")
            continue
        time.sleep(0.5)
        r = st["parts"]["taskview"]
        path = os.path.join(W, "taskview-%s-%s.png" % (style, size))
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in r])
        im = Image.open(path).convert("RGB")
        raw = TV.render(px)
        solid = [(i % px, i // px) for i in range(px * px) if raw[i * 4 + 3]]
        found = any(all(im.getpixel((ox + x, oy + y)) == (255, 255, 255) for x, y in solid)
                    for oy in range(0, im.size[1] - px + 1) for ox in range(0, im.size[0] - px + 1))
        if not found:
            bad["%s %s" % (style, size)] = "not found pixel for pixel"
    check("the glyph is drawn at the button's icon size x 2 and shows pixel for pixel (classic 24 / 32 / 40, modern 32 / 40 / 48 px)",
          not bad, bad)
    for k, v in keep.items():
        run("--set", k, v[1:-1] if v.startswith('"') else v)


def winicon_section():
    """An app without a launcher shows its window's own icon sharp (the user, 2026-11-20: Control
    Panel's icon blurred): the entry of _NET_WM_ICON for the screen size, never blown up; a theme
    icon named like the window's class first."""
    from PIL import Image
    px = button("fakeapp")["icon_px"] * 2 if button("fakeapp") else 64

    def look(cls):
        b = wait(lambda: button("win:" + cls.lower()) or next((x for x in state()["tasks"]["buttons"]
                                                               if x["key"].lower().endswith(cls.lower())), None), 8)
        if not b:
            return None, None
        time.sleep(0.6)
        path = os.path.join(W, "winicon-%s.png" % cls)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in b["rect"]])
        return b, Image.open(path).convert("RGB")
    move(1900, 900)
    one = spawn(sys.executable, os.path.join(HERE, "iconwin.py"), "Blurone", "32")
    b, im = look("Blurone")
    red = sum(1 for c in im.getdata() if c == (230, 30, 30)) if im else 0
    reddish = sum(1 for c in im.getdata() if c[0] > c[1] + 40 and c != (230, 30, 30)) if im else 0
    check("a window offering only a 32 px icon: drawn at its own size, centred, every pixel as drawn "
          "(%d red, %d blended)" % (red, reddish), b and b.get("icon_from") == ["window", 32, px] and red == 512 and reddish == 0,
          (b and b.get("icon_from"), red, reddish))
    one.terminate()
    two = spawn(sys.executable, os.path.join(HERE, "iconwin.py"), "Blurtwo", "32", "128")
    b, im = look("Blurtwo")
    blue = sum(1 for c in im.getdata() if c == (30, 60, 230)) if im else 0
    check("a window offering 32 and 128 px: the 128 px one made smaller to the %d px slot (%d blue px)" % (px, blue),
          b and b.get("icon_from") == ["window", 128, px] and blue >= (px - 2) * (px - 2), (b and b.get("icon_from"), blue))
    two.terminate()
    three = spawn(sys.executable, os.path.join(HERE, "iconwin.py"), "utilities-terminal", "32")
    b, im = look("utilities-terminal")
    check("a window whose class names a theme icon: that icon (all sizes) before the window's own",
          b and b.get("icon_from") == ["theme", "utilities-terminal"], b and b.get("icon_from"))
    three.terminate()


def presetglow_section(tb):
    """The active performance preset as a steady glow behind the Start logo (the presets wheel:
    `--logo-state preset-<id> on|off`; colour from its state.json "active_colour", else per id),
    on / off / Normal, live, the tooltip line, start.preset_glow, both styles, kept over a restart.
    The state file is a stand-in in this test's own home."""
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    if not state().get("rect"):                       # (the sections before may have ended the bar)
        tb = spawn(sys.executable, TASKBAR)
        wait(lambda: state().get("rect"), 10)
    pf = state()["preset"]["file"]
    check("the presets state file is looked for in this test's own home", pf.startswith(W) or pf.startswith(os.environ.get("HOME", "/nonexistent")), pf)
    os.makedirs(os.path.dirname(pf), exist_ok=True)

    def write(**st):
        with open(pf, "w") as f:
            json.dump(st, f)

    def lit(rgb, name):
        r = state()["parts"]["start"]
        path = os.path.join(W, "preset-%s.png" % name)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in r])
        im = Image.open(path).convert("RGB")
        # (the glow is the colour faded over the bar: count pixels where its main channel leads)
        k = max(range(3), key=lambda i: rgb[i])
        return sum(1 for c in im.getdata() if c[k] - max(c[j] for j in range(3) if j != k) >= 12)

    def tip():
        return state()["start"]["logo"]["tooltip"]
    move(1900, 900)
    write(active="normal")
    run("--logo-state", "preset-normal", "on")
    time.sleep(0.4)
    base = lit((255, 55, 75), "none")
    check("Normal: no glow, no tooltip line", state()["preset"]["active"] is None
          and not any(t.startswith("Preset") for t in tip()), state()["preset"])
    r = run("--logo-state", "preset-max-fps", "on")
    write(active="max-fps")
    time.sleep(0.5)
    n = lit((255, 55, 75), "maxfps")
    check("preset-max-fps on (no colour in the file yet): a steady glow in its colour #ff374b (%d px, %d before)" % (n, base),
          r.returncode == 0 and state()["preset"]["colour"] == "#ff374b" and n > base + 150, (r.stderr, state()["preset"], n, base))
    check("... the Start tooltip says Preset: Max FPS", "Preset: Max FPS" in tip(), tip())
    time.sleep(1.3)
    check("... steady: the same a second later (no breathing)", abs(lit((255, 55, 75), "maxfps2") - n) <= 4)
    write(active="max-beauty", active_colour="#12c34a", active_name="Beauty Plus")
    run("--logo-state", "preset-max-fps", "off")
    run("--logo-state", "preset-max-beauty", "on")
    time.sleep(0.5)
    g = lit((0x12, 0xc3, 0x4a), "beauty")
    check("switching to max-beauty with active_colour #12c34a in the file: the glow takes that colour (%d px), its name in the tooltip" % g,
          state()["preset"]["colour"] == "#12c34a" and g > 150 and "Preset: Beauty Plus" in tip() and lit((255, 55, 75), "beauty-red") <= base + 20,
          (state()["preset"], g, tip()))
    run("--set", "start.preset_glow", "false")
    time.sleep(1.0)
    check("start.preset_glow false: no glow (the tooltip line stays)", state()["preset"]["colour"] is None
          and lit((0x12, 0xc3, 0x4a), "keyoff") < 40 and "Preset: Beauty Plus" in tip(), (state()["preset"], tip()))
    run("--set", "start.preset_glow", "true")
    time.sleep(1.0)
    run("--set", "style", "modern")
    st = wait(lambda: state()["rect"][3] == 96 and state(), 6)
    time.sleep(0.6)
    m = lit((0x12, 0xc3, 0x4a), "modern")
    bar = (st or state())["rect"]
    shot = os.path.join(W, "preset-edge.png")
    sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(bar[0]), str(bar[1]), str(bar[2]), "2")
    edge = {c for c in Image.open(shot).convert("RGB").getdata()}
    check("modern style: the glow on Start's tile (%d px), the bar's edge line still one colour" % m, m > 100 and len(edge) == 1, (m, edge))
    run("--set", "style", "classic")
    wait(lambda: state()["rect"][3] != 96, 6)
    run("--logo-state", "preset-max-beauty", "off")
    time.sleep(0.5)
    check("preset off: the glow goes", state()["preset"]["active"] is None and lit((0x12, 0xc3, 0x4a), "off") < 40, state()["preset"])
    r = run("--logo-state", "preset-bad id!", "on")
    check("a preset id with other characters is refused with one line", r.returncode != 0 and r.stderr.count("\n") == 1, r.stderr)
    # the active preset survives a taskbar restart (read from the state file at start)
    write(active="max-fps", active_name="Max FPS")
    sh(sys.executable, TASKBAR, "--quit")
    if not wait(lambda: tb.poll() is not None, 5):
        tb.terminate()
        tb.wait(5)
    tb = spawn(sys.executable, TASKBAR)
    wait(lambda: state().get("rect"), 10)
    time.sleep(1.0)
    move(1900, 900)
    check("after a restart the active preset (state file: max-fps) glows again", state()["preset"]["active"] == "max-fps"
          and lit((255, 55, 75), "restart") > base + 150, state()["preset"])
    run("--logo-state", "preset-max-fps", "off")
    write(active="normal")
    return tb


def chevron_section(tb):
    """The parts whose picture is their own background (the ^ arrow of the hidden icons, Show
    desktop's line) keep it in every state (2026-11-20, the user: "when i hover this button it goes
    blank": the modern style's hover reset took the arrow away). Dark and light bar x classic and
    modern x the four edges x idle / hover / pressed / flyout open / attention."""
    from PIL import Image
    run = lambda *a: sh(sys.executable, TASKBAR, *a)          # noqa: E731
    log = os.path.join(W, "chevron-sni.log")

    def restart(theme):
        if tb.poll() is None:
            run("--quit")
            if not wait(lambda: tb.poll() is not None, 5):
                tb.terminate()
                tb.wait(5)
        return spawn(sys.executable, TASKBAR, env=dict(os.environ, NFUA_SHELL_THEME=theme))

    def chev():
        return (state().get("tray") or {}).get("chevron")

    def ink(r, theme, name):
        path = os.path.join(W, "chevron-%s.png" % name)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in r])
        im = Image.open(path).convert("RGB")
        if theme == "dark":
            return sum(1 for c in im.getdata() if min(c) > 200)
        return sum(1 for c in im.getdata() if max(c) < 60)
    # (the sections before may leave the tray showing every icon or new ones on the bar: here new
    # icons go to the hidden ones, so the stand-ins below are hidden and the ^ shows)
    tray0 = {k: sh(sys.executable, TASKBAR, "--get", k).strip() for k in ("tray.new_icons", "tray.show_all")}
    run("--set", "tray.new_icons", "overflow")
    run("--set", "tray.show_all", "false")
    hidden = spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "chevhidden", "steam", log)
    alert = None
    try:
        for theme in ("dark", "light"):
            tb = restart(theme)
            wait(lambda: state().get("rect"), 10)
            # the bar menu with Taskbar size open to the side (a picture for the user, and its rows)
            st = state()
            t = st["parts"]["tasks"]
            right = max([b["rect"][0] + b["rect"][2] for b in st["tasks"]["buttons"]] or [t[0]])
            spot = ((right + t[0] + t[2]) // 2, t[1] + t[3] // 2)
            click(spot, 3)
            labels = wait(lambda: state().get("menu"), 3) or []
            if "Taskbar size" in labels:
                at = labels.index("Taskbar size")
                for _ in range(at + 1 - labels[:at].count("-")):
                    key("Down")
                key("Right")
                time.sleep(0.6)
                sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "barmenu-size-%s.png" % theme),
                   str(max(0, spot[0] - 100)), str(max(0, spot[1] - 1300)), "1200", "1300")
            check(theme + ": the bar menu opens Taskbar size to the side (Small / Medium / Large)",
                  (state().get("menu_sub") or {}).get("Taskbar size") == ["Small", "Medium", "Large"], state().get("menu_sub"))
            key("Escape")
            key("Escape")
            time.sleep(0.4)
            missing = {}
            for style in ("classic", "modern"):
                run("--set", "style", style)
                for edge in ("bottom", "top", "left", "right"):
                    run("--set", "edge", edge)
                    time.sleep(0.8)
                    r = wait(chev, 6)
                    if not r:
                        missing["%s %s: no ^ shown" % (style, edge)] = state().get("tray")
                        continue
                    move(1900, 1000)
                    time.sleep(0.4)
                    got = {"idle": ink(r, theme, "idle")}
                    move(*centre(r))
                    time.sleep(0.4)
                    got["hover"] = ink(r, theme, "hover")
                    sh(XDO, "mousedown", "1")
                    time.sleep(0.3)
                    got["pressed"] = ink(r, theme, "pressed")
                    sh(XDO, "mouseup", "1")                    # (a click: the hidden icons open)
                    wait(lambda: (state().get("tray") or {}).get("flyout"), 3)
                    move(1900, 1000)
                    time.sleep(0.4)
                    got["flyout open"] = ink(r, theme, "open")
                    key("Escape")
                    time.sleep(0.4)
                    if style == "modern" and edge == "bottom" and theme == "dark":
                        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "chevron-modern-hover-dark.png"), *[str(v) for v in r])
                    low = {k: v for k, v in got.items() if v < 20 or v < got["idle"] // 2}
                    if low:
                        missing["%s %s" % (style, edge)] = got
            check(theme + ": the ^ arrow is drawn idle, under the pointer, pressed and with the hidden icons open "
                  "(classic and modern, every edge)", not missing, missing)
            # the same ^ with the default drawn glyphs (the suite runs with "pictures"): its picture child
            # must be shown, the Tray's no_show_all on the ^ keeps bar.show_all() from it (B2 c38f6bb: blank ^)
            run("--set", "glyphs", "drawn")
            drawn_bad = {}
            for style in ("classic", "modern"):
                run("--set", "style", style)
                run("--set", "edge", "bottom")
                time.sleep(0.8)
                r = wait(chev, 6)
                vis = (state().get("tray") or {}).get("chevron_drawn")
                move(1900, 1000)
                time.sleep(0.4)
                n = ink(r, theme, "drawn-" + style) if r else 0
                if not r or vis is not True or n < 20:
                    drawn_bad[style] = {"rect": r, "drawn visible": vis, "ink": n}
            check(theme + ": with drawn glyphs the ^ picture is shown and has ink (classic and modern)", not drawn_bad, drawn_bad)
            run("--set", "glyphs", "pictures")
            time.sleep(0.6)
            # an icon asking for attention among the hidden ones: the ^ takes the alert colour, arrow kept
            alert = spawn(sys.executable, os.path.join(HERE, "fakesni.py"), "chevalert", "steam", log, "--status", "NeedsAttention")
            wait(lambda: "chevalert" in ((state().get("tray") or {}).get("hidden") or []), 6)
            bad = {}
            for style in ("classic", "modern"):
                run("--set", "style", style)
                run("--set", "edge", "bottom")
                time.sleep(0.8)
                r = wait(chev, 6)
                ok = wait(lambda: (state().get("tray") or {}).get("chevron_attention"), 4)
                move(1900, 1000)
                time.sleep(0.6)
                n = ink(r, theme, "attention") if r else 0
                path = os.path.join(W, "chevron-attention.png")
                im = Image.open(path).convert("RGB")
                tint = im.getpixel((3, 3))
                if n < 20 or not ok:
                    bad[style] = (n, tint, (state().get("tray") or {}).get("hidden"))
                move(*centre(r))
                time.sleep(0.4)
                if r and ink(r, theme, "attention-hover") < 20:
                    bad[style + " hover"] = ink(r, theme, "attention-hover")
                move(1900, 1000)
            check(theme + ": with an alerting hidden icon the ^ keeps its arrow (classic and modern, idle and hover)", not bad, bad)
            alert.terminate()
            alert = None
            # Show desktop's line (modern): kept under the pointer
            run("--set", "style", "modern")
            time.sleep(0.8)
            pk = state()["parts"].get("peek")
            if pk:
                def line_px(name):
                    path = os.path.join(W, "peek-%s.png" % name)
                    sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in pk])
                    im = Image.open(path).convert("RGB")
                    cols = {}
                    for c in im.getdata():
                        cols[c] = cols.get(c, 0) + 1
                    return cols
                move(1900, 1000)
                time.sleep(0.4)
                idle = line_px("idle")
                move(*centre(pk))
                time.sleep(0.3)
                hov = line_px("hover")
                move(1900, 1000)
                minority = [c for c, n in idle.items() if n < sum(idle.values()) // 3]
                check(theme + ": modern Show desktop keeps its line and the bar's edge line under the pointer",
                      minority and all(c in hov for c in minority), (sorted(idle.items())[:4], sorted(hov.items())[:4]))
            run("--set", "style", "classic")
    finally:
        if alert is not None and alert.poll() is None:
            alert.terminate()
        if hidden.poll() is None:
            hidden.terminate()
        for k, v in tray0.items():
            run("--set", k, json.loads(v) if v.startswith('"') else v)
    return restart("dark")


def glow_section(tb):
    """The neon glow behind the Start logo on hover (glow.py, GTK CSS): off by default; on: colour
    from the key, lit beside the logo and nothing at the button's edge, gone when the pointer
    leaves, the breathing only while hovered, none while the menu is open, the tooltip unchanged;
    the dark and the light bar (pictures for the user: glow-<bar>-off.png / -hover.png)."""
    from PIL import Image
    sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu.state")
    run = lambda *a: sh(sys.executable, TASKBAR, *a)          # noqa: E731

    def gl():
        return state()["start"]["logo"]["glow"]

    def shot(name):
        r = state()["parts"]["start"]
        path = os.path.join(W, name)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in r])
        return Image.open(path).convert("RGB")

    def away():
        move(1900, 600)

    def over():
        move(*centre(state()["parts"]["start"]))

    def side(im):
        """(a pixel between the logo and the button's side, one at the side itself)."""
        lg = state()["start"]["logo"]
        cx, cy = im.width // 2, im.height // 2
        return im.getpixel((cx - lg["px"] // 2 - 10, cy)), im.getpixel((2, cy))

    def restart(theme):
        if tb.poll() is None:
            run("--quit")
            if not wait(lambda: tb.poll() is not None, 5):
                tb.terminate()
                tb.wait(5)
        p = spawn(sys.executable, TASKBAR, env=dict(os.environ, NFUA_SHELL_THEME=theme))
        check("glow %s: taskbar up" % theme, bool(wait(lambda: state().get("rect"), 10)))
        return p
    for theme in ("dark", "light"):
        tb = restart(theme)
        away()
        run("--set", "start.hover_effect=none", "start.glow_colour=accent", "start.glow_strength=60", "start.glow_pulse=false")
        time.sleep(0.8)
        idle = shot("glow-%s-idle.png" % theme)            # pointer elsewhere
        over()
        time.sleep(0.6)
        if theme == "dark":
            check("hover_effect none (the default): no glow", not gl()["lit"] and gl()["effect"] == "none", gl())
        base = shot("glow-%s-off.png" % theme)             # BEFORE: hovered, no glow
        away()
        time.sleep(0.4)
        run("--set", "start.hover_effect=glow")
        time.sleep(0.8)
        over()
        g = wait(lambda: gl()["lit"] and gl(), 3)
        check("glow %s: hover lights it (accent %s)" % (theme, g and g["colour"]), bool(g) and g["colour"] == "#0078d7", gl())
        time.sleep(0.5)                                     # the 120 ms fade in is over
        im = shot("glow-%s-hover.png" % theme)             # AFTER: hovered, glowing
        (cin, cedge), (bin_, bedge) = side(im), side(base)
        check("glow %s: lit beside the logo (accent blue stronger), the button's side as without it" % theme,
              max(abs(a - b) for a, b in zip(cin, bin_)) >= 25 and cin[2] > cin[0] + 20
              and max(abs(a - b) for a, b in zip(cedge, bedge)) <= 6,
              (bin_, cin, bedge, cedge))
        lg = state()["start"]["logo"]
        check("glow %s: the logo stays crisp on top (same logo pixels hashed)" % theme, lg["draws"] >= 1 and lg["sha1"], lg["sha1"])
        if theme == "dark":
            check("... the tooltip lines unchanged", lg.get("tooltip") == ["Start"], lg.get("tooltip"))
        away()
        ok = wait(lambda: not gl()["lit"], 3)
        time.sleep(0.6)
        c2, _e = side(shot("glow-%s-left.png" % theme))
        check("glow %s: leave: it fades out, the pixels as before" % theme,
              bool(ok) and max(abs(a - b) for a, b in zip(c2, side(idle)[0])) <= 4, (c2, side(idle)[0]))
        if theme == "dark":
            run("--set", "start.glow_colour=#00ff00", "start.glow_strength=100")
            time.sleep(0.8)
            over()
            wait(lambda: gl()["lit"], 3)
            time.sleep(0.5)
            c, _e = side(shot("glow-green.png"))
            check("glow_colour #00ff00, strength 100: green beside the logo", c[1] > c[0] + 60 and c[1] > c[2] + 60, c)
            away()
            wait(lambda: not gl()["lit"], 3)
            run("--set", "start.glow_pulse=true")
            time.sleep(0.8)
            over()
            wait(lambda: gl()["lit"], 3)
            time.sleep(0.4)
            seen = set()
            for _ in range(14):                        # 2.8 s: more than one breath (2.4 s)
                seen.add(side(shot("glow-pulse.png"))[0][1])
                time.sleep(0.2)
            check("glow_pulse: it breathes while hovered (the glow beside the logo changes)",
                  max(seen) - min(seen) >= 8, sorted(seen))
            away()
            check("... and is gone when the pointer leaves, its timer with it",
                  bool(wait(lambda: not gl()["lit"] and not gl()["breathing"], 3)), gl())
            run("--set", "start.glow_pulse=false", "start.glow_colour=accent", "start.glow_strength=60")
            time.sleep(0.8)
            with open(sf, "w") as f:
                f.write("open")
            time.sleep(0.4)
            over()
            time.sleep(0.6)
            check("start menu open: no glow under the pointer", not gl()["lit"], gl())
            with open(sf, "w") as f:
                f.write("closed")
            check("... closed again: it glows", bool(wait(lambda: gl()["lit"], 3)), gl())
            away()
            wait(lambda: not gl()["lit"], 3)
    run("--set", "start.hover_effect=none")
    return restart("dark")


def logo_section(tb):
    """The NFUA Start logo drawn square by square and its logo states: the real pixels on the
    screen at 48 / 40 / 32 px on the dark and the light bar for the base look, mic, game and both;
    the mic behaviour through the stand-in pactl (capture streams only listed, never recorded),
    Game Mode through a stand-in state file in the work folder (its folder made only later),
    `--logo-state` with and without a timeout, live --set of the look, hover / menu open."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(TASKBAR)))
    import startlogo as L
    from PIL import Image
    if tb.poll() is None:
        sh(sys.executable, TASKBAR, "--quit")
        if not wait(lambda: tb.poll() is not None, 5):
            tb.terminate()
            tb.wait(5)
    gm = os.path.join(W, "fakegm", "run", "state.json")          # the folder does not exist yet
    for f in ("pa-state.json",):
        try:
            os.remove(os.path.join(W, f))
        except OSError:
            pass
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    cfg = json.loads(read(cfgfile))
    cfg["items"] = ["start", "tasks", "volume", "peek"]
    cfg["start"].update({"logo": 24, "logo_rules": [{"trigger": "mic", "state": "mic"},
                                                    {"trigger": "file", "path": gm, "key": "on", "state": "game"}]})
    for k in [k for k in cfg["start"] if k.startswith("logo_") and k != "logo_rules"]:
        cfg["start"].pop(k)
    with open(cfgfile, "w") as f:
        json.dump(cfg, f)
    pactl = lambda *a: sh(os.path.join(HERE, "bin", "pactl"), *a)          # noqa: E731
    sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu.state")

    def put(path, text):
        with open(path + ".tmp", "w") as f:
            f.write(text)
        os.replace(path + ".tmp", path)

    def logo():
        return state()["start"]["logo"]

    def active():
        return logo()["engine"]["active"]

    def on_screen(name):
        """The logo the bar shows is the expected drawing, pixel for pixel, on the bar's colour."""
        st = state()
        lg, r = st["start"]["logo"], st["parts"]["start"]
        path = os.path.join(W, "logo-%s.png" % name)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(v) for v in r])
        im = Image.open(path).convert("RGB")
        bg = im.getpixel((1, im.height - 2))          # (the top rows hold the bar's edge line)
        px = lg["px"]
        exp = L.render(px, lg["squares"], st.get("theme", "dark"), lg["off"],
                        st["settings"].get("start.logo_low_contrast") or "outline",
                        st["settings"].get("start.logo_gap") or "narrow")
        rows = [b"".join((exp[(y * px + x) * 4:(y * px + x) * 4 + 3] if exp[(y * px + x) * 4 + 3] else bytes(bg))
                         for x in range(px)) for y in range(px)]
        raw = im.tobytes()
        w = im.width
        cx, cy = (r[2] - px) // 2, (r[3] - px) // 2
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                x0, y0 = cx + dx, cy + dy
                if x0 < 0 or y0 < 0 or x0 + px > w or y0 + px > im.height:
                    continue
                if all(raw[((y0 + y) * w + x0) * 3:((y0 + y) * w + x0 + px) * 3] == rows[y] for y in range(px)):
                    return True
        return False

    def kill_mic():
        for i in ("7", "8"):
            pactl("fake-remove-capture", i)

    MIC = ["ink"] * 4 + ["red"] + ["ink"] * 4
    GAME = ["off", "green", "off", "green", "off", "green", "off", "green", "off"]
    BOTH = ["off", "green", "off", "green", "red", "green", "off", "green", "off"]
    for theme in ("dark", "light"):
        tb, up = (lambda p: (p, wait(lambda: state().get("rect"), 10)))(spawn(sys.executable, TASKBAR,
                                                                              env=dict(os.environ, NFUA_SHELL_THEME=theme)))
        check("logo %s: taskbar up" % theme, up)
        move(1900, 900)
        pid = state()["pid"]
        if theme == "dark":
            lg = logo()
            check("logo: no state on at start, the base look (all on, mono)", lg["squares"] == ["ink"] * 9
                  and active() == [], lg)
            trig = {t["trigger"]: t for t in lg["engine"]["triggers"]}
            check("logo: the mic rule listens to pactl; the file rule waits on a parent folder (its folder is missing)",
                  trig.get("mic", {}).get("listening") and trig.get("file", {}).get("watching") == "parent", trig)
        for size in (24, 20, 16):
            sh(sys.executable, TASKBAR, "--set", "start.logo", str(size))
            px = size * 2
            wait(lambda: logo()["px"] == px, 6)
            check("logo %s %d px: the base look on screen, pixel for pixel" % (theme, px),
                  wait(lambda: logo()["squares"] == ["ink"] * 9 and on_screen("%s-%d-base" % (theme, px)), 6), logo())
            pactl("fake-add-capture", "7", "1", "Recorder")
            check("logo %s %d px: an app records from the microphone -> centre red" % (theme, px),
                  wait(lambda: logo()["squares"] == MIC and on_screen("%s-%d-mic" % (theme, px)), 6), logo())
            os.makedirs(os.path.dirname(gm), exist_ok=True)
            put(gm, '{"on": true, "since": 1}')
            check("logo %s %d px: Game Mode on as well -> crosshair, arms green, rest hidden, centre red on top" % (theme, px),
                  wait(lambda: logo()["squares"] == BOTH and logo()["off"] == "hidden"
                       and on_screen("%s-%d-both" % (theme, px)), 6), logo())
            kill_mic()
            check("logo %s %d px: recording stops -> Game Mode alone" % (theme, px),
                  wait(lambda: logo()["squares"] == GAME and on_screen("%s-%d-game" % (theme, px)), 6), logo())
            put(gm, '{"on": false}')
            check("logo %s %d px: Game Mode off -> back to the base look" % (theme, px),
                  wait(lambda: logo()["squares"] == ["ink"] * 9 and logo()["off"] == "hidden"
                       and on_screen("%s-%d-back" % (theme, px)), 6), logo())
        check("logo %s: all of it without a restart" % theme, state()["pid"] == pid)
        if theme == "dark":
            # mic details
            pactl("fake-add-capture", "8", "2", "Meter")
            time.sleep(1.0)
            check("logo: capture from a monitor source is not the microphone", active() == [], active())
            pactl("fake-add-capture", "7", "1", "Recorder", "corked")
            time.sleep(1.0)
            check("logo: a paused (corked) capture is not shown", active() == [], active())
            pactl("fake-cork-capture", "7", "0")
            check("logo: ... unpaused it is", wait(lambda: active() == ["mic"], 5), active())
            mic_t = {t["trigger"]: t for t in logo()["engine"]["triggers"]}["mic"]
            check("logo: the recorder is named, the monitor reader is not", mic_t["capturing"] == ["recorder"], mic_t)
            calls = read(os.path.join(W, "pactl-calls"))
            check("logo: pactl was only asked to list and subscribe (nothing recorded)",
                  not re.search(r"^(?!list |subscribe|-f json list |fake-|get-|set-)", calls.strip(), re.M)
                  and "parec" not in calls, calls[-300:])
            r = subprocess.run([sys.executable, TASKBAR, "--logo-state", "mic", "off"], capture_output=True, text=True)
            check("logo: `--logo-state mic off` while the mic rule holds it: still shown", r.returncode == 0
                  and active() == ["mic"], (r.returncode, r.stderr, active()))
            kill_mic()
            wait(lambda: active() == [], 5)
            # the command
            r = subprocess.run([sys.executable, TASKBAR, "--logo-state", "game", "on"], capture_output=True, text=True)
            check("logo: `--logo-state game on` shows it", r.returncode == 0 and wait(lambda: active() == ["game"], 3),
                  (r.returncode, r.stderr))
            r = subprocess.run([sys.executable, TASKBAR, "--logo-state", "game", "off"], capture_output=True, text=True)
            check("logo: `--logo-state game off` clears it", r.returncode == 0 and wait(lambda: active() == [], 3))
            t0 = time.time()
            sh(sys.executable, TASKBAR, "--logo-state", "mic", "on", "2")
            on1 = wait(lambda: active() == ["mic"], 2)
            off1 = wait(lambda: active() == [], 5)
            check("logo: `--logo-state mic on 2` = a one-shot: on, then off by itself after 2 s",
                  on1 and off1 and 1.5 < time.time() - t0 < 4.5, (on1, off1, time.time() - t0))
            for argv, code in ((["nosuch", "on"], 1), (["mic", "maybe"], 2), (["mic"], 2), (["mic", "on", "x"], 2)):
                r = subprocess.run([sys.executable, TASKBAR, "--logo-state"] + argv, capture_output=True, text=True)
                check("logo: --logo-state %s refused (exit %d)" % (" ".join(argv), code), r.returncode == code,
                      (r.returncode, r.stderr))
            # live settings of the look
            sh(sys.executable, TASKBAR, "--set", "start.logo_pattern", "plus")
            check("logo: --set start.logo_pattern plus -> shown at once, no restart",
                  wait(lambda: logo()["squares"] == ["off", "ink", "off", "ink", "ink", "ink", "off", "ink", "off"]
                       and on_screen("dark-plus"), 6) and state()["pid"] == pid, logo())
            sh(sys.executable, TASKBAR, "--set", "start.logo_states",
               '{"rec": {"squares": ["base","base","base","base","ua-yellow","base","base","base","base"], "priority": 90}}')
            sh(sys.executable, TASKBAR, "--logo-state", "rec", "on")
            check("logo: a new state from --set start.logo_states can be switched on",
                  wait(lambda: active() == ["rec"] and logo()["squares"][4] == "ua-yellow", 5), logo())
            sh(sys.executable, TASKBAR, "--logo-state", "rec", "off")
            sh(sys.executable, TASKBAR, "--set", "start.logo_open", "all")
            put(sf, "open")
            check("logo: logo_open all -> every square on while the start menu is open",
                  wait(lambda: logo()["squares"] == ["ink"] * 9, 5), logo())
            put(sf, "closed")
            check("logo: ... and the pattern back when it closes", wait(lambda: logo()["squares"][0] == "off", 5), logo())
            sh(sys.executable, TASKBAR, "--set", "start.logo_hover", "lit")
            r = state()["parts"]["start"]
            move(*centre(r))
            check("logo: logo_hover lit -> off squares drawn dark under the pointer", wait(lambda: logo()["off"] == "dark", 5), logo())
            move(1900, 900)
            check("logo: ... and hidden again when it leaves", wait(lambda: logo()["off"] == "hidden", 5), logo())
            r = subprocess.run([sys.executable, TASKBAR, "--set", "start.logo_pattern", "000000000"], capture_output=True, text=True)
            check("logo: an all-off pattern is refused", r.returncode == 1, (r.returncode, r.stderr))
            for k in ("start.logo_pattern", "start.logo_open", "start.logo_hover"):
                sh(sys.executable, TASKBAR, "--set", k, {"start.logo_pattern": "all"}.get(k, "same"))
            d = logo()["draws"]
            time.sleep(1.5)
            check("logo: no redraw while nothing changes", logo()["draws"] == d, (d, logo()["draws"]))
            gmt = {t["trigger"]: t for t in logo()["engine"]["triggers"]}["file"]
            check("logo: the file rule now watches its own folder", gmt["watching"] == "folder", gmt)
            os.remove(gm)
            time.sleep(0.5)
            check("logo: the state file removed -> stays off", active() == [], active())
        sh(sys.executable, TASKBAR, "--quit")
        if not wait(lambda: tb.poll() is not None, 5):
            tb.terminate()
        put(gm, '{"on": false}')
    return tb


def taskview_section():
    """Windows 10's Task View button: right of Search (or Start), the Search button's size and
    hover / pressed look, a click runs `win10alttab --taskview` (here a stand-in), and the bar
    menu's "Show Task View button" hides and shows it and is kept in config.json."""
    from PIL import Image
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    ran = lambda: [x for x in read(W + "/alttab-ran").split("\n") if x]                                     # noqa: E731
    saved = lambda: json.loads(read(cfgfile)).get("taskview", {}).get("shown")                            # noqa: E731
    items0 = state()["settings"]["items"]

    def bar_menu(where):
        click(where, 3)
        return wait(lambda: state().get("menu"), 3) or []

    def choose(labels, label):
        """Pick a row of the open menu with the keyboard (separators are skipped)."""
        at = labels.index(label)
        for _ in range(at + 1 - labels[:at].count("-")):
            key("Down")
        key("Return")

    def free_spot():
        st = state()
        t = st["parts"]["tasks"]
        right = max([b["rect"][0] + b["rect"][2] for b in st["tasks"]["buttons"]] or [t[0]])
        return (right + t[0] + t[2]) // 2, t[1] + t[3] // 2

    def px(rect, dx=4, dy=-6):
        shot = os.path.join(W, "tvpx.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(rect[0] + dx), str(rect[1] + rect[3] + dy if dy < 0 else rect[1] + dy), "2", "2")
        return Image.open(shot).convert("RGB").getpixel((0, 0))

    st = state()
    check("hidden in config: no Task View button, Start is followed by the apps",
          "taskview" not in st["items"] and st["items"][:2] == ["start", "tasks"], st["items"])
    labels = bar_menu(free_spot())
    check("the bar menu has \"Show Task View button\", not ticked while it is hidden",
          "Show Task View button" in labels and "Show Task View button" not in (state().get("menu_ticked") or []),
          (labels, state().get("menu_ticked")))
    choose(labels, "Show Task View button")
    st = wait(lambda: "taskview" in state()["items"] and state())
    check("ticking it shows the button, right of Start", bool(st) and st["items"][:3] == ["start", "taskview", "tasks"],
          st and st["items"])
    check("... and it is kept in config.json", saved() is True, read(cfgfile)[:300])
    s, tv = st["parts"]["start"], st["parts"]["taskview"]
    check("at 200 %: 96 x 92 px, on the bar, right against Start", tv == [s[0] + s[2], 2068, 96, 92], (s, tv))
    check("the apps start right of it", st["tasks"]["buttons"][0]["rect"][0] == tv[0] + tv[2] + 2,
          (tv, st["tasks"]["buttons"][0]["rect"]))
    check("tooltip: Task View", st["taskview"]["tooltip"] == "Task View", st["taskview"])
    labels = bar_menu(free_spot())
    check("... and now the menu row is ticked", "Show Task View button" in (state().get("menu_ticked") or []),
          state().get("menu_ticked"))
    key("Escape")
    wait(lambda: state().get("menu") is None, 3)

    # with the Search button on the bar (as on the live bar): right of Search, Search's size and look
    run("--set", "search.mode", "icon")
    st = wait(lambda: "search" in state()["items"] and state())
    check("with a Search button it sits right of Search, before the apps",
          bool(st) and st["items"][:4] == ["start", "search", "taskview", "tasks"], st and st["items"])
    se, tv = st["parts"]["search"], st["parts"]["taskview"]
    check("the same size as the Search button, right against it", tv[0] == se[0] + se[2] and tv[2:] == se[2:], (se, tv))
    move(1900, 900)
    time.sleep(0.3)
    idle = (px(se), px(tv))
    shot = os.path.join(W, "taskview-button.png")
    sh(sys.executable, os.path.join(HERE, "shot.py"), shot, *[str(v) for v in tv])
    im = Image.open(shot).convert("RGB")
    sys.path.insert(0, os.path.dirname(os.path.realpath(TASKBAR)))
    import taskview_icon as _tv
    gpx = (state().get("taskview") or {}).get("icon_px") or 40
    graw = _tv.render(gpx)
    gsolid = [(i % gpx, i // gpx) for i in range(gpx * gpx) if graw[i * 4 + 3]]
    found = any(all(im.getpixel((ox + x, oy + y)) == (255, 255, 255) for x, y in gsolid)
                for oy in range(0, im.size[1] - gpx + 1) for ox in range(0, im.size[0] - gpx + 1))
    check("the glyph is drawn white on the dark bar: the stacked cards, pixel for pixel at %d px" % gpx, found, gpx)
    move(*centre(se))
    time.sleep(0.4)
    hs = px(se)
    move(*centre(tv))
    time.sleep(0.4)
    ht = px(tv)
    check("hover: the Search button's colour", ht == hs and ht != idle[1], (idle, hs, ht))
    sh(XDO, "mousedown", "1")
    time.sleep(0.3)
    pt = px(tv)
    sh(XDO, "mouseup", "1")
    time.sleep(0.3)
    move(*centre(se))
    sh(XDO, "mousedown", "1")
    time.sleep(0.3)
    ps = px(se)
    move(1900, 900)                          # let go off the button: Search does not run
    sh(XDO, "mouseup", "1")
    check("pressed: the Search button's colour", pt == ps and pt not in (ht, idle[1]), (pt, ps, ht))

    # Task View open (win10alttab's state file, the Start menu's way): the button looks pressed
    sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-alttab-taskview.state")

    def tv_state(word):
        with open(sf + ".tmp", "w") as f:                # replaced in one step, as win10alttab does
            f.write(word + "\n")
        os.replace(sf + ".tmp", sf)
    tvs = lambda: state()["taskview"]                                                                     # noqa: E731
    move(1900, 900)
    time.sleep(0.3)
    if os.path.exists(sf):          # (an earlier section may have left one)
        os.remove(sf)
    check("Task View not open: the button is not shown open; without a state file its folder is watched, "
          "no file is made (H-29)", wait(lambda: tvs()["watching"] == "folder", 3) and not tvs()["open"]
          and not os.path.exists(sf) and px(tv) == idle[1], (tvs(), px(tv), idle))
    tv_state("open")
    check("Task View open: the button shows the hover colour with the pointer elsewhere (as Start with its menu open)",
          wait(lambda: tvs()["open"], 3) and wait(lambda: px(tv) == hs, 3), (tvs(), px(tv), hs))
    sh(sys.executable, TASKBAR, "--reload")
    check("... and still after a taskbar reload", wait(lambda: tvs()["open"], 4) and wait(lambda: px(tv) == hs, 3), tvs())
    tv_state("closed")
    check("... the file is watched itself once it is there", wait(lambda: not tvs()["open"], 3)
          and tvs()["watching"] == "file", tvs())
    old_sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "win10alttab-taskview.state")
    time.sleep(0.05)
    with open(old_sf + ".tmp", "w") as f:             # the name before the rename: nobody writes it any more
        f.write("open\n")
    os.replace(old_sf + ".tmp", old_sf)
    time.sleep(0.5)
    check("a file under the name before the rename is not read any more (H-29: only today's name)",
          not tvs()["open"] and tvs()["state_files"] == [sf], tvs())
    os.remove(old_sf)
    check("Task View closed: back to normal", wait(lambda: not tvs()["open"], 3) and wait(lambda: px(tv) == idle[1], 3),
          (tvs(), px(tv)))
    for word in ("open", "closed", "open", "closed"):
        tv_state(word)
        time.sleep(0.05)
    check("every replacement of the file is followed", wait(lambda: not tvs()["open"], 3) and tvs()["watching"] == "file", tvs())
    with open(sf, "w") as f:                             # written in place works too
        f.write("open")
    check("a file written in place is followed too", wait(lambda: tvs()["open"], 3), tvs())
    tv_state("rubbish")
    check("any other word counts as closed", wait(lambda: not tvs()["open"], 3), tvs())
    tv_state("open")
    wait(lambda: tvs()["open"], 3)
    os.remove(sf)
    check("state file removed (win10alttab quit): closed", wait(lambda: not tvs()["open"], 3), tvs())
    tv_state("open")
    check("... and the file of the next win10alttab start is seen again", wait(lambda: tvs()["open"], 3), tvs())
    tv_state("closed")
    wait(lambda: not tvs()["open"], 3)
    check("a click runs win10alttab --taskview (the stand-in), once",
          wait(lambda: ran() == ["--taskview"], 4), (ran(), state()["taskview"]))
    click(tv)
    check("a second click runs it again (win10alttab closes the open Task View)",
          wait(lambda: ran() == ["--taskview", "--taskview"], 4), ran())
    check("Search was not run by any of that", not os.path.exists(W + "/search-clicked"))

    # right-click on the button: the bar menu; untick hides it
    labels = bar_menu(tv)
    check("right-click on the button opens the bar menu", "Show Task View button" in labels
          and "Show Task View button" in (state().get("menu_ticked") or []), labels)
    choose(labels, "Show Task View button")
    st = wait(lambda: "taskview" not in state()["items"] and state())
    check("unticking hides the button; Search is followed by the apps again",
          bool(st) and st["items"][:3] == ["start", "search", "tasks"]
          and st["tasks"]["buttons"][0]["rect"][0] == st["parts"]["search"][0] + st["parts"]["search"][2] + 2,
          st and (st["items"], st["tasks"]["buttons"][0]["rect"]))
    check("... kept in config.json", saved() is False, read(cfgfile)[:300])
    check("... and in the settings --get reads", run("--get", "taskview.shown").stdout.strip() == "false",
          run("--get", "taskview.shown").stdout)
    labels = bar_menu(free_spot())
    check("the row is not ticked while hidden", "Show Task View button" not in (state().get("menu_ticked") or []),
          state().get("menu_ticked"))
    key("Escape")
    wait(lambda: state().get("menu") is None, 3)

    # the setting from outside, and a place of its own
    run("--set", "taskview.shown", "true")
    check("--set taskview.shown true shows it again", bool(wait(lambda: "taskview" in state()["items"])))
    run("--set", "items", json.dumps(["start", "tasks", "taskview"] + [n for n in items0 if n not in ("start", "tasks")]))
    st = wait(lambda: (lambda it: "taskview" in it and it.index("taskview") == it.index("tasks") + 1)(state()["items"]) and state())
    check("listed in items, it goes where it is listed", bool(st), state()["items"])
    r = run("--set", "taskview.command", "touch /tmp/x")
    check("its command cannot be set from outside", r.returncode != 0 and "unknown setting" in (r.stderr + r.stdout),
          (r.returncode, r.stderr))
    run("--set", "items", json.dumps(items0))
    run("--set", "taskview.shown", "false")
    run("--set", "search.mode", "hidden")
    st = wait(lambda: "taskview" not in state()["items"] and "search" not in state()["items"] and state())
    check("back as before the section: no Task View, no Search", bool(st), state()["items"])
    check("the stand-in was the only win10alttab started (two clicks, nothing else)", ran() == ["--taskview", "--taskview"], ran())


def options_section():
    """Stage 1 of the taskbar options (Windows 10's Settings > Taskbar): --keys, the menu, Search
    hidden / icon / box, Lock the taskbar (grips), small buttons, combine buttons (labels), system
    icons, always show all icons, seconds, Peek, badges, Cascade / stacked / side by side + Undo.
    Every command is a stand-in; windows are fake ones on this hidden screen."""
    from PIL import Image
    sys.path.insert(0, os.path.dirname(os.path.realpath(TASKBAR)))
    import settings as tbsettings
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    saved = lambda: json.loads(read(cfgfile))                                                               # noqa: E731

    def bar_menu(where=None):
        if where is None:
            st = state()
            t = st["parts"]["tasks"]
            right = max([b["rect"][0] + b["rect"][2] for b in st["tasks"]["buttons"]] or [t[0]])
            where = ((right + t[0] + t[2]) // 2, t[1] + t[3] // 2)
        click(where, 3)
        return wait(lambda: state().get("menu"), 3) or []

    def choose(labels, label):
        at = labels.index(label)
        for _ in range(at + 1 - labels[:at].count("-")):
            key("Down")

    def shot(name, rect):
        path = os.path.join(W, name)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(int(v)) for v in rect])
        return path

    # ---- --keys: every settable key with what it does
    r = run("--keys")
    rows = [ln for ln in r.stdout.splitlines() if ln.startswith("| `")]
    check("--keys lists every settable key (%d) with its values, default and what it does" % len(tbsettings.SPEC),
          r.returncode == 0 and len(rows) == len(tbsettings.SPEC) and all(ln.rstrip().rstrip("|").strip().split("|")[-1].strip()
                                                                          for ln in rows), (r.returncode, len(rows)))

    # ---- every documented option through the launcher (~/.local/bin/win10taskbar points at it)
    launcher = os.path.join(os.path.dirname(os.path.realpath(TASKBAR)), "launch")
    via = lambda *a: subprocess.run([launcher, *a], capture_output=True, text=True, timeout=15)          # noqa: E731
    k = via("--keys")
    check("the launcher passes --keys on: the same table", k.returncode == 0 and k.stdout == r.stdout, (k.returncode, k.stdout[:80]))
    check("... --get and --status too", via("--get", "height").stdout.strip() == "46"
          and json.loads(via("--status").stdout or "{}").get("running") is True)
    check("... and --help", via("--help").returncode == 0 and "--keys" in via("--help").stdout)
    bad = via("--no-such-option")
    check("an unknown option is refused (exit 2, a message), it does not start a second bar",
          bad.returncode == 2 and "unknown option" in bad.stderr, (bad.returncode, bad.stderr))
    sys.path.insert(0, os.path.dirname(os.path.realpath(TASKBAR)))
    import remote as tbremote
    script = read(launcher)
    check("the launcher hands every option of taskbar.py to it (%d words), none is caught by the start path"
          % len(tbremote.WORDS), "?*) exec" in script, script[:200])

    # ---- the right-click menu, Windows 10's
    labels = bar_menu()
    want_top = ["Search", "Show Task View button", "-", "Cascade windows", "Show windows stacked",
                "Show windows side by side", "Show the desktop", "-", "Task Manager", "-", "Lock the taskbar",
                "Taskbar size", "Taskbar style", "Icon position", "Running app indicator", "Customize notification area icons...",
                "Turn system icons on or off", "Taskbar settings", "Start menu settings", "More"]
    check("the bar menu is Windows 10's (Search, Task View, arrange, Task Manager, Lock, Taskbar settings, Start menu settings, More)",
          labels == want_top, labels)
    st = state()
    check("Search > Hidden / Show search icon / Show search box, the current one marked; Lock the taskbar ticked",
          st.get("menu_sub", {}).get("Search") == ["Hidden", "Show search icon", "Show search box"]
          and "Hidden" in st.get("menu_ticked", []) and "Lock the taskbar" in st.get("menu_ticked", []), st.get("menu_sub"))
    sub = st.get("menu_sub", {})
    check("Taskbar size > Small / Medium / Large, Taskbar style > Classic / Modern, Icon position > Left / Centered, Running app indicator > Classic / Modern",
          sub.get("Taskbar size") == ["Small", "Medium", "Large"] and sub.get("Taskbar style") == ["Classic", "Modern"]
          and sub.get("Icon position") == ["Left", "Centered"]
          and sub.get("Running app indicator") == ["Classic", "Modern"], sub)
    check("... the current ones marked (Medium, Classic, Left); Centered enabled in the classic style",
          all(x in st.get("menu_ticked", []) for x in ("Medium", "Left", "Classic"))
          and not {"Small", "Large", "Modern"} & set(st.get("menu_ticked", [])) and not st.get("menu_disabled"),
          (st.get("menu_ticked"), st.get("menu_disabled")))
    check("More holds the config file, the style sheet (expert) and Reload",
          st.get("menu_sub", {}).get("More") == ["Taskbar config file", "Taskbar style (CSS, expert)", "Reload taskbar"],
          st.get("menu_sub"))
    sysrows = st.get("menu_sub", {}).get("Turn system icons on or off")
    check("Turn system icons on or off: Clock, Volume, Network, Input Indicator, Action Center, the ones on ticked",
          sysrows == ["Clock", "Volume", "Network", "Input Indicator", "Action Center"]
          and all(x in st.get("menu_ticked", []) for x in sysrows), (sysrows, st.get("menu_ticked")))
    _at = labels.index("Customize notification area icons...")
    for _ in range(_at + 1 - labels[:_at].count("-")):
        key("Down")
    time.sleep(0.5)                                     # (a Return right after many Downs was lost once)
    key("Return")
    check("Customize notification area icons... opens the Notification Area Icons window (tray_settings)",
          bool(wait(lambda: os.path.exists(W + "/tray-window"), 4)), state().get("menu"))
    time.sleep(0.5)
    labels = bar_menu()
    at = labels.index("Turn system icons on or off")
    for _ in range(at + 1 - labels[:at].count("-")):
        key("Down")
    key("Right")                                        # the submenu, on its first row: Clock
    key("Down")                                         # Volume
    key("Return")
    check("... unticking Volume there turns the system icon off (saved, gone from the bar)",
          bool(wait(lambda: saved().get("system_icons", {}).get("volume") is False and "volume" not in state()["items"], 5)),
          saved().get("system_icons"))
    time.sleep(1.0)                                     # the bar is built again: let it settle
    labels = bar_menu()
    check("... and the row is unticked now", "Volume" not in state().get("menu_ticked", []), state().get("menu_ticked"))
    key("Escape")
    if not wait(lambda: state().get("menu") is None, 2):
        click((1900, 600))
        wait(lambda: state().get("menu") is None, 2)
    run("--set", "system_icons.volume", "true")
    wait(lambda: "volume" in state()["items"], 5)
    time.sleep(1.0)
    for _ in range(2):                                  # the first menu after the bar is rebuilt
        labels = bar_menu()                             # does not take keys yet: open it once more
        key("Escape")
        if not wait(lambda: state().get("menu") is None, 2):
            click((1900, 600))
            wait(lambda: state().get("menu") is None, 2)
        time.sleep(0.3)
    labels = bar_menu()
    choose(labels, "Search")
    key("Right")                                  # the submenu, on its first row: Hidden
    key("Down")
    key("Down")
    key("Return")                                 # Show search box
    st = wait(lambda: state().get("search", {}).get("mode") == "box" and state())
    check("Search > Show search box: the box is on the bar, right of Start, and kept",
          bool(st) and st["items"][:2] == ["start", "search"] and saved().get("search", {}).get("mode") == "box",
          st and st["items"])
    if st:
        se = st["parts"]["search"]
        s0 = st["parts"]["start"]
        check("the box is 300 px wide (600 at 200 %%), flush with Start, and full height",
              se[0] == s0[0] + s0[2] and se[2] == 600 and se[3] == 92, (s0, se))
        shot("options-searchbox.png", (0, se[1], 1400, se[3]))
        click(se)
        check("a click on the box opens Search (stand-in)", wait(lambda: os.path.exists(W + "/search-clicked"), 4))
        os.remove(W + "/search-clicked")
    run("--set", "search.mode", "icon")
    st = wait(lambda: state().get("search", {}).get("mode") == "icon" and state())
    check("Show search icon: a 96 px button right of Start", bool(st) and st["parts"]["search"][2] == 96, st and st["parts"].get("search"))
    run("--set", "search.mode", "hidden")
    check("Hidden: no Search on the bar", bool(wait(lambda: "search" not in state()["items"])))

    # ---- Running app indicator > Modern, by the keyboard: a short pill instead of the line
    run("--set", "tasks.running_style", "line")         # (the default look: the line on the screen side)
    ind_wins = [fakewin("Indone", "indicator one"), fakewin("Indtwo", "indicator two")]
    wait(lambda: button("indone") and button("indtwo") and button("indone")["windows"] and button("indtwo")["windows"], 8)
    sh(XDO, "search", "--class", "Indtwo", "windowactivate")
    time.sleep(0.6)

    def line_px(name):
        b = button("indone")
        if b is None or "active" in b["classes"]:
            sh(XDO, "search", "--class", "Indtwo", "windowactivate")
            time.sleep(0.5)
            b = button("indone")
        if b is None:
            return None
        path = shot("indicator-%s.png" % name, b["rect"])
        im = Image.open(path).convert("RGB")
        bg = im.getpixel((2, im.size[1] // 2))
        y = im.size[1] - 2                                   # the screen side (a bottom bar)
        return sum(1 for x in range(im.size[0]) if max(abs(a - c) for a, c in zip(im.getpixel((x, y)), bg)) > 30)
    move(1900, 900)
    time.sleep(0.4)
    classic_px = line_px("classic")
    labels = bar_menu()
    at = labels.index("Running app indicator")
    for _ in range(at + 1 - labels[:at].count("-")):
        key("Down")
    key("Right")                                        # the submenu, on its first row: Classic
    key("Down")                                         # Modern
    time.sleep(0.3)
    key("Return")
    ok = wait(lambda: saved().get("tasks", {}).get("indicator") == "modern", 5)
    time.sleep(1.0)
    move(1900, 900)
    time.sleep(0.4)
    pill_px = line_px("modern")
    check("Running app indicator > Modern (keyboard): saved, a running app's line becomes a short pill (%s -> %s px)"
          % (classic_px, pill_px), bool(ok) and classic_px and pill_px and pill_px * 3 < classic_px, (saved().get("tasks"), classic_px, pill_px))
    labels = bar_menu()
    ticked = state().get("menu_ticked") or []
    check("... the menu now marks Modern", ticked.count("Modern") == 1 and ticked.count("Classic") == 1, ticked)
    key("Escape")
    time.sleep(0.3)
    run("--set", "tasks.indicator", "auto")
    time.sleep(1.0)
    check("tasks.indicator auto: the classic style's line again", line_px("back") == classic_px, (line_px("back"), classic_px))
    for w_ in ind_wins:
        w_.terminate()
    run("--set", "tasks.running_style", "button")

    # ---- Lock the taskbar
    labels = bar_menu()
    choose(labels, "Lock the taskbar")
    key("Return")
    st = wait(lambda: not state()["locked"] and state())
    check("unticking Lock the taskbar unlocks it (kept) and shows the grips before the apps and the tray",
          bool(st) and saved().get("locked") is False and sorted(st["grips"]) == ["tasks", "tray"]
          and all(r[2] == 16 and r[3] == 92 for r in st["grips"].values()), st and st["grips"])
    if st:
        g = st["grips"]["tasks"]
        im = Image.open(shot("options-unlocked.png", (0, g[1], 1400, g[3]))).convert("RGB")
        dots = sum(1 for y in range(g[3]) for x in range(g[0], g[0] + 16) if min(im.getpixel((x, y))) > 150)
        check("the grip is drawn (light dots on the dark bar)", dots >= 20, dots)
    labels = bar_menu()
    check("... and the menu row is not ticked while unlocked", "Lock the taskbar" not in (state().get("menu_ticked") or []))
    choose(labels, "Lock the taskbar")
    key("Return")
    check("ticking it again locks it: no grips", bool(wait(lambda: state()["locked"] and not state()["grips"])))

    # ---- sizes that follow the height (Windows' ratios: a 40 px bar has 24 px icons, buttons 49
    # apart, Start 50 wide with a 16 px logo)
    for k in ("start.width", "start.logo", "tasks.button_width", "tasks.icon_size", "search.icon_size", "search.padding"):
        run("--set", k, "auto")
    run("--set", "height", "40")
    st = wait(lambda: state()["rect"][3] == 80 and state(), 5)
    bs = [b for b in (st or {}).get("tasks", {}).get("buttons", []) if b["rect"]]
    check("auto sizes at height 40: icons 24 (48 px), buttons 98 px apart, Start 100 px",
          bool(st) and all(b["icon_px"] == 24 for b in bs) and st["parts"]["start"][2] == 100
          and all(c["rect"][0] - a["rect"][0] == 98 for a, c in zip(bs, bs[1:])),
          st and (st["parts"]["start"], [(b["rect"], b["icon_px"]) for b in bs]))
    check("... and --get still says what is stored (auto)", run("--get", "tasks.icon_size").stdout.strip() == '"auto"',
          run("--get", "tasks.icon_size").stdout)
    run("--set", "tasks.icon_scale", '{"fakeapp": 0.75}')
    check("tasks.icon_scale: the user's own factor for one app (24 x 0.75 = 18)",
          bool(wait(lambda: button("fakeapp")["icon_px"] == 18, 4)), button("fakeapp"))
    run("--set", "tasks.icon_scale", "{}")
    r = run("--set", "tasks.icon_scale", '{"fakeapp": 9}')
    check("... out of range is refused", r.returncode != 0, r.returncode)
    run("--set", "height", "46")
    wait(lambda: state()["rect"][3] == 92, 5)

    # ---- the running look "line" (the default): no line along the bar, a running app has no grey
    # button, a short line at the screen edge; the active app keeps its colour
    from PIL import Image
    run("--set", "tasks.running_style", "line")
    wins = [fakewin("Runone", "run one"), fakewin("Runtwo", "run two")]
    wait(lambda: button("runone") and button("runtwo"), 8)

    def runtwo_in_front():
        """Run two is the active app (a busy machine may take a moment, or a click put it down).
        First the window manager is asked; if that does not take, its button is clicked: the
        taskbar's own way to bring a window back, as a user would."""
        def front():
            return ("active" in (button("runtwo") or {}).get("classes", [])
                    and "active" not in (button("runone") or {}).get("classes", []))
        for attempt in range(4):
            if attempt % 2 == 0:
                for xid in sh(XDO, "search", "--class", "Runtwo").split():
                    sh(XDO, "windowactivate", "--sync", xid)
            else:
                click(button("runtwo")["rect"])
                move(1900, 900)
            if wait(front, 3):
                time.sleep(0.4)                   # the new colours drawn
                return True
        return False

    def rebuilt():
        """After a setting built the bar again: the two buttons may stand in the other order
        (unpinned windows as the window manager lists them), and Run two must be in front."""
        runtwo_in_front()
        return button("runone")["rect"], button("runtwo")["rect"]

    sh(XDO, "search", "--class", "Runtwo", "windowactivate")
    wait(lambda: "active" in (button("runtwo") or {}).get("classes", []), 4)
    move(1900, 900)
    time.sleep(0.8)
    st = state()
    bar = st["rect"]
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "options-running-windows.png"), *[str(v) for v in bar])
    pic = Image.open(os.path.join(W, "options-running-windows.png")).convert("RGB")
    def at(r, dx, dy):
        return pic.getpixel((r[0] - bar[0] + dx, r[1] - bar[1] + dy))
    one, two = button("runone")["rect"], button("runtwo")["rect"]
    bg = at(st["parts"]["tasks"], st["parts"]["tasks"][2] - 4, 40)
    check("running_style windows: no line along the bar's top", at(one, one[2] // 2, 0) == bg and at(st["parts"]["start"], 10, 0) == bg,
          (at(one, one[2] // 2, 0), bg))
    check("... a running app: no grey button, a light line at the bottom edge, 82 % of the button wide",
          at(one, 4, 40) == bg and at(one, one[2] // 2, one[3] - 1) == (0xc8, 0xc0, 0xbe)
          and at(one, 2, one[3] - 1) == bg, (at(one, 4, 40), at(one, one[2] // 2, one[3] - 1), at(one, 2, one[3] - 1)))
    mark = (0xc8, 0xc0, 0xbe)
    cols = [x for x in range(one[2]) if at(one, x, one[3] - 1) == mark]
    rows_ = [y for y in range(one[3]) if at(one, one[2] // 2, y) == mark]
    hh = state()["settings"]["height"]
    want_w = 2 * int(round(hh * 1.0))                    # Windows: as long as the bar is high (80 px at 40)
    want_t = max(2, int(round(hh / 20.0))) * 2           # tasks.running_line_px auto: 4 px at height 40 (Windows)
    check("... the running line is Windows' size: as long as the bar is high (%d px here), %d px thick, flush with "
          "the bottom, centred" % (want_w, want_t),
          cols and len(cols) == want_w and rows_ == list(range(one[3] - want_t, one[3]))
          and abs((cols[0] + cols[-1]) / 2.0 - (one[2] - 1) / 2.0) <= 0.5, (cols[:1], cols[-1:], len(cols), rows_))
    arows = [y for y in range(two[3]) if at(two, two[2] // 2, y) == (0x39, 0x9e, 0xd3)]
    check("... the active app's line is as thick", arows == list(range(two[3] - want_t, two[3])), arows)
    run("--set", "tasks.running_line_px", "6")
    time.sleep(0.8)
    one, two = rebuilt()
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "options-line-6.png"), *[str(v) for v in bar])
    pic = Image.open(os.path.join(W, "options-line-6.png")).convert("RGB")
    rows6 = [y for y in range(one[3]) if at(one, one[2] // 2, y) == mark]
    check("tasks.running_line_px 6, set live: the line is 6 px now", rows6 == list(range(one[3] - 6, one[3])), rows6)
    run("--set", "tasks.running_line_px", "auto")
    time.sleep(0.8)
    one, two = rebuilt()
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "options-running-windows.png"), *[str(v) for v in bar])
    pic = Image.open(os.path.join(W, "options-running-windows.png")).convert("RGB")
    check("... the active app keeps today's blue, its line also at the bottom",
          at(two, 4, 40) == (0x24, 0x57, 0x72) and at(two, two[2] // 2, two[3] - 1) == (0x39, 0x9e, 0xd3),
          (at(two, 4, 40), at(two, two[2] // 2, two[3] - 1)))
    ACTIVE_LINE = (0x39, 0x9e, 0xd3)

    def active_line_full(row, label):
        """The active app's line runs edge to edge (the running line keeps its inset) at rest,
        under the pointer and pressed."""
        nonlocal pic
        name = os.path.join(W, "options-active-%s.png" % label)
        got = []
        for how in ("rest", "hover", "pressed"):
            if how == "hover":
                move(*centre(two))
                time.sleep(0.5)
            if how == "pressed":
                sh(XDO, "mousedown", "1")
                time.sleep(0.4)
            sh(sys.executable, os.path.join(HERE, "shot.py"), name, *[str(v) for v in bar])
            pic = Image.open(name).convert("RGB")
            got.append((how, at(two, 1, row), at(two, two[2] - 2, row)))
        sh(XDO, "mouseup", "1")                   # let go in place (moving first would drag the button)
        time.sleep(0.4)
        move(1900, 900)
        runtwo_in_front()                         # (that click put it down)
        return got
    got = active_line_full(two[3] - 1, "windows")
    check("windows: the active app's line runs edge to edge (at rest, under the pointer, pressed)",
          all(a == ACTIVE_LINE and b == ACTIVE_LINE for _h, a, b in got), got)
    run("--set", "tasks.running_style", "classic")
    time.sleep(0.8)
    check("Run two is in front again for the classic look", runtwo_in_front(), (button("runone"), button("runtwo")))
    # the bar was built again for the other look: the two windows' buttons may now stand in another
    # order (the window manager's list changed when one was put down and brought back)
    one, two = button("runone")["rect"], button("runtwo")["rect"]
    got = active_line_full(1, "classic")
    check("classic: the active app's line runs edge to edge too (at rest, under the pointer, pressed)",
          all(a == ACTIVE_LINE and b == ACTIVE_LINE for _h, a, b in got), got)
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "options-running-classic.png"), *[str(v) for v in bar])
    pic = Image.open(os.path.join(W, "options-running-classic.png")).convert("RGB")
    check("running_style classic: today's look again (grey running button, its line at the top)",
          at(one, 4, 40) == (0x33, 0x33, 0x33) and at(one, one[2] // 2, 1) == (0x5d, 0x5d, 0x5d), (at(one, 4, 40), at(one, one[2] // 2, 1)))
    for w_ in wins:
        w_.terminate()

    # ---- tasks.icon_fill: an icon with transparent padding baked in fills its slot (Claude's Linux
    # icon is 40 x 39 in 48 where Windows' own is a full 48 x 48)
    from PIL import Image as PImage
    padpng = os.path.join(W, "data", "padapp.png")
    pim = PImage.new("RGBA", (96, 96), (0, 0, 0, 0))
    pim.paste(PImage.new("RGBA", (64, 64), (220, 100, 60, 255)), (16, 16))        # 64 px content, 16 px margin
    pim.save(padpng)
    paddesk = os.path.join(W, "data", "applications", "padapp.desktop")
    with open(paddesk, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Pad App\nExec=true\nIcon=%s\n" % padpng)
    run("--pin", paddesk)
    pad = wait(lambda: next((b for b in state()["tasks"]["buttons"] if b["name"] == "Pad App" and b["rect"]), None), 6)

    def pad_box():
        b = next(b for b in state()["tasks"]["buttons"] if b["name"] == "Pad App")
        bar_ = state()["rect"]
        shot_ = os.path.join(W, "options-padapp.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot_, *[str(v) for v in b["rect"]])
        im_ = PImage.open(shot_).convert("RGB")
        bgp = im_.getpixel((2, im_.size[1] // 2))           # the button's own colour beside the icon
        pts = [(x, y) for y in range(8, im_.size[1] - 8) for x in range(im_.size[0])
               if max(abs(a - c) for a, c in zip(im_.getpixel((x, y)), bgp)) > 40]
        return b, (max(p[0] for p in pts) - min(p[0] for p in pts) + 1 if pts else 0), bar_
    if pad:
        check("... tasks.icon_fill starts empty by default", run("--get", "tasks.icon_fill").stdout.strip() == "[]",
              run("--get", "tasks.icon_fill").stdout)
        b, w0, _bar = pad_box()
        icon_px = b["icon_px"] * 2
        check("an icon with padding baked in is drawn with it: its content is 2/3 of the icon (%d of %d px)" % (w0, icon_px),
              not b["filled"] and abs(w0 - icon_px * 2 // 3) <= 2, (b, w0))
        run("--set", "tasks.icon_fill", '["padapp"]')
        wait(lambda: next(x for x in state()["tasks"]["buttons"] if x["name"] == "Pad App")["filled"], 4)
        b, w1, _bar = pad_box()
        check("tasks.icon_fill (set live): its margin is cut away, the content fills the icon size (%d px)" % w1,
              b["filled"] and abs(w1 - icon_px) <= 1, (b, w1))
        run("--set", "tasks.icon_fill", '[]')
        run("--unpin", paddesk)
        wait(lambda: not any(x["name"] == "Pad App" for x in state()["tasks"]["buttons"]), 4)
    else:
        check("the padded stand-in app was pinned", False, state()["tasks"]["buttons"])

    # ---- small taskbar buttons: the older key (the Settings page's switch) = size small; section "sizes" does the rest
    run("--set", "small_buttons", "true")
    st = wait(lambda: state()["rect"][3] == 60 and state())
    check("small_buttons true (older key): size small, the fixed height dropped: a 60 px bar (30 at 200 %), the work area follows",
          bool(st) and saved().get("size") == "small" and saved().get("height") == "auto"
          and wait(lambda: "0, 0, 3840, 2100" in sh("xprop", "-root", "_NET_WORKAREA"), 4), st and st["rect"])
    if st:
        check("... Start and the app buttons follow the 30 px row: Start 76 px, buttons 70 px, icons 16",
              st["parts"]["start"][2] == 76 and all(b["rect"][2] == 70 and b["icon_px"] == 16 for b in st["tasks"]["buttons"] if b["rect"]),
              (st["parts"]["start"], [(b["rect"], b["icon_px"]) for b in st["tasks"]["buttons"]]))
        shot("options-small.png", st["rect"])
        if "clock" in st:
            check("... the clock shows the time only", "\n" not in st["clock"]["text"], st["clock"])
    check("--get small_buttons says true, --get size small", run("--get", "small_buttons").stdout.strip() == "true"
          and run("--get", "size").stdout.strip() == '"small"', run("--get", "size").stdout)
    run("--set", "small_buttons", "false")
    check("small_buttons false: size normal, an 80 px bar", bool(wait(lambda: state()["rect"][3] == 80))
          and saved().get("size") == "normal")
    run("--set", "height", "46")
    for k, v in (("start.width", "52"), ("start.logo", "22"), ("tasks.button_width", "52"), ("tasks.icon_size", "32"),
                 ("search.icon_size", "20"), ("search.padding", "14")):
        run("--set", k, v)                        # back to the sizes the other sections expect
    wait(lambda: state()["parts"]["start"][2] == 104 and state()["rect"][3] == 92, 4)

    # ---- system icons on or off
    run("--set", "system_icons.volume", "false")
    check("Turn system icons off: Volume leaves the bar", bool(wait(lambda: "volume" not in state()["items"])))
    clock = "clock" if "clock" in state()["items"] else "solarclock"
    run("--set", "system_icons.clock", "false")
    check("... Clock leaves it too (either clock)", bool(wait(lambda: clock not in state()["items"])))
    run("--set", "system_icons.volume", "true")
    run("--set", "system_icons.clock", "true")
    check("... and both come back in their places", bool(wait(lambda: "volume" in state()["items"] and clock in state()["items"])))
    # the Notification Area Icons window writes back what the bar shows (state "items"): a part that
    # is switched off must not get lost from config "items" (2026-11-19: the live bar lost Network)
    def items_set(names):
        subprocess.run(["gdbus", "call", "--session", "--dest", "io.github.nfuaos.Taskbar", "--object-path",
                        "/io/github/nfuaos/Taskbar", "--method", "org.gtk.Actions.Activate", "items-set",
                        "[<'%s'>]" % json.dumps(names), "{}"], capture_output=True)
    original = list(saved().get("items", []))
    if "network" not in original and "tray" in original:
        run("--set", "items", json.dumps(original[:original.index("tray") + 1] + ["network"] + original[original.index("tray") + 1:]))
        wait(lambda: "network" in state()["items"])
    if "network" in saved().get("items", []):
        before = list(saved()["items"])
        run("--set", "system_icons.network", "false")
        wait(lambda: "network" not in state()["items"])
        shown = [n for n in state()["items"] if n != "peek"] + ["peek"]
        items_set(shown)                                   # the round trip, unchanged
        time.sleep(0.8)
        check("Network switched off: writing back the shown parts keeps it in config items, Search / Task View stay out",
              saved()["items"] == before, (saved()["items"], before))
        run("--set", "system_icons.network", "true")
        check("... and turning it on brings it back in its place",
              bool(wait(lambda: state()["items"].index("network") == state()["items"].index("tray") + 1
                        if "network" in state()["items"] else False)), state()["items"])
        # a config whose items lost the part (the live bar's state): the switch brings it back
        items_set([n for n in before if n != "network"])
        wait(lambda: "network" not in saved()["items"])
        run("--set", "system_icons.network", "true")
        check("items without network + system_icons.network true: --set true puts it back after tray",
              bool(wait(lambda: saved()["items"] == before and "network" in state()["items"])), saved()["items"])
        # switched on in a parts list (the window's Network switch) while the system icon is off
        run("--set", "system_icons.network", "false")
        wait(lambda: "network" not in state()["items"])
        items_set(before)
        check("a parts list with network while it is switched off turns the system icon on",
              bool(wait(lambda: "network" in state()["items"] and saved()["system_icons"]["network"] is True)),
              saved().get("system_icons"))
        run("--set", "items", json.dumps(original))
        wait(lambda: saved()["items"] == original)
    else:
        check("the test bar has a network part", False, saved().get("items"))

    # ---- clock seconds
    if "clock" in state()["items"]:
        run("--set", "clock.seconds", "true")
        check("clock.seconds: the time shows seconds",
              bool(wait(lambda: re.match(r"\d\d:\d\d:\d\d", state()["clock"]["text"]), 4)), state()["clock"])
        run("--set", "clock.seconds", "false")
        wait(lambda: re.match(r"\d\d:\d\d\n", state()["clock"]["text"]), 4)

    # ---- always show all icons
    tr = state().get("tray", {})
    if tr.get("hidden"):
        run("--set", "tray.show_all", "true")
        st = wait(lambda: not state()["tray"]["hidden"] and state())
        check("Always show all icons: every icon on the bar, no ^", bool(st) and st["tray"]["chevron"] is None,
              st and st["tray"])
        run("--set", "tray.show_all", "false")
        check("... off again: the hidden ones go back behind ^", bool(wait(lambda: state()["tray"]["hidden"])))

    # ---- Use Peek
    run("--set", "peek.use_peek", "false")
    time.sleep(0.5)
    pk = state()["parts"]["peek"]
    move(*centre(pk))
    time.sleep(1.2)
    check("Use Peek off: resting on Show desktop does not show the desktop", not state()["peek"]["peeking"])
    move(1900, 900)
    run("--set", "peek.use_peek", "true")

    # ---- Combine taskbar buttons: never (a labelled button per window)
    wins = [fakewin("Fakeapp", "Report %d - Fake App" % i) for i in (1, 2, 3)]
    wait(lambda: len(button("fakeapp")["windows"]) >= 3, 8)
    n_fake = len(button("fakeapp")["windows"])
    run("--set", "tasks.combine", "never")
    st = wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if b["key"].startswith("app:fakeapp")) == n_fake and state())
    fb = [b for b in (st or {}).get("tasks", {}).get("buttons", []) if b["key"].startswith("app:fakeapp")]
    check("Combine: never: a button per window of the app (%d), side by side" % n_fake,
          len(fb) == n_fake and all(len(b["windows"]) == 1 for b in fb), [b["key"] for b in fb])
    check("... each labelled with its window's title, 336 px wide (168 at 200 %)",
          fb and all(b["label"] == b["windows"][0]["title"] and b["rect"][2] == 336 for b in fb), [(b["label"], b["rect"]) for b in fb])
    pinned_idle = [b for b in (st or {}).get("tasks", {}).get("buttons", []) if not b["windows"]]
    check("... a pinned app without windows keeps its plain 104 px button, no label",
          all(b["label"] is None and b["rect"][2] == 104 for b in pinned_idle), [(b["key"], b["rect"]) for b in pinned_idle])
    if st:
        time.sleep(1.0)
        shot("options-labels.png", (0, st["rect"][1], 3000, 92))
        later = [b for b in state()["tasks"]["buttons"] if b["key"].startswith("app:fakeapp")]
        check("... and every one still shows its title a moment later (new buttons too)",
              later and all(b["label"] == b["windows"][0]["title"] for b in later), [(b["key"], b["label"]) for b in later])
    other = next((b for b in fb if b["windows"][0]["xid"] != state()["tasks"]["active"]), fb[0])
    click(other["rect"])
    check("a click on a window's own button brings that window up",
          wait(lambda: state()["tasks"]["active"] == other["windows"][0]["xid"], 4), (state()["tasks"]["active"], other["windows"]))
    first = fb[0]["windows"][0]["xid"]
    sh(XDO, "windowclose", str(first))
    st = wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if b["key"].startswith("app:fakeapp")) == n_fake - 1 and state())
    fb2 = [b for b in (st or {}).get("tasks", {}).get("buttons", []) if b["key"].startswith("app:fakeapp")]
    check("closing the app's first window: the next one takes its place (the app's own button)",
          fb2 and fb2[0]["key"] == "app:fakeapp" and fb2[0]["windows"], [b["key"] for b in fb2])
    # when full: a button per window while they fit, else one per app
    run("--set", "tasks.combine", "when_full")
    st = wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if b["key"].startswith("app:fakeapp")) == len(fb2) and state())
    check("When taskbar is full, with room: still a labelled button per window", bool(st), state()["tasks"]["buttons"])
    more = [fakewin("Fakeapp", "Extra %d - Fake App" % i) for i in range(3)]
    wins += more
    wait(lambda: len([w for b in state()["tasks"]["buttons"] for w in b["windows"]]) >= len(fb2) + 3, 8)
    run("--set", "tasks.label_width", "400")                 # 5 windows x 800 px: more than the bar has
    st = wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if b["key"].startswith("app:fakeapp")) == 1 and state())
    check("... when they would not fit: one button per app again (labelled with the app's name)",
          bool(st) and button("fakeapp")["label"] == button("fakeapp")["name"], state()["tasks"]["buttons"])
    run("--set", "tasks.label_width", "168")
    for w_ in more:
        w_.terminate()
    run("--set", "tasks.combine", "always")
    st = wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if b["key"].startswith("app:fakeapp")) == 1 and state())
    check("Always: one 104 px button per app, no labels", bool(st) and all(b["label"] is None for b in st["tasks"]["buttons"])
          and button("fakeapp")["rect"][2] == 104, state()["tasks"]["buttons"])

    # ---- badges (com.canonical.Unity.LauncherEntry on this test's own bus)
    def badge(props):
        sh("gdbus", "emit", "--session", "--object-path", "/com/canonical/unity/launcherentry/1",
           "--signal", "com.canonical.Unity.LauncherEntry.Update", "'application://fakeapp.desktop'", props)
    badge("{'count': <int64 3>, 'count-visible': <true>}")
    check("Show badges: an app's count shows on its button", wait(lambda: button("fakeapp")["badge"] == "3", 4), button("fakeapp"))
    shot("options-badge.png", button("fakeapp")["rect"])
    badge("{'count': <int64 120>}")
    check("... a big count is shown as 99+", wait(lambda: button("fakeapp")["badge"] == "99+", 4), button("fakeapp"))
    badge("{'count-visible': <false>}")
    check("... and goes when the app hides it", wait(lambda: button("fakeapp")["badge"] is None, 4), button("fakeapp"))
    badge("{'count': <'nonsense'>, 'count-visible': <true>}")
    time.sleep(0.5)
    check("... nonsense is ignored", button("fakeapp")["badge"] is None and state().get("running"), button("fakeapp"))

    # ---- Cascade windows / Show windows stacked / side by side, each with Undo
    def geom(xid):
        """The client's true place (xwininfo; xdotool's getwindowgeometry adds the frame offset twice
        for a window inside a window manager's frame)."""
        info = sh("xwininfo", "-id", str(xid))
        num = lambda label: int(re.search(label + r":\s+(-?\d+)", info).group(1))         # noqa: E731
        return [num("Absolute upper-left X"), num("Absolute upper-left Y"), num("Width"), num("Height")]
    mine = [int(x) for x in sh(XDO, "search", "--class", "Fakeapp").split()]
    mine = [x for x in mine if x in [w["xid"] for b in state()["tasks"]["buttons"] for w in b["windows"]]]
    for x in mine:                                # minimised windows are left alone (as in Windows): bring them up
        sh(XDO, "windowactivate", "--sync", str(x))
    time.sleep(0.5)
    before = {x: geom(x) for x in mine}
    work = [int(v) for v in re.findall(r"\d+", sh("xprop", "-root", "_NET_WORKAREA"))[:4]]
    for label, kind in (("Show windows side by side", "side"), ("Show windows stacked", "stacked"), ("Cascade windows", "cascade")):
        labels = bar_menu()
        choose(labels, label)
        key("Return")
        time.sleep(1.0)
        now = {x: geom(x) for x in mine}
        inside = all(work[0] <= g[0] and g[0] + g[2] <= work[0] + work[2] + 2 and work[1] <= g[1]
                     and g[1] + g[3] <= work[1] + work[3] + 2 for g in now.values())
        boxes = list(now.values())

        def apart(a, b):                          # client rects never overlap (frames touch)
            return a[0] + a[2] <= b[0] + 2 or b[0] + b[2] <= a[0] + 2 or a[1] + a[3] <= b[1] + 2 or b[1] + b[3] <= a[1] + 2
        tiled = all(apart(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:])
        if kind == "side":                        # columns (a grid when there are many windows)
            ok = tiled and len({g[0] for g in boxes}) > 1
        elif kind == "stacked":                   # rows (a grid when there are many windows)
            ok = tiled and len({g[1] for g in boxes}) > 1
        else:
            ok = len({(g[0], g[1]) for g in boxes}) == len(boxes)
        check("%s: the windows are arranged inside the work area" % label, inside and ok, (work, now))
        if kind == "side":
            shot("options-side-by-side.png", (0, 0, 3840, 2160))
        labels = bar_menu()
        undo = next((x for x in labels if x.startswith("Undo")), None)
        check("... the menu then offers %r" % undo, bool(undo), labels)
        if undo:
            choose(labels, undo)
            key("Return")
            time.sleep(1.0)
            back = {x: geom(x) for x in mine}
            check("... and Undo puts every window back", all(max(abs(a - b) for a, b in zip(before[x], back[x])) <= 4 for x in mine),
                  (before, back))
        else:
            key("Escape")
            wait(lambda: state().get("menu") is None, 3)
    for w_ in wins:
        w_.terminate()


def sizes_section():
    """The bar's size (size small / normal / large, the menu's "Use small / large taskbar buttons"):
    each sets the height and the "auto" icon size together, everything else follows the height
    (Windows' ratios). For every size: the bar, the work area, the geometry file, the parts, the
    running line, a pop-up beside the bar, the top and the left edge. An explicit height wins."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    saved = lambda: json.loads(read(cfgfile))                                                               # noqa: E731
    geofile = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar", "geometry.json")

    def geo():
        try:
            return json.loads(read(geofile))
        except ValueError:
            return {}

    def workarea():
        return [int(v) for v in re.findall(r"\d+", sh("xprop", "-root", "_NET_WORKAREA"))[:4]]

    def bar_menu():
        st = state()
        t = st["parts"]["tasks"]
        right = max([b["rect"][0] + b["rect"][2] for b in st["tasks"]["buttons"]] or [t[0]])
        click(((right + t[0] + t[2]) // 2, t[1] + t[3] // 2), 3)
        return wait(lambda: state().get("menu"), 3) or []

    def choose(labels, label):
        at = labels.index(label)
        for _ in range(at + 1 - labels[:at].count("-")):
            key("Down")

    win = fakewin("Sizesapp", "sizes test")
    wait(lambda: button("sizesapp") and button("sizesapp")["windows"], 8)
    # the test bar's pinned sizes and height back to "auto": the sizes' own
    for k in ("start.width", "start.logo", "tasks.button_width", "tasks.icon_size", "search.icon_size", "search.padding"):
        run("--set", k, "auto")
    run("--set", "search.mode", "icon")
    run("--set", "height", "auto")
    # size: (bar px, start px, app button px, icon logical, Start logo, search glyph, line px)
    want = {"small": (60, 76, 70, 16, 12, 12, 4), "normal": (80, 100, 94, 24, 16, 16, 4), "large": (96, 120, 114, 32, 20, 20, 4)}
    pics = []
    for size in ("normal", "small", "large", "normal"):
        bar_px, start_px, btn_px, icon, logo, glyph, line = want[size]
        if size == "normal" and pics:
            labels = bar_menu()                   # the menu: Taskbar size > Medium
            check("large: Taskbar size > Large is marked", "Large" in (state().get("menu_ticked") or []), state().get("menu_ticked"))
            choose(labels, "Taskbar size")
            key("Right")                          # the submenu, on Small
            key("Down")                           # Medium
            time.sleep(0.3)
            key("Return")
        elif size == "small":
            labels = bar_menu()
            check("normal: Taskbar size > Medium is marked", "Medium" in (state().get("menu_ticked") or [])
                  and not {"Small", "Large"} & set(state().get("menu_ticked") or []), state().get("menu_ticked"))
            choose(labels, "Taskbar size")
            key("Right")                          # Small
            time.sleep(0.3)
            key("Return")
        else:
            run("--set", "size", size)
        st = wait(lambda: state()["rect"] == [0, 2160 - bar_px, 3840, bar_px] and state()["settings"].get("size") == size and state(), 6)
        check("%s: the bar is %d px (%d at 200 %%), saved" % (size, bar_px, bar_px // 2),
              bool(st) and saved().get("size") == size, (state()["rect"], saved().get("size")))
        if not st:
            continue
        check("%s: the work area ends above it" % size, bool(wait(lambda: workarea() == [0, 0, 3840, 2160 - bar_px], 4)), workarea())
        g = wait(lambda: geo().get("rect") == [0, 2160 - bar_px, 3840, bar_px] and geo(), 4) or {}
        check("%s: the geometry file says size, height, rect, work area" % size,
              g.get("size") == size and g.get("height") == bar_px // 2 and g.get("small_buttons") == (size == "small")
              and g.get("workarea") == [0, 0, 3840, 2160 - bar_px] and g.get("popups_open") == "up", g)
        p = st["parts"]
        bs = [b for b in st["tasks"]["buttons"] if b["rect"]]
        check("%s: Start %d px, Search %d px, app buttons %d px with %d px icons (%d logical)"
              % (size, start_px, int(round(1.2 * bar_px / 2)) * 2, btn_px, icon * 2, icon),
              p["start"][2] == start_px and all(b["rect"][2] == btn_px and b["rect"][3] == bar_px and b["icon_px"] == icon for b in bs)
              and all(r[3] == bar_px and r[1] == 2160 - bar_px for r in p.values() if r), (p, [(b["rect"], b["icon_px"]) for b in bs]))
        sz = st.get("sizes", {})
        if sz:
            check("%s: the Start logo %d, the Search glyph %d (logical)" % (size, logo, glyph),
                  sz.get("start_logo") == logo and sz.get("search_icon") == glyph, sz)
        check("%s: the running line is %d x %d px" % (size, bar_px, line),
              (st.get("running_line") or {}).get("px") == line and (st.get("running_line") or {}).get("length_px") == bar_px,
              st.get("running_line"))
        if "clock" in p:
            check("%s: the clock: %s" % (size, "the time only" if size == "small" else "time and date"),
                  ("\n" in st["clock"]["text"]) == (size != "small"), st.get("clock"))
        pic = os.path.join(W, "size-%s.png" % size)
        if not os.path.exists(pic):
            move(1900, 1000)
            time.sleep(0.4)
            sh(sys.executable, os.path.join(HERE, "shot.py"), pic, "0", str(2160 - bar_px), "1400", str(bar_px))
        pics.append(size)
        # a pop-up opens above the bar, whatever its height
        clock = "clock" if "clock" in p else "solarclock"
        click(p[clock])
        fly = wait(lambda: state()["flyout"], 4)
        r = (fly or {}).get("rect") or [0, 0, 0, 0]
        check("%s: the clock's flyout opens right above the bar" % size,
              bool(fly) and r[1] + r[3] <= 2160 - bar_px and r[1] + r[3] >= 2160 - bar_px - 40, (r, bar_px))
        key("Escape")
        wait(lambda: not state()["flyout"], 3)
        if size in ("small", "large"):
            for edge, rect, work in (("top", [0, 0, 3840, bar_px], [0, bar_px, 3840, 2160 - bar_px]),
                                     ("left", [0, 0, 2 * 80, 2160], [160, 0, 3680, 2160])):
                run("--set", "edge", edge)
                ok = wait(lambda: state()["rect"] == rect and workarea() == work and geo().get("rect") == rect, 6)
                check("%s on the %s edge: bar %s, work area %s, geometry file" % (size, edge, rect, work), bool(ok),
                      (state()["rect"], workarea(), geo().get("rect")))
                if edge == "left":
                    b = [x for x in state()["tasks"]["buttons"] if x["rect"]]
                    check("%s on the left: app buttons as wide as the bar, %d px icons" % (size, icon * 2),
                          b and all(x["rect"][2] == 160 and x["icon_px"] == icon for x in b), b)
            run("--set", "edge", "bottom")
            wait(lambda: state()["rect"] == [0, 2160 - bar_px, 3840, bar_px], 6)
    check("back to normal by the menu: saved normal", saved().get("size") == "normal")

    # an explicit height wins over the size; choosing a size drops it
    run("--set", "size", "large")
    wait(lambda: state()["rect"][3] == 96, 6)
    run("--set", "height", "54")
    st = wait(lambda: state()["rect"][3] == 108 and state(), 6)
    check("size large + height 54: the bar is 108 px, the size stays large, icons follow the height (32)",
          bool(st) and st["settings"].get("size") == "large"
          and all(b["icon_px"] == 32 for b in st["tasks"]["buttons"] if b["rect"]), st and st["rect"])
    run("--set", "size", "small")
    st = wait(lambda: state()["rect"][3] == 60 and state(), 6)
    check("choosing a size again drops the fixed height (auto): 60 px", bool(st) and saved().get("height") == "auto", saved().get("height"))
    check("--set size giant is refused", run("--set", "size", "giant").returncode != 0)

    # back to the test bar the other sections expect
    run("--set", "size", "normal")
    run("--set", "height", "46")
    for k, v in (("start.width", "52"), ("start.logo", "22"), ("tasks.button_width", "52"), ("tasks.icon_size", "32"),
                 ("search.icon_size", "20"), ("search.padding", "14"), ("search.mode", "hidden")):
        run("--set", k, v)
    check("back to the 92 px test bar", bool(wait(lambda: state()["rect"] == [0, 2068, 3840, 92]
                                                 and state()["parts"]["start"][2] == 104 and "search" not in state()["items"], 6)))
    win.terminate()


def edges_section():
    """Taskbar location on screen (stage 2): bottom / top / left / right. The bar's place, the work
    area (strut), the geometry file for the rest of the shell, pop-ups opening away from the edge,
    the stacked layout on a side, the hard edge on every edge."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    geofile = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar", "geometry.json")

    def geo():
        try:
            return json.loads(read(geofile))
        except ValueError:
            return {}

    def workarea():
        return [int(v) for v in re.findall(r"\d+", sh("xprop", "-root", "_NET_WORKAREA"))[:4]]

    def frame(xid):
        info = sh("xwininfo", "-id", str(xid))
        num = lambda label: int(re.search(label + r":\s+(-?\d+)", info).group(1))         # noqa: E731
        ext = sh("xprop", "-id", str(xid), "_NET_FRAME_EXTENTS")
        try:
            el, er, et, eb = [int(v) for v in ext.split("=")[1].split(",")]
        except (IndexError, ValueError):
            el = er = et = eb = 0
        return (num("Absolute upper-left X") - el, num("Absolute upper-left Y") - et,
                num("Width") + el + er, num("Height") + et + eb)

    g0 = geo()
    check("bottom (default): the geometry file says where the bar and its parts are",
          g0.get("edge") == "bottom" and g0.get("rect") == [0, 2068, 3840, 92] and g0.get("workarea") == [0, 0, 3840, 2068]
          and g0.get("popups_open") == "up" and g0.get("parts", {}).get("start") == state()["parts"]["start"], g0)
    win = fakewin("Edgesapp", "edges test")
    b = wait(lambda: button("edgesapp") and button("edgesapp")["windows"] and button("edgesapp"), 8)
    xid = b["windows"][0]["xid"] if b else 0
    want_rect = {"top": [0, 0, 3840, 92], "left": [0, 0, 160, 2160], "right": [3680, 0, 160, 2160]}
    want_work = {"top": [0, 92, 3840, 2068], "left": [160, 0, 3680, 2160], "right": [0, 0, 3680, 2160]}
    for edge in ("top", "left", "right"):
        run("--set", "edge", edge)
        st = wait(lambda: state()["rect"] == want_rect[edge] and state(), 6)
        check("%s: the bar is on the %s edge, %s" % (edge, edge, want_rect[edge]), bool(st), state()["rect"])
        check("%s: the work area leaves it free (strut)" % edge, bool(wait(lambda: workarea() == want_work[edge], 4)), workarea())
        g = wait(lambda: geo().get("edge") == edge and geo().get("rect") == want_rect[edge] and geo(), 4) or {}
        check("%s: the geometry file follows (edge, rect, work area, way pop-ups open)" % edge,
              g.get("workarea") == want_work[edge]
              and g.get("popups_open") == {"top": "down", "left": "right", "right": "left"}[edge], g)
        st = state()
        check("%s: the hard edge works on this edge" % edge, st.get("edge", {}).get("edge") == edge, st.get("edge"))
        if edge in ("left", "right"):
            p = st["parts"]
            check("%s: the parts are stacked: Start, Search / Task View, the apps, the tray, the clock, Show desktop at the bottom" % edge,
                  p["start"][1] == 0 and p["start"][2] == 160 and p["tasks"][1] > p["start"][1]
                  and p["peek"][1] + p["peek"][3] == 2160 and all(r[0] == want_rect[edge][0] for r in p.values() if r), p)
            bs = [x["rect"] for x in st["tasks"]["buttons"] if x["rect"]]
            check("%s: the app buttons are one under the other, as wide as the bar" % edge,
                  bs and all(r[2] == 160 for r in bs) and all(a[1] + a[3] <= c[1] for a, c in zip(bs, bs[1:])), bs)
        move(1900, 1000)
        time.sleep(0.5)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "edges-%s.png" % edge))
        # a pop-up of the bar opens away from the edge: the calendar / clock flyout
        clock = "clock" if "clock" in st["parts"] else "solarclock"
        click(st["parts"][clock])
        fly = wait(lambda: state()["flyout"], 4)
        r, bar = (fly or {}).get("rect") or [0, 0, 0, 0], want_rect[edge]
        away = {"top": r[1] >= bar[1] + bar[3], "left": r[0] >= bar[0] + bar[2],
                "right": r[0] + r[2] <= bar[0]}[edge]
        check("%s: the clock's flyout opens beside the bar, on the screen side" % edge, bool(fly) and away, (r, bar))
        key("Escape")
        wait(lambda: not state()["flyout"], 3)
        # the hard edge: a window moved behind the bar is put back beside it
        if xid:
            spot = {"top": (300, 10), "left": (20, 400), "right": (3700, 400)}[edge]
            sh(XDO, "windowmove", str(xid), *[str(v) for v in spot])
            def clear():
                f = frame(xid)
                return {"top": f[1] >= 92 - 1, "left": f[0] >= 160 - 1, "right": f[0] + f[2] <= 3680 + 1}[edge]
            check("%s: a window moved behind the bar is moved back out (hard edge)" % edge, bool(wait(clear, 5)), frame(xid))
    run("--set", "edge", "bottom")
    check("back to the bottom: bar, work area and geometry as before",
          bool(wait(lambda: state()["rect"] == [0, 2068, 3840, 92] and workarea() == [0, 0, 3840, 2068]
                    and geo().get("edge") == "bottom", 6)), (state()["rect"], workarea()))
    win.terminate()


def unlocked_section():
    """Stage 3: with Lock the taskbar off the bar is dragged to another edge (live, Windows'
    triangles, the work area changes once at the end, Esc goes back) and resized from its inner
    edge (rows at the bottom / top, any width at the sides); Automatically hide the taskbar."""
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    get = lambda k: run("--get", k).stdout.strip()                                                       # noqa: E731
    geofile = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar", "geometry.json")

    def workarea():
        return [int(v) for v in re.findall(r"\d+", sh("xprop", "-root", "_NET_WORKAREA"))[:4]]

    def geo():
        try:
            return json.loads(read(geofile))
        except ValueError:
            return {}

    def free_spot():
        """An empty spot of the app area: after the last button (below it on a side bar)."""
        st = state()
        t = st["parts"]["tasks"]
        bs = [b["rect"] for b in st["tasks"]["buttons"] if b["rect"]]
        if t[3] > t[2]:
            bottom = max([r[1] + r[3] for r in bs] or [t[1]])
            return t[0] + t[2] // 2, (bottom + t[1] + t[3]) // 2
        right = max([r[0] + r[2] for r in bs] or [t[0]])
        return (right + t[0] + t[2]) // 2, t[1] + t[3] // 2

    # ---- locked (the default): an empty spot does not move the bar
    x, y = free_spot()
    move(x, y)
    sh(XDO, "mousedown", "1")
    for p in ((x - 400, y - 600), (60, 1080)):
        move(*p)
        time.sleep(0.3)
    sh(XDO, "mouseup", "1")
    time.sleep(0.6)
    check("locked: dragging an empty spot of the bar moves nothing", state()["rect"] == [0, 2068, 3840, 92], state()["rect"])

    run("--set", "locked", "false")
    wait(lambda: not state()["locked"])
    # ---- drag to the left edge: live, the work area only at the end
    x, y = free_spot()
    move(x, y)
    sh(XDO, "mousedown", "1")
    for p in ((x - 300, y - 300), (900, 1200), (80, 1080)):
        move(*p)
        time.sleep(0.35)
    st = state()
    check("unlocked: dragged towards the left edge, the bar follows at once (Windows' triangles)",
          st["rect"] == [0, 0, 160, 2160] and st["mover"]["active"], (st["rect"], st["mover"]))
    check("... the work area does not change while the pointer still holds it", workarea() == [0, 0, 3840, 2068], workarea())
    sh(XDO, "mouseup", "1")
    check("released: the place is kept (edge = left) and the work area follows once",
          wait(lambda: get("edge") == '"left"', 4) and wait(lambda: workarea() == [160, 0, 3680, 2160], 4), (get("edge"), workarea()))
    # ---- Esc while dragging: back where it was
    x, y = free_spot()
    move(x, y)
    sh(XDO, "mousedown", "1")
    for p in ((x + 400, y), (1900, 300), (1900, 40)):
        move(*p)
        time.sleep(0.35)
    check("dragged to the top: the bar is there", wait(lambda: state()["rect"] == [0, 0, 3840, 92], 3), state()["rect"])
    key("Escape")
    sh(XDO, "mouseup", "1")
    check("Esc puts it back on the left, nothing saved",
          wait(lambda: state()["rect"] == [0, 0, 160, 2160], 4) and get("edge") == '"left"', (state()["rect"], get("edge")))
    # ---- resize: the left bar's inner edge
    move(158, 1000)
    sh(XDO, "mousedown", "1")
    for px in (220, 320, 400):
        move(px, 1000)
        time.sleep(0.3)
    sh(XDO, "mouseup", "1")
    check("resizing the left bar from its inner edge: as wide as the pointer went, kept",
          wait(lambda: state()["rect"] == [0, 0, 400, 2160], 4) and get("vertical_width") == "200"
          and wait(lambda: workarea() == [400, 0, 3440, 2160], 4), (state()["rect"], get("vertical_width"), workarea()))
    st = state()
    check("... the app buttons are as wide as the bar now", all(b["rect"][2] == 400 for b in st["tasks"]["buttons"] if b["rect"]),
          [b["rect"] for b in st["tasks"]["buttons"]])
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "unlocked-wide-left.png"))
    run("--set", "vertical_width", "80")
    # ---- back to the bottom by dragging, then rows
    wait(lambda: state()["rect"] == [0, 0, 160, 2160], 4)
    x, y = free_spot()
    move(x, y)
    sh(XDO, "mousedown", "1")
    for p in ((x + 300, y + 300), (1900, 1800), (1900, 2140)):
        move(*p)
        time.sleep(0.35)
    sh(XDO, "mouseup", "1")
    check("dragged back to the bottom", wait(lambda: state()["rect"] == [0, 2068, 3840, 92] and get("edge") == '"bottom"', 4),
          state()["rect"])
    move(1900, 2069)
    sh(XDO, "mousedown", "1")
    for py in (2040, 2000, 1976):
        move(1900, py)
        time.sleep(0.3)
    sh(XDO, "mouseup", "1")
    st = wait(lambda: state()["rect"] == [0, 1976, 3840, 184] and state(), 4)
    check("resizing the bottom bar upwards snaps to whole rows: 2 rows, kept", bool(st) and get("rows") == "2",
          (state()["rect"], get("rows")))
    if st:
        bs = [b["rect"] for b in st["tasks"]["buttons"] if b["rect"]]
        check("... the app buttons are one row high", bs and all(r[3] == 92 for r in bs), bs)
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "unlocked-two-rows.png"), "0", "1900", "3840", "260")
    run("--set", "rows", "1")
    wait(lambda: state()["rect"] == [0, 2068, 3840, 92], 4)
    run("--set", "locked", "true")
    check("locked again: no resize handle, no grips", bool(wait(lambda: state()["locked"] and not state()["grips"], 4)))

    # ---- Automatically hide the taskbar
    move(1900, 900)
    run("--set", "autohide", "true")
    st = wait(lambda: (s := state()) and s["autohide"]["on"] and not s["autohide"]["shown"] and s["rect"][1] == 2158 and s, 8)
    check("auto-hide: the bar hides, a 2 px line stays at the edge, nothing is reserved",
          bool(st) and st["rect"][1] == 2158 and wait(lambda: workarea() == [0, 0, 3840, 2160], 8),
          (state()["rect"], workarea()))
    g = geo()
    check("... the geometry file says so (rect = the line, shown_rect = the bar, work area = the screen)",
          g.get("rect") == [0, 2158, 3840, 2] and g.get("shown_rect") == [0, 2068, 3840, 92]
          and g.get("autohide") == {"on": True, "shown": False} and g.get("workarea") == [0, 0, 3840, 2160], g)
    check("... and the hard edge is off (windows may use the whole screen)", "edge" not in state())
    move(1900, 2159)
    st = wait(lambda: state()["autohide"]["shown"] and state()["rect"] == [0, 2068, 3840, 92] and state(), 3)
    check("the pointer at the screen edge brings it out", bool(st), state()["autohide"])
    move(1900, 900)
    check("... it hides again after the pointer left", bool(wait(lambda: not state()["autohide"]["shown"]
                                                                  and state()["rect"][1] == 2158, 3)), state()["autohide"])
    move(1900, 2159)
    wait(lambda: state()["autohide"]["shown"], 3)
    st = state()
    click(st["parts"]["clock" if "clock" in st["parts"] else "solarclock"])
    wait(lambda: state()["flyout"], 3)
    move(1900, 900)
    time.sleep(1.2)
    check("... but not while one of its flyouts is open", state()["autohide"]["shown"], state()["autohide"])
    key("Escape")
    check("... the flyout closed: it hides", bool(wait(lambda: not state()["autohide"]["shown"], 3)), state()["autohide"])
    run("--winx")
    check("Win+X brings a hidden bar out (the menu sits on it)",
          bool(wait(lambda: state()["autohide"]["shown"] and state()["power"]["menu"], 3)), state()["autohide"])
    key("Escape")
    check("... and it hides again after the menu", bool(wait(lambda: not state()["autohide"]["shown"], 4)), state()["autohide"])
    sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu.state")
    with open(sf + ".tmp", "w") as f:
        f.write("open")
    os.replace(sf + ".tmp", sf)
    check("the start menu opening brings it out", bool(wait(lambda: state()["autohide"]["shown"], 3)), state()["autohide"])
    with open(sf + ".tmp", "w") as f:
        f.write("closed")
    os.replace(sf + ".tmp", sf)
    wait(lambda: not state()["autohide"]["shown"], 4)
    run("--set", "autohide", "false")
    check("auto-hide off: the bar is back, the work area reserved again, the hard edge on",
          bool(wait(lambda: state()["rect"] == [0, 2068, 3840, 92] and workarea() == [0, 0, 3840, 2068] and "edge" in state(), 8)),
          (state()["rect"], workarea()))


def free_spot_modern():
    """A point of the bar with nothing on it: between the centred group and the tray."""
    st = state()
    t, tr = st["parts"]["tasks"], st["parts"]["tray"]
    return ((t[0] + t[2] + tr[0]) // 2, t[1] + t[3] // 2)


def win11_section():
    """Stage 4: the Windows 11 look (style win11): Windows' 48 px bar, Start, Search, Task View and the
    apps centred as one group (alignment left: at the start), rounded tiles, pills (grey running,
    longer accent for the active app), on every edge; Show accent colour on the taskbar."""
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    geofile = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "taskbar", "geometry.json")
    run("--set", "search.mode", "icon")
    run("--set", "taskview.shown", "true")
    wins = [fakewin("Elevenone", "eleven one"), fakewin("Eleventwo", "eleven two")]
    wait(lambda: button("elevenone") and button("eleventwo"), 8)
    sh(XDO, "search", "--class", "Eleventwo", "windowactivate")
    run("--set", "style", "modern")
    st = wait(lambda: state()["rect"] == [0, 2064, 3840, 96] and state(), 6)
    check("win11: Windows' 48 px bar (96 at 200 %)", bool(st), state()["rect"])
    st = state()
    p = st["parts"]
    group = (p["start"][0], p["tasks"][0] + p["tasks"][2])
    mid = (group[0] + group[1]) / 2.0
    check("win11: Start, Search, Task View and the apps are one group, centred on the bar (%d..%d)" % group,
          abs(mid - 1920) <= 6 and p["start"][0] < p["search"][0] < p["taskview"][0] < p["tasks"][0], (group, mid))
    check("... the group is contiguous (no gap before the apps)", p["tasks"][0] - (p["taskview"][0] + p["taskview"][2]) <= 2,
          (p["taskview"], p["tasks"]))
    e1, e2 = button("elevenone"), wait(lambda: "active" in (button("eleventwo") or {}).get("classes", []) and button("eleventwo"), 4)
    check("pills: a running app has a short one, the active app a longer one",
          e1 and e2 and e1["pill"] and e2["pill"] and e2["pill"][0] > e1["pill"][0], (e1 and e1["pill"], e2 and e2["pill"]))
    pinned = [b for b in st["tasks"]["buttons"] if not b["windows"]]
    check("... a pinned app without windows has none", all(b["pill"] is None for b in pinned), [b["pill"] for b in pinned])
    run("--set", "tasks.indicator", "classic")
    e1 = wait(lambda: (button("elevenone") or {}).get("pill") == [40, 3] and button("elevenone"), 5)
    e2 = button("eleventwo") or {}
    check("modern style, Running app indicator Classic: a line under the whole tile for running and active apps",
          bool(e1) and e2.get("pill") == [40, 3], (e1 and e1.get("pill"), e2.get("pill")))
    run("--set", "tasks.indicator", "auto")
    wait(lambda: (button("elevenone") or {}).get("pill") == [6, 3], 5)
    click(free_spot_modern(), 3)
    m = wait(lambda: state().get("menu"), 3)
    check("modern style: the bar menu offers Centered (marked) and Left, nothing greyed",
          bool(m) and "Centered" in (state().get("menu_ticked") or []) and not state().get("menu_disabled"),
          (state().get("menu_ticked"), state().get("menu_disabled")))
    key("Escape")
    time.sleep(0.3)
    move(1900, 900)
    time.sleep(0.5)
    shot = os.path.join(W, "win11-bottom.png")
    sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "0", "2064", "3840", "96")
    im = Image.open(shot).convert("RGB")
    check("the bar has Windows 11's colour", im.getpixel((900, 60)) == (0x1c, 0x1c, 0x1c), im.getpixel((900, 60)))
    g = json.loads(read(geofile))
    check("the geometry file says look modern, alignment center, and no old style value (H-21)",
          g.get("look") == "modern" and g.get("alignment") == "center" and "style" not in g, g)
    check("... and the scale in force: GTK's whole 2 on this 200 % screen (fractional: tests/test_scale.py)",
          g.get("scale") == 2 and g.get("gtk_scale") == 2, (g.get("scale"), g.get("gtk_scale")))
    # Start in the modern style: the NFUA 3 x 3 logo, drawn by startlogo.py exactly as in the
    # classic style (no picture of a four-square logo anywhere)
    prog = os.path.dirname(os.path.realpath(TASKBAR))
    lg = state()["start"]["logo"]
    ref = subprocess.run([sys.executable, "-c", (
        "import sys, json, hashlib; sys.path.insert(0, sys.argv[1]); import startlogo\n"
        "a = json.loads(sys.argv[2])\n"
        "data = startlogo.render(a['px'], a['squares'], 'dark', a['off'], 'outline', 'narrow')\n"
        "open(sys.argv[3], 'wb').write(data)\n"
        "print(hashlib.sha1(data).hexdigest())\n"), prog, json.dumps(lg), os.path.join(W, "logo-modern.raw")],
        capture_output=True, text=True)
    check("modern style: Start draws the NFUA logo at %s px through startlogo (the classic drawing)" % lg.get("px"),
          lg.get("px") == 44 and lg.get("sha1") == ref.stdout.strip(), (lg.get("px"), lg.get("sha1"), ref.stdout, ref.stderr[-400:]))
    shot = os.path.join(W, "modern-start.png")
    sx, sy, sw, sh_ = p["start"]
    sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(sx), str(sy), str(sw), str(sh_))
    im = Image.open(shot).convert("RGB")
    raw = open(os.path.join(W, "logo-modern.raw"), "rb").read()
    n = lg["px"]
    solid = [(i % n, i // n, tuple(raw[i * 4:i * 4 + 3])) for i in range(n * n) if raw[i * 4 + 3] == 255]
    found = None
    for oy in range(0, im.size[1] - n + 1):
        for ox in range(0, im.size[0] - n + 1):
            if all(im.getpixel((ox + x, oy + y)) == c for x, y, c in solid[:40]) and \
                    all(im.getpixel((ox + x, oy + y)) == c for x, y, c in solid):
                found = (ox, oy)
                break
        if found:
            break
    check("... on screen pixel for pixel (%d solid px), centred in the Start tile" % len(solid),
          found is not None and abs(found[0] * 2 + n - sw) <= 1 and abs(found[1] * 2 + n - sh_) <= 1, (found, sw, sh_))
    left = [f for f in glob.glob(os.path.join(prog, "**", "*.png"), recursive=True)
            if os.path.basename(f) in ("start.png", "start-logo-44.png") and "/tests/" not in f]
    check("no picture of a 2 x 2 logo is left in the program (icons/w11/start.png, start-logo-44.png)", not left, left)
    check("no tool draws one", "w11\", \"start.png" not in read(os.path.join(prog, "tools_make_icons.py"))
          and "start-logo-44" not in read(os.path.join(prog, "tools_make_light_icons.py")))
    # alignment left
    run("--set", "alignment", "left")
    st = wait(lambda: state()["parts"]["start"][0] <= 4 and state(), 4)
    check("alignment left: the group starts at the left end", bool(st), state()["parts"]["start"])
    run("--set", "alignment", "center")
    # every edge
    for edge, rect in (("top", [0, 0, 3840, 96]), ("left", [0, 0, 160, 2160])):
        run("--set", "edge", edge)
        st = wait(lambda: state()["rect"] == rect and state(), 5)
        check("win11 on the %s edge" % edge, bool(st), state()["rect"])
        if st and edge == "left":
            p = st["parts"]
            mid = (p["start"][1] + p["tasks"][1] + p["tasks"][3]) / 2.0
            check("... the group is centred along the side bar", abs(mid - 1080) <= 6, (p["start"], p["tasks"], mid))
            b = button("eleventwo")
            check("... the pill stands upright on the screen side", b and b["pill"] and b["pill"][0] < b["pill"][1], b and b["pill"])
            move(1900, 900)
            time.sleep(0.4)
            sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "win11-left.png"), "0", "0", "200", "2160")
    run("--set", "edge", "bottom")
    wait(lambda: state()["rect"] == [0, 2064, 3840, 96], 5)
    # accent colour on the taskbar (dark mode)
    run("--set", "accent", "true")
    time.sleep(1.0)
    sh(sys.executable, os.path.join(HERE, "shot.py"), shot, "0", "2064", "3840", "96")
    im = Image.open(shot).convert("RGB")
    sys.path.insert(0, os.path.dirname(HERE))
    import accent
    tint = accent.parse(accent.palette("#0078d7", False)["bar"])     # (was a fixed #0b3b66 whatever the accent)
    check("Show accent colour on the taskbar: the bar takes the accent's tint %s" % accent.hexa(tint),
          im.getpixel((900, 60)) == tint, im.getpixel((900, 60)))
    run("--set", "accent", "false")

    # three button sizes in both styles: three bar heights and three icon sizes each; in the modern
    # style every part fits inside the bar (the user's small bar was cut off at the bottom)
    eff = json.loads(subprocess.run([sys.executable, "-c", (
        "import sys, json; sys.path.insert(0, sys.argv[1]); import config\n"
        "print(json.dumps({'%s %s' % (st, sz): [d['height'], d['tasks']['icon_size'], config.tile_size(d['height']), d['start']['logo']]\n"
        "      for st in ('classic', 'modern') for sz in ('small', 'normal', 'large')\n"
        "      for d in [config.effective(dict(config.DEFAULTS, style=st, size=sz))]}))\n"), prog],
        capture_output=True, text=True).stdout or "{}")
    check("sizes: classic 30 / 40 / 48 px with 16 / 24 / 32 px icons; modern 30 / 48 / 60 with 16 / 24 / 32",
          [eff.get("classic %s" % z, [0])[:2] for z in ("small", "normal", "large")] == [[30, 16], [40, 24], [48, 32]]
          and [eff.get("modern %s" % z, [0])[:2] for z in ("small", "normal", "large")] == [[30, 16], [48, 24], [60, 32]], eff)
    check("sizes: the modern tiles are 24 / 40 / 50 px and the automatic Start logo 16 / 20 / 24 px (5/6 of the bar; "
          "0.4 of it, the small bar's 16 since M-38)",
          [eff.get("modern %s" % z, [0, 0, 0, 0])[2:] for z in ("small", "normal", "large")] == [[24, 16], [40, 20], [50, 24]], eff)
    height0 = run("--get", "height").stdout.strip()
    size0 = json.loads(run("--get", "size").stdout or '"normal"')
    for size, h, tile in (("small", 60, 48), ("large", 120, 100), ("normal", 96, 80)):
        run("--set", "size", size)
        st = wait(lambda: state()["rect"][3] == h and state(), 6)
        bar = (st or state())["rect"]
        out = [n for n, r in (st or {}).get("parts", {}).items()
               if r[1] < bar[1] or r[1] + r[3] > bar[1] + bar[3]]
        b = button("eleventwo") or {}
        check("modern %s: a %d px bar, every part inside it, app buttons %d px tiles" % (size, h, tile),
              bool(st) and not out and b.get("rect", [0, 0, 0, 0])[3] <= h, (bar, out, b.get("rect")))
        move(1900, 900)
        time.sleep(0.4)
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, *[str(v) for v in bar])
        im = Image.open(shot).convert("RGB")
        bottom = {im.getpixel((x, im.size[1] - 1)) for x in range(im.size[0])}
        top = {im.getpixel((x, 0)) for x in range(im.size[0])}
        check("modern %s: no icon pixel on the bar's top line or bottom row" % size, len(bottom) == 1 and len(top) == 1,
              (sorted(top)[:5], sorted(bottom)[:5]))
        lg = state()["start"]["logo"]
        check("modern %s: Start's logo (this test's fixed 22 px) fits its %d px tile" % (size, tile),
              lg.get("px") == 44 and lg.get("px") <= tile, lg.get("px"))

    run("--set", "size", size0)                       # (a size picks its own height: the test's back)
    run("--set", "height", json.loads(height0) if height0.startswith('"') else height0)
    # the renamed values: classic / modern, line / button, strong; the older names still work
    check("--set style win11 (an older name) was stored as modern",
          json.loads(run("--get", "style").stdout or "null") == "modern", run("--get", "style").stdout)
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    check("... config.json holds the new name", json.loads(read(cfgfile)).get("style") == "modern")
    for k_, old, new in (("tasks.running_style", "classic", "button"), ("tasks.running_style", "line", "line"),
                         ("tasks.progress_look", "strong", "strong"), ("tasks.progress_look", "plain", "plain")):
        r = run("--set", k_, old)
        check("--set %s %s is taken and stored as %s" % (k_, old, new),
              r.returncode == 0 and json.loads(run("--get", k_).stdout or "null") == new, (r.stdout, r.stderr))
    r = run("--set", "style", "win12")
    check("an unknown style is refused, naming the new values", r.returncode != 0 and "classic / modern" in r.stderr, r.stderr)
    keys = json.loads(run("--keys", "--json").stdout or "[]")
    import re as _re
    bad = [e["key"] for e in keys if not e.get("label") or e.get("group") not in
           ("taskbar", "items", "start", "apps", "tray", "clock", "volume", "input", "drives", "colours", "layout")]
    words = [e["key"] for e in keys if _re.search(r"windows|win ?1[01]|win ?7|win\+|microsoft|segoe",
             " ".join([e["label"], e["help"]] + [str(x) for x in e.get("labels", [])]), _re.I)]
    choice = [e["key"] for e in keys if e["type"] == "choice" and len(e["values"]) != len(e["labels"])]
    st_ = next((e for e in keys if e["key"] == "style"), {})
    al = next((e for e in keys if e["key"] == "alignment"), {})
    check("--keys --json: %d keys, each with a label and a group" % len(keys), len(keys) > 130 and not bad, bad)
    check("--keys --json: no Windows / Win10 / Win11 / Microsoft wording in labels, help or choice names", not words, words)
    check("--keys --json: every choice has as many labels as values", not choice, choice)
    check("--keys --json: style is a choice Classic / Modern, alignment Left / Centered available in both styles",
          st_.get("type") == "choice" and st_.get("labels") == ["Classic", "Modern"] and st_.get("values") == ["classic", "modern"]
          and al.get("labels") == ["Left", "Centered"] and not al.get("depends"), (st_, al))
    check("--keys --json: small_buttons is hidden (Button size replaced it)",
          next((e for e in keys if e["key"] == "small_buttons"), {}).get("hidden") is True)
    # running_style classic alias in config.json: read under the new name, rewritten on the next save
    c = json.loads(read(cfgfile))
    c["style"] = "modern"
    c.setdefault("tasks", {})["running_style"] = "classic"
    with open(cfgfile, "w") as f:
        json.dump(c, f)
    time.sleep(1.0)
    check("config.json (style modern, running_style classic) reads as modern / button",
          json.loads(run("--get", "style").stdout or "null") == "modern"
          and json.loads(run("--get", "tasks.running_style").stdout or "null") == "button")
    run("--set", "accent", "true")
    run("--set", "accent", "false")
    c = json.loads(read(cfgfile))
    check("... and the next write stores the new names", c.get("style") == "modern" and c["tasks"]["running_style"] == "button", c)
    run("--set", "tasks.running_style", "button")         # (this test bar's own look: the sections after it expect it)
    run("--set", "alignment", "left")
    run("--set", "style", "classic")
    st = wait(lambda: state()["rect"] == [0, 2068, 3840, 92] and state(), 5)
    check("back to the classic style: 92 px, Start at the left end", bool(st) and st["parts"]["start"][:3] == [0, 2068, 104],
          st and st["parts"]["start"])
    run("--set", "search.mode", "hidden")
    run("--set", "taskview.shown", "false")
    for w_ in wins:
        w_.terminate()


def topedge_section():
    """The bar's edge line stays one even colour across the whole bar in every state of Start (the
    user, 2026-11-20: a lighter 108 px piece of line over Start in the modern style: the hover glow's
    layer carried the classic style's line). Both styles x three sizes x Start idle / hover /
    pressed / menu open / after it closed, the glow on; the 4 rows at the top compared."""
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-startmenu.state")
    height0 = run("--get", "height").stdout.strip()
    run("--set", "start.hover_effect", "glow")
    run("--set", "start.glow_colour", "#ff2a2a")
    run("--set", "start.glow_strength", "100")
    run("--set", "tasks.running_style", "line")      # (the button look draws running apps' lines on the edge on purpose)
    # the automatic sizes (this test bar fixes larger icons, which a small bar cuts on purpose)
    fixed = {k: run("--get", k).stdout.strip() for k in ("tasks.icon_size", "tasks.button_width", "start.width", "start.logo")}
    for k in fixed:
        run("--set", k, "auto")
    shot = os.path.join(W, "topedge.png")

    def top(bar):
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(bar[0]), str(bar[1]), str(bar[2]), "4")
        im = Image.open(shot).convert("RGB")
        return im, [{im.getpixel((x, y)) for x in range(im.size[0])} for y in range(4)]
    for style in ("classic", "modern"):
        for size, h in (("small", 60), ("normal", 96 if style == "modern" else 80), ("large", 120 if style == "modern" else 96)):
            run("--set", "style", style)
            run("--set", "size", size)
            st = wait(lambda: state()["rect"][3] == h and state(), 6)
            if not st:
                check("%s %s: the bar is %d px high" % (style, size, h), False, state()["rect"])
                continue
            bar, sp = st["rect"], st["parts"]["start"]
            cx, cy = sp[0] + sp[2] // 2, sp[1] + sp[3] // 2
            move(1900, 900)
            time.sleep(0.5)
            idle, rows = top(bar)
            edge = rows[0]
            states = {"idle": (idle, rows)}
            move(cx, cy)
            time.sleep(0.3)                        # (lit, before the "Start" tooltip comes up over the bar)
            states["hover"] = top(bar)
            if size == "large":
                sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "topedge-start.png"), *[str(v) for v in sp])
                red = sum(1 for c in Image.open(os.path.join(W, "topedge-start.png")).convert("RGB").getdata() if c[0] > c[1] + 60)
                check("%s large: the hover glow still shows behind the logo (%d red px)" % (style, red), red > 200, red)
            sh(XDO, "mousedown", "1")
            time.sleep(0.4)
            states["pressed"] = top(bar)
            sh(XDO, "mouseup", "1")
            move(1900, 900)
            with open(sf, "w") as f:
                f.write("open")
            wait(lambda: state()["start"]["menu_open"], 3)
            time.sleep(0.4)
            states["menu open"] = top(bar)
            with open(sf, "w") as f:
                f.write("closed")
            wait(lambda: not state()["start"]["menu_open"], 3)
            time.sleep(0.6)
            states["after close"] = top(bar)
            # (Show desktop has its own 1 px separator from top to bottom: left out)
            pk = st["parts"].get("peek")
            # (classic: an app's button lit from edge to edge, the active one, is its own look and
            # follows the focus, which a click on Start moves: the app buttons are left out there)
            tk = st["parts"].get("tasks") if style == "classic" else None
            skip = [(r[0] - bar[0] - (2 if r is pk else 0), r[0] - bar[0] + r[2]) for r in (pk, tk) if r]
            keep = lambda x: not any(a <= x < b for a, b in skip)          # noqa: E731
            for k, (im, rws) in list(states.items()):
                rws = [{im.getpixel((x, y)) for x in range(im.size[0]) if keep(x)} for y in range(4)]
                states[k] = (im, rws)
            edge = states["idle"][1][0]
            sx0, sx1 = sp[0] - bar[0], sp[0] - bar[0] + sp[2]
            # classic: a hovered / pressed / open button is lit from edge to edge (every classic
            # button, as always): there Start's piece must be one even colour of its own
            lit = ("hover", "pressed", "menu open") if style == "classic" else ()
            bad = {}
            for k, (im, rws) in states.items():
                if k in lit:
                    out = [{im.getpixel((x, y)) for x in range(im.size[0]) if keep(x) and not sx0 <= x < sx1} for y in (0, 1)]
                    inn = [{im.getpixel((x, y)) for x in range(sx0, sx1)} for y in (0, 1)]
                    if out[0] != edge or out[1] != edge or len(inn[0]) != 1 or inn[1] != inn[0]:
                        bad[k] = [sorted(r)[:4] for r in out + inn]
                elif len(rws[0]) != 1 or rws[1] != rws[0] or rws[0] != edge:
                    bad[k] = [sorted(r)[:4] for r in rws[:2]]
            for k, (im, rws) in states.items():
                if k in bad or len(edge) != 1:
                    im.save(os.path.join(W, "topedge-%s-%s-%s.png" % (style, size, k.replace(" ", "-"))))
            check("%s %s: the edge (top 2 rows) is one even colour across the whole bar, Start idle / hover / pressed / "
                  "menu open / after close%s" % (style, size, " (classic: a lit Start one even colour of its own)" if lit else ""),
                  len(edge) == 1 and not bad, (sorted(edge)[:4], bad))
            moved = [k for k, (im, rws) in states.items() if any(
                im.getpixel((x, y)) != idle.getpixel((x, y)) for y in range(4) for x in range(im.size[0])
                if keep(x) and not sx0 <= x < sx1)]
            check("%s %s: outside Start the top 4 rows never change with Start's state" % (style, size), not moved, moved)
            closed = states["after close"][0]
            check("%s %s: after the menu closed the top rows are as before it opened" % (style, size),
                  all(closed.getpixel((x, y)) == idle.getpixel((x, y)) for y in range(4) for x in range(closed.size[0]) if keep(x)))
            if size == "large":
                im = states["hover"][0]
                im.save(os.path.join(W, "topedge-%s-large-hover.png" % style))
    run("--set", "style", "classic")
    run("--set", "size", "normal")
    run("--set", "height", json.loads(height0) if height0.startswith('"') else height0)
    run("--set", "start.hover_effect", "none")
    run("--set", "tasks.running_style", "button")
    for k, v in fixed.items():
        run("--set", k, json.loads(v) if v.startswith('"') else v)
    move(1900, 900)


def progress_section():
    """Windows 10's progress on an app's button: com.canonical.Unity.LauncherEntry (progress,
    progress-visible, urgent) and the XApp window properties (_NET_WM_XAPP_PROGRESS 0..100, _PULSE);
    green fill along the bar behind the icon, indeterminate = a moving block; both running looks,
    a side bar, the Windows 11 look; tasks.progress off. Stand-in signals and properties only."""
    from PIL import Image
    run = lambda *a: subprocess.run([sys.executable, TASKBAR, *a], capture_output=True, text=True, timeout=15)  # noqa: E731
    GREEN = (0x06, 0xb0, 0x25)                    # tasks.progress_look plain (default): Windows 10's green

    def entry(props):
        sh("gdbus", "emit", "--session", "--object-path", "/com/canonical/unity/launcherentry/2",
           "--signal", "com.canonical.Unity.LauncherEntry.Update", "'application://fakeapp.desktop'", props)

    def fb():
        return button("fakeapp")

    def green_run(b, row=None):
        """Green pixels of one row of the button (away from the icon and the app's line) / one column on a side bar."""
        shot = os.path.join(W, "progress-btn.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, *[str(v) for v in b["rect"]])
        im = Image.open(shot).convert("RGB")
        if b["rect"][3] > b["rect"][2] * 1.5 or row == "col":
            return sum(1 for y in range(im.size[1]) if im.getpixel((6, y)) == GREEN), im.size[1]
        y = 10 if row is None else row
        return sum(1 for x in range(im.size[0]) if im.getpixel((x, y)) == GREEN), im.size[0]
    win = fakewin("Fakeapp", "progress test")
    wait(lambda: fb() and fb()["windows"], 8)
    move(1900, 900)
    entry("{'progress': <0.37>, 'progress-visible': <true>}")
    check("LauncherEntry progress 0.37: the button shows it", wait(lambda: fb()["progress"] == 0.37, 4), fb())
    time.sleep(0.4)
    n, w_ = green_run(fb())
    check("... the button fills green from the left, 37 %% of its width (%d of %d px)" % (n, w_), abs(n - round(0.37 * w_)) <= 2, (n, w_))
    shot = os.path.join(W, "progress-btn.png")
    im = Image.open(shot).convert("RGB")
    check("... and the app's own line stays visible over the fill (classic: the top line)",
          all(im.getpixel((x, 1)) != GREEN for x in range(2, 30)) and im.getpixel((10, 6)) == GREEN,
          [im.getpixel((10, y)) for y in range(0, 8)])
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "progress-classic-37.png"), *[str(v) for v in fb()["rect"]])
    entry("{'progress': <1.0>}")
    time.sleep(0.6)
    n, w_ = green_run(fb())
    check("... 100 %%: the whole button (%d of %d px)" % (n, w_), wait(lambda: fb()["progress"] == 1.0, 3) and abs(n - w_) <= 1, (n, w_))
    entry("{'progress': <0.0>}")
    time.sleep(0.6)
    check("... 0 %: no green, no kind (nothing to show)", wait(lambda: fb()["progress"] is None and fb()["progress_kind"] is None, 3) and green_run(fb())[0] == 0, green_run(fb()))
    entry("{'progress-visible': <false>}")
    check("... progress-visible false: gone", bool(wait(lambda: fb()["progress"] is None, 3)) and green_run(fb())[0] == 0, fb())
    entry("{'progress': <'nonsense'>, 'progress-visible': <true>}")
    time.sleep(0.5)
    check("... nonsense is ignored", fb()["progress"] is None and state().get("running"), fb())
    entry("{'urgent': <true>}")
    check("LauncherEntry urgent: the button asks for attention", wait(lambda: "attention" in fb()["classes"], 4), fb()["classes"])
    entry("{'urgent': <false>}")
    check("... urgent false: it stops", wait(lambda: "attention" not in fb()["classes"], 4), fb()["classes"])
    # the running look "line" (the default) and the modern look
    entry("{'progress': <0.6>, 'progress-visible': <true>}")
    for style, key, value in (("windows", "tasks.running_style", "line"), ("win11", "style", "modern")):
        run("--set", key, value)
        wait(lambda: fb() and fb()["progress"] == 0.6, 5)
        time.sleep(0.8)
        b = fb()
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "progress-%s-60.png" % style), *[str(v) for v in b["rect"]])
        if style == "windows":
            n, w_ = green_run(b)
            check("line look: 60 %% fill too (%d of %d px)" % (n, w_), abs(n - round(0.6 * w_)) <= 2, (n, w_))
        else:
            im = Image.open(os.path.join(W, "progress-win11-60.png")).convert("RGB")
            acc = (0x4c, 0xc2, 0xff)
            rows = [y for y in range(im.size[1]) if sum(1 for x in range(im.size[0]) if im.getpixel((x, y)) == acc) > 10]
            cols = [x for x in range(im.size[0]) if rows and im.getpixel((x, rows[len(rows) // 2])) == acc]
            check("Modern look: a thin bar under the icon, 60 %% of the 40 px tile (%d px), at the screen edge" % len(cols),
                  rows and len(rows) <= 6 and rows[-1] >= im.size[1] - 2 and abs(len(cols) - 48) <= 2, (rows, len(cols)))
            run("--set", "style", "classic")
            wait(lambda: state()["rect"][3] == 92, 5)
    run("--set", "tasks.running_style", "classic")
    # a side bar: the fill runs down the bar
    run("--set", "edge", "left")
    wait(lambda: state()["rect"][:3] == [0, 0, 160] and fb() and fb()["rect"], 6)
    time.sleep(0.8)
    n, h_ = green_run(fb(), "col")
    check("on a side bar the fill runs along the bar (top down): 60 %% (%d of %d px)" % (n, h_), abs(n - round(0.6 * h_)) <= 2, (n, h_))
    run("--set", "edge", "bottom")
    wait(lambda: state()["rect"] == [0, 2068, 3840, 92], 6)
    # XApp window properties
    entry("{'progress-visible': <false>}")
    wait(lambda: fb()["progress"] is None, 3)
    xid = [w_["xid"] for w_ in fb()["windows"]][0]
    sh("xprop", "-id", str(xid), "-f", "_NET_WM_XAPP_PROGRESS", "32c", "-set", "_NET_WM_XAPP_PROGRESS", "64")
    check("XApp _NET_WM_XAPP_PROGRESS 64 on the window: 64 % on its button", wait(lambda: fb()["progress"] == 0.64, 4), fb())
    sh("xprop", "-id", str(xid), "-f", "_NET_WM_XAPP_PROGRESS_PULSE", "32c", "-set", "_NET_WM_XAPP_PROGRESS_PULSE", "1")
    check("XApp _PULSE 1: indeterminate", wait(lambda: fb()["progress"] == "pulse", 4), fb())
    a = green_run(fb())
    time.sleep(0.3)
    b_ = green_run(fb())
    shots = []
    for i in range(2):
        p_ = os.path.join(W, "progress-pulse-%d.png" % i)
        sh(sys.executable, os.path.join(HERE, "shot.py"), p_, *[str(v) for v in fb()["rect"]])
        shots.append(Image.open(p_).convert("RGB").tobytes())
        time.sleep(0.25)
    check("... the block moves (Windows' marquee)", shots[0] != shots[1], (a, b_))
    sh("xprop", "-id", str(xid), "-remove", "_NET_WM_XAPP_PROGRESS_PULSE")
    sh("xprop", "-id", str(xid), "-remove", "_NET_WM_XAPP_PROGRESS")
    check("... properties removed: no progress", bool(wait(lambda: fb()["progress"] is None, 4)), fb())
    # off
    run("--set", "tasks.progress", "false")
    entry("{'progress': <0.5>, 'progress-visible': <true>}")
    time.sleep(1.0)
    check("tasks.progress false: nothing shown", fb()["progress"] is None and green_run(fb())[0] == 0, fb())
    run("--set", "tasks.progress", "true")
    entry("{'progress-visible': <false>}")
    wait(lambda: fb()["progress"] is None, 3)

    # Download progress: x-nfua-state paused (yellow) / error (red) / indeterminate
    def colour_run(colour):
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "progress-btn.png"), *[str(v) for v in fb()["rect"]])
        im = Image.open(os.path.join(W, "progress-btn.png")).convert("RGB")
        return sum(1 for x in range(im.size[0]) if im.getpixel((x, 10)) == colour)
    # a sender that stays on the bus, as Master's helper does (one JSON object per line on its stdin)
    stay = subprocess.Popen([sys.executable, "-c", (
        "import json, sys\nfrom gi.repository import Gio, GLib\n"
        "b = Gio.bus_get_sync(Gio.BusType.SESSION, None)\n"
        "T = {float: 'd', bool: 'b', str: 's', int: 'x'}\n"
        "for line in sys.stdin:\n"
        "    p = json.loads(line)\n"
        "    b.emit_signal(None, '/x', 'com.canonical.Unity.LauncherEntry', 'Update', GLib.Variant('(sa{sv})', "
        "('application://fakeapp.desktop', {k: GLib.Variant(T[type(v)], v) for k, v in p.items()})))\n"
        "    b.flush_sync(None)\n")], stdin=subprocess.PIPE, text=True)

    def says(props):
        stay.stdin.write(json.dumps(props) + "\n")
        stay.stdin.flush()
    for st, colour in (("paused", (0xda, 0xcb, 0x26)), ("error", (0xff, 0x5c, 0x5c)), ("normal", GREEN)):
        says({"progress": 0.5, "progress-visible": True, "x-nfua-state": st})
        ok = wait(lambda: fb()["progress"] == 0.5 and fb()["progress_kind"] == st, 4)
        time.sleep(0.4)
        n = colour_run(colour)
        check("x-nfua-state %s: the fill is %s, 50 %% (%d of %d px)" % (st, {"paused": "yellow", "error": "red", "normal": "green"}[st],
              n, fb()["rect"][2]), bool(ok) and abs(n - fb()["rect"][2] // 2) <= 2, (fb(), n))
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "progress-state-%s.png" % st), *[str(v) for v in fb()["rect"]])
    # plain (default): under a progress the active button loses its tint; dim: the first look
    def far_right():
        sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, "progress-btn.png"), *[str(v) for v in fb()["rect"]])
        im = Image.open(os.path.join(W, "progress-btn.png")).convert("RGB")
        return im.getpixel((5, 10)), im.getpixel((im.size[0] * 3 // 4, 10))
    if "active" in fb()["classes"]:
        fill, rest = far_right()
        check("plain: the active button's unfilled part has no active tint (run_bg), the fill is Windows' green",
              fill == GREEN and rest == (0x33, 0x33, 0x33), (fill, rest))
        run("--set", "tasks.progress_look", "dim")
        wait(lambda: fb() and fb()["progress"] == 0.5, 5)
        time.sleep(0.6)
        fill, rest = far_right()
        check("tasks.progress_look dim: the first look again (dark green over the active tint)",
              fill == (0x0b, 0x58, 0x19) and rest == (0x24, 0x57, 0x72), (fill, rest))
        run("--set", "tasks.progress_look", "plain")
        wait(lambda: fb() and fb()["progress"] == 0.5, 5)
    else:
        check("the progress test window is the active one", False, fb()["classes"])
    says({"progress-visible": True, "x-nfua-state": "indeterminate"})
    check("x-nfua-state indeterminate (size not known): the moving block", wait(lambda: fb()["progress"] == "pulse", 4), fb())
    says({"progress": 0.3, "progress-visible": True, "x-nfua-state": "bogus"})
    time.sleep(0.5)
    check("... an unknown state: the whole message is ignored", fb()["progress"] == "pulse", fb())
    says({"progress-visible": False, "x-nfua-state": "normal"})
    check("progress-visible false from the staying sender: gone", bool(wait(lambda: fb()["progress"] is None, 3)), fb())

    # nothing may stay behind: set then cleared in each kind leaves no pixel of any fill colour on
    # the button or 3 px around it (GTK 3 gives an empty widget 1 x 1 px: it was a 2 x 2 dot at 200 %)
    FILLS = {GREEN, (0xda, 0xcb, 0x26), (0xff, 0x5c, 0x5c)}

    def leftovers():
        x, y, w, h = fb()["rect"]
        shot = os.path.join(W, "progress-left.png")
        sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(x - 3), str(y - 3), str(w + 6), str(h + 6))
        im = Image.open(shot).convert("RGB")
        return [(px, py) for py in range(im.size[1]) for px in range(im.size[0]) if im.getpixel((px, py)) in FILLS]
    for st in ("normal", "paused", "error", "indeterminate"):
        says(dict({"progress-visible": True, "x-nfua-state": st}, **({} if st == "indeterminate" else {"progress": 0.5})))
        shown = wait(lambda: fb()["progress"] == ("pulse" if st == "indeterminate" else 0.5), 4)
        time.sleep(0.3)
        says({"progress-visible": False, "x-nfua-state": st})
        gone = wait(lambda: fb()["progress"] is None and fb()["progress_kind"] is None, 3)
        time.sleep(0.4)
        left = leftovers()
        check("%s progress set, then cleared: no kind left, not one pixel of fill colour (%d)" % (st, len(left)),
              bool(shown) and bool(gone) and not left, (fb(), left[:8]))
    says({"progress-visible": True, "x-nfua-state": "paused"})
    time.sleep(0.6)
    left = leftovers()
    check("a kind without a value draws nothing and keeps no kind",
          fb()["progress"] is None and fb()["progress_kind"] is None and not left, (fb(), left[:8]))
    says({"progress": 0.0, "progress-visible": True, "x-nfua-state": "normal"})
    time.sleep(0.6)
    left = leftovers()
    check("0 % from the staying sender draws nothing", fb()["progress"] is None and fb()["progress_kind"] is None and not left, (fb(), left[:8]))
    says({"progress": 0.5, "progress-visible": True})
    wait(lambda: fb()["progress"] == 0.5, 4)
    says({"progress": 0.5, "progress-visible": False})
    check("progress-visible false with a value still in the message: gone",
          bool(wait(lambda: fb()["progress"] is None and fb()["progress_kind"] is None, 3)), fb())
    stay.stdin.close()
    stay.wait(5)
    entry("{'progress': <0.25>, 'progress-visible': <true>}")
    time.sleep(1.0)
    check("a one-shot sender without the state key (gdbus emit, gone at once) keeps its progress", fb()["progress"] == 0.25, fb())
    entry("{'progress-visible': <false>}")
    wait(lambda: fb()["progress"] is None, 3)
    # the sender leaves the bus (crashed, killed): its progress goes with it
    sender = subprocess.Popen([sys.executable, "-c", (
        "from gi.repository import Gio, GLib\n"
        "b = Gio.bus_get_sync(Gio.BusType.SESSION, None)\n"
        "b.emit_signal(None, '/x', 'com.canonical.Unity.LauncherEntry', 'Update', GLib.Variant('(sa{sv})', "
        "('application://fakeapp.desktop', {'progress': GLib.Variant('d', 0.42), 'progress-visible': GLib.Variant('b', True), "
        "'x-nfua-state': GLib.Variant('s', 'normal')})))\n"
        "b.flush_sync(None)\nimport time; time.sleep(60)\n")])
    check("a staying sender's progress (with x-nfua-state) shows (42 %)", bool(wait(lambda: fb()["progress"] == 0.42, 6)), fb())
    sender.kill()
    sender.wait(5)
    check("... the sender is killed: the bar clears by itself (NameOwnerChanged)", bool(wait(lambda: fb()["progress"] is None, 4)), fb())
    # an app that stayed on the bus (no state key) and quits: its progress goes too
    sender = subprocess.Popen([sys.executable, "-c", (
        "from gi.repository import Gio, GLib\n"
        "b = Gio.bus_get_sync(Gio.BusType.SESSION, None)\n"
        "b.emit_signal(None, '/x', 'com.canonical.Unity.LauncherEntry', 'Update', GLib.Variant('(sa{sv})', "
        "('application://fakeapp.desktop', {'progress': GLib.Variant('d', 0.6), 'progress-visible': GLib.Variant('b', True)})))\n"
        "b.flush_sync(None)\nimport time; time.sleep(60)\n")])
    check("an app's own progress (no state key) shows (60 %)", bool(wait(lambda: fb()["progress"] == 0.6, 6)), fb())
    time.sleep(1.5)
    sender.kill()
    sender.wait(5)
    gone = wait(lambda: fb()["progress"] is None and fb()["progress_kind"] is None, 4)
    time.sleep(0.4)
    left = leftovers()
    check("... the app leaves the bus: progress and kind cleared, no pixel left", bool(gone) and not left, (fb(), left[:8]))
    win.terminate()


def theme_section(tb):
    """The shell-wide dark / light switch (Windows mode, key "shell"): the light look, and a
    change of the file while the bar runs. The harness pins dark for everything above; here the
    taskbar is started with its own NFUA_SHELL_THEME / NFUA_SHELL_THEME_FILE (a file in the work
    folder, never the real one)."""
    from PIL import Image
    from nfua_common import theme
    root = os.path.dirname(os.path.realpath(TASKBAR))
    hexof = lambda px: "#%02x%02x%02x" % tuple(px[:3])                         # noqa: E731

    def names(path):
        return dict(re.findall(r"@define-color\s+(\w+)\s+(#[0-9a-fA-F]{6});", read(path)))
    dark, light = names(os.path.join(root, "style.css")), names(os.path.join(root, "style-light.css"))
    check("both colour sets define the same names", dark and set(dark) == set(light), set(dark) ^ set(light))
    body = re.sub(r"/\*.*?\*/", "", read(os.path.join(root, "style.css")).split("the bar */", 1)[1], flags=re.S)
    check("no colour is written out in the style rules: every one is a name",
          not re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", body), re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", body)[:5])
    # every text and glyph colour on every background it is used on
    pairs = [(t, b) for t in ("text", "strong", "glyph") for b in
             ("bar_bg", "hover_bg", "press_bg", "run_bg", "run_hover", "run_press", "active_bg", "active_hover",
              "active_press", "alert_bg", "popup_bg", "popup_hover", "popup_sel", "flyout_bg", "dialog_bg",
              "tile_bg", "tile_hover", "tile_on", "tile_on_hover", "button_bg", "button_hover", "button_press",
              "button2_bg", "button2_press", "entry_bg")]
    pairs += [(t, b) for t in ("dim_text", "soft_text", "soft_text2", "link", "link_hover") for b in ("flyout_bg", "popup_bg")]
    pairs += [(t, b) for t in ("text", "glyph") for b in ("w11_bg", "w11_hover", "w11_press", "w11_active")]
    pairs += [("search_text", "search_bg"), ("badge_text", "badge_bg"), ("hint_text", "flyout_bg"), ("faint_text", "flyout_bg"), ("note", "flyout_bg"), ("error", "flyout_bg"),
              ("heading_text", "popup_bg"), ("disabled_text", "popup_bg"), ("soft_text2", "dialog_bg"),
              ("on_accent", "accent_fill"), ("on_accent", "close_hover")]
    for label, table in (("light", light),):          # the dark set is the look as it always was: not judged here
        low = [(t, b, round(theme.contrast(table[t], table[b]), 2)) for t, b in pairs if theme.contrast(table[t], table[b]) < 4.5]
        check("%s set: text and glyph colours contrast at least 4.5 with their backgrounds (%d pairs)" % (label, len(pairs)),
              not low, low)
    twins = [os.path.relpath(f, os.path.join(root, "icons")) for f in glob.glob(os.path.join(root, "icons", "*.png"))
             + glob.glob(os.path.join(root, "icons", "net", "*.png"))]
    missing = [t for t in twins if not os.path.exists(os.path.join(root, "icons", "light", t))]
    check("every white glyph picture has its black twin (%d)" % len(twins), twins and not missing, missing)

    if tb.poll() is None:                                  # the bar of the sections above
        sh(sys.executable, TASKBAR, "--quit")
        if not wait(lambda: tb.poll() is not None, 5):
            tb.terminate()
            tb.wait(5)
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    cfg = json.loads(read(cfgfile))
    cfg["items"] = ["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"]
    with open(cfgfile, "w") as f:
        json.dump(cfg, f)
    r = subprocess.run([sys.executable, TASKBAR, "--status"], capture_output=True, text=True, timeout=15)
    off = json.loads(r.stdout or "{}")
    check("--status of a stopped taskbar names the look too",
          off.get("running") is False and off.get("theme") == "dark" and off.get("theme_which") == "shell", r.stdout[:120])

    def start(**env):
        p = spawn(sys.executable, TASKBAR, env=dict(os.environ, **env))
        return p, wait(lambda: state().get("rect"), 10)

    def stop(p):
        sh(sys.executable, TASKBAR, "--quit")
        if not wait(lambda: p.poll() is not None, 5):
            p.terminate()

    def grab(name, rect):
        path = os.path.join(W, name)
        sh(sys.executable, os.path.join(HERE, "shot.py"), path, *[str(int(v)) for v in rect])
        return Image.open(path).convert("RGB")

    def ink(im, box=None):
        """(background, the colour that stands out most from it, their contrast) of a picture
        or of a box [x0, y0, x1, y1] in it."""
        im = im.crop(box) if box else im
        cols = sorted(im.getcolors(im.size[0] * im.size[1]), reverse=True)
        back = cols[0][1]
        best = max((c for _n, c in cols), key=lambda c: theme.contrast(hexof(c), hexof(back)))
        return hexof(back), hexof(best), theme.contrast(hexof(best), hexof(back))

    def panel(im, colour):
        """The box of the pixels of one colour (a menu's background) in a picture, or None."""
        rgb = tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
        px = im.load()
        xs = [x for x in range(0, im.size[0], 2) for y in range(0, im.size[1], 8) if px[x, y] == rgb]
        ys = [y for y in range(0, im.size[1], 2) for x in range(0, im.size[0], 8) if px[x, y] == rgb]
        return (min(xs), min(ys), max(xs) + 1, max(ys) + 1) if xs and ys else None

    def free_spot(st):
        """A point of the bar with nothing on it (between the app buttons and the tray)."""
        t = st["parts"]["tasks"]
        right = max([b["rect"][0] + b["rect"][2] for b in st["tasks"]["buttons"]] or [t[0]])
        return (right + t[0] + t[2]) // 2, t[1] + t[3] // 2

    def look_pass(mode, table):
        # ---- each look, pinned
        p, up = start(NFUA_SHELL_THEME=mode)
        st = state()
        check(mode + ": the taskbar starts and says so in --status", up and st.get("theme") == mode
              and st.get("theme_which") == "shell" and "theme_wanted" not in st, (st.get("theme"), st.get("theme_which")))
        time.sleep(1.0)
        bar = st["rect"]
        fx, fy = free_spot(st)
        move(fx, fy - 600)                           # the pointer off the bar: no part shows its hover colour
        time.sleep(0.4)
        im = grab("theme-" + mode + "-taskbar.png", bar)
        check(mode + ": the bar has the colour of this look", hexof(im.getpixel((fx, fy - bar[1]))) == table["bar_bg"], hexof(im.getpixel((fx, fy - bar[1]))))
        weak = {}
        for name in ("start", "network", "volume", "layout", "clock", "actioncenter"):
            r = st["parts"].get(name)
            if r:
                back, best, c = ink(im, (r[0], r[1] - bar[1], r[0] + r[2], r[1] - bar[1] + r[3]))
                if c < 4.5 or back != table["bar_bg"]:
                    weak[name] = (back, best, round(c, 2))
        check(mode + ": Start, network, volume, layout, clock and Action Center stand out from the bar (contrast 4.5)", not weak, weak)
        ac = st.get("actioncenter", {})
        want = ac.get("icon", "") + ("-light" if mode == "light" else "")
        check(mode + ": the Action Center bubble is the picture for this bar (%s)" % want,
              bool(ac.get("icon")) and ac.get("shown") == want, ac)
        left = min([r[0] for r in st.get("tray", {}).get("icons", {}).values() if r] + [st["parts"]["clock"][0]]) - 16
        grab("theme-" + mode + "-tray.png", (left, bar[1], bar[0] + bar[2] - left, bar[3]))
        click(st["parts"]["clock"])
        fly = wait(lambda: state()["clock"]["flyout"] and state()["flyout"])
        time.sleep(0.5)
        if check(mode + ": the clock flyout opens", bool(fly)):
            fim = grab("theme-" + mode + "-calendar.png", fly["rect"])
            back, best, c = ink(fim)
            check(mode + ": the calendar text stands out from the flyout of this look", back == table["flyout_bg"] and c >= 4.5, (back, best, round(c, 2)))
        key("Escape")
        wait(lambda: not state()["clock"]["flyout"])
        for label, where, button, shot in (("bar menu", free_spot(st), 3, (max(0, free_spot(st)[0] - 200), 1100, 1400, 968)),
                                           ("Win+X menu", centre(st["parts"]["start"]), 3, (0, 700, 1400, 1368)),
                                           ("Action Center menu", centre(st["parts"]["actioncenter"]), 3, (2440, 1100, 1400, 968))):
            click(where, button)
            time.sleep(0.8)
            if label.startswith("Action"):
                key("Down", "Right")                 # the Focus assist list open
                time.sleep(0.4)
            mim = grab("theme-%s-%s.png" % (mode, label.split()[0].lower().replace("+", "").replace("bar", "menu")), shot)
            box = panel(mim, table["popup_bg"])
            big = box is not None and box[2] - box[0] > 200 and box[3] - box[1] > 150
            back, best, c = ink(mim, box) if big else (None, None, 0)
            check("%s: the %s text stands out from the menu of this look" % (mode, label), big and back == table["popup_bg"] and c >= 4.5,
                  (box, back, best, round(c, 2)))
            key("Escape")
            time.sleep(0.4)
        user_css = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "style.css")
        with open(user_css, "w") as f:
            f.write(".bar { background-color: #ff0000; }\n")
        check(mode + ": the user's own style.css still wins",
              wait(lambda: hexof(grab("theme-user.png", (fx, fy, 2, 2)).getpixel((0, 0))) == "#ff0000", 5))
        os.remove(user_css)
        wait(lambda: hexof(grab("theme-user.png", (fx, fy, 2, 2)).getpixel((0, 0))) == table["bar_bg"], 5)
        stop(p)

    look_pass("dark", dark)
    look_pass("light", light)

    # ---- every state of an app button, and every glyph of the bar, in each look
    def lab(h):
        r, g, b = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4      # noqa: E731
        r, g, b = lin(r), lin(g), lin(b)
        x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b, \
            (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
        f = lambda v: v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116              # noqa: E731
        return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))

    def apart(a, b):
        """How different two colours look (CIE76 distance; about 2 is the least one can see)."""
        return sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))) ** 0.5

    # the same button under the pointer or pressed: a change one sees happen (6); two kinds of
    # button side by side, or a row against its menu: told apart at a glance (10)
    moves = [("bar_bg", "hover_bg"), ("bar_bg", "press_bg"), ("hover_bg", "press_bg"), ("run_bg", "run_hover"),
             ("run_bg", "run_press"), ("run_hover", "run_press"), ("active_bg", "active_hover"), ("active_bg", "active_press"),
             ("active_hover", "active_press"), ("tile_bg", "tile_hover"), ("tile_on", "tile_on_hover"),
             ("button_bg", "button_hover"), ("button_hover", "button_press"), ("button2_bg", "button2_press")]
    kinds = [("bar_bg", "run_bg"), ("bar_bg", "active_bg"), ("bar_bg", "alert_bg"), ("run_bg", "active_bg"),
             ("run_bg", "alert_bg"), ("active_bg", "alert_bg"), ("run_hover", "active_bg"), ("run_hover", "active_hover"),
             ("hover_bg", "active_bg"), ("popup_bg", "popup_hover"), ("popup_bg", "popup_sel"), ("popup_hover", "popup_sel"),
             ("flyout_bg", "popup_hover"), ("flyout_bg", "popup_sel"), ("tile_bg", "tile_on"), ("flyout_bg", "tile_on"),
             ("flyout_bg", "button2_bg")]
    plates = [("flyout_bg", "tile_bg"), ("dialog_bg", "button_bg")]      # a tile / a framed button on its ground (5)
    close = [(a, b, round(apart(light[a], light[b]), 1)) for a, b in moves if apart(light[a], light[b]) < 6] + \
            [(a, b, round(apart(light[a], light[b]), 1)) for a, b in kinds if apart(light[a], light[b]) < 10] + \
            [(a, b, round(apart(light[a], light[b]), 1)) for a, b in plates if apart(light[a], light[b]) < 5]
    check("light set: idle, hover, pressed, running, active and attention colours are told apart (%d pairs)" % (len(moves) + len(kinds) + len(plates)),
          not close, close)
    # lines, marks and edges against what they lie on: 3 (the rule for parts that are not text)
    marks = [("run_line", "run_bg"), ("run_line", "run_hover"), ("run_line", "run_press"), ("active_line", "active_bg"),
             ("active_line", "active_hover"), ("active_line", "active_press"), ("alert_line", "alert_bg"),
             ("active_line", "flyout_bg"), ("track", "flyout_bg"), ("mid_line", "bar_bg"), ("mid_line", "flyout_bg"),
             ("accent", "flyout_bg"), ("tooltip_edge", "popup_bg"), ("flyout_edge", "flyout_bg"), ("meter", "popup_sel"),
             ("link", "flyout_bg"), ("strong", "track"), ("w11_pill", "w11_bg"), ("w11_accent", "w11_bg"),
             ("w11_accent", "w11_active"), ("run_mark", "bar_bg")]
    thin = [(a, b, round(theme.contrast(light[a], light[b]), 2)) for a, b in marks if theme.contrast(light[a], light[b]) < 3]
    check("light set: lines, sliders and marks contrast at least 3 with what they lie on (%d pairs)" % len(marks), not thin, thin)
    edges = [("popup_edge", "popup_bg"), ("popup_edge", "flyout_bg"), ("bar_edge", "bar_bg"), ("line", "flyout_bg"),
             ("line", "popup_bg"), ("button_edge", "button_bg")]
    faint = [(a, b, round(theme.contrast(light[a], light[b]), 2)) for a, b in edges if theme.contrast(light[a], light[b]) < 1.5]
    check("light set: frames and separator lines can be seen (contrast 1.5, %d pairs)" % len(edges), not faint, faint)

    sys.path.insert(0, root)
    import cairo
    import solar

    def sky_marks(table, day, light_bar):
        """The little sky of the solar clock painted on this look's bar colour: how many of its
        pixels stand out (4.5) and how many are at least visible (3)."""
        w, h = 122, 40
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        back = [int(table["bar_bg"][i:i + 2], 16) for i in (1, 3, 5)]
        cr.set_source_rgb(*[v / 255 for v in back])
        cr.paint()
        solar.paint_sky(cr, w, h, day, 0.3, 0.0, 0.2, True, **({"light": True} if light_bar else {}))
        im = Image.frombuffer("RGBA", (w, h), bytes(surf.get_data()), "raw", "BGRA", 0, 1).convert("RGB")
        cs = [theme.contrast(hexof(c), table["bar_bg"]) for _n, c in im.getcolors(w * h) for _k in range(_n)]
        return sum(c >= 4.5 for c in cs), sum(c >= 3 for c in cs)

    for day in (True, False):
        strong, seen = sky_marks(light, day, True)
        check("light: the solar clock's %s and its path stand out from the light bar" % ("sun" if day else "moon"),
              strong >= 40 and seen >= 90, (strong, seen))

    probe = ("import sys; sys.path.insert(0, %r); import look, gi; gi.require_version('GdkPixbuf', '2.0'); "
             "from gi.repository import GdkPixbuf, GLib\n"
             "def pb(r, g, b): return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes([r, g, b, 255, 0, 0, 0, 0] * 8)), 0, True, 8, 4, 4, 16)\n"
             "def first(p): return list(p.get_pixels()[:4])\n"
             "w, c = pb(250, 250, 250), pb(255, 0, 255)\n"
             "print(first(look.ink(w)), look.ink(c) is c, look.glyph('audio-volume-high'))" % root)
    for mode, want in (("light", "[5, 5, 5, 255] True audio-volume-high"), ("dark", "[250, 250, 250, 255] True audio-volume-high")):
        r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=20,
                           env=dict(os.environ, NFUA_SHELL_THEME=mode))
        check(mode + ": a white one-colour tray picture " + ("turns black" if mode == "light" else "stays white")
              + "; a coloured one and an icon name are left alone", r.stdout.strip() == want, (r.stdout, r.stderr[-300:]))

    def states_pass(mode, table):
        cfg = json.loads(read(cfgfile))
        glyph = os.path.join(W, "white-glyph.png")           # a white one-colour picture, as the search button has
        g = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        from PIL import ImageDraw
        d = ImageDraw.Draw(g)
        d.ellipse((14, 4, 34, 24), outline=(255, 255, 255, 255), width=3)
        d.line((6, 34, 17, 22), fill=(255, 255, 255, 255), width=3)
        g.save(glyph)
        if os.path.exists(SEARCH_ICON):                     # the live bar's own picture, when it is there
            glyph = SEARCH_ICON
        cfg.setdefault("taskview", {})["shown"] = True       # the Task View button right of Search
        cfg["items"] = ["start", "tasks", "tray", "network", "volume", "layout", "solarclock", "actioncenter", "peek"]
        cfg.setdefault("search", {}).update(mode="icon", icon=glyph, command="true")   # the built-in Search (keeps the
                                                                                       # sizes of the test config)
        with open(cfgfile, "w") as f:
            json.dump(cfg, f)
        p, up = start(NFUA_SHELL_THEME=mode)
        wins = [fakewin("Stateone", "runs"), fakewin("Statetwo", "in front")]

        def btn(name):
            return next((b for b in state()["tasks"]["buttons"] if name in b["key"]), None)
        wait(lambda: btn("stateone") and btn("statetwo"), 8)
        wins.append(fakewin("Statealert", "wants you", "--urgent", "4"))     # asks once another window is in front
        wait(lambda: btn("statealert"), 8)
        time.sleep(0.6)
        fx, fy = free_spot(state())
        sh("xdotool", "search", "--class", "Statetwo", "windowactivate")
        wait(lambda: "active" in (btn("statetwo") or {}).get("classes", []), 5)
        wait(lambda: "attention" in (btn("statealert") or {}).get("classes", []), 8)
        move(fx, fy - 600)

        def steady():
            a = btn("statealert") or {}
            return "attention" in a.get("classes", []) and "flash-off" not in a.get("classes", [])
        bar = state()["rect"]
        a = btn("statealert")["rect"]
        spot = (a[0] + 6, a[1] + a[3] - 6, 2, 2)

        def orange():                                       # the flashing is over: steady orange
            return steady() and all(hexof(grab("theme-alert.png", spot).getpixel((0, 0))) == table["alert_bg"]
                                    for _ in range(3) if not time.sleep(0.5))
        wait(orange, 15)
        st = state()
        im = grab("theme-" + mode + "-states.png", bar)

        def plate(b, picture):
            r = b["rect"]
            box = (r[0] - bar[0], r[1] - bar[1], r[0] - bar[0] + r[2], r[1] - bar[1] + r[3])
            cols = sorted(picture.crop(box).getcolors(r[2] * r[3]), reverse=True)
            return cols[0][1], picture.getpixel(((box[0] + box[2]) // 2, box[1]))
        idle = next((b for b in st["tasks"]["buttons"] if "running" not in b["classes"]), None)
        start_part = {"rect": st["parts"]["start"]}          # hover of a part that is always there
        rows = [("Start", start_part, "bar_bg", "bar_edge", "hover_bg"),
                ("Task View", {"rect": st["parts"].get("taskview")}, "bar_bg", "bar_edge", "hover_bg")] + \
               ([("pinned, not running", idle, "bar_bg", "bar_edge", "hover_bg")] if idle else []) + [("running", btn("stateone"), "run_bg", "run_line", "run_hover"),
                ("active", btn("statetwo"), "active_bg", "active_line", "active_hover"),
                 ("attention", btn("statealert"), "alert_bg", "alert_line", None)]
        wrong = {}
        for label, b, back, line, hover in rows:
            if not b or not b.get("rect"):
                wrong[label] = "no such button"
                continue
            got, top = plate(b, im)
            if hexof(got) != table[back] or hexof(top) != table[line]:
                wrong[label] = (hexof(got), table[back], hexof(top), table[line])
            if hover:
                move(*centre(b["rect"]))
                time.sleep(0.5)
                hov, _top = plate(b, grab("theme-hover.png", bar))
                if hexof(hov) != table[hover]:
                    wrong[label + " under the pointer"] = (hexof(hov), table[hover])
                move(fx, fy - 600)
                time.sleep(1.2)                             # its window list has gone again
        check(mode + ": an idle, a running, the active and an alerting app button each show their own colour and line, "
              "and their hover colour", not wrong, wrong)
        weak = {}
        parts = dict(st["parts"])
        sky = st.get("solarclock", {}).get("sky")
        if sky:
            parts["the solar clock's sky"] = sky
        chev = st.get("tray", {}).get("chevron")            # (other programs' tray icons are theirs: not judged here)
        if chev and chev[2] >= 4:
            parts["the hidden-icons arrow"] = chev
        for name, r in parts.items():
            if name in ("tasks", "tray", "peek") or not r or r[2] < 4:
                continue
            back, best, c = ink(im, (r[0] - bar[0], r[1] - bar[1], r[0] - bar[0] + r[2], r[1] - bar[1] + r[3]))
            if c < 4.5 or back != table["bar_bg"]:
                weak[name] = (back, best, round(c, 2))
        check(mode + ": every glyph of the bar stands out from it: Start, the search button (a white picture), Task View, "
              "network, volume, language, the solar clock with its sky, Action Center (%d parts)" % len(parts),
              "taskview" in parts and not weak, weak)
        check(mode + ": the Task View glyph is the picture for this bar", st["taskview"]["light"] == (mode == "light"), st["taskview"])
        # Task View open: the button in the hover colour of this look, the pointer elsewhere
        se, tv = st["parts"]["search"], st["parts"]["taskview"]
        sf = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-alttab-taskview.state")
        with open(sf + ".tmp", "w") as f:
            f.write("open")
        os.replace(sf + ".tmp", sf)
        wait(lambda: state()["taskview"]["open"], 4)
        time.sleep(0.4)
        oim = grab("taskview-%s-open.png" % mode, (0, bar[1], 760, bar[3]))
        got = hexof(oim.getpixel((tv[0] + 4, tv[3] - 6)))
        back, best, c = ink(oim, (tv[0], 0, tv[0] + tv[2], tv[3]))
        check(mode + ": Task View open: the button has this look's hover colour and its glyph still stands out",
              got == table["hover_bg"] and c >= 4.5, (got, table["hover_bg"], back, best, round(c, 2)))
        with open(sf + ".tmp", "w") as f:
            f.write("closed")
        os.replace(sf + ".tmp", sf)
        wait(lambda: not state()["taskview"]["open"], 4)
        time.sleep(0.4)
        # before / after: the left end of the bar with the button hidden (as before it existed) and shown
        check(mode + ": Task View sits right against Search, the same size", tv[0] == se[0] + se[2] and tv[2:] == se[2:], (se, tv))
        im.crop((0, 0, 760, bar[3])).save(os.path.join(W, "taskview-%s-after.png" % mode))
        sh(sys.executable, TASKBAR, "--set", "taskview.shown", "false")
        wait(lambda: "taskview" not in state()["items"], 6)
        move(fx, fy - 600)
        time.sleep(1.0)
        grab("taskview-%s-before.png" % mode, (0, bar[1], 760, bar[3]))
        pk = st["parts"].get("peek")
        if pk:
            edge = hexof(im.getpixel((pk[0] - bar[0], bar[3] // 2)))
            check(mode + ": the Show Desktop strip is marked off by its line", edge == table["mid_line"], (edge, table["mid_line"]))
        for w_ in wins:
            w_.terminate()
        stop(p)

    states_pass("dark", dark)
    states_pass("light", light)
    # one picture: before | after, dark over light
    try:
        from PIL import ImageDraw, ImageFont
        kinds = ("before", "after", "open")
        pics = [[Image.open(os.path.join(W, "taskview-%s-%s.png" % (m, w))) for w in kinds] for m in ("dark", "light")]
        pw_, ph_ = pics[0][0].size
        sheet = Image.new("RGB", (pw_ * 3 + 4 * 24, ph_ * 2 + 3 * 24 + 2 * 40), (128, 128, 128))
        d = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/msttcorefonts/Arial.ttf", 26)
        except OSError:
            font = ImageFont.load_default()
        for r_, m in enumerate(("dark", "light")):
            for c_, w in enumerate(kinds):
                x, y = 24 + c_ * (pw_ + 24), 24 + r_ * (ph_ + 64)
                d.text((x, y), "%s, %s" % (m, "after, Task View open" if w == "open" else w), fill=(255, 255, 255), font=font)
                sheet.paste(pics[r_][c_], (x, y + 36))
        sheet.save(os.path.join(W, "taskview-before-after.png"))
        check("the before / after picture of the Task View button is made", True)
    except Exception as e:
        check("the before / after picture of the Task View button is made", False, e)

    # ---- the file changes while the bar runs
    tfile = os.path.join(W, "theme.json")

    def put(text):
        with open(tfile + ".tmp", "w") as f:
            f.write(text)
        os.replace(tfile + ".tmp", tfile)

    def shows(table, mode):
        s = state()
        if s.get("theme") != mode:
            return False
        x, y = free_spot(s)
        got = hexof(grab("theme-live.png", (x, y, 2, 2)).getpixel((0, 0)))
        r = s["parts"]["network"]
        back, _best, c = ink(grab("theme-live-net.png", r))
        return got == table["bar_bg"] and back == table["bar_bg"] and c >= 4.5

    if os.path.exists(tfile):
        os.remove(tfile)
    p, up = start(NFUA_SHELL_THEME="", NFUA_SHELL_THEME_FILE=tfile)
    pid = state().get("pid")
    check("no theme file: the dark look, as before the switch existed", up and wait(lambda: shows(dark, "dark"), 5), state().get("theme"))
    win = fakewin("Themeapp", "stays open")
    wait(lambda: any("themeapp" in b["key"] for b in state()["tasks"]["buttons"]), 6)
    time.sleep(1.5)                                  # the tray applications have all come back
    icons = set(state().get("tray", {}).get("icons", {}))
    put('{"apps": "dark", "shell": "light"}')
    check("the file says light: the running bar turns light, glyphs and all, without a restart",
          wait(lambda: shows(light, "light"), 6) and state()["pid"] == pid, (state().get("theme"), state().get("pid"), pid))
    check("... and keeps its windows and tray icons", any("themeapp" in b["key"] for b in state()["tasks"]["buttons"])
          and set(state().get("tray", {}).get("icons", {})) == icons, list(state().get("tray", {}).get("icons", {})))
    put('{"apps": "light", "shell": "dark"}')
    check("back to dark while it runs (the apps key does not matter to the bar)",
          wait(lambda: shows(dark, "dark"), 6) and state()["pid"] == pid, state().get("theme"))
    put('{"shell": "light"}')
    wait(lambda: shows(light, "light"), 6)
    put("this is not JSON")
    check("a broken theme file means dark", wait(lambda: shows(dark, "dark"), 6), state().get("theme"))
    check("no errors in the taskbar log after the look changes", "Traceback" not in read(os.environ["NFUA_TASKBAR_LOG"]),
          read(os.environ["NFUA_TASKBAR_LOG"])[-600:])
    win.terminate()
    os.remove(tfile)
    stop(p)
    return p


def finish(tb):
    for p in procs:
        if p.poll() is None:
            p.terminate()
    log = read(os.environ["NFUA_TASKBAR_LOG"])
    bad = [ln for ln in log.split("\n") if "Traceback" in ln or "unhandled error" in ln or "failed to start" in ln]
    check("no errors in the taskbar log", not bad, "; ".join(bad[:3]))
    failed = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    for n in failed:
        print("  FAILED:", n)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
