"""The Power Options window, driven in-process on the hidden screen, plus the single instance."""
import json
import os
import subprocess
import time

import common as c
from common import wait

import power
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest

t = c.Checks("ui")
try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    d = c.daemon()
    import ui
    app = ui.make_app()
    f = ui.follow_theme(app)
    win = ui.PowerOptions("plans", follow=f)
    win.resize(940, 640)
    win.show()
    QTest.qWaitForWindowExposed(win)

    def pump(n=5):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.01)

    def click(w):
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(min(5, w.width() - 1), w.height() // 2))
        pump()

    st = win.state()
    t.eq(st["title"], "Power Options", "title")
    t.eq(st["crumbs"], ["Control Panel", "Hardware and Sound", "Power Options"], "address crumbs")
    t.eq(st["plans"]["balanced"], {"checked": True, "enabled": True}, "Balanced checked")
    t.eq(st["plans"]["power-saver"], {"checked": False, "enabled": True}, "Power saver offered")
    t.ok("performance" not in st["plans"], "High performance hidden until 'Show additional plans'")
    win._toggle_extra()
    pump()
    t.eq(win.state()["plans"].get("performance"), {"checked": False, "enabled": False}, "High performance: not offered, disabled")

    # choose a plan: applied at once
    click(win.plan_radios["power-saver"])
    t.ok(wait(lambda: json.loads(c.cli("--plan")[1])["active"] == "power-saver", 3), "radio Power saver -> plan set")
    t.eq(win.state()["plans"]["power-saver"]["checked"], True, "radio stays on Power saver")
    click(win.plan_radios["balanced"])
    t.ok(wait(lambda: json.loads(c.cli("--plan")[1])["active"] == "balanced", 3), "back to Balanced")

    # Change plan settings -> Edit Plan Settings
    win.edit_plan("balanced")
    pump()
    st = win.state()
    t.eq((st["page"], st["title"], st["crumbs"][-1]), ("edit", "Edit Plan Settings", "Edit Plan Settings"), "edit page")
    t.eq((st["display"], st["sleep"], st["method"], st["sleep_enabled"]), (10, 30, "dpms", True), "defaults 10 / 30, DPMS")
    t.eq(win.display_combo.itemText(win.display_combo.count() - 1), "Never", "Never is the last choice (classic order)")
    t.eq(win.display_combo.itemText(0), "1 minute", "first choice 1 minute")
    win.display_combo.setCurrentIndex(win.display_combo.findData(20))
    win.sleep_combo.setCurrentIndex(win.sleep_combo.findData(45))
    click(win.save_btn)
    t.eq(win.state()["page"], "plans", "Save changes returns to the plans")
    s = c.status()["settings"]
    t.eq((s["display_off"], s["sleep_after"]), (20, 45), "saved through the running handler")
    t.eq(c.status()["presentation_mode"], False, "handler applied it (presentation mode off)")
    win.navigate("edit")
    pump()
    t.eq((win.state()["display"], win.state()["sleep"]), (20, 45), "edit page shows the saved times")
    win.restore_defaults()
    win.display_combo.setCurrentIndex(win.display_combo.findData(5))
    click(win.cancel_btn)
    t.eq(c.status()["settings"]["display_off"], 20, "Cancel saves nothing")
    win.navigate("edit")
    pump()
    win.restore_defaults()
    click(win.save_btn)
    s = c.status()["settings"]
    t.eq((s["display_off"], s["sleep_after"], s["display_method"]), (10, 30, "dpms"), "Restore defaults + Save")
    # Wave B2: custom minutes from the command line are shown and kept (the combo fell back to "1 minute"
    # and Save changes wrote 1 over them)
    rc, _o, err = c.cli("--set", "display_off=7", "sleep_after=90")
    t.eq(rc, 0, "--set display_off=7 sleep_after=90", err)
    t.ok(wait(lambda: c.status()["settings"]["display_off"] == 7, 3), "custom minutes stored")
    win.refresh()
    win.navigate("edit")
    pump()
    t.eq((win.display_combo.currentData(), win.display_combo.currentText()), (7, "7 minutes"),
         "edit page: the custom 7 minutes are the current choice")
    t.eq((win.sleep_combo.currentData(), win.sleep_combo.currentText()), (90, "1 hour 30 minutes"),
         "edit page: 90 minutes read as 1 hour 30 minutes")
    vals = [win.display_combo.itemData(i) for i in range(win.display_combo.count())]
    t.ok(vals.index(7) == vals.index(5) + 1 and vals[-1] == 0, "the custom time sits in order, Never stays last", vals)
    click(win.save_btn)
    s = c.status()["settings"]
    t.eq((s["display_off"], s["sleep_after"]), (7, 90), "Save changes keeps the custom minutes")
    t.eq((power.time_text(90), power.time_text(61), power.time_text(120), power.time_text(1)),
         ("1 hour 30 minutes", "1 hour 1 minute", "2 hours", "1 minute"), "time_text of odd minutes")
    t.eq(ui.amp("Not saved: a & b"), "Not saved: a && b", "dynamic label text: & doubled")
    win.navigate("edit")
    pump()
    win.restore_defaults()
    click(win.save_btn)

    # Choose what the power buttons do
    win.navigate("buttons")
    pump()
    st = win.state()
    t.eq((st["title"], st["crumbs"][-1]), ("System Settings", "System Settings"), "buttons page")
    t.eq(st["choices"], ["nothing", "sleep", "shutdown", "display_off", "ask"], "choices: no Hibernate (CanHibernate na)")
    t.eq((st["power"], st["sleepkey"]), ("ask", "nothing"), "today's behaviour shown")
    t.ok("Power Options handles the power button" in st["handler_text"], "says who handles the button", st["handler_text"])
    win.power_combo.setCurrentIndex(win.power_combo.findData("shutdown"))
    click(win.save_btn)
    t.eq(c.status()["settings"]["button"], "shutdown", "button action saved")
    c.cli("--set", "button=ask")

    # Password protection on wakeup (read by the lock screen before every sleep; audit H-01)
    win.navigate("buttons")
    pump()
    st = win.state()
    t.eq(st["wakeup_choices"], ["Require a password (recommended)", "Don't require a password"],
         "buttons page: Password protection on wakeup, two choices")
    t.eq(st["wakeup_password"], True, "Require a password is the default")
    click(win.pw_radios[False])
    click(win.save_btn)
    t.eq(c.status()["settings"]["wakeup_password"], False, "Don't require a password saved through the handler")
    from nfua_common import paths as _paths
    t.eq(os.path.realpath(power.CFG), os.path.realpath(os.path.join(_paths.config_dir("power"), "config.json")),
         "stored in ~/.config/nfua/power/config.json (where the lock screen reads it)")
    t.eq(json.load(open(power.CFG)).get("wakeup_password"), False, "the file holds wakeup_password=false")
    win.navigate("buttons")
    pump()
    t.eq(win.state()["wakeup_password"], False, "the page shows the saved choice")
    click(win.pw_radios[True])
    click(win.save_btn)
    t.eq(power.settings()["wakeup_password"], True, "Require a password saved again")
    rc, out = c.cli("--set", "wakeup_password=off")[:2]
    t.eq((rc, power.settings()["wakeup_password"]), (0, False), "--set wakeup_password=off")
    t.eq(c.cli("--set", "wakeup_password=maybe")[0], 1, "--set wakeup_password=maybe refused (exit 1)")
    c.cli("--set", "wakeup_password=on")

    # navigation
    win.history, win.pos = [], -1
    win.navigate("plans")
    win.navigate("buttons")
    win.navigate("edit")
    win.go_back()
    t.eq(win.page, "buttons", "Back")
    win.go_forward()
    t.eq(win.page, "edit", "Forward")
    win.go_up()
    t.eq(win.page, "plans", "Up from a sub-page = Power Options")
    win.started.clear()
    win.go_up()
    t.eq(win.started[-1], ["nfua-settings", "--control", "hardware"], "Up from Power Options = Hardware and Sound")
    t.ok(wait(lambda: "nfua-settings --control hardware" in c.calls(), 2), "Control Panel started (stand-in)")

    # theme switch (View > Theme)
    from PyQt6.QtGui import QColor

    def glyph_painted():
        gs = [g for g in win.findChildren(ui.Glyph) if g.isVisible() and g.isEnabled()]
        if not gs:
            return None
        g = gs[0]
        img = g.grab().toImage()
        want = QColor(ui.K.get(g.role, "#ffffff")).rgb() & 0xffffff
        return any((img.pixel(x, y) & 0xffffff) == want for x in range(img.width()) for y in range(img.height()))
    win.set_theme("light")
    pump()
    t.eq((ui.MODE[0], power.settings()["theme"]), ("light", "light"), "View > Theme > Light")
    t.ok(glyph_painted() is not False, "light: the glyphs repaint in the light colour (no stale dark glyph)")
    win.set_theme("dark")
    pump()
    t.eq(ui.MODE[0], "dark", "View > Theme > Dark")
    t.ok(glyph_painted() is not False, "dark: the glyphs repaint in the dark colour")
    win.set_theme("follow")

    # handler gone: the page warns
    c.stop(d)
    win.navigate("buttons")
    pump()
    t.ok("switches the PC off at once" in win.state()["handler_text"], "no holder: the page warns")
    # a save without the handler goes to the file
    win.power_combo.setCurrentIndex(win.power_combo.findData("nothing"))
    click(win.save_btn)
    t.eq(power.settings()["button"], "nothing", "saved to the file while the handler is stopped")
    c.cli("--set", "button=ask")
    win.close()

    # CanSuspend = no: no Sleep anywhere
    for p in list(c.procs):
        c.stop(p)
    c.procs.clear()
    c.logind("--can-suspend", "no")
    power._can.clear()
    win = ui.PowerOptions("buttons", follow=f)
    win.show()
    pump()
    t.ok("sleep" not in win.state()["choices"], "CanSuspend no: no Sleep choice")
    win.navigate("edit")
    pump()
    t.eq(win.state()["sleep_enabled"], False, "CanSuspend no: sleep time disabled")
    rc, out, err = c.cli("--set", "sleep_after=10")
    t.eq(rc, 1, "CanSuspend no: --set sleep_after refused")
    win.close()

    # the program: single instance, powercfg.cpl
    env = dict(os.environ)
    p1 = subprocess.Popen(c.RUN + ["powercfg.cpl"], env=env, stderr=subprocess.DEVNULL)
    c.procs.append(p1)
    from nfua_common import instance
    t.ok(wait(lambda: instance.ask(ui.UI_SOCK, "STATE", timeout=0.5), 10), "powercfg.cpl opens the window")
    r = subprocess.run(c.RUN + ["--page", "buttons"], env=env, timeout=10)
    t.eq(r.returncode, 0, "second start hands over")
    t.eq(p1.poll(), None, "first copy still running")
    t.eq(json.loads(instance.ask(ui.UI_SOCK, "STATE"))["page"], "buttons", "second start's page shown in the first window")
    rc, out, err = c.cli("--page", "nonsense")
    t.eq(rc, 2, "--page bad name: exit 2")
    instance.ask(ui.UI_SOCK, "QUIT")
    t.ok(wait(lambda: p1.poll() is not None, 5), "QUIT closes it")
    t.eq(c.read(os.path.join(c.W, "power-calls")), "", "no real power command was called")
finally:
    c.stop_all()
t.finish()
