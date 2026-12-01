"""Picture check of one check box (the library's accent form, theme.indicator_qss): an unticked
box has a border in box_border with >= 3:1 contrast against the backgrounds it sits on (window,
panel) and against its own field, box_hover under the pointer; a ticked box is filled with the
accent colour and carries a light tick. Saves before / after pictures (before = Qt's own boxes).
Never clicks the box: TOGGLE (a callable) ticks and unticks it for the ticked check, so a box
that would start something (Live sync) is left alone (toggle=None)."""
import os

from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QStyle, QStyleOptionButton

from nfua_common import theme


def name(col):
    return QColor(col).name()


def indicator(box):
    opt = QStyleOptionButton()
    box.initStyleOption(opt)
    return box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, box)


def device(img, r):
    k = img.devicePixelRatio()
    return QRect(int(round(r.x() * k)), int(round(r.y() * k)), int(round(r.width() * k)), int(round(r.height() * k)))


def border_px(box):
    """The colour of the box's left border, half way down (device pixels of a grab)."""
    img = box.grab().toImage()
    r = device(img, indicator(box))
    return img.pixelColor(r.left(), r.center().y()).name(), img, r


def shot(page, box, path):
    top = box.mapTo(page, QPoint(0, 0))
    area = QRect(max(0, top.x() - 16), max(0, top.y() - 12), box.width() + 32, box.height() + 24)
    page.grab(area).save(path)


def check(t, box, page, c, set_sheet, old_sheet, new_sheet, shots, tag, spin, label, toggle=None):
    was = box.isChecked()
    if was and toggle:
        toggle(False)
    set_sheet(old_sheet)
    spin(100)
    shot(page, box, os.path.join(shots, "box-before-%s.png" % tag))
    set_sheet(new_sheet)
    spin(100)
    shot(page, box, os.path.join(shots, "box-after-%s.png" % tag))
    if box.isChecked():
        t.ok(True, label + ": ticked now, unticked look not checked (no toggle given)")
    else:
        col, img, r = border_px(box)
        t.eq(col, name(c["box_border"]), label + ": unticked box has a border in box_border")
        for bg in ("window", "panel", "box_bg"):
            ratio = theme.contrast(col, c[bg])
            t.ok(ratio >= 3.0, "%s: border vs %s >= 3:1" % (label, bg), round(ratio, 2))
        t.eq(img.pixelColor(r.center()).name(), name(c["box_bg"]), label + ": its field is box_bg")
        QTest.mouseMove(box, indicator(box).center())
        spin(80)
        t.eq(border_px(box)[0], name(c["box_hover"]), label + ": box_hover under the pointer")
        QTest.mouseMove(page, QPoint(2, 2))
        spin(60)
    if toggle:
        toggle(True)
        spin(80)
        col, img, r = border_px(box)
        t.eq(col, name(c["accent"]), label + ": ticked = accent border")
        inside = [img.pixelColor(x, y) for y in range(r.top() + 2, r.bottom() - 1) for x in range(r.left() + 2, r.right() - 1)]
        names = {q.name() for q in inside}
        t.ok(name(c["accent"]) in names, label + ": filled with the accent colour")
        light = max(inside, key=lambda q: q.lightness())
        t.ok(theme.contrast(light.name(), c["accent"]) >= 3.0, label + ": a light tick on it",
             (light.name(), round(theme.contrast(light.name(), c["accent"]), 2)))
        shot(page, box, os.path.join(shots, "box-ticked-%s.png" % tag))
        toggle(was)
        spin(60)
