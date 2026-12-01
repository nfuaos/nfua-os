"""The USB image writer with no screen. Every write goes to the STAND-IN udisks2 on a private
dbus-daemon (tests/standin_udisks.py): the "stick" is a sparse file in the throwaway folder whose
file descriptor the stand-in hands out (Block.OpenForRestore / OpenForBackup). Never a real disk,
never the system bus, never dd.

Covers: what an image is (hybrid ISO, raw, plain ISO, xz / gz), which drives may be written
(removable / USB only; the running system, the internal clones, a protected or backup-holding
stick refused), the plan, a real write + verify on the stand-in, the polkit answers, a busy volume,
the stick pulled mid-write, a verify mismatch, cancel, an unpacked image too big, a drive that
changed, the change gate, eject, the command line."""

import gzip
import json
import lzma
import os
import struct
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-diskmgmt-writer-")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire      # noqa: E402,F401
import fixture   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import disks        # noqa: E402
import imagewriter  # noqa: E402
import udisks       # noqa: E402

t = Checks("writer")
MiB = 1024 * 1024
GiB = 1024 ** 3
IMG = os.path.join(W, "images")
os.makedirs(IMG, exist_ok=True)


def sec(name):
    print("== %s" % name, flush=True)


def make_image(name, size=3 * MiB, iso=True, mbr=True, esp=True, label="NFUA_LIVE"):
    b = bytearray(os.urandom(size))
    b[0:512] = b"\0" * 512
    if mbr:
        b[510:512] = b"\x55\xaa"
        b[446:462] = bytes([0x80, 0, 0, 0, 0x17, 0, 0, 0]) + struct.pack("<II", 0, size // 512)
        if esp:
            b[462:478] = bytes([0, 0, 0, 0, 0xef, 0, 0, 0]) + struct.pack("<II", 64, 2048)
    if iso:
        b[0x8000:0x8006] = b"\x01CD001"
        b[0x8028:0x8048] = label.encode().ljust(32)
    else:
        b[0x8001:0x8006] = b"XXXXX"
    p = os.path.join(IMG, name)
    with open(p, "wb") as f:
        f.write(b)
    return p, bytes(b)


HYB, HYB_DATA = make_image("live.iso")
RAW, RAW_DATA = make_image("disk.img", iso=False)
PLAIN, _ = make_image("plain.iso", mbr=False, label="WIN_INSTALL")
NOTHING, _ = make_image("blob.img", iso=False, mbr=False)
XZ = os.path.join(IMG, "disk.img.xz")
with lzma.open(XZ, "wb") as f:
    f.write(RAW_DATA)
GZ = os.path.join(IMG, "live.iso.gz")
with gzip.open(GZ, "wb") as f:
    f.write(HYB_DATA)
TINY = os.path.join(IMG, "tiny.img")
with open(TINY, "wb") as f:
    f.write(b"\0" * 100)

sec("what an image is")
i = imagewriter.inspect(HYB)
t.eq((i["kind"], i["label"], i["efi"], i["size"], i["size_exact"]), ("hybrid", "NFUA_LIVE", True, 3 * MiB, True),
     "hybrid ISO: kind, label, ESP, size")
t.eq(imagewriter.inspect(RAW)["kind"], "raw", "raw disk image")
t.eq(imagewriter.inspect(PLAIN)["kind"], "iso", "plain ISO (no boot record)")
t.eq(imagewriter.inspect(NOTHING)["kind"], "unknown", "no partition table: unknown")
x = imagewriter.inspect(XZ)
t.eq((x["kind"], x["compression"], x["size"], x["size_exact"]), ("raw", "xz", 3 * MiB, True), "xz: unpacked size from the index")
g = imagewriter.inspect(GZ)
t.eq((g["kind"], g["compression"], g["size_exact"]), ("hybrid", "gz", False), "gz: kind read through it, size unknown")
for bad, why in ((TINY, "too small"), (os.path.join(IMG, "missing.iso"), "not a file"), ("", "Choose")):
    try:
        imagewriter.inspect(bad)
        t.ok(False, "refused: %s" % why)
    except imagewriter.Refused as e:
        t.ok(why in str(e), "refused: %s (%s)" % (why, e))
t.eq(imagewriter.sha256(HYB), __import__("hashlib").sha256(HYB_DATA).hexdigest(), "SHA-256 of the file")

F = fixture.setup(os.path.join(W, "extra"), "extra")


def stick(name, size, model, **kw):
    return {"name": name, "kname": name, "path": "/dev/" + name, "type": "disk", "size": size,
            "fstype": None, "label": None, "pttype": "dos", "ptuuid": "pt-" + name, "mountpoints": [],
            "model": model, "serial": "SER-" + name.upper(), "vendor": "USB", "tran": "usb", "rota": False,
            "rm": True, "ro": False, "hotplug": True, "log-sec": 512, "wwn": None, "rev": "1.0",
            "children": kw.pop("children", []), **kw}


def part(disk, n, size, **kw):
    d = {"name": "%s%d" % (disk, n), "kname": "%s%d" % (disk, n), "path": "/dev/%s%d" % (disk, n), "type": "part",
         "size": size, "fstype": None, "label": None, "uuid": None, "partuuid": None, "parttype": "0x0c",
         "partflags": None, "mountpoints": [], "fsavail": None, "fssize": None, "fsused": None,
         "pkname": disk, "start": 2048, "log-sec": 512}
    d.update(kw)
    return d


def add(*nodes):
    fixture.edit(F, lambda bd: bd.extend(nodes))


add(stick("sdj", 16 * GiB, "Transcend 16GB", children=[
        part("sdj", 1, 4 * GiB, fstype="iso9660", label="d-live 13.7.0", uuid="2025-01-01-00-00-00-00"),
        part("sdj", 2, 3 * MiB, fstype="vfat", parttype="0xef", uuid="AB12-CD34")]),
    stick("sdk", 128 * GiB, "Samsung T7", tran="usb", rm=False, hotplug=True, children=[
        part("sdk", 1, 100 * GiB, fstype="exfat", label="T7", uuid="T7-UUID",
             mountpoints=["/run/media/user/T7"], fsavail=50 * GiB, fssize=100 * GiB, fsused=50 * GiB)]),
    stick("sdl", 32 * GiB, "Backup Stick", children=[
        part("sdl", 1, 32 * GiB - 2 * MiB, fstype="ext4", label="BACKUPSTICK", uuid="bk-uuid",
             mountpoints=["/run/media/user/BACKUPSTICK"], fsavail=GiB, fssize=31 * GiB, fsused=30 * GiB)]),
    stick("sdm", 2 * MiB, "Tiny Card", tran="mmc"),
    stick("sdn", 8 * GiB, "Locked SD", ro=True),
    stick("sdo", 16 * GiB, "Rescue Stick", children=[
        part("sdo", 1, 15 * GiB, fstype="ext4", label="rescue", uuid="rescue-uuid", mountpoints=["/"])]))
os.makedirs(os.path.join(F, "root", "run/media/user/BACKUPSTICK", "backups"), exist_ok=True)
os.makedirs(os.path.join(F, "root", "run/media/user/T7"), exist_ok=True)

sec("which drives may be written")
lay = disks.Layout(read_smart=False)
why = {d.kname: w for d, w in imagewriter.targets(lay)}
for k in ("nvme0n1", "sda", "sdb", "sdc", "sdd"):
    t.ok(why.get(k), "this PC's %s is never offered: %s" % (k, why.get(k)))
t.ok("running system" in why["nvme0n1"], "the system disk: refused as the running system")
t.ok("removable or USB" in why["sdd"], "the internal clone: not removable")
t.eq(why["sde"], "", "the fixture's USB stick may be written")
t.eq(why["sdj"], "", "a stick holding an earlier live image (ESP) may be written")
t.eq(why["sdk"], "", "a USB SSD (hotplug, not rm) may be written")
t.ok("backups" in why["sdl"], "a stick holding a kept backup folder is refused: %s" % why["sdl"])
t.eq(why["sdm"], "", "an SD card (mmc) may be written")
t.ok("write-protected" in why["sdn"], "a write-protected card is refused")
t.ok("running system" in why["sdo"], "a stick the system runs from is refused: %s" % why["sdo"])
t.ok("removable or USB" in why["sdi"], "the protected Kingston is not offered")
add(stick("sdp", 16 * GiB, "Listed Stick", serial="KINGSTON-PROTECT-ME"))
lay = disks.Layout(read_smart=False)
t.ok("protected-disk list" in imagewriter.target_why(lay.find("sdp")), "a stick on protected.json is refused")

sec("the plan")
info = imagewriter.inspect(HYB)


def refused(dev, inf=info):
    try:
        imagewriter.plan(disks.Layout(read_smart=False), inf, dev)
    except imagewriter.Refused as e:
        return str(e)
    return ""


t.ok("running system" in refused("/dev/nvme0n1"), "plan to the system disk refused")
t.ok("running system" in refused("/dev/nvme0n1p2"), "a partition of it names the disk: refused")
t.ok("larger than" in refused("/dev/sdm"), "image larger than the drive refused")
t.ok("without a USB boot record" in refused("/dev/sde", imagewriter.inspect(PLAIN)), "plain ISO refused (Files mode later)")
t.ok("not a disk" in refused("/dev/nope"), "unknown device refused")
p = imagewriter.plan(disks.Layout(read_smart=False), info, "/dev/sdj")
t.eq(p.question, "Everything on Transcend 16GB (16.00 GB) will be erased.", "the question names model and size")
t.eq(len(p.erased), 2, "both volumes listed as erased")
t.ok(any("EFI System Partition" in w or "bootable" in w for w in p.warnings), "the old live image named in the notes")
t.eq(p.typed, False, "16 GB: no typed confirmation")
pk = imagewriter.plan(disks.Layout(read_smart=False), info, "/dev/sdk")
t.eq((pk.typed, pk.confirm_word), (True, "Samsung T7"), "128 GB: type the model")
t.eq([v.path for v in pk.unmounts], ["/dev/sdk1"], "the mounted volume is unmounted first")
t.ok(pk.steps[0].startswith("Filesystem.Unmount /dev/sdk1") and "OpenForRestore" in pk.steps[1], "dry run order")
t.ok("Typed confirmation: Samsung T7" in imagewriter.plan_text(pk), "plan text")
t.ok(json.dumps(pk.as_dict(), default=str), "plan as JSON")
pg = imagewriter.plan(disks.Layout(read_smart=False), imagewriter.inspect(GZ), "/dev/sdm")
t.ok(any("known only while writing" in n for n in pg.notes), "gz with unknown size: planned with a note")

BUS = fixture.Bus(F)
CLIENT = udisks.Client()


def drive(k, n):
    with open(os.path.join(F, "devs", k), "rb") as f:
        return f.read(n)


def calls(method=None):
    c = fixture.calls(F)
    return [x for x in c if method is None or x["method"] == method]


def write(dev, img=HYB, verify=True, cancel=None, progress=None):
    pl = imagewriter.plan(disks.Layout(read_smart=False), imagewriter.inspect(img), dev, verify=verify)
    return pl, imagewriter.execute(pl, CLIENT, progress=progress, cancel=cancel)


try:
    sec("a write on the stand-in")
    t.ok(CLIENT.standin, "the client talks to the stand-in")
    seen = []
    pl, r = write("/dev/sdk", progress=lambda ph, d, tot, *a: seen.append(ph))
    t.ok(r.ok and r.verified, "written and verified: %s" % r.message)
    t.eq(drive("sdk", len(HYB_DATA)), HYB_DATA, "the drive holds the image's bytes")
    t.eq(r.written, len(HYB_DATA), "written bytes")
    t.ok({"unmount", "write", "flush", "verify"} <= set(seen), "progress phases: %s" % sorted(set(seen)))
    t.eq([c["method"] for c in calls()][-3:], ["Unmount", "OpenForRestore", "OpenForBackup"], "udisks calls in order")
    t.ok(all(c["args"][-1].get("auth.no_user_interaction") is False for c in calls()), "polkit may ask on every call")
    t.ok("written and verified" in "\n".join(fixture.log(F, "changes.log")).lower(), "logged in changes.log")
    pl2, r2 = write("/dev/sde", img=XZ)
    t.ok(r2.ok and r2.verified, "an .xz image unpacked while writing: %s" % r2.message)
    t.eq(drive("sde", len(RAW_DATA)), RAW_DATA, "the .xz image's bytes on the drive")

    sec("polkit and busy")
    fixture.polkit(F, deny=["OpenForRestore"])
    _pl, r = write("/dev/sdj")
    t.ok(not r.ok and "password was not given" in r.message and r.written == 0, "polkit denied: %s" % r.message)
    fixture.polkit(F, dismiss=["OpenForRestore"])
    _pl, r = write("/dev/sdj")
    t.ok("prompt was closed" in r.message, "polkit dismissed")
    fixture.polkit(F)
    fixture.edit(F, lambda bd: [n for n in bd if n["name"] == "sdj"][0]["children"][1].update(
        mountpoints=["/run/media/user/AB12-CD34"]))
    fixture.polkit(F, busy=["Unmount"])
    n_before = len(calls("OpenForRestore"))
    _pl, r = write("/dev/sdj")
    t.ok("in use" in r.message and "Nothing was written" in r.message, "a busy volume: %s" % r.message)
    t.eq(len(calls("OpenForRestore")), n_before, "busy: the drive was never opened")
    fixture.polkit(F)

    sec("the stick pulled mid-write")
    big, big_data = make_image("big.iso", size=12 * MiB)
    fixture.polkit(F, pull_after=5 * MiB)
    _pl, r = write("/dev/sdj", img=big)
    t.ok(not r.ok and "stopped answering" in r.message and r.unusable, "pulled: %s" % r.message)
    t.ok(imagewriter.NOT_USABLE in r.message, "says the drive is not usable until written again")
    fixture.polkit(F)
    import time
    for _ in range(50):
        if not disks.Layout(read_smart=False).find("sdj"):
            break
        time.sleep(0.1)
    t.ok(disks.Layout(read_smart=False).find("sdj") is None, "the stand-in drive is gone")
    _pl = None
    try:
        imagewriter.eject("/dev/sdj", CLIENT)
    except Exception as e:      # noqa: BLE001
        t.ok(False, "eject of a gone drive raised %r" % e)

    sec("verify mismatch")
    fixture.polkit(F, corrupt=True)
    _pl, r = write("/dev/sde")
    t.ok(not r.ok and r.verified is False and "Verify failed" in r.message, "a flipped byte: %s" % r.message)
    fixture.polkit(F)

    sec("cancel")
    ev = threading.Event()
    _pl, r = write("/dev/sde", img=big, cancel=ev, progress=lambda ph, d, *a: ev.set() if ph == "write" else None)
    t.ok(r.cancelled and r.unusable and "not usable" in r.message, "cancelled: %s" % r.message)
    t.eq(drive("sde", MiB), b"\0" * MiB, "the first MiB is zeroed (not half bootable)")

    sec("unpacked image larger than the drive")
    add(stick("sdq", 2 * MiB, "Tiny Stick"))
    _pl, r = write("/dev/sdq", img=GZ)
    t.ok(not r.ok and "larger than the drive" in r.message and r.unusable, "gz too big: %s" % r.message)
    t.eq(len(drive("sdq", 4 * MiB)), 2 * MiB, "the drive file did not grow")

    sec("the drive changed since the plan")
    pl = imagewriter.plan(disks.Layout(read_smart=False), imagewriter.inspect(HYB), "/dev/sde")
    fixture.edit(F, lambda bd: [n for n in bd if n["name"] == "sde"][0].update(serial="OTHER-STICK"))
    n_before = len(calls("OpenForRestore"))
    r = imagewriter.execute(pl, CLIENT)
    t.ok("changed since" in r.message and len(calls("OpenForRestore")) == n_before, "changed: refused, never opened")

    sec("the change gate")
    real = udisks.Client(address="")
    pl = imagewriter.plan(disks.Layout(read_smart=False), imagewriter.inspect(HYB), "/dev/sde")
    r = imagewriter.execute(pl, real)
    t.ok(not r.ok and "test harness" in r.message, "the real udisks is never reached in the harness: %s" % r.message)
    t.ok(not imagewriter.eject("/dev/sde", real)[0], "eject through the real udisks refused too")
    os.environ["NFUA_DISKMGMT_READONLY"] = "1"
    t.ok("Read-only" in (udisks.gate(real) or ""), "read-only mode")
    del os.environ["NFUA_DISKMGMT_READONLY"]

    sec("eject")
    fixture.edit(F, lambda bd: [n for n in bd if n["name"] == "sde"][0]["children"].append(
        part("sde", 1, 3 * MiB, fstype="vfat", uuid="NEW-1", mountpoints=["/run/media/user/NEW-1"])))
    ok, msg = imagewriter.eject("/dev/sde", CLIENT)
    t.ok(ok and "can be removed" in msg, "eject: %s" % msg)
    t.eq([c["method"] for c in calls()][-2:], ["Unmount", "PowerOff"], "unmounted what got mounted, then powered off")
    t.ok(disks.Layout(read_smart=False).find("sde") is None, "the drive left")
    ok, msg = imagewriter.eject("/dev/nvme0n1", CLIENT)
    t.ok(not ok and "running system" in msg, "eject of the system disk refused")

    sec("command line")
    env = dict(os.environ)

    def cli(*a):
        return subprocess.run([sys.executable, os.path.join(HERE, "run.py")] + list(a), capture_output=True,
                              text=True, env=env, timeout=60)
    c = cli("--image-info", HYB, "--json")
    t.eq((c.returncode, json.loads(c.stdout)["kind"]), (0, "hybrid"), "--image-info --json")
    c = cli("--image-info", HYB, "--sha256")
    t.ok(c.returncode == 0 and __import__("hashlib").sha256(HYB_DATA).hexdigest() in c.stdout, "--image-info --sha256")
    c = cli("--targets", "--json")
    js = json.loads(c.stdout) if c.returncode == 0 else []
    t.ok(any(d["device"] == "/dev/sdk" and d["ok"] for d in js) and
         any(d["device"] == "/dev/nvme0n1" and not d["ok"] for d in js), "--targets --json")
    c = cli("--write", HYB, "--to", "/dev/sdk", "--dry-run")
    t.ok(c.returncode == 0 and "OpenForRestore" in c.stdout and "Samsung T7" in c.stdout, "--write --dry-run")
    c = cli("--write", HYB, "--to", "/dev/nvme0n1", "--dry-run", "--json")
    t.ok(c.returncode == 1 and "running system" in json.loads(c.stdout)["refused"], "--write to the system disk: refused")
    c = cli("--plan", "format", "/dev/sda2", "--json")
    js = json.loads(c.stdout)
    t.ok(c.returncode == 0 and js["allowed"] is True and js["tier"] == "C" and js["reason"] == "", "--plan format --json: allowed, C (%s)" % {k: js.get(k) for k in ("allowed", "tier", "reason", "refused")})
    c = cli("--plan", "format", "/dev/nvme0n1p2", "--json")
    js = json.loads(c.stdout)
    t.ok(c.returncode == 1 and js["allowed"] is False and js["tier"] == "A" and "cannot format" in js["reason"],
         "--plan format of the system volume: not allowed, A, reason (%s)" % js)
    c = cli("--plan", "format", "/dev/sdd2", "--json")
    js = json.loads(c.stdout)
    t.ok(js["allowed"] is True and js["tier"] == "B" and js["reason"], "--plan format of the clone: B with the reason")
    n_before = len(calls("OpenForRestore"))
    c = cli("--write", HYB, "--to", "/dev/sdk")
    t.ok(c.returncode == 2 and "only plans" in c.stderr, "--write without --dry-run: usage, nothing written")
    t.eq(len(calls("OpenForRestore")), n_before, "the command line never opened the drive")
    t.eq(fixture.log(F, "traps.log"), [], "no disk tool trap fired")
finally:
    BUS.stop()
if not os.environ.get("W") and os.path.basename(W).startswith("nfua-diskmgmt-writer-"):
    import shutil
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
