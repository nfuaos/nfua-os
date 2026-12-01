"""The window on a stand-in UPower: a desktop shows no lid / battery rows; a laptop gets the
On battery / Plugged in columns, the lid row and battery saver, and saves them all."""
import json
import os
import time

import common as c
from common import wait

import power
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest

t = c.Checks("ui-laptop")
try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    up = c.upower()                                     # a desktop: UPower without lid or battery
    d = c.daemon()
    import ui
    app = ui.make_app()
    f = ui.follow_theme(app)

    def pump(n=5):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.01)

    def click(w):
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(min(5, w.width() - 1), w.height() // 2))
        pump()

    def side_links(win):
        return [w.text() for w in win.side.findChildren(ui.Link)]

    # ---- desktop
    win = ui.PowerOptions("plans", follow=f)
    win.resize(940, 640)
    win.show()
    QTest.qWaitForWindowExposed(win)
    t.eq(win.state()["laptop"], False, "desktop: no laptop layout")
    t.ok("Choose what closing the lid does" not in side_links(win), "desktop: no lid link in the side bar")
    win.navigate("buttons")
    pump()
    st = win.state()
    t.eq(st["rows"], ["When I press the power button:", "When I press the sleep button:"], "desktop: no lid row", st["rows"])
    t.ok("lid" not in st and "power_battery" not in st, "desktop: no battery column")
    win.navigate("edit")
    pump()
    st = win.state()
    t.eq(st["rows"], ["Turn off the display:", "Put the computer to sleep:", "Turn the display off by:"],
         "desktop: no battery saver row", st["rows"])
    t.ok("saver" not in st and "display_battery" not in st, "desktop: no On battery column")
    t.ok("ac_battery_auto_profile" not in st, "M-123 #5: desktop hides AC/Battery auto-profile toggle")
    win.close()
    c.stop(d)
    c.stop(up)

    # ---- laptop on battery, 73 %
    up = c.upower("--laptop", "--on-battery", "--percent", "73")
    d = c.daemon()
    win = ui.PowerOptions("plans", follow=f)
    win.resize(940, 640)
    win.show()
    QTest.qWaitForWindowExposed(win)
    t.eq(win.state()["laptop"], True, "laptop layout")
    t.ok("Choose what closing the lid does" in side_links(win), "side bar: Choose what closing the lid does")
    win.navigate("buttons")
    pump()
    st = win.state()
    t.eq(st["rows"], ["When I press the power button:", "When I press the sleep button:", "When I close the lid:"],
         "buttons page: three rows with the lid", st["rows"])
    t.eq((st["lid"], st["lid_battery"], st["power"], st["power_battery"]), ("sleep", "sleep", "ask", "ask"),
         "defaults shown in both columns")
    t.eq(st["lid_choices"], ["nothing", "sleep", "shutdown", "display_off"],
         "lid choices: Do nothing / Sleep / Shut down / Turn off the display (no Hibernate here, no Ask)")
    heads = [w.text() for w in win.scroll.widget().findChildren(ui.QLabel)]
    t.ok("On battery" in heads and "Plugged in" in heads, "column heads On battery / Plugged in")
    win.lid_combo_b.setCurrentIndex(win.lid_combo_b.findData("nothing"))
    win.lid_combo.setCurrentIndex(win.lid_combo.findData("display_off"))
    win.power_combo_b.setCurrentIndex(win.power_combo_b.findData("shutdown"))
    click(win.save_btn)
    s = c.status()["settings"]
    t.eq((s["lid_battery"], s["lid"], s["button_battery"], s["button"]), ("nothing", "display_off", "shutdown", "ask"),
         "buttons + lid saved through the handler")
    win.navigate("buttons")
    pump()
    st = win.state()
    t.eq((st["lid_battery"], st["lid"], st["power_battery"]), ("nothing", "display_off", "shutdown"), "shown again after save")

    win.navigate("edit")
    pump()
    st = win.state()
    t.eq(st["rows"], ["Turn off the display:", "Put the computer to sleep:", "Turn the display off by:",
                      "Turn battery saver on automatically at:"], "edit page: battery saver row", st["rows"])
    t.eq((st["display_battery"], st["sleep_battery"], st["display"], st["sleep"], st["saver"]), (5, 15, 10, 30, 20),
         "battery defaults 5 / 15 min, plugged in 10 / 30 min, saver 20 %")
    t.ok("Battery now: 73% (discharging)" in st["saver_text"], "battery level shown", st["saver_text"])
    t.eq(st["saver_enabled"], True, "saver choosable (Power saver offered)")
    t.eq(win.saver_combo.itemText(win.saver_combo.count() - 1), "Never", "saver: Never is the last choice")
    win.display_combo_b.setCurrentIndex(win.display_combo_b.findData(3))
    win.sleep_combo_b.setCurrentIndex(win.sleep_combo_b.findData(10))
    win.display_combo.setCurrentIndex(win.display_combo.findData(20))
    win.saver_combo.setCurrentIndex(win.saver_combo.findData(30))
    click(win.save_btn)
    s = c.status()["settings"]
    t.eq((s["display_off_battery"], s["sleep_after_battery"], s["display_off"], s["saver_threshold"]), (3, 10, 20, 30),
         "times per source + saver saved")
    t.eq(s["ac_battery_auto_profile"], False, "M-123 #5: default False on laptop")
    win.navigate("edit")
    pump()
    win.auto_profile_check.setChecked(True)
    click(win.save_btn)
    t.eq(c.status()["settings"]["ac_battery_auto_profile"], True, "M-123 #5: checkbox saves True")
    win.edit_plan("balanced")
    pump()
    win.restore_defaults()
    click(win.save_btn)
    s = c.status()["settings"]
    t.eq((s["display_off_battery"], s["sleep_after_battery"], s["display_off"], s["sleep_after"], s["saver_threshold"],
          s["ac_battery_auto_profile"]), (5, 15, 10, 30, 20, False), "Restore defaults + Save")
    # AUD-08: hide battery saver row when power-profiles-daemon is absent
    saved_ppctl = os.environ.get("NFUA_POWER_PPCTL")
    os.environ["NFUA_POWER_PPCTL"] = "/nonexistent/powerprofilesctl"
    try:
        win.refresh()
        win.navigate("edit")
        pump()
        st_noppd = win.state()
        t.ok("saver" not in st_noppd and "Turn battery saver on automatically at:" not in st_noppd["rows"],
             "AUD-08: battery saver row hidden when power-profiles-daemon is absent", st_noppd)
        click(win.save_btn)
        t.eq(getattr(win, "last_save", (False,))[0], True, "AUD-08: save succeeds when battery saver hidden")
    finally:
        if saved_ppctl is None:
            os.environ.pop("NFUA_POWER_PPCTL", None)
        else:
            os.environ["NFUA_POWER_PPCTL"] = saved_ppctl
    win.close()

    # ---- CanSuspend no on a laptop: no Sleep for the lid, sleep times disabled and kept
    c.stop(d)
    for p in list(c.procs):
        c.stop(p)
    c.procs.clear()
    c.logind("--can-suspend", "no")
    power._can.clear()
    up = c.upower("--laptop", "--percent", "50")
    win = ui.PowerOptions("buttons", follow=f)
    win.show()
    pump()
    t.ok("sleep" not in win.state()["lid_choices"], "CanSuspend no: no Sleep for the lid")
    win.navigate("edit")
    pump()
    t.eq((win.sleep_combo_b.isEnabled(), win.sleep_combo.isEnabled()), (False, False), "CanSuspend no: both sleep times disabled")
    click(win.save_btn)
    t.eq(getattr(win, "last_save", (False,))[0], True, "save works with sleep disabled (sleep times left alone)", getattr(win, "last_save", None))
    win.close()
    t.eq(c.read(os.path.join(c.W, "power-calls")), "", "no real power command was called")
finally:
    c.stop_all()
t.finish()
