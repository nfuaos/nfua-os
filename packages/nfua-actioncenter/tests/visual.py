"""Screenshots of the panel (offscreen, 200 %): tests/visual.py [outdir]
Not a test (no checks): a manual screenshot tool, not run by tests/all.sh."""
import common  # noqa: F401
import json
import os
import sys
import time

from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(common.TMP, "shots")
    os.makedirs(out, exist_ok=True)
    app = QApplication(sys.argv[:1])
    import actioncenter
    d = actioncenter.Daemon(app)
    p = d.panel

    def shot(name):
        p.relayout()
        p.grab().save(os.path.join(out, name + ".png"))

    p.open()
    p.resize(396, 1040)
    shot("empty")
    now = time.time()
    samples = [
        ("Telegram", "Alice", "Are we still on for tomorrow? I can bring the cables and the spare monitor. Also look at https://example.com/plans/2026/winter-trip and tell me what you think, the second option looks better to me but it is a bit more expensive.", ["default", "Open", "reply", "Reply"], {}),
        ("Google Chrome", "github.com", "Build #4521 passed: all 1,204 checks green in 3m 12s.", ["default", "Open"], {}),
        ("Event Viewer", "2 new errors", "xfwm4: cannot open display\nlightdm: authentication failure", [], {"urgency": b"\x02"}),
        ("Telegram", "Bob", "ok", ["default", "Open"], {}),
        ("Telegram", "Carol", "See you at 7", ["default", "Open"], {}),
        ("Telegram", "Dave", "Sent you the file", ["default", "Open"], {}),
        ("qBittorrent", "Downloading", "ubuntu-26.04-desktop-amd64.iso", [], {"value": 64}),
        ("Home Assistant", "CO2 high", "Living room 1 142 ppm, ventilation switched on", [], {}),
    ]
    for i, (app_, s, b, a, h) in enumerate(samples):
        d.on_notify(common.notif(i + 1, app=app_, summary=s, body=b, actions=a, hints=h))
        d.store.entries[-1]["time"] = now - (len(samples) - i) * 600
    stub = os.environ["NFUA_AC_STUB"]
    for k, v in (("compositor", "0"), ("ventilation", "1"), ("dnd", "0")):
        open(os.path.join(stub, k), "w").write(v)
    open(os.path.join(stub, "ventilation.sub"), "w").write("1142 ppm")
    open(os.path.join(stub, "ventilation.warn"), "w").write("1")
    p.tile_states = {t.id: t.read() for t in d.tiles}
    p.volume = (0.3, False)
    p.brightness = 60
    p.glance = {"temp": 22.4, "hum": 41.0, "co2": 493.0}
    p.load = {"cpu": 12, "ram": 31, "gpu": 5}
    shot("full")
    art = os.path.join(out, "art.png")
    img = QImage(200, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("#7a3fb0"))
    img.save(art)
    p.media = {"bus": "org.mpris.MediaPlayer2.x", "name": "Chrome", "status": "Playing",
               "title": "Midnight City", "artist": "M83", "art": "", "can_next": True, "can_prev": True,
               "can_play": True}
    p.set_media_art(art)
    shot("media")
    p.mixer_open = True
    p.mixer = {"sinks": [{"name": "a", "label": "USB Audio Device", "default": True},
                         {"name": "b", "label": "HDMI (Monitor)", "default": False}],
               "apps": [{"id": 1, "name": "Google Chrome", "icon": "", "volume": 0.8, "muted": False},
                        {"id": 2, "name": "superMPV", "icon": "", "volume": 1.0, "muted": True}]}
    shot("mixer")
    p.mixer_open = False
    rows = [r for r in p.rows if r.kind == "card"]
    p.hover = ("card", rows[0].entry["uid"])
    shot("hover")
    p.hover = None
    p.open_groups.add("org.telegram.desktop")
    p.relayout()
    alice = next(r for r in p.rows if r.kind == "card" and r.entry["summary"] == "Alice")
    p.expanded.add(alice.entry["uid"])
    shot("expanded")
    p.expanded.clear()
    p.open_groups.clear()
    p.filter = "tele"
    p.sel = p.store.entries[5]["uid"]
    shot("filter")
    p.filter = ""
    p.sel = None
    p.undo_n = 2
    p._swipe = [rows[-1].entry["uid"], 0, 70]
    shot("swipe_undo")
    p._swipe = None
    p.undo_n = 0
    p.toggle_edit()
    shot("edit")
    p.toggle_edit()
    d.set_dnd(True, now + 3600)
    p.tile_states["dnd"] = d.all_tiles["dnd"].read()
    shot("focus_timer")
    d.set_dnd(False)
    p.tile_states["dnd"] = d.all_tiles["dnd"].read()
    d.toasts.hide_all()
    d.toasts.notify(d.store.entries[0])
    d.toasts.notify(d.store.entries[6])
    for i, t in enumerate(d.toasts.shown):
        t.grab().save(os.path.join(out, f"toast{i}.png"))
    p.collapsed = True
    shot("collapsed")
    print(out)
    d.quit()


main()
