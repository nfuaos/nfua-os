"""The miniature desktop drawn from the scene's values: wallpaper, an inactive and an active framed
window, the taskbar on its edge, and the Start menu / Notification Center / task switcher as
overlays. Click an element to pick it; drag a handle to change a size:

    taskbar inner edge  -> taskbar height          taskbar body to another edge -> edge
    title bar lower edge -> title_height           marker between two task buttons -> tasks.gap
    task switcher picture lower edge -> thumb_height
    a click on a task button picks "Taskbar buttons" (their colours: active, running, hover)

Everything is laid out in the primary screen's logical pixels (its real size and scale, read when
the canvas is made; 1920 x 1080 at 200 % on a 4K screen) and scaled to the widget. The eyedropper samples this drawing (never the real screen)."""
import os

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QSizePolicy, QWidget

from nfua_common import theme
from nfua_common.qt import crisp

# The miniature's screen and its two windows. use_screen() sets them IN PLACE from the real primary
# screen (so `from canvas import WIN` stays valid); the values below are the 1920 x 1080 layout the
# windows are proportioned on, also used when there is no screen.
BASE = QSize(1920, 1080)
SCREEN = QSize(BASE)
SCALE = [2.0]                            # the screen's scale (device px per logical px)
WIN_BASE = QRect(330, 150, 980, 600)     # the active window on BASE
BACK_BASE = QRect(140, 90, 760, 470)     # the inactive one behind it
WIN = QRect(WIN_BASE)
BACK = QRect(BACK_BASE)


def use_screen(size=None, scale=None):
    """Take the primary screen's logical size and scale (model A: Qt scales, so QScreen.size() is
    logical and devicePixelRatio() the scale). SIZE / SCALE override (tests). Returns (QSize, scale)."""
    if size is None or scale is None:
        try:
            from PyQt6.QtGui import QGuiApplication
            scr = QGuiApplication.primaryScreen() if QGuiApplication.instance() else None
        except Exception:
            scr = None
        if scr is not None:
            g = scr.geometry()
            size = size or QSize(g.width(), g.height())
            scale = scale or scr.devicePixelRatio()
    if size is None or size.width() < 320 or size.height() < 200:
        size = BASE
    s = float(scale or 2.0)
    SCALE[0] = s if s >= 1.0 else 1.0
    SCREEN.setWidth(size.width())
    SCREEN.setHeight(size.height())
    fx, fy = size.width() / BASE.width(), size.height() / BASE.height()
    for r, b in ((WIN, WIN_BASE), (BACK, BACK_BASE)):
        r.setRect(round(b.x() * fx), round(b.y() * fy), round(b.width() * fx), round(b.height() * fy))
    return QSize(SCREEN), SCALE[0]
ACCENT = theme.DARK["accent"]
HANDLE = 10                              # logical px of a drag zone (screen units)


class Canvas(QWidget):
    picked = pyqtSignal(str)             # element id
    sampled = pyqtSignal(str)            # "#rrggbb" from the eyedropper
    changed = pyqtSignal()               # a drag changed a value

    def __init__(self, scene, parent=None):
        super().__init__(parent)
        self.scene = scene
        self.selected = "title"
        self.show_start = False
        self.show_notes = False
        self.show_alttab = False
        self.eyedropper = False
        self.drag = None                 # (kind, start screen point, start value)
        self.paints = 0
        self._wp_cache = (None, None)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(480, 270)
        use_screen()

    # ------------------------------------------------------------ geometry (screen units)
    def k(self):
        return min(self.width() / SCREEN.width(), self.height() / SCREEN.height())

    def origin(self):
        k = self.k()
        return QPointF((self.width() - SCREEN.width() * k) / 2, (self.height() - SCREEN.height() * k) / 2)

    def to_screen(self, p):
        o, k = self.origin(), self.k()
        return QPointF((p.x() - o.x()) / k, (p.y() - o.y()) / k)

    def to_widget(self, p):
        o, k = self.origin(), self.k()
        return QPointF(o.x() + p.x() * k, o.y() + p.y() * k)

    def v(self, part, key):
        return self.scene.get(part, key)

    def bar_rect(self):
        t = self.scene.taskbar_thickness()
        edge = self.v("taskbar", "edge")
        W, H = SCREEN.width(), SCREEN.height()
        if edge == "top":
            return QRect(0, 0, W, t)
        if edge == "left":
            return QRect(0, 0, max(t, 60), H)
        if edge == "right":
            return QRect(W - max(t, 60), 0, max(t, 60), H)
        return QRect(0, H - t, W, t)

    def vertical(self):
        return self.v("taskbar", "edge") in ("left", "right")

    def title_h(self):
        return max(10, int(int(self.v("frames", "title_height")) / SCALE[0]))

    def border_w(self):
        return max(1, int(round(int(self.v("frames", "border")) / SCALE[0])))

    def title_rect(self, win=WIN):
        b = self.border_w()
        return QRect(win.left() + b, win.top() + b, win.width() - 2 * b, self.title_h())

    def close_rect(self, win=WIN):
        tr = self.title_rect(win)
        w = int(self.title_h() * 1.53)
        return QRect(tr.right() - w + 1, tr.top(), w, tr.height())

    def task_buttons(self):
        """[QRect] of three task buttons after the Start button and the search icon."""
        bar = self.bar_rect()
        t = self.scene.taskbar_thickness()
        gap = int(self.v("taskbar", "tasks.gap"))
        out = []
        if self.vertical():
            y = bar.top() + 2 * t
            for _i in range(3):
                out.append(QRect(bar.left(), y, bar.width(), t))
                y += t + gap
        else:
            x = bar.left() + 2 * 48
            for _i in range(3):
                out.append(QRect(x, bar.top(), 54, bar.height()))
                x += 54 + gap
        return out

    def start_rect(self):
        bar = self.bar_rect()
        if self.vertical():
            return QRect(bar.left(), bar.top(), bar.width(), self.scene.taskbar_thickness())
        return QRect(bar.left(), bar.top(), 48, bar.height())

    def start_menu_rect(self):
        bar = self.bar_rect()
        w, h = int(self.v("startmenu", "width")), int(self.v("startmenu", "height"))
        edge = self.v("taskbar", "edge")
        if edge == "top":
            return QRect(0, bar.bottom() + 1, w, h)
        if edge == "left":
            return QRect(bar.right() + 1, 0, w, h)
        if edge == "right":
            return QRect(bar.left() - w, 0, w, h)
        return QRect(0, bar.top() - h, w, h)

    def notes_rect(self):
        """The Notification Center panel: down the right of the work area, panel_width wide."""
        bar = self.bar_rect()
        w = int(self.v("notes", "panel_width") or 396)
        edge = self.v("taskbar", "edge")
        top = bar.bottom() + 1 if edge == "top" else 0
        bottom = bar.top() if edge == "bottom" else SCREEN.height()
        right = bar.left() if edge == "right" else SCREEN.width()
        return QRect(right - w, top, w, bottom - top)

    def notes_tiles(self):
        """[QRect] of two rows of quick actions at the panel's bottom (tile_columns, tile_height)."""
        r = self.notes_rect()
        cols = max(1, int(self.v("notes", "tile_columns") or 4))
        th = int(self.v("notes", "tile_height") or 58)
        pad, gap = 8, 2
        tw = (r.width() - 2 * pad - (cols - 1) * gap) // cols
        top = r.bottom() - pad - 2 * th - gap
        return [QRect(r.left() + pad + c * (tw + gap), top + row * (th + gap), tw, th)
                for row in range(2) for c in range(cols)]

    def toast_rect(self):
        """A notification at its corner of the work area (toast_corner; auto = next to the clock)."""
        bar, edge = self.bar_rect(), self.v("taskbar", "edge")
        left = bar.right() + 1 if edge == "left" else 0
        right = bar.left() if edge == "right" else SCREEN.width()
        top = bar.bottom() + 1 if edge == "top" else 0
        bottom = bar.top() if edge == "bottom" else SCREEN.height()
        w, h, m = 364, 100, 12
        c = self.scene.toast_corner()
        x = right - w - m if c.endswith("right") else left + m
        y = top + m if c.startswith("top") else bottom - h - m
        return QRect(x, y, w, h)

    def alttab_rects(self):
        """(panel, [thumb rects]) of the task switcher."""
        th = int(self.v("alttab", "thumb_height"))
        tw = int(th * 16 / 9)
        n = 3
        pad = 16
        w = n * tw + (n + 1) * pad
        h = th + 2 * pad + 28
        panel = QRect((SCREEN.width() - w) // 2, (SCREEN.height() - h) // 2, w, h)
        thumbs = [QRect(panel.left() + pad + i * (tw + pad), panel.top() + pad + 24, tw, th) for i in range(n)]
        return panel, thumbs

    # ------------------------------------------------------------ hit testing
    def element_at(self, sp):
        """The element under screen point SP (top-most first)."""
        p = sp.toPoint()
        if self.show_alttab:
            panel, _t = self.alttab_rects()
            if panel.contains(p):
                return "alttab"
        if self.show_start and self.start_menu_rect().contains(p):
            return "startmenu"
        if self.selected == "notes" and not self.show_notes and self.toast_rect().contains(p):
            return "notes"
        if self.show_notes and self.notes_rect().contains(p):
            return "notes"
        if self.bar_rect().contains(p):
            return "taskbuttons" if any(r.contains(p) for r in self.task_buttons()) else "taskbar"
        for win in (WIN, BACK):
            if not win.contains(p):
                continue
            if self.close_rect(win).contains(p) and win == WIN:
                return "close"
            tr = self.title_rect(win)
            if tr.contains(p):
                text = QRect(tr.left() + 30, tr.top(), 260, tr.height())
                if self.v("frames", "title_alignment") == "center":
                    text.moveLeft(tr.center().x() - 130)
                elif self.v("frames", "title_alignment") == "right":
                    text.moveLeft(tr.right() - 3 * int(self.title_h() * 1.53) - 270)
                return "titletext" if text.contains(p) else "title"
            inner = win.adjusted(self.border_w() + 4, self.border_w() + 4, -self.border_w() - 4, -self.border_w() - 4)
            if not inner.contains(p):
                return "border"
            return "window"
        if any(i.contains(p) or n.contains(p) for i, n in self.desktop_icon_rects()):
            return "desktopicons"
        return "wallpaper"

    def menu_edges(self):
        """(width edge x, height edge y) of the Start menu: the sides away from the Start button."""
        r = self.start_menu_rect()
        edge = self.v("taskbar", "edge")
        wx = r.left() if edge == "right" else r.right()
        hy = r.bottom() if edge in ("top", "left", "right") else r.top()
        return wx, hy

    def handle_at(self, sp):
        """The drag handle under SP: "bar-size", "bar-move", "title", "gap", "thumb", "menu-w",
        "menu-h", or None."""
        x, y = sp.x(), sp.y()
        if self.show_start:
            r = self.start_menu_rect()
            wx, hy = self.menu_edges()
            if abs(x - wx) <= HANDLE and r.top() <= y <= r.bottom():
                return "menu-w"
            if abs(y - hy) <= HANDLE and r.left() <= x <= r.right():
                return "menu-h"
        if self.show_notes:
            r = self.notes_rect()
            if abs(x - r.left()) <= HANDLE and r.top() <= y <= r.bottom():
                return "notes-w"
        if self.show_alttab:
            panel, thumbs = self.alttab_rects()
            if any(abs(y - t.bottom()) <= HANDLE and t.left() <= x <= t.right() for t in thumbs):
                return "thumb"
            if panel.contains(sp.toPoint()):
                return None
        bar = self.bar_rect()
        edge = self.v("taskbar", "edge")
        inner = {"bottom": bar.top(), "top": bar.bottom(), "left": bar.right(), "right": bar.left()}[edge]
        along = x if edge in ("bottom", "top") else y
        across = y if edge in ("bottom", "top") else x
        if abs(across - inner) <= HANDLE and 0 <= along <= (SCREEN.width() if edge in ("bottom", "top") else SCREEN.height()):
            return "bar-size"
        tb = self.task_buttons()
        if len(tb) > 1:
            if self.vertical():
                m = (tb[0].bottom() + tb[1].top()) / 2.0
                if abs(y - m) <= HANDLE and bar.left() <= x <= bar.right():
                    return "gap"
            else:
                m = (tb[0].right() + tb[1].left()) / 2.0
                if abs(x - m) <= HANDLE and bar.top() <= y <= bar.bottom():
                    return "gap"
        if bar.contains(sp.toPoint()):
            return "bar-move"
        cp = self.corner_point()
        if abs(x - cp.x()) <= HANDLE and abs(y - cp.y()) <= HANDLE:
            return "corner"
        tr = self.title_rect(WIN)
        if abs(y - tr.bottom()) <= HANDLE / 2 + 2 and tr.left() <= x <= tr.right():
            return "title"
        return None

    def corner_point(self):
        """The corner-radius marker, just above the active window's top-right corner; it moves 4 px
        to the left per px of radius, so it stays under the mouse while dragged (radius = start - dx / 4)."""
        return QPointF(WIN.right() + 1 - 16 - 4 * self.radius(), WIN.top() - 16)

    def handle_points(self):
        """Screen points of the visible handles (drawn as small squares; tests press them)."""
        bar = self.bar_rect()
        edge = self.v("taskbar", "edge")
        pts = {}
        if edge == "bottom":
            pts["bar-size"] = QPointF(SCREEN.width() / 2, bar.top())
        elif edge == "top":
            pts["bar-size"] = QPointF(SCREEN.width() / 2, bar.bottom())
        elif edge == "left":
            pts["bar-size"] = QPointF(bar.right(), SCREEN.height() / 2)
        else:
            pts["bar-size"] = QPointF(bar.left(), SCREEN.height() / 2)
        tb = self.task_buttons()
        if self.vertical():
            pts["gap"] = QPointF(bar.center().x(), (tb[0].bottom() + tb[1].top()) / 2.0)
        else:
            pts["gap"] = QPointF((tb[0].right() + tb[1].left()) / 2.0, bar.center().y())
        tr = self.title_rect(WIN)
        pts["title"] = QPointF(tr.center().x(), tr.bottom())
        pts["corner"] = self.corner_point()
        if self.show_alttab:
            _p, thumbs = self.alttab_rects()
            pts["thumb"] = QPointF(thumbs[1].center().x(), thumbs[1].bottom())
        if self.show_notes:
            r = self.notes_rect()
            pts["notes-w"] = QPointF(r.left(), r.top() + r.height() / 3)
        if self.show_start:
            r = self.start_menu_rect()
            wx, hy = self.menu_edges()
            pts["menu-w"] = QPointF(wx, r.center().y())
            pts["menu-h"] = QPointF(r.center().x(), hy)
        return pts

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        sp = self.to_screen(ev.position())
        if self.eyedropper:
            self.eyedropper = False
            img = self.grab().toImage()
            dpr = img.devicePixelRatio() or 1.0
            pt = ev.position()
            c = QColor(img.pixel(int(pt.x() * dpr), int(pt.y() * dpr)))
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.sampled.emit(c.name())
            return
        h = self.handle_at(sp)
        start = {"bar-size": None, "bar-move": None, "title": self.v("frames", "title_height"),
                 "gap": self.v("taskbar", "tasks.gap"),
                 "thumb": self.v("alttab", "thumb_height"),
                 "menu-w": self.v("startmenu", "width"), "menu-h": self.v("startmenu", "height"),
                 "corner": self.v("frames", "corner_radius"), "notes-w": self.v("notes", "panel_width")}.get(h)
        if h == "bar-size":
            start = self.scene.taskbar_thickness()
        if h:
            self.drag = (h, sp, start)
            self._merge = False              # the first change of a drag is a new undo step
        el = self.element_at(sp)
        if h in ("bar-size", "bar-move", "gap"):
            el = "taskbar"
            if h == "bar-move" and any(r.contains(sp.toPoint()) for r in self.task_buttons()):
                el = "taskbuttons"
        elif h == "title":
            el = "title"
        elif h == "thumb":
            el = "alttab"
        elif h in ("menu-w", "menu-h"):
            el = "startmenu"
        elif h == "corner":
            el = "title"
        elif h == "notes-w":
            el = "notes"
        if el == "window":
            el = "border"
        self.selected = el
        self.picked.emit(el)
        self.update()

    def mouseMoveEvent(self, ev):
        sp = self.to_screen(ev.position())
        if self.drag is None:
            h = self.handle_at(sp)
            shapes = {"notes-w": Qt.CursorShape.SizeHorCursor, "corner": Qt.CursorShape.SizeBDiagCursor, "menu-w": Qt.CursorShape.SizeHorCursor, "menu-h": Qt.CursorShape.SizeVerCursor,
                      "bar-size": Qt.CursorShape.SizeVerCursor if not self.vertical() else Qt.CursorShape.SizeHorCursor,
                      "title": Qt.CursorShape.SizeVerCursor, "thumb": Qt.CursorShape.SizeVerCursor,
                      "gap": Qt.CursorShape.SizeHorCursor if not self.vertical() else Qt.CursorShape.SizeVerCursor,
                      "bar-move": Qt.CursorShape.SizeAllCursor}
            self.setCursor(Qt.CursorShape.CrossCursor if self.eyedropper else shapes.get(h, Qt.CursorShape.ArrowCursor))
            return
        kind, start, val = self.drag
        dx, dy = sp.x() - start.x(), sp.y() - start.y()
        s = self.scene
        changed = False
        mg = getattr(self, "_merge", False)
        if kind == "bar-size" and s.editable("taskbar"):
            edge = s.get("taskbar", "edge")
            delta = {"bottom": -dy, "top": dy, "left": dx, "right": -dx}[edge]
            changed = s.set("taskbar", "height", max(24, min(200, int(round(val + delta)))), merge=mg)
        elif kind == "title" and s.editable("frames"):
            changed = s.set("frames", "title_height", max(40, min(120, int(round(val + SCALE[0] * dy)))), merge=mg)
        elif kind == "gap" and s.editable("taskbar"):
            d = dy if self.vertical() else dx
            changed = s.set("taskbar", "tasks.gap", max(0, min(100, int(round(val + d)))), merge=mg)
        elif kind in ("menu-w", "menu-h") and s.editable("startmenu"):
            edge = s.get("taskbar", "edge")
            if kind == "menu-w":
                d = -dx if edge == "right" else dx
                changed = s.set("startmenu", "width", max(360, min(1000, int(round(val + d)))), merge=mg)
            else:
                d = dy if edge in ("top", "left", "right") else -dy
                changed = s.set("startmenu", "height", max(380, min(1400, int(round(val + d)))), merge=mg)
        elif kind == "corner" and s.editable("frames"):
            changed = s.set("frames", "corner_radius", max(0, min(12, int(round(val - dx / 4.0)))), merge=mg)
        elif kind == "notes-w" and s.editable("notes"):
            changed = s.set("notes", "panel_width", max(320, min(640, int(round(val - dx)))), merge=mg)
        elif kind == "thumb" and s.editable("alttab"):
            changed = s.set("alttab", "thumb_height", max(48, min(400, int(round(val + dy)))), merge=mg)
        if changed:
            self._merge = True
            self.changed.emit()
            self.update()

    def mouseReleaseEvent(self, ev):
        if self.drag and self.drag[0] == "bar-move" and self.scene.editable("taskbar"):
            sp = self.to_screen(ev.position())
            d = {"top": sp.y(), "bottom": SCREEN.height() - sp.y(), "left": sp.x(), "right": SCREEN.width() - sp.x()}
            edge = min(d, key=d.get)
            moved = (sp - self.drag[1])
            if abs(moved.x()) + abs(moved.y()) > 40 and self.scene.set("taskbar", "edge", edge):
                self.changed.emit()
                self.update()
        self.drag = None

    # ------------------------------------------------------------ drawing
    def wallpaper_pixmap(self):
        img = self.v("wallpaper", "image")
        if self._wp_cache[0] != img:
            pm = QPixmap(img) if img and os.path.isfile(img) else QPixmap()
            self._wp_cache = (img, pm if not pm.isNull() else None)
        return self._wp_cache[1]

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().window())
        o, k = self.origin(), self.k()
        p.translate(o)
        p.scale(k, k)
        p.setClipRect(QRect(0, 0, SCREEN.width(), SCREEN.height()))
        self.draw_wallpaper(p)
        self.draw_desktop_icons(p)
        self.draw_window(p, BACK, active=False)
        self.draw_window(p, WIN, active=True)
        if self.show_notes:
            self.draw_notes(p)
        elif self.selected == "notes":
            self.draw_toast(p)
        if self.show_start:
            self.draw_start(p)
        self.draw_taskbar(p)
        if self.show_alttab:
            self.draw_alttab(p)
        self.draw_selection(p)
        p.end()
        self.paints += 1

    DESKTOP_NAMES = ("This PC", "Recycle Bin", "Documents")

    def desktop_icon_rects(self):
        """[(icon rect, name rect)] of three desktop icons down the left edge (icon_size, lines)."""
        z = max(8, int(self.v("desktop", "icon_size") or 48))
        lines = max(1, int(self.v("desktop", "label.lines") or 2))
        cell = max(z + 28, 76)
        bar, edge = self.bar_rect(), self.v("taskbar", "edge")
        x0 = bar.right() + 1 + 12 if edge == "left" else 12          # the work area: never under the bar
        y = bar.bottom() + 1 + 12 if edge == "top" else 12
        out = []
        for _n in self.DESKTOP_NAMES:
            icon = QRect(x0 + (cell - z) // 2, y, z, z)
            name = QRect(x0, y + z + 4, cell, 17 * min(lines, 2))
            out.append((icon, name))
            y += z + 4 + name.height() + 14
        return out

    def draw_desktop_icons(self, p):
        try:
            from nfua_common import fonts
            fam = self.v("desktop", "label.font") or ""
            fam = fonts.family(fam[5:]) if fam.startswith("role:") else fam
        except Exception:
            fam = None
        font = crisp.px_font(13, family=fam) if fam else crisp.px_font(13)
        p.setFont(font)
        acc = QColor(self.scene.accent())
        for (icon, name), text in zip(self.desktop_icon_rects(), self.DESKTOP_NAMES):
            p.fillRect(icon, acc)
            p.fillRect(icon.adjusted(icon.width() // 5, icon.height() // 5, -icon.width() // 5, -icon.height() // 2),
                       QColor("#ffffff"))
            flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap)
            if self.v("desktop", "label.shadow"):
                p.setPen(QColor("#000000"))
                p.drawText(name.translated(1, 1), flags, text)
            p.setPen(QColor("#ffffff"))
            p.drawText(name, flags, text)

    def draw_wallpaper(self, p):
        full = QRect(0, 0, SCREEN.width(), SCREEN.height())
        p.fillRect(full, QColor(self.v("wallpaper", "color")))
        if self.v("wallpaper", "mode") == "color":
            return                       # Background = Solid colour: the picture is not shown
        pm = self.wallpaper_pixmap()
        if pm is None:
            return
        style = self.v("wallpaper", "style")
        w, h = pm.width(), pm.height()
        if style in ("fill", "span"):
            s = max(full.width() / w, full.height() / h)
        elif style == "fit":
            s = min(full.width() / w, full.height() / h)
        elif style == "stretch":
            p.drawPixmap(full, pm)
            return
        elif style == "tile":
            p.drawTiledPixmap(full, pm)
            return
        else:
            s = 1.0
        dw, dh = w * s, h * s
        p.drawPixmap(QRectF((full.width() - dw) / 2, (full.height() - dh) / 2, dw, dh), pm, QRectF(0, 0, w, h))

    def mode_colours(self, which):
        return theme.LIGHT if self.v("mode", which) == "light" else theme.DARK

    def radius(self):
        return max(0, int(self.v("frames", "corner_radius")))

    def window_path(self, win):
        """The window's outline: rounded top corners (corner_radius, logical px), square bottom."""
        from PyQt6.QtGui import QPainterPath
        r = self.radius()
        path = QPainterPath()
        x, y, w, h = win.left(), win.top(), win.width(), win.height()
        path.moveTo(x, y + h)
        path.lineTo(x, y + r)
        if r:
            path.arcTo(QRectF(x, y, 2 * r, 2 * r), 180, -90)
        path.lineTo(x + w - r, y)
        if r:
            path.arcTo(QRectF(x + w - 2 * r, y, 2 * r, 2 * r), 90, -90)
        path.lineTo(x + w, y + h)
        path.closeSubpath()
        return path

    def title_font(self):
        """The title font from title_font (a role or a family), title_font_size (points), bold."""
        v = str(self.v("frames", "title_font") or "role:ui")
        fam = None
        try:
            from nfua_common import fonts
            fam = fonts.family(v[5:]) if v.startswith("role:") else v
        except Exception:
            fam = None
        px = int(self.v("frames", "title_font_size")) * 96 / 72.0
        return crisp.px_font(px, bold=bool(self.v("frames", "title_font_bold")), family=fam) if fam else \
            crisp.px_font(px, bold=bool(self.v("frames", "title_font_bold")))

    def draw_window(self, p, win, active):
        c = self.mode_colours("apps")
        b = self.border_w()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, self.radius() > 0)
        p.setClipPath(self.window_path(win))
        border = self.v("frames", "accent_color") if (active and self.v("frames", "accent_border")) \
            else self.v("frames", "border_color")
        p.fillRect(win, QColor(border))
        p.fillRect(win.adjusted(b, b, -b, -b), QColor(c["window"]))
        tr = self.title_rect(win)
        p.fillRect(tr, QColor(self.v("frames", "title_active" if active else "title_inactive")))
        text_c = self.v("frames", "text_active" if active else "text_inactive")
        bw = int(self.title_h() * 1.53)
        al = self.v("frames", "title_alignment")
        flags = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
                 "right": Qt.AlignmentFlag.AlignRight}[al] | Qt.AlignmentFlag.AlignVCenter
        text_rect = tr.adjusted(30, 0, -3 * bw - 12, 0)
        p.setFont(self.title_font())
        p.setPen(QColor(text_c))
        p.drawText(text_rect, int(flags), "Active window" if active else "Inactive window")
        # minimise, maximise, close; the close button is shown "under the mouse" in the chosen style
        style = self.v("frames", "button_style")
        cr = self.close_rect(win)
        glyph_c = QColor(text_c)
        if active and style == "current":
            p.fillRect(cr, QColor(self.v("frames", "close_hover")))
        elif active and style == "flat":
            glyph_c = QColor(self.v("frames", "close_hover"))
        pen = QPen(glyph_c, max(1.0, self.title_h() / 30.0))
        s = self.title_h() * 0.18
        for i, glyph in enumerate(("close", "max", "min")):
            cx = cr.center().x() - i * bw
            cy = cr.center().y()
            p.setPen(pen if glyph == "close" else QPen(QColor(text_c), pen.widthF()))
            if style == "outline":
                p.drawRect(QRectF(cx - bw / 2 + 4, tr.top() + 4, bw - 8, tr.height() - 8))
            if glyph == "close":
                p.drawLine(QPointF(cx - s, cy - s), QPointF(cx + s, cy + s))
                p.drawLine(QPointF(cx - s, cy + s), QPointF(cx + s, cy - s))
            elif glyph == "max":
                p.drawRect(QRectF(cx - s, cy - s, 2 * s, 2 * s))
            else:
                p.drawLine(QPointF(cx - s, cy), QPointF(cx + s, cy))
        body = win.adjusted(b + 20, b + self.title_h() + 20, -b - 20, -b - 20)
        p.setPen(QColor(c["text_dim"]))
        p.setFont(crisp.px_font(14))
        p.drawText(body, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                   "Program window" if active else "")
        p.restore()

    def bar_colour(self):
        if self.v("taskbar", "accent") and self.v("mode", "shell") == "dark":
            return QColor(self.scene.bar_colour("accent"))
        return QColor(self.scene.bar_colour("background"))

    def draw_taskbar(self, p):
        """The bar in its colours (colors.* or the look's own): button 1 active, 2 running, 3 under
        the pointer; the edge line on the bar's inner side; the clock in the text colour."""
        bar = self.bar_rect()
        col = self.scene.bar_colour
        p.fillRect(bar, self.bar_colour())
        edge = self.v("taskbar", "edge")
        line = {"bottom": QRect(bar.left(), bar.top(), bar.width(), 1),
                "top": QRect(bar.left(), bar.bottom(), bar.width(), 1),
                "left": QRect(bar.right(), bar.top(), 1, bar.height()),
                "right": QRect(bar.left(), bar.top(), 1, bar.height())}[edge]
        if self.v("taskbar", "colors.edge"):          # the looks draw no edge line of their own
            p.fillRect(line, QColor(col("edge")))
        fg = QColor(col("text"))
        st = self.start_rect()
        p.setPen(QPen(fg, 2))
        p.drawRect(QRectF(st.center().x() - 8, st.center().y() - 8, 16, 16))
        looks = (("active", "active_line"), ("running", "running_line"), ("hover", "running_line"))
        for i, r in enumerate(self.task_buttons()):
            bg, ln = looks[i] if i < len(looks) else (None, None)
            if bg:
                p.fillRect(r, QColor(col(bg)))
            p.setPen(QPen(fg, 2))
            p.drawRect(QRectF(r.center().x() - 10, r.center().y() - 10, 20, 20))
            if ln:
                mark = QRect(r.left() + 4, r.bottom() - 2, r.width() - 8, 3) if not self.vertical() else \
                    QRect(r.left() + 1, r.top() + 4, 3, r.height() - 8)
                p.fillRect(mark, QColor(col(ln)))
        p.setFont(crisp.px_font(13))
        p.setPen(fg)
        if self.vertical():
            p.drawText(QRect(bar.left(), bar.bottom() - 50, bar.width(), 40), int(Qt.AlignmentFlag.AlignCenter), "12:00")
        else:
            p.drawText(QRect(bar.right() - 100, bar.top(), 90, bar.height()), int(Qt.AlignmentFlag.AlignCenter), "12:00")

    def draw_start(self, p):
        r = self.start_menu_rect()
        shell = self.mode_colours("shell")
        p.fillRect(r, QColor(shell["window"]))
        lt = self.v("startmenu", "left_theme")
        left = {"light": "#f2f2f2", "dark": "#1f1f1f", "black": "#000000"}.get(lt, "#ffffff")
        lw = max(200, r.width() - int(self.v("startmenu", "right_width")))
        lr = QRect(r.left(), r.top(), lw, r.height())
        p.fillRect(lr, QColor(left))
        left_text = QColor("#000000" if lt in ("follow", "light") else "#ffffff")
        rh, ic, fp = int(self.v("startmenu", "row_height")), int(self.v("startmenu", "icon_size")), int(self.v("startmenu", "font_px"))
        try:
            from nfua_common import fonts
            fam = fonts.family(self.v("startmenu", "font_role"))
        except Exception:                # an unknown role: the UI font
            fam = None
        font = crisp.px_font(fp, family=fam) if fam else crisp.px_font(fp)
        p.setFont(font)
        y = r.top() + 8
        n = 0
        while y + rh <= r.bottom() - 60 and n < 11:
            p.fillRect(QRect(lr.left() + 8, y + (rh - ic) // 2, ic, ic), QColor(self.scene.accent()))
            p.setPen(left_text)
            p.drawText(QRect(lr.left() + 16 + ic, y, lw - ic - 24, rh), int(Qt.AlignmentFlag.AlignVCenter), "Program %d" % (n + 1))
            y += rh
            n += 1
        p.setPen(QColor(shell["text"]))
        for i, name in enumerate(("Documents", "Pictures", "Downloads", "This PC", "Control Panel", "Settings")):
            p.drawText(QRect(lr.right() + 12, r.top() + 12 + i * (fp + 18), r.width() - lw - 16, fp + 12),
                       int(Qt.AlignmentFlag.AlignVCenter), name)

    def tile_colours(self, lit):
        """(background, text) of a quick action: lit = accent (accent_tiles) or a lighter grey."""
        shell = self.mode_colours("shell")
        light = self.v("mode", "shell") == "light"
        if lit:
            if self.v("notes", "accent_tiles"):
                return QColor(self.scene.accent()), QColor("#ffffff")
            return QColor("#c8c8c8" if light else "#5a5a5a"), QColor(shell["text"])
        return QColor("#e2e2e2" if light else "#3a3a3a"), QColor(shell["text"])

    def draw_notes(self, p):
        r = self.notes_rect()
        shell = self.mode_colours("shell")
        p.fillRect(r, QColor(shell["window"]))
        p.setPen(QColor(shell["text"]))
        p.setFont(crisp.px_font(15))
        p.drawText(r.adjusted(20, 20, -20, -20), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                   "Notifications")
        p.setFont(crisp.px_font(11))
        for i, t in enumerate(self.notes_tiles()):
            bg, fg = self.tile_colours(i in (0, 2, 5))          # three quick actions are on
            p.fillRect(t, bg)
            p.setPen(fg)
            p.drawText(t.adjusted(6, 0, -4, -6), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom),
                       "Action %d" % (i + 1))

    def draw_toast(self, p):
        t = self.toast_rect()
        shell = self.mode_colours("shell")
        p.fillRect(t, QColor(shell["window"]))
        p.setPen(QPen(QColor(shell["text_dim"]), 1))
        p.drawRect(t.adjusted(0, 0, -1, -1))
        p.setPen(QColor(shell["text"]))
        p.setFont(crisp.px_font(13))
        p.drawText(t.adjusted(14, 12, -12, -12), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                   "A notification\npops up here")

    def draw_alttab(self, p):
        panel, thumbs = self.alttab_rects()
        p.fillRect(panel, QColor(32, 32, 32, 235))
        p.setPen(QColor("#ffffff"))
        p.setFont(crisp.px_font(13))
        for i, t in enumerate(thumbs):
            p.fillRect(t, QColor(self.mode_colours("apps")["window"]))
            p.fillRect(QRect(t.left(), t.top(), t.width(), max(4, t.height() // 10)), QColor(self.v("frames", "title_active")))
            if i == 1:
                p.setPen(QPen(QColor("#ffffff"), 3))
                p.drawRect(t.adjusted(-4, -4, 4, 4))
            p.drawText(QRect(t.left(), t.top() - 24, t.width(), 22), int(Qt.AlignmentFlag.AlignLeft), "Window %d" % (i + 1))

    def element_rect(self, el):
        if el == "taskbar":
            return self.bar_rect()
        if el == "taskbuttons":
            tb = self.task_buttons()
            return tb[0].united(tb[-1])
        if el in ("title", "titletext"):
            return self.title_rect(WIN)
        if el == "close":
            return self.close_rect(WIN)
        if el == "border":
            return WIN
        if el == "startmenu":
            return self.start_menu_rect() if self.show_start else self.start_rect()
        if el == "alttab":
            return self.alttab_rects()[0]
        if el == "notes":
            return self.notes_rect() if self.show_notes else self.toast_rect()
        if el == "desktopicons":
            r = self.desktop_icon_rects()
            return r[0][0].united(r[-1][1]).united(QRect(r[0][1].left(), r[0][0].top(), 1, 1))
        return QRect(0, 0, SCREEN.width(), SCREEN.height())

    def draw_selection(self, p):
        r = self.element_rect(self.selected)
        pen = QPen(QColor(ACCENT), 3 / max(self.k(), 0.1) / 2, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(r).adjusted(2, 2, -2, -2))
        hs = 12
        p.setPen(QPen(QColor("#ffffff"), 2))
        for name, pt in self.handle_points().items():
            p.fillRect(QRectF(pt.x() - hs / 2, pt.y() - hs / 2, hs, hs), QColor(ACCENT))
            p.drawRect(QRectF(pt.x() - hs / 2, pt.y() - hs / 2, hs, hs))

    def image(self):
        """The drawing as a QImage (tests read its pixels)."""
        img = QImage(self.size() * self.devicePixelRatioF(), QImage.Format.Format_ARGB32)
        img.setDevicePixelRatio(self.devicePixelRatioF())
        self.render(img)
        return img
