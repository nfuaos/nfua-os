"""The command line on a fake root, through a private bus with the stand-in helper: the read-only words
(--list, --status, --scan, --plan, --result) and the changes (--create, --restore, --cancel-restore, --pin,
--delete, --configure), the Claude gate (exit 4, the helper never called) and usage errors.
    python3 tests/test_cli.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
import libpath                                        # noqa: E402,F401
from nfua_common.testing import require_harness     # noqa: E402
require_harness()
from nfua_common.testing.check import Checks          # noqa: E402

import busfix                                         # noqa: E402
import fixture                                        # noqa: E402
from nfua_restore import boot, engine                 # noqa: E402

t = Checks("cli")
BASE = tempfile.mkdtemp(prefix="nfua-restore-cli-")
fx = fixture.build(os.path.join(BASE, "w"))
bus = busfix.start(fx)


def cli(*args, claude=False, stdin="", no_bus=False, agent_env=None):
    env = fx.env(NFUA_RESTORE_ROOT=fx.root, NFUA_RESTORE_PROC=fx.proc, NFUA_RESTORE_UNAME="6.8.0-50-generic",
                 NFUA_RESTORE_BUS_ADDRESS=("unix:path=%s/no-bus" % BASE) if no_bus else bus.address)
    if claude:
        env["CLAUDECODE"] = "1"
    if agent_env:
        env.update(agent_env)
    p = subprocess.run([sys.executable, os.path.join(REPO, "run.py")] + list(args), env=env, input=stdin,
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout, p.stderr


def js(*args):
    rc, out, err = cli(*args)
    try:
        return rc, json.loads(out)
    except ValueError:
        return rc, {"_raw": out, "_err": err}


try:
    ctx = fx.ctx()
    e = engine.engine_for(ctx)
    p1 = e.create("Clean system", "Manual", log=lambda s: None)
    fx.tick()
    fx.install("tool-n", "2.5")
    fx.remove("tool-b")
    p2 = e.create("Before installing tool-n", "Install", log=lambda s: None)

    rc, lst = js("--list", "--json")
    pts = lst.get("points", [])
    t.ok(rc == 0 and [m["id"] for m in pts] == [p2["id"], p1["id"]], "--list --json, newest first", lst)
    t.ok(lst.get("protection") is True and lst.get("enabled") is True and all(
        isinstance(m.get("time"), float) for m in pts), "--list --json: protection, enabled, points[].time (epoch)")
    rc, out, _ = cli("--list")
    t.ok(rc == 0 and "Clean system" in out and "Install" in out, "--list in words")
    rc, st = js("--status", "--json")
    t.ok(rc == 0 and st["protection"] and st["points"] == 2 and st["engine"] == "rsync", "--status --json", st)
    t.ok(st["helper"]["installed"] and st["helper"]["version"] == "1.0", "--status sees the helper")
    t.ok(st["disk"]["floor"] >= 15 * engine.GB, "--status shows the space floor")
    t.ok(st["enabled"] is True and st["last_point"]["id"] == p2["id"] and "limit_bytes" in st and
         "used_bytes" in st, "--status --json: enabled, last_point, used_bytes, limit_bytes")
    rc, s = js("--scan", p1["id"], "--json")
    t.ok(rc == 0 and [x["name"] for x in s["packages"]["removed"]] == ["tool-n"] and
         [x["name"] for x in s["packages"]["added"]] == ["tool-b"], "--scan: affected programs", s.get("packages"))
    t.ok(any("personal files" in n for n in s["notes"]) and "EFI" in s["boot_loader"], "--scan explains what stays")
    rc, out, _ = cli("--scan", p1["id"])
    t.ok("Removed by the restore (1):" in out and "tool-n" in out, "--scan in words")
    rc, pl = js("--plan", "create")
    t.ok(rc == 0 and pl["allowed"] and not pl["first_point"], "--plan create", pl)
    rc, pl = js("--plan", "restore", p1["id"])
    t.ok(rc == 0 and pl["op"] == "restore" and pl["counts"]["removed"] == 1, "--plan restore ID")
    rc, pl = js("--plan", "delete", p1["id"], "20000101-000000")
    t.ok(rc == 0 and [x["exists"] for x in pl["points"]] == [True, False] and not pl["allowed"], "--plan delete")
    rc, pl = js("--plan", "configure", "keep_count=1", "schedule=daily")
    t.ok(rc == 0 and pl["settings"]["keep_count"] == 1 and pl["would_prune_after"] == [p2["id"], p1["id"]],
         "--plan configure shows what would be pruned", pl)
    rc, out, err = cli("--plan", "configure", "keep_count=zero")
    t.eq(rc, 2, "--plan configure with a bad value: usage error", err)
    rc, _o, _e = cli("--plan", "restore", "../etc")
    t.eq(rc, 2, "a bad id: usage error")
    rc, out, _ = cli("--result")
    t.ok(rc == 0 and "No restore" in out, "--result before any restore")

    # the Claude gate: refused before the helper is called
    calls = len(bus.polkit_calls())
    for args in (("--create", "x"), ("--restore", p1["id"], "--yes"), ("--delete", p1["id"], "--yes"),
                 ("--pin", p1["id"]), ("--configure", "enabled=off"), ("--cancel-restore",)):
        rc, _o, err = cli(*args, claude=True)
        t.ok(rc == 4 and "automation" in err, "automation session refused: %s" % args[0], (rc, err[-200:]))
    t.eq(len(bus.polkit_calls()), calls, "the helper was never asked")
    rc, pts2 = js("--list", "--json")
    t.eq(len(pts2["points"]), 2, "nothing changed")
    rc, out, err = cli("--create", "--type", "driver", "--description", "Before disabling X", "--json", claude=True)
    t.ok(rc == 4 and json.loads(out) == {"ok": False, "error": "AutomationSession", "message": json.loads(out)["message"]},
         "--create --json from an automation session: exit 4, ok false", out)
    rc, _o, _e = cli("--list", "--json", claude=True)
    t.eq(rc, 0, "reading is allowed in an automation session")
    for akey in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, out, _ = cli("--create", "--type", "driver", "--description", "x", "--json", agent_env={akey: "1"})
        t.ok(rc == 4 and json.loads(out).get("error") == "AutomationSession",
             "M-110: %s refused on CLI" % akey, (rc, out))

    # changes through the stand-in helper
    rc, out, err = cli("--create", "Made from the command line")
    t.ok(rc == 0 and "Made from the command line" in out, "--create", err[-300:])
    rc, out, _ = cli("--pin", p1["id"])
    t.ok(rc == 0 and "pinned" in out and engine.Index(ctx).get(p1["id"])["pinned"], "--pin")
    rc, out, _ = cli("--restore", p1["id"], stdin="n\n")
    t.ok(rc == 1 and boot.pending(ctx) is None, "--restore asks first; no = nothing scheduled")
    rc, out, _ = cli("--restore", p1["id"], stdin="y\n")
    t.ok(rc == 0 and boot.pending(ctx)["id"] == p1["id"] and "next start" in out, "--restore schedules")
    rc, st = js("--status", "--json")
    t.eq(st["pending"]["id"], p1["id"], "--status shows the scheduled restore")
    rc, out, _ = cli("--cancel-restore")
    t.ok(rc == 0 and "cancelled" in out and boot.pending(ctx) is None, "--cancel-restore")
    rc, out, _ = cli("--configure", "keep_count=7", "schedule=daily")
    t.ok(rc == 0 and json.loads(out)["settings"]["keep_count"] == 7, "--configure")
    rc, out, _ = cli("--delete", p2["id"], "--yes")
    t.ok(rc == 0 and engine.Index(ctx).get(p2["id"]) is None, "--delete --yes")
    rc, out, err = cli("--create", "--type", "driver", "--description", "Before disabling the webcam", "--json")
    r = json.loads(out) if out.strip() else {}
    t.ok(rc == 0 and r.get("ok") is True and r.get("id") and len(out.strip().splitlines()) == 1,
         "--create --type driver --description --json: one JSON line, exit 0", (rc, out, err[-200:]))
    t.eq((engine.Index(ctx).get(r.get("id", "20000101-000000")) or {}).get("type"), "Driver", "the point is a Driver point")
    rc, out, _ = cli("--create", "--description", "Install step", "--type", "INSTALL", "--json")
    t.ok(rc == 0 and json.loads(out)["type"] == "Install", "flags in any order, type in any case")
    rc, out, err = cli("--create", "--type", "install", "--reason", "App Installer: install vlc")
    r2 = json.loads(out) if out.strip() else {}
    t.ok(rc == 0 and r2.get("ok") and r2.get("id") and len(out.strip().splitlines()) == 1 and
         r2.get("description") == "App Installer: install vlc",
         "--create --type install --reason TEXT (no --json): one JSON line with the id", (rc, out, err[-200:]))
    rc, out, _ = cli("--create", "--type", "driver", "--reason", "x", claude=True)
    t.ok(rc == 4 and json.loads(out)["ok"] is False, "--reason form from a Claude session: exit 4, JSON ok false")
    rc, out, err = cli("--create", "--type", "driver", "--description", "x", "--json", no_bus=True)
    t.ok(rc == 4 and json.loads(out)["error"] == "NotInstalled", "--create --json without the helper: exit 4", out)
    fx.set_config(enabled=False)
    rc, out, _ = cli("--create", "--type", "update", "--description", "x", "--json")
    t.ok(rc == 4 and json.loads(out)["error"] == "ProtectionOff", "--create --json with protection off: exit 4", out)
    rc, st = js("--status", "--json")
    t.eq(st["enabled"], False, "--status --json: enabled false")
    fx.set_config(enabled=True)
    for args in (("--create", "--type", "undo", "--description", "x"), ("--create", "--type", "driver"),
                 ("--type", "driver", "--list"), ("--create", "x", "--description", "y"),
                 ("--create", "--reason", "a", "--description", "b"), ("--create", "--type", "driver", "--reason")):
        t.eq(cli(*args)[0], 2, "usage error: %s" % " ".join(args))
    rc, out, err = cli("--create", "x", no_bus=True)
    t.eq(rc, 4, "no helper: refused (exit 4)", err[-200:])
    t.ok("not installed" in err or "did not finish" in err, "and says why", err[-200:])
    fx.set_config(enabled=False)
    rc, out, err = cli("--create", "x")
    t.ok(rc == 4 and "off" in err, "protection off: --create says so", err)
    fx.set_config(enabled=True)

    # usage
    for args in (("--nope",), ("--scan",), ("--list", "extra")):
        t.eq(cli(*args)[0], 2, "usage error: %s" % " ".join(args))
    rc, out, _ = cli("--help")
    t.ok(rc == 0 and "--plan" in out and "console" in out.lower(), "--help names the console recovery")
    rc, out, _ = cli("--version")
    t.eq(out.strip(), "0.1.0", "--version")

    # after a restore the result is readable
    engine.write_json(fx.r("/var/lib/nfua-restore/last-result.json"),
                      {"id": p1["id"], "ok": True, "changed": True, "message": "Restored to %s." % p1["id"],
                       "undo_id": "20260101-000000", "result_id": "x@1"})
    rc, out, _ = cli("--result")
    t.ok("Restored to" in out, "--result shows the last restore")
finally:
    bus.stop()
    shutil.rmtree(BASE, ignore_errors=True)
sys.exit(t.finish())
