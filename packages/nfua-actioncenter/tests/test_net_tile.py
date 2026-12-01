"""The Network tile shows the current connection with the user's Tray-Net pictures (this app's slots
actioncenter.net.<state>, icons/net/*.svg), judged like the taskbar's network icon: wired /
wired-warn (no Internet) / disconnected / airplane / wifi-1..4 (+ -warn).  Each state comes from a
whole stand-in nmcli answer through the real rules (netstate.py); nothing real is read.

    python3 tests/test_net_tile.py dark|light     # shots/net-tile-<mode>.png (look sheet)"""
import os
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)    # exactly 200 %
os.environ["QT_SCALE_FACTOR"] = "2"
import common
from common import check
from nfua_common import testing
import json
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
STUB = os.environ["NFUA_AC_STUB"]
json.dump({"v": 3, "tiles": ["network", "settings", "dnd", "snip"]}, open(os.environ["NFUA_AC_CONFIG"], "w"))

from PyQt6.QtGui import QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import icons  # noqa: E402
import netstate  # noqa: E402
import panel as P  # noqa: E402
import tiles as T  # noqa: E402


def answer(conn="full", wifi_hw=False, wifi_on=True, eth=None, wifi=None, signal=80):
    """A stand-in `sh -c READ` answer."""
    g = "connected:%s:%s:%s" % (conn, "enabled" if wifi_hw else "missing", "enabled" if wifi_on else "disabled")
    dev = []
    if eth is not None:
        dev.append("enp5s0:ethernet:%s:%s:/org/freedesktop/NetworkManager/Devices/2"
                   % ("connected" if eth else "unavailable", "Wired connection 1" if eth else ""))
    if wifi_hw:
        dev.append("wlan0:wifi:%s:%s:/org/freedesktop/NetworkManager/Devices/3"
                   % ("connected" if wifi else ("unavailable" if not wifi_on else "disconnected"), "Home\\:5G" if wifi else ""))
    aps = ["%s:Home\\:5G:%d:WPA2:wlan0:/ap/1" % ("*" if wifi else " ", signal), " :Neighbour:40:WPA2:wlan0:/ap/2"] if wifi_hw else []
    return "\n".join([g, "---", *dev, "---", *aps, "---", "Home\\:5G:802-11-wireless", "Wired connection 1:802-3-ethernet"]) + "\n"


CASES = [  # (name, answer, want icon, want label, lit)
    ("wired", answer(eth=True), "wired", "Wired connection 1", True),
    ("wired no internet", answer(conn="limited", eth=True), "wired-warn", "Wired connection 1", True),
    ("wired, NM does not check", answer(conn="unknown", eth=True), "wired", "Wired connection 1", True),
    ("cable out", answer(conn="none", eth=False), "disconnected", "Not connected", False),
    ("wifi 4 bars", answer(wifi_hw=True, wifi=True, signal=90), "wifi-4", "Home:5G", True),
    ("wifi 3 bars", answer(wifi_hw=True, wifi=True, signal=60), "wifi-3", "Home:5G", True),
    ("wifi 2 bars", answer(wifi_hw=True, wifi=True, signal=30), "wifi-2", "Home:5G", True),
    ("wifi 1 bar", answer(wifi_hw=True, wifi=True, signal=10), "wifi-1", "Home:5G", True),
    ("wifi portal", answer(conn="portal", wifi_hw=True, wifi=True, signal=60), "wifi-3-warn", "Home:5G", True),
    ("airplane", answer(conn="none", wifi_hw=True, wifi_on=False), "airplane", "Airplane mode", False),
    ("wifi on, not joined", answer(conn="none", wifi_hw=True, wifi=False), "disconnected", "Not connected", False),
    ("wired wins over wifi", answer(eth=True, wifi_hw=True, wifi=True), "wired", "Wired connection 1", True),
]
net = T.Network(None)
for name, text, want, lab, lit in CASES:
    st = net._from(text)
    check(st and st["icon"] == "net:" + want and st["label"] == lab and st["on"] is lit,
          f"{name}: {want}, '{lab}', {'lit' if lit else 'dark'}", st)
check(net._from("") is None and net._from("garbage") is None, "no NetworkManager answer: the old read takes over")
check(sorted(netstate.NAMES) == sorted(f[:-4] for f in os.listdir(os.path.join(common.ROOT, "icons", "net"))
                                       if f.endswith(".svg")), "19 pictures, one per state name")
src = open(os.path.join(common.ROOT, "icons", "net", "SOURCE.txt")).read()
check(all(f in src for f in os.listdir(os.path.join(common.ROOT, "icons", "net")) if f.endswith(".svg")),
      "SOURCE.txt lists every picture with its sha256")

# ---------------------------------------------------------------- drawn in the panel, per state
d = actioncenter.Daemon(app)
p = d.panel
p.open()
p.resize(396, 1040)
p.relayout()
dpr = p.devicePixelRatioF()
check(dpr == 2.0, "200 %", dpr)
r = next(r for t, r in p._tile_rects() if t is not None and t.id == "network")
crops = {}
SHEET = ["wired", "wired-warn", "disconnected", "airplane", "wifi-4", "wifi-3", "wifi-2", "wifi-1", "wifi-3-warn"]
for name, text, want, lab, lit in CASES:
    open(os.path.join(STUB, "network.nmcli"), "w").write(text)
    p.tile_states["network"] = d.all_tiles["network"].read()
    p.hover = None
    icons.counts.update(slot=0, drawn=0, net=None)
    img = p.grab().toImage()
    check(icons.counts.get("net") == want and icons.counts["drawn"] >= 0, f"{name}: picture {want} drawn from its slot",
          icons.counts)
    if want not in crops:
        crops[want] = img.copy(int(r.x() * dpr), int(r.y() * dpr), int(r.width() * dpr), int(r.height() * dpr))
icon_boxes = {k: v.copy(int(11 * dpr), int(10 * dpr), int(18 * dpr), int(18 * dpr)) for k, v in crops.items()}
check(len({bytes(v.constBits().asarray(v.sizeInBytes())) for v in icon_boxes.values()}) == len(icon_boxes),
      "every state looks different", len(icon_boxes))

# fallback: the slot does not resolve -> the drawn network / network_off icon
from nfua_common.qt import assets as qassets  # noqa: E402
real = qassets.draw_slot
qassets.draw_slot = lambda *a, **k: False
try:
    open(os.path.join(STUB, "network.nmcli"), "w").write(answer(conn="none", eth=False))
    p.tile_states["network"] = d.all_tiles["network"].read()
    icons.counts.update(slot=0, drawn=0, net=None)
    p.grab()
    check(icons.counts["net"] is None and icons.counts["drawn"] >= 1, "slot missing: the drawn icon")
finally:
    qassets.draw_slot = real

# ---------------------------------------------------------------- look sheet
w, h = crops["wired"].width(), crops["wired"].height()
pad = 12
cols = 5
rows = (len(SHEET) + cols - 1) // cols
sheet = QImage(cols * (w + pad) + pad, rows * (h + pad) + pad, QImage.Format.Format_ARGB32)
sheet.fill(P.C_BG)
qp = QPainter(sheet)
for i, k in enumerate(SHEET):
    rr, cc = divmod(i, cols)
    qp.drawImage(pad + cc * (w + pad), pad + rr * (h + pad), crops[k])
qp.end()
os.makedirs(os.path.join(common.ROOT, "shots"), exist_ok=True)
path = os.path.join(common.ROOT, "shots", f"net-tile-{MODE}.png")
sheet.save(path)
check(os.path.getsize(path) > 0, "look sheet written: " + ", ".join(SHEET))
p.close()
testing.qt_exit(common.done(f"net tile {MODE}"))
