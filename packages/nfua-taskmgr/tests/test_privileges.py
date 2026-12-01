#!/usr/bin/env python3
"""Changes that need root go through polkit (Wave B2 G6, rule X1 / M-49), on a fresh install with a
password sudo where `sudo -n` only failed silently:

  * Run new task > "Create this task with administrative privileges": pkexec (the session's polkit agent
    asks for the password), with the display variables handed on; dismissed / not allowed / no agent
    = a message of its own, never silence; a Claude session never reaches pkexec
  * Services tab: system units start / stop / restart through the system manager's D-Bus API with
    interactive authorization allowed (systemd asks polkit); a refusal or a failed job is reported;
    user units still go through `systemctl --user`; a test session without a stand-in and a Claude
    session never call the real manager
  * Analyze wait chain: the read-only `sudo -n cat` stays, but is asked once per look (not once per
    thread) and an unreadable thread says "not available"
  * Options > Font: a family name with "&" is shown as itself (rule X3), not as an access key

pkexec is the stand-in tests/fakepkexec.py (first on every test session's PATH, harness.py), the system
manager the stand-in tests/fakesystemd1.py on the test's private session bus; nothing real is reached."""
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403


def mode(s, word):
    with open(s.pkexec_mode, "w") as f:
        f.write(word)


def run_admin(s, command):
    s.tm("run")
    dlg = s.wait_dialog("runTask")
    s.tm("settext", "runTask", "command", command)
    s.tm("check", "runTask", "admin", 1)
    s.tm("answer", "runTask", "yes")
    return dlg


def dialog_with(s, text, timeout=6):
    return wait_for(lambda: next((x for x in s.dialogs() if text in (x.get("text") or "") + (x.get("info") or "")), None), timeout)


def close_dialog(s, d):
    if d:
        s.tm("answer", d["name"], "close")
        wait_for(lambda: not any(x["name"] == d["name"] and x.get("text") == d.get("text") for x in s.dialogs()), 3)


def admin_dir(s):
    return os.path.join(s.env["XDG_RUNTIME_DIR"], "nfua", "taskmgr", "admin-" + s.instance) if s.env.get("XDG_RUNTIME_DIR") else ""


def test_run_as_admin():
    s = Session()
    try:
        bdir = os.path.join(s.tmp, "bin")
        os.makedirs(bdir)
        prog = os.path.join(bdir, "tm-runme")
        shutil.copy(DUMMIES, prog)
        s.start()
        s.client("--show", "processes")

        # ---- the password was given: pkexec runs it, with the display variables
        mode(s, "run")
        dlg = run_admin(s, prog + " 0")
        check("Run new task dialog has the administrative privileges box", dlg is not None)
        calls = wait_for(lambda: s.pkexec_calls(), 5) or []
        call = calls[-1] if calls else []
        check("administrative privileges: asked through pkexec (polkit), not sudo",
              len(calls) == 1 and not any("tm-runme" in " ".join(c) for c in s.sudo_calls()), (calls, s.sudo_calls()))
        check("pkexec gets env + the display variables + the full program path + its arguments",
              len(call) >= 4 and os.path.basename(call[0]) == "env" and f"DISPLAY={s.display}" in call
              and call[-2:] == [prog, "0"] and all("=" in a for a in call[1:-2]), call)
        started = wait_for(lambda: s.started_from(bdir), 5)
        check("pkexec stand-in ran it: the program is running", bool(started), started)
        for p in started or []:
            os.kill(int(p), 9)                    # the test's own helper, by PID
        time.sleep(1.0)
        check("a program that ran (and was then ended) gives no refusal message", not any(d["name"] == "adminRefused" for d in s.dialogs()), s.dialogs())
        check("the run dialog closed", not any(d["name"] == "runTask" for d in s.dialogs()))

        # ---- polkit's verdicts: each one a message of its own, with pkexec's own words
        for word, want, said in (("dismiss", "password dialog was closed", "Request dismissed"),
                                 ("refuse", "policy (polkit) did not allow", "Not authorized"),
                                 ("noagent", "no polkit authentication agent", "No authentication agent")):
            mode(s, word)
            n = len(s.pkexec_calls())
            run_admin(s, prog + " 0")
            d = wait_for(lambda: next((x for x in s.dialogs() if x["name"] == "adminRefused"), None), 6)
            check(f"pkexec {word}: reported, never silent", d is not None and "tm-runme" in d["text"] and "administrative privileges" in d["text"], d)
            check(f"pkexec {word}: says why ({want}) and what pkexec said", d is not None and want in d["info"] and said in d["info"], d and d["info"])
            check(f"pkexec {word}: one call, nothing run", len(s.pkexec_calls()) == n + 1 and not s.started_from(bdir), s.pkexec_calls()[n:])
            close_dialog(s, d)
        folder = admin_dir(s)
        check("the status files are gone once reported", folder and os.path.isdir(folder) and os.listdir(folder) == [],
              os.listdir(folder) if folder and os.path.isdir(folder) else folder)
    finally:
        s.close()

    # ---- no pkexec installed: said at once, the dialog stays open
    s = Session()
    try:
        s.start(env={"NFUA_TASKMGR_PKEXEC": ""})
        s.client("--show", "processes")
        run_admin(s, "/bin/true")
        d = dialog_with(s, "could not be started with administrative privileges")
        check("no pkexec: 'not installed' is said", d is not None and "pkexec" in d["text"] and "not installed" in d["text"], d)
        close_dialog(s, d)
        check("no pkexec: the run dialog stays open for another try", s.wait_dialog("runTask", 3) is not None, s.dialogs())
        s.tm("answer", "runTask", "no")
        # the real (set-user-ID) pkexec is refused inside a test even when it is named
        real = shutil.which("pkexec", path="/usr/bin:/bin")
        if real and os.stat(real).st_mode & 0o4000:
            s.client("--quit")
            s.app.wait(5)
            s.start(env={"NFUA_TASKMGR_PKEXEC": real})
            s.client("--show", "processes")
            run_admin(s, "/bin/true")
            d = dialog_with(s, "does not use the real pkexec")
            check("a test session never uses the real set-user-ID pkexec", d is not None, s.dialogs())
            close_dialog(s, d)
            s.tm("answer", "runTask", "no")
    finally:
        s.close()

    # ---- an agent session (CLAUDE*, ANTIGRAVITY_*, AGY_*): never pkexec
    for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        s = Session(extra_env={marker: "1"})
        try:
            s.start()
            s.client("--show", "processes")
            mode(s, "run")
            run_admin(s, "/bin/true")
            d = dialog_with(s, "automation session")
            check(f"{marker}: administrative task refused with a reason", d is not None and marker in d["text"], d)
            check(f"{marker}: pkexec never called", s.pkexec_calls() == [], s.pkexec_calls())
            close_dialog(s, d)
            s.tm("answer", "runTask", "no")
        finally:
            s.close()


def units_file(s):
    units = os.path.join(s.tmp, "units.json")
    json.dump({"system": {"tm-p-a.service": {"desc": "Plain service", "active": "active", "sub": "running", "pid": 4111},
                          "tm-p-auth.service": {"desc": "Needs the password", "active": "inactive", "auth": "interactive"},
                          "tm-p-locked.service": {"desc": "Policy says no", "active": "active", "sub": "running", "pid": 900, "refuse": True},
                          "tm-p-fails.service": {"desc": "Fails to start", "active": "inactive", "result": "failed"}},
               "user": {"tm-p-u.service": {"desc": "User service", "active": "active", "sub": "running", "pid": 4999}}}, open(units, "w"))
    return units


def status_of(s, key):
    return next((r for r in s.dump().get("data", {}).get("rows", []) if r["key"] == key), {}).get("status")


def test_services_polkit():
    s = Session()
    units = units_file(s)
    env = s.fake_system_manager(units)
    check("stand-in system manager on the private bus", env is not None)
    if env is None:
        s.close()
        return
    try:
        s.start(env=env)
        s.tab("services")
        wait_for(lambda: status_of(s, "system:tm-p-a.service"), 8)
        calls = lambda: [c for c in s.system_manager_calls(units) if c["method"] != "Subscribe"]   # noqa: E731

        s.tm("tabcmd", "stop", "system:tm-p-a.service")
        s.wait_dialog("confirmService")
        s.answer("confirmService", "yes")
        ok = wait_for(lambda: status_of(s, "system:tm-p-a.service") == "Stopped", 6)
        c = calls()
        check("system stop: StopUnit on the system manager's bus, interactive authorization allowed",
              ok and c and c[-1] == {"method": "StopUnit", "args": ["tm-p-a.service", "replace"], "interactive": True}, c)
        check("system stop: no sudo, no systemctl stop", not any("systemctl" in " ".join(x) for x in s.sudo_calls())
              and not any(x[:1] == ["stop"] for x in (json.loads(l) for l in open(units + ".log"))), s.sudo_calls())
        check("subscribed for the job's result", any(x["method"] == "Subscribe" for x in s.system_manager_calls(units)))

        s.tm("tabcmd", "start", "system:tm-p-auth.service")
        ok = wait_for(lambda: status_of(s, "system:tm-p-auth.service") == "Running", 6)
        check("a unit that needs the password starts (polkit may ask: the flag is set)", ok and not s.dialogs(), (status_of(s, "system:tm-p-auth.service"), s.dialogs()))

        s.tm("tabcmd", "restart", "system:tm-p-a.service")
        s.wait_dialog("confirmService")
        s.answer("confirmService", "yes")
        ok = wait_for(lambda: calls() and calls()[-1]["method"] == "RestartUnit", 5)
        check("system restart: RestartUnit", ok and status_of(s, "system:tm-p-a.service") in ("Running", None) or ok, calls()[-1:])

        s.tm("tabcmd", "stop", "system:tm-p-locked.service")
        s.wait_dialog("confirmService")
        s.answer("confirmService", "yes")
        d = dialog_with(s, "could not be stopped")
        check("polkit says no: reported with the reason", d is not None and "Not allowed" in d["text"] and "Access denied" in d["text"], d)
        close_dialog(s, d)
        check("polkit says no: still shown as Running", status_of(s, "system:tm-p-locked.service") == "Running")

        s.tm("tabcmd", "start", "system:tm-p-fails.service")
        d = dialog_with(s, "could not be started")
        check("a job that fails: reported with its result", d is not None and "\"failed\"" in d["text"], d)
        close_dialog(s, d)
        check("the failed unit is shown as Failed", wait_for(lambda: status_of(s, "system:tm-p-fails.service") == "Failed", 4))

        s.tm("tabcmd", "restart", "user:tm-p-u.service")
        s.wait_dialog("confirmService")
        s.answer("confirmService", "yes")
        ok = wait_for(lambda: ["--user", "restart", "tm-p-u.service"] in [json.loads(l) for l in open(units + ".log")], 5)
        check("user units: systemctl --user (no rights needed), not the system manager",
              ok and not any(x["args"][:1] == ["tm-p-u.service"] for x in calls()), calls()[-2:])
    finally:
        s.close()

    # a test session that names no stand-in bus never reaches the real system manager
    s = Session()
    units = units_file(s)
    try:
        s.start(env={"NFUA_TASKMGR_SYSTEMCTL": os.path.join(HERE, "fakesystemctl.py"), "FAKE_UNITS": units})
        s.tab("services")
        wait_for(lambda: status_of(s, "system:tm-p-a.service"), 8)
        s.tm("tabcmd", "stop", "system:tm-p-a.service")
        s.wait_dialog("confirmService")
        s.answer("confirmService", "yes")
        d = dialog_with(s, "does not reach the real system manager")
        check("test session without a stand-in bus: refused, said so", d is not None, s.dialogs())
        close_dialog(s, d)
        check("...and nothing was stopped", status_of(s, "system:tm-p-a.service") == "Running" and not s.sudo_calls(), s.sudo_calls())
    finally:
        s.close()

    # an agent session (CLAUDE*, ANTIGRAVITY_*, AGY_*): no system manager call at all
    for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        s = Session(extra_env={marker: "1"})
        units = units_file(s)
        env = s.fake_system_manager(units)
        try:
            s.start(env=env or {})
            s.tab("services")
            wait_for(lambda: status_of(s, "system:tm-p-a.service"), 8)
            s.tm("tabcmd", "start", "system:tm-p-auth.service")
            d = dialog_with(s, "automation session")
            check(f"{marker}: system service change refused with a reason", d is not None and marker in d["text"], d)
            close_dialog(s, d)
            check(f"{marker}: the system manager was never called", [c for c in s.system_manager_calls(units) if c["method"] != "Subscribe"] == [],
                  s.system_manager_calls(units))
        finally:
            s.close()


def test_wait_chain_sudo_once():
    try:
        scope = int(open("/proc/sys/kernel/yama/ptrace_scope").read())
    except (OSError, ValueError):
        scope = 0
    if scope < 1:                                          # another process's system call is readable without rights here
        print("   (wait chain: ptrace_scope 0, every system call readable: nothing to ask sudo for, part skipped)")
        return
    s = Session(extra_env={"NFUA_TASKMGR_NO_SUDO": ""})     # the app may ask the sudo stand-in (it refuses: a password sudo)
    try:
        s.start()
        marker = f"tmthreads{os.getpid()}"
        p = s.spawn(["python3", "-c", "import threading, time\n"
                     "for _ in range(4): threading.Thread(target=time.sleep, args=(300,), daemon=True).start()\n"
                     f"time.sleep(300)  # {marker}"])
        wait_for(lambda: len(os.listdir(f"/proc/{p.pid}/task")) >= 5, 5)
        s.tab("details")
        s.refresh()
        time.sleep(1.2)                                    # the next snapshot has it
        s.refresh()
        s.tm("tabcmd", "waitchain", p.pid)
        dlg = wait_for(lambda: next((x for x in s.dialogs() if x["name"] == "waitChain" and x.get("tree")), None), 8)
        tree = (dlg or {}).get("tree", [])
        asked = [c for c in s.sudo_calls() if c[:2] == ["-n", "cat"]]
        check("password sudo: the wait chain asks sudo once per look, not once per thread (5 threads)", dlg and len(asked) == 1, (len(asked), asked[:3]))
        check("an unreadable thread says the details are not available (administrator rights)",
              tree and all("not available" in r["c1"] and "administrator" in r["c1"] for r in tree if r["depth"] == 0 or "Thread" in r.get("c0", "")), tree[:3])
        s.tm("answer", "waitChain", "yes")
    finally:
        s.close()


def test_wait_chain_async_and_no_self_kill():
    """P1-19: wait-chain analysis runs off the GUI thread, supports cancellation, and an active
    analysis/modal job is NEVER self-killed by a second launch after 2.5 s."""
    s = Session(extra_env={"NFUA_TASKMGR_TEST_WAITCHAIN_DELAY_MS": "3500"})
    try:
        s.start()
        me = s.app.pid
        target = s.spawn(["python3", "-c", "import time; time.sleep(300)"])
        s.tab("details")
        s.refresh()
        time.sleep(1.1)
        s.refresh()
        # 1. Off-GUI responsiveness & cancellation
        s.tm("tabcmd", "waitchain", target.pid)
        dlg_early = s.wait_dialog("waitChain", 2)
        check("wait chain opens immediately while worker runs in background",
              dlg_early is not None and "Analyzing" in (dlg_early.get("text") or ""), dlg_early)
        rc, _, took = s.client("--status")
        check("GUI thread stays responsive during wait-chain worker (< 0.5 s)", rc == 0 and took < 0.5, (rc, took))
        # Cancel while running by closing the dialog
        s.tm("answer", "waitChain", "close")
        check("cancelling closes dialog cleanly", wait_for(lambda: not s.dialogs(), 3))

        # 2. Active job protects instance from 2.5 s self-kill even during a >2.5 s stall
        s.tm("tabcmd", "waitchain", target.pid)
        s.wait_dialog("waitChain", 2)
        s.tm("stall", 3200)
        rc2, out2, took2 = s.client("--status")
        check("second launch waits instead of killing active analysis instance (P1-19)",
              rc2 == 0 and alive(me) and s.app.pid == me and '"running":true' in out2.replace(" ", ""), (rc2, took2, alive(me)))
        dlg_done = wait_for(lambda: next((x for x in s.dialogs() if x["name"] == "waitChain" and x.get("tree")), None), 6)
        check("wait chain completes after stall/delay", dlg_done is not None and bool(dlg_done.get("tree")), dlg_done)
        if dlg_done:
            s.tm("answer", "waitChain", "yes")
    finally:
        s.close()


def test_font_menu_ampersand():
    s = Session()
    try:
        cfg = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(cfg, "config.ini"), "w") as f:
            f.write("[font]\nfamily=Sans & Serif Test\nsize=9\n")
        s.start()
        r = s.tm("menushot", "Options/Font", os.path.join(s.tmp, "font-menu.png")) or {}
        texts = [x.get("text") for x in r.get("menu", {}).get("rows", [])]
        check("Options > Font: a family with '&' is written '&&' (shown as itself, not an access key)",
              "Sans && Serif Test" in texts and "Sans & Serif Test" not in texts, texts)
    finally:
        s.close()


def main():
    which = sys.argv[1:] or ["admin", "services", "waitchain", "asyncwait", "font"]
    if "admin" in which:
        test_run_as_admin()
    if "services" in which:
        test_services_polkit()
    if "waitchain" in which:
        test_wait_chain_sudo_once()
    if "asyncwait" in which:
        test_wait_chain_async_and_no_self_kill()
    if "font" in which:
        test_font_menu_ampersand()
    return summary("privileges")


if __name__ == "__main__":
    sys.exit(main())
