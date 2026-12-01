"""Uninstalling, the safe way. No Qt here: plans, checks, command lines, the log.

    plan(program, ...)      runs the SIMULATION (changes nothing) and says what would happen,
                            or why the program is refused
    steps(plan, purge)      the exact command lines of the real run, each one re-checked
    check_step(step, plan)  the last look at a command line before it is started

Rules kept here (README "Uninstalling"):
  - never `apt autoremove`, never an option that removes automatic packages, never an
    upgrade / update / install as a side effect, never a held package;
  - the real command names exactly the packages the simulation listed: no shell, no
    patterns, DEBIAN_FRONTEND=noninteractive;
  - a step that needs root runs through pkexec (polkit: the session's agent asks for the password
    in a window; `sudo -n` failed silently on a fresh install without passwordless sudo). The
    automation-session gate (tools.may_change) stays in front of it: such a session never gets here;
  - hand-installed programs go to the Trash, file by file from a fenced list.
"""

import datetime
import os
import re

import wire  # noqa: F401  (puts nfua_common on the path)
import inventory
import protect
import tools
from nfua_common import paths
from tools import HOME, ENV_TOOL

PKG_NAME = re.compile(r"\A[a-z0-9][a-z0-9+.\-]*(:[a-z0-9][a-z0-9\-]*)?\Z")
PKG_VERSION = re.compile(r"\A[A-Za-z0-9.+~:\-]+\Z")
SNAP_NAME = re.compile(r"\A[a-z0-9][a-z0-9\-]*\Z")
FLATPAK_REF = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.\-/]*\Z")
STEAM_ID = re.compile(r"\A[0-9]{1,10}\Z")

# Options of every apt-get call, simulated or real (the same list, so the real run solves the
# same problem the simulation showed):
APT_OPTIONS = [
    "-o", "APT::Get::AutomaticRemove=false",           # automatic packages are never removed along
    "-o", "APT::Get::allow-change-held-packages=false",
    "-o", "APT::Get::allow-remove-essential=false",
    "-o", "APT::Get::Download=false",                  # nothing is ever fetched
    "-o", "APT::Get::Fix-Broken=false",
    "-o", "DPkg::Lock::Timeout=0",                     # another package tool running = fail at once
    "-o", "Dpkg::Use-Pty=0",
]
PACKAGE_TOOLS = {"apt", "apt-get", "aptitude", "dpkg", "synaptic", "unattended-upgr", "unattended-upgrade",
                 "gdebi", "gdebi-gtk", "update-manager", "do-release-upgr", "apt.systemd.dai"}
LOCK_WORDS = ("Could not get lock", "Unable to acquire the dpkg frontend lock", "is another process using it",
              "Unable to lock the administration directory", "dpkg frontend lock")


FORBIDDEN_WORDS = {"autoremove", "auto-remove", "upgrade", "dist-upgrade", "full-upgrade", "update",
                   "--fix-broken", "-f", "--fix-missing", "-m", "--unused", "--all"}


class Refused(Exception):
    pass


class Sim:
    """A parsed `apt-get -s` run."""

    def __init__(self, rc, out, err, command):
        self.rc = rc
        self.output = out + (("\n" + err) if err.strip() else "")
        self.command = command
        self.remove, self.purge, self.install = [], [], []        # [(name, version)]
        self.orphans, self.held, self.errors = [], [], []
        block = None
        for line in self.output.splitlines():
            m = re.match(r"(Remv|Purg|Inst) (\S+)(?: \[([^\]]*)\])?", line)
            if m:
                {"Remv": self.remove, "Purg": self.purge, "Inst": self.install}[m.group(1)].append(
                    (m.group(2), m.group(3) or ""))
                block = None
            elif "no longer required" in line:
                block = self.orphans
            elif "packages will be installed:" in line or "packages will be upgraded:" in line:
                block = self._added = getattr(self, "_added", [])
            elif "held packages will be changed" in line:
                block = self.held
            elif line.startswith(("E: ", "W: ")):
                if line.startswith("E: "):
                    self.errors.append(line[3:])
                block = None
            elif line.startswith("  ") and block is not None:
                block.extend(w.rstrip("*") for w in line.split())
            else:
                block = None
        have = {n for n, v in self.install}
        self.install += [(n, "") for n in getattr(self, "_added", []) if n not in have]

    @property
    def gone(self):
        return self.remove + self.purge


def norm(name, pkgs):
    """The name as dpkg lists it ('htop' for 'htop:amd64' when that is how it is installed)."""
    if name in pkgs:
        return name
    bare = name.split(":", 1)[0]
    if bare in pkgs and (":" not in name or pkgs[bare].arch in (name.split(":", 1)[1], "all")):
        return bare
    for n in pkgs:
        if n.split(":", 1)[0] == bare and ":" not in name:
            return n
    return name


def simulate(verb, names, extra=()):
    """`apt-get -s <verb> names`: changes nothing, needs no root."""
    for n in names:
        if not PKG_NAME.fullmatch(n):
            raise Refused("not a package name: %r" % n)
    args = ["-s"] + APT_OPTIONS + list(extra) + [verb] + list(names)
    rc, out, err = tools.run("apt-get", args, timeout=180)
    return Sim(rc, out, err, [tools.tool("apt-get") or "apt-get"] + args)


def baseline_orphans():
    """Automatic packages that nothing needs right now (before any uninstall)."""
    return simulate("remove", []).orphans


LOCK_FILES = ("/var/lib/dpkg/lock-frontend", "/var/lib/dpkg/lock", "/var/cache/apt/archives/lock",
              "/var/lib/apt/lists/lock")


def _held_locks():
    """{(device, inode): pid or None} of the locks the kernel lists in /proc/locks (readable by
    everyone; an OFD lock shows pid -1 = None). Read-only: no lock file is opened or taken."""
    held = {}
    try:
        with open(tools.sys_path("/proc/locks"), encoding="ascii", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return held
    for line in lines:
        parts = line.split()
        if "->" in parts:                # a waiter, not a holder
            continue
        try:
            i = next(k for k, w in enumerate(parts) if w.count(":") == 2 and k > 3)
            maj, mnr, ino = parts[i].split(":")
            pid = int(parts[i - 1])
            key = (os.makedev(int(maj, 16), int(mnr, 16)), int(ino))
        except (StopIteration, ValueError):
            continue
        held.setdefault(key, pid if pid > 0 else None)
    return held


def package_tool_running():
    """'apt-get (pid 1234)' when another program holds one of apt's or dpkg's locks, as apt
    itself decides; else None. A process that only reads (`apt-get -s`, a simulation of this
    app) holds no lock and is no reason to refuse. This app and its own children are ignored."""
    held = _held_locks()
    if not held:
        return None
    procs = protect.processes()
    me = protect.self_pid()
    for path in LOCK_FILES:
        try:
            st = os.stat(tools.sys_path(path))
        except OSError:
            continue
        if (st.st_dev, st.st_ino) not in held:
            continue
        pid = held[(st.st_dev, st.st_ino)]
        if pid is not None and (pid == me or getattr(procs.get(pid), "ppid", None) == me):
            continue
        p = procs.get(pid) if pid is not None else None
        if p is not None:
            return "%s (pid %d)" % (p.comm, p.pid)
        return "%s (pid %d)" % (os.path.basename(path), pid) if pid else "a program holding %s" % path
    return None


def patched_packages():
    """package -> [what the local patch does], from `check-patches -v` (read-only)."""
    rc, out, err = tools.run("check-patches", ["-v"], timeout=60)
    found, what = {}, ""
    for line in out.splitlines():
        m = re.match(r"^[A-Z][A-Z ]*?\s{2,}(\S+)\s+(.*)$", line)
        if m and not line.startswith(" "):
            what = m.group(2).strip()
        for pkg in re.findall(r"\[(?:conffile of )?([a-z0-9][a-z0-9+.\-]*)(?: [^\]]*)?\]", line):
            if what and what not in found.setdefault(pkg, []):
                found[pkg].append(what)
    return found


class Plan:
    def __init__(self, program):
        self.program = program
        self.kind = program.kind
        self.title = program.name
        self.refused = []            # [(headline, [detail lines])]; empty = may go ahead
        self.main = []               # the program's own packages
        self.also = []               # [(name, version, bytes)] other packages removed with it
        self.freed = None            # bytes
        self.orphans = []            # automatic packages nothing needs afterwards (only listed)
        self.notes = []
        self.trash = []              # [(path, what)]
        self.kept = []               # [(path, why)]
        self.handoff = None          # argv of the program's own uninstaller / Steam
        self.can_purge = False
        self.purge_text = "Also delete its settings"
        self.sim = None

    @property
    def ok(self):
        return not self.refused

    def names(self):
        return self.main + [a[0] for a in self.also]


def plan(program, inv, prot, limit, patches=None, base_orphans=None):
    """What uninstalling `program` would do. Simulation only; nothing is changed."""
    pl = Plan(program)
    prot.mark([program])
    if program.protected:
        pl.refused.append(("%s is protected." % program.name, list(program.protected)))
    if program.kind == "deb":
        _plan_deb(pl, program.packages, inv, prot, limit, patches or {}, base_orphans)
    elif program.kind == "shell":
        pass
    elif program.kind in ("folder", "appimage"):
        _plan_files(pl, program)
    elif program.kind == "snap":
        name = program.key[5:]
        if not SNAP_NAME.fullmatch(name):
            pl.refused.append(("Not a snap name: %r" % name, []))
        pl.main = [name]
        pl.freed = program.size
        pl.can_purge = True
        pl.purge_text = "Also delete its data (no snapshot is kept)"
        pl.notes.append("snap has no simulation: it removes this snap only, and refuses by itself "
                        "when another snap needs it.")
    elif program.kind == "flatpak":
        ref = program.extra.get("ref", "")
        if not FLATPAK_REF.fullmatch(ref) or program.extra.get("installation") not in ("user", "system"):
            pl.refused.append(("Not a flatpak reference: %r" % ref, []))
        pl.main = [ref]
        pl.freed = program.size
        pl.can_purge = True
        pl.purge_text = "Also delete its data (~/.var/app)"
        pl.notes.append("flatpak has no simulation: it removes this application only; runtimes stay.")
    elif program.kind == "steam":
        appid = program.extra.get("appid", "")
        if not STEAM_ID.fullmatch(appid) or not tools.have("steam"):
            pl.refused.append(("Steam is not installed or the game has no id.", []))
        pl.handoff = [tools.tool("steam") or "steam", "steam://uninstall/" + appid]
        pl.freed = program.size
        pl.notes.append("Games are removed by Steam itself: Steam opens and asks once more. "
                        "Nothing is deleted from here.")
    return pl


def _plan_deb(pl, names, inv, prot, limit, patches, base_orphans):
    pl.main = list(names)
    pl.can_purge = True
    try:
        sim = pl.sim = simulate("remove", names)
    except (Refused, tools.ToolMissing) as e:
        pl.refused.append(("The package tool cannot be asked.", [str(e)]))
        return
    if sim.install:
        pl.refused.append(("Removing it would install or change other packages.",
                           [("%s %s" % (n, v)).strip() for n, v in sim.install] +
                           ["Another installed program needs it, and the package tool would put a "
                            "replacement in. An uninstall never installs or upgrades anything."]))
        return
    if sim.rc != 0 or sim.errors:
        pl.refused.append(("The package tool cannot work out this removal.",
                           sim.errors or ["apt-get ended with code %d" % sim.rc]))
        return
    gone = [(norm(n, inv.pkgs), v) for n, v in sim.gone]
    gone_names = [n for n, v in gone]
    missing = [n for n in names if n not in gone_names]
    if missing:
        pl.refused.append(("The simulation does not remove %s." % ", ".join(missing),
                           ["It may be gone already. Refresh the list (F5)."]))
        return
    held = sorted(set(sim.held) | {n for n in gone_names if n in inv.held or n.split(":", 1)[0] in inv.held})
    if held:
        pl.refused.append(("Held packages would be changed.",
                           ["%s is on hold (apt-mark hold)" % n for n in held] +
                           ["Held packages are never touched."]))
    guarded = [(n, prot.why(n)) for n in gone_names]
    guarded = [(n, w) for n, w in guarded if w]
    if guarded:
        pl.refused.append(("Removing it would also remove protected parts of this system:",
                           ["%s: %s" % (n, w) for n, w in guarded]))
    for n, v in gone:
        if n not in names:
            k = inv.pkgs.get(n)
            pl.also.append((n, v, k.size if k else 0))
    pl.also.sort()
    if len(pl.also) > limit:
        pl.refused.append(("Removing it would take %d other packages with it (the limit is %d)."
                           % (len(pl.also), limit),
                           ["One program rarely needs more than a few packages of its own; a larger "
                            "number means that other programs depend on it.",
                            "The limit is the setting max_also_removed (0 to 25)."]))
    pl.freed = sum((inv.pkgs[n].size if n in inv.pkgs else 0) for n in gone_names)
    if base_orphans is not None:
        base = set(base_orphans)
        pl.orphans = [n for n in sim.orphans if n not in base and n not in gone_names]
    for n in gone_names:
        for what in patches.get(n.split(":", 1)[0], []):
            note = "Local patches for this program exist (%s: %s)." % (n, what)
            if note not in pl.notes:
                pl.notes.append(note)


def _plan_files(pl, program):
    un = program.extra.get("uninstaller")
    top_ok = bool(program.files) and program.files[0][0] == program.path
    if un and not top_ok:
        pl.handoff = list(un)
        pl.notes.append("This program has its own uninstaller; it will be started. "
                        "Nothing is deleted from here.")
        pl.kept = list(program.kept)
        pl.freed = program.size
        return
    for path, what in program.files:
        try:
            check_trash(path, program)
        except Refused as e:
            pl.kept.append((path, str(e)))
            continue
        pl.trash.append((path, what))
    pl.kept += list(program.kept)
    pl.freed = program.size
    if not pl.trash or pl.trash[0][0] != program.path:
        if not pl.refused:
            pl.refused.append(("%s cannot be moved to the Trash." % program.path,
                               [w for p, w in pl.kept if p == program.path] or ["It is not yours to move."]))


# ------------------------------------------------------------------ the Trash fence
def check_trash(path, program):
    """Raise Refused unless `path` is one of the program's own files and safe to move."""
    if not os.path.isabs(path) or os.path.normpath(path) != path or ".." in path.split("/"):
        raise Refused("not a plain absolute path")
    if path not in [p for p, w in program.files]:
        raise Refused("not in this program's file list")
    if not os.path.lexists(path):
        raise Refused("it is not there any more")
    if tools.SANDBOX and not (path.startswith(HOME + "/") or path.startswith(tools.ROOT + "/")):
        raise Refused("outside the test sandbox")
    rel = path[len(HOME) + 1:] if path.startswith(HOME + "/") else None
    if path == HOME or path == "/" or (rel is not None and rel.count("/") == 0 and not os.path.islink(path)
                                       and rel in ("Desktop", "Documents", "Downloads", "Pictures",
                                                   "Music", "Videos", ".config", ".local", ".cache")):
        raise Refused("a folder of the home folder itself")
    if os.path.realpath(path) == tools.SHELL_DIR:
        raise Refused("the shell folder itself")
    if os.path.ismount(path):
        raise Refused("a mounted drive")
    st = os.lstat(path)
    if st.st_uid != os.getuid():
        raise Refused("owned by another user")
    if not os.access(os.path.dirname(path), os.W_OK | os.X_OK):
        raise Refused("its folder cannot be changed by you")


# ------------------------------------------------------------------ the real run: command lines
class Step:
    """One command of the visible job."""

    def __init__(self, title, argv, root=False, changes=True, expect=()):
        self.title = title
        self.argv = argv
        self.root = root            # runs through pkexec (root_prefix)
        self.changes = changes
        self.expect = tuple(expect)  # package names it may touch (for the progress count)


def root_prefix():
    """The start of every root step: pkexec without its text agent (no terminal here: polkit's
    agent of the session shows the password window; without one pkexec ends with 127)."""
    pk = tools.tool("pkexec")
    if pk is None:
        raise Refused("pkexec (polkit) is not installed")
    return [pk, "--disable-internal-agent"]


# pkexec's own exit codes (man pkexec): the program did not run at all
PKEXEC_DISMISSED = 126
PKEXEC_REFUSED = 127


def body_of(step):
    """The command line of a step without its root prefix."""
    return step.argv[len(root_prefix()):] if step.root else step.argv


def apt_verb(step):
    """remove / purge / install of an apt-get step (None for anything else)."""
    b = body_of(step)
    return b[4] if len(b) > 4 and b[:1] == [ENV_TOOL] else None


def root_failure(step, code):
    """The sentence for a root step that pkexec ended before the command ran, or None."""
    if not step.root:
        return None
    if code == PKEXEC_DISMISSED:
        return "The password window was closed, so nothing was changed."
    if code == PKEXEC_REFUSED:
        return ("The system did not allow it (wrong password, no permission, or no password window could be "
                "shown), so nothing was changed.")
    return None


def apt_argv(verb, names, extra=()):
    """The one way a real apt-get command line is built."""
    if verb not in ("remove", "purge", "install"):
        raise Refused("apt-get %s is not something this program runs" % verb)
    if not names:
        raise Refused("no package named")
    for n in names:
        base = n.split("=", 1)[0] if verb == "install" else n
        if not PKG_NAME.fullmatch(base) or n.startswith("-"):
            raise Refused("not a package name: %r" % n)
        if verb == "install" and ("=" not in n or not PKG_VERSION.fullmatch(n.split("=", 1)[1])):
            raise Refused("a repair names the exact installed version: %r" % n)
    apt = tools.tool("apt-get")
    if apt is None:
        raise Refused("apt-get is not installed")
    return (root_prefix() + [ENV_TOOL, "DEBIAN_FRONTEND=noninteractive", "LC_ALL=C.UTF-8", apt, verb, "--yes"]
            + APT_OPTIONS + list(extra) + list(names))


def steps(pl, purge=False):
    """The command lines of the real run for an accepted plan."""
    if not pl.ok:
        raise Refused("this plan was refused")
    out = []
    if pl.kind == "deb":
        names = sorted(pl.names())
        out.append(Step("Uninstalling %s" % pl.title, apt_argv("remove", names), root=True, expect=names))
        if purge:
            out.append(Step("Deleting the settings of %s" % pl.title, apt_argv("purge", sorted(pl.main)),
                            root=True, expect=sorted(pl.main)))
    elif pl.kind == "snap":
        snap = tools.tool("snap")
        if snap is None or not SNAP_NAME.fullmatch(pl.main[0]):
            raise Refused("snap is not installed")
        out.append(Step("Uninstalling %s" % pl.title,
                        root_prefix() + [snap, "remove"] + (["--purge"] if purge else []) + [pl.main[0]],
                        root=True, expect=pl.main))
    elif pl.kind == "flatpak":
        fp = tools.tool("flatpak")
        inst = pl.program.extra.get("installation")
        if fp is None or not FLATPAK_REF.fullmatch(pl.main[0]) or inst not in ("user", "system"):
            raise Refused("flatpak is not installed")
        argv = [fp, "uninstall", "--noninteractive", "-y", "--" + inst] + (["--delete-data"] if purge else []) + [pl.main[0]]
        out.append(Step("Uninstalling %s" % pl.title, (root_prefix() + argv) if inst == "system" else argv,
                        root=inst == "system", expect=pl.main))
    elif pl.kind in ("folder", "appimage") and pl.trash:
        gio = tools.tool("gio")
        if gio is None:
            raise Refused("gio (the Trash tool) is not installed")
        for path, what in pl.trash:
            check_trash(path, pl.program)
        out.append(Step("Moving %s to the Trash" % pl.title, [gio, "trash", "--"] + [p for p, w in pl.trash],
                        expect=[p for p, w in pl.trash]))
    else:
        raise Refused("nothing to run for this kind of program")
    for s in out:
        check_step(s, pl, purge)
    return out


def check_step(step, pl, purge=False):
    """The last look at a command line before it starts: it must be exactly what this module
    builds for this plan. Raises Refused."""
    a = step.argv
    if not a or any(not isinstance(x, str) or not x or "\0" in x or "\n" in x for x in a):
        raise Refused("malformed command line")
    pre = root_prefix() if step.root else []
    if step.root and a[:len(pre)] != pre:
        raise Refused("a root step must start with pkexec --disable-internal-agent")
    if not step.root and tools.tool("pkexec") and a[:1] == [tools.tool("pkexec")]:
        raise Refused("a step that is not a root step must not use pkexec")
    body = a[len(pre):]
    need_root = pl.kind in ("deb", "snap") or (pl.kind == "flatpak" and pl.program.extra.get("installation") == "system")
    if need_root != bool(step.root):
        raise Refused("this step must %srun through pkexec" % ("" if need_root else "not "))
    if pl.kind == "deb":
        head = [ENV_TOOL, "DEBIAN_FRONTEND=noninteractive", "LC_ALL=C.UTF-8", tools.tool("apt-get")]
        if body[:4] != head or len(body) < 6 or body[5] != "--yes":
            raise Refused("not the fixed apt-get command line")
        verb = body[4]
        rest = body[6:]
        extra = ["--reinstall", "--no-download"] if verb == "install" else []
        if rest[:len(APT_OPTIONS) + len(extra)] != APT_OPTIONS + extra:
            raise Refused("the options are not the fixed ones")
        names = rest[len(APT_OPTIONS) + len(extra):]
        allowed = {"remove": sorted(pl.names()), "purge": sorted(pl.main),
                   "install": getattr(pl, "repair_names", None)}.get(verb)
        if verb == "purge":
            if not names or sorted(set(names)) != names or not (set(names) <= set(pl.main)):
                raise Refused("the packages are not from the program's own package list")
        elif allowed is None or names != allowed or not names:
            raise Refused("the packages are not exactly the ones the simulation listed")
        for n in names:
            if not PKG_NAME.fullmatch(n.split("=", 1)[0]) or any(c in n for c in "*?[]{}$`'\" \t;|&<>()\\"):
                raise Refused("not a package name: %r" % n)
        if verb == "purge" and not purge:
            raise Refused("settings are only deleted when asked")
    elif pl.kind == "snap":
        if body != [tools.tool("snap"), "remove"] + (["--purge"] if purge else []) + pl.main:
            raise Refused("not the fixed snap command line")
    elif pl.kind == "flatpak":
        if body[:2] != [tools.tool("flatpak"), "uninstall"] or body[-1] != pl.main[0] or \
                any(x.startswith("--unused") or x == "--all" for x in body):
            raise Refused("not the fixed flatpak command line")
    elif pl.kind in ("folder", "appimage"):
        if body[:3] != [tools.tool("gio"), "trash", "--"] or body[3:] != [p for p, w in pl.trash]:
            raise Refused("not the fixed Trash command line")
        for p in body[3:]:
            check_trash(p, pl.program)
    else:
        raise Refused("nothing may run for this kind of program")
    for x in a:
        low = x.lower()
        if low in FORBIDDEN_WORDS or low.startswith(("--force", "--allow-", "--auto-remove", "--autoremove")) \
                or low.endswith("=true") and "automaticremove" in low:
            raise Refused("forbidden word in the command line: %s" % x)


def _remaining_for_purge(names):
    """Subset of NAMES that dpkg still holds (e.g. 'rc' conffiles left) after removal."""
    try:
        rc, out, _err = tools.run("dpkg-query", ["-W", "-f=${binary:Package}\\t${db:Status-Abbrev}\\n"])
    except (Refused, tools.ToolMissing):
        return None
    if rc != 0:
        return None
    states = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        pkg, st = parts[0], parts[1].strip()
        states[pkg] = st
        states.setdefault(pkg.split(":", 1)[0], st)
    left = []
    for n in names:
        st = states.get(n)
        if st is None and ":" not in n:
            st = states.get(n.split(":", 1)[0])
        if st and st[1:2] not in ("n", ""):
            left.append(n)
    return left


def purge_check(pl):
    """Between the removal and the deletion of the settings: the purge may only touch the
    program's own (now removed) packages. -> (ok, message)"""
    remaining = _remaining_for_purge(sorted(pl.main))
    if remaining == []:
        return True, "no configuration files left to delete"
    targets = remaining if remaining is not None else sorted(pl.main)
    try:
        sim = simulate("purge", targets)
    except (Refused, tools.ToolMissing) as e:
        return False, str(e)
    if sim.rc != 0 or sim.errors:
        return False, "; ".join(sim.errors) or "the simulation failed"
    touched = sorted(n.split(":", 1)[0] for n, v in sim.gone)
    allowed = {n.split(":", 1)[0] for n in pl.main}
    if sim.install or not (set(touched) <= allowed):
        return False, "deleting the settings would touch other packages (%s); skipped" % ", ".join(touched)
    if not touched:
        return True, "no configuration files left to delete"
    return True, ""


def purge_step(pl):
    """Rebuild the purge step for only the packages that still have configuration files left."""
    remaining = _remaining_for_purge(sorted(pl.main))
    targets = remaining if remaining is not None else sorted(pl.main)
    if not targets:
        return None
    s = Step("Deleting the settings of %s" % pl.title, apt_argv("purge", targets), root=True, expect=targets)
    check_step(s, pl, purge=True)
    return s


# ------------------------------------------------------------------ Repair (debs only)
def cached_deb(k):
    """The installed version's package file in apt's local cache, or None."""
    name = k.name.split(":", 1)[0]
    f = "%s_%s_%s.deb" % (name, k.version.replace(":", "%3a"), k.arch)
    p = tools.sys_path("/var/cache/apt/archives/" + f)
    return p if os.path.isfile(p) else None


def repair_plan(program, inv, prot, patches=None):
    """Repair = reinstall the SAME version from the local cache; no download, ever."""
    pl = Plan(program)
    pl.repair_names = []
    prot.mark([program])
    if program.kind != "deb" or len(program.packages) != 1:
        pl.refused.append(("Repair is only for a single package.", []))
        return pl
    if program.protected:
        pl.refused.append(("%s is protected." % program.name, list(program.protected)))
        return pl
    k = inv.pkgs.get(program.packages[0])
    if k is None or cached_deb(k) is None:
        pl.refused.append(("The package file of this version is not in the local cache.",
                           ["Repair never downloads. Nothing was done."]))
        return pl
    target = "%s=%s" % (k.name, k.version)
    try:
        sim = pl.sim = _sim_repair(target)
    except (Refused, tools.ToolMissing) as e:
        pl.refused.append(("The package tool cannot be asked.", [str(e)]))
        return pl
    names = [norm(n, inv.pkgs) for n, v in sim.install]
    if sim.rc != 0 or sim.errors or sim.gone or names != [k.name]:
        pl.refused.append(("Repairing it would change more than this one package.",
                           sim.errors or ["%s" % ", ".join(n for n, v in sim.install + sim.gone)]))
        return pl
    pl.main = [k.name]
    pl.repair_names = [target]
    for what in (patches or {}).get(k.name.split(":", 1)[0], []):
        pl.notes.append("Local patches for this program exist (%s): the repair puts the packaged files "
                        "back. Run check-patches afterwards." % what)
    return pl


def _sim_repair(target):
    base = target.split("=", 1)[0]
    if not PKG_NAME.fullmatch(base) or not PKG_VERSION.fullmatch(target.split("=", 1)[1]):
        raise Refused("not a package name: %r" % target)
    args = ["-s"] + APT_OPTIONS + ["--reinstall", "--no-download", "install", target]
    rc, out, err = tools.run("apt-get", args, timeout=180)
    return Sim(rc, out, err, [tools.tool("apt-get") or "apt-get"] + args)


def repair_steps(pl):
    if not pl.ok or not pl.repair_names:
        raise Refused("this repair was refused")
    s = Step("Repairing %s" % pl.title, apt_argv("install", pl.repair_names, extra=["--reinstall", "--no-download"]),
             root=True, expect=pl.main)
    check_step(s, pl)
    return [s]


# ------------------------------------------------------------------ the log
def log_dir():
    return paths.data_dir(wire.FILES, "log")


class JobLog:
    """One file per job, written as it happens (a crash still leaves what was done)."""

    def __init__(self, action, pl, purge=False):
        os.makedirs(log_dir(), exist_ok=True)
        now = datetime.datetime.now()
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", pl.title).strip("-")[:60] or "program"
        self.path = os.path.join(log_dir(), "%s-%s-%s.log" % (now.strftime("%Y%m%d-%H%M%S"), action, slug))
        n = 1
        while os.path.exists(self.path):
            n += 1
            self.path = self.path[:-4].rsplit("~", 1)[0] + "~%d.log" % n
        self.f = open(self.path, "w", encoding="utf-8")
        self.write("%s: %s  (%s)" % (action, pl.title, pl.program.key))
        self.write("when: %s" % now.isoformat(timespec="seconds"))
        self.write("delete settings: %s" % ("yes" if purge else "no"))
        if pl.main:
            self.write("packages of the program: %s" % " ".join(pl.main))
        if pl.also:
            self.write("also removed (%d): %s" % (len(pl.also), " ".join(a[0] for a in pl.also)))
        for path, what in pl.trash:
            self.write("to the Trash: %s (%s)" % (path, what))
        if pl.sim is not None:
            self.write("simulation: %s" % " ".join(pl.sim.command))
            self.write("--- simulation output ---")
            self.write(pl.sim.output.rstrip())
            self.write("--- end of simulation ---")

    def write(self, text):
        self.f.write(text + "\n")
        self.f.flush()

    def command(self, step):
        self.write("")
        self.write("command: %s" % " ".join(step.argv))
        self.write("--- output ---")

    def output(self, text):
        self.f.write(text)
        self.f.flush()

    def result(self, text):
        self.write("")
        self.write("result: %s" % text)

    def close(self):
        try:
            self.f.close()
        except OSError:
            pass


def lock_message(output):
    """The friendly line when the tool's output says another package tool holds the lock."""
    if any(w in output for w in LOCK_WORDS):
        return "Another package tool is running. Nothing was changed. Close it and try again."
    return None
