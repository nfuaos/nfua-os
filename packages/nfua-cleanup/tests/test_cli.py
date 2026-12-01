"""The command line on the fake world: --scan --json, --list --json, --plan (read only), the Claude gate
on --clean, and a real --clean of user categories in the fake HOME."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("cli")
W = tempfile.mkdtemp(prefix="nfua-cleanup-cli-")
fx = fixture.build(W)
H = fx.home


def run(*args, extra=None, stdin=""):
    # never the real system bus: the real helper is installed there (it refuses a Claude session anyway)
    env = fx.env(**dict({"NFUA_CLEANUP_BUS_ADDRESS": "unix:path=%s/no-bus" % W}, **(extra or {})))
    p = subprocess.run([sys.executable, os.path.join(REPO, "run.py")] + list(args), capture_output=True, text=True,
                       env=env, input=stdin, timeout=120)
    return p.returncode, p.stdout, p.stderr


def snapshot():
    out = {}
    for top, _d, files in os.walk(fx.root):
        for f in files:
            p = os.path.join(top, f)
            out[p] = os.lstat(p).st_size
    return out


def s_scan():
    before = snapshot()
    rc, out, err = run("--scan", "--json")
    t.eq(rc, 0, "--scan --json exits 0", err[-300:])
    d = json.loads(out)
    ids = [e["id"] for e in d["categories"]]
    t.ok("thumbnails" in ids and "apt" not in ids, "user categories only without --system", ids)
    rc, out, err = run("--scan", "--json", "--system")
    d = json.loads(out)
    t.ok({"apt", "journal", "kernels"} <= {e["id"] for e in d["categories"]}, "--system adds the system categories")
    t.ok(all(set(e) >= {"id", "name", "size", "files", "available", "reason", "default", "system"} for e in d["categories"]),
         "every entry has id, name, size, files, available, reason, default, system")
    rc, out, err = run("--scan")
    t.ok(rc == 0 and "Thumbnails" in out and "Total" in out, "--scan as text", out[-300:])
    rc, out, err = run("--scan", "--json", "--drive", "/nowhere-drive")
    t.eq(rc, 1, "an unknown drive is refused", err)
    rc, out, err = run("--list", "--json")
    d = json.loads(out)
    t.ok(len(d["categories"]) >= 15 and d["drives"][0]["mount"] == "/", "--list --json: categories and drives")
    rc, out, err = run("--plan", "--only", "thumbnails,journal,kernels", "--journal", "100M", "--kernel", "6.8.0-40",
                       "--kernel", "6.8.0-50", "--kernel", "6.8.0-45")
    p = json.loads(out)
    k = [e for e in p["categories"] if e["id"] == "kernels"][0]
    t.ok(rc == 0 and p["deletes_nothing"] and [c["version"] for c in k["chosen"]] == ["6.8.0-40"]
         and k["refused"] == ["6.8.0-50", "6.8.0-45"], "--plan: the running and the fallback kernel are refused in the plan",
         out[-500:])
    rc, out, err = run("--plan", "--only", "journal", "--journal", "7K")
    t.eq(rc, 1, "--plan refuses a journal size that is not offered", err)
    rc, out, err = run("--plan")
    t.ok(rc == 0 and "thumbnails" in out, "--plan with the default ticks")
    t.eq(snapshot(), before, "scans and plans changed no file")
    t.eq([c for c in fx.calls() if c["args"][:1] not in (["--disk-usage"], ["list"], ["-W"])], [],
         "only read commands ran")


def s_gate():
    before = snapshot()
    for var in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_ANYTHING", "ANTIGRAVITY_AGENT", "AGY_TEST"):
        rc, out, err = run("--clean", "thumbnails", "--yes", extra={var: "1"})
        t.ok(rc == 1 and "automation session" in err, "--clean refused with %s set" % var, (rc, err[-200:]))
        rc_s, _so, err_s = run("--set", "storage_sense=true", extra={var: "1"})
        t.ok(rc_s == 1 and "automation session" in err_s, "--set refused with %s set" % var, (rc_s, err_s[-200:]))
    t.eq(snapshot(), before, "nothing deleted by the refused cleans")
    rc, out, err = run("--status", extra={"CLAUDECODE": "1"})
    t.ok(rc == 0 and json.loads(out)["read_only"], "--status says read-only in a Claude session")
    rc, out, err = run("--status", extra={"ANTIGRAVITY_AGENT": "1"})
    t.ok(rc == 0 and json.loads(out)["read_only"], "--status says read-only in an ANTIGRAVITY_* session")


def s_storage_sense():
    rc, out, err = run("--keys", "--json")
    t.ok(rc == 0 and json.loads(out)["storage_sense"]["default"] is False, "M-23: storage_sense default False in --keys")
    rc, out, err = run("--get", "storage_sense")
    t.eq((rc, out.strip()), (0, "false"), "M-23: --get storage_sense is false by default")
    rc, out, err = run("--storage-sense")
    d = json.loads(out)
    t.ok(rc == 0 and d.get("skipped") is True and d.get("enabled") is False, "M-23: --storage-sense skips when off", d)
    # Plant an old (35d) and a fresh (2d) Trash item in fake HOME
    import time
    tfiles = os.path.join(H, ".local", "share", "Trash", "files")
    tinfo = os.path.join(H, ".local", "share", "Trash", "info")
    os.makedirs(tfiles, exist_ok=True)
    os.makedirs(tinfo, exist_ok=True)
    old_p = os.path.join(tfiles, "ancient.txt")
    new_p = os.path.join(tfiles, "recent.txt")
    with open(old_p, "wb") as f:
        f.write(b"old-data" * 100)
    with open(new_p, "wb") as f:
        f.write(b"new-data" * 100)
    with open(os.path.join(tinfo, "ancient.txt.trashinfo"), "w") as f:
        f.write("[Trash Info]\nPath=/home/jdoe/ancient.txt\n")
    old_t = time.time() - 35 * 86400
    new_t = time.time() - 2 * 86400
    os.utime(old_p, (old_t, old_t))
    os.utime(new_p, (new_t, new_t))
    # Enable Storage Sense
    rc, out, err = run("--set", "storage_sense=true")
    t.eq((rc, out.strip()), (0, "true"), "M-23: --set storage_sense=true")
    # Agent session runs dry-run/plan without deleting or notifying
    rc, out, err = run("--storage-sense", extra={"ANTIGRAVITY_AGENT": "1", "NFUA_CLEANUP_TEST_ROOT_FREE_PCT": "5"})
    d = json.loads(out)
    t.ok(rc == 0 and d.get("dry_run") is True and d.get("read_only") is True and d.get("planned_items") == 1
         and d.get("would_notify") is True and os.path.exists(old_p),
         "M-23: agent mode runs --storage-sense as dry-run/plan without deleting", d)
    # Normal user mode removes only >30d item and sends Action Center low-space notice when <10% free
    before_calls = len(fx.calls())
    rc, out, err = run("--storage-sense", extra={"NFUA_CLEANUP_TEST_ROOT_FREE_PCT": "7.5"})
    d = json.loads(out)
    calls = fx.calls()[before_calls:]
    t.ok(rc == 0 and d.get("ran") is True and d.get("items_removed") == 1 and d.get("freed") > 0
         and not os.path.exists(old_p) and not os.path.exists(os.path.join(tinfo, "ancient.txt.trashinfo"))
         and os.path.exists(new_p) and d.get("notified") is True
         and any(c["cmd"] == "notify-send" for c in calls),
         "M-23: user mode deletes >30d Trash item, keeps 2d item, and notifies on <10% free", (d, calls))


def s_clean():
    rc, out, err = run("--clean", "thumbnails", stdin="n\n")
    t.ok(rc == 1 and "permanently delete" in out and os.path.exists(os.path.join(H, ".cache/thumbnails/large/a.png")),
         "--clean asks first; 'n' deletes nothing", out[-200:])
    rc, out, err = run("--clean", "thumbnails,trash", "--yes")
    d = json.loads(out) if rc in (0, 1) and out.startswith("{") else {}
    t.ok(rc == 0 and d.get("freed", 0) > 0 and not os.path.exists(os.path.join(H, ".cache/thumbnails/large/a.png")),
         "--clean --yes removes the user categories", (rc, out[-300:], err[-300:]))
    rc, out, err = run("--clean", "nonsense", "--yes")
    t.eq(rc, 1, "an unknown category is refused")
    rc, out, err = run("--clean", "apt", "--yes")
    t.ok(rc == 1 and "not installed" in out and os.path.exists(fx.root + "/var/cache/apt/archives/pkg_1.0_amd64.deb"),
         "a system category without the helper: nothing done", (out[-300:], err[-200:]))
    t.eq(fx.decoys_intact(), [], "every decoy is still there")


for fn in (s_scan, s_gate, s_storage_sense, s_clean):
    t.section(fn, fn.__name__ + " ran to the end")
sys.exit(t.finish())
