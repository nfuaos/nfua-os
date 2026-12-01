"""The sound server, read and changed through `pactl` (PipeWire 1.6 with its PulseAudio side
here; the same on a plain PulseAudio). No Qt: the windows draw what this returns.

    snap = read()                       Snapshot: devices (sinks + sources, monitors left out),
                                        cards with profiles and ports, the defaults, our loopbacks
    set_default(dev)                    pactl set-default-sink / set-default-source
    set_volume(dev, [60, 55])           pactl set-sink-volume NAME 60% 55%  (one value per channel)
    set_mute(dev, True)                 pactl set-sink-mute NAME 1
    set_port(dev, "analog-output-headphones")    pactl set-sink-port / set-source-port
    set_profile(card, "off")            pactl set-card-profile
    listen_on(dev, sink) / listen_off(dev)       module-loopback that THIS app loaded (tagged)
    play(path, sink=None, channel=None) paplay of a sound file (Test buttons)

Nothing here runs by itself: every change comes from a click of the user. Each change is
written to changes.log with the command that undoes it. Under a test harness (W is set) only
tools inside the sandbox folder are ever started, so a test cannot reach the real sound server
even when its stand-in is missing.
"""
import array
import json
import os
import shlex
import shutil
import subprocess
import time

APP = "nfua-sound"
FILES = "nfua/sound"                # settings folder, as nfua_common.config.path takes it (wire.CFG)
TAG = "nfua-sound.listen"           # in the argument of every loopback module this app loads
RATE = 8000                         # meter: samples a second (mono, 16 bit)
DIRS = {"playback": ("sink", "sinks"), "recording": ("source", "sources")}


def _old_tags():
    """Loopback tags of any legacy name in the transition table (empty once moved)."""
    import wire
    return tuple(n + ".listen" for n in wire.old_names())


class Missing(Exception):
    """pactl is missing or the server does not answer."""


class Refused(Exception):
    """A change the server (or this app's rules) refused."""


# ---------------------------------------------------------------- tools

def sandbox():
    """The test sandbox folder when running under a test harness, else None."""
    env = os.environ
    box = env.get("NFUA_SOUND_SANDBOX")
    if box or any(env.get(n) for n in ("NFUA_COMMON_RESTART_TEST", "NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY")):
        return env.get("W") or box or "/nonexistent-sandbox"
    return None


def tool(name):
    """Full path of pactl / parec / paplay, or None. Under a harness: only a stand-in inside the
    sandbox folder (the real tool is never started from a test)."""
    exe = shutil.which(name)
    box = sandbox()
    if exe and box:
        if not os.path.realpath(exe).startswith(os.path.realpath(box) + "/"):
            return None
    return exe


def _run(cmd, timeout):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -1, "", "timed out after %s s" % timeout
    except OSError as e:
        return -1, "", str(e)


def pactl(args, timeout=4):
    exe = tool("pactl")
    if not exe:
        raise Missing("pactl is not installed")
    rc, out, err = _run([exe] + list(args), timeout)
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise Missing("the sound server does not answer (%s)" % (line[-1] if line else "exit code %s" % rc))
    return out


def _json(args):
    out = pactl(["-f", "json"] + list(args))
    try:
        return json.loads(out)
    except ValueError:
        raise Missing("pactl %s gave no JSON" % " ".join(args))


# ---------------------------------------------------------------- reading

def percent(value):
    try:
        return int(round(int(value) * 100.0 / 65536))
    except (TypeError, ValueError):
        return 0


def channel_volumes(volume):
    """pactl's volume object -> [(channel, per cent)] in the server's order."""
    out = []
    for ch, v in (volume or {}).items():
        out.append((ch, percent((v or {}).get("value", 0)) if isinstance(v, dict) else 0))
    return out


QUALITY = {(16, 44100): "CD Quality", (16, 48000): "DVD Quality"}


def format_text(spec):
    """'s32le 2ch 48000Hz' -> '2 channel, 32 bit, 48000 Hz (Studio Quality)' (the classic wording)."""
    parts = (spec or "").split()
    bits, ch, rate = None, None, None
    for p in parts:
        if p.endswith("ch") and p[:-2].isdigit():
            ch = int(p[:-2])
        elif p.endswith("Hz") and p[:-2].isdigit():
            rate = int(p[:-2])
        elif p[:1] in "suf" and any(c.isdigit() for c in p):
            digits = "".join(c for c in p if c.isdigit())
            bits = int(digits) if digits else None
            if p.startswith("float"):
                bits = 32
    if not (bits and rate):
        return spec or "unknown"
    q = QUALITY.get((bits, rate), "Studio Quality" if bits >= 24 or rate > 48000 else "")
    head = ("%d channel, " % ch) if ch else ""
    return "%s%d bit, %d Hz%s" % (head, bits, rate, (" (%s)" % q) if q else "")


ICON_BY_PORT = {"speaker": "speakers", "headphones": "headphones", "headset": "headset",
                "hdmi": "hdmi", "displayport": "hdmi", "spdif": "digital", "line": "line",
                "mic": "mic", "earpiece": "headset", "handset": "headset"}


class Device:
    """One playback (sink) or recording (source) endpoint, or a disabled card's place-holder."""

    def __init__(self, direction, d=None, card=None):
        self.direction = direction                 # "playback" | "recording"
        self.raw = d or {}
        self.card = card                           # Card or None
        props = self.raw.get("properties") or {}
        self.props = props
        self.name = self.raw.get("name", "")
        self.index = self.raw.get("index")
        self.description = self.raw.get("description") or self.name
        self.mute = bool(self.raw.get("mute"))
        self.channels = channel_volumes(self.raw.get("volume"))
        self.balance = self.raw.get("balance", 0.0)
        self.spec = self.raw.get("sample_specification", "")
        self.state = self.raw.get("state", "")
        self.flags = self.raw.get("flags") or []
        self.ports = [p for p in (self.raw.get("ports") or []) if isinstance(p, dict)]
        self.active_port = self.raw.get("active_port") or ""
        self.monitor = self.raw.get("monitor_source", "") if direction == "playback" else ""
        self.disabled = False
        self.default = False

    @property
    def key(self):
        return ("card:" + self.card.name + ":" + self.direction) if self.disabled else self.name

    @property
    def volume(self):
        return max([v for _c, v in self.channels] or [0])

    def port(self, name=None):
        name = name or self.active_port
        for p in self.ports:
            if p.get("name") == name:
                return p
        return None

    @property
    def unplugged(self):
        """Every jack of the device says 'not available' (classic text: Not plugged in)."""
        if self.disabled or not self.ports:
            return False
        return all(p.get("availability") == "not available" for p in self.ports)

    @property
    def status(self):
        if self.disabled:
            return "Disabled"
        if self.unplugged:
            return "Not plugged in"
        return "Default Device" if self.default else "Ready"

    @property
    def title(self):
        """The classic first line: what is plugged in (Speakers, Headphones, the monitor's name)."""
        if self.disabled:
            return "Speakers" if self.direction == "playback" else "Microphone"
        p = self.port()
        cp = self.card.ports.get(self.active_port) if (self.card and p) else None
        if cp:
            prod = (cp.get("properties") or {}).get("device.product.name")
            if prod and (cp.get("type") or "").lower() in ("hdmi", "displayport"):
                return prod
        if p and p.get("description"):
            return p["description"]
        return self.props.get("node.nick") or self.description

    @property
    def controller(self):
        """The classic second line: the sound card."""
        if self.card:
            return self.card.description
        return self.props.get("device.description") or self.description

    @property
    def icon(self):
        if self.disabled:
            return "speakers" if self.direction == "playback" else "mic"
        p = self.port()
        t = (p.get("type") if p else "") or ""
        k = ICON_BY_PORT.get(t.lower())
        if k == "line" and self.direction == "recording":
            return "linein"
        if k:
            return k
        ff = (self.props.get("device.form_factor") or "").lower()
        if ff in ("headphone", "headset", "speaker", "microphone", "webcam"):
            return {"headphone": "headphones", "speaker": "speakers", "microphone": "mic", "webcam": "mic"}.get(ff, ff)
        return "speakers" if self.direction == "playback" else "mic"

    def to_json(self):
        return {"name": self.name, "key": self.key, "direction": self.direction, "title": self.title,
                "controller": self.controller, "status": self.status, "default": self.default,
                "disabled": self.disabled, "unplugged": self.unplugged, "volume": self.volume,
                "mute": self.mute, "port": self.active_port, "card": self.card.name if self.card else None,
                "profile": self.card.active if self.card else None}


class Card:
    def __init__(self, c):
        self.raw = c
        self.name = c.get("name", "")
        self.index = c.get("index")
        props = c.get("properties") or {}
        self.props = props
        self.description = props.get("device.description") or self.name
        self.active = c.get("active_profile") or ""
        self.profiles = []                          # [(name, dict)] best first, "off" last
        for n, p in (c.get("profiles") or {}).items():
            if isinstance(p, dict):
                self.profiles.append((n, p))
        self.profiles.sort(key=lambda np: (np[0] == "off", -int(np[1].get("priority", 0) or 0), np[0]))
        self.ports = {n: p for n, p in (c.get("ports") or {}).items() if isinstance(p, dict)}

    def profile(self, name):
        for n, p in self.profiles:
            if n == name:
                return p
        return None

    def has(self, direction, name=None):
        """Does the profile (the active one by default) give devices of this direction?"""
        p = self.profile(name or self.active) or {}
        return int(p.get(DIRS[direction][1], 0) or 0) > 0

    def can(self, direction):
        return any(int(p.get(DIRS[direction][1], 0) or 0) > 0 for _n, p in self.profiles)

    @property
    def sysfs(self):
        s = self.props.get("sysfs.path")
        return ("/sys" + s) if s and s.startswith("/devices/") else None


class Snapshot:
    def __init__(self, server="", default_sink="", default_source="", cards=(), sinks=(), sources=(),
                 modules=(), spec=""):
        self.server = server
        self.default = {"playback": default_sink, "recording": default_source}
        self.spec = spec
        self.cards = {c.name: c for c in cards}
        self.modules = list(modules)
        self.devices = {"playback": [], "recording": []}
        by_index = {c.index: c for c in cards}
        for direction, items in (("playback", sinks), ("recording", sources)):
            for d in items:
                if not isinstance(d, dict):
                    continue
                props = d.get("properties") or {}
                if direction == "recording" and (props.get("device.class") == "monitor" or d.get("monitor_source")):
                    continue                             # pactl 17: a monitor names its sink here
                card = by_index.get(_int(props.get("device.id")))
                if card is None:
                    card = self.cards.get(props.get("device.name", "")) or None
                dev = Device(direction, d, card)
                dev.default = dev.name == self.default[direction]
                self.devices[direction].append(dev)
            for c in cards:                              # cards switched off for this direction
                if c.can(direction) and not c.has(direction):
                    ph = Device(direction, {"name": "", "description": c.description}, c)
                    ph.disabled = True
                    self.devices[direction].append(ph)

    def find(self, text):
        """A device by its name, key, title or a part of its controller name (case-insensitive)."""
        t = (text or "").strip().lower()
        if not t:
            return None
        alld = self.devices["playback"] + self.devices["recording"]
        for test in (lambda d: d.name.lower() == t or d.key.lower() == t,
                     lambda d: d.title.lower() == t,
                     lambda d: t in d.name.lower() or t in d.title.lower() or t in d.controller.lower()):
            for d in alld:
                if test(d):
                    return d
        return None

    def device(self, key):
        for ds in self.devices.values():
            for d in ds:
                if d.key == key:
                    return d
        return None

    def loopback(self, source):
        """The loopback module THIS app loaded for the source, or None."""
        for m in self.modules:
            if is_ours(m) and arg_value(m.get("argument", ""), "source") == source:
                return m
        return None

    def counts(self):
        out = {}
        for direction, ds in self.devices.items():
            out[direction] = len([d for d in ds if not d.disabled])
            out[direction + "_disabled"] = len([d for d in ds if d.disabled])
        out["cards"] = len(self.cards)
        return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def arg_value(argument, key):
    try:
        parts = shlex.split(argument or "")
    except ValueError:
        parts = (argument or "").split()
    for p in parts:
        if p.startswith(key + "="):
            return p[len(key) + 1:]
    return None


def is_ours(module):
    """A module this app loaded: module-loopback whose argument carries our tag."""
    arg = module.get("argument") or ""
    return module.get("name") == "module-loopback" and any(t + "=" in arg for t in (TAG,) + _old_tags())


def modules_short(text):
    """`pactl list short modules` -> [{"index", "name", "argument"}] (pactl 17's JSON form of the
    module list has no index)."""
    out = []
    for line in (text or "").splitlines():
        f = line.split("\t")
        if len(f) >= 2 and f[0].strip().isdigit():
            out.append({"index": int(f[0]), "name": f[1].strip(), "argument": f[2].strip() if len(f) > 2 else ""})
    return out


def read():
    info = _json(["info"])
    if not isinstance(info, dict):
        raise Missing("pactl info gave no answer")
    cards = [Card(c) for c in _json(["list", "cards"]) if isinstance(c, dict)]
    sinks, sources = _json(["list", "sinks"]), _json(["list", "sources"])
    try:
        modules = modules_short(pactl(["list", "short", "modules"]))
    except Missing:
        modules = []
    return Snapshot(info.get("server_name") or "", info.get("default_sink_name") or "",
                    info.get("default_source_name") or "", cards, sinks, sources, modules,
                    info.get("default_sample_specification") or "")


# ---------------------------------------------------------------- the changes log

def log_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, FILES, "changes.log")


def _cmdline(args):
    return "pactl " + " ".join(shlex.quote(a) for a in args)


def log_change(what, do, undo):
    """One line per change the user made: time, what, the command, the command that undoes it."""
    try:
        p = log_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s\t%s\tdo: %s\tundo: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), what, do, undo))
    except OSError:
        pass


def _change(args, what, undo_args, log=True):
    try:
        out = pactl(args)
    except Missing as e:
        raise Refused(str(e))
    if log:
        log_change(what, _cmdline(args), _cmdline(undo_args) if undo_args else "(none)")
    return out


# ---------------------------------------------------------------- the changes

def _kind(dev):
    return DIRS[dev.direction][0]


def set_default(dev, old=""):
    if dev.disabled or not dev.name:
        raise Refused("a disabled device cannot be the default")
    k = _kind(dev)
    _change(["set-default-" + k, dev.name], "default %s device" % dev.direction,
            ["set-default-" + k, old] if old else None)


def set_volume(dev, values, log=True):
    """values: one per cent number per channel (or one for all)."""
    vals = [max(0, min(150, int(round(v)))) for v in values]
    old = [v for _c, v in dev.channels] or [dev.volume]
    k = _kind(dev)
    _change(["set-%s-volume" % k, dev.name] + ["%d%%" % v for v in vals],
            "volume of %s" % dev.name, ["set-%s-volume" % k, dev.name] + ["%d%%" % v for v in old], log=log)
    return vals


def scaled_volumes(dev, master):
    """Per-channel values for a new master volume, keeping the balance (as the classic dialog does)."""
    chans = [v for _c, v in dev.channels] or [0]
    top = max(chans)
    if top <= 0:
        return [master] * len(chans)
    return [int(round(v * master / float(top))) for v in chans]


def set_mute(dev, on):
    k = _kind(dev)
    _change(["set-%s-mute" % k, dev.name, "1" if on else "0"], "mute of %s" % dev.name,
            ["set-%s-mute" % k, dev.name, "1" if dev.mute else "0"])


def set_port(dev, port):
    if dev.port(port) is None:
        raise Refused("%s has no connector %s" % (dev.name, port))
    k = _kind(dev)
    _change(["set-%s-port" % k, dev.name, port], "connector of %s" % dev.name,
            ["set-%s-port" % k, dev.name, dev.active_port] if dev.active_port else None)


def set_profile(card, profile):
    if card.profile(profile) is None:
        raise Refused("%s has no profile %s" % (card.name, profile))
    _change(["set-card-profile", card.name, profile], "profile of %s" % card.name,
            ["set-card-profile", card.name, card.active] if card.active else None)


def _parts(profile):
    return set((profile or "").split("+")) - {""}


def disable_profile(card, direction):
    """The profile that switches this direction off and keeps the other one when it can
    (the classic dialog disables one endpoint, not the whole card)."""
    other = "recording" if direction == "playback" else "playback"
    if card.has(other):
        keep = [x for x in _parts(card.active) if x.startswith("input:" if other == "recording" else "output:")]
        best = None
        for n, p in card.profiles:
            if n == "off" or p.get("available") is False:
                continue
            if card.has(other, n) and not card.has(direction, n):
                if keep and _parts(n) == set(keep):
                    return n
                best = best or n
        if best:
            return best
    return "off"


def enable_profile(card, direction, remembered=None):
    """The profile that brings this direction back: the one remembered from before Disable when
    it still fits, else the best available one that has it (and keeps the other direction)."""
    other = "recording" if direction == "playback" else "playback"
    if remembered and card.profile(remembered) and card.has(direction, remembered) \
            and card.profile(remembered).get("available") is not False:
        return remembered
    want_other = card.has(other)
    first = None
    for n, p in card.profiles:
        if n == "off" or n == "pro-audio" or p.get("available") is False or not card.has(direction, n):
            continue
        if not want_other or card.has(other, n):
            return n
        first = first or n
    return first


# ---------------------------------------------------------------- Listen (loopback)

def listen_on(dev, sink=None):
    """Load a loopback from the source to the sink (None = the default playback device), tagged
    as ours. Returns the module index."""
    if dev.direction != "recording" or dev.disabled:
        raise Refused("only a recording device can be listened to")
    args = ["load-module", "module-loopback", "source=%s" % dev.name]
    if sink:
        args.append("sink=%s" % sink)
    args += ["source_dont_move=true", "latency_msec=60",
             "sink_input_properties=%s=%s" % (TAG, dev.name.replace(" ", "_"))]     # one word: pactl
    # joins its arguments with spaces, so a value with a space would split the module argument
    out = _change(args, "listen to %s" % dev.name, None, log=False)
    idx = out.strip().splitlines()[-1].strip() if out.strip() else ""
    if not idx.isdigit():
        raise Refused("the sound server gave no module number (%r)" % out.strip())
    log_change("listen to %s" % dev.name, _cmdline(args), "pactl unload-module %s" % idx)
    return int(idx)


def listen_off(snap, dev):
    """Unload the loopback this app loaded for the source; never any other module."""
    m = snap.loopback(dev.name)
    if m is None:
        return False
    if not is_ours(m):                      # double check: never unload what we did not load
        raise Refused("module %s was not loaded by this dialog" % m.get("index"))
    idx = str(m.get("index"))
    _change(["unload-module", idx], "stop listening to %s" % dev.name,
            ["load-module", "module-loopback"] + shlex.split(m.get("argument") or ""))
    return True


# ---------------------------------------------------------------- sounds, meters

def play_cmd(path, sink=None, channel=None):
    exe = tool("paplay")
    if not exe:
        return None
    cmd = [exe, "--client-name=Sound", "--property=media.role=event"]
    if sink:
        cmd.append("--device=%s" % sink)
    if channel:
        cmd.append("--channel-map=%s" % channel)
    return cmd + [path]


def meter_cmd(dev):
    """parec of the device (playback: its monitor) at a low rate, passive so it never wakes a
    suspended device; None when there is nothing to meter."""
    exe = tool("parec")
    if not exe or dev.disabled or dev.unplugged:
        return None
    src = dev.monitor if dev.direction == "playback" else dev.name
    if not src:
        return None
    return [exe, "--device=%s" % src, "--raw", "--format=s16le", "--channels=1", "--rate=%d" % RATE,
            "--latency-msec=60", "--client-name=Sound", "--stream-name=Peak meter",
            "--property=node.passive=true", "--property=media.role=Production"]


def peak(data):
    n = len(data) - len(data) % 2
    if n <= 0:
        return 0.0
    a = array.array("h")
    a.frombytes(data[:n])
    return min(1.0, max(max(a), -min(a)) / 32767.0)


def subscribe_cmd():
    exe = tool("pactl")
    return [exe, "subscribe"] if exe else None


def concerns(line):
    """Does a `pactl subscribe` line tell of a device, card, module or default change?"""
    return any(w in line for w in (" on sink #", " on source #", " on server", " on card #", " on module #"))
