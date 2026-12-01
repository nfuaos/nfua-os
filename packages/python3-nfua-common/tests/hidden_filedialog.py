#!/usr/bin/python3
"""nfua_common.qt.filedialog (0.1.28) in a hidden session: a stand-in FileChooser portal
(nfua_common/testing/portal_standin.py) on the private bus records what each call sends and answers from a
script; the fallback to Qt's own dialog (stubbed, and once for real with a timer that accepts
it); the NFUA_COMMON_FILEDIALOG switch. Run with --allow org.freedesktop.portal.Desktop."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import json
import os
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("filedialog")
HERE = os.path.dirname(os.path.realpath(__file__))
W = os.environ["W"]
if "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"):
    print("FAIL refusing: not the private bus")
    sys.exit(2)

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QWidget  # noqa: E402
from nfua_common.qt import filedialog as fd  # noqa: E402

BLOCK = os.path.join(W, "share", "dbus-1", "services", "org.freedesktop.portal.Desktop.service")


def block_real_portal(on):
    """--allow took the harness's blocker away (the stand-in must own the name): put a refusing
    service file back while no stand-in runs, so the bus never starts the REAL xdg-desktop-portal."""
    if on:
        with open(BLOCK, "w") as f:
            f.write("[D-BUS Service]\nName=org.freedesktop.portal.Desktop\nExec=/bin/false\n")
        subprocess.run(["dbus-send", "--session", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                        "org.freedesktop.DBus.ReloadConfig"], capture_output=True)
        time.sleep(0.3)
    elif os.path.exists(BLOCK):
        os.remove(BLOCK)


# 0.2.41: blocked BEFORE the application starts. --allow takes the harness's blocker away, and the
# platform theme asks the portal at the application's start: until 0.2.40 that started the real
# xdg-desktop-portal binary on this private bus (it failed there: no permission store).
block_real_portal(True)
app = QApplication(sys.argv)
win = QWidget()
win.setWindowTitle("filedialog-owner")
win.resize(800, 600)
win.show()
for _ in range(20):
    app.processEvents()
    time.sleep(0.01)
LOG, SCRIPT = os.path.join(W, "portal.log"), os.path.join(W, "portal.script")
DOCS = os.path.join(W, "docs dir")
os.makedirs(DOCS, exist_ok=True)


def start_portal(answers, mode=None):
    block_real_portal(False)
    with open(SCRIPT, "w") as f:
        f.write("\n".join(json.dumps(a) for a in answers) + "\n")
    open(LOG, "w").close()
    env = dict(os.environ, PORTAL_LOG=LOG, PORTAL_SCRIPT=SCRIPT, PORTAL_DELAY="0.2")
    if mode:
        env["PORTAL_MODE"] = mode
    p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(HERE), "nfua_common", "testing", "portal_standin.py")], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    line = p.stdout.readline().strip()
    t.eq(line, "READY", "the stand-in portal owns org.freedesktop.portal.Desktop on the private bus" + (" (%s)" % mode if mode else ""))
    return p


def calls():
    return [json.loads(l) for l in open(LOG) if l.strip()]


def stop(p):
    p.kill()
    p.wait()


os.environ.pop(fd.ENV, None)
p = start_portal([
    {"code": 0, "uris": ["file://%s/a%%20b.txt" % DOCS], "filter": "Text files"},
    {"code": 0, "uris": ["file:///x/one.txt", "file:///x/two.txt"]},
    {"code": 0, "uris": ["file:///x/pic.png"], "filter": "Images", "choices": [["q", "high"]]},
    {"code": 0, "uris": ["file:///x/folder"]},
    {"code": 1},
    {"code": 2},
])
r = fd.open(win, "Open a text", folder=DOCS, filters="Text files (*.txt);;All files (*)")
t.eq(r, os.path.join(DOCS, "a b.txt"), "open(): the chosen file as a local path (URI decoded)")
c = calls()[-1]
o = c["options"]
t.eq((c["method"], c["title"], c["parent"]), ("OpenFile", "Open a text", "x11:%x" % int(win.winId())),
     "OpenFile with the title and the owner's X window (x11:<hex>)")
t.eq(o.get("filters"), [["Text files", [[0, "*.txt"]]], ["All files", [[0, "*"]]]], "Qt's filter string -> the portal's a(sa(us))")
t.eq(o.get("current_filter"), ["Text files", [[0, "*.txt"]]], "current_filter: the first by default")
t.eq((o.get("current_folder"), o.get("modal"), "multiple" in o, "directory" in o), (DOCS, True, False, False),
     "current_folder (NUL-terminated bytes), modal, no multiple / directory")
t.ok(str(o.get("handle_token", "")).startswith("nfuafd"), "a handle_token is sent (the Response path is known before the call)")
r = fd.open(win, "Open many", multiple=True)
t.eq(r, ["/x/one.txt", "/x/two.txt"], "open(multiple=True): a list")
t.eq(calls()[-1]["options"].get("multiple"), True, "...multiple sent")
r = fd.ask("save", win, "Save As", folder="~", name="pic.png", filters=[("Images", ["image/png", "*.png"]), ("All", ["*"])],
           current_filter="All", accept_label="&Save it", choices=[("q", "Quality", [("low", "Low"), ("high", "High")], "low")])
o = calls()[-1]["options"]
t.eq((calls()[-1]["method"], o.get("current_name"), o.get("current_folder")), ("SaveFile", "pic.png", os.path.expanduser("~")),
     "save: SaveFile, current_name, ~ expanded")
t.eq(o.get("filters")[0], ["Images", [[1, "image/png"], [0, "*.png"]]], "a MIME type is sent as kind 1, a glob as 0")
t.eq(o.get("current_filter")[0], "All", "current_filter by name")
t.eq(o.get("accept_label"), "_Save it", "accept_label: Qt's & becomes the portal's _")
t.eq(o.get("choices"), [["q", "Quality", [["low", "Low"], ["high", "High"]], "low"]], "choices sent")
t.eq((r.paths, r.filter, r.choices, r.via, r.cancelled), (["/x/pic.png"], "Images", {"q": "high"}, "portal", False),
     "Result: paths, the chosen filter, the choices, via the portal")
r = fd.folder(win, "Pick a folder", folder=DOCS)
t.eq((r, calls()[-1]["method"], calls()[-1]["options"].get("directory")), ("/x/folder", "OpenFile", True),
     "folder(): OpenFile with directory=true")
t.eq(fd.save(win, "Save", name="x.txt"), "", "cancelled (response 1): \"\"")
r = fd.ask("open", win, "Open")
t.ok(r.cancelled and r.via == "portal" and "2" in (r.error or ""), "response 2 (ended otherwise): cancelled, with the code", r)
stop(p)

# ---- no portal / a broken portal: Qt's own dialog (stubbed: a real one waits for a person)
asked = []


def stub(mode, **kw):
    asked.append((mode, kw.get("title")))
    return fd.Result(paths=["/stub/" + mode], via="qt")


fd.qt_dialog = stub
block_real_portal(True)
t0 = time.time()
r = fd.ask("open", win, "No portal")
t.ok(r.via == "qt" and r.paths == ["/stub/open"] and time.time() - t0 < 5,
     "no portal on the bus: Qt's dialog, at once (%.2f s)" % (time.time() - t0), r)
r = subprocess.run(["pgrep", "-f", "/usr/libexec/xdg-desktop-portal"], capture_output=True, text=True).stdout.split()
mine = [x for x in r if ("DBUS_SESSION_BUS_ADDRESS=" + os.environ["DBUS_SESSION_BUS_ADDRESS"]).encode()
        in open("/proc/%s/environ" % x, "rb").read().split(b"\0")] if r else []
t.eq(mine, [], "...and the real xdg-desktop-portal was not started on this bus")
p = start_portal([], mode="refuse")
r = fd.ask("save", win, "Broken")
t.ok(r.via == "qt" and asked[-1] == ("save", "Broken"), "a portal that refuses the call: Qt's dialog", r)
stop(p)
os.environ[fd.ENV] = "portal"
n = len(asked)
block_real_portal(True)
r = fd.ask("open", win, "Portal only")
t.ok(r.cancelled and r.via == "portal" and r.error and len(asked) == n, "NFUA_COMMON_FILEDIALOG=portal: never Qt's dialog", r)
p = start_portal([{"code": 0, "uris": ["file:///x/y"]}])
os.environ[fd.ENV] = "qt"
r = fd.ask("open", win, "Qt only")
t.ok(r.via == "qt" and calls() == [], "NFUA_COMMON_FILEDIALOG=qt: the portal is not asked", r)
stop(p)
os.environ.pop(fd.ENV, None)

# ---- 0.2.41: a portal that leaves the bus mid-dialog, an application that is closing, and the
# errors that fall back. The waits run in a child with a time limit: until 0.2.40 _pump() waited
# for the user's answer forever, so the old code shows up as a FAIL (time out), not a hung suite.
GONE_CHILD = r"""
import json, os, sys, time
sys.path.insert(0, %r)
from PyQt6.QtCore import QCoreApplication, QTimer
from PyQt6.QtWidgets import QApplication
from nfua_common.qt import filedialog as fd
app = QApplication(sys.argv[:1])
case = sys.argv[1]
asked = []
fd.qt_dialog = lambda mode, **kw: (asked.append(mode), fd.Result(paths=["/stub/" + mode], via="qt"))[1]
out = {}
if case == "closing":
    real = QCoreApplication.closingDown
    flag = [False]
    QCoreApplication.closingDown = staticmethod(lambda: flag[0] or real())
    QTimer.singleShot(600, lambda: flag.__setitem__(0, True))
t0 = time.monotonic()
r = fd.ask("open", None, "Gone " + case)
out.update(via=r.via, cancelled=r.cancelled, error=r.error, paths=r.paths, asked=asked, s=round(time.monotonic() - t0, 2))
print(json.dumps(out), flush=True)
os._exit(0)
"""


def gone_child(case, way=None):
    script = os.path.join(W, "gone_child.py")
    with open(script, "w") as f:
        f.write(GONE_CHILD % os.path.dirname(HERE))
    env = dict(os.environ)
    env.pop(fd.ENV, None)
    if way:
        env[fd.ENV] = way
    try:
        r = subprocess.run([sys.executable, script, case], env=env, capture_output=True, text=True, timeout=15)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        return {"timeout": True}
    except (ValueError, IndexError):
        return {"err": (r.stderr or "")[-300:]}


def gone_portal(mode):
    p = start_portal([], mode=mode)
    block_real_portal(True)                    # once the stand-in is gone, nothing may start the real one
    return p


p = gone_portal("die")
r = gone_child("die")
t.ok(r.get("via") == "qt" and r.get("asked") == ["open"] and r.get("paths") == ["/stub/open"] and r.get("s", 99) < 10,
     "0.2.41: the portal leaves the bus while its dialog is open: the wait ends, Qt's dialog takes over (until 0.2.40: endless wait)", r)
p.wait(timeout=10)
p = gone_portal("die")
r = gone_child("die", way="portal")
t.ok(r.get("via") == "portal" and r.get("cancelled") and "left the bus" in (r.get("error") or "") and r.get("asked") == [],
     "...with NFUA_COMMON_FILEDIALOG=portal: cancelled with the reason, never Qt's dialog", r)
p.wait(timeout=10)
p = gone_portal("hang")
r = gone_child("closing")
t.ok(r.get("cancelled") and "closing" in (r.get("error") or "") and r.get("asked") == [] and r.get("s", 99) < 10,
     "0.2.41: the application closes down while the portal's dialog is open: the wait ends, no new dialog", r)
stop(p)
t.ok(calls() and calls()[-1]["title"] == "Gone closing", "...the hanging stand-in did get the call (the wait was the dialog's)", calls()[-1:])
block_real_portal(True)


class NoNameBus:
    """A connection without a unique name (a peer connection, or one already closed)."""
    def get_unique_name(self):
        return None


try:
    fd.portal_ask("open", win, "No name", bus=NoNameBus())
    got = "no error"
except fd.PortalMissing as e:
    got = "PortalMissing: %s" % e
except Exception as e:  # noqa: BLE001 (the old code's TypeError)
    got = "%s: %s" % (type(e).__name__, e)
t.ok(got.startswith("PortalMissing"), "0.2.41: a connection with no unique name: PortalMissing (until 0.2.40: TypeError)", got)
import gi  # noqa: E402
from gi.repository import GLib  # noqa: E402
REPO_ERROR = getattr(gi, "RepositoryError", None) or gi._gi.RepositoryError
real_portal_ask = fd.portal_ask
for name, exc in (("GLib.Error", GLib.Error("stand-in bus error")), ("gi.RepositoryError", REPO_ERROR("stand-in typelib")),
                  ("TypeError", TypeError("'NoneType' object is not subscriptable"))):
    def boom(mode, exc=exc, **kw):
        raise exc
    fd.portal_ask = boom
    n = len(asked)
    try:
        r = fd.ask("save", win, "Raises " + name)
        got = (r.via, r.paths, len(asked) - n)
    except Exception as e:  # noqa: BLE001
        got = "raised %s" % type(e).__name__
    t.eq(got, ("qt", ["/stub/save"], 1), "0.2.41: the portal attempt raises %s: Qt's dialog, cleanly" % name)
    os.environ[fd.ENV] = "portal"
    try:
        r = fd.ask("save", win, "Raises " + name)
        got = (r.via, r.cancelled, bool(r.error))
    except Exception as e:  # noqa: BLE001
        got = "raised %s" % type(e).__name__
    os.environ.pop(fd.ENV, None)
    t.eq(got, ("portal", True, True), "...portal only: cancelled with the error (%s)" % name)
fd.portal_ask = real_portal_ask

# ---- the real QFileDialog of the fallback, accepted by a timer
fd.qt_dialog = fd.qt_ask
target = os.path.join(DOCS, "saved.txt")


LOOK = {}


def lum(col):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(col.red()) + 0.7152 * ch(col.green()) + 0.0722 * ch(col.blue())


def sample(w):
    """What the shown fallback dialog looks like: the file list's background and text colours."""
    from PyQt6.QtWidgets import QListView
    view = w.findChild(QListView, "listView")
    img = view.viewport().grab().toImage()
    bg = img.pixelColor(img.width() - 3, img.height() - 3)
    pal = view.palette()
    txt = pal.color(pal.ColorRole.Text)
    LOOK[os.environ.get("NFUA_SHELL_THEME", "")] = (lum(bg), lum(txt), bool(w.styleSheet()))


def accept():
    from PyQt6.QtWidgets import QLineEdit
    for w in QApplication.topLevelWidgets():
        if isinstance(w, QFileDialog) and w.isVisible():
            sample(w)
            box = w.findChild(QLineEdit, "fileNameEdit")
            box.setText(os.path.basename(target))
            w.accept()
            return
    QTimer.singleShot(50, accept)


QTimer.singleShot(200, accept)
r = fd.qt_ask("save", win, "Save (Qt)", folder=DOCS, name="x.txt", filters="Text files (*.txt);;All files (*)",
              choices=[("q", "Q", [], "true")])
t.eq((r.paths, r.filter, r.choices, r.via), ([target], "Text files", {"q": "true"}, "qt"),
     "Qt's own dialog: the path, the filter, the choices' defaults")
t.eq(fd.qt_filter_string([("Images", ["image/png", "*.png", "*.jpg"]), ("Mime only", ["text/plain"])]),
     "Images (*.png *.jpg);;Mime only (*)", "qt_filter_string leaves MIME types out")


def contrast(a, b):
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


bg, txt, sheet = LOOK.get("dark", (1, 1, False))
t.ok(sheet and bg < 0.1 and contrast(bg, txt) >= 7, "0.2.17: the fallback dialog in the dark look: dark list, light text "
     "(background %.3f, text %.3f, contrast %.1f)" % (bg, txt, contrast(bg, txt)))
os.environ["NFUA_SHELL_THEME"] = "light"
QTimer.singleShot(200, accept)
r = fd.qt_ask("save", win, "Save (Qt, light)", folder=DOCS, name="y.txt")
os.environ["NFUA_SHELL_THEME"] = "dark"
bg, txt, sheet = LOOK.get("light", (0, 0, False))
t.ok(r.paths and bg > 0.7 and contrast(bg, txt) >= 7, "...and in the light look: light list, dark text "
     "(background %.3f, text %.3f, contrast %.1f)" % (bg, txt, contrast(bg, txt)))

# ---- 0.2.17: the apps' file dialog checks, from the library (nfua_common.testing.fdcheck)
from nfua_common.testing import fdcheck  # noqa: E402


def check(what, ok, detail=None):
    t.ok(ok, what, detail)


block_real_portal(False)
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/picked.txt" % DOCS]}])
t.ok(portal.ready, "fdcheck.Portal(): the library's stand-in portal owns the name on the private bus")
n = len(portal.calls())
got = fd.open(win, "Open", folder=DOCS, filters="Text files (*.txt);;All files (*)")
fdcheck.expect(check, portal.calls()[n:], "fdcheck open", "open", "Open", folder=DOCS, filters="Text files (*.txt);;All files (*)")
t.eq(got, os.path.join(DOCS, "picked.txt"), "fdcheck.Portal answers from its script")
n = len(portal.calls())
got = fd.save(win, "Save As", folder=DOCS, name="n.txt")
t.ok(got == "" and len(portal.calls()) == n + 1, "...Cancel once the script is used up")
portal.stop()
clean = os.path.join(W, "fd-clean")
os.makedirs(os.path.join(clean, "tests"), exist_ok=True)
with open(os.path.join(clean, "app.py"), "w") as f:
    f.write("from nfua_common.qt import filedialog\n")
with open(os.path.join(clean, "tests", "t.py"), "w") as f:
    f.write("QFileDialog.getOpenFileName(None)\n")
seen = []
fdcheck.no_qfiledialog(lambda what, ok, detail=None: seen.append(ok), clean)
with open(os.path.join(clean, "old.py"), "w") as f:
    f.write("x = QFileDialog.getOpenFileName(None)\n")
fdcheck.no_qfiledialog(lambda what, ok, detail=None: seen.append(ok), clean)
t.eq(seen, [True, False], "fdcheck.no_qfiledialog: tests left out, a direct call found")
old_stub = os.path.join(os.path.dirname(HERE), "tests", "portal_standin.py")
env = dict(os.environ, PORTAL_LOG=os.path.join(W, "stub.log"))
p = subprocess.Popen([sys.executable, old_stub], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
t.eq(p.stdout.readline().strip(), "READY", "the old tests/portal_standin.py path still starts the stand-in (apps' fdcheck copies)")
p.kill()
p.wait()

win.close()
slog = os.path.join(W, "logs", "session.log")
if os.path.isfile(slog):
    started = [l.strip() for l in open(slog, errors="replace") if "Successfully activated service 'org.freedesktop.portal.Desktop'" in l]
    t.eq(started, [], "0.2.41: the bus never started a portal program in this session (only the stand-ins owned the name)")
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
