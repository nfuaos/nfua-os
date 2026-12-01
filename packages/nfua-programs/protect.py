"""The protected set: what Uninstall a program refuses to uninstall, and why.

Four sources, all read-only:
  1. protected.toml           the explicit list (package name patterns, folders): the shipped
                              file next to this code, merged with the user's own untracked
                              ~/.config/nfua/programs/protected.toml (same format, optional),
                              plus the shell folder itself
  2. dpkg                     Essential: yes, Priority: required / important
  3. the running session      the packages of the processes this desktop session runs through
                              (the chain above this program up to PID 1, the X server, the
                              services of the user's systemd and of xfce4-session), without
                              packages that are applications with a launcher of their own
  4. the running shell apps   every packaged file a process started from the shell folder has loaded
                              (/proc/<pid>/maps): the libraries the running shell apps use

A deb program is refused when the simulation of its removal lists ANY protected package.
"""

import fnmatch
import os
import re

import wire  # noqa: F401  (puts nfua_common on the path)
import inventory
import tools
from tools import HOME, SHELL_DIR, shell_label, sys_path, unroot
from nfua_common.brand import OS_NAME

LIST_FILE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "protected.toml")
X_SERVERS = ("Xorg", "X", "Xorg.bin")
SESSION_ROOTS = ("xfce4-session",)


def expand(path):
    return os.path.join(HOME, path[2:]) if path.startswith("~/") else path


def user_list_file():
    """The user's own additions (untracked, optional): $XDG_CONFIG_HOME/nfua/programs/protected.toml
    (copied from the old settings folder once by wire.migrate). Until the new settings folder
    exists (a run that has not migrated yet, e.g. a read-only pass), the old folder's file is
    read where it is, so the user's own entries never lose the shield during the move."""
    new = wire.config_dir("protected.toml")
    if os.path.isdir(os.path.dirname(new)):
        return new
    for old in wire.old_names():
        p = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), old, "protected.toml")
        if os.path.lexists(p):
            return p
    return new


def read_list(path=LIST_FILE, optional=False):
    """-> ([(pattern, why)], [(path pattern, why)], error or None)"""
    if optional and not os.path.lexists(path):
        return [], [], None
    try:
        import tomllib
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, ValueError) as e:
        return [], [], "%s: %s" % (path, e)
    names = [(n, g.get("why", "protected")) for g in data.get("packages", []) for n in g.get("names", [])]
    paths = [(expand(p), g.get("why", "protected")) for g in data.get("paths", []) for p in g.get("paths", [])]
    return names, paths, None


class Proc:
    __slots__ = ("pid", "ppid", "uid", "comm", "exe", "cmdline")


def processes():
    out = {}
    base = sys_path("/proc")
    try:
        names = os.listdir(base)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        d = os.path.join(base, n)
        p = Proc()
        p.pid = int(n)
        p.ppid, p.uid, p.comm, p.exe, p.cmdline = 0, -1, "", "", []
        try:
            with open(os.path.join(d, "status"), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("Name:"):
                        p.comm = line[5:].strip()
                    elif line.startswith("PPid:"):
                        p.ppid = int(line[5:].split()[0])
                    elif line.startswith("Uid:"):
                        p.uid = int(line[4:].split()[0])
        except (OSError, ValueError, IndexError):
            continue
        try:
            p.exe = unroot(os.readlink(os.path.join(d, "exe"))).replace(" (deleted)", "")
        except OSError:
            pass
        try:
            with open(os.path.join(d, "cmdline"), "rb") as f:
                p.cmdline = [x.decode("utf-8", "replace") for x in f.read().split(b"\0") if x]
        except OSError:
            pass
        out[p.pid] = p
    return out


def self_pid():
    try:
        return int(os.path.basename(os.readlink(sys_path("/proc/self"))))
    except (OSError, ValueError):
        return os.getpid()


def mapped_files(pid):
    """Packaged files a process has loaded (its program and libraries under /usr)."""
    out = set()
    try:
        with open(sys_path("/proc/%d/maps" % pid), encoding="utf-8", errors="replace") as f:
            for line in f:
                i = line.find("/")
                if i < 0:
                    continue
                path = line[i:].strip().replace(" (deleted)", "")
                if path.startswith(("/usr/", "/lib/", "/bin/")) and (".so" in path or "/bin/" in path):
                    out.add(path)
    except OSError:
        pass
    return out


class Protection:
    def __init__(self, inv, list_file=LIST_FILE, user_file=None):
        self.inv = inv
        self.list_file, self.user_file = list_file, user_file or user_list_file()
        self.patterns, self.paths, self.error = read_list(list_file)
        u_names, u_paths, u_error = read_list(self.user_file, optional=True)
        self.user_counts = (len(u_names), len(u_paths))
        self.patterns += u_names
        self.paths += u_paths
        self.error = "; ".join(e for e in (self.error, u_error) if e) or None
        why = "the user's own projects (the %s apps live here, %s)" % (OS_NAME, shell_label())
        self.paths += [(SHELL_DIR, why), (SHELL_DIR + "/*", why)]
        self.static = {}            # package -> why (list file, dpkg fields)
        self.session = {}           # package -> why (running processes)
        self.sources = {"list": 0, "essential": 0, "session": 0, "shell": 0}
        self._static()

    def _static(self):
        compiled = [(re.compile(fnmatch.translate(p)), why) for p, why in self.patterns]
        for name, k in self.inv.pkgs.items():
            bare = name.split(":", 1)[0]
            for rx, why in compiled:
                if rx.match(bare):
                    self.static[name] = why
                    self.sources["list"] += 1
                    break
            else:
                if k.essential:
                    self.static[name] = "an essential package of the system (Essential: yes)"
                    self.sources["essential"] += 1
                elif k.priority in ("required", "important"):
                    self.static[name] = "a base package of the system (Priority: %s)" % k.priority
                    self.sources["essential"] += 1

    def read_session(self):
        """Fill the part that comes from the running processes (a few dpkg-query calls)."""
        procs = processes()
        me = procs.get(self_pid())
        want = {}                    # system path -> why

        def add(path, why):
            if path and path.startswith("/") and path not in want:
                want[path] = why
        # 1. the chain this program was started through
        p, hops = me, 0
        while p is not None and hops < 40:
            p = procs.get(p.ppid)
            hops += 1
            if p is not None:
                add(p.exe, "this desktop session runs through it (%s)" % p.comm)
        # 2. the X server, the session manager's and the user manager's own services
        roots = {p.pid for p in procs.values() if p.uid == os.getuid() and
                 (p.comm in SESSION_ROOTS or (p.comm == "systemd" and "--user" in p.cmdline))}
        for p in procs.values():
            if p.comm in X_SERVERS:
                add(p.exe, "the X server of this session (%s)" % p.comm)
            elif p.pid in roots or p.ppid in roots:
                add(p.exe, "part of the running desktop session (%s)" % p.comm)
        # 3. what the running shell apps have loaded
        shell_prefix = SHELL_DIR + "/"
        shell_files = {}
        for p in procs.values():
            if p.uid != os.getuid():
                continue
            proj = next((os.path.realpath(a)[len(shell_prefix):].split("/", 1)[0] for a in p.cmdline[:3]
                         if a.startswith("/") and os.path.realpath(a).startswith(shell_prefix)), None)
            if not proj:
                continue
            for f in mapped_files(p.pid) | ({p.exe} if p.exe else set()):
                shell_files.setdefault(f, proj)
        owners = inventory.owners_of(list(want) + list(shell_files))
        apps = {p.packages[0] for p in self.inv.programs
                if p.kind == "deb" and not p.system and any(l for l in p.launchers)}
        self.session = {}
        for path, why in want.items():
            for pkg in owners.get(path, []):
                if pkg in self.inv.pkgs and pkg not in apps and pkg not in self.static and pkg not in self.session:
                    self.session[pkg] = why
                    self.sources["session"] += 1
        for path, proj in shell_files.items():
            for pkg in owners.get(path, []):
                if pkg in self.inv.pkgs and pkg not in apps and pkg not in self.static and pkg not in self.session:
                    self.session[pkg] = "the running %s shell uses it (%s has it loaded)" % (OS_NAME, proj)
                    self.sources["shell"] += 1

    def why(self, pkg):
        """Reason a package is protected, or None."""
        for name in (pkg, pkg.split(":", 1)[0]):
            if name in self.static:
                return self.static[name]
            if name in self.session:
                return self.session[name]
        k = self.inv.pkgs.get(pkg)
        if k is None:                          # 'name:amd64' in a simulation for a 'name' in dpkg
            for name in self.static:
                if name.split(":", 1)[0] == pkg.split(":", 1)[0]:
                    return self.static[name]
        return None

    def why_path(self, path):
        rp = os.path.realpath(path)
        for pat, why in self.paths:
            if fnmatch.fnmatchcase(rp, pat) or fnmatch.fnmatchcase(path, pat):
                return why
        return None

    def mark(self, programs=None):
        """Set Program.protected from what is known without a simulation."""
        for p in (self.inv.programs if programs is None else programs):
            reasons = list(p.protected)
            own = []
            if p.kind == "shell":
                own.append("it is part of the %s shell of this desktop (%s)" % (OS_NAME, shell_label()))
            elif p.kind == "deb":
                for name in p.packages:
                    w = self.why(name)
                    if w:
                        own.append(w if name == p.packages[0] and len(p.packages) == 1 else "%s: %s" % (name, w))
                for name in p.packages:
                    if name in self.inv.held or name.split(":", 1)[0] in self.inv.held:
                        own.append("%s is on hold (apt-mark hold): held packages are never touched" % name)
            elif p.kind in ("folder", "appimage"):
                w = self.why_path(p.path)
                if w:
                    own.append(w)
            elif p.kind == "snap" and p.system:
                own.append("a base of the snap system; other snaps need it")
            for r in own:
                if r not in reasons:
                    reasons.append(r)
            p.protected = reasons
            if p.tool and reasons:               # never removable and no launcher: a system component
                p.tool, p.system = False, True

    def summary(self):
        return {"list_file": self.list_file, "user_file": self.user_file,
                "user_patterns": self.user_counts[0], "user_paths": self.user_counts[1],
                "patterns": len(self.patterns), "paths": len(self.paths),
                "packages": len(self.static) + len(self.session), "from": dict(self.sources),
                "error": self.error}
