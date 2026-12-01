"""Xfce panel tray: keep the watcher's alert icon out of the collapsed ("hidden") part.

The Xfce systray here has hide-new-items on, so any new tray icon lands behind the ">" arrow,
which would hide the Critical badge.  ensure_shown() lists the icon as known and not hidden in
every systray plugin of the panel (via xfconf-query, applied live), once; the caller remembers
that it ran so a later choice by the user to hide it again is respected.
"""

import os
import re
import shutil
import subprocess

OLD_IDS = ("watcher.py",)            # the ID before the app had a proper name


def is_xfce():
    return "XFCE" in (os.environ.get("XDG_CURRENT_DESKTOP") or "").upper()


def _q(*args):
    try:
        return subprocess.run(["xfconf-query", "-c", "xfce4-panel", *args], capture_output=True, text=True,
                              timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _get_list(prop):
    r = _q("-p", prop)
    if r is None or r.returncode != 0:
        return []
    lines = r.stdout.splitlines()
    if lines and lines[0].startswith("Value is an array"):
        return [x for x in lines[1:] if x.strip()]
    return [x for x in lines if x.strip()]


def _set_list(prop, values):
    if not values:
        r = _q("-p", prop, "-r")
        return r is not None and r.returncode == 0
    args = ["-p", prop, "-n", "--force-array"]
    for v in values:
        args += ["-t", "string", "-s", v]
    r = _q(*args)
    return r is not None and r.returncode == 0


def systray_plugins():
    r = _q("-l", "-v")
    if r is None or r.returncode != 0:
        return []
    out = []
    for line in r.stdout.splitlines():
        m = re.match(r"^(/plugins/plugin-\d+)\s+systray\s*$", line)
        if m:
            out.append(m.group(1))
    return out


def ensure_shown(item_id):
    """True when something was changed (or nothing needed changing on Xfce)."""
    if not is_xfce() or not shutil.which("xfconf-query"):
        return False
    done = False
    for plug in systray_plugins():
        hidden = _get_list(f"{plug}/hidden-items")
        known = _get_list(f"{plug}/known-items")
        new_hidden = [x for x in hidden if x != item_id and x not in OLD_IDS]
        new_known = [x for x in known if x not in OLD_IDS]
        if item_id not in new_known:
            new_known.append(item_id)          # known = not "new", so hide-new-items doesn't apply
        if new_hidden != hidden:
            _set_list(f"{plug}/hidden-items", new_hidden)
        if new_known != known:
            _set_list(f"{plug}/known-items", new_known)
        done = True
    return done
