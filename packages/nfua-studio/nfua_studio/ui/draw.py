"""Drawing a slot or a picked icon: pixmaps, and the preview strip (every size, 100 % and 200 %,
on the real light and dark window colours, pixel for pixel)."""
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QSizePolicy, QWidget

from nfua_common import assets
from nfua_common.qt import assets as qassets
from nfua_common.qt import crisp

from . import look


def icon_resolved(icon, size, tint, sid="preview"):
    """A Resolved for a picked Icon (not saved yet) at SIZE."""
    p = assets.find_in_source(icon.source_path, size, tint) if icon is not None else None
    if not p:
        return assets.Resolved(sid, "none", None, tint=tint, size=size)
    return assets.Resolved(sid, "file", "user", path=p, tint=tint, size=size)


def device_pixmap(resolved_for, size, k, mode, dpr):
    """A pixmap of SIZE x K device pixels for MODE's background, shown pixel for pixel at DPR."""
    r = resolved_for(size * k)
    try:
        pm = qassets.pixmap(r, size, colour=look.PREVIEW_FG[mode], ratio=k)
    except Exception:            # a broken picture never takes the window down
        return QPixmap()
    if not pm.isNull():
        pm.setDevicePixelRatio(dpr)
    return pm


class Preview(QWidget):
    """Rows "100 %" and "200 %" of every size, on light and on dark.

    `resolved_for(device_size)` -> Resolved; the device size is passed so a set can give the
    PNG made for that size."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sizes, self.resolved_for = [], None
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.drawn = 0

    def set_source(self, sizes, resolved_for):
        self.sizes, self.resolved_for = list(sizes), resolved_for
        self.updateGeometry()
        self.update()

    def _dpr(self):
        return max(1.0, self.devicePixelRatioF())

    def _cell(self, z, k):
        return max(int(z * k / self._dpr()) + 10, 34)

    def _row_h(self, k):
        return max([int(z * k / self._dpr()) for z in self.sizes] + [16]) + 22

    def sizeHint(self):
        w = 60 + sum(self._cell(z, 2) for z in self.sizes) + 8
        return QSize(max(w, 200), 2 * (self._row_h(1) + self._row_h(2)) + 8)

    def minimumSizeHint(self):
        return QSize(200, self.sizeHint().height())

    def paintEvent(self, _ev):
        p = QPainter(self)
        dpr = self._dpr()
        y = 0
        self.drawn = 0
        font = crisp.ui_font(8)
        for mode in ("light", "dark"):
            band = self._row_h(1) + self._row_h(2)
            p.fillRect(QRect(0, y, self.width(), band), QColor(look.PREVIEW_BG[mode]))
            yy = y
            for k in (1, 2):
                h = self._row_h(k)
                crisp.draw_text(p, QRect(6, yy, 52, h - 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                "%d %%" % (100 * k), look.PREVIEW_FG[mode], font)
                x = 60
                for z in self.sizes:
                    cw = self._cell(z, 2)
                    if self.resolved_for is not None:
                        pm = device_pixmap(self.resolved_for, z, k, mode, dpr)
                        if not pm.isNull():
                            lw = pm.width() / dpr
                            p.drawPixmap(int(x + (cw - lw) / 2), int(yy + (h - 14 - lw) / 2), pm)
                            self.drawn += 1
                    crisp.draw_text(p, QRect(x, yy + h - 16, cw, 14), Qt.AlignmentFlag.AlignHCenter,
                                    str(z * k), look.PREVIEW_FG[mode], font)
                    x += cw
                yy += h
            y += band
        p.end()
