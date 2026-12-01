#!/usr/bin/env python3
"""Pictures of every mode, INSIDE nfua_hidden (tests/shots.sh): the real portal frontend on the
private bus, dialogs asked through the public D-Bus API, each picture cropped to the dialog
with its window frame. argv: OUTDIR LOOK"""
import json, os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TESTS = os.path.join(HERE, "tests")
sys.path.insert(0, HERE)
import fdwire                                        # noqa: E402
fdwire.setup()
from nfua_common.testing import keys, mouse            # noqa: E402
from nfua_common import x11                            # noqa: E402
OUT, LOOK = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
MARKS = os.environ["NFUA_FILEDIALOG_MARKS"]
HOME = os.environ["HOME"]
DOCS = os.path.join(HOME, "Documents")
PROCS = []
for d in ("Projects", "Invoices 2026", "Photos"):
    os.makedirs(os.path.join(DOCS, d), exist_ok=True)
for n, size in (("Budget.txt", 2200), ("Meeting notes.txt", 5400), ("Readme.md", 900), ("Report draft.txt", 14000),
                ("Shopping list.txt", 300), ("Logo.png", 48000), ("Script.py", 1800), ("Archive.zip", 230000)):
    with open(os.path.join(DOCS, n), "wb") as f:
        f.write(b"x" * size)


def sh(*a, env=None, timeout=30):
    return subprocess.run(list(a), capture_output=True, text=True, env=env, timeout=timeout)


def spawn(argv, log):
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=open(os.path.join(OUT, log), "ab"), text=True,
                         start_new_session=True)
    PROCS.append(p)
    return p


def marks():
    try:
        return [json.loads(l) for l in open(MARKS) if l.strip()]
    except OSError:
        return []


def wait(cond, sec=10.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.05)
    return None


def painted(n):
    m = wait(lambda: [x for x in marks()[n:] if x["ev"] == "painted"], 20)
    return m[0] if m else None


def status():
    return json.loads(sh(sys.executable, os.path.join(HERE, "run.py"), "--status").stdout)


def frame_rect(wid):
    """The window with its frame: [x, y, w, h] from xwininfo + _NET_FRAME_EXTENTS."""
    info = sh("xwininfo", "-id", str(wid)).stdout
    g = {}
    for line in info.splitlines():
        line = line.strip()
        for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"):
            if line.startswith(k + ":"):
                g[k] = int(line.split(":")[1])
    ext = sh("xprop", "-id", str(wid), "_NET_FRAME_EXTENTS").stdout
    l = r = t = b = 0
    if "=" in ext:
        l, r, t, b = [int(x) for x in ext.split("=")[1].split(",")]
    return [g["Absolute upper-left X"] - l, g["Absolute upper-left Y"] - t, g["Width"] + l + r, g["Height"] + t + b]


def shot(name, wid, extra=None):
    full = os.path.join(OUT, "_full.png")
    subprocess.run([sys.executable, "-m", "nfua_common.testing.hidden", "--shot", full], capture_output=True)
    from PIL import Image
    x, y, w, h = frame_rect(wid)
    box = [x, y, x + w, y + h]
    if extra:                                    # a menu or a question outside the dialog
        box = [min(box[0], extra[0]), min(box[1], extra[1]), max(box[2], extra[0] + extra[2]), max(box[3], extra[1] + extra[3])]
    Image.open(full).crop([max(0, v) for v in box]).save(os.path.join(OUT, "%s-%s.png" % (name, LOOK)))
    os.remove(full)


def focus(wid):
    if keys.active_window() != wid:
        x11.activate(wid)
        wait(lambda: keys.active_window() == wid, 3)
    keys.target(wid)


def client(mode, extra):
    return spawn([sys.executable, os.path.join(TESTS, "portal_client.py"), mode, DOCS, json.dumps(extra)], "client.log")


def close_all(p):
    for d in status().get("dialogs", []):
        try:
            focus(d["wid"])
            keys.target(0)
            keys.press("Escape")
        except Exception:
            pass
    try:
        p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()


TXT = ["Text Documents", [[0, "*.txt"]]]
ALL = ["All Files", [[0, "*"]]]
sh(sys.executable, os.path.join(HERE, "install.py"), env=dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME))
spawn([sys.executable, os.path.join(TESTS, "docportal_standin.py"), os.path.join(os.environ["W"], "docs-mount"),
       os.path.join(OUT, "docportal-calls.jsonl")], "docportal.log")
wait(lambda: sh("gdbus", "introspect", "--session", "--dest", "org.freedesktop.portal.Documents", "--object-path",
                "/org/freedesktop/portal/documents").returncode == 0)
spawn(["/usr/libexec/xdg-permission-store", "--replace"], "permission-store.log")
wait(lambda: sh("gdbus", "introspect", "--session", "--dest", "org.freedesktop.impl.portal.PermissionStore", "--object-path",
                "/org/freedesktop/impl/portal/PermissionStore").returncode == 0)
spawn(["/usr/libexec/xdg-desktop-portal", "-r"], "portal.log")
wait(lambda: sh("gdbus", "introspect", "--session", "--dest", "org.freedesktop.portal.Desktop", "--object-path",
                "/org/freedesktop/portal/desktop").returncode == 0)
try:
    # 1 Open with filters and choices
    n = len(marks())
    p = client("open", {"filters": [TXT, ALL], "current_filter": TXT,
                        "choices": [["enc", "Encoding", [["utf8", "UTF-8"], ["ansi", "ANSI"], ["utf16", "UTF-16 LE"]], "utf8"],
                                    ["ro", "Open as read-only", [], "false"]]})
    m = painted(n)
    time.sleep(0.8)
    focus(m["wid"])
    shot("open-filters-choices", m["wid"])
    st = status()["dialogs"][0]
    r = st["types_box"]
    mouse.click(r[0] + r[2] // 2, r[1] + r[3] // 2)
    time.sleep(0.6)
    shot("open-type-dropdown", m["wid"], [r[0], r[1], r[2], r[3] + 160])
    keys.target(0)
    keys.press("Escape")
    time.sleep(0.3)
    r = st["organize"]
    mouse.click(r[0] + r[2] // 2, r[1] + r[3] // 2)
    time.sleep(0.6)
    shot("open-organize-menu", m["wid"])
    keys.press("Escape")
    time.sleep(0.3)
    close_all(p)
    # 2 Open in Large icons
    sh(sys.executable, os.path.join(HERE, "run.py"), "--set", "view", "large")
    n = len(marks())
    p = client("open", {"filters": [ALL]})
    m = painted(n)
    time.sleep(1.5)
    shot("open-large-icons", m["wid"])
    close_all(p)
    sh(sys.executable, os.path.join(HERE, "run.py"), "--set", "view", "details")
    # 3 Save As, then the replace question
    n = len(marks())
    p = client("save", {"filters": [TXT, ALL], "current_name": "Budget.txt"})
    m = painted(n)
    time.sleep(0.8)
    shot("save-as", m["wid"])
    focus(m["wid"])
    keys.press("Return")
    time.sleep(0.8)
    shot("save-replace-question", m["wid"])
    keys.target(0)
    keys.press("n")
    time.sleep(0.3)
    focus(m["wid"])
    st = status()["dialogs"][0]
    # Hide Folders
    keys.target(0)
    close_all(p)
    sh(sys.executable, os.path.join(HERE, "run.py"), "--set", "save_collapsed", "true")
    n = len(marks())
    p = client("save", {"filters": [TXT], "current_name": "Untitled.txt"})
    m = painted(n)
    time.sleep(1.0)
    shot("save-hide-folders", m["wid"])
    close_all(p)
    sh(sys.executable, os.path.join(HERE, "run.py"), "--set", "save_collapsed", "false")
    # 4 Select Folder
    n = len(marks())
    p = client("dir", {})
    m = painted(n)
    time.sleep(0.8)
    shot("select-folder", m["wid"])
    close_all(p)
finally:
    for p in PROCS:
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
    pid = sh("dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
             "org.freedesktop.DBus.GetConnectionUnixProcessID", "string:org.freedesktop.impl.portal.desktop.nfua").stdout.split()
    if pid and pid[-1].isdigit():
        try:
            os.kill(int(pid[-1]), signal.SIGTERM)
        except OSError:
            pass
    time.sleep(0.5)
print("shots:", sorted(f for f in os.listdir(OUT) if f.endswith(".png")))
