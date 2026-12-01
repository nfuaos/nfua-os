#!/usr/bin/env python3
"""Clean text (Wave B2 X2): no font family is named in the code; the flyout's crisp text, its menus and the
Search settings window take the shell's "ui" font role (nfua_common.fonts.family("ui")).  A stand-in roles
file picks DejaVu Sans: every place must use it.  No mnemonic-bearing text from data (X3) is put on a
widget without escaping.  Offscreen, nothing real is read or written.

    python3 tests/cleantext_test.py     (tests/all.sh install, through nfua_offscreen)
"""
import glob
import json
import os
import re
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check   # noqa: E402

check = Check()
TMP = tempfile.mkdtemp(prefix="nfua-search-cleantext.")
ROLES = os.path.join(TMP, "font-roles.json")
with open(ROLES, "w") as f:
    json.dump({"ui": "DejaVu Sans"}, f)
os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = ROLES

check.section("fonts by role, no family names in the code")
code = [p for p in glob.glob(os.path.join(W, "*.py")) + glob.glob(os.path.join(W, "*.c"))]
hits = [(os.path.basename(p), i + 1) for p in code for i, line in enumerate(open(p, encoding="utf-8"))
        if re.search(r"\bArial\b|\bSegoe\b|\bTahoma\b|\bVerdana\b", line)]
check(not hits, "no proprietary font family named in the program files", hits)

from PyQt6.QtWidgets import QApplication   # noqa: E402
app = QApplication(sys.argv[:1])
import crisp      # noqa: E402
from nfua_common import fonts, testing   # noqa: E402
want = fonts.family("ui")
check(want and crisp.ui_family() == want, "crisp text: the ui role's family (%s)" % want, (crisp.ui_family(), want))
check(crisp.font(13).family() == want, "crisp.font() uses it", crisp.font(13).family())
import flyout     # noqa: E402
check('font-family:"%s"' % want in flyout.MENU_STYLE and "Arial" not in flyout.MENU_STYLE,
      "the flyout's menus: the ui role", flyout.MENU_STYLE[:200])
import settings   # noqa: E402
sheet = settings.style_sheet(settings.look("light"), "light")
check('font-family:"%s"' % want in sheet and "Arial" not in sheet, "the settings window's style sheet: the ui role",
      sheet[:200])

check.section("mnemonics: data on menus is escaped (X3)")
for d in ("cfg", "cache", "data", "run"):
    os.makedirs(os.path.join(TMP, d), exist_ok=True)
os.environ.update(NFUA_SEARCH_CONFIG_DIR=TMP + "/cfg", NFUA_SEARCH_CACHE_DIR=TMP + "/cache",
                  NFUA_SEARCH_DATA_DIR=TMP + "/data", NFUA_SEARCH_RUNTIME_DIR=TMP + "/run", NFUA_SEARCH_DRYRUN="1",
                  NFUA_SEARCH_SOCKET=TMP + "/run/none.sock", NFUA_SEARCH_FENCE=TMP)
check(flyout.menu_text("Save & Quit") == "Save && Quit" and flyout.menu_text("Plain") == "Plain", "menu_text doubles &")
w = flyout.Flyout()
w.actions = [("open", "Open", 0), ("jump:0", "Save & Quit", 0), ("jump:1", "R&D tools", 0)]
m = w.context_menu()
texts = [a.text() for a in m.actions()]
check(texts == ["Open", "Save && Quit", "R&&D tools"], "the right-click menu: jump-list names keep their & as text",
      texts)
w.actions = []
check(w.context_menu() is None, "no actions: no menu")

import shutil   # noqa: E402
shutil.rmtree(TMP)
testing.qt_exit(check.done(), app=app)
