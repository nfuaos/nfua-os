"""X5: the Phone Link window (every page, every device state) and the reply box fit a 1366x768
work area at 100 %. A stand-in client (no daemon, no bus, no network): only the window's own
layout is measured, on the harness's hidden 1366x768 screen at scale 1."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import scale, testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

testing.require_harness()
scale.qt_scaling_off("nfua-phonelink")
from PyQt6.QtCore import QObject, pyqtSignal   # noqa: E402

from nfua_phonelink.ui import reply, window   # noqa: E402

t = Checks("fit")
LONG = "W" * 32                    # the protocol allows 32 characters (identity.filter_name): the widest letter


class StandInClient(QObject):
    changed = pyqtSignal()
    daemon_event = pyqtSignal(str, object)
    running_changed = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.running = True
        self.status = {"name": "a-computer-with-a-long-host-name", "addresses": ["192.0.2.10", "2001:db8::10"]}
        self.devices = []

    def device(self, i):
        return next((x for x in self.devices if x["id"] == i), None)

    def call(self, *a, **k):
        return None

    def refresh(self):
        pass

    def close(self):
        pass


app, lk = window.build_app(1.0)
c = StandInClient()
win = window.Main(lk, c)
win.show()
app.processEvents()
area = app.primaryScreen().availableGeometry()
t.ok(area.width() <= 1366 and area.height() <= 768, "the hidden screen is 1366x768", (area.width(), area.height()))


def fits(what, w):
    app.processEvents()
    ms = w.minimumSizeHint().expandedTo(w.minimumSize())
    t.ok(ms.width() <= area.width() and ms.height() <= area.height(),
         "%s: minimum %dx%d fits %dx%d" % (what, ms.width(), ms.height(), area.width(), area.height()))


for page in ("offline", "help", "settings"):
    win.show_page(page)
    fits("page " + page, win)
states = (("paired, connected", dict(paired=True, reachable=True, battery={"charge": 40, "charging": True})),
          ("paired, away", dict(paired=True, reachable=False)),
          ("not paired", dict(paired=False, reachable=True)),
          ("pairing asked by the phone", dict(paired=False, reachable=True, pair_state="requested-by-peer",
                                              key="12 34 56 78")),
          ("pairing asked here", dict(paired=False, reachable=True, pair_state="requested", key="12 34 56 78")))
for what, extra in states:
    dev = dict(id="d1", name=LONG, type="phone", **extra)
    c.devices = [dev]
    c.changed.emit()
    win.fill_list()
    win.selected = "d1"
    win.show_page("device")
    fits("device page (%s)" % what, win)
win.resize(area.width(), area.height())
app.processEvents()
t.ok(win.width() <= area.width() and win.height() <= area.height(), "the window can be as small as the work area",
     (win.width(), win.height()))
# X2: the help page names no phone brand or phone system (store names and the app's name come only
# from nfua_phonelink.interop, the coordinator's interop rule)
from PyQt6.QtWidgets import QLabel   # noqa: E402
from nfua_phonelink import interop   # noqa: E402
texts = [x.text() for x in win.pages["help"].findChildren(QLabel)]
allowed = [interop.PHONE_APP_NAME] + list(interop.PHONE_APP_STORES)
stripped = [x for x in texts]
for a in allowed:
    stripped = [x.replace(a, "") for x in stripped]
bad = [x for x in stripped if any(w in x for w in ("iPhone", "iOS", "Android", "Apple", "Google"))]
t.eq(bad, [], "help page: no phone brand or phone system outside the interop names")
# X3: a file name the phone sends shows as sent (no HTML, no lost "&")
win.show_transfer({"tag": "t1", "name": "<b>big</b> & small.txt", "direction": "in", "done": 1, "total": 10,
                   "device": "d1"})
labs = [x for x in win.tr_list.findChildren(QLabel) if "big" in x.text()]
t.ok(labs and labs[0].textFormat() == window.Qt.TextFormat.PlainText and "<b>big</b> & small.txt" in labs[0].text(),
     "transfer row: the file name as plain text", [(x.text(), x.textFormat()) for x in labs])
box = reply.ReplyBox(lk, "d1", "r1", app="Messages", title=LONG, text="x " * 400, client=c)
box.show()
fits("reply box", box)
box.close()
win.close()
testing.qt_exit(t)
