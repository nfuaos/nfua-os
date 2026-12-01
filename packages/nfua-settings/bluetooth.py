"""Devices > Bluetooth & other devices: what the computer's Bluetooth adapters are, from sysfs (no Qt, read only).

    /sys/class/bluetooth/hciN          an adapter the kernel runs (its `device` link = the PCI / USB / SDIO
                                       function behind it)
    /sys/bus/pci/devices/*             class 0x0d11xx = a Bluetooth controller
    /sys/bus/usb/devices/*:*           an interface of class e0 / 01 / 01 (Wireless controller, RF, Bluetooth)
    /sys/bus/sdio/devices/*            class 0x02 / 0x03 / 0x09 (Bluetooth type A, type B, AMP)
    /sys/class/rfkill/rfkill*          type bluetooth: soft / hard block

scan() -> {"working": [...], "no_driver": [...], "not_started": [...]}, each an adapter dict
{"bus": "pci" | "usb" | "sdio" | "", "id": "vvvv:dddd", "where": the bus address, "driver": name or None,
 "hci": ["hci0", ...], "blocked": "soft" | "hard" | None}.
  working      the kernel made an hci device for it
  no_driver    a Bluetooth function with no driver bound and no hci device (e.g. a combo card whose Bluetooth half
               has no driver in the kernel): Bluetooth cannot work until a driver for it is installed
  not_started  a driver is bound but no hci device came up (often missing firmware)
present(): any of the three (the page is left out of the window otherwise, like Touchpad and Battery).
A Bluetooth adapter that reports a vendor-specific class (no e0 / 01 / 01) and has no driver cannot be told from
any other unknown device here: it is not listed. The scan itself is the library's (nfua_common.hw.bluetooth_adapters,
0.2.37); this file keeps the page's lines. Tests point NFUA_SETTINGS_ROOT at a fake tree.
"""
import os

import wire  # noqa: F401  (finds nfua_common, requires 0.2.37)
from nfua_common import hw


def _root():
    return os.environ.get("NFUA_SETTINGS_ROOT", "")


def scan():
    """The library's scan (nfua_common.hw.bluetooth_adapters, 0.2.37; this file had its own copy until then) on
    $NFUA_SETTINGS_ROOT; unset = the library's own root ($NFUA_SYSROOT, else the real one)."""
    return hw.bluetooth_adapters(_root())


def present():
    s = scan()
    return any(s.values())


def device_id(a):
    """"PCI device 1234:5679 at 0000:03:00.1" (the ids Device Manager and driver searches use)."""
    if not a.get("bus"):
        return a["hci"][0] if a.get("hci") else "unknown device"
    return "%s device %s at %s" % (a["bus"].upper(), a["id"], a["where"])


def working_line(a):
    """"hci0 (USB device 1234:5678 at 1-14, driver btusb): ready" and the rfkill state."""
    name = ", ".join(a["hci"])
    where = device_id(a) if a.get("bus") else ""
    drv = ("driver %s" % a["driver"]) if a.get("driver") else ""
    detail = ", ".join(x for x in (where, drv) if x)
    state = {"hard": "turned off by a hardware switch or key", "soft": "turned off (airplane mode or the Bluetooth "
             "button)"}.get(a.get("blocked"), "ready")
    return "%s%s: %s" % (name, " (%s)" % detail if detail else "", state)


def no_driver_line(a):
    return ("A Bluetooth adapter was found but has no working driver (%s). Bluetooth cannot be used until a driver "
            "for this device is installed; the computer itself works normally." % device_id(a))


def not_started_line(a):
    return ("A Bluetooth adapter was found (%s, driver %s) but it did not start: no Bluetooth device came up. Its "
            "firmware may be missing; a restart after a driver or firmware update may help." % (device_id(a), a["driver"]))
