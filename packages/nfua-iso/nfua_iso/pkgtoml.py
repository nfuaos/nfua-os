"""The K2 reader: `packaging/package.toml` of an NFUA repo (wave 0 contract K2, README 3 step 3).

Strict: an unknown key (top level, in [package] or in a [[hotkey]]) is a build error, every value
is type-checked, relations and names follow the Debian rules. The result is a plain dict with every
default filled in; `description` is already folded into control-file form (lines start with a space,
paragraphs separated by " .").

    [package]
    name = "nfua-taskbar"            # required; Debian name rules
    summary = "Taskbar and notification area"   # required, one line (<= 80), no brand names
    description = \"\"\"Longer text (paragraphs).\"\"\"   # required
    section = "x11"                  # default "misc"
    architecture = "all"             # "all" (default) or "amd64"
    depends = [] / recommends / suggests / enhances / conflicts / breaks / replaces / provides
    version = "auto"                 # "auto" = VERSION file, else __version__ in `main`, else "0"
    main = "run.py"                  # optional: the file whose module-level __version__ "auto" reads
    [[hotkey]]                       # optional, 0..n
    key = "<Super>r"
    command = "nfua-run"
    startup_notify = false

Maintainer script parts next to it (packaging/preinst, postinst, prerm, postrm) are POSIX sh fragments:
fragments() reads and checks them; the package builder wraps them (Q10 byte-code steps added there).
packaging/triggers holds Debian dpkg trigger directives (copied verbatim at mode 0644).
"""
import os
import re
import subprocess
import textwrap
import tomllib

NAME_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
VERSION_RX = re.compile(r"^[0-9][A-Za-z0-9.+~]*$")              # native packages: no Debian revision
RELATION_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+(?::any)?"
                         r"(?:\s*\(\s*(?:<<|<=|=|>=|>>)\s*[0-9][A-Za-z0-9.+~:-]*\s*\))?$")
PROVIDES_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+(?:\s*\(\s*=\s*[0-9][A-Za-z0-9.+~:-]*\s*\))?$")
SECTIONS = {"admin", "devel", "doc", "fonts", "games", "gnome", "graphics", "interpreters", "libs", "misc",
            "net", "python", "sound", "text", "utils", "video", "web", "x11", "xfce", "kde", "metapackages",
            "otherosfs", "science", "localization", "shells", "editors", "mail", "database", "httpd",
            "electronics", "embedded", "hamradio", "news", "perl", "tex", "vcs", "debug", "introspection"}
ARCHES = ("all", "amd64")
LISTS = ("depends", "recommends", "suggests", "enhances", "conflicts", "breaks", "replaces", "provides")
PACKAGE_KEYS = {"name", "summary", "description", "section", "architecture", "version", "main"} | set(LISTS)
HOTKEY_KEYS = {"key", "command", "startup_notify"}
TOP_KEYS = {"package", "hotkey"}
SCRIPTS = ("preinst", "postinst", "prerm", "postrm", "triggers")
TRIGGER_DIRECTIVES = frozenset({"interest", "interest-await", "interest-noawait",
                                "activate", "activate-await", "activate-noawait"})
MAIN_RX = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")
KEY_RX = re.compile(r"^(?:<(?:Primary|Control|Shift|Alt|Super|Mod[1-5]|Hyper|Meta)>)*[A-Za-z0-9_]+$")
COMMAND_RX = re.compile(r"^[A-Za-z0-9/][^\n\r\t]*$")
VERSION_ASSIGN = re.compile(r"""^(?:__version__|VERSION)\s*=\s*["']([^"']+)["']""", re.M)


class PackageTomlError(Exception):
    pass


def _err(path, msg):
    raise PackageTomlError("%s: %s" % (path, msg))


def _text(path, key, val, one_line=False, limit=None):
    if not isinstance(val, str) or not val.strip():
        _err(path, "%s must be a non-empty string" % key)
    if one_line and ("\n" in val or "\r" in val):
        _err(path, "%s must be one line" % key)
    if limit and len(val) > limit:
        _err(path, "%s is longer than %d characters" % (key, limit))
    return val.strip()


def fold(text):
    """Control-file form of a long description: paragraphs wrapped at 78 columns, every line with
    one leading space, an empty line between paragraphs as " ."."""
    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    out = []
    for i, p in enumerate(paras):
        if i:
            out.append(" .")
        words = " ".join(line.strip() for line in p.splitlines())
        out += [" " + line for line in textwrap.wrap(words, 78, break_on_hyphens=False, break_long_words=False)]
    return "\n".join(out)


def parse(data, path="package.toml", brand_check=None):
    """The checked, defaulted K2 dict of DATA (bytes or str). BRAND_CHECK(text) -> [term] (optional)
    refuses brand names in the summary and the description."""
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    try:
        doc = tomllib.loads(data)
    except tomllib.TOMLDecodeError as e:
        _err(path, "not valid TOML: %s" % e)
    extra = sorted(set(doc) - TOP_KEYS)
    if extra:
        _err(path, "unknown key(s): %s" % ", ".join(extra))
    pkg = doc.get("package")
    if not isinstance(pkg, dict):
        _err(path, "no [package] table")
    extra = sorted(set(pkg) - PACKAGE_KEYS)
    if extra:
        _err(path, "unknown key(s) in [package]: %s" % ", ".join(extra))
    out = {}
    name = pkg.get("name")
    if not isinstance(name, str) or not NAME_RX.match(name):
        _err(path, "name %r does not follow the Debian package name rules" % (name,))
    out["name"] = name
    out["summary"] = _text(path, "summary", pkg.get("summary"), one_line=True, limit=80)
    desc = _text(path, "description", pkg.get("description"))
    out["description"] = fold(desc)
    if brand_check:
        found = sorted(set(brand_check(out["summary"] + "\n" + desc)))
        if found:
            _err(path, "brand term(s) in summary / description: %s" % ", ".join(found))
    section = pkg.get("section", "misc")
    if not isinstance(section, str) or section not in SECTIONS:
        _err(path, "section %r is not a Debian section" % (section,))
    out["section"] = section
    arch = pkg.get("architecture", "all")
    if arch not in ARCHES:
        _err(path, "architecture must be one of %s, not %r" % (", ".join(ARCHES), arch))
    out["architecture"] = arch
    for key in LISTS:
        val = pkg.get(key, [])
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            _err(path, "%s must be a list of strings" % key)
        rx = PROVIDES_RX if key == "provides" else RELATION_RX
        for rel in val:
            alts = [a.strip() for a in rel.split("|")] if key in ("depends", "recommends", "suggests") else [rel.strip()]
            for a in alts:
                if not rx.match(a):
                    _err(path, "%s: %r is not a package relation" % (key, rel))
        if len(set(val)) != len(val):
            _err(path, "%s lists a package twice" % key)
        out[key] = [" ".join(r.split()) for r in val]
    version = pkg.get("version", "auto")
    if not isinstance(version, str) or (version != "auto" and not VERSION_RX.match(version)):
        _err(path, "version must be \"auto\" or a version starting with a digit (letters, digits, . + ~), "
                   "not %r" % (version,))
    out["version"] = version
    main = pkg.get("main")
    if main is not None and (not isinstance(main, str) or not MAIN_RX.match(main) or ".." in main.split("/")):
        _err(path, "main must be a relative path of a file in the repo, not %r" % (main,))
    out["main"] = main
    keys = doc.get("hotkey", [])
    if not isinstance(keys, list) or not all(isinstance(h, dict) for h in keys):
        _err(path, "hotkey must be an array of tables ([[hotkey]])")
    out["hotkeys"] = []
    for i, h in enumerate(keys, 1):
        extra = sorted(set(h) - HOTKEY_KEYS)
        if extra:
            _err(path, "unknown key(s) in hotkey %d: %s" % (i, ", ".join(extra)))
        key = h.get("key")
        if not isinstance(key, str) or not KEY_RX.match(key):
            _err(path, "hotkey %d: key %r is not an accelerator like <Super>r" % (i, key))
        cmd = h.get("command")
        if not isinstance(cmd, str) or not COMMAND_RX.match(cmd):
            _err(path, "hotkey %d: command must be one line" % i)
        sn = h.get("startup_notify", False)
        if not isinstance(sn, bool):
            _err(path, "hotkey %d: startup_notify must be true or false" % i)
        out["hotkeys"].append({"package": name, "key": key, "command": cmd, "startup_notify": sn})
    seen = {}
    for h in out["hotkeys"]:
        if h["key"] in seen:
            _err(path, "hotkey %s is listed twice" % h["key"])
        seen[h["key"]] = h
    return out


def load(path, brand_check=None):
    try:
        with open(path, "rb") as f:
            return parse(f.read(), path, brand_check)
    except OSError as e:
        raise PackageTomlError("%s: %s" % (path, e.strerror or e))


def fragments(folder):
    """{script: text} of the maintainer script parts and triggers in FOLDER (packaging/): POSIX sh
    fragments without shebang (the builder adds it), valid for `sh -n`, plus optional `triggers`
    checked against deb-triggers(5)."""
    out = {}
    if not os.path.isdir(folder):
        return out
    for n in SCRIPTS:
        p = os.path.join(folder, n)
        if not os.path.exists(p):
            continue
        if os.path.islink(p) or not os.path.isfile(p):
            raise PackageTomlError("%s: must be a regular file" % p)
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if text.startswith("#!"):
            raise PackageTomlError("%s: a fragment has no #! line (the pipeline writes the script around it)" % p)
        if n == "triggers":
            for lineno, line in enumerate(text.splitlines(), 1):
                body = line.split("#", 1)[0].strip()
                if not body:
                    continue
                parts = body.split()
                if len(parts) != 2 or parts[0] not in TRIGGER_DIRECTIVES:
                    raise PackageTomlError("%s: line %d: invalid dpkg trigger directive %r" % (p, lineno, body))
            out[n] = text
            continue
        r = subprocess.run(["sh", "-n", p], capture_output=True, text=True)
        if r.returncode != 0:
            raise PackageTomlError("%s: %s" % (p, r.stderr.strip()))
        out[n] = text
    cp_path = os.path.join(folder, "copyright")
    if os.path.lexists(cp_path):
        if os.path.islink(cp_path) or not os.path.isfile(cp_path):
            raise PackageTomlError("%s: must be a regular file" % cp_path)
        with open(cp_path, encoding="utf-8", errors="replace") as f:
            if not f.read().startswith("Format:"):
                raise PackageTomlError("%s: must start with DEP-5 Format: header" % cp_path)
    extra = sorted(set(os.listdir(folder)) - set(SCRIPTS) - {"package.toml", "copyright"})
    if extra:
        raise PackageTomlError("%s: unknown file(s): %s" % (folder, ", ".join(extra)))
    return out


def base_version(src, name, version="auto", main=None):
    """The upstream part of the version: the explicit one, else (auto) the VERSION file at the repo
    root, else a module-level `__version__ = "..."` in the file `main` names (a module-level
    `VERSION = "..."` is read too), else "0". A `main` that is missing or has neither is an error."""
    if version != "auto":
        return version
    vf = os.path.join(src, "VERSION")
    if os.path.isfile(vf):
        with open(vf, encoding="utf-8", errors="replace") as f:
            v = f.read().strip()
        if not VERSION_RX.match(v):
            raise PackageTomlError("%s: %r is not a version" % (vf, v))
        return v
    if not main:
        return "0"
    p = os.path.join(src, main)
    if not os.path.isfile(p):
        raise PackageTomlError("%s: main %s is not in the export" % (name, main))
    with open(p, encoding="utf-8", errors="replace") as f:
        text = f.read()
    m = VERSION_ASSIGN.search(text)
    if not m:
        raise PackageTomlError("%s: main %s has no module-level __version__ = \"...\"" % (name, main))
    if not VERSION_RX.match(m.group(1)):
        raise PackageTomlError("%s: version %r in %s is not a version" % (name, m.group(1), main))
    return m.group(1)
