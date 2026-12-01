#!/usr/bin/python3
"""Overlay pieces offscreen (2x): settings, layer of held keycodes, header fits, shape mask,
the shell action, the settings dialog."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixture_env  # noqa: E402

from nfua_common.testing import offscreen  # noqa: E402
TMP = offscreen.setup(app="nfua-keybinder")
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

BASE = fixture_env.make(os.path.join(TMP, "fx"))
from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QFontMetricsF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
app = QApplication([])
from nfua_keybinder import catalog, overlay, readers  # noqa: E402
from nfua_keybinder.overlay_app import OverlayWindow  # noqa: E402

t = Checks("overlay-unit")
r = readers.collect()
km = r.keymap
t.eq(overlay.settings(), {"mode": "toggle", "idle_s": 30}, "default settings")
os.makedirs(os.path.dirname(overlay.settings_file()), exist_ok=True)
with open(overlay.settings_file(), "w") as f:
    f.write('{"mode": "nonsense", "idle_s": 1}')
t.eq(overlay.settings(), {"mode": "toggle", "idle_s": 30}, "bad settings fall back to defaults")
t.eq(overlay.layer_of(set(), km), frozenset(), "nothing held")
t.eq(overlay.layer_of({km.codes["LALT"]}, km), frozenset({"alt"}), "left Alt")
t.eq(overlay.layer_of({km.codes["RCTL"], km.codes["LWIN"], km.codes["AC01"]}, km), frozenset({"ctrl", "super"}),
     "right Ctrl + Super (+ a letter)")
t.eq(overlay.guard_reason(), None, "no display: guard says nothing")
a = catalog.action_by_id("key-overlay")
t.eq((a["program"], a["args"]), ("nfua-keybinder", ["--overlay"]), "overlay as a shell action")
t.eq(catalog.shell_action("/home/jdoe/.local/bin/nfua-keybinder --overlay")["id"], "key-overlay", "its command recognised")
t.eq(overlay.bound_keys(r), [], "no overlay key by default")

w = OverlayWindow(r, {"mode": "toggle", "idle_s": 30}, keys=None, compositor=False)
w.place(QRect(0, 0, 1920, 1080))
w.show()
app.processEvents()
t.ok(w.painted, "overlay painted")
t.ok(not w.mask().isEmpty(), "shaped without a compositor")
pill = w.header_pill()
tw = QFontMetricsF(w.header_font()).horizontalAdvance(w.header_text())
t.ok(tw <= pill.width(), "header text fits its pill", (tw, pill.width()))
t.ok(w.mask().contains(pill.center()), "the pill is inside the shape")
between = w.view.mapTo(w, w.view.key_rects()["ESC"].center().toPoint())
t.ok(w.mask().contains(between), "a key is inside the shape")
esc, f1 = w.view.key_rects()["ESC"], w.view.key_rects()["FK01"]
mid = w.view.mapTo(w, ((esc.center() + f1.center()) / 2).toPoint())
t.ok(not w.mask().contains(mid), "the gap between Esc and F1 is see-through")
w.view.set_layer(frozenset({"alt"}))
w.layer = frozenset({"alt"})
t.ok("Alt:" in w.header_text(), "header names the layer")
w.grab().save(os.path.join(os.environ.get("NFUA_KEYBINDER_SHOTS") or TMP, "overlay-offscreen.png"))
w.tick()
t.eq(w.ended, None, "a tick with nothing held does not end toggle mode at once")
hw = OverlayWindow(r, {"mode": "hold", "idle_s": 30}, keys=None, compositor=True)
hw.started -= 1
hw.tick()
t.eq(hw.ended, "released", "hold mode ends when nothing is held")
from nfua_keybinder.editor import OverlayDialog  # noqa: E402
d = OverlayDialog(r)
from nfua_keybinder import gate  # noqa: E402
t.eq(d.save_b.isEnabled(), gate.writes_allowed()[0], "Save follows the gate")
t.ok("no key yet" in d.bound.text(), "dialog: no key bound yet")
d.hold_rb.setChecked(True)
d.idle.setValue(45)
t.eq(d.values(), {"mode": "hold", "idle_s": 45}, "dialog values")
testing.qt_exit(t)
