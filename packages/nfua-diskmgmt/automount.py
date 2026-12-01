"""Automatic startup mounting in /etc/fstab via Disk Management's root helper (M-19).

Reads /etc/fstab (or $NFUA_DISKMGMT_FSTAB / GetFstabAutomount in tests) and configures
UUID-keyed entries under /mnt/nfua-disks/<slug> with safe defaults:
    UUID=<uuid>  /mnt/nfua-disks/<slug>  auto  nofail,nosuid,nodev,x-systemd.device-timeout=5s,x-gvfs-show  0  0

All writes go through io.github.nfuaos.DiskMgmt1.SetFstabAutomount (polkit auth_admin_keep)
and obey the strict automation-session and test-harness safety gate.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "service"))
import dmservice  # noqa: E402

import disks  # noqa: E402
import ntfs  # noqa: E402
import udisks  # noqa: E402
from nfua_common import paths  # noqa: E402

AUTOMOUNT_DIR = dmservice.AUTOMOUNT_DIR
AUTOMOUNT_OPTS = dmservice.AUTOMOUNT_OPTS


def fstab_path():
    return paths.test_env("NFUA_DISKMGMT_FSTAB", "") or dmservice.FSTAB


def eligible_why(vol):
    """'' when `vol` may be configured for startup auto-mount, else the reason."""
    if vol is None or getattr(vol, "kind", "") != "volume":
        return "Not a volume."
    if vol.disk.kind_word == "rom":
        return "Optical drives do not support fixed startup mounts."
    if vol.refuse:
        return "System volume: %s." % vol.refuse
    if vol.is_efi:
        return "EFI System Partitions are managed by the system."
    if vol.swap or vol.fstype == "swap":
        return "Swap partitions are managed by the system."
    if vol.fstype == "crypto_LUKS":
        return "Encrypted volumes must be unlocked before mounting."
    if vol.fstype not in disks.MOUNTABLE:
        return "No mountable file system (%s)." % (vol.fs_name or "none")
    if not vol.uuid:
        return "This volume has no file system UUID (format it first)."
    try:
        dmservice.validate_uuid(vol.uuid)
    except dmservice.Invalid as e:
        return str(e)
    return ""


def slug_for(vol, used_mounts=None):
    """Build a safe, unique directory slug under /mnt/nfua-disks/ for `vol`."""
    used = set(used_mounts or ())
    raw = (vol.label or "").strip()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip(".-_")
    slug = slug.replace("..", "-")
    if not slug or not dmservice.SLUG_RE.match(slug):
        slug = vol.uuid or vol.kname or "disk"
    slug = slug[:110].strip(".-_") or "disk"
    cand = slug
    if os.path.join(AUTOMOUNT_DIR, cand) in used:
        suffix = (vol.uuid or vol.kname or "1")[:8]
        cand = ("%s-%s" % (slug[:96], suffix)).strip(".-_")
    idx = 2
    while os.path.join(AUTOMOUNT_DIR, cand) in used:
        cand = "%s-%d" % (slug[:96], idx)
        idx += 1
    return cand


def gate():
    """None when startup auto-mount changes may be sent, else the refusal reason."""
    if os.environ.get("NFUA_DISKMGMT_READONLY"):
        return "Read-only mode ($NFUA_DISKMGMT_READONLY): nothing is changed."
    if ntfs.helper_address():
        return None
    if udisks.in_harness():
        return "Inside a test harness only the stand-in helper may be changed."
    if udisks.agent_ancestry():
        return udisks.AGENT_GATE
    return None


def _local_fstab_state(uuid):
    p = fstab_path()
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        text = None
    except OSError as e:
        return {"file": p, "exists": False, "base": "", "uuid": uuid, "enabled": False,
                "mountpoint": "", "options": AUTOMOUNT_OPTS, "custom": None, "critical": False,
                "used_mounts": {}, "error": str(e)}
    entries = [e for _raw, e in dmservice.parse_fstab(text or "") if e is not None and not e.get("parse_error")]
    automount = custom = None
    critical = False
    used_mounts = {}
    for e in entries:
        used_mounts[e["dir"]] = e["fsname"]
        if uuid and dmservice._match_uuid(e["fsname"], uuid):
            if dmservice._is_critical_entry(e):
                critical = True
            if e["dir"].startswith(AUTOMOUNT_DIR + "/"):
                automount = e
            else:
                custom = e
    return {
        "file": p,
        "exists": text is not None,
        "base": dmservice.sha256_file(p),
        "uuid": uuid,
        "enabled": automount is not None,
        "mountpoint": automount["dir"] if automount else "",
        "options": automount["opts"] if automount else AUTOMOUNT_OPTS,
        "custom": custom,
        "critical": critical,
        "used_mounts": used_mounts,
    }


def status(vol, allow_helper=True):
    """Return startup auto-mount status dict for `vol` (read-only)."""
    why = eligible_why(vol)
    uuid = getattr(vol, "uuid", "") or ""
    raw = None
    if allow_helper and not why and ntfs.helper_address():
        try:
            raw = ntfs.helper_call("GetFstabAutomount", (uuid,), "(s)")
        except ntfs.HelperError:
            raw = None
    if raw is None:
        raw = _local_fstab_state(uuid if not why else "")
    used = {mp: fs for mp, fs in (raw.get("used_mounts") or {}).items()
            if not (uuid and dmservice._match_uuid(fs, uuid))}
    proposed = os.path.join(AUTOMOUNT_DIR, slug_for(vol, used)) if not why else ""
    enabled = bool(raw.get("enabled"))
    custom = raw.get("custom")
    if custom and not why:
        why = "Already configured in /etc/fstab at %s (manage in Change Drive Letter and Paths...)." % custom["dir"]
    if raw.get("critical") and not why:
        why = "Critical system or swap mount cannot be modified here."
    return {
        "eligible": not why,
        "why": why,
        "enabled": enabled,
        "mountpoint": raw.get("mountpoint") or proposed,
        "configured_mountpoint": raw.get("mountpoint") or "",
        "options": raw.get("options") or AUTOMOUNT_OPTS,
        "custom": custom,
        "critical": bool(raw.get("critical")),
        "base": raw.get("base", ""),
        "file": raw.get("file", fstab_path()),
        "gate": gate() or "",
    }


def set_automount(vol, enabled, base=None):
    """Enable or disable startup auto-mount for `vol` via the root helper. Returns (ok, message)."""
    why = eligible_why(vol)
    if why:
        return False, why
    g = gate()
    if g:
        return False, g
    st = status(vol)
    if st.get("critical"):
        return False, "Refused: critical system or swap mount cannot be modified."
    if enabled and st.get("custom"):
        return False, st["why"]
    mp = st["mountpoint"] if enabled else ""
    use_base = st["base"] if base is None else base
    try:
        res = ntfs.helper_call("SetFstabAutomount", (vol.uuid, mp, bool(enabled), use_base),
                               "(ssbs)", interactive=True, timeout=300000)
    except ntfs.HelperError as e:
        texts = {
            "NotAuthorized": udisks.ERRORS["NotAuthorized"],
            "Dismissed": udisks.ERRORS["NotAuthorizedDismissed"],
        }
        return False, texts.get(e.name, str(e))
    if not res.get("changed"):
        if enabled:
            return True, "%s is already configured to mount automatically at %s." % (vol.name, res.get("mountpoint") or mp)
        return True, "%s was not configured for automatic startup mounting." % vol.name
    if enabled:
        return True, "%s will mount automatically at startup under %s." % (vol.name, res.get("mountpoint") or mp)
    return True, "Removed automatic startup mount for %s." % vol.name
