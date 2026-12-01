"""environment.d the way systemd reads it (standard library only: the sign-in importer uses it too).

- parse(text): systemd's env-file parser (env-file.c): KEY=VALUE, quotes, backslash escapes,
  continuation lines, comments; an assignment with no value is ignored, as systemd does.
- expand(value, env): systemd's replace_env with $NAME, ${NAME}, ${NAME:-default}, ${NAME:+alt};
  $$ = a literal $; a $ followed by anything else stays as it is; ${NAME:-x} only when NAME is unset.
- files(): the .conf files of every environment.d folder in systemd's order (by file name across
  the folders; a name in a higher folder hides the same name lower down; empty or /dev/null = masked).
- merge(files, base): what systemd's generator computes, with who set each name.
- quote(template): the file form of a value, so parse(quote(v)) == v.
The tests compare all of this with the real generator (30-systemd-environment-d-generator)."""

import os
import pwd
import re

NAME_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_")
NAME_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
SYSTEM_DIRS = ("/etc/environment.d", "/run/environment.d", "/usr/local/lib/environment.d", "/usr/lib/environment.d")
def legacy_app_names(app="nfua-sysprop"):
    """Old app names from the shell transition table (stdlib only, no nfua_common import)."""
    here = os.path.dirname(os.path.realpath(__file__))
    bases = [os.path.dirname(here)]
    for env_key in ("NFUA_SHELL", "NFUA_COMMON"):
        val = os.environ.get(env_key)
        if val:
            bases.extend([val, os.path.dirname(os.path.realpath(val))])
    cands = []
    for b in bases:
        cands.append(os.path.join(b, "nfua-shell", "legacy-names.txt"))
        cands.append(os.path.join(b, "legacy-names.txt"))
    cands.append("/usr/share/nfua/legacy-names.txt")
    for p in cands:
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    parts = line.split("#", 1)[0].split()
                    if len(parts) >= 3 and parts[0] in ("folder", "name") and parts[1] == app:
                        return tuple(parts[2:])
        except OSError:
            continue
    return ()


OWN_FILE = "99-nfua-sysprop.conf"
# The same file under the app's old name: still the app's own until install.py moves it to OWN_FILE
# (a copy, then the old one renamed to <old>.migrated-<date>, which systemd no longer reads).
OLD_OWN_FILES = tuple("99-%s.conf" % n for n in legacy_app_names())
WHITESPACE = " \t\n\r"
NEWLINE = "\n\r"


def name_ok(name):
    return isinstance(name, str) and bool(NAME_RE.fullmatch(name))


def home():
    return os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir


def user_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config")
    return os.path.join(base, "environment.d")


def is_own(path):
    """PATH is the app's own environment.d file (its new name or the old one)."""
    return os.path.basename(path or "") in (OWN_FILE,) + OLD_OWN_FILES


def own_path(folder=None):
    """Where new user variables go: OWN_FILE, unless only the old-named file is there yet (before
    install.py moved it): then that one, so the two never both set a name (the old name sorts
    later and would win)."""
    folder = folder or user_dir()
    new = os.path.join(folder, OWN_FILE)
    if not os.path.exists(new):
        for old in OLD_OWN_FILES:
            p = os.path.join(folder, old)
            if os.path.exists(p):
                return p
    return new


# --------------------------------------------------------------------------- parsing
def parse(text):
    """[{key, value, start, end}] (lines 0-based, end inclusive) in file order; value None = the
    line has no value (systemd ignores it); keys are not checked here."""
    out = []
    PRE_KEY, KEY, PRE_VALUE, VALUE, VALUE_ESCAPE, SQ, DQ, DQ_ESCAPE, COMMENT, COMMENT_ESCAPE = range(10)
    state = PRE_KEY
    key, value = [], None
    last_key_ws = last_value_ws = None
    line = 0
    start = 0

    def push(end_line):
        k = "".join(key)
        if last_key_ws is not None:
            k = k[:last_key_ws]
        v = None if value is None else "".join(value)
        out.append({"key": k, "value": v, "start": start, "end": end_line})

    for c in text:
        if state == PRE_KEY:
            if c in "#;":
                state = COMMENT
            elif c not in WHITESPACE:
                state = KEY
                last_key_ws = None
                key, value = [c], None
                start = line
        elif state == KEY:
            if c in NEWLINE:
                state = PRE_KEY
                key = []
            elif c == "=":
                state = PRE_VALUE
                last_value_ws = None
            else:
                if c not in WHITESPACE:
                    last_key_ws = None
                elif last_key_ws is None:
                    last_key_ws = len(key)
                key.append(c)
        elif state == PRE_VALUE:
            if c in NEWLINE:
                state = PRE_KEY
                push(line)
                key, value = [], None
            elif c == "'":
                state = SQ
            elif c == '"':
                state = DQ
            elif c == "\\":
                state = VALUE_ESCAPE
            elif c not in WHITESPACE:
                state = VALUE
                value = (value or []) + [c]
        elif state == VALUE:
            if c in NEWLINE:
                state = PRE_KEY
                if last_value_ws is not None:
                    value = value[:last_value_ws]
                push(line)
                key, value = [], None
            elif c == "\\":
                state = VALUE_ESCAPE
                last_value_ws = None
            else:
                if c not in WHITESPACE:
                    last_value_ws = None
                elif last_value_ws is None:
                    last_value_ws = len(value or [])
                value = (value or []) + [c]
        elif state == VALUE_ESCAPE:
            state = VALUE
            if c not in NEWLINE:
                value = (value or []) + [c]
        elif state == SQ:
            if c == "'":
                state = PRE_VALUE
            else:
                value = (value or []) + [c]
        elif state == DQ:
            if c == '"':
                state = PRE_VALUE
            elif c == "\\":
                state = DQ_ESCAPE
            else:
                value = (value or []) + [c]
        elif state == DQ_ESCAPE:
            state = DQ
            if c in "\"\\`$":
                value = (value or []) + [c]
            elif c != "\n":
                value = (value or []) + ["\\", c]
        elif state == COMMENT:
            if c == "\\":
                state = COMMENT_ESCAPE
            elif c in NEWLINE:
                state = PRE_KEY
        elif state == COMMENT_ESCAPE:
            state = PRE_KEY if c in NEWLINE else COMMENT
        if c == "\n":
            line += 1
    if state in (PRE_VALUE, VALUE, VALUE_ESCAPE, SQ, DQ, DQ_ESCAPE):
        if state == VALUE and last_value_ws is not None:
            value = value[:last_value_ws]
        push(line)
    return out


# --------------------------------------------------------------------------- expansion
def expand(fmt, env, fallback=None):
    """systemd's replace_env (REPLACE_ENV_USE_ENVIRONMENT | ALLOW_BRACELESS | ALLOW_EXTENDED):
    names are looked up in `env`, then in `fallback` (systemd: its own process environment)."""
    def get(name):
        if name in env:
            return env[name]
        if fallback is not None and name in fallback:
            return fallback[name]
        return None

    WORD, CURLY, VARIABLE, VARIABLE_RAW, TEST, DEFAULT, ALT = range(7)
    state = WORD
    out = []
    word = 0
    nest = 0
    length = 0
    test_value = 0
    i = 0
    n = len(fmt)
    while i < n:
        c = fmt[i]
        if state == WORD:
            if c == "$":
                state = CURLY
        elif state == CURLY:
            if c == "{":
                out.append(fmt[word:i - 1])
                word = i - 1
                state = VARIABLE
                nest += 1
            elif c == "$":
                out.append(fmt[word:i])
                word = i + 1
                state = WORD
            elif c in NAME_CHARS:
                out.append(fmt[word:i - 1])
                word = i - 1
                state = VARIABLE_RAW
            else:
                state = WORD
        elif state == VARIABLE:
            if c == "}":
                out.append(get(fmt[word + 2:i]) or "")
                word = i + 1
                state = WORD
                nest -= 1
            elif c == ":":
                length = i - word - 2
                state = TEST
        elif state == TEST:
            if c == "-":
                state = DEFAULT
            elif c == "+":
                state = ALT
            else:
                state = WORD
                i += 1
                continue
            test_value = i + 1
        elif state in (DEFAULT, ALT):
            if c == "{":
                nest += 1
            elif c == "}":
                nest -= 1
                if nest == 0:
                    t = get(fmt[word + 2:word + 2 + length])
                    if t is not None and state == ALT:
                        t = expand(fmt[test_value:i], env, fallback)
                    elif t is None and state == DEFAULT:
                        t = expand(fmt[test_value:i], env, fallback)
                    out.append(t or "")
                    word = i + 1
                    state = WORD
        elif state == VARIABLE_RAW:
            if c not in NAME_CHARS:
                out.append(get(fmt[word + 1:i]) or "")
                word = i
                state = WORD
                continue                     # this character again, in WORD
        i += 1
    if state == VARIABLE_RAW:
        out.append(get(fmt[word + 1:]) or "")
    else:
        out.append(fmt[word:])
    return "".join(out)


# --------------------------------------------------------------------------- writing
SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_@%+=:,./${}~^!*?()[]-")


def quote(template):
    """The file form of a value (template = what systemd's parser gives back, before expansion)."""
    if "\n" in template or "\r" in template or "\0" in template:
        raise ValueError("a value cannot hold a line break")
    if template and all(c in SAFE for c in template):
        return template
    return '"' + "".join("\\" + c if c in '"\\`' else c for c in template) + '"'


def assignment(name, template):
    return "%s=%s" % (name, quote(template))


def percent_to_template(text):
    """%NAME% style syntax -> ${NAME}."""
    return re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%", r"${\1}", text)


# --------------------------------------------------------------------------- files
def masked(path):
    try:
        if os.path.islink(path) and os.path.realpath(path) == "/dev/null":
            return True
        return os.path.getsize(path) == 0
    except OSError:
        return True


def files(user=None, system=SYSTEM_DIRS):
    """[(basename, path, 'user'|'system')] in systemd's order."""
    dirs = [(user or user_dir(), "user")] + [(d, "system") for d in system]
    found = {}
    for d, scope in dirs:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n.endswith(".conf") and n not in found:
                p = os.path.join(d, n)
                if os.path.isfile(p) or os.path.islink(p):
                    found[n] = (n, p, scope)
    out = []
    for n in sorted(found):
        _n, p, scope = found[n]
        if not masked(p):
            out.append(found[n])
    return out


def read(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except OSError:
        return ""


def merge(file_list, base=None, fallback=None):
    """systemd's generator: (env set by the files, {name: (path, scope)} of the last setter,
    {name: template} as written by that setter)."""
    env = dict(base or {})
    who = {}
    raw = {}
    for _n, path, scope in file_list:
        for a in parse(read(path)):
            if a["value"] is None or not name_ok(a["key"]):
                continue
            env[a["key"]] = expand(a["value"], env, fallback)
            who[a["key"]] = (path, scope)
            raw[a["key"]] = a["value"]
    return env, who, raw


# --------------------------------------------------------------------------- editing a file
def set_in_text(text, name, template):
    """`text` with `name` set to `template`: the last assignment of it replaced in place (earlier
    ones removed), else a new line at the end. Comments and everything else stay."""
    lines = text.split("\n")
    trailing = text.endswith("\n")
    if trailing:
        lines = lines[:-1]
    spots = [a for a in parse(text) if a["key"] == name]
    new = assignment(name, template)
    if spots:
        last = spots[-1]
        drop = set()
        for a in spots[:-1]:
            drop.update(range(a["start"], a["end"] + 1))
        lines[last["start"]:last["end"] + 1] = [new]
        shift = (last["end"] - last["start"])
        drop = {d if d < last["start"] else d - shift for d in drop}
        lines = [ln for i, ln in enumerate(lines) if i not in drop]
    else:
        lines.append(new)
    return "\n".join(lines) + "\n"


def remove_in_text(text, name):
    lines = text.split("\n")
    trailing = text.endswith("\n")
    if trailing:
        lines = lines[:-1]
    drop = set()
    for a in parse(text):
        if a["key"] == name:
            drop.update(range(a["start"], a["end"] + 1))
    lines = [ln for i, ln in enumerate(lines) if i not in drop]
    return ("\n".join(lines) + "\n") if lines else ""


OWN_HEADER = """# User environment variables from System Properties (sysdm.cpl > Advanced > Environment Variables,
# nfua-sysprop). systemd reads this file for user services; ~/.xsessionrc imports it
# into the desktop session through nfua-sysprop-signin. Hand edits are kept.
"""
