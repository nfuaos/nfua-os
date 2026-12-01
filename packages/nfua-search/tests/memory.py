#!/usr/bin/env python3
"""searchd's memory over many queries and index rebuilds (2026-11-15: the live searchd had grown to
545 MB resident after 8 hours).

searchd runs alone (NFUA_SEARCH_NO_INDEXER=1) in a sandbox, over a COPY of an index: the real one
(~/.cache/nfua/search, copied read-only through SQLite's backup, never opened for writing) with
--real, else the sandbox's own small one built first.  A "rebuild" is what searchd sees of one: new
index.db / content.db files replace the old ones (new inodes).  Clients connect the way the shell's
do: one long connection (the flyout) and short ones per search (start menu, Explorer, taskbar).

    tests/memory.py [--real] [--rounds N] [--queries N] [--rebuild-every N] [--limit MB]

Prints private memory (RssAnon) and resident memory (VmRSS, includes the mapped index file) per
round, and fails when private memory still grows after the warm-up rounds by more than --limit MB.
"""
import os
import pwd
import random
import shutil
import sqlite3
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import PROJECT, Check, Sandbox  # noqa: E402

check = Check()
_RH = pwd.getpwuid(os.getuid()).pw_dir     # the index's folder: the new place, else the old one (not moved yet)
REAL_CACHE = next((p for p in (os.path.join(_RH, ".cache", "nfua", "search"), os.path.join(_RH, ".cache", "win10search"))
                   if os.path.isdir(p)), os.path.join(_RH, ".cache", "nfua", "search"))

WORDS = ["a", "re", "rep", "report", "annual report", "zebrafinch", "reprot", "img", "photo", "beach",
         "notes", "meeting", "vsc", "code", "term", "fire", "settings", "display", "brightness", "mouse",
         "region", "appwiz.cpl", "devmgmt", "sndvol", "taskmgr", "calc", "music", "video", "pdf", "invoice",
         "звіт", "ыефке", "documents: report", "apps: te", "pictures: img", "~/Doc", "/home", "kept", "xylophone",
         "the", "of", "and", "linux", "windows", "config", "readme", "install", "backup", "2024", "final)"]


def args():
    a = sys.argv[1:]

    def opt(name, default):
        if name in a:
            i = a.index(name)
            v = a[i + 1]
            del a[i:i + 2]
            return type(default)(v)
        return default
    o = {"real": "--real" in a, "rounds": opt("--rounds", 12), "queries": opt("--queries", 400),
         "rebuild_every": opt("--rebuild-every", 2), "limit": opt("--limit", 24.0)}
    return o


def mem(pid):
    out = {}
    with open("/proc/%d/status" % pid) as f:
        for line in f:
            k, _, v = line.partition(":")
            if k in ("VmRSS", "RssAnon", "RssFile", "Threads"):
                out[k] = int(v.split()[0])
    return out


def maps(pid, top=8):
    """Resident memory per mapped file (and [heap] / anonymous), largest first, in MB."""
    out, cur = {}, None
    with open("/proc/%d/smaps" % pid) as f:
        for line in f:
            parts = line.split()
            if "-" in parts[0] and len(parts) >= 5 and not parts[0].endswith(":"):
                cur = " ".join(parts[5:]) or "[anon]"
                cur = cur.replace(os.path.expanduser("~"), "~")
            elif parts[0] == "Rss:":
                out[cur] = out.get(cur, 0) + int(parts[1])
    return sorted(((round(v / 1024, 1), k) for k, v in out.items() if v > 512), reverse=True)[:top]


def copy_db(src, dst):
    """SQLite's online backup: a consistent copy of a live database, opened read-only."""
    tmp = dst + ".part"
    for p in (tmp, tmp + "-wal", tmp + "-shm"):
        if os.path.exists(p):
            os.unlink(p)
    s = sqlite3.connect("file:%s?mode=ro" % src, uri=True)
    d = sqlite3.connect(tmp)
    s.backup(d)
    d.close()
    s.close()
    return tmp


def swap_in(seed_dir, cache_dir):
    """A rebuild as searchd sees it: both files replaced by new ones."""
    for name in ("index.db", "content.db"):
        tmp = os.path.join(cache_dir, name + ".new")
        shutil.copyfile(os.path.join(seed_dir, name), tmp)
        for ext in ("-wal", "-shm"):
            if os.path.exists(os.path.join(cache_dir, name + ext)):
                os.unlink(os.path.join(cache_dir, name + ext))
        os.replace(tmp, os.path.join(cache_dir, name))


def main():
    o = args()
    sb = Sandbox("memory", files=1500)
    cache = os.path.join(sb.root, "cache")
    seed = os.path.join(sb.root, "seed")
    try:
        return run(o, sb, cache, seed)
    finally:
        sb.stop()
        sb.cleanup()
        if o["real"]:                                # the copy holds words of real files: never leave it
            shutil.rmtree(seed, ignore_errors=True)
            for name in os.listdir(cache):
                os.unlink(os.path.join(cache, name))
        if not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)


def run(o, sb, cache, seed):
    os.makedirs(seed, exist_ok=True)
    if o["real"]:
        for name in ("index.db", "content.db"):
            os.replace(copy_db(os.path.join(REAL_CACHE, name), os.path.join(seed, name)), os.path.join(seed, name))
        print("copy of the real index: %.0f MB" % (sum(os.path.getsize(os.path.join(seed, n))
                                                     for n in ("index.db", "content.db")) / 1e6), flush=True)
    else:
        sb.start()                                   # the sandbox's own index, built by its indexer
        sb.stop()
        for name in ("index.db", "content.db"):
            os.replace(copy_db(os.path.join(cache, name), os.path.join(seed, name)), os.path.join(seed, name))
    swap_in(seed, cache)
    extra = {"NFUA_SEARCH_NO_INDEXER": "1"}
    env0 = sb.env

    def env(**kw):
        e = env0(**kw)
        e.update(extra)
        return e
    sb.env = env
    sb.start(wait=False)
    pid = sb.proc.pid
    sys.path.insert(0, PROJECT)
    import client as C
    rnd = random.Random(7)
    long_conn = C.Client(sb.socket, timeout=30)

    def q():
        w = rnd.choice(WORDS)
        r = rnd.random()
        if r < 0.15:
            return "%d*%d+%d" % (rnd.randint(1, 9999), rnd.randint(1, 999), rnd.randint(0, 99))   # all different
        if r < 0.3:
            return w[:rnd.randint(1, len(w))]                                                       # as typed
        return w

    residents = [C.Client(sb.socket, timeout=30) for _ in range(4)]     # flyout, start menu, Explorer, taskbar

    def burst(n, mine):
        for i in range(n):
            if i % 3 == 0:
                c = C.Client(sb.socket, timeout=30)                                             # a short client
                c.request("search", q=q())
                c.close()
            else:
                mine.request("search", q=q())

    def parallel(n):
        ts = [threading.Thread(target=burst, args=(n // 4, c)) for c in residents]
        for t in ts:
            t.start()
        for t in ts:
            t.join()

    rows = []
    for rnd_no in range(1, o["rounds"] + 1):
        t0 = time.time()
        parallel(o["queries"])
        if o["rebuild_every"] and rnd_no % o["rebuild_every"] == 0:
            swap_in(seed, cache)
            long_conn.request("search", q="report")             # the long client sees the new files
        m = mem(pid)
        rows.append(m)
        print("round %2d  private %6.1f MB  resident %6.1f MB  file %6.1f MB  threads %3d  (%.1f s)"
              % (rnd_no, m["RssAnon"] / 1024, m["VmRSS"] / 1024, m["RssFile"] / 1024, m["Threads"], time.time() - t0),
              flush=True)
    if o["rebuild_every"] and o["rounds"] % o["rebuild_every"]:
        swap_in(seed, cache)                          # end on a rebuild nobody has searched since
    time.sleep(1.0)
    held = maps(pid, 40)
    for mb, name in held[:8]:
        print("   %7.1f MB  %s" % (mb, name), flush=True)
    gone = [(mb, n) for mb, n in held if "(deleted)" in n and ".db" in n]
    check(not gone, "after a rebuild no replaced database file stays mapped (idle clients hold no connections)", gone)
    long_conn.close()
    for c in residents:
        c.close()
    warm = min(3, len(rows) - 1)
    grow = (rows[-1]["RssAnon"] - rows[warm]["RssAnon"]) / 1024
    check(grow <= o["limit"], "private memory after round %d grows by at most %.0f MB (%.1f MB)"
          % (warm + 1, o["limit"], grow), [round(r["RssAnon"] / 1024, 1) for r in rows])
    check(rows[-1]["Threads"] <= 16, "no threads left behind by short clients", rows[-1]["Threads"])
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
