"""The apt history (/var/log/apt/history.log and its rotated copies), read-only.

Used for two things: which packages the user installed on purpose (named in an install
command, not pulled in automatically), and the "View installed updates" list."""

import datetime
import glob
import gzip
import os
import re

from tools import sys_path

ITEM = re.compile(r"([^\s,()]+) \(([^()]*)\)")
INSTALLER_LIMIT = 60        # an install command naming more packages than this is the OS installer


class Entry:
    __slots__ = ("start", "command", "user", "install", "upgrade", "remove", "purge", "reinstall")

    def __init__(self):
        self.start = None
        self.command = ""
        self.user = ""
        self.install, self.upgrade, self.remove, self.purge, self.reinstall = [], [], [], [], []


def _items(text):
    """'a:amd64 (1.0, automatic), b (1, 2)' -> [(name, [fields])]"""
    out = []
    for name, inner in ITEM.findall(text):
        out.append((name, [x.strip() for x in inner.split(",")]))
    return out


def _stamp(text):
    try:
        return datetime.datetime.strptime(text.strip(), "%Y-%m-%d  %H:%M:%S").timestamp()
    except ValueError:
        return None


def files():
    d = sys_path("/var/log/apt")
    found = glob.glob(os.path.join(d, "history.log*"))

    def order(p):                       # history.log.3.gz (oldest) ... history.log (newest)
        m = re.search(r"\.log\.(\d+)", p)
        return -int(m.group(1)) if m else 1
    return sorted(found, key=order)


def parse(paths=None):
    entries = []
    for p in (files() if paths is None else paths):
        try:
            op = gzip.open if p.endswith(".gz") else open
            with op(p, "rt", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        cur = None
        for line in text.splitlines():
            if line.startswith("Start-Date:"):
                cur = Entry()
                cur.start = _stamp(line[11:])
                entries.append(cur)
            elif cur is None:
                continue
            elif line.startswith("Commandline:"):
                cur.command = line[12:].strip()
            elif line.startswith("Requested-By:"):
                cur.user = line[13:].strip()
            else:
                for word, attr in (("Install:", "install"), ("Upgrade:", "upgrade"), ("Remove:", "remove"),
                                   ("Purge:", "purge"), ("Reinstall:", "reinstall")):
                    if line.startswith(word):
                        getattr(cur, attr).extend(_items(line[len(word):]))
    return entries


def bare(name):
    return name.split(":", 1)[0]


def on_purpose(entries):
    """Names of packages that an install command (apt, apt-get, aptitude, a package front end)
    put in by name: listed under Install: without the word 'automatic'. The operating system's
    own installer (one command with hundreds of names) does not count. None when there is no
    history at all (the caller then falls back to launchers only)."""
    if not entries:
        return None
    names = set()
    for e in entries:
        chosen = [n for n, f in e.install if "automatic" not in f]
        if not chosen or len(chosen) > INSTALLER_LIMIT:
            continue
        if "unattended-upgrade" in e.command or "--only-upgrade" in e.command:
            continue
        if not e.user and "packagekit" not in e.command:
            continue                    # the operating system's installer: nobody asked by name
        names.update(bare(n) for n in chosen)
    return names


def updates(entries):
    """Rows for 'View installed updates': one per upgraded package, newest first.
    -> [{"name", "old", "new", "when", "command"}]"""
    rows = []
    for e in entries:
        for name, f in e.upgrade:
            if len(f) >= 2:
                rows.append({"name": name, "old": f[0], "new": f[1], "when": e.start,
                             "command": e.command})
    rows.sort(key=lambda r: (-(r["when"] or 0), r["name"]))
    return rows
