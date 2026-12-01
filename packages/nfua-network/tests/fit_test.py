#!/usr/bin/env python3
"""Wave B2 X5: every window and dialog of Network Settings fits a 1366x768 screen at 100 % (40 px taskbar taken
off: work area 1366x728), nothing cut off. Private hidden 1366x768 screen (nfua_hidden --screen 1366x768 --scale 1)
against the stand-in NetworkManager; never :0."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_network import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

W = os.environ["W"]
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
sys.path.insert(0, HERE)
import fixture  # noqa: E402

S = fixture.Standin.start(os.path.join(W, "fit"), "nm", step_ms=20)
fixture.write_iw(os.path.join(W, "fit", "iw"), fixture.IW_WORLD)
os.environ["NFUA_NETWORK_GSETTINGS"] = "memory"

from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common.qt import accesskeys, mode as qmode, widgets as qw  # noqa: E402
from nfua_network.ui import app as appmod, look  # noqa: E402

with qw.plain_platform_theme():
    qa = appmod.App([sys.argv[0]])
accesskeys.install(qa)
look.use("dark")
qa.setStyleSheet(look.qss())
shell = appmod.Shell(qa)
qa.shell = shell
qa.setPalette(qmode.palette("apps", "dark"))
t = Checks("nfua-network fit")
WORK_W, WORK_H = 1366, 728


def spin(sec=0.2):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.01)


def fits(w, name):
    if w is None:
        t.ok(False, "%s opens" % name)
        return
    w.show()
    spin(0.3)
    fg = w.frameGeometry()
    mh = w.minimumSizeHint()
    t.ok(fg.width() <= WORK_W and fg.height() <= WORK_H, "%s fits 1366x768 (%dx%d)" % (name, fg.width(), fg.height()))
    t.ok(mh.width() <= WORK_W and mh.height() <= WORK_H,
         "%s: its smallest size fits too (%dx%d)" % (name, mh.width(), mh.height()))


def main():
    scr = QApplication.primaryScreen().geometry()
    t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366x768 (100 %)")
    spin(0.5)
    win = shell.open_main("status")
    for key in ("status", "ethernet", "wifi", "airplane", "hotspot", "vpn", "proxy"):
        win.set_page(key)
        fits(win, "Network Settings, page %s" % key)
    aw = shell.open_adapters()
    fits(aw, "Network Connections")
    aw.close()
    fits(shell.open_status("eth0"), "Status of eth0")
    pd = shell.open_properties("Wired connection 1")
    fits(pd, "Properties")
    ip = shell.open_ip("Wired connection 1", 4)
    fits(ip, "Internet Protocol Version 4 Properties")
    from nfua_network.ui.props import AdvancedDialog, ConfigureDialog
    if ip is not None:
        form, _e = ip.collect()
        ad = AdvancedDialog(form, 4, ip)
        fits(ad, "Advanced TCP/IP Settings")
        ad.reject()
        ip.reject()
    if pd is not None:
        ed = getattr(pd, "editor", None) or getattr(pd, "e", None)
        if ed is not None and ed.link_section() is not None:
            cd = ConfigureDialog(ed, pd)
            fits(cd, "Configure (adapter)")
            cd.reject()
        pd.reject()
    fits(shell.open_vpn_import(), "Add a VPN connection")
    files = fixture.write_vpn_files(os.path.join(W, "fit-vpn"))
    for kind in [k for k in ("openvpn", "wireguard") if k in files]:
        dlg = shell.open_vpn_import()
        dlg.file.setText(files[kind])
        dlg._read_file()
        end = time.monotonic() + 6
        while time.monotonic() < end and not dlg.details.isVisible():
            spin(0.1)
        fits(dlg, "Add a VPN connection, %s file read" % kind)
        dlg.reject()
    fits(shell.open_reset(), "Network reset")
    fits(shell.open_known(), "Manage known networks")
    from nfua_network.ui.wifiui import QrDialog
    qd = QrDialog({"ssid": "Library", "security": "WPA", "password": "books-and-more",
                   "hidden": False, "qr": "WIFI:T:WPA;S:Library;P:books-and-more;;"}, win)
    fits(qd, "Wi-Fi QR code")
    qd.reject()
    from nfua_network.ui.mainwin import HotspotDialog
    hd = HotspotDialog(win.pages["hotspot"], "Hotspot", "password123", "")
    fits(hd, "Edit network info (hotspot)")
    hd.reject()
    win.close()


t.section(main)
shell.ctl.stop()
S.stop()
testing.qt_exit(t)            # windows closed while the app stands: no Qt teardown by the interpreter (it crashed)
