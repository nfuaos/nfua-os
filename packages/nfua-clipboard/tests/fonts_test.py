#!/usr/bin/env python3
"""The flyout's and the emoji picker's text font comes from the shell's UI font role
(nfua_common.fonts), never from a family named in the code (audit H-39), offscreen.

  - a roles file choosing an installed free family: the card, title and menu fonts use it;
  - a roles file choosing a family that is not installed: the library's answer (stand-in or free
    default), the same family fonts.family("ui") gives;
  - no file of the app names a proprietary UI font.

    nfua_offscreen python3 tests/fonts_test.py      (tests/all.sh)"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
TMP = tempfile.mkdtemp(prefix="nfuaclip-fonts-")
ROLES = os.path.join(TMP, "font-roles.json")
os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = ROLES
import wire  # noqa: E402,F401  (library path)
from nfua_common import fonts, testing  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import popup as P  # noqa: E402
import emojipicker  # noqa: E402

PASS = 0
FAIL = []


def ok(cond, what, detail=""):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL:", what, str(detail)[-300:])


def choose(family):
    with open(ROLES, "w") as f:
        json.dump({"ui": family}, f)
    fonts.refresh()
    P.restyle(P.table("dark"), "dark")


try:
    free = next((f for f in ("DejaVu Sans", "Liberation Sans", "Noto Sans") if fonts.installed(f)), None)
    ok(free, "an installed free family to choose (DejaVu Sans, Liberation Sans or Noto Sans)")
    if free:
        choose(free)
        ok(P._font(14).family() == free, "card text font = the role's family", P._font(14).family())
        ok("font-family:'%s'" % free in P.MENU_STYLE, "menus = the role's family", P.MENU_STYLE[:200])
        pk = emojipicker.EmojiPicker(TMP)
        ok(pk.f_ui.family() == free and pk.f_small.family() == free, "emoji picker text font = the role's family", pk.f_ui.family())
        pk.deleteLater()
    choose("No Such Family 123")
    want = fonts.family("ui") or "sans-serif"
    ok(P._font(14).family() == want and "font-family:'%s'" % want in P.MENU_STYLE,
       "a family that is not installed: the library's answer (%s)" % want, (P._font(14).family(), want))
    words = "se" + "goe"                    # spelled apart so this file does not match itself
    hits = []
    for d, dirs, names in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in (".git", "__pycache__")]
        for n in names:
            try:
                with open(os.path.join(d, n), "rb") as f:
                    if words.encode() in f.read().lower():
                        hits.append(os.path.relpath(os.path.join(d, n), ROOT))
            except OSError:
                pass
    ok(not hits, "no file of the app names a proprietary UI font", hits)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("fonts: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
