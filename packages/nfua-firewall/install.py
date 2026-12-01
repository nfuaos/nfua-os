#!/usr/bin/env python3
"""Install NFUA Firewall (nfua-firewall). Run it yourself in a terminal.

    install.py              your part only: ~/.local/bin/nfua-firewall, two menu entries (firewall.cpl and
                            wf.msc), the icons. No sudo, nothing outside your home (audit H-03: a plain
                            run never touches the system).
    install.py --user-only  the same (the coordinator's deploy; allowed from an automation session started
                            with env -i). With --undo: removes your part only.
    install.py --helper     the system part, with sudo (asks for your password if sudo needs one): the
                            root service, its D-Bus and polkit files, the state folder, the ufw
                            application profiles: the app's own (File and Printer Sharing, Network
                            Discovery, NFUA Phone Link) and YOUR app profiles, the files named
                            nfua-fw-<name> (or legacy profile files from before the rename) in
                            ~/.config/nfua/firewall/app-profiles/ (README), installed as nfua-fw-<name>.
                            Run it again after an update (--status says when the installed service is
                            older than this folder's copy).
    install.py --dry-run    says everything it would do; changes nothing (with --helper: the system part)
    install.py --status     what is installed, and whether the installed service is this version
    sudo -n python3 install.py --root-rename [--undo] [--dry-run]
                            run as root, once (rebrand phase 4 wave 3; rootrename.py has the details):
                            any system part installed under the legacy names moves to
                            io.github.nfuaos.Firewall1 / nfua-firewall / nfua-fw-*;
                            the old files are backed up in /var/backups/nfua-firewall-root-rename, the
                            old state folder becomes <legacy>.migrated-<date>, the old bus
                            name is not served (retired, H-02). ufw profiles keep their [section] names,
                            so a rule that uses one keeps working. --undo puts the old state back
                            exactly. install.py --helper over an old-name install runs this step first
                            (with sudo).
    sudo -n python3 install.py --retire-old-names [--undo] [--dry-run]
                            run as root (--dry-run needs no root; retirenames.py has the details): the
                            service's old bus name is retired (audit H-02): its bus
                            activation, bus policy and polkit files still there are removed, the service
                            and its bus / polkit files are reinstalled from this folder (the service owns
                            only the new name), the system bus reloads; a copy of every file it removes
                            or replaces is kept in /var/backups/nfua-firewall-retire-old-names, and
                            --undo puts them back.
    install.py --undo       removes exactly what install.py put there: your part, the service, its D-Bus and
                            polkit files, the ufw application profiles (your list stays yours) and the state folder (a copy
                            of that folder is kept in ~/.local/share/nfua/firewall/removed-state-<time>/).
                            If the firewall is on, it asks first: leave it on (its rules stay ufw's) or
                            turn it off. It never decides that by itself: without a terminal to ask in,
                            say --leave-on or --turn-off. --dry-run: only says what it would do.

    install.py --system --destdir DIR
                            NFUA OS packaging (contract K1): the package's layout under DIR and nothing else
                            (see system() below); --helper refuses on a computer where the package's service
                            is installed (the package manager owns it)

During the move to the new names the old settings and data folders are copied once to
~/.config/nfua/firewall and ~/.local/share/nfua/firewall; the old settings folder is then renamed to
<old>.migrated-<date> (never deleted; --undo gives it its name back). No old-name command, menu entry
or icon is made (wave 2c); one that is still there is left alone (the coordinator removes those), and
--status lists the ones already gone under "old_names_gone", not as a problem. The root names move
with --root-rename (above).

Install never turns the firewall on or off and never adds a firewall rule: that is your click in
the window. Root never runs code from the user-writable app folder: the service is a root-owned
copy, refreshed only by running install.py --helper again.
"""

import hashlib
import configparser
import ipaddress
import json
import os
import re
import shutil
import subprocess
import time
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
if os.geteuid() == 0:                      # sudo ... --root-rename: no root-owned __pycache__ in your folders
    sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
import wire                                # noqa: E402  (finds the library)
from nfua_common import automation, config, installer, legacy, paths          # noqa: E402

APP = wire.APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
FAKE_ROOT = wire.env("ROOT", "")          # tests ($NFUA_FIREWALL_ROOT): a throwaway tree, no sudo
SERVICE = "/usr/local/libexec/nfua-firewall/nfua-firewall-service"
HELPER_DATA = "/usr/local/libexec/nfua-firewall/automation.txt"
ROOT_FILES = (  # (destination, source in the repo, mode)
    (SERVICE, "service/fwservice.py", 0o755),
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Firewall1.service", "system/io.github.nfuaos.Firewall1.service", 0o644),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Firewall1.conf", "system/io.github.nfuaos.Firewall1.conf", 0o644),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.firewall.policy", "system/io.github.nfuaos.firewall.policy", 0o644),
    ("/etc/ufw/applications.d/nfua-fw-sharing", "profiles/nfua-fw-sharing", 0o644),
    ("/etc/ufw/applications.d/nfua-fw-phonelink", "profiles/nfua-fw-phonelink", 0o644),
)
STATE_DIR = "/var/lib/nfua-firewall"
PROFILE_DIR = "/etc/ufw/applications.d"
PROFILE_PREFIX = "nfua-fw-"
# The names before the rename (wave 3, from the transition table when present): removed by install.py
# only when its manifest says it put them there; --root-rename --undo writes them back from the copy.
_OLD_APP = (wire.old_names() or [""])[0]
OLD_BUS_PREFIX = (legacy.old("name", "io.github.nfuaos") or [""])[0]
OLD_SERVICE = ("/usr/local/libexec/%s/%s-service" % (_OLD_APP, _OLD_APP)) if _OLD_APP else ""
OLD_STATE_DIR = ("/var/lib/" + _OLD_APP) if _OLD_APP else ""
OLD_PROFILE_PREFIX = (_OLD_APP[:-len("firewall")] + "fw-") if _OLD_APP.endswith("firewall") else ""
ALL_PROFILE_PREFIXES = (PROFILE_PREFIX, OLD_PROFILE_PREFIX) if OLD_PROFILE_PREFIX else (PROFILE_PREFIX,)
_PREFIX_PAT = ("%s|%s" % (re.escape(PROFILE_PREFIX), re.escape(OLD_PROFILE_PREFIX))
               if OLD_PROFILE_PREFIX else re.escape(PROFILE_PREFIX))
PROFILE_NAME = re.compile(r"^(%s)[a-z0-9][a-z0-9_-]{0,40}$" % _PREFIX_PAT)
OLD_ROOT_FILES = tuple(p for p in (
    OLD_SERVICE,
    ("/usr/share/dbus-1/system-services/%s.Firewall1.service" % OLD_BUS_PREFIX) if OLD_BUS_PREFIX else "",
    ("/etc/dbus-1/system.d/%s.Firewall1.conf" % OLD_BUS_PREFIX) if OLD_BUS_PREFIX else "",
    ("/usr/share/polkit-1/actions/%s.firewall.policy" % OLD_BUS_PREFIX) if OLD_BUS_PREFIX else "",
) if p)
LEGACY_PROFILES = tuple(OLD_PROFILE_PREFIX + x for x in ("qbittorrent", "steam")) if OLD_PROFILE_PREFIX else ()   # shipped by older versions: now the user's own
# Wave B1: app profiles of your list that carried other products' names (the old names are kept only to
# recognise them) become generic ones, ports unchanged: {old file rest: (new file rest, {old section:
# (new section, title, description)})}. The rules that used the old sections are renamed by the root
# service (nfua-firewall-service --rename-apps), then the old files go.
GENERIC_PROFILES = {
    "qbittorrent": ("torrent-client", {
        "qBittorrent": ("Torrent Client", "Torrent Client",
                        "Torrent client: incoming peer connections, DHT and uTP (TCP and UDP on the listening "
                        "port set in the client)")}),
    "steam": ("game-store-client", {
        "Steam Remote Play": ("Game Store Streaming", "Game Store Streaming",
                              "A game store client streaming games from this PC to another device on the local network"),
        "Steam LAN Transfers": ("Game Store LAN Transfers", "Game Store Local Network Transfers",
                                "A game store client copying installed games between computers on the same network, "
                                "and finding them")}),
}
RENAMED_DIR = "app-profiles-renamed"            # beside your list: the old files, kept (never installed)


def profile_dest_name(name):
    """The file name a profile of your list is installed under: nfua-fw-<rest> (or legacy prefix)."""
    prefixes = (PROFILE_PREFIX, OLD_PROFILE_PREFIX) if OLD_PROFILE_PREFIX else (PROFILE_PREFIX,)
    for p in prefixes:
        if name.startswith(p):
            return PROFILE_PREFIX + name[len(p):]
    return name


def old_profile_dest(dest):
    """Legacy profile destination for a new-name profile destination (else None)."""
    base = os.path.basename(dest)
    if OLD_PROFILE_PREFIX and dest.startswith(PROFILE_DIR + "/") and base.startswith(PROFILE_PREFIX):
        return PROFILE_DIR + "/" + OLD_PROFILE_PREFIX + base[len(PROFILE_PREFIX):]
    return None


def R(path):
    return FAKE_ROOT + path if FAKE_ROOT else path


def removable(dest):
    """True for a root file install.py (or --root-rename) writes: the shipped files under the new and the old
    names, or one ufw profile file of this app (PROFILE_DIR/<prefix><x>, nothing deeper). The
    install record is the user's own, writable file: only these of its paths reach `sudo rm` (audit H2)."""
    if not isinstance(dest, str):
        return False
    if dest == HELPER_DATA or dest in {d for d, _s, _m in ROOT_FILES} or dest in OLD_ROOT_FILES:
        return True
    base = dest[len(PROFILE_DIR) + 1:] if dest.startswith(PROFILE_DIR + "/") else ""
    return bool(PROFILE_NAME.match(base)) and dest == PROFILE_DIR + "/" + base


def manifest_path():
    return paths.data_dir(wire.FILES, "install-root.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def harness_reason():
    """Why the REAL system part must not run here, or None. A test harness (its markers) or a HOME
    that is not this user's real home means a test: only the fake root ($NFUA_FIREWALL_ROOT)."""
    marks = wire.harness_markers()
    if marks:
        return "inside a test harness (%s)" % ", ".join(marks)
    import pwd
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    if os.path.realpath(os.environ.get("HOME") or real) != real:
        return "HOME is not your real home (%s)" % os.environ.get("HOME")
    return None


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


def _real_sudo_guard(action):
    """Last line of defence before any real sudo call: never inside a harness or an agent session."""
    if FAKE_ROOT:
        return
    why = harness_reason()
    if why:
        raise SystemExit("install.py: refusing %s: %s" % (action, why))
    if automation.in_environ():
        raise SystemExit("install.py: refusing %s: started from an %s" % (action, automation.label()))
    why = agent_ancestor_problem()
    if why:
        raise SystemExit("install.py: refusing %s: started from an %s (%s)" % (action, automation.label(), why))


def automation_refusal(opts):
    if FAKE_ROOT or "--dry-run" in opts or "--user-only" in opts:
        return None                      # --user-only: user space only, never sudo
    why = harness_reason()
    if why:
        return "install.py: %s: the system part runs only in a fake root here (NFUA_FIREWALL_ROOT); nothing done" % why
    if automation.in_environ():
        return ("install.py: started from an %s: run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (automation.label(), automation.label()))
    why = agent_ancestor_problem()
    if why:
        return ("install.py: started from an %s (%s): run it yourself in a terminal "
                "(an %s may only use --dry-run and --status)" % (automation.label(), why, automation.label()))
    return None


def source_bytes(src):
    with open(os.path.join(HERE, src), "rb") as f:     # an absolute src (the user's list) stays itself
        return f.read()


def profile_sections(data):
    """The application names in a ufw profile file (each section needs ports=), or () when it is not one."""
    if len(data) > 16384:
        return ()
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        cp.read_string(data.decode("utf-8"))
    except (configparser.Error, UnicodeDecodeError):
        return ()
    names = tuple(cp.sections())
    return names if names and all(cp.get(n, "ports", fallback="").strip() for n in names) else ()


def user_profile_dir():
    return paths.config_dir(wire.FILES, "app-profiles")


def migrate_profiles(old, dry):
    """One time: profiles older versions shipped (torrent client, game store client) move to the user's own list, so
    a reinstall keeps them exactly as installed. Only when the list folder does not exist yet.
    Returns {name: path} for a dry run (the installed copy stands in for the user's)."""
    d = user_profile_dir()
    if os.path.isdir(d):
        return {}
    found = {}
    for n in LEGACY_PROFILES:
        for dest in (PROFILE_DIR + "/" + n, PROFILE_DIR + "/" + profile_dest_name(n)):   # also after --root-rename
            if dest in old.get("files", {}) and os.path.isfile(R(dest)):
                found[n] = R(dest)
                break
    if not found:
        return {}
    if dry:
        for n in found:
            print("  would keep %s as your own app profile: %s" % (n, os.path.join(d, n)))
        return found
    os.makedirs(d, exist_ok=True)
    for n, path in found.items():
        shutil.copyfile(path, os.path.join(d, n))
        print("  %s is now your own app profile: %s" % (n, os.path.join(d, n)))
    return {}


def generic_profile(data, sections):
    """The generic profile text for an old one (DATA): each old [section] renamed with its new title and
    description, its ports exactly as they were. None when DATA is not exactly that old profile (other
    sections, a section without ports): such a file stays as it is."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        cp.read_string(data.decode("utf-8"))
    except (configparser.Error, UnicodeDecodeError):
        return None
    if not cp.sections() or any(sec not in sections for sec in cp.sections()):
        return None
    out = []
    for sec in cp.sections():
        ports = cp.get(sec, "ports", fallback="").strip()
        if not ports:
            return None
        name, title, desc = sections[sec]
        out += ["[%s]" % name, "title=%s" % title, "description=%s" % desc, "ports=%s" % ports, ""]
    return ("\n".join(out).rstrip("\n") + "\n").encode("utf-8")


def rename_user_profiles(extra, dry, old=None):
    """Your list's app profiles with other products' names (GENERIC_PROFILES) become the generic ones:
    nfua-fw-<new> with the new [sections], your ports unchanged; the old file moves to
    ~/.config/nfua/firewall/app-profiles-renamed/ (kept, never installed). A new name that is already in
    your list wins (the old file is then left alone). EXTRA: the dry run's stand-ins ({name: path}).
    Returns (extra for user_profiles, names to leave out, {old file rest: new file rest} done)."""
    d = user_profile_dir()
    files = dict(extra or {})
    try:
        for n in os.listdir(d):
            files.setdefault(n, os.path.join(d, n))
    except OSError:
        pass
    new_extra, skip, done = dict(extra or {}), set(), {}
    for n in sorted(files):
        rest = next((n[len(p):] for p in ALL_PROFILE_PREFIXES if n.startswith(p)), None)
        if rest not in GENERIC_PROFILES:
            continue
        new_rest, sections = GENERIC_PROFILES[rest]
        new_name = PROFILE_PREFIX + new_rest
        if new_name in files:
            continue
        try:
            data = source_bytes(files[n])
        except OSError:
            data = None
        for dest in (PROFILE_DIR + "/" + p + rest for p in ALL_PROFILE_PREFIXES):
            prev = (old or {}).get("files", {}).get(dest)
            if prev and os.path.isfile(R(dest)):        # its port changed in the window since the last install?
                now = source_bytes(R(dest))
                if sha(now) != prev and now != data:
                    print("  %s was changed in the window since the last install: its ports are kept" % dest)
                    data = now
                break
        text = generic_profile(data, sections) if data is not None else None
        if text is None:
            print("  %s: not the profile this app used to ship (other sections): left as it is" % files[n])
            continue
        done[rest] = new_rest
        skip.add(n)
        if dry:
            tmp = tempfile.NamedTemporaryFile(delete=False, prefix="nfua-fw-dry-")
            tmp.write(text)
            tmp.close()
            import atexit
            atexit.register(lambda p=tmp.name: os.path.exists(p) and os.unlink(p))
            new_extra[new_name] = tmp.name
            new_extra.pop(n, None)
            print("  would rename your app profile %s to %s (generic names, the same ports; the old file kept in %s)"
                  % (n, new_name, os.path.join(os.path.dirname(d), RENAMED_DIR)))
            continue
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, new_name), "wb") as f:
            f.write(text)
        new_extra.pop(n, None)
        if files[n].startswith(d + "/"):
            keep = os.path.join(os.path.dirname(d), RENAMED_DIR)
            os.makedirs(keep, exist_ok=True)
            os.replace(files[n], os.path.join(keep, n))
            print("  your app profile %s is now %s (generic names, the same ports); the old file is in %s"
                  % (n, new_name, keep))
        else:
            print("  your app profile %s is now %s (generic names, the same ports)" % (n, new_name))
    return new_extra, skip, done


def user_profiles(extra=None, quiet=False, skip=()):
    """[(dest, source path, mode)] for the user's own app profiles (~/.config/nfua/firewall/app-profiles).
    Two files for one destination (new and legacy names): the new name wins."""
    d = user_profile_dir()
    files = dict(extra or {})
    try:
        for n in os.listdir(d):
            files[n] = os.path.join(d, n)
    except OSError:
        pass
    for n in skip:
        files.pop(n, None)
    shipped = {dest for dest, _src, _m in ROOT_FILES}
    out, seen = [], set()
    for n in sorted(files):                      # new prefix sorts before legacy prefix
        path, dest = files[n], PROFILE_DIR + "/" + profile_dest_name(n)
        why = None
        if dest in seen:
            why = "%s is in your list too (the new name wins)" % os.path.basename(dest)
        elif not PROFILE_NAME.match(n):
            why = "the name must be nfua-fw-<lowercase letters, digits, - or _>"
        elif dest in shipped:
            why = "this app ships that file itself"
        elif not os.path.isfile(path):
            why = "not a file"
        else:
            try:
                ok = profile_sections(source_bytes(path))
            except OSError:
                ok = ()
            if not ok:
                why = "not a ufw application profile ([Name] sections with ports=)"
        if why:
            if not quiet:
                print("  skipped %s: %s" % (path, why))
            continue
        seen.add(dest)
        out.append((dest, path, 0o644))
    return out


def root_files(extra=None, quiet=False, skip=()):
    return list(ROOT_FILES) + [(HELPER_DATA, automation.DATA_FILE, 0o644)] + user_profiles(extra, quiet, skip)


def private_interface():
    """The interface of the default route, when its network is a private (home) one."""
    try:
        routes = json.loads(subprocess.run(["ip", "-j", "route", "show", "default"], capture_output=True,
                                           text=True, timeout=5).stdout or "[]")
        addrs = json.loads(subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True,
                                          timeout=5).stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    for r in routes:
        dev = r.get("dev")
        for link in addrs:
            if link.get("ifname") != dev:
                continue
            for a in link.get("addr_info", []):
                if a.get("family") == "inet":
                    net = ipaddress.ip_interface("%s/%s" % (a["local"], a["prefixlen"])).network
                    if net.is_private:
                        return dev, str(net)
    return None


def initial_state():
    p = private_interface()
    nets = {p[0]: "private"} if p else {}
    return (json.dumps({"version": 1, "networks": nets, "rules": {}, "order": []}, indent=1) + "\n").encode(), p


def root_run(argv, dry):
    """One command as root: sudo for real, plain inside a fake root (tests)."""
    if dry:
        print("  would run: %s" % " ".join(argv))
        return 0
    _real_sudo_guard("sudo %s" % argv[0])
    cmd = list(argv) if FAKE_ROOT else ["sudo"] + list(argv)
    return subprocess.run(cmd).returncode


def root_write(dest, data, mode, dry):
    path = R(dest)
    if dry:
        print("  would write %s (%d bytes, mode %o, root)" % (dest, len(data), mode))
        return True
    with tempfile.NamedTemporaryFile(delete=False, prefix="nfua-fw-") as f:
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
        _real_sudo_guard("sudo install %s" % dest)
        rc = subprocess.run(["sudo", "install", "-D", "-o", "root", "-g", "root", "-m", "%o" % mode, tmp, path]).returncode
        return rc == 0
    finally:
        os.unlink(tmp)


def state_file():
    """The installer's record: the new settings folder's, or the old folder's while it is not copied yet
    (a dry run or --status never copies)."""
    new = paths.config_dir(wire.FILES, "install-state.json")
    if not os.path.exists(new):
        for old in wire.old_names():
            p = os.path.join(config.config_home(), old, "install-state.json")
            if os.path.isfile(p):
                return p
    return new


def make_ins():
    return installer.Installer(APP, here=HERE, state_file=state_file())


def old_name_path(path):
    """Is PATH one of the files an install under an old name made (command, menu entries, icon)?
    Such records stay in the install record so --undo puts the state before the rename back."""
    base = os.path.basename(path)
    for ext in (".desktop", ".png", ".svg"):
        if base.endswith(ext):
            base = base[:-len(ext)]
    return any(base in (old, old + "-advanced") for old in wire.old_names())


OLD_CONFIG_NOTE = "old-config-renamed.json"     # in the new folder: what install.py renamed (for --undo)


def retire_old_config(now=None):
    """Once the old settings folder (~/.config/<old name>) was copied to the new one, rename it to
    <old>.migrated-<date> (never deleted). Recorded in the new folder for --undo."""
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
        print("  %s copied to %s; the old folder is now %s" % (p, paths.config_dir(wire.FILES), to))
        done.append({"from": p, "to": to})
    if done:
        note = paths.config_dir(wire.FILES, OLD_CONFIG_NOTE)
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
    note = paths.config_dir(wire.FILES, OLD_CONFIG_NOTE)
    try:
        with open(note) as f:
            moves = json.load(f)
    except (OSError, ValueError):
        return []
    back = []
    for m in reversed(moves):
        if os.path.isdir(m["to"]) and not os.path.lexists(m["from"]):
            os.rename(m["to"], m["from"])
            print("  %s has its old name again" % m["from"])
            back.append(m["from"])
    os.remove(note)
    return back


def user_part(dry):
    run = os.path.join(HERE, "run.py")
    if dry:
        i = make_ins()
        print("Your part:")
        for old in wire.old_names():
            if os.path.isdir(os.path.join(config.config_home(), old)):
                print("  would copy ~/.config/%s and ~/.local/share/%s to %s, %s once; the old settings folder "
                      "becomes %s.migrated-<date>" % (old, old, paths.config_dir(wire.FILES), paths.data_dir(wire.FILES), old))
        print("  would write %s (runs %s)" % (i.bin(APP), run))
        print("  would write %s (NFUA Firewall, Keywords firewall.cpl)" % i.applications(APP))
        print("  would write %s (... with Advanced Security, Keywords wf.msc)" % i.applications(APP + "-advanced"))
        print("  would write the icon %s in sizes %s" % (APP, ", ".join(str(s) for s in SIZES)))
        return True
    wire.migrate()                       # before the state file makes the new folder
    retire_old_config()
    ins = installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))
    ins.launcher(APP, ["/usr/bin/python3", run])
    entries_and_icons(ins, ins.bin(APP))
    ins.finish()
    return True


def entries_and_icons(ins, command):
    """The two menu entries (firewall.cpl, wf.msc) and the icon through INS (the user's Installer or the
    package's Stage; both have desktop_entry / icon_file); COMMAND = what they run (~/.local/bin/nfua-firewall,
    or the packaged nfua-firewall)."""
    ins.desktop_entry(APP, Name="NFUA Firewall", GenericName="Firewall",
                      Comment="Turn the firewall on or off, allow apps, restore defaults (ufw)",
                      Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                      Categories="System;Settings;Security;",
                      Keywords="firewall;firewall.cpl;ufw;allow app;ports;network;security;",
                      StartupWMClass=APP)
    ins.desktop_entry(APP + "-advanced", Name="NFUA Firewall with Advanced Security",
                      GenericName="Firewall rules", Comment="Inbound and outbound rules, monitoring (ufw)",
                      Exec="%s --page advanced" % command, Icon=APP, Terminal=False, StartupNotify=False,
                      Categories="System;Settings;Security;",
                      Keywords="wf.msc;firewall;advanced security;inbound rules;outbound rules;ufw;",
                      StartupWMClass=APP)
    import appicon                       # the user's set picture (slot firewall.app), byte for byte
    appicon.install(ins, APP, SIZES)


# ---------------------------------------------------------------- the package (NFUA OS, contract K1)
# install.py --system --destdir DIR: the installed layout under DIR and nothing else (no home folder, no folder
# move, no sudo, no ufw call). The root service goes to /usr/libexec/nfua under the name it has today
# (paths.helper_path gives the same name in both layouts; model.SERVICE_COPY reads it there), bus-activated from
# /usr/share/dbus-1/system-services, its bus policy in /usr/share/dbus-1/system.d and its polkit actions in
# /usr/share/polkit-1/actions (plan 3.3). The app's own ufw application profiles (File and Printer Sharing,
# Network Discovery, NFUA Phone Link) go to /etc/ufw/applications.d (conffiles). The state folder
# /var/lib/nfua-firewall is made by the service at its first change; until then every network is Public (the
# user marks the home network Private in the window). The firewall stays off: nothing is enabled.
PKG_BUS = "io.github.nfuaos.Firewall1"
PKG_POLKIT = "io.github.nfuaos.firewall"
PKG_SERVICE = "/usr/libexec/nfua/nfua-firewall-service"
PKG_PROFILES = ("nfua-fw-sharing", "nfua-fw-phonelink")
SYSTEM_SKIP = ("shots", "tests", "packaging", "system", "mockups")
# repo-only files: the installer and its root steps (rename / retire the old names), a worktree's link file
SYSTEM_SKIP_FILES = ("install.py", "rootrename.py", "retirenames.py", ".git")


def packaged():
    """The package's service when it is installed (under the fake root in tests), else None."""
    return PKG_SERVICE if os.path.exists(R(PKG_SERVICE)) else None


def system(st):
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    entries_and_icons(st, APP)
    name = os.path.basename(PKG_SERVICE)
    st.helper(name, source=os.path.join(HERE, "service", "fwservice.py"))
    st.dbus_system_service(PKG_BUS, "/usr/bin/python3 -I -B " + st.helper_path(name))
    st.dbus_policy(PKG_BUS, source=os.path.join(HERE, "system", PKG_BUS + ".conf"))
    st.polkit(PKG_POLKIT, source=os.path.join(HERE, "system", PKG_POLKIT + ".policy"))
    for prof in PKG_PROFILES:
        st.file(PROFILE_DIR + "/" + prof, os.path.join(HERE, "profiles", prof))
    return 0


def root_part(dry):
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    man = {"files": {}, "state_created": False}
    rr = rootrename_module()
    if rr.pending():                             # installed under the old root names: they move first
        print("  installed under the old root names: they move first (install.py --root-rename)")
        if FAKE_ROOT or dry:
            rc = rr.forward(dry)                 # a fake root, or a dry run (reads only): in this process
        else:
            rc = root_run(["/usr/bin/python3", "-B", os.path.join(HERE, "install.py"), "--root-rename"], dry)
        if rc != 0:
            print("  FAILED: install.py --root-rename (exit %s); nothing more changed" % rc)
            return False
    old = read_manifest()
    extra, skip, _renamed = rename_user_profiles(migrate_profiles(old, dry), dry, old)
    files = root_files(extra, skip=skip)
    wanted = {dest for dest, _src, _m in files}
    for dest, src, mode in files:
        data = source_bytes(src)
        installed = R(dest)
        prev = old.get("files", {}).get(dest)
        od = old_profile_dest(dest)
        if not os.path.isfile(installed) and od and od in old.get("files", {}) and os.path.isfile(R(od)):
            installed, prev = R(od), old["files"][od]          # the same profile under its old file name
        if os.path.isabs(src) and src.startswith(user_profile_dir() + "/") and os.path.isfile(installed):
            now = source_bytes(installed)    # changed in the window since (Allowed apps' port Update)? keep that
            if sha(now) != (prev or sha(now)) and now != data:
                data = now
                if not dry:
                    with open(src, "wb") as f:
                        f.write(now)
                print("  %s was changed in the window since the last install: kept, and copied to %s" % (dest, src))
        if os.path.exists(R(dest)) and dest not in old.get("files", {}):
            print("  %s exists and was not put there by install.py: left alone" % dest)
            continue
        if not root_write(dest, data, mode, dry):
            print("  FAILED to write %s" % dest)
            return False
        man["files"][dest] = sha(data)
    generic = {PROFILE_DIR + "/" + PROFILE_PREFIX + r for r, _s in GENERIC_PROFILES.values()}
    rename_failed = False
    if generic & wanted:        # rules that still use an old app name follow the generic profiles
        if FAKE_ROOT:
            argv = [sys.executable, "-I", R(SERVICE), "--rename-apps", "--root", FAKE_ROOT]
        else:
            argv = ["/usr/bin/python3", "-I", SERVICE, "--rename-apps"]
        if dry:
            print("  would run %s (rules that use an old app profile name get the new one)" % " ".join(argv[1:]))
        elif root_run(argv, dry) != 0:
            rename_failed = True
            print("  FAILED: renaming the rules that use the old app profile names; the old profile files are kept")
    legacy = {PROFILE_DIR + "/" + p + r for r in GENERIC_PROFILES for p in ALL_PROFILE_PREFIXES}
    for dest in old.get("files", {}):           # an app profile taken out of your list
        if dest in wanted or not dest.startswith(PROFILE_DIR + "/") or not os.path.exists(R(dest)):
            continue
        if rename_failed and dest in legacy:
            man["files"][dest] = old["files"][dest]
            continue
        if not removable(dest):
            print("  %r in your install record is not a file install.py writes: left alone" % dest)
            continue
        renamed = PROFILE_DIR + "/" + profile_dest_name(os.path.basename(dest))
        base = os.path.basename(dest)
        rest = next((base[len(p):] for p in ALL_PROFILE_PREFIXES if base.startswith(p)), "")
        if renamed != dest and renamed in wanted:
            print("  %s is now %s (same [sections]: rules that use it keep working)" % (dest, renamed))
        elif rest in GENERIC_PROFILES and PROFILE_DIR + "/" + PROFILE_PREFIX + GENERIC_PROFILES[rest][0] in wanted:
            print("  %s is now %s (generic names; the rules that used it were renamed)" % (
                dest, PROFILE_DIR + "/" + PROFILE_PREFIX + GENERIC_PROFILES[rest][0]))
        elif profile_in_use(dest):
            print("  note: a ufw rule still uses %s; ufw keeps that rule working with the ports it has" % dest)
        if root_run(["rm", "-f", "--", R(dest)], dry) != 0 and not dry:
            man["files"][dest] = old["files"][dest]
    if not os.path.exists(R(STATE_DIR + "/state.json")):
        data, p = initial_state()
        print("  %s the state folder %s (root 0755)%s" % ("would make" if dry else "making", STATE_DIR,
                                                          "; %s (%s) starts as a Private network" % p if p else ""))
        if root_run(["install", "-d", "-m", "0755", R(STATE_DIR)] if FAKE_ROOT else
                    ["install", "-d", "-o", "root", "-g", "root", "-m", "0755", STATE_DIR], dry) != 0 and not dry:
            return False
        if not root_write(STATE_DIR + "/state.json", data, 0o644, dry):
            return False
        man["state_created"] = True
    else:
        man["state_created"] = old.get("state_created", False)
        print("  %s/state.json is there already: kept" % STATE_DIR)
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                  "org.freedesktop.DBus.ReloadConfig"], dry)
    if not dry:
        os.makedirs(os.path.dirname(manifest_path()), exist_ok=True)
        with open(manifest_path(), "w") as f:
            json.dump(man, f, indent=1)
    print("  The firewall itself is not changed (ufw stays %s)." % ufw_state())
    return not rename_failed


def read_manifest():
    """This account's record of the system part, plus the files a root rename (--root-rename, run as
    root) made, so install and --undo know those too."""
    try:
        with open(manifest_path()) as f:
            man = json.load(f)
    except (OSError, ValueError):
        man = {}
    rr = rootrename_module().read_manifest()      # world-readable; None when there is none
    if rr:
        man.setdefault("files", {})
        for d, h in list(rr.get("created", {}).items()) + list(rr.get("compat", {}).items()):
            man["files"].setdefault(d, h)
        if rr.get("state_copied"):
            man.setdefault("state_created", True)
    return man


def ufw_state():
    try:
        with open(R("/etc/ufw/ufw.conf")) as f:
            return "on" if "ENABLED=yes" in f.read() else "off"
    except OSError:
        return "unknown"


def install(opts):
    """Plain install.py (or --user-only): your part only, never sudo (audit H-03)."""
    dry = "--dry-run" in opts
    if "--leave-on" in opts or "--turn-off" in opts:
        print("install.py: --leave-on / --turn-off go with --undo", file=sys.stderr)
        return 2
    if not user_part(dry):
        return False
    print("Your part %s; the system part was left as it is (it is installed or updated only with "
          "install.py --helper)." % ("checked" if dry else "done"))
    return True


def helper(opts):
    """install.py --helper: the system part (sudo). The only install action that changes the system."""
    dry = "--dry-run" in opts
    if "--user-only" in opts or "--leave-on" in opts or "--turn-off" in opts:
        print("install.py: --helper installs the system part; --user-only / --leave-on / --turn-off do not go "
              "with it", file=sys.stderr)
        return 2
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    if packaged():                               # plan 3.3: the package owns the service (dpkg), never a second copy
        print("install.py --helper: the NFUA Firewall package already has its root service (%s): nothing to "
              "install; the package manager updates it" % PKG_SERVICE, file=sys.stderr)
        return 2
    if not root_part(dry):
        return False
    print("Done%s. Open it: nfua-firewall (firewall.cpl), nfua-firewall --page advanced (wf.msc)." %
          (" (dry run: nothing changed)" if dry else ""))
    return True


def profile_in_use(dest):
    """Does a ufw rule still use one of this file's profiles? (reads ufw's root-only files with sudo)"""
    try:
        names = profile_sections(source_bytes(R(dest)))
    except OSError:
        names = ()
    for f in ("/etc/ufw/user.rules", "/etc/ufw/user6.rules"):
        if FAKE_ROOT:
            try:
                text = open(R(f)).read()
            except OSError:
                continue
        else:
            _real_sudo_guard("sudo cat %s" % f)
            text = subprocess.run(["sudo", "cat", f], capture_output=True, text=True).stdout
        for line in text.splitlines():
            if line.startswith("### tuple ###") and any((" %s " % n.replace(" ", "%20")) in line for n in names):
                return True
    return False


def ask_ufw(opts, dry):
    """When ufw is on: 'leave' or 'off', from the flag or the user's answer; None = stop here."""
    if ufw_state() != "on":
        return "leave"
    if "--leave-on" in opts and "--turn-off" in opts:
        print("install.py: --leave-on or --turn-off, not both", file=sys.stderr)
        return None
    if "--leave-on" in opts:
        return "leave"
    if "--turn-off" in opts:
        return "off"
    if dry:
        print("The firewall (ufw) is on: undo will ask whether to leave it on (its rules stay ufw's) or turn it off.")
        return "leave"
    if not sys.stdin.isatty():
        print("install.py: the firewall (ufw) is on. Say what undo should do with it: --leave-on (its rules stay "
              "ufw's) or --turn-off. Nothing was changed.", file=sys.stderr)
        return None
    print("The firewall (ufw) is on. Undo removes this app; what about the firewall?")
    print("  l = leave it on (its rules stay ufw's: `sudo ufw status` shows them, `sudo ufw disable` turns it off)")
    print("  t = turn it off now (sudo ufw disable; the rules are kept by ufw)")
    print("  c = cancel, change nothing")
    while True:
        try:
            a = input("Leave on, turn off or cancel? [l/t/c] ").strip().lower()
        except EOFError:
            return None
        if a in ("l", "leave"):
            return "leave"
        if a in ("t", "turn off", "off"):
            return "off"
        if a in ("c", "cancel", ""):
            return None


def keep_state_copy(dry, state_dir=STATE_DIR, suffix=""):
    """A copy of the state folder (rule names, backups, changes.log: world-readable) for the user."""
    src = R(state_dir)
    if not os.path.isdir(src):
        return None
    dest = paths.data_dir(wire.FILES, "removed-state-" + time.strftime("%Y%m%d-%H%M%S") + suffix)
    if dry:
        print("  would copy %s to %s (yours)" % (state_dir, dest))
        return dest
    try:
        shutil.copytree(src, dest)
    except (OSError, shutil.Error) as e:
        print("  note: could not copy everything of %s: %s" % (state_dir, e))
    return dest


def undo(opts):
    dry = "--dry-run" in opts
    why = automation_refusal(opts)
    if why:
        print(why, file=sys.stderr)
        return 1
    if "--user-only" in opts:
        if dry:
            print("Your part: would remove the launcher, the two menu entries and the icons")
            return True
        return user_undo()
    choice = ask_ufw(opts, dry)
    if choice is None:
        return 1
    ok = True
    if dry:
        print("Your part: would remove the launcher, the two menu entries and the icons")
    else:
        ok = user_undo()
    man = read_manifest()
    print("System part (sudo)%s:" % (" in %s" % FAKE_ROOT if FAKE_ROOT else ""))
    for dest, digest in man.get("files", {}).items():
        if not removable(dest):
            print("  %r in your install record is not a file install.py writes: left alone" % (dest,))
            continue
        path = R(dest)
        if not os.path.exists(path):
            continue
        if dest.startswith(PROFILE_DIR + "/") and profile_in_use(dest):
            print("  note: a ufw rule still uses %s; ufw keeps that rule working with the ports it has" % dest)
        if root_run(["rm", "-f", "--", path], dry) != 0:
            ok = False
    root_run(["rmdir", "--ignore-fail-on-non-empty", "--", R(os.path.dirname(SERVICE))], dry)
    ours_old = any(d in OLD_ROOT_FILES for d in man.get("files", {}))    # installed before the root rename
    if ours_old and OLD_SERVICE:
        root_run(["rmdir", "--ignore-fail-on-non-empty", "--", R(os.path.dirname(OLD_SERVICE))], dry)
    for state_dir, suffix in ((STATE_DIR, ""), (OLD_STATE_DIR, "-old-name") if ours_old else (None, None)):
        if not state_dir or not os.path.exists(R(state_dir)):
            continue
        copy = keep_state_copy(dry, state_dir, suffix)
        if root_run(["rm", "-rf", "--", R(state_dir)], dry) != 0:
            ok = False
        elif copy and not dry:
            print("  %s removed; a copy is in %s" % (state_dir, copy))
    rr = rootrename_module()
    if rr.read_manifest():                       # a root rename's record: --root-rename --undo would bring the
        retired = "%s/manifest.uninstalled-%s.json" % (rr.BACKUP, time.strftime("%Y%m%d-%H%M%S"))  # old files back
        if root_run(["mv", "-n", "--", R(rr.MANIFEST), R(retired)], dry) != 0:
            ok = False
        elif not dry:
            print("  the root rename's record is now %s (its backups stay in %s)" % (retired, rr.BACKUP))
    if not FAKE_ROOT:
        root_run(["dbus-send", "--system", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                  "org.freedesktop.DBus.ReloadConfig"], dry)
    if choice == "off":
        if FAKE_ROOT:
            if not dry:
                conf = R("/etc/ufw/ufw.conf")
                with open(conf) as f:
                    text = f.read()
                with open(conf, "w") as f:
                    f.write(text.replace("ENABLED=yes", "ENABLED=no"))
            print("  %s ufw disable (fake root: ENABLED=no)" % ("would run" if dry else "ran"))
        elif root_run(["ufw", "disable"], dry) != 0:
            ok = False
    if not dry:
        try:
            os.unlink(manifest_path())
        except OSError:
            pass
    st = ufw_state()
    if st == "on":
        print("The firewall (ufw) is still ON, with its rules (they are ufw's now: sudo ufw status).")
        print("To turn it off:  sudo ufw disable")
    else:
        print("The firewall (ufw) is %s." % st)
    return ok


def user_undo():
    """Your part back to what it was; the renamed old settings folder gets its name back."""
    wire.migrate()                       # an install made before the move: its record moves first
    ok = make_ins().undo() is not False
    restore_old_config()
    return ok


def status(opts=frozenset()):
    i = make_ins()
    man = read_manifest()
    files = {}
    for dest, src, _mode in root_files(quiet=True):
        path = R(dest)
        entry = {"present": os.path.exists(path), "ours": dest in man.get("files", {})}
        if entry["present"]:
            try:
                with open(path, "rb") as f:
                    entry["current"] = sha(f.read()) == sha(source_bytes(src))
            except OSError:
                entry["current"] = None
        files[dest] = entry
    user, gone = {}, []
    for path, st in i.status():
        if st == "missing" and old_name_path(path):
            gone.append(path)            # an old-name file the clean-up took away: not a problem
        else:
            user[path] = st
    rr = rootrename_module()
    rn = retirenames_module()
    old_root = [d for d in rr.old_files() if os.path.lexists(R(d))] + sorted(rr.old_profiles())
    out = {"user": user, "old_names_gone": gone, "system": files,
           "root_rename": "pending" if rr.pending() else "done" if rr.read_manifest() else "not needed",
           "old_root_names_present": old_root, "old_names_retired": bool(rn.read_manifest()),
           "old_state_dir": bool(OLD_STATE_DIR) and os.path.isdir(R(OLD_STATE_DIR)),
           "state_dir": os.path.isdir(R(STATE_DIR)),
           "service_current": files[SERVICE].get("current"), "firewall": ufw_state()}
    if files[SERVICE]["present"] and files[SERVICE].get("current") is False:
        out["note"] = "the installed service is older than the repo copy: run install.py --helper again"
    if packaged():
        out["packaged"] = PKG_SERVICE            # the package's service (the package manager updates it)
    print(json.dumps(out, indent=1))
    return True


def rootrename_module():
    """rootrename.py with this module handed in (never `import install` there: on sys.path that name can
    find the library's own installer first)."""
    mod = sys.modules.get("nfua_firewall_rootrename")
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("nfua_firewall_rootrename", os.path.join(HERE, "rootrename.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)          # this folder's file, whatever sys.path holds
    mod.I = sys.modules[__name__]
    return mod


def retirenames_module():
    """retirenames.py, loaded like rootrename.py (this folder's file, this module handed in)."""
    mod = sys.modules.get("nfua_firewall_retirenames")
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("nfua_firewall_retirenames", os.path.join(HERE, "retirenames.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    mod.I = sys.modules[__name__]
    mod.RR = rootrename_module()
    return mod


if __name__ == "__main__":
    sys.modules.setdefault("install", sys.modules[__name__])
    if "--root-rename" in sys.argv[1:]:                 # root step, run as root (rebrand phase 4 wave 3)
        sys.exit(rootrename_module().main(sys.argv[1:], sys.modules[__name__]))
    if "--retire-old-names" in sys.argv[1:]:            # root step, run as root (audit H-02)
        sys.exit(retirenames_module().main(sys.argv[1:]))
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, extra={"--helper": helper},
                                  options=("--dry-run", "--leave-on", "--turn-off", "--user-only"),
                                  system=system, app=APP))
