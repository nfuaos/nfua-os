#!/usr/bin/env python3
"""End to end, INSIDE nfua_hidden (tests/e2e.sh): hidden screen :100+, private bus with its own
runtime folder, throwaway HOME.

  * install.py writes the registration into the sandbox HOME (user folders only);
  * a document-portal stand-in owns org.freedesktop.portal.Documents on the private bus (the
    frontend refuses to start without one; the real one mounts FUSE) and logs every call;
  * the REAL /usr/libexec/xdg-desktop-portal starts on the private bus and must route
    FileChooser to nfua (D-Bus activation of run.py --serve, as for the user); the backend also
    owns the old bus name of the switch-over;
  * real clients ask for dialogs (the public D-Bus API, GTK3 with GTK_USE_PORTAL=1, zenity =
    GTK4, Chrome's <input type=file>), the dialog is answered with REAL keys on the hidden
    screen, and the client's result is checked;
  * timings request -> painted, cold and warm; Request.Close; two dialogs at once; idle quit;
    a crashed backend; --status; no leftovers.
Never the real portal, document portal or their units."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TESTS = os.path.join(HERE, "tests")
sys.path.insert(0, HERE)
import fdwire                                         # noqa: E402
fdwire.setup()
from nfua_common.testing.check import Checks          # noqa: E402  (PYTHONPATH from the harness)
from nfua_common.testing import keys, mouse           # noqa: E402

t = Checks("nfua-filedialog e2e")
W = os.environ["W"]
OUT = os.environ.get("E2E_OUT") or os.path.join(W, "e2e")
os.makedirs(OUT, exist_ok=True)
MARKS = os.environ["NFUA_FILEDIALOG_MARKS"]
HOME = os.environ["HOME"]
DISPLAY = os.environ["DISPLAY"]
assert DISPLAY not in (":0", ":0.0") and not os.environ["XDG_RUNTIME_DIR"].startswith("/run/user"), "not a hidden session"
DOCS = os.path.join(HOME, "Documents")
os.makedirs(os.path.join(DOCS, "Projects"), exist_ok=True)
for n in ("note1.txt", "note2.txt", "readme.md", "photo.png"):
    with open(os.path.join(DOCS, n), "w") as f:
        f.write("x")
for i in range(40):
    open(os.path.join(DOCS, "file%02d.dat" % i), "w").close()
PROCS = []


def sh(*argv, timeout=30, env=None):
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, env=env)


def spawn(argv, log=None, env=None):
    f = open(os.path.join(OUT, log), "ab") if log else subprocess.DEVNULL
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=f, text=True, env=env, start_new_session=True)
    PROCS.append(p)
    return p


def marks():
    try:
        with open(MARKS) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def wait(cond, sec=10.0, step=0.05):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return None


def wait_painted(n_before, sec=15.0):
    """The next "painted" mark after the first n_before marks: its window id."""
    m = wait(lambda: [x for x in marks()[n_before:] if x["ev"] == "painted"], sec)
    return m[0] if m else None


def backend_pid(bus_name="org.freedesktop.impl.portal.desktop.nfua"):
    r = sh("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
           "org.freedesktop.DBus.GetConnectionUnixProcessID", "string:" + bus_name)
    for w in r.stdout.split():
        if w.isdigit():
            return int(w)
    return None


def own(pid):
    try:
        env = open("/proc/%d/environ" % pid, "rb").read().split(b"\0")
        return ("DISPLAY=" + DISPLAY).encode() in env
    except OSError:
        return False


def stop_backend():
    pid = backend_pid()
    if pid and own(pid):
        os.kill(pid, signal.SIGTERM)
        wait(lambda: backend_pid() is None, 5)


def answer_with_keys(m, *steps):
    """Type into the dialog whose painted mark is m: steps are ("press", key) / ("type", text),
    ("box", None) = from now on the active window (a question the dialog opened)."""
    wid = int(m["wid"])
    if keys.active_window() != wid:
        from nfua_common import x11
        x11.activate(wid)
        wait(lambda: keys.active_window() == wid, 3)
    keys.target(wid)
    for kind, arg in steps:
        if kind == "box":
            keys.target(0)
            continue
        if kind == "press":
            keys.press(arg)
        elif kind == "type":
            keys.type_text(arg)
        elif kind == "sleep":
            time.sleep(arg)
        time.sleep(0.12)


def result_of(p, sec=20):
    try:
        out, _ = p.communicate(timeout=sec)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
    return out


def dbus_client(mode, extra=None):
    return spawn([sys.executable, os.path.join(TESTS, "portal_client.py"), mode, DOCS, json.dumps(extra or {})],
                 log="client.log")


def last_json(out):
    for line in reversed(out.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return None


def cleanup():
    for p in PROCS:
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
    for p in PROCS:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
    stop_backend()


def body():
    global m, c, res, n, out, st, pid, r, warm
    # ------------------------------------------------------------------ set-up
    r = sh(sys.executable, os.path.join(HERE, "install.py"), env=dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME))
    t.eq(r.returncode, 0, "install.py into the sandbox HOME", r.stderr[-300:])
    docs = spawn([sys.executable, os.path.join(TESTS, "docportal_standin.py"), os.path.join(W, "docs-mount"),
                  os.path.join(OUT, "docportal-calls.jsonl")], log="docportal.log")
    t.ok(wait(lambda: sh("gdbus", "introspect", "--session", "--dest", "org.freedesktop.portal.Documents",
                         "--object-path", "/org/freedesktop/portal/documents").returncode == 0, 10), "document portal stand-in up")
    # the real portal is NEVER D-Bus-activated here (the harness's refusing service file stays);
    # it and the permission store are started explicitly on the private bus and ended at the end
    r = sh("gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus",
           "--method", "org.freedesktop.DBus.StartServiceByName", "org.freedesktop.portal.Desktop", "0")
    t.ok(r.returncode != 0, "D-Bus activation of the desktop portal is refused in this session", r.stdout + r.stderr)
    spawn(["/usr/libexec/xdg-permission-store", "--replace"], log="permission-store.log")
    t.ok(wait(lambda: sh("gdbus", "introspect", "--session", "--dest", "org.freedesktop.impl.portal.PermissionStore",
                         "--object-path", "/org/freedesktop/impl/portal/PermissionStore").returncode == 0, 10),
         "permission store started explicitly")
    frontend = spawn(["/usr/libexec/xdg-desktop-portal", "-v", "-r"], log="portal.log")
    up = wait(lambda: sh("gdbus", "introspect", "--session", "--dest", "org.freedesktop.portal.Desktop",
                         "--object-path", "/org/freedesktop/portal/desktop").returncode == 0, 10)
    t.ok(up and frontend.poll() is None, "the real xdg-desktop-portal runs on the private bus")
    time.sleep(0.5)
    plog = open(os.path.join(OUT, "portal.log"), errors="replace").read()
    t.ok("Using nfua.portal for org.freedesktop.impl.portal.FileChooser" in plog,
         "the frontend picks nfua for FileChooser from the user-folder registration")

    # ------------------------------------------------------------------ Open: filters + choices, real keys
    n = len(marks())
    c = dbus_client("open", {"filters": [["Text", [[0, "*.txt"]]], ["Pictures", [[1, "image/png"]]]],
                             "current_filter": ["Text", [[0, "*.txt"]]],
                             "choices": [["enc", "Encoding", [["u", "UTF-8"], ["l", "Latin-1"]], "u"],
                                         ["ro", "Open read-only", [], "false"]], "accept_label": "_Pick"})
    m = wait_painted(n, 20)
    t.ok(m is not None, "Open (cold start): the dialog painted")
    if m:
        st = json.loads(sh(sys.executable, os.path.join(HERE, "run.py"), "--status").stdout)
        d = st.get("dialogs", [{}])[0] if st.get("dialogs") else {}
        t.eq((st.get("running"), d.get("mode"), d.get("folder"), sorted(d.get("rows", []))),
             (True, "open", DOCS, ["Projects", "note1.txt", "note2.txt"]),
             "--status: the open dialog, in Documents, Text filter applied")
        answer_with_keys(m, ("press", "alt+n"), ("type", "note2.txt"), ("press", "Return"))
    res = last_json(result_of(c))
    t.eq((res or {}).get("code"), 0, "Open: answered", res)
    t.eq((res or {}).get("uris"), ["file://" + DOCS + "/note2.txt"], "Open: the typed file came back to the app")
    t.eq((res or {}).get("choices"), [["enc", "u"], ["ro", "false"]], "Open: choices came back")
    t.eq((res or {}).get("current_filter"), ["Text", [[0, "*.txt"]]], "Open: current_filter came back")

    # ------------------------------------------------------------------ warm timings (Esc = cancel)
    warm = []
    for i in range(5):
        n = len(marks())
        c = dbus_client("open", {})
        m = wait_painted(n, 10)
        if m:
            answer_with_keys(m, ("press", "Escape"))
        res = last_json(result_of(c))
        ms = marks()[n:]
        req = next((x for x in ms if x["ev"] == "request"), None)
        if req and m:
            warm.append((m["t"] - req["t"]) * 1000)
        t.eq((res or {}).get("code"), 1, "warm %d: Esc answers cancel (1)" % (i + 1))
    t.ok(warm and max(warm) < 150, "warm dialogs paint in < 150 ms after the request", [round(x) for x in warm])

    # ------------------------------------------------------------------ Save As with the replace question
    n = len(marks())
    c = dbus_client("save", {"filters": [["Text", [[0, "*.txt"]]]], "current_name": "note1"})
    m = wait_painted(n, 10)
    if m:
        answer_with_keys(m, ("press", "Return"), ("sleep", 0.6))
        shot = os.path.join(OUT, "save-replace.png")
        subprocess.run([sys.executable, "-m", "nfua_common.testing.hidden", "--shot", shot], capture_output=True)
        answer_with_keys(m, ("box", None), ("press", "y"))
    res = last_json(result_of(c))
    t.eq(((res or {}).get("code"), (res or {}).get("uris")), (0, ["file://" + DOCS + "/note1.txt"]),
         "Save: Enter on an existing name -> replace question -> Y answers the file")
    t.ok(not os.path.exists(os.path.join(DOCS, "note1.txt.new")), "Save: no file written by the dialog")

    # ------------------------------------------------------------------ Select Folder: Enter with nothing typed
    n = len(marks())
    c = dbus_client("dir", {})
    m = wait_painted(n, 10)
    if m:
        answer_with_keys(m, ("press", "alt+n"), ("press", "Return"))
    res = last_json(result_of(c))
    t.eq(((res or {}).get("code"), (res or {}).get("uris")), (0, ["file://" + DOCS]), "Select Folder: the folder shown")

    # ------------------------------------------------------------------ Request.Close from the app
    n = len(marks())
    c = dbus_client("open", {"close_after_ms": 1200})
    m = wait_painted(n, 10)
    res = last_json(result_of(c))
    t.eq((res or {}).get("closed"), True, "the app closed its request")
    t.ok(wait(lambda: any(x["ev"] == "answer" and x.get("code") == 2 for x in marks()[n:]), 5),
         "Request.Close closes the dialog (answer 2)")

    # ------------------------------------------------------------------ two at once
    n = len(marks())
    c1, c2 = dbus_client("open", {}), dbus_client("save", {"current_name": "x.txt"})
    ok2 = wait(lambda: len([x for x in marks()[n:] if x["ev"] == "painted"]) >= 2, 15)
    st = json.loads(sh(sys.executable, os.path.join(HERE, "run.py"), "--status").stdout)
    t.eq(sorted(d["mode"] for d in st.get("dialogs", [])), ["open", "save"], "two dialogs open at once", st.get("dialogs"))
    for m in [x for x in marks()[n:] if x["ev"] == "painted"]:
        answer_with_keys(m, ("press", "Escape"))
    t.eq(sorted((last_json(result_of(c)) or {}).get("code") for c in (c1, c2)), [1, 1], "both cancelled independently")

    # ------------------------------------------------------------------ GTK3 (GTK_USE_PORTAL=1), zenity (GTK4), Chrome
    n = len(marks())
    c = spawn([sys.executable, os.path.join(TESTS, "gtk3_client.py"), DOCS], env=dict(os.environ, GTK_USE_PORTAL="1"), log="gtk3.log")
    m = wait_painted(n, 15)
    if m:
        answer_with_keys(m, ("press", "alt+n"), ("type", "readme.md"), ("press", "Return"))
    out = result_of(c)
    t.ok("file://" + DOCS + "/readme.md" in out, "GTK3 with GTK_USE_PORTAL=1 gets the file", out[-200:])

    n = len(marks())
    c = spawn(["zenity", "--file-selection", "--filename=" + DOCS + "/"], log="zenity.log")
    m = wait_painted(n, 15)
    if m:
        answer_with_keys(m, ("press", "alt+n"), ("type", "note2.txt"), ("press", "Return"))
    out = result_of(c)
    t.eq(out.strip(), DOCS + "/note2.txt", "zenity (GTK4, no GDK_DEBUG) gets the file")
    n = len(marks())
    c = spawn(["zenity", "--file-selection", "--directory", "--filename=" + DOCS + "/Projects/"], log="zenity.log")
    m = wait_painted(n, 15)
    if m:
        answer_with_keys(m, ("press", "alt+n"), ("press", "Return"))
    out = result_of(c)
    t.ok(out.strip() in (DOCS + "/Projects", DOCS), "zenity --directory: Select Folder answers a folder", out)

    # Qt apps: QFileDialog through the extracted qt6-xdgdesktopportal-platformtheme plugin
    qtp = os.environ.get("E2E_QT_PLUGIN_PATH", "") or "/usr/lib/x86_64-linux-gnu/qt6/plugins"   # installed package
    if qtp and os.path.exists(os.path.join(qtp, "platformthemes", "libqxdgdesktopportal.so")):
        os.makedirs(os.path.join(HOME, ".config", "qt6ct"), exist_ok=True)
        with open(os.path.join(HOME, ".config", "qt6ct", "qt6ct.conf"), "w") as f:
            f.write("[Appearance]\nstandard_dialogs=xdgdesktopportal\n")
        for theme, mode, steps, want in (
                ("xdgdesktopportal", "open", [("press", "alt+n"), ("type", "note1.txt"), ("press", "Return")],
                 {"path": DOCS + "/note1.txt", "filter": "Text files (*.txt)"}),
                ("qt6ct", "open", [("press", "alt+n"), ("type", "note2.txt"), ("press", "Return")],
                 {"path": DOCS + "/note2.txt"}),
                ("qt6ct", "save", [("press", "Return")], {"path": DOCS + "/qtsave.txt"}),
                ("qt6ct", "dir", [("press", "alt+n"), ("press", "Return")], {"path": DOCS})):
            env = dict(os.environ, QT_QPA_PLATFORMTHEME=theme, QT_PLUGIN_PATH=qtp, QT_QPA_PLATFORM="xcb")
            env.pop("QT_NO_XDG_DESKTOP_PORTAL", None)
            n = len(marks())
            c = spawn([sys.executable, os.path.join(TESTS, "qt_client.py"), mode, DOCS], env=env, log="qt.log")
            m = wait_painted(n, 15)
            t.ok(m is not None, "Qt (%s) %s: QFileDialog opens THIS dialog" % (theme, mode))
            if m:
                answer_with_keys(m, *steps)
            res = last_json(result_of(c)) or {}
            t.eq({k: res.get(k) for k in want}, want, "Qt (%s) %s: the app gets the answer" % (theme, mode), res)
    else:
        print("SKIP Qt cases: no E2E_QT_PLUGIN_PATH with libqxdgdesktopportal.so", flush=True)

    # Electron: a COPY of an Electron runtime (E2E_ELECTRON = its binary) running tests/electron_app
    eb = os.environ.get("E2E_ELECTRON", "")
    if eb and os.path.exists(eb):
        for mode, steps, check in (
                ("open", [("press", "alt+n"), ("type", "note2.txt"), ("press", "Return")],
                 lambda r: r.get("filePaths") == [DOCS + "/note2.txt"] and not r.get("canceled")),
                ("save", [("press", "Return")], lambda r: r.get("filePath") == DOCS + "/electron.txt"),
                ("dir", [("press", "alt+n"), ("press", "Return")], lambda r: r.get("filePaths") == [DOCS])):
            env = dict(os.environ, E2E_ELECTRON_MODE=mode, E2E_DOCS=DOCS)
            n = len(marks())
            c = spawn([eb, "--no-sandbox", "--disable-gpu", "--user-data-dir=" + os.path.join(HOME, "electron-profile")],
                      env=env, log="electron.log")
            m = wait_painted(n, 25)
            t.ok(m is not None, "Electron %s: dialog.show*Dialog opens THIS dialog" % mode)
            if m:
                answer_with_keys(m, *steps)
            out = result_of(c, 25)
            line = next((l[9:] for l in out.splitlines() if l.startswith("ELECTRON ")), "{}")
            res = json.loads(line)
            t.ok(check(res), "Electron %s: the app gets the answer" % mode, res)
    else:
        print("SKIP Electron cases: no E2E_ELECTRON runtime copy", flush=True)

    chrome = "/opt/google/chrome/chrome"
    if os.path.exists(chrome) and not os.environ.get("E2E_NO_CHROME"):
        page = os.path.join(HOME, "pick.html")
        with open(page, "w") as f:
            f.write('<html><body style="margin:0"><input id=f type=file style="position:fixed;left:0;top:0;'
                    'width:100vw;height:100vh;font-size:60px" onchange="document.title=\'GOT \'+this.files[0].name">'
                    '</body></html>')
        n = len(marks())
        cp = spawn([chrome, "--user-data-dir=" + os.path.join(HOME, "chrome-profile"), "--no-first-run",
                    "--no-default-browser-check", "--disable-gpu", "--window-position=0,0", "--window-size=1200,900",
                    "--app=file://" + page], log="chrome.log")
        time.sleep(6)
        mouse.click(600, 500)
        m = wait_painted(n, 15)
        t.ok(m is not None, "Chrome's <input type=file> opens THIS dialog")
        if m:
            # first a name that is not in Chrome's start folder: the classic "File not found" box;
            # does Chrome keep its request while the box has the focus?
            answer_with_keys(m, ("press", "alt+n"), ("type", "nosuch.png"), ("press", "Return"))
            time.sleep(3.5)
            closed = any(x["ev"] == "request_close" for x in marks()[n:])
            subprocess.run([sys.executable, "-m", "nfua_common.testing.hidden", "--shot",
                            os.path.join(OUT, "chrome-notfound.png")], capture_output=True)
            with open(os.path.join(OUT, "chrome-box.txt"), "w") as f:
                f.write("Chrome closed its request while the File not found box was open: %s\n" % closed)
            if not closed:
                answer_with_keys(m, ("box", None), ("press", "Return"))
                time.sleep(0.4)
                answer_with_keys(m, ("press", "alt+n"), ("press", "ctrl+a"), ("type", DOCS + "/photo.png"), ("press", "Return"))
            else:
                n = len(marks())
                mouse.click(600, 500)
                m = wait_painted(n, 15)
                if m:
                    answer_with_keys(m, ("press", "alt+n"), ("type", DOCS + "/photo.png"), ("press", "Return"))
            time.sleep(1.5)
            title = sh("xdotool", "search", "--name", "GOT photo.png").stdout.strip()
            t.ok(bool(title), "Chrome got photo.png (full path typed)")
        os.killpg(cp.pid, signal.SIGTERM)
        cp.wait(10)

    # ------------------------------------------------------------------ crash, re-activation, idle quit
    n = len(marks())
    c = dbus_client("open", {})
    m = wait_painted(n, 10)
    pid = backend_pid()
    if pid and own(pid):
        os.kill(pid, signal.SIGKILL)
    res = last_json(result_of(c, 15))
    t.ok(res is not None and res.get("code") != 0, "a killed backend: the app gets no file (error or cancel)", res)
    n = len(marks())
    c = dbus_client("open", {})
    m = wait_painted(n, 15)
    t.ok(m is not None and any(x["ev"] == "exec" for x in marks()[n:]), "the next request starts the backend again")
    if m:
        answer_with_keys(m, ("press", "Escape"))
    result_of(c)
    pid = backend_pid()
    t.ok(pid is not None and backend_pid("org.freedesktop.impl.portal.desktop.win10") is None,
         "H-29: the backend owns only the new bus name (the old one stays unowned)")
    r = sh(sys.executable, os.path.join(HERE, "run.py"), "--set", "idle_minutes", "1")
    t.eq(r.returncode, 0, "--set idle_minutes 1 on the running backend", r.stderr)
    st = json.loads(sh(sys.executable, os.path.join(HERE, "run.py"), "--status").stdout)
    t.ok(st.get("idle_quit_in_s") is not None and st["idle_quit_in_s"] <= 60, "idle quit armed after the last dialog", st.get("idle_quit_in_s"))
    t.ok(wait(lambda: backend_pid() is None, 75, 0.5), "the backend quits after 1 idle minute")

    # ------------------------------------------------------------------ timings, document portal, end
    ev = marks()
    cold = [x for x in ev if x["ev"] == "painted"]
    starts = [x for x in ev if x["ev"] == "exec"]
    reqs = [x for x in ev if x["ev"] == "request"]
    if starts and cold:
        first_req = reqs[0]
        first_paint = cold[0]
        asks = [x for x in ev if x.get("ev") == "ask"]
        cold_ms = (first_paint["t"] - asks[0]["t"]) * 1000 if asks else None
        with open(os.path.join(OUT, "timings.json"), "w") as f:
            json.dump({"cold_ask_to_painted_ms": cold_ms, "cold_request_to_painted_ms": (first_paint["t"] - first_req["t"]) * 1000,
                       "warm_request_to_painted_ms": warm}, f, indent=1)
        t.ok(cold_ms is not None and cold_ms < 600, "cold start: ask -> painted < 600 ms", cold_ms)
    calls = [json.loads(l)["call"] for l in open(os.path.join(OUT, "docportal-calls.jsonl"))]
    t.ok(all(c in ("started", "GetAll", "GetMountPoint", "Get") for c in calls), "the document portal was never asked to export a file", calls)


try:
    body()
finally:
    cleanup()
sys.exit(t.finish())
