"""Action classification, identity resolution, and detail formatting for Polkit prompts."""
import grp
import os
import pwd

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


def is_destructive(action_id, message="", details=None):
    """Return True when the Polkit request represents a destructive or disk-write action."""
    aid = (action_id or "").lower()
    msg = (message or "").lower()
    det = details or {}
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
    for key in ("program", "polkit.app_name", "command-line", "unit", "service"):
        val = (det.get(key) or "").strip()
        if val:
            if key == "command-line":
                cmd = val.split()[0]
                return os.path.basename(cmd)
            if key == "program":
                return os.path.basename(val)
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


def format_details(action_id, details=None):
    """Return clean [(label, value)] rows for the expandable Details section."""
    rows = [("Action ID", action_id or "—")]
    det = dict(details or {})
    for k in sorted(det):
        v = str(det[k]).strip()
        if not v:
            continue
        pretty_k = k.replace("polkit.", "").replace("_", " ").replace("-", " ").strip().title()
        rows.append((pretty_k, v))
    return rows
