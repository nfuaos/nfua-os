#!/usr/bin/env python3
"""Installs the launcher only: ~/.local/bin/nfua-settings, a .desktop entry and its icon in nine sizes (16 ... 256, the user's
"Apps & Admin Tools" picture from icons/app, byte for byte; the System and Mouse entries' icons the user's cp-system / cp-mouse,
also from icons/app) (and one more entry + icon each for the classic System window, `nfua-settings --system`, Mouse
Properties, `nfua-settings --mouse`, and the classic Control Panel, `nfua-settings --control`, the user's cp-control-panel),
each Control Panel item's own picture as nfua-settings-cp-<name> (the names `--list-pages` gives other programs),
plus the sign-in entry of the Display switcher (Win+P), through nfua_common.installer (state in
~/.config/nfua/settings/install-state.json, both cache refreshes). No default handler, no hotkey, no pin (by the brief).

Rebrand phase 4 (wave 1): the app's own folders move to ~/.config/nfua/settings and ~/.local/share/nfua/settings
(copied once, nfua_common.paths.migrate; then the old folders are renamed to <old>.migrated-<date>, never deleted).
No old names are created (wave 2c, KEPT_OLD is empty): an old command link or launcher an earlier install made is left
alone if it is still there (the coordinator removes them); --status shows a removed one as "moved", not missing.

    install.py            install (a second run changes nothing; also over the old names' live state)
    install.py --status   what is installed / missing / changed since
    install.py --undo     puts back exactly what was there before the first install (the old folders renamed back;
                          the root helper removed when this account's --helper put it there)
    install.py --helper   the system part for Display > Graphics (GPU power cap) and Region > Add a format (the
                          formats helper io.github.nfuaos.Locale1), with sudo: root-owned copies of
                          service/gpu_helper.py and service/locale_helper.py in /usr/local/libexec/nfua-settings,
                          their D-Bus and polkit files; on a computer with a battery charge limit file (System >
                          Battery) also the charge-limit helper io.github.nfuaos.ChargeLimit1 (its D-Bus and polkit
                          files) and the boot unit nfua-settings-charge-limit.service (enabled), which puts the kept
                          limit back at every start; elsewhere that part is skipped ("not needed" in --status).
                          Run it again after an update (--status says when it is older).
    --dry-run             with --helper or --undo: says what it would do; changes nothing
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing else (see
                          system() below); --helper refuses on a computer where the package's helpers are installed

Run it as your own user (it asks sudo itself; under sudo it refuses, so its record stays in your home).
Root never runs code from the user's home. Tests: NFUA_SETTINGS_INSTALL_ROOT=<folder> installs the
system part into that folder without sudo; inside a test harness or with a HOME that is not your own,
the real system is never changed.
"""
import hashlib
import json
import os
import pwd
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                         # finds nfua_common  # noqa: E402,F401
from nfua_common import apps, automation, legacy  # noqa: E402
from nfua_common.installer import Installer, main_flags  # noqa: E402

APP = "nfua-settings"
_OLD_APPS = apps.names(APP, kind="folder")[1:]
OLD = _OLD_APPS[0] if _OLD_APPS else ""
SYS = "nfua-settings-system"          # the classic System window
MOUSE = "nfua-settings-mouse"         # the classic Mouse Properties window
CP = "nfua-settings-control"          # the classic Control Panel window (its own class: its own entry)
FAKE_ROOT = os.environ.get("NFUA_SETTINGS_INSTALL_ROOT", "")
LIBEXEC = "/usr/local/libexec/nfua-settings"
ROOT_FILES = (  # (destination, source in the repo, mode)
    (LIBEXEC + "/nfua-settings-gpu-helper", "service/gpu_helper.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Gpu1.service", "system/io.github.nfuaos.Gpu1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Gpu1.conf", "system/io.github.nfuaos.Gpu1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.gpu.policy", "system/io.github.nfuaos.gpu.policy", 0o644),
    (LIBEXEC + "/nfua-settings-locale-helper", "service/locale_helper.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Locale1.service", "system/io.github.nfuaos.Locale1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Locale1.conf", "system/io.github.nfuaos.Locale1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.locale.policy", "system/io.github.nfuaos.locale.policy", 0o644),
)
# System > Battery charge limit: installed only where the computer has a charge limit file (chargelimit_helper.find)
CHARGE_UNIT = "/etc/systemd/system/nfua-settings-charge-limit.service"
CHARGE_FILES = (
    (LIBEXEC + "/nfua-settings-chargelimit-helper", "service/chargelimit_helper.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.ChargeLimit1.service",
     "system/io.github.nfuaos.ChargeLimit1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.ChargeLimit1.conf", "system/io.github.nfuaos.ChargeLimit1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.chargelimit.policy", "system/io.github.nfuaos.chargelimit.policy", 0o644),
    (CHARGE_UNIT, "system/nfua-settings-charge-limit.service", 0o644),
)
CHARGE_WANTS = "/etc/systemd/system/multi-user.target.wants/" + os.path.basename(CHARGE_UNIT)
STATE_DIR = "/var/lib/nfua-settings"
PROJECT_AUTOSTART = "nfua-settings-project"     # the Display switcher's (Win+P) sign-in entry
# old names this install creates (wave 2c, 2026-11-21: none). Earlier installs made the old command link, four
# hidden old launchers and switched the old Win+P sign-in entry off; a re-run leaves whatever of them is still there
# alone (the coordinator removes them), --status shows a moved-out one as "moved", and --undo still restores them.
KEPT_OLD = {}
OLD_PREFIXES = tuple(os.path.join(d, OLD) for d in (
    os.path.join(os.path.expanduser("~"), ".local", "bin"),
    os.path.join(os.path.expanduser("~"), ".local", "share", "applications"),
    os.path.join(os.path.expanduser("~"), ".config", "autostart"))) if OLD else ()


def installer(quiet=False):
    import store
    return Installer(APP, here=HERE, quiet=quiet, state_file=store.own_config("install-state.json"))


def install(opts=frozenset()):
    import store
    moved = store.migrate()                                 # the old config / data folders copied once
    for kind, res in moved.items():
        if isinstance(res, dict) and res.get("done"):
            print("copied %s -> %s" % (store.tilde(res["old"]), store.tilde(res["new"])))
        elif not isinstance(res, dict):
            print("nfua-settings install: %s folder %s" % (kind, res), file=sys.stderr)
    keep_old_record()
    ins = installer()
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    entries_and_icons(ins, ins.bin(APP))
    with open(os.path.join(HERE, "autostart", PROJECT_AUTOSTART + ".desktop"), encoding="utf-8") as f:
        ins.write(ins.autostart_path(PROJECT_AUTOSTART), f.read())
    ins.finish()
    set_aside_old_folders()
    return 0


def entries_and_icons(ins, command):
    """The four menu entries and every icon, through INS (the user's Installer or the package's Stage; both have
    desktop_entry / icon_file); COMMAND = what the entries run (~/.local/bin/nfua-settings, or nfua-settings)."""
    ins.desktop_entry(APP, Name="Settings", Comment="Settings of the shell and its apps",
                      Exec=command + " %u", Icon=APP, Terminal=False, Categories="Settings;",
                      StartupWMClass=APP, Keywords="settings;preferences;taskbar;notifications;")
    import appicon
    appicon.install(ins, APP, appicon.LAUNCHER_SIZES)       # the user's pictures, byte for byte (icons/app)
    ins.desktop_entry(SYS, Name="System", Comment="View basic information about your computer",
                      Exec=command + " --system", Icon=SYS, Terminal=False, Categories="Settings;",
                      StartupWMClass=SYS, Keywords="system;properties;computer;about;sysdm.cpl;")
    appicon.install(ins, SYS, appicon.LAUNCHER_SIZES, name=appicon.SYSTEM)
    ins.desktop_entry(MOUSE, Name="Mouse", Comment="Mouse Properties: buttons, pointers, speed, wheel",
                      Exec=command + " --mouse", Icon=MOUSE, Terminal=False, Categories="Settings;",
                      StartupWMClass=MOUSE, Keywords="mouse;pointer;cursor;wheel;main.cpl;control mouse;")
    appicon.install(ins, MOUSE, appicon.LAUNCHER_SIZES, name=appicon.MOUSE)
    # Control Panel: its own window class, so its own entry (the taskbar matches StartupWMClass and takes the
    # theme icon in every size instead of stretching the window's icon)
    ins.desktop_entry(CP, Name="Control Panel", Comment="Change settings and customise the functionality of your computer",
                      Exec=command + " --control", Icon=CP, Terminal=False, Categories="Settings;System;",
                      StartupWMClass=CP, Keywords="control panel;control;settings;classic;")
    cp_icons = os.path.join(HERE, "assets", "cpicons")
    for z in appicon.LAUNCHER_SIZES:                 # the user's cp-control-panel, byte for byte (no 22 px in the set)
        f = os.path.join(cp_icons, "control-%d.png" % z)
        if os.path.isfile(f):
            ins.icon_file(CP, z, f)
    import cpitems                                   # P2 (Wave B2 M-46): each Control Panel item's own picture by name,
    for name, files in sorted(cpitems.theme_icons().items()):     # so Start / Search show it (--list-pages "icon")
        for z in appicon.LAUNCHER_SIZES:
            if z in files:
                ins.icon_file(name, z, files[z])


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder move,
# no sudo, no systemctl). The three root helpers go to /usr/libexec/nfua (one flat folder), bus-activated from
# /usr/share/dbus-1/system-services with their policy in /usr/share/dbus-1/system.d and the polkit actions in
# /usr/share/polkit-1/actions (plan 3.3); state /var/lib/nfua-settings is made by the helpers at run time. The
# charge-limit boot unit goes to /usr/lib/systemd/system and is NOT enabled (it does nothing on a computer without
# a kept limit: ConditionPathExists). The Display switcher's sign-in entry goes to the NFUA session's own autostart
# folder. Nothing laptop-specific is decided at build time: the package is the same for every computer.
PKG_HELPERS = (  # (bus name, helper name in /usr/libexec/nfua, source, polkit action file id, polkit source)
    ("io.github.nfuaos.Gpu1", "nfua-settings-gpu-helper", "service/gpu_helper.py",
     "io.github.nfuaos.gpu", "system/io.github.nfuaos.gpu.policy"),
    ("io.github.nfuaos.Locale1", "nfua-settings-locale-helper", "service/locale_helper.py",
     "io.github.nfuaos.locale", "system/io.github.nfuaos.locale.policy"),
    ("io.github.nfuaos.ChargeLimit1", "nfua-settings-chargelimit-helper", "service/chargelimit_helper.py",
     "io.github.nfuaos.chargelimit", "system/io.github.nfuaos.chargelimit.policy"),
)
PKG_HELPER_DIR = "/usr/libexec/nfua"
SYSTEM_SKIP = ("shots", "tests", "packaging")
# repo-only files: the installer, the user install's root files (the package stages its own copies with the
# installed paths), the GeoClue permission an administrator adds by hand, a worktree's link file
SYSTEM_SKIP_FILES = ("install.py", ".git", "io.github.nfuaos.*", "nfua-settings-charge-limit.service",
                     "geoclue-nfua-settings.conf")


def packaged_helpers(root=None):
    """The packaged helper programs present under ROOT (default the fake root or /): dpkg owns them."""
    base = root if root is not None else (FAKE_ROOT or "")
    return [PKG_HELPER_DIR + "/" + h[1] for h in PKG_HELPERS if os.path.exists(base + PKG_HELPER_DIR + "/" + h[1])]


def system(st):
    from nfua_common import installer as inst
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=inst.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entries_and_icons(st, APP)
    with open(os.path.join(HERE, "autostart", PROJECT_AUTOSTART + ".desktop"), encoding="utf-8") as f:
        keys = dict(line.split("=", 1) for line in f.read().splitlines() if "=" in line and not line.startswith("#"))
    keys.pop("Type", None)
    st.autostart(PROJECT_AUTOSTART, **keys)
    for bus, name, src, action, policy in PKG_HELPERS:
        # mode 644: python3 -I -B runs it (bus activation, boot unit); a script file with the executable bit but
        # no #! line is a lintian warning, and the bytes stay the repo's (the user install's copies keep 755)
        st.helper(name, source=os.path.join(HERE, src), mode=0o644)
        st.dbus_system_service(bus, "/usr/bin/python3 -I -B " + st.helper_path(name))
        st.dbus_policy(bus, source=os.path.join(HERE, "system", bus + ".conf"))
        st.polkit(action, source=os.path.join(HERE, policy))
    with open(os.path.join(HERE, "system", "nfua-settings-charge-limit.service"), encoding="utf-8") as f:
        unit = f.read()
    old_exec = LIBEXEC + "/nfua-settings-chargelimit-helper"
    if old_exec not in unit:
        raise SystemExit("install.py --system: the charge-limit unit does not run %s" % old_exec)
    unit = unit.replace(old_exec, st.helper_path("nfua-settings-chargelimit-helper"))
    unit = unit.replace("# Installed and enabled by the Settings install.py helper step only on a computer with a charge "
                        "limit file;\n# removed by its undo.",
                        "# Packaged (not enabled): an administrator enables it where the computer has a charge limit file.")
    st.system_unit("nfua-settings-charge-limit.service", unit)
    return 0


OLD_RECORD = ("install-state.%s.json" % OLD) if OLD else ""


def keep_old_record():
    """Any copied legacy folder brings its old install-state.json. Set it aside (OLD_RECORD) so this install
    records the live state as it is now: --undo then puts back exactly that instead of pre-install state."""
    import store
    if not OLD:
        return False
    path = store.own_config("install-state.json")
    try:
        with open(path, encoding="utf-8") as f:
            files = json.load(f).get("files") or {}
    except (OSError, ValueError, AttributeError):
        return False
    bin_dir = os.path.join(os.path.expanduser("~"), ".local", "bin")
    if os.path.join(bin_dir, APP) in files or os.path.join(bin_dir, OLD) not in files:
        return False                                   # already this install's record (or not the old one)
    os.replace(path, store.own_config(OLD_RECORD))
    return True


ASIDE_FILE = "old-folders.json"       # in the new config folder: which old folders install.py renamed (for --undo)


def set_aside_old_folders(now=None):
    """Rename the old config / data folders to <old>.migrated-<date> once their copy is in the new folder
    (never deleted; --undo renames them back)."""
    import store
    old_name = store.old_app()
    if not old_name:
        return []
    now = now or time.strftime("%Y%m%d")
    done = []
    for old, new in ((store.config_home(old_name), store.own_config()), (store.data_home(old_name), store.own_data())):
        if not os.path.isdir(old) or os.path.islink(old) or not os.path.isdir(new):
            continue
        aside = "%s.migrated-%s" % (old, now)
        n = 1
        while os.path.lexists(aside):
            n += 1
            aside = "%s.migrated-%s-%d" % (old, now, n)
        os.rename(old, aside)
        print("renamed %s -> %s" % (store.tilde(old), store.tilde(aside)))
        done.append({"old": old, "aside": aside})
    if done:
        path = store.own_config(ASIDE_FILE)
        rows = _aside_rows() + done
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)
        os.replace(path + ".tmp", path)
    return done


def _aside_rows():
    import store
    try:
        with open(store.own_config(ASIDE_FILE), encoding="utf-8") as f:
            rows = json.load(f)
        return [r for r in rows if isinstance(r, dict) and r.get("old") and r.get("aside")]
    except (OSError, ValueError):
        return []


def put_back_old_folders(now=None):
    """--undo: the renamed old folders back under their old names (only where nothing is there now); the new
    folders then go aside as <new>.undone-<date> (never deleted), so a later install copies the old ones afresh."""
    import store
    rows = _aside_rows()
    if not rows:
        return
    left = []
    for r in rows:
        if os.path.isdir(r["aside"]) and not os.path.lexists(r["old"]):
            os.rename(r["aside"], r["old"])
            print("renamed %s -> %s" % (store.tilde(r["aside"]), store.tilde(r["old"])))
        elif os.path.isdir(r["aside"]):
            left.append(r)
    try:
        if left:
            with open(store.own_config(ASIDE_FILE), "w", encoding="utf-8") as f:
                json.dump(left, f, indent=1)
            return
        os.unlink(store.own_config(ASIDE_FILE))
    except OSError:
        pass
    now = now or time.strftime("%Y%m%d")
    for new in (store.own_config(), store.own_data()):
        if os.path.isdir(new) and not os.path.islink(new):
            aside, n = "%s.undone-%s" % (new, now), 1
            while os.path.lexists(aside):
                n += 1
                aside = "%s.undone-%s-%d" % (new, now, n)
            os.rename(new, aside)
            print("renamed %s -> %s" % (store.tilde(new), store.tilde(aside)))


def status(opts=frozenset()):
    rows = installer(quiet=True).status()
    for path, state in rows:
        if path.startswith(OLD_PREFIXES) and not os.path.lexists(path):
            state = "moved"                              # an old name an earlier install made, since moved out: no problem
        print("%-9s %s" % (state, path))
    if not rows:
        print("not installed")
    for dest, state in helper_status().items():
        print("%-9s %s (root helper)" % (state, dest))
    for dest, ver in helper_versions().items():
        print("version   %s %s (root helper)" % (ver, dest))
    return 0


def helper_versions():
    """VERSION of each installed helper program (the libexec files), "missing" when not there."""
    import re as _re
    out = {}
    here = charge_limit_here()
    for dest, _src, mode in ROOT_FILES + CHARGE_FILES:
        if not dest.startswith(LIBEXEC):
            continue
        if (dest, _src, mode) in CHARGE_FILES and not here and not os.path.exists(R(dest)):
            continue                                 # no charge limit here: that helper is not needed
        try:
            with open(R(dest), encoding="utf-8") as f:
                m = _re.search(r'^VERSION = "([^"]+)"', f.read(), _re.M)
            out[dest] = m.group(1) if m else "?"
        except OSError:
            out[dest] = "missing"
    return out


# ---------------------------------------------------------------- the root helper (sudo, run by the user)
def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_path():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, APP, "install-root.json")


def in_harness():
    """A test harness, or a HOME that is not this account's own."""
    if any(legacy.getenv(k) for k in ("NFUA_HARNESS", "NFUA_COMMON_HIDDEN", "NFUA_TEST_NO_ROOT")):
        return True
    if any(os.environ.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_SETTINGS_CALLS")):
        return True
    try:
        own = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return True
    return os.path.realpath(os.environ.get("HOME") or "/nonexistent") != own


def refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts:
        return None
    if os.geteuid() == 0:                            # under sudo the record would land in root's home (batch 2 lesson)
        return ("install.py: run it as your own user, not under sudo: it asks sudo itself for the system part and "
                "keeps its record in your home")
    if automation.in_environ():
        return ("install.py: started from an automation session: run it yourself in a terminal "
                "(an automation session may only use --dry-run and --status)")
    if in_harness():
        return ("install.py: inside a test harness or with a HOME that is not your own the real system is never "
                "changed (use NFUA_SETTINGS_INSTALL_ROOT)")
    return None


class RealRootRefused(Exception):
    pass


def root_run(argv, dry):
    print("  %s%s" % ("would run: " if dry else "", " ".join(argv)))
    if dry:
        return 0
    why = refusal(frozenset())
    if why:
        raise RealRootRefused(why)
    return subprocess.run(list(argv) if FAKE_ROOT else ["sudo"] + list(argv)).returncode


def root_write(dest, data, mode, dry):
    path = R(dest)
    print("  %s%s (%o)" % ("would write " if dry else "", dest, mode))
    if dry:
        return True
    why = refusal(frozenset())
    if why:
        raise RealRootRefused(why)
    if FAKE_ROOT:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, mode)
        return True
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
        tmp = f.name
    try:
        rc = subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp, path]).returncode
    finally:
        os.unlink(tmp)
    return rc == 0


BUS_RELOAD = ("busctl", "--system", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
              "ReloadConfig")


def reload_bus(dry):
    """The system bus re-reads its policy files (the helpers' .conf written or removed): busctl through sudo, as
    every other root step (the bus may refuse ReloadConfig to a normal user). In a fake root there is no system bus:
    only said. A failed reload is a note, not a failure (the bus also reads the files at its next start)."""
    if FAKE_ROOT:
        print("  %sreload the system bus configuration (fake root: no system bus)" % ("would " if dry else ""))
        return 0
    rc = root_run(list(BUS_RELOAD), dry)
    if rc != 0:
        print("  note: the system bus did not reload its configuration (exit %s); it reads the new files at the next "
              "start" % rc)
    return rc


def charge_limit_here():
    """Does this computer (the fake root in a test) have a battery charge limit file? The helper's own rule."""
    sys.path.insert(0, os.path.join(HERE, "service"))
    try:
        import chargelimit_helper as ch
    finally:
        sys.path.pop(0)
    return ch.find(ch.Ctx(FAKE_ROOT or "/"))[0] is not None


def enable_charge_unit(dry):
    """Enable the boot unit: systemctl through sudo; in a fake root only its wants link (no systemctl at all)."""
    name = os.path.basename(CHARGE_UNIT)
    if FAKE_ROOT:
        print("  %senable %s (link %s)" % ("would " if dry else "", name, CHARGE_WANTS))
        if not dry:
            os.makedirs(os.path.dirname(R(CHARGE_WANTS)), exist_ok=True)
            if not os.path.lexists(R(CHARGE_WANTS)):
                os.symlink(CHARGE_UNIT, R(CHARGE_WANTS))
        return 0
    if root_run(["systemctl", "daemon-reload"], dry) != 0:
        return 1
    return root_run(["systemctl", "enable", name], dry)


def disable_charge_unit(dry):
    name = os.path.basename(CHARGE_UNIT)
    if FAKE_ROOT:
        print("  %sdisable %s" % ("would " if dry else "", name))
        if not dry and os.path.lexists(R(CHARGE_WANTS)):
            os.unlink(R(CHARGE_WANTS))
        return 0
    return root_run(["systemctl", "disable", name], dry)


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def helper(opts=frozenset()):
    if "--status" in sys.argv:                       # install.py --helper --status: read only, no sudo
        for dest, state in helper_status().items():
            print("%-9s %s" % (state, dest))
        for dest, ver in helper_versions().items():
            print("version   %s %s" % (ver, dest))
        return 0
    why = refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 2
    pkg = packaged_helpers()
    if pkg:                                          # plan 3.3: the package owns the helpers (dpkg), never a second copy
        print("install.py --helper: the Settings package already has its root helpers (%s): nothing to install; "
              "the package manager updates them" % ", ".join(pkg), file=sys.stderr)
        return 2
    dry = "--dry-run" in opts
    print("System part for Display > Graphics and Region > Add a format (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    for dest, src, mode in ROOT_FILES:
        with open(os.path.join(HERE, src), "rb") as f:
            data = f.read()
        if not root_write(dest, data, mode, dry):
            print("install.py --helper: could not write %s" % dest, file=sys.stderr)
            return 1
        man["files"][dest] = sha(data)
    if os.path.isfile(automation.DATA_FILE):
        with open(automation.DATA_FILE, "rb") as f:
            adata = f.read()
        adest = LIBEXEC + "/automation.txt"
        if not root_write(adest, adata, 0o644, dry):
            print("install.py --helper: could not write %s" % adest, file=sys.stderr)
            return 1
        man["files"][adest] = sha(adata)
    if charge_limit_here():
        print("Battery charge limit (System > Battery): this computer has a charge limit file:")
        for dest, src, mode in CHARGE_FILES:
            with open(os.path.join(HERE, src), "rb") as f:
                data = f.read()
            if not root_write(dest, data, mode, dry):
                print("install.py --helper: could not write %s" % dest, file=sys.stderr)
                return 1
            man["files"][dest] = sha(data)
        if enable_charge_unit(dry) != 0:
            print("install.py --helper: could not enable %s" % os.path.basename(CHARGE_UNIT), file=sys.stderr)
            return 1
        man["charge_limit"] = True
    else:
        print("  skipped: battery charge limit (this computer has no charge limit file): nothing installed for it")
    if FAKE_ROOT and not dry:
        os.makedirs(R(STATE_DIR), exist_ok=True)
    elif root_run(["install", "-d", "-o", "root", "-g", "root", "-m", "755", R(STATE_DIR)], dry) != 0:
        return 1
    if not dry:
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
    reload_bus(dry)
    print("Done%s. Settings can now change the GPU power cap%s (your password is asked first)."
          % (" (dry run: nothing changed)" if dry else "", " and the battery charge limit" if man.get("charge_limit") else ""))
    return 0


def helper_undo(dry):
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    charge = os.path.exists(R(CHARGE_UNIT)) or os.path.lexists(R(CHARGE_WANTS))
    if charge:
        disable_charge_unit(dry)
    for dest, _s, _m in ROOT_FILES + CHARGE_FILES:
        if os.path.exists(R(dest)) or (dry and (dest, _s, _m) in ROOT_FILES):
            root_run(["rm", "-f", R(dest)], dry)
    root_run(["rm", "-rf", R(LIBEXEC)], dry)
    if charge and not FAKE_ROOT:
        root_run(["systemctl", "daemon-reload"], dry)
    reload_bus(dry)                                  # the removed bus policy files forgotten now
    print("  kept: %s (the original boot unit and the change logs) and the GPU unit itself with its value"
          % STATE_DIR)
    if charge:
        print("  the battery charge limit set now stays until the next restart; then the firmware's own value applies")
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass


def helper_status():
    out = {}
    here = None
    for dest, src, _m in ROOT_FILES + CHARGE_FILES:
        if (dest, src, _m) in CHARGE_FILES and not os.path.exists(R(dest)):
            here = charge_limit_here() if here is None else here
            if not here:
                out[dest] = "not needed"            # no charge limit file on this computer
                continue
        try:
            with open(R(dest), "rb") as f:
                inst = sha(f.read())
        except OSError:
            inst = None
        with open(os.path.join(HERE, src), "rb") as f:
            repo = sha(f.read())
        out[dest] = "missing" if inst is None else ("current" if inst == repo else "older")
    return out


def undo(opts=frozenset()):
    dry = "--dry-run" in opts
    if read_manifest():
        why = refusal(opts)
        if why:
            print(why, file=sys.stderr)
            return 2
        helper_undo(dry)
    if dry:
        print("install.py --undo: the user part would be removed")
        return 0
    ok = installer().undo()
    put_back_old_folders()
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        if sys.argv[1:] in (["--helper", "--status"], ["--status", "--helper"]):
            rc = helper()                            # read-only report of the root helpers and their versions
        else:
            rc = main_flags(sys.argv[1:], install, undo, status, extra={"--helper": helper}, options=("--dry-run",),
                            system=system, app=APP)
    except RealRootRefused as e:
        print(e, file=sys.stderr)
        rc = 2
    sys.exit(rc)
