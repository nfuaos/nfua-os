#!/usr/bin/env python3
"""Wave B2: the Event Viewer on a private hidden 1366x768 screen at 100 % with a window manager
(nfua_hidden --screen 1366x768 --scale 1): the window on its first open and every dialog fit the
work area, title bar included (X5); names with "&" in its menus and in the tray watcher's menu stay
text (X3); fonts only by role (X2). Reads the real journal read-only; settings in a throwaway file."""

import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common import testing  # noqa: E402
testing.require_harness()
TMP = tempfile.mkdtemp(prefix="evtv-small-", dir=os.environ.get("TMPDIR"))
os.environ["NFUA_SHELL_REGION_FILE"] = os.path.join(TMP, "region", "region.json")
os.environ["NFUA_EVENTVIEWER_CONFIG"] = os.path.join(TMP, "config.json")
os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")     # as eventviewer.main()
os.environ["QT_QPA_PLATFORMTHEME"] = "generic"

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtGui import QFont  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu  # noqa: E402

from nfua_common.testing.check import Checks  # noqa: E402

import dialogs as D  # noqa: E402
import eventviewer as EV  # noqa: E402
import journal as J  # noqa: E402
import style as S  # noqa: E402

t = Checks("smallscreen")


def pump(sec=0.05):
    end = time.time() + sec
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def wait(cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return bool(cond())


QApplication.setDesktopFileName(EV.APP_ID)
app = QApplication(sys.argv[:1])
EV.install_accesskeys(app)
app.setFont(QFont(S.ui_family(), 9))
EV.follow_mode(app)
avail = app.primaryScreen().availableGeometry()
t.ok(avail.width() <= 1366 and avail.height() <= 768, "work area is the small screen", (avail.width(), avail.height()))


def fits(w, what):
    pump(1.2)                         # the window manager frames it; the fit runs up to 1 s after show
    fg = w.frameGeometry()
    t.ok(fg.width() <= avail.width() and fg.height() <= avail.height() and avail.contains(fg),
         "X5 %s fits 1366x768 at 100 %%" % what, (fg.x(), fg.y(), fg.width(), fg.height()))


w = EV.EventViewer(EV.load_config(), "system")
w.show()
t.ok(wait(lambda: w.session and w.session.first_at), "System shows events")
fits(w, "Event Viewer (first open)")
s = w.session
st = s.store


def modal(what):
    """Measure the modal dialog the app's own opener runs (exec), then close it."""
    def check():
        d = QApplication.activeModalWidget()
        if d is None:
            QTimer.singleShot(50, check)
            return
        fits(d, what)
        d.reject()
    QTimer.singleShot(50, check)


modal("Filter Current Log")
w.filter_dialog()
modal("Log Properties")
w.log_properties()
w.find_dialog()
fits(w.find_dlg, "Find")
w.find_dlg.close()
w.event_properties()
if w.props_dlg is not None:
    fits(w.props_dlg, "Event Properties")
    w.props_dlg.close()
d = D.RangeDialog(None, None, w)
d.show()
fits(d, "Custom Range")
d.reject()

# ---- X3: a source name with "&" in the list's right-click menu (Ignore in tray notifications)
menus = []
real_exec = QMenu.exec


def grab_menu(m, *a, **k):
    menus.append([x.text() for x in m.actions()] + [y.text() for x in m.actions() if x.menu() for y in x.menu().actions()])
    return None


QMenu.exec = grab_menu
real_source = st.source
st.source = lambda row: "Disk & Volume"
try:
    w._list_menu(w.view.rect().center())
finally:
    QMenu.exec = real_exec
    st.source = real_source
texts = menus[-1] if menus else []
t.ok("All events from Disk && Volume" in texts, "X3 Ignore in tray notifications: the source name keeps its &", texts)

# ---- X3 / X2: the tray watcher's menu (recent errors carry journal messages, often with "&")
import types  # noqa: E402
import watcher  # noqa: E402
fake = types.SimpleNamespace(menu=QMenu(), open_viewer=lambda **k: None, _toggle_notify=lambda on: None,
                             _open=lambda p: None)
fake.w = types.SimpleNamespace(badge=1, cfg={"inbox_levels": []}, dropped_inbox=0, mark_seen=lambda: None,
                               automation={"total": 3, "times": [time.time()]},
                               recent=[{"rt": int(time.time() * 1e6), "level": J.ERROR, "source": "backup",
                                        "message": "copy & verify failed"}])
watcher.Tray._fill_menu(fake)
texts = [x.text() for x in fake.menu.actions()]
t.ok(any(x.endswith("backup: copy && verify failed") for x in texts),
     "X3 the watcher menu's recent error keeps the & of its message", texts)
t.ok(not [x for x in texts if "Claude" in x], "X2 the watcher menu names no assistant brand", texts)

# ---- X2: fonts by role only
code = "".join(open(os.path.join(ROOT, f)).read() for f in os.listdir(ROOT) if f.endswith(".py"))
t.ok("DejaVu" not in code, "X2 the Text View's monospace font is the mono role")
t.ok(not re.search(r'QFont\(\s*"', code), "X2 no QFont(\"<family>\") literal")

w.close()
QTimer.singleShot(0, app.quit)
from nfua_common.qt import leave  # noqa: E402
leave.leave(t.finish())
