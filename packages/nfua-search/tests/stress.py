#!/usr/bin/env python3
"""Stress test and measurements for searchd in a big sandbox.

    tests/stress.py [--files N] [--keep] [--out results.json] [section ...]

Sections: build idle latency storms vanish unmount kills watchlimit
Default 120 000 files.  Sandbox: ~/.cache/nfua-search-test/stress (real disk, never indexed by the
real searchd).  The `unmount` section mounts a small tmpfs inside the sandbox with `sudo -n`
and unmounts it during a scan; it is skipped when sudo is not available.
Prints a table of measurements and writes them as JSON; exit code 1 when a check fails.
"""
import json
import os
import random
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from harness import PROJECT, Check, Sandbox, compare, integrity

check = Check()
M = {}                      # measurements


def note(key, value, unit=""):
    M[key] = value
    print("   %-46s %s %s" % (key, ("%.2f" % value) if isinstance(value, float) else value, unit), flush=True)


def procs(sb):
    import psutil
    st = sb.status()
    out = {}
    for name, pid in (("searchd", st.get("pid")), ("indexer", (st.get("indexer") or {}).get("pid"))):
        try:
            out[name] = psutil.Process(pid)
        except Exception:
            pass
    return out


def roots_complete(sb):
    ix = sb.status().get("indexer") or {}
    roots = ix.get("roots") or []
    return roots and all(r["state"] == "complete" for r in roots if r["online"]) and not ix.get("jobs")


def evict(path):
    """Drop a file from the page cache (this file only), so the next read comes from the disk."""
    for s in ("", "-wal"):
        try:
            fd = os.open(path + s, os.O_RDONLY)
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            os.close(fd)
        except OSError:
            pass


QUERY_WORDS = ["report", "annual", "budget", "holiday", "invoice", "wallpaper", "screenshot", "звіт", "рахунок",
               "документ", "img_2019", "summer trip", "final draft", "backup archive", "meeting notes", "readme",
               "config", "music album", "passport scan", "thesis chapter", "export data", "install setup"]


def typing_runs():
    """Queries as they are typed: every prefix of each phrase."""
    for w in QUERY_WORDS:
        for i in range(1, len(w) + 1):
            if w[i - 1] != " ":
                yield w[:i]


def build(sb):
    check.section("build (%d files)" % sb.files)
    t0 = time.time()
    sb.start(wait=False)
    check(sb.wait_for(lambda: roots_complete(sb), 1800, 0.2), "names of every location indexed")
    t_names = time.time() - t0
    st = sb.status()
    note("build: names searchable after", t_names, "s")
    note("build: entries", st["stats"]["entries"])
    note("build: entries per second", st["stats"]["entries"] / t_names, "/s")
    check(sb.wait_idle(3600), "contents read")
    t_all = time.time() - t0
    st = sb.status()
    note("build: names + contents done after", t_all, "s")
    note("build: files with indexed text", st["stats"]["content_docs"])
    time.sleep(1)
    for f in ("index.db", "content.db"):
        size = sum(os.path.getsize(os.path.join(sb.root, "cache", f + s)) for s in ("", "-wal")
                   if os.path.exists(os.path.join(sb.root, "cache", f + s)))
        note("size: %s" % f, size / 1048576.0, "MB")
    note("size: bytes per entry (index.db)", M["size: index.db"] * 1048576.0 / max(1, st["stats"]["entries"]), "B")
    note("watches", st["indexer"]["watches"])
    n = compare(sb, check, "after the build")
    check(n == st["stats"]["entries"], "entry count = files and folders on disk under the rules", (n, st["stats"]["entries"]))
    integrity(sb, check, "after the build")


def idle(sb):
    check.section("idle")
    sb.wait_idle(600)
    time.sleep(3)
    ps = procs(sb)
    t0 = {k: (p.cpu_times().user + p.cpu_times().system) for k, p in ps.items()}
    time.sleep(30)
    for k, p in ps.items():
        cpu = (p.cpu_times().user + p.cpu_times().system) - t0[k]
        mem = p.memory_full_info()
        note("idle: %s CPU" % k, cpu / 30.0 * 100.0, "% of one core")
        note("idle: %s RSS" % k, mem.rss / 1048576.0, "MB")
        note("idle: %s private (USS)" % k, mem.uss / 1048576.0, "MB")
        note("idle: %s threads" % k, p.num_threads())
        check(cpu / 30.0 < 0.02, "%s idles under 2 %% of a core" % k, cpu)


def latency(sb):
    check.section("latency")
    sb.wait_idle(600)
    c = sb.client()
    # warm: three passes over the typing runs; keep the last two
    took, rt = [], []
    for rnd in range(3):
        for q in typing_runs():
            t0 = time.perf_counter()
            r = c.request("search", q=q)
            dt = (time.perf_counter() - t0) * 1000
            if rnd:
                took.append(r["took_ms"])
                rt.append(dt)
    took.sort()
    rt.sort()
    note("query warm: engine median", statistics.median(took), "ms")
    note("query warm: engine p95", took[int(len(took) * 0.95)], "ms")
    note("query warm: engine max", took[-1], "ms")
    note("query warm: round trip median", statistics.median(rt), "ms")
    note("query warm: round trip p95", rt[int(len(rt) * 0.95)], "ms")
    note("query warm: round trip max", rt[-1], "ms")
    note("query warm: samples", len(rt))
    check(rt[int(len(rt) * 0.95)] < 50, "warm: 95 % of keystrokes answered within 50 ms")
    by_kind = {}
    for label, qs in (("1 letter", ["a", "r", "з", "i"]), ("2 letters", ["re", "an", "зв", "im"]),
                      ("typo", ["reprot", "anual", "hoilday", "bugdet"]), ("wrong layout", ["кузщке", "htpjvt", "ифслгз"]),
                      ("inside a word", ["nnual", "eport", "oliday"]), ("content word", ["lorem", "wallpaper banner", "invoice"]),
                      ("two words", ["annual report", "summer trip", "budget final"])):
        ts = []
        for q in qs * 3:
            t0 = time.perf_counter()
            c.request("search", q=q)
            ts.append((time.perf_counter() - t0) * 1000)
        by_kind[label] = max(ts)
        note("query warm: worst, %s" % label, max(ts), "ms")
    # cold: a new searchd process with the index files evicted from the page cache
    cold_first, cold_rest = [], []
    for _ in range(3):
        sb.stop()
        evict(sb.index_db)
        evict(sb.content_db)
        sb.start(wait=False)
        c = sb.client()
        t0 = time.perf_counter()
        c.request("search", q="report")
        cold_first.append((time.perf_counter() - t0) * 1000)
        for q in ("annual", "budget", "holiday trip", "звіт", "a", "img_2019"):
            t0 = time.perf_counter()
            c.request("search", q=q)
            cold_rest.append((time.perf_counter() - t0) * 1000)
        sb.wait_idle(600)
    note("query cold: first query after start, median of 3", statistics.median(cold_first), "ms")
    note("query cold: first query after start, worst", max(cold_first), "ms")
    note("query cold: next 6 queries, worst", max(cold_rest), "ms")
    note("query cold: next 6 queries, median", statistics.median(cold_rest), "ms")


def storms(sb):
    check.section("storms")
    sb.wait_idle(600)
    base = sb.h("storm")
    rnd = random.Random(7)
    # --- create 30 000 files in 300 folders as fast as Python can
    t0 = time.time()
    for d in range(300):
        dd = "%s/dir%03d" % (base, d)
        os.makedirs(dd)
        for i in range(100):
            open("%s/storm %03d %03d.txt" % (dd, d, i), "w").close()
    t_make = time.time() - t0
    check(sb.wait_for(lambda: sb.status()["indexer"]["state"] == "idle" and
                      len(sb.find("storm 299", base)) == 100, 300, 0.2), "create storm: all 30 000 new files indexed")
    note("storm: 30 000 creates took (writing them)", t_make, "s")
    note("storm: creates all searchable after", time.time() - t0, "s")
    sb.wait_idle(300)
    compare(sb, check, "after the create storm")
    # --- rename 20 000 of them
    t0 = time.time()
    for d in range(200):
        dd = "%s/dir%03d" % (base, d)
        for i in range(100):
            os.rename("%s/storm %03d %03d.txt" % (dd, d, i), "%s/renamed %03d %03d.md" % (dd, d, i))
    check(sb.wait_for(lambda: sb.status()["indexer"]["state"] == "idle" and
                      len(sb.find("renamed 199", base)) == 100 and not sb.find("storm 199", base), 300, 0.2),
          "rename storm: 20 000 renames followed")
    note("storm: 20 000 renames searchable after", time.time() - t0, "s")
    sb.wait_idle(300)
    compare(sb, check, "after the rename storm")
    # --- rename a folder holding a big tree (must be one row, not a re-index)
    big = sb.h("bulk")
    n_big = len(sb.find("", big, hidden=True)) if False else None
    ev0 = sb.status()["stats"]["entries"]
    t0 = time.time()
    os.rename(big, sb.h("bulk-renamed"))
    check(sb.wait_for(lambda: sb.call("covers", path=sb.h("bulk-renamed"))["covered"] and
                      not sb.call("covers", path=big)["covered"], 60, 0.02), "big folder rename is followed")
    note("storm: rename of a folder with a big tree visible after", time.time() - t0, "s")
    sb.wait_idle(300)
    check(sb.status()["stats"]["entries"] == ev0, "... without re-indexing its contents")
    compare(sb, check, "after the big folder rename")
    os.rename(sb.h("bulk-renamed"), big)
    sb.wait_idle(300)
    # --- move 100 folders into another folder, then delete everything
    os.makedirs(base + "/moved")
    for d in range(100, 200):
        os.rename("%s/dir%03d" % (base, d), "%s/moved/dir%03d" % (base, d))
    sb.wait_idle(300)
    compare(sb, check, "after moving 100 folders")
    t0 = time.time()
    shutil.rmtree(base)
    check(sb.wait_for(lambda: sb.status()["indexer"]["state"] == "idle" and
                      not sb.call("covers", path=base)["covered"], 300, 0.2), "delete storm: 30 000 deletes followed")
    note("storm: 30 000 deletes gone after", time.time() - t0, "s")
    sb.wait_idle(300)
    compare(sb, check, "after the delete storm")
    # --- more events than the kernel queue holds (16384): overflow must end in a correct index
    burst = sb.h("burst")
    t0 = time.time()
    procs_ = [subprocess.Popen([sys.executable, "-c",
                                "import os,sys\nb=sys.argv[1]\n"
                                "for d in range(60):\n"
                                "    dd='%s/p%s-%03d'%(b,sys.argv[2],d); os.makedirs(dd)\n"
                                "    for i in range(250): open('%s/f%04d.dat'%(dd,i),'w').close()\n", burst, str(k)])
              for k in range(4)]
    for p in procs_:
        p.wait()
    note("storm: 60 000 files by 4 writers written in", time.time() - t0, "s")
    sb.wait_idle(600)
    note("storm: ... index correct again after", time.time() - t0, "s")
    with open(sb.log) as f:
        log = f.read()
    note("storm: inotify queue overflowed", "yes" if "overflowed" in log else "no")
    compare(sb, check, "after the 60 000-file burst")
    shutil.rmtree(burst)
    sb.wait_idle(600)
    compare(sb, check, "after deleting the burst")
    integrity(sb, check, "after the storms")
    ps = procs(sb)
    for k, p in ps.items():
        note("after storms: %s RSS" % k, p.memory_full_info().rss / 1048576.0, "MB")


def vanish(sb):
    """A drive goes away in the middle of the first index build."""
    check.section("vanish")
    sb.stop()
    for f in os.listdir(os.path.join(sb.root, "cache")):
        os.unlink(os.path.join(sb.root, "cache", f))
    usb1 = sb.p("drives", "usb1")
    sb.start(wait=False)
    # wait until usb1's scan is actually running, then pull the drive.  Read from the index itself
    # (its location row says "scan in progress" and the first entries are in): the status file is
    # only written about once a second, and this scan takes less than that.
    def scanning():
        c = sqlite3.connect("file:%s?mode=ro" % sb.index_db, uri=True, timeout=1)
        try:
            row = c.execute("SELECT state, eid FROM roots WHERE path=?", (usb1,)).fetchone()
            return bool(row and row[0] == 1 and
                        c.execute("SELECT count(*) FROM entries WHERE parent=?", (row[1],)).fetchone()[0] > 0)
        finally:
            c.close()
    caught = sb.wait_for(scanning, 120, 0.003)
    os.rename(usb1, sb.p("usb1-gone"))
    check(caught, "the drive was pulled while its scan was running")
    pid = sb.indexer_pid()
    check(sb.wait_for(lambda: [r for r in sb.status()["indexer"]["roots"] if r["path"] == usb1 and not r["online"]], 60),
          "the drive pulled mid-scan is reported offline")
    check(sb.wait_idle(1800), "the other locations finish")
    check(sb.indexer_pid() == pid, "the indexer did not crash")
    c = sqlite3.connect(sb.index_db)
    kept = c.execute("SELECT count(*) FROM entries").fetchone()[0]
    state = c.execute("SELECT state, online FROM roots WHERE path=?", (usb1,)).fetchone()
    c.close()
    check(state is not None and state[1] == 0 and state[0] != 2, "its location stays known, offline and unfinished", state)
    compare(sb, check, "with the drive away (other locations)")
    os.rename(sb.p("usb1-gone"), usb1)
    check(sb.wait_for(lambda: roots_complete(sb) and
                      [r for r in sb.status()["indexer"]["roots"] if r["path"] == usb1 and r["online"]], 600, 0.2),
          "the drive is back: its scan completes")
    sb.wait_idle(1800)
    compare(sb, check, "after the drive came back")
    integrity(sb, check, "after the drive came back")
    # pulled again while everything is indexed and idle: entries are kept, not deleted
    before = sb.status()["stats"]["entries"]
    os.rename(usb1, sb.p("usb1-gone"))
    sb.wait_for(lambda: [r for r in sb.status()["indexer"]["roots"] if r["path"] == usb1 and not r["online"]], 60)
    sb.call("rescan")
    sb.wait_idle(600)
    check(sb.status()["stats"]["entries"] == before, "a re-check while a drive is away does not delete its entries",
          (sb.status()["stats"]["entries"], before))
    os.rename(sb.p("usb1-gone"), usb1)
    sb.wait_for(lambda: [r for r in sb.status()["indexer"]["roots"] if r["path"] == usb1 and r["online"]], 60)
    sb.wait_idle(600)
    compare(sb, check, "after the second return")


def unmount(sb):
    """A real file system is unmounted during a scan (tmpfs mounted with sudo inside the sandbox)."""
    check.section("unmount")
    if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
        print("   skipped: sudo -n is not available")
        return
    mp = sb.p("drives", "usb3")
    os.makedirs(mp, exist_ok=True)
    sb.wait_idle(600)
    r = subprocess.run(["sudo", "-n", "mount", "-t", "tmpfs", "-o", "size=64m,uid=%d,gid=%d,mode=755" % (os.getuid(), os.getgid()),
                        "w10s-test", mp], capture_output=True, text=True)
    if r.returncode != 0:
        print("   skipped: cannot mount tmpfs (%s)" % r.stderr.strip())
        return
    try:
        for d in range(200):
            dd = "%s/folder %03d" % (mp, d)
            os.makedirs(dd)
            for i in range(60):
                open("%s/tmpfs file %03d %02d.txt" % (dd, d, i), "w").close()
        check(sb.wait_for(lambda: [r for r in sb.status()["indexer"]["roots"] if r["path"] == mp and r["online"]], 60),
              "a newly mounted drive is noticed by itself")
        sb.wait_for(lambda: any(j["path"] == mp and j["done"] > 5 for j in sb.status()["indexer"].get("jobs") or []), 60, 0.005)
        subprocess.run(["sudo", "-n", "umount", "-l", mp], check=True)
        pid = sb.indexer_pid()
        check(sb.wait_for(lambda: [r for r in sb.status()["indexer"]["roots"] if r["path"] == mp and not r["online"]], 60),
              "unmounted mid-scan: reported offline")
        sb.wait_idle(600)
        check(sb.indexer_pid() == pid, "the indexer survived the unmount")
        c = sqlite3.connect(sb.index_db)
        n = c.execute("WITH RECURSIVE t(id) AS (SELECT eid FROM roots WHERE path=? UNION ALL SELECT e.id FROM entries e "
                      "JOIN t ON e.parent=t.id) SELECT count(*) FROM t", (mp,)).fetchone()[0]
        c.close()
        check(n > 5, "what was indexed of it is kept, not wiped by the empty mount point (%d entries)" % n)
        check(not sb.paths("tmpfs file 000"), "its results are hidden while it is unmounted")
        compare(sb, check, "after the unmount (other locations)",
                roots=[sb.home, sb.p("drives", "usb1"), sb.p("drives", "usb2"), sb.p("net", "share")])
        # mounted again (empty tmpfs): the index follows what is really there
        subprocess.run(["sudo", "-n", "mount", "-t", "tmpfs", "-o", "size=64m,uid=%d,gid=%d,mode=755" % (os.getuid(), os.getgid()),
                        "w10s-test", mp], check=True)
        open(mp + "/only file ocelot.txt", "w").close()
        check(sb.wait_for(lambda: "only file ocelot.txt" in sb.names("ocelot"), 90), "mounted again: indexed again")
        sb.wait_idle(600)
        check(not sb.paths("tmpfs file 000"), "... and what is no longer on it is gone")
    finally:
        subprocess.run(["sudo", "-n", "umount", "-l", mp], capture_output=True)
        sb.config["location_options"][mp] = {"enabled": False}
        sb.write_config()
        sb.wait_idle(600)
        try:
            os.rmdir(mp)
        except OSError:
            pass
        sb.config["location_options"].pop(mp, None)
        sb.write_config()
        time.sleep(3)
        sb.wait_idle(600)


def kills(sb):
    check.section("kills")
    sb.stop()
    for f in os.listdir(os.path.join(sb.root, "cache")):
        os.unlink(os.path.join(sb.root, "cache", f))
    rnd = random.Random(3)
    t_build = M.get("build: names + contents done after", 60)
    for i in range(8):
        sb.start(wait=False)
        time.sleep(rnd.uniform(0.2, max(1.0, t_build / 6)))
        if i % 2:
            pid = sb.indexer_pid()          # only the indexer: searchd must bring a new one up
            if pid:
                os.kill(pid, signal.SIGKILL)
                time.sleep(rnd.uniform(0.5, 2.5))
        sb.kill()
        try:
            c = sqlite3.connect(sb.index_db, timeout=60)
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            c.close()
        except sqlite3.Error as e:
            ok = not os.path.exists(sb.index_db)
            print("   ", e)
        check(ok, "kill -9 mid-build, round %d: index.db is a sound database" % (i + 1))
    t0 = time.time()
    sb.start()
    note("kills: build finished after 8 kills in", time.time() - t0, "s")
    compare(sb, check, "after 8 kills during the build")
    integrity(sb, check, "after 8 kills during the build")
    # kill during a write storm, change things while down
    base = sb.h("killstorm")
    os.makedirs(base)
    for i in range(20000):
        open("%s/k%05d.txt" % (base, i), "w").close()
        if i == 9000:
            sb.kill()
    for i in range(0, 20000, 2):
        os.unlink("%s/k%05d.txt" % (base, i))
    sb.start()
    compare(sb, check, "killed in a write storm, half deleted while down")
    integrity(sb, check, "killed in a write storm")
    shutil.rmtree(base)
    sb.wait_idle(600)


def watchlimit(sb):
    check.section("watchlimit")
    sb.stop()
    sb.config["watch"] = {"max_watches": 150}
    sb.write_config()
    sb.start()
    st = sb.status()["indexer"]
    check(st["watch_full"] and st["watches"] <= 150 and st["unwatched"] > 0,
          "with a small watch budget the rest is counted as unwatched", (st["watches"], st["unwatched"]))
    with open(sb.log) as f:
        check("watch budget used up" in f.read(), "... and that is logged once with advice")
    deep = None
    for d, dirs, files in os.walk(sb.h("bulk")):
        if d.count(os.sep) - sb.home.count(os.sep) >= 5:
            deep = d
            break
    open(os.path.join(deep, "unwatched place quetzal.txt"), "w").close()
    time.sleep(1.5)
    sb.call("rescan", deep=False)
    check(sb.wait_for(lambda: "unwatched place quetzal.txt" in sb.names("quetzal"), 120),
          "a change in an unwatched folder is found by the light re-check")
    open(sb.h("Documents", "watched place toucan.txt"), "w").close()
    check(sb.wait_for(lambda: "watched place toucan.txt" in sb.names("toucan"), 15),
          "the first (most important) folders are still watched live")
    sb.wait_idle(600)
    compare(sb, check, "with the small watch budget")
    sb.stop()
    sb.config.pop("watch")
    sb.write_config()


SECTIONS = [("build", build), ("idle", idle), ("latency", latency), ("storms", storms), ("vanish", vanish),
            ("unmount", unmount), ("kills", kills), ("watchlimit", watchlimit)]


def main():
    args = sys.argv[1:]
    files, out = 120000, None
    for flag in ("--files", "--out"):
        if flag in args:
            i = args.index(flag)
            if flag == "--files":
                files = int(args[i + 1])
            else:
                out = args[i + 1]
            del args[i:i + 2]
    keep = "--keep" in args
    args = [a for a in args if a != "--keep"]
    wanted = args or [n for n, _ in SECTIONS]
    sys.path.insert(0, PROJECT)
    t0 = time.time()
    fresh = "build" in wanted
    sb = Sandbox("stress", files=files, fresh=fresh)
    sb.files = files
    print("sandbox ready in %.1f s" % (time.time() - t0))
    try:
        for name, fn in SECTIONS:
            if name in wanted:
                if sb.proc is None and name != "build":
                    sb.start()
                fn(sb)
    finally:
        sb.cleanup()
        if not keep and not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)
    M["files"] = files
    print("\nMeasurements:")
    for k, v in M.items():
        print("   %-50s %s" % (k, ("%.2f" % v) if isinstance(v, float) else v))
    if out:
        with open(out, "w") as f:
            json.dump(M, f, indent=1)
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
