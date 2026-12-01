"""Pictures of the Registry Editor, drawn (no image files) except the app icon (the user's set
picture carried in icons/app: appicon.py): the computer, closed / open folders, and the two value marks of the classic regedit ("ab" for
strings, "011 / 110" for numbers). Sizes in device pixels; drawn on a 16-unit grid."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF


def _ui_family():
    """The shell's UI font by role (nfua_common.fonts), never a fixed family name."""
    try:
        from nfua_common import fonts
        return fonts.family("ui")
    except Exception:              # noqa: BLE001  a broken roles file: Qt's default sans
        return "Sans Serif"


def _img(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    return img


def _p(img, size, aa=None):
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, size >= 24 if aa is None else aa)
    p.scale(size / 16.0, size / 16.0)
    return p


def icon_image(size):
    """The app icon (slot regedit.app): the user's set picture carried in icons/app (appicon.py)."""
    import appicon
    return appicon.image(size)


def app_icon():
    import appicon
    return appicon.qicon()


def computer_image(size):
    img = _img(size)
    p = _p(img, size)
    p.setPen(QPen(QColor("#1d2a36"), 0.7))
    p.setBrush(QColor("#2f3a45"))
    p.drawRect(QRectF(1.5, 2.5, 13, 8.5))
    g = QLinearGradient(0, 3, 0, 10)
    g.setColorAt(0, QColor("#8fd0fb"))
    g.setColorAt(1, QColor("#2c7fc8"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawRect(QRectF(2.5, 3.5, 11, 6.5))
    p.setBrush(QColor("#8d97a1"))
    p.drawRect(QRectF(6.5, 11, 3, 1.6))
    p.drawRect(QRectF(4, 12.6, 8, 1.2))
    p.end()
    return img


def folder_image(size, open_=False):
    img = _img(size)
    p = _p(img, size)
    edge = QPen(QColor("#b88a1c"), 0.6)
    p.setPen(edge)
    p.setBrush(QColor("#e8b740"))
    p.drawPolygon(QPolygonF([QPointF(1, 3), QPointF(6, 3), QPointF(7.5, 4.5), QPointF(15, 4.5), QPointF(15, 13.5),
                             QPointF(1, 13.5)]))
    if open_:
        p.setBrush(QColor("#ffd970"))
        p.drawPolygon(QPolygonF([QPointF(3, 6.5), QPointF(16, 6.5), QPointF(14, 13.5), QPointF(1, 13.5)]))
    else:
        p.setBrush(QColor("#ffd34f"))
        p.drawRect(QRectF(1, 6, 14, 7.5))
    p.end()
    return img


def value_image(size, kind):
    """kind 'sz': regedit's red "ab" mark; 'num': the blue-green 011 / 110 mark."""
    img = _img(size)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, False)
    s = size / 16.0
    p.setPen(QPen(QColor("#9a9a9a"), max(1, round(s))))
    p.setBrush(QColor("#ffffff"))
    p.drawRect(QRectF(0.5 * s, 1.5 * s, 14.5 * s, 13 * s))
    if kind == "sz":
        f = QFont(_ui_family())
        f.setPixelSize(max(6, round(10 * s)))
        f.setBold(True)
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        p.setFont(f)
        p.setPen(QColor("#c4161c"))
        p.drawText(QRectF(0, 1 * s, 16 * s, 14 * s), Qt.AlignmentFlag.AlignCenter, "ab")
    else:
        f = QFont(_ui_family())
        f.setPixelSize(max(5, round(6.2 * s)))
        f.setBold(True)
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        p.setFont(f)
        p.setPen(QColor("#1260a8"))
        p.drawText(QRectF(0, 2 * s, 16 * s, 6.2 * s), Qt.AlignmentFlag.AlignCenter, "011")
        p.setPen(QColor("#138a5a"))
        p.drawText(QRectF(0, 8 * s, 16 * s, 6.2 * s), Qt.AlignmentFlag.AlignCenter, "110")
    p.end()
    return img


def icon(img):
    return QIcon(QPixmap.fromImage(img))


class Set:
    """The icons at one size (device pixels)."""

    def __init__(self, size):
        self.size = size
        self.computer = icon(computer_image(size))
        self.folder = icon(folder_image(size))
        self.folder_open = icon(folder_image(size, True))
        self.sz = icon(value_image(size, "sz"))
        self.num = icon(value_image(size, "num"))

    def for_value(self, val):
        if val is None:
            return self.sz
        return self.num if val.reg_type() in ("REG_DWORD", "REG_QWORD") else self.sz
