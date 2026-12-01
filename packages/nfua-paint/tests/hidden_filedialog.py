#!/usr/bin/env python3
"""Open / Paste from / Save as open the shell's file dialog through nfua_common.qt.filedialog
(FileChooser portal; Qt's dialog only as fallback) with the same title, start folder (the last one,
else ~/Desktop/Screenshots, else ~), file name, filters and the picture's own format as the chosen
filter; a name without an extension still gets the chosen filter's. A stand-in portal on the hidden
session's private bus (nfua_common.testing.fdcheck) records the calls and answers; nothing real is opened or
written. Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys
import types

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
SHOTS = os.path.join(HOME, "Desktop", "Screenshots")
for sub in (SHOTS, os.path.join(HOME, "Pics"), os.path.join(HOME, "Other")):    # the throwaway HOME
    os.makedirs(sub, exist_ok=True)
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/Pics/cat%%20one" % HOME], "filter": "WebP"},    # Save as
                         {"code": 0, "uris": ["file://%s/Other/dog.png" % HOME]},                         # Open
                         {"code": 1},                                                                     # Paste from
                         {"code": 0, "uris": ["file://%s/Pics/plain" % HOME], "filter": "All files (*)"},  # Save as
                         {"code": 0, "uris": ["file://%s/Pics/other" % HOME], "filter": "Something"}])     # Save as
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import paint  # noqa: E402

w = QWidget()
w.s = {}
w.doc = types.SimpleNamespace(fmt="jpeg")
w.show()
qapp.processEvents()
SAVE = "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp);;BMP (*.bmp);;TIFF (*.tif *.tiff)"
n = len(portal.calls())
r = paint.MainWindow._file_dialog(w, True, "Save as", "cat one.jpg")
new = portal.calls()[n:]
fdcheck.expect(check, new, "Save as", "save", "Save as", folder=SHOTS, name="cat one.jpg", filters=SAVE)
check("...the picture's own format is the chosen filter (JPEG)",
      bool(new) and (new[0]["options"].get("current_filter") or [None])[0] == "JPEG", new and new[0]["options"].get("current_filter"))
check("...no extension typed: the chosen filter's is added (WebP)", r == (os.path.join(HOME, "Pics", "cat one.webp"), "webp"), r)
check("...and its folder is the next start", w.s.get("last_dir") == os.path.join(HOME, "Pics"), w.s)
exts = " ".join("*" + e for e in paint.D.OPEN_EXT)
n = len(portal.calls())
r = paint.MainWindow._file_dialog(w, False, "Open")
fdcheck.expect(check, portal.calls()[n:], "Open", "open", "Open", folder=os.path.join(HOME, "Pics"),
               filters="Pictures (%s);;All files (*)" % exts)
check("...the chosen picture, and its folder next", r == os.path.join(HOME, "Other", "dog.png")
      and w.s.get("last_dir") == os.path.join(HOME, "Other"), (r, w.s))
n = len(portal.calls())
r = paint.MainWindow._file_dialog(w, False, "Paste from")
fdcheck.expect(check, portal.calls()[n:], "Paste from", "open", "Paste from", folder=os.path.join(HOME, "Other"))
check("...Cancel: None", r is None, r)
w.doc.fmt = "bmp"         # G14: a filter that is none of ours (KeyError before) keeps the picture's format
r = paint.MainWindow._file_dialog(w, True, "Save as", "plain.bmp")
check("Save as with the filter 'All files (*)' and no extension: the picture's own format (BMP)",
      r == (os.path.join(HOME, "Pics", "plain.bmp"), "bmp"), r)
r = paint.MainWindow._file_dialog(w, True, "Save as", "other.bmp")
check("...an unknown filter name too", r == (os.path.join(HOME, "Pics", "other.bmp"), "bmp"), r)
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0)
