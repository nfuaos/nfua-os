"""M-70: Verify Action Center's Airplane tile toggles and highlights accurately on the Panel
via nfua_common.airplane with Wi-Fi + Bluetooth in fake sysfs and stand-in rfkill + nmcli.
"""
import common
from common import check
from nfua_common import testing
import json
import os
import sys
import time

TMP = common.TMP
FAKE = os.path.join(TMP, "fakebin")
SYS = os.path.join(TMP, "sys")
LOG = os.path.join(TMP, "calls.log")
STATE = os.path.join(TMP, "state")
for d in (FAKE, SYS, STATE):
    os.makedirs(d, exist_ok=True)
os.environ["NFUA_AC_SYSFS"] = SYS
os.environ["PATH"] = FAKE + os.pathsep + "/usr/bin:/bin"


def tool(name, body):
    p = os.path.join(FAKE, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\necho \"%s $*\" >> '%s'\nS='%s'\n%s\n" % (name, LOG, STATE, body))
    os.chmod(p, 0o755)
    return p


def put(rel, text):
    p = os.path.join(SYS, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


def softs():
    base = os.path.join(SYS, "class/rfkill")
    return {d[6:]: open(os.path.join(base, d, "soft")).read().strip() for d in sorted(os.listdir(base))}


# Fake sysfs: Wi-Fi adapter + wlan rfkill0 (on) + bluetooth hci0 rfkill1 (on) + bluetooth hci1 rfkill2 (already off)
put("class/net/wlan0/wireless/.keep", "")
for idx, typ, name, soft in (("0", "wlan", "phy0", "0"), ("1", "bluetooth", "hci0", "0"), ("2", "bluetooth", "hci1", "1")):
    put(f"class/rfkill/rfkill{idx}/type", typ + "\n")
    put(f"class/rfkill/rfkill{idx}/name", name + "\n")
    put(f"class/rfkill/rfkill{idx}/soft", soft + "\n")
    put(f"class/rfkill/rfkill{idx}/hard", "0\n")

tool("nmcli", '''case "$*" in
 "-t radio wifi") cat "$S/wifi" 2>/dev/null || echo enabled;;
 "-t radio wwan") cat "$S/wwan" 2>/dev/null || echo enabled;;
 "radio wifi off") echo disabled > "$S/wifi";;
 "radio wifi on") echo enabled > "$S/wifi";;
 "radio wwan off") echo disabled > "$S/wwan";;
 "radio wwan on") echo enabled > "$S/wwan";;
 "radio all off") echo disabled > "$S/wifi"; echo disabled > "$S/wwan";;
 "radio all on") echo enabled > "$S/wifi"; echo enabled > "$S/wwan";;
 *"connection show --active"*)
   [ "$(cat "$S/wifi" 2>/dev/null || echo enabled)" = enabled ] && echo "CampusNet:802-11-wireless"
   echo "lo:loopback";;
esac''')
tool("rfkill", '''R="%s/class/rfkill"
case "$1 $2" in
 "block all") for f in "$R"/rfkill*/soft; do echo 1 > "$f"; done;;
 "unblock all") for f in "$R"/rfkill*/soft; do echo 0 > "$f"; done;;
 "block "*) echo 1 > "$R/rfkill$2/soft";;
 "unblock "*) echo 0 > "$R/rfkill$2/soft";;
esac''' % SYS)

from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import look  # noqa: E402
import panel as P  # noqa: E402
import tiles as T  # noqa: E402
from nfua_common import airplane  # noqa: E402

T.STUB = ""
real_which = T.shutil.which
T.shutil.which = lambda n, *a, **k: real_which(n, path=FAKE)

# Pin airplane + wifi in the first row so they are visible even when collapsed
json.dump({"v": 3, "tiles": ["settings", "network", "wifi", "airplane", "dnd", "snip", "compositor", "mic"]},
          open(os.environ["NFUA_AC_CONFIG"], "w"))


def spin(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return bool(until and until())


def click(p, pos):
    for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        b = Qt.MouseButton.LeftButton
        QApplication.sendEvent(p, QMouseEvent(k, QPointF(pos), QPointF(p.mapToGlobal(pos)), b,
                                              b if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                              Qt.KeyboardModifier.NoModifier))
    app.processEvents()


def tile_bg(p, tid):
    p.hover = None
    p.repaint()
    app.processEvents()
    r = next(r for t, r in p._tile_rects() if t is not None and t.id == tid)
    img = p.grab().toImage()
    dpr = p.devicePixelRatioF()
    return img.pixelColor(int((r.x() + 3) * dpr), int((r.y() + 3) * dpr)).name()


d = actioncenter.Daemon(app)
p = d.panel
p.open()
p.resize(396, 1040)
p.relayout()
d._shown()

check(spin(2.0, lambda: p.tile_states.get("airplane", {}).get("on") is not None
           and p.tile_states.get("wifi", {}).get("on") is not None),
      "panel populated airplane and wifi tile states")
check("airplane" in [t.id for t in p.shown_tiles()], "airplane tile is shown with fake rfkill radios")
check(p.tile_states["airplane"]["on"] is False and p.tile_states["wifi"]["on"] is True,
      "initial: airplane off, wifi on", (p.tile_states["airplane"], p.tile_states["wifi"]))
p.hover = None
check(tile_bg(p, "airplane") == P.C_TILE.name(), "initial dark: airplane tile unhighlighted (C_TILE)",
      tile_bg(p, "airplane"))

# Click Airplane tile -> ON
ap_rect = next(r for t, r in p._tile_rects() if t is not None and t.id == "airplane")
click(p, ap_rect.center())
check(spin(2.0, lambda: "airplane" not in d._tile_busy and os.path.exists(airplane.snapshot_path())),
      "airplane click completed and saved shared snapshot")
check(p.tile_states["airplane"]["on"] is True, "airplane tile state is ON", p.tile_states["airplane"])
check(softs() == {"0": "1", "1": "1", "2": "1"}, "airplane ON soft-blocks Wi-Fi and Bluetooth radios", softs())
check(tile_bg(p, "airplane") == P.C_ACCENT.name(), "airplane ON dark: tile highlighted in accent color",
      tile_bg(p, "airplane"))
check(spin(1.5, lambda: p.tile_states["wifi"]["on"] is False),
      "wifi tile refreshed to OFF after airplane ON", p.tile_states["wifi"])

# Verify light mode highlight too while ON
look.apply("light")
p.repaint()
app.processEvents()
check(tile_bg(p, "airplane") == P.C_ACCENT.name(), "airplane ON light: tile highlighted in accent color",
      tile_bg(p, "airplane"))

# Click Airplane tile again -> OFF
click(p, ap_rect.center())
check(spin(2.0, lambda: "airplane" not in d._tile_busy and not os.path.exists(airplane.snapshot_path())),
      "second airplane click completed and consumed snapshot")
check(p.tile_states["airplane"]["on"] is False, "airplane tile state is OFF", p.tile_states["airplane"])
check(softs() == {"0": "0", "1": "0", "2": "1"},
      "airplane OFF restores Wi-Fi + hci0 while keeping hci1 (off before) soft-blocked", softs())
check(tile_bg(p, "airplane") == P.C_TILE.name(), "airplane OFF light: tile unhighlighted (C_TILE)",
      tile_bg(p, "airplane"))
check(spin(1.5, lambda: p.tile_states["wifi"]["on"] is True),
      "wifi tile refreshed back to ON after airplane OFF", p.tile_states["wifi"])

look.apply("dark")
p.close()
testing.qt_exit(common.done("airplane-panel"))
