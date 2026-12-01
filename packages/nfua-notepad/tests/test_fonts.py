"""Fonts by role (nfua_common.fonts), never by name: menus, dialogs, the style sheets and the editor's
default follow the shell's ui font role. A roles file picks a family that is not the old fixed one, so the
old code (a named family everywhere) fails here. Offscreen, throwaway settings."""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

assert os.environ.get("QT_QPA_PLATFORM") == "offscreen" and not os.environ.get("DISPLAY"), "offscreen only"
SB = C.fresh_dir("fonts")
os.environ["NFUA_NOTEPAD_SETTINGS"] = os.path.join(SB, "settings.json")
os.environ["NFUA_NOTEPAD_SESSIONS"] = os.path.join(SB, "sessions")
os.environ["NFUA_NOTEPAD_RUNDIR"] = os.path.join(SB, "run")
os.environ["NFUA_SHELL_THEME"] = "light"

from PyQt6.QtGui import QFontDatabase  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qa = QApplication(["np"])
have = set(QFontDatabase.families())
pick = next((f for f in ("DejaVu Sans", "Liberation Serif", "Liberation Sans", "DejaVu Serif") if f in have), None)
if pick is None:
    print("fonts: SKIP no second family installed")
    sys.stdout.flush()
    os._exit(0)
roles = os.path.join(SB, "font-roles.json")
with open(roles, "w") as f:
    f.write('{"ui": "%s"}' % pick)
os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = roles

import notepad as N  # noqa: E402
from nfua_common import fonts as NF  # noqa: E402

FAIL, PASSED = [], [0]


def check(cond, msg):
    if cond:
        PASSED[0] += 1
    else:
        FAIL.append(msg)
        print("FAIL:", msg)


want = NF.family("ui")
check(want == pick, "the roles file decides the ui role here (%r)" % want)
app = N.NotepadApp(qa)
w = app.new_window(show=False)
check(qa.font().family() == want, "menus / dialogs (application font): the ui role, got %r" % qa.font().family())
check(app.default_font == want, "the editor's default font: the ui role, got %r" % app.default_font)
check(w.ed.family == want, "a new window's editor font: the ui role, got %r" % w.ed.family)
fams = set(re.findall(r"font-family:\s*'([^']*)'", qa.styleSheet()))
check(fams == {want}, "the style sheet names only the ui role's family: %s" % sorted(fams))
w.set_theme("dark")
fams = set(re.findall(r"font-family:\s*'([^']*)'", qa.styleSheet()))
check(fams == {want}, "... the dark one too: %s" % sorted(fams))
check(N.ui_sheet("* { font-family:'@UI_FAMILY@'; }", "Odd'Name") == "* { font-family:'OddName'; }",
      "a quote in a family name cannot break the sheet")
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(N.__file__), "notepad.py"), "--keys"],
                   capture_output=True, text=True, timeout=30)
check(r.returncode == 0 and "ui font role" in r.stdout and "Arial" not in r.stdout,
      "--keys names the role, no font family: %s" % [l for l in r.stdout.splitlines() if "font_family" in l])
src = "".join(open(os.path.join(os.path.dirname(N.__file__), n), encoding="utf-8").read()
              for n in ("notepad.py", "npui.py", "editor.py", "ctl.py", "crisp.py", "dialogs.py"))
check("Arial" not in src, "no font family named in the code")
print("fonts: %d passed, %d failed" % (PASSED[0], len(FAIL)))
sys.stdout.flush()
os._exit(1 if FAIL else 0)
