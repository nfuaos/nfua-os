#!/usr/bin/python3
"""Computer Management on the hidden screen with stand-in apps (tests/standin_app.py through the
proposed embed helper): hosting, merged menus / toolbar / tree, keyboard focus both ways with real
keys and clicks, dialogs, the own-window fallback, not installed / not available pages, a crash
and a restart, a start that never shows, Local Users and Groups, Performance, options, the command
line while running, and nothing left behind. Inside nfua_hidden only (tests/all.sh)."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common import instance  # noqa: E402
from nfua_common.testing import keys, mouse  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "spike"))
import xlib  # noqa: E402

t = Checks("nfua-compmgmt gui")
home = os.environ["HOME"]
fake = os.path.join(home, "fake")
log = os.path.join(home, "standin.log")
subprocess.run([sys.executable, os.path.join(HERE, "make_apps.py"), fake, "--tree", "taskschd", "--pane", "services",
                "taskschd", "--no-hook", "devmgmt", "--mode", "eventvwr=noshow", "--installed", "fsmgmt", "--samba"],
               check=True)
env = dict(os.environ, NFUA_COMPMGMT_APPS=os.path.join(fake, "apps"),
           NFUA_COMPMGMT_BIN=os.path.join(fake, "bin"), STANDIN_LOG=log, NFUA_COMPMGMT_READY_TIMEOUT_MS="3000",
           NFUA_COMPMGMT_USERS_FIXTURE=os.path.join(HERE, "fixtures", "users.json"),
           NFUA_COMPMGMT_SAMBA_BIN=os.path.join(fake, "samba"), NFUA_COMPMGMT_SMBD_RUNNING="1",
           NFUA_COMPMGMT_SESSIONS_FIXTURE=os.path.join(HERE, "fixtures", "smbstatus.json"),
           STANDIN_SLOW_SAMBA=os.path.join(home, "slow-samba"))
SOCK = instance.socket_path("nfua-compmgmt")
proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py")], env=env)


def ask(line, timeout=5):
    return instance.ask(SOCK, line, timeout=timeout)


def status():
    r = ask("STATUS", 10)
    if not r or not r.startswith("{"):
        print("STATUS got %r; Computer Management %s" % (r, "exited %s" % proc.poll() if proc.poll() is not None
                                                          else "runs but does not answer"), flush=True)
        os.system("cat /proc/%d/wchan; echo; cat /proc/%d/status | head -3" % (proc.pid, proc.pid))
    return json.loads(r)


def ok_json(line):
    r = ask(line)
    return json.loads(r[3:]) if r and r.startswith("OK ") else None


def host_state(snap):
    r = ok_json("HOSTSEND\t%s\tSTATE" % snap)
    return json.loads(r[3:]) if r and r.startswith("OK ") else None


def wait(fn, secs=10.0, step=0.1):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def node(key, ready=True, secs=10):
    ask("NODE\t" + key)
    snap = key.split(":")[0]
    if ready:
        return wait(lambda: status()["hosted"].get(snap, {}).get("state") == "ready", secs)
    return True


def centre(r, base=(0, 0)):
    return base[0] + r[0] + r[2] // 2, base[1] + r[1] + r[3] // 2


def items(menu):
    out = []
    for i in menu or []:
        if isinstance(i, dict):
            out.append(i["text"])
            out += items(i.get("sub"))
    return out


def enabled(menu, text):
    for i in menu or []:
        if isinstance(i, dict):
            if i["text"] == text:
                return i["enabled"]
            r = enabled(i.get("sub"), text)
            if r is not None:
                return r
    return None


t.ok(wait(lambda: ask("PING", 1) == "OK", 15), "Computer Management starts and answers")
st = wait(lambda: status() if status().get("visible") else None, 10)
t.eq(st["node"], "compmgmt", "opens on Computer Management (Local)")
t.eq(st["page_rows"], ["systemtools", "storage", "servicesapps"], "the root page lists its three folders in order")
tree = ok_json("TREE")
top = tree[0]
t.eq([c["text"] for c in top["children"]], ["System Tools", "Storage", "Services and Applications"], "tree top level")
t.eq([c["text"] for c in top["children"][0]["children"]],
     ["Task Scheduler", "Event Viewer", "Shared Folders", "Local Users and Groups", "Performance", "Device Manager"],
     "System Tools children")
win_id = keys.find_window("Computer Management", 5)
keys.target(win_id)
t.ok(keys.wait_active(win_id, 5), "the window is active")

# ------------------------------------------------------------------ a hosted app (Services stand-in)
t.ok(node("services"), "Services: the hosted app is ready")
st = status()
h = st["hosted"]["services"]
t.ok(h["ready_s"] is not None and h["ready_s"] < 5, "ready in under 5 s", detail=h["ready_s"])
t.ok(h["pane"] and not st["actions_pane_visible"], "the app draws its own Actions pane, ours is hidden")
hs = host_state("services")
t.ok(hs and not hs["menubar_visible"] and not hs["toolbar_visible"], "the app's menu bar and toolbar are hidden")
parent, _ = xlib.tree(hs["wid"])
geo = xlib.geometry(hs["wid"])
t.ok(geo and list(geo[:4]) == h["slot_rect"], "the app's window fills the slot", detail=(geo, h["slot_rect"]))
act = ok_json("MENU\tAction")
t.eq(items(act), ["Refresh", "Properties", "Delete", "Count"], "Action menu = the app's Action menu")
t.eq(enabled(act, "Delete"), False, "the app's greyed item is greyed in our menu")
t.ok("Export List..." in items(ok_json("MENU\tFile")) and "Exit" in items(ok_json("MENU\tFile"))
     and items(ok_json("MENU\tFile")).count("Exit") == 1, "File: the app's items without its Exit, our Exit once")
t.ok("Detail" in items(ok_json("MENU\tView")) and "Customize..." in items(ok_json("MENU\tView")), "View: ours + the app's")
t.ok("About Services" in items(ok_json("MENU\tHelp")), "Help: the app's About appended")
t.eq(wait(lambda: status()["snap_toolbar"], 3), ["Scan for changes"], "toolbar: the app's own buttons follow ours (Back / Help / Refresh / "
     "Properties are MMC's and not repeated)")
t.eq(ask("TRIGGER\tAction\tRefresh"), "OK", "Action > Refresh")
t.ok(wait(lambda: host_state("services")["refresh"] == 1, 3), "... triggered the app's own Refresh")
t.eq(ask("ACT\trefresh"), "OK", "our Refresh button")
t.ok(wait(lambda: host_state("services")["refresh"] == 2, 3), "... acts on the app's Refresh too")

# ------------------------------------------------------------------ keyboard focus with real clicks and keys
st = status()
slot = st["hosted"]["services"]["slot_rect"]
hs = host_state("services")
tree_pt = (slot[0] - 150, slot[1] + 300)          # inside our console tree, below the items
mouse.click(*centre(hs["edit_rect"], slot[:2]))
time.sleep(0.4)
mouse.move(*tree_pt)
time.sleep(0.2)
keys.type_text("abc", window=0)
time.sleep(0.4)
t.eq(host_state("services")["edit"], "abc", "click into the app, pointer away: typing reaches the app")
t.eq(status()["focus_owner"], "services", "the app owns the keyboard")
keys.press("ctrl+k", window=0)
t.ok(wait(lambda: host_state("services")["shortcut"] == 1, 2), "the app's shortcut works with its menu bar hidden")
keys.press("alt+a", window=0)
t.ok(wait(lambda: status()["popup"] == "&Action", 2), "Alt+A in the app opens OUR Action menu", detail=status()["popup"])
keys.press("Escape", window=0)
time.sleep(0.4)
# back to our tree: click the Services item, press Up: the tree moves, the app gets nothing
svc = ok_json("TREE")
mouse.click(slot[0] - 300, slot[1] + 20)          # our tree, top rows
time.sleep(0.4)
ask("NODE\tservices")
time.sleep(0.3)
mouse.move(*centre(hs["edit_rect"], slot[:2]))    # pointer over the app while we type
time.sleep(0.2)
keys.press("Down", window=0)
time.sleep(0.5)
st = status()
t.eq(st["node"], "wmimgmt", "click on our tree, pointer over the app: Down moves OUR tree")
t.eq(host_state("services")["edit"], "abc", "... and the app got no key")
t.ok(st["focus_owner"] is None, "we own the keyboard again")
t.ok(node("services"), "back on Services")
del svc

# ------------------------------------------------------------------ our Properties follows the app's (wave B2)
t.eq(status()["enabled"]["properties"], True, "the app's Properties is on: ours too")
t.eq(ask("HOSTSEND\tservices\tPROPS 0")[:2], "OK", "the app greys its own Properties (nothing selected)")
t.ok(wait(lambda: status()["enabled"]["properties"] is False, 3), "... our toolbar Properties greys at once (not stale)",
     detail=status()["enabled"])
ask("HOSTSEND\tservices\tPROPS 1")
t.ok(wait(lambda: status()["enabled"]["properties"] is True, 3), "... and comes back with the app's")

# ------------------------------------------------------------------ a dialog of the app
t.eq(ask("ACT\tproperties"), "OK", "our Properties button")
dlg = wait(lambda: host_state("services")["dialog"], 3)
t.ok(dlg, "... opens the app's Properties dialog")
if dlg:
    t.eq(xlib.window_prop(dlg, "WM_TRANSIENT_FOR"), win_id, "the dialog is transient for Computer Management")
    t.ok(wait(lambda: xlib.active_window() == dlg, 3), "the dialog is active")
    keys.type_text("x", window=0)
    t.ok(wait(lambda: host_state("services")["dialog_text"] == "x", 2), "typing goes into the dialog")
    keys.press("Escape", window=0)
    t.ok(wait(lambda: not host_state("services")["dialog"], 3), "Escape closes it")

# ------------------------------------------------------------------ the app's own tree in our tree
t.ok(node("taskschd"), "Task Scheduler stand-in ready")
tr = wait(lambda: [c for c in ok_json("TREE")[0]["children"][0]["children"] if c["key"] == "taskschd"
                   and c["children"]], 3)
kids = tr[0]["children"] if tr else []
t.eq([c["text"] for c in kids], ["Task Scheduler Library", "Other"], "its single root is our node; its items under it")
t.eq([c["text"] for c in kids[0]["children"]] if kids else None, ["Vendor", "Shell"], "deeper items too")
t.eq(ask("NODE\ttaskschd:0/0"), "OK", "select Task Scheduler Library in our tree")
t.ok(wait(lambda: host_state("taskschd")["nav"] == "Task Scheduler Library", 3), "... the app selects it")
t.eq(ask("HOSTSEND\ttaskschd\tNAVSELECT\tOther")[:2], "OK", "the app selects Other itself")
t.ok(wait(lambda: status()["node"] == "taskschd:0/1", 3), "... our tree follows", detail=status()["node"])
t.ok(not host_state("taskschd")["nav_visible"], "the app's own tree is hidden")

# ------------------------------------------------------------------ app without the hook
t.ok(node("devmgmt", ready=False), "Device Manager (no hook)")
time.sleep(0.5)
st = status()
t.ok("devmgmt" not in st["hosted"], "not hosted")
t.ok(enabled(ok_json("MENU\tAction"), "Open Device Manager"), "Action > Open Device Manager")
t.eq(ask("TRIGGER\tAction\tOpen Device Manager"), "OK", "... opens it")
t.ok(wait(lambda: os.path.exists(log) and "devmgmt window" in open(log).read(), 5), "... in its own window")
t.ok(st["actions_pane_visible"], "our Actions pane is back for a page without its own")

# ------------------------------------------------------------------ not installed / not available / never shows
t.ok(node("fsmgmt", ready=False), "Shared Folders")
time.sleep(0.3)
t.eq(status()["page_rows"], ["fsmgmt/shares", "fsmgmt/sessions", "fsmgmt/openfiles"], "Shares / Sessions / Open Files")
ask("NODE\tfsmgmt/shares")
t.ok(wait(lambda: status()["reading"] == 0 and status()["page_rows"] not in ([""], None), 5), "Shares read (in the background)")
st = status()
t.eq(st["page_rows"], ["Documents", "print$", "printers"], "Shares: smb.conf + users' shares")
t.eq(st["status_text"], "3 shares, read-only", "status bar")
t.eq(enabled(ok_json("MENU\tAction"), "New Share..."), False, "New Share... greyed")
t.eq(enabled(ok_json("MENU\tAction"), "Stop Sharing"), False, "Stop Sharing greyed")
t.ok(enabled(ok_json("MENU\tAction"), "Advanced sharing settings..."), "Advanced sharing settings... enabled")
t.eq(ask("PAGEROW\tprinters"), "OK", "select the printers share")
t.eq(status()["enabled"]["properties"], False, "no Properties for a share of smb.conf")
t.eq(ask("PAGEROW\tDocuments"), "OK", "select Documents (a user's share)")
t.eq(status()["enabled"]["properties"], True, "Properties enabled")
ask("ACT\tproperties")
slog = os.path.join(fake, "sharing.log")
t.ok(wait(lambda: os.path.exists(slog) and "--properties " + os.path.join(fake, "Documents") in open(slog).read(), 4),
     "Properties opens nfua-sharing's own sharing properties of the folder")
# a slow testparm (the stand-in sleeps 3 s while the flag file is there): the window keeps answering
slow = os.path.join(home, "slow-samba")
open(slow, "w").close()
t0 = time.monotonic()
t.eq(ask("ACT\trefresh"), "OK", "Refresh with a slow testparm")
t.ok(ask("PING", timeout=2) == "OK" and time.monotonic() - t0 < 1.5,
     "the window is not blocked while Shared Folders reads (worker thread)", detail=round(time.monotonic() - t0, 2))
t.ok(status()["reading"] >= 1, "... it reads in the background")
t.eq(status()["page_rows"], ["Documents", "print$", "printers"], "... the old rows stay until the answer")
os.remove(slow)
t.ok(wait(lambda: status()["reading"] == 0, 8), "... the read ends")
t.eq(status()["page_rows"], ["Documents", "print$", "printers"], "... and the rows are the new answer")
ask("NODE\tfsmgmt/sessions")
wait(lambda: status()["reading"] == 0 and status()["page_rows"] not in ([""], None), 5)
t.eq(len(status()["page_rows"]), 1, "Sessions: one (fixture)")
ask("NODE\tfsmgmt/openfiles")
wait(lambda: status()["reading"] == 0 and status()["page_rows"] not in ([""], None), 5)
t.eq(status()["page_rows"], ["/home/alice/Documents/report.odt"], "Open Files")
t.eq(enabled(ok_json("MENU\tAction"), "Disconnect All Open Files"), False, "Disconnect All Open Files greyed")
ask("NODE\twmimgmt")
time.sleep(0.3)
t.eq(status()["node"], "wmimgmt", "WMI Control page")
t.eq(status()["snap_toolbar"], [], "no app buttons on a page of ours")
t.ok(not any(x in items(ok_json("MENU\tAction")) for x in ("Refresh", "Count", "Scan for changes")) and
     "Detail" not in items(ok_json("MENU\tView")), "no app menu items on a page of ours")
ask("NODE\teventvwr")
r = wait(lambda: status()["hosted"].get("eventvwr", {}).get("state") == "failed", 8)
t.ok(r, "an app that never shows its window: given up after the time limit")
t.ok("did not show its window" in status()["hosted"]["eventvwr"]["reason"], "... with the reason")
pid = status()["hosted"]["eventvwr"]["pid"]
t.eq(pid, 0, "... and its process ended")

# ------------------------------------------------------------------ a crash and a restart
node("services")
pid = status()["hosted"]["services"]["pid"]
os.kill(pid, signal.SIGKILL)
t.ok(wait(lambda: status()["hosted"]["services"]["state"] == "ended", 5), "the app was killed: noticed")
t.ok("stopped unexpectedly" in status()["hosted"]["services"]["reason"], "'stopped unexpectedly'")
t.ok(ask("PING") == "OK", "Computer Management lives on")
ask("HOSTRESTART\tservices")
t.ok(wait(lambda: status()["hosted"]["services"]["state"] == "ready", 8), "Start again: ready")
t.ok(status()["hosted"]["services"]["pid"] not in (0, pid), "... a new process")

# ------------------------------------------------------------------ Action pane toggle reaches the app's pane, unsaved
t.eq(ask("SET actions_pane false")[:2], "OK", "--set actions_pane false while running")
t.ok(wait(lambda: host_state("services")["pane"] is False, 3), "the app's own pane hides")
t.ok(host_state("services")["actions_pane"] is True, "... without changing the app's own setting")
ask("SET actions_pane true")
t.ok(wait(lambda: host_state("services")["pane"] is True, 3), "and shows again")

# ------------------------------------------------------------------ Local Users and Groups, Performance
ask("NODE\tlusrmgr/users")
time.sleep(0.3)
st = status()
t.eq(st["page_rows"], ["alice", "bob", "daemon", "kiosk", "nobody", "root", "syslog"], "Users, sorted by name as Windows")
t.eq(st["status_text"], "7 accounts (3 people), read-only", "status bar count")
t.eq(st["enabled"]["properties"], False, "Properties greyed without a selection")
t.eq(ask("PAGEROW\talice"), "OK", "select alice")
t.eq(status()["enabled"]["properties"], True, "Properties enabled")
t.eq(enabled(ok_json("MENU\tAction"), "New User..."), False, "New User... greyed (Settings > Accounts)")
ask("ACT\tproperties")
t.ok(wait(lambda: status()["dialog"] == "alice Properties", 3), "alice Properties opens (read-only)")
keys.press("Escape", window=0)
ask("NODE\tlusrmgr/groups")
time.sleep(0.3)
t.eq(len(status()["page_rows"]), 12, "Groups: 12")
ask("NODE\tperfmon")
p = wait(lambda: (status()["perf"] or {}).get("cpu") is not None, 4)
t.ok(p, "Performance: % processor time measured")
pf = status()["perf"]
t.ok(0 <= pf["mem_pct"] <= 100 and pf["total"] > 0 and pf["procs"] > 10, "memory and processes", detail=pf)

# ------------------------------------------------------------------ back / forward / up
t.eq(ask("ACT\tback"), "OK", "Back")
t.eq(status()["node"], "lusrmgr/groups", "... to Groups")
t.eq(ask("ACT\tforward"), "OK", "Forward")
t.eq(status()["node"], "perfmon", "... to Performance")
t.eq(ask("ACT\tup"), "OK", "Up One Level")
t.eq(status()["node"], "systemtools", "... to System Tools")

# ------------------------------------------------------------------ the command line while it runs
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "diskmgmt.msc"], env=env, capture_output=True,
                   text=True, timeout=20)
t.eq(r.returncode, 0, "nfua-compmgmt diskmgmt.msc while running")
t.ok(wait(lambda: status()["node"] == "diskmgmt", 3), "... shows Disk Management in the open window")
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"], env=env, capture_output=True,
                   text=True, timeout=20)
st = json.loads(r.stdout)
t.ok(st["running"] and st["node"] == "diskmgmt", "--status while running")
pids = [h["pid"] for h in st["hosted"].values() if h["pid"]]
t.ok(len(pids) >= 3, "three hosted apps running", detail=pids)

# ------------------------------------------------------------------ quit: nothing left
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--quit"], env=env, timeout=20)
try:
    proc.wait(10)
except subprocess.TimeoutExpired:
    proc.kill()
t.eq(proc.returncode, 0, "--quit: Computer Management left (exit 0)")


def alive(p):
    try:
        with open("/proc/%d/stat" % p) as f:
            return f.read().split()[2] != "Z"
    except OSError:
        return False


t.ok(wait(lambda: not any(alive(p) for p in pids), 5), "every hosted app left with it")
sys.exit(t.finish())
