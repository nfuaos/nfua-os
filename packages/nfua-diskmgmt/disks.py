"""The disks of this computer as Disk Management shows them. No Qt, no writes.

Sources (each can be replaced by a stand-in through the environment, which every test does):
    lsblk -J -b -o ...        NFUA_DISKMGMT_LSBLK      (a command printing lsblk's JSON)
    udisksctl dump            NFUA_DISKMGMT_UDISKSCTL  (the udisksctl program: dump / mount /
                                                        unmount; SMART comes from the dump, no root)
    SmartGetAttributes        NFUA_DISKMGMT_SMART_ATTRS (a folder of <drive>.json; read-only udisks
                                                        call, no root: only for the plausibility check)
    /proc/swaps               NFUA_DISKMGMT_SWAPS
    the Explorer's letters    NFUA_DISKMGMT_EXPLORER_CONFIG (read only, never written)
    own protected-disk list   NFUA_DISKMGMT_PROTECTED  (default ~/.config/nfua/diskmgmt/protected.json)
    own keep-folder list      NFUA_DISKMGMT_KEEP       (default ~/.config/nfua/diskmgmt/keep.json:
                                                        {"folders": [...], "notes": {folder: text}})
    what is on a volume       NFUA_DISKMGMT_ROOT       (prefix for mount points: tests look into a
                                                        throwaway folder, never at a real volume)
    restart-to-system script  NFUA_DISKMGMT_RESTART_SCRIPT (default: "restart_script" in
                                                        ~/.config/nfua/diskmgmt/boot.json; none = off;
                                                        read only: its `target) name="…"; partuuid="…"`
                                                        lines say which shortcut boots which ESP)

Three tiers decide how a change is offered (`tier` on volumes, free space and disks):
    A  refused: what the running system uses (refused everywhere)
    B  red warning + typed confirmation: other bootable systems, their ESPs, kept backups,
       Steam libraries, wiping a disk that has partitions
    C  the usual warning: data volumes
The rules only ever ADD protection: nothing in a settings file can lift one.
"""

import json
import os
import pwd
import re
import shlex
import subprocess

import wire

from nfua_common import fmt

APP = wire.APP
LSBLK_COLS = ("NAME,KNAME,PATH,TYPE,SIZE,FSTYPE,FSVER,LABEL,UUID,PARTUUID,PARTTYPE,PARTTYPENAME,"
              "PARTLABEL,PARTFLAGS,PTTYPE,PTUUID,MOUNTPOINTS,FSAVAIL,FSSIZE,FSUSED,MODEL,SERIAL,"
              "VENDOR,TRAN,ROTA,RM,RO,HOTPLUG,PKNAME,START,LOG-SEC,PHY-SEC,STATE,WWN,REV")

EFI_TYPE = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
MSR_TYPE = "e3c9e316-0b5c-4db8-817d-f92df00215ae"
WIN_RECOVERY = "de94bba4-06d1-4d40-a16a-bfd50179d6ac"
BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
LINUX_FS = "0fc63daf-8483-4772-8e79-3d69d8477de4"
LINUX_SWAP = "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f"
MBR_EFI = "0xef"
MBR_EXTENDED = ("0x5", "0xf", "0x85")

FS_NAMES = {"ntfs": "NTFS", "ntfs3": "NTFS", "vfat": "FAT32", "exfat": "exFAT", "ext4": "ext4",
            "ext3": "ext3", "ext2": "ext2", "btrfs": "Btrfs", "xfs": "XFS", "f2fs": "F2FS",
            "iso9660": "ISO 9660", "udf": "UDF", "swap": "Linux swap", "crypto_LUKS": "LUKS (encrypted)",
            "hfsplus": "HFS+", "apfs": "APFS", "LVM2_member": "LVM member",
            "linux_raid_member": "RAID member", "zfs_member": "ZFS member"}
MOUNTABLE = {"ntfs", "ntfs3", "vfat", "exfat", "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs",
             "hfsplus", "iso9660", "udf"}
LINUX_ROOT_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs"}
# mount points that belong to the running system: never unmounted from here
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/usr", "/var", "/home", "/opt", "/srv",
                 "/tmp", "/root", "/snap", "/nix")
MiB = 1024 * 1024
GAP_MIN = 2 * MiB            # smaller gaps are alignment and the GPT backup: hidden

STEAM_DIRS = ("Games", "SteamLibrary", "steamapps")


# --------------------------------------------------------------------------------- formats
def gb(n):
    """Disk Management sizes: '512 MB' below 1 GB, else '3726.01 GB' (binary units,
    no thousands separator, two decimals in the regional decimal mark)."""
    if n is None:
        return ""
    if n < 1024 ** 3:
        return "%s MB" % fmt.num(int(round(n / MiB)), 0, group=False)
    return "%s GB" % fmt.num(n / 1024 ** 3, 2, group=False)


def pct(free, total):
    if free is None or not total:
        return ""
    return "%s %%" % fmt.num(int(round(100.0 * free / total)), 0, group=False)


# --------------------------------------------------------------------------------- sources
def _env(name, env=None):
    from nfua_common import paths
    return paths.test_env(name, "", environ=env)


def explorer_config(cfg_home, environ=None):
    """The Explorer's settings file (read only, for its drive letters): its new folder
    ~/.config/nfua/explorer when that exists, else its old folder from the transition table."""
    from nfua_common import apps, paths
    new = paths.config_dir("explorer", "config.json", environ=environ)
    if os.path.exists(new):
        return new
    for old in apps.names("nfua-explorer", "folder")[1:]:
        p = os.path.join(cfg_home, old, "config.json")
        if os.path.exists(p):
            return p
    return new


class Source:
    """Where the facts come from. Every reader is read-only."""

    def __init__(self, env=None):
        e = env if env is not None else os.environ
        self.env = e
        lb = _env("NFUA_DISKMGMT_LSBLK", e)
        self.lsblk_argv = shlex.split(lb) if lb else ["lsblk", "-J", "-b", "-o", LSBLK_COLS]
        self.udisksctl = _env("NFUA_DISKMGMT_UDISKSCTL", e) or "udisksctl"
        self.swaps_path = _env("NFUA_DISKMGMT_SWAPS", e) or "/proc/swaps"
        home = pwd.getpwuid(os.getuid()).pw_dir
        cfg_home = e.get("XDG_CONFIG_HOME") or os.path.join(e.get("HOME") or home, ".config")
        self.explorer_cfg = (_env("NFUA_DISKMGMT_EXPLORER_CONFIG", e) or explorer_config(cfg_home, e))
        own = wire.config_dir(environ=e)
        self.protected_path = (_env("NFUA_DISKMGMT_PROTECTED", e) or os.path.join(own, "protected.json"))
        self.keep_path = (_env("NFUA_DISKMGMT_KEEP", e) or os.path.join(own, "keep.json"))
        self.root = _env("NFUA_DISKMGMT_ROOT", e).rstrip("/")
        self.boot_path = os.path.join(own, "boot.json")
        self.restart_script = _env("NFUA_DISKMGMT_RESTART_SCRIPT", e) or self._boot_script(e.get("HOME") or home)
        self.proc = _env("NFUA_DISKMGMT_PROC", e) or "/proc"
        self.user = _env("NFUA_DISKMGMT_USER", e) or pwd.getpwuid(os.getuid()).pw_name

    def real(self, mount):
        """Where to look at what a mounted volume holds (tests: inside a throwaway folder)."""
        return self.root + mount if self.root else mount

    def _boot_script(self, home):
        """The user's own restart-to-another-system script from boot.json, or "" (feature off)."""
        try:
            with open(self.boot_path, encoding="utf-8") as f:
                p = str(json.load(f).get("restart_script") or "").strip()
        except (OSError, ValueError, AttributeError):
            return ""
        return os.path.join(home, p[2:]) if p.startswith("~/") else p

    def _keep_json(self):
        try:
            with open(self.keep_path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def keep_folders(self):
        """Folder names (relative to a volume's top) the user keeps: keep.json "folders"."""
        out = []
        try:
            for x in self._keep_json().get("folders") or []:
                x = str(x).strip().strip("/")
                if x and ".." not in x.split("/") and x not in out:
                    out.append(x)
        except (TypeError, AttributeError):
            pass
        return out

    def keep_notes(self):
        """{folder: extra sentence} the user wrote for a kept folder (keep.json "notes")."""
        n = self._keep_json().get("notes")
        return {str(k).strip().strip("/"): str(v).strip() for k, v in n.items() if str(v).strip()} \
            if isinstance(n, dict) else {}

    def reboot_targets(self):
        """({partuuid: target}, {target: name}) from the restart script (read only): which
        shortcut boots which ESP, and the name its shortcut shows."""
        out, names = {}, {}
        if not self.restart_script:
            return out, names
        try:
            with open(self.restart_script, encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = re.match(r'\s*(\w+)\)\s.*partuuid="([0-9a-fA-F-]+)"', line)
                    if m:
                        out[m.group(2).lower()] = m.group(1)
                        n = re.search(r'\bname="([^"]+)"', line)
                        if n:
                            names[m.group(1)] = n.group(1)
        except OSError:
            pass
        return out, names

    def lsblk(self):
        out = subprocess.run(self.lsblk_argv, capture_output=True, text=True, timeout=15,
                             stdin=subprocess.DEVNULL)
        if out.returncode != 0:
            raise RuntimeError("lsblk failed: %s" % out.stderr.strip())
        return json.loads(out.stdout).get("blockdevices") or []

    def udisks_dump(self):
        try:
            out = subprocess.run([self.udisksctl, "dump"], capture_output=True, text=True,
                                 timeout=10, stdin=subprocess.DEVNULL)
            return out.stdout if out.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def smart_attributes(self, drive, kind):
        """The SMART attributes udisks keeps for a drive (its read-only SmartGetAttributes call,
        no root, never a prompt), unpacked: ATA = a list of (id, name, flags, value, worst,
        threshold, pretty, pretty unit, expansion), NVMe = a dict. None when not known.
        Tests: $NFUA_DISKMGMT_SMART_ATTRS = a folder of <drive name>.json stand-ins; inside a
        test harness without it the real system bus is never opened."""
        name = (drive or "").rsplit("/", 1)[-1]
        if not name or kind not in ("ATA", "NVMe"):
            return None
        folder = _env("NFUA_DISKMGMT_SMART_ATTRS", self.env)
        if folder:
            try:
                with open(os.path.join(folder, name + ".json"), encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return None
        import udisks
        if udisks.in_harness():
            return None
        iface, sig = (("org.freedesktop.UDisks2.Drive.Ata", "(a(ysqiiixia{sv}))") if kind == "ATA" else
                      ("org.freedesktop.UDisks2.NVMe.Controller", "(a{sv})"))
        try:
            from gi.repository import Gio, GLib
            c = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            r = c.call_sync(udisks.BUS_NAME, drive, iface, "SmartGetAttributes",
                            GLib.Variant("(a{sv})", ({"auth.no_user_interaction": GLib.Variant("b", True)},)),
                            GLib.VariantType(sig), Gio.DBusCallFlags.NONE, 5000, None)
            return r.unpack()[0]
        except Exception:            # no udisks, no such drive, not read yet: nothing to check
            return None

    def swaps(self):
        out = []
        try:
            with open(self.swaps_path, encoding="utf-8", errors="replace") as f:
                for line in f.read().splitlines()[1:]:
                    p = line.split()
                    if len(p) >= 2:
                        out.append((p[0].replace("\\040", " "), p[1]))
        except OSError:
            pass
        return out

    def letters(self):
        try:
            with open(self.explorer_cfg, encoding="utf-8") as f:
                d = json.load(f).get("letters") or {}
            out = {}
            for k, v in d.items():
                if not v:
                    continue
                ch = str(v).strip().rstrip(":").upper()
                out[str(k)] = "" if (ch == "-" or len(ch) != 1 or not ("A" <= ch <= "Z")) else ch
            return out
        except (OSError, ValueError, AttributeError):
            return {}

    def protected_list(self):
        """Extra protected disks: {"disks": ["<serial | wwn | ptuuid | /dev/name>", ...]}."""
        try:
            with open(self.protected_path, encoding="utf-8") as f:
                d = json.load(f)
            return {str(x).strip().lower() for x in (d.get("disks") or []) if str(x).strip()}
        except (OSError, ValueError, AttributeError):
            return set()


def parse_udisks_dump(text):
    """`udisksctl dump` → {object path: {interface: {key: value text}}} (values with several
    lines are joined with newlines)."""
    objs = {}
    cur = iface = key = None
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("/org/") and line.rstrip().endswith(":"):
            cur = objs.setdefault(line.strip()[:-1], {})
            iface = key = None
            continue
        if cur is None:
            continue
        m = re.match(r"^  (org\.freedesktop\.\S+):\s*$", line)
        if m:
            iface = cur.setdefault(m.group(1), {})
            key = None
            continue
        if iface is None:
            continue
        m = re.match(r"^    (\w+):\s?(.*)$", line)
        if m:
            key = m.group(1)
            iface[key] = m.group(2).strip()
        elif key is not None:
            iface[key] += "\n" + line.strip()
    return objs


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def smart_of(objs, device, attrs_fn=None, size=0, now=None):
    """Read-only SMART facts udisks keeps for the drive behind `device` (no root needed).
    Returns a dict, `{"available": False, "why": ...}` when udisks has none. `attrs_fn(drive,
    kind)` gives the drive's SMART attributes (Source.smart_attributes) for the plausibility
    check; `size` is the drive's size in bytes. Values that cannot be true make the health
    "Unreliable" (reasons in "unreliable", what the drive said in "reported_health")."""
    out = _smart_of(objs, device)
    if out.get("available"):
        attrs = None
        if attrs_fn is not None:
            try:
                attrs = attrs_fn(out.get("drive_path", ""), out.get("kind"))
            except Exception:
                attrs = None
        why = implausible(out, attrs, size, now)
        if why:
            out["unreliable"] = why
            out["reported_health"] = out["health"]
            out["health"] = "Unreliable"
    out.pop("drive_path", None)
    return out


def _smart_of(objs, device):
    drive = None
    for o in objs.values():
        b = o.get("org.freedesktop.UDisks2.Block")
        if b and b.get("Device") == device:
            drive = b.get("Drive", "").strip("'")
            break
    d = objs.get(drive) if drive else None
    if not d:
        return {"available": False, "why": "udisks does not know this drive"}
    out = {"available": False, "drive": drive.rsplit("/", 1)[-1], "drive_path": drive}
    dr = d.get("org.freedesktop.UDisks2.Drive", {})
    if dr.get("Revision"):
        out["firmware"] = dr["Revision"]
    ata = d.get("org.freedesktop.UDisks2.Drive.Ata")
    nvme = d.get("org.freedesktop.UDisks2.NVMe.Controller")
    if ata is not None:
        out["kind"] = "ATA"
        if ata.get("SmartSupported") != "true":
            out["why"] = "the drive does not support SMART"
            return out
        if ata.get("SmartEnabled") != "true":
            out["why"] = "SMART is switched off on the drive"
            return out
        if not _num(ata.get("SmartUpdated")):
            out["why"] = "not read yet (needs administrator to read the drive directly)"
            return out
        failing = ata.get("SmartFailing") == "true"
        bad = int(_num(ata.get("SmartNumBadSectors")) or 0)
        att = int(_num(ata.get("SmartNumAttributesFailing")) or 0)
        out.update(available=True, failing=failing, bad_sectors=bad, attributes_failing=att,
                   attributes_failed_past=int(_num(ata.get("SmartNumAttributesFailedInThePast")) or 0),
                   selftest=ata.get("SmartSelftestStatus") or "")
        k = _num(ata.get("SmartTemperature"))
        if k:
            out["temperature_c"] = int(round(k - 273.15))
        s = _num(ata.get("SmartPowerOnSeconds"))
        if s:
            out["power_on_hours"] = int(s // 3600)
        out["health"] = "Failing" if failing else ("Warning" if bad or att else "OK")
        return out
    if nvme is not None:
        out["kind"] = "NVMe"
        if not _num(nvme.get("SmartUpdated")):
            out["why"] = "not read yet (needs administrator to read the drive directly)"
            return out
        warn = [w for w in re.split(r"[\s,\[\]']+", nvme.get("SmartCriticalWarning") or "") if w]
        out.update(available=True, failing=bool(warn), critical_warnings=warn,
                   selftest=nvme.get("SmartSelftestStatus") or "")
        k = _num(nvme.get("SmartTemperature"))
        if k:
            out["temperature_c"] = int(round(k - 273.15))
        h = _num(nvme.get("SmartPowerOnHours"))
        if h:
            out["power_on_hours"] = int(h)
        out["health"] = "Failing" if warn else "OK"
        return out
    out["why"] = "udisks has no SMART data for this kind of drive"
    return out


# ------------------------------------------------------------------ is the SMART data believable?
# Some drives, and many USB adapters in front of a drive, pass on SMART values that cannot be
# true. Then neither a green nor a red verdict means anything: the window says the data looks
# unreliable instead. Only values that are impossible count, never "unusual":
SMART_SINCE = 788918400        # 1995-01-01 UTC: no drive has counted power-on time for longer
TEMP_MIN_C, TEMP_MAX_C = 0, 100     # a running drive at or below 0 °C, or above 100 °C
ATA_MAX_ATTRIBUTES = 30        # the ATA SMART table holds 30 attributes at most
MAX_FULL_WRITES = 1000000      # NVMe: written a million times its own size (the toughest drives
                               # are rated for about a hundred thousand)
# Not used: the ATA "total-lbas-written" value udisks passes on. Its unit depends on the drive and
# udisks' reading of it is far off even on healthy drives (this PC's four SATA drives show
# exabytes), so it cannot tell a lying drive from a misread one.


def _attr(attrs, name):
    """The pretty value of one ATA attribute (udisks' SmartGetAttributes list), or None."""
    for a in attrs or []:
        try:
            if a[1] == name:
                return int(a[6])
        except (IndexError, TypeError, ValueError):
            continue
    return None


def implausible(smart, attrs=None, size=0, now=None):
    """Reasons the SMART data of one drive cannot be true (empty list = believable)."""
    import time
    now = time.time() if now is None else now
    why = []
    c = smart.get("temperature_c")
    if c is not None and (c <= TEMP_MIN_C or c > TEMP_MAX_C):
        why.append("temperature %d °C" % c)
    h = smart.get("power_on_hours")
    if h is not None:
        if h < 0:
            why.append("a negative power-on time (%d hours)" % h)
        elif h > (now - SMART_SINCE) / 3600:
            why.append("powered on for %s hours, longer than drives have existed with SMART (since 1995)"
                       % fmt.num(h, 0))
    if smart.get("kind") == "ATA":
        bad = smart.get("bad_sectors") or 0
        if bad < 0 or (size and bad > size // 512):
            why.append("%s bad sectors, more than the drive has" % fmt.num(bad, 0))
        for k, what in (("attributes_failing", "failing"), ("attributes_failed_past", "failed in the past")):
            n = smart.get(k) or 0
            if n < 0 or n > ATA_MAX_ATTRIBUTES:
                why.append("%s attributes %s (a drive has at most %d)" % (fmt.num(n, 0), what, ATA_MAX_ATTRIBUTES))
        cycles = _attr(attrs, "power-cycle-count") if isinstance(attrs, list) else None
    elif smart.get("kind") == "NVMe" and isinstance(attrs, dict):
        cycles = attrs.get("power_cycles")
        used = attrs.get("percent_used")
        if isinstance(used, int) and used > 255:
            why.append("%d %% of its life used (the drive can report 255 %% at most)" % used)
        wrote = attrs.get("total_data_written")
        if isinstance(wrote, int) and size and wrote > size * MAX_FULL_WRITES:
            why.append("%s written: more than a million times its own size" % fmt.size(wrote))
    else:
        cycles = None
    if isinstance(cycles, int) and not isinstance(cycles, bool):
        if cycles < 0:
            why.append("a negative power cycle count")
        elif cycles == 0 and (h or 0) >= 1:
            why.append("0 power cycles, yet powered on for %s hours" % fmt.num(h, 0))
    return why


# --------------------------------------------------------------------------------- model
def _is_snapshot_mount(m):
    parts = [p for p in m.lower().split("/") if p]
    return any(p in (".snapshots", "snapshots", "snapshot") or p.startswith("@snapshot") for p in parts)


def _mount_rank(m):
    if m == "/":
        return (0, 0, 0, 1, m)
    snap = 1 if _is_snapshot_mount(m) else 0
    if m == "/boot/efi" or m.startswith("/boot/efi/"):
        cat = 1
    elif m == "/boot" or m.startswith("/boot/"):
        cat = 2
    elif m == "/efi" or m.startswith("/efi/"):
        cat = 3
    elif m == "/home" or m.startswith("/home/"):
        cat = 4
    elif m == "/run/media" or m.startswith("/run/media/"):
        cat = 5
    elif m == "/mnt" or m.startswith("/mnt/"):
        cat = 6
    else:
        cat = 7
    return (1, snap, cat, len(m), m)


def primary_mount(mounts):
    """Choose the primary mount point from a volume's mountpoints list.
    Always prefers '/', then non-snapshot mounts in order '/boot/efi', '/boot', '/efi',
    '/home', '/run/media', '/mnt', then shortest non-snapshot mount, and snapshot mounts last."""
    if not mounts:
        return ""
    return min(mounts, key=_mount_rank)


def parse_mounts(node):
    """Extract unique non-empty mountpoints from an lsblk node, ordered with primary first."""
    raw = node.get("mountpoints")
    if raw is None:
        mp = node.get("mountpoint")
        raw = [mp] if mp else []
    elif isinstance(raw, str):
        raw = [raw]
    return sorted(dict.fromkeys(m for m in raw if isinstance(m, str) and m), key=_mount_rank)


class Volume:
    """A partition (or a whole-disk file system) as one row of the volume list."""

    kind = "volume"

    def __init__(self, node, disk):
        self.node = node
        self.disk = disk
        self.kname = node.get("kname") or node.get("name")
        self.id = self.kname
        self.path = node.get("path") or "/dev/" + self.kname
        self.size = int(node.get("size") or 0)
        self.start = node.get("start")
        self.fstype = node.get("fstype") or ""
        self.fsver = node.get("fsver") or ""
        self.label = node.get("label") or ""
        self.uuid = node.get("uuid") or ""
        self.partuuid = node.get("partuuid") or ""
        self.parttype = (node.get("parttype") or "").lower()
        self.parttypename = node.get("parttypename") or ""
        self.partflags = node.get("partflags") or ""
        self.mounts = parse_mounts(node)
        self.fsavail = node.get("fsavail")
        self.fssize = node.get("fssize")
        m = re.search(r"(\d+)$", self.kname[len(disk.kname):] if self.kname.startswith(disk.kname) else self.kname)
        self.number = int(m.group(1)) if m else 0
        self.whole_disk = node is disk.node
        self.letter = ""
        self.flags = []
        self.swap = False
        self.refuse = ""              # tier A: why nothing may change it (empty = it may)
        self.danger = []              # tier B: what makes a change dangerous (empty = tier C)
        self.contents = {}            # what is on it: os, windows, keep [folders], steam [folders]
        self.mount_why = ""           # why Mount is not offered (empty = it is)
        self.ntfs = None              # NTFS only: ntfs.state() (hibernated / unclean / dirty / ...)
        self.unmount_why = ""

    @property
    def protected(self):              # the first version's name for tier A
        return self.refuse

    @property
    def tier(self):
        return "A" if self.refuse else ("B" if self.danger else "C")

    # --- what it is
    @property
    def is_efi(self):
        return self.parttype in (EFI_TYPE, MBR_EFI)

    @property
    def is_msr(self):
        return self.parttype == MSR_TYPE

    @property
    def is_extended(self):
        return self.parttype in MBR_EXTENDED

    @property
    def mounted(self):
        return bool(self.mounts)

    @property
    def mount_point(self):
        return primary_mount(self.mounts)

    @property
    def fs_name(self):
        if self.fstype == "vfat" and self.fsver and self.fsver != "FAT32":
            return self.fsver                       # FAT16 / FAT12
        if not self.fstype:
            return "" if self.is_efi or self.is_msr else "RAW"
        return FS_NAMES.get(self.fstype, self.fstype)

    @property
    def name(self):
        """'Torrent (G:)', '(C:)', 'Data', or '(Disk 0 partition 1)' as the classic list writes them."""
        if self.letter:
            return ("%s (%s:)" % (self.label, self.letter)).strip()
        if self.label:
            return self.label
        return "(Disk %d partition %d)" % (self.disk.number, self.number)

    @property
    def map_title(self):
        """First line in the graphical view: 'Torrent  (G:)'."""
        if self.letter:
            return ("%s  (%s:)" % (self.label, self.letter)).strip()
        return self.label

    @property
    def capacity(self):
        return self.size                 # the partition, as the classic tool shows it (not the fs size)

    @property
    def free(self):
        return int(self.fsavail) if self.fsavail is not None and self.mounted else None

    @property
    def used(self):
        f = self.free
        return None if f is None else max(0, self.capacity - f)

    @property
    def layout(self):
        return "Simple"

    @property
    def vtype(self):
        return "Basic"

    @property
    def part_kind(self):
        """The last word of the status: the classic name of this partition."""
        if self.whole_disk:
            return ""
        if self.is_efi:
            return "EFI System Partition"
        if self.parttype == WIN_RECOVERY or self.parttype == "0x27":
            return "Recovery Partition"
        if self.disk.pttype == "dos":
            return "Logical Drive" if self.number >= 5 else "Primary Partition"
        if self.parttype == BASIC_DATA:
            return "Basic Data Partition"
        if self.parttype == LINUX_SWAP:
            return "Swap Partition"
        if self.parttype.startswith("0fc63daf") or "linux" in self.parttypename.lower():
            return "Linux Partition"
        return "Primary Partition"

    @property
    def status(self):
        words = list(self.flags)
        if self.part_kind:
            words.append(self.part_kind)
        if self.ntfs:
            import ntfs
            w = ntfs.status_word(self.ntfs)
            if w:
                words.append(w)
        return "Healthy (%s)" % ", ".join(words) if words else "Healthy"

    @property
    def can_open(self):
        return self.mounted

    def as_dict(self):
        return {"id": self.id, "name": self.name, "device": self.path, "disk": self.disk.number,
                "partition": self.number, "label": self.label, "letter": self.letter,
                "layout": self.layout, "type": self.vtype, "file_system": self.fs_name,
                "fstype": self.fstype, "status": self.status, "flags": self.flags,
                "capacity": self.capacity, "free": self.free, "used": self.used,
                "percent_free": (round(100.0 * self.free / self.capacity) if self.free is not None and self.capacity else None),
                "mount_points": self.mounts, "uuid": self.uuid, "partuuid": self.partuuid,
                "partition_type": self.parttypename or self.parttype, "start_sector": self.start,
                "protected": self.protected or None, "tier": self.tier, "danger": self.danger,
                "contents": self.contents, "can_mount": not self.mount_why,
                "can_unmount": not self.unmount_why, "mount_refused": self.mount_why or None,
                "unmount_refused": self.unmount_why or None, "ntfs": self.ntfs}


class Gap:
    """Unallocated space on a disk."""

    kind = "gap"

    def __init__(self, disk, start, size):
        self.disk = disk
        self.start = start
        self.size = size
        self.id = "%s:free@%d" % (disk.kname, start)

    @property
    def name(self):
        return ""

    @property
    def refuse(self):
        return self.disk.refuse

    @property
    def tier(self):
        """New Simple Volume in free space only adds: refused on the system disk, else C."""
        return "A" if self.disk.refuse else "C"

    @property
    def end(self):
        return self.start + self.size // self.disk.sector

    def as_dict(self):
        return {"id": self.id, "start_sector": self.start, "size": self.size, "tier": self.tier}


class Disk:
    kind = "disk"

    def __init__(self, node, number, kind="disk"):
        self.node = node
        self.kind_word = kind              # "disk" or "rom"
        self.kname = node.get("kname") or node.get("name")
        self.id = self.kname
        self.path = node.get("path") or "/dev/" + self.kname
        self.number = number
        self.size = int(node.get("size") or 0)
        self.model = (node.get("model") or "").strip()
        self.vendor = (node.get("vendor") or "").strip()
        self.serial = (node.get("serial") or "").strip()
        self.wwn = node.get("wwn") or ""
        self.rev = (node.get("rev") or "").strip()
        self.tran = node.get("tran") or ""
        self.rota = bool(node.get("rota"))
        self.removable = bool(node.get("rm")) or bool(node.get("hotplug"))
        self.ro = bool(node.get("ro"))
        self.pttype = node.get("pttype") or ""
        self.ptuuid = node.get("ptuuid") or ""
        self.sector = int(node.get("log-sec") or 512)
        self.volumes = []
        self.segments = []            # volumes and gaps in disk order (no MSR, no extended)
        self.hidden_parts = []        # Microsoft reserved and the like: not shown
        self.refuse = ""              # tier A for the disk's own actions (Initialize, Convert, Offline)
        self.danger = []              # tier B reasons that hold for every volume on it
        self.boots = ""               # "linux" / "windows" / "other" when it holds an ESP
        self.smart = {"available": False, "why": "not read"}

    @property
    def protected(self):
        return self.refuse

    @property
    def tier(self):
        return "A" if self.refuse else ("B" if self.danger or self.volumes else "C")

    @property
    def name(self):
        return ("CD-ROM %d" if self.kind_word == "rom" else "Disk %d") % self.number

    @property
    def style(self):
        if self.kind_word == "rom":
            return ""
        return {"gpt": "GPT", "dos": "MBR"}.get(self.pttype, "Not Initialized" if not self.volumes else "None")

    @property
    def dtype(self):
        return "Removable" if self.removable else ("DVD" if self.kind_word == "rom" else "Basic")

    @property
    def status(self):
        if self.kind_word == "rom" and not self.size:
            return "No Media"
        return "Online"

    @property
    def device_type(self):
        return {"nvme": "NVMe", "sata": "SATA", "ata": "ATA", "usb": "USB", "sas": "SAS",
                "scsi": "SCSI", "mmc": "SD", "virtio": "Virtio"}.get(self.tran, self.tran.upper() or "Other")

    @property
    def display_model(self):
        return self.model or (self.kname + " disk")

    @property
    def unallocated(self):
        return sum(s.size for s in self.segments if s.kind == "gap")

    def as_dict(self):
        return {"number": self.number, "name": self.name, "device": self.path, "model": self.model,
                "serial": self.serial, "wwn": self.wwn, "firmware": self.rev, "size": self.size,
                "type": self.dtype, "status": self.status, "partition_style": self.style,
                "bus": self.device_type, "rotational": self.rota, "removable": self.removable,
                "unallocated": self.unallocated, "protected": self.protected or None,
                "tier": self.tier, "danger": self.danger, "boots": self.boots or None,
                "smart": self.smart,
                "segments": [{"kind": s.kind, "id": s.id, "size": s.size} for s in self.segments],
                "volumes": [v.id for v in self.volumes]}


def _disk_order(node):
    k = node.get("kname") or node.get("name") or ""
    t = node.get("type")
    return (t == "rom", 0 if k.startswith("nvme") else 1 if k.startswith(("sd", "vd", "hd")) else 2,
            len(k), k)


class Layout:
    """One reading of every disk. Built from a Source (default: the real, read-only one)."""

    def __init__(self, source=None, read_smart=True, read_ntfs=True):
        self.source = src = source or Source()
        tree = src.lsblk()
        swaps = src.swaps()
        letters = src.letters()
        extra = src.protected_list()
        self.keep = src.keep_folders()
        self.keep_notes = src.keep_notes()
        self.reboot, self.reboot_names = src.reboot_targets()
        self.reboot_cmd = os.path.basename(src.restart_script) if src.restart_script else ""
        objs = parse_udisks_dump(src.udisks_dump()) if read_smart else {}
        self.user = src.user
        self.disks = []
        self.roms = []
        self.volumes = []
        nodes = sorted([n for n in tree if n.get("type") in ("disk", "rom")], key=_disk_order)
        num = rom = 0
        for n in nodes:
            k = n.get("kname") or n.get("name") or ""
            if k.startswith(("zram", "ram", "loop", "nbd")) or (n.get("type") == "disk" and not n.get("size")):
                continue
            if n.get("type") == "rom":
                d = Disk(n, rom, "rom")
                rom += 1
                self.roms.append(d)
            else:
                d = Disk(n, num)
                num += 1
                self.disks.append(d)
            self._fill(d, n)
            if objs:
                d.smart = smart_of(objs, d.path, src.smart_attributes, d.size)
            elif read_smart:
                d.smart = {"available": False, "why": "udisks did not answer"}
        self._flags(swaps)
        self._letters(letters)
        self._protect(extra, swaps)
        if read_ntfs:
            self._ntfs()

    def _ntfs(self):
        """The state the other OS left each NTFS volume in (read-only; see ntfs.py)."""
        import ntfs
        vols = [v for v in self.volumes if ntfs.is_ntfs(v)]
        if not vols:
            return
        mounts = ntfs.mount_options()
        for v in vols:
            v.ntfs = ntfs.state(v, self.source, mounts)

    # --- building
    def _fill(self, d, n):
        kids = [c for c in (n.get("children") or []) if c.get("type") == "part"]
        if not kids and (n.get("fstype") or d.kind_word == "rom"):
            v = Volume(n, d)                       # a file system on the whole disk / a disc
            v.number = 0 if d.kind_word == "disk" else 0
            if d.kind_word == "rom" and not n.get("fstype"):
                d.segments = []
                return
            d.volumes.append(v)
            d.segments.append(v)
            self.volumes.append(v)
            return
        kids.sort(key=lambda c: int(c.get("start") or 0))
        pos = 2048 if d.pttype else 0                 # usable space starts after the table
        sec = d.sector
        end_usable = d.size // sec - (34 if d.pttype == "gpt" else 0)
        for c in kids:
            v = Volume(c, d)
            if v.is_extended:
                continue                               # the logical drives inside are rows
            st = int(c.get("start") or 0)
            if v.start is not None and (st - pos) * sec >= GAP_MIN:
                d.segments.append(Gap(d, pos, (st - pos) * sec))
            pos = max(pos, st + v.size // sec)
            if v.is_msr:
                d.hidden_parts.append(v)
                continue
            d.volumes.append(v)
            d.segments.append(v)
            self.volumes.append(v)
        if d.pttype and (end_usable - pos) * sec >= GAP_MIN:
            d.segments.append(Gap(d, pos, (end_usable - pos) * sec))
        if not d.pttype and not kids:
            d.segments.append(Gap(d, 0, d.size))         # not initialized: all unallocated

    def _flags(self, swaps):
        swap_files = [p for p, t in swaps if t == "file"]
        swap_devs = {p for p, t in swaps if t == "partition"}
        for v in self.volumes:
            f = []
            if "/" in v.mounts:
                f += ["System", "Boot"]
            if v.path in swap_devs:
                v.swap = True
                f.append("Page File")
            elif any(self._holds(v, p) for p in swap_files):
                f.append("Page File")
            if v.disk.pttype == "dos" and v.partflags.lower() == "0x80":
                f.append("Active")
            v.flags = f

    def _holds(self, v, path):
        best = None
        for vol in self.volumes:
            for m in vol.mounts:
                if path == m or path.startswith(m.rstrip("/") + "/"):
                    if best is None or len(m) > len(best[1]):
                        best = (vol, m)
        return best is not None and best[0] is v

    def _letters(self, letters):
        """The Explorer's own letters (its config file, read only), keyed as the Explorer keys
        them: "/" for the system drive, else the UUID, with legacy fallback to the label (or
        device path) when a config has not yet migrated. UUID-configured entries (including
        NO_LETTER "-") are applied before legacy keys so stale label keys never steal a letter."""
        used = set()
        pending = []
        for v in self.volumes:
            if v.is_efi:
                continue
            if "/" in v.mounts:
                key, legacy = "/", "/"
            else:
                key = v.uuid or v.label or v.path
                legacy = v.label or v.uuid or v.path
            if key in letters:
                let = letters[key]
                if let and let != "-" and len(let) == 1 and "A" <= let <= "Z" and let not in used:
                    v.letter = let
                    used.add(let)
            elif legacy != key:
                pending.append((v, legacy))
        for v, legacy in pending:
            let = letters.get(legacy)
            if let and let != "-" and len(let) == 1 and "A" <= let <= "Z" and let not in used:
                v.letter = let
                used.add(let)

    def _look_inside(self, v):
        """Cheap facts about a mounted volume's top folder (no sizes: those are measured only when a
        warning is shown). Looks through Source.real(), so tests look into a throwaway folder."""
        c = {}
        if not v.mounted or v.fstype == "swap":
            return c
        for mp in v.mounts:
            top = self.source.real(mp)
            if "os" not in c:
                try:
                    with open(os.path.join(top, "etc", "os-release"), encoding="utf-8", errors="replace") as f:
                        m = re.search(r'^PRETTY_NAME="?([^"\n]*)', f.read(), re.M)
                        c["os"] = m.group(1) if m else "Linux"
                except OSError:
                    pass
            if not c.get("other_os") and os.path.isdir(os.path.join(top, "Win" + "dows", "System32")):
                c["other_os"] = True
            for k in self.keep:
                if os.path.isdir(os.path.join(top, k)) and k not in c.get("keep", []):
                    c.setdefault("keep", []).append(k)
            for k in STEAM_DIRS:
                if os.path.isdir(os.path.join(top, k)) and k not in c.get("steam", []):
                    c.setdefault("steam", []).append(k)
        return c

    def _protect(self, extra, swaps):
        swap_devs = {p for p, t in swaps if t == "partition"}
        for d in self.disks + self.roms:
            fss = {v.fstype for v in d.volumes}
            has_efi = any(v.is_efi for v in d.volumes)
            ids = {x.lower() for x in (d.serial, d.wwn, d.ptuuid, d.path, d.kname) if x}
            for v in d.volumes:
                v.contents = self._look_inside(v)
            if any(set(v.mounts) & set(SYSTEM_MOUNTS) or v.swap or v.path in swap_devs or
                   any(self._holds(v, p) for p, t in swaps if t == "file") for v in d.volumes):
                d.refuse = "the disk of the running system"
            if has_efi:
                linux = fss & LINUX_ROOT_FS or any("os" in v.contents for v in d.volumes)
                other_os = fss & {"ntfs", "ntfs3"} or any(v.contents.get("other_os") for v in d.volumes)
                d.boots = "linux" if linux else ("other_os" if other_os else "other")
                if not d.refuse:
                    d.danger.append({"linux": "a bootable Linux system (EFI System Partition + Linux file system)",
                                     "other_os": "a bootable other-OS system (EFI System Partition + NTFS volume)",
                                     "other": "a bootable disk (it holds an EFI System Partition)"}[d.boots])
            if ids & extra and not d.refuse:
                d.danger.append("on your protected-disk list (protected.json)")
            for v in d.volumes:
                own = ""
                sysm = [m for m in v.mounts if m in SYSTEM_MOUNTS]
                if sysm:
                    own = "in use by the running system (mounted at %s)" % primary_mount(sysm)
                elif v.swap or v.path in swap_devs:
                    own = "in use as swap"
                elif any(self._holds(v, p) for p, t in swaps if t == "file"):
                    own = "holds the active swap file"
                elif v.fstype in ("LVM2_member", "linux_raid_member", "zfs_member"):
                    own = "part of a %s set" % FS_NAMES.get(v.fstype, v.fstype)
                v.refuse = own                # the disk's own refusal covers its partition TABLE only
                if not own:
                    dz = list(d.danger)
                    if v.is_efi:
                        dz.insert(0, "an EFI System Partition (a computer boots from it)")
                    if v.contents.get("os"):
                        dz.append("holds an installed system: %s" % v.contents["os"])
                    if v.contents.get("other_os"):
                        dz.append("holds an installed OS (System32)")
                    for k in v.contents.get("keep", []):
                        dz.append("holds %s, a folder you asked to keep" % k)
                    v.danger = dz             # a Steam library alone is not B: it is named in the warning
                v.mount_why = self._mount_why(v)
                v.unmount_why = self._unmount_why(v)

    def _mount_why(self, v):
        if v.refuse:
            return "Refused: %s." % v.refuse
        if v.mounted:
            return "Already mounted at %s." % v.mount_point
        if v.fstype == "crypto_LUKS":
            return "Encrypted volume: unlocking is not in this version."
        if v.fstype not in MOUNTABLE:
            return "No file system Linux can mount (%s)." % (v.fs_name or "none")
        return ""

    def _unmount_why(self, v):
        if v.refuse:
            return "Refused: %s." % v.refuse
        if not v.mounted:
            return "Not mounted."
        user_roots = ("/run/media/%s/" % self.user, "/media/%s/" % self.user, "/media/")
        if not all(m.startswith(user_roots) for m in v.mounts):
            bad = [m for m in v.mounts if not m.startswith(user_roots)]
            return "Mounted by the system at %s (not by udisks): unmount it there." % primary_mount(bad)
        return ""

    # --- lookups
    def find(self, key):
        """A volume or disk by id (kname), device path, label, letter ('G' / 'G:'), UUID,
        mount point or 'Disk N'."""
        if not key:
            return None
        k = key.strip()
        for d in self.disks + self.roms:
            if k in (d.id, d.path, d.name) or k.lower() == d.name.lower():
                return d
        for v in self.volumes:
            if k in (v.id, v.path, v.uuid, v.label, v.name) or k in v.mounts:
                return v
            if v.letter and k.rstrip(":").upper() == v.letter and len(k.rstrip(":")) == 1:
                return v
        if k.startswith("/dev/") and os.path.islink(k):
            real = os.path.realpath(k)
            for d in self.disks + self.roms:
                if real == d.path:
                    return d
            for v in self.volumes:
                if real == v.path:
                    return v
        return None

    def item(self, ident):
        for d in self.disks + self.roms:
            if d.id == ident:
                return d
            for s in d.segments:
                if s.id == ident:
                    return s
        return None

    def snapshot(self):
        """What the window shows, to tell whether a re-read changed anything."""
        return json.dumps([d.as_dict() for d in self.disks + self.roms] +
                          [v.as_dict() for v in self.volumes], sort_keys=True, default=str)

    def counts(self):
        return {"disks": len(self.disks), "cdroms": len(self.roms), "volumes": len(self.volumes),
                "mounted": sum(1 for v in self.volumes if v.mounted),
                "protected_volumes": sum(1 for v in self.volumes if v.protected),
                "protected_disks": sum(1 for d in self.disks if d.protected),
                "tier_a": sum(1 for v in self.volumes if v.tier == "A"),
                "tier_b": sum(1 for v in self.volumes if v.tier == "B"),
                "tier_c": sum(1 for v in self.volumes if v.tier == "C"),
                "mountable": sum(1 for v in self.volumes if not v.mount_why),
                "unmountable": sum(1 for v in self.volumes if not v.unmount_why),
                "smart_failing": sum(1 for d in self.disks if d.smart.get("failing") and not d.smart.get("unreliable")),
                "smart_unreliable": sum(1 for d in self.disks if d.smart.get("unreliable"))}

    def as_dict(self):
        return {"disks": [d.as_dict() for d in self.disks],
                "cdroms": [d.as_dict() for d in self.roms],
                "volumes": [v.as_dict() for v in self.volumes],
                "counts": self.counts()}


def scan(source=None, read_smart=True):
    return Layout(source, read_smart)


def text_list(lay):
    lines = []
    for d in lay.disks + lay.roms:
        lines.append("%s  %s  %s  %s  %s%s%s" % (d.name, d.display_model, gb(d.size), d.style, d.status,
                                                  "  [A refused: %s]" % d.refuse if d.refuse else "",
                                                  "  [B: %s]" % "; ".join(d.danger) if d.danger else ""))
        for s in d.segments:
            if s.kind == "gap":
                lines.append("    Unallocated  %s" % gb(s.size))
                continue
            lines.append("    %s %-28s %-6s %-11s %-48s %s" % (
                s.tier, s.name, s.fs_name, gb(s.capacity), s.status,
                ", ".join(s.mounts) or "(not mounted)"))
    return "\n".join(lines)
