#!/usr/bin/env python3
"""The package's staged install (plan 3.1 step 8 / 3.2 lock screen, contract K1), no screen:

- `install.py --system --destdir DIR` (python3 -I -B, fresh HOME, as the ISO pipeline runs it):
  nfua_common.testing.stage's checks (exit 0, nothing in HOME, the real /usr, /etc and home install
  folders unchanged, the layout lint), the auth module built from source as an x86-64 ELF, the
  NFUA session's autostart entry, the PAM service file; no user switch-over, build script, C source,
  old-name saver, docs or git file in the package;
- the packaged copy (code under /usr/lib/nfua) never rebuilds its auth module and uses the
  package's PAM service; a checkout keeps xfce4-screensaver's service and the rebuild;
- the live USB session (`boot=casper`, stand-in /proc/cmdline through NFUA_SYSROOT): the staged
  `nfua-lockscreen --lock` and `--daemon` do nothing (exit 0), no lock runner, no daemon lock;
- this PC's user install is unchanged: install.py --status / --dry-run / --trial --dry-run /
  --undo --dry-run print the same as the last commit before the packaging mode (BASE), run in a
  throwaway HOME with no bus.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401  (first: finds the library)
from lockscreen import locker  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = "6511b86"          # the last commit before `install.py --system` (the user-install reference)
APPDIR = "/usr/lib/nfua/nfua-lockscreen"
t = Checks("nfua-lockscreen system stage")
SCRATCH = tempfile.mkdtemp(prefix="nfua-lockscreen-system-")


def staged_run():
    run = stage.run(os.path.join(ROOT, "install.py"))
    stage.check(t, run, arch="amd64",
                must=["/usr/bin/nfua-lockscreen", APPDIR + "/nfua-lockscreen", APPDIR + "/auth/auth_nfua",
                      APPDIR + "/ui/saver_nfua", APPDIR + "/ui/lockui.py", APPDIR + "/lockscreen/main.py",
                      "/etc/pam.d/nfua-lockscreen"],
                autostart=["nfua-lockscreen"])
    files = set(run.staged)
    for p in (APPDIR + "/install.py", APPDIR + "/build.sh", APPDIR + "/auth/auth_nfua.c",
              APPDIR + "/.git", APPDIR + "/pam/nfua-lockscreen"):
        t.ok(p not in files, "not in the package: %s" % p)
    t.eq(sorted(f for f in files if os.path.basename(f).startswith("saver_")), [APPDIR + "/ui/saver_nfua"],
         "of the saver modules only the one the lock runs")
    t.ok(not [f for f in files if "/tests/" in f or "/shots/" in f or "/docs/" in f or "/packaging/" in f
              or f.endswith(".md") or "auth_nfua.new" in f], "no tests, shots, docs, packaging or build leftovers")
    t.eq(sorted(f for f in files if not f.startswith(APPDIR + "/")),
         ["/etc/pam.d/nfua-lockscreen", "/etc/xdg/xdg-nfua/autostart/nfua-lockscreen.desktop",
          "/usr/bin/nfua-lockscreen"], "outside the code folder: only the wrapper, the autostart entry, the PAM file")
    with open(run.dest + APPDIR + "/auth/auth_nfua", "rb") as f:
        head = f.read(20)
    t.ok(head[:4] == b"\x7fELF" and head[18] == 62, "auth module: an x86-64 ELF built at package time")
    t.ok(os.access(run.dest + APPDIR + "/auth/auth_nfua", os.X_OK), "auth module executable")
    keys = {}
    with open(run.dest + "/etc/xdg/xdg-nfua/autostart/nfua-lockscreen.desktop") as f:
        for line in f:
            if "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                keys[k] = v
    t.eq((keys.get("Exec"), keys.get("OnlyShowIn"), keys.get("NoDisplay")),
         ("nfua-lockscreen --daemon", "XFCE;", "true"), "autostart: the daemon, OnlyShowIn=XFCE;, hidden")
    with open(run.dest + "/etc/pam.d/nfua-lockscreen") as f:
        pam = [ln.split() for ln in f if ln.strip() and not ln.startswith("#")]
    t.eq(pam, [["auth", "include", "common-auth"], ["account", "include", "common-account"]],
         "PAM service: the system's common auth and account stacks")
    with open(run.dest + "/usr/bin/nfua-lockscreen") as f:
        t.ok('exec /usr/bin/python3 %s/nfua-lockscreen "$@"' % APPDIR in f.read(), "wrapper runs the packaged script")
    return run


def packaged_rules():
    t.ok(locker.packaged("/usr/lib/nfua/nfua-lockscreen"), "code under /usr/lib/nfua = the packaged copy")
    t.ok(not locker.packaged(ROOT), "this checkout is not the packaged copy")
    t.ok(not locker.packaged("/usr/lib/nfuax/nfua-lockscreen"), "a look-alike folder is not")
    pam_dir = os.path.join(SCRATCH, "pam.d")
    os.makedirs(pam_dir)
    t.eq(locker.pam_service("/usr/lib/nfua/nfua-lockscreen", pam_dir), "xfce4-screensaver",
         "packaged copy without the package's PAM file: the old service")
    open(os.path.join(pam_dir, "nfua-lockscreen"), "w").close()
    t.eq(locker.pam_service("/usr/lib/nfua/nfua-lockscreen", pam_dir), "nfua-lockscreen",
         "packaged copy: the package's PAM service nfua-lockscreen")
    t.eq(locker.pam_service(ROOT, pam_dir), "xfce4-screensaver", "a checkout keeps xfce4-screensaver's service")
    t.eq(locker.PAM_SERVICE, "xfce4-screensaver", "this checkout's lock uses xfce4-screensaver's service (unchanged)")
    # ensure_built: the packaged copy never runs a build; a checkout still does (rebuild-if-stale)
    calls = []
    saved = (locker.ROOT, locker.AUTH, locker.subprocess.run)
    try:
        locker.subprocess.run = lambda *a, **k: calls.append(a[0]) or subprocess.CompletedProcess(a[0], 0)
        locker.ROOT, locker.AUTH = "/usr/lib/nfua/nfua-lockscreen", os.path.join(SCRATCH, "missing", "auth_nfua")
        why = locker.ensure_built()
        t.eq(calls, [], "packaged copy, module missing: no build is run")
        t.ok(why and "reinstall" in why, "packaged copy, module missing: the reason names the package", why)
        locker.ROOT = os.path.join(SCRATCH, "checkout")
        why = locker.ensure_built()
        t.ok(bool(calls) and calls[0][0].endswith("/build.sh") if os.access("/usr/bin/gcc", os.X_OK) else True,
             "a checkout with the module missing still runs build.sh", calls)
    finally:
        locker.ROOT, locker.AUTH, locker.subprocess.run = saved


def live_session(run):
    root = os.path.join(SCRATCH, "sysroot")
    os.makedirs(os.path.join(root, "proc"))
    with open(os.path.join(root, "proc", "cmdline"), "w") as f:
        f.write("BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash\n")
    home = os.path.join(SCRATCH, "home")
    rt = os.path.join(SCRATCH, "runtime")
    os.makedirs(home)
    os.makedirs(rt, mode=0o700)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": rt,
           "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
           "XDG_CACHE_HOME": home + "/.cache", "NFUA_SYSROOT": root,
           "PYTHONPATH": os.environ.get("NFUA_COMMON", ""),
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(SCRATCH, "no-bus"),
           "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(SCRATCH, "no-bus")}
    wrapper = run.dest + APPDIR + "/nfua-lockscreen"
    for cmd in ("--lock", "--daemon"):
        try:
            r = subprocess.run([sys.executable, wrapper, cmd], env=env, capture_output=True, text=True, timeout=20,
                               stdin=subprocess.DEVNULL)
            rc, err = r.returncode, r.stderr
        except subprocess.TimeoutExpired:
            rc, err = "timeout", "still running after 20 s"
        t.eq(rc, 0, "live session: %s exits 0" % cmd, err[-300:])
        t.ok("live session is never locked" in err, "live session: %s says why it does nothing" % cmd, err[-300:])
    leftovers = []
    for d, _dirs, names in os.walk(rt):
        leftovers += [n for n in names if "locker" in n or n.startswith("locked-")]
    t.eq(leftovers, [], "live session: no lock runner ran, no lock marker")
    st = os.path.join(home, ".local/state/nfua/lockscreen/state.json")
    t.ok(not os.path.exists(st), "live session: no lock state written")


REF = os.path.join(HERE, "data", "user-install-%s.json" % BASE)


def base_available():
    return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def collect(kind):
    """The user install's dry runs of BASE (kind "base", from git) or of this tree ("tree"), in a
    throwaway HOME with no bus: [[args, exit code, stdout]] and the files left in HOME."""
    d = os.path.join(SCRATCH, "user", "nfua-lockscreen")
    home, rt = os.path.join(SCRATCH, "uhome"), os.path.join(SCRATCH, "urt")
    for x in (os.path.dirname(d), home, rt):
        shutil.rmtree(x, ignore_errors=True)
    if kind == "base":
        os.makedirs(d)
        arc = subprocess.run(["git", "-C", ROOT, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", d], input=arc, check=True)
    else:                                 # this tree as it is (also the harness's export without .git)
        shutil.copytree(ROOT, d, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots", "auth_nfua",
                                                               "auth_nfua.new*"))
    os.makedirs(home)
    os.makedirs(rt, mode=0o700)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": rt,
           "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
           "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache",
           "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "NFUA_COMMON_RESTART_TEST": "/dev/null",
           "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(SCRATCH, "no-bus"),
           "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(SCRATCH, "no-bus")}
    rows = []
    for args in (["--status"], ["--dry-run"], ["--force", "--dry-run"], ["--trial", "--dry-run"],
                 ["--undo", "--dry-run"], ["--bogus"]):
        r = subprocess.run([sys.executable, "-B", os.path.join(d, "install.py")] + args, env=env, capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL)
        rows.append([args, r.returncode, r.stdout.replace(os.path.dirname(d), "<apps>").replace(home, "<home>")])
    files = []
    for dd, _x, names in os.walk(home):
        files += [os.path.relpath(os.path.join(dd, n), home) for n in names]
    return {"base": BASE, "rows": rows, "home_files": sorted(files)}


def user_install_unchanged():
    """This tree's user install against BASE's (the last commit before the packaging mode): the same
    exit codes, output and HOME files. BASE's output is stored in tests/data (the harness runs an
    export without git history); where git has BASE, it is also run again and must equal the file."""
    with open(REF) as f:
        ref = json.load(f)
    if base_available():
        t.eq(collect("base"), ref, "the stored reference is what %s prints (run again from git)" % BASE)
    now = collect("tree")
    for (args, rc, so), (_a, rc2, so2) in zip(ref["rows"], now["rows"]):
        t.eq((rc2, so2), (rc, so), "user install %s: same exit code and output as %s" % (" ".join(args), BASE), so2[-400:])
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every reference run made")
    t.eq(now["home_files"], ref["home_files"], "user install dry runs: the same files in the throwaway HOME as %s" % BASE)


if sys.argv[1:] == ["--record"]:          # the reference from BASE (needs the git history)
    os.makedirs(os.path.dirname(REF), exist_ok=True)
    with open(REF, "w") as f:
        json.dump(collect("base"), f, indent=1, sort_keys=True)
        f.write("\n")
    shutil.rmtree(SCRATCH, ignore_errors=True)
    print("recorded", REF)
    sys.exit(0)


try:
    run = staged_run()
    packaged_rules()
    live_session(run)
    run.cleanup()
    user_install_unchanged()
finally:
    shutil.rmtree(SCRATCH, ignore_errors=True)
sys.exit(t.finish())
