"""The engine on a fake root tree in the test's own folder, with the REAL rsync (through a logging wrapper that
refuses any path outside the folder): points, hard links, excludes, restore at the boot step, undo, a failed
restore put back, an interrupted restore, the space floor and its watchdog, pruning, delete, the guards,
and the btrfs engine with stand-in btrfs / mount.     python3 tests/test_engine.py"""
import json
import os
import shutil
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

import fixture                                        # noqa: E402
from fixture import GB, put, read                     # noqa: E402
from nfua_restore import auto, boot, config, engine, excludes, names, packages   # noqa: E402

t = Checks("engine")
BASE = tempfile.mkdtemp(prefix="nfua-restore-engine-")
quiet = lambda *a: None                               # noqa: E731


def world(name):
    return fixture.build(os.path.join(BASE, name))


def snap(fx, pid, rel):
    return os.path.join(fx.root, "var/lib/nfua-restore/snapshots", pid, "root", rel.lstrip("/"))


def test_detect():
    fx = world("detect")
    cls, why = engine.detect(fx.ctx())
    t.eq(cls.kind, "rsync", "ext4 root: the rsync engine", why)
    bw = fixture.btrfs_world(os.path.join(BASE, "detect-btrfs"))
    t.eq(engine.detect(bw.ctx())[0].kind, "btrfs", "btrfs root on @: the btrfs engine")
    put(os.path.join(bw.proc, "self/mountinfo"), "26 1 0:30 / / rw - btrfs /dev/vda2 rw\n")
    t.eq(engine.detect(bw.ctx())[0].kind, "rsync", "btrfs root without @: rsync")


def test_guards():
    fx = world("guards")
    c = fx.ctx()
    os.rmdir(fx.r("/standin"))
    t.raises(engine.Failure, c.guard, "a root without standin/ is refused")
    t.raises(engine.Failure, engine.Ctx(root="/", env={}).guard, "the real / as a fake root is refused")
    if os.geteuid() != 0:
        t.raises(engine.Failure, engine.Ctx(root="", env={}).guard, "the real system as a normal user is refused")
    t.raises(engine.Failure, lambda: engine.safe_rmtree("/etc", fx.r("/var/lib/nfua-restore/snapshots")),
             "safe_rmtree refuses a path outside its folder")
    t.raises(engine.Failure, lambda: engine.safe_rmtree(fx.r("/var/lib/nfua-restore/snapshots"),
                                                         fx.r("/var/lib/nfua-restore/snapshots")),
             "safe_rmtree refuses the folder itself")
    os.makedirs(fx.r("/standin"))
    put(fx.r("/var/lib/nfua-restore/snapshots/x/link-target/keep.txt"), "keep")
    os.symlink(fx.r("/etc"), fx.r("/var/lib/nfua-restore/snapshots/x/etc-link"))
    engine.safe_rmtree(fx.r("/var/lib/nfua-restore/snapshots/x"), fx.r("/var/lib/nfua-restore/snapshots"))
    t.ok(os.path.isfile(fx.r("/etc/fstab")) and not os.path.exists(fx.r("/var/lib/nfua-restore/snapshots/x")),
         "safe_rmtree removes a link, never what it points to")


def test_first_and_second_point():
    fx = world("points")
    c = fx.ctx()
    e = engine.engine_for(c)
    m1 = e.create("First point", "Manual", log=quiet)
    s = lambda rel: snap(fx, m1["id"], rel)          # noqa: E731
    t.ok(m1["complete"] and m1["type"] == "Manual" and m1["description"] == "First point", "point 1 made", m1)
    t.ok(read(s("/etc/app.conf")) == "setting=original\n" and read(s("/usr/bin/tool-a")) == "binary tool-a 1.0",
         "system files are in the point")
    t.ok(os.path.islink(s("/usr/bin/tool-link")), "links stay links")
    t.eq(oct(os.stat(s("/etc/shadow")).st_mode & 0o777), "0o600", "modes are kept")
    t.ok(os.path.isdir(s("/home")) and os.listdir(s("/home")) == [], "/home is an empty folder in the point")
    for rel in ("/var/log/syslog", "/boot/efi/EFI/ubuntu/grubx64.efi", "/tmp/session.tmp", "/swapfile",
                "/var/swap/extra.swap", "/var/lib/docker/overlay2/layer.tar", "/root/.cache/junk.bin",
                "/var/cache/apt/archives/tool-a_1.0_amd64.deb", "/var/lib/apt/lists/archive_Packages",
                "/proc/1/status", "/mnt/share/movie.mkv", "/var/lib/nfua-install/rollback/1/a.deb"):
        t.ok(not os.path.exists(s(rel)), "left out of the point: %s" % rel)
    t.ok(not os.path.exists(s("/var/lib/nfua-restore/snapshots")), "the points are not inside a point")
    t.ok(os.path.isfile(s("/boot/grub/grubenv")), "grubenv is in the point (only a restore keeps the current one)")
    snaps = fx.r("/var/lib/nfua-restore/snapshots")
    t.eq(oct(os.stat(snaps).st_mode & 0o777), "0o700", "the copies are root-only (0700)")
    pj = fx.r("/var/lib/nfua-restore/points/%s/point.json" % m1["id"])
    t.eq(oct(os.stat(pj).st_mode & 0o777), "0o644", "the index entry is readable by everyone")
    pk = e.index.packages(m1["id"])
    t.eq(sorted(pk), ["linux-image-6.8.0-50-generic:amd64", "tool-a:amd64", "tool-b:amd64"], "packages.tsv")
    t.eq(m1["kernels"], ["6.8.0-50-generic"], "kernels of the point")
    t.ok(m1.get("files", 0) > 10 and m1.get("new_bytes", 0) >= 200000, "rsync stats recorded", m1)
    t.ok(not [n for n in os.listdir(snaps) if n.startswith(".")], "no half-made folder left")
    u = engine.read_json(fx.r("/var/lib/nfua-restore/usage.json"))
    t.ok(u and u["bytes"] and u["bytes"] > 200000, "space used measured (du)", u)
    # second point: unchanged files are hard links of the first
    fx.tick()
    put(fx.r("/etc/app.conf"), "setting=changed\n")
    m2 = e.create("Second point", "Install", log=quiet)
    a, b = os.stat(s("/usr/lib/libbig.so")), os.stat(snap(fx, m2["id"], "/usr/lib/libbig.so"))
    t.ok(a.st_ino == b.st_ino and b.st_nlink == 2, "an unchanged file is a hard link to the newer point")
    t.ok(os.stat(s("/etc/app.conf")).st_ino != os.stat(snap(fx, m2["id"], "/etc/app.conf")).st_ino,
         "a changed file is a new copy")
    t.ok(m2["new_bytes"] < 1000 and m2["linked_to"] == m1["id"], "point 2 only stores changed files", m2)
    t.ok(m2["id"] != m1["id"] and [m["id"] for m in e.points()] == [m1["id"], m2["id"]], "two points, oldest first")
    t.eq(e.exclusive_bytes(m1["id"]) > 0 and e.exclusive_bytes(m1["id"]) < 100000, True,
         "deleting point 1 would only free its own changed files")
    t.eq(fx.decoys_changed(), [], "no decoy changed by making points")
    rs = [x for x in fx.calls() if x["cmd"] == "rsync"]
    t.ok(rs and all("-aHAXx" in x["args"] and "--numeric-ids" in x["args"] for x in rs),
         "rsync runs with -aHAXx --numeric-ids (one file system)")
    t.ok(any(a.startswith("--link-dest=") for a in rs[-1]["args"]), "the second run links to the first")
    # extra excludes
    fx.set_config(extra_excludes=["/opt/big"])
    put(fx.r("/opt/big/data.bin"), "big")
    put(fx.r("/opt/small/x"), "small")
    fx.tick()
    m3 = engine.engine_for(fx.ctx()).create("Third", "Manual", log=quiet)
    t.ok(not os.path.exists(snap(fx, m3["id"], "/opt/big/data.bin")) and
         os.path.isfile(snap(fx, m3["id"], "/opt/small/x")), "extra excludes are left out")


def test_restore_and_undo():
    fx = world("restore")
    c = fx.ctx()
    e = engine.engine_for(c)
    m1 = e.create("Before the changes", "Manual", log=quiet)
    fx.tick()
    # the system changes after the point
    fx.install("tool-c", "3.0")
    fx.remove("tool-b")
    put(fx.r("/etc/app.conf"), "setting=broken\n")
    put(fx.r("/etc/new.conf"), "new\n")
    put(fx.r("/boot/vmlinuz-6.8.0-60-generic"), "kernel 60")
    put(fx.r("/boot/grub/grubenv"), "next_entry=other\n")
    put(fx.r("/boot/grub/x86_64-efi/normal.mod"), "module v2")
    put(fx.r("/usr/local/libexec/nfua-restore/nfua-restore-helper"), "helper version NEWER")
    put(fx.r("/home/jdoe/Documents/new-letter.odt"), "letter")
    put(fx.r("/var/log/syslog"), "log line 1\nlog line 2\n")
    fx.decoys["/var/log/syslog"] = "log line 1\nlog line 2\n"
    put(fx.r("/boot/efi/EFI/ubuntu/grubx64.efi"), "efi v2")
    fx.decoys["/boot/efi/EFI/ubuntu/grubx64.efi"] = "efi v2"
    before_now = fx.packages()
    # the affected programs (what --scan shows)
    d = packages.diff(before_now, e.index.packages(m1["id"]))
    t.eq([x["name"] for x in d["removed"]], ["tool-c"], "scan: tool-c would be removed")
    t.eq([x["name"] for x in d["added"]], ["tool-b"], "scan: tool-b would come back")
    # schedule + boot step
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    t.ok(boot.pending(c)["id"] == m1["id"], "pending.json written")
    fx.tick()
    res = boot.run(c, e, log=quiet)
    t.ok(res["ok"] and res["changed"] and res["reboot"], "the boot step restored and wants a restart", res)
    t.ok(read(fx.r("/etc/app.conf")) == "setting=original\n", "a changed setting is back")
    t.ok(not os.path.exists(fx.r("/usr/bin/tool-c")) and not os.path.exists(fx.r("/etc/new.conf")),
         "files added after the point are gone")
    t.eq(read(fx.r("/usr/bin/tool-b")), "binary tool-b 2.0", "a removed program is back")
    t.eq(sorted(k.split(":")[0] for k in fx.packages()), ["linux-image-6.8.0-50-generic", "tool-a", "tool-b"],
         "the package database is the point's")
    t.ok(not os.path.exists(fx.r("/boot/vmlinuz-6.8.0-60-generic")), "kernels match the point")
    t.eq(read(fx.r("/boot/grub/grubenv")), "next_entry=other\n", "kept on restore: grubenv")
    t.eq(read(fx.r("/boot/grub/x86_64-efi/normal.mod")), "module v2", "kept on restore: boot loader modules")
    t.eq(read(fx.r("/usr/local/libexec/nfua-restore/nfua-restore-helper")), "helper version NEWER",
         "kept on restore: the restore helper itself")
    t.eq(read(fx.r("/home/jdoe/Documents/new-letter.odt")), "letter", "personal files made later stay")
    t.eq(fx.decoys_changed(), [], "no decoy changed by the restore (home, logs, EFI, swap, ...)")
    t.ok(boot.pending(c) is None and boot.running(c) is None, "nothing left pending")
    r = boot.last_result(c)
    t.ok(r and r["ok"] and r["undo_id"] and r["id"] == m1["id"] and r["result_id"], "last-result.json", r)
    undo = e.index.get(r["undo_id"])
    t.ok(undo and undo["type"] == "Undo" and "Before restoring" in undo["description"], "the undo point is listed")
    t.ok(read(snap(fx, r["undo_id"], "/usr/bin/tool-c")) == "binary tool-c 3.0", "the undo point holds the changes")
    # undo the restore
    fx.tick()
    with engine.Lock(c):
        boot.schedule(c, e, r["undo_id"], 1000)
    res2 = boot.run(c, e, log=quiet)
    t.ok(res2["ok"], "undo restore ran", res2)
    t.ok(read(fx.r("/usr/bin/tool-c")) == "binary tool-c 3.0" and read(fx.r("/etc/app.conf")) == "setting=broken\n"
         and not os.path.exists(fx.r("/usr/bin/tool-b")), "undo: the system is as before the restore")
    t.eq(fx.decoys_changed(), [], "no decoy changed by the undo")
    t.eq(boot.run(c, e, log=quiet), None, "nothing pending: the boot step does nothing")


def test_failed_restore_put_back():
    fx = world("fail")
    c = fx.ctx()
    e = engine.engine_for(c)
    m1 = e.create("Good state", "Manual", log=quiet)
    fx.tick()
    fx.install("tool-x", "9")
    put(fx.r("/etc/app.conf"), "setting=current\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    fx.tick()
    c2 = fx.ctx(env=fx.env(STANDIN_RSYNC_FAIL="snapshots/%s/root" % m1["id"]))
    res = boot.run(c2, engine.engine_for(c2), log=quiet)
    t.ok(not res["ok"] and not res["changed"] and "nothing was changed" in res["message"],
         "a failed restore says nothing was changed", res)
    t.eq(read(fx.r("/etc/app.conf")), "setting=current\n", "the system is as it was")
    t.ok(os.path.isfile(fx.r("/usr/bin/tool-x")), "programs installed later are still there")
    t.ok(not res["reboot"], "no extra restart when nothing changed")
    # undo point missing too: the message says how to recover from a console
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    fx.tick()
    c3 = fx.ctx(env=fx.env(STANDIN_RSYNC_FAIL="snapshots/"))
    res = boot.run(c3, engine.engine_for(c3), log=quiet)
    t.ok(not res["ok"] and res["changed"] and "--restore" in res["message"], "double failure names the console fix",
         res)
    # a damaged point is never applied
    os.unlink(snap(fx, m1["id"], "/var/lib/dpkg/status"))
    t.raises(engine.Failure, lambda: e.check_point(m1["id"]), "a damaged point is refused")


def test_interrupted():
    fx = world("interrupted")
    c = fx.ctx()
    e = engine.engine_for(c)
    m1 = e.create("Base", "Manual", log=quiet)
    fx.tick()
    u = e.create("Undo made at the first attempt", "Undo", log=quiet, prune=False)
    put(fx.r("/etc/app.conf"), "setting=x\n")
    engine.write_json(fx.r("/var/lib/nfua-restore/running.json"),
                      {"id": m1["id"], "attempt": 1, "undo_id": u["id"], "by_uid": 1000})
    n_before = len(e.points())
    fx.tick()
    res = boot.run(c, e, log=quiet)
    t.ok(res["ok"] and res["undo_id"] == u["id"] and res["interrupted_before"], "an interrupted restore runs again",
         res)
    t.eq(len(e.points()), n_before, "the undo point of the first attempt is reused")
    t.eq(read(fx.r("/etc/app.conf")), "setting=original\n", "and finishes the restore")
    engine.write_json(fx.r("/var/lib/nfua-restore/running.json"), {"id": m1["id"], "attempt": 2, "undo_id": u["id"]})
    res = boot.run(c, e, log=quiet)
    t.ok(not res["ok"] and "given up" in res["message"] and u["id"] in res["message"], "after two attempts: given up",
         res)
    t.ok(boot.running(c) is None, "running.json removed after giving up")
    # the boot option leaves a pending restore alone
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    put(os.path.join(fx.proc, "cmdline"), "quiet %s\n" % names.SKIP_PARAM)
    res = boot.run(c, e, log=quiet)
    t.ok(res["skipped"] and boot.pending(c), "nfua-restore.skip leaves the restore pending")
    with engine.Lock(c):
        t.ok(boot.cancel(c, e) and boot.pending(c) is None, "a pending restore can be cancelled")


def test_space():
    fx = world("space")
    c = fx.ctx()
    e = engine.engine_for(c)
    t.eq(e.floor(), 20 * GB, "floor = max(15 GB, 2 % of a 1 TB disk)")
    fx.disk.free = 10 * GB
    t.raises(engine.Failure, lambda: e.create("x", "Manual", log=quiet), "no point when free space is under the floor")
    t.ok(not os.listdir(fx.r("/var/lib/nfua-restore/snapshots")), "nothing half-made after the refusal")
    fx.disk.free = 600 * GB
    a1 = e.create("auto 1", "Install", log=quiet)
    fx.tick()
    man = e.create("manual", "Manual", log=quiet)
    fx.tick()
    a2 = e.create("auto 2", "Update", log=quiet)
    fx.tick()
    # under the floor + 1 GB: the oldest automatic point goes, then the space is enough
    calls = [0]

    def shrinking(path, real=fx.disk):
        calls[0] += 1
        s = real(path)
        if not os.path.isdir(snap(fx, a1["id"], "/")):
            return s
        s.f_bavail = (20 * GB) // 4096
        return s
    c2 = fx.ctx(statvfs=shrinking)
    gone = engine.engine_for(c2).make_room(log=quiet)
    t.eq(gone, [a1["id"]], "make_room prunes the oldest automatic point first")
    ids = [m["id"] for m in e.points()]
    t.ok(man["id"] in ids and a2["id"] in ids, "manual and newer points stay")
    # the watchdog: free space drops under the floor while copying
    fx.disk.low_while_copying = 5 * GB
    c3 = fx.ctx(env=fx.env(STANDIN_RSYNC_SLOW="0.6"))
    e3 = engine.engine_for(c3)
    try:
        e3.create("too big", "Manual", log=quiet, prune=False)
        t.ok(False, "the watchdog stops a point that would fill the disk")
    except engine.Failure as x:
        t.eq(x.kind, "NoSpace", "the watchdog stops a point that would fill the disk", x.message)
    t.ok(not [n for n in os.listdir(fx.r("/var/lib/nfua-restore/snapshots")) if n.startswith(".partial")],
         "the half-made point was removed")
    fx.disk.low_while_copying = None
    # cancel
    stop = {"now": False}
    c4 = fx.ctx(env=fx.env(STANDIN_RSYNC_SLOW="0.6"))
    import threading
    threading.Timer(0.15, lambda: stop.update(now=True)).start()
    try:
        engine.engine_for(c4).create("cancelled", "Manual", log=quiet, should_stop=lambda: stop["now"])
        t.ok(False, "Cancel stops a point")
    except engine.Failure as x:
        t.eq(x.kind, "Cancelled", "Cancel stops a point")
    t.ok(len(e.points()) == 2, "nothing kept after Cancel")
    # a leftover of a crash is removed at the next start
    os.makedirs(fx.r("/var/lib/nfua-restore/snapshots/.partial-20260101-000000/root/etc"))
    os.makedirs(fx.r("/var/lib/nfua-restore/snapshots/.deleting-20250101-000000/root"))
    e.leftovers(log=quiet)
    t.eq([n for n in os.listdir(fx.r("/var/lib/nfua-restore/snapshots")) if n.startswith(".")], [],
         "leftovers of an interrupted job are removed")
    # an index entry lost after a crash comes back from the copy
    e.index.drop(man["id"])
    e.leftovers(log=quiet)
    t.ok(e.index.get(man["id"]) is not None, "a lost index entry is rebuilt from the copy")


def test_prune_and_delete():
    fx = world("prune")
    fx.set_config(keep_count=3)
    e = engine.engine_for(fx.ctx())
    made = []
    for i, ty in enumerate(("Manual", "Install", "Install", "Manual", "Update")):
        fx.tick()
        made.append(e.create("p%d" % i, ty, log=quiet))
        e.cfg = config.load(fx.root)
        if i == 1:
            e.set_pinned(made[1]["id"], True)
    ids = [m["id"] for m in e.points()]
    t.eq(len(ids), 3, "keep_count 3: three points left")
    t.ok(made[1]["id"] in ids, "a pinned point is never pruned")
    t.ok(made[0]["id"] in ids or made[3]["id"] in ids, "manual points go after automatic ones")
    t.ok(made[2]["id"] not in ids, "the oldest unpinned automatic point went first")
    t.ok(made[4]["id"] in ids, "the newest point stays")
    # delete any point, also a pinned one (full control)
    e.delete(made[1]["id"])
    t.ok(e.index.get(made[1]["id"]) is None and not os.path.exists(snap(fx, made[1]["id"], "/")),
         "delete removes the copy and the index entry")
    left = [m["id"] for m in e.points()]
    for pid in left:
        t.ok(os.path.isfile(snap(fx, pid, "/usr/lib/libbig.so")), "the other points keep their files (%s)" % pid)
    # max_percent: the fake disk is 1 TB, usage counted by du is tiny -> nothing pruned
    fx.set_config(keep_count=10, max_percent=1)
    e.cfg = config.load(fx.root)
    t.eq(e.prune(log=quiet), [], "under max_percent nothing is pruned")
    fx.disk.total = 100000                       # a tiny disk: 1 % is far under the usage
    t.ok(len(e.prune(keep=(left[-1],), log=quiet)) >= 1 and [m["id"] for m in e.points()][-1] == left[-1],
         "over max_percent the oldest go, the newest stays")


def test_btrfs():
    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs"))
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    t.eq(e.kind, "btrfs", "btrfs engine chosen")
    m1 = e.create("btrfs point", "Manual", log=quiet)
    sp = os.path.join(bw.top, "@nfua-restore", m1["id"])
    t.ok(os.path.isfile(os.path.join(sp, ".standin-readonly")) and os.path.isfile(os.path.join(sp, "etc/app.conf")),
         "a read-only snapshot of @ in the top-level volume")
    t.ok(any(x["cmd"] == "mount" and "subvolid=5" in x["args"] for x in bw.calls()), "the top-level volume mounted")
    t.eq(sorted(e.index.packages(m1["id"])), ["linux-image-6.8.0-50-generic:amd64", "tool-a:amd64", "tool-b:amd64"],
         "btrfs: packages.tsv")
    bw.tick()
    bw.install("tool-z", "1")
    put(bw.r("/etc/app.conf"), "setting=btrfs-changed\n")
    put(bw.r("/var/log/syslog"), "btrfs log 2\n")
    put(bw.r("/usr/local/libexec/nfua-restore/nfua-restore-helper"), "helper NEWER")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()
    res = boot.run(c, e, log=quiet)
    t.ok(res["ok"] and res["undo_id"], "btrfs restore swapped @", res)
    new_root = os.path.join(bw.top, "@")
    t.eq(read(os.path.join(new_root, "etc/app.conf")), "setting=original\n", "btrfs: the new @ is the point")
    t.ok(not os.path.exists(os.path.join(new_root, "usr/bin/tool-z")), "btrfs: later programs gone")
    t.eq(read(os.path.join(new_root, "var/log/syslog")), "btrfs log 2\n", "btrfs: logs carried over")
    t.eq(read(os.path.join(new_root, "usr/local/libexec/nfua-restore/nfua-restore-helper")), "helper NEWER",
         "btrfs: the restore helper carried over")
    undo = os.path.join(bw.top, "@nfua-restore", res["undo_id"])
    t.ok(os.path.isfile(os.path.join(undo, "usr/bin/tool-z")) and os.path.isfile(os.path.join(undo, ".standin-readonly")),
         "btrfs: the old @ is the read-only undo point")
    nxt = os.path.join(new_root, "var/lib/nfua-restore")
    t.ok(engine.read_json(os.path.join(nxt, "last-result.json"))["ok"], "btrfs: the result is in the new system")
    t.ok(engine.read_json(os.path.join(nxt, "points", res["undo_id"], "point.json"))["type"] == "Undo",
         "btrfs: the undo point is listed in the new system")
    t.ok(not os.path.exists(os.path.join(nxt, "running.json")), "btrfs: nothing pending in the new system")
    t.ok(os.path.isdir(os.path.join(bw.top, "@home")), "btrfs: @home untouched")
    e2 = engine.engine_for(bw.ctx(env=bw.env(**bw.env_extra)))
    e2.delete(m1["id"])
    t.ok(not os.path.exists(sp), "btrfs: delete removes the snapshot")
    put(bw.r("/etc/fstab"), "UUID=1 / btrfs subvolid=256 0 1\n")
    m = e2.create("x", "Manual", log=quiet)
    t.raises(engine.Failure, lambda: e2.check_point(m["id"]), "btrfs: fstab with subvolid= is refused")


def test_btrfs_nfua_layout():
    """The distro's layout: @restore at /var/lib/nfua-restore/snapshots, @log, a nested subvolume (docker)."""
    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs-nfua"), layout="nfua")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    t.eq(e.restore_subvol(), "/@restore", "layout: @restore is mounted at the snapshots folder")
    m1 = e.create("nfua layout point", "Manual", log=quiet)
    sp = os.path.join(bw.top, "@restore", m1["id"])
    t.ok(os.path.isfile(os.path.join(sp, "etc/app.conf")) and os.path.isfile(os.path.join(sp, ".standin-readonly")),
         "the point is a read-only snapshot inside @restore")
    t.ok(not any(x["cmd"] == "mount" for x in bw.calls()), "making a point needs no top-level mount")
    t.eq(m1.get("nested_subvolumes"), ["var/lib/docker"], "nested subvolumes are recorded with the point")
    t.ok(os.path.isdir(os.path.join(sp, "var/lib/docker")) and
         not os.path.exists(os.path.join(sp, "var/lib/docker/volumes")), "container data is not in the point")
    s = __import__("nfua_restore.info", fromlist=["info"]).scan(c, m1["id"])
    t.ok(any("var/lib/docker" in n for n in s["notes"]), "--scan names the nested subvolumes", s["notes"])
    bw.tick()
    bw.install("tool-z", "1")
    put(bw.r("/var/lib/docker/volumes/db/data.bin"), "container data v2")
    put(bw.r("/etc/app.conf"), "setting=nfua-changed\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()
    res = boot.run(c, engine.engine_for(c), log=quiet)
    t.ok(res["ok"] and res["undo_id"], "restore swapped @", res)
    new_root = os.path.join(bw.top, "@")
    undo = os.path.join(bw.top, "@restore", res["undo_id"])
    t.eq(read(os.path.join(new_root, "etc/app.conf")), "setting=original\n", "the new @ is the point")
    t.ok(not os.path.exists(os.path.join(new_root, "usr/bin/tool-z")), "later programs are gone")
    t.eq(read(os.path.join(new_root, "var/lib/docker/volumes/db/data.bin")), "container data v2",
         "container data (nested subvolume) moved into the new @, unchanged")
    t.ok(os.path.isfile(os.path.join(undo, "usr/bin/tool-z")) and os.path.isfile(os.path.join(undo, ".standin-readonly")),
         "the old @ is the read-only Undo point inside @restore")
    t.ok(not os.path.exists(os.path.join(undo, "var/lib/docker/volumes")), "the undo point no longer holds the container data")
    t.ok(os.path.isdir(sp), "the restored point itself is still there")
    nxt = os.path.join(new_root, "var/lib/nfua-restore")
    ids = sorted(os.listdir(os.path.join(nxt, "points")))
    t.ok(m1["id"] in ids and res["undo_id"] in ids, "the new system lists the point and the undo point", ids)
    t.ok(engine.read_json(os.path.join(nxt, "last-result.json"))["nested_moved"] == ["var/lib/docker"],
         "the result says which nested subvolumes were moved")
    t.ok(not os.path.exists(os.path.join(nxt, "running.json")), "nothing pending in the new system")
    t.ok(any(x["cmd"] == "mount" and "subvolid=5" in x["args"] for x in bw.calls()), "a restore mounts the top level")
    t.ok(not [d for d in os.listdir(bw.top) if d.startswith("@old")], "nothing left at the top level")


def _btrfs_scheduled(name):
    """The distro layout with a point, then later changes (a program, container data v2), restore scheduled."""
    bw = fixture.btrfs_world(os.path.join(BASE, name), layout="nfua")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    m1 = e.create("good state", "Manual", log=quiet)
    bw.tick()
    bw.install("tool-z", "1")
    put(bw.r("/var/lib/docker/volumes/db/data.bin"), "container data v2")
    put(bw.r("/etc/app.conf"), "setting=current\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()
    return bw, m1


def _btrfs_as_before(bw, label):
    root = os.path.join(bw.top, "@")
    t.eq(read(os.path.join(root, "etc/app.conf")), "setting=current\n", label + ": @ is the system as it was")
    t.ok(os.path.isfile(os.path.join(root, "usr/bin/tool-z")), label + ": later programs still there")
    t.eq(read(os.path.join(root, "var/lib/docker/volumes/db/data.bin")), "container data v2",
         label + ": container data (nested subvolume) is in @")
    store = os.path.join(bw.top, "@restore")
    left = sorted(n for n in os.listdir(store) if n.startswith(".failed-"))
    t.eq(left, [], label + ": the half-built @ was removed")


def test_btrfs_carry_over_fails():
    """H-07: a failure after @ was swapped (cp failing in the middle of carry_over, or later after the nested
    subvolumes moved) puts the old @ back; "nothing was changed" only when that is true."""
    bw, m1 = _btrfs_scheduled("btrfs-cpfail")
    before = sorted(os.listdir(os.path.join(bw.top, "@restore")))
    c = bw.ctx(env=bw.env(STANDIN_CP_FAIL="boot/grub/grubenv", **bw.env_extra))
    res = boot.run(c, engine.engine_for(c), log=quiet)
    t.ok(any(x["cmd"] == "cp" and "var/log" in " ".join(x["args"]) for x in bw.calls()),
         "cp stand-in: copies before the failing one ran (a failure in the middle)")
    t.ok(not res["ok"] and not res["changed"] and "nothing was changed" in res["message"]
         and "grubenv" in res["message"], "cp failing in carry_over: put back, nothing was changed", res)
    t.ok(not res["reboot"], "cp failing: no restart")
    _btrfs_as_before(bw, "cp failing")
    t.eq(sorted(os.listdir(os.path.join(bw.top, "@restore"))), before, "cp failing: no undo subvolume left over")
    st = os.path.join(bw.top, "@", "var/lib/nfua-restore")
    t.ok(not engine.read_json(os.path.join(st, "last-result.json"))["changed"], "cp failing: the result file agrees")
    t.ok(not os.path.exists(os.path.join(st, "running.json")) and not os.path.exists(os.path.join(st, "pending.json")),
         "cp failing: nothing pending")
    t.ok(not os.path.exists(os.path.join(bw.top, "@", ".standin-readonly")), "cp failing: @ is writable")

    # a failure after the nested subvolumes were moved: they go back too
    bw, m1 = _btrfs_scheduled("btrfs-latefail")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    real = engine.packages.read_status
    engine.packages.read_status = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stand-in failure"))
    try:
        res = boot.run(c, engine.engine_for(c), log=quiet)
    finally:
        engine.packages.read_status = real
    t.ok(not res["ok"] and not res["changed"] and "nothing was changed" in res["message"],
         "late failure: put back, nothing was changed", res)
    _btrfs_as_before(bw, "late failure")

    # putting back fails too: the result says the system WAS changed, names the way back, and the undo
    # point is listed in the system that starts next
    bw, m1 = _btrfs_scheduled("btrfs-nofix")
    c = bw.ctx(env=bw.env(STANDIN_CP_FAIL="boot/grub/grubenv", **bw.env_extra))
    store = os.path.join(bw.top, "@restore")
    real_rename = os.rename

    def rename(a, b, *r, **k):
        if os.path.dirname(str(a)) == store and not os.path.basename(str(a)).startswith(".") \
                and str(b) == os.path.join(bw.top, "@"):
            raise OSError(30, "stand-in: read-only file system")
        return real_rename(a, b, *r, **k)
    os.rename = rename
    try:
        res = boot.run(c, engine.engine_for(c), log=quiet)
    finally:
        os.rename = real_rename
    uid = res.get("undo_id")
    t.ok(not res["ok"] and res["changed"] and "nothing was changed" not in res["message"].lower()
         and uid and ("--restore %s" % uid) in res["message"], "put back failing: changed, the fix is named", res)
    t.ok(res["reboot"], "put back failing: the boot step says so (changed => restart into the system that starts)")
    t.ok(os.path.isfile(os.path.join(store, uid, "usr/bin/tool-z")), "put back failing: the old system is kept as %s" % uid)
    nxt = os.path.join(bw.top, "@", "var/lib/nfua-restore")
    t.ok(engine.read_json(os.path.join(nxt, "last-result.json"))["changed"], "put back failing: the result is in the "
         "system that starts next and says changed")
    pm = engine.read_json(os.path.join(nxt, "points", uid, "point.json")) or {}
    t.ok(pm.get("type") == "Undo" and pm.get("pinned"), "put back failing: the undo point is listed (pinned) there", pm)
    t.ok(os.path.isdir(os.path.join(bw.top, "@")), "put back failing: a system is still set to start")


def test_btrfs_home_inside():
    """H-07: /home inside @ (no own mount, no own subvolume): btrfs points and restores are refused."""
    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs-home"))
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    t.ok(engine.home_apart(c)[0], "home: @home mounted at /home is apart")
    m1 = e.create("with @home", "Manual", log=quiet)
    bw.tick()
    put(bw.r("/etc/app.conf"), "setting=current\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()
    mi = os.path.join(bw.proc, "self/mountinfo")
    put(mi, "26 1 0:30 /@ / rw,relatime shared:1 - btrfs /dev/vda2 rw,subvol=/@\n")       # no /home mount
    c2 = bw.ctx(env=bw.env(**bw.env_extra))
    cls, why = engine.detect(c2)
    t.ok(cls.kind == "btrfs" and "/home" in why and "refused" in why, "home inside @: detect says why", why)
    e2 = engine.engine_for(c2)
    t.raises(engine.Failure, lambda: e2.create("no", "Manual", log=quiet), "home inside @: no new point")
    t.raises(engine.Failure, lambda: e2.check_point(m1["id"]), "home inside @: an older point is not restored")
    t.raises(engine.Failure, lambda: boot.schedule(c2, e2, m1["id"], 1000), "home inside @: no restore scheduled")
    try:
        e2.check_point(m1["id"])
    except engine.Failure as x:
        t.ok(x.kind == "Refused" and "@home" in x.message and "personal files" in x.message,
             "home inside @: a clear reason", x.message)
    res = boot.run(c2, engine.engine_for(c2), log=quiet)
    t.ok(not res["ok"] and not res["changed"] and "/home" in res["message"], "home inside @: the boot step refuses",
         res)
    t.eq(read(os.path.join(bw.top, "@", "etc/app.conf")), "setting=current\n", "home inside @: @ untouched")
    # /home as a nested subvolume (not mounted) is apart: snapshots leave it out, a restore moves it over
    c3 = bw.ctx(env=bw.env(**bw.env_extra), subvolume=lambda p: p == bw.r("/home"))
    t.ok(engine.home_apart(c3)[0], "home: a nested subvolume at /home is apart")
    t.ok(engine.engine_for(c3).create("nested home", "Manual", log=quiet)["id"], "home: a nested subvolume allows points")
    # /home a link to a folder on its own mount
    os.rename(bw.r("/home"), bw.r("/var/home"))
    os.symlink("var/home", bw.r("/home"))
    put(mi, "26 1 0:30 /@ / rw - btrfs /dev/vda2 rw,subvol=/@\n27 26 0:31 / /var/home rw - ext4 /dev/vdb1 rw\n")
    t.ok(engine.home_apart(bw.ctx())[0], "home: a link to a folder on its own mount is apart")
    put(mi, "26 1 0:30 /@ / rw - btrfs /dev/vda2 rw,subvol=/@\n")
    t.ok(not engine.home_apart(bw.ctx())[0], "home: a link to a plain folder inside @ is not")
    t.eq(bw.ctx().is_subvolume(bw.r("/etc")), False, "is_subvolume: a plain folder is not a subvolume")


def test_failure_after_change():
    """A Failure that says the system was changed is never reported as "nothing was changed"; the rsync
    engine's undo apply failing with a Failure is a changed system too."""
    fx = world("changed-failure")
    c = fx.ctx()
    e = engine.engine_for(c)
    m1 = e.create("Good state", "Manual", log=quiet)
    fx.tick()

    class Broken:
        kind = "rsync"
        index = e.index

        def restore(self, *a, **k):
            raise engine.Failure("Failed", "stand-in failure after a change", changed=True)
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    res = boot.run(c, Broken(), log=quiet)
    t.ok(res["changed"] and res["reboot"] and "nothing was changed" not in res["message"].lower(),
         "boot step: a Failure with changed=True is reported as changed", res)
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    fx.tick()
    c2 = fx.ctx(env=fx.env(STANDIN_RSYNC_FAIL="snapshots/%s/root" % m1["id"]))
    e2 = engine.engine_for(c2)
    real_apply, calls = e2.apply, []

    def apply(pid, progress=None):
        calls.append(pid)
        if len(calls) > 1:
            raise engine.Failure("Damaged", "stand-in: undo point damaged")
        return real_apply(pid, progress)
    e2.apply = apply
    res = boot.run(c2, e2, log=quiet)
    t.ok(not res["ok"] and res["changed"] and "--restore" in res["message"],
         "rsync: the undo point failing with a Failure is reported as changed", res)


def test_auto():
    v3 = ("VERSION 3\nAPT::Architecture=amd64\nDPkg::Tools::Options::x::Version=3\n\n"
          "tool-c - - none < 3.0 amd64 same /var/cache/apt/archives/tool-c_3.0_amd64.deb\n"
          "tool-a 1.0 amd64 same < 1.1 amd64 same /var/cache/apt/archives/tool-a_1.1_amd64.deb\n"
          "tool-b 2.0 amd64 same < - - none **REMOVE**\n"
          "tool-c - - none < 3.0 amd64 same **CONFIGURE**\n")
    acts = auto.parse_hook_input(v3)
    t.eq([(a[0], a[3]) for a in acts], [("tool-c", "install"), ("tool-a", "upgrade"), ("tool-b", "remove"),
                                        ("tool-c", "configure")], "apt hook input (protocol 3) parsed")
    v2 = "VERSION 2\nX=1\n\nnvidia-driver-595 595.1 < 595.2 /x.deb\n"
    acts2 = auto.parse_hook_input(v2)
    t.eq(auto.label(acts2, {}), ("Driver", "Before updating nvidia-driver-595"), "NVIDIA change = Driver point")
    t.eq(auto.label(acts, {})[0], "Install", "mixed changes = Install point")
    t.ok(auto.label(acts, {})[1].startswith("Before installing tool-c; updating tool-a; removing tool-b"),
         "description names the packages", auto.label(acts, {}))
    t.eq(auto.label(acts, {"NFUA_RESTORE_TYPE": "Update", "NFUA_RESTORE_DESCRIPTION": "App Installer: updates"}),
         ("Update", "App Installer: updates"), "the caller's labels win")
    fx = world("auto")
    c = fx.ctx()
    fx.set_config(enabled=False)
    said = []
    meta, why = auto.apt_hook(c, v3, log=said.append)
    t.ok(meta is None and "off" in why, "protection off: no automatic point")
    t.eq(said, [], "protection off: the apt hook prints nothing")
    fx.set_config(enabled=True)
    meta, why = auto.apt_hook(c, v3, log=quiet)
    t.ok(meta and meta["type"] == "Install", "apt hook made a point", why)
    fx.tick(600)
    meta2, why2 = auto.apt_hook(c, v3, log=quiet)
    t.ok(meta2 is None and "minutes ago" in why2, "rate limit: no second point within 30 minutes", why2)
    fx.tick(1900)
    meta3, _ = auto.apt_hook(c, v3, log=quiet)
    t.ok(meta3 is not None, "after the rate limit a new point is made")
    fx.tick(4000)
    t.ok(auto.apt_hook(fx.ctx(env=fx.env(NFUA_RESTORE_SKIP="1")), v3, log=quiet)[0] is None,
         "NFUA_RESTORE_SKIP=1: the caller made its own point")
    t.ok(auto.apt_hook(c, "VERSION 3\nX=1\n\ntool-c - - none < 3.0 amd64 same **CONFIGURE**\n", log=quiet)[0] is None,
         "configure-only runs make no point")
    with engine.Lock(c):
        meta4, why4 = auto.make(c, "Driver", "Before a driver change", log=quiet)
    t.ok(meta4 is None and "Busy" in why4, "a running job: the automatic point is skipped, not waited for", why4)
    # scheduled
    fx.set_config(schedule="weekly")
    fx.tick(3600)
    t.ok(auto.scheduled(c, log=quiet)[0] is None, "scheduled: newest point is recent enough")
    fx.tick(8 * 86400)
    t.ok(auto.scheduled(c, log=quiet)[0]["type"] == "Scheduled", "scheduled: a week later a point is made")
    me = os.getuid()
    put(fx.r("/run/user/%d/nfua/gamemode/state.json" % me), json.dumps({"on": True}))
    seat = fx.ctx(env=fx.env(STANDIN_SEAT_UID=str(me)))
    fx.tick(8 * 86400)
    t.ok("Game Mode" in (auto.scheduled(seat, log=quiet)[1] or ""), "scheduled: skipped while Game Mode is on")
    t.ok(["show-seat", "seat0", "--property=ActiveSession", "--value"] in
         [x["args"] for x in fx.calls() if x["cmd"] == "loginctl"], "the active seat's user is asked through loginctl")


def test_gamemode_reads():
    """H-13: the root timer reads /run/user/<uid>/nfua/gamemode/state.json of the active seat's user only,
    never through a symlink, never blocking on a FIFO, never more than 4096 bytes."""
    import threading
    fx = world("gamemode")
    me = os.getuid()
    seat = fx.ctx(env=fx.env(STANDIN_SEAT_UID=str(me)))
    nobody = fx.ctx(env=fx.env(STANDIN_SEAT_UID=""))
    run = fx.r("/run/user/%d" % me)
    state = os.path.join(run, "nfua/gamemode/state.json")

    def again(on=True, extra=""):
        if os.path.lexists(state) and not os.path.isdir(state):
            os.unlink(state)
        put(state, json.dumps({"on": on}) + extra)

    def within(ctx, seconds=5):
        box = {}
        th = threading.Thread(target=lambda: box.setdefault("r", auto.gamemode_on(ctx)), daemon=True)
        th.start()
        th.join(seconds)
        return box.get("r", "hung")

    again()
    t.eq(within(seat), True, "Game Mode on for the active seat's user")
    t.eq(within(nobody), False, "no active seat: nothing is held back")
    again(on=False)
    t.eq(within(seat), False, "Game Mode off")
    other = fx.r("/run/user/%d/nfua/gamemode/state.json" % (me + 1))
    put(other, json.dumps({"on": True}))
    t.eq(within(seat), False, "another user's Game Mode does not hold back the scheduled point")
    t.eq(within(fx.ctx(env=fx.env(STANDIN_SEAT_UID=str(me + 1)))), False,
         "a folder not owned by the uid it is named after is not trusted")
    os.unlink(other)                                  # the checks below each stand on their own
    again(extra=" " * 5000)
    t.eq(within(seat), False, "a state over 4096 bytes is not read")
    os.unlink(state)
    os.mkfifo(state)
    t.eq(within(seat), False, "a FIFO does not hang the root timer")
    os.unlink(state)
    big = put(os.path.join(fx.folder, "elsewhere/big.json"), json.dumps({"on": True}) + " " * (1 << 20))
    os.symlink(big, state)                            # (a stand-in for /dev/zero: bounded even if followed)
    t.eq(within(seat), False, "a symlink to a 1 MB file is not followed")
    os.unlink(state)
    real = put(os.path.join(fx.folder, "elsewhere/state.json"), json.dumps({"on": True}))
    os.symlink(real, state)
    t.eq(within(seat), False, "a symlinked state file is not followed")
    os.unlink(state)
    gm = os.path.dirname(state)
    os.rmdir(gm)
    os.symlink(os.path.dirname(real), gm)
    t.eq(within(seat), False, "a symlinked folder on the way is not followed")
    os.unlink(gm)
    os.makedirs(gm)
    os.mkdir(state)
    t.eq(within(seat), False, "a folder named state.json is not read")
    os.rmdir(state)
    put(state, "[1, 2]")
    t.eq(within(seat), False, "JSON that is not an object: off")
    again()
    t.eq(within(seat), True, "a plain state file again: on")


def test_console():
    from nfua_restore import console
    fx = world("console")
    c = fx.ctx()
    e = engine.engine_for(c)
    a = e.create("Console point A", "Manual", log=quiet)
    fx.tick()
    b = e.create("Console point B", "Driver", log=quiet)
    out = []
    feed = iter(["9", "x", "2", "no", "2", "yes"])
    r = console.run(c, inp=lambda prompt="": next(feed), out=out.append)
    text = "\n".join(out)
    t.eq(r, "scheduled", "console: a typed yes schedules the restore")
    t.ok("Console point B" in text and "Console point A" in text and "Not a choice: 9" in text,
         "console lists the points newest first and refuses other input")
    t.eq((boot.pending(c) or {}).get("id"), a["id"], "console: number 2 = the older point (newest first)")
    t.ok(["reboot"] in [x["args"] for x in fx.calls() if x["cmd"] == "systemctl"], "console restarts to restore")
    t.ok("personal files are not changed" in text, "console says personal files stay")
    out[:] = []
    feed = iter(["c", "d"])
    r = console.run(c, inp=lambda prompt="": next(feed), out=out.append)
    t.ok(r == "desktop" and boot.pending(c) is None, "console: c cancels the scheduled restore, d starts the desktop")
    t.ok(["--no-block", "isolate", "graphical.target"] in [x["args"] for x in fx.calls() if x["cmd"] == "systemctl"],
         "the desktop is started with isolate graphical.target")

    def eof(prompt=""):
        raise EOFError
    t.eq(console.run(c, inp=eof, out=quiet), "eof", "console without a keyboard: starts the desktop")
    t.eq(fx.decoys_changed(), [], "the console changed nothing else")


def test_btrfs_store_permissions():
    """W2D: BtrfsEngine.create() forces 0700 on snapshots/ even when it pre-existed with 0755."""
    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs-perms"), layout="nfua")
    snap_sub = os.path.join(bw.top, "@restore")
    os.chmod(snap_sub, 0o755)
    t.eq(os.stat(snap_sub).st_mode & 0o777, 0o755, "btrfs perms setup: @restore starts 0755")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    e.create("perms check", "Manual", log=quiet)
    t.eq(os.stat(snap_sub).st_mode & 0o777, 0o700, "btrfs create forces 0700 on pre-existing @restore")

    bw2 = fixture.btrfs_world(os.path.join(BASE, "btrfs-perms-legacy"), layout="legacy")
    leg_store = os.path.join(bw2.top, "@nfua-restore")
    os.makedirs(leg_store, mode=0o755, exist_ok=True)
    os.chmod(leg_store, 0o755)
    c2 = bw2.ctx(env=bw2.env(**bw2.env_extra))
    engine.engine_for(c2).create("legacy perms", "Manual", log=quiet)
    t.eq(os.stat(leg_store).st_mode & 0o777, 0o700, "btrfs create forces 0700 on pre-existing @nfua-restore")


def test_apt_hook_guard():
    """W2D: 80nfua-restore exits 0 when the hook executable is missing; packaged_text rewrites both paths."""
    import install as inst
    import re as _re
    import subprocess
    raw = open(os.path.join(fixture.REPO, "system", "80nfua-restore"), encoding="utf-8").read()
    pkg = inst.packaged_text("system/80nfua-restore")
    t.ok(inst.LIBEXEC not in pkg and pkg.count(inst.PKG_LIBEXEC + "/nfua-restore-apt-hook") == 3,
         "packaged_text rewrites all 3 occurrences of LIBEXEC in 80nfua-restore", pkg)
    for label, text in (("local", raw), ("packaged", pkg)):
        m = _re.search(r'DPkg::Pre-Install-Pkgs\s*\{\s*"([^"]+)"', text)
        t.ok(m is not None, "80nfua-restore (%s) has Pre-Install-Pkgs command" % label)
        first_tok = m.group(1).split()[0]
        t.ok(("DPkg::Tools::Options::%s::Version" % first_tok) in text,
             "80nfua-restore (%s) first token matches DPkg::Tools::Options key for Version 3" % label,
             (first_tok, text))
        cmd = m.group(1).replace("/usr/local/libexec/nfua-restore", os.path.join(BASE, "missing-libexec"))
        cmd = cmd.replace("/usr/libexec/nfua/nfua-restore", os.path.join(BASE, "missing-libexec"))
        r = subprocess.run(["sh", "-c", cmd], input="VERSION 3\n", text=True, capture_output=True)
        t.eq(r.returncode, 0, "80nfua-restore (%s) exits 0 when hook is absent (never bricks apt with 127)" % label,
             r.stderr)
        cmd_fail = m.group(1).replace("/usr/local/libexec/nfua-restore/nfua-restore-apt-hook", "/bin/false")
        cmd_fail = cmd_fail.replace("/usr/libexec/nfua/nfua-restore/nfua-restore-apt-hook", "/bin/false")
        r_fail = subprocess.run(["sh", "-c", cmd_fail], input="VERSION 3\n", text=True, capture_output=True)
        t.eq(r_fail.returncode, 1, "80nfua-restore (%s) preserves non-zero failure when executable exists" % label)


def test_console_auth():
    """W2D: GRUB restore console PAM authentication and unlocked-admin detection."""
    from nfua_restore import console
    fx = world("console-auth")
    c = fx.ctx()
    e = engine.engine_for(c)
    a = e.create("Auth point A", "Manual", log=quiet)

    # 1. unlocked_admins parsing & filtering
    put(fx.r("/etc/group"), "root:x:0:\nsudo:x:27:alice,svc,locked,nologin_u\nwheel:x:10:dave\n")
    put(fx.r("/etc/passwd"),
        "root:x:0:0:root:/root:/bin/bash\n"
        "alice:x:1000:1000::/home/alice:/bin/bash\n"
        "bob:x:1001:1001::/home/bob:/bin/bash\n"
        "svc:x:150:150::/var/lib/svc:/bin/bash\n"
        "nologin_u:x:1002:1002::/home/nl:/usr/sbin/nologin\n"
        "false_u:x:1003:1003::/home/fl:/bin/false\n"
        "locked:x:1004:1004::/home/lk:/bin/bash\n"
        "dave:x:1005:1005::/home/dave:/bin/sh\n")
    put(fx.r("/etc/shadow"),
        "root:!:19000:0:99999:7:::\n"
        "alice:$y$hash_a:19000:0:99999:7:::\n"
        "bob:$y$hash_b:19000:0:99999:7:::\n"
        "svc:$y$hash_s:19000:0:99999:7:::\n"
        "nologin_u:$y$hash_n:19000:0:99999:7:::\n"
        "false_u:$y$hash_f:19000:0:99999:7:::\n"
        "locked:!!:19000:0:99999:7:::\n"
        "dave:*LK*:19000:0:99999:7:::\n")
    t.eq(console.unlocked_admins(c), ["alice"], "only active unlocked sudo/wheel/root accounts require auth")

    # 2. Failed auth (wrong password / empty password / non-admin) blocks rollback and cancel
    out = []
    inp_feed = iter(["", "alice", "bob", "1", "c", "d"])
    pw_feed = iter(["wrong", "", "secret"])
    calls = []
    r = console.run(c, inp=lambda p="": next(inp_feed), pw_inp=lambda p="": next(pw_feed),
                    auth_fn=lambda u, pw: (calls.append((u, pw)), u == "alice" and pw == "right")[1],
                    out=out.append)
    t.eq(r, "desktop", "after 3 failed auth attempts only safe exit actions work")
    t.ok(boot.pending(c) is None, "failed auth never schedules a restore")
    t.ok("Too many failed attempts" in "\n".join(out) and "Not a choice: 1" in "\n".join(out)
         and "Not a choice: c" in "\n".join(out), "failed auth blocks point selection and cancel", "\n".join(out))
    t.eq(calls, [("alice", "wrong")], "empty password and non-admin user never pass auth")

    # 3. Valid auth on attempt 2 (Enter picks single default admin) allows rollback
    out[:] = []
    inp_feed = iter(["", "", "1", "yes"])
    pw_feed = iter(["wrong", "right"])
    r = console.run(c, inp=lambda p="": next(inp_feed), pw_inp=lambda p="": next(pw_feed),
                    auth_fn=lambda u, pw: u == "alice" and pw == "right", out=out.append)
    t.eq(r, "scheduled", "valid auth after 1 wrong attempt allows scheduling restore")
    t.eq((boot.pending(c) or {}).get("id"), a["id"], "scheduled point matches selection")
    with engine.Lock(c):
        boot.cancel(c, e)

    # 4. Multiple unlocked admins: no default username, must specify valid admin
    put(fx.r("/etc/shadow"),
        "root:$6$hash_r:19000:0:99999:7:::\n"
        "alice:$y$hash_a:19000:0:99999:7:::\n")
    t.eq(console.unlocked_admins(c), ["alice", "root"], "unlocked root + sudo user both listed")
    prompts = []
    inp_feed = iter(["root", "1", "yes"])
    pw_feed = iter(["rootpw"])
    r = console.run(c, inp=lambda p="": (prompts.append(p), next(inp_feed))[1],
                    pw_inp=lambda p="": next(pw_feed),
                    auth_fn=lambda u, pw: u == "root" and pw == "rootpw", out=quiet)
    t.eq(r, "scheduled", "root auth works with multiple unlocked admins")
    t.ok(prompts[0] == "Username: ", "multiple admins prompt without a default", prompts[0])
    with engine.Lock(c):
        boot.cancel(c, e)

    # 5. Unreadable /etc/shadow fails closed (does not bypass auth)
    if os.geteuid() != 0:
        os.chmod(fx.r("/etc/shadow"), 0o000)
        try:
            t.ok(len(console.unlocked_admins(c)) >= 1, "unreadable /etc/shadow fails closed with candidates")
        finally:
            os.chmod(fx.r("/etc/shadow"), 0o600)

    # 6. Zero unlocked admins allows unauthenticated console rollback
    put(fx.r("/etc/shadow"), "root:*:19000::::::\nalice:!:19000::::::\n")
    t.eq(console.unlocked_admins(c), [], "all admins locked -> 0 unlocked admins")
    inp_feed = iter(["1", "yes"])
    r = console.run(c, inp=lambda p="": next(inp_feed), out=quiet)
    t.eq(r, "scheduled", "0 unlocked admins allows unauthenticated console rollback")

    # 7. pam_authenticate fails closed on missing PAM library, empty pw, unknown user
    t.eq(console.pam_authenticate("alice", "pw", pam_lib="/nonexistent/libpam.so.0"), False,
         "pam_authenticate fails closed when libpam fails to load")
    t.eq(console.pam_authenticate("alice", ""), False, "pam_authenticate rejects empty password")
    t.eq(console.pam_authenticate("", "pw"), False, "pam_authenticate rejects empty username")
    t.eq(console.pam_authenticate("nonexistent_nfua_test_user", "wrong"), False,
         "pam_authenticate returns False cleanly for nonexistent user via libpam.so.0")


def test_grub_entry():
    import subprocess
    fx = world("grub")
    lib = os.path.join(BASE, "grub-lib")
    put(os.path.join(lib, "grub-mkconfig_lib"),
        'make_system_path_relative_to_its_root() { echo "/@$1" | sed "s#//#/#; s#/@/\\$#/@#"; }\n'
        'prepare_grub_to_access_device() { echo "insmod btrfs"; echo "search --no-floppy --fs-uuid --set=root 1111"; }\n')
    stub = os.path.join(BASE, "grub-probe-stub")
    put(stub, "#!/bin/sh\necho /dev/vda2\n")
    os.chmod(stub, 0o755)
    put(fx.r("/boot/vmlinuz"), "k")
    put(fx.r("/boot/initrd.img"), "i")
    script = os.path.join(fixture.REPO, "system", "45_nfua-restore")
    env = {"PATH": "/usr/bin:/bin", "pkgdatadir": lib, "grub_probe": stub, "GRUB_DEVICE_UUID": "1111",
           "GRUB_FS": "btrfs", "NFUA_RESTORE_GRUB_ROOT": fx.root}
    r = subprocess.run(["sh", script], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and r.stdout == "", "GRUB entry: nothing while the helper is not installed", r.stdout)
    helper = fx.r("/usr/local/libexec/nfua-restore/nfua-restore-helper")
    os.chmod(helper, 0o755)
    r = subprocess.run(["sh", script], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and "menuentry 'NFUA OS: restore points'" in r.stdout, "GRUB entry written", r.stdout + r.stderr)
    t.ok("linux\t/@/boot/vmlinuz root=UUID=1111 ro rootflags=subvol=@ systemd.unit=nfua-restore-console.target"
         in r.stdout, "GRUB entry: kernel, root, btrfs subvolume, console target", r.stdout)
    t.ok("initrd\t/@/boot/initrd.img" in r.stdout and "search --no-floppy" in r.stdout, "GRUB entry: initrd + device")
    env4 = dict(env, GRUB_CMDLINE_LINUX="cryptdevice=x resume=y", GRUB_CMDLINE_LINUX_DEFAULT="quiet splash")
    r = subprocess.run(["sh", script], env=env4, capture_output=True, text=True, timeout=30)
    t.ok("rootflags=subvol=@ cryptdevice=x resume=y systemd.unit=" in r.stdout and "quiet" not in r.stdout,
         "GRUB entry: GRUB_CMDLINE_LINUX carried, not quiet splash", r.stdout)
    env2 = dict(env, GRUB_FS="ext4")
    r = subprocess.run(["sh", script], env=env2, capture_output=True, text=True, timeout=30)
    t.ok("rootflags" not in r.stdout and "root=UUID=1111 ro systemd.unit" in r.stdout, "ext4: no rootflags", r.stdout)
    env3 = dict(env, pkgdatadir=os.path.join(BASE, "no-such-lib"))
    r = subprocess.run(["sh", script], env=env3, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and r.stdout == "", "a missing GRUB library: no entry, update-grub never fails")
    os.unlink(fx.r("/boot/initrd.img"))
    r = subprocess.run(["sh", script], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and r.stdout == "", "no initrd: no entry")


def test_config():
    t.raises(names.Invalid, lambda: config.check({"keep_count": 0}), "keep_count 0 refused")
    t.raises(names.Invalid, lambda: config.check({"schedule": "hourly"}), "unknown schedule refused")
    t.raises(names.Invalid, lambda: config.check({"extra_excludes": ["/usr"]}), "/usr cannot be left out")
    t.raises(names.Invalid, lambda: config.check({"extra_excludes": ["/opt/*"]}), "patterns refused")
    t.raises(names.Invalid, lambda: config.check({"nope": 1}), "unknown key refused")
    t.eq(config.check({"extra_excludes": ["/opt/games/"]}), {"extra_excludes": ["/opt/games"]}, "folder cleaned")
    t.eq(config.load("/nonexistent-root")["enabled"], False, "protection is off by default")
    t.raises(names.Invalid, lambda: names.check_create({"token": "a", "description": "  ", "type": "Manual"}),
             "an empty description is refused")
    t.raises(names.Invalid, lambda: names.check_create({"token": "a", "description": "x", "type": "Undo"}),
             "Undo points are never made on request")
    t.eq(names.check_create({"token": "a", "description": "a\nb\tc" + "x" * 300})["description"][:5], "a b c",
         "descriptions become one clean line")
    t.raises(names.Invalid, lambda: names.check_restore({"token": "a", "id": "../../etc"}), "ids are checked")
    # X-3: trailing newline must not bypass regex validators
    t.raises(names.Invalid, lambda: names.check_id("20261201-050000\n"), "X-3: check_id rejects trailing newline")
    t.eq(names.ID_RE.match("20261201-050000\n"), None, "X-3: ID_RE rejects trailing newline")
    t.raises(names.Invalid, lambda: names.check_token({"token": "abc123\n"}), "X-3: check_token rejects trailing newline")
    t.eq(names.TOKEN_RE.match("abc123\n"), None, "X-3: TOKEN_RE rejects trailing newline")
    t.eq(packages.KERNEL_RE.match("vmlinuz-6.8.0-50-generic\n"), None, "X-3: KERNEL_RE rejects trailing newline")
    t.eq(excludes.swap_files("Filename Type\n/swap\\040file file 1 0 -1\n/dev/zram0 partition 1 0 1\n"),
         ["/swap file"], "swap files from /proc/swaps")
    t.ok("--exclude=/var/lib/nfua-restore/*" in excludes.args(excludes.create_rules()), "the store is left out")


def test_btrfs_nested_security():
    """F-1: nested subvolume validation, allow-list, root-owned non-writable chain, symlink escape, and
    leaving unsafe subvolumes in the Undo point with result warnings."""
    import stat as _stat
    import subprocess as _sp

    # 1. Path validation (.., leading /, control chars)
    for bad in ("", "/", "/var/lib/docker", "../etc/evil", "var/../etc", "./var", "var//lib", "var/lib/",
                "var/lib/\nfoo", "var/lib/\x07foo", "var/lib/\x7ffoo", "var/lib/\x00foo"):
        t.eq(engine.valid_nested_rel(bad), False, "F-1: valid_nested_rel rejects %r" % (bad,))
    for good in ("var/lib/docker", "var/lib/containers", "var/lib/machines", "var/lib/portables",
                 "opt/custom/sub", "topsub"):
        t.eq(engine.valid_nested_rel(good), True, "F-1: valid_nested_rel accepts %r" % (good,))

    # nested() filters out unsafe paths from btrfs output
    bw_n = fixture.btrfs_world(os.path.join(BASE, "btrfs-nested-parse"), layout="nfua")
    c_n = bw_n.ctx(env=bw_n.env(**bw_n.env_extra))
    e_n = engine.engine_for(c_n)
    real_run = c_n.run

    def fake_list(argv, **kw):
        if argv[:3] == ["btrfs", "subvolume", "list"]:
            return _sp.CompletedProcess(
                argv, 0,
                stdout=(
                    "ID 301 gen 10 top level 256 path @/var/lib/docker\n"
                    "ID 302 gen 10 top level 256 path ../etc/evil\n"
                    "ID 303 gen 10 top level 256 path /abs/sub\n"
                    "ID 304 gen 10 top level 256 path var/tmp/bad\x07name\n"
                ),
                stderr="",
            )
        return real_run(argv, **kw)
    c_n.run = fake_list
    t.eq(e_n.nested(bw_n.r("/")), ["var/lib/docker"], "F-1: nested() rejects .., leading /, and control chars")

    # 2. End-to-end F-1 exploit prevention: symlink planted in point + user-created nested subvol in /var/tmp
    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs-f1"), layout="nfua")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    os.makedirs(bw.r("/etc/systemd/system"), exist_ok=True)
    os.makedirs(bw.r("/var/tmp/a"), exist_ok=True)
    os.symlink("../../../etc/systemd/system", bw.r("/var/tmp/a/d"))
    m1 = e.create("point with planted link", "Manual", log=quiet)
    bw.tick()
    # Replace symlink in live @ with a real directory holding an attacker-created nested subvolume
    os.unlink(bw.r("/var/tmp/a/d"))
    os.makedirs(bw.r("/var/tmp/a/d/cron.service.d"), exist_ok=True)
    put(bw.r("/var/tmp/a/d/cron.service.d/.standin-subvol"), "")
    put(bw.r("/var/tmp/a/d/cron.service.d/x.conf"), "[Service]\nExecStartPre=/tmp/pwn\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()
    res = boot.run(c, engine.engine_for(c), log=quiet)
    new_root = os.path.join(bw.top, "@")
    undo = os.path.join(bw.top, "@restore", res["undo_id"])
    t.ok(res["ok"] and res["changed"], "F-1: restore completes without moving unsafe nested subvol", res)
    t.ok(not os.path.exists(os.path.join(new_root, "etc/systemd/system/cron.service.d")),
         "F-1: attacker drop-in did NOT land in restored /etc/systemd/system")
    t.ok(not os.path.exists(os.path.join(new_root, "var/tmp/a/d/cron.service.d")),
         "F-1: user nested subvol was NOT moved into restored @")
    t.ok(os.path.isfile(os.path.join(undo, "var/tmp/a/d/cron.service.d/x.conf")),
         "F-1: user nested subvol stayed in the Undo point")
    t.eq(res.get("nested_moved"), ["var/lib/docker"], "F-1: allow-listed var/lib/docker still moved")
    t.eq([s["path"] for s in res.get("nested_skipped", [])], ["var/tmp/a/d/cron.service.d"],
         "F-1: skipped subvol recorded in result", res.get("nested_skipped"))
    t.ok(any("var/tmp/a/d/cron.service.d" in w and res["undo_id"] in w for w in res.get("warnings", [])),
         "F-1: warning names skipped subvol and undo point", res.get("warnings"))

    # 3. Allow-listed subvolumes, root-owned non-writable chain, writable parent, symlink destination, empty dirname
    bw2 = fixture.btrfs_world(os.path.join(BASE, "btrfs-f1-policy"), layout="nfua")
    c2 = bw2.ctx(env=bw2.env(**bw2.env_extra))
    e2 = engine.engine_for(c2)
    old_dir = os.path.join(bw2.top, "old")
    new_dir = os.path.join(bw2.top, "new")
    os.makedirs(old_dir, mode=0o755)
    os.makedirs(new_dir, mode=0o755)
    # Allow-listed (owned by current non-root user)
    for rel in ("var/lib/docker", "var/lib/containers", "var/lib/machines", "var/lib/portables"):
        put(os.path.join(old_dir, rel, "data.txt"), rel)
    # Root-owned non-writable chain (via os.lstat simulation) + top-level empty dirname + writable parent + symlink dest
    put(os.path.join(old_dir, "opt/custom/sub/ok.txt"), "root-ok")
    put(os.path.join(old_dir, "topsub/top.txt"), "top-ok")
    put(os.path.join(old_dir, "opt/writable/sub/bad.txt"), "writable-parent")
    put(os.path.join(old_dir, "opt/destlink/sub/bad2.txt"), "dest-symlink")
    os.makedirs(os.path.join(old_dir, "opt/srclink_real"), mode=0o755)
    os.symlink("srclink_real", os.path.join(old_dir, "opt/srclink"))
    os.makedirs(os.path.join(new_dir, "opt/real_target"), mode=0o755)
    os.symlink("real_target", os.path.join(new_dir, "opt/destlink"))

    writable_path = os.path.normpath(os.path.join(old_dir, "opt/writable"))
    real_lstat = os.lstat

    def fake_lstat(path, *a, **kw):
        st = real_lstat(path, *a, **kw)
        np = os.path.normpath(str(path))
        if np.startswith(bw2.top) and not _stat.S_ISLNK(st.st_mode):
            mode = _stat.S_IFMT(st.st_mode) | (0o775 if np == writable_path else 0o755)
            return os.stat_result((mode, st.st_ino, st.st_dev, st.st_nlink, 0, 0,
                                   st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
        return st

    os.lstat = fake_lstat
    try:
        moved, skipped, msgs = [], [], []
        e2.move_nested(
            old_dir,
            new_dir,
            [
                "var/lib/docker", "var/lib/containers", "var/lib/machines", "var/lib/portables",
                "opt/custom/sub", "topsub", "opt/writable/sub", "opt/destlink/sub",
                "opt/srclink/sub", "../etc/escape", "/abs/escape", "bad\x07ctrl",
            ],
            log=msgs.append,
            moved=moved,
            skipped=skipped,
        )
    finally:
        os.lstat = real_lstat

    t.eq(moved, ["var/lib/docker", "var/lib/containers", "var/lib/machines", "var/lib/portables",
                 "opt/custom/sub", "topsub"],
         "F-1: allow-listed, root-owned non-writable chain, and empty-dirname subvol moved", moved)
    t.ok(os.path.isfile(os.path.join(new_dir, "opt/custom/sub/ok.txt")), "F-1: root-owned non-writable moved")
    t.ok(os.path.isfile(os.path.join(new_dir, "topsub/top.txt")), "F-1: empty-dirname top-level subvol moved")
    t.ok(os.path.isfile(os.path.join(old_dir, "opt/writable/sub/bad.txt")),
         "F-1: group-writable parent stays in old/undo")
    t.ok(os.path.isfile(os.path.join(old_dir, "opt/destlink/sub/bad2.txt"))
         and not os.path.exists(os.path.join(new_dir, "opt/real_target/sub")),
         "F-1: symlink parent in destination rejected and not moved")
    skip_paths = [s["path"] for s in skipped]
    for expected in ("opt/writable/sub", "opt/destlink/sub", "opt/srclink/sub", "../etc/escape", "/abs/escape"):
        t.ok(expected in skip_paths, "F-1: %s recorded in skipped" % expected, skip_paths)
    t.ok(any("bad?ctrl" in p for p in skip_paths), "F-1: control char rel sanitized in skipped", skip_paths)


def test_index_log_cap():
    """X-2: Index.log caps and rotates changes.log and strips control characters."""
    fx = world("logcap")
    idx = engine.Index(fx.ctx())
    os.makedirs(idx.dir, exist_ok=True)
    log_path = os.path.join(idx.dir, "changes.log")
    with open(log_path, "wb") as f:
        f.write(b"x" * engine.LOG_MAX_BYTES)
    idx.log("line1\nforged line\r\x07end")
    t.ok(os.path.isfile(log_path + ".1"), "X-2: oversized changes.log rotates to changes.log.1")
    content = read(log_path)
    t.ok(content and "line1 forged line  end" in content and content.count("\n") == 1,
         "X-2: control chars stripped and new log file starts small", content)


def test_separate_boot_protection():
    """Upgrade P0-1: separate /boot archive+restore (excluding /boot/efi & kept grub files) and hard
    vmlinuz vs modules.dep verification before committing."""
    # 1. RsyncEngine with separate /boot
    fx = world("sep-boot-rsync")
    put(os.path.join(fx.proc, "self/mountinfo"),
        "26 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme9n1p2 rw\n"
        "28 26 259:3 / /boot rw,relatime shared:2 - ext4 /dev/nvme9n1p3 rw\n"
        "27 26 259:1 / /boot/efi rw,relatime shared:3 - vfat /dev/nvme9n1p1 rw\n")
    put(fx.r("/usr/lib/modules/6.8.0-50-generic/modules.dep"), "kernel/fs/ext4/ext4.ko:\n")
    c = fx.ctx()
    e = engine.engine_for(c)
    t.ok(engine.has_separate_boot(c), "P0-1: separate /boot detected from mountinfo")
    m1 = e.create("With sep boot", "Manual", log=quiet)
    ba = e.boot_archive(m1["id"])
    t.ok(m1.get("boot_archived") and os.path.isfile(os.path.join(ba, "vmlinuz-6.8.0-50-generic")),
         "P0-1: separate /boot archived on create", m1)
    t.ok(not os.path.exists(os.path.join(ba, "efi/EFI/ubuntu/grubx64.efi")),
         "P0-1: /boot/efi excluded from boot archive")

    # Simulate kernel upgrade on /boot + /usr/lib/modules removing old kernel
    fx.tick()
    os.unlink(fx.r("/boot/vmlinuz-6.8.0-50-generic"))
    os.unlink(fx.r("/usr/lib/modules/6.8.0-50-generic/modules.dep"))
    put(fx.r("/boot/vmlinuz-6.8.0-60-generic"), "kernel 60")
    put(fx.r("/usr/lib/modules/6.8.0-60-generic/modules.dep"), "kernel/fs/ext4/ext4.ko:\n")
    put(fx.r("/boot/grub/grubenv"), "next_entry=saved\n")
    put(fx.r("/boot/efi/EFI/ubuntu/grubx64.efi"), "efi v3")
    fx.decoys["/boot/efi/EFI/ubuntu/grubx64.efi"] = "efi v3"

    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    fx.tick()
    res = boot.run(c, e, log=quiet)
    t.ok(res["ok"] and res["changed"], "P0-1: rsync restore with archived separate /boot succeeded", res)
    t.ok(os.path.isfile(fx.r("/boot/vmlinuz-6.8.0-50-generic"))
         and not os.path.exists(fx.r("/boot/vmlinuz-6.8.0-60-generic")),
         "P0-1: separate /boot kernel rolled back to match restored modules")
    t.eq(read(fx.r("/boot/grub/grubenv")), "next_entry=saved\n", "P0-1: kept grubenv preserved on separate /boot")
    t.eq(fx.decoys_changed(), [], "P0-1: /boot/efi untouched during separate /boot restore")
    t.ok(any(x["cmd"] == "update-grub" for x in fx.calls()), "P0-1: update-grub invoked after /boot restore")

    # Legacy point without boot archive + kernel/module mismatch must be refused BEFORE touching /
    fx.tick()
    os.unlink(fx.r("/boot/vmlinuz-6.8.0-50-generic"))
    os.unlink(fx.r("/usr/lib/modules/6.8.0-50-generic/modules.dep"))
    put(fx.r("/boot/vmlinuz-6.8.0-60-generic"), "kernel 60")
    put(fx.r("/usr/lib/modules/6.8.0-60-generic/modules.dep"), "kernel/fs/ext4/ext4.ko:\n")
    shutil.rmtree(ba)
    t.raises(engine.Failure, lambda: e.check_point(m1["id"]),
             "P0-1: check_point refuses kernel/modules.dep mismatch when boot archive absent")
    engine.write_json(boot.state(c, "pending.json"), {"id": m1["id"], "requested": c.now(), "by_uid": 1000})
    put(fx.r("/etc/app.conf"), "setting=keep-untouched\n")
    res_bad = boot.run(c, e, log=quiet)
    t.ok(not res_bad["ok"] and not res_bad["changed"] and "modules.dep" in res_bad["message"],
         "P0-1: boot.run refuses mismatched separate /boot before touching /", res_bad)
    t.eq(read(fx.r("/etc/app.conf")), "setting=keep-untouched\n", "P0-1: root untouched after refusal")

    # Matching kernel on separate /boot without boot archive succeeds
    put(fx.r("/boot/vmlinuz-6.8.0-50-generic"), "kernel 50")
    t.ok(e.check_point(m1["id"])["id"] == m1["id"],
         "P0-1: matching vmlinuz on separate /boot passes hard check")

    # 2. BtrfsEngine with separate /boot
    bw = fixture.btrfs_world(os.path.join(BASE, "sep-boot-btrfs"), layout="nfua")
    put(os.path.join(bw.proc, "self/mountinfo"),
        "26 1 0:30 /@ / rw,relatime shared:1 - btrfs /dev/vda2 rw,subvol=/@\n"
        "27 26 0:30 /@home /home rw,relatime shared:2 - btrfs /dev/vda2 rw,subvol=/@home\n"
        "28 26 0:30 /@restore /var/lib/nfua-restore/snapshots rw - btrfs /dev/vda2 rw,subvol=/@restore\n"
        "29 26 0:30 /@log /var/log rw - btrfs /dev/vda2 rw,subvol=/@log\n"
        "30 26 259:3 / /boot rw - ext4 /dev/vda1 rw\n"
        "31 30 259:1 / /boot/efi rw - vfat /dev/vda4 rw\n")
    put(bw.r("/usr/lib/modules/6.8.0-50-generic/modules.dep"), "ext4.ko:\n")
    cb = bw.ctx(env=bw.env(**bw.env_extra))
    eb = engine.engine_for(cb)
    mb = eb.create("Btrfs sep boot", "Manual", log=quiet)
    bba = eb.boot_archive(mb["id"])
    t.ok(mb.get("boot_archived") and os.path.isfile(os.path.join(bba, "vmlinuz-6.8.0-50-generic"))
         and not os.path.exists(os.path.join(bba, "efi/EFI/ubuntu/grubx64.efi")),
         "P0-1: btrfs create archives separate /boot excluding /boot/efi")
    bw.tick()
    os.unlink(bw.r("/boot/vmlinuz-6.8.0-50-generic"))
    os.unlink(bw.r("/usr/lib/modules/6.8.0-50-generic/modules.dep"))
    put(bw.r("/boot/vmlinuz-6.8.0-60-generic"), "kernel 60")
    put(bw.r("/usr/lib/modules/6.8.0-60-generic/modules.dep"), "ext4.ko:\n")
    with engine.Lock(cb):
        boot.schedule(cb, eb, mb["id"], 1000)
    bw.tick()
    resb = boot.run(cb, engine.engine_for(cb), log=quiet)
    t.ok(resb["ok"] and os.path.isfile(bw.r("/boot/vmlinuz-6.8.0-50-generic"))
         and not os.path.exists(bw.r("/boot/vmlinuz-6.8.0-60-generic")),
         "P0-1: btrfs restore rolls back separate /boot and runs update-grub", resb)
    t.ok(any(x["cmd"] == "update-grub" for x in bw.calls()), "P0-1: btrfs restore invoked update-grub")

    # Btrfs legacy point without boot archive refuses on mismatch before swapping @
    shutil.rmtree(eb.boot_archive(mb["id"]))
    os.unlink(bw.r("/boot/vmlinuz-6.8.0-50-generic"))
    put(bw.r("/boot/vmlinuz-6.8.0-60-generic"), "kernel 60")
    t.raises(engine.Failure, lambda: eb.check_point(mb["id"]),
             "P0-1: btrfs check_point refuses mismatched separate /boot")
    eb.delete(mb["id"])


def test_fstab_crypttab_uuid_validation():
    """Upgrade P0-2: validate non-nofail UUID=/PARTUUID= in fstab & crypttab against blkid; preserve active
    host UUIDs when stale in snapshot, and refuse unresolvable stale entries before committing."""
    # 1. RsyncEngine: stale snapshot swap/EFI/crypttab UUIDs replaced by valid active host lines
    fx = world("uuid-rsync")
    put(fx.r("/etc/fstab"),
        "UUID=1111 / ext4 errors=remount-ro 0 1\n"
        "UUID=2222 /boot/efi vfat umask=0077 0 1\n"
        "UUID=OLD-SWAP none swap sw 0 0\n"
        "UUID=OPT-USB /mnt/usb ext4 nofail 0 0\n")
    put(fx.r("/etc/crypttab"), "cryptdata UUID=OLD-LUKS none luks\n")
    env_old = fx.env(STANDIN_BLKID="UUID=1111\nUUID=2222\nUUID=OLD-SWAP\nUUID=OLD-LUKS\n")
    c_old = fx.ctx(env=env_old)
    e_old = engine.engine_for(c_old)
    m1 = e_old.create("Before reformat", "Manual", log=quiet)

    # Host reformats swap & LUKS volume -> active UUIDs change to NEW-SWAP / NEW-LUKS
    fx.tick()
    put(fx.r("/etc/fstab"),
        "UUID=1111 / ext4 errors=remount-ro 0 1\n"
        "UUID=2222 /boot/efi vfat umask=0077 0 1\n"
        "UUID=NEW-SWAP none swap sw 0 0\n"
        "UUID=OPT-USB /mnt/usb ext4 nofail 0 0\n")
    put(fx.r("/etc/crypttab"), "cryptdata UUID=NEW-LUKS none luks\n")
    put(fx.r("/etc/app.conf"), "setting=after\n")
    env_new = fx.env(STANDIN_BLKID="UUID=1111\nUUID=2222\nUUID=NEW-SWAP\nUUID=NEW-LUKS\n")
    c_new = fx.ctx(env=env_new)
    e_new = engine.engine_for(c_new)
    with engine.Lock(c_new):
        boot.schedule(c_new, e_new, m1["id"], 1000)
    fx.tick()
    res = boot.run(c_new, e_new, log=quiet)
    t.ok(res["ok"] and res["changed"], "P0-2: rsync restore succeeded preserving active UUIDs", res)
    t.eq(read(fx.r("/etc/app.conf")), "setting=original\n", "P0-2: other files still rolled back")
    fstab_now = read(fx.r("/etc/fstab")) or ""
    crypt_now = read(fx.r("/etc/crypttab")) or ""
    t.ok("UUID=NEW-SWAP" in fstab_now and "OLD-SWAP" not in fstab_now,
         "P0-2: active host swap UUID preserved in /etc/fstab", fstab_now)
    t.ok("UUID=OPT-USB" in fstab_now, "P0-2: nofail entry kept intact", fstab_now)
    t.ok("UUID=NEW-LUKS" in crypt_now and "OLD-LUKS" not in crypt_now,
         "P0-2: active host LUKS UUID preserved in /etc/crypttab", crypt_now)
    t.ok("OLD-SWAP" in (read(fx.r("/var/lib/nfua-restore/fstab.snapshot-backup")) or ""),
         "P0-2: snapshot fstab backup saved in /var/lib/nfua-restore")
    t.ok("OLD-LUKS" in (read(fx.r("/var/lib/nfua-restore/crypttab.snapshot-backup")) or ""),
         "P0-2: snapshot crypttab backup saved in /var/lib/nfua-restore")

    # Unresolvable PARTUUID in snapshot (neither in blkid nor valid in host fstab) -> refuse before touching /
    put(snap(fx, m1["id"], "/etc/fstab"),
        "UUID=1111 / ext4 errors=remount-ro 0 1\n"
        "PARTUUID=DEAD-PART /data ext4 defaults 0 2\n")
    t.raises(engine.Failure, lambda: e_new.check_point(m1["id"]),
             "P0-2: check_point refuses unresolvable non-nofail PARTUUID")
    engine.write_json(boot.state(c_new, "pending.json"), {"id": m1["id"], "requested": c_new.now(), "by_uid": 1000})
    put(fx.r("/etc/app.conf"), "setting=must-stay\n")
    res_ref = boot.run(c_new, e_new, log=quiet)
    t.ok(not res_ref["ok"] and not res_ref["changed"] and "DEAD-PART" in res_ref["message"],
         "P0-2: boot.run refuses unresolvable PARTUUID before committing", res_ref)
    t.eq(read(fx.r("/etc/app.conf")), "setting=must-stay\n", "P0-2: / untouched after refusal")

    # 2. BtrfsEngine: preserve active host UUIDs and refuse unresolvable crypttab UUID before touching @
    bw = fixture.btrfs_world(os.path.join(BASE, "uuid-btrfs"), layout="nfua")
    put(bw.r("/etc/fstab"),
        "UUID=1111 / btrfs defaults,subvol=@ 0 1\n"
        "UUID=1111 /home btrfs subvol=@home 0 2\n"
        "UUID=OLD-SWAP none swap sw 0 0\n")
    put(bw.r("/etc/crypttab"), "cryptswap UUID=OLD-CSWAP none luks\n")
    cb_old = bw.ctx(env=bw.env(STANDIN_BLKID="UUID=1111\nUUID=OLD-SWAP\nUUID=OLD-CSWAP\n", **bw.env_extra))
    eb_old = engine.engine_for(cb_old)
    mb = eb_old.create("Btrfs before reformat", "Manual", log=quiet)

    bw.tick()
    put(bw.r("/etc/fstab"),
        "UUID=1111 / btrfs defaults,subvol=@ 0 1\n"
        "UUID=1111 /home btrfs subvol=@home 0 2\n"
        "UUID=NEW-SWAP none swap sw 0 0\n")
    put(bw.r("/etc/crypttab"), "cryptswap UUID=NEW-CSWAP none luks\n")
    cb_new = bw.ctx(env=bw.env(STANDIN_BLKID="UUID=1111\nUUID=NEW-SWAP\nUUID=NEW-CSWAP\n", **bw.env_extra))
    eb_new = engine.engine_for(cb_new)
    with engine.Lock(cb_new):
        boot.schedule(cb_new, eb_new, mb["id"], 1000)
    bw.tick()
    resb = boot.run(cb_new, eb_new, log=quiet)
    t.ok(resb["ok"] and resb["changed"], "P0-2: btrfs restore succeeded preserving active host UUIDs", resb)
    t.ok("UUID=NEW-SWAP" in (read(os.path.join(bw.top, "@/etc/fstab")) or ""),
         "P0-2: btrfs restored @ has active swap UUID")
    t.ok("UUID=NEW-CSWAP" in (read(os.path.join(bw.top, "@/etc/crypttab")) or ""),
         "P0-2: btrfs restored @ has active crypttab UUID")

    # Unresolvable crypttab UUID on btrfs refuses without swapping @
    put(bw.r("/etc/crypttab"), "cryptdead UUID=DEAD-LUKS none luks\n")
    cb_dead = bw.ctx(env=bw.env(STANDIN_BLKID="UUID=1111\nUUID=NEW-SWAP\nUUID=NEW-CSWAP\n", **bw.env_extra))
    eb_dead = engine.engine_for(cb_dead)
    mb_bad = eb_dead.create("Bad crypttab", "Manual", log=quiet)
    # Remove DEAD-LUKS from host crypttab too so it's unresolvable
    put(bw.r("/etc/crypttab"), "")
    t.raises(engine.Failure, lambda: eb_dead.check_point(mb_bad["id"]),
             "P0-2: btrfs refuses unresolvable crypttab UUID before touching @")


def test_btrfs_atomic_exchange():
    """Upgrade P0-3: _rename_exchange swaps dirs via renameat2(RENAME_EXCHANGE); BtrfsEngine creates
    <top>/@.nfua-new first, calls os.sync(), swaps atomically, and leaves no @.nfua-new behind."""
    d_a = os.path.join(BASE, "ex-a")
    d_b = os.path.join(BASE, "ex-b")
    put(os.path.join(d_a, "marker"), "from-a")
    put(os.path.join(d_b, "marker"), "from-b")
    engine._rename_exchange(d_a, d_b)
    t.eq((read(os.path.join(d_a, "marker")), read(os.path.join(d_b, "marker"))), ("from-b", "from-a"),
         "P0-3: _rename_exchange atomically swaps two directories")
    t.raises(OSError, lambda: engine._rename_exchange(d_a, os.path.join(BASE, "missing-dir")),
             "P0-3: _rename_exchange raises OSError on missing path")

    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs-atomic"), layout="nfua")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)
    m1 = e.create("Atomic base", "Manual", log=quiet)
    bw.tick()
    put(bw.r("/etc/app.conf"), "setting=new\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()

    events = []
    real_btrfs = engine.BtrfsEngine.btrfs
    real_sync = engine.os.sync
    real_ex = engine._rename_exchange
    at_path = os.path.join(bw.top, "@")
    stg_path = os.path.join(bw.top, "@.nfua-new")

    def spy_btrfs(self, *args):
        r = real_btrfs(self, *args)
        if args[:2] == ("subvolume", "snapshot") and args[-1] == stg_path:
            events.append(("snapshot_staging", os.path.isdir(at_path), os.path.isdir(stg_path)))
        return r

    def spy_sync():
        events.append(("sync", os.path.isdir(at_path), os.path.isdir(stg_path)))
        return real_sync()

    def spy_ex(a, b):
        events.append(("exchange", a == at_path and b == stg_path, os.path.isdir(at_path), os.path.isdir(stg_path)))
        return real_ex(a, b)

    engine.BtrfsEngine.btrfs = spy_btrfs
    engine.os.sync = spy_sync
    engine._rename_exchange = spy_ex
    try:
        res = boot.run(c, engine.engine_for(c), log=quiet)
    finally:
        engine.BtrfsEngine.btrfs = real_btrfs
        engine.os.sync = real_sync
        engine._rename_exchange = real_ex

    t.ok(res["ok"] and res["changed"], "P0-3: atomic btrfs restore succeeded", res)
    t.eq(events, [("snapshot_staging", True, True), ("sync", True, True), ("exchange", True, True, True)],
         "P0-3: @.nfua-new created first, synced, then exchanged atomically with @", events)
    t.ok(not os.path.lexists(stg_path), "P0-3: no @.nfua-new left at top level")

    # Failure during _rename_exchange leaves @ untouched and removes @.nfua-new
    bw.tick()
    put(bw.r("/etc/app.conf"), "setting=stay-safe\n")
    with engine.Lock(c):
        boot.schedule(c, engine.engine_for(c), m1["id"], 1000)
    bw.tick()

    def fail_ex(a, b):
        raise OSError(16, "Device or resource busy")

    engine._rename_exchange = fail_ex
    try:
        res_f = boot.run(c, engine.engine_for(c), log=quiet)
    finally:
        engine._rename_exchange = real_ex
    t.ok(not res_f["ok"] and not res_f["changed"] and "nothing was changed" in res_f["message"].lower(),
         "P0-3: exchange failure reports nothing was changed", res_f)
    t.eq(read(os.path.join(at_path, "etc/app.conf")), "setting=stay-safe\n",
         "P0-3: @ remains intact when exchange fails")
    t.ok(not os.path.lexists(stg_path), "P0-3: staging @.nfua-new cleaned up on exchange failure")


def test_btrfs_nested_prefix_regression():
    """Upgrade P1-1: ALLOWED_NESTED matches child subvolume prefixes and moved_prefixes skips children
    under an already-moved parent subvolume without false stat-failed warnings."""
    import stat as _stat
    bw = fixture.btrfs_world(os.path.join(BASE, "btrfs-p1-1"), layout="nfua")
    c = bw.ctx(env=bw.env(**bw.env_extra))
    e = engine.engine_for(c)

    # Create nested parent subvolume var/lib/machines AND child subvolume var/lib/machines/mybox,
    # plus deep child subvolumes under var/lib/docker and var/lib/containers (non-root uid 100000)
    put(bw.r("/var/lib/machines/.standin-subvol"), "")
    put(bw.r("/var/lib/machines/mybox/.standin-subvol"), "")
    put(bw.r("/var/lib/machines/mybox/rootfs.img"), "mybox-v1")
    put(bw.r("/var/lib/docker/btrfs/subvolumes/layer1/.standin-subvol"), "")
    put(bw.r("/var/lib/docker/btrfs/subvolumes/layer1/file.txt"), "docker-layer")
    put(bw.r("/var/lib/containers/storage/btrfs/subvolumes/pod1/.standin-subvol"), "")
    put(bw.r("/var/lib/containers/storage/btrfs/subvolumes/pod1/app.txt"), "podman-layer")

    m1 = e.create("P1-1 baseline", "Manual", log=quiet)
    bw.tick()
    put(bw.r("/var/lib/machines/mybox/rootfs.img"), "mybox-v2")
    put(bw.r("/etc/app.conf"), "setting=changed\n")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    bw.tick()

    # Simulate non-root UIDs (e.g. userns 100000) on container/machine subvolumes
    real_lstat = os.lstat

    def ns_lstat(path, *a, **kw):
        st = real_lstat(path, *a, **kw)
        np = os.path.normpath(str(path))
        if np.startswith(bw.top) and any(seg in np for seg in ("/machines", "/layer1", "/pod1")):
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, 100000, 100000,
                                   st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
        return st

    os.lstat = ns_lstat
    try:
        res = boot.run(c, engine.engine_for(c), log=quiet)
    finally:
        os.lstat = real_lstat

    new_root = os.path.join(bw.top, "@")
    t.ok(res["ok"] and res["changed"], "P1-1: btrfs restore with nested parent+child subvolumes succeeded", res)
    t.eq(res.get("nested_skipped"), [], "P1-1: zero false skipped warnings for child subvolumes", res.get("nested_skipped"))
    t.eq(res.get("warnings"), [], "P1-1: zero user warnings for moved parent+child subvolumes", res.get("warnings"))
    t.eq(read(os.path.join(new_root, "var/lib/machines/mybox/rootfs.img")), "mybox-v2",
         "P1-1: child subvolume under var/lib/machines moved cleanly with its parent")
    t.eq(read(os.path.join(new_root, "var/lib/docker/btrfs/subvolumes/layer1/file.txt")), "docker-layer",
         "P1-1: non-root child subvolume under var/lib/docker allowed by prefix match")
    t.eq(read(os.path.join(new_root, "var/lib/containers/storage/btrfs/subvolumes/pod1/app.txt")), "podman-layer",
         "P1-1: non-root child subvolume under var/lib/containers allowed by prefix match")

    # Symlink attack inside ALLOWED_NESTED prefix is still blocked
    old_dir = os.path.join(bw.top, "atk-old")
    new_dir = os.path.join(bw.top, "atk-new")
    os.makedirs(os.path.join(old_dir, "var/lib/docker/btrfs/subvolumes/evil"), exist_ok=True)
    os.makedirs(os.path.join(new_dir, "etc"), exist_ok=True)
    os.makedirs(os.path.join(new_dir, "var/lib/docker/btrfs"), exist_ok=True)
    os.symlink("../../../etc", os.path.join(new_dir, "var/lib/docker/btrfs/subvolumes"))
    sk = []
    mv = engine.BtrfsEngine(bw.ctx(env=bw.env(**bw.env_extra))).move_nested(
        old_dir, new_dir, ["var/lib/docker/btrfs/subvolumes/evil"], log=quiet, skipped=sk)
    t.eq(mv, [], "P1-1: symlink inside allow-listed prefix destination still blocked")
    t.eq([x["path"] for x in sk], ["var/lib/docker/btrfs/subvolumes/evil"],
         "P1-1: blocked symlink destination recorded in skipped")


def test_rsync_f2_non_root_exclusions():
    """Fable F-2: rsync create & restore exclude static user-writable paths and dynamic non-root /
    world-writable directories."""
    fx = world("f2-rsync")
    # Static F-2 trees
    put(fx.r("/var/metrics/u/x/shadow"), "leaked-shadow")
    put(fx.r("/var/lib/samba/usershares/myshare"), "share-def")
    put(fx.r("/var/mail/alice"), "mail-1")
    put(fx.r("/var/spool/mail/alice"), "mail-2")
    # Dynamic world-writable directory (1777) outside static LEFT_OUT
    put(fx.r("/var/worldbox/u/secret"), "world-secret")
    os.chmod(fx.r("/var/worldbox"), 0o1777)
    # Dynamic uid >= 1000 directory vs uid < 1000 system daemon directory (simulated via os.lstat)
    put(fx.r("/opt/userapp/data.bin"), "user-data")
    put(fx.r("/etc/colord/profile.icc"), "colord-icc")

    real_lstat = os.lstat

    def f2_lstat(path, *a, **kw):
        st = real_lstat(path, *a, **kw)
        np = os.path.normpath(str(path))
        if np == fx.root or np.startswith(fx.root + "/"):
            if np == os.path.join(fx.root, "opt/userapp"):
                uid = 1000
            elif np == os.path.join(fx.root, "etc/colord"):
                uid = 977
            else:
                uid = 0
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, uid, uid,
                                   st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
        return st

    c = fx.ctx()
    e = engine.engine_for(c)
    os.lstat = f2_lstat
    try:
        excl = e.non_root_excludes()
        t.ok("/var/worldbox" in excl and "/opt/userapp" in excl and "/etc/colord" not in excl,
             "F-2: non_root_excludes catches world-writable and uid>=1000 dirs, keeps uid<1000 system dirs", excl)
        m1 = e.create("F2 point", "Manual", log=quiet)
    finally:
        os.lstat = real_lstat

    for rel in ("/var/metrics/u/x/shadow", "/var/lib/samba/usershares/myshare", "/var/mail/alice",
                "/var/spool/mail/alice", "/var/worldbox/u/secret", "/opt/userapp/data.bin"):
        t.ok(not os.path.exists(snap(fx, m1["id"], rel)), "F-2: excluded from snapshot: %s" % rel)
    t.ok(os.path.isfile(snap(fx, m1["id"], "/etc/colord/profile.icc")),
         "F-2: system service directory (uid < 1000) stays in snapshot")

    # Even if a legacy snapshot poisoned /var/metrics or /opt/userapp exists only on host, restore protects both
    put(snap(fx, m1["id"], "/var/metrics/u/x/shadow"), "poisoned-root-copy")
    put(fx.r("/var/metrics/u/x/shadow"), "live-user-file")
    put(fx.r("/opt/userapp/data.bin"), "keep-user-data")
    put(fx.r("/var/worldbox/u/secret"), "keep-worldbox")
    with engine.Lock(c):
        boot.schedule(c, e, m1["id"], 1000)
    fx.tick()
    os.lstat = f2_lstat
    try:
        res = boot.run(c, engine.engine_for(c), log=quiet)
    finally:
        os.lstat = real_lstat
    t.ok(res["ok"] and res["changed"], "F-2: restore completes cleanly", res)
    t.eq(read(fx.r("/var/metrics/u/x/shadow")), "live-user-file",
         "F-2: restore does NOT overwrite /var/metrics from legacy poisoned snapshot")
    t.eq(read(fx.r("/opt/userapp/data.bin")), "keep-user-data",
         "F-2: restore does NOT delete user-owned /opt/userapp")
    t.eq(read(fx.r("/var/worldbox/u/secret")), "keep-worldbox",
         "F-2: restore does NOT delete world-writable /var/worldbox")


for fn in (test_config, test_detect, test_guards, test_first_and_second_point, test_restore_and_undo,
           test_failed_restore_put_back, test_interrupted, test_space, test_prune_and_delete, test_btrfs,
           test_btrfs_nfua_layout, test_btrfs_store_permissions, test_btrfs_carry_over_fails, test_btrfs_home_inside,
           test_btrfs_nested_security, test_index_log_cap, test_failure_after_change, test_auto,
           test_gamemode_reads, test_apt_hook_guard, test_console, test_console_auth, test_grub_entry,
           test_separate_boot_protection, test_fstab_crypttab_uuid_validation, test_btrfs_atomic_exchange,
           test_btrfs_nested_prefix_regression, test_rsync_f2_non_root_exclusions):
    t.section(fn)
shutil.rmtree(BASE, ignore_errors=True)
sys.exit(t.finish())
