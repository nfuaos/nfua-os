#!/usr/bin/env python3
"""The default pins (NFUA OS M3 W-DEFAULTS): a fresh user's Start menu pins the Game Library
(nfua-games.desktop, the package's staged menu entry) next to Explorer, Settings, Calculator, Notepad;
a config.json with its own `pinned` list keeps it, so this PC's own file (read only, skipped when there
is none) gives the same pins under the default list of 079a3e0 (stored below, no git at run time) and the
new one.  Screenless and Qt-free: PINNED_DEFAULT is read from the menu file's syntax tree, the merge is
the library's nfua_common.config.Config (what the menu uses), on copies in a throwaway folder.
    python3 tests/pins_default_check.py [MENU.py]
"""
import ast
import json
import os
import pwd
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common import config               # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

OLD = ["nfua-explorer.desktop", "nfua-settings.desktop", "nfua-calc.desktop", "nfua-notepad.desktop"]   # 079a3e0
t = Checks("startmenu default pins")
tree = ast.parse(open(MENU, encoding="utf-8").read())
found = [n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(x, "id", "") == "PINNED_DEFAULT" for x in n.targets)]
NEW = ast.literal_eval(found[0].value) if found else None
t.ok(found, "the menu file has PINNED_DEFAULT")
t.ok(NEW and "nfua-games.desktop" in NEW, "a fresh user's pins include the Game Library (nfua-games.desktop)", NEW)
t.eq([p for p in (NEW or []) if p != "nfua-games.desktop"], OLD, "... the other default pins are the ones before, in order")
t.ok(found and "CFG = config.Config(CONFIG, {'pinned': list(PINNED), 'hidden': []})" in open(MENU).read()
     and "PINNED = [current_launcher_id(i) for i in PINNED_DEFAULT]" in open(MENU).read(),
     "the menu's settings take PINNED_DEFAULT as the default of `pinned`")

work = tempfile.mkdtemp(prefix="nfua-startmenu-pins-")
try:
    fresh = os.path.join(work, "fresh", "config.json")
    os.makedirs(os.path.dirname(fresh))
    t.eq(config.Config(fresh, {"pinned": list(NEW or []), "hidden": []}).data["pinned"], NEW,
         "fresh user (no config.json): the new default pins")
    t.ok(not os.path.exists(fresh), "... reading them writes no file")
    own = os.path.join(work, "own", "config.json")
    os.makedirs(os.path.dirname(own))
    with open(own, "w") as f:
        json.dump({"pinned": ["a.desktop"]}, f)
    t.eq(config.Config(own, {"pinned": list(NEW or []), "hidden": []}).data["pinned"], ["a.desktop"],
         "a config.json with its own pinned list keeps it")

    real = None
    home = pwd.getpwuid(os.getuid()).pw_dir
    for name in ("nfua/startmenu", "win7startmenu"):
        p = os.path.join(home, ".config", name, "config.json")
        if os.path.isfile(p):
            real = p
            break
    if real:
        with open(real, "rb") as f:
            raw = f.read()

        def data(defaults):
            c = os.path.join(work, "real-%d" % len(os.listdir(work)), "config.json")
            os.makedirs(os.path.dirname(c))
            with open(c, "wb") as f:
                f.write(raw)                         # a copy: the real file is only read
            return config.Config(c, {"pinned": list(defaults), "hidden": []}).data

        before, after = data(OLD), data(NEW or [])
        t.ok("pinned" in json.loads(raw), "this PC's config.json has its own pinned list")
        t.eq(after, before, "this PC: the same settings (same pins, same order) under the old and the new default")
        with open(real, "rb") as f:
            t.ok(f.read() == raw, "this PC's own config.json was not changed by the test")
    else:
        print("skip  this PC's own config.json: none for this user")
finally:
    shutil.rmtree(work, ignore_errors=True)
sys.exit(t.finish())
