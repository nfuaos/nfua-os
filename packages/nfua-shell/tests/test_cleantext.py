#!/usr/bin/python3
"""X2 clean text (Wave B2) for this repo: no font chosen by a proprietary family name (fonts by role through
nfua_common.fonts), no home path / user / host / interface name of this PC in tracked code, no old brand word
in an app's display name (apps.toml `name`; ids, folders and compat variables are migrations and stay). Reads the repo's
own tracked files only; the scale-audit sheet's font is resolved with a stand-in role answer."""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools", "scale-audit"))
import sheet  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, detail))


files = subprocess.run(["git", "-C", HERE, "ls-files"], capture_output=True, text=True,
                       env=dict(os.environ, GIT_OPTIONAL_LOCKS="0")).stdout.split()
code = [f for f in files if f.endswith((".py", ".sh", ".toml")) and not f.startswith("tests/test_cleantext")]
FONT = re.compile(r"\b(" + "|".join(("Ari" "al", "msttcore" "fonts", "Seg" "oe")) + r")\b")
PERSONAL = re.compile("|".join((r"/home/" + "noob", "nfua" "-pc\\b", "enp" "42s0", "192\\.168\\.1\\.")))
font_hits, personal_hits = [], []
for f in code:
    try:
        text = open(os.path.join(HERE, f), encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    for no, line in enumerate(text.splitlines(), 1):
        if FONT.search(line):
            font_hits.append("%s:%d" % (f, no))
        if PERSONAL.search(line):
            personal_hits.append("%s:%d" % (f, no))
check("no proprietary font family named in code (fonts by role)", not font_hits, font_hits)
check("no home path / host / interface / LAN address of this PC in code", not personal_hits, personal_hits)

import tomllib  # noqa: E402
BRAND = re.compile(r"\b(win ?(10|7|key)|windows|microsoft|open-shell)\b", re.I)
names = [a["name"] for a in tomllib.load(open(os.path.join(HERE, "apps.toml"), "rb"))["app"]]
check("apps.toml display names carry no old brand words (Start menu, Search, Taskbar, Firewall ...)",
      not [n for n in names if BRAND.search(n)], [n for n in names if BRAND.search(n)])

asked = []
real_match = sheet.font_file
sheet.ui_family = lambda: asked.append("ui") or "DejaVu Sans"
f = sheet.font(20)
check("scale-audit sheet: its font comes from the ui role (fc-match of the role's family)",
      asked == ["ui"] and real_match("DejaVu Sans").endswith((".ttf", ".otf")) and f is not None,
      (asked, real_match("DejaVu Sans")))
check("... no family at all: a fallback font, no crash", sheet.font(20, family="") is not None)

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
