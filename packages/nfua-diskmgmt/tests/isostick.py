"""Stand-in drives for Clean and Format: a USB stick written with a hybrid ISO (lsblk shows
iso9660 on the disk itself, an iso9660 partition mounted read-only and a small vfat EFI image
partition, the rest unused), a USB disk above 2 TB, a removable stick the system runs from, one
holding /boot/efi, and an internal SATA disk with an ISO-like layout."""
GiB = 1024 ** 3
MiB = 1024 * 1024


def disk(name, size, model, children, **kw):
    d = {"name": name, "kname": name, "path": "/dev/" + name, "type": "disk", "size": size,
         "fstype": None, "label": None, "pttype": "dos", "ptuuid": "pt-" + name, "mountpoints": [],
         "model": model, "serial": "SER-" + name.upper(), "vendor": "USB", "tran": "usb", "rota": False,
         "rm": True, "ro": False, "hotplug": True, "log-sec": 512, "wwn": None, "rev": "1.0",
         "children": children}
    d.update(kw)
    return d


def part(disk_, n, start, size, **kw):
    d = {"name": "%s%d" % (disk_, n), "kname": "%s%d" % (disk_, n), "path": "/dev/%s%d" % (disk_, n),
         "type": "part", "size": size, "fstype": None, "fsver": None, "label": None, "uuid": None,
         "partuuid": None, "parttype": "0x0", "parttypename": None, "partlabel": None, "partflags": None,
         "pttype": None, "ptuuid": None, "mountpoints": [], "fsavail": None, "fssize": None, "fsused": None,
         "pkname": disk_, "start": start, "log-sec": 512}
    d.update(kw)
    return d


def drives():
    iso = disk("sdj", 15 * GiB, "Transcend 16GB", [
        part("sdj", 1, 0, 3990 * MiB, fstype="iso9660", label="d-live 13.7.0 kd amd64", uuid="2025-07-19-11-28-37-00",
             partflags="0x80", mountpoints=["/run/media/user/d-live 13.7.0 kd amd64"],
             fsavail=0, fssize=3990 * MiB, fsused=3990 * MiB),
        part("sdj", 2, 8171520, 3 * MiB + 300 * 1024, fstype="vfat", uuid="DEB0-0001", parttype="0xef")],
        fstype="iso9660", label="d-live 13.7.0 kd amd64", uuid="2025-07-19-11-28-37-00")
    big = disk("sdr", 4 * 1024 * GiB, "WD Elements", [
        part("sdr", 1, 0, 4 * GiB, fstype="iso9660", label="installer")], rm=False, rota=True,
        fstype="iso9660")
    sysstick = disk("sds", 32 * GiB, "Live Stick", [
        part("sds", 1, 2048, 31 * GiB, fstype="ext4", label="liveroot", uuid="live-root", mountpoints=["/"],
             parttype="0x83")])
    efistick = disk("sdt", 32 * GiB, "Boot Stick", [
        part("sdt", 1, 2048, 512 * MiB, fstype="vfat", uuid="EF00-0001", parttype="0xef",
             mountpoints=["/boot/efi"])])
    internal = disk("sdu", 250 * GiB, "Internal SSD", [
        part("sdu", 1, 0, 4 * GiB, fstype="iso9660", label="ISOCOPY")], tran="sata", rm=False, hotplug=False,
        fstype="iso9660")
    return [iso, big, sysstick, efistick, internal]
