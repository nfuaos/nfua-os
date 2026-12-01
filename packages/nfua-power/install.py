#!/usr/bin/env python3
"""Switch the power button from xfce4-power-manager to nfua-power (Power Options), and back. THE USER RUNS THIS.

    python3 install.py            switch over (checks first; nothing is stopped before our
                                  handler holds logind's key inhibitor)
    python3 install.py --undo     back to xfce4-power-manager, exactly as before
    python3 install.py --status   what is installed and who holds the power key (changes nothing)
    python3 install.py --dry-run  the steps the switch-over would take (changes nothing)
    python3 install.py --files    rewrite only our own files (launcher, menu entry, icons, and the
                                  login entries if switched over), e.g. after the home folder or
                                  the project folder moved; never starts, stops or signals the
                                  handler, its unit or xfce4-power-manager. Undo keeps working:
                                  what was there before the first install stays recorded.

Switch-over, in this order; any failure puts xfce4-power-manager back and stops:
 1. checks: logind answers; xfce4-power-manager's pid(s) on this screen.
 2. installs the launcher ~/.local/bin/nfua-power, the menu entry "Power Options" and its icon
    (no old-name file any more, see KEPT_OLD; an old one an earlier version wrote is left alone).
 3. starts the handler as the user unit nfua-power.service ("Power button handler") (crash -> restart after 1 s; every
    stop runs the guard).
 4. checks in logind's own list that the handler's pid holds the block inhibitor for
    handle-power-key, handle-suspend-key, handle-hibernate-key, handle-lid-switch, and that it
    found the power-button device(s) on the X server.
 5. stops xfce4-power-manager by pid (SIGTERM, never by name), waits until it is gone, and checks
    the inhibitor again.
 6. hides xfce4-power-manager's login entry (~/.config/autostart/xfce4-power-manager.desktop,
    Hidden=true) and adds ours (~/.config/autostart/nfua-power.desktop).
The guard (`nfua-power --guard-check`, run a few seconds after every stop of the handler):
when neither the handler nor xfce4-power-manager holds the power key, it starts
xfce4-power-manager again and says so in a notification. While the session or the system is
ending (user manager "stopping", logind PreparingForShutdown, or systemd refusing the start as a
destructive transaction against exit / shutdown targets) it starts nothing and logs why.
Undo: starts xfce4-power-manager, waits for ITS inhibitor, only then stops the handler, then
puts back every file as it was (the Hidden entry removed, our entries removed).
The xfce4-power-manager package stays installed.

Packaging (the distro; not this PC's switch-over):
    python3 install.py --system --destdir DIR
stages the package under DIR only: the code in /usr/lib/nfua/nfua-power, /usr/bin/nfua-power, the
menu entry and icons, the user unit /usr/lib/systemd/user/nfua-power.service (Restart=always, no
guard: no xfce4-power-manager on the distro, logind's own power-key default stays), its start at
sign-in before the other residents (/etc/X11/Xsession.d/96nfua-power, NFUA session only) and the
NFUA session's autostart entry `nfua-power --start` (a no-op when the unit runs). Nothing in a
home folder, no unit enabled or started.

Rename (2026-11-20): every run first moves the settings and cache folders to the new place
(~/.config/nfua/power, ~/.cache/nfua/power: copied once, the old folders renamed to
<old>.migrated-<date>, never deleted) - but only while no handler started from the old code
runs on them (it keeps them until its next start; that start copies them itself). The old login
entry (old-name autostart) is removed when it is still ours. `--undo` renames the old folders back."""

import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import power  # noqa: E402
from nfua_common import automation, installer, instance, restart  # noqa: E402

APP, OLD = power.APP, power.OLD
# Old names this installer still creates (rename wave 2c, 2026-11-21: none). The old-name files an
# earlier version wrote (command, icon, hidden launcher) are no longer written and their records are
# dropped (forget_old): the files themselves are left alone, their removal is the coordinator's.
KEPT_OLD = {}

XFPM_ENTRY = "xfce4-power-manager"
ICON_SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)   # hicolor sizes of the app icon
HIDDEN_TEXT = ("[Desktop Entry]\nType=Application\nName=Power Manager\nExec=xfce4-power-manager\n"
               "Hidden=true\n# hidden by Power Options (nfua-power) install.py; `install.py --undo` removes this file\n")


def say(text):
    print("nfua-power install: " + text, flush=True)


def wait(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    return cond()


def handler_holds():
    """(pid, devices) when the running handler answers AND logind lists its pid as holder."""
    d = power.daemon_status(timeout=0.8)
    if not d or not d.get("running"):
        return None
    pid = power.keys_holder(power.inhibitors(), power.WHO_NAMES)
    if not pid or pid != d.get("pid"):
        return None
    return pid, d.get("key_devices") or {}


def xfpm_holds():
    return power.keys_holder(power.inhibitors(), power.XFPM)


def start_xfpm():
    env, donor = restart.session_env()
    if env is None:
        env = dict(os.environ)
    ok, detail = restart.start_unit([power.XFPM], "xfce4-power-manager", fixed=False, env=env,
                                    description="Xfce power manager (started by Power Options install.py)")
    say("starting xfce4-power-manager: %s" % detail)
    return ok and bool(wait(xfpm_holds, 10))


def stop_handler():
    for s in (power.SOCK, power.OLD_SOCK):
        if s and os.path.exists(s):
            instance.ask(s, "QUIT")
    import run
    for unit in (run.UNIT,) + run.OLD_UNITS:
        restart.stop_unit(unit)
    wait(lambda: not power.keys_holder(power.inhibitors(), power.WHO_NAMES), 5)


ENTRY = dict(Type="Application", Name="Power Options",
             Comment="Choose a power plan, what the power button does, display and sleep times",
             Terminal="false", Categories="Settings;HardwareSettings;",
             Keywords="power;sleep;powercfg;powercfg.cpl;plan;button;display;shutdown;")


def make_installer():
    """The installer; its state file lives in the settings folder in use (power.folder)."""
    return installer.Installer(APP, here=HERE,
                               state_file=os.path.join(power.folder("config"), "install-state.json"))


def files(inst):
    argv = [sys.executable, os.path.join(HERE, "run.py")]
    inst.launcher(APP, argv)
    import appicon                       # the user's picture (Control Panel cp-power, slot power.app), byte for byte
    appicon.install(inst, APP, ICON_SIZES)
    inst.desktop_entry(APP, Exec=APP, Icon=APP, **ENTRY)
    forget_old(inst)


def old_paths(inst):
    """The old-name files earlier versions installed (command, hidden launcher, icons)."""
    if not OLD:
        return []
    out = [inst.bin(OLD), inst.applications(OLD)]
    out += [inst.icon_path(OLD, z) for z in ICON_SIZES]
    return out


def forget_old(inst, quiet=False):
    """Drop the install records of the old-name files: not written, not checked, not removed here
    (an existing one is left as it is; the coordinator removes them). Returns the dropped paths."""
    gone = [p for p in old_paths(inst) if inst.state["files"].pop(p, None) is not None]
    for p in gone if not quiet else ():
        say("no longer ours, left as it is: %s" % p)
    return gone


def login_entries(inst):
    """Our login entry under the new name; the old-name one removed (when it is still ours)."""
    inst.write(os.path.join(installer.config_home(), "autostart", XFPM_ENTRY + ".desktop"), HIDDEN_TEXT)
    inst.autostart(APP, Type="Application", Name="Power Options (power button handler)",
                   Exec=APP + " --start", Icon=APP)
    if OLD:
        drop(inst, inst.autostart_path(OLD))


def drop(inst, path):
    """Remove a file an earlier install wrote and that was absent before (undo would remove it
    too); a file changed since is left alone and reported."""
    rec = inst.state["files"].get(path)
    if not rec or rec.get("before", {}).get("kind") != "absent":
        return
    inst._guard(path)
    if os.path.lexists(path) and not inst._is_ours(path, rec):
        say("%s was changed since the install: left as it is" % path)
        return
    if os.path.lexists(path):
        os.unlink(path)
        say("removed %s" % path)
    del inst.state["files"][path]


def move_folders(today=None):
    """Copy the old settings / cache folders to the new place once and rename the old ones to
    <old>.migrated-<date> (never deleted). Not while a handler started from the old code runs on
    them. Returns {kind: text}."""
    if not OLD:
        return {}
    pid = power.old_handler()
    if pid:
        return {k: "kept: the handler started from the old code (pid %s) still uses %s; it moves at its "
                   "next start" % (pid, power.old_dir(k)) for k in ("config", "cache")}
    out = power.migrate()
    stamp = today or time.strftime("%Y%m%d")
    for kind in ("config", "cache"):
        old = power.old_dir(kind)
        if not old or kind not in out or out[kind].startswith("failed") or not os.path.isdir(power.paths.app_dir(kind, power.ID)):
            continue
        if os.path.isdir(old) and not os.path.islink(old):
            dest = "%s.migrated-%s" % (old, stamp)
            n = 1
            while os.path.lexists(dest):
                n += 1
                dest = "%s.migrated-%s-%d" % (old, stamp, n)
            os.rename(old, dest)
            out[kind] += "; old folder renamed to " + dest
    return out


def put_folders_back():
    """Undo of move_folders: the newest <old>.migrated-* goes back to <old> when <old> is absent."""
    if not OLD:
        return
    for kind in ("config", "cache"):
        old = power.old_dir(kind)
        if not old:
            continue
        parent, base = os.path.split(old)
        try:
            moved = sorted(n for n in os.listdir(parent) if n.startswith(base + ".migrated-"))
        except OSError:
            continue
        if moved and not os.path.lexists(old):
            os.rename(os.path.join(parent, moved[-1]), old)
            say("put back %s" % old)


def back_out(inst, stopped_xfpm, text):
    say("FAILED: " + text)
    if not xfpm_holds():
        if not start_xfpm():
            say("xfce4-power-manager did not come back: the handler is left running (it holds the key)")
            return 1
    stop_handler()
    inst.undo()
    say("nothing changed: xfce4-power-manager handles the power button as before")
    return 1


def install(dry=False):
    rows = power.inhibitors()
    if rows is None:
        say("logind does not answer: nothing done")
        return 1
    xf = power.xfpm_pids()
    held = handler_holds()
    say("xfce4-power-manager pid(s) on this screen: %s; holds the keys: %s" % (xf or "none", bool(xfpm_holds())))
    if dry:
        steps = ["install launcher, menu entry, icons",
                 "start nfua-power.service (%s --daemon)" % os.path.join(HERE, "run.py"),
                 "check logind: %s holds %s" % (APP, power.KEYS_WHAT),
                 "SIGTERM xfce4-power-manager pid(s) %s, wait, check again" % (xf or "none"),
                 "write %s (Hidden=true) and %s" % (os.path.join(installer.config_home(), "autostart", XFPM_ENTRY + ".desktop"),
                                                    os.path.join(installer.config_home(), "autostart", APP + ".desktop"))]
        for i, s in enumerate(steps, 1):
            say("dry run %d. %s" % (i, s))
        return 0
    automation.refuse("nfua-power install.py")
    say("folders: %s" % move_folders())
    inst = make_installer()
    files(inst)
    if not held:
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--start"], capture_output=True, text=True)
        say("start: " + (r.stdout or r.stderr).strip())
    held = wait(handler_holds, 8)
    if not held:
        return back_out(inst, False, "the handler does not hold logind's key inhibitor")
    pid, devices = held
    say("handler pid %d holds the inhibitor; power-button device(s): %s" % (pid, ", ".join(devices.values()) or "none"))
    if not devices and power.env("ALLOW_NO_DEVICES") != "1":
        return back_out(inst, False, "no power-button device on the X server: the button would do nothing")
    for p in xf:
        try:
            os.kill(p, signal.SIGTERM)
            say("stopped xfce4-power-manager pid %d (SIGTERM)" % p)
        except OSError as e:
            say("could not stop pid %d: %s" % (p, e))
    if xf and not wait(lambda: not any(power.alive(p) for p in xf), 6):
        return back_out(inst, True, "xfce4-power-manager did not stop")
    held = wait(handler_holds, 3)
    if not held or xfpm_holds():
        return back_out(inst, True, "after xfce4-power-manager stopped, the handler's inhibitor is not confirmed")
    login_entries(inst)
    inst.state["switched"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "xfpm_stopped": xf}
    inst.finish()
    say("done: Power Options handles the power button (pid %d). Back: python3 %s --undo" % (held[0], os.path.join(HERE, "install.py")))
    return 0


def refresh_files():
    """Only our files, written again with today's paths (their recorded "before" is kept)."""
    automation.refuse("nfua-power install.py --refresh-files")
    if not make_installer().state.get("files"):
        say("not installed: nothing refreshed (the switch-over is `python3 install.py`)")
        return 1
    say("folders: %s" % move_folders())
    inst = make_installer()
    before = dict(inst.status())
    files(inst)
    if inst.state.get("switched"):
        login_entries(inst)
    inst.finish()
    after = dict(inst.status())
    for path in sorted(set(after) | set(before)):
        if before.get(path) != after.get(path):
            say("%s: %s -> %s" % (path, before.get(path, "new"), after.get(path, "not ours any more")))
    for what, who in KEPT_OLD.items():
        say("kept old name %s (used by %s)" % (what, who))
    say("files refreshed; the handler, its unit and xfce4-power-manager were not touched")
    return 0 if all(v == "installed" for v in after.values()) else 1


def undo():
    automation.refuse("nfua-power install.py --undo")
    inst = make_installer()
    if not xfpm_holds():
        if not start_xfpm():
            say("xfce4-power-manager did not take the power key: the handler is left running, files unchanged")
            return 1
    say("xfce4-power-manager holds the power key (pid %s)" % xfpm_holds())
    stop_handler()
    inst.undo()
    put_folders_back()
    ok = not inst.problems
    say("undone%s" % ("" if ok else " with problems (above)"))
    return 0 if ok else 1


def status():
    inst = make_installer()
    forget_old(inst, quiet=True)         # an old record never counts as missing (not saved here)
    out = {"files": dict(inst.status()), "switched": inst.state.get("switched"),
           "folders": {k: power.folder(k) for k in ("config", "cache")}, "kept_old_names": KEPT_OLD}
    out.update(power.outside_state())
    print(json.dumps(out, indent=1))
    return 0


# ---------------------------------------------------------------- packaging (install.py --system --destdir DIR)
PACKAGE_UNIT = """[Unit]
Description=Power button handler
Documentation=man:systemd-inhibit(1)
# Started at sign-in by /etc/X11/Xsession.d/96nfua-power (the NFUA session, before the other
# programs); `nfua-power --start` starts it too. Not enabled for any target.
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=/usr/bin/nfua-power --daemon
# Always back within a second: while no handler holds logind's key inhibitor, logind's own
# default for the power key applies. Exit 3 = its X session ended: not restarted (the next
# sign-in starts it again with the new session's display).
Restart=always
RestartSec=1
RestartPreventExitStatus=3
"""
XSESSION_HOOK = """# nfua-power: start the power button handler (user unit nfua-power.service) before the session's
# programs, in the NFUA session only. Sourced by /etc/X11/Xsession after 95dbus_update-activation-env
# (the user manager has the session's DISPLAY then); never fails and never waits.
if [ "${DESKTOP_SESSION:-}" = nfua ] && command -v systemctl >/dev/null 2>&1; then
    timeout 5 systemctl --user --no-block start nfua-power.service >/dev/null 2>&1 || true
fi
"""
PACKAGE_HOOK = "/etc/X11/Xsession.d/96nfua-power"


def system(st):
    """The package's files under st.destdir only (contract K1); nothing is started or enabled."""
    import appicon
    st.code(extra_skip=("shots", "packaging"), skip_globs=installer.CODE_SKIP_GLOBS + ("install.py", ".git"))
    st.launcher(APP)
    st.desktop_entry(APP, Exec=APP, Icon=APP, **ENTRY)
    have = appicon.files()
    for z in ICON_SIZES:
        st.icon_file(APP, z, have[z])
    st.user_unit(APP + ".service", PACKAGE_UNIT)
    st.write(PACKAGE_HOOK, XSESSION_HOOK)
    st.autostart(APP, Name="Power Options (power button handler)", Exec=APP + " --start", Icon=APP)
    return 0


def main(argv):
    if "--system" in argv:              # packaging: before every switch-over step
        return installer.main_flags(argv, None, None, system=system, app=APP)
    if not argv:
        return install()
    if argv == ["--dry-run"]:
        return install(dry=True)
    if argv == ["--undo"]:
        return undo()
    if argv == ["--status"]:
        return status()
    if argv == ["--files"]:
        return refresh_files()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
