#!/usr/bin/env python3
"""build.sh under races, in throwaway copies of the build (never the repo's own auth module): builds
that run at the same time, and builds racing the daemon's rebuild-if-stale path (locker.ensure_built),
never leave a partial or broken auth_nfua: whoever opens auth/auth_nfua at any moment reads either the
old module or a complete new one; no temp file stays; a failed build keeps the old module. No screen.

    python3 tests/test_build.py [build.sh to test]     (default: the repo's build.sh)
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401  (first: finds the library)
from lockscreen import locker  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BUILD = os.path.realpath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(ROOT, "build.sh")
SOURCE = os.path.join(ROOT, "auth", "auth_nfua.c")
t = Checks("nfua-lockscreen build")
work = tempfile.mkdtemp(prefix="nfua-lk-build-")
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "HOME": work}


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def copy_tree(name, extra_source=""):
    """A throwaway build folder: build.sh + auth/auth_nfua.c (+ EXTRA_SOURCE appended)."""
    d = os.path.join(work, name)
    os.makedirs(os.path.join(d, "auth"))
    shutil.copy2(BUILD, os.path.join(d, "build.sh"))
    with open(SOURCE) as f:
        text = f.read()
    with open(os.path.join(d, "auth", "auth_nfua.c"), "w") as f:
        f.write(text + extra_source)
    return d


def build(d):
    return subprocess.run([os.path.join(d, "build.sh")], cwd=work, env=ENV, capture_output=True, text=True,
                          timeout=120)


def leftovers(d):
    return sorted(n for n in os.listdir(os.path.join(d, "auth")) if n.startswith("auth_nfua.new"))


class Watcher(threading.Thread):
    """Reads auth/auth_nfua over and over while builds run; notes every content that is not one of
    the complete modules allowed (or a missing file)."""

    def __init__(self, path, allowed):
        super().__init__(daemon=True)
        self.path, self.allowed = path, allowed
        self.stop, self.reads, self.bad = threading.Event(), 0, []

    def run(self):
        while not self.stop.is_set():
            try:
                with open(self.path, "rb") as f:
                    data = f.read()
            except OSError as e:
                self.bad.append("unreadable: %s" % e)
                continue
            self.reads += 1
            h = hashlib.sha256(data).hexdigest()
            if h not in self.allowed:
                self.bad.append("%d bytes, not a complete module" % len(data))


# the complete modules: the current source, and an older one (a different build already in place)
ref = copy_tree("reference")
t.eq(build(ref).returncode, 0, "a single build works")
NEW = sha(os.path.join(ref, "auth", "auth_nfua"))
OLD_EXTRA = '\n__attribute__((used)) static const char nfua_test_older_build[] = "older";\n'
old = copy_tree("older", OLD_EXTRA)
t.eq(build(old).returncode, 0, "the older module builds")
OLD = sha(os.path.join(old, "auth", "auth_nfua"))
t.ok(OLD != NEW, "the older module differs from the current one")
t.eq(leftovers(ref), [], "a single build leaves no temp file")


def race(name, builders, rounds, daemon_threads=0):
    """ROUNDS rounds of BUILDERS concurrent build.sh runs (+ DAEMON_THREADS calls of the daemon's
    ensure_built() on a stale module) in one throwaway folder, the older module in place first."""
    d = copy_tree(name)
    mod = os.path.join(d, "auth", "auth_nfua")
    rcs, bad, reads = [], [], 0
    for _ in range(rounds):
        shutil.copy2(os.path.join(old, "auth", "auth_nfua"), mod)
        past = os.stat(mod + ".c").st_mtime - 60                 # stale: the source is newer
        os.utime(mod, (past, past))
        w = Watcher(mod, {OLD, NEW})
        w.start()
        procs = [subprocess.Popen([os.path.join(d, "build.sh")], cwd=work, env=ENV,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for _ in range(builders)]
        results = []
        threads = []
        if daemon_threads:
            saved = (locker.ROOT, locker.AUTH)
            locker.ROOT, locker.AUTH = d, mod
            threads = [threading.Thread(target=lambda: results.append(locker.ensure_built()))
                       for _ in range(daemon_threads)]
            for th in threads:
                th.start()
        for p in procs:
            p.wait(timeout=120)
            rcs.append(p.returncode)
        for th in threads:
            th.join(timeout=120)
        if daemon_threads:
            locker.ROOT, locker.AUTH = saved
            rcs += [0 if r is None else r for r in results]
        time.sleep(0.05)
        w.stop.set()
        w.join()
        bad += w.bad
        reads += w.reads
        bad += ["final module: not the complete new one"] if sha(mod) != NEW else []
        bad += ["temp files left: %s" % leftovers(d)] if leftovers(d) else []
    return rcs, bad, reads, d


# 1. eight builds at the same time, three rounds
rcs, bad, reads, d = race("concurrent", 8, 3)
t.eq(sorted(set(rcs)), [0], "8 concurrent builds x 3 rounds: every build succeeds", rcs)
t.eq(bad[:5], [], "8 concurrent builds: auth_nfua is always the old or a complete new module "
                  "(%d reads while they ran), no temp file stays" % reads)
t.ok(os.access(os.path.join(d, "auth", "auth_nfua"), os.X_OK), "  ... and it is executable")

# 2. builds racing the daemon's own rebuild-if-stale path (ensure_built at its start / a lock)
if locker.check_core() is None or "not built" in (locker.check_core() or ""):
    rcs, bad, reads, d = race("daemon", 4, 3, daemon_threads=3)
    t.eq(sorted(set(map(str, rcs))), ["0"], "4 builds + 3 ensure_built() on a stale module x 3 rounds: all fine", rcs)
    t.eq(bad[:5], [], "builds racing ensure_built(): never a partial module (%d reads), no temp file" % reads)
    saved = (locker.ROOT, locker.AUTH)
    locker.ROOT, locker.AUTH = d, os.path.join(d, "auth", "auth_nfua")
    try:
        t.ok(not locker.auth_stale(), "  ... and the module is up to date afterwards")
    finally:
        locker.ROOT, locker.AUTH = saved
else:
    print("SKIP builds racing ensure_built(): %s" % locker.check_core())

# 3. a failed build keeps the old module and leaves no temp file
broken = copy_tree("broken", "\nthis is not C;\n")
mod = os.path.join(broken, "auth", "auth_nfua")
shutil.copy2(os.path.join(old, "auth", "auth_nfua"), mod)
r = build(broken)
t.ok(r.returncode != 0, "a build that does not compile fails")
t.eq(sha(mod), OLD, "  ... and the old module stays as it was")
t.eq(leftovers(broken), [], "  ... and no temp file stays")

# 4. the temp file is unique per build: build.sh names it with its own pid
with open(BUILD) as f:
    script = f.read()
t.ok("auth/auth_nfua.new.$$" in script and "mv -f \"$tmp\" auth/auth_nfua" in script,
     "build.sh writes auth/auth_nfua.new.$$ and renames it over auth/auth_nfua")

shutil.rmtree(work, ignore_errors=True)
sys.exit(t.finish())
