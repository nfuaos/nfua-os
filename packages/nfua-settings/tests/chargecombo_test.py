#!/usr/bin/env python3
"""System > Battery > Charge limit: picking a value in the combo while the page is asked to rebuild itself
(Real-Hardware Polish item 5, 2026-11-26). Live on a laptop, right after the helper set 100 -> 80, Settings died
with SIGSEGV in QComboBox::textActivated: the write waits for polkit in a nested event loop
(chargelimit._call_waiting), the window's refresh queued meanwhile (it is activated again when the password prompt
closes) ran inside that loop and replaced the page, and Qt then delivered textActivated to the deleted combo.

The combo is driven for real on a private screen: its popup opens, the 80 % row is chosen with Return on the popup's
list (QComboBoxPrivateContainer::itemSelected -> activated -> textActivated), the stand-in helper on a private bus
with a fake root and a stand-in polkit says yes, and a refresh is queued just before the helper is called (what the
re-activation does). Each case runs in a child process (core limit 1 byte) so a crash is a failed check, not a lost
run. The old code crashes here (or loses the page); the fixed code keeps the combo alive until its signal ends and
rebuilds the page right after.

    tests/chargecombo_test.py        (tests/all.sh: hidden chargecombo)
"""
import json
import os
import resource
import signal
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402


def child(case):
    import chargefix
    R = os.path.join(W, "chargeroot-" + case)
    chargefix.world(R, kind="standard", value=100)
    bus = chargefix.start(R)
    out = {"case": case}
    try:
        os.environ["NFUA_SETTINGS_CHARGE_BUS"] = bus.address
        os.environ["NFUA_SETTINGS_ROOT"] = R
        bus.polkit("yes")
        import chargelimit
        import pages
        from PyQt6 import sip
        from PyQt6.QtCore import Qt, QTimer
        from PyQt6.QtTest import QTest
        import app as appmod
        qapp = appmod.make_app()  # noqa: F841
        win = appmod.SettingsWindow(pages.registry())
        win.resize(1130, 1000)
        win.show()
        QTest.qWaitForWindowExposed(win)
        win.open_page("batterysaver")
        QTest.qWait(200)
        row = win.widget_for("battery.charge-limit")
        out["row"] = row is not None and row.control is not None
        if not out["row"]:
            print("RESULT " + json.dumps(out), flush=True)
            return 0
        combo = row.control
        shows = []
        orig_show = win._show_page

        def show(*a, **k):
            shows.append(getattr(win, "_writes", None))
            return orig_show(*a, **k)
        win._show_page = show
        changed = []
        win.changed.connect(lambda key, ok: changed.append([key, ok]))
        orig_conn = chargelimit._conn
        asked = []

        def conn():
            if not asked:                       # the first look at the bus = the write has started: the window is
                asked.append(1)                 # asked to refresh (as after the password prompt closes)
                if case == "refresh":
                    QTimer.singleShot(0, win.refresh)
                elif case == "navigate":
                    QTimer.singleShot(0, lambda: win.open_page("batterysaver", remember=False))
            return orig_conn()
        chargelimit._conn = conn
        combo.showPopup()
        QTest.qWait(250)
        view = combo.view()
        out["popup"] = view.isVisible()
        i = combo.findData(80)
        view.setCurrentIndex(view.model().index(i, 0))
        QTest.keyClick(view, Qt.Key.Key_Return)          # the popup list: itemSelected -> activated -> textActivated
        QTest.qWait(800)
        out["end_file"] = chargefix.read(chargefix.end_file(R))
        out["old_row_deleted"] = sip.isdeleted(row)
        new = win.widget_for("battery.charge-limit")
        out["new_row"] = new is not None and new is not row and new.control is not None
        out["shows_value"] = new.control.currentData() if out["new_row"] else None
        out["shows"] = list(shows)
        out["changed"] = changed
        out["writes_left"] = getattr(win, "_writes", None)
        # a page asked for while a write runs waits for it (writing() itself, no helper)
        if hasattr(win, "writing"):
            cur = win.widget_for("battery.charge-limit")
            with win.writing():
                win.open_page("batterysaver", remember=False)
                out["kept_during_write"] = win.widget_for("battery.charge-limit") is cur and not sip.isdeleted(cur)
            QTest.qWait(200)
            out["rebuilt_after_write"] = sip.isdeleted(cur) and win.widget_for("battery.charge-limit") is not None
            with win.writing():
                win.refresh()
                win.go_home()
            QTest.qWait(200)
            out["home_wins"] = win.current is None
        win.close()
        print("RESULT " + json.dumps(out), flush=True)
        return 0
    finally:
        bus.stop()


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--child":
        return child(sys.argv[2])
    fails = checks = 0

    def check(name, cond, extra=""):
        nonlocal fails, checks
        checks += 1
        if not cond:
            fails += 1
            print("FAIL", name, extra)

    def core_1_byte():
        resource.setrlimit(resource.RLIMIT_CORE, (1, 1))       # a crash never reaches the journal

    for case in ("refresh", "navigate"):
        # its own session: when the child dies its stand-in bus and helper (which hold its output) go with it
        log = os.path.join(W, "chargecombo-%s.log" % case)
        with open(log, "w") as f:
            p = subprocess.Popen([sys.executable, os.path.realpath(__file__), "--child", case], stdout=f,
                                 stderr=subprocess.STDOUT, preexec_fn=core_1_byte, start_new_session=True)
            try:
                rc = p.wait(90)
            except subprocess.TimeoutExpired:
                rc = "hung"
            try:
                os.killpg(p.pid, signal.SIGKILL)               # this child's own session only
            except OSError:
                pass
            p.wait()
        text = open(log).read()
        line = next((ln for ln in text.splitlines() if ln.startswith("RESULT ")), None)
        r = json.loads(line[7:]) if line else {}
        check("%s: Settings survives choosing 80 %% while the page is asked to rebuild (exit %s%s)"
              % (case, rc, " = SIGSEGV" if rc == -signal.SIGSEGV else ""), rc == 0 and line is not None, text[-600:])
        check("%s: the Battery page has the Charge limit combo, its popup opened" % case,
              r.get("row") and r.get("popup"), r)
        check("%s: the stand-in helper wrote 80 to the fake battery" % case, r.get("end_file") == "80", r.get("end_file"))
        check("%s: the write reported success" % case, r.get("changed") == [["battery.charge-limit", True]], r.get("changed"))
        check("%s: the rebuild waited for the write and then ran (asked during it, done after it)" % case,
              r.get("shows") == [1, 0] and r.get("writes_left") == 0, r.get("shows"))
        check("%s: the page was rebuilt: a new row, showing 80 %%" % case,
              r.get("old_row_deleted") is True and r.get("new_row") and r.get("shows_value") == 80, r)
        check("%s: a page asked for inside writing() waits, then is built" % case,
              r.get("kept_during_write") is True and r.get("rebuilt_after_write") is True, r)
        check("%s: home asked for after a put-off rebuild wins" % case, r.get("home_wins") is True, r)
    print("chargecombo: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
    return 1 if fails else 0


if __name__ == "__main__":
    testing.qt_exit(main())
