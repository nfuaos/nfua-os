"""Task View (Win+Tab) with virtual desktops, in the original's style, hosted by the Alt+Tab daemon.

Opens over the work area of the screen (the taskbar stays visible, as in the original):
  * top strip: "+ New desktop" and, with two or more desktops, one tile per desktop (its name,
    a small picture of that desktop: wallpaper + its windows where they are); hovering a tile
    shows that desktop's windows in the grid, a click switches to it, x closes it (its windows
    go to the neighbour), a click on the name renames it;
  * grid: the windows of the current desktop (Alt+Tab's tiles: icon + title, live picture,
    close on hover), scaled to fit; click / Enter switches, drag onto a desktop tile or "+"
    moves the window there, right-click = Snap left / right, Move to, Show on all desktops,
    Close.
Keys (the keyboard is grabbed while it shows, as for Ctrl+Alt+Tab): arrows, Tab (strip <-> grid),
Enter / Space, Delete, F2 (rename the selected desktop), Menu / Shift+F10, Esc or Win+Tab again,
Win+Ctrl+D / Left / Right / F4.

Pictures: the same capture as Alt+Tab (thumbs.py): windows of the current desktop are
redirected while Task View shows and released when it closes; windows on other desktops are not
mapped, so they show their last picture (or the app icon). Nothing runs while it is closed.

Look: follows the "shell" key of the shell's theme (nfua_common.theme), as the original's
Task View does since 1903; read on every open and followed live while open. Alt+Tab stays dark.
"""
import json
import operator
import os
import time

from PyQt6.QtCore import QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QImageReader, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu, QWidget

import bar as barmod
import desktops as desktopsmod
import panel as panelmod
from panel import CLOSE, FRAME, PAD, TITLE_H, layout, paint_tile

ALL = desktopsmod.ALL
SIDE = 24                # left / right margin of the strip
TOP = 16                 # strip top / bottom padding
NEW_H = 40               # "+ New desktop" button
DESK_H = 100             # desktop picture height (shrinks when many desktops)
DESK_GAP = 24
NAME_GAP = 4
TV_THUMB = 360           # window picture height in the grid (shrinks to fit)
DRAG_START = 8           # logical px of mouse travel before a press becomes a drag

LOOKS = {
    "dark": {"bg": "#1b1b1b", "strip": "#262626", "hover": "#3d3d3d", "current": "#333333", "empty": "#2b2b2b",
             "text": "#ffffff", "dim": "#a6a6a6", "frame": "#ffffff", "border": "#4c4e51", "accent": "#0078d7",
             "close_idle": "#4d4d4d", "close_hot": "#e81123", "close_x": "#ffffff", "edit_bg": "#191919"},
    "light": {"bg": "#e3e3e3", "strip": "#ececec", "hover": "#cdcdcd", "current": "#d6d6d6", "empty": "#d9d9d9",
              "text": "#000000", "dim": "#575757", "frame": "#000000", "border": "#adadad", "accent": "#0078d7",
              "close_idle": "#bdbdbd", "close_hot": "#e81123", "close_x": "#000000", "edit_bg": "#ffffff"},
}


def colours(mode):
    return {k: QColor(v) for k, v in LOOKS["light" if mode == "light" else "dark"].items()}


def wallpaper_setting():
    """(image path or "", colour) of the shell's desktop: ~/.config/nfua/desktop/config.json, or
    while the desktop app has not moved its settings yet its folder of the old name."""
    from nfua_common import apps, paths
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    for d in [paths.config_dir("desktop")] + [os.path.join(base, o) for o in apps.names("nfua-desktop")[1:]]:
        try:
            with open(os.path.join(d, "config.json"), encoding="utf-8") as f:
                wp = json.load(f).get("wallpaper") or {}
            return str(wp.get("image") or ""), str(wp.get("color") or "#000000")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError):
            break
    return "", "#000000"


class Edit(QLineEdit):
    """In-place rename of a desktop: Enter keeps, Esc drops."""

    def __init__(self, parent, done):
        super().__init__(parent)
        self.done = done

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.done(None)
        elif ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.done(self.text())
        else:
            super().keyPressEvent(ev)


class View(QWidget):
    """The overlay: draws the model of TaskView and turns the mouse into its actions."""

    def __init__(self, tv):
        super().__init__(None, Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.tv = tv
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setWindowTitle("nfua-taskview")
        self.on_first_paint = None
        self.hover = None              # ("win", i, on_close) | ("desk", d, part) | ("new",)
        self.press = None              # (button, pos, hit)
        self.drag = None               # {"i", "x", "y", "target"}
        self.winId()

    # ---- drawing
    def paintEvent(self, ev):
        p = QPainter(self)
        self.paint(p, ev.rect())
        p.end()
        if self.on_first_paint:
            cb, self.on_first_paint = self.on_first_paint, None
            cb()

    def render_png(self, path):
        img = QImage(self.width(), self.height(), QImage.Format.Format_RGB32)
        p = QPainter(img)
        self.paint(p)
        p.end()
        img.save(path, "PNG")

    def paint(self, p, clip=None):
        tv, s, c = self.tv, self.tv.s, self.tv.col
        p.fillRect(0, 0, self.width(), self.height(), c["bg"])
        p.fillRect(0, 0, self.width(), tv.strip_h * s, c["strip"])
        p.setFont(tv.font)
        # "+ New desktop"
        nx, ny, nw, nh = (v * s for v in tv.new_box)
        hot = self.hover == ("new",) or (self.drag and self.drag.get("target") == ("new",))
        if hot:
            p.fillRect(nx, ny, nw, nh, c["hover"])
        if tv.focus == "strip" and tv.dsel == -1:
            self._frame(p, (nx, ny, nw, nh), c["frame"])
        if self.drag and self.drag.get("target") == ("new",):
            self._frame(p, (nx, ny, nw, nh), c["accent"])
        p.setPen(QPen(c["text"], 2 * s))
        cx, cy, arm = nx + (12 + 8) * s, ny + nh // 2, 7 * s
        p.drawLine(cx - arm, cy, cx + arm, cy)
        p.drawLine(cx, cy - arm, cx, cy + arm)
        p.setPen(c["text"])
        p.drawText(QRect(nx + 40 * s, ny, nw - 48 * s, nh),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "New desktop")
        # desktop tiles
        for d, t in enumerate(tv.desk_tiles):
            self._paint_desk(p, d, t)
        # window grid
        for i, (win, t) in enumerate(zip(tv.grid, tv.tiles)):
            box = QRect(t["x"] * s, t["y"] * s, t["w"] * s, t["h"] * s)
            if clip is not None and not clip.intersects(box):
                continue
            hov = self.hover is not None and self.hover[0] == "win" and self.hover[1] == i and not self.drag
            paint_tile(p, s, tv.metrics, tv.icons, win, t, tv.image(win.xid), c,
                       selected=tv.focus == "grid" and i == tv.sel, hovered=hov,
                       hover_close=hov and self.hover[2], close_rect=tv.close_rect(t))
        if self.drag:
            self._paint_ghost(p)

    @staticmethod
    def _frame(p, box, colour, width=None):
        x, y, w, h = box
        f = operator.index(width) if width else FRAME * 2
        for e in (QRect(x, y, w, f), QRect(x, y + h - f, w, f), QRect(x, y, f, h), QRect(x + w - f, y, f, h)):
            p.fillRect(e, colour)

    def _paint_desk(self, p, d, t):
        tv, s, c = self.tv, self.tv.s, self.tv.col
        x, y, w, h = t["x"] * s, t["y"] * s, t["w"] * s, t["h"] * s
        hov = self.hover is not None and self.hover[0] == "desk" and self.hover[1] == d
        if d == tv.cur:
            p.fillRect(x, y, w, h, c["current"])
        if hov or tv.preview == d:
            p.fillRect(x, y, w, h, c["hover"])
        # name
        nx, ny, nw, nh = (v * s for v in t["name"])
        if not (tv.edit is not None and tv.edit_desk == d):
            p.setPen(c["text"])
            p.drawText(QRect(nx, ny, nw, nh), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       tv.metrics.elidedText(tv.labels[d], Qt.TextElideMode.ElideRight, nw))
        # picture of the desktop: wallpaper (or colour) + its windows where they are, bottom first
        bx, by, bw, bh = t["tx"] * s, t["ty"] * s, t["tw"] * s, t["th"] * s
        wp = tv.wallpaper(bw, bh)
        if wp is not None:
            p.drawPixmap(bx, by, wp)
        else:
            p.fillRect(bx, by, bw, bh, tv.desk_colour)
        k = bw / max(1, tv.screen[2])
        p.setClipRect(QRect(bx, by, bw, bh))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        for win in tv.stack_of(d):
            gx, gy, gw, gh = tv.geom.get(win.xid, (0, 0, win.w, win.h))
            r = QRect(bx + round((gx - tv.screen[0]) * k), by + round((gy - tv.screen[1]) * k),
                      max(1, round(gw * k)), max(1, round(gh * k)))
            img = tv.image(win.xid)
            if img is not None:
                p.drawImage(r, img)
            else:
                p.fillRect(r, c["empty"])
                p.fillRect(QRect(r.x(), r.y(), r.width(), operator.index(s)), c["border"])
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.setClipping(False)
        self._frame(p, (bx, by, bw, bh), c["border"], s)
        if tv.focus == "strip" and tv.dsel == d:
            self._frame(p, (x, y, w, h), c["frame"])
        if self.drag and self.drag.get("target") == ("desk", d):
            self._frame(p, (x, y, w, h), c["accent"])
        if hov and len(tv.desk_tiles) > 1 and not self.drag:
            cx, cy, cw, ch = (v * s for v in tv.desk_close_rect(t))
            p.fillRect(cx, cy, cw, ch, c["close_hot"] if self.hover[2] == "close" else c["close_idle"])
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(c["close_x"], operator.index(s)))
            m = (cw - 10 * s) // 2
            p.drawLine(cx + m, cy + m, cx + cw - m, cy + ch - m)
            p.drawLine(cx + cw - m, cy + m, cx + m, cy + ch - m)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _paint_ghost(self, p):
        """The dragged window's picture, half size, under the pointer."""
        tv, s = self.tv, self.tv.s
        i = self.drag["i"]
        if not 0 <= i < len(tv.tiles):
            return
        t = tv.tiles[i]
        h = min(t["th"], DESK_H) * s                   # about a desktop tile's picture, not more
        w = max(1, round(t["tw"] * h / max(1, t["th"] * s)))
        r = QRect(self.drag["x"] - w // 2, self.drag["y"] - h // 2, w, h)
        img = tv.image(tv.grid[i].xid)
        if img is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(r, img)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        else:
            p.fillRect(r, tv.col["empty"])
        self._frame(p, (r.x(), r.y(), r.width(), r.height()), tv.col["accent"], s)

    # ---- mouse
    def hit(self, px, py):
        """What is under a point (screen px of this widget)."""
        tv, s = self.tv, self.tv.s
        lx, ly = px / s, py / s

        def inside(box):
            x, y, w, h = box
            return x <= lx < x + w and y <= ly < y + h
        if inside(tv.new_box):
            return ("new",)
        for d, t in enumerate(tv.desk_tiles):
            if inside((t["x"], t["y"], t["w"], t["h"])):
                if len(tv.desk_tiles) > 1 and inside(tv.desk_close_rect(t)):
                    return ("desk", d, "close")
                if inside(t["name"]):
                    return ("desk", d, "name")
                return ("desk", d, "thumb")
        if ly < tv.strip_h:
            return ("strip",)
        for i, t in enumerate(tv.tiles):
            if inside((t["x"], t["y"], t["w"], t["h"])):
                return ("win", i, inside(tv.close_rect(t)))
        return ("empty",)

    def _set_hover(self, h):
        if h in (("strip",), ("empty",)):
            h = None
        if h != self.hover:
            old, self.hover = self.hover, h
            for v in (old, h):
                if v is not None and v[0] == "win":
                    self.tv.redraw_tile(v[1])
                elif v is not None:
                    self.tv.redraw_strip()

    def mouseMoveEvent(self, ev):
        pos = ev.position().toPoint()
        h = self.hit(pos.x(), pos.y())
        if self.press and not self.drag and self.press[0] == Qt.MouseButton.LeftButton \
                and self.press[2][0] == "win" and not self.press[2][2]:
            p0 = self.press[1]
            if abs(pos.x() - p0.x()) + abs(pos.y() - p0.y()) > DRAG_START * self.tv.s:
                self.drag = {"i": self.press[2][1], "x": pos.x(), "y": pos.y(), "target": None}
                self._set_hover(None)
        if self.drag:
            tgt = h if h[0] == "new" else ("desk", h[1]) if h[0] == "desk" else None
            self.drag.update(x=pos.x(), y=pos.y(), target=tgt)
            self.update()
            return
        self._set_hover(h)
        if h[0] == "desk":
            self.tv.set_preview(h[1])
        elif pos.y() >= self.tv.strip_h * self.tv.s:
            self.tv.set_preview(None)

    def leaveEvent(self, _ev):
        if not self.drag:
            self._set_hover(None)

    def mousePressEvent(self, ev):
        pos = ev.position().toPoint()
        self.press = (ev.button(), pos, self.hit(pos.x(), pos.y()))

    def mouseReleaseEvent(self, ev):
        pos = ev.position().toPoint()
        pressed, self.press = self.press, None
        if self.drag:
            drag, self.drag = self.drag, None
            self.update()
            self.tv.drop(drag["i"], drag["target"])
            return
        if pressed is None or pressed[0] != ev.button():
            return
        h = self.hit(pos.x(), pos.y())
        if h != pressed[2]:
            return
        b = ev.button()
        if h[0] == "win":
            if b == Qt.MouseButton.MiddleButton or (b == Qt.MouseButton.LeftButton and h[2]):
                self.tv.close_window(h[1])
            elif b == Qt.MouseButton.LeftButton:
                self.tv.activate(h[1])
            elif b == Qt.MouseButton.RightButton:
                self.tv.window_menu(h[1], self.mapToGlobal(pos))
        elif h[0] == "desk" and b == Qt.MouseButton.LeftButton:
            if h[2] == "close":
                self.tv.close_desktop(h[1])
            elif h[2] == "name":
                self.tv.start_rename(h[1])
            else:
                self.tv.switch(h[1])
        elif h[0] == "desk" and b == Qt.MouseButton.MiddleButton and len(self.tv.desk_tiles) > 1:
            self.tv.close_desktop(h[1])
        elif h[0] == "new" and b == Qt.MouseButton.LeftButton:
            self.tv.new_desktop()
        elif h[0] == "empty" and b == Qt.MouseButton.LeftButton:
            self.tv.close()                        # a click on nothing leaves Task View, as in the original


def state_paths():
    """'open' / 'closed' for the taskbar's Task View button (pressed while open), the same form as
    the start menu's state file: <runtime>/nfua-alttab-taskview.state only (the name before the
    rename is never written any more: audit H-29). $NFUA_ALTTAB_TASKVIEW_STATE_FILE names the one
    file instead (tests)."""
    import oldnames
    own = oldnames.getenv("TASKVIEW_STATE_FILE")
    if own:
        return [own]
    rt = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return [os.path.join(rt, "nfua-alttab-taskview.state")]


class TaskView:
    def __init__(self, sw, log, every, once):
        self.sw, self.log, self.every, self.once = sw, log, every, once
        self.x, self.windows, self.thumbs, self.icons = sw.x, sw.windows, sw.thumbs, sw.icons
        self.D = desktopsmod.Desktops(sw.x, log)
        self.view = None
        self.is_open = False
        self.timers = []
        self.grabbed = False
        self.mode = "dark"
        self.col = colours("dark")
        self._theme_stop = None
        self.menu = None
        self.edit = None
        self.edit_desk = -1
        self.edit_count = 0
        self.quiet_until = 0.0         # our own action changes the active window: do not close for it
        self.known = set()             # windows that existed when it opened
        self.last = {}
        self.stats = {"opens": 0, "switched": 0, "moved": 0, "desktops_added": 0, "desktops_closed": 0,
                      "renamed": 0, "closed_windows": 0}
        self._wp = (None, None)        # (key, QPixmap)
        self._wp_tried = False
        self._images = {}
        self._refresh_timer = None
        self._state_word = None
        self.note_state("closed")      # a file left by a crash must not show the button pressed
        self.reset_model()

    def reset_model(self):
        self.count, self.cur, self.labels = 1, 0, ["Desktop 1"]
        self.all, self.grid, self.tiles, self.desk_tiles = [], [], [], []
        self.geom, self.stack = {}, []
        self.preview = None
        self.focus, self.sel, self.dsel = "grid", 0, 0
        self.strip_h, self.new_box = 0, (0, 0, 0, 0)
        self.screen = (0, 0, 1, 1)
        self.area = (0, 0, 1, 1)
        self.queue = []
        self.boxes = {}

    # ---- set-up of an open
    @property
    def s(self):
        return self.sw.scale

    def set_look(self):
        from nfua_common import theme
        self.mode = theme.mode("shell")
        self.col = colours(self.mode)
        self.desk_colour = QColor(wallpaper_setting()[1])
        if self.view is not None:
            self.view.update()
        if self.edit is not None:
            self.style_edit()

    def _font(self):
        f = QFont(panelmod.title_family(self.sw.cfg))
        f.setPixelSize(self.sw.cfg["font_px"] * self.s)
        self.font, self.metrics = f, QFontMetrics(f)

    def toggle(self, when=0, why="key"):
        if self.is_open:
            self.close()
            return {"open": False}
        return self.open(when, why)

    def open(self, when=0, why="key", t_press=None):
        t0 = t_press or time.perf_counter()
        if self.is_open:
            return {"open": True}
        if hasattr(self.sw, "is_locked"):
            if self.sw.is_locked():
                if getattr(self.sw, "session", None) is None:
                    self.x.ungrab_keyboard()
                return {"open": False, "why": "locked"}
        else:
            from nfua_common import lockwatch
            if lockwatch.is_session_locked():
                if getattr(self.sw, "session", None) is None:
                    self.x.ungrab_keyboard()
                return {"open": False, "why": "locked"}
        if self.sw.session is not None:
            return {"open": False, "why": "busy"}
        if self.view is None:
            self.view = View(self)
        self._font()
        self.set_look()
        self.is_open = True
        try:
            self.preview, self.focus, self.sel = None, "grid", 0
            self.thumbs.spent, self.thumbs.captures = 0.0, 0
            self.refresh()
            self.known = {w.xid for w in self.all} - {self.windows.active}
            self.dsel = self.cur
            self._t = (t0, time.perf_counter())
            self.view.on_first_paint = self._first_paint
            ax, ay, aw, ah = self.area
            self.view.setGeometry(ax, ay, aw, ah)
            self.view.hover, self.view.press, self.view.drag = None, None, None
            self.view.show()
            self.view.raise_()
            QApplication.sync()
            if not self.is_open:
                self.close()
                return {"open": False, "why": "cancelled"}
            self.grabbed = self.x.grab_keyboard(when, int(self.view.winId()))
            self.stats["opens"] += 1
            self.note_state("open")
            from nfua_common import theme
            self._theme_stop = theme.on_change(self.set_look)
            if self.sw.cfg["live"] and self.thumbs.live:
                self.timers.append(self.every(16, self._live))
            self.log("task view: open (%s), %d windows, %d desktops" % (why, len(self.all), self.count))
            return {"open": True}
        except Exception:                          # noqa: BLE001
            import traceback
            self.log("task view: open error:", traceback.format_exc())
            self.close()
            return {"open": False, "why": "error"}

    def _first_paint(self):
        QTimer.singleShot(0, self._on_screen)

    def _on_screen(self):
        if not self.is_open:
            return
        t0, t1 = self._t
        now = time.perf_counter()
        self.last = {"windows": len(self.grid), "desktops": self.count,
                     "prepare_ms": round((t1 - t0) * 1000, 2), "press_to_view_ms": round((now - t0) * 1000, 2)}
        if not self._wp_tried:                     # the wallpaper is read once, after the first picture
            self._wp_tried = True
            QTimer.singleShot(0, self.redraw_strip)

    def close(self):
        was_open = self.is_open
        self.is_open = False
        ungrabbed = False
        try:
            if self.menu is not None:
                m, self.menu = self.menu, None
                try:
                    m.hide()
                    m.deleteLater()
                except RuntimeError:
                    pass
            try:
                self.end_rename(None)
            except Exception:                      # noqa: BLE001
                pass
            if not was_open:
                return
            for t in list(self.timers):
                try:
                    t.stop()
                    t.deleteLater()
                except RuntimeError:
                    pass
            self.timers = []
            if self._refresh_timer is not None:
                try:
                    self._refresh_timer.stop()
                except RuntimeError:
                    pass
                self._refresh_timer = None
            if self._theme_stop is not None:
                stop, self._theme_stop = self._theme_stop, None
                try:
                    stop()
                except Exception:                  # noqa: BLE001
                    pass
            self.x.ungrab_keyboard()
            ungrabbed = True
            self.grabbed = False
            ax, ay, aw, ah = self.area
            try:
                if self.view is not None:
                    self.view.hide()
                    QApplication.sync()
            finally:
                self.note_state("closed")
                if self.view is not None:
                    self.view.drag = self.view.press = self.view.hover = None
                self.last["captures"] = self.thumbs.captures
                self.last["capture_ms_total"] = round(self.thumbs.spent * 1000, 2)
                self.thumbs.release()
                self.queue = []
                self._images.clear()
            if aw > 0 and ah > 0:
                self.x.clear_root_area(ax, ay, aw, ah)
                self.x.sync()
            self.x.flush()
            self.sw.drain_soon()
        finally:
            sw_open = getattr(self.sw, "session", None) is not None
            if not ungrabbed and not sw_open and (was_open or self.grabbed
                                                  or getattr(self.x, "keyboard_grabbed", False)):
                try:
                    self.x.ungrab_keyboard()
                except Exception:                  # noqa: BLE001
                    pass
            self.grabbed = False
            if was_open and hasattr(self.sw, "_schedule_grab_watchdog"):
                self.sw._schedule_grab_watchdog()

    # ---- open / closed for the taskbar's button (written only on a change, never polled)
    def note_state(self, word):
        if word == self._state_word:
            return
        self._state_word = word
        for path in state_paths():
            try:
                with open(path + ".tmp", "w") as f:
                    f.write(word + "\n")
                os.replace(path + ".tmp", path)
            except OSError as e:
                self.log("task view: state file not written:", e)

    def forget_state(self):
        """Quit: no file = closed."""
        self._state_word = None
        for path in state_paths():
            try:
                os.unlink(path)
            except OSError:
                pass

    # ---- the model
    def refresh(self):
        """Read desktops and windows again and lay everything out."""
        D, x = self.D, self.x
        self.count, self.cur = D.count(), D.current()
        names = D.names()
        self.labels = [D.label(i, names) for i in range(self.count)]
        if self.edit is not None and self.count < self.edit_count:
            self.end_rename(None)                      # a desktop went away (from outside) while renaming
        self.all = self.windows.list(False)
        self.geom = {}
        for w in self.all:
            a = x.attributes(w.frame)
            if a is not None:
                self.geom[w.xid] = (a.x, a.y, a.width + 2 * a.border_width, a.height + 2 * a.border_width)
        have = {w.xid: w for w in self.all}
        self.stack = [have[xid] for xid in x.longs(x.root, "_NET_CLIENT_LIST_STACKING", 8192) if xid in have]
        if self.preview is not None and self.preview >= self.count:
            self.preview = None
        self.dsel = min(self.dsel, self.count - 1)
        scr = QApplication.primaryScreen().geometry()
        self.screen = (scr.x(), scr.y(), scr.width(), scr.height())
        wa = barmod.workarea(screen=self.screen) or D.workarea() or self.screen   # the bar on any edge
        ax, ay = max(wa[0], self.screen[0]), max(wa[1], self.screen[1])
        aw = min(wa[0] + wa[2], self.screen[0] + self.screen[2]) - ax
        ah = min(wa[1] + wa[3], self.screen[1] + self.screen[3]) - ay
        self.area = (ax, ay, max(1, aw), max(1, ah))
        alive = {w.xid for w in self.all}
        self.thumbs.prune(alive)
        self.icons.prune(alive)
        for xid in [k for k in self._images if k not in alive]:
            del self._images[xid]
        for xid in [k for k in self.thumbs.watched if k not in alive]:
            self.thumbs.forget(xid)
        self.layout()
        if self.is_open and self.sw.cfg["live"] and self.thumbs.live:
            shown = [w for w, _t in zip(self.grid, self.tiles)]
            composited = bool(getattr(self.x, "compositor_running", lambda: False)())
            active_win = next((w for w in self.all if w.xid == self.windows.active), None)
            reuse_cached = (not composited) and bool(active_win and (active_win.fullscreen or active_win.bypass))
            self.queue = [
                w for w in shown
                if w.mapped and not w.minimized and not w.fullscreen and not w.bypass
                and w.xid not in self.thumbs.watched
                and not (reuse_cached and w.xid in self.thumbs.cache)
            ]
        if self.view is not None and self.is_open:
            ax, ay, aw, ah = self.area
            if (self.view.x(), self.view.y(), self.view.width(), self.view.height()) != (ax, ay, aw, ah):
                self.view.setGeometry(ax, ay, aw, ah)
            self.view.update()

    def refresh_soon(self, ms=120):
        """After our own moves: xfwm4 applies them a moment later."""
        if self._refresh_timer is not None:
            self._refresh_timer.stop()
        self._refresh_timer = self.once(ms, self._refresh_now)

    def _refresh_now(self):
        self._refresh_timer = None
        if self.is_open:
            self.refresh()

    def wins_of(self, d):
        return [w for w in self.all if w.desktop == d or w.desktop == ALL]

    def stack_of(self, d):
        return [w for w in self.stack if (w.desktop == d or w.desktop == ALL) and not w.minimized]

    def shown_desktop(self):
        return self.cur if self.preview is None else self.preview

    def layout(self):
        s = self.s
        W, H = self.area[2] // s, self.area[3] // s
        nw = 16 + 24 + self.metrics.horizontalAdvance("New desktop") // s + 16
        self.new_box = (SIDE, TOP, nw, NEW_H)
        self.desk_tiles = []
        if self.count >= 2:
            sw_, sh_ = self.screen[2], self.screen[3]
            avail = W - 2 * (SIDE + nw + DESK_GAP)
            dh = DESK_H
            while True:
                dw = round(dh * sw_ / sh_)
                tw = dw + 2 * PAD
                total = self.count * tw + (self.count - 1) * DESK_GAP
                if total <= avail or dh <= 36:
                    break
                dh -= 4
            th = PAD + TITLE_H + NAME_GAP + dh + PAD
            x0 = max(SIDE + nw + DESK_GAP, (W - total) // 2)
            for d in range(self.count):
                x = x0 + d * (tw + DESK_GAP)
                self.desk_tiles.append({"x": x, "y": TOP, "w": tw, "h": th, "tx": x + PAD,
                                        "ty": TOP + PAD + TITLE_H + NAME_GAP, "tw": dw, "th": dh,
                                        "name": (x + PAD, TOP + PAD, dw, TITLE_H)})
            self.strip_h = TOP + th + TOP
        else:
            self.strip_h = TOP + NEW_H + TOP
        self.grid = self.wins_of(self.shown_desktop())
        gh = H - self.strip_h
        pw, ph, _th, tiles = layout([(w.w, w.h) for w in self.grid], W, max(60, gh), TV_THUMB)
        dx, dy = (W - pw) // 2, self.strip_h + max(0, (gh - ph) // 2)
        for t in tiles:
            t["x"] += dx; t["tx"] += dx; t["y"] += dy; t["ty"] += dy
        self.tiles = tiles
        self.boxes.update({w.xid: (t["tw"] * s, t["th"] * s) for w, t in zip(self.grid, tiles)})
        if self.grid:
            self.sel = min(self.sel, len(self.grid) - 1)
        else:
            self.sel = 0

    @staticmethod
    def close_rect(t):
        return t["x"] + t["w"] - CLOSE - FRAME, t["y"] + FRAME, CLOSE, CLOSE

    @staticmethod
    def desk_close_rect(t):
        return t["x"] + t["w"] - CLOSE, t["y"], CLOSE, CLOSE

    def image(self, xid):
        got = self.thumbs.cache.get(xid)
        if got is None:
            return None
        data, w, h, stride = got
        have = self._images.get(xid)
        if have is None or have[0] is not data:
            have = self._images[xid] = (data, QImage(data, w, h, stride, QImage.Format.Format_RGB32))
        return have[1]

    def wallpaper(self, w, h):
        """The desktop picture scaled to cover w x h (screen px), cached; None = plain colour.
        Not read before the first picture of Task View is on the screen."""
        if not self._wp_tried:
            return None
        path, _colour = wallpaper_setting()
        if not path:
            return None
        try:
            key = (path, os.stat(path).st_mtime, w, h)
        except OSError:
            return None
        if self._wp[0] == key:
            return self._wp[1]
        r = QImageReader(path)
        size = r.size()
        pm = None
        if size.isValid() and size.width() > 0 and size.height() > 0:
            k = max(w / size.width(), h / size.height())
            sw_, sh_ = max(w, round(size.width() * k)), max(h, round(size.height() * k))
            r.setScaledSize(QSize(sw_, sh_))
            img = r.read()
            if not img.isNull():
                pm = QPixmap.fromImage(img.copy((img.width() - w) // 2, (img.height() - h) // 2, w, h))
        self._wp = (key, pm)
        return pm

    # ---- drawing requests
    def redraw_tile(self, i):
        if self.view is not None and 0 <= i < len(self.tiles):
            t, s = self.tiles[i], self.s
            self.view.update(QRect(t["x"] * s, t["y"] * s, t["w"] * s, t["h"] * s))

    def redraw_strip(self):
        if self.view is not None:
            self.view.update(QRect(0, 0, self.view.width(), self.strip_h * self.s))

    def set_preview(self, d):
        if d == self.cur:
            d = None
        if d != self.preview and self.is_open:
            self.preview = d
            self.sel = 0
            self.layout()
            self.view.update()

    # ---- live pictures (only while open)
    def _live(self):
        if not self.is_open:
            return False
        t0 = time.perf_counter()
        while self.queue and time.perf_counter() - t0 < 0.004:
            self.thumbs.watch(self.queue.pop(0))
        self.sw.pump()
        if not self.is_open:
            return False
        due = set(self.thumbs.due(time.monotonic()))
        if due:
            interval = 1.0 / self.sw.cfg["live_fps"]
            index = {w.xid: i for i, w in enumerate(self.grid)}
            strip = False
            for w in self.all:
                if w.xid not in due:
                    continue
                box = self.boxes.get(w.xid) or self.sw.panel.thumb_box()
                if self.thumbs.capture(w, box[0], box[1], interval):
                    if w.xid in index:
                        self.redraw_tile(index[w.xid])
                    strip = True
                if time.perf_counter() - t0 > 0.006:
                    break
            if strip and self.desk_tiles:
                self.redraw_strip()
        return True

    # ---- events from the daemon
    def windows_changed(self):
        if self.is_open:
            self.refresh()

    def desktops_changed(self):
        if self.is_open:
            self.refresh()

    def active_changed(self):
        """The user went to a window by another way (a taskbar button): Task View closes. A window
        that opened after Task View did (it takes the focus by itself) or one of our own actions
        does not count."""
        a = self.windows.active
        if self.is_open and time.monotonic() > self.quiet_until and a and a in self.known:
            self.log("task view: another window became active: closing")
            self.close()

    def _quiet(self):
        self.quiet_until = time.monotonic() + 1.5

    # ---- actions (the user's)
    def activate(self, i):
        if 0 <= i < len(self.grid):
            win = self.grid[i]
            self.close()
            self.windows.activate(win, 0)
            self.stats["switched"] += 1

    def close_window(self, i):
        if 0 <= i < len(self.grid):
            self._quiet()
            self.windows.close(self.grid[i], 0)
            self.stats["closed_windows"] += 1

    def switch(self, d):
        self.close()
        self.D.switch(d)
        self.x.flush()

    def new_desktop(self, switch=False):
        self._quiet()
        n = self.D.add()
        self.stats["desktops_added"] += 1
        if switch:
            self.close()
            self.x.root_message("_NET_CURRENT_DESKTOP", self.x.root, [n, 0])
        self.x.flush()
        return n

    def close_desktop(self, d):
        if self.count < 2 and self.D.count() < 2:
            return False
        # a rename in progress names a desktop by its position: closing any desktop moves the later
        # ones down, so Enter would rename the wrong one (or one that is gone): drop the rename
        self.end_rename(None)
        self._quiet()
        ok = self.D.remove(d)
        if ok:
            self.stats["desktops_closed"] += 1
            if self.preview is not None:
                self.preview = None
            self.refresh_soon()
        return ok

    def move_window(self, win, d):
        """Move a window to desktop d (ALL = on all desktops; "new" = a new desktop)."""
        self._quiet()
        if d == "new":
            d = self.new_desktop()
        self.D.move(win.xid, d)
        self.x.flush()
        win.desktop = d                                 # shown at once; read back a moment later
        self.stats["moved"] += 1
        self.layout()
        self.view.update()
        self.refresh_soon(200)

    def drop(self, i, target):
        if not (0 <= i < len(self.grid)) or target is None:
            return
        win = self.grid[i]
        if target[0] == "new":
            self.move_window(win, "new")
        elif target[0] == "desk" and target[1] != win.desktop:
            self.move_window(win, target[1])

    def snap(self, win, side):
        """Snap left / right from the menu: Task View closes, the window takes that half (the
        same placement as Snap Assist), then Snap Assist offers the others for the free half."""
        self.close()
        self.sw.snap_from_taskview(win, side)

    # ---- right-click menu
    def window_menu(self, i, at=None):
        if not 0 <= i < len(self.grid):
            return
        win = self.grid[i]
        c = LOOKS[self.mode]
        m = QMenu(self.view)
        m.setStyleSheet(
            "QMenu { background: %s; color: %s; border: 1px solid %s; padding: 4px 0; }"
            "QMenu::item { padding: 6px 48px 6px 24px; } QMenu::item:selected { background: %s; }"
            "QMenu::item:disabled { color: %s; } QMenu::separator { height: 1px; background: %s; margin: 4px 0; }"
            "QMenu::indicator { width: 16px; height: 16px; left: 4px; }"
            % (c["strip"], c["text"], c["border"], c["hover"], c["dim"], c["border"]))
        m.setFont(self.font)
        on_cur = win.desktop in (self.cur, ALL) and not win.minimized
        if on_cur:
            m.addAction("Snap left", lambda: self.snap(win, "left"))
            m.addAction("Snap right", lambda: self.snap(win, "right"))
            m.addSeparator()
        sub = m.addMenu("Move to")
        sub.setFont(self.font)
        for d in range(self.count):
            if d != win.desktop:
                # a desktop name is the user's text: "R&D" must not turn the D into a mnemonic
                sub.addAction(self.labels[d].replace("&", "&&"), lambda d=d: self.move_window(win, d))
        sub.addAction("New desktop", lambda: self.move_window(win, "new"))
        sub.setEnabled(win.desktop != ALL)
        a = m.addAction("Show this window on all desktops")
        a.setCheckable(True)
        a.setChecked(win.desktop == ALL)
        a.triggered.connect(lambda on: self.move_window(win, ALL if on else self.cur))
        m.addSeparator()
        m.addAction("Close", lambda: self.close_window(self.grid.index(win)) if win in self.grid else None)
        self.menu = m
        self.x.ungrab_keyboard()                   # the menu takes the keyboard on Qt's own connection
        self.x.flush()
        self.grabbed = False
        m.aboutToHide.connect(self._menu_gone)
        if at is None:
            t, s = self.tiles[i], self.s
            from PyQt6.QtCore import QPoint
            at = self.view.mapToGlobal(QPoint((t["x"] + t["w"] // 2) * s, (t["y"] + t["h"] // 2) * s))
        m.popup(at)

    def _menu_gone(self):
        m, self.menu = self.menu, None
        if m is not None:
            m.deleteLater()
        QTimer.singleShot(0, self._regrab)

    def _regrab(self, tries=10):
        """Take the keyboard back after the menu / rename. Qt's own grab is released on its own
        connection, which may reach the X server after this one asks: try a few times."""
        if not self.is_open or self.edit is not None or self.menu is not None:
            if not self.is_open and getattr(self.sw, "session", None) is None \
                    and (self.grabbed or getattr(self.x, "keyboard_grabbed", False)):
                self.x.ungrab_keyboard()
                self.grabbed = False
            return
        if not self.grabbed:
            self.view.show()
            self.view.raise_()
            QApplication.sync()
            if not self.is_open or self.edit is not None or self.menu is not None:
                return
            self.grabbed = self.x.grab_keyboard(0, int(self.view.winId()))
            if not self.grabbed and tries > 1:
                QTimer.singleShot(20, lambda: self._regrab(tries - 1))

    # ---- rename
    def start_rename(self, d):
        if not 0 <= d < len(self.desk_tiles):
            return
        self.end_rename(None)
        s = self.s
        nx, ny, nw, nh = self.desk_tiles[d]["name"]
        e = Edit(self.view, self.end_rename)
        e.setFont(self.font)
        e.setText(self.labels[d])
        e.selectAll()
        e.setGeometry(nx * s, ny * s, nw * s, nh * s)
        self.edit, self.edit_desk, self.edit_count = e, d, self.count
        self.style_edit()
        self.x.ungrab_keyboard()
        self.x.flush()
        self.grabbed = False
        try:
            e.show()
            e.setFocus()
            e.grabKeyboard()                       # Qt's own keyboard grab: the typed text goes here
            self.redraw_strip()
        except Exception:                          # noqa: BLE001
            self.end_rename(None)
            raise

    def style_edit(self):
        c = LOOKS[self.mode]
        self.edit.setStyleSheet("QLineEdit { background: %s; color: %s; border: 1px solid %s; padding: 0 2px; "
                                "selection-background-color: %s; selection-color: #ffffff; }"
                                % (c["edit_bg"], c["text"], c["accent"], c["accent"]))

    def end_rename(self, text):
        e, d = self.edit, self.edit_desk
        if e is None:
            return
        self.edit, self.edit_desk = None, -1
        try:
            e.releaseKeyboard()
        finally:
            try:
                e.hide()
                e.deleteLater()
            except RuntimeError:
                pass
        if text is not None and self.is_open and 0 <= d < len(self.labels) and text.strip() != self.labels[d]:
            if self.D.rename(d, text):
                self.stats["renamed"] += 1
                self.labels[d] = self.D.label(d, [""] * d + [" ".join(text.split())])
                self.refresh_soon(150)
        if self.is_open:
            self.redraw_strip()
            QTimer.singleShot(0, self._regrab)

    # ---- keys (from the daemon's grab)
    def key(self, sym, state, xk, super_mask):
        """A key press while Task View shows. sym = keysym; xk = the daemon's keysym table."""
        ctrl = state & 4
        sup = state & super_mask if super_mask else 0
        shift = state & 1
        if sym in (xk["Tab"], xk["ISO_Left_Tab"]) and sup:
            return self.close()
        if sym == xk["Escape"]:
            return self.close()
        if ctrl and sup:
            if sym in (xk["d"], xk["D"]):
                self.new_desktop(switch=True)
            elif sym == xk["Left"] and self.cur > 0:
                self.switch(self.cur - 1)
            elif sym == xk["Right"] and self.cur < self.count - 1:
                self.switch(self.cur + 1)
            elif sym == xk["F4"] and self.count > 1:
                cur = self.cur
                self.close()
                self.D.remove(cur)
            return
        if sym in (xk["Tab"], xk["ISO_Left_Tab"]):
            self.focus = "strip" if self.focus == "grid" else "grid"
            if self.focus == "strip":
                self.dsel = self.cur if self.desk_tiles else -1
                self.set_preview(self.dsel if self.dsel >= 0 else None)
            else:
                self.set_preview(None)
            return self.view.update()
        if self.focus == "strip":
            return self._strip_key(sym, xk, shift)
        n = len(self.grid)
        if sym in (xk["Right"], xk["Left"]) and n:
            self.sel = (self.sel + (1 if sym == xk["Right"] else -1)) % n
        elif sym in (xk["Up"], xk["Down"]) and n:
            if not self._row_step(-1 if sym == xk["Up"] else 1) and sym == xk["Up"]:
                self.focus, self.dsel = "strip", (self.cur if self.desk_tiles else -1)
        elif sym == xk["Home"] and n:
            self.sel = 0
        elif sym == xk["End"] and n:
            self.sel = n - 1
        elif sym in (xk["Return"], xk["KP_Enter"], xk["space"]) and n:
            return self.activate(self.sel)
        elif sym in (xk["Delete"], xk["KP_Delete"]) and n:
            return self.close_window(self.sel)
        elif (sym == xk["Menu"] or (sym == xk["F10"] and shift)) and n:
            return self.window_menu(self.sel)
        self.view.update()

    def _row_step(self, d):
        """Up / Down in the grid. False = no row in that direction."""
        t = self.tiles
        if not t:
            return False
        cur = t[self.sel]
        row = cur["row"] + d
        cands = [i for i, v in enumerate(t) if v["row"] == row]
        if not cands:
            return False
        cx = cur["x"] + cur["w"] / 2
        self.sel = min(cands, key=lambda i: abs(t[i]["x"] + t[i]["w"] / 2 - cx))
        return True

    def _strip_key(self, sym, xk, shift):
        items = [-1] + list(range(len(self.desk_tiles)))
        pos = items.index(self.dsel) if self.dsel in items else 0
        if sym in (xk["Right"], xk["Left"]):
            pos = (pos + (1 if sym == xk["Right"] else -1)) % len(items)
            self.dsel = items[pos]
            self.set_preview(self.dsel if self.dsel >= 0 else None)
        elif sym == xk["Down"]:
            self.focus = "grid"
            self.set_preview(None)
        elif sym in (xk["Return"], xk["KP_Enter"], xk["space"]):
            if self.dsel == -1:
                self.new_desktop()
            else:
                return self.switch(self.dsel)
        elif sym in (xk["Delete"], xk["KP_Delete"]) and self.dsel >= 0 and len(self.desk_tiles) > 1:
            self.close_desktop(self.dsel)
        elif sym == xk["F2"] and self.dsel >= 0:
            return self.start_rename(self.dsel)
        self.view.update()

    # ---- the commands `nfua-alttab --desktop new|close|left|right` (Win+Ctrl shortcuts)
    def desktop_command(self, what):
        D = self.D
        n, cur = D.count(), D.current()
        if what == "new":
            if self.is_open:
                self.close()
            idx = D.add()
            self.x.root_message("_NET_CURRENT_DESKTOP", self.x.root, [idx, 0])
            self.stats["desktops_added"] += 1
            r = {"ok": True, "desktop": idx + 1, "count": n + 1}
        elif what == "close":
            if self.is_open:
                self.close()
            ok = D.remove(cur)
            if ok:
                self.stats["desktops_closed"] += 1
            r = {"ok": ok, "count": n - 1 if ok else n}
        elif what in ("left", "right"):
            to = cur + (1 if what == "right" else -1)
            ok = 0 <= to < n                           # the original does not wrap around
            if ok:
                if self.is_open:
                    self.close()
                D.switch(to)
            r = {"ok": ok, "desktop": (to if ok else cur) + 1}
        else:
            return {"error": "usage: desktop new|close|left|right"}
        self.x.flush()
        return r

    # ---- test hook
    def state(self):
        s = self.s
        ox, oy = self.area[0], self.area[1]

        def scr(box):
            x, y, w, h = box
            return [ox + x * s, oy + y * s, w * s, h * s]
        out = {"open": self.is_open, "count": self.count, "current": self.cur, "labels": self.labels,
               "preview": self.preview, "focus": self.focus, "sel": self.sel, "dsel": self.dsel,
               "mode": self.mode, "grabbed": self.grabbed, "menu": None, "edit": None}
        if not self.is_open:
            return out
        out.update(area=list(self.area), strip_h=self.strip_h * s, new=scr(self.new_box),
                   desks=[{"box": scr((t["x"], t["y"], t["w"], t["h"])), "name": scr(t["name"]),
                           "close": scr(self.desk_close_rect(t)), "thumb": scr((t["tx"], t["ty"], t["tw"], t["th"]))}
                          for t in self.desk_tiles],
                   tiles=[{"xid": w.xid, "title": w.title, "desktop": w.desktop, "box": scr((t["x"], t["y"], t["w"], t["h"])),
                           "close": scr(self.close_rect(t)), "pic": scr((t["tx"], t["ty"], t["tw"], t["th"]))}
                          for w, t in zip(self.grid, self.tiles)],
                   hover=list(self.view.hover) if self.view.hover else None,
                   drag=bool(self.view.drag), watched=sorted(self.thumbs.watched),
                   visible=self.view.isVisible())
        if self.menu is not None:
            out["menu"] = [a.text() for a in self.menu.actions() if a.text()]
            out["move_to"] = [b.text() for a in self.menu.actions() if a.menu() is not None
                              for b in a.menu().actions() if b.text()]
        if self.edit is not None:
            out["edit"] = {"desk": self.edit_desk, "text": self.edit.text()}
        return out


__all__ = ["TaskView", "View", "colours", "LOOKS", "panelmod"]
