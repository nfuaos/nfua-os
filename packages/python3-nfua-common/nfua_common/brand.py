"""The brand check of NFUA OS (0.2.0): banned words in file names and text, known third-party files
by hash, and (reported apart) personal details of the machine it runs on: home path, host name,
user name (taken from the machine), 192.168 addresses, and whatever the user's LOCAL rules file
adds (other hosts, servers, e-mail addresses listed only as sha256, the user's own exceptions).
The tracked rules are data: `nfua_common/data/brand-banned.txt` (format at its top); no personal
value is tracked anywhere (0.2.39: the last account-name exceptions moved to the local file).

The local rules file (0.2.39): `brand-personal.txt` in the shell's config folder
($XDG_CONFIG_HOME/nfua/shell, else ~/.config/nfua/shell) or $NFUA_BRAND_PERSONAL; same format,
read next to the tracked list and merged after it. A missing file is fine (the check runs on the
tracked list and says so: rep["local_rules"]["state"] == "absent"); a bad line in either file is
reported (rep["rule_problems"], the report's header) and skipped, never fatal.

    from nfua_common import brand
    rules = brand.load()                         # the library's data file
    rep = brand.scan_repo("<apps>/nfua-taskbar")   # tracked files (git ls-files), else every file
    rep = brand.scan_paths(root, ["a.py", "b.png"])  # a chosen list, relative to root
    rep["hits"]        [{"file", "line", "term", "where": "name"|"text"|"hash", "text"}]
    rep["counts"]      {"term": n}          rep["files"] scanned   rep["clean"] bool
    rep["personal"]    [{"file", "line", "label", "where": "name"|"text", "text"}]
    rep["personal_counts"] {"label": n}     rep["personal_clean"] bool
    rep["local_rules"] {"path", "state": loaded|absent|unreadable|refused|off, "lines", "why"}
    rep["rule_problems"] [{"source": "data"|"local", "line", "text", "why"}]   (bad rule lines, skipped)
    A listed e-mail address never shows in a report: it becomes "<e-mail>" in every hit text.

    python3 -m nfua_common.brand [--json] [--rules FILE] [--list] [--only brand|personal] DIR...
    python3 -m nfua_common.brand --personal-file      the local rules file's path (may not exist)
        exit 0 clean, 1 hits, 2 usage. `nfua-shell --brand-check` runs this per repo.

Text files are read as UTF-8 (bad bytes replaced); a file with a NUL byte in its first 8 KB or
larger than 4 MB counts as binary: only its name and hash are checked.
"""
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys

OS_NAME = "NFUA OS"                    # the user's branding guide: short name
OS_LONG_NAME = "NoobFromUA OS"         # long form
EDITIONS = ("NFUA OS", "NFUA OS Pro", "NFUA OS Esports")
_DEV_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "brand-banned.txt")
_SHELL_DEV_RULES = "/usr/lib/nfua/nfua-shell/dev/brand-banned.txt"


def default_rules_file():
    """Path to the tracked brand-banned rules file (checkout copy first, else nfua-shell-dev)."""
    if os.path.isfile(_DEV_RULES):
        return _DEV_RULES
    if os.path.isfile(_SHELL_DEV_RULES):
        return _SHELL_DEV_RULES
    return _SHELL_DEV_RULES


RULES_FILE = _DEV_RULES if os.path.isfile(_DEV_RULES) else _SHELL_DEV_RULES
TEXT_LIMIT = 4 * 1024 * 1024
SECTIONS = ("banned", "allow", "allow-file", "skip", "sha256", "personal", "personal-allow")
_LABEL = re.compile(r"[a-z][a-z0-9-]*")
EMAIL_LABEL = "email"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
REDACTED = "<e-mail>"
ENV_PERSONAL = "NFUA_BRAND_PERSONAL"                 # the local rules file (tests: a stand-in)
PERSONAL_FILE = "brand-personal.txt"                 # in the shell's config folder (nfua_common.paths)
GENERIC_USERS = frozenset(("user", "users", "root", "admin", "nobody", "guest", "test", "demo", "live",
                           "ubuntu", "kubuntu", "xubuntu", "nfua", "builder", "runner"))
GENERIC_HOSTS = frozenset(("localhost", "localhost.localdomain", "ubuntu", "debian", "nfua", "nfua-os"))
# the OS's own long name (brand.OS_LONG_NAME) is a product name, never a personal detail, even
# where it shares a word with the account name of the machine the check runs on (0.2.39: built in,
# so the tracked data file names no account)
OWN_NAME_ALLOW = r"(?<![A-Za-z0-9])" + re.escape(OS_LONG_NAME) + r"(?![A-Za-z0-9])"
_WORD = re.compile(r"[A-Za-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


class Rules:
    def __init__(self, banned=(), allow=(), allow_file=(), skip=(), sha256=None, personal=(),
                 personal_allow=(), emails=()):
        self.banned = [b.lower() for b in banned]
        self.allow = [re.compile(a) for a in allow]
        self.allow_file = list(allow_file)            # [(glob, {terms}, reason)]
        self.skip = list(skip)                        # [(glob, reason)]
        self.sha256 = dict(sha256 or {})              # hash -> name
        self.personal = [(lab, re.compile(rx, re.I)) for lab, rx in personal]   # in order
        self.personal_allow = [re.compile(a, re.I) for a in personal_allow]
        self.emails = {h.lower() for h in emails}     # sha256 of lower-case addresses
        self.problems = []                            # bad rule lines (skipped): parse() / load()
        self.local = None                             # the local rules file's state (load())

    def merge(self, other):
        """Add OTHER's rules after these (the local file after the tracked list)."""
        self.banned += [b for b in other.banned if b not in self.banned]
        self.allow += other.allow
        self.allow_file += other.allow_file
        self.skip += other.skip
        self.sha256.update(other.sha256)
        self.personal += other.personal
        self.personal_allow += other.personal_allow
        self.emails |= other.emails
        self.problems += other.problems
        return self

    def labels(self):
        """The personal labels in report order (email last when hashes are listed)."""
        out = [lab for lab, _rx in self.personal]
        if self.emails and EMAIL_LABEL not in out:
            out.append(EMAIL_LABEL)
        return out

    def allowed_terms(self, rel):
        out = set()
        for glob, terms, _why in self.allow_file:
            if fnmatch.fnmatch(rel, glob):
                out |= terms
        return out

    def skipped(self, rel):
        return any(fnmatch.fnmatch(rel, g) for g, _why in self.skip)


def parse(text, source="data"):
    """Rules from a rules file's text. A bad line (outside a section, an unknown section, a
    regular expression that does not compile, a bad hash, a rule without its parts) is skipped
    and listed in `rules.problems` as {"source", "line", "text", "why"}; it never stops the check."""
    sec, banned, allow, allow_file, skip, sha = None, [], [], [], [], {}
    personal, personal_allow, emails, problems = [], [], [], []

    def bad(n, line, why):
        problems.append({"source": source, "line": n, "text": line[:120], "why": why})

    def compiles(n, line, rx, flags=0):
        try:
            re.compile(rx, flags)
            return True
        except re.error as e:
            bad(n, line, "bad regular expression: %s" % e)
            return False

    unknown = False
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"\[([A-Za-z0-9-]+)\]", line)
        if m:
            sec = m.group(1) if m.group(1) in SECTIONS else None
            unknown = sec is None
            if unknown:
                bad(n, line, "unknown section (its lines are skipped)")
            continue
        if sec is None:
            if not unknown:
                bad(n, line, "a rule before any [section]")
            continue
        if sec in ("allow", "personal-allow"):   # a regular expression may hold '#': whole line
            if compiles(n, line, line, 0 if sec == "allow" else re.I):
                (allow if sec == "allow" else personal_allow).append(line)
            continue
        if sec == "personal":                    # LABEL REGEX (rest of line) | email HASH # why
            label, _, rx = line.partition(" ")
            rx = rx.strip()
            if not _LABEL.fullmatch(label):
                bad(n, line, "bad label (lower-case letters, digits and -)")
            elif label == EMAIL_LABEL:
                h = rx.split("#")[0].split()
                if h and re.fullmatch(r"[0-9a-fA-F]{64}", h[0]):
                    emails.append(h[0])
                else:
                    bad(n, line, "email needs the sha256 of the address (64 hex digits)")
            elif not rx:
                bad(n, line, "label without a regular expression")
            elif compiles(n, line, rx, re.I):
                personal.append((label, rx))
            continue
        body, _, why = line.partition("#")
        words = body.split()
        if not words:
            bad(n, line, "empty rule")
        elif sec == "banned":
            banned.append(words[0])
        elif sec == "allow-file":
            if len(words) >= 2:
                allow_file.append((words[0], {w.lower() for w in " ".join(words[1:]).replace(",", " ").split()}, why.strip()))
            else:
                bad(n, line, "allow-file needs GLOB TERM[,TERM...]")
        elif sec == "skip":
            skip.append((words[0], why.strip()))
        elif sec == "sha256":
            if re.fullmatch(r"[0-9a-f]{64}", words[0]):
                sha[words[0]] = words[1] if len(words) > 1 else "?"
            else:
                bad(n, line, "sha256 needs 64 lower-case hex digits")
    rules = Rules(banned, allow, allow_file, skip, sha, personal, personal_allow, emails)
    rules.problems = problems
    return rules


def _shown(path):
    """PATH with the home folder as ~ (a report never prints the account's home)."""
    home = os.path.expanduser("~").rstrip("/")
    if home and (path == home or path.startswith(home + "/")):
        return "~" + path[len(home):]
    return path


def personal_file(environ=None):
    """The user's local (untracked) personal rules file: $NFUA_BRAND_PERSONAL, else
    brand-personal.txt in the shell's config folder. It may not exist."""
    env = os.environ if environ is None else environ
    if env.get(ENV_PERSONAL):
        return os.path.abspath(os.path.expanduser(env[ENV_PERSONAL]))
    from nfua_common import paths
    return paths.shell_file(PERSONAL_FILE, "config", environ=env)     # 0.2.39: follows ENVIRON's XDG_CONFIG_HOME too


def machine_rules(user=None, home=None, host=None):
    """[(label, regex)] for this machine: home folder, host name, user name, in that order. A
    generic user name (GENERIC_USERS, or shorter than 3) and a generic host name are left out;
    a home folder of / or a generic user's is left out too."""
    import pwd
    import socket
    if user is None or home is None:
        pw = pwd.getpwuid(os.getuid())
        user = pw.pw_name if user is None else user
        home = pw.pw_dir if home is None else home
    host = socket.gethostname() if host is None else host
    out = []
    home = (home or "").rstrip("/")
    if home and os.path.basename(home).lower() not in GENERIC_USERS and len(os.path.basename(home)) >= 3:
        out.append(("home", re.escape(home) + r"(?![A-Za-z0-9_-])"))
    host = (host or "").split(".")[0]
    if host and host.lower() not in GENERIC_HOSTS and len(host) >= 3:
        out.append(("host", r"(?<![A-Za-z0-9_-])" + re.escape(host) + r"(?![A-Za-z0-9_-])"))
    if user and user.lower() not in GENERIC_USERS and len(user) >= 3:
        out.append(("user", r"(?<![A-Za-z0-9])" + re.escape(user) + r"(?![A-Za-z0-9])"))
    return out


def load(path=None, machine=True, local=True, environ=None):
    """The rules: the data file (or PATH), then the local personal rules file when it exists,
    with the machine's own personal rules first (machine=False / local=False leave them out).
    `rules.local` tells what became of the local file: {"path", "state", "lines", "why"} with state
    loaded / absent (fine: the tracked list alone) / unreadable / refused (a test's guard) / off."""
    rules_path = path if path is not None else (RULES_FILE if os.path.isfile(RULES_FILE) else default_rules_file())
    if not os.path.isfile(rules_path):
        raise FileNotFoundError(
            "brand rules file not found (%s); install nfua-shell-dev or pass --rules" % rules_path
        )
    with open(rules_path, encoding="utf-8") as f:
        rules = parse(f.read(), "data")
    rules.personal_allow.insert(0, re.compile(OWN_NAME_ALLOW, re.I))
    state = {"path": None, "state": "off", "lines": 0, "why": "local=False"}
    if local:
        try:
            lf = personal_file(environ)
        except Exception as e:                  # noqa: BLE001 (paths.RealHome inside a test, a bad folder)
            state = {"path": None, "state": "refused", "lines": 0, "why": str(e)[:200]}
        else:
            state = {"path": _shown(lf), "state": "absent", "lines": 0, "why": "no local rules file (the tracked list alone)"}
            try:
                with open(lf, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except FileNotFoundError:
                pass
            except OSError as e:
                state.update(state="unreadable", why=e.strerror or str(e))
            else:
                extra = parse(text, "local")
                rules.merge(extra)
                state.update(state="loaded", why="", lines=sum(1 for x in map(str.strip, text.splitlines())
                                                                 if x and not x.startswith(("#", "["))))
    rules.local = state
    if machine:
        rules.personal = [(lab, re.compile(rx, re.I)) for lab, rx in machine_rules()] + rules.personal
    return rules


def parts(text):
    """The word parts of TEXT: words of letters and digits, split at camelCase changes."""
    out = []
    for w in _WORD.findall(text):
        out.extend(p for p in _CAMEL.split(w) if p)
    return out


def terms_in(text, rules, allowed=()):
    """[(term, part)] for every banned term inside a word part of TEXT (allow rules applied)."""
    for rx in rules.allow:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    found = []
    for p in parts(text):
        low = p.lower()
        for term in rules.banned:
            if term in low and term not in allowed and "*" not in allowed:
                found.append((term, p))
    return found


def email_hash(address):
    return hashlib.sha256(address.strip().lower().encode("utf-8")).hexdigest()


def redact(text, rules):
    """TEXT with every listed e-mail address replaced by <e-mail>."""
    if not rules.emails:
        return text
    return EMAIL.sub(lambda m: REDACTED if email_hash(m.group(0)) in rules.emails else m.group(0), text)


def personal_in(text, rules, allowed=()):
    """[(label, matched text)] for the personal details in TEXT, in the order of the rules; text
    a label matched is blanked before the next label looks (so /home/<user> is one `home` hit,
    not also a `user` hit). A listed e-mail address shows as <e-mail>."""
    for rx in rules.personal_allow:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    found = []

    def take(label):
        def sub(m):
            if label not in allowed:
                found.append((label, m.group(0)))
            return " " * len(m.group(0))
        return sub

    if rules.emails:                    # first: an address may hold the user name or host name
        def mail(m):
            if email_hash(m.group(0)) not in rules.emails:
                return m.group(0)
            if EMAIL_LABEL not in allowed:
                found.append((EMAIL_LABEL, REDACTED))
            return " " * len(m.group(0))
        text = EMAIL.sub(mail, text)
    for label, rx in rules.personal:
        text = rx.sub(take(label), text)
    return found


def _is_binary(data):
    return b"\0" in data[:8192]


def scan_paths(root, rels, rules=None):
    """Scan the files RELS (relative to ROOT). Missing files are skipped."""
    rules = rules or load()
    root = os.path.abspath(os.path.expanduser(root))
    hits, counts, files = [], {}, 0
    mine, mine_counts = [], {}

    def hit(rel, line, term, where, text):
        hits.append({"file": redact(rel, rules), "line": line, "term": term, "where": where,
                     "text": redact(text, rules)[:160]})
        counts[term] = counts.get(term, 0) + 1

    def personal(rel, line, text, where, allowed):
        for label, _m in personal_in(text, rules, allowed):
            mine.append({"file": redact(rel, rules), "line": line, "label": label, "where": where,
                         "text": redact(text.strip(), rules)[:160]})
            mine_counts[label] = mine_counts.get(label, 0) + 1

    for rel in rels:
        path = os.path.join(root, rel)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        files += 1
        allowed = rules.allowed_terms(rel)
        for term, part in terms_in(rel, rules, allowed):
            hit(rel, 0, term, "name", part)
        personal(rel, 0, rel, "name", allowed)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        digest = hashlib.sha256(data).hexdigest()
        if digest in rules.sha256:
            hit(rel, 0, "sha256:" + rules.sha256[digest], "hash", digest)
        if rules.skipped(rel) or len(data) > TEXT_LIMIT or _is_binary(data):
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            for term, part in terms_in(line, rules, allowed):
                hit(rel, n, term, "text", line.strip())
            personal(rel, n, line, "text", allowed)
    order = rules.labels()
    return {"root": root, "files": files, "hits": hits, "counts": dict(sorted(counts.items())),
            "clean": not hits, "personal": mine,
            "personal_counts": {k: mine_counts[k] for k in order + sorted(set(mine_counts) - set(order))
                                if k in mine_counts},
            "personal_clean": not mine,
            "local_rules": dict(rules.local) if rules.local else None,
            "rule_problems": list(rules.problems)}


def repo_files(root):
    """Tracked files of a git work tree (git ls-files), else every file under ROOT (no .git,
    __pycache__)."""
    root = os.path.abspath(os.path.expanduser(root))
    try:
        r = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, timeout=60)
        if r.returncode == 0:
            return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]
    except (OSError, subprocess.TimeoutExpired):
        pass
    out = []
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in (".git", "__pycache__"))
        for n in sorted(names):
            out.append(os.path.relpath(os.path.join(d, n), root))
    return out


def scan_repo(root, rules=None, under=None):
    """Scan a repo's tracked files; `under` = only paths starting with this folder (e.g. a package)."""
    rels = repo_files(root)
    if under:
        pre = under.rstrip("/") + "/"
        rels = [r for r in rels if r.startswith(pre)]
    return scan_paths(root, rels, rules)


def report_text(rep, limit=200, only=None):
    """Two blocks: the brand words, then the personal details (ONLY = "brand" | "personal")."""
    out = ["%s: %d files" % (rep["root"], rep["files"])]
    loc = rep.get("local_rules")
    if loc:
        out.append("  " + local_line(loc))
    for p in rep.get("rule_problems") or ():
        out.append("  bad rule line (skipped): %s:%s %s: %s" % (p["source"], p["line"], p["why"], p["text"]))
    blocks = (("brand", "hits", "counts", "term"), ("personal", "personal", "personal_counts", "label"))
    for name, key, ckey, field in blocks:
        if only and only != name:
            continue
        rows = rep.get(key, [])
        out.append("  %s: %s" % (name, "clean" if not rows else "%d hits" % len(rows)))
        if rep.get(ckey):
            out.append("    " + ", ".join("%s %d" % kv for kv in rep[ckey].items()))
        for h in rows[:limit]:
            out.append("    %s:%s %s [%s] %s" % (h["file"], h["line"], h["where"], h[field], h["text"]))
        if len(rows) > limit:
            out.append("    ... %d more" % (len(rows) - limit))
    return "\n".join(out)


def local_line(loc):
    """One line on the local rules file: "local rules: ~/.config/nfua/shell/brand-personal.txt (absent: ...)"."""
    where = loc.get("path") or "-"
    if loc.get("state") == "loaded":
        return "local rules: %s (loaded, %d rule lines)" % (where, loc.get("lines", 0))
    return "local rules: %s (%s%s)" % (where, loc.get("state"), ": " + loc["why"] if loc.get("why") else "")


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m nfua_common.brand", description="NFUA OS brand check")
    ap.add_argument("dirs", nargs="*")
    ap.add_argument("--personal-file", action="store_true", help="print the local personal rules file's path")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--rules")
    ap.add_argument("--under", help="only tracked paths under this folder of each repo")
    ap.add_argument("--list", action="store_true", help="every hit (default: the first 200 per repo)")
    ap.add_argument("--only", choices=("brand", "personal"), help="report and judge only one part")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.personal_file:
        print(personal_file())
        return 0
    if not a.dirs:
        ap.print_usage(sys.stderr)
        return 2
    rules = load(a.rules)
    reps = [scan_repo(d, rules, a.under) for d in a.dirs]
    if a.json:
        print(json.dumps(reps, indent=1))
    else:
        for r in reps:
            print(report_text(r, limit=10 ** 9 if a.list else 200, only=a.only))
    ok = [(a.only == "personal" or r["clean"]) and (a.only == "brand" or r["personal_clean"])
          for r in reps]
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
