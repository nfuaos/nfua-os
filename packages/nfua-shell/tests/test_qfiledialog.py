#!/usr/bin/python3
"""Doctor rule qfiledialog-direct: what counts as a direct QFileDialog call (temp files only)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import nfua_shell as win10shell  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, detail))


SRC = '''from PyQt6.QtWidgets import QFileDialog
# QFileDialog.getOpenFileName(self) in a comment is fine
a = QFileDialog.getOpenFileName(self, "x")
b = QFileDialog . getExistingDirectory (self)
c = QFileDialog(self)
d = QFileDialog.getSaveFileName(self)  # filedialog: exempt (the dialog's own self-test)
e = QFileDialog.Option.DontUseNativeDialog
f = nfua_common.qt.filedialog.open(self)
g = QFileDialog.getOpenFileUrl(
    self)
'''
with tempfile.TemporaryDirectory(prefix="w10s-qfd-") as tmp:
    p = os.path.join(tmp, "x.py")
    open(p, "w").write(SRC)
    got = [no for no, _t in win10shell.qfiledialog_calls(p)]
    check("flags get*( calls and QFileDialog(...), with odd spacing", got == [3, 4, 5, 9], got)
    check("a comment does not count", 2 not in got)
    check("an exempt-marked line does not count", 6 not in got)
    check("an enum value is no call", 7 not in got)
    open(p, "w").write("def f(:\n    x = QFileDialog.getOpenFileName(None)  # broken file\n")
    got = [no for no, _t in win10shell.qfiledialog_calls(p)]
    check("a file tokenize cannot read still gets checked", got == [2], got)
    check("hint text names the shared dialog", "nfua_common.qt.filedialog" in open(win10shell.__file__).read())

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
