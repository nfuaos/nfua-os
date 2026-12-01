"""Plans and changes with no screen. Every change goes to the STAND-IN udisks2 on a private
dbus-daemon (tests/standin_udisks.py; never the system bus, the real udisksd, a disk or a loop
device). Real file-system tools run only on image files in the throwaway folder, without root.

Covers: the tier of every action on this PC, the dry-run text and JSON, the classic refusals, the
B warning naming backups and the restart shortcut, every action's udisks calls and result, polkit
refusals, the fresh-read refusal, the change gate (Claude session, harness, read-only), the change
log, and the shrink minimum from resize2fs / ntfsresize on images."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-diskmgmt-actions-")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire      # noqa: E402,F401
import fixture   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import actions   # noqa: E402
import disks     # noqa: E402
import udisks    # noqa: E402

t = Checks("actions")
GiB = 1024 ** 3


def sec(name):
    print("== %s" % name, flush=True)


def plan(action, target, **params):
    return actions.make_plan(disks.Layout(read_smart=False), action, target, params, client=CLIENT)


def run(action, target, **params):
    p = plan(action, target, **params)
    return p, actions.execute(p, CLIENT)


def refused(action, target, **params):
    try:
        plan(action, target, **params)
    except actions.Refused as e:
        return str(e)
    return ""


def node(F, kname):
    data = json.load(open(os.path.join(F, "lsblk.json")))
    for n, _p in fixture_walk(data["blockdevices"]):
        if n.get("kname") == kname:
            return n
    return None


def fixture_walk(ns, parent=None):
    for n in ns:
        yield n, parent
        yield from fixture_walk(n.get("children") or [], n)


# ---------------------------------------------------------------- this PC: tiers and dry runs
F = fixture.setup(os.path.join(W, "thispc"))
BUS = fixture.Bus(F)
CLIENT = udisks.Client()
try:
    sec("stand-in udisks")
    t.ok(CLIENT.standin, "the client talks to the stand-in")
    t.ok(len(CLIENT.objects()) >= 13, "objects listed")
    t.eq(CLIENT.block_path("/dev/sdd2"), "/org/freedesktop/UDisks2/block_devices/sdd2", "block object by device")
    t.eq(CLIENT.can("Resize", "ntfs")[0], True, "CanResize answered")

    sec("tier A on this PC: the classic refusals")
    t.eq(refused("delete", "nvme0n1p2"), "You cannot delete the system partition: Linux runs from it.", "delete C:")
    t.ok(refused("format", "C:").startswith("You cannot format this volume: the running Linux system is on it"),
         "format C: (by letter)")
    t.eq(refused("delete", "nvme0n1p1"), "You cannot delete the EFI System Partition: the running system started from it.",
         "delete the running ESP")
    t.ok("cannot modify the drive letter or paths of your system volume" in refused("paths", "nvme0n1p2", op="add", path="/mnt/empty"),
         "paths of C:")
    t.ok("partition table of the disk of the running system" in refused("shrink", "nvme0n1p2"), "shrink C:")
    t.ok("disk of the running system" in refused("convert", "nvme0n1"), "convert Disk 0")
    t.ok("disk of the running system" in refused("offline", "Disk 0"), "offline Disk 0")
    t.ok(refused("label", "nvme0n1p2").startswith("Refused: in use by the running system"), "relabel C:")
    t.ok(refused("unmount", "/boot/efi").startswith("Refused"), "unmount /boot/efi")

    sec("tier B on this PC: the Linux clone, named")
    p = plan("delete", "sdd2")
    t.eq((p.tier, p.confirm_word), ("B", "linux_clone"), "delete linux_clone: B, type its label")
    w = "\n".join(p.warnings)
    t.ok("backups, which you asked to keep (122 GB in all" in w, "names backups with its total: %s" % w[w.find("Your"):][:120])
    t.ok("full-2026-11-13 (112 GB)" in w and "full-2026-11-13-before-update (118 GB)" in w,
         "names both full copies with sizes")
    t.ok("5 smaller snapshots" in w and "backup.timer" in w, "the smaller snapshots and the user's note (timer)")
    t.ok("restart-to linux" in w, "restart-to linux stops working")
    t.ok("Ubuntu 26.04.1 LTS, started through EFI_CLONE" in w, "the installed system")
    t.ok("A Steam library: Games (240 GB)" in w, "the Steam library")
    t.eq(p.dry_run(), ["org.freedesktop.UDisks2.Filesystem.Unmount({})  on /dev/sdd2",
                       "org.freedesktop.UDisks2.Partition.Delete({})  on /dev/sdd2"], "dry run: unmount, delete")
    t.eq([(x["kind"], x["title"]) for x in p.after], [("volume", "EFI_CLONE"), ("gap", "Unallocated")], "after map")
    t.eq(plan("delete", "sdd1").confirm_word, "EFI_CLONE", "the clone's ESP: B, type EFI_CLONE")
    t.ok("restart-to linux" in "\n".join(plan("format", "sdd1").warnings), "formatting the clone's ESP names restart-to linux")
    pw = plan("delete", "sdc3")
    t.eq((pw.tier, pw.confirm_word), ("B", "Disk 3 partition 3"), "the other system's ESP has no label: type 'Disk 3 partition 3'")
    t.ok("restart-to windows" in "\n".join(pw.warnings), "names restart-to windows")
    pe = plan("format", "E:")
    t.ok(pe.warnings[0].startswith('Note: the label says "INTEL SSD", but this volume is on Disk 3 (Samsung SSD 850 EVO 1TB)'),
         "the misleading INTEL SSD label is explained first")
    pu = plan("unmount", "sdd2")
    t.eq(pu.tier, "B", "unmounting the clone is B (the nightly backup fails)")
    t.eq(plan("mount", "sdd1").tier, "C", "mounting its ESP only adds: C")
    pc = plan("convert", "Disk 2")
    t.eq((pc.tier, pc.confirm_word), ("B", "Samsung SSD 870 EVO 2TB"), "convert a disk with volumes: B, type the model")
    t.ok(pc.dry_run()[0].endswith("Unmount({})  on /dev/sdb1") and "Block.Format('dos', {})  on /dev/sdb" in pc.dry_run()[1],
         "convert: unmount Data, new MBR table")

    sec("tier C on this PC: the classic texts")
    pf = plan("format", "G:", label="Torrent")
    t.eq(pf.tier, "C", "format Torrent: C")
    t.eq(pf.question, actions.WIN_TEXT["format"], "the classic format text")
    t.eq(pf.dry_run(), ["org.freedesktop.UDisks2.Filesystem.Unmount({})  on /dev/sda2",
                        "org.freedesktop.UDisks2.Block.Format('ntfs', {update-partition-type: True, label: 'Torrent'})  on /dev/sda2",
                        "org.freedesktop.UDisks2.Filesystem.Mount({})  on /dev/sda2"], "format dry run")
    t.eq([v.id for v in pf.unmounts], ["sda2"], "mounted: unmounted first")
    t.eq(plan("delete", "Data").question, actions.WIN_TEXT["delete"], "the classic delete text")
    t.ok("FAT32 is offered for volumes up to 32 GB" in refused("format", "sda2", fs="vfat"), "no FAT32 on 3.6 TB")
    t.ok("at most 32 characters" in refused("format", "sda2", label="x" * 40), "NTFS label length")
    t.ok("Only partitions on an MBR disk" in refused("active", "sda2"), "Mark Active greyed on GPT")
    t.ok("no unallocated space directly after" in refused("extend", "sda2"), "Extend needs free space after it")
    t.ok(refused("paths", "sdb1", op="add", path="/mnt/full").startswith("You can mount a drive only in an empty folder"),
         "mount path must be an empty folder")
    t.ok("system folder" in refused("paths", "sdb1", op="add", path="/etc/x"), "no system folders")
    t.ok("Only removable disks" in refused("offline", "Disk 1"), "Offline: internal disks greyed")
    t.eq(actions.available(None, disks.Layout(read_smart=False).find("sda2"), "mirror"), actions.NOT_ON_THIS_PC,
         "Add Mirror: not available on this PC")

    sec("command line --plan (read only)")
    env = dict(os.environ)

    def cli(*a, extra=None):
        p = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan"] + list(a), capture_output=True,
                           text=True, env=dict(env, **(extra or {})), timeout=120)
        return p.returncode, p.stdout, p.stderr
    before_calls = len(fixture.calls(F))
    rc, out, err = cli("delete", "sdd2")
    t.ok(rc == 0 and "Tier B" in out and "Type to confirm: linux_clone" in out and "backups" in out, "--plan text")
    rc, out, err = cli("format", "G:", "label=Torrent", "--json")
    d = json.loads(out)
    t.eq((rc, d["tier"], len(d["udisks_calls"])), (0, "C", 3), "--plan --json")
    rc, out, err = cli("delete", "nvme0n1p2", "--json")
    t.eq((rc, json.loads(out)["refused"]), (1, "You cannot delete the system partition: Linux runs from it."), "--plan refused: 1")
    t.eq(cli("explode", "sda2")[0], 2, "unknown action: 2")
    t.eq(cli("format")[0], 2, "missing target: 2")
    t.eq(cli("format", "sda2", "label")[0], 2, "option without =: 2")
    rc, out, err = cli("delete", "sdd2", extra={"CLAUDECODE": "1"})
    t.eq(rc, 0, "--plan also works from a Claude session (read only)")
    t.eq(len(fixture.calls(F)), before_calls, "--plan sent nothing that changes (only reads)")

    sec("drive letters through the Explorer (stand-in run.py)")
    import letters
    info = letters.read()
    t.ok(info and "H" not in info["free"] and "I" in info["free"], "the Explorer's letters read: H in use, I free")
    t.ok(refused("letter", "sda2", letter="H").startswith("Drive letter H: is already taken"), "a letter in use: the classic text")
    t.ok("system volume or boot volume" in refused("letter", "C:", letter="K"), "C: refused (tier A)")
    t.ok("EFI System Partition gets no drive letter" in refused("letter", "sdd1", letter="K"), "no letter for an ESP")
    t.ok("already has the drive letter G:" in refused("letter", "sda2", letter="G"), "the same letter: refused")
    p = plan("letter", "sda2", letter="I")
    t.eq((p.tier, p.question), ("C", actions.LETTER_QUESTION), "changing a letter: the usual question, tier C")
    t.eq(p.dry_run(), ["explorer --set-letter /dev/sda2 I  (the Explorer's letter: no udisks call, no password)"],
         "dry run: one Explorer call, by device")
    t.ok("UUID A000000000000001" in p.warnings[0], "says the letter follows the UUID")
    nc = len(fixture.calls(F))
    ok, msg = actions.execute(p, CLIENT)
    t.ok(ok and msg == "Torrent (G:): drive letter I:.", "set: %s" % msg)
    cur_letters = json.load(open(os.path.join(F, "explorer.json")))["letters"]
    t.eq(cur_letters["A000000000000001"], "I", "the stand-in Explorer config migrated to UUID key with I")
    t.ok("Torrent" not in cur_letters, "legacy label key auto-migrated away")
    t.eq(disks.Layout(read_smart=False).find("sda2").name, "Torrent (I:)", "Disk Management shows Torrent (I:)")
    t.eq(len(fixture.calls(F)), nc, "no udisks call for a letter")
    t.eq(fixture.log(F, "explorer.log")[-1], "--set-letter /dev/sda2 I", "the device is the target")
    t.ok("\tdone\ttier C\tletter\tTorrent (G:)" in open(os.path.join(F, "changes.log")).read(), "logged")
    p = plan("letter", "sda2", letter="none")
    ok, msg = actions.execute(p, CLIENT)
    cur_letters = json.load(open(os.path.join(F, "explorer.json")))["letters"]
    t.ok(ok and "removed" in msg and cur_letters.get("A000000000000001") == "-" and "Torrent" not in cur_letters,
         "Remove = letter none (writes '-' NO_LETTER)")
    t.eq(plan("letter", "sda2", letter="G").question, "", "adding a letter to a volume without one: no question")
    run("letter", "sda2", letter="G")
    p = plan("letter", "sda2", letter="I")
    cfg = json.load(open(os.path.join(F, "explorer.json")))
    cfg["letters"]["A000000000000002"] = "I"
    json.dump(cfg, open(os.path.join(F, "explorer.json"), "w"))
    ok, msg = actions.execute(p, CLIENT)
    t.ok(not ok and msg.startswith("Drive letter I: is already taken"), "taken between plan and click: refused (%s)" % msg)
    cfg["letters"]["A000000000000002"] = "D"
    json.dump(cfg, open(os.path.join(F, "explorer.json"), "w"))
    # M-101 1-click swap (and refusal of C: swap)
    t.ok("system volume" in refused("letter", "sda2", letter="C", swap=True), "1-click swap refuses C:")
    ps = plan("letter", "sda2", letter="D", swap=True)
    t.eq(len(ps.steps), 3, "swap plan has 3 steps (unassign, assign, reassign)")
    ok_sw, msg_sw = actions.execute(ps, CLIENT)
    t.ok(ok_sw and "Swapped drive letters" in msg_sw, "1-click swap succeeded: %s" % msg_sw)
    sw_lay = disks.Layout(read_smart=False)
    t.eq((sw_lay.find("sda2").letter, sw_lay.find("sdb1").letter), ("D", "G"), "letters swapped cleanly")
    run("letter", "sda2", letter="G", swap=True)
    with open(os.path.join(F, "explorer-mode"), "w") as f:
        f.write("restart")
    p = plan("letter", "sda2", letter="K")
    ok, msg = actions.execute(p, CLIENT)
    t.ok(not ok and msg.startswith("The running Explorer is older"), "an old running Explorer: restart it")
    for mode in ("fail", "old"):
        with open(os.path.join(F, "explorer-mode"), "w") as f:
            f.write(mode)
        t.eq(letters.read(), None, "--letters %s: no letters (greyed)" % mode)
        t.eq(refused("letter", "sda2", letter="K"), letters.UNAVAILABLE, "... and a letter change is refused (%s)" % mode)
    os.remove(os.path.join(F, "explorer-mode"))
    saved = os.environ.pop("NFUA_DISKMGMT_EXPLORER")
    t.eq(letters.read(), None, "no stand-in in the harness: the real Explorer is never called")
    t.eq(letters.gate(), "Inside a test harness only the stand-in Explorer may be changed.", "nor changed")
    os.environ["NFUA_DISKMGMT_EXPLORER"] = saved
    t.eq(letters.gate(), None, "the stand-in may be changed")

    sec("changes on the stand-in: format, label, unmount / mount, paths")
    p, (ok, msg) = run("format", "G:", label="Torrent2", fs="exfat")
    t.ok(ok and msg == "Torrent (G:) formatted as exFAT, label Torrent2.", "format Torrent as exFAT: %s" % msg)
    n = node(F, "sda2")
    t.eq((n["fstype"], n["label"], bool(n["mountpoints"])), ("exfat", "Torrent2", True), "formatted and mounted again")
    calls = fixture.calls(F)
    t.eq([c["method"] for c in calls], ["Unmount", "Format", "Mount"], "udisks calls in order")
    t.ok(all(c["args"][-1].get("auth.no_user_interaction") is False for c in calls if c["args"] and isinstance(c["args"][-1], dict)),
         "every call lets polkit ask (auth.no_user_interaction false)")
    t.eq(calls[1]["args"][1].get("update-partition-type"), True, "partition type follows the file system")
    p, (ok, msg) = run("label", "sda2", label="TOR")
    t.ok(ok, "relabel exFAT (unmount, SetLabel, mount): %s" % msg)
    t.eq([c["method"] for c in fixture.calls(F)[-3:]], ["Unmount", "SetLabel", "Mount"], "exFAT label is set unmounted")
    p, (ok, msg) = run("label", "sdd2", label="clone-new")
    t.ok(ok and fixture.calls(F)[-1]["method"] == "SetLabel", "ext4 label is set while mounted (B, executed here without the window)")
    run("label", "sdd2", label="linux_clone")
    p, (ok, msg) = run("paths", "sdb1", op="add", path="/mnt/empty")
    t.ok(ok and "UUID=A000000000000002 /mnt/empty auto nofail,x-gvfs-show 0 0" in open(os.path.join(F, "fstab")).read(),
         "fstab entry through AddConfigurationItem")
    t.eq(actions.fstab_paths(disks.Layout(read_smart=False).find("sdb1")), ["/mnt/empty"], "the path is read back from fstab")
    p, (ok, msg) = run("paths", "sdb1", op="remove", path="/mnt/empty")
    t.ok(ok and "/mnt/empty" not in open(os.path.join(F, "fstab")).read(), "removed again")
    t.ok("has no path" in refused("paths", "sdb1", op="remove", path="/mnt/empty"), "removing a path it lacks: refused")

    sec("polkit refusals and udisks errors")
    fixture.polkit(F, deny=["Delete"])
    before = json.load(open(os.path.join(F, "lsblk.json")))
    p, (ok, msg) = run("delete", "sdb1")
    t.eq((ok, msg), (False, "Not allowed: the administrator password was not given. (1 of 2 steps were done)"),
         "denied password: told, and how far it got")
    t.eq(node(F, "sdb1") is not None, True, "Data still there")
    fixture.polkit(F, dismiss=["Unmount"])
    run("mount", "sdb1")
    p, (ok, msg) = run("unmount", "sdb1")
    t.eq((ok, msg), (False, "Cancelled: the administrator password prompt was closed."), "closed prompt")
    fixture.polkit(F, busy=["Unmount"])
    p, (ok, msg) = run("format", "sdb1")
    t.eq((ok, msg), (False, "The volume is in use: close the programs that use files on it and try again."), "busy")
    fixture.polkit(F)
    log = open(os.path.join(F, "changes.log")).read().splitlines()
    t.ok(any("\tfailed\ttier C\tdelete\tData (D:) on Disk 2" in ln and "Not allowed" in ln for ln in log), "failure logged")
    t.ok(all(len(ln.split("\t")) == 8 for ln in log), "log lines: time, result, tier, action, subject, before, after, detail")

    sec("fresh reading decides")
    p = plan("delete", "sdb1")
    fixture.edit(F, lambda bd: [c.update(label="Changed") for d in bd for c in d.get("children", []) if c.get("kname") == "sdb1"])
    n_calls = len(fixture.calls(F))
    ok, msg = actions.execute(p, CLIENT)
    t.eq((ok, msg.startswith("The disk changed since this was planned")), (False, True), "changed since planned: refused")
    t.eq(len(fixture.calls(F)), n_calls, "nothing sent")
    p = plan("format", "sdb1")
    fixture.edit(F, lambda bd: [c.update(mountpoints=["/home"]) for d in bd for c in d.get("children", []) if c.get("kname") == "sdb1"])
    ok, msg = actions.execute(p, CLIENT)
    t.ok(not ok and "cannot format this volume" in msg, "became a system mount meanwhile: refused (%s)" % msg)
    t.eq(len(fixture.calls(F)), n_calls, "still nothing sent")
    t.ok("\trefused\t" in open(os.path.join(F, "changes.log")).read().splitlines()[-1], "refusal logged")

    sec("the change gate")
    real = udisks.Client(address="")
    t.eq(real.standin, False, "a client without the stand-in address = the real udisks")
    ok, msg = actions.execute(plan("delete", "sdd1"), real)
    t.eq((ok, msg), (False, "Inside a test harness only the stand-in udisks may be changed."), "harness: the real udisks is never sent a change")
    try:
        real.objects()
        t.ok(False, "harness: the real system bus is not even read")
    except udisks.UdisksError as e:
        t.ok("never contacted" in str(e), "harness: the real system bus is not even read")
    t.raises(udisks.UdisksError, lambda: udisks.Client(address="unix:path=/run/dbus/system_bus_socket").conn(),
             "a 'stand-in' address that is the system bus is refused")
    sys_env = dict(os.environ)
    try:
        for k in ("NFUA_DISKMGMT_UDISKS_BUS", "NFUA_DISKMGMT_FAKE", "NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY",
                  "NFUA_COMMON_RESTART_TEST"):
            os.environ.pop(k, None)
        for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TEST"):
            os.environ[var] = "1"
            t.eq(udisks.gate(), udisks.AGENT_GATE, "%s variable: no real change" % var)
            del os.environ[var]
        from nfua_common import automation
        for k in [k for k in os.environ if automation.is_marker(k)]:
            del os.environ[k]
        t.eq(udisks.gate(), udisks.AGENT_GATE if udisks.agent_ancestry() else None,
             "no marker here but a parent has one: still no real change")
        t.ok(udisks.agent_ancestry(), "this test runs under an automation session: a parent has a marker")
        t.eq(udisks.agent_ancestry(pid=1, proc_env={}), False, "no variable and no parent with one: allowed")
        os.environ["NFUA_DISKMGMT_READONLY"] = "1"
        t.ok(udisks.gate().startswith("Read-only mode"), "$NFUA_DISKMGMT_READONLY")
    finally:
        os.environ.clear()
        os.environ.update(sys_env)
    child = subprocess.run(["env", "-i", "PATH=/usr/bin:/bin", sys.executable, "-c",
                            "import sys; sys.path.insert(0, %r); import udisks; print(udisks.agent_ancestry())" % HERE],
                           capture_output=True, text=True, timeout=30)
    t.eq(child.stdout.strip(), "True", "a child started with an EMPTY environment still sees the Claude parent")
finally:
    BUS.stop()

# ---------------------------------------------------------------- made-up disks: the rest
F2 = fixture.setup(os.path.join(W, "extra"), "extra")
BUS = fixture.Bus(F2)
CLIENT = udisks.Client()
try:
    sec("new disk: initialize, new simple volume, delete, convert")
    t.ok("initialize it first" in refused("new", "sdh"), "New Simple Volume on a blank disk: initialize first")
    p, (ok, msg) = run("initialize", "sdh", style="gpt")
    t.ok(ok and node(F2, "sdh")["pttype"] == "gpt", "initialized GPT: %s" % msg)
    t.eq(refused("initialize", "sdh"), "The disk is already initialized (GPT).", "twice: refused")
    p, (ok, msg) = run("new", "sdh", size="100G", fs="ext4", label="data")
    kid = node(F2, "sdh")["children"][0]
    t.ok(ok and kid["fstype"] == "ext4" and kid["label"] == "data" and kid["size"] == 100 * GiB, "new 100 GB ext4: %s" % msg)
    t.eq(kid["parttype"], actions.GPT_LINUX, "Linux partition type for ext4")
    t.eq(kid["start"], 2048, "first partition at 1 MiB")
    t.ok("FAT32 is offered for volumes up to 32 GB" in refused("new", "sdh:free@209717248", size="50G", fs="vfat"),
         "New Simple Volume: no FAT32 over 32 GB")
    p, (ok, msg) = run("new", "sdh:free@209717248", size="20G", fs="vfat", label="small")
    t.ok(ok and node(F2, "sdh2")["label"] == "SMALL", "FAT32 20 GB, label upper case: %s" % msg)
    t.ok("no unallocated space directly after" in refused("extend", "sdh1"), "sdh1 has sdh2 right after it: no Extend")
    p, (ok, msg) = run("convert", "sdh")
    t.ok(ok and node(F2, "sdh")["pttype"] == "dos" and not node(F2, "sdh")["children"], "convert to MBR wipes the table: %s" % msg)
    t.eq(p.tier, "B", "converting a disk with volumes was B")
    p, (ok, msg) = run("convert", "sdh")
    t.eq((p.tier, ok, node(F2, "sdh")["pttype"]), ("C", True, "gpt"), "an empty disk converts with tier C")

    pl = plan("letter", "sdg2", letter="K")
    t.ok("UUID uuid-fstab" in pl.warnings[0] or "label fstabdata" in pl.warnings[0], "key named")
    pu = plan("letter", "sdg1", letter="K")
    t.ok("its UUID uuid-luks (it has no label)" in pu.warnings[0], "no label: the letter follows the UUID")

    sec("extend, shrink, active, offline")
    p = plan("extend", "sde1")
    gap = actions.next_gap(disks.Layout(read_smart=False).find("sde1"))
    t.eq(p.params["amount"], gap.size - gap.size % (1024 * 1024), "extend the stick into all the free space after it")
    p, (ok, msg) = run("extend", "sde1", amount="4G")
    t.ok(ok and node(F2, "sde1")["size"] == 44 * GiB, "extend by 4 GB: %s" % msg)
    t.eq([c["method"] for c in fixture.calls(F2)[-2:]], ["Partition.Resize", "Filesystem.Resize"], "partition first, then the file system")
    run("mount", "sde1")
    room = actions.shrink_room(None, disks.Layout(read_smart=False).find("sde1"))
    t.ok(room["how"].startswith("estimate"), "no image: the minimum is an estimate (%s)" % room["how"])
    p, (ok, msg) = run("shrink", "sde1", amount="10G")
    t.ok(ok and node(F2, "sde1")["size"] == 34 * GiB, "shrink by 10 GB: %s" % msg)
    t.eq([c["method"] for c in fixture.calls(F2)[-4:]], ["Unmount", "Filesystem.Resize", "Partition.Resize", "Mount"],
         "NTFS shrinks unmounted: file system first, then the partition, mounted again")
    t.ok("You can shrink" in refused("shrink", "sde1", amount="40G"), "more than the room: refused")
    t.ok("cannot be shrunk here" in refused("shrink", "sdi1"), "exFAT cannot be shrunk")
    fixture.edit(F2, lambda bd: [c.update(partflags=None) for d in bd if d["kname"] == "sdf" for c in d["children"]])
    t.ok("disk of the running system" in refused("active", "sdf1"), "MBR disk with active swap: table refused")
    p, (ok, msg) = run("format", "sdf1", fs="ntfs", label="OLD")
    t.ok(ok, "but formatting another volume on it is allowed (its own tier C): %s" % msg)
    p, (ok, msg) = run("offline", "sde")
    t.ok(ok and node(F2, "sde") is None, "USB stick powered off: %s" % msg)
    t.eq([c["method"] for c in fixture.calls(F2)[-2:]], ["Unmount", "PowerOff"], "unmounted, then powered off")
    t.ok(all("nvme0n1" not in c["device"] for c in fixture.calls(F2) + fixture.calls(F)), "the system disk never got a call")
finally:
    BUS.stop()

# ---------------------------------------------------------------- real tools, image files only
sec("file-system minimums from the real tools, on image files")
IMG = os.path.join(W, "images")
os.makedirs(IMG)
os.environ["NFUA_DISKMGMT_IMAGES"] = IMG


def tool(name):
    return shutil.which(name, path=actions.SBIN)


def make(cmd, image):
    assert os.path.realpath(image).startswith(os.path.realpath(IMG) + "/"), image
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)


ext = os.path.join(IMG, "sdx1.img")
with open(ext, "wb") as f:
    f.truncate(256 * 1024 * 1024)
r = make([tool("mkfs.ext4"), "-q", "-F", "-L", "imgtest", ext], ext)
t.eq(r.returncode, 0, "mkfs.ext4 on a 256 MB image file (no root): %s" % r.stderr.strip()[:80])
mn = actions.fs_minimum("ext4", ext)
t.ok(mn and 1024 * 1024 < mn < 256 * 1024 * 1024, "resize2fs -P minimum read: %s bytes" % mn)
ntfs = os.path.join(IMG, "sdx2.img")
with open(ntfs, "wb") as f:
    f.truncate(256 * 1024 * 1024)
r = make([tool("mkfs.ntfs"), "-F", "-Q", "-L", "imgtest", ntfs], ntfs)
t.eq(r.returncode, 0, "mkfs.ntfs on a 256 MB image file: %s" % r.stderr.strip()[-80:])
mn2 = actions.fs_minimum("ntfs", ntfs)
t.ok(mn2 and 1024 * 1024 < mn2 < 256 * 1024 * 1024, "ntfsresize --info --no-action minimum: %s bytes" % mn2)


class V:                       # just enough of a Volume for shrink_room
    kname, fstype, path, size, used = "sdx1", "ext4", "/dev/sdx1", 256 * 1024 * 1024, None


room = actions.shrink_room(None, V)
t.ok(room["how"] == "from resize2fs -P" and room["max"] == V.size - room["min_size"], "Shrink room from the tool: %s" % room)
t.eq(actions.fs_minimum("ext4", "/dev/sda2"), None, "a device path is never handed to a tool in tests")
t.eq(actions.fs_minimum("ext4", os.path.join(W, "outside.img")), None, "an image outside the image folder neither")
disk = os.path.join(IMG, "disk.img")
with open(disk, "wb") as f:
    f.truncate(64 * 1024 * 1024)
assert os.path.realpath(disk).startswith(os.path.realpath(IMG) + "/")
subprocess.run([tool("sfdisk"), "--quiet", disk], input="label: gpt\n,32M,L\n", capture_output=True, text=True, timeout=60)
js = json.loads(subprocess.run([tool("sfdisk"), "-J", disk], capture_output=True, text=True, timeout=60).stdout)
pt = js["partitiontable"]["partitions"][0]
t.eq((pt["start"], pt["size"]), (2048, 65536), "sfdisk on an image: first partition at sector 2048, as the stand-in aligns")

sec("no disk tool reached")
for folder in (F, F2):
    t.eq(fixture.log(folder, "traps.log"), [], "no trap hit (%s)" % os.path.basename(folder))
if not os.environ.get("W") and os.path.basename(W).startswith("nfua-diskmgmt-actions-"):
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
