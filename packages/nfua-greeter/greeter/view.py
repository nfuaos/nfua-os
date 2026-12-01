"""The picture of the login screen: the lock screen's LockView (pinned copy in vendor/) plus the
parts only a login screen has. Reused unchanged from lockui: the pictures (built-in blue, acrylic
blur), the clock / date view, the slide-up, the round user picture, the password box for the
normal "Password" prompt, "The password is incorrect" + OK, the power glyph and power menu,
tooltips. Added here: several users (bottom left), other PAM prompts (user name, new password)
and messages, notices with OK, the keyboard layout menu, screens without the sign-in view.

The view only draws and reports clicks; greeter.py decides everything (it alone talks to LightDM
and holds the password)."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
import lockui  # noqa: E402  (pinned copy of the lock screen's ui/lockui.py)

from PyQt6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen  # noqa: E402

WHITE = lockui.WHITE
LEFT_V = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft


def set_font_family(family):
    """The interface font of the pinned lock screen drawing code. The lock screen asks the shell
    library for its "ui" font role; the greeter (user lightdm, no library) takes the family from its
    settings file, which install.py fills from that role."""
    lockui._UI_FAMILY[:] = [family or "sans-serif"]


class GreeterView(lockui.LockView):
    """One per screen. `secondary` screens show only the picture (as the lock screen does)."""

    def __init__(self, s, cfg, secondary=False):
        super().__init__(s, cfg, software_cursor=False)
        self.secondary = secondary
        self.users = []             # [{"name", "display", "image", "logged_in"}]
        self.sel = 0                # index into users; -1 = "Other user" (type the user name)
        self.manual = False         # offer "Other user"
        self.show_users = "auto"
        self.prompt = "Password"    # placeholder of the box
        self.secret = True          # dots (True) or visible text (user name prompt)
        self.text = ""              # visible text of a question prompt
        self.message = ""           # a PAM message under the box
        self.notice = ""            # state "notice": a message with OK
        self.layout_menu = False
        self.layout_items = []      # [(label, long name)]
        self.layout_index = 0
        self.power_items = []       # subset of Sleep, Shut down, Restart
        self.handler = None         # greeter.Controller: key / click / wheel / hover callbacks
        self._avatars = {}
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    # ------------------------------------------------------------ model helpers
    def current(self):
        if self.sel is not None and 0 <= self.sel < len(self.users):
            return self.users[self.sel]
        return {"name": "", "display": "Other user", "image": "", "logged_in": False}

    def users_shown(self):
        if self.show_users is True:
            return True
        if self.show_users is False:
            return False
        return len(self.users) + (1 if self.manual else 0) > 1

    def avatar(self, path, size):
        key = (path or "", round(self.px(size)))
        if key not in self._avatars:
            self._avatars[key] = lockui.user_picture(path or "", key[1])
        return self._avatars[key]

    def menu_items(self):                       # lockui's power menu reads this
        return list(self.power_items)

    def to_lock(self):
        self.layout_menu = False
        self.message = ""
        super().to_lock()

    # ------------------------------------------------------------ painting
    def paint_lock_text(self, p):
        if not self.secondary:
            super().paint_lock_text(p)

    def paint_signin(self, p):
        if self.secondary:
            return
        w, h = self.W, self.H
        cx = w / 2
        u = self.current()
        av = self.avatar(u.get("image"), 192)
        top = h / 2 - self.px(192 + 24 + 52 + 32 + 32) / 2 - self.px(24)
        p.drawImage(QPointF(cx - av.width() / 2, top), av)
        p.setFont(self.font(40, QFont.Weight.Light))
        p.setPen(WHITE)
        name_top = top + av.height() + self.px(18)
        p.drawText(QRectF(0, name_top, w, self.px(56)), Qt.AlignmentFlag.AlignHCenter, u.get("display") or "")
        row = name_top + self.px(56) + self.px(28)
        field_w, btn = self.px(264), self.px(32)
        x0 = cx - (field_w + btn) / 2
        if self.state == "wrong" and self.message:
            self.paint_notice(p, cx, row, self.message)        # PAM's own words (a lockout) + OK
        elif self.state == "wrong":
            self.paint_error(p, cx, row)                       # lockui: "The password is incorrect…" + OK
        elif self.state == "notice":
            self.paint_notice(p, cx, row, self.notice)
        elif self.state in ("welcome", "bye"):
            p.setFont(self.font(28, QFont.Weight.Light))
            p.setPen(WHITE)
            p.drawText(QRectF(0, row - self.px(6), w, self.px(44)), Qt.AlignmentFlag.AlignHCenter,
                       "Welcome" if self.state == "welcome" else self.bye_text)
        else:
            field, arrow = QRectF(x0, row, field_w, btn), QRectF(x0 + field_w, row, btn, btn)
            if self.secret and self.prompt == "Password":
                self.paint_field(p, field, arrow)              # lockui's own box, unchanged
            else:
                self.paint_text_field(p, field, arrow)
            if self.message:
                p.setFont(self.font(15))
                p.setPen(WHITE)
                p.drawText(QRectF(self.px(48), row + btn + self.px(36), w - self.px(96), self.px(96)),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                           self.message)
        # bottom right, right to left: power, network, layout (as lockui)
        y = h - self.px(24 + 48)
        x = w - self.px(24)
        items = []
        if self.cfg["show_power"] and self.power_items:
            items.append(("power", 48))
        if self.cfg["show_network"]:
            items.append(("network", 48))
        items.append(("layout", 56))
        for name, width in items:
            box = QRectF(x - self.px(width), y, self.px(width), self.px(48))
            x -= self.px(width)
            self.rects[name] = box
            if name != "network":
                self.hover_box(p, box, name)
            if name == "power":
                self.paint_power(p, box)
            elif name == "network":
                self.paint_network(p, box)
            else:
                p.setFont(self.font(15))
                p.setPen(WHITE)
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.layout)
        if self.users_shown():
            self.paint_users(p)
        if self.power_menu and "power" in self.rects:
            self.paint_power_menu(p, self.rects["power"])
        if self.layout_menu and "layout" in self.rects:
            self.paint_layout_menu(p, self.rects["layout"])

    def paint_users(self, p):
        """Bottom left: every user (the selected one highlighted), then Other user."""
        rows = [("user:%d" % i, self.avatar(u.get("image"), 48), u.get("display") or u.get("name"),
                 u.get("logged_in")) for i, u in enumerate(self.users)]
        if self.manual:
            rows.append(("user:other", self.avatar("", 48), "Other user", False))
        y = self.H - self.px(24) - self.px(64) * len(rows)
        for name, pic, label, signed_in in rows:
            r = QRectF(self.px(24), y, self.px(280), self.px(64))
            self.rects[name] = r
            selected = name == ("user:%d" % self.sel if self.sel >= 0 else "user:other")
            if selected:
                p.fillRect(r, QColor(255, 255, 255, 50))
            else:
                self.hover_box(p, r, name)
            p.drawImage(QPointF(r.left() + self.px(8), r.top() + self.px(8)), pic)
            p.setPen(WHITE)
            text = r.adjusted(self.px(68), 0, -self.px(8), 0)
            if signed_in:
                p.setFont(self.font(15))
                p.drawText(text.adjusted(0, 0, 0, -self.px(18)), LEFT_V, label)
                p.setFont(self.font(12))
                p.drawText(text.adjusted(0, self.px(22), 0, 0), LEFT_V, "Signed in")
            else:
                p.setFont(self.font(15))
                p.drawText(text, LEFT_V, label)
            y += self.px(64)

    def paint_text_field(self, p, field, arrow):
        """lockui's box for any other prompt: its text as the placeholder; a user name shows as
        text, a secret as dots. Same sizes and colours as lockui.paint_field."""
        s = self.px(1)
        busy = self.state == "busy"
        self.rects["field"] = field
        self.rects["arrow"] = arrow
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(field, QColor(255, 255, 255, 150 if busy else 242))
        p.fillRect(arrow, QColor(255, 255, 255, 110 if self.pressed == "arrow" else
                                 90 if self.hover == "arrow" else 60))
        p.restore()
        c = arrow.center()
        p.save()
        p.setPen(QPen(WHITE, round(1.3 * s), cap=Qt.PenCapStyle.FlatCap, join=Qt.PenJoinStyle.MiterJoin))
        p.drawLine(QPointF(c.x() - 7 * s, c.y()), QPointF(c.x() + 7 * s, c.y()))
        p.drawPolyline([QPointF(c.x() + 1 * s, c.y() - 6 * s), QPointF(c.x() + 7 * s, c.y()),
                        QPointF(c.x() + 1 * s, c.y() + 6 * s)])
        p.restore()
        pad = self.px(10)
        f = self.font(15)
        if self.secret and self.dots:
            d, pitch = self.px(7), self.px(10)
            n = min(self.dots, int((field.width() - pad * 2) // pitch))
            p.setBrush(QColor("#000000"))
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(n):
                p.drawEllipse(QRectF(field.left() + pad + i * pitch, field.center().y() - d / 2, d, d))
            caret_x = field.left() + pad + n * pitch + self.px(1)
        elif not self.secret and self.text:
            p.setFont(f)
            p.setPen(QColor("#000000"))
            fm = QFontMetricsF(f)
            shown = fm.elidedText(self.text, Qt.TextElideMode.ElideLeft, field.width() - pad * 2 - self.px(2))
            p.drawText(field.adjusted(pad, 0, 0, 0), LEFT_V, shown)
            caret_x = field.left() + pad + fm.horizontalAdvance(shown) + self.px(1)
        else:
            p.setFont(f)
            p.setPen(QColor("#6d6d6d"))
            p.drawText(field.adjusted(pad, 0, 0, 0), LEFT_V, self.prompt)
            caret_x = field.left() + pad
        if not busy:
            p.fillRect(QRectF(round(caret_x), field.center().y() - self.px(9), max(1, round(s)), self.px(18)),
                       QColor("#000000"))
        if self.caps and self.secret:
            self.paint_tooltip(p, QPointF(field.left(), field.bottom() + self.px(6)), "Caps Lock is on")

    def paint_notice(self, p, cx, row, text):
        """lockui.paint_error with another text (session start or power failed, wrong user name, PAM's
        reason for a failed attempt). Long lines wrap; more lines grow downwards, OK moves with them."""
        f = self.font(15)
        p.setFont(f)
        p.setPen(WHITE)
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
        box = QRectF(self.px(48), row - self.px(8), self.W - self.px(96), self.px(24))
        need = QFontMetricsF(f).boundingRect(box.adjusted(0, 0, 0, self.px(400)), flags, text).height()
        extra = max(text.count("\n") * self.px(22), need - self.px(24))   # the old spacing for given lines
        p.drawText(box.adjusted(0, 0, 0, extra), flags, text)
        b = QRectF(cx - self.px(148), row + self.px(32) + extra, self.px(296), self.px(32))
        self.rects["ok"] = b
        s = self.px(1)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(b, QColor(255, 255, 255, 90 if self.pressed == "ok" else 70 if self.hover == "ok" else 50))
        p.setPen(QPen(QColor(255, 255, 255, 200), 2 * s))
        p.drawRect(b.adjusted(s, s, -s, -s))
        p.restore()
        p.setPen(WHITE)
        p.drawText(b, Qt.AlignmentFlag.AlignCenter, "OK")

    def paint_layout_menu(self, p, anchor):
        """The input indicator list: short name, long name; the current one marked."""
        items = self.layout_items
        ih, mw = self.px(48), self.px(300)
        r = QRectF(anchor.right() - mw, anchor.top() - self.px(8) - ih * len(items) - self.px(16), mw,
                   ih * len(items) + self.px(16))
        self.rects["lmenu"] = r
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(r, QColor(43, 43, 43, 242))
        p.setPen(QPen(QColor(118, 118, 118), self.px(1)))
        p.drawRect(r.adjusted(self.px(.5), self.px(.5), -self.px(.5), -self.px(.5)))
        for i, (short, long_name) in enumerate(items):
            ir = QRectF(r.left() + self.px(1), r.top() + self.px(8) + i * ih, mw - self.px(2), ih)
            self.rects["lmenu:%d" % i] = ir
            if i == self.layout_index:
                p.fillRect(ir, QColor(255, 255, 255, 30))
                p.fillRect(QRectF(ir.left(), ir.top() + self.px(8), self.px(3), ih - self.px(16)), QColor("#0078d7"))
            if self.hover == "lmenu:%d" % i:
                p.fillRect(ir, QColor(255, 255, 255, 40))
            p.setPen(WHITE)
            p.setFont(self.font(15, QFont.Weight.DemiBold))
            p.drawText(QRectF(ir.left() + self.px(16), ir.top(), self.px(52), ih), LEFT_V, short)
            p.setFont(self.font(15))
            p.drawText(ir.adjusted(self.px(76), 0, -self.px(8), 0), LEFT_V, long_name)
        p.restore()

    def hit(self, pos):
        for name, r in self.rects.items():
            if name.startswith("lmenu:") and r.contains(pos):
                return name
        if "lmenu" in self.rects and self.layout_menu and self.rects["lmenu"].contains(pos):
            return "lmenu"
        h = super().hit(pos)
        return None if h in ("lmenu",) else h

    # ------------------------------------------------------------ input (all decisions in the handler)
    def keyPressEvent(self, e):
        if self.handler:
            self.handler.key_press(e)

    def keyReleaseEvent(self, e):
        if self.handler:
            self.handler.key_release(e)

    def mouseMoveEvent(self, e):
        if self.handler:
            self.handler.mouse_move(self, e.position())

    def mousePressEvent(self, e):
        if self.handler:
            self.handler.mouse_press(self, e.position(), e.button())

    def mouseReleaseEvent(self, e):
        if self.handler:
            self.handler.mouse_release(self, e.position(), e.button())

    def wheelEvent(self, e):
        if self.handler:
            self.handler.wheel(self)
