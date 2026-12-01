#!/usr/bin/env python3
"""theme_of(): what an app's --status says about dark/light, against the shell-wide file."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

W = {"apps": "light", "shell": "dark"}
cases = [
    ("no theme fields", {"running": True}, None),
    ("not JSON", None, None),
    ("follows apps light", {"theme": "light", "theme_which": "apps"}, True),
    ("follows shell dark", {"theme": "dark", "theme_which": "shell"}, True),
    ("behind the file", {"theme": "dark", "theme_which": "apps"}, False),
    ("no light look yet", {"theme": "dark", "theme_which": "apps", "theme_wanted": "light",
                           "theme_note": "no light look yet"}, False),
    ("pinned", {"theme": "light", "theme_which": "apps", "theme_pinned": True}, False),
    ("always dark by design", {"theme": "dark"}, None),
    ("theme_setting dark = pinned", {"theme": "dark", "theme_which": "apps", "theme_setting": "dark"}, False),
    ("theme_setting light = pinned", {"theme": "light", "theme_which": "apps", "theme_setting": "light"}, False),
    ("theme_setting follow = follows", {"theme": "light", "theme_which": "apps", "theme_setting": "follow"}, True),
    ("theme_setting follow, behind the file", {"theme": "dark", "theme_which": "apps", "theme_setting": "follow"}, False),
]
fails = 0
for name, data, want in cases:
    r = S.theme_of(data, W)
    got = None if r is None else r["follows"]
    ok = r is None if name in ("no theme fields", "not JSON") else (r is not None and got == want)
    if ok and name.startswith("theme_setting") and want is False and "behind" not in name:
        ok = r["text"].endswith("pinned " + data["theme_setting"])
    print("%s %s  (%s)" % ("PASS" if ok else "FAIL", name, r and r["text"]))
    fails += not ok
print("%d passed, %d failed" % (len(cases) - fails, fails))
sys.exit(1 if fails else 0)
