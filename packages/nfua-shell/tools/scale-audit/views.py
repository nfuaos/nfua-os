"""The views of the scale pass (called by scale_inner.py inside the sandbox). Each view is opened
through the app's own command line or socket (no keys), pictured with its frame, then closed."""
import os
import re
import subprocess
import time

R = None            # scale_inner module
BIN = os.path.join(os.environ["REAL_HOME"], ".local", "bin")
C = os.environ["C"]
PY = "/usr/bin/python3"
SAFE = {"WIN10PROGRAMS_READONLY": "1", "WIN10TASKSCHED_READONLY": "1", "WIN10SETTINGS_CALLS": os.path.join(os.environ["W"], "settings-calls"),
        "WIN10SOUND_SANDBOX": os.environ["W"], "PULSE_SERVER": "unix:/nonexistent/scale-audit", "WIN10RUN_DRYRUN":
        os.path.join(os.environ["W"], "run-dryrun"), "WIN7MENU_DRYRUN": "1"}



def cmd(name):
    """~/.local/bin/<name> (nfua-*), or its old win10* link while only that one is installed."""
    new = os.path.join(BIN, name)
    old = os.path.join(BIN, "win10" + name[len("nfua-"):])
    return new if os.path.exists(new) or not os.path.exists(old) else old

def env(**extra):
    e = dict(os.environ, **SAFE)
    e.update(extra)
    return e


def mapped_tops():
    """{id: (x, y, w, h)} of viewable top-level windows (popups included)."""
    out = subprocess.run(["xwininfo", "-root", "-children"], capture_output=True, text=True).stdout
    tops = {}
    for wid, w, h, x, y in re.findall(r"^\s+(0x[0-9a-f]+) .*?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", out, re.M):
        info = subprocess.run(["xwininfo", "-id", wid], capture_output=True, text=True).stdout
        if "IsViewable" in info and int(w) > 40 and int(h) > 40:
            tops[wid] = (int(x), int(y), int(w), int(h))
    return tops


def popup_view(name, trigger, close=None, settle=1.5, timeout=15):
    """Run trigger(); picture the union of the top-level windows that became visible."""
    def how():
        before = mapped_tops()
        trigger()
        new = R.S.wait(lambda: {k: v for k, v in mapped_tops().items() if k not in before or before[k] != v}, timeout, 0.4)
        if not new:
            return {"ok": False, "error": "nothing appeared within %d s" % timeout}
        time.sleep(settle)
        new = {k: v for k, v in mapped_tops().items() if k not in before or before[k] != v} or new
        x0 = min(v[0] for v in new.values()); y0 = min(v[1] for v in new.values())
        x1 = max(v[0] + v[2] for v in new.values()); y1 = max(v[1] + v[3] for v in new.values())
        R.crop_shot(name, (x0, y0, x1 - x0, y1 - y0))
        if close:
            close()
            time.sleep(0.8)
        return {"box": [x0, y0, x1 - x0, y1 - y0], "windows": len(new)}
    return R.view(name, how)


def quiet(*argv, e=None):
    subprocess.run([str(a) for a in argv], capture_output=True, timeout=20, env=e)


def run(r):
    global R
    R = r
    S = r.S
    sm = os.path.join(C, "nfua-startmenu", "nfua-startmenu.py")
    popup_view("startmenu", lambda: quiet(PY, sm), close=lambda: quiet(PY, sm))
    ac = os.path.join(C, "nfua-actioncenter", "run.py")
    popup_view("actioncenter", lambda: quiet(PY, ac, "--show"), close=lambda: quiet(PY, ac, "--toggle"))
    popup_view("toast", lambda: quiet("notify-send", "-a", "Scale pass", "A toast at this scale",
                                      "Body text of a notification, two lines long so the wrap shows."), settle=1.0)
    popup_view("search", lambda: (S.flyout("SHOW"), time.sleep(1), S.flyout("QUERY shell")), settle=3,
               close=lambda: S.flyout("HIDE"))
    cb = os.path.join(C, "nfua-clipboard", "run.py")
    quiet("bash", "-c", "printf 'clipboard text at this scale' | xclip -selection clipboard")
    popup_view("clipboard", lambda: quiet(PY, cb, "--show"), close=lambda: quiet(PY, cb, "--toggle"))
    tb = os.path.join(C, "nfua-taskbar", "taskbar.py")
    popup_view("taskbar-mixer", lambda: S.spawn("mixer", PY, tb, "--mixer"),
               close=lambda: os.killpg(S.procs["mixer"].pid, 15))
    popup_view("taskbar-shutdown", lambda: S.spawn("shutdown", PY, tb, "--shutdown-dialog"),
               close=lambda: os.killpg(S.procs["shutdown"].pid, 15))
    # Alt+Tab daemon (own scale) and Task View
    at = cmd("nfua-alttab")
    S.spawn("alttab", at, "--daemon", env=env())
    time.sleep(3)
    popup_view("taskview", lambda: quiet(at, "--taskview"), close=lambda: quiet(at, "--taskview"))
    # windows of resident apps
    R.window_view("explorer-thispc", [PY, os.path.join(C, "nfua-explorer", "run.py"), "This PC"], title="This PC")
    R.window_view("explorer-folder", [PY, os.path.join(C, "nfua-explorer", "run.py"), os.path.join(os.environ["HOME"], "Documents")],
                  title="Documents")
    R.window_view("explorer-options", [PY, os.path.join(C, "nfua-explorer", "run.py"), "--options", "view"], title="Folder Options")
    R.window_view("desktop-personalize", [PY, os.path.join(C, "nfua-desktop", "desktop.py"), "--personalize"], title="Personalization")
    R.window_view("tray-window", [PY, os.path.join(C, "nfua-tray", "run.py")], title="Select which icons")
    tm = cmd("nfua-taskmgr")
    def taskmgr():
        before = {w["id"] for w in S.windows()}
        quiet(tm, "--show")
        w = R.new_window(set(), title="Task Manager", timeout=15)
        if not w:
            return {"ok": False, "error": "no Task Manager window"}
        time.sleep(2)
        R.crop_shot("taskmgr", R.frame_geometry(w["id"]))
        quiet(tm, "--hide")
        return {"frame": R.frame_geometry(w["id"])}
    R.view("taskmgr", taskmgr)
    R.window_view("eventviewer", [PY, os.path.join(C, "nfua-eventviewer", "eventviewer.py")], title="Event Viewer", settle=4)
    # on demand
    for name, argv, title in [
        ("notepad", [cmd("nfua-notepad"), os.path.join(os.environ["HOME"], "Documents",
                                                                          "shellnote%s.txt" % os.environ["TOKEN"])], "Notepad"),
        ("paint", [cmd("nfua-paint"), os.path.join(os.environ["HOME"], "Pictures",
                                                                     "shellpic%s.png" % os.environ["TOKEN"])], "Paint"),
        ("calc", [cmd("nfua-calc")], "Calculator"),
        ("calc-programmer", [cmd("nfua-calc"), "--mode", "programmer"], "Calculator"),
        ("run", [cmd("nfua-run")], "Run"),
        ("settings-home", [cmd("nfua-settings")], "Settings"),
        ("settings-display", [cmd("nfua-settings"), "--page", "display"], "Settings"),
        ("settings-personalization", [cmd("nfua-settings"), "--page", "colors"], "Settings"),
        ("controlpanel", [cmd("nfua-settings"), "--control", "all"], "Control Panel"),
        ("controlpanel-system", [cmd("nfua-settings"), "--system"], "System"),
        ("mouse-properties", [cmd("nfua-settings"), "--mouse", "--tab", "pointers"], None),
        ("sound", [cmd("nfua-sound")], "Sound"),
        ("programs", [cmd("nfua-programs")], "Programs and Features"),
        ("tasksched", [cmd("nfua-tasksched")], "Task Scheduler"),
        ("devmgr", [cmd("nfua-devmgr")], "Device Manager"),
        ("autoruns", [os.path.join(BIN, "autorunstuner")], "Autoruns"),
        ("photoviewer", [PY, os.path.join(C, "nfua-photoviewer", "run.py"), os.path.join(os.environ["HOME"], "Pictures",
                                                                                         "shellpic%s.png" % os.environ["TOKEN"])], "Photo Viewer"),
        ("twincmd", [os.path.join(BIN, "twincmd")], None),
    ]:
        R.window_view(name, argv, title=title, cls="twincmd" if name == "twincmd" else None, env=env(), settle=2.5, timeout=40)
    # lock screen mock-ups (own scale, from the Qt factor of this sign-in)
    lock = os.path.join(C, "nfua-lockscreen", "ui", "lockui.py")
    for d in ("lock", "signin", "typing", "power"):
        def how(d=d):
            p = os.path.join(R.OUT, "lockscreen-%s.png" % d)
            out = subprocess.run([PY, lock, "--demo", d, "--shot", p], capture_output=True, text=True, timeout=60,
                                 env=env(QT_QPA_PLATFORMTHEME="qt6ct"))
            return {"ok": os.path.exists(p), "error": out.stderr[-300:] if not os.path.exists(p) else ""}
        R.view("lockscreen-" + d, how)
    # snip overlay LAST: its full-screen overlay may stay up (the lock screen --shot grabs the screen) (full screen: picture the top-left quarter where its hint sits)
    def snip():
        quiet(os.path.join(BIN, "snip"))
        time.sleep(2.5)
        R.crop_shot("snip-overlay", (0, 0, 1920, 1080))
        w = R.S.find_window("Snip")
        R.S.close_window(w)                      # last view: the overlay may stay (the sandbox ends after)
        return {"note": "overlay, top-left quarter"}
    R.view("snip-overlay", snip)
