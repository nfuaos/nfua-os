#!/usr/bin/env python3
"""A stand-in machine for the tests, in the layout Device Manager's hw.py reads (sys/, proc/,
udev-db.txt, etc/hostname ...), plus the stand-in print service's JSON file. Neutral names only.

    python3 tests/fixture.py DIR      build DIR/root and DIR/cups.json; prints DIR/root

The machine "test-pc" (Test Systems Ltd. TS-1000):
  GPU with monitors HDMI-A-1 "GSM TESTMON" and DP-1 "DEL SECOND" connected, DP-2 disconnected
  an internal HD audio card (part of the computer: no tile), a SATA disk (no tile), PS/2 keyboard
  USB root hub usb1 -> hub 1-1 (no tile) with
    1-1.1 Acme Combo Receiver   keyboard (interface 0) + mouse (interface 1)  -> Keyboard
    1-1.2 Nobody Mystery Gadget no driver                                    -> Unspecified, Code 28
    1-1.3 Rodent Wireless Mouse Receiver keyboard (0) + mouse (1), name says mouse -> Mouse
  1-2 Stick Co USB Flash       mass storage, /dev/sdb (udisks: /dev/sdb1 opened)   -> Storage
  1-3 Sound Co USB Headset     sound card1 playback + capture, HID consumer keys    -> Headset
  1-4 Cam Co HD Webcam         video0 (capture) + card2 capture                    -> Camera
  1-5 Pad Co Gamepad           HID joystick                                        -> Game controller
  1-6 Phone Co Phone           still image interface, MTP                          -> Phone
  1-7 Print Co LaserJet 100    printer interface; CUPS queue Print_Co_LaserJet on usb://  -> merged
  1-8 Print Co InkJet 7        printer interface, no queue                         -> Printers, no queue
  1-9 Radio Co BT Adapter      Bluetooth radio (hci0) with the paired BT Keyboard's input below it
  1-10 Fruit Co Phone          picture transfer, vendor 05ac (an AFC phone)          -> Phone
  1-11 Snap Co Camera          picture transfer only                               -> Camera
Phones as GVfs sees them (gio.json): the MTP phone (mounted) and the camera; the AFC phone has no
volume until the test "trusts" it.
"""

import json
import os
import shutil
import sys

R = None
RECS = []
BUSES = ("pci", "usb", "hid", "serio", "platform", "scsi", "cpu", "acpi")
PCI = "/devices/pci0000:00"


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
    os.makedirs(os.path.join(R, "sys", devpath.lstrip("/")), exist_ok=True)
    sub = bus or subsystem
    kind = "bus" if sub in BUSES else "class"
    os.makedirs(os.path.join(R, "sys/%s/%s" % (kind, sub)), exist_ok=True)
    link("/sys%s/subsystem" % devpath, "/sys/%s/%s" % (kind, sub))
    if kind == "class" and "/devices/" in devpath:
        link("/sys/class/%s/%s" % (sub, os.path.basename(devpath)), "/sys" + devpath)
    props = dict(props or {})
    rec = ["P: %s" % devpath, "E: DEVPATH=%s" % devpath]
    if driver:
        props["DRIVER"] = driver
        os.makedirs(os.path.join(R, "sys/bus/%s/drivers/%s" % (sub, driver)), exist_ok=True)
        link("/sys%s/driver" % devpath, "/sys/bus/%s/drivers/%s" % (sub, driver))
        if module:
            os.makedirs(os.path.join(R, "sys/module/%s" % module), exist_ok=True)
            link("/sys/bus/%s/drivers/%s/module" % (sub, driver), "/sys/module/%s" % module)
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
    for off, tag, text in ((72, 0xFC, name), (90, 0xFF, serial)):
        b[off:off + 5] = bytes([0, 0, 0, tag, 0])
        t = text.encode()[:13]
        t = t + (b"\x0a" + b" " * 12)[:13 - len(t)]
        b[off + 5:off + 18] = t
    return bytes(b)


def pci(slot, cls, vid, did, vendor, model, driver=None, module=None):
    dev(PCI + "/" + slot, "pci", {"PCI_CLASS": "%X" % cls, "PCI_ID": "%s:%s" % (vid.upper(), did.upper()),
                                  "PCI_SLOT_NAME": slot, "ID_VENDOR_FROM_DATABASE": vendor,
                                  "ID_MODEL_FROM_DATABASE": model},
        {"class": "0x%06x" % cls, "vendor": "0x" + vid, "device": "0x" + did}, driver, module)
    return PCI + "/" + slot


def usbdev(p, vid, pid, vendor, model, dclass="00", speed="480", devnum=1, **kw):
    props = {"DEVTYPE": "usb_device", "DRIVER": "usb", "ID_VENDOR_ID": vid, "ID_MODEL_ID": pid,
             "ID_VENDOR_ENC": vendor.replace(" ", "\\x20"), "ID_MODEL_ENC": model.replace(" ", "\\x20"),
             "ID_REVISION": "0100", "BUSNUM": "001", "DEVNUM": "%03d" % devnum,
             "PRODUCT": "%s/%s/100" % (vid, pid), "DEVNAME": "/dev/bus/usb/001/%03d" % devnum}
    props.update(kw)
    dev(p, "usb", props, {"bDeviceClass": dclass, "speed": speed, "version": " 2.00", "bMaxPower": "100mA",
                          "authorized": "1", "idVendor": vid, "idProduct": pid}, "usb", None)


def usbif(p, cls, driver=None, module=None, num="00", **kw):
    props = {"DEVTYPE": "usb_interface", "INTERFACE": "%d/0/0" % int(cls, 16)}
    props.update(kw)
    dev(p, "usb", props, {"bInterfaceClass": cls, "bInterfaceSubClass": "00", "bInterfaceProtocol": "00",
                          "bInterfaceNumber": num}, driver, module)


def hid_input(itf, vid, pid, n, name, flags):
    hidp = itf + "/0003:%s:%s.%04X" % (vid.upper(), pid.upper(), n)
    dev(hidp, "hid", {"HID_ID": "0003:0000%s:0000%s" % (vid.upper(), pid.upper()), "HID_NAME": name},
        None, "hid-generic", "hid_generic")
    inp = hidp + "/input/input%d" % (20 + n)
    props = {"NAME": '"%s"' % name, "PRODUCT": "3/%s/%s/110" % (vid, pid), "ID_INPUT": "1"}
    props.update(flags)
    dev(inp, "input", props)
    dev(inp + "/event%d" % (20 + n), "input", {"DEVNAME": "/dev/input/event%d" % (20 + n)})


def sound_card(itf, card, pcms):
    c = itf + "/sound/card%d" % card
    dev(c, "sound", {"ID_VENDOR_FROM_DATABASE": "Test"})
    for name in pcms:
        dev(c + "/" + name, "sound", {"DEVNAME": "/dev/snd/" + name})
    w("/proc/asound/card%d/id" % card, "Card%d\n" % card)


def build(top):
    global R, RECS
    top = os.path.abspath(top)
    R = os.path.join(top, "root")
    RECS = []
    if os.path.isdir(R):
        shutil.rmtree(R)
    os.makedirs(R)
    w("/etc/hostname", "test-pc\n")
    w("/proc/sys/kernel/osrelease", "6.99.0-test\n")
    w("/proc/sys/kernel/arch", "x86_64\n")
    w("/proc/cpuinfo", "".join("processor\t: %d\nvendor_id\t: AuthenticAMD\nmodel name\t: Test CPU 3000 "
                               "4-Core Processor\n\n" % n for n in range(4)))
    for k, v in {"sys_vendor": "Test Systems Ltd.", "product_name": "TS-1000",
                 "board_vendor": "Test Systems Ltd.", "board_name": "TB-500"}.items():
        w("/sys/class/dmi/id/%s" % k, v + "\n")
    w("/usr/share/hwdata/pnp.ids", "GSM\tGoldstar Company Ltd\nDEL\tDell Inc.\n")
    w("/usr/share/hwdata/usb.ids", "1111  Acme Corp.\n\t2222  Combo Receiver\n")
    for n in range(4):
        dev("/devices/system/cpu/cpu%d" % n, "cpu", {}, {"online": "1"}, "processor", None, bus="cpu")

    G = pci("0000:01:00.0", 0x030000, "abcd", "0001", "TestVendor Corporation", "Test Graphics 9000",
            "testgpu", "testgpu")
    for conn, status, data in (("HDMI-A-1", "connected", edid("GSM", 0x5B9A, "TESTMON", "SN111")),
                               ("DP-1", "connected", edid("DEL", 0xA0F1, "SECOND", "SN222", 2020, 60, 34)),
                               ("DP-2", "disconnected", b"")):
        dev(G + "/drm/card0/card0-" + conn, "drm", {"DEVTYPE": "drm_connector"},
            {"status": status, "edid": data, "modes": "3840x2160\n2560x1440" if data else ""})
    HDA = pci("0000:01:00.1", 0x040300, "abcd", "0002", "TestVendor Corporation", "Test HD Audio",
              "snd_hda_intel", "snd_hda_intel")
    sound_card(HDA, 0, ["pcmC0D0p", "pcmC0D0c"])
    SA = pci("0000:00:03.0", 0x010601, "1022", "43eb", "Test Chipset", "Test SATA Controller", "ahci", "ahci")
    t = SA + "/ata1/host0/target0:0:0/0:0:0:0"
    dev(t, "scsi", {"DEVTYPE": "scsi_device"}, None, "sd", "sd_mod", bus="scsi")
    dev(t + "/block/sda", "block", {"DEVTYPE": "disk", "DEVNAME": "/dev/sda", "ID_BUS": "ata",
                                    "ID_MODEL": "TESTDISK_500GB"}, {"size": "976773168", "removable": "0"})
    dev("/devices/platform/i8042/serio0", "serio", {}, None, "atkbd", None)
    dev("/devices/platform/i8042/serio0/input/input2", "input",
        {"NAME": '"AT Translated Set 2 keyboard"', "ID_INPUT": "1", "ID_INPUT_KEY": "1", "ID_INPUT_KEYBOARD": "1"})

    X = pci("0000:00:02.0", 0x0c0330, "1022", "43ee", "Test Chipset", "Test USB 3.1 XHCI Controller",
            "xhci_hcd", "xhci_pci")
    U = X + "/usb1"
    usbdev(U, "1d6b", "0002", "Linux Foundation", "2.0 root hub", "09")
    usbif(U + "/1-0:1.0", "09", "hub", "usbcore")
    H = U + "/1-1"
    usbdev(H, "05e3", "0610", "Hub Co", "USB2.0 Hub", "09", devnum=2)
    usbif(H + "/1-1:1.0", "09", "hub", "usbcore")
    # combo receiver: keyboard on interface 0, mouse on 1
    K = H + "/1-1.1"
    usbdev(K, "1111", "2222", "Acme", "Combo Receiver", speed="12", devnum=3)
    usbif(K + "/1-1.1:1.0", "03", "usbhid", "usbhid", "00")
    hid_input(K + "/1-1.1:1.0", "1111", "2222", 1, "Acme Combo Receiver Keyboard",
              {"ID_INPUT_KEYBOARD": "1", "ID_INPUT_KEY": "1"})
    usbif(K + "/1-1.1:1.1", "03", "usbhid", "usbhid", "01")
    hid_input(K + "/1-1.1:1.1", "1111", "2222", 2, "Acme Combo Receiver Mouse", {"ID_INPUT_MOUSE": "1"})
    M = H + "/1-1.2"
    usbdev(M, "3333", "4444", "Nobody", "Mystery Gadget", speed="12", devnum=4)
    usbif(M + "/1-1.2:1.0", "ff")
    RM = H + "/1-1.3"
    usbdev(RM, "1212", "3434", "Rodent", "Wireless Mouse Receiver", speed="12", devnum=10)
    usbif(RM + "/1-1.3:1.0", "03", "usbhid", "usbhid", "00")
    hid_input(RM + "/1-1.3:1.0", "1212", "3434", 3, "Rodent Receiver Keyboard",
              {"ID_INPUT_KEYBOARD": "1", "ID_INPUT_KEY": "1"})
    usbif(RM + "/1-1.3:1.1", "03", "usbhid", "usbhid", "01")
    hid_input(RM + "/1-1.3:1.1", "1212", "3434", 4, "Rodent Receiver Mouse", {"ID_INPUT_MOUSE": "1"})
    # USB stick
    S = U + "/1-2"
    usbdev(S, "5555", "6666", "Stick Co", "USB Flash", devnum=5)
    usbif(S + "/1-2:1.0", "08", "usb-storage", "usb_storage")
    sd = S + "/1-2:1.0/host5/target5:0:0/5:0:0:0"
    dev(sd, "scsi", {"DEVTYPE": "scsi_device"}, None, "sd", "sd_mod", bus="scsi")
    dev(sd + "/block/sdb", "block", {"DEVTYPE": "disk", "DEVNAME": "/dev/sdb", "ID_BUS": "usb",
                                     "ID_VENDOR": "Stick_Co", "ID_MODEL": "USB_Flash"},
        {"size": "15633408", "removable": "1"})
    # headset: audio (0) + HID consumer keys (3)
    HS = U + "/1-3"
    usbdev(HS, "0d0d", "0012", "Sound Co", "USB Headset", speed="12", devnum=6)
    usbif(HS + "/1-3:1.0", "01", "snd-usb-audio", "snd_usb_audio", "00")
    sound_card(HS + "/1-3:1.0", 1, ["pcmC1D0p", "pcmC1D0c"])
    usbif(HS + "/1-3:1.3", "03", "usbhid", "usbhid", "03")
    hid_input(HS + "/1-3:1.3", "0d0d", "0012", 5, "Sound Co USB Headset Consumer Control", {"ID_INPUT_KEY": "1"})
    # webcam: video (0) + microphone (2)
    C = U + "/1-4"
    usbdev(C, "0c0c", "0001", "Cam Co", "HD Webcam", devnum=7)
    usbif(C + "/1-4:1.0", "0e", "uvcvideo", "uvcvideo", "00")
    dev(C + "/1-4:1.0/video4linux/video0", "video4linux", {"DEVNAME": "/dev/video0",
                                                           "ID_V4L_CAPABILITIES": ":capture:"})
    usbif(C + "/1-4:1.2", "01", "snd-usb-audio", "snd_usb_audio", "02")
    sound_card(C + "/1-4:1.2", 2, ["pcmC2D0c"])
    # gamepad
    GP = U + "/1-5"
    usbdev(GP, "0f0f", "0b0b", "Pad Co", "Gamepad", speed="12", devnum=8)
    usbif(GP + "/1-5:1.0", "03", "usbhid", "usbhid", "00")
    hid_input(GP + "/1-5:1.0", "0f0f", "0b0b", 6, "Pad Co Gamepad", {"ID_INPUT_JOYSTICK": "1"})
    # phone (MTP)
    PH = U + "/1-6"
    usbdev(PH, "0a0a", "0606", "Phone Co", "Phone", devnum=9, ID_MTP_DEVICE="1")
    usbif(PH + "/1-6:1.0", "06")
    # printers
    for port, pid, model, num in (("1-7", "0107", "LaserJet 100", 11), ("1-8", "0108", "InkJet 7", 12)):
        P = U + "/" + port
        usbdev(P, "0b0b", pid, "Print Co", model, devnum=num)
        usbif(P + "/%s:1.0" % port, "07", "usblp", "usblp", "00")
    # Bluetooth radio, with a paired keyboard's input below it
    BT = U + "/1-9"
    usbdev(BT, "0e0e", "0001", "Radio Co", "BT Adapter", "e0", "12", devnum=13)
    usbif(BT + "/1-9:1.0", "e0", "btusb", "btusb", "00")
    hci = BT + "/1-9:1.0/bluetooth/hci0"
    dev(hci, "bluetooth", {"DEVTYPE": "host"})
    hidp = hci + "/hci0:256/0005:0E0E:B001.0010"
    dev(hidp, "hid", {"HID_ID": "0005:00000E0E:0000B001", "HID_NAME": "BT Keyboard",
                      "HID_UNIQ": "aa:bb:cc:dd:ee:01"}, None, "hid-generic", "hid_generic")
    dev(hidp + "/input/input40", "input", {"NAME": '"BT Keyboard"', "UNIQ": '"aa:bb:cc:dd:ee:01"',
                                           "PRODUCT": "5/e0e/b001/1", "ID_INPUT": "1", "ID_INPUT_KEY": "1",
                                           "ID_INPUT_KEYBOARD": "1"})
    # an AFC phone (picture transfer + usbmux) and a PTP camera
    IP = U + "/1-10"
    usbdev(IP, "05ac", "12a8", "Fruit Co", "Phone", devnum=14, ID_SERIAL_SHORT="00008110001A2B3C0E12401E")
    usbif(IP + "/1-10:1.0", "06")
    usbif(IP + "/1-10:1.1", "ff", num="01")
    CA = U + "/1-11"
    usbdev(CA, "0c0c", "0c01", "Snap Co", "Camera", devnum=15)
    usbif(CA + "/1-11:1.0", "06")
    with open(os.path.join(R, "udev-db.txt"), "w") as f:
        f.write("\n\n".join(RECS) + "\n\n")
    cups_state(top)
    gio_state(top)
    return R


AFC_VOL = {"name": "Fruit Co Phone", "monitor": "Afc", "unix_device": "",
           "uri": "afc://00008110-001A2B3C0E12401E/", "mounted": False}


def gio_state(top, afc=False):
    vols = [{"name": "Phone Co Phone", "monitor": "MTP", "unix_device": "/dev/bus/usb/001/009",
             "uri": "mtp://Phone_Co_Phone_PC0001/", "mounted": True},
            {"name": "Snap Co Camera", "monitor": "GPhoto2", "unix_device": "/dev/bus/usb/001/015",
             "uri": "gphoto2://[usb:001,015]/", "mounted": False},
            dict(AFC_VOL, uri="afc://00008110-001A2B3C0E12401E:3/", name="Documents on Fruit Co Phone")]
    if afc:
        vols.append(AFC_VOL)
    with open(os.path.join(top, "gio.json"), "w") as f:
        json.dump(vols, f, indent=1)


def cups_state(top, running=False):
    st = {"running": running, "default": "Office_Laser", "calls": [],
          "printers": {"Office_Laser": {"uri": "ipp://192.0.2.5/ipp/print", "info": "Office Laser",
                                        "location": "Room 2", "model": "Generic IPP Everywhere"},
                       "Print_Co_LaserJet": {"uri": "usb://Print%20Co/LaserJet%20100?serial=X0001",
                                             "info": "Print Co LaserJet 100", "model": "Print Co LaserJet 100"},
                       "PDF": {"uri": "cups-pdf:/", "info": "PDF", "model": "Generic CUPS-PDF Printer"}},
          "jobs": [{"queue": "Office_Laser", "id": 12, "user": "jdoe", "size": 1024, "title": "letter.txt",
                    "printing": True},
                   {"queue": "Office_Laser", "id": 13, "user": "jdoe", "size": 2048, "title": "report.pdf",
                    "held": True}],
          "discover": [{"uri": "dnssd://Hall%20Printer._ipp._tcp.local/?uuid=0000", "info": "Hall Printer",
                        "make": "Hall Co Printer 5"}]}
    st["units"] = {u: {"file": "enabled" if running else "disabled", "active": "active" if running else "inactive"}
                   for u in ("cups.service", "cups.socket", "cups.path", "cups-browsed.service")}
    with open(os.path.join(top, "cups.json"), "w") as f:
        json.dump(st, f, indent=1)


if __name__ == "__main__":
    print(build(sys.argv[1]))
