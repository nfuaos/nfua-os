"""Logo states: the Start logo shows what is going on (a microphone in use, Game Mode, ...).

A logo state is a named look with a priority (config start.logo_states). It is on while at least
one holder holds it:
  - "command": `nfua-taskbar --logo-state NAME on|off [SECONDS]` (any program or script; with
    SECONDS it goes off by itself after that long),
  - "rule:<n>": a behaviour rule of start.logo_rules (trigger -> state) whose trigger is active.
The logo is the base look (start.logo_pattern / logo_colours) with every state that is on put on
top, lowest priority first; a state's "base" squares let what is under them show, so a state that
names all nine squares hides everything below it, one that names only the centre changes only the
centre. Two states with the same priority: the one switched on later lies on top.

Triggers (all event-driven, nothing polls):
  - "mic": an application captures from a real microphone (a source that is not a sink's monitor;
    paused / corked streams do not count). Learned from `pactl subscribe` + the source and
    source-output LISTS; no sound is ever recorded or read.
  - "camera": an application has a camera open (CameraWatch: V4L2 device nodes opened, by
    inotify + the holders' /proc fd links; PipeWire camera nodes running, from `pw-dump
    --monitor`). start.logo_camera false switches every camera rule off.
  - "file": a file's JSON key is true (`key`), or the file is there and not empty (no `key`).
    inotify on the file's folder (or, while that is missing, on its nearest folder that exists,
    for creations only).

The Clock app (nfua-clock) is read as well (start.logo_clock, default on): its state file
`$XDG_RUNTIME_DIR/nfua/clock/state.json` (start.clock_file) is watched like a file trigger. While
a timer or a focus phase runs, the eight outer squares are a ring that starts full and drains
clockwise, the top-centre square going out first ("clock", priority 40: under Game Mode): accent
while it runs with the centre yellow (start.logo_clock_centre #ffd400; start.logo_clock_tick steady,
or "blink" = the centre dims once a second instead), grey while paused. A finished timer that still rings
("clock-ringing", priority 90: over Game Mode) turns every square the first colour of
start.logo_clock_done (bright yellow), then the second (blue) sweeps clockwise round the ring from
the top centre, square by square, then the first again, and so on (one step per
start.logo_clock_step ms; the centre takes the colour that has just gone round) until the Clock
rewrites its file. Timers run only for that: one per square change while a timer runs (plus one a
second with "blink"), the sweep only while it rings, none at all otherwise.

No GTK in this file (GLib / Gio only).
"""
import ctypes
import json
import os
import struct
import time

from gi.repository import Gio, GLib

import pasub
import startlogo

BUILTIN_STATES = {
    # a microphone in use: the centre square red, the rest as it is
    "mic": {"squares": ["base"] * 4 + ["red"] + ["base"] * 4, "priority": 80},
    # a camera in use: the middle row's left and right squares teal (start.logo_camera_colour);
    # never the same squares as "mic", so both show together
    "camera": {"squares": ["base"] * 3 + ["#008080", "base", "#008080"] + ["base"] * 3, "priority": 81},
    # Game Mode: crosshair, the four arms green, the "off" squares hidden so only the 4 green crosshair arms show
    "game": {"squares": ["off", "green", "off", "green", "off", "green", "off", "green", "off"],
             "off": "hidden", "priority": 50},
    # the Clock app: a running timer (its layer is set by ClockWatch as the time runs) / time is up
    "clock": {"squares": ["base"] * 9, "priority": 40},
    "clock-ringing": {"squares": ["accent"] * 9, "priority": 90},
    # the winning per-program rule of logo-patterns.json (patterns.py; its squares set as it changes)
    "rule": {"squares": ["base"] * 9, "priority": 60},
}
PRIVACY = ("mic", "camera")              # with start.logo_effects off, only these, and only with start.logo_privacy
CLOCK_FILE = "$XDG_RUNTIME_DIR/nfua/clock/state.json"
RING = (1, 2, 5, 8, 7, 6, 3, 0)          # the outer squares clockwise from the top middle
PAUSED = "#8a8a8a"
CLOCK_CENTRE = "#ffd400"                 # running timer centre square (start.logo_clock_centre)
CLOCK_CENTRE_DIM = "#9e8200"             # dimmed phase of the running timer centre when blinking (~62 %)
DONE = ("#ffd400", "#1e6fff")            # time is up: bright yellow, blue (start.logo_clock_done)


def _expand(path):
    run = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    return os.path.expanduser(str(path).replace("$XDG_RUNTIME_DIR", run).replace("${XDG_RUNTIME_DIR}", run))


def check_state(name, st):
    """A state from the config, checked: {"layer": 9 specs, "priority": int, "off": word|None}."""
    if not isinstance(name, str) or not 0 < len(name) <= 40 or not all(c.isalnum() or c in "-_." for c in name):
        raise ValueError("state name: 1-40 letters, digits, - _ .")
    layer = startlogo.layer_look(st)
    prio = st.get("priority", 50)
    if isinstance(prio, bool) or not isinstance(prio, int) or not -1000 <= prio <= 1000:
        raise ValueError("priority: whole number -1000 to 1000")
    off = st.get("off")
    if off not in (None, "hidden", "dark"):
        raise ValueError("off: hidden / dark")
    return {"layer": layer, "priority": prio, "off": off}


def check_states(value):
    """start.logo_states: {name: state}. Returns the same, checked (raises ValueError)."""
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or len(value) > 50:
        raise ValueError("an object {name: state}")
    for name, st in value.items():
        check_state(name, st)
    return value


def check_rule(rule):
    if not isinstance(rule, dict) or not isinstance(rule.get("state"), str):
        raise ValueError("a rule is {\"trigger\": ..., \"state\": NAME}")
    kind = rule.get("trigger")
    if kind == "mic":
        ign = rule.get("ignore", [])
        if not isinstance(ign, list) or not all(isinstance(x, str) for x in ign):
            raise ValueError("mic ignore: a list of program names")
    elif kind == "camera":
        ign = rule.get("ignore", [])
        if not isinstance(ign, list) or not all(isinstance(x, str) for x in ign):
            raise ValueError("camera ignore: a list of program names")
    elif kind == "file":
        if not isinstance(rule.get("path"), str) or not rule["path"]:
            raise ValueError("file trigger needs a path")
        if rule.get("key") is not None and not isinstance(rule.get("key"), str):
            raise ValueError("key: a name")
    else:
        raise ValueError("trigger: mic / camera / file")
    return rule


# ------------------------------------------------------------------------------------------
class Engine:
    def __init__(self, changed, log=print):
        self.changed, self.log = changed, log
        self.states = {}           # name -> checked state
        self.holders = {}          # name -> {holder: since}
        self.timers = {}           # name -> GLib source of a command's timeout
        self.triggers = []         # running trigger objects
        self._rules_key = None
        self.errors = []
        self.clock = None          # ClockWatch while start.logo_clock is on

    # ---- configuration (at start and on every reload)
    def configure(self, start_cfg):
        states = dict(BUILTIN_STATES)
        colour = start_cfg.get("logo_camera_colour") or "#008080"
        states["camera"] = dict(states["camera"], squares=["base"] * 3 + [colour, "base", colour] + ["base"] * 3)
        user = start_cfg.get("logo_states") or {}
        if isinstance(user, dict):
            for name, st in user.items():
                states[name] = dict(states.get(name, {}), **st) if isinstance(st, dict) else st
        kept = self.states.get("rule")                # the per-program rule's look outlives a rebuild
        self.states, self.errors = {}, []
        for name, st in states.items():
            try:
                self.states[name] = check_state(name, st)
            except (ValueError, TypeError) as e:
                self.errors.append("state %s: %s" % (name, e))
        if kept is not None and "rule" in self.states:
            self.states["rule"]["layer"], self.states["rule"]["off"] = list(kept["layer"]), kept["off"]
        rules = start_cfg.get("logo_rules")
        rules = rules if isinstance(rules, list) else []
        if not start_cfg.get("logo_camera", True):
            rules = [r for r in rules if not (isinstance(r, dict) and r.get("trigger") == "camera")]
        key = json.dumps(rules, sort_keys=True)
        if key != self._rules_key:
            self._rules_key = key
            self._stop_triggers()
            for i, rule in enumerate(rules):
                try:
                    check_rule(rule)
                except ValueError as e:
                    self.errors.append("rule %d: %s" % (i, e))
                    continue
                holder = "rule:%d" % i
                cb = (lambda on, h=holder, s=rule["state"]: self._hold(s, h, on))
                kind = {"mic": MicWatch, "camera": CameraWatch}.get(rule["trigger"], FileWatch)
                t = kind(rule, cb, self.log)
                t.holder = holder
                self.triggers.append(t)
        for name in list(self.holders):            # a state taken out of the config is no longer shown
            if name not in self.states:
                self.holders.pop(name)
        path = _expand(start_cfg.get("clock_file") or CLOCK_FILE)
        want = start_cfg.get("logo_clock", True)
        if self.clock is not None and (not want or self.clock.path != path):
            self.clock.stop()
            self.clock = None
            for n in ("clock", "clock-ringing"):
                self._hold(n, "clock", False)
        if want and self.clock is None:
            self.clock = ClockWatch(path, self, self.log, start_cfg)
        elif self.clock is not None:
            self.clock.cfg = start_cfg
            self.clock.apply()
        for e in self.errors:
            self.log("logo: " + e)

    def stop(self):
        self._stop_triggers()
        if self.clock is not None:
            self.clock.stop()
            self.clock = None
        for src in self.timers.values():
            GLib.source_remove(src)
        self.timers.clear()

    def _stop_triggers(self):
        for t in self.triggers:
            t.stop()
        for name in list(self.holders):
            for h in [h for h in self.holders[name] if h.startswith("rule:")]:
                self.holders[name].pop(h)
            if not self.holders[name]:
                self.holders.pop(name)
        self.triggers = []

    # ---- holding states
    def _hold(self, name, holder, on):
        held = self.holders.setdefault(name, {})
        before = self.active()
        if on and holder not in held:
            held[holder] = time.monotonic()
        elif not on:
            held.pop(holder, None)
        if not held:
            self.holders.pop(name, None)
        if self.active() != before:
            self.changed()

    def command(self, name, on, seconds=0):
        """`--logo-state NAME on|off [SECONDS]`. Raises ValueError for an unknown state."""
        if name not in self.states:
            raise ValueError("unknown logo state %r (known: %s)" % (name, ", ".join(sorted(self.states))))
        src = self.timers.pop(name, None)
        if src:
            GLib.source_remove(src)
        if on and seconds:
            def off():
                self.timers.pop(name, None)
                self._hold(name, "command", False)
                return False
            self.timers[name] = GLib.timeout_add(int(seconds * 1000), off)
            if "command" in self.holders.get(name, {}):     # a new timeout restarts the clock only
                return
        self._hold(name, "command", on)

    def active(self):
        """The states that are on, bottom first: by priority, then by the time they came on."""
        on = [(self.states[n]["priority"], min(h.values()), n) for n, h in self.holders.items()
              if h and n in self.states]
        return [n for _p, _t, n in sorted(on)]

    def look(self, base, base_off, effects=True, privacy=False):
        """(9 specs, off style) to show over the base look. effects False (start.logo_effects off):
        the plain logo; with privacy (start.logo_privacy) the microphone / camera signals still."""
        names = self.active()
        if not effects:
            names = [n for n in names if n in PRIVACY] if privacy else []
        layers = [self.states[n]["layer"] for n in names]
        off = base_off
        for n in names:
            off = self.states[n]["off"] or off
        return startlogo.compose(base, layers), off

    def state(self):
        return {"active": self.active(),
                "holders": {n: sorted(h) for n, h in self.holders.items()},
                "states": {n: {"priority": s["priority"], "squares": s["layer"], "off": s["off"]}
                           for n, s in self.states.items()},
                "triggers": [t.state() for t in self.triggers], "errors": self.errors,
                "clock": self.clock.state() if self.clock is not None else None}

    def set_rule(self, layer, off, on):
        """The per-program rule's look (patterns.py): its squares, its off style, held or not."""
        st = self.states.get("rule")
        if st is None:
            return
        changed = on and (st["layer"] != layer or st["off"] != off)
        if on:
            st["layer"], st["off"] = list(layer), off
        held = "patterns" in self.holders.get("rule", {})
        self._hold("rule", "patterns", on)
        if changed and held:
            self.changed()

    def set_layer(self, name, layer, on):
        """A state whose look changes as time goes by (the Clock's ring): new squares, held or not."""
        st = self.states.get(name)
        if st is None:
            return
        if on and st["layer"] != layer:
            st["layer"] = list(layer)
            if "clock" in self.holders.get(name, {}):
                self.changed()
        self._hold(name, "clock", on)


# ------------------------------------------------------------------------------------------
class MicWatch:
    """Active while any application captures from a real microphone. Only lists are read."""

    def __init__(self, rule, cb, log):
        self.cb, self.log = cb, log
        self.ignore = set(rule.get("ignore") or [])
        self.on = False
        self.alive = True
        self.sub = None            # the token of the shared `pactl subscribe` (pasub.py)
        self.timer = 0
        self.checks = 0
        self.capturing = []
        self._subscribe()
        self.check_soon(0)

    def state(self):
        return {"trigger": "mic", "holder": self.holder, "on": self.on, "checks": self.checks,
                "capturing": self.capturing, "listening": self.sub is not None}

    def stop(self):
        self.alive = False
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = 0
        if self.sub is not None:
            pasub.unlisten(self.sub)
            self.sub = None

    @staticmethod
    def _launcher():
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        launcher.setenv("LC_ALL", "C", True)
        return launcher

    def _subscribe(self):
        """The taskbar's one shared `pactl subscribe` (pasub.py; the speaker icon hears the same one)."""
        def got(line):
            if not self.alive:
                return
            if line is None or "source" in line:    # source-output new / change / remove, sources; None = back
                self.check_soon(0 if line is None else 60)
        self.sub = pasub.listen(got)

    def check_soon(self, ms):
        if self.alive and not self.timer:
            def run():
                self.timer = 0
                self._list()
                return False
            self.timer = GLib.timeout_add(ms, run)

    def _list(self):
        # one shell, two lists: sources (which ones are monitors) and source outputs (captures)
        try:
            p = self._launcher().spawnv(["/bin/sh", "-c", "pactl -f json list sources; echo; "
                                         "echo '-----'; pactl -f json list source-outputs"])
        except GLib.Error:
            return

        def done(proc, res):
            try:
                _ok, out, _err = proc.communicate_utf8_finish(res)
            except GLib.Error:
                return
            if self.alive:
                self._judge(out or "")
        p.communicate_utf8_async(None, None, done)

    def _judge(self, text):
        self.checks += 1
        a, _sep, b = text.partition("-----")
        try:
            sources = json.loads(a.strip() or "[]")
            outputs = json.loads(b.strip() or "[]")
        except ValueError:
            return
        monitor = {}
        for s in sources if isinstance(sources, list) else []:
            props = s.get("properties") or {}
            monitor[s.get("index")] = bool(s.get("monitor_source") and s.get("monitor_source") != "n/a"
                                           or str(s.get("name", "")).endswith(".monitor")
                                           or props.get("device.class") == "monitor")
        caps = []
        for o in outputs if isinstance(outputs, list) else []:
            props = o.get("properties") or {}
            who = props.get("application.process.binary") or props.get("application.name") or "?"
            if o.get("corked") or monitor.get(o.get("source"), False):
                continue
            if who in self.ignore or props.get("application.name") in self.ignore:
                continue
            caps.append(who)
        self.capturing = sorted(set(caps))
        on = bool(caps)
        if on != self.on:
            self.on = on
            self.log("logo: microphone %s%s" % ("in use by " if on else "free", ", ".join(self.capturing)))
            self.cb(on)


# ------------------------------------------------------------------------------------------
class FileWatch:
    """Active while a file's JSON `key` is true (or, without a key, while the file is there and
    not empty). Watches the file's folder with inotify, wakes only for that folder's changes;
    while the folder is missing, its nearest existing parent for creations only."""
    IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE = 0x2, 0x4, 0x8
    IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x40, 0x80, 0x100, 0x200
    IN_DELETE_SELF, IN_MOVE_SELF, IN_IGNORED, IN_ONLYDIR = 0x400, 0x800, 0x8000, 0x01000000

    def __init__(self, rule, cb, log):
        self.cb, self.log = cb, log
        self.path = _expand(rule["path"])
        self.key = rule.get("key")
        self.on = False
        self.watching = None
        self.wakes = 0
        self._libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self._wd = -1
        self._dir = None
        self._source = 0
        if self.fd >= 0:
            self._source = GLib.io_add_watch(self.fd, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, self._event)
            self._arm()
        self._read()

    def state(self):
        return {"trigger": "file", "holder": self.holder, "path": self.path, "key": self.key, "on": self.on,
                "watching": self.watching, "wakes": self.wakes}

    def stop(self):
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def _arm(self):
        if self._wd >= 0:
            self._libc.inotify_rm_watch(self.fd, self._wd)
            self._wd = -1
        folder = os.path.dirname(self.path) or "."
        if os.path.isdir(folder):
            mask = (self.IN_CLOSE_WRITE | self.IN_MOVED_TO | self.IN_MOVED_FROM | self.IN_DELETE | self.IN_CREATE
                    | self.IN_DELETE_SELF | self.IN_MOVE_SELF | self.IN_ONLYDIR)
            self._wd = self._libc.inotify_add_watch(self.fd, os.fsencode(folder), mask)
            self._dir, self.watching = folder, "folder"
            return
        up = folder
        while up and not os.path.isdir(up):            # nearest existing parent, creations only
            up = os.path.dirname(up)
        self._wd = self._libc.inotify_add_watch(self.fd, os.fsencode(up or "/"),
                                                self.IN_CREATE | self.IN_MOVED_TO | self.IN_ONLYDIR)
        self._dir, self.watching = up, "parent"

    def _event(self, *_a):
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return True
        name = os.fsencode(os.path.basename(self.path))
        rearm = hit = False
        at = 0
        while at + 16 <= len(data):
            wd, mask, _c, length = struct.unpack_from("iIII", data, at)
            ev = data[at + 16:at + 16 + length].rstrip(b"\0")
            at += 16 + length
            if wd != self._wd:
                continue
            if mask & (self.IN_DELETE_SELF | self.IN_MOVE_SELF | self.IN_IGNORED):
                rearm = True
            elif self.watching == "parent":
                rearm = True                            # something was made there: look again
            elif ev == name:
                hit = True
        if rearm:
            self._arm()
            hit = True
        if hit:
            self.wakes += 1
            self._read()
        return True

    def _read(self):
        try:
            with open(self.path, "rb") as f:
                raw = f.read(65536)
        except OSError:
            raw = b""
        if self.key:
            try:
                d = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else {}
                on = bool(d.get(self.key)) if isinstance(d, dict) else False
            except ValueError:
                on = self.on                           # half written: keep what it was
        else:
            on = bool(raw.strip())
        if on != self.on:
            self.on = on
            self.log("logo: %s %s" % (self.path, "on" if on else "off"))
            self.cb(on)


# ------------------------------------------------------------------------------------------
def _fmt_left(sec):
    sec = max(0, int(sec + 0.999))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


class ClockWatch(FileWatch):
    """The Clock app's state file (see the top of this file): the ring of its active timer and
    the ringing sweep on the logo, hover lines, the tab a middle click opens."""

    def __init__(self, path, engine, log, cfg=None):
        self.engine = engine
        self.cfg = cfg or {}
        self.data = {}
        self.timer = 0              # the next square change of a running timer
        self.blink = 0              # "blink": the once-a-second dim of the centre
        self.anim = 0               # the sweep while time is up
        self.frame = 0
        self.dimmed = False
        self.lit = None
        self.holder = "clock"
        super().__init__({"path": path}, lambda _on: None, log)

    def state(self):
        return {"path": self.path, "watching": self.watching, "wakes": self.wakes, "lit": self.lit,
                "lines": self.lines(), "tab": self.tab(), "timer": bool(self.timer), "blink": bool(self.blink),
                "anim": bool(self.anim), "frame": self.frame}

    def _stop_timers(self):
        for name in ("timer", "blink", "anim"):
            src = getattr(self, name)
            if src:
                GLib.source_remove(src)
                setattr(self, name, 0)

    def stop(self):
        self._stop_timers()
        super().stop()

    def _read(self):
        try:
            with open(self.path, "rb") as f:
                raw = f.read(262144)
        except OSError:
            raw = b""
        try:
            d = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else {}
        except ValueError:
            return                                  # half written: keep what it was
        self.data = d if isinstance(d, dict) and d.get("version", 1) == 1 else {}
        self.apply()

    def _items(self):
        items = self.data.get("items")
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []

    def _left(self, item, now):
        if not item.get("paused") and isinstance(item.get("ends_at"), (int, float)):
            return max(0.0, item["ends_at"] - now)
        left = item.get("left")
        return float(left) if isinstance(left, (int, float)) else 0.0

    def colours(self):
        c = self.cfg.get("logo_clock_done")
        return tuple(c) if isinstance(c, (list, tuple)) and len(c) == 2 else DONE

    def centre_colours(self):
        """(bright, dim) #rrggbb pair for the running timer's centre square."""
        c = self.cfg.get("logo_clock_centre")
        if isinstance(c, str):
            t = c.strip().lower()
            if len(t) == 4 and t.startswith("#") and all(ch in "0123456789abcdef" for ch in t[1:]):
                t = "#" + "".join(ch * 2 for ch in t[1:])
            if len(t) == 7 and t.startswith("#") and all(ch in "0123456789abcdef" for ch in t[1:]):
                if t == CLOCK_CENTRE:
                    return CLOCK_CENTRE, CLOCK_CENTRE_DIM
                r, g, b = int(t[1:3], 16), int(t[3:5], 16), int(t[5:7], 16)
                dim = "#%02x%02x%02x" % (int(round(r * 0.62)), int(round(g * 0.62)), int(round(b * 0.62)))
                return t, dim
        return CLOCK_CENTRE, CLOCK_CENTRE_DIM

    def step_ms(self):
        n = self.cfg.get("logo_clock_step", 100)
        return n if isinstance(n, int) and not isinstance(n, bool) and 40 <= n <= 2000 else 100

    def ring_layer(self, lit, paused, dim_centre):
        """9 specs: the ring with `lit` of 8 squares still on (drained clockwise from the top
        centre: the first RING squares go out first); while running, the centre is bright or dim."""
        layer = ["base"] * 9
        colour = PAUSED if paused else "accent"
        for i, sq in enumerate(RING):
            layer[sq] = "off" if i < 8 - lit else colour
        if not paused:
            bright, dim = self.centre_colours()
            layer[4] = dim if dim_centre else bright
        return layer

    def sweep_layer(self, frame):
        """9 specs of a frame of the time-is-up sweep: lap = frame // 8, the colour of the lap
        before covers the logo, this lap's colour has gone round `frame % 8` squares."""
        a, b = self.colours()
        lap, pos = divmod(frame, 8)
        under, over = (a, b) if lap % 2 == 0 else (b, a)
        layer = [under] * 9
        for i in range(pos):
            layer[RING[i]] = over
        return layer

    def apply(self):
        """Set the two logo states from the data and the time now; arm what comes next."""
        self._stop_timers()
        show = bool(self.data.get("show_on_logo", True))
        ringing = show and bool(self.data.get("ringing"))
        act = self.data.get("active") if isinstance(self.data.get("active"), dict) else None
        lit, layer, wait = None, None, None
        tick = self.cfg.get("logo_clock_tick", "steady")
        if show and act is not None:
            total = act.get("total")
            now = time.time()
            left = self._left(act, now)
            if isinstance(total, (int, float)) and total > 0:
                lit = max(0, min(8, int(-(-left * 8 // total))))       # ceil(left / total * 8)
                running = not act.get("paused")
                if not running or tick != "blink":
                    self.dimmed = False
                dim = running and tick == "blink" and self.dimmed
                layer = self.ring_layer(lit, not running, dim)
                if running and lit > 0:
                    # the next square goes out when left drops to (lit - 1) / 8 of the total
                    wait = left - (lit - 1) * total / 8.0
                if running and tick == "blink":
                    # the centre dims for 250 ms at every whole second of the time left
                    frac = left - int(left)
                    nxt = 0.25 if self.dimmed else (frac if frac > 0.02 else 1.0)
                    self.blink = GLib.timeout_add(max(20, int(nxt * 1000)), self._blink)
        self.lit = lit
        self.engine.set_layer("clock", layer or ["base"] * 9, layer is not None)
        if ringing:
            self.engine.set_layer("clock-ringing", self.sweep_layer(self.frame), True)
            self.anim = GLib.timeout_add(self.step_ms(), self._step)
        else:
            self.frame = 0
            self.engine.set_layer("clock-ringing", self.sweep_layer(0), False)
        if wait is not None:
            self.timer = GLib.timeout_add(max(200, int(wait * 1000) + 50), self._tick)

    def _tick(self):
        self.timer = 0
        self.apply()
        return False

    def _blink(self):
        self.blink = 0
        self.dimmed = not self.dimmed
        self.apply()
        return False

    def _step(self):
        self.frame = (self.frame + 1) % 16
        self.engine.set_layer("clock-ringing", self.sweep_layer(self.frame), True)
        return True

    def lines(self, now=None):
        """Hover text: 'Tea · 4:12 left' per timer / focus phase, '… · time is up' per ringing one."""
        if not self.data or not self.data.get("show_on_logo", True):
            return []
        now = time.time() if now is None else now
        out = []
        for r in self.data.get("ringing") or []:
            if isinstance(r, dict):
                out.append("%s \u00b7 time is up" % (r.get("label") or "Timer"))
        for it in self._items()[:6]:
            text = "%s \u00b7 %s left" % (it.get("label") or ("Focus" if it.get("kind") == "focus" else "Timer"),
                                         _fmt_left(self._left(it, now)))
            if it.get("paused"):
                text += " (%s)" % ("waiting" if it.get("state") == "waiting" else "paused")
            out.append(text)
        return out

    def tab(self):
        """The Clock tab for a middle click: focus / timer, or None when nothing is shown."""
        if not self.lines():
            return None
        act = self.data.get("active") if isinstance(self.data.get("active"), dict) else {}
        return "focus" if act.get("kind") == "focus" else "timer"


# ------------------------------------------------------------------------------------------
class CameraWatch:
    """Active while any application has a camera open. Two sources, both event-driven:
      - V4L2 opened directly: inotify IN_OPEN / IN_CLOSE on every /dev/video* and /dev/media*
        node (hot-plug: the /dev folder for nodes coming and going), then the holders are the
        processes whose /proc/<pid>/fd links point at such a node (same-user processes only: a
        root-owned holder cannot be seen and is counted as "hidden");
      - PipeWire: `pw-dump --monitor` (one child, it prints only on changes): a node of
        media.class Video/Source in state "running", its users the running Stream/Input/Video
        nodes (their application.name). The child runs only while a camera device node is there
        (PipeWire's camera sources are made from those nodes): with no camera nothing is resident and
        the /dev folder's inotify watch (a video* / media* node added by udev) starts it.
    rule: {"trigger": "camera", "state": ..., "ignore": [program names], "dev": "/dev",
    "proc": "/proc"} (dev / proc: other folders for the tests)."""
    IN_OPEN, IN_CLOSE_WRITE, IN_CLOSE_NOWRITE = 0x20, 0x8, 0x10
    IN_CREATE, IN_DELETE, IN_ATTRIB = 0x100, 0x200, 0x4
    IN_IGNORED, IN_ONLYDIR = 0x8000, 0x01000000

    def __init__(self, rule, cb, log):
        self.cb, self.log = cb, log
        self.ignore = set(rule.get("ignore") or [])
        self.dev = _expand(rule.get("dev") or "/dev")
        self.proc = _expand(rule.get("proc") or "/proc")
        self.on = False
        self.alive = True
        self.v4l2 = []              # holders found on V4L2 nodes (program names)
        self.hidden = 0             # holders that could not be looked at (other users)
        self.pw = []                # holders of PipeWire camera nodes
        self.pw_sources = 0         # PipeWire camera sources known
        self.devices = []           # the V4L2 nodes there are
        self.checks = 0
        self.timer = 0
        self.retry = 0
        self._retry_wait = 5
        self.sub = None
        self._pw = {}               # PipeWire id -> object
        self._buf = ""
        self._gen = 0               # a reader of a stopped pw-dump must not touch the next one
        self._libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        self._wds = {}              # watch descriptor -> path ("" = the folder)
        self._source = 0
        if self.fd >= 0:
            self._source = GLib.io_add_watch(self.fd, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, self._event)
            self._arm()
        else:
            self.devices = self._nodes()
        self._follow_pipewire()
        self.check_soon(0)

    def state(self):
        who = self.holders()
        return {"trigger": "camera", "holder": self.holder, "on": self.on, "checks": self.checks,
                "using": who, "hidden": self.hidden, "devices": list(self.devices),
                "pipewire_sources": self.pw_sources, "listening": self.sub is not None,
                "status": ("camera in use by %s" % ", ".join(who)) if who else
                          ("no camera devices" if not self.devices and not self.pw_sources else "camera not in use")}

    def stop(self):
        self.alive = False
        for src in (self.timer, self._source):
            if src:
                GLib.source_remove(src)
        self.timer = self._source = 0
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        self._unsubscribe()

    def _follow_pipewire(self):
        """`pw-dump --monitor` runs while a camera device node is there, never without one."""
        if self.devices and self.sub is None and not self.retry:
            self._subscribe()
        elif not self.devices and (self.sub is not None or self.retry):
            self._unsubscribe()
            self.pw_sources = 0

    def _unsubscribe(self):
        self._gen += 1
        if self.retry:
            GLib.source_remove(self.retry)
            self.retry = 0
        if self.sub is not None:
            self.sub.force_exit()
            self.sub = None
        self._pw = {}
        self._buf = ""

    # ---- V4L2 nodes
    def _nodes(self):
        try:
            names = os.listdir(self.dev)
        except OSError:
            return []
        return sorted(os.path.join(self.dev, n) for n in names if n.startswith(("video", "media")))

    def _arm(self):
        for wd in list(self._wds):
            self._libc.inotify_rm_watch(self.fd, wd)
        self._wds = {}
        if os.path.isdir(self.dev):
            wd = self._libc.inotify_add_watch(self.fd, os.fsencode(self.dev),
                                              self.IN_CREATE | self.IN_DELETE | self.IN_ONLYDIR)
            if wd >= 0:
                self._wds[wd] = ""
        self.devices = self._nodes()
        for node in self.devices:
            wd = self._libc.inotify_add_watch(self.fd, os.fsencode(node),
                                              self.IN_OPEN | self.IN_CLOSE_WRITE | self.IN_CLOSE_NOWRITE)
            if wd >= 0:
                self._wds[wd] = node

    def _event(self, *_a):
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return True
        rearm = hit = False
        at = 0
        while at + 16 <= len(data):
            wd, mask, _c, length = struct.unpack_from("iIII", data, at)
            name = data[at + 16:at + 16 + length].rstrip(b"\0").decode("utf-8", "replace")
            at += 16 + length
            where = self._wds.get(wd)
            if where == "":                            # the folder: a camera plugged in / out
                if name.startswith(("video", "media")):
                    rearm = True
            elif where is not None:
                hit = True
        if rearm:
            self._arm()
            self._follow_pipewire()                    # first camera plugged in / last one gone
            hit = True
        if hit:
            self.check_soon(150)                       # a program opening a camera opens it several times
        return True

    def _scan(self):
        """(program names holding a V4L2 node, how many processes could not be looked at)."""
        nodes = set(self.devices)
        if not nodes:
            return [], 0
        found, hidden = set(), 0
        try:
            pids = [p for p in os.listdir(self.proc) if p.isdigit()]
        except OSError:
            return [], 0
        me = str(os.getpid())
        for pid in pids:
            if pid == me:
                continue
            fd_dir = os.path.join(self.proc, pid, "fd")
            try:
                fds = os.listdir(fd_dir)
            except PermissionError:
                hidden += 1
                continue
            except OSError:
                continue
            for fd in fds[:4000]:
                try:
                    if os.readlink(os.path.join(fd_dir, fd)) in nodes:
                        with open(os.path.join(self.proc, pid, "comm")) as f:
                            found.add(f.read().strip())
                        break
                except OSError:
                    continue
        return sorted(found), hidden

    # ---- PipeWire
    def _subscribe(self):
        import apps
        try:
            launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            self.sub = launcher.spawnv(apps.helper_argv(["pw-dump", "--monitor", "--no-colors"]))
        except GLib.Error:
            self.sub = None
            self._retry_later()
            return
        stream = self.sub.get_stdout_pipe()
        self._gen += 1
        gen = self._gen

        def got(s, res):
            try:
                chunk = s.read_bytes_finish(res).get_data()
            except GLib.Error:
                chunk = b""
            if not self.alive or gen != self._gen:
                return
            if not chunk:                              # PipeWire went away: try again later
                self.sub = None
                self._pw = {}
                self._retry_later()
                self.check_soon(0)
                return
            self._buf += chunk.decode("utf-8", "replace")
            if len(self._buf) > 8 * 1024 * 1024:       # something is wrong: start over
                self._buf = ""
            if self._feed():
                self.check_soon(60)
            s.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, got)
        stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, got)

    def _feed(self):
        """Take in the complete JSON arrays pw-dump has printed. True when a video node changed."""
        dec = json.JSONDecoder()
        changed = False
        while True:
            text = self._buf.lstrip()
            if not text:
                self._buf = ""
                return changed
            try:
                arr, end = dec.raw_decode(text)
            except ValueError:
                self._buf = text
                return changed
            self._buf = text[end:]
            for obj in arr if isinstance(arr, list) else []:
                if not isinstance(obj, dict) or "id" not in obj:
                    continue
                self._retry_wait = 5
                old = self._pw.get(obj["id"])
                if obj.get("info") is None:            # removed
                    if self._pw.pop(obj["id"], None) is not None and self._video(old):
                        changed = True
                    continue
                if obj.get("type", "").endswith("Node"):
                    self._pw[obj["id"]] = obj
                    if self._video(obj) or self._video(old):
                        changed = True

    @staticmethod
    def _props(obj):
        return ((obj or {}).get("info") or {}).get("props") or {}

    def _video(self, obj):
        return str(self._props(obj).get("media.class", "")).startswith(("Video/Source", "Stream/Input/Video"))

    def _pw_holders(self):
        sources = [o for o in self._pw.values() if self._props(o).get("media.class") == "Video/Source"]
        self.pw_sources = len(sources)
        if not any((o.get("info") or {}).get("state") == "running" for o in sources):
            return []
        users = set()
        for o in self._pw.values():
            p = self._props(o)
            if p.get("media.class") == "Stream/Input/Video" and (o.get("info") or {}).get("state") == "running":
                users.add(str(p.get("application.name") or p.get("application.process.binary") or p.get("node.name") or "?"))
        return sorted(users) or ["(unknown)"]

    def _retry_later(self):
        if self.alive and not self.retry and self.devices:
            wait = self._retry_wait
            self._retry_wait = min(120, wait * 3)

            def again():
                self.retry = 0
                if self.alive and self.devices:
                    self._subscribe()
                return False
            self.retry = GLib.timeout_add_seconds(wait, again)

    # ---- the answer
    def holders(self):
        return sorted(set(self.v4l2 + self.pw) - self.ignore)

    def check_soon(self, ms):
        if self.alive and not self.timer:
            def run():
                self.timer = 0
                self.checks += 1
                self.v4l2, self.hidden = self._scan()
                self.pw = self._pw_holders()
                on = bool(self.holders())
                if on != self.on:
                    self.on = on
                    self.log("logo: camera %s%s" % ("on: " if on else "off", ", ".join(self.holders())))
                    self.cb(on)
                return False
            self.timer = GLib.timeout_add(ms, run)
