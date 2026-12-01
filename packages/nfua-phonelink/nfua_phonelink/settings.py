"""Phone Link's options (`settings.json` in the config folder) and its places on disk."""
import json
import os
import re

from nfua_common import paths

from . import APP, safety

DEFAULTS = {
    "notifications": True,         # phone notifications appear in Notification Center
    "dismiss_on_phone": True,      # dismissing one here dismisses it on the phone
    "files": True,                 # accept files the phone sends
    "open_links": True,            # open http(s) links the phone sends at once
    "clipboard_from_phone": True,  # text the phone copies lands in this PC's clipboard
    "clipboard_to_phone": True,    # text copied here goes to the phone (never a password manager's secret)
    "battery_low": True,           # a note when the phone's battery runs low
    "ring_seconds": 60,            # how long this PC rings when the phone looks for it
    "downloads": "",               # folder for received files ("" = the Downloads folder)
    "addresses": [],               # phones' addresses typed in by the user (told we are here, every time)
}
MAX_ADDRESSES = 16
TYPES = {k: type(v) for k, v in DEFAULTS.items()}


class Settings:
    def __init__(self, folder):
        self.path = os.path.join(folder, "settings.json")
        self.data = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in DEFAULTS and isinstance(v, TYPES[k]) and not (TYPES[k] is int and isinstance(v, bool)):
                    self.data[k] = v
        self.data["ring_seconds"] = max(5, min(600, self.data["ring_seconds"]))
        self.data["addresses"] = clean_addresses(self.data["addresses"])

    def get(self, key):
        return self.data[key]

    def set(self, key, value):
        safety.require()
        if key not in DEFAULTS or not isinstance(value, TYPES[key]) or (TYPES[key] is int and isinstance(value, bool)):
            raise ValueError(key)
        self.data[key] = value
        self.load_bounds()
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        tmp = self.path + ".tmp%d" % os.getpid()
        safety.check_write(tmp)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in self.data.items() if v != DEFAULTS[k]}, f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)

    def load_bounds(self):
        self.data["ring_seconds"] = max(5, min(600, self.data["ring_seconds"]))
        self.data["addresses"] = clean_addresses(self.data["addresses"])


def clean_addresses(values, allow_loopback=False):
    from .proto import identity
    out = []
    for v in values if isinstance(values, list) else []:
        if isinstance(v, str) and v.strip() and v.strip() not in out and \
                identity.address_allowed(v.strip(), allow_loopback or safety.in_harness()):
            out.append(v.strip())
    return out[:MAX_ADDRESSES]


def config_folder():
    return paths.config_dir(APP)


def icon_cache(create=True):
    folder = paths.cache_dir(APP, "icons")
    if create and not os.path.isdir(folder):
        safety.check_write(folder)
        os.makedirs(folder, mode=0o700, exist_ok=True)
    return folder


_XDG_LINE = re.compile(r'^\s*XDG_DOWNLOAD_DIR\s*=\s*"(.*)"\s*$')


def downloads_folder(settings=None):
    """The folder received files go to: the setting, else the desktop's Downloads folder."""
    home = os.path.expanduser("~")
    chosen = settings.get("downloads") if settings else ""
    if chosen and os.path.isabs(chosen):
        return chosen
    conf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "user-dirs.dirs")
    try:
        with open(conf, encoding="utf-8") as f:
            for line in f:
                m = _XDG_LINE.match(line)
                if m:
                    p = m.group(1).replace("$HOME", home)
                    if os.path.isabs(p) and os.path.normpath(p) != os.path.normpath(home):
                        return p
    except OSError:
        pass
    return os.path.join(home, "Downloads")
