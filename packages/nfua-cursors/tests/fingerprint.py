#!/usr/bin/env python3
"""A fingerprint of the REAL cursor settings of this user, read only, to prove a test run left
them alone:  fingerprint.py save FILE  /  fingerprint.py check FILE  (prints PASS / FAIL).

What it covers:
  * ~/.icons and ~/.local/share/icons: each cursor theme's folder, its cursors/ folder and
    index.theme by lstat (kind, size, mtime, link target); only `default` and our own
    NFUA-Cursors folders are walked. The other themes are never listed inside or read;
  * the files that pick a cursor theme: Xfce's xsettings channel, GTK 2 / 3 / 4 settings,
    X resources, the default theme pointers (~/.icons/default/index.theme by lstat above,
    the system's /usr/share/icons/default/index.theme by content), and this app's install state.
The real home comes from the password database, not from $HOME (tests run in a throwaway one).
The Unlicense: see LICENSE.
"""
import hashlib
import json
import os
import pwd
import sys

REAL = pwd.getpwuid(os.getuid()).pw_dir
TREES = [".icons", ".local/share/icons"]
FILES = [".config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml", ".config/gtk-3.0/settings.ini",
         ".config/gtk-4.0/settings.ini", ".gtkrc-2.0", ".Xresources", ".Xdefaults",
         ".config/nfua/cursors/install-state.json"]
SYSTEM = ["/usr/share/icons/default/index.theme"]


def cursor_themes(root):
    """Top entries of an icon folder that are (or could become) cursor themes; other apps' icons
    in the same folder (hicolor ...) may change while this suite runs and are left out."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n for n in names if n == "default" or n.startswith("NFUA-Cursors")
            or os.path.lexists(os.path.join(root, n, "cursors")) or os.path.lexists(os.path.join(root, n, "index.theme"))]


def stamp(p):
    st = os.lstat(p)
    kind = "l" if os.path.islink(p) else "d" if os.path.isdir(p) else "f"
    return [kind, st.st_size if kind == "f" else 0, int(st.st_mtime), os.readlink(p) if kind == "l" else ""]


def tree(root):
    """Every theme's top entry, its cursors/ folder and index.theme by lstat; only `default`
    and our own NFUA-Cursors folders are walked (the other themes are never listed or read)."""
    if not os.path.lexists(root):
        return None
    out = {}
    for n in cursor_themes(root):
        top = os.path.join(root, n)
        out[n] = stamp(top)
        if os.path.islink(top) or not os.path.isdir(top):
            continue
        if n == "default" or n.startswith("NFUA-Cursors"):
            for cur, dirs, files in os.walk(top):
                dirs.sort()
                for m in sorted(dirs + files):
                    p = os.path.join(cur, m)
                    out[os.path.relpath(p, root)] = stamp(p)
        else:
            for m in ("cursors", "index.theme"):
                p = os.path.join(top, m)
                if os.path.lexists(p):
                    out[os.path.join(n, m)] = stamp(p)
    return out


def digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return None


def take():
    fp = {"trees": {t: tree(os.path.join(REAL, t)) for t in TREES},
          "files": {f: digest(os.path.join(REAL, f)) for f in FILES},
          "system": {f: digest(f) for f in SYSTEM}}
    return fp


def main(argv):
    if len(argv) != 2 or argv[0] not in ("save", "check"):
        print("usage: fingerprint.py save|check FILE", file=sys.stderr)
        return 2
    now = take()
    if argv[0] == "save":
        with open(argv[1], "w", encoding="utf-8") as f:
            json.dump(now, f)
        n = sum(len(t or {}) for t in now["trees"].values())
        print("PASS fingerprint of the real cursor settings taken (%d entries, %d files)"
              % (n, sum(1 for v in now["files"].values() if v)))
        print("1 passed, 0 failed")
        return 0
    with open(argv[1], encoding="utf-8") as f:
        before = json.load(f)
    passed = failed = 0
    for part in ("trees", "files", "system"):
        for key in before[part]:
            same = before[part][key] == now[part][key]
            what = "%s unchanged (%s)" % (key if part != "trees" else "~/" + key, part)
            if same:
                passed += 1
                print("PASS " + what)
            else:
                failed += 1
                b, a = before[part][key], now[part][key]
                if part == "trees" and isinstance(b, dict) and isinstance(a, dict):
                    diff = sorted(set(a) ^ set(b)) + sorted(k for k in set(a) & set(b) if a[k] != b[k])
                    what += "  (differs: %s)" % ", ".join(diff[:8])
                print("FAIL " + what)
    print("%d passed, %d failed" % (passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
