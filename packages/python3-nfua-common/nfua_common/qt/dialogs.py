"""OS-wide dialog polish for PyQt6 apps (0.2.46, M-111).

Replaces stock Qt / platform message-box button dots, legacy bitmapped dialog icons, permanent
mnemonic underlines, and cramped margins with crisp vector icons, clean button styling, and
dark / light contrast tuned to `nfua_common.theme`.

    from nfua_common.qt import dialogs
    dialogs.apply_dialog_polish(app)              # dark/light auto from theme.mode("apps")
    dialogs.apply_dialog_polish(app, dark=False)  # explicit mode

Hooked automatically inside `nfua_common.qt.mode` (on mode/accent updates) and
`nfua_common.qt.crash.install`. Idempotent, wraps custom `QProxyStyle` chains safely without
double-wrapping, and preserves application style sheets.
"""

import math
import os
import re
import sys

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QIconEngine, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QGridLayout, QMessageBox, QProxyStyle, QStyle

from nfua_common import theme

_QSS_START = "/* nfua-dialog-polish-start */"
_QSS_END = "/* nfua-dialog-polish-end */"
_QSS_BLOCK_RE = re.compile(
    re.escape(_QSS_START) + r".*?" + re.escape(_QSS_END) + r"\r?\n?",
    re.DOTALL,
)


def _strip_dialog_qss(qss):
    """Remove complete, duplicate, or broken nfua-dialog-polish QSS blocks cleanly."""
    text = qss or ""
    if _QSS_START not in text and _QSS_END not in text:
        return text
    cleaned = _QSS_BLOCK_RE.sub("", text)
    out = []
    for line in cleaned.splitlines(keepends=True):
        s = line.strip()
        if s == _QSS_START or s == _QSS_END:
            continue
        out.append(line)
    return "".join(out)


def _prepend_dialog_qss(cur, block):
    """Prepend `block` BEFORE `cur` so app-specific QMessageBox rules override `dialog_qss`."""
    rest = _strip_dialog_qss(cur)
    if not rest or not rest.strip():
        return block
    if rest.startswith("\n"):
        return block + rest
    return block + "\n" + rest

_MSG_ICONS = {
    QStyle.StandardPixmap.SP_MessageBoxQuestion: "question",
    QStyle.StandardPixmap.SP_MessageBoxInformation: "info",
    QStyle.StandardPixmap.SP_MessageBoxWarning: "warning",
    QStyle.StandardPixmap.SP_MessageBoxCritical: "critical",
}


def _rounded_triangle(cx, cy, radius):
    """Smooth rounded-corner equilateral-like triangle path for warning badges."""
    pts = [
        QPointF(cx, cy - radius * 0.96),
        QPointF(cx + radius * 0.94, cy + radius * 0.78),
        QPointF(cx - radius * 0.94, cy + radius * 0.78),
    ]
    corner = radius * 0.22
    path = QPainterPath()
    for i in range(3):
        p_prev = pts[(i - 1) % 3]
        p_curr = pts[i]
        p_next = pts[(i + 1) % 3]
        v1 = QPointF(p_prev.x() - p_curr.x(), p_prev.y() - p_curr.y())
        v2 = QPointF(p_next.x() - p_curr.x(), p_next.y() - p_curr.y())
        l1 = math.hypot(v1.x(), v1.y()) or 1.0
        l2 = math.hypot(v2.x(), v2.y()) or 1.0
        a = QPointF(p_curr.x() + v1.x() / l1 * corner, p_curr.y() + v1.y() / l1 * corner)
        b = QPointF(p_curr.x() + v2.x() / l2 * corner, p_curr.y() + v2.y() / l2 * corner)
        if i == 0:
            path.moveTo(a)
        else:
            path.lineTo(a)
        path.quadTo(p_curr, b)
    path.closeSubpath()
    return path


class _VectorIconEngine(QIconEngine):
    """HiDPI vector icon engine for NFUA message-box standard pixmaps."""

    def __init__(self, kind, accent):
        super().__init__()
        self.kind = kind
        self.accent = accent

    def clone(self):
        return _VectorIconEngine(self.kind, self.accent)

    def paint(self, painter, rect, mode, state):
        s = float(min(rect.width(), rect.height()))
        if s <= 1.0:
            return
        cx = rect.x() + rect.width() / 2.0
        cy = rect.y() + rect.height() / 2.0
        r = s * 0.44
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.kind == "warning":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#f5b400"))
            painter.drawPath(_rounded_triangle(cx, cy + s * 0.03, r))
            ink = QColor("#1a1a1a")
            sw = max(1.6, s * 0.095)
            painter.setPen(QPen(ink, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(cx, cy - s * 0.14), QPointF(cx, cy + s * 0.09))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            dot_r = max(1.0, s * 0.056)
            painter.drawEllipse(QPointF(cx, cy + s * 0.23), dot_r, dot_r)
        elif self.kind == "critical":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.DARK["critical"]))
            painter.drawEllipse(QPointF(cx, cy), r, r)
            sw = max(1.6, s * 0.095)
            d = s * 0.175
            painter.setPen(QPen(QColor("#ffffff"), sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            painter.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))
        elif self.kind == "info":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.accent))
            painter.drawEllipse(QPointF(cx, cy), r, r)
            fg = QColor("#ffffff")
            painter.setBrush(fg)
            dot_r = max(1.0, s * 0.058)
            painter.drawEllipse(QPointF(cx, cy - s * 0.19), dot_r, dot_r)
            sw = max(1.6, s * 0.095)
            painter.setPen(QPen(fg, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(cx, cy - s * 0.04), QPointF(cx, cy + s * 0.22))
        else:  # question
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.accent))
            painter.drawEllipse(QPointF(cx, cy), r, r)
            fg = QColor("#ffffff")
            sw = max(1.6, s * 0.092)
            pen = QPen(fg, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            q = QPainterPath()
            arc_r = s * 0.125
            q.moveTo(cx - arc_r, cy - s * 0.13)
            q.arcTo(QRectF(cx - arc_r, cy - s * 0.255, 2.0 * arc_r, 2.0 * arc_r), 180.0, -225.0)
            q.cubicTo(
                QPointF(cx + arc_r * 0.45, cy + s * 0.02),
                QPointF(cx, cy + s * 0.03),
                QPointF(cx, cy + s * 0.095),
            )
            painter.drawPath(q)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fg)
            dot_r = max(1.0, s * 0.056)
            painter.drawEllipse(QPointF(cx, cy + s * 0.235), dot_r, dot_r)
        painter.restore()

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size, mode, state, scale):
        dpr = max(1.0, float(scale))
        lw = max(1, int(size.width()))
        lh = max(1, int(size.height()))
        pw = max(1, int(round(lw * dpr)))
        ph = max(1, int(round(lh * dpr)))
        img = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        img.setDevicePixelRatio(dpr)
        p = QPainter(img)
        self.paint(p, QRectF(0, 0, lw, lh).toRect(), mode, state)
        p.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return pm


def _unwrap_stylesheet_style(style):
    """Return the underlying real QStyle if Qt wrapped it in an internal QStyleSheetStyle."""
    cur = style
    seen = set()
    while cur is not None and cur.metaObject().className() == "QStyleSheetStyle":
        if id(cur) in seen:
            return None
        seen.add(id(cur))
        cur = next((c for c in cur.children() if isinstance(c, QStyle)), None)
    return cur


def _chain_has_accesskeys(style):
    ak = sys.modules.get("nfua_common.qt.accesskeys")
    if ak is None:
        return False, None
    cur = style
    seen = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ak.Style):
            return True, ak
        cur = cur.baseStyle() if isinstance(cur, QProxyStyle) else None
    return False, ak


def _find_dialog_style(style):
    cur = _unwrap_stylesheet_style(style)
    seen = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, NfuaDialogStyle):
            return cur
        cur = cur.baseStyle() if isinstance(cur, QProxyStyle) else None
    return None


class NfuaDialogStyle(QProxyStyle):
    """Lightweight QProxyStyle giving all NFUA dialogs clean vector icons and button rules."""

    def __init__(self, base=None, dark=True, scale=1.0):
        target = _unwrap_stylesheet_style(base) if isinstance(base, QStyle) else base
        if target is None:
            super().__init__("Fusion")
        else:
            super().__init__(target)
        self.dark = bool(dark)
        self.scale = max(1.0, float(scale or 1.0))
        self._icons = {}
        self._icons_accent = None

    def _px(self, v):
        return max(1, int(round(v * self.scale)))

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_DialogButtonBox_ButtonsHaveIcons:
            return 0
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            has_ak, ak = _chain_has_accesskeys(self.baseStyle())
            if has_ak:
                return super().styleHint(hint, option, widget, returnData)
            if ak is not None and ak.shown():
                return 1
            return 0
        return super().styleHint(hint, option, widget, returnData)

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PixelMetric.PM_MessageBoxIconSize:
            return self._px(36)
        return super().pixelMetric(metric, option, widget)

    def standardIcon(self, standardIcon, option=None, widget=None):
        kind = _MSG_ICONS.get(standardIcon)
        if kind is not None:
            acc = theme.accent()
            if acc != self._icons_accent:
                self._icons.clear()
                self._icons_accent = acc
            icon = self._icons.get(kind)
            if icon is None:
                icon = QIcon(_VectorIconEngine(kind, acc))
                self._icons[kind] = icon
            return icon
        return super().standardIcon(standardIcon, option, widget)

    def polish(self, target):
        res = super().polish(target)
        if isinstance(target, QMessageBox):
            if not target.property("_nfua_layout_polished"):
                target.setProperty("_nfua_layout_polished", True)
                lay = target.layout()
                if lay is not None:
                    lay.setContentsMargins(self._px(22), self._px(20), self._px(22), self._px(18))
                    if isinstance(lay, QGridLayout):
                        lay.setHorizontalSpacing(self._px(16))
                        lay.setVerticalSpacing(self._px(14))
                    else:
                        lay.setSpacing(self._px(14))
                box = target.findChild(QDialogButtonBox)
                if box is not None:
                    box.setCenterButtons(False)
            app = QApplication.instance()
            app_qss = (app.styleSheet() or "") if app is not None else ""
            if _QSS_START in app_qss:
                cur = target.styleSheet() or ""
                if (_QSS_START in cur or _QSS_END in cur) and not target.property("_nfua_polishing_qss"):
                    stripped = _strip_dialog_qss(cur)
                    if stripped != cur:
                        target.setProperty("_nfua_polishing_qss", True)
                        try:
                            target.setStyleSheet(stripped)
                        finally:
                            target.setProperty("_nfua_polishing_qss", False)
            elif not target.property("_nfua_polishing_qss"):
                cur = target.styleSheet() or ""
                acc = theme.accent()
                if (_QSS_START not in cur
                        or target.property("_nfua_qss_dark") != self.dark
                        or target.property("_nfua_qss_accent") != acc):
                    block = "%s\n%s\n%s" % (_QSS_START, dialog_qss(dark=self.dark, scale=self.scale), _QSS_END)
                    new_qss = _prepend_dialog_qss(cur, block)
                    if new_qss != cur:
                        target.setProperty("_nfua_polishing_qss", True)
                        target.setProperty("_nfua_qss_dark", self.dark)
                        target.setProperty("_nfua_qss_accent", acc)
                        try:
                            target.setStyleSheet(new_qss)
                        finally:
                            target.setProperty("_nfua_polishing_qss", False)
        return res


def dialog_qss(dark=True, scale=1.0):
    """NFUA QMessageBox & QDialogButtonBox stylesheet for dark or light mode."""
    mode = "dark" if dark else "light"
    c = dict(theme.table_for(mode))
    s = max(1.0, float(scale or 1.0))

    def px(v):
        return max(1, int(round(v * s)))

    c.update(
        b=px(1),
        fb=px(2),
        rad=px(3),
        p1=px(4),
        p2=px(6),
        p3=px(8),
        p4=px(10),
        p5=px(12),
        bpy=px(5),
        bpx=px(18),
        bmw=px(72),
        bmh=px(22),
        default_focus="#ffffff" if dark else "#000000",
    )
    return (
        "QDialogButtonBox { dialogbuttonbox-buttons-have-icons: 0; }\n"
        "QMessageBox { background:%(dialog)s; color:%(text)s; }\n"
        "QMessageBox QLabel { color:%(text)s; background:transparent; padding:%(p1)dpx %(p3)dpx %(p2)dpx %(p1)dpx; }\n"
        "QMessageBox QLabel#qt_msgbox_label { padding:%(p2)dpx %(p5)dpx %(p1)dpx %(p2)dpx; }\n"
        "QMessageBox QLabel#qt_msgbox_informativelabel { color:%(text_dim)s; padding:%(p1)dpx %(p5)dpx %(p3)dpx %(p2)dpx; }\n"
        "QMessageBox QLabel#qt_msgboxex_icon_label { padding:%(p2)dpx %(p4)dpx %(p2)dpx %(p2)dpx; }\n"
        "QMessageBox QDialogButtonBox { background:transparent; padding-top:%(p3)dpx; }\n"
        "QMessageBox QPushButton { background:%(button)s; color:%(text)s; border:%(b)dpx solid %(button_border)s; "
        "border-radius:%(rad)dpx; padding:%(bpy)dpx %(bpx)dpx; min-width:%(bmw)dpx; min-height:%(bmh)dpx; }\n"
        "QMessageBox QPushButton:hover { background:%(button_hover_dialog)s; border-color:%(button_border_hover)s; }\n"
        "QMessageBox QPushButton:pressed { background:%(pressed)s; }\n"
        "QMessageBox QPushButton:default { background:%(accent_text_bg)s; color:%(accent_text)s; border:%(b)dpx solid %(accent)s; }\n"
        "QMessageBox QPushButton:default:hover { background:%(accent_hover)s; border-color:%(accent_hover)s; }\n"
        "QMessageBox QPushButton:default:pressed { background:%(accent_pressed)s; }\n"
        "QMessageBox QPushButton:focus { border:%(fb)dpx solid %(button_focus_border)s; }\n"
        "QMessageBox QPushButton:default:focus { border:%(fb)dpx solid %(default_focus)s; }\n"
        "QMessageBox QPushButton:disabled { color:%(text_disabled)s; border-color:%(button_border_disabled)s; }\n"
    ) % c


def _detect_scale(app=None):
    if os.environ.get("QT_ENABLE_HIGHDPI_SCALING") == "0":
        try:
            from nfua_common import scale as _scale
            orig = _scale.original_env()
            name = app.applicationName() if app is not None and hasattr(app, "applicationName") else ""
            if name:
                return max(1.0, min(4.0, float(_scale.app_scale(name, env=orig, ask_xfconf=False))))
            return max(1.0, min(4.0, float(_scale.desktop_scale(env=orig, ask_xfconf=False))))
        except Exception:
            return 1.0
    return 1.0


def apply_dialog_polish(app=None, dark=None, scale=None):
    """Install `NfuaDialogStyle` and dark/light `dialog_qss` on `app` cleanly and idempotently."""
    app = app or QApplication.instance()
    if app is None:
        return None
    if dark is None:
        dark = not theme.is_light("apps")
    else:
        dark = bool(dark)
    s = _detect_scale(app) if scale is None else max(1.0, float(scale or 1.0))

    ds = _find_dialog_style(app.style())
    if ds is not None:
        ds.dark = dark
        ds.scale = s
    else:
        base = _unwrap_stylesheet_style(app.style())
        ds = NfuaDialogStyle(base, dark=dark, scale=s)
        app.setStyle(ds)
        app._nfua_dialog_style = ds
    app._nfua_dialog_polish_applied = True

    block = "%s\n%s\n%s" % (_QSS_START, dialog_qss(dark=dark, scale=s), _QSS_END)
    cur = app.styleSheet() or ""
    new_qss = _prepend_dialog_qss(cur, block)
    if new_qss != cur:
        app.setStyleSheet(new_qss)
    for w in app.topLevelWidgets():
        if isinstance(w, QMessageBox):
            wq = w.styleSheet() or ""
            if _QSS_START in wq or _QSS_END in wq:
                stripped = _strip_dialog_qss(wq)
                if stripped != wq:
                    w.setStyleSheet(stripped)
    return ds
