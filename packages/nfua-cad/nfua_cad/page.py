"""Painting of the Ctrl+Alt+Del page (the classic look) from the model. No X calls, no input."""

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget

from nfua_common.qt import crisp

AL = Qt.AlignmentFlag
LEFT = AL.AlignLeft | AL.AlignVCenter
CENTER = AL.AlignCenter
RIGHT = AL.AlignRight | AL.AlignVCenter


def page_bg(accent):
    """The classic Ctrl+Alt+Del blue: the default accent #0078d7 gives #0063b1; another accent is
    darkened the same way."""
    a = QColor(accent)
    if a.name().lower() == "#0078d7":
        return "#0063b1"
    return QColor.fromRgbF(a.redF() * 0.82, a.greenF() * 0.82, a.blueF() * 0.82).name()


def look(mode, accent="#0078d7"):
    if mode == "light":
        return {"bg": "#f2f2f2", "text": "#000000", "dim": "#4c4c4c", "frame": "#000000",
                "hover": QColor(0, 0, 0, 20), "press": QColor(0, 0, 0, 40),
                "btn": "#cccccc", "btn_hover": "#b8b8b8", "btn_text": "#000000",
                "primary": "#0067c0", "primary_text": "#ffffff", "disabled": "#9a9a9a",
                "panel": "#ffffff", "panel_border": "#c4c4c4",
                "warn_bg": "#fff4ce", "warn_text": "#000000", "warn_icon": "#9d5d00",
                "menu": "#f2f2f2", "menu_hover": "#dadada", "menu_border": "#c4c4c4", "menu_text": "#000000",
                "banner": "#f2f2f2", "banner_text": "#000000", "banner_border": "#c4c4c4"}
    return {"bg": page_bg(accent), "text": "#ffffff", "dim": QColor(255, 255, 255, 190), "frame": "#ffffff",
            "hover": QColor(255, 255, 255, 30), "press": QColor(255, 255, 255, 60),
            "btn": QColor(255, 255, 255, 51), "btn_hover": QColor(255, 255, 255, 80), "btn_text": "#ffffff",
            "primary": "#ffffff", "primary_text": page_bg(accent), "disabled": QColor(255, 255, 255, 110),
            "panel": QColor(0, 0, 0, 56), "panel_border": QColor(255, 255, 255, 40),
            "warn_bg": QColor(0, 0, 0, 70), "warn_text": "#fff1a8", "warn_icon": "#ffd04a",
            "menu": "#2b2b2b", "menu_hover": "#414141", "menu_border": "#3f3f3f", "menu_text": "#ffffff",
            "banner": "#2b2b2b", "banner_text": "#ffffff", "banner_border": "#3f3f3f"}


KIND_TEXT = {"hung": "Not responding",       # + " for N s" (row_detail)
             "slow": "Not answering yet",      # + " (N s)"
             "hidden_game": "Window hidden",
             "focused": "Last active window", "fullscreen": "Full screen", "popup": "Popup window",
             "window": "Running"}
FOOTER = "Screen frozen? Ctrl+Alt+F3 opens a text console, or use SSH from the other PC."


def row_detail(r):
    bits = []
    app = r.get("app") or ""
    title = r.get("title") or ""
    if app and app != title and not title.startswith(app + " ("):
        bits.append(app)
    if r.get("pid"):
        bits.append("pid %d%s" % (r["pid"], "" if r.get("sure") else " (claimed)"))
    else:
        bits.append("unknown process")
    if r.get("hint"):
        bits.append(r["hint"])
    if r.get("kind") == "hung" and r.get("age"):
        bits.append("Not responding for %d s" % int(r["age"]))
    elif r.get("kind") == "slow":
        bits.append("Not answering for %d s" % max(1, int(r.get("age") or 0)))
    else:
        bits.append(KIND_TEXT.get(r.get("kind"), ""))
    if r.get("protection") == "critical":
        bits.append("part of the system: can't be ended here")
    elif r.get("protection") == "session":
        bits.append("part of the session")
    if r.get("group"):
        n = len(r["group"])
        bits.append("game: %d %s" % (n, "process" if n == 1 else "processes"))
    if r.get("state"):
        bits.append(r["state"])
    return " · ".join(b for b in bits if b)


class Page(QWidget):
    """The full-screen override-redirect window. `paint_hooks` run once after each paint."""

    def __init__(self, model, mode="dark", accent="#0078d7"):
        super().__init__(None, Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("nfua-cad")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.m = model
        self.mode, self.accent = mode, accent
        self.c = look(mode, accent)
        self.pointer = None              # (x, y) drawn by us in raw pointer mode
        self.footer = True
        self.painted = 0
        self.paint_hooks = []

    def set_mode(self, mode, accent="#0078d7"):
        self.mode, self.accent = mode, accent
        self.c = look(mode, accent)
        self.update()

    def px(self, v):
        return self.m.px(v)

    def font(self, size, bold=False):
        return crisp.px_font(self.px(size), bold)

    def text(self, p, rect, flags, s, color, size, bold=False):
        crisp.draw_text(p, QRect(*rect) if not isinstance(rect, QRect) else rect, flags, s, QColor(color),
                        self.font(size, bold))

    # ---------------------------------------------------------------- paint
    def paintEvent(self, _e):
        p = QPainter(self)
        c, m = self.c, self.m
        p.fillRect(self.rect(), QColor(c["bg"]))
        items = m.layout()
        if m.page == "confirm" and m.confirm:
            self.paint_confirm(p, items)
        else:
            self.paint_panel(p, items)
            if m.page == "troubleshoot":
                links = [it for it in items if it.kind == "link"]
                if links:
                    x, y, w, h = links[0].rect
                    self.text(p, (x, y - self.px(60), self.px(600), self.px(40)), LEFT, "Troubleshoot", c["text"], 28)
            for it in items:
                if it.kind == "link":
                    self.paint_link(p, it)
            self.paint_warning(p)
        for it in items:
            if it.kind == "button" and m.page != "confirm" and not it.id.startswith(("end:", "force:", "game:")):
                self.paint_button(p, it)
            elif it.kind == "corner":
                self.paint_link(p, it, size=16)
            elif it.kind == "icon":
                self.paint_power(p, it)
        if m.status:
            sr = m.status_rect()
            self.text(p, sr, CENTER, m.status, c["text"], 16)
        if self.footer and m.page in ("main", "troubleshoot"):
            mx, my, mw, mh = m.mon
            self.text(p, (mx, my + mh - self.px(30), mw, self.px(20)), CENTER, FOOTER, c["dim"], 13)
        if m.power_open:
            self.paint_menu(p, [it for it in items if it.kind == "menu"])
        if self.pointer is not None and m.raw_ptr:
            self.paint_pointer(p, *self.pointer)
        p.end()
        self.painted += 1
        hooks, self.paint_hooks = self.paint_hooks, []
        for h in hooks:
            h()

    def focused(self, it):
        return self.m.focus_visible and self.m.focus == it.id

    def paint_link(self, p, it, size=20):
        c = self.c
        x, y, w, h = it.rect
        if self.m.pressed == it.id:
            p.fillRect(QRect(x, y, w, h), c["press"])
        elif self.m.hover == it.id:
            p.fillRect(QRect(x, y, w, h), c["hover"])
        if self.focused(it):
            self.frame(p, (x, y, w, h), c["frame"])
        self.text(p, (x + self.px(12), y, w - self.px(16), h), LEFT, it.label, c["text"] if it.enabled else c["disabled"], size)

    def frame(self, p, rect, color, width=2):
        x, y, w, h = rect
        pw = self.px(width) // 2 * 2 or 2
        pen = QPen(QColor(color), pw)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(x + pw / 2, y + pw / 2, w - pw, h - pw))

    def paint_button(self, p, it, primary=False):
        c = self.c
        x, y, w, h = it.rect
        if not it.enabled:
            bg, fg = c["btn"], c["disabled"]
        elif primary:
            bg, fg = c["primary"], c["primary_text"]
        else:
            bg = c["btn_hover"] if self.m.hover == it.id or self.m.pressed == it.id else c["btn"]
            fg = c["btn_text"]
        p.fillRect(QRect(x, y, w, h), QColor(bg) if isinstance(bg, str) else bg)
        if self.m.hover == it.id and it.enabled and primary:
            p.fillRect(QRect(x, y, w, h), c["press"])
        if self.focused(it) and not primary:
            self.frame(p, (x, y, w, h), c["frame"])
        self.text(p, (x, y, w, h), CENTER, it.label, fg, 15)

    def paint_power(self, p, it):
        c = self.c
        x, y, w, h = it.rect
        if self.m.hover == it.id or self.m.power_open:
            p.fillRect(QRect(x, y, w, h), c["hover"])
        if self.focused(it):
            self.frame(p, (x, y, w, h), c["frame"])
        r = self.px(10)
        cx, cy = x + w / 2, y + h / 2
        pen = QPen(QColor(c["text"]), max(2, self.px(1.5)))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(cx - r, cy - r + self.px(1), 2 * r, 2 * r), 60 * 16, -300 * 16)
        p.drawLine(QPointF(cx, cy - r - self.px(1)), QPointF(cx, cy + self.px(1)))

    def paint_menu(self, p, rows):
        if not rows:
            return
        c = self.c
        mr = self.m.power_menu_rect()
        p.fillRect(QRect(*mr), QColor(c["menu"]))
        self.frame(p, mr, c["menu_border"], 1)
        for it in rows:
            x, y, w, h = it.rect
            if self.m.hover == it.id or (self.m.focus == it.id and self.m.focus_visible):
                p.fillRect(QRect(x, y, w, h), QColor(c["menu_hover"]))
            self.text(p, (x + self.px(16), y, w - self.px(20), h), LEFT, it.label, c["menu_text"], 15)

    def paint_panel(self, p, items):
        m, c = self.m, self.c
        pr = m.panel_rect()
        if not pr:
            if m.page == "main" and m.checking_n and not m.checking:
                mx, my, mw, mh = m.mon
                n = m.checking_n
                self.text(p, (mx, my + self.px(90), mw, self.px(30)), CENTER,
                          "Waiting for %d window%s to answer\u2026" % (n, "" if n == 1 else "s"), c["dim"], 16)
            elif m.page == "main" and m.checking and m.raw:
                mx, my, mw, mh = m.mon
                self.text(p, (mx, my + self.px(90), mw, self.px(30)), CENTER,
                          "Looking for the program that holds the keyboard…", c["dim"], 16)
            return
        x, y, w, h = pr
        p.fillRect(QRect(x, y, w, h), c["panel"] if not isinstance(c["panel"], str) else QColor(c["panel"]))
        self.frame(p, pr, c["panel_border"], 1)
        kinds = [r.get("kind") for r in m.rows]
        nh = kinds.count("hung")
        head = ("Not responding" if nh else "Not answering yet" if "slow" in kinds
                else "These may be holding the keyboard and mouse" if m.raw and set(kinds) & {"focused", "popup"}
                else "Programs")
        self.text(p, (x + self.px(20), y + self.px(10), w - self.px(40), self.px(34)), LEFT, head, c["text"], 20)
        if len(m.rows) > 1:
            vis = m.visible()
            more = ("%d–%d of %d programs" % (vis.start + 1, vis.stop, len(m.rows))
                    if len(m.rows) > len(vis) else "%d programs" % len(m.rows))
            if len(m.rows) > len(vis):
                more += "  ↑↓ / wheel"
            self.text(p, (x + self.px(20), y + self.px(14), w - self.px(40), self.px(30)), RIGHT, more, c["dim"], 13)
        for i in m.visible():
            r = m.rows[i]
            ry = y + self.px(52) + (i - m.top) * self.px(56)
            if m.focus_visible and m.focus.split(":")[-1] == str(i) and m.focus.startswith(("end:", "force:", "game:")):
                p.fillRect(QRect(x + self.px(4), ry, w - self.px(8), self.px(52)), c["hover"])
            tw = w - self.px(20) - self.px(360)
            self.text(p, (x + self.px(20), ry + self.px(4), tw, self.px(24)), LEFT,
                      crisp.elide(r.get("title") or "", self.font(16, True), 1.0, tw), c["text"], 16, True)
            self.text(p, (x + self.px(20), ry + self.px(28), tw, self.px(20)), LEFT,
                      crisp.elide(row_detail(r), self.font(13), 1.0, tw), c["dim"], 13)
        for it in items:
            if it.id.startswith(("end:", "force:", "game:")):
                self.paint_button(p, it, primary=self.focused(it))

    def paint_warning(self, p):
        r = self.m.warning_rect()
        if not r:
            return
        c, m = self.c, self.m
        x, y, w, h = r
        p.fillRect(QRect(x, y, w, h), c["warn_bg"] if not isinstance(c["warn_bg"], str) else QColor(c["warn_bg"]))
        # warning triangle
        s = self.px(22)
        tx, ty = x + self.px(16), y + (h - s) // 2
        tri = QPolygonF([QPointF(tx + s / 2, ty), QPointF(tx + s, ty + s), QPointF(tx, ty + s)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["warn_icon"]))
        p.drawPolygon(tri)
        self.text(p, (tx, ty + self.px(4), s, s - self.px(3)), CENTER, "!", "#000000", 14, True)
        what = ("keyboard and mouse" if m.raw_kbd and m.raw_ptr else "keyboard" if m.raw_kbd else "mouse")
        first = "Another program holds the %s. Keys you press here also reach it." % what if m.raw_kbd else \
            "Another program holds the mouse. Clicks here also reach it."
        second = "Force kill it (F) to get them back." if m.rows else "Pick a window to end (K) if you know which one."
        lx = tx + s + self.px(14)
        self.text(p, (lx, y + self.px(6), w - (lx - x) - self.px(10), self.px(22)), LEFT, first, c["warn_text"], 15)
        self.text(p, (lx, y + self.px(29), w - (lx - x) - self.px(10), self.px(22)), LEFT, second, c["warn_text"], 15)

    def paint_confirm(self, p, items):
        m, c = self.m, self.c
        cf = m.confirm
        mx, my, mw, mh = m.mon
        y = my + mh // 2 - self.px(160)
        self.text(p, (mx, y, mw, self.px(44)), CENTER, cf.get("title", ""), c["text"], 28)
        y += self.px(60)
        for line in cf.get("lines", [])[:6]:
            self.text(p, (mx + self.px(40), y, mw - self.px(80), self.px(26)), CENTER, line, c["dim"], 16)
            y += self.px(28)
        for it in items:
            self.paint_button(p, it, primary=self.focused(it))

    def paint_pointer(self, p, x, y):
        s = self.m.s
        pts = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]
        poly = QPolygonF([QPointF(x + a * s, y + b * s) for a, b in pts])
        p.setPen(QPen(QColor("#000000"), max(1, int(s))))
        p.setBrush(QColor("#ffffff"))
        p.drawPolygon(poly)


class Banner(QWidget):
    """Pick mode: a slim bar at the top of the primary monitor."""

    def __init__(self, model):
        super().__init__(None, Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("nfua-cad pick")
        self.m = model
        self.c = look("dark")
        self.raw = False
        self.painted = 0
        self.paint_hooks = []

    def place(self):
        mx, my, mw, mh = self.m.mon
        w, h = self.m.px(900), self.m.px(64)
        self.setGeometry(mx + (mw - w) // 2, my + self.m.px(24), w, h)

    def paintEvent(self, _e):
        p = QPainter(self)
        c, m = self.c, self.m
        p.fillRect(self.rect(), QColor(c["banner"]))
        pen = QPen(QColor(c["banner_border"]), max(1, m.px(1)))
        p.setPen(pen)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        crisp.draw_text(p, QRect(0, m.px(6), self.width(), m.px(28)), CENTER,
                        "Click the window you want to end. Esc cancels.", QColor(c["banner_text"]),
                        crisp.px_font(m.px(17)))
        sub = ("The click also reaches that window: another program holds the mouse." if self.raw
               else "Nothing is ended until you choose on the next page.")
        crisp.draw_text(p, QRect(0, m.px(34), self.width(), m.px(22)), CENTER, sub, QColor(c["banner_text"]),
                        crisp.px_font(m.px(13)))
        p.end()
        self.painted += 1
        hooks, self.paint_hooks = self.paint_hooks, []
        for h in hooks:
            h()
