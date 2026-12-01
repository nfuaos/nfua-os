"""Wave B2 X5: the Sound dialog (every tab) and the Properties dialogs (playback, recording: every tab,
Balance open) fit a 1366x768 screen at 100 % (40 px taskbar taken off: work area 1366x728). Private
hidden 1366x768 screen (nfua_hidden --screen 1366x768), pactl / parec / paplay stand-ins only; never
:0, never the real sound server."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

W0 = os.environ["W"]
FAKE = os.path.join(W0, "fake-fit")
BIN = subprocess.run([sys.executable, os.path.join(HERE, "tests", "fakepactl.py"), "install", FAKE],
                     stdout=subprocess.PIPE, check=True).stdout.decode().strip()
os.environ["W"] = FAKE
os.environ["NFUA_SOUND_SANDBOX"] = FAKE
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["PULSE_SERVER"] = "unix:/nonexistent/nfua-sound-test"
os.environ["NFUA_SOUND_SERVER"] = os.path.join(W0, "sound-fit.sock")

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-sound")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402

t = Checks("fit")
WORK_W, WORK_H = 1366, 728
USB_OUT = "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo"
ONB_IN = "alsa_input.pci-0000_2d_00.4.analog-stereo"


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, ms=5000):
    for _ in range(ms // 40):
        if cond():
            return True
        spin(40)
    return cond()


def fits(w, name):
    spin(150)
    fg = w.frameGeometry()
    mh = w.minimumSizeHint()
    t.ok(fg.width() <= WORK_W and fg.height() <= WORK_H, "%s fits 1366x768 (%dx%d)" % (name, fg.width(), fg.height()))
    t.ok(mh.width() <= WORK_W and mh.height() <= WORK_H,
         "%s: its smallest size fits too (%dx%d)" % (name, mh.width(), mh.height()))


def main():
    qa, dlg = app.build(1.0)
    dlg.show()
    dlg.start()
    scr = QApplication.primaryScreen().geometry()
    t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366x768")
    t.ok(until(lambda: dlg.snap is not None), "the devices are read")
    for name in app.TABS:
        dlg.show_tab(name)
        fits(dlg, "Sound dialog, tab %s" % name)
    for key in (USB_OUT, ONB_IN):
        pd = dlg.open_props(key)
        t.ok(pd is not None and until(lambda: pd.isVisible()), "Properties of %s open" % key.split(".")[-1])
        for i in range(pd.tabs.count()):
            if pd.tabs.isTabVisible(i):
                pd.tabs.setCurrentIndex(i)
                if pd.tabs.tabText(i) == "Levels":
                    pd.open_balance()
                fits(pd, "Properties (%s), tab %s" % (key.split(".")[-1], pd.tabs.tabText(i)))
        pd.reject()
    dlg.close()


t.section(main)
rc = t.finish()
os.environ["NFUA_COMMON_LEAVE"] = os.environ.get("NFUA_COMMON_LEAVE", "")
from nfua_common.qt import leave   # noqa: E402
leave.leave(rc)
