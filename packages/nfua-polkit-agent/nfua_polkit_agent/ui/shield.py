"""Original self-drawn vector NFUA Shield, user badge, and password visibility eye icons."""
from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget


def _shield_path(cx, top, w, h):
    """Build a crisp symmetrical heraldic shield QPainterPath."""
    half = w * 0.5
    p = QPainterPath()
    p.moveTo(cx, top)
    p.lineTo(cx + half, top + h * 0.16)
    p.lineTo(cx + half, top + h * 0.48)
    p.cubicTo(
        QPointF(cx + half, top + h * 0.75),
        QPointF(cx + half * 0.48, top + h * 0.92),
        QPointF(cx, top + h),
    )
    p.cubicTo(
        QPointF(cx - half * 0.48, top + h * 0.92),
        QPointF(cx - half, top + h * 0.75),
        QPointF(cx - half, top + h * 0.48),
    )
    p.lineTo(cx - half, top + h * 0.16)
    p.closeSubpath()
    return p


class ShieldBannerIcon(QWidget):
    """Razor-sharp vector NFUA Shield drawn directly on QPainter."""

    def __init__(self, size_px, destructive=False, parent=None):
        super().__init__(parent)
        self._sz = int(size_px)
        self._destructive = bool(destructive)
        self.setFixedSize(self._sz, self._sz)

    def set_size(self, size_px):
        self._sz = int(size_px)
        self.setFixedSize(self._sz, self._sz)
        self.update()

    def set_destructive(self, destructive):
        self._destructive = bool(destructive)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = float(min(self.width(), self.height()))
        cx = self.width() / 2.0
        top = (self.height() - s * 0.86) / 2.0
        sw = s * 0.76
        sh = s * 0.86

        outer = _shield_path(cx, top, sw, sh)
        if self._destructive:
            p.setBrush(QColor("#fef3c7"))
            p.setPen(QPen(QColor("#ffffff"), max(1.5, s * 0.05), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(outer)
            # Inner darker amber split facet
            facet = QPainterPath()
            facet.moveTo(cx, top + sh * 0.08)
            facet.lineTo(cx + sw * 0.41, top + sh * 0.21)
            facet.lineTo(cx + sw * 0.41, top + sh * 0.48)
            facet.cubicTo(
                QPointF(cx + sw * 0.41, top + sh * 0.71),
                QPointF(cx + sw * 0.18, top + sh * 0.86),
                QPointF(cx, top + sh * 0.92),
            )
            facet.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#fde68a"))
            p.drawPath(facet)

            # Crisp exclamation mark inside shield
            ink = QColor("#78350f")
            p.setPen(QPen(ink, max(2.0, s * 0.09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx, top + sh * 0.30), QPointF(cx, top + sh * 0.56))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ink)
            r_dot = max(1.4, s * 0.055)
            p.drawEllipse(QPointF(cx, top + sh * 0.70), r_dot, r_dot)
        else:
            p.setBrush(QColor(255, 255, 255, 42))
            p.setPen(QPen(QColor("#ffffff"), max(1.6, s * 0.055), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(outer)

            # Right-side lighter bevel facet for crisp 3D depth
            facet = QPainterPath()
            facet.moveTo(cx, top + sh * 0.07)
            facet.lineTo(cx + sw * 0.42, top + sh * 0.20)
            facet.lineTo(cx + sw * 0.42, top + sh * 0.48)
            facet.cubicTo(
                QPointF(cx + sw * 0.42, top + sh * 0.72),
                QPointF(cx + sw * 0.18, top + sh * 0.87),
                QPointF(cx, top + sh * 0.93),
            )
            facet.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 58))
            p.drawPath(facet)

            # Keyhole emblem centered inside shield
            p.setBrush(QColor("#ffffff"))
            kr = s * 0.095
            ky = top + sh * 0.40
            p.drawEllipse(QPointF(cx, ky), kr, kr)
            stem = QPainterPath()
            stem.moveTo(cx - kr * 0.55, ky + kr * 0.4)
            stem.lineTo(cx + kr * 0.55, ky + kr * 0.4)
            stem.lineTo(cx + kr * 0.78, ky + sh * 0.27)
            stem.lineTo(cx - kr * 0.78, ky + sh * 0.27)
            stem.closeSubpath()
            p.drawPath(stem)
        p.end()


class UserAvatarWidget(QWidget):
    """Clean circular vector user icon."""

    def __init__(self, size_px, bg="#0078d7", fg="#ffffff", parent=None):
        super().__init__(parent)
        self._sz = int(size_px)
        self._bg = QColor(bg)
        self._fg = QColor(fg)
        self.setFixedSize(self._sz, self._sz)

    def set_theme(self, size_px, bg, fg):
        self._sz = int(size_px)
        self._bg = QColor(bg)
        self._fg = QColor(fg)
        self.setFixedSize(self._sz, self._sz)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = float(min(self.width(), self.height()))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = s * 0.46
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._bg)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setBrush(self._fg)
        p.drawEllipse(QPointF(cx, cy - s * 0.11), s * 0.145, s * 0.145)
        body = QPainterPath()
        body.moveTo(cx - s * 0.25, cy + s * 0.28)
        body.cubicTo(
            QPointF(cx - s * 0.23, cy + s * 0.08),
            QPointF(cx + s * 0.23, cy + s * 0.08),
            QPointF(cx + s * 0.25, cy + s * 0.28),
        )
        body.closeSubpath()
        p.drawPath(body)
        p.end()


def eye_icon(revealed, color, size_px=16, dpr=None):
    """Crisp self-drawn vector eye / eye-off QIcon at logical SIZE_PX across DPRs."""
    s = max(12, int(size_px))
    ratios = [1.0, 2.0]
    if dpr is not None:
        r_cur = round(max(1.0, float(dpr)), 2)
        if r_cur not in ratios:
            ratios.append(r_cur)

    ic = QIcon()
    ink = QColor(color)
    sw = max(1.4, s * 0.095)
    cx, cy = s / 2.0, s / 2.0
    rx = s * 0.38
    ry = s * 0.24
    eye = QPainterPath()
    eye.moveTo(cx - rx, cy)
    eye.quadTo(QPointF(cx, cy - ry * 1.45), QPointF(cx + rx, cy))
    eye.quadTo(QPointF(cx, cy + ry * 1.45), QPointF(cx - rx, cy))
    pupil_r = s * 0.135

    for r in ratios:
        px_sz = max(12, int(round(s * r)))
        actual_r = px_sz / float(s)
        img = QImage(px_sz, px_sz, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.scale(actual_r, actual_r)
        p.setPen(QPen(ink, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(eye)

        if revealed:
            p.setBrush(ink)
            p.drawEllipse(QPointF(cx, cy), pupil_r, pupil_r)
            # Diagonal strike line for "hide password"
            p.setPen(QPen(ink, sw * 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            d = s * 0.30
            p.drawLine(QPointF(cx - d, cy + d), QPointF(cx + d, cy - d))
        else:
            p.drawEllipse(QPointF(cx, cy), pupil_r, pupil_r)
        p.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(actual_r)
        ic.addPixmap(pm)
    return ic
