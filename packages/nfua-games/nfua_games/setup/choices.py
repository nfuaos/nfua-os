"""The choice the user asked to remember for one file ("Always do this for this file"): install it
as a game or run it once. Kept per file by its full path, size and change time (another file
of the same name, or the same file changed, asks again) in ~/.config/nfua/games/choices.json.
The are-you-sure confirmation is never skipped; only the Install / Run once question is."""
import hashlib
import json
import os
import time

from nfua_common import config, paths

from .. import SHORT

CHOICES = ("install", "run-once")


def path():
    return os.path.join(paths.config_dir(SHORT), "choices.json")


def key(file):
    try:
        st = os.stat(file)
    except OSError:
        return None
    raw = "%s|%d|%d" % (os.path.realpath(file), st.st_size, int(st.st_mtime))
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _read():
    d = config.read(path()) or {}
    return d.get("files") if isinstance(d.get("files"), dict) else {}


def get(file):
    k = key(file)
    e = _read().get(k) if k else None
    return e.get("choice") if isinstance(e, dict) and e.get("choice") in CHOICES else None


def remember(file, choice):
    if choice not in CHOICES:
        raise ValueError(choice)
    k = key(file)
    if not k:
        return False
    files = _read()
    files[k] = {"choice": choice, "name": os.path.basename(file), "time": int(time.time())}
    config.atomic_write(path(), json.dumps({"format": 1, "files": files}, indent=1, ensure_ascii=False) + "\n")
    return True


def count():
    return len(_read())


def forget_all():
    try:
        os.remove(path())
    except FileNotFoundError:
        pass
    return True
