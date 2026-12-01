"""Test helpers: PASS / FAIL lines, a private folder per test file, install.py runs in a fenced environment
(fake HOME, fake sysfs, fake root, a sudo stand-in that only records a call: it must never be called)."""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(REPO), "nfua-common")
for p in (REPO, LIB, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

PASSED = [0]
FAILED = [0]


def check(ok, label, detail=""):
    if ok:
        PASSED[0] += 1
        print("PASS " + label)
    else:
        FAILED[0] += 1
        print("FAIL %s%s" % (label, "  (%s)" % str(detail)[:600] if detail else ""))
    return ok


def summary():
    print("%d passed, %d failed" % (PASSED[0], FAILED[0]))
    return 1 if FAILED[0] else 0


def workdir(name):
    base = os.environ.get("NFUA_HWSETUP_TEST_TMP") or tempfile.gettempdir()
    d = tempfile.mkdtemp(prefix="nfua-hwsetup-%s-" % name, dir=base)
    if not d.startswith(os.path.realpath(base)) and not d.startswith(base):
        raise SystemExit("workdir outside its base")
    atexit.register(lambda: shutil.rmtree(d, ignore_errors=True) if os.path.basename(d).startswith("nfua-hwsetup-")
                    else None)
    return d


def sudo_standin(d):
    """A folder with a `sudo` that records the call in <d>/sudo-called and fails."""
    b = os.path.join(d, "bin")
    os.makedirs(b, exist_ok=True)
    p = os.path.join(b, "sudo")
    with open(p, "w") as f:
        f.write("#!/bin/sh\necho \"$@\" >> '%s/sudo-called'\nexit 1\n" % d)
    os.chmod(p, 0o755)
    return b


def env_for(d, sysroot=None, fake=None, extra=None, drop=()):
    home = os.path.join(d, "home")
    os.makedirs(home, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("XDG_CONFIG_HOME", "XDG_DATA_HOME", "NFUA_SYSROOT", "NFUA_GPU_ROOT", "NFUA_HWSETUP_ROOT",
                                "CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    env.update(HOME=home, NFUA_COMMON=LIB, PATH=sudo_standin(d) + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
               NFUA_COMMON_INSTALL_FENCE=d)
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    if sysroot:
        env["NFUA_SYSROOT"] = sysroot
    if fake:
        env["NFUA_HWSETUP_ROOT"] = fake
    for k in drop:
        env.pop(k, None)
    env.update(extra or {})
    return env


def run(args, env, cwd=None):
    r = subprocess.run([sys.executable, os.path.join(REPO, "install.py")] + list(args), env=env, cwd=cwd or REPO,
                       capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def read(p, mode="r"):
    try:
        with open(p, mode) as f:
            return f.read()
    except OSError:
        return None


def root_runner(d):
    """A stand-in for root ($NFUA_HWSETUP_ROOT_RUNNER, fake roots only): logs every step to $RUNNER_LOG;
    `exists PATH` sees through the locked (mode 000 here, root's 700 for real) backup folder $RUNNER_LOCKED;
    a step whose words contain a line of $RUNNER_FAIL fails."""
    p = os.path.join(d, "root-runner")
    with open(p, "w") as f:
        f.write("""#!/bin/sh
echo "$*" >> "$RUNNER_LOG"
if [ "$1" = exists ]; then
    [ -n "$RUNNER_LOCKED" ] && chmod 700 "$RUNNER_LOCKED"
    if [ -e "$2" ] || [ -L "$2" ]; then rc=0; else rc=1; fi
    [ -n "$RUNNER_LOCKED" ] && chmod 000 "$RUNNER_LOCKED"
    exit $rc
fi
if [ -f "$RUNNER_FAIL" ]; then
    while IFS= read -r pat; do
        case "$*" in *"$pat"*) exit 1 ;; esac
    done < "$RUNNER_FAIL"
fi
exit 0
""")
    os.chmod(p, 0o755)
    return p


def runner_env(d, env, runner, fail=(), locked=""):
    """ENV with the stand-in for root RUNNER; its log and fail list in D."""
    with open(os.path.join(d, "runner-fail"), "w") as f:
        f.write("".join(x + "\n" for x in fail))
    return dict(env, NFUA_HWSETUP_ROOT_RUNNER=runner, RUNNER_LOG=os.path.join(d, "runner-log"),
                RUNNER_FAIL=os.path.join(d, "runner-fail"), RUNNER_LOCKED=locked)
