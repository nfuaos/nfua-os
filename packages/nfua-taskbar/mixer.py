"""The Volume Mixer window (classic dark layout): the Device column with the output
device picker and its master slider, then one column per application that has an audio stream
(icon, name, vertical slider, mute button, live level meter). `nfua-taskbar --mixer`.

  Audio        the sound server's sinks and streams (no GTK widgets)
  Column       one slider column
  Mixer        the window

Talks to PipeWire / PulseAudio through `pactl` (JSON listings, the shared `pactl subscribe` of pasub.py
for changes), the same interface the speaker icon uses. Level meters read each stream's monitor with `parec` (tiny
mono 8-bit stream, peak per 40 ms). All of that runs only while the window is open.
"""
import json
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango   # noqa: E402

import apps
import pasub
from widgets import Cell, menu_item, screen_rect, set_icon

LIST = ("pactl get-default-sink; echo ---; pactl -f json list sinks; echo; echo ---; "
        "pactl -f json list sink-inputs; echo; echo ---; pactl -f json list cards")
RATE, CHUNK = 4000, 160                 # meter stream: 4000 one-byte samples a second, read 25 times a second
SYSTEM_SOUNDS = "System Sounds"


def run(argv, flags=Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE):
    launcher = Gio.SubprocessLauncher.new(flags)
    launcher.setenv("LC_ALL", "C", True)
    return launcher.spawnv(argv)


def percent(volume):
    """Loudest channel of a pactl JSON "volume" object, in %."""
    best = 0
    for ch in (volume or {}).values():
        try:
            best = max(best, int(str(ch.get("value_percent", "0")).strip().rstrip("%")))
        except (ValueError, AttributeError):
            pass
    return best


def parse(text):
    """-> (default sink name, sinks, apps). apps = streams grouped per application."""
    parts = (text or "").split("\n---\n")
    if len(parts) < 3:
        return "", [], []
    default = parts[0].strip()

    def load(chunk):
        try:
            data = json.loads(chunk)
        except ValueError:
            return []
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
    sinks = []
    for s in load(parts[1])[:32]:
        name = str(s.get("name") or "")
        if name:
            sp = s.get("properties") if isinstance(s.get("properties"), dict) else {}
            sinks.append({"index": s.get("index"), "name": name, "description": str(s.get("description") or name)[:120],
                          "mute": bool(s.get("mute")), "level": percent(s.get("volume")), "properties": sp})
    groups = {}
    for s in load(parts[2])[:200]:
        p = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        idx = s.get("index")
        if not isinstance(idx, int):
            continue
        event = p.get("media.role") == "event"
        name = SYSTEM_SOUNDS if event else str(p.get("application.name") or p.get("application.process.binary")
                                                or p.get("media.name") or "Unknown")[:80]
        key = "system-sounds" if event else "%s/%s" % (name, p.get("application.process.id") or "")
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"key": key, "name": name, "indexes": [], "level": 0, "mute": True,
                               "icon": "" if event else str(p.get("application.icon_name") or ""),
                               "binary": str(p.get("application.process.binary") or ""), "system": event,
                               "sink": s.get("sink")}
        g["indexes"].append(idx)
        g["level"] = max(g["level"], percent(s.get("volume")))
        g["mute"] = g["mute"] and bool(s.get("mute"))
    order = sorted(groups.values(), key=lambda g: (not g["system"], min(g["indexes"])))
    return default, sinks, order[:40]


def parse_cards(chunk):
    """Parse `pactl -f json list cards` output into normalized card dicts."""
    try:
        data = json.loads(chunk or "[]")
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for c in data[:32]:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        props = c.get("properties") if isinstance(c.get("properties"), dict) else {}
        profiles = c.get("profiles") if isinstance(c.get("profiles"), dict) else {}
        out.append({
            "index": c.get("index"),
            "name": str(c.get("name")),
            "driver": str(c.get("driver") or ""),
            "description": str(props.get("device.description") or props.get("device.alias") or c.get("name"))[:120],
            "active_profile": str(c.get("active_profile") or ""),
            "profiles": profiles,
            "properties": props,
        })
    return out


def is_bluetooth_card(card):
    props = card.get("properties") or {}
    name = str(card.get("name") or "")
    return (name.startswith("bluez_card.") or props.get("device.api") == "bluez5"
            or props.get("device.bus") == "bluetooth" or card.get("driver") == "bluez5")


def bluetooth_profiles(card):
    """If CARD is an active Bluetooth audio card supporting both A2DP and HFP/HSP, return its switch info, else None."""
    if not is_bluetooth_card(card):
        return None
    active = card.get("active_profile") or ""
    if not active or active == "off":
        return None
    profiles = card.get("profiles") or {}

    def avail(p):
        return isinstance(p, dict) and p.get("available") not in (False, "no")

    def prio(item):
        pname, p = item
        try:
            pr = int(p.get("priority") or 0)
        except (TypeError, ValueError):
            pr = 0
        return (pr, pname == "a2dp-sink" or pname == "headset-head-unit")

    a2dp_cands = [(k, v) for k, v in profiles.items() if k.startswith("a2dp") and avail(v)]
    hfp_cands = [(k, v) for k, v in profiles.items()
                 if k.startswith(("headset", "handsfree", "hfp", "hsp")) and avail(v)]
    if not a2dp_cands or not hfp_cands:
        return None
    a2dp_name = max(a2dp_cands, key=prio)[0]
    hfp_name = max(hfp_cands, key=prio)[0]
    if active.startswith("a2dp"):
        mode = "a2dp"
    elif active.startswith(("headset", "handsfree", "hfp", "hsp")):
        mode = "headset"
    else:
        return None
    return {"card": card["name"], "description": card["description"], "active_profile": active,
            "mode": mode, "a2dp": a2dp_name, "headset": hfp_name}


def app_icon(g, index=None):
    """(icon, fallback) for an application audio stream group."""
    if g["system"]:
        return "preferences-desktop-sound", "audio-volume-high-symbolic"
    if g["icon"]:
        return g["icon"], "audio-x-generic"
    if index is not None and g["binary"]:
        try:
            _key, app = index.match(g["binary"], g["binary"], "")
            if app is not None and app.get_icon() is not None:
                return app.get_icon(), "audio-x-generic"
        except Exception:
            pass
    return g["binary"] or "audio-x-generic", "audio-x-generic"


class Audio:
    def __init__(self, on_change):
        self.on_change = on_change
        self.default, self.sinks, self.apps, self.cards = "", [], [], []
        self.ok = False
        self._sub = None
        self._alive = False
        self._timer = 0
        self._reading = self._again = False

    def start(self):
        self._alive = True
        self._subscribe()
        self.refresh()

    def stop(self):
        self._alive = False
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._sub is not None:
            pasub.unlisten(self._sub)
            self._sub = None

    def _subscribe(self):
        """The process's one shared `pactl subscribe` (pasub.py): inside the taskbar the speaker icon
        and the microphone rule hear the same one, the mixer adds no child of its own."""
        def got(line):
            if not self._alive:
                return
            if line is None:                         # the sound server is back
                self.refresh()
            elif ("sink" in line or "card" in line or "server" in line) and not self._timer:
                self._timer = GLib.timeout_add(40, self._now)
        self._sub = pasub.listen(got)

    def _now(self):
        self._timer = 0
        self.refresh()
        return False

    def refresh(self):
        if self._reading:
            self._again = True
            return
        try:
            p = run(["/bin/sh", "-c", LIST])
        except GLib.Error:
            return
        self._reading = True

        def done(proc, res):
            self._reading = False
            try:
                _ok, out, _err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                out = ""
            if not self._alive:
                return
            self.default, self.sinks, self.apps = parse(out)
            parts = (out or "").split("\n---\n")
            self.cards = parse_cards(parts[3]) if len(parts) > 3 else []
            self.ok = bool(self.sinks)
            self.on_change()
            if self._again:
                self._again = False
                self.refresh()
        p.communicate_utf8_async(None, None, done)

    def sink(self):
        return next((s for s in self.sinks if s["name"] == self.default), self.sinks[0] if self.sinks else None)

    def sink_for(self, index):
        return next((s for s in self.sinks if s.get("index") == index), None)

    def bluetooth_card(self):
        """Active Bluetooth card info (prefers the card matching the current default sink)."""
        cur = self.sink()
        bt = []
        for c in self.cards:
            info = bluetooth_profiles(c)
            if info is not None:
                bt.append((c, info))
        if not bt:
            return None
        if cur is not None:
            cp = cur.get("properties") or {}
            cname = cur.get("name") or ""
            for c, info in bt:
                if (cp.get("device.name") == c["name"]
                        or (c.get("index") is not None and str(cp.get("device.card") or "") == str(c["index"]))
                        or c["name"].replace("bluez_card.", "") in cname):
                    return info
        return bt[0][1]

    def move_app(self, group, sink_name):
        for idx in (group or {}).get("indexes") or ():
            self.pactl("move-sink-input", idx, sink_name)

    def set_card_profile(self, card_name, profile):
        self.pactl("set-card-profile", card_name, profile)

    @staticmethod
    def pactl(*args):
        try:
            run(["pactl", *[str(a) for a in args]], Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            pass


class Meter:
    """Peak level of one stream (or of a sink's monitor), read from a `parec` child."""

    def __init__(self, target, on_level):
        """target = ("stream", index) or ("sink", name)."""
        self.on_level = on_level
        self.level = 0.0
        self.alive = True
        argv = ["parec", "--raw", "--format=u8", "--channels=1", "--rate=%d" % RATE, "--latency-msec=40",
                "--client-name=nfua-taskbar-meter"]
        if target[0] == "stream":
            argv.append("--monitor-stream=%d" % target[1])
        else:
            argv += ["-d", "%s.monitor" % target[1]]
        try:
            self.proc = run(apps.helper_argv(argv))
        except GLib.Error:
            self.proc = None
            return
        self.pipe = self.proc.get_stdout_pipe()
        self.pipe.read_bytes_async(CHUNK, GLib.PRIORITY_LOW, None, self._got)

    def _got(self, pipe, res):
        try:
            data = pipe.read_bytes_finish(res).get_data()
        except GLib.Error:
            data = b""
        if not self.alive or not data:
            return
        peak = max(abs(b - 128) for b in data) / 127.0
        self.level = max(min(1.0, peak), self.level * 0.75)      # falls back smoothly
        if self.level < 0.01:
            self.level = 0.0
        self.on_level(self.level)
        pipe.read_bytes_async(CHUNK, GLib.PRIORITY_LOW, None, self._got)

    def stop(self):
        self.alive = False
        if self.proc is not None:
            self.proc.force_exit()
            self.proc = None


# ------------------------------------------------------------------------------------------
class Column(Gtk.Box):
    WIDTH = 104

    def __init__(self, mixer, key, device=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.mixer, self.key, self.device = mixer, key, device
        self.get_style_context().add_class("mixer-column")
        self.set_size_request(self.WIDTH, -1)
        self.level, self.muted, self.name_text, self.icon_name = 0, False, "", None
        self.meter = None
        self.meter_target = None
        self.image = Gtk.Image()
        self.image.set_size_request(32, 32)
        self.image.set_margin_top(10)
        self.pack_start(self.image, False, False, 0)
        self.name = Gtk.Label(xalign=0.5)
        self.name.set_ellipsize(Pango.EllipsizeMode.END)
        self.name.set_max_width_chars(11)
        self.name.set_justify(Gtk.Justification.CENTER)
        if device:                                   # the device picker: name + arrow, opens the list
            self.picker = Cell("mixer-picker", on_click=lambda _c, ev: ev.button == 1 and mixer.pick_device(self.picker, ev))
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            box.set_halign(Gtk.Align.CENTER)
            box.pack_start(self.name, False, False, 0)
            arrow = Gtk.Box()
            arrow.get_style_context().add_class("mixer-arrow")
            arrow.set_size_request(8, 4)
            arrow.set_valign(Gtk.Align.CENTER)
            box.pack_start(arrow, False, False, 0)
            self.picker.add(box)
            self.picker.set_margin_top(6)
            self.pack_start(self.picker, False, False, 0)
        else:
            self.picker = None
            self.name.set_margin_top(8)
            self.name.set_margin_bottom(2)
            self.pack_start(self.name, False, False, 0)
            self.sink_picker = Cell("mixer-picker", "mixer-app-sink",
                                    on_click=lambda _c, ev: ev.button == 1 and mixer.pick_app_sink(self, self.sink_picker, ev))
            sbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            sbox.set_halign(Gtk.Align.CENTER)
            self.sink_label = Gtk.Label(xalign=0.5)
            self.sink_label.set_ellipsize(Pango.EllipsizeMode.END)
            self.sink_label.set_max_width_chars(10)
            self.sink_label.get_style_context().add_class("dim")
            sbox.pack_start(self.sink_label, False, False, 0)
            sarrow = Gtk.Box()
            sarrow.get_style_context().add_class("mixer-arrow")
            sarrow.set_size_request(8, 4)
            sarrow.set_valign(Gtk.Align.CENTER)
            sbox.pack_start(sarrow, False, False, 0)
            self.sink_picker.add(sbox)
            self.sink_picker.set_no_show_all(True)
            self.pack_start(self.sink_picker, False, False, 0)
        mid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        mid.set_halign(Gtk.Align.CENTER)
        mid.set_margin_top(10)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, 0, mixer.top, 1)
        self.scale.set_inverted(True)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(-1, 150)
        self.scale.set_increments(mixer.step, mixer.step)
        self._sid = self.scale.connect("value-changed", self._moved)
        mid.pack_start(self.scale, False, False, 0)
        self.bar = Gtk.LevelBar.new_for_interval(0.0, 1.0)
        self.bar.set_orientation(Gtk.Orientation.VERTICAL)
        self.bar.set_inverted(True)
        self.bar.set_size_request(6, 150)
        for name in ("low", "high", "full"):         # one colour for the whole bar
            self.bar.remove_offset_value(name)
        mid.pack_start(self.bar, False, False, 0)
        self.pack_start(mid, True, True, 0)
        self.number = Gtk.Label(label="0")
        self.number.get_style_context().add_class("dim")
        self.number.set_margin_top(4)
        self.pack_start(self.number, False, False, 0)
        self.mute = Cell("mixer-mute", on_click=lambda _c, ev: ev.button == 1 and mixer.toggle_mute(self))
        self.mute_image = Gtk.Image()
        self.mute.add(self.mute_image)
        self.mute.set_halign(Gtk.Align.CENTER)
        self.mute.set_margin_top(6)
        self.mute.set_margin_bottom(10)
        self.pack_start(self.mute, False, False, 0)
        self._mute_icon = None
        self.peak = 0.0
        self.connect("destroy", lambda *_: self.stop_meter())

    def _moved(self, scale):
        v = int(round(scale.get_value()))
        if v != self.level:
            self.mixer.set_level(self, v)

    def show_state(self, name, icon, level, muted, fallback):
        if (name, icon) != (self.name_text, self.icon_name):
            self.name_text, self.icon_name = name, icon
            self.name.set_text(name)
            self.name.set_tooltip_text(name)
            set_icon(self.image, icon, 32, fallback)
        self.level, self.muted = level, muted
        self.scale.handler_block(self._sid)
        self.scale.set_value(min(level, self.mixer.top))
        self.scale.handler_unblock(self._sid)
        self.number.set_text(str(level))
        want = "audio-volume-muted-symbolic" if muted or level == 0 else "audio-volume-high-symbolic"
        if want != self._mute_icon:
            self._mute_icon = want
            set_icon(self.mute_image, want, 16)
        self.mute.set_class("muted", muted)
        self.mute.set_tooltip_text("Unmute" if muted else "Mute")

    def set_meter(self, target):
        if target == self.meter_target:
            return
        self.stop_meter()
        self.meter_target = target
        if target is not None:
            self.meter = Meter(target, self._peak)

    def _peak(self, level):
        self.peak = 0.0 if self.muted else level * min(self.level, 100) / 100.0
        self.bar.set_value(self.peak)

    def stop_meter(self):
        if self.meter is not None:
            self.meter.stop()
            self.meter = None
        self.meter_target = None
        self.peak = 0.0
        self.bar.set_value(0.0)

    def state(self):
        return {"key": self.key, "name": self.name_text, "level": self.level, "muted": self.muted,
                "peak": round(self.peak, 3), "rect": screen_rect(self), "scale": screen_rect(self.scale),
                "mute": screen_rect(self.mute), "picker": screen_rect(self.picker) if self.picker else None,
                "meter": screen_rect(self.bar)}


# ------------------------------------------------------------------------------------------
class Mixer(Gtk.Window):
    current = None

    def __init__(self, cfg, index=None, on_closed=None):
        super().__init__(title="Volume Mixer")
        vol = cfg["volume"]
        self.top, self.step = int(vol["max"]), int(vol["step"])
        self.index = index
        self.on_closed = on_closed
        self.set_icon_name("nfua-taskbar-mixer")
        self.set_wmclass("nfua-taskbar-mixer", "Nfua-taskbar-mixer")
        self.get_style_context().add_class("mixer")
        self.set_default_size(4 * Column.WIDTH + 60, -1)
        self.columns = {}
        self.menu = None
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        left.pack_start(self._caption("Device"), False, False, 0)
        self.device = Column(self, "device", device=True)
        left.pack_start(self.device, True, True, 0)
        outer.pack_start(left, False, False, 0)
        sep = Gtk.Box()
        sep.get_style_context().add_class("mixer-sep")
        sep.set_size_request(1, -1)
        outer.pack_start(sep, False, False, 0)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.pack_start(self._caption("Applications"), False, False, 0)
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.scroller.set_overlay_scrolling(False)
        self.row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.empty = Gtk.Label(label="No application is playing sound")
        self.empty.get_style_context().add_class("dim")
        self.empty.set_margin_start(24)
        self.empty.set_margin_end(24)
        self.row.pack_start(self.empty, False, False, 0)
        self.scroller.add(self.row)
        right.pack_start(self.scroller, True, True, 0)
        outer.pack_start(right, True, True, 0)
        self.add(outer)
        bar = self.scroller.get_hscrollbar()             # keep the Device column level with the others
        for signal in ("map", "unmap"):
            bar.connect(signal, lambda *_: GLib.idle_add(self._level_columns))
        self.audio = Audio(self.sync)
        self.connect("key-press-event", self._key)
        self.connect("destroy", self._destroyed)
        self.connect("configure-event", self._moved)
        self.connect("delete-event", lambda *_: self._save() or False)
        self.audio.start()
        outer.show_all()
        self.placed = self._place()
        if self.placed == "first":                     # once shown, the frame's corner exactly at the target
            self._map_sig = self.connect("map-event", self._replace)

    # ---- where it opens (user, 2026-11-20: "make the window appear there ... he doesn't save position")
    PLACE_FILE = "mixer-window.json"

    @classmethod
    def place_file(cls):
        return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "nfua", "taskbar", cls.PLACE_FILE)

    def _screens(self):
        """Work areas of the monitors (logical px), primary first."""
        d = Gdk.Display.get_default()
        mons = [d.get_monitor(i) for i in range(d.get_n_monitors())]
        prim = d.get_primary_monitor()
        mons.sort(key=lambda m: m != prim)
        out = []
        for m in mons:
            r = m.get_workarea()
            out.append((r.x, r.y, r.width, r.height))
        if not out:                       # a hot-plug left no monitor for a moment: the whole screen
            import widgets
            out.append(widgets.monitor_geometry(d))
        return out

    def _bar(self):
        """(speaker rect, bar rect, edge) in logical px from the taskbar's geometry file, or None."""
        try:
            with open(__import__("wire").GEOMETRY_FILE) as f:
                g = json.load(f)
            sc = max(1, int(g.get("gtk_scale") or g.get("scale") or 1))     # GTK's whole scale (logical px here)
            vol = (g.get("parts") or {}).get("volume")
            bar = g.get("rect")
            if not vol or not bar:
                return None
            return [v / sc for v in vol], [v / sc for v in bar], g.get("edge", "bottom")
        except (OSError, ValueError, TypeError):
            return None

    def target(self):
        """(corner, x, y): where the window's frame corner that touches the bar goes, next to the
        speaker icon as the stock mixer: a bottom bar: the bottom-right corner at the icon's right
        edge just above the bar; a top bar: the top-right corner just below it; a side bar: beside
        it, level with the icon's bottom. No geometry file: the work area's bottom-right corner."""
        b = self._bar()
        if b is None:
            s = self._screens()[0]
            return "se", s[0] + s[2], s[1] + s[3]
        vol, bar, edge = b
        if edge == "top":
            return "ne", vol[0] + vol[2], bar[1] + bar[3]
        if edge == "left":
            return "sw", bar[0] + bar[2], vol[1] + vol[3]
        if edge == "right":
            return "se", bar[0], vol[1] + vol[3]
        return "se", vol[0] + vol[2], bar[1]

    def first_place(self, w, h):
        """A first guess for the top-left corner (the frame is not known before it is shown)."""
        corner, x, y = self.target()
        return int(x - w if "e" in corner else x), int(y - h if "s" in corner else y)

    def _place(self):
        """Where it opens: the saved place when it is still mostly on a screen, else the first-open
        rule. Returns "saved" or "first" (tests)."""
        __import__("wire")
        from nfua_common import winstate
        nat = self.get_preferred_size()[1]
        w, h = max(nat.width, 4 * Column.WIDTH + 60), nat.height
        g = None
        try:
            with open(self.place_file()) as f:
                g = winstate.parse(json.load(f).get("geometry"))
        except (OSError, ValueError, AttributeError):
            g = None
        screens = self._screens()
        if g is not None:
            r = (g["x"], g["y"], g["w"], g["h"])
            if any(winstate._overlap(r, s) * 2 >= r[2] * r[3] for s in screens):
                x, y, w2, h2 = winstate.fit(g, screens, min_size=(w // 2, h // 2), default=(w, h))
                self.move(x, y)
                self.resize(w2, h2)
                self._geo = (x, y, w2, h2)
                return "saved"
        x, y = self.first_place(w, h)
        self.move(x, y)
        self._geo = (x, y, w, h)
        return "first"

    def _replace(self, *_a):
        """Shown: the frame is known now (title bar, borders): moved so its corner is exactly at
        the target, inside the work area."""
        self.disconnect(self._map_sig)

        def again():
            gw = self.get_window()
            if gw is None:
                return False
            f = gw.get_frame_extents()
            corner, tx, ty = self.target()
            dx = tx - (f.x + f.width if "e" in corner else f.x)
            dy = ty - (f.y + f.height if "s" in corner else f.y)
            px, py = self.get_position()
            self.move(int(px + dx), int(py + dy))
            w, h = self.get_size()
            self._geo = (int(px + dx), int(py + dy), w, h)
            return False
        GLib.timeout_add(120, again)
        return False

    def _moved(self, _w, ev):
        if self.get_mapped():
            x, y = self.get_position()
            w, h = self.get_size()
            self._geo = (x, y, w, h)
        return False

    def _save(self):
        geo = getattr(self, "_geo", None)
        if not geo:
            return
        from nfua_common import winstate
        path = self.place_file()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w") as f:
                json.dump({"geometry": winstate.pack(*geo)}, f)
            os.replace(path + ".tmp", path)
        except OSError:
            pass

    def _level_columns(self):
        bar = self.scroller.get_hscrollbar()
        self.device.set_margin_bottom(bar.get_allocated_height() if bar.get_mapped() else 0)
        return False

    @staticmethod
    def _caption(text):
        lab = Gtk.Label(label=text, xalign=0)
        lab.get_style_context().add_class("mixer-caption")
        return lab

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.destroy()
            return True
        return False

    def _destroyed(self, *_a):
        self._save()
        self.audio.stop()
        for col in [self.device] + list(self.columns.values()):
            col.stop_meter()
        if Mixer.current is self:
            Mixer.current = None
        if self.on_closed:
            self.on_closed()

    def _app_icon(self, g):
        """(icon, fallback) for an application column."""
        return app_icon(g, self.index)

    def sync(self):
        a = self.audio
        sink = a.sink()
        if sink is None:
            self.device.show_state("No output device", "audio-volume-muted-symbolic", 0, True, "audio-volume-muted-symbolic")
            self.device.set_sensitive(False)
            self.device.set_meter(None)
        else:
            self.device.set_sensitive(True)
            theme = Gtk.IconTheme.get_default()
            icon = next((n for n in ("audio-speakers", "audio-card") if theme.has_icon(n)),
                        "audio-volume-high-symbolic")
            self.device.show_state(sink["description"], icon, sink["level"], sink["mute"], "audio-volume-high-symbolic")
            self.device.set_meter(("sink", sink["name"]))
        seen = set()
        many_sinks = len(a.sinks) > 1
        for pos, g in enumerate(a.apps):
            seen.add(g["key"])
            col = self.columns.get(g["key"])
            if col is None:
                col = self.columns[g["key"]] = Column(self, g["key"])
                self.row.pack_start(col, False, False, 0)
                col.show_all()
            self.row.reorder_child(col, pos)
            col.group = g
            icon, fallback = self._app_icon(g)
            col.show_state(g["name"], icon, g["level"], g["mute"], fallback)
            col.set_meter(("stream", g["indexes"][0]))
            routed = a.sink_for(g.get("sink"))
            col.sink_picker.set_visible(many_sinks)
            if many_sinks:
                col.sink_label.set_text((routed or sink or {}).get("description") or "Output")
                col.sink_picker.set_tooltip_text("Output: %s" % ((routed or sink or {}).get("description") or ""))
                col.sink_picker.show_all()
        for key in [k for k in self.columns if k not in seen]:
            self.columns.pop(key).destroy()
        self.empty.set_visible(not self.columns)

    # ---- what the controls do
    def set_level(self, col, level):
        level = max(0, min(self.top, int(level)))
        col.level = level
        col.number.set_text(str(level))
        if col.device:
            sink = self.audio.sink()
            if sink:
                if sink["mute"] and level > 0:
                    self.audio.pactl("set-sink-mute", sink["name"], "0")
                self.audio.pactl("set-sink-volume", sink["name"], "%d%%" % level)
        else:
            for idx in col.group["indexes"]:
                self.audio.pactl("set-sink-input-volume", idx, "%d%%" % level)

    def toggle_mute(self, col):
        new = not col.muted
        if col.device:
            sink = self.audio.sink()
            if sink:
                self.audio.pactl("set-sink-mute", sink["name"], "1" if new else "0")
        else:
            for idx in col.group["indexes"]:
                self.audio.pactl("set-sink-input-mute", idx, "1" if new else "0")

    def pick_device(self, anchor, event):
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)
        menu.get_style_context().add_class("barmenu")
        for s in self.audio.sinks:
            menu.append(menu_item(s["description"], lambda s=s: self.audio.pactl("set-default-sink", s["name"]),
                                  bold=s["name"] == self.audio.default))
        menu.show_all()
        menu.attach_to_widget(anchor, None)
        self.menu = menu

        def gone(m):
            if self.menu is m:
                self.menu = None
            GLib.idle_add(lambda: (m.detach() if m.get_attach_widget() is not None else None, m.destroy()) and False)
        menu.connect("deactivate", gone)
        pos = anchor.translate_coordinates(self, 0, 0)
        rect = Gdk.Rectangle()
        rect.x, rect.y = tuple(pos)[-2:] if pos else (0, 0)
        rect.width, rect.height = anchor.get_allocated_width(), anchor.get_allocated_height()
        menu.popup_at_rect(self.get_window(), rect, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, event)

    def pick_app_sink(self, col, anchor, event):
        if len(self.audio.sinks) < 2 or not getattr(col, "group", None):
            return
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)
        menu.get_style_context().add_class("barmenu")
        cur_idx = col.group.get("sink")
        for s in self.audio.sinks:
            menu.append(menu_item(s["description"], lambda s=s, g=col.group: self.audio.move_app(g, s["name"]),
                                  bold=s.get("index") == cur_idx))
        menu.show_all()
        menu.attach_to_widget(anchor, None)
        self.menu = menu

        def gone(m):
            if self.menu is m:
                self.menu = None
            GLib.idle_add(lambda: (m.detach() if m.get_attach_widget() is not None else None, m.destroy()) and False)
        menu.connect("deactivate", gone)
        pos = anchor.translate_coordinates(self, 0, 0)
        rect = Gdk.Rectangle()
        rect.x, rect.y = tuple(pos)[-2:] if pos else (0, 0)
        rect.width, rect.height = anchor.get_allocated_width(), anchor.get_allocated_height()
        menu.popup_at_rect(self.get_window(), rect, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, event)

    def state(self):
        hadj = self.scroller.get_hadjustment()
        gw = self.get_window()
        fr = gw.get_frame_extents() if gw is not None else None
        sc = self.get_scale_factor()
        return {"open": True, "rect": screen_rect(self), "placed": self.placed,
                "frame": [fr.x * sc, fr.y * sc, fr.width * sc, fr.height * sc] if fr is not None else None, "default": self.audio.default, "top": self.top,
                "devices": [s["description"] for s in self.audio.sinks],
                "device": self.device.state(),
                "apps": [self.columns[g["key"]].state() for g in self.audio.apps if g["key"] in self.columns],
                "menu": bool(self.menu),
                "scroll": {"shown": hadj.get_upper() > hadj.get_page_size() + 1, "value": hadj.get_value(),
                           "upper": hadj.get_upper(), "page": hadj.get_page_size()},
                "empty": self.empty.get_visible()}


def state():
    return Mixer.current.state() if Mixer.current is not None else {"open": False}


def show(cfg, index=None, on_closed=None):
    """Open the Volume Mixer, or bring the open one to the front."""
    if Mixer.current is None:
        Mixer.current = Mixer(cfg, index, on_closed)
        Mixer.current.show()
    Mixer.current.present_with_time(Gtk.get_current_event_time() or Gdk.CURRENT_TIME)
    return Mixer.current


def standalone():
    """The mixer without a running taskbar (same look: the taskbar's style sheets). One window:
    a second call brings the first to the front."""
    import config
    app = Gtk.Application(application_id=__import__("wire").APP_ID + ".Mixer",
                          flags=Gio.ApplicationFlags.FLAGS_NONE)

    def activate(_app):
        if Mixer.current is None:
            cfg = config.Config()
            import look
            from nfua_common import theme
            sheets = look.Sheets(Gdk.Screen.get_default())       # dark or light, as the shell says
            theme.on_change(sheets.load)                          # and follows a change while open
            win = show(cfg, apps.AppIndex())
            app.add_window(win)
        else:
            show(None)
    app.connect("activate", activate)
    return app.run([])
