"""The default sink's volume through WirePlumber's `wpctl`, or PulseAudio's `pactl` where
there is no wpctl / it gives nothing (a PulseAudio system). Standard library only.

    backend()                 "wpctl" | "pactl" | None (no sound server / no output device);
                              $NFUA_OSD_AUDIO=wpctl|pactl forces one

    read()                    -> (level 0..150, muted) or None when wpctl gives nothing
    key(action, step)         -> (level, muted) after a volume key: "up" | "down" | "mute"
    set_level(level)          -> (level, muted)   (the panel's bar; unmutes, the classic way)
    set_mute(on)              -> (level, muted)
    next_level(level, step, up)  classic rule: to the next multiple of the step

Volume keys can repeat 30 times a second and every press is its own process, so a change is
read-modify-write under one lock (`$XDG_RUNTIME_DIR/nfua-osd-volume.lock`): no step is lost
and none is done twice. `wpctl` is taken from PATH (tests put a stand-in first) or from
$NFUA_OSD_WPCTL. Its levels are the same numbers pactl and the mixers show (cubic scale)."""

import fcntl
import os
import re
import subprocess

SINK = "@DEFAULT_AUDIO_SINK@"
PSINK = "@DEFAULT_SINK@"
MAX = 100


def _wpctl():
    return os.environ.get("NFUA_OSD_WPCTL") or "wpctl"


def _pactl():
    return os.environ.get("NFUA_OSD_PACTL") or "pactl"


def _run(*args, timeout=3, exe=None):
    try:
        r = subprocess.run([exe or _wpctl()] + list(args), capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, LC_ALL="C"))      # "0.40", never "0,40"
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def parse(text):
    """'Volume: 0.40 [MUTED]' -> (40, True)."""
    m = re.search(r"Volume:\s*([0-9]+(?:[.,][0-9]+)?)", text or "")
    if not m:
        return None
    return int(round(float(m.group(1).replace(",", ".")) * 100)), "MUTED" in text


def parse_pactl(volume, mute):
    """'Volume: front-left: 26214 /  40% / ...' + 'Mute: yes' -> (40, True). Channels averaged."""
    levels = [int(x) for x in re.findall(r"/\s*([0-9]+)%", (volume or "").split("balance")[0])]
    if not levels:
        return None
    return int(round(sum(levels) / float(len(levels)))), "yes" in (mute or "").lower()


def _read_wpctl():
    return parse(_run("get-volume", SINK))


def _read_pactl():
    v = _run("get-sink-volume", PSINK, exe=_pactl())
    return parse_pactl(v, _run("get-sink-mute", PSINK, exe=_pactl())) if v else None


_chosen = []


def _probe():
    forced = os.environ.get("NFUA_OSD_AUDIO")
    order = [forced] if forced in ("wpctl", "pactl") else ["wpctl", "pactl"]
    for b in order:
        r = (_read_wpctl if b == "wpctl" else _read_pactl)()
        if r is not None:
            _chosen.append(b)
            return b, r
    return None, None                       # not remembered: a device may appear (headphones in)


def backend():
    """The tool that answers, remembered for this process."""
    if _chosen:
        return _chosen[0]
    return _probe()[0]


def read():
    if _chosen:
        return _read_wpctl() if _chosen[0] == "wpctl" else _read_pactl()
    return _probe()[1]


def next_level(level, step, up):
    step = max(1, int(step))
    if up:
        if level >= MAX:
            return level                     # over 100 (set elsewhere): keys never lower it
        return min(MAX, (level // step + 1) * step)
    if level <= 0:
        return 0
    return ((level - 1) // step) * step


def _lock():
    d = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    fd = os.open(os.path.join(d, "nfua-osd-volume.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _write_level(level):
    if backend() == "pactl":
        _run("set-sink-volume", PSINK, "%d%%" % max(0, level), exe=_pactl())
    else:
        _run("set-volume", SINK, "%.2f" % (max(0, level) / 100.0))


def _write_mute(on):
    if backend() == "pactl":
        _run("set-sink-mute", PSINK, "1" if on else "0", exe=_pactl())
    else:
        _run("set-mute", SINK, "1" if on else "0")


def apply_actions(now, actions, step=2):
    """Apply a sequence of volume actions ('up'|'down'|'mute') to NOW=(level, muted).
    Returns (new_level, new_muted, (orig_level, orig_muted)) or None."""
    if now is None or not actions:
        return None
    level, muted = now
    orig = (level, muted)
    for action in actions:
        if action == "mute":
            muted = not muted
        elif action in ("up", "down"):
            level = next_level(level, step, action == "up")
            if action == "up" and muted:      # classic: volume up unmutes
                muted = False
    return level, muted, orig


def key_batch(actions, step=2):
    """Apply a coalesced burst of ACTIONS under the volume lock with at most one write."""
    fd = _lock()
    try:
        res = apply_actions(read(), actions, step)
        if res is None:
            return None
        level, muted, orig = res
        if level != orig[0]:
            _write_level(level)
        if muted != orig[1]:
            _write_mute(muted)
        return level, muted
    finally:
        os.close(fd)


def key(action, step=2):
    return key_batch([action], step)


def set_level(level):
    level = max(0, min(MAX, int(level)))
    fd = _lock()
    try:
        _write_level(level)
        now = read()
        if now and now[1] and level > 0:
            _write_mute(False)
        return level, False if now is None else (now[1] and level == 0)
    finally:
        os.close(fd)


def set_mute(on):
    fd = _lock()
    try:
        _write_mute(bool(on))
        return read()
    finally:
        os.close(fd)
