"""Names, limits and request checks shared by the window, the command line and the root helper.

Standard library only (plus `nfua_common.automation`, which is stdlib-only and bundled by `install.py --helper`):
the root helper loads a root-owned copy of this file.

A request (what the window sends to the helper, JSON):
    {"op": OP, "packages": [NAME...], "deb": PATH, "sha256": HEX, "token": HEX,
     "accept": {"remove": [NAME...], "downgrade": [NAME...]}}
OP is one of OPS. There is no release upgrade, no dist-upgrade and no way to change a hold.
"""

import os
import re

APP = "nfua-install"
NAME = "App Installer"                      # the display name: ONE constant (the user may rename it)
VERSION = "0.2.0"

# what a request may ask for (and nothing else)
OPS = {
    "refresh": "Check for updates (download the package lists)",
    "install": "Install packages",
    "remove": "Remove packages (keep their settings files)",
    "purge": "Remove packages with their system-wide settings files",
    "update": "Update the named packages",
    "update-all": "Update everything that can be updated without removing anything",
    "full-upgrade": "Update everything, allowing package replacements or removals when confirmed",
    "deb": "Install a package file (.deb)",
    "autoremove": "Remove packages that nothing needs any more (only the exact list shown)",
    "reinstall": "Install the same version again (runs its set-up again, e.g. a download that failed)",
    "change": "Install some packages and remove others in one go (e.g. switching a driver branch)",
}
CHANGE_OPS = tuple(o for o in OPS if o != "refresh")
NEEDS_PACKAGES = ("install", "remove", "purge", "update", "reinstall")
COMPONENTS = ("universe", "multiverse", "restricted")
RESTORE_TYPES = ("Install", "Update", "Driver")          # nfua-restore's point types (its apt hook reads them)    # parts of the distribution's archive that may be turned on
_EXPECT_DIR = re.compile(r"^/usr/share/[A-Za-z0-9._/+-]{1,200}$")

# the NFUA OS apt repository: its Release file's Origin, the sources file and the key it is signed with
NFUA_ORIGIN = "NFUA OS"
NFUA_SOURCES = "/etc/apt/sources.list.d/nfuaos.sources"
NFUA_KEYRING = "/usr/share/keyrings/nfuaos-archive-keyring.gpg"
NFUA_KEYRINGS = (NFUA_KEYRING, "/usr/share/keyrings/nfuaos.gpg")
NFUA_RELEASE_PACKAGE = "nfua-release"       # the package whose version is "the NFUA OS version"

# the helper version each update feature needs (older helpers answer UnknownMethod: "install its update")
HELPER_FOR = {"auto": "1.1", "undo": "1.1", "clean": "1.1", "language": "1.1", "debconf": "1.2", "packages": "1.2",
              "resolve": "1.3"}

MAX_PACKAGES = 500
MAX_DEB_BYTES = 4 * 1024 ** 3               # 4 GiB: larger is not a package anybody installs by hand
MAX_RESOLVE_RUN_BYTES = 8 * 1024 ** 3       # 8 GiB: upper bound for an official DaVinci Resolve .run installer
_PKG = re.compile(r"^[a-z0-9][a-z0-9+.\-]{0,127}(:[a-z0-9][a-z0-9\-]{0,31})?$")
_VER = re.compile(r"^[A-Za-z0-9.+~:\-]{1,128}$")
_TOKEN = re.compile(r"^[0-9a-f]{16,64}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_RESOLVE_RUN = re.compile(r"^DaVinci_Resolve(?:_Studio)?_[0-9][A-Za-z0-9._+-]{0,80}_Linux\.run$")


def agent_env_prefixes():
    """Environment variable prefixes that mark an automation session."""
    try:
        from nfua_common import automation
        return automation.prefixes()
    except (ImportError, RuntimeError, OSError):
        return ()


AGENT_ENV_PREFIXES = agent_env_prefixes()
AGENT_ENV_BPREFIXES = tuple(p.encode() for p in AGENT_ENV_PREFIXES)
I386_TRIGGERS = ("steam-installer", "steam")


def needs_i386(req, deb_package=None):
    """True when installing Steam or Wine packages that require multi-arch i386 support."""
    if not isinstance(req, dict) or req.get("op") not in ("install", "reinstall", "change", "deb"):
        return False
    pkgs = list(req.get("packages") or [])
    if deb_package:
        pkgs.append(deb_package)
    for p in pkgs:
        base = p.split(":", 1)[0]
        if base in I386_TRIGGERS or base.startswith("wine"):
            return True
    return False

# Removing one of these would end the running desktop session at once (the screen, the window manager,
# the shell's programs, the login manager, the bus, sudo / polkit that undo needs, the package tools that
# would have to put it back). The full-control rule allows hard blocks only for such cases.
SESSION_CRITICAL = (
    "xserver-xorg-core", "xserver-xorg", "xorg", "lightdm", "xfwm4", "xfconf", "xfce4-session",
    "python3", "python3-minimal", "python3-pyqt6", "python3-gi", "libqt6core6", "libqt6gui6", "libqt6widgets6",
    "dbus", "dbus-daemon", "dbus-system-bus-common", "systemd", "systemd-sysv", "libpam-systemd",
    "polkitd", "pkexec", "sudo", "apt", "dpkg", "libc6", "bash", "coreutils", "login",
)


class Invalid(Exception):
    """The request is not one the helper takes (nothing is asked, nothing is run)."""


def valid_package(name):
    return isinstance(name, str) and bool(_PKG.match(name))


def valid_version(v):
    return isinstance(v, str) and bool(_VER.match(v))


def critical(names):
    """The names of `names` (with or without :arch) that are on the session-critical list."""
    out = []
    for n in names:
        base = n.split(":", 1)[0]
        if base in SESSION_CRITICAL:
            out.append(n)
    return out


def check_names(names, what="packages"):
    if not isinstance(names, list):
        raise Invalid("%s must be a list" % what)
    if len(names) > MAX_PACKAGES:
        raise Invalid("too many %s (%d, at most %d)" % (what, len(names), MAX_PACKAGES))
    for n in names:
        if not valid_package(n):
            raise Invalid("%r is not a package name" % (n,))
    if len(set(names)) != len(names):
        raise Invalid("a package is named twice")
    return names


def check_deb_path(path):
    """An absolute path to an existing regular .deb file (no link anywhere at the end); returns the path."""
    if not isinstance(path, str) or not path.startswith("/") or "\0" in path or "\n" in path:
        raise Invalid("the package file must be given as an absolute path")
    if not path.endswith(".deb") or len(path) > 4096:
        raise Invalid("not a .deb file name")
    if os.path.normpath(path) != path:
        raise Invalid("the path is not in its plain form")
    return path


def check_request(req):
    """The cleaned request dict, or Invalid. Every key known, every value checked."""
    if not isinstance(req, dict):
        raise Invalid("the request must be an object")
    extra = set(req) - {"op", "packages", "deb", "sha256", "token", "accept", "debconf", "components", "expect",
                        "remove", "note", "restore"}
    if extra:
        raise Invalid("unknown request keys: %s" % ", ".join(sorted(extra)))
    op = req.get("op")
    if op not in OPS:
        raise Invalid("unknown operation %r" % (op,))
    tok = req.get("token", "")
    if not isinstance(tok, str) or not _TOKEN.match(tok):
        raise Invalid("the job token must be 16 to 64 hex digits")
    pkgs = check_names(req.get("packages", []))
    if op in NEEDS_PACKAGES and not pkgs:
        raise Invalid("%s needs at least one package name" % op)
    if op not in NEEDS_PACKAGES + ("change",) and pkgs:
        raise Invalid("%s takes no package names" % op)
    out = {"op": op, "packages": list(pkgs), "token": tok}
    if op == "change":                                 # install `packages` and remove `remove` in ONE apt run
        rm = check_names(req.get("remove", []), "packages to remove")
        if not pkgs and not rm:
            raise Invalid("change needs packages to install or to remove")
        both = set(n.split(":", 1)[0] for n in pkgs) & set(n.split(":", 1)[0] for n in rm)
        if both:
            raise Invalid("a package is both installed and removed: %s" % ", ".join(sorted(both)))
        hit = critical(rm)
        if hit:
            raise Invalid("removing %s would end the running session at once" % ", ".join(hit))
        out["remove"] = list(rm)
    elif "remove" in req:
        raise Invalid("only the change operation takes a remove list")
    if "restore" in req:                               # the restore point's label / skip (nfua-restore's apt hook)
        r = req["restore"]
        if not isinstance(r, dict) or set(r) - {"type", "skip"} or \
                r.get("type", "Install") not in RESTORE_TYPES or not isinstance(r.get("skip", False), bool):
            raise Invalid("restore: type (%s) and skip" % ", ".join(RESTORE_TYPES))
        out["restore"] = dict(r)
    if "note" in req:                                  # why (shown in the log and the update set)
        note = req["note"]
        if not isinstance(note, str) or len(note) > 300 or any(not ch.isprintable() for ch in note):
            raise Invalid("note: one printable line, at most 300 characters")
        out["note"] = note
    if "debconf" in req:                               # the caller shows the packages' own questions (1.2)
        if not isinstance(req["debconf"], bool):
            raise Invalid("debconf is true or false")
        out["debconf"] = req["debconf"]
    if "components" in req:                            # turn on a part of the archive first (1.2, install only)
        comps = req["components"]
        if op != "install" or not isinstance(comps, list) or not comps or any(c not in COMPONENTS for c in comps) \
                or len(set(comps)) != len(comps):
            raise Invalid("components: only %s, with an install" % ", ".join(COMPONENTS))
        out["components"] = list(comps)
    if "expect" in req:                                # files the job must leave behind (1.2), e.g. downloaded fonts
        ex = req["expect"]
        if op not in ("install", "reinstall") or not isinstance(ex, dict) or set(ex) - {"folder", "glob", "min"}:
            raise Invalid("expect: folder, glob and min, with an install")
        folder, glob_, mn = ex.get("folder"), ex.get("glob", "*"), ex.get("min", 1)
        if not isinstance(folder, str) or not _EXPECT_DIR.match(folder) or ".." in folder.split("/"):
            raise Invalid("expect: a folder under /usr/share")
        if not isinstance(glob_, str) or not re.match(r"^[A-Za-z0-9*?._-]{1,40}$", glob_):
            raise Invalid("expect: a simple file pattern")
        if not isinstance(mn, int) or isinstance(mn, bool) or not 1 <= mn <= 10000:
            raise Invalid("expect: min is 1-10000")
        out["expect"] = {"folder": folder, "glob": glob_, "min": mn}
    if op == "deb":
        out["deb"] = check_deb_path(req.get("deb"))
        sha = req.get("sha256")
        if not isinstance(sha, str) or not _SHA.match(sha):
            raise Invalid("a package file needs the sha256 the user saw")
        out["sha256"] = sha
    elif "deb" in req or "sha256" in req:
        raise Invalid("only the deb operation takes a file")
    acc = req.get("accept", {})
    if not isinstance(acc, dict) or set(acc) - {"remove", "downgrade"}:
        raise Invalid("accept may hold only remove and downgrade lists")
    out["accept"] = {"remove": list(check_names(acc.get("remove", []), "accepted removals")),
                     "downgrade": list(check_names(acc.get("downgrade", []), "accepted downgrades"))}
    hit = critical((out["packages"] if op in ("remove", "purge") else []) + out["accept"]["remove"])
    if hit:
        raise Invalid("removing %s would end the running session at once" % ", ".join(hit))
    return out


# --------------------------------------------------------------------------- helper 1.1 requests
_SET_ID = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")
_CACHE_FILE = re.compile(r"^[a-z0-9][a-z0-9+.\-]*_[A-Za-z0-9.+~%\-]+_[a-z0-9\-]+\.deb$")
CLEAN_KINDS = ("kernel", "cache", "set")


def _token(req):
    tok = req.get("token", "")
    if not isinstance(tok, str) or not _TOKEN.match(tok):
        raise Invalid("the job token must be 16 to 64 hex digits")
    return tok


def _accept(req):
    acc = req.get("accept", {})
    if not isinstance(acc, dict) or set(acc) - {"remove", "downgrade"}:
        raise Invalid("accept may hold only remove and downgrade lists")
    out = {"remove": list(check_names(acc.get("remove", []), "accepted removals")),
           "downgrade": list(check_names(acc.get("downgrade", []), "accepted downgrades"))}
    hit = critical(out["remove"])
    if hit:
        raise Invalid("removing %s would end the running session at once" % ", ".join(hit))
    return out


def check_undo(req):
    """Undo: {"token", "set": ID, "accept": {...}}. What to install comes from the root-owned set, never
    from the request."""
    if not isinstance(req, dict) or set(req) - {"token", "set", "accept"}:
        raise Invalid("an undo request holds token, set and accept only")
    sid = req.get("set")
    if not isinstance(sid, str) or not _SET_ID.match(sid):
        raise Invalid("not an update set id")
    return {"token": _token(req), "set": sid, "accept": _accept(req)}


def check_clean(req):
    """Clean: {"token", "kernels": [package names], "cache": [file names], "sets": [ids]}; each list is checked
    again by the helper against its own plan (only what it would offer itself is deleted)."""
    if not isinstance(req, dict) or set(req) - {"token", "kernels", "cache", "sets"}:
        raise Invalid("a clean request holds token, kernels, cache and sets only")
    kern = check_names(req.get("kernels", []), "kernel packages")
    if any(not n.startswith("linux-") for n in kern):
        raise Invalid("only linux-* packages are removed as old kernels")
    cache = req.get("cache", [])
    if not isinstance(cache, list) or len(cache) > 20000 or any(not isinstance(f, str) or not _CACHE_FILE.match(f)
                                                               for f in cache):
        raise Invalid("cache entries are plain .deb file names")
    sets = req.get("sets", [])
    if not isinstance(sets, list) or len(sets) > 100 or any(not isinstance(i, str) or not _SET_ID.match(i)
                                                           for i in sets):
        raise Invalid("sets are update set ids")
    if not (kern or cache or sets):
        raise Invalid("nothing to clean")
    return {"token": _token(req), "kernels": list(kern), "cache": list(cache), "sets": list(sets)}


def check_auto(req):
    """SetAuto: {"token", "settings": {...}} (autocfg.check does the values)."""
    if not isinstance(req, dict) or set(req) - {"token", "settings"} or not isinstance(req.get("settings"), dict):
        raise Invalid("an automatic-updates request holds token and settings only")
    return {"token": _token(req), "settings": dict(req["settings"])}


_LOCALE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?(\.UTF-8)?(@[a-z]+)?$")


def check_language(req):
    """Language: {"token", "op": "add"|"remove", "locale": SUPPORTED name, "packages": [...], "accept": {...}}.
    The helper checks the locale against glibc's SUPPORTED list and, for remove, that it is not in use."""
    if not isinstance(req, dict) or set(req) - {"token", "op", "locale", "packages", "accept"}:
        raise Invalid("a language request holds token, op, locale, packages and accept only")
    if req.get("op") not in ("add", "remove"):
        raise Invalid("a language is added or removed")
    loc = req.get("locale")
    if not isinstance(loc, str) or not _LOCALE.match(loc) or loc.startswith(("C.", "POSIX")):
        raise Invalid("not a locale name")
    pk = check_names(req.get("packages", []))
    acc = _accept(req)
    if req["op"] == "remove":
        hit = critical(pk)
        if hit:
            raise Invalid("removing %s would end the running session at once" % ", ".join(hit))
    return {"token": _token(req), "op": req["op"], "locale": loc, "packages": list(pk), "accept": acc}


def check_resolve_path(path):
    """An absolute plain path to an extracted DaVinci_Resolve_*_Linux.run installer."""
    if not isinstance(path, str) or not path.startswith("/") or "\0" in path or "\n" in path:
        raise Invalid("the Resolve installer must be given as an absolute path")
    if len(path) > 4096 or os.path.normpath(path) != path:
        raise Invalid("the installer path is not in its plain form")
    if not _RESOLVE_RUN.match(os.path.basename(path)):
        raise Invalid("not an official DaVinci_Resolve_*_Linux.run installer file name")
    return path


def check_resolve(req):
    """InstallResolve (helper 1.3): {"token", "installer": PATH, "sha256": HEX}."""
    if not isinstance(req, dict) or set(req) - {"token", "installer", "sha256"}:
        raise Invalid("a Resolve install request holds token, installer and sha256 only")
    path = check_resolve_path(req.get("installer"))
    sha = req.get("sha256")
    if not isinstance(sha, str) or not _SHA.match(sha):
        raise Invalid("a Resolve installer needs the sha256 the user saw")
    return {"token": _token(req), "installer": path, "sha256": sha}


def restore_label(op, plan=None, packages=(), note="", extra=""):
    """(type or None, description) for nfua-restore's apt hook (NFUA_RESTORE_TYPE / _DESCRIPTION); None lets the
    hook decide the type itself (it sees driver packages)."""
    def few(ns):
        ns = [n for n in ns if n]
        return ", ".join(ns[:4]) + (" and %d more" % (len(ns) - 4) if len(ns) > 4 else "")
    plan = plan or {}

    def pn(key):
        return [e["name"] if isinstance(e, dict) else e for e in plan.get(key, [])]
    if note:
        text = note
    elif op in ("update", "update-all", "full-upgrade"):
        n = len(plan.get("upgrade", [])) + len(plan.get("install", []))
        text = "Update: %s" % (few(pn("upgrade") + pn("install")) if op == "update" or n <= 4 else
                               "%d packages" % n)
    elif op in ("remove", "purge"):
        text = "Remove: %s" % few(list(packages))
    elif op == "autoremove":
        text = "Remove unneeded packages: %s" % few(pn("remove"))
    elif op == "reinstall":
        text = "Install again: %s" % few(list(packages))
    elif op == "deb":
        text = "Install a package file: %s" % few(pn("install"))
    elif op == "change":
        rm = [e["name"] for e in plan.get("remove", [])]
        text = "Install: %s; remove: %s" % (few(list(packages)), few(rm))
    else:
        text = "Install: %s" % few(list(packages) or pn("install"))
    if extra:
        text = "%s %s" % (text, extra)
    text = " ".join(text.split())[:200]
    return ("Update" if op in ("update", "update-all", "full-upgrade") else None), text
