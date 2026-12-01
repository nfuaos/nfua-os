"""Power Options reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in the
sandbox's ~/.config/nfua/power/windows.json): the first open lies inside the work area; moved and
resized, closed and opened again it comes back at the same rectangle; a stored place off every
screen comes back inside the work area. Hidden screen with the stand-in logind / daemon (common.py)."""
import json
import os

import common as c
from common import wait

t = c.Checks("place")
try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    d = c.daemon()
    import ui
    from PyQt6.QtGui import QGuiApplication
    from nfua_common import config
    app = ui.make_app()
    f = ui.follow_theme(app)
    PATH = config.path("nfua/power", "windows.json")
    t.ok(PATH.startswith(os.environ["HOME"]), "the place file is in the sandbox HOME", PATH)

    def pump(n=40):
        for _ in range(n):
            app.processEvents()
            wait(lambda: False, 0.01)

    def rect(w):
        return (w.x(), w.y(), w.width(), w.height())

    def inside(w):
        a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        fr = w.frameGeometry()
        return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1

    w = ui.open_window("plans", f)
    w.show()
    pump()
    t.ok(inside(w), "first open: inside the work area", rect(w))
    w.resize(w.width() + 40, w.height() + 30)
    w.move(w.x() + 120, w.y() + 60)
    pump()
    want = rect(w)
    w.close()
    pump()
    saved = json.load(open(PATH)).get("main", {})
    t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
    w2 = ui.open_window("plans", f)
    w2.show()
    pump()
    t.eq(rect(w2), want, "opened again: the same place and size")
    w2.close()
    pump()
    with open(PATH, "w") as fh:
        json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
    w3 = ui.open_window("plans", f)
    w3.show()
    pump()
    t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
    w3.close()
    pump()
finally:
    c.stop_all()
t.finish()
