#!/usr/bin/env python3
"""Network & Internet > Status on a private screen with a sandbox HOME (run by tests/all.sh).
The network is a stand-in: fake nmcli / ip on PATH (answers in $W/net) and fake /sys files
under $W/root. The real network is never asked here (tests/live_readonly.py does that, read-only)."""
import os
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
import shutil  # noqa: E402
assert shutil.which("nmcli") == W + "/bin/nmcli" and shutil.which("ip") == W + "/bin/ip", "stand-in tools not first on PATH"

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit  # noqa: E402
import app as appmod  # noqa: E402
import netinfo  # noqa: E402
import pages  # noqa: E402
import storage  # noqa: E402

storage.STAT_TIMEOUT = 1.0
netinfo.CMD_TIMEOUT = 1.0
NET = W + "/net"
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def mode(m):
    fixtures.w(NET + "/mode", m)


def calls():
    try:
        return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        return []


# ---------------------------------------------------------------- the reader, known values
d = netinfo.collect(with_shares=False)
ad = {a["name"]: a for a in d["adapters"]}
check("only real adapters (no loopback, no bridge)", [a["name"] for a in d["adapters"]] == ["eth9", "eth8"], str(list(ad)))
a = ad.get("eth9", {})
check("connected adapter", a.get("state") == "Connected" and a.get("connected") is True and a.get("kind") == "Ethernet"
      and a.get("connection") == "Test wire" and a.get("product") == "Fake 2.5GbE Controller", str(a))
check("link speed in English format", a.get("speed") == "2.5 Gbps", str(a.get("speed")))
check("IPv4 / IPv6 addresses", a.get("ipv4") == ["10.1.2.3/24"] and
      a.get("ipv6") == ["fe80::1234:5678:9abc:def0/64", "2001:db8::5/64"], str(a))
check("gateway and DNS servers", a.get("gateway") == ["10.1.2.1", "fe80::1"] and a.get("dns") == ["10.1.2.1", "9.9.9.9"], str(a))
check("MAC and traffic", a.get("mac") == "AA:BB:CC:00:00:01" and a.get("rx") == 3 * 1024 ** 3 and a.get("tx") == 512 * 1024 ** 2)
b = ad.get("eth8", {})
check("unplugged adapter", b.get("state") == "Network cable unplugged" and b.get("connected") is False and
      b.get("speed") == "" and b.get("ipv4") == [] and b.get("mac") == "AA:BB:CC:00:00:02", str(b))
check("internet: connected", d["internet"] is True and d["status"] == "You're connected to the Internet" and
      d["network"] == "Test wire" and d["host"] == "test-box" and d["source"] == "NetworkManager", str(d["status"]))
for word, text in (("limited", "No Internet access"), ("portal", "sign-in"), ("none", "Not connected")):
    fixtures.w(NET + "/general.txt", word + "\n")
    x = netinfo.collect(with_shares=False)
    check("internet: %s" % word, x["internet"] is False and text in x["status"], x["status"])
fixtures.w(NET + "/general.txt", "full\n")
check("speeds", netinfo.speed_text(100) == "100 Mbps" and netinfo.speed_text(1000) == "1.0 Gbps" and
      netinfo.speed_text(-1) == "" and netinfo.speed_text(10000) == "10.0 Gbps")
os.makedirs(W + "/root/sys/class/net/wlan7/device", exist_ok=True)
os.makedirs(W + "/root/sys/class/net/wlan7/wireless", exist_ok=True)
fixtures.w(NET + "/show.txt", fixtures.NM_SHOW + "\nGENERAL.DEVICE:wlan7\nGENERAL.TYPE:wifi\nGENERAL.STATE:30 (disconnected)\n"
           "GENERAL.CONNECTION:\nGENERAL.PRODUCT:Fake Wi-Fi\nGENERAL.HWADDR:AA:BB:CC:00:00:03\n")
x = {a_["name"]: a_ for a_ in netinfo.collect(with_shares=False)["adapters"]}
check("Wi-Fi is listed only when a device exists", x.get("wlan7", {}).get("kind") == "Wi-Fi" and
      x["wlan7"]["state"] == "Not connected" and "wlan7" not in ad)
fixtures.w(NET + "/show.txt", fixtures.NM_SHOW)
shutil.rmtree(W + "/root/sys/class/net/wlan7")

# without NetworkManager: ip + /sys
mode("fail")
x = netinfo.collect(with_shares=False)
xa = {a_["name"]: a_ for a_ in x["adapters"]}
check("no NetworkManager: read through ip", x["source"] == "ip" and list(xa) == ["eth9", "eth8"] and
      xa["eth9"]["state"] == "Connected" and xa["eth9"]["ipv4"] == ["10.1.2.3/24"] and
      xa["eth9"]["gateway"] == ["10.1.2.1"] and xa["eth9"]["dns"] == ["10.1.2.53"] and
      xa["eth8"]["state"] == "Network cable unplugged" and x["internet"] is None and "not checked" in x["status"], str(x))
# a hung network: bounded, said in words
mode("hang")
t0 = time.time()
x = netinfo.collect(with_shares=False)
took = time.time() - t0
check("hung nmcli and ip: given up within the time limits", took < 4 and x["adapters"] == [] and
      "could not be read" in x["error"], "%.2f %s" % (took, x["error"]))
mode("ok")

# ---------------------------------------------------------------- the page
qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
QTest.qWait(150)
NET_IDS = ["network", "network-ethernet", "network-wifi", "network-airplanemode", "network-mobilehotspot", "network-vpn",
           "network-proxy"]
check("category Network & Internet: Status, Ethernet, Wi-Fi, Airplane mode, Mobile hotspot, VPN, Proxy",
      [c.title for c in reg.categories][2] == "Network & Internet" and [p.id for p in reg.categories[2].pages] == NET_IDS,
      str([p.id for p in reg.categories[2].pages]))
for name in ("network", "network-status", "ms-settings:network-status", "ms-settings:network"):
    check("deep link %s" % name, reg.find(name) is not None and reg.find(name).id == "network")
for name, pid in (("ethernet", "network-ethernet"), ("ms-settings:network-wifi", "network-wifi"), ("vpn", "network-vpn"),
                  ("airplanemode", "network-airplanemode"), ("hotspot", "network-mobilehotspot"), ("proxy", "network-proxy")):
    check("deep link %s" % name, reg.find(name) is not None and reg.find(name).id == pid)
check("search finds it", any(p.id == "network" for p, _it, _t in reg.search("ip address")))

n0 = len(calls())
mode("hang")
ticks = []
tick = QTimer()
tick.timeout.connect(lambda: ticks.append(time.time()))
tick.start(50)
t0 = time.time()
check("page opens", win.open_page("network") and win.current.id == "network")
nw = win.widget_for("network").control
check("page is up before the reading ends", time.time() - t0 < 1.0 and nw.data is None)
for _ in range(160):
    QTest.qWait(50)
    if nw.data is not None:
        break
tick.stop()
gaps = [q - p for p, q in zip(ticks, ticks[1:])]
check("hung network: the window never froze", nw.data is not None and gaps and max(gaps) < 0.5,
      "max gap %.2f" % (max(gaps) if gaps else -1))
check("hung network: said on the page, no adapters invented", "could not be read" in nw.data["error"] and not nw.labels)

mode("ok")
nw.read()
for _ in range(160):
    QTest.qWait(50)
    if nw.data and nw.data["adapters"]:
        break
L = lambda dev, key: nw.labels[(dev, key)].text()      # noqa: E731
check("headline", nw.headline.text() == "You're connected to the Internet")
check("diagram: this PC, network, Internet", (nw.diagram.host, nw.diagram.network, nw.diagram.lan, nw.diagram.internet)
      == ("test-box", "Test wire", True, True))
import controls  # noqa: E402
import networkpage  # noqa: E402
from PyQt6.QtGui import QPainter, QPixmap  # noqa: E402


def drawn(slot):
    pm = QPixmap(64, 64)
    pm.fill()
    p = QPainter(pm)
    ok = controls.draw_slot(p, slot, 32, 32, 36, "#000000")
    p.end()
    return ok


check("diagram: a wired connection draws the network node as symbol.ethernet (not the Wi-Fi fan)",
      nw.diagram.kind == "Ethernet" and nw.diagram.net_slot() == "symbol.ethernet" and drawn("symbol.ethernet"),
      "%s %s" % (nw.diagram.kind, nw.diagram.net_slot()))
wd = networkpage.Diagram("test-box", "Home Wi-Fi", True, True, kind="Wi-Fi")
check("diagram: a Wi-Fi connection draws symbol.wifi", wd.net_slot() == "symbol.wifi" and drawn("symbol.wifi"))
have = networkpage._have_slot
dis = "symbol.network-disconnected" if have("symbol.network-disconnected") else "symbol.network"
warn = "symbol.ethernet-warn" if have("symbol.ethernet-warn") else "symbol.ethernet"
print("library slots: ethernet-warn %s, network-disconnected %s" % (have("symbol.ethernet-warn"), have("symbol.network-disconnected")))
check("diagram: nothing connected: %s" % dis, networkpage.Diagram("x", "", False, False, kind="").net_slot() == dis
      and drawn(dis))
check("diagram: wired without Internet: %s" % warn,
      networkpage.Diagram("x", "Test wire", True, False, kind="Ethernet").net_slot() == warn and drawn(warn))
check("diagram: wired, Internet not known yet: symbol.ethernet",
      networkpage.Diagram("x", "Test wire", True, None, kind="Ethernet").net_slot() == "symbol.ethernet")
check("a slot the library lacks never crashes: the fallback", networkpage._first("symbol.no-such-slot", "symbol.network")
      == "symbol.network" and not have("symbol.no-such-slot"))
check("shown: state / network / speed", (L("eth9", "state"), L("eth9", "connection"), L("eth9", "speed")) ==
      ("Connected", "Test wire", "2.5 Gbps"))
check("shown: addresses", L("eth9", "ipv4") == "10.1.2.3/24" and
      L("eth9", "ipv6") == "fe80::1234:5678:9abc:def0/64\n2001:db8::5/64")
check("shown: gateway, DNS, MAC", L("eth9", "gateway") == "10.1.2.1\nfe80::1" and L("eth9", "dns") == "10.1.2.1\n9.9.9.9"
      and L("eth9", "mac") == "AA:BB:CC:00:00:01")
check("shown: data since the start", L("eth9", "usage") == "3.00 GB received   ·   512 MB sent", L("eth9", "usage"))
check("unplugged adapter: state only, no gateway / speed / usage rows",
      L("eth8", "state") == "Network cable unplugged" and L("eth8", "ipv4") == "None" and
      not any(("eth8", k) in nw.labels for k in ("gateway", "dns", "speed", "usage", "connection")))
shares = [lab.text() for lab in nw.share_labels]
check("network shares block", len(shares) == 3 and "Big Share" in shares[0] and shares[0].endswith("Connected") and
      shares[1].endswith("Not reachable") and shares[2].endswith("Not mounted"), str(shares))
os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
win.grab().save(os.path.join(ROOT, "shots", "page-network.png"))

# read-only: no input on the page; its only buttons start other programs (Storage, nfua-network)
until_data = time.time() + 10
while time.time() < until_data and not (nw.data and nw.data.get("adapters")):
    QTest.qWait(50)
apps_btns = [x_ for x_ in nw.findChildren(QAbstractButton) if x_.objectName().startswith(("netprops-", "netdetails-"))]
inputs = [x_ for x_ in nw.findChildren(QAbstractButton) if x_ is not nw.storage_link and x_ not in apps_btns]
inputs += nw.findChildren(QComboBox) + nw.findChildren(QLineEdit) + nw.findChildren(QAbstractSpinBox)
check("no inputs on the page (read-only): only Storage and the Properties / Status buttons", inputs == [], str(inputs))
check("Network Settings not installed: Properties and Status are there but greyed, with the reason",
      {b.objectName() for b in apps_btns} == {p_ + a_["name"] for a_ in nw.data["adapters"] for p_ in ("netprops-", "netdetails-")}
      and {"netprops-eth9", "netdetails-eth9"} <= {b.objectName() for b in apps_btns} and not any(b.isEnabled() for b in apps_btns)
      and all("not installed" in b.toolTip() for b in apps_btns), str([(b.objectName(), b.isEnabled()) for b in apps_btns]))
net_calls = [c for c in calls()[n0:] if c.split()[0] in ("nmcli", "ip")]
allowed = ("nmcli -t -f GENERAL.DEVICE", "nmcli -t -f CONNECTIVITY general", "ip -j addr", "ip -j route show default")
check("only the reading commands were run", net_calls and all(c.startswith(allowed) for c in net_calls), str(net_calls))
check("no changing word in any network command", not any(
    w_ in c.split() for c in net_calls for w_ in ("up", "down", "connect", "disconnect", "modify", "add", "del", "delete",
                                                  "set", "flush", "on", "off", "reload", "edit", "radio")), str(net_calls))

# not connected: the diagram and the headline say so
fixtures.w(NET + "/general.txt", "none\n")
fixtures.w(NET + "/show.txt", fixtures.NM_SHOW.replace("100 (connected)\nGENERAL.CONNECTION:Test wire", "30 (disconnected)\nGENERAL.CONNECTION:"))
nw.read()
for _ in range(160):
    QTest.qWait(50)
    if nw.data and nw.data["internet"] is False:
        break
check("not connected", nw.headline.text() == "Not connected" and nw.diagram.lan is False and nw.diagram.internet is False
      and nw.diagram.net_slot() in ("symbol.network-disconnected", "symbol.network")
      and L("eth9", "state") == "Not connected")
fixtures.w(NET + "/general.txt", "full\n")
fixtures.w(NET + "/show.txt", fixtures.NM_SHOW)

# ---------------------------------------------------------------- with the Network Settings app (a stand-in)
fixtures.tool(W + "/bin", "nfua-network")


def wait_call(prefix, since):
    for _ in range(100):
        if any(c.startswith(prefix) for c in calls()[since:]):
            return True
        QTest.qWait(50)
    return False


nw.read()
for _ in range(100):
    QTest.qWait(50)
    b = nw.findChild(QAbstractButton, "netprops-eth9")
    if b is not None and b.isEnabled():
        break
k = len(calls())
nw.findChild(QAbstractButton, "netprops-eth9").click()
check("Properties: nfua-network --properties <the connection in use>", wait_call("nfua-network --properties Test wire", k),
      str(calls()[k:]))
k = len(calls())
nw.findChild(QAbstractButton, "netdetails-eth9").click()
check("Status: nfua-network --details <the adapter>", wait_call("nfua-network --details eth9", k), str(calls()[k:]))
win.open_page("network-wifi")
win.open_page("network")
nw = win.widget_for("network").control
for key, target in (("network.adapters", "adapters"), ("network.center", "status"), ("network.reset", "reset")):
    lw = win.widget_for(key)
    k = len(calls())
    check("link %s is live" % key, lw is not None and lw.control.isEnabled())
    lw.control.click()
    check("... it opens nfua-network --page %s" % target, wait_call("nfua-network --page %s" % target, k), str(calls()[k:]))
for pid, target in (("network-ethernet", "ethernet"), ("network-wifi", "wifi"), ("network-airplanemode", "airplane"),
                    ("network-mobilehotspot", "hotspot"), ("network-vpn", "vpn"), ("network-proxy", "proxy")):
    win.open_page(pid)
    lw = win.widget_for("network.open." + target)
    k = len(calls())
    lw.control.click()
    check("page %s: its link opens nfua-network --page %s" % (pid, target), wait_call("nfua-network --page %s" % target, k),
          str(calls()[k:]))
import subprocess  # noqa: E402
for name, target in (("ms-settings:network-wifi", "wifi"), ("vpn", "vpn"), ("network-proxy", "proxy")):
    k = len(calls())
    r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--page", name], timeout=20)
    check("from outside, --page %s starts nfua-network --page %s (no Settings window)" % (name, target),
          r.returncode == 0 and wait_call("nfua-network --page %s" % target, k), str(calls()[k:]))
win.open_page("network")
nw = win.widget_for("network").control
nw.storage_link.click()
QTest.qWait(100)
check("the shares link opens the Storage page", win.current.id == "storage")
win.close()
print("network: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
