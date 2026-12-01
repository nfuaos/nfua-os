"""Offscreen Qt GUI tests for Welcome's NVIDIA PCI driver warning banner (Wave B3b).

Runs under `nfua_offscreen` with a fenced sysroot (`NFUA_WELCOME_SYSROOT`) and stand-ins:
1. NVIDIA `0x10de` with `driver=nvidia`: banner is hidden.
2. NVIDIA `0x10de` with `driver=nouveau`: banner is shown with Secure Boot MOK + Pascal guidance,
   fits cleanly inside the card on 1366x768, `Open Device Manager...` launches `nfua-devmgr --view drivers`,
   and `Driver setup guide...` opens the read-only guide dialog (no `sudo` ever run).
3. NVIDIA `0x10de` unbound (no driver) and `efifb`: banner is shown with guidance.
4. Non-NVIDIA GPU (`0x1002` AMD `amdgpu` / `0x8086` Intel `i915`): banner is hidden.
5. Missing `nfua-devmgr` + automation gate: banner stays visible with guide accessible and no launch.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

from nfua_welcome import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-welcome", model="B", scale="1")
os.environ.setdefault("W", TMP)
testing.require_harness()
import world  # noqa: E402

world.check_harness()
BEFORE = world.fingerprint()
for k in automation.keys():
    del os.environ[k]

from PyQt6.QtCore import QEventLoop, QPoint, QTimer  # noqa: E402
from PyQt6.QtWidgets import QTextEdit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_welcome.ui import app as appmod  # noqa: E402

t = Checks("welcome-gpu-offscreen")


def spin(ms=40):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def new_win():
    app, win = appmod.build(scale_factor=1.0, first_sign_in=False)
    win.resize(1366, 768)
    win.show()
    until(lambda: all(win.ready.values()), 20)
    spin(40)
    return app, win


# ------------------------------------------------------------------ 1. NVIDIA driver=nvidia (hidden)
w_nv_ok = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                             "device": "0x2786", "driver": "nvidia"}]).apply()
world.clear_home_state()
_app, win_ok = new_win()
t.ok(not win_ok.gpu_banner.isVisibleTo(win_ok), "driver=nvidia: GPU warning banner is hidden")
t.eq((win_ok.status()["gpu"]["warning"], win_ok.status()["gpu"]["banner_shown"]), (False, False),
     "driver=nvidia: status reports no warning and banner hidden")
win_ok.close()
w_nv_ok.clean()

# ------------------------------------------------------------------ 2. NVIDIA driver=nouveau (shown + actions)
w_nouv = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                            "device": "0x1c03", "driver": "nouveau"}], secure_boot=True).apply()
world.clear_home_state()
_app, win_nouv = new_win()
t.ok(win_nouv.gpu_banner.isVisibleTo(win_nouv), "driver=nouveau: GPU warning banner is visible")
t.ok(win_nouv.status()["gpu"]["warning"] and win_nouv.status()["gpu"]["banner_shown"],
     "driver=nouveau: status reports warning and banner shown")
body = win_nouv.gpu_banner_body.text()
t.ok("nouveau" in body and "Secure Boot" in body and "MOK" in body and "Pascal" in body,
     "driver=nouveau: banner explains nouveau, Secure Boot MOK, and Pascal closed-module requirement", body)
tl = win_nouv.gpu_banner.mapTo(win_nouv.card, QPoint(0, 0))
t.ok(tl.x() >= 0 and tl.x() + win_nouv.gpu_banner.width() <= win_nouv.card.width()
     and win_nouv.pages.height() >= 200,
     "driver=nouveau: banner fits inside 1366x768 card and leaves >=200px for step pages")
t.ok(win_nouv.gpu_devmgr_btn.isEnabled() and win_nouv.gpu_guide_btn.isEnabled(),
     "driver=nouveau: Open Device Manager and Driver setup guide buttons are enabled")

win_nouv.gpu_devmgr_btn.click()
t.ok(until(lambda: w_nouv.read("devmgr-opened.json") is not None, 10),
     "Open Device Manager launches nfua-devmgr")
t.eq((w_nouv.read("devmgr-opened.json") or {}).get("args"), ["--view", "drivers"],
     "nfua-devmgr opened directly on the Drivers view")
t.eq([c for c in w_nouv.calls() if c["prog"] == "sudo"], [], "no sudo ever invoked")
t.eq(win_nouv.gpu_note.text(), "Device Manager is open.", "gpu_note confirms Device Manager opened")

win_nouv.gpu_guide_btn.click()
spin(40)
dlg = getattr(win_nouv, "gpu_guide_dialog", None)
t.ok(dlg is not None and dlg.isVisible(), "Driver setup guide dialog opens")
gtxt = dlg.findChild(QTextEdit).toPlainText() if dlg is not None else ""
t.ok("Secure Boot" in gtxt and "MOK" in gtxt and "GTX 10-series" in gtxt and "nvidia-driver-535" in gtxt,
     "guide dialog explains Secure Boot MOK and GTX 10-series Pascal closed-module branch")
if dlg is not None:
    dlg.reject()
win_nouv.close()
w_nouv.clean()

# ------------------------------------------------------------------ 3. NVIDIA unbound / efifb (shown)
for drv_val in ("", "efifb"):
    tag = drv_val or "unbound"
    w_drv = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030200",
                               "device": "0x1b80", "driver": drv_val}]).apply()
    world.clear_home_state()
    _app, win_drv = new_win()
    t.ok(win_drv.gpu_banner.isVisibleTo(win_drv), "%s: GPU warning banner is visible" % tag)
    btxt = win_drv.gpu_banner_body.text()
    t.ok((tag in btxt) and "Secure Boot" in btxt and "Pascal" in btxt,
         "%s: banner names %s and Secure Boot + Pascal guidance" % (tag, tag), btxt)
    win_drv.close()
    w_drv.clean()

# ------------------------------------------------------------------ 4. Non-NVIDIA GPU (hidden)
w_amd = world.World(gpus=[
    {"slot": "0000:00:02.0", "vendor": "0x8086", "class": "0x030000", "device": "0x9a49", "driver": "i915"},
    {"slot": "0000:03:00.0", "vendor": "0x1002", "class": "0x030000", "device": "0x73df", "driver": "amdgpu"},
]).apply()
world.clear_home_state()
_app, win_amd = new_win()
t.ok(not win_amd.gpu_banner.isVisibleTo(win_amd), "non-NVIDIA GPU: GPU warning banner is hidden")
t.eq(win_amd.status()["gpu"]["warning"], False, "non-NVIDIA GPU: status reports warning=False")
win_amd.close()
w_amd.clean()

# ------------------------------------------------------------------ 5. Missing nfua-devmgr + automation gate
w_nodm = world.World(programs=["xfconf-query", "setxkbmap"],
                     gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                            "device": "0x1c03", "driver": "nouveau"}]).apply()
world.clear_home_state()
_app, win_nodm = new_win()
t.ok(win_nodm.gpu_banner.isVisibleTo(win_nodm), "missing nfua-devmgr: warning banner still visible")
t.ok(not win_nodm.gpu_devmgr_btn.isEnabled() and win_nodm.gpu_guide_btn.isEnabled(),
     "missing nfua-devmgr: Device Manager button disabled, Driver setup guide stays enabled")
win_nodm.close()
w_nodm.clean()

w_gate = world.World(gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
                            "device": "0x1c03", "driver": "nouveau"}]).apply()
world.clear_home_state()
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
try:
    _app, win_gate = new_win()
    t.ok(win_gate.gpu_banner.isVisibleTo(win_gate), "gate: warning banner visible in preview")
    win_gate.gpu_devmgr_btn.click()
    spin(40)
    t.ok(w_gate.read("devmgr-opened.json") is None and win_gate.gpu_note.isVisibleTo(win_gate),
         "gate: Open Device Manager does not launch under preview gate")
    win_gate.close()
finally:
    os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
    w_gate.clean()

world.clear_home_state()
t.eq(world.fingerprint(), BEFORE, "the real keyboard settings, Studio files and Welcome marker are unchanged")
testing.qt_exit(t)
