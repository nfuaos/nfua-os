"""Leftover app entries in the switch file (notifyrc; 2026-11-17).

KDE's Plasma wrote `[Applications][<app>] Seen=true` for every app that ever sent a notification;
the file came over from plasmanotifyrc on 2026-11-14 with those lines, and Settings > Notifications
lists every [Applications] section.  Rules:

    Seen-only section (no other key), app gone      -> the section is dropped
    section with a real choice (ShowPopups, ShowInHistory, ShowBadges, ...), app gone
                                                    -> kept, marked `Installed=false` (Settings greys it)
    app present again                               -> the `Installed=false` line goes away
    [Services], [DoNotDisturb], [Notifications] ... -> never touched

"App present": a .desktop file for it in the XDG data dirs (`applications/<key>.desktop`, also the
key's last dotted part and case-insensitive: org.kde.konsole -> konsole.desktop), or an executable
of that name on PATH, or the key is a path that exists.

When: at the daemon's start and when an app is seen for the first time in a run; never on a timer.
Before the first change ever, the file is copied once to `notifyrc.bak-before-prune`.
The file is shared (nfua-tray, Settings write it too): rewritten only when something changes, in one
step (temp file + rename), everything else kept byte for byte.
"""

import os
import shutil

CHOICE_IGNORED = {"seen", "installed"}       # keys that are no user choice
BACKUP_SUFFIX = ".bak-before-prune"


def data_dirs():
    home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    rest = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    out = []
    for d in [home] + rest.split(":"):
        if d and d not in out:
            out.append(d)
    return out


def _desktop_names(dirs):
    names = set()
    for d in dirs:
        a = os.path.join(d, "applications")
        try:
            for root, _subs, files in os.walk(a):
                for f in files:
                    if f.endswith(".desktop"):
                        names.add(f[:-8].lower())
                        if root != a:              # applications/kde4/foo.desktop is "kde4-foo"
                            names.add((os.path.relpath(root, a).replace(os.sep, "-") + "-" + f[:-8]).lower())
        except OSError:
            pass
    return names


def make_exists(dirs=None, path=None):
    """A function key -> bool, with the .desktop names read once."""
    names = _desktop_names(dirs if dirs is not None else data_dirs())

    def exists(key):
        k = key.strip()
        if not k:
            return False
        if os.sep in k:
            return os.path.exists(k)
        cands = {k.lower(), k.rsplit(".", 1)[-1].lower()}
        if cands & names:
            return True
        return any(shutil.which(c, path=path) for c in {k, k.rsplit(".", 1)[-1], k.lower(), k.rsplit(".", 1)[-1].lower()})
    return exists


def _sections(lines):
    """[(header_index, end_index, app_or_None)] for every section; app only for [Applications][x]."""
    out = []
    starts = [i for i, ln in enumerate(lines) if ln.strip().startswith("[")]
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        h = lines[i].strip()
        app = None
        if h.startswith("[Applications][") and h.endswith("]"):
            app = h[len("[Applications]["):-1]
        out.append((i, end, app))
    return out


def prune_text(text, exists):
    """(new_text, report) where report = {"dropped": [...], "marked": [...], "unmarked": [...],
    "kept_gone": [...]}.  new_text is text itself when nothing changes."""
    lines = text.splitlines(keepends=True)
    rep = {"dropped": [], "marked": [], "unmarked": [], "kept_gone": []}
    drop = set()                 # line indexes to remove
    insert = {}                  # index after which to insert "Installed=false"
    for i, end, app in _sections(lines):
        if app is None:
            continue
        body = list(range(i + 1, end))
        keys = {}
        for j in body:
            s = lines[j].strip()
            if "=" in s and not s.startswith(("#", ";")):
                keys.setdefault(s.split("=", 1)[0].strip().lower(), []).append(j)
        choice = [k for k in keys if k not in CHOICE_IGNORED]
        present = exists(app)
        marked = any(lines[j].split("=", 1)[1].strip().lower() == "false" for j in keys.get("installed", []))
        if present:
            if keys.get("installed"):
                drop.update(keys["installed"])
                rep["unmarked"].append(app)
            continue
        if not choice:
            drop.update(range(i, end))
            rep["dropped"].append(app)
            continue
        rep["kept_gone"].append(app)
        if not marked:
            drop.update(keys.get("installed", []))
            last = max((j for j in body if lines[j].strip()), default=i)
            insert[last] = "Installed=false\n"
            rep["marked"].append(app)
    if not drop and not insert:
        return text, rep
    out = []
    for j, ln in enumerate(lines):
        if j not in drop:
            out.append(ln)
            if j in insert and not ln.endswith("\n"):
                out[-1] = ln + "\n"
        if j in insert:
            out.append(insert[j])
    new = "".join(out)
    while "\n\n\n" in new:                 # a dropped section leaves no double blank line
        new = new.replace("\n\n\n", "\n\n")
    return new.lstrip("\n"), rep


def prune_file(path, exists, log=None):
    """Prune the file in place; returns the report (or None when the file is missing/unreadable)."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
    except OSError:
        return None
    new, rep = prune_text(text, exists)
    if new == text:
        return rep
    try:
        bak = path + BACKUP_SUFFIX
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
        tmp = path + ".prune.tmp"
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError as e:
        if log:
            log(f"notifyrc prune failed: {e!r}")
        return None
    if log:
        log("notifyrc pruned: " + ", ".join(f"{k} {v}" for k, v in rep.items() if v))
    return rep
