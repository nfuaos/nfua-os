"""A stand-in machine for the tests: a fake root folder with sys/, proc/, usr/share/hwdata,
udev-db.txt (as `udevadm info --export-db` writes it), modinfo/<module>.txt, kernel.log,
printers.txt and etc/hostname. Every value is known, so the tests can check them exactly.

    python3 tests/fixture.py DIR          build it
    fixture.build(DIR)                    the same from Python; returns DIR
    fixture.plug(DIR) / unplug(DIR)       a USB stick arrives / leaves (hot-plug test)

The machine "test-pc":
  CPU "Test CPU 3000 4-Core Processor", cpu0-3 with cpu3 offline (3 processors shown)
  PCI root complex (ACPI PNP0A08) with
    00:00.0 host bridge (no driver, none needed)
    00:01.0 PCIe bridge -> 01:00.0 "TestVendor Test Graphics 9000" (driver testgpu, out of tree)
                           01:00.1 HD audio controller (snd_hda_intel) -> sound card0 with an
                                   HDMI output whose ELD names monitor TESTMON
    00:02.0 xHCI USB controller -> usb1 root hub -> 1-1 USB hub
                 1-1.1 composite keyboard + mouse (2 HID interfaces) "Acme Combo Receiver"
                 1-1.2 "Mystery Gadget" with no driver (Other devices, Code 28)
    00:03.0 SATA AHCI -> sda "TESTDISK 500GB"
    00:04.0 NVMe -> nvme0n1 "FASTDISK NVME 1TB"
    00:05.0 Ethernet r8169 -> eth0
    00:06.0 class ff0000 with no driver (Other devices)
  two monitors by EDID: HDMI-A-1 "GSM TESTMON", DP-1 "DEL SECOND"; DP-2 disconnected
  zram0, ttyS0 (real UART), PS/2 keyboard, print queue Office_Laser
  ACPI: power button, RTC, an unknown id (hidden) and a not-present PNP0C02 (hidden, faded)
"""

import os
import shutil
import sys

R = None
RECS = []
BUSES = ("pci", "usb", "hid", "serio", "platform", "scsi", "cpu", "acpi")


def w(path, text, mode="w"):
    p = os.path.join(R, path.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, mode) as f:
        f.write(text)


def link(path, target):
    p = os.path.join(R, path.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.lexists(p):
        os.unlink(p)
    os.symlink(os.path.join(R, target.lstrip("/")), p)


def dev(devpath, subsystem, props=None, attrs=None, driver=None, module=None, bus=None):
    """One device: its udev record, its sysfs folder with attributes, driver links."""
    os.makedirs(os.path.join(R, "sys", devpath.lstrip("/")), exist_ok=True)
    sub = bus or subsystem
    kind = "bus" if sub in BUSES else "class"
    os.makedirs(os.path.join(R, "sys/%s/%s" % (kind, sub)), exist_ok=True)
    link("/sys%s/subsystem" % devpath, "/sys/%s/%s" % (kind, sub))
    if kind == "class" and "/devices/" in devpath:
        link("/sys/class/%s/%s" % (sub, os.path.basename(devpath)), "/sys" + devpath)
    elif sub == "pci":
        link("/sys/bus/pci/devices/%s" % os.path.basename(devpath), "/sys" + devpath)
    props = dict(props or {})
    rec = ["P: %s" % devpath, "E: DEVPATH=%s" % devpath]
    if driver:
        props["DRIVER"] = driver
        b = bus or subsystem
        os.makedirs(os.path.join(R, "sys/bus/%s/drivers/%s" % (b, driver)), exist_ok=True)
        link("/sys%s/driver" % devpath, "/sys/bus/%s/drivers/%s" % (b, driver))
        if module:
            os.makedirs(os.path.join(R, "sys/module/%s" % module), exist_ok=True)
            link("/sys/bus/%s/drivers/%s/module" % (b, driver), "/sys/module/%s" % module)
    props["SUBSYSTEM"] = subsystem
    for k, v in props.items():
        rec.append("E: %s=%s" % (k, v))
    RECS.append("\n".join(rec))
    for k, v in (attrs or {}).items():
        if isinstance(v, bytes):
            w("/sys%s/%s" % (devpath, k), v, "wb")
        else:
            w("/sys%s/%s" % (devpath, k), v + "\n")


def edid(code, product, name, serial, year=2022, w_cm=70, h_cm=39):
    b = bytearray(128)
    b[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    m = ((ord(code[0]) - 64) << 10) | ((ord(code[1]) - 64) << 5) | (ord(code[2]) - 64)
    b[8], b[9] = m >> 8, m & 255
    b[10], b[11] = product & 255, product >> 8
    b[16], b[17] = 12, year - 1990
    b[18], b[19] = 1, 3
    b[21], b[22] = w_cm, h_cm

    def desc(off, tag, text):
        b[off:off + 5] = bytes([0, 0, 0, tag, 0])
        t = text.encode()[:13]
        t = t + (b"\x0a" + b" " * 12)[:13 - len(t)]
        b[off + 5:off + 18] = t
    desc(72, 0xFC, name)
    desc(90, 0xFF, serial)
    return bytes(b)


PCI = "/devices/pci0000:00"


def pci(slot, path, cls, vid, did, vendor, model, driver=None, module=None, extra=None, attrs=None):
    p = path
    props = {"PCI_CLASS": "%X" % cls, "PCI_ID": "%s:%s" % (vid.upper(), did.upper()),
             "PCI_SUBSYS_ID": "1234:ABCD", "PCI_SLOT_NAME": slot,
             "MODALIAS": "pci:v0000%sd0000%ssv00001234sd0000ABCDbc%02Xsc%02Xi%02X" % (
                 vid.upper(), did.upper(), cls >> 16, (cls >> 8) & 255, cls & 255),
             "ID_VENDOR_FROM_DATABASE": vendor, "ID_MODEL_FROM_DATABASE": model,
             "ID_PATH": "pci-%s" % slot}
    props.update(extra or {})
    a = {"class": "0x%06x" % cls, "vendor": "0x" + vid, "device": "0x" + did, "revision": "0xa1",
         "power_state": "D0", "power/runtime_status": "active", "power/control": "on"}
    a.update(attrs or {})
    dev(p, "pci", props, a, driver, module)


def build(root):
    global R, RECS
    R = os.path.abspath(root)
    RECS = []
    if os.path.isdir(R):
        shutil.rmtree(R)
    os.makedirs(R)
    w("/etc/hostname", "test-pc\n")
    w("/proc/sys/kernel/osrelease", "6.99.0-test\n")
    w("/proc/sys/kernel/arch", "x86_64\n")
    cpu = ""
    for n in range(4):
        cpu += ("processor\t: %d\nvendor_id\t: AuthenticAMD\nmodel name\t: Test CPU 3000 4-Core "
                "Processor   \n\n" % n)
    w("/proc/cpuinfo", cpu)
    w("/proc/interrupts", "           CPU0\n  0:        12   IO-APIC    2-edge      timer\n"
      " 40:         0   PCI-MSI-0000:00:02.0    0-edge      xhci_hcd\n")
    for k, v in {"sys_vendor": "Test Systems Ltd.", "product_name": "TS-1000",
                 "board_vendor": "Test Systems Ltd.", "board_name": "TB-500",
                 "bios_vendor": "Test BIOS Inc.", "bios_version": "1.23",
                 "bios_date": "01/02/2025"}.items():
        w("/sys/class/dmi/id/%s" % k, v + "\n")
    os.makedirs(os.path.join(R, "sys/firmware/efi"))
    w("/usr/share/hwdata/pnp.ids", "GSM\tGoldstar Company Ltd\nDEL\tDell Inc.\n")
    w("/usr/share/hwdata/pci.ids", "abcd  Fallback Vendor Inc.\n\t9999  Fallback Widget\n")
    w("/usr/share/hwdata/usb.ids", "1111  Acme Corp.\n\t2222  Combo Receiver\n")
    w("/printers.txt", "Office_Laser\n")

    # ACPI
    A = "/devices/LNXSYSTM:00"
    dev(A, "acpi", {"MODALIAS": "acpi:LNXSYSTM:"}, {"hid": "LNXSYSTM"})
    dev(A + "/LNXSYBUS:00", "acpi", {"MODALIAS": "acpi:LNXSYBUS:"}, {"hid": "LNXSYBUS"})
    RC = A + "/LNXSYBUS:00/PNP0A08:00"
    dev(RC, "acpi", {"MODALIAS": "acpi:PNP0A08:PNP0A03:"}, {"hid": "PNP0A08", "path": "\\_SB_.PCI0",
                                                          "status": "15"})
    dev(A + "/LNXSYBUS:00/PNP0C0C:00", "acpi", {"MODALIAS": "acpi:PNP0C0C:"},
        {"hid": "PNP0C0C", "status": "15"}, "button", None)
    dev(RC + "/PNP0B00:00", "acpi", {"MODALIAS": "acpi:PNP0B00:"}, {"hid": "PNP0B00", "status": "15"})
    dev(A + "/LNXSYBUS:00/XYZ0001:00", "acpi", {"MODALIAS": "acpi:XYZ0001:"},
        {"hid": "XYZ0001", "status": "15"})
    dev(A + "/LNXSYBUS:00/PNP0C02:07", "acpi", {"MODALIAS": "acpi:PNP0C02:"},
        {"hid": "PNP0C02", "status": "0"})
    dev(A + "/LNXSYBUS:00/ACPI0007:00", "acpi", {"MODALIAS": "acpi:ACPI0007:"}, {"hid": "ACPI0007"})

    # PCI
    os.makedirs(os.path.join(R, "sys" + PCI), exist_ok=True)
    link("/sys%s/firmware_node" % PCI, "/sys" + RC)
    pci("0000:00:00.0", PCI + "/0000:00:00.0", 0x060000, "1022", "1480",
        "Advanced Micro Devices, Inc. [AMD]", "Test Root Complex")
    pci("0000:00:01.0", PCI + "/0000:00:01.0", 0x060400, "1022", "1483",
        "Advanced Micro Devices, Inc. [AMD]", "Test GPP Bridge", "pcieport", "pcieportdrv")
    G = PCI + "/0000:00:01.0/0000:01:00.0"
    pci("0000:01:00.0", G, 0x030000, "abcd", "0001", "TestVendor Corporation",
        "TV100 [Test Graphics 9000]", "testgpu", "testgpu",
        attrs={"resource": "0x00000000fb000000 0x00000000fbffffff 0x0000000000040200\n"
                           "0x0000007800000000 0x0000007bffffffff 0x000000000014220c\n"
                           "0x000000000000f000 0x000000000000f07f 0x0000000000040101\n"
                           "0x0000000000000000 0x0000000000000000 0x0000000000000000\n",
               "irq": "84", "msi_irqs/84": "msi"})
    HDA = PCI + "/0000:00:01.0/0000:01:00.1"
    pci("0000:01:00.1", HDA, 0x040300, "abcd", "0002", "TestVendor Corporation",
        "TV100 High Definition Audio Controller", "snd_hda_intel", "snd_hda_intel",
        attrs={"irq": "85"})
    dev(HDA + "/sound/card0", "sound", {"ID_VENDOR_FROM_DATABASE": "TestVendor Corporation"})
    w("/proc/asound/card0/id", "TestHDMI\n")
    w("/proc/asound/card0/codec#0", "Codec: TestVendor HDMI\n")
    w("/proc/asound/card0/eld#0.0", "monitor_present\t\t1\neld_valid\t\t1\nmonitor_name\t\tTESTMON\n")
    w("/proc/asound/card0/eld#0.1", "monitor_present\t\t0\neld_valid\t\t0\n")
    w("/proc/asound/card0/pcm3p/info", "card: 0\ndevice: 3\nname: HDMI 0\n")
    w("/proc/asound/card0/pcm7p/info", "card: 0\ndevice: 7\nname: HDMI 1\n")

    # DRM connectors with EDID
    for conn, status, data in (("HDMI-A-1", "connected", edid("GSM", 0x5B9A, "TESTMON", "SN111")),
                               ("DP-1", "connected", edid("DEL", 0xA0F1, "SECOND", "SN222", 2020, 60, 34)),
                               ("DP-2", "disconnected", b"")):
        p = G + "/drm/card0/card0-" + conn
        dev(p, "drm", {"DEVTYPE": "drm_connector", "ID_PATH": "pci-0000:01:00.0"},
            {"status": status, "edid": data, "modes": "3840x2160\n2560x1440" if data else ""})

    # USB
    X = PCI + "/0000:00:02.0"
    pci("0000:00:02.0", X, 0x0c0330, "1022", "43ee", "Advanced Micro Devices, Inc. [AMD]",
        "Test USB 3.1 XHCI Controller", "xhci_hcd", "xhci_pci")

    def usbdev(p, vid, pid, vendor, model, dclass="00", speed="480", busnum=1, devnum=1, **kw):
        props = {"DEVTYPE": "usb_device", "DRIVER": "usb", "ID_VENDOR_ID": vid, "ID_MODEL_ID": pid,
                 "ID_VENDOR_ENC": vendor.replace(" ", "\\x20"), "ID_MODEL_ENC": model.replace(" ", "\\x20"),
                 "ID_REVISION": "0100", "BUSNUM": "%03d" % busnum, "DEVNUM": "%03d" % devnum,
                 "PRODUCT": "%s/%s/100" % (vid, pid), "DEVNAME": "/dev/bus/usb/%03d/%03d" % (busnum, devnum),
                 "ID_SERIAL_SHORT": "SER" + pid}
        props.update(kw)
        dev(p, "usb", props, {"bDeviceClass": dclass, "speed": speed, "version": " 2.00",
                              "bMaxPower": "100mA", "authorized": "1"}, "usb", None)

    def usbif(p, cls, driver=None, module=None, num="00"):
        dev(p, "usb", {"DEVTYPE": "usb_interface", "INTERFACE": "%d/0/0" % int(cls, 16)},
            {"bInterfaceClass": cls, "bInterfaceSubClass": "00", "bInterfaceProtocol": "00",
             "bInterfaceNumber": num}, driver, module)

    U = X + "/usb1"
    usbdev(U, "1d6b", "0002", "Linux Foundation", "2.0 root hub", "09", "480")
    usbif(U + "/1-0:1.0", "09", "hub", "usbcore")
    H = U + "/1-1"
    usbdev(H, "05e3", "0610", "Genesys Logic", "USB2.0 Hub", "09", "480", devnum=2)
    usbif(H + "/1-1:1.0", "09", "hub", "usbcore")
    K = H + "/1-1.1"
    usbdev(K, "1111", "2222", "Acme", "Combo Receiver", "00", "12", devnum=3)
    for num, kind in (("00", "Keyboard"), ("01", "Mouse")):
        itf = K + "/1-1.1:1.%d" % int(num)
        usbif(itf, "03", "usbhid", "usbhid", num)
        hidp = itf + "/0003:1111:2222.000%d" % (int(num) + 1)
        dev(hidp, "hid", {"HID_ID": "0003:00001111:00002222", "HID_NAME": "Acme Acme Combo Receiver",
                          "MODALIAS": "hid:b0003g0001v00001111p00002222"}, None, "hid-generic", "hid_generic")
        inp = hidp + "/input/input1%d" % int(num)
        props = {"NAME": '"Acme Combo Receiver %s"' % kind, "PRODUCT": "3/1111/2222/110",
                 "PHYS": '"usb-0000:00:02.0-1.1/input%d"' % int(num), "ID_INPUT": "1"}
        props["ID_INPUT_KEYBOARD" if kind == "Keyboard" else "ID_INPUT_MOUSE"] = "1"
        props["ID_INPUT_KEY" if kind == "Keyboard" else "ID_INPUT_REL"] = "1"
        dev(inp, "input", props)
        dev(inp + "/event1%d" % int(num), "input", {"DEVNAME": "/dev/input/event1%d" % int(num)})
    M = H + "/1-1.2"
    usbdev(M, "3333", "4444", "Nobody", "Mystery Gadget", "00", "12", devnum=4)
    usbif(M + "/1-1.2:1.0", "ff")                # no driver
    S = U + "/1-2"
    usbdev(S, "5555", "6666", "Stick Co", "USB Flash", "00", "480", devnum=5)
    usbif(S + "/1-2:1.0", "08", "usb-storage", "usb_storage")
    sd = S + "/1-2:1.0/host5/target5:0:0/5:0:0:0"
    dev(sd, "scsi", {"DEVTYPE": "scsi_device"}, None, "sd", "sd_mod", bus="scsi")
    dev(sd + "/block/sdb", "block", {"DEVTYPE": "disk", "DEVNAME": "/dev/sdb", "ID_BUS": "usb",
                                     "ID_VENDOR": "Stick_Co", "ID_MODEL": "USB_Flash",
                                     "ID_MODEL_ENC": "USB\\x20Flash"},
        {"size": "15633408", "removable": "1", "queue/rotational": "0"})

    # SATA
    SA = PCI + "/0000:00:03.0"
    pci("0000:00:03.0", SA, 0x010601, "1022", "43eb", "Advanced Micro Devices, Inc. [AMD]",
        "Test SATA Controller", "ahci", "ahci")
    t = SA + "/ata1/host0/target0:0:0/0:0:0:0"
    dev(t, "scsi", {"DEVTYPE": "scsi_device"}, None, "sd", "sd_mod", bus="scsi")
    dev(t + "/block/sda", "block", {"DEVTYPE": "disk", "DEVNAME": "/dev/sda", "ID_BUS": "ata",
                                    "ID_MODEL": "TESTDISK_500GB", "ID_MODEL_ENC": "TESTDISK\\x20500GB",
                                    "ID_SERIAL_SHORT": "TD123", "ID_REVISION": "FW01",
                                    "ID_PART_TABLE_TYPE": "gpt"},
        {"size": "976773168", "removable": "0", "queue/rotational": "0"})
    # NVMe
    NV = PCI + "/0000:00:04.0"
    pci("0000:00:04.0", NV, 0x010802, "8086", "2701", "Intel Corporation",
        "NVMe Datacenter SSD [Optane]", "nvme", "nvme")
    link("/sys/class/nvme/nvme0/device", "/sys" + NV)
    dev(NV + "/nvme/nvme0/nvme0n1", "block", {"DEVTYPE": "disk", "DEVNAME": "/dev/nvme0n1",
                                              "ID_BUS": "nvme", "ID_MODEL": "FASTDISK NVME 1TB"},
        {"size": "1953525168", "removable": "0", "queue/rotational": "0"})
    # network
    NET = PCI + "/0000:00:05.0"
    pci("0000:00:05.0", NET, 0x020000, "10ec", "8168", "Realtek Semiconductor Co., Ltd.",
        "RTL8111/8168 PCI Express Gigabit Ethernet Controller", "r8169", "r8169",
        attrs={"resource": "0x000000000000e000 0x000000000000e0ff 0x0000000000040101\n", "irq": "40"})
    dev(NET + "/net/eth0", "net", {"INTERFACE": "eth0"},
        {"address": "00:11:22:33:44:55", "speed": "1000", "operstate": "up"})
    dev("/devices/virtual/net/lo", "net", {"INTERFACE": "lo"})
    # unknown PCI device with no driver
    pci("0000:00:06.0", PCI + "/0000:00:06.0", 0xff0000, "abcd", "9999", "", "")
    # zram, serial, PS/2 keyboard, CPUs
    dev("/devices/virtual/block/zram0", "block", {"DEVTYPE": "disk", "DEVNAME": "/dev/zram0"},
        {"size": "33554432"})
    dev("/devices/platform/serial8250/serial8250:0", "platform", {}, None, "serial8250", None, bus="platform")
    dev("/devices/platform/serial8250/serial8250:0/serial8250:0.0/tty/ttyS0", "tty",
        {"DEVNAME": "/dev/ttyS0"}, {"type": "4"})
    dev("/devices/platform/serial8250/serial8250:0/serial8250:0.0/tty/ttyS1", "tty",
        {"DEVNAME": "/dev/ttyS1"}, {"type": "0"})
    dev("/devices/platform/i8042/serio0", "serio", {}, None, "atkbd", None)
    dev("/devices/platform/i8042/serio0/input/input2", "input",
        {"NAME": '"AT Translated Set 2 keyboard"', "PRODUCT": "11/1/1/ab41", "ID_INPUT": "1",
         "ID_INPUT_KEY": "1", "ID_INPUT_KEYBOARD": "1"})
    for n in range(4):
        dev("/devices/system/cpu/cpu%d" % n, "cpu", {"MODALIAS": "cpu:type:x86,ven0002"},
            {"online": "0" if n == 3 else "1", "topology/core_id": str(n),
             "topology/physical_package_id": "0", "cpufreq/scaling_driver": "acpi-cpufreq",
             "cpufreq/cpuinfo_max_freq": "4000000"}, "processor", None, bus="cpu")

    # modinfo stand-ins
    mods = {"testgpu": "filename: /lib/modules/6.99.0-test/updates/testgpu.ko\nversion: 9.8.7\n"
                       "author: Test Graphics Inc. <dev@example.invalid>\ndescription: Test GPU driver\n"
                       "license: GPL\nsigner: Test Signing Key\ndepends: testcore\n",
            "testcore": "filename: /lib/modules/6.99.0-test/updates/testcore.ko\ndescription: Test core\n",
            "r8169": "filename: /lib/modules/6.99.0-test/kernel/drivers/net/ethernet/realtek/r8169.ko\n"
                     "description: RealTek RTL-8169 Gigabit Ethernet driver\nlicense: GPL\nintree: Y\n"
                     "signer: Build time autogenerated kernel key\n",
            "snd_hda_intel": "filename: /lib/modules/6.99.0-test/kernel/sound/pci/hda/snd-hda-intel.ko\n"
                             "description: Intel HDA driver\nintree: Y\n"}
    for m, t in mods.items():
        w("/modinfo/%s.txt" % m, t)
    w("/lib/modules/6.99.0-test/updates/testgpu.ko", "stand-in")
    os.utime(os.path.join(R, "lib/modules/6.99.0-test/updates/testgpu.ko"), (1735776000, 1735776000))
    w("/kernel.log", "2026-11-15T10:00:00+0200 test-pc kernel: pci 0000:01:00.0: [abcd:0001] type 00 class 0x030000\n"
      "2026-11-15T10:00:01+0200 test-pc kernel: testgpu 0000:01:00.0: enabling device\n"
      "2026-11-15T10:00:02+0200 test-pc kernel: usb 1-1.1: new full-speed USB device number 3\n"
      "2026-11-15T10:00:03+0200 test-pc kernel: r8169 0000:00:05.0 eth0: link up\n")
    facts()
    write_db()
    return R


def facts():
    """What Enable / Disable decides on (as the kernel and udev show it): mounts, swap, the default
    route, the udev input flags, block device numbers, the GPU's card link, the helper's folders."""
    G = PCI + "/0000:00:01.0/0000:01:00.0"
    link("/sys%s/drm/card0/device" % G, "/sys" + G)
    nv = PCI + "/0000:00:04.0/nvme/nvme0/nvme0n1"
    sda = PCI + "/0000:00:03.0/ata1/host0/target0:0:0/0:0:0:0/block/sda"
    link("/sys/dev/block/259:0", "/sys" + nv)
    link("/sys/dev/block/8:0", "/sys" + sda)
    w("/proc/self/mountinfo",
      "22 1 259:0 / / rw,relatime shared:1 - ext4 /dev/nvme0n1 rw\n"
      "40 22 8:0 / /run/media/test/Data rw,relatime shared:9 - ntfs3 /dev/sda rw\n"
      "41 22 0:5 / /proc rw - proc proc rw\n"
      "60 22 0:70 / /mnt/share/Photos rw,relatime - cifs //nas.example/Photos rw\n")
    w("/proc/swaps", "Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n"
      "/swapfile                               file\t\t524284\t\t0\t\t-1\n"
      "/dev/zram0                              partition\t16777212\t0\t\t100\n")
    w("/proc/net/route", "Iface\tDestination\tGateway \tFlags\n"
      "eth0\t00000000\t0101A8C0\t0003\n"
      "eth0\t0001A8C0\t00000000\t0001\n")
    w("/proc/cmdline", "BOOT_IMAGE=/boot/vmlinuz root=UUID=x ro quiet\n")
    w("/run/udev/data/+input:input10", "E:ID_INPUT=1\nE:ID_INPUT_KEY=1\nE:ID_INPUT_KEYBOARD=1\n")
    w("/run/udev/data/+input:input11", "E:ID_INPUT=1\nE:ID_INPUT_MOUSE=1\n")
    w("/run/udev/data/+input:input2", "E:ID_INPUT=1\nE:ID_INPUT_KEYBOARD=1\n")
    for p, n in ((PCI + "/0000:00:02.0/usb1/1-1/1-1.1/1-1.1:1.0/0003:1111:2222.0001/input/input10",
                  "Acme Combo Receiver Keyboard"),
                 (PCI + "/0000:00:02.0/usb1/1-1/1-1.1/1-1.1:1.1/0003:1111:2222.0002/input/input11",
                  "Acme Combo Receiver Mouse"),
                 ("/devices/platform/i8042/serio0/input/input2", "AT Translated Set 2 keyboard")):
        w("/sys%s/name" % p, n + "\n")
    for p, a in ((PCI + "/0000:00:02.0/usb1/1-1/1-1.1", {"idVendor": "1111", "idProduct": "2222"}),
                 (PCI + "/0000:00:02.0/usb1/1-1/1-1.2", {"idVendor": "3333", "idProduct": "4444"}),
                 (PCI + "/0000:00:02.0/usb1/1-2", {"idVendor": "5555", "idProduct": "6666"})):
        for k, v in a.items():
            w("/sys%s/%s" % (p, k), v + "\n")
    w("/sys/devices/platform/i8042/serio0/drvctl", "")
    w("/sys%s/0000:00:01.0/0000:01:00.1/sound/card0/id" % PCI, "TestHDMI\n")
    w("/sys/bus/pci/drivers_probe", "")
    for drv in ("r8169", "snd_hda_intel", "ahci", "xhci_hcd", "nvme", "testgpu"):
        w("/sys/bus/pci/drivers/%s/unbind" % drv, "")
        w("/sys/bus/pci/drivers/%s/bind" % drv, "")


def write_db():
    with open(os.path.join(R, "udev-db.txt"), "w") as f:
        f.write("\n\n".join(RECS) + "\n\n")


def _load(root):
    global R, RECS
    R = os.path.abspath(root)
    with open(os.path.join(R, "udev-db.txt")) as f:
        RECS = [b for b in f.read().split("\n\n") if b.strip()]


STICK = PCI + "/0000:00:02.0/usb1/1-3"


def plug(root):
    """A second USB stick arrives on port 3 of the root hub."""
    _load(root)
    dev(STICK, "usb", {"DEVTYPE": "usb_device", "DRIVER": "usb", "ID_VENDOR_ID": "7777",
                       "ID_MODEL_ID": "8888", "ID_VENDOR_ENC": "Hot\\x20Plug", "ID_MODEL_ENC": "Hot\\x20Stick",
                       "BUSNUM": "001", "DEVNUM": "006"},
        {"bDeviceClass": "00", "speed": "480"}, "usb")
    dev(STICK + "/1-3:1.0", "usb", {"DEVTYPE": "usb_interface"},
        {"bInterfaceClass": "08", "bInterfaceNumber": "00"}, "usb-storage", "usb_storage")
    write_db()


def unplug(root):
    _load(root)
    RECS[:] = [r for r in RECS if not r.startswith("P: " + STICK)]
    write_db()
    shutil.rmtree(os.path.join(R, "sys" + STICK), ignore_errors=True)


BILLBOARD = PCI + "/0000:00:02.0/usb1/1-4"


def extras(root):
    """M-41 cases on top of the machine (a second root, so the main machine's counts stay):
    00:07.0 RAM controller 0x050000 (shared SRAM), 00:08.0 other system peripheral 0x088000 (an
    accelerator), both without a driver (none needed); 00:09.0 SMBus 0x0c0500 without a driver (a
    genuine missing driver); 1-4 a USB-C dock's Billboard function (interface class 0x11, nothing binds)."""
    _load(root)
    pci("0000:00:07.0", PCI + "/0000:00:07.0", 0x050000, "abcd", "1500", "TestVendor Corporation",
        "Test Shared SRAM")
    pci("0000:00:08.0", PCI + "/0000:00:08.0", 0x088000, "abcd", "1502", "TestVendor Corporation",
        "Test Neural Processing Unit")
    pci("0000:00:09.0", PCI + "/0000:00:09.0", 0x0c0500, "abcd", "790b", "TestVendor Corporation",
        "Test SMBus Controller")
    dev(BILLBOARD, "usb", {"DEVTYPE": "usb_device", "DRIVER": "usb", "ID_VENDOR_ID": "abcd", "ID_MODEL_ID": "8888",
                           "ID_VENDOR_ENC": "Dock\\x20Works", "ID_MODEL_ENC": "USB\\x20Billboard\\x20Device",
                           "BUSNUM": "001", "DEVNUM": "007"},
        {"bDeviceClass": "11", "speed": "480"}, "usb")
    dev(BILLBOARD + "/1-4:1.0", "usb", {"DEVTYPE": "usb_interface", "INTERFACE": "17/0/0"},
        {"bInterfaceClass": "11", "bInterfaceSubClass": "00", "bInterfaceProtocol": "00",
         "bInterfaceNumber": "00"})
    write_db()
    return R


if __name__ == "__main__":
    print(build(sys.argv[1]))
