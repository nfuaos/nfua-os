#!/usr/bin/env python3
"""Clean text (Wave B2 G17, X2): no third-party product name in what the menu shows or ships, no home path
in the icon slots. Screenless, fake roots only.
    - `--keys` (what Settings / Studio show for each key) names no third-party start menu;
    - the code, README and dev guide do not either;
    - every slot source in assets/slots.json and icons/app/SOURCE is a name inside an icon source root
      (never a home path: "~/..." or "/home/..." made the repo carry one person's folders);
    - tools/make_app_icon.py finds that name through the source roots ($NFUA_ASSETS_DIR stand-in).
    python3 tests/clean_text_check.py [MENU.py]
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("startmenu clean text")
BAD = re.compile(r"open[- ]?shell", re.I)
env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
env["QT_QPA_PLATFORM"] = "offscreen"
r = subprocess.run([sys.executable, MENU, "--keys"], capture_output=True, text=True, timeout=60, env=env)
t.ok(r.returncode == 0 and "left_theme" in r.stdout, "--keys runs screenless", r.stderr[-300:])
t.ok(not BAD.search(r.stdout), "--keys names no third-party start menu",
     [line for line in r.stdout.splitlines() if BAD.search(line)])
for name in ("nfua-startmenu.py", "README.md", "CLAUDE.md"):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        hits = [i + 1 for i, line in enumerate(f) if BAD.search(line)]
    t.ok(not hits, "%s names no third-party start menu" % name, hits)
with open(os.path.join(HERE, "assets", "slots.json"), encoding="utf-8") as f:
    slots = json.load(f)["slots"]
homes = [(s["id"], s["source"]) for s in slots if s.get("source")
         and (s["source"].startswith(("~", "/")) or "/home/" in s["source"])]
t.ok(not homes, "slot sources are names inside the icon source roots, no home path", homes)
with open(os.path.join(HERE, "icons", "app", "SOURCE"), encoding="utf-8") as f:
    src = f.read()
t.ok("~/" not in src and "/home/" not in src and "\nsource: nfua-discord/icons-flat/nfua-cyan.png" in src,
     "icons/app/SOURCE names the picture by its source name", src)
app_slot = next((s for s in slots if s["id"] == "startmenu.app"), {})
t.ok(app_slot.get("source") == "nfua-discord/icons-flat/nfua-cyan.png", "the app slot's source = the same name",
     app_slot.get("source"))
with tempfile.TemporaryDirectory(prefix="startmenu-roots-") as root:
    pic = os.path.join(root, "nfua-discord", "icons-flat", "nfua-cyan.png")
    os.makedirs(os.path.dirname(pic))
    with open(pic, "wb") as f:
        f.write(b"stand-in")
    code = ("import importlib.util as u, sys; s = u.spec_from_file_location('m', sys.argv[1]); "
            "m = u.module_from_spec(s); s.loader.exec_module(m); print(m.source()[0])")
    r = subprocess.run([sys.executable, "-c", code, os.path.join(HERE, "tools", "make_app_icon.py")],
                       capture_output=True, text=True, timeout=30, env=dict(env, NFUA_ASSETS_DIR=root))
    t.ok(r.stdout.strip() == pic, "make_app_icon.py finds the source through the source roots ($NFUA_ASSETS_DIR)",
         (r.stdout.strip(), r.stderr[-300:]))
sys.exit(t.finish())
