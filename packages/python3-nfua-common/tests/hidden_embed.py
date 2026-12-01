#!/usr/bin/python3
"""nfua_common.embed + qt.embed (0.1.26) on a hidden screen with xfwm4: a stand-in host (a
top-level window with a native slot) starts tests/embed_child.py with --embed-into SLOT
--embed-top TOP and talks the wire. The keyboard focus handling is the host's half and stays
with the Computer Management chat's tests; this covers the app's half: the window inside the
slot, the exports, commands and errors, the dialog's transient parent, the stray print, and
every way out (@QUIT, stdin closed, host gone with a broken stdout)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import json
import os
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("embed")
HERE = os.path.dirname(os.path.realpath(__file__))
disp = os.environ.get("DISPLAY", "")
if not disp[1:].isdigit() or int(disp[1:]) < 100:
    print("FAIL refusing: DISPLAY %r is not a hidden screen (:100 and above)" % disp)
    sys.exit(2)

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication(sys.argv)
top = QWidget()
top.setWindowTitle("embed-host")
top.resize(1600, 1000)
slot = QWidget(top)
slot.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
slot.setGeometry(200, 50, 1300, 900)
top.show()


def pump(secs):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


pump(0.5)
SLOT, TOP = int(slot.winId()), int(top.winId())


def x_parent(wid):
    out = subprocess.run(["xwininfo", "-children", "-id", str(wid)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "Parent window id:" in line:
            return int(line.split(":")[1].split()[0], 16)
    return None


def transient_for(wid):
    out = subprocess.run(["xprop", "-id", str(wid), "WM_TRANSIENT_FOR"], capture_output=True, text=True).stdout
    return int(out.split("#")[1].strip(), 16) if "#" in out else None


class Child:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, os.path.join(HERE, "embed_child.py"), "--keep-me",
                                   "--embed-into", str(SLOT), "--embed-top=%d" % TOP],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        os.set_blocking(self.p.stdout.fileno(), False)
        self.buf, self.lines = b"", []

    def poll_lines(self):
        try:
            data = os.read(self.p.stdout.fileno(), 65536)
        except BlockingIOError:
            data = None
        except OSError:
            data = b""
        if data:
            self.buf += data
            while b"\n" in self.buf:
                raw, self.buf = self.buf.split(b"\n", 1)
                self.lines.append(raw.decode("utf-8", "replace"))

    def wait(self, pred, secs=5.0):
        end = time.time() + secs
        while time.time() < end:
            self.poll_lines()
            for i, line in enumerate(self.lines):
                if pred(line):
                    del self.lines[i]                  # only the line taken: pushes before it stay
                    return line
            pump(0.02)
        return None

    def ask(self, line, prefix="R ", secs=5.0):
        self.p.stdin.write((line + "\n").encode())
        self.p.stdin.flush()
        got = self.wait(lambda s: s.startswith(prefix), secs)
        return got[len(prefix):] if got is not None else None

    def status(self):
        r = self.ask("STATUS")
        return json.loads(r) if r else {}

    def ended(self, secs):
        end = time.time() + secs
        while time.time() < end and self.p.poll() is None:
            pump(0.01)
        return self.p.poll()

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()


# ---------------------------------------------------------------- one embedded copy
c = Child()
t0 = time.time()
line = c.wait(lambda s: s.startswith("EMBED "), 15)
hello = json.loads(line[6:]) if line else {}
t.ok(hello.get("proto") == 1 and hello.get("pid") == c.p.pid and hello.get("app") == "embedchild"
     and hello.get("tree") and hello.get("toolbar") and hello.get("pane"),
     "EMBED line: proto 1, pid, app name, tree / toolbar / pane offered (%.2f s)" % (time.time() - t0), line)
wid = hello.get("wid", 0)
pump(0.5)
t.eq(x_parent(wid), SLOT, "the app's window is an X child of the host's slot")
st = c.status()
t.eq((st.get("menubar"), st.get("toolbar"), st.get("tree"), st.get("pane"), st.get("embedded")),
     (False, False, False, True, True), "menu bar, toolbar and tree hidden in the app; its pane shown; is_embedded()")
t.eq(st.get("argv"), ["--keep-me"], "embed.parse took its options out of argv, the app's own are left")

menus = json.loads(c.ask("@MENUS 16", prefix="MENUS ") or "[]")
t.eq([m["title"] for m in menus], ["&File", "&Action"], "@MENUS: the hidden menu bar's menus")
act = {i.get("text"): i for i in (menus[1]["items"] if len(menus) > 1 else [])}
t.ok(act.get("Greyed", {}).get("on") is False and act.get("Checked one", {}).get("checked") is True
     and act.get("More", {}).get("sub") and isinstance(act.get("&Do it", {}).get("id"), int),
     "items: greyed, checked, submenu, ids", act)
filem = menus[0]["items"] if menus else []
t.ok(any(i.get("sep") for i in filem) and any(i.get("key") == "Ctrl+O" for i in filem), "separator and shortcut text", filem)
tool = json.loads(c.ask("@TOOLBAR", prefix="TOOLBAR ") or "[]")
t.eq([(i.get("text"), i.get("std")) for i in tool], [("Back", "back"), ("Refresh", "refresh"), ("Scan", None)],
     "@TOOLBAR: MMC's own buttons tagged std")
tree = json.loads(c.ask("@TREE", prefix="TREE ") or "[]")
t.ok(len(tree) == 2 and [k["t"] for k in tree[0]["k"]] == ["One", "Two", "Three"] and tree[0]["k"][1]["p"] == "0/1"
     and tree[0]["x"] is True, "@TREE: items, paths, expanded", tree)

t.eq(c.ask("@TRIGGER %d" % act.get("&Do it", {}).get("id", 0)), "OK", "@TRIGGER an action: R OK")
pump(0.2)
t.eq(c.status().get("done"), 1, "...and the action ran in the app")
t.eq(c.ask("@TRIGGER %d" % act.get("Greyed", {}).get("id", 0)), "ERR action is greyed", "@TRIGGER a greyed action: refused")
t.eq(c.ask("@TRIGGER 9999"), "ERR unknown action 9999", "@TRIGGER an unknown id: refused")
t.eq(c.ask("@TREESEL 0/2"), "OK", "@TREESEL 0/2: R OK")
t.eq(c.status().get("current"), "Three", "...the app's tree selection moved")
t.eq(c.ask("@TREESEL 5/1"), "ERR no such tree item 5/1", "@TREESEL of a missing item: refused")
r = c.ask("@TREESEL a/b")
t.ok(r is not None and r.startswith("ERR ValueError") and c.p.poll() is None,
     "@TREESEL garbage: R ERR, the app lives on (an exception in the handler would abort it)", r)
t.eq(c.ask("@NOPE"), "ERR unknown embed command NOPE", "unknown @ command: refused")
r = c.ask("BOOM")
t.ok(r == "ERR boom asked for" and c.p.poll() is None, "a command that raises: R ERR, app alive", r)
t.eq(c.ask("PRINT"), "OK printed", "a stray print() in a command: the answer arrives")
pump(0.3)
c.poll_lines()
t.ok(not any("stray" in s for s in c.lines), "...and the stray text is NOT on the wire (fd 1 goes to stderr)", c.lines)
c.lines.clear()
t.eq(c.ask("SELECT 0"), "OK", "the app moves its own selection")
got = c.wait(lambda s: s.startswith("TREESEL "), 2)
t.eq(got, "TREESEL 0/0", "...and tells the host: TREESEL 0/0")
t.eq(c.ask("RENAME"), "OK", "a menu item changes in the app")
got = c.wait(lambda s: s.startswith("MENUS "), 2)
t.ok(got is not None and "Do it now" in got, "...and the menus are pushed again (coalesced)", (got or "")[:120])
t.eq(c.ask("@PANE 0"), "OK", "@PANE 0")
t.eq(c.status().get("pane"), False, "...hides the app's pane")
c.ask("@PANE 1")
t.eq(c.ask("@FOCUS first"), "OK", "@FOCUS first: R OK")

# dialogs: transient for the host's top-level
t.eq(c.ask("DIALOG"), "OK", "DIALOG: the answer comes before the dialog opens")
pump(1.0)
dlg = c.status().get("dialog", 0)
t.ok(dlg and transient_for(dlg) == TOP, "the dialog is transient for the HOST's top-level (WM_TRANSIENT_FOR)",
     (dlg, transient_for(dlg) if dlg else None, TOP))

# @QUIT: the app's quit (which calls app.quit() and close()) and the loop still ends
t0 = time.time()
t.eq(c.ask("@QUIT"), "OK", "@QUIT: R OK")
rc = c.ended(5)
err = c.p.stderr.read().decode("utf-8", "replace")
t.ok(rc == 0 and "LOOP ENDED rc=0 quit_called=1" in err, "@QUIT: the app's quit ran once and the loop ended, exit 0 "
     "(%.2f s)" % (time.time() - t0), (rc, err[-400:]))
t.ok("stray output of the app" in err, "the stray print went to stderr")

# ---------------------------------------------------------------- stdin closed = leave at once
c = Child()
c.wait(lambda s: s.startswith("EMBED "), 15)
pump(0.3)
t0 = time.time()
c.p.stdin.close()
rc = c.ended(3)
t.ok(rc == 0, "stdin closed (host quit): the app leaves, exit 0 in %.2f s" % (time.time() - t0), rc)

# ---------------------------------------------------------------- host gone: stdout broken, then stdin closed
c = Child()
c.wait(lambda s: s.startswith("EMBED "), 15)
c.p.stdout.close()                                  # nobody reads the wire any more
c.p.stdin.write(b"STATUS\n@MENUS\nSELECT 1\n")      # answers now fail with EPIPE
c.p.stdin.flush()
pump(0.5)
cpu0 = sum(int(x) for x in open("/proc/%d/stat" % c.p.pid).read().rsplit(")", 1)[1].split()[11:13])
pump(1.0)
cpu1 = sum(int(x) for x in open("/proc/%d/stat" % c.p.pid).read().rsplit(")", 1)[1].split()[11:13])
t.ok(c.p.poll() is None and cpu1 - cpu0 < 20, "writes to a broken stdout: no busy loop (%d ticks in 1 s)" % (cpu1 - cpu0))
t0 = time.time()
c.p.stdin.close()
rc = c.ended(3)
t.ok(rc == 0, "...then stdin closed: the app leaves, exit 0 in %.2f s" % (time.time() - t0), rc)
err = c.p.stderr.read().decode("utf-8", "replace")
t.ok("Exception ignored" not in err and "Traceback" not in err and "BrokenPipe" not in err,
     "...and nothing about the broken wire on its stderr (0.1.27)", err[-400:])

# ---------------------------------------------------------------- host killed outright: both ends at once
c = Child()
c.wait(lambda s: s.startswith("EMBED "), 15)
t0 = time.time()
c.p.stdout.close()
c.p.stdin.write(b"STATUS\n@MENUS\n")      # answers queued for a host that is going away
c.p.stdin.flush()
c.p.stdin.close()
rc = c.ended(3)
t.ok(rc == 0, "both pipes gone at once (host SIGKILLed): exit 0 in %.2f s" % (time.time() - t0), rc)
err = c.p.stderr.read().decode("utf-8", "replace")
t.ok("Exception ignored" not in err and "Traceback" not in err and "BrokenPipe" not in err,
     "...and nothing about the broken wire on its stderr (0.1.27)", err[-400:])
for leftover in (c,):
    leftover.kill()
top.close()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
