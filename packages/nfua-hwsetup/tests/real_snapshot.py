"""One line (a checksum) over every real place this project could ever write: the system folders (also
the --distro ones: sysctl.d, zram, coredump, modprobe.d, the NVIDIA drop-ins, the units, the helper's
D-Bus / polkit folders, the GRUB name's folders, /etc/default/grub, grub.cfg), the backup folder, the ARP values, every PCI port's power/control, and the real home's files of the user
part. all.sh takes it before and after the suite: they must be equal. Read only (power/control and the
folder listings are wake-free)."""
import glob
import hashlib
import os
import pwd

home = pwd.getpwuid(os.getuid()).pw_dir
h = hashlib.sha256()
paths = []
for d in ("/etc/X11/xorg.conf.d", "/etc/udev/rules.d", "/etc/sysctl.d", "/etc/NetworkManager/dispatcher.d",
          "/var/backups/nfua-hwsetup", home + "/.config/environment.d", home + "/.config/autostart",
          home + "/.local/share/nfua-hwsetup", home + "/.config/nfua-hwsetup",
          "/etc/modprobe.d", "/etc/systemd/coredump.conf.d", "/etc/systemd/system", "/usr/local/libexec/nfua-hwsetup",
          "/etc/dbus-1/system.d", "/usr/share/dbus-1/system-services", "/usr/share/polkit-1/actions",
          "/var/lib/nfua-hwsetup", "/etc/systemd/system/display-manager.service.wants",
          "/etc/default/grub.d", "/etc/grub.d"):
    paths += sorted(glob.glob(d + "/*")) or [d + " (absent)" if not os.path.exists(d) else d + " (empty)"]
paths += sorted(glob.glob("/etc/systemd/system/nvidia-*.service.d/*")) + sorted(
    glob.glob("/etc/systemd/system/gpu-power-limit.service.d/*"))
paths += ["/etc/systemd/zram-generator.conf", "/etc/systemd/coredump.conf", "/etc/default/grub", "/boot/grub/grub.cfg"]
paths += [home + "/.config/chromium-flags.conf", home + "/.config/electron-flags.conf",
          "/proc/sys/net/ipv4/conf/all/arp_ignore", "/proc/sys/net/ipv4/conf/all/arp_announce"]
paths += sorted(glob.glob("/sys/bus/pci/devices/*/power/control"))
for p in paths:
    h.update(p.encode() + b"\0")
    try:
        if os.path.isfile(p):
            with open(p, "rb") as f:
                h.update(f.read())
    except OSError as e:
        h.update(("unreadable %s" % e.errno).encode())
print("%d places %s" % (len(paths), h.hexdigest()[:16]))
