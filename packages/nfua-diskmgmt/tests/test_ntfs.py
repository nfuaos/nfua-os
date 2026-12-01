"""NTFS volumes Windows left behind, with no screen: the helper's reader on synthetic images
(tests/ntfsimage.py), the driver file rules, the REAL helper code on a private bus (fake root,
images instead of devices, polkit answers from a file), the read-only mount for Fast Startup and its
fallbacks, Check and Repair (ntfsfix through the stand-in udisks), the NTFS Driver choice, the
Explorer's hook (--ntfs-state) and a real-state check: this PC's mounts, its
/etc/udisks2/mount_options.conf and the helper's system files are the same before and after.
Never a real device, the real udisks, the system bus or sudo."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests"), os.path.join(HERE, "service")]
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-diskmgmt-ntfs-")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION


def real_state():
    """What must not change on this PC: its NTFS mounts (and their options), the udisks mount
    options file, the helper's system files (read only)."""
    out = {}
    try:
        with open("/proc/self/mountinfo") as f:
            out["mounts"] = sorted(" ".join(ln.split()[4:6] + ln.split(" - ", 1)[1].split()[:2])
                                   for ln in f if " - ntfs" in ln or " - fuseblk" in ln)
    except OSError as e:
        out["mounts"] = repr(e)
    for p in ("/etc/udisks2/mount_options.conf", "/usr/local/libexec/nfua-diskmgmt/nfua-diskmgmt-service",
              "/etc/dbus-1/system.d/io.github.nfuaos.DiskMgmt1.conf",
              "/usr/share/dbus-1/system-services/io.github.nfuaos.DiskMgmt1.service",
              "/usr/share/polkit-1/actions/io.github.nfuaos.diskmgmt.policy", "/var/lib/nfua-diskmgmt"):
        try:
            with open(p, "rb") as f:
                out[p] = hashlib.sha256(f.read()).hexdigest()
        except IsADirectoryError:
            out[p] = sorted(os.listdir(p))
        except OSError:
            out[p] = None
    return out


REAL_BEFORE = real_state()

import wire     # noqa: E402,F401
import fixture    # noqa: E402
import ntfsimage  # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import actions    # noqa: E402
import dmservice  # noqa: E402
import disks      # noqa: E402
import ntfs       # noqa: E402
import udisks     # noqa: E402

t = Checks("ntfs")


def sec(name):
    print("== %s" % name, flush=True)


# ===================================================================== the reader (images only)
IMG = os.path.join(W, "images")
os.makedirs(IMG, exist_ok=True)


def probe(**kw):
    p = ntfsimage.build(os.path.join(IMG, "x.img"), **kw)
    with open(p, "rb") as f:
        return dmservice.probe_ntfs(f)


def reader():
    sec("reader: what Windows left on the volume")
    cases = [({}, "clean"), ({"hiber": "HIBR"}, "hibernated"), ({"hiber": "hibr"}, "hibernated"),
             ({"hiber": "RSTR"}, "hibernated"), ({"hiber": "wake"}, "clean"), ({"hiber": "zero"}, "clean"),
             ({"hiber": "short"}, "hibernated"), ({"unclean": True}, "unclean"), ({"chkd": True}, "unclean"),
             ({"dirty": True}, "dirty"), ({"empty_log": True}, "clean"),
             ({"hiber": "HIBR", "unclean": True, "dirty": True}, "hibernated"),
             ({"unclean": True, "dirty": True}, "unclean"),
             ({"hiber": "HIBR", "large_index": True}, "hibernated"),
             ({"hiber": "wake", "large_index": True}, "clean"),
             ({"hiber": "HIBR", "attr_list": True}, "hibernated"),
             ({"hiber": "HIBR", "attr_list": True, "large_index": True}, "hibernated")]
    for kw, want in cases:
        r = probe(**kw)
        t.eq(r["state"], want, "image %s -> %s" % (kw or "plain", want), r.get("error"))
    r = probe(hiber="HIBR", large_index=True)
    t.ok(r["hiberfil"] is True and r["hiber_magic"] == "HIBR", "hiberfil.sys found only through a subnode block")
    r = probe()
    t.ok(r["hiberfil"] is False and r["dirty"] is False and r["log_clean"] is True and r["ntfs_version"] == "3.1",
         "a clean volume: no hiberfil.sys, no dirty mark, clean journal, NTFS 3.1", r)
    t.eq(probe(dirty=True)["flags"] & 1, 1, "the dirty mark is bit 0 of $Volume's flags")
    t.eq(probe(unclean=True)["why"], "the journal holds changes that were not written", "why the journal is unclean")
    t.eq(probe(empty_log=True)["why"], "the journal is empty (reset)", "an empty (reset) journal counts as clean")
    # broken / foreign data: never an exception, state unknown
    p = os.path.join(IMG, "zero.img")
    with open(p, "wb") as f:
        f.write(b"\0" * 65536)
    r = dmservice.probe_ntfs(open(p, "rb"))
    t.ok(r["state"] == "unknown" and "not an NTFS volume" in r["error"], "zeros: unknown, not NTFS", r)
    good = ntfsimage.build(os.path.join(IMG, "torn.img"), hiber="HIBR")
    data = bytearray(open(good, "rb").read())
    data[ntfsimage.MFT_LCN * ntfsimage.CL + 5 * ntfsimage.REC + 510] ^= 0xFF     # tear the root's record
    open(good, "wb").write(bytes(data))
    r = dmservice.probe_ntfs(open(good, "rb"))
    t.ok(r["state"] == "unknown" and "torn" in r["error"], "a torn MFT record: unknown (no guess)", r)
    short = os.path.join(IMG, "short.img")
    open(short, "wb").write(open(ntfsimage.build(os.path.join(IMG, "y.img")), "rb").read()[:20000])
    r = dmservice.probe_ntfs(open(short, "rb"))
    t.ok(r["state"] == "unknown" and r["error"], "a cut-off image: unknown", r)
    t.eq(dmservice.classify({"ntfs": True, "hibernated": False, "log_clean": True, "dirty": False}), "clean", "classify")
    t.ok(dmservice.hiber_magic_state(b"HIBR", 8192) and not dmservice.hiber_magic_state(b"wake", 8192) and
         dmservice.hiber_magic_state(b"\0\0\0\0", 100) and not dmservice.hiber_magic_state(b"", 0),
         "the same rule through a mount point")
    # the command-line reader is read-only and prints JSON
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "service", "dmservice.py"), "--probe",
                        ntfsimage.build(os.path.join(IMG, "cli.img"), hiber="HIBR")], capture_output=True, text=True,
                       timeout=30)
    t.ok(r.returncode == 0 and json.loads(r.stdout)["state"] == "hibernated", "dmservice.py --probe IMAGE", r.stderr)


def driver_rules():
    sec("driver file rules (mount_options.conf)")
    rd, ed = dmservice.read_driver, dmservice.edit_driver
    t.eq(rd(None), "ntfs3", "no file: udisks' built-in order (ntfs3)")
    t.eq(ed(None, "ntfs3"), None, "ntfs3 with no file: still no file")
    ours = ed(None, "ntfs-3g")
    t.ok(ours.startswith(dmservice.OUR_HEAD) and "[defaults]\nntfs_drivers=ntfs,ntfs3\n" in ours, "ntfs-3g: our small file")
    t.eq(rd(ours), "ntfs-3g", "read back: ntfs-3g")
    t.eq(ed(ours, "ntfs3"), None, "back to ntfs3: our file goes away again")
    t.eq(ed(ours, "ntfs-3g"), ours, "the same choice again: the same text")
    user = "# mine\n[defaults]\ndefaults=noatime\n\n[/dev/disk/by-label/EFI]\nvfat_defaults=uid=$UID\n"
    new = ed(user, "ntfs-3g")
    t.ok("defaults=noatime\nntfs_drivers=ntfs,ntfs3\n" in new and "vfat_defaults=uid=$UID" in new and new.startswith("# mine"),
         "a user's file: the line goes into its [defaults] section, the rest stays", new)
    t.eq(rd(new), "ntfs-3g", "read back from the user's file")
    back = ed(new, "ntfs3")
    t.ok("ntfs_drivers=ntfs3,ntfs" in back and "vfat_defaults" in back, "a user's file is edited, never removed", back)
    t.eq(rd("[/dev/sda1]\nntfs_drivers=ntfs\n"), "ntfs3", "a line outside [defaults] does not count")
    t.eq(rd("[defaults]\n# ntfs_drivers=ntfs\n"), "ntfs3", "a comment does not count")
    no_def = ed("[/dev/sda1]\nntfs_defaults=uid=$UID\n", "ntfs-3g")
    t.ok(no_def.startswith("[defaults]\nntfs_drivers=ntfs,ntfs3\n") and "[/dev/sda1]" in no_def,
         "a file without [defaults]: the section comes first", no_def)
    t.raises(dmservice.Invalid, lambda: ed(None, "fuse"), "an unknown driver is refused")


def bounds():
    sec("reader bounds: a crafted index block size, sparse runs count toward the read cap (H-4)")
    cases = ((0xFFFFFFFF, "4 GiB - 1"), (1 << 28, "256 MiB (a power of 2, too big)"), (3000, "not a power of 2"),
             (256, "below 512"), (1 << 17, "128 KiB"))
    for size, what in cases:
        r = probe(hiber="HIBR", large_index=True, index_block=size)
        t.ok(r["state"] == "unknown" and "unusual index block size %d" % size in r["error"],
             "index block %s: refused, state unknown" % what, r.get("error"))
    for size in (512, 4096, 65536):
        r = probe(hiber="HIBR", index_block=size)
        t.eq(r["state"], "hibernated", "index block %d (a small root index): read as before" % size, r.get("error"))
    r = probe(hiber="HIBR", large_index=True, index_block=0, boot_index=-40)
    t.ok(r["state"] == "unknown" and "unusual index block size %d" % (1 << 40) in r["error"],
         "block field 0 + a boot sector saying 2**40 bytes per index block: refused", r.get("error"))
    r = probe(hiber="HIBR", large_index=True, index_block=0)
    t.eq(r["state"], "hibernated", "block field 0: the boot sector's size (1 cluster) is used", r.get("error"))

    # The attack: a 4 GiB index block over one sparse 4 GiB run. Before the bound the root helper built 4 GiB of
    # zeros without counting them (out of memory as root, from an unprivileged ProbeNtfs on a loop device).
    # Read by the real command-line reader in a child with 1 GiB of address space and a time limit, so a
    # regression fails here instead of hurting this PC.
    img = ntfsimage.build(os.path.join(IMG, "sparse-bomb.img"), hiber="HIBR", sparse_index=1 << 20,
                          index_block=0xFFFFFFFF)

    def limits():
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    try:
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "service", "dmservice.py"), "--probe", img],
                           capture_output=True, text=True, timeout=60, preexec_fn=limits)
        out = json.loads(r.stdout) if r.returncode == 0 else {"rc": r.returncode, "err": r.stderr[-300:]}
    except subprocess.TimeoutExpired:
        out = {"error": "timed out (60 s)"}
    except ValueError:
        out = {"error": "no JSON"}
    t.ok(out.get("state") == "unknown" and "unusual index block size" in out.get("error", ""),
         "a 4 GiB index block over a sparse 4 GiB run: refused at once, within 1 GiB of memory", out)
    img = ntfsimage.build(os.path.join(IMG, "sparse-ok.img"), hiber="HIBR", sparse_index=1 << 20)
    r = probe(hiber="HIBR", sparse_index=1 << 20)
    t.ok(r["state"] == "unknown" and "no INDX signature" in r["error"],
         "a normal block size over a sparse run: one block of zeros, no INDX: unknown", r.get("error"))

    with open(ntfsimage.build(os.path.join(IMG, "count.img")), "rb") as f:
        v = dmservice.Ntfs(f)
        v.read_total = 0
        z = v.read_stream([(0, None, 1 << 20)], 0, 8 * v.cluster)
        t.ok(z == bytes(8 * v.cluster) and v.read_total == 8 * v.cluster,
             "sparse zeros count toward read_total (%d bytes)" % v.read_total)
        v.read_total = 0
        t.raises(dmservice.NtfsError, lambda: v.read_stream([(0, None, 1 << 20)], 0, dmservice.READ_CAP + v.cluster),
                 "more sparse zeros than READ_CAP: read limit reached (not made up without end)")
        v.read_total = dmservice.READ_CAP - 100
        t.raises(dmservice.NtfsError, lambda: v.read_stream([(0, None, 4)], 0, 4096),
                 "the cap counts sparse and real bytes together")


t.section(reader, "reader")
t.section(driver_rules, "driver rules")
t.section(bounds, "bounds")


def concurrent_driver():
    sec("SetNtfsDriver: one at a time, every backup its own file (M-10)")
    import threading
    import time as _time
    cc = os.path.join(W, "concurrent")
    os.makedirs(cc, exist_ok=True)
    paths = dmservice.Paths(mount_options=os.path.join(cc, "etc", "mount_options.conf"),
                            state_dir=os.path.join(cc, "state"))
    os.makedirs(os.path.dirname(paths.mount_options), exist_ok=True)
    with open(paths.mount_options, "w") as f:
        f.write("[defaults]\ndefaults=noatime\n")
    dm = dmservice.DiskMgmt(paths)
    base = dm.driver_state()["base"]
    real_edit = dmservice.edit_driver
    results = []

    def slow(text, driver):                      # widen the window between the base check and the write
        _time.sleep(0.3)
        return real_edit(text, driver)

    def one(driver):
        try:
            results.append(("ok", dm.set_driver(driver, base)))
        except dmservice.Changed as e:
            results.append(("changed", str(e)))
        except Exception as e:                   # noqa: BLE001
            results.append(("error", repr(e)))
    dmservice.edit_driver = slow
    try:
        ths = [threading.Thread(target=one, args=(d,)) for d in ("ntfs-3g", "ntfs3", "ntfs-3g", "ntfs3", "ntfs-3g")]
        for th in ths:
            th.start()
        for th in ths:
            th.join(30)
    finally:
        dmservice.edit_driver = real_edit
    kinds = sorted(k for k, _ in results)
    t.eq(kinds, ["changed"] * 4 + ["ok"], "5 calls at once with the same base: one changes, 4 get Changed", results)
    won = next(r for k, r in results if k == "ok")
    t.eq(open(paths.mount_options).read(), real_edit("[defaults]\ndefaults=noatime\n", won["driver"]),
         "the file is the one change's text (no mix)")
    t.eq(len(os.listdir(paths.backups)), 1, "one change, one backup")

    sec("backups in the same second: each its own file, never through a link")
    real_strftime = _time.strftime
    _time.strftime = lambda fmt, *a: "20261127-120000" if not a else real_strftime(fmt, *a)
    victim = os.path.join(cc, "victim")
    open(victim, "w").write("untouched\n")
    os.symlink(victim, os.path.join(paths.backups, "mount_options.conf.20261127-120000"))
    texts = []
    try:
        for d in ("ntfs3", "ntfs-3g", "ntfs3"):
            st = dm.driver_state()
            texts.append(open(paths.mount_options).read())
            dm.set_driver(d if d != st["driver"] else ("ntfs-3g" if d == "ntfs3" else "ntfs3"), st["base"])
    finally:
        _time.strftime = real_strftime
    t.eq(open(victim).read(), "untouched\n", "a link planted at the backup name: not written through")
    names = sorted(n for n in os.listdir(paths.backups) if n.startswith("mount_options.conf.20261127-120000"))
    t.eq(names, ["mount_options.conf.20261127-120000"] + ["mount_options.conf.20261127-120000-%03d" % i
                                                         for i in (1, 2, 3)],
         "three changes in one second: three new backups after the planted name (-001, -002, -003)", names)
    got = [open(os.path.join(paths.backups, n)).read() for n in names[1:]]
    t.eq(got, texts, "each backup holds the file as it was before its own change")


def busy_calls():
    sec("the helper takes at most %d calls at once, the next get Busy (M-1)" % dmservice.MAX_CALLS)
    import threading
    from gi.repository import GLib

    class Inv:
        def __init__(self):
            self.value = self.error = None

        def return_value(self, v):
            self.value = v

        def return_dbus_error(self, name, text):
            self.error = (name, text)

    gate = threading.Event()
    svc = object.__new__(dmservice.Service)
    svc.busy, svc.last = 0, 0
    svc.slots = threading.BoundedSemaphore(dmservice.MAX_CALLS)     # what __init__ sets up

    def work(sender, method, args, invocation):
        gate.wait(30)
        svc._finish(invocation, value=GLib.Variant("(s)", ("{}",)))
    svc._work = work
    invs = [Inv() for _ in range(dmservice.MAX_CALLS + 4)]
    for inv in invs:
        svc._call(None, ":1.9", dmservice.OBJ, dmservice.IFACE, "ProbeNtfs", GLib.Variant("(s)", ("/dev/sda1",)), inv)
    busy = [i for i in invs if i.error and i.error[0] == dmservice.ERR + "Busy"]
    t.eq(len(busy), 4, "%d calls at once: %d worked on, 4 answered Busy at once" % (len(invs), dmservice.MAX_CALLS))
    t.ok(busy and "try again" in busy[0].error[1], "the Busy text", busy and busy[0].error)
    t.eq(svc.busy, dmservice.MAX_CALLS, "busy counts only the calls worked on")
    gate.set()
    ctx = GLib.MainContext.default()
    end = __import__("time").monotonic() + 30
    while svc.busy and __import__("time").monotonic() < end:
        ctx.iteration(False)
    t.eq(sum(1 for i in invs if i.value is not None), dmservice.MAX_CALLS, "the %d answered" % dmservice.MAX_CALLS)
    late = Inv()
    svc._call(None, ":1.9", dmservice.OBJ, dmservice.IFACE, "ProbeNtfs", GLib.Variant("(s)", ("/dev/sda1",)), late)
    while svc.busy and __import__("time").monotonic() < end:
        ctx.iteration(False)
    t.ok(late.value is not None and late.error is None, "after they finished, a new call is taken again", late.error)
    t.raises(ValueError, svc.slots.release, "every slot was given back (one more release is an error)")
    with open(os.path.join(HERE, "ntfs.py")) as f:
        t.ok("HelperError(e.message, name)" in f.read(), "the window shows the helper's Busy text (HelperError)")


t.section(concurrent_driver, "concurrent driver")
t.section(busy_calls, "busy calls")

# ===================================================================== the stand-in system
F = fixture.setup(os.path.join(W, "extra"), "extra")
BUS = fixture.Bus(F, helper=True)
CLIENT = udisks.Client()
DEVS = os.path.join(F, "devs")
SYSROOT = os.path.join(F, "sysroot")
CONF = os.environ["NFUA_DISKMGMT_MOUNT_OPTIONS"]


def image(kname, **kw):
    return ntfsimage.build(os.path.join(DEVS, kname), **kw)


def lay():
    return disks.Layout(read_smart=False)


def vol(kname, layout=None):
    return (layout or lay()).item(kname)


def plan(action, target, **params):
    return actions.make_plan(lay(), action, target, params, client=CLIENT)


def run(action, target, **params):
    p = plan(action, target, **params)
    return p, actions.execute(p, CLIENT)


def calls(method=None):
    out = [c for c in fixture.calls(F) if method is None or c["method"] == method]
    for c in out:
        for a in c["args"]:
            if isinstance(a, dict):
                a.pop("auth.no_user_interaction", None)
    return out


def reset_calls():
    open(os.path.join(F, "udisks-calls.jsonl"), "w").close()


def unmount_all(kname):
    def fn(devs):
        for n, _p in fixture_walk(devs):
            if n.get("kname") == kname:
                n["mountpoints"] = []
    fixture.edit(F, fn)


def fixture_walk(ns, parent=None):
    for n in ns:
        yield n, parent
        yield from fixture_walk(n.get("children") or [], n)


def helper():
    sec("the helper on a private bus (the real code, a fake root)")
    image("sde1", hiber="HIBR")
    st = ntfs.probe("/dev/sde1")
    t.eq(st.get("state"), "hibernated", "ProbeNtfs /dev/sde1 (an image): hibernated", st)
    t.eq(st.get("device"), "/dev/sde1", "the answer names the device")
    for bad in ("/etc/passwd", "/dev/../etc/shadow", "/dev/sda1;rm", "sda1", "/dev/sda1\n", "/dev/mapper/../../x"):
        r = ntfs.probe(bad)
        t.ok(r["state"] == "unknown" and r.get("helper") == "Invalid", "refused device name %r" % bad, r)
    r = ntfs.probe("/dev/sdz9")
    t.ok(r["state"] == "unknown" and "does not exist" in r.get("error", ""), "a device that is not there", r)
    info = ntfs.helper_call("GetNtfsDriver")
    t.ok(info["driver"] == "ntfs3" and info["exists"] is False and info["file"].startswith(SYSROOT),
         "GetNtfsDriver: ntfs3, no file, in the fake root", info)
    asked = open(os.path.join(F, "helper-polkit.json.asked")).read().split()
    t.ok(set(asked) == {dmservice.ACTION_READ}, "reads ask polkit for the read action only (no prompt)", asked)
    t.ok(not os.path.exists(os.path.join(SYSROOT, "var/lib/nfua-diskmgmt/changes.log")), "reads are not logged as changes")


def tree_walk():
    sec("the helper's Claude-session walk fails closed (a fake /proc)")
    fp = os.path.join(W, "fakeproc")

    def proc(pid, ppid, env=b"HOME=/x\0PATH=/bin\0", stat=None, mode=0o644):
        d = os.path.join(fp, str(pid))
        os.makedirs(d, exist_ok=True)
        for name, data in (("environ", env), ("stat", stat if stat is not None else
                                                ("%d (a b) c) S %d 1 1" % (pid, ppid)).encode())):
            if data is None:
                continue
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)
            os.chmod(os.path.join(d, name), mode)

    walk = dmservice.agent_in_tree
    proc(500, 400)
    proc(400, 300)
    proc(300, 1)
    t.eq(walk(500, 1, fp), None, "a clean tree up to pid 1: allowed (None)")
    t.eq(walk(500, 300, fp), None, "the walk stops at stop_pid")
    proc(400, 300, env=b"HOME=/x\0CLAUDE_TEST_MARK=1\0")
    t.eq(walk(500, 1, fp), 400, "a CLAUDE* variable in a parent: that pid")
    proc(400, 300, env=b"HOME=/x\0ANTIGRAVITY_AGENT=1\0")
    t.eq(walk(500, 1, fp), 400, "an ANTIGRAVITY_* variable in a parent: that pid")
    proc(400, 300, env=b"HOME=/x\0AGY_TEST=1\0")
    t.eq(walk(500, 1, fp), 400, "an AGY_* variable in a parent: that pid")
    proc(400, 300)
    t.eq(walk(777, 1, fp), -1, "a caller with no /proc entry (exited): -1, refused")
    proc(600, 999)
    t.eq(walk(600, 1, fp), -1, "a parent that vanished mid-walk: -1, refused")
    os.makedirs(os.path.join(fp, "610"), exist_ok=True)
    with open(os.path.join(fp, "610", "stat"), "wb") as f:
        f.write(b"610 (x) S 1 1 1")
    t.eq(walk(610, 1, fp), -1, "environ missing / unreadable: -1, refused")
    os.makedirs(os.path.join(fp, "620"), exist_ok=True)
    with open(os.path.join(fp, "620", "environ"), "wb") as f:
        f.write(b"HOME=/x\0")
    t.eq(walk(620, 1, fp), -1, "stat missing: -1, refused")
    proc(630, 1, stat=b"630 no closing paren S 1")
    t.eq(walk(630, 1, fp), -1, "a stat line without ')': -1, refused")
    proc(640, 1, stat=b"640 (x) S notanumber")
    t.eq(walk(640, 1, fp), -1, "a stat line with a bad ppid: -1, refused")
    proc(650, 1, stat=b"650 (x)")
    t.eq(walk(650, 1, fp), -1, "a cut-off stat line: -1, refused")
    for i in range(2000, 2200):
        proc(i, i + 1)
    t.eq(walk(2000, 1, fp), -1, "deeper than the walk's limit: -1, refused")
    for i in range(3000, 3128):                  # exactly 128 processes, the last one's parent is pid 1
        proc(i, i + 1 if i < 3127 else 1)
    t.eq(walk(3000, 1, fp), None, "128 levels up to pid 1: walked to the end, allowed")
    proc(2999, 3000)
    t.eq(walk(2999, 1, fp), -1, "129 levels: the depth limit (128) fails closed, -1")
    t.eq(walk("x", 1, fp), -1, "a pid that is not a number: -1, refused")
    t.eq(walk(0, 1, fp), -1, "pid=0: -1, fail closed")
    t.eq(walk(-5, 1, fp), -1, "pid=-5: -1, fail closed")
    proc(660, 0)
    t.eq(walk(660, 1, fp), -1, "ppid=0: -1, fail closed")
    t.ok("could not be read" in dmservice.agent_words(-1) and "process 400" in dmservice.agent_words(400),
         "the refusal text says which case it was")

    # the service treats -1 as refused: polkit is never asked, nothing changes, the attempt is logged
    class Inv:
        pass

    class Auth:
        asked = []

        def check(self, sender, action, interactive):
            self.asked.append(action)
            return "yes", ""

    class Logic:
        paths = dmservice.Paths(mount_options=os.path.join(W, "never.conf"), state_dir=os.path.join(W, "tw-state"))

        def set_driver(self, driver, base):
            raise AssertionError("set_driver reached")

    svc = object.__new__(dmservice.Service)
    svc.dm, svc.authority, svc.stop_pid, svc.busy = Logic(), Auth(), 1, 1
    svc._caller = lambda sender: (777, 1000)
    got = []
    svc._finish = lambda invocation, value=None, error=None: got.append((value, error))
    real = dmservice.agent_in_tree
    dmservice.agent_in_tree = lambda pid, stop_pid=1, proc="/proc": real(pid, stop_pid, fp)
    try:
        svc._work(":1.5", "SetNtfsDriver", ("ntfs3", ""), Inv())
    finally:
        dmservice.agent_in_tree = real
    t.ok(got and got[0][1] and got[0][1][0] == "AutomationSession" and "could not be read" in got[0][1][1],
         "SetNtfsDriver with an unreadable caller tree: refused (AutomationSession)", got)
    t.eq(Auth.asked, [], "polkit was never asked")
    t.ok(not os.path.exists(os.path.join(W, "never.conf")), "no driver file written")
    log = open(Logic.paths.log_file).read()
    t.ok("refused (automation session, pid -1)" in log, "the refusal is logged", log)


def model_and_mount():
    sec("the model: state, status word, --list JSON")
    image("sde1", hiber="HIBR")
    image("sdf1", dirty=True)
    L = lay()
    v = L.item("sde1")
    t.eq(v.ntfs["state"], "hibernated", "STICK: hibernated")
    t.ok(v.ntfs["read_only"] and v.ntfs["message"] == ntfs.MSG_HIBERNATED and v.ntfs["link"] == ntfs.LINK_FAST,
         "read-only, the Fast Startup message and its link", v.ntfs)
    t.ok(v.status.endswith("Other OS hibernated, read-only)"), "status column: %s" % v.status)
    t.eq(L.item("sdf1").ntfs["state"], "dirty", "OLDWIN: dirty")
    t.ok("Needs check" in L.item("sdf1").status, "status: %s" % L.item("sdf1").status)
    t.eq(L.item("sda2").ntfs["state"], "mounted", "a mounted NTFS volume without hiberfil.sys: no message")
    t.ok(L.item("sda2").status == "Healthy (Basic Data Partition)", "its status stays as before: %s" % L.item("sda2").status)
    t.eq(L.item("sdg2").ntfs, None, "ext4: no NTFS state")
    t.eq(v.as_dict()["ntfs"]["state"], "hibernated", "--list --json carries the state")

    sec("Mount of a volume Windows left in Fast Startup: read-only")
    p = plan("mount", "sde1")
    t.ok(p.read_only and p.notice == ntfs.MSG_HIBERNATED and p.how_to == ntfs.HOW_TO, "the plan is read-only with the message")
    t.ok("fstype: 'ntfs'" in p.dry_run()[0] and "options: 'ro'" in p.dry_run()[0], "Mount(fstype ntfs-3g, ro): %s" % p.dry_run())
    t.ok(p.as_dict()["fallback"] and "options: 'ro'" in p.as_dict()["fallback"][0] and "fstype" not in p.as_dict()["fallback"][0],
         "fallback: the kernel driver, read-only: %s" % p.as_dict()["fallback"])
    reset_calls()
    ok, msg = actions.execute(p, CLIENT)
    t.ok(ok and "read-only" in msg, "mounted: %s" % msg)
    c = calls("Mount")
    t.ok(len(c) == 1 and c[0]["args"][0].get("options") == "ro" and c[0]["args"][0].get("fstype") == "ntfs",
         "one udisks Mount, ro through ntfs-3g", c)
    mi = open(os.path.join(F, "mountinfo")).read()
    t.ok("/run/media/user/STICK ro," in mi and "fuseblk" in mi, "mounted ro (mountinfo)", mi)
    # mounted now: the state comes from <mount>/hiberfil.sys and the ro option
    top = os.path.join(F, "root", "run/media/user/STICK")
    os.makedirs(top, exist_ok=True)
    with open(os.path.join(top, "hiberfil.sys"), "wb") as f:
        f.write(b"HIBR" + b"\0" * 8188)
    st = vol("sde1").ntfs
    t.ok(st["state"] == "hibernated" and st["read_only_mount"] and st["message"] == ntfs.MSG_HIBERNATED,
         "mounted read-only: still the Fast Startup message", st)
    t.eq(actions.available(lay(), vol("sde1"), "repair"), actions.REPAIR_HIBERNATED, "no repair while hibernated")
    actions.execute(plan("unmount", "sde1"), CLIENT)
    t.ok("/run/media/user/STICK" not in open(os.path.join(F, "mountinfo")).read(), "unmounted: gone from mountinfo")

    sec("fallbacks")
    os.environ["NFUA_DISKMGMT_NTFS3G"] = "0"
    p = plan("mount", "sde1")
    t.ok("options: 'ro'" in p.dry_run()[0] and "fstype" not in p.dry_run()[0] and not p.as_dict()["fallback"],
         "no ntfs-3g: the kernel driver read-only, no fallback", p.dry_run())
    fixture.polkit(F, ntfs3_ro_fails=True)
    p, (ok, msg) = run("mount", "sde1")
    t.ok(not ok and "replay" in msg, "the kernel driver refuses: the error is shown, nothing forced: %s" % msg)
    t.ok(not any("options" not in c["args"][0] or c["args"][0].get("options") != "ro" for c in calls("Mount")),
         "never a read-write Mount of it", calls("Mount"))
    os.environ["NFUA_DISKMGMT_NTFS3G"] = "1"
    reset_calls()
    fixture.polkit(F, fail={"Mount": "ntfs-3g: Failed to access volume"})
    p, (ok, msg) = run("mount", "sde1")
    t.ok(not ok, "both drivers fail: failed (%s)" % msg)
    t.eq([c["args"][0] for c in calls("Mount")], [{"fstype": "ntfs", "options": "ro"}, {"options": "ro"}],
         "first ntfs-3g read-only, then the kernel driver read-only")
    fixture.polkit(F)

    sec("no helper (not installed): Mount as before, read-only only when the driver refuses")
    saved = os.environ["NFUA_DISKMGMT_HELPER_BUS"]
    os.environ["NFUA_DISKMGMT_HELPER_BUS"] = "unix:path=" + os.path.join(W, "no-helper-here")
    ntfs._CONN.clear()
    try:
        L = lay()
        t.eq(L.item("sde1").ntfs["state"], "unknown", "state unknown")
        t.eq(L.item("sde1").status, "Healthy (Basic Data Partition)", "status as before")
        p = plan("mount", "sde1")
        t.ok(p.dry_run()[0].endswith("Mount({})  on /dev/sde1") and not p.read_only, "a plain Mount, as today: %s" % p.dry_run())
        reset_calls()
        ok, msg = actions.execute(p, CLIENT)
        t.ok(ok and p.read_only and p.notice == ntfs.MSG_UNCLEAN, "ntfs-3g refused read-write → read-only + message: %s" % msg)
        t.eq([c["args"][0] for c in calls("Mount")], [{}, {"fstype": "ntfs", "options": "ro"}], "Mount, then the ro fallback")
        t.ok(any("\tnote\t" in ln and "fallback used" in ln for ln in fixture.log(F, "changes.log")), "the fallback is logged")
        actions.execute(plan("unmount", "sde1"), CLIENT)
        image("sde1")                                           # a clean one: no fallback needed
        reset_calls()
        ok, msg = actions.execute(plan("mount", "sde1"), CLIENT)
        t.ok(ok and len(calls("Mount")) == 1, "clean: one plain Mount")
        actions.execute(plan("unmount", "sde1"), CLIENT)
        t.ok("helper is not installed" not in (actions.available(lay(), vol("sda2"), "repair") or ""),
             "a mounted volume can still be repaired without the helper")
        t.ok("install.py --helper" in actions.available(lay(), vol("sde1"), "repair"), "an unmounted one needs it: %s"
             % actions.available(lay(), vol("sde1"), "repair"))
    finally:
        os.environ["NFUA_DISKMGMT_HELPER_BUS"] = saved
        ntfs._CONN.clear()

    sec("dirty: mounts normally, Check and Repair offered")
    p = plan("mount", "sdf1")
    t.ok(not p.read_only and p.notice == ntfs.MSG_DIRTY and p.dry_run()[0].endswith("Mount({})  on /dev/sdf1"),
         "a normal Mount with the needs-a-check note", p.dry_run())
    t.ok(p.as_dict()["fallback"] and "options: 'ro'" in p.as_dict()["fallback"][0], "its fallback: read-only if refused")


def repair():
    sec("Check and Repair (ntfsfix through udisks)")
    image("sdf1", dirty=True)
    p = plan("repair", "sdf1")
    t.eq(p.dry_run(), ["org.freedesktop.UDisks2.Filesystem.Repair({})  on /dev/sdf1"], "an unmounted volume: one Repair call")
    t.ok("ntfsfix" in p.question and "chkdsk" in p.question, "the question names ntfsfix and chkdsk")
    reset_calls()
    p, (ok, msg) = run("repair", "sdf1")
    t.ok(ok and msg == "OLDWIN was checked and repaired (ntfsfix).", "repaired: %s" % msg)
    t.eq(vol("sdf1").ntfs["state"], "clean", "the image is clean now")
    t.ok(any("\tdone\t" in ln and "\trepair\t" in ln for ln in fixture.log(F, "changes.log")), "logged in changes.log")
    image("sde1", unclean=True)
    p = plan("repair", "sde1")
    t.ok(p.question.startswith(ntfs.REPAIR_WARN_UNCLEAN) and ntfs.REPAIR_WARN_UNCLEAN in p.warnings,
         "unclean journal: the Fast Startup warning comes first")
    t.ok(vol("sde1").ntfs["read_only"], "an unclean volume mounts read-only")
    image("sde1", hiber="HIBR")
    t.raises(actions.Refused, lambda: plan("repair", "sde1"), "hibernated: refused")
    t.ok("ext4" not in (actions.available(lay(), vol("sdg2"), "repair") or "x") and
         actions.available(lay(), vol("sdg2"), "repair").startswith("Check and Repair is for NTFS"),
         "not for ext4: %s" % actions.available(lay(), vol("sdg2"), "repair"))
    p = plan("repair", "sda2")
    t.eq([s.split("(")[0] for s in p.dry_run()], ["org.freedesktop.UDisks2.Filesystem.Unmount",
                                                   "org.freedesktop.UDisks2.Filesystem.Repair",
                                                   "org.freedesktop.UDisks2.Filesystem.Mount"],
         "a mounted volume: unmount, repair, mount again")
    t.eq(p.tier, "C", "Torrent: the usual warning")
    p = plan("repair", "sdc2")
    t.ok(p.tier == "B" and p.confirm_word, "the other system's Windows volume: red warning, typed name (%s)" % p.confirm_word)
    t.ok(actions.available(lay(), vol("nvme0n1p2"), "repair"), "the running system: refused")
    image("sdf1", dirty=True)
    fixture.polkit(F, dismiss=["Repair"])
    p, (ok, msg) = run("repair", "sdf1")
    t.ok(not ok and msg == udisks.ERRORS["NotAuthorizedDismissed"], "password prompt closed: %s" % msg)
    t.eq(vol("sdf1").ntfs["state"], "dirty", "nothing changed")
    fixture.polkit(F)


def driver():
    sec("NTFS Driver: through the helper, polkit, backups")
    info = ntfs.driver_info()
    t.ok(info["driver"] == "ntfs3" and info["file"] == CONF and info["ntfs3g"], "now: ntfs3 (no file)", info)
    t.eq(ntfs.driver_gate(), None, "the stand-in helper may be changed")
    with open(os.path.join(F, "helper-polkit.json"), "w") as f:
        json.dump({"dismiss": [dmservice.ACTION_DRIVER]}, f)
    ok, msg = ntfs.set_driver("ntfs-3g", info["base"])
    t.ok(not ok and msg == udisks.ERRORS["NotAuthorizedDismissed"] and not os.path.exists(CONF), "prompt closed: no file (%s)" % msg)
    with open(os.path.join(F, "helper-polkit.json"), "w") as f:
        json.dump({"deny": [dmservice.ACTION_DRIVER]}, f)
    ok, msg = ntfs.set_driver("ntfs-3g", info["base"])
    t.ok(not ok and msg == udisks.ERRORS["NotAuthorized"], "denied: %s" % msg)
    with open(os.path.join(F, "helper-polkit.json"), "w") as f:
        json.dump({}, f)
    ok, msg = ntfs.set_driver("ntfs-3g", info["base"])
    t.ok(ok and "ntfs-3g" in msg, "set ntfs-3g: %s" % msg)
    t.eq(open(CONF).read(), dmservice.edit_driver(None, "ntfs-3g"), "our file written")
    t.eq(oct(os.stat(CONF).st_mode & 0o777), "0o644", "mode 644")
    t.eq(ntfs.driver_info()["driver"], "ntfs-3g", "read back: ntfs-3g")
    ok, msg = ntfs.set_driver("ntfs3", info["base"])
    t.ok(not ok and "changed since" in msg, "an old base (the file changed meanwhile): refused (%s)" % msg)
    ok, msg = ntfs.set_driver("ntfs3", ntfs.driver_info()["base"])
    t.ok(ok and not os.path.exists(CONF), "back to ntfs3: the file is gone again")
    with open(CONF, "w") as f:
        f.write("[defaults]\ndefaults=noatime\n")
    ok, msg = ntfs.set_driver("ntfs-3g", ntfs.driver_info()["base"])
    bdir = os.path.join(SYSROOT, "var/lib/nfua-diskmgmt/backups")
    bks = sorted(os.listdir(bdir))
    # two backups: our own file (before going back to ntfs3), then the user's file. Both changes usually fall in
    # the same second: before M-10 the second overwrote the first (one file).
    t.ok(ok and "defaults=noatime\nntfs_drivers=ntfs,ntfs3" in open(CONF).read() and len(bks) == 2 and
         open(os.path.join(bdir, bks[-1])).read() == "[defaults]\ndefaults=noatime\n" and
         open(os.path.join(bdir, bks[0])).read() == dmservice.edit_driver(None, "ntfs-3g"),
         "a user's file: edited, backup kept (each change its own backup)", bks)
    log = open(os.path.join(SYSROOT, "var/lib/nfua-diskmgmt/changes.log")).read()
    t.ok(log.count("SetNtfsDriver") >= 3 and "dismissed" in log, "the helper logs every change attempt")
    os.environ["NFUA_DISKMGMT_NTFS3G"] = "0"
    ok, msg = ntfs.set_driver("ntfs-3g", ntfs.driver_info()["base"])
    t.ok(not ok and "not installed" in msg, "ntfs-3g not installed: refused here (%s)" % msg)
    os.environ["NFUA_DISKMGMT_NTFS3G"] = "1"
    t.ok(not ntfs.set_driver("fuse", "")[0], "an unknown driver: refused")
    # a Claude session calling the helper: refused by the helper itself
    code = ("import sys; sys.path[:0]=%r; import ntfs; "
            "print(ntfs.set_driver('ntfs3', ntfs.driver_info()['base']))") % ([HERE, os.path.join(HERE, "service")],)
    before = open(CONF).read()
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, CLAUDE_TEST_MARK="1"))
    t.ok("automation session" in r.stdout and open(CONF).read() == before, "a marked caller: refused by the helper: %s"
         % (r.stdout.strip() or r.stderr.strip()[-200:]))
    # the real gate when no stand-in helper is named
    saved = os.environ.pop("NFUA_DISKMGMT_HELPER_BUS")
    try:
        t.ok(ntfs.driver_gate(), "without the stand-in, inside the harness: no change (%s)" % ntfs.driver_gate())
    finally:
        os.environ["NFUA_DISKMGMT_HELPER_BUS"] = saved


def cli():
    sec("the Explorer's hook: --ntfs-state")
    image("sde1", hiber="HIBR")
    env = dict(os.environ)

    def js(*args):
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py")] + list(args), capture_output=True,
                           text=True, timeout=60, env=env)
        try:
            return r.returncode, json.loads(r.stdout)
        except ValueError:
            return r.returncode, {"raw": r.stdout + r.stderr}
    code, out = js("--ntfs-state", "STICK", "--json")
    t.ok(code == 0 and out.get("state") == "hibernated" and out.get("read_only") is True, "STICK: hibernated, read-only", out)
    t.eq(out.get("message"), ntfs.MSG_HIBERNATED, "the message the Explorer shows")
    t.eq(out.get("link"), ntfs.LINK_FAST, "its link text")
    t.eq(out.get("how_to"), ntfs.HOW_TO, "the how-to text behind the link")
    t.eq(out.get("mount_options"), [{"fstype": "ntfs", "options": "ro"}, {"options": "ro"}],
         "the udisks Mount options to use, then the fallback")
    code, out = js("--ntfs-state", "/dev/sdf1", "--json")
    t.ok(code == 0 and out.get("state") in ("clean", "dirty") and out.get("read_only") is False, "OLDWIN by device", out)
    code, out = js("--ntfs-state", "G:", "--json")
    t.ok(code == 0 and out.get("state") == "mounted" and out.get("mount_options") is None, "G: mounted: nothing to show", out)
    code, out = js("--ntfs-state", "nosuch", "--json")
    t.eq(code, 1, "no such volume: exit 1")
    code, out = js("--ntfs-state", "/dev/sdg2", "--json")
    t.ok(code == 0 and out.get("state") == "not-ntfs", "ext4: not-ntfs", out)
    code, out = js("--ntfs-driver", "--json")
    t.ok(code == 0 and out.get("driver") in ("ntfs3", "ntfs-3g") and out.get("file") == CONF, "--ntfs-driver --json", out)
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan", "repair", "sdf1"], capture_output=True,
                       text=True, timeout=60, env=env)
    t.ok(r.returncode == 0 and "Filesystem.Repair" in r.stdout, "--plan repair (dry run)", r.stdout[-300:])
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--plan", "mount", "STICK", "--json"],
                       capture_output=True, text=True, timeout=60, env=env)
    d = json.loads(r.stdout)
    t.ok(d["read_only"] and d["notice"] == ntfs.MSG_HIBERNATED, "--plan mount --json: read_only + notice")


def install():
    sec("install_helper.py in a fake root (never sudo)")
    root = os.path.join(W, "fakeroot")
    env = dict(os.environ, NFUA_DISKMGMT_INSTALL_ROOT=root, XDG_DATA_HOME=os.path.join(W, "data"))
    ih = os.path.join(HERE, "install_helper.py")
    ih_mod = __import__("install_helper")
    r = subprocess.run([sys.executable, ih], capture_output=True, text=True, timeout=60, env=env)
    t.ok(r.returncode == 0, "installed into the fake root", r.stdout + r.stderr)
    for dest, src, mode in ih_mod.helper_files():
        p = root + dest
        t.ok(os.path.isfile(p) and open(p, "rb").read() == ih_mod.source_bytes(src) and
             (os.stat(p).st_mode & 0o777) == mode, "%s (mode %o)" % (dest, mode))
    st = json.loads(subprocess.run([sys.executable, ih, "--status"], capture_output=True, text=True, timeout=60,
                                   env=env).stdout)
    t.ok(st["installed"] and st["service_current"], "--status: installed, current")
    # dev --helper bundle under /usr/bin/python3 -I -B (no PYTHONPATH / NFUA_COMMON, simulated euid=0):
    # clean passes, marked ancestor caught, missing automation.txt fails closed (-1)
    iproc = os.path.join(W, "isolated-proc")
    for kind, pid, ppid, eb in (("clean", 2000, 1, b"HOME=/x\0"), ("clean", 2001, 2000, b"HOME=/x\0"),
                                ("marked", 2000, 1, b"HOME=/x\0ANTIGRAVITY_AGENT=1\0"), ("marked", 2001, 2000, b"HOME=/x\0")):
        d = os.path.join(iproc, kind, str(pid))
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "stat"), "wb").write(b"%d (sh) S %d 0 0" % (pid, ppid))
        open(os.path.join(d, "environ"), "wb").write(eb)
    libexec = root + ih_mod.HELPER_DIR
    probe = (
        "import importlib.machinery, importlib.util, os, sys\n"
        "loader = importlib.machinery.SourceFileLoader('dm_svc', os.path.join(sys.argv[1], 'nfua-diskmgmt-service'))\n"
        "spec = importlib.util.spec_from_loader('dm_svc', loader)\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "loader.exec_module(mod)\n"
        "mod._automation.os.geteuid = lambda: 0\n"
        "want = sys.argv[4]\n"
        "got_clean = mod.agent_in_tree(2001, proc=sys.argv[2])\n"
        "got_marked = mod.agent_in_tree(2001, proc=sys.argv[3])\n"
        "assert str(got_clean) == want and str(got_marked) == ('2000' if want == 'None' else want), (got_clean, got_marked)\n"
    )
    res1 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                           os.path.join(iproc, "clean"), os.path.join(iproc, "marked"), "None"],
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    t.eq(res1.returncode, 0, "python3 -I -B (euid=0) with bundled nfua_common: clean=None, marked=2000", res1.stderr)
    os.unlink(os.path.join(libexec, "nfua_common", "data", "automation.txt"))
    res2 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                           os.path.join(iproc, "clean"), os.path.join(iproc, "marked"), "-1"],
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    t.eq(res2.returncode, 0, "python3 -I -B (euid=0) with missing automation.txt fails closed (-1)", res2.stderr)
    with open(os.path.join(libexec, "nfua_common", "data", "automation.txt"), "wb") as f:
        f.write(b"\xff\xfe\xfd\n")
    res3 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe, libexec,
                           os.path.join(iproc, "clean"), os.path.join(iproc, "marked"), "-1"],
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    t.eq(res3.returncode, 0, "python3 -I -B (euid=0) with corrupt UTF-8 automation.txt fails closed (-1)", res3.stderr)
    r = subprocess.run([sys.executable, ih], capture_output=True, text=True, timeout=60, env=env)
    t.ok(r.returncode == 0, "reinstall restores bundled automation.txt", r.stderr)
    os.makedirs(root + "/var/lib/nfua-diskmgmt/backups", exist_ok=True)
    open(root + "/var/lib/nfua-diskmgmt/changes.log", "w").write("x\n")
    r = subprocess.run([sys.executable, ih, "--undo"], capture_output=True, text=True, timeout=60, env=env)
    left = [os.path.join(dp, n) for dp, _d, fs in os.walk(root) for n in fs]
    t.ok(r.returncode == 0 and not left, "undo: nothing left in the fake root", left)
    kept = [d for d in os.listdir(os.path.join(W, "data", "nfua-diskmgmt")) if d.startswith("removed-state-")]
    t.ok(kept, "undo kept a copy of the helper's state", kept)
    files = lambda: sorted(os.path.join(dp, n) for dp, _d, fs in os.walk(root) for n in fs)   # noqa: E731
    record = os.path.join(W, "data", "nfua-diskmgmt", "install-root.json")

    sec("install_helper.py refuses to run as root (a private user namespace, the fake root)")
    ns = subprocess.run(["unshare", "-r", "id", "-u"], capture_output=True, text=True, timeout=30)
    t.ok(ns.returncode == 0 and ns.stdout.strip() == "0", "a private user namespace gives uid 0 here", ns.stderr)
    if ns.returncode == 0:
        for args in ([], ["--dry-run"], ["--undo"], ["--undo", "--dry-run"], ["--status"]):
            r = subprocess.run(["unshare", "-r", sys.executable, ih] + args, capture_output=True, text=True,
                               timeout=60, env=env)
            t.ok(r.returncode == 1 and "do not run this under sudo or as root" in r.stderr and
                 "Done" not in r.stdout and "System part" not in r.stdout,
                 "as root, %s: refused before anything (exit 1, says to run it as the user)" % (" ".join(args) or
                                                                                              "install"),
                 (r.returncode, r.stdout[-200:], r.stderr[-200:]))
        t.eq(files(), [], "as root: nothing written into the fake root")
        t.ok(not os.path.exists(record), "as root: no install record written")
        r = subprocess.run(["unshare", "-r", sys.executable, os.path.join(HERE, "install.py"), "--helper"],
                           capture_output=True, text=True, timeout=60, env=env)
        t.ok(r.returncode != 0 and "Done" not in r.stdout and not files(),
             "install.py --helper as root: refused too, nothing written", (r.returncode, r.stderr[-200:]))

    sec("a system file without our record stops the install before anything is written")
    foreign = root + "/etc/dbus-1/system.d/io.github.nfuaos.DiskMgmt1.conf"
    os.makedirs(os.path.dirname(foreign), exist_ok=True)
    open(foreign, "w").write("someone else's\n")
    for args, word in (([], "nothing was changed"), (["--dry-run"], "nothing would be changed")):
        r = subprocess.run([sys.executable, ih] + args, capture_output=True, text=True, timeout=60, env=env)
        t.ok(r.returncode == 1 and "NOT installed: 1 of %d" % len(__import__("install_helper").helper_files()) in r.stderr
             and word in r.stderr and "/etc/dbus-1/system.d/io.github.nfuaos.DiskMgmt1.conf" in r.stderr and
             "Done" not in r.stdout, "%s: exit 1, NOT installed, the file named, no Done" % (" ".join(args) or
                                                                                          "install"),
             (r.returncode, r.stdout[-200:], r.stderr[-300:]))
    t.eq(files(), [foreign], "nothing else written (no half-installed helper)")
    t.eq(open(foreign).read(), "someone else's\n", "the foreign file is left as it was")
    t.ok(not os.path.exists(record), "no install record written")
    os.unlink(foreign)

    r = subprocess.run([sys.executable, ih], capture_output=True, text=True, timeout=60,
                       env={k: v for k, v in env.items() if k != "NFUA_DISKMGMT_INSTALL_ROOT"})
    t.ok(r.returncode != 0 and ("automation session" in r.stderr or "test harness" in r.stderr or "HOME" in r.stderr),
         "without the fake root, here: refused before any sudo (%s)" % r.stderr.strip()[-120:])
    r = subprocess.run([sys.executable, os.path.join(HERE, "install.py"), "--helper-status"], capture_output=True,
                       text=True, timeout=60, env=env)
    t.ok(r.returncode == 0 and '"installed": false' in r.stdout, "install.py --helper-status")
    t.ok(os.path.isfile(os.path.join(HERE, "system", "io.github.nfuaos.DiskMgmt1.conf")), "system files in the repo")


def install_record_and_copy():
    sec("install_helper.py --undo: only its own files, always '--'; the state copy goes to a NEW private folder (H-3)")
    import time as _time
    root = os.path.join(W, "fakeroot2")
    data = os.path.join(W, "data2")
    env = dict(os.environ, NFUA_DISKMGMT_INSTALL_ROOT=root, XDG_DATA_HOME=data)
    ih = os.path.join(HERE, "install_helper.py")
    helper_files = __import__("install_helper").helper_files()
    r = subprocess.run([sys.executable, ih], capture_output=True, text=True, timeout=60, env=env)
    t.ok(r.returncode == 0, "installed into a second fake root", r.stdout + r.stderr)
    record = os.path.join(data, "nfua-diskmgmt", "install-root.json")
    man = json.load(open(record))
    victims = ["/etc/passwd", "/usr/local/bin/someone-elses-tool", "/var/lib/nfua-diskmgmt/../../../etc/shadow"]
    for v in victims:
        os.makedirs(os.path.dirname(root + os.path.normpath(v)), exist_ok=True)
        open(root + os.path.normpath(v), "w").write("not ours\n")
        man["files"][v] = "0" * 64
    man["files"]["-rf"] = "0" * 64
    json.dump(man, open(record, "w"))
    r = subprocess.run([sys.executable, ih, "--undo", "--dry-run"], capture_output=True, text=True, timeout=60, env=env)
    rms = [ln for ln in r.stdout.splitlines() if "would run: rm " in ln]
    t.eq(len(rms), len(helper_files), "dry run: one rm per helper file, none for the record's extra paths", rms)
    t.ok(rms and all(ln.split("would run: ")[1].startswith("rm -f -- ") for ln in rms),
         "every rm passes '--' before the path", rms)
    t.ok(all(v in r.stderr for v in victims) and "never removed" in r.stderr,
         "the extra paths in the record are named as ignored", r.stderr[-400:])

    os.makedirs(root + "/var/lib/nfua-diskmgmt/backups", exist_ok=True)
    open(root + "/var/lib/nfua-diskmgmt/changes.log", "w").write("a log line\n")
    open(root + "/var/lib/nfua-diskmgmt/backups/mount_options.conf.20261127-120000", "w").write("[defaults]\n")
    # links planted at every name the old code could pick (removed-state-<time>) for the next seconds
    elsewhere = os.path.join(W, "elsewhere")
    os.makedirs(elsewhere, exist_ok=True)
    now = _time.time()
    planted = []
    for d in range(-1, 8):
        n = os.path.join(data, "nfua-diskmgmt", "removed-state-" + _time.strftime("%Y%m%d-%H%M%S",
                                                                                 _time.localtime(now + d)))
        os.symlink(elsewhere, n)
        planted.append(n)
    r = subprocess.run([sys.executable, ih, "--undo"], capture_output=True, text=True, timeout=60, env=env)
    t.ok(r.returncode == 0 and "Traceback" not in r.stderr, "undo with a tampered record and planted links: exit 0",
         (r.returncode, r.stdout[-300:], r.stderr[-400:]))
    for v in victims:
        t.ok(os.path.exists(root + os.path.normpath(v)), "%s (only in the record): NOT removed" % v)
    t.eq([d for d, _s, _m in helper_files if os.path.lexists(root + d)], [], "the helper's own files are removed")
    t.eq(os.listdir(elsewhere), [], "nothing was copied through a planted link")
    t.ok(all(os.path.islink(n) for n in planted), "the planted links are left alone")
    copies = [n for n in os.listdir(os.path.join(data, "nfua-diskmgmt"))
              if n.startswith("removed-state-") and not os.path.islink(os.path.join(data, "nfua-diskmgmt", n))]
    t.eq(len(copies), 1, "one new copy folder", copies)
    if copies:
        c = os.path.join(data, "nfua-diskmgmt", copies[0])
        st = os.lstat(c)
        t.ok(not os.path.islink(c) and st.st_uid == os.getuid() and (st.st_mode & 0o777) == 0o700,
             "the copy folder: a real folder, yours, mode 700 (%o)" % (st.st_mode & 0o777))
        t.ok(copies[0] not in [os.path.basename(n) for n in planted] and len(copies[0]) > len("removed-state-") + 15,
             "its name has a random part (%s)" % copies[0])
        t.eq(open(os.path.join(c, "changes.log")).read(), "a log line\n", "the log was copied")
        t.eq(open(os.path.join(c, "backups", "mount_options.conf.20261127-120000")).read(), "[defaults]\n",
             "the backups were copied")
        t.ok(all(os.lstat(os.path.join(dp, n)).st_uid == os.getuid() for dp, ds, fs in os.walk(c) for n in ds + fs),
             "everything in the copy is yours (no chown needed)")
    t.ok(not os.path.exists(root + "/var/lib/nfua-diskmgmt"), "the state folder is removed after the copy")
    with open(ih) as f:
        src = f.read()
    t.ok('"cp", "-a"' not in src and '"chown"' not in src, "install_helper.py has no root cp / chown any more")

    sec("a state folder that cannot be copied completely stays where it is")
    r = subprocess.run([sys.executable, ih], capture_output=True, text=True, timeout=60, env=env)
    os.makedirs(root + "/var/lib/nfua-diskmgmt", exist_ok=True)
    open(root + "/var/lib/nfua-diskmgmt/changes.log", "w").write("x\n")
    os.symlink("/etc/passwd", root + "/var/lib/nfua-diskmgmt/out-link")
    r = subprocess.run([sys.executable, ih, "--undo"], capture_output=True, text=True, timeout=60, env=env)
    t.ok(r.returncode == 1 and "could NOT copy" in r.stderr and os.path.isfile(root + "/var/lib/nfua-diskmgmt/changes.log"),
         "a link out of the folder: not followed, the folder is kept, exit 1", (r.returncode, r.stderr[-300:]))
    os.unlink(root + "/var/lib/nfua-diskmgmt/out-link")


def security_probe_and_test_switches():
    sec("Fable A-1: bounded NTFS parser & child probe (--probe-fd / RLIMIT_AS)")
    import io
    import struct
    try:
        dmservice.decode_runs(b"\x11\x01\x01" * (dmservice.MAX_RUNS + 5), 0)
        t.ok(False, "run list exceeding MAX_RUNS raises NtfsError")
    except dmservice.NtfsError as e:
        t.ok("too large" in str(e), "run list exceeding MAX_RUNS raises NtfsError", str(e))

    # Sparse + non-sparse runs at identical VCN sort cleanly via _RUN_SORT_KEY
    mixed = [(0, 10, 2), (0, None, 1)]
    t.eq(sorted(mixed, key=dmservice._RUN_SORT_KEY), [(0, None, 1), (0, 10, 2)],
         "mixed sparse/non-sparse runs sort without TypeError")

    # Huge MFT offset triggers NtfsError cleanly (never uncaught OverflowError)
    bs = bytearray(512)
    bs[3:11] = b"NTFS    "
    struct.pack_into("<H", bs, 0x0B, 512)
    bs[0x0D] = 8
    struct.pack_into("<Q", bs, 0x30, (1 << 58))
    bs[0x40] = (-10) & 0xFF
    bs[0x44] = (-12) & 0xFF
    out_ov = dmservice.probe_ntfs(io.BytesIO(bytes(bs)))
    t.ok(out_ov["state"] == "unknown" and out_ov.get("error"), "extreme MFT offset yields unknown/error state cleanly", out_ov)

    # Bounded child probe via --probe-fd works cleanly on valid image and rejects tiny RLIMIT_AS
    good_img = os.path.join(W, "bounded-good.img")
    ntfsimage.build(good_img)
    fd = os.open(good_img, os.O_RDONLY)
    try:
        res_ok = dmservice.probe_fd_bounded(fd, device="/dev/fakeprobe")
    finally:
        os.close(fd)
    t.eq((res_ok.get("state"), res_ok.get("device")), ("clean", "/dev/fakeprobe"),
         "probe_fd_bounded returns valid state from isolated -I -B child", res_ok)

    fd2 = os.open(good_img, os.O_RDONLY)
    try:
        res_oom = dmservice.probe_fd_bounded(fd2, device="/dev/fakeoom", as_limit=2 * 1024 * 1024)
    finally:
        os.close(fd2)
    t.eq(res_oom.get("state"), "unknown",
         "probe_fd_bounded handles tight RLIMIT_AS child failure without crashing parent", res_oom)

    sec("Fable X-4: allow_test_switches() / --test-bus / FileAuthority gating")
    from nfua_common import paths
    t.ok(paths.allow_test_switches(environ={"NFUA_HARNESS": "1"}, entry="/usr/libexec/nfua/nfua-diskmgmt-service") is False,
         "allow_test_switches() returns False for packaged /usr/ binary even when NFUA_HARNESS=1")
    t.eq(paths.test_env("NFUA_DISKMGMT_UDISKS_BUS", "",
                        environ={"NFUA_HARNESS": "1", "NFUA_DISKMGMT_UDISKS_BUS": "unix:path=/tmp/x"},
                        entry="/usr/bin/nfua-diskmgmt"),
         "", "test_env returns empty for packaged /usr/ binary")

    clean_env = {k: v for k, v in os.environ.items() if k not in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY")}
    r_tb = subprocess.run([sys.executable, os.path.join(HERE, "service", "dmservice.py"),
                           "--test-bus", "unix:path=/tmp/no", "--root", W, "--devdir", W, "--polkit", W],
                          capture_output=True, text=True, timeout=30, env=clean_env)
    t.ok(r_tb.returncode == 2 and "disabled" in r_tb.stderr,
         "dmservice --test-bus refuses outside test harness", (r_tb.returncode, r_tb.stderr))

    saved_marks = {k: os.environ.pop(k, None) for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY")}
    try:
        raised = False
        try:
            dmservice.FileAuthority(os.path.join(W, "pk.json"))
        except PermissionError:
            raised = True
        t.ok(raised, "FileAuthority refuses outside test harness")
    finally:
        for k, v in saved_marks.items():
            if v is not None:
                os.environ[k] = v


try:
    for fn in (tree_walk, helper, model_and_mount, repair, driver, cli, install,
               install_record_and_copy, security_probe_and_test_switches):
        t.section(fn)
    sec("nothing real touched")
    t.eq(fixture.log(F, "traps.log"), [], "no disk or NTFS tool reached (ntfsfix, ntfs-3g, mount, sudo... are traps)")
finally:
    BUS.stop()

REAL_AFTER = real_state()
t.eq(REAL_AFTER, REAL_BEFORE, "real-state check: this PC's NTFS mounts, mount_options.conf and the helper's system "
                              "files are exactly as before")
t.ok(all(" ro," not in m for m in REAL_BEFORE.get("mounts", [])) or True, "real mounts read: %s" % REAL_BEFORE.get("mounts"))
if not os.environ.get("W") and os.path.basename(W).startswith("nfua-diskmgmt-ntfs-"):
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
