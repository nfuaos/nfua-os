"""Both windows on a private hidden screen (run through nfua_hidden, with xfwm4), fed by the
stand-in service (tests/svc_main.py: real ufw in the unshare sandbox, stand-in polkit) on a
private bus: the status page off and on, the network profile, the Turn on dialog (allow list +
listeners), the polkit waiting state and a refusal, Allowed apps, Turn on or off with Block all,
Restore defaults, wf.msc (overview, Inbound / Outbound Rules, filters, New Rule wizard,
Properties with Apply, Enable / Disable / Delete, Monitoring, ruleset, Export List, Export /
Import Policy, Restore Default Policy), the not-installed gate, both looks, the pictures."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402
import sandbox   # noqa: E402

W = os.environ["W"]
BEFORE = sandbox.host_checks()
FX = fixture.start(os.path.join(W, "fw"), stop_pid=os.getpid())
os.environ["NFUA_FIREWALL_BUS_ADDRESS"] = FX.address
os.environ["NFUA_FIREWALL_WATCH_DIR"] = os.path.join(FX.work, "etc_ufw")
NETINFO = os.path.join(W, "netinfo.json")
json.dump({"enp1s0": {"name": "enp1s0", "networks": ["10.1.2.0/24"], "addresses": ["10.1.2.111"],
                       "state": "UP", "gateway": "10.1.2.1"},
           "enp2s0": {"name": "enp2s0", "networks": [], "addresses": [], "state": "DOWN", "gateway": ""}},
          open(NETINFO, "w"))
os.environ["NFUA_FIREWALL_NETINFO"] = NETINFO
SS = os.path.join(W, "ss.txt")
open(SS, "w").write(
    'udp   UNCONN 0      0            0.0.0.0:5353       0.0.0.0:*    users:(("avahi-daemon",pid=885,fd=12))\n'
    'tcp   LISTEN 0      128        127.0.0.1:8787       0.0.0.0:*    users:(("ssh",pid=4832,fd=4))\n'
    'tcp   LISTEN 0      511        127.0.0.1:8080       0.0.0.0:*    users:(("torrent-client",pid=7,fd=8))\n'
    'tcp   LISTEN 0      50           0.0.0.0:51413      0.0.0.0:*    users:(("torrent-client",pid=7,fd=9))\n'
    'udp   UNCONN 0      0            0.0.0.0:51413      0.0.0.0:*    users:(("torrent-client",pid=7,fd=10))\n'
    'tcp   LISTEN 0      5            0.0.0.0:27036      0.0.0.0:*    users:(("game-store",pid=9,fd=40))\n')
os.environ["NFUA_FIREWALL_LISTENERS"] = SS
qb = os.path.join(os.environ["HOME"], ".config", "qBittorrent")    # model.TORRENT_CLIENT_CONFIG (imported below)
os.makedirs(qb, exist_ok=True)
open(os.path.join(qb, "qBittorrent.conf"), "w").write("[BitTorrent]\nSession\\Port=51413\n")
import wire   # noqa: E402  (finds the library)
from nfua_common import paths as _paths   # noqa: E402
os.makedirs(_paths.config_dir(wire.FILES), exist_ok=True)
json.dump({"trusted_hosts": [["Media Server", "10.1.2.22"], ["Other PC", "10.1.2.28"]]},
          open(_paths.config_dir(wire.FILES, "settings.json"), "w"))       # the user's own list (none by default)

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, Qt, QTimer   # noqa: E402
from PyQt6.QtWidgets import QCheckBox, QLabel, QPushButton, QRadioButton, QLineEdit, QComboBox, QTreeWidget, QWidget   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing import wmcheck   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app as appmod   # noqa: E402
import dialogs   # noqa: E402
import model   # noqa: E402
assert os.path.join(*model.TORRENT_CLIENT_CONFIG) == os.path.relpath(os.path.join(qb, "qBittorrent.conf"), os.environ["HOME"])

t = Checks("gui")
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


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
    return bool(cond())


def grab(w, name):
    spin(120)
    return w.grab().save(os.path.join(SHOTS, name))


def child(w, cls, name):
    return w.findChild(cls, name)


def dialog(name, seconds=4.0):
    found = []
    until(lambda: found.append(next((x for x in A.dialogs if x.objectName() == name), None)) or found[-1] is not None,
          seconds)
    return found[-1] if found else None


def settle():
    """Wait for the change in progress and the read after it."""
    until(lambda: A.ctrl.working is None and not A.ctrl.reading, 15)
    spin(150)
    until(lambda: not A.ctrl.reading, 5)


def rule_named(name):
    return next((r for r in (A.ctrl.state.get("rules") or []) if r["name"] == name), None)


qa, A = appmod.build(scale_factor=2.0)
A.ctrl.load_now()
CP = A.open_page("status")
widgets.wait_painted(CP, 5.0)
LOOKS = ("dark", "light")


def status_off():
    t.eq(A.ctrl.installed, True, "the stand-in service is found")
    t.eq((A.ctrl.state["enabled"], A.ctrl.state["rules"]), (False, []), "starts off, no rules")
    sw = child(CP, dialogs.ToggleSwitch, "fwSwitch")
    t.ok(sw is not None and not sw.on and sw.isEnabled(), "main switch at the top: off, usable")
    t.eq(child(CP, QLabel, "fwState").text(), "NFUA Firewall is off", "switch card says off")
    t.eq(child(CP, QLabel, "fwWords").text(), "Off: it has not been set up yet", "never set up, in words")
    t.ok(child(CP, QLabel, "fwWarn") is not None and "vulnerable" in child(CP, QLabel, "fwWarn").text() and
         "first asks" in child(CP, QLabel, "fwWarn").text(), "Windows' warning line, and what turning on will do")
    t.ok(child(CP, QPushButton, "useRecommended") is None, "layout A: no separate 'Update your Firewall settings' box")
    tiles = [x.property("key") for x in CP.findChildren(dialogs.QFrame, "quickTile")]
    t.eq(tiles, ["apps", "advanced", "defaults", "notify"], "four quick links under the switch")
    n = len(FX.polkit_calls())
    sw.click()
    d = dialog("turnOn")
    t.ok(d is not None, "never set up: the switch opens the Turn on dialog with the allow list")
    t.ok(not [c for c in FX.polkit_calls()[n:] if not c["action"].endswith(".read")], "no prompt before the dialog's Turn on")
    d.reject()
    spin(80)
    t.eq(child(CP, QLabel, "netConn_private").text(), "Not connected", "no private network yet (enp1s0 starts as public)")
    t.eq(child(CP, QLabel, "netConn_public").text(), "Connected:", "public network connected (enp1s0)")
    t.ok(child(CP, QLabel, "value_public_1") is not None and child(CP, QLabel, "value_private_1") is None,
         "off: the connected network's line is open by itself, the other one folded")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(CP, "status-off-%s.png" % m), "picture: status page, off (%s)" % m)
    A.set_theme("dark")


def network_profile():
    lab = child(CP, QLabel, "netLink_enp1s0")
    t.ok(lab is not None, "the network line has enp1s0 as a link")
    lab.linkActivated.emit("net:enp1s0")
    d = dialog("networkCategory")
    t.ok(d is not None, "network profile dialog opens")
    n = len(FX.polkit_calls())
    child(d, QRadioButton, "catPrivate").setChecked(True)
    d.strip.buttons["ok"].click()
    settle()
    t.eq(A.ctrl.state["categories"].get("enp1s0"), "private", "enp1s0 is Private now")
    t.ok(any(c["action"].endswith(".change") and c["interactive"] for c in FX.polkit_calls()[n:]),
         "the network profile change asked polkit (.change, interactive)")
    t.eq(child(CP, QLabel, "netConn_private").text(), "Connected:", "Private networks: Connected")


def turn_on():
    FX.polkit(delay=1.2)
    child(CP, dialogs.ToggleSwitch, "fwSwitch").click()
    d = dialog("turnOn")
    t.ok(d is not None, "Turn on dialog opens")
    keys = [p["key"] for p in d.plan]
    t.eq(keys, ["torrent", "upnp", "host:10.1.2.22", "host:10.1.2.28", "gamestore", "lsd"], "allow list asked")
    on = {k for k, cb in d.checks.items() if cb.isChecked()}
    t.eq(on, {"torrent", "upnp", "host:10.1.2.22", "host:10.1.2.28"}, "proposed on: torrent client, UPnP, the two trusted hosts")
    v = {(x["proto"], x["port"]): x["verdict"] for x in d.verdicts}
    t.eq((v[("tcp", 51413)], v[("udp", 51413)], v[("tcp", 8787)], v[("udp", 5353)]),
         ("allowed", "allowed", "not affected", "allowed"), "listeners: Torrent Client allowed, tunnel and mDNS fine")
    t.eq(v[("tcp", 27036)], "blocked, except from some addresses", "the game store's port: only the trusted hosts unless it is ticked")
    d.checks["torrent"].setChecked(False)
    spin(50)
    v = {(x["proto"], x["port"]): x["verdict"] for x in d.verdicts}
    t.eq(v[("tcp", 51413)], "blocked, except from some addresses", "unticking Torrent Client updates the list at once")
    d.checks["torrent"].setChecked(True)
    texts = {k: cb.text() for k, cb in d.checks.items()}
    t.ok("all incoming" in texts["host:10.1.2.22"] and "whole host" in texts["host:10.1.2.28"],
         "the trusted hosts spelled out as whole-host allows", texts)
    cmds = [x.text() for x in d.findChildren(QLabel) if x.property("cmd")]
    t.ok("ufw allow in on enp1s0 from 10.1.2.22 to any comment 'Media Server'" in cmds and len(cmds) >= 7,
         "each allow rule shows its exact ufw command", cmds)
    t.ok(not d.details.isVisible(), "details folded")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(d, "turn-on-dialog-%s.png" % m), "picture: Turn on dialog (%s)" % m)
    d.toggle_details()
    spin(80)
    t.ok(d.details.isVisible() and d.sysctl_tree.topLevelItemCount() == len(d.sysctl["keys"]) > 0,
         "details: ufw's sysctl settings against now")
    dtexts = " ".join(x.text() for x in d.details.findChildren(QLabel))
    t.ok("every boot while the firewall is on" in dtexts and "hold while the firewall is on" in dtexts and
         "until the next restart" not in dtexts,
         "sysctl wording: re-applied at every boot while on", dtexts[:200])
    d.findChild(QWidget, "turnOnScroll").verticalScrollBar().setValue(10 ** 6)
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        d.findChild(QWidget, "turnOnScroll").verticalScrollBar().setValue(10 ** 6)
        spin(60)
        t.ok(grab(d, "turn-on-details-%s.png" % m), "picture: Turn on dialog, details (%s)" % m)
    A.set_theme("dark")
    d.findChild(QWidget, "turnOnScroll").verticalScrollBar().setValue(0)
    n = len(FX.polkit_calls())
    d.strip.buttons["on"].click()
    t.ok(until(lambda: A.ctrl.working is not None, 3), "change waiting for permission")
    t.ok(CP.busy_bar.isVisible() and "waiting for your permission" in CP.busy_text.text(), "busy bar while polkit asks")
    t.ok(grab(CP, "polkit-waiting-dark.png"), "picture: waiting for the polkit prompt (dark)")
    settle()
    FX.polkit()
    k = [c for c in FX.polkit_calls()[n:] if not c["action"].endswith(".read")]
    t.ok(len(k) == 1 and k[0]["action"].endswith(".switch") and k[0]["interactive"], "Turn on = one .switch prompt", k)
    st = A.ctrl.state
    t.eq((st["enabled"], st["status"]), (True, "active"), "firewall on (sandbox)")
    names = sorted(r["name"] for r in st["rules"])
    t.eq(names, ["Media Server", "Other PC", "Torrent Client", "UPnP discovery replies"], "the four rules came first")
    t.ok(not CP.busy_bar.isVisible(), "busy bar gone")
    CP.user_expanded.clear()
    CP.rebuild()
    t.ok(child(CP, QLabel, "value_private_1") is None and child(CP, QLabel, "value_public_1") is None,
         "on, nothing needs attention: both network lines folded to one line")
    t.eq(child(CP, QLabel, "netState_private").text(), "Firewall on", "Private line says: Firewall on")
    t.eq(child(CP, QLabel, "fwWords").text(), "On: blocking new incoming connections except allowed apps", "on, in words")
    child(CP, QPushButton, "expand_private").click()
    spin(60)
    t.ok(child(CP, QLabel, "value_private_1") is not None and child(CP, QLabel, "value_private_1").text() == "On",
         "the chevron opens the details: state On")
    child(CP, QPushButton, "expand_private").click()
    spin(60)
    t.ok(child(CP, QLabel, "value_private_1") is None, "and folds them again")
    sw = child(CP, dialogs.ToggleSwitch, "fwSwitch")
    t.ok(sw is not None and sw.on and child(CP, QLabel, "fwSwitchWord").text() == "On", "main switch: On")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(CP, "status-on-%s.png" % m), "picture: status page, on (%s)" % m)
    A.set_theme("dark")


def allowed_apps():
    CP.nav_link("apps")
    spin(100)
    t.eq(CP.page, "apps", "Allowed apps page")
    rows = CP.app_rows
    q = rows["app:Torrent Client"][0]
    t.eq((q.checkState(1), q.checkState(2)), (Qt.CheckState.Checked, Qt.CheckState.Unchecked), "Torrent Client: Private ticked")
    t.ok(not (q.flags() & Qt.ItemFlag.ItemIsEnabled), "boxes locked until Change settings")
    child(CP, QPushButton, "changeSettings").click()
    spin(80)
    s = CP.app_rows["app:Game Store Streaming"][0]
    t.ok(bool(s.flags() & Qt.ItemFlag.ItemIsEnabled), "Change settings unlocks the boxes")
    for k in ("app:File and Printer Sharing", "app:Network Discovery"):
        it = CP.app_rows[k][0]
        t.ok(it.checkState(1) == Qt.CheckState.Unchecked and it.checkState(2) == Qt.CheckState.Unchecked,
             "%s listed, off by default" % k[4:])
    s.setCheckState(1, Qt.CheckState.Checked)
    spin(50)
    t.ok(CP.changed_apps() and CP.changed_apps()[0][0] == "app:Game Store Streaming", "the tick is remembered")
    for m in LOOKS:
        A.set_theme(m)
        spin(120)
        t.ok(grab(CP, "allowed-apps-%s.png" % m), "picture: Allowed apps (%s)" % m)
    A.set_theme("dark")
    t.ok(CP.app_rows["app:Game Store Streaming"][0].checkState(1) == Qt.CheckState.Checked, "tick kept across a restyle")
    child(CP, QPushButton, "appsOk").click()
    settle()
    st = A.ctrl.state
    r = [x for x in st["rules"] if x.get("app") == "Game Store Streaming" and x["enabled"]]
    t.ok(r and r[0]["profiles"] == ["private"] and r[0]["remote_addresses"] == ["10.1.2.0/24"],
         "Game Store Streaming allowed on Private, local subnet only", r)
    CP.nav_link("apps")
    spin(60)
    t.eq(CP.app_rows["app:Game Store Streaming"][0].checkState(1), Qt.CheckState.Checked, "and shown ticked")
    child(CP, QPushButton, "changeSettings").click()
    spin(50)
    CP.app_rows["app:File and Printer Sharing"][0].setCheckState(1, Qt.CheckState.Checked)
    child(CP, QPushButton, "appsOk").click()
    settle()
    r = [x for x in A.ctrl.state["rules"] if x.get("app") == "File and Printer Sharing" and x["enabled"]]
    t.ok(r and r[0]["remote_addresses"] == ["10.1.2.0/24"], "File and Printer Sharing ticked: LAN only", r)
    t.ok("allow tcp 445 0.0.0.0/0 any 10.1.2.0/24" in open(os.path.join(FX.work, "etc_ufw", "user.rules")).read(),
         "ufw has SMB from the LAN only")
    t.eq(CP.page, "status", "OK goes back to the status page")
    # Allow another app
    CP.nav_link("apps")
    child(CP, QPushButton, "changeSettings").click()
    spin(50)
    child(CP, QPushButton, "allowAnother").click()
    d = dialog("addApp")
    t.ok(d is not None, "Add an app dialog")
    child(d, QLineEdit, "addAppPath").setText("/usr/bin/syncthing")
    child(d, QLineEdit, "addAppName").setText("Syncthing")
    child(d, QLineEdit, "addAppPorts").setText("22000")
    d.strip.buttons["add"].click()
    settle()
    t.ok(rule_named("Syncthing") is not None and rule_named("Syncthing")["local_ports"] == "22000" and
         rule_named("Syncthing")["program"] == "/usr/bin/syncthing", "another app allowed by its ports")
    t.ok("rule:" + rule_named("Syncthing")["id"] in CP.app_rows, "it is listed in Allowed apps")
    # a refusal
    FX.polkit(change="no")
    child(CP, QPushButton, "changeSettings").click()
    spin(50)
    it = CP.app_rows["app:CUPS"][0]
    it.setCheckState(1, Qt.CheckState.Checked)
    child(CP, QPushButton, "appsOk").click()
    settle()
    m = dialog("message")
    t.ok(m is not None and "permission was not given" in m.text.text(), "polkit 'no': the window says so")
    for mm in LOOKS:
        A.set_theme(mm)
        spin(100)
        t.ok(grab(m, "polkit-refused-%s.png" % mm), "picture: refused by polkit (%s)" % mm)
    A.set_theme("dark")
    m.press("ok")
    FX.polkit()
    t.ok(not any(r.get("app") == "CUPS" and r["enabled"] for r in A.ctrl.state["rules"]), "nothing changed after 'no'")
    child(CP, QPushButton, "appsCancel").click()
    spin(50)
    # --allow-port: the Event Viewer's "Allow access"
    d = A.allow_port({"proto": "tcp", "port": "51413", "name": "torrent-client", "program": ""})
    t.ok(d is not None and d.objectName() == "addApp" and CP.page == "apps", "--allow-port opens Allowed apps + Add an app")
    t.ok(child(d, QLabel, "addAppCovered") is not None and "Torrent Client" in child(d, QLabel, "addAppCovered").text(),
         "says when a rule already allows that port")
    d.reject()
    spin(50)
    d = A.allow_port({"proto": "udp", "port": "8000:8010", "name": "Test Game", "program": "/usr/games/testgame"})
    t.eq((child(d, QLineEdit, "addAppName").text(), child(d, QLineEdit, "addAppPorts").text(),
          child(d, QComboBox, "addAppProtocol").currentData(), child(d, QLineEdit, "addAppPath").text()),
         ("Test Game", "8000-8010", "udp", "/usr/games/testgame"), "Add an app filled in from --allow-port")
    t.ok("blocked some features of Test Game (UDP 8000-8010)" in child(d, QLabel, "addAppBlocked").text(),
         "the blocked-app sentence")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(d, "allow-access-%s.png" % m), "picture: Add an app from Allow access (%s)" % m)
    A.set_theme("dark")
    n = len(FX.polkit_calls())
    d.strip.buttons["add"].click()
    settle()
    r = rule_named("Test Game")
    t.ok(r and r["protocol"] == "udp" and r["local_ports"] == "8000:8010" and r["profiles"] == ["private"] and
         r["program"] == "/usr/games/testgame" and r["group"] == "Allowed apps", "Add made the rule", r)
    t.ok(any(c["action"].endswith(".change") and c["interactive"] for c in FX.polkit_calls()[n:]),
         "only after polkit's prompt (.change)")
    phone_link()


def phone_link():
    """NFUA Phone Link's "Allow through firewall": --page apps --allow-port any/1714-1764 --name "Phone Link"."""
    def ours():
        return [r for r in A.ctrl.state["rules"] if r.get("app") == "NFUA Phone Link" or "1714" in r.get("local_ports", "")]

    def asks():             # polkit questions about a change (reads ask too, without a prompt)
        return [c for c in FX.polkit_calls() if not c["action"].endswith(".read")]
    t.ok(not ours(), "no Phone Link rule before")
    n = len(asks())
    d = A.allow_port({"proto": "any", "port": "1714:1764", "name": "Phone Link", "program": ""})
    t.ok(d is not None and d.objectName() == "addApp" and CP.page == "apps", "Phone Link: Allowed apps + Add an app")
    t.eq((child(d, QLineEdit, "addAppName").text(), child(d, QLineEdit, "addAppPorts").text(),
          child(d, QComboBox, "addAppProtocol").currentData(), child(d, QLineEdit, "addAppPath").text()),
         ("Phone Link", "1714-1764", "any", ""), "pre-filled exactly: Phone Link, TCP and UDP 1714-1764")
    t.ok(child(d, QLineEdit, "addAppPorts").isReadOnly() and not child(d, QComboBox, "addAppProtocol").isEnabled()
         and child(d, QLineEdit, "addAppName").isReadOnly(), "the profile's ports cannot be edited there")
    lan = child(d, QLabel, "addAppLanOnly")
    t.ok(lan is not None and "Local network only" in lan.text() and "NFUA Phone Link" in lan.text()
         and "never from anywhere" in lan.text(), "says: local network only, the NFUA Phone Link profile",
         lan and lan.text())
    t.ok("Phone Link uses TCP and UDP 1714-1764" in child(d, QLabel, "addAppBlocked").text() and
         "NFUA Firewall" in child(d, QLabel, "addAppBlocked").text(), "NFUA wording")
    t.ok(child(d, QLabel, "addAppCovered") is None, "not allowed yet")
    t.ok(not ours() and len(asks()) == n, "opening it changed nothing and asked nothing")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(d, "phone-link-allow-%s.png" % m), "picture: Allow Phone Link (%s)" % m)
    A.set_theme("dark")
    d.reject()
    settle()
    t.ok(not ours() and len(asks()) == n, "Cancel: nothing changed, polkit never asked", asks()[n:])
    d = A.allow_port({"proto": "any", "port": "1714:1764", "name": "Phone Link", "program": ""})
    d.strip.buttons["add"].click()
    settle()
    r = ours()
    t.ok(len(r) == 1 and r[0].get("app") == "NFUA Phone Link" and r[0]["name"] == "NFUA Phone Link" and
         r[0]["enabled"] and r[0]["profiles"] == ["private"] and r[0]["remote_addresses"] == ["10.1.2.0/24"],
         "Add ticked the NFUA Phone Link profile: Private, from the local subnet only", r)
    t.ok(any(c["action"].endswith(".change") and c["interactive"] for c in asks()[n:]),
         "only after polkit's prompt (.change)")
    row = CP.app_rows.get("app:NFUA Phone Link")
    t.ok(row is not None and row[1]["private"] and not row[1]["public"], "listed in Allowed apps, Private ticked")
    d = A.allow_port({"proto": "any", "port": "1714:1764", "name": "Phone Link", "program": ""})
    c = child(d, QLabel, "addAppCovered")
    t.ok(c is not None and "NFUA Phone Link" in c.text(), "a second time: says it is already allowed")
    d.reject()
    settle()
    # an older install without the profile: no port rule from anywhere, Add is off
    saved = A.ctrl.state["profiles"]
    A.ctrl.state["profiles"] = [p for p in saved if p["name"] != "NFUA Phone Link"]
    d = A.allow_port({"proto": "any", "port": "1714:1764", "name": "Phone Link", "program": ""})
    lan = child(d, QLabel, "addAppLanOnly")
    t.ok(lan is not None and "not installed yet" in lan.text() and not d.strip.buttons["add"].isEnabled(),
         "profile not installed: says so, Add is off", lan and lan.text())
    d.add()
    t.ok(d.fields is None and d.isVisible(), "and Add does nothing")
    d.reject()
    A.ctrl.state["profiles"] = saved
    settle()
    CP.ctrl.change("Untick Phone Link", lambda c: c.set_allowed_app("app:NFUA Phone Link", False, False), quiet_ok=True)
    settle()
    t.ok(not [r for r in ours() if r["enabled"]], "unticked again (cleanup)")


def block_all():
    CP.nav_link("onoff")
    spin(80)
    t.eq(CP.page, "onoff", "Customize settings page")
    t.ok(child(CP, QRadioButton, "on_private").isChecked(), "Turn on selected")
    child(CP, QCheckBox, "block_private").setChecked(True)
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(CP, "customize-%s.png" % m), "picture: Customize settings (%s)" % m)
    A.set_theme("dark")
    t.ok(child(CP, QCheckBox, "block_private").isChecked(), "block-all tick kept across a restyle")
    n = len(FX.polkit_calls())
    FX.polkit(delay=1.2)
    A.set_theme("light")
    spin(80)
    child(CP, QPushButton, "onoffOk").click()
    t.ok(until(lambda: A.ctrl.working is not None, 3) and CP.busy_bar.isVisible(), "busy bar while polkit asks (light)")
    t.ok(grab(CP, "polkit-waiting-light.png"), "picture: waiting for the polkit prompt (light)")
    settle()
    FX.polkit()
    A.set_theme("dark")
    t.eq(A.ctrl.state["block_all"]["private"], True, "Block all incoming (Private) on")
    t.ok(FX.polkit_calls()[n:][0]["action"].endswith(".switch"), "block all = .switch")
    CP.user_expanded.clear()
    CP.rebuild()
    lab = child(CP, QLabel, "value_private_2")
    t.ok(lab is not None and "including those in the list of allowed apps" in lab.text(),
         "block all: the private line opens by itself and says so")
    t.eq(child(CP, QLabel, "netState_private").text(), "Firewall on, blocking all", "and its one line says so")
    CP.nav_link("onoff")
    child(CP, QCheckBox, "block_private").setChecked(False)
    child(CP, QCheckBox, "notify_public").setChecked(False)
    child(CP, QPushButton, "onoffOk").click()
    settle()
    t.eq(A.ctrl.state["block_all"]["private"], False, "block all off again")
    t.eq(A.cfg.data.get("notify_public"), False, "notify setting saved (app's own setting)")


def main_switch():
    CP.show_page("status")
    spin(80)
    card = child(CP, dialogs.ToggleSwitch, "fwSwitch").parentWidget()
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        card = child(CP, dialogs.ToggleSwitch, "fwSwitch").parentWidget()
        t.ok(grab(card, "switch-on-%s.png" % m), "picture: main switch on (%s)" % m)
    A.set_theme("dark")
    # off: polkit, no dialog
    FX.polkit(delay=1.0)
    n = len(FX.polkit_calls())
    child(CP, dialogs.ToggleSwitch, "fwSwitch").click()
    t.ok(until(lambda: A.ctrl.working is not None, 3), "turning off waits for permission")
    sw = child(CP, dialogs.ToggleSwitch, "fwSwitch")
    t.ok(sw.pending is False and not sw.isEnabled(), "the switch shows the asked-for position while polkit asks")
    t.ok(grab(CP, "switch-waiting-dark.png"), "picture: switch waiting for polkit (dark)")
    settle()
    FX.polkit()
    k = [c for c in FX.polkit_calls()[n:] if not c["action"].endswith(".read")]
    t.ok(len(k) == 1 and k[0]["action"].endswith(".switch") and k[0]["interactive"], "off = one .switch prompt", k)
    t.eq(A.ctrl.state["enabled"], False, "the switch turned it off")
    t.ok(not A.dialogs, "no dialog for turning off")
    t.eq(child(CP, QLabel, "fwState").text(), "NFUA Firewall is off", "card: off")
    t.ok("rules you have" in child(CP, QLabel, "fwWarn").text(), "says it will use the existing rules")
    t.ok(child(CP, QLabel, "value_private_1") is not None, "off on a connected network: its line opens by itself")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        card = child(CP, dialogs.ToggleSwitch, "fwSwitch").parentWidget()
        t.ok(grab(card, "switch-off-%s.png" % m), "picture: main switch off (%s)" % m)
        t.ok(grab(CP, "status-switch-off-%s.png" % m), "picture: status page with the switch off (%s)" % m)
    A.set_theme("dark")
    # on again: the existing rules, no dialog
    n = len(FX.polkit_calls())
    child(CP, dialogs.ToggleSwitch, "fwSwitch").click()
    settle()
    k = [c for c in FX.polkit_calls()[n:] if not c["action"].endswith(".read")]
    t.ok(not any(x.objectName() == "turnOn" for x in A.dialogs) and len(k) == 1 and k[0]["action"].endswith(".switch"),
         "set up already: the switch turns it on directly (one .switch prompt)", k)
    t.eq(A.ctrl.state["enabled"], True, "on again")
    t.ok(rule_named("Media Server") is not None, "with the rules it had")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(CP, "status-switch-on-%s.png" % m), "picture: status page with the switch on (%s)" % m)
    A.set_theme("dark")
    # refused
    FX.polkit(switch="no")
    child(CP, dialogs.ToggleSwitch, "fwSwitch").click()
    settle()
    m = dialog("message")
    t.ok(m is not None and "permission was not given" in m.text.text(), "refused: the window says so")
    if m:
        m.press("ok")
    FX.polkit()
    t.ok(A.ctrl.state["enabled"] and child(CP, dialogs.ToggleSwitch, "fwSwitch").on, "refused: still on, switch on")
    # a change outside the window: `sudo ufw disable` in a terminal (real ufw in the sandbox)
    t.ok(os.path.join(FX.work, "etc_ufw", "ufw.conf") in A.status()["watching"], "ufw.conf is watched")
    reads, ev = A.ctrl.reads, A.ctrl.outside_events
    rc, out, err = FX.ufw("disable")
    t.eq(rc, 0, "ufw disable (behind the window's back)", err)
    t.ok(until(lambda: A.ctrl.state.get("enabled") is False, 6), "the open window follows ufw disable by itself")
    t.ok(A.ctrl.outside_events > ev and A.ctrl.reads > reads, "through the watch (no polling)")
    t.ok(not child(CP, dialogs.ToggleSwitch, "fwSwitch").on and
         child(CP, QLabel, "fwState").text() == "NFUA Firewall is off", "switch and words follow")
    rc, out, err = FX.ufw("--force", "enable")
    t.ok(until(lambda: A.ctrl.state.get("enabled") is True, 6), "and ufw enable")
    spin(300)
    t.ok(child(CP, dialogs.ToggleSwitch, "fwSwitch").on, "switch on again")
    # coming to the front reads again (at most every 2 s)
    A.ctrl.last_read = 0.0
    r0, a0 = A.ctrl.reads, A.ctrl.activations
    A.ctrl.activated()
    t.ok(until(lambda: A.ctrl.reads > r0, 4) and A.ctrl.activations == a0 + 1, "window activation reads again")
    A.ctrl.activated()
    t.eq(A.ctrl.activations, a0 + 1, "but not twice within 2 s")
    # the gate greys it with the reason
    A.ctrl.installed = False
    CP.rebuild()
    sw = child(CP, dialogs.ToggleSwitch, "fwSwitch")
    t.ok(not sw.isEnabled() and "install.py" in sw.toolTip(), "not installed: switch greyed with the reason")
    A.ctrl.installed = True
    CP.rebuild()
    t.ok(any(x.objectName() == "nav_onoff" for x in CP.findChildren(QLabel)),
         "'Turn NFUA Firewall on or off' stays in the left column")
    # the quick links
    for key, page in (("apps", "apps"), ("defaults", "defaults"), ("notify", "onoff")):
        CP.show_page("status")
        spin(40)
        tile = [x for x in CP.findChildren(dialogs.QFrame, "quickTile") if x.property("key") == key][0]
        tile.fn()
        spin(60)
        t.eq(CP.page, page, "quick link %s opens %s" % (key, page))
    CP.show_page("status")
    spin(40)
    tile = [x for x in CP.findChildren(dialogs.QFrame, "quickTile") if x.property("key") == "advanced"][0]
    tile.fn()
    spin(200)
    t.ok(A.adv is not None and A.adv.isVisible(), "quick link Advanced settings opens wf.msc")
    A.adv.close()
    A.adv = None
    CP.show_page("status")
    widgets.raise_window(CP)
    spin(80)


def advanced():
    global ADV
    ADV = A.open_advanced()
    widgets.wait_painted(ADV, 5.0)
    t.eq(ADV.node, "root", "wf.msc opens on the root overview")
    for m in LOOKS:
        A.set_theme(m)
        spin(120)
        t.ok(grab(ADV, "wfmsc-overview-%s.png" % m), "picture: wf.msc overview (%s)" % m)
    A.set_theme("dark")
    ADV.select_node("in")
    spin(100)
    names = [ADV.list.topLevelItem(i).text(0) for i in range(ADV.list.topLevelItemCount())]
    for n in ("Media Server", "Other PC", "Torrent Client", "UPnP discovery replies", "Game Store Streaming",
              "DHCP client (DHCP-In)"):
        t.ok(n in names, "Inbound Rules lists " + n, names)
    row = ADV.rows_by_id[rule_named("Torrent Client")["id"]]
    t.eq((row["profile"], row["action"], row["protocol"], row["local_port"]), ("Private", "Allow", "TCP + UDP", "51413"),
         "Torrent Client row columns")
    for m in LOOKS:
        A.set_theme(m)
        spin(120)
        t.ok(grab(ADV, "wfmsc-inbound-%s.png" % m), "picture: Inbound Rules (%s)" % m)
    A.set_theme("dark")
    # filters
    ADV.set_filter("profile", "public")
    t.ok(all(ADV.list.topLevelItem(i).text(2) in ("All", "Public") for i in range(ADV.list.topLevelItemCount())),
         "Filter by Public Profile")
    ADV.set_filter("state", "disabled")
    t.eq(ADV.list.topLevelItemCount(), 0, "Filter by Disabled: none")
    ADV.clear_filters()
    t.ok(ADV.list.topLevelItemCount() >= 6, "Clear All Filters")
    t.ok("Filtered" not in ADV.head.text(), "no filter text")
    # wizard: a port rule
    d = ADV.new_rule()
    t.ok(d.objectName() == "wizard" and d.windowTitle() == "New Inbound Rule Wizard", "New Inbound Rule Wizard")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(d, "wizard-type-%s.png" % m), "picture: wizard Rule Type (%s)" % m)
    A.set_theme("dark")
    child(d, QRadioButton, "type_port").setChecked(True)
    d.go(1)
    t.eq(d.flow()[d.at], "protocol", "Port -> Protocol and Ports")
    d.proto.setCurrentIndex(d.proto.findData("tcp"))
    d.lport.setText("8080, 8443-8444")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(d, "wizard-ports-%s.png" % m), "picture: wizard Protocol and Ports (%s)" % m)
    A.set_theme("dark")
    d.go(1)
    t.eq(d.flow()[d.at], "action", "-> Action")
    d.go(1)
    child(d, QCheckBox, "profile_public").setChecked(False)
    d.go(1)
    t.eq(d.flow()[d.at], "name", "-> Name")
    d.name.setText("Web test")
    d.strip.buttons["finish"].click()
    settle()
    r = rule_named("Web test")
    t.ok(r and r["local_ports"] == "8080,8443:8444" and r["protocol"] == "tcp" and r["profiles"] == ["private"],
         "wizard made the rule (ports, protocol, profile)", r)
    tuples = open(os.path.join(FX.work, "etc_ufw", "user.rules")).read()
    t.ok("allow tcp 8080,8443:8444 0.0.0.0/0 any 0.0.0.0/0 in_enp1s0" in tuples, "and ufw has it (sandbox)")
    # wizard checks
    d = ADV.new_rule()
    child(d, QRadioButton, "type_port").setChecked(True)
    d.go(1)
    d.proto.setCurrentIndex(d.proto.findData("tcp"))
    d.lport.setText("99999")
    d.go(1)
    t.ok("65535" in d.error.text() and d.flow()[d.at] == "protocol", "bad port stops the wizard with the reason")
    d.reject()
    # Properties
    spin(100)
    pd = ADV.properties(r["id"])
    t.ok(pd is not None and pd.objectName() == "properties", "Properties dialog")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(pd, "properties-general-%s.png" % m), "picture: Properties General (%s)" % m)
        pd.tabs.setCurrentIndex(2)
        spin(60)
        t.ok(grab(pd, "properties-ports-%s.png" % m), "picture: Properties Protocols and Ports (%s)" % m)
        pd.tabs.setCurrentIndex(0)
    A.set_theme("dark")
    pd.lport.setText("8081")
    pd.desc.setPlainText("changed in Properties")
    pd.strip.buttons["apply"].click()
    settle()
    r = rule_named("Web test")
    t.ok(r and r["local_ports"] == "8081" and r["description"] == "changed in Properties", "Apply changed the rule", r)
    pd.reject()
    # disable / enable / delete
    ADV.select_node("in")
    spin(80)
    for i in range(ADV.list.topLevelItemCount()):
        it = ADV.list.topLevelItem(i)
        it.setSelected(it.text(0) == "Web test")
    spin(50)
    t.ok("disable" in ADV.pane.rows, "Actions pane offers Disable Rule")
    ADV.pane.rows["disable"].click()
    settle()
    t.eq(rule_named("Web test")["enabled"], False, "Disable Rule")
    t.ok("8081" not in open(os.path.join(FX.work, "etc_ufw", "user.rules")).read(), "disabled rule left ufw")
    ADV.do_action("enable")
    settle()
    t.eq(rule_named("Web test")["enabled"], True, "Enable Rule")
    ADV.do_action("delete")
    q = dialog("question")
    t.ok(q is not None and "Web test" in q.text.text(), "Delete asks first")
    q.press("yes")
    settle()
    t.ok(rule_named("Web test") is None, "deleted")
    # built-in rows are read-only
    for i in range(ADV.list.topLevelItemCount()):
        it = ADV.list.topLevelItem(i)
        it.setSelected(it.text(0) == "DHCP client (DHCP-In)")
    spin(50)
    t.ok(not ADV.acts["delete"].isEnabled(), "a built-in rule cannot be deleted")
    # outbound
    ADV.select_node("out")
    d = ADV.new_rule()
    t.eq(d.windowTitle(), "New Outbound Rule Wizard", "outbound wizard")
    child(d, QRadioButton, "type_custom").setChecked(True)
    d.go(1)
    child(d, QRadioButton, "allPrograms").setChecked(True)
    d.go(1)
    d.proto.setCurrentIndex(d.proto.findData("tcp"))
    d.rport.setText("25")
    d.go(1)
    t.eq(d.flow()[d.at], "scope", "custom -> Scope")
    d.scope["remote"][2].setText("203.0.113.0/24")
    d.scope["remote"][1].setChecked(True)
    d.go(1)
    child(d, QRadioButton, "action_deny").setChecked(True)
    d.go(1)
    d.go(1)
    d.name.setText("Block SMTP out")
    d.strip.buttons["finish"].click()
    settle()
    r = rule_named("Block SMTP out")
    t.ok(r and r["direction"] == "out" and r["action"] == "deny" and r["remote_addresses"] == ["203.0.113.0/24"],
         "outbound custom block rule", r)
    ADV.select_node("out")
    spin(60)
    t.ok(ADV.list.topLevelItemCount() == 1, "Outbound Rules lists it")
    # monitoring
    ADV.select_node("monitoring")
    spin(80)
    t.ok(ADV.stack.currentWidget() is ADV.overview, "Monitoring overview")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(ADV, "wfmsc-monitoring-%s.png" % m), "picture: Monitoring (%s)" % m)
    A.set_theme("dark")
    ADV.select_node("monitor_fw")
    spin(80)
    t.ok(ADV.list.topLevelItemCount() >= 5, "Monitoring > Firewall: the active rules")
    tv = ADV.show_ruleset()
    t.ok("Status: active" in tv.findChild(dialogs.QPlainTextEdit, "ruleset").toPlainText(), "current ruleset text")
    tv.accept()
    # export list / policy, import, restore
    ADV.select_node("in")
    spin(60)
    path = os.path.join(W, "inbound.txt")
    n = ADV.export_list_to(path)
    t.ok(n >= 6 and open(path).read().startswith("Name\tGroup\tProfile"), "Export List (tab delimited)")
    pol = os.path.join(W, "policy.json")
    t.ok(ADV.export_policy_to(pol) and json.load(open(pol))["format"] == "nfua-firewall-policy", "Export Policy")
    m = dialog("message")
    if m:
        m.press("ok")
    before = sorted(r["name"] for r in A.ctrl.state["rules"])
    ADV.import_policy_from(pol)
    q = dialog("question")
    t.ok(q is not None and "overwrite" in q.text.text(), "Import asks first")
    q.press("yes")
    settle()
    t.eq(sorted(r["name"] for r in A.ctrl.state["rules"]), before, "Import Policy brings the same rules back")
    t.ok(A.ctrl.state["enabled"], "still on after import")
    # firewall properties
    fp = ADV.fw_properties()
    for mm in LOOKS:
        A.set_theme(mm)
        spin(100)
        t.ok(grab(fp, "fw-properties-%s.png" % mm), "picture: firewall Properties (%s)" % mm)
    A.set_theme("dark")
    fp.logging.setCurrentIndex(fp.logging.findData("medium"))
    fp.strip.buttons["ok"].click()
    settle()
    t.eq(A.ctrl.state["logging"], "medium", "Properties: logging medium")


def gate_and_restore():
    A.ctrl.outdated = True
    CP.show_page("status")
    note = child(CP, QLabel, "cpNote")
    t.ok(note is not None and "install.py --helper again" in note.text(), "an outdated installed service is shown")
    A.ctrl.outdated = None
    A.ctrl.installed = False
    CP.show_page("defaults")
    b = child(CP, QPushButton, "restoreDefaults")
    t.ok(b is not None and not b.isEnabled() and "install.py" in b.toolTip(), "not installed: shield button greyed with the reason")
    A.ctrl.installed = True
    CP.rebuild()
    b = child(CP, QPushButton, "restoreDefaults")
    t.ok(b.isEnabled(), "installed: enabled")
    b.click()
    q = dialog("question")
    t.ok(q is not None, "Restore defaults asks first")
    q.press("yes")
    settle()
    st = A.ctrl.state
    t.eq((st["enabled"], st["rules"]), (False, []), "restored: off, no rules")
    m = dialog("message")
    t.ok(m is not None and "backups" in m.text.text(), "says where the old rules were saved")
    if m:
        m.press("ok")
    t.eq(CP.page, "status", "back on the status page")
    t.eq(child(CP, QLabel, "fwWords").text(), "Off: it has not been set up yet", "off again, not set up")


def troubleshoot():
    CP.nav_link("troubleshoot")
    spin(80)
    tree = child(CP, QTreeWidget, "listeners")
    t.ok(tree is not None and tree.topLevelItemCount() == 6, "Troubleshoot lists the listening sockets")
    for m in LOOKS:
        A.set_theme(m)
        spin(100)
        t.ok(grab(CP, "troubleshoot-%s.png" % m), "picture: Troubleshoot (%s)" % m)
    A.set_theme("dark")


def window_manager():
    wmcheck.maximize_restore(t, CP, tracker=CP.track)
    wmcheck.raise_from_behind(t, ADV)


def status_fields():
    s = A.status()
    t.ok(s["visible"] and s["windows"] == {"cpl": True, "advanced": True}, "status: both windows", s["windows"])
    t.eq(s["changes_allowed"], True, "status: changes allowed (stand-in)")
    t.ok(any(h[1] == "NotAuthorized" for h in A.ctrl.history), "the refusal is in the history")
    t.ok(len(s["changes"]) <= 10 and s["changes"], "status: the last changes")
    t.ok(s.get("theme") in ("dark", "light"), "status: theme fields")
    log = open(os.path.join(os.environ["HOME"], ".local", "share", "nfua", "firewall", "changes.log")).read()
    t.ok("Turn on NFUA Firewall\tdone" in log and "\tdenied" in log, "app changes.log has done and denied lines")


ADV = None
for fn in (status_off, network_profile, turn_on, allowed_apps, block_all, main_switch, advanced, gate_and_restore,
           troubleshoot,
           window_manager, status_fields):
    t.section(fn)
for w in A.windows():
    w.close()
FX.stop()
t.eq(sandbox.host_checks(), BEFORE, "host untouched (ufw files, sysctls, netns)")
from nfua_common.qt import leave   # noqa: E402
leave.leave(t.finish())             # never Qt's own teardown (it can crash after everything passed)
