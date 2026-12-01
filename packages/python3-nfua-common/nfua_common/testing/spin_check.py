"""Picture + click check of the up / down buttons of one number or time box (qt.spinbox_css, 0.2.6): the
buttons are there, at least 16 px wide at 1x, stacked; their background is the theme's button
colour, the arrows are in the text colour with >= 3:1 contrast and not under the x-height; up /
down clicks change the value; hover; disabled = dimmed arrow; the box keeps its own border.
Saves before / after / disabled pictures (the before one with the old style sheet).

The sweep's tests/spin_check.py (Clock, Backup, Key Binder, Studio; 2026-11-19), now shared:

    from nfua_common.testing import spin_check
    spin_check.check(t, box, page, c, s, set_sheet, old_sheet, new_sheet, shots, tag, spin, label)"""
import os
from collections import Counter

from PyQt6.QtCore import QPoint, QRect, Qt, QTime
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QStyle, QStyleOptionSpinBox, QTimeEdit

from nfua_common import theme


def name(col):
    return QColor(col).name()


def rects(box):
    opt = QStyleOptionSpinBox()
    box.initStyleOption(opt)
    cc = QStyle.ComplexControl.CC_SpinBox
    st = box.style()
    return (st.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxUp, box),
            st.subControlRect(cc, opt, QStyle.SubControl.SC_SpinBoxDown, box))


def device(img, r):
    """A logical rect in the device pixels of a grab (Qt-scaled apps grab at devicePixelRatio 2)."""
    k = img.devicePixelRatio()
    if k == 1:
        return r
    return QRect(int(round(r.x() * k)), int(round(r.y() * k)), int(round(r.width() * k)), int(round(r.height() * k)))


def arrow(img, r):
    """(background, the colour that contrasts most with it, contrast, rows holding that colour)."""
    r = device(img, r)
    cols = Counter(img.pixelColor(x, y).name() for y in range(r.top(), r.bottom() + 1)
                   for x in range(r.left(), r.right() + 1))
    bg = cols.most_common(1)[0][0]
    best = max(cols, key=lambda c: theme.contrast(c, bg))
    rows = sum(1 for y in range(r.top(), r.bottom() + 1)
               if any(img.pixelColor(x, y).name() == best for x in range(r.left(), r.right() + 1)))
    return bg, best, theme.contrast(best, bg), rows


def pair_shot(page, box, path):
    top = box.mapTo(page, box.rect().topLeft())
    g = box.rect()
    left = max(0, top.x() - 400)
    area = QRect(left, max(0, top.y() - 16), min(page.width(), top.x() + g.width() + 400) - left, g.height() + 32)
    page.grab(area).save(path)


def _get(box):
    return box.time().toString("HH:mm") if isinstance(box, QTimeEdit) else box.value()


def check(t, box, page, c, s, set_sheet, old_sheet, new_sheet, shots, tag, spin, label):
    """`c` colour table of the mode, `s` the draw scale, `set_sheet(qss)` applies a style sheet,
    (1 for an app Qt scales), `old_sheet` / `new_sheet` the style sheet without / with the button rules, `spin(ms)` runs
    the event loop, pictures go to `shots/spin-<before|after|disabled>-<tag>.png`."""
    set_sheet(old_sheet)
    spin(120)
    pair_shot(page, box, os.path.join(shots, "spin-before-%s.png" % tag))
    set_sheet(new_sheet)
    spin(120)
    pair_shot(page, box, os.path.join(shots, "spin-after-%s.png" % tag))
    t.ok(box.buttonSymbols() != box.ButtonSymbols.NoButtons, label + ": has buttons")
    up, down = rects(box)
    t.ok(up.width() >= int(round(16 * s)), label + ": buttons >= 16 px wide at 1x", up.width())
    t.ok(up.bottom() < down.top() and abs(up.height() - down.height()) <= 2, label + ": two stacked buttons",
         (up.getRect(), down.getRect()))
    img = box.grab().toImage()
    t.eq(img.pixelColor(0, int(box.height() * img.devicePixelRatio()) // 2).name(), name(c["field_border"]), label + ": the box keeps its border")
    for which, r in (("up", up), ("down", down)):
        bg, col, ratio, rows = arrow(img, r)
        t.eq(bg, name(c["button"]), "%s: %s button background = theme button colour" % (label, which))
        t.eq(col, name(c["text"]), "%s: %s arrow in the text colour" % (label, which))
        t.ok(ratio >= 3.0, "%s: %s arrow contrast >= 3:1" % (label, which), round(ratio, 2))
        t.ok(rows >= int(12 * s * img.devicePixelRatio() * 0.5), "%s: %s arrow not under the x-height" % (label, which), rows)
    was = _get(box)
    if isinstance(box, QTimeEdit):
        box.setTime(QTime(7, 0))
        box.setCurrentSection(box.Section.HourSection)
        want_up, want_down = "08:00", "07:00"
    else:
        if box.value() >= box.maximum():
            box.setValue(box.maximum() - 1)
        v = box.value()
        want_up, want_down = v + 1, v
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, up.center())
    spin(80)
    t.eq(_get(box), want_up, label + ": an up click raises the value")
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, down.center())
    spin(80)
    t.eq(_get(box), want_down, label + ": a down click lowers it")
    QTest.mouseMove(box, up.center())
    spin(80)
    t.eq(arrow(box.grab().toImage(), up)[0], name(c["button_hover"]), label + ": hover colour on the up button")
    QTest.mouseMove(box, QPoint(3, box.height() // 2))
    box.setEnabled(False)
    spin(80)
    t.eq(arrow(box.grab().toImage(), up)[1], name(c["text_disabled"]), label + ": disabled arrow is dimmed")
    pair_shot(page, box, os.path.join(shots, "spin-disabled-%s.png" % tag))
    box.setEnabled(True)
    if isinstance(box, QTimeEdit):
        h, m = was.split(":")
        box.setTime(QTime(int(h), int(m)))
    else:
        box.setValue(was)
    spin(50)
