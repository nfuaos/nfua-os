"""What is installed on this machine, as the rows of Uninstall a program. Read-only.

One row per APPLICATION: a deb package with a launcher shown in menus or installed on purpose,
a snap, a flatpak, an AppImage, a hand-installed program folder, a Steam game, and the user's
own shell apps from the shell folder (the folder this app sits in). Every other deb package (libraries, base system) and the
runtimes of snap / flatpak / Steam are "system components": rows with `system = True`,
shown only with the "Show system components" switch.

scan() is quick (one dpkg-query, apt-mark, the launcher files). The slow parts (publishers
from the apt cache, folder sizes, git data of the shell apps) are separate calls for a worker.
"""

import configparser
import glob
import os
import re
import shlex
import stat

import wire  # noqa: F401  (puts nfua_common on the path)
import aptlog
import tools
from tools import HOME, SHELL_DIR, shell_label, sys_path, unroot
from nfua_common import apps
from nfua_common.brand import OS_NAME

KINDS = ("deb", "snap", "flatpak", "appimage", "folder", "shell", "steam")
KIND_TEXT = {"deb": "Package", "snap": "Snap", "flatpak": "Flatpak", "appimage": "AppImage",
             "folder": "Program folder", "shell": "Part of " + OS_NAME, "steam": "Steam game"}

# The three tiers of the list:
#   application  what the default view shows: a package with a launcher in the menus, an AppImage,
#                a hand-installed folder, a game, a snap / flatpak application, a shell app
#   tool         a package the user installed by name that has no launcher (command-line and
#                build tools): `Program.tool`, shown with "Show tools you installed"
#   system       everything else, and every protected package without a launcher (the login
#                screen, the keyring: nothing the user could ever remove here): `Program.system`

# deb packages without a launcher become a row only when installed on purpose AND outside these
LIB_SECTIONS = {"libs", "libdevel", "oldlibs", "localization", "fonts", "kernel", "metapackages",
                "introspection", "doc", "debug", "python", "perl", "translations", "javascript",
                "golang", "rust", "ruby", "haskell", "ocaml", "lisp"}
LIB_NAMES = re.compile(r"^(lib|gir1\.2-|python3-|fonts-|language-pack-|hyphen-|qml6?-module-|"
                       r"printer-driver-|linux-|grub-)|(-dev|-doc|-dbg|-data|-common|-l10n)$")
# Core non-removable desktop shell packages: hidden from the default user Uninstall list
# (treated as system components and protected in protected.toml so the shell cannot be broken).
CORE_SHELL_PACKAGES = frozenset({
    "nfua-accounts", "nfua-actioncenter", "nfua-alttab", "nfua-backgrounds", "nfua-boot-splash",
    "nfua-cad", "nfua-clipboard", "nfua-cursors", "nfua-desktop",
    "nfua-edge-grab", "nfua-explorer", "nfua-filedialog", "nfua-frames",
    "nfua-greeter", "nfua-hwsetup", "nfua-install", "nfua-keys",
    "nfua-lockscreen", "nfua-network", "nfua-os-desktop", "nfua-osd",
    "nfua-polkit-agent", "nfua-power", "nfua-programs", "nfua-release", "nfua-run",
    "nfua-scroll", "nfua-search", "nfua-security", "nfua-session",
    "nfua-settings", "nfua-shell", "nfua-startmenu", "nfua-taskbar",
    "nfua-taskmgr", "nfua-theme", "nfua-tray", "nfua-window-memory",
    "python3-nfua-common",
})
SHELL_DIR_PACKAGE_ALIASES = {
    "nfua-common": "python3-nfua-common",
    "nfua-frames": "nfua-theme",
}
INTERPRETERS = {"python3", "python", "bash", "sh", "dash", "env", "perl", "wine", "exec", "nohup",
                "setsid", "systemd-run", "gtk-launch", "xdg-open"}
STEAM_TOOLS = re.compile(r"^(Proton\b|Steam Linux Runtime|Steamworks Common|Steam Controller Configs)")


class Pkg:
    """One installed deb package, as dpkg says."""
    __slots__ = ("name", "version", "size", "priority", "essential", "section", "maintainer",
                 "homepage", "summary", "source", "arch", "hold")

    def __init__(self, name, version, size_kb, priority, essential, section, maintainer, homepage,
                 summary, source="", arch=""):
        self.name = name
        self.version = version
        self.size = (int(size_kb) if str(size_kb).isdigit() else 0) * 1024
        self.priority = priority
        self.essential = essential == "yes"
        self.section = section.rsplit("/", 1)[-1]
        self.maintainer = maintainer
        self.homepage = homepage
        self.summary = summary
        self.source = source
        self.arch = arch


class Launcher:
    __slots__ = ("id", "path", "name", "icon", "exec", "visible", "user", "comment", "version", "app")

    def __init__(self, path, user):
        self.path = path
        self.id = os.path.basename(path)
        self.user = user
        self.name = self.icon = self.exec = self.comment = self.version = ""
        self.visible = False
        self.app = False               # visible and an application (not a settings page of the desktop)


class Program:
    def __init__(self, key, kind, name, **kw):
        self.key = key
        self.kind = kind
        self.name = name
        self.publisher = ""
        self.version = ""
        self.installed = None          # seconds since the epoch, or None
        self.size = None               # bytes, or None (not known / not counted yet)
        self.icon = ""                 # icon name or file
        self.system = False            # a system component (library, base package, runtime)
        self.tool = False              # a package installed on purpose that has no launcher in the menus
        self.packages = []             # deb: the package names of this row
        self.homepage = ""
        self.summary = ""
        self.launchers = []            # .desktop files that start it
        self.path = ""                 # folder / AppImage / project folder
        self.files = []                # hand-installed: what goes to the Trash [(path, what)]
        self.kept = []                 # hand-installed: what stays and why [(path, why)]
        self.protected = []            # reasons; empty = may be uninstalled
        self.notes = []                # shown in the confirmation (local patches ...)
        self.extra = {}
        self.also = None               # other packages the simulation removes (None = not simulated)
        self.sim_refused = []          # why the background simulation would refuse it (shield)
        self.cpu_gap = None            # cpucheck: what it needs that this processor lacks (badge), or None
        self.__dict__.update(kw)

    def as_dict(self):
        return {k: getattr(self, k) for k in ("key", "kind", "name", "publisher", "version", "installed",
                                              "size", "system", "packages", "path", "protected")}

    def __repr__(self):
        return "<Program %s %r>" % (self.key, self.name)


# ------------------------------------------------------------------ deb data
DPKG_FORMAT = "\\t".join("${%s}" % f for f in (
    "binary:Package", "Version", "Installed-Size", "Priority", "Essential", "Section",
    "db:Status-Abbrev", "Maintainer", "Homepage", "binary:Summary", "source:Package", "Architecture")) + "\\n"


def dpkg_packages():
    """name -> Pkg for every installed package ('ii' and half states; not 'rc')."""
    rc, out, err = tools.run("dpkg-query", ["-W", "-f=" + DPKG_FORMAT])
    pkgs = {}
    for line in out.splitlines():
        f = line.split("\t")
        if len(f) < 10:
            continue
        if f[6][1:2] in ("n", "c", ""):          # not installed / only configuration files left
            continue
        k = pkgs[f[0]] = Pkg(f[0], f[1], f[2], f[3], f[4], f[5], f[7], f[8], f[9], f[10] if len(f) > 10 else "",
                         f[11] if len(f) > 11 else "")
        k.hold = f[6][:1] == "h"                  # dpkg selection "hold" (what apt-mark hold sets)
    return pkgs


def auto_installed():
    """Bare names of the packages apt marks as automatically installed
    (/var/lib/apt/extended_states; what `apt-mark showauto` prints, without starting apt)."""
    out, name = set(), None
    try:
        with open(sys_path("/var/lib/apt/extended_states"), encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("Package:"):
                    name = line[8:].strip()
                elif line.startswith("Auto-Installed:") and name and line[15:].strip() == "1":
                    out.add(name)
    except OSError:
        pass
    return out


def owners_of(paths):
    """path -> [package names] for the files dpkg knows (one or a few dpkg-query -S calls)."""
    out = {}
    paths = sorted(set(paths))
    for i in range(0, len(paths), 150):
        rc, text, err = tools.run("dpkg-query", ["-S"] + paths[i:i + 150])
        for line in text.splitlines():
            if line.startswith("diversion ") or ": " not in line:
                continue
            names, path = line.split(": ", 1)
            out.setdefault(path, [])
            for n in names.split(","):
                n = n.strip()
                if n and n not in out[path]:
                    out[path].append(n)
    return out


def list_file_time(name):
    """When dpkg last unpacked the package: the time of its file list."""
    base = sys_path("/var/lib/dpkg/info/")
    for cand in (name, name.split(":", 1)[0]):
        try:
            return os.stat(base + cand + ".list").st_mtime
        except OSError:
            pass
    arch = glob.glob(base + glob.escape(name.split(":", 1)[0]) + ":*.list")
    try:
        return os.stat(arch[0]).st_mtime if arch else None
    except OSError:
        return None


def maintainer_name(text):
    name = re.sub(r"\s*<[^>]*>", "", text or "").strip()
    if re.search(r"ubuntu|kubuntu|xubuntu", name, re.I):
        return "Ubuntu"
    return name


def publishers(names):
    """Package name -> publisher from the apt cache: the Origin of the repository the installed
    version comes from ('Google LLC', 'Ubuntu'). Packages known only to dpkg are left out."""
    rc, out, err = tools.run("apt-cache", ["policy"])
    origin = {}
    site = None
    for line in out.splitlines():
        m = re.match(r"\s*-?\d+\s+(\S+)\s+(\S+)\s+\S+\s+Packages", line)
        if m:
            site = (m.group(1), m.group(2))
            continue
        m = re.match(r"\s+release\s+(.*)", line)
        if m and site:
            fields = dict(x.split("=", 1) for x in m.group(1).split(",") if "=" in x)
            origin[site] = fields.get("o", "")
            site = None
    found = {}
    names = sorted(set(names))
    for i in range(0, len(names), 400):
        rc, out, err = tools.run("apt-cache", ["policy"] + names[i:i + 400])
        cur, in_installed = None, False
        for line in out.splitlines():
            if line and not line.startswith(" "):
                cur, in_installed = line.rstrip(":"), False
            elif line.startswith(" ***"):
                in_installed = True
            elif re.match(r"     \S", line):
                in_installed = False                 # another version of the table
            elif in_installed and cur and cur not in found:
                m = re.match(r"\s+-?\d+\s+(\S+)\s+(\S+)\s+\S+\s+Packages", line)
                if m:
                    o = origin.get((m.group(1), m.group(2)), "")
                    if o:
                        found[cur] = o
    return found


def origin_text(o):
    if o.startswith("LP-PPA-"):
        return "PPA " + o[7:]
    return o


# ------------------------------------------------------------------ launchers
def app_dirs():
    """[(folder, is_user)] in the order of precedence (the user's folder first)."""
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    return [(os.path.join(data_home, "applications"), True),
            (os.path.join(data_home, "flatpak/exports/share/applications"), True),
            (sys_path("/usr/local/share/applications"), False),
            (sys_path("/usr/share/applications"), False),
            (sys_path("/var/lib/snapd/desktop/applications"), False),
            (sys_path("/var/lib/flatpak/exports/share/applications"), False)]


def read_launcher(path, user):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            cp.read_string(f.read())
        d = cp["Desktop Entry"]
    except (OSError, configparser.Error, KeyError):
        return None
    l = Launcher(path, user)
    l.name = d.get("Name", "").strip()
    l.icon = d.get("Icon", "").strip()
    l.exec = d.get("Exec", "").strip()
    l.comment = d.get("Comment", "").strip()
    l.version = d.get("X-AppImage-Version", "").strip()

    def words(key):
        return {w for w in d.get(key, "").split(";") if w}
    only, never = words("OnlyShowIn"), words("NotShowIn")
    l.visible = (d.get("Type", "Application") == "Application" and bool(l.name) and bool(l.exec)
                 and d.get("NoDisplay", "false").lower() != "true"
                 and d.get("Hidden", "false").lower() != "true"
                 and (not only or "XFCE" in only) and "XFCE" not in never)
    cats = words("Categories")
    l.app = l.visible and not only and "X-XFCE-SettingsDialog" not in cats
    return l


def launchers():
    """Every launcher, the first folder winning for a file name (as the menus do).
    -> (list, {id: [Launcher in every folder]})"""
    seen, out, every = set(), [], {}
    for folder, user in app_dirs():
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop"):
                continue
            l = read_launcher(os.path.join(folder, n), user)
            if l is None:
                continue
            every.setdefault(n, []).append(l)
            if n not in seen:
                seen.add(n)
                out.append(l)
    return out, every


def exec_words(line):
    try:
        w = shlex.split(line)
    except ValueError:
        w = line.split()
    w = [x for x in w if not re.fullmatch(r"%[a-zA-Z]", x)]
    while w and (os.path.basename(w[0]) == "env" or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w[0])):
        w = w[1:]
    return w


def which(name):
    if "/" in name:
        return os.path.expanduser(name) if os.path.exists(os.path.expanduser(name)) else None
    for d in (os.path.join(HOME, ".local/bin"), sys_path("/usr/local/bin"), sys_path("/usr/bin"),
              sys_path("/usr/games"), sys_path("/usr/sbin"), sys_path("/bin")):
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def is_appimage(path):
    if path.lower().endswith(".appimage"):
        return os.path.isfile(path)
    try:
        with open(path, "rb") as f:
            head = f.read(11)
        return head[:4] == b"\x7fELF" and head[8:10] == b"AI"
    except OSError:
        return False


def script_targets(path):
    """Absolute paths and exec targets named in a small launcher script. -> (paths, exec names)"""
    try:
        if os.path.getsize(path) > 65536:
            return [], []
        with open(path, "rb") as f:
            raw = f.read()
        if b"\0" in raw[:4096]:
            return [], []
        text = raw.decode("utf-8", "replace")
    except OSError:
        return [], []
    text = text.replace("$HOME", HOME).replace("${HOME}", HOME).replace("~/", HOME + "/")
    paths, execs = [], []
    for m in re.finditer(r"""(?<![\w$.=:/])(/[\w.@%+~-]+(?:/[^\s"'`;|&()<>$]+)+)""", text):
        p = m.group(1).rstrip(".,:")
        if p not in paths:
            paths.append(p)
    for line in text.splitlines():
        m = re.match(r"\s*exec\s+(.*)", line)
        if m:
            w = exec_words(m.group(1).replace('"', " ").replace("'", " "))
            w = [x for x in w if not x.startswith("-")]
            if w and "$" not in w[0]:
                execs.append(w[0])
    return paths, execs


class Places:
    """Where hand-installed programs live, and how a file is told apart."""

    def __init__(self):
        self.shell_dir = SHELL_DIR
        self.containers = [os.path.join(HOME, ".local/opt"), os.path.join(HOME, "Applications"),
                           os.path.join(HOME, "Games"), sys_path("/opt")]
        # folders that hold many unrelated things: a program is at most one level below them
        self.loose = [HOME] + [os.path.join(HOME, d) for d in ("Downloads", "Desktop", "Documents")]
        self.never = [os.path.join(HOME, d) for d in (".local/bin", ".local/share", ".config", ".cache",
                                                       ".steam", "Projects")]

    def shell_project(self, path):
        rp = os.path.realpath(path)
        if rp.startswith(self.shell_dir + "/"):
            return rp[len(self.shell_dir) + 1:].split("/", 1)[0]
        return None

    def program_folder(self, path):
        """The hand-installed program's own folder (or the AppImage file) a path belongs to."""
        rp = os.path.realpath(path)
        for n in self.never:
            if rp == n or rp.startswith(n + "/"):
                return None
        loose = sorted(self.loose, key=len, reverse=True)           # ~/Downloads before ~
        for c in self.containers + loose:
            if rp.startswith(c + "/"):
                first = rp[len(c) + 1:].split("/", 1)[0]
                top = os.path.join(c, first)
                if c in self.loose and (top in self.containers or top in self.loose or top in self.never
                                        or top == self.shell_dir or first.startswith(".")):
                    return None
                if os.path.isdir(top) or is_appimage(top):
                    return top
                return None
        return None


def resolve_launcher(l, places):
    """What a launcher that no package owns really starts.
    -> ("shell", project) | ("path", folder or AppImage) | ("exec", [system paths to ask dpkg]) | None"""
    w = exec_words(l.exec)
    while w and os.path.basename(w[0]) in INTERPRETERS:
        w = [x for x in w[1:] if not x.startswith("-")]
    if not w:
        return None
    first = which(w[0])
    cands = [first] if first else []
    cands += [os.path.expanduser(x) for x in w[1:] if x.startswith(("/", "~")) and os.path.exists(os.path.expanduser(x))]
    asked = []
    for depth in (0, 1):
        nxt = []
        for c in cands:
            proj = places.shell_project(c)
            if proj:
                return ("shell", proj)
            rc = os.path.realpath(c)
            if is_appimage(rc):
                return ("path", rc)
            folder = places.program_folder(rc)
            if folder:
                return ("path", folder)
            if rc.startswith(sys_path("/usr/")) or rc.startswith(sys_path("/opt/")) or rc.startswith(sys_path("/bin/")):
                asked.append(unroot(c))
                if unroot(rc) != unroot(c):
                    asked.append(unroot(rc))
            if depth == 0:
                paths, execs = script_targets(rc)
                nxt += [p for p in paths if os.path.exists(p)]
                for e in execs:
                    p = which(e)
                    if p and os.path.basename(p) not in INTERPRETERS:
                        asked.append(unroot(p))
        cands = nxt
    return ("exec", asked) if asked else None


# ------------------------------------------------------------------ the scan
class Inventory:
    def __init__(self):
        self.programs = []
        self.pkgs = {}
        self.manual = set()
        self.held = set()
        self.history = []
        self.errors = []
        self.by_key = {}

    def add(self, p):
        if p.key in self.by_key:
            return self.by_key[p.key]
        self.by_key[p.key] = p
        self.programs.append(p)
        return p

    def counts(self):
        out = {k: 0 for k in KINDS}
        system = tools_ = protected = 0
        for p in self.programs:
            if p.system:
                system += 1
            elif p.tool:
                tools_ += 1
            else:
                out[p.kind] += 1
                protected += bool(p.protected)
        return {"programs": sum(out.values()), "by_kind": out, "tools": tools_,
                "system_components": system, "protected": protected}

    def find(self, text):
        """A program by key, exact name, package name, then part of the name (not system first)."""
        t = text.strip().lower()
        ordered = sorted(self.programs, key=lambda p: (p.system, p.tool))
        for test in (lambda p: p.key.lower() == t, lambda p: p.name.lower() == t,
                     lambda p: t in [x.lower() for x in p.packages],
                     lambda p: os.path.basename(p.path).lower() == t if p.path else False,
                     lambda p: t in p.name.lower()):
            for p in ordered:
                if test(p):
                    return p
        return None


def scan():
    inv = Inventory()
    places = Places()
    inv.pkgs = pkgs = dpkg_packages()
    if not pkgs:
        inv.errors.append("dpkg-query gave no packages")
    auto = auto_installed()
    inv.manual = {n.split(":", 1)[0] for n in pkgs} - auto
    inv.held = {n for n, k in pkgs.items() if k.hold}
    inv.history = aptlog.parse()
    purpose = aptlog.on_purpose(inv.history)
    shown, every = launchers()

    # --- who owns each launcher
    system_paths = [unroot(l.path) for ls in every.values() for l in ls if not l.user]
    owner = owners_of(system_paths)
    resolved = {}
    ask = []
    for l in shown:
        if not any(unroot(x.path) in owner for x in every[l.id]):
            r = resolve_launcher(l, places)
            resolved[l.id] = r
            if r and r[0] == "exec":
                ask += r[1]
    owner.update(owners_of(ask))

    pkg_by_bare = {}
    for k in pkgs:
        pkg_by_bare.setdefault(k.split(":", 1)[0], k)

    by_pkg, by_proj, by_path = {}, {}, {}
    for l in shown:
        debs = []
        if "steam://" in l.exec:
            continue                             # a Steam game's shortcut: its row is the game
        for x in every[l.id]:
            debs += owner.get(unroot(x.path), [])
        r = resolved.get(l.id)
        if not debs and r and r[0] == "exec":
            for p in r[1]:
                debs += owner.get(p, [])
        debs = [d if d in pkgs else pkg_by_bare[d.split(":", 1)[0]]
                for d in debs if d in pkgs or d.split(":", 1)[0] in pkg_by_bare]
        if debs:
            by_pkg.setdefault(debs[0], []).append(l)
        elif r and r[0] == "shell":
            by_proj.setdefault(r[1], []).append(l)
        elif r and r[0] == "path":
            by_path.setdefault(r[1], []).append(l)

    # --- deb rows
    for name, k in pkgs.items():
        ls = by_pkg.get(name, [])
        vis = [l for l in ls if l.app]
        bare = name.split(":", 1)[0]
        chosen = (purpose is not None and bare in purpose and bare in inv.manual
                  and k.section not in LIB_SECTIONS and not LIB_NAMES.search(bare))
        p = Program("deb:" + name, "deb", bare, packages=[name], version=k.version, size=k.size,
                    homepage=k.homepage, summary=k.summary, launchers=[l.path for l in ls],
                    installed=list_file_time(name), publisher=maintainer_name(k.maintainer))
        p.extra["maintainer"] = k.maintainer
        core_shell = bare in CORE_SHELL_PACKAGES
        p.system = core_shell or not (vis or chosen) or k.essential or k.priority in ("required", "important")
        p.tool = not p.system and not vis
        best = pick_launcher(vis or ls, bare)
        if best is not None:
            p.icon = best.icon
            if best.app and (len(vis) == 1 or stem(best) == bare):
                p.name = best.name
        inv.add(p)

    # --- the user's shell apps (protected rows), deduplicated against installed .deb packages
    shell_projs = shell_projects(places)
    all_projs = sorted(set(shell_projs) | set(by_proj))
    shell_owned = owners_of([unroot(os.path.join(places.shell_dir, proj)) for proj in all_projs]) if all_projs else {}

    def _deb_for_proj(proj, ls):
        pdir = unroot(os.path.join(places.shell_dir, proj))
        for cand in shell_owned.get(pdir, []):
            resolved_pkg = cand if cand in pkgs else pkg_by_bare.get(cand.split(":", 1)[0])
            if resolved_pkg:
                return resolved_pkg
        for cand in (proj, SHELL_DIR_PACKAGE_ALIASES.get(proj, "")):
            if cand and cand in pkg_by_bare:
                return pkg_by_bare[cand]
        for l in ls:
            for x in every.get(l.id, ()):
                for cand in owner.get(unroot(x.path), []):
                    resolved_pkg = cand if cand in pkgs else pkg_by_bare.get(cand.split(":", 1)[0])
                    if resolved_pkg:
                        return resolved_pkg
        return None

    for proj, name in shell_projs.items():
        ls = by_proj.pop(proj, [])
        deb_pkg = _deb_for_proj(proj, ls)
        if deb_pkg is not None:
            prog = inv.by_key.get("deb:" + deb_pkg)
            if prog is not None:
                for l in ls:
                    if l.path not in prog.launchers:
                        prog.launchers.append(l.path)
            continue
        path = os.path.join(places.shell_dir, proj)
        p = Program("shell:" + proj, "shell", name or (pick_launcher(ls, proj).name if ls else proj),
                    path=path, publisher="the user", launchers=[l.path for l in ls])
        best = pick_launcher([l for l in ls if l.visible] or ls, proj)
        p.icon = best.icon if best else ""
        p.summary = "Part of %s (%s)" % (OS_NAME, shell_label(proj))
        inv.add(p)
    for proj, ls in by_proj.items():            # other things in the shell folder that have a launcher
        deb_pkg = _deb_for_proj(proj, ls)
        if deb_pkg is not None:
            prog = inv.by_key.get("deb:" + deb_pkg)
            if prog is not None:
                for l in ls:
                    if l.path not in prog.launchers:
                        prog.launchers.append(l.path)
            continue
        path = os.path.join(places.shell_dir, proj)
        best = pick_launcher([l for l in ls if l.visible] or ls, proj)
        p = Program("shell:" + proj, "shell", best.name, path=path, publisher="the user", icon=best.icon,
                    launchers=[l.path for l in ls], summary="The user's own project (%s)" % shell_label(proj))
        p.system = not any(l.visible for l in ls)
        inv.add(p)

    # --- hand-installed folders and AppImages
    found = dict(by_path)
    for c in places.containers:
        try:
            names = sorted(os.listdir(c))
        except OSError:
            continue
        for n in names:
            top = os.path.join(c, n)
            if n.startswith(".") or top in found:
                continue
            if os.path.isdir(top) or is_appimage(top):
                found[top] = []
    owned = owners_of([unroot(t) for t in found])
    for top, ls in sorted(found.items()):
        if unroot(top) in owned:
            continue                             # a package's folder (/opt/google): its deb row covers it
        inv.add(hand_installed(top, ls, shown, places))

    steam_games(inv, shown)
    snaps(inv, shown)
    flatpaks(inv, shown)
    return inv


def stem(l):
    s = l.id[:-8]
    return s.rsplit(".", 1)[-1].lower() if s.count(".") >= 2 else s.lower()


def pick_launcher(ls, bare):
    if not ls:
        return None
    b = bare.lower()
    for test in (lambda l: stem(l) == b, lambda l: (exec_words(l.exec) or [""])[0].rsplit("/", 1)[-1] == b,
                 lambda l: b.startswith(stem(l)) or stem(l).startswith(b)):
        for l in ls:
            if test(l):
                return l
    return ls[0]


def shell_projects(places):
    """project folder -> name, from the shell tools' own app list (apps.toml of the shell's
    folder, found through nfua_common.apps: its new folder, else its old one). An app's `dir`
    may name the new folder while the folder on disk still has its old name (during the move):
    the folder found on disk counts."""
    out = {}
    try:
        import tomllib
        shell = apps.folder("nfua-shell", apps_dir=places.shell_dir)
        if shell is None:
            return out
        with open(os.path.join(shell, "apps.toml"), "rb") as f:
            data = tomllib.load(f)
    except (OSError, ValueError, ImportError):
        return out
    for a in data.get("app", []):
        d = str(a.get("dir") or "")
        d = os.path.expanduser(d)
        if d.startswith(places.shell_dir + "/"):
            d = d[len(places.shell_dir) + 1:]
        if d and "/" not in d and not os.path.isdir(os.path.join(places.shell_dir, d)):
            found = apps.folder(d, apps_dir=places.shell_dir)
            d = os.path.basename(found) if found else d
        if d and "/" not in d and os.path.isdir(os.path.join(places.shell_dir, d)):
            name = str(a.get("name") or d)
            if d not in out or len(name) < len(out[d]):
                out[d] = name
    return out


def owned_by_user(path):
    try:
        st = os.lstat(path)
        parent = os.path.dirname(path)
        return st.st_uid == os.getuid() and os.access(parent, os.W_OK | os.X_OK)
    except OSError:
        return False


def icon_files(icon):
    """The files of a user-installed icon (so they can go with the program)."""
    if not icon:
        return []
    if icon.startswith("/"):
        return [icon] if os.path.isfile(icon) else []
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    out = []
    for pat in ("icons/hicolor/*/apps/%s.*", "pixmaps/%s.*", "icons/%s.*"):
        out += glob.glob(os.path.join(data_home, pat % glob.escape(icon)))
    return sorted(out)


def hand_installed(top, ls, shown, places):
    appimage = os.path.isfile(top)
    kind = "appimage" if appimage else "folder"
    vis = [l for l in ls if l.visible] or ls
    vis = [l for l in vis if not l.name.lower().startswith("uninstall")] or vis
    base = os.path.basename(top)
    name = vis[0].name if vis else (re.sub(r"\.appimage$", "", base, flags=re.I) if appimage else base)
    p = Program(kind + ":" + top, kind, name, path=top, launchers=[l.path for l in ls])
    p.icon = vis[0].icon if vis else ""
    p.summary = vis[0].comment if vis else ""
    try:
        st = os.stat(top)
        p.installed = st.st_mtime
        if appimage:
            p.size = st.st_size
    except OSError:
        pass
    for l in ls:
        if l.version:
            p.version = l.version
    if appimage and not p.version:
        m = re.search(r"[-_]v?(\d+(?:\.\d+)+)", base)
        p.version = m.group(1) if m else ""
    # what goes with it, and what cannot
    todo = [(top, "the program" if appimage else "the program folder")]
    for l in ls:
        if not l.user:
            continue                             # a launcher in a system folder: see below
        todo.append((l.path, "launcher"))
        w = exec_words(l.exec)
        first = which(w[0]) if w else None
        if first and os.path.dirname(first) == os.path.join(HOME, ".local/bin") and not os.path.islink(first):
            paths, _ = script_targets(first)
            inside = [x for x in paths if x == top or x.startswith(top + "/")]
            others = [x for x in paths if x.startswith(HOME + "/") and x not in inside
                      and os.path.exists(x) and places.program_folder(x)]
            if inside and not others:
                todo.append((first, "start script"))
        elif first and os.path.islink(first) and os.path.realpath(first).startswith(top):
            todo.append((first, "link"))
        for f in icon_files(l.icon):
            if not f.startswith(top + "/"):
                todo.append((f, "icon"))
    seen = set()
    for path, what in todo:
        if path in seen:
            continue
        seen.add(path)
        if owned_by_user(path):
            p.files.append((path, what))
        else:
            p.kept.append((path, "not yours to move (owned by another user or in a system folder)"))
    # launchers in system folders that point into the folder stay (root's files)
    for l in shown:
        if not l.user and l.path not in seen and top + "/" in l.exec + "/":
            p.kept.append((l.path, "a launcher in a system folder (owned by root)"))
            if l.name.lower().startswith("uninstall"):
                p.extra["uninstaller"] = exec_words(l.exec)
    if not appimage:
        for n in ("uninstall", "uninstall.sh", "Uninstall", "uninstaller"):
            u = os.path.join(top, n)
            if os.path.isfile(u) and os.access(u, os.X_OK) and "uninstaller" not in p.extra:
                p.extra["uninstaller"] = [u]
    if (not p.files or p.files[0][0] != top) and "uninstaller" not in p.extra:
        p.protected.append("%s is not yours to move (owned by another user or in a system folder) "
                           "and has no uninstaller of its own" % top)
    return p


def folder_size(path, stop=None):
    """Bytes on disk of a folder tree (not following links, one file system)."""
    total = 0
    try:
        dev = os.lstat(path).st_dev
    except OSError:
        return 0
    stack = [path]
    while stack:
        if stop is not None and stop():
            return None
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        if st.st_dev == dev:
                            stack.append(e.path)
                    else:
                        total += st.st_blocks * 512
        except OSError:
            continue
    return total


def git_facts(path):
    """(version text, first commit time) of a project folder; ("", None) without git."""
    if not os.path.isdir(os.path.join(path, ".git")):
        return "", None
    rc, out, err = tools.run("git", ["-C", path, "log", "--format=%h %ct", "--max-count=1"])
    rc2, out2, err2 = tools.run("git", ["-C", path, "log", "--reverse", "--format=%ct"])
    ver = out.split()[0] if rc == 0 and out.split() else ""
    first = out2.split()[0] if rc2 == 0 and out2.split() else ""
    return ver, (float(first) if first.isdigit() else None)


# ------------------------------------------------------------------ Steam
def vdf_pairs(text):
    return re.findall(r'"([^"]+)"\s+"([^"]*)"', text)


def steam_games(inv, shown):
    roots = []
    for base in (os.path.join(HOME, ".steam/steam"), os.path.join(HOME, ".local/share/Steam")):
        try:
            with open(os.path.join(base, "steamapps/libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
                for k, v in vdf_pairs(f.read()):
                    if k == "path":
                        roots.append(v)
        except OSError:
            continue
        roots.append(base)
    seen = set()
    for r in roots:
        r = os.path.realpath(r)
        if r in seen:
            continue
        seen.add(r)
        for acf in sorted(glob.glob(os.path.join(glob.escape(r), "steamapps", "appmanifest_*.acf"))):
            try:
                with open(acf, encoding="utf-8", errors="replace") as f:
                    d = dict(vdf_pairs(f.read()))
            except OSError:
                continue
            appid, name = d.get("appid", ""), d.get("name", "")
            if not appid.isdigit() or not name:
                continue
            p = Program("steam:" + appid, "steam", name, path=os.path.join(r, "steamapps/common", d.get("installdir", "")))
            p.size = int(d["SizeOnDisk"]) if d.get("SizeOnDisk", "").isdigit() else None
            p.installed = float(d["LastUpdated"]) if d.get("LastUpdated", "").isdigit() and d["LastUpdated"] != "0" else None
            p.version = ("Build " + d["buildid"]) if d.get("buildid") else ""
            p.system = bool(STEAM_TOOLS.match(name))
            p.summary = "Installed through Steam (library %s)" % r
            p.extra["appid"] = appid
            p.icon = "steam_icon_" + appid
            for l in shown:
                if re.search(r"steam://rungameid/%s\b" % appid, l.exec):
                    p.icon = l.icon or p.icon
                    p.launchers.append(l.path)
            inv.add(p)


# ------------------------------------------------------------------ snap, flatpak
def snaps(inv, shown):
    if not tools.have("snap"):
        return
    rc, out, err = tools.run("snap", ["list", "--color=never", "--unicode=never"])
    lines = out.splitlines()
    if rc != 0 or not lines:
        return
    for line in lines[1:]:
        f = line.split()
        if len(f) < 5:
            continue
        name, version, rev, tracking, publisher = f[:5]
        notes = f[5] if len(f) > 5 else "-"
        p = Program("snap:" + name, "snap", name, version=version, publisher=publisher.rstrip("*✓^ ").strip("*"))
        p.extra.update(rev=rev, notes=notes)
        p.system = bool(set(notes.split(",")) & {"base", "snapd", "core", "os", "kernel", "gadget"}) or \
            name in ("snapd", "bare") or name.startswith(("core", "gnome-", "kde-frameworks", "gtk-common", "mesa-"))
        try:
            st = os.stat(sys_path("/var/lib/snapd/snaps/%s_%s.snap" % (name, rev)))
            p.size, p.installed = st.st_size, st.st_mtime
        except OSError:
            pass
        for l in shown:
            if l.id.startswith(name + "_"):
                p.launchers.append(l.path)
                if l.visible and (not p.icon or stem(l).endswith(name)):
                    p.name, p.icon = l.name, l.icon
        inv.add(p)


SIZE_UNITS = {"bytes": 1, "b": 1, "kb": 1000, "mb": 1000 ** 2, "gb": 1000 ** 3, "tb": 1000 ** 4}


def parse_size(text):
    m = re.match(r"\s*([\d.,]+)\s*([A-Za-z]+)", text.replace("\xa0", " "))
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", ".")) * SIZE_UNITS[m.group(2).lower()])
    except (KeyError, ValueError):
        return None


def flatpaks(inv, shown):
    if not tools.have("flatpak"):
        return
    cols = "application,name,version,size,origin,installation,ref"
    for flag, system in (("--app", False), ("--runtime", True)):
        rc, out, err = tools.run("flatpak", ["list", flag, "--columns=" + cols])
        if rc != 0:
            continue
        for line in out.splitlines():
            f = line.split("\t")
            if len(f) < 7 or f[0] == "Application ID":
                continue
            appid, name, version, size, origin, inst, ref = [x.strip() for x in f[:7]]
            p = Program("flatpak:%s/%s" % (inst, ref), "flatpak", name or appid, version=version, publisher=origin,
                        size=parse_size(size), system=system, icon=appid)
            p.extra.update(ref=ref, installation=inst, appid=appid)
            base = sys_path("/var/lib/flatpak") if inst == "system" else \
                os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share"), "flatpak")
            try:
                p.installed = os.stat(os.path.join(base, "runtime" if system else "app", appid)).st_mtime
            except OSError:
                pass
            for l in shown:
                if l.id == appid + ".desktop":
                    p.launchers.append(l.path)
            inv.add(p)
