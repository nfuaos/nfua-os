"""install.py in the sandbox HOME, with the stand-in xfce4-power-manager and logind:
switch-over, exact undo, and the back-out when a check fails."""
import os
import subprocess
import sys
import time

import common as c
from common import wait

import power
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("power_install", os.path.join(c.ROOT, "install.py"))
install_mod = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(install_mod)
from nfua_common import legacy

INSTALL = [sys.executable, os.path.join(c.ROOT, "install.py")]
HOME = os.environ["HOME"]
os.environ["NFUA_COMMON_INSTALL_FENCE"] = HOME
AUTO = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "autostart")
XF_ENTRY = os.path.join(AUTO, "xfce4-power-manager.desktop")
OURS = os.path.join(AUTO, power.APP + ".desktop")
OLD_OURS = os.path.join(AUTO, power.OLD + ".desktop")
LAUNCHER = os.path.join(HOME, ".local", "bin", power.APP)
OLD_LAUNCHER = os.path.join(HOME, ".local", "bin", power.OLD)
APPS = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "applications")
RESTART_LOG = legacy.getenv("NFUA_COMMON_RESTART_TEST")
HERE_RUN = os.path.join(os.path.dirname(os.path.realpath(c.ROOT + "/run.py")), "run.py")


def run(*args, env=None):
    r = subprocess.run(INSTALL + list(args), capture_output=True, text=True, timeout=90,
                       env=dict(os.environ, **(env or {})))
    with open(os.path.join(c.W, "install-out.txt"), "a") as f:
        f.write("=== install.py %s -> %d\n%s%s" % (" ".join(args), r.returncode, r.stdout, r.stderr))
    return r.returncode, r.stdout + r.stderr


def start_xfpm():
    p = subprocess.Popen([os.path.join(c.TESTS, "bin", "xfce4-power-manager")])
    c.procs.append(p)
    wait(lambda: power.keys_holder(power.inhibitors(), power.XFPM) == p.pid, 5)
    return p


def handler_pid():
    return power.keys_holder(power.inhibitors(), power.WHO_NAMES)


t = c.Checks("install")
try:
    c.logind()
    xf = start_xfpm()
    t.ok(power.keys_holder(power.inhibitors(), power.XFPM) == xf.pid, "before: xfpm stand-in holds the keys")

    # dry run changes nothing
    rc, out = run("--dry-run")
    t.eq(rc, 0, "--dry-run", out)
    t.ok(not os.path.exists(LAUNCHER) and not handler_pid() and xf.poll() is None, "--dry-run changed nothing")

    # a check fails (no power-button device on this screen): everything backed out
    rc, out = run(env={"NFUA_POWER_KEY_DEVICES": "no such device"})
    t.eq(rc, 1, "no button device: install refuses", out)
    t.ok("FAILED" in out and "nothing changed" in out, "says it backed out", out)
    t.eq(xf.poll(), None, "xfpm left running")
    t.ok(wait(lambda: not handler_pid(), 3), "handler stopped again")
    t.ok(not os.path.exists(LAUNCHER) and not os.path.exists(XF_ENTRY), "no file left", os.listdir(HOME))
    t.ok(power.keys_holder(power.inhibitors(), power.XFPM) == xf.pid, "xfpm still holds the keys")

    # an existing user entry for xfpm (with own content) must come back byte for byte
    os.makedirs(AUTO, exist_ok=True)
    before = "[Desktop Entry]\nName=Power Manager (mine)\nExec=xfce4-power-manager\nX-Mine=1\n"
    with open(XF_ENTRY, "w") as f:
        f.write(before)

    # the switch-over
    rc, out = run()
    t.eq(rc, 0, "install", out)
    pid = handler_pid()
    t.ok(bool(pid), "handler holds the keys after install")
    t.ok(wait(lambda: xf.poll() is not None, 3), "xfpm stand-in stopped by pid")
    t.ok(not power.keys_holder(power.inhibitors(), power.XFPM), "xfpm's inhibitor gone")
    t.ok("Hidden=true" in c.read(XF_ENTRY), "xfpm login entry hidden")
    t.ok("Exec=nfua-power --start" in c.read(OURS), "our login entry (new name)")
    t.ok(not os.path.exists(OLD_OURS), "no login entry under the old name")
    t.ok(os.access(LAUNCHER, os.X_OK), "launcher installed")
    t.ok("NoDisplay" not in c.read(os.path.join(APPS, "nfua-power.desktop")), "menu entry nfua-power.desktop")
    # no old name is created any more (rename wave 2c): no old command, launcher id or icon
    _old_icons = [z for z in (16, 22, 24, 32, 48, 64, 96, 128, 256) if os.path.exists(os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "icons", "hicolor", "%dx%d" % (z, z),
        "apps", power.OLD + ".png"))]
    t.ok(not os.path.lexists(OLD_LAUNCHER) and not os.path.exists(os.path.join(APPS, power.OLD + ".desktop"))
         and not _old_icons, "no old-name command, launcher or icon installed", _old_icons)
    t.eq(install_mod.KEPT_OLD, {}, "still creates: nothing (KEPT_OLD empty)")
    # the app icon: the user's Control Panel picture cp-power (icons/app), byte for byte in every hicolor size
    _share = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    for z in (16, 22, 24, 32, 48, 64, 96, 128, 256):
        got = os.path.join(_share, "icons", "hicolor", "%dx%d" % (z, z), "apps", "nfua-power.png")
        want = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "icons", "app", "cp-power_%d.png" % z)
        t.ok(os.path.isfile(got) and open(got, "rb").read() == open(want, "rb").read(), "icon %d px = the set's cp-power_%d.png" % (z, z))
    calls = c.read(RESTART_LOG)
    t.ok('"unit": "nfua-power"' in calls and "ExecStopPost=" in calls and "--guard" in calls,
         "unit nfua-power recorded with the guard as ExecStopPost", calls[-600:])
    t.ok('"description": "Power button handler"' in calls, "plain description Power button handler")
    t.ok('"op": "stop", "unit": "%s"' % power.OLD in calls.replace('"unit": "%s.service"' % power.OLD, '"unit": "%s"' % power.OLD),
         "the old unit name is stopped first", calls[-800:])
    t.ok("Restart=on-failure" in calls, "unit restarts on a crash")
    rc, out = run("--status")
    t.ok(rc == 0 and '"power_key_handled_by": "nfua-power"' in out, "--status after install", out)
    # the button works through the installed handler
    c.clear_calls()
    time.sleep(1.1)
    c.key("XF86PowerOff")
    t.ok(wait(lambda: "nfua-taskbar --shutdown-dialog" in c.calls(), 3), "power key -> Shut Down box after install")
    # install twice: harmless
    rc, out = run()
    t.eq(rc, 0, "second install", out)
    t.eq(handler_pid(), pid, "same handler")

    # after a home rename the launcher's path differs from the recorded one: --files rewrites
    # only our files and touches no process, unit or inhibitor
    with open(LAUNCHER, "w") as f:
        f.write('#!/bin/sh\nexec /usr/bin/python3 /home/oldname/Claude/oldfolder/run.py "$@"\n')
    rc, out = run("--status")
    t.ok('"%s": "changed"' % LAUNCHER in out, "launcher from an old home: --status says changed", out)
    units_before = c.read(RESTART_LOG)
    logind_before = c.read(c.LOGIND)
    rc, out = run("--files")
    t.eq(rc, 0, "--files", out)
    t.ok("changed -> installed" in out and "not touched" in out, "--files reports what it rewrote", out)
    t.ok(HERE_RUN in c.read(LAUNCHER) and "/home/oldname" not in c.read(LAUNCHER), "launcher has today's path")
    rc, out = run("--status")
    t.ok('"changed"' not in out and '"missing"' not in out, "--status: everything installed again", out)
    t.eq(handler_pid(), pid, "--files: same handler pid")
    t.eq(c.read(RESTART_LOG), units_before, "--files: no unit started or stopped")
    t.eq(c.read(c.LOGIND)[len(logind_before):].count("inhibit "), 0, "--files: no new inhibitor taken")
    t.eq(power.xfpm_pids(), [], "--files: xfce4-power-manager not started")
    t.ok("Hidden=true" in c.read(XF_ENTRY) and "Exec=nfua-power --start" in c.read(OURS), "login entries kept")

    # undo: xfpm first, then our handler goes, files exactly back
    rc, out = run("--undo")
    t.eq(rc, 0, "undo", out)
    t.ok(power.keys_holder(power.inhibitors(), power.XFPM), "after undo: xfpm holds the keys")
    t.ok(wait(lambda: not handler_pid(), 3), "after undo: handler gone")
    t.eq(c.read(XF_ENTRY), before, "user's xfpm entry restored byte for byte")
    t.ok(not os.path.exists(OURS) and not os.path.exists(LAUNCHER) and not os.path.exists(OLD_LAUNCHER),
         "our files removed (also the refreshed ones)")
    t.ok(power.keys_holders(power.inhibitors()), "the power key was held at every check")
    rc, out = run("--undo")
    t.eq(rc, 0, "undo twice: harmless", out)
    rc, out = run("--files")
    t.ok(rc == 1 and "not installed" in out and not os.path.exists(LAUNCHER), "--files when not installed: refuses, writes nothing", out)
    t.eq(c.read(os.path.join(c.W, "power-calls")), "", "no real power command was called")
finally:
    for p in power.xfpm_pids():
        os.kill(p, 15)
    c.stop_all()
t.finish()
