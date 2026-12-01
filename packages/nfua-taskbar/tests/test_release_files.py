#!/usr/bin/env python3
"""Release files (audit H-12): the design mock-ups (whole-screen pictures made by design/shoot.py, which
show third-party marks) are generated locally and never kept in the repository. Checks the files the
repository ships (git's list when this folder is the repository, else the folder itself: the official
run tests an exported copy) and the .gitignore line that keeps a new shoot.py run out of git.
No display, no GTK; reads only the project's files."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


def shipped(folder):
    """Files under `folder` (relative to ROOT) that the repository would ship."""
    top = subprocess.run(["git", "-C", ROOT, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == ROOT:
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "--", folder], capture_output=True, text=True)
        return [l for l in out.stdout.splitlines() if l]
    found = []
    for base, _dirs, files in os.walk(os.path.join(ROOT, folder)):
        found += [os.path.relpath(os.path.join(base, f), ROOT) for f in files]
    return found


PICS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
mock = shipped("design/mockups")
check("no mock-up pictures shipped under design/mockups", not mock, mock[:5])
design_pics = [f for f in shipped("design") if f.lower().endswith(PICS)]
check("no pictures shipped anywhere under design/", not design_pics, design_pics[:5])
try:
    ignore = open(os.path.join(ROOT, ".gitignore")).read().splitlines()
except OSError:
    ignore = []
check(".gitignore keeps design/mockups/ out of git", "design/mockups/" in [l.strip() for l in ignore])
shoot = open(os.path.join(ROOT, "design", "shoot.py")).read()
check("design/shoot.py still makes the mock-ups (takes the output folder as its argument)", "OUT = sys.argv[1]" in shoot)

print("%d passed, %d failed" % (count - fails, fails))
sys.exit(1 if fails else 0)
