"""Wave B2 polish on a private hidden 1366x768 screen at 100 % (nfua_hidden --screen 1366x768
--scale 1), fed by the stand-in service (tests/svc_main.py through tests/fixture.py): both windows,
every page and every dialog fit the work area (X5); names the user chose (trusted hosts, rule
names, rule groups) keep their "&" in check boxes, buttons and menus (X3); no fixed font family in
the style sheet (X2). Never touches :0, the real ufw or the system bus."""

import json
import os
import re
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
                       "state": "UP", "gateway": "10.1.2.1"}}, open(NETINFO, "w"))
os.environ["NFUA_FIREWALL_NETINFO"] = NETINFO
SS = os.path.join(W, "ss.txt")
open(SS, "w").write('tcp   LISTEN 0      128        127.0.0.1:8787       0.0.0.0:*    users:(("ssh",pid=4832,fd=4))\n')
os.environ["NFUA_FIREWALL_LISTENERS"] = SS
import wire   # noqa: E402  (finds the library)
from nfua_common import paths as _paths   # noqa: E402
os.makedirs(_paths.config_dir(wire.FILES), exist_ok=True)
json.dump({"trusted_hosts": [["Home & Office", "10.1.2.22"]]}, open(_paths.config_dir(wire.FILES, "settings.json"), "w"))

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QCheckBox, QPushButton   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app as appmod   # noqa: E402
import dialogs   # noqa: E402
import look   # noqa: E402
import model   # noqa: E402

t = Checks("polish")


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


def dialog(name, seconds=4.0):
    found = []
    until(lambda: found.append(next((x for x in A.dialogs if x.objectName() == name), None)) or found[-1] is not None,
          seconds)
    return found[-1] if found else None


qa, A = appmod.build(scale_factor=1.0)
A.ctrl.load_now()
avail = QApplication.primaryScreen().availableGeometry()
t.ok(avail.width() <= 1366 and avail.height() <= 768, "work area is the small screen", (avail.width(), avail.height()))


def fits(w, what):
    spin(250)
    fg = w.frameGeometry()
    t.ok(fg.width() <= avail.width() and fg.height() <= avail.height() and avail.contains(fg),
         "X5 %s fits 1366x768 at 100 %%" % what, (fg.x(), fg.y(), fg.width(), fg.height()))


CP = A.open_page("status")
widgets.wait_painted(CP, 5.0)
fits(CP, "Control Panel window (first open)")
for page in ("apps", "onoff", "defaults", "troubleshoot", "notify", "status"):
    CP.show_page(page)
    spin(150)
    fits(CP, "Control Panel page %s" % page)



def settle():
    until(lambda: A.ctrl.working is None and not A.ctrl.reading, 15)
    spin(150)
    until(lambda: not A.ctrl.reading, 5)


# the network is Private, so the Turn on dialog offers the trusted host
lab = CP.findChild(dialogs.QLabel, "netLink_enp1s0")
t.ok(lab is not None, "the network line has enp1s0 as a link")
lab.linkActivated.emit("net:enp1s0")
d = dialog("networkCategory")
t.ok(d is not None, "network profile dialog")
if d is not None:
    fits(d, "network profile dialog")
    d.findChild(dialogs.QRadioButton, "catPrivate").setChecked(True)
    d.strip.buttons["ok"].click()
    settle()
t.eq(A.ctrl.state["categories"].get("enp1s0"), "private", "enp1s0 is Private now")
# ---- Turn on: the user's trusted host named with "&"
CP.findChild(dialogs.ToggleSwitch, "fwSwitch").click()
d = dialog("turnOn")
t.ok(d is not None, "Turn on dialog")
if d is not None:
    fits(d, "Turn on dialog")
    d.toggle_details()
    fits(d, "Turn on dialog with its details open")
    texts = [cb.text() for cb in d.findChildren(QCheckBox)]
    t.ok(any("Home && Office" in x for x in texts), "X3 the trusted host 'Home & Office' keeps its & (escaped)", texts)
    d.reject()
    spin(80)

CP.show_page("apps")
spin(100)
ch = CP.findChild(QPushButton, "changeSettings")
if ch is not None and ch.isEnabled():
    ch.click()
    spin(50)
b = CP.findChild(QPushButton, "allowAnother")
if b is not None and b.isEnabled():
    b.click()
    d = dialog("addApp")
    t.ok(d is not None, "Add an app dialog")
    if d is not None:
        fits(d, "Add an app dialog")
        d.reject()

ADV = A.open_advanced()
widgets.wait_painted(ADV, 5.0)
fits(ADV, "Advanced Security window (first open)")
for node in ("in", "out", "root"):
    ADV.select_node(node)
    spin(80)
    fits(ADV, "Advanced Security window on %s" % node)
d = ADV.new_rule()
fits(d, "New Rule wizard")
for _i in range(1, len(d.flow())):
    d.go(1)
    spin(60)
    fits(d, "New Rule wizard step %s" % d.flow()[d.at])
d.reject()
d = ADV.fw_properties()
fits(d, "Firewall Properties")
d.reject()
d = ADV.show_ruleset()
fits(d, "Current ruleset")
d.reject()

seen_about = []


def check_about():
    w = QApplication.activeModalWidget()
    if w is not None and w.objectName() == "nfuaAboutDialog" and w.isVisible():
        fits(w, "About NFUA Firewall")
        seen_about.append((w.windowTitle(), len(w.shortcuts_list)))
        w.accept()
        return
    QTimer.singleShot(40, check_about)


QTimer.singleShot(40, check_about)
ADV.about()
t.ok(seen_about and seen_about[-1][0] == "About NFUA Firewall" and seen_about[-1][1] == 3,
     "About dialog shown, fits 1366x768, and lists shortcuts", seen_about)
rule = {"id": "x1", "name": "Media & Games", "group": "Media & Games", "enabled": "Yes", "action": "allow",
        "direction": "in", "profiles": ["private"], "protocol": "tcp", "local_ports": "8080",
        "remote_ports": "", "local_addresses": [], "remote_addresses": [], "description": "", "app": "",
        "program": "", "status": ""}
try:
    d = dialogs.RuleProperties(A.look, ADV, A.ctrl, rule)
    A.run_dialog(d)
    fits(d, "rule Properties")
    for i in range(d.tabs.count()):
        d.tabs.setCurrentIndex(i)
        fits(d, "rule Properties tab %s" % d.tabs.tabText(i))
    d.reject()
except Exception as e:    # noqa: BLE001
    t.ok(False, "rule Properties opens for a stand-in rule", repr(e))

# ---- X3: a rule name / group with "&" in the Actions pane and the Filter by Group menu
ADV.pane.set_sections([("Media & Games", [("help", "Help", "help", True)])])
heads = [w.text() for w in ADV.pane.findChildren(QPushButton) if w.objectName() == "sectionHead"]
t.ok(any(h.endswith("Media && Games") for h in heads), "X3 Actions pane: a selected rule's name keeps its &", heads)
real_rows = model.rows
model.rows = lambda state, node: [{"group": "Media & Games"}]
try:
    ADV.node = "in"
    ADV.filter_menu("group")
    m = ADV.last_menu
    names = [a.text() for a in m.actions()]
    t.ok("Filter by Media && Games" in names, "X3 Filter by Group: a group name keeps its &", names)
    m.close()
finally:
    model.rows = real_rows

# ---- X2: monospace text by font role, no fixed family name
qss = A.look.qss()
t.ok("DejaVu" not in qss, "X2 the command lines' font is the mono role, not a fixed family")
from nfua_common import fonts   # noqa: E402
t.ok(fonts.family("mono") in qss, "X2 the mono role's family is in the style sheet", fonts.family("mono"))
src = "".join(open(os.path.join(HERE, f)).read() for f in os.listdir(HERE) if f.endswith(".py"))
t.ok(not re.search(r'QFont\(\s*"', src), "X2 no QFont(\"<family>\") literal")
t.ok(("Ari" + "al") not in src, "X2 no fixed UI font family name in the code")

for w in list(A.dialogs):
    w.reject()
for w in A.windows():
    w.close()
FX.stop()
t.eq(sandbox.host_checks(), BEFORE, "the host's ufw files, sysctls and netns unchanged")
from nfua_common.qt import leave   # noqa: E402
leave.leave(t.finish())
