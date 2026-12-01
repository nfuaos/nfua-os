#!/usr/bin/env python3
"""Install the Run box and put it on Win+R.

    install.py            ~/.local/bin/nfua-run, nfua-run.desktop, the icon in each hicolor size
                          (slot run.app), and the live Xfce shortcut <Super>r -> nfua-run (startup
                          notification off: the box is up before a busy cursor would help).
                          No former-name command link is made any more (phase 4 wave 2c): an old
                          link still on disk is left alone (the coordinator removes those), and a
                          record of one that is already gone is dropped so --status stays clean;
                          the former menu entry and icons this installer wrote go (one "Run" in
                          the menus); the former settings folder is copied to ~/.config/nfua/run
                          once.
    install.py --undo     puts back exactly what was there before the first install: the files,
                          and <Super>r with its old command (xfce4-appfinder -c) and
                          startup-notify value. A shortcut someone changed since is left alone and
                          reported. (Files and shortcut through nfua_common's Installer; a record
                          in the older hotkey-state.json is taken over first.)
    install.py --status   what is installed, and what <Super>r runs now
    install.py --system --destdir DIR
                          the package layout for the distro (nfua_common Stage, contract K1): the code
                          in DIR/usr/lib/nfua/nfua-run, the command DIR/usr/bin/nfua-run, the menu
                          entry and the icon in each hicolor size. Nothing else: Win+R is a [[hotkey]]
                          row of packaging/package.toml (the NFUA session's shortcut table), no xfconf,
                          no home folder, nothing started.

Install and undo refuse to write into the real home when an agent-session marker variable is in their own
environment, from a test harness, and from a -dev worktree (a test HOME is fine).

Nothing else is touched (no other project's files, no autostart, nothing resident).
"""

import json
import os
import pwd
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                         # noqa: E402  (finds the library first)
from nfua_common import automation, config, installer          # noqa: E402

APP = wire.APP
CHANNEL = "xfce4-keyboard-shortcuts"
PROP = "/commands/custom/<Super>r"
NOTIFY = PROP + "/startup-notify"
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


def _real_home():
    """The user's home from the password database (a test sandbox changes $HOME, not this)."""
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)  # home-scan: ok (the live-install guard)


def _inside(path, top):
    p = os.path.realpath(path)
    return p == top or p.startswith(top + os.sep)


def real_targets(env):
    """True when this run would write into the REAL home (not a test HOME)."""
    real = _real_home()
    home = env.get("HOME") or real
    if _inside(home, real) and os.path.realpath(home) == real:
        return True
    cfg = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    data = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return any(_inside(t, top) for t, top in (
        (cfg, os.path.join(real, ".config")), (data, os.path.join(real, ".local")),
        (os.path.join(home, ".local", "bin"), os.path.join(real, ".local"))))


def live_refusal(env=None, here=None):
    """Why install / undo must not run here, or "" when it may (user rule: tests and agent
    sessions never change the live system). Writing into the REAL home (HOME, XDG_CONFIG_HOME,
    XDG_DATA_HOME, ~/.local/bin) is refused when any agent-session marker variable is in our OWN environment
    (not a parent's: the coordinator deploys as a child of its session with a cleaned env), from
    a test harness, and from a -dev worktree (the launcher would run the
    unfinished tree). A test HOME is always allowed. The coordinator deploys from main in a
    clean session environment. (2026-11-21 10:08: a stray `install.py; install.py --undo` from
    nfua-run-dev in an agent shell took Win+R and the launcher off the live system.)"""
    env = os.environ if env is None else env
    if not real_targets(env):
        return ""
    hit = automation.keys(env)
    if hit:
        return "an %s (%s in the environment) writing into the real home" % (automation.label(), hit[0])
    for k in ("NFUA_HARNESS", "NFUA_COMMON_HIDDEN", "NFUA_COMMON_INSTALL_FENCE"):
        if env.get(k):
            return "a test harness (%s) pointed at the real home" % k
    if os.path.basename(os.path.realpath(here or HERE)).endswith("-dev"):
        return "run from the worktree %s into the real home (deploy from the main folder)" % (here or HERE)
    return ""


def refuse_live():
    why = live_refusal()
    if why:
        print("%s install: refused: %s; nothing was changed" % (APP, why), file=sys.stderr)
        return True
    return False


def new_installer():
    """The Installer with its record in ~/.config/nfua/run (the former folder copied first)."""
    wire.migrate()
    return installer.Installer(APP, here=HERE, state_file=wire.config_dir("install-state.json"))


def old_state_files():
    """Where install.py kept the Win+R record before library 0.1.3 (same fields as the
    library's own record: before.command, before.startup_notify, ours): the settings folder,
    and the former one."""
    return [wire.config_dir("hotkey-state.json")] + \
        [os.path.join(d, "hotkey-state.json") for d in wire.old_config_dirs()]


def adopt_old_record(ins):
    """Move a record from the old file into the Installer's state, so the library's undo puts
    back what was there before the FIRST install (not the Run box itself). Returns the old
    files (deleted by the caller once the state is saved)."""
    found = []
    for path in old_state_files():
        old = config.read(path)
        if not old.get("before"):
            continue
        hk = ins.state.setdefault("hotkeys", {})
        hk.setdefault(PROP, {"before": {"command": old["before"].get("command"),
                                        "startup_notify": old["before"].get("startup_notify")},
                             "ours": old.get("ours")})
        found.append(path)
    return found


def drop(paths):
    for path in paths or ():
        try:
            os.unlink(path)
        except OSError:
            pass


def xget(prop):
    """The value as text, or None when the property does not exist."""
    r = subprocess.run(["xfconf-query", "-c", CHANNEL, "-p", prop], capture_output=True, text=True, timeout=10)
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


# ------------------------------------------------------------------ files
def icons():
    """PNG file per size: the user's set picture carried in icons/app (slot run.app), copied as is."""
    import appicon
    have = appicon.files()
    return {s: have[s] for s in SIZES}


def retire(ins, path):
    """Take away a file an earlier install wrote (a former name's menu entry or icon), when it
    is still ours and nothing was there before. Returns True when it went."""
    rec = ins.state["files"].get(path)
    if not rec or rec.get("before", {}).get("kind") != "absent":
        return False
    if dict(ins.status()).get(path) != "installed":
        return False
    try:
        os.unlink(path)
    except OSError:
        return False
    del ins.state["files"][path]
    if path.endswith(".desktop"):
        ins.touched_desktop = True
    else:
        ins.touched_icons = True
    ins.say("removed", path, "(former name)")
    return True


def forget_gone(ins, path):
    """Drop the record of a former-name file an earlier install made that is no longer on disk
    and had nothing before it (undo has nothing to do for it; --status must not call it
    missing). The file itself is never touched."""
    rec = ins.state["files"].get(path)
    if rec and rec.get("before", {}).get("kind") == "absent" and not os.path.lexists(path):
        del ins.state["files"][path]
        ins.say("forgot", path, "(former name, already gone)")


def former_names(ins):
    """No former-name command is created (wave 2c). A former link still there stays as it is
    (and in the record, so --undo still removes it); its menu entry and icons go."""
    for o in wire.old_names():
        forget_gone(ins, ins.bin(o))
        for path in [ins.applications(o)] + [ins.icon_path(o, s) for s in SIZES]:
            if not retire(ins, path):
                forget_gone(ins, path)


def install():
    if refuse_live():
        return False
    ins = new_installer()
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    ins.desktop_entry(APP, Name="Run", GenericName="Run",
                      Comment="Open a program, folder, document or website by typing its name",
                      Exec=ins.bin(APP), Icon=APP, Terminal=False, StartupNotify=False,
                      Categories="System;Utility;", Keywords="run;command;execute;open;win+r;",
                      StartupWMClass=APP)
    for s, path in icons().items():
        ins.icon_file(APP, s, path)
    former_names(ins)
    old = adopt_old_record(ins)
    ins.xfce_hotkey("<Super>r", ins.bin(APP), startup_notify=False)
    ins.finish()
    drop(old)
    return True


def undo():
    if refuse_live():
        return False
    ins = new_installer()
    old = adopt_old_record(ins)
    ok = ins.undo()                 # saves the state (or removes it) in every case
    drop(old)
    return ok


def status():
    """Read only: the record in the new folder, else (before the first start under the new
    name) the one in the former folder."""
    state = wire.config_dir("install-state.json")
    for d in wire.old_config_dirs():
        if not os.path.exists(state) and os.path.exists(os.path.join(d, "install-state.json")):
            state = os.path.join(d, "install-state.json")
    ins = installer.Installer(APP, here=HERE, state_file=state)
    rec = ins.state.get("hotkeys", {}).get(PROP) or {}
    for path in old_state_files():
        rec = rec or config.read(path)
    gone = {ins.bin(o) for o in wire.old_names()}      # a former link moved out: not a problem
    files = {p: st for p, st in ins.status() if not (st == "missing" and p in gone)}
    print(json.dumps({"files": files, "win_r": xget(PROP),
                      "win_r_startup_notify": xget(NOTIFY),
                      "hotkeys": ins.hotkey_status(),
                      "saved_before": rec.get("before")}, indent=1))
    return True


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package nfua-run."""
    st.code(extra_skip=("packaging",), skip_globs=installer.CODE_SKIP_GLOBS + (".git",))
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, Name="Run", GenericName="Run",
                     Comment="Open a program, folder, document or website by typing its name",
                     Exec=APP, Icon=APP, Terminal=False, StartupNotify=False,
                     Categories="System;Utility;", Keywords="run;command;execute;open;win+r;",
                     StartupWMClass=APP)
    for s, path in icons().items():
        st.icon_file(APP, s, path)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
