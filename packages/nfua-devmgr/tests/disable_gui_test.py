"""Enable / Disable device in the window, on a private hidden screen with the fake machine and the
stand-in helper on a private bus (stand-in polkit and kernel): the action's text, state and reason
per device, the confirmation with this PC's red lines, the typed word, the keep-or-revert
countdown, refusals, the Properties dialog's button, the gate; screenshots of each new dialog.

    disable_gui_test.py dark|light"""

import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"

import busfix   # noqa: E402
import fixture  # noqa: E402
import wire   # noqa: E402,F401  (finds the library)

W = os.environ["W"]
R = fixture.build(os.path.join(W, "root-dis-" + MODE))
EVENTS = os.path.join(W, "udev-events-dis")
open(EVENTS, "w").close()
fx = busfix.start(R)
os.environ.update({"NFUA_DEVMGR_ROOT": R, "NFUA_DEVMGR_MONITOR": "tail -n 0 -F %s" % EVENTS,
                   "NFUA_DEVMGR_SERVER": os.path.join(W, "devmgr-dis.sock"), "NFUA_DEVMGR_BUS_ADDRESS": fx.address,
                   "NFUA_DEVMGR_NO_MESSAGES": "1", "NFUA_SHELL_THEME": MODE})

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)
from PyQt6.QtCore import QEventLoop, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app      # noqa: E402
import devctl   # noqa: E402
import look     # noqa: E402

t = Checks("disable-gui-" + MODE)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
P = "/devices/pci0000:00"
NET, GPU, SATA, COMBO = (P + "/0000:00:05.0", P + "/0000:00:01.0/0000:01:00.0", P + "/0000:00:03.0",
                         P + "/0000:00:02.0/usb1/1-1/1-1.1")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


qa, win = app.build()
win.load_now()
win.show()
t.ok(until(lambda: win.isVisible()), "window up")
ch = win.changer
x = win.actions["disable"]


def dev_of(path):
    exact = [dv for dv in win.scan.devices.values() if dv.devpath == path]
    return exact[0] if exact else next((dv for dv in win.scan.devices.values()
                                        if (dv.devpath or "").startswith(path + "/")), None)


def select(path):
    dv = dev_of(path)
    win.select_device(dv.id)
    spin(60)
    return dv


def last():
    return ch.history[-1] if ch.history else (None, None, None)


def shot(widget, name):
    spin(150)
    t.ok(widget.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE))), "screenshot %s-%s" % (name, MODE))


def s_actions():
    select(NET)
    t.ok(x.isEnabled() and x.text() == "&Disable device", "network card: Disable device on offer")
    t.ok("the internet" in x.toolTip(), "its tooltip warns", x.toolTip())
    select(GPU)
    t.ok(not x.isEnabled() and "drives the screen" in x.toolTip(), "GPU: greyed with the reason", x.toolTip())
    t.ok(x.isVisible() if hasattr(x, "isVisible") else True, "the action stays visible")


def s_disable_net():
    dv = select(NET)
    n = len(ch.history)
    x.trigger()
    t.ok(until(lambda: ch.confirm is not None and ch.confirm.isVisible(), 3), "the confirmation opens")
    cf = ch.confirm
    t.eq(cf.text.text(), devctl.DISABLE_WARNING, "the warning sentence")
    reds = [lab for lab in cf.red if lab.objectName() == "warn-red"]
    t.ok(reds and "the internet, network shares and other computers" in reds[0].text(),
         "red line in general words (no PC-specific names)", reds and reds[0].text())
    t.ok(look.C["warn_red"] in reds[0].styleSheet(), "the line is red (%s)" % look.C["warn_red"])
    t.ok(cf.no.isDefault() and cf.yes.isEnabled(), "No is the default; Yes needs no typed word here")
    t.ok(cf.unmount_net is not None and cf.unmount_net.isChecked() and "/mnt/share/Photos" in cf.unmount_net.text(),
         "offers to unmount the network share first (checked)")
    t.ok("restart" in "".join(lab.text() for lab in cf.findChildren(type(cf.text))), "says it survives a restart")
    shot(cf, "confirm-network")
    import disable   # X3: a share path with & is shown as it is, never as an access key
    odd = disable.ConfirmDialog(win.look, dv, dict(risks=[], typed=False, revert=False,
                                              net_mounts=[{"mp": "/mnt/share/Tom & Jerry", "src": "//nas/x"}]))
    t.ok("/mnt/share/Tom && Jerry" in odd.unmount_net.text(), "a & in a share path is escaped (&&)",
         odd.unmount_net.text())
    odd.deleteLater()
    cf.yes.click()
    t.ok(until(lambda: len(ch.history) > n and ch.working is None), "the change came back")
    t.eq(last()[1], "ok", "disabled", last())
    t.ok("/mnt/share/Photos" not in open(os.path.join(R, "proc/self/mountinfo")).read(),
         "the share was unmounted first (stand-in systemd)")
    t.ok(until(lambda: dev_of(NET) and dev_of(NET).problem and dev_of(NET).problem[0] == 22),
         "the tree shows Code 22 after the rescan")
    select(NET)
    t.ok(x.text() == "&Enable device" and x.isEnabled(), "the action now says Enable device")
    shot(win, "devmgr-disabled")
    dlg = app.find_and_open(win, dv.name)
    t.ok(dlg.startswith("OK") and until(lambda: dv.id in win.dialogs), "Properties opens")
    pd = win.dialogs[dv.id]
    t.eq(pd.disable_button.text(), "En&able Device", "Properties: Enable Device")
    t.ok("Code 22" in pd.status_box.toPlainText(), "Properties: status Code 22")
    n = len(ch.history)
    pd.disable_button.click()
    t.ok(until(lambda: len(ch.history) > n and ch.working is None), "enable from Properties (no warning)")
    t.ok(until(lambda: dev_of(NET) and not dev_of(NET).problem), "working again")
    t.ok(until(lambda: pd.disable_button.text() == "D&isable Device"), "Properties: Disable Device again")
    pd.close()


def s_typed():
    select(SATA)
    x.trigger()
    t.ok(until(lambda: ch.confirm is not None), "SATA: confirmation")
    cf = ch.confirm
    t.ok(cf.typed is not None and not cf.yes.isEnabled(), "Yes waits for the typed word")
    t.ok(any("/run/media/test/Data" in lab.text() for lab in cf.red), "names the mounted disk")
    cf.typed.setText("disabl")
    t.ok(not cf.yes.isEnabled(), "a wrong word keeps Yes greyed")
    cf.typed.setText("disable")
    t.ok(cf.yes.isEnabled(), "the word enables Yes")
    shot(cf, "confirm-sata")
    cf.no.click()
    spin(100)
    t.ok(SATA not in devctl.disabled_now(), "No: nothing disabled")
    # busy: a program holds a file on the disk -> refused, naming it
    import json
    json.dump(["/run/media/test/Data"], open(os.path.join(R, "busy.json"), "w"))
    os.makedirs(os.path.join(R, "proc/4242/fd"), exist_ok=True)
    open(os.path.join(R, "proc/4242/comm"), "w").write("qbittorrent\n")
    if not os.path.lexists(os.path.join(R, "proc/4242/fd/7")):
        os.symlink("/run/media/test/Data/movie.mkv", os.path.join(R, "proc/4242/fd/7"))
    os.environ.pop("NFUA_DEVMGR_NO_MESSAGES")
    try:
        n = len(ch.history)
        select(SATA)
        x.trigger()
        until(lambda: ch.confirm is not None)
        ch.confirm.typed.setText("disable")
        ch.confirm.yes.click()
        t.ok(until(lambda: len(ch.history) > n and ch.working is None), "answer came")
        t.ok(last()[1] == "Blocked" and "in use by qbittorrent (4242)" in last()[2], "busy disk: refused, program named",
             last())
        t.ok(until(lambda: getattr(ch, "box", None) is not None and ch.box.isVisible()), "the refusal is shown")
        shot(ch.box, "refused-in-use")
        ch.box.close()
    finally:
        os.environ["NFUA_DEVMGR_NO_MESSAGES"] = "1"
    t.ok(SATA not in devctl.disabled_now(), "busy: nothing disabled")
    os.unlink(os.path.join(R, "busy.json"))
    n = len(ch.history)
    select(SATA)
    x.trigger()
    until(lambda: ch.confirm is not None)
    ch.confirm.typed.setText("disable")
    ch.confirm.yes.click()
    t.ok(until(lambda: len(ch.history) > n and ch.working is None) and last()[1] == "ok", "not busy: disabled", last())
    t.ok("/run/media/test/Data" not in open(os.path.join(R, "proc/self/mountinfo")).read(), "after unmounting the disk")
    select(SATA)
    x.trigger()
    t.ok(until(lambda: ch.working is None and SATA not in devctl.disabled_now()), "enabled again")


def s_countdown():
    select(COMBO)
    x.trigger()
    t.ok(until(lambda: ch.confirm is not None), "receiver: confirmation")
    cf = ch.confirm
    t.ok(any("seconds" in lab.text() for lab in cf.red), "it explains the countdown")
    shot(cf, "confirm-input")
    cf.yes.click()
    t.ok(until(lambda: ch.keepdlg is not None and ch.keepdlg.isVisible()), "Keep this change? opens")
    kd = ch.keepdlg
    t.ok("enabled again in 15 seconds" in kd.text.text() or "enabled again in 14 seconds" in kd.text.text(),
         "it counts down", kd.text.text())
    shot(kd, "keep-change")
    t.ok(devctl.Client().state()["pending"], "the helper holds the countdown")
    kd.keep.click()
    t.ok(until(lambda: last()[0] and last()[0].startswith("Keep") and last()[1] == "ok"), "kept", last())
    t.ok('KERNEL=="1-1.1"' in open(os.path.join(R, devctl.ds.RULES.lstrip("/"))).read(),
         "kept: the udev rule is written")
    select(COMBO)
    x.trigger()
    t.ok(until(lambda: ch.working is None and COMBO not in devctl.disabled_now()), "enabled again")
    # Revert button
    select(COMBO)
    x.trigger()
    until(lambda: ch.confirm is not None)
    ch.confirm.yes.click()
    t.ok(until(lambda: ch.keepdlg is not None and ch.keepdlg.isVisible()), "countdown again")
    kd = ch.keepdlg
    spin(100)
    # audit E3: Revert is the default AND has the focus, so Enter (or a stray key) never keeps the change
    fw = kd.focusWidget()
    t.ok(fw is kd.revert, "the focus starts on Revert, not Keep change", fw and fw.text())
    t.ok(kd.revert.isDefault() and not kd.keep.isDefault(), "Revert is the default button, Keep change is not")
    kd._tick()                                  # one second later (the text changes): the focus stays
    t.ok(kd.focusWidget() is kd.revert and kd.revert.isDefault(), "after a countdown tick: still Revert")
    QTest.keyClick(fw or kd, Qt.Key.Key_Return)
    t.ok(until(lambda: COMBO not in devctl.disabled_now() and ch.working is None), "Enter = Revert: enabled at once")
    t.ok(not os.path.exists(os.path.join(R, devctl.ds.RULES.lstrip("/"))) or
         'KERNEL=="1-1.1"' not in open(os.path.join(R, devctl.ds.RULES.lstrip("/"))).read(),
         "Enter wrote no udev rule for it")
    # Revert button
    select(COMBO)
    x.trigger()
    until(lambda: ch.confirm is not None)
    ch.confirm.yes.click()
    t.ok(until(lambda: ch.keepdlg is not None and ch.keepdlg.isVisible()), "countdown once more")
    ch.keepdlg.revert.click()
    t.ok(until(lambda: COMBO not in devctl.disabled_now() and ch.working is None), "Revert: enabled at once")


def s_refused():
    fx.polkit(change="no")
    select(NET)
    n = len(ch.history)
    x.trigger()
    until(lambda: ch.confirm is not None)
    ch.confirm.yes.click()
    t.ok(until(lambda: len(ch.history) > n and ch.working is None), "answer came")
    t.eq(last()[1], "NotAuthorized", "polkit no: reported", last())
    fx.polkit(change="yes")
    old = os.environ.pop("NFUA_DEVMGR_BUS_ADDRESS")
    try:
        select(NET)
        win.update_actions()
        t.ok(not x.isEnabled() and "test harness" in x.toolTip(), "without the stand-in: greyed (harness gate)")
        os.environ.pop("NFUA_HIDDEN_DISPLAY", None)
        hd = {k: os.environ.pop(k) for k in ("NFUA_COMMON_RESTART_TEST", "NFUA_NO_BUS", "NFUA_HARNESS") if k in os.environ}
        saved_agent = {k: os.environ.pop(k) for k in list(os.environ)
                       if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
        try:
            for k, v in (("CLAUDE_FAKE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
                os.environ[k] = v
                t.eq(devctl.gate(), devctl.AGENT_GATE, "agent session (%s): read-only" % k)
                os.environ.pop(k)
        finally:
            os.environ.update(saved_agent)
            os.environ.update(hd)
    finally:
        os.environ["NFUA_DEVMGR_BUS_ADDRESS"] = old
    t.eq(win.status()["change_gate"], None, "--status: change_gate")


try:
    for f in (s_actions, s_disable_net, s_typed, s_countdown, s_refused):
        t.section(f, "%s ran to the end" % f.__name__)
finally:
    win.close()
    spin(100)
    fx.stop()
from nfua_common.qt import leave   # noqa: E402
sys.exit(leave.leave(t.finish(), threads=ch.workers))
