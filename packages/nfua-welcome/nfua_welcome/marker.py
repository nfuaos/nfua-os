"""The "already welcomed" marker: `~/.config/nfua/welcome/done` (JSON: how, when, version).

`run.py --first-sign-in` checks it WITHOUT importing this module or the library (see
`fast_path` there), so a sign-in with the marker present costs one stat. The path rule here is
the same one; a test checks the two agree.

how: "shown" (written the moment the window first appears, so a crash or a power cut can never
bring it back at every sign-in), "finished", "skipped", "installed" (install.py on a desktop that
already had NFUA settings).
"""
import json
import os
import time

from . import CFG_APP, VERSION

NAME = "done"
HOWS = ("shown", "finished", "skipped", "installed")


def config_home(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")


def folder(environ=None):
    return os.path.join(config_home(environ), "nfua", CFG_APP)


def path(environ=None):
    return os.path.join(folder(environ), NAME)


def exists(environ=None):
    return os.path.exists(path(environ))


def read(environ=None):
    try:
        with open(path(environ), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {"how": "unknown"}
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"how": "unknown"}


def write(how, extra=None, environ=None):
    if how not in HOWS:
        raise ValueError("marker.write: how must be one of %s" % (HOWS,))
    from . import safety
    p = path(environ)
    safety.check_write(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    d = {"how": how, "time": int(time.time()), "version": VERSION}
    if extra:
        d.update(extra)
    tmp = "%s.tmp%d" % (p, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    return d


def reset(environ=None):
    """Remove the marker (Welcome shows again at the next sign-in). True when one was there."""
    from . import safety
    p = path(environ)
    safety.check_write(p)
    try:
        os.remove(p)
        return True
    except FileNotFoundError:
        return False


def existing_setup(environ=None):
    """The NFUA settings folders this user already has (anything in ~/.config/nfua but Welcome's
    own): install.py writes the marker when there is one, so installing Welcome on a desktop
    that is already set up never pops it up."""
    base = os.path.join(config_home(environ), "nfua")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [n for n in names if n != CFG_APP and os.path.isdir(os.path.join(base, n))]
