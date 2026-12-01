#!/usr/bin/env python3
"""The command line without a screen: --resolve, --exec (through the NFUA_RUN_DRYRUN stand-in),
--status / --get / --set / --clear-history while no box is open, the history rules."""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox, HERE  # noqa: E402

import resolver  # noqa: E402
import wire  # noqa: E402

from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run cli")
sb = Sandbox()
RUN = os.path.join(HERE, "run.py")


def run(*args, env=None):
    e = dict(sb.env)
    e.update(env or {})
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, RUN, *args], env=e, capture_output=True, text=True, timeout=30)
    p.ms = (time.monotonic() - t0) * 1000
    return p


def resolve_cli():
    p = run("--resolve", "notepad", "~/notes.txt")
    r = json.loads(p.stdout)
    t.ok(p.returncode == 0 and r["ok"] and r["argv"] == [sb.app("notepad"), sb.home + "/notes.txt"],
         "--resolve notepad ~/notes.txt -> JSON, exit 0", p.stdout + p.stderr)
    p = run("--resolve", "xyzzy")
    r = json.loads(p.stdout)
    t.ok(p.returncode == 1 and not r["ok"] and r["kind"] == "notfound", "--resolve xyzzy -> JSON ok=false, exit 1", p.stdout)
    p = run("--resolve")
    t.ok(p.returncode == 2 and "needs the text" in p.stderr, "--resolve without text -> exit 2", p.stderr)
    p = run("--resolve", "poweroff")
    r = json.loads(p.stdout)
    t.ok(r["kind"] == "power" and r["argv"] == [sb.app("shutdown_box")], "--resolve poweroff -> the box", p.stdout)
    t.eq(sb.launches(), [], "--resolve launches nothing")
    p = run("--bogus")
    t.ok(p.returncode == 2, "unknown option -> exit 2", p.stderr)


def exec_cli():
    p = run("--exec", "calc")
    got = sb.launches()
    t.ok(p.returncode == 0 and got and got[-1]["argv"] == [sb.app("calc")], "--exec calc -> stand-in launch, exit 0", (p.stderr, got))
    t.ok(got and got[-1]["cwd"] == sb.home, "launch: home is the working folder", got)
    n = len(sb.launches())
    p = run("--exec", "xyzzy")
    t.ok(p.returncode == 1 and p.stderr.strip() == "nfua-run: " + resolver.NOT_FOUND % "xyzzy",
         "--exec xyzzy -> exit 1 with the 'was not found' line", p.stderr)
    t.eq(len(sb.launches()), n, "--exec xyzzy launches nothing")
    p = run("--exec", "gpedit")
    t.ok(p.returncode == 1 and "Group Policy" in p.stderr, "--exec gpedit -> exit 1, says why", p.stderr)
    p = run("--exec", "shutdown", "/s")
    got = sb.launches()
    t.ok(p.returncode == 0 and got[-1]["argv"] == [sb.app("shutdown_now")], "--exec shutdown /s -> the notice stand-in only", got[-1:])
    p = run("--exec", "sudo poweroff")
    t.ok(sb.launches()[-1]["argv"] == [sb.app("shutdown_box")], "--exec 'sudo poweroff' -> the box stand-in only", sb.launches()[-1:])
    p = run("--exec", "shutdown", "/r")
    t.ok(sb.launches()[-1]["argv"] == [sb.app("shutdown_box"), "restart"], "--exec shutdown /r -> box stand-in with restart", sb.launches()[-1:])
    p = run("--exec", "logoff")
    t.ok(sb.launches()[-1]["argv"] == [sb.app("shutdown_box"), "signout"], "--exec logoff -> box stand-in with signout", sb.launches()[-1:])
    p = run("--exec", "~/Downloads")
    t.ok(sb.launches()[-1]["argv"][-1] == sb.home + "/Downloads", "--exec folder -> Explorer stand-in", sb.launches()[-1:])
    p = run("--exec", "example.com")
    t.ok(sb.launches()[-1]["argv"] == ["xdg-open", "https://example.com"], "--exec URL -> opener stand-in (never a browser)", sb.launches()[-1:])
    p = run("--exec", "consoletool | consoletool")
    t.ok(sb.launches()[-1]["argv"][:3] == ["xfce4-terminal", "--hold", "-x"], "--exec shell line -> terminal + sh -c", sb.launches()[-1:])
    p = run("--exec", "calc", env={"QT_SCREEN_SCALE_FACTORS": "2", "DESKTOP_STARTUP_ID": "x", "CLAUDECODE": "1",
                                   "ANTIGRAVITY_AGENT": "1", "AGY_SESSION": "1"})
    rec = sb.launches()[-1]
    t.ok(rec["env_has_qt_scale"] and not rec["env_has_highdpi_off"], "started programs keep the session's Qt scale", rec)
    import launch as _launch
    saved_env = dict(os.environ)
    try:
        os.environ.update({"CLAUDECODE": "1", "ANTIGRAVITY_AGENT": "1", "AGY_SESSION": "1", "NFUA_RUN_TEST": "1"})
        cenv = _launch.child_env()
        t.ok(not any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "NFUA_RUN_")) for k in cenv),
             "child_env drops agent markers and NFUA_RUN_ vars", sorted(cenv))
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
    p = run("--exec")
    t.ok(p.returncode == 2, "--exec without text -> exit 2", p.stderr)
    t.eq(sb.ran(), [], "no stand-in was really started by --exec")
    # without the dry-run switch, --exec really starts: done once, with a stand-in only
    os.makedirs(os.path.join(sb.root, "real"), exist_ok=True)
    p = run("--exec", "guitool", "real-start", env={"NFUA_RUN_DRYRUN": ""})
    for _ in range(50):
        if sb.ran():
            break
        time.sleep(0.05)
    t.ok(p.returncode == 0 and any("guitool real-start" in x for x in sb.ran()),
         "without NFUA_RUN_DRYRUN the stand-in program is started detached", (p.stderr, sb.ran()))
    os.unlink(os.path.join(sb.root, "RAN"))


def hooks_offline():
    p = run("--status")
    st = json.loads(p.stdout)
    t.ok(p.returncode == 0 and st["running"] is False and st["visible"] is False, "--status: not running", p.stdout)
    t.eq(st["settings"], {"history": True, "history_size": 26, "autocomplete": True},
         "--status: defaults")
    t.eq(st.get("actions"), ["clear_history"], "--status lists the action")
    p = run("--set", "clear_history", "yes")
    t.ok(p.returncode == 1 and "--do" in p.stderr, "--set on the action -> exit 1, says use --do", p.stderr)
    t.ok("history_items" in st, "--status: history_items", st)
    t.ok(not os.path.exists(os.path.join(sb.cfg, "nfua", "run", "config.json")), "--status writes nothing")
    p = run("--get", "history_size")
    t.ok(p.returncode == 0 and p.stdout.strip() == "26", "--get history_size -> 26", p.stdout + p.stderr)
    p = run("--get", "nokey")
    t.ok(p.returncode == 1 and "unknown key" in p.stderr, "--get unknown key -> exit 1", p.stderr)
    p = run("--set", "history_size", "5")
    t.ok(p.returncode == 0 and p.stdout.strip() == "5", "--set history_size 5", p.stdout + p.stderr)
    with open(os.path.join(sb.cfg, "nfua", "run", "config.json")) as f:
        t.eq(json.load(f), {"history_size": 5}, "--set writes only that key")
    p = run("--set", "history_size=500")
    t.ok(p.returncode == 1 and "1..100" in p.stderr, "--set history_size=500 -> exit 1 with the range", p.stderr)
    p = run("--set", "autocomplete", "maybe")
    t.ok(p.returncode == 1 and "on/off" in p.stderr, "--set autocomplete maybe -> exit 1", p.stderr)
    p = run("--set", "history_size")
    t.ok(p.returncode == 2, "--set without a value -> exit 2", p.stderr)
    p = run("--set", "autocomplete=off")
    t.ok(p.returncode == 0 and json.loads(run("--status").stdout)["settings"]["autocomplete"] is False,
         "--set autocomplete=off", p.stderr)
    run("--set", "autocomplete", "on")


def history():
    import hooks
    os.environ.update({k: v for k, v in sb.env.items() if k.startswith(("XDG_", "NFUA_RUN_", "HOME"))})
    path = hooks.history_file()
    t.ok(path.startswith(sb.root), "history file in the sandbox", path)
    hooks.write_setting("history_size", 26)
    for x in ("calc", "notepad", "calc", "  example.com  ", "", "a\nb"):
        hooks.add_history(x)
    t.eq(hooks.load_history(), ["example.com", "calc", "notepad"], "history: most recent first, no duplicates, trimmed, no empty or multi-line")
    for i in range(40):
        hooks.add_history("cmd%d" % i)
    t.eq(len(hooks.load_history()), 26, "history: capped at 26 (a..z)")
    t.eq(hooks.load_history()[0], "cmd39", "history: newest first after the cap")
    hooks.write_setting("history_size", 3)
    t.eq(hooks.load_history(), ["cmd39", "cmd38", "cmd37"], "history_size 3 cuts the list at once")
    hooks.write_setting("history", False)
    hooks.add_history("secret")
    t.ok("secret" not in hooks.load_history(), "history off: nothing is added")
    hooks.write_setting("history", True)
    p = run("--clear-history")
    t.ok(p.returncode == 0 and hooks.load_history() == [], "--clear-history empties it", p.stderr)
    hooks.add_history("x1")
    p = run("--do", "clear_history")
    t.ok(p.returncode == 0 and hooks.load_history() == [], "--do clear_history empties it", p.stderr)
    t.ok("clear_history" not in json.loads(run("--status").stdout)["settings"], "the action is not a setting")
    with open(path, "w") as f:
        f.write("{broken")
    t.eq(hooks.load_history(), [], "a broken history file reads as empty")
    hooks.add_history("after")
    t.eq(hooks.load_history(), ["after"], "... and is replaced on the next run")


def former_name():
    """The move to the new names: the former settings folder is copied once (never moved), the
    former variables still work (a caller that is not moved yet), --table for Search."""
    olds = wire.old_names()
    t.ok(bool(olds), "the former name is known (shell table)", olds)
    if not olds:
        return
    sb2 = Sandbox()
    import shutil
    shutil.rmtree(os.path.join(sb2.cfg, "nfua", "run"))     # the sandbox's own names overlay: a fresh account
    old_dir = os.path.join(sb2.cfg, olds[0])
    os.makedirs(old_dir)
    with open(os.path.join(old_dir, "history.json"), "w") as f:
        json.dump({"items": ["regedit", "calc"]}, f)
    with open(os.path.join(old_dir, "config.json"), "w") as f:
        json.dump({"history_size": 7}, f)
    e = dict(sb2.env)
    p = subprocess.run([sys.executable, RUN, "--status"], env=e, capture_output=True, text=True, timeout=30)
    st = json.loads(p.stdout or "{}")
    new_dir = os.path.join(sb2.cfg, "nfua", "run")
    t.ok(st.get("settings", {}).get("history_size") == 7 and st.get("history_items") == 2,
         "first start: settings and history read from the copied folder", p.stdout + p.stderr)
    t.ok(os.path.isfile(os.path.join(new_dir, ".migrated-from")) and os.path.isfile(os.path.join(old_dir, "history.json")),
         "the former folder is copied (marked), never moved", sorted(os.listdir(sb2.cfg)))
    with open(os.path.join(old_dir, "config.json"), "w") as f:
        json.dump({"history_size": 9}, f)
    p = subprocess.run([sys.executable, RUN, "--get", "history_size"], env=e, capture_output=True, text=True, timeout=30)
    t.eq(p.stdout.strip(), "7", "second start: no second copy (the new folder counts)")
    # a caller not moved yet sets the former variable: still a stand-in, nothing starts
    oldvar = wire.env_names("DRYRUN")[1]
    dry = os.path.join(sb2.root, "old-dryrun.jsonl")
    e2 = {k: v for k, v in sb2.env.items() if k != "NFUA_RUN_DRYRUN"}
    e2[oldvar] = dry
    p = subprocess.run([sys.executable, RUN, "--exec", "calc"], env=e2, capture_output=True, text=True, timeout=30)
    t.ok(p.returncode == 0 and os.path.isfile(dry) and sb2.ran() == [], "the former DRYRUN variable still stands in", p.stderr)
    p = subprocess.run([sys.executable, RUN, "--table"], env=e, capture_output=True, text=True, timeout=30)
    tb = json.loads(p.stdout or "{}")
    t.ok(p.returncode == 0 and tb.get("apps", {}).get("calc") == [sb2.app("calc")] and "names" in tb,
         "--table: JSON with the resolved programs", p.stdout[:300] + p.stderr)
    sb2.cleanup()


for fn in (resolve_cli, exec_cli, hooks_offline, history, former_name):
    t.section(fn)
t.eq(sb.ran(), [], "no stand-in program was started (except the one deliberate start)")
sb.cleanup()
sys.exit(t.finish())
