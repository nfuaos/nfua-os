"""The airplane mode key (KEY_RFKILL, X keysym XF86RFKill) for `nfua-osd airplane …` (no Qt).

How the key arrives: the kernel reports KEY_RFKILL (247) from the laptop's hotkey device; X adds 8,
so it is keycode 255, which the evdev keymap names XF86RFKill (xkb symbols/inet `<I255>`). The same
key press ALSO reaches the kernel's own rfkill input handler when the kernel was built with
CONFIG_RFKILL_INPUT (this distro's kernels are): that handler toggles every radio's soft block by
itself, before X has even delivered the key. A second toggle from here would undo it at once. The
handler is listed as "Name=rfkill" in /proc/bus/input/handlers while it is registered.

    kernel_handles()   True when that handler is registered (the kernel toggles the radios itself;
                       nfua_common.airplane.kernel_handles_key, 0.2.37)
    decide(mode)       "show" (the kernel did it: only show the state) or "toggle" (do it here).
                       MODE is the `airplane_key` setting: auto (decide by kernel_handles()),
                       toggle, show
    state()            True on / False off / None: no radios at all (a desktop without Wi-Fi or
                       Bluetooth: the key then changes nothing)
    settle(before)     after a key the kernel handles: wait up to SETTLE_S for the state to move
                       away from BEFORE (the kernel's work may be a few ms late), return the state
    set_mode(on)       nfua_common.airplane.set_mode (saves the radios, rfkill + NetworkManager)

Stand-ins for tests: NFUA_OSD_SYSFS (a fake /sys with class/rfkill), NFUA_OSD_INPUT_HANDLERS (a fake
/proc/bus/input/handlers); the library's own NFUA_SYSROOT works as well."""

import os
import time

import wire  # noqa: F401  (puts nfua_common on the path)
import nfua_common
nfua_common.require(1, "0.2.37")    # airplane.kernel_handles_key (this file's own copy until Wave C)

SETTLE_S = 0.15
MODES = ("auto", "toggle", "show")


def sysfs():
    """The /sys folder the radios are read from: NFUA_OSD_SYSFS, else the library's default."""
    return os.environ.get("NFUA_OSD_SYSFS") or None


def kernel_handles(path=None):
    """True when the kernel's rfkill input handler is registered (it toggles the radios on
    KEY_RFKILL by itself): nfua_common.airplane.kernel_handles_key on PATH, else
    NFUA_OSD_INPUT_HANDLERS, else the library's /proc/bus/input/handlers (under $NFUA_SYSROOT)."""
    from nfua_common import airplane
    return airplane.kernel_handles_key(path or os.environ.get("NFUA_OSD_INPUT_HANDLERS") or None)


def decide(mode="auto"):
    if mode == "toggle":
        return "toggle"
    if mode == "show":
        return "show"
    return "show" if kernel_handles() else "toggle"


def radios():
    from nfua_common import airplane
    return airplane.radios(sysfs())


def state():
    """True / False / None (no radios). NetworkManager's switches are NOT asked: without kernel
    radios there is nothing for the key to switch (a desktop stays as it is)."""
    from nfua_common import airplane
    return airplane.state(sysfs())


def settle(before, seconds=SETTLE_S, step=0.03):
    end = time.monotonic() + seconds
    now = state()
    while now == before and time.monotonic() < end:
        time.sleep(step)
        now = state()
    return now


def set_mode(on):
    from nfua_common import airplane
    kw = {"sysfs": sysfs()} if sysfs() else {}
    return airplane.set_mode(bool(on), **kw)
