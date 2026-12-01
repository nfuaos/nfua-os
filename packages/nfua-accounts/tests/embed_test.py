#!/usr/bin/python3
"""Local Users and Groups inside Computer Management (nfua_common.embed / qt.embed, library 0.1.26), on
a hidden screen with xfwm4 (run through nfua_hidden): a stand-in host (a top-level with a native slot)
starts `run.py --lusrmgr groups --embed-into SLOT --embed-top TOP` against the stand-in AccountsService
(tests/sandbox.py) and talks the wire. Checks: the window inside the slot, tree / toolbar / menus /
pane exported, @TREESEL and SELECT, the app's commands, a dialog transient for the host's top-level,
no single-instance socket (a normal copy runs next to it), no saved window place, the way out."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
disp = os.environ.get("DISPLAY", "")
if not disp[1:].isdigit() or int(disp[1:]) < 100 or not os.environ.get("W"):
    print("FAIL refusing: DISPLAY %r is not a hidden screen (:100 and above)" % disp)
    sys.exit(2)

import sandbox   # noqa: E402
from nfua_common import instance, testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = os.environ["W"]
SB = sandbox.Sandbox(os.path.join(W, "acc"))
SB.add_user("anna", 1001, "Anna")
t = Checks("embed")

from PyQt6.QtCore import Qt   # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget   # noqa: E402

_theme = os.environ.get("QT_QPA_PLATFORMTHEME")
os.environ["QT_QPA_PLATFORMTHEME"] = "generic"      # the stand-in host needs no desktop portal
qa = QApplication(["embed-host"])
if _theme is None:                                   # the app under test gets the harness's own value back
    os.environ.pop("QT_QPA_PLATFORMTHEME", None)
else:
    os.environ["QT_QPA_PLATFORMTHEME"] = _theme
top = QWidget()
top.setWindowTitle("embed-host")
top.resize(2400, 1500)
slot = QWidget(top)
slot.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
slot.setGeometry(400, 80, 1900, 1300)
top.show()


def pump(secs):
    end = time.time() + secs
    while time.time() < end:
        qa.processEvents()
        time.sleep(0.01)


pump(0.5)
SLOT, TOP = int(slot.winId()), int(top.winId())
SOCK = instance.socket_path("nfua-accounts")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def x_parent(wid):
    out = subprocess.run(["xwininfo", "-children", "-id", str(wid)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "Parent window id:" in line:
            return int(line.split(":")[1].split()[0], 16)
    return None


def transient_for(wid):
    out = subprocess.run(["xprop", "-id", str(wid), "WM_TRANSIENT_FOR"], capture_output=True, text=True).stdout
    return int(out.split("#")[1].strip(), 16) if "#" in out else None


def windows_named(title):
    out = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True).stdout
    return [int(line.split()[0], 16) for line in out.splitlines() if '"%s"' % title in line]


class Child:
    def __init__(self, args):
        self.p = subprocess.Popen(RUN + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=dict(os.environ))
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

    def wait(self, pred, secs=8.0):
        end = time.time() + secs
        while time.time() < end:
            self.poll_lines()
            for i, line in enumerate(self.lines):
                if pred(line):
                    del self.lines[i]
                    return line
            pump(0.02)
        return None

    def ask(self, line, prefix="R ", secs=8.0):
        self.p.stdin.write((line + "\n").encode())
        self.p.stdin.flush()
        got = self.wait(lambda s: s.startswith(prefix), secs)
        return got[len(prefix):] if got is not None else None

    def status(self):
        r = self.ask("STATUS")
        try:
            return json.loads(r) if r else {}
        except ValueError:
            return {}

    def ended(self, secs):
        end = time.time() + secs
        while time.time() < end and self.p.poll() is None:
            pump(0.02)
        return self.p.poll()

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()


def flat(tree):
    out = []
    for n in tree:
        out.append((n["p"], n["t"]))
        out += flat(n.get("k", []))
    return out


kids = []
try:
    # usage errors first (no window)
    r = subprocess.run(RUN + ["--netplwiz", "--embed-into", str(SLOT)], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ))
    t.eq(r.returncode, 2, "--embed-into with anything but --lusrmgr: usage, exit 2")
    r = subprocess.run(RUN + ["--lusrmgr", "--embed-into", "nonsense"], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ))
    t.eq(r.returncode, 2, "a bad window id: usage, exit 2")

    c = Child(["--lusrmgr", "groups", "--embed-into", str(SLOT), "--embed-top=%d" % TOP])
    kids.append(c)
    line = c.wait(lambda s: s.startswith("EMBED "), 20)
    hello = json.loads(line[6:]) if line else {}
    t.ok(hello.get("proto") == 1 and hello.get("pid") == c.p.pid and hello.get("app") == "nfua-accounts"
         and hello.get("tree") and hello.get("toolbar") and hello.get("pane"),
         "EMBED: proto 1, our pid, nfua-accounts, tree / toolbar / pane offered", line)
    if not line:                                     # show why, then stop (nothing below can work)
        c.kill()
        print(c.p.stderr.read().decode("utf-8", "replace")[-2500:])
        raise SystemExit(t.finish())
    wid = hello.get("wid", 0)
    pump(0.6)
    t.eq(x_parent(wid), SLOT, "the window is an X child of the host's slot")
    st = c.status()
    lu = st.get("lusrmgr", {})
    t.ok(st.get("embedded") and lu.get("embedded"), "STATUS: embedded", st.get("embedded"))
    t.eq(lu.get("node"), "groups", "opened on Groups (--lusrmgr groups)")
    t.eq((lu.get("tree_shown"), lu.get("menubar_shown")), (False, False), "own tree and menu bar hidden (the host shows them)")
    t.ok("sudo" in lu.get("groups", []), "groups listed from the stand-in")
    t.eq(instance.ask(SOCK, "PING"), None, "no single-instance socket while embedded")

    tree = json.loads(c.ask("@TREE 16", prefix="TREE ") or "[]")
    t.eq(flat(tree), [("0", "Local Users and Groups (Local)"), ("0/0", "Users"), ("0/1", "Groups")],
         "@TREE: Local Users and Groups (Local) > Users, Groups")
    t.eq(c.ask("@TREESEL 0/0"), "OK", "@TREESEL 0/0")
    pump(0.3)
    t.eq(c.status().get("lusrmgr", {}).get("node"), "users", "the host's tree selection switches to Users")
    t.eq(c.ask("SELECT\tgroups"), "OK", "SELECT<TAB>groups")
    sel = c.wait(lambda s: s.startswith("TREESEL "), 3)
    t.eq(sel, "TREESEL 0/1", "the app's own selection is reported back to the host")
    t.ok((c.ask("SELECT\tnowhere") or "").startswith("ERR"), "SELECT of an unknown node: ERR")

    menus = json.loads(c.ask("@MENUS 16", prefix="MENUS ") or "[]")
    titles = [m["title"] for m in menus]
    t.eq(titles, ["&File", "&Action", "&View", "&Help"], "@MENUS: File, Action, View, Help")
    action = {i.get("text"): i for i in (menus[1]["items"] if len(menus) > 1 else [])}
    t.ok("New Group…" in action and action["New Group…"].get("on") is False,
         "Action menu: New Group… greyed (no helper)", list(action))
    view = {i.get("text"): i for i in (menus[2]["items"] if len(menus) > 2 else [])}
    t.ok(view.get("Show all groups", {}).get("chk") is True, "View: Show all groups is a check item")
    tb = json.loads(c.ask("@TOOLBAR 16", prefix="TOOLBAR ") or "[]")
    std = [x.get("std") for x in tb if not x.get("sep")]
    t.eq(std, ["back", "forward", "tree", "refresh", "properties", "help"],
         "@TOOLBAR: real actions with the standard tags (the host uses its own Back / Forward / Help)")
    t.eq(c.ask("@PANE 0"), "OK", "@PANE 0 hides the Actions pane")

    # a dialog: transient for the host's top-level
    t.eq(c.ask("@TREESEL 0/0"), "OK", "back to Users")
    pump(0.3)
    menus = json.loads(c.ask("@MENUS 16", prefix="MENUS ") or "[]")
    action = {i.get("text"): i for i in (menus[1]["items"] if len(menus) > 1 else [])}
    nid = action.get("New User…", {}).get("id")
    t.ok(isinstance(nid, int) and action["New User…"].get("on"), "Action > New User… is there and awake")
    t.eq(c.ask("@TRIGGER %s" % nid), "OK", "@TRIGGER New User…")
    found = []
    end = time.time() + 6
    while time.time() < end and not found:
        pump(0.2)
        found = windows_named("New User")
    t.ok(bool(found), "the New User dialog opened")
    if found:
        t.eq(transient_for(found[0]), TOP, "the dialog is transient for the host's top-level (WM keeps it above)")
    t.ok("addUserDialog" in c.status().get("dialogs", []), "STATUS lists the dialog")

    # a normal copy runs next to the embedded one
    normal = subprocess.Popen(RUN + ["--lusrmgr"], env=dict(os.environ))
    ok = False
    end = time.time() + 15
    while time.time() < end and not ok:
        pump(0.2)
        r = instance.ask(SOCK, "STATUS")
        ok = bool(r) and json.loads(r).get("lusrmgr", {}).get("visible") is True
    t.ok(ok, "a normal copy starts next to the embedded one (own window, own socket)")
    instance.ask(SOCK, "QUIT")
    end = time.time() + 10
    while time.time() < end and normal.poll() is None:
        pump(0.1)
    if normal.poll() is None:
        normal.kill()
    t.eq(normal.poll(), 0, "the normal copy quits cleanly")
    import wire
    state = wire.config_dir("state.json")
    s1 = json.load(open(state)) if os.path.exists(state) else {}
    t.ok(bool(s1.get("lusrmgr")), "the normal copy saved its window place (as always)")

    # the way out
    t.eq(c.ask("@QUIT"), "OK", "@QUIT")
    t.eq(c.ended(10), 0, "the embedded copy ends with exit code 0 (its open dialog too)")
    s2 = json.load(open(state)) if os.path.exists(state) else {}
    t.eq(s2.get("lusrmgr"), s1.get("lusrmgr"), "the embedded copy did not save a window place on its way out")
    c2 = Child(["--lusrmgr", "--embed-into", str(SLOT), "--embed-top", str(TOP)])
    kids.append(c2)
    t.ok(c2.wait(lambda s: s.startswith("EMBED "), 20) is not None, "a second embedded copy starts")
    c2.p.stdin.close()
    t.eq(c2.ended(10), 0, "stdin closed (host gone): it ends with 0")
    s3 = json.load(open(state)) if os.path.exists(state) else {}
    t.eq(s3.get("lusrmgr"), s1.get("lusrmgr"), "nor when its host went away")
    err = c2.p.stderr.read().decode("utf-8", "replace")
    t.ok("Traceback" not in err, "no traceback on the embedded copy's stderr", err[-400:])
finally:
    for k in kids:
        k.kill()
    SB.stop()
testing.qt_exit(t)
