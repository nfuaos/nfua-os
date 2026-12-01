#!/usr/bin/env python3
"""Accounts > Sign-in options > Fingerprint on a private screen: a PRIVATE system bus (own dbus-daemon, socket and
service folder in the sandbox) where a stand-in fprintd (tests/fakefprint.py) is bus-activated like the real one, a
fake sysfs / udev hwdb / PAM tree under $W. Never the real fprintd, the real system bus, PAM or a real polkit prompt.

Checks: no fprintd = rows hidden; fprintd installed but no known reader attached = hidden AND fprintd not started;
no reader list on the system = fprintd asked; no reader = hidden; a reader = shown; enroll (stages, done), refused,
cancelled; remove one finger, the old service without DeleteEnrolledFinger, remove all; a Claude session only reads."""
import json
import os
import signal
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.hook(W, "nfua-lockscreen", {"idle_minutes": 0, "signin_idle_seconds": 60}, command="nfua-lockscreen",
              extra={"installed": "2026-11-16"})
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
FR = W + "/fproot"
os.environ["NFUA_SETTINGS_ROOT"] = FR
HWDB = FR + "/usr/lib/udev/hwdb.d/60-autosuspend-libfprint-2.hwdb"
fixtures.w(HWDB, "# Supported by libfprint driver standin\nusb:v1234p9999*\n ID_AUTOSUSPEND=1\n ID_PERSIST=0\n")
fixtures.w(FR + "/sys/bus/usb/devices/1-2/idVendor", "1234\n")            # a keyboard: not a reader
fixtures.w(FR + "/sys/bus/usb/devices/1-2/idProduct", "0001\n")
fixtures.w(FR + "/etc/pam.d/common-auth", "auth [success=1 default=ignore] pam_unix.so nullok\n"
           "# auth sufficient pam_fprintd.so   (commented out: not in use)\nauth requisite pam_deny.so\n")
SVC = W + "/fp-services"
os.makedirs(SVC, exist_ok=True)
sock = W + "/fp-sysbus.sock"
conf = W + "/fp-bus.conf"
fixtures.w(conf, """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>nfua-settings-fprint-test</type><listen>unix:path=%s</listen><auth>EXTERNAL</auth>
<servicedir>%s</servicedir>
<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*"/><allow receive_sender="*"/>
</policy></busconfig>
""" % (sock, SVC))
bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile", "--print-address=1"],
                       stdout=subprocess.PIPE, text=True)
addr = bus.stdout.readline().strip()
assert W in addr, addr
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
STATE = W + "/fprint.json"
STARTED = W + "/fprint-started"

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def st(**kw):
    s = {}
    if os.path.exists(STATE):
        s = json.load(open(STATE))
    s.update(kw)
    json.dump(s, open(STATE, "w"))
    return s


def fingers():
    return json.load(open(STATE)).get("fingers", [])


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return [c[len("fprint "):] for c in f.read().splitlines() if c.startswith("fprint ")]
    except FileNotFoundError:
        return []


import fingerprint as fp  # noqa: E402
import sysdbus  # noqa: E402


def reload_bus():
    sysdbus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig")


def started():
    return os.path.exists(STARTED)


try:
    check("everything is the sandbox's: the system bus and the sysfs / hwdb / PAM tree", W in sysdbus.bus().get_unique_name()
          or W in os.environ["DBUS_SYSTEM_BUS_ADDRESS"])
    check("no fingerprint service on the bus: hidden", fp.shown(fresh=True) is False)
    st(readers=1, fingers=[])
    fixtures.w(SVC + "/net.reactivated.Fprint.service", "[D-BUS Service]\nName=net.reactivated.Fprint\nExec=%s %s\n"
               % (sys.executable, os.path.join(HERE, "fakefprint.py")))
    reload_bus()
    check("the service can be started (activatable) and libfprint's reader list is there", fp._names(sysdbus.bus()) ==
          (True, False) and fp.known_reader_attached() is False)
    check("installed, but no known reader attached (this PC's case): hidden, and the service was NOT started",
          fp.shown(fresh=True) is False and not started() and calls() == [])
    os.rename(HWDB, HWDB + ".away")
    st(readers=0)
    check("no reader list on the system: the service itself is asked (started); it has no reader: hidden",
          fp.known_reader_attached() is None and fp.shown(fresh=True) is False and started() and calls() == ["GetDevices"],
          str(calls()))
    os.rename(HWDB + ".away", HWDB)
    fixtures.w(FR + "/sys/bus/usb/devices/1-3/idVendor", "1234\n")
    fixtures.w(FR + "/sys/bus/usb/devices/1-3/idProduct", "9999\n")
    st(readers=1)
    check("a known reader on USB and the service reports it: shown", fp.known_reader_attached() is True
          and fp.shown(fresh=True) is True)
    check("the PAM line says honestly that sign-in does not use it here (a commented line does not count)",
          fp.pam_state() is False and "on this computer they are not" in fp.pam_line())

    from PyQt6.QtTest import QTest  # noqa: E402
    from PyQt6.QtWidgets import QApplication  # noqa: E402
    import app as appmod  # noqa: E402
    import fingerprintpage  # noqa: E402
    import pages  # noqa: E402
    from nfua_common.qt import leave  # noqa: E402
    qapp = appmod.make_app()
    win = appmod.SettingsWindow(pages.registry())
    win.resize(1130, 1100)
    win.show()
    QTest.qWaitForWindowExposed(win)

    def wait_done(w, ms=8000):
        got = []
        w.done.connect(lambda: got.append(1))
        t = 0
        while not got and t < ms:
            QTest.qWait(50)
            t += 50
        return bool(got)

    FP_KEYS = ("signin.fingerprint.header", "signin.fingerprint", "signin.fingerprint.pam")
    check("Sign-in options opens", win.open_page("signin") and win.current.id == "signin")
    QTest.qWait(300)
    check("with a reader: the fingerprint rows are shown", all(not win.widget_for(k).isHidden() for k in FP_KEYS))
    w = win.widget_for("signin.fingerprint").control
    check("reader name, nothing enrolled, Add offered, Remove all not shown", "Stand-in reader" in w.readerline.text()
          and w.add.isEnabled() and w.finger.currentData() == "right-index-finger" and not w.remove_all.isVisible())
    win.grab().save(os.path.join(ROOT, "shots", "signin-fingerprint-dark.png"))
    n = len(calls())
    w.add.click()
    check("enroll: stages, then 'Fingerprint added.'", wait_done(w) and "Fingerprint added." in w.message.text()
          and fingers() == ["right-index-finger"], w.message.text() + str(calls()[n:]))
    seq = [c.split()[0] for c in calls()[n:] if not c.startswith("ListEnrolledFingers") and not c.startswith("GetDevices")
           and not c.startswith("GetDefaultDevice")]
    check("... through fprintd: Claim, EnrollStart, 3 statuses, EnrollStop, Release", seq == [
        "Claim", "EnrollStart", "EnrollStatus", "EnrollStatus", "EnrollStatus", "EnrollStop", "Release"], str(seq))
    check("... the list shows it with Remove; that finger is no longer offered", "right-index-finger" in w.rows
          and w.finger.findData("right-index-finger") < 0 and w.remove_all.isVisible())
    win.grab().save(os.path.join(ROOT, "shots", "signin-fingerprint-enrolled-dark.png"))
    st(deny=True)
    n = len(calls())
    w.add.click()
    check("polkit says no: said plainly, nothing added, the reader released", wait_done(w) and "Not allowed" in
          w.message.text() and fingers() == ["right-index-finger"] and calls()[n:][:3] == ["Claim", "EnrollStart left-index-finger", "Release"]
          and not w.claimed, w.message.text() + str(calls()[n:]))
    st(deny=False, interval=3000)
    n = len(calls())
    w.add.click()
    QTest.qWait(400)
    check("while enrolling: the prompt names the finger and the stage, Cancel shown", "left index finger" in
          w.progress.text() and "(1 of 3)" in w.progress.text() and w.cancel.isVisible() and not w.add.isEnabled(),
          w.progress.text())
    w.cancel.click()
    check("Cancel: EnrollStop, Release, nothing added", wait_done(w) and "Cancelled" in w.message.text()
          and "EnrollStop" in calls()[n:] and calls()[n:][-1].startswith(("Release", "ListEnrolledFingers"))
          and "Release" in calls()[n:] and fingers() == ["right-index-finger"], str(calls()[n:]))
    st(interval=80)
    n = len(calls())
    w.rows["right-index-finger"].click()
    check("Remove one finger: DeleteEnrolledFinger, then released", wait_done(w) and fingers() == []
          and "DeleteEnrolledFinger right-index-finger" in calls()[n:] and "Release" in calls()[n:]
          and "Right index finger removed." in w.message.text(), w.message.text())
    st(fingers=["left-thumb", "right-thumb"], old=True)
    w.fill()
    w.rows["left-thumb"].click()
    check("an older service without DeleteEnrolledFinger: said so, nothing removed", wait_done(w)
          and "only remove all" in w.message.text() and fingers() == ["left-thumb", "right-thumb"], w.message.text())
    n = len(calls())
    w.remove_all.click()
    check("Remove all: DeleteEnrolledFingers2", wait_done(w) and fingers() == [] and "DeleteEnrolledFingers2" in calls()[n:]
          and "All fingerprints removed." in w.message.text(), w.message.text())
    # ---- leaving the page gives the reader back (G8): mid-enrollment, and with the Claim still on its way
    def reader_free():
        """A Claim from another connection works (then released): nobody holds the stand-in reader."""
        from gi.repository import Gio, GLib  # noqa: E402
        c = sysdbus.bus()
        try:
            c.call_sync(fp.NAME, "/net/reactivated/Fprint/Device/0", fp.DIFACE, "Claim", GLib.Variant("(s)", ("",)),
                        None, Gio.DBusCallFlags.NONE, 5000, None)
        except Exception as e:                                   # noqa: BLE001
            return str(e)
        c.call_sync(fp.NAME, "/net/reactivated/Fprint/Device/0", fp.DIFACE, "Release", None, None,
                    Gio.DBusCallFlags.NONE, 5000, None)
        return True

    st(interval=3000, fingers=[], old=False)
    w.fill()
    n = len(calls())
    w.add.click()
    for _ in range(60):
        QTest.qWait(50)
        if "EnrollStart left-index-finger" in calls()[n:] or any(c.startswith("EnrollStart") for c in calls()[n:]):
            break
    check("leave mid-enrollment: the enrollment is running first", w.enrolling is not None and w.sub is not None
          and any(c.startswith("EnrollStart") for c in calls()[n:]), str(calls()[n:]))
    win.open_page("yourinfo")
    QTest.qWait(600)
    after = calls()[n:]
    check("... leaving the page stops it and releases the reader (EnrollStop, then Release), no crash",
          "EnrollStop" in after and "Release" in after and after.index("EnrollStop") < len(after) - 1 - after[::-1].index("Release")
          and win.current.id == "yourinfo", str(after))
    check("... the reader is free for others at once", reader_free() is True, str(reader_free()))
    st(interval=80)
    QTest.qWait(300)
    check("... no enrollment status reached the gone page, nothing was enrolled", fingers() == [])
    win.open_page("signin")
    QTest.qWait(300)
    w = win.widget_for("signin.fingerprint").control
    n = len(calls())
    w.add.click()                                    # Claim sent; the page goes before its answer is handled
    win.open_page("yourinfo")
    QTest.qWait(600)
    after = calls()[n:]
    check("leave with the Claim on its way: released when the answer comes, nothing enrolled", "Claim" in after
          and after[-1] == "Release" and fingers() == [] and reader_free() is True, str(after))
    win.open_page("signin")
    QTest.qWait(300)
    w = win.widget_for("signin.fingerprint").control
    # ---- a Claude session only reads
    calls_env = os.environ.pop("NFUA_SETTINGS_CALLS")
    os.environ["CLAUDE_TEST_MARK"] = "1"
    try:
        w2 = fingerprintpage.FingerprintWidget(win)
        check("from an automation session: shown, but every button greyed with the reason", w2.reader is not None
              and not w2.add.isEnabled() and "automation session" in w2.progress.text(), w2.progress.text())
        w2.deleteLater()
    finally:
        del os.environ["CLAUDE_TEST_MARK"]
        os.environ["NFUA_SETTINGS_CALLS"] = calls_env
    # ---- no reader: the page as before
    st(readers=0)
    fp._cache["t"] = 0
    win.open_page("yourinfo")
    QTest.qWait(100)
    win.open_page("signin")
    QTest.qWait(300)
    check("no reader: every fingerprint row hidden (the page as before)", all(win.widget_for(k).isHidden() for k in FP_KEYS)
          and not win.widget_for("signin.auto").isHidden())
    win.close()
finally:
    try:
        for line in open(STARTED).read().split():
            pid = int(line)
            try:
                with open("/proc/%d/cmdline" % pid, "rb") as f:
                    mine = b"fakefprint.py" in f.read()
            except OSError:
                mine = False
            if mine:
                os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    bus.terminate()
    try:
        bus.wait(5)
    except subprocess.TimeoutExpired:
        bus.kill()
print("fingerprint: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
try:
    QTest.qWait(150)
    leave.leave(1 if fails else 0, threads=appmod.page_workers())
except NameError:
    sys.exit(1 if fails else 0)
