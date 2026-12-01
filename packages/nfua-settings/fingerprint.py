"""Accounts > Sign-in options > Fingerprint (optional): the fingerprint service fprintd on the system bus (no Qt).

    shown()            True only when fprintd is installed (its name is on the system bus or can be started there)
                       AND it reports a reader. fprintd is not started just to ask: while it is not running, a
                       reader must first be on the USB / SPI bus in libfprint's own list of supported readers (the
                       udev hwdb / rules files it ships); without those lists fprintd itself is asked. Cached 5 s.
    reader(conn)       {"path", "name", "stages", "scan"} of the default reader
    enrolled(conn, p)  the finger names enrolled for this account ([] when none)
    pam_state(), pam_line()   whether the system's sign-in rules (PAM) use pam_fprintd (read only)

Enrolling and deleting are the widget's (fingerprintpage.py): Claim(""), EnrollStart / EnrollStop with the
EnrollStatus signal, DeleteEnrolledFinger / DeleteEnrolledFingers2, Release, all with interactive authorization:
polkit comes from fprintd itself (net.reactivated.fprint.device.enroll). Settings never installs fprintd and never
touches PAM. The bus is sysdbus.bus(): a test run reaches only its private bus. NFUA_SETTINGS_ROOT = a fake tree
for /sys, the hwdb / rules files and /etc/pam.d.
"""
import glob
import os
import re
import time

import sysdbus

NAME = "net.reactivated.Fprint"
MANAGER = "/net/reactivated/Fprint/Manager"
MIFACE = "net.reactivated.Fprint.Manager"
DIFACE = "net.reactivated.Fprint.Device"
ERR = "net.reactivated.Fprint.Error."
FINGERS = [("right-index-finger", "Right index finger"), ("left-index-finger", "Left index finger"),
           ("right-thumb", "Right thumb"), ("left-thumb", "Left thumb"),
           ("right-middle-finger", "Right middle finger"), ("left-middle-finger", "Left middle finger"),
           ("right-ring-finger", "Right ring finger"), ("left-ring-finger", "Left ring finger"),
           ("right-little-finger", "Right little finger"), ("left-little-finger", "Left little finger")]
FINGER_NAMES = dict(FINGERS)
HWDB = ("/usr/lib/udev/hwdb.d/60-autosuspend-libfprint-2.hwdb", "/lib/udev/hwdb.d/60-autosuspend-libfprint-2.hwdb",
        "/usr/lib/udev/hwdb.d/60-autosuspend-fingerprint-reader.hwdb",
        "/lib/udev/hwdb.d/60-autosuspend-fingerprint-reader.hwdb")
RULES = ("/usr/lib/udev/rules.d/70-libfprint-2.rules", "/lib/udev/rules.d/70-libfprint-2.rules")
PAM = "/etc/pam.d/common-auth"
ENROLL_WORDS = {
    "enroll-completed": "Fingerprint added.",
    "enroll-failed": "The reader could not read enough of the finger. Nothing was added; try again.",
    "enroll-retry-scan": "That touch was not read: touch the reader again.",
    "enroll-swipe-too-short": "The swipe was too short: swipe again.",
    "enroll-finger-not-centered": "Put your finger in the middle of the reader and touch again.",
    "enroll-remove-and-retry": "Lift your finger and touch the reader again.",
    "enroll-data-full": "The reader's memory is full: remove a fingerprint first.",
    "enroll-duplicate": "This finger is already enrolled (perhaps as another finger or for another account).",
    "enroll-disconnected": "The reader was disconnected. Nothing was added.",
    "enroll-unknown-error": "The reader reported an error. Nothing was added.",
}
ERROR_WORDS = {
    "PermissionDenied": "Not allowed: the password was not given. Nothing was changed.",
    "AlreadyInUse": "The reader is in use by another program. Try again in a moment.",
    "ClaimDevice": "The reader could not be reserved for Settings.",
    "NoEnrolledPrints": "No fingerprints are enrolled.",
    "PrintsNotDeleted": "The fingerprints could not be deleted.",
    "Internal": "The fingerprint service reported an error: %s",
}


def _root():
    return os.environ.get("NFUA_SETTINGS_ROOT", "")


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def known_reader_attached():
    """True / False: is a reader from libfprint's lists on the USB or SPI bus? None: no list on this system."""
    root = _root()
    ids, aliases, lists = set(), set(), False
    for p in HWDB:
        text = _read(root + p)
        if text is None:
            continue
        lists = True
        ids |= {(v.lower(), d.lower()) for v, d in re.findall(r"^usb:v([0-9A-Fa-f]{4})p([0-9A-Fa-f]{4})", text, re.M)}
    for p in RULES:
        text = _read(root + p)
        if text is None:
            continue
        lists = True
        aliases |= set(re.findall(r'ENV\{MODALIAS\}=="([^"*]+)"', text))
    if not lists:
        return None
    for d in glob.glob(root + "/sys/bus/usb/devices/*"):
        v, p = (_read(d + "/idVendor") or "").strip().lower(), (_read(d + "/idProduct") or "").strip().lower()
        if (v, p) in ids:
            return True
    for d in glob.glob(root + "/sys/bus/spi/devices/*"):
        if (_read(d + "/modalias") or "").strip() in aliases:
            return True
    return False


def _names(conn):
    owned = sysdbus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                         "(s)", (NAME,), "(b)", timeout=3000, conn=conn)[0]
    if owned:
        return True, True
    act = sysdbus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListActivatableNames",
                       reply="(as)", timeout=3000, conn=conn)[0]
    return NAME in act, False


def devices(conn):
    try:
        return list(sysdbus.call(NAME, MANAGER, MIFACE, "GetDevices", reply="(ao)", timeout=10000, conn=conn)[0])
    except sysdbus.BusError as e:
        if getattr(e, "name", "").endswith("NoSuchDevice"):
            return []
        raise


_cache = {"t": 0.0, "v": False}


def shown(fresh=False):
    if not fresh and time.monotonic() - _cache["t"] < 5:
        return _cache["v"]
    v = False
    try:
        conn = sysdbus.bus()
        installed, running = _names(conn)
        if installed and (running or known_reader_attached() is not False):
            v = bool(devices(conn))
    except sysdbus.BusError:
        v = False
    _cache.update(t=time.monotonic(), v=v)
    return v


def reader(conn):
    try:
        path = sysdbus.call(NAME, MANAGER, MIFACE, "GetDefaultDevice", reply="(o)", timeout=10000, conn=conn)[0]
    except sysdbus.BusError:
        found = devices(conn)
        if not found:
            raise
        path = found[0]
    p = sysdbus.props(NAME, path, DIFACE, conn=conn)
    return {"path": path, "name": p.get("name") or "Fingerprint reader", "stages": int(p.get("num-enroll-stages") or 0),
            "scan": p.get("scan-type") or "press"}


def enrolled(conn, path):
    try:
        return list(sysdbus.call(NAME, path, DIFACE, "ListEnrolledFingers", "(s)", ("",), "(as)", timeout=10000,
                                 conn=conn)[0])
    except sysdbus.BusError as e:
        if getattr(e, "name", "").endswith("NoEnrolledPrints"):
            return []
        raise


def error_words(name, text):
    w = ERROR_WORDS.get((name or "").rsplit(".", 1)[-1])
    if w is None:
        return text
    return w % text if "%s" in w else w


def pam_state():
    """True when the system's shared sign-in rules use pam_fprintd (a line not commented out), else False."""
    text = _read(_root() + PAM) or ""
    return any(ln.split("#", 1)[0].strip() and "pam_fprintd.so" in ln.split("#", 1)[0] for ln in text.splitlines())


def pam_line():
    if pam_state():
        return ("The sign-in rules (PAM, %s) use the fingerprint service: screens that follow them accept an enrolled "
                "finger." % PAM)
    return ("Enrolled fingers are kept by the fingerprint service (fprintd). The sign-in and lock screens use them only "
            "when the system's sign-in rules (PAM) are set up for it, and on this computer they are not (no pam_fprintd "
            "in %s). Settings does not change those rules." % PAM)
