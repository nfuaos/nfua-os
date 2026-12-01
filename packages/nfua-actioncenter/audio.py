"""Per-app volume mixer and output devices (PipeWire through `pactl -f json`).  No Qt; runs
in the daemon's worker threads, only while the mixer is open.

    snapshot()             {"apps": [{"id", "name", "icon", "volume" 0..1.5, "muted"}],
                            "sinks": [{"name", "label", "default"}]}
    set_app_volume(id, v)  set_app_mute(id, on)  set_default_sink(name)

Test stub (NFUA_AC_STUB=<dir>): state in <dir>/mixer.json, calls appended to actions.log.
"""

import json
import os
import subprocess
import time

STUB = os.environ.get("NFUA_AC_STUB") or ""


def _pactl(*args, timeout=2.5):
    try:
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def _stub_file():
    return os.path.join(STUB, "mixer.json")


def _stub_load():
    try:
        with open(_stub_file()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"apps": [], "sinks": []}


import threading
_STUB_LOCK = threading.Lock()         # test stub only: two workers must not interleave


def _stub_save(st):
    import threading
    tmp = _stub_file() + f".{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, _stub_file())          # atomic: the tests read it while we write


def _stub_log(line):
    with open(os.path.join(STUB, "actions.log"), "a") as f:
        f.write(time.strftime("%T ") + line + "\n")


def _vol(v):
    try:
        vals = [float(c["value_percent"].rstrip("%")) / 100 for c in v.values()]
        return sum(vals) / len(vals) if vals else 0.0
    except (AttributeError, KeyError, ValueError, TypeError):
        return 0.0


def _short(label):
    for cut in (" Analog Stereo", " Digital Stereo", " High Definition Audio Controller", " HD Audio Controller"):
        label = label.replace(cut, "")
    return label.strip()


def snapshot():
    if STUB:
        return _stub_load()
    out = {"apps": [], "sinks": []}
    rc, txt = _pactl("-f", "json", "list", "sink-inputs")
    try:
        for s in json.loads(txt) if rc == 0 else []:
            pr = s.get("properties") or {}
            name = pr.get("application.name") or pr.get("media.name") or pr.get("node.name") or "App"
            out["apps"].append({"id": int(s["index"]), "name": str(name),
                                "icon": str(pr.get("application.icon_name") or pr.get("application.process.binary") or ""),
                                "volume": _vol(s.get("volume") or {}), "muted": bool(s.get("mute"))})
    except (ValueError, KeyError, TypeError):
        pass
    rc, default = _pactl("get-default-sink")
    default = default.strip()
    rc, txt = _pactl("-f", "json", "list", "sinks")
    try:
        for s in json.loads(txt) if rc == 0 else []:
            out["sinks"].append({"name": s["name"], "label": _short(str(s.get("description") or s["name"])),
                                 "default": s["name"] == default})
    except (ValueError, KeyError, TypeError):
        pass
    return out


def set_app_volume(idx, v):
    v = max(0.0, min(1.5, float(v)))
    if STUB:
        _STUB_LOCK.acquire()
        st = _stub_load()
        for a in st["apps"]:
            if a["id"] == idx:
                a["volume"] = round(v, 2)
        _stub_save(st)
        _STUB_LOCK.release()
        return
    _pactl("set-sink-input-volume", str(int(idx)), f"{int(round(v * 100))}%")


def set_app_mute(idx, on):
    if STUB:
        _STUB_LOCK.acquire()
        st = _stub_load()
        for a in st["apps"]:
            if a["id"] == idx:
                a["muted"] = bool(on)
        _stub_save(st)
        _STUB_LOCK.release()
        _stub_log(f"app-mute {idx} {on}")
        return
    _pactl("set-sink-input-mute", str(int(idx)), "1" if on else "0")


def set_default_sink(name):
    """Make `name` the default output and move the playing streams to it."""
    if STUB:
        _STUB_LOCK.acquire()
        st = _stub_load()
        for s in st["sinks"]:
            s["default"] = s["name"] == name
        _stub_save(st)
        _STUB_LOCK.release()
        _stub_log(f"default-sink {name}")
        return
    _pactl("set-default-sink", name)
    rc, txt = _pactl("-f", "json", "list", "sink-inputs")
    try:
        for s in json.loads(txt) if rc == 0 else []:
            _pactl("move-sink-input", str(int(s["index"])), name)
    except (ValueError, KeyError, TypeError):
        pass
