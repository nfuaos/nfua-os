"""Back end of the sharing app, no Qt: Samba usershares, the effective smb.conf, unit states, the
safety rules, the network path. Writes only usershares (as the user, `net usershare`) and only
after the gate (`write_gate`). Everything that needs root goes through the root service
(client.py); nothing here calls sudo.

Test overrides (environment, NFUA_SHARING_<X>): _SMBCONF (a private smb.conf; `net -s` is used), _NET /
_SYSTEMCTL / _SMBD / _WSDD (programs), _ADDRESSES ("a,b"), _HOSTNAME, _SERVICE_FILE (the root
service's activation file), _INCLUDE, _CONFIG (the settings file), _READONLY.

The root part's legacy settings file is still read on a system where `install.py --root-rename`
has not run yet (when the transition table is present); the old bus name is retired."""

import json
import os
import pwd
import re
import socket
import subprocess
import time

from sharenames import env, ID, old_name, use_library
use_library(append=True)
from nfua_common import automation          # noqa: E402

REAL_SMBCONF = "/etc/samba/smb.conf"
INCLUDE_FILE = "/etc/samba/nfua-sharing.conf"
SERVICE_FILE = "/usr/share/dbus-1/system-services/io.github.nfuaos.Sharing1.service"
_OLD_APP = old_name()
OLD_INCLUDE_FILE = ("/etc/samba/%s.conf" % _OLD_APP) if _OLD_APP else ""    # before `install.py --root-rename`
EVERYONE = "S-1-1-0"
USER_SID_PREFIX = "S-1-22-1-"          # Samba's "Unix User\name" SIDs
GROUP_SID_PREFIX = "S-1-22-2-"
BAD_NAME_CHARS = '%<>*?|/\\+=;:",'
RESERVED_NAMES = {"global", "homes", "printers", "print$", "ipc$", "admin$"}
NAME_MAX = 80
LEVELS = {"R": "Read", "F": "Read/Write", "D": "Deny"}

# Samba's own defaults for what we read (testparm -s -v, samba 4.23)
DEFAULTS = {"usershare path": "/var/lib/samba/usershares", "usershare max shares": "0",
            "usershare allow guests": "no", "usershare owner only": "yes", "map to guest": "never",
            "guest account": "nobody", "workgroup": "WORKGROUP", "netbios name": "",
            "usershare prefix deny list": "", "hosts allow": "", "disable netbios": "no"}


# --------------------------------------------------------------------------- paths and programs
def smbconf():
    return env("SMBCONF") or REAL_SMBCONF


def is_real():
    """True when this process works on the real Samba configuration."""
    return os.path.realpath(smbconf()) == REAL_SMBCONF


def prog(name, default):
    return env(name.upper()) or default


def home():
    return os.path.realpath(os.path.expanduser("~"))


def me():
    return pwd.getpwuid(os.getuid()).pw_name


def data_dir():
    """~/.local/share/nfua/sharing (changes.log, install.py's record of the root part)."""
    d = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(d, "nfua", ID)


def clean_env():
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C", "LANG": "C"}
    for k in ("HOME", "USER", "LOGNAME"):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


# --------------------------------------------------------------------------- smb.conf reading
def _logical_lines(text):
    buf = ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        yield buf + line
        buf = ""
    if buf:
        yield buf


def read_conf(path=None, _depth=0):
    """(globals, sections): the [global] values (last one wins, includes followed) and the names
    of the share sections, as Samba reads them. Keys are lower case with single spaces."""
    path = path or smbconf()
    glob, sections = {}, []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return glob, sections
    section = "global"
    for line in _logical_lines(text):
        s = line.strip()
        if not s or s[0] in "#;":
            continue
        if s.startswith("[") and "]" in s:
            section = s[1:s.index("]")].strip().lower()
            if section != "global":
                sections.append(s[1:s.index("]")].strip())
            continue
        if "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = " ".join(k.lower().split())
        v = v.strip()
        if k == "include" and _depth < 5 and "%" not in v:
            g2, s2 = read_conf(v, _depth + 1)
            if section == "global":
                glob.update(g2)
            sections.extend(s2)
            continue
        if section == "global":
            glob[k] = v
    return glob, sections


def conf_value(glob, key):
    return glob.get(key, DEFAULTS.get(key, ""))


def truth(v):
    return str(v).strip().lower() in ("yes", "true", "1", "on")


class Conf:
    """The effective settings that matter here."""

    def __init__(self, path=None):
        self.path = path or smbconf()
        self.exists = os.path.exists(self.path)
        g, self.sections = read_conf(self.path)
        self.g = g
        self.usershare_dir = conf_value(g, "usershare path")
        try:
            self.max_shares = int(conf_value(g, "usershare max shares") or 0)
        except ValueError:
            self.max_shares = 0
        self.allow_guests = truth(conf_value(g, "usershare allow guests"))
        self.owner_only = truth(conf_value(g, "usershare owner only"))
        self.map_to_guest = " ".join(conf_value(g, "map to guest").lower().split())
        self.workgroup = conf_value(g, "workgroup") or "WORKGROUP"
        self.netbios = conf_value(g, "netbios name")
        self.deny_list = conf_value(g, "usershare prefix deny list").split()
        self.hosts_allow = conf_value(g, "hosts allow")
        self.included = any(os.path.realpath(v) == os.path.realpath(include_file())
                            for v in _includes(self.path))

    @property
    def password_protected(self):
        """Password protected sharing: no share may let guests in."""
        return not self.allow_guests

    @property
    def usershares_on(self):
        return self.max_shares > 0


def include_file():
    given = env("INCLUDE")
    if given:
        return given
    if OLD_INCLUDE_FILE and not os.path.exists(INCLUDE_FILE) and os.path.exists(OLD_INCLUDE_FILE):
        return OLD_INCLUDE_FILE
    return INCLUDE_FILE


def _includes(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in _logical_lines(f.read()):
                s = line.strip()
                if s and s[0] not in "#;" and "=" in s:
                    k, v = s.split("=", 1)
                    if " ".join(k.lower().split()) == "include":
                        out.append(v.strip())
    except OSError:
        pass
    return out


# --------------------------------------------------------------------------- usershares
class Share:
    def __init__(self, name, path, comment="", acl=None, guest_ok=False, file=""):
        self.name, self.path, self.comment = name, path, comment
        self.acl = list(acl or [])               # [(sid, letter)]
        self.guest_ok = guest_ok
        self.file = file

    def level_of(self, sid):
        for s, l in self.acl:
            if s == sid:
                return l
        return None

    def as_json(self):
        return {"name": self.name, "path": self.path, "comment": self.comment, "guest_ok": self.guest_ok,
                "people": [{"sid": s, "name": sid_name(s), "access": l, "level": LEVELS.get(l, l)}
                           for s, l in self.acl],
                "network_path": network_path(self.name)}

    def __repr__(self):
        return "Share(%r, %r, %r)" % (self.name, self.path, self.acl)


def parse_acl(text):
    out = []
    for item in (text or "").split(","):
        item = item.strip()
        if not item or ":" not in item:
            continue
        who, letter = item.rsplit(":", 1)
        letter = letter.strip().upper()[:1]
        if letter in ("R", "F", "D"):
            out.append((who.strip(), letter))
    return out


def acl_text(acl):
    """The usershare_acl text: deny entries first (canonical order), then the rest as given."""
    deny = [(s, l) for s, l in acl if l == "D"]
    rest = [(s, l) for s, l in acl if l != "D"]
    # lower case: net usershare (4.23) refuses an upper-case "D" (R and F pass either way)
    return ",".join("%s:%s" % (s, l.lower()) for s, l in deny + rest)


def parse_share_file(path):
    """One usershare file (#VERSION 2) -> Share, or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read(65536).splitlines()
    except OSError:
        return None
    kv = {}
    for line in lines:
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            kv[k.strip()] = v
    if "path" not in kv:
        return None
    name = kv.get("sharename") or os.path.basename(path)
    return Share(name, kv["path"], kv.get("comment", ""), parse_acl(kv.get("usershare_acl", "")),
                 kv.get("guest_ok", "n").strip().lower() == "y", path)


def read_shares(conf=None):
    """Every usershare (files in the usershare folder). Fast: no subprocess."""
    conf = conf or Conf()
    d = conf.usershare_dir
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        if n.startswith(".") or ":" in n:
            continue
        s = parse_share_file(os.path.join(d, n))
        if s is not None:
            out.append(s)
    return out


def shares_for(path, conf=None):
    rp = os.path.realpath(path)
    return [s for s in read_shares(conf) if os.path.realpath(s.path) == rp]


def usershare_dir_state(conf=None):
    """'ok', 'missing' (samba not installed), 'no-access' (not in sambashare yet), 'disabled'."""
    conf = conf or Conf()
    if not os.path.isdir(conf.usershare_dir):
        return "missing"
    if not os.access(conf.usershare_dir, os.W_OK | os.X_OK):
        return "no-access"
    if not conf.usershares_on:
        return "disabled"
    return "ok"


# --------------------------------------------------------------------------- names, people
def sid_of_user(name_or_uid):
    try:
        pw = pwd.getpwuid(name_or_uid) if isinstance(name_or_uid, int) else pwd.getpwnam(name_or_uid)
    except KeyError:
        return None
    return USER_SID_PREFIX + str(pw.pw_uid)


def sid_name(sid):
    if sid == EVERYONE or sid.lower() == "everyone":
        return "Everyone"
    if sid.startswith(USER_SID_PREFIX):
        try:
            return pwd.getpwuid(int(sid[len(USER_SID_PREFIX):])).pw_name
        except (KeyError, ValueError):
            return "Account Unknown (%s)" % sid
    if sid.startswith(GROUP_SID_PREFIX):
        import grp
        try:
            return grp.getgrgid(int(sid[len(GROUP_SID_PREFIX):])).gr_name
        except (KeyError, ValueError):
            return "Account Unknown (%s)" % sid
    if sid.upper().startswith("S-1-"):
        return "Account Unknown (%s)" % sid
    return sid.split("\\")[-1]


def login_users():
    """Local people who can sign in: uid >= 1000 with a real shell."""
    out = []
    for pw in pwd.getpwall():
        if 1000 <= pw.pw_uid < 60000 and not pw.pw_shell.endswith(("nologin", "false")):
            out.append(pw.pw_name)
    if me() not in out:
        out.insert(0, me())
    return sorted(out, key=lambda n: (n != me(), n.lower()))


def people_choices():
    """[(sid, name)]: the users, then Everyone (the File Sharing name box's list)."""
    return [(sid_of_user(n), n) for n in login_users()] + [(EVERYONE, "Everyone")]


def resolve_name(text):
    """A typed name -> sid, or None. 'Everyone', a user name, 'EXAMPLE-PC\\alice', a SID."""
    t = text.strip()
    if not t:
        return None
    if "\\" in t:
        t = t.split("\\", 1)[1]
    if t.lower() == "everyone":
        return EVERYONE
    if re.fullmatch(r"S-1-(\d+-)*\d+", t, re.I):
        return t.upper()
    for n in login_users():
        if n.lower() == t.lower():
            return sid_of_user(n)
    return None


# --------------------------------------------------------------------------- share names
def name_problem(name, conf=None, existing=None, own_names=()):
    """Why `name` can't be a share name, or None."""
    if not name or not name.strip():
        return "Type a share name."
    if name != name.strip():
        return "A share name can't start or end with a space."
    if len(name) > NAME_MAX:
        return "A share name can have at most %d characters." % NAME_MAX
    bad = [c for c in name if c in BAD_NAME_CHARS or ord(c) < 32]
    if bad:
        return "A share name can't contain any of these characters: %s" % " ".join(BAD_NAME_CHARS)
    low = name.lower()
    if low in RESERVED_NAMES:
        return "\"%s\" is a name the system and Samba keep for themselves." % name
    conf = conf or Conf()
    if low in {s.lower() for s in conf.sections}:
        return "\"%s\" is already shared by this PC's Samba settings." % name
    existing = read_shares(conf) if existing is None else existing
    if low in {s.name.lower() for s in existing} and low not in {n.lower() for n in own_names}:
        return "The share name \"%s\" is already in use on this computer. Choose another share name." % name
    return None


def clean_name(folder_name):
    s = "".join(c for c in folder_name if c not in BAD_NAME_CHARS and ord(c) >= 32).strip()
    return (s or "Share")[:NAME_MAX].strip()


def unique_name(path, conf=None, existing=None):
    """Default choice for a new share: the folder's name, then name2, name3..."""
    conf = conf or Conf()
    existing = read_shares(conf) if existing is None else existing
    base = clean_name(os.path.basename(os.path.normpath(path)) or "Share")
    name, n = base, 1
    while name_problem(name, conf, existing) is not None and n < 1000:
        n += 1
        name = "%s%d" % (base[:NAME_MAX - len(str(n))], n)
    return name


# --------------------------------------------------------------------------- network path
def hostname():
    h = env("HOSTNAME") or socket.gethostname().split(".")[0]
    return h.upper()[:15]


def network_path(name, host=None):
    return "\\\\%s\\%s" % (host or hostname(), name)


def addresses():
    """IPv4 addresses of the network cards that are up (never loopback)."""
    given = env("ADDRESSES")
    if given is not None:
        return [a for a in given.split(",") if a]
    try:
        out = subprocess.run(["ip", "-j", "-4", "addr", "show", "up"], capture_output=True, text=True,
                             timeout=3, env=clean_env()).stdout
        data = json.loads(out or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    res = []
    for link in data:
        if link.get("ifname") == "lo" or "LOOPBACK" in link.get("flags", []):
            continue
        for a in link.get("addr_info", []):
            if a.get("family") == "inet" and a.get("local"):
                res.append(a["local"])
    return res


# --------------------------------------------------------------------------- units
UNITS = {"smbd": "smbd.service", "wsdd": "wsdd-server.service", "nmbd": "nmbd.service"}   # wsdd-server: the unit


def unit_states():
    """{'smbd': {'installed', 'active', 'enabled', 'state'}, 'wsdd': ...}. Read-only."""
    argv = [prog("systemctl", "systemctl"), "show", "--no-pager",
            "-p", "Id,LoadState,ActiveState,SubState,UnitFileState"] + [UNITS[k] for k in ("smbd", "wsdd", "nmbd")]
    res = {}
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=5, env=clean_env()).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    blocks = [b for b in out.strip().split("\n\n") if b.strip()]
    by_id = {}
    for b in blocks:
        kv = dict(line.split("=", 1) for line in b.splitlines() if "=" in line)
        by_id[kv.get("Id", "")] = kv
    for key, unit in UNITS.items():
        kv = by_id.get(unit, {})
        installed = kv.get("LoadState") == "loaded"
        res[key] = {"installed": installed, "active": kv.get("ActiveState") == "active",
                    "enabled": kv.get("UnitFileState", "") in ("enabled", "enabled-runtime", "alias"),
                    "state": kv.get("ActiveState", "unknown") if kv else "unknown",
                    "unit_file_state": kv.get("UnitFileState", "")}
    for key, path in (("smbd", prog("smbd", "/usr/sbin/smbd")), ("wsdd", prog("wsdd", "/usr/bin/wsdd"))):
        res[key]["program"] = os.path.exists(path)
    return res


def service_installed():
    given = env("SERVICE_FILE")
    if given:
        return os.path.exists(given)
    return os.path.exists(SERVICE_FILE)


# --------------------------------------------------------------------------- safety
REFUSE_UNDER_HOME = (".ssh", ".config", ".local")
SYSTEM_DIRS = ("/etc", "/root", "/boot", "/usr", "/var", "/proc", "/sys", "/dev", "/run", "/bin", "/sbin",
               "/lib", "/lib64", "/lib32", "/opt", "/srv", "/snap", "/tmp")
WARN_UNDER_HOME = (".gnupg", ".password-store", ".mozilla", ".pki", ".aws", ".kube", ".docker", ".cache")


def settings_file():
    """The app's own settings: ~/.config/nfua/sharing/settings.json (the old folder's file until the
    first start of the renamed app has copied it)."""
    given = env("CONFIG")
    if given:
        return given
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    new = os.path.join(base, "nfua", ID, "settings.json")
    if _OLD_APP:
        old = os.path.join(base, _OLD_APP, "settings.json")
        if not os.path.isdir(os.path.dirname(new)) and os.path.exists(old):
            return old
    return new


def warn_folders():
    """Your own folders under home that get the red warning too (setting warn_folders, a list of
    top-level names such as "Projects"; empty by default)."""
    try:
        with open(settings_file()) as f:
            v = json.load(f).get("warn_folders", [])
    except (OSError, ValueError, AttributeError):
        return ()
    if not isinstance(v, list):
        return ()
    return tuple(x.strip().strip("/") for x in v if isinstance(x, str) and x.strip().strip("/"))
SENSITIVE_NAMES = {".ssh", ".gnupg", ".config", ".local", "keyrings", ".password-store", "id_rsa",
                   "id_ed25519", "id_ecdsa", ".aws", ".kube", ".docker", ".mozilla", ".pki", ".netrc",
                   "wallet.dat"}
SCAN_DEPTH, SCAN_ENTRIES, SCAN_SECONDS = 3, 20000, 0.5


def _inside(path, base):
    return path == base or path.startswith(base.rstrip("/") + "/")


class Verdict:
    def __init__(self, level, reasons, note=""):
        self.level = level            # "ok" | "warn" | "refuse"
        self.reasons = reasons        # sentences for the user
        self.note = note              # e.g. "scan cut short"

    def as_json(self):
        return {"level": self.level, "reasons": self.reasons, "note": self.note}

    def __repr__(self):
        return "Verdict(%r, %r)" % (self.level, self.reasons)


def scan_sensitive(path, depth=SCAN_DEPTH, entries=SCAN_ENTRIES, seconds=SCAN_SECONDS):
    """(hits, complete): relative paths of sensitive names inside `path` (bounded, no symlinks)."""
    hits, count, end = [], 0, time.monotonic() + seconds
    level = [(path, 0)]
    complete = True
    while level:
        nxt = []
        for d, dep in level:
            try:
                it = os.scandir(d)
            except OSError:
                continue
            with it:
                for e in it:
                    count += 1
                    if count > entries or time.monotonic() > end:
                        return hits, False
                    if e.name in SENSITIVE_NAMES:
                        hits.append(os.path.relpath(e.path, path))
                        if len(hits) >= 6:
                            return hits, complete
                        continue
                    try:
                        if dep + 1 < depth and e.is_dir(follow_symlinks=False):
                            nxt.append((e.path, dep + 1))
                    except OSError:
                        pass
        level = nxt
    return hits, complete


def check_folder(path, scan=True):
    """Can this folder be shared? Verdict: refuse (with why), warn (red box + tick), or ok."""
    if not path or not os.path.isabs(path):
        return Verdict("refuse", ["Only a folder on this PC can be shared."])
    rp = os.path.realpath(path)
    if not os.path.isdir(rp):
        return Verdict("refuse", ["%s is not a folder." % path])
    h = home()
    if rp == "/":
        return Verdict("refuse", ["The whole file system (/) can't be shared."])
    if rp == h:
        return Verdict("refuse", ["Your home folder itself can't be shared: it holds your keys, passwords and "
                                  "settings. Share the folders inside it instead (Documents, Pictures...)."])
    if _inside(h, rp):
        return Verdict("refuse", ["%s holds your home folder, with your keys, passwords and settings. "
                                  "It can't be shared." % rp])
    for n in REFUSE_UNDER_HOME:
        if _inside(rp, os.path.join(h, n)):
            return Verdict("refuse", ["%s holds secrets (keys, passwords, sign-ins) and can't be shared." %
                                      ("~/" + os.path.relpath(rp, h))])
    media = "/run/media/%s" % me()
    for s in ([] if _inside(rp, h) else SYSTEM_DIRS):       # the home rules above cover home
        if _inside(rp, s) and not (s == "/run" and _inside(rp, media) and rp != media):
            return Verdict("refuse", ["%s is a system folder and can't be shared." % rp])
    try:
        st = os.stat(rp)
    except OSError as e:
        return Verdict("refuse", ["%s can't be read: %s" % (rp, e.strerror)])
    if st.st_uid != os.getuid():
        try:
            owner = pwd.getpwuid(st.st_uid).pw_name
        except KeyError:
            owner = str(st.st_uid)
        return Verdict("refuse", ["Samba lets you share only folders you own; %s belongs to %s." % (rp, owner)])
    reasons, note = [], ""
    if _inside(rp, h):
        rel = os.path.relpath(rp, h)
        top = rel.split("/", 1)[0]
        if top in WARN_UNDER_HOME:
            reasons.append("~/%s may hold private data (%s)." % (rel, {
                ".cache": "cached sign-ins and browser data"}.get(top, "keys, passwords or sign-ins")))
        elif top in warn_folders():
            reasons.append("~/%s may hold private data (you marked it as private)." % rel)
        elif top.startswith("."):
            reasons.append("~/%s is a hidden settings folder; it may hold passwords or sign-ins." % rel)
    if scan:
        hits, complete = scan_sensitive(rp)
        if hits:
            reasons.append("This folder holds %s, which may contain keys or passwords." %
                           ", ".join(hits[:4]) + (" and more" if len(hits) > 4 else ""))
        if not complete:
            note = "The folder is large; only part of it was checked for keys and passwords."
    return Verdict("warn" if reasons else "ok", reasons, note)


# --------------------------------------------------------------------------- the write gate
def write_gate():
    """None when this process may change real shares, else the reason (shown in the windows).
    Test paths (a private smb.conf) are always writable; the real ones never from an automation
    session, with NFUA_SHARING_READONLY=1, or inside a test sandbox (HOME is not the user's)."""
    if not is_real():
        return None
    if env("READONLY") == "1":
        return "Read-only (NFUA_SHARING_READONLY=1)."
    if automation.in_environ():
        return ("Opened from an %s: you can look, not change. Open it from the desktop "
                "(right-click the folder) to share." % automation.label())
    if os.path.realpath(os.path.expanduser("~")) != os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir):
        return "Read-only inside a test sandbox."
    return None


class Refused(Exception):
    pass


class NetFailed(Exception):
    pass


def _net(args):
    argv = [prog("net", "net")]
    if not is_real():
        argv += ["-s", smbconf()]
    argv += ["usershare"] + args
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=20, env=clean_env())
    except (OSError, subprocess.SubprocessError) as e:
        raise NetFailed("net could not run: %s" % e)
    if p.returncode != 0:
        msg = " ".join((p.stderr or p.stdout or "net usershare failed").split())
        raise NetFailed(msg[:400])
    return p.stdout


def log_change(what):
    try:
        d = data_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "changes.log"), "a", encoding="utf-8") as f:
            f.write("%s %s%s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), what, "" if is_real() else " [test]"))
    except OSError:
        pass


def add_share(name, path, acl, comment="", guest_ok=False, replace=False, conf=None, allow_warned=False):
    """Create (or with replace=True change) a usershare. Raises Refused / NetFailed."""
    why = write_gate()
    if why:
        raise Refused(why)
    conf = conf or Conf()
    v = check_folder(path, scan=not allow_warned)
    if v.level == "refuse" or (v.level == "warn" and not allow_warned):
        raise Refused(" ".join(v.reasons))
    st = usershare_dir_state(conf)
    if st != "ok":
        raise Refused(USERSHARE_PROBLEMS[st])
    existing = read_shares(conf)
    mine = [s for s in existing if s.name.lower() == name.lower()]
    problem = name_problem(name, conf, existing, own_names=[name] if (replace and mine) else ())
    if problem:
        raise Refused(problem)
    if not acl:
        raise Refused("Choose at least one person to share with.")
    for sid, letter in acl:
        if letter not in ("R", "F", "D") or not re.fullmatch(r"S-1-(\d+-)*\d+", sid):
            raise Refused("Bad permission entry %s:%s" % (sid, letter))
    if guest_ok and conf.password_protected:
        raise Refused("Password protected sharing is on: guests can't be let in.")
    if "\n" in comment or len(comment) > 256:
        raise Refused("The comment must be one line of at most 256 characters.")
    _net(["add", name, os.path.realpath(path), comment, acl_text(acl), "guest_ok=%s" % ("y" if guest_ok else "n")])
    log_change("share %s %s %s guest_ok=%s" % (name, os.path.realpath(path), acl_text(acl), "y" if guest_ok else "n"))


def delete_share(name, conf=None):
    why = write_gate()
    if why:
        raise Refused(why)
    conf = conf or Conf()
    if not any(s.name.lower() == name.lower() for s in read_shares(conf)):
        raise Refused("There is no share called %s." % name)
    _net(["delete", name])
    log_change("stop %s" % name)


def stop_sharing(path, conf=None):
    """Remove every share of this folder (Give access to > Remove access > Stop sharing)."""
    conf = conf or Conf()
    names = [s.name for s in shares_for(path, conf)]
    for n in names:
        delete_share(n, conf)
    return names


def set_guest_flags(guest_ok, conf=None):
    """Password protected sharing: every own share gets guest_ok y / n (net usershare add again)."""
    conf = conf or Conf()
    done = []
    for s in read_shares(conf):
        if s.guest_ok == guest_ok:
            continue
        try:
            if os.stat(s.file).st_uid != os.getuid():
                continue
        except OSError:
            continue
        acl = list(s.acl)
        if guest_ok and EVERYONE not in [x for x, _ in acl]:
            acl.append((EVERYONE, "R"))
        _net(["add", s.name, s.path, s.comment, acl_text(acl), "guest_ok=%s" % ("y" if guest_ok else "n")])
        done.append(s.name)
    if done:
        log_change("guest_ok=%s for %s" % ("y" if guest_ok else "n", ",".join(done)))
    return done


def usershare_problems(packaged=False):
    """The words for a user-share state that is not "ok". PACKAGED (NFUA OS: this code runs from the package's
    /usr/lib/nfua): no install.py there; the packaged service turns user shares on at the first change of
    Advanced sharing settings, and the system installer puts the account in the sambashare group."""
    if not packaged:
        return {
            "missing": "Samba isn't installed, so folders can't be shared yet (sudo apt install samba).",
            "no-access": "You can't write to Samba's share list yet: run the sharing app's install.py once (it adds you "
                         "to the sambashare group), then sign out and in again so the group applies.",
            "disabled": "Folder sharing by users is turned off in Samba's settings (usershare max shares = 0). "
                        "Run the sharing app's install.py once to turn it on.",
        }
    return {
        "missing": "Samba isn't installed, so folders can't be shared yet (sudo apt install samba).",
        "no-access": "You can't write to Samba's share list yet: your account is not in the sambashare group. An "
                     "administrator adds it (sudo gpasswd -a <your user name> sambashare), then sign out and in "
                     "again so the group applies.",
        "disabled": "Folder sharing by users is turned off in Samba's settings (usershare max shares = 0). Turn on "
                    "file and printer sharing in Advanced sharing settings (nfua-sharing --advanced) once: saving "
                    "it turns user shares on.",
    }


PACKAGED = os.path.realpath(__file__).startswith("/usr/lib/nfua/")     # NFUA OS: the package's copy
USERSHARE_PROBLEMS = usershare_problems(PACKAGED)


# --------------------------------------------------------------------------- one look at everything
def state(with_units=True):
    conf = Conf()
    st = {"smb_conf": conf.path, "real": is_real(), "include": conf.included,
          "usershares": usershare_dir_state(conf), "usershare_dir": conf.usershare_dir,
          "password_protected": conf.password_protected, "map_to_guest": conf.map_to_guest,
          "hosts_allow": conf.hosts_allow, "workgroup": conf.workgroup,
          "host": hostname(), "addresses": addresses(), "service_installed": service_installed(),
          "write_gate": write_gate(),
          "shares": [s.as_json() for s in read_shares(conf)],
          "conf_shares": conf.sections}
    if with_units:
        st["units"] = unit_states()
    return st
