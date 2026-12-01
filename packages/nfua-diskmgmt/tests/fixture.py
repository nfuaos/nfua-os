"""The stand-in disks for every test. Never touches a real disk, udisks or the real configs.

    setup(folder, layout="thispc")   copies a layout into `folder`, points every NFUA_DISKMGMT_*
                                     source at it, puts the stand-ins and the traps first on
                                     PATH, and returns the folder.

Layouts:
    thispc   this PC on 2026-11-16 (lsblk JSON, udisks dump, swaps and the Explorer's letters
             copied read-only): NVMe system disk, 870 EVO 4 TB Torrent, 870 EVO 2 TB Data,
             850 EVO clone of another system, 860 EVO bootable Linux clone.
    extra    thispc plus made-up cases: a USB stick with NTFS (unmounted, mountable) and free
             space, an MBR disk with an active primary, a logical drive, a swap partition, a
             LUKS volume and an fstab mount under /mnt, a blank disk, a disk on the protected
             list, and an empty DVD drive.
"""

import copy
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.join(TESTS, "fixtures", "thispc")
STANDIN = os.path.join(TESTS, "standin")
TRAPS = os.path.join(TESTS, "traps")
SEC = 512
GiB = 1024 ** 3


def _part(disk, n, start, sectors, **kw):
    name = "%s%s%d" % (disk, "p" if disk[-1].isdigit() else "", n)
    d = {"name": name, "kname": name, "path": "/dev/" + name, "type": "part",
         "size": sectors * SEC, "fstype": None, "fsver": None, "label": None, "uuid": None,
         "partuuid": None, "parttype": None, "parttypename": None, "partlabel": None,
         "partflags": None, "pttype": None, "ptuuid": None, "mountpoints": [], "fsavail": None,
         "fssize": None, "fsused": None, "pkname": disk, "start": start, "log-sec": SEC}
    d.update(kw)
    return d


def _disk(name, size, model, children, **kw):
    d = {"name": name, "kname": name, "path": "/dev/" + name, "type": "disk", "size": size,
         "fstype": None, "label": None, "pttype": "gpt", "ptuuid": "pt-" + name,
         "mountpoints": [], "model": model, "serial": "SER-" + name.upper(), "vendor": "ATA",
         "tran": "sata", "rota": False, "rm": False, "ro": False, "hotplug": False,
         "log-sec": SEC, "wwn": None, "rev": "1.0", "children": children}
    d.update(kw)
    return d


def extra_disks(user):
    usb = _disk("sde", 64 * GiB, "SanDisk Ultra", [
        _part("sde", 1, 2048, 40 * GiB // SEC, fstype="ntfs", label="STICK", uuid="AAAA1111BBBB2222",
              parttype="ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", parttypename="Microsoft basic data")],
        tran="usb", rm=True, hotplug=True, rota=False)
    mbr = _disk("sdf", 500 * GiB, "WDC WD5000AAKX", [
        _part("sdf", 1, 2048, 100 * GiB // SEC, fstype="ntfs", label="OLDWIN", uuid="1234ABCD",
              parttype="0x7", partflags="0x80"),
        _part("sdf", 2, 2048 + 100 * GiB // SEC, 300 * GiB // SEC, parttype="0x5"),
        _part("sdf", 5, 4096 + 100 * GiB // SEC, 150 * GiB // SEC, fstype="ext4", label="logical",
              uuid="uuid-sdf5", parttype="0x83"),
        _part("sdf", 6, 6144 + 250 * GiB // SEC, 8 * GiB // SEC, fstype="swap", uuid="uuid-swap",
              parttype="0x82")],
        pttype="dos", ptuuid="0badf00d", rota=True)
    mixed = _disk("sdg", 1000 * GiB, "Crucial MX500", [
        _part("sdg", 1, 2048, 200 * GiB // SEC, fstype="crypto_LUKS", uuid="uuid-luks",
              parttype="0fc63daf-8483-4772-8e79-3d69d8477de4", parttypename="Linux filesystem"),
        _part("sdg", 2, 2048 + 200 * GiB // SEC, 300 * GiB // SEC, fstype="ext4", label="fstabdata",
              uuid="uuid-fstab", parttype="0fc63daf-8483-4772-8e79-3d69d8477de4",
              parttypename="Linux filesystem", mountpoints=["/mnt/data"],
              fsavail=100 * GiB, fssize=295 * GiB, fsused=195 * GiB)])
    blank = _disk("sdh", 250 * GiB, "Blank Disk", [], pttype=None, ptuuid=None)
    listed = _disk("sdi", 120 * GiB, "Kingston A400", [
        _part("sdi", 1, 2048, 100 * GiB // SEC, fstype="exfat", label="LISTED", uuid="7777-8888",
              parttype="ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", parttypename="Microsoft basic data")],
        serial="KINGSTON-PROTECT-ME")
    dvd = {"name": "sr0", "kname": "sr0", "path": "/dev/sr0", "type": "rom", "size": 0,
           "model": "HL-DT-ST DVDRAM", "tran": "sata", "rm": True, "children": []}
    return [usb, mbr, mixed, blank, listed, dvd]


def setup(folder, layout="thispc", env=None):
    env = os.environ if env is None else env
    os.makedirs(folder, exist_ok=True)
    for n in ("udisks-dump.txt", "swaps", "explorer.json"):
        shutil.copyfile(os.path.join(SRC, n), os.path.join(folder, n))
    attrs = os.path.join(folder, "smart-attrs")       # SmartGetAttributes stand-ins (this PC's real shapes)
    shutil.copytree(os.path.join(SRC, "smart-attrs"), attrs, dirs_exist_ok=True)
    data = json.load(open(os.path.join(SRC, "lsblk.json")))
    if layout == "extra":
        user = "user"
        data["blockdevices"] += copy.deepcopy(extra_disks(user))
        with open(os.path.join(folder, "swaps"), "a") as f:
            f.write("/dev/sdf6                               partition\t8388604\t\t0\t\t-2\n")
        with open(os.path.join(folder, "protected.json"), "w") as f:
            json.dump({"disks": ["KINGSTON-PROTECT-ME"]}, f)
    with open(os.path.join(folder, "lsblk.json"), "w") as f:
        json.dump(data, f, indent=1)
    for n in ("udisks.log", "open.log", "traps.log", "udev-events", "fstab", "changes.log",
              "udisks-calls.jsonl", "explorer.log", "cleanup.log", "writer.log", "mountinfo"):
        open(os.path.join(folder, n), "w").close()
    root = os.path.join(folder, "root")
    if not os.path.isdir(root):
        contents(root)
    write_keep(folder)
    with open(os.path.join(folder, "restart-to"), "w") as f:
        f.write(RESTART_SCRIPT)
    env.update({
        "NFUA_DISKMGMT_FAKE": folder,
        "NFUA_DISKMGMT_LSBLK": os.path.join(STANDIN, "lsblk"),
        "NFUA_DISKMGMT_UDISKSCTL": os.path.join(STANDIN, "udisksctl"),
        "NFUA_DISKMGMT_SMART_ATTRS": os.path.join(folder, "smart-attrs"),
        "NFUA_DISKMGMT_SWAPS": os.path.join(folder, "swaps"),
        "NFUA_DISKMGMT_EXPLORER_CONFIG": os.path.join(folder, "explorer.json"),
        "NFUA_DISKMGMT_PROTECTED": os.path.join(folder, "protected.json"),
        "NFUA_DISKMGMT_OPEN": "%s %s" % (os.path.join(STANDIN, "open"), os.path.join(folder, "open.log")),
        "NFUA_DISKMGMT_CLEANUP": "%s %s" % (os.path.join(STANDIN, "open"), os.path.join(folder, "cleanup.log")),
        "NFUA_DISKMGMT_WRITER": "%s %s" % (os.path.join(STANDIN, "open"), os.path.join(folder, "writer.log")),
        "NFUA_DISKMGMT_MONITOR": "tail -n 0 -F %s" % os.path.join(folder, "udev-events"),
        "NFUA_DISKMGMT_MOUNTINFO": "off",
        "NFUA_DISKMGMT_TRAPLOG": os.path.join(folder, "traps.log"),
        "NFUA_DISKMGMT_ROOT": root,
        "NFUA_DISKMGMT_RESTART_SCRIPT": os.path.join(folder, "restart-to"),
        "NFUA_DISKMGMT_KEEP": os.path.join(folder, "keep.json"),
        "NFUA_DISKMGMT_USER": "user",
        "NFUA_DISKMGMT_FSTAB": os.path.join(folder, "fstab"),
        "NFUA_DISKMGMT_CHANGES_LOG": os.path.join(folder, "changes.log"),
        "NFUA_DISKMGMT_EXPLORER": os.path.join(STANDIN, "explorer"),
        # NTFS: mount options of the stand-in mounts, the driver file, ntfs-3g "installed"
        "NFUA_DISKMGMT_MOUNTINFO_FILE": os.path.join(folder, "mountinfo"),
        "NFUA_DISKMGMT_MOUNT_OPTIONS": os.path.join(folder, "sysroot", "etc/udisks2/mount_options.conf"),
        "NFUA_DISKMGMT_NTFS3G": "1",
    })
    os.makedirs(os.path.join(folder, "devs"), exist_ok=True)       # NTFS images: devs/<kname>
    path = env.get("PATH") or os.environ.get("PATH", "/usr/bin:/bin")
    if not path.startswith(TRAPS):
        env["PATH"] = TRAPS + ":" + path
    return folder


KEEP = {"folders": ["backups"],
        "notes": {"backups": "The nightly backup (backup.timer) writes there and will fail."}}


def write_keep(folder):
    """The stand-in user's keep.json: the folder they asked to keep, with their note."""
    with open(os.path.join(folder, "keep.json"), "w") as f:
        json.dump(KEEP, f)


RESTART_SCRIPT = """#!/bin/bash
# stand-in copy of the restart-to-system target lines (read only by Disk Management)
case "$target" in
    windows) name="Other system"; partuuid="20000000-0000-4000-8000-000000000006"; path_re='OTHER' ;;
    linux)   name="Linux (clone)"; partuuid="20000000-0000-4000-8000-000000000007"; path_re='KUBUNTU' ;;
esac
"""


def _sparse(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


def contents(root):
    """What this PC's volumes hold, as a throwaway tree with SPARSE files (sizes for the warnings,
    no space used): the Linux clone with its backups copies (hard-linked, as the real ones)
    and Steam library, the other system's clone with its system folder, Data's Steam library."""
    q = os.path.join(root, "run/media/user/linux_clone")
    os.makedirs(os.path.join(q, "etc"), exist_ok=True)
    with open(os.path.join(q, "etc/os-release"), "w") as f:
        f.write('NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 26.04.1 LTS"\n')
    cb = os.path.join(q, "backups")
    _sparse(os.path.join(cb, "full-2026-11-13/data"), 112 * GiB)
    os.makedirs(os.path.join(cb, "full-2026-11-13-before-update"), exist_ok=True)
    os.link(os.path.join(cb, "full-2026-11-13/data"), os.path.join(cb, "full-2026-11-13-before-update/data"))
    _sparse(os.path.join(cb, "full-2026-11-13-before-update/kde"), 6 * GiB)
    for i, day in enumerate(("2026-11-12", "2026-11-13", "2026-11-14", "2026-11-15", "2026-11-16")):
        _sparse(os.path.join(cb, day, "snap"), (i + 1) * 300 * 1024 * 1024)
    _sparse(os.path.join(q, "Games/steamapps/big.vpk"), 240 * GiB)
    w = os.path.join(root, "run/media/user/INTEL SSD")
    os.makedirs(os.path.join(w, "Windows/System32"), exist_ok=True)
    _sparse(os.path.join(w, "SteamLibrary/steamapps/game.pak"), 90 * GiB)
    _sparse(os.path.join(root, "run/media/user/Data/SteamLibrary/steamapps/game.pak"), 150 * GiB)
    os.makedirs(os.path.join(root, "run/media/user/Torrent/Downloads"), exist_ok=True)
    os.makedirs(os.path.join(root, "mnt/empty"), exist_ok=True)
    os.makedirs(os.path.join(root, "mnt/full/x"), exist_ok=True)


BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-diskmgmt-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow send_type="method_return"/>
    <allow send_type="error"/>
    <allow send_type="signal"/>
  </policy>
</busconfig>
"""


def _die_with_parent():
    """In the child before exec: SIGTERM when the test process dies, however it dies (an exception,
    the harness's timeout kill, a crash): no stand-in bus outlives its test."""
    import ctypes
    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0)     # PR_SET_PDEATHSIG
    if os.getppid() == 1:                     # the parent died before prctl: go now
        os._exit(1)


def _log_pids(pids):
    """Every stand-in pid into $NFUA_DISKMGMT_PIDLOG (tests/all.sh checks none outlives the run)."""
    p = os.environ.get("NFUA_DISKMGMT_PIDLOG")
    if p:
        with open(p, "a") as f:
            for pid in pids:
                f.write("%d\n" % pid)


class Bus:
    """A private dbus-daemon (no service directories: nothing is ever activated on it) with the
    stand-in udisks2 (tests/standin_udisks.py) on it. Never the system bus."""

    def __init__(self, folder, env=None, helper=False, die_with_parent=True):
        env = os.environ if env is None else env
        pre = _die_with_parent if die_with_parent else None
        self.pre = pre
        sock = os.path.join(folder, "bus")
        conf = os.path.join(folder, "bus.conf")
        with open(conf, "w") as f:
            f.write(BUS_CONF % sock)
        clean = {"PATH": "/usr/bin:/bin"}
        for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY"):
            if k in os.environ:
                clean[k] = os.environ[k]
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, text=True, env=clean,
                                    preexec_fn=pre)
        _log_pids([self.bus.pid])
        self.address = self.bus.stdout.readline().strip()
        self.svc = subprocess.Popen([sys.executable, "-I", os.path.join(TESTS, "standin_udisks.py"),
                                     "--bus", self.address, "--fake", folder], stdout=subprocess.PIPE,
                                    text=True, env=dict(clean, NFUA_DISKMGMT_USER="user"), preexec_fn=pre)
        _log_pids([self.svc.pid])
        import atexit
        atexit.register(self.stop)            # an uncaught exception still reaps them
        line = self.svc.stdout.readline().strip()
        if line != "READY":
            self.stop()
            raise RuntimeError("stand-in udisks did not start: %r" % line)
        env["NFUA_DISKMGMT_UDISKS_BUS"] = self.address
        self.pids = [self.svc.pid, self.bus.pid]
        self.helper = None
        if helper:
            self.start_helper(folder, env)

    def start_helper(self, folder, env=None):
        """The REAL helper code (service/dmservice.py) on this private bus, with a fake root
        (folder/sysroot), the NTFS images in folder/devs and polkit answers from
        folder/helper-polkit.json. Never the system bus, never a real device."""
        env = os.environ if env is None else env
        clean = {"PATH": "/usr/bin:/bin"}
        for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY"):
            if k in os.environ:
                clean[k] = os.environ[k]
        root = os.path.dirname(TESTS)
        if root not in sys.path:
            sys.path.insert(0, root)
        import wire
        common = wire.library_dir()
        if common and os.path.isdir(os.path.join(common, "nfua_common")):
            clean["PYTHONPATH"] = common
        svc = os.path.join(root, "service", "dmservice.py")
        self.helper = subprocess.Popen([sys.executable, "-s", "-B", "-P", svc, "--test-bus", self.address,
                                        "--root", os.path.join(folder, "sysroot"), "--devdir", os.path.join(folder, "devs"),
                                        "--polkit", os.path.join(folder, "helper-polkit.json"),
                                        "--stop-pid", str(os.getpid())], stdout=subprocess.PIPE, text=True, env=clean,
                                       preexec_fn=self.pre)
        _log_pids([self.helper.pid])
        line = self.helper.stdout.readline().strip()
        if line != "READY":
            self.stop()
            raise RuntimeError("stand-in helper did not start: %r" % line)
        env["NFUA_DISKMGMT_HELPER_BUS"] = self.address
        self.pids.insert(0, self.helper.pid)

    def stop(self):
        for p in (getattr(self, "helper", None), getattr(self, "svc", None), self.bus):
            if p is not None and p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def calls(folder):
    try:
        return [json.loads(x) for x in open(os.path.join(folder, "udisks-calls.jsonl")) if x.strip()]
    except OSError:
        return []


def polkit(folder, **kw):
    with open(os.path.join(folder, "polkit.json"), "w") as f:
        json.dump(kw, f)


def log(folder, name):
    try:
        return open(os.path.join(folder, name)).read().splitlines()
    except OSError:
        return []


def edit(folder, fn):
    """Change the stand-in lsblk JSON in place: fn(blockdevices list)."""
    p = os.path.join(folder, "lsblk.json")
    data = json.load(open(p))
    fn(data["blockdevices"])
    tmp = p + ".tmp"
    json.dump(data, open(tmp, "w"), indent=1)
    os.replace(tmp, p)


if __name__ == "__main__":   # bash: eval "$(python3 tests/fixture.py FOLDER [LAYOUT] [--bus])"
    args = [a for a in sys.argv[1:] if a != "--bus"]
    e = {}
    setup(args[0], args[1] if len(args) > 1 else "thispc", env=e)
    if "--bus" in sys.argv:
        b = Bus(args[0], env=e, helper=True, die_with_parent=False)    # outlives this short process
        e["NFUA_DM_BUS_PIDS"] = " ".join(str(p) for p in b.pids)   # the caller kills them by pid
    for k, v in e.items():
        print("export %s=%s" % (k, shlex.quote(v)))
    sys.stdout.flush()
    os._exit(0)
