"""Every change Disk Management offers, as a PLAN first (dry run), then the udisks calls.
No Qt. Nothing here writes a disk by itself: `execute` sends the plan's udisks calls, and only
after `udisks.gate()` allowed it and a FRESH reading still gives the very same plan.

    available(lay, item, action)      "" when offered, else the reason (menus grey it with that)
    make_plan(lay, action, target, params, inspect=True) -> Plan  (raises Refused)
    execute(plan, client, source)     -> (ok, message); logs every change and refusal

Tiers (disks.py): A refused (the classic wording), B red warning + typed confirmation + 5 s,
C the usual warning. The plan carries what the window needs for each.
"""

import json
import os
import re
import shutil
import subprocess
import time

import disks
import ntfs
import udisks
import wire
from nfua_common import paths

MiB = 1024 * 1024
GiB = 1024 ** 3
FAT32_MAX = 32 * GiB                         # FAT32 is offered up to 32 GB only (the classic limit)
GPT_BASIC, GPT_LINUX = disks.BASIC_DATA, disks.LINUX_FS
FS_CHOICES = ("ntfs", "exfat", "vfat", "ext4")
FS_LABEL_MAX = {"ntfs": 32, "vfat": 11, "exfat": 15, "ext4": 16, "ext3": 16, "ext2": 16, "xfs": 12,
                "btrfs": 255}
# udisks resizes: offline (unmounted) or online (mounted); exFAT it cannot resize
GROW = {"ext4": "any", "ext3": "any", "ext2": "offline", "ntfs": "offline", "ntfs3": "offline",
        "vfat": "offline", "xfs": "online", "btrfs": "online"}
SHRINK = {"ext4": "offline", "ext3": "offline", "ext2": "offline", "ntfs": "offline", "ntfs3": "offline",
          "vfat": "offline", "btrfs": "online"}
LABEL_ONLINE = {"ext2", "ext3", "ext4", "btrfs"}

TITLES = {"format": "Format", "delete": "Delete Volume", "extend": "Extend Volume", "shrink": "Shrink",
          "paths": "Change Drive Letter and Paths", "letter": "Change Drive Letter and Paths", "active": "Mark Partition as Active",
          "label": "Volume Label", "mount": "Mount", "unmount": "Unmount", "new": "New Simple Volume",
          "initialize": "Initialize Disk", "convert": "Convert Disk", "offline": "Offline",
          "wipe": "Clean and Format", "automount": "Mount Automatically at Startup",
          "repair": "Check and Repair"}
VERBS = {"format": "Formatting", "delete": "Deleting", "extend": "Extending", "shrink": "Shrinking",
         "paths": "Changing the paths of", "letter": "Changing the drive letter of", "active": "Marking", "label": "Renaming", "mount": "Mounting",
         "unmount": "Unmounting", "new": "Creating a volume on", "initialize": "Initializing",
         "convert": "Converting", "offline": "Taking offline", "wipe": "Cleaning and formatting",
         "automount": "Updating startup mount for", "repair": "Checking and repairing"}
VOLUME_ACTIONS = ("mount", "unmount", "active", "paths", "letter", "automount", "format", "extend", "shrink", "delete",
                  "label", "repair")
DISK_ACTIONS = ("initialize", "convert", "offline", "wipe")
# a removable drive whose volumes are not plain data volumes (a written image): Format works on the
# whole drive. File systems a stick image leaves behind:
IMAGE_FS = {"iso9660", "udf", "squashfs", ""}
SOFT_DANGER = ("a bootable", "an EFI System Partition", "holds an installed system", "holds an installed OS")
GPT_ABOVE = 2 * 1024 ** 4                     # a new table is MBR up to 2 TB, GPT above
NOT_ON_THIS_PC = "Not available on this PC: Linux has no dynamic disks (spanned, striped, mirrored, RAID-5) or VHDs."

# The classic texts (tier C questions) -------------------------------------------------------
LETTER_QUESTION = ("Programs that remember files by their drive letter may not find them after this "
                   "change. Continue?")
WIN_TEXT = {
    "format": "Formatting erases everything on this volume. Copy what you want to keep somewhere else "
              "first. Continue?",
    "delete": "Deleting removes this volume and everything on it. Copy what you want to keep somewhere "
              "else first. Continue?",
    "convert": "Converting gives this disk a new, empty partition table: every volume on it is lost. "
               "Copy what you want to keep somewhere else first. Continue?",
    "active": "The computer starts from the active partition, so it needs a working boot loader, or "
              "this disk will no longer start. Continue?",
    "offline": "The disk is powered off and disappears from this computer until it is plugged in again. "
               "Continue?",
}


class Refused(Exception):
    pass


# --------------------------------------------------------------------------------- availability
def _a_text(action, item):
    """The classic refusal for a tier-A item, with the Linux reason after it."""
    v = item if item.kind == "volume" else None
    why = item.refuse
    sysvol = v is not None and "/" in v.mounts
    if action == "format" and v is not None:
        if sysvol:
            return ("You cannot format this volume: the running Linux system is on it, and formatting it "
                    "would stop the computer. (%s)" % why)
        return "You cannot format this volume: %s." % why
    if action == "delete" and v is not None:
        if v.is_efi:
            return "You cannot delete the EFI System Partition: the running system started from it."
        if sysvol:
            return "You cannot delete the system partition: Linux runs from it."
        return "You cannot delete this volume: %s." % why
    if action in ("paths", "letter"):
        return ("Disk Management cannot modify the drive letter or paths of your system volume or boot "
                "volume (%s)." % why)
    if action in ("extend", "shrink", "new", "active"):
        return "The partition table of the disk of the running system cannot be changed while Linux runs from it."
    if action in ("initialize", "convert", "offline", "wipe"):
        return "This is the disk of the running system: Disk Management cannot %s it." % (
            {"initialize": "initialize", "convert": "convert", "offline": "take offline", "wipe": "clean"}[action])
    return "Refused: %s." % why


def _fs_tool_why(fstype, what, client):
    if client is None:
        return ""
    ok, _flags, tool = client.can(what, "vfat" if fstype == "vfat" else fstype)
    return "" if ok else "udisks cannot %s %s here%s." % (what.lower(), disks.FS_NAMES.get(fstype, fstype),
                                                             " (missing %s)" % tool if tool else "")


REPAIR_HIBERNATED = ("The other OS is hibernated or in Fast Startup on this volume: start it and shut it down "
                     "fully first (hold Shift while you click Shut down). A repair here would throw away what "
                     "it still keeps open on it.")


def _repair_why(v, client):
    """Check and Repair (ntfsfix through udisks): NTFS only, never while another OS still owns it."""
    if not ntfs.is_ntfs(v):
        return ("Check and Repair is for NTFS volumes. Other file systems are checked when they are mounted "
                "(or with their own tools).")
    st = v.ntfs or {}
    if st.get("state") == "hibernated":
        return REPAIR_HIBERNATED
    if st.get("state") == "unknown" and not v.mounted:
        return "The state of this volume cannot be read (%s): mount it, or install the helper (install.py --helper)." % (
            st.get("error") or "no answer")
    if v.mounted and v.unmount_why and not v.unmount_why.startswith("Not mounted"):
        return "It is checked unmounted, and it cannot be unmounted: %s" % v.unmount_why
    return _fs_tool_why(v.fstype, "Repair", client)


def next_gap(v):
    segs = v.disk.segments
    i = segs.index(v)
    return segs[i + 1] if i + 1 < len(segs) and segs[i + 1].kind == "gap" else None


def available(lay, item, action, client=None):
    """'' when the action is offered for `item`, else why not (shown greyed with that reason)."""
    if item is None:
        return "Nothing is selected."
    if action in ("spanned", "striped", "mirrored", "raid5", "mirror", "dynamic", "vhd"):
        return NOT_ON_THIS_PC
    kind = item.kind
    if kind == "volume":
        v = item
        if action not in VOLUME_ACTIONS:
            return "Not for a volume."
        if v.disk.kind_word == "rom":
            return "A CD or DVD cannot be changed here." if action not in ("mount", "unmount") else \
                (v.mount_why if action == "mount" else v.unmount_why)
        if action == "mount":
            return v.mount_why
        if action == "unmount":
            return v.unmount_why
        if v.refuse:
            return _a_text(action, v)
        if v.disk.refuse and action in ("delete", "extend", "shrink", "active"):
            return _a_text(action, v.disk)
        if action == "repair":
            return _repair_why(v, client)
        if v.whole_disk and action in ("delete", "extend", "shrink", "active"):
            return "The file system fills the whole disk (no partition table): only Format works on it."
        if action == "active":
            if v.disk.pttype != "dos":
                return "Only partitions on an MBR disk can be marked as active (this disk is GPT)."
            if v.number > 4:
                return "A logical drive cannot be marked as active: only a primary partition can."
            if "Active" in v.flags:
                return "This partition is already active."
            return ""
        if action == "label":
            if v.fstype not in FS_LABEL_MAX:
                return "This file system has no label Disk Management can change."
            return ""
        if action == "letter":
            if v.is_efi:
                return "An EFI System Partition gets no drive letter (it stays hidden)."
            if not (v.label or v.uuid):
                return "The volume has no label or UUID the Explorer could key a letter by (format it first)."
            return ""
        if action == "paths":
            if not v.uuid:
                return "The volume has no file system UUID to name it by (format it first)."
            return ""
        if action == "automount":
            import automount
            return automount.eligible_why(v)
        if action == "extend":
            g = next_gap(v)
            if g is None:
                return "There is no unallocated space directly after this volume on the same disk."
            mode = GROW.get(v.fstype)
            if not mode:
                return "%s volumes cannot be extended here (udisks cannot grow them)." % (v.fs_name or "This kind of")
            if mode == "online" and not v.mounted:
                return "%s grows only while mounted: mount it first." % v.fs_name
            return _fs_tool_why(v.fstype, "Resize", client)
        if action == "shrink":
            mode = SHRINK.get(v.fstype)
            if not mode:
                return "%s volumes cannot be shrunk here (udisks cannot shrink them)." % (v.fs_name or "This kind of")
            if mode == "online" and not v.mounted:
                return "%s shrinks only while mounted: mount it first." % v.fs_name
            return _fs_tool_why(v.fstype, "Resize", client)
        return ""                                   # format, delete
    if kind == "gap":
        if action != "new":
            return "Not for unallocated space."
        if item.disk.refuse:
            return _a_text("new", item)
        if not item.disk.pttype:
            return "The disk is not initialized: initialize it first (Initialize Disk)."
        if item.size < 8 * MiB:
            return "The unallocated space is too small for a volume."
        if item.disk.pttype == "dos" and sum(1 for v in item.disk.volumes if v.number <= 4) >= 4:
            return "This MBR disk already has four primary partitions."
        return ""
    d = item
    if action not in DISK_ACTIONS:
        return "Not for a disk."
    if d.kind_word == "rom":
        return "Not for a CD or DVD drive."
    if d.refuse:
        return _a_text(action, d)
    if action == "initialize":
        return "" if not d.pttype and not d.volumes else "The disk is already initialized (%s)." % d.style
    if action == "convert":
        if not d.pttype:
            return "The disk is not initialized: use Initialize Disk."
        return ""
    if action == "wipe":
        return wipe_why(d)
    if action == "offline":
        if not d.removable:
            return ("Only removable disks (USB) can be taken offline here: an internal disk cannot be "
                    "powered off safely while the computer runs.")
        return ""
    return ""


def removable(d):
    return d.kind_word == "disk" and (d.removable or d.tran in ("usb", "mmc"))


def wipe_why(d):
    """'' when Clean and Format may wipe the whole drive `d`, else why not."""
    if d.kind_word != "disk":
        return "Not for a CD or DVD drive."
    if d.refuse:
        return _a_text("wipe", d)
    if not removable(d):
        return ("Clean and Format is for removable drives (USB sticks, SD cards). An internal disk is "
                "changed volume by volume.")
    if d.ro:
        return "The drive is write-protected."
    if not d.size:
        return "No medium in the drive."
    for v in d.volumes:
        if v.refuse:
            return "%s is %s: the drive cannot be cleaned." % (v.name, v.refuse)
    return ""


def image_layout(d):
    """True when removable drive `d` holds a written image rather than plain data volumes: a file
    system on the whole drive (a hybrid ISO), an ISO / unknown volume, or partitions that leave
    most of it unused. Format on any of its volumes then cleans and formats the whole drive."""
    if not removable(d) or not d.volumes:
        return False
    if (d.node.get("fstype") or "") in ("iso9660", "udf") or any(v.whole_disk for v in d.volumes):
        return True
    if any((v.fstype or "") in IMAGE_FS for v in d.volumes if not v.is_efi):
        return True
    used = sum(v.size for v in d.volumes)
    return d.size > 0 and used < d.size // 2


def format_target(item):
    """What Format on `item` does: ("format", volume) or ("wipe", disk) for a removable drive with
    an image layout (or the drive itself)."""
    if item is not None and item.kind == "volume" and image_layout(item.disk) and not item.disk.refuse:
        return "wipe", item.disk
    if item is not None and item.kind == "disk" and removable(item):
        return "wipe", item
    return "format", item


def tier_of(item, action):
    if action in ("mount", "automount"):
        return "C" if action == "mount" or not item.refuse else "A"
    if action == "letter":
        return "A" if item.refuse else "C"          # a display name: no data changes
    if item.kind == "gap":
        return item.tier
    if item.kind == "volume":
        return item.tier
    # disk-level: wiping a disk with volumes is B; an empty one C
    if item.refuse:
        return "A"
    if action == "wipe":                            # a stick: C unless the shell knows it as precious
        hard = [x for x in item.danger if not x.startswith(SOFT_DANGER)]
        hard += [x for v in item.volumes for x in v.danger if not x.startswith(SOFT_DANGER)]
        return "B" if hard else "C"
    if item.danger:
        return "B"
    if action == "convert" and item.volumes:
        return "B"
    if action == "offline" and any(v.danger for v in item.volumes):
        return "B"
    return "C"


# --------------------------------------------------------------------------------- the plan
class Step:
    """One udisks call. `device` names the object (/dev/... block, or drive:/dev/... for its
    drive); `args` = (signature, python values) or a function(objs, client) -> that, resolved
    when the step runs (fstab entries)."""

    def __init__(self, device, iface, method, sig, values, text=None, resolve=None):
        self.device = device
        self.iface = iface
        self.method = method
        self.sig = sig
        self.values = values
        self.resolve = resolve
        self.text = text or "%s.%s(%s)  on %s" % (iface, method, udisks.describe(values), device)
        self.alt = None           # Mount: the step tried when this one fails (read-only fallback)
        self.alt_when = None

    def object_path(self, client, objs):
        if self.device.startswith("drive:"):
            return client.drive_path(self.device[6:], objs)
        return client.block_path(self.device, objs)


def _step(device, iface, method, sig, *values, text=None, resolve=None):
    return Step(device, udisks.I + iface, method, sig, tuple(values), text=text, resolve=resolve)


def unmount_step(v):
    return _step(v.path, "Filesystem", "Unmount", "(a{sv})", udisks.opts())


def mount_step(v, **mopts):
    return _step(v.path, "Filesystem", "Mount", "(a{sv})", udisks.opts(**mopts))


# a mount refused because the other OS did not shut down (ntfs-3g / ntfs3 words): retried read-only
OS_OWNS_IT = re.compile(r"hibernat|unclean file system|kept in .{0,20} cache|not cleanly|replay|dirty|"
                        r"fast restart|fast startup", re.I)


def ntfs_mount_steps(v):
    """The Mount step for volume `v`, with `alt` (the step to try when it fails) and `alt_when`
    (None = after any failure, else a pattern the udisks error must match)."""
    st = v.ntfs if ntfs.is_ntfs(v) else None
    if not st:
        return mount_step(v)
    first, alt = ntfs.mount_request(st)
    step = mount_step(v, **first)
    if alt is not None:
        step.alt = mount_step(v, **alt)
        step.alt_when = None
    elif not st.get("read_only"):
        ro = ntfs.mount_request({"read_only": True})[0]
        step.alt = mount_step(v, **ro)
        step.alt_when = OS_OWNS_IT
    return step


class Plan:
    def __init__(self, action, item, tier):
        self.action = action
        self.item = item
        self.target = item.id
        self.tier = tier
        self.title = TITLES[action]
        self.steps = []
        self.before = []
        self.after = []
        self.warnings = []        # what is on it (tier B, and named for C too)
        self.question = WIN_TEXT.get(action, "")
        self.unmounts = []        # volumes that are unmounted first
        self.busy = []            # [(pid, program, volume name)]
        self.params = {}
        self.result_text = ""
        self.confirm_word = ""
        self.notice = ""          # NTFS: the message shown after it worked (read-only: Fast Startup)
        self.how_to = ""
        self.read_only = False
        d = item.disk if item.kind in ("volume", "gap") else item
        self.disk = d

    @property
    def subject(self):
        it = self.item
        if it.kind == "volume":
            return "%s on %s (%s)" % (it.name, it.disk.name, it.disk.display_model)
        if it.kind == "gap":
            return "unallocated space on %s (%s)" % (it.disk.name, it.disk.display_model)
        return "%s (%s)" % (it.name, it.display_model)

    def finger(self):
        it = self.item
        if it.kind == "volume":
            return [it.path, it.uuid, it.partuuid, it.start, it.size, it.fstype, it.label, it.disk.ptuuid,
                    it.tier, sorted(it.mounts)]
        if it.kind == "gap":
            return [it.disk.path, it.disk.ptuuid, it.start, it.size, it.tier]
        return [it.path, it.serial, it.ptuuid, it.size, it.pttype, [v.path for v in it.volumes], it.tier]

    def dry_run(self):
        return [s.text for s in self.steps]

    def as_dict(self):
        return {"action": self.action, "title": self.title, "target": self.target, "subject": self.subject,
                "tier": self.tier, "params": self.params, "question": self.question,
                "warnings": self.warnings, "confirm_word": self.confirm_word,
                "unmounted_first": [v.name for v in self.unmounts],
                "programs_using_it": [{"pid": p, "program": n, "volume": vol} for p, n, vol in self.busy],
                "udisks_calls": self.dry_run(), "before": self.before, "after": self.after,
                "result": self.result_text, "notice": self.notice, "read_only": self.read_only,
                "fallback": [s.alt.text for s in self.steps if s.alt is not None],
                "scope": "whole disk" if self.action == "wipe" else ("disk" if self.item.kind == "disk" else "volume"),
                "whole_disk": self.action == "wipe",
                "drive": {"device": self.disk.path, "model": self.disk.display_model, "size": self.disk.size,
                          "removable": removable(self.disk)}}


def segs_of(d, change=None):
    """The disk as a list of boxes for the before / after strip. `change(segments)` edits a copy."""
    out = []
    for s in d.segments:
        if s.kind == "gap":
            out.append({"kind": "gap", "title": "Unallocated", "size": s.size, "start": s.start, "id": s.id})
        else:
            out.append({"kind": "volume", "title": s.map_title or s.name, "fs": s.fs_name, "size": s.size,
                        "start": s.start, "id": s.id, "status": s.status})
    if change:
        out = change([dict(x) for x in out])
        merged = []
        for x in out:                              # neighbouring free space is one box
            if merged and x["kind"] == "gap" and merged[-1]["kind"] == "gap":
                merged[-1]["size"] += x["size"]
            elif x["size"] > 0:
                merged.append(x)
        out = merged
    return out


def _sel(x, target):
    x["hl"] = x.get("id") == target
    return x


def _parse_size(v, default=None):
    if v is None or v == "":
        return default
    if isinstance(v, int):
        return v
    m = re.match(r"^\s*([\d.]+)\s*([kmgt]?)i?b?\s*$", str(v), re.I)
    if not m:
        raise Refused("not a size: %r (use bytes, or MB / GB)" % v)
    n = float(m.group(1))
    mul = {"": 1, "k": 1024, "m": MiB, "g": GiB, "t": 1024 * GiB}[m.group(2).lower()]
    return int(n * mul)


def check_label(label, fs):
    if label is None:
        return ""
    label = str(label)
    if any(c in label for c in "\n\r\t\"'\\/") and fs in ("vfat", "ntfs", "exfat"):
        raise Refused("A volume label cannot contain quotes, slashes or tabs.")
    n = FS_LABEL_MAX.get(fs, 32)
    if len(label.encode()) > n:
        raise Refused("A %s volume label can be at most %d characters." % (disks.FS_NAMES.get(fs, fs), n))
    return label.upper() if fs == "vfat" else label


def part_type(fs, pttype):
    if pttype == "dos":
        return {"ntfs": "0x07", "exfat": "0x07", "vfat": "0x0c"}.get(fs, "0x83")
    return GPT_LINUX if fs in ("ext4", "ext3", "ext2", "xfs", "btrfs") else GPT_BASIC


def format_opts(fs, label, quick=True):
    o = {"update_partition_type": True}
    if label:
        o["label"] = label
    if not quick:
        o["erase"] = "zero"
    if fs in ("ext4", "ext3", "ext2", "xfs", "btrfs"):
        o["take_ownership"] = True                 # the user owns the new file system's top folder
    return udisks.opts(**o)


def fs_choices(size):
    return [f for f in FS_CHOICES if not (f == "vfat" and size > FAT32_MAX)]


def make_plan(lay, action, target, params=None, client=None, inspect=True):
    params = dict(params or {})
    item = lay.item(target) or lay.find(target)
    if item is None:
        raise Refused("%s is not there (any more)." % target)
    if action == "new" and item.kind == "disk":
        gaps = [s for s in item.segments if s.kind == "gap"]
        if not gaps:
            raise Refused("%s has no unallocated space." % item.name)
        item = max(gaps, key=lambda g: g.size)
    if action not in TITLES:
        raise Refused("unknown action %r" % action)
    if action == "format":
        if params.get("reclaim_whole") and item.kind == "volume":
            action, item = "wipe", item.disk
        else:
            action, item = format_target(item)
    why = available(lay, item, action, client)
    if why:
        raise Refused(why)
    p = Plan(action, item, tier_of(item, action))
    p.params = params
    builder = globals()["_plan_" + action]
    builder(lay, p, item, params)
    if item.kind == "volume":
        p.before = [_sel(x, item.id) for x in segs_of(item.disk)]
    elif item.kind == "gap":
        p.before = [_sel(x, item.id) for x in segs_of(item.disk)]
    else:
        p.before = segs_of(item)
    if not p.after:
        p.after = [dict(x) for x in p.before]
    if p.tier == "B":
        p.confirm_word = confirm_word(item if item.kind != "gap" else item.disk, action)
    if inspect:
        p.warnings = warnings(lay, p)
        p.busy = busy_programs(lay, p.unmounts)
    return p


def confirm_word(item, action):
    if item.kind == "volume":
        return item.label or "Disk %d partition %d" % (item.disk.number, item.number)
    return item.model or item.name


# --- the builders: steps + after map ------------------------------------------------------
def _unmount_first(p, vols):
    for v in vols:
        if v.mounted:
            if v.unmount_why and not v.unmount_why.startswith("Not mounted"):
                raise Refused("%s cannot be unmounted first: %s" % (v.name, v.unmount_why))
            p.unmounts.append(v)
            p.steps.append(unmount_step(v))


def _plan_mount(lay, p, v, params):
    p.steps.append(ntfs_mount_steps(v))
    p.question = ""
    st = v.ntfs or {}
    if st.get("read_only"):
        p.read_only = True
        p.notice, p.how_to = st.get("message", ""), st.get("how_to", "")
        p.result_text = "%s is open read-only. %s" % (v.name, st.get("message", ""))
    elif st.get("state") == "dirty":
        p.notice, p.how_to = st.get("message", ""), st.get("how_to", "")


def _plan_repair(lay, p, v, params):
    was = v.mounted
    _unmount_first(p, [v])
    p.steps.append(_step(v.path, "Filesystem", "Repair", "(a{sv})", udisks.opts()))
    if was:
        p.steps.append(mount_step(v))
    st = v.ntfs or {}
    p.question = ("Check and Repair runs ntfsfix on %s: it fixes the usual problems, resets the journal and clears "
                  "the \u201cneeds a check\u201d mark. A full check of every file is chkdsk in the other OS.%s\n\nContinue?"
                  % (v.name, " It is unmounted while it runs and mounted again afterwards." if was else ""))
    if st.get("state") == "unclean":
        p.warnings_extra = [ntfs.REPAIR_WARN_UNCLEAN]
        p.question = ntfs.REPAIR_WARN_UNCLEAN + "\n\n" + p.question
    p.result_text = "%s was checked and repaired (ntfsfix)." % v.name


def _plan_unmount(lay, p, v, params):
    p.unmounts.append(v)
    p.steps.append(unmount_step(v))
    p.question = ("Unmount %s?\n\nPrograms using files on %s lose access to them until it is mounted again."
                  % (v.name, v.mount_point))


def _plan_format(lay, p, v, params):
    fs = params.get("fs") or ("ntfs" if v.fstype in ("ntfs", "ntfs3", "") else v.fstype)
    if fs not in FS_CHOICES:
        raise Refused("Disk Management formats as NTFS, exFAT, FAT32 or ext4, not %r." % fs)
    if fs == "vfat" and v.size > FAT32_MAX:
        raise Refused("FAT32 is offered for volumes up to 32 GB only: choose NTFS or exFAT.")
    label = check_label(params.get("label", v.label), fs)
    quick = str(params.get("quick", True)).lower() not in ("0", "false", "no", "off")
    p.params.update(fs=fs, label=label, quick=quick)
    remount = v.mounted
    _unmount_first(p, [v])
    p.steps.append(_step(v.path, "Block", "Format", "(sa{sv})", fs, format_opts(fs, label, quick)))
    if remount:
        p.steps.append(mount_step(v))

    def ch(segs):
        for x in segs:
            if x.get("id") == v.id:
                x.update(fs=disks.FS_NAMES.get(fs, fs), hl=True,
                         title=("%s  (%s:)" % (label, v.letter) if v.letter else label) or "New Volume")
        return segs
    p.after = segs_of(v.disk, ch)
    p.result_text = "%s formatted as %s%s." % (v.name, disks.FS_NAMES.get(fs, fs), (", label %s" % label) if label else "")


def _plan_delete(lay, p, v, params):
    _unmount_first(p, [v])
    p.steps.append(_step(v.path, "Partition", "Delete", "(a{sv})", udisks.opts()))

    def ch(segs):
        for x in segs:
            if x.get("id") == v.id:
                x.update(kind="gap", title="Unallocated", fs="", hl=True)
        return segs
    p.after = segs_of(v.disk, ch)
    p.result_text = "%s deleted." % v.name


def _plan_extend(lay, p, v, params):
    g = next_gap(v)
    add = _parse_size(params.get("amount"), g.size)
    if add <= 0 or add > g.size:
        raise Refused("You can add between 1 MB and %s." % disks.gb(g.size))
    add -= add % MiB
    new = v.size + add
    p.params.update(amount=add, new_size=new)
    if GROW[v.fstype] == "offline":
        _unmount_first(p, [v])
    p.steps.append(_step(v.path, "Partition", "Resize", "(ta{sv})", new, udisks.opts()))
    p.steps.append(_step(v.path, "Filesystem", "Resize", "(ta{sv})", 0, udisks.opts(),
                         text="%sFilesystem.Resize(0 = fill the partition)  on %s" % (udisks.I, v.path)))
    if p.unmounts:
        p.steps.append(mount_step(v))

    def ch(segs):
        for x in segs:
            if x.get("id") == v.id:
                x["size"] = new
                x["hl"] = True
            elif x.get("id") == g.id:
                x["size"] -= add
        return segs
    p.after = segs_of(v.disk, ch)
    p.result_text = "%s extended by %s to %s." % (v.name, disks.gb(add), disks.gb(new))


def _plan_shrink(lay, p, v, params):
    room = shrink_room(lay.source, v)
    p.params["room"] = room
    amount = _parse_size(params.get("amount"), room["max"])
    if amount <= 0 or amount > room["max"]:
        raise Refused("You can shrink %s by at most %s (%s)." % (v.name, disks.gb(room["max"]), room["how"]))
    amount -= amount % MiB
    new = v.size - amount
    p.params.update(amount=amount, new_size=new)
    if SHRINK[v.fstype] == "offline":
        _unmount_first(p, [v])
    p.steps.append(_step(v.path, "Filesystem", "Resize", "(ta{sv})", new, udisks.opts()))
    p.steps.append(_step(v.path, "Partition", "Resize", "(ta{sv})", new, udisks.opts()))
    if p.unmounts:
        p.steps.append(mount_step(v))

    def ch(segs):
        out = []
        for x in segs:
            out.append(x)
            if x.get("id") == v.id:
                x["size"] = new
                x["hl"] = True
                out.append({"kind": "gap", "title": "Unallocated", "size": amount, "id": "new-gap"})
        return out
    p.after = segs_of(v.disk, ch)
    p.result_text = "%s shrunk by %s to %s." % (v.name, disks.gb(amount), disks.gb(new))


def _plan_label(lay, p, v, params):
    label = check_label(params.get("label", ""), v.fstype)
    p.params["label"] = label
    online = v.fstype in LABEL_ONLINE
    if not online:
        _unmount_first(p, [v])
    p.steps.append(_step(v.path, "Filesystem", "SetLabel", "(sa{sv})", label, udisks.opts()))
    if p.unmounts:
        p.steps.append(mount_step(v))
    p.result_text = "%s renamed to %s." % (v.name, label or "(no label)")
    if v.mounted and v.label and v.mount_point.endswith("/" + v.label):
        p.warnings_extra = ["Its folder %s is named after the old label: after the next mount it is %s." % (
            v.mount_point, v.mount_point.rsplit("/", 1)[0] + "/" + (label or v.uuid))]


def fstab_path():
    return paths.test_env("NFUA_DISKMGMT_FSTAB", "") or "/etc/fstab"


def fstab_paths(v):
    """Mount folders /etc/fstab gives this volume (read only)."""
    keys = {"UUID=" + v.uuid, v.path, "PARTUUID=" + v.partuuid if v.partuuid else None,
            "LABEL=" + v.label if v.label else None}
    out = []
    try:
        with open(fstab_path(), encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and not parts[0].startswith("#") and parts[0] in keys:
                    out.append(parts[1].replace("\\040", " "))
    except OSError:
        pass
    return out


def check_mount_folder(lay, path):
    if not path or not os.path.isabs(path):
        raise Refused("Type the full path of an empty folder, such as /mnt/data.")
    path = os.path.normpath(path)
    for bad in ("/proc", "/sys", "/dev", "/run/user", "/boot", "/etc", "/usr", "/bin", "/sbin", "/lib", "/var"):
        if path == bad or path.startswith(bad + "/"):
            raise Refused("%s is a system folder: choose an empty folder elsewhere." % path)
    if path in disks.SYSTEM_MOUNTS:
        raise Refused("%s is a system folder." % path)
    real = lay.source.real(path)
    if not os.path.isdir(real):
        raise Refused("The folder %s does not exist: create an empty folder first." % path)
    if os.listdir(real):
        raise Refused("You can mount a drive only in an empty folder; %s is not empty." % path)
    for v in lay.volumes:
        if path in v.mounts:
            raise Refused("%s already has a volume mounted in it." % path)
    return path


def _plan_paths(lay, p, v, params):
    op = params.get("op") or ("add" if params.get("path") else "")
    if op not in ("add", "remove"):
        raise Refused("Change Drive Letter and Paths: give op=add path=/folder or op=remove path=/folder.")
    p.question = ""
    if op == "add":
        path = check_mount_folder(lay, params.get("path"))
        p.params.update(op="add", path=path)
        item = {"fsname": "UUID=" + v.uuid, "dir": path, "type": "auto", "opts": "nofail,x-gvfs-show",
                "freq": 0, "passno": 0}

        def values(objs, client, item=item):
            return (("fstab", {"fsname": udisks._ay(item["fsname"]), "dir": udisks._ay(item["dir"]),
                               "type": udisks._ay(item["type"]), "opts": udisks._ay(item["opts"]),
                               "freq": udisks.GLib.Variant("i", 0), "passno": udisks.GLib.Variant("i", 0)}),
                    udisks.opts())
        p.steps.append(_step(v.path, "Block", "AddConfigurationItem", "((sa{sv})a{sv})",
                             ("fstab", item), {}, resolve=values,
                             text="%sBlock.AddConfigurationItem(('fstab', {fsname: 'UUID=%s', dir: %r, type: "
                                  "'auto', opts: 'nofail,x-gvfs-show', freq: 0, passno: 0}), {})  on %s"
                                  % (udisks.I, v.uuid, path, v.path)))
        p.result_text = "%s gets the path %s (used at its next mount)." % (v.name, path)
    else:
        path = os.path.normpath(params.get("path") or "")
        if path not in fstab_paths(v):
            raise Refused("%s has no path %s in /etc/fstab." % (v.name, path or "(none given)"))
        p.params.update(op="remove", path=path)

        def values(objs, client, path=path, dev=v.path):
            bp = client.block_path(dev, objs)
            for kind, d in objs[bp].get(udisks.I + "Block", {}).get("Configuration", []):
                if kind == "fstab" and udisks._from_ay(d.get("dir")) == path:
                    return (("fstab", {k: _variant_of(k, x) for k, x in d.items()}), udisks.opts())
            raise udisks.UdisksError("the fstab entry for %s is gone" % path)
        p.steps.append(_step(v.path, "Block", "RemoveConfigurationItem", "((sa{sv})a{sv})", ("fstab", path), {},
                             resolve=values, text="%sBlock.RemoveConfigurationItem(('fstab', {dir: %r, ...}), {})  on %s"
                             % (udisks.I, path, v.path)))
        p.result_text = "The path %s of %s is removed (the volume stays as it is)." % (path, v.name)


def _plan_automount(lay, p, v, params):
    import automount
    import dmservice
    st = params.get("status") if isinstance(params.get("status"), dict) else automount.status(v)
    if "enabled" in params:
        enabled = str(params["enabled"]).lower() not in ("0", "false", "no", "off", "")
    else:
        enabled = not st["enabled"]
    if st.get("critical"):
        raise Refused("Refused: critical system or swap mount cannot be modified.")
    if enabled and st.get("custom"):
        raise Refused(st["why"])
    mp = st["mountpoint"] if enabled else st["configured_mountpoint"]
    p.params.update(enabled=enabled, uuid=v.uuid, mountpoint=mp, base=st["base"])
    p.question = ""
    p.steps.append(Step(v.path, dmservice.IFACE, "SetFstabAutomount", "(ssbs)",
                        (v.uuid, mp if enabled else "", enabled, st["base"]),
                        text="%s.SetFstabAutomount(uuid=%r, mountpoint=%r, enabled=%s)  on /etc/fstab"
                             % (dmservice.IFACE, v.uuid, mp if enabled else "", enabled)))
    if enabled:
        p.result_text = "%s will mount automatically at startup under %s." % (v.name, mp)
    else:
        p.result_text = "Removed automatic startup mount for %s." % v.name


def _norm_letter(val):
    s = str(val or "").strip().rstrip(":").upper()
    if s in ("", "-", "NONE"):
        return ""
    return s if len(s) == 1 and "A" <= s <= "Z" else ""


def _plan_letter(lay, p, v, params):
    import letters
    want = str(params.get("letter") or "").strip().rstrip(":").upper()
    if want == "NONE":
        want = "none"
    if want != "none" and (len(want) != 1 or not "A" <= want <= "Z"):
        raise Refused("A drive letter is one of A to Z (or none to remove it).")
    swap = str(params.get("swap", "")).lower() in ("1", "true", "yes", "on") if isinstance(params.get("swap"), str) else bool(params.get("swap"))
    info = letters.read()
    if info is None:
        raise Refused(letters.UNAVAILABLE)
    entry = next((x for x in info["drives"] if x.get("dev") == v.path), None)
    current = _norm_letter(entry.get("letter") if entry is not None else v.letter)
    if want == "none" and not current:
        raise Refused("%s has no drive letter to remove." % v.name)
    if want != "none" and want == current:
        raise Refused("%s already has the drive letter %s:." % (v.name, want))
    other = None
    if want != "none":
        other = next((x for x in info["drives"]
                      if _norm_letter(x.get("letter")) == want and x.get("dev") != v.path), None)
        is_sys = (want == "C") or (other is not None and (
            other.get("key") == "/" or other.get("kind") == "os" or other.get("mount") == "/"
        ))
        if is_sys:
            if swap:
                raise Refused("Drive letter C: belongs to the system volume and cannot be swapped.")
            raise Refused("Drive letter C: belongs to the system volume: pick a free one.")
        if want not in info["free"] or other is not None:
            if not swap or other is None:
                raise Refused("Drive letter %s: is already taken: pick a free one." % want)
            other_dev = other.get("dev")
            if (other.get("network") or not other_dev
                    or other.get("kind") == "optical" or str(other_dev).startswith("/dev/sr")):
                raise Refused("Drive letter %s: belongs to a network share, mapped folder, or optical drive and cannot be swapped here." % want)
            other_target = str(other_dev)
            other_name = other.get("label") or other.get("key") or other_target
            p.params.update(letter=want, current=current, swap=True,
                            swap_with=other_target, swap_other_name=other_name)
            if current:
                p.question = ("Swap drive letters between %s (%s:) and %s (%s:)?\n\n%s"
                              % (v.name, current, other_name, want, LETTER_QUESTION))
            else:
                p.question = ("Move drive letter %s: from %s to %s (leaving %s without a drive letter)?\n\n%s"
                              % (want, other_name, v.name, other_name, LETTER_QUESTION))
            p.steps.append(Step(other_target, "explorer", "set-letter", "", (other_target, "none"),
                                text="explorer --set-letter %s none  (free %s: for swap)" % (other_target, want)))
            p.steps.append(Step(v.path, "explorer", "set-letter", "", (v.path, want),
                                text="explorer --set-letter %s %s  (the Explorer's letter: no udisks call, "
                                     "no password)" % (v.path, want)))
            if current:
                p.steps.append(Step(other_target, "explorer", "set-letter", "", (other_target, current),
                                    text="explorer --set-letter %s %s  (complete swap)" % (other_target, current)))
            p.result_text = ("Swapped drive letters: %s is now %s: and %s is now %s:." % (
                v.label or v.path, want, other_name, current) if current else
                "%s: drive letter %s: (unassigned from %s)." % (v.name, want, other_name))
        else:
            p.params.update(letter=want, current=current, swap=False)
            p.question = LETTER_QUESTION if current else ""
            p.steps.append(Step(v.path, "explorer", "set-letter", "", (v.path, want),
                                text="explorer --set-letter %s %s  (the Explorer's letter: no udisks call, "
                                     "no password)" % (v.path, want)))
            p.result_text = "%s: drive letter %s:." % (v.name, want)
    else:
        p.params.update(letter=want, current=current, swap=False)
        p.question = LETTER_QUESTION if current else ""
        p.steps.append(Step(v.path, "explorer", "set-letter", "", (v.path, want),
                            text="explorer --set-letter %s %s  (the Explorer's letter: no udisks call, "
                                 "no password)" % (v.path, want)))
        p.result_text = "%s: drive letter removed (still reachable by its path)." % v.name
    if v.uuid:
        if v.label:
            p.warnings_extra = ["The letter follows its UUID %s (not the label %s): renaming the volume keeps "
                                "the same letter." % (v.uuid, v.label)]
        else:
            p.warnings_extra = ["The letter follows its UUID %s (it has no label), not the partition: a volume "
                                "with the same UUID gets the same letter." % v.uuid]
    else:
        p.warnings_extra = ["The letter follows the volume's label %s (it has no UUID)." % v.label]

    def ch(segs, title=v.label, want=want):
        for x in segs:
            if x.get("id") == v.id:
                x["title"] = ("%s  (%s:)" % (title, want)).strip() if want != "none" else (title or v.name)
                x["hl"] = True
        return segs
    p.after = segs_of(v.disk, ch)


def _variant_of(key, x):
    if key in ("freq", "passno"):
        return udisks.GLib.Variant("i", int(x))
    return udisks._ay(udisks._from_ay(x))


def _plan_active(lay, p, v, params):
    for o in v.disk.volumes:
        if o is not v and "Active" in o.flags:
            p.steps.append(_step(o.path, "Partition", "SetFlags", "(ta{sv})", 0, udisks.opts()))
    p.steps.append(_step(v.path, "Partition", "SetFlags", "(ta{sv})", 0x80, udisks.opts()))
    p.result_text = "%s is now the active partition of %s." % (v.name, v.disk.name)


def _plan_new(lay, p, g, params):
    d = g.disk
    size = _parse_size(params.get("size"), g.size)
    if size < 8 * MiB or size > g.size:
        raise Refused("The size must be between 8 MB and %s." % disks.gb(g.size))
    size -= size % MiB
    fs = params.get("fs") or "ntfs"
    if fs not in FS_CHOICES:
        raise Refused("Disk Management formats as NTFS, exFAT, FAT32 or ext4, not %r." % fs)
    if fs == "vfat" and size > FAT32_MAX:
        raise Refused("FAT32 is offered for volumes up to 32 GB only: choose NTFS or exFAT.")
    label = check_label(params.get("label", "New Volume"), fs)
    quick = str(params.get("quick", True)).lower() not in ("0", "false", "no", "off")
    path = params.get("path")
    if path:
        path = check_mount_folder(lay, path)
    offset = g.start * d.sector
    p.params.update(size=size, fs=fs, label=label, quick=quick, offset=offset, path=path or "")
    p.steps.append(_step(d.path, "PartitionTable", "CreatePartitionAndFormat", "(ttssa{sv}sa{sv})",
                         offset, size, part_type(fs, d.pttype), "", udisks.opts(), fs,
                         format_opts(fs, label, quick)))
    p.question = ""

    def ch(segs):
        out = []
        for x in segs:
            if x.get("id") == g.id:
                out.append({"kind": "volume", "title": label or "New Volume", "fs": disks.FS_NAMES.get(fs, fs),
                            "size": size, "id": "new", "hl": True})
                out.append({"kind": "gap", "title": "Unallocated", "size": g.size - size, "id": "rest"})
            else:
                out.append(x)
        return out
    p.after = segs_of(d, ch)
    p.result_text = "New %s volume %s (%s) on %s." % (disks.FS_NAMES.get(fs, fs), label, disks.gb(size), d.name)


def _plan_initialize(lay, p, d, params):
    style = (params.get("style") or "gpt").lower()
    style = {"mbr": "dos"}.get(style, style)
    if style not in ("gpt", "dos"):
        raise Refused("Partition style must be GPT or MBR.")
    p.params["style"] = style
    p.question = ""
    p.steps.append(_step(d.path, "Block", "Format", "(sa{sv})", style, udisks.opts()))
    p.after = [{"kind": "gap", "title": "Unallocated", "size": d.size, "id": "all"}]
    p.result_text = "%s initialized as %s." % (d.name, "GPT" if style == "gpt" else "MBR")


def _plan_convert(lay, p, d, params):
    style = "dos" if d.pttype == "gpt" else "gpt"
    p.params["style"] = style
    _unmount_first(p, d.volumes)
    if not d.volumes:
        p.question = ""
    p.steps.append(_step(d.path, "Block", "Format", "(sa{sv})", style, udisks.opts()))
    p.after = [{"kind": "gap", "title": "Unallocated", "size": d.size, "id": "all"}]
    p.title = "Convert to %s Disk" % ("MBR" if style == "dos" else "GPT")
    p.result_text = "%s converted to %s%s." % (d.name, "GPT" if style == "gpt" else "MBR",
                                               ": every volume on it is gone" if d.volumes else "")


def wipe_fs_default(d):
    return "exfat"


def _plan_wipe(lay, p, d, params):
    fs = params.get("fs") or wipe_fs_default(d)
    if fs not in FS_CHOICES:
        raise Refused("Disk Management formats as NTFS, exFAT, FAT32 or ext4, not %r." % fs)
    style = "gpt" if d.size > GPT_ABOVE else "dos"
    offset = MiB
    size = d.size - offset - (MiB if style == "gpt" else 0)
    size -= size % MiB
    if size < 8 * MiB:
        raise Refused("The drive is too small for a volume.")
    if fs == "vfat" and size > FAT32_MAX:
        raise Refused("FAT32 is offered for drives up to 32 GB only: choose exFAT or NTFS.")
    label = check_label(params.get("label", "USB"), fs)
    quick = str(params.get("quick", True)).lower() not in ("0", "false", "no", "off")
    p.params.update(fs=fs, label=label, quick=quick, style=style, size=size, scope="whole disk")
    p.title = TITLES["wipe"]
    _unmount_first(p, d.volumes)
    p.steps.append(_step(d.path, "Block", "Format", "(sa{sv})", style, udisks.opts()))
    p.steps.append(_step(d.path, "PartitionTable", "CreatePartitionAndFormat", "(ttssa{sv}sa{sv})",
                         offset, size, part_type(fs, style), "", udisks.opts(), fs,
                         format_opts(fs, label, quick)))
    first = d.path + ("p1" if d.path[-1].isdigit() else "1")
    p.steps.append(_step(first, "Filesystem", "Mount", "(a{sv})", udisks.opts()))
    gone = ", ".join("%s (%s, %s)" % (v.name, v.fs_name or "no file system", disks.gb(v.size)) for v in d.volumes)
    p.question = ("This erases the whole USB drive %s (%s): every partition on it%s and everything on them. "
                  "It gets one %s volume over the full size. Continue?"
                  % (d.display_model, disks.gb(d.size), (" (%s)" % gone) if gone else "", disks.FS_NAMES.get(fs, fs)))
    p.after = [{"kind": "volume", "title": label or "New Volume", "fs": disks.FS_NAMES.get(fs, fs),
                "size": size, "id": "new", "hl": True}]
    p.result_text = "%s cleaned and formatted: one %s volume%s (%s)." % (
        d.display_model, disks.FS_NAMES.get(fs, fs), (" " + label) if label else "", disks.gb(size))


def _plan_offline(lay, p, d, params):
    _unmount_first(p, d.volumes)
    p.steps.append(_step("drive:" + d.path, "Drive", "PowerOff", "(a{sv})", udisks.opts(),
                         text="%sDrive.PowerOff({})  on the drive of %s" % (udisks.I, d.path)))
    p.after = []
    p.result_text = "%s is offline (powered off). Plug it in again to use it." % d.name


# --------------------------------------------------------------------------------- what is on it
def du(path, timeout=60):
    """Apparent size of a folder in bytes (None when it could not be measured in time)."""
    try:
        r = subprocess.run(["du", "-s", "-B1", "--apparent-size", "--one-file-system", path],
                           capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return int(r.stdout.split()[0]) if r.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def size_text(n):
    if n is None:
        return "size not measured"
    if n >= GiB:
        return "%.1f GB" % (n / GiB) if n < 100 * GiB else "%d GB" % round(n / GiB)
    return "%d MB" % max(1, round(n / MiB))


def _mount_with(lay, v, folder):
    for m in v.mounts:
        if os.path.exists(os.path.join(lay.source.real(m), folder)):
            return m
    return v.mount_point


def keep_lines(lay, v, folder):
    """The keep folder by name with its size, and its big copies by name. The copies share files
    (hard links), so the total is measured once over the whole folder, not added up."""
    top = os.path.join(lay.source.real(_mount_with(lay, v, folder)), folder)
    kids = []
    try:
        names = sorted(os.listdir(top))
    except OSError:
        names = []
    small = 0
    for n in names:
        fp = os.path.join(top, n)
        if not os.path.isdir(fp) or os.path.islink(fp):
            continue
        s = du(fp)
        if s is not None and s >= 10 * GiB:
            kids.append("%s (%s)" % (n, size_text(s)))
        else:
            small += 1
    more = ("; %d smaller snapshot%s" % (small, "" if small == 1 else "s")) if small else ""
    line = "Your backup folder %s, which you asked to keep (%s in all; its copies share files): %s%s." % (
        folder, size_text(du(top)), ", ".join(kids) or "no big copies", more)
    note = getattr(lay, "keep_notes", {}).get(folder)
    if note:
        line += " " + note
    return line


def _volume_lines(lay, v, action):
    out = []
    c = v.contents
    if c.get("os"):
        esp = next((x for x in v.disk.volumes if x.is_efi), None)
        out.append("An installed system: %s%s." % (c["os"], (", started through %s" % esp.name) if esp else ""))
    if c.get("other_os"):
        out.append("An installed OS (its System32 folder is on %s)." % v.name)
    for k in c.get("keep", []):
        out.append(keep_lines(lay, v, k))
    for k in c.get("steam", []):
        out.append("A Steam library: %s (%s)." % (k, size_text(du(os.path.join(lay.source.real(_mount_with(lay, v, k)), k)))))
    if v.is_efi:
        out.append("An EFI System Partition: the boot loaders of %s." % (
            {"linux": "the Linux system on this disk", "other_os": "the other OS on this disk"}.get(v.disk.boots, "this disk")))
    shortcut = lay.reboot.get((v.partuuid or "").lower())
    if not shortcut and not v.is_efi:
        esp = next((x for x in v.disk.volumes if x.is_efi and (x.partuuid or "").lower() in lay.reboot), None)
        if esp is not None and (c.get("os") or c.get("other_os")):
            shortcut = lay.reboot[esp.partuuid.lower()]
    if shortcut:
        out.append("The shortcut \"Restart to %s\" (%s %s) and the firmware's boot entry for this "
                   "system stop working." % (lay.reboot_names.get(shortcut, shortcut), lay.reboot_cmd, shortcut))
    if v.used:
        out.append("%s of data (%s, %s)." % (size_text(v.used), v.name, v.fs_name))
    return out


STORAGE_BRANDS = ("INTEL", "SAMSUNG", "CRUCIAL", "KINGSTON", "SEAGATE", "TOSHIBA", "SANDISK", "HITACHI",
                  "HGST", "MICRON", "HYNIX", "SABRENT", "CORSAIR", "ADATA", "TRANSCEND", "WD", "WDC")


def _label_brand(v):
    """A drive brand named in the volume's label that is not the brand of its own disk (a label
    kept from a clone of another drive), or None."""
    words = set(re.split(r"[^A-Z0-9]+", (v.label or "").upper()))
    model = set(re.split(r"[^A-Z0-9]+", (getattr(v.disk, "model", "") or "").upper()))
    for b in STORAGE_BRANDS:
        if b in words and b not in model and not ({"WD", "WDC"} & model and b in ("WD", "WDC")):
            return b.title() if len(b) > 3 else b
    return None


def warnings(lay, p):
    it = p.item
    if p.action in ("mount", "new", "initialize", "paths", "letter", "automount"):
        return list(getattr(p, "warnings_extra", []))
    vols = [it] if it.kind == "volume" else (it.volumes if it.kind == "disk" else [])
    out = []
    for v in vols:
        lines = _volume_lines(lay, v, p.action)
        if len(vols) > 1 and lines:
            lines = ["%s: %s" % (v.name, lines[0])] + lines[1:]
        out += lines
    brand = _label_brand(it) if it.kind == "volume" else None
    if brand:
        out.insert(0, "Note: the label says \"%s\", but this volume is on %s (%s), not on a %s disk." % (
            it.label, it.disk.name, it.disk.display_model, brand))
    return out + list(getattr(p, "warnings_extra", []))


def busy_programs(lay, vols, limit=12):
    """Programs (this user's) with a file or folder open on these volumes: [(pid, name, volume)]."""
    want = [(lay.source.real(m).rstrip("/") + "/", v.name) for v in vols for m in v.mounts]
    if not want:
        return []
    out = []
    proc = lay.source.proc
    try:
        pids = [int(x) for x in os.listdir(proc) if x.isdigit()]
    except OSError:
        return []
    me = os.getpid()
    for pid in pids:
        if pid == me:
            continue
        base = os.path.join(proc, str(pid))
        links = []
        try:
            links.append(os.readlink(os.path.join(base, "cwd")))
            for fd in os.listdir(os.path.join(base, "fd")):
                try:
                    links.append(os.readlink(os.path.join(base, "fd", fd)))
                except OSError:
                    pass
        except OSError:
            continue
        hit = next((name for top, name in want for ln in links if (ln + "/").startswith(top)), None)
        if hit:
            try:
                with open(os.path.join(base, "comm")) as f:
                    comm = f.read().strip()
            except OSError:
                comm = "?"
            out.append((pid, comm, hit))
            if len(out) >= limit:
                break
    return out


# --------------------------------------------------------------------------------- shrink room
SBIN = "/usr/sbin:/sbin:/usr/bin:/bin"


def fs_minimum(fstype, target):
    """The file system's own minimum size in bytes from its tool (read only: resize2fs -P,
    ntfsresize --info --no-action). `target` is a device, or an image file in tests. None when the
    tool cannot tell (a normal user cannot read a disk device)."""
    if udisks.in_harness():
        img = paths.test_env("NFUA_DISKMGMT_IMAGES", "")
        rt = os.path.realpath(target)
        if not img or not rt.startswith(os.path.realpath(img) + "/") or not os.path.isfile(rt):
            return None                     # tests: image files in the throwaway folder only
    try:
        if fstype in ("ext2", "ext3", "ext4"):
            tool = shutil.which("resize2fs", path=SBIN)
            dump = shutil.which("dumpe2fs", path=SBIN)
            if not tool or not dump:
                return None
            r = subprocess.run([tool, "-P", target], capture_output=True, text=True, timeout=60,
                               stdin=subprocess.DEVNULL)
            m = re.search(r"minimum size of the filesystem:\s*(\d+)", r.stdout)
            h = subprocess.run([dump, "-h", target], capture_output=True, text=True, timeout=60,
                               stdin=subprocess.DEVNULL)
            b = re.search(r"^Block size:\s*(\d+)", h.stdout, re.M)
            return int(m.group(1)) * int(b.group(1)) if m and b else None
        if fstype in ("ntfs", "ntfs3"):
            tool = shutil.which("ntfsresize", path=SBIN)
            if not tool:
                return None
            r = subprocess.run([tool, "--info", "--force", "--no-action", target], capture_output=True,
                               text=True, timeout=120, stdin=subprocess.DEVNULL)
            m = re.search(r"You might resize at (\d+) bytes", r.stdout)
            return int(m.group(1)) if m else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return None


def shrink_room(source, v):
    """The Shrink numbers: {"size", "max", "min_size", "how"} in bytes."""
    img = paths.test_env("NFUA_DISKMGMT_IMAGES", "")
    target = os.path.join(img, v.kname + ".img") if img and os.path.exists(os.path.join(img, v.kname + ".img")) else v.path
    mn = fs_minimum(v.fstype, target)
    how = "from %s" % ("resize2fs -P" if v.fstype.startswith("ext") else "ntfsresize --info") if mn else ""
    if mn is None:
        if v.used is not None:
            mn = int(v.used * 1.10) + 64 * MiB
            how = "estimate: used space + 10 %; the exact minimum needs administrator"
        else:
            mn = v.size
            how = "unknown: mount the volume so its used space can be read"
    mn = min(v.size, -(-mn // MiB) * MiB)
    return {"size": v.size, "min_size": mn, "max": max(0, v.size - mn), "how": how}


# --------------------------------------------------------------------------------- running
def log_path():
    p = paths.test_env("NFUA_DISKMGMT_CHANGES_LOG", "")
    if p:
        return p
    return wire.config_dir("changes.log")


def _brief(segs):
    return " | ".join("%s%s %s" % (x["title"], (" " + x["fs"]) if x.get("fs") else "", disks.gb(x["size"]))
                      for x in segs)


def log_change(result, action, subject, tier, before="", after="", detail=""):
    p = log_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    line = "\t".join([time.strftime("%Y-%m-%d %H:%M:%S"), result, "tier " + (tier or "-"), action, subject,
                      "before: " + before, "after: " + after, detail.replace("\n", " ").replace("\t", " ")])
    with open(p, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line


def log_plan(result, p, detail=""):
    return log_change(result, p.action, p.subject, p.tier, _brief(p.before), _brief(p.after), detail)


def execute(plan, client=None, source=None, progress=None):
    """Send the plan's udisks calls. Blocks (worker thread). Returns (ok, message)."""
    if plan.action == "letter":
        return _execute_letter(plan, source)
    if plan.action == "automount":
        return _execute_automount(plan, source)
    client = client or udisks.Client()
    why = udisks.gate(client)
    if why:
        log_plan("refused", plan, why)
        return False, why
    try:
        fresh_lay = disks.Layout(source, read_smart=False)
        fresh = make_plan(fresh_lay, plan.action, plan.target, plan.params, client=None, inspect=False)
    except Refused as e:
        log_plan("refused", plan, str(e))
        return False, str(e)
    except Exception as e:
        log_plan("refused", plan, "could not read the disks again: %s" % e)
        return False, "Could not read the disks again: %s" % e
    if fresh.finger() != plan.finger() or fresh.dry_run() != plan.dry_run():
        msg = "The disk changed since this was planned: nothing was done. Look again and retry."
        log_plan("refused", plan, msg)
        return False, msg
    try:
        objs = client.objects()
    except udisks.UdisksError as e:
        log_plan("failed", plan, str(e))
        return False, str(e)
    done = 0
    for st in fresh.steps:
        if progress:
            progress(done, len(fresh.steps), st.text)
        try:
            if st.method == "Mount" and done and fresh.steps[done - 1].method in ("Format", "CreatePartitionAndFormat"):
                objs = client.objects()
            path = st.object_path(client, objs)
            values = st.resolve(objs, client) if st.resolve else st.values
            try:
                if plan.action == "wipe" and st.method == "Format":
                    r = _wipe_format(plan, fresh, st, path, values, client, source)
                else:
                    r = client.call(path, st.iface, st.method, udisks.GLib.Variant(st.sig, values),
                                    reply={"Mount": "(s)", "Repair": "(b)"}.get(st.method))
            except udisks.UdisksError as e1:
                if st.method == "Mount" and getattr(e1, "name", "") == "AlreadyMounted":
                    # a desktop automounter was quicker: mounted is what was wanted
                    m = re.search(r"already mounted at [`'\u2018\"]?([^`'\u2019\"]+)", str(e1))
                    plan.mounted_at = m.group(1).rstrip(".") if m else ""
                    done += 1
                    continue
                if st.alt is None or (st.alt_when is not None and not st.alt_when.search(str(e1))):
                    raise
                r = client.call(path, st.alt.iface, st.alt.method, udisks.GLib.Variant(st.alt.sig, st.alt.values),
                                reply="(s)")
                _fell_back(plan, st, str(e1))
            if st.method == "Repair" and r and r[0] is False:
                plan.result_text = ("ntfsfix could not repair everything on %s: run chkdsk in the other OS (chkdsk X: /f)."
                                    % plan.item.name)
        except udisks.UdisksError as e:
            if st.method == "Mount" and done and done == len(fresh.steps) - 1:
                log_plan("done", plan, "but mounting again failed: %s" % e)
                return True, "%s Mounting it again failed: %s" % (plan.result_text, e)
            log_plan("failed", plan, "step %d/%d %s: %s" % (done + 1, len(fresh.steps), st.method, e))
            if plan.action == "wipe":
                return False, _wipe_failed(plan, fresh, st, e, done, client, source)
            return False, str(e) + ("" if not done else " (%d of %d steps were done)" % (done, len(fresh.steps)))
        done += 1
        if st.method in ("Delete", "Format", "Resize", "CreatePartitionAndFormat", "SetLabel"):
            objs = client.objects()
    at = getattr(plan, "mounted_at", None)
    if at is not None:
        plan.result_text = (plan.result_text or "Done.") + (" It is mounted at %s." % at if at else " It is mounted.")
    log_plan("done", plan, "; ".join(fresh.dry_run()) + ("" if at is None else
                                                          " (already mounted%s by the desktop)" % (" at " + at if at else "")))
    return True, plan.result_text or "Done."


# --- Clean and Format: the whole-disk wipe races udev and automounters ------------------------
WIPE_BACKOFF = (0.5, 1.0, 2.0, 3.0)          # retries of a busy wipe (about 6.5 s in all)


def _busy(e):
    t = str(e).lower()
    return getattr(e, "name", "") == "DeviceBusy" or "busy" in t


def _settle(client, plan):
    """After the unmounts: let udev finish re-probing the drive (its blkid runs hold the partition
    nodes open for a moment, and udisks opens the whole disk O_EXCL). Real udev only; the stand-in
    has none."""
    if client.standin:
        return
    try:
        subprocess.run(["udevadm", "settle", "--timeout=5"], capture_output=True, timeout=8,
                       stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        time.sleep(1.0)


def _unmount_again(plan, client, source):
    """A desktop automounter may mount a partition again right after it was unmounted: unmount
    whatever of this drive is mounted now (fresh reading). Returns the volumes unmounted."""
    lay = disks.Layout(source, read_smart=False, read_ntfs=False)
    d = lay.find(plan.disk.path)
    out = []
    if d is None or d.kind != "disk":
        return out
    objs = client.objects()
    for v in d.volumes:
        if v.mounted:
            client.call(client.block_path(v.path, objs), udisks.I + "Filesystem", "Unmount",
                        udisks.GLib.Variant("(a{sv})", (udisks.opts(),)))
            out.append(v.path)
    return out


def _wipe_format(plan, fresh, st, path, values, client, source):
    """Block.Format of the whole drive, after udev settled, retried while the drive is busy."""
    plan.wipe_tries = []
    for i in range(len(WIPE_BACKOFF) + 1):
        _settle(client, plan)
        try:
            again = _unmount_again(plan, client, source)
        except udisks.UdisksError as e:
            again = ["(could not unmount again: %s)" % e]
        if again:
            plan.wipe_tries.append("mounted again by the desktop: %s" % ", ".join(again))
        try:
            return client.call(path, st.iface, st.method, udisks.GLib.Variant(st.sig, values))
        except udisks.UdisksError as e:
            if not _busy(e) or i == len(WIPE_BACKOFF):
                raise
            plan.wipe_tries.append("try %d: busy" % (i + 1))
            time.sleep(WIPE_BACKOFF[i] * float(paths.test_env("NFUA_DISKMGMT_BACKOFF_SCALE", "1")))
    raise udisks.UdisksError("busy")                 # not reached


def sys_root():
    return paths.test_env("NFUA_DISKMGMT_SYS", "") or "/sys"


def holders(d):
    """What the kernel says holds the drive or its partitions (device mapper, RAID, loop...)."""
    out = []
    base = os.path.join(sys_root(), "block", d.kname)
    for sub in [""] + [v.kname for v in d.volumes if getattr(v, "kname", None)]:
        h = os.path.join(base, sub, "holders")
        try:
            out += ["%s held by %s" % (sub or d.kname, x) for x in sorted(os.listdir(h))]
        except OSError:
            pass
    return out


def _wipe_failed(plan, fresh, st, e, done, client, source):
    """The message for a failed Clean and Format: what failed, why (busy: what holds it), what was
    put back, what to try. Mounts again what it unmounted when the drive was left unchanged."""
    d = plan.disk
    lines = ["%s could not be cleaned and formatted." % d.display_model]
    busy = _busy(e)
    if busy:
        lines.append("Reason: the drive stayed busy (\u201cDevice or resource busy\u201d) after %d tries over "
                     "about %d s. (udisks: %s)" % (len(WIPE_BACKOFF) + 1, round(sum(WIPE_BACKOFF)), e))
    else:
        lines.append("Reason: %s" % e)
    seen = []
    try:
        lay = disks.Layout(source, read_smart=False, read_ntfs=False)
        dn = lay.find(d.path)
        if dn is not None and dn.kind == "disk":
            seen += ["%s is mounted at %s" % (v.name, v.mount_point) for v in dn.volumes if v.mounted]
            seen += holders(dn)
            seen += ["%s (pid %d) has files open on %s" % (n, pid, vol)
                     for pid, n, vol in busy_programs(lay, [v for v in dn.volumes if v.mounted])]
    except Exception:                                 # noqa: BLE001 - the message must still come
        pass
    if getattr(plan, "wipe_tries", None):
        seen += plan.wipe_tries
    if seen:
        lines.append("Seen: " + "; ".join(seen) + ".")
    unchanged = st.method == "Format"
    if unchanged:
        back = []
        for v in fresh.unmounts:
            try:
                objs = client.objects()
                client.call(client.block_path(v.path, objs), udisks.I + "Filesystem", "Mount",
                            udisks.GLib.Variant("(a{sv})", (udisks.opts(),)), reply="(s)")
                back.append(v.name)
            except udisks.UdisksError:
                pass
        lines.append("Nothing on the drive was changed%s." % ((" (%s mounted again)" % ", ".join(back)) if back else ""))
    else:
        lines.append("%d of %d steps were done: the drive has a new empty partition table; run Clean and "
                     "Format again." % (done, len(fresh.steps)))
    if busy:
        lines.append("What to try: close windows and programs showing the drive, unplug it and plug it back in, "
                     "wait a few seconds, then run Format again.")
    return "\n".join(lines)


def _fell_back(plan, step, error):
    """The first Mount failed and its fallback worked: say so (and why) after it."""
    if step.alt_when is not None:                 # the other OS owns it after all: now read-only
        plan.read_only = True
        plan.notice = ntfs.MSG_UNCLEAN
        plan.how_to = ntfs.HOW_TO
        plan.result_text = "%s is open read-only. %s" % (plan.item.name, ntfs.MSG_UNCLEAN)
    log_plan("note", plan, "first mount failed (%s); fallback used: %s" % (error, step.alt.text))


def _execute_automount(plan, source=None):
    import automount
    why = automount.gate()
    if why:
        log_plan("refused", plan, why)
        return False, why
    try:
        fresh = make_plan(disks.Layout(source, read_smart=False), plan.action, plan.target, plan.params,
                          inspect=False)
    except Refused as e:
        log_plan("refused", plan, str(e))
        return False, str(e)
    if fresh.finger() != plan.finger() or fresh.dry_run() != plan.dry_run():
        msg = "The volume or /etc/fstab changed since this was planned: nothing was done. Look again and retry."
        log_plan("refused", plan, msg)
        return False, msg
    ok, msg = automount.set_automount(fresh.item, fresh.params["enabled"], base=plan.params.get("base"))
    log_plan("done" if ok else "failed", plan, "%s -> %s" % (fresh.dry_run()[0], msg))
    return ok, msg


def _execute_letter(plan, source=None):
    import letters
    why = letters.gate()
    if why:
        log_plan("refused", plan, why)
        return False, why
    try:
        fresh = make_plan(disks.Layout(source, read_smart=False), plan.action, plan.target, plan.params,
                          inspect=False)
    except Refused as e:
        log_plan("refused", plan, str(e))
        return False, str(e)
    if fresh.finger() != plan.finger() or fresh.dry_run() != plan.dry_run():
        msg = "The volume changed since this was planned: nothing was done. Look again and retry."
        log_plan("refused", plan, msg)
        return False, msg
    if fresh.params.get("swap"):
        ok, text = letters.swap_letters(
            fresh.item.path,
            fresh.params["letter"],
            fresh.params["swap_with"],
            fresh.params.get("current", ""),
        )
    else:
        dev, want = fresh.steps[0].values
        ok, text = letters.set_letter(dev, want)
    log_plan("done" if ok else "failed", plan, "%s -> %s" % ("; ".join(fresh.dry_run()), text))
    return ok, (plan.result_text if ok else text)


def plan_text(p):
    lines = ["%s: %s" % (p.title, p.subject), "Tier %s%s" % (p.tier, {"A": " (refused)", "B": " (red warning, typed confirmation)",
                                                                     "C": " (the usual warning)"}[p.tier])]
    if p.question:
        lines.append("Question: " + p.question.replace("\n\n", " "))
    if p.confirm_word:
        lines.append("Type to confirm: " + p.confirm_word)
    for w in p.warnings:
        lines.append("  ! " + w)
    for pid, name, vol in p.busy:
        lines.append("  in use: %s (pid %d) on %s" % (name, pid, vol))
    lines.append("udisks calls (dry run, nothing sent):")
    lines += ["  %d. %s" % (i + 1, s) for i, s in enumerate(p.dry_run())]
    lines.append("before: " + _brief(p.before))
    lines.append("after:  " + _brief(p.after))
    return "\n".join(lines)
