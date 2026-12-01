"""A fake system for the tests, built inside the test's own folder (never the real system):

    fx = fixture.build(folder)          # fx.root (stand-in "/"), fx.proc (stand-in /proc), fx.decoys
    ctx = fx.ctx()                      # an engine.Ctx on it (fake disk: 1 TB, 600 GB free)
    fx.install("tool-c")                # change the fake system like a package install
    fx.btrfs_world(folder)              # the same tree as the @ subvolume of a fake btrfs top-level volume

The root holds `standin/` (engine.Ctx.guard refuses any root without it). Decoys are files a restore must
never touch: personal files, logs, the EFI system partition, the swap file, container data.
# nfua-harness: exempt (imported by the tests)"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
STANDINS = os.path.join(HERE, "standins")
sys.path.insert(0, REPO)

GB = 1024 ** 3


def put(path, data="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(data)
    return path


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def status_block(name, version, arch="amd64"):
    return ("Package: %s\nStatus: install ok installed\nArchitecture: %s\nVersion: %s\nDescription: test\n "
            "more text\n" % (name, arch, version))


class Disk:
    """A fake statvfs: total / free bytes, changeable by the test; `low_while_copying` makes free space drop
    under the floor only while a point is being made (a .partial-* folder exists)."""

    def __init__(self, fx, total=1000 * GB, free=600 * GB):
        self.fx, self.total, self.free = fx, total, free
        self.low_while_copying = None

    def __call__(self, path):
        free = self.free
        if self.low_while_copying is not None:
            snaps = os.path.join(self.fx.root, "var/lib/nfua-restore/snapshots")
            try:
                if any(n.startswith(".partial-") for n in os.listdir(snaps)):
                    free = self.low_while_copying
            except OSError:
                pass

        class S:
            f_frsize = 4096
            f_blocks = self.total // 4096
            f_bavail = free // 4096
        return S()


class World:
    def __init__(self, folder, root=None):
        self.folder = os.path.realpath(folder)
        self.root = root or os.path.join(self.folder, "root")
        self.proc = os.path.join(self.folder, "proc")
        self.log = os.path.join(self.folder, "standin-calls.jsonl")
        self.decoys = {}
        self.disk = Disk(self)
        self.clock = [1_790_000_000.0]

    def now(self):
        return self.clock[0]

    def tick(self, seconds=61):
        self.clock[0] += seconds

    def env(self, **extra):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
        e.update(PATH=STANDINS + ":" + os.environ.get("PATH", "/usr/bin:/bin"), STANDIN_LOG=self.log,
                 STANDIN_ROOT=self.folder, STANDIN_BLKID="UUID=1111\nUUID=2222\n")
        e.update(extra)
        return e

    def ctx(self, **kw):
        from nfua_restore import engine
        kw.setdefault("env", self.env())
        kw.setdefault("proc", self.proc)
        kw.setdefault("now", self.now)
        kw.setdefault("statvfs", self.disk)
        kw.setdefault("tick", 0.02)
        kw.setdefault("uname", "6.8.0-50-generic")
        return engine.Ctx(root=self.root, **kw)

    def r(self, rel):
        return os.path.join(self.root, rel.lstrip("/"))

    def decoy(self, rel, data=None):
        data = data or "decoy %s" % rel
        put(self.r(rel), data)
        self.decoys[rel] = data

    def decoys_changed(self):
        return [k for k, v in self.decoys.items() if read(self.r(k)) != v]

    def set_config(self, **kw):
        p = self.r("/etc/nfua-restore/restore.json")
        d = json.loads(read(p) or "{}")
        d.update(kw)
        put(p, json.dumps(d))

    def calls(self):
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    # ---- changes like a package job would make
    def packages(self):
        from nfua_restore import packages
        return packages.read_status(self.root)

    def set_packages(self, pkgs):
        put(self.r("/var/lib/dpkg/status"), "\n".join(status_block(n, v) for n, v in pkgs) + "\n")

    def install(self, name, version="1.0"):
        put(self.r("/usr/bin/" + name), "binary %s %s" % (name, version))
        pk = [(k.split(":")[0], v) for k, v in sorted(self.packages().items()) if k.split(":")[0] != name]
        self.set_packages(pk + [(name, version)])

    def remove(self, name):
        try:
            os.unlink(self.r("/usr/bin/" + name))
        except OSError:
            pass
        self.set_packages([(k.split(":")[0], v) for k, v in sorted(self.packages().items())
                           if k.split(":")[0] != name])


def build(folder, root=None):
    w = World(folder, root)
    r = w.r
    os.makedirs(r("/standin"), exist_ok=True)
    put(r("/etc/fstab"), "UUID=1111 / ext4 errors=remount-ro 0 1\nUUID=2222 /boot/efi vfat umask=0077 0 1\n"
                         "/swapfile none swap sw 0 0\n")
    put(r("/etc/os-release"), 'NAME="Test OS"\nVERSION_ID="26.04"\n')
    put(r("/etc/hostname"), "testbox\n")
    put(r("/etc/app.conf"), "setting=original\n")
    put(r("/etc/shadow"), "root:*:1::::::\n")
    os.chmod(r("/etc/shadow"), 0o600)
    put(r("/usr/bin/tool-a"), "binary tool-a 1.0")
    put(r("/usr/bin/tool-b"), "binary tool-b 2.0")
    os.symlink("tool-a", r("/usr/bin/tool-link"))
    put(r("/usr/lib/libbig.so"), "L" * 200000)
    put(r("/usr/share/doc/tool-a/README"), "readme")
    put(r("/usr/local/libexec/nfua-restore/nfua-restore-helper"), "helper version NOW")
    put(r("/boot/vmlinuz-6.8.0-50-generic"), "kernel 50")
    put(r("/boot/initrd.img-6.8.0-50-generic"), "initrd 50")
    put(r("/boot/grub/grub.cfg"), "menuentry 6.8.0-50\n")
    put(r("/boot/grub/grubenv"), "saved_entry=0\n")
    put(r("/boot/grub/x86_64-efi/normal.mod"), "module v1")
    w.set_packages([("tool-a", "1.0"), ("tool-b", "2.0"), ("linux-image-6.8.0-50-generic", "6.8.0-50.50")])
    # never in a point / never changed by a restore
    w.decoy("/home/jdoe/Documents/report.odt")
    w.decoy("/home/jdoe/.config/app/settings.json")
    w.decoy("/root/.cache/junk.bin")
    w.decoy("/var/log/syslog", "log line 1\n")
    w.decoy("/var/cache/apt/archives/tool-a_1.0_amd64.deb")
    w.decoy("/var/lib/apt/lists/archive_Packages")
    w.decoy("/boot/efi/EFI/ubuntu/grubx64.efi")
    w.decoy("/tmp/session.tmp")
    w.decoy("/var/tmp/cache.tmp")
    w.decoy("/run/lock/x.pid")
    w.decoy("/proc/1/status")
    w.decoy("/sys/class/x")
    w.decoy("/dev/fake-null")
    w.decoy("/mnt/share/movie.mkv")
    w.decoy("/media/usb/photo.jpg")
    w.decoy("/swapfile", "SWAP")
    w.decoy("/var/swap/extra.swap", "SWAP2")
    w.decoy("/var/lib/docker/overlay2/layer.tar")
    w.decoy("/var/lib/nfua-install/rollback/1/a.deb")
    w.set_config(enabled=True)
    os.makedirs(os.path.join(w.proc, "self"), exist_ok=True)
    put(os.path.join(w.proc, "self", "mountinfo"),
        "26 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme9n1p2 rw\n"
        "27 26 259:1 / /boot/efi rw,relatime shared:2 - vfat /dev/nvme9n1p1 rw\n")
    put(os.path.join(w.proc, "swaps"), "Filename\tType\tSize\tUsed\tPriority\n"
                                       "/swapfile                               file\t524284\t0\t-1\n"
                                       "/var/swap/extra.swap                    file\t1000\t0\t-2\n"
                                       "/dev/zram0                              partition\t16777212\t0\t100\n")
    put(os.path.join(w.proc, "cmdline"), "BOOT_IMAGE=/boot/vmlinuz-6.8.0-50-generic root=UUID=1111 ro quiet\n")
    return w


def btrfs_world(folder, layout="legacy"):
    """A fake btrfs top-level volume: <folder>/top/@ is the system (the fake root), <folder>/top/@home.
    layout="nfua": the distro's layout, @restore mounted at /var/lib/nfua-restore/snapshots (a link here) and
    @log at /var/log, plus a nested subvolume /var/lib/docker inside @ (container data)."""
    top = os.path.join(os.path.realpath(folder), "top")
    os.makedirs(os.path.join(top, "@home"), exist_ok=True)
    w = build(folder, root=os.path.join(top, "@"))
    mi = ("26 1 0:30 /@ / rw,relatime shared:1 - btrfs /dev/vda2 rw,subvol=/@\n"
          "27 26 0:30 /@home /home rw,relatime shared:2 - btrfs /dev/vda2 rw,subvol=/@home\n")
    if layout == "nfua":
        os.makedirs(os.path.join(top, "@restore"), exist_ok=True)
        os.makedirs(w.r("/var/lib/nfua-restore"), exist_ok=True)
        os.symlink(os.path.join(top, "@restore"), w.r("/var/lib/nfua-restore/snapshots"))
        mi += ("28 26 0:30 /@restore /var/lib/nfua-restore/snapshots rw - btrfs /dev/vda2 rw,subvol=/@restore\n"
               "29 26 0:30 /@log /var/log rw - btrfs /dev/vda2 rw,subvol=/@log\n")
        put(w.r("/var/lib/docker/.standin-subvol"), "")
        put(w.r("/var/lib/docker/volumes/db/data.bin"), "container data v1")
    put(os.path.join(w.proc, "self", "mountinfo"), mi)
    put(w.r("/etc/fstab"), "UUID=1111 / btrfs defaults,subvol=@ 0 1\nUUID=1111 /home btrfs subvol=@home 0 2\n")
    w.top = top
    w.env_extra = {"STANDIN_BTRFS_TOP": top}
    return w
