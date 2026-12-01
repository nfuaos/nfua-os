#!/usr/bin/env python3
"""Install Disk Management's root helper (the system part). Run it yourself in a terminal.

    install_helper.py              with sudo: the helper (a root-owned copy of service/dmservice.py in
                                   /usr/local/libexec/nfua-diskmgmt/), its D-Bus activation and bus
                                   policy, the polkit actions io.github.nfuaos.diskmgmt.*. Then Disk
                                   Management and the Explorer see whether another OS left an NTFS
                                   drive in Fast Startup, Action > NTFS Driver works, and startup
                                   auto-mount (/etc/fstab) management works cleanly via polkit.
    install_helper.py --dry-run    says everything it would do; changes nothing
    install_helper.py --status     what is installed, and whether the installed helper is this version
    install_helper.py --undo       removes exactly what it put there; /var/lib/nfua-diskmgmt (backups of
                                   mount_options.conf, the log) is copied to ~/.local/share/nfua-diskmgmt/
                                   first. A driver choice stays in /etc/udisks2/mount_options.conf (choose
                                   ntfs3 in the window before the undo to go back to udisks' defaults).
(install.py --helper / --helper-undo / --helper-status run the same.)
On a computer with the Disk Management package (its helper in /usr/libexec/nfua) the install refuses (exit 2):
the package manager owns the helper there.

Run it as your own user, NEVER under sudo: every mode refuses to run as root (it asks sudo itself and keeps
its install record in your home). A system file that exists without that record stops the install before
anything is written (exit 1, "NOT installed"), never a silent "Done".

Installing changes no setting and no mount: the driver stays as it is until you choose another one
in the window. Root never runs code from this folder: the helper is a root-owned copy.
"""

import hashlib
import json
import os
import pwd
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402
from nfua_common import automation, legacy  # noqa: E402


def _in_agent_env():
    return automation.in_environ()


def _legacy_harness_marks():
    out = []
    for k in ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_HIDDEN"):
        out.extend(legacy.old("env", k))
    out.extend(legacy.old("shvar", "NFUA_NO_BUS"))
    return tuple(dict.fromkeys(out))


APP = "nfua-diskmgmt"
FAKE_ROOT = os.environ.get("NFUA_DISKMGMT_INSTALL_ROOT", "")        # tests: a throwaway tree, no sudo
SERVICE = "/usr/local/libexec/nfua-diskmgmt/nfua-diskmgmt-service"
HELPER_DIR = os.path.dirname(SERVICE)
ROOT_FILES = (  # (destination, source in the repo, mode)
    (SERVICE, "service/dmservice.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.DiskMgmt1.service",
     "system/io.github.nfuaos.DiskMgmt1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.DiskMgmt1.conf", "system/io.github.nfuaos.DiskMgmt1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.diskmgmt.policy",
     "system/io.github.nfuaos.diskmgmt.policy", 0o644),
)
COMMON_STUB = b"# NFUA helper bundle\n"
COMMON_FILES = (  # minimal stdlib-only nfua_common.automation bundle for dev --helper (never --system --destdir)
    (HELPER_DIR + "/nfua_common/__init__.py", None, 0o644),
    (HELPER_DIR + "/nfua_common/automation.py", "nfua_common/automation.py", 0o644),
    (HELPER_DIR + "/nfua_common/data/automation.txt", "nfua_common/data/automation.txt", 0o644),
)


def helper_files():
    """System files managed by `install_helper.py` (never used by `--system`, where python3-nfua-common is packaged)."""
    return list(ROOT_FILES) + list(COMMON_FILES)


STATE_DIR = "/var/lib/nfua-diskmgmt"
# NFUA OS M3 (plan 3.3): the package's copy of the helper; where it is installed the package manager owns the
# helper, its bus and polkit files, and this script installs no second copy
PACKAGED_HELPER = "/usr/libexec/nfua/nfua-diskmgmt-service"
HARNESS_MARKS = ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY",
                 "NFUA_DISKMGMT_FAKE") + _legacy_harness_marks()


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def manifest_path():
    return os.path.join(data_home(), APP, "install-root.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def harness_reason():
    """Why the real system (sudo) must not be touched from here, or None."""
    marks = [k for k in HARNESS_MARKS if os.environ.get(k)]
    if "/nonexistent/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""):
        marks.append("DBUS_SESSION_BUS_ADDRESS (the harness's no-bus address)")
    if marks:
        return "a test harness is running (%s)" % ", ".join(marks)
    home = os.environ.get("HOME", "")
    if os.path.realpath(home or "/nonexistent") != os.path.realpath(real_home()):
        return "HOME is %s, not your real home %s" % (home, real_home())
    return None


def root_refusal():
    """Refuse every mode as root (sudo, pkexec, a root shell). This script runs as the user and asks sudo itself
    for each system file; its install record lives in the user's home. As root it would read root's home, find no
    record, leave every existing file alone and look like it worked (Batch 1, 2026-11-26). Resolving the user from
    SUDO_UID instead would make root trust an environment variable and a user-writable record for what it deletes
    (--undo), and would still miss pkexec / root shells: refusing is the safer choice."""
    if os.geteuid() != 0:
        return None
    return ("install_helper.py: do not run this under sudo or as root. Run it as your own user in a terminal:\n"
            "    python3 %s        (or install.py --helper)\n"
            "It keeps its install record in your home and asks for the sudo password itself for each system "
            "file. Nothing was changed." % os.path.join(HERE, "install_helper.py"))


def refusal(dry):
    if FAKE_ROOT or dry:
        return None
    if _in_agent_env():
        lab = automation.label()
        return ("install_helper.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (lab, lab))
    why = harness_reason()
    if why:
        return ("install_helper.py: refusing to change the real system: %s. Tests set NFUA_DISKMGMT_INSTALL_ROOT "
                "(a fake root)." % why)
    return None


def _sudo_gate():
    why = harness_reason()
    if FAKE_ROOT or why or _in_agent_env():
        raise SystemExit("install_helper.py: sudo refused (%s)"
                         % (why or ("fake root" if FAKE_ROOT else automation.label())))


def sudo(argv):
    """The ONE place that calls sudo; refuses inside a test harness, an automation session or a fake root."""
    _sudo_gate()
    return subprocess.run(["sudo"] + list(argv)).returncode


def root_read_pipe(argv):
    """A root command whose output this (user) process reads: sudo for real, plain in the fake root."""
    if not FAKE_ROOT:
        _sudo_gate()
        argv = ["sudo"] + list(argv)
    return subprocess.Popen(list(argv), stdout=subprocess.PIPE)


def source_bytes(src):
    if src is None:
        return COMMON_STUB
    if src.startswith("nfua_common/"):
        with open(os.path.join(wire.library_dir(), src), "rb") as f:
            return f.read()
    with open(os.path.join(HERE, src), "rb") as f:
        return f.read()


def root_run(argv, dry):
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
    if FAKE_ROOT:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "wb") as out:
            out.write(data)
        os.chmod(path + ".tmp", mode)
        os.replace(path + ".tmp", path)
        return True
    with tempfile.NamedTemporaryFile(delete=False, prefix="nfua-dm-") as f:
        f.write(data)
        tmp = f.name
    try:
        return sudo(["install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp, path]) == 0
    finally:
        os.unlink(tmp)


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def reload_bus(dry):
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus",
                  "/org/freedesktop/DBus", "org.freedesktop.DBus.ReloadConfig"], dry)


def packaged():
    """The package's helper when it is installed (under the fake root in tests), else None."""
    return PACKAGED_HELPER if os.path.exists(R(PACKAGED_HELPER)) else None


def install(dry=False):
    why = refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 1
    if packaged():
        print("install_helper.py: the Disk Management package already has its root helper (%s): nothing to "
              "install; the package manager updates it" % PACKAGED_HELPER, file=sys.stderr)
        return 2
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    old = read_manifest()
    files = helper_files()
    foreign = [dest for dest, _src, _mode in files
               if os.path.exists(R(dest)) and dest not in old.get("files", {})]
    if foreign:
        # Checked for every file before anything is written: never a half-installed helper, never "Done".
        for dest in foreign:
            print("  %s exists and was not put there by install_helper.py (no record of it in %s)" %
                  (dest, manifest_path()), file=sys.stderr)
        print("NOT installed: %d of %d system files are not ours to replace, so %s. If they come from an "
              "earlier run of this script whose record is gone, remove them with sudo rm (listed above) and "
              "run it again; install_helper.py --status shows what is there." %
              (len(foreign), len(files), "nothing would be changed" if dry else "nothing was changed"),
              file=sys.stderr)
        return 1
    man = {"files": {}}
    for dest, src, mode in files:
        data = source_bytes(src)
        if not root_write(dest, data, mode, dry):
            print("  FAILED to write %s" % dest)
            return 1
        man["files"][dest] = sha(data)
    reload_bus(dry)
    if not dry:
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
    print("  No setting and no mount is changed (the NTFS driver stays %s until you choose in the window)." %
          _driver_now())
    print("Done%s." % (" (dry run: nothing changed)" if dry else ""))
    return 0


def _driver_now():
    try:
        import ntfs
        return ntfs.driver_info()["driver"]
    except Exception:                                    # noqa: BLE001 - only a word in a message
        return "as it is"


def keep_state_copy(dry):
    """Copy /var/lib/nfua-diskmgmt into a NEW private folder of yours before --undo removes it. Root only READS
    (`sudo tar --create` to a pipe); this process, as you, unpacks it into a folder it has just made itself
    (mkdtemp: 0700, a name nobody can guess beforehand). No root cp / chown into your home, so a link or
    folder planted at a predictable name there can never make root write or chown somewhere else (H-3)."""
    src = R(STATE_DIR)
    if not os.path.isdir(src):
        return None
    parent = os.path.join(data_home(), APP)
    prefix = "removed-state-" + time.strftime("%Y%m%d-%H%M%S") + "-"
    if dry:
        print("  would copy %s to a new private folder %s (yours; root only reads it)" %
              (STATE_DIR, os.path.join(parent, prefix + "XXXXXXXX")))
        return os.path.join(parent, prefix + "XXXXXXXX")
    os.makedirs(parent, exist_ok=True)
    dest = tempfile.mkdtemp(prefix=prefix, dir=parent)
    skipped, err = [], ""
    proc = root_read_pipe(["tar", "--create", "--file=-", "--directory=" + src, "--", "."])
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            for member in tf:
                try:
                    tf.extract(member, dest, filter="data")
                except tarfile.FilterError as e:     # a link out of the folder, a device file...: not copied
                    skipped.append("%s (%s)" % (member.name, e))
    except (tarfile.TarError, OSError) as e:
        err = str(e)
    finally:
        proc.stdout.close()
        rc = proc.wait()
    if rc != 0 or err or skipped:
        print("  could NOT copy %s completely (%s), so it stays where it is; the partial copy is in %s" %
              (STATE_DIR, err or ("tar exit %d" % rc if rc else "skipped: " + ", ".join(skipped)), dest),
              file=sys.stderr)
        return None
    os.chmod(dest, 0o700)                        # unpacking "." gave it the source folder's mode
    return dest


def undo(dry=False):
    why = refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 1
    ok = True
    man = read_manifest()
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    recorded = man.get("files", {}) if isinstance(man.get("files"), dict) else {}
    files = helper_files()
    # The record is in YOUR home (anyone running as you can edit it): it only says WHICH of this helper's own
    # files (helper_files(), fixed here) were put there. A path that is not one of them is never handed to sudo rm.
    ours = {dest for dest, _src, _mode in files}
    for extra in sorted(str(k) for k in recorded if k not in ours):
        print("  ignored %r in %s: not one of this helper's files, never removed" % (extra, manifest_path()),
              file=sys.stderr)
    for dest, _src, _mode in files:
        if dest in recorded and os.path.lexists(R(dest)) and root_run(["rm", "-f", "--", R(dest)], dry) != 0:
            ok = False
    for d in (HELPER_DIR + "/nfua_common/data", HELPER_DIR + "/nfua_common", HELPER_DIR):
        if os.path.isdir(R(d)):
            root_run(["rmdir", "--ignore-fail-on-non-empty", "--", R(d)], dry)
    copy = keep_state_copy(dry)
    if os.path.exists(R(STATE_DIR)) and (copy or not os.listdir(R(STATE_DIR))):
        if root_run(["rm", "-rf", "--", R(STATE_DIR)], dry) != 0:
            ok = False
        elif copy and not dry:
            print("  %s removed; a copy is in %s" % (STATE_DIR, copy))
    elif os.path.exists(R(STATE_DIR)):
        ok = False                               # not copied: kept in place, and the undo says it did not finish
    reload_bus(dry)
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    if os.path.exists(R("/etc/udisks2/mount_options.conf")):
        print("  /etc/udisks2/mount_options.conf stays (your NTFS driver choice).")
    return 0 if ok else 1


def status():
    man = read_manifest()
    files = {}
    for dest, src, _mode in helper_files():
        path = R(dest)
        e = {"present": os.path.exists(path), "ours": dest in man.get("files", {})}
        if e["present"]:
            try:
                with open(path, "rb") as f:
                    e["current"] = sha(f.read()) == sha(source_bytes(src))
            except OSError:
                e["current"] = None
        files[dest] = e
    out = {"system": files, "installed": all(f["present"] for f in files.values()),
           "service_current": files[SERVICE].get("current"), "state_dir": os.path.isdir(R(STATE_DIR))}
    if files[SERVICE]["present"] and files[SERVICE].get("current") is False:
        out["note"] = "the installed helper is older than the repo copy: run install_helper.py again"
    if packaged():
        out["packaged"] = PACKAGED_HELPER            # the package's helper (the package manager updates it)
    print(json.dumps(out, indent=1))
    return 0


def main(argv):
    why = root_refusal()
    if why:
        print(why, file=sys.stderr)
        return 1
    dry = "--dry-run" in argv
    rest = [a for a in argv if a != "--dry-run"]
    if rest == []:
        return install(dry)
    if rest == ["--undo"]:
        return undo(dry)
    if rest == ["--status"] and not dry:
        return status()
    print("usage: install_helper.py [--dry-run] [--undo | --status]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
