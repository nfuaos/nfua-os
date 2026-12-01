"""Modern file-operation dialogs (dark/light mode).

CopyDialog      "37% complete" window: headline with folder links, pause / cancel,
                Fewer details (bar) or More details (speed graph, name, time and
                items remaining).  Reads the core.FileJob it is given 10x a second;
                the job never waits for the UI.
ReplaceDialog   "Replace or Skip Files": Replace / Skip / Keep both, plus
                "Do this for all conflicts".  Same interface as the old
                ConflictDialog (.choice, .all.isChecked()).

The graph plots speed over progress: x = how far the job is, y = speed, so a
slow patch stays visible as a dip; the line across is the current speed.

Cost per refresh is kept flat: the graph holds a fixed number of buckets however
long the job runs, labels change only when their text does, and nothing is drawn
while the window is hidden (speed is still sampled).
"""

import json
import os
import time

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath
from PyQt6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
                             QVBoxLayout, QWidget)

import core
import look
import widgets as W
from look import K

G_PAUSE, G_PLAY, G_CANCEL = 0xE769, 0xE768, 0xE711
G_CHEV_UP, G_CHEV_DOWN = 0xE70E, 0xE70D
G_CHECK, G_SKIP, G_BOTH = 0xE73E, 0xE72A, 0xE8C8

GREEN = QColor("#06b025")
YELLOW = QColor("#dab51d")       # paused
# every other colour: look.PAIRS, read from K when painting (green and yellow are the copy itself)
WIDTH = 380                      # dialog width at 100 %

def _prefs_path():
    import exwire                          # the library path lines; ~/.config/nfua/explorer/copydialog.json
    return exwire.config_file("copydialog.json")


_PREFS = _prefs_path()


def _prefs():
    try:
        with open(_PREFS) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _set_pref(key, value):
    """Only this key goes into a fresh read of the file (nfua_common.config: locked, atomic)."""
    try:
        import exwire                      # noqa: F401  (the library path lines)
        from nfua_common import config
        config.merge_write(_PREFS, {key: value}, replace_broken=True)
    except (OSError, ValueError):
        pass


def _load_more():
    return bool(_prefs().get("more_details", False))


def _save_more(v):
    _set_pref("more_details", bool(v))


def use_classic():
    """True = Explorer shows its original plain progress / conflict windows.
    Read each time a job starts, so switching needs no restart:
        python3 copydialog.py classic     |     python3 copydialog.py modern"""
    return bool(_prefs().get("classic", False))


def fmt_remaining(sec):
    """Human wording: 'About 40 seconds', 'About 3 minutes', 'About 1 hour and 5 minutes'."""
    sec = max(1, int(sec + 0.5))
    if sec < 60:
        s = max(5, (sec + 4) // 5 * 5) if sec > 10 else sec
        if s >= 60:
            return "About 1 minute"
        return f"About {s} second{'s' if s != 1 else ''}"
    m = (sec + 30) // 60
    if m < 60:
        return f"About {m} minute{'s' if m != 1 else ''}"
    h, m = divmod(m, 60)
    text = f"About {h} hour{'s' if h != 1 else ''}"
    if m:
        text += f" and {m} minute{'s' if m != 1 else ''}"
    return text


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


class GlyphButton(QWidget):
    """Flat 32x32 icon button (pause / resume / cancel) for the copy dialog."""
    clicked = pyqtSignal()

    def __init__(self, code, tip, parent=None):
        super().__init__(parent)
        self.code, self.hover, self.down = code, False, False
        self.setFixedSize(32, 32)
        self.setToolTip(tip)

    def set_glyph(self, code, tip):
        if code != self.code:
            self.code = code
            self.setToolTip(tip)
            self.update()

    def enterEvent(self, _):
        self.hover = True
        self.update()

    def leaveEvent(self, _):
        self.hover = self.down = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.down = True
            self.update()

    def mouseReleaseEvent(self, e):
        was = self.down
        self.down = False
        self.update()
        if was and self.isEnabled() and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.isEnabled():
            if self.down:
                p.fillRect(self.rect(), K.button_pressed)
            elif self.hover:
                p.fillRect(self.rect(), K.glyph_hover)
        color = K.text if self.isEnabled() else K.disabled
        if not W.draw_glyph(p, self.code, self.width() / 2, self.height() / 2, 16, color):
            p.setPen(color)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       {G_PAUSE: "II", G_PLAY: ">", G_CANCEL: "X"}.get(self.code, "?"))


class Bar(QWidget):
    """Thin progress bar (green, yellow while paused, marquee while counting)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frac, self.paused, self.busy = 0.0, False, True
        self._phase = 0
        self._drawn = None
        self.setFixedHeight(15)

    def set(self, frac, paused):
        busy = frac < 0
        frac = max(0.0, min(1.0, frac))
        if busy:
            self._phase = (self._phase + 1) % 40
        key = (busy, self._phase if busy else int(frac * self.width()), paused)
        self.busy, self.frac, self.paused = busy, frac, paused
        if key != self._drawn:            # repaint only when a pixel changes
            self._drawn = key
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, K.copy_track)
        c = YELLOW if self.paused else GREEN
        if self.busy:
            w = r.width() // 4
            x = int((self._phase / 40) * (r.width() + w)) - w
            p.fillRect(max(0, x), 0, max(0, min(w + min(x, 0), r.width() - max(0, x))), r.height(), c)
        else:
            p.fillRect(0, 0, int(round(r.width() * self.frac)), r.height(), c)
        W.frame_rect(p, r, K.copy_frame)


class SpeedGraph(QWidget):
    """Speed over progress: filled green history, a line at the current speed.
    Holds BUCKETS values whatever the job length, so painting cost stays flat."""
    BUCKETS = 200

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vals = [None] * self.BUCKETS    # speed seen while in each slice of progress
        self.last = -1                       # highest bucket filled
        self.frac, self.speed, self.paused = 0.0, 0.0, False
        self.top = 1.0
        self.label = ""
        self.setFixedHeight(76)

    def add(self, frac, speed):
        if frac < 0:
            return
        b = min(self.BUCKETS - 1, int(frac * self.BUCKETS))
        if speed > 0:
            for i in range(self.last + 1, b):           # a jump: carry the speed across
                self.vals[i] = speed
            self.vals[b] = speed
            self.last = max(self.last, b)
            self.top = max(self.top, speed * 1.25)
        self.frac, self.speed = frac, speed

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, K.graph_bg)
        w, h = r.width() - 2, r.height() - 2
        base = QColor(YELLOW if self.paused else GREEN)
        tint = QColor(base)
        tint.setAlpha(45)
        p.fillRect(1, 1, int(round(w * self.frac)), h, tint)
        if self.last >= 0:
            top, step = self.top, w / self.BUCKETS
            path = QPainterPath()
            started = False
            for i in range(self.last + 1):
                v = self.vals[i]
                if v is None:
                    continue
                y = 1 + h - h * v / top
                if not started:
                    path.moveTo(QPointF(1 + i * step, 1 + h))
                    started = True
                path.lineTo(QPointF(1 + i * step, y))
                path.lineTo(QPointF(1 + (i + 1) * step, y))
            if started:
                path.lineTo(QPointF(1 + (self.last + 1) * step, 1 + h))
                path.closeSubpath()
                fill = QColor(base)
                fill.setAlpha(170)
                p.fillPath(path, fill)
        if self.speed > 0:
            y = int(1 + h - h * self.speed / self.top)
            p.fillRect(1, y, w, 1, K.graph_line)
            if self.label:
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(self.label)
                ty = y - 3 if y - fm.height() > 2 else y + fm.ascent() + 3
                p.fillRect(QRectF(w - tw - 8, ty - fm.ascent() - 1, tw + 6, fm.height()), K.graph_label_bg)
                p.setPen(K.text)
                p.drawText(QPointF(w - tw - 5, ty), self.label)
        W.frame_rect(p, r, K.copy_frame)


_OLD_MODES = {"steady": (64, 1), "steady256": (256, 1), "pipeline": (64, 3),
              "pipeline256": (256, 3), "cache": (0, 1)}


def write_settings():
    """(step MB, depth) for big files; step 0 = RAM cache.  Migrates the old single
    'write_mode' choice."""
    d = _prefs()
    step, depth = d.get("write_step"), d.get("write_depth")
    if step is None and d.get("write_mode") in _OLD_MODES:
        step, depth = _OLD_MODES[d["write_mode"]]
    steps, depths = core.FileJob.WRITE_STEPS, core.FileJob.WRITE_DEPTHS
    return (step if step in steps else 64), (depth if depth in depths else 3)


def parallel():
    """Copy queue: False = one operation after another (default), True = all at once."""
    return bool(_prefs().get("parallel", False))


def flush_moves():
    """Moves between drives delete the originals only once the copies are on disk."""
    return bool(_prefs().get("flush_moves", True))


def step_text(step):
    if step < 0:
        return "Step: plain copier"
    return "Step: RAM cache" if step == 0 else \
        f"Step: {step // 1024} GB" if step >= 1024 else f"Step: {step} MB"


class LinkButton(QWidget):
    """A small blue text link at the bottom right (write step / steps in flight)."""
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text, self.hover = "", False
        self.setFixedHeight(24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setText(self, t):
        if t != self._text:
            self._text = t
            self.updateGeometry()
            self.update()

    def text(self):
        return self._text

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self._text) + 4, 24)

    def enterEvent(self, _):
        self.hover = True
        self.update()

    def leaveEvent(self, _):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        f = QFont(self.font())
        f.setUnderline(self.hover)
        p.setFont(f)
        p.setPen(K.link)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._text)


class DetailsToggle(QWidget):
    """'(chevron) More details' / 'Fewer details' at the bottom left."""
    toggled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.more, self.hover = False, False
        self.setFixedHeight(24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance("Fewer details") + 30, 24)

    def enterEvent(self, _):
        self.hover = True
        self.update()

    def leaveEvent(self, _):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.toggled.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        color = K.text if self.hover else K.dim
        code = G_CHEV_UP if self.more else G_CHEV_DOWN
        if not W.draw_glyph(p, code, 8, self.height() / 2, 10, color):
            p.setPen(color)
            p.drawText(QRectF(0, 0, 16, self.height()), Qt.AlignmentFlag.AlignCenter, "^" if self.more else "v")
        p.setPen(color)
        p.drawText(QRectF(20, 0, self.width() - 20, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   "Fewer details" if self.more else "More details")


class JobPanel(QWidget):
    """One job inside the progress window: headline with folder links, "x% complete",
    pause / cancel, bar or speed graph, time remaining, details.  The window's timer
    calls tick(); the job never waits for it."""
    openFolder = pyqtSignal(str)

    def __init__(self, job, waiting=False, parent=None):
        super().__init__(parent)
        self.job = job
        # core.FileJob exposes its counters; other jobs (7-Zip ArchiveJob) only send
        # progress(fraction, headline, detail) -- then the panel works from that signal.
        self.simple = not hasattr(job, "total")
        self.can_pause = hasattr(job, "paused")
        self._sig_frac, self._sig_name = -1.0, ""
        if self.simple:
            job.progress.connect(self._on_progress)
        self.waiting = waiting            # queued behind another job
        self.more = False
        self._finished = False
        self._clock = 0.0                 # seconds of real work (pauses / questions excluded)
        self._last = time.monotonic()
        self._samples = []                # (clock, done) of the last seconds, for the speed
        self._speed = 0.0
        self._head_done = False
        self._links = {}
        self.tick_cost = []               # seconds per tick, for tests

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.head = QLabel()
        self.head.setTextFormat(Qt.TextFormat.RichText)
        look.on_restyle(self.head, self._look_changed)       # its links carry a colour
        self.head.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.head.linkActivated.connect(self._open_link)
        lay.addWidget(self.head)

        top = QHBoxLayout()
        top.setSpacing(0)
        self.pct = QLabel("Calculating...")
        self.pct.setStyleSheet("font-size:13pt;")
        top.addWidget(self.pct, 1)
        self.btn_pause = GlyphButton(G_PAUSE, "Pause")
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_cancel = GlyphButton(G_CANCEL, "Cancel")
        self.btn_cancel.clicked.connect(self.cancel)
        top.addWidget(self.btn_pause)
        top.addWidget(self.btn_cancel)
        lay.addLayout(top)

        self.bar = Bar()
        lay.addWidget(self.bar)
        self.graph = SpeedGraph()
        lay.addWidget(self.graph)
        # compact view: items remaining | speed, then time remaining (no need to open details)
        self.compact = QWidget()
        cg = QGridLayout(self.compact)
        cg.setContentsMargins(0, 0, 0, 0)
        cg.setHorizontalSpacing(8)
        cg.setVerticalSpacing(1)
        self.items_small = QLabel("")
        self.speed_small = QLabel("")
        self.speed_small.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.time_small = QLabel("Time remaining: Calculating...")
        for w in (self.items_small, self.speed_small, self.time_small):
            look.styled(w, "color:%(dim)s;")
            w.setMinimumWidth(1)
        cg.addWidget(self.items_small, 0, 0)
        cg.addWidget(self.speed_small, 0, 1)
        cg.addWidget(self.time_small, 1, 0, 1, 2)
        cg.setColumnStretch(0, 1)
        lay.addWidget(self.compact)

        self.details = QWidget()
        g = QGridLayout(self.details)
        g.setContentsMargins(0, 2, 0, 0)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(2)
        self.v_name, self.v_items, self.v_time = QLabel(), QLabel(), QLabel()
        for row, (k, v) in enumerate((("Name:", self.v_name), ("Items remaining:", self.v_items),
                                      ("Time remaining:", self.v_time))):
            kl = QLabel(k)
            look.styled(kl, "color:%(dim)s;")
            g.addWidget(kl, row, 0)
            g.addWidget(v, row, 1)
            v.setMinimumWidth(1)            # long names never widen the window
        g.setColumnStretch(1, 1)
        lay.addWidget(self.details)
        self.set_more(False)
        self.set_waiting(waiting)

    def _open_link(self, href):
        path = self._links.get(href)
        if path:
            self.openFolder.emit(path)

    def _look_changed(self, _w=None):
        self._head_done = False              # the headline is written again at the next tick

    def _on_progress(self, frac, _headline, detail):
        self._sig_frac = frac
        first = detail.split("\n", 1)[0]
        self._sig_name = first[6:] if first.startswith("Name: ") else first

    def _paused(self):
        return bool(getattr(self.job, "paused", False))

    def _by_bytes(self):
        return bool(getattr(self.job, "by_bytes", False))

    def _units(self):
        """(fraction or -1, done, total) in the job's own units."""
        job = self.job
        if self.simple:
            f = self._sig_frac
            return f, (max(f, 0.0) * 1e6), 1e6
        total = job.total
        done = min(job.done, total) if total else job.done
        if not getattr(job, "measured", True):
            return -1.0, done, total
        if total:
            return done / total, done, total
        it, idone = job.items_total, job.items_done
        return (1.0 if it == 0 or idone >= it else idone / it), done, total

    # ---- state
    def set_waiting(self, waiting):
        self.waiting = waiting
        self.time_small.setVisible(not waiting)
        self.btn_pause.setEnabled(self.can_pause and not waiting and not self.job.cancelled)
        if waiting:
            self.pct.setText("Waiting...")
            self.items_small.setText("Starts when the operation above is done")
            self.speed_small.setText("")
            self.bar.set(0.0, False)
        else:
            self._last = time.monotonic()
        self.tick()

    def toggle_pause(self):
        if self._finished or self.job.cancelled or self.waiting or not self.can_pause:
            return
        self.job.paused = not self.job.paused
        self.btn_pause.set_glyph(G_PLAY if self.job.paused else G_PAUSE,
                                 "Resume" if self.job.paused else "Pause")
        self.tick()

    cancelledWhileWaiting = pyqtSignal(object)

    def cancel(self):
        if self._finished or self.job.cancelled:
            return
        self.job.cancel()
        self.btn_cancel.setEnabled(False)
        self.btn_pause.setEnabled(False)
        self.pct.setText("Cancelling...")
        if self.waiting:                  # never started: nothing to wait for, drop it now
            self.cancelledWhileWaiting.emit(self.job)

    def finish(self):
        self._finished = True

    def set_more(self, more):
        self.more = more
        graph = more and self._by_bytes()
        self.graph.setVisible(graph)
        self.bar.setVisible(not graph)
        self.details.setVisible(more)
        self.compact.setVisible(not more)
        if more and not self.waiting:
            self._update_details()

    def title(self):
        return self.pct.text()

    # ---- headline
    def _headline(self):
        job = self.job
        self._links = {}
        verbs = getattr(job, "VERBS", None)
        if verbs is None:
            return _esc(job.headline()) if hasattr(job, "headline") else "Working..."
        n = len(job.sources)
        what = f"{core.fmt_num(n)} item{'s' if n != 1 else ''}"
        verb = verbs.get(job.mode, "Working on")
        if job.mode in ("copy", "move", "zip", "unzip") and job.sources and job.dest:
            sdir = os.path.dirname(job.sources[0].rstrip("/")) or "/"
            ddir = job.dest.rstrip("/") or "/"
            if job.mode == "zip":
                ddir = os.path.dirname(ddir) or "/"
            fm = self.head.fontMetrics()
            avail = WIDTH - 24 - fm.horizontalAdvance(f"{verb} {what} from  to ")
            each = max(40, avail // 2)

            def link(key, d):
                name = os.path.basename(d) or d
                self._links[key] = d
                shown = fm.elidedText(name, Qt.TextElideMode.ElideMiddle, each)
                return f'<a href="{key}" style="color:{K.hex('link')}; text-decoration:none;">{_esc(shown)}</a>'
            return f"{verb} {what} from {link('src', sdir)} to {link('dst', ddir)}"
        return f"{verb} {what}"

    # ---- 10x a second
    def tick(self):
        t_start = time.perf_counter()
        job = self.job
        now = time.monotonic()
        paused = self._paused()
        if not self.waiting and not paused and not getattr(job, "asking", False):
            self._clock += now - self._last
        self._last = now
        if not self._head_done:
            self._head_done = True
            self.head.setText(self._headline())
        if self._finished or job.cancelled or self.waiting:
            return
        frac, done, total = self._units()
        if frac >= 0 and total and not paused:
            self._samples.append((self._clock, done))
            while len(self._samples) > 2 and self._clock - self._samples[0][0] > 3:
                self._samples.pop(0)
            if len(self._samples) > 64:   # clock frozen (question open): keep it bounded
                del self._samples[:-64]
            t0, b0 = self._samples[0]
            if self._clock - t0 > 0.4:
                self._speed = (done - b0) / (self._clock - t0)
        if frac < 0:
            text = "Paused - Calculating..." if paused else "Calculating..."
        else:
            text = f"{core.fmt_pct(int(frac * 100))} complete"
            if paused:
                text = "Paused - " + text
        if text != self.pct.text():
            self.pct.setText(text)
        if not self.isVisible():
            return                      # sampled the speed; nothing to draw
        if self.bar.isVisible():
            self.bar.set(frac, paused)
        if self.compact.isVisible():
            for label, text in ((self.items_small, self._items_text()),
                                (self.speed_small, self._speed_text()),
                                (self.time_small, "Time remaining: " + self._time_text(frac))):
                if text != label.text():
                    label.setText(text)
        if self.graph.isVisible():
            self.graph.paused = paused
            self.graph.label = f"Speed: {core.fmt_size(self._speed)}/s" if self._speed > 0 else ""
            self.graph.add(frac, self._speed)
            self.graph.update()
        if self.details.isVisible():
            self._update_details(frac)
        self.tick_cost.append(time.perf_counter() - t_start)
        if len(self.tick_cost) > 1000:
            del self.tick_cost[:500]

    def _speed_text(self):
        if self._paused() or self._speed <= 0 or self.simple:
            return ""
        if self._by_bytes():
            return f"Speed: {core.fmt_size(self._speed)}/s"
        return f"Speed: {core.fmt_num(round(self._speed))} items/s"

    def _items_text(self):
        job = self.job
        if self.simple:
            return ""
        if not getattr(job, "measured", True):
            return "Items remaining: Calculating..."
        left_items = max(job.items_total - job.items_done, 0)
        count = core.fmt_num(left_items)
        if self._by_bytes():
            left = max(job.total - min(job.done, job.total), 0)
            return f"Items remaining: {count} ({core.fmt_size(left)})"
        return f"Items remaining: {count}"

    def _time_text(self, frac):
        if self._paused():
            return "Paused"
        if frac >= 1:
            return "Finishing..."
        if frac < 0 or self._speed <= 0 or self._clock < 1.5:
            return "Calculating..."
        _f, done, total = self._units()
        return fmt_remaining(max(total - done, 0) / self._speed)

    def _update_details(self, frac=None):
        job = self.job
        if frac is None:
            frac = self._units()[0]
        fm = self.v_name.fontMetrics()
        width = max(60, self.v_name.width())
        name = self._sig_name if self.simple else (job.cur_name or "")
        self.v_name.setText(fm.elidedText(name, Qt.TextElideMode.ElideMiddle, width))
        if self.simple:
            self.v_time.setText(self._time_text(frac))
            self.v_items.setText("Calculating..." if frac < 0 else f"{core.fmt_pct(int(frac * 100))} done")
            return
        total, done = job.total, min(job.done, job.total)
        left = max(total - done, 0)
        self.v_time.setText(self._time_text(frac))
        items_left = max(job.items_total - job.items_done, 0)
        count = core.fmt_num(items_left)
        if not getattr(job, "measured", True):
            self.v_items.setText("Calculating...")
        elif job.by_bytes:
            self.v_items.setText(f"{count} ({core.fmt_size(left)})")
        else:
            self.v_items.setText(count)


class JobsDialog(QDialog):
    """The progress window: one JobPanel per running or queued job, one
    More/Fewer details switch at the bottom.
    Title: the job's "x% complete" with one job, "N operations" with more."""
    openFolder = pyqtSignal(str)
    parallelChanged = pyqtSignal(bool)   # explorer.JobUI starts the waiting jobs on True

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowTitle("Calculating...")
        self.setFixedWidth(WIDTH)
        self.panels = {}                  # job -> JobPanel
        self._lines = {}                  # job -> separator above its panel
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 8)
        lay.setSpacing(8)
        # the jobs sit on a page that scrolls once there are more of them than the screen holds
        # (wave B2 X5: eight copies at once on a 1366 x 768 screen); one job looks as before
        page = QWidget()
        self.body = QVBoxLayout(page)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        self.jobs_area = W.FitScroll(page)
        lay.addWidget(self.jobs_area, 1)
        bottom = QHBoxLayout()
        self.toggle = DetailsToggle()
        self.toggle.more = _load_more()
        self.toggle.toggled.connect(self.toggle_details)
        bottom.addWidget(self.toggle)
        bottom.addStretch(1)
        self.write_step, self.write_depth = write_settings()
        self.step_btn = LinkButton()
        self.step_btn.setToolTip("How much is sent to the disk at a time while copying big files.\n"
                                 "RAM cache = Linux's own cache (fast start, then drops).\n"
                                 "Plain copier = simple 512 KB read/write, RAM cache.\n"
                                 "Click to switch; works on the copy that is running.")
        self.step_btn.clicked.connect(self.next_step)
        self.depth_btn = LinkButton()
        self.depth_btn.setToolTip("Steps being written at once before the copy waits for the oldest.\n"
                                  "More = drive kept busier, more data waiting in RAM (step x steps).\n"
                                  "Click to switch; works on the copy that is running.")
        self.depth_btn.clicked.connect(self.next_depth)
        self.parallel, self.flush = parallel(), flush_moves()
        self.queue_btn = LinkButton()
        self.queue_btn.setToolTip("One at a time: copies wait for the one before them (kinder to one drive).\n"
                                  "All at once: every copy starts right away (faster between different drives).\n"
                                  "Click to switch; switching to all at once starts the waiting ones.")
        self.queue_btn.clicked.connect(self.toggle_parallel)
        self.flush_btn = LinkButton()
        self.flush_btn.setToolTip("Moving to another drive:\n"
                                  "Safe = originals are deleted in batches, only after their copies are\n"
                                  "written to the disk (a power cut or a pulled drive loses nothing).\n"
                                  "Quick = each original is deleted right after it is copied (like mv).\n"
                                  "Click to switch; works on the move that is running.")
        self.flush_btn.clicked.connect(self.toggle_flush)
        for b, texts in ((self.queue_btn, ("Queue: one at a time", "Queue: all at once")),
                         (self.flush_btn, ("Move: safe", "Move: quick"))):
            b.setMinimumWidth(max(b.fontMetrics().horizontalAdvance(t) for t in texts) + 4)
        self.opts = QWidget()              # own row: the bottom row is full with the write links
        orow = QHBoxLayout(self.opts)
        orow.setContentsMargins(0, 0, 0, 0)
        orow.addStretch(1)
        orow.addWidget(self.queue_btn)
        orow.addSpacing(10)
        orow.addWidget(self.flush_btn)
        lay.addWidget(self.opts)
        bottom.addWidget(self.step_btn)
        bottom.addSpacing(10)
        bottom.addWidget(self.depth_btn)
        self._show_write()
        lay.addLayout(bottom)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.tick)

    # ---- queue interface (used by explorer.JobUI)
    # ---- write step / steps in flight (live)
    def next_step(self):
        steps = core.FileJob.WRITE_STEPS
        self.write_step = steps[(steps.index(self.write_step) + 1) % len(steps)]
        _set_pref("write_step", self.write_step)
        self._apply_write()

    def next_depth(self):
        depths = core.FileJob.WRITE_DEPTHS
        self.write_depth = depths[(depths.index(self.write_depth) + 1) % len(depths)]
        _set_pref("write_depth", self.write_depth)
        self._apply_write()

    def _apply_write(self):
        for job in self.panels:
            if hasattr(job, "write_step_mb"):
                job.write_step_mb = self.write_step   # the running copy picks it up next step
                job.write_depth = self.write_depth
        self._show_write()

    def toggle_parallel(self):
        self.parallel = not self.parallel
        _set_pref("parallel", self.parallel)
        self._relayout()                  # the link's width changes with its text
        self.parallelChanged.emit(self.parallel)

    def toggle_flush(self):
        self.flush = not self.flush
        _set_pref("flush_moves", self.flush)
        for job in self.panels:
            if hasattr(job, "flush_moves"):
                job.flush_moves = self.flush       # the running move uses it from its next file
        self._relayout()

    def _show_write(self):
        self.queue_btn.setText("Queue: all at once" if self.parallel else "Queue: one at a time")
        show_q = self.toggle.more or len(self.panels) > 1
        show_f = self.toggle.more and any(getattr(j, "mode", "") == "move" for j in self.panels)
        self.queue_btn.setVisible(show_q)
        self.flush_btn.setText("Move: safe" if self.flush else "Move: quick")
        self.flush_btn.setVisible(show_f)
        self.opts.setVisible(show_q or show_f)
        self.step_btn.setText(step_text(self.write_step))
        self.depth_btn.setText(f"In flight: {self.write_depth}\u00d7")
        # only in More details (next to the graph): the compact view stays clean
        show = self.toggle.more and any(getattr(j, "by_bytes", False) and hasattr(j, "write_step_mb")
                                        for j in self.panels)
        self.step_btn.setVisible(show)
        self.depth_btn.setVisible(show and self.write_step > 0)

    def _update_mode_btn(self):
        self._show_write()

    def add(self, job, waiting=False):
        if not self.panels:          # nothing running: pick up a changed setting
            self.write_step, self.write_depth = write_settings()
            self.parallel, self.flush = parallel(), flush_moves()
            self._show_write()
        if hasattr(job, "write_step_mb"):
            job.write_step_mb, job.write_depth = self.write_step, self.write_depth
        if hasattr(job, "flush_moves"):
            job.flush_moves = self.flush
        panel = JobPanel(job, waiting)
        panel.openFolder.connect(self.openFolder.emit)
        panel.cancelledWhileWaiting.connect(self.remove)
        panel.set_more(self.toggle.more)
        if self.panels:
            line = QWidget()
            line.setFixedHeight(1)
            look.styled(line, "background:%(rule)s;")
            self.body.addWidget(line)
            self._lines[job] = line
        self.body.addWidget(panel)
        self.panels[job] = panel
        if not self.timer.isActive():
            self.timer.start()
        self._relayout()
        return panel

    def started(self, job):
        p = self.panels.get(job)
        if p:
            p.set_waiting(False)

    def remove(self, job):
        p = self.panels.pop(job, None)
        if p is None:
            return
        p.finish()
        line = self._lines.pop(job, None)
        if line is None and self._lines:            # the first panel went: drop the next line
            first = next(iter(self.panels), None)
            line = self._lines.pop(first, None) if first is not None else None
        for w in (p, line):
            if w is not None:
                self.body.removeWidget(w)
                w.setParent(None)
                w.deleteLater()
        if not self.panels:
            self.timer.stop()
            self.hide()
        else:
            self._update_mode_btn()
            self._relayout()

    def finish(self, job=None):
        for j, p in self.panels.items():
            if job is None or j is job:
                p.finish()
        if job is None:
            self.timer.stop()

    # ---- window
    def toggle_details(self):
        self.toggle.more = not self.toggle.more
        self.toggle.update()
        _save_more(self.toggle.more)
        for p in self.panels.values():
            p.set_more(self.toggle.more)
        self._relayout()

    def _relayout(self):
        self._update_mode_btn()
        self.layout().activate()
        self.adjustSize()
        # shown/hidden rows only count once Qt has processed them: fit again right after,
        # or the window keeps the old height and spreads the spare space between rows
        QTimer.singleShot(0, self._fit)
        self.tick()

    def _fit(self):
        self.layout().activate()
        self.resize(WIDTH, self.layout().totalSizeHint().height())
        self._keep_on_screen()

    def _keep_on_screen(self):
        """A window that grew (more jobs, More details) is moved back up so its bottom stays
        inside the work area (wave B2 X5)."""
        scr = self.screen()
        if scr is None or not self.isVisible():
            return
        area, g = scr.availableGeometry(), self.frameGeometry()
        if g.bottom() > area.bottom():
            self.move(self.x(), max(area.top(), self.y() - (g.bottom() - area.bottom())))

    def tick(self):
        for p in list(self.panels.values()):
            p.tick()
        n = len(self.panels)
        title = next(iter(self.panels.values())).title() if n == 1 else f"{n} operations"
        if title != self.windowTitle():
            self.setWindowTitle(title)

    def reject(self):            # Esc and the title-bar X cancel everything
        for p in list(self.panels.values()):
            p.cancel()
        super().reject()

    def closeEvent(self, e):
        for p in list(self.panels.values()):
            p.cancel()
        super().closeEvent(e)


class CopyDialog(JobsDialog):
    """Progress window of a single job (JobsDialog with one panel).  The panel's
    widgets and actions are reachable on the dialog too (dlg.pct, dlg.toggle_pause...)."""

    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job
        self.panel = self.add(job)

    def __getattr__(self, name):
        panel = self.__dict__.get("panel")
        if panel is not None and hasattr(panel, name):
            return getattr(panel, name)
        raise AttributeError(name)

    def cancel(self):
        self.panel.cancel()
        self.tick()

    def finish(self, job=None):
        super().finish(job)

    def set_more(self, more):
        if more != self.toggle.more:
            self.toggle_details()


class _Option(QWidget):
    """One big clickable choice of the Replace or Skip dialog."""
    clicked = pyqtSignal()

    def __init__(self, code, text, sub="", parent=None):
        super().__init__(parent)
        self.code, self.text, self.sub, self.hover = code, text, sub, False
        self.setFixedHeight(44 if sub else 34)
        self.setMinimumWidth(1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, _):
        self.hover = True
        self.update()

    def leaveEvent(self, _):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.hover:
            p.fillRect(self.rect(), K.option_hover)
            W.frame_rect(p, self.rect(), K.option_frame)
        cy = 17 if self.sub else self.height() / 2
        if not W.draw_glyph(p, self.code, 18, cy, 15, K.link):
            p.setPen(K.link)
            p.drawText(QRectF(4, cy - 9, 28, 18), Qt.AlignmentFlag.AlignCenter, ">")
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 1.5)
        p.setFont(f)
        p.setPen(K.text)
        tw = self.width() - 42
        p.drawText(QRectF(36, 0, tw, 34 if self.sub else self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.text, Qt.TextElideMode.ElideRight, int(tw)))
        if self.sub:
            p.setFont(self.font())
            p.setPen(K.sub_text)
            p.drawText(QRectF(36, 26, tw, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(self.sub, Qt.TextElideMode.ElideRight, int(tw)))


class ReplaceDialog(QDialog):
    """'Replace or Skip Files' dialog.  After exec(): .choice in replace/skip/keep,
    .all.isChecked() = use it for every further conflict of this job.
    Closes itself (as Skip) when the job is cancelled meanwhile."""

    def __init__(self, src, dst, parent=None, job=None):
        super().__init__(parent)
        self.choice = "skip"
        self.job = job
        self.setWindowTitle("Replace or Skip Files")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)
        fm = self.fontMetrics()
        if job is not None:
            n = len(job.sources)
            verb = getattr(job, "VERBS", {}).get(job.mode, "Copying")
            each = (WIDTH - 28 - fm.horizontalAdvance(f"{verb} {n} items from  to ")) // 2
            sd = fm.elidedText(os.path.basename(os.path.dirname(src)) or "/", Qt.TextElideMode.ElideMiddle, max(40, each))
            dd = fm.elidedText(os.path.basename(os.path.dirname(dst)) or "/", Qt.TextElideMode.ElideMiddle, max(40, each))
            hl = QLabel()
            hl.setTextFormat(Qt.TextFormat.RichText)
            look.on_restyle(hl, lambda l: l.setText(
                f"{verb} {n} item{'s' if n != 1 else ''} from "
                f"<span style='color:{K.hex('link')}'>{_esc(sd)}</span> to <span style='color:{K.hex('link')}'>{_esc(dd)}</span>"))
            lay.addWidget(hl)
        name = os.path.basename(dst)
        folder_in_way = os.path.isdir(dst) and not os.path.islink(dst)   # a file can't replace it
        if folder_in_way:
            self.setWindowTitle("Skip or Keep Both")
        big = QLabel()
        big.setTextFormat(Qt.TextFormat.PlainText)
        big.setWordWrap(True)
        big.setStyleSheet("font-size:12pt;")
        bfm_name = name if len(name) <= 120 else name[:58] + "…" + name[-58:]
        big.setText(f"The destination already has a {'folder' if folder_in_way else 'file'} named “{bfm_name}”")
        lay.addWidget(big)
        lay.addSpacing(2)

        def describe(p):
            try:
                import archive
                virt = archive.VIRTUAL.get(p)      # a file inside an archive (extracting)
                if virt:
                    return f"{core.fmt_size(virt[0])}" + (f", modified {core.fmt_date(virt[1])}" if virt[1] else "")
                st = os.stat(p)
                return f"{core.fmt_size(st.st_size)}, modified {core.fmt_date(st.st_mtime)}"
            except OSError:
                return "unknown"
        options = (
                (G_CHECK, "Replace the file in the destination", "Source: " + describe(src), "replace"),
                (G_SKIP, "Skip this file", "Destination: " + describe(dst), "skip"),
                (G_BOTH, "Keep both files", "The copy gets a number added to its name", "keep"))
        if folder_in_way:
            options = (
                (G_SKIP, "Skip this file", "Source: " + describe(src), "skip"),
                (G_BOTH, "Keep both", "The file gets a number added to its name", "keep"))
        self.options = [c for *_x, c in options]
        for code, text, sub, choice in options:
            o = _Option(code, text, sub)
            o.clicked.connect(lambda c=choice: self._pick(c))
            lay.addWidget(o)
        lay.addSpacing(2)
        self.all = QCheckBox("Do this for all conflicts")
        lay.addWidget(self.all)
        if job is not None:
            self._watch = QTimer(self)
            self._watch.setInterval(200)
            self._watch.timeout.connect(self._job_gone)
            self._watch.start()

    def _job_gone(self):
        if self.job.cancelled or not self.job.isRunning():
            self.choice = "skip"
            self.reject()

    def _pick(self, c):
        self.choice = c
        self.accept()


def _cli(argv):
    """copydialog.py [classic|modern]  |  set KEY VALUE  |  get KEY  |  status  |  keys [--json]
    Exit 0 done, 1 refused (unknown key, value not allowed, file not writable), 2 wrong usage."""
    import sys
    import hooks
    usage = ("usage: copydialog.py [classic|modern] | set KEY VALUE | get KEY | status | keys [--json]\n"
             "keys: " + ", ".join(hooks.COPY_KEYS) + "\n")
    arg = argv[0] if argv else ""
    if arg in ("classic", "modern") and len(argv) == 1:
        argv = ["set", "classic", "true" if arg == "classic" else "false"]
        arg = "set"
    if arg == "keys" and argv[1:] in ([], ["--json"]):     # the copy window's key table (README form)
        from nfua_common import cli
        print(json.dumps(cli.keys_json(hooks.COPY_KEYS), indent=1, ensure_ascii=False) if argv[1:]
              else cli.markdown_table(hooks.COPY_KEYS))
        return 0
    if arg == "status" and len(argv) == 1:
        print(json.dumps(hooks.settings_of(_prefs(), hooks.COPY_KEYS)))
        return 0
    if arg == "get" and len(argv) == 2:
        if argv[1] not in hooks.COPY_KEYS:
            sys.stderr.write("copydialog: unknown key %r (known: %s)\n" % (argv[1], ", ".join(hooks.COPY_KEYS)))
            return 1
        print(json.dumps(hooks.settings_of(_prefs(), hooks.COPY_KEYS)[argv[1]]))
        return 0
    if arg == "set" and len(argv) in (2, 3) and (len(argv) == 3 or "=" in argv[1]):
        key, value = argv[1].split("=", 1) if len(argv) == 2 else argv[1:]
        try:
            value = hooks.parse(key, value, hooks.COPY_KEYS)
        except ValueError as ex:
            sys.stderr.write("copydialog: %s\n" % ex)
            return 1
        _set_pref(key, value)
        if _prefs().get(key) != value:
            sys.stderr.write("copydialog: cannot write %s\n" % _PREFS)
            return 1
        if argv[0] == "set" and key != "classic":
            return 0
    elif arg:
        sys.stderr.write(usage)
        return 2
    print("copy window:", "classic (original)" if use_classic() else "modern")
    return 0


if __name__ == "__main__":
    import sys as _sys
    _sys.exit(_cli(_sys.argv[1:]))
