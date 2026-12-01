#!/usr/bin/env python3
"""Install System Properties (nfua-sysprop). Run it yourself in a terminal.

    install.py              your part: ~/.local/bin/nfua-sysprop, ~/.local/bin/nfua-sysprop-signin (the
                            sign-in importer ~/.xsessionrc calls), the menu entries (System Properties,
                            Edit environment variables for your account, Edit the system environment
                            variables), the icons. No old command names or menu aliases are made
                            (an old one still there is left alone); the old settings / data / state
                            folders are copied once to ~/.config/nfua/sysprop, ~/.local/share/nfua/sysprop,
                            ~/.local/state/nfua/sysprop and then renamed <old>.migrated-<date>; the old
                            ~/.config/environment.d file becomes 99-nfua-sysprop.conf the same way.
                            The system part, with sudo (asks for your password if
                            sudo needs one): the root helper (a root-owned copy), its D-Bus activation and
                            bus policy files, the polkit actions, the folder /var/lib/nfua-sysprop.
    sudo -n python3 install.py --root-rename [--undo] [--dry-run]
                            the root step of the rename (wave 3): the helper's files and /var/lib state
                            under the new names (io.github.nfuaos.SysProp1, /usr/local/libexec/nfua-sysprop,
                            /var/lib/nfua-sysprop); the old names go (the old activation file, bus policy
                            and polkit file are kept for --undo); --undo puts back exactly the old state.
                            A second run changes nothing.
    sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]
                            the old names the rename of 2026-11-25 kept for one release (the old bus name's
                            activation file, the old name in the bus policy, the old polkit ids) go: every
                            file it replaces or removes is backed up in /var/backups/nfua-sysprop-retire-old-names
                            first, the helper copy and its new files are refreshed (new name only), the
                            system bus reloads; --undo puts back exactly what was there.
    install.py --user-only  only your part (no sudo; the system part is left as it is)
    install.py --dry-run    says everything it would do; changes nothing
    install.py --status     what is installed, and whether the installed helper is this version
    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package's layout under DIR and nothing else
                            (see system() below); install.py refuses (exit 2) on a computer where the package's
                            helper is installed (/usr/libexec/nfua), and --undo leaves that helper alone
    install.py --undo       removes exactly what install.py put there; a copy of /var/lib/nfua-sysprop
                            (the backups of /etc/environment, /etc/default/grub, /etc/hostname, /etc/hosts
                            and the log) goes to ~/.local/share/nfua/sysprop/removed-state-<time>/ first.
                            Your variables in ~/.config/environment.d/99-nfua-sysprop.conf stay (systemd
                            keeps reading them; delete the file to drop them); the moved old folders and
                            the old environment.d file get their old names back. --dry-run: only says it.

Install changes no system setting (hostname, boot menu, /etc/environment): those are your clicks
in the window. Root never runs code from this folder: the helper is a root-owned copy, refreshed only
by running install.py again.
"""

import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                 # noqa: E402  (finds nfua_common)
from nfua_common import automation, installer, legacy, paths    # noqa: E402
import envd                                 # noqa: E402

APP = wire.APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
FAKE_ROOT = os.environ.get("NFUA_SYSPROP_INSTALL_ROOT", "")          # tests: a throwaway tree, no sudo
SERVICE = "/usr/local/libexec/nfua-sysprop/nfua-sysprop-service"
HELPER_DATA = "/usr/local/libexec/nfua-sysprop/automation.txt"
_OLD_APP = (wire.old_names() or ("",))[0]
_OLD_NS = (legacy.old("name", "io.github.nfuaos") or ("",))[0]
# the old bus name's activation file: retired on the new installs; --retire-old-names removes it
OLD_ACTIVATION = "/usr/share/dbus-1/system-services/%s.SysProp1.service" % _OLD_NS if _OLD_NS else ""
ROOT_FILES = (  # (destination, source in the repo, mode)
    (SERVICE, "service/spservice.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.SysProp1.service", "system/io.github.nfuaos.SysProp1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.SysProp1.conf", "system/io.github.nfuaos.SysProp1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.sysprop.policy", "system/io.github.nfuaos.sysprop.policy", 0o644),
)
HELPER_FILES = ROOT_FILES + ((HELPER_DATA, automation.DATA_FILE, 0o644),)
STATE_DIR = "/var/lib/nfua-sysprop"
# Root files under the names before the rename (phase 4 wave 3): --root-rename moves them away
OLD_SERVICE = "/usr/local/libexec/%s/%s-service" % (_OLD_APP, _OLD_APP) if _OLD_APP else ""
OLD_ROOT_FILES = ((OLD_SERVICE,) if OLD_SERVICE else ()) + (
    ("/etc/dbus-1/system.d/%s.SysProp1.conf" % _OLD_NS,
     "/usr/share/polkit-1/actions/%s.sysprop.policy" % _OLD_NS) if _OLD_NS else ()
)
OLD_STATE_DIR = "/var/lib/" + _OLD_APP if _OLD_APP else ""
RENAME_MOVES = tuple(p for p in (OLD_ROOT_FILES + (OLD_ACTIVATION,)) if p)   # what --root-rename moves away (kept for its --undo)
RENAME_DIR = STATE_DIR + "/.root-rename"           # the record + the old files, for --root-rename --undo
RENAME_RECORD = RENAME_DIR + "/record.json"
RETIRE_DIR = "/var/backups/nfua-sysprop-retire-old-names"     # --retire-old-names: backups + record
RETIRE_RECORD = RETIRE_DIR + "/record.json"
RETIRED = tuple(p for p in ((OLD_ACTIVATION,) + OLD_ROOT_FILES[1:]) if p)   # what --retire-old-names removes: old activation, bus policy, polkit
XSESSIONRC_LINE = ('[ -x "$HOME/.local/bin/nfua-sysprop-signin" ] && eval "$("$HOME/.local/bin/nfua-sysprop-signin" '
                   '--sh 2>/dev/null)" || true')


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def manifest_path():
    return paths.data_dir(wire.FILES, "install-root.json")


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


HARNESS_MARKS = ("NFUA_HARNESS", "NFUA_COMMON_HIDDEN", "NFUA_HIDDEN_DISPLAY", "NFUA_NO_BUS", "NFUA_COMMON_RESTART_TEST")


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def harness_reason():
    """Why the real system (sudo) must not be touched from here: a test harness, or a HOME that is
    not the real one (a test's throwaway home). None when this is a plain run by the user."""
    marks = [k for k in HARNESS_MARKS if os.environ.get(k)]
    if "/nonexistent/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""):
        marks.append("DBUS_SESSION_BUS_ADDRESS (the harness's no-bus address)")
    if marks:
        return "a test harness is running (%s)" % ", ".join(marks)
    home = os.environ.get("HOME", "")
    if os.path.realpath(home or "/nonexistent") != os.path.realpath(real_home()):
        return "HOME is %s, not your real home %s" % (home, real_home())
    return None


AGENT_ENV_BPREFIXES = tuple(p.encode() for p in automation.prefixes())


def agent_ancestor_problem(proc="/proc", pid=None, max_depth=128):
    """Walk /proc/<pid>/environ from parent up to pid 1 before invoking sudo.
    Unreadable parents owned by another uid (e.g. root-owned session parent) are skipped when euid != 0;
    invalid pid/ppid <= 0, cycles, depth >= max_depth, or own-uid unreadable parents fail closed."""
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "invalid parent pid %r (failing closed)" % (pid,)
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= max_depth:
            return "parent chain loops or exceeds %d levels (failing closed)" % max_depth
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                keys = [e.split(b"=", 1)[0] for e in f.read().split(b"\0") if e]
            hit = next((k.decode(errors="replace") for k in keys if k.startswith(AGENT_ENV_BPREFIXES)), None)
            if hit:
                try:
                    with open(os.path.join(base, "comm")) as f:
                        name = f.read().strip()
                except OSError:
                    name = "?"
                return "parent %d (%s) has %s" % (pid, name, hit)
        except OSError as e:
            if uid == 0:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
            try:
                st_uid = os.stat(base).st_uid
            except OSError:
                return "cannot inspect parent %d (%s): refusing (failing closed)" % (pid, e.strerror or e)
            if st_uid == uid:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
        try:
            with open(os.path.join(base, "stat"), "rb") as f:
                stat = f.read()
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (OSError, ValueError, IndexError) as e:
            return "cannot read parent of pid %d (%s): refusing (failing closed)" % (
                pid, getattr(e, "strerror", None) or type(e).__name__)
        if ppid <= 0:
            return "invalid parent pid %d for pid %d (failing closed)" % (ppid, pid)
        pid = ppid
    return None


def _sudo_guard():
    if FAKE_ROOT:
        raise SystemExit("install.py: sudo refused (fake root)")
    why = harness_reason()
    if why:
        raise SystemExit("install.py: sudo refused (%s)" % why)
    if automation.in_environ():
        raise SystemExit("install.py: sudo refused (started from an automation session)")
    why = agent_ancestor_problem()
    if why:
        raise SystemExit("install.py: sudo refused (started from an automation session: %s)" % why)


def automation_refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts:
        return None
    if automation.in_environ() and "--user-only" not in opts:
        return ("install.py: started from an automation session: run it yourself in a terminal "
                "(an automation session may only use --dry-run, --status and --user-only: the user part, no sudo)")
    why = harness_reason()
    if why:
        return ("install.py: refusing to change the real system: %s. Tests set NFUA_SYSPROP_INSTALL_ROOT "
                "(a fake root); run it yourself from a normal terminal." % why)
    if "--user-only" not in opts:
        why = agent_ancestor_problem()
        if why:
            return ("install.py: started from an automation session (%s): run it yourself in a terminal "
                    "(an automation session may only use --dry-run, --status and --user-only: the user part, no sudo)"
                    % why)
    return None


def sudo(argv):
    """The place that calls sudo (with sudo_pipe for a read into a pipe); refuses inside a test harness,
    an agent session, or with a fake root."""
    _sudo_guard()
    return subprocess.run(["sudo"] + list(argv)).returncode


def sudo_pipe(argv):
    """sudo ARGV with its output in a pipe (the same refusals as sudo())."""
    _sudo_guard()
    return subprocess.Popen(["sudo"] + list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)


def source_bytes(src):
    with open(os.path.join(HERE, src), "rb") as f:
        return f.read()


def root_run(argv, dry):
    """One command as root: sudo for real, plain inside a fake root (tests)."""
    if dry:
        print("  would run: %s" % " ".join(argv))
        return 0
    if FAKE_ROOT:
        return subprocess.run(list(argv)).returncode
    return sudo(argv)


def root_write(dest, data, mode, dry):
    path = R(dest)
    if dry:
        print("  would write %s (%d bytes, mode %o, root)" % (dest, len(data), mode))
        return True
    with tempfile.NamedTemporaryFile(delete=False, prefix="nfua-sp-") as f:
        f.write(data)
        tmp = f.name
    try:
        if FAKE_ROOT:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(tmp, "rb") as src, open(path + ".tmp", "wb") as out:
                out.write(src.read())
            os.chmod(path + ".tmp", mode)
            os.replace(path + ".tmp", path)
            return True
        return sudo(["install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp, path]) == 0
    finally:
        os.unlink(tmp)


def move_env_file(dry, stamp=None):
    """The old-named environment.d file -> OWN_FILE: a copy (same text and mode), then the old one
    renamed <old>.migrated-<date> (systemd reads only *.conf). Only when OWN_FILE is not there."""
    folder = envd.user_dir()
    new = os.path.join(folder, envd.OWN_FILE)
    out = []
    for old in envd.OLD_OWN_FILES:
        p = os.path.join(folder, old)
        if not os.path.isfile(p) or os.path.lexists(new):
            continue
        dest = "%s.migrated-%s" % (p, stamp or time.strftime("%Y%m%d"))
        n = 1
        while os.path.lexists(dest):
            n += 1
            dest = "%s.migrated-%s-%d" % (p, stamp or time.strftime("%Y%m%d"), n)
        if dry:
            print("  would copy %s to %s and rename the old one %s" % (p, new, os.path.basename(dest)))
        else:
            with open(p, "rb") as f:
                data = f.read()
            tmp = new + ".nfua-sp-tmp"
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, os.stat(p).st_mode & 0o7777)
            os.replace(tmp, new)
            os.rename(p, dest)
            print("  %s -> %s (the old file kept as %s)" % (old, envd.OWN_FILE, os.path.basename(dest)))
        out.append((p, new, dest))
        break
    return out


def unmove_env_file(dry):
    """--undo: OWN_FILE back to the old name when install.py moved it (the .migrated copy stays)."""
    folder = envd.user_dir()
    new = os.path.join(folder, envd.OWN_FILE)
    for old in envd.OLD_OWN_FILES:
        p = os.path.join(folder, old)
        try:
            moved = any(n.startswith(old + ".migrated-") for n in os.listdir(folder))
        except OSError:
            moved = False
        if moved and os.path.isfile(new) and not os.path.lexists(p):
            if dry:
                print("  would rename %s back to %s" % (new, old))
            else:
                os.rename(new, p)
                print("  %s -> %s (its old name)" % (envd.OWN_FILE, old))
            return True
    return False


def user_part(dry):
    if dry:
        print("Your part:")
        for kind, (old, new) in old_folder_plan().items():
            print("  would copy %s to %s once, then rename the old folder <old>.migrated-<date>" % (old, new))
        move_env_file(True)
    else:
        wire.migrate()                   # before the state file makes the new folders
    i = ins()
    run = os.path.join(HERE, "run.py")
    signin = os.path.join(HERE, "signin.py")
    entries = ENTRIES
    if dry:
        print("  would write %s (runs %s)" % (i.bin(APP), run))
        print("  would write %s (runs python3 -I %s: the sign-in importer)" % (i.bin(APP + "-signin"), signin))
        for name, title, _arg, hidden in entries:
            print("  would write %s (%s%s)" % (i.applications(name), title, ", found by Search only" if hidden else ""))
        print("  would write the icon %s in sizes %s" % (APP, ", ".join(str(s) for s in SIZES)))
        return True
    i.launcher(APP, ["/usr/bin/python3", run])
    i.launcher(APP + "-signin", ["/usr/bin/python3", "-I", signin])
    entries_and_icons(i, i.bin(APP))
    # No old command names or menu aliases any more (phase 4 wave 2c): an old one that is still there
    # is left as it is (its removal is the coordinator's); --undo still puts back what was there first.
    i.finish()
    for old, renamed in wire.retire_old_folders():
        print("  %s copied to the new place; the old folder is now %s" % (old, renamed))
    move_env_file(False)
    return True


ENTRIES = (  # (menu entry, title, argument, found by Search only)
    (APP, "System Properties", "", False),
    (APP + "-env", "Edit environment variables for your account", "--env", True),
    (APP + "-advanced", "Edit the system environment variables", "--tab advanced", True),
)
KEYWORDS = ("sysdm.cpl;system properties;computer name;rename this pc;environment variables;path;startup and "
            "recovery;boot;grub;performance options;visual effects;virtual memory;user profiles;system protection;"
            "remote;SystemPropertiesAdvanced;SystemPropertiesComputerName;SystemPropertiesProtection;"
            "SystemPropertiesRemote;SystemPropertiesPerformance;")


def entries_and_icons(i, command):
    """The three menu entries and the icon sizes through I (the user's Installer or the package's Stage: both
    have desktop_entry / icon_file); COMMAND = what the entries run (~/.local/bin/nfua-sysprop, or nfua-sysprop)."""
    for name, title, arg, hidden in ENTRIES:
        i.desktop_entry(name, Name=title, Comment="Computer name, performance, environment variables, startup and "
                        "recovery, system protection" if name == APP else title,
                        Exec=("%s %s" % (command, arg)).strip(), Icon=APP, Terminal=False, StartupNotify=False,
                        Categories="System;Settings;", Keywords=KEYWORDS, NoDisplay=hidden, StartupWMClass=APP)
    import appicon                       # the user's set picture (slot sysprop.app), byte for byte
    appicon.install(i, APP, SIZES)


def old_folder_plan():
    """{kind: (old folder, new folder)} that install.py would copy now."""
    from nfua_common import legacy
    out = {}
    for kind in ("config", "data", "state"):
        new = paths.app_dir(kind, wire.FILES)
        if os.path.exists(new):
            continue
        for old in wire.old_names():
            p = os.path.join(legacy.xdg_base(kind), old)
            if os.path.isdir(p):
                out[kind] = (p, new)
                break
    return out


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def old_root_present():
    return [p for p in OLD_ROOT_FILES + (OLD_STATE_DIR,) if p and os.path.lexists(R(p))]


def old_names_left():
    """After the rename: what is left of the old names it kept for one release (--retire-old-names
    removes it): the old activation file, an old bus policy / polkit file, old names in the new ones."""
    if old_root_present() and not os.path.exists(R(RENAME_RECORD)):
        return []
    left = [p for p in RETIRED if p and os.path.lexists(R(p))]
    if OLD_PREFIX:
        for dest, _src, _m in ROOT_FILES[2:]:            # the bus policy and the polkit file
            try:
                with open(R(dest), "rb") as f:
                    if OLD_PREFIX in f.read():
                        left.append(dest)
            except OSError:
                pass
    return left


OLD_PREFIX = os.path.basename(OLD_ACTIVATION).split("SysProp1")[0].encode()     # the old bus name / action id prefix


def old_names_retired():
    """Are the old names retired? Told from what any account can read, since the retirement's record
    sits in a root-only folder (0700) and the user's --status cannot see it: the helper is installed
    under the new names, no old-name file is left, and no installed root file (helper copy, activation
    file, bus policy, polkit file) names an old bus name or action id. A missing or unreadable new
    file is no proof: False."""
    if old_root_present() or old_names_left() or any(p and os.path.lexists(R(p)) for p in RETIRED):
        return False
    for dest, _src, _mode in HELPER_FILES:
        try:
            with open(R(dest), "rb") as f:
                data = f.read()
                if OLD_PREFIX and OLD_PREFIX in data:
                    return False
        except OSError:
            return False
    return True


def root_part(dry):
    if old_root_present() and not os.path.exists(R(RENAME_RECORD)):
        print("System part: the helper is installed under its old names (%s). Rename it first, as root:\n"
              "  sudo -n python3 %s --root-rename" % (", ".join(old_root_present()), os.path.join(HERE, "install.py")))
        return dry
    if old_names_left():
        print("System part: the old names the rename kept for one release are still there (%s). Retire them "
              "first, as root:\n  sudo -n python3 %s --retire-old-names" % (", ".join(old_names_left()),
                                                                          os.path.join(HERE, "install.py")))
        return dry
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "state_created": False}
    old = read_manifest()
    for dest, src, mode in HELPER_FILES:
        data = source_bytes(src)
        if os.path.exists(R(dest)) and dest not in old.get("files", {}):
            print("  %s exists and was not put there by install.py: left alone" % dest)
            continue
        if not root_write(dest, data, mode, dry):
            print("  FAILED to write %s" % dest)
            return False
        man["files"][dest] = sha(data)
    if not os.path.isdir(R(STATE_DIR)):
        print("  %s the folder %s (root 0755: backups, changes.log, the rename journal)"
              % ("would make" if dry else "making", STATE_DIR))
        if root_run(["install", "-d", "-m", "0755", R(STATE_DIR)] if FAKE_ROOT else
                    ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", STATE_DIR], dry) != 0 and not dry:
            return False
        man["state_created"] = True
    else:
        man["state_created"] = old.get("state_created", False)
        print("  %s is there already: kept" % STATE_DIR)
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                  "org.freedesktop.DBus.ReloadConfig"], dry)
    if not dry:
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
    print("  No system setting is changed (computer name, boot menu and /etc/environment stay as they are).")
    return True


def xsessionrc_has_line():
    try:
        with open(os.path.join(os.path.expanduser("~"), ".xsessionrc")) as f:
            text = f.read()
        return any(n + "-signin" in text for n in [APP] + wire.old_names())
    except OSError:
        return False


def install(opts):
    dry = "--dry-run" in opts
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    pkg = packaged_helpers()
    if pkg and "--user-only" not in opts:      # plan 3.3: the package owns the helper (dpkg), never a second copy
        print("install.py: the System Properties package already has its root helper (%s): nothing to install; "
              "the package manager updates it (install.py --user-only installs only your part)" % ", ".join(pkg),
              file=sys.stderr)
        return 2
    if not user_part(dry):
        return False
    if "--user-only" in opts:
        print("System part: left as it is (--user-only).")
    elif not root_part(dry):
        return False
    print("Done%s. Open it: nfua-sysprop (sysdm.cpl), nfua-sysprop --env (Environment Variables)." %
          (" (dry run: nothing changed)" if dry else ""))
    if not xsessionrc_has_line():
        print("For programs started from the desktop to get your user variables, ~/.xsessionrc needs this line "
              "(after the Scale block; the coordinator adds it):\n  " + XSESSIONRC_LINE)
    return True


# --------------------------------------------------------------------------- --root-rename (wave 3)
# `sudo -n python3 install.py --root-rename` moves the helper installed under the old names
# (old bus name, service path and state folder) to the new ones.
# Forward:
#   1. the old state folder is copied to /var/lib/nfua-sysprop (owners and modes kept), then renamed
#      <old>.migrated-<YYYYMMDD> (never deleted);
#   2. the new files (ROOT_FILES) are written (the new bus name and polkit ids only: the old names are
#      retired, H-02; the rename of 2026-11-25 still kept them for one release);
#   3. the old helper (and its folder), the old activation file, bus policy and polkit file move to
#      RENAME_DIR/old-files (kept for --undo);
#   4. the record (RENAME_DIR/record.json) and the user's install record (install-root.json, written as
#      that user) name the new files; the system bus reloads its configuration. Nothing is restarted;
#      /etc/environment, /etc/default/grub, /boot and update-grub are not touched.
# --undo puts back exactly the state before (files, modes, the old state folder under its name, with any
# file the helper wrote or changed since copied into it); /var/lib/nfua-sysprop becomes
# /var/lib/nfua-sysprop.undone-<time> (kept). Second runs change nothing.
RENAME_LOG = "/root-rename-commands.log"          # fake root only: what a real run would have started


def _who():
    """(uid, gid, home) of the user this root step runs for ($SUDO_UID or $PKEXEC_UID); home is None
    when this is not root (tests: this process's own HOME) or no user is known."""
    if os.geteuid() == 0:
        for k in ("SUDO_UID", "PKEXEC_UID"):
            v = os.environ.get(k, "")
            if v.isdigit() and int(v) != 0:
                try:
                    pw = pwd.getpwuid(int(v))
                except KeyError:
                    continue
                return pw.pw_uid, pw.pw_gid, pw.pw_dir
    return os.getuid(), os.getgid(), None


def user_manifest_path():
    """The user's install-root.json; under sudo in $SUDO_UID's home. None as root with no user known
    (then no user file is touched)."""
    uid, _gid, home = _who()
    if home is not None:
        return os.path.join(home, ".local", "share", "nfua", wire.FILES, "install-root.json")
    if os.geteuid() == 0 and not FAKE_ROOT:
        return None
    return manifest_path()


def _as_user(fn):
    """fn() as the user this step runs for: as root a forked child drops to that user first, so root
    never writes into the user's home itself (no symlink games)."""
    uid, gid, home = _who()
    if home is None or os.geteuid() != 0:
        fn()
        return True
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            os.setgroups([])
            os.setgid(gid)
            os.setuid(uid)
            os.environ["HOME"] = home
            fn()
            code = 0
        finally:
            os._exit(code)
    _p, st = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(st) == 0


def _write_user_json(path, data):
    def go():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp%d" % os.getpid()
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)
    return _as_user(go)


def _remove_user_file(path):
    def go():
        if os.path.lexists(path):
            os.unlink(path)
    return _as_user(go)


def rename_refusal(dry=False, flag="--root-rename"):
    """None when --root-rename (or FLAG) may run: as root on the real system, or with a fake root (tests).
    Only this process's own environment is checked (the step runs from the user's launcher)."""
    if FAKE_ROOT:
        if os.path.realpath(FAKE_ROOT) == "/":
            return "install.py %s: a fake root of / is the real root: refused" % flag
        return None
    if dry:
        return None                                    # reads only
    if automation.in_environ():
        return ("install.py %s: started from an automation session (agent marker): the user runs "
                "this step (the coordinator's launcher)" % flag)
    marks = [k for k in HARNESS_MARKS if os.environ.get(k)]
    if "/nonexistent/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""):
        marks.append("DBUS_SESSION_BUS_ADDRESS")
    if marks:
        return "install.py %s: refusing the real root inside a test harness (%s)" % (flag, ", ".join(marks))
    if os.geteuid() != 0:
        return "install.py %s: run it as root: sudo -n python3 %s %s" % (flag, os.path.join(HERE, "install.py"), flag)
    return None


def _run(argv):
    """A command on the real root; with a fake root only written to <root>/root-rename-commands.log."""
    if FAKE_ROOT:
        with open(R(RENAME_LOG), "a") as f:
            f.write(" ".join(argv) + "\n")
        return 0
    return subprocess.run(argv, stdin=subprocess.DEVNULL).returncode


def _reload_dbus():
    _run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
          "org.freedesktop.DBus.ReloadConfig"])


def _put(dest, data, mode):
    p = R(dest)
    os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
    tmp = p + ".nfua-sp-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    if not FAKE_ROOT:
        os.chown(tmp, 0, 0)
    os.replace(tmp, p)


def _keep_name(dest):
    return RENAME_DIR + "/old-files/" + dest.lstrip("/").replace("/", "%")


def _file_sha(path):
    try:
        with open(path, "rb") as f:
            return sha(f.read())
    except OSError:
        return None


def _migrated_name(stamp):
    to = "%s.migrated-%s" % (OLD_STATE_DIR, stamp)
    n = 1
    while os.path.lexists(R(to)):
        n += 1
        to = "%s.migrated-%s-%d" % (OLD_STATE_DIR, stamp, n)
    return to


def _state_files(top):
    """Relative paths of the files under TOP (the rename's own folder left out)."""
    out = []
    for d, dirs, files in os.walk(top):
        rel = os.path.relpath(d, top)
        if rel == "." and os.path.basename(RENAME_DIR) in dirs:
            dirs.remove(os.path.basename(RENAME_DIR))
        out += [os.path.normpath(os.path.join(rel, n)) for n in files]
    return sorted(out)


def root_rename_refusal(dry):
    """None when --root-rename may run. On the real root (no fake root, not a dry run) no automation
    session or test harness may be anywhere in the parent chain (sudo clears the environment; the same
    walk as --retire-old-names, checked before the root check); then rename_refusal's rules."""
    if not FAKE_ROOT and not dry:
        who = gated_parent()
        if who:
            return ("install.py --root-rename: refused: process %s is an automation session or a test harness "
                    "(the user runs this step from the Desktop launcher)" % who)
    return rename_refusal(dry)


def root_rename(opts):
    """The root step of the rename (see above)."""
    dry = "--dry-run" in opts
    if not dry and not FAKE_ROOT:
        automation.refuse("install.py --root-rename")      # exit 3
    why = root_rename_refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 1
    if "--undo" in opts:
        return root_rename_undo(dry)
    print("Root rename (System Properties)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    if os.path.exists(R(RENAME_RECORD)):
        current = all(_file_sha(R(d)) == sha(source_bytes(src)) for d, src, _m in HELPER_FILES)
        print("  done already; nothing changed%s." % ("" if current else " (the helper copy is older than this "
                                                       "folder's: run install.py again to refresh it)"))
        return 0
    if not old_root_present():
        print("  nothing installed under the old names; nothing to rename (a fresh install uses install.py).")
        return 0
    stamp = time.strftime("%Y%m%d")
    man_path = user_manifest_path()
    man_before = None
    if man_path:
        try:
            with open(man_path) as f:
                man_before = json.load(f)
        except (OSError, ValueError):
            man_before = None
    plan = []
    old_state = bool(OLD_STATE_DIR) and os.path.isdir(R(OLD_STATE_DIR)) and not os.path.islink(R(OLD_STATE_DIR))
    if old_state:
        plan.append("copy %s to %s, then rename the old one %s" % (OLD_STATE_DIR, STATE_DIR, _migrated_name(stamp)))
    for dest, _src, _m in HELPER_FILES:
        plan.append(("replace " if os.path.lexists(R(dest)) else "write ") + dest)
    for old in RENAME_MOVES:
        if os.path.lexists(R(old)):
            plan.append("move %s to %s/old-files/ (kept for --undo)" % (old, RENAME_DIR))
    plan.append("write %s and %s" % (RENAME_RECORD, man_path or "(no user record: no user known)"))
    plan.append("reload the system bus configuration (no service is restarted; GRUB and /etc/environment "
                "are not touched)")
    if dry:
        for p in plan:
            print("  would " + p)
        print("Done (dry run: nothing changed).")
        return 0
    record = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "written": [], "replaced": {}, "moved": {},
              "state": None, "removed_dir": None, "user_manifest": man_path, "user_manifest_before": man_before}
    # 1. the state: a copy (owners and modes kept), then the old folder renamed, never deleted
    new_existed = os.path.isdir(R(STATE_DIR))
    if old_state:
        renamed = _migrated_name(stamp)
        if not new_existed:
            tmp = R(STATE_DIR) + ".nfua-sp-copy"
            if os.path.lexists(tmp):
                shutil.rmtree(tmp)
            shutil.copytree(R(OLD_STATE_DIR), tmp, symlinks=True, copy_function=shutil.copy2)
            if not FAKE_ROOT:
                for d, dirs, files in os.walk(tmp):
                    for n in [d] + [os.path.join(d, x) for x in dirs + files]:
                        st = os.lstat(os.path.join(R(OLD_STATE_DIR), os.path.relpath(n, tmp)))
                        os.lchown(n, st.st_uid, st.st_gid)
            os.rename(tmp, R(STATE_DIR))
            copied = None
        else:                                      # both there: the old files the new folder lacks are copied
            copied, made = [], []
            for rel in _state_files(R(OLD_STATE_DIR)):
                if not os.path.lexists(os.path.join(R(STATE_DIR), rel)):
                    d, todo = os.path.dirname(rel), []
                    while d and not os.path.isdir(os.path.join(R(STATE_DIR), d)):
                        todo.insert(0, d)
                        d = os.path.dirname(d)
                    for d in todo:
                        os.mkdir(os.path.join(R(STATE_DIR), d))
                        shutil.copystat(os.path.join(R(OLD_STATE_DIR), d), os.path.join(R(STATE_DIR), d))
                        made.append(d)
                    shutil.copy2(os.path.join(R(OLD_STATE_DIR), rel), os.path.join(R(STATE_DIR), rel))
                    copied.append(rel)
        os.rename(R(OLD_STATE_DIR), R(renamed))
        record["state"] = {"old": OLD_STATE_DIR, "renamed": renamed, "new": STATE_DIR, "new_existed": new_existed,
                           "copied": copied, "made_dirs": None if copied is None else made}
        print("  %s -> %s (the old folder is now %s)" % (OLD_STATE_DIR, STATE_DIR, renamed))
    elif not new_existed:
        os.makedirs(R(STATE_DIR), mode=0o755)
        record["state"] = {"made": STATE_DIR}
    else:
        record["state"] = {"new_existed": True, "copied": []}
    keep = R(RENAME_DIR + "/old-files")
    os.makedirs(keep, mode=0o700, exist_ok=True)
    # 2. the new files (a file already there, like the old activation file, is kept for --undo)
    for dest, src, mode in HELPER_FILES:
        if os.path.lexists(R(dest)):
            shutil.copy2(R(dest), R(_keep_name(dest)), follow_symlinks=False)
            record["replaced"][dest] = {"copy": _keep_name(dest), "mode": os.lstat(R(dest)).st_mode & 0o7777}
        else:
            record["written"].append(dest)
        _put(dest, source_bytes(src), mode)
        print("  wrote %s" % dest)
    # 3. the old files out of the way (kept for --undo); the old activation file too (the helper owns only
    #    the new name, so it could only start a helper that never answers)
    for old in RENAME_MOVES:
        if os.path.lexists(R(old)):
            mode = os.lstat(R(old)).st_mode & 0o7777
            shutil.move(R(old), R(_keep_name(old)))
            record["moved"][old] = {"copy": _keep_name(old), "mode": mode}
            print("  moved %s away (kept in %s)" % (old, RENAME_DIR))
    if OLD_SERVICE:
        d = os.path.dirname(OLD_SERVICE)
        if os.path.isdir(R(d)) and not os.path.islink(R(d)) and not os.listdir(R(d)):
            record["removed_dir"] = {"path": d, "mode": os.stat(R(d)).st_mode & 0o7777}
            os.rmdir(R(d))
            print("  removed the empty folder %s" % d)
    tmp = R(RENAME_RECORD) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(record, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, R(RENAME_RECORD))
    # 4. the user's install record names the new files (install.py --undo / --status)
    if man_path:
        man = dict(man_before or {"state_created": False})
        files = {k: v for k, v in (man.get("files") or {}).items() if k not in RENAME_MOVES}
        for dest, src, _m in HELPER_FILES:
            files[dest] = sha(source_bytes(src))
        man["files"] = files
        man["root_rename"] = RENAME_RECORD
        if not _write_user_json(man_path, man):
            print("  note: could not update %s (run install.py --status as yourself)" % man_path)
    _reload_dbus()
    print("Done. System Properties' helper answers as io.github.nfuaos.SysProp1 (the old names are gone). "
          "Undo: sudo -n python3 %s --root-rename --undo" % os.path.join(HERE, "install.py"))
    return 0


def root_rename_undo(dry):
    print("Root rename undo (System Properties)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    try:
        with open(R(RENAME_RECORD)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        print("  no rename record (%s): nothing to undo." % RENAME_RECORD)
        return 0
    if os.path.exists(R(RETIRE_RECORD)):      # the old state again needs the files the retirement took
        print("install.py --root-rename --undo: the old names were retired since (%s): run\n"
              "    sudo -n python3 %s --retire-old-names --undo\nfirst; nothing changed"
              % (RETIRE_RECORD, os.path.join(HERE, "install.py")), file=sys.stderr)
        return 1
    st = rec.get("state") or {}
    if dry:
        for dest in rec["written"]:
            print("  would remove %s" % dest)
        for dest in list(rec["replaced"]) + list(rec["moved"]):
            print("  would put back %s" % dest)
        if st.get("renamed"):
            print("  would rename %s back to %s (with the helper's newer files copied in)" % (st["renamed"], st["old"]))
        if not st.get("new_existed"):
            print("  would rename %s to %s.undone-<time> (kept)" % (STATE_DIR, STATE_DIR))
        print("  would reload the system bus configuration")
        print("Done (dry run: nothing changed).")
        return 0
    for p, k in list(rec["replaced"].items()) + list(rec["moved"].items()):
        if not os.path.lexists(R(k["copy"])):
            print("install.py --root-rename --undo: the kept copy of %s is missing (%s); nothing changed"
                  % (p, k["copy"]), file=sys.stderr)
            return 1
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for dest in rec["written"]:
        if os.path.lexists(R(dest)):
            os.unlink(R(dest))
            print("  removed %s" % dest)
    rd = rec.get("removed_dir")
    if rd and not os.path.isdir(R(rd["path"])):
        os.makedirs(os.path.dirname(R(rd["path"])), mode=0o755, exist_ok=True)
        os.mkdir(R(rd["path"]))
        os.chmod(R(rd["path"]), rd["mode"])
    for dest, k in list(rec["replaced"].items()) + list(rec["moved"].items()):
        os.makedirs(os.path.dirname(R(dest)), mode=0o755, exist_ok=True)
        tmp = R(dest) + ".nfua-sp-tmp"
        shutil.copy2(R(k["copy"]), tmp, follow_symlinks=False)
        os.chmod(tmp, k["mode"])
        os.replace(tmp, R(dest))
        print("  put back %s" % dest)
    d = os.path.dirname(SERVICE)
    if os.path.isdir(R(d)) and not os.listdir(R(d)):
        os.rmdir(R(d))
    if st.get("renamed") and os.path.isdir(R(st["renamed"])) and not os.path.lexists(R(st["old"])):
        os.rename(R(st["renamed"]), R(st["old"]))
        # what the renamed helper wrote or changed since (a backup, the log, a rename journal) goes along
        newer = []
        for rel in _state_files(R(STATE_DIR)):
            if st.get("new_existed") and rel not in (st.get("copied") or []):
                continue
            src, dst = os.path.join(R(STATE_DIR), rel), os.path.join(R(st["old"]), rel)
            if _file_sha(src) != _file_sha(dst):
                os.makedirs(os.path.dirname(dst), mode=0o755, exist_ok=True)
                shutil.copy2(src, dst)
                newer.append(rel)
        print("  %s back%s" % (st["old"], " (with the newer files: %s)" % ", ".join(newer) if newer else ""))
    if st.get("new_existed"):
        for rel in st.get("copied") or []:
            p = os.path.join(R(STATE_DIR), rel)
            if os.path.lexists(p):
                os.unlink(p)
        for d in reversed(st.get("made_dirs") or []):
            p = os.path.join(R(STATE_DIR), d)
            if os.path.isdir(p) and not os.listdir(p):
                os.rmdir(p)
        to, n = "%s/record.undone-%s.json" % (RENAME_DIR, stamp), 1
        while os.path.lexists(R(to)):
            n += 1
            to = "%s/record.undone-%s-%d.json" % (RENAME_DIR, stamp, n)
        os.replace(R(RENAME_RECORD), R(to))
    elif os.path.isdir(R(STATE_DIR)):
        to, n = STATE_DIR + ".undone-" + stamp, 1
        while os.path.lexists(R(to)):
            n += 1
            to = "%s.undone-%s-%d" % (STATE_DIR, stamp, n)
        os.rename(R(STATE_DIR), R(to))
        print("  %s is now %s (kept)" % (STATE_DIR, to))
    if rec.get("user_manifest"):
        if rec.get("user_manifest_before") is not None:
            ok = _write_user_json(rec["user_manifest"], rec["user_manifest_before"])
        else:
            ok = _remove_user_file(rec["user_manifest"])
        if not ok:
            print("  note: could not put back %s" % rec["user_manifest"])
    _reload_dbus()
    print("Done: the helper is back under its old names (%s)." % (_OLD_NS + ".SysProp1" if _OLD_NS else "legacy"))
    return 0


# --------------------------------------------------------------------------- --retire-old-names (H-02)
# sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]: the old names the rename of 2026-11-25
# kept for one release go (the old bus name's activation file; an old system.d / polkit file still there),
# and the helper copy, its activation file, bus policy and polkit file are refreshed from this folder (new
# name and action ids only). Every file it replaces or removes is copied first to RETIRE_DIR/<time>/ (0600,
# folders 0700) and recorded in RETIRE_RECORD, so --undo puts back exactly what was there. Then the system
# bus reloads its configuration; nothing is restarted (a helper still running ends after 60 s idle);
# /etc/environment, /etc/default/grub, /boot and the state folder are not touched. A second run changes
# nothing. The same rules as the devmgr / firewall step of the same name.
GATE_VARS = tuple(p.encode() for p in automation.prefixes()) + (
    b"NFUA_HARNESS=", b"NFUA_HIDDEN_DISPLAY=", b"NFUA_COMMON_HIDDEN=", b"NFUA_COMMON_INSTALL_FENCE=",
    b"NFUA_COMMON_RESTART_TEST=")


def gated_parent(pid=None, proc="/proc"):
    """The first process from this one up to pid 1 whose environment has an agent-session or
    test-harness variable (or that cannot be read / invalid pid / cycle / depth >= 128: fail closed),
    else None. sudo clears the environment, so the parents are read too."""
    pid = os.getpid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return -1
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= 128:
            return pid if pid in seen else -1
        seen.add(pid)
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read().split(b"\0")
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                stat = f.read()
        except OSError:
            return pid
        if any(item.startswith(v) for item in env for v in GATE_VARS):
            return pid
        try:
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return pid
        if ppid <= 0:
            return -1
        pid = ppid
    return None


def retire_refusal(dry):
    """None when --retire-old-names may change files: the same rules as --root-rename, and on the real root
    no automation session or test harness anywhere in the parent chain (the library's own-environment guard
    runs before, in main: exit 3). A dry run only reads (no root needed)."""
    why = rename_refusal(dry, "--retire-old-names")
    if why or FAKE_ROOT or dry:
        return why
    who = gated_parent()
    if who:
        return ("install.py --retire-old-names: refused: process %s is an automation session or a test harness "
                "(the user runs this step from the Desktop launcher)" % who)
    return None


def _backup_name(path):
    return path.strip("/").replace("/", "__")


def _read(path):
    try:
        with open(R(path), "rb") as f:
            return f.read()
    except OSError:
        return None


def retire_old_names(dry):
    me = os.path.join(HERE, "install.py")
    print("System Properties helper: retire the old names%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    pre = [p for p in (OLD_SERVICE, OLD_STATE_DIR) if p and os.path.lexists(R(p))]
    if pre:
        text = ("the helper is still installed under its old names (%s): move it first with\n"
                "    sudo -n python3 %s --root-rename" % (", ".join(pre), me))
        if dry:
            print("  would refuse: " + text)
            return 0
        print("install.py --retire-old-names: " + text, file=sys.stderr)
        return 1
    if not os.path.lexists(R(SERVICE)):
        text = ("the helper is not installed (%s): nothing to retire (a fresh install.py uses only the new names)"
                % SERVICE)
        if dry:
            print("  would refuse: " + text)
            return 0
        print("install.py --retire-old-names: " + text, file=sys.stderr)
        return 1
    removes = [p for p in RETIRED if os.path.lexists(R(p))]
    writes = [(dest, source_bytes(src), mode) for dest, src, mode in HELPER_FILES]
    writes = [(dest, data, mode) for dest, data, mode in writes if _read(dest) != data]
    if not removes and not writes:
        print("  nothing to do: no old name is left and the helper files are current")
        return 0
    for dest, _d, _m in writes:
        print("  %s %s (from this folder; the old copy backed up)" % ("would write" if dry else "write", dest))
    for p in removes:
        print("  %s %s (backed up)" % ("would remove" if dry else "remove", p))
    if dry:
        print("  then: reload the system bus configuration (nothing restarted). Backups and the record: %s. "
              "Done (dry run: nothing changed)." % RETIRE_DIR)
        return 0
    try:
        with open(R(RETIRE_RECORD)) as f:
            rec = json.load(f)       # a half-finished run's record: its "before" stays first
    except (OSError, ValueError):
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backup": time.strftime("%Y%m%d-%H%M%S"), "before": {}}
    folder = RETIRE_DIR + "/" + rec["backup"]
    os.makedirs(R(folder), mode=0o700, exist_ok=True)
    os.chmod(R(RETIRE_DIR), 0o700)
    os.chmod(R(folder), 0o700)
    for p in [d for d, _x, _m in writes] + removes:
        if p in rec["before"]:
            continue
        data = _read(p)
        if data is None:
            rec["before"][p] = {"kind": "absent"}
        else:
            _put(folder + "/" + _backup_name(p), data, 0o600)
            rec["before"][p] = {"kind": "file", "name": _backup_name(p), "mode": os.lstat(R(p)).st_mode & 0o7777,
                                "sha256": sha(data)}
    _put(RETIRE_RECORD, json.dumps(rec, indent=1).encode(), 0o600)        # before anything changes
    for dest, data, mode in writes:
        _put(dest, data, mode)
    for p in removes:
        os.unlink(R(p))
    rec["done"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _put(RETIRE_RECORD, json.dumps(rec, indent=1).encode(), 0o600)
    _reload_dbus()
    print("Done. System Properties' helper answers only as io.github.nfuaos.SysProp1. Undo: sudo -n python3 %s "
          "--retire-old-names --undo" % me)
    return 0


def retire_undo(dry):
    print("System Properties helper: the old names back%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    try:
        with open(R(RETIRE_RECORD)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        print("  nothing to undo (no %s)" % RETIRE_RECORD)
        return 0
    folder = RETIRE_DIR + "/" + rec["backup"]
    back = {}
    for p, b in rec["before"].items():
        if b["kind"] == "file":
            data = _read(folder + "/" + b["name"])
            if data is None or sha(data) != b["sha256"]:
                print("install.py --retire-old-names --undo: the backup of %s is missing or changed: nothing "
                      "changed" % p, file=sys.stderr)
                return 1
            back[p] = data
    for p, b in sorted(rec["before"].items()):
        if b["kind"] == "file":
            print("  %s %s" % ("would put back" if dry else "put back", p))
            if not dry:
                _put(p, back[p], b["mode"])
        elif os.path.lexists(R(p)):
            print("  %s %s" % ("would remove" if dry else "remove", p))
            if not dry:
                os.unlink(R(p))
    if dry:
        print("  then: reload the system bus configuration. Done (dry run: nothing changed).")
        return 0
    stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
    to = "%s/record.undone-%s.json" % (RETIRE_DIR, stamp)
    while os.path.lexists(R(to)):
        n += 1
        to = "%s/record.undone-%s-%d.json" % (RETIRE_DIR, stamp, n)
    os.replace(R(RETIRE_RECORD), R(to))
    _reload_dbus()
    print("Done: the old names are back as they were (record kept as %s)." % to)
    return 0


def retire_main(argv):
    if [a for a in argv if a not in ("--retire-old-names", "--undo", "--dry-run")]:
        print("usage: sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in argv
    if not dry:
        automation.refuse("install.py --retire-old-names")      # exit 3
    why = retire_refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 2
    return retire_undo(dry) if "--undo" in argv else retire_old_names(dry)


def keep_state_copy(dry):
    """A copy of /var/lib/nfua-sysprop for the user, before undo removes it. Root only READS: `tar` writes
    the folder to a pipe and this process (the user) unpacks it into a new folder it made itself (mkdtemp:
    a name nobody can guess, 0700). Root never writes into, or changes the owner of, a path in the user's
    folders (before: `sudo cp -a` + `sudo chown -R` on a predictable name there, audit H2)."""
    src = R(STATE_DIR)
    if not os.path.isdir(src):
        return None
    parent = paths.data_dir(wire.FILES)
    prefix = "removed-state-" + time.strftime("%Y%m%d-%H%M%S") + "-"
    if dry:
        print("  would copy %s to %s/%s<random> (yours)" % (STATE_DIR, parent, prefix))
        return os.path.join(parent, prefix)
    os.makedirs(parent, mode=0o700, exist_ok=True)
    dest = tempfile.mkdtemp(prefix=prefix, dir=parent)
    argv = ["tar", "-C", src, "--numeric-owner", "-cf", "-", "--", "."]
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) if FAKE_ROOT \
            else sudo_pipe(argv)
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
                # no links out, no absolute paths, owner = you; the "." member is left out (it would give
                # the fresh 0700 folder root's mode and time)
                tf.extractall(dest, members=(m for m in tf if m.name not in (".", "./")), filter="data")
        finally:
            proc.stdout.close()
            rc = proc.wait()
        if rc == 0:
            return dest
    except (OSError, tarfile.TarError) as e:
        print("  note: %s" % e)
    print("  note: could not copy %s" % STATE_DIR)
    shutil.rmtree(dest, ignore_errors=True)
    return None


def undo(opts):
    dry = "--dry-run" in opts
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    ok = True
    if dry:
        print("Your part: would remove the launchers (new and old names), the menu entries and the icons")
        for src, dest in wire.restore_old_folders(dry=True):
            print("  would rename %s back to %s" % (src, dest))
        unmove_env_file(True)
    else:
        ok = ins().undo() is not False
    if "--user-only" in opts:
        print("System part: left as it is (--user-only).")
    else:
        ok = undo_root(dry) and ok
    if not dry:
        for src, dest in wire.restore_old_folders():
            print("%s renamed back to %s" % (src, dest))
        unmove_env_file(False)
    own = envd.own_path()
    if os.path.exists(own):
        print("Your variables stay in %s (systemd reads it for user services; delete it to drop them)." % own)
    if xsessionrc_has_line():
        print("The ~/.xsessionrc line stays harmless (it does nothing without the launcher); remove it when you like.")
    return ok


# Every root file install.py (or --root-rename before it) ever writes: --undo removes a file only when it is
# one of these AND the user's record names it. The record (install-root.json) is the user's own, writable
# file, so its paths never reach `sudo rm` by themselves (audit H2).
REMOVABLE = frozenset(p for p in ([d for d, _s, _m in HELPER_FILES] + list(OLD_ROOT_FILES) + [OLD_ACTIVATION]) if p)


def removable(man):
    """The files of the record (man["files"]) undo may remove, and the ones it refuses (not this app's)."""
    names = [d for d in (man.get("files") or {}) if isinstance(d, str)]
    return [d for d in names if d in REMOVABLE], [d for d in names if d not in REMOVABLE]


def undo_root(dry):
    ok = True
    pkg = packaged_helpers()
    if pkg:                                    # dpkg owns the helper and its state folder: never removed from here
        print("System part: the System Properties package has the root helper (%s): left alone (the package "
              "manager removes it)" % ", ".join(pkg))
        return True
    man = read_manifest()
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    files, foreign = removable(man)
    for dest in foreign:
        print("  %r in your install record is not a file install.py writes: left alone" % dest)
    for dest in files:
        if os.path.exists(R(dest)) and root_run(["rm", "-f", "--", R(dest)], dry) != 0:
            ok = False
    root_run(["rmdir", "--ignore-fail-on-non-empty", "--", R(os.path.dirname(SERVICE))], dry)
    copy = keep_state_copy(dry)
    if os.path.exists(R(STATE_DIR)) and (copy or not os.listdir(R(STATE_DIR))):
        if root_run(["rm", "-rf", "--", R(STATE_DIR)], dry) != 0:
            ok = False
        elif copy and not dry:
            print("  %s removed; a copy is in %s" % (STATE_DIR, copy))
    elif os.path.exists(R(STATE_DIR)):
        print("  %s kept (its copy failed)" % STATE_DIR)
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                  "org.freedesktop.DBus.ReloadConfig"], dry)
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    return ok


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder
# move, no sudo, no systemctl, no bus reload). The code goes to /usr/lib/nfua/nfua-sysprop (the window imports
# service/spservice.py for its checks, so service/ stays), /usr/bin/nfua-sysprop and the sign-in importer
# /usr/bin/nfua-sysprop-signin (python3 -I, as the user launcher), the three menu entries and the icon sizes
# (shared with the user install: entries_and_icons). The root helper is the repo's service/spservice.py byte for
# byte as /usr/libexec/nfua/nfua-sysprop-service (plan 3.3: the same file name as this PC's copy, one flat folder),
# bus-activated from /usr/share/dbus-1/system-services, its bus policy in /usr/share/dbus-1/system.d (not the
# admin's /etc/dbus-1), the polkit actions in /usr/share/polkit-1/actions; the state folder /var/lib/nfua-sysprop
# is made by the helper at its first change. The importer runs at sign-in from /etc/X11/Xsession.d (the NFUA
# session only), where this PC's user install has its ~/.xsessionrc line. Nothing is enabled or started.
PKG_HELPER = "nfua-sysprop-service"
PKG_HELPER_DIR = "/usr/libexec/nfua"
BUS = "io.github.nfuaos.SysProp1"
POLKIT_ID = "io.github.nfuaos.sysprop"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system")     # system/ = the user install's root files only
SYSTEM_SKIP_FILES = ("install.py", ".git")                 # the installer; a worktree's link file
SIGNIN_HOOK = "/etc/X11/Xsession.d/45nfua-sysprop-signin"
SIGNIN_HOOK_TEXT = """# nfua-sysprop: the sign-in importer. Gives the desktop session the variables of the user's own
# ~/.config/environment.d files (System Properties > Environment Variables; systemd reads them for user services
# only). Sourced by /etc/X11/Xsession after the user's ~/.xsessionrc, in the NFUA session only; prints nothing
# and changes nothing on any error.
if [ "${DESKTOP_SESSION:-}" = nfua ] && [ -x /usr/bin/nfua-sysprop-signin ]; then
    eval "$(/usr/bin/nfua-sysprop-signin --sh 2>/dev/null)" || true
fi
"""


def packaged_helpers(root=None):
    """The packaged helper present under ROOT (default the fake root or /): dpkg owns it."""
    base = root if root is not None else (FAKE_ROOT or "")
    p = PKG_HELPER_DIR + "/" + PKG_HELPER
    return [p] if os.path.exists(base + p) else []


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    st.launcher(APP + "-signin", argv=["/usr/bin/python3", "-I", os.path.join(st.app_dir(), "signin.py")])
    entries_and_icons(st, APP)
    st.helper(PKG_HELPER, source=os.path.join(HERE, "service", "spservice.py"))
    st.dbus_system_service(BUS, "/usr/bin/python3 -I -B " + st.helper_path(PKG_HELPER))
    st.dbus_policy(BUS, source=os.path.join(HERE, "system", BUS + ".conf"))
    st.polkit(POLKIT_ID, source=os.path.join(HERE, "system", POLKIT_ID + ".policy"))
    st.write(SIGNIN_HOOK, SIGNIN_HOOK_TEXT)
    return 0


def status(opts=frozenset()):
    man = read_manifest()
    files = {}
    for dest, src, _mode in HELPER_FILES:
        path = R(dest)
        entry = {"present": os.path.exists(path), "ours": dest in man.get("files", {})}
        if entry["present"]:
            try:
                with open(path, "rb") as f:
                    entry["current"] = sha(f.read()) == sha(source_bytes(src))
            except OSError:
                entry["current"] = None
        files[dest] = entry
    user, moved, left = {}, [], {}
    olds = wire.old_names()
    for path, state in ins().status():
        base = os.path.basename(path)
        old = any(base == o or base.startswith(o + "-") or base.startswith(o + ".") for o in olds)
        if old and state == "missing":
            moved.append(path)           # an old name an earlier install made: removed on purpose, no problem
        elif old and state != "installed":
            left[path] = state           # an old name this install no longer writes, left as it is
        else:
            user[path] = state
    out = {"user": user, "old_names_gone": moved, "old_names_left": left,
           "old_root_names": old_root_present(), "root_rename_done": os.path.exists(R(RENAME_RECORD)), "system": files, "state_dir": os.path.isdir(R(STATE_DIR)),
           "service_current": files[SERVICE].get("current"), "xsessionrc_line": xsessionrc_has_line(),
           "old_root_names_left": old_names_left(), "old_names_retired": old_names_retired()}
    if files[SERVICE]["present"] and files[SERVICE].get("current") is False:
        out["note"] = "the installed helper is older than the repo copy: run install.py again"
    if out["old_root_names_left"]:
        out["note"] = "the old names kept for one release are still there: sudo -n python3 install.py --retire-old-names"
    print(json.dumps(out, indent=1))
    return True


if __name__ == "__main__":
    if "--retire-old-names" in sys.argv[1:]:
        sys.exit(retire_main(sys.argv[1:]))
    if "--root-rename" in sys.argv[1:]:
        rest = [a for a in sys.argv[1:] if a not in ("--root-rename", "--undo", "--dry-run")]
        if rest:
            print("usage: install.py --root-rename [--undo] [--dry-run]", file=sys.stderr)
            sys.exit(2)
        sys.exit(root_rename(frozenset(sys.argv[1:])))
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, options=("--dry-run", "--user-only"),
                                  system=system, app=APP))
