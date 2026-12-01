"""The keyboard view: every key with the number of bindings in the chosen modifier layer, a
diagonal shading in the colours of their kinds, hover text and selection. QPainter, Qt scales
(model A); every length comes from the key unit, so it is the same picture at 1x and 2x."""
from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QToolTip, QWidget

from . import combo, keyboard
from .model import KINDS, SHOWN

# The colour table in force (dark or light): look.COLOURS, filled again when the mode changes.
from .look import COLOURS  # noqa: E402
KIND_TEXT = {"program": "Program", "shell": "Shell action", "window": "Window action",
             "remap": "Key remap", "disabled": "Disabled"}

SPECIAL = {
    "ESC": "Esc", "BKSP": "Backspace", "TAB": "Tab", "CAPS": "Caps Lock", "RTRN": "Enter",
    "LFSH": "Shift", "RTSH": "Shift", "LCTL": "Ctrl", "RCTL": "Ctrl", "LALT": "Alt", "RALT": "Alt",
    "LWIN": "Super", "RWIN": "Super", "COMP": "Menu", "SPCE": "", "PRSC": "PrtSc", "SCLK": "ScrLk",
    "PAUS": "Pause", "INS": "Insert", "HOME": "Home", "PGUP": "PgUp", "DELE": "Delete",
    "END": "End", "PGDN": "PgDn", "UP": "↑", "DOWN": "↓", "LEFT": "←",
    "RGHT": "→", "NMLK": "Num", "KPEN": "Enter", "KPDL": "Del",
}
EXTRA_SHORT = {
    "XF86AudioMute": "Mute", "XF86AudioLowerVolume": "Vol −", "XF86AudioRaiseVolume": "Vol +",
    "XF86AudioPrev": "Prev", "XF86AudioPlay": "Play", "XF86AudioNext": "Next",
    "XF86AudioStop": "Stop", "XF86Mail": "Mail", "XF86HomePage": "Home", "XF86WWW": "Web",
    "XF86Display": "Disp", "XF86PowerOff": "Power", "XF86Calculator": "Calc",
    "XF86Search": "Find", "XF86Explorer": "PC", "XF86Sleep": "Sleep", "XF86AudioMicMute": "Mic",
    "XF86MonBrightnessUp": "Bri +", "XF86MonBrightnessDown": "Bri −",
}
MOD_OF_KEY = {"LCTL": "ctrl", "RCTL": "ctrl", "LFSH": "shift", "RTSH": "shift",
              "LALT": "alt", "RALT": "alt", "LWIN": "super", "RWIN": "super"}


def key_label(name, keymap, group=0, keysym=None):
    """(main label, small upper label) of a physical key in layout GROUP."""
    if name.startswith("FK") and name[2:].isdigit():
        return "F%d" % int(name[2:]), ""
    if name in SPECIAL:
        return SPECIAL[name], ""
    if keymap is None:
        return name, ""
    if name.startswith("KP"):
        c1, c0 = keymap.char(name, 0, 1), keymap.char(name, 0, 0)
        return (c1 or c0 or name), ""
    sym = keysym or keymap.sym(name, group, 0) or keymap.sym(name, 0, 0)
    if sym in EXTRA_SHORT:
        return EXTRA_SHORT[sym], ""
    c0, c1 = keymap.char(name, group, 0), keymap.char(name, group, 1)
    if not c0 and group:
        c0, c1 = keymap.char(name, 0, 0), keymap.char(name, 0, 1)
    if c0:
        if c0.upper() == c1 or (c1 == "" and c0.isalpha()):
            return c0.upper(), ""
        return c0, c1
    if sym:
        t = combo.key_text(sym)
        return (t if len(t) <= 6 else t[:5] + "…"), ""
    return name, ""


class KeyboardView(QWidget):
    selected = pyqtSignal(str)            # key name
    modifierClicked = pyqtSignal(str)     # ctrl / shift / alt / super
    keyDoubleClicked = pyqtSignal(str)    # key name (bind / edit shortcut)

    def __init__(self, parent=None, font_family=""):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(QSize(640, 220))
        self.font_family = font_family
        self.result = None
        self.layer = frozenset()
        self.group = 0
        self.selected_key = None
        self.hover_key = None
        self.search_keys = set()
        self.keys = keyboard.board()
        self._geom = {}
        self._unit = 40.0
        self.see_through = False         # overlay with a compositor: no background, board half transparent

    # ------------------------------------------------------------- data
    def set_result(self, result):
        self.result = result
        bound = {k for b in result.bindings if b.state in SHOWN for k in b.keys}
        self.keys = keyboard.board() + keyboard.extra_strip(result.keymap, bound)
        self._geom = {}
        self.update()

    def set_layer(self, layer):
        self.layer = frozenset(layer)
        self.update()

    def set_group(self, g):
        self.group = g
        self.update()

    def set_search(self, keys):
        self.search_keys = set(keys)
        self.update()

    def select(self, key):
        self.selected_key = key
        self.update()
        self.selected.emit(key or "")

    # ------------------------------------------------------------- counts
    def bindings_on(self, key, layer=None):
        if not self.result:
            return []
        return [b for b in self.result.bindings if key in b.keys and b.state in SHOWN
                and (layer is None or b.mods == layer)]

    def counts(self, key):
        return len(self.bindings_on(key, self.layer)), len(self.bindings_on(key))

    # ------------------------------------------------------------- geometry
    def _layout(self):
        w, h = self.width(), self.height()
        has_extra = any(k.extra for k in self.keys)
        top = keyboard.EXTRA_Y if has_extra else 0.0
        tw, th = keyboard.WIDTH + 0.6, (keyboard.HEIGHT - top) + 0.6
        u = min(w / tw, h / th)
        ox = (w - keyboard.WIDTH * u) / 2
        oy = (h - (keyboard.HEIGHT - top) * u) / 2 - top * u
        self._unit = u
        g = {}
        pad = max(1.5, u * 0.06)
        for k in self.keys:
            g[k.name] = QRectF(ox + k.x * u + pad, oy + k.y * u + pad, k.w * u - 2 * pad, k.h * u - 2 * pad)
        self._geom = g
        self._board = QRectF(ox - u * 0.2, oy - u * 0.2, keyboard.WIDTH * u + u * 0.4, keyboard.HEIGHT * u + u * 0.4)

    def resizeEvent(self, e):
        self._geom = {}
        super().resizeEvent(e)

    def key_rect(self, name):
        if not self._geom:
            self._layout()
        return self._geom.get(name)

    def key_rects(self):
        """{key name: QRectF} in widget coordinates (the overlay's shape)."""
        if not self._geom:
            self._layout()
        return dict(self._geom)

    def key_at(self, pos):
        if not self._geom:
            self._layout()
        for k in self.keys:
            r = self._geom.get(k.name)
            if r is not None and r.contains(QPointF(pos)):
                return k.name
        return None

    # ------------------------------------------------------------- painting
    def _font(self, px, bold=False):
        f = QFont(self.font_family) if self.font_family else QFont()
        f.setPixelSize(max(6, int(round(px))))
        f.setBold(bold)
        return f

    def paintEvent(self, _e):
        if not self._geom:
            self._layout()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.see_through:
            p.fillRect(self.rect(), QColor(COLOURS["bg"]))
        u = self._unit
        p.setPen(QPen(QColor(COLOURS["board_line"]), max(1.0, u * 0.03)))
        board = QColor(COLOURS["board"])
        if self.see_through:
            board.setAlpha(COLOURS["board_alpha"])
        p.setBrush(board)
        p.drawRoundedRect(self._board, u * 0.18, u * 0.18)
        for k in self.keys:
            self._paint_key(p, k)
        p.end()

    def _kind_mix(self, bs):
        out = []
        for kind in KINDS:
            n = sum(1 for b in bs if b.kind == kind)
            if n:
                out.append((kind, n))
        return out

    def _paint_key(self, p, k):
        r = self._geom[k.name]
        u = self._unit
        rad = u * 0.1
        in_layer = self.bindings_on(k.name, self.layer)
        total = self.bindings_on(k.name)
        mod = MOD_OF_KEY.get(k.name)
        lit_mod = mod is not None and mod in self.layer

        # cap
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0, QColor(COLOURS["key_top"]))
        grad.setColorAt(1, QColor(COLOURS["key_bottom"]))
        p.setPen(QPen(QColor(COLOURS["key_edge"]), max(1.0, u * 0.025)))
        p.setBrush(grad)
        if lit_mod:
            c = QColor(COLOURS["layer_mod"])
            c.setAlpha(70)
            p.setBrush(c)
            p.setPen(QPen(QColor(COLOURS["layer_mod"]), max(1.0, u * 0.04)))
        p.drawRoundedRect(r, rad, rad)

        # diagonal shading: the lower-right triangle, banded by kind
        if in_layer:
            mix = self._kind_mix(in_layer)
            tri = QPolygonF([r.bottomLeft(), r.bottomRight(), r.topRight()])
            path = QPainterPath()
            path.addPolygon(tri)
            path.closeSubpath()
            clip = QPainterPath()
            clip.addRoundedRect(r, rad, rad)
            path = path.intersected(clip)
            g = QLinearGradient(r.bottomRight(), QPointF((r.left() + r.right()) / 2, (r.top() + r.bottom()) / 2))
            n = sum(c for _, c in mix)
            at = 0.0
            for kind, c in mix:
                col = QColor(COLOURS[kind])
                col.setAlpha(COLOURS["shade_alpha"])
                g.setColorAt(at, col)
                at += c / n
                g.setColorAt(max(0.0, min(1.0, at - 0.001)), col)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawPath(path)
            # glow line on the diagonal in the main kind's colour
            main = QColor(COLOURS[mix[0][0]])
            for wdt, alpha in ((u * 0.12, 40), (u * 0.05, 120), (max(1.0, u * 0.02), 255)):
                main.setAlpha(alpha)
                p.setPen(QPen(main, wdt, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(r.bottomLeft() + QPointF(rad * 0.6, -rad * 0.3), r.topRight() + QPointF(-rad * 0.3, rad * 0.6))
        elif total:
            # bindings only in other layers: a small corner mark
            s = min(r.width(), r.height()) * 0.28
            tri = QPolygonF([QPointF(r.right() - s, r.bottom()), r.bottomRight(), QPointF(r.right(), r.bottom() - s)])
            col = QColor(COLOURS["text_dim"])
            col.setAlpha(COLOURS["corner_alpha"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            path = QPainterPath()
            path.addPolygon(tri)
            clip = QPainterPath()
            clip.addRoundedRect(r, rad, rad)
            p.drawPath(path.intersected(clip))

        # labels
        main_text, small = key_label(k.name, self.result.keymap if self.result else None, self.group, k.keysym)
        inset = u * 0.1
        p.setPen(QColor(COLOURS["layer_mod"] if lit_mod else COLOURS["text"]))
        size = u * (0.26 if len(main_text) <= 2 else 0.2)
        p.setFont(self._font(size))
        tr = QRectF(r.left() + inset, r.top() + inset * 0.6, r.width() - 2 * inset, r.height() * 0.5)
        if small:
            p.setPen(QColor(COLOURS["text_dim"]))
            p.setFont(self._font(u * 0.18))
            p.drawText(tr, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, small)
            p.setPen(QColor(COLOURS["text"]))
            p.setFont(self._font(size))
            tr2 = QRectF(tr.left(), tr.top() + u * 0.2, tr.width(), tr.height())
            p.drawText(tr2, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, main_text)
        else:
            p.drawText(tr, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, main_text)

        # what an XKB option makes the key give
        remap = [b for b in (self.result.on_key(k.name) if self.result else []) if b.source["id"] in ("xkb", "remaps") and b.mods == frozenset()]
        remap.sort(key=lambda b: b.source["id"] != "remaps")     # the own remap wins (it is loaded on top)
        if remap:
            p.setPen(QColor(COLOURS["remap_text"]))
            p.setFont(self._font(u * 0.15))
            to = remap[0].action.get("to")
            p.drawText(QRectF(r.left() + inset, r.top() + r.height() * 0.42, r.width() - inset, u * 0.22),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, "→ " + combo.key_text(to))

        # counts: this layer (big, bottom right), all layers (small, top right)
        if in_layer:
            p.setPen(QColor(COLOURS["text_count"]))
            p.setFont(self._font(u * 0.27, bold=True))
            p.drawText(QRectF(r.left(), r.top(), r.width() - inset, r.height() - inset * 0.5),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, str(len(in_layer)))
        if total and len(total) != len(in_layer):
            sigma = "Σ%d" % len(total)
            sf = self._font(u * 0.15)
            label_w = QFontMetricsF(self._font(size)).horizontalAdvance(main_text)
            sigma_w = QFontMetricsF(sf).horizontalAdvance(sigma)
            p.setPen(QColor(COLOURS["text_dim"]))
            p.setFont(sf)
            if inset + label_w + sigma_w + inset * 1.5 <= r.width():
                p.drawText(QRectF(r.left(), r.top() + inset * 0.5, r.width() - inset, u * 0.25),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, sigma)
            else:      # a wide label: the total goes to the lower-left corner
                p.drawText(QRectF(r.left() + inset, r.top(), r.width(), r.height() - inset * 0.5),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, sigma)

        # markers: conflict dot, missing (!)
        if self.result:
            if any(c["key"] == k.name and combo.layer_from_text(c["layer"]) == self.layer for c in self.result.conflicts):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(COLOURS["conflict"]))
                d = u * 0.12
                p.drawEllipse(QRectF(r.left() + inset * 0.6, r.bottom() - inset * 0.6 - d, d, d))
            if any(b.state == "missing" and b.mods == self.layer for b in in_layer):
                p.setPen(QColor(COLOURS["missing"]))
                p.setFont(self._font(u * 0.22, bold=True))
                p.drawText(QRectF(r.left() + inset, r.top(), r.width(), r.height() - inset * 0.4),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, "!")

        # outlines: search, hover, selection (with glow)
        if k.name in self.search_keys:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(COLOURS["search"]), max(1.0, u * 0.05)))
            p.drawRoundedRect(r, rad, rad)
        if k.name == self.hover_key and k.name != self.selected_key:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(COLOURS["hover"]), max(1.0, u * 0.04)))
            p.drawRoundedRect(r, rad, rad)
        if k.name == self.selected_key:
            p.setBrush(Qt.BrushStyle.NoBrush)
            col = QColor(COLOURS["select"])
            for grow, alpha in ((u * 0.12, 40), (u * 0.07, 80), (0.0, 255)):
                col.setAlpha(alpha)
                p.setPen(QPen(col, max(1.5, u * 0.05)))
                p.drawRoundedRect(r.adjusted(-grow, -grow, grow, grow), rad + grow, rad + grow)

    # ------------------------------------------------------------- mouse
    def mouseMoveEvent(self, e):
        k = self.key_at(e.position())
        if k != self.hover_key:
            self.hover_key = k
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.hover_key = None
        self.update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            k = self.key_at(e.position())
            if k:
                self.select(k)
                mod = MOD_OF_KEY.get(k)
                if mod:
                    self.modifierClicked.emit(mod)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            k = self.key_at(e.position())
            if k:
                self.select(k)
                self.keyDoubleClicked.emit(k)
        super().mouseDoubleClickEvent(e)

    def tooltip_text(self, key):
        bs = self.bindings_on(key)
        if not bs:
            return ""
        bs.sort(key=lambda b: (b.mods != self.layer, len(b.mods), b.combo))
        lines = []
        for b in bs[:14]:
            col = COLOURS[b.kind]
            lines.append("<span style='color:%s'>■</span> <b>%s</b> — %s <i>(%s)</i>" % (
                col, _esc(b.combo), _esc(b.label), _esc(b.source["label"])))
        if len(bs) > 14:
            lines.append("… %d more" % (len(bs) - 14))
        return "<br>".join(lines)

    def event(self, e):
        if e.type() == e.Type.ToolTip:
            k = self.key_at(e.pos())
            text = self.tooltip_text(k) if k else ""
            if text:
                QToolTip.showText(e.globalPos(), text, self)
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)


def _esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
