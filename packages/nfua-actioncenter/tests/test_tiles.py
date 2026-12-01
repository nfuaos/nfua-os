"""Quick actions at the bottom (2026-11-15): layout, Collapse / Expand, the brightness slider
above the grid, tile states by event (fake backends only), the v3 settings migration, the
Network tile, pictures.

    python3 tests/test_tiles.py dark    # pictures shots/tiles-dark-{expanded,collapsed}.png
    python3 tests/test_tiles.py light   # under NFUA_SHELL_THEME=light: shots/tiles-light-*.png

Nothing real is touched: NFUA_AC_STUB backends, NFUA_AC_NO_DBUS=1 (bus matches are fed by
calling Events.changed), a fake `pactl` (NFUA_AC_PACTL) in the throwaway folder."""
import common
from common import check
from nfua_common import testing
import json
import os
import stat
import sys
import time

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
STUB = os.environ["NFUA_AC_STUB"]
# an untouched v2 list (the old default) -> v3 gives the new default in Windows' order
json.dump({"v": 2, "tiles": ["compositor", "ventilation", "dnd", "mic", "snip", "screen_off", "clipboard", "settings"]},
          open(os.environ["NFUA_AC_CONFIG"], "w"))
open(os.path.join(STUB, "brightness.value"), "w").write("60")
open(os.path.join(STUB, "network"), "w").write("Wired connection 1")
open(os.path.join(STUB, "compositor"), "w").write("0")
FAKE = os.path.join(common.TMP, "pactl")
PIDS = os.path.join(common.TMP, "pactl.pids")
with open(FAKE, "w") as f:
    f.write("#!/bin/sh\necho $$ >> '%s'\necho \"Event 'change' on source #57\"\n"
            "echo \"Event 'change' on sink #56\"\nexec sleep 120\n" % PIDS)
os.chmod(FAKE, os.stat(FAKE).st_mode | stat.S_IXUSR)
os.environ["NFUA_AC_PACTL"] = FAKE

from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import panel as P  # noqa: E402
import tiles as T  # noqa: E402

SHOTS = os.path.join(common.ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return until() if until else True


def click(p, pos):
    for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        b = Qt.MouseButton.LeftButton
        QApplication.sendEvent(p, QMouseEvent(k, QPointF(pos), QPointF(p.mapToGlobal(pos)), b,
                                              b if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                              Qt.KeyboardModifier.NoModifier))
    app.processEvents()


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def pids():
    try:
        return [int(x) for x in open(PIDS).read().split()]
    except OSError:
        return []


def actions_log():
    try:
        return open(os.path.join(STUB, "actions.log")).read()
    except OSError:
        return ""


d = actioncenter.Daemon(app)
p = d.panel

# ---------------------------------------------------------------- migration, tile list
ids = [t.id for t in p.tiles]
shown = [t.id for t in p.shown_tiles()]       # Wi-Fi / Airplane / Battery saver / Bluetooth hidden here
check(ids == T.DEFAULT_ORDER and shown[:4] == ["settings", "network", "dnd", "snip"] and d.settings["v"] == 3,
      "untouched v2 list -> new default in Windows' order", ids)
check(json.load(open(actioncenter.CONFIG))["tiles"] == T.DEFAULT_ORDER, "saved")
import options  # noqa: E402
check(options.TILE_IDS == [c.id for c in T.ALL] and options.DEFAULT_TILES == T.DEFAULT_ORDER, "options table matches tiles.ALL")

# ---------------------------------------------------------------- layout
p.open()
p.resize(396, 1040)
p.relayout()
d._shown()
spin(1.0, lambda: p.brightness == 60)
B = p.bottom()
vr = p.view_rect()
check(vr.bottom() < B["coll"] < B["bri"] < B["tiles"] < p.height(), "list, then Collapse, brightness, grid", (vr, B))
check(p._collapse_rect().top() >= B["coll"] and p._collapse_rect().bottom() < B["bri"], "link above the slider")
tr = [r for _t, r in p._tile_rects()]
check(len({r.width() for r in tr}) == 1 and abs(tr[0].width() - P.TILE_H) < 40, "tiles about square, one size",
      (tr[0].width(), P.TILE_H))
check(len({r.y() for r in tr[:4]}) == 1 and len(tr) == len(p.shown_tiles()), "4 per row, all shown")
check(p._bri_track().top() == B["bri"] and p.hit(p._sun_rect().center()) == ("sun",), "brightness slider above the grid")
check(p._bri_track().bottom() < B["tiles"] and max(r.bottom() for r in tr) < p.height(), "grid last, slider clear of it")
check(p.hit(p._collapse_rect().center()) == ("collapse",), "Collapse hit")
check(p.top()["end"] < 400 and "tiles" not in p.top(), "nothing of the tiles at the top", p.top())
p.grab().save(os.path.join(SHOTS, f"tiles-{MODE}-expanded.png"))
h_exp = vr.height()
click(p, p._collapse_rect().center())
check(p.collapsed and len(p._tile_rects()) == 4 and p.view_rect().height() > h_exp, "collapsed: first row, list grows")
p.grab().save(os.path.join(SHOTS, f"tiles-{MODE}-collapsed.png"))
click(p, p._collapse_rect().center())
check(not p.collapsed and len(p._tile_rects()) == len(p.shown_tiles()), "expanded again")

if MODE == "light":
    import look
    check(look.current == "light", "light look")
    on = next(r for t, r in p._tile_rects() if t.id == "network")
    img = p.grab().toImage()
    dpr = p.devicePixelRatioF()
    c = img.pixelColor(int((on.x() + 3) * dpr), int((on.y() + 3) * dpr)).name()
    check(c == P.C_ACCENT.name(), "lit tile in the accent colour", c)
    off = next(r for t, r in p._tile_rects() if t.id == "dnd")
    c2 = img.pixelColor(int((off.x() + 3) * dpr), int((off.y() + 3) * dpr)).name()
    check(c2 == P.C_TILE.name() and c2 != "#3a3a3a", "off tile light grey", c2)
    p.close()
    testing.qt_exit(common.done("tiles light"))

# ---------------------------------------------------------------- states by event
check(p.tile_states["network"]["on"] and p.tile_states["network"]["label"] == "Wired connection 1", "network lit, named")
comp = d.all_tiles["compositor"]
d.tiles.append(comp)
d.refresh_tiles(only={"compositor"}, volume=False)
check(spin(1, lambda: "compositor" in p.tile_states and p.tile_states["compositor"]["on"] is False), "compositor off")
open(os.path.join(STUB, "compositor"), "w").write("1")
spin(0.5)
check(p.tile_states["compositor"]["on"] is False, "no polling: a change without an event is not seen")
d.events.changed("xfconf")
check(spin(1, lambda: p.tile_states["compositor"]["on"] is True), "xfconf event -> compositor tile")
d.tiles.remove(comp)
open(os.path.join(STUB, "network"), "w").write("")
d.events.changed("network")
check(spin(1, lambda: p.tile_states["network"]["on"] is False and p.tile_states["network"]["label"] == "Not connected"),
      "NetworkManager event -> network tile")
cookie = d.watcher.inhibit("test") if d.watcher else None
if cookie is None:                        # no server in this test: drive the focus path directly
    d.set_dnd(True)
check(spin(1, lambda: p.tile_states["dnd"]["on"] is True), "focus assist follows")
d.set_dnd(False)
check(spin(1, lambda: p.tile_states["dnd"]["on"] is False), "and off")
# PipeWire: pactl subscribe runs only while the panel is open
check(spin(2, lambda: len(pids()) == 1 and alive(pids()[0])), "pactl subscribe runs while open", pids())
check(spin(1, lambda: d.events.counts["pipewire"] >= 2), "its lines arrive", d.events.counts)
open(os.path.join(STUB, "mic"), "w").write("0")
d.events.changed("pipewire", {"mic"})
check(spin(1, lambda: p.tile_states.get("mic", {}).get("on") is False) or "mic" not in [t.id for t in p.tiles],
      "mic tile by event")
pid = pids()[0]
p.close()
spin(0.3)
check(not alive(pid) and d.events.proc is None, "pactl stopped (own pid) when the panel closes")
p.open()
p.resize(396, 1040)
d._shown()
check(spin(2, lambda: len(pids()) == 2 and alive(pids()[1])), "started again on the next open")
p.close()
spin(0.3)
check(not any(alive(x) for x in pids()), "no pactl left")

# ---------------------------------------------------------------- Network tile click
p.open()
p.resize(396, 1040)
p.relayout()
d._shown()
spin(0.3)
r = next(r for t, r in p._tile_rects() if t.id == "network")
click(p, r.center())
check(spin(1.5, lambda: "activate network" in actions_log()) and not p.isVisible(),
      "network click opens Settings, panel closes", (p.hit(r.center()), actions_log()[-200:]))
check(p.tile_states["network"]["on"] is False, "a click does not flip the state")

# ---------------------------------------------------------------- brightness: same path as Settings
src = open(os.path.join(common.ROOT, "tiles.py")).read()
check('"brightness-toggle")' in src and "setvcp" not in src, "brightness written through brightness-toggle N only")

# ---------------------------------------------------------------- Microphone settings: the Sound dialog
mic = d.all_tiles["mic"]
check(mic.settings == [os.path.join(T.BIN, "nfua-sound"), "--tab", "recording"], "mic settings = nfua-sound --tab recording",
      mic.settings)
check(not any("pavucontrol" in open(os.path.join(common.ROOT, f)).read()
              for f in os.listdir(common.ROOT) if f.endswith(".py")), "no pavucontrol left in the code")
SOUND = os.path.join(common.TMP, "nfua-sound")
GOT = os.path.join(common.TMP, "nfua-sound.args")
with open(SOUND, "w") as f:
    f.write("#!/bin/sh\necho \"$@\" > '%s'\n" % GOT)
os.chmod(SOUND, 0o755)
real, T.STUB = T.STUB, ""                       # the real spawn path, the stand-in program
T.Mic.settings = [SOUND] + mic.settings[1:]
try:
    if "mic" not in [t.id for t in d.tiles]:
        d.tiles.append(mic)
    d.tile_settings("mic")
    check(spin(3, lambda: os.path.exists(GOT)) and open(GOT).read().strip() == "--tab recording",
          "right-click > settings starts the stand-in nfua-sound with --tab recording")
finally:
    T.STUB = real

# ---------------------------------------------------------------- H-38: spawn() never changes os.environ
ENVOUT = os.path.join(common.TMP, "child.env")
DUMP = os.path.join(common.TMP, "dump-env")
with open(DUMP, "w") as f:
    f.write("#!/bin/sh\nenv > '%s.tmp' && mv '%s.tmp' '%s'\n" % (ENVOUT, ENVOUT, ENVOUT))
os.chmod(DUMP, 0o755)


class _Watched(type(os.environ)):
    """os.environ that records every change (the parent's environment must stay untouched)."""
    changes = []

    def __setitem__(self, k, v):
        self.changes.append(("set", k))
        super().__setitem__(k, v)

    def __delitem__(self, k):
        self.changes.append(("del", k))
        super().__delitem__(k)


real_env = os.environ
os.environ["CLAUDECODE"] = "1"
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "test"
os.environ["ANTIGRAVITY_AGENT"] = "1"
os.environ["AGY_SESSION"] = "test"
before = dict(os.environ)
watched = _Watched(real_env._data, real_env.encodekey, real_env.decodekey, real_env.encodevalue, real_env.decodevalue)
real_stub, T.STUB = T.STUB, ""
os.environ = watched
try:
    ok = T.spawn([DUMP])
finally:
    os.environ = real_env
    T.STUB = real_stub
check(ok and spin(3, lambda: os.path.exists(ENVOUT)), "spawn() starts the program", ok)
child = dict(ln.split("=", 1) for ln in open(ENVOUT).read().splitlines() if "=" in ln) if os.path.exists(ENVOUT) else {}
check(child and not any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in child),
      "spawn(): the child gets no CLAUDE*/ANTIGRAVITY_*/AGY_* variable at all",
      sorted(k for k in child if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))))
check(_Watched.changes == [] and dict(os.environ) == before, "spawn(): os.environ is never changed, not even for a moment",
      _Watched.changes)
for _k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    os.environ.pop(_k, None)

# ---------------------------------------------------------------- look keys (presets)
import taskbar_geom  # noqa: E402
p.open(); p.resize(396, 1040); p.relayout()
d.set_option("tile_columns", 5)
d.set_option("tile_height", 50)
tr = [r for t, r in p._tile_rects() if t is not None]
check(len({r.y() for r in tr[:5]}) == 1 and tr[5].y() > tr[0].y() and tr[0].height() == 50 and P.TILE_COLS == 5,
      "tile_columns 5, tile_height 50: five per row", [r.getRect() for r in tr[:6]])
d.set_option("panel_width", 480)
check(P.WIDTH == 480 and p.width() == 480, "panel_width 480 applied while open", p.width())
p.resize(480, 1040)                              # the offscreen screen is short; full height for the picture
p.relayout()
p.tile_states["network"] = d.all_tiles["network"].state(True, "Lit")
p.hover = None
net = next(r for t, r in p._tile_rects() if t is not None and t.id == "network")
img = p.grab().toImage()
dpr = p.devicePixelRatioF()
c_on = img.pixelColor(int((net.x() + 3) * dpr), int((net.y() + 3) * dpr)).name()
d.set_option("accent_tiles", False)
img = p.grab().toImage()
c_off = img.pixelColor(int((net.x() + 3) * dpr), int((net.y() + 3) * dpr)).name()
check(c_on == P.C_ACCENT.name() and c_off == P.C_BTN_HOVER.name(), "accent_tiles off: lit tile grey", (c_on, c_off))
p.grab().save(os.path.join(SHOTS, "look-wide-5cols.png"))
spots = taskbar_geom.toast_spots(None, (0, 0, 1920, 1080), 1.0, [100, 100], 372, 16, 8, corner="tl")
check(spots == [(16, 124), (16, 16)], "toast corner top-left: newest at the top left, older below", spots)
d.set_option("toast_corner", "top-left")
check(d.toasts.corner == "top-left", "toast_corner reaches the toasts")
for k, v in (("panel_width", 396), ("tile_columns", 4), ("tile_height", 58), ("accent_tiles", True), ("toast_corner", "auto")):
    d.set_option(k, v)
check(P.WIDTH == 396 and P.TILE_COLS == 4 and P.TILE_H == 58 and P.ACCENT_TILES, "back to the defaults")
p.close()

# ---------------------------------------------------------------- night light: polled only while open
OSDLOG = os.path.join(common.TMP, "osd.log")
OSD = os.path.join(common.TMP, "osd")
with open(OSD, "w") as f:
    f.write("#!/bin/sh\necho \"$*\" >> '%s'\necho '{\"on\": true, \"why\": \"manual\", \"next_change\": null}'\n" % OSDLOG)
os.chmod(OSD, 0o755)
os.environ["NFUA_AC_OSD"] = OSD
open(os.path.join(STUB, "nightlight.present"), "w").write("1")
check("nightlight" in [t.id for t in p.shown_tiles()], "night light tile pinned and shown")
p.open(); p.resize(396, 1040); p.relayout()
d._shown()
check(spin(3, lambda: (p.tile_states.get("nightlight") or {}).get("on") is True), "read on open: lit",
      p.tile_states.get("nightlight"))
d._poll.stop()                                   # the ticks by hand from here
spin(0.5)
n0 = len(open(OSDLOG).read().splitlines())
for _ in range(3):
    d._poll_open()
spin(1.0)
n1 = len(open(OSDLOG).read().splitlines())
check(n1 == n0 + 1, "polled once per 3 ticks while open", (n0, n1))
p.close()
spin(0.3)
for _ in range(6):
    d._poll_open()
spin(0.5)
check(len(open(OSDLOG).read().splitlines()) == n1 and not d._poll.isActive(), "never polled while closed")
check(all(ln.startswith("nightlight status") for ln in open(OSDLOG).read().splitlines()), "only status asked")

# ---------------------------------------------------------------- idle: no timers while closed
spin(0.5)
check(not d._poll.isActive() and not d.events._timer.isActive(), "no timer running while closed")
testing.qt_exit(common.done("tiles dark"))
