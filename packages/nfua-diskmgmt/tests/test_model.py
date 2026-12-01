"""The model with no screen: this PC's stand-in copy and the made-up extra disks, the
tiers (A refused, B typed confirmation, C normal), the formats in two regions, SMART from the
udisks dump, and the command line. Plans and changes: tests/test_actions.py. Every disk tool on
PATH is a trap here: reaching one is a failure."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
import tempfile   # noqa: E402
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-diskmgmt-model-")


def sec(name):
    print("== %s" % name, flush=True)
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire      # noqa: E402,F401
import fixture   # noqa: E402
from nfua_common import fmt   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import disks   # noqa: E402

t = Checks("model")
F = fixture.setup(os.path.join(W, "thispc"))

# ---------------------------------------------------------------- this PC
sec("this PC")
lay = disks.scan()
t.eq([d.name for d in lay.disks], ["Disk %d" % i for i in range(5)], "five disks, Disk 0..4")
t.eq([d.kname for d in lay.disks], ["nvme0n1", "sda", "sdb", "sdc", "sdd"], "NVMe first, then sda..sdd")
t.eq(len(lay.volumes), 8, "eight volumes (two Microsoft reserved partitions hidden)")
t.eq(sorted(v.id for d in lay.disks for v in d.hidden_parts), ["sda1", "sdc1"], "MSR partitions hidden")
t.eq(lay.roms, [], "no CD-ROM, zram skipped")
V = {v.id: v for v in lay.volumes}
t.eq(V["nvme0n1p2"].name, "kubuntu_nvme (C:)", "root named with the Explorer's C:")
t.eq(V["sda2"].name, "Torrent (G:)", "Torrent G:")
t.eq(V["sdb1"].name, "Data (D:)", "Data D:")
t.eq(V["sdc2"].name, "INTEL SSD (E:)", "other-system clone E:")
t.eq(V["sdd2"].name, "linux_clone (F:)", "Linux clone F:")
t.eq(V["sdc3"].name, "(Disk 3 partition 3)", "unlabelled EFI named the classic way")
t.eq(V["nvme0n1p1"].letter, "", "EFI never gets a letter")
t.eq(V["nvme0n1p2"].status, "Healthy (System, Boot, Page File, Linux Partition)", "root status")
t.eq(V["nvme0n1p1"].status, "Healthy (EFI System Partition)", "ESP status")
t.eq(V["sda2"].status, "Healthy (Basic Data Partition)", "data status")
t.eq(V["sdd2"].status, "Healthy (Linux Partition)", "clone status: no System / Boot")
t.eq((V["sda2"].fs_name, V["nvme0n1p1"].fs_name, V["sdd2"].fs_name), ("NTFS", "FAT32", "ext4"), "file system names")
t.eq(disks.gb(V["sda2"].capacity), "3726.01 GB", "capacity in GB, two decimals, no grouping")
t.eq(disks.gb(V["sdc3"].capacity), "500 MB", "small sizes in MB")
t.eq(disks.gb(lay.disks[0].size), "1397.27 GB", "disk size")
t.eq(disks.pct(V["sda2"].free, V["sda2"].capacity), "86 %", "% Free")
t.eq(V["sdc3"].free, None, "unmounted: free space unknown")
t.eq(disks.pct(None, 5), "", "unknown % Free is blank")
t.eq([s.kind for d in lay.disks for s in d.segments].count("gap"), 0, "no unallocated space (alignment gaps hidden)")
t.eq([d.style for d in lay.disks], ["GPT"] * 5, "all GPT")

sec("tiers, this PC")
D = lay.disks
t.eq(D[0].refuse, "the disk of the running system", "Disk 0 (NVMe) = running system: tier A")
t.ok(not D[3].refuse and "other-OS" in D[3].danger[0], "Disk 3 = other-system clone: tier B (%s)" % D[3].danger)
t.ok(not D[4].refuse and "Linux" in D[4].danger[0], "Disk 4 = Linux clone: tier B")
t.eq((D[1].danger, D[2].danger, D[1].refuse, D[2].refuse), ([], [], "", ""), "data disks: no B reason of their own")
t.eq({v.id: v.tier for v in lay.volumes},
     {"nvme0n1p1": "A", "nvme0n1p2": "A", "sda2": "C", "sdb1": "C", "sdc2": "B", "sdc3": "B", "sdd1": "B", "sdd2": "B"},
     "tier of every volume: A system disk, B the two clones, C Torrent and Data")
t.eq(V["nvme0n1p1"].refuse, "in use by the running system (mounted at /boot/efi)", "ESP of the running system: A")
t.eq(V["nvme0n1p2"].refuse, "in use by the running system (mounted at /)", "root: A")
t.eq(V["sdd2"].contents.get("keep"), ["backups"], "the clone holds backups (stand-in tree)")
t.ok(any("backups" in x for x in V["sdd2"].danger), "backups named as a B reason")
t.eq(V["sdd2"].contents.get("os"), "Ubuntu 26.04.1 LTS", "the clone's installed system read from its os-release")
t.ok(V["sdc2"].contents.get("other_os"), "the other-system clone's system folder found")
t.eq(V["sdb1"].contents.get("steam"), ["SteamLibrary"], "Data's Steam library seen ...")
t.eq(V["sdb1"].tier, "C", "... but a Steam library alone is not B")
for vid in ("nvme0n1p1", "nvme0n1p2"):
    t.ok(V[vid].mount_why.startswith("Refused") and V[vid].unmount_why.startswith("Refused"), "%s: no mount, no unmount" % vid)
t.eq((V["sdd2"].unmount_why, V["sdc2"].unmount_why), ("", ""), "the clones' volumes may be unmounted (tier B question)")
t.eq((V["sdc3"].mount_why, V["sdd1"].mount_why), ("", ""), "their ESPs may be mounted (it only adds)")
t.eq(lay.reboot_names, {"windows": "Other system", "linux": "Linux (clone)"}, "shortcut names read from the script")
t.eq(lay.reboot_cmd, "restart-to", "the script's name")
t.eq(lay.reboot, {"20000000-0000-4000-8000-000000000006": "windows", "20000000-0000-4000-8000-000000000007": "linux"},
     "restart targets read from the script")
c = lay.counts()
t.eq((c["disks"], c["volumes"], c["mounted"], c["tier_a"], c["tier_b"], c["tier_c"], c["unmountable"], c["mountable"]),
     (5, 8, 6, 2, 4, 2, 4, 2), "counts")

sec("protection cannot be lifted by a settings file")
with open(os.path.join(F, "protected.json"), "w") as f:
    json.dump({"disks": [], "unprotect": ["sdd", "sdc"], "allow": True}, f)
with open(os.path.join(F, "keep.json"), "w") as f:
    json.dump({"folders": ["backups"], "unkeep": ["backups"]}, f)
lay2 = disks.scan()
t.ok(lay2.disks[0].refuse and lay2.disks[3].danger and lay2.disks[4].danger, "built-in tiers stay")
t.eq(lay2.find("sdd2").contents.get("keep"), ["backups"], "an unkeep key does not lift a kept folder")
with open(os.path.join(F, "protected.json"), "w") as f:
    f.write("{broken")
with open(os.path.join(F, "keep.json"), "w") as f:
    f.write("{broken")
l4 = disks.scan()
t.ok(l4.disks[0].refuse and l4.disks[4].danger and l4.find("sdd2").tier == "B", "broken lists: still protected, no crash")
os.remove(os.path.join(F, "protected.json"))
with open(os.path.join(F, "protected.json"), "w") as f:
    json.dump({"disks": ["S000TEST000002B"]}, f)     # Data's disk by serial
with open(os.path.join(F, "keep.json"), "w") as f:
    json.dump({"folders": ["Downloads", "../etc", "/"]}, f)
lay3 = disks.scan()
t.ok(lay3.disks[2].danger and "protected-disk list" in lay3.disks[2].danger[0], "the list adds a disk (tier B)")
t.eq(lay3.find("sdb1").tier, "B", "its volume is then B")
t.eq(lay3.find("sda2").contents.get("keep"), ["Downloads"], "keep.json adds a folder (../ and / ignored)")
t.eq(lay3.find("sda2").tier, "B", "Torrent holding a kept folder becomes B")
os.remove(os.path.join(F, "protected.json"))
fixture.write_keep(F)

sec("SMART from the udisks dump")
objs = disks.parse_udisks_dump(open(os.path.join(F, "udisks-dump.txt")).read())
t.ok(len(objs) >= 20, "dump parsed (%d objects)" % len(objs))
s0 = lay.disks[0].smart
t.eq((s0.get("kind"), s0.get("health"), s0.get("power_on_hours"), s0.get("temperature_c")), ("NVMe", "OK", 19070, 41), "NVMe SMART")
s1 = lay.disks[1].smart
t.eq((s1.get("kind"), s1.get("health"), s1.get("bad_sectors"), s1.get("temperature_c")), ("ATA", "OK", 0, 25), "ATA SMART")
t.ok(all(d.smart.get("available") for d in lay.disks), "SMART for every disk without root")
fake = ("/org/freedesktop/UDisks2/block_devices/sdx:\n  org.freedesktop.UDisks2.Block:\n    Device:   /dev/sdx\n"
        "    Drive:  '/org/freedesktop/UDisks2/drives/X'\n/org/freedesktop/UDisks2/drives/X:\n"
        "  org.freedesktop.UDisks2.Drive.Ata:\n    SmartSupported: true\n    SmartEnabled: true\n"
        "    SmartUpdated: 17\n    SmartFailing: true\n    SmartNumBadSectors: 12\n    SmartTemperature: 323.15\n")
sx = disks.smart_of(disks.parse_udisks_dump(fake), "/dev/sdx")
t.eq((sx["health"], sx["bad_sectors"], sx["temperature_c"]), ("Failing", 12, 50), "a failing drive")
t.eq(disks.smart_of({}, "/dev/sdz")["available"], False, "unknown drive: not available")
nr = disks.smart_of(disks.parse_udisks_dump(fake.replace("SmartUpdated: 17", "SmartUpdated: 0")), "/dev/sdx")
t.ok("administrator" in nr["why"], "not read yet: says it needs administrator")

sec("SMART that cannot be true")
import props   # noqa: E402  (smart_rows / device_status: plain functions, no window)
before = json.load(open(os.path.join(fixture.SRC, "smart-before.json")))
src0 = disks.Source()
for d in lay.disks:
    a = src0.smart_attributes("/org/freedesktop/UDisks2/drives/" + d.smart.get("drive", ""), d.smart.get("kind"))
    t.ok(isinstance(a, list if d.smart.get("kind") == "ATA" else dict) and len(a) > 5,
         "%s: SmartGetAttributes stand-in read (this PC's real shape)" % d.path)
    b = before[d.path]
    t.eq([list(r) for r in props.smart_rows(d)], b["rows"], "%s: Health page exactly as before" % d.path)
    t.eq((d.smart.get("health"), props.device_status(d)), (b["health"], b["status"]), "%s: verdict and status as before" % d.path)
    t.ok("unreliable" not in d.smart, "%s: believable (the misread ATA LBA count is not used)" % d.path)
t.eq(lay.counts()["smart_unreliable"], 0, "this PC: no drive marked unreliable")
os.environ.pop("NFUA_DISKMGMT_SMART_ATTRS")
t.eq(disks.Source().smart_attributes("/org/freedesktop/UDisks2/drives/X", "ATA"), None,
     "inside the harness without stand-ins the real udisks is never asked")
os.environ["NFUA_DISKMGMT_SMART_ATTRS"] = os.path.join(F, "smart-attrs")

NOW = 1795700000          # 2026-11-26
TB = 10 ** 12


def ata(extra="", temp="300.0", secs="3600000", bad="0", failing="false"):
    return ("/org/freedesktop/UDisks2/block_devices/sdx:\n  org.freedesktop.UDisks2.Block:\n    Device:   /dev/sdx\n"
            "    Drive:  '/org/freedesktop/UDisks2/drives/X'\n/org/freedesktop/UDisks2/drives/X:\n"
            "  org.freedesktop.UDisks2.Drive.Ata:\n    SmartSupported: true\n    SmartEnabled: true\n"
            "    SmartUpdated: 17\n    SmartFailing: %s\n    SmartNumBadSectors: %s\n    SmartTemperature: %s\n"
            "    SmartPowerOnSeconds: %s\n%s" % (failing, bad, temp, secs, extra))


def nvme(hours="1000", temp="310"):
    return ("/org/freedesktop/UDisks2/block_devices/nvme9n1:\n  org.freedesktop.UDisks2.Block:\n    Device:   /dev/nvme9n1\n"
            "    Drive:  '/org/freedesktop/UDisks2/drives/N'\n/org/freedesktop/UDisks2/drives/N:\n"
            "  org.freedesktop.UDisks2.NVMe.Controller:\n    SmartCriticalWarning: \n    SmartPowerOnHours: %s\n"
            "    SmartTemperature: %s\n    SmartUpdated: 17\n" % (hours, temp))


def judge(text, dev="/dev/sdx", attrs=None, size=TB):
    return disks.smart_of(disks.parse_udisks_dump(text), dev, (lambda drive, kind: attrs), size, NOW)


ok_ata = [[12, "power-cycle-count", 50, 97, 97, 0, 2466, 1, {}]]
ok_nvme = {"percent_used": 3, "power_cycles": 100, "total_data_written": 50 * TB}
g = judge(ata(), attrs=ok_ata)
t.eq((g["health"], "unreliable" in g), ("OK", False), "a believable ATA drive stays OK")
t.eq(judge(nvme(), "/dev/nvme9n1", ok_nvme)["health"], "OK", "a believable NVMe drive stays OK")
t.eq(judge(ata(temp="274.15"))["health"], "OK", "1 °C is cold, not impossible")
t.eq(judge(ata(temp="373.15"))["health"], "OK", "100 °C is hot, not impossible")
t.eq(judge(ata(temp="0"))["health"], "OK", "temperature 0 K = udisks does not know it: not judged")
for what, text, dev, attrs, size, word in (
        ("temperature 0 °C", ata(temp="273.15"), "/dev/sdx", None, TB, "temperature 0"),
        ("temperature 150 °C", ata(temp="423.15"), "/dev/sdx", None, TB, "temperature 150"),
        ("NVMe temperature -10 °C", nvme(temp="263"), "/dev/nvme9n1", None, TB, "temperature -10"),
        ("power-on hours since before 1995", nvme(hours="4294967295"), "/dev/nvme9n1", None, TB, "since 1995"),
        ("negative power-on time", ata(secs="-7200"), "/dev/sdx", None, TB, "negative power-on"),
        ("more bad sectors than the drive has", ata(bad="4294967295"), "/dev/sdx", None, TB, "more than the drive has"),
        ("more failing attributes than a drive holds", ata("    SmartNumAttributesFailing: 255\n"), "/dev/sdx", None, TB, "at most 30"),
        ("ATA: 0 power cycles with power-on hours", ata(), "/dev/sdx", [[12, "power-cycle-count", 50, 0, 0, 0, 0, 1, {}]], TB, "0 power cycles"),
        ("NVMe: 0 power cycles with power-on hours", nvme(), "/dev/nvme9n1", dict(ok_nvme, power_cycles=0), TB, "0 power cycles"),
        ("NVMe: percentage used over 255", nvme(), "/dev/nvme9n1", dict(ok_nvme, percent_used=300), TB, "255 %"),
        ("NVMe: wild data written", nvme(), "/dev/nvme9n1", dict(ok_nvme, total_data_written=2 ** 64 - 1), TB, "million times")):
    r = judge(text, dev, attrs, size)
    t.ok(r["health"] == "Unreliable" and any(word in x for x in r.get("unreliable", [])),
         "unreliable: %s" % what, r)
bad = judge(ata(temp="423.15", failing="true"))
t.eq((bad["health"], bad["reported_health"], bad["failing"]), ("Unreliable", "Failing", True),
     "a failing verdict next to impossible values: Unreliable, the drive's own word kept")


class _D:
    smart = bad
rows = dict(props.smart_rows(_D))
t.ok(rows["SMART status"].startswith("Unreliable") and "health data looks unreliable" in rows["SMART status"],
     "Health page: SMART status says the data looks unreliable")
t.ok("temperature 150" in rows["Cannot be true"] and rows["The drive itself says"].startswith("FAILING"),
     "Health page: what cannot be true, and what the drive itself says")
t.eq(props.device_status(_D), props.UNRELIABLE, "Device status: unreliable instead of red or green")
t.ok("health data looks unreliable" in props.UNRELIABLE, "the status line names it")

# ---------------------------------------------------------------- the made-up disks
sec("extra layout")
F2 = fixture.setup(os.path.join(W, "extra"), "extra")
lx = disks.scan()
X = {v.id: v for v in lx.volumes}
t.eq(len(lx.disks), 10, "ten disks")
t.eq([r.name for r in lx.roms], ["CD-ROM 0"], "an empty DVD drive")
t.eq((lx.roms[0].status, lx.roms[0].style), ("No Media", ""), "DVD: No Media")
t.eq(X["sde1"].mount_why, "", "USB NTFS: may be mounted")
t.eq(X["sde1"].unmount_why, "Not mounted.", "USB: nothing to unmount")
t.eq(lx.find("sde").dtype, "Removable", "USB disk: Removable")
gaps = [s for s in lx.find("sde").segments if s.kind == "gap"]
t.eq([disks.gb(g.size) for g in gaps], ["24.00 GB"], "free space at the end of the stick")
t.eq(X["sdf1"].status, "Healthy (Active, Primary Partition)", "MBR active primary")
t.eq(X["sdf5"].status, "Healthy (Logical Drive)", "MBR logical drive")
t.ok("sdf2" not in X, "the extended container is not a row")
t.eq(X["sdf6"].refuse, "in use as swap", "active swap partition: tier A")
t.eq(lx.find("sdf").refuse, "the disk of the running system", "its disk's partition table: tier A")
t.eq(X["sdf1"].tier, "C", "another volume on that disk keeps its own tier (format, label)")
t.ok("Page File" in X["sdf6"].status, "swap = Page File")
t.ok(X["sdg1"].mount_why.startswith("Encrypted"), "LUKS: no mount (unlock not in this version)")
t.ok(X["sdg2"].unmount_why.startswith("Mounted by the system at /mnt/data"), "fstab mount: no unmount")
t.eq(lx.find("sdh").style, "Not Initialized", "blank disk: Not Initialized")
t.eq([s.kind for s in lx.find("sdh").segments], ["gap"], "blank disk: all unallocated")
t.ok("protected-disk list" in lx.find("sdi").danger[0], "protected list by serial: tier B")
t.eq(X["sdi1"].tier, "B", "listed disk's volume: B")

sec("find")
t.eq(lay.find("G:").id, "sda2", "by letter G:")
t.eq(lay.find("g").id, "sda2", "by letter g")
t.eq(lay.find("Disk 4").id, "sdd", "by disk name")
t.eq(lay.find("/run/media/user/Data").id, "sdb1", "by mount point")
t.eq(lay.find("/dev/sdc3").id, "sdc3", "by device")
t.eq(lay.find("A000000000000001").id, "sda2", "by UUID")
t.eq(lay.find("nothing here"), None, "no match")

# ---------------------------------------------------------------- actions
sec("regions")
with open(REGION, "w") as f:
    json.dump({"numbers": "uk_UA", "dates": "uk_UA"}, f)
fmt.current()
t.eq(disks.gb(3726.01 * 1024 ** 3), "3726,01 GB", "Ukrainian decimal comma")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
fmt.current()
t.eq(disks.gb(3726.01 * 1024 ** 3), "3726.01 GB", "back to en_US")

# ---------------------------------------------------------------- command line
sec("command line")
fixture.setup(os.path.join(W, "cli"))
env = dict(os.environ, NFUA_DISKMGMT_SERVER=os.path.join(W, "cli.sock"))


def run(*a):
    p = subprocess.run([sys.executable, os.path.join(HERE, "run.py")] + list(a), capture_output=True,
                       text=True, env=env, timeout=60)
    return p.returncode, p.stdout, p.stderr


rc, out, err = run("--list")
t.eq(rc, 0, "--list exits 0")
t.ok("Torrent (G:)" in out and "[A refused: the disk of the running system]" in out, "--list text")
rc, out, err = run("--list", "--json")
d = json.loads(out)
t.eq((rc, len(d["disks"]), len(d["volumes"])), (0, 5, 8), "--list --json")
t.eq(next(v for v in d["volumes"] if v["id"] == "sdd2")["tier"], "B", "JSON: Linux clone is tier B")
t.eq(next(v for v in d["volumes"] if v["id"] == "nvme0n1p2")["can_unmount"], False, "JSON: root cannot be unmounted")
t.eq(next(v for v in d["volumes"] if v["id"] == "sda2")["can_unmount"], True, "JSON: Torrent can")
rc, out, err = run("--status")
st = json.loads(out)
t.eq((rc, st.get("running"), st.get("volumes")), (0, False, 8), "--status when not running")
t.eq(run("--bogus")[0], 2, "unknown argument: 2")
t.eq(run("--list", "--x")[0], 2, "--list with a bad option: 2")
t.eq(run("--properties")[0], 2, "--properties without a target: 2")
t.eq(run("--do", "format")[0], 1, "--do unknown: refused (1)")
t.eq(run("--help")[0], 0, "--help")
t.eq(run("--quit")[0], 0, "--quit with nothing running")
env2 = dict(env, NFUA_DISKMGMT_LSBLK="/bin/false")
p = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list"], capture_output=True, text=True, env=env2)
t.eq(p.returncode, 1, "--list when lsblk fails: 1")

sec("btrfs multi-subvolume mountpoints")
import actions  # noqa: E402
import letters  # noqa: E402

t.eq(disks.primary_mount(["/var/log", "/home", "/var/lib/nfua-restore/snapshots", "/"]), "/",
     "primary_mount always picks '/' even when last")
t.eq(disks.primary_mount(["/var/log", "/"]), "/", "primary_mount picks '/' over /var/log")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots", "/home", "/boot", "/boot/efi"]), "/boot/efi",
     "primary_mount fallback prefers /boot/efi")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots", "/home", "/boot"]), "/boot",
     "primary_mount fallback prefers /boot")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots", "/mnt/data", "/home"]), "/home",
     "primary_mount fallback prefers /home")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots", "/mnt/data", "/run/media/user/usb"]),
     "/run/media/user/usb", "primary_mount fallback prefers /run/media")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots", "/mnt/data"]), "/mnt/data",
     "primary_mount fallback prefers /mnt")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots", "/var/log", "/opt"]), "/opt",
     "primary_mount fallback prefers shortest non-snapshot mount")
t.eq(disks.primary_mount(["/var/lib/nfua-restore/snapshots/1", "/.snapshots"]), "/.snapshots",
     "primary_mount picks shortest snapshot when only snapshots exist")
t.eq(disks.primary_mount([]), "", "primary_mount empty")
t.eq(disks.parse_mounts({"mountpoint": "/mnt/single"}), ["/mnt/single"], "singular mountpoint fallback")

Fb = fixture.setup(os.path.join(W, "btrfs"))
os.makedirs(os.path.join(Fb, "root", "etc"), exist_ok=True)
with open(os.path.join(Fb, "root", "etc", "os-release"), "w") as f:
    f.write('NAME="Kubuntu"\nPRETTY_NAME="Kubuntu 26.04 LTS"\n')
fixture.edit(Fb, lambda bd: [
    c.update(fstype="btrfs", mountpoints=["/var/log", "/home", "/var/lib/nfua-restore/snapshots", "/"])
    for d in bd for c in d.get("children", []) if c.get("kname") == "nvme0n1p2"
])
lb = disks.scan(read_smart=False)
bv = lb.find("nvme0n1p2")
t.eq(bv.mount_point, "/", "btrfs multi-subvol primary mount_point is '/' when '/' is last")
t.eq(bv.mounts, ["/", "/home", "/var/log", "/var/lib/nfua-restore/snapshots"],
     "btrfs mounts ordered with '/' first and all 4 subvolumes kept")
t.eq(bv.letter, "C", "btrfs OS partition gets letter C:")
t.eq(bv.name, "kubuntu_nvme (C:)", "btrfs OS partition name")
t.eq(bv.map_title, "kubuntu_nvme  (C:)", "btrfs OS partition map_title")
t.eq(bv.status, "Healthy (System, Boot, Page File, Linux Partition)", "btrfs OS status flags")
t.eq(bv.contents.get("os"), "Kubuntu 26.04 LTS", "_look_inside reads /etc/os-release from '/'")
t.eq(bv.tier, "A", "btrfs OS partition is tier A")
t.eq(bv.refuse, "in use by the running system (mounted at /)", "tier A refuse names '/'")
t.eq(bv.disk.refuse, "the disk of the running system", "btrfs OS disk is tier A")
t.ok(bv.mount_why.startswith("Refused") and bv.unmount_why.startswith("Refused"), "btrfs OS mount/unmount refused")
for act in ("delete", "format", "paths", "letter"):
    t.ok(actions.available(lb, bv, act), "btrfs OS action %s refused" % act)
t.raises(actions.Refused, lambda: actions.make_plan(lb, "delete", "nvme0n1p2"), "delete btrfs OS partition refused")
t.raises(actions.Refused, lambda: actions.make_plan(lb, "format", "nvme0n1p2"), "format btrfs OS partition refused")
t.eq(bv.as_dict()["mount_points"], ["/", "/home", "/var/log", "/var/lib/nfua-restore/snapshots"],
     "as_dict mount_points puts '/' first")
tl = disks.text_list(lb)
root_line = next(ln for ln in tl.splitlines() if "kubuntu_nvme (C:)" in ln)
t.ok("/, /home, /var/log, /var/lib/nfua-restore/snapshots" in root_line, "text_list view formatting: %r" % root_line)

# Stand-in Explorer (--letters --json / --set-letter) with multi-subvolume '/' last
linfo = letters.read()
t.ok(linfo is not None, "stand-in explorer --letters --json answered")
os_entry = next(x for x in linfo["drives"] if x["dev"] == "/dev/nvme0n1p2")
t.eq((os_entry["key"], os_entry["letter"], os_entry["mount"], os_entry["kind"], os_entry["mounted"]),
     ("/", "C", "/", "os", True), "explorer --letters reports mount='/' for btrfs multi-subvol")
ok_set, msg_set = letters.set_letter("/dev/nvme0n1p2", "D")
t.ok(not ok_set and "system" in msg_set.lower(), "explorer --set-letter refuses btrfs OS partition: %r" % msg_set)

# Two-subvolume case ["/var/log", "/"]
fixture.edit(Fb, lambda bd: [
    c.update(mountpoints=["/var/log", "/"])
    for d in bd for c in d.get("children", []) if c.get("kname") == "nvme0n1p2"
])
lb2 = disks.scan(read_smart=False)
bv2 = lb2.find("nvme0n1p2")
t.eq((bv2.mount_point, bv2.tier, bv2.refuse, bv2.letter),
     ("/", "A", "in use by the running system (mounted at /)", "C"),
     "['/var/log', '/'] recognized as running OS partition '/' (Tier A)")

sec("no disk tool reached")
for folder in (F, F2, os.path.join(W, "cli"), Fb):
    t.eq(fixture.log(folder, "traps.log"), [], "no trap hit (%s)" % os.path.basename(folder))
if not os.environ.get("W") and os.path.basename(W).startswith("nfua-diskmgmt-model-"):
    import shutil
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
