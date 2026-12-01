#!/usr/bin/python3 -I
"""nfua-sysprop's root service: the one place where System Properties changes root-owned files.

Bus-activated as root on the system bus (io.github.nfuaos.SysProp1 only: the old name is retired), started by dbus-daemon when
the window calls it, gone again after 60 s without calls. Nothing resident.

Every call is decided by polkit for the caller (administrator prompt):
  io.github.nfuaos.sysprop.read              GetBootEntries, PreviewBootSettings, ListBackups (no prompt)
  io.github.nfuaos.sysprop.system-env        /etc/environment (safe data-only names)     (password, kept 5 min)
  io.github.nfuaos.sysprop.system-env-risky  /etc/environment (other names or risky edits) (password every time)
  io.github.nfuaos.sysprop.boot              /etc/default/grub + update-grub           (password every time)
  io.github.nfuaos.sysprop.hostname          /etc/hostname + /etc/hosts, at the restart (password every time)
  io.github.nfuaos.sysprop.hostname-tidy     drop the old name from /etc/hosts after the restart (kept 5 min)
  io.github.nfuaos.sysprop.restore           put a backup back                         (password every time)
  io.github.nfuaos.sysprop.probe             run os-prober (it mounts other systems read-only) (password, kept 5 min)
A change is also refused when the calling process or one of its parents runs with an agent
marker variable in its environment: an automation session may read, never change.

Requests are typed D-Bus values; every field is checked here, files are written atomically after
a backup, and a change is refused when the file differs from the one the window showed (base
SHA-256). update-grub runs with a fixed environment and no shell. The installed copy lives in
/usr/local/libexec/nfua-sysprop/ (root-owned); root never runs the copy in the user's folder.
Standard library + Gio only, so it runs as `python3 -I`. The window imports this file for the
shared rules (names, values, risky names, GRUB parsing).
"""

import difflib
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

VERSION = "1.2"          # 1.2: GetMitigations, SetMitigations (60-nfua-mitigations.cfg)
BUS_NAME = "io.github.nfuaos.SysProp1"
OBJ = "/io/github/nfuaos/SysProp1"
IFACE = "io.github.nfuaos.SysProp1"
ERR = "io.github.nfuaos.SysProp1.Error."
A = "io.github.nfuaos.sysprop."
ACTION_READ = A + "read"
ACTION_ENV = A + "system-env"
ACTION_ENV_RISKY = A + "system-env-risky"
ACTION_BOOT = A + "boot"
ACTION_HOST = A + "hostname"
ACTION_TIDY = A + "hostname-tidy"
ACTION_RESTORE = A + "restore"
ACTION_PROBE = A + "probe"
ACTION_MITIGATIONS = A + "mitigations"
IDLE_SECONDS = 60
MAX_CALLS = 16           # calls in flight at once (one thread each); more get ...Error.Busy at once (audit H5)
MAX_DEPTH = 128          # parents agent_in_tree reads; a deeper chain is refused (fail closed)
KEEP_BACKUPS = 30
MAX_LOG_BYTES = 1024 * 1024
PREAUTH_LOG_INTERVAL = 5.0
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}

XML = """
<node>
 <interface name="%s">
  <method name="GetBootEntries"><arg type="s" name="state" direction="out"/></method>
  <method name="PreviewBootSettings"><arg type="a{sv}" name="request" direction="in"/>
   <arg type="s" name="diff" direction="out"/></method>
  <method name="SetBootSettings"><arg type="a{sv}" name="request" direction="in"/>
   <arg type="s" name="result" direction="out"/></method>
  <method name="SetSystemEnvironment"><arg type="a{ss}" name="set" direction="in"/>
   <arg type="as" name="remove" direction="in"/><arg type="as" name="confirmed" direction="in"/>
   <arg type="s" name="base" direction="in"/><arg type="s" name="backup" direction="out"/></method>
  <method name="SetComputerName"><arg type="s" name="name" direction="in"/><arg type="s" name="base" direction="in"/>
   <arg type="s" name="result" direction="out"/></method>
  <method name="TidyHosts"><arg type="b" name="changed" direction="out"/></method>
  <method name="ProbeOtherSystems"><arg type="s" name="found" direction="out"/></method>
  <method name="ListBackups"><arg type="s" name="backups" direction="out"/></method>
  <method name="RestoreBackup"><arg type="s" name="kind" direction="in"/><arg type="s" name="name" direction="in"/>
   <arg type="s" name="backup" direction="out"/></method>
  <method name="GetMitigations"><arg type="s" name="state" direction="out"/></method>
  <method name="SetMitigations"><arg type="b" name="enabled" direction="in"/><arg type="s" name="base" direction="in"/>
   <arg type="s" name="result" direction="out"/></method>
  <signal name="Changed"><arg type="s" name="what"/></signal>
 </interface>
</node>
"""

def _load_automation():
    """Agent-session marker prefixes (pure stdlib, from automation.txt; fail closed if absent)."""
    cands = [
        os.path.join(os.path.dirname(os.path.realpath(__file__)), "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/share/nfua/automation.txt",
    ]
    if os.geteuid() != 0:
        env_dir = os.environ.get("NFUA_COMMON")
        if env_dir:
            cands.insert(0, os.path.join(env_dir, "nfua_common", "data", "automation.txt"))
        for p in sys.path:
            if p:
                cands.append(os.path.join(p, "nfua_common", "data", "automation.txt"))
        here = os.path.dirname(os.path.realpath(__file__))
        apps_dir = os.path.normpath(os.path.join(here, "..", ".."))
        for sub in ("nfua-common", "nfua-common-dev"):
            cands.append(os.path.join(apps_dir, sub, "nfua_common", "data", "automation.txt"))
    for p in cands:
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                prefixes = []
                for line in f:
                    parts = line.split("#", 1)[0].split()
                    if len(parts) >= 2 and parts[0] == "prefix":
                        prefixes.append(parts[1].encode("ascii"))
                if prefixes:
                    return tuple(prefixes)
        except OSError:
            continue
    return ()


AGENT_ENV_BPREFIXES = _load_automation()
AGENT_WORDS = ("changes are refused from an automation session (process %s has agent marker "
               "variables); open System Properties from the Start menu, the Control Panel or the Run box "
               "(sysdm.cpl) to change something")

STATIC_ACTIONS = {
    "GetBootEntries": ACTION_READ, "PreviewBootSettings": ACTION_READ, "ListBackups": ACTION_READ,
    "GetMitigations": ACTION_READ,
    "SetBootSettings": ACTION_BOOT, "SetComputerName": ACTION_HOST, "TidyHosts": ACTION_TIDY,
    "RestoreBackup": ACTION_RESTORE, "ProbeOtherSystems": ACTION_PROBE,
    "SetMitigations": ACTION_MITIGATIONS,
    # SetSystemEnvironment: ACTION_ENV or ACTION_ENV_RISKY, decided per request (Service._action)
}


class Invalid(Exception):
    """A request field that is not allowed (D-Bus error ...Error.Invalid)."""


class Changed(Exception):
    """The file changed since the window read it (D-Bus error ...Error.Changed)."""


class Failed(Exception):
    """A step failed (D-Bus error ...Error.Failed)."""


# --------------------------------------------------------------------------- shared rules
NAME_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
SAFE_ENV_NAMES = frozenset({
    "LANG", "TZ", "JAVA_HOME", "EDITOR", "VISUAL", "PAGER", "TERM", "COLORTERM", "NO_COLOR",
})
SAFE_LC_RE = re.compile(r"\ALC_[A-Z0-9_]+\Z")
SESSION_NAMES = ("DISPLAY", "XAUTHORITY", "HOME", "USER", "LOGNAME", "SHELL", "PWD", "SESSION_MANAGER")
SESSION_PREFIXES = ("DBUS_", "XDG_")
# 'loader': names that make programs load or run extra code at start (a library, a module, a plugin
# folder, a start-up script). In /etc/environment they require red warning + typed confirmation,
# and only explicit safe data-only names (SAFE_ENV_NAMES / LC_*) may use the cached ACTION_ENV tier.
SCALE_NAMES = ("QT_SCREEN_SCALE_FACTORS", "QT_QPA_PLATFORMTHEME", "XCURSOR_THEME", "XCURSOR_SIZE")
LOADER_PREFIXES = ("LD_",)
LOADER_NAMES = (
    "LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT",                           # dynamic loader (also via the prefix)
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",          # Python modules, start-up file, .pth
    "BASH_ENV", "ENV",                                                      # script run by every non-interactive bash / sh
    "GTK_MODULES", "GTK3_MODULES", "GTK_PATH", "GIO_EXTRA_MODULES",         # GTK / GIO modules
    "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH",                        # Qt plugins
    "GCONV_PATH",                                                           # glibc charset modules
    "PERL5LIB", "PERLLIB", "PERL5OPT", "RUBYLIB", "RUBYOPT",                # Perl / Ruby modules and options
    "NODE_OPTIONS", "JAVA_TOOL_OPTIONS",                                    # --require / -javaagent
)
ESSENTIAL_PATH = ("/usr/bin", "/bin")
# root-owned system folders that may come before /usr/bin and /bin in the system PATH (the distribution's
# own order); any other folder there, a relative folder or an empty entry (= the current folder) puts a
# program of the folder's owner in front of every root sign-in's commands: red warning + typed name and a
# password every time (ACTION_ENV_RISKY), like the loader names
SYSTEM_PATH_DIRS = ("/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin")
SYSTEM_BAD = set("$\"'\\`")
MAX_VALUE = 8192


def is_session_name(name):
    return name in SESSION_NAMES or name.startswith(SESSION_PREFIXES)


def is_loader_name(name):
    return name in LOADER_NAMES or name.startswith(LOADER_PREFIXES)


def is_safe_env_name(name):
    """True only for explicit safe data-only variable names allowed on the cached system-env tier."""
    return isinstance(name, str) and (name in SAFE_ENV_NAMES or bool(SAFE_LC_RE.fullmatch(name)))


def path_prepends(value):
    """The folders of a system PATH that come before the system's own (/usr/bin and /bin) and are not
    root's standard folders (SYSTEM_PATH_DIRS), plus every relative folder and empty entry anywhere."""
    raw = value.split(":")
    parts = [p.rstrip("/") or "/" if p else "" for p in raw]
    first = min([parts.index(e) for e in ESSENTIAL_PATH if e in parts] or [len(parts)])
    out = [raw[i] for i, p in enumerate(parts) if i < first and p not in SYSTEM_PATH_DIRS]
    out += [raw[i] for i, p in enumerate(parts) if i >= first and not p.startswith("/")]
    return out


def risk(name, value=None, system=False):
    """Why a variable needs the red warning with a typed name: 'session', 'loader', 'path', or None.
    value None = the variable is removed (only removing PATH is risky). system: the value goes to
    /etc/environment (root sign-ins read it), where a PATH folder in front of the system's own
    (path_prepends) is risky too."""
    if value is None:
        return "path" if name == "PATH" else None
    if is_session_name(name):
        return "session"
    if is_loader_name(name):
        return "loader"
    if name == "PATH":
        parts = [p.rstrip("/") or "/" for p in value.split(":")]
        if not all(e in parts for e in ESSENTIAL_PATH):
            return "path"
        if system and path_prepends(value):
            return "path"
    return None


def check_name(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name) or len(name) > 255:
        raise Invalid("the variable name %r is not allowed: letters, digits and _ only, not starting with a digit"
                      % (str(name)[:40],))
    return name


def check_system_value(name, value):
    """A value /etc/environment can carry so that pam_env, systemd and a shell read it the same."""
    shown_name = str(name)[:40]
    if not isinstance(value, str):
        raise Invalid("the value of %s is not text" % shown_name)
    if len(value) > MAX_VALUE:
        raise Invalid("the value of %s is longer than %d characters" % (shown_name, MAX_VALUE))
    bad = sorted(set(c for c in value if c in SYSTEM_BAD or ord(c) < 32 or ord(c) == 127))
    if bad:
        shown = " ".join("newline" if c == "\n" else ("tab" if c == "\t" else
                                                       (c if ord(c) >= 32 else "\\x%02x" % ord(c))) for c in bad)
        raise Invalid("the value of %s has characters a system variable cannot hold (%s): the sign-in (pam_env) "
                      "and systemd would read them differently" % (shown_name, shown))
    return value


HOST_RE = re.compile(r"\A[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


def check_hostname(name):
    if not isinstance(name, str) or not HOST_RE.fullmatch(name) or name.isdigit():
        raise Invalid("the computer name %r is not allowed: 1 to 63 letters, digits and hyphens, not starting or "
                      "ending with a hyphen, not only digits" % (str(name)[:40],))
    return name


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    try:
        with open(path, "rb") as f:
            return sha256_bytes(f.read())
    except FileNotFoundError:
        return ""


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except FileNotFoundError:
        return ""


# --------------------------------------------------------------------------- /etc/environment
ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def unquote_simple(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def parse_environment(text):
    """/etc/environment as pam_env reads it: [(name, value, line index)] in file order."""
    out = []
    for i, line in enumerate(text.splitlines()):
        if line.lstrip().startswith("#"):
            continue
        m = ENV_LINE.match(line)
        if m:
            out.append((m.group(1), unquote_simple(m.group(2)), i))
    return out


def environment_values(text):
    vals = {}
    for name, value, _i in parse_environment(text):
        vals[name] = value
    return vals


def edit_environment(text, set_vars, remove):
    """New text of /etc/environment: changed lines replaced in place, new ones at the end, removed
    ones dropped, every other line (comments, blank lines, odd lines) kept as it was."""
    lines = text.splitlines()
    by_name = {}
    for name, _v, i in parse_environment(text):
        by_name.setdefault(name, []).append(i)
    drop = set()
    for name in remove:
        drop.update(by_name.get(name, []))
    for name, value in set_vars.items():
        new = '%s="%s"' % (name, value)
        idx = by_name.get(name)
        if idx:
            lines[idx[-1]] = new
            drop.update(idx[:-1])
        else:
            lines.append(new)
    out = [ln for i, ln in enumerate(lines) if i not in drop]
    return "\n".join(out) + "\n" if out else ""


# --------------------------------------------------------------------------- GRUB
GRUB_KEYS = ("GRUB_DEFAULT", "GRUB_TIMEOUT_STYLE", "GRUB_TIMEOUT", "GRUB_RECORDFAIL_TIMEOUT", "GRUB_DISABLE_OS_PROBER")
OSPROBER_ID = "osprober-"
NOT_OS_IDS = ("uefi-firmware",)
NOT_OS_CLASSES = ("memtest",)


def _strip_sh_comment(line):
    """Strip an unquoted shell # comment (only when preceded by start of line or whitespace)."""
    in_sq = in_dq = esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
            continue
        if not in_sq and ch == "\\":
            esc = True
            continue
        if not in_dq and ch == "'":
            in_sq = not in_sq
            continue
        if not in_sq and ch == '"':
            in_dq = not in_dq
            continue
        if not in_sq and not in_dq and ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def grub_words(s):
    clean = _strip_sh_comment(s or "")
    try:
        return shlex.split(clean, comments=False, posix=True)
    except ValueError:
        return clean.split()


def parse_grub_cfg(text):
    """The menu entries of a grub.cfg: [{title, id, classes, parents: [(title, id)], top, os}].
    top = the index among top-level items (menuentry or submenu) in file order (approximate when
    entries sit in conditional blocks; only index 0 is ever written)."""
    entries = []
    stack = []
    top = -1
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s == "}":
            if stack:
                stack.pop()
            continue
        m = re.match(r"^(menuentry|submenu)\s+(.*)\{\s*$", s)
        if m:
            words = grub_words(m.group(2))
            title = words[0] if words else ""
            ident, classes = "", []
            for i, w in enumerate(words[1:], 1):
                if w in ("$menuentry_id_option", "--id") and i + 1 < len(words):
                    ident = words[i + 1]
                elif w == "--class" and i + 1 < len(words):
                    classes.append(words[i + 1])
            inside = any(x[0] in ("menuentry", "function", "block") for x in stack)
            parents = [(x[1], x[2]) for x in stack if x[0] == "submenu"]
            if not inside and not parents:
                top += 1
            if m.group(1) == "menuentry" and not inside:
                os_entry = ident not in NOT_OS_IDS and not any(c in NOT_OS_CLASSES for c in classes) \
                    and title != "UEFI Firmware Settings" and not title.startswith("Memory test")
                entries.append({"title": title, "id": ident, "classes": classes, "parents": parents,
                                "top": top if not parents else None, "os": os_entry})
            stack.append((m.group(1), title, ident))
            continue
        if re.match(r"^function\s+\S+\s*\{\s*$", s):
            stack.append(("function", "", ""))
            continue
        if s.endswith("{"):
            stack.append(("block", "", ""))
    first = entries[0] if entries else None
    for e in entries:
        e["value"] = default_value(e, first)
        e["path"] = " > ".join([p[0] for p in e["parents"]] + [e["title"]])
    return entries


def default_value(entry, first):
    """What GRUB_DEFAULT gets for this entry: 0 for the first entry (the distribution's default),
    else id or title per menu level joined by '>' (ids survive a renamed disk)."""
    if entry is first and not entry["parents"] and entry["top"] == 0:
        return "0"
    parts = [(pid or pt) for pt, pid in entry["parents"]] + [entry["id"] or entry["title"]]
    return ">".join(parts)


def match_default(entries, value):
    """The entry GRUB_DEFAULT names, or None."""
    value = (value or "0").strip()
    if value.isdigit():
        n = int(value)
        for e in entries:
            if not e["parents"] and e["top"] == n:
                return e
        return None
    parts = value.split(">")
    for e in entries:
        levels = list(e["parents"]) + [(e["title"], e["id"])]
        if len(levels) != len(parts):
            continue
        if all(p == t or (i and p == i) for p, (t, i) in zip(parts, levels)):
            return e
    return None


def _is_regular(path):
    try:
        st = os.lstat(path)
        return (st.st_mode & 0o170000) == 0o100000
    except OSError:
        return False


def _is_link(path):
    try:
        return os.path.islink(path)
    except OSError:
        return False


def parse_default_grub(text):
    """KEY=VALUE lines of /etc/default/grub (sh syntax, unquoted), last one wins."""
    vals = {}
    for raw in text.splitlines():
        line = _strip_sh_comment(raw)
        m = re.match(r"^\s*(GRUB_[A-Z0-9_]+)=(.*)$", line)
        if not m:
            continue
        w = grub_words(m.group(2))
        vals[m.group(1)] = w[0] if w else ""
    return vals


def effective_default_grub(default_grub_path, grub_d_dir):
    """Parse /etc/default/grub then sorted /etc/default/grub.d/*.cfg (matching grub-mkconfig sourcing)."""
    vals = parse_default_grub(read_text(default_grub_path))
    if grub_d_dir and os.path.isdir(grub_d_dir):
        for f in sorted(glob.glob(os.path.join(grub_d_dir, "*.cfg"))):
            if os.path.isfile(f):
                vals.update(parse_default_grub(read_text(f)))
    return vals


MITIGATIONS_CFG_NAME = "60-nfua-mitigations.cfg"
MITIGATIONS_CFG_TEXT = (
    "# Managed by NFUA System Properties (CPU Security Mitigations)\n"
    'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT} mitigations=off"\n'
)


def _split_tokens(text):
    try:
        return shlex.split(text or "", comments=False)
    except ValueError:
        return (text or "").split()


def parse_mitigations_cmdline(text):
    """Return (enabled: bool, last_token: str|None) for a kernel cmdline string (last token wins)."""
    tok = None
    for part in _split_tokens(text):
        if part.startswith("mitigations="):
            tok = part
    val = tok.split("=", 1)[1].strip().lower() if tok else ""
    return val != "off", tok


def _expand_grub_vars(val, env):
    def repl(m):
        name = m.group(1) or m.group(2)
        return env.get(name, "")
    return re.sub(r"\$\{(GRUB_[A-Z0-9_]+)\}|\$(GRUB_[A-Z0-9_]+)\b", repl, val)


def source_grub_cmdlines(default_grub_path, grub_d_dir, exclude_path=None):
    """Source /etc/default/grub then sorted regular /etc/default/grub.d/*.cfg in shell order.
    Returns (combined_cmdline, per_file_effects) where per_file_effects tracks files that added mitigations=off.
    """
    env = {"GRUB_CMDLINE_LINUX": "", "GRUB_CMDLINE_LINUX_DEFAULT": ""}
    off_sources = []
    files = []
    if _is_regular(default_grub_path):
        files.append(default_grub_path)
    if os.path.isdir(grub_d_dir):
        for f in sorted(glob.glob(os.path.join(grub_d_dir, "*.cfg"))):
            if exclude_path and os.path.abspath(f) == os.path.abspath(exclude_path):
                continue
            if _is_regular(f):
                files.append(f)
    for fpath in files:
        vals = parse_default_grub(read_text(fpath))
        for key in ("GRUB_CMDLINE_LINUX", "GRUB_CMDLINE_LINUX_DEFAULT"):
            if key in vals:
                expanded = _expand_grub_vars(vals[key], env)
                env[key] = expanded
                if not parse_mitigations_cmdline(expanded)[0] and fpath not in off_sources:
                    off_sources.append(fpath)
    combined = " ".join(p for p in (env["GRUB_CMDLINE_LINUX"], env["GRUB_CMDLINE_LINUX_DEFAULT"]) if p.strip())
    return combined, off_sources


def read_vulnerabilities(vuln_dir):
    """Read /sys/devices/system/cpu/vulnerabilities/* -> (rows, counts)."""
    rows = []
    counts = {"total": 0, "mitigated": 0, "vulnerable": 0, "not_affected": 0, "unknown": 0}
    if not vuln_dir or not os.path.isdir(vuln_dir):
        return rows, counts
    for name in sorted(os.listdir(vuln_dir)):
        p = os.path.join(vuln_dir, name)
        if not _is_regular(p):
            continue
        txt = read_text(p).strip()
        low = txt.lower()
        if low.startswith("vulnerable"):
            st = "vulnerable"
        elif low.startswith("not affected"):
            st = "not_affected"
        elif low.startswith("mitigation:"):
            st = "mitigated"
        else:
            st = "unknown"
        counts["total"] += 1
        counts[st] += 1
        rows.append({"name": name, "status": txt, "state": st})
    return rows, counts


def grub_mitigations_state(default_grub_path, grub_d_dir, cfg_name=MITIGATIONS_CFG_NAME):
    """Inspect /etc/default/grub and regular /etc/default/grub.d/*.cfg in full shell sourcing order."""
    managed = os.path.join(grub_d_dir, cfg_name)
    managed_is_link = _is_link(managed)
    managed_exists = _is_regular(managed)
    combined_all, _ = source_grub_cmdlines(default_grub_path, grub_d_dir)
    next_on, _ = parse_mitigations_cmdline(combined_all)
    combined_no_managed, ext_sources = source_grub_cmdlines(default_grub_path, grub_d_dir, exclude_path=managed)
    ext_on, _ = parse_mitigations_cmdline(combined_no_managed)
    external_off = ext_sources if not ext_on else []
    managed_off = False
    if managed_exists:
        mvals = parse_default_grub(read_text(managed))
        managed_off = any(not parse_mitigations_cmdline(v)[0] for k, v in mvals.items()
                          if k in ("GRUB_CMDLINE_LINUX", "GRUB_CMDLINE_LINUX_DEFAULT"))
    return next_on, managed, managed_exists, managed_off, external_off, managed_is_link


def read_mitigations_state(paths):
    """Read-only inspection of Current Boot (/proc/cmdline + cpu vulnerabilities) vs Next Boot (GRUB)."""
    cmdline = read_text(paths.proc_cmdline).strip()
    current_on, current_tok = parse_mitigations_cmdline(cmdline)
    vulns, summary = read_vulnerabilities(paths.cpu_vulnerabilities)
    next_on, managed, managed_exists, managed_off, external_off, managed_is_link = grub_mitigations_state(
        paths.default_grub, paths.default_grub_d
    )
    base = "symlink" if managed_is_link else (sha256_file(managed) if managed_exists else "absent")
    return {
        "service": VERSION,
        "current_boot": current_on,
        "current_label": "On — Safe Default" if current_on else "Off — Max Performance",
        "cmdline": cmdline,
        "cmdline_token": current_tok,
        "next_boot": next_on,
        "next_label": "On — Safe Default" if next_on else "Off — Max Performance",
        "pending_reboot": current_on != next_on,
        "managed_file": managed,
        "managed_exists": managed_exists,
        "managed_is_link": managed_is_link,
        "managed_off": managed_off,
        "external_off": external_off,
        "vulnerabilities": vulns,
        "summary": summary,
        "base": base,
    }


def grub_quote(value):
    if re.fullmatch(r"[0-9]+", value) or value in ("menu", "hidden", "countdown", "saved", "true", "false"):
        return value
    return "'%s'" % value


def check_grub_title_value(value):
    if not value or any(c in value for c in "'\"$\\`\n") or len(value) > 512:
        raise Invalid("this menu entry cannot be written as the default (its name has a quote, $ or \\ in it)")
    return value


RECORDFAIL_COMMENT = "# Time to display recovery options when needed"
OSPROBER_COMMENT = "# Show other operating systems at startup (os-prober)"
FORCED_MENU = re.compile(r'if \[ "\$\{timeout\}" = 0 \]; then\s*\n\s*set timeout=(\d+)')


def edit_default_grub(text, values):
    """New /etc/default/grub with the GRUB_* keys in `values` set (None = removed), every other
    line as it was. A missing key goes after GRUB_TIMEOUT (or at the end)."""
    lines = text.splitlines()
    out, seen = [], set()
    for line in lines:
        m = re.match(r"^\s*(GRUB_[A-Z0-9_]+)=", line)
        if m and m.group(1) in values:
            k = m.group(1)
            if k in seen or values[k] is None:
                if values[k] is None and out and out[-1].startswith(RECORDFAIL_COMMENT):
                    out.pop()
                continue
            seen.add(k)
            out.append("%s=%s" % (k, grub_quote(values[k])))
            continue
        out.append(line)
    missing = [k for k in GRUB_KEYS if k in values and values[k] is not None and k not in seen]
    if missing:
        at = len(out)
        for i, line in enumerate(out):
            if re.match(r"^\s*GRUB_TIMEOUT=", line):
                at = i + 1
        add = []
        for k in missing:
            if k == "GRUB_RECORDFAIL_TIMEOUT":
                add.append(RECORDFAIL_COMMENT + " (System Properties, nfua-sysprop)")
            if k == "GRUB_DISABLE_OS_PROBER":
                add.append(OSPROBER_COMMENT + " (System Properties, nfua-sysprop)")
            add.append("%s=%s" % (k, grub_quote(values[k])))
        out[at:at] = add
    return "\n".join(out) + "\n"


def boot_values(req, entries):
    """Checked request -> {GRUB_KEY: value or None}."""
    vals = {}
    if "default" in req:
        d = req["default"]
        if not isinstance(d, str):
            raise Invalid("default is not text")
        e = match_default(entries, d)
        if e is None or not e["os"]:
            raise Invalid("%r is not an operating system in the boot menu (/boot/grub/grub.cfg)" % (str(d)[:40],))
        if d != "0":
            for part in d.split(">"):
                check_grub_title_value(part)
        vals["GRUB_DEFAULT"] = d
    if "menu" in req or "timeout" in req:
        menu = bool(req.get("menu", True))
        t = req.get("timeout", 0)
        if not isinstance(t, int) or isinstance(t, bool) or not 0 <= t <= 999:
            raise Invalid("the time to display the list is 0 to 999 seconds")
        if menu:
            vals["GRUB_TIMEOUT_STYLE"] = "menu"
            vals["GRUB_TIMEOUT"] = str(t)
        else:
            vals["GRUB_TIMEOUT_STYLE"] = "hidden"
            vals["GRUB_TIMEOUT"] = "0"
    if "recordfail_timeout" in req:
        r = req["recordfail_timeout"]
        if not isinstance(r, int) or isinstance(r, bool) or not -1 <= r <= 999:
            raise Invalid("the time to display recovery options is 0 to 999 seconds (-1 = Ubuntu's default)")
        vals["GRUB_RECORDFAIL_TIMEOUT"] = None if r < 0 else str(r)
    if "os_prober" in req:
        o = req["os_prober"]
        if not isinstance(o, bool):
            raise Invalid("os_prober is true or false")
        vals["GRUB_DISABLE_OS_PROBER"] = "false" if o else "true"
    if not vals:
        raise Invalid("nothing to change")
    return vals


def unified(old, new, name):
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a" + name, "b" + name))


def os_prober_on(value, cfg):
    """Does update-grub run os-prober with this GRUB_DISABLE_OS_PROBER? Ubuntu: unset = "auto"
    (grub-mkconfig's default); "true" = no; "auto" = only while the current menu already has
    os-prober entries (kept on over upgrades); anything else ("false") = yes."""
    v = (value or "auto").strip() or "auto"
    if v == "true":
        return False
    if v == "auto":
        return OSPROBER_ID in (cfg or "")
    return True


def os_prober_entries(entries):
    """The boot menu items os-prober made (Ubuntu's 30_os-prober gives them ids osprober-...)."""
    return [e for e in entries if (e["id"] or "").startswith(OSPROBER_ID) or
            any((pid or "").startswith(OSPROBER_ID) for _t, pid in e["parents"])]


def parse_os_prober(text):
    """os-prober's lines: DEVICE:LONG NAME:SHORT NAME:TYPE (DEVICE may hold @/path for EFI loaders)."""
    out = []
    for line in (text or "").splitlines():
        parts = line.strip().split(":")
        if len(parts) < 4 or not parts[0].startswith("/dev/"):
            continue
        dev, long_name, short, kind = parts[0], parts[1], parts[2], ":".join(parts[3:])
        loader = ""
        if "@" in dev:
            dev, loader = dev.split("@", 1)
        out.append({"device": dev, "loader": loader, "name": long_name or short, "short": short, "kind": kind})
    return out


# --------------------------------------------------------------------------- /etc/hosts
def hosts_with_name(text, new, keep, replace=""):
    """/etc/hosts with the 127.0.1.1 line naming `new` first, then the names in `keep` (the running
    name until the restart); the name being replaced (`replace`, and replace.<domain>) leaves the
    line, other aliases stay; everything else as it was. No 127.0.1.1 line: one is added after
    the localhost lines."""
    names = [new] + [k for k in keep if k and k != new]
    gone = replace if replace and replace not in names else ""

    def stays(x):
        return x not in names and not (gone and (x == gone or x.startswith(gone + ".")))
    done = False
    out = []
    for line in text.splitlines():
        body = line.split("#", 1)[0].split()
        if body and body[0] == "127.0.1.1":
            if done:
                continue
            out.append("127.0.1.1\t" + " ".join(names + [x for x in body[1:] if stays(x)]))
            done = True
            continue
        out.append(line)
    if not done:
        at = len(out)
        for i, line in enumerate(out):
            body = line.split("#", 1)[0].split()
            if body and body[0] in ("127.0.0.1", "::1") and "localhost" in body[1:]:
                at = i + 1
                break
        out.insert(at, "127.0.1.1\t" + " ".join(names))
    return "\n".join(out) + "\n"


def hosts_without(text, name):
    """/etc/hosts without `name` (and name.<domain>) on the 127.0.1.1 line; the line keeps at least one name."""
    out, changed = [], False
    for line in text.splitlines():
        body = line.split("#", 1)[0].split()
        if body and body[0] == "127.0.1.1":
            rest = [x for x in body[1:] if x != name and not x.startswith(name + ".")]
            if rest and len(rest) < len(body) - 1:
                out.append("127.0.1.1\t" + " ".join(rest))
                changed = True
                continue
        out.append(line)
    return ("\n".join(out) + "\n", changed)


def hosts_names(text):
    for line in text.splitlines():
        body = line.split("#", 1)[0].split()
        if body and body[0] == "127.0.1.1":
            return body[1:]
    return []


# --------------------------------------------------------------------------- paths
class Paths:
    """Where the files live. The installed service always uses the defaults; tests build the same
    layout under a throwaway folder (Paths.under(root)) with a stand-in update-grub."""

    def __init__(self, environment="/etc/environment", default_grub="/etc/default/grub",
                 default_grub_d="/etc/default/grub.d", grub_cfg="/boot/grub/grub.cfg", grubenv="/boot/grub/grubenv",
                 hostname="/etc/hostname", hosts="/etc/hosts", kernel_hostname="/proc/sys/kernel/hostname",
                 boot_id="/proc/sys/kernel/random/boot_id", proc_cmdline="/proc/cmdline",
                 cpu_vulnerabilities="/sys/devices/system/cpu/vulnerabilities",
                 state_dir="/var/lib/nfua-sysprop", mitigations_backups="/var/backups/nfua-sysprop",
                 update_grub="/usr/sbin/update-grub", os_prober="/usr/bin/os-prober"):
        self.environment = environment
        self.default_grub = default_grub
        self.default_grub_d = default_grub_d
        self.grub_cfg = grub_cfg
        self.grubenv = grubenv
        self.hostname = hostname
        self.hosts = hosts
        self.kernel_hostname = kernel_hostname
        self.boot_id = boot_id
        self.proc_cmdline = proc_cmdline
        self.cpu_vulnerabilities = cpu_vulnerabilities
        self.state_dir = state_dir
        self.mitigations_backups = mitigations_backups
        self.update_grub = update_grub
        self.os_prober = os_prober

    @classmethod
    def under(cls, root, update_grub):
        j = lambda p: os.path.join(root, p.lstrip("/"))          # noqa: E731
        d = cls()
        return cls(**{k: (j(v) if k != "update_grub" else update_grub) for k, v in vars(d).items()})

    @property
    def mitigations_cfg(self):
        return os.path.join(self.default_grub_d, MITIGATIONS_CFG_NAME)

    @property
    def backups(self):
        return os.path.join(self.state_dir, "backups")

    @property
    def log_file(self):
        return os.path.join(self.state_dir, "changes.log")

    @property
    def hostname_journal(self):
        return os.path.join(self.state_dir, "hostname.json")


def run_cmd(argv, timeout=600):
    p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=ENV,
                       timeout=timeout, close_fds=True)
    return p.returncode, p.stdout, p.stderr


# --------------------------------------------------------------------------- the logic
class SysProp:
    def __init__(self, paths=None, runner=run_cmd):
        self.paths = paths or Paths()
        self.runner = runner
        self.lock = threading.Lock()

    # ---- files
    def write_atomic(self, path, data, mode=None):
        """Same folder temp file, fsync, rename; owner / mode of the file it replaces (never follows symlinks)."""
        d = os.path.dirname(path)
        try:
            st = os.lstat(path)
            if (st.st_mode & 0o170000) == 0o120000:
                raise Invalid("refusing symlink target %s" % path)
            mode = st.st_mode & 0o7777 if mode is None else mode
            owner = (st.st_uid, st.st_gid)
        except FileNotFoundError:
            mode = 0o644 if mode is None else mode
            owner = (0, 0) if os.geteuid() == 0 else None
        fd, tmp = tempfile.mkstemp(prefix=".nfua-sysprop-", dir=d)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, mode)
            if owner and os.geteuid() == 0:
                os.chown(tmp, *owner)
            os.rename(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        try:
            dfd = os.open(d, os.O_DIRECTORY)
            os.fsync(dfd)
            os.close(dfd)
        except OSError:
            pass

    def backup(self, kind, files):
        """Copies of `files` in backups/<kind>/<time>/ (folder 0700); the oldest beyond KEEP_BACKUPS go."""
        base = os.path.join(self.paths.backups, kind)
        os.makedirs(base, mode=0o700, exist_ok=True)
        os.chmod(self.paths.backups, 0o700)
        stamp = time.strftime("%Y-%m-%dT%H-%M-%S")
        name, n = stamp, 1
        while os.path.exists(os.path.join(base, name)):
            n += 1
            name = "%s-%d" % (stamp, n)
        dest = os.path.join(base, name)
        os.mkdir(dest, 0o700)
        manifest = {}
        for label, path in files:
            if os.path.exists(path):
                shutil.copy2(path, os.path.join(dest, label))
                manifest[label] = path
        with open(os.path.join(dest, "manifest.json"), "w") as f:
            json.dump({"kind": kind, "time": time.time(), "files": manifest}, f)
        olds = sorted(x for x in os.listdir(base) if os.path.isdir(os.path.join(base, x)))
        for x in olds[:-KEEP_BACKUPS]:
            shutil.rmtree(os.path.join(base, x), ignore_errors=True)
        return "%s/%s" % (kind, name)

    def check_base(self, path, base, what):
        if not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{64}|", base):
            raise Invalid("base is not a SHA-256")
        now = sha256_file(path)
        if now != base:
            raise Changed("%s changed since the window read it: open the dialog again" % what)

    # ---- reads
    def kernel_hostname(self):
        return read_text(self.paths.kernel_hostname).strip()

    def boot_id(self):
        return read_text(self.paths.boot_id).strip()

    def boot_state(self):
        cfg = read_text(self.paths.grub_cfg)
        dflt = read_text(self.paths.default_grub)
        entries = parse_grub_cfg(cfg)
        vals = parse_default_grub(dflt)
        overrides = {}
        for f in sorted(glob.glob(os.path.join(self.paths.default_grub_d, "*.cfg"))):
            for k in parse_default_grub(read_text(f)):
                if k in GRUB_KEYS:
                    overrides[k] = f
        env = {}
        for line in read_text(self.paths.grubenv).splitlines():
            if line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k in ("saved_entry", "next_entry", "recordfail", "prev_saved_entry"):
                env[k] = v
        cur = match_default(entries, vals.get("GRUB_DEFAULT", "0"))
        forced = FORCED_MENU.search(cfg)
        probed = os_prober_entries(entries)
        osp = {"setting": vals.get("GRUB_DISABLE_OS_PROBER"), "on": os_prober_on(vals.get("GRUB_DISABLE_OS_PROBER"), cfg),
               "installed": os.access(self.paths.os_prober, os.X_OK),
               "in_menu": [e["path"] for e in probed if e["os"]]}
        return {"service": VERSION, "entries": entries, "os_prober": osp,
                "menu_forced": bool(forced), "forced_timeout": int(forced.group(1)) if forced else None,
                "values": {k: vals.get(k) for k in GRUB_KEYS}, "overrides": overrides, "grubenv": env,
                "default_entry": cur["value"] if cur else None,
                "grub_cfg_read": bool(cfg), "base": sha256_file(self.paths.default_grub),
                "grub_cfg_sha": sha256_bytes(cfg.encode("utf-8", "surrogateescape")) if cfg else ""}

    def preview_boot(self, req):
        req = dict(req)
        req.pop("base", None)
        cfg = read_text(self.paths.grub_cfg)
        entries = parse_grub_cfg(cfg)
        vals = boot_values(req, entries)
        old = read_text(self.paths.default_grub)
        return unified(old, edit_default_grub(old, vals), "/etc/default/grub")

    # ---- boot
    def set_boot(self, req):
        with self.lock:
            req = dict(req)
            base = req.pop("base", None)
            if base is None:
                raise Invalid("base is missing")
            self.check_base(self.paths.default_grub, base, "/etc/default/grub")
            old_cfg = read_text(self.paths.grub_cfg)
            before = parse_grub_cfg(old_cfg)
            vals = boot_values(req, before)
            old = read_text(self.paths.default_grub)
            new = edit_default_grub(old, vals)
            if new == old:
                return {"changed": False, "backup": None, "diff": "", "output": "", "entries_before":
                        [e["path"] for e in before if e["os"]], "entries_after": [e["path"] for e in before if e["os"]]}
            bk = self.backup("boot", [("grub", self.paths.default_grub), ("grub.cfg", self.paths.grub_cfg)])
            self.write_atomic(self.paths.default_grub, new)
            ok, out = self._update_grub()
            why = ""
            after = []
            if ok:
                cfg = read_text(self.paths.grub_cfg)
                after = parse_grub_cfg(cfg)
                why = self._verify_boot(cfg, after, vals)
            if not ok or why:
                self._roll_back_boot(bk, old)
                raise Failed("update-grub %s; /etc/default/grub and the boot menu were put back as they were "
                             "(backup %s)\n%s" % (why or "failed", bk, out[-2000:]))
            return {"changed": True, "backup": bk, "diff": unified(old, new, "/etc/default/grub"), "output": out[-4000:],
                    "entries_before": [e["path"] for e in before if e["os"]],
                    "entries_after": [e["path"] for e in after if e["os"]]}

    def _update_grub(self):
        try:
            rc, out, err = self.runner([self.paths.update_grub], 600)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, "could not run update-grub: %s" % e
        return rc == 0, (out or "") + (err or "")

    def _verify_boot(self, cfg, entries, vals):
        if not any(e["os"] for e in entries):
            return "made a boot menu without any operating system"
        d = vals.get("GRUB_DEFAULT")
        if d is not None:
            if 'set default="%s"' % d not in cfg:
                return "did not write the new default into the boot menu"
            if match_default(entries, d) is None:
                return "made a boot menu in which the new default does not exist"
        t = vals.get("GRUB_TIMEOUT")
        if t is not None and vals.get("GRUB_TIMEOUT_STYLE") == "menu" and "set timeout=%s" % t not in cfg:
            return "did not write the new time into the boot menu"
        r = vals.get("GRUB_RECORDFAIL_TIMEOUT")
        if r is not None and "set timeout=%s" % r not in cfg:
            return "did not write the recovery time into the boot menu"
        if vals.get("GRUB_DISABLE_OS_PROBER") == "true" and os_prober_entries(entries):
            return "still put the other operating systems into the boot menu"
        return ""

    # ---- os-prober
    def probe_other_systems(self):
        """Runs os-prober (read-only mounts of the other partitions) and returns what it found."""
        if not os.access(self.paths.os_prober, os.X_OK):
            raise Invalid("os-prober is not installed (package os-prober)")
        try:
            rc, out, err = self.runner([self.paths.os_prober], 600)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Failed("could not run os-prober: %s" % e)
        if rc != 0 and not out.strip():
            raise Failed("os-prober failed (exit %d)\n%s" % (rc, (err or "")[-2000:]))
        return parse_os_prober(out)

    def _roll_back_boot(self, bk, old_default):
        folder = os.path.join(self.paths.backups, bk)
        self.write_atomic(self.paths.default_grub, old_default)
        saved = os.path.join(folder, "grub.cfg")
        if os.path.exists(saved):
            with open(saved, "rb") as f:
                self.write_atomic(self.paths.grub_cfg, f.read())

    # ---- CPU security mitigations (60-nfua-mitigations.cfg)
    def mitigations_state(self):
        return read_mitigations_state(self.paths)

    def _backup_mitigations(self, managed_file, enabled):
        root = self.paths.mitigations_backups
        os.makedirs(root, mode=0o700, exist_ok=True)
        os.chmod(root, 0o700)
        stamp = "mitigations-" + time.strftime("%Y%m%d-%H%M%S")
        dest = os.path.join(root, stamp)
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = "%s-%d" % (os.path.join(root, stamp), n)
        stage = tempfile.mkdtemp(prefix=".tmp-mit-", dir=root)
        try:
            existed = _is_regular(managed_file)
            info = {"time": time.time(), "target": managed_file, "existed": existed, "enabled": enabled}
            self.write_atomic(os.path.join(stage, "manifest.json"), json.dumps(info, indent=1) + "\n", mode=0o600)
            if existed:
                with open(managed_file, "rb") as f:
                    self.write_atomic(os.path.join(stage, MITIGATIONS_CFG_NAME), f.read(), mode=0o600)
            if _is_regular(self.paths.grub_cfg):
                with open(self.paths.grub_cfg, "rb") as f:
                    self.write_atomic(os.path.join(stage, "grub.cfg"), f.read(), mode=0o600)
            os.rename(stage, dest)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        names = sorted(d for d in os.listdir(root) if d.startswith("mitigations-") and not d.startswith("."))
        for old in names[:-KEEP_BACKUPS]:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)
        return dest

    def _rollback_mitigations(self, bk_dir, managed_file, old_cfg_bytes):
        if old_cfg_bytes is None:
            try:
                os.unlink(managed_file)
            except FileNotFoundError:
                pass
        else:
            os.makedirs(os.path.dirname(managed_file), mode=0o755, exist_ok=True)
            self.write_atomic(managed_file, old_cfg_bytes, mode=0o644)
        saved = os.path.join(bk_dir, "grub.cfg")
        if _is_regular(saved):
            with open(saved, "rb") as f:
                self.write_atomic(self.paths.grub_cfg, f.read())
        else:
            try:
                os.unlink(self.paths.grub_cfg)
            except FileNotFoundError:
                pass
            if _is_regular(self.paths.default_grub):
                self._update_grub()

    def _verify_mitigations_grub_cfg(self, cfg_text, expected_on):
        for raw in cfg_text.splitlines():
            s = raw.strip()
            if s.startswith(("linux\t", "linux ", "linuxefi\t", "linuxefi ", "linux16\t", "linux16 ")):
                if "recovery" in s and "single" in s:
                    continue
                actual_on, _ = parse_mitigations_cmdline(s)
                if actual_on != expected_on:
                    return "did not apply mitigations=%s into the generated boot menu" % ("on" if expected_on else "off")
                return ""
        return ""

    def set_mitigations(self, enabled, base):
        if not isinstance(enabled, bool):
            raise Invalid("enabled must be boolean")
        if not base or not isinstance(base, str):
            raise Invalid("base is missing")
        with self.lock:
            managed = self.paths.mitigations_cfg
            is_link = _is_link(managed)
            is_reg = _is_regular(managed)
            if is_link and not enabled:
                raise Invalid("%s must not be a symlink" % managed)
            if not is_link and os.path.lexists(managed) and not is_reg:
                raise Invalid("%s is not a regular file" % managed)
            cur_base = "symlink" if is_link else (sha256_file(managed) if is_reg else "absent")
            if base != cur_base:
                raise Changed("%s changed since it was read" % managed)
            old_bytes = None
            if is_reg:
                with open(managed, "rb") as f:
                    old_bytes = f.read()
            if enabled and not is_reg and not is_link:
                return {"changed": False, "backup": None, "output": "", "state": self.mitigations_state()}
            if (not enabled) and is_reg and old_bytes.decode("utf-8", "surrogateescape") == MITIGATIONS_CFG_TEXT:
                os.chmod(managed, 0o644)
                if os.geteuid() == 0:
                    os.chown(managed, 0, 0)
                return {"changed": False, "backup": None, "output": "", "state": self.mitigations_state()}
            bk_dir = self._backup_mitigations(managed, enabled)
            if enabled:
                try:
                    os.unlink(managed)
                except FileNotFoundError:
                    pass
            else:
                os.makedirs(self.paths.default_grub_d, mode=0o755, exist_ok=True)
                self.write_atomic(managed, MITIGATIONS_CFG_TEXT, mode=0o644)
            ok, out = self._update_grub()
            why = ""
            if ok:
                cfg = read_text(self.paths.grub_cfg)
                after = parse_grub_cfg(cfg)
                if not any(e["os"] for e in after):
                    why = "made a boot menu without any operating system"
                else:
                    expected_on, *_ = grub_mitigations_state(self.paths.default_grub, self.paths.default_grub_d)
                    why = self._verify_mitigations_grub_cfg(cfg, expected_on)
            if not ok or why:
                self._rollback_mitigations(bk_dir, managed, old_bytes)
                raise Failed("update-grub %s; %s and the boot menu were put back as they were (backup %s)\n%s"
                             % (why or "failed", managed, bk_dir, out[-2000:]))
            return {"changed": True, "backup": bk_dir, "output": out[-4000:], "state": self.mitigations_state()}

    # ---- /etc/environment
    def env_risks(self, set_vars, remove):
        text = read_text(self.paths.environment)
        cur = environment_values(text)
        out = {}
        for name in remove:
            if name in cur:
                r = risk(name, None)
                if r:
                    out[name] = r
        for name, value in set_vars.items():
            r = risk(name, value, system=True)
            if r:
                out[name] = r
        return out

    def check_env_request(self, set_vars, remove, confirmed):
        if not isinstance(set_vars, dict) or not isinstance(remove, (list, tuple)):
            raise Invalid("bad request")
        if len(set_vars) + len(remove) > 200:
            raise Invalid("too many variables in one change")
        for name, value in set_vars.items():
            check_name(name)
            check_system_value(name, value)
        for name in remove:
            check_name(name)
            if name in set_vars:
                raise Invalid("%s is both set and removed" % name)
        risky = self.env_risks(set_vars, remove)
        missing = sorted(n for n in risky if n not in confirmed)
        if missing:
            raise Invalid("%s needs the typed confirmation in the window (%s)"
                          % (", ".join(missing), ", ".join(risky[n] for n in missing)))
        return risky

    def env_action(self, set_vars, remove, confirmed):
        """Validate SetSystemEnvironment and pick cached ACTION_ENV only when every variable is allow-listed."""
        risky = self.check_env_request(set_vars, remove, confirmed)
        if risky or any(not is_safe_env_name(n) for n in set_vars) or any(not is_safe_env_name(n) for n in remove):
            return ACTION_ENV_RISKY
        return ACTION_ENV

    def set_system_env(self, set_vars, remove, confirmed, base):
        with self.lock:
            set_vars = dict(set_vars)
            remove = list(remove)
            self.check_env_request(set_vars, remove, list(confirmed))
            self.check_base(self.paths.environment, base, "/etc/environment")
            old = read_text(self.paths.environment)
            new = edit_environment(old, set_vars, remove)
            if new == old:
                return ""
            bk = self.backup("environment", [("environment", self.paths.environment)])
            self.write_atomic(self.paths.environment, new, mode=None if os.path.exists(self.paths.environment) else 0o644)
            return bk

    # ---- computer name
    def host_base(self):
        return sha256_bytes((sha256_file(self.paths.hostname) + sha256_file(self.paths.hosts)).encode())

    def set_computer_name(self, name, base):
        with self.lock:
            check_hostname(name)
            if base != self.host_base():
                raise Changed("/etc/hostname or /etc/hosts changed since the window read them: open the dialog again")
            kernel = self.kernel_hostname()
            static = read_text(self.paths.hostname).strip()
            old_hosts = read_text(self.paths.hosts)
            keep = [kernel] if kernel and kernel != name else []
            new_hosts = hosts_with_name(old_hosts, name, keep, replace=static)
            if static == name and new_hosts == old_hosts:
                return {"changed": False, "backup": None, "pending": kernel != name}
            bk = self.backup("hostname", [("hostname", self.paths.hostname), ("hosts", self.paths.hosts)])
            self.write_atomic(self.paths.hostname, name + "\n")
            self.write_atomic(self.paths.hosts, new_hosts)
            journal = {"old": kernel, "new": name, "previous_static": static, "boot_id": self.boot_id(),
                       "time": time.time(), "backup": bk}
            os.makedirs(self.paths.state_dir, mode=0o755, exist_ok=True)
            if kernel and kernel != name:
                self.write_atomic(self.paths.hostname_journal, json.dumps(journal, indent=1) + "\n", mode=0o644)
            else:
                try:
                    os.unlink(self.paths.hostname_journal)
                except FileNotFoundError:
                    pass
            return {"changed": True, "backup": bk, "pending": kernel != name, "old": kernel, "new": name}

    def tidy_hosts(self):
        """After the restart: the old name off the 127.0.1.1 line (only the name the rename kept)."""
        with self.lock:
            try:
                with open(self.paths.hostname_journal) as f:
                    j = json.load(f)
            except (OSError, ValueError):
                return False
            static = read_text(self.paths.hostname).strip()
            old = j.get("old") or ""
            if self.kernel_hostname() != static or not old or old == static:
                return False
            text = read_text(self.paths.hosts)
            new, changed = hosts_without(text, old)
            if changed:
                self.backup("hostname", [("hostname", self.paths.hostname), ("hosts", self.paths.hosts)])
                self.write_atomic(self.paths.hosts, new)
            j["tidied"] = time.time()
            self.write_atomic(self.paths.hostname_journal, json.dumps(j, indent=1) + "\n", mode=0o644)
            return changed

    # ---- backups
    KINDS = {"environment": ("environment",), "boot": ("grub", "grub.cfg"), "hostname": ("hostname", "hosts")}

    def list_backups(self):
        out = {}
        for kind in self.KINDS:
            base = os.path.join(self.paths.backups, kind)
            rows = []
            for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
                folder = os.path.join(base, name)
                try:
                    with open(os.path.join(folder, "manifest.json")) as f:
                        m = json.load(f)
                except (OSError, ValueError):
                    continue
                size = sum(os.path.getsize(os.path.join(folder, x)) for x in m.get("files", {})
                           if os.path.exists(os.path.join(folder, x)))
                rows.append({"name": name, "time": m.get("time"), "files": sorted(m.get("files", {}).values()),
                             "size": size})
            out[kind] = rows
        return out

    def restore_backup(self, kind, name):
        with self.lock:
            if kind not in self.KINDS:
                raise Invalid("no backups of kind %r" % (str(kind)[:40],))
            if not isinstance(name, str) or not re.fullmatch(r"[0-9T:-]+(?:-[0-9]+)?", name):
                raise Invalid("bad backup name")
            folder = os.path.join(self.paths.backups, kind, name)
            if not os.path.isdir(folder):
                raise Invalid("there is no backup %s/%s" % (kind, str(name)[:40]))
            targets = {"environment": self.paths.environment, "grub": self.paths.default_grub,
                       "grub.cfg": self.paths.grub_cfg, "hostname": self.paths.hostname, "hosts": self.paths.hosts}
            labels = [x for x in self.KINDS[kind] if os.path.exists(os.path.join(folder, x))]
            if not labels:
                raise Invalid("the backup %s/%s is empty" % (kind, name))
            bk = self.backup(kind, [(x, targets[x]) for x in self.KINDS[kind]])
            for x in labels:
                with open(os.path.join(folder, x), "rb") as f:
                    self.write_atomic(targets[x], f.read())
            if kind == "boot":
                # update-grub runs here, under the lock (no other change between the files and the menu),
                # and a failure puts the files back from the backup just made (audit H5)
                ok, out = self._update_grub()
                why = "" if ok else "failed"
                if ok and not any(e["os"] for e in parse_grub_cfg(read_text(self.paths.grub_cfg))):
                    why = "made a boot menu without any operating system"
                if why:
                    self._undo_restore(bk, labels, targets)
                    raise Failed("update-grub %s; the backup %s/%s was not put back: /etc/default/grub and the "
                                 "boot menu are as they were (backup %s)\n%s" % (why, kind, name, bk, out[-2000:]))
            return bk

    def _undo_restore(self, bk, labels, targets):
        """Puts back the files a restore replaced, from the backup it made first (bk)."""
        saved = os.path.join(self.paths.backups, bk)
        for x in self.KINDS[bk.split("/", 1)[0]]:
            p = os.path.join(saved, x)
            if os.path.exists(p):
                with open(p, "rb") as f:
                    self.write_atomic(targets[x], f.read())
            elif x in labels:
                try:
                    os.unlink(targets[x])          # it was not there before the restore
                except FileNotFoundError:
                    pass


# --------------------------------------------------------------------------- caller checks
def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an agent-session marker variable, or -1 when `pid` is invalid, a process cannot be read,
    a cycle or `ppid <= 0` is hit, or the chain is deeper than MAX_DEPTH (fail closed), else None."""
    prefixes = _load_automation()
    if not prefixes or not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return -1
    seen = set()
    while pid > 1 and pid != stop_pid:
        if pid in seen or len(seen) >= MAX_DEPTH:
            return -1
        seen.add(pid)
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read()
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                stat = f.read()
        except OSError:
            return -1
        for item in env.split(b"\0"):
            if item.startswith(prefixes):
                return pid
        try:
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
        if ppid <= 0:
            return -1
        pid = ppid
    return None


class PolkitAuthority:
    """polkit on the system bus."""

    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


# --------------------------------------------------------------------------- D-Bus
def _trunc(v, limit=40):
    return str(v)[:limit]


def log_args(method, a):
    """What the log keeps of a call: never a variable's value (it can hold a token)."""
    if method == "SetSystemEnvironment":
        return {"set": sorted(_trunc(k) for k in list(a[0])[:200]),
                "remove": [_trunc(k) for k in list(a[1])[:200]],
                "confirmed": [_trunc(k) for k in list(a[2])[:200]]}
    if method in ("SetBootSettings", "PreviewBootSettings"):
        return {_trunc(k): (_trunc(v) if isinstance(v, str) else v)
                for k, v in dict(a[0]).items() if k != "base"}
    if method == "SetComputerName":
        return {"name": _trunc(a[0])}
    if method == "RestoreBackup":
        return {"kind": _trunc(a[0]), "name": _trunc(a[1])}
    if method == "SetMitigations":
        return {"enabled": bool(a[0])}
    return {}


class Service:
    def __init__(self, conn, logic, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn = conn
        self.sp = logic
        self.authority = authority
        self.stop_pid = stop_pid
        self.idle = idle
        self.on_idle = on_idle
        self.busy = 0
        self.last = time.monotonic()
        self.calls = 0
        self.slots = threading.BoundedSemaphore(MAX_CALLS)
        self._preauth_lock = threading.Lock()
        self._last_preauth_warn = 0.0
        self._preauth_suppressed = 0
        info = Gio.DBusNodeInfo.new_for_xml(XML % IFACE)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def _caller(self, sender):
        from gi.repository import GLib
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        pid = r.unpack()[0]
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixUser", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        return pid, r.unpack()[0]

    def _warn_preauth(self, uid, pid, method, reason):
        now = time.monotonic()
        with self._preauth_lock:
            if now - self._last_preauth_warn < PREAUTH_LOG_INTERVAL:
                self._preauth_suppressed += 1
                return
            suppressed = self._preauth_suppressed
            self._preauth_suppressed = 0
            self._last_preauth_warn = now
        extra = " (+%d suppressed)" % suppressed if suppressed else ""
        msg = "uid=%s pid=%s %s -> %s%s\n" % (
            uid, pid, _trunc(method), str(reason).replace("\n", " ")[:120], extra)
        try:
            sys.stderr.write(msg)
            sys.stderr.flush()
        except OSError:
            pass

    def log(self, uid, pid, method, args, result):
        try:
            shown = json.dumps(log_args(method, args), default=str)[:400]
        except Exception:
            shown = "?"
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, _trunc(method),
                                                    shown, str(result).replace("\n", " ")[:300])
        try:
            os.makedirs(self.sp.paths.state_dir, mode=0o755, exist_ok=True)
            try:
                if os.path.getsize(self.sp.paths.log_file) >= MAX_LOG_BYTES:
                    os.replace(self.sp.paths.log_file, self.sp.paths.log_file + ".1")
            except FileNotFoundError:
                pass
            with open(self.sp.paths.log_file, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass

    def _call(self, conn, sender, path, iface, method, params, invocation):
        if not self.slots.acquire(blocking=False):      # MAX_CALLS already running: no new thread
            invocation.return_dbus_error(ERR + "Busy", "the helper is busy with %d calls; try again" % MAX_CALLS)
            return
        try:
            args = params.unpack()
            invocation.nfua_err = ERR
            threading.Thread(target=self._slot, args=(sender, method, args, invocation), daemon=True,
                             name="call-" + method).start()
        except BaseException:
            self.slots.release()
            raise
        self.busy += 1
        self.calls += 1
        self.last = time.monotonic()

    def _slot(self, sender, method, args, invocation):
        try:
            self._work(sender, method, args, invocation)
        finally:
            self.slots.release()

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(getattr(invocation, "nfua_err", ERR) + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _action(self, method, args):
        if method == "SetSystemEnvironment":
            return self.sp.env_action(dict(args[0]), list(args[1]), list(args[2]))
        if method not in STATIC_ACTIONS:
            raise Invalid("unknown method %s" % (_trunc(method),))
        return STATIC_ACTIONS[method]

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        action = None
        authed = False
        try:
            pid, uid = self._caller(sender)
            action = self._action(method, args)
            if action != ACTION_READ:
                who = agent_in_tree(pid, self.stop_pid)
                if who is not None:
                    self._warn_preauth(uid, pid, method, "refused (automation session, pid %s)" % who)
                    return self._finish(invocation, error=("AutomationSession", AGENT_WORDS % who))
            verdict, why = self.authority.check(sender, action, action != ACTION_READ)
            if verdict != "yes":
                if action != ACTION_READ:
                    self._warn_preauth(uid, pid, method, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            authed = True
            value = self._do(method, args)
            if action != ACTION_READ:
                self.log(uid, pid, method, args, "done")
                self.changed(method)
            return self._finish(invocation, value=value)
        except Invalid as e:
            if authed and action and action != ACTION_READ:
                self.log(uid, pid, method, args, "invalid: %s" % e)
            elif not authed:
                self._warn_preauth(uid, pid, method, "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Changed as e:
            if authed:
                self.log(uid, pid, method, args, "changed: %s" % e)
            return self._finish(invocation, error=("Changed", str(e)))
        except Failed as e:
            if authed:
                self.log(uid, pid, method, args, "failed: %s" % (str(e).splitlines() or [""])[0][:200])
            self.changed(method)
            return self._finish(invocation, error=("Failed", str(e)))
        except Exception as e:                         # never leave a caller hanging
            if authed:
                self.log(uid, pid, method, args, "error: %s" % repr(e)[:200])
            else:
                self._warn_preauth(uid, pid, method, "error: %s" % type(e).__name__)
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, e)))

    def _do(self, method, a):
        from gi.repository import GLib
        sp = self.sp
        s = lambda v: GLib.Variant("(s)", (v,))          # noqa: E731
        if method == "GetBootEntries":
            return s(json.dumps(sp.boot_state()))
        if method == "PreviewBootSettings":
            return s(sp.preview_boot(dict(a[0])))
        if method == "SetBootSettings":
            return s(json.dumps(sp.set_boot(dict(a[0]))))
        if method == "SetSystemEnvironment":
            return s(sp.set_system_env(dict(a[0]), list(a[1]), list(a[2]), a[3]))
        if method == "SetComputerName":
            return s(json.dumps(sp.set_computer_name(a[0], a[1])))
        if method == "TidyHosts":
            return GLib.Variant("(b)", (sp.tidy_hosts(),))
        if method == "ListBackups":
            return s(json.dumps(sp.list_backups()))
        if method == "ProbeOtherSystems":
            return s(json.dumps(sp.probe_other_systems()))
        if method == "RestoreBackup":
            return s(sp.restore_backup(a[0], a[1]))        # a boot backup runs update-grub inside, with rollback
        if method == "GetMitigations":
            return s(json.dumps(sp.mitigations_state()))
        if method == "SetMitigations":
            return s(json.dumps(sp.set_mitigations(bool(a[0]), a[1])))
        raise Invalid("unknown method %s" % (_trunc(method),))

    def changed(self, method):
        from gi.repository import GLib
        self.conn.emit_signal(None, OBJ, IFACE, "Changed", GLib.Variant("(s)", (method,)))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def main():
    if os.geteuid() != 0:
        print("nfua-sysprop-service: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, SysProp(), PolkitAuthority(conn), on_idle=loop.quit)

    def lost(*_):
        loop.quit()
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lost)
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
