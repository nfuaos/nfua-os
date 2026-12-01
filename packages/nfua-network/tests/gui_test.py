#!/usr/bin/env python3
"""The windows on a private hidden screen against the stand-in NetworkManager: pages, Network Connections,
Status, Properties with bad input, the red warning, Keep / Revert / time-out, Wi-Fi with a wrong and a right key,
a hidden network, airplane mode, Diagnose, read-only mode, NetworkManager going away; pictures of every window
in both looks ($NFUA_NETWORK_SHOTS)."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_network import wire  # noqa: E402,F401
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common import testing  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

W = os.environ["W"]
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
sys.path.insert(0, HERE)
import fixture  # noqa: E402

S = fixture.Standin.start(os.path.join(W, "gui"), "nm", step_ms=20)
PROBE = os.path.join(W, "gui", "probe.json")
with open(PROBE, "w") as f:
    json.dump({"ping": {"192.0.2.1": True}, "dns": {"192.0.2.53": True}}, f)
os.environ["NFUA_NETWORK_PROBE"] = PROBE
IW_LOG = fixture.write_iw(os.path.join(W, "gui", "iw"), fixture.IW_WORLD)      # a stand-in iw, never the real one
os.environ["NFUA_NETWORK_NMCONF"] = fixture.write_nmconf(os.path.join(W, "gui", "nmconf"), {
    "etc/NetworkManager/conf.d/default-wifi-powersave-on.conf": "[connection]\nwifi.powersave = 3\n"})
os.environ["NFUA_NETWORK_GSETTINGS"] = "memory"
SHOTS = os.environ.get("NFUA_NETWORK_SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QLabel  # noqa: E402
from nfua_common.qt import accesskeys, mode as qmode, widgets as qw  # noqa: E402
from nfua_network.ui import app as appmod, dialogs, look  # noqa: E402
from nfua_network.ui.props import IpDialog, PropertiesDialog  # noqa: E402

with qw.plain_platform_theme():
    qa = appmod.App([sys.argv[0]])
accesskeys.install(qa)
look.use("dark")
qa.setStyleSheet(look.qss())
shell = appmod.Shell(qa)
qa.shell = shell
qa.setPalette(qmode.palette("apps", "dark"))
ctl = shell.ctl
ctl.keep_seconds = 3
ctl.reset_seconds = 4
t = Checks("nfua-network gui")


def spin(sec=0.2, until=None):
    end = time.time() + sec
    while time.time() < end:
        qa.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return bool(until and until())


def settle():
    ctl.refresh()
    spin(0.15)


RESTYLE = appmod.restyle(qa)


def use_mode(mode):
    qa.setPalette(qmode.palette("apps", mode))
    RESTYLE(None, mode)
    spin(0.1)


def shot(widget, name):
    for mode in ("dark", "light"):
        use_mode(mode)
        widget.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, mode)))
    use_mode("dark")


def top(cls, cond=None):
    for w in qa.topLevelWidgets():
        if isinstance(w, cls) and w.isVisible() and (cond is None or cond(w)):
            return w
    return None


def wait_top(cls, sec=3.0, cond=None):
    spin(sec, lambda: top(cls, cond) is not None)
    return top(cls, cond)


def state():
    return S.state()


def gui_main():
    win = shell.open_main("status")
    spin(0.3)
    p = win.pages["status"]
    t.eq(p.state.text(), "You're connected to the Internet", "Status: connected to the Internet")
    t.ok("Wired connection 1" in p.card.title.text(), "Status: the primary connection is shown", p.card.title.text())
    t.ok("used since" in p.card.sub.text(), "Status: data used is shown")
    t.ok(p.copy_ip_btn.isVisible(), "Status: Copy local IP button is shown")
    p.copy_ip_btn.click()
    t.eq(QApplication.clipboard().text(), "192.0.2.50", "Status: Copy local IP copies primary IP")
    t.ok("192.0.2.50" in p.ip_note.text(), "Status: Copied feedback shown")
    t.ok(not win.banner.isVisible(), "no banner on the stand-in bus (changes allowed)")
    shot(win, "status")
    win.set_page("ethernet")
    spin(0.1)
    e = win.pages["ethernet"]
    t.eq(sorted(e.cards), ["eth0", "eth1"], "Ethernet: one card per wired adapter")
    t.eq(e.cards["eth1"].sub.text(), "Network cable unplugged", "Ethernet: eth1 is unplugged")
    e.show_device("eth0")
    spin(0.1)
    txt = e.props_text.text()
    t.ok("1 Gbps/1 Gbps" in txt and "Duplex:  Full" in txt, "Ethernet: link speed and duplex", txt)
    t.ok("Example Gigabit Adapter" in txt and "02:00:00:00:10:01" in txt, "Ethernet: description and MAC")
    t.ok("IPv4 assignment: Automatic (DHCP)" in e.ip_text.text(), "Ethernet: IP assignment summary")
    shot(win, "ethernet")
    # Wave B2: the metered switch on the unplugged eth1 (a profile, no active connection) really sets it
    e.show_device("eth1")
    spin(0.1)
    t.ok(e.metered.isEnabled(), "Ethernet eth1 (unplugged): the metered switch is offered (it has a profile)")

    def eth1_metered():
        return [pr["connection"].get("metered") for pr in state()["profiles"].values()
                if pr["connection"].get("interface-name") == "eth1" or pr["connection"]["id"] == "Wired connection 2"]
    before = eth1_metered()
    e.metered.click()
    spin(1.5, lambda: 1 in eth1_metered())
    t.ok(1 in eth1_metered(), "... a click sets the profile metered (it did nothing: no active connection)",
         (before, eth1_metered()))
    settle()
    t.ok(e.metered.isChecked(), "... and the switch shows it")
    e.metered.click()
    spin(1.5, lambda: 2 in eth1_metered())
    t.ok(2 in eth1_metered(), "... and off again")
    settle()
    e.show_device(None)
    win.set_page("wifi")
    spin(0.2)
    wl = win.pages["wifi"].list
    t.eq([wl.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(wl.list.count())],
         ["HomeNet", "Library", "CafeOpen", "Corp", "Neighbour", ""], "Wi-Fi: the list, hidden network row last")
    shot(win, "wifi")
    win.set_page("airplane")
    spin(0.1)
    shot(win, "airplane")
    win.set_page("status")


def gui_adapters():
    aw = shell.open_adapters()
    spin(0.2)
    t.eq(aw.tiles.count(), 3, "Network Connections: three tiles (loopback hidden)")
    names = [aw.tiles.item(i).text() for i in range(aw.tiles.count())]
    t.eq(names, ["Wired connection 1", "Wired connection 2", "Wi-Fi"], "tile names: profile names, Wi-Fi when not connected", names)
    aw.select("eth1")
    spin(0.05)
    t.eq(aw.a_disable.text(), "Disable this network device", "eth1: Disable offered")
    t.ok(aw.a_rename.isEnabled(), "eth1: Rename offered (it has a profile)")
    shot(aw, "adapters")
    aw.set_view("details")
    spin(0.05)
    t.eq(aw.details.topLevelItemCount(), 3, "Details view lists the same adapters")
    shot(aw, "adapters-details")
    aw.set_view("tiles")
    aw.v_hidden.setChecked(True)
    spin(0.1)
    t.eq(aw.tiles.count(), 4, "Show hidden adapters adds loopback")
    aw.v_hidden.setChecked(False)
    # disable / enable an unplugged port: no warning, straight through
    aw.select("eth1")
    aw.toggle_enabled()
    spin(1.0, lambda: state()["devices"]["eth1"]["autoconnect"] is False)
    settle()
    t.eq(state()["devices"]["eth1"]["autoconnect"], False, "Disable on eth1 reached NetworkManager")
    aw.select("eth1")
    spin(0.05)
    t.eq(aw.a_disable.text(), "Enable this network device", "eth1 now offers Enable")
    aw.toggle_enabled()
    spin(1.0, lambda: state()["devices"]["eth1"]["autoconnect"] is True)
    t.eq(state()["devices"]["eth1"]["autoconnect"], True, "Enable on eth1")
    # rename inline
    settle()
    aw.select("eth1")
    aw.start_rename()
    spin(0.1)
    it = aw.tiles.currentItem()
    it.setText("Spare port")
    spin(1.0, lambda: any(p["connection"]["id"] == "Spare port" for p in state()["profiles"].values()))
    t.ok(any(p["connection"]["id"] == "Spare port" for p in state()["profiles"].values()), "inline rename renamed the profile")
    settle()
    # Wave B2: F2 starts the same rename (the tiles' own F2 editor dropped the new name); from Details too
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QAbstractItemView
    aw.activateWindow()
    aw.select("eth1")
    spin(0.1)
    t.eq(aw.a_rename.shortcut().toString(), "F2", "Rename has the F2 key")
    t.eq(aw.tiles.editTriggers(), QAbstractItemView.EditTrigger.NoEditTriggers, "the tiles open no editor of their own")
    aw.a_rename.trigger() if aw.a_rename.isEnabled() else None
    spin(0.1)
    t.ok(aw._renaming is not None and aw.tiles.state() == QAbstractItemView.State.EditingState,
         "F2 / Rename: the editor opens through start_rename (old name remembered)")
    it = aw.tiles.currentItem()
    it.setText("Spare port 2")
    spin(1.0, lambda: any(p["connection"]["id"] == "Spare port 2" for p in state()["profiles"].values()))
    t.ok(any(p["connection"]["id"] == "Spare port 2" for p in state()["profiles"].values()), "... and the new name is kept")
    settle()
    QTest.keyClick(aw.tiles, Qt.Key.Key_Escape)
    aw.set_view("details")
    aw.select("eth1")
    spin(0.1)
    QTest.keyClick(aw.details, Qt.Key.Key_F2)
    spin(0.2)
    t.ok(aw.view() == "tiles" and aw._renaming is not None, "F2 in Details: Rename opens on the tile", (aw.view(), aw._renaming))
    t.eq(shell.setting("adapters_view", "tiles"), "details", "... without changing the saved view")
    QTest.keyClick(aw.tiles.focusWidget() or aw.tiles, Qt.Key.Key_Escape)
    spin(0.3)
    aw.set_view("tiles")
    settle()
    # disabling the adapter in use: red warning, then the countdown, Revert brings it back
    aw.select("eth0")
    aw.toggle_enabled()
    w = wait_top(dialogs.Warning)
    t.ok(w is not None and w.tier == "red", "disabling the adapter in use asks with a red warning")
    if w:
        shot(w, "warning-disable")
        t.ok(w.no.isDefault(), "Cancel is the default button of the warning")
        w.yes.click()
    k = wait_top(dialogs.KeepDialog, 3)
    t.ok(k is not None, "after Disable the keep-or-revert countdown appears")
    if k:
        spin(1.0, lambda: state()["devices"]["eth0"]["state"] == 30)
        t.eq(state()["devices"]["eth0"]["state"], 30, "eth0 is disconnected while the countdown runs")
        k.revert.click()
    spin(2.0, lambda: state()["devices"]["eth0"]["state"] == 100)
    t.eq(state()["devices"]["eth0"]["active_profile"], "Wired connection 1", "Revert brought eth0 back")
    aw.close()


def gui_status():
    settle()
    d = shell.open_status("eth0")
    spin(0.2)
    t.eq(d.vals["Speed:"][1].text(), "1 Gbps", "Status: speed")
    t.eq(d.vals["Media State:"][1].text(), "Enabled", "Status: media state")
    t.eq(d.tx_p.text(), "50,100", "Status: packets sent (region format)")
    t.ok(d.vals["Duration:"][1].text().startswith("01:02:0"), "Status: duration from the address age",
         d.vals["Duration:"][1].text())
    shot(d, "status-dialog")
    dd = shell.open_details("eth0", d)
    spin(0.1)
    txt = dd.text()
    t.ok("IPv4 address\t192.0.2.50" in txt and "IPv4 subnet mask\t255.255.255.0" in txt, "Details: address and mask")
    t.ok("Lease obtained" in txt and "IPv4 DHCP server\t192.0.2.1" in txt, "Details: DHCP lease and server")
    shot(dd, "details")
    dd.accept()
    d.accept()
    spin(0.1)


def gui_diagnose():
    settle()
    dg = shell.open_diagnose(ctl.device("eth0"))
    spin(3.0, lambda: dg.rows)
    t.eq(dg.head.text(), "No problem found.", "Diagnose eth0: no problem")
    shot(dg, "diagnose")
    with open(PROBE, "w") as f:
        json.dump({"ping": {}, "dns": {"192.0.2.53": True}}, f)
    dg.rows = []
    dg.start()
    spin(3.0, lambda: dg.rows)
    t.ok(dg.head.text().startswith("Problem found: The default gateway 192.0.2.1 does not answer"),
         "Diagnose: a silent gateway is found", dg.head.text())
    t.ok(dg.reconnect.isEnabled(), "Diagnose offers Try reconnecting")
    with open(PROBE, "w") as f:
        json.dump({"ping": {"192.0.2.1": True}, "dns": {"192.0.2.53": True}}, f)
    dg.accept()
    dg2 = shell.open_diagnose(ctl.device("eth1"))
    spin(3.0, lambda: dg2.rows)
    t.ok("No network cable" in dg2.head.text(), "Diagnose eth1: no cable", dg2.head.text())
    dg2.accept()


def items_gaps(lw):
    """User bug 2026-11-20 ("they overlapped"): the tick boxes of a checkable list touched (28 px boxes in 28 px rows
    at 200 %). Measured in device pixels, the first row selected, both looks: >= 8 px between boxes, each box inside
    its row (the selection does not reach its border), vertically centred."""
    lw.setCurrentRow(0)
    for mode in ("dark", "light"):
        use_mode(mode)
        spin(0.05)
        img = lw.viewport().grab().toImage()
        dpr = img.devicePixelRatio() or 1.0
        boxes, rows = [], []
        for i in range(lw.count()):
            r = lw.visualItemRect(lw.item(i))
            y0, y1 = int(round(r.top() * dpr)), int(round((r.bottom() + 1) * dpr))
            bg = img.pixelColor(int((r.right() - 4) * dpr), (y0 + y1) // 2)
            edge = img.pixelColor(int(r.left() * dpr), (y0 + y1) // 2)        # a selected row's own border line

            def far(c):
                return all(abs(c.red() - o.red()) + abs(c.green() - o.green()) + abs(c.blue() - o.blue()) > 60
                           for o in (bg, edge))
            hit = [y for y in range(y0, y1) if any(far(img.pixelColor(x, y))
                                                   for x in range(int(r.left() * dpr), int((r.left() + 22) * dpr)))]
            rows.append((y0, y1))
            boxes.append((hit[0], hit[-1]) if hit else None)
        t.ok(all(boxes), "%s: every row has its tick box" % mode, boxes)
        if not all(boxes):
            continue
        gaps = [boxes[i + 1][0] - boxes[i][1] - 1 for i in range(len(boxes) - 1)]
        t.ok(gaps and min(gaps) >= 8, "%s: >= 8 device px between adjacent tick boxes" % mode, gaps)
        inside = [b[0] - r[0] >= 3 and r[1] - 1 - b[1] >= 3 for b, r in zip(boxes, rows)]
        t.ok(all(inside), "%s: each box sits inside its row, clear of the selection's edge" % mode, (boxes, rows))
        off = [abs((b[0] - r[0]) - (r[1] - 1 - b[1])) for b, r in zip(boxes, rows)]
        t.ok(max(off) <= 2, "%s: boxes vertically centred in their rows" % mode, off)
        t.ok(boxes[0][1] - boxes[0][0] + 1 >= 26, "%s: the box keeps its size (%d px)" % (mode, boxes[0][1] - boxes[0][0] + 1))
        lw.grab().save(os.path.join(SHOTS, "items-list-%s.png" % mode))
    use_mode("dark")


def gui_properties():
    settle()
    pd = shell.open_properties("Wired connection 1")
    spin(0.1)
    t.ok(isinstance(pd, PropertiesDialog), "Properties dialog opens by name")
    t.eq([pd.items.item(i).text() for i in range(pd.items.count())][:2],
         ["Internet Protocol Version 4 (TCP/IPv4)", "Internet Protocol Version 6 (TCP/IPv6)"], "items list")
    items_gaps(pd.items)
    shot(pd, "properties")
    ip = IpDialog(pd.editor, 4, pd)
    ip.show()
    spin(0.05)
    t.ok(ip.r_auto.isChecked() and ip.r_dauto.isChecked(), "IPv4: automatic address and DNS")
    ip.r_man.setChecked(True)
    t.ok(ip.r_dman.isChecked() and not ip.r_dauto.isEnabled(), "a fixed address forces fixed DNS servers")
    ip.f_addr.set("192.0.2.300")
    ip.f_addr.edit.editingFinished.emit()
    ip.f_mask.set("255.255.255.0")
    ip.f_gw.set("192.0.2.1")
    ip.f_dns1.set("192.0.2.53")
    t.ok(ip.accept_form() is False, "a bad address keeps the dialog open")
    t.ok("not a valid IPv4 address" in ip.f_addr.msg.text(), "the error shows under the address field", ip.f_addr.msg.text())
    shot(ip, "ipv4-error")
    ip.f_addr.set("192.0.2.10")
    ip.f_mask.set("255.0.255.0")
    ip.accept_form()
    t.ok("ones must come first" in ip.f_mask.msg.text(), "a bad mask is explained", ip.f_mask.msg.text())
    ip.f_mask.set("")
    ip.f_addr.edit.editingFinished.emit()
    t.eq(ip.f_mask.text(), "255.255.255.0", "the mask is suggested from the address")
    t.ok(ip.accept_form(), "a good form is taken")
    spin(0.1)
    t.eq(pd.editor.forms[4]["addresses"], [("192.0.2.10", 24)], "the form reached the Properties dialog")
    t.eq(state()["profiles"][pd.editor.path]["ipv4"]["method"], "auto", "nothing written before OK")
    pd._ok()
    w = wait_top(dialogs.Warning)
    t.ok(w is not None and w.tier == "red", "changing the address in use asks with a red warning")
    if w:
        shot(w, "warning-ip")
        w.yes.click()
    k = wait_top(dialogs.KeepDialog, 3)
    t.ok(k is not None, "the keep-or-revert countdown appears")
    if k:
        spin(1.5, lambda: state()["devices"]["eth0"]["ip4"] == [["192.0.2.10", 24]])
        t.eq(state()["devices"]["eth0"]["ip4"], [["192.0.2.10", 24]], "the new address is live during the countdown")
        shot(k, "keep")
        k.keep.click()
    spin(1.0, lambda: not state()["checkpoints"])
    t.eq(state()["checkpoints"], [], "Keep changes: the rollback point is gone")
    t.eq(state()["profiles"][pd.editor.path]["ipv4"]["method"], "manual", "the static address is saved")
    spin(0.3)
    # back to DHCP from the Ethernet page's Edit, and let the countdown run out
    settle()
    ip2 = shell.open_ip("Wired connection 1", 4)
    spin(0.1)
    ip2.r_auto.setChecked(True)
    ip2.r_dauto.setChecked(True)
    ip2.accept_form()
    w = wait_top(dialogs.Warning)
    if w:
        w.yes.click()
    k = wait_top(dialogs.KeepDialog, 3)
    t.ok(k is not None, "Edit IPv4 from the Ethernet page also counts down")
    spin(1.0, lambda: state()["devices"]["eth0"]["ip4"] == [["192.0.2.50", 24]])
    t.eq(state()["devices"]["eth0"]["ip4"], [["192.0.2.50", 24]], "DHCP is live during the countdown")
    spin(6.0, lambda: top(dialogs.KeepDialog) is None and state()["devices"]["eth0"]["ip4"] == [["192.0.2.10", 24]])
    t.eq(state()["devices"]["eth0"]["ip4"], [["192.0.2.10", 24]], "no answer: the old static address came back")
    t.eq(state()["profiles"][pd.editor.path]["ipv4"]["method"], "manual", "and the saved profile is the old one")
    # restore DHCP for the rest (through the backend: tested above)
    from nfua_network import actions, ipconf, model
    settle()
    p = ctl.client.profile(pd.editor.path)
    f = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    f.update(auto=True, dns_auto=True)
    actions.keep(ctl.client, actions.apply_profile(ctl.client, ctl.snap, pd.editor.path, p.changed(ipconf.changes_of(f, 4))))
    spin(1.0, lambda: state()["devices"]["eth0"]["ip4"] == [["192.0.2.50", 24]])
    for w in (pd, ip, ip2):
        try:
            w.hide()
        except RuntimeError:
            pass                    # closed and deleted by the shell already


def gui_wifi():
    settle()
    win = shell.open_main("wifi")
    spin(0.2)
    wl = win.pages["wifi"].list
    row = wl.select("HomeNet")
    spin(0.1)
    t.ok(row.go.isVisible(), "HomeNet: Connect shown")
    row.go.click()
    spin(0.05)
    t.ok(row.key.isVisible(), "a secured new network asks for the key")
    row.key.edit.setText("short")
    row.next.click()
    t.ok("8 to 63" in row.error.text(), "a short key is refused at once", row.error.text())
    row.key.edit.setText("not the right one")
    row.next.click()
    spin(4.0, lambda: row.error.text() == "The network security key isn't correct. Please try again.")
    t.eq(row.error.text(), "The network security key isn't correct. Please try again.", "a wrong key is reported")
    spin(1.0, lambda: not any(p["connection"]["id"] == "HomeNet" for p in state()["profiles"].values()))
    t.ok(not any(p["connection"]["id"] == "HomeNet" for p in state()["profiles"].values()),
         "the profile with the wrong key is not kept")
    shot(win, "wifi-wrong-key")
    row.key.edit.setText("correct horse")
    row.next.click()
    spin(4.0, lambda: state()["devices"]["wlan0"]["state"] == 100)
    t.eq(state()["devices"]["wlan0"]["active_profile"], "HomeNet", "the right key connects")
    settle()
    spin(0.3)
    t.ok("Connected" in wl.rows["HomeNet"][1].sub.text(), "the list marks HomeNet as connected", wl.rows["HomeNet"][1].sub.text())
    # hidden network
    hr = wl.select("")
    spin(0.05)
    hr.ssid.setText("Hidden Lab")
    hr.next.click()
    t.ok(hr.key.isVisible(), "hidden network: key step after the name")
    hr.key.edit.setText("lab-secret-1")
    hr.next.click()
    spin(4.0, lambda: state()["devices"]["wlan0"]["active_profile"] == "Hidden Lab" and state()["devices"]["wlan0"]["state"] == 100)
    t.eq(state()["devices"]["wlan0"]["active_profile"], "Hidden Lab", "a hidden network connects")
    # known networks
    kn = shell.open_known()
    spin(0.1)
    names = [kn.list.item(i).text() for i in range(kn.list.count())]
    t.ok(any(n.startswith("HomeNet") for n in names) and any("Library" in n for n in names), "Manage known networks lists them", names)
    shot(kn, "known-networks")
    kn.accept()
    # airplane mode
    win.set_page("airplane")
    spin(0.1)
    ap = win.pages["airplane"]
    ap.main.click()
    spin(1.5, lambda: state()["wireless"] is False)
    t.eq((state()["wireless"], state()["wwan"]), (False, False), "airplane mode switch turns every radio off")
    settle()
    t.ok(ap.main.isChecked(), "the switch shows airplane mode on")
    ap.main.click()
    spin(1.5, lambda: state()["wireless"] is True)
    t.ok(state()["wireless"], "airplane mode off again")
    settle()
    # Wave B2: the Wi-Fi switch alone: no warning while Wi-Fi does not carry the connection ...
    from nfua_network import actions as act
    t.eq(act.radio_tier(ctl.snap, "WirelessEnabled", False)[0], "none", "Wi-Fi switch off: no warning (wired is primary)")
    if ap.wifi.isVisible():
        ap.wifi.click()
        spin(1.5, lambda: state()["wireless"] is False)
        t.eq(state()["wireless"], False, "the Wi-Fi switch turns the Wi-Fi radio off")
        settle()
        ap.wifi.click()
        spin(1.5, lambda: state()["wireless"] is True)
        settle()
    # ... and a red one when it does; No puts the switch back and sends nothing
    keep = act.radio_tier
    act.radio_tier = lambda snap, which, on: ("red", "Turning off Wi-Fi cuts this computer's connection.") if not on \
        else ("none", "")
    try:
        ap.wifi.setChecked(False)
        w = ap._radio("WirelessEnabled", False)
        t.ok(w is not None and w.tier == "red", "Wi-Fi switch off while Wi-Fi carries the connection: a red warning")
        if w:
            w.no.click()
        spin(0.4)
        t.ok(state()["wireless"] is True and ap.wifi.isChecked(), "No: the radio stays on and the switch goes back")
    finally:
        act.radio_tier = keep
    win.set_page("status")


def gui_proxy():
    from nfua_network import proxy
    win = shell.open_main("proxy")
    spin(0.2)
    pg = win.pages["proxy"]
    t.ok(not pg.auto.isChecked() and not pg.manual.isChecked(), "Proxy: off at first")
    t.ok(not pg.host.isEnabled(), "Proxy: the address is greyed while the switch is off")
    pg.manual.click()
    spin(0.05)
    t.ok(pg.host.isEnabled(), "Proxy: switching on enables the address")
    pg.host.setText("http://proxy.example")
    pg.port.setText("99999")
    pg._save()
    t.ok("not a valid server name" in pg.host_err.text() and "1 to 65535" in pg.host_err.text(),
         "Proxy: bad address and port are explained", pg.host_err.text())
    pg.host.setText("proxy.example")
    pg.port.setText("3128")
    pg.bypass.setPlainText("*.intra.example; 192.0.2.0/24")
    pg.local.setChecked(True)
    shot(win, "proxy")
    pg._save()
    w = wait_top(dialogs.Warning)
    t.ok(w is not None and w.tier == "yellow", "Proxy: a yellow confirmation before saving")
    if w:
        w.yes.click()
    spin(3.0, lambda: pg.status.text().startswith("Saved."))
    cur = proxy.read()
    t.eq((cur["mode"], cur["host"], cur["port"]), ("manual", "proxy.example", 3128), "Proxy: saved")
    t.ok(os.path.exists(proxy.env_path()), "Proxy: sign-in variables written")
    pg.auto.click()
    spin(0.05)
    t.ok(not pg.manual.isChecked(), "Proxy: the two switches exclude each other")
    pg.script.setText("proxy.example/x.pac")
    pg._save()
    t.ok("http://" in pg.script_err.text(), "Proxy: a script address without http:// is explained")
    pg.auto.click()
    pg.manual.click()
    spin(0.1)
    pg.refresh()
    t.ok(pg.undo.isVisible(), "Proxy: Restore the previous proxy settings is offered")
    pg._undo()
    w = wait_top(dialogs.Warning)
    if w:
        w.yes.click()
    spin(3.0, lambda: pg.status.text().startswith("The previous proxy settings are back"))
    t.eq(proxy.read()["mode"], "none", "Proxy: restore puts the old settings back")
    t.ok(not pg.manual.isChecked(), "Proxy: the page shows the restored settings")
    win.set_page("status")


def gui_reset():
    settle()
    before = {p["connection"]["uuid"] for p in state()["profiles"].values()}
    win = shell.open_main("status")
    t.ok(win.pages["status"].reset.isEnabled(), "Network reset link is enabled")
    rd = shell.open_reset()
    spin(0.1)
    t.ok("Library Wi-Fi" in rd.items.text(), "Reset lists the connections it deletes")
    t.ok(not rd.go.isEnabled(), "Reset now waits for the typed word")
    t.ok(rd.pw.isVisible() and "Passwords will be asked again for:" in rd.pw.text() and "HomeNet" in rd.pw.text(),
         "before RESET is typed, the dialog names the connections whose password is asked again", rd.pw.text())
    rd.word.setText("reset")
    t.ok(not rd.go.isEnabled(), "the word must be typed exactly (RESET)")
    rd.word.setText("RESET")
    t.ok(rd.go.isEnabled(), "typed RESET enables Reset now")
    shot(rd, "reset")
    rd.go.click()
    k = wait_top(dialogs.KeepDialog, 4)
    t.ok(k is not None and "reset" in k.windowTitle().lower(), "after the reset the 60 s countdown appears (4 s in the test)")
    spin(2.0, lambda: sorted(p["connection"]["id"] for p in state()["profiles"].values()) ==
         ["Wired connection 1", "Wired connection 2", "lo"])
    t.eq(sorted(p["connection"]["id"] for p in state()["profiles"].values()),
         ["Wired connection 1", "Wired connection 2", "lo"], "during the countdown only fresh profiles exist")
    if k:
        shot(k, "keep-reset")
    spin(7.0, lambda: {p["connection"]["uuid"] for p in state()["profiles"].values()} == before)
    t.eq({p["connection"]["uuid"] for p in state()["profiles"].values()}, before, "no answer: every connection came back")
    spin(2.0, lambda: state()["devices"]["eth0"]["state"] == 100)
    t.eq(state()["devices"]["eth0"]["active_profile"], "Wired connection 1", "and eth0 is connected on its old profile")
    rd2 = shell.open_reset()
    spin(0.1)
    t.ok(rd2.restore.isVisible(), "Restore settings saved before a reset is offered")
    rd2._restore()
    w = wait_top(dialogs.Warning)
    body = " ".join(l.text() for l in w.findChildren(QLabel)) if w else ""
    t.ok("Passwords will be asked again for:" in body and "Library Wi-Fi" in body,
         "the restore question says which passwords are asked again", body[:300])
    if w:
        shot(w, "reset-restore")
        w.no.click()
    for d in (rd, rd2):
        try:
            d.hide()
        except RuntimeError:
            pass


def gui_vpn():
    from nfua_network import vpnimport
    from nfua_network.ui.vpnui import ImportDialog
    files = fixture.write_vpn_files(os.path.join(W, "gui-vpn"))
    settle()
    win = shell.open_main("vpn")
    spin(0.1)
    vl = win.pages["vpn"].list
    t.ok(vl.none.isVisible() and not vl.list.isVisible(), "VPN: empty page explains what to do")
    shot(win, "vpn-empty")
    dlg = shell.open_vpn_import()
    spin(0.05)
    t.ok(isinstance(dlg, ImportDialog), "Add a VPN connection opens")
    dlg.file.setText(files["junk"])
    dlg.kind.setCurrentIndex(dlg.kind.findData("wireguard"))
    dlg._read_file()
    spin(5.0, lambda: dlg.err.text() and dlg.err.text() != "Reading…")
    t.ok("WireGuard" in dlg.err.text() and not dlg.add_b.isEnabled(), "a wrong file: the importer's refusal is shown", dlg.err.text())
    dlg.file.setText(files["wireguard"])
    t.eq(dlg.kind.currentData(), "wireguard", "the type follows the file")
    dlg._read_file()
    spin(5.0, lambda: dlg.details.isVisible())
    t.eq(dlg.server.text(), "vpn.example:51820", "the server from the file")
    t.ok(not dlg.pw.isVisible(), "WireGuard needs no password field")
    t.ok(not dlg.pw_label.isVisible(), "... and no \"Password:\" label left alone on its row (Wave B2)")
    t.ok(dlg.pw_label.buddy() is dlg.pw.edit and dlg.user_label.buddy() is dlg.user, "the access keys reach their fields")
    t.ok("All Internet traffic" in dlg.tunnel.text(), "it says all traffic goes through it")
    dlg.file.blockSignals(True)
    dlg.file.setText("~/Downloads/wg-office.conf")          # the picture shows a neutral path, not the test's
    dlg.file.blockSignals(False)
    shot(dlg, "vpn-import-wireguard")
    dlg.add_b.click()
    spin(3.0, lambda: ("vpnimport", "") not in shell.dialogs
         and any(p["connection"]["id"] == "wg-office" for p in state()["profiles"].values()))
    t.ok(any(p["connection"]["id"] == "wg-office" for p in state()["profiles"].values()), "Add: the VPN connection exists")
    settle()
    spin(0.2)
    t.eq(vl.list.count(), 1, "the VPN page lists it")
    vl.list.setCurrentRow(0)
    vl._connect()
    w = wait_top(dialogs.Warning)
    t.ok(w is not None and w.tier == "yellow", "connecting a full-tunnel VPN asks first (yellow)")
    if w:
        w.yes.click()
    spin(3.0, lambda: "wg-office" in state()["devices"] and state()["devices"]["wg-office"]["state"] == 100)
    t.ok("wg-office" in state()["devices"], "Connect starts the WireGuard connection")
    settle()
    spin(0.2)
    vl.list.setCurrentRow(0)
    t.ok("Connected" in vl.list.item(0).text(), "the list shows it connected", vl.list.item(0).text())
    t.eq(vl.status.text(), "", "the Connecting… line is gone once connected")
    t.ok("Live traffic:" in vl.live_traffic.text(), "live RX/TX traffic is displayed when connected", vl.live_traffic.text())
    shot(win, "vpn-connected")
    vl._connect()
    spin(3.0, lambda: "wg-office" not in state()["devices"])
    t.ok("wg-office" not in state()["devices"], "Disconnect")
    if "openvpn" in [k for k, _s, _l in vpnimport.kinds()]:
        d2 = shell.open_vpn_import(files["openvpn"])
        spin(0.05)
        t.eq(d2.kind.currentData(), "openvpn", "an .ovpn file picks OpenVPN")
        d2._read_file()
        spin(5.0, lambda: d2.details.isVisible())
        t.ok(d2.pw.isVisible() and d2.user.isVisible(), "OpenVPN with a user name and password asks for them")
        t.ok(not d2.keyring_pw.isEnabled() and d2.save_pw.isChecked() and d2.ask_note.isVisible(),
             "without the password agent: keyring / ask are greyed and the note says how to start it")
        d2.user.setText("jdoe")
        d2._add()
        t.ok("Enter the password" in d2.err.text(), "Add without a password says what is missing")
        d2.pw.edit.setText("s3cret-word")
        t.eq(d2.err.text(), "", "typing the password clears the message")
        d2.file.blockSignals(True)
        d2.file.setText("~/Downloads/office.ovpn")
        d2.file.blockSignals(False)
        shot(d2, "vpn-import-openvpn")
        d2._add()
        spin(3.0, lambda: ("vpnimport", "") not in shell.dialogs
             and any(p["connection"]["id"] == "office" for p in state()["profiles"].values()))
        p = next((p for p in state()["profiles"].values() if p["connection"]["id"] == "office"), None)
        t.ok(p and p["vpn"]["data"].get("password-flags") == "0" and p["vpn"]["data"].get("username") == "jdoe",
             "the OpenVPN connection was added with the saved password and user name")
    else:
        t.ok(True, "SKIP OpenVPN dialog checks: no OpenVPN plugin")
    # Paste config + privacy toggles + Kill Switch (stand-in firewall helper, RFC 5737 IP endpoint)
    import base64 as _b64
    _k = lambda b: _b64.b64encode(bytes([b]) * 32).decode()
    d3 = shell.open_vpn_import()
    spin(0.05)
    d3.mode_paste.setChecked(True)
    d3.paste.setPlainText("[Interface]\nPrivateKey = %s\nAddress = 10.66.0.2/32\nDNS = 10.66.0.1\n\n"
                          "[Peer]\nPublicKey = %s\nEndpoint = 203.0.113.10:51820\nAllowedIPs = 0.0.0.0/0, ::/0\n"
                          % (_k(21), _k(22)))
    d3._guess()
    t.eq(d3.kind.currentData(), "wireguard", "Paste config auto-detects WireGuard")
    d3._read_file()
    spin(5.0, lambda: d3.details.isVisible())
    t.ok(d3.dns_leak.isChecked() and d3.allow_lan.isChecked() and not d3.autoconnect.isChecked(),
         "Paste config details: full-tunnel defaults DNS leak on, allow LAN on, auto-connect off")
    d3.name.setText("WG Direct")
    d3._add()
    spin(3.0, lambda: ("vpnimport", "") not in shell.dialogs
         and any(p["connection"]["id"] == "WG Direct" for p in state()["profiles"].values()))
    t.ok(any(p["connection"]["id"] == "WG Direct" for p in state()["profiles"].values()), "Paste config adds VPN profile")
    settle()
    spin(0.1)
    S.start_fwhelper()
    try:
        vl.refresh()
        spin(0.1)
        for i in range(vl.list.count()):
            if vl.list.item(i).text().startswith("WG Direct\n"):
                vl.list.setCurrentRow(i)
                break
        spin(0.05)
        t.ok(vl.ks_box.isVisible() and vl.ks_btn.isEnabled(), "VPN Kill Switch card enabled with stand-in firewall helper")
        vl.dns_leak.click()
        spin(2.0, lambda: next(pr for pr in state()["profiles"].values()
                               if pr["connection"]["id"] == "WG Direct")["ipv4"].get("dns-priority", 0) == 0)
        wg_p = next(pr for pr in state()["profiles"].values() if pr["connection"]["id"] == "WG Direct")
        t.eq(wg_p["ipv4"].get("dns-priority"), 0, "unticking DNS leak clears negative dns-priority")
        vl.dns_leak.click()
        spin(2.0, lambda: next(pr for pr in state()["profiles"].values()
                               if pr["connection"]["id"] == "WG Direct")["ipv4"].get("dns-priority") == -50)
        vl._toggle_kill_switch()
        w = wait_top(dialogs.Warning)
        t.ok(w is not None and w.tier == "red", "enabling VPN Kill Switch asks with a red warning")
        if w:
            w.yes.click()
        spin(3.0, lambda: "Turn off Kill Switch" in vl.ks_btn.text())
        t.ok("Active" in vl.ks_status.text() and "Turn off Kill Switch" in vl.ks_btn.text(),
             "Kill Switch shows Active and 1-click undo button")
        vl._toggle_kill_switch()
        spin(3.0, lambda: "Enable" in vl.ks_btn.text())
        t.ok("Enable" in vl.ks_btn.text() and "Off:" in vl.ks_status.text(), "1-click Turn off Kill Switch disables it")
    finally:
        S.stop_fwhelper()
    win.set_page("status")


def gui_hotspot():
    import time as _t
    from nfua_network import actions
    leases = os.path.join(S.sysfs, "leases")
    os.makedirs(leases, exist_ok=True)
    with open(os.path.join(leases, "dnsmasq-wlan0.leases"), "w") as f:
        f.write("%d 02:aa:bb:cc:00:01 10.42.0.23 phone-of-alice *\n" % (_t.time() + 3600))
    settle()
    win = shell.open_main("hotspot")
    spin(0.2)
    pg = win.pages["hotspot"]
    t.ok(pg.switch.isEnabled() and not pg.switch.isChecked(), "Hotspot: off, can be turned on")
    t.ok("No hotspot is set up yet" in pg.info.text(), "Hotspot: says it is not set up")
    pg.switch.click()
    from nfua_network.ui.mainwin import HotspotDialog
    d = wait_top(HotspotDialog, 2)
    t.ok(d is not None, "turning it on without a setup opens Edit network info")
    if d is None:
        return
    t.ok(len(d.pw.text()) == 12, "a password is suggested")
    d.name.setText("NFUA-test")
    d.pw.edit.setText("short")
    d._ok()
    t.ok("8 to 63" in d.err.text(), "a short password is explained")
    d.pw.edit.setText("phone-friendly-1")
    d.band.setCurrentIndex(d.band.findData("bg"))
    shot(d, "hotspot-edit")
    d._ok()
    spin(4.0, lambda: state()["devices"]["wlan0"]["state"] == 100)
    t.eq(state()["devices"]["wlan0"]["active_profile"], "Hotspot", "Save turns the hotspot on right away")
    settle()
    spin(0.3)
    t.ok(pg.switch.isChecked(), "the switch shows it on")
    t.eq(pg.count.text(), "Devices connected: 1 of 8", "connected devices are counted")
    t.ok("Wired connection 1" in pg.source.text(), "it shares the Ethernet connection")
    t.ok("Network name: NFUA-test" in pg.info.text() and "phone-friendly-1" not in pg.info.text(),
         "name shown, password hidden")
    pg.show_pw.setChecked(True)
    spin(0.05)
    t.ok("phone-friendly-1" in pg.info.text(), "Show password shows it")
    pg.show_pw.setChecked(False)
    shot(win, "hotspot-on")
    pg.switch.click()
    spin(3.0, lambda: state()["devices"]["wlan0"]["state"] == 30)
    t.eq(state()["devices"]["wlan0"]["state"], 30, "switch off: hotspot off")
    # Unreadable PSK when editing an existing hotspot must not overwrite with a random password
    S.control({"op": "deny", "what": ["secrets"]})
    try:
        pg._pw, pg._pw_for = "", None
        pg.refresh()
        t.ok("(not readable here)" in pg.info.text(), "unreadable hotspot password is shown as unreadable")
        pg.edit.click()
        d2 = wait_top(HotspotDialog, 2)
        t.ok(d2 is not None, "Edit opens when hotspot PSK is unreadable")
        if d2 is not None:
            t.eq(d2.pw.text(), "", "unreadable hotspot PSK leaves password empty (never generates random password)")
            d2.name.setText("NFUA-kept-psk")
            d2._ok()
            spin(3.0, lambda: any(p.get("hotspot") and p.get("ssid") == "NFUA-kept-psk"
                                  for p in ctl.snap["profiles"]))
    finally:
        S.control({"op": "deny", "what": []})
    settle()
    t.eq(actions.hotspot_password(ctl.client, ctl.snap), "phone-friendly-1",
         "saving Edit with unreadable PSK keeps original hotspot password intact")
    t.eq(state()["devices"]["wlan0"]["active_profile"] if state()["devices"]["wlan0"]["state"] == 100 else None, None,
         "hotspot remains off after editing")
    prof_hs = next(p for p in ctl.snap["profiles"] if p.get("hotspot"))
    t.eq(prof_hs["ssid"], "NFUA-kept-psk", "SSID updated while preserving unreadable PSK")
    ctl.client.delete_profile(prof_hs["path"])
    settle()
    win.set_page("status")


def gui_readonly():
    settle()
    keep = ctl.gate
    ctl.gate = "read-only test"
    win = shell.open_main("airplane")
    win.refresh()
    spin(0.1)
    t.ok(win.banner.isVisible() and "read-only test" in win.banner.label.text(), "read-only: the banner says why")
    t.ok(not win.pages["airplane"].main.isEnabled(), "read-only: switches are greyed")
    aw = shell.open_adapters()
    aw.refresh()
    aw.select("eth1")
    spin(0.05)
    t.ok(not aw.a_disable.isEnabled() and not aw.a_rename.isEnabled(), "read-only: Disable and Rename greyed")
    t.ok(aw.a_status.isEnabled(), "read-only: Status still opens")
    pd = shell.open_properties("Office static")
    spin(0.05)
    t.ok(not pd.ok.isEnabled(), "read-only: Properties' OK is greyed")
    shot(pd, "properties-readonly")
    pd.reject()
    aw.close()
    ctl.gate = keep
    win.set_page("status")


def gui_wifi_power():
    """Wi-Fi page: power saving of the network in use (802-11-wireless.powersave over our own D-Bus client) and the
    country's Wi-Fi rules (read-only, stand-in iw); Manage known networks > Properties; read-only; no Wi-Fi adapter."""
    from nfua_network import actions, model
    from nfua_network.ui.wifiui import WifiProfileDialog
    settle()
    win = shell.open_main("wifi")
    spin(0.2)
    pg = win.pages["wifi"]
    t.ok(pg.adapter_box.isVisible(), "Wi-Fi page with a Wi-Fi adapter: power saving and country are shown")
    d = model.find_device(ctl.snap, "wlan0")
    actions.wifi_connect(ctl.client, ctl.snap, d["path"], "Library", "wpa-psk", "")
    spin(4.0, lambda: state()["devices"]["wlan0"]["active_profile"] == "Library Wi-Fi" and
         state()["devices"]["wlan0"]["state"] == 100)
    settle()
    pg.refresh()
    path = model.find_profile(ctl.snap, "Library Wi-Fi")["path"]
    t.ok(pg.ps.isVisible() and pg.ps.isEnabled(), "connected: the power saving choice is shown and usable")
    t.ok('"Library Wi-Fi"' in pg.ps_for.text(), "it names the network in use", pg.ps_for.text())
    t.eq(pg.ps.currentData(), 0, "a profile without the key: Use the system default")
    t.eq(pg.ps.itemText(0), "Use the system default (here: on)", "the default row says what default is here")
    t.eq([pg.ps.itemData(i) for i in range(pg.ps.count())], [0, 3, 2, 1], "default, on, off, leave it to the driver")
    n = len(S.calls())
    i = pg.ps.findData(2)
    pg.ps.setCurrentIndex(i)
    pg.ps.activated.emit(i)
    spin(3.0, lambda: state()["profiles"][path]["802-11-wireless"].get("powersave") == 2)
    t.eq(state()["profiles"][path]["802-11-wireless"].get("powersave"), 2, "Off is written to the stand-in (powersave = 2)")
    new = S.calls()[n:]
    t.ok(any(x.startswith("Update2") for x in new) and
         not any(x.startswith(("Reapply", "Deactivate", "Disconnect", "Activate")) for x in new),
         "one Update2, no reconnect (applies at the next connect)", new)
    t.eq(state()["devices"]["wlan0"]["active_profile"], "Library Wi-Fi", "the connection stays up")
    settle()
    t.eq(pg.ps.currentData(), 2, "the page reads Off back")
    t.ok(pg.ps_note.isVisible() and "next time" in pg.ps_note.text(), "it says when it takes effect")
    t.ok(pg.reg_text.text().startswith("Current: World (00)"), "the country: the world domain 00", pg.reg_text.text())
    t.ok("limit" in pg.reg_text.text(), "and that it limits channels and signal strength", pg.reg_text.text())
    t.ok(not pg.reg_change.isEnabled() and "needs the Hardware setup helper" in pg.reg_change.toolTip()
         and "needs the Hardware setup helper" in pg.reg_note.text(),
         "without the hardware setup's helper Change… is greyed: \"needs the Hardware setup helper\"")
    t.eq(fixture.iw_calls(IW_LOG)[-1:], ["reg get"], "the country was read with `iw reg get` (stand-in)")
    k = len(fixture.iw_calls(IW_LOG))
    pg.refresh()
    pg.refresh()
    t.eq(len(fixture.iw_calls(IW_LOG)), k, "refreshing without a state change does not run iw again")
    pg.lay.activate()
    shot(win, "wifi-power-country")
    gui_country_change(pg)
    keep = ctl.gate
    ctl.gate = "read-only test"
    try:
        pg.refresh()
        t.ok(pg.ps.isVisible() and not pg.ps.isEnabled(), "read-only: the power saving choice is greyed")
        dlg = WifiProfileDialog(shell, model.find_profile(ctl.snap, path))
        t.ok(dlg.ps is not None and not dlg.ps.isEnabled(), "read-only: greyed in the network's Properties too")
        dlg.reject()
    finally:
        ctl.gate = keep
    pg.refresh()
    dlg = WifiProfileDialog(shell, model.find_profile(ctl.snap, path))
    dlg.show()
    spin(0.1)
    t.eq(dlg.ps.currentData(), 2, "Manage known networks > Properties shows the network's power saving")
    shot(dlg, "wifi-profile-power")
    dlg.ps.setCurrentIndex(dlg.ps.findData(3))
    dlg._ok()
    spin(3.0, lambda: state()["profiles"][path]["802-11-wireless"].get("powersave") == 3)
    t.eq(state()["profiles"][path]["802-11-wireless"].get("powersave"), 3, "Properties: On is saved (powersave = 3)")
    # M-20: Saved Wi-Fi password reveal + phone-scannable QR dialog (Library Wi-Fi has psk "books-and-more")
    dlg2 = WifiProfileDialog(shell, model.find_profile(ctl.snap, path))
    dlg2.show()
    spin(0.1)
    t.ok(dlg2.show_pw is not None and dlg2.show_pw.isEnabled(), "Wi-Fi profile offers Show Wi-Fi password")
    t.eq(dlg2.pw_edit.text(), "", "Wi-Fi password stays hidden until requested")
    dlg2.show_pw.click()
    spin(2.0, lambda: dlg2.pw_edit.text() == "books-and-more")
    t.eq(dlg2.pw_edit.text(), "books-and-more", "Show Wi-Fi password reveals saved key")
    dlg2.qr_btn.click()
    from nfua_network.ui.wifiui import QrDialog
    qd = wait_top(QrDialog, 3)
    t.ok(qd is not None and qd.qr_label.pixmap() is not None and not qd.qr_label.pixmap().isNull(),
         "Show QR code opens QrDialog with local QR image")
    if qd:
        qd.accept()
    dlg2.reject()
    keep2 = ctl.gate
    ctl.gate = "read-only test"
    try:
        dlg_ro = WifiProfileDialog(shell, model.find_profile(ctl.snap, path))
        t.ok(not dlg_ro.show_pw.isEnabled() and not dlg_ro.qr_btn.isEnabled(),
             "agent / read-only mode disables Wi-Fi password reveal & QR")
        dlg_ro.reject()
    finally:
        ctl.gate = keep2
    # not connected: no network to set it for
    actions.disconnect(ctl.client, ctl.snap, d["path"])
    spin(3.0, lambda: state()["devices"]["wlan0"]["state"] == 30)
    settle()
    pg.refresh()
    t.ok(not pg.ps.isVisible() and "Connect to a network" in pg.ps_for.text(), "not connected: no choice, a hint instead")
    # an adapter-less PC (like this one): nothing new is shown and iw is not run
    S.control({"op": "remove_device", "iface": "wlan0"})
    spin(1.5, lambda: model.find_device(ctl.snap, "wlan0") is None)
    settle()
    k = len(fixture.iw_calls(IW_LOG))
    pg.refresh()
    spin(0.1)
    t.ok(pg.none.isVisible() and not pg.adapter_box.isVisible(), "no Wi-Fi adapter: no power saving, no country")
    t.eq(len(fixture.iw_calls(IW_LOG)), k, "no Wi-Fi adapter: iw is never run")
    ep = win.pages["ethernet"]
    t.ok(not any("power saving" in w.text().lower() for w in ep.findChildren(QLabel)), "the Ethernet page has none")
    S.control({"op": "add_device", "device": next(x for x in fixture.DEFAULT["devices"] if x["iface"] == "wlan0")})
    spin(1.5, lambda: model.find_device(ctl.snap, "wlan0") is not None)
    win.set_page("status")


def gui_country_change(pg):
    """Change… with the stand-in hardware setup helper on the private system bus."""
    from nfua_network.ui.wifiui import CountryDialog
    S.start_hwhelper()
    try:
        pg._reg_key = None
        pg.refresh()
        t.ok(pg.reg_change.isEnabled() and "administrator password" in pg.reg_note.text(),
             "with the helper: Change… is usable and says it asks the administrator password", pg.reg_note.text())
        keep = ctl.gate
        ctl.gate = "read-only test"
        try:
            pg.refresh()
            t.ok(not pg.reg_change.isEnabled() and pg.reg_note.text() == "read-only test",
                 "read-only: Change… greyed with the reason", pg.reg_note.text())
        finally:
            ctl.gate = keep
        pg.refresh()
        pg.reg_change.click()
        dlg = wait_top(CountryDialog, 5.0)
        t.ok(dlg is not None, "Change… opens the country picker")
        if dlg is not None:
            t.eq(dlg.combo.currentData(), "UA", "the country derived from region / time zone is pre-selected")
            t.ok("Suggested from your region and time zone" in dlg.suggest.text() and "(UA)" in dlg.suggest.text(),
                 "and named as the suggestion", dlg.suggest.text())
            t.eq(dlg.combo.itemData(0), "00", "World rules is offered first")
            t.ok(dlg.combo.findData("DE") > 0 and dlg.combo.findData("FR") > 0, "every country the helper knows")
            shot(dlg, "wifi-country-picker")
            dlg.combo.setCurrentIndex(dlg.combo.findData("DE"))
            n = len(fixture.iw_calls(IW_LOG))
            dlg._ok()
            spin(4.0, lambda: S.hw_calls() == ["SetRegdomain DE"])
            t.eq(S.hw_calls(), ["SetRegdomain DE"], "OK: the helper was asked to set DE (once)")
            spin(1.0, lambda: len(fixture.iw_calls(IW_LOG)) > n)
            t.ok(len(fixture.iw_calls(IW_LOG)) > n, "the country is read again afterwards")
            box = wait_top(QDialog, 3.0, lambda w: w.windowTitle() == "Wi-Fi country" and w.isVisible())
            t.ok(box is not None and any("Germany" in l.text() or "(DE)" in l.text() for l in box.findChildren(QLabel)),
                 "a message says the new country", box)
            if box is not None:
                box.accept()
        S.hw_answer("deny")
        pg.reg_change.click()
        dlg = wait_top(CountryDialog, 5.0, lambda w: w.isVisible())
        if dlg is not None:
            t.eq(dlg.combo.currentData(), "UA", "the suggestion stays pre-selected (the set country is DE)")
            dlg._ok()
            box = wait_top(QDialog, 4.0, lambda w: w.windowTitle() == "Wi-Fi country" and w.isVisible() and
                           w.property("nfuaKind") == "Denied")
            t.ok(box is not None, "the password refused: an error box (Denied)", box)
            if box is not None:
                box.accept()
    finally:
        S.stop_hwhelper()
    pg._reg_key = None
    pg.refresh()
    t.ok(not pg.reg_change.isEnabled(), "helper gone: greyed again")


def gui_nm_gone():
    S.stop_nm()
    spin(1.5, lambda: not ctl.snap["running"])
    settle()
    win = shell.open_main("status")
    win.refresh()
    spin(0.1)
    t.ok(not ctl.snap["running"], "NetworkManager gone: the controller notices (NameOwnerChanged)")
    t.eq(win.pages["status"].state.text(), "NetworkManager is not running", "the status page says so")
    t.ok(win.banner.isVisible(), "and the banner")
    shot(win, "nm-not-running")
    S.start_nm()
    spin(2.0, lambda: ctl.snap["running"])
    t.ok(ctl.snap["running"], "NetworkManager back: read again by itself")


def gui_icons():
    """The user's Tray-Net pictures (2026-11-20) in the Network Connections tiles, the Status page and the Wi-Fi list,
    as the state changes (stand-in NM: cable in / no Internet / cable out, Wi-Fi in use); pixels in both looks; a
    look sheet (icons-sheet.png)."""
    import copy
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QColor, QImage, QPainter
    from nfua_network.ui import adapters as adm
    settle()
    m = look.manifest()
    tray = [sid for sid in m.order if (m.slot(sid).get("source") or "").startswith("Taskbar & Tray/Tray-Net/")]
    t.eq(len(tray), 25, "25 slots draw the user's Tray-Net pictures", tray)

    def opaque(pm):
        img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        out = {}
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() > 0:                 # by colour, whatever its opacity (wifi-0's bars are 28 %)
                    out[c.name()] = out.get(c.name(), 0) + 1
        return out

    bad = []
    for mode in ("dark", "light"):
        use_mode(mode)
        ink = QColor(look.C["text"]).name()
        for sid in tray:
            pm = look.pixmap(sid, 32, "text")
            cols = opaque(pm)
            top = max((c for c in cols if not sid.endswith("-warn") or c == ink), key=cols.get, default=None)
            if pm.isNull() or top != ink:            # warn pictures: the ink is there besides the badge's colours
                bad.append("%s %s: most used colour %s, ink %s" % (mode, sid, top, ink))
            if sid.endswith("-warn") and not any(QColor(c).red() > 200 and 120 < QColor(c).green() < 190 and QColor(c).blue() < 60
                                                 for c in cols):
                bad.append("%s %s: no amber badge" % (mode, sid))
    use_mode("dark")
    t.eq(bad, [], "every Tray-Net slot is drawn in the look's ink (white on dark, black on light), warn badges amber")

    win = shell.open_main("status")
    aw = shell.open_adapters()
    aw.set_view("tiles")
    spin(0.3)
    sp = win.pages["status"]
    sheet = []                                    # (label, {mode: QPixmap})

    def tiles():
        return {aw.tiles.item(i).data(adm.ROLE_IFACE): aw.tiles.item(i).data(adm.ROLE_SLOT) for i in range(aw.tiles.count())}

    def grab(label, widget, rect=None):
        pics = {}
        for mode in ("dark", "light"):
            use_mode(mode)
            spin(0.05)
            pics[mode] = widget.grab(rect) if rect is not None else widget.grab()
        use_mode("dark")
        sheet.append((label, pics))

    def status_rect():
        return QRect(0, 0, sp.width(), sp.card.geometry().bottom() + 10)

    def nm(value):
        S.control({"op": "connectivity", "value": value})
        spin(1.5, lambda: ctl.snap["connectivity"] == value)
        settle()
        spin(0.2)

    nm(4)
    t.eq(sp.mid_slot, "network.adapter-ethernet", "Status: wired with Internet -> wired")
    t.eq(sp.card.slot, "network.adapter-ethernet", "Status card: wired")
    t.eq(tiles(), {"eth0": "network.adapter-ethernet", "eth1": "network.adapter-ethernet-off", "wlan0": "network.adapter-wifi"},
         "tiles: cable in + Internet wired, cable out disconnected, Wi-Fi on wifi-4")
    grab("Status: wired, Internet", sp, status_rect())
    grab("Network Connections: cable in / cable out / Wi-Fi on", aw.tiles)
    shot(win, "icons-status-wired")
    nm(3)
    t.eq(sp.state.text(), "No Internet access", "Status: limited -> No Internet access")
    t.eq(sp.mid_slot, "network.adapter-ethernet-warn", "Status: wired without Internet -> wired-warn")
    t.eq(sp.card.slot, "network.adapter-ethernet-warn", "Status card: wired-warn")
    t.eq(tiles()["eth0"], "network.adapter-ethernet-warn", "tile: cable in, no Internet -> wired-warn")
    grab("Status: wired, no Internet", sp, status_rect())
    grab("Network Connections: cable in, no Internet", aw.tiles)
    shot(win, "icons-status-wired-warn")
    shot(aw, "icons-adapters-warn")
    nm(4)
    t.eq(tiles()["eth0"], "network.adapter-ethernet", "tile: Internet back -> wired")
    # Wi-Fi in use, cable out: the stand-in starts again from a fixture with Library joined
    fx = copy.deepcopy(fixture.DEFAULT)
    for d in fx["devices"]:
        if d["iface"] == "eth0":
            d["carrier"] = False
            d.pop("active", None)
        if d["iface"] == "wlan0":
            d["active"], d["active_ssid"] = "Library Wi-Fi", "Library"
    with open(S.fixture_path, "w") as f:
        json.dump(fx, f)
    S.stop_nm()
    spin(2.0, lambda: not ctl.snap["running"])
    S.start_nm()
    spin(3.0, lambda: ctl.snap["running"] and (ctl.device("wlan0") or {}).get("state") == 100
         and (ctl.device("wlan0") or {}).get("active_ap"))
    settle()
    spin(0.3)
    t.eq(sp.mid_slot, "network.wifi-3", "Status: Wi-Fi in use (61 % = 3 bars) -> wifi-3")
    t.eq(sp.card.slot, "network.adapter-wifi", "Status card: Wi-Fi")
    t.eq(tiles()["eth0"], "network.adapter-ethernet-off", "tile: cable out -> disconnected")
    t.eq(tiles()["wlan0"], "network.adapter-wifi", "tile: Wi-Fi connected -> wifi-4")
    grab("Status: Wi-Fi, Internet", sp, status_rect())
    shot(win, "icons-status-wifi")
    nm(3)
    t.eq(sp.mid_slot, "network.wifi-3-warn", "Status: Wi-Fi without Internet -> wifi-3-warn")
    t.eq(tiles()["wlan0"], "network.adapter-wifi-warn", "tile: Wi-Fi without Internet -> wifi-4-warn")
    grab("Status: Wi-Fi, no Internet", sp, status_rect())
    grab("Network Connections: cable out, Wi-Fi without Internet", aw.tiles)
    nm(4)
    win.set_page("wifi")
    spin(0.3)
    wl = win.pages["wifi"].list
    got = {k: r.slot for k, (_it, r) in wl.rows.items()}
    t.eq(got, {"HomeNet": "network.wifi-4-lock", "Library": "network.wifi-3-lock", "CafeOpen": "network.wifi-3",
               "Corp": "network.wifi-2-lock", "Neighbour": "network.wifi-1-lock", "": "network.wifi-hidden"},
         "Wi-Fi list: bars by strength, secured rows with the set's lock pictures, open without", got)
    grab("Wi-Fi list", wl)
    stale = []
    for mode in ("light", "dark"):
        use_mode(mode)
        settle()
        ink = QColor(look.C["text"]).name()
        for k, (_it, r) in wl.rows.items():
            if ink not in opaque(r.bars.pixmap()):
                stale.append("%s %r" % (mode, k))
    t.eq(stale, [], "every Wi-Fi row's picture (the hidden-network row too) is redrawn in the look's ink")
    shot(win, "icons-wifi-list")
    aw.close()
    # back to the usual stand-in
    with open(S.fixture_path, "w") as f:
        json.dump(fixture.DEFAULT, f)
    S.stop_nm()
    spin(2.0, lambda: not ctl.snap["running"])
    S.start_nm()
    spin(3.0, lambda: ctl.snap["running"] and (ctl.device("eth0") or {}).get("state") == 100)
    t.eq((ctl.device("eth0") or {}).get("state"), 100, "the usual stand-in is back (eth0 connected)")
    win.set_page("status")

    # the look sheet: every picture at 16 / 24 / 32 / 48, then the windows, dark | light
    ratio = qa.devicePixelRatio() or 1.0
    head = 22
    cols = 7
    rows_n = (len(tray) + cols - 1) // cols
    cell_w, cell_h = 190, 64
    grid = {}
    for mode in ("dark", "light"):
        use_mode(mode)
        img = QImage(int(cols * cell_w * ratio), int((rows_n * cell_h + head) * ratio), QImage.Format.Format_ARGB32)
        img.setDevicePixelRatio(ratio)
        img.fill(QColor(look.C["page"]))
        p = QPainter(img)
        p.setPen(QColor(look.C["page_text"]))
        p.setFont(look.font(8))
        p.drawText(6, 15, "Tray-Net slots at 16 / 24 / 32 / 48 px (%s)" % mode)
        for i, sid in enumerate(tray):
            x, y = (i % cols) * cell_w + 6, head + (i // cols) * cell_h
            px = x
            for z in (16, 24, 32, 48):
                p.drawPixmap(px, y + 48 - z, look.pixmap(sid, z, "text"))
                px += z + 6
            p.drawText(x, y + 60, sid.replace("network.", ""))
        p.end()
        grid[mode] = img
    use_mode("dark")
    gap = 12
    parts = [("", {m: grid[m] for m in grid})] + sheet
    def wh(pic):
        return pic.width() / (pic.devicePixelRatio() or 1.0), pic.height() / (pic.devicePixelRatio() or 1.0)
    col_w = max(wh(pics[m])[0] for _l, pics in parts for m in pics)
    total_h = sum(max(wh(pics[m])[1] for m in pics) + (head if lbl else 0) + gap for lbl, pics in parts)
    out = QImage(int((2 * col_w + 3 * gap) * ratio), int((total_h + gap) * ratio), QImage.Format.Format_ARGB32)
    out.setDevicePixelRatio(ratio)
    out.fill(QColor("#808080"))
    p = QPainter(out)
    p.setFont(look.font(9, bold=True))
    y = gap
    for lbl, pics in parts:
        if lbl:
            p.setPen(QColor("#000000"))
            p.drawText(gap, int(y + 15), lbl)
            y += head
        hmax = 0
        for i, mode in enumerate(("dark", "light")):
            pic = pics[mode]
            if isinstance(pic, QImage):
                p.drawImage(int(gap + i * (col_w + gap)), int(y), pic)
            else:
                p.drawPixmap(int(gap + i * (col_w + gap)), int(y), pic)
            hmax = max(hmax, wh(pic)[1])
        y += hmax + gap
    p.end()
    path = os.path.join(SHOTS, "icons-sheet.png")
    t.ok(out.save(path), "look sheet saved", path)
    print("look sheet: %s" % path)


def gui_placement():
    """User bug 2026-11-20 (Sharing Center always top right): every window reopens at its last place and size, the
    first time centred on the pointer's screen, a saved place off every screen is brought back, a second window of
    the same kind cascades."""
    from nfua_network.ui import placement
    from nfua_common.qt import winstate as qws
    settle()
    area = qws.work_areas()[0]

    def rect(w):
        return (w.x(), w.y(), w.width(), w.height())

    def inside(r):
        return area[0] <= r[0] and area[1] <= r[1] and r[0] + r[2] <= area[0] + area[2] and r[1] + r[3] <= area[1] + area[3]

    for kind, opener, closer in (
            ("main", lambda: shell.open_main("status"), lambda w: w.close()),
            ("adapters", shell.open_adapters, lambda w: w.close()),
            ("props", lambda: shell.open_properties("Wired connection 1"), lambda w: w.reject())):
        w = opener()
        spin(0.2)
        want = (area[0] + 140, area[1] + 90, w.width() + 60, w.height() + 40)
        w.resize(want[2], want[3])
        w.move(want[0], want[1])
        spin(0.2)
        closer(w)
        spin(0.3)
        t.eq(placement.load().get(kind, {}).get("x"), want[0], "%s: its place is saved when it closes" % kind, placement.load().get(kind))
        w2 = opener()
        spin(0.2)
        t.eq(rect(w2), want, "%s: reopens at its last place and size" % kind)
        closer(w2)
        spin(0.2)
    # off every screen (monitor unplugged): back inside the work area
    d = placement.load()
    d["props"] = dict(d["props"], x=area[0] + area[2] + 5000, y=area[1] + area[3] + 3000)
    with open(placement.store_path(), "w") as f:
        json.dump(d, f)
    pd = shell.open_properties("Wired connection 1")
    spin(0.2)
    t.ok(inside(rect(pd)), "a saved place off every screen is brought inside the work area", (rect(pd), area))
    t.eq((pd.width(), pd.height()), (d["props"]["w"], d["props"]["h"]), "and keeps its size")
    # a second window of the same kind cascades: up-left from the lower right corner, else right-down
    pd2 = shell.open_properties("Wired connection 2")
    spin(0.2)
    t.eq((pd2.x() - pd.x(), pd2.y() - pd.y()), (-placement.CASCADE, -placement.CASCADE),
         "at the lower right edge a second Properties window steps left and up", (rect(pd), rect(pd2)))
    pd2.reject()
    pd.move(area[0] + 100, area[1] + 80)
    spin(0.1)
    pd.reject()
    spin(0.2)
    pd = shell.open_properties("Wired connection 1")
    pd2 = shell.open_properties("Wired connection 2")
    spin(0.2)
    t.eq((pd2.x() - pd.x(), pd2.y() - pd.y()), (placement.CASCADE, placement.CASCADE),
         "a second Properties window opens a little right and down", (rect(pd), rect(pd2)))
    pd2.reject()
    pd.reject()
    spin(0.2)
    # first open: centred on the pointer's screen
    d = placement.load()
    d.pop("known", None)
    with open(placement.store_path(), "w") as f:
        json.dump(d, f)
    kn = shell.open_known()
    spin(0.2)
    pa = placement.pointer_area()
    cx, cy = kn.x() + kn.width() // 2, kn.y() + kn.height() // 2
    t.ok(abs(cx - (pa[0] + pa[2] // 2)) <= 2 and abs(cy - (pa[1] + pa[3] // 2)) <= 2,
         "a first open is centred on the pointer's screen", (rect(kn), pa))
    kn.accept()
    spin(0.2)
    t.ok("known" in placement.load(), "and its place is kept from then on")
    clamped = placement.cascade("nothing-open", (area[0] + area[2] - 10, area[1] + area[3] - 10, 400, 300))
    t.ok(inside(clamped), "a rect hanging over the edge is clamped to the work area", clamped)
    shell.open_main("status")                    # as the sections after this one expect
    spin(0.2)


def gui_uaf_callbacks():
    from nfua_network import actions, model
    from nfua_network.ui.wifiui import KnownNetworks, QrDialog, WifiProfileDialog
    from nfua_network.ui.vpnui import ImportDialog
    settle()
    lib = model.find_profile(ctl.snap, "Library Wi-Fi")
    # Closed/deleted WifiProfileDialog callbacks must not open orphaned QrDialog or crash
    dlg = WifiProfileDialog(shell, lib)
    dlg.show()
    spin(0.05)
    dlg.show_pw.setChecked(True)
    dlg._show_qr()
    dlg.close()
    dlg.deleteLater()
    spin(0.3)
    t.ok(top(QrDialog) is None, "closed/deleted WifiProfileDialog never opens orphaned QrDialog")
    # Closed/deleted KnownNetworks QR callback must not open orphaned QrDialog or crash
    kn = KnownNetworks(shell, None)
    kn.show()
    spin(0.05)
    for i in range(kn.list.count()):
        if kn.list.item(i).text().startswith("Library"):
            kn.list.setCurrentRow(i)
            break
    kn._qr()
    kn.close()
    kn.deleteLater()
    spin(0.3)
    t.ok(top(QrDialog) is None, "closed/deleted KnownNetworks never opens orphaned QrDialog")
    # Deleted ImportDialog mid-_read_file and mid-_add must not raise UAF RuntimeError
    files = fixture.write_vpn_files(os.path.join(W, "gui-uaf-vpn"))
    imp = ImportDialog(shell, None, files["wireguard"])
    imp.show()
    imp._read_file()
    imp.close()
    imp.deleteLater()
    spin(0.3)
    t.ok(True, "deleted ImportDialog mid-_read_file exited cleanly")
    imp2 = ImportDialog(shell, None, files["wireguard"])
    imp2.show()
    imp2._read_file()
    spin(3.0, lambda: imp2.details.isVisible())
    imp2.name.setText("WG UAF Close")
    imp2._add()
    imp2.close()
    imp2.deleteLater()
    spin(0.5)
    t.ok(True, "deleted ImportDialog mid-_add exited cleanly")
    p_uaf = model.find_profile(ctl.snap, "WG UAF Close")
    if p_uaf:
        actions.wifi_forget(ctl.client, p_uaf["path"])
        spin(0.2)


def gui_wifi_plaintext():
    from PyQt6.QtCore import Qt
    from nfua_network.ui.wifiui import QrDialog, Row, WifiProfileDialog
    win = shell.open_main("wifi")
    wl = win.pages["wifi"].list
    row = Row(wl, {"ssid": "<b>Evil</b>", "bars": 4, "security": "wpa-psk", "strength": 90, "band": "5 GHz"})
    t.eq(row.name.textFormat(), Qt.TextFormat.PlainText, "Row.name uses PlainText for untrusted SSIDs")
    t.eq(row.name.text(), "<b>Evil</b>", "Row.name preserves HTML SSID literally")
    row_amp = Row(wl, {"ssid": "Cafe & Bar", "bars": 3, "security": "open", "strength": 60})
    t.eq(row_amp.name.textFormat(), Qt.TextFormat.PlainText, "Row.name keeps PlainText with ampersand SSID")
    t.eq(row_amp.name.text(), "Cafe && Bar", "Row.name escapes & via look.amp so accesskeys draws a single &")
    qd = QrDialog({"ssid": "<b>Evil</b>", "security": "WPA", "qr": "WIFI:T:WPA;S:Evil;P:secret;;", "password": "secret"})
    qd_labs = [l for l in qd.findChildren(QLabel) if "<b>Evil</b>" in l.text()]
    t.ok(bool(qd_labs) and all(l.textFormat() == Qt.TextFormat.PlainText for l in qd_labs),
         "QrDialog SSID label uses PlainText")
    pd = WifiProfileDialog(shell, {"id": "<b>Evil</b>", "ssid": "<b>Evil</b>", "security": "wpa-psk",
                                   "autoconnect": False, "hidden": False, "metered": 0, "path": "/x"})
    pd_labs = [l for l in pd.findChildren(QLabel) if "<b>Evil</b>" in l.text()]
    t.ok(len(pd_labs) >= 2 and all(l.textFormat() == Qt.TextFormat.PlainText for l in pd_labs),
         "WifiProfileDialog profile/SSID labels use PlainText")
    row.deleteLater()
    row_amp.deleteLater()
    qd.deleteLater()
    pd.deleteLater()
    shell.open_main("status")
    spin(0.1)


def gui_status_line():
    from nfua_common import cli
    st = json.loads(cli.serve_hook("STATUS", __import__("nfua_network.front", fromlist=["keys"]).keys(),
                                   settings=lambda: shell.cfg.data, apply=None,
                                   state=lambda: {"windows": shell.windows()}) or "{}")
    t.ok("main:status" in st.get("windows", []), "status lists the open windows", st)


for fn in (gui_main, gui_adapters, gui_status, gui_diagnose, gui_properties, gui_wifi, gui_proxy, gui_reset, gui_vpn, gui_hotspot, gui_readonly,
           gui_wifi_power, gui_nm_gone, gui_icons, gui_placement, gui_uaf_callbacks,
           gui_wifi_plaintext, gui_status_line):
    t.section(fn)
ctl.stop()
S.stop()
testing.qt_exit(t)
