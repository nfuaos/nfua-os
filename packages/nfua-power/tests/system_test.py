"""The package (plan 3.2 power, decision Q6; contract K1), inside nfua_hidden with the stand-in logind:

- `install.py --system --destdir DIR` (python3 -I -B, fresh HOME, as the ISO pipeline runs it):
  nfua_common.testing.stage's checks (exit 0, nothing in HOME, the real /usr, /etc and home install
  folders unchanged, the layout lint); code without install.py / tests; wrapper, menu entry, icons;
  the user unit (Restart=always, RestartSec=1, no start limit, not enabled, no guard, exit 3 = X
  session ended is not restarted); the Xsession.d hook and the NFUA autostart entry;
- the hook, sourced under `set -e` as /etc/X11/Xsession does: starts the unit without blocking in
  the NFUA session only, never fails the sign-in (a failing or missing systemctl);
- the packaged `--start` / `--restart` = `systemctl --user start|restart nfua-power.service`
  (stand-in systemctl), then waits for the inhibitor; a refused start is exit 1 with the reason;
- the live USB session (stand-in /proc/cmdline through NFUA_SYSROOT): no idle sleep (a "minute" is
  0.4 s, sleep after 2 minutes: no Suspend), the display time still applies;
- this PC's user install is unchanged: `install.py --dry-run` and `--status` print what the last
  commit before the packaging mode (BASE) printed (stored in tests/data; re-run from git when the
  history is there).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import common as c
from common import cli, wait

import power

BASE = "5fd0c4c"
APPDIR = "/usr/lib/nfua/nfua-power"
REF = os.path.join(c.TESTS, "data", "user-install-%s.json" % BASE)
t = c.Checks("system")
SCRATCH = tempfile.mkdtemp(prefix="nfua-power-system-", dir=c.W)


def staged():
    from nfua_common.testing import stage
    run = stage.run(os.path.join(c.ROOT, "install.py"))
    stage.check(t, run, arch="all", must=["/usr/bin/nfua-power", APPDIR + "/run.py", APPDIR + "/daemon.py",
                                          APPDIR + "/icons/app/cp-power_48.png", APPDIR + "/assets/slots.json",
                                          "/usr/share/applications/nfua-power.desktop",
                                          "/usr/share/icons/hicolor/48x48/apps/nfua-power.png",
                                          "/usr/lib/systemd/user/nfua-power.service",
                                          "/etc/X11/Xsession.d/96nfua-power"],
                autostart=["nfua-power"])
    files = set(run.staged)
    t.ok(APPDIR + "/install.py" not in files and not [f for f in files if "/tests/" in f or f.endswith(".md")],
         "no install.py, tests or docs in the package")
    t.ok(not [f for f in files if "/systemd/user/" in f and (".wants/" in f or ".requires/" in f)], "the unit is not enabled")
    unit = {}
    with open(run.dest + "/usr/lib/systemd/user/nfua-power.service") as f:
        sec = None
        for line in f:
            line = line.strip()
            if line.startswith("["):
                sec = line
                unit.setdefault(sec, {})
            elif "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                unit[sec][k] = v
    svc = unit.get("[Service]", {})
    t.eq((svc.get("ExecStart"), svc.get("Restart"), svc.get("RestartSec")),
         ("/usr/bin/nfua-power --daemon", "always", "1"), "unit: the handler, Restart=always, back within 1 s (Q6)")
    t.eq(unit.get("[Unit]", {}).get("StartLimitIntervalSec"), "0", "unit: no start limit (never left without a handler)")
    t.eq(svc.get("RestartPreventExitStatus"), "3", "unit: exit 3 (its X session ended) is not restarted")
    with open(os.path.join(c.ROOT, "daemon.py")) as f:
        t.ok("self.exit_code = 3" in f.read().split("def x_lost", 1)[1].split("def ", 1)[0],
             "exit 3 is the handler's 'X connection lost'")
    t.ok("ExecStopPost" not in svc and "[Install]" not in unit, "unit: no guard (no xfce4-power-manager), no [Install]")
    auto = {}
    with open(run.dest + "/etc/xdg/xdg-nfua/autostart/nfua-power.desktop") as f:
        auto = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    t.eq((auto.get("Exec"), auto.get("OnlyShowIn")), ("nfua-power --start", "XFCE;"), "autostart: nfua-power --start, NFUA session")
    return run


def hook(run):
    path = run.dest + "/etc/X11/Xsession.d/96nfua-power"
    r = subprocess.run(["sh", "-n", path], capture_output=True, text=True)
    t.eq(r.returncode, 0, "hook: valid sh", r.stderr)
    t.ok(os.path.basename(path) > "95dbus_update-activation-env" and os.path.basename(path) < "99x11-common_start",
         "hook: after the user manager gets the session's environment, before the session starts")
    bin_ = os.path.join(SCRATCH, "hookbin")
    os.makedirs(bin_)
    rec = os.path.join(SCRATCH, "systemctl.calls")
    for rc in (0, 1):
        with open(os.path.join(bin_, "systemctl"), "w") as f:
            f.write("#!/bin/sh\necho \"$*\" >> %s\nexit %d\n" % (rec, rc))
        os.chmod(os.path.join(bin_, "systemctl"), 0o755)
        for session, want in (("nfua", ["--user --no-block start nfua-power.service"]), ("xfce", []), ("", [])):
            open(rec, "w").close()
            r = subprocess.run(["sh", "-c", 'set -e; DESKTOP_SESSION="$1"; . "$2"; echo reached', "sh", session, path],
                               capture_output=True, text=True, env={"PATH": bin_ + ":/usr/bin:/bin"}, timeout=20)
            t.ok(r.returncode == 0 and r.stdout.strip() == "reached",
                 "hook (systemctl exit %d, session %r): sourced under set -e, the sign-in goes on" % (rc, session), r.stderr)
            t.eq(c.read(rec).splitlines(), want, "hook (systemctl exit %d, session %r): %s" % (
                rc, session, "starts the unit without waiting" if want else "starts nothing"))
    r = subprocess.run(["/bin/sh", "-c", 'set -e; DESKTOP_SESSION=nfua; . "$1"; echo reached', "sh", path],
                       capture_output=True, text=True, env={"PATH": os.path.join(SCRATCH, "nothing")}, timeout=20)
    t.ok(r.returncode == 0 and r.stdout.strip() == "reached", "hook: no systemctl at all: the sign-in goes on", r.stderr)


def packaged_start():
    t.ok(power.packaged("/usr/lib/nfua/nfua-power"), "code under /usr/lib/nfua = the packaged copy")
    t.ok(not power.packaged("/usr/lib/nfuax/nfua-power"), "a look-alike folder is not")
    bin_ = os.path.join(SCRATCH, "startbin")
    os.makedirs(bin_)
    rec = os.path.join(SCRATCH, "start.calls")
    log = os.path.join(c.W, "packaged-daemon.log")
    run = " ".join(c.RUN)
    for verb in ("start", "restart"):
        with open(os.path.join(bin_, "systemctl"), "w") as f:    # stand-in: records, then starts the handler
            f.write("#!/bin/sh\necho \"$*\" >> %s\n%s --daemon >/dev/null 2>>%s </dev/null &\nexit 0\n" % (rec, run, log))
        os.chmod(os.path.join(bin_, "systemctl"), 0o755)
        open(rec, "w").close()
        env = {"NFUA_POWER_TEST_PACKAGED": "1", "PATH": bin_ + ":" + os.environ["PATH"]}
        rc, out, err = cli("--" + verb, env=env)
        t.eq(rc, 0, "packaged --%s: exit 0" % verb, err)
        t.eq(c.read(rec).splitlines(), ["--user %s nfua-power.service" % verb],
             "packaged --%s: systemctl --user %s nfua-power.service (the package's unit)" % (verb, verb))
        try:
            pid = json.loads(out).get("pid")
        except ValueError:
            pid = None
        t.ok(pid and power.keys_holder(power.inhibitors(), power.WHO) == pid, "packaged --%s: the handler holds the keys" % verb)
        if pid:
            cli("--quit")
            wait(lambda: not power.keys_holder(power.inhibitors(), power.WHO), 5)
    with open(os.path.join(bin_, "systemctl"), "w") as f:
        f.write("#!/bin/sh\necho 'Unit nfua-power.service not found.' >&2\nexit 5\n")
    rc, out, err = cli("--start", env={"NFUA_POWER_TEST_PACKAGED": "1", "PATH": bin_ + ":" + os.environ["PATH"]})
    t.ok(rc == 1 and "not found" in err, "packaged --start, unit refused: exit 1 with systemctl's reason", (rc, err))


def live_session():
    c.clear_calls()
    root = os.path.join(SCRATCH, "sysroot")
    os.makedirs(os.path.join(root, "proc"))
    with open(os.path.join(root, "proc", "cmdline"), "w") as f:
        f.write("BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash\n")
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    d = c.daemon(env={"NFUA_POWER_MINUTE": "0.4", "NFUA_SYSROOT": root}, log="live-daemon.log")
    lg = len(c.read(c.LOGIND))
    rc, _o, err = cli("--set", "sleep_after=2", "display_off=1", "display_method=dpms")
    t.eq(rc, 0, "live: sleep after 2 minutes, display off after 1 (DPMS)", err)
    st = wait(lambda: (lambda s: s if s.get("settings", {}).get("sleep_after") == 2 else None)(c.status()), 3) or {}
    t.eq(st.get("live_session"), True, "live: --status live_session true")
    t.eq((st.get("idle_limits") or {}).get("sleep"), 0, "live: no idle sleep time armed", st.get("idle_limits"))
    t.eq((st.get("idle_limits") or {}).get("display"), 0, "live: no idle display-off time armed", st.get("idle_limits"))
    time.sleep(2.0)
    t.ok("Suspend" not in c.read(c.LOGIND)[lg:], "live: no Suspend after 2.0 s idle (0.8 s would sleep)")
    t.ok("xset s off -dpms" in c.calls() and not any(x.startswith("xset s off +dpms") for x in c.calls()),
         "live: display stays on (DPMS off)", c.calls())
    cli("--set", "sleep_after=0", "display_off=0", "display_method=brightness")
    c.stop(d)


def collect(src):
    """--dry-run and --status of the user install in SRC against a fresh stand-in logind."""
    c.stop_all()
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    rows = []
    for args in (["--dry-run"], ["--status"], ["--bogus"]):
        r = subprocess.run([sys.executable, "-B", os.path.join(src, "install.py")] + args, capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
        out = r.stdout.replace(src, "<src>").replace(c.W, "<W>").replace(os.environ.get("HOME", "/nonexistent"), "<home>")
        rows.append([args, r.returncode, out])
    c.stop_all()
    return {"base": BASE, "rows": rows}


def tree_copy(kind):
    d = os.path.join(SCRATCH, "src")
    shutil.rmtree(d, ignore_errors=True)
    if kind == "base":
        os.makedirs(d)
        arc = subprocess.run(["git", "-C", c.ROOT, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", d], input=arc, check=True)
    else:
        shutil.copytree(c.ROOT, d, ignore=shutil.ignore_patterns("__pycache__", ".git", "shots"))
    return d


def base_available():
    return subprocess.run(["git", "-C", c.ROOT, "cat-file", "-e", BASE + "^{commit}"], capture_output=True).returncode == 0


def user_install_unchanged():
    with open(REF) as f:
        ref = json.load(f)
    if base_available():
        t.eq(collect(tree_copy("base")), ref, "the stored reference is what %s prints (run again from git)" % BASE)
    now = collect(tree_copy("tree"))
    for (args, rc, so), (_a, rc2, so2) in zip(ref["rows"], now["rows"]):
        if args == ["--bogus"]:           # the usage text (the module text) names the packaging mode now
            t.eq(rc2, rc, "user install --bogus: the same exit code as %s" % BASE)
            continue
        t.eq((rc2, so2), (rc, so), "user install %s: the same exit code and output as %s" % (" ".join(args), BASE), so2[-400:])
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every reference run made")


if sys.argv[1:] == ["--record"]:          # the reference from BASE (needs the git history)
    try:
        os.makedirs(os.path.dirname(REF), exist_ok=True)
        with open(REF, "w") as f:
            json.dump(collect(tree_copy("base")), f, indent=1, sort_keys=True)
            f.write("\n")
        print("recorded", REF)
    finally:
        c.stop_all()
        shutil.rmtree(SCRATCH, ignore_errors=True)
    sys.exit(0)

try:
    run = staged()
    hook(run)
    run.cleanup()
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    packaged_start()
    c.stop_all()
    live_session()
    c.stop_all()
    user_install_unchanged()
finally:
    c.stop_all()
    shutil.rmtree(SCRATCH, ignore_errors=True)
t.finish()
