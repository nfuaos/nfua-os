"""The sound devices, read and changed through `pactl` (here: PipeWire with its PulseAudio side;
the same on a plain PulseAudio). No Qt: soundpage.py draws it.

    read()                          {"server", "outputs": [...], "inputs": [...]}   (Missing when nothing answers)
    set_default("output", name)     pactl set-default-sink / set-default-source
    set_volume("input", name, 55)   pactl set-sink-volume / set-source-volume NAME 55%
    set_mute("output", name, True)  pactl set-sink-mute / set-source-mute NAME 1
    subscribe_cmd()                 the command whose output lines announce changes (pactl subscribe)
    meter_cmd(source)               the command that prints the microphone's samples (parec, s16le mono)

Nothing here runs by itself: every change comes from a control the user moved. Under the test
harness ($NFUA_SETTINGS_CALLS is set) only tools inside the sandbox ($W) are ever started, so a
test cannot reach the real sound server even when its stand-in is missing.
"""
import array
import json
import os

import store
from model import SetError

KINDS = {"output": ("sink", "sinks"), "input": ("source", "sources")}
RATE = 8000                     # samples a second read for the level meter (mono, 16 bit)
MAX = 100                       # sliders go from 0 to 100


def tool(name):
    """Full path of pactl / parec, or None. In a test: only a stand-in inside the sandbox."""
    exe = store.tool(name)
    if exe and os.environ.get("NFUA_SETTINGS_CALLS"):
        w = os.environ.get("W", "")
        if not (w and os.path.realpath(exe).startswith(os.path.realpath(w) + "/")):
            return None
    return exe


def _pactl(args, timeout=4):
    exe = tool("pactl")
    if not exe:
        raise store.Missing("pactl is not installed")
    rc, out, err = store.run_split([exe] + list(args), timeout=timeout)
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise store.Missing("the sound server does not answer (%s)" % (line[-1] if line else "exit code %s" % rc))
    return out


def _json(args):
    out = _pactl(["-f", "json"] + list(args))
    try:
        return json.loads(out)
    except ValueError:
        raise store.Missing("pactl %s gave no JSON" % " ".join(args))


def percent(volume):
    """Loudest channel of pactl's volume object, in per cent (65536 = 100)."""
    best = 0
    for ch in (volume or {}).values():
        try:
            best = max(best, int(ch.get("value", 0)))
        except (TypeError, ValueError, AttributeError):
            pass
    return int(round(best * 100.0 / 65536))


def _device(d, default):
    return {"name": d.get("name", ""), "title": d.get("description") or d.get("name", ""),
            "volume": percent(d.get("volume")), "mute": bool(d.get("mute")), "default": d.get("name") == default}


def read():
    info = _json(["info"])
    if not isinstance(info, dict):
        raise store.Missing("pactl info gave no answer")
    sinks, sources = _json(["list", "sinks"]), _json(["list", "sources"])
    mics = [s for s in sources if isinstance(s, dict) and not s.get("monitor_source")
            and (s.get("properties") or {}).get("device.class") != "monitor"]
    return {"server": info.get("server_name") or "",
            "outputs": [_device(s, info.get("default_sink_name")) for s in sinks if isinstance(s, dict)],
            "inputs": [_device(s, info.get("default_source_name")) for s in mics]}


def current(devices):
    """The default device of a list (else the first), or None."""
    for d in devices:
        if d["default"]:
            return d
    return devices[0] if devices else None


def _change(args, what, old, new):
    try:
        _pactl(args)
    except store.Missing as e:
        raise SetError(str(e))
    if what:
        store.log_change(what, old, new, "pactl " + args[0])


def set_default(kind, name, old=""):
    _change(["set-default-" + KINDS[kind][0], name], "sound: default %s device" % kind, old, name)


def set_volume(kind, name, value, old=None, log=True):
    v = max(0, min(MAX, int(value)))
    _change(["set-%s-volume" % KINDS[kind][0], name, "%d%%" % v],
            ("sound: %s volume of %s" % (kind, name)) if log else None, old, v)
    return v


def set_mute(kind, name, on):
    _change(["set-%s-mute" % KINDS[kind][0], name, "1" if on else "0"], "sound: %s mute of %s" % (kind, name), not on, bool(on))


def subscribe_cmd():
    exe = tool("pactl")
    return [exe, "subscribe"] if exe else None


def concerns_devices(line):
    """Does a `pactl subscribe` line tell of a device or default change (not of a stream or client)?"""
    return any(w in line for w in (" on sink #", " on source #", " on server", " on card #"))


def meter_cmd(source):
    exe = tool("parec")
    if not exe or not source:
        return None
    return [exe, "--device=%s" % source, "--raw", "--format=s16le", "--channels=1", "--rate=%d" % RATE,
            "--latency-msec=50", "--client-name=Settings", "--stream-name=Test your microphone"]


def peak(data):
    """Loudest sample of a block of s16le bytes, 0.0 .. 1.0."""
    n = len(data) - len(data) % 2
    if n <= 0:
        return 0.0
    a = array.array("h")
    a.frombytes(data[:n])
    return min(1.0, max(max(a), -min(a)) / 32767.0)
