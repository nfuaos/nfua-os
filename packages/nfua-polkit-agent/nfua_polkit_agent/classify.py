"""Action classification, identity resolution, and detail formatting for Polkit prompts."""
import grp
import os
import pwd
import shlex

DESTRUCTIVE_KEYWORDS = (
    "udisks2.modify-device",
    "udisks2.filesystem",
    "udisks2.format",
    "udisks2.partition",
    "udisks2.encrypted",
    "udisks2.ata-",
    "udisks2.nvme-",
    "diskmgmt",
    "nfuaos.diskmgmt",
    "nfuaos.restore",
    "nfuaos.devmgr",
    "nfuaos.sysprop",
    "gparted",
    "parted",
    "mkfs",
    "format",
    "partition",
    "wipe",
    "erase",
    "shred",
    "grub",
    "bootloader",
    "luks",
    "cryptsetup",
    "lvresize",
    "lvremove",
    "vgremove",
    "pvremove",
    "uninstall",
    "purge",
)

DESTRUCTIVE_DETAIL_KEYS = (
    "drive",
    "device",
    "block_device",
    "partition",
)

REQUESTER_PID_KEYS = (
    "polkit.subject-pid",
    "polkit.requester-pid",
    "requester-pid",
    "requester_pid",
    "polkit.caller-pid",
    "pid",
)


def _split_cmdline(cmdline):
    try:
        return shlex.split(cmdline)
    except ValueError:
        return cmdline.split()


def _unwrap_env_command(cmdline):
    """Return the first non-env executable token from a `pkexec env ...` command line."""
    tokens = _split_cmdline(cmdline)
    if not tokens:
        return ""
    idx = 0
    if os.path.basename(tokens[0]) == "env":
        idx = 1
    skip_next = False
    while idx < len(tokens):
        tok = tokens[idx]
        idx += 1
        if skip_next:
            skip_next = False
            continue
        if tok == "--":
            return tokens[idx] if idx < len(tokens) else ""
        if tok in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string"):
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        if "=" in tok and not tok.startswith("/"):
            continue
        return tok
    return tokens[0]


def resolve_requester(details=None, proc_root="/proc"):
    """Resolve requester PID, `/proc/<pid>/exe` path, and command metadata from Polkit details."""
    det = details or {}
    pid = None
    for key in REQUESTER_PID_KEYS:
        raw = str(det.get(key) or "").strip()
        if raw.isascii() and raw.isdigit() and int(raw) > 0:
            pid = int(raw)
            break

    exe = ""
    comm = ""
    if pid is not None:
        pdir = os.path.join(proc_root, str(pid))
        try:
            exe = os.readlink(os.path.join(pdir, "exe"))
        except OSError:
            exe = ""
        try:
            with open(os.path.join(pdir, "comm"), encoding="utf-8", errors="replace") as f:
                comm = f.read().strip()
        except OSError:
            comm = ""

    return {
        "pid": pid,
        "exe": exe,
        "comm": comm,
        "program": (det.get("program") or "").strip(),
        "command_line": (det.get("command-line") or "").strip(),
    }


def is_destructive(action_id, message="", details=None):
    """Return True when the Polkit request represents a destructive or disk-write action."""
    aid = (action_id or "").lower()
    det = details or {}
    msg = ((message or "") + " " + str(det.get("polkit.message") or "")).lower()
    if any(tok in aid for tok in DESTRUCTIVE_KEYWORDS):
        return True
    if any(word in msg for word in ("format ", "erase ", "wipe ", "partition", "delete all", "destroy", "reclaim")):
        return True
    for k, v in det.items():
        kl = str(k).lower()
        vl = str(v).lower()
        if kl in DESTRUCTIVE_DETAIL_KEYS and ("/dev/" in vl or "format" in vl or "wipe" in vl):
            if any(w in aid or w in msg for w in ("modify", "write", "format", "delete", "resize", "mount-system")):
                return True
    return False


def friendly_app_name(action_id, details=None):
    """Derive a clean human-readable application/component name from Polkit metadata."""
    det = details or {}
    cmdline = (det.get("command-line") or "").strip()
    prog = (det.get("program") or "").strip()
    if prog:
        base = os.path.basename(prog)
        if base == "env" and cmdline:
            unwrapped = _unwrap_env_command(cmdline)
            if unwrapped:
                return os.path.basename(unwrapped)
        return base
    for key in ("polkit.app_name", "command-line", "unit", "service"):
        val = (det.get(key) or "").strip()
        if val:
            if key == "command-line":
                cmd = _unwrap_env_command(val)
                return os.path.basename(cmd) if cmd else val.split()[0]
            return val
    aid = (action_id or "").strip()
    if not aid:
        return "System Action"
    parts = [p for p in aid.split(".") if p]
    if len(parts) >= 2:
        # e.g. io.github.nfuaos.diskmgmt.format -> nfuaos diskmgmt
        if parts[0] in ("io", "org", "com", "net") and len(parts) >= 3:
            domain_app = parts[2]
            if domain_app == "nfuaos" and len(parts) >= 4:
                return "NFUA " + parts[3].replace("-", " ").replace("_", " ").title()
            return domain_app.replace("-", " ").replace("_", " ").title()
        return parts[-2].replace("-", " ").replace("_", " ").title()
    return aid


def resolve_identities(raw_identities):
    """Convert D-Bus a(sa{sv}) identities into display dicts, preferring the active user first."""
    items = []
    seen = set()
    cur_uid = os.getuid()
    for kind, props in raw_identities or ():
        props = dict(props or {})
        if kind == "unix-user":
            uid = int(props.get("uid", cur_uid))
            if ("user", uid) in seen:
                continue
            seen.add(("user", uid))
            try:
                pw = pwd.getpwuid(uid)
                username = pw.pw_name
                gecos = (pw.pw_gecos or "").split(",", 1)[0].strip()
            except KeyError:
                username = str(uid)
                gecos = ""
            label = "%s (%s)" % (gecos, username) if gecos and gecos != username else username
            items.append({
                "kind": "unix-user",
                "uid": uid,
                "username": username,
                "display": label,
                "is_current": uid == cur_uid,
            })
        elif kind == "unix-group":
            gid = int(props.get("gid", 0))
            if ("group", gid) in seen:
                continue
            seen.add(("group", gid))
            try:
                gname = grp.getgrgid(gid).gr_name
            except KeyError:
                gname = str(gid)
            items.append({
                "kind": "unix-group",
                "gid": gid,
                "username": gname,
                "display": "Group: %s" % gname,
                "is_current": False,
            })
    if not items:
        pw = pwd.getpwuid(cur_uid)
        gecos = (pw.pw_gecos or "").split(",", 1)[0].strip()
        label = "%s (%s)" % (gecos, pw.pw_name) if gecos and gecos != pw.pw_name else pw.pw_name
        items.append({
            "kind": "unix-user",
            "uid": cur_uid,
            "username": pw.pw_name,
            "display": label,
            "is_current": True,
        })
    items.sort(key=lambda x: (0 if x.get("is_current") else 1, 0 if x["kind"] == "unix-user" else 1))
    return items


def format_details(action_id, details=None, requester=None):
    """Return clean [(label, value)] rows for the expandable Details section."""
    rows = [("Action ID", action_id or "—")]
    det = dict(details or {})
    req = requester if requester is not None else resolve_requester(det)
    if req.get("exe"):
        val = "%s (PID %d)" % (req["exe"], req["pid"]) if req.get("pid") else req["exe"]
        rows.append(("Requester", val))
    elif req.get("comm") and req.get("pid"):
        rows.append(("Requester", "%s (PID %d)" % (req["comm"], req["pid"])))
    for k in sorted(det):
        v = str(det[k]).strip()
        if not v:
            continue
        pretty_k = k.replace("polkit.", "").replace("_", " ").replace("-", " ").strip().title()
        rows.append((pretty_k, v))
    return rows
