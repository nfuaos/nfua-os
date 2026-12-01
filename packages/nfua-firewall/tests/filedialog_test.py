#!/usr/bin/env python3
"""The program Browse... buttons (New Rule wizard, Allow another app) and Export List / Export Policy /
Import Policy open the shell's file dialog through nfua_common.qt.filedialog (FileChooser portal; Qt's
dialog only as fallback) with the same title, start folder, file name and filters as before. A stand-in
portal on the hidden session's private bus (nfua_common.testing.fdcheck) records the calls and answers; nothing
real is opened, read or written (the export / import methods are stand-ins here).
Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)

from nfua_common import testing  # noqa: E402
from nfua_common.testing import fdcheck  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


HOME = os.path.expanduser("~")
portal = fdcheck.Portal([{"code": 0, "uris": ["file:///usr/bin/some%20app"]},          # wizard Browse
                         {"code": 1},                                                   # Allow another app: Cancel
                         {"code": 0, "uris": ["file://%s/Inbound%%20Rules.txt" % HOME]},  # Export List
                         {"code": 1}, {"code": 1}])                                     # Export / Import Policy: Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QCheckBox, QLineEdit, QWidget   # noqa: E402
app = QApplication(sys.argv)
import dialogs   # noqa: E402
import wfmsc   # noqa: E402

w = QWidget()
w.path, w.this_program = QLineEdit(w), QCheckBox(w)
w.got = []
w.set_path = lambda p: w.got.append(("path", p))
w.node = "in"
w.selected = lambda: []
w.export_list_to = lambda p: w.got.append(("list", p))
w.export_policy_to = lambda p: w.got.append(("policy", p))
w.import_policy_from = lambda p: w.got.append(("import", p))
w.show()
app.processEvents()


def step(label, call, *expect_args, **expect_kw):
    n = len(portal.calls())
    call()
    fdcheck.expect(check, portal.calls()[n:], label, *expect_args, **expect_kw)


step("New Rule wizard > Browse", lambda: dialogs.Wizard.browse(w), "open", "Open", folder="/usr/bin")
check("...the program goes in and 'This program path' is ticked",
      w.path.text() == "/usr/bin/some app" and w.this_program.isChecked(), (w.path.text(), w.this_program.isChecked()))
step("Allow another app > Browse", lambda: dialogs.AddApp.browse(w), "open", "Browse", folder="/usr/bin")
check("...Cancel sets nothing", w.got == [], w.got)
step("Export List (Inbound Rules)", lambda: wfmsc.Advanced.do_action(w, "export_list"), "save", "Export List",
     folder=HOME, name="Inbound Rules.txt", filters="Text (Tab Delimited) (*.txt);;CSV (Comma Delimited) (*.csv)")
check("...the chosen file goes to the export", w.got == [("list", os.path.join(HOME, "Inbound Rules.txt"))], w.got)
step("Export Policy", lambda: wfmsc.Advanced.do_action(w, "export_policy"), "save", "Export Policy",
     folder=HOME, name="firewall-policy.json", filters="Firewall policy (*.json)")
step("Import Policy", lambda: wfmsc.Advanced.do_action(w, "import_policy"), "open", "Import Policy",
     folder=HOME, filters="Firewall policy (*.json)")
check("...Cancel exports / imports nothing", len(w.got) == 1, w.got)
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0)
