"""Clean and Format with no screen, on the STAND-IN udisks2 (private bus; never a real disk):
Format on a USB stick written with a hybrid ISO wipes the whole stick (new MBR, one exFAT volume
over the full size, mounted), tier C, "whole disk" in the plan; GPT above 2 TB; refusals for an
internal disk, a stick the system runs from or holding /boot/efi; plain data sticks keep the
volume Format; the Claude gate."""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-diskmgmt-wipe-")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire       # noqa: E402,F401
import fixture    # noqa: E402
import isostick   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import actions    # noqa: E402
import disks      # noqa: E402
import udisks     # noqa: E402

t = Checks("wipe")
GiB, MiB = isostick.GiB, isostick.MiB
F = fixture.setup(os.path.join(W, "extra"), "extra")
fixture.edit(F, lambda bd: bd.extend(isostick.drives()))
for m in ("d-live 13.7.0 kd amd64",):
    os.makedirs(os.path.join(F, "root", "run/media/user", m), exist_ok=True)


def lay():
    return disks.Layout(read_smart=False)


def plan(action, target, **params):
    return actions.make_plan(lay(), action, target, params, client=CLIENT)


def refused(action, target, **params):
    try:
        plan(action, target, **params)
    except actions.Refused as e:
        return str(e)
    return ""


BUS = fixture.Bus(F)
CLIENT = udisks.Client()
try:
    print("== which drives", flush=True)
    L = lay()
    t.ok(actions.image_layout(L.find("sdj")), "the hybrid-ISO stick has an image layout")
    t.ok(not actions.image_layout(L.find("sde")), "a plain NTFS data stick does not")
    t.eq(actions.format_target(L.find("sdj1"))[0], "wipe", "Format on its ISO volume = the whole stick")
    t.eq(actions.format_target(L.find("sdj2"))[0], "wipe", "... and on its EFI image partition")
    t.eq(actions.format_target(L.find("sde1"))[0], "format", "a data stick's volume: the volume Format")
    t.eq(actions.format_target(L.find("sda2"))[0], "format", "an internal volume: the volume Format")

    print("== the plan", flush=True)
    p = plan("format", "/dev/sdj1")
    t.eq((p.action, p.tier, p.target), ("wipe", "C", "sdj"), "format sdj1 → wipe of sdj, tier C")
    d = p.as_dict()
    t.eq((d["scope"], d["whole_disk"], d["drive"]["size"]), ("whole disk", True, 15 * GiB), "JSON says whole disk, real size")
    t.ok("whole USB drive Transcend 16GB (15.00 GB)" in p.question and "d-live 13.7.0" in p.question,
         "the question names the whole drive, its size and what goes")
    calls = p.dry_run()
    t.ok(calls[0].endswith("Filesystem.Unmount({})  on /dev/sdj1"), "unmount the ISO first")
    t.ok("Block.Format('dos', {})  on /dev/sdj" in calls[1], "new MBR table")
    size = 15 * GiB - MiB
    t.ok("CreatePartitionAndFormat(1048576, %d, '0x07', '', {}, 'exfat'" % size in calls[2], "one exFAT partition over the rest")
    t.ok(calls[3].endswith("Filesystem.Mount({})  on /dev/sdj1"), "then mount it")
    t.eq(p.params["fs"], "exfat", "exFAT by default")
    t.eq(len(calls), 4, "four calls")
    t.eq(plan("wipe", "/dev/sdj", fs="vfat").params["fs"], "vfat", "FAT32 offered at or under 32 GB")
    t.ok("up to 32 GB" in refused("wipe", "/dev/sde", fs="vfat"), "FAT32 refused on the 64 GB stick")
    pg = plan("format", "/dev/sdr1")
    t.ok(pg.action == "wipe" and "Block.Format('gpt'" in pg.dry_run()[0] and pg.params["style"] == "gpt",
         "above 2 TB: GPT")
    t.eq(plan("wipe", "/dev/sde").tier, "C", "Clean and Format on a data stick: C")

    print("== refusals", flush=True)
    t.ok("removable drives" in refused("wipe", "/dev/sda"), "an internal disk: refused")
    t.ok("removable drives" in refused("wipe", "/dev/sdu"), "an internal disk with an ISO layout: refused")
    t.ok("FAT32, or ext4, not" in refused("format", "/dev/sdu1") or "not 'iso9660'" in refused("format", "/dev/sdu1"),
         "its ISO volume keeps the volume refusal: %s" % refused("format", "/dev/sdu1"))
    t.ok("running system" in refused("wipe", "/dev/nvme0n1"), "the system disk: refused")
    t.ok("running system" in refused("wipe", "/dev/sds"), "a stick the system runs from: refused (A)")
    t.ok("running system" in refused("wipe", "/dev/sdt"), "a stick holding /boot/efi: refused (A)")
    t.ok(refused("format", "/dev/sds1"), "and Format of its / volume stays refused")
    t.ok(refused("wipe", "/dev/sr0"), "the DVD drive: refused")

    print("== on the stand-in", flush=True)
    ok, msg = actions.execute(p, CLIENT)
    t.ok(ok, "done: %s" % msg)
    L = lay()
    dj = L.find("sdj")
    t.eq([(v.path, v.fstype, v.label) for v in dj.volumes], [("/dev/sdj1", "exfat", "USB")], "one exFAT volume USB")
    t.eq(dj.volumes[0].size, size, "over the whole stick")
    t.ok(dj.volumes[0].mounted, "mounted again")
    t.eq(dj.pttype, "dos", "MBR table")
    t.ok(not actions.image_layout(dj), "no image layout any more")
    t.eq([c["method"] for c in fixture.calls(F)][-4:], ["Unmount", "Format", "CreatePartitionAndFormat", "Mount"],
         "the udisks calls in order")
    t.ok(any("\tdone\t" in x and "\twipe\t" in x for x in fixture.log(F, "changes.log")), "logged as done wipe")

    print("== a busy drive (udev re-probing, an automounter)", flush=True)
    os.environ["NFUA_DISKMGMT_BACKOFF_SCALE"] = "0.01"

    def fresh_stick():
        def put(bd):
            bd[:] = [n for n in bd if n["name"] != "sdj"] + [isostick.drives()[0]]
        fixture.edit(F, put)
        try:
            os.remove(os.path.join(F, "busy-count.json"))
        except OSError:
            pass
    fresh_stick()
    fixture.polkit(F, busy_times={"Format": 2}, remount_on_busy="sdj1")
    n0 = len(fixture.calls(F))
    ok, msg = actions.execute(plan("format", "/dev/sdj1", fs="vfat", label="stick"), CLIENT)
    t.ok(ok, "busy twice (mounted again by the desktop meanwhile), then done: %s" % msg)
    seq = [(c["method"], c["result"]) for c in fixture.calls(F)[n0:]]
    t.eq([m for m, r in seq if m == "Format" and "busy" in r], ["Format", "Format"], "two busy answers, retried")
    t.ok(sum(1 for m, r in seq if m == "Unmount" and r == "ok") >= 2, "the re-mounted partition was unmounted again")
    dj = lay().find("sdj")
    t.eq([(v.fstype, v.label) for v in dj.volumes], [("vfat", "STICK")], "the stick: one FAT32 volume (the choice reached the plan)")
    t.ok(any("after: STICK FAT32" in x for x in fixture.log(F, "changes.log")[-1:]), "changes.log: after FAT32")

    fresh_stick()
    sysroot = os.path.join(W, "sys")
    os.makedirs(os.path.join(sysroot, "block", "sdj", "sdj1", "holders", "dm-3"), exist_ok=True)
    os.environ["NFUA_DISKMGMT_SYS"] = sysroot
    fixture.polkit(F, busy_times={"Format": 99})
    ok, msg = actions.execute(plan("format", "/dev/sdj1"), CLIENT)
    t.ok(not ok and "could not be cleaned and formatted" in msg, "stays busy: fails")
    t.ok("stayed busy" in msg and "Device or resource busy" in msg, "says why (busy)")
    t.ok("sdj1 held by dm-3" in msg, "names what holds it (sysfs holders)")
    t.ok("Nothing on the drive was changed" in msg and "mounted again" in msg, "unchanged, and mounted again")
    t.ok("What to try:" in msg and "unplug" in msg, "what to try")
    dj = lay().find("sdj")
    t.ok(dj.volumes[0].fstype == "iso9660" and dj.volumes[0].mounted, "the ISO volume is mounted again")
    t.eq(sum(1 for c in fixture.calls(F) if c["method"] == "CreatePartitionAndFormat" and c["device"] == "/dev/sdj"),
         2, "no partition created after the failed wipe (only the two earlier successful runs)")
    print(msg, flush=True)
    del os.environ["NFUA_DISKMGMT_SYS"]
    fixture.polkit(F)

    print("== the desktop mounts the new volume first (AlreadyMounted)", flush=True)
    fresh_stick()
    fixture.polkit(F, automount_new=True)
    ok, msg = actions.execute(plan("format", "/dev/sdj1"), CLIENT)
    t.ok(ok and msg.endswith("It is mounted at /run/media/user/USB.") and "failed" not in msg,
         "AlreadyMounted counts as mounted: %s" % msg)
    last = fixture.log(F, "changes.log")[-1]
    t.ok("\tdone\t" in last and "already mounted at /run/media/user/USB by the desktop" in last and "failed" not in last,
         "changes.log: done, already mounted by the desktop")
    t.eq([c["result"].split(":")[0] for c in fixture.calls(F) if c["method"] == "Mount"][-1], "refused",
         "(udisks did answer AlreadyMounted)")
    fixture.polkit(F)

    print("== the gate and the command line", flush=True)
    real = udisks.Client(address="")
    ok, msg = actions.execute(plan("wipe", "/dev/sdr"), real)
    t.ok(not ok and "test harness" in msg, "the real udisks is never reached: %s" % msg)
    env = dict(os.environ)
    c = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan", "format", "/dev/sdr1", "--json"],
                       capture_output=True, text=True, env=env, timeout=60)
    js = json.loads(c.stdout)
    t.ok(c.returncode == 0 and js["allowed"] and js["tier"] == "C" and js["scope"] == "whole disk",
         "--plan format of the ISO volume: allowed, C, whole disk")
    c = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan", "format", "/dev/sds1", "--json"],
                       capture_output=True, text=True, env=env, timeout=60)
    js = json.loads(c.stdout)
    t.ok(c.returncode == 1 and not js["allowed"] and js["tier"] == "A", "--plan format of / on a stick: A, not allowed")
    t.eq(fixture.log(F, "traps.log"), [], "no disk tool trap fired")
finally:
    BUS.stop()
if not os.environ.get("W") and os.path.basename(W).startswith("nfua-diskmgmt-wipe-"):
    import shutil
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
