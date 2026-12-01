"""Late worker answers (Wave B2 G11, B1 follow-up presetspage.py:163), offscreen: the Presets and Desktop
pages run the apps' commands on a thread and hand the answer back on the main thread. An answer that comes
after the window closed, or after the page was deleted (while the job ran, or with the answer already
queued), must not run its callback: before, the queued callback touched deleted widgets (RuntimeError in a
slot, which PyQt's default hook turns into an abort) and a page deleted during the job made the thread's
emit raise. The window shown again takes answers again."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()

from PyQt6 import sip   # noqa: E402
from PyQt6.QtCore import QCoreApplication, QEvent   # noqa: E402

from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = fixtures.World()
W.make_hook_app("nfua-fakebar")
from nfua_studio import presets   # noqa: E402
presets.HOOK_PARTS[:] = [("bar", "Bar", "nfua-fakebar", ("height",), {"one_per_call": True})]
from nfua_studio.ui import app as appmod   # noqa: E402

t = Checks("late")
errors = []
sys.excepthook = lambda tp, e, tb: errors.append(("main", repr(e)))
threading.excepthook = lambda a: errors.append(("thread", repr(a.exc_value)))


def pump(sec=0.4):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def gone(win):
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


app = None
for case in ("deleted while the job runs", "deleted with the answer queued", "window closed"):
    for which in ("presets_page", "live_page"):
        app, win = appmod.build()
        win.show()
        pump(0.2)
        page = getattr(win, which)
        release = threading.Event()
        called = []
        del errors[:]
        page.worker.run(lambda: (release.wait(5), "answer")[1],
                        lambda res, p=page: (called.append(res), p.setToolTip("touched")))
        time.sleep(0.05)
        if case == "deleted while the job runs":
            gone(win)
            release.set()
            time.sleep(0.3)
        elif case == "deleted with the answer queued":
            release.set()
            time.sleep(0.3)                              # the answer is posted to the main thread now
            gone(win)
        else:
            win.close()
            release.set()
            time.sleep(0.3)
        pump()
        t.eq((called, errors), ([], []), "%s, %s: the callback does not run and nothing raises" % (which, case))
        if case == "window closed":
            t.ok(not sip.isdeleted(page), "%s: the closed window's page is still there (only hidden)" % which)
            win.show()
            pump(0.1)
            page.worker.run(lambda: "again", lambda res: called.append(res))
            pump()
            t.eq(called, ["again"], "%s: shown again, the page takes answers again" % which)
            gone(win)
            pump(0.1)

# a normal answer still arrives (the page and its window there)
app, win = appmod.build()
win.show()
pump(0.2)
got = []
win.presets_page.worker.run(lambda: 42, got.append)
pump()
t.eq(got, [42], "an answer for a page that is there arrives on the main thread")
testing.qt_exit(t)
