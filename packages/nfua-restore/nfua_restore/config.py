"""System settings of Restore points: /etc/nfua-restore/restore.json (root-owned, readable by everyone).
Standard library only (the root helper loads it). Only the helper writes the file (Configure)."""

import json
import os

from nfua_restore import names

DEFAULTS = {
    "enabled": False,               # protection is OFF until the user turns it on (the first point is a full copy)
    "keep_count": 10,               # at most this many points; the oldest unpinned automatic ones go first
    "max_percent": 10,              # the points may use at most this share of the system disk (0 = no limit)
    "floor_gb": 15,                 # never let free space fall under max(floor_gb, 2 % of the disk)
    "schedule": "none",             # none | daily | weekly: a Scheduled point by the timer
    "auto_before_changes": True,    # a point before package installs / updates / driver changes
    "rate_minutes": 30,             # at most one automatic point in this many minutes (0 = every time)
    "extra_excludes": [],           # more folders left out of every point (absolute paths)
}
SCHEDULES = ("none", "daily", "weekly")
LIMITS = {"keep_count": (1, 100), "max_percent": (0, 90), "floor_gb": (1, 10000), "rate_minutes": (0, 10080)}
PROTECTED = ("/", "/etc", "/usr", "/var", "/var/lib", "/var/lib/dpkg", "/boot", "/usr/bin", "/usr/lib",
             "/usr/sbin", "/bin", "/sbin", "/lib", "/lib64")


def check(settings):
    """Only known keys with sane values (names.Invalid otherwise); returns the cleaned changes."""
    out = {}
    for k, v in settings.items():
        if k not in DEFAULTS:
            raise names.Invalid("unknown setting %r" % (str(k)[:40],))
        if k in ("enabled", "auto_before_changes"):
            if not isinstance(v, bool):
                raise names.Invalid("%s must be true or false" % k)
        elif k in LIMITS:
            lo, hi = LIMITS[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise names.Invalid("%s must be a whole number from %d to %d" % (k, lo, hi))
        elif k == "schedule":
            if v not in SCHEDULES:
                raise names.Invalid("schedule must be one of %s" % ", ".join(SCHEDULES))
        elif k == "extra_excludes":
            if not isinstance(v, list) or len(v) > 100:
                raise names.Invalid("extra_excludes must be a list of folders")
            clean = []
            for p in v:
                if (not isinstance(p, str) or not p.startswith("/") or "\n" in p or len(p) > 400
                        or any(c in p for c in "*?[\\") or ".." in p.split("/")):
                    raise names.Invalid("not a plain absolute folder: %r" % (str(p)[:40],))
                p = "/" + p.strip("/")
                if p in PROTECTED:
                    raise names.Invalid("%s cannot be left out of a restore point" % p)
                clean.append(p)
            v = clean
        out[k] = v
    return out


def parse_value(key, text):
    """KEY=VALUE from a command line into the right type (names.Invalid on nonsense)."""
    if key not in DEFAULTS:
        raise names.Invalid("unknown setting %r (known: %s)" % (str(key)[:40], ", ".join(sorted(DEFAULTS))))
    d = DEFAULTS[key]
    if isinstance(d, bool):
        t = text.strip().lower()
        if t in ("1", "true", "yes", "on"):
            return True
        if t in ("0", "false", "no", "off"):
            return False
        raise names.Invalid("%s takes on / off" % key)
    if isinstance(d, int):
        try:
            return int(text)
        except ValueError:
            raise names.Invalid("%s takes a whole number" % key) from None
    if isinstance(d, list):
        return [p for p in text.split(":") if p]
    return text


def path(root=""):
    return root + names.CONF_FILE


def load(root=""):
    """The settings with defaults filled in; a broken or foreign file gives the defaults (and "error")."""
    out = dict(DEFAULTS)
    out["extra_excludes"] = []
    try:
        with open(path(root), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        out.update(check({k: v for k, v in data.items() if k in DEFAULTS}))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        out["error"] = str(e)
    return out


def save(root, changes):
    """Merge the checked changes into the file (atomic). Helper only."""
    now = load(root)
    now.pop("error", None)
    now.update(check(changes))
    p = path(root)
    os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(now, f, indent=1, sort_keys=True)
        f.write("\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, p)
    return now
