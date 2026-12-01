"""Packaging checks (0.2.42; standard library only): the `packaging/package.toml` schema of
contract K2 (template + validator) and the lint of a staged tree (contract K1).

    from nfua_common import packaging
    data, problems, warnings = packaging.load("<repo>/packaging/package.toml")   # defaults filled in
    rep = packaging.check_repo("<repo>")            # {"file", "data", "problems", "warnings", "scripts", "version"}
    packaging.resolve_version("<repo>", data)       # "auto": VERSION file, else __version__ in `main`, else "0"
    rep = packaging.stage_report(DESTDIR, arch="all")   # {"problems", "warnings", "files", "elf", "conffiles"}
    packaging.stage_problems(DESTDIR)               # the problems only
    packaging.TEMPLATE                              # data/templates/package.toml (copy it into a repo)
    packaging.hotkey_id("<Control><Alt>Delete")     # "<Alt><Primary>Delete": one spelling per key

    python3 -m nfua_common.packaging check REPO|FILE [--json]
    python3 -m nfua_common.packaging stage-check DESTDIR [--arch all|amd64] [--json]
    python3 -m nfua_common.packaging template          (prints the template)

Exit codes of the command: 0 clean (warnings allowed), 1 problems, 2 usage.

The ISO pipeline owns the reader that turns the file into DEBIAN/control (nfua-iso
nfua_iso/pkgtoml.py); this module applies the SAME rules (every key, type and requirement, checked
against the reader at nfua-iso 1a72f5d), so a repo can check itself in its own suite. It reports
every problem at once (the reader stops at the first) and adds warnings the reader does not have:
a name without nfua-, a summary ending in a full stop, one chord spelled two ways in [[hotkey]].
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "templates", "package.toml")
WIRE_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "templates", "wire.py")
FILE = os.path.join("packaging", "package.toml")
SCRIPTS = ("preinst", "postinst", "prerm", "postrm", "triggers")
TRIGGER_DIRECTIVES = frozenset({"interest", "interest-await", "interest-noawait",
                                "activate", "activate-await", "activate-noawait"})
RELATIONS = ("depends", "recommends", "suggests", "conflicts", "breaks", "replaces", "provides", "enhances")
ARCHES = ("all", "amd64")
# key -> (kind, required, default). 0.2.42 follow-up: the same rules as the ISO pipeline's reader
# (nfua-iso nfua_iso/pkgtoml.py at 1a72f5d): description REQUIRED, optional `main`.
PACKAGE_KEYS = {
    "name": ("str", True, None),
    "summary": ("str", True, None),
    "description": ("str", True, None),
    "section": ("str", False, "misc"),
    "architecture": ("str", False, "all"),
    "version": ("str", False, "auto"),
    "main": ("str", False, None),
}
PACKAGE_KEYS.update({k: ("list", False, []) for k in RELATIONS})
HOTKEY_KEYS = {"key": ("str", True, None), "command": ("str", True, None), "startup_notify": ("bool", False, False)}
TOP_KEYS = ("package", "hotkey")

NAME_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")                         # Debian policy 5.6.1
VERSION_RX = re.compile(r"^[0-9][A-Za-z0-9.+~]*$")                      # native packages: no epoch, no revision
RELATION_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+(?::any)?"
                         r"(?:\s*\(\s*(?:<<|<=|=|>=|>>)\s*[0-9][A-Za-z0-9.+~:-]*\s*\))?$")
PROVIDES_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+(?:\s*\(\s*=\s*[0-9][A-Za-z0-9.+~:-]*\s*\))?$")
ALTERNATIVES = ("depends", "recommends", "suggests")       # the fields where "a | b" is allowed
SECTIONS = frozenset({"admin", "devel", "doc", "fonts", "games", "gnome", "graphics", "interpreters", "libs", "misc",
                      "net", "python", "sound", "text", "utils", "video", "web", "x11", "xfce", "kde", "metapackages",
                      "otherosfs", "science", "localization", "shells", "editors", "mail", "database", "httpd",
                      "electronics", "embedded", "hamradio", "news", "perl", "tex", "vcs", "debug", "introspection"})
SUMMARY_MAX = 80
MAIN_RX = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")
COMMAND_RX = re.compile(r"^[A-Za-z0-9/][^\n\r\t]*$")
VERSION_ASSIGN = re.compile(r"""^(?:__version__|VERSION)\s*=\s*["']([^"']+)["']""", re.M)
# the reader's accelerator rule: these modifier names exactly (case-sensitive), then one key name
KEY_RX = re.compile(r"^(?:<(?:Primary|Control|Shift|Alt|Super|Mod[1-5]|Hyper|Meta)>)*[A-Za-z0-9_]+$")
_KEY_PARTS = re.compile(r"^((<[A-Za-z0-9_]+>)*)([A-Za-z0-9_]+)$")
MODIFIERS = {"primary": "Primary", "control": "Primary", "ctrl": "Primary", "shift": "Shift", "alt": "Alt",
             "mod1": "Alt", "super": "Super", "mod4": "Super", "meta": "Meta", "hyper": "Hyper",
             "mod2": "Mod2", "mod3": "Mod3", "mod5": "Mod5"}


# ----------------------------------------------------------------------------- package.toml (K2)
def hotkey_id(key):
    """One spelling per accelerator: the modifiers named the xfconf way, sorted, then the key
    ("<Control><Alt>Delete" and "<Alt><Primary>Delete" -> "<Alt><Primary>Delete"); None when KEY
    is not xfconf accelerator syntax or names an unknown modifier."""
    m = _KEY_PARTS.match((key or "").strip())
    if not m:
        return None
    mods = []
    for raw in re.findall(r"<([A-Za-z0-9_]+)>", m.group(1)):
        name = MODIFIERS.get(raw.lower())
        if name is None:
            return None
        if name not in mods:
            mods.append(name)
    return "".join("<%s>" % x for x in sorted(mods)) + m.group(3)


def _brand_problems(where, text):
    """Banned brand terms and personal details in TEXT (the brand check's own rules)."""
    try:
        from nfua_common import brand
        rules = brand.load(local=False)
    except Exception as e:                      # noqa: BLE001 (a missing rules file must not hide the rest)
        return ["%s: the brand rules could not be loaded (%s)" % (where, e)]
    out = ["%s: brand term %r (in %r)" % (where, term, part) for term, part in brand.terms_in(text, rules)]
    out += ["%s: personal detail (%s)" % (where, label) for label, _m in brand.personal_in(text, rules)]
    return out


def _typed(where, kind, value):
    if kind == "str":
        return None if isinstance(value, str) else "%s: must be a string" % where
    if kind == "bool":
        return None if isinstance(value, bool) else "%s: must be true or false" % where
    if kind == "list":
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            return "%s: must be a list of strings" % where
    return None


def validate(data):
    """(filled, problems, warnings) for parsed package.toml DATA (a dict). FILLED has every key of
    the schema (defaults put in) or is None when [package] is missing."""
    problems, warnings = [], []
    if not isinstance(data, dict):
        return None, ["the file is not a TOML table"], []
    for k in data:
        if k not in TOP_KEYS:
            problems.append("unknown top-level key %r (only [package] and [[hotkey]])" % k)
    pkg = data.get("package")
    if not isinstance(pkg, dict):
        problems.append("[package] is missing" if pkg is None else "[package] must be a table")
        return None, problems, warnings
    filled = {}
    for k in pkg:
        if k not in PACKAGE_KEYS:
            problems.append("[package]: unknown key %r" % k)
    for k, (kind, required, default) in PACKAGE_KEYS.items():
        if k not in pkg:
            if required:
                problems.append("[package]: %s is required" % k)
            filled[k] = list(default) if isinstance(default, list) else default
            continue
        bad = _typed("[package] %s" % k, kind, pkg[k])
        if not bad and kind == "str" and k in ("summary", "description") and not pkg[k].strip():
            bad = "[package] %s is empty" % k
        if bad:
            problems.append(bad)
            filled[k] = list(default) if isinstance(default, list) else default
        else:
            filled[k] = pkg[k]
    name, summary = filled.get("name"), filled.get("summary")
    if isinstance(name, str) and not NAME_RX.match(name):
        problems.append("[package] name %r: Debian names are lower case letters, digits, + - . (2 or more, "
                        "starting with a letter or digit)" % name)
    elif isinstance(name, str) and not name.startswith(("nfua-", "python3-nfua-")):
        warnings.append("[package] name %r does not start with nfua-" % name)
    if isinstance(summary, str) and summary.strip():
        if "\n" in summary or "\r" in summary:
            problems.append("[package] summary must be one line")
        if len(summary) > SUMMARY_MAX:
            problems.append("[package] summary is longer than %d characters (%d)" % (SUMMARY_MAX, len(summary)))
        if summary.strip().endswith("."):
            warnings.append("[package] summary ends with a full stop (Debian style: no stop)")
        problems += _brand_problems("[package] summary", summary)
    if isinstance(filled.get("description"), str) and filled["description"]:
        problems += _brand_problems("[package] description", filled["description"])
    if isinstance(filled.get("section"), str) and filled["section"] not in SECTIONS:
        problems.append("[package] section %r is not a Debian section" % filled["section"])
    if isinstance(filled.get("architecture"), str) and filled["architecture"] not in ARCHES:
        problems.append("[package] architecture %r: \"all\" or \"amd64\"" % filled["architecture"])
    v = filled.get("version")
    if isinstance(v, str) and v != "auto" and not VERSION_RX.match(v):
        problems.append("[package] version %r: \"auto\" or a version starting with a digit (letters, digits, "
                        ". + ~; no epoch, no Debian revision)" % v)
    m = filled.get("main")
    if isinstance(m, str) and (not MAIN_RX.match(m) or ".." in m.split("/")):
        problems.append("[package] main %r: a relative path of a file in the repo" % m)
    for rel in RELATIONS:
        rx = PROVIDES_RX if rel == "provides" else RELATION_RX
        items = filled.get(rel) or []
        for item in items:
            alts = [a.strip() for a in item.split("|")] if rel in ALTERNATIVES else [item.strip()]
            if not all(rx.match(a) for a in alts):
                problems.append("[package] %s: %r is not one Debian relation (%s)" % (
                    rel, item, "name [:any] [(op version)] [| alt ...]" if rel in ALTERNATIVES else
                    "name (= version)" if rel == "provides" else "name [:any] [(op version)], no alternatives"))
        if len(set(items)) != len(items):
            problems.append("[package] %s lists a package twice" % rel)
    hot = data.get("hotkey", [])
    filled_hot = []
    if not isinstance(hot, list) or not all(isinstance(h, dict) for h in hot):
        problems.append("hotkey: must be [[hotkey]] tables")
        hot = []
    seen, seen_exact = {}, {}
    for i, h in enumerate(hot, 1):
        where = "[[hotkey]] %d" % i
        row = {}
        for k in h:
            if k not in HOTKEY_KEYS:
                problems.append("%s: unknown key %r" % (where, k))
        for k, (kind, required, default) in HOTKEY_KEYS.items():
            if k not in h:
                if required:
                    problems.append("%s: %s is required" % (where, k))
                row[k] = default
                continue
            bad = _typed("%s %s" % (where, k), kind, h[k])
            if bad:
                problems.append(bad)
                row[k] = default
            else:
                row[k] = h[k]
        k = row.get("key")
        if isinstance(k, str):
            if not KEY_RX.match(k):
                problems.append("%s: key %r is not xfconf accelerator syntax (<Primary|Control|Shift|Alt|Super|"
                                "Mod1-5|Hyper|Meta>...key)" % (where, k))
            elif k in seen_exact:
                problems.append("%s: key %r is already bound by [[hotkey]] %d" % (where, k, seen_exact[k]))
            else:
                seen_exact[k] = i
                kid = hotkey_id(k)
                if kid in seen:
                    # the reader compares the spelling only; xfconf would hold both: a warning here
                    warnings.append("%s: key %r is the same chord as [[hotkey]] %d (spelled differently)" % (where, k, seen[kid]))
                else:
                    seen[kid] = i
        c = row.get("command")
        if isinstance(c, str) and not COMMAND_RX.match(c):
            problems.append("%s: command must be one line starting with a letter, digit or / (no tabs)" % where)
        filled_hot.append(row)
    filled["hotkey"] = filled_hot
    return filled, problems, warnings


def parse_text(text):
    """(data, problem): the TOML of TEXT, or (None, the parser's message)."""
    import tomllib
    try:
        return tomllib.loads(text), None
    except tomllib.TOMLDecodeError as e:
        return None, "not valid TOML: %s" % e


def load(path):
    """(filled, problems, warnings) of a package.toml file (see validate)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        return None, ["%s: cannot be read (%s)" % (path, e.strerror or e)], []
    except UnicodeDecodeError:
        return None, ["%s: not UTF-8 text" % path], []
    data, why = parse_text(text)
    if why:
        return None, [why], []
    return validate(data)


def _sh_check(path):
    """None when PATH parses as a POSIX sh script (dash -n), else the message. dash is the shell of
    the image's maintainer scripts; without it /bin/sh is asked."""
    sh = shutil.which("dash") or "/bin/sh"
    try:
        r = subprocess.run([sh, "-n", path], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return "cannot be checked (%s)" % e
    return None if r.returncode == 0 else (r.stderr.strip() or "syntax error")


def _triggers_check(path):
    """None when PATH is valid UTF-8 Debian dpkg trigger directives (deb-triggers(5)), else error."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError as e:
        return "cannot be read (%s)" % (e.strerror or e)
    except UnicodeDecodeError:
        return "not UTF-8 text"
    for lineno, line in enumerate(lines, 1):
        body = line.split("#", 1)[0].strip()
        if not body:
            continue
        parts = body.split()
        if len(parts) != 2 or parts[0] not in TRIGGER_DIRECTIVES:
            return "line %d: invalid dpkg trigger directive %r" % (lineno, body)
    return None


def check_repo(repo):
    """The packaging folder of REPO: package.toml against the schema, only known script parts (or
    dpkg triggers) next to it, each script part parses as POSIX sh. {"file", "data", "problems",
    "warnings", "scripts"}."""
    folder = os.path.join(repo, "packaging")
    path = os.path.join(folder, "package.toml")
    if os.path.isfile(repo) and repo.endswith(".toml"):
        path, folder = repo, None
    data, problems, warnings = load(path)
    scripts = []
    if folder and os.path.isdir(folder):
        for n in sorted(os.listdir(folder)):
            p = os.path.join(folder, n)
            if n == "package.toml":
                continue
            if n not in SCRIPTS:
                problems.append("packaging/%s: unknown file (only package.toml, %s)" % (n, ", ".join(SCRIPTS)))
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                problems.append("packaging/%s: must be a regular file" % n)
                continue
            scripts.append(n)
            if n == "triggers":
                why = _triggers_check(p)
                if why:
                    problems.append("packaging/%s: %s" % (n, why))
                continue
            why = _sh_check(p)
            if why:
                problems.append("packaging/%s: not POSIX sh (%s)" % (n, why))
            try:
                with open(p, encoding="utf-8") as f:
                    first = f.readline()
            except (OSError, UnicodeDecodeError):
                first = ""
                problems.append("packaging/%s: not UTF-8 text" % n)
            if first.startswith("#!"):
                problems.append("packaging/%s: a fragment has no #! line (the pipeline writes the script around it)" % n)
    version = None
    if data is not None and folder:
        try:
            version = resolve_version(os.path.dirname(folder), data)
        except VersionError as e:
            problems.append(str(e))
    return {"file": path, "data": data, "problems": problems, "warnings": warnings, "scripts": scripts,
            "version": version}


class VersionError(ValueError):
    """The version of a package cannot be found (the reader's build error)."""


def resolve_version(repo_dir, data):
    """The upstream version of a package (the ISO pipeline's rule, nfua_iso.pkgtoml.base_version):
    DATA["version"] when it is not "auto"; else the VERSION file at REPO_DIR's root; else a
    module-level `__version__ = "..."` (or `VERSION = "..."`) in the file DATA["main"] names; else
    "0" when there is no main. A VERSION file or main value that is not a version, a main file
    that is missing, or one without that line raise VersionError. DATA: package.toml's [package]
    dict (filled or raw), or the whole parsed file."""
    if isinstance(data, dict) and isinstance(data.get("package"), dict):
        data = data["package"]
    version = (data or {}).get("version", "auto")
    main = (data or {}).get("main")
    name = (data or {}).get("name") or os.path.basename(os.path.normpath(repo_dir))
    if version != "auto":
        return version
    vf = os.path.join(repo_dir, "VERSION")
    if os.path.isfile(vf):
        with open(vf, encoding="utf-8", errors="replace") as f:
            v = f.read().strip()
        if not VERSION_RX.match(v):
            raise VersionError("%s: %r is not a version" % (vf, v))
        return v
    if not main:
        return "0"
    p = os.path.join(repo_dir, main)
    if not os.path.isfile(p):
        raise VersionError("%s: main %s is not in the repo" % (name, main))
    with open(p, encoding="utf-8", errors="replace") as f:
        text = f.read()
    m = VERSION_ASSIGN.search(text)
    if not m:
        raise VersionError("%s: main %s has no module-level __version__ = \"...\"" % (name, main))
    if not VERSION_RX.match(m.group(1)):
        raise VersionError("%s: version %r in %s is not a version" % (name, m.group(1), main))
    return m.group(1)


# ----------------------------------------------------------------------------- staged tree lint (K1)
OWN_TREES = ("/usr/lib/nfua/", "/usr/libexec/nfua/", "/usr/share/nfua/", "/usr/bin/nfua-")
SESSION_AUTOSTART = "etc/xdg/xdg-nfua/autostart"
PLAIN_AUTOSTART = "etc/xdg/autostart"


def _desktop_keys(path, section="Desktop Entry"):
    out, inside = {}, False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                ln = line.strip()
                if ln.startswith("[") and ln.endswith("]"):
                    inside = ln[1:-1] == section
                elif inside and "=" in ln and not ln.startswith("#"):
                    k, _s, v = ln.partition("=")
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def _is_elf(path):
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError:
        return None
    if head[:4] != b"\x7fELF" or len(head) < 20:
        return None
    return int.from_bytes(head[18:20], "little" if head[5] == 1 else "big")    # e_machine


def _ours(abs_path):
    return abs_path.startswith(OWN_TREES)


def _exec_word(value):
    try:
        words = shlex.split(value or "")
    except ValueError:
        return None
    words = [w for w in words if not w.startswith("%")]
    while words and (words[0] == "env" or words[0].endswith("/env") or "=" in words[0] and not words[0].startswith("/")):
        words = words[1:]
    return words[0] if words else None


SYSTEM_UNITS_DIR = "/usr/lib/systemd/system"
USER_UNITS_DIR = "/usr/lib/systemd/user"


def stage_report(dest, arch=None, validate_desktop=True):
    """Lint a staged tree DEST (what `install.py --system --destdir DEST` wrote):
        problems  only /usr and /etc, never /usr/local, /var, a home; no tests/, .git, __pycache__,
                  *.pyc, *.md outside /usr/share/doc, no build scratch left; autostart entries only in
                  /etc/xdg/xdg-nfua/autostart and each with OnlyShowIn listing XFCE; every
                  /usr/bin/nfua-* wrapper's own-tree targets exist; .desktop Exec of an own-tree path
                  exists and desktop-file-validate (when installed) has no error; D-Bus service files:
                  Name = file name, Exec exists, a system service has its bus policy in
                  /usr/share/dbus-1/system.d (none in /etc/dbus-1); polkit files are well-formed XML;
                  units not enabled (.wants / .requires folders); ELF files only with arch amd64, and
                  x86-64 then; no dangling links.
        warnings  a .desktop Exec / wrapper naming an nfua-* command this package does not stage (it may
                  come from a Depends); 0.2.43: a D-Bus service's SystemdService= unit not staged in
                  /usr/lib/systemd/user (session) or /usr/lib/systemd/system (system bus).
    ARCH: the package's architecture ("all" / "amd64"; None = not checked)."""
    import xml.etree.ElementTree as ET
    problems, warnings, files, elf, conffiles = [], [], [], [], []
    dest = os.path.realpath(dest)
    if not os.path.isdir(dest):
        return {"problems": ["%s is not a folder" % dest], "warnings": [], "files": [], "elf": [], "conffiles": []}
    for top in sorted(os.listdir(dest)):
        if top not in ("usr", "etc"):
            problems.append("/%s: a package stages only /usr and /etc%s" % (
                top, " (build scratch left behind)" if top.startswith(".nfua-build") else ""))
    for d, dirs, names in os.walk(dest):
        rel_d = os.path.relpath(d, dest)
        for x in list(dirs):
            a = "/" + os.path.normpath(os.path.join(rel_d, x))
            if x in ("tests", ".git", "__pycache__") or x.endswith((".wants", ".requires")) and "/systemd/" in a:
                problems.append("%s: %s" % (a, "a unit is enabled (not allowed: the session or the user starts it)"
                                            if x.endswith((".wants", ".requires")) else "not shipped (tests, git, byte code)"))
        for n in names:
            p = os.path.join(d, n)
            a = "/" + os.path.relpath(p, dest)
            files.append(a)
            if n == ".git":
                problems.append("%s: not shipped (git)" % a)
            if os.path.islink(p) and not os.path.exists(p):
                problems.append("%s: a dangling link" % a)
                continue
            if (a + "/").startswith("/usr/local/"):
                problems.append("%s: never under /usr/local" % a)
            if n.endswith((".pyc", ".pyo")):
                problems.append("%s: byte code is made by postinst, not shipped" % a)
            if n.endswith(".md") and not a.startswith("/usr/share/doc/"):
                problems.append("%s: a repo doc (*.md only under /usr/share/doc)" % a)
            if a.startswith("/etc/"):
                conffiles.append(a)
            m = _is_elf(p) if os.path.isfile(p) and not os.path.islink(p) else None
            if m is not None:
                elf.append(a)
                if arch == "all":
                    problems.append("%s: an ELF file in an architecture all package (use amd64)" % a)
                elif arch == "amd64" and m != 62:
                    problems.append("%s: ELF machine %d is not x86-64" % (a, m))
    have = set(files)
    for a in sorted(files):
        p = dest + a
        if a.startswith("/" + PLAIN_AUTOSTART + "/"):
            problems.append("%s: NFUA autostart entries live in /%s (plain Xfce must not start them)" % (a, SESSION_AUTOSTART))
        if a.startswith("/" + SESSION_AUTOSTART + "/") and a.endswith(".desktop"):
            only = [x.strip() for x in _desktop_keys(p).get("OnlyShowIn", "").split(";") if x.strip()]
            if "XFCE" not in only:
                problems.append("%s: OnlyShowIn must list XFCE (xfce4-session starts nothing else)" % a)
        if a.startswith("/usr/bin/") and os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    text = f.read(65536)
            except (OSError, UnicodeDecodeError):
                text = None
            if text and text.startswith("#!"):
                for line in text.splitlines():
                    if line.strip().startswith("exec "):
                        try:
                            words = shlex.split(line.strip()[5:])
                        except ValueError:
                            problems.append("%s: the exec line does not parse" % a)
                            continue
                        for w in words:
                            if w.startswith("/") and _ours(w) and w not in have:
                                problems.append("%s: runs %s, which is not staged" % (a, w))
        if a.endswith(".desktop") and (a.startswith("/usr/share/applications/") or "/autostart/" in a):
            keys = _desktop_keys(p)
            w = _exec_word(keys.get("Exec"))
            if w and w.startswith("/") and _ours(w) and w not in have:
                problems.append("%s: Exec %s is not staged" % (a, w))
            elif w and not w.startswith("/") and w.startswith("nfua-") and "/usr/bin/" + w not in have:
                warnings.append("%s: Exec %s comes from another package (not staged here)" % (a, w))
            dfv = shutil.which("desktop-file-validate") if validate_desktop else None
            if dfv:
                try:
                    r = subprocess.run([dfv, p], capture_output=True, text=True, timeout=30)
                    for line in (r.stdout + r.stderr).splitlines():
                        if "error:" in line:
                            problems.append("%s: desktop-file-validate: %s" % (a, line.split("error:", 1)[1].strip()))
                except (OSError, subprocess.SubprocessError):
                    pass
        if a.endswith(".service") and a.startswith(("/usr/share/dbus-1/system-services/", "/usr/share/dbus-1/services/")):
            keys = _desktop_keys(p, "D-BUS Service")
            stem = os.path.basename(a)[:-len(".service")]
            if keys.get("Name") != stem:
                problems.append("%s: Name=%s, the file must be named after the bus name" % (a, keys.get("Name")))
            w = _exec_word(keys.get("Exec"))
            if not w:
                problems.append("%s: no Exec" % a)
            elif w.startswith("/") and (_ours(w) or w.startswith("/usr/libexec/")) and w not in have:
                problems.append("%s: Exec %s is not staged" % (a, w))
            unit = (keys.get("SystemdService") or "").strip()
            if unit:                                    # 0.2.43: the unit it asks systemd to start
                where = (SYSTEM_UNITS_DIR if "/system-services/" in a else USER_UNITS_DIR) + "/" + unit
                if where not in have:
                    warnings.append("%s: SystemdService=%s is not staged as %s (it may come from a Depends)" % (a, unit, where))
            if "/system-services/" in a:
                conf = "/usr/share/dbus-1/system.d/%s.conf" % stem
                if conf not in have:
                    problems.append("%s: no bus policy %s" % (a, conf))
                if "User" not in keys:
                    problems.append("%s: a system bus service names its User" % a)
        if a.startswith("/etc/dbus-1/"):
            problems.append("%s: bus policy belongs in /usr/share/dbus-1/system.d (the /etc one is the admin's)" % a)
        if a.startswith("/usr/share/dbus-1/system.d/") and a.endswith(".conf"):
            try:
                root = ET.parse(p).getroot()
                stem = os.path.basename(a)[:-len(".conf")]
                owns = {e.get("own") for e in root.iter("allow")}
                if stem not in owns:
                    problems.append("%s: does not allow owning %s" % (a, stem))
            except (ET.ParseError, OSError) as e:
                problems.append("%s: not well-formed XML (%s)" % (a, e))
        if a.startswith("/usr/share/polkit-1/actions/"):
            try:
                ET.parse(p)
            except (ET.ParseError, OSError) as e:
                problems.append("%s: not well-formed XML (%s)" % (a, e))
        if a.startswith(("/usr/lib/systemd/user/", "/usr/lib/systemd/system/")) and a.endswith(".service"):
            w = None
            for k, v in _desktop_keys(p, "Service").items():
                if k == "ExecStart":
                    w = _exec_word(v.lstrip("-@:+!"))
            if w and w.startswith("/") and _ours(w) and w not in have:
                problems.append("%s: ExecStart %s is not staged" % (a, w))
    return {"problems": problems, "warnings": warnings, "files": sorted(files), "elf": elf, "conffiles": sorted(conffiles)}


def stage_problems(dest, arch=None):
    """The problems of `stage_report` (empty = a clean staged tree)."""
    return stage_report(dest, arch)["problems"]


# ----------------------------------------------------------------------------- command
def _print(rep, as_json):
    if as_json:
        print(json.dumps(rep, indent=1, sort_keys=True))
        return
    for p in rep["problems"]:
        print("PROBLEM", p)
    for w in rep["warnings"]:
        print("warning", w)
    print("%d problem(s), %d warning(s)" % (len(rep["problems"]), len(rep["warnings"])))


def main(argv):
    as_json = "--json" in argv
    args = [a for a in argv if a != "--json"]
    if args[:1] == ["template"] and len(args) == 1:
        with open(TEMPLATE, encoding="utf-8") as f:
            sys.stdout.write(f.read())
        return 0
    if args[:1] == ["check"] and len(args) == 2:
        rep = check_repo(args[1])
        _print(rep, as_json)
        return 1 if rep["problems"] else 0
    if args[:1] == ["stage-check"] and len(args) in (2, 4):
        arch = None
        if len(args) == 4:
            if args[2] != "--arch" or args[3] not in ARCHES:
                print("usage: python3 -m nfua_common.packaging stage-check DESTDIR [--arch all|amd64] [--json]", file=sys.stderr)
                return 2
            arch = args[3]
        rep = stage_report(args[1], arch)
        _print(rep, as_json)
        return 1 if rep["problems"] else 0
    print("usage: python3 -m nfua_common.packaging check REPO|FILE [--json] | stage-check DESTDIR "
          "[--arch all|amd64] [--json] | template", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
