"""The window on a hidden 4K screen at 200 % (dark or light, argv[1]): buttons, cards, rings,
stopwatch laps, focus, alarms, presets, theme pixels, the gate, the voice button. Fake clock in
the same process; pictures go to shots/ (not tracked)."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_clock import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
W = os.environ["W"]
BIN = os.path.join(W, "clock-bin")
os.makedirs(BIN, exist_ok=True)
VOICE_LOG = os.path.join(W, "voice.log")
with open(os.path.join(BIN, "nfua-voice"), "w") as f:
    f.write('#!/bin/sh\necho "$*" >> "%s"\n' % VOICE_LOG)
os.chmod(os.path.join(BIN, "nfua-voice"), 0o755)
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["NFUA_CLOCK_PLAYER"] = "true"
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)

from nfua_common import assets, config, scale, theme  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

scale.qt_scaling_off("nfua-clock")
from PyQt6.QtCore import QPoint, QSize  # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton  # noqa: E402
from nfua_clock import engine, store  # noqa: E402
from nfua_clock.ui import app as appmod, look  # noqa: E402
from nfua_clock.ui import window as winmod  # noqa: E402

config.merge_write(store.settings_path(), {"theme": MODE, "notify": False, "sound": "off"})
t = Checks("gui-" + MODE)
clock = engine.FakeClock(1_800_000_000.0)
sh = appmod.Shell(scale_factor=2, clock=clock)
qa = sh.app
win = sh.show("timer")


def spin(ms=60):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        qa.processEvents()
        time.sleep(0.005)


def later(secs):
    clock.advance(secs)
    sh.holder.tick()
    win.refresh()
    spin(30)


def pixel(widget, x, y):
    img = widget.grab().toImage()
    return img.pixelColor(x, y).name()


def shot(name):
    spin(80)
    win.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE)))


spin(300)
t.ok(win.paint_watch is not None and win.paint_watch.painted, "window painted")
tp = win.pages[0]


def sizes():
    t.eq(win.lk.s, 2.0, "draws at 200 %")
    t.eq(tp.cards_lay.count(), 2, "no cards at the start (hint + stretch)")
    t.ok(tp.empty.isVisible(), "empty hint shown")
    t.eq(win.font().pixelSize(), 24, "ui font 12 px x 2")
    t.ok(win.width() >= 1200, "window size at 2x", win.width())
    t.eq(win.windowTitle(), "Clock", "title")
    t.eq(win.objectName(), "nfua-clock", "window name")
    icon_sz = win.lk.px(20)
    t.eq(win.tabs.count(), 4, "four tabs")
    t.eq(win.tabs.iconSize(), QSize(icon_sz, icon_sz), "tab icon size")
    for i in range(4):
        ic = win.tabs.tabIcon(i)
        t.ok(not ic.isNull() and not ic.pixmap(icon_sz, icon_sz).isNull(), "tab %d has non-null icon" % i)
    chk = assets.check(winmod.MANIFEST)
    t.eq((chk["problems"], chk["warnings"]), ([], []), "slots.json passes assets.check cleanly", chk)
    # 1366x768 at 100 % (a 40 px bar off the height): the smallest window fits; sizes scale linearly
    mh = win.minimumSizeHint()
    t.ok(mh.width() / win.lk.s <= 1366 and mh.height() / win.lk.s <= 728,
         "fits a 1366x768 work area at 100 %", (mh.width() / win.lk.s, mh.height() / win.lk.s))


def timer_tab():
    names = [b.text() for b in tp.preset_buttons]
    t.eq(names, ["1 min", "3 min", "5 min", "10 min", "25 min"], "preset buttons")
    tp.preset_buttons[2].click()
    spin()
    t.eq([x["label"] for x in sh.holder.eng.timers], ["5 min timer"], "preset 5 min starts a timer")
    card = tp.cards[sh.holder.eng.timers[0]["id"]]
    t.eq(card.ring.text, "5:00", "ring shows 5:00")
    t.eq(card.ring.d, 192, "ring 96 px x 2")
    tp.length.setText("1:30")
    tp.label.setText("Eggs")
    tp.start_b.click()
    spin()
    t.eq([x["label"] for x in sh.holder.eng.timers], ["5 min timer", "Eggs"], "typed length + name")
    t.eq((tp.length.text(), tp.label.text()), ("", ""), "fields cleared")
    tp.length.setText("forever")
    tp.start_b.click()
    spin()
    t.ok(tp.msg.isVisible() and "not a length" in tp.msg.text(), "bad length explained", tp.msg.text())
    tp.length.setText("")
    later(30.2)
    t.eq(card.ring.text, "4:30", "30 s later: 4:30")
    t.ok(abs(card.ring.frac - 30.2 / 300) < 1e-6, "ring progress", card.ring.frac)
    t.ok(win.windowTitle().startswith("Eggs · 1:00 left"), "title: soonest timer", win.windowTitle())
    t.ok(win.ticker.isActive() and win.ticker.interval() == 200, "repaints 5 per second while running")
    card.b_main.click()
    spin()
    t.eq((sh.holder.eng.timers[0]["state"], card.b_main.text()), ("paused", "Resume"), "Pause on the card")
    eggs = tp.cards[sh.holder.eng.timers[1]["id"]]
    later(60)
    t.eq(eggs.state, "done", "Eggs done")
    t.eq((eggs.b_main.text(), eggs.b_main.font().bold()), ("Stop", True), "ringing card: a big Stop first")
    t.ok(eggs.b_snooze.isVisible() and eggs.b_reset.text() == "Restart", "ringing card: Snooze + Restart")
    t.eq(eggs.ring.role, "ring_done", "done ring colour role")
    shot("timer")
    eggs.b_main.click()
    spin()
    t.eq(sh.holder.eng.ringing(), [], "Stop stops the ringing")
    t.eq((eggs.b_main.text(), eggs.b_reset.text()), ("Restart", "Reset"), "stopped card: Restart / Reset")
    eggs.b_plus.click()
    spin()
    t.eq((sh.holder.eng.timers[1]["state"], eggs.ring.text), ("running", "1:00"), "+1 min on a done timer")
    from PyQt6.QtTest import QTest
    from PyQt6.QtCore import Qt as _Qt
    # Esc stops what rings
    sh.holder.do({"op": "timer", "length": 10, "label": "Esc test"})
    later(10)
    t.eq([x["label"] for x in sh.holder.eng.ringing()], ["Esc test"], "rings")
    win.activateWindow()
    spin(50)
    QTest.keyClick(win, _Qt.Key.Key_Escape)
    spin()
    t.eq(sh.holder.eng.ringing(), [], "Esc stops it")
    # one click on a ringing card stops it
    sh.holder.do({"op": "timer", "length": 10, "label": "Click test"})
    later(10)
    ct = [x for x in sh.holder.eng.timers if x["label"] == "Click test"][0]
    card2 = tp.cards[ct["id"]]
    QTest.mouseClick(card2, _Qt.MouseButton.LeftButton, pos=QPoint(card2.width() - 40, card2.height() - 8))
    spin()
    t.eq(sh.holder.eng.ringing(), [], "a click on the ringing card stops it")
    for lab in ("Esc test", "Click test"):
        sh.holder.do({"op": "timer_action", "what": "remove", "ref": lab})
    spin()
    eggs.close_b.click()
    spin()
    t.eq(len(sh.holder.eng.timers), 1, "x removes the card")
    t.eq(len(tp.cards), 1, "card gone")
    tp.length.setText("2m")
    tp.save_b.click()
    spin()
    t.eq([b.text() for b in tp.preset_buttons][1], "2 min", "Save as preset adds 2 min")
    t.eq(config.read(store.settings_path()).get("presets"), [60, 120, 180, 300, 600, 1500], "saved in settings")
    # a 13th preset: a message, not a ValueError out of the slot (it crashed the window)
    twelve = [60 * m for m in range(1, 13)]
    win.set_presets(twelve)
    spin()
    t.eq(len(tp.preset_buttons), 12, "12 presets shown")
    tp.length.setText("13m")
    errs = []
    old_hook = sys.excepthook
    sys.excepthook = lambda *a: errs.append(a[1])
    try:
        tp.save_b.click()
        spin()
    finally:
        sys.excepthook = old_hook
    t.eq(errs, [], "Save as preset with 12 presets raises nothing")
    t.eq(config.read(store.settings_path()).get("presets"), twelve, "... the 12 stay as they were")
    t.ok(tp.msg.isVisible() and "At most 12 presets" in tp.msg.text(), "... and the message says why", tp.msg.text())
    tp.length.setText("5m")
    tp.save_b.click()
    spin()
    t.ok(not tp.msg.isVisible(), "a length that is already a preset: no message")
    tp.length.clear()
    win.set_presets([60, 180, 300, 600, 1500])
    spin()


def stopwatch_tab():
    win.tabs.setCurrentIndex(1)
    sp = win.pages[1]
    spin()
    want_fam = win.lk.font(12).family()
    mono_fam = win.lk.mono(12).family()
    t.eq((sp.big.font().family(), sp.big.font().pixelSize()), (want_fam, win.lk.px(48)),
         "stopwatch big display uses UI font (open zeroes)")
    t.eq((sp.list.font().family(), sp.list.font().pixelSize()), (want_fam, win.lk.px(12)),
         "stopwatch lap list uses UI font (open zeroes)")
    if mono_fam != want_fam:
        t.ok(sp.big.font().family() != mono_fam, "stopwatch big display is not monospace", sp.big.font().family())
        t.ok(sp.list.font().family() != mono_fam, "stopwatch lap list is not monospace", sp.list.font().family())
    t.eq((sp.big.text(), sp.b_go.text(), sp.b_lap.isEnabled()), ("0:00.00", "&Start", False), "stopwatch at rest")
    sp.b_go.click()
    later(3.21)
    t.eq(sp.big.text(), "0:03.21", "running display (hundredths)")
    t.ok(win.ticker.interval() == 40, "repaints 25 per second on its tab")
    sp.b_lap.click()
    later(2)
    sp.b_lap.click()
    later(5)
    sp.b_lap.click()
    sp.b_go.click()
    spin()
    t.eq(sp.list.topLevelItemCount(), 3, "three laps listed")
    top = sp.list.topLevelItem(0)
    t.eq(top.text(0), "3  worst", "newest lap first, marked worst")
    t.eq(top.foreground(1).color().name(), look.C["worst"], "worst lap colour")
    t.eq(sp.list.topLevelItem(1).foreground(1).color().name(), look.C["best"], "best lap colour")
    t.eq((sp.b_go.text(), sp.b_lap.text()), ("&Resume", "&Reset"), "stopped: Resume / Reset")
    sp.b_copy.click()
    spin()
    txt = QApplication.clipboard().text()
    t.ok(txt.startswith("Lap\tLap time\tTotal") and "0:02.00" in txt, "Copy laps", txt)
    shot("stopwatch")
    sp.b_lap.click()
    spin()
    t.eq((sp.list.topLevelItemCount(), sp.big.text()), (0, "0:00.00"), "Reset")


def focus_tab():
    win.tabs.setCurrentIndex(2)
    fp = win.pages[2]
    spin()
    t.eq((fp.ring.text, fp.ring.d), ("25:00", 440), "focus ring 25:00, 220 px x 2")
    fp.spins["focus_minutes"].setValue(30)
    spin()
    t.eq(config.read(store.settings_path()).get("focus_minutes"), 30, "length saved")
    t.eq(fp.ring.text, "30:00", "ring follows the length")
    fp.b_main.click()
    later(60)
    t.eq((fp.ring.text, fp.b_main.text()), ("29:00", "&Pause"), "focus running")
    t.ok("round 1 of 4" in fp.phase.text(), "round text", fp.phase.text())
    shot("focus")
    later(29 * 60)
    t.eq((sh.holder.eng.focus["phase"], sh.holder.eng.focus["state"]), ("short", "waiting"), "break waits")
    t.eq(fp.b_main.text(), "&Start short break", "button offers the break")
    t.ok(fp.today.text().startswith("Today: 1 focus round"), "today count", fp.today.text())
    t.eq(fp.ring.role, "ring_paused", "waiting ring colour")
    fp.b_stop.click()
    spin()
    fp.spins["focus_minutes"].setValue(25)
    spin()


def alarm_tab():
    win.tabs.setCurrentIndex(3)
    ap = win.pages[3]
    ap.label.setText("Wake up")
    ap.repeat.setCurrentIndex(2)
    ap.add()
    spin()
    t.eq(ap.list.topLevelItemCount(), 1, "alarm listed")
    it = ap.list.topLevelItem(0)
    t.eq((it.text(1), it.text(2), it.text(3)), ("7:00 AM", "Wake up", "Weekdays"), "alarm row")
    from PyQt6.QtCore import Qt
    it.setCheckState(0, Qt.CheckState.Unchecked)
    spin()
    t.eq(sh.holder.eng.alarms[0]["on"], False, "unticked = off")
    shot("alarm")
    sh.holder.do({"op": "alarm_action", "what": "remove", "ref": sh.holder.eng.alarms[0]["id"]})
    spin()
    t.eq(ap.list.topLevelItemCount(), 0, "removed")
    alarm_ringing(ap)


def _ring_alarm(label, mins=2):
    import datetime as dt_
    at = dt_.datetime.fromtimestamp(clock.now()).replace(second=0, microsecond=0) + dt_.timedelta(minutes=mins)
    sh.holder.do({"op": "alarm", "time": at.strftime("%H:%M"), "label": label, "days": "once"})
    later(at.timestamp() + 1 - clock.now())
    win.refresh()
    spin()


def alarm_ringing(ap):
    """A rung alarm shows Stop / Snooze on the Alarm tab (there were none: only the notification,
    which may be off, closed or missed, and Esc)."""
    t.ok(not ap.ring_box.isVisible(), "nothing rings: no Stop / Snooze row")
    _ring_alarm("Get up")
    t.eq([a["label"] for a in sh.holder.ringing_alarms()], ["Get up"], "the alarm rings")
    t.ok(ap.ring_box.isVisible() and len(ap.ring_rows) == 1, "Alarm tab: a ringing row")
    row = list(ap.ring_rows.values())[0]
    t.eq((row.b_stop.text(), row.b_stop.isVisible(), row.b_stop.font().bold()), ("Stop", True, True),
         "ringing row: a big Stop")
    t.eq((row.b_snooze.text(), row.b_snooze.isVisible()), ("Snooze 5 min", True), "ringing row: Snooze 5 min")
    t.ok(sh.holder.needed(), "a ringing alarm keeps the holder")
    shot("alarm-ringing")
    n = len(sh.holder.eng.timers)
    row.b_snooze.click()
    spin()
    snz = [x for x in sh.holder.eng.timers if x["label"] == "Get up (snoozed)"]
    t.ok(len(sh.holder.eng.timers) == n + 1 and snz and snz[0]["state"] == "running"
         and abs(snz[0]["total"] - 300) < 1e-6, "Snooze starts a 5 min snooze timer", [x["label"] for x in sh.holder.eng.timers])
    t.eq(sh.holder.ringing_alarms(), [], "Snooze: the alarm no longer rings")
    t.ok(not ap.ring_box.isVisible(), "Snooze: the row goes")
    for x in snz:
        sh.holder.do({"op": "timer_action", "what": "remove", "ref": x["id"]})
    _ring_alarm("Meeting")
    row = list(ap.ring_rows.values())[0]
    n = len(sh.holder.eng.timers)
    row.b_stop.click()
    spin()
    t.eq((sh.holder.ringing_alarms(), len(sh.holder.eng.timers)), ([], n), "Stop: no longer rings, no timer")
    t.ok(not ap.ring_box.isVisible(), "Stop: the row goes")
    from PyQt6.QtTest import QTest
    from PyQt6.QtCore import Qt as _Qt
    _ring_alarm("Esc alarm")
    win.activateWindow()
    spin(50)
    QTest.keyClick(win, _Qt.Key.Key_Escape)
    spin()
    t.eq(sh.holder.ringing_alarms(), [], "Esc stops a ringing alarm")
    _ring_alarm("Left alone")
    later(engine.RING_KEEP + 1)
    t.eq(sh.holder.ringing_alarms(), [], "an alarm nobody stops rings for RING_KEEP at most")
    t.ok(not ap.ring_box.isVisible(), "... then the row goes")
    for a in list(sh.holder.eng.alarms):
        sh.holder.do({"op": "alarm_action", "what": "remove", "ref": a["id"]})
    spin()


def _button_rects(box):
    from PyQt6.QtWidgets import QStyle, QStyleOptionSpinBox
    opt = QStyleOptionSpinBox()
    box.initStyleOption(opt)
    st = box.style()
    cc = QStyle.ComplexControl.CC_SpinBox
    return (st.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxUp, box),
            st.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxDown, box))


def _arrow(img, rect):
    """(background, arrow colour, contrast, arrow rows) inside one button rect."""
    from collections import Counter
    cols = Counter()
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            cols[img.pixelColor(x, y).name()] += 1
    bg = cols.most_common(1)[0][0]
    best = max(cols, key=lambda c: theme.contrast(c, bg))
    rows = sum(1 for y in range(rect.top(), rect.bottom() + 1)
               if any(img.pixelColor(x, y).name() == best for x in range(rect.left(), rect.right() + 1)))
    return bg, best, theme.contrast(best, bg), rows


def _pair_shot(page, box, name):
    from PyQt6.QtCore import QRect
    g = box.geometry()
    top = box.mapTo(page, g.topLeft() - g.topLeft())
    area = QRect(0, max(0, top.y() - 16), min(page.width(), top.x() + g.width() + 400), g.height() + 32)
    page.grab(area).save(os.path.join(SHOTS, "%s-%s.png" % (name, MODE)))


def spin_buttons():
    from PyQt6.QtCore import Qt, QTime
    from PyQt6.QtTest import QTest
    c = look.table(MODE)
    font_px = win.lk.px(12)
    ap, fp = win.pages[3], win.pages[2]
    for tab, page, box, name in ((3, ap, ap.time, "alarm time box"), (2, fp, fp.spins["focus_minutes"], "focus length box")):
        win.tabs.setCurrentIndex(tab)
        spin(100)
        tag = "alarm" if tab == 3 else "focus"
        qa.setStyleSheet(sh.lk.qss(spin=False))           # the old look, for the before picture
        spin(100)
        _pair_shot(page, box, "spin-before-" + tag)
        up0 = _button_rects(box)[0]
        before = _arrow(box.grab().toImage(), up0) if up0.isValid() and up0.width() > 2 else None
        qa.setStyleSheet(sh.lk.qss())
        spin(100)
        _pair_shot(page, box, "spin-after-" + tag)
        t.ok(box.buttonSymbols() != box.ButtonSymbols.NoButtons, name + ": has buttons")
        up, down = _button_rects(box)
        t.ok(up.width() >= win.lk.px(16), name + ": buttons >= 16 px wide at 1x", up.width())
        t.ok(up.bottom() < down.top() and abs(up.height() - down.height()) <= 2, name + ": two stacked buttons",
             (up, down))
        img = box.grab().toImage()
        t.eq(img.pixelColor(0, box.height() // 2).name(), QColor_name(c["field_border"]),
             name + ": the box keeps its own field border")
        for which, r in (("up", up), ("down", down)):
            bg, arrow, ratio, rows = _arrow(img, r)
            t.eq(bg, QColor_name(c["button"]), "%s: %s button background = theme button colour" % (name, which))
            t.eq(arrow, QColor_name(c["text"]), "%s: %s arrow in the text colour" % (name, which))
            t.ok(ratio >= 3.0, "%s: %s arrow contrast >= 3:1" % (name, which), round(ratio, 2))
            t.ok(rows >= int(font_px * 0.5), "%s: %s arrow not under the x-height" % (name, which), rows)
        if before:
            print("  before: %s up-button contrast %.2f" % (name, before[2]))
        if box is ap.time:
            box.setTime(QTime(7, 0))
            box.setCurrentSection(box.Section.HourSection)
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, up.center())
            spin()
            t.eq(box.time().toString("HH:mm"), "08:00", name + ": up click adds an hour")
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, down.center())
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, down.center())
            spin()
            t.eq(box.time().toString("HH:mm"), "06:00", name + ": down click takes an hour off")
            box.setTime(QTime(7, 0))
        else:
            v = box.value()
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, up.center())
            spin()
            t.eq(box.value(), v + 1, name + ": up click adds one")
            QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, down.center())
            spin()
            t.eq(box.value(), v, name + ": down click takes one off")
            t.eq(config.read(store.settings_path()).get("focus_minutes"), v, name + ": clicked value saved")
        QTest.mouseMove(box, up.center())
        spin(80)
        hov = _arrow(box.grab().toImage(), up)
        t.eq(hov[0], QColor_name(c["button_hover"]), name + ": hover colour on the up button")
        QTest.mouseMove(page, page.rect().bottomLeft() - page.rect().topLeft())
        box.setEnabled(False)
        spin(80)
        dis = _arrow(box.grab().toImage(), up)
        t.eq(dis[1], QColor_name(c["text_disabled"]), name + ": disabled arrow is dimmed")
        _pair_shot(page, box, "spin-disabled-" + tag)
        box.setEnabled(True)
        spin(50)


def QColor_name(col):
    from PyQt6.QtGui import QColor
    return QColor(col).name()


def theme_pixels():
    win.tabs.setCurrentIndex(0)
    spin(100)
    want = (theme.LIGHT if MODE == "light" else theme.DARK)["window"]
    got = pixel(win.pages[0], 3, win.pages[0].height() - 3)
    t.eq(got, want, "page background is the %s window colour" % MODE)
    other = "dark" if MODE == "light" else "light"
    win.set_theme(other)
    spin(150)
    want2 = (theme.LIGHT if other == "light" else theme.DARK)["window"]
    t.eq(pixel(win.pages[0], 3, win.pages[0].height() - 3), want2, "View > Theme switches to %s" % other)
    t.eq(config.read(store.settings_path()).get("theme"), other, "theme saved")
    win.set_theme(MODE)
    spin(150)


def _lum(h):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4   # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def icon_ink(button, size):
    """The most used opaque colour of a button's icon."""
    img = button.icon().pixmap(size, size).toImage()
    seen = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                seen[c.name()] = seen.get(c.name(), 0) + 1
    return max(seen, key=seen.get) if seen else None


def theme_live():
    """Dark <-> Light while the window is open: the tinted icons and the lap colours follow at once
    (the icons stayed in the old text colour: white on the light page, black on the dark one; the
    laps of a stopped stopwatch kept the old mode's green / red)."""
    sp = win.pages[1]
    sh.holder.do({"op": "timer", "length": 600, "label": "Icons", "paused": True})   # a card, no ticking
    for what in ("start", "lap"):
        sh.holder.do({"op": "stopwatch", "what": what})
        later(2)
    later(3)
    for what in ("lap", "stop"):
        sh.holder.do({"op": "stopwatch", "what": what})
    win.tabs.setCurrentIndex(1)
    spin(100)
    t.ok(not win.ticker.isActive(), "nothing runs: no repaint timer (a redraw comes only from the switch)")
    card = list(win.pages[0].cards.values())[0]
    # the shell-wide switch (Settings > Colours with the app on "follow"): the library's follow
    # calls restyle only, nothing else of the app (View > Theme also saves a setting, which redrew)
    config.merge_write(store.settings_path(), {"theme": "follow"})
    sh.follow.set_pin("follow")
    old_env = os.environ.get("NFUA_SHELL_THEME")
    for mode in ("light" if MODE == "dark" else "dark", MODE):
        os.environ["NFUA_SHELL_THEME"] = mode
        sh.follow.apply()
        spin(150)
        C = look.table(mode)
        t.eq(look.MODE["now"], mode, "switched to %s" % mode)
        for name, b, size in (("microphone", win.mic, win.lk.px(20)), ("Copy laps", sp.b_copy, win.lk.px(16)),
                              ("timer x", card.close_b, win.lk.px(12))):
            ink = icon_ink(b, size)
            t.eq(ink, C["text"], "%s icon in the %s text colour" % (name, mode))
            t.ok(ink and contrast(ink, C["window"]) >= 4.5, "%s icon readable on the %s page" % (name, mode),
                 "%s on %s" % (ink, C["window"]))
        for i in range(4):
            t.ok(not win.tabs.tabIcon(i).isNull(), "tab %d icon survives %s retheme" % (i, mode))
        rows = [sp.list.topLevelItem(i) for i in range(sp.list.topLevelItemCount())]
        marked = [(r.text(0), r.foreground(1).color().name()) for r in rows if "best" in r.text(0) or "worst" in r.text(0)]
        t.ok(len(marked) == 2, "best and worst lap marked", marked)
        for text, col in marked:
            want = C["best"] if "best" in text else C["worst"]
            t.eq(col, want, "lap %r in the %s colour at once" % (text, mode))
            t.ok(contrast(col, C["list"]) >= 4.5, "lap %r readable in %s" % (text, mode), "%s on %s" % (col, C["list"]))
    if old_env is None:
        os.environ.pop("NFUA_SHELL_THEME", None)
    else:
        os.environ["NFUA_SHELL_THEME"] = old_env
    win.set_theme(MODE)
    spin(100)
    sh.holder.do({"op": "stopwatch", "what": "reset"})
    sh.holder.do({"op": "timer_action", "what": "remove", "ref": "Icons"})
    win.tabs.setCurrentIndex(0)
    spin()


def voice_and_gate():
    t.ok(win.mic.isEnabled(), "mic button enabled (Voice Commands found)", win.mic.toolTip())
    win.mic.click()
    end = time.monotonic() + 5
    while time.monotonic() < end and not os.path.exists(VOICE_LOG):
        spin(50)
    try:
        got = open(VOICE_LOG).read().strip()
    except OSError:
        got = ""
    t.eq(got, "--listen-once --for clock", "mic starts one listen")
    n = len(sh.holder.eng.timers)
    os.environ["CLAUDE_GUI_TEST"] = "1"
    try:
        tp.preset_buttons[0].click()
        spin()
        t.eq(len(sh.holder.eng.timers), n, "gated: no timer starts")
        t.ok("automation session" in win.last_error, "gated: reason shown", win.last_error)
        win.update_mic()
        t.ok(not win.mic.isEnabled(), "gated: mic off")
    finally:
        del os.environ["CLAUDE_GUI_TEST"]
        win.update_mic()


def about_dialog():
    from PyQt6.QtCore import QTimer as _QTimer
    from nfua_common.qt import about as _about
    about_seen = []

    def _accept_about():
        w = QApplication.activeModalWidget()
        if isinstance(w, _about.AboutDialog) and w.isVisible():
            about_seen.append((
                w.title_label.text(),
                w.version_label.text() if w.version_label else "",
                list(w.features_list),
                list(w.shortcuts_list),
            ))
            w.ok_button.click()

    _QTimer.singleShot(80, _accept_about)
    win.about()
    spin(50)
    t.ok(len(about_seen) == 1, "Help > About opens shared AboutDialog", about_seen)
    if about_seen:
        t.eq(about_seen[0][0], "Clock", "AboutDialog title")
        t.eq(about_seen[0][3], [("Esc", "Stop ringing timers or alarms")],
             "AboutDialog lists verified Esc shortcut")


def closing():
    st = json.loads(sh.command("STATUS", None))
    t.eq((st["visible"], st["tab"]), (True, "timer"), "STATUS from the socket handler")
    t.ok(sh.holder.needed(), "needed while the window is open")
    t.ok(not sh.holder.eng.needs_holder(), "a paused timer alone needs no holder (it is saved)")
    sh.holder.do({"op": "timer_action", "what": "resume", "ref": sh.holder.eng.timers[0]["id"]})
    win.close()
    spin(50)
    t.ok(not win.isVisible() and not win.ticker.isActive(), "closed window stops repainting")
    t.ok(sh.holder.eng.timers and sh.holder.needed(), "a running timer keeps the holder after the window closes")


for fn in (sizes, timer_tab, stopwatch_tab, focus_tab, alarm_tab, spin_buttons, theme_pixels, theme_live,
           voice_and_gate, about_dialog, closing):
    t.section(fn)
testing.qt_exit(t)
