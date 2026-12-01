"""Languages: which locales exist (glibc's SUPPORTED list), which are generated, which are in use, and the
language-support packages of a language. Standard library only: the root helper loads a root-owned copy.

Adding a language = `locale-gen NAME` (Ubuntu's: it puts the SUPPORTED line into /etc/locale.gen and generates
that one locale) + its support packages (language-pack-xx, spell-check dictionary, fonts for its script).
Removing = the language's packages (only when no other generated locale of that language stays), the line in
/etc/locale.gen commented out, the locale deleted from the archive (`localedef --delete-from-archive`). A locale
in use (/etc/default/locale, an account's language or formats in AccountsService) is never removed; C / POSIX /
C.UTF-8 never.
"""

import os
import re
import subprocess

SUPPORTED = "/usr/share/i18n/SUPPORTED"
LOCALE_GEN = "/etc/locale.gen"
DEFAULT = "/etc/default/locale"
SUPPORTED_D = "/var/lib/locales/supported.d"
ACCOUNTS = "/var/lib/AccountsService/users"
ARCHIVE_DIR = "/usr/lib/locale"
NAME = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?(\.(UTF-8|utf8))?(@[a-z]+)?$")
NEVER = ("C", "POSIX", "C.UTF-8", "C.utf8")

# without check-language-support: the packages a language usually needs (only those apt knows are offered)
FONTS = {"ja": ["fonts-noto-cjk"], "zh": ["fonts-noto-cjk"], "ko": ["fonts-noto-cjk"], "th": ["fonts-thai-tlwg"],
         "ar": ["fonts-noto-core"], "fa": ["fonts-noto-core"], "he": ["fonts-noto-core"], "hi": ["fonts-noto-core"],
         "bn": ["fonts-noto-core"], "ta": ["fonts-noto-core"], "te": ["fonts-noto-core"], "km": ["fonts-noto-core"],
         "am": ["fonts-noto-core"], "ka": ["fonts-noto-core"], "hy": ["fonts-noto-core"]}


def supported(root=""):
    """{"de_DE.UTF-8": "UTF-8", ...}: every UTF-8 locale glibc can generate."""
    out = {}
    try:
        with open(root + SUPPORTED, encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) == 2 and parts[1] == "UTF-8":
                    out[parts[0]] = parts[1]
    except OSError:
        pass
    return out


def normalize(name, root=""):
    """The SUPPORTED name of a UTF-8 locale ("de_DE", "de_DE.utf8", "de_DE.UTF-8" -> "de_DE.UTF-8"), or
    ValueError."""
    if not isinstance(name, str) or not NAME.match(name) or name in NEVER:
        raise ValueError("not a locale name: %r" % (name,))
    sup = supported(root)
    base, _d, rest = name.partition(".")
    mod = ""
    if "@" in base:
        base, _a, mod = base.partition("@")
    if "@" in rest:
        rest, _a, mod = rest.partition("@")
    mod = ("@" + mod) if mod else ""
    for cand in (name, base + ".UTF-8" + mod, base + mod):
        if cand in sup:
            return cand
    raise ValueError("%s is not a locale this system can generate" % name)


def archive_name(name):
    """How `locale -a` names it: de_DE.UTF-8 -> de_DE.utf8."""
    return name.replace(".UTF-8", ".utf8")


def language(name):
    return name.split("_", 1)[0].split(".", 1)[0].split("@", 1)[0]


def generated(root="", run=subprocess.run):
    """The UTF-8 locales `locale -a` lists, in SUPPORTED spelling (de_DE.utf8 -> de_DE.UTF-8; en_AG.utf8 and
    its alias en_AG -> en_AG)."""
    try:
        r = run(["locale", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = set()
    for n in r.stdout.split():
        if n in NEVER:
            continue
        try:
            out.add(normalize(n, root))
        except ValueError:
            if n.endswith(".utf8"):
                out.add(n.replace(".utf8", ".UTF-8"))
    return sorted(out)


def _values(path, keys=None):
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                k, eq, v = line.strip().partition("=")
                if eq and (keys is None or k in keys):
                    out[k] = v.strip().strip('"')
    except OSError:
        pass
    return out


def in_use(root=""):
    """{locale: [where...]} of every locale in use: /etc/default/locale and (readable as root) every
    account's Language / FormatsLocale in AccountsService."""
    use = {}

    def add(v, where):
        for item in re.split(r"[:\s]+", v or ""):
            if not item or item in NEVER:
                continue
            try:
                key = normalize(item, root)
            except ValueError:
                key = item.replace(".utf8", ".UTF-8")
            use.setdefault(key, []).append(where)
    for k, v in _values(root + DEFAULT).items():
        if k.startswith("LC_") or k in ("LANG", "LANGUAGE"):
            add(v, "%s in %s" % (k, DEFAULT))
    try:
        users = sorted(os.listdir(root + ACCOUNTS))
    except OSError:
        users = []
    for u in users:
        for k, v in _values(os.path.join(root + ACCOUNTS, u), ("Language", "FormatsLocale")).items():
            add(v, "%s of %s" % (k, u))
    return use


def same_language(name, gen):
    """Other generated locales of the same language (they keep its packages)."""
    lang = language(name)
    return [g for g in gen if language(g) == lang and g != name]


def support_packages(name, run=subprocess.run, installed_too=False):
    """The language-support packages of the locale's language: check-language-support when it is installed
    (missing ones; with installed_too also the installed ones), else language-pack-xx, hunspell-xx and the
    script's fonts. The caller keeps only names apt knows."""
    lang = language(name)
    try:
        argv = ["check-language-support", "-l", lang] + (["--show-installed"] if installed_too else [])
        r = run(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=120)
        if r.returncode == 0:
            return sorted(set(r.stdout.split())), "check-language-support"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return sorted({"language-pack-%s" % lang, "hunspell-%s" % lang} | set(FONTS.get(lang, []))), "mapping"


def comment_out(text, name):
    """/etc/locale.gen with every active line for `name` commented out; (new text, changed?)."""
    out, changed = [], False
    for line in text.splitlines(True):
        parts = line.split()
        if parts and not line.lstrip().startswith("#") and parts[0] == name:
            out.append("# " + line)
            changed = True
        else:
            out.append(line)
    return "".join(out), changed


def in_supported_d(name, root=""):
    """The language pack's own list (Ubuntu's supported.d) names it: it comes back with every locale-gen."""
    try:
        files = os.listdir(root + SUPPORTED_D)
    except OSError:
        return []
    hits = []
    for fn in files:
        try:
            with open(os.path.join(root + SUPPORTED_D, fn), encoding="utf-8") as f:
                if any(l.split()[:1] == [name] for l in f if l.strip()):
                    hits.append(fn)
        except OSError:
            pass
    return hits
