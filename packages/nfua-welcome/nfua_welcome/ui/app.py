"""The Welcome window (PyQt6, model B: Qt's own scaling off, sizes x the session scale).

Centered elevated rounded card (~860x600 logical px, responsive down to 1366x768) over a dimmed
`nfua-crimson-chevron-4k` wallpaper backdrop. Steps: optional Internet (auto-skipped when online),
1 Keyboard, 2 Look & Style, 3 Apps & Extras, plus a "You're all set!" summary card. Nothing
outside the window changes before Finish.
"""
import os
import signal
import threading
import time

from PyQt6.QtCore import QObject, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                             QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout, QWidget)

from nfua_common import assets, brand, cli, instance, scale, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, DISPLAY_NAME, extras, finish, gpu, keyboard, marker, network, restore, safety, starter, studio
from . import look

SOCK = instance.socket_path(APP)
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
STEPS = (("network", "Internet", "welcome.network"), ("keyboard", "Keyboard", "welcome.keyboard"),
         ("look", "Look & Style", "welcome.look"), ("extras", "Apps & Extras", "welcome.extras"))
IDX_WORKING = len(STEPS)
IDX_DONE = len(STEPS) + 1
ROLE_ID = int(Qt.ItemDataRole.UserRole) + 1
ROLE_VAR = int(Qt.ItemDataRole.UserRole) + 2
ROLE_IN_USE = int(Qt.ItemDataRole.UserRole) + 3
_manifest = []
_WP_CACHE = {}


def slot_pixmap(slot, size, colour=None, draw=None):
    """The slot's picture for the logical `size`, drawn `draw` device pixels big (default: size)."""
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        r = _manifest[0].resolve(slot, size)
        return qassets.pixmap(r, draw or size, colour=colour or look.C.get("text"))
    except Exception:
        return None


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("welcome.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


def _load_scaled_image(path, w, h):
    """Load and center-crop/cover-scale an image to WxH pixels (cached)."""
    if not path or not os.path.isfile(path) or w <= 0 or h <= 0:
        return None
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, w, h)
    except OSError:
        return None
    if key in _WP_CACHE:
        return _WP_CACHE[key]
    r = QImageReader(path)
    r.setAutoTransform(True)
    img = r.read()
    if img.isNull():
        return None
    scaled = img.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    x = max(0, (scaled.width() - w) // 2)
    y = max(0, (scaled.height() - h) // 2)
    pm = QPixmap.fromImage(scaled.copy(x, y, w, h))
    if len(_WP_CACHE) > 24:
        _WP_CACHE.clear()
    _WP_CACHE[key] = pm
    return pm


_MNEMONIC = int(Qt.TextFlag.TextShowMnemonic) | int(Qt.TextFlag.TextHideMnemonic)


def amp(text):
    """TEXT for a button or check box: a '&' in it is shown, not taken as an access key."""
    return str(text).replace("&", "&&")


class KeyStyle(accesskeys.Style):
    """The library's access-key style, keeping '&' visible on labels without a buddy."""

    def drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role):
        if not int(text_flags) & _MNEMONIC:
            from PyQt6.QtWidgets import QProxyStyle
            return QProxyStyle.drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role)
        return super().drawItemText(painter, rect, text_flags, palette, enabled, text, *role)


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, name="plain"):
    b = QPushButton(text)
    b.setObjectName(name)
    return b


class Worker(QObject):
    """A slow job off the window's thread; the answer comes back on the main thread."""
    done = pyqtSignal(object, object)

    def __init__(self, owner):
        super().__init__()
        self.threads, self.owner = [], owner
        self.done.connect(self.deliver)

    def deliver(self, cb, res):
        from PyQt6 import sip
        if sip.isdeleted(self.owner):
            return
        cb(res)

    def run(self, fn, cb):
        def go():
            try:
                res = fn()
            except Exception as e:
                res = {"error": "%s" % e}
            self.done.emit(cb, res)
        th = threading.Thread(target=go, daemon=True)
        self.threads = [x for x in self.threads if x.is_alive()] + [th]
        th.start()
        return th


# ---------------------------------------------------------------------------- visual cards
class ModeTile(QAbstractButton):
    """Compact rounded card previewing Light or Dark mode."""

    def __init__(self, mode, text, lk):
        super().__init__()
        self.mode, self.text_, self.lk = mode, text, lk
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(lk.px(124), lk.px(78))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)

    def paintEvent(self, _e):
        px = self.lk.px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = look.table(self.mode)
        acc = QColor(look.C["accent"])
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(QColor(look.C["tile"]))
        pen = QPen(acc if self.isChecked() else QColor(look.C["tile_line"]))
        pen.setWidth(px(2) if self.isChecked() else max(1, px(1)))
        p.setPen(pen)
        p.drawRoundedRect(r, px(8), px(8))
        scr = QRectF(px(10), px(8), self.width() - px(20), px(42))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["stage"]))
        p.drawRoundedRect(scr, px(4), px(4))
        p.fillRect(QRectF(scr.left(), scr.bottom() - px(7), scr.width(), px(7)), QColor(t["card_footer"]))
        p.fillRect(QRectF(scr.left() + px(3), scr.bottom() - px(5), px(4), px(4)), acc)
        win = QRectF(scr.left() + px(14), scr.top() + px(7), scr.width() * 0.58, px(24))
        p.fillRect(win, QColor(t["card"]))
        p.fillRect(QRectF(win.left(), win.top(), win.width(), px(5)), acc)
        p.setPen(QColor(look.C["text"]))
        p.setFont(self.lk.font(11, bold=self.isChecked()))
        p.drawText(QRectF(0, px(52), self.width(), px(22)), int(Qt.AlignmentFlag.AlignCenter), self.text_)
        p.end()


DESKTOP_STYLE_TOOLTIP = "Pairs taskbar layout and Start menu layout — mix & match anytime in Settings → Personalisation → Start"


class StyleCard(QAbstractButton):
    """Visual Desktop Look card (Classic Desktop / Modern Centered)."""

    def __init__(self, info, lk):
        super().__init__()
        self.style_id = info["id"]
        self.title_ = info["title"]
        self.sub_ = info["subtitle"]
        self.startmenu_layout = info.get("startmenu_layout", info["id"])
        self.lk = lk
        self.corner_radius = 0
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(lk.px(260))
        self.setFixedHeight(lk.px(102))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(self.title_)
        self.setToolTip(info["desc"])

    def set_corner_radius(self, radius):
        r = int(radius or 0)
        if self.corner_radius != r:
            self.corner_radius = r
            self.update()

    def paintEvent(self, _e):
        px = self.lk.px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        acc = QColor(look.C["accent"])
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(QColor(look.C["panel"]))
        pen = QPen(acc if self.isChecked() else QColor(look.C["panel_line"]))
        pen.setWidth(px(2) if self.isChecked() else max(1, px(1)))
        p.setPen(pen)
        p.drawRoundedRect(r, px(10), px(10))

        # Mini desktop preview
        scr = QRectF(px(12), px(8), self.width() - px(24), px(52))
        p.setPen(QPen(QColor(look.C["panel_line"]), max(1, px(1))))
        p.setBrush(QColor(look.C["stage"]))
        p.drawRoundedRect(scr, px(5), px(5))

        # Window frame inside preview, reflecting live corner_radius (0 / 4 / 8 / 12 px)
        if self.style_id == "classic":
            win = QRectF(scr.left() + px(56), scr.top() + px(5), scr.width() - px(74), px(31))
        else:
            win = QRectF(scr.left() + px(24), scr.top() + px(5), scr.width() - px(48), px(31))
        win_r = {0: 0, 4: px(3), 8: px(6), 12: px(9)}.get(
            self.corner_radius, px(max(0, round(self.corner_radius * 0.75))) if self.corner_radius else 0)
        clip = QPainterPath()
        if win_r > 0:
            clip.addRoundedRect(win, win_r, win_r)
        else:
            clip.addRect(win)
        p.save()
        p.setClipPath(clip)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(look.C["card"]))
        p.drawRect(win)
        tb = QRectF(win.left(), win.top(), win.width(), px(8))
        p.setBrush(acc if self.isChecked() else QColor(look.C["pill_border"]))
        p.drawRect(tb)

        # Window control dots on right
        dots = 3
        d_sz = px(3)
        d_gap = px(3)
        x0 = win.right() - px(5) - (dots * d_sz + (dots - 1) * d_gap)
        p.setBrush(QColor("#ffffff"))
        for k in range(dots):
            p.drawEllipse(QRectF(x0 + k * (d_sz + d_gap), win.top() + px(2.5), d_sz, d_sz))
        p.restore()
        p.setPen(QPen(QColor(look.C["panel_line"]), max(1, px(1))))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if win_r > 0:
            p.drawRoundedRect(win, win_r, win_r)
        else:
            p.drawRect(win)

        # Taskbar strip at bottom of mini screen
        p.setPen(Qt.PenStyle.NoPen)
        bar = QRectF(scr.left(), scr.bottom() - px(9), scr.width(), px(9))
        p.setBrush(QColor(look.C["card_footer"]))
        p.drawRect(bar)
        ic_sz = px(5)
        ic_gap = px(3)
        count = 4
        if self.style_id == "classic":
            bx = bar.left() + px(5)
        else:
            total = count * ic_sz + (count - 1) * ic_gap
            bx = bar.center().x() - total / 2
        for k in range(count):
            p.setBrush(acc if k == 0 else QColor(look.C["text_dim"]))
            ir = QRectF(bx + k * (ic_sz + ic_gap), bar.top() + px(2), ic_sz, ic_sz)
            if k == 0:
                p.drawRect(ir)
            else:
                p.drawRoundedRect(ir, px(1), px(1))

        # Mini Start menu preview above Start button (Classic 2-column vs Modern Grid)
        sm_border = acc if self.isChecked() else QColor(look.C["panel_line"])
        if self.startmenu_layout == "classic":
            sm = QRectF(scr.left() + px(5), bar.top() - px(30), px(42), px(29))
            lw = px(25)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(look.C["card"]))
            p.drawRect(QRectF(sm.left(), sm.top(), lw, sm.height()))
            p.setBrush(QColor(look.C["panel"]))
            p.drawRect(QRectF(sm.left() + lw, sm.top(), sm.width() - lw, sm.height()))
            # Left column: app list rows
            for row_i in range(4):
                ry = sm.top() + px(4) + row_i * px(6)
                p.setBrush(acc if row_i == 0 else QColor(look.C["text_dim"]))
                p.drawRect(QRectF(sm.left() + px(3), ry, px(3), px(3)))
                p.setBrush(QColor(look.C["pill_border"]))
                p.drawRect(QRectF(sm.left() + px(8), ry + px(0.5), px(13), px(2)))
            # Right column: places + bottom power stub
            for row_i in range(3):
                ry = sm.top() + px(4) + row_i * px(5.5)
                p.setBrush(QColor(look.C["text_dim"]))
                p.drawRect(QRectF(sm.left() + lw + px(3), ry, px(10), px(2)))
            p.setBrush(acc if self.isChecked() else QColor(look.C["pill_border"]))
            p.drawRect(QRectF(sm.left() + lw + px(4), sm.bottom() - px(6), px(9), px(3)))
            # Column divider + crisp frame
            p.setPen(QPen(QColor(look.C["panel_line"]), max(1, px(1))))
            p.drawLine(QRectF(sm.left() + lw, sm.top(), 0, sm.height()).topLeft(),
                       QRectF(sm.left() + lw, sm.bottom(), 0, 0).topLeft())
            p.setPen(QPen(sm_border, max(1, px(1))))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sm)
        else:
            sm_w, sm_h = px(58), px(27)
            sm = QRectF(scr.center().x() - sm_w / 2.0, bar.top() - sm_h - px(1), sm_w, sm_h)
            p.setPen(QPen(sm_border, max(1, px(1))))
            p.setBrush(QColor(look.C["card"]))
            p.drawRoundedRect(sm, px(4), px(4))
            # Top search pill
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(look.C["pill_bg"]))
            p.drawRoundedRect(QRectF(sm.left() + px(6), sm.top() + px(3.5), sm.width() - px(12), px(3.5)),
                              px(1.5), px(1.5))
            # 4x2 grid of pinned app tiles
            tile_sz = px(6)
            gx_gap, gy_gap = px(4), px(3)
            cols, rows = 4, 2
            grid_w = cols * tile_sz + (cols - 1) * gx_gap
            gx0 = sm.center().x() - grid_w / 2.0
            gy0 = sm.top() + px(9.5)
            for rr in range(rows):
                for cc in range(cols):
                    p.setBrush(acc if (rr == 0 and cc == 0) else QColor(look.C["text_dim"] if rr == 0 else look.C["pill_border"]))
                    p.drawRoundedRect(QRectF(gx0 + cc * (tile_sz + gx_gap), gy0 + rr * (tile_sz + gy_gap),
                                             tile_sz, tile_sz), px(1.5), px(1.5))

        # Title + subtitle
        p.setPen(QColor(look.C["heading"] if self.isChecked() else look.C["text"]))
        p.setFont(self.lk.font(11, bold=True))
        p.drawText(QRectF(px(12), px(64), self.width() - px(24), px(17)),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.title_)
        p.setPen(QColor(look.C["text_dim"]))
        p.setFont(self.lk.font(9))
        p.drawText(QRectF(px(12), px(81), self.width() - px(24), px(16)),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.sub_)
        p.end()


FOLDER_STYLE_TOOLTIP = "Sets both folder icons and Settings icons — customize separately in Settings"


class FolderStyleTile(QAbstractButton):
    """Compact tile with a crisp mini folder icon preview (Classic / Rounded vs Esports).

    The tile's own corner radius reflects the style: rounded (7 px) for Classic / Rounded,
    strictly sharp square (0 px) for Esports.
    """

    def __init__(self, folder_id, title, lk):
        from PyQt6.QtGui import QFontMetrics
        super().__init__()
        self.folder_id = folder_id
        self.title_ = title
        self.lk = lk
        self.border_radius = 0 if folder_id == "esports" else 7
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        text_w = QFontMetrics(lk.font(11, bold=True)).horizontalAdvance(title)
        w = max(lk.px(116), lk.px(42) + text_w + lk.px(14))
        self.setFixedSize(w, lk.px(44))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Icon and folder style " + title)
        self.setToolTip(FOLDER_STYLE_TOOLTIP)

    def paintEvent(self, _e):
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QPolygonF
        px = self.lk.px
        p = QPainter(self)
        acc = QColor(look.C["accent"])
        bw = px(2) if self.isChecked() else max(1, px(1))
        p.setBrush(QColor(look.C["tile"]))
        pen = QPen(acc if self.isChecked() else QColor(look.C["tile_line"]))
        pen.setWidth(bw)
        p.setPen(pen)
        if self.border_radius > 0:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            half = max(1.0, bw / 2.0)
            r = QRectF(half, half, self.width() - 2.0 * half, self.height() - 2.0 * half)
            rad = px(self.border_radius)
            p.drawRoundedRect(r, rad, rad)
        else:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            p.setPen(pen)
            half = bw / 2.0
            r = QRectF(half, half, self.width() - bw, self.height() - bw)
            p.drawRect(r)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Mini folder icon on the left
        fx, fy = px(10), (self.height() - px(22)) / 2.0
        fw, fh = px(26), px(22)
        if self.folder_id == "esports":
            # Sharp chamfered dark + accent esports folder
            cut = px(4)
            tab = QPolygonF([
                QPointF(fx + cut, fy),
                QPointF(fx + fw * 0.44, fy),
                QPointF(fx + fw * 0.56, fy + px(4)),
                QPointF(fx + fw, fy + px(4)),
                QPointF(fx + fw, fy + px(8)),
                QPointF(fx, fy + px(8)),
                QPointF(fx, fy + cut),
            ])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(acc)
            p.drawPolygon(tab)
            body = QPolygonF([
                QPointF(fx, fy + px(6)),
                QPointF(fx + fw, fy + px(6)),
                QPointF(fx + fw, fy + fh - cut),
                QPointF(fx + fw - cut, fy + fh),
                QPointF(fx, fy + fh),
            ])
            p.setBrush(QColor("#1a1e28"))
            p.setPen(QPen(QColor("#4c566a"), max(1, px(1))))
            p.drawPolygon(body)
            p.setPen(QPen(acc, max(1, px(1.5))))
            p.drawLine(QPointF(fx + px(3), fy + px(9)), QPointF(fx + fw - px(3), fy + px(9)))
        else:
            # Classic warm rounded golden yellow folder
            p.setPen(Qt.PenStyle.NoPen)
            tab = QPainterPath()
            tab.moveTo(fx, fy + px(3))
            tab.quadTo(fx, fy, fx + px(3), fy)
            tab.lineTo(fx + fw * 0.42, fy)
            tab.lineTo(fx + fw * 0.56, fy + px(4))
            tab.lineTo(fx + fw - px(2), fy + px(4))
            tab.quadTo(fx + fw, fy + px(4), fx + fw, fy + px(6))
            tab.lineTo(fx + fw, fy + px(9))
            tab.lineTo(fx, fy + px(9))
            tab.closeSubpath()
            p.setBrush(QColor("#e3940f"))
            p.drawPath(tab)
            body = QRectF(fx, fy + px(6), fw, fh - px(6))
            p.setBrush(QColor("#fdd868"))
            p.setPen(QPen(QColor("#d48b0c"), max(1, px(1))))
            p.drawRoundedRect(body, px(3), px(3))

        p.setPen(QColor(look.C["heading"] if self.isChecked() else look.C["text"]))
        p.setFont(self.lk.font(11, bold=self.isChecked()))
        p.drawText(QRectF(px(42), 0, self.width() - px(48), self.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.title_)
        p.end()


class WallpaperCard(QAbstractButton):
    """5 bundled 4K wallpaper thumbnail selector."""

    def __init__(self, info, lk):
        super().__init__()
        self.wp_id = info["id"]
        self.wp_title = info["title"]
        self.wp_path = info["path"]
        self.lk = lk
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(lk.px(122), lk.px(80))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Wallpaper " + self.wp_title)
        self.setToolTip("%s — %s" % (self.wp_title, info["subtitle"]))

    def paintEvent(self, _e):
        px = self.lk.px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        acc = QColor(look.C["accent"])
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(QColor(look.C["panel"]))
        pen = QPen(acc if self.isChecked() else QColor(look.C["panel_line"]))
        pen.setWidth(px(2) if self.isChecked() else max(1, px(1)))
        p.setPen(pen)
        p.drawRoundedRect(r, px(8), px(8))

        tw, th = self.width() - px(10), px(48)
        thumb = _load_scaled_image(self.wp_path, max(1, tw), max(1, th))
        tr = QRectF(px(5), px(5), tw, th)
        clip = QPainterPath()
        clip.addRoundedRect(tr, px(5), px(5))
        p.save()
        p.setClipPath(clip)
        if thumb is not None:
            p.drawPixmap(tr.toRect(), thumb)
        else:
            p.fillRect(tr, QColor(look.C["stage"]))
        p.restore()
        p.setPen(QColor(look.C["heading"] if self.isChecked() else look.C["text_dim"]))
        p.setFont(self.lk.font(9, bold=self.isChecked()))
        p.drawText(QRectF(px(4), px(56), self.width() - px(8), px(20)),
                   int(Qt.AlignmentFlag.AlignCenter), self.wp_title)
        p.end()


class Swatch(QAbstractButton):
    def __init__(self, colour, lk):
        super().__init__()
        self.colour, self.lk = colour, lk
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(lk.px(28), lk.px(28))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Accent colour %s" % colour)
        self.setToolTip(colour)

    def paintEvent(self, _e):
        px = self.lk.px
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        inner = r.adjusted(px(3), px(3), -px(3), -px(3))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.colour))
        p.drawEllipse(inner)
        if self.isChecked() or self.hasFocus():
            pen = QPen(QColor(look.C["text"]))
            pen.setWidth(max(1, px(2)))
            if not self.isChecked():
                pen.setStyle(Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(px(1), px(1), -px(1), -px(1)))
        if self.isChecked():
            pen = QPen(QColor("#ffffff"))
            pen.setWidth(max(1, px(2)))
            p.setPen(pen)
            c = inner.center()
            p.drawLine(QRectF(c.x() - px(5), c.y(), px(3), px(3)).topLeft(),
                       QRectF(c.x() - px(2), c.y() + px(3), 0, 0).topLeft())
            p.drawLine(QRectF(c.x() - px(2), c.y() + px(3), 0, 0).topLeft(),
                       QRectF(c.x() + px(5), c.y() - px(4), 0, 0).topLeft())
        p.end()


class Combo(QComboBox):
    """A combo box whose arrow is drawn at the window's scale."""

    def __init__(self, lk):
        super().__init__()
        self.lk = lk

    def paintEvent(self, e):
        super().paintEvent(e)
        px = self.lk.px
        p = QPainter(self)
        w = px(20)
        r = self.rect().adjusted(self.width() - w - px(1), px(1) + 1, -px(1) - 1, -px(1) - 1)
        p.fillRect(r, QColor(look.C["field"]))
        pen = QPen(QColor(look.C["text"] if self.isEnabled() else look.C["text_disabled"]))
        pen.setWidth(max(1, px(1)))
        p.setPen(pen)
        c = r.center()
        a = px(4)
        p.drawLine(c.x() - a, c.y() - a // 2, c.x(), c.y() + a // 2)
        p.drawLine(c.x(), c.y() + a // 2, c.x() + a, c.y() - a // 2)
        p.end()


# ---------------------------------------------------------------------------- the window
class Wizard(QWidget):
    NET_SCAN_POLL_MS = 2000
    NET_SCAN_TIMEOUT = 24.0

    def __init__(self, lk, first_sign_in=False):
        super().__init__()
        self.lk = lk
        self.first = first_sign_in
        self.gate_text = safety.gate()
        self.worker = Worker(self)
        self.painted = False
        self.step = 0
        self.skipped = set()
        self.net_state = None
        self.net_auto_skipped = False
        self.net_user_opened = False
        self.net_checked_once = False
        self.net_busy = False
        self.net_poll_inflight = False
        self.net_poll_gen = 0
        self._net_hidden = False
        self._net_closed = False
        self.net_scan_deadline = None
        self.net_scan_timed_out = False
        self.net_poll_timer = QTimer(self)
        self.net_poll_timer.setInterval(self.NET_SCAN_POLL_MS)
        self.net_poll_timer.timeout.connect(self._net_auto_poll)
        self.kb_state = None
        self.kb_active = []            # [(lay, var)] backing visual layout pills
        self.kb_cat = {"layouts": [], "variants": {}, "switch": []}
        self.look_state = None
        self.extras_state = None
        self.starter_state = None
        self.gpu_state = None
        self.chosen_browser = None
        self.restore_state = None
        self.restore_busy = False
        self.restore_created_id = None
        self.ready = {"network": False, "keyboard": False, "look": False, "extras": False, "gpu": False}
        self.result = None
        self.busy = False
        self.chosen_mode = None
        self.chosen_accent = None
        self.chosen_style = None
        self.chosen_wallpaper = None
        self.chosen_folder_icons = None
        self.chosen_corner_radius = None
        self.backdrop_path = studio.default_wallpaper_path()
        self.closing_ok = False
        look.MODE["accent"] = None
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName("stage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.build()
        self.go(0)
        self.load_states()

    # ------------------------------------------------------------ backdrop paint
    def paintEvent(self, e):
        p = QPainter(self)
        pm = _load_scaled_image(self.backdrop_path, self.width(), self.height())
        if pm is not None:
            p.drawPixmap(0, 0, pm)
            scrim = QColor(238, 242, 248, 188) if look.MODE["now"] == "light" else QColor(10, 12, 18, 176)
            p.fillRect(self.rect(), scrim)
        else:
            p.fillRect(self.rect(), QColor(look.C["stage"]))
        p.end()
        super().paintEvent(e)
        self.painted = True

    # ------------------------------------------------------------ layout
    def build(self):
        px = self.lk.px
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(20), px(16), px(20), px(16))
        outer.setSpacing(px(8))
        outer.addStretch(1)

        row_mid = QHBoxLayout()
        row_mid.setContentsMargins(0, 0, 0, 0)
        row_mid.addStretch(1)

        self.card = QFrame()
        self.card.setObjectName("card")
        self.card.setFixedWidth(px(860))
        self.card.setMaximumHeight(px(640))
        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)

        if self.gate_text:
            b = label("Preview only. " + self.gate_text, "banner", wrap=True)
            card_lay.addWidget(b)

        header = QFrame()
        header.setObjectName("cardHeader")
        top = QHBoxLayout(header)
        top.setContentsMargins(px(28), px(14), px(28), px(14))
        top.setSpacing(px(8))
        self.hello = label("Welcome to %s" % brand.OS_NAME, "hello")
        top.addWidget(self.hello)
        top.addStretch(1)
        self.step_labels = []
        self.step_items = []
        for i, (_k, name, _slot) in enumerate(STEPS):
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, px(4), 0)
            hl.setSpacing(0)
            lb = label("%d  %s" % (i + 1, name), "stepOff")
            hl.addWidget(lb)
            self.step_labels.append(lb)
            self.step_items.append(holder)
            top.addWidget(holder)
        top.addStretch(1)
        self.skip_all_btn = QPushButton("Skip setup")
        self.skip_all_btn.setObjectName("link")
        self.skip_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_all_btn.clicked.connect(self.skip_setup)
        sp = self.skip_all_btn.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        self.skip_all_btn.setSizePolicy(sp)
        top.addWidget(self.skip_all_btn)
        card_lay.addWidget(header)

        body = QWidget()
        body.setObjectName("page")
        body.setFixedWidth(px(780))
        col = QVBoxLayout(body)
        col.setContentsMargins(0, px(18), 0, px(12))
        col.setSpacing(px(8))

        self.gpu_banner = QFrame()
        self.gpu_banner.setObjectName("gpuBanner")
        gb = QVBoxLayout(self.gpu_banner)
        gb.setContentsMargins(px(12), px(8), px(12), px(8))
        gb.setSpacing(px(4))
        self.gpu_banner_title = label("NVIDIA graphics driver is not active", "gpuTitle", wrap=True)
        gb.addWidget(self.gpu_banner_title)
        self.gpu_banner_body = label("", wrap=True)
        gb.addWidget(self.gpu_banner_body)
        grow = QHBoxLayout()
        grow.setSpacing(px(8))
        self.gpu_devmgr_btn = button("Open Device Manager...")
        self.gpu_devmgr_btn.setAccessibleName("Open Device Manager")
        self.gpu_devmgr_btn.clicked.connect(self.open_gpu_devmgr)
        self.gpu_guide_btn = button("Driver setup guide...")
        self.gpu_guide_btn.setAccessibleName("Driver setup guide")
        self.gpu_guide_btn.clicked.connect(self.show_gpu_guide)
        grow.addWidget(self.gpu_devmgr_btn)
        grow.addWidget(self.gpu_guide_btn)
        grow.addStretch(1)
        gb.addLayout(grow)
        self.gpu_note = label("", "dim", wrap=True)
        self.gpu_note.hide()
        gb.addWidget(self.gpu_note)
        self.gpu_banner.setVisible(False)
        col.addWidget(self.gpu_banner)

        hero = QHBoxLayout()
        hero.setSpacing(px(12))
        self.icon = QLabel()
        self.icon.setFixedSize(px(40), px(40))
        hero.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        htxt = QVBoxLayout()
        htxt.setSpacing(px(2))
        self.title = label("", "h1", wrap=True)
        self.sub = label("", "sub", wrap=True)
        htxt.addWidget(self.title)
        htxt.addWidget(self.sub)
        hero.addLayout(htxt, 1)
        col.addLayout(hero)

        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        self.pages.currentChanged.connect(lambda idx: self._stop_net_poll() if idx != 0 else None)
        self.pages.addWidget(self.page_network())
        self.pages.addWidget(self.page_keyboard())
        self.pages.addWidget(self.page_look())
        self.pages.addWidget(self.page_extras())
        self.pages.addWidget(self.page_working())
        self.pages.addWidget(self.page_done())
        col.addWidget(self.pages, 1)

        body_wrap = QHBoxLayout()
        body_wrap.setContentsMargins(px(40), 0, px(40), 0)
        body_wrap.addWidget(body)
        card_lay.addLayout(body_wrap, 1)

        bottom = QFrame()
        bottom.setObjectName("bottom")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(px(28), px(12), px(28), px(14))
        self.plan_btn = QPushButton("What Finish will do...")
        self.plan_btn.setObjectName("link")
        self.plan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plan_btn.clicked.connect(self.show_plan)
        bl.addWidget(self.plan_btn)
        bl.addStretch(1)
        self.back_btn = button("&Back")
        self.back_btn.clicked.connect(self.back)
        self.skip_btn = button("S&kip this step")
        self.skip_btn.clicked.connect(self.skip_step)
        self.next_btn = button("&Next", "primary")
        self.next_btn.setDefault(True)
        self.next_btn.clicked.connect(self.next)
        for b in (self.back_btn, self.skip_btn, self.next_btn):
            b.setMinimumWidth(px(108))
            bl.addSpacing(px(8))
            bl.addWidget(b)
        card_lay.addWidget(bottom)

        row_mid.addWidget(self.card)
        row_mid.addStretch(1)
        outer.addLayout(row_mid)
        outer.addStretch(1)

    def scroller(self, inner):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        inner.setObjectName("page")
        sa.setWidget(inner)
        return sa

    def resizeEvent(self, e):
        super().resizeEvent(e)
        px = self.lk.px
        avail_w = max(px(520), self.width() - px(40))
        avail_h = max(px(420), self.height() - px(32))
        self.card.setFixedWidth(min(px(860), avail_w))
        self.card.setFixedHeight(min(px(620), avail_h))
        inner_w = max(px(440), self.card.width() - px(80))
        self.pages.parentWidget().setFixedWidth(inner_w)

    # ------------------------------------------------------------ step 0: internet / wi-fi
    def page_network(self):
        px = self.lk.px
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, px(6), 0)
        v.setSpacing(px(8))
        self.net_status = label("Checking your internet connection...", "dim", wrap=True)
        v.addWidget(self.net_status)
        v.addWidget(label("Wi-Fi networks:", "h2"))
        self.net_list = QListWidget()
        self.net_list.setFixedHeight(px(140))
        self.net_list.setAccessibleName("Wi-Fi networks")
        self.net_list.currentItemChanged.connect(lambda *_: self.net_picked())
        self.net_list.itemClicked.connect(lambda _i: self.net_picked())
        self.net_list.itemDoubleClicked.connect(lambda _i: self.net_connect())
        v.addWidget(self.net_list)
        self.net_pass_row = QWidget()
        pr = QHBoxLayout(self.net_pass_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(px(8))
        self.net_pass_label = label("&Password:")
        self.net_pass = QLineEdit()
        self.net_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.net_pass.setPlaceholderText("Enter Wi-Fi password")
        self.net_pass.setAccessibleName("Wi-Fi password")
        self.net_pass.returnPressed.connect(self.net_connect)
        self.net_pass_label.setBuddy(self.net_pass)
        pr.addWidget(self.net_pass_label)
        pr.addWidget(self.net_pass, 1)
        v.addWidget(self.net_pass_row)
        act = QHBoxLayout()
        act.setSpacing(px(8))
        self.net_connect_btn = button("&Connect", "primary")
        self.net_connect_btn.setAccessibleName("Connect to Wi-Fi network")
        self.net_connect_btn.setEnabled(False)
        self.net_connect_btn.clicked.connect(self.net_connect)
        self.net_refresh_btn = button("&Refresh")
        self.net_refresh_btn.setAccessibleName("Refresh Wi-Fi networks")
        self.net_refresh_btn.clicked.connect(self.net_refresh)
        self.net_open_btn = button("Open Network &Settings...")
        self.net_open_btn.setAccessibleName("Open Network Settings")
        self.net_open_btn.clicked.connect(self.open_network_settings)
        act.addWidget(self.net_connect_btn)
        act.addWidget(self.net_refresh_btn)
        act.addStretch(1)
        act.addWidget(self.net_open_btn)
        v.addLayout(act)
        self.net_note = label("", "dim", wrap=True)
        self.net_note.hide()
        v.addWidget(self.net_note)
        v.addStretch(1)
        return self.scroller(w)

    def _set_label_state(self, lbl, text, style):
        lbl.setObjectName(style)
        lbl.setText(text)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)

    def _stop_net_poll(self):
        if self.net_poll_timer.isActive():
            self.net_poll_timer.stop()

    def _net_may_poll(self):
        return self.step == 0 and not self._net_hidden and not self._net_closed and not self.closing_ok

    def _net_can_scan(self, res):
        if not res or res.get("online") is not False:
            return False
        return bool(res.get("wifi_available") and res.get("wifi_enabled") and not (res.get("networks") or []))

    def _apply_empty_wifi_scan_state(self):
        """Update calm scanning vs timeout status for empty Wi-Fi results; return True if polling should continue."""
        if self.net_scan_deadline is None and not self.net_scan_timed_out:
            self.net_scan_deadline = time.monotonic() + self.NET_SCAN_TIMEOUT
        if (not self.net_scan_timed_out and self.net_scan_deadline is not None
                and time.monotonic() < self.net_scan_deadline):
            self._set_label_state(self.net_status, "Scanning for Wi-Fi networks...", "dim")
            return True
        self.net_scan_timed_out = True
        self._stop_net_poll()
        self._set_label_state(self.net_status,
                              "No Wi-Fi networks were found yet. Try Refresh or open Network Settings.", "dim")
        return False

    def _net_auto_poll(self):
        if not self._net_may_poll():
            self._stop_net_poll()
            return
        if self.net_scan_deadline is not None and time.monotonic() >= self.net_scan_deadline:
            self.net_scan_timed_out = True
            self._stop_net_poll()
            if self._net_can_scan(self.net_state):
                self._apply_empty_wifi_scan_state()
            return
        if self.net_busy or self.net_poll_inflight:
            return
        self.net_poll_inflight = True
        self.net_poll_gen += 1
        gen = self.net_poll_gen
        self.worker.run(network.now, lambda res, g=gen: self._net_poll_done(res, g))

    def _net_poll_done(self, res, gen=None):
        if gen is not None and gen != self.net_poll_gen:
            return
        self.net_poll_inflight = False
        if self.net_busy or self._net_closed or self.closing_ok:
            self._stop_net_poll()
            return
        self.net_loaded(res)

    def net_picked(self):
        it = self.net_list.currentItem()
        if it is None:
            self.net_pass_row.setEnabled(False)
            self.net_connect_btn.setEnabled(False)
            return
        ssid = it.data(ROLE_ID) or ""
        sec = (it.data(ROLE_VAR) or "").strip()
        in_use = bool(it.data(ROLE_IN_USE))
        secured = network.is_secured_security(sec)
        can_pass = bool(ssid) and secured and not in_use and not self.net_busy
        self.net_pass_row.setEnabled(can_pass)
        self.net_connect_btn.setEnabled(bool(ssid) and not in_use and not self.net_busy)
        if can_pass and self.step == 0:
            self.net_pass.setFocus()

    def net_refresh(self):
        if self.net_busy:
            return
        self._stop_net_poll()
        self.net_poll_gen += 1
        self.net_poll_inflight = False
        self.net_busy = True
        self.net_scan_timed_out = False
        self.net_scan_deadline = time.monotonic() + self.NET_SCAN_TIMEOUT
        self.net_refresh_btn.setEnabled(False)
        self.net_connect_btn.setEnabled(False)
        self._set_label_state(self.net_note, "Scanning for Wi-Fi networks...", "dim")
        self.net_note.show()
        self.worker.run(lambda: network.now(rescan=True), self.net_refreshed)

    def net_refreshed(self, res):
        self.net_busy = False
        self.net_refresh_btn.setEnabled(True)
        self.net_note.hide()
        if self._net_closed or self.closing_ok:
            self._stop_net_poll()
            return
        self.net_loaded(res)

    def net_connect(self):
        if self.net_busy:
            return
        it = self.net_list.currentItem()
        if it is None:
            return
        ssid = it.data(ROLE_ID)
        if not ssid or bool(it.data(ROLE_IN_USE)):
            return
        sec = (it.data(ROLE_VAR) or "").strip()
        secured = network.is_secured_security(sec)
        pw = self.net_pass.text() if secured else None
        if secured and not pw:
            self._set_label_state(self.net_note, "Please enter the Wi-Fi password for %s." % ssid, "warn")
            self.net_note.show()
            self.net_pass.setFocus()
            return
        if self.gate_text:
            self._set_label_state(self.net_note, self.gate_text, "warn")
            self.net_note.show()
            return
        self._stop_net_poll()
        self.net_poll_gen += 1
        self.net_poll_inflight = False
        self.net_busy = True
        self.net_connect_btn.setEnabled(False)
        self.net_refresh_btn.setEnabled(False)
        self.net_pass_row.setEnabled(False)
        self._set_label_state(self.net_note, "Connecting to %s..." % ssid, "dim")
        self.net_note.show()

        def job():
            r = network.connect(ssid, pw)
            st = network.now() if r.get("ok") else None
            return {"conn": r, "state": st}
        self.worker.run(job, self.net_connected)

    def net_connected(self, res):
        self.net_busy = False
        self.net_refresh_btn.setEnabled(True)
        self.net_pass.clear()
        conn = res.get("conn") if "conn" in res else {"ok": False, "error": res.get("error", "Failed to connect")}
        self.net_last = conn
        if conn.get("ok"):
            self._set_label_state(self.net_note, "Connected to %s." % conn.get("ssid", ""), "good")
            self.net_note.show()
            if res.get("state"):
                self.net_loaded(res["state"])
            else:
                self.worker.run(network.now, self.net_loaded)
        else:
            self._set_label_state(self.net_note, conn.get("error") or "Could not connect.", "warn")
            self.net_note.show()
            self.net_picked()

    def open_network_settings(self):
        try:
            r = network.open_settings()
        except safety.Refused as e:
            r = {"ok": False, "error": str(e)}
        self.net_open_last = r
        self._set_label_state(self.net_note,
                              "Network Settings is open." if r.get("ok")
                              else (r.get("error") or "Network Settings did not start."),
                              "dim" if r.get("ok") else "warn")
        self.net_note.show()

    def net_loaded(self, res):
        self.net_state = res
        self.net_list.clear()
        nets = res.get("networks") or []
        row_h = self.lk.px(32)
        for n in nets:
            sec = n.get("security") or "Open"
            sig = int(n.get("signal") or 0)
            in_use = bool(n.get("in_use"))
            tag = "Connected" if in_use else ("%s, %d%%" % (sec, sig))
            it = QListWidgetItem("%s  (%s)" % (n["ssid"], tag))
            it.setData(ROLE_ID, n["ssid"])
            it.setData(ROLE_VAR, sec)
            it.setData(ROLE_IN_USE, in_use)
            it.setSizeHint(QSize(0, row_h))
            self.net_list.addItem(it)
        if nets:
            self.net_list.setCurrentRow(0)
        self.net_picked()
        self.net_open_btn.setEnabled(bool(res.get("network_app", True)))
        online = res.get("online")
        scanning = False
        if online is True:
            self._stop_net_poll()
            self.net_scan_deadline = None
            self.net_scan_timed_out = False
            self._set_label_state(self.net_status, "Connected to the Internet.", "good")
        elif online is False:
            if not res.get("wifi_available"):
                self._stop_net_poll()
                self._set_label_state(self.net_status,
                                      "You are offline. Check your network cable or open Network Settings.", "warn")
            elif not res.get("wifi_enabled"):
                self._stop_net_poll()
                self._set_label_state(self.net_status,
                                      "You are offline. Wi-Fi is turned off — open Network Settings to turn it on.",
                                      "warn")
            elif not nets:
                scanning = self._apply_empty_wifi_scan_state()
            else:
                self._stop_net_poll()
                self.net_scan_deadline = None
                self.net_scan_timed_out = False
                self._set_label_state(self.net_status,
                                      "You are offline. Pick a Wi-Fi network below or open Network Settings.", "warn")
        else:
            self._stop_net_poll()
            self._set_label_state(self.net_status, res.get("error") or "NetworkManager is not running.", "dim")
        self.ready["network"] = True
        self.update_offline_banner()
        if not self.net_checked_once:
            self.net_checked_once = True
            if not self.net_user_opened and (online is True or not res.get("available")):
                self._stop_net_poll()
                self.net_auto_skipped = True
                self.skipped.add("network")
                if self.step == 0:
                    self.go(1)
                    return
        if scanning and self._net_may_poll():
            if not self.net_poll_timer.isActive():
                self.net_poll_timer.start()
        else:
            self._stop_net_poll()
        self.update_step_bar()
        self.update_buttons()

    def show_network_step(self):
        self.net_user_opened = True
        self.net_auto_skipped = False
        self.go(0)

    # ------------------------------------------------------------ step 1: keyboard
    def page_keyboard(self):
        px = self.lk.px
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, px(6), 0)
        v.setSpacing(px(8))

        head = QHBoxLayout()
        head.addWidget(label("Active keyboard layouts", "h2"))
        head.addWidget(label("(first is primary at sign-in)", "small"))
        head.addStretch(1)
        self.kb_info_btn = QPushButton("i")
        self.kb_info_btn.setObjectName("infoBtn")
        self.kb_info_btn.setFixedSize(px(22), px(22))
        self.kb_info_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.kb_info_btn.setAccessibleName("Keyboard autostart details")
        self.kb_info_btn.clicked.connect(lambda: self.kb_note.setVisible(not self.kb_note.isVisible()))
        self.kb_info_btn.hide()
        head.addWidget(self.kb_info_btn)
        v.addLayout(head)

        self.kb_pills_host = QWidget()
        self.kb_pills_lay = QHBoxLayout(self.kb_pills_host)
        self.kb_pills_lay.setContentsMargins(0, 0, 0, 0)
        self.kb_pills_lay.setSpacing(px(8))
        self.kb_pills_lay.addStretch(1)
        v.addWidget(self.kb_pills_host)

        self.kb_note = label("", "dim", wrap=True)
        self.kb_note.hide()
        v.addWidget(self.kb_note)

        # Searchable layout picker (popular-first, custom noise stripped)
        srow = QHBoxLayout()
        srow.setSpacing(px(8))
        self.kb_search = QLineEdit()
        self.kb_search.setPlaceholderText("Search language or country to add a layout...")
        self.kb_search.setAccessibleName("Search layouts")
        self.kb_search.setClearButtonEnabled(True)
        self.kb_search.textChanged.connect(self.kb_filter)
        self.kb_add_btn = button("+ &Add layout")
        self.kb_add_btn.clicked.connect(self.kb_add)
        srow.addWidget(self.kb_search, 1)
        srow.addWidget(self.kb_add_btn)
        v.addLayout(srow)

        self.kb_all = QListWidget()
        self.kb_all.setFixedHeight(px(110))
        self.kb_all.setAccessibleName("All layouts")
        self.kb_all.itemDoubleClicked.connect(lambda _i: self.kb_add())
        v.addWidget(self.kb_all)

        # Switch-key segmented selector + full combo
        sw = QHBoxLayout()
        sw.setSpacing(px(6))
        self.kb_switch_label = label("&Switch layouts with:")
        sw.addWidget(self.kb_switch_label)
        self.kb_seg_btns = {}
        for opt_id, opt_name in (("grp:alt_shift_toggle", "Alt+Shift"),
                                 ("grp:ctrl_shift_toggle", "Ctrl+Shift"),
                                 ("grp:win_space_toggle", "Super+Space")):
            sb = QPushButton(opt_name)
            sb.setObjectName("segBtn")
            sb.setCheckable(True)
            sb.setCursor(Qt.CursorShape.PointingHandCursor)
            sb.clicked.connect(lambda _c=False, k=opt_id: self._pick_switch_seg(k))
            self.kb_seg_btns[opt_id] = sb
            sw.addWidget(sb)
        self.kb_switch = Combo(self.lk)
        self.kb_switch_label.setBuddy(self.kb_switch)
        self.kb_switch.setMinimumWidth(px(180))
        self.kb_switch.currentIndexChanged.connect(lambda _i: self._sync_switch_segs())
        sw.addWidget(self.kb_switch)
        sw.addStretch(1)
        v.addLayout(sw)

        # Live keyboard typing test box
        self.kb_test = QLineEdit()
        self.kb_test.setPlaceholderText("Type here to test your keyboard...")
        self.kb_test.setAccessibleName("Keyboard test box")
        v.addWidget(self.kb_test)

        self.kb_system = QCheckBox("Also make these the &default for the sign-in screen and new users")
        v.addWidget(self.kb_system)
        self.kb_system_note = label("This changes the whole computer, not only your account, and asks for the "
                                    "administrator password.", "warn", wrap=True)
        self.kb_system_note.setVisible(False)
        self.kb_system.toggled.connect(self.kb_system_note.setVisible)
        v.addWidget(self.kb_system_note)
        self.kb_loading = label("Reading your keyboard settings...", "dim")
        v.addWidget(self.kb_loading)
        v.addStretch(1)
        return self.scroller(w)

    def _pick_switch_seg(self, opt_id):
        idx = self.kb_switch.findData(opt_id)
        if idx >= 0:
            self.kb_switch.setCurrentIndex(idx)
        self._sync_switch_segs()

    def _sync_switch_segs(self):
        cur = self.kb_switch.currentData()
        en = self.kb_switch.isEnabled()
        for k, b in self.kb_seg_btns.items():
            b.setEnabled(en)
            b.setChecked(cur == k)

    def _rebuild_kb_pills(self):
        px = self.lk.px
        while self.kb_pills_lay.count():
            it = self.kb_pills_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        multi = len(self.kb_active) > 1
        for idx, (lay, var) in enumerate(self.kb_active):
            pill = QFrame()
            pill.setObjectName("layoutPill")
            pill.setProperty("primary", "true" if idx == 0 else "false")
            pl = QHBoxLayout(pill)
            pl.setContentsMargins(px(10), px(5), px(8), px(5))
            pl.setSpacing(px(6))
            code = (lay or "").upper()
            name = keyboard.layout_name(lay, var, self.kb_cat)
            txt = "%s · %s" % (code, name) if name.lower() != code.lower() else code
            if idx == 0:
                txt += " · Primary"
            pl.addWidget(label(txt))
            if idx > 0:
                up = QPushButton("↑")
                up.setObjectName("pillAct")
                up.setToolTip("Make primary")
                up.setAccessibleName("Make %s primary" % name)
                up.setCursor(Qt.CursorShape.PointingHandCursor)
                up.clicked.connect(lambda _c=False, i=idx: self.kb_promote(i))
                pl.addWidget(up)
            if multi:
                rm = QPushButton("×")
                rm.setObjectName("pillAct")
                rm.setToolTip("Remove %s" % name)
                rm.setAccessibleName("Remove %s" % name)
                rm.setCursor(Qt.CursorShape.PointingHandCursor)
                rm.clicked.connect(lambda _c=False, i=idx: self.kb_remove_at(i))
                pl.addWidget(rm)
            pill.style().unpolish(pill)
            pill.style().polish(pill)
            self.kb_pills_lay.addWidget(pill)
        self.kb_pills_lay.addStretch(1)

    def kb_rows(self):
        return list(self.kb_active)

    def kb_item(self, lay, var):
        it = QListWidgetItem(keyboard.layout_name(lay, var, self.kb_cat))
        it.setData(ROLE_ID, lay)
        it.setData(ROLE_VAR, var)
        return it

    def kb_fill_all(self):
        self.kb_all.clear()
        for lay, _name in keyboard.ordered_layouts(self.kb_cat["layouts"]):
            self.kb_all.addItem(self.kb_item(lay, ""))
            for var, _vn in self.kb_cat["variants"].get(lay, []):
                it = self.kb_item(lay, var)
                it.setHidden(True)
                self.kb_all.addItem(it)

    def kb_filter(self, text):
        t = text.strip().lower()
        for i in range(self.kb_all.count()):
            it = self.kb_all.item(i)
            var = it.data(ROLE_VAR)
            if not t:
                it.setHidden(bool(var))
            else:
                it.setHidden(t not in it.text().lower() and t != it.data(ROLE_ID))
        for i in range(self.kb_all.count()):
            if not self.kb_all.item(i).isHidden():
                self.kb_all.setCurrentRow(i)
                break

    def kb_add(self):
        it = self.kb_all.currentItem()
        if it is None or it.isHidden():
            return
        row = (it.data(ROLE_ID), it.data(ROLE_VAR) or "")
        if row in self.kb_active:
            return
        if len(self.kb_active) >= 4:
            QMessageBox.information(self, DISPLAY_NAME, "Four layouts is the most the keyboard can switch between.")
            return
        self.kb_active.append(row)
        self._rebuild_kb_pills()

    def kb_remove_at(self, idx):
        if 0 <= idx < len(self.kb_active) and len(self.kb_active) > 1:
            del self.kb_active[idx]
            self._rebuild_kb_pills()

    def kb_promote(self, idx):
        if 0 < idx < len(self.kb_active):
            row = self.kb_active.pop(idx)
            self.kb_active.insert(0, row)
            self._rebuild_kb_pills()

    def kb_loaded(self, res):
        if "error" in res and "state" not in res:
            self.kb_loading.setText("Could not read the keyboard settings: %s" % res["error"])
            return
        self.kb_state, self.kb_cat = res["state"], res["cat"]
        self.kb_fill_all()
        self.kb_active = [(lay, var) for lay, var in zip(*keyboard.start_layouts(self.kb_state)) if lay]
        if not self.kb_active:
            self.kb_active = [("us", "")]
        self._rebuild_kb_pills()

        self.kb_switch.clear()
        cur = self.kb_state["switch"]
        self.kb_switch.addItem("Keep (%s)" % (keyboard.switch_label(cur) if cur else "none"), keyboard.KEEP)
        for k, n in keyboard.SWITCH_KEYS:
            self.kb_switch.addItem(n, k)
        self.kb_switch.addItem("No switch key", keyboard.NONE)

        notes = []
        others = self.kb_state["other_switcher"]
        if others:
            self.kb_switch.setEnabled(False)
            notes.append("%s already switches your layouts, so Welcome leaves the switch key alone."
                         % ", ".join(o["name"] for o in others))
        tools = [o["name"] for o in self.kb_state["others"] if o["kind"] == "tool"]
        if tools:
            notes.append("Also started at sign-in, and may set layouts again: %s." % ", ".join(tools))
        plain_note = "\n".join(notes)
        self.kb_note.setText(plain_note)
        self.kb_note.setVisible(False)
        self.kb_info_btn.setVisible(bool(notes))
        self.kb_info_btn.setToolTip(plain_note)
        self._sync_switch_segs()
        self.kb_loading.setVisible(False)
        self.ready["keyboard"] = True
        self.update_buttons()

    def kb_choice(self):
        if not self.kb_state or "keyboard" in self.skipped:
            return None
        rows = self.kb_rows()
        s = self.kb_state["session"]
        sw = self.kb_switch.currentData() or keyboard.KEEP
        if self.kb_state["other_switcher"]:
            sw = keyboard.KEEP
        same = [r[0] for r in rows] == s["layouts"] and [r[1] for r in rows] == s["variants"]
        if same and sw == keyboard.KEEP and not self.kb_system.isChecked():
            return None
        return {"layouts": [r[0] for r in rows], "variants": [r[1] for r in rows], "switch": sw,
                "system": self.kb_system.isChecked()}

    # ------------------------------------------------------------ step 2: look & style
    def page_look(self):
        px = self.lk.px
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, px(6), 0)
        v.setSpacing(px(7))

        shead = QHBoxLayout()
        shead.setSpacing(px(8))
        self.desktop_style_label = label("Desktop style", "h2")
        self.desktop_style_label.setToolTip(DESKTOP_STYLE_TOOLTIP)
        shead.addWidget(self.desktop_style_label)
        self.desktop_style_hint = label("(mix & match anytime in Settings → Personalisation → Start)", "small")
        self.desktop_style_hint.setToolTip(DESKTOP_STYLE_TOOLTIP)
        shead.addWidget(self.desktop_style_hint)
        shead.addStretch(1)
        v.addLayout(shead)
        srow = QHBoxLayout()
        srow.setSpacing(px(10))
        self.style_cards = {}
        for info in studio.STYLES:
            sc = StyleCard(info, self.lk)
            sc.clicked.connect(lambda _c=False, sid=info["id"]: self.pick_style(sid))
            self.style_cards[info["id"]] = sc
            srow.addWidget(sc, 1)
        self.style_cards["classic"].setChecked(True)
        v.addLayout(srow)

        # Mode + Accent side by side cleanly
        mid = QHBoxLayout()
        mid.setSpacing(px(16))
        mcol = QVBoxLayout()
        mcol.setSpacing(px(6))
        mcol.addWidget(label("Appearance", "h2"))
        mrow = QHBoxLayout()
        mrow.setSpacing(px(8))
        self.tiles = {}
        for m, t in (("dark", "Dark"), ("light", "Light")):
            tile = ModeTile(m, t, self.lk)
            tile.clicked.connect(lambda _c=False, m=m: self.pick_mode(m))
            self.tiles[m] = tile
            mrow.addWidget(tile)
        mcol.addLayout(mrow)
        mid.addLayout(mcol)

        acol = QVBoxLayout()
        acol.setSpacing(px(6))
        acol.addWidget(label("Accent colour", "h2"))
        grid = QGridLayout()
        grid.setSpacing(px(4))
        self.swatches = []
        for i, c in enumerate(studio.ACCENTS):
            sw = Swatch(c, self.lk)
            sw.clicked.connect(lambda _c=False, c=c: self.pick_accent(c))
            self.swatches.append(sw)
            grid.addWidget(sw, i // 8, i % 8)
        grid.setColumnStretch(8, 1)
        acol.addLayout(grid)
        self.accent_surfaces = QCheckBox("Accent colour on &taskbar and title bars")
        acol.addWidget(self.accent_surfaces)
        mid.addLayout(acol, 1)
        v.addLayout(mid)

        # Icon & folder style + Window corners side by side cleanly
        bot = QHBoxLayout()
        bot.setSpacing(px(16))
        fcol = QVBoxLayout()
        fcol.setSpacing(px(6))
        self.folder_style_label = label("Icon & folder style", "h2")
        self.folder_style_label.setToolTip(FOLDER_STYLE_TOOLTIP)
        fcol.addWidget(self.folder_style_label)
        frow = QHBoxLayout()
        frow.setSpacing(px(8))
        self.folder_tiles = {}
        for info in studio.FOLDER_STYLES:
            ft = FolderStyleTile(info["id"], info["title"], self.lk)
            ft.clicked.connect(lambda _c=False, fid=info["id"]: self.pick_folder_style(fid))
            self.folder_tiles[info["id"]] = ft
            frow.addWidget(ft)
        fcol.addLayout(frow)
        bot.addLayout(fcol)

        ccol = QVBoxLayout()
        ccol.setSpacing(px(6))
        ccol.addWidget(label("Window corners", "h2"))
        crow = QHBoxLayout()
        crow.setSpacing(px(6))
        self.corner_btns = {}
        for info in studio.CORNER_RADII:
            val, title = info["value"], info["title"]
            cb = QPushButton(title)
            cb.setObjectName("segBtn")
            cb.setCheckable(True)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.setAccessibleName("Window corners: " + title)
            cb.setToolTip("0 px (Square)" if val == 0 else "%d px rounded top corners" % val)
            cb.clicked.connect(lambda _c=False, r=val: self.pick_corners(r))
            self.corner_btns[val] = cb
            crow.addWidget(cb)
        crow.addStretch(1)
        ccol.addLayout(crow)
        bot.addLayout(ccol, 1)
        v.addLayout(bot)

        # 5 bundled 4K wallpapers
        self.wp_list = studio.wallpapers()
        self.wp_cards = {}
        if self.wp_list:
            v.addWidget(label("Wallpaper", "h2"))
            wrow = QHBoxLayout()
            wrow.setSpacing(px(8))
            for info in self.wp_list:
                wc = WallpaperCard(info, self.lk)
                wc.clicked.connect(lambda _c=False, wp=info: self.pick_wallpaper(wp))
                self.wp_cards[info["id"]] = wc
                wrow.addWidget(wc)
            wrow.addStretch(1)
            if studio.DEFAULT_WALLPAPER_ID in self.wp_cards:
                self.wp_cards[studio.DEFAULT_WALLPAPER_ID].setChecked(True)
            v.addLayout(wrow)

        self.look_note = label("", "dim", wrap=True)
        self.look_note.hide()
        v.addWidget(self.look_note)
        v.addStretch(1)
        return self.scroller(w)

    def look_loaded(self, res):
        self.look_state = res
        ok = res.get("available") and not res.get("error")
        for wdg in (list(self.tiles.values()) + list(self.wp_cards.values())
                    + self.swatches + [self.accent_surfaces]):
            wdg.setEnabled(bool(ok))
        style_ok = bool(ok) or bool(res.get("startmenu_layout_available"))
        for sc in self.style_cards.values():
            sc.setEnabled(style_ok)
        fi_ok = bool(res.get("folder_icons_available")) or bool(res.get("icon_style_available"))
        for ft in self.folder_tiles.values():
            ft.setEnabled(fi_ok)
        cr_ok = bool(res.get("corner_radius_available"))
        for cb in self.corner_btns.values():
            cb.setEnabled(cr_ok)
        if not ok:
            self.look_note.setText("%s The look stays as it is; you can change it later in NFUA Studio."
                                   % (res.get("error") or "NFUA Studio did not answer."))
            self.look_note.show()
        else:
            self.accent_surfaces.setChecked(bool(res.get("accent_surfaces")))
            self.look_note.hide()
        cur = res.get("mode") or theme.mode("apps")
        for m, tile in self.tiles.items():
            tile.setChecked(m == cur)
        acc = (res.get("accent") or "").lower()
        for sw in self.swatches:
            sw.setChecked(sw.colour == acc)
        if ok:
            cur_style = res.get("style") or "classic"
        elif res.get("startmenu_layout_available"):
            cur_style = res.get("startmenu_layout") or "classic"
        else:
            cur_style = "classic"
        for sid, sc in self.style_cards.items():
            sc.setChecked(sid == cur_style)
        if res.get("folder_icons_available"):
            cur_fi = res.get("folder_icons") or "classic"
        elif res.get("icon_style_available"):
            cur_fi = "esports" if res.get("icon_style") == "sharp" else "classic"
        else:
            cur_fi = "classic"
        for fid, ft in self.folder_tiles.items():
            ft.setChecked(fid == cur_fi)
        cur_cr = res.get("corner_radius", 0)
        for val, cb in self.corner_btns.items():
            cb.setChecked(val == cur_cr)
        for sc in self.style_cards.values():
            sc.set_corner_radius(cur_cr)
        self.ready["look"] = True
        self.update_buttons()

    def pick_style(self, sid):
        self.chosen_style = sid
        for k, sc in self.style_cards.items():
            sc.setChecked(k == sid)

    def pick_folder_style(self, fid):
        self.chosen_folder_icons = fid
        for k, ft in self.folder_tiles.items():
            ft.setChecked(k == fid)

    def pick_corners(self, radius):
        self.chosen_corner_radius = int(radius)
        for val, cb in self.corner_btns.items():
            cb.setChecked(val == self.chosen_corner_radius)
        for sc in self.style_cards.values():
            sc.set_corner_radius(self.chosen_corner_radius)

    def pick_wallpaper(self, info):
        self.chosen_wallpaper = info["path"]
        self.backdrop_path = info["path"]
        for wid, wc in self.wp_cards.items():
            wc.setChecked(wid == info["id"])
        self.update()

    def pick_mode(self, m):
        self.chosen_mode = m
        for k, tile in self.tiles.items():
            tile.setChecked(k == m)
        self.preview()

    def pick_accent(self, c):
        self.chosen_accent = c
        for sw in self.swatches:
            sw.setChecked(sw.colour == c)
        self.preview()

    def preview(self):
        """This window shows the choice at once (only this window: nothing else changes yet)."""
        app = QApplication.instance()
        look.MODE["accent"] = self.chosen_accent
        f = getattr(app, "_welcome_follow", None)
        if f is not None:
            f.set_pin(self.chosen_mode or "follow")
            f.apply(True)
        self.step_icon()
        self.update()

    def look_choice(self):
        st = self.look_state or {}
        if "look" in self.skipped:
            return None
        c = {}
        studio_ok = bool(st.get("available") and not st.get("error"))
        if studio_ok:
            if self.chosen_mode and self.chosen_mode != st.get("mode"):
                c["mode"] = self.chosen_mode
            if self.chosen_accent and self.chosen_accent != (st.get("accent") or "").lower():
                c["accent"] = self.chosen_accent
            if self.accent_surfaces.isChecked() != bool(st.get("accent_surfaces")):
                c["accent_surfaces"] = self.accent_surfaces.isChecked()
            if self.chosen_wallpaper:
                c["wallpaper"] = self.chosen_wallpaper
        if self.chosen_style is not None:
            want_sm = studio.startmenu_layout_for_style(self.chosen_style)
            style_diff = studio_ok and self.chosen_style != st.get("style", "classic")
            sm_diff = bool(st.get("startmenu_layout_available")) and want_sm != st.get("startmenu_layout")
            if style_diff or sm_diff:
                c["style"] = self.chosen_style
        if (st.get("folder_icons_available") or st.get("icon_style_available")) and self.chosen_folder_icons is not None:
            want_is = studio.icon_style_for_folder_style(self.chosen_folder_icons)
            fi_diff = st.get("folder_icons_available") and self.chosen_folder_icons != st.get("folder_icons")
            is_diff = st.get("icon_style_available") and want_is != st.get("icon_style")
            if fi_diff or is_diff:
                c["folder_icons"] = self.chosen_folder_icons
        if st.get("corner_radius_available") and self.chosen_corner_radius is not None:
            if self.chosen_corner_radius != st.get("corner_radius"):
                c["corner_radius"] = self.chosen_corner_radius
        return c or None

    # ------------------------------------------------------------ step 3: extras
    def page_extras(self):
        px = self.lk.px
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, px(6), 0)
        v.setSpacing(px(8))
        self.ex_offline_banner = QFrame()
        self.ex_offline_banner.setObjectName("offlineBanner")
        ob = QVBoxLayout(self.ex_offline_banner)
        ob.setContentsMargins(px(12), px(10), px(12), px(10))
        ob.setSpacing(px(6))
        self.ex_offline_label = label("Offline — Connect to Wi-Fi. An internet connection is needed to "
                                      "download and install components.", "warn", wrap=True)
        ob.addWidget(self.ex_offline_label)
        orow = QHBoxLayout()
        orow.setSpacing(px(8))
        self.ex_wifi_btn = button("Connect to &Wi-Fi")
        self.ex_wifi_btn.setAccessibleName("Connect to Wi-Fi")
        self.ex_wifi_btn.clicked.connect(self.show_network_step)
        self.ex_net_btn = button("Network &Settings...")
        self.ex_net_btn.setAccessibleName("Network Settings")
        self.ex_net_btn.clicked.connect(self.open_network_settings)
        orow.addWidget(self.ex_wifi_btn)
        orow.addWidget(self.ex_net_btn)
        orow.addStretch(1)
        ob.addLayout(orow)
        self.ex_offline_banner.setVisible(False)
        v.addWidget(self.ex_offline_banner)
        self.ex_box = QVBoxLayout()
        self.ex_box.setSpacing(px(6))
        v.addLayout(self.ex_box)
        self.ex_note = label("Asking App Installer what is available...", "dim", wrap=True)
        v.addWidget(self.ex_note)

        self.imp_box = QFrame()
        self.imp_box.setObjectName("extraCard")
        iv = QHBoxLayout(self.imp_box)
        iv.setContentsMargins(px(12), px(10), px(12), px(10))
        iv.setSpacing(px(10))
        itxt = QVBoxLayout()
        itxt.setSpacing(px(2))
        itxt.addWidget(label("Photos and videos", "h2"))
        itxt.addWidget(label("Copy new photos and videos from a phone, camera or card into Pictures & Videos.",
                             "small", wrap=True))
        self.imp_note = label("", "dim", wrap=True)
        self.imp_note.hide()
        itxt.addWidget(self.imp_note)
        iv.addLayout(itxt, 1)
        self.imp_btn = button("Import photos and videos...")
        self.imp_btn.setAccessibleName("Import photos and videos")
        self.imp_btn.clicked.connect(self.open_import)
        iv.addWidget(self.imp_btn)
        self.imp_box.setVisible(bool(extras.import_command()))
        v.addWidget(self.imp_box)
        v.addStretch(1)
        self.ex_checks = {}
        self.app_checks = {}
        self.pack_cards = {}
        self.pack_btns = {}
        self.browser_btns = {}
        self.browser_default_pin = None
        self.browser_note = None
        self.entry_btns = {}
        return self.scroller(w)

    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
            elif it.layout() is not None:
                self._clear_layout(it.layout())

    def _build_extra_card(self, eid, title, subtitle, state="", badge_text=None):
        px = self.lk.px
        card = QFrame()
        card.setObjectName("extraCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(px(12), px(8), px(12), px(8))
        row.setSpacing(px(8))
        cb = QCheckBox(amp(title))
        cb.setAccessibleName(title)
        if state == "installed":
            cb.setChecked(True)
            cb.setEnabled(False)
            cb.setText(amp("%s (installed)" % title))
        elif state == "not available":
            cb.setEnabled(False)
            cb.setText(amp("%s (not available: %s)" % (title, subtitle or "not now")))
        else:
            self.ex_checks[eid] = cb
        col = QVBoxLayout()
        col.setSpacing(px(2))
        top_row = QHBoxLayout()
        top_row.setSpacing(px(6))
        top_row.addWidget(cb, 1)
        if badge_text and state not in ("installed", "not available"):
            b_lbl = label(badge_text, "badgeSrc")
            top_row.addWidget(b_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        col.addLayout(top_row)
        if subtitle and state != "not available":
            sub = label(subtitle, "small", wrap=True)
            sub.setContentsMargins(px(22), 0, 0, 0)
            col.addWidget(sub)
        row.addLayout(col, 1)
        return card

    def _add_extra_card(self, eid, title, subtitle, state=""):
        self.ex_box.addWidget(self._build_extra_card(eid, title, subtitle, state=state))

    def _build_app_card(self, item):
        px = self.lk.px
        card = QFrame()
        card.setObjectName("extraCard")
        if item.get("prominent") and not item.get("installed"):
            card.setProperty("prominent", "true")
            card.style().unpolish(card)
            card.style().polish(card)
        col = QVBoxLayout(card)
        col.setContentsMargins(px(10), px(8), px(10), px(8))
        col.setSpacing(px(2))
        top = QHBoxLayout()
        top.setSpacing(px(6))
        title = item["title"]
        cb = QCheckBox(amp(title))
        cb.setAccessibleName(title)
        if item.get("installed"):
            cb.setChecked(True)
            cb.setEnabled(False)
            badge = label("Installed", "badgeGood")
        else:
            self.app_checks[item["id"]] = cb
            cb.toggled.connect(lambda _on: self._sync_pack_buttons())
            if item.get("prominent"):
                badge = label("Recommended", "badgeRec")
            else:
                badge = label(item.get("source") or "", "badgeSrc")
        top.addWidget(cb, 1)
        if badge.text():
            top.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        col.addLayout(top)
        if item.get("summary"):
            sub = label(item["summary"], "small", wrap=True)
            sub.setContentsMargins(px(22), 0, 0, 0)
            col.addWidget(sub)
        return card

    def _pack_active(self, pack):
        targets = [aid for aid in pack.get("apps", ()) if aid in self.app_checks and self.app_checks[aid].isEnabled()]
        return bool(targets) and all(self.app_checks[aid].isChecked() for aid in targets)

    def _sync_pack_buttons(self):
        for pid, btn in self.pack_btns.items():
            pack = starter.PACK_MAP.get(pid)
            active = bool(pack) and self._pack_active(pack)
            btn.blockSignals(True)
            btn.setChecked(active)
            btn.blockSignals(False)
            btn.setText(amp("Selected ✓" if active else "Select pack"))
            card = self.pack_cards.get(pid)
            if card is not None:
                card.setProperty("selected", "true" if active else "false")
                card.style().unpolish(card)
                card.style().polish(card)

    def toggle_pack(self, pack_id):
        pack = starter.PACK_MAP.get(pack_id)
        if not pack:
            return
        targets = [aid for aid in pack.get("apps", ()) if aid in self.app_checks and self.app_checks[aid].isEnabled()]
        turn_on = not (bool(targets) and all(self.app_checks[aid].isChecked() for aid in targets))
        for aid in targets:
            self.app_checks[aid].setChecked(turn_on)
        self._sync_pack_buttons()

    def pick_browser(self, browser_id):
        if self.chosen_browser == browser_id:
            self.chosen_browser = None
        else:
            self.chosen_browser = browser_id
        for bid, btn in self.browser_btns.items():
            btn.blockSignals(True)
            btn.setChecked(bid == self.chosen_browser)
            btn.blockSignals(False)
        self._sync_browser_note()

    def _sync_browser_note(self):
        if self.browser_default_pin is None or self.browser_note is None:
            return
        bid = self.chosen_browser
        if not bid:
            self.browser_default_pin.setEnabled(False)
            self.browser_note.setText("Optional — pick a browser to install or set as default.")
            return
        self.browser_default_pin.setEnabled(True)
        info = starter.BROWSER_MAP.get(bid, {})
        title = info.get("title", bid)
        installed = starter.is_browser_installed(bid, self.starter_state)
        want_dp = self.browser_default_pin.isChecked()
        if installed:
            if want_dp:
                self.browser_note.setText("%s is installed — will be set as default and pinned on Finish." % title)
            else:
                self.browser_note.setText("%s is already installed." % title)
        else:
            if want_dp:
                self.browser_note.setText(
                    "%s will open in App Installer on Finish (set default & pin from Start after install)." % title
                )
            else:
                self.browser_note.setText("%s will open in App Installer on Finish." % title)

    def open_import(self):
        try:
            r = extras.open_import()
        except safety.Refused as e:
            r = {"ok": False, "error": str(e)}
        self.imp_last = r
        if r.get("ok"):
            self.imp_note.setText("Import photos and videos is open.")
        else:
            self.imp_note.setText(r.get("error") or "Import photos and videos did not start.")
        self.imp_note.show()

    def ex_loaded(self, res):
        if isinstance(res, dict) and "extras" in res and "starter" in res:
            ex_res = res["extras"]
            st_res = res["starter"]
        else:
            ex_res = res if isinstance(res, dict) else {"available": False, "components": [], "bundles": []}
            st_res = (starter.now() if ex_res.get("available")
                      else {"available": False, "packs": [], "browsers": [], "categories": []})
        self.extras_state = ex_res
        self.starter_state = st_res
        self.ex_checks = {}
        self.app_checks = {}
        self.pack_cards = {}
        self.pack_btns = {}
        self.browser_btns = {}
        self.browser_default_pin = None
        self.browser_note = None
        self.chosen_browser = None
        self._clear_layout(self.ex_box)

        if not ex_res.get("available") or ex_res.get("error"):
            self.ex_note.setText("%s Nothing to add here now; App Installer can add components later."
                                 % (ex_res.get("error") or "App Installer did not answer."))
        else:
            px = self.lk.px
            # 1. Quick Starter Packs
            packs = st_res.get("packs") or []
            if packs:
                phead = QHBoxLayout()
                phead.addWidget(label("Quick Starter Packs", "h2"))
                phead.addWidget(label("(1-click select — adjust any app below)", "small"))
                phead.addStretch(1)
                self.ex_box.addLayout(phead)
                prow = QHBoxLayout()
                prow.setSpacing(px(8))
                for p in packs:
                    card = QFrame()
                    card.setObjectName("packCard")
                    pl = QVBoxLayout(card)
                    pl.setContentsMargins(px(12), px(8), px(12), px(8))
                    pl.setSpacing(px(6))
                    pl.addWidget(label(p["title"], "h2"))
                    pl.addWidget(label(p["subtitle"], "small", wrap=True), 1)
                    btn = QPushButton(amp("Select pack"))
                    btn.setObjectName("segBtn")
                    btn.setCheckable(True)
                    btn.setAccessibleName(p["title"])
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.clicked.connect(lambda _c=False, pid=p["id"]: self.toggle_pack(pid))
                    pl.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
                    self.pack_cards[p["id"]] = card
                    self.pack_btns[p["id"]] = btn
                    prow.addWidget(card, 1)
                self.ex_box.addLayout(prow)

            # 2. Browser Picker
            browsers = st_res.get("browsers") or []
            if browsers:
                self.ex_box.addWidget(label("Web browser", "h2"))
                bcard = QFrame()
                bcard.setObjectName("extraCard")
                bv = QVBoxLayout(bcard)
                bv.setContentsMargins(px(12), px(8), px(12), px(8))
                bv.setSpacing(px(6))
                bgrid = QGridLayout()
                bgrid.setSpacing(px(6))
                for idx, b in enumerate(browsers):
                    txt = "%s (installed)" % b["title"] if b.get("installed") else b["title"]
                    btn = QPushButton(amp(txt))
                    btn.setObjectName("segBtn")
                    btn.setCheckable(True)
                    btn.setAccessibleName(b["title"])
                    btn.setToolTip("%s (%s)" % (b["summary"], b["source"]))
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.clicked.connect(lambda _c=False, bid=b["id"]: self.pick_browser(bid))
                    self.browser_btns[b["id"]] = btn
                    bgrid.addWidget(btn, idx // 3, idx % 3)
                for col_i in range(3):
                    bgrid.setColumnStretch(col_i, 1)
                bv.addLayout(bgrid)
                self.browser_default_pin = QCheckBox(amp("Set chosen browser as default and pin to taskbar"))
                self.browser_default_pin.setAccessibleName("Set chosen browser as default and pin to taskbar")
                self.browser_default_pin.setEnabled(False)
                self.browser_default_pin.toggled.connect(lambda _on: self._sync_browser_note())
                bv.addWidget(self.browser_default_pin)
                self.browser_note = label("Optional — pick a browser to install or set as default.", "dim", wrap=True)
                bv.addWidget(self.browser_note)
                self.ex_box.addWidget(bcard)

            # 3. Curated categories
            voice_comp = next((c for c in ex_res.get("components", []) if c["id"] == "voice"), None)
            used_comp_ids = set()
            for cat in st_res.get("categories") or []:
                self.ex_box.addWidget(label(cat["title"], "h2"))
                prominent_items = [it for it in cat["items"] if it.get("prominent")]
                grid_items = [it for it in cat["items"] if not it.get("prominent")]
                for it in prominent_items:
                    self.ex_box.addWidget(self._build_app_card(it))
                cards_for_grid = [self._build_app_card(it) for it in grid_items]
                if cat["id"] == "work" and voice_comp is not None:
                    used_comp_ids.add("voice")
                    cards_for_grid.append(self._build_extra_card(
                        voice_comp["id"], voice_comp["name"], voice_comp.get("detail") or "",
                        state=voice_comp.get("state", ""), badge_text="NFUA tool",
                    ))
                if cards_for_grid:
                    grid = QGridLayout()
                    grid.setSpacing(px(6))
                    for idx, card in enumerate(cards_for_grid):
                        grid.addWidget(card, idx // 2, idx % 2)
                    grid.setColumnStretch(0, 1)
                    grid.setColumnStretch(1, 1)
                    self.ex_box.addLayout(grid)

            # 4. System bundles & remaining components from nfua-install --extras --json
            rem_components = [c for c in ex_res.get("components", []) if c["id"] not in used_comp_ids]
            if ex_res.get("bundles"):
                self.ex_box.addWidget(label("Ready-made sets", "h2"))
            for b in ex_res.get("bundles", []):
                parts = [p.split(":", 1)[1] if p.startswith("apt:") else self.ex_name(p) for p in b.get("parts", [])]
                self._add_extra_card(b["id"], b["name"], ", ".join(parts))
            if rem_components:
                self.ex_box.addWidget(label("Single components", "h2"))
            for c in rem_components:
                self._add_extra_card(c["id"], c["name"], c.get("detail") or "", c.get("state", ""))
            self._sync_pack_buttons()
            self.ex_note.setText("App Installer opens after Finish with your picks and confirms before installing.")
        self.ready["extras"] = True
        self.update_buttons()

    def ex_name(self, cid):
        for c in (self.extras_state or {}).get("components", []):
            if c["id"] == cid:
                return c["name"]
        return cid

    def ex_choice(self):
        if "extras" in self.skipped:
            return None
        ids = [i for i, cb in self.ex_checks.items() if cb.isChecked() and cb.isEnabled()]
        return ids or None

    def apps_choice(self):
        if "extras" in self.skipped:
            return None
        ids = [i for i, cb in self.app_checks.items() if cb.isChecked() and cb.isEnabled()]
        return ids or None

    def browser_choice(self):
        if "extras" in self.skipped or not self.chosen_browser:
            return None
        want = bool(self.browser_default_pin and self.browser_default_pin.isChecked())
        return {"id": self.chosen_browser, "set_default": want, "pin": want}

    # ------------------------------------------------------------ working + done
    def page_working(self):
        px = self.lk.px
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(px(12))
        self.work_text = label("", "sub", wrap=True)
        self.work_bar = QProgressBar()
        self.work_bar.setRange(0, 0)
        self.work_bar.setTextVisible(False)
        self.work_bar.setFixedHeight(px(6))
        v.addWidget(self.work_bar)
        v.addWidget(self.work_text)
        v.addStretch(1)
        return w

    def page_done(self):
        px = self.lk.px
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(px(8))
        self.done_box = QVBoxLayout()
        self.done_box.setSpacing(px(8))
        v.addLayout(self.done_box)

        self.restore_box = QFrame()
        self.restore_box.setObjectName("extraCard")
        rv = QHBoxLayout(self.restore_box)
        rv.setContentsMargins(px(12), px(10), px(12), px(10))
        rv.setSpacing(px(10))
        rtxt = QVBoxLayout()
        rtxt.setSpacing(px(2))
        rtxt.addWidget(label("Initial restore point", "h2"))
        self.restore_sub = label("No restore points exist yet. Create an initial restore point now so you can "
                                 "roll back system changes later.", "small", wrap=True)
        rtxt.addWidget(self.restore_sub)
        self.restore_note = label("", "dim", wrap=True)
        self.restore_note.hide()
        rtxt.addWidget(self.restore_note)
        rv.addLayout(rtxt, 1)
        self.restore_btn = button("Create &restore point")
        self.restore_btn.setAccessibleName("Create initial restore point")
        self.restore_btn.clicked.connect(self.create_restore_point)
        rv.addWidget(self.restore_btn)
        self.restore_box.setVisible(False)
        v.addWidget(self.restore_box)

        v.addStretch(1)
        return self.scroller(w)

    def restore_loaded(self, res):
        self.restore_state = res
        self.update_restore_card()

    def update_restore_card(self):
        st = self.restore_state or {}
        show = bool(st.get("offer") or self.restore_created_id)
        self.restore_box.setVisible(show)
        if not show:
            return
        if self.restore_created_id:
            return
        if st.get("enabled"):
            self.restore_sub.setText("No restore points exist yet. Create your first restore point now "
                                     "(asks for your administrator password).")
        else:
            self.restore_sub.setText("No restore points exist yet. Turns on system protection and creates your "
                                     "first restore point (asks for your administrator password).")

    def create_restore_point(self):
        if self.restore_busy or self.restore_created_id:
            return
        if self.gate_text:
            self.restore_note.setObjectName("warn")
            self.restore_note.setText(self.gate_text)
            self.restore_note.style().unpolish(self.restore_note)
            self.restore_note.style().polish(self.restore_note)
            self.restore_note.show()
            return
        self.restore_busy = True
        self.restore_btn.setEnabled(False)
        self.restore_btn.setText("Creating...")
        self.restore_note.setObjectName("dim")
        self.restore_note.setText("Creating initial restore point...")
        self.restore_note.style().unpolish(self.restore_note)
        self.restore_note.style().polish(self.restore_note)
        self.restore_note.show()
        self.worker.run(lambda: restore.create("Initial setup"), self.restore_created)

    def restore_created(self, res):
        self.restore_busy = False
        self.restore_last = res
        if res.get("ok"):
            rid = res.get("id")
            self.restore_created_id = rid or "created"
            self.restore_btn.setText("Created")
            self.restore_btn.setEnabled(False)
            self.restore_note.setObjectName("good")
            self.restore_note.setText("Initial restore point created%s." % (" (%s)" % rid if rid else ""))
        else:
            self.restore_btn.setText("Create &restore point")
            self.restore_btn.setEnabled(True)
            self.restore_note.setObjectName("warn")
            self.restore_note.setText(res.get("error") or "Could not create restore point.")
        self.restore_note.style().unpolish(self.restore_note)
        self.restore_note.style().polish(self.restore_note)
        self.restore_note.show()

    def _add_summary_row(self, title, status_text, kind="good"):
        px = self.lk.px
        row = QFrame()
        row.setObjectName("summaryRow")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(px(14), px(10), px(14), px(10))
        rl.setSpacing(px(10))
        rl.addWidget(label(title, "h2"))
        rl.addStretch(1)
        rl.addWidget(label(status_text, kind, wrap=True))
        self.done_box.addWidget(row)

    def update_offline_banner(self):
        offline = self.net_state is not None and self.net_state.get("online") is False
        self.ex_offline_banner.setVisible(offline)

    def gpu_loaded(self, res):
        self.gpu_state = res if isinstance(res, dict) else {"warning": False}
        warn = bool(self.gpu_state.get("warning"))
        if warn:
            self.gpu_banner_body.setText(gpu.banner_message(self.gpu_state))
            has_dm = bool(self.gpu_state.get("devmgr_app"))
            self.gpu_devmgr_btn.setEnabled(has_dm)
            self.gpu_devmgr_btn.setToolTip("" if has_dm else "Device Manager (nfua-devmgr) is not installed.")
        self.gpu_banner.setVisible(warn)
        self.ready["gpu"] = True

    def open_gpu_devmgr(self):
        if self.gate_text:
            self._set_label_state(self.gpu_note, self.gate_text, "warn")
            self.gpu_note.show()
            return
        try:
            r = gpu.open_devmgr()
        except safety.Refused as e:
            r = {"ok": False, "error": str(e)}
        self.gpu_devmgr_last = r
        self._set_label_state(self.gpu_note,
                              "Device Manager is open." if r.get("ok")
                              else (r.get("error") or "Device Manager did not start."),
                              "dim" if r.get("ok") else "warn")
        self.gpu_note.show()

    def show_gpu_guide(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("NVIDIA driver setup guide")
        v = QVBoxLayout(dlg)
        t = QTextEdit()
        t.setObjectName("planText")
        t.setReadOnly(True)
        t.setPlainText(gpu.guide_text(self.gpu_state))
        t.setMinimumSize(self.lk.px(580), self.lk.px(320))
        v.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        self.gpu_guide_dialog = dlg
        dlg.open()

    # ------------------------------------------------------------ reading
    def load_states(self):
        def kb():
            return {"state": keyboard.now(), "cat": keyboard.catalog()}

        def ex():
            return {"extras": extras.now(), "starter": starter.now()}
        self.worker.run(network.now, self.net_loaded)
        self.worker.run(kb, self.kb_loaded)
        self.worker.run(studio.now, self.look_loaded)
        self.worker.run(ex, self.ex_loaded)
        self.worker.run(restore.now, self.restore_loaded)
        self.worker.run(gpu.nvidia_driver_status, self.gpu_loaded)

    # ------------------------------------------------------------ moving
    def update_step_bar(self):
        vis = [j for j in range(len(STEPS)) if not (j == 0 and self.net_auto_skipped)]
        for num, j in enumerate(vis, 1):
            self.step_labels[j].setText("%d  %s" % (num, STEPS[j][1]))
        for j, item in enumerate(self.step_items):
            item.setVisible(j in vis)
        on_step = self.step < len(STEPS)
        for j, lb in enumerate(self.step_labels):
            if on_step and j == self.step:
                obj = "stepOn"
            elif (on_step and j < self.step and j in vis) or self.step == IDX_DONE:
                obj = "stepDone"
            else:
                obj = "stepOff"
            lb.setObjectName(obj)
            lb.style().unpolish(lb)
            lb.style().polish(lb)

    def go(self, i):
        self.step = i
        if i != 0:
            self._stop_net_poll()
        elif self._net_can_scan(self.net_state):
            if self._apply_empty_wifi_scan_state() and self._net_may_poll():
                if not self.net_poll_timer.isActive():
                    self.net_poll_timer.start()
        if i < len(STEPS):
            self.pages.setCurrentIndex(i)
            key, _name, _slot = STEPS[i]
            self.title.setText({"network": "Let's get you connected",
                                "keyboard": "Language & Keyboard",
                                "look": "Look & Style",
                                "extras": "Apps & Extras"}[key])
            self.sub.setText({"network": "Pick a Wi-Fi network or open Network Settings. You can also skip this step.",
                              "keyboard": "Choose the layouts you type with and how to switch between them.",
                              "look": "Pick your desktop style, theme, wallpaper and accent colour.",
                              "extras": "Pick a starter pack, browser, or optional apps; App Installer confirms before installing."}[key])
            self.step_icon()
            if key == "extras" and self.net_state is not None and self.net_state.get("online") is False:
                self.worker.run(network.now, self.net_loaded)
        self.update_step_bar()
        self.update_buttons()
        focus = {0: (self.net_pass if self.net_pass_row.isEnabled() else self.net_list),
                 1: self.kb_search, 2: self.tiles.get("light"), 3: self.next_btn}.get(i)
        if focus is not None:
            focus.setFocus()

    def step_icon(self):
        if self.step >= len(STEPS):
            self.icon.clear()
            return
        dpr = look.crisp.screen_dpr()
        draw = max(1, int(round(self.lk.px(40) * dpr)))
        pm = slot_pixmap(STEPS[self.step][2], 40, look.C["accent"], draw=draw)
        if pm is not None and not pm.isNull():
            if dpr > 1.0:
                pm.setDevicePixelRatio(dpr)
            self.icon.setPixmap(pm)
        else:
            self.icon.clear()

    def update_buttons(self):
        i = self.step
        on_step = i < len(STEPS)
        first_idx = 1 if self.net_auto_skipped else 0
        self.back_btn.setVisible(on_step)
        self.back_btn.setEnabled(on_step and i > first_idx)
        self.skip_btn.setVisible(on_step)
        self.plan_btn.setVisible(on_step)
        self.skip_all_btn.setVisible(on_step)
        last = i == len(STEPS) - 1
        if not on_step:
            self.next_btn.setText("&Get started" if i == IDX_DONE else "&Next")
            self.next_btn.setEnabled(i == IDX_DONE)
            return
        if last:
            self.next_btn.setText("&Close preview" if self.gate_text else "&Finish")
        else:
            self.next_btn.setText("&Next")
        self.next_btn.setEnabled(True)

    def back(self):
        first_idx = 1 if self.net_auto_skipped else 0
        if first_idx < self.step < len(STEPS):
            self.go(self.step - 1)

    def skip_step(self):
        if self.step < len(STEPS):
            self.skipped.add(STEPS[self.step][0])
            self.advance()

    def next(self):
        if self.step == IDX_DONE:
            self.closing_ok = True
            self.close()
            return
        if self.step < len(STEPS):
            self.skipped.discard(STEPS[self.step][0])
            self.advance()

    def advance(self):
        if self.step < len(STEPS) - 1:
            self.go(self.step + 1)
        else:
            self.start_finish()

    def choice(self):
        return {
            "keyboard": self.kb_choice(),
            "look": self.look_choice(),
            "extras": self.ex_choice(),
            "apps": self.apps_choice(),
            "browser": self.browser_choice(),
        }

    def show_plan(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("What Finish will do")
        v = QVBoxLayout(dlg)
        t = QTextEdit()
        t.setObjectName("planText")
        t.setReadOnly(True)
        t.setPlainText("Working it out...")
        t.setMinimumSize(self.lk.px(620), self.lk.px(320))
        v.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        c, st = self.choice(), self.kb_state
        self.plan_dialog = dlg

        def got(p):
            if "error" in p and "parts" not in p:
                t.setPlainText(p["error"])
            else:
                lines = finish.text(p)
                if self.gate_text:
                    lines = [self.gate_text, ""] + lines
                t.setPlainText("\n".join(lines))
        self.worker.run(lambda: finish.plan(c, st), got)
        dlg.open()

    def skip_setup(self):
        if self.busy:
            return
        if not self.gate_text:
            r = QMessageBox.question(self, DISPLAY_NAME, "Skip the setup? Nothing is changed. You can run Welcome "
                                     "again from Settings.",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
            if r != QMessageBox.StandardButton.Yes:
                return
            try:
                finish.skip_all()
            except safety.Refused:
                pass
        self.closing_ok = True
        self.close()

    def start_finish(self):
        if self.gate_text:
            self._stop_net_poll()
            self.closing_ok = True
            self.close()
            return
        self._stop_net_poll()
        c = self.choice()
        self.busy = True
        self.pages.setCurrentIndex(IDX_WORKING)
        self.step = IDX_WORKING
        self.title.setText("Setting things up...")
        self.sub.setText("This takes a moment. Please keep this window open.")
        self.icon.clear()
        self.update_buttons()

        def note(_part, text):
            self.worker.done.emit(lambda t: self.work_text.setText(t), text)

        def job():
            return finish.run(c, on_step=note)
        self.worker.run(job, self.finished)

    def finished(self, res):
        self.busy = False
        self.result = res
        ok = res.get("ok")
        self.title.setText("You're all set!" if ok else "Almost there")
        self.sub.setText("Your %s desktop is ready." % brand.OS_NAME if ok
                         else "Some items need attention — see the summary below.")
        while self.done_box.count():
            it = self.done_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if "error" in res and "parts" not in res:
            self.done_box.addWidget(label(res["error"], "warn", wrap=True))
        parts = res.get("parts", {})
        names = {"keyboard": "Keyboard", "look": "Look & Style", "extras": "Apps & Extras"}
        for key in ("keyboard", "look", "extras"):
            r = parts.get(key)
            if r is None:
                self._add_summary_row(names[key], "Left as it was", "dim")
                continue
            if key == "keyboard":
                if r["ok"]:
                    self._add_summary_row(names[key], "Layouts & switch key applied", "good")
                for f in r["failed"]:
                    self._add_summary_row(names[key], "%s failed (%s)" % (f["what"], f["error"]), "warn")
            elif key == "look":
                if r["ok"]:
                    msg = "Applied via NFUA Studio (Roll back available)" if r.get("file") else "Look & Style applied"
                    if r.get("notes"):
                        msg += " (%s)" % "; ".join(r["notes"])
                    self._add_summary_row(names[key], msg, "good")
                else:
                    self._add_summary_row(names[key], r.get("error", "Did not apply"), "warn")
            else:
                hk = r.get("speech_hotkeys") or {}
                hk_note = " (speech shortcuts bound)" if hk.get("bound") else ""
                br = r.get("browser") or {}
                br_done = br.get("done") or []
                apps_list = r.get("apps") or []
                if not r["ok"]:
                    self._add_summary_row(names[key], r.get("error", "App Installer did not open"), "warn")
                elif r.get("ids"):
                    if r.get("handed"):
                        self._add_summary_row(names[key], "App Installer opened with your picks" + hk_note, "good")
                    else:
                        self._add_summary_row(names[key], "App Installer opened — tick: %s%s"
                                              % (", ".join(self.ex_label(i) for i in r.get("ids", [])), hk_note), "good")
                elif r.get("launched_entry"):
                    first_title = next((a["title"] for a in apps_list if a["id"] == r["launched_entry"]),
                                       r["launched_entry"])
                    self._add_summary_row(names[key], "App Installer opened on %s" % first_title, "good")
                elif br_done:
                    acts = []
                    if "default" in br_done:
                        acts.append("set as default")
                    if "pin" in br_done:
                        acts.append("pinned to taskbar")
                    self._add_summary_row(names[key], "%s (%s)" % (br.get("title", "Browser"), ", ".join(acts)), "good")
                elif r.get("apps_already"):
                    self._add_summary_row(names[key], "Selected apps are already installed", "good")
                if apps_list:
                    self._add_done_apps_card(apps_list, r.get("launched_entry"))
                for bnote in br.get("notes") or []:
                    self._add_summary_row("Browser", bnote, "dim")
        if self.restore_state is None:
            self.worker.run(restore.now, self.restore_loaded)
        else:
            self.update_restore_card()
        self.go(IDX_DONE)
        self.pages.setCurrentIndex(IDX_DONE)
        self.next_btn.setFocus()

    def ex_label(self, cid):
        for b in (self.extras_state or {}).get("bundles", []):
            if b["id"] == cid:
                return b["name"]
        return self.ex_name(cid)

    def _add_done_apps_card(self, apps_list, launched_entry=None):
        px = self.lk.px
        card = QFrame()
        card.setObjectName("extraCard")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(px(14), px(10), px(14), px(10))
        cv.setSpacing(px(6))
        cv.addWidget(label("Selected apps for App Installer", "h2"))
        self.done_apps_note = label("", "dim", wrap=True)
        self.done_apps_note.hide()
        self.entry_btns = {}
        for item in apps_list:
            aid = item["id"]
            row = QHBoxLayout()
            row.setSpacing(px(8))
            suffix = " (opened)" if aid == launched_entry else ""
            row.addWidget(label("%s%s" % (item["title"], suffix), wrap=True), 1)
            row.addWidget(label(item.get("source") or "", "badgeSrc"))
            btn = button("Open in App Installer...")
            btn.setAccessibleName("Open %s in App Installer" % item["title"])
            btn.clicked.connect(lambda _c=False, eid=aid, t=item["title"]: self.open_entry(eid, t))
            self.entry_btns[aid] = btn
            row.addWidget(btn)
            cv.addLayout(row)
        cv.addWidget(self.done_apps_note)
        self.done_box.addWidget(card)

    def open_entry(self, entry_id, title=None):
        try:
            r = starter.launch_entry(entry_id)
        except safety.Refused as e:
            r = {"ok": False, "entry": entry_id, "error": str(e)}
        self.entry_last = r
        if hasattr(self, "done_apps_note") and self.done_apps_note is not None:
            name = title or entry_id
            if r.get("ok"):
                self._set_label_state(self.done_apps_note, "App Installer opened on %s." % name, "dim")
            else:
                self._set_label_state(self.done_apps_note, r.get("error") or "App Installer did not start.", "warn")
            self.done_apps_note.show()

    # ------------------------------------------------------------ the rest
    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            return
        super().keyPressEvent(e)

    def showEvent(self, e):
        self._net_hidden = False
        super().showEvent(e)
        if not self.gate_text and not marker.exists():
            try:
                marker.write("shown")
            except (OSError, safety.Refused):
                pass
        if (self._net_may_poll() and not self.net_busy and self._net_can_scan(self.net_state)
                and not self.net_scan_timed_out):
            if self._apply_empty_wifi_scan_state() and not self.net_poll_timer.isActive():
                self.net_poll_timer.start()

    def hideEvent(self, e):
        self._net_hidden = True
        self._stop_net_poll()
        super().hideEvent(e)

    def closeEvent(self, e):
        if self.busy:
            e.ignore()
            return
        self._net_closed = True
        self.closing_ok = True
        self._stop_net_poll()
        super().closeEvent(e)

    def status(self):
        st = {"visible": self.isVisible(), "step": (STEPS[self.step][0] if self.step < len(STEPS)
                                                    else ("working" if self.step == IDX_WORKING else "done")),
              "painted": self.painted, "gate": self.gate_text, "busy": self.busy,
              "ready": dict(self.ready), "skipped": sorted(self.skipped), "marker": marker.read(),
              "first_sign_in": self.first, "result_ok": (self.result or {}).get("ok"),
              "network": {"online": (self.net_state or {}).get("online"),
                          "auto_skipped": self.net_auto_skipped,
                          "polling": self.net_poll_timer.isActive(),
                          "offline_banner": not self.ex_offline_banner.isHidden(),
                          "last": getattr(self, "net_last", None),
                          "settings_last": getattr(self, "net_open_last", None)},
              "import": {"shown": not self.imp_box.isHidden(), "last": getattr(self, "imp_last", None)},
              "starter": {"apps": self.apps_choice() or [], "browser": self.chosen_browser,
                          "entry_last": getattr(self, "entry_last", None)},
              "gpu": {"warning": bool((self.gpu_state or {}).get("warning")),
                      "banner_shown": not self.gpu_banner.isHidden(),
                      "drivers": list((self.gpu_state or {}).get("drivers") or ()),
                      "devmgr_last": getattr(self, "gpu_devmgr_last", None)},
              "restore": {"shown": not self.restore_box.isHidden(),
                          "offer": bool((self.restore_state or {}).get("offer")),
                          "created": self.restore_created_id,
                          "last": getattr(self, "restore_last", None)}}
        f = getattr(QApplication.instance(), "_welcome_follow", None)
        st.update(f.status_fields() if f is not None else theme.status_fields("apps"))
        return st


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
    """Quit at once on SIGTERM / SIGINT / SIGHUP."""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


def build(scale_factor=None, first_sign_in=False):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    from nfua_common.qt import crash
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app, style=KeyStyle(app.style().name() or "Fusion"))
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    lk = look.Look(s)
    app.setFont(lk.font())

    def restyle(_c, m):
        look.use(m)
        app.setStyleSheet(lk.qss())
        for w in app.topLevelWidgets():
            w.update()
    app._welcome_follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin="follow")
    app.setWindowIcon(app_icon())
    win = Wizard(lk, first_sign_in=first_sign_in)
    win.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    return app, win


def main(first_sign_in=False):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW", wait=8) else 1
    app, win = build(first_sign_in=first_sign_in)

    def command(line, pid):
        r = cli.serve_hook(line, {}, settings=lambda: {}, apply=lambda k, v: None, state=win.status)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            widgets.raise_window(win)
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.showFullScreen()
    widgets.raise_window(win)

    def quit_now():
        win.busy = False
        win.close()
        app.quit()
    win.wake = wake_on_signals(app, quit_now)
    app.exec()
    server.close()
    return leave.leave(0, threads=[t for t in win.worker.threads if t.is_alive()])
