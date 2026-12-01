"""The tiles: one painted widget for the whole grid (fast with hundreds of games), inside a
scroll area. Covers come from the CoverLoader at the drawn size. Mouse, wheel and keys:
arrows / Home / End / Page keys move, Enter plays, the Menu key or a right click opens the menu."""
from PyQt6.QtCore import QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from nfua_common import fmt

from . import look, widgets
from .look import C, qc

SIZES = {"small": (124, 186), "medium": (154, 231), "large": (184, 276)}


class GameGrid(QWidget):
    selected = pyqtSignal(str)
    activated = pyqtSignal(str)
    menu = pyqtSignal(str, QPoint)

    def __init__(self, lk, loader, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.loader = loader
        self.loader.loaded.connect(self._loaded)
        self.games = []
        self.current = None
        self.hover = None
        self.size_name = "large"
        self.empty_text = "No games here."
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    # --- geometry
    def tile_size(self):
        w, h = SIZES.get(self.size_name, SIZES["large"])
        return self.lk.px(w), self.lk.px(h)

    def gap(self):
        return self.lk.px(18)

    def label_h(self):
        return self.lk.px(46)

    def margin(self):
        return self.lk.px(22)

    def columns(self, width=None):
        w = (width or self.width()) - 2 * self.margin() + self.gap()
        tw, _th = self.tile_size()
        return max(1, w // (tw + self.gap()))

    def rect_of(self, i):
        cols = self.columns()
        tw, th = self.tile_size()
        row, col = divmod(i, cols)
        x = self.margin() + col * (tw + self.gap())
        y = self.margin() + row * (th + self.label_h() + self.gap())
        return QRect(x, y, tw, th)

    def heightForWidth(self, w):
        n = len(self.games)
        if not n:
            return self.lk.px(200)
        rows = (n + self.columns(w) - 1) // self.columns(w)
        _tw, th = self.tile_size()
        return 2 * self.margin() + rows * (th + self.label_h() + self.gap())

    def hasHeightForWidth(self):
        return True

    def sizeHint(self):
        return QSize(self.lk.px(700), self.heightForWidth(self.width() or self.lk.px(700)))

    def relayout(self):
        self.setMinimumHeight(self.heightForWidth(self.width()))
        self.updateGeometry()
        self.update()

    def resizeEvent(self, e):
        self.setMinimumHeight(self.heightForWidth(self.width()))
        super().resizeEvent(e)

    # --- data
    def set_games(self, games, keep=True):
        cur = self.current
        self.games = list(games)
        ids = [g["id"] for g in self.games]
        if not (keep and cur in ids):
            self.current = ids[0] if ids else None
        self.relayout()
        if self.current != cur:
            self.selected.emit(self.current or "")

    def index_of(self, gid):
        for i, g in enumerate(self.games):
            if g["id"] == gid:
                return i
        return -1

    def at(self, pos):
        for i in range(len(self.games)):
            r = self.rect_of(i).adjusted(0, 0, 0, self.label_h())
            if r.contains(pos):
                return i
        return -1

    def select(self, gid, emit=True):
        if gid == self.current:
            return
        self.current = gid
        self.update()
        self.ensure_visible(gid)
        if emit:
            self.selected.emit(gid or "")

    def ensure_visible(self, gid):
        i = self.index_of(gid)
        if i < 0:
            return
        sa = self.parent()
        while sa is not None and not hasattr(sa, "ensureVisible"):
            sa = sa.parent()
        if sa is not None:
            r = self.rect_of(i)
            sa.ensureVisible(r.center().x(), r.center().y(), 0, r.height() // 2 + self.label_h() + self.gap())

    def _loaded(self, _key, _img):
        self.update()

    # --- input
    def mouseMoveEvent(self, e):
        i = self.at(e.position().toPoint())
        h = self.games[i]["id"] if i >= 0 else None
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        i = self.at(e.position().toPoint())
        if i < 0:
            return
        self.select(self.games[i]["id"])
        if e.button() == Qt.MouseButton.RightButton:
            self.menu.emit(self.games[i]["id"], e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, e):
        i = self.at(e.position().toPoint())
        if i >= 0 and e.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.games[i]["id"])

    def keyPressEvent(self, e):
        if not self.games:
            return super().keyPressEvent(e)
        i = max(0, self.index_of(self.current))
        cols = self.columns()
        k = e.key()
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -cols, Qt.Key.Key_Down: cols,
                Qt.Key.Key_PageUp: -cols * 3, Qt.Key.Key_PageDown: cols * 3}.get(k)
        if step is not None:
            j = max(0, min(len(self.games) - 1, i + step))
            self.select(self.games[j]["id"])
            return
        if k == Qt.Key.Key_Home:
            self.select(self.games[0]["id"])
            return
        if k == Qt.Key.Key_End:
            self.select(self.games[-1]["id"])
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activated.emit(self.current)
            return
        if k == Qt.Key.Key_Menu:
            r = self.rect_of(i)
            self.menu.emit(self.current, self.mapToGlobal(r.center()))
            return
        super().keyPressEvent(e)

    # --- drawing
    def paintEvent(self, e):
        lk = self.lk
        p = QPainter(self)
        p.fillRect(self.rect(), qc("window"))
        if not self.games:
            p.setFont(lk.font(14))
            p.setPen(qc("text_dim"))
            p.drawText(self.rect().adjusted(lk.px(20), lk.px(40), -lk.px(20), 0),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                       self.empty_text)
            p.end()
            return
        clip = e.rect()
        for i, g in enumerate(self.games):
            r = self.rect_of(i)
            full = r.adjusted(-lk.px(6), -lk.px(6), lk.px(6), self.label_h() + lk.px(6))
            if not full.intersects(clip):
                continue
            self.draw_tile(p, g, r)
        p.end()

    def draw_tile(self, p, g, r):
        lk = self.lk
        cut = lk.cut(14)
        rf = QRectF(r)
        path = look.chamfer_path(rf.adjusted(0, 0, -1, -1), cut)
        sel = g["id"] == self.current
        hov = g["id"] == self.hover
        # glow behind the chosen tile (a few widening strokes, no compositor needed)
        if sel:
            p.setBrush(Qt.BrushStyle.NoBrush)
            for k, a in ((5, 0.10), (3, 0.22)):
                pen = QPen(qc("glow", a), lk.px(k) * 2)
                p.setPen(pen)
                p.drawPath(path)
        p.save()
        p.setClipPath(path)
        cov = g.get("covers") or {}
        img = None
        if cov.get("portrait"):
            img = self.loader.get(cov["portrait"], r.width(), r.height(), "crop")
        if img is not None and not img.isNull():
            p.drawImage(r.topLeft(), img)
        else:
            gr = QLinearGradient(0, r.top(), 0, r.bottom())
            gr.setColorAt(0, qc("tile_a"))
            gr.setColorAt(1, qc("tile_b"))
            p.fillRect(r, gr)
            wide = cov.get("header") or cov.get("hero")
            wimg = self.loader.get(wide, r.width(), int(r.width() * 0.47), "crop") if wide else None
            if wimg is not None and not wimg.isNull():
                p.drawImage(QPoint(r.left(), r.top() + (r.height() - wimg.height()) // 2), wimg)
            elif not (cov.get("portrait") and img is None):
                side = int(r.width() * 0.46)
                icon = self.loader.get(cov["icon"], side, side, "fit") if cov.get("icon") else None
                if icon is not None and not icon.isNull():
                    # the game's own icon (its folder or menu entry) instead of the letters
                    p.drawImage(QPoint(r.left() + (r.width() - icon.width()) // 2,
                                       r.top() + int(r.height() * 0.31) - icon.height() // 2), icon)
                elif not cov.get("icon"):
                    p.setFont(lk.heading(34, 3))
                    p.setPen(qc("tile_gold"))
                    p.drawText(QRect(r.left(), r.top(), r.width(), int(r.height() * 0.62)),
                               Qt.AlignmentFlag.AlignCenter, widgets.initials(g["name"]))
                p.setFont(lk.font(12, bold=True))
                p.setPen(QColor("#cfd8e6"))
                p.drawText(QRect(r.left() + lk.px(10), r.top() + int(r.height() * 0.58), r.width() - lk.px(20),
                                 int(r.height() * 0.38)),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                           g["name"])
        if g.get("installed") is False and not g.get("installing"):
            p.fillRect(r, qc("window", 0.55))            # not installed: dimmed
        # shade at the bottom for the badges
        sh = QLinearGradient(0, r.bottom() - lk.px(60), 0, r.bottom())
        sh.setColorAt(0, QColor(0, 0, 0, 0))
        sh.setColorAt(1, QColor(0, 0, 0, 150))
        p.fillRect(QRect(r.left(), r.bottom() - lk.px(60), r.width(), lk.px(61)), sh)
        p.restore()
        # badges
        f = lk.heading(9, 1)
        x = r.left() + lk.px(8)
        y = r.top() + lk.px(8)
        src = {"steam": "STEAM", "shortcut": "STEAM", "local": "OTHER"}.get(g["source"], "")
        if src:
            widgets.chip(p, x, y, src, f, "#cfd8e6", "#0b1019", lk.s, border="#2a3850")
        if g.get("running"):
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance("RUNNING") + lk.px(10)
            widgets.chip(p, r.right() - lk.px(8) - w, y, "RUNNING", f, "#06140c", C["running"], lk.s)
        elif g.get("installing"):
            pr = g.get("progress")
            text = "INSTALLING" + (" %d%%" % int(pr * 100) if pr is not None else "")
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(text) + lk.px(10)
            widgets.chip(p, r.right() - lk.px(8) - w, y, text, f, "#ffffff", C["accent_text_bg"], lk.s)
        elif g.get("installed") is False:
            pass                                          # the dimmed cover and the line under it say it
        elif not g.get("available", True):
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance("OFFLINE") + lk.px(10)
            widgets.chip(p, r.right() - lk.px(8) - w, y, "OFFLINE", f, "#ffffff", C["danger"], lk.s)
        if g.get("favourite"):
            star = widgets.slot_pixmap("games.favourite", 20, C["tile_gold"], lk.s)
            if star is not None and not star.isNull():
                p.drawPixmap(r.right() - star.width() - lk.px(10), r.bottom() - star.height() - lk.px(10), star)
        if g.get("playtime"):
            p.setFont(lk.font(11, bold=True))
            p.setPen(QColor("#ffffff"))
            p.drawText(QRect(r.left() + lk.px(10), r.bottom() - lk.px(28), r.width() - lk.px(40), lk.px(22)),
                       Qt.AlignmentFlag.AlignVCenter, playtime_short(g["playtime"]))
        # frame
        p.setBrush(Qt.BrushStyle.NoBrush)
        if sel:
            p.setPen(QPen(qc("accent"), lk.px(3)))
            p.drawPath(look.chamfer_path(rf.adjusted(lk.px(1), lk.px(1), -lk.px(2), -lk.px(2)), cut - lk.px(1)))
            # the gold corner tick of the chosen tile
            p.setPen(QPen(qc("gold"), lk.px(3)))
            c = cut
            p.drawLine(int(r.right() - c - lk.px(10)), int(r.bottom() - lk.px(1)), int(r.right() - c), int(r.bottom() - lk.px(1)))
            p.drawLine(int(r.right() - c), int(r.bottom() - lk.px(1)), int(r.right() - lk.px(1)), int(r.bottom() - c))
        elif hov:
            p.setPen(QPen(qc("hover_tile"), lk.px(2)))
            p.drawPath(look.chamfer_path(rf.adjusted(lk.px(1), lk.px(1), -lk.px(1), -lk.px(1)), cut))
        else:
            p.setPen(QPen(qc("card_border"), max(1, lk.px(1))))
            p.drawPath(path)
        # name under the tile
        p.setFont(lk.font(13, bold=True))
        p.setPen(qc("text") if sel or hov else qc("text_dim"))
        fm = p.fontMetrics()
        name = fm.elidedText(g["name"], Qt.TextElideMode.ElideRight, r.width())
        p.drawText(QRect(r.left(), r.bottom() + lk.px(6), r.width(), fm.height()), Qt.AlignmentFlag.AlignLeft, name)
        p.setFont(lk.font(11))
        p.setPen(qc("text_faint"))
        sub = last_played_text(g)
        p.drawText(QRect(r.left(), r.bottom() + lk.px(8) + fm.height(), r.width(), lk.px(18)), Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, r.width()))


def playtime_short(minutes):
    if minutes < 60:
        return "%d min" % minutes
    return "%s h" % fmt.num(minutes // 60, 0)


def last_played_text(g):
    if g.get("running"):
        return "Playing now"
    if g.get("installing"):
        pr = g.get("progress")
        return "Installing" + (" %d %%" % int(pr * 100) if pr is not None else "")
    if g.get("installed") is False:
        return "Not installed"
    if g.get("needs_setup"):
        return "Needs setting up"
    if not g.get("last_played"):
        return "Never played"
    import time
    days = int((time.time() - g["last_played"]) // 86400)
    if days <= 0:
        return "Played today"
    if days == 1:
        return "Played yesterday"
    if days < 14:
        return "Played %d days ago" % days
    return "Played " + fmt.date(g["last_played"])
