"""The touchpad on / off key (XF86TouchpadToggle) for `nfua-osd touchpad …` (no Qt).

libinput through the X input driver, as Settings > Devices > Touchpad does it:

    xinput list                    every pointer, ALSO a switched-off one: X turns a device whose
                                   "Device Enabled" is 0 into a floating slave, listed as
                                   "∼ <name>  id=N  [floating slave]" instead of "↳ … [slave pointer]".
                                   Only reading the "↳" lines lost the touchpad once it was off, so
                                   it could not be switched on again (the laptop's first script,
                                   2026-11-22; Settings' H-27): both forms are read here.
    xinput list-props N            a touchpad = a pointer with "libinput Tapping Enabled"
    xinput set-prop N "Device Enabled" 0|1    the change, at once
    xfconf pointers /<Name>/Properties/Device_Enabled (int)
                                   the saved copy xfsettingsd applies at the next login or plug-in
                                   (Settings writes the same), kept in step with the change

    touchpads()        [{"id", "name", "enabled", "floating"}]; [] = no touchpad (this desktop)
    set_enabled(on)    every touchpad on / off + the saved copy: (ok, detail, pads after)
    present()          udev's database says a touchpad is plugged in (no X needed: install.py)

Finding the touchpads, their names in the pointers channel and udev's answer are the shared
library's (nfua_common.input.touchpads / xf_pointer_name / touchpad_present, 0.2.37; this file's
own copies until Wave C); switching them and the saved copy stay here (the library changes nothing).

Stand-ins for tests: NFUA_OSD_XINPUT (the xinput program), NFUA_OSD_XFCONF (the xfconf-query
program), NFUA_OSD_UDEV (the udev data folder, default $NFUA_SYSROOT/run/udev/data)."""

import os
import subprocess

import wire  # noqa: F401  (puts nfua_common on the path)
import nfua_common
nfua_common.require(1, "0.2.37")    # nfua_common.input (this file's own copies until Wave C)
from nfua_common import input as ninput

ENABLED = ninput.ENABLED            # "Device Enabled"
Error = ninput.Error                # xinput could not list the devices (no X server, xinput missing)


def _xinput():
    return os.environ.get("NFUA_OSD_XINPUT") or "xinput"


def _xfconf():
    return os.environ.get("NFUA_OSD_XFCONF") or "xfconf-query"


def _run(argv, timeout=5):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e)
    return r.returncode, r.stdout, r.stderr


def touchpads():
    """Every touchpad, switched on or off (nfua_common.input.touchpads with this app's xinput).
    Raises Error when xinput cannot list the devices."""
    return ninput.touchpads(_xinput())


def saved_prop(device_name):
    return "/%s/Properties/%s" % (ninput.xf_pointer_name(device_name), ENABLED.replace(" ", "_"))


def save_copy(device_name, on):
    """Write the saved copy (pointers channel, int); True when xfconf took it."""
    prop = saved_prop(device_name)
    q = [_xfconf(), "-c", "pointers", "-p", prop]
    rc, _out, _err = _run(q)
    args = q + (["-s", "1" if on else "0"] if rc == 0 else ["-n", "-t", "int", "-s", "1" if on else "0"])
    return _run(args)[0] == 0


def set_enabled(on):
    """Switch every touchpad on / off and keep the saved copy in step: (ok, detail, pads after)."""
    pads = touchpads()
    if not pads:
        return False, "no touchpad", []
    problems = []
    for d in pads:
        rc, out, err = _run([_xinput(), "set-prop", d["id"], ENABLED, "1" if on else "0"])
        if rc != 0:
            problems.append("%s: %s" % (d["name"], ((err or out).strip().splitlines() or ["exit %s" % rc])[-1]))
            continue
        if not save_copy(d["name"], on):
            problems.append("%s: the saved copy (xfconf pointers) was not written" % d["name"])
    after = touchpads()
    wrong = [d["name"] for d in after if d["enabled"] != bool(on)]
    if wrong:
        problems.append("still %s: %s" % ("off" if on else "on", ", ".join(wrong)))
    return not problems, "; ".join(problems), after


def present():
    """A touchpad plugged in, from udev's database (ID_INPUT_TOUCHPAD=1): no X call.
    NFUA_OSD_UDEV: a stand-in udev data folder (else the library's, under $NFUA_SYSROOT)."""
    return ninput.touchpad_present(os.environ.get("NFUA_OSD_UDEV") or None)
