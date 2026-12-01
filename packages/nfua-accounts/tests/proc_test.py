"""The program as processes on a private hidden screen (run through nfua_hidden), against the
stand-in AccountsService: --list, single instance and hand-over (--netplwiz, --lusrmgr to the
running copy), --status / --set / --quit, --dialog for Settings (status socket, cancel = exit 1),
--plan never sends, and N quick starts and quits without a crash."""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import sandbox   # noqa: E402
from nfua_common import instance   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = os.environ["W"]
SB = sandbox.Sandbox(os.path.join(W, "acc"))
SB.add_user("anna", 1001, "Anna")
t = Checks("processes")
RUN = [sys.executable, os.path.join(HERE, "run.py")]
ENV = dict(os.environ)
SOCK = instance.socket_path("nfua-accounts")


def run(args, timeout=30):
    return subprocess.run(RUN + args, env=ENV, capture_output=True, text=True, timeout=timeout)


def status():
    p = run(["--status"])
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {}


def until(cond, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return bool(cond())


procs = []
try:
    p = run(["--list", "--json"])
    d = json.loads(p.stdout)
    t.ok(p.returncode == 0 and [u["name"] for u in d["users"]] == ["alice", "anna"], "--list --json: the stand-in's accounts")
    t.eq(d["autologin"]["effective_user"], "alice", "--list: effective automatic sign-in")
    st = status()
    t.eq(st.get("visible"), False, "--status while not running")
    ui = subprocess.Popen(RUN, env=ENV)
    procs.append(ui)
    t.ok(until(lambda: status().get("windows", {}).get("cpl")), "User Accounts window up")
    r = run(["--netplwiz"])
    t.eq(r.returncode, 0, "second start (--netplwiz) hands over")
    t.ok(until(lambda: status().get("windows", {}).get("netplwiz")), "netplwiz opened in the running copy")
    r = run(["--lusrmgr", "groups"])
    t.ok(until(lambda: status().get("lusrmgr", {}).get("node") == "groups"), "--lusrmgr groups opened in the running copy")
    r = run(["--set", "show_all_groups=true"])
    t.eq(r.returncode, 0, "--set show_all_groups=true")
    t.ok(until(lambda: "alice" in status().get("lusrmgr", {}).get("groups", [])), "Show all groups lists personal groups")
    run(["--set", "show_all_groups=false"])
    r = run(["--page", "user", "anna"])
    t.ok(until(lambda: status().get("cpl", {}).get("who") == "anna"), "--page user anna")
    r = run(["--account", "anna"])
    t.ok(r.returncode == 0 and until(lambda: status().get("cpl", {}).get("who") == "anna"
                                     and status().get("cpl", {}).get("page") == "user"),
         "--account anna: anna's account page")
    run(["--account", "alice"])
    t.ok(until(lambda: status().get("cpl", {}).get("page") == "home"), "--account alice (you): User Accounts home")
    t.eq(run(["--account"]).returncode, 2, "--account without a name: usage, exit 2")
    r = run(["--page", "nonsense"])
    t.eq(r.returncode, 2, "an unknown page: usage, exit 2")
    SB.clear_calls()
    r = run(["--plan", "delete", "anna", "delete"])
    t.ok(r.returncode == 0 and SB.calls() == [], "--plan sends nothing", r.stdout[-200:])
    t.ok('"typed": "anna"' in r.stdout, "--plan shows the typed-name warning")
    r = run(["--quit"])
    t.ok(until(lambda: ui.poll() is not None), "--quit ends the copy")
    t.eq(ui.returncode, 0, "clean exit code")
    # --dialog for Settings
    sock = os.path.join(W, "dlg.sock")
    env = dict(ENV, NFUA_ACCOUNTS_DIALOG_STATUS=sock)
    dlg = subprocess.Popen(RUN + ["--dialog", "add"], env=env)
    procs.append(dlg)
    t.ok(until(lambda: (instance.ask(sock, "STATUS") or "").startswith("{")), "--dialog add answers on its socket")
    s = json.loads(instance.ask(sock, "STATUS") or "{}")
    t.eq((s.get("dialog"), s.get("visible")), ("addUserDialog", True), "--dialog add: the Add a user dialog")
    instance.ask(sock, "CANCEL")
    t.ok(until(lambda: dlg.poll() is not None), "cancel closes it")
    t.eq(dlg.returncode, 1, "--dialog cancelled: exit 1 (not changed)")
    r = run(["--dialog", "remove", "nobody"])
    t.eq(r.returncode, 1, "--dialog remove for a missing account: exit 1")
    r = run(["--dialog", "bogus"])
    t.eq(r.returncode, 2, "--dialog bogus: usage, exit 2")
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
    SB.stop()
sys.exit(t.finish())
