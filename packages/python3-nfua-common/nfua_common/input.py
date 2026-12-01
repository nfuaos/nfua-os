"""Pointer devices: which touchpads there are, on or off (0.2.37; standard library only, no Qt).

    input.touchpads()              # [{"id", "name", "enabled", "floating"}]; [] = no touchpad (a desktop)
    input.xf_pointer_name(name)    # the device's name in Xfce's pointers channel
    input.touchpad_present()       # udev's database says a touchpad is plugged in (no X needed)

libinput through the X input driver:
    xinput list          every pointer, ALSO a switched-off one: X turns a device whose "Device
                         Enabled" is 0 into a floating slave, listed as "∼ <name>  id=N  [floating
                         slave]" instead of "↳ … [slave pointer]". Reading only the "↳" lines loses
                         a touchpad once it is off, so it cannot be switched on again: both are read.
    xinput list-props N  a touchpad = a pointer with "libinput Tapping Enabled"
Moved in from the volume / brightness indicator (touchpad.py touchpads / xf_name / present), which
shares the rule with Settings > Devices > Touchpad. Nothing here changes a device.
"""
import glob
import os
import re
import subprocess

ENABLED = "Device Enabled"
TAP = "libinput Tapping Enabled"
# "↳ name  id=N  [slave  pointer  (2)]" or "∼ name  id=N  [floating slave]"
LINE = re.compile(r"(?:↳|∼)\s*(.*?)\s*\tid=(\d+)\s*\[(slave\s+pointer|floating\s+slave)")
PROP = re.compile(r"^\s+(.+?) \(\d+\):\s*(.*)$")


class Error(Exception):
    """xinput could not list the devices (no X server, xinput missing)."""


def _run(argv, timeout=5):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e)
    return r.returncode, r.stdout, r.stderr


def props(dev_id, xinput="xinput"):
    """{property name: value text} of one X input device ({} when xinput fails)."""
    rc, out, _err = _run([xinput, "list-props", str(dev_id)])
    found = {}
    if rc == 0:
        for line in out.splitlines():
            m = PROP.match(line)
            if m:
                found[m.group(1)] = m.group(2).strip()
    return found


def _flag(text):
    try:
        return int(float(str(text).replace(",", " ").split()[0])) == 1
    except (ValueError, IndexError):
        return None


def touchpads(xinput="xinput"):
    """Every touchpad, switched on or off: [{"id": "12", "name", "enabled": bool, "floating": bool}].
    XINPUT: the xinput program (a stand-in in tests). Raises Error when xinput cannot list the devices."""
    rc, out, err = _run([xinput, "list"])
    if rc != 0:
        raise Error("xinput list failed: %s" % ((err or out).strip().splitlines() or ["exit %s" % rc])[-1])
    pads = []
    for line in out.splitlines():
        m = LINE.search(line)
        if not m or "XTEST" in m.group(1):
            continue
        p = props(m.group(2), xinput)
        if TAP not in p:                 # a mouse, a keyboard, a switched-off keyboard
            continue
        floating = m.group(3).startswith("floating")
        on = _flag(p.get(ENABLED, "1" if not floating else "0"))
        pads.append({"id": m.group(2), "name": m.group(1), "enabled": bool(on), "floating": floating})
    return pads


def xf_pointer_name(name):
    """A device's name in Xfce's pointers channel (xfce4-settings' rule: ASCII letters and digits
    stay, a space becomes _, everything else is dropped): "/<that>/Properties/Device_Enabled"."""
    return "".join(c if (c.isascii() and c.isalnum()) else "_" for c in name
                   if (c.isascii() and c.isalnum()) or c == " ")


def touchpad_present(udev_dir=None):
    """A touchpad plugged in, from udev's database (an input device with ID_INPUT_TOUCHPAD=1): no X
    call. UDEV_DIR: the udev data folder (default /run/udev/data under $NFUA_SYSROOT)."""
    if udev_dir is None:
        from nfua_common import hw
        udev_dir = hw.path("/run/udev/data")
    for p in glob.glob(os.path.join(udev_dir, "c13:*")):
        try:
            with open(p, errors="replace") as f:
                if "E:ID_INPUT_TOUCHPAD=1" in f.read():
                    return True
        except OSError:
            pass
    return False
