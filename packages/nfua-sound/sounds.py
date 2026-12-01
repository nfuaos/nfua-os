"""Desktop event sounds, schemes, and non-blocking event playback (no Qt).

Supports the built-in `NFUA Default` synthesized theme (`data/sounds/nfua-default/`),
`No Sounds`, `freedesktop` (plus any installed XDG sound themes), and `Custom` per-event
overrides stored in `~/.config/nfua/sound/settings.json`. Syncs `/Net/EnableEventSounds`
in Xfce xsettings when changed by the user outside agent sessions and test sandboxes.
"""
import configparser
import os
import shutil
import subprocess
import threading
import xml.etree.ElementTree as ET

import pa
import wire
from nfua_common import automation, cli, config, scale

HERE = os.path.dirname(os.path.realpath(__file__))
BUILTIN_SOUNDS_DIR = os.path.join(HERE, "data", "sounds")
DEFAULT_SCHEME = "nfua-default"
EXTS = (".wav", ".oga", ".ogg", ".flac")
DEFAULTS = {
    "theme": "follow",
    "show_disabled": True,
    "show_disconnected": True,
    "enable_event_sounds": True,
    "sound_scheme": DEFAULT_SCHEME,
}


def parse_scheme(value):
    """Validate a sound_scheme CLI/config value."""
    v = str(value or "").strip()
    if not v or any(c in v for c in "/\\\x00\n\r"):
        raise ValueError("invalid sound scheme %r" % (value,))
    low = v.lower()
    if low in ("nfua default", "nfua-default", "default"):
        return DEFAULT_SCHEME
    if low in ("no sounds", "none", "off"):
        return "none"
    if low == "custom":
        return "custom"
    if find_theme(v) is not None:
        return v
    known = ", ".join(sid for sid, _ in available_schemes())
    raise ValueError("unknown sound scheme %r (known: %s)" % (value, known))


KEYS = {
    "theme": cli.Word("follow", ("follow", "dark", "light"), "look: follow the shell's app mode, or pin dark / light"),
    "show_disabled": cli.Bool(True, "list disabled devices (Show Disabled Devices)"),
    "show_disconnected": cli.Bool(True, "list devices whose jacks are unplugged (Show Disconnected Devices)"),
    "enable_event_sounds": cli.Bool(True, "play desktop event sounds (Enable event sounds)"),
    "sound_scheme": cli.Custom(DEFAULT_SCHEME, parse_scheme, "event sound scheme",
                               takes="nfua-default | none | freedesktop | custom | <theme>"),
}

# freedesktop event names -> the classic display label of the same event
CLASSIC_NAMES = {
    "bell": "Default Beep",
    "dialog-error": "Error",
    "dialog-warning": "Exclamation",
    "dialog-information": "Asterisk",
    "device-added": "Device Connect",
    "device-removed": "Device Disconnect",
    "message-new-instant": "New Text Message Notification",
    "message": "Notification",
    "complete": "Complete",
    "trash-empty": "Empty Trash",
    "window-attention": "Window Attention",
    "power-plug": "Power Plugged In",
    "power-unplug": "Power Unplugged",
    "service-login": "Sign In",
    "service-logout": "Sign Out",
    "screen-capture": "Screen Capture",
    "camera-shutter": "Camera Shutter",
    "alarm-clock-elapsed": "Alarm",
    "phone-incoming-call": "Incoming Call",
    "suspend-error": "Suspend Error",
    "audio-volume-change": "Volume Change",
    "network-connectivity-established": "Network Connected",
    "network-connectivity-lost": "Network Disconnected",
    "audio-test-signal": "Test Signal",
}

# Core events always listed in the Sounds tab (even under No Sounds / Custom)
CORE_EVENTS = (
    "message",
    "dialog-error",
    "dialog-warning",
    "dialog-information",
    "device-added",
    "device-removed",
    "trash-empty",
    "bell",
    "complete",
    "message-new-instant",
    "window-attention",
    "power-plug",
    "power-unplug",
    "screen-capture",
    "audio-volume-change",
    "service-login",
    "service-logout",
    "audio-test-signal",
)

# Canonical aliases (CLI labels, underscore names, classic labels -> freedesktop event id)
EVENT_ALIASES = {
    "notification": "message",
    "notify": "message",
    "error": "dialog-error",
    "critical_stop": "dialog-error",
    "critical-stop": "dialog-error",
    "exclamation": "dialog-warning",
    "warning": "dialog-warning",
    "asterisk": "dialog-information",
    "information": "dialog-information",
    "device_connect": "device-added",
    "device-connect": "device-added",
    "device_disconnect": "device-removed",
    "device-disconnect": "device-removed",
    "empty_trash": "trash-empty",
    "empty-trash": "trash-empty",
    "empty_recycle_bin": "trash-empty",
    "empty-recycle-bin": "trash-empty",
    "default_beep": "bell",
    "default-beep": "bell",
    "volume_change": "audio-volume-change",
    "volume-change": "audio-volume-change",
    "screen_capture": "screen-capture",
    "power_plug": "power-plug",
    "power_unplug": "power-unplug",
    "sign_in": "service-login",
    "sign_out": "service-logout",
    "test_signal": "audio-test-signal",
    "test": "audio-test-signal",
}
for _eid, _label in CLASSIC_NAMES.items():
    EVENT_ALIASES[_eid.lower()] = _eid
    EVENT_ALIASES[_eid.lower().replace("-", "_")] = _eid
    EVENT_ALIASES[_label.lower()] = _eid
    EVENT_ALIASES[_label.lower().replace(" ", "_")] = _eid
    EVENT_ALIASES[_label.lower().replace(" ", "-")] = _eid

# Soft fallbacks inside a theme when an exact event stem is absent
EVENT_FALLBACKS = {
    "dialog-error": ("dialog-warning", "bell"),
    "dialog-warning": ("bell",),
    "dialog-information": ("message", "bell"),
    "message": ("message-new-instant", "dialog-information", "bell"),
    "message-new-instant": ("message", "bell"),
    "trash-empty": ("complete",),
    "device-added": ("bell",),
    "device-removed": ("bell",),
}


def canonical_event(name):
    """Map an event ID, underscore alias, or human label (case-insensitive) to its event ID."""
    raw = (name or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    return EVENT_ALIASES.get(low) or EVENT_ALIASES.get(low.replace(" ", "_")) or low.replace("_", "-")


def _home():
    return os.path.expanduser("~")


def data_dirs():
    """Sound data roots: XDG_DATA_HOME, XDG_DATA_DIRS, and our built-in NFUA Default theme root."""
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share")
    rest = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dirs = [os.path.join(d, "sounds") for d in [home] + [r for r in rest if r]]
    if os.path.isdir(BUILTIN_SOUNDS_DIR) and BUILTIN_SOUNDS_DIR not in dirs:
        dirs.append(BUILTIN_SOUNDS_DIR)
    return dirs


def xsettings():
    """{"theme": name or None, "enabled": True / False / None} from Xfce's xsettings file."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(_home(), ".config")
    path = os.path.join(base, "xfce4", "xfconf", "xfce-perchannel-xml", "xsettings.xml")
    out = {"theme": None, "enabled": None}
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return out
    for prop in root.iter("property"):
        if prop.get("name") == "Net":
            for p in prop:
                if p.get("name") == "SoundThemeName":
                    out["theme"] = p.get("value")
                elif p.get("name") == "EnableEventSounds":
                    out["enabled"] = (p.get("value") or "").lower() == "true"
    return out


def _parse_index(idx_path):
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(idx_path, encoding="utf-8")
    except (configparser.Error, OSError):
        return None
    if not cp.has_section("Sound Theme"):
        return None
    folder_name = os.path.basename(os.path.dirname(idx_path))
    title = cp.get("Sound Theme", "Name", fallback=folder_name)
    dirs = [x.strip() for x in cp.get("Sound Theme", "Directories", fallback="").split(",") if x.strip()]
    return folder_name, title, dirs


def find_theme(name):
    """(folder, display name, sub-folders) of the theme, by folder name or by its Name= line."""
    for root in data_dirs():
        if not os.path.isdir(root):
            continue
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            continue
        candidates = ([name] if name else []) + entries
        seen = set()
        for folder in candidates:
            if not folder or folder in seen or "/" in folder:
                continue
            seen.add(folder)
            idx = os.path.join(root, folder, "index.theme")
            if not os.path.isfile(idx):
                continue
            parsed = _parse_index(idx)
            if not parsed:
                continue
            _, title, dirs = parsed
            if name and folder != name and title.lower() != name.lower():
                continue
            return os.path.join(root, folder), title, dirs
    return None


def list_themes():
    """All discovered sound themes as [(folder_id, display_name)] (deduplicated by folder_id)."""
    found = {}
    for root in data_dirs():
        if not os.path.isdir(root):
            continue
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            continue
        for folder in entries:
            if folder in found:
                continue
            idx = os.path.join(root, folder, "index.theme")
            if not os.path.isfile(idx):
                continue
            parsed = _parse_index(idx)
            if parsed:
                found[folder] = parsed[1]
    return sorted(found.items(), key=lambda kv: (0 if kv[0] == DEFAULT_SCHEME else 1, kv[1].lower()))


def available_schemes():
    """[(scheme_id, display_name)] for the Sound Scheme selector."""
    schemes = [(DEFAULT_SCHEME, "NFUA Default"), ("none", "No Sounds")]
    seen = {DEFAULT_SCHEME, "none", "custom"}
    themes = dict(list_themes())
    if "freedesktop" in themes:
        schemes.append(("freedesktop", "freedesktop"))
        seen.add("freedesktop")
    for tid, title in sorted(themes.items(), key=lambda kv: kv[1].lower()):
        if tid not in seen:
            schemes.append((tid, title))
            seen.add(tid)
    schemes.append(("custom", "Custom"))
    return schemes


def _theme_files(theme_id):
    """{event_stem: file_path} for THEME_ID (''/None/'none' -> {})."""
    if not theme_id or theme_id == "none":
        return {}
    found = find_theme(theme_id)
    if not found:
        return {}
    folder, _title, dirs = found
    files = {}
    for sub in dirs or ["."]:
        p = os.path.join(folder, sub)
        try:
            names = sorted(os.listdir(p))
        except OSError:
            continue
        for n in names:
            stem, ext = os.path.splitext(n)
            if ext.lower() in EXTS and stem not in files:
                files[stem] = os.path.join(p, n)
    return files


def read_settings(cfg_data=None):
    """Merged NFUA sound settings dict from settings.json (or CFG_DATA)."""
    raw = dict(cfg_data) if cfg_data is not None else config.read(config.path(wire.CFG, "settings.json"))
    out = {
        "enable_event_sounds": bool(raw.get("enable_event_sounds", True)),
        "sound_scheme": str(raw.get("sound_scheme") or DEFAULT_SCHEME),
        "sound_base": str(raw.get("sound_base") or DEFAULT_SCHEME),
        "sound_overrides": dict(raw.get("sound_overrides") or {}) if isinstance(raw.get("sound_overrides"), dict) else {},
    }
    return out


def read_scheme(cfg_data=None):
    """Full Sounds-tab model dict for the active scheme and overrides."""
    st = read_settings(cfg_data)
    scheme = st["sound_scheme"]
    base = st["sound_base"] if scheme == "custom" else scheme
    overrides = st["sound_overrides"]
    base_files = _theme_files(base)
    files = {}
    for stem, path in base_files.items():
        if not stem.startswith("audio-channel-"):
            files[stem] = path
    if scheme == "custom":
        for ev, ov in overrides.items():
            cid = canonical_event(ev)
            if not cid:
                continue
            if ov == "":
                files.pop(cid, None)
            elif isinstance(ov, str) and os.path.isfile(ov):
                files[cid] = ov
    all_ids = list(CORE_EVENTS) + [k for k in sorted(files) if k not in CORE_EVENTS]
    events = []
    for eid in all_ids:
        label = CLASSIC_NAMES.get(eid) or eid.replace("-", " ").capitalize()
        events.append((label, eid, files.get(eid)))
    events.sort(key=lambda e: e[0].lower())
    fallback_test = _theme_files(DEFAULT_SCHEME).get("audio-test-signal") or _theme_files("freedesktop").get("audio-test-signal")
    test_sig = base_files.get("audio-test-signal") or files.get("audio-test-signal") or files.get("bell") or fallback_test
    return {
        "scheme": scheme,
        "base": base,
        "enabled": st["enable_event_sounds"],
        "overrides": overrides,
        "events": events,
        "test": test_sig,
        "channels": {k[len("audio-channel-"):]: v for k, v in base_files.items() if k.startswith("audio-channel-")},
    }


def read():
    """Compatibility summary (existing callers/tests): active scheme info + xsettings fallback."""
    xs = xsettings()
    rs = read_scheme()
    found = find_theme(rs["base"] if rs["base"] != "none" else DEFAULT_SCHEME) or find_theme("freedesktop")
    return {
        "theme": found[1] if found else rs["scheme"],
        "folder": found[0] if found else "",
        "enabled": rs["enabled"] if rs["enabled"] is not None else xs["enabled"],
        "events": [e for e in rs["events"] if e[2]],
        "test": rs["test"],
        "channels": rs["channels"],
    }


def resolve_event_path(event_name, cfg_data=None):
    """Return the WAV/OGA path for EVENT_NAME, or None if muted, No Sounds, (None), or missing."""
    cid = canonical_event(event_name)
    if not cid:
        return None
    st = read_settings(cfg_data)
    if not st["enable_event_sounds"]:
        return None
    scheme = st["sound_scheme"]
    if scheme == "none":
        return None
    overrides = st["sound_overrides"]
    if scheme == "custom" and cid in overrides:
        ov = overrides[cid]
        if not ov:
            return None
        return ov if os.path.isfile(ov) else None
    base = st["sound_base"] if scheme == "custom" else scheme
    files = _theme_files(base)
    if cid in files and os.path.isfile(files[cid]):
        return files[cid]
    for fb in EVENT_FALLBACKS.get(cid, ()):
        if fb in files and os.path.isfile(files[fb]):
            return files[fb]
    return None


def _player_cmd(path, sink=None):
    cmd = pa.play_cmd(path, sink=sink)
    if cmd:
        return cmd
    if pa.sandbox():
        return None
    pw = shutil.which("pw-play")
    if pw:
        return [pw, path]
    return None


def play_event(name, sink=None, cfg_data=None, blocking=False):
    """Non-blocking playback of named desktop event (returns True if playback started, else False).

    Honors `enable_event_sounds = False`, `sound_scheme = "none"`, per-event `(None)` overrides,
    test sandboxes, and headless/no-sink environments (never raises, never blocks UI).
    """
    try:
        path = resolve_event_path(name, cfg_data=cfg_data)
        if not path or not os.path.isfile(path):
            return False
        cmd = _player_cmd(path, sink=sink)
        if not cmd:
            return False
        if blocking:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=5)
            return r.returncode == 0
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        threading.Thread(target=p.wait, name="nfua-sound-reap", daemon=True).start()
        return True
    except Exception:
        return False


def sync_xfconf(enabled=None, theme_name=None):
    """Mirror enable_event_sounds (and theme name) to Xfce xsettings when running in a real user
    session (never in an agent session, never in a test sandbox, zero sudo)."""
    if automation.in_environ() or pa.sandbox():
        return False
    exe = shutil.which("xfconf-query")
    if not exe:
        return False
    env = scale.child_env()
    ok = True
    try:
        if enabled is not None:
            val = "true" if enabled else "false"
            r = subprocess.run([exe, "-c", "xsettings", "-p", "/Net/EnableEventSounds", "-s", val],
                               env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=3)
            if r.returncode != 0:
                r = subprocess.run([exe, "-c", "xsettings", "-p", "/Net/EnableEventSounds",
                                    "-n", "-t", "bool", "-s", val],
                                   env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=3)
            ok = ok and (r.returncode == 0)
        if theme_name and theme_name not in ("none", "custom"):
            r = subprocess.run([exe, "-c", "xsettings", "-p", "/Net/SoundThemeName", "-s", theme_name],
                               env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=3)
            if r.returncode != 0:
                r = subprocess.run([exe, "-c", "xsettings", "-p", "/Net/SoundThemeName",
                                    "-n", "-t", "string", "-s", theme_name],
                                   env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=3)
            ok = ok and (r.returncode == 0)
    except (OSError, subprocess.SubprocessError):
        return False
    return ok
