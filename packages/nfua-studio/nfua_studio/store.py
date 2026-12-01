"""Saving the user's icon choices: the automation gate, a backup before every write, undo.

Every write goes through `save()`: refused in an automation session; the file as it was is kept in
`~/.local/state/nfua/studio/backups/` (the last KEEP copies), so `undo()` puts it back exactly
(also "there was no file")."""
import json
import os
import time

from nfua_common import config, paths

from . import SHORT, gate, userlayer

KEEP = 50
ABSENT = {"_studio_absent": True}


def backup_dir(environ=None):
    return paths.state_dir(SHORT, "backups", environ=environ)


def backups(environ=None):
    """Backup files, newest last."""
    d = backup_dir(environ)
    try:
        names = sorted(n for n in os.listdir(d) if n.startswith("icons-") and n.endswith(".json"))
    except OSError:
        return []
    return [os.path.join(d, n) for n in names]


def _backup(environ=None, what=""):
    p = userlayer.user_file(environ)
    d = backup_dir(environ)
    os.makedirs(d, exist_ok=True)
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        text = json.dumps(ABSENT)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    n = 0
    while True:
        name = "icons-%s-%03d.json" % (stamp, n)
        if not os.path.exists(os.path.join(d, name)):
            break
        n += 1
    config.atomic_write(os.path.join(d, name), text)
    if what:
        config.atomic_write(os.path.join(d, name[:-5] + ".what"), what + "\n")
    for old in backups(environ)[:-KEEP]:
        for q in (old, old[:-5] + ".what"):
            try:
                os.unlink(q)
            except OSError:
                pass
    return os.path.join(d, name)


def what_of(backup):
    try:
        with open(backup[:-5] + ".what", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def save(changes, what="", environ=None):
    """Write {slot: entry | None}; returns the new choices. Raises gate.Refused / ValueError."""
    gate.check(environ)
    if not changes:
        return userlayer.user_choices(environ)
    for sid, e in changes.items():           # check everything before the backup is made
        userlayer._check_entry(sid, e)
    _backup(environ, what)
    return userlayer.write_user_choices(changes, environ=environ)


def reset_all(environ=None):
    gate.check(environ)
    return save({s: None for s in userlayer.user_choices(environ)}, "Reset all icons", environ)


def undo(environ=None):
    """Put the file back as it was before the last save. Returns what was undone ("" = nothing)."""
    gate.check(environ)
    have = backups(environ)
    if not have:
        return ""
    last = have[-1]
    with open(last, encoding="utf-8") as f:
        text = f.read()
    p = userlayer.user_file(environ)
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if data == ABSENT:
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    else:
        config.atomic_write(p, text)
    what = what_of(last) or "the last change"
    for q in (last, last[:-5] + ".what"):
        try:
            os.unlink(q)
        except OSError:
            pass
    userlayer._cache.clear()
    return what
