"""Wave B2 G11 for NFUA Studio, offscreen: X5 the Change icon dialog of an icon with sizes up to 256 px
(its two previews show every size at 100 % and 200 % in true pixels) fits a 1366 x 768 work area: the
previews scroll inside it and the dialog is never larger than the screen's work area; the other dialogs too.
X3: an app title or an icon family title with "&" is shown as text on the Restart button and in the Icon
look form (an "&" made a mnemonic of the next letter and vanished)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()

from PyQt6.QtCore import QCoreApplication   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QScrollArea   # noqa: E402

from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = fixtures.World()
P = W.make_pictures()
W.make_hook_app("nfua-fakebar")
from nfua_studio import apply as applymod, iconlook, picture, presets   # noqa: E402
presets.HOOK_PARTS[:] = [("bar", "Bar", "nfua-fakebar", ("height",), {"one_per_call": True})]
from nfua_studio.ui import app as appmod, dialogs, presetspage   # noqa: E402

t = Checks("b2")
WORK = (1366, 768 - 48)


def pump(sec=0.2):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


app, win = appmod.build()
win.show()
pump()


class Big:
    """A slot like an app icon: 11 sizes up to 256 px."""
    id = "standin.app"
    where = "window icon, menu entry"
    sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256]
    tint = False

    def resolve(self, dev):
        return win.cat.slots[0].resolve(dev)


d = dialogs.ChangeDialog(Big(), picture.locate(P["good.svg"]), win)
d.show()
pump()
m, sz = d.minimumSizeHint(), d.size()
a = (d.screen() or QApplication.primaryScreen()).availableGeometry()
t.ok(isinstance(d.previews, QScrollArea) and d.previews.widget().isAncestorOf(d.preview)
     and d.previews.widget().isAncestorOf(d.current), "X5: the Now / New previews sit in a scroll area")
t.ok(m.width() <= WORK[0] and m.height() <= WORK[1], "X5: the Change icon dialog of a 16..256 px icon can be as "
     "small as a 1366 x 768 work area (its smallest size)", (m.width(), m.height()))
t.ok(sz.width() <= a.width() and sz.height() <= a.height(), "X5: it opens no larger than the screen's work area",
     (sz.width(), sz.height(), a.width(), a.height()))
d.reject()
for cls, args in ((dialogs.FolderDialog, (W.base, Big())), (presetspage.EditDialog, ({"name": "x", "parts": {}}, {}))):
    dd = cls(*args, win)
    dd.show()
    pump(0.05)
    s2 = dd.size()
    t.ok(s2.width() <= a.width() and s2.height() <= a.height(), "X5: %s opens inside the work area" % cls.__name__,
         (s2.width(), s2.height(), a.width(), a.height()))
    dd.reject()

# X3: the Restart button names an app whose title has "&"
dp = win.detail


class Src:
    title = "Sound & Video"


class FakeSlot:
    src = Src()
    id = "standin.app"


old_how = applymod.how
applymod.how = lambda src, table: ("restart", "standin")
try:
    dp.slot = FakeSlot()
    dp.update_apply()
    t.eq(dp.restart_btn.text(), "Restart Sound && Video", "X3: the Restart button shows the app title's & as text")
finally:
    applymod.how = old_how
    dp.slot = None

# X3: an icon family title with "&" (the user's families file may say so) in the Icon look form
old_listing = iconlook.listing
iconlook.listing = lambda: {"families": [{"id": "f1", "title": "Folders & drives", "variants": [
    {"id": "default", "title": "Default"}]}], "problems": [], "looks": {}, "file": os.path.join(W.base, "families.json")}
try:
    win.presets_page.build_look()
    labels = [w.text() for w in win.presets_page.look_box.findChildren(QLabel)]
    t.ok("Folders && drives" in labels, "X3: the Icon look row of a family named 'Folders & drives' keeps its &",
         labels)
except Exception as e:                      # build_look needs more of the listing: say what
    t.ok(False, "X3: Icon look form with a family title with &", repr(e))
finally:
    iconlook.listing = old_listing
testing.qt_exit(t)
