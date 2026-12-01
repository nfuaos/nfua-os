"""Map network drive (2026-11-20, user: "i need option to attach new path to disk to a letter like
in windows in explorer").

A mapping gives a drive letter to
  - a network share (\\\\server\\share, smb://server/share): mounted in user space through gvfs
    (`gio mount`, no root, no fstab, no sudo).  With gvfs-fuse the share is a real folder under
    /run/user/<uid>/gvfs/smb-share:server=...,share=... and the drive opens there (every Explorer
    feature, the file dialog, the Desktop and other programs work).  Without gvfs-fuse the drive
    opens read-only through gio (browse, copy out: the phones' "dev" location);
  - a local folder (like `subst`): a lettered shortcut to that folder.

Mappings are kept in the Explorer's config ("mapped": [{"target", "reconnect"}]); the letter is in
the usual "letters" table (key "//server/share" for a share, as fstab shares have, "map:<path>"
for a folder), so the file dialog, the Desktop and Disk Management see the same letters.
"Reconnect at sign-in" = the Explorer mounts those shares when it starts (it starts with the
session), quietly, with what gvfs keeps in the keyring.

Every share is mounted by `netmount_helper.py` (Gio's MountOperation): "this share wants a user
name and password" is gvfs' own ask-password signal (helper exit 3 -> NeedsCredentials -> the
credentials dialog), whatever the language and whatever gio prints.  Passwords never pass
through this module's files, command lines or environment: they go to the helper over its stdin
("Remember my credentials" = gvfs stores them in the login keyring as its own new item; no
existing keyring item is read or changed).  Only when the helper cannot run (no Python GObject
bindings) does a share mount through `gio mount` (stdin /dev/null, so it never waits for typing;
C locale): its prompt ("User [name]: ", "Domain [..]: ", "Password: ", "Authentication
Required") or a known refusal anywhere in stdout + stderr means credentials (audit round 2).
"""
import errno
import json
import os
import re
import sys
import tempfile
import subprocess
import sys
import time
import urllib.parse


def _env(name):
    """`$NFUA_EXPLORER_<NAME>` (tests), else any legacy prefix."""
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import exwire
        return exwire.env(name)
    except Exception:
        return os.environ.get("NFUA_EXPLORER_" + name)

HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "netmount_helper.py")
AUTH_RE = re.compile(r"password|permission denied|access denied|logon failure|authenticat|credential|"
                     r"NT_STATUS_ACCESS_DENIED|NT_STATUS_LOGON_FAILURE", re.I)
# gio mount's own prompts (gio-tool-mount: "%s [%s]: " / "%s: " for User, Domain, Password, after
# gvfs' "Authentication Required" message); with stdin at /dev/null the output ends in one of them
PROMPT_RE = re.compile(r"^\s*(?:(?:User|Domain|Password)(?: \[[^\]\n]*\])?:|Authentication Required)\s*$",
                       re.M | re.I)
NEEDS_CREDENTIALS, NO_BINDINGS = 3, 4          # netmount_helper.py's exit codes
ASKS = "The share asks for a user name and password."


class MapError(Exception):
    pass


class NeedsCredentials(MapError):
    pass


def gvfs_dir():
    """Where gvfs-fuse shows mounted locations (tests: NFUA_EXPLORER_GVFS_DIR)."""
    return _env("GVFS_DIR") or "/run/user/%d/gvfs" % os.getuid()


def fuse_ready():
    """True when gvfs-fuse runs: mounted shares are real folders."""
    d = gvfs_dir()
    if _env("GVFS_DIR"):
        return os.path.isdir(d)
    return os.path.ismount(d)


# ---------------------------------------------------------------------- targets

def parse_target(text):
    """{"kind": "smb", "server", "share", "rest": [...]} or {"kind": "local", "path"}; None when
    it is neither (a folder that does not exist, a share without a share name, another scheme)."""
    t = (text or "").strip().strip('"')
    if not t:
        return None
    if t.startswith("\\\\") or t.startswith("//"):
        t = "smb://" + t[2:].replace("\\", "/")
    if "://" in t:
        m = re.match(r"smb://(?:[^@/]+@)?([^/:]+)(?::\d+)?/([^/]+)(/.*)?$", t, re.I)
        if not m:
            return None
        rest = [urllib.parse.unquote(p) for p in (m.group(3) or "").split("/") if p]
        return {"kind": "smb", "server": urllib.parse.unquote(m.group(1)),
                "share": urllib.parse.unquote(m.group(2)), "rest": rest}
    p = os.path.abspath(os.path.expanduser(t))
    return {"kind": "local", "path": p} if os.path.isdir(p) else None


def display(t):
    """\\\\server\\share\\rest or the folder path."""
    if t["kind"] == "local":
        return t["path"]
    return "\\\\" + "\\".join([t["server"], t["share"]] + list(t.get("rest") or []))


def key_of(t):
    """The drive's key in the letters table (a whole share: as an fstab share's, //server/share;
    a folder inside a share: //server/share/folder/inside, so two subfolders of one share are
    two drives and never take each other's place)."""
    if t["kind"] == "local":
        return "map:" + t["path"]
    return "/".join(["//%s/%s" % (t["server"], t["share"])] + list(t.get("rest") or []))


def uri_of(t):
    return "smb://%s/%s/" % (urllib.parse.quote(t["server"]), urllib.parse.quote(t["share"]))


# ---------------------------------------------------------------------- gvfs

def _gio(*args, timeout=30, stdin=None, c_locale=False):
    env = None
    if c_locale:                                  # gio's prompts in English, whatever the session's language
        env = {k: v for k, v in os.environ.items() if k not in ("LANGUAGE", "LC_MESSAGES")}
        env["LC_ALL"] = "C.UTF-8"
    try:
        return subprocess.run(["gio", *args], capture_output=True, text=True, timeout=timeout, env=env,
                              input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL)
    except FileNotFoundError:
        raise MapError("The gio program is not installed.")
    except subprocess.TimeoutExpired:
        raise MapError("The network did not answer in time.")


def _lines(text):
    return [l.strip() for l in (text or "").splitlines()
            if l.strip() and not l.startswith("Error creating proxy")]   # volume-monitor noise


def _output(r):
    """stdout + stderr of a run, without the volume monitors' proxy noise."""
    return "\n".join(_lines(r.stdout) + _lines(r.stderr))


def _err(r):
    lines = _lines(r.stderr) or _lines(r.stdout)
    return re.sub(r"^gio: (\S+: )?", "", lines[-1]) if lines else "Could not connect."


def wants_credentials(text):
    """True when a mount's whole output (stdout + stderr) shows that the share wants a user name
    and password: one of gio's prompts on any line, or a known refusal anywhere."""
    return bool(PROMPT_RE.search(text or "") or AUTH_RE.search(text or ""))


def _helper(uri, creds):
    """netmount_helper.py <uri>, the credentials ({} = none) on its stdin only; None when it
    cannot run here."""
    helper = _env("NETMOUNT") or HELPER
    try:
        return subprocess.run([sys.executable, helper, uri] if helper.endswith(".py") else [helper, uri],
                              input=json.dumps(creds or {}), capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        raise MapError("The network did not answer in time.")
    except OSError:
        return None


def fuse_path(t):
    """The share's folder under gvfs-fuse when it is mounted (gvfs names it in lower case;
    looked up without regard to case), else None."""
    d = gvfs_dir()
    want = ("smb-share:server=%s,share=%s" % (t["server"], t["share"])).lower()
    try:
        names = os.listdir(d)
    except OSError:
        return None
    for n in names:
        if n.lower() == want or n.lower().startswith(want + ","):      # ",user=..." when one was given
            return os.path.join(d, n)
    return None


def mounted(t):
    if t["kind"] == "local":
        return os.path.isdir(t["path"])
    if fuse_path(t):
        return True
    try:
        r = _gio("mount", "-l", timeout=10)
    except MapError:
        return False
    return uri_of(t).rstrip("/").lower() in mount_uris(r.stdout)


def mount_uris(text):
    """The mounted locations of a `gio mount -l` listing ("... -> smb://srv/share/"), lower case,
    without the final slash.  Compared whole: smb://srv/share is not smb://srv/share2."""
    out = set()
    for line in (text or "").splitlines():
        m = re.search(r"->\s*(\S+)\s*$", line)
        if m:
            out.add(m.group(1).rstrip("/").lower())
    return out


def mount(t, creds=None):
    """Mount a share (through netmount_helper.py; `gio mount` only when it cannot run).  `creds`
    {"user", "domain", "password", "remember"} goes to the helper over its stdin.  Returns the
    folder (gvfs-fuse) or the smb uri (read-only fallback); raises NeedsCredentials when the
    share wants a user name and password, MapError otherwise."""
    if t["kind"] == "local":
        if not os.path.isdir(t["path"]):
            raise MapError("The folder %s does not exist." % t["path"])
        return t["path"]
    uri = uri_of(t)
    if not mounted(t):
        r, by_gio = _helper(uri, creds), False
        if r is None or r.returncode == NO_BINDINGS:
            if creds:
                raise MapError("Signing in to a share needs the Python GObject bindings (python3-gi).")
            r, by_gio = _gio("mount", uri, timeout=60, c_locale=True), True
        if r.returncode != 0:
            text, whole = _err(r), _output(r)
            if "already mounted" not in whole.lower():
                if not by_gio and r.returncode == NEEDS_CREDENTIALS:
                    raise NeedsCredentials(text)
                if wants_credentials(whole):
                    raise NeedsCredentials(ASKS if PROMPT_RE.search(whole) else text)
                raise MapError(text)
    if fuse_ready():
        for _ in range(50):                  # the fuse folder follows the mount within moments
            p = fuse_path(t)
            if p:
                return os.path.join(p, *t.get("rest") or [])
            time.sleep(0.1)
    return uri + "/".join(urllib.parse.quote(p) for p in t.get("rest") or [])


def unmount(t):
    """Disconnect a share (nothing to do for a folder).  Returns an error string or None."""
    if t["kind"] == "local" or not mounted(t):
        return None
    try:
        r = _gio("mount", "-u", uri_of(t), timeout=30)
    except MapError as ex:
        return str(ex)
    return None if r.returncode == 0 else _err(r)


# ---------------------------------------------------------------------- the mappings

def target_of(text):
    """A saved mapping's target (a folder that is gone right now still counts as that folder)."""
    t = parse_target(text)
    if t is None and isinstance(text, str) and text.strip() and not text.strip().startswith(("\\\\", "//", "smb://")):
        t = {"kind": "local", "path": os.path.abspath(os.path.expanduser(text.strip()))}
    return t


def mappings(cfg):
    """[(saved entry, target)] of the mappings in the config."""
    out = []
    for m in cfg.get("mapped") or []:
        t = target_of(m.get("target")) if isinstance(m, dict) else None
        if t is not None:
            out.append((m, t))
    return out


def add(cfg, letter, target, reconnect=True):
    """Remember a mapping and give it the letter.  Returns (key, error)."""
    t = parse_target(target)
    if t is None:
        return None, "'%s' can't be found. Check the spelling and try again." % target
    key = key_of(t)
    letters = cfg.setdefault("letters", {})
    if letter:
        for k, v in list(letters.items()):        # the letter moves to this drive
            if v == letter and k != key:
                del letters[k]
        letters[key] = letter
    cfg["mapped"] = [m for m, old in mappings(cfg) if key_of(old) != key]
    cfg["mapped"].append({"target": display(t), "reconnect": bool(reconnect)})
    return key, None


def remove(cfg, key):
    """Forget a mapping and free its letter."""
    cfg["mapped"] = [m for m, t in mappings(cfg) if key_of(t) != key]
    cfg.setdefault("letters", {}).pop(key, None)


def drives(cfg, known_keys=()):
    """The mapped drives as drive dicts (list_drives adds them); a share that the mount table or
    fstab lists already is that drive (only its letter comes from here)."""
    local, network = [], []
    for m, t in mappings(cfg):
        key = key_of(t)
        if key.lower() in known_keys:
            continue
        if t["kind"] == "local":
            st = _statvfs(t["path"])
            local.append({"key": key, "label": os.path.basename(t["path"].rstrip("/")) or t["path"],
                          "mount": t["path"], "dev": None, "parent": None, "fstype": "Folder", "kind": "fixed",
                          "total": st[0] if st else None, "free": st[1] if st else None,
                          "mounted": st is not None, "network": False, "mapped": m["target"]})
        else:
            p = fuse_path(t)
            st = _statvfs(p) if p else None
            rest = list(t.get("rest") or [])
            network.append({"key": key, "label": rest[-1] if rest else t["share"], "host": t["server"],
                            "mount": os.path.join(p, *rest) if p else "",
                            "dev": key, "parent": None, "fstype": "SMB", "kind": "net" if p else "disconnected",
                            "total": st[0] if st else None, "free": st[1] if st else None,
                            "mounted": bool(p), "network": True, "mapped": m["target"], "uri": uri_of(t)})
    return local, network


def _statvfs(path):
    """(total, free) or None.  Through core's statvfs with a time limit: a mapped share (or a
    mapped folder on one) whose server stalls is shown without a size instead of hanging the
    drive list (audit H-10)."""
    if not path:
        return None
    import core                             # loaded already (core.list_drives calls drives())
    return core._stat_with_timeout(path)


def reconnect_all(cfg, auth_skipped=None):
    """At the Explorer's start: mount the shares marked "Reconnect at sign-in" (no questions;
    gvfs uses what it keeps in the keyring).  Also heals stale endpoints first.
    Returns {target: error} of those that failed."""
    heal_stale(cfg)
    errors = {}
    for m, t in mappings(cfg):
        if t["kind"] == "smb" and m.get("reconnect", True):
            k = key_of(t)
            if auth_skipped is not None and k in auth_skipped:
                continue
            try:
                mount(t)
            except NeedsCredentials as ex:
                if auth_skipped is not None:
                    auth_skipped.add(k)
                errors[m["target"]] = str(ex)
            except MapError as ex:
                errors[m["target"]] = str(ex)
    return errors


# ---------------------------------------------------------------------- stale healing & credentials

STALE_ERRNOS = {errno.ENOTCONN, errno.ESTALE, errno.EIO, errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.ETIMEDOUT}


def is_stale_endpoint(path):
    """True when `path` looks like an orphaned/broken FUSE or CIFS endpoint (ENOTCONN / ESTALE / ETIMEDOUT)."""
    if not path:
        return False
    try:
        os.stat(path)
        return False
    except OSError as ex:
        return ex.errno in STALE_ERRNOS


def heal_stale(cfg):
    """Detect broken gvfs/smb endpoints and force-unmount them so the next mount starts fresh.
    Checks both mapped shares and orphaned smb-share folders under gvfs_dir().
    Returns list of healed target keys."""
    healed = []
    seen_paths = set()
    for _m, t in mappings(cfg):
        if t["kind"] != "smb":
            continue
        p = fuse_path(t)
        if p:
            seen_paths.add(p)
            if is_stale_endpoint(p):
                ok = False
                for cmd in (("mount", "-u", "-f", uri_of(t)), ("mount", "-u", uri_of(t))):
                    try:
                        r = _gio(*cmd, timeout=15)
                        if r.returncode == 0:
                            ok = True
                            break
                    except MapError:
                        pass
                if ok:
                    healed.append(key_of(t))
    gd = gvfs_dir()
    try:
        names = os.listdir(gd)
    except OSError:
        names = []
    for n in names:
        if not n.lower().startswith("smb-share:"):
            continue
        p = os.path.join(gd, n)
        if p in seen_paths or not is_stale_endpoint(p):
            continue
        m_srv = re.search(r"server=([^,]+)", n, re.I)
        m_sh = re.search(r"share=([^,]+)", n, re.I)
        if m_srv and m_sh:
            u = "smb://%s/%s" % (m_srv.group(1), m_sh.group(1))
            try:
                r = _gio("mount", "-u", "-f", u, timeout=15)
                if r.returncode == 0:
                    healed.append("//%s/%s" % (m_srv.group(1), m_sh.group(1)))
            except MapError:
                pass
    return healed


def _creds_root():
    import exwire
    d = os.path.join(exwire.app_dir(), "smb-creds")
    os.makedirs(d, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def _cred_slug(share_key):
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", (share_key or "").strip("/")).strip("._-")
    return (s or "share")[:80]


def creds_path(share_key):
    """Path to the 0600 kernel CIFS credentials file for `share_key`."""
    return os.path.join(_creds_root(), _cred_slug(share_key) + ".cred")


def write_creds(share_key, username, password, domain=""):
    """Write a 0600 credentials file under ~/.config/nfua/explorer/smb-creds/.
    Rejects control/newline chars and never logs secrets."""
    for field, val in (("username", username), ("password", password), ("domain", domain)):
        if val is not None and any(ch in str(val) for ch in ("\n", "\r", "\0")):
            raise MapError("Invalid control character in %s." % field)
    path = creds_path(share_key)
    root = os.path.dirname(path)
    lines = ["username=%s" % (username or ""), "password=%s" % (password or "")]
    if domain:
        lines.append("domain=%s" % domain)
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    tmp_name = None
    try:
        tf = tempfile.NamedTemporaryFile(mode="wb", dir=root, prefix=".%s." % _cred_slug(share_key), delete=False)
        tmp_name = tf.name
        with tf:
            os.fchmod(tf.fileno(), 0o600)
            mv = memoryview(payload)
            written = 0
            while written < len(mv):
                written += tf.write(mv[written:])
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
        tmp_name = None
    finally:
        if tmp_name and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return path


def remove_creds(share_key):
    path = creds_path(share_key)
    try:
        os.unlink(path)
        return True
    except FileNotFoundError:
        return False


# ---------------------------------------------------------------------- optional kernel CIFS x-systemd.automount

FSTAB_TAG = "# nfua-explorer-smb:"
CIFS_BASE = "/mnt/nfua-smb"
_FORBID_FIELD_CHARS = set("\n\r\0#;\"',")


def _fstab_escape(text):
    return str(text).replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011")


def _validate_cifs_token(val, label, allow_slash=False):
    s = str(val or "").strip()
    if not s:
        raise MapError("Missing %s." % label)
    if any(ch in _FORBID_FIELD_CHARS for ch in s):
        raise MapError("Invalid character in %s." % label)
    if not allow_slash and ("/" in s or "\\" in s):
        raise MapError("Invalid separator in %s." % label)
    if ".." in s.split("/"):
        raise MapError("Path traversal not allowed in %s." % label)
    return s


def _validate_mount_point(mp):
    s = str(mp or "").strip()
    if not s or any(ch in _FORBID_FIELD_CHARS for ch in s) or any(ch.isspace() for ch in s):
        raise MapError("Invalid CIFS mount point.")
    norm = os.path.normpath(s)
    if norm == CIFS_BASE or os.path.commonpath([CIFS_BASE, norm]) != CIFS_BASE:
        raise MapError("CIFS mount point must lie inside %s." % CIFS_BASE)
    if os.path.exists(norm):
        real_base = os.path.realpath(CIFS_BASE)
        real_mp = os.path.realpath(norm)
        if os.path.commonpath([real_base, real_mp]) != real_base or real_mp == real_base:
            raise MapError("CIFS mount point escapes %s." % CIFS_BASE)
    return norm


def cifs_mount_point(target):
    t = parse_target(target) if isinstance(target, str) else target
    if not t or t.get("kind") != "smb":
        return None
    parts = [t["server"], t["share"]] + list(t.get("rest") or [])
    slug = _cred_slug("_".join(parts))
    return _validate_mount_point(os.path.join(CIFS_BASE, slug))


def _build_validated_fstab_line(server, share, rest, mount_point, uid, gid, creds_file=None, key=None):
    srv = _validate_cifs_token(server, "server")
    sh = _validate_cifs_token(share, "share")
    mp = _validate_mount_point(mount_point)
    uid_i = int(uid)
    gid_i = int(gid)
    if uid_i < 0 or gid_i < 0:
        raise MapError("Invalid uid/gid.")
    rest_clean = [_validate_cifs_token(r, "subfolder") for r in (rest or ())]
    src = "//%s/%s%s" % (srv, sh, ("/" + "/".join(rest_clean)) if rest_clean else "")
    opts = [
        "_netdev", "nofail", "x-systemd.automount", "x-systemd.idle-timeout=0",
        "nodev", "nosuid", "noexec",
        "uid=%d" % uid_i, "gid=%d" % gid_i, "iocharset=utf8",
    ]
    if creds_file:
        cf = str(creds_file).strip()
        if any(ch in _FORBID_FIELD_CHARS for ch in cf) or any(ch.isspace() for ch in cf) or "=" in cf:
            raise MapError("Invalid credentials path.")
        opts.append("credentials=%s" % cf)
    else:
        opts.append("guest")
    tag_key = key or src
    if any(ch in ("\n", "\r", "\0") for ch in tag_key):
        raise MapError("Invalid share key.")
    return "%s %s cifs %s 0 0 %s%s" % (_fstab_escape(src), _fstab_escape(mp),
                                       _fstab_escape(",".join(opts)), FSTAB_TAG, tag_key)


def build_fstab_line(target, mount_point, creds_file=None, uid=None, gid=None):
    t = parse_target(target) if isinstance(target, str) else target
    if not t or t.get("kind") != "smb":
        raise ValueError("SMB share required")
    uid = os.getuid() if uid is None else int(uid)
    gid = os.getgid() if gid is None else int(gid)
    if creds_file:
        real_root = os.path.realpath(_creds_root())
        real_cf = os.path.realpath(creds_file)
        if os.path.commonpath([real_root, real_cf]) != real_root:
            raise MapError("Credentials file must reside inside smb-creds directory.")
    return _build_validated_fstab_line(
        t["server"], t["share"], t.get("rest") or [], mount_point, uid, gid, creds_file, key=key_of(t)
    )


def _systemd_unit_name(mount_point, suffix="automount"):
    clean = mount_point.strip("/").replace("-", "\\x2d").replace("/", "-")
    return "%s.%s" % (clean, suffix)


def _line_matches_tag(ln, key, mount_point=None):
    """Exact tag or exact mountpoint match — never substring collision."""
    s = ln.strip()
    if FSTAB_TAG in s:
        after = s.rsplit(FSTAB_TAG, 1)[1].strip()
        if after == key:
            return True
    if mount_point and s and not s.startswith("#"):
        parts = s.split()
        if len(parts) >= 2 and parts[1] == _fstab_escape(mount_point):
            return True
    return False


def _fstab_apply_text(fstab_text, key, line_or_none, mount_point=None):
    """Return updated /etc/fstab contents replacing or removing exact share entry."""
    kept = [ln for ln in (fstab_text or "").splitlines() if not _line_matches_tag(ln, key, mount_point)]
    if line_or_none:
        kept.append(line_or_none)
    return "\n".join(kept) + ("\n" if kept else "")


def has_cifs_automount(target, fstab_path="/etc/fstab"):
    t = parse_target(target) if isinstance(target, str) else target
    if not t or t.get("kind") != "smb":
        return False
    key = key_of(t)
    mp = cifs_mount_point(t)
    try:
        with open(fstab_path, encoding="utf-8", errors="replace") as f:
            return any(_line_matches_tag(ln, key, mp) and not ln.lstrip().startswith("#") for ln in f)
    except OSError:
        return False


def install_cifs_automount(target, creds=None, fstab_path="/etc/fstab", run_priv=None):
    """Disabled for Beta 1: unsafe pkexec /etc/fstab write path is turned off."""
    return (False, "Disabled for Beta 1")


def remove_cifs_automount(target, fstab_path="/etc/fstab", run_priv=None):
    import devices
    t = parse_target(target) if isinstance(target, str) else target
    if not t or t.get("kind") != "smb":
        return None
    key = key_of(t)
    mp = cifs_mount_point(t)
    if devices.in_test() and run_priv is None:
        raise MapError("Privileged helper refused in test mode.")
    runner = run_priv or (lambda cmd: subprocess.run(["pkexec"] + cmd, capture_output=True, text=True, timeout=60))
    script = os.path.abspath(__file__)
    cmd = [sys.executable, script, "--fstab-remove", key, mp]
    if fstab_path != "/etc/fstab":
        cmd.append(fstab_path)
    r = runner(cmd)
    if getattr(r, "returncode", 1) != 0:
        return (getattr(r, "stderr", "") or getattr(r, "stdout", "")).strip() or "Failed to remove automount."
    remove_creds(key)
    return None


def _privileged_fstab_cli(argv):
    if not argv or argv[0] not in ("--fstab-apply", "--fstab-remove"):
        return 2
    mode = argv[0]
    try:
        if mode == "--fstab-apply":
            if len(argv) not in (9, 10):
                return 2
            key, server, share, rest_json, mp, uid_s, gid_s, creds_file = argv[1:9]
            fstab_path = argv[9] if len(argv) == 10 else "/etc/fstab"
            # When running as root (pkexec), enforce /etc/fstab strictly — never allow arbitrary file writes
            if os.geteuid() == 0 and fstab_path != "/etc/fstab":
                sys.stderr.write("Only /etc/fstab is permitted when privileged\n")
                return 2
            rest = json.loads(rest_json) if rest_json else []
            if not isinstance(rest, list):
                raise MapError("Invalid subfolder list.")
            mp = _validate_mount_point(mp)
            line = _build_validated_fstab_line(server, share, rest, mp, int(uid_s), int(gid_s), creds_file or None, key=key)
            if fstab_path == "/etc/fstab":
                os.makedirs(mp, mode=0o755, exist_ok=True)
                mp = _validate_mount_point(mp)
        else:
            if len(argv) not in (3, 4):
                return 2
            key, mp = argv[1], _validate_mount_point(argv[2])
            fstab_path = argv[3] if len(argv) == 4 else "/etc/fstab"
            if os.geteuid() == 0 and fstab_path != "/etc/fstab":
                sys.stderr.write("Only /etc/fstab is permitted when privileged\n")
                return 2
            line = None
    except (MapError, ValueError, TypeError) as ex:
        sys.stderr.write(str(ex) + "\n")
        return 2
    try:
        cur = open(fstab_path, encoding="utf-8", errors="replace").read()
    except FileNotFoundError:
        cur = ""
    new = _fstab_apply_text(cur, key, line, mount_point=mp)
    tmp = fstab_path + ".nfua-tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, fstab_path)
    if fstab_path == "/etc/fstab":
        subprocess.run(["systemctl", "daemon-reload"], capture_output=True, timeout=20)
        unit = _systemd_unit_name(mp, "automount")
        if mode == "--fstab-apply":
            subprocess.run(["systemctl", "restart", unit], capture_output=True, timeout=20)
        else:
            subprocess.run(["systemctl", "stop", unit], capture_output=True, timeout=20)
            subprocess.run(["systemctl", "stop", _systemd_unit_name(mp, "mount")], capture_output=True, timeout=20)
    return 0


# ---------------------------------------------------------------------- event-driven SMB Mount Keeper

BACKOFF_DELAYS = (2, 5, 15, 30)       # seconds; stops completely once connected or no pending shares


class MountKeeper:
    """Event-driven (zero idle CPU) reconnect & stale-mount healer for mapped SMB drives.

    Watches NetworkManager connectivity changes and systemd-logind PrepareForSleep(false)
    signals (plus initial boot retry backoff 2s -> 5s -> 15s -> 30s). When online and no
    reconnect-enabled shares remain unmounted/stale, no timer runs."""

    def __init__(self, cfg, on_done=None, schedule_fn=None, run_bg=None, online_fn=None, listen_dbus=True):
        self.cfg = cfg
        self.on_done = on_done or (lambda _res: None)
        self._schedule = schedule_fn
        self._run_bg = run_bg
        self._online_fn = online_fn or self._probe_online
        self._backoff_idx = 0
        self._busy = False
        self._retry_wanted = False
        self._stopped = False
        self._online = True
        self._nm_state = 70
        self._auth_skipped = set()
        self._subs = []
        self._bus = None
        self._timer_gen = 0
        if listen_dbus:
            self._attach_dbus()

    @staticmethod
    def _probe_online():
        try:
            r = subprocess.run(["nmcli", "-t", "-f", "CONNECTIVITY", "general"],
                               capture_output=True, text=True, timeout=3)
            val = (r.stdout or "").strip().lower()
            if val in ("none", "unknown"):
                return False
        except Exception:
            pass
        return True

    def _attach_dbus(self):
        import devices
        if devices.in_test():
            return
        try:
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._bus = bus
            self._subs.append(bus.signal_subscribe(
                "org.freedesktop.NetworkManager", "org.freedesktop.NetworkManager",
                "StateChanged", "/org/freedesktop/NetworkManager", None,
                Gio.DBusSignalFlags.NONE,
                lambda _c, _s, _o, _i, _sig, params: self.on_network_state(params.unpack()[0]),
            ))
            self._subs.append(bus.signal_subscribe(
                "org.freedesktop.login1", "org.freedesktop.login1.Manager",
                "PrepareForSleep", "/org/freedesktop/login1", None,
                Gio.DBusSignalFlags.NONE,
                lambda _c, _s, _o, _i, _sig, params: self.on_prepare_for_sleep(params.unpack()[0]),
            ))
        except Exception:
            self._bus = None

    def stop(self):
        self._stopped = True
        self._timer_gen += 1
        if self._bus is not None:
            for sid in self._subs:
                try:
                    self._bus.signal_unsubscribe(sid)
                except Exception:
                    pass
            self._subs.clear()
            self._bus = None

    def clear_auth_skip(self, key=None):
        if key is None:
            self._auth_skipped.clear()
        else:
            self._auth_skipped.discard(key)

    def pending_shares(self):
        return [(m, t) for m, t in mappings(self.cfg)
                if t["kind"] == "smb" and m.get("reconnect", True)
                and key_of(t) not in self._auth_skipped
                and (not mounted(t) or is_stale_endpoint(fuse_path(t)))]

    def start(self, initial_delay=None):
        """Kick off initial boot check with 2s->5s->15s->30s backoff only if reconnect shares exist."""
        self._backoff_idx = 0
        if not any(t["kind"] == "smb" and m.get("reconnect", True) for m, t in mappings(self.cfg)):
            return False
        delay = BACKOFF_DELAYS[0] if initial_delay is None else initial_delay
        self._arm(delay)
        return True

    def on_network_state(self, state):
        # NetworkManager states: 50=CONNECTED_LOCAL, 60=CONNECTED_SITE, 70=CONNECTED_GLOBAL
        st = int(state)
        was_online = self._online
        prev = self._nm_state
        self._nm_state = st
        self._online = st >= 50
        # Trigger reconnect on offline->online OR local/site -> CONNECTED_GLOBAL
        if st >= 50 and (not was_online or prev < 50 or (st >= 70 and prev < 70)):
            self._backoff_idx = 0
            if self._busy:
                self._retry_wanted = True
            else:
                self._arm(1)

    def on_prepare_for_sleep(self, going_to_sleep):
        if not going_to_sleep:
            self._backoff_idx = 0
            if self._busy:
                self._retry_wanted = True
            else:
                self._arm(BACKOFF_DELAYS[0])

    def _arm(self, seconds):
        if self._stopped:
            return
        self._timer_gen += 1
        gen = self._timer_gen
        if self._schedule is not None:
            self._schedule(int(seconds * 1000), lambda g=gen: self._on_timer(g))
        else:
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(int(seconds * 1000), lambda g=gen: self._on_timer(g))

    def _on_timer(self, gen):
        if self._stopped or gen != self._timer_gen:
            return
        self.attempt_step()

    def attempt_step(self):
        """One mount attempt pass; schedules next backoff only if still online and non-auth shares failed."""
        if self._stopped or self._busy:
            return {}
        # Snapshot mapped config on UI thread before spawning worker
        snap = {"mapped": [dict(m) for m in (self.cfg.get("mapped") or []) if isinstance(m, dict)]}
        skipped_before = set(self._auth_skipped)
        self._busy = True
        self._retry_wanted = False

        def _work():
            if not self._online_fn():
                return {"_offline": True}
            try:
                errs = reconnect_all(snap, auth_skipped=skipped_before)
            except TypeError:
                errs = reconnect_all(snap)
            return {"_offline": False, "errors": errs, "auth_skipped": set(skipped_before)}

        def _finish(res):
            self._busy = False
            if self._stopped:
                return
            if not isinstance(res, dict):
                res = {"_offline": False, "errors": {}}
            if res.get("_offline"):
                self._online = False
                self._nm_state = 20
                if self._retry_wanted:
                    self._retry_wanted = False
                    self._arm(1)
                return
            self._online = True
            if "auth_skipped" in res:
                self._auth_skipped.update(res["auth_skipped"])
            errors = res.get("errors", {})
            self.on_done(errors)
            if self._retry_wanted:
                self._retry_wanted = False
                self._backoff_idx = 0
                self._arm(1)
                return
            retryable = [k for k in errors if parse_target(k) and key_of(parse_target(k)) not in self._auth_skipped]
            if retryable and self._backoff_idx + 1 < len(BACKOFF_DELAYS):
                self._backoff_idx += 1
                self._arm(BACKOFF_DELAYS[self._backoff_idx])
            elif errors:
                # Exhausted retries or all failures need interactive credentials; idle at 0 CPU
                self._backoff_idx = 0

        if self._run_bg is not None:
            self._run_bg(_work, _finish)
        else:
            res = _work()
            _finish(res)
            return res.get("errors", {}) if isinstance(res, dict) else {}
        return None


if __name__ == "__main__":
    raise SystemExit(_privileged_fstab_cli(sys.argv[1:]))
