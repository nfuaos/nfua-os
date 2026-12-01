#!/usr/bin/python3
"""Snapshot of the real ~/Desktop for the whole-shell test, and the comparison at the end.
    desktop_snapshot.py take FOLDER OUT.json
    desktop_snapshot.py compare FOLDER BEFORE.json     exit 0 = the test did not touch it
Reads only. An item added, removed, retyped, or a FILE changed is a failure: that is what a
desktop or Explorer that escaped its fence would do. A SUBFOLDER whose own time changed (something
was written inside it) is only reported: the test never works inside the real Desktop's
subfolders, while other programs do (an icon set was being generated there on 2026-11-15)."""
import json
import os
import stat
import sys


def take(folder):
    out = {}
    for name in sorted(os.listdir(folder)):
        st = os.lstat(os.path.join(folder, name))
        kind = "dir" if stat.S_ISDIR(st.st_mode) else "link" if stat.S_ISLNK(st.st_mode) else "file"
        out[name] = [kind, st.st_size if kind != "dir" else 0, st.st_mtime_ns, st.st_mode]
    return out


mode, folder, file = sys.argv[1:4]
if mode == "take":
    with open(file, "w") as f:
        json.dump(take(folder), f)
    sys.exit(0)
with open(file) as f:
    before = json.load(f)
after = take(folder)
bad, notes = [], []
for name in sorted(set(before) | set(after)):
    b, a = before.get(name), after.get(name)
    if b is None:
        bad.append("new: " + name)
    elif a is None:
        bad.append("gone: " + name)
    elif b[0] != a[0] or b[3] != a[3]:
        bad.append("type or rights changed: " + name)
    elif b != a:
        (notes if a[0] == "dir" else bad).append(("written inside by another program: " if a[0] == "dir" else "changed: ") + name)
print("; ".join(bad + notes) or "%d items" % len(after))
sys.exit(1 if bad else 0)
