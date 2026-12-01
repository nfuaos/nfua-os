#!/usr/bin/env python3
"""Install User Accounts (nfua-accounts). Run it yourself in a terminal.

    install.py              your part: ~/.local/bin/nfua-accounts and three menu entries (User Accounts =
                            nusrmgr.cpl, netplwiz, Local Users and Groups = lusrmgr.msc) with the icon.
                            Nothing of the system: AccountsService and polkit are already there.
                            Settings: ~/.config/nfua/accounts (the old settings folder is copied there
                            once, then renamed to <old>.migrated-<date>; never deleted).
                            No old name is created (wave 2c): an old command link or hidden old menu
                            entry still there is left alone (the clean-up owns its removal).
    install.py --dry-run    says everything it would do; changes nothing
    install.py --status     what is installed (JSON)
    install.py --undo       removes exactly what install.py put there (the old settings folder gets its
                            name back)

    install.py --helper       the accounts helper (stage 2: groups, Keep Files, "must change password",
                              descriptions), with sudo: a root-owned copy of helper/accounts_helper.py in
                              /usr/local/libexec/nfua-accounts/, its D-Bus activation and policy files, its
                              polkit actions and /var/lib/nfua-accounts; then the system bus reloads its
                              configuration. Root never runs code from the user's home.
    install.py --helper --dry-run   says what it would do
    install.py --undo-helper  removes exactly those (a copy of /var/lib/nfua-accounts is kept in
                              ~/.local/share/nfua/accounts/removed-state-<time>/)
    install.py --system --destdir DIR
                              NFUA OS packaging (contract K1): the package's layout under DIR and nothing else
                              (see system() below); --helper refuses on a computer where the package's helper is
                              installed (the package manager owns it)
    install.py --root-rename [--undo] [--dry-run]
                              run as root (sudo -n python3 install.py --root-rename): a helper installed
                              under its old root names moves to the new ones in one step; --undo puts the
                              old state back exactly (README: "Root rename")
    install.py --retire-old-names [--undo] [--dry-run]
                              run as root (sudo -n python3 install.py --retire-old-names): the old names the
                              rename kept for one release (the old bus name's activation file, the old
                              polkit actions, an old system.d file) are removed after a backup in
                              /var/backups/nfua-accounts-retire-old-names, the helper copy and its new
                              files are refreshed (the helper owns only the new name), the system bus
                              reloads; --undo puts back exactly what was there (README: "Old names retired")
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                 # noqa: E402  (finds the library)
from nfua_common import automation, installer, legacy, paths   # noqa: E402

APP = wire.APP
FAKE_ROOT = wire.env("ROOT", "")            # tests: a throwaway tree, no sudo
KEPT_OLD = {}                    # wave 2c: install.py creates no old name any more
# The root part (stage 2 helper), new names since the rename (phase 4 wave 3):
HELPER = "/usr/local/libexec/nfua-accounts/nfua-accounts-helper"
HELPER_DATA = "/usr/local/libexec/nfua-accounts/automation.txt"
ROOT_FILES = (  # (destination, source in the repo, mode)
    (HELPER, "helper/accounts_helper.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Accounts1.service", "system/io.github.nfuaos.Accounts1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Accounts1.conf", "system/io.github.nfuaos.Accounts1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.accounts.policy", "system/io.github.nfuaos.accounts.policy", 0o644),
)
STATE_DIR = "/var/lib/nfua-accounts"
# The old root names an install from before the rename left (`--root-rename` moves them). The rename
# of 2026-11-25 kept the old bus name (its activation file then started the new helper) and the old
# polkit file for one release; `--retire-old-names` removes those, and the rename no longer keeps them.
_OLD_APP = (wire.old_names() or [""])[0]
_OLD_BUS = (legacy.old("name", "io.github.nfuaos") or [""])[0]
OLD_HELPER = ("/usr/local/libexec/%s/%s-helper" % (_OLD_APP, _OLD_APP)) if _OLD_APP else ""
OLD_SERVICE = ("/usr/share/dbus-1/system-services/%s.Accounts1.service" % _OLD_BUS) if _OLD_BUS else ""
OLD_CONF = ("/etc/dbus-1/system.d/%s.Accounts1.conf" % _OLD_BUS) if _OLD_BUS else ""
OLD_POLICY = ("/usr/share/polkit-1/actions/%s.accounts.policy" % _OLD_BUS) if _OLD_BUS else ""
OLD_STATE_DIR = ("/var/lib/" + _OLD_APP) if _OLD_APP else ""                     # copied, renamed .migrated-<date>
RENAME_MANIFEST = STATE_DIR + "/root-rename.json"
RENAME_BACKUP = STATE_DIR + "/root-rename-backup"
RETIRED = tuple(p for p in (OLD_SERVICE, OLD_CONF, OLD_POLICY) if p)             # what --retire-old-names removes (after a backup)
RETIRE_DIR = "/var/backups/nfua-accounts-retire-old-names"
RETIRE_RECORD = RETIRE_DIR + "/record.json"
STATE_FILES = ("descriptions.json", "changes.log")    # what the helper keeps in its state folder
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
ENTRIES = (
    (APP, "User Accounts", "Accounts", "Create and delete accounts, change passwords, account type, name and picture",
     "", "user accounts;nusrmgr.cpl;control userpasswords;accounts;users;password;account type;picture;"),
    (APP + "-netplwiz", "User Accounts (netplwiz)", "Advanced user accounts",
     "Users list, automatic sign-in, reset passwords", " --netplwiz",
     "netplwiz;control userpasswords2;automatic sign-in;autologin;users;reset password;"),
    (APP + "-lusrmgr", "Local Users and Groups", "Local Users and Groups", "Users and groups of this PC (lusrmgr.msc)",
     " --lusrmgr", "lusrmgr.msc;local users and groups;groups;users;members;"),
)


HARNESS_MARKERS = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_HIDDEN", "NFUA_COMMON_RESTART_TEST")
OLD_CONFIG_NOTE = "old-config-renamed.json"     # in the new folder: what install.py renamed (for --undo)


AGENT_ENV_BPREFIXES = tuple(p.encode() for p in automation.prefixes())


def agent_ancestor_problem(proc="/proc", pid=None, max_depth=128):
    """Walk /proc/<pid>/environ from parent up to pid 1 before invoking sudo.
    Unreadable parents owned by another uid (e.g. root-owned lightdm) are skipped when euid != 0;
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


def automation_refusal(opts, ancestors=False):
    if "--dry-run" in opts:
        return None
    lab = automation.label()
    if automation.in_environ():
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (lab, lab))
    if ancestors and not FAKE_ROOT:
        why = agent_ancestor_problem()
        if why:
            return ("install.py: started from an %s (%s): run it yourself in a terminal "
                    "(an %s may only use --dry-run and --status)" % (lab, why, lab))
    return None


def real_home():
    return os.path.realpath(__import__("pwd").getpwuid(os.getuid()).pw_dir)


def in_harness():
    return [k for k in HARNESS_MARKERS if legacy.getenv(k)]     # the harness's old marker names too


def user_part_refusal(opts):
    """Inside a test harness the user part must write into the throwaway HOME, never the real one."""
    if "--dry-run" in opts:
        return None
    if in_harness() and os.path.realpath(os.path.expanduser("~")) == real_home():
        return "install.py: refusing: inside a test harness (%s) with the real HOME" % ", ".join(in_harness())
    return None


def root_refusal(opts):
    """None when the system part may run. Real sudo only from the user's own terminal: never inside a test
    harness, never with a HOME that is not the user's real home; a fake root (tests) must be a real
    throwaway folder, never "/"."""
    if "--dry-run" in opts:
        return None
    if FAKE_ROOT:
        if not os.path.isabs(FAKE_ROOT) or os.path.realpath(FAKE_ROOT) == "/" or not os.path.isdir(FAKE_ROOT):
            return "install.py: refusing: NFUA_ACCOUNTS_ROOT %r is not a throwaway folder" % FAKE_ROOT
        return None
    if in_harness():
        return ("install.py: refusing the real system part inside a test harness (%s): tests use "
                "NFUA_ACCOUNTS_ROOT" % ", ".join(in_harness()))
    if os.path.realpath(os.path.expanduser("~")) != real_home():
        return "install.py: refusing the real system part: HOME is not your real home folder"
    return automation_refusal(opts, ancestors=True)


def install(opts):
    dry = "--dry-run" in opts
    why = automation_refusal(opts) or user_part_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    run = os.path.join(HERE, "run.py")
    if dry:
        ins = installer.Installer(APP, here=HERE, state_file=os.devnull)     # paths only: writes nothing
        print("Your part:")
        print("  would write %s (runs %s)" % (ins.bin(APP), run))
        for name, title, _g, _c, args, _k in ENTRIES:
            print("  would write %s (%s, runs %s%s)" % (ins.applications(name), title, ins.bin(APP), args))
        print("  would write the icon %s in sizes %s" % (APP, ", ".join(str(s) for s in SIZES)))
        print("  would copy the old settings folder to %s once, then rename the old one" % wire.config_dir())
        print("Nothing of the system is changed. Done (dry run: nothing changed).")
        return True
    wire.migrate()                       # before the state file makes the new folder (the old state comes along)
    retire_old_config()
    ins = new_installer()
    ins.launcher(APP, ["/usr/bin/python3", run])
    entries_and_icons(ins, ins.bin(APP))
    for old in wire.old_names():         # nothing under an old name is created (wave 2c)
        for path in (ins.bin(old), ins.applications(old)):
            forget_if_gone(ins, path)    # an old link / alias the clean-up already moved away
        for suffix in ("-netplwiz", "-lusrmgr"):      # no caller: the new entries replace them
            retire_file(ins, ins.applications(old + suffix))
        for size in SIZES:
            retire_file(ins, ins.icon_path(old, size))
    ins.finish()
    print("Done. Open it: %s (User Accounts), %s --netplwiz, %s --lusrmgr." % (APP, APP, APP))
    return True


def entries_and_icons(ins, command):
    """The three menu entries (nusrmgr.cpl, netplwiz, lusrmgr.msc) and the icon through INS (the user's Installer
    or the package's Stage; both have desktop_entry / icon_file); COMMAND = what they run
    (~/.local/bin/nfua-accounts, or the packaged nfua-accounts)."""
    for name, title, generic, comment, args, keywords in ENTRIES:
        ins.desktop_entry(name, Name=title, GenericName=generic, Comment=comment, Exec=command + args,
                          Icon=APP, Terminal=False, StartupNotify=False, Categories="System;Settings;",
                          Keywords=keywords, StartupWMClass=APP)
    import appicon                       # the user's set picture (slot accounts.app), byte for byte
    appicon.install(ins, APP, SIZES)


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder
# move, no sudo). The stage 2 helper goes to /usr/libexec/nfua under the name it has today (paths.helper_path gives
# the same name in both layouts), bus-activated from /usr/share/dbus-1/system-services, its bus policy in
# /usr/share/dbus-1/system.d and its polkit actions in /usr/share/polkit-1/actions (plan 3.3); its state folder
# /var/lib/nfua-accounts is made by the helper at its first change. AccountsService and polkit come from their
# own packages (Depends).
PKG_BUS = "io.github.nfuaos.Accounts1"
PKG_POLKIT = "io.github.nfuaos.accounts"
PKG_HELPER = "/usr/libexec/nfua/nfua-accounts-helper"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system", "helper", "docs")
SYSTEM_SKIP_FILES = ("install.py", ".git")       # the installer (and its root steps), a worktree's link file


def packaged():
    """The package's helper when it is installed (under the fake root in tests), else None."""
    return PKG_HELPER if os.path.exists(R(PKG_HELPER)) else None


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entries_and_icons(st, APP)
    name = os.path.basename(PKG_HELPER)
    st.helper(name, source=os.path.join(HERE, "helper", "accounts_helper.py"))
    st.dbus_system_service(PKG_BUS, "/usr/bin/python3 -I -B " + st.helper_path(name))
    st.dbus_policy(PKG_BUS, source=os.path.join(HERE, "system", PKG_BUS + ".conf"))
    st.polkit(PKG_POLKIT, source=os.path.join(HERE, "system", PKG_POLKIT + ".policy"))
    return 0


def new_installer():
    return installer.Installer(APP, here=HERE, state_file=wire.config_dir("install-state.json"))


def old_paths(ins):
    """The old command and old main menu id (the names only the clean-up removes)."""
    return {p for old in wire.old_names() for p in (ins.bin(old), ins.applications(old))}


def forget_if_gone(ins, path):
    """An old-name file an earlier install made that is gone now (the clean-up moved it away):
    its record is dropped, so --status does not call it missing and --undo does not miss it. One
    still there is left alone (record kept: --undo removes it, as before the rename)."""
    rec = ins.state["files"].get(path)
    if rec is not None and not os.path.lexists(path) and rec.get("before", {}).get("kind") == "absent":
        del ins.state["files"][path]


def retire_file(ins, path):
    """An old-name file an earlier install put there (in the state it brought along) and nobody
    needs any more: removed, as its own undo would (only while it is still ours and was absent
    before; anything else is left alone)."""
    rec = ins.state["files"].get(path)
    if rec is None or rec.get("before", {}).get("kind") != "absent":
        return
    if os.path.lexists(path):
        if not ins._is_ours(path, rec):
            return
        os.unlink(path)
        ins.say("removed", path)
    if path.endswith(".desktop"):
        ins.touched_desktop = True
    else:
        ins.touched_icons = True
    del ins.state["files"][path]


def retire_old_config(now=None):
    """Once the old settings folder (~/.config/<old name>) was copied to the new one, rename it to
    <old>.migrated-<date> (never deleted). Recorded in the new folder for --undo."""
    from nfua_common import config
    done = []
    src = paths.migrated_from(wire.FILES)
    for old in wire.old_names():
        p = os.path.join(config.config_home(), old)
        if not os.path.isdir(p) or os.path.islink(p):
            continue
        if not src or os.path.realpath(src) != os.path.realpath(p):
            continue                                  # never copied from here: leave it alone
        stamp = time.strftime("%Y%m%d", time.localtime(now))
        to, n = "%s.migrated-%s" % (p, stamp), 1
        while os.path.lexists(to):
            n += 1
            to = "%s.migrated-%s-%d" % (p, stamp, n)
        os.rename(p, to)
        done.append({"from": p, "to": to})
    if done:
        note = wire.config_dir(OLD_CONFIG_NOTE)
        try:
            with open(note) as f:
                have = json.load(f)
        except (OSError, ValueError):
            have = []
        with open(note, "w") as f:
            json.dump(have + done, f, indent=1)
    return done


def restore_old_config():
    """--undo: the renamed old settings folder gets its old name back."""
    note = wire.config_dir(OLD_CONFIG_NOTE)
    try:
        with open(note) as f:
            moves = json.load(f)
    except (OSError, ValueError):
        return []
    back = []
    for m in reversed(moves):
        if os.path.isdir(m["to"]) and not os.path.lexists(m["from"]):
            os.rename(m["to"], m["from"])
            back.append(m["from"])
    os.remove(note)
    return back


def undo(opts=frozenset()):
    why = automation_refusal(opts) or user_part_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    if "--dry-run" in opts:
        print(json.dumps(new_installer().status(), indent=1))
        print("would remove the files listed above and give the old settings folder its name back "
              "(dry run: nothing changed)")
        return True
    ok = new_installer().undo() is not False
    for p in restore_old_config():
        print("restored the settings folder %s" % p)
    return ok


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source_bytes(src):
    path = src if os.path.isabs(src) else os.path.join(HERE, src)
    with open(path, "rb") as f:
        return f.read()


def helper_items():
    """[(dest, source_path, mode)] for local --helper installs (includes automation.txt next to HELPER)."""
    return list(ROOT_FILES) + [(HELPER_DATA, automation.DATA_FILE, 0o644)]


def file_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def manifest_path():
    return wire.data_dir("install-root.json")


def read_manifest():
    """The helper's manifest; one from before the rename is read in the old data folder (an install
    or undo copies that folder over first, wire.migrate)."""
    for p in [manifest_path()] + [os.path.join(installer.data_home(), old, "install-root.json")
                                  for old in wire.old_names()]:
        try:
            with open(p) as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return {}


def root_run(argv, dry):
    """One command as root: sudo for real, plain inside a fake root (tests) or when already root."""
    if dry:
        print("  would run: %s" % " ".join(argv))
        return 0
    why = root_refusal(frozenset())
    if why:
        raise SystemExit(why)
    cmd = list(argv) if (FAKE_ROOT or os.geteuid() == 0) else ["sudo"] + list(argv)
    return subprocess.run(cmd).returncode


def root_write(dest, data, mode, dry):
    path = R(dest)
    if dry:
        print("  would write %s (%d bytes, mode %o, root)" % (dest, len(data), mode))
        return True
    why = root_refusal(frozenset())
    if why:
        raise SystemExit(why)
    if FAKE_ROOT or os.geteuid() == 0:
        os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
        with open(path + ".tmp", "wb") as out:
            out.write(data)
        os.chmod(path + ".tmp", mode)
        os.replace(path + ".tmp", path)
        return True
    with tempfile.NamedTemporaryFile(delete=False, prefix="nfua-acc-") as f:
        f.write(data)
        tmp = f.name
    try:
        return subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp,
                               path]).returncode == 0
    finally:
        os.unlink(tmp)


def reload_bus(dry):
    if FAKE_ROOT:
        if not dry:                      # tests: the stand-in reload is a line in the fake root
            with open(os.path.join(FAKE_ROOT, "dbus-reload.log"), "a") as f:
                f.write("ReloadConfig\n")
        return 0
    return root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus",
                     "/org/freedesktop/DBus", "org.freedesktop.DBus.ReloadConfig"], dry)


def old_root_names():
    """The old root files / folder of an install from before the rename (--root-rename moves them)."""
    return [p for p in (OLD_HELPER, OLD_SERVICE, OLD_CONF, OLD_STATE_DIR) if p and os.path.lexists(R(p))
            and (p != OLD_SERVICE or not is_compat_service())]


def old_names_left():
    """The old names the rename kept for one release, still there (--retire-old-names removes them)."""
    return [p for p in (OLD_SERVICE, OLD_POLICY) if p and os.path.lexists(R(p)) and p not in old_root_names()]


OLD_PREFIX = (_OLD_BUS + ".").encode() if _OLD_BUS else b""     # the old bus name / action id prefix


def old_names_retired():
    """Are the old names retired? Told from what any account can read, since the retirement's record
    sits in a root-only folder (0700) and the user's --status cannot see it: the helper is installed
    under the new names, no old-name file is left, and no installed root file (helper, activation
    file, bus policy, polkit file) names an old bus name or action id. A missing or unreadable new
    file is no proof: False."""
    if old_root_names() or old_names_left() or any(os.path.lexists(R(p)) for p in RETIRED):
        return False
    for dest, _src, _mode in ROOT_FILES:
        try:
            with open(R(dest), "rb") as f:
                if OLD_PREFIX and OLD_PREFIX in f.read():
                    return False
        except OSError:
            return False
    return True


def helper_install(opts):
    dry = "--dry-run" in opts
    why = automation_refusal(opts) or root_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    if packaged():                       # plan 3.3: the package owns the helper (dpkg), never a second copy
        print("install.py --helper: the User Accounts package already has its root helper (%s): nothing to "
              "install; the package manager updates it" % PKG_HELPER, file=sys.stderr)
        return 2
    old, left = old_root_names(), old_names_left()
    if old or left:
        text = ("install.py --helper: the helper is installed under its old names (%s): move it first with\n"
                "    sudo -n python3 %s --root-rename" % (", ".join(old), os.path.join(HERE, "install.py"))) if old else \
               ("install.py --helper: the old names the rename kept for one release are still there (%s): retire "
                "them first with\n    sudo -n python3 %s --retire-old-names" % (", ".join(left),
                                                                          os.path.join(HERE, "install.py")))
        if dry:                          # a dry run says so and succeeds: it only reports
            print("  would refuse: " + text)
            return True
        print(text, file=sys.stderr)
        return 1
    if not dry:
        wire.migrate()                   # an install from before the rename: its manifest comes along
    print("Accounts helper (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "state_created": False}
    for dest, src, mode in helper_items():
        data = source_bytes(src)
        if not root_write(dest, data, mode, dry):
            print("install.py: could not write %s" % dest, file=sys.stderr)
            return False
        man["files"][dest] = sha(data)
    if not os.path.isdir(R(STATE_DIR)):
        if root_run(["install", "-d", "-m", "0755", R(STATE_DIR)] if FAKE_ROOT else
                    ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", STATE_DIR], dry) != 0:
            return False
        man["state_created"] = True
    elif read_manifest().get("state_created"):
        man["state_created"] = True
    reload_bus(dry)
    if dry:
        print("Done (dry run: nothing changed).")
        return True
    os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
    man["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(manifest_path(), "w") as f:
        json.dump(man, f, indent=1)
    print("Done. Groups, Keep Files, \"must change password\" and descriptions now work in User Accounts and "
          "Local Users and Groups (each change asks for your password).")
    return True


def is_compat_service():
    """The old bus name's activation file the rename of 2026-11-25 left for one release: it starts the
    NEW helper copy (one from before the rename starts the old copy)."""
    if not OLD_SERVICE:
        return False
    data = file_bytes(R(OLD_SERVICE))
    if data is None:
        return False
    lines = data.decode("utf-8", "replace").split("\n")
    return ("Exec=/usr/bin/python3 -I -B " + HELPER) in lines or ("Exec=/usr/bin/python3 -I " + HELPER) in lines


def helper_undo(opts):
    dry = "--dry-run" in opts
    why = automation_refusal(opts) or root_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    man = read_manifest()
    ok = True
    gone = [dest for dest, _src, _mode in helper_items()]
    if is_compat_service():
        gone.append(OLD_SERVICE)         # the old name's activation file the rename left for one release
    if OLD_POLICY and os.path.isfile(R(RENAME_MANIFEST)) and os.path.lexists(R(OLD_POLICY)):
        gone.append(OLD_POLICY)          # the old action ids the rename kept for one release
    for dest in gone:
        if os.path.lexists(R(dest)):
            ok = root_run(["rm", "-f", R(dest)], dry) == 0 and ok
    d = os.path.dirname(R(HELPER))
    if os.path.isdir(d) and not os.listdir(d):
        root_run(["rmdir", d], dry)
    if (man.get("state_created") or os.path.isfile(R(RENAME_MANIFEST))) and os.path.isdir(R(STATE_DIR)):
        keep = wire.data_dir("removed-state-" + time.strftime("%Y%m%d-%H%M%S"))
        if dry:
            print("  would copy %s to %s, then remove it" % (STATE_DIR, keep))
        else:
            os.makedirs(keep, exist_ok=True)
            for name in os.listdir(R(STATE_DIR)):
                src = os.path.join(R(STATE_DIR), name)
                if os.path.isfile(src):
                    with open(src, "rb") as a, open(os.path.join(keep, name), "wb") as b:
                        b.write(a.read())
            ok = root_run(["rm", "-r", "--one-file-system", R(STATE_DIR)], dry) == 0 and ok
    reload_bus(dry)
    if not dry and os.path.exists(manifest_path()):
        os.remove(manifest_path())
    print("Accounts helper removed%s." % (" (dry run: nothing changed)" if dry else ""))
    return ok


# --------------------------------------------------------------------------- the root rename (wave 3)
def rename_refusal(opts, flag="--root-rename"):
    """None when --root-rename (or FLAG) may change files. A fake root (tests) must be a real throwaway
    folder; the real root only as root (sudo -n), never with an automation-session or test-harness variable
    in this process's own environment (only its own: the coordinator's launcher decides about the parents)."""
    if "--dry-run" in opts:
        return None
    if FAKE_ROOT:
        if not os.path.isabs(FAKE_ROOT) or os.path.realpath(FAKE_ROOT) == "/" or not os.path.isdir(FAKE_ROOT):
            return "install.py: refusing: NFUA_ACCOUNTS_ROOT %r is not a throwaway folder" % FAKE_ROOT
        return None
    marked = automation.keys()
    if marked:
        return ("install.py %s: started from an %s (%s): run it yourself "
                "(only --dry-run here)" % (flag, automation.label(), marked[0]))
    if in_harness():
        return ("install.py %s: refusing the real system inside a test harness (%s): tests use "
                "NFUA_ACCOUNTS_ROOT" % (flag, ", ".join(in_harness())))
    if os.geteuid() != 0:
        return "install.py %s: run it as root: sudo -n python3 %s %s" % (flag, os.path.join(HERE, "install.py"), flag)
    return None


def _say(dry, text):
    print("  %s%s" % ("would " if dry else "", text))


def _put(path, data, mode):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.chmod(path + ".tmp", mode)
    os.replace(path + ".tmp", path)


def state_shas(folder):
    """{name: sha256} of the helper's state files in FOLDER (a root path)."""
    out = {}
    for n in STATE_FILES:
        data = file_bytes(R(folder + "/" + n))
        if data is not None:
            out[n] = sha(data)
    return out


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def root_rename(opts):
    """Move the helper from its old root names to the new ones (idempotent). Each step is recorded in
    /var/lib/nfua-accounts/root-rename.json, with a copy of every file it replaces or removes, so
    `--root-rename --undo` puts back exactly the old state."""
    dry = "--dry-run" in opts
    why = rename_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    print("User Accounts helper: old root names -> new%s:" % (" (in %s)" % FAKE_ROOT if FAKE_ROOT else ""))
    man = _read_json(R(RENAME_MANIFEST)) or {"created": [], "backup": {}, "state": None, "kept": []}
    steps = 0
    stamp = time.strftime("%Y%m%d-%H%M%S")

    def backup(dest):
        """Copy DEST (a file) into the backup folder once; returns its name there."""
        if dest in man["backup"]:
            return man["backup"][dest]
        name = dest.strip("/").replace("/", "__")
        st = os.lstat(R(dest))
        if not dry:
            _put(os.path.join(R(RENAME_BACKUP), name), file_bytes(R(dest)), 0o600)
        man["backup"][dest] = {"name": name, "mode": stat_mode(st)}
        return name

    # 1. the state folder (first: the backups below live in the new one): copied once, the old one renamed (never deleted)
    if OLD_STATE_DIR and os.path.isdir(R(OLD_STATE_DIR)) and not os.path.islink(R(OLD_STATE_DIR)):
        if os.path.lexists(R(STATE_DIR)) and not (man["state"] or {}).get("copied") and \
                not os.path.isfile(R(RENAME_MANIFEST)):
            print("install.py --root-rename: both %s and %s exist: left as they are" % (OLD_STATE_DIR, STATE_DIR),
                  file=sys.stderr)
        else:
            steps += 1
            to = "%s.migrated-%s" % (OLD_STATE_DIR, stamp[:8])
            n = 1
            while os.path.lexists(R(to)):
                n += 1
                to = "%s.migrated-%s-%d" % (OLD_STATE_DIR, stamp[:8], n)
            _say(dry, "copy %s to %s, then rename the old one to %s" % (OLD_STATE_DIR, STATE_DIR, to))
            if not dry:
                import shutil
                if not os.path.lexists(R(STATE_DIR)):
                    tmp = R(STATE_DIR) + ".copying"
                    if os.path.lexists(tmp):
                        shutil.rmtree(tmp)
                    shutil.copytree(R(OLD_STATE_DIR), tmp, symlinks=True)
                    os.chmod(tmp, 0o755)
                    os.rename(tmp, R(STATE_DIR))
                os.rename(R(OLD_STATE_DIR), R(to))
            man["state"] = {"copied": True, "from": OLD_STATE_DIR, "renamed_to": to}
    elif not os.path.isdir(R(STATE_DIR)):
        steps += 1
        _say(dry, "make %s" % STATE_DIR)
        if not dry:
            os.makedirs(R(STATE_DIR), mode=0o755)
            os.chmod(R(STATE_DIR), 0o755)
        if man["state"] is None:
            man["state"] = {"copied": False, "made": True}
    # 2. the new files (written only when they differ: a second run changes nothing)
    for dest, src, mode in helper_items():
        data = source_bytes(src)
        now = file_bytes(R(dest))
        if now == data:
            continue
        steps += 1
        if now is not None and dest not in man["created"]:
            backup(dest)
            _say(dry, "replace %s (old copy kept for --undo)" % dest)
        else:
            if dest not in man["created"]:
                man["created"].append(dest)
            _say(dry, "write %s" % dest)
        if not dry:
            _put(R(dest), data, mode)
    # 3. the old files the new ones replace: kept in the backup, then removed. Since the old names were
    #    retired (H-02) the old bus name's activation file and the old polkit actions go too: the helper
    #    owns only the new name, so an old activation file could only start a helper that never answers.
    for dest in (OLD_SERVICE, OLD_CONF, OLD_POLICY, OLD_HELPER):
        if dest and os.path.lexists(R(dest)):
            steps += 1
            backup(dest)
            _say(dry, "remove %s (copy kept for --undo)" % dest)
            if not dry:
                os.unlink(R(dest))
    if OLD_HELPER:
        old_dir = os.path.dirname(R(OLD_HELPER))
        if os.path.isdir(old_dir) and not os.listdir(old_dir):
            steps += 1
            _say(dry, "remove the empty folder %s" % os.path.dirname(OLD_HELPER))
            if not dry:
                os.rmdir(old_dir)
            man["old_helper_dir"] = True
    if not steps:
        print("  nothing to do: the helper already has its new names")
        return True
    reload_bus(dry)
    if dry:
        print("Done (dry run: nothing changed).")
        return True
    man["time"] = man.get("time") or time.strftime("%Y-%m-%d %H:%M:%S")
    if "state_after" not in man:         # --undo carries back what changed since (descriptions, log)
        man["state_after"] = state_shas(STATE_DIR)
    _put(R(RENAME_MANIFEST), json.dumps(man, indent=1).encode(), 0o644)
    print("Done. The helper is io.github.nfuaos.Accounts1 now (the old names are gone).")
    return True


def stat_mode(st):
    import stat as _stat
    return _stat.S_IMODE(st.st_mode)


def root_rename_undo(opts):
    """Put back exactly the state before --root-rename: the old files from the backup, the new files
    removed, the old state folder its name back (the new one moved aside to <new>.undone-<time>,
    never deleted: it may hold changes made since)."""
    dry = "--dry-run" in opts
    why = rename_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    man = _read_json(R(RENAME_MANIFEST))
    if man is None:
        print("install.py --root-rename --undo: nothing to undo (no %s)" % RENAME_MANIFEST)
        return True
    if os.path.isfile(R(RETIRE_RECORD)):     # the old state again needs the files the retirement took
        print("install.py --root-rename --undo: the old names were retired since (%s): run\n"
              "    sudo -n python3 %s --retire-old-names --undo\nfirst; nothing changed"
              % (RETIRE_RECORD, os.path.join(HERE, "install.py")), file=sys.stderr)
        return 1
    print("User Accounts helper: back to the old root names%s:" % (" (in %s)" % FAKE_ROOT if FAKE_ROOT else ""))
    backups = {}
    for dest, rec in man["backup"].items():
        backups[dest] = (file_bytes(os.path.join(R(RENAME_BACKUP), rec["name"])), rec["mode"])
        if backups[dest][0] is None:
            print("install.py: the backup of %s is missing: nothing changed" % dest, file=sys.stderr)
            return 1
    for dest in man["created"]:
        if os.path.lexists(R(dest)):
            _say(dry, "remove %s" % dest)
            if not dry:
                os.unlink(R(dest))
    new_dir = os.path.dirname(R(HELPER))
    if os.path.isdir(new_dir) and not os.listdir(new_dir):
        _say(dry, "remove the empty folder %s" % os.path.dirname(HELPER))
        if not dry:
            os.rmdir(new_dir)
    for dest, (data, mode) in backups.items():
        _say(dry, "put back %s" % dest)
        if not dry:
            _put(R(dest), data, mode)
    st = man.get("state") or {}
    after = man.get("state_after") or {}
    carry = {}                           # descriptions / log changed since the rename: they go back too
    for n, h in state_shas(STATE_DIR).items():
        if h != after.get(n):
            carry[n] = file_bytes(R(STATE_DIR + "/" + n))
    if os.path.isdir(R(STATE_DIR)):
        aside, k = "%s.undone-%s" % (STATE_DIR, time.strftime("%Y%m%d-%H%M%S")), 1
        while os.path.lexists(R(aside)):  # two undos in the same second
            k += 1
            aside = "%s.undone-%s-%d" % (STATE_DIR, time.strftime("%Y%m%d-%H%M%S"), k)
        _say(dry, "move %s aside to %s" % (STATE_DIR, aside))
        if not dry:
            os.rename(R(STATE_DIR), R(aside))
    if st.get("copied") and os.path.isdir(R(st["renamed_to"])) and not os.path.lexists(R(OLD_STATE_DIR)):
        _say(dry, "rename %s back to %s" % (st["renamed_to"], OLD_STATE_DIR))
        if not dry:
            os.rename(R(st["renamed_to"]), R(OLD_STATE_DIR))
    for n, data in sorted(carry.items()):
        _say(dry, "copy %s (changed since the rename) to %s" % (n, OLD_STATE_DIR))
        if not dry:
            if not os.path.isdir(R(OLD_STATE_DIR)):
                os.makedirs(R(OLD_STATE_DIR), mode=0o755)
                os.chmod(R(OLD_STATE_DIR), 0o755)
            _put(R(OLD_STATE_DIR + "/" + n), data, 0o644)
    reload_bus(dry)
    print("Done%s." % (" (dry run: nothing changed)" if dry else ": the helper has its old names again"))
    return True


# --------------------------------------------------------------------------- the old names retired (H-02)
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


def root_step_refusal(opts, flag):
    """None when the root step FLAG (--root-rename, --retire-old-names, with or without --undo) may change
    files: the library's automation-session guard first (exit 3), then rename_refusal's rules (fake root a
    throwaway folder; the real root only as root, never with an automation-session or test-harness variable),
    and on the real root no automation session or test harness anywhere in the parent chain (sudo clears the
    environment, so the parents are read too; an unreadable parent refuses). A dry run only reads."""
    if "--dry-run" in opts:
        return None
    automation.refuse("install.py " + flag)                 # exit 3
    why = rename_refusal(opts, flag)
    if why or FAKE_ROOT:
        return why
    who = gated_parent()
    if who:
        return ("install.py %s: refused: process %s is an %s or a test harness (the "
                "user runs this step from the Desktop launcher)" % (flag, who, automation.label()))
    return None


def retire_refusal(opts):
    return root_step_refusal(opts, "--retire-old-names")


def _backup_name(path):
    return path.strip("/").replace("/", "__")


def retire_old_names(opts):
    """Remove the old names the rename kept for one release (the old bus name's activation file, an old
    system.d file, the old polkit actions) and refresh the helper copy and its new files from the repo
    (the helper owns only the new name now). Every file replaced or removed is first copied to
    RETIRE_DIR/<time>/ and recorded in RETIRE_RECORD, so --undo puts back exactly what was there. Then
    the system bus reloads its configuration; nothing is restarted (a helper still running exits after
    60 s idle). A second run changes nothing."""
    dry = "--dry-run" in opts
    me = os.path.join(HERE, "install.py")
    print("User Accounts helper: retire the old names%s:" % (" (in %s)" % FAKE_ROOT if FAKE_ROOT else ""))
    pre = [p for p in (OLD_HELPER, OLD_STATE_DIR) if p and os.path.lexists(R(p))]
    if pre:
        text = ("the helper still has its old root names (%s): move it first with\n"
                "    sudo -n python3 %s --root-rename" % (", ".join(pre), me))
        if dry:
            print("  would refuse: " + text)
            return True
        print("install.py --retire-old-names: " + text, file=sys.stderr)
        return 1
    if not os.path.lexists(R(HELPER)):
        text = ("the helper is not installed (%s): nothing to retire (a fresh install.py --helper uses only the "
                "new names)" % HELPER)
        if dry:
            print("  would refuse: " + text)
            return True
        print("install.py --retire-old-names: " + text, file=sys.stderr)
        return 1
    removes = [p for p in RETIRED if os.path.lexists(R(p))]
    writes = [(dest, source_bytes(src), mode) for dest, src, mode in helper_items()]
    writes = [(dest, data, mode) for dest, data, mode in writes if file_bytes(R(dest)) != data]
    if not removes and not writes:
        print("  nothing to do: no old name is left and the helper files are current")
        return True
    for dest, _data, _mode in writes:
        _say(dry, "%s %s (from the repo; the old copy backed up)" % (
            "write" if os.path.lexists(R(dest)) else "make", dest))
    for p in removes:
        _say(dry, "remove %s (backed up)" % p)
    _say(dry, "reload the system bus configuration (nothing restarted)")
    if dry:
        print("  backups and the record: %s. Done (dry run: nothing changed)." % RETIRE_DIR)
        return True
    rec = _read_json(R(RETIRE_RECORD))
    if rec is None:                      # a half-finished run's record is kept (its "before" stays first)
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backup": time.strftime("%Y%m%d-%H%M%S"),
               "before": {}, "helper_dir": os.path.isdir(R(os.path.dirname(HELPER)))}
    folder = R(RETIRE_DIR + "/" + rec["backup"])
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(R(RETIRE_DIR), 0o700)
    for p in [d for d, _x, _m in writes] + removes:
        if p in rec["before"]:
            continue
        data = file_bytes(R(p))
        if data is None:
            rec["before"][p] = {"kind": "absent"}
        else:
            _put(os.path.join(folder, _backup_name(p)), data, 0o600)
            rec["before"][p] = {"kind": "file", "name": _backup_name(p), "mode": stat_mode(os.lstat(R(p))),
                                "sha256": sha(data)}
    _put(R(RETIRE_RECORD), json.dumps(rec, indent=1).encode(), 0o600)       # before anything changes
    for dest, data, mode in writes:
        _put(R(dest), data, mode)
    for p in removes:
        os.unlink(R(p))
    rec["done"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _put(R(RETIRE_RECORD), json.dumps(rec, indent=1).encode(), 0o600)
    reload_bus(False)
    print("Done. The helper answers only as io.github.nfuaos.Accounts1. Undo: sudo -n python3 %s "
          "--retire-old-names --undo" % me)
    return True


def retire_undo(opts):
    """--retire-old-names --undo: every path in the record back as it was (bytes and mode, or gone),
    the record renamed record.undone-<time>.json (its backups stay), the system bus reloads."""
    dry = "--dry-run" in opts
    print("User Accounts helper: the old names back%s:" % (" (in %s)" % FAKE_ROOT if FAKE_ROOT else ""))
    rec = _read_json(R(RETIRE_RECORD))
    if rec is None:
        print("  nothing to undo (no %s)" % RETIRE_RECORD)
        return True
    folder = R(RETIRE_DIR + "/" + rec["backup"])
    back = {}
    for p, b in rec["before"].items():
        if b["kind"] == "file":
            data = file_bytes(os.path.join(folder, b["name"]))
            if data is None or sha(data) != b["sha256"]:
                print("install.py --retire-old-names --undo: the backup of %s is missing or changed: nothing "
                      "changed" % p, file=sys.stderr)
                return 1
            back[p] = data
    for p, b in sorted(rec["before"].items()):
        if b["kind"] == "file":
            _say(dry, "put back %s" % p)
            if not dry:
                _put(R(p), back[p], b["mode"])
        elif os.path.lexists(R(p)):
            _say(dry, "remove %s" % p)
            if not dry:
                os.unlink(R(p))
    d = R(os.path.dirname(HELPER))
    if not rec.get("helper_dir", True) and os.path.isdir(d) and not os.listdir(d):
        _say(dry, "remove the empty folder %s" % os.path.dirname(HELPER))
        if not dry:
            os.rmdir(d)
    if dry:
        print("  then the system bus reloads. Done (dry run: nothing changed).")
        return True
    stamp, k = time.strftime("%Y%m%d-%H%M%S"), 1
    to = "%s/record.undone-%s.json" % (RETIRE_DIR, stamp)
    while os.path.lexists(R(to)):
        k += 1
        to = "%s/record.undone-%s-%d.json" % (RETIRE_DIR, stamp, k)
    os.rename(R(RETIRE_RECORD), R(to))
    reload_bus(False)
    print("Done: the old names are back as they were (record kept as %s)." % to)
    return True


def status(opts=frozenset()):
    man = read_manifest()
    renamed = _read_json(R(RENAME_MANIFEST)) or {}
    files = {}
    for dest, src, _mode in helper_items():
        path = R(dest)
        entry = {"present": os.path.exists(path),
                 "ours": dest in man.get("files", {}) or dest in renamed.get("created", []) or dest in renamed.get("backup", {})}
        if entry["present"]:
            try:
                with open(path, "rb") as f:
                    entry["current"] = sha(f.read()) == sha(source_bytes(src))
            except OSError:
                entry["current"] = None
        files[dest] = entry
    ui = new_installer()
    old = old_paths(ui)
    user = {p: st for p, st in ui.status() if not (p in old and st == "missing")}   # gone old names: no problem
    out = {"user": user,
           "helper": all(e["present"] for e in files.values()), "helper_files": files,
           "helper_current": (None if not any(files[p]["present"] for p in (HELPER, HELPER_DATA))
                              else all(files[p].get("current") is True for p in (HELPER, HELPER_DATA))),
           "state_dir": os.path.isdir(R(STATE_DIR)),
           "old_root_names": old_root_names(), "old_names_left": old_names_left(),
           "old_names_retired": old_names_retired()}
    if any(files[p]["present"] and files[p].get("current") is False for p in (HELPER, HELPER_DATA)):
        out["note"] = "the installed helper is older than the repo copy: run install.py --helper again"
    if out["old_names_left"]:
        out["note"] = "the old names kept for one release are still there: sudo -n python3 install.py --retire-old-names"
    if out["old_root_names"]:
        out["note"] = "the helper still has its old root names: sudo -n python3 install.py --root-rename"
    if packaged():
        out["packaged"] = PKG_HELPER             # the package's helper (the package manager updates it)
    print(json.dumps(out, indent=1))
    return True


def main(argv):
    if "--retire-old-names" in argv:
        rest = [a for a in argv if a != "--retire-old-names"]
        if [a for a in rest if a not in ("--dry-run", "--undo")]:
            print("usage: sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]", file=sys.stderr)
            return 2
        opts = frozenset(a for a in rest if a == "--dry-run")
        why = retire_refusal(opts)
        if why:
            print(why, file=sys.stderr)
            return 2
        return installer.exit_code((retire_undo if "--undo" in rest else retire_old_names)(opts))
    if "--root-rename" in argv:
        rest = [a for a in argv if a != "--root-rename"]
        opts = frozenset(a for a in rest if a == "--dry-run")
        others = [a for a in rest if a not in ("--dry-run", "--undo")]
        if others:
            print("usage: install.py --root-rename [--undo] [--dry-run]", file=sys.stderr)
            return 2
        why = root_step_refusal(opts, "--root-rename")       # the same gates as --retire-old-names (audit H-3)
        if why:
            print(why, file=sys.stderr)
            return 2
        return installer.exit_code((root_rename_undo if "--undo" in rest else root_rename)(opts))
    return installer.main_flags(argv, install, undo, status,
                                extra={"--helper": helper_install, "--undo-helper": helper_undo},
                                options=("--dry-run",), system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
