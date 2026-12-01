#!/usr/bin/env python3
"""Which disk is the system disk (Disk 0, C:) on stand-in trees ($NFUA_DISK_ROOT): a plain partition,
LUKS, LVM on LUKS, an LVM volume over two disks, md RAID and a whole-disk LUKS volume. Device-mapper
and md volumes are followed down /sys/class/block/<dev>/slaves to the physical disks. Read only
(`nfua-taskmgr --disk-list`, no window); nothing here reads the real disks."""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403


def put(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def link(target, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.symlink(os.path.relpath(target, os.path.dirname(path)), path)


class Tree:
    """sys/devices/... like the kernel's: disks with partitions under a controller, dm / md devices
    under devices/virtual/block, sys/class/block links, /dev nodes and /dev/mapper links."""

    def __init__(self, base, name):
        self.root = os.path.join(base, name)
        self.sysdev = os.path.join(self.root, "sys", "devices")
        self.mounts = []

    def _node(self, path, name):
        put(os.path.join(path, "dev"), "8:0\n")
        link(path, os.path.join(self.root, "sys", "class", "block", name))
        put(os.path.join(self.root, "dev", name))

    def disk(self, name, parts=()):
        d = os.path.join(self.sysdev, "pci0000:00", "0000:00:01.0", "block", name)
        self._node(d, name)
        for p in parts:
            pp = os.path.join(d, p)
            self._node(pp, p)
            put(os.path.join(pp, "partition"), "1\n")
        return self

    def virtual(self, name, slaves, mapper=None):
        v = os.path.join(self.sysdev, "virtual", "block", name)
        self._node(v, name)
        os.makedirs(os.path.join(v, "slaves"), exist_ok=True)
        for s in slaves:
            link(os.path.realpath(os.path.join(self.root, "sys", "class", "block", s)), os.path.join(v, "slaves", s))
        if mapper:
            link(os.path.join(self.root, "dev", name), os.path.join(self.root, "dev", "mapper", mapper))
        return self

    def mount(self, src, mp):
        self.mounts.append(f"{src} {mp.replace(' ', chr(92) + '040')} ext4 rw 0 0")
        return self

    def probe(self):
        put(os.path.join(self.root, "proc", "self", "mounts"),
            "\n".join(["proc /proc proc rw 0 0", "tmpfs /run tmpfs rw 0 0"] + self.mounts) + "\n")
        env = dict(os.environ, NFUA_DISK_ROOT=self.root)
        r = subprocess.run([BIN, "--disk-list"], env=env, capture_output=True, text=True, timeout=10)
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {"error": r.stdout + r.stderr}


def main():
    base = tempfile.mkdtemp(prefix="w10tm-disks.")
    try:
        r = (Tree(base, "plain").disk("sda", ["sda1", "sda2"]).disk("sdb", ["sdb1"])
             .mount("/dev/sda2", "/").mount("/dev/sda1", "/boot/efi").mount("/dev/sdb1", "/media/My Data").probe())
        check("plain partition: sda is the system disk", r.get("system") == ["sda"], r)
        check("plain partition: mount points per disk (escaped space)",
              r.get("mounts") == {"sda": ["/", "/boot/efi"], "sdb": ["/media/My Data"]}, r)

        r = (Tree(base, "luks").disk("nvme0n1", ["nvme0n1p1", "nvme0n1p2"]).disk("sda", ["sda1"])
             .virtual("dm-0", ["nvme0n1p2"], mapper="luks-1234")
             .mount("/dev/mapper/luks-1234", "/").mount("/dev/nvme0n1p1", "/boot/efi").mount("/dev/sda1", "/data").probe())
        check("LUKS: nvme0n1 is the system disk (not dm-0)", r.get("system") == ["nvme0n1"], r)
        check("LUKS: no dm-* entry", not any(k.startswith("dm-") for k in r.get("mounts", {})), r)

        r = (Tree(base, "lvm-on-luks").disk("nvme0n1", ["nvme0n1p1", "nvme0n1p2", "nvme0n1p3"])
             .virtual("dm-0", ["nvme0n1p3"], mapper="nvme0n1p3_crypt")
             .virtual("dm-1", ["dm-0"], mapper="vgubuntu-root").virtual("dm-2", ["dm-0"], mapper="vgubuntu-home")
             .mount("/dev/mapper/vgubuntu-root", "/").mount("/dev/nvme0n1p2", "/boot")
             .mount("/dev/mapper/vgubuntu-home", "/home").probe())
        check("LVM on LUKS: two layers down to nvme0n1", r.get("system") == ["nvme0n1"]
              and r.get("mounts", {}).get("nvme0n1") == ["/", "/boot", "/home"], r)

        r = (Tree(base, "lvm-two-disks").disk("sda", ["sda1"]).disk("sdb", ["sdb1"]).disk("sdc", ["sdc1"])
             .virtual("dm-0", ["sda1", "sdb1"], mapper="vg-root").mount("/dev/mapper/vg-root", "/")
             .mount("/dev/sdc1", "/backup").probe())
        check("LVM over two disks: both are marked", r.get("system") == ["sda", "sdb"], r)

        r = (Tree(base, "md-raid").disk("sda", ["sda1"]).disk("sdb", ["sdb1"])
             .virtual("md0", ["sda1", "sdb1"]).mount("/dev/md0", "/").probe())
        check("md RAID 1: both members are marked", r.get("system") == ["sda", "sdb"], r)

        r = (Tree(base, "whole-disk-luks").disk("sda", ["sda1"]).disk("sdb")
             .virtual("dm-0", ["sdb"], mapper="cryptroot").mount("/dev/mapper/cryptroot", "/")
             .mount("/dev/sda1", "/old").probe())
        check("whole-disk LUKS (no partition table): sdb", r.get("system") == ["sdb"], r)

        r = Tree(base, "no-root").disk("sda", ["sda1"]).mount("/dev/sda1", "/data").probe()
        check("no root mount among the disks: no system disk, no error", r.get("system") == [] and "error" not in r, r)
    finally:
        if base.startswith(tempfile.gettempdir() + "/w10tm-disks."):
            subprocess.run(["rm", "-rf", "--", base])
    return summary("disks")


if __name__ == "__main__":
    sys.exit(main())
