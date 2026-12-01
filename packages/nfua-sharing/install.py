#!/usr/bin/env python3
"""Install network folder sharing (nfua-sharing). Run it yourself in a terminal.

    install.py              your part: ~/.local/bin/nfua-sharing, the menu entry "Advanced sharing
                            settings", the icons; legacy aliases stay while callers exist
                            (OLD_ALIASES); legacy config / data folders are copied to
                            ~/.config/nfua/sharing and ~/.local/share/nfua/sharing, then renamed
                            to <old>.migrated-<date> (never deleted; --undo puts them back).
                            The system part, with sudo: the root service (io.github.nfuaos.Sharing1,
                            /usr/local/libexec/nfua-sharing), its D-Bus and polkit files,
                            /var/lib/nfua-sharing, a drop-in that keeps wsdd-server (Network
                            discovery) on the LAN card, the Samba settings file
                            /etc/samba/nfua-sharing.conf (password protected sharing ON, user shares
                            allowed, private networks only) and ONE line in /etc/samba/smb.conf that
                            reads it (at the end of [global]; a backup of smb.conf is kept, testparm
                            must accept the result).
    install.py --dry-run    says everything it would do; changes nothing
    install.py --status     what is installed, and whether the installed service is this version
    install.py --undo       removes exactly what install.py put there (your part, the service files,
                            the include line, the settings file, /var/lib/nfua-sharing after a copy
                            to ~/.local/share/nfua/sharing/). Shares, smbd / wsdd and your network
                            password are left as they are; the commands to stop them are printed.
    install.py --user [--undo] [--dry-run]
                            only your part (no sudo, no system file); --undo puts your files and
                            old folders back as they were before it.
    sudo -n python3 install.py --root-rename [--undo] [--dry-run]
                            rename wave 3: a system part installed under the legacy names
                            moves to io.github.nfuaos.Sharing1 / nfua-sharing in one step; --undo
                            puts back exactly the state before (record in /var/backups/nfua-sharing-root-rename).
                            Refused with an automation-session or test-harness variable unless NFUA_SHARING_ROOT is set.
    sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]
                            the old names the rename of 2026-11-25 kept for one release (the old bus
                            name's activation file, any old system.d file, old polkit ids in the policy)
                            go: every file it replaces or removes is backed up in
                            /var/backups/nfua-sharing-retire-old-names first,
                            the service copy and its bus / polkit files are refreshed (new name only),
                            the system bus reloads; --undo puts back exactly what was there.

    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package's layout under DIR and nothing else
                            (see system() below); install.py (and --dry-run) refuses on a computer where the
                            package's service is installed (the package manager owns it; --user still works)

Install never starts or stops smbd or wsdd, never shares a folder and never sets a password:
those are your clicks in the windows. Root never runs code from your home folder: the service is a
root-owned copy, refreshed only by running install.py again.
"""

import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "service"))
import sharenames as N                     # noqa: E402
N.use_library()
from nfua_common import automation, installer, legacy, paths   # noqa: E402
import sharingservice as svc               # noqa: E402

APP = N.APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
FAKE_ROOT = N.env("ROOT", "")                                # tests: a throwaway tree, no sudo
OLD_APP = N.old_name()
OLD_PREFIX_STR = (legacy.old("name", "io.github.nfuaos") or [""])[0]
# Old-name files still installed because callers outside this repo use them (wave 2 of the rename
# removes them once those callers use the new name): path kind -> (name, callers).
OLD_ALIASES = {
    "command": (OLD_APP, "nfua-compmgmt + nfua-settings (legacy command alias)"),
    "launcher": (OLD_APP + ".desktop", "nfua-explorer + nfua-shell (legacy desktop alias)"),
} if OLD_APP else {}
SERVICE = "/usr/local/libexec/nfua-sharing/nfua-sharing-service"
SERVICE_DIR = os.path.dirname(SERVICE)
DBUS_SERVICE = "/usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service"
# the old bus name's activation file: before the rename it started the old service copy; the rename of
# 2026-11-25 pointed it at the new copy for one release; --retire-old-names (and the rename since) removes it
OLD_DBUS_SERVICE = ("/usr/share/dbus-1/system-services/%s.Sharing1.service" % OLD_PREFIX_STR) if OLD_PREFIX_STR else ""
DBUS_CONF = "/etc/dbus-1/system.d/io.github.nfuaos.Sharing1.conf"
POLICY = "/usr/share/polkit-1/actions/io.github.nfuaos.sharing.policy"
ROOT_FILES = (  # (destination, source in the repo, mode)
    (SERVICE, "service/sharingservice.py", 0o755),
    (DBUS_SERVICE, "system/io.github.nfuaos.Sharing1.service", 0o644),
    (DBUS_CONF, "system/io.github.nfuaos.Sharing1.conf", 0o644),
    (POLICY, "system/io.github.nfuaos.sharing.policy", 0o644),
)
COMMON_STUB = b"# NFUA helper bundle\n"
COMMON_FILES = (  # minimal stdlib-only nfua_common.automation bundle for dev service (never --system --destdir)
    (SERVICE_DIR + "/nfua_common/__init__.py", None, 0o644),
    (SERVICE_DIR + "/nfua_common/automation.py", "nfua_common/automation.py", 0o644),
    (SERVICE_DIR + "/nfua_common/data/automation.txt", "nfua_common/data/automation.txt", 0o644),
)


def helper_files():
    """System files managed by install.py (never used by `--system`, where python3-nfua-common is packaged)."""
    return list(ROOT_FILES) + list(COMMON_FILES)


STATE_DIR = "/var/lib/nfua-sharing"
SMB_CONF = "/etc/samba/smb.conf"
INCLUDE = "/etc/samba/nfua-sharing.conf"
BACKUP_NAME = "smb.conf.before-nfua-sharing"
BACKUP = STATE_DIR + "/" + BACKUP_NAME
MARK = "# nfua-sharing: Advanced sharing settings (install.py adds these two lines; install.py --undo removes them)"
WSDD_DIR = "/etc/systemd/system/wsdd-server.service.d"
WSDD_DROPIN = WSDD_DIR + "/nfua-sharing.conf"
WSDD_ENV = WSDD_DIR + "/nfua-sharing.env"
RENAME_DIR = "/var/backups/nfua-sharing-root-rename"   # --root-rename's record (for --root-rename --undo)
RETIRE_DIR = "/var/backups/nfua-sharing-retire-old-names"   # --retire-old-names's backups + record
RETIRE_RECORD = RETIRE_DIR + "/record.json"
# The root part's names before the rename (wave 3 of the NFUA rename): what --root-rename moves.
OLD = {
    "service": "/usr/local/libexec/%s/%s-service" % (OLD_APP, OLD_APP),
    "service_dir": "/usr/local/libexec/" + OLD_APP,
    "dbus_conf": ("/etc/dbus-1/system.d/%s.Sharing1.conf" % OLD_PREFIX_STR) if OLD_PREFIX_STR else "",
    "policy": ("/usr/share/polkit-1/actions/%s.sharing.policy" % OLD_PREFIX_STR) if OLD_PREFIX_STR else "",
    "include": "/etc/samba/%s.conf" % OLD_APP,
    "state_dir": "/var/lib/" + OLD_APP,
    "backup_name": "smb.conf.before-" + OLD_APP,
    "wsdd_dropin": "%s/%s.conf" % (WSDD_DIR, OLD_APP),
    "wsdd_env": "%s/%s.env" % (WSDD_DIR, OLD_APP),
    "mark": "# %s: Advanced sharing settings (install.py adds these two lines; install.py --undo removes them)" % OLD_APP,
} if OLD_APP else {}
# old manifest key -> new key (install-root.json in the user's data folder)
MANIFEST_RENAME = {k: v for k, v in (
    (OLD.get("service", ""), SERVICE), (OLD.get("dbus_conf", ""), DBUS_CONF),
    (OLD.get("policy", ""), POLICY), (OLD.get("wsdd_dropin", ""), WSDD_DROPIN),
    (OLD.get("wsdd_env", ""), WSDD_ENV),
) if k}


def lan_interface():
    """The default route's card when its IPv4 network is private (home), else None."""
    import ipaddress
    try:
        routes = json.loads(subprocess.run(["ip", "-j", "route", "show", "default"], capture_output=True, text=True,
                                           timeout=5).stdout or "[]")
        addrs = json.loads(subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True,
                                          timeout=5).stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    for r in routes:
        for link in addrs:
            if link.get("ifname") != r.get("dev"):
                continue
            for a in link.get("addr_info", []):
                net = ipaddress.ip_interface("%s/%s" % (a["local"], a["prefixlen"])).network
                if net.is_private and not net.is_loopback:
                    return link["ifname"]
    return None


def wsdd_files():
    """The drop-in for wsdd-server.service (Network discovery): only on the LAN card, Samba's
    workgroup. The package's /etc/wsdd-server/defaults (a dpkg conffile) is left alone; a second
    EnvironmentFile read after it wins for WSDD_PARAMS."""
    import shares
    conf = R(SMB_CONF)
    wg = shares.Conf(conf).workgroup if os.path.exists(conf) else "WORKGROUP"
    if not all(c.isalnum() or c in "-_." for c in wg):
        wg = "WORKGROUP"
    dev = lan_interface()
    params = (["-i", dev] if dev else []) + ["-w", wg]
    dropin = ("# nfua-sharing (install.py): Network discovery only on the LAN card, with Samba's workgroup.\n"
              "# /etc/wsdd-server/defaults is read first; this file's WSDD_PARAMS wins. Undo: install.py --undo.\n"
              "[Service]\nEnvironmentFile=-%s\n" % WSDD_ENV)
    env = "# nfua-sharing (install.py): wsdd's arguments\nWSDD_PARAMS=\"%s\"\n" % " ".join(params)
    return [(WSDD_DROPIN, dropin.encode()), (WSDD_ENV, env.encode())]


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def include_line():
    return "   include = %s" % R(INCLUDE)


def old_include_line():
    return ("   include = %s" % R(OLD["include"])) if OLD.get("include") else ""


def _new_or_old(kind, name):
    """<new folder>/NAME; while only the old folder exists (before the first migration, e.g. a dry
    run or --status), the old folder's file."""
    new_dir = paths.app_dir(kind, N.ID)
    old_tpl = dict(N.old_folders()).get(kind)
    if old_tpl:
        old_dir = os.path.expanduser(old_tpl)
        if not os.path.isdir(new_dir) and os.path.exists(os.path.join(old_dir, name)):
            return os.path.join(old_dir, name)
    return os.path.join(new_dir, name)


def manifest_path():
    return _new_or_old("data", "install-root.json")


def state_file():
    return _new_or_old("config", "install-state.json")


def user_installer():
    return installer.Installer(APP, here=HERE, state_file=state_file())


def sha(data):
    return hashlib.sha256(data).hexdigest()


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


def _old_harness_markers():
    out = []
    for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST",
              "NFUA_COMMON_INSTALL_FENCE", "NFUA_COMMON_HIDDEN"):
        out.extend(legacy.old("env", k))
    return tuple(dict.fromkeys(out))


OLD_HARNESS_MARKERS = _old_harness_markers()


def _real_sudo_guard(action):
    if FAKE_ROOT:
        return
    why = agent_refusal(frozenset())
    if why:
        raise SystemExit("%s (refused %s)" % (why, action))


def agent_refusal(opts):
    """Why this run may not touch the real system (None = it may). A fake root must be a real folder
    other than /; real sudo is refused from an automation session, inside a test harness (marker set)
    and whenever HOME is not the user's own home (a test sandbox), even with --dry-run unless nothing
    real can happen (a dry run never runs sudo)."""
    if FAKE_ROOT:
        rp = os.path.realpath(FAKE_ROOT)
        if not os.path.isabs(FAKE_ROOT) or rp == "/" or not os.path.isdir(rp):
            return "install.py: NFUA_SHARING_ROOT must be an existing folder other than / (got %r)" % FAKE_ROOT
        return None
    if "--dry-run" in opts:
        return None
    lab = automation.label()
    if automation.in_environ():
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (lab, lab))
    real_home = os.path.realpath(__import__("pwd").getpwuid(os.getuid()).pw_dir)
    if os.path.realpath(os.path.expanduser("~")) != real_home:
        return "install.py: HOME is not your home folder (a test sandbox?): refused without NFUA_SHARING_ROOT"
    markers = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST") + OLD_HARNESS_MARKERS
    if any(os.environ.get(m) for m in markers) or N.env("TEST") or \
            os.path.isdir(os.environ.get("W", "/nonexistent")):
        return "install.py: inside a test harness: refused without NFUA_SHARING_ROOT"
    why = agent_ancestor_problem()
    if why:
        return ("install.py: started from an %s (%s): run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (lab, why, lab))
    return None


def source_bytes(src):
    if src is None:
        return COMMON_STUB
    if src.startswith("nfua_common/"):
        with open(os.path.join(N.LIBRARY, src), "rb") as f:
            return f.read()
    with open(os.path.join(HERE, src), "rb") as f:
        return f.read()


def root_run(argv, dry, quiet=False):
    """One command as root: sudo for real, plain inside a fake root (tests)."""
    if dry:
        if not quiet:
            print("  would run: %s" % " ".join(argv))
        return 0
    _real_sudo_guard("sudo %s" % argv[0])
    cmd = list(argv) if FAKE_ROOT or os.geteuid() == 0 else ["sudo"] + list(argv)
    return subprocess.run(cmd).returncode


def root_write(dest, data, mode, dry, what=None):
    path = R(dest)
    if dry:
        print("  would write %s (%d bytes, mode %o, root)%s" % (dest, len(data), mode, " " + what if what else ""))
        return True
    _real_sudo_guard("sudo install %s" % dest)
    with tempfile.NamedTemporaryFile(delete=False, prefix="nfua-sharing-") as f:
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
        rc = subprocess.run(([] if os.geteuid() == 0 else ["sudo"]) +
                            ["install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, "--", tmp, path]).returncode
        return rc == 0
    finally:
        os.unlink(tmp)


def removable():
    """Every root file install.py (or --root-rename / --retire-old-names) ever puts on the system, under
    the new and the old names: the only paths --undo may remove. The record install-root.json lives in
    the user's own data folder (anyone running as the user can edit it), so its keys are never trusted as
    paths for `sudo rm` (wave B0 H2)."""
    paths_ = ([d for d, _src, _mode in helper_files()] + [WSDD_DROPIN, WSDD_ENV, INCLUDE, OLD_DBUS_SERVICE] +
              [OLD.get(k, "") for k in ("include", "service", "dbus_conf", "policy", "wsdd_dropin", "wsdd_env")])
    return frozenset(p for p in paths_ if p)


def root_remove(dest, dry):
    """Remove one of install.py's own root files (removable() only; anything else is refused, whatever a
    record says), always as `rm -f -- PATH`."""
    if dest not in removable():
        print("  %s is not a file install.py makes: left alone (refused to remove it)" % dest, file=sys.stderr)
        return False
    if dry:
        print("  would remove %s" % dest)
        return True
    _real_sudo_guard("sudo rm %s" % dest)
    if FAKE_ROOT:
        try:
            os.unlink(R(dest))
        except FileNotFoundError:
            pass
        return True
    return subprocess.run(([] if os.geteuid() == 0 else ["sudo"]) + ["rm", "-f", "--", dest]).returncode == 0


def read_manifest():
    try:
        with open(manifest_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_manifest(man):
    os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
    with open(manifest_path(), "w") as f:
        json.dump(man, f, indent=1)


# --------------------------------------------------------------------------- smb.conf
def with_include(text):
    """smb.conf text with exactly two lines (MARK + the include line) right after the last setting
    of [global], before the comments that head the next section (the service's with_include, which the
    package's copy uses with its own mark). without_include() is its exact inverse, so undo gives smb.conf
    back byte for byte."""
    return svc.with_include(text, include_line(), MARK)


def without_include(text):
    """smb.conf without our two lines (the new names, and the old ones of before the rename)."""
    lines = text.splitlines(True)
    marks = tuple(m for m in (MARK, OLD.get("mark")) if m)
    old_inc = old_include_line().strip()
    incs = tuple(x for x in (include_line().strip(), old_inc) if x)
    out, i = [], 0
    while i < len(lines):
        if lines[i].rstrip("\n") in marks and i + 1 < len(lines) and lines[i + 1].strip() in incs:
            i += 2
            continue
        if lines[i].strip() in incs:
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return "".join(out)


def renamed_include(text, back=False):
    """smb.conf with our two lines switched to the new names (BACK: to the old ones), in place."""
    if not OLD.get("mark"):
        return text
    a_mark, b_mark = (OLD["mark"], MARK) if not back else (MARK, OLD["mark"])
    a_inc, b_inc = (old_include_line(), include_line()) if not back else (include_line(), old_include_line())
    out = []
    for l in text.splitlines(True):
        nl = "\n" if l.endswith("\n") else ""
        if l.rstrip("\n") == a_mark:
            l = b_mark + nl
        elif l.strip() == a_inc.strip():
            l = b_inc + nl
        out.append(l)
    return "".join(out)


def testparm_ok(path):
    try:
        p = subprocess.run(["testparm", "-s", "--suppress-prompt", path], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return p.returncode == 0, " ".join(p.stderr.split())[-300:]


def smbd_active():
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", "smbd.service"], timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# --------------------------------------------------------------------------- parts
def retire(ins, path):
    """An old-name file of an earlier install that is not installed any more: put back what was
    there before (normally: nothing), only while it is still the file install.py wrote."""
    rec = ins.state["files"].get(path)
    if rec is None or not os.path.lexists(path) or not ins._is_ours(path, rec):
        return False
    before = rec["before"]
    os.unlink(path)
    if before["kind"] == "link":
        os.symlink(before["target"], path)
    elif before["kind"] in ("text", "binary"):
        data = before["text"].encode("utf-8") if before["kind"] == "text" else bytes.fromhex(before["hex"])
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, before.get("mode", 0o644))
    del ins.state["files"][path]
    ins.touched_icons = True
    print("retired", path)
    return True


def migrate_folders(dry):
    """The old config / data folders to the new ones: a copy (nfua_common.paths.migrate)."""
    for kind, old in N.old_folders():
        oldp = os.path.expanduser(old)
        if dry:
            if os.path.isdir(oldp) and not os.path.isdir(paths.app_dir(kind, N.ID)):
                print("  would copy %s to %s" % (oldp, paths.app_dir(kind, N.ID)))
            continue
        r = paths.migrate(N.ID, old, kind=kind)
        if r["done"]:
            print("copied %s to %s" % (r["old"], r["new"]))


def park_old_folders(dry):
    """After a good install: each old folder that was copied becomes <old>.migrated-<date> (kept)."""
    stamp = time.strftime("%Y%m%d")
    for kind, old in N.old_folders():
        oldp = os.path.expanduser(old)
        if not os.path.isdir(oldp) or os.path.islink(oldp):
            continue
        if os.path.realpath(paths.migrated_from(N.ID, kind) or "") != os.path.realpath(oldp):
            continue                     # not copied from there: leave it alone
        dest = oldp + ".migrated-" + stamp
        if os.path.lexists(dest):
            dest += time.strftime("-%H%M%S")
        if dry:
            print("  would rename %s to %s" % (oldp, dest))
            continue
        os.rename(oldp, dest)
        print("renamed %s to %s (kept)" % (oldp, dest))


def unpark_old_folders(dry):
    """Undo of park_old_folders: the newest <old>.migrated-* back to <old> (when <old> is free)."""
    for _kind, old in N.old_folders():
        oldp = os.path.expanduser(old)
        parked = sorted(glob.glob(glob.escape(oldp) + ".migrated-*"))
        if os.path.lexists(oldp) or not parked:
            continue
        if dry:
            print("  would rename %s back to %s" % (parked[-1], oldp))
            continue
        os.rename(parked[-1], oldp)
        print("renamed %s back to %s" % (parked[-1], oldp))


def user_part(dry):
    migrate_folders(dry)
    ins = user_installer()
    run = os.path.join(HERE, "run.py")
    old_icons = [p for p in ins.state["files"] if OLD_APP and os.sep + "icons" + os.sep in p and
                 os.path.splitext(os.path.basename(p))[0] == OLD_APP]
    if dry:
        print("Your part:")
        print("  would write %s (runs %s)" % (ins.bin(APP), run))
        print("  would write %s (Advanced sharing settings)" % ins.applications(APP))
        print("  would write the icon %s in sizes %s" % (APP, ", ".join(str(s) for s in SIZES)))
        if OLD_APP:
            print("  would keep the old names for their callers: %s, %s (hidden)" % (
                ins.bin(OLD_APP), ins.applications(OLD_APP)))
        if old_icons:
            print("  would retire %d old-name icons (%s)" % (len(old_icons), OLD_APP))
        return True
    ins.launcher(APP, ["/usr/bin/python3", run])
    entries_and_icons(ins, ins.bin(APP))
    if OLD_APP:
        # the old name, only for its callers (OLD_ALIASES): same program, menu entry hidden
        ins.launcher(OLD_APP, ["/usr/bin/python3", run])
        ins.desktop_entry(OLD_APP, Name="Advanced sharing settings", NoDisplay=True,
                          Comment="Old name of %s (kept for apps that still look for it)" % APP,
                          Exec="%s --advanced" % ins.bin(APP), Icon=APP, Terminal=False, StartupNotify=False)
    for p in old_icons:
        retire(ins, p)
    ins.finish()
    rename_manifest()
    return True


def entries_and_icons(ins, command):
    """The menu entry (Advanced sharing settings) and the icon through INS (the user's Installer or the package's
    Stage; both have desktop_entry / icon_file); COMMAND = what it runs (~/.local/bin/nfua-sharing, or the packaged
    nfua-sharing)."""
    ins.desktop_entry(APP, Name="Advanced sharing settings", GenericName="Network sharing",
                      Comment="Network discovery, file sharing, password protected sharing (Samba)",
                      Exec="%s --advanced" % command, Icon=APP, Terminal=False, StartupNotify=False,
                      Categories="System;Settings;Network;",
                      Keywords="sharing;share;samba;smb;network discovery;file sharing;password protected "
                               "sharing;public folder;network password;shared folders;fsmgmt.msc;",
                      StartupWMClass=APP)
    import appicon                       # the user's set picture (slot sharing.app), byte for byte
    appicon.install(ins, APP, SIZES)


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder
# move, no sudo, no smb.conf edit, no group change, no systemctl). The root service goes to /usr/libexec/nfua
# under the name it has today (paths.helper_path gives the same name in both layouts), bus-activated from
# /usr/share/dbus-1/system-services, its bus policy in /usr/share/dbus-1/system.d and its polkit actions in
# /usr/share/polkit-1/actions (plan 3.3). install.py's Samba part (/etc/samba/nfua-sharing.conf and the two
# smb.conf lines) is done by that packaged service at its first change call (sharingservice.packaged_setup);
# packaging/postrm takes it out again. No old-name command or menu entry, no wsdd-server drop-in (Network
# discovery runs with wsdd-server's own defaults), no sambashare step (the installer's account groups).
PKG_BUS = "io.github.nfuaos.Sharing1"
PKG_POLKIT = "io.github.nfuaos.sharing"
PKG_SERVICE = "/usr/libexec/nfua/nfua-sharing-service"
SYSTEM_SKIP = ("shots", "tests", "packaging", "system")
SYSTEM_SKIP_FILES = ("install.py", ".git")       # the installer (and its root steps), a worktree's link file


def packaged():
    """The package's service when it is installed (under the fake root in tests), else None."""
    return PKG_SERVICE if os.path.exists(R(PKG_SERVICE)) else None


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entries_and_icons(st, APP)
    name = os.path.basename(PKG_SERVICE)
    st.helper(name, source=os.path.join(HERE, "service", "sharingservice.py"))
    st.dbus_system_service(PKG_BUS, "/usr/bin/python3 -I -B " + st.helper_path(name))
    st.dbus_policy(PKG_BUS, source=os.path.join(HERE, "system", PKG_BUS + ".conf"))
    st.polkit(PKG_POLKIT, source=os.path.join(HERE, "system", PKG_POLKIT + ".policy"))
    return 0


def _file_sha(path):
    try:
        with open(R(path), "rb") as f:
            return sha(f.read())
    except OSError:
        return None


def rename_manifest(dry=False):
    """The record of the root part (install-root.json) follows the root part's names: after
    --root-rename an old key whose new file is there (and the old one gone) becomes the new key;
    after --root-rename --undo the other way round. So install.py --undo always removes the files
    that are really there."""
    man = read_manifest()
    files = man.get("files")
    if not files:
        return False
    before = json.dumps(files, sort_keys=True)
    for old, new in MANIFEST_RENAME.items():
        if old in files and os.path.exists(R(new)) and not os.path.lexists(R(old)):
            del files[old]
            files[new] = _file_sha(new)
        elif new in files and os.path.exists(R(old)) and not os.path.lexists(R(new)):
            del files[new]
            files[old] = _file_sha(old)
    if os.path.exists(R(DBUS_SERVICE)) and SERVICE in files:
        files[DBUS_SERVICE] = _file_sha(DBUS_SERVICE)
    elif DBUS_SERVICE in files and not os.path.exists(R(DBUS_SERVICE)):
        del files[DBUS_SERVICE]
    if OLD_DBUS_SERVICE:
        if OLD_DBUS_SERVICE in files and os.path.exists(R(OLD_DBUS_SERVICE)):
            files[OLD_DBUS_SERVICE] = _file_sha(OLD_DBUS_SERVICE)
        elif OLD_DBUS_SERVICE in files:      # retired (--retire-old-names): nothing left to remove
            del files[OLD_DBUS_SERVICE]
    for dest, _src, _mode in COMMON_FILES:
        if SERVICE in files and os.path.exists(R(dest)):
            files[dest] = _file_sha(dest)
        elif dest in files and not os.path.exists(R(dest)):
            del files[dest]
    if json.dumps(files, sort_keys=True) == before:
        return False
    if not dry:
        write_manifest(man)
        print("the record of the system part follows its names (%s)" % manifest_path())
    return True


def group_members(group, path):
    """Members of a group from an /etc/group-style file, or None when the group isn't there."""
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            f = line.rstrip("\n").split(":")
            if len(f) >= 4 and f[0] == group:
                return [m for m in f[3].split(",") if m]
    except OSError:
        pass
    return None


def sambashare_step(dry):
    """User shares need write access to Samba's usershare folder (group sambashare): the user running
    install.py joins it once (any user name; Ubuntu adds only the first account at setup). Takes
    effect at the next sign-in. Missing group (samba not installed) = nothing to do."""
    import pwd
    user = pwd.getpwuid(os.getuid()).pw_name
    pw_gid = pwd.getpwuid(os.getuid()).pw_gid
    members = group_members("sambashare", R("/etc/group"))
    if members is None:
        print("  no sambashare group (samba not installed?): no group change")
        return True
    try:
        primary = any(line.split(":")[0] == "sambashare" and line.split(":")[2] == str(pw_gid)
                      for line in open(R("/etc/group")) if line.count(":") >= 3)
    except OSError:
        primary = False
    if user in members or primary:
        print("  %s is in the sambashare group already" % user)
        return True
    print("  %s %s to the sambashare group (user shares; applies at the next sign-in)" % (
        "would add" if dry else "adding", user))
    if FAKE_ROOT:
        return True                     # tests: no group change outside the fake root
    return root_run(["gpasswd", "-a", user, "sambashare"], dry) == 0 or dry


def old_root_left():
    """The root part's old-name files that are still there (--root-rename moves them)."""
    if not OLD:
        return []
    keys = ("service", "dbus_conf", "policy", "include", "state_dir", "wsdd_dropin", "wsdd_env")
    return [OLD[k] for k in keys if OLD.get(k) and os.path.lexists(R(OLD[k]))]


def old_names_left():
    """After the rename: what is left of the old names it kept for one release (--retire-old-names
    removes it): the old bus name's activation file, old names in the installed bus policy / polkit file."""
    if old_root_left():
        return []
    left = [OLD_DBUS_SERVICE] if OLD_DBUS_SERVICE and os.path.lexists(R(OLD_DBUS_SERVICE)) else []
    if OLD_PREFIX:
        for p in (DBUS_CONF, POLICY):
            try:
                with open(R(p), "rb") as f:
                    if OLD_PREFIX in f.read():
                        left.append(p)
            except OSError:
                pass
    return left


OLD_PREFIX = (OLD_PREFIX_STR + ".").encode() if OLD_PREFIX_STR else b""     # the old bus name / action id prefix


def old_names_retired():
    """Are the old names retired? Told from what any account can read, since the retirement's record
    sits in a root-only folder (0700) and the user's --status cannot see it: the service is installed
    under the new names, no old-name file is left, and no installed root file (service copy, activation
    file, bus policy, polkit file) names an old bus name or action id. A missing or unreadable new
    file is no proof: False."""
    if old_root_left() or old_names_left() or any(os.path.lexists(R(p)) for p in RETIRED):
        return False
    for dest, _src, _mode in ROOT_FILES:
        try:
            with open(R(dest), "rb") as f:
                if OLD_PREFIX and OLD_PREFIX in f.read():
                    return False
        except OSError:
            return False
    return True


def root_part(dry):
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    left = old_root_left()
    if left:
        print("  the system part still has its old names (%s): run `sudo -n python3 %s --root-rename` "
              "first; nothing changed in it" % (", ".join(left), os.path.join(HERE, "install.py")))
        return False
    left = old_names_left()
    if left:
        print("  the old names the rename kept for one release are still there (%s): run `sudo -n python3 %s "
              "--retire-old-names` first; nothing changed in it" % (", ".join(left), os.path.join(HERE, "install.py")))
        return False
    rename_manifest(dry)
    old = read_manifest()
    man = {"files": {}, "state_created": old.get("state_created", False),
           "include_created": old.get("include_created", False), "line_added": old.get("line_added", False)}
    for dest, src, mode in helper_files():
        data = source_bytes(src)
        if os.path.exists(R(dest)) and dest not in old.get("files", {}):
            print("  %s exists and was not put there by install.py: left alone" % dest)
            return False
        if not root_write(dest, data, mode, dry):
            print("  FAILED to write %s" % dest)
            return False
        man["files"][dest] = sha(data)
    for dest, data in wsdd_files():
        if os.path.exists(R(dest)) and dest not in old.get("files", {}):
            print("  %s exists and was not put there by install.py: left alone" % dest)
            continue
        if not root_write(dest, data, 0o644, dry, "(Network discovery: %s)" % (
                data.decode().split("WSDD_PARAMS=", 1)[1].strip() if b"WSDD_PARAMS=" in data else "drop-in")):
            return False
        man["files"][dest] = sha(data)
    if not os.path.isdir(R(STATE_DIR)):
        print("  %s the state folder %s (root 0755)" % ("would make" if dry else "making", STATE_DIR))
        argv = ["install", "-d", "-m", "0755", "--", R(STATE_DIR)] if FAKE_ROOT else \
            ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", "--", STATE_DIR]
        if root_run(argv, dry) != 0 and not dry:
            return False
        man["state_created"] = True
    if not sambashare_step(dry):
        return False
    # the settings file: password protected sharing on (the default); kept when already ours
    if os.path.exists(R(INCLUDE)):
        if not old.get("include_created"):
            print("  %s exists and was not made by install.py: left alone" % INCLUDE)
        else:
            print("  %s is there already: kept (your current choices)" % INCLUDE)
    else:
        paths = svc.Paths(FAKE_ROOT)
        text = svc.include_text(True, svc.login_homes(paths))
        if not root_write(INCLUDE, text.encode(), 0o644, dry, "(password protected sharing on, user shares on)"):
            return False
        man["include_created"] = True
    # one line in smb.conf
    conf = R(SMB_CONF)
    if not os.path.exists(conf):
        print("  %s is missing (samba-common): no include line added" % SMB_CONF)
    else:
        text = open(conf, encoding="utf-8", errors="replace").read()
        new = with_include(text)
        if new == text:
            print("  %s reads %s already" % (SMB_CONF, INCLUDE))
        else:
            if not os.path.exists(R(BACKUP)):
                if not root_write(BACKUP, text.encode(), 0o644, dry, "(backup of smb.conf)"):
                    return False
            mode = os.stat(conf).st_mode & 0o7777
            if not root_write(SMB_CONF, new.encode(), mode, dry, "(+ the include line at the end of [global])"):
                return False
            if not dry:
                ok, why = testparm_ok(conf)
                if not ok:
                    root_write(SMB_CONF, text.encode(), mode, False)
                    print("  testparm refused the new smb.conf (%s): put back as it was" % why)
                    return False
                print("  testparm accepts the new smb.conf")
            man["line_added"] = True
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                  "org.freedesktop.DBus.ReloadConfig"], dry)
        root_run(["systemctl", "daemon-reload"], dry)
        root_run(["systemctl", "try-restart", "wsdd-server.service"], dry)     # only when it runs
        if smbd_active():
            root_run(["smbcontrol", "smbd", "reload-config"], dry)
    if not dry:
        write_manifest(man)
    return True


def install(opts):
    dry = "--dry-run" in opts
    why = agent_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    if packaged():                       # plan 3.3: the package owns the service (dpkg), never a second copy
        print("install.py: the sharing package already has its root service (%s): nothing to install; the "
              "package manager updates it (install.py --user still adds a launcher in your home)" % PKG_SERVICE,
              file=sys.stderr)
        return 2
    if not user_part(dry):
        return False
    if not root_part(dry):
        return False
    park_old_folders(dry)
    print("Done%s. Nothing was shared and smbd / wsdd were not started or stopped." %
          (" (dry run: nothing changed)" if dry else ""))
    print("Next: right-click a folder > Give access to > Specific people..., and in Advanced sharing settings "
          "(nfua-sharing --advanced) set your network password and turn on file sharing.")
    return True


def keep_state_copy(dry, state=STATE_DIR):
    src = R(state)
    if not os.path.isdir(src):
        return None
    dest = os.path.join(os.path.dirname(manifest_path()), "removed-state-" + time.strftime("%Y%m%d-%H%M%S"))
    if dry:
        print("  would copy %s to %s (yours)" % (state, dest))
        return dest
    try:
        shutil.copytree(src, dest)
    except (OSError, shutil.Error) as e:
        print("  note: could not copy everything of %s: %s" % (state, e))
    return dest


def undo(opts):
    dry = "--dry-run" in opts
    why = agent_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    ok = True
    migrate_folders(dry)                 # an install made before the rename: its records move first
    if dry:
        print("Your part: would remove the launchers, the menu entries and the icons")
    else:
        ok = user_installer().undo() is not False
    rename_manifest(dry)
    man = read_manifest()
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    conf = R(SMB_CONF)
    if os.path.exists(conf):
        text = open(conf, encoding="utf-8", errors="replace").read()
        new = without_include(text)
        if new != text:
            mode = os.stat(conf).st_mode & 0o7777
            if not root_write(SMB_CONF, new.encode(), mode, dry, "(the include line removed)"):
                ok = False
    for inc in tuple(p for p in (INCLUDE, OLD.get("include")) if p):   # the old name: an install not renamed yet
        if man.get("include_created") and os.path.exists(R(inc)):
            ok = root_remove(inc, dry) and ok
    for dest in man.get("files", {}):     # the record is the user's file: only install.py's own paths (H2)
        if dest not in removable():
            print("  the record names %s, which install.py never makes: left alone" % dest, file=sys.stderr)
            ok = False
        elif os.path.lexists(R(dest)):
            ok = root_remove(dest, dry) and ok
    if man.get("files"):
        for d in tuple(p for p in (SERVICE_DIR + "/nfua_common/data", SERVICE_DIR + "/nfua_common",
                                   SERVICE_DIR, OLD.get("service_dir"), WSDD_DIR) if p):
            if os.path.isdir(R(d)):
                root_run(["rmdir", "--ignore-fail-on-non-empty", "--", R(d)], dry, quiet=True)
    if os.path.exists(R(RENAME_DIR + "/record.json")):      # --root-rename's record: outdated now (kept aside)
        root_run(["mv", "--", R(RENAME_DIR + "/record.json"),
                  R(RENAME_DIR + "/record.uninstalled-%s.json" % time.strftime("%Y%m%d-%H%M%S"))], dry)
    for state in tuple(p for p in (STATE_DIR, OLD.get("state_dir")) if p):
        if man.get("state_created") and os.path.isdir(R(state)) and not os.path.islink(R(state)):
            keep_state_copy(dry, state)
            if root_run(["rm", "-rf", "--", R(state)], dry) != 0 and not dry:
                ok = False
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                  "org.freedesktop.DBus.ReloadConfig"], dry)
        root_run(["systemctl", "daemon-reload"], dry)
        if smbd_active():
            root_run(["smbcontrol", "smbd", "reload-config"], dry)
    if not dry:
        try:
            os.unlink(manifest_path())
        except FileNotFoundError:
            pass
    print("Left as they are: your shared folders (Samba stops serving them: user shares are off again "
          "without the settings file), smbd / wsdd, your network password.")
    print("  To stop smbd and wsdd-server:   sudo systemctl disable --now smbd wsdd-server")
    print("  To remove your network password: sudo smbpasswd -x %s" % __import__("pwd").getpwuid(os.getuid()).pw_name)
    unpark_old_folders(dry)
    return ok


def status(opts=frozenset()):
    ins = user_installer()
    man = read_manifest()
    files = {}
    for dest, src, _mode in helper_files():
        path = R(dest)
        entry = {"present": os.path.exists(path), "ours": dest in man.get("files", {})}
        if entry["present"]:
            try:
                with open(path, "rb") as f:
                    entry["current"] = sha(f.read()) == sha(source_bytes(src))
            except OSError:
                entry["current"] = None
        files[dest] = entry
    try:
        line = include_line().strip() in [l.strip() for l in open(R(SMB_CONF), errors="replace")]
    except OSError:
        line = False
    out = {"user": dict(ins.status()), "system": files, "state_dir": os.path.isdir(R(STATE_DIR)),
           "settings_file": svc.read_include(R(INCLUDE)), "include_line": line,
           "wsdd_dropin": os.path.exists(R(WSDD_DROPIN)),
           "wsdd_params": (open(R(WSDD_ENV)).read().split("WSDD_PARAMS=", 1)[1].strip()
                           if os.path.exists(R(WSDD_ENV)) else None),
           "service_current": files[SERVICE].get("current"),
           "old_root_names": old_root_left(), "root_rename_record": os.path.exists(R(RENAME_DIR + "/record.json")),
           "old_names_left": old_names_left(), "old_names_retired": old_names_retired()}
    if out["old_root_names"]:
        out["note"] = "the system part still has its old names: sudo -n python3 install.py --root-rename"
    elif out["old_names_left"]:
        out["note"] = "the old names kept for one release are still there: sudo -n python3 install.py --retire-old-names"
    elif files[SERVICE]["present"] and files[SERVICE].get("current") is False:
        out["note"] = "the installed service is older than the repo copy: run install.py again"
    if packaged():
        out["packaged"] = PKG_SERVICE            # the package's service (the package manager updates it)
    print(json.dumps(out, indent=1))
    return True


# --------------------------------------------------------------------------- --root-rename (wave 3)
# sudo -n python3 install.py --root-rename [--undo] [--dry-run]: the system part installed under its
# legacy names moves to the new names in one step.
# Before anything changes, RECORD keeps every touched path as it was (bytes + mode, or "absent"), so
# --undo puts back exactly that state. Nothing is started, stopped or restarted: the system bus
# reloads its configuration, systemd re-reads its units (the drop-in's file name changed), smbd
# re-reads smb.conf only when it runs. Whether sharing is on or off does not change.
RECORD = RENAME_DIR + "/record.json"
RENAME_GATE = automation.prefixes() + ("NFUA_HARNESS=", "NFUA_HIDDEN_DISPLAY=", "NFUA_COMMON_RESTART_TEST=",
                                     "NFUA_COMMON_INSTALL_FENCE=") + tuple(m + "=" for m in OLD_HARNESS_MARKERS)
SNAP_PATHS = tuple(p for p in (
    OLD.get("service_dir"), OLD.get("service"), OLD.get("dbus_conf"), OLD.get("policy"),
    OLD.get("include"), OLD.get("wsdd_dropin"), OLD.get("wsdd_env"), OLD_DBUS_SERVICE,
    SMB_CONF, SERVICE, *(d for d, _s, _m in COMMON_FILES), DBUS_SERVICE, DBUS_CONF, POLICY,
    INCLUDE, WSDD_DROPIN, WSDD_ENV,
) if p)


def rename_refusal(dry, environ=None, flag="--root-rename"):
    """Why --root-rename (or FLAG) may not run here (None = it may). Only this process's own environment
    is read: an automation-session or test-harness variable refuses the real system (a fake root is always fine)."""
    e = os.environ if environ is None else environ
    if FAKE_ROOT:
        rp = os.path.realpath(FAKE_ROOT)
        if not os.path.isabs(FAKE_ROOT) or rp == "/" or not os.path.isdir(rp):
            return "install.py: NFUA_SHARING_ROOT must be an existing folder other than / (got %r)" % FAKE_ROOT
        return None
    if dry:
        return None                      # a dry run only reads
    hit = sorted(k for k in e if automation.is_marker(k) or (k + "=" in RENAME_GATE and e[k]))
    if hit:
        return ("install.py %s: refused: %s is set (an %s or a test harness); the user "
                "runs this step: sudo -n python3 %s %s" % (flag, hit[0], automation.label(),
                                                           os.path.join(HERE, "install.py"), flag))
    if os.geteuid() != 0:
        return "install.py %s: run it as root: sudo -n python3 %s %s" % (flag, os.path.join(HERE, "install.py"), flag)
    return None


def _snap(path):
    """What is at R(path): absent, a link, a folder, or a file's bytes (hex) and mode."""
    rp = R(path)
    if os.path.islink(rp):
        return {"kind": "link", "target": os.readlink(rp)}
    if os.path.isdir(rp):
        return {"kind": "dir", "mode": os.stat(rp).st_mode & 0o7777}
    if not os.path.isfile(rp):
        return {"kind": "absent"}
    with open(rp, "rb") as f:
        return {"kind": "file", "hex": f.read().hex(), "mode": os.stat(rp).st_mode & 0o7777}


def _put(path, data, mode):
    rp = R(path)
    os.makedirs(os.path.dirname(rp), mode=0o755, exist_ok=True)
    tmp = rp + ".nfua-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, rp)


def _gone(path):
    try:
        os.unlink(R(path))
        return True
    except FileNotFoundError:
        return False


def _rmdir(path):
    try:
        os.rmdir(R(path))
    except OSError:
        pass


def _cmd(argv):
    """A reload command: run on the real root; on a fake root only written to its command log."""
    if FAKE_ROOT:
        with open(R("/root-rename-commands.log"), "a") as f:
            f.write(" ".join(argv) + "\n")
        return 0
    print("  run: %s" % " ".join(argv))
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, timeout=60).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def _reload():
    """The bus re-reads its policy files, systemd its units (the drop-in's name changed); smbd
    re-reads smb.conf only when it runs (sharing on). Nothing is started, stopped or restarted."""
    _cmd(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
          "org.freedesktop.DBus.ReloadConfig"])
    _cmd(["systemctl", "daemon-reload"])
    if (not FAKE_ROOT and smbd_active()) or (FAKE_ROOT and N.env("FAKE_SMBD_ACTIVE")):
        _cmd(["smbcontrol", "smbd", "reload-config"])


def _comment_names(text, a, b):
    """TEXT with A replaced by B in its comment lines only (the settings stay byte for byte)."""
    return "".join(l.replace(a, b) if l.lstrip().startswith("#") else l for l in text.splitlines(True))


def _reads_old_include(text):
    """A setting line of smb.conf that still names the old settings file."""
    return any(OLD["include"] in l and not l.lstrip().startswith(("#", ";")) for l in text.splitlines())


def _unique(path):
    cand, n = path, 1
    while os.path.lexists(R(cand)):
        n += 1
        cand = "%s-%d" % (path, n)
    return cand


def root_rename(dry):
    """The system part from its old names to the new ones. A second run changes nothing."""
    print("Network sharing, system part -> io.github.nfuaos.Sharing1 / nfua-sharing%s:" % (
        " in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    left = old_root_left()
    if not left:
        print("  nothing under the old names: nothing to rename")
        return True
    plan = []
    if os.path.exists(R(OLD["include"])):
        plan += [("write", INCLUDE + " (same settings)"), ("remove", OLD["include"]),
                 ("edit", SMB_CONF + " (its two lines: include = %s)" % INCLUDE)]
    if os.path.exists(R(OLD["service"])):
        plan += [("write", SERVICE), *[("write", d) for d, _s, _m in COMMON_FILES],
                 ("remove", OLD["service"] + " (and its folder)")]
    if (OLD_DBUS_SERVICE and os.path.exists(R(OLD_DBUS_SERVICE))) or os.path.exists(R(OLD["service"])):
        plan += [("write", DBUS_SERVICE)]
    if OLD_DBUS_SERVICE and os.path.exists(R(OLD_DBUS_SERVICE)):
        plan += [("remove", OLD_DBUS_SERVICE + " (the old bus name: retired)")]
    if OLD.get("dbus_conf") and os.path.exists(R(OLD["dbus_conf"])):
        plan += [("write", DBUS_CONF + " (the new bus name only)"), ("remove", OLD["dbus_conf"])]
    if OLD.get("policy") and os.path.exists(R(OLD["policy"])):
        plan += [("write", POLICY + " (the new action ids only)"), ("remove", OLD["policy"])]
    if os.path.exists(R(OLD["wsdd_dropin"])) or os.path.exists(R(OLD["wsdd_env"])):
        plan += [("write", WSDD_DROPIN), ("write", WSDD_ENV + " (same WSDD_PARAMS)"),
                 ("remove", OLD["wsdd_dropin"]), ("remove", OLD["wsdd_env"])]
    if os.path.isdir(R(OLD["state_dir"])) and not os.path.exists(R(STATE_DIR)):
        plan += [("copy", "%s -> %s (%s -> %s)" % (OLD["state_dir"], STATE_DIR, OLD["backup_name"], BACKUP_NAME)),
                 ("rename", "%s -> %s.migrated-%s (kept)" % (OLD["state_dir"], OLD["state_dir"], time.strftime("%Y%m%d")))]
    plan += [("write", RECORD + " (what every path was, for --root-rename --undo)")]
    for what, path in plan:
        print("  %s %s" % ("would " + what if dry else what, path))
    if dry:
        print("  then: D-Bus ReloadConfig, systemctl daemon-reload (smbd reload-config only when smbd runs). "
              "Dry run: nothing changed.")
        return True
    if os.path.exists(R(OLD["include"])) and os.path.exists(R(SMB_CONF)):
        text = open(R(SMB_CONF), encoding="utf-8", errors="replace").read()
        if _reads_old_include(renamed_include(text)):
            print("  %s reads %s in a line install.py did not write: change it by hand first; nothing renamed"
                  % (SMB_CONF, OLD["include"]))
            return False
    # the record first: every touched path as it is now (a half-finished run's record is kept)
    try:
        with open(R(RECORD)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "before": {}, "parked": None, "state_copied": False}
    for p in SNAP_PATHS:
        rec["before"].setdefault(p, _snap(p))
    os.makedirs(R(RENAME_DIR), mode=0o700, exist_ok=True)
    os.chmod(R(RENAME_DIR), 0o700)

    def save():
        _put(RECORD, json.dumps(rec, indent=1).encode(), 0o600)
    save()
    try:
        # 1. the settings file + smb.conf's include line (testparm must accept, else all stays as it was)
        if os.path.exists(R(OLD["include"])):
            text = open(R(OLD["include"]), encoding="utf-8", errors="replace").read()
            new_text = _comment_names(text, OLD_APP, APP).encode()
            _put(INCLUDE, new_text, os.stat(R(OLD["include"])).st_mode & 0o7777)
            rec["include_written"] = sha(new_text)
            conf = R(SMB_CONF)
            if os.path.exists(conf):
                old_conf = open(conf, encoding="utf-8", errors="replace").read()
                new_conf = renamed_include(old_conf)
                if new_conf != old_conf:
                    mode = os.stat(conf).st_mode & 0o7777
                    _put(SMB_CONF, new_conf.encode(), mode)
                    ok, why = testparm_ok(conf)
                    if not ok:
                        _put(SMB_CONF, old_conf.encode(), mode)
                        _gone(INCLUDE)
                        print("  testparm refused the renamed smb.conf (%s): put back; nothing renamed" % why)
                        return False
                    print("  testparm accepts the renamed smb.conf")
                    rec["smb_conf_written"] = sha(new_conf.encode())
            _gone(OLD["include"])
            save()
        # 2. the service, its bus files and polkit actions
        if os.path.exists(R(OLD["service"])):
            _put(SERVICE, source_bytes("service/sharingservice.py"), 0o755)
            for dest, src, mode in COMMON_FILES:
                _put(dest, source_bytes(src), mode)
            _gone(OLD["service"])
            _rmdir(OLD["service_dir"])
        if rec["before"].get(OLD_DBUS_SERVICE, {}).get("kind") == "file" or rec["before"][OLD["service"]]["kind"] == "file":
            _put(DBUS_SERVICE, source_bytes("system/io.github.nfuaos.Sharing1.service"), 0o644)
        if OLD_DBUS_SERVICE:
            _gone(OLD_DBUS_SERVICE)      # H-02: the old name is retired (the service owns only the new one)
        if OLD.get("dbus_conf") and os.path.exists(R(OLD["dbus_conf"])):
            _put(DBUS_CONF, source_bytes("system/io.github.nfuaos.Sharing1.conf"), 0o644)
            _gone(OLD["dbus_conf"])
        if OLD.get("policy") and os.path.exists(R(OLD["policy"])):
            _put(POLICY, source_bytes("system/io.github.nfuaos.sharing.policy"), 0o644)
            _gone(OLD["policy"])
        # 3. the wsdd-server drop-in (the same arguments)
        if os.path.exists(R(OLD["wsdd_dropin"])) or os.path.exists(R(OLD["wsdd_env"])):
            env_text = None
            if os.path.exists(R(OLD["wsdd_env"])):
                env_text = _comment_names(open(R(OLD["wsdd_env"]), encoding="utf-8", errors="replace").read(),
                                          OLD_APP, APP).encode()
            (dropin_path, dropin), (env_path, env) = wsdd_files()
            _put(dropin_path, dropin, 0o644)
            _put(env_path, env_text if env_text is not None else env, 0o644)
            _gone(OLD["wsdd_dropin"])
            _gone(OLD["wsdd_env"])
        # 4. the state folder: copied, the old one renamed <old>.migrated-<date> (never deleted)
        if os.path.isdir(R(OLD["state_dir"])) and not os.path.exists(R(STATE_DIR)):
            shutil.copytree(R(OLD["state_dir"]), R(STATE_DIR), symlinks=True)
            b_old = os.path.join(R(STATE_DIR), OLD["backup_name"])
            if os.path.exists(b_old):
                os.rename(b_old, os.path.join(R(STATE_DIR), BACKUP_NAME))
            parked = _unique(OLD["state_dir"] + ".migrated-" + time.strftime("%Y%m%d"))
            os.rename(R(OLD["state_dir"]), R(parked))
            rec.update(parked=parked, state_copied=True)
        rec["done"] = True
        save()
    except OSError as e:
        save()
        print("install.py --root-rename: stopped half-way (%s); run --root-rename again, or --root-rename --undo "
              "to put everything back" % e, file=sys.stderr)
        return False
    _reload()
    print("Done. The sharing service answers as io.github.nfuaos.Sharing1 (the old names are gone). "
          "Undo: sudo -n python3 %s --root-rename --undo" % os.path.join(HERE, "install.py"))
    return True


def root_rename_undo(dry):
    """--root-rename --undo: every path back to what the record says it was. Changes made through
    the new names since (the password protected sharing switch, the share log) are kept."""
    print("Network sharing, system part back to its old names%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    try:
        with open(R(RECORD)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        print("  no rename recorded (%s): nothing to undo" % RECORD)
        return True
    if os.path.exists(R(RETIRE_RECORD)):     # the old state again needs the files the retirement took
        print("install.py --root-rename --undo: the old names were retired since (%s): run\n"
              "    sudo -n python3 %s --retire-old-names --undo\nfirst; nothing changed"
              % (RETIRE_RECORD, os.path.join(HERE, "install.py")), file=sys.stderr)
        return False
    before = rec["before"]
    include_now = None
    if OLD.get("include") and os.path.exists(R(INCLUDE)):
        with open(R(INCLUDE), "rb") as f:
            cur = f.read()
        if sha(cur) != rec.get("include_written") and before.get(OLD["include"], {}).get("kind") == "file":
            include_now = _comment_names(cur.decode("utf-8", "replace"), APP, OLD_APP).encode()
    for p, b in sorted(before.items()):
        if _snap(p) != b:
            print("  %s %s" % ("would put back" if dry else "put back", p) +
                  (" (with the settings changed since)" if OLD.get("include") and p == OLD["include"] and include_now else ""))
    if rec.get("state_copied"):
        print("  %s %s back to %s (with the change log of %s)" % (
            "would rename" if dry else "rename", rec.get("parked"), OLD.get("state_dir", ""), STATE_DIR))
    if dry:
        print("Dry run: nothing changed.")
        return True
    # smb.conf: the original bytes while it is the file this step wrote, else only our two lines back
    conf = R(SMB_CONF)
    b = before.get(SMB_CONF, {})
    if os.path.exists(conf) and b.get("kind") == "file":
        with open(conf, "rb") as f:
            cur = f.read()
        mode = os.stat(conf).st_mode & 0o7777
        if sha(cur) == rec.get("smb_conf_written"):
            _put(SMB_CONF, bytes.fromhex(b["hex"]), b.get("mode", mode))
        else:
            back = renamed_include(cur.decode("utf-8", "replace"), back=True)
            if back.encode() != cur:
                _put(SMB_CONF, back.encode(), mode)
    for p, b in before.items():
        if p == SMB_CONF:
            continue
        if b["kind"] == "file":
            data = include_now if (OLD.get("include") and p == OLD["include"] and include_now) else bytes.fromhex(b["hex"])
            _put(p, data, b.get("mode", 0o644))
        elif b["kind"] == "link":
            _gone(p)
            os.symlink(b["target"], R(p))
        elif b["kind"] == "absent":
            _gone(p)
    for p, b in before.items():                          # folders: their mode as it was
        if b["kind"] == "dir":
            os.makedirs(R(p), exist_ok=True)
            os.chmod(R(p), b["mode"])
    _rmdir(SERVICE_DIR + "/nfua_common/data")
    _rmdir(SERVICE_DIR + "/nfua_common")
    _rmdir(SERVICE_DIR)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if rec.get("state_copied") and rec.get("parked") and OLD.get("state_dir") and os.path.isdir(R(rec["parked"])) and \
            not os.path.lexists(R(OLD["state_dir"])):
        log_new = os.path.join(R(STATE_DIR), "changes.log")
        if os.path.exists(log_new):
            shutil.copy2(log_new, os.path.join(R(rec["parked"]), "changes.log"))
        os.rename(R(rec["parked"]), R(OLD["state_dir"]))
        if os.path.isdir(R(STATE_DIR)):                  # the step's copy: kept aside, never deleted
            os.rename(R(STATE_DIR), R(_unique("%s/state-at-undo-%s" % (RENAME_DIR, stamp))))
    os.rename(R(RECORD), R(_unique("%s/record.undone-%s.json" % (RENAME_DIR, stamp))))
    _reload()
    print("Done. The sharing service is back under %s.Sharing1." % (OLD_PREFIX_STR or "the legacy bus name"))
    return True


def root_rename_main(argv):
    bad = [a for a in argv if a not in ("--root-rename", "--undo", "--dry-run")]
    if bad:
        print("usage: sudo -n python3 install.py --root-rename [--undo] [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in argv
    why = root_step_refusal(dry, "--root-rename")        # the same gates as --retire-old-names (audit H-3)
    if why:
        print(why, file=sys.stderr)
        return 2
    ok = root_rename_undo(dry) if "--undo" in argv else root_rename(dry)
    return 0 if ok else 1


# --------------------------------------------------------------------------- --retire-old-names (H-02)
# sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]: the old names the rename of
# 2026-11-25 kept for one release go (the old bus name's activation file, an old system.d or polkit file
# still there), and the service copy, its activation file, bus policy and polkit file are refreshed from
# the repo (the new name and action ids only). Every file it replaces or removes is copied first to
# RETIRE_DIR/<time>/ (0600, folders 0700) and recorded in RETIRE_RECORD, so --undo puts back exactly
# what was there. Then the system bus reloads its configuration; nothing is started, stopped or
# restarted (a service still running ends after 60 s idle); smb.conf, the settings file and the
# wsdd-server drop-in are not touched. A second run changes nothing.
RETIRED = tuple(p for p in (OLD_DBUS_SERVICE, OLD.get("dbus_conf"), OLD.get("policy")) if p)


GATE_VARS = tuple(p.encode() for p in automation.prefixes()) + (
    b"NFUA_HARNESS=", b"NFUA_HIDDEN_DISPLAY=", b"NFUA_COMMON_HIDDEN=", b"NFUA_COMMON_INSTALL_FENCE=",
    b"NFUA_COMMON_RESTART_TEST=") + tuple((m + "=").encode() for m in OLD_HARNESS_MARKERS)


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


def root_step_refusal(dry, flag):
    """None when the root step FLAG (--root-rename, --retire-old-names, with or without --undo) may change
    files: the library's agent-session guard first (exit 3), then rename_refusal's rules (this process's
    own environment, root, a fake root a real folder), and on the real root no automation session or test
    harness anywhere in the parent chain (sudo clears the environment, so the parents are read too; an
    unreadable parent refuses). A dry run only reads (no root needed)."""
    if dry and not FAKE_ROOT:
        return None
    if not dry:
        automation.refuse("install.py " + flag)
    why = rename_refusal(dry, flag=flag)
    if why or FAKE_ROOT or dry:
        return why
    who = gated_parent()
    if who:
        return ("install.py %s: refused: process %s is an %s or a test harness (the "
                "user runs this step from the Desktop launcher)" % (flag, who, automation.label()))
    return None


def retire_refusal(dry):
    return root_step_refusal(dry, "--retire-old-names")


def _backup_name(path):
    return path.strip("/").replace("/", "__")


def retire_old_names(dry):
    me = os.path.join(HERE, "install.py")
    print("Network sharing, system part: retire the old names%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    skip_pre = {p for p in (OLD.get("dbus_conf"), OLD.get("policy")) if p}
    pre = [p for p in old_root_left() if p not in skip_pre]
    if pre:
        text = ("the system part still has its old names (%s): move it first with\n"
                "    sudo -n python3 %s --root-rename" % (", ".join(pre), me))
        if dry:
            print("  would refuse: " + text)
            return True
        print("install.py --retire-old-names: " + text, file=sys.stderr)
        return False
    if not os.path.lexists(R(SERVICE)):
        text = ("the sharing service is not installed (%s): nothing to retire (a fresh install.py uses only the "
                "new names)" % SERVICE)
        if dry:
            print("  would refuse: " + text)
            return True
        print("install.py --retire-old-names: " + text, file=sys.stderr)
        return False
    removes = [p for p in RETIRED if os.path.lexists(R(p))]
    writes = []
    for dest, src, mode in helper_files():
        data = source_bytes(src)
        try:
            with open(R(dest), "rb") as f:
                same = f.read() == data
        except OSError:
            same = False
        if not same:
            writes.append((dest, data, mode))
    if not removes and not writes:
        print("  nothing to do: no old name is left and the service files are current")
        return True
    for dest, _data, _mode in writes:
        print("  %s %s (from the repo; the old copy backed up)" % ("would write" if dry else "write", dest))
    for p in removes:
        print("  %s %s (backed up)" % ("would remove" if dry else "remove", p))
    if dry:
        print("  then: D-Bus ReloadConfig (nothing restarted). Backups and the record: %s. Dry run: nothing changed."
              % RETIRE_DIR)
        return True
    try:
        with open(R(RETIRE_RECORD)) as f:
            rec = json.load(f)       # a half-finished run's record: its "before" stays first
    except (OSError, ValueError):
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "backup": time.strftime("%Y%m%d-%H%M%S"),
               "before": {}, "service_dir": os.path.isdir(R(os.path.dirname(SERVICE)))}
    folder = RETIRE_DIR + "/" + rec["backup"]
    os.makedirs(R(folder), mode=0o700, exist_ok=True)
    os.chmod(R(RETIRE_DIR), 0o700)
    os.chmod(R(folder), 0o700)
    for p in [d for d, _x, _m in writes] + removes:
        if p in rec["before"]:
            continue
        snap = _snap(p)
        if snap["kind"] == "file":
            data = bytes.fromhex(snap["hex"])
            _put(folder + "/" + _backup_name(p), data, 0o600)
            rec["before"][p] = {"kind": "file", "name": _backup_name(p), "mode": snap["mode"], "sha256": sha(data)}
        else:
            rec["before"][p] = {"kind": "absent"}
    _put(RETIRE_RECORD, json.dumps(rec, indent=1).encode(), 0o600)        # before anything changes
    for dest, data, mode in writes:
        _put(dest, data, mode)
    for p in removes:
        _gone(p)
    rec["done"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _put(RETIRE_RECORD, json.dumps(rec, indent=1).encode(), 0o600)
    _cmd(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
          "org.freedesktop.DBus.ReloadConfig"])
    print("Done. The sharing service answers only as io.github.nfuaos.Sharing1. Undo: sudo -n python3 %s "
          "--retire-old-names --undo" % me)
    return True


def retire_undo(dry):
    print("Network sharing, system part: the old names back%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    try:
        with open(R(RETIRE_RECORD)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        print("  nothing to undo (no %s)" % RETIRE_RECORD)
        return True
    folder = RETIRE_DIR + "/" + rec["backup"]
    back = {}
    for p, b in rec["before"].items():
        if b["kind"] == "file":
            try:
                with open(R(folder + "/" + b["name"]), "rb") as f:
                    data = f.read()
            except OSError:
                data = None
            if data is None or sha(data) != b["sha256"]:
                print("install.py --retire-old-names --undo: the backup of %s is missing or changed: nothing "
                      "changed" % p, file=sys.stderr)
                return False
            back[p] = data
    for p, b in sorted(rec["before"].items()):
        if b["kind"] == "file":
            print("  %s %s" % ("would put back" if dry else "put back", p))
            if not dry:
                _put(p, back[p], b["mode"])
        elif os.path.lexists(R(p)):
            print("  %s %s" % ("would remove" if dry else "remove", p))
            if not dry:
                _gone(p)
    _rmdir(SERVICE_DIR + "/nfua_common/data")
    _rmdir(SERVICE_DIR + "/nfua_common")
    if not rec.get("service_dir", True) and not dry:
        _rmdir(SERVICE_DIR)
    if dry:
        print("  then: D-Bus ReloadConfig. Dry run: nothing changed.")
        return True
    to = _unique("%s/record.undone-%s.json" % (RETIRE_DIR, time.strftime("%Y%m%d-%H%M%S")))
    os.rename(R(RETIRE_RECORD), R(to))
    _cmd(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
          "org.freedesktop.DBus.ReloadConfig"])
    print("Done: the old names are back as they were (record kept as %s)." % to)
    return True


def retire_main(argv):
    bad = [a for a in argv if a not in ("--retire-old-names", "--undo", "--dry-run")]
    if bad:
        print("usage: sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in argv
    why = retire_refusal(dry)
    if why:
        print(why, file=sys.stderr)
        return 2
    ok = retire_undo(dry) if "--undo" in argv else retire_old_names(dry)
    return 0 if ok else 1


# --------------------------------------------------------------------------- --user (the user part only)
# install.py --user [--undo] [--dry-run]: only your part under the new names (launcher, menu entry,
# icons; old command + hidden old menu entry kept for their callers; the old config / data folders
# copied, then renamed <old>.migrated-<date>). No sudo, no system file. --undo puts back what was
# there before (a record in ~/.local/state/nfua/sharing/rename-user.json).
USER_SNAP = "rename-user.json"


def user_refusal(environ=None, dry=False):
    """The user part only touches HOME: refused inside a test harness whose HOME is the real one,
    and from an agent session when HOME is the user's real home (dry-run only reads)."""
    e = os.environ if environ is None else environ
    if dry:
        return None
    markers = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST",
               "NFUA_COMMON_INSTALL_FENCE") + OLD_HARNESS_MARKERS
    real_home = os.path.realpath(__import__("pwd").getpwuid(os.getuid()).pw_dir)
    if any(e.get(m) for m in markers) and os.path.realpath(os.path.expanduser("~")) == real_home:
        return "install.py --user: a test harness with the real HOME: refused"
    why = automation.session_problem(e)
    if why:
        return "install.py --user: " + why
    return None


def user_snap_paths():
    ins = user_installer()
    out = [ins.bin(APP), ins.applications(APP)]
    if OLD_APP:
        out += [ins.bin(OLD_APP), ins.applications(OLD_APP)]
    for z in SIZES:
        out.append(ins.icon_path(APP, z))
        if OLD_APP:
            out.append(ins.icon_path(OLD_APP, z))
    return out


def _user_snap_file():
    return paths.state_dir(N.ID, USER_SNAP)


def _fsnap(p):
    if os.path.islink(p):
        return {"kind": "link", "target": os.readlink(p)}
    if not os.path.isfile(p):
        return {"kind": "absent"}
    with open(p, "rb") as f:
        return {"kind": "file", "hex": f.read().hex(), "mode": os.stat(p).st_mode & 0o7777}


def user_rename(dry):
    print("Your part (no sudo):")
    if dry:
        migrate_folders(True)
        ok = user_part(True)
        park_old_folders(True)
        return ok
    snap = _user_snap_file()
    if not os.path.exists(snap):
        rec = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "files": {p: _fsnap(p) for p in user_snap_paths()},
               "dirs": {k: os.path.isdir(paths.app_dir(k, N.ID)) for k, _old in N.old_folders()}}
        os.makedirs(os.path.dirname(snap), mode=0o700, exist_ok=True)
        with open(snap + ".tmp", "w") as f:
            json.dump(rec, f)
        os.replace(snap + ".tmp", snap)
    if not user_part(False):
        return False
    park_old_folders(False)
    print("Done: your part has its new names (%s, menu entry \"Advanced sharing settings\"); the old command and "
          "a hidden old menu entry stay for their callers." % user_installer().bin(APP))
    return True


def user_rename_undo(dry):
    snap = _user_snap_file()
    print("Your part: back to before install.py --user")
    try:
        with open(snap) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        print("  no record (%s): nothing to undo" % snap)
        return True
    if dry:
        print("  would put back %d files and the old folders. Dry run: nothing changed." % len(rec["files"]))
        return True
    for p, b in rec["files"].items():
        if os.path.lexists(p):
            os.unlink(p)
        if b["kind"] == "file":
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(bytes.fromhex(b["hex"]))
            os.chmod(p, b.get("mode", 0o644))
        elif b["kind"] == "link":
            os.symlink(b["target"], p)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for kind, existed in rec["dirs"].items():
        d = paths.app_dir(kind, N.ID)
        if not existed and os.path.isdir(d):
            os.rename(d, d + ".undone-" + stamp)            # the copies, kept aside (never deleted)
            print("  moved %s aside to %s" % (d, d + ".undone-" + stamp))
    unpark_old_folders(False)
    for cmd in (["update-desktop-database", "-q", os.path.join(installer.data_home(), "applications")],
                ["gtk-update-icon-cache", "-q", "-f", "-t", os.path.join(installer.data_home(), "icons", "hicolor")]):
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
    os.rename(snap, snap + ".undone-" + stamp)
    return True


def user_main(argv):
    bad = [a for a in argv if a not in ("--user", "--undo", "--dry-run")]
    if bad:
        print("usage: install.py --user [--undo] [--dry-run]", file=sys.stderr)
        return 2
    dry = "--dry-run" in argv
    if not dry:
        automation.refuse("install.py --user")
    why = user_refusal(dry=dry)
    if why:
        print(why, file=sys.stderr)
        return 1
    ok = user_rename_undo(dry) if "--undo" in argv else user_rename(dry)
    return 0 if ok else 1


if __name__ == "__main__":
    if "--retire-old-names" in sys.argv[1:]:
        sys.exit(retire_main(sys.argv[1:]))
    if "--root-rename" in sys.argv[1:]:
        sys.exit(root_rename_main(sys.argv[1:]))
    if "--user" in sys.argv[1:]:
        sys.exit(user_main(sys.argv[1:]))
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, options=("--dry-run",), system=system, app=APP))
