"""Disk Management inside Computer Management (nfua_common embed), on a private hidden
screen: a stand-in host (a top-level window with a native slot) starts run.py with --embed-into
SLOT --embed-top TOP and talks the wire. The stand-in disks and the stand-in udisks on a private
bus as everywhere else. Also: --embed-into without a host, with a bad id, and with none."""

import json
import os
import select
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
W = os.environ["W"]

import wire      # noqa: E402,F401
import fixture   # noqa: E402
F = fixture.setup(os.path.join(W, "fake-embed"), "thispc")
BUS = fixture.Bus(F)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "embed.sock")
os.environ["NFUA_DISKMGMT_MONITOR"] = "off"

from PyQt6.QtCore import Qt   # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("embed")
app = QApplication([sys.argv[0]])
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
        time.sleep(0.02)


pump(0.5)
RUN = [sys.executable, os.path.join(HERE, "run.py")]


class Child:
    def __init__(self, extra=()):
        self.p = subprocess.Popen(RUN + ["--embed-into", str(int(slot.winId())), "--embed-top", str(int(top.winId()))]
                                  + list(extra), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(os.path.join(W, "embed-child.log"), "a"), text=True, bufsize=1)
        self.lines = []

    def read_until(self, prefix, secs=15):
        end = time.time() + secs
        while time.time() < end:
            app.processEvents()
            r, _w, _x = select.select([self.p.stdout], [], [], 0.05)
            if r:
                line = self.p.stdout.readline()
                if not line:
                    return None
                line = line.rstrip("\n")
                self.lines.append(line)
                if line.startswith(prefix):
                    return line
        return None

    def send(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()

    def wait(self, secs=15):
        end = time.time() + secs
        while time.time() < end and self.p.poll() is None:
            pump(0.05)
        return self.p.poll()


def section_embedded():
    c = Child()
    e = c.read_until("EMBED ")
    t.ok(e is not None, "the app reports EMBED when shown in the slot")
    info = json.loads(e[6:]) if e else {}
    t.eq(info.get("app"), "nfua-diskmgmt", "EMBED names the app")
    t.ok(info.get("toolbar"), "it exports its toolbar")
    c.send("@MENUS 16")
    m = c.read_until("MENUS ")
    titles = [x["title"].replace("&", "") for x in json.loads(m[6:])] if m else []
    t.ok({"File", "Action", "View", "Help"} <= set(titles), "the menus go to the host: %s" % titles)
    c.send("PING")
    t.eq(c.read_until("R "), "R OK", "a command on the wire answers")
    c.send("STATUS")
    st = c.read_until("R ")
    t.ok(st is not None and "volumes" in st, "status on the wire")
    c.send("@QUIT")
    t.eq(c.wait(), 0, "@QUIT ends it with 0")
    state = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ["HOME"], ".config"),
                         "nfua", "diskmgmt", "state.json")
    t.ok(not os.path.exists(state), "no window state saved while embedded")
    c = Child()
    t.ok(c.read_until("EMBED ") is not None, "embedded again")
    c.p.stdin.close()
    t.eq(c.wait(), 0, "stdin closed (host gone): ends with 0")


def section_no_host():
    p = subprocess.run(RUN + ["--embed-into", "0x7ffffff0"], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=40)
    t.ok(p.returncode in (0, 1), "--embed-into a window that does not exist: ends (exit %d)" % p.returncode)
    t.ok("Traceback" not in p.stderr and "Segmentation" not in p.stderr, "... without a traceback")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    env.pop("DISPLAY", None)
    p = subprocess.run(RUN + ["--embed-into", str(int(slot.winId()))], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=40, env=env)
    t.eq(p.returncode, 1, "offscreen platform: cannot embed, exit 1")
    t.ok("nfua-diskmgmt: cannot embed: embed: X11 only" in p.stderr, "with the one line: %r" % p.stderr.strip()[-90:])
    t.ok("Traceback" not in p.stderr and "core dumped" not in p.stderr and p.returncode >= 0, "no traceback, no crash signal")
    p = subprocess.run(RUN + ["--embed-into"], capture_output=True, text=True, timeout=20)
    t.eq(p.returncode, 2, "--embed-into without an id: 2")
    p = subprocess.run(RUN + ["--embed-into", "nope"], capture_output=True, text=True, timeout=20)
    t.ok(p.returncode == 2 and "bad window id" in p.stderr, "a bad id: 2 with the reason")


t.section(section_embedded)
t.section(section_no_host)
log = open(os.path.join(W, "embed-child.log")).read()
t.ok("Traceback" not in log, "no traceback in the embedded app's log")
t.eq(fixture.log(F, "traps.log"), [], "no disk tool reached")
BUS.stop()
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
