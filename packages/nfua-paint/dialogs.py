"""Dialogs: Resize and Skew, Canvas size, save quality, custom aspect, shortcuts."""

import math
import os

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QTransform
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                             QGridLayout, QHBoxLayout, QLineEdit, QSlider, QSpinBox, QVBoxLayout,
                             QWidget)

import document as D
import ui
from ui import CrispLabel

try:
    import wire  # noqa: F401
except ImportError:
    pass
from nfua_common.qt import about as _nabout


def _buttons(dlg, ok_text="OK"):
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    bb.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def _spin(lo, hi, val, suffix=""):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(val)
    s.setSuffix(suffix)
    s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    s.setMinimumWidth(80)
    s.setAccelerated(True)
    return s


def _heading(text):
    lab = CrispLabel(text)
    lab.setFont(ui.ui_font(9, bold=True))
    return lab


# ------------------------------------------------------------------ size limits of a new picture
# Resize, skew and Canvas size make a whole new picture at once, beside the old one that the undo
# keeps. Without a limit a typo (100000 %) asked for terabytes and the process was killed.
MAX_SIDE = D.MAX_SIDE            # Qt's raster painter works in 16.16 fixed point: no side above 2^15 - 1
HARD_PIXELS = D.HARD_PIXELS      # 256 megapixels = 1 GiB at 8 bit a channel, 2 GiB at 16 bit
MEM_SHARE = D.MEM_SHARE          # one picture may use at most 1/8 of the RAM (old + new + skew + undo + room)
ram_bytes = D.ram_bytes
max_pixels = D.max_pixels


def too_big(w, h, w0, h0, limit):
    """Why the new size w x h may not be made (None when it may). Never refuses a size that is not
    bigger than the current one on both sides (a picture already above the limit can still shrink)."""
    if w <= w0 and h <= h0:
        return None
    if w > MAX_SIDE or h > MAX_SIDE:
        return f"too big: at most {MAX_SIDE} px a side"
    if w * h > limit:
        return f"too big: at most {limit / 1e6:.0f} megapixels"
    return None


def skewed_size(w, h, deg_h, deg_v):
    """The size ops.skew makes of a w x h picture (the canvas grows to fit)."""
    if not deg_h and not deg_v:
        return w, h
    t = QTransform(1, math.tan(math.radians(deg_v)), math.tan(math.radians(deg_h)), 1, 0, 0)
    r = t.mapRect(QRectF(0, 0, w, h))
    return int(math.ceil(r.width())), int(math.ceil(r.height()))


class ResizeDialog(QDialog):
    """Resize by percentage or pixels (keep proportions), smooth or sharp pixels; skew. The result
    (skew included) is held to MAX_SIDE a side and max_pixels(): OK is greyed above it."""

    def __init__(self, parent, w, h, target="picture", bytes_per_pixel=4, limit=None):
        super().__init__(parent)
        self.setWindowTitle("Resize and Skew")
        self.w0, self.h0 = w, h
        self.limit = max_pixels(bytes_per_pixel) if limit is None else limit
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_heading(f"Resize the {target}  ({w} × {h} px)"))
        by = QHBoxLayout()
        self.pct = ui.RadioButton("Percentage")
        self.px = ui.RadioButton("Pixels")
        self.pct.setChecked(True)
        by.addWidget(CrispLabel("By:"))
        by.addWidget(self.pct)
        by.addWidget(self.px)
        by.addStretch(1)
        lay.addLayout(by)
        g = QGridLayout()
        self.sw = _spin(1, self._pct_max(w), 100)
        self.sh = _spin(1, self._pct_max(h), 100)
        g.addWidget(CrispLabel("Horizontal:"), 0, 0)
        g.addWidget(self.sw, 0, 1)
        g.addWidget(CrispLabel("Vertical:"), 1, 0)
        g.addWidget(self.sh, 1, 1)
        self.result_label = CrispLabel("")
        g.addWidget(self.result_label, 0, 2, 2, 1)
        lay.addLayout(g)
        self.keep = ui.CheckBox("Maintain aspect ratio")
        self.keep.setChecked(True)
        lay.addWidget(self.keep)
        rs = QHBoxLayout()
        rs.addWidget(CrispLabel("Resampling:"))
        self.mode = QComboBox()
        self.mode.addItems(["Smooth", "Sharp pixels (nearest)"])
        rs.addWidget(self.mode)
        rs.addStretch(1)
        lay.addLayout(rs)
        lay.addSpacing(6)
        lay.addWidget(_heading("Skew (degrees)"))
        g2 = QGridLayout()
        self.kh = _spin(-89, 89, 0, "°")
        self.kv = _spin(-89, 89, 0, "°")
        g2.addWidget(CrispLabel("Horizontal:"), 0, 0)
        g2.addWidget(self.kh, 0, 1)
        g2.addWidget(CrispLabel("Vertical:"), 1, 0)
        g2.addWidget(self.kv, 1, 1)
        g2.setColumnStretch(2, 1)
        lay.addLayout(g2)
        self.buttons = _buttons(self)
        lay.addWidget(self.buttons)
        self._lock = False
        self.pct.toggled.connect(self._unit_changed)
        self.sw.valueChanged.connect(lambda v: self._changed("w"))
        self.sh.valueChanged.connect(lambda v: self._changed("h"))
        self.kh.valueChanged.connect(lambda v: self._changed(None))
        self.kv.valueChanged.connect(lambda v: self._changed(None))
        self._changed("w")
        self.sw.setFocus()
        self.sw.selectAll()

    @staticmethod
    def _pct_max(side):
        """The percentage that reaches MAX_SIDE (at least 100: the size it has now)."""
        return max(100, MAX_SIDE * 100 // max(1, side))

    def _unit_changed(self, pct):
        self._lock = True
        if pct:
            self.sw.setRange(1, self._pct_max(self.w0))
            self.sh.setRange(1, self._pct_max(self.h0))
            self.sw.setValue(100)
            self.sh.setValue(100)
        else:
            self.sw.setRange(1, max(MAX_SIDE, self.w0))
            self.sh.setRange(1, max(MAX_SIDE, self.h0))
            self.sw.setValue(self.w0)
            self.sh.setValue(self.h0)
        self._lock = False
        self._changed("w")

    def _changed(self, which):
        if which and not self._lock and self.keep.isChecked():
            self._lock = True
            if self.pct.isChecked():
                (self.sh if which == "w" else self.sw).setValue((self.sw if which == "w" else self.sh).value())
            elif which == "w":
                self.sh.setValue(max(1, round(self.sw.value() * self.h0 / self.w0)))
            else:
                self.sw.setValue(max(1, round(self.sh.value() * self.w0 / self.h0)))
            self._lock = False
        w, h = self.size_px()
        self.why_not = self.refusal()
        self.result_label.setText(f"  →  {w} × {h} px" + (f"\n  {self.why_not}" if self.why_not else ""))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not self.why_not)

    def refusal(self):
        """Why OK is greyed now (None = it may run): the resized and skewed result against the limits."""
        w, h = self.size_px()
        return too_big(*skewed_size(w, h, self.kh.value(), self.kv.value()), self.w0, self.h0, self.limit)

    def accept(self):
        if self.refusal():
            return
        super().accept()

    def size_px(self):
        if self.pct.isChecked():
            return max(1, round(self.w0 * self.sw.value() / 100.0)), max(1, round(self.h0 * self.sh.value() / 100.0))
        return self.sw.value(), self.sh.value()

    def values(self):
        w, h = self.size_px()
        return dict(w=w, h=h, smooth=self.mode.currentIndex() == 0, skew_h=self.kh.value(), skew_v=self.kv.value())


class AnchorGrid(QWidget):
    def __init__(self):
        super().__init__()
        self.ax, self.ay = 1, 1
        self.setFixedSize(84, 84)

    def mousePressEvent(self, ev):
        self.ax = max(0, min(2, int(ev.position().x() // 28)))
        self.ay = max(0, min(2, int(ev.position().y() // 28)))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        for gy in range(3):
            for gx in range(3):
                r = self.rect().adjusted(gx * 28 + 2, gy * 28 + 2, 0, 0)
                r.setSize(QSize(24, 24))
                p.fillRect(r, ui.C_ACCENT if (gx, gy) == (self.ax, self.ay) else ui.C_CELL)
        p.end()


class CanvasDialog(QDialog):
    def __init__(self, parent, w, h, has_alpha, bytes_per_pixel=4, limit=None):
        super().__init__(parent)
        self.setWindowTitle("Canvas Size")
        self.w0, self.h0 = w, h
        self.limit = max_pixels(bytes_per_pixel) if limit is None else limit
        lay = QVBoxLayout(self)
        lay.addWidget(_heading(f"Canvas  (now {w} × {h} px)"))
        g = QGridLayout()
        self.sw = _spin(1, max(MAX_SIDE, w), w, " px")
        self.sh = _spin(1, max(MAX_SIDE, h), h, " px")
        g.addWidget(CrispLabel("Width:"), 0, 0)
        g.addWidget(self.sw, 0, 1)
        g.addWidget(CrispLabel("Height:"), 1, 0)
        g.addWidget(self.sh, 1, 1)
        g.addWidget(CrispLabel("Anchor:"), 0, 2)
        self.anchor = AnchorGrid()
        g.addWidget(self.anchor, 0, 3, 3, 1)
        lay.addLayout(g)
        self.transparent = ui.CheckBox("Fill new area with transparency (else colour 2)")
        self.transparent.setChecked(has_alpha)
        lay.addWidget(self.transparent)
        self.why_label = CrispLabel("")
        lay.addWidget(self.why_label)
        self.buttons = _buttons(self)
        lay.addWidget(self.buttons)
        self.sw.valueChanged.connect(self._changed)
        self.sh.valueChanged.connect(self._changed)
        self._changed()

    def refusal(self):
        return too_big(self.sw.value(), self.sh.value(), self.w0, self.h0, self.limit)

    def _changed(self, *_a):
        why = self.refusal()
        self.why_label.setText(why or "")
        self.why_label.setVisible(bool(why))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not why)

    def accept(self):
        if self.refusal():
            return
        super().accept()

    def values(self):
        return dict(w=self.sw.value(), h=self.sh.value(), ax=self.anchor.ax, ay=self.anchor.ay,
                    transparent=self.transparent.isChecked())


class QualityDialog(QDialog):
    def __init__(self, parent, fmt_label, quality, lossless=False):
        super().__init__(parent)
        self.setWindowTitle(f"{fmt_label} Quality")
        lay = QVBoxLayout(self)
        lay.addWidget(CrispLabel(f"Quality of the {fmt_label} file (higher = sharper and bigger):"))
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(1, 100)
        self.slider.setValue(int(quality))
        self.spin = _spin(1, 100, int(quality))
        self.slider.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self.slider.setValue)
        row.addWidget(self.slider, 1)
        row.addWidget(self.spin)
        lay.addLayout(row)
        self.lossless = None
        if lossless:
            self.lossless = ui.CheckBox("Lossless (exact pixels, bigger file)")
            self.lossless.toggled.connect(lambda on: (self.slider.setEnabled(not on), self.spin.setEnabled(not on)))
            lay.addWidget(self.lossless)
            if int(quality) >= 100:
                self.lossless.setChecked(True)
        lay.addWidget(_buttons(self, "Save"))
        self.setMinimumWidth(380)

    def value(self):
        if self.lossless is not None and self.lossless.isChecked():
            return 100
        return self.spin.value()


class AspectDialog(QDialog):
    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle("Custom Aspect Ratio")
        lay = QVBoxLayout(self)
        lay.addWidget(CrispLabel("Width : height, for example 5:4, 21:9 or 1.85"))
        self.edit = QLineEdit(text)
        lay.addWidget(self.edit)
        lay.addWidget(_buttons(self))
        self.edit.selectAll()


SHORTCUTS = [
    ("Crop", [
        ("C", "Crop tool (starts from the selection if there is one)"),
        ("Drag handle / edge", "resize; Shift keeps proportions, Alt from the centre, Ctrl no snapping"),
        ("Drag inside / outside", "move / draw a new crop rectangle"),
        ("Arrows, Shift+arrows", "move 1 px / 10 px"),
        ("Alt+arrows", "move the active edge (last dragged; Tab picks another handle)"),
        ("Enter, double-click", "apply the crop (exact pixels)"),
        ("Esc", "leave crop without cropping"),
        ("Ctrl+Z / Ctrl+Y while cropping", "step back / forward through rectangle changes"),
        ("Ctrl+Shift+X", "crop to the selection right away"),
        ("Ctrl+Shift+T", "auto-crop: trim uniform borders"),
    ]),
    ("View", [
        ("Wheel", "zoom around the pointer (rests on 100 % and fit)"),
        ("Shift+wheel / Ctrl+wheel", "scroll sideways / up and down"),
        ("Space+drag, middle drag", "pan"),
        ("Ctrl+0 / Ctrl+1", "fit to window / actual size (1 picture px = 1 screen px)"),
        ("Ctrl+plus / Ctrl+minus", "zoom in / out"),
        ("Ctrl+G", "pixel grid (from 600 %)"),
        ("F11", "full screen"),
    ]),
    ("Tools", [
        ("S / F", "rectangle / free-form selection"),
        ("P / B / H / E", "pencil / brush / highlighter / eraser"),
        ("L / A / R / O", "line / arrow / rectangle / ellipse (Shift: 45° / square)"),
        ("T / G / I", "text / fill / colour picker"),
        ("U / M", "blur / pixelate a rectangle"),
        ("X / D", "swap colours / black and white"),
        ("Right mouse button", "draw with colour 2"),
    ]),
    ("Edit", [
        ("Ctrl+Z / Ctrl+Y", "undo / redo"),
        ("Ctrl+C / Ctrl+X / Ctrl+V", "copy (whole picture without a selection) / cut / paste as a movable piece"),
        ("Ctrl+V on a new canvas", "the clipboard picture becomes the picture"),
        ("Ctrl+drag a selection", "move a copy"),
        ("Arrows", "nudge the selection; Enter places it"),
        ("Del", "clear the selection to colour 2"),
        ("Ctrl+A / Ctrl+D", "select all / deselect"),
        ("Ctrl+Shift+C", "copy the whole picture"),
    ]),
]


class ShortcutsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Paint Keyboard Shortcuts")
        lay = QHBoxLayout(self)
        cols = [QVBoxLayout(), QVBoxLayout()]
        for i, (title, rows) in enumerate(SHORTCUTS):
            col = cols[0 if i in (0, 1) else 1]
            col.addWidget(_heading(title))
            g = QGridLayout()
            g.setHorizontalSpacing(14)
            for r, (k, d) in enumerate(rows):
                kl = CrispLabel(k)
                kl.setStyleSheet("color:%s" % ui.T["link"])
                dl = CrispLabel(d)
                dl.setWordWrap(True)
                g.addWidget(kl, r, 0, Qt.AlignmentFlag.AlignTop)
                g.addWidget(dl, r, 1)
            g.setColumnStretch(1, 1)
            col.addLayout(g)
            col.addSpacing(10)
        for c in cols:
            c.addStretch(1)
            lay.addLayout(c, 1)
        self.resize(980, 560)


PAINT_FEATURES = (
    "Exact, lossless cropping with aspect presets, snapping, and edge-by-edge keyboard nudging",
    "Freehand pencil, brush, non-stacking highlighter, eraser, fill, picker, text, and shapes",
    "Blur and pixelate region tools, rotate/flip, resize/skew, canvas size, and pixel grid",
    "One-key screenshot finish (Ctrl+Enter): apply pending edits, save, copy, and close",
)

PAINT_SHORTCUTS = (
    ("Ctrl+N / Ctrl+Alt+N", "New canvas / new from clipboard"),
    ("Ctrl+O / Ctrl+S / Ctrl+Shift+S", "Open / save / save as"),
    ("Ctrl+Enter / Ctrl+Shift+Enter", "Save, copy and close / save and copy"),
    ("Ctrl+Z / Ctrl+Y", "Undo / redo (also Ctrl+Shift+Z)"),
    ("Ctrl+X / Ctrl+C / Ctrl+V", "Cut / copy / paste (Ctrl+Shift+C: whole picture)"),
    ("Ctrl+A / Ctrl+D / Del", "Select all / deselect / clear selection"),
    ("C", "Crop tool (Enter applies, Esc leaves, Tab picks handle)"),
    ("Ctrl+Shift+X / Ctrl+Shift+T", "Crop to selection / auto-crop uniform borders"),
    ("Ctrl+W / Ctrl+Shift+W", "Resize and skew / canvas size"),
    ("Ctrl+R / Ctrl+L / Ctrl+Shift+I", "Rotate right 90° / rotate left 90° / invert colours"),
    ("S / F / P / B / H / E", "Rect / lasso / pencil / brush / highlighter / eraser"),
    ("L / A / R / O / T / G / I", "Line / arrow / rectangle / ellipse / text / fill / picker"),
    ("U / M / X / D", "Blur / pixelate / swap colours / black and white"),
    ("Ctrl++ / Ctrl+- / Ctrl+0 / Ctrl+1", "Zoom in / zoom out / fit to window / 100%"),
    ("Ctrl+G / F11 / F1", "Pixel grid (at 600%+) / full screen / all shortcuts"),
    ("Ctrl+Q", "Exit"),
)


class AboutDialog(_nabout.AboutDialog):
    def __init__(self, parent=None, icon=None):
        if icon is None and parent is not None:
            icon = parent.windowIcon()
        super().__init__(
            parent=parent,
            title="Paint",
            summary="A crisp picture editor built around exact, lossless cropping and fast screenshot markup.",
            features=PAINT_FEATURES,
            shortcuts=PAINT_SHORTCUTS,
            icon=icon,
            extra="Press F1 anytime for the full tool, crop, and mouse shortcut reference.",
            which="apps",
        )

