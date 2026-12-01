#!/usr/bin/env python3
"""Copies the lock screen's drawing code into greeter/vendor/ (a PINNED copy).

Reads only: `git show <commit>:<file>` in the lock screen project (nfua-lockscreen, found through nfua_common.apps.folder) (default commit HEAD), so the
copy is always a committed version and the lock screen project is never written. Records the
commit and the sha256 of every file in greeter/vendor/VENDOR.json.

    tools/sync-lockui.py [--commit REV] [--check]

--check: exit 1 (and say what differs) when the lock screen's HEAD no longer matches the copy;
the tests call it and report drift, and a person decides to re-sync and re-test.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
VENDOR = os.path.join(ROOT, "greeter", "vendor")


def lockscreen_folder(environ=None):
    """The lock screen project: $NFUA_LOCKSCREEN_SRC, else nfua_common.apps.folder, else the
    sibling folder next to this repo."""
    env = os.environ if environ is None else environ
    given = env.get("NFUA_LOCKSCREEN_SRC")
    if given:
        return given
    lib = env.get("NFUA_COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common")
    try:
        if lib not in sys.path:
            sys.path.insert(0, lib)
        from nfua_common import apps
        found = apps.folder("nfua-lockscreen")
        if found:
            return found
    except Exception:           # no library here: the sibling folder below
        pass
    return os.path.join(os.path.dirname(ROOT), "nfua-lockscreen")


LOCKSCREEN = lockscreen_folder()
FILES = {"ui/lockui.py": "lockui.py", "ui/x11.py": "x11.py"}


def show(rev, path):
    return subprocess.run(["git", "-C", LOCKSCREEN, "show", "%s:%s" % (rev, path)], capture_output=True,
                          check=True).stdout


def commit(rev):
    return subprocess.run(["git", "-C", LOCKSCREEN, "rev-parse", "--short", rev], capture_output=True, text=True,
                          check=True).stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    rev = commit(a.commit)
    if a.check:
        try:
            with open(os.path.join(VENDOR, "VENDOR.json")) as f:
                have = json.load(f)
        except (OSError, ValueError):
            print("no VENDOR.json")
            return 1
        diff = [dst for src, dst in FILES.items()
                if hashlib.sha256(show(rev, src)).hexdigest() != have["files"].get(dst)]
        local = [dst for dst in FILES.values()
                 if hashlib.sha256(open(os.path.join(VENDOR, dst), "rb").read()).hexdigest() != have["files"].get(dst)]
        if local:
            print("vendor copy edited by hand: %s" % ", ".join(local))
        if diff:
            print("lock screen %s differs from the pinned copy (%s) in: %s" % (rev, have["commit"], ", ".join(diff)))
        if not diff and not local:
            print("pinned copy = lock screen %s" % rev)
        return 1 if (diff or local) else 0
    os.makedirs(VENDOR, exist_ok=True)
    meta = {"source": "nfua-lockscreen", "commit": rev, "files": {}}
    for src, dst in FILES.items():
        data = show(rev, src)
        with open(os.path.join(VENDOR, dst), "wb") as f:
            f.write(data)
        meta["files"][dst] = hashlib.sha256(data).hexdigest()
    with open(os.path.join(VENDOR, "VENDOR.json"), "w") as f:
        json.dump(meta, f, indent=1)
        f.write("\n")
    print("copied lock screen %s: %s" % (rev, ", ".join(FILES.values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
