"""What a laptop / a distro install needs beyond this PC (audit 2026-11-19): no local override
programs (built-in countdown + logind PowerOff, DPMS display off), the lid while docked (logind's
HandleLidSwitchDocked), low / critical battery notifications, the brightness keys on a laptop."""
import os
import time

import common as c
from common import calls, clear_calls, cli, key, up_set, wait

import power
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest

t = c.Checks("portability")
NOOV = {"NFUA_POWER_NO_OVERRIDES": "1", "NFUA_POWER_COUNTDOWN": "1"}


def logind_since(n):
    return c.read(c.LOGIND)[n:]


try:
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")
    up = c.upower("--laptop", "--percent", "80")

    # ---- a distro install: neither shutdown-countdown nor screen-off-keyonly
    d = c.daemon(env=NOOV)
    st = c.status()
    t.eq(st["display_method_in_force"], "dpms", "no override: display off by DPMS")
    cli("--set", "display_method=brightness", "button=shutdown")
    t.eq(c.status()["display_method_in_force"], "dpms", "brightness chosen but not installed: still DPMS")
    time.sleep(1.1)
    n = len(c.read(c.LOGIND))
    clear_calls()
    key("XF86PowerOff")
    t.ok(wait(lambda: "PowerOff (False,)" in logind_since(n), 8),
         "Shut down without the override: built-in countdown (1 s here) -> stand-in logind PowerOff", logind_since(n))
    t.ok("shutdown-countdown " not in calls(), "the override was not used")
    t.ok("built-in countdown" in (c.status()["presses"][-1]["detail"]), "press logged as the built-in countdown")
    cli("--set", "button=display_off")
    time.sleep(1.1)
    clear_calls()
    key("XF86PowerOff")
    t.ok(wait(lambda: "xset dpms force off" in calls(), 3), "display off without the override: DPMS", calls())
    t.ok("screen-off-keyonly " not in calls(), "screen-off-keyonly not called")
    cli("--set", "button=ask", "display_method=dpms")

    # ---- the lid while docked (logind's Docked + HandleLidSwitchDocked)
    docked = os.path.join(c.W, "docked")
    open(docked, "w").close()
    cli("--set", "lid=sleep")
    n = len(c.read(c.LOGIND))
    up_set("manager", LidIsClosed=True)
    ev = wait(lambda: (c.status()["lid_events"] or [None])[-1], 3)
    time.sleep(0.4)
    t.eq((ev and ev["action"], "Suspend" in logind_since(n)), ("nothing (docked)", False),
         "docked + HandleLidSwitchDocked=ignore: the lid does nothing", ev)
    up_set("manager", LidIsClosed=False)
    with open(os.path.join(c.W, "lid-docked-rule"), "w") as f:
        f.write("suspend")
    wait(lambda: c.status()["lid_events"][-1]["lid"] == "opened", 2)
    n = len(c.read(c.LOGIND))
    up_set("manager", LidIsClosed=True)
    t.ok(wait(lambda: "Suspend (False,)" in logind_since(n), 3), "docked + rule suspend: Sleep")
    up_set("manager", LidIsClosed=False)
    os.unlink(docked)
    os.unlink(os.path.join(c.W, "lid-docked-rule"))
    wait(lambda: c.status()["lid_events"][-1]["lid"] == "opened", 2)
    n = len(c.read(c.LOGIND))
    up_set("manager", LidIsClosed=True)
    t.ok(wait(lambda: "Suspend (False,)" in logind_since(n), 3), "undocked: the user's lid action again")
    up_set("manager", LidIsClosed=False)

    # ---- low / critical battery notifications
    clear_calls()
    up_set("display", WarningLevel=3, Percentage=9.0)        # plugged in: no warning
    time.sleep(0.5)
    t.eq([x for x in calls() if x.startswith("notify-send")], [], "plugged in: no low-battery warning")
    up_set("display", WarningLevel=2, Percentage=12.0)
    up_set("manager", OnBattery=True)
    wait(lambda: c.status()["power_source"] == "battery", 2)
    clear_calls()
    up_set("display", WarningLevel=3, Percentage=9.0)
    t.ok(wait(lambda: any(x.startswith("notify-send") and "Battery low: 9 % left" in x for x in calls()), 3),
         "low: notification", calls())
    up_set("display", Percentage=8.0)
    time.sleep(0.4)
    t.eq(sum("Battery low" in x for x in calls()), 1, "low: once, not on every percent")
    up_set("display", WarningLevel=4, Percentage=4.0)
    t.ok(wait(lambda: any("-u critical" in x and "Battery very low" in x for x in calls()), 3),
         "critical: urgent notification", calls())
    up_set("display", WarningLevel=5, Percentage=2.0)
    time.sleep(0.4)
    t.eq(sum("Battery very low" in x for x in calls()), 1, "critical then action: one notice (UPower does the action)")
    t.eq(c.status()["battery_warnings"], ["low", "critical"], "--status battery_warnings")
    up_set("manager", OnBattery=False)
    up_set("display", WarningLevel=1, Percentage=50.0)
    wait(lambda: c.status()["power_source"] == "plugged in", 2)

    # ---- brightness keys on a laptop -> nfua-osd
    st = c.status()
    t.eq(st["brightness_keys"], {"brightness-up": "grabbed", "brightness-down": "grabbed"},
         "laptop: brightness keys taken", st["brightness_keys"])
    clear_calls()
    key("XF86MonBrightnessUp")
    t.ok(wait(lambda: "nfua-osd brightness up" in calls(), 3), "XF86MonBrightnessUp -> nfua-osd brightness up", calls())
    key("XF86MonBrightnessDown")
    t.ok(wait(lambda: "nfua-osd brightness down" in calls(), 3), "XF86MonBrightnessDown -> nfua-osd brightness down")
    key("XF86MonBrightnessUp")
    t.ok(wait(lambda: calls().count("nfua-osd brightness up") == 2, 3), "every press steps (no bounce guard)")
    clear_calls()
    key("a")
    time.sleep(0.4)
    t.eq(calls(), [], "ordinary keys still ignored")
    # another program already grabs them: told, nothing breaks
    c.stop(d)
    import xlib
    other = xlib.Display()
    t.eq(other.grab_brightness(), {"brightness-up": "grabbed", "brightness-down": "grabbed"}, "a stand-in other program grabs them")
    d = c.daemon(env=NOOV)
    t.eq(c.status()["brightness_keys"], {"brightness-up": "taken", "brightness-down": "taken"}, "handler: 'taken', keeps running")
    other.close()
    c.stop(d)

    # ---- a desktop: the brightness keys are left alone
    c.stop(up)
    up = c.upower()
    d = c.daemon(env=NOOV)
    t.eq(c.status()["brightness_keys"], {}, "desktop: brightness keys not taken")
    clear_calls()
    key("XF86MonBrightnessUp")
    time.sleep(0.5)
    t.ok("nfua-osd brightness up" not in calls(), "desktop: no nfua-osd call")
    c.stop(d)

    # ---- the countdown window itself
    import countdown
    from PyQt6.QtWidgets import QApplication
    import ui
    app = ui.make_app()
    ui.follow_theme(app)

    def pump(n=5):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.01)
    n = len(c.read(c.LOGIND))
    w = countdown.Countdown(30)
    w.show()
    QTest.qWaitForWindowExposed(w)
    t.eq(w.text.text(), "Shutting down in 30 seconds", "countdown text")
    t.ok(w.cancel_btn.isDefault() and not w.now_btn.isDefault(), "Cancel is the default button (Enter never powers off)")
    QTest.mouseClick(w.cancel_btn, Qt.MouseButton.LeftButton, pos=QPoint(5, w.cancel_btn.height() // 2))
    pump()
    t.eq((w.result, "PowerOff" in logind_since(n)), ("cancelled", False), "Cancel: no PowerOff")
    w = countdown.Countdown(30)
    w.show()
    pump()
    QTest.keyClick(w, Qt.Key.Key_Escape)
    pump()
    t.eq(w.result, "cancelled", "Escape cancels")
    w = countdown.Countdown(30)
    w.show()
    QTest.qWaitForWindowExposed(w)
    pump()
    t.ok(w.cancel_btn.hasFocus(), "the focus starts on Cancel (it sat on Shut down now)")
    QTest.keyClick(QApplication.focusWidget() or w, Qt.Key.Key_Return)
    pump()
    t.eq((w.result, "PowerOff" in logind_since(n)), ("cancelled", False), "Enter cancels (it did nothing)")
    w = countdown.Countdown(30)
    w.show()
    pump()
    QTest.keyClick(w, Qt.Key.Key_Enter)
    pump()
    t.eq(w.result, "cancelled", "keypad Enter cancels too")
    w = countdown.Countdown(30)
    w.show()
    pump()
    QTest.mouseClick(w.now_btn, Qt.MouseButton.LeftButton, pos=QPoint(5, w.now_btn.height() // 2))
    pump()
    t.ok(w.result == "poweroff" and wait(lambda: "PowerOff (False,)" in logind_since(n), 2), "Shut down now: PowerOff")
    w = countdown.Countdown(2)
    w.show()
    n = len(c.read(c.LOGIND))
    end = time.monotonic() + 4
    while w.result is None and time.monotonic() < end:
        pump()
    t.eq(w.result, "poweroff", "the countdown runs out: PowerOff")

    # ---- the window: no override -> no "Turn the display off by" row
    os.environ["NFUA_POWER_NO_OVERRIDES"] = "1"
    win = ui.PowerOptions("edit")
    win.show()
    pump()
    t.ok("Turn the display off by:" not in win.state()["rows"], "window without the override: no display-off way row",
         win.state()["rows"])
    win.close()
    del os.environ["NFUA_POWER_NO_OVERRIDES"]
    win = ui.PowerOptions("edit")
    win.show()
    pump()
    t.ok("Turn the display off by:" in win.state()["rows"], "with the override installed: the row is there")
    win.close()

    # ---- override() and daemon.which() fallback to ~/.local/bin when not in_test()
    import daemon as dmod
    local_bin = os.path.join(os.environ["HOME"], ".local", "bin")
    os.makedirs(local_bin, exist_ok=True)
    ov_path = os.path.join(local_bin, power.OVERRIDES["display_off"])
    tool_path = os.path.join(local_bin, "nfua-power-which-probe")
    for p in (ov_path, tool_path):
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)
    empty_bin = os.path.join(c.W, "empty-bin")
    os.makedirs(empty_bin, exist_ok=True)
    saved_path = os.environ["PATH"]
    saved_in_test = power.in_test
    os.environ["PATH"] = empty_bin
    try:
        t.eq(power.override("display_off"), None, "in_test(): override() skips ~/.local/bin")
        t.eq(dmod.which("nfua-power-which-probe"), None, "in_test(): daemon.which() skips ~/.local/bin")
        power.in_test = lambda: False
        t.eq(power.override("display_off"), ov_path, "not in_test(): override() finds ~/.local/bin executable")
        t.eq(dmod.which("nfua-power-which-probe"), tool_path, "not in_test(): daemon.which() finds ~/.local/bin executable")
        t.eq(dmod.which("nfua-power-nonexistent"), None, "not in_test(): daemon.which() returns None when missing")
    finally:
        power.in_test = saved_in_test
        os.environ["PATH"] = saved_path
        for p in (ov_path, tool_path):
            if os.path.exists(p):
                os.unlink(p)

    t.eq(c.read(os.path.join(c.W, "power-calls")), "", "no real power command was called")
finally:
    c.stop_all()
t.finish()
