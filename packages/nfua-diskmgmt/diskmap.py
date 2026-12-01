"""The graphical view: one row per disk, a grey header box (Disk 0 / Basic / size / Online)
and the partitions as white boxes with a coloured band on top (dark blue = primary partition,
black = unallocated), sized by their share of the disk with a minimum width. The selected box
is hatched. Painted by hand; hit areas are kept for the mouse."""

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

import disks
import icons
import look as looks


class DiskMap(QWidget):
    selected = pyqtSignal(str)          # the id of a disk, a volume or a gap
    activated = pyqtSignal(str)         # double-click / Enter: Properties
    menu = pyqtSignal(str, QPoint)      # right-click / Menu key: global position

    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.setObjectName("map")
        self.look = look
        self.lay = None
        self.sel = None
        self.hits = []                  # [(QRect, id, row, col)] in widget coordinates
        self.rows = []                  # [[id, ...]] per disk: header first, then segments
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    # ------------------------------------------------------------ metrics
    def m(self):
        px = self.look.px
        return {"margin": px(4), "head_w": px(148), "row_h": px(64), "row_gap": px(5),
                "band": px(9), "min_w": px(96), "pad": px(4), "line": px(14), "sep": px(2)}

    def all_disks(self):
        return (self.lay.disks + self.lay.roms) if self.lay else []

    def content_height(self):
        m = self.m()
        n = len(self.all_disks())
        return m["margin"] * 2 + n * m["row_h"] + max(0, n - 1) * m["row_gap"]

    def sizeHint(self):
        return QSize(self.look.px(640), self.content_height())

    def minimumSizeHint(self):
        return QSize(self.look.px(300), self.content_height())

    # ------------------------------------------------------------ data
    def set_layout(self, lay):
        self.lay = lay
        self.setFixedHeight(self.content_height())
        self.relayout()
        if self.sel and lay.item(self.sel) is None:
            self.sel = None
        self.update()

    def set_selected(self, ident, emit=False):
        if ident == self.sel:
            return
        self.sel = ident
        self.update()
        r = self.rect_of(ident)
        if r is not None:
            sa = self.parent().parent() if self.parent() is not None else None
            if sa is not None and hasattr(sa, "ensureVisible"):
                sa.ensureVisible(r.center().x(), r.center().y(), r.width() // 2, r.height() // 2)
        if emit and ident:
            self.selected.emit(ident)

    def rect_of(self, ident):
        for r, i, _row, _col in self.hits:
            if i == ident:
                return r
        return None

    def widths(self, segs, avail):
        """Share of `avail` per segment: the minimum width first, the rest by size."""
        m = self.m()
        if not segs:
            return []
        n = len(segs)
        gaps = m["sep"] * (n - 1)
        room = avail - gaps
        mins = [m["min_w"]] * n
        if sum(mins) >= room:
            each = max(1, room // n)
            return [each] * n
        rest = room - sum(mins)
        total = sum(max(1, s.size) for s in segs) or 1
        out = [mins[i] + int(rest * max(1, s.size) / total) for i, s in enumerate(segs)]
        out[-1] += room - sum(out)
        return out

    def relayout(self):
        self.hits = []
        self.rows = []
        if not self.lay:
            return
        m = self.m()
        y = m["margin"]
        w = self.width() - 2 * m["margin"]
        for ri, d in enumerate(self.all_disks()):
            x = m["margin"]
            head = QRect(x, y, m["head_w"], m["row_h"])
            self.hits.append((head, d.id, ri, 0))
            row = [d.id]
            x += m["head_w"] + m["sep"]
            avail = max(m["min_w"], w - m["head_w"] - m["sep"])
            segs = d.segments
            if not segs:
                r = QRect(x, y, avail, m["row_h"])
                self.hits.append((r, d.id, ri, 0))
            for ci, (s, sw) in enumerate(zip(segs, self.widths(segs, avail))):
                r = QRect(x, y, sw, m["row_h"])
                self.hits.append((r, s.id, ri, ci + 1))
                row.append(s.id)
                x += sw + m["sep"]
            self.rows.append(row)
            y += m["row_h"] + m["row_gap"]

    def resizeEvent(self, ev):
        self.relayout()
        super().resizeEvent(ev)

    # ------------------------------------------------------------ painting
    def paintEvent(self, ev):
        p = QPainter(self)
        c = looks.C
        p.fillRect(self.rect(), QColor(c["map_bg"]))
        if not self.lay:
            p.end()
            return
        m = self.m()
        px = self.look.px
        f = self.look.font()
        p.setFont(f)
        fm = p.fontMetrics()
        one = max(1, px(1))
        for r, ident, ri, ci in self.hits:
            item = self.lay.item(ident)
            if ci == 0:
                self.paint_head(p, r, item, fm, one)
                continue
            self.paint_segment(p, r, item, fm, one)
        p.end()

    def text(self, p, x, y, w, s, colour, fm, bold=False):
        p.setPen(QColor(colour))
        if bold:
            f = self.look.font(bold=True)
            p.setFont(f)
            fm = p.fontMetrics()
        p.drawText(x, y + fm.ascent(), fm.elidedText(s, Qt.TextElideMode.ElideRight, max(0, w)))
        if bold:
            p.setFont(self.look.font())

    def paint_head(self, p, r, d, fm, one):
        c = looks.C
        m = self.m()
        px = self.look.px
        p.setPen(QPen(QColor(c["head_line"]), one))
        p.setBrush(QColor(c["head_bg"]))
        p.drawRect(r.adjusted(0, 0, -one, -one))
        if self.sel == d.id:
            self.hatch(p, r, one)
        ic = px(16)
        key = "cdrom" if d.kind_word == "rom" else ("removable" if d.removable else "disk")
        icons.icon(key, ic, locked=bool(d.protected)).paint(p, QRect(r.x() + m["pad"], r.y() + m["pad"], ic, ic))
        x = r.x() + m["pad"] + ic + px(4)
        y = r.y() + m["pad"] + max(0, (ic - fm.height()) // 2)
        tw = r.right() - x - m["pad"]
        self.text(p, x, y, tw, d.name, c["part_text"], fm, bold=True)
        lines = [d.dtype, disks.gb(d.size) if d.size else "", d.status]
        y = r.y() + m["pad"] + ic + px(1)
        for s in lines:
            if s:
                self.text(p, r.x() + m["pad"], y, r.width() - 2 * m["pad"], s, c["part_text"], fm)
            y += m["line"]
        if self.sel == d.id and self.hasFocus():
            self.focus_rect(p, r, one)

    def paint_segment(self, p, r, s, fm, one):
        c = looks.C
        m = self.m()
        px = self.look.px
        gap = s.kind == "gap"
        p.setPen(QPen(QColor(c["part_line"]), one))
        p.setBrush(QColor(c["part_bg"]))
        p.drawRect(r.adjusted(0, 0, -one, -one))
        band = QRect(r.x(), r.y(), r.width(), m["band"])
        p.fillRect(band, QColor(c["band_free"] if gap else c["band_primary"]))
        if gap and looks.MODE["now"] == "dark":
            p.setPen(QPen(QColor(c["band_line"]), one))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(band.adjusted(0, 0, -one, -one))
        body = QRect(r.x(), r.y() + m["band"], r.width(), r.height() - m["band"])
        if self.sel == s.id:
            self.hatch(p, body.adjusted(one, 0, -one, -one), one)
        x = r.x() + m["pad"]
        y = body.y() + m["pad"]
        tw = r.width() - 2 * m["pad"]
        if gap:
            lines = [disks.gb(s.size), "Unallocated"]
        else:
            lines = [s.map_title, ("%s %s" % (disks.gb(s.size), s.fs_name)).strip(), s.status]
            tw0 = tw
            if s.protected:                 # a padlock at the right end of the first line
                ls = px(11)
                p.drawImage(QRect(r.right() - m["pad"] - ls, y, ls, ls), icons.lock_image(ls))
                tw0 = tw - ls - px(3)
        for i, line in enumerate(lines):
            if line:
                self.text(p, x, y, tw0 if (i == 0 and not gap) else tw, line, c["part_text"], fm)
            y += m["line"]
        if self.sel == s.id and self.hasFocus():
            self.focus_rect(p, body, one)

    def hatch(self, p, r, one):
        """The selection: thin diagonal lines over the box (spacing scaled with the desktop)."""
        step = max(4, self.look.px(6))
        p.save()
        p.setClipRect(r)
        p.setPen(QPen(QColor(looks.C["hatch"]), one))
        h = r.height()
        for k in range(-h, r.width() + step, step):
            p.drawLine(r.x() + k, r.bottom(), r.x() + k + h, r.bottom() - h)
        p.restore()

    def focus_rect(self, p, r, one):
        pen = QPen(QColor(looks.C["focus"]), one, Qt.PenStyle.DotLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(2 * one, 2 * one, -3 * one, -3 * one))

    # ------------------------------------------------------------ input
    def hit(self, pos):
        for r, ident, ri, ci in self.hits:
            if r.contains(pos):
                return ident
        return None

    def mousePressEvent(self, ev):
        ident = self.hit(ev.position().toPoint())
        if ident:
            self.set_selected(ident, emit=True)
        if ev.button() == Qt.MouseButton.RightButton and ident:
            self.menu.emit(ident, ev.globalPosition().toPoint())
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        ident = self.hit(ev.position().toPoint())
        if ident and ev.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(ident)

    def where(self):
        for ri, row in enumerate(self.rows):
            if self.sel in row:
                return ri, row.index(self.sel)
        return None

    def keyPressEvent(self, ev):
        k = ev.key()
        pos = self.where()
        if not self.rows:
            return super().keyPressEvent(ev)
        if pos is None:
            pos = (0, 0)
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
                     Qt.Key.Key_Home, Qt.Key.Key_End):
                self.set_selected(self.rows[0][0], emit=True)
                return
        ri, ci = pos
        row = self.rows[ri]
        if k == Qt.Key.Key_Right and ci + 1 < len(row):
            self.set_selected(row[ci + 1], emit=True)
        elif k == Qt.Key.Key_Left and ci > 0:
            self.set_selected(row[ci - 1], emit=True)
        elif k == Qt.Key.Key_Down and ri + 1 < len(self.rows):
            nr = self.rows[ri + 1]
            self.set_selected(nr[min(ci, len(nr) - 1)], emit=True)
        elif k == Qt.Key.Key_Up and ri > 0:
            nr = self.rows[ri - 1]
            self.set_selected(nr[min(ci, len(nr) - 1)], emit=True)
        elif k == Qt.Key.Key_Home:
            self.set_selected(row[0], emit=True)
        elif k == Qt.Key.Key_End:
            self.set_selected(row[-1], emit=True)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.sel:
            self.activated.emit(self.sel)
        elif (k == Qt.Key.Key_Menu or (k == Qt.Key.Key_F10 and ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)) and self.sel:
            r = self.rect_of(self.sel)
            self.menu.emit(self.sel, self.mapToGlobal(r.center() if r else self.rect().center()))
        else:
            super().keyPressEvent(ev)

    def focusInEvent(self, ev):
        self.update()
        super().focusInEvent(ev)

    def focusOutEvent(self, ev):
        self.update()
        super().focusOutEvent(ev)
