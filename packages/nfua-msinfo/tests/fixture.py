"""The stand-in machine: Device Manager's fixture (sys/, udev-db.txt, hwdata, ...) plus the
files and command outputs System Information reads. Every value is known.

    python3 tests/fixture.py DIR      build it;  fixture.build(DIR) from Python
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire   # noqa: E402  (finds the library and Device Manager)
DEVMGR = wire.devmgr_dir()
import importlib.util   # noqa: E402
_spec = importlib.util.spec_from_file_location("devmgr_fixture", os.path.join(DEVMGR, "tests", "fixture.py"))
devfix = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(devfix)

ENV = {"HOME": "/home/user", "LANG": "en_US.UTF-8", "XDG_CURRENT_DESKTOP": "XFCE",
       "XDG_SESSION_TYPE": "x11", "PATH": "/usr/bin:/bin", "GITHUB_TOKEN": "ghp_supersecretvalue123",
       "MY_PASSWORD": "hunter2", "SOME_API_KEY": "abc", "PLAIN_LONG": "Q" * 40,
       "HINT": "url?token=abc", "EDITOR": "notepad"}


def w(R, path, text, mode="w"):
    p = os.path.join(R, path.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, mode) as f:
        f.write(text)


def build(R):
    devfix.build(R)
    w(R, "/etc/os-release", 'PRETTY_NAME="Testix 1.0 LTS"\nNAME="Testix"\nVERSION="1.0 LTS (Test Toad)"\nID=testix\n')
    w(R, "/etc/timezone", "Europe/Kyiv\n")
    w(R, "/proc/meminfo", "MemTotal:       65800000 kB\nMemAvailable:   40000000 kB\nSwapTotal:       8388608 kB\nSwapFree:        8000000 kB\n")
    w(R, "/proc/swaps", "Filename Type Size Used Priority\n/swapfile file 8388604 0 -2\n/dev/zram0 partition 8000000 0 100\n")
    w(R, "/proc/cmdline", "BOOT_IMAGE=/boot/vmlinuz root=UUID=1234 ro quiet mitigations=off\n")
    w(R, "/proc/mounts", "/dev/nvme0n1p2 / ext4 rw 0 0\nproc /proc proc rw 0 0\n")
    cpu = "".join("processor\t: %d\nmodel name\t: Test CPU 3000 4-Core Processor\ncpu MHz\t\t: 3999.9\n"
                  "physical id\t: 0\ncore id\t\t: %d\nflags\t\t: fpu svm sse2\n\n" % (i, i) for i in range(3))
    w(R, "/proc/cpuinfo", cpu)
    w(R, "/sys/devices/system/cpu/online", "0-2\n")
    w(R, "/sys/devices/system/cpu/smt/control", "notsupported\n")
    w(R, "/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", "4000000\n")
    for k, v in (("sys_vendor", "Test Maker Inc."), ("product_name", "TP-1000"), ("product_sku", "Default string"),
                 ("bios_vendor", "Test BIOS Co."), ("bios_version", "1.23"), ("bios_date", "09/09/2025"),
                 ("board_vendor", "Test Maker Inc."), ("board_name", "TB-550"), ("board_version", "2.0"),
                 ("chassis_type", "3")):
        w(R, "/sys/class/dmi/id/" + k, v + "\n")
    w(R, "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c", b"\x06\x00\x00\x00\x00", "wb")
    w(R, "/proc/interrupts", "           CPU0       CPU1\n  0:         10          0  IR-IO-APIC    2-edge      timer\n"
         "  8:          0          0  IR-IO-APIC    8-edge      rtc0\n 27:          5          5  IR-PCI-MSI  1-edge      PME, aerdrv\n"
         "NMI:          0          0   Non-maskable interrupts\n")
    w(R, "/proc/ioports", "0000-0000 : PCI Bus 0000:00\n  0000-0000 : dma1\n")
    w(R, "/proc/iomem", "00000000-00000000 : Reserved\n00000000-00000000 : System RAM\n  00000000-00000000 : Kernel code\n")
    w(R, "/proc/dma", " 4: cascade\n")
    w(R, "/proc/asound/cards", " 0 [Test           ]: HDA-Intel - HDA Test\n")
    w(R, "/proc/asound/card0/codec#0", "Codec: Test HDMI/DP\nVendor Id: 0x10de00a5\n")
    w(R, "/proc/driver/nvidia/version", "")
    w(R, "/proc/net/protocols", "protocol  size sockets  memory press maxhdr  slab module\nTCP 2000 7 1 no 320 yes kernel\nUDP 1000 3 1 NI 0 yes kernel\n")
    w(R, "/proc/net/tcp", "  sl  local_address rem_address   st\n   0: 0100007F:1F90 00000000:0000 0A 0\n   1: 0100007F:9C40 0100007F:1F90 01 0\n")
    w(R, "/proc/net/tcp6", "  sl  local_address rem_address st\n")
    w(R, "/proc/net/udp", "  sl  local_address rem_address st\n   0: 00000000:0044 00000000:0000 07 0\n")
    w(R, "/proc/net/unix", "Num RefCount Protocol Flags Type St Inode Path\n0: 2 0 0 1 1 1 /run/x\n0: 2 0 0 1 1 2\n")
    w(R, "/proc/modules", "testgpu 4096 2 - Live 0x0\nr8169 102400 0 - Live 0x0\nsnd_hda_intel 61440 3 snd_x, Live 0x0\n")
    w(R, "/proc/stat", "cpu 1 1 1\nbtime 1763280000\n")
    for pid, name in ((1, "systemd"), (4242, "testapp")):
        w(R, "/proc/%d/stat" % pid, "%d (%s) S 0 0 0 0 0 0 0 0 0 0 0 0 0 0 20 0 1 0 1000 0 0" % (pid, name))
        w(R, "/proc/%d/status" % pid, "Name:\t%s\nUid:\t%d\t0\t0\t0\nVmRSS:\t   1024 kB\nThreads:\t1\n" % (name, os.getuid()))
    w(R, "/proc/4242/maps", "7f-8f r-xp 0 08:01 1 /usr/lib/libtest.so.1\n7f-8f r--p 0 08:01 1 /usr/lib/libtest.so.1\n"
         "7f-8f r-xp 0 08:01 1 /usr/lib/libc.so.6\n")
    w(R, "/usr/lib/libtest.so.1", "x" * 2048)
    w(R, "/usr/lib/libc.so.6", "x" * 4096)
    w(R, "/usr/share/applications/notepad.desktop", "[Desktop Entry]\nType=Application\nName=Notepad\nCategories=Utility;\n")
    w(R, "/usr/share/applications/paint.desktop", "[Desktop Entry]\nType=Application\nName=Paint\nCategories=Graphics;\n")
    w(R, "/etc/xdg/autostart/tray.desktop", "[Desktop Entry]\nName=Tray Helper\nExec=trayd\n")
    w(R, "/etc/xdg/autostart/kdeonly.desktop", "[Desktop Entry]\nName=KDE Thing\nExec=kthing\nOnlyShowIn=KDE;\n")
    w(R, "/home/user/.config/autostart/clip.desktop", "[Desktop Entry]\nName=Clipboard history\nExec=nfua-clipboard\n")
    sysn = os.path.join(R, "sys/class/net")
    os.makedirs(sysn, exist_ok=True)
    for f, v in (("address", "aa:bb:cc:00:11:22"), ("operstate", "up"), ("speed", "1000")):
        w(R, "/sys/class/net/eth0/" + f, v + "\n")
    cmd = {
        "xrandr": "Screen 0: minimum 8 x 8\nHDMI-0 connected primary 3840x2160+0+0\n   3840x2160     60.00 + 160.00* \n"
                  "DP-0 disconnected\n",
        "xfce-version": "xfce4-session 4.20.2 (Xfce 4.20)\n",
        "ip-addr": "2: eth0    inet 192.0.2.50/24 brd 192.0.2.255 scope global eth0\n",
        "lsblk": json.dumps({"blockdevices": [
            {"name": "nvme0n1", "type": "disk", "size": 1000204886016, "model": "FASTDISK NVME 1TB", "rm": False,
             "children": [{"name": "nvme0n1p1", "type": "part", "size": 536870912, "fstype": "vfat", "mountpoint": "/boot/efi"},
                          {"name": "nvme0n1p2", "type": "part", "size": 999000000000, "fstype": "ext4", "mountpoint": "/", "label": "root"}]},
            {"name": "sda", "type": "disk", "size": 500107862016, "model": "TESTDISK 500GB", "rm": False,
             "children": [{"name": "sda1", "type": "part", "size": 500000000000, "fstype": "ntfs", "label": "Data"}]}]}),
        "units-system": "cron.service loaded active running Regular background program processing daemon\n"
                        "rc-local.service loaded inactive dead /etc/rc.local Compatibility\n",
        "unitfiles-system": "cron.service enabled enabled\n",
        "units-user": "nfua-search.service loaded active running NFUA search index\n",
        "unitfiles-user": "nfua-search.service enabled enabled\n",
        "unitfiles-user-enabled": "nfua-search.service enabled enabled\ndefault.target enabled enabled\n",
        "lpstat-jobs": "Office_Laser-12 user 2048 Mon 16 Nov 2026 10:00:00\n",
        "coredumpctl": "Mon 2026-11-16 09:00:00 EET 777 1000 1000 SIGSEGV present /usr/bin/crashy 1.2M\n",
        "pactl-cards": "47\talsa_card.pci-0000_01_00.1\talsa\n",
    }
    for k, v in cmd.items():
        w(R, "/cmd/%s.txt" % k, v)
    w(R, "/env.txt", "".join("%s=%s\n" % kv for kv in ENV.items()))
    return R


if __name__ == "__main__":
    print(build(sys.argv[1]))
