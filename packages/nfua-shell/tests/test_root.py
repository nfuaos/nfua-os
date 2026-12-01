#!/usr/bin/env python3
"""No root for tests: the sudo shim (allow-list by profile), run_suite's refusal report, apps.toml
`root`, and the doctor's scan of sudo records (stand-in records). Nothing here runs as root: every
refused call goes to the shim only, and the allowed one is never executed (allow-list checked alone)."""
import json, os, shutil, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % (detail,) if not ok else ""))


A = S._allow_module()
H = os.path.expanduser("~")
check("read: smartctl of a by-id disk", A.allowed(["smartctl", "-j", "-n", "standby", "-i", "-H", "-A", "/dev/disk/by-id/ata-X"], {"read"}))
check("read: dmidecode -t 17", A.allowed(["/usr/sbin/dmidecode", "-t", "17"], {"read"}))
check("read: journalctl reads, but not --vacuum", A.allowed(["journalctl", "-b"], {"read"}) and
      not A.allowed(["journalctl", "--vacuum-size=1M"], {"read"}))
check("read: cat of lightdm logs only", A.allowed(["cat", "/var/log/lightdm/lightdm.log"], {"read"}) and
      not A.allowed(["cat", "/etc/shadow"], {"read"}))
check("no profile: nothing at all", not A.allowed(["dmidecode", "-t", "17"], set()))
check("rm is never allowed, whatever the profile", not A.allowed(["/usr/bin/rm", "-f", "/usr/local/libexec/x"], set(A.PROFILES)))
check("no profile allows a mount (tests never use real sudo to change anything)",
      not A.allowed(["mount", "-t", "tmpfs", "-o", "size=1m", "tmpfs", "/tmp/w10x/full"], set(A.PROFILES) | {"tmpfs"}, w="/tmp/w10x"))
me = os.getpid()
me = os.getpid()
for prof in [set(), {"read"}, set(A.PROFILES), {"read", "tmpfs", "gdb", "taskmgr"}]:
    check("profiles %s: a mount, a gdb attach and a kill are refused" % (sorted(prof) or "none"),
          not A.allowed(["mount", "-t", "tmpfs", "-o", "size=1m", "tmpfs", "/tmp/w10x/full"], prof, w="/tmp/w10x", ancestor=me)
          and not A.allowed(["gdb", "-batch", "-p", str(me)], prof, ancestor=me)
          and not A.allowed(["kill", "-9", str(me)], prof, ancestor=me)
          and not A.allowed(["chown", "1000", "/tmp/w10x/a"], prof, w="/tmp/w10x"))
check("only the read profile is left", A.PROFILES == ("read",), A.PROFILES)
check("doctor's form check of past calls: kill <pid> is no longer allowed", not A.allowed(["kill", "123"], {"taskmgr"}, check_pids=False))

# a stand-in suite that tries sudo: refused by the shim, reported, the suite is not ok
work = tempfile.mkdtemp(prefix="w10shell-root-")
try:
    app = {"id": "standin", "path": work}
    env = {"PATH": "/usr/bin:/bin", "HOME": work}
    target = os.path.join(work, "keep-me")
    open(target, "w").close()
    r = S.run_suite(app, {"name": "root", "timeout": 60, "cmd":
                          "sudo -n rm -f %s; echo \"marker=$W10_TEST_NO_ROOT\"; echo '2 passed, 0 failed'" % target},
                    work, env=env)
    log = open(r["log"]).read()
    check("a suite's `sudo -n rm` goes to the shim and is refused (exit 1, stderr line)", "test-sudo: refused" in log, log[-300:])
    check("the file stays", os.path.exists(target))
    check("the suite is not ok, though its checks passed", not r["ok"] and r["failed"] == 0 and r["root_refused"], r.get("root_refused"))
    check("the refusal names the command", r["root_refused"] and r["root_refused"][0]["argv"][-3:] == ["rm", "-f", target], r.get("root_refused"))
    check("the suite sees W10_TEST_NO_ROOT=1 (installers refuse on it)", "marker=1" in log, log[-200:])
    r3 = S.run_suite(app, {"name": "skips", "timeout": 60, "root_refused_ok": ["^mount -t tmpfs "], "cmd":
                           "sudo -n mount -t tmpfs -o size=64k tmpfs %s/full || echo '  (skipped: no sudo)'; echo '1 passed, 0 failed'" % work},
                     work, env=env)
    check("a refusal the suite expects (root_refused_ok) is recorded but not a failure",
          r3["ok"] and r3["root_refused_ok"] == 1 and not r3["root_refused"], (r3["ok"], r3.get("root_refused_ok"), r3.get("root_refused")))
    r2 = S.run_suite(app, {"name": "noroot", "timeout": 60, "cmd": "echo '1 passed, 0 failed'"}, work, env=env)
    check("a suite without sudo stays ok", r2["ok"] and not r2["root_refused"], r2.get("root_refused"))
    check("every suite gets its root log, empty when it made no root call",
          os.path.exists(os.path.join(work, "standin-noroot.root.log")) and os.path.getsize(os.path.join(work, "standin-noroot.root.log")) == 0)
    rec = [json.loads(l) for l in open(os.path.join(work, "standin-root.root.log"))]
    check("the refused call is recorded with allowed: false", rec and rec[0]["allowed"] is False, rec)
finally:
    shutil.rmtree(work, ignore_errors=True)

# inside the library's hidden session the shim stays first (library 0.1.27+; skipped before)
LIB = os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or next(
    (p for p in (os.path.join(S.ROOT, "nfua-common"), os.path.join(S.ROOT, "win10common")) if os.path.isdir(p)),
    os.path.join(S.ROOT, "nfua-common"))
tdir = os.path.join(LIB, "nfua_common", "testing")
keeps = os.path.isdir(tdir) and any(("NFUA_TEST_SUDO_SHIM" in t or "W10_TEST_SUDO_SHIM" in t) for t in
                                    (open(os.path.join(tdir, f), errors="replace").read()
                                     for f in os.listdir(tdir) if f.endswith((".py", ".sh"))))
if keeps:
    work = tempfile.mkdtemp(prefix="w10shell-root-")
    try:
        log = os.path.join(work, "root.log")
        env = dict(os.environ, NFUA_TEST_SUDO_SHIM=S.SUDO_SHIM, NFUA_TEST_ROOT_LOG=log, NFUA_TEST_ROOT="",
                   W10_TEST_SUDO_SHIM=S.SUDO_SHIM, W10_TEST_ROOT_LOG=log, W10_TEST_ROOT="", NFUA_COMMON=LIB, WIN10COMMON=LIB)
        r = subprocess.run(["bash", "-c", '. "$NFUA_COMMON/nfua_common/testing/hidden.sh" && nfua_hidden --app nfua-shell-rootcheck '
                            '--no-wm --timeout 60 -- bash -c \'echo "which=$(command -v sudo)"; sudo -n id; echo "rc=$?"\''],
                           env=env, capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
        check("in a hidden session `sudo` is the shim, first on PATH", "which=%s/sudo" % S.SUDO_SHIM in out, out[-300:])
        check("and `sudo -n id` there is refused and recorded", "rc=1" in out and os.path.exists(log) and '"id"' in open(log).read(), out[-300:])
    finally:
        shutil.rmtree(work, ignore_errors=True)
else:
    print("NOT TESTED the shim inside a hidden session: the library at %s does not keep it yet (0.1.27)" % LIB)

# the doctor: sudo records of this boot (stand-ins)
C = S.ROOT = "/nonexistent/apps"       # a stand-in apps folder (see test_crashes.py)
recs = [{"time": 1794836000, "pwd": S.CACHE + "/committed-77/projects/win10foo", "command": "/usr/bin/rm -rf /var/lib/win10foo"},
        {"time": 1794836001, "pwd": C + "/win10bar/tests", "command": "/usr/sbin/dmidecode -t 17"},
        {"time": 1794836002, "pwd": C + "/win10bar", "command": "/usr/bin/apt update"},
        {"time": 1794836003, "pwd": H + "/.cache/win10baz-test/run-1/home", "command": "/usr/bin/tee /etc/x"},
        {"time": 1794836004, "pwd": S.CACHE + "/committed-9/projects/win10devmgr", "command": "/usr/bin/rm -f /usr/local/libexec/win10devmgr/win10devmgr-helper"}]
found, known = S.root_calls_of_tests(recs)
text = " | ".join(found)
check("doctor: a test's rm of root files is a problem", "rm -rf /var/lib/win10foo" in text, found)
check("doctor: an allow-listed read from a tests folder is fine", "dmidecode" not in text, found)
check("doctor: a call outside test folders is not judged here", "apt update" not in text, found)
check("doctor: a test HOME counts as a test folder", "/etc/x" in text, found)
check("doctor: the devmgr incident of 2026-11-16 is known (listed, not counted)", any("win10devmgr-helper" in k for k in known) or
      not any("win10devmgr-helper" in f for f in found), (found, known))
counts = S.root_calls_of_tests.allowed_counts
check("doctor: allow-listed calls are counted per project (information)", counts.get(("win10bar", "dmidecode")) == 1, counts)
recs2 = [{"time": 1794809973, "pwd": C + "/win10taskmgr/tests", "command": "/usr/bin/chown 1000 /tmp/claude-1000/x/scratchpad/perf-details.data"},
         {"time": 1794834148, "pwd": C + "/win10sysprop/tests/fixtures", "command": "/usr/bin/sed -n 293,317p /boot/grub/grub.cfg"}]
found, known = S.root_calls_of_tests(recs2)
check("doctor: the by-hand calls of 2026-11-16 are known, not problems", not found and len(known) == 2, (found, known))
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
