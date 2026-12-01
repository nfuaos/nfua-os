"""The clips folder: what the overlay saved there, how much space it takes, and the optional
clean-up (clips older than N days go to the Trash; only files with the overlay's own names, never
anything else in the folder)."""
import os
import re
import shutil
import subprocess
import time

from . import settings

NAME = re.compile(r"^.+ \d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}( replay)?( \(\d+\))?\.(mkv|mp4)$")


def clips(root=None):
    """[(path, size, mtime)] of the clips the overlay saved under <root>/<Game>/."""
    root = root or settings.clips_root()
    out = []
    try:
        games = [g for g in os.listdir(root) if not g.startswith(".")]
    except OSError:
        return out
    for g in games:
        folder = os.path.join(root, g)
        if not os.path.isdir(folder) or os.path.islink(folder):
            continue
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for n in names:
            p = os.path.join(folder, n)
            if NAME.match(n) and os.path.isfile(p) and not os.path.islink(p):
                st = os.stat(p)
                out.append((p, st.st_size, st.st_mtime))
    return out


def usage(root=None):
    """{'bytes', 'count', 'games', 'free'} of the clips folder."""
    root = root or settings.clips_root()
    c = clips(root)
    try:
        free = shutil.disk_usage(root if os.path.isdir(root) else os.path.dirname(root)).free
    except OSError:
        free = None
    return {"bytes": sum(x[1] for x in c), "count": len(c), "games": len({os.path.dirname(x[0]) for x in c}),
            "free": free}


def old(days, root=None, now=None):
    if not days:
        return []
    limit = (now or time.time()) - days * 86400
    return [p for p, _s, m in clips(root) if m < limit]


def trash(paths):
    """Move files to the Trash (`gio trash`; `$NFUA_OVERLAY_TRASH` stands in for tests). Returns
    how many went."""
    cmd = os.environ.get("NFUA_OVERLAY_TRASH") or shutil.which("gio")
    if not cmd or not paths:
        return 0
    argv = [cmd] + (["trash"] if os.path.basename(cmd) == "gio" else []) + list(paths)
    try:
        r = subprocess.run(argv, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(1 for p in paths if not os.path.exists(p)) if r.returncode == 0 else 0
