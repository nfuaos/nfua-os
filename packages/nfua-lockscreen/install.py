#!/usr/bin/python3
"""Switch the lock screen from xfce4-screensaver to nfua-lockscreen, or back. The USER runs this.
<repo> is the folder this file is in.

  python3 <repo>/install.py --trial   1. a guarded trial lock (do this first)
  python3 <repo>/install.py           2. the switch (needs a passed trial)
  python3 <repo>/install.py --undo    back to xfce4-screensaver, exactly
  python3 <repo>/install.py --status  what is installed
  --dry-run   print what would be done, change nothing
  --force     switch without a passed trial (not recommended)

--trial: locks the screen once with the new lock screen. Unlock it with your password within
120 seconds. A watchdog in its own unit ends the trial lock after 120 s if no sign-in came, so a
lock that cannot be opened is impossible (nothing is switched by a trial).

The switch (home folder and your session only; no package, nothing under /etc):
  - ~/.local/bin/nfua-lockscreen -> the project; ~/.config/autostart/nfua-lockscreen.desktop;
  - an earlier install under the old names is taken over: its command link and autostart file
    are removed, its daemon is ended and a new one started in the new unit, its record and
    settings are copied once to ~/.config/nfua/lockscreen (the old folders stay as they are);
  - ~/.config/autostart/xfce4-screensaver.desktop with Hidden=true (the package stays installed);
  - xfconf xfce4-session /general/LockCommand = nfua-lockscreen --lock (xflock4, Ctrl+Alt+L);
  - stops the running xfce4-screensaver through its own quit command, starts the daemon.
  Win+L stays `loginctl lock-session`: the daemon answers logind's Lock.
--undo puts every file and the xfconf value back as they were and starts xfce4-screensaver.

Recovery when locked out (text console): Ctrl+Alt+F3, log in, then
  python3 <repo>/install.py --undo --kill-lock
then Ctrl+Alt+F7 (or F1/F2) to return to the desktop.

Packaging (the distro, not this PC's switch-over):
  python3 <repo>/install.py --system --destdir DIR
stages the package's files under DIR only (/usr/lib/nfua/nfua-lockscreen with the auth module
built from source, /usr/bin/nfua-lockscreen, the NFUA session's autostart entry for the daemon,
/etc/pam.d/nfua-lockscreen). No trial and no switch-over: the NFUA session's default LockCommand
is `nfua-lockscreen --lock` (nfua-session). Nothing in a home folder, no xfconf, no unit started.
"""
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(0, HERE)
import lockscreen as L  # noqa: E402  (first: finds the library)
from lockscreen import APP, settings as S, locker  # noqa: E402
from nfua_common import automation, installer, restart  # noqa: E402

TRIAL_SECONDS = 120
CMD = "nfua-lockscreen"
UNIT = CMD                      # the daemon's user unit
SCRIPT = os.path.join(HERE, CMD)
LOCK_PROP = "/general/LockCommand"
SS_SYSTEM = "/etc/xdg/autostart/xfce4-screensaver.desktop"


def old_names():
    """The command / autostart / unit names of the lock screen before the move to the new names
    (from the library's transition table; empty once the move is finished)."""
    return L.old_names()


def record(quiet=False):
    """The install record: ~/.config/nfua/lockscreen/install-state.json (an old install's record
    is copied there once by settings.migrate)."""
    return installer.Installer(APP, here=HERE, state_file=S.install_state_file(), quiet=quiet)


def drop_old_auth():
    """The auth module built under its old name (git-ignored build output) goes once no lock runs:
    a lock started by an older daemon may still use it until then."""
    if L.holder("-locker") is not None:
        return
    d = os.path.join(HERE, "auth")
    for n in sorted(os.listdir(d)):
        p = os.path.join(d, n)
        if n.startswith("auth_") and n != os.path.basename(locker.AUTH) and "." not in n and \
                os.path.isfile(p) and not os.path.islink(p) and \
                subprocess.run(["git", "-C", HERE, "ls-files", "--error-unmatch", "auth/" + n],
                               capture_output=True).returncode != 0:
            os.unlink(p)
            say("removed the old build " + p)


def daemon_answers(seconds=8.0):
    """True once a daemon holds the lifetime lock and stays up for a moment."""
    if not restart.wait_until(lambda: L.holder() is not None, seconds):
        return False
    time.sleep(1.5)                                    # a unit stopped right after its start shows here
    return L.holder() is not None


def daemon_switch():
    """Start the daemon in the new unit; a running daemon (also one of the old unit) is ended first,
    and only then the new one is started (one daemon at a time: the instance lock). A lock that is up
    runs in its own unit and is never touched."""
    old = L.holder()
    ok, detail = restart.restart([sys.executable, SCRIPT, "--daemon"], UNIT,
                                 quit=(lambda: os.kill(old, signal.SIGTERM)) if old else None,
                                 alive=lambda: L.holder() is not None, restart_on_failure=True,
                                 description="Lock screen (Win+L, idle)")
    if not ok and L.holder() is None:      # never leave the session without a daemon
        ok, detail = restart.start_unit([sys.executable, SCRIPT, "--daemon"], UNIT, restart_on_failure=True,
                                        description="Lock screen (Win+L, idle)")
        detail = "second try: " + detail
    # No extra stop of the old units here: restart.restart stopped them (the library turns an old
    # name into the fixed unit, so stopping "the old name" afterwards stopped the NEW daemon,
    # 2026-11-20 20:10).
    return ok, detail


def drop_old_file(ins, path):
    """Removes a file of an earlier install under an old name. Our own file (made by that install)
    simply goes; anything else is remembered first, so --undo puts it back."""
    if not os.path.lexists(path):
        return
    rec = ins.state["files"].get(path)
    if rec is not None and not ins._is_ours(path, rec):
        say("left as it is (changed since the install): " + path)
        return
    if rec is None:
        ins.state["files"][path] = {"before": ins._snapshot(path), "ours": "removed"}
    elif rec["before"]["kind"] == "absent":
        del ins.state["files"][path]
    else:
        rec["ours"] = "removed"
    os.unlink(path)
    ins._save()
    say("removed " + path)


def say(t):
    print(CMD + " install: " + t, flush=True)


def xq(*args):
    return subprocess.run(["xfconf-query", "-c", "xfce4-session"] + list(args), capture_output=True, text=True,
                          timeout=10)


def ss_pids():
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            if open("/proc/%s/comm" % d).read().strip() != "xfce4-screensav":
                continue
            st = os.stat("/proc/" + d)
            env = open("/proc/%s/environ" % d, "rb").read().split(b"\0")
        except OSError:
            continue
        disp = [e for e in env if e.startswith(b"DISPLAY=")]
        if st.st_uid == os.getuid() and disp and disp[0].split(b"=", 1)[1].split(b".")[0] == \
                os.environ.get("DISPLAY", ":0").split(".")[0].encode():
            out.append(int(d))
    return out


def refuse_inside_automation(dry=False):
    """The user's step: an automation session with the real HOME is refused with exit 3 by the
    library's gate (`automation.refuse`); --dry-run and --status change nothing and pass. A test
    HOME passes."""
    if not dry:
        automation.refuse("nfua-lockscreen install.py")


def preflight():
    why = locker.ensure_built()
    if why:
        say("cannot continue: " + why)
        sys.exit(1)
    if not os.path.exists("/etc/pam.d/" + locker.PAM_SERVICE):
        say("note: /etc/pam.d/%s is missing; PAM falls back to its 'other' service" % locker.PAM_SERVICE)


# ---------------------------------------------------------------- trial
def trial(dry):
    refuse_inside_automation(dry)
    preflight()
    if L.holder("-locker"):
        say("a lock is already running")
        return 1
    marker = os.path.join(S.runtime_dir(), "trial-ok")
    try:
        os.unlink(marker)
    except OSError:
        pass
    if dry:
        say("would start a watchdog (%d s) and lock the screen once" % TRIAL_SECONDS)
        return 0
    deadline = time.time() + TRIAL_SECONDS
    ok, detail = restart.start_unit([sys.executable, os.path.abspath(__file__), "--trial-watchdog",
                                     str(deadline), marker], UNIT + "-trial-watchdog",
                                    env=dict(os.environ), fixed=True,
                                    description="Lock screen trial watchdog")
    if not ok:
        say("could not start the watchdog (%s): trial cancelled, nothing locked" % detail)
        return 1
    say("watchdog started. The screen locks in 3 s: press a key or click, type your password, Enter.")
    say("If you cannot sign in, wait: the trial lock ends by itself after %d s." % TRIAL_SECONDS)
    time.sleep(3)
    rc = locker.run(test=L.env("TEST_LOCK") == "1")   # test mode: never on :0
    if rc == 0 and locker.read_state().get("last_unlock_by") != "password":
        say("the trial lock was ended by logind Unlock, not by your password: trial NOT passed")
        return 1
    if rc == 0 and time.time() < deadline:
        with open(marker, "w") as f:
            f.write("ok")
        ins = record(quiet=True)
        ins.state["trial_passed"] = locker.now_text()
        ins._save()
        say("trial passed: you signed in. Now run:  python3 %s" % os.path.abspath(__file__))
        return 0
    say("trial did NOT pass (exit %s). Nothing was switched. See: nfua-lockscreen --status" % rc)
    return 1


def trial_watchdog(deadline, marker):
    """Own unit: ends the trial lock when no sign-in came in time. Kills by pid only."""
    while time.time() < deadline:
        if os.path.exists(marker):
            return 0
        time.sleep(1)
    if os.path.exists(marker) or not L.holder("-locker"):
        return 0
    kill_lock("trial watchdog: no sign-in within %d s" % TRIAL_SECONDS)
    return 0


def kill_lock(why):
    """Ends a running lock (runner first so it cannot lock again, then xsecurelock). By pid."""
    st = locker.read_state()
    runner = L.holder("-locker")
    for pid in (runner, st.get("xsecurelock_pid")):
        if pid:
            try:
                os.kill(int(pid), signal.SIGKILL)
                say("ended pid %s" % pid)
            except OSError:
                pass
    locker.write_state(locked=False, locking=False, xsecurelock_pid=None,
                       last_error="%s %s" % (locker.now_text(), why))


# ---------------------------------------------------------------- switch / undo
def install(dry, force):
    refuse_inside_automation(dry)
    preflight()
    ins = record()
    if not ins.state.get("trial_passed") and not force:
        say("run the trial first:  python3 %s --trial   (or --force)" % os.path.abspath(__file__))
        return 1
    before = xq("-p", LOCK_PROP)
    prev = before.stdout.strip() if before.returncode == 0 else None
    olds = old_names()
    steps = ["link ~/.local/bin/%s" % CMD] + ["remove the old command link ~/.local/bin/%s" % o for o in olds] + \
            ["autostart %s --daemon" % CMD] + ["remove the old autostart %s.desktop" % o for o in olds] + \
            ["hide xfce4-screensaver's autostart", "LockCommand: %r -> %s --lock" % (prev, CMD),
             "stop xfce4-screensaver (pids %s) with its own --exit" % ss_pids(),
             "start the daemon in unit %s (a running daemon pid %s is ended first; old units %s stopped)"
             % (UNIT, L.holder(), olds)]
    if dry:
        for s in steps:
            say("would: " + s)
        return 0
    ins.link(ins.bin(CMD), SCRIPT)
    for old in olds:                     # no caller of the old command is left (Settings asks for the new one first)
        drop_old_file(ins, ins.bin(old))
    ins.autostart(CMD, Name="Lock screen (Win+L)", Exec="%s --daemon" % ins.bin(CMD),
                  Comment="Win+L / loginctl lock-session / idle lock")
    for old in olds:
        drop_old_file(ins, ins.autostart_path(old))
    try:
        with open(SS_SYSTEM) as f:
            text = f.read()
    except OSError:
        text = "[Desktop Entry]\nType=Application\nName=Xfce Screensaver\nExec=xfce4-screensaver\n"
    lines = [ln for ln in text.splitlines() if not ln.startswith("Hidden=")]
    ins.write(ins.autostart_path("xfce4-screensaver"), "\n".join(lines) + "\nHidden=true\n")
    if "lock_command_before" not in ins.state:
        ins.state["lock_command_before"] = prev
    r = xq("-p", LOCK_PROP, "-n", "-t", "string", "-s", "%s --lock" % ins.bin(CMD))
    if r.returncode != 0:
        r = xq("-p", LOCK_PROP, "-s", "%s --lock" % ins.bin(CMD))
    say("LockCommand set" if r.returncode == 0 else "LockCommand NOT set: " + r.stderr.strip())
    if ss_pids():
        subprocess.run(["xfce4-screensaver-command", "--exit"], capture_output=True, timeout=10)
        restart.wait_until(lambda: not ss_pids(), 5)
        say("xfce4-screensaver stopped" if not ss_pids() else "xfce4-screensaver still runs: %s" % ss_pids())
    ok, detail = daemon_switch()
    say("daemon: " + detail if ok else "daemon NOT started: " + detail)
    ins.state["installed"] = locker.now_text()
    ins.finish()
    if not daemon_answers():
        say("ERROR: no lock screen daemon runs after the switch: Win+L and the idle lock do NOT lock now.")
        say("start it:  %s --restart   (or go back:  python3 %s --undo)" % (ins.bin(CMD), os.path.abspath(__file__)))
        return 1
    say("daemon runs (pid %s)" % L.holder())
    drop_old_auth()
    say("done. Win+L, Ctrl+Alt+L and `loginctl lock-session` now show the new lock screen.")
    say("undo: python3 %s --undo" % os.path.abspath(__file__))
    return 0


def undo(dry, kill):
    refuse_inside_automation(dry)
    ins = record()
    if dry:
        say("would: stop the daemon %s, restore %d files, LockCommand back to %r, start xfce4-screensaver"
            % (L.holder(), len(ins.state["files"]), ins.state.get("lock_command_before")))
        return 0
    if kill:
        kill_lock("undo --kill-lock")
    pid = L.holder()
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        restart.wait_until(lambda: not L.holder(), 5)
    for name in [UNIT] + old_names():
        restart.stop_unit(name)
    had_lockcmd = "lock_command_before" in ins.state
    prev = ins.state.get("lock_command_before")
    if had_lockcmd:
        r = xq("-p", LOCK_PROP, "-s", prev) if prev else xq("-p", LOCK_PROP, "-r")
        say("LockCommand restored" if r.returncode == 0 else "LockCommand: " + r.stderr.strip())
    ok = ins.undo()
    for k in ("installed", "lock_command_before"):
        ins.state.pop(k, None)
    if ins.state.get("trial_passed") or ins.state["files"]:
        ins._save()
    ss = shutil.which("xfce4-screensaver")
    if not ss_pids() and ss:
        ok2, detail = restart.start_unit([ss], "xfce4-screensaver",
                                         description="Xfce screensaver (restored)")
        say("xfce4-screensaver: " + detail)
    say("undo done" if ok else "undo left something: see above")
    return 0 if ok else 1


def status():
    ins = record(quiet=True)
    out = {"installed": ins.state.get("installed"), "trial_passed": ins.state.get("trial_passed"),
           "lock_command_before": ins.state.get("lock_command_before"),
           "files": dict(ins.status()), "daemon_pid": L.holder(),
           "xfce4_screensaver_pids": ss_pids(), "core_problem": locker.check_core()}
    print(json.dumps(out, indent=1))
    return 0


# ---------------------------------------------------------------- packaging (install.py --system --destdir DIR)
AUTH_CFLAGS = ("-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-D_FORTIFY_SOURCE=2", "-fstack-protector-strong",
               "-fPIE", "-pie", "-Wl,-z,relro,-z,now")          # the same flags as build.sh
# not in the package: the user switch-over (install.py), the build script and the C source (the module
# is built here, never at run time), build output of a checkout, docs and pictures; of the saver
# modules only the one the lock runs (an old-name copy stays for locks of an older checkout only)
STAGE_SKIP = ("shots", "build", "packaging", "pam", "auth")                       # folders
STAGE_SKIP_NAMES = installer.CODE_SKIP_GLOBS + ("install.py", "build.sh", ".git")  # ".git": a worktree's file
PAM_FILE = os.path.join(HERE, "pam", locker.PAM_SERVICE_PACKAGED)


def system(st):
    """The package's files under st.destdir (contract K1); nothing else is touched."""
    savers = ["ui/" + n for n in sorted(os.listdir(os.path.join(HERE, "ui")))
              if n.startswith("saver_") and n != os.path.basename(locker.SAVER)]
    app = st.code(extra_skip=STAGE_SKIP + tuple(savers), skip_globs=STAGE_SKIP_NAMES)
    st.cc(app + "/auth/auth_nfua", ["auth/auth_nfua.c"], cflags=AUTH_CFLAGS, compiler="gcc")
    st.launcher(CMD, script=CMD)
    st.autostart(CMD, Name="Lock screen", Exec="%s --daemon" % CMD,
                 Comment="Locks on Win+L, loginctl lock-session, idle and before sleep")
    st.file("%s/%s" % (locker.PAM_DIR, locker.PAM_SERVICE_PACKAGED), PAM_FILE)
    return 0


def main(argv):
    if "--system" in argv:              # packaging: before every user-install step and gate
        return installer.main_flags(argv, None, None, system=system, app=CMD)
    rt = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(os.path.join(rt, "bus")):
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + os.path.join(rt, "bus")   # text console
    dry = "--dry-run" in argv
    args = [a for a in argv if a not in ("--dry-run",)]
    if args[:1] == ["--trial-watchdog"] and len(args) == 3:
        return trial_watchdog(float(args[1]), args[2])
    if args == ["--trial"]:
        return trial(dry)
    if args in ([], ["--force"]):
        return install(dry, bool(args))
    if args in (["--undo"], ["--undo", "--kill-lock"], ["--kill-lock", "--undo"]):
        return undo(dry, "--kill-lock" in args)
    if args == ["--status"]:
        return status()
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
