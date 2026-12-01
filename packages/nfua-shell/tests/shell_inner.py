#!/usr/bin/python3
"""Runs inside tests/shell.sh: starts the real shell apps together on the private screen and
checks the joins between them.  Every check prints PASS or FAIL with a one-line reason.

Sections (give names to run only some; apps a section needs are started on demand):
  notify    notify-send → Action Center (it is the notification server) → pop-up → taskbar badge
  tray      a tray item registers with the taskbar's watcher and shows in its tray
  windows   Notepad / Task Manager windows appear on the taskbar and go when closed
  clipboard clipboard history records a copy; its D-Bus SetText reaches other programs; tray icon
  search    searchd answers; the flyout opens text in Notepad, a picture in Photo Viewer,
            a folder in Explorer
  explorer  FileManager1 "show in folder" (fmproxy) opens the right folder in the Explorer
  desktop   the desktop's This PC icon opens This PC
  start     the taskbar's Start button opens the start menu and shows itself pressed
  snip      Snip captures the hidden screen to the sandbox folder; the picture reaches the
            clipboard history
  events    Event Viewer watcher: a Critical journal line reaches
            its state file (recent list), its tray icon and the Action Center
  frames    xfwm4 draws windows with the shell's frame theme (NFUA)
Input is mouse only (xdotool mousemove / click on the private screen); no keys are sent.
"""
import glob
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

W, C, TOKEN = os.environ["W"], os.environ["C"], os.environ["TOKEN"]
REALC = os.environ.get("REALC", C)
HOME = os.environ["HOME"]
DISPLAY = os.environ.get("DISPLAY")
assert DISPLAY not in (None, "", ":0", ":0.0") and HOME == os.path.join(W, "home"), "not in the sandbox"
assert os.environ.get("XDG_RUNTIME_DIR") == os.path.join(W, "run")
HERE = os.path.dirname(os.path.realpath(__file__))
PY = "/usr/bin/python3"
XDO = "/usr/bin/xdotool"
EXPLORER = os.path.join(C, "nfua-explorer", "run.py")
TWINCMD = os.path.join(C, "twincmd", "twincmd.py")
RUN = os.environ["XDG_RUNTIME_DIR"]
UID = os.getuid()
SECTIONS = ["notify", "tray", "windows", "clipboard", "search", "explorer", "desktop", "start", "snip",
            "events", "frames"]
ONLY = [a for a in sys.argv[1:] if a in SECTIONS] or SECTIONS
procs, untested = {}, []
n_pass = n_fail = 0


# ------------------------------------------------------------------ helpers
def sh(*argv, timeout=20, env=None, text_in=None):
    try:
        r = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=timeout, env=env,
                           input=text_in)
        return r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return ""


def spawn(name, *argv, env=None):
    out = open(os.path.join(W, "logs", "out-%s.txt" % name), "a")
    p = subprocess.Popen([str(a) for a in argv], stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         env=env, start_new_session=True)
    procs[name] = p
    return p


def wait(cond, timeout=10.0, step=0.15):
    end = time.time() + timeout
    v = None
    while True:
        try:
            v = cond()
        except Exception:                       # the app is not answering yet
            v = None
        if v or time.time() >= end:
            return v
        time.sleep(step)


def snapshot_dirs():
    """Projects that run from a commit snapshot in this test (../snapshot.py wrote the list)."""
    try:
        with open(os.path.join(C, ".snapshots")) as f:
            return [l.split("\t")[0] for l in f if l.strip()]
    except OSError:
        return []


strays = {}                 # command line -> project: sandbox programs seen running from a working tree


def watch_strays(stop):
    """While the test runs: no program of this sandbox may run a file of a project's WORKING
    tree when that project is tested from its commit snapshot."""
    import psutil
    roots = [(d, os.path.join(REALC, d) + os.sep) for d in snapshot_dirs()]
    home = os.environ["HOME"]
    while roots and not stop.wait(0.7):
        for p in psutil.process_iter(["cmdline"]):
            line = " ".join(p.info["cmdline"] or [])
            for d, root in roots:
                if root in line and line not in strays:
                    try:
                        if p.environ().get("HOME") == home:
                            strays[line] = d
                    except psutil.Error:
                        pass


def check(name, ok, why=""):
    """PASS/FAIL line; `why` says what was seen (shown on FAIL, short form on PASS)."""
    global n_pass, n_fail
    ok = bool(ok)
    n_pass += ok
    n_fail += not ok
    why = " ".join(str(why).split())[:300]
    line = "%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % why if why else "")
    print(line, flush=True)
    with open(os.path.join(W, "results"), "a") as f:
        f.write(line + "\n")
    return ok


def not_tested(what, why):
    untested.append((what, why))


def log_tail(name, n=3):
    try:
        with open(os.path.join(W, "logs", "out-%s.txt" % name), errors="replace") as f:
            return " | ".join(f.read().strip().splitlines()[-n:])
    except OSError:
        return ""


def owner_pid(bus_name):
    out = sh("busctl", "--user", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
             "GetConnectionUnixProcessID", "s", bus_name)
    return int(out.split()[1]) if out.startswith("u ") else None


def cmdline(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace").strip()
    except (OSError, TypeError):
        return ""


def windows():
    """[{id, title, cls, pid}] of the managed windows on the private screen."""
    out = []
    ids = re.findall(r"0x[0-9a-f]+", sh("xprop", "-root", "_NET_CLIENT_LIST"))
    for wid in ids:
        info = sh("xprop", "-id", wid, "_NET_WM_NAME", "WM_NAME", "WM_CLASS", "_NET_WM_PID")
        title = re.search(r'_NET_WM_NAME\(UTF8_STRING\) = "(.*)"', info) or re.search(r'WM_NAME\(\w+\) = "(.*)"', info)
        cls = re.search(r'WM_CLASS\(STRING\) = (.*)', info)
        pid = re.search(r"_NET_WM_PID\(CARDINAL\) = (\d+)", info)
        out.append({"id": wid, "title": title.group(1) if title else "", "cls": cls.group(1) if cls else "",
                    "pid": int(pid.group(1)) if pid else None})
    return out


def find_window(title_part=None, cls_part=None):
    for w in windows():
        if (title_part is None or title_part.lower() in w["title"].lower()) and \
                (cls_part is None or cls_part.lower() in w["cls"].lower()):
            return w
    return None


def close_window(w):
    if w:
        subprocess.run([XDO, "windowclose", str(int(w["id"], 16))], capture_output=True)


def click(x, y, button=1, double=False):
    subprocess.run([XDO, "mousemove", str(int(x)), str(int(y))], capture_output=True)
    time.sleep(0.15)
    args = [XDO, "click"] + (["--repeat", "2", "--delay", "80"] if double else []) + [str(button)]
    subprocess.run(args, capture_output=True)


def titles():
    return [w["title"] for w in windows()]


# ------------------------------------------------------------------ the apps (started on demand)
def taskbar_state():
    out = sh(PY, os.path.join(C, "nfua-taskbar", "taskbar.py"), "--status")
    return json.loads(out) if out.startswith("{") else None


def ac_stats():
    out = sh(PY, os.path.join(C, "nfua-actioncenter", "run.py"), "--stats")
    return json.loads(out) if out.startswith("{") else None


def clip_stats():
    out = sh(PY, os.path.join(C, "nfua-clipboard", "run.py"), "--stats")
    return json.loads(out) if out.startswith("{") else None


def clip_history():
    return sh("gdbus", "call", "--session", "--dest", "net.local.Clipboard", "--object-path", "/Clipboard",
              "--method", "net.local.Clipboard.History")


def flyout(cmd):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    try:
        paths = [os.path.join(RUN, "%s-flyout-%d.sock" % (n, UID)) for n in ("nfua-search", "win10search")]
        s.connect(next((p for p in paths if os.path.exists(p)), paths[0]))     # new name, old one before Search's wave 1
        s.sendall((cmd + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    finally:
        s.close()
    text = data.decode(errors="replace").strip()
    return json.loads(text[3:]) if text.startswith("OK {") else text


def searchd(*args):
    return sh(PY, os.path.join(C, "nfua-search", "searchd.py"), *args, timeout=30)


started = {}


def need(app):
    """Start an app once; returns True when it came up (the check is printed the first time)."""
    if app not in started:
        started[app] = STARTERS[app]()
    return started[app]


START_LIMIT = 40        # seconds an app may take to come up on a busy machine (waits end as soon as it is up)


def start_actioncenter():
    p = spawn("actioncenter", PY, os.path.join(C, "nfua-actioncenter", "run.py"), "--daemon")
    st = wait(ac_stats, START_LIMIT)
    own = wait(lambda: owner_pid("org.freedesktop.Notifications"), START_LIMIT)
    return check("Action Center starts and is the notification server on the private bus",
                 st and own == p.pid, "notifications owned by pid %s = %s; daemon pid %s; %s"
                 % (own, cmdline(own)[:60], p.pid, "" if st else log_tail("actioncenter")))


def start_taskbar():
    p = spawn("taskbar", PY, os.path.join(C, "nfua-taskbar", "taskbar.py"))
    st = wait(lambda: (taskbar_state() or {}).get("rect"), START_LIMIT)
    own = wait(lambda: owner_pid("org.kde.StatusNotifierWatcher"), START_LIMIT)
    err = (taskbar_state() or {}).get("config_error")
    return check("Taskbar starts, shows its bar and serves the tray protocol",
                 st and own == p.pid and not err, "bar %s; tray watcher pid %s (taskbar %s); config error %s; %s"
                 % (st, own, p.pid, err, "" if st else log_tail("taskbar")))


def start_clipboard():
    p = spawn("clipboard", PY, os.path.join(C, "nfua-clipboard", "run.py"), "--daemon")
    st = wait(clip_stats, START_LIMIT)
    own = wait(lambda: owner_pid("net.local.Clipboard"), START_LIMIT)
    return check("Clipboard history starts and offers its D-Bus service", st and own == p.pid,
                 "service pid %s, daemon pid %s; %s" % (own, p.pid, "" if st else log_tail("clipboard")))


def start_searchd():
    spawn("searchd", PY, os.path.join(C, "nfua-search", "searchd.py"))
    up = wait(lambda: "pong" in searchd("ping").lower() or searchd("ping"), START_LIMIT)
    searchd("rescan")
    def indexed():
        st = json.loads(searchd("status") or "{}")
        return (st.get("stats") or {}).get("entries", 0) >= 4 and st
    st = wait(indexed, 90, 0.5)
    if st:
        why = "entries %s" % st["stats"]["entries"]
    else:                                         # say what the indexer itself reports
        try:
            last = json.loads(searchd("status") or "{}")
        except ValueError:
            last = {}
        ix = last.get("indexer") or {}
        why = "after 90 s: entries %s, indexer state %r, paused %r, jobs %s; %s" % (
            (last.get("stats") or {}).get("entries"), ix.get("state"), ix.get("paused"), ix.get("jobs"), log_tail("searchd"))
    return check("Search service starts fenced to the sandbox and indexes it", up and st, why)


def start_flyout():
    if not need("searchd"):
        return False
    spawn("flyout", PY, os.path.join(C, "nfua-search", "run.py"), "--daemon")
    st = wait(lambda: isinstance(flyout("STATS"), dict), START_LIMIT)
    return check("Search flyout starts", st, "" if st else log_tail("flyout"))


def explorer_answers():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    try:
        s.connect(os.environ.get("NFUA_EXPLORER_SERVER") or os.environ["WIN10EXPLORER_SERVER"])
        return True
    except OSError:
        return False
    finally:
        s.close()


def start_explorer():
    if not explorer_answers():                   # fmproxy may have started it already
        spawn("explorer", PY, os.path.join(C, "nfua-explorer", "run.py"), "--background")
    up = wait(explorer_answers, START_LIMIT)
    return check("Explorer is running in the background (private socket)", up, "" if up else log_tail("explorer"))


def desktop_state():
    out = sh(PY, os.path.join(C, "nfua-desktop", "desktop.py"), "--status")
    return json.loads(out) if out.startswith("{") else None


def start_desktop():
    spawn("desktop", PY, os.path.join(C, "nfua-desktop", "desktop.py"))
    st = wait(lambda: (desktop_state() or {}).get("items"), START_LIMIT)
    return check("Desktop starts and shows icons", st, "%d icons" % len(st) if st else log_tail("desktop"))


def start_startmenu():
    spawn("startmenu", PY, os.path.join(C, "nfua-startmenu", "nfua-startmenu.py"), "--daemon")
    sock = os.path.join(RUN, "nfua-startmenu%s.0.sock" % DISPLAY.replace(":", "_"))
    # nfua-startmenu_<display>.0.sock since its wave 1; win7startmenu* before
    up = wait(lambda: glob.glob(os.path.join(RUN, "nfua-startmenu*.sock")) or glob.glob(os.path.join(RUN, "win7startmenu*.sock")),
              START_LIMIT)
    return check("Start menu starts hidden", up, "socket %s; %s" % (up or sock, "" if up else log_tail("startmenu")))


def start_snip():
    spawn("snip", PY, os.path.join(C, "snip", "snip.py"), "--daemon")
    def ready():
        with open(os.environ["SNIP_LOG"]) as f:
            return "daemon ready" in f.read()
    up = wait(ready, START_LIMIT)
    return check("Snip daemon starts", up, "" if up else log_tail("snip"))


EV_DATA = os.environ.get("NFUA_EVENTVIEWER_DATA") or os.environ.get("WIN10EVENTVIEWER_DATA", "")   # renamed in its 2b


def start_watcher():
    spawn("watcher", PY, os.path.join(C, "nfua-eventviewer", "watcher.py"))
    up = wait(lambda: os.path.exists(os.path.join(EV_DATA, "watcher.lock")), START_LIMIT)
    time.sleep(2.5)                              # it reads the journal's tail first ("caught up")
    return check("Event Viewer watcher starts with a private data folder", up, "" if up else log_tail("watcher"))


def start_taskmgr():
    spawn("taskmgr", real_bin("nfua-taskmgr"), "--hidden")
    def st():
        out = sh(real_bin("nfua-taskmgr"), "--status")
        try:                                      # not running = JSON with "running": false
            data = json.loads(out)
        except ValueError:
            return None
        return data if data.get("running") is not False and data.get("pid") else None
    s = wait(st, START_LIMIT)
    return check("Task Manager starts in the background (private instance)", s and s.get("pid") == procs["taskmgr"].pid,
                 "status %s" % s)


STARTERS = {"actioncenter": start_actioncenter, "taskbar": start_taskbar, "clipboard": start_clipboard,
            "searchd": start_searchd, "flyout": start_flyout, "explorer": start_explorer,
            "desktop": start_desktop, "startmenu": start_startmenu, "snip": start_snip,
            "watcher": start_watcher, "taskmgr": start_taskmgr}


# ------------------------------------------------------------------ sections
def real_bin(name):
    """REAL_HOME/.local/bin/<name> (nfua-*), or its old win10* link while only that one exists."""
    d = os.path.join(os.environ["REAL_HOME"], ".local", "bin")
    new, old = os.path.join(d, name), os.path.join(d, "win10" + name[len("nfua-"):])
    return new if os.path.exists(new) or not os.path.exists(old) else old

def is_explorer(pid):
    """The window's process runs the Explorer (its folder is nfua-explorer since the switch, win10explorer before)."""
    c = cmdline(pid).lower()
    return "nfua-explorer" in c or "win10explorer" in c


def sec_notify():
    if not need("actioncenter"):
        return
    before = ac_stats()
    title = "shell test %s" % TOKEN
    subprocess.run(["notify-send", "-a", "ShellTest", title, "body of the test notification"], capture_output=True)
    st = wait(lambda: (lambda s: s if s and s["entries"] > before["entries"] else None)(ac_stats()), 8)
    def stored():
        with open(os.path.join(os.environ["NFUA_AC_DATA"], "history.json")) as f:
            return title in f.read()
    check("notify-send arrives in the Action Center", st and wait(stored, 5),
          "entries %s → %s" % (before["entries"], st["entries"] if st else "no change"))
    toast = wait(lambda: (lambda s: s if s and s.get("toasts") else None)(ac_stats()), 4)
    check("its pop-up (toast) shows on the screen", toast, "toasts %s at %s" % (
        (toast or {}).get("toasts"), (toast or {}).get("toast_geom")) if toast else "no toast in the Action Center's state")
    if need("taskbar"):
        unseen = (ac_stats() or {}).get("unseen")
        tb = wait(lambda: (lambda s: s if s and s.get("actioncenter", {}).get("unseen") == unseen and unseen else None)(taskbar_state()), 6)
        check("taskbar's Action Center button shows the unread count", tb,
              "Action Center says %s unseen, taskbar shows %s" % (unseen, ((taskbar_state() or {}).get("actioncenter"))))


def sec_tray():
    if not need("taskbar"):
        return
    item = "shelltest-%s" % TOKEN
    p = spawn("fakesni", PY, os.path.join(HERE, "fake_sni.py"), item, "Shell test icon")
    def shown():
        t = (taskbar_state() or {}).get("tray", {})
        return item in t.get("shown", []) + t.get("hidden", []) and t
    t = wait(shown, 10)
    check("a tray item registers and appears in the taskbar tray", t,
          "shown %s hidden %s" % (t["shown"], t["hidden"]) if t else "not in the tray; " + log_tail("fakesni"))
    if t:
        check("its icon has a place on the bar", item in t.get("icons", {}), "icon rect %s" % t.get("icons", {}).get(item))
    p.terminate()
    gone = wait(lambda: (lambda t: item not in t.get("shown", []) + t.get("hidden", []))((taskbar_state() or {"tray": {"shown": [item]}})["tray"]), 8)
    check("the icon leaves the tray when its program exits", gone)


def task_titles():
    st = taskbar_state() or {}
    return [w["title"] for b in st.get("tasks", {}).get("buttons", []) for w in b["windows"]]


def sec_windows():
    if not need("taskbar"):
        return
    note = os.path.join(HOME, "Documents", "shellnote%s.txt" % TOKEN)
    spawn("notepad", PY, os.path.join(C, "nfua-notepad", "notepad.py"), note)
    name = os.path.basename(note)
    on = wait(lambda: [t for t in task_titles() if name in t], 12)
    check("a Notepad window gets a taskbar button", on, "taskbar windows: %s" % (on or task_titles()))
    close_window(find_window(name))
    off = wait(lambda: not [t for t in task_titles() if name in t], 8)
    check("the button goes when Notepad closes", off, "" if off else "still: %s" % task_titles())
    if need("taskmgr"):
        tm = real_bin("nfua-taskmgr")
        subprocess.run([tm, "--show"], capture_output=True, timeout=10)
        on = wait(lambda: [t for t in task_titles() if "Task Manager" in t], 10)
        check("the Task Manager window gets a taskbar button", on, "taskbar windows: %s" % (on or task_titles()))
        subprocess.run([tm, "--hide"], capture_output=True, timeout=10)
        off = wait(lambda: not [t for t in task_titles() if "Task Manager" in t], 8)
        check("the button goes when Task Manager hides to the background", off, "" if off else "still: %s" % task_titles())


def sec_clipboard():
    if not need("clipboard"):
        return
    text = "copied by an app %s" % TOKEN
    spawn("copier", PY, os.path.join(HERE, "clip_helper.py"), "set", text, "4")
    got = wait(lambda: text in clip_history(), 8)
    check("a copy made by another program lands in the clipboard history", got, clip_history()[:120])
    time.sleep(4.2)                              # the copying program has quit now
    kept = sh(PY, os.path.join(HERE, "clip_helper.py"), "get")
    check("the text is still on the clipboard after that program quit (history daemon keeps it)", kept == text,
          "clipboard now: %r" % kept[:80])
    text2 = "set over D-Bus %s" % TOKEN
    sh("gdbus", "call", "--session", "--dest", "net.local.Clipboard", "--object-path", "/Clipboard",
       "--method", "net.local.Clipboard.SetText", text2)
    got2 = wait(lambda: sh(PY, os.path.join(HERE, "clip_helper.py"), "get") == text2, 6)
    check("SetText over D-Bus reaches other programs' paste", got2)
    if need("taskbar"):
        def icon():
            t = (taskbar_state() or {}).get("tray", {})
            return bool({"nfua-clipboard", "win10clipboard"} & set(t.get("shown", []) + t.get("hidden", [])))   # new id; old one before its wave 1
        check("the clipboard's own tray icon is in the taskbar tray", wait(icon, 10),
              "tray: %s" % (taskbar_state() or {}).get("tray", {}).get("shown"))
    not_tested("clipboard history records a copy made INSIDE Notepad (Ctrl+C)",
               "needs key presses; the test sends no keys (rule). A plain X program does the copy instead")


def flyout_open(text, want_title, label):
    """Type `text` into the flyout (its QUERY command), click the first result row."""
    flyout("QUERY " + text)
    def row():
        st = flyout("STATS")
        if not isinstance(st, dict) or not st.get("visible"):
            return None
        names = [i.get("name") or "" for i in st.get("items", [])]
        rows = [h for h in st.get("hits", []) if h[0] == "row"]
        return (st, rows) if rows and any(text in n for n in names) else None
    got = wait(row, 10)
    if not check("%s: the flyout lists it" % label, got, "" if got else "flyout state: %s" % str(flyout("STATS"))[:200]):
        flyout("HIDE")
        return
    st, rows = got
    idx = next((i for i, it in enumerate([i for i in st["items"] if i.get("type")]) if text in (it.get("name") or "")), 0)
    target = next((h for h in rows if h[1] == idx), rows[0])
    for h in rows:                               # the row whose item is ours
        pass
    gx, gy = st["geometry"][0], st["geometry"][1]
    scale = st.get("scale") or 1
    _, _, x, y, w, h = target
    click((gx + x + w / 3) * scale, (gy + y + h / 2) * scale)
    win = wait(lambda: find_window(want_title), 12)
    st2 = flyout("STATS")
    check("%s: clicking the result opens it in the right app" % label, win,
          "window %r" % win["title"] if win else "no window with %r; windows: %s; flyout launched %s" % (
              want_title, titles(), (st2.get("launched") if isinstance(st2, dict) else st2)))
    if isinstance(st2, dict) and st2.get("visible"):
        flyout("HIDE")
    return win


def sec_search():
    if not need("flyout"):
        return
    note = "shellnote%s" % TOKEN
    out = searchd("search", note)
    check("searchd answers a query with the sandbox file", note in out, out[:160].replace("\n", " "))
    need("taskbar")
    win = flyout_open(note, note + ".txt", "text file")
    if win:
        check("… and that window is Notepad", "notepad" in cmdline(win["pid"]).lower(), cmdline(win["pid"])[:80])
        close_window(win)
    pic = "shellpic%s" % TOKEN
    win = flyout_open(pic, pic, "picture")
    if win:
        check("… and that window is the Photo Viewer", "photoviewer" in cmdline(win["pid"]).lower(), cmdline(win["pid"])[:80])
        close_window(win)
    folder = "shellfolder%s" % TOKEN
    win = flyout_open(folder, folder, "folder")
    if win:
        check("… and that window is the Explorer", is_explorer(win["pid"]), cmdline(win["pid"])[:80])
        close_window(win)


def sec_explorer():
    folder = os.path.join(HOME, "Documents", "shellfolder%s" % TOKEN)
    uri = "file://" + os.path.join(folder, "inside.txt")
    out = sh("gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
             "--object-path", "/org/freedesktop/FileManager1",
             "--method", "org.freedesktop.FileManager1.ShowItems", "['%s']" % uri, "", timeout=30)
    own = owner_pid("org.freedesktop.FileManager1")
    check("FileManager1 on the private bus is the Explorer's fmproxy (started by D-Bus activation)",
          own and "fmproxy.py" in cmdline(own), "owner: %s; call answered %r" % (cmdline(own)[:70] or "nobody", out[:60]))
    win = wait(lambda: find_window(os.path.basename(folder)), 15)
    check('"Show in folder" (ShowItems) opens that folder in the Explorer', win and is_explorer(win["pid"]),
          "window %r of %s" % (win["title"], cmdline(win["pid"])[:60]) if win else "no window; windows: %s" % titles())
    inside = os.path.join(folder, "inside.txt")

    def selected():
        for w in explorer_status().get("windows", []):
            if w.get("path") == folder and inside in (w.get("selection") or []):
                return w
    got = wait(selected, 8)
    seen = [(w.get("path"), w.get("selection")) for w in explorer_status().get("windows", [])]
    check("ShowItems also selects the file in that folder (Explorer --status)", got,
          "selection: %s" % got["selection"] if got else "windows: %s" % str(seen)[:150])
    close_window(win)
    sec_transfer()


def explorer_status():
    try:
        return json.loads(sh(PY, EXPLORER, "--status") or "{}")
    except ValueError:
        return {}


def hook(app, *args):
    """Run a copy / cut / paste command of the sandbox Explorer or Twin Commander: (exit code, output)."""
    argv = [PY, EXPLORER if app == "explorer" else TWINCMD] + [str(a) for a in args]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (subprocess.TimeoutExpired, OSError) as e:
        return None, str(e)


def twincmd_status():
    try:
        return json.loads(sh(PY, TWINCMD, "--status") or "{}")
    except ValueError:
        return {}


def start_twincmd():
    assert os.environ["TWINCMD_INSTANCE"].startswith(W) and os.environ["TWINCMD_HOOK_ROOT"] == W
    spawn("twincmd", PY, TWINCMD, os.path.join(HOME, "Documents"))
    up = wait(lambda: twincmd_status().get("running"), 20)
    return check("Twin Commander is running (private socket, single-window mode)", up,
                 "" if up else "status: %s; %s" % (twincmd_status(), log_tail("twincmd")))


def sec_transfer():
    """Explorer <-> Twin Commander through the X clipboard, by their own fenced copy / cut / paste
    commands (the same code as Ctrl+C / Ctrl+X / Ctrl+V in each app). No keys."""
    base = os.path.join(HOME, "Documents", "xfer%s" % TOKEN)
    to_tc, to_ex = os.path.join(base, "from-explorer"), os.path.join(base, "from-tc")
    assert base.startswith(W + os.sep) and os.path.isdir(to_tc) and os.path.isdir(to_ex)
    if not need("explorer") or not need("twincmd"):
        return
    # both must refuse a path outside the sandbox before anything else is tried
    outside = "/etc/hostname"
    rc1, o1 = hook("explorer", "--copy", outside)
    rc2, o2 = hook("twincmd", "--copy", outside)
    fenced = rc1 not in (0, None) and rc2 not in (0, None)
    check("both apps refuse copy commands for a path outside the sandbox", fenced,
          "Explorer: %s %r; Twin Commander: %s %r" % (rc1, o1[:50], rc2, o2[:50]))
    if not fenced:
        return

    def move(src_app, verb, name, dst_app, dest, label):
        src = os.path.join(base, name)
        rc_a, out_a = hook(src_app, "--" + verb, src)
        rc_b, out_b = hook(dst_app, "--paste", dest) if rc_a == 0 else (None, "not tried")
        target = os.path.join(dest, name)
        want_src = verb == "copy"
        ok = rc_a == 0 and rc_b == 0 and wait(
            lambda: os.path.isfile(target) and os.path.exists(src) == want_src, 10)
        text = ""
        if ok:
            with open(target) as f:
                text = f.read()
        check(label, ok and TOKEN in text,
              "%s arrived%s" % (name, ", original kept" if want_src else ", original gone") if ok else
              "%s: %s %r; paste: %s %r; target there: %s, original there: %s" % (
                  verb, rc_a, out_a[:60], rc_b, out_b[:60], os.path.exists(target), os.path.exists(src)))

    move("explorer", "copy", "a.txt", "twincmd", to_tc, "a file copied in the Explorer pastes in Twin Commander")
    move("explorer", "cut", "b.txt", "twincmd", to_tc, "a file cut in the Explorer moves by a paste in Twin Commander")
    move("twincmd", "copy", "c.txt", "explorer", to_ex, "a file copied in Twin Commander pastes in the Explorer")
    move("twincmd", "cut", "d.txt", "explorer", to_ex, "a file cut in Twin Commander moves by a paste in the Explorer")
    jobs = wait(lambda: not explorer_status().get("jobs") and not twincmd_status().get("file_jobs"), 10)
    check("no file job is left running in either app", jobs,
          "" if jobs else "Explorer jobs %s, Twin Commander %s" % (explorer_status().get("jobs"), twincmd_status().get("file_jobs")))
    # stop it again: its window would cover the desktop icons the next section clicks.
    # (xdotool windowclose destroys the window without a close request, so the app would stay.)
    p = procs["twincmd"]
    os.killpg(p.pid, signal.SIGTERM)
    gone = wait(lambda: p.poll() is not None, 10)
    check("Twin Commander stops and its window is gone", gone and not find_window("Total Commander"),
          "" if gone else "still running after SIGTERM; windows: %s" % titles())
    if gone:
        del procs["twincmd"], started["twincmd"]


STARTERS["twincmd"] = start_twincmd


def sec_desktop():
    if not (need("explorer") and need("desktop")):
        return
    st = desktop_state()
    pc = next((i for i in st["items"] if i.get("label") == "This PC"), None)
    if not check("the desktop shows a This PC icon", pc, "icons: %s" % [i.get("label") for i in st["items"]][:12]):
        return
    scale = st.get("scale") or 1
    f = pc.get("frame") or [pc["x"], pc["y"], 60, 60]
    win0 = st.get("window") or [0, 0]
    x, y = f[0] + f[2] / 2, f[1] + f[3] / 3
    click(x * scale, y * scale, double=True)
    win = wait(lambda: find_window("This PC", "explorer") or find_window("This PC"), 15)
    check("double-click on This PC opens This PC in the Explorer", win and is_explorer(win["pid"]),
          "window %r of %s" % (win["title"], cmdline(win["pid"])[:60]) if win else
          "no This PC window after clicking (%d, %d); windows: %s" % (x * scale, y * scale, titles()))
    close_window(win)


def sec_start():
    if not (need("taskbar") and need("startmenu")):
        return
    st = taskbar_state()
    r = st["parts"].get("start")
    if not check("the taskbar has a Start button", r, "parts: %s" % list(st["parts"])):
        return
    click(r[0] + r[2] / 2, r[1] + r[3] / 2)
    state_file = os.environ["NFUA_STARTMENU_STATE_FILE"]
    def opened():
        with open(state_file) as f:
            return f.read().strip() == "open"
    o = wait(opened, 10)
    check("clicking Start opens the start menu", o, "state file: %s" % (open(state_file).read().strip() if os.path.exists(state_file) else "missing"))
    pressed = wait(lambda: (taskbar_state() or {}).get("start", {}).get("menu_open"), 6)
    check("the Start button shows pressed while the menu is open", pressed, "taskbar start: %s" % (taskbar_state() or {}).get("start"))
    click(r[0] + r[2] / 2, r[1] + r[3] / 2)
    closed = wait(lambda: open(state_file).read().strip() == "closed" and not (taskbar_state() or {}).get("start", {}).get("menu_open"), 10)
    check("clicking Start again closes it and releases the button", closed,
          "state file %s, taskbar %s" % (open(state_file).read().strip() if os.path.exists(state_file) else "missing",
                                         (taskbar_state() or {}).get("start")))


def snip_overlay():
    for wid in sh(XDO, "search", "--onlyvisible", "--class", "snip").split():
        g = sh(XDO, "getwindowgeometry", wid)
        if "Geometry:" in g and int(g.split("Geometry:")[1].split()[0].split("x")[0]) >= 3800:
            return True
    return False


def sec_snip():
    if not need("snip"):
        return
    clip = need("clipboard")
    items_before = (clip_stats() or {}).get("items") if clip else None
    out_dir = os.environ["SNIP_DIR"]
    before = set(os.listdir(out_dir))
    spawn("snip-press", PY, os.path.join(C, "snip", "snip.py"))          # what the Print key runs
    up = wait(snip_overlay, 8)
    if not check("Print (the snip command) shows the overlay through the resident Snip", up, log_tail("snip-press")):
        return
    subprocess.run([XDO, "mousemove", "1900", "1000"], capture_output=True)
    time.sleep(0.2)
    subprocess.run([XDO, "mousedown", "2"], capture_output=True)       # middle click = whole screen
    time.sleep(0.06)
    subprocess.run([XDO, "mouseup", "2"], capture_output=True)
    new = wait(lambda: sorted(set(os.listdir(out_dir)) - before), 8)
    size = ""
    if new:
        time.sleep(0.3)
        size = sh(PY, "-c", "import sys\nfrom PyQt6.QtGui import QImage\ni=QImage(sys.argv[1]);print(i.width(),i.height())",
                  os.path.join(out_dir, new[0]), env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    check("Snip saves the whole hidden screen to the sandbox Screenshots folder", new and size == "3840 2160",
          "file %s, size %s" % (new[0] if new else "none", size or "?"))
    if clip:
        more = wait(lambda: (clip_stats() or {}).get("items", 0) > items_before, 8)
        check("the snip lands in the clipboard history", more, "history items %s → %s" % (items_before, (clip_stats() or {}).get("items")))


def watcher_recent():
    """the watcher's recent list from its state file (the inbox is retired since 2026-11-15)"""
    try:
        with open(os.path.join(EV_DATA, "watcher-state.json")) as f:
            return json.load(f).get("recent", [])
    except (OSError, ValueError):
        return []


def sec_events():
    if not need("watcher"):
        return
    ac = need("actioncenter")
    tb = need("taskbar")
    ac_before = (ac_stats() or {}).get("entries") if ac else None
    tag = "eventviewer-selftest-%s" % TOKEN
    subprocess.run(["logger", "-t", tag, "-p", "user.crit", "whole-shell test critical event (please ignore)"])
    got = wait(lambda: [e for e in watcher_recent() if e.get("source") == tag], 15)
    check("the watcher sees a Critical journal line (its state file lists it)", got,
          "recent: %s" % ([e.get("source") for e in watcher_recent()[:5]] or log_tail("watcher")))
    if tb:
        def icon():
            t = (taskbar_state() or {}).get("tray", {})
            seen = t.get("shown", []) + t.get("hidden", [])
            return "nfua-eventviewer-watcher" in seen or "win10eventviewer-watcher" in seen   # new name since its 2b
        check("the watcher's alert icon appears in the taskbar tray", wait(icon, 10),
              "tray: %s" % (taskbar_state() or {}).get("tray", {}).get("shown"))
    if ac:
        more = wait(lambda: (ac_stats() or {}).get("entries", 0) > ac_before, 10)
        check("the watcher's notification arrives in the Action Center", more,
              "entries %s → %s" % (ac_before, (ac_stats() or {}).get("entries")))
    # no real crash any more (2026-11-16): a test's core dump lands in the shared journal, where the user's
    # real Event Viewer watcher reports it as a critical error and other suites' journal counts change
    not_tested("Event Viewer sees a crashed program", "no test may make a real core dump (shared journal; "
               "the watcher's own suite covers crash events with stand-in journals)")


def sec_frames():
    theme = sh("xfconf-query", "-c", "xfwm4", "-p", "/general/theme")
    check("the private xfwm4 uses the shell's frame theme (NFUA / NFUA-Alt; Windows10-Toss before the rename)",
          theme in ("NFUA", "NFUA-Alt", "Windows10-Toss"), "theme: %r" % theme)
    title = "frame probe %s" % TOKEN
    p = spawn("probe", PY, os.path.join(HERE, "clip_helper.py"), "window", title, "15")
    win = wait(lambda: find_window(title), 10)
    ext = ""
    if win:
        ext = wait(lambda: re.findall(r"\d+", sh("xprop", "-id", win["id"], "_NET_FRAME_EXTENTS").split("=")[-1]), 5) or []
    check("a normal window gets that frame (2 px sides, 62 px title bar)", ext == ["2", "2", "62", "2"],
          "frame extents left,right,top,bottom = %s" % ",".join(ext) if ext else "no window / no extents")
    p.terminate()


# ------------------------------------------------------------------ run
def main():
    order = [("notify", sec_notify), ("tray", sec_tray), ("windows", sec_windows), ("clipboard", sec_clipboard),
             ("search", sec_search), ("explorer", sec_explorer), ("desktop", sec_desktop), ("start", sec_start),
             ("snip", sec_snip), ("events", sec_events), ("frames", sec_frames)]
    import threading
    global stop_watch
    stop_watch = threading.Event()
    threading.Thread(target=watch_strays, args=(stop_watch,), daemon=True).start()
    for name, fn in order:
        if name not in ONLY:
            continue
        print("-- %s --" % name, flush=True)
        try:
            fn()
        except Exception as e:                    # a broken section is a failure, not a crash of the test
            import traceback
            traceback.print_exc()
            check("section %s ran to its end" % name, False, "%s: %s" % (type(e).__name__, e))
    # every app we started must still be alive, and none may have logged a Python error
    print("-- afterwards --", flush=True)
    stop_watch.set()
    snaps = snapshot_dirs()
    if snaps:
        check("nothing ran from the working tree of a project tested from its commit (%s)" % ", ".join(snaps),
              not strays, "; ".join("%s: %s" % (d, l[:120]) for l, d in list(strays.items())[:3]))
    for name, p in procs.items():
        if name in STARTERS:
            alive = p.poll() is None or (name == "explorer" and explorer_answers())
            text = ""
            try:
                with open(os.path.join(W, "logs", "out-%s.txt" % name), errors="replace") as f:
                    text = f.read()
            except OSError:
                pass
            bad = re.findall(r"Traceback \(most recent call last\)|Fatal Python error|Segmentation fault", text)
            check("%s is still running and logged no error" % name, alive and not bad,
                  "" if alive and not bad else "exit code %s; %s" % (
                      p.poll(), (bad[0] + ": " + " | ".join(text.strip().splitlines()[-2:])) if bad else log_tail(name)))
    if untested:
        print("\nNOT TESTED (and why):")
        for what, why in untested:
            print("  - %s: %s" % (what, why))
    for name, p in procs.items():
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
