"""Sign-in names (no Qt): the rule adduser applies, a name made from the display name (with
Ukrainian and Russian letters transliterated), and the checks the dialogs show in words.

    login_from("Олена Петренко", taken)   -> "olena"
    problem("Olena", taken)               -> "Use only small letters a-z, digits, - and _ …"
"""

import re

# adduser's default NAME_REGEX (adduser.conf has no active lines here)
NAME_RE = re.compile(r"\A[a-z][a-z0-9_-]*\Z")
MAX_LEN = 32
RESERVED = {"root", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail", "news", "uucp", "proxy",
            "www-data", "backup", "list", "irc", "gnats", "nobody", "systemd-network", "systemd-resolve",
            "messagebus", "syslog", "polkitd", "lightdm", "sshd", "administrator", "guest", "admin", "sudo",
            "users", "adm", "shadow", "staff", "operator", "wheel", "empower"}

# Ukrainian national transliteration (Cabinet of Ministers 2010), Russian letters added; word-initial forms of
# є ї й ю я follow the table (ye yi y yu ya), inside a word ie i i iu ia.
_UA = {"а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie", "ж": "zh", "з": "z",
       "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
       "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
       "ю": "iu", "я": "ia", "ь": "", "'": "", "’": "", "ʼ": "",
       # Russian letters not in the Ukrainian alphabet
       "ё": "e", "ы": "y", "э": "e", "ъ": ""}
_UA_START = {"є": "ye", "ї": "yi", "й": "y", "ю": "yu", "я": "ya"}


def transliterate(text):
    out = []
    prev_letter = False
    low = text.lower()
    for i, ch in enumerate(low):
        if ch == "з" and low[i + 1:i + 2] == "г":
            out.append("zgh")          # зг -> zgh (Згорани -> Zghorany)
            prev_letter = True
            continue
        if ch == "г" and i > 0 and low[i - 1] == "з":
            continue
        if ch in _UA:
            out.append(_UA_START[ch] if (ch in _UA_START and not prev_letter) else _UA[ch])
            prev_letter = True
        else:
            out.append(ch)
            prev_letter = ch.isalpha()
    return "".join(out)


def login_from(display, taken=()):
    """A free sign-in name made from the first word of the display name."""
    t = transliterate(display or "").strip()
    first = t.split()[0] if t.split() else ""
    base = re.sub(r"[^a-z0-9_-]", "", first.lower())
    base = re.sub(r"^[^a-z]+", "", base)[:MAX_LEN] or "user"
    if base in RESERVED:
        base = (base + "1")[:MAX_LEN]
    name, n = base, 2
    taken = set(taken)
    while name in taken:
        suffix = str(n)
        name = base[:MAX_LEN - len(suffix)] + suffix
        n += 1
    return name


def problem(name, taken=(), groups=()):
    """None when `name` can be a new sign-in name, else the reason in words."""
    if not name:
        return "Type a sign-in name."
    if len(name) > MAX_LEN:
        return "A sign-in name can be at most %d characters long." % MAX_LEN
    if not NAME_RE.fullmatch(name):
        return ("Use only small letters a-z, digits, - and _ in a sign-in name, starting with a letter "
                "(for example olena or anna_k).")
    if name in RESERVED:
        return "The name %s is reserved for the system. Choose another one." % name
    if name in set(taken):
        return "The account %s already exists. Choose another name." % name
    if name in set(groups):
        return "A group called %s already exists. Choose another name." % name
    return None


def display_problem(text):
    """None when `text` can be an account's display name (GECOS full name), else why not."""
    if not text.strip():
        return "Type a name."
    if len(text) > 100:
        return "The name is too long (at most 100 characters)."
    if any(c in text for c in ":,=\n\r\t") or any(ord(c) < 32 for c in text):
        return "A name can't contain : , = or line breaks."
    return None


def group_problem(name, taken_groups=(), users=()):
    if not name:
        return "Type a group name."
    if len(name) > MAX_LEN:
        return "A group name can be at most %d characters long." % MAX_LEN
    if not NAME_RE.fullmatch(name):
        return "Use only small letters a-z, digits, - and _ in a group name, starting with a letter."
    if name in set(taken_groups):
        return "The group %s already exists." % name
    if name in RESERVED:
        return "The name %s is reserved for the system." % name
    return None
