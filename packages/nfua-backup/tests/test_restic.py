"""The encrypted backup type (restic) through the command line, in the fenced fake world with a
stand-in keyring (a JSON file in the test folder; the real keyring is never asked): password
once, backup, nothing readable on the drive, versions, restore with every conflict choice, keep
rules, delete, a wrong password, cancel, the gate. Real files unchanged."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_backup import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402

testing.require_harness()
t = Checks("restic")
before = sandbox.fingerprint()
w = sandbox.World()
w.apply()
import tempfile   # noqa: E402
tempfile.tempdir = None
from nfua_backup import runner   # noqa: E402

RUN = [sys.executable, os.path.join(HERE, "run.py")]
PW = "correct horse battery staple"


def cli(*args, env=None, stdin=None, timeout=300):
    r = subprocess.run(RUN + [str(a) for a in args], capture_output=True, text=True, timeout=timeout,
                       env=env or w.env(), input=stdin)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def repo_dir():
    return os.path.join(w.usb, "NFUA Backup", "jdoe-testpc.encrypted")


def secrets():
    try:
        with open(w.secrets) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


try:
    rc, _ = cli("--target", w.usb)
    t.eq(rc, 0, "a target")
    cli("--set", "custom=%s" % w.outside)
    rc, o = cli("--set", "kind=encrypted")
    t.eq(rc, 1, "encrypted without a password is refused: %s" % o)
    rc, o = cli("--set-password", env=w.env(CLAUDECODE="1"), stdin=PW + "\n")
    t.eq(rc, 1, "Claude session: --set-password refused")
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, o = cli("--set-password", env=w.env(**{marker: "1"}), stdin=PW + "\n")
        t.eq(rc, 1, "agent session (%s): --set-password refused" % marker)
    t.eq(secrets(), {}, "and nothing stored")
    rc, o = cli("--set-password", stdin=PW + "\n")
    t.eq(rc, 0, "the password is set: %s" % o)
    vals = list(secrets().values())
    t.eq(vals, [PW], "it is in the (stand-in) keyring, once")
    key = list(secrets())[0]
    t.ok(sandbox.UUID in key and "jdoe-testpc.encrypted" in key, "keyed by the drive's UUID + the backup: %s" % key)
    t.ok(not any(PW in open(os.path.join(r, f), errors="ignore").read()
                 for r, _d, fs in os.walk(os.path.join(w.home, ".config")) for f in fs), "the password is in no settings file")
    rc, o = cli("--set", "kind=encrypted")
    t.eq(rc, 0, "now the type can be switched")

    print("-- backup")
    rc, r1 = cli("--run")
    t.eq(rc, 0, "encrypted backup 1: %s" % r1.get("why"))
    t.eq((r1.get("kind"), r1.get("status")), ("encrypted", "warnings"), "kind encrypted; the unreadable file = warnings")
    t.ok(os.path.isfile(os.path.join(repo_dir(), "config")), "a restic repository on the drive")
    plain = False
    for r, _d, fs in os.walk(w.usb):
        for f in fs:
            with open(os.path.join(r, f), "rb") as fh:
                if b"quarterly numbers" in fh.read():
                    plain = True
    t.ok(not plain, "no file text is readable on the drive")
    t.ok(not os.path.exists(os.path.join(w.usb, "NFUA Backup", "jdoe-testpc")), "no plain folders made")
    time.sleep(1.1)
    sandbox.write(os.path.join(w.home, "Documents", "report.txt"), "quarterly numbers, fixed\n")
    os.unlink(os.path.join(w.home, "Pictures", "cat.png"))
    rc, r2 = cli("--run")
    t.eq(rc, 0, "encrypted backup 2")
    t.ok(r2.get("bytes_new", 10 ** 9) < 100000, "only changes stored: %s bytes" % r2.get("bytes_new"))
    rc, ls = cli("--list", "--json")
    vs = ls.get("versions", [])
    t.eq(len(vs), 2, "--list shows both versions")
    t.ok(all(v["mode"] == "encrypted" for v in vs) and vs[0]["time"] > vs[1]["time"], "newest first, encrypted")
    n1 = vs[1]["name"]

    print("-- restore")
    rc, pr = cli("--plan", "restore", n1, "--item", "home/Documents", "--item", "home/Pictures")
    t.eq((pr.get("new"), pr.get("both")), (1, 1), "plan: cat.png new, report.txt kept both: %s" % {k: pr.get(k) for k in ("new", "both", "why")})
    t.ok(not os.path.exists(os.path.join(w.home, "Pictures", "cat.png")), "a plan restores nothing")
    rc, rr = cli("--restore", n1, "--item", "home/Documents", "--item", "home/Pictures", "--yes")
    t.eq(rc, 0, "restore keep both: %s" % rr.get("why") or rr.get("errors"))
    t.ok(os.path.isfile(os.path.join(w.home, "Pictures", "cat.png")), "the deleted picture is back")
    both = [n for n in os.listdir(os.path.join(w.home, "Documents")) if n.startswith("report (restored ")]
    t.eq(len(both), 1, "keep both: the old one beside the new")
    rc, rr = cli("--restore", n1, "--item", "home/Documents/report.txt", "--conflict", "replace", "--yes")
    with open(os.path.join(w.home, "Documents", "report.txt")) as f:
        t.eq((rc, f.read()), (0, "quarterly numbers\n"), "replace puts the old text back")
    other = os.path.join(w.root, "restored-here")
    rc, rr = cli("--restore", "latest", "--item", "home/Documents", "--item", "root" + w.outside, "--to", other, "--yes")
    t.ok(rc == 0 and os.path.isfile(os.path.join(other, "home", "Documents", "notes", "todo.md")), "restore to a folder")
    t.ok(os.path.islink(os.path.join(other, "home", "Documents", "latest-report")), "links stay links")
    t.ok(os.path.isfile(os.path.join(other, "root", w.outside.lstrip("/"), "db.txt")), "a folder outside home comes back too")
    t.ok(not os.path.exists(os.path.join(other, "home", "Documents", "proj", "node_modules")), "excluded parts were never stored")
    left = [n for n in os.listdir(os.path.join(w.home, ".cache", "nfua", "backup")) if n.startswith("staging")]
    t.eq(left, [], "no staging folder left behind")

    print("-- wrong password")
    d = secrets()
    d[key] = "wrong"
    with open(w.secrets, "w") as f:
        json.dump(d, f)
    rc, r = cli("--run")
    t.ok(rc == 1 and r.get("need_password"), "a wrong password: the run says so (%s)" % r.get("why"))
    rc, o = cli("--set-password", stdin="wrong again\n")
    t.ok(rc == 1 and "does not open" in o.get("why", ""), "--set-password checks it against the backup")
    rc, o = cli("--set-password", stdin=PW + "\n")
    t.eq(rc, 0, "the right one is taken")
    rc, ls = cli("--list", "--json")
    t.eq((len(ls.get("versions", [])), ls.get("password_needed")), (2, False), "versions readable again")

    print("-- keep rules, delete")
    cli("--set", "keep_last=1", "keep_daily=0", "keep_weekly=0", "keep_monthly=0")
    rc, pl = cli("--plan", "backup")
    t.eq(len(pl.get("would_remove", [])), 1, "plan: the keep rules would remove one: %s" % pl.get("would_remove"))
    time.sleep(1.1)
    rc, r3 = cli("--run")
    t.eq(rc, 0, "backup 3")
    t.eq(len(r3.get("pruned", [])), 2, "keep 1: two older versions removed")
    rc, ls = cli("--list", "--json")
    t.eq(len(ls.get("versions", [])), 1, "one left")
    cli("--set", "keep_last=10", "keep_daily=7", "keep_weekly=4", "keep_monthly=12")
    time.sleep(1.1)
    cli("--run")
    rc, d = cli("--delete", r3["name"], "--yes")
    t.eq((rc, d.get("deleted")), (0, r3["name"]), "a version is deleted")
    rc, ls = cli("--list", "--json")
    t.eq(len(ls.get("versions", [])), 1, "one left after delete")

    print("-- cancel")
    slow = os.path.join(w.root, "bin", "slow-restic")
    sandbox.write(slow, '#!/bin/sh\ncase "$1" in backup) sleep 30;; esac\nexec restic "$@"\n')
    os.chmod(slow, 0o755)
    p = subprocess.Popen(RUN + ["--run"], stdout=subprocess.PIPE, text=True, env=w.env(NFUA_BACKUP_RESTIC=slow))
    end = time.time() + 30
    while time.time() < end and not (runner.running_pid() and runner.read_state().get("running", {}).get("phase") == "counting"):
        time.sleep(0.2)
    time.sleep(2)
    rc, c = cli("--cancel")
    t.eq(rc, 0, "cancel")
    out = json.loads(p.communicate(timeout=60)[0])
    t.eq(out.get("why"), "cancelled", "the encrypted run ends as cancelled")
    rc, ls = cli("--list", "--json")
    t.eq(len(ls.get("versions", [])), 1, "no version was added")

    print("-- fence / keyring")
    e = w.env()
    del e["NFUA_BACKUP_SECRET_TOOL"]
    rc, r = cli("--run", env=e)
    t.ok(rc == 1 and "stand-in keyring" in r.get("why", ""), "harness without a stand-in keyring: refused (%s)" % r.get("why"))
    print("-- missing restic / secret-tool (AUD-34)")
    empty_bin = os.path.join(w.root, "empty-bin")
    os.makedirs(empty_bin, exist_ok=True)
    no_restic = w.env(PATH=empty_bin, NFUA_BACKUP_RESTIC="")
    rc, r = cli("--run", env=no_restic)
    t.ok(rc == 1 and "Install the restic package" in r.get("why", ""),
         "--run without restic fails gracefully: %s" % r.get("why"))
    rc, r = cli("--set-password", env=no_restic, stdin=PW + "\n")
    t.ok(rc == 1 and "Install the restic package" in r.get("why", ""),
         "--set-password without restic fails gracefully: %s" % r.get("why"))
    rc, r = cli("--set", "kind=encrypted", env=no_restic)
    msg = r.get("why") or r.get("raw", "")
    t.ok(rc == 1 and "Install the restic package" in msg,
         "--set kind=encrypted without restic fails gracefully: %s" % msg)
    from nfua_backup import engine as bk_engine, keyring as bk_keyring, repo as bk_repo, settings as bk_settings
    keep_path = os.environ.get("PATH", "")
    keep_rb = os.environ.get("NFUA_BACKUP_RESTIC")
    os.environ["PATH"] = empty_bin
    os.environ["NFUA_BACKUP_RESTIC"] = ""
    try:
        try:
            bk_repo.ResticRepo(bk_settings.load(), w.usb, password=PW).backup(
                {}, lambda _p: None, lambda: False)
            t.ok(False, "backup() without restic fails")
        except bk_engine.Failed as e:
            t.ok("Install the restic package" in str(e), "backup() without restic: engine.Failed", e)
    finally:
        os.environ["PATH"] = keep_path
        if keep_rb is None:
            os.environ.pop("NFUA_BACKUP_RESTIC", None)
        else:
            os.environ["NFUA_BACKUP_RESTIC"] = keep_rb
    real_in_harness = bk_keyring.safety.in_harness
    real_which = shutil.which if "shutil" in globals() else __import__("shutil").which
    import shutil as _shutil
    keep_st = os.environ.pop("NFUA_BACKUP_SECRET_TOOL", None)
    bk_keyring.safety.in_harness = lambda: False
    _shutil.which = lambda cmd, *a, **kw: None if cmd == "secret-tool" else real_which(cmd, *a, **kw)
    try:
        try:
            bk_keyring.tool()
            t.ok(False, "missing secret-tool raises Unavailable")
        except bk_keyring.Unavailable as e:
            t.ok("Install the libsecret-tools package" in str(e), "missing secret-tool: clear message", e)
    finally:
        bk_keyring.safety.in_harness = real_in_harness
        _shutil.which = real_which
        if keep_st is not None:
            os.environ["NFUA_BACKUP_SECRET_TOOL"] = keep_st

    # --plan backup and --plan restore fail cleanly with structured JSON when restic is present and secret-tool is absent
    e_no_st = w.env()
    del e_no_st["NFUA_BACKUP_SECRET_TOOL"]
    rc, pb = cli("--plan", "backup", env=e_no_st)
    t.ok(rc == 0 and pb.get("would_run") is False and "stand-in keyring" in pb.get("why", ""),
         "--plan backup without secret-tool returns structured error: %s" % pb)
    rc, pr = cli("--plan", "restore", "latest", env=e_no_st)
    t.ok(rc == 0 and "stand-in keyring" in pr.get("why", ""),
         "--plan restore without secret-tool returns structured error: %s" % pr)

    from nfua_backup import listing as bk_listing
    keep_st = os.environ.pop("NFUA_BACKUP_SECRET_TOOL", None)
    bk_keyring.safety.in_harness = lambda: False
    _shutil.which = lambda cmd, *a, **kw: None if cmd == "secret-tool" else real_which(cmd, *a, **kw)
    try:
        pb2 = bk_listing.plan_backup()
        t.ok(pb2.get("would_run") is False and "Install the libsecret-tools package" in pb2.get("why", ""),
             "plan_backup() with missing secret-tool returns structured error: %s" % pb2)
        pr2 = bk_listing.plan_restore("latest", [])
        t.ok("Install the libsecret-tools package" in pr2.get("why", ""),
             "plan_restore() with missing secret-tool returns structured error: %s" % pr2)
    finally:
        bk_keyring.safety.in_harness = real_in_harness
        _shutil.which = real_which
        if keep_st is not None:
            os.environ["NFUA_BACKUP_SECRET_TOOL"] = keep_st

    rc, o = cli("--set", "kind=folders")
    t.eq(rc, 0, "back to plain folders")
    rc, ls = cli("--list", "--json")
    t.eq((ls.get("kind"), ls.get("versions")), ("folders", []), "plain folders: its own (empty) list")

    # P0-13: restic glob escaping for [ ] * ?, out-of-$HOME repo exclude, and /home/shared listing
    print("--", "P0-13 restic globs & listing")
    cli("--set", "kind=encrypted")
    bracket_file = os.path.join(w.home, "Documents", "Tax [2026].pdf")
    sandbox.write(bracket_file, "tax-data-2026\n")
    time.sleep(1.1)
    rc, rb = cli("--run")
    t.eq(rc, 0, "encrypted backup with bracketed filename: %s" % rb.get("why"))
    os.unlink(bracket_file)
    rc, rr = cli("--restore", "latest", "--item", "home/Documents/Tax [2026].pdf", "--yes")
    t.eq(rc, 0, "restore bracketed filename: %s" % (rr.get("why") or rr.get("errors")))
    t.ok(os.path.isfile(bracket_file) and open(bracket_file).read() == "tax-data-2026\n",
         "Tax [2026].pdf restored (not 0 files)")
    t.eq(bk_repo.escape_restic_pattern("/a/Tax [2026]*?.pdf"), r"/a/Tax \[2026\]\*\?.pdf",
         "escape_restic_pattern escapes [, ], *, ?")

    # Out-of-$HOME repo path must not get $HOME prepended in restic_excludes
    ext_repo = "/run/media/jdoe/Dawn7/NFUA Backup/jdoe-testpc.encrypted"
    ex_lines = bk_repo.restic_excludes(["/home_rel", "*.tmp"], "/home/jdoe") + [bk_repo.escape_restic_pattern(ext_repo)]
    t.ok(ext_repo in ex_lines and not any(x.startswith("/home/jdoe/run/") for x in ex_lines),
         "out-of-HOME repo exclude keeps absolute path")

    # /home/shared listing visibility
    fake_rp = bk_repo.ResticRepo(bk_settings.load(), w.usb, password=PW)
    class _FakeRes:
        stdout = "\n".join([
            json.dumps({"struct_type": "node", "path": "/home", "name": "home", "type": "dir"}),
            json.dumps({"struct_type": "node", "path": "/home/shared", "name": "shared", "type": "dir"}),
            json.dumps({"struct_type": "node", "path": "/home/shared/doc.txt", "name": "doc.txt", "type": "file", "size": 5}),
        ])
    fake_rp.run = lambda *a, **kw: _FakeRes()
    kids = fake_rp.listing({"id": "snap1", "home": "/home/jdoe"})
    t.ok(any(n == "root" for n, *_ in kids.get("", [])), "/home/shared surfaces root in top listing")
    t.ok(any(n == "home" for n, *_ in kids.get("root", [])), "/home/shared surfaces home under root")
    t.ok(any(n == "shared" for n, *_ in kids.get("root/home", [])), "/home/shared surfaces shared under root/home")
    t.ok(any(n == "doc.txt" for n, *_ in kids.get("root/home/shared", [])), "doc.txt visible under root/home/shared")
    cli("--set", "kind=folders")
finally:
    w.close()
    t.eq(sandbox.fingerprint(), before, "the real settings / state / timer files are unchanged")
sys.exit(t.finish())
