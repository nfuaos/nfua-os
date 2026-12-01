"""The driver manager in the window, on a private hidden screen with the fake machine and the
stand-in driver tools: View > Drivers (display adapter, choices, used before, variable refresh,
other device, firmware, how changes are made), the hold while restore points are missing, Apply
Changes with the red confirmation and the recovery note, the progress of an App Installer job,
Roll Back, Update Firmware, the Driver tab's Update Driver / Roll Back Driver, the
Action menu, the Claude gate; screenshots of each for the look sheet.

    drivers_gui_test.py dark|light"""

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

import drvstandin as sx  # noqa: E402
import fixture  # noqa: E402
import wire   # noqa: E402,F401  (finds the library)

W = os.environ["W"]
R = fixture.build(os.path.join(W, "root-drv-" + MODE))
RD = sx.build(os.path.join(W, "drv-" + MODE), delay=0.05)
EVENTS = os.path.join(W, "udev-events-drv")
open(EVENTS, "w").close()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
os.environ.update({"NFUA_DEVMGR_ROOT": R, "NFUA_DEVMGR_MONITOR": "tail -n 0 -F %s" % EVENTS,
                   "NFUA_DEVMGR_SERVER": os.path.join(W, "devmgr-drv.sock"),
                   "NFUA_DEVMGR_NO_MESSAGES": "1", "NFUA_SHELL_THEME": MODE})
os.environ.update(sx.env(RD))

from nfua_common import paths, scale   # noqa: E402
os.environ["NFUA_STANDIN_NOTE"] = os.path.join(paths.data_dir("devmgr"), "driver-recovery.txt")
scale.qt_scaling_off(wire.APP)
from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app      # noqa: E402
import drvjob   # noqa: E402
import drvui    # noqa: E402
import look     # noqa: E402

t = Checks("drivers-gui-" + MODE)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
GPU = sx.GPU_ID
SATA_DISK = "/devices/pci0000:00/0000:00:03.0/ata1/host0/target0:0:0/0:0:0:0/block/sda"
NET = "/devices/pci0000:00/0000:00:05.0"


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


def shot(widget, name):
    spin(200)
    t.ok(widget.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE))), "screenshot %s-%s" % (name, MODE))


qa, win = app.build()
win.load_now()
win.resize(win.look.px(720), win.look.px(760))
win.show()
t.ok(until(lambda: win.isVisible() and win.scan is not None), "window up")
ui, m = win.drivers_ui, win.drivers


def ready():
    return m.st is not None and m.fw is not None and ui.installer is not None and ui.restore is not None


def page_ready():
    return ready() and win.drivers_page is not None and win.drivers_page.boxes


# ------------------------------------------------------------------ the Drivers view
x = win.actions["view_drivers"]
t.ok(x.isCheckable() and x.text() == "D&rivers", "View > Drivers")
x.trigger()
t.eq(win.view, "drivers", "the view switched")
t.ok(until(page_ready, 15), "the lists arrived from the stand-ins")
win.drivers_page.fill()
pg = win.drivers_page
t.ok(win.stack.currentWidget() is pg, "the Drivers page is shown instead of the tree")
t.ok(not win.actions["update"].isVisible(), "device buttons hidden in the Drivers view")
box = pg.boxes[0]
t.eq(box.objectName(), "drv-display", "first box: the display adapter")
t.eq(box.values["Driver in use"], "NVIDIA driver 590 (open kernel modules)", "driver in use")
t.eq(box.values["Kernel modules"], "Open source (MIT / GPL)", "open kernel modules")
t.ok("570" in box.values["Used before"] and "2026-11-02" in box.values["Used before"], "used before: 570 with its date")
t.ok(box.values["Variable refresh"].startswith("Off from the first frame"), "variable refresh off (X file)")
t.eq(len(box.radios), 6, "six drivers offered")
t.ok(box.radios["nvidia-driver-590-open"].isChecked(), "the one in use is ticked")
t.ok("recommended" in box.radios["nvidia-driver-590-open"].text() and "in use" in box.radios["nvidia-driver-590-open"].text(),
     "tags: in use, recommended")
t.ok(not box.apply.isEnabled() and not box.revert.isEnabled(), "Apply / Revert need another pick")
t.ok(not box.rollback.isEnabled() and "wait for restore points" in box.rollback.toolTip(),
     "no restore points: Roll Back held with the reason", box.rollback.toolTip())
t.eq(len(pg.boxes), 2, "the Wi-Fi card has its own box")
t.ok(pg.fw_table is not None and pg.fw_table.topLevelItemCount() == 3, "firmware table: three devices")
t.ok("App Installer" in pg.body.findChildren(QLabel)[-4].text() or
     any("App Installer" in lab.text() for lab in pg.body.findChildren(QLabel)), "how changes are made")
box.radios["nvidia-driver-600-open"].setChecked(True)
spin(60)
t.ok(not box.apply.isEnabled() and box.revert.isEnabled() and "wait for restore points" in box.apply.toolTip(),
     "no restore points: Apply held with the reason", box.apply.toolTip())
n = len(ui.history)
ui.ask_switch(GPU, "nvidia-driver-600-open")
t.ok(len(ui.history) == n + 1 and ui.history[-1][1] == "refused" and ui.dialog is None, "held: asking is refused")
shot(win, "drivers-held")

# ------------------------------------------------------------------ restore points on: Apply Changes
sx.configure(RD, restore=True)
ui.installer = ui.restore = None
ui._probe()
t.ok(until(lambda: ui.restore is not None and ui.restore["enabled"] and win.drivers_page.boxes, 5),
     "restore points on (stand-in); the page refills")
pg = win.drivers_page
box = pg.boxes[0]
t.ok(box.rollback.isEnabled() and "570" in box.rollback.toolTip(), "Roll Back offered (570)", box.rollback.toolTip())
box.radios["nvidia-driver-600-open"].setChecked(True)
spin(60)
t.ok(box.apply.isEnabled() and box.revert.isEnabled(), "another driver picked: Apply / Revert on")
shot(win, "drivers-view")
box.apply.click()
t.ok(until(lambda: ui.dialog is not None and ui.dialog.isVisible(), 3), "the confirmation opens")
cf = ui.dialog
t.eq(cf.windowTitle(), "Change Driver", "title")
t.ok("NVIDIA driver 590 (open kernel modules)  ->  NVIDIA driver 600 (open kernel modules)" in cf.text.text(),
     "from -> to")
reds = [lab for lab in cf.red if lab.objectName() == "warn-red"]
t.ok(any("screen runs on this driver" in lab.text() for lab in reds), "red: the screen")
t.ok(any(lab.objectName() == "restore" and "restore point is made first" in lab.text()
         for lab in cf.findChildren(QLabel)), "says App Installer makes a restore point first")
t.ok(look.C["warn_red"] in reds[0].styleSheet(), "the lines are red (%s)" % look.C["warn_red"])
t.ok(cf.note_box is not None and "sudo apt-get install nvidia-driver-590-open" in cf.note_box.toPlainText(),
     "the recovery note is shown")
t.ok(cf.no.isDefault() and cf.yes.isEnabled(), "Cancel is the default")
shot(cf, "drivers-confirm")
sx.clear_calls(RD)
cf.yes.click()
t.ok(until(lambda: ui.progress is not None and ui.progress.isVisible(), 3), "progress window")
t.ok(until(lambda: ui.history and ui.history[-1][0] == "driver", 15), "the job ended")
t.eq(ui.history[-1][1], "done", "the job is done")
pk = [c for c in sx.calls(RD, "nfua-install") if c["argv"][:1] == ["--packages"]]
t.ok(len(pk) == 1 and pk[0]["note_exists"], "one App Installer job; the note was saved before it")
t.ok("--restore-type" in pk[0]["argv"], "App Installer is asked for the restore point")
t.ok(ui.progress.close_b.isEnabled() and ui.progress.bar.value() == 100, "progress: 100 %, Close on")
t.ok("Installed (stand-in)." in ui.progress.label.text(), "App Installer's last message shown")
shot(ui.progress, "drivers-progress")
ui.progress.close_b.click()
t.ok(until(page_ready, 10), "the lists are read again after the change")

# ------------------------------------------------------------------ Roll Back
pg = win.drivers_page
pg.fill()
box = pg.boxes[0]
box.rollback.click()
t.ok(until(lambda: ui.dialog is not None and ui.dialog.isVisible(), 3), "roll back confirmation")
cf = ui.dialog
t.eq(cf.windowTitle(), "Roll Back Driver", "title: Roll Back Driver")
t.ok(cf.yes.isEnabled() and cf.no.isDefault(), "Roll Back: Cancel default")
t.ok("NVIDIA driver 570" in cf.text.text(), "to 570")
shot(cf, "drivers-rollback")
cf.no.click()
spin(100)
log = open(os.path.join(paths.data_dir("devmgr"), "changes.log")).read()
t.ok("\tcancelled" in log.splitlines()[-1], "Cancel is logged")

# ------------------------------------------------------------------ firmware
it = next(pg.fw_table.topLevelItem(i) for i in range(3) if pg.fw_table.topLevelItem(i).text(0).startswith("Boot"))
pg.fw_table.setCurrentItem(it)
spin(60)
t.ok(pg.fw_button.isEnabled(), "Update Firmware on for the boot list")
pg.fw_button.click()
t.ok(until(lambda: ui.dialog is not None and ui.dialog.isVisible(), 3), "firmware confirmation")
cf = ui.dialog
t.ok(cf.windowTitle() == "Update Firmware" and any("trusts at start-up" in lab.text() for lab in cf.red),
     "firmware: red line about boot signatures")
t.ok(cf.no.isDefault() and cf.note_box is None, "firmware: Cancel default, no recovery note")
shot(cf, "firmware-confirm")
cf.no.click()
spin(60)
cpu = next(pg.fw_table.topLevelItem(i) for i in range(3) if pg.fw_table.topLevelItem(i).text(0).startswith("Test CPU"))
pg.fw_table.setCurrentItem(cpu)
spin(40)
t.ok(not pg.fw_button.isEnabled(), "no update waiting: Update Firmware greyed")

# ------------------------------------------------------------------ the gate
os.environ["CLAUDECODE"] = "1"
box.radios["nvidia-driver-590"].setChecked(True)
spin(40)
t.ok(not box.apply.isEnabled() and box.apply.toolTip() == drvjob.AGENT_GATE, "automation session: Apply greyed + reason")
n = len(ui.history)
ui.ask_switch(GPU, "nvidia-driver-590")
t.ok(len(ui.history) == n + 1 and ui.history[-1][1] == "refused" and ui.dialog is None, "Claude session: refused, no dialog")
os.environ.pop("CLAUDECODE")
box.reset()

# ------------------------------------------------------------------ the tree, the Action menu, the Driver tab
win.set_view("type")
t.ok(win.stack.currentWidget() is win.tree, "back to the tree")
win.select_device(GPU)
spin(80)
u = win.actions["update"]
t.ok(u.isVisible() and u.isEnabled(), "Action > Update driver on for the GPU", u.toolTip())
dlg = win.open_properties(GPU)
t.ok(until(lambda: dlg.isVisible()), "GPU Properties")
dlg.tabs.setCurrentIndex(1)
dlg.sync_driver_buttons()
t.ok(dlg.update_button.isEnabled() and dlg.rollback_button.isEnabled(), "Driver tab: Update / Roll Back on")
t.ok("570" in dlg.rollback_button.toolTip(), "Roll Back's tooltip names 570")
shot(dlg, "driver-tab")
dlg.update_button.click()
t.ok(until(lambda: getattr(win, "update_dialog", None) is not None and win.update_dialog.isVisible(), 3),
     "Update Drivers dialog")
ud = win.update_dialog
t.ok(ud.choices is not None and len(ud.choices.radios) == 6 and ud.fw_button is None, "GPU: choices, no firmware")
shot(ud, "update-driver")
ud.close()
dlg.rollback_button.click()
t.ok(until(lambda: ui.dialog is not None and ui.dialog.isVisible(), 3), "Roll Back from the Driver tab")
ui.dialog.no.click()
spin(60)
dlg.close()

dsk = win.scan.devices.get(SATA_DISK)
t.ok(dsk is not None, "the fixture's SATA disk")
win.select_device(SATA_DISK)
spin(60)
t.ok(u.isEnabled(), "Update driver on for the disk (firmware waiting)")
ud = win.update_driver(dsk)
spin(100)
t.ok(ud.choices is None and ud.fw_button is not None and ud.fw_button.isEnabled(), "disk: firmware only, Update on")
shot(ud, "update-firmware")
ud.close()
win.select_device(NET)
spin(60)
t.ok(not u.isEnabled() and "No other driver" in u.toolTip(), "network card: nothing offered", u.toolTip())
ud = win.update_driver(win.scan.devices[NET])
spin(80)
t.ok(any(lab.objectName() == "update-none" for lab in ud.findChildren(QLabel)), "the dialog says nothing is offered")
ud.close()

st = win.status()["drivers"]
t.ok(st["read"] and st["firmware_read"] and st["display"] == "nvidia-driver-590-open" and st["gate"] is None,
     "status: drivers read", st)
win.set_view("drivers")
win.close()
spin(50)
from nfua_common import config   # noqa: E402
t.eq(config.read(app.state_file()).get("view"), "drivers", "the view is remembered")
from nfua_common.qt import leave   # noqa: E402
leave.leave(t.finish())
