#!/usr/bin/env python3
"""Clean text (Wave B2 G17, X2): no third-party product names (another snipping editor, an old start menu
product name), no font named in code or tests, no stale old library names in the README. Screenless,
reads the repo's own files only.
    python3 tests/cleantext_test.py"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BAD = [("a third-party snipping editor", re.compile(r"snip\s*(&|and)\s*sketch", re.I)),
       ("an old start menu product name", re.compile(r"win\s*7\s*start\s*menu", re.I)),
       ("a font named by its family", re.compile(r"\bArial\b"))]
FILES = ["snip.py", "README.md", "install.py", "appicon.py", "snip-print-watch.c",
         "tests/stress.py", "tests/desktop_apps.sh", "tests/desktop_apps_inner.py", "tests/appicon_test.py"]
fails = passed = 0
for what, rx in BAD:
    hits = []
    for name in FILES:
        path = os.path.join(ROOT, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            hits += ["%s:%d" % (name, i + 1) for i, line in enumerate(f) if rx.search(line)]
    if hits:
        fails += 1
        print("FAIL no mention of %s in the code, tests or README: %s" % (what, hits))
    else:
        passed += 1
        print("PASS no mention of %s in the code, tests or README" % what)
with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
    old = [i + 1 for i, line in enumerate(f) if re.search(r"win10common|WIN10SHELL_THEME|w10_hidden", line)]
if old:
    fails += 1
    print("FAIL the README names the library by its current name (old names at lines %s)" % old)
else:
    passed += 1
    print("PASS the README names the library by its current name")
print("cleantext: %d passed, %d failed" % (passed, fails))
sys.exit(1 if fails else 0)
