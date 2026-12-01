"""Wave B2 X5: Power Options (every page, desktop and laptop forms) and the shut-down notice fit a
1366x768 screen at 100 % (40 px taskbar taken off: work area 1366x728). Private hidden 1366x768
screen (nfua_hidden --screen 1366x768); stand-in logind / daemon only, never the live handler."""
import time

import common as c

from PyQt6.QtTest import QTest

t = c.Checks("fit")
WORK_W, WORK_H = 1366, 728
try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    d = c.daemon()
    import countdown
    import ui
    from PyQt6.QtWidgets import QApplication
    app = ui.make_app()
    f = ui.follow_theme(app)

    def pump(n=8):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.01)

    def fits(w, name):
        pump()
        fg = w.frameGeometry()
        mh = w.minimumSizeHint()
        t.ok(fg.width() <= WORK_W and fg.height() <= WORK_H, "%s fits 1366x768 (%dx%d)" % (name, fg.width(), fg.height()))
        t.ok(mh.width() <= WORK_W and mh.height() <= WORK_H,
             "%s: its smallest size fits too (%dx%d)" % (name, mh.width(), mh.height()))

    scr = QApplication.primaryScreen().geometry()
    t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366x768")
    win = ui.PowerOptions("plans", follow=f)
    win.show()
    QTest.qWaitForWindowExposed(win)
    for page in ("plans", "edit", "buttons"):
        win.navigate(page)
        fits(win, "Power Options, page %s" % page)
    import power
    keep = power.is_laptop
    power.is_laptop = lambda *_a, **_k: True   # the laptop form: two columns, battery saver rows
    try:
        for page in ("edit", "buttons"):
            win.navigate(page)
            t.ok(win.laptop, "laptop form drawn (%s)" % page)
            fits(win, "Power Options (laptop form), page %s" % page)
    finally:
        power.is_laptop = keep
    win.close()
    w = countdown.Countdown(30)
    w.show()
    QTest.qWaitForWindowExposed(w)
    fits(w, "shut-down notice")
    w.cancel()
finally:
    c.stop_all()
t.finish()
