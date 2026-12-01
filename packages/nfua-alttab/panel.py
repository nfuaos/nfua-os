"""The Alt+Tab panel: a dark box in the middle of the screen with one tile per window.

A tile = small app icon + title on top, the window's picture below; the selected tile has a white
frame; the tile under the pointer shows a close button in its corner. Sizes below are logical px
(as on a 100 % screen); everything is drawn in real screen px, multiplied by the desktop's scale
(2 on this screen). Qt's own scaling is switched off for this process, so text keeps the hard
pixels of the rest of the desktop (see font-rendering/README.md) and pictures are 1:1.
"""
import operator
import os

import bar as barmod

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

MARGIN = 24          # panel edge to the tiles
GAP = 8              # between tiles
PAD = 8              # tile edge to its content
TITLE_H = 24         # icon + title row
TITLE_GAP = 6        # title row to the picture
FRAME = 2            # white frame of the selected tile
ICON = 16
BIG_ICON = 48
CLOSE = 28           # close button, in the tile's top right corner
MIN_THUMB_H = 48

BG = QColor(28, 28, 28)
BORDER = QColor(0x4c, 0x4e, 0x51)       # the window frames' border colour
HOVER = QColor(60, 60, 60)
EMPTY = QColor(43, 43, 43)              # picture box of a window without a picture
WHITE = QColor(255, 255, 255)
CLOSE_RED = QColor(0xe8, 0x11, 0x23)
CLOSE_IDLE = QColor(77, 77, 77)


def title_family(cfg):
    """The title font: the `font` setting when one is chosen, else the shell's ui font role
    (nfua_common.fonts: never a font named in the code)."""
    chosen = (cfg.get("font") or "").strip()
    if chosen:
        return chosen
    try:
        from nfua_common import fonts
        return fonts.family("ui") or "Sans Serif"
    except Exception:                       # an old library: Qt's generic sans
        return "Sans Serif"


def tile_width(w, h, thumb_h):
    return max(round(thumb_h * 0.8), min(round(thumb_h * 1.9), round(w / h * thumb_h)))


def layout(sizes, mon_w, mon_h, thumb_h=180):
    """sizes = [(w, h)] of the windows -> (panel_w, panel_h, thumb_h, [tile dicts]), logical px.
    Rows wrap at 90 % of the screen width; with many windows the pictures shrink until the rows
    fit 90 % of the screen height. Each row is centred."""
    avail_w = int(mon_w * 0.9) - 2 * MARGIN
    avail_h = int(mon_h * 0.9) - 2 * MARGIN
    H = max(MIN_THUMB_H, thumb_h)
    while True:
        tile_h = PAD + TITLE_H + TITLE_GAP + H + PAD
        rows, row, row_w = [], [], 0
        for i, (w, h) in enumerate(sizes):
            tw = tile_width(w, h, H)
            full = tw + 2 * PAD
            if row and row_w + GAP + full > avail_w:
                rows.append((row, row_w))
                row, row_w = [], 0
            row_w += (GAP if row else 0) + full
            row.append((i, tw, full))
        if row:
            rows.append((row, row_w))
        total_h = len(rows) * tile_h + (len(rows) - 1) * GAP
        if total_h <= avail_h or H <= MIN_THUMB_H:
            break
        H = max(MIN_THUMB_H, H - 4)
    inner_w = max((rw for _, rw in rows), default=0)
    panel_w, panel_h = inner_w + 2 * MARGIN, total_h + 2 * MARGIN
    tiles = [None] * len(sizes)
    y = MARGIN
    for r, (row, row_w) in enumerate(rows):
        x = MARGIN + (inner_w - row_w) // 2
        for i, tw, full in row:
            tiles[i] = {"x": x, "y": y, "w": full, "h": tile_h, "row": r,
                        "tx": x + PAD, "ty": y + PAD + TITLE_H + TITLE_GAP, "tw": tw, "th": H}
            x += full + GAP
        y += tile_h + GAP
    return panel_w, panel_h, H, tiles


DARK = {"hover": HOVER, "empty": EMPTY, "text": WHITE, "frame": WHITE, "close_idle": CLOSE_IDLE,
        "close_hot": CLOSE_RED, "close_x": WHITE}


def paint_tile(p, s, metrics, icons, win, t, img, col, selected=False, hovered=False, hover_close=False,
               close_rect=None):
    """One window tile (logical box t, scale s): hover fill, icon + title, picture (or the big
    icon on a plain box), selection frame, close button. Shared by Alt+Tab, Snap Assist and
    Task View; col = colour table (DARK, or Task View's light one)."""
    x, y, w, h = t["x"] * s, t["y"] * s, t["w"] * s, t["h"] * s
    if hovered:
        p.fillRect(x, y, w, h, col["hover"])
    icon = icons.get(win, ICON * s)
    if icon is not None:
        p.drawPixmap(x + PAD * s, y + (PAD + (TITLE_H - ICON) // 2) * s, icon)
    text_x = x + (PAD + ICON + 8) * s
    text_w = max(1, w - (2 * PAD + ICON + 8) * s)
    title = metrics.elidedText(" ".join(win.title[:300].split()), Qt.TextElideMode.ElideRight, text_w)
    p.setPen(col["text"])
    p.drawText(QRect(text_x, y + PAD * s, text_w, TITLE_H * s),
               int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)
    bx, by, bw, bh = t["tx"] * s, t["ty"] * s, t["tw"] * s, t["th"] * s
    if img is None:
        p.fillRect(bx, by, bw, bh, col["empty"])
        size = (BIG_ICON if t["th"] >= BIG_ICON + 16 else 32 if t["th"] >= 40 else ICON) * s
        big = icons.get(win, size)
        if big is not None:
            p.drawPixmap(bx + (bw - size) // 2, by + (bh - size) // 2, big)
    else:
        k = min(bw / img.width(), bh / img.height())
        dw, dh = max(1, round(img.width() * k)), max(1, round(img.height() * k))
        dst = QRect(bx + (bw - dw) // 2, by + (bh - dh) // 2, dw, dh)
        if (dw, dh) == (img.width(), img.height()):
            p.drawImage(dst.topLeft(), img)
        else:                                       # a picture taken for another tile size
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(dst, img)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    if selected:
        f = FRAME * s
        for edge in (QRect(x, y, w, f), QRect(x, y + h - f, w, f), QRect(x, y, f, h), QRect(x + w - f, y, f, h)):
            p.fillRect(edge, col["frame"])
    if hovered and close_rect is not None:
        cx, cy, cw, ch = (v * s for v in close_rect)
        p.fillRect(cx, cy, cw, ch, col["close_hot"] if hover_close else col["close_idle"])
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(col["close_x"], operator.index(s)))
        m = (cw - 10 * s) // 2
        p.drawLine(cx + m, cy + m, cx + cw - m, cy + ch - m)
        p.drawLine(cx + cw - m, cy + m, cx + m, cy + ch - m)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)


class Icons:
    """App icons as pixmaps in screen px: the launcher's icon as the taskbar shows it, else the
    window's own icon, else a plain program icon."""

    def __init__(self, index, x, theme=None):
        self.index, self.x = index, x
        self.cache = {}
        self._serial = -1
        if theme:
            QIcon.setThemeName(theme)

    def get(self, win, px):
        app = self.index.match(win.cls, win.inst, win.hint)
        if self.index.serial != self._serial:               # launchers changed
            self._serial = self.index.serial
            self.cache.clear()
        name = (app.get_string("Icon") or "") if app else ""
        key = ("app", name, px) if name else ("win", win.xid, px)
        if key in self.cache:
            return self.cache[key]
        pm = self._named(name, px) if name else None
        if pm is None:
            key = ("win", win.xid, px)
            pm = self.cache.get(key) or self._own(win.xid, px)
        if pm is None:
            fkey = ("fallback", "", px)
            if fkey not in self.cache:
                self.cache[fkey] = self._named("application-x-executable", px)
            pm = self.cache[fkey]
        self.cache[key] = pm
        return pm

    @staticmethod
    def _named(name, px):
        icon = QIcon(name) if os.path.isabs(name) else QIcon.fromTheme(name)
        if icon.isNull() and not os.path.isabs(name) and "." in name:
            icon = QIcon.fromTheme(name.rsplit(".", 1)[0])      # "foo.png" in an Icon= line
        if icon.isNull():
            return None
        pm = icon.pixmap(QSize(px, px))
        if pm.isNull():
            return None
        if pm.width() != px or pm.height() != px:
            pm = pm.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return pm

    def _own(self, xid, px):
        raw = self.x.icon_data(xid)
        if not raw:
            return None
        best, pos, n = None, 0, len(raw) // 8
        while pos + 2 <= n:
            w = int.from_bytes(raw[pos * 8:pos * 8 + 4], "little")
            h = int.from_bytes(raw[(pos + 1) * 8:(pos + 1) * 8 + 4], "little")
            if w <= 0 or h <= 0 or w > 1024 or h > 1024 or pos + 2 + w * h > n:
                break
            if best is None or (best[0] < px and w > best[0]) or (px <= w < best[0]):
                best = (w, h, pos + 2)
            pos += 2 + w * h
        if best is None:
            return None
        w, h, at = best
        px8 = raw[at * 8:(at + w * h) * 8]
        argb = bytearray(w * h * 4)
        argb[0::4], argb[1::4], argb[2::4], argb[3::4] = px8[0::8], px8[1::8], px8[2::8], px8[3::8]
        img = QImage(bytes(argb), w, h, w * 4, QImage.Format.Format_ARGB32).copy()
        if (w, h) != (px, px):
            img = img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return QPixmap.fromImage(img)

    def prune(self, alive):
        for k in [k for k in self.cache if k[0] == "win" and k[1] not in alive]:
            del self.cache[k]


class Panel(QWidget):
    def __init__(self, icons, thumbs, cfg, scale, on_activate, on_close):
        super().__init__(None, Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.icons, self.thumbs, self.cfg, self.s = icons, thumbs, cfg, scale
        self.on_activate, self.on_close = on_activate, on_close
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_X11DoNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setWindowTitle("nfua-alttab")
        self.wins, self.tiles, self.sel = [], [], 0
        self.hover, self.hover_close, self._pressed = -1, False, None
        self.thumb_h = cfg["thumb_height"]
        self.origin, self.size_l = (0, 0), (0, 0)          # logical px, relative to the screen
        self.on_first_paint = None
        self.on_empty = None                               # a click on no tile (Snap Assist dismisses)
        self._images = {}                                  # xid -> (id of the data, QImage)
        self.set_font()
        self.winId()                                       # create the X window now, not at first use

    def set_font(self):
        self.font_ = QFont(title_family(self.cfg))
        self.font_.setPixelSize(self.cfg["font_px"] * self.s)
        self.metrics = QFontMetrics(self.font_)

    # ---- geometry
    def screen_rect(self):
        """Where Alt+Tab is centred: the work area from the taskbar's geometry file (the bar on
        any edge), else the whole screen (no taskbar file: as before 2026-11-16)."""
        scr = QApplication.primaryScreen()
        g = scr.geometry()
        rect = g.x(), g.y(), g.width(), g.height()          # screen px (Qt scaling is off)
        return barmod.workarea(screen=rect) or rect

    def thumb_box(self, i=None):
        """Largest picture a tile can show, in screen px."""
        if i is not None and i < len(self.tiles):
            return self.tiles[i]["tw"] * self.s, self.tiles[i]["th"] * self.s
        h = self.cfg["thumb_height"]
        return round(h * 1.9) * self.s, h * self.s

    def set_tiles(self, wins, sel, area=None):
        """area = (x, y, w, h) in screen px: Snap Assist, the panel fills that free area and the
        tiles are centred in it; None = Alt+Tab, a panel just big enough, centred on the work area (screen_rect)."""
        s = self.s
        self.wins, self.sel = wins, sel
        gx, gy, gw, gh = area or self.screen_rect()
        pw, ph, self.thumb_h, self.tiles = layout([(w.w, w.h) for w in wins], gw // s, gh // s,
                                                   self.cfg["thumb_height"])
        if area:
            aw, ah = gw // s, gh // s
            dx, dy = max(0, (aw - pw) // 2), max(0, (ah - ph) // 2)
            for t in self.tiles:
                t["x"] += dx; t["tx"] += dx; t["y"] += dy; t["ty"] += dy
            pw, ph = aw, ah
            self.origin = (gx, gy)
        else:
            self.origin = (gx + (gw - pw * s) // 2, gy + (gh - ph * s) // 2)       # screen px
        self.size_l = (pw, ph)
        self.setGeometry(self.origin[0], self.origin[1], pw * s, ph * s)
        if self.hover >= len(wins):
            self.hover, self.hover_close = -1, False
        alive = {w.xid for w in wins}
        for xid in [k for k in self._images if k not in alive]:
            del self._images[xid]
        self.update()

    def select(self, sel):
        if sel != self.sel:
            old, self.sel = self.sel, sel
            self.redraw_tile(old)
            self.redraw_tile(sel)

    def redraw_tile(self, i):
        if 0 <= i < len(self.tiles):
            t, s = self.tiles[i], self.s
            self.update(QRect(t["x"] * s, t["y"] * s, t["w"] * s, t["h"] * s))

    def close_rect(self, t):
        """Close button box of a tile, logical px."""
        return t["x"] + t["w"] - CLOSE - FRAME, t["y"] + FRAME, CLOSE, CLOSE

    # ---- drawing
    def paintEvent(self, ev):
        p = QPainter(self)
        self.paint(p, ev.rect())
        p.end()
        if self.on_first_paint:
            cb, self.on_first_paint = self.on_first_paint, None
            cb()

    def _image(self, xid):
        got = self.thumbs.cache.get(xid)
        if got is None:
            return None
        data, w, h, stride = got
        have = self._images.get(xid)
        if have is None or have[0] is not data:
            have = self._images[xid] = (data, QImage(data, w, h, stride, QImage.Format.Format_RGB32))
        return have[1]

    def paint(self, p, clip=None):
        s = self.s
        pw, ph = self.size_l[0] * s, self.size_l[1] * s
        p.fillRect(0, 0, pw, ph, BG)
        p.setPen(Qt.PenStyle.NoPen)
        b = operator.index(s)                      # 1 logical px in whole screen px (Scale at 150 %)
        for edge in (QRect(0, 0, pw, b), QRect(0, ph - b, pw, b), QRect(0, 0, b, ph), QRect(pw - b, 0, b, ph)):
            p.fillRect(edge, BORDER)
        p.setFont(self.font_)
        for i, (win, t) in enumerate(zip(self.wins, self.tiles)):
            x, y, w, h = t["x"] * s, t["y"] * s, t["w"] * s, t["h"] * s
            if clip is not None and not clip.intersects(QRect(x, y, w, h)):
                continue
            paint_tile(p, s, self.metrics, self.icons, win, t, self._image(win.xid), DARK,
                       selected=i == self.sel, hovered=i == self.hover,
                       hover_close=i == self.hover and self.hover_close, close_rect=self.close_rect(t))

    def render_png(self, path):
        """The panel as a PNG file in screen px (tests look at it; the screen is not read)."""
        img = QImage(self.size_l[0] * self.s, self.size_l[1] * self.s, QImage.Format.Format_RGB32)
        p = QPainter(img)
        self.paint(p)
        p.end()
        img.save(path, "PNG")

    # ---- mouse
    def _hit(self, pos):
        px, py = pos.x() / self.s, pos.y() / self.s
        for i, t in enumerate(self.tiles):
            if t["x"] <= px < t["x"] + t["w"] and t["y"] <= py < t["y"] + t["h"]:
                cx, cy, cw, ch = self.close_rect(t)
                return i, (cx <= px < cx + cw and cy <= py < cy + ch)
        return -1, False

    def _set_hover(self, i, on_close):
        if (i, on_close) != (self.hover, self.hover_close):
            old = self.hover
            self.hover, self.hover_close = i, on_close
            self.redraw_tile(old)
            self.redraw_tile(i)

    def pointer_moved(self):
        """The tiles moved under a resting pointer (a window was closed): pick the hover again."""
        if self.isVisible():
            from PyQt6.QtGui import QCursor
            pos = self.mapFromGlobal(QCursor.pos())
            self._set_hover(*(self._hit(pos) if self.rect().contains(pos) else (-1, False)))

    def mouseMoveEvent(self, ev):
        self._set_hover(*self._hit(ev.position().toPoint()))

    def enterEvent(self, ev):
        self._set_hover(*self._hit(ev.position().toPoint()))

    def leaveEvent(self, _ev):
        self._set_hover(-1, False)

    def mousePressEvent(self, ev):
        self._pressed = (ev.button(),) + self._hit(ev.position().toPoint())

    def mouseReleaseEvent(self, ev):
        i, on_close = self._hit(ev.position().toPoint())
        pressed, self._pressed = self._pressed, None
        if i < 0 and pressed and pressed[1] < 0 and self.on_empty:
            self.on_empty()
            return
        if i < 0 or pressed != (ev.button(), i, on_close):
            return
        if ev.button() == Qt.MouseButton.MiddleButton or (ev.button() == Qt.MouseButton.LeftButton and on_close):
            self.on_close(i)
        elif ev.button() == Qt.MouseButton.LeftButton:
            self.on_activate(i)


__all__ = ["Panel", "Icons", "layout", "paint_tile", "DARK", "QPoint"]
