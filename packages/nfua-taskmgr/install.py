#!/usr/bin/env python3
"""Install Task Manager for this user (user space; one optional root part, --pmu-helper, for old Intel iGPUs only).

    install.py             build (if needed) and install / update:
                             ~/.local/bin/nfua-taskmgr, ~/.local/bin/nfua-taskmgr-gpu,
                             the launcher nfua-taskmgr.desktop (All Programs > System > Task Manager)
                             and its icon (theme name nfua-taskmgr: the user's set picture from icons/app).
                           Old names (pre-rename command links and desktop entry) are not
                           made any more (rename clean-up, wave 2c); ones still there are left alone (the
                           coordinator removes them). Started under an old name, the program starts over
                           under its own (nfua-taskmgr).
                           Hotkeys that run the old command (Alt+X, Ctrl+Shift+Esc after --switch) are
                           pointed at ~/.local/bin/nfua-taskmgr; a login entry (from --switch) moves to
                           nfua-taskmgr.desktop with its on / off setting (Hidden=true from NFUA
                           Startup) and the old one is switched off. Nothing of that is made new: no
                           hotkey and no login entry unless there was one.
    install.py --undo      exact undo: every file and hotkey it changed is put back as it was
                           before the first install of this kind (the old names, the old binaries);
                           what someone changed since is left alone and reported
    install.py --uninstall remove Task Manager: the undo above, then the old-name files too
                           (settings and App history are kept; add --purge to remove them too).
                           Hotkeys that run it are unset: there is no other Task Manager to fall back to.
    install.py --status    what is installed, what the hotkeys point at
    install.py --no-build  install the binaries already in build/
    install.py --dry-run   (with an install, --undo, --uninstall or --switch) list what would be
                           built, written, removed or changed, and change nothing
    install.py --help      this text. Unknown flags are refused (exit 2) before anything happens.

    install.py --pmu-helper [--dry-run]          the one root part, ONLY for old Intel iGPUs (i915):
                           /usr/local/libexec/nfua-taskmgr/nfua-taskmgr-gpu-pmu (root-owned, file
                           capability cap_perfmon=ep), the helper that reads the GPU's busy time from the
                           i915 PMU when fdinfo has no engine counters (Ivy Bridge, Haswell); without it
                           their Utilization reads "—". Run it as YOURSELF (never with sudo): it asks sudo
                           for the file and the capability itself and keeps its record in
                           ~/.local/share/nfua/taskmgr/install-root.json. A different file already there is
                           backed up to /var/backups/nfua-taskmgr-pmu first. On a computer without an i915
                           GPU it plans and changes nothing. If setcap fails the file is removed again (a
                           file backed up just then is put back): no helper without its capability and record.
                           Refused when this run or any parent process of this account has an automation-session
                           marker variable (fail closed: an unreadable own parent, a loop or more than 128 parents).
    install.py --pmu-helper --undo [--dry-run]   removes it again (only the file it installed) and puts a
                           backed-up file back
                           Tests: NFUA_TASKMGR_INSTALL_ROOT=<folder> = a fake root (no sudo, no setcap);
                           inside a test harness or with a HOME that is not your own the real system is never
                           changed.

    install.py --system --destdir DIR
                           NFUA OS packaging (contract K1): the package's layout under DIR and nothing else,
                           built from this source with CMake in a scratch folder inside DIR (installed paths
                           baked in): /usr/lib/nfua/nfua-taskmgr/{nfua-taskmgr, nfua-taskmgr-gpu, libpath.py,
                           tools/bridge.py}, /usr/bin/nfua-taskmgr, the menu entry, the icons of icons/app, the
                           kept-ready login entry in the NFUA session folder, and the PMU helper
                           /usr/libexec/nfua/nfua-taskmgr-gpu-pmu (the package's postinst gives it cap_perfmon=ep).
                           No hotkey, nothing in a home folder. Where that packaged helper exists, --pmu-helper
                           refuses (the package manager owns and updates it).

    install.py --switch    make it THE Task Manager (the user said yes on 2026-11-14):
                             Alt+X and Ctrl+Shift+Esc run ~/.local/bin/nfua-taskmgr (xfconf; the
                             replay script xfce-move/bin/apply-hotkeys.sh is not changed here), and it
                             is started hidden at login (~/.config/autostart/nfua-taskmgr.desktop,
                             listed in NFUA Startup). --undo puts both back.

The running copy keeps working during an update (files are replaced by rename); the new
version is used from the next start (`nfua-taskmgr --restart`). Old and new copies find each
other through the same instance socket, so a copy started before the rename and one after never
run side by side.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import libpath  # noqa: E402,F401  (finds the shared library)
from nfua_common import apps, automation, installer, paths  # noqa: E402

HOME = os.path.expanduser("~")
BIN = os.path.join(HOME, ".local", "bin")
APP = "nfua-taskmgr"
_OLDS = [n for n in apps.names(APP, "folder") if n != APP]
OLD = _OLDS[0] if _OLDS else ""          # legacy name from the transition table, or ""
APPS = os.path.join(HOME, ".local", "share", "applications")
DESKTOP = os.path.join(APPS, APP + ".desktop")
OLD_DESKTOP = os.path.join(APPS, OLD + ".desktop") if OLD else ""
ICON = "nfua-taskmgr"            # theme icon: the user's set picture (icons/app) in hicolor, byte for byte
ICON_SIZES = ("16", "22", "24", "32", "48", "64", "96", "128", "256")
TARGETS = ("nfua-taskmgr", "nfua-taskmgr-gpu")
OLD_TARGETS = (OLD, OLD + "-gpu") if OLD else ()
EXE = os.path.join(BIN, APP)
HOTKEYS = os.path.join(os.path.dirname(HERE), "xfce-move", "bin", "apply-hotkeys.sh")  # next to this app's folder
KEYS = ("<Alt>x", "<Primary><Shift>Escape")
AUTOSTART = os.path.join(HOME, ".config", "autostart", APP + ".desktop")
OLD_AUTOSTART = os.path.join(HOME, ".config", "autostart", OLD + ".desktop") if OLD else ""
AUTOSTART_TEXT = f"""[Desktop Entry]
Type=Application
Name=Task Manager (kept ready)
Comment=Keeps Task Manager loaded so Alt+X opens it at once and App history counts from login
Exec={EXE} --resident
Icon={ICON}
NoDisplay=true
StartupNotify=false
OnlyShowIn=XFCE;
"""
# the old login entry, switched off: the kept-ready copy is started once, by the new entry
OLD_AUTOSTART_TEXT = """[Desktop Entry]
Type=Application
Name=Task Manager (old name, off)
Exec=true
NoDisplay=true
Hidden=true
"""

LAUNCHER = f"""[Desktop Entry]
Version=1.0
Type=Application
Name=Task Manager
GenericName=System Monitor
Comment=Processes, performance, app history, startup, users, details and services
Exec={EXE} --show
TryExec={EXE}
Icon={ICON}
Terminal=false
Categories=System;Monitor;
Keywords=task;manager;taskmgr;process;processes;performance;cpu;memory;gpu;services;startup;kill;
StartupNotify=false
StartupWMClass={APP}
"""

FLAGS = {"--undo", "--uninstall", "--purge", "--status", "--no-build", "--switch", "--dry-run", "--help", "-h", "--pmu-helper"}
DRY = False


def say(text):
    print(text, flush=True)


def would(text):
    """In --dry-run: one line of what would happen. Returns True when it should really happen."""
    if DRY:
        say("would " + text)
    return not DRY


def parse(argv):
    """The flags, checked: unknown ones and ones that don't go together are refused (exit 2)."""
    flags = set(argv)
    bad = [a for a in argv if a not in FLAGS]
    if bad:
        sys.stderr.write("install.py: unknown option%s %s (see --help); nothing was done\n"
                         % ("s" if len(bad) > 1 else "", " ".join(bad)))
        sys.exit(2)
    modes = [m for m in ("--undo", "--uninstall", "--switch", "--status") if m in flags]
    why = None
    if len(modes) > 1:
        why = "%s don't go together" % " and ".join(modes)
    elif "--purge" in flags and "--uninstall" not in flags:
        why = "--purge only goes with --uninstall"
    elif "--no-build" in flags and modes:
        why = "--no-build only goes with an install"
    elif "--dry-run" in flags and "--status" in flags:
        why = "--status changes nothing anyway"
    elif "--pmu-helper" in flags and [m for m in modes if m != "--undo"]:
        why = "--pmu-helper goes only with --undo, --dry-run and --no-build"
    if why:
        sys.stderr.write("install.py: %s (see --help); nothing was done\n" % why)
        sys.exit(2)
    return flags


class DryInstaller(installer.Installer):
    """--dry-run: reads the state and the hotkeys like the real one, says what it would do, writes nothing."""

    def _save(self):
        pass

    def write(self, path, data, mode=0o644):
        raw = data.encode("utf-8") if isinstance(data, str) else data
        if os.path.isfile(path) and not os.path.islink(path):
            with open(path, "rb") as f:
                if f.read() == raw:
                    return path
        say(f"would write {path}  ({'replaces' if os.path.lexists(path) else 'new'})")
        return path

    def link(self, path, target):
        if not (os.path.islink(path) and os.readlink(path) == target):
            say(f"would link {path} -> {target}")
        return path

    def xfce_hotkey(self, keys, command, startup_notify=False):
        if self._xget(self.hotkey_prop(keys)) != command:
            say(f"would set hotkey {keys} -> {command}")
        return self.hotkey_prop(keys)

    def refresh(self):
        pass

    def undo(self):
        for prop, rec in self.state.get("hotkeys", {}).items():
            say(f"would put hotkey {prop} back to {rec['before'].get('command')}")
        for path, rec in self.state["files"].items():
            kind = rec["before"]["kind"]
            say(f"would {'remove' if kind == 'absent' else 'restore'} {path}")
        return True


def ins():
    cls = DryInstaller if DRY else installer.Installer
    return cls(APP, here=HERE, state_file=os.path.join(paths.config_dir("taskmgr"), "install-state.json"))


def build():
    bdir = os.path.join(HERE, "build")
    configure = ["cmake", "-S", HERE, "-B", bdir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"]
    make = ["ninja", "-C", bdir] + list(TARGETS)
    if DRY:
        if not os.path.exists(os.path.join(bdir, "build.ninja")):
            would("configure: " + " ".join(configure))
        # ninja -n: what would be rebuilt, without building
        n = subprocess.run(make[:1] + ["-n"] + make[1:], capture_output=True, text=True) \
            if os.path.exists(os.path.join(bdir, "build.ninja")) else None
        steps = [l for l in (n.stdout.splitlines() if n and n.returncode == 0 else []) if l.startswith("[")]
        would("build: " + " ".join(make) + ("  (%d step%s)" % (len(steps), "" if len(steps) == 1 else "s") if n
                                             else "  (everything, first build)"))
        return
    if not os.path.exists(os.path.join(bdir, "build.ninja")):
        subprocess.run(configure, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(make, check=True, stdout=subprocess.DEVNULL)


def stripped(src):
    """The binary's bytes without its symbols (what is installed)."""
    with tempfile.TemporaryDirectory(prefix="tm-strip.") as d:
        tmp = os.path.join(d, os.path.basename(src))
        shutil.copy2(src, tmp)
        subprocess.run(["strip", "--strip-unneeded", tmp], check=False)
        with open(tmp, "rb") as f:
            return f.read()


# Lines of an autostart entry that are the user's choice and survive a rewrite: NFUA Startup turns an
# entry off with Hidden=true (XDG), other tools with X-GNOME-Autostart-enabled=false.
KEEP_AUTOSTART_KEYS = ("Hidden", "X-GNOME-Autostart-enabled", "X-XFCE-Autostart-Override")


def autostart_text(old):
    """The current entry, plus the on / off lines the existing one carries."""
    keep = []
    for line in old.splitlines():
        k = line.split("=", 1)[0].strip()
        if "=" in line and k in KEEP_AUTOSTART_KEYS:
            keep.append(line.strip())
    return AUTOSTART_TEXT + "".join(l + "\n" for l in keep)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def runs_us(command):
    """A hotkey command that starts this Task Manager (old or new name, nothing else on the line)."""
    known = (APP, OLD) if OLD else (APP,)
    return bool(command) and os.path.basename(command.split()[0]) in known and len(command.split()) == 1


def refresh_autostart(i):
    """The login entry (made by --switch) under the new name with the current text and its on / off
    setting; the old one switched off. Never created when there was none."""
    new = read(AUTOSTART)
    old = read(OLD_AUTOSTART) if OLD_AUTOSTART else None
    if new is None and (old is None or old == OLD_AUTOSTART_TEXT):
        return
    src = new if new is not None else old
    text = autostart_text(src)
    if text != new:
        i.write(AUTOSTART, text)
        say(f"login entry {AUTOSTART} (its on / off setting kept)")
    if OLD_AUTOSTART and old is not None and old != OLD_AUTOSTART_TEXT:
        i.write(OLD_AUTOSTART, OLD_AUTOSTART_TEXT)


def old_folders():
    """[(old folder, new folder)] of the settings and App history from before the rename's clean-up."""
    if not OLD:
        return []
    out = []
    for kind, env, dflt in (("config", "XDG_CONFIG_HOME", ".config"), ("data", "XDG_DATA_HOME", ".local/share")):
        out.append((os.path.join(os.environ.get(env) or os.path.join(HOME, dflt), OLD), paths.app_dir(kind, "taskmgr")))
    return out


def retire_old_folders(i):
    """The app copies pre-rename config and data folders to nfua/taskmgr at its start
    (marked .migrated-from). Once that copy is there the old folder is renamed <old>.migrated-<date>
    (never deleted; --undo renames it back). Before it (no new copy yet: the running copy is an older
    build) it stays: run install.py again after the restart."""
    folders = i.state.setdefault("folders", {})
    for old, new in old_folders():
        if not os.path.isdir(old) or os.path.islink(old):
            continue
        if not os.path.isfile(os.path.join(new, ".migrated-from")):
            say(f"kept {old}: Task Manager copies it at its next start; run install.py again after the restart")
            continue
        target = f"{old}.migrated-{time.strftime('%Y%m%d')}"
        n = 2
        while os.path.lexists(target):
            target = f"{old}.migrated-{time.strftime('%Y%m%d')}-{n}"
            n += 1
        if would(f"rename {old} -> {target} (copied to {new} already)"):
            os.rename(old, target)
            folders[target] = old
            i._save()
            say(f"renamed {old} -> {target}")
    if not folders:
        i.state.pop("folders", None)


def restore_old_folders(i):
    for target, old in list(i.state.get("folders", {}).items()):
        if os.path.isdir(target) and not os.path.lexists(old) and would(f"rename {target} -> {old}"):
            os.rename(target, old)
            say(f"restored {old}")
        elif not DRY:
            say(f"left {target} as it is ({old} exists again or {target} is gone)")
        if not DRY:
            del i.state["folders"][target]
    if not DRY:
        i.state.pop("folders", None)
        i._save()


def install(flags):
    if "--no-build" not in flags:
        if not DRY:
            say("building...")
        build()
    elif DRY:
        for t in TARGETS:
            if not os.path.exists(os.path.join(HERE, "build", t)):
                say(f"(--no-build: {os.path.join(HERE, 'build', t)} is missing: a real run would fail)")
    i = ins()
    for t in TARGETS:
        src = os.path.join(HERE, "build", t)
        if DRY:
            would(f"write {os.path.join(BIN, t)}  (from build/{t}, stripped; {'replaces' if os.path.exists(os.path.join(BIN, t)) else 'new'})")
            continue
        i.write(os.path.join(BIN, t), stripped(src), 0o755)
    import appicon
    appicon.install(i, ICON, [int(z) for z in ICON_SIZES])
    i.touched_desktop = True
    i.write(DESKTOP, LAUNCHER)
    # The old names (command links, hidden launcher) are not made any more (wave 2c): what is still
    # there is left as it is; --undo still puts back what was there before the first install.
    refresh_autostart(i)
    for k in KEYS:
        now = i._xget(i.hotkey_prop(k))
        if runs_us(now) and now != EXE:
            i.xfce_hotkey(k, EXE)
    retire_old_folders(i)
    i.finish()
    if DRY:
        say("dry run: nothing was built, written or changed")
        return
    say(f"Start it with:  {APP}      (hotkeys only follow the rename; see --switch)")


def quit_running():
    env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    cands = (EXE, os.path.join(BIN, OLD)) if OLD else (EXE,)
    for exe in cands:
        if os.path.exists(exe):
            if would(f"quit the running Task Manager ({exe} --quit)"):
                subprocess.run([exe, "--quit"], env=env, check=False, timeout=10)
                time.sleep(0.3)
            return


def undo(flags):
    i = ins()
    restore_old_folders(i)
    done = i.undo()
    if DRY:
        say("dry run: nothing was removed or changed")
        return 0
    say("the old names are back; a running copy keeps going until its restart" if done
        else "undo: some files were changed since the install and were left as they are (above)")
    return 0 if done else 1


def uninstall(flags):
    if not DRY:
        automation.refuse(APP)
    quit_running()
    i = ins()
    restore_old_folders(i)
    i.undo()
    hicolor = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "icons", "hicolor")
    for k in KEYS:
        prop = installer.Installer.hotkey_prop(k)
        if runs_us(i._xget(prop)) and would(f"unset hotkey {k}"):
            subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", prop, "-r"], check=False)
            say(f"hotkey {k} unset (also remove its line from {HOTKEYS})")
    paths_ = [os.path.join(BIN, t) for t in TARGETS + OLD_TARGETS] + [DESKTOP, AUTOSTART]
    if OLD:
        paths_ += [OLD_DESKTOP, OLD_AUTOSTART]
    icon_names = (ICON, OLD) if OLD else (ICON,)
    paths_ += [os.path.join(hicolor, f"{z}x{z}", "apps", f"{n}.png") for z in ICON_SIZES for n in icon_names]
    for path in paths_:
        if os.path.lexists(path) and would(f"remove {path}"):
            os.remove(path)
            say(f"removed {path}")
    if not DRY:
        import appicon
        appicon.refresh_cache()
    if "--purge" in flags:
        for kind, env, dflt in (("config", "XDG_CONFIG_HOME", ".config"), ("data", "XDG_DATA_HOME", ".local/share"),
                                ("cache", "XDG_CACHE_HOME", ".cache")):
            base = os.environ.get(env, os.path.join(HOME, dflt))
            olds = ([os.path.join(base, n) for n in (os.listdir(base) if os.path.isdir(base) else [])
                     if n == OLD or n.startswith(OLD + ".migrated-")] if OLD else [])
            for d in olds + [paths.app_dir(kind, "taskmgr")]:
                if d.startswith(HOME + os.sep) and os.path.isdir(d) and would(f"remove {d} (settings / App history)"):
                    shutil.rmtree(d)
                    say(f"removed {d}")
    else:
        say("settings and App history kept (~/.config/nfua/taskmgr, ~/.local/share/nfua/taskmgr and the old copies); --purge removes them")
    if DRY:
        say("dry run: nothing was removed or changed")
    return 0


def switch():
    if not os.path.exists(EXE):
        sys.exit("not installed: run install.py first")
    i = ins()
    for k in KEYS:
        say(f"{k}: {i._xget(i.hotkey_prop(k)) or '(unset)'}  ->  {EXE}")
        i.xfce_hotkey(k, EXE)
    old = read(AUTOSTART)
    i.write(AUTOSTART, AUTOSTART_TEXT if old is None else autostart_text(old))
    i.finish()
    if DRY:
        say("dry run: no hotkey or file was changed")
        return
    say(f"login entry {AUTOSTART} (started hidden at login; switch it off in NFUA Startup)")
    say("Alt+X and Ctrl+Shift+Esc now open Task Manager.")


def status():
    i = ins()
    for t in TARGETS:
        p = os.path.join(BIN, t)
        say(f"{'installed' if os.path.exists(p) else 'missing  '} {p}")
    say(f"{'installed' if os.path.exists(DESKTOP) else 'missing  '} {DESKTOP}")
    olds = ([os.path.join(BIN, t) for t in OLD_TARGETS] + [OLD_DESKTOP]) if OLD else []
    for p in olds:                       # information only: old names are not made any more, gone is fine
        if os.path.lexists(p):
            say(f"old name  {p}: {'link -> ' + os.readlink(p) if os.path.islink(p) else 'a file'} (left from an older install)")
    for path, st in i.status():
        if st != "installed" and path not in olds:
            say(f"{st:9} {path}")
    for k in KEYS:
        say(f"hotkey {k}: {i._xget(i.hotkey_prop(k)) or '(unset)'}")
    say(f"login start: {'yes' if os.path.exists(AUTOSTART) else 'no'} ({AUTOSTART})")
    if os.path.exists(EXE):
        env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
        r = subprocess.run([EXE, "--status"], env=env, capture_output=True, text=True, timeout=10)
        say("running: " + r.stdout.strip())


# ---------------------------------------------------------------------------- the root part (old Intel iGPUs)
import hashlib  # noqa: E402
import json  # noqa: E402
import pwd  # noqa: E402

PMU_FAKE_ROOT = os.environ.get("NFUA_TASKMGR_INSTALL_ROOT", "")
PMU_DIR = "/usr/local/libexec/nfua-taskmgr"
PMU_DEST = PMU_DIR + "/nfua-taskmgr-gpu-pmu"
PMU_CAP = "cap_perfmon=ep"
PMU_BACKUP = "/var/backups/nfua-taskmgr-pmu"
PMU_TARGET = "nfua-taskmgr-gpu-pmu"


def R(path):
    return PMU_FAKE_ROOT + path if PMU_FAKE_ROOT else path


def root_manifest():
    return os.path.join(paths.app_dir("data", "taskmgr"), "install-root.json")


def read_root_manifest():
    try:
        with open(root_manifest()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def i915_cards():
    """The DRM cards bound to the i915 driver (the kernel's own records; under the fake root in tests)."""
    base = R("/sys/class/drm")
    out = []
    for n in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if not n.startswith("card") or not n[4:].isdigit():
            continue
        link = os.path.join(base, n, "device", "driver")
        if os.path.islink(link) and os.path.basename(os.readlink(link)) == "i915":
            out.append(n)
    return out


def real_home():
    try:
        own = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return False
    return os.path.realpath(os.environ.get("HOME") or "/nonexistent") == own


ANCESTOR_LIMIT = 128                     # parents walked at most; deeper = refused (fail closed)


def _proc_status(proc, pid):
    """(real uid, parent pid) from PROC/PID/status; None when it cannot be read."""
    try:
        with open(os.path.join(proc, str(pid), "status")) as f:
            uid = ppid = None
            for line in f:
                if line.startswith("Uid:"):
                    uid = int(line.split()[1])
                elif line.startswith("PPid:"):
                    ppid = int(line.split()[1])
        return None if uid is None or ppid is None else (uid, ppid)
    except (OSError, ValueError, IndexError):
        return None


def automation_ancestor_problem(proc="/proc", pid=None, uid=None, limit=ANCESTOR_LIMIT):
    """Why a parent of this run is an automation session (marker variable in its environment), or "".

    Walks PROC/<pid>/status PPid from the parent (default) up to pid 1. The environment of every parent
    of this account (real uid = UID, default ours) is read; one that cannot be read refuses (fail closed),
    as do an unreadable status, a loop and more than LIMIT parents. Parents of other accounts (root's
    display manager, sudo) are walked through but their environment is not readable as this user: an
    automation session of this account above them is still found. The library's automation.session_problem()
    walks the parents only as root; this installer runs as the user and asks sudo itself, so it walks here."""
    pid = os.getppid() if pid is None else pid
    uid = os.getuid() if uid is None else uid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "invalid parent pid %r: refusing (fail closed)" % (pid,)
    seen = set()
    while pid > 1:
        if pid in seen:
            return "the parent chain loops at pid %d: refusing (fail closed)" % pid
        if len(seen) >= limit:
            return "more than %d parents: refusing (fail closed)" % limit
        seen.add(pid)
        st = _proc_status(proc, pid)
        if st is None:
            return "cannot read %s/%d/status: refusing (fail closed)" % (proc, pid)
        owner, ppid = st
        if ppid <= 0:
            return "invalid PPid %d for pid %d: refusing (fail closed)" % (ppid, pid)
        if owner == uid:
            try:
                with open(os.path.join(proc, str(pid), "environ"), "rb") as f:
                    data = f.read()
            except OSError as e:
                return "cannot read %s/%d/environ (%s): refusing (fail closed)" % (proc, pid, e.strerror or e)
            hit = automation.env_keys(data)
            if hit:
                try:
                    with open(os.path.join(proc, str(pid), "comm")) as f:
                        name = f.read().strip()
                except OSError:
                    name = "?"
                return "parent %d (%s) has %s" % (pid, name, hit[0])
        pid = ppid
    return ""


def pmu_refusal(dry, proc="/proc", pid=None):
    """Why this run must not change the real system, or None. PROC / PID: a stand-in parent chain (tests)."""
    if os.geteuid() == 0 and not PMU_FAKE_ROOT:
        return ("install.py: do not run it with sudo or as root. Run it as yourself:\n"
                f"    python3 {os.path.join(HERE, 'install.py')} --pmu-helper\n"
                "It asks sudo for the file and the capability itself and keeps its record in YOUR home.")
    if PMU_FAKE_ROOT or dry:
        return None
    why = automation.session_problem()
    if why:
        return why
    if automation.in_environ():
        lab = automation.label()
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run)" % (lab, lab))
    why = automation_ancestor_problem(proc, pid)
    if why:
        lab = automation.label()
        return ("install.py: started from an %s (%s): run it yourself in a terminal "
                "(an %s may only use --dry-run)" % (lab, why, lab))
    if any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_COMMON_INSTALL_FENCE", "NFUA_HIDDEN_DISPLAY", "NFUA_TEST_NO_ROOT")) \
            or not real_home():
        return ("install.py: inside a test harness or with a HOME that is not your own the real system is never "
                "changed (use NFUA_TASKMGR_INSTALL_ROOT)")
    return None


def root_cmd(argv):
    """One root step: shown, then (not in a dry run) run with sudo; in the fake root nothing is run
    (tests: NFUA_TASKMGR_INSTALL_ROOTCMD, only with the fake root, is a stand-in that runs instead and
    whose exit code counts, e.g. a setcap that fails)."""
    standin = os.environ.get("NFUA_TASKMGR_INSTALL_ROOTCMD", "") if PMU_FAKE_ROOT else ""
    say(("would run: " if DRY else "run: ") + " ".join(argv)
        + ("   (fake root: not run)" if PMU_FAKE_ROOT and not DRY and not standin else "")
        + ("   (fake root: stand-in)" if standin and not DRY else ""))
    if DRY:
        return 0
    if PMU_FAKE_ROOT:
        return subprocess.run([standin] + [R(a) if a.startswith("/") else a for a in argv]).returncode if standin else 0
    return subprocess.run(["sudo"] + list(argv)).returncode


def root_put(dest, data, mode):
    say(f"{'would write' if DRY else 'write'} {dest} (root, {mode:o})")
    if DRY:
        return True
    if PMU_FAKE_ROOT:
        os.makedirs(os.path.dirname(R(dest)), exist_ok=True)
        with open(R(dest), "wb") as f:
            f.write(data)
        os.chmod(R(dest), mode)
        return True
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
        tmp = f.name
    try:
        return subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp, dest]).returncode == 0
    finally:
        os.unlink(tmp)


def root_copy(src, dest):
    """A root file copied (backup / restore); in the fake root with Python."""
    say(f"{'would copy' if DRY else 'copy'} {src} -> {dest}")
    if DRY:
        return True
    if PMU_FAKE_ROOT:
        os.makedirs(os.path.dirname(R(dest)), exist_ok=True)
        shutil.copy2(R(src), R(dest))
        return True
    return subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "755", src, dest]).returncode == 0


def root_remove(path):
    say(f"{'would remove' if DRY else 'remove'} {path}")
    if DRY:
        return True
    if PMU_FAKE_ROOT:
        if os.path.lexists(R(path)):
            os.unlink(R(path))
        return True
    return subprocess.run(["sudo", "rm", "-f", "--", path]).returncode == 0


def sha_of(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


PKG_PMU = "/usr/libexec/nfua/" + PMU_TARGET          # the package's helper (dpkg owns it)


def pmu_helper(flags):
    if os.path.lexists(R(PKG_PMU)):                     # plan 3.3: never a second copy next to the package's
        sys.stderr.write(f"install.py --pmu-helper: the Task Manager package already has the PMU helper ({PKG_PMU}, "
                         "with cap_perfmon from its install): nothing to install; the package manager updates it\n")
        return 2
    cards = i915_cards()
    if not cards:
        say("--pmu-helper: no Intel i915 GPU here: nothing to install (the PMU helper is only for old Intel iGPUs "
            "whose fdinfo has no engine counters); nothing was planned or changed")
        return 0
    why = pmu_refusal(DRY)
    if why:
        sys.stderr.write(why + "\n")
        return 1
    say(f"PMU helper for {', '.join(cards)} (i915){' in the fake root ' + PMU_FAKE_ROOT if PMU_FAKE_ROOT else ''}:")
    src = os.path.join(HERE, "build", PMU_TARGET)
    if "--no-build" not in flags:
        bdir = os.path.join(HERE, "build")
        make = ["ninja", "-C", bdir, PMU_TARGET]
        if DRY:
            would("build: " + " ".join(make))
        else:
            if not os.path.exists(os.path.join(bdir, "build.ninja")):
                subprocess.run(["cmake", "-S", HERE, "-B", bdir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"], check=True,
                               stdout=subprocess.DEVNULL)
            subprocess.run(make, check=True, stdout=subprocess.DEVNULL)
    if not os.path.exists(src):
        if DRY:
            say(f"(build/{PMU_TARGET} is missing: a real run builds it first)")
            data = b""
        else:
            sys.stderr.write(f"install.py --pmu-helper: {src} is missing\n")
            return 1
    else:
        data = stripped(src)
    new_sha = hashlib.sha256(data).hexdigest() if data else None
    man = read_root_manifest()
    have = sha_of(R(PMU_DEST))
    backup = man.get("backup")
    if have is not None and have != man.get("sha256") and have != new_sha:
        backup = stamp = f"{PMU_BACKUP}/{PMU_TARGET}.{time.strftime('%Y%m%d-%H%M%S')}"
        n = 1
        while os.path.lexists(R(backup)):                 # two runs in one second: never over an older backup
            backup = f"{stamp}.{n}"
            n += 1
        say(f"{PMU_DEST} is there and is not the one this account installed: backed up first")
        if not root_copy(PMU_DEST, backup):
            return 1
    took_backup = backup != man.get("backup")
    if not root_put(PMU_DEST, data, 0o755):
        return 1
    if root_cmd(["setcap", PMU_CAP, PMU_DEST]) != 0:
        # no half-installed helper: the file without its capability (and without a record) goes again,
        # and a file backed up just now is put back
        sys.stderr.write(f"install.py --pmu-helper: setcap failed; {PMU_DEST} is removed again\n")
        root_remove(PMU_DEST)
        if took_backup:
            root_copy(backup, PMU_DEST)
            say("the file that was there before is back")
        return 1
    if DRY:
        say("dry run: nothing was built, written or changed")
        return 0
    os.makedirs(os.path.dirname(root_manifest()), exist_ok=True)
    with open(root_manifest(), "w") as f:
        json.dump({"file": PMU_DEST, "sha256": new_sha, "cap": PMU_CAP, "backup": backup,
                   "fake_root": PMU_FAKE_ROOT or None, "at": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=1)
    say(f"installed {PMU_DEST} with {PMU_CAP}; Task Manager uses it from its next start (nfua-taskmgr --restart)")
    return 0


def pmu_undo(flags):
    man = read_root_manifest()
    have = sha_of(R(PMU_DEST))
    if not man:
        if have is None:
            say("--pmu-helper --undo: nothing installed, nothing to undo")
            return 0
        sys.stderr.write(f"install.py --pmu-helper --undo: {PMU_DEST} is there but this account has no record of "
                         "installing it; it is left alone\n")
        return 1
    why = pmu_refusal(DRY)
    if why:
        sys.stderr.write(why + "\n")
        return 1
    if have is not None and have != man.get("sha256"):
        sys.stderr.write(f"install.py --pmu-helper --undo: {PMU_DEST} was changed since the install; it is left alone\n")
        return 1
    if have is not None and not root_remove(PMU_DEST):
        return 1
    if man.get("backup"):
        if not root_copy(man["backup"], PMU_DEST):
            return 1
        say("the file that was there before is back (its own capabilities, if it had any, are not restored)")
    elif not DRY and not PMU_FAKE_ROOT:
        subprocess.run(["sudo", "rmdir", "--ignore-fail-on-non-empty", PMU_DIR])
    elif PMU_FAKE_ROOT and not DRY and os.path.isdir(R(PMU_DIR)) and not os.listdir(R(PMU_DIR)):
        os.rmdir(R(PMU_DIR))
    if DRY:
        say("dry run: nothing was removed or changed")
        return 0
    os.remove(root_manifest())
    say(f"removed {PMU_DEST}")
    return 0


# ---------------------------------------------------------------------------- the package (NFUA OS, contract K1)
PKG_APP_DIR = "/usr/lib/nfua/" + APP
PKG_LIBRARY = "/usr/lib/python3/dist-packages"          # the folder holding the packaged nfua_common/
STAGE_TARGETS = TARGETS + (PMU_TARGET,)


def stage_text(text):
    """A user-install text (menu entry, login entry) with the package's command instead of ~/.local/bin's, and
    the package's default key (Ctrl+Shift+Esc, packaging/package.toml) instead of this PC's own Alt+X."""
    return text.replace(EXE, APP).replace("so Alt+X opens it", "so Ctrl+Shift+Esc opens it")


def system(st):
    """The package's layout under st.destdir (built from HERE; nothing in a home folder, no hotkey, no xfconf)."""
    bdir = st.scratch("build")
    st.build(["cmake", "-S", HERE, "-B", bdir, "-G", "Unix Makefiles", "-DCMAKE_BUILD_TYPE=Release",
              "-DTM_APP_DIR=" + PKG_APP_DIR, "-DTM_COMMON_DIR=" + PKG_LIBRARY,
              "-DTM_PMU_HELPER=" + st.helper_path(PMU_TARGET)])
    st.build(["cmake", "--build", bdir, "--parallel", str(os.cpu_count() or 2), "--target"] + list(STAGE_TARGETS))
    for t in TARGETS:                                   # the GPU helper next to the program (applicationDirPath)
        st.file(PKG_APP_DIR + "/" + t, os.path.join(bdir, t), 0o755)
    st.helper(PMU_TARGET, source=os.path.join(bdir, PMU_TARGET))
    st.file(PKG_APP_DIR + "/libpath.py", os.path.join(HERE, "libpath.py"))
    st.file(PKG_APP_DIR + "/tools/bridge.py", os.path.join(HERE, "tools", "bridge.py"))
    st.launcher(APP, argv=[PKG_APP_DIR + "/" + APP])
    st.write("/usr/share/applications/%s.desktop" % APP, stage_text(LAUNCHER))
    import appicon
    have = appicon.files()
    for z in ICON_SIZES:
        st.icon_file(ICON, int(z), have[int(z)])
    keys = dict(line.split("=", 1) for line in stage_text(AUTOSTART_TEXT).splitlines() if "=" in line)
    keys.pop("Type", None)
    st.autostart(APP, **keys)
    return 0


def system_main(argv):
    """install.py --system --destdir DIR (before the flag check and every other step)."""
    dest = None
    rest = []
    it = iter(argv)
    for a in it:
        if a == "--destdir":
            dest = next(it, None)
        elif a.startswith("--destdir="):
            dest = a.split("=", 1)[1]
        elif a != "--system":
            rest.append(a)
    if not dest or rest:
        sys.stderr.write("usage: install.py --system --destdir DIR\n")
        return 2
    st = installer.Stage(APP, dest, here=HERE)
    try:
        return system(st)
    finally:
        st.finish()


def main(argv=None):
    global DRY
    argv = sys.argv[1:] if argv is None else argv
    if "--system" in argv:
        return system_main(argv)
    flags = parse(argv)
    if "--help" in flags or "-h" in flags:
        print(__doc__.strip())
        return 0
    DRY = "--dry-run" in flags
    if "--pmu-helper" in flags:
        return pmu_undo(flags) if "--undo" in flags else pmu_helper(flags)
    if "--undo" in flags:
        return undo(flags)
    if "--uninstall" in flags:
        return uninstall(flags)
    if "--switch" in flags:
        return switch()
    if "--status" in flags:
        return status()
    return install(flags)


if __name__ == "__main__":
    sys.exit(main() or 0)
