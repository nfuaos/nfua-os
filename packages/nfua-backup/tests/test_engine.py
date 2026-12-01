"""The engine through the command line, in a fenced fake world: choosing a drive, backing up
(incremental by hard links, excludes, unreadable files), the keep rules, restore with every
conflict choice, the drive missing, Game Mode / power waits, the schedule's timer files, cancel,
a full drive, a FAT-like drive, the Claude-session gate and the fence. Real files unchanged."""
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
t = Checks("engine")
before = sandbox.fingerprint()
w = sandbox.World()
w.apply()
import tempfile   # noqa: E402
tempfile.tempdir = None
from nfua_backup import drives, engine, restore, runner, schedule, settings   # noqa: E402

RUN = [sys.executable, os.path.join(HERE, "run.py")]


def cli(*args, env=None, timeout=120):
    r = subprocess.run(RUN + [str(a) for a in args], capture_output=True, text=True, timeout=timeout,
                       env=env or w.env())
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def snap_dir():
    return os.path.join(w.usb, "NFUA Backup", "jdoe-testpc")


try:
    # ---------------------------------------------------------------- settings / sources
    print("--", "sources")
    s = settings.load()
    t.eq(s["schedule"], "off", "the schedule is off by default")
    src = settings.sources(s)
    t.ok(("home", "Documents") in src and ("home", ".config") in src, "My files + Settings by default")
    t.ok(("home", "") not in src, "not the whole home by default")
    s2 = dict(s, everything=True, custom=[w.outside, os.path.join(w.home, "Documents")])
    src2 = settings.sources(s2)
    t.eq(sorted(src2), sorted([("root", w.outside), ("home", "")]), "everything covers home items; outside = root")
    t.ok(all(p not in [x for _k, x in settings.present_sources(src)] for p in ("Music", "Videos")),
         "missing folders are left out quietly")

    # ---------------------------------------------------------------- target
    print("--", "target")
    rc, out = cli("--target", w.usb)
    t.eq(rc, 0, "a target is chosen: %s" % out)
    d = out.get("drive", {})
    t.eq((d.get("uuid"), d.get("label"), d.get("fstype")), (sandbox.UUID, "STICK", "ext4"), "its drive is remembered")
    rc, out = cli("--target", w.home)
    t.eq(rc, 1, "the home folder itself is refused as a target")
    rc, out = cli("--set", "custom=%s" % w.outside)
    t.eq(rc, 0, "--set custom works while the window is closed")

    # ---------------------------------------------------------------- plan
    print("--", "plan")
    rc, p = cli("--plan", "backup")
    t.eq(rc, 0, "plan runs")
    t.ok(p.get("would_run") and p.get("files", 0) >= 5, "plan counts files: %s" % {k: p.get(k) for k in ("files", "bytes", "error")})
    t.ok(p.get("bytes_new", 0) >= 200000, "everything is new the first time")
    t.ok(not os.path.exists(snap_dir()) or not os.listdir(snap_dir()), "a plan writes nothing on the drive")

    # ---------------------------------------------------------------- first backup
    print("--", "first backup")
    rc, r1 = cli("--run")
    t.eq(rc, 0, "backup 1 runs: %s" % r1.get("why"))
    t.eq(r1.get("status"), "warnings", "an unreadable file gives warnings, not a failure")
    n1 = r1.get("name")
    v1 = os.path.join(snap_dir(), n1 or "?")
    t.ok(os.path.isfile(os.path.join(v1, "home", "Documents", "report.txt")), "a document is in the version")
    t.ok(os.path.isfile(os.path.join(v1, "home", ".config", "nfua", "taskbar", "settings.json")), "NFUA settings are in")
    t.ok(os.path.islink(os.path.join(v1, "home", "Documents", "latest-report")), "a link stays a link")
    t.ok(os.path.isfile(os.path.join(v1, "root", w.outside.lstrip("/"), "db.txt")), "a folder outside home is under root/")
    for junk in (".cache/junk", "Documents/proj/node_modules/dep.js", ".config/someapp/Cache/blob"):
        t.ok(not os.path.lexists(os.path.join(v1, "home", junk)), "excluded: %s" % junk)
    t.ok(not os.path.exists(os.path.join(v1, "home", "Documents", "secret.txt")), "the unreadable file is skipped")
    man = engine.read_manifest(v1)
    t.eq((man.get("mode"), man.get("based_on")), ("linked", None), "manifest: linked mode, first version")
    t.ok(man.get("warning_count", 0) >= 1 and any("secret" in x for x in man.get("warnings", [])), "the warning names the file")
    t.ok(os.path.isfile(os.path.join(snap_dir(), "settings.json")), "a copy of the settings on the drive")
    st = runner.read_state()
    t.eq((st.get("last", {}).get("name"), st.get("running")), (n1, None), "state: last result, nothing running")
    t.ok("notify-send" in w.calls() and "Backup finished" in w.calls(), "a notification at the end")

    # ---------------------------------------------------------------- second backup: incremental
    print("--", "incremental")
    time.sleep(1.1)
    sandbox.write(os.path.join(w.home, "Documents", "report.txt"), "quarterly numbers, fixed\n")
    sandbox.write(os.path.join(w.home, "Documents", "new.txt"), "new file\n")
    os.unlink(os.path.join(w.home, "Pictures", "cat.png"))
    rc, r2 = cli("--run")
    t.eq(rc, 0, "backup 2 runs: %s" % r2.get("why"))
    v2 = os.path.join(snap_dir(), r2.get("name", "?"))
    t.ok(r2.get("name") != n1, "a second version")
    i1 = os.stat(os.path.join(v1, "home", "Documents", "big.bin")).st_ino
    i2 = os.stat(os.path.join(v2, "home", "Documents", "big.bin")).st_ino
    t.eq(i1, i2, "an unchanged file is shared (hard link), not copied")
    t.ok(r2.get("bytes_new", 10 ** 9) < 1000, "only the changes were copied: %s bytes" % r2.get("bytes_new"))
    with open(os.path.join(v2, "home", "Documents", "report.txt")) as f:
        t.eq(f.read(), "quarterly numbers, fixed\n", "the changed file is new in version 2")
    with open(os.path.join(v1, "home", "Documents", "report.txt")) as f:
        t.eq(f.read(), "quarterly numbers\n", "version 1 keeps the old text")
    t.ok(not os.path.exists(os.path.join(v2, "home", "Pictures", "cat.png")), "a deleted file is not in version 2")
    t.ok(os.path.exists(os.path.join(v1, "home", "Pictures", "cat.png")), "but still in version 1")
    rc, ls = cli("--list", "--json")
    t.eq([v["name"] for v in ls.get("versions", [])], [r2.get("name"), n1], "--list: newest first")

    # ---------------------------------------------------------------- restore
    print("--", "restore")
    rc, pr = cli("--plan", "restore", n1, "--item", "home/Documents", "--item", "home/Pictures")
    t.eq((pr.get("new"), pr.get("both")), (1, 1), "plan: cat.png new, report.txt changed: %s" % {k: pr.get(k) for k in ("new", "both", "same", "failed")})
    t.ok(not os.path.exists(os.path.join(w.home, "Pictures", "cat.png")), "a plan restores nothing")
    rc, rr = cli("--restore", n1, "--item", "home/Documents", "--item", "home/Pictures")
    t.eq(rc, 1, "restore needs --yes")
    rc, rr = cli("--restore", n1, "--item", "home/Documents", "--item", "home/Pictures", "--yes")
    t.eq(rc, 0, "restore keep both: %s" % rr.get("errors"))
    t.ok(os.path.isfile(os.path.join(w.home, "Pictures", "cat.png")), "the deleted picture is back")
    with open(os.path.join(w.home, "Documents", "report.txt")) as f:
        t.eq(f.read(), "quarterly numbers, fixed\n", "keep both: the current file is untouched")
    both = [n for n in os.listdir(os.path.join(w.home, "Documents")) if n.startswith("report (restored ")]
    t.eq(len(both), 1, "keep both: the old one beside it: %s" % both)
    t.ok(os.path.isfile(os.path.join(w.home, "Documents", "new.txt")), "files newer than the version stay")
    rc, rr = cli("--restore", n1, "--item", "home/Documents/report.txt", "--conflict", "skip", "--yes")
    t.eq((rc, rr.get("skipped")), (0, 1), "skip leaves it")
    rc, rr = cli("--restore", n1, "--item", "home/Documents/report.txt", "--conflict", "replace", "--yes")
    with open(os.path.join(w.home, "Documents", "report.txt")) as f:
        t.eq((rc, f.read()), (0, "quarterly numbers\n"), "replace puts the old text back")
    other = os.path.join(w.root, "restored-here")
    rc, rr = cli("--restore", "latest", "--item", "home/Documents", "--to", other, "--yes")
    t.ok(rc == 0 and os.path.isfile(os.path.join(other, "home", "Documents", "notes", "todo.md")),
         "restore to another folder isolates under home/")
    t.ok(os.path.islink(os.path.join(other, "home", "Documents", "latest-report")), "links come back as links")
    rc, rr = cli("--restore", n1, "--item", "../etc", "--yes")
    t.eq(rc, 1, "a path out of the version is refused")
    t.ok(restore.settings_items(v1)[:2] == ["home/.config", "home/.bashrc"], "settings parts found in a version")

    # ---- hardening: permissions (0700/0600), home/root isolation, escaping symlinks ----
    import stat as _stat
    t.eq(_stat.S_IMODE(os.stat(snap_dir()).st_mode), 0o700, "plain backup set dir is 0700")
    t.eq(_stat.S_IMODE(os.stat(v1).st_mode), 0o700, "plain backup snapshot dir is 0700")
    t.eq(_stat.S_IMODE(os.stat(os.path.join(v1, "home")).st_mode), 0o700, "plain backup home dir is 0700")
    t.eq(_stat.S_IMODE(os.stat(os.path.join(v1, "manifest.json")).st_mode), 0o600, "manifest.json is 0600")
    t.eq(_stat.S_IMODE(os.stat(os.path.join(snap_dir(), "settings.json")).st_mode), 0o600, "settings.json is 0600")

    for bad_it in ("home/a\x00b", "home/.", "home/../etc", "root/.."):
        t.raises(Exception, lambda x=bad_it: restore.check_item(x), "check_item rejects %r" % bad_it)

    iso_snap = os.path.join(w.root, "iso-snap")
    iso_to = os.path.join(w.root, "iso-to")
    sandbox.write(os.path.join(iso_snap, "home", "same", "data.txt"), "from-home\n")
    sandbox.write(os.path.join(iso_snap, "root", "same", "data.txt"), "from-root\n")
    os.makedirs(os.path.join(iso_snap, "home", "links"), exist_ok=True)
    os.symlink("../../../../etc/passwd", os.path.join(iso_snap, "home", "links", "escape"))
    res_iso = restore.run(iso_snap, ["home/same", "root/same", "home/links"], to=iso_to, home=w.home)
    t.eq(open(os.path.join(iso_to, "home", "same", "data.txt")).read(), "from-home\n", "home/ isolated in <to>/home")
    t.eq(open(os.path.join(iso_to, "root", "same", "data.txt")).read(), "from-root\n", "root/ isolated in <to>/root")
    t.ok(res_iso["failed"] >= 1 and not os.path.lexists(os.path.join(iso_to, "home", "links", "escape")),
         "escaping symlink rejected during restore")

    sym_to = os.path.join(w.root, "sym-to")
    ext_dir = os.path.join(w.root, "ext-outside")
    os.makedirs(os.path.join(sym_to, "home"), exist_ok=True)
    os.makedirs(ext_dir, exist_ok=True)
    os.symlink(ext_dir, os.path.join(sym_to, "home", "same"))
    res_sym = restore.run(iso_snap, ["home/same"], to=sym_to, home=w.home)
    t.ok(res_sym["failed"] >= 1 and not os.path.exists(os.path.join(ext_dir, "data.txt")),
         "restore refuses destination parent symlink pointing outside <to>")

    # P0-13: reject symlink traversal even INSIDE dest_root and under root/ (dest_root="/")
    sym_in = os.path.join(w.root, "sym-inside")
    os.makedirs(os.path.join(sym_in, "home", "target_dir"), exist_ok=True)
    os.symlink(os.path.join(sym_in, "home", "target_dir"), os.path.join(sym_in, "home", "same"))
    res_sym_in = restore.run(iso_snap, ["home/same"], to=sym_in, home=w.home)
    t.ok(res_sym_in["failed"] >= 1 and not os.path.exists(os.path.join(sym_in, "home", "target_dir", "data.txt")),
         "restore refuses destination parent symlink even inside dest_root")
    root_link_dir = os.path.join(w.root, "root-sym-target")
    os.makedirs(root_link_dir, exist_ok=True)
    root_sym = os.path.join(w.root, "root-sym-parent")
    os.symlink(root_link_dir, root_sym)
    t.raises(Exception, lambda: restore._check_dest_safety("/", os.path.join(root_sym, "file.txt"), False),
             "root/ restore refuses symlink parent even when dest_root is /")

    # P0-13: atomic restore temp-file + os.replace (no partial file left on error)
    atom_dir = os.path.join(w.root, "atom-to")
    os.makedirs(os.path.join(atom_dir, "home", "same"), exist_ok=True)
    existing = os.path.join(atom_dir, "home", "same", "data.txt")
    sandbox.write(existing, "original-content\n")
    import shutil as _shutil
    real_copyfileobj = _shutil.copyfileobj

    def boom_copy(sf, df, *a, **kw):
        df.write(b"partial-junk")
        raise OSError(28, "No space left on device")

    _shutil.copyfileobj = boom_copy
    try:
        res_fail = restore.run(iso_snap, ["home/same"], to=atom_dir, conflict="replace", home=w.home)
    finally:
        _shutil.copyfileobj = real_copyfileobj
    t.ok(res_fail["failed"] >= 1, "simulated ENOSPC fails cleanly")
    with open(existing) as f:
        t.eq(f.read(), "original-content\n", "atomic restore leaves original file intact on ENOSPC")
    leftovers = [n for n in os.listdir(os.path.join(atom_dir, "home", "same")) if ".nfua-restore" in n]
    t.eq(leftovers, [], "no .nfua-restore temp file left behind after error")

    # ---------------------------------------------------------------- keep rules
    print("--", "keep rules")
    day = 86400.0
    now = time.mktime((2026, 11, 19, 12, 0, 0, 0, 0, -1))
    fake = [{"name": engine.stamp(now - i * day / 2), "time": now - i * day / 2} for i in range(200)]
    keep, gone = engine.prune_plan(fake, {"keep_last": 3, "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 3}, now)
    t.ok(fake[0]["name"] in keep and fake[2]["name"] in keep, "the newest 3 are kept")
    days = {k[:10] for k in keep}
    t.ok(len(days) >= 7, "one a day for a week: %d days" % len(days))
    t.ok(len(keep) <= 3 + 8 + 5 + 4, "not more than the rules: %d kept" % len(keep))
    t.ok(len(gone) > 150, "the rest goes")
    keep1, gone1 = engine.prune_plan(fake[:1], {"keep_last": 1, "keep_daily": 0, "keep_weekly": 0, "keep_monthly": 0}, now)
    t.eq((keep1, gone1), ([fake[0]["name"]], []), "the newest version is never removed")
    rc, _ = cli("--set", "keep_last=1", "keep_daily=0", "keep_weekly=0", "keep_monthly=0")
    time.sleep(1.1)
    rc, r3 = cli("--run")
    t.eq(rc, 0, "backup 3 runs")
    t.eq(sorted(r3.get("pruned", [])), sorted([n1, r2.get("name")]), "keep 1: the two older versions removed")
    t.eq([x for x in os.listdir(snap_dir()) if x[0].isdigit()], [r3.get("name")], "only the newest is left")
    with open(os.path.join(snap_dir(), r3["name"], "home", "Documents", "big.bin")) as f:
        t.eq(len(f.read()), 200000, "the shared file survives the removal of older versions")
    cli("--set", "keep_last=10", "keep_daily=7", "keep_weekly=4", "keep_monthly=12")

    # ---------------------------------------------------------------- delete
    print("--", "delete")
    time.sleep(1.1)
    rc, r4 = cli("--run")
    rc, dd = cli("--delete", r3["name"])
    t.eq(rc, 1, "delete needs --yes")
    rc, dd = cli("--delete", r3["name"], "--yes")
    t.eq((rc, dd.get("deleted")), (0, r3["name"]), "a version is deleted")
    rc, dd = cli("--delete", "2001-01-01_000000", "--yes")
    t.eq(rc, 1, "an unknown version is refused")

    # ---------------------------------------------------------------- drive missing
    print("--", "drive")
    w.mount(usb=False)
    rc, r = cli("--run")
    t.ok(rc == 1 and "not connected" in r.get("why", ""), "the drive away: not run (%s)" % r.get("why"))
    t.ok(os.path.isdir(w.usb), "(its empty mount folder is still there and is not taken for the drive)")
    rc, _ = cli("--set", "wait_minutes=0")
    rc, r = cli("--scheduled")
    t.ok(rc == 1 and r.get("skipped"), "scheduled: gives up after the wait (0 min here)")
    moved = os.path.join(w.root, "media", "jdoe", "STICK1")
    os.rename(w.usb, moved)
    w.usb = moved
    w.mount(usb=True)
    rc, r = cli("--run")
    t.eq(rc, 0, "the drive under a new mount point is found by its UUID: %s" % r.get("why"))
    t.ok(os.path.isdir(os.path.join(moved, "NFUA Backup", "jdoe-testpc", r.get("name", "?"))), "and used")

    # ---------------------------------------------------------------- waits
    print("--", "waits")
    rc, r = cli("--run", env=w.env(NFUA_BACKUP_GAMEMODE="on"))
    t.ok(rc == 1 and "Game Mode" in r.get("why", ""), "Game Mode on: a run by hand is not started")
    rc, r = cli("--run", env=w.env(NFUA_BACKUP_POWER_PROFILE="power-saver"))
    t.ok(rc == 1 and "power saving" in r.get("why", ""), "power saving on: not started")
    time.sleep(1.1)
    rc, r = cli("--run", "--anyway", env=w.env(NFUA_BACKUP_GAMEMODE="on"))
    t.eq(rc, 0, "--anyway runs (the window asks first)")
    rc, r = cli("--scheduled", env=w.env(NFUA_BACKUP_GAMEMODE="on"))
    t.ok(rc == 1 and r.get("skipped"), "scheduled during Game Mode: waits, then skips")
    batt = os.path.join(w.root, "sys", "BAT0")
    for f, v in (("type", "Battery"), ("status", "Discharging"), ("capacity", "12")):
        sandbox.write(os.path.join(batt, f), v + "\n")
    rc, r = cli("--run")
    t.ok(rc == 1 and "battery" in r.get("why", ""), "a low battery: not started")
    sandbox.write(os.path.join(batt, "status"), "Charging\n")

    # ---------------------------------------------------------------- room / FAT
    print("--", "room and FAT")
    rc, r = cli("--run", env=w.env(NFUA_BACKUP_FREE=1000))
    t.ok(rc == 1 and "Not enough room" in r.get("why", ""), "a full drive: refused before copying")
    time.sleep(1.1)
    rc, r = cli("--run", env=w.env(NFUA_BACKUP_NOLINKS=1))
    t.eq(rc, 0, "a drive without hard links: full copy: %s" % r.get("why"))
    vs = engine.snapshots(os.path.join(w.usb, "NFUA Backup", "jdoe-testpc"))
    t.eq(vs[0]["manifest"].get("mode"), "full", "manifest says full")
    a = os.stat(os.path.join(vs[0]["path"], "home", "Documents", "big.bin")).st_ino
    b = os.stat(os.path.join(vs[1]["path"], "home", "Documents", "big.bin")).st_ino
    t.ok(a != b, "nothing shared with the older version")

    # ---------------------------------------------------------------- cancel
    print("--", "cancel")
    slow = os.path.join(w.root, "bin", "slow-rsync")
    sandbox.write(slow, '#!/bin/sh\ncase " $* " in *" --dry-run "*) exec rsync "$@";; esac\nsleep 30\nexec rsync "$@"\n')
    os.chmod(slow, 0o755)
    time.sleep(1.1)
    p = subprocess.Popen(RUN + ["--run"], stdout=subprocess.PIPE, text=True, env=w.env(NFUA_BACKUP_RSYNC=slow))
    end = time.time() + 20
    while time.time() < end and not (runner.running_pid() and runner.read_state().get("running", {}).get("phase") in ("home", "root")):
        time.sleep(0.2)
    rc, ls = cli("--list", "--json")
    t.ok(ls.get("running") and ls["running"].get("pid") == p.pid, "--list shows the running backup")
    rc, c = cli("--cancel")
    t.eq(rc, 0, "cancel: %s" % c)
    out = json.loads(p.communicate(timeout=30)[0])
    t.ok(not out.get("done") and out.get("why") == "cancelled", "the run ends as cancelled: %s" % out.get("why"))
    left = [n for n in os.listdir(os.path.join(w.usb, "NFUA Backup", "jdoe-testpc")) if n.startswith(".")]
    t.eq(left, [], "no half version left behind")
    t.eq(runner.running_pid(), None, "nothing running after it")
    rc, c = cli("--cancel")
    t.eq(rc, 1, "cancel with nothing running: refused")

    # ---------------------------------------------------------------- schedule
    print("--", "schedule")
    rc, o = cli("--set", "schedule=daily", "schedule_time=21:30")
    t.eq(rc, 0, "schedule daily: %s" % o)
    svc, tmr = os.path.join(w.home, ".config", "systemd", "user", "nfua-backup.service"), \
        os.path.join(w.home, ".config", "systemd", "user", "nfua-backup.timer")
    conf = os.path.join(w.home, ".config", "systemd", "user", "nfua-backup.timer.d", "schedule.conf")
    t.ok(os.path.isfile(conf) and not os.path.exists(svc) and not os.path.exists(tmr),
         "schedule writes ONLY schedule.conf drop-in, not user service/timer files")
    with open(conf) as f:
        ct = f.read()
    t.ok("OnCalendar=\nOnCalendar=*-*-* 21:30:00" in ct, "drop-in clears and sets OnCalendar")
    t.ok("systemctl --user enable --now nfua-backup.timer" in w.calls(), "the timer is switched on (stand-in)")
    import datetime
    n = schedule.next_run({"schedule": "weekly", "schedule_time": "08:00", "schedule_day": "sun"},
                          datetime.datetime(2026, 11, 19, 12, 0))
    t.eq(n, datetime.datetime(2026, 11, 22, 8, 0), "next weekly run")
    n = schedule.next_run({"schedule": "daily", "schedule_time": "08:00"}, datetime.datetime(2026, 11, 19, 12, 0))
    t.eq(n, datetime.datetime(2026, 11, 20, 8, 0), "next daily run")
    # Legacy migration (P1-5): old ~/.config/systemd/user/nfua-backup.{service,timer} migrated on run
    os.unlink(conf)
    sandbox.write(svc, "[Unit]\nDescription=legacy\n[Service]\nExecStart=/old/bin --scheduled\n")
    sandbox.write(tmr, "[Unit]\nDescription=legacy\n[Timer]\nOnCalendar=*-*-* 21:30:00\n")
    time.sleep(1.1)
    rc, r_mig = cli("--run")
    t.eq(rc, 0, "backup run with legacy unit files succeeds: %s" % r_mig.get("why"))
    t.ok(os.path.isfile(conf) and not os.path.exists(svc) and not os.path.exists(tmr),
         "legacy service/timer migrated to drop-in schedule.conf on --run")
    t.ok("systemctl --user disable nfua-backup.timer" in w.calls() and
         "systemctl --user daemon-reload" in w.calls(), "migration reloads and re-enables timer")
    rc, o = cli("--set", "schedule=off")
    t.ok(rc == 0 and not os.path.exists(conf) and not os.path.exists(tmr) and not os.path.exists(svc),
         "off: the drop-in file is gone")
    t.ok("disable --now nfua-backup.timer" in w.calls(), "and the timer is switched off")
    # Legacy cleanup when schedule=off
    sandbox.write(svc, "[Unit]\nDescription=legacy\n")
    sandbox.write(tmr, "[Unit]\nDescription=legacy\n")
    t.ok(schedule.migrate_legacy({"schedule": "off"}), "migrate_legacy cleans disabled legacy units")
    t.ok(not os.path.exists(svc) and not os.path.exists(tmr) and not os.path.exists(conf),
         "disabled legacy units removed cleanly")
    # P1: user-installed host without static /usr/lib/systemd/user units vs packaged host with static units
    rc, o = cli("--set", "schedule=daily", "schedule_time=21:30", env=w.env(NFUA_BACKUP_STATIC_UNIT_DIRS=""))
    t.eq(rc, 0, "user-installed host (no static units): schedule=daily succeeds: %s" % o)
    t.ok(os.path.isfile(svc) and os.path.isfile(tmr) and os.path.isfile(conf),
         "without static units, sync writes user service/timer AND schedule.conf")
    with open(svc) as f:
        t.ok("--scheduled" in f.read(), "user-installed service runs --scheduled")
    # Transition to packaged static units: sync() removes user service/timer and keeps schedule.conf
    fake_static = os.path.join(w.root, "usr-lib-systemd-user")
    os.makedirs(fake_static, exist_ok=True)
    svc_txt, tmr_txt = schedule.static_texts()
    sandbox.write(os.path.join(fake_static, "nfua-backup.service"), svc_txt)
    sandbox.write(os.path.join(fake_static, "nfua-backup.timer"), tmr_txt)
    rc, o = cli("--set", "schedule=hourly", "schedule_time=00:15",
                env=w.env(NFUA_BACKUP_STATIC_UNIT_DIRS=fake_static))
    t.eq(rc, 0, "packaged host (with static units): schedule=hourly succeeds: %s" % o)
    t.ok(os.path.isfile(conf) and not os.path.exists(svc) and not os.path.exists(tmr),
         "with static units present, sync keeps only schedule.conf and cleans user unit copies")
    cli("--set", "schedule=off")
    # P2: invalid non-off schedule value raises ValueError cleanly
    t.raises(ValueError, lambda: schedule.sync({"schedule": "bogus"}), "sync rejects invalid non-off schedule")
    sandbox.write(svc, "[Unit]\nDescription=legacy\n")
    t.raises(ValueError, lambda: schedule.migrate_legacy({"schedule": "bogus"}),
             "migrate_legacy rejects invalid non-off schedule")
    if os.path.exists(svc):
        os.unlink(svc)
    rc, o = cli("--set", "schedule_time=25:00")
    t.eq(rc, 1, "a bad time is refused")

    # ---------------------------------------------------------------- gate
    print("--", "gate")
    ce = w.env(CLAUDECODE="1")
    vbefore = sorted(os.listdir(os.path.join(w.usb, "NFUA Backup", "jdoe-testpc")))
    for args in (["--run"], ["--scheduled"], ["--restore", "latest", "--yes"], ["--delete", "latest", "--yes"],
                 ["--target", w.root], ["--set", "schedule=daily"], ["--cancel"]):
        rc, o = cli(*args, env=ce)
        t.eq(rc, 1, "Claude session: %s refused" % args[0])
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, o = cli("--run", env=w.env(**{marker: "1"}))
        t.eq(rc, 1, "agent session (%s): --run refused" % marker)
        rc, o = cli("--set", "schedule=daily", env=w.env(**{marker: "1"}))
        t.eq(rc, 1, "agent session (%s): --set refused" % marker)
    t.eq(sorted(os.listdir(os.path.join(w.usb, "NFUA Backup", "jdoe-testpc"))), vbefore, "nothing changed on the drive")
    t.ok(not os.path.exists(tmr), "no timer made")
    rc, o = cli("--list", "--json", env=ce)
    t.ok(rc == 0 and o.get("gate"), "--list works and reports the gate")
    rc, o = cli("--plan", "backup", env=ce)
    t.ok(rc == 0 and o.get("files"), "--plan works")

    # ---------------------------------------------------------------- fence
    print("--", "fence")
    e = w.env()
    del e["NFUA_BACKUP_FENCE"]
    rc, o = cli("--run", env=e)
    t.ok(rc == 1 and "FENCE" in o.get("why", ""), "harness without a fence: nothing written (%s)" % o.get("why"))
    e = w.env(NFUA_BACKUP_FENCE=os.path.join(w.root, "elsewhere"))
    os.makedirs(os.path.join(w.root, "elsewhere"))
    rc, o = cli("--run", env=e)
    t.ok(rc == 1 and "outside the test fence" in o.get("why", ""), "a target outside the fence is refused")
finally:
    w.close()
    t.eq(sandbox.fingerprint(), before, "the real settings / state / timer files are unchanged")
    t.ok(not os.path.exists(w.root), "the test world is removed")
sys.exit(t.finish())
