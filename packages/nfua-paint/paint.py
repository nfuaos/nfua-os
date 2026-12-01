#!/usr/bin/env python3
"""Paint - a minimalist picture editor for this Xfce/X11 desktop (PyQt6).

    paint.py [picture]          open a picture
    paint.py --clipboard        start with the picture on the clipboard
    paint.py --crop [picture]   open straight into the crop tool
    paint.py --status | --get KEY | --set KEY=VALUE    read / change the settings (README: Settings from outside)
    paint.py --keys [--json]    the settable keys (key, values, default, what it does); no window

The core is cropping (see croptool.py); README.md lists everything."""

import json
import os
import sys
import weakref
import time
import traceback

T0 = time.perf_counter()
HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import wire  # noqa: E402,F401  (puts the library on sys.path)
import cfgcli  # noqa: E402
from nfua_common import winstate  # noqa: E402
from nfua_common.qt import filedialog  # noqa: E402  (Open / Save as: the shell's own dialog through the portal)

if len(sys.argv) > 1 and sys.argv[1] in ("--status", "--get", "--set", "--keys"):
    sys.exit(cfgcli.cli(sys.argv[1:]))      # settings from outside: before Qt is even imported

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl  # noqa: E402
from PyQt6.QtGui import (QAction, QColor, QDesktopServices, QGuiApplication, QIcon, QImage,  # noqa: E402
                         QKeySequence, QPainter)
from PyQt6.QtWidgets import (QApplication, QComboBox, QGridLayout, QHBoxLayout, QMainWindow,  # noqa: E402
                             QSpinBox, QStackedWidget, QStyleFactory, QVBoxLayout, QWidget)

import cropmath as cm  # noqa: E402
import document as D  # noqa: E402
import ops  # noqa: E402
import ui  # noqa: E402
from canvas import CanvasArea, CanvasView, snap_preset  # noqa: E402
from croptool import CropTool, autocrop_image, crop_image  # noqa: E402
from tools import (FillTool, FreehandTool, PickerTool, RegionTool, SelectTool, ShapeTool,  # noqa: E402
                   TextTool, apply_region_effect)
from ui import CrispLabel, Menu  # noqa: E402
from nfua_common import theme  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.qt import winstate as qws  # noqa: E402
from widgets import Bar, ColorBox, OptionsBox, Separator, StatusBar, ToolButton  # noqa: E402

APP_NAME = "Paint"
CONFIG = cfgcli.CONFIG
CACHE = cfgcli.paths.cache_dir("paint")
ERROR_LOG = os.path.join(CACHE, "error.log")

DEFAULTS = cfgcli.DEFAULTS

TOOLS = [  # name, icon, label, key
    ("select", "select", "Rectangle selection", "S"), ("free", "lasso", "Free-form selection", "F"),
    ("crop", "crop", "Crop", "C"),
    ("pencil", "pencil", "Pencil", "P"), ("brush", "brush", "Brush", "B"),
    ("highlighter", "highlighter", "Highlighter", "H"), ("eraser", "eraser", "Eraser", "E"),
    ("fill", "fill", "Fill with colour", "G"), ("text", "text", "Text", "T"), ("picker", "picker", "Colour picker", "I"),
    ("line", "line", "Line", "L"), ("arrow", "arrow", "Arrow", "A"), ("rect", "rect", "Rectangle", "R"),
    ("ellipse", "ellipse", "Ellipse", "O"),
    ("blur", "blur", "Blur a rectangle", "U"), ("pixelate", "pixelate", "Pixelate a rectangle", "M"),
]
# tool box order, two per row (XP Paint's layout: selections on top, shapes below)
TOOLBOX = ["free", "select", "eraser", "fill", "picker", "crop", "pencil", "brush", "highlighter", "text",
           "line", "arrow", "rect", "ellipse", "blur", "pixelate"]


# ------------------------------------------------------------------ settings
class Settings(dict):
    """The settings.  `_base` is what the file had when we last looked: save() writes only what
    this process changed since (merged into the file as it is now), and refresh() takes in what
    was changed from outside (another window, `paint.py --set`), so nobody writes old values back."""

    def __init__(self):
        super().__init__(cfgcli.load(CONFIG))
        self._base = cfgcli.flatten(json.loads(json.dumps(self)))

    def save(self):
        try:
            flat = cfgcli.flatten(self)
            mine = {k: v for k, v in flat.items() if self._base.get(k, object()) != v}
            merged = cfgcli.merge_write(mine, CONFIG)
        except (OSError, ValueError):
            return
        self._adopt(merged)

    def _adopt(self, disk_flat):
        """Make self = what is on disk (known keys) and remember it as the base."""
        self.clear()
        self.update(cfgcli.load(CONFIG))
        self._base = cfgcli.flatten(json.loads(json.dumps(self)))

    def refresh(self):
        """Take in changes made from outside; returns the list of changed flat keys."""
        disk = cfgcli.flatten(cfgcli.load(CONFIG))
        changed = [k for k, v in disk.items() if self._base.get(k, object()) != v]
        if changed:
            for k in changed:
                if k.startswith("opts."):
                    _o, t, ok = k.split(".", 2)
                    self["opts"].setdefault(t, {})[ok] = disk[k]
                else:
                    self[k] = disk[k]
                self._base[k] = disk[k]
        return changed


def spin(lo, hi, val, suffix="", width=64):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(int(val))
    s.setSuffix(suffix)
    s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    s.setFixedWidth(width)
    s.setKeyboardTracking(False)
    s.setAccelerated(True)
    return s


_dim_labels = weakref.WeakSet()


def label(text):
    lab = CrispLabel(text)
    lab.setStyleSheet("color:%s" % ui.T["dim"])
    _dim_labels.add(lab)
    return lab


# ------------------------------------------------------------------ options bar
class OptionsBar(QStackedWidget):
    """The strip under the tool bar with the active tool's settings."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.pages = {}
        self.setFixedHeight(34)
        self.crop = {}
        self.controls = {}                 # (tool, key) -> spin box / combo, kept in step

    def sync(self, name):
        """The options box changed a setting: show it here too."""
        o = self.win.opts(name)
        for (tool, key), w in self.controls.items():
            if tool != name or key not in o:
                continue
            w.blockSignals(True)
            if isinstance(w, QComboBox):
                i = w.findData(o[key])
                if i >= 0:
                    w.setCurrentIndex(i)
            else:
                w.setValue(int(o[key]))
            w.blockSignals(False)

    def show_for(self, name):
        if name not in self.pages:
            page = Bar("C_TITLE", line_bottom=False)
            lay = QHBoxLayout(page)
            lay.setContentsMargins(6, 2, 10, 2)
            lay.setSpacing(6)
            getattr(self, "_build_" + self._kind(name))(lay, name)
            lay.addStretch(1)
            self.pages[name] = page
            self.addWidget(page)
        self.setCurrentWidget(self.pages[name])

    @staticmethod
    def _kind(name):
        if name in ("pencil", "brush", "highlighter", "eraser", "line", "arrow", "rect", "ellipse"):
            return "size"
        if name in ("blur", "pixelate"):
            return "strength"
        if name in ("select", "free"):
            return "select"
        return name

    def _opt_setter(self, name, key, after=None):
        def f(v):
            self.win.opts(name)[key] = v
            if after:
                after()
            self.win.view.update()
        return f

    def _build_size(self, lay, name):
        o = self.win.opts(name)
        lay.addWidget(label("Size"))
        s = spin(1, 500, o["size"], " px")
        s.valueChanged.connect(self._opt_setter(name, "size", lambda: self.win.optbox.update()))
        s.editingFinished.connect(self.win.view.setFocus)
        lay.addWidget(s)
        self.controls[(name, "size")] = s
        if name in ("rect", "ellipse"):
            lay.addSpacing(10)
            lay.addWidget(label("Style"))
            c = QComboBox()
            modes = [("outline", "Outline"), ("fill", "Filled (colour 1)"), ("both", "Outline + fill (colour 2)")]
            for k, t in modes:
                c.addItem(t, k)
            c.setCurrentIndex([k for k, _t in modes].index(o.get("mode", "outline")))
            c.currentIndexChanged.connect(lambda i, c=c: self._opt_setter(name, "mode", lambda: self.win.optbox.update())(c.itemData(i)))
            lay.addWidget(c)
            self.controls[(name, "mode")] = c
        if name in ("line", "arrow", "rect", "ellipse"):
            lay.addSpacing(10)
            cb = ui.CheckBox("Smooth edges")
            cb.setChecked(bool(o.get("smooth", True)))
            cb.toggled.connect(self._opt_setter(name, "smooth"))
            lay.addWidget(cb)
            lay.addSpacing(10)
            lay.addWidget(label("Shift: " + ("45° steps" if name in ("line", "arrow") else "square / circle, Alt: from the centre")))
        elif name == "highlighter":
            lay.addSpacing(10)
            lay.addWidget(label("Marks over text without hiding it; one stroke never darkens itself."))
        elif name in ("pencil", "brush"):
            lay.addSpacing(10)
            lay.addWidget(label("Right button: colour 2.  Shift: straight horizontal / vertical."))
        elif name == "eraser":
            lay.addSpacing(10)
            lay.addWidget(label("Paints colour 2."))

    def _build_strength(self, lay, name):
        o = self.win.opts(name)
        lay.addWidget(label("Blur radius" if name == "blur" else "Block size"))
        s = spin(1 if name == "blur" else 2, 200, o["size"], " px")
        self.controls[(name, "size")] = s
        s.valueChanged.connect(self._opt_setter(name, "size", lambda: self.win.optbox.update()))
        s.editingFinished.connect(self.win.view.setFocus)
        lay.addWidget(s)
        lay.addSpacing(10)
        lay.addWidget(label("Drag a rectangle over what should be hidden."))
        b = ToolButton(None, "Apply to the selection", size=26, text="Apply to selection")
        b.clicked.connect(lambda: self.win.effect_selection(name))
        lay.addSpacing(10)
        lay.addWidget(b)
        self.__dict__["effect_btn_" + name] = b

    def _build_text(self, lay, name):
        o = self.win.opts("text")
        lay.addWidget(label("Size"))
        s = spin(4, 1000, o["size"], " px")
        self.controls[("text", "size")] = s
        s.valueChanged.connect(self._opt_setter("text", "size", lambda: self.win.optbox.update()))
        lay.addWidget(s)
        for key, txt in (("bold", "Bold"), ("italic", "Italic"), ("smooth", "Smooth"), ("opaque", "Background (colour 2)")):
            cb = ui.CheckBox(txt)
            cb.setChecked(bool(o.get(key)))
            cb.toggled.connect(self._opt_setter("text", key))
            cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lay.addSpacing(6)
            lay.addWidget(cb)
        lay.addSpacing(10)
        lay.addWidget(label(ui.family() + ".  Ctrl+Enter or click outside places the text."))

    def _build_fill(self, lay, name):
        o = self.win.opts("fill")
        lay.addWidget(label("Tolerance"))
        s = spin(0, 100, o["tol"], " %")
        self.controls[("fill", "tol")] = s
        s.valueChanged.connect(self._opt_setter("fill", "tol", lambda: self.win.optbox.update()))
        s.editingFinished.connect(self.win.view.setFocus)
        lay.addWidget(s)

    def _build_picker(self, lay, name):
        lay.addWidget(label("Left click: colour 1, right click: colour 2."))

    def _build_select(self, lay, name):
        for text, tip, slot in (("Crop to selection", "Ctrl+Shift+X", self.win.crop_to_selection),
                                ("Copy", "Ctrl+C", self.win.copy), ("Delete", "Del", self.win.delete),
                                ("Select all", "Ctrl+A", self.win.select_all)):
            b = ToolButton(None, tip, size=26, text=text)
            b.clicked.connect(slot)
            lay.addWidget(b)
        lay.addSpacing(10)
        lay.addWidget(label("Drag to move, Ctrl+drag to move a copy, arrows nudge, Enter places it."))

    def _build_crop(self, lay, name):
        o = self.win.opts("crop")
        c = self.crop
        lay.addWidget(label("Aspect"))
        combo = QComboBox()
        for text, val in cm.ASPECTS:
            combo.addItem(text, val)
        combo.addItem(f"Custom ({o['custom']})...", "custom")
        combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        names = [t for t, _v in cm.ASPECTS]
        combo.setCurrentIndex(names.index(o["aspect"]) if o["aspect"] in names else len(names))
        combo.activated.connect(self.win.crop_aspect_chosen)
        lay.addWidget(combo)
        c["aspect"] = combo
        sw = ToolButton(None, "Swap orientation (portrait / landscape)", size=26, glyph=ui.G_SWAP)
        sw.clicked.connect(self.win.crop_swap)
        lay.addWidget(sw)
        lay.addSpacing(8)
        for key, txt in (("w", "W"), ("h", "H"), ("x", "X"), ("y", "Y")):
            lay.addWidget(label(txt))
            s = spin(0, 1000000, 0, "", 70)
            s.setToolTip({"w": "Width (px)", "h": "Height (px)", "x": "Left edge (px)", "y": "Top edge (px)"}[key])
            s.valueChanged.connect(lambda v, k=key: self.win.crop_field(k, v))
            s.editingFinished.connect(self.win.view.setFocus)
            lay.addWidget(s)
            c[key] = s
            if key == "h":
                lay.addSpacing(8)
        lay.addSpacing(8)
        ac = ToolButton("autocrop", "Auto-crop: fit the rectangle to the content, without uniform borders "
                        "(black bars, empty margins).  Ctrl+Shift+T crops right away.", size=26, text="Auto-crop")
        ac.clicked.connect(self.win.crop_auto)
        lay.addWidget(ac)
        lay.addWidget(label("Tolerance"))
        t = spin(0, 100, o["tol"], " %", 56)
        t.setToolTip("How different a border pixel may be from the border colour (0 = exactly the same)")
        t.valueChanged.connect(self._opt_setter("crop", "tol"))
        t.editingFinished.connect(self.win.view.setFocus)
        lay.addWidget(t)
        c["tol"] = t
        lay.addSpacing(8)
        snap = ui.CheckBox("Snap")
        snap.setToolTip("Edges snap to the picture borders and to straight edges in the picture (hold Ctrl to "
                        "drag freely)")
        snap.setChecked(bool(o.get("snap", True)))
        snap.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        snap.toggled.connect(self.win.crop_snap)
        lay.addWidget(snap)
        lay.addStretch(1)
        ok = ToolButton(None, "Crop (Enter)", size=26, glyph=ui.G_CHECK, text="Crop")
        ok.clicked.connect(lambda: self.win.tool("crop").apply())
        cancel = ToolButton(None, "Leave without cropping (Esc)", size=26, glyph=ui.G_CANCEL, text="Cancel")
        cancel.clicked.connect(lambda: self.win.tool("crop").cancel())
        lay.addWidget(ok)
        lay.addWidget(cancel)

    def crop_values(self, rect, W, H):
        c = self.crop
        if not c:
            return
        x0, y0, x1, y1 = rect
        for key, val, hi in (("w", x1 - x0, W), ("h", y1 - y0, H), ("x", x0, W - 1), ("y", y0, H - 1)):
            s = c[key]
            s.blockSignals(True)
            s.setRange(0 if key in "xy" else 1, max(1, hi))
            s.setValue(val)
            s.blockSignals(False)


# ------------------------------------------------------------------ main window
class MainWindow(QMainWindow):
    def __init__(self, app, doc):
        super().__init__()
        self.app = app
        self.s = app.settings
        self.color1 = QColor(self.s["color1"])
        self.color2 = QColor(self.s["color2"])
        self.doc = doc
        self.file_size = None
        self._prev_tool = "brush"
        self._tool_name = None
        self._note = ""
        self.setAcceptDrops(True)
        self.setWindowIcon(app.icon)
        self.view = CanvasView(self, doc)
        self.view.grid = bool(self.s.get("grid"))
        self.tools = {}
        self._build()
        self._attach_doc(doc)
        self.set_tool(self.s.get("tool") if self.s.get("tool") in dict((t[0], 1) for t in TOOLS)
                      and self.s.get("tool") != "crop" else "brush")
        self.update_title()

    # ---------------------------------------------------------------- building
    def _build(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        # top strip: undo / redo, rotate / resize, then the active tool's settings
        self.toolbar = Bar("C_TITLE")
        self.toolbar.setFixedHeight(36)
        tl = QHBoxLayout(self.toolbar)
        tl.setContentsMargins(4, 1, 0, 1)
        tl.setSpacing(1)
        self.btn_undo = ToolButton(None, "Undo (Ctrl+Z)", glyph=ui.G_UNDO, size=32)
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo = ToolButton(None, "Redo (Ctrl+Y)", glyph=ui.G_UNDO, size=32)
        self.btn_redo.clicked.connect(self.redo)
        self.btn_redo.paintEvent = self._mirrored_paint(self.btn_redo)
        tl.addWidget(self.btn_undo)
        tl.addWidget(self.btn_redo)
        tl.addWidget(Separator())
        rot = Menu(self)
        for text, fn in (("Rotate right 90\u00b0", lambda: self.rotate(90)),
                         ("Rotate left 90\u00b0", lambda: self.rotate(270)),
                         ("Rotate 180\u00b0", lambda: self.rotate(180)), (None, None),
                         ("Flip horizontal", lambda: self.flip(True)), ("Flip vertical", lambda: self.flip(False))):
            if text is None:
                rot.addSeparator()
            else:
                rot.addAction(text).triggered.connect(fn)
        self.btn_rotate = ToolButton("rotate", "Rotate or flip", menu=rot, size=32)
        tl.addWidget(self.btn_rotate)
        b = ToolButton("resize", "Resize and skew (Ctrl+W)", size=32)
        b.clicked.connect(self.resize_dialog)
        tl.addWidget(b)
        tl.addWidget(Separator())
        self.options = OptionsBar(self)
        tl.addWidget(self.options, 1)
        v.addWidget(self.toolbar)
        # middle: tool box on the left (2 columns, like XP Paint), the picture
        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        box = Bar("C_TITLE", line_bottom=False)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(5, 6, 5, 6)
        bl.setSpacing(6)
        grid = QGridLayout()
        grid.setSpacing(2)
        grid.setContentsMargins(0, 0, 0, 0)
        self.tool_buttons = {}
        meta = {t[0]: t for t in TOOLS}
        for i, name in enumerate(TOOLBOX):
            _n, icon, text, key = meta[name]
            b = ToolButton(icon, f"{text} ({key})", checkable=True, size=32)
            b.clicked.connect(lambda _c=False, n=name: self.set_tool(n))
            grid.addWidget(b, i // 2, i % 2)
            self.tool_buttons[name] = b
        bl.addLayout(grid)
        self.optbox = OptionsBox(self, 2 * 32 + 2)
        self.optbox.changed.connect(self._optbox_changed)
        bl.addWidget(self.optbox)
        bl.addStretch(1)
        box.setFixedWidth(2 * 32 + 2 + 10)
        mid.addWidget(box)
        sep = Bar("C_LINE", line_bottom=False)
        sep.setFixedWidth(1)
        mid.addWidget(sep)
        self.area = CanvasArea(self.view)
        mid.addWidget(self.area, 1)
        v.addLayout(mid, 1)
        # colour box along the bottom
        cb = Bar("C_TITLE", line_bottom=False)
        cb.setFixedHeight(46)
        cl = QHBoxLayout(cb)
        cl.setContentsMargins(6, 3, 6, 3)
        cl.setSpacing(8)
        pal = self.s.get("palette") or []
        from widgets import PALETTE
        if (not isinstance(pal, list) or len(pal) != len(PALETTE)
                or not all(isinstance(c, str) and QColor(c).isValid() for c in pal)):
            pal = list(PALETTE)
        self.colorbox = ColorBox(self, pal)
        self.colorbox.pick.connect(self.set_color)
        self.colorbox.edit.connect(self.edit_color)
        self.colorbox.edit_swatch.connect(self.edit_swatch)
        cl.addWidget(self.colorbox)
        ec = ToolButton(None, "Edit colours: pick any colour for colour 1", size=30, text="Edit colours...")
        ec.clicked.connect(lambda: self.edit_color(1))
        cl.addWidget(ec)
        cl.addStretch(1)
        top_line = Bar("C_LINE", line_bottom=False)
        top_line.setFixedHeight(1)
        v.addWidget(top_line)
        v.addWidget(cb)
        self.status = StatusBar(self)
        self.status.minus.clicked.connect(lambda: self.view.zoom_step(-1))
        self.status.plus.clicked.connect(lambda: self.view.zoom_step(1))
        self.status.slider.zoomed.connect(lambda z: self.view.set_zoom(snap_preset(z)))
        self.status.zoom_menu.connect(self.zoom_menu)
        self.status.setVisible(bool(self.s.get("statusbar", True)))
        v.addWidget(self.status)
        self.setCentralWidget(central)
        self.view.zoomChanged.connect(self._zoom_changed)
        self.view.cursorMoved.connect(self._cursor_moved)
        self._build_menus()
        self._zoom_changed(self.view.zoom)

    def _optbox_changed(self, name):
        self.options.sync(name)
        self.view.update()

    def _mirrored_paint(self, btn):
        orig = btn.paintEvent

        def paint(ev):
            # redo = undo glyph mirrored
            p = QPainter(btn)
            r = btn.rect()
            if btn.isDown():
                p.fillRect(r, ui.C_PRESS)
            elif btn._hover and btn.isEnabled():
                p.fillRect(r, ui.C_HOVER)
            col = ui.C_TEXT if btn.isEnabled() else ui.C_DIS
            ui.draw_glyph(p, ui.G_UNDO, r.width() / 2, r.height() / 2, 16, col, mirror=True)
            p.end()
        del orig
        return paint

    def _act(self, menu, text, slot, keys=None, checkable=False, checked=False, name=None):
        a = QAction(text, self)
        if keys:
            if isinstance(keys, (list, tuple)):
                a.setShortcuts([QKeySequence(k) for k in keys])
            else:
                a.setShortcut(QKeySequence(keys))
        a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _c=False: slot())
        menu.addAction(a)
        self.addAction(a)
        if name:
            setattr(self, "act_" + name, a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        m = Menu("&File", self)
        mb.addMenu(m)
        self._act(m, "&New", self.new, "Ctrl+N")
        self._act(m, "New from &clipboard", self.new_from_clipboard, "Ctrl+Alt+N")
        self._act(m, "&Open...", self.open_dialog, "Ctrl+O")
        self.recent_menu = m.submenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        self._act(m, "&Save", self.save, "Ctrl+S")
        self._act(m, "Save &as...", self.save_as, "Ctrl+Shift+S")
        m.addSeparator()
        self._act(m, "Save, copy and &close", lambda: self.finish(True), ["Ctrl+Return", "Ctrl+Enter"])
        self._act(m, "Save and copy", lambda: self.finish(False), ["Ctrl+Shift+Return", "Ctrl+Shift+Enter"])
        self._act(m, "Copy picture to clipboard", self.copy_whole, "Ctrl+Shift+C")
        self._act(m, "Show in folder", self.show_in_folder, None, name="show_folder")
        m.addSeparator()
        self._act(m, "E&xit", self.close, "Ctrl+Q")

        m = Menu("&Edit", self)
        mb.addMenu(m)
        self.act_undo = self._act(m, "&Undo", self.undo, "Ctrl+Z")
        self.act_redo = self._act(m, "&Redo", self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        m.addSeparator()
        self._act(m, "Cu&t", self.cut, "Ctrl+X")
        self._act(m, "&Copy", self.copy, "Ctrl+C")
        self._act(m, "&Paste", self.paste, "Ctrl+V")
        self._act(m, "Paste from file...", self.paste_from_file)
        self._act(m, "&Delete selection", self.delete, "Del")
        m.addSeparator()
        self._act(m, "Select &all", self.select_all, "Ctrl+A")
        self._act(m, "Deselect", self.deselect, "Ctrl+D")

        m = Menu("&Image", self)
        mb.addMenu(m)
        self._act(m, "&Crop...", lambda: self.set_tool("crop"))
        self._act(m, "Crop to selection", self.crop_to_selection, "Ctrl+Shift+X")
        self._act(m, "&Auto-crop (trim borders)", self.auto_crop_now, "Ctrl+Shift+T")
        m.addSeparator()
        self._act(m, "&Resize and skew...", self.resize_dialog, "Ctrl+W")
        self._act(m, "Canvas si&ze...", self.canvas_dialog, "Ctrl+Shift+W")
        m.addSeparator()
        self._act(m, "Rotate right 90°", lambda: self.rotate(90), "Ctrl+R")
        self._act(m, "Rotate left 90°", lambda: self.rotate(270), "Ctrl+L")
        self._act(m, "Rotate 180°", lambda: self.rotate(180))
        self._act(m, "Flip horizontal", lambda: self.flip(True))
        self._act(m, "Flip vertical", lambda: self.flip(False))
        m.addSeparator()
        self._act(m, "&Blur selection", lambda: self.effect_selection("blur"))
        self._act(m, "&Pixelate selection", lambda: self.effect_selection("pixelate"))
        self._act(m, "&Invert colours", self.invert, "Ctrl+Shift+I")

        m = Menu("&View", self)
        mb.addMenu(m)
        self._act(m, "Zoom &in", lambda: self.view.zoom_step(1), ["Ctrl++", "Ctrl+=", "Ctrl+PgUp"])
        self._act(m, "Zoom &out", lambda: self.view.zoom_step(-1), ["Ctrl+-", "Ctrl+PgDown"])
        self._act(m, "&Fit to window", self.view.fit, "Ctrl+0")
        self._act(m, "&Actual size (100%)", lambda: self.view.set_zoom(1.0), "Ctrl+1")
        m.addSeparator()
        self._act(m, "Pixel &grid", self.toggle_grid, "Ctrl+G", checkable=True, checked=self.view.grid, name="grid")
        self._act(m, "&Status bar", self.toggle_status, None, checkable=True, checked=bool(self.s.get("statusbar", True)),
                  name="status")
        self._act(m, "F&ull screen", self.toggle_full, "F11")

        m = Menu("&Tools", self)
        mb.addMenu(m)
        for name, _icon, text, key in TOOLS:
            self._act(m, text, lambda n=name: self.set_tool(n), key)
            if name in ("crop", "picker", "ellipse"):
                m.addSeparator()
        m.addSeparator()
        self._act(m, "Swap colours", self.swap_colors, "X")
        self._act(m, "Black and white", self.default_colors, "D")
        self._act(m, "Edit colours...", lambda: self.edit_color(1))

        m = Menu("&Help", self)
        mb.addMenu(m)
        self._act(m, "&Keyboard shortcuts", self.show_shortcuts, "F1")
        self._act(m, "&About Paint", self.about)

    # ---------------------------------------------------------------- document
    def _attach_doc(self, doc):
        doc.history.connect(self._history)
        doc.reshaped.connect(self._reshaped)
        self._history()
        self._reshaped(None)

    def set_document(self, doc):
        for t in set(self.tools.values()):
            if t is not self.view.tool:
                t.image_reshaped()
        if self.view.tool is not None:
            self.view.tool.cancel()
        try:
            self.doc.history.disconnect(self._history)
            self.doc.reshaped.disconnect(self._reshaped)
        except TypeError:
            pass
        self.doc = doc
        self.view.set_document(doc)
        self._attach_doc(doc)
        if self._tool_name == "crop":
            self.tool("crop").activate()
        self.update_title()

    def _history(self):
        d = self.doc
        self.act_undo.setText("&Undo " + d.undo_name() if d.can_undo() else "&Undo")
        self.act_redo.setText("&Redo " + d.redo_name() if d.can_redo() else "&Redo")
        self.btn_undo.setToolTip(f"Undo {d.undo_name()} (Ctrl+Z)" if d.can_undo() else "Undo (Ctrl+Z)")
        self.btn_redo.setToolTip(f"Redo {d.redo_name()} (Ctrl+Y)" if d.can_redo() else "Redo (Ctrl+Y)")
        self.btn_undo.setEnabled(d.can_undo() or self._tool_can_undo())
        self.btn_redo.setEnabled(d.can_redo() or self._tool_name == "crop")
        self.update_title()

    def _tool_can_undo(self):
        t = self.view.tool
        return t is not None and bool(getattr(t, "hist", None) or getattr(t, "float", None) is not None)

    def _reshaped(self, _shift):
        img = self.doc.image
        self.status.set(size_text=f"{img.width()} × {img.height()} px")
        self.selection_changed()

    def update_title(self):
        name = os.path.basename(self.doc.path) if self.doc.path else "Untitled"
        self.setWindowTitle(("*" if self.doc.modified else "") + f"{name} - {APP_NAME}")
        fs = ""
        if self.doc.path:
            try:
                n = os.path.getsize(self.doc.path)
                fs = _human(n)
            except OSError:
                fs = ""
        self.status.set(file_text=fs)
        self.act_show_folder.setEnabled(bool(self.doc.path))

    # ---------------------------------------------------------------- tools
    def tool(self, name):
        if name == "free":
            name = "select"
        t = self.tools.get(name)
        if t is None:
            if name == "select":
                t = SelectTool(self)
            elif name == "crop":
                t = CropTool(self)
                o = self.opts("crop")
                t.snap_on = bool(o.get("snap", True))
                t.portrait = bool(o.get("portrait"))
                t.aspect_choice = self._aspect_value(o["aspect"])
            elif name in FreehandTool.KINDS:
                t = FreehandTool(self, name)
            elif name in ShapeTool.LABELS:
                t = ShapeTool(self, name)
            elif name == "text":
                t = TextTool(self)
            elif name == "fill":
                t = FillTool(self)
            elif name == "picker":
                t = PickerTool(self)
            elif name in ("blur", "pixelate"):
                t = RegionTool(self, name)
            self.tools[name] = t
        return t

    def opts(self, name):
        return self.s["opts"].setdefault(name, {"size": 3})

    def set_tool(self, name):
        cur = self.view.tool
        t = self.tool(name)
        if name == self._tool_name and cur is t:
            return
        if self._tool_name not in (None, "picker", "crop"):
            self._prev_tool = self._tool_name
        keep_marquee = name in ("crop", "blur", "pixelate", "select", "free")
        if cur is not None and cur is not t and cur.name == "select" and keep_marquee:
            cur.stamp()                        # the marquee stays for crop / effects
            self.view.tool = None
        if cur is t:
            t.commit()                         # rectangle <-> free-form selection
        if name in ("select", "free"):
            t.mode = "free" if name == "free" else "rect"
        self._tool_name = name
        self.view.set_tool(t)
        for n, b in self.tool_buttons.items():
            b.setChecked(n == name)
        self.options.show_for(name)
        self.optbox.set_tool(name)
        if name != "crop":
            self.s["tool"] = name
        self.status_note("")
        self.selection_changed()
        self._history()
        self.view.setFocus()

    def back_to_previous_tool(self):
        self.set_tool(self._prev_tool or "brush")

    def leave_crop(self):
        self.set_tool(self._prev_tool if self._prev_tool not in (None, "crop") else "brush")

    def selection_rect(self):
        t = self.tools.get("select")
        return t.selection_rect() if t is not None else None

    def drop_selection(self):
        t = self.tools.get("select")
        if t is not None:
            t.stamp()
            t.sel = None
            t.path = None

    def selection_changed(self):
        if self._tool_name == "crop":
            return
        r = self.selection_rect()
        self.status.set(sel_text=f"{r.width()} × {r.height()} px" if r is not None and not r.isEmpty() else "")
        self._history()

    def crop_changed(self, rect):
        x0, y0, x1, y1 = rect
        img = self.doc.image
        self.status.set(sel_text=f"{x1 - x0} × {y1 - y0} px")
        self.options.crop_values(rect, img.width(), img.height())
        self._history()

    def status_note(self, text):
        self.status.set(note=text)

    # ---- crop options
    def _aspect_value(self, name):
        for text, val in cm.ASPECTS:
            if text == name:
                return val
        a = cm.parse_aspect(self.opts("crop").get("custom", ""))
        return a if a else None

    def crop_aspect_chosen(self, index):
        combo = self.options.crop["aspect"]
        data = combo.itemData(index)
        o = self.opts("crop")
        if data == "custom":
            from dialogs import AspectDialog
            dlg = AspectDialog(self, o.get("custom", "5:4"))
            if dlg.exec() != dlg.DialogCode.Accepted or cm.parse_aspect(dlg.edit.text()) is None:
                names = [t for t, _v in cm.ASPECTS]
                combo.setCurrentIndex(names.index(o["aspect"]) if o["aspect"] in names else len(names))
                self.view.setFocus()
                return
            o["custom"] = dlg.edit.text().strip()
            o["aspect"] = "Custom"
            combo.setItemText(combo.count() - 1, f"Custom ({o['custom']})...")
            val = cm.parse_aspect(o["custom"])
        else:
            o["aspect"] = combo.itemText(index)
            val = data
        self.tool("crop").set_aspect(val)
        self.view.setFocus()

    def crop_swap(self):
        t = self.tool("crop")
        o = self.opts("crop")
        o["portrait"] = not t.portrait
        if t.aspect_choice is None:
            # free: turn the rectangle itself around its centre
            x0, y0, x1, y1 = t.rect
            cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
            w, h = y1 - y0, x1 - x0
            img = self.doc.image
            w, h = min(w, img.width()), min(h, img.height())
            nx = max(0, min(img.width() - w, cx - w // 2))
            ny = max(0, min(img.height() - h, cy - h // 2))
            t.set_rect((nx, ny, nx + w, ny + h))
        else:
            t.set_aspect(t.aspect_choice, not t.portrait)
        self.view.setFocus()

    def crop_field(self, key, value):
        if self._tool_name == "crop":
            self.tool("crop").set_field(key, value)

    def crop_auto(self):
        t = self.tool("crop")
        if not t.auto_crop(self.opts("crop")["tol"]):
            self.status_note("Auto-crop: no uniform border found at this tolerance.")
        else:
            self.status_note("Auto-crop: rectangle fitted to the content. Enter crops.")
        self.view.setFocus()

    def crop_snap(self, on):
        self.opts("crop")["snap"] = bool(on)
        self.tool("crop").snap_on = bool(on)

    def crop_to_selection(self):
        r = self.selection_rect()
        if r is None or r.isEmpty():
            self.set_tool("crop")
            return
        self.commit_tools()
        r = r.intersected(self.doc.image.rect())
        if r.isEmpty():
            return
        self.drop_selection()
        crop_image(self.doc, (r.left(), r.top(), r.right() + 1, r.bottom() + 1))
        self.selection_changed()

    def auto_crop_now(self):
        self.commit_tools()
        if self._tool_name == "crop":
            self.crop_auto()
            return
        tb = autocrop_image(self.doc, self.opts("crop")["tol"])
        if tb is None:
            self.status_note("Auto-crop: no uniform border to trim.")
        else:
            self.status_note(f"Auto-crop: trimmed to {tb[2] - tb[0]} × {tb[3] - tb[1]} px.")

    # ---------------------------------------------------------------- colours
    def set_color(self, slot, color):
        c = QColor(color)
        if slot == 1:
            self.color1 = c
        else:
            self.color2 = c
        self.s["color1"], self.s["color2"] = self.color1.name(QColor.NameFormat.HexArgb), \
            self.color2.name(QColor.NameFormat.HexArgb)
        self.colorbox.update()
        self.view.update()

    def swap_colors(self):
        self.color1, self.color2 = self.color2, self.color1
        self.set_color(1, self.color1)

    def default_colors(self):
        self.set_color(1, QColor("#000000"))
        self.set_color(2, QColor("#ffffff"))

    def _color_dialog(self, initial, title):
        from PyQt6.QtWidgets import QColorDialog
        dlg = QColorDialog(initial, self)
        dlg.setWindowTitle(title)
        dlg.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, True)
        dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        for i, c in enumerate(self.colorbox.palette_[:16]):
            QColorDialog.setCustomColor(i, QColor(c))
        return dlg.selectedColor() if dlg.exec() == dlg.DialogCode.Accepted else None

    def edit_color(self, slot):
        c = self._color_dialog(self.color1 if slot == 1 else self.color2, f"Edit colour {slot}")
        if c is not None:
            self.set_color(slot, c)

    def edit_swatch(self, i):
        """Double-click on a palette swatch: change that swatch (kept) and use it as colour 1."""
        c = self._color_dialog(QColor(self.colorbox.palette_[i]), "Edit palette colour")
        if c is None:
            return
        self.colorbox.palette_[i] = c.name(QColor.NameFormat.HexArgb if c.alpha() < 255 else QColor.NameFormat.HexRgb)
        self.s["palette"] = list(self.colorbox.palette_)
        self.set_color(1, c)

    # ---------------------------------------------------------------- edit
    def commit_tools(self):
        t = self.view.tool
        if t is not None and t.name != "crop":
            t.commit()

    def undo(self):
        t = self.view.tool
        if t is not None and t.undo():
            self._history()
            return
        if t is not None and t.name not in ("crop", "select") and t.busy():
            t.cancel()                       # Ctrl+Z mid-stroke / mid-shape / while typing: drop just that
            self._history()
            return
        if self.doc.undo():
            self.status_note("")
        self._history()

    def redo(self):
        t = self.view.tool
        if t is not None and t.redo():
            self._history()
            return
        if t is not None and t.name not in ("crop",):
            t.commit()
        self.doc.redo()

    def _select_tool(self):
        return self.tool("select")

    def copy(self):
        t = self.view.tool
        if isinstance(t, TextTool) and t.editing():
            return
        sel = self.tools.get("select")
        img = sel.pixels() if sel is not None and sel.has_selection() else None
        if img is None:
            self.commit_tools()
            img = self.doc.image
            what = "the whole picture"
        else:
            what = "the selection"
        self._to_clipboard(img)
        self.status_note(f"Copied {what} ({img.width()} × {img.height()} px).")

    def copy_whole(self):
        self.commit_tools()
        self._to_clipboard(self.doc.image)
        img = self.doc.image
        self.status_note(f"Copied the whole picture ({img.width()} × {img.height()} px).")
        Toast.show_for(self, f"Copied  ({img.width()} × {img.height()} px)")

    def _to_clipboard(self, img, path=None):
        """Put the picture (and, for a saved file, its file URL like Snip) on the clipboard."""
        md = PaintMime(img.copy(), path)
        QGuiApplication.clipboard().setMimeData(md)
        self.app.clip_mime = md

    def finish(self, close=True):
        """One key to finish a screenshot edit (Ctrl+Enter): apply a pending crop / text /
        floating piece, save (keeping the format; a picture without a file goes to
        ~/Desktop/Screenshots as Paint_<time>.png), copy the picture + file URL, close.
        Ctrl+Shift+Enter does the same but stays open.  The clipboard survives the close:
        see hold_clipboard()."""
        t = self.view.tool
        if t is not None and t.name == "crop":
            t.apply()
        self.commit_tools()
        doc = self.doc
        fmt = doc.fmt if doc.fmt in D.SAVE_FORMATS else (D.format_for_path(doc.path) if doc.path else None)
        if doc.path and fmt is not None:
            if doc.modified and not self.save():
                return False
        else:
            path = auto_save_path()
            if not self._write(path, "png", None):
                return False
            doc.path, doc.fmt, doc.quality = path, "png", None
            self._add_recent(path)
            self.update_title()
        self._to_clipboard(doc.image, doc.path)
        img = doc.image
        Toast.show_for(self, f"Saved and copied  –  {os.path.basename(doc.path)}  ({img.width()} × {img.height()} px)")
        if close:
            QTimer.singleShot(0, self.close)
        return True

    def cut(self):
        sel = self.tools.get("select")
        if sel is None or not sel.has_selection():
            return
        self.copy()
        sel.delete()

    def clipboard_image(self):
        md = QGuiApplication.clipboard().mimeData()
        if md is None:
            return None
        if md.hasImage():
            img = QImage(md.imageData())
            if not img.isNull():
                D.check_image_bounds(img, label="Clipboard")
                return D.normalize(img)
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    try:
                        img, _fmt = D.load_image(u.toLocalFile())
                        return img
                    except D.LoadError:
                        continue
        return None

    def paste(self):
        t = self.view.tool
        if isinstance(t, TextTool) and t.editing():
            txt = QGuiApplication.clipboard().text()
            if txt:
                t.insert(txt)
            return
        try:
            img = self.clipboard_image()
        except D.LoadError as e:
            ui.ask(self, APP_NAME, str(e))
            return
        if img is None:
            self.status_note("The clipboard holds no picture.")
            return
        self.paste_image(img)

    def paste_image(self, img):
        try:
            D.check_image_bounds(img, label="Pasted picture")
        except D.LoadError as e:
            ui.ask(self, APP_NAME, str(e))
            return
        doc = self.doc
        if doc.untouched and not doc.modified:
            # a fresh canvas: the clipboard picture becomes the picture
            if self._tool_name == "crop":
                self.set_tool(self._prev_tool or "brush")
            doc.apply("Paste", lambda _im, i=img: i.copy())
            doc.untouched = False
            self.view.fit_or_actual()
            self.status_note(f"Pasted a {img.width()} × {img.height()} px picture.")
            return
        self.commit_tools()
        W, H = doc.image.width(), doc.image.height()
        if img.width() > W or img.height() > H:
            nw, nh = max(W, img.width()), max(H, img.height())
            bpp = max(4, doc.image.depth() // 8)
            try:
                D.check_dimensions(nw, nh, bpp=bpp, label="Enlarge canvas")
            except D.LoadError as e:
                ui.ask(self, APP_NAME, str(e))
                return
            r = ui.ask(self, APP_NAME, "The picture on the clipboard is larger than the canvas.\n\n"
                       "Do you want the canvas enlarged?", ("Yes", "No", "Cancel"))
            if r == 2:
                return
            if r == 0:
                fill = QColor(self.color2)
                doc.apply("Enlarge canvas", lambda im, w=img.width(), h=img.height(), f=fill: ops.enlarge_to(im, w, h, f))
        if self._tool_name not in ("select", "free"):
            self.set_tool("select")
        # top-left of what is on screen, moved in so the piece fits the canvas when it can
        vis = self.view.visible_img_rect()
        W, H = doc.image.width(), doc.image.height()
        x = max(0, min(vis.left() if not vis.isEmpty() else 0, W - img.width()))
        y = max(0, min(vis.top() if not vis.isEmpty() else 0, H - img.height()))
        self.tool("select").paste(img, QPoint(x, y))

    def paste_from_file(self):
        path = self._file_dialog(False, "Paste from")
        if not path:
            return
        try:
            img, _f = D.load_image(path)
        except D.LoadError as e:
            ui.ask(self, APP_NAME, str(e))
            return
        self.paste_image(img)

    def delete(self):
        sel = self.tools.get("select")
        if sel is not None and self.view.tool is sel and sel.delete():
            return
        if sel is not None and sel.has_selection():
            sel.delete()

    def select_all(self):
        if self._tool_name not in ("select", "free"):
            self.set_tool("select")
        self.tool("select").select_all()

    def deselect(self):
        sel = self.tools.get("select")
        if sel is not None:
            sel.clear()

    def effect_selection(self, kind):
        r = self.selection_rect()
        if r is None or r.isEmpty():
            self.status_note("Select an area first (or drag a rectangle with the Blur / Pixelate tool).")
            return
        sel = self.tools.get("select")
        sel.stamp()
        apply_region_effect(self.doc, kind, r.intersected(self.doc.image.rect()), int(self.opts(kind)["size"]))

    # ---------------------------------------------------------------- image
    def _selection_transform(self, fn, name):
        sel = self.tools.get("select")
        if sel is not None and sel.has_selection() and self.view.tool is sel:
            return sel.transform_float(fn, name)
        return False

    def rotate(self, deg):
        if self._selection_transform(lambda im, d=deg: ops.rotate(im, d), "Rotate selection"):
            return
        self.commit_tools()
        self._leave_crop_for_op()
        names = {90: "Rotate right", 270: "Rotate left", 180: "Rotate 180°"}
        self.doc.apply(names.get(deg, "Rotate"), lambda im, d=deg: ops.rotate(im, d))

    def flip(self, horizontal):
        if self._selection_transform(lambda im, h=horizontal: ops.flip(im, h), "Flip selection"):
            return
        self.commit_tools()
        self._leave_crop_for_op()
        self.doc.apply("Flip horizontal" if horizontal else "Flip vertical", lambda im, h=horizontal: ops.flip(im, h))

    def _leave_crop_for_op(self):
        if self._tool_name == "crop":
            self.set_tool(self._prev_tool or "brush")

    def resize_dialog(self):
        from dialogs import ResizeDialog
        sel = self.tools.get("select")
        on_sel = sel is not None and sel.has_selection() and self.view.tool is sel
        r = sel.selection_rect() if on_sel else None
        w, h = (r.width(), r.height()) if on_sel else (self.doc.image.width(), self.doc.image.height())
        dlg = ResizeDialog(self, w, h, "selection" if on_sel else "picture",
                           bytes_per_pixel=max(4, self.doc.image.depth() // 8))
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        v = dlg.values()
        fill = QColor(self.color2)

        def fn(im, v=v, fill=fill):
            out = ops.resize(im, v["w"], v["h"], v["smooth"])
            if v["skew_h"] or v["skew_v"]:
                out = ops.skew(out, v["skew_h"], v["skew_v"], QColor(0, 0, 0, 0) if on_sel else fill, v["smooth"])
            return out
        if on_sel:
            sel.transform_float(fn, "Resize selection")
            return
        self.commit_tools()
        self._leave_crop_for_op()
        self.doc.apply("Resize", fn)

    def canvas_dialog(self):
        from dialogs import CanvasDialog
        self.commit_tools()
        self._leave_crop_for_op()
        img = self.doc.image
        dlg = CanvasDialog(self, img.width(), img.height(), img.hasAlphaChannel(), bytes_per_pixel=max(4, img.depth() // 8))
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        v = dlg.values()
        fill = QColor(0, 0, 0, 0) if v["transparent"] else QColor(self.color2)
        dx, dy = ops.canvas_offset(img, v["w"], v["h"], v["ax"], v["ay"])
        self.doc.apply("Canvas size", lambda im, v=v, f=fill: ops.canvas_size(im, v["w"], v["h"], v["ax"], v["ay"], f),
                       info={"redo_shift": (-dx, -dy), "undo_shift": (dx, dy)})

    def invert(self):
        sel = self.tools.get("select")
        if sel is not None and sel.has_selection() and self.view.tool is sel:
            sel.transform_float(ops.invert, "Invert selection")
            return
        self.commit_tools()
        self.doc.apply("Invert colours", ops.invert)

    # ---------------------------------------------------------------- view
    def _zoom_changed(self, z):
        self.status.set(zoom_text=f"{z * 100:.0f}%" if z >= 1 else f"{z * 100:.3g}%")
        self.status.slider.set_zoom(z)

    def _cursor_moved(self, pos):
        self.status.set(pos_text=f"{pos[0]}, {pos[1]} px" if pos else "")

    def zoom_menu(self):
        m = Menu(self)
        m.addAction("Fit to window").triggered.connect(self.view.fit)
        m.addSeparator()
        for z in (0.125, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0):
            m.addAction(f"{z * 100:g}%").triggered.connect(lambda _c=False, z=z: self.view.set_zoom(z))
        m.exec(self.status.mapToGlobal(self.status.rect().topRight()) - QRect(0, 0, 200, 300).bottomRight())

    def toggle_grid(self, on):
        self.view.grid = bool(on)
        self.s["grid"] = bool(on)
        self.view.invalidate()

    def toggle_status(self, on):
        self.status.setVisible(bool(on))
        self.s["statusbar"] = bool(on)

    def toggle_full(self):
        if self.isFullScreen():
            self.showMaximized() if self.s.get("maximized") else self.showNormal()
        else:
            self.showFullScreen()

    def show_shortcuts(self):
        from dialogs import ShortcutsDialog
        ShortcutsDialog(self).exec()

    def about(self):
        from dialogs import AboutDialog
        AboutDialog(self, self.app.icon).exec()

    # ---------------------------------------------------------------- files
    def _file_dialog(self, save, title, name=""):
        """Open / Save as through the shell's own file dialog (nfua_common.qt.filedialog: the FileChooser
        portal; Qt's dialog only as the fallback)."""
        start = self.s.get("last_dir") or os.path.expanduser("~/Desktop/Screenshots")
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        if save:
            filters = "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp);;BMP (*.bmp);;TIFF (*.tif *.tiff)"
            fmt = self.doc.fmt if self.doc.fmt in D.SAVE_FORMATS else "png"
            initial = {"png": "PNG", "jpeg": "JPEG", "webp": "WebP", "bmp": "BMP", "tiff": "TIFF"}[fmt]
            r = filedialog.ask("save", self, title, folder=start, name=name, filters=filters, current_filter=initial)
            if r.cancelled or not r.paths:
                return None, None
            orig_path = r.paths[0]
            path = orig_path
            fmt = D.format_for_path(path)
            if fmt is None:
                # the chosen filter's format; a filter that is none of ours (a dialog may add "All
                # files (*)") keeps the picture's own format instead of failing
                by_name = {v[2]: k for k, v in D.SAVE_FORMATS.items()}
                fmt = by_name.get((r.filter or "").split(" ")[0]) or by_name[initial]
                path += D.SAVE_FORMATS[fmt][0][0]
            if path != orig_path and os.path.lexists(path):
                ans = ui.ask(
                    self, APP_NAME,
                    f"{os.path.basename(path)} already exists.\n\nDo you want to replace it?",
                    ("&Replace", "Cancel"), default=1, escape=1,
                )
                if ans != 0:
                    return None, None
            self.s["last_dir"] = os.path.dirname(path)
            return path, fmt
        exts = " ".join("*" + e for e in D.OPEN_EXT)
        path = filedialog.open(self, title, folder=start, filters=f"Pictures ({exts});;All files (*)")
        if path:
            self.s["last_dir"] = os.path.dirname(path)
        return path or None

    def maybe_save(self):
        """True when it is fine to drop the current picture."""
        self.commit_tools()
        if not self.doc.modified:
            return True
        name = os.path.basename(self.doc.path) if self.doc.path else "Untitled"
        r = ui.ask(self, APP_NAME, f"Do you want to save changes to {name}?", ("&Save", "Do&n't Save", "Cancel"))
        if r == 2:
            return False
        if r == 0:
            return self.save()
        return True

    def new(self):
        if not self.maybe_save():
            return
        w, h = self.s.get("new_size") or [1600, 900]
        img = QImage(int(w), int(h), QImage.Format.Format_RGB32)
        img.fill(QColor("#ffffff"))
        self.set_document(D.Document(img))
        self.file_size = None

    def new_from_clipboard(self):
        try:
            img = self.clipboard_image()
        except D.LoadError as e:
            ui.ask(self, APP_NAME, str(e))
            return
        if img is None:
            self.status_note("The clipboard holds no picture.")
            return
        if not self.maybe_save():
            return
        doc = D.Document(img)
        doc.untouched = False
        self.set_document(doc)

    def open_dialog(self):
        path = self._file_dialog(False, "Open")
        if path:
            self.open_path(path)

    def open_path(self, path, ask=True):
        if ask and not self.maybe_save():
            return False
        try:
            doc = D.load_document(path)
        except D.LoadError as e:
            ui.ask(self, APP_NAME, str(e))
            return False
        self.set_document(doc)
        self._add_recent(path)
        return True

    def _add_recent(self, path):
        path = os.path.abspath(path)
        r = [p for p in self.s.get("recent", []) if p != path]
        r.insert(0, path)
        self.s["recent"] = r[:10]

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        items = [p for p in self.s.get("recent", []) if os.path.exists(p)]
        for i, p in enumerate(items):
            m.addAction(f"&{(i + 1) % 10}  {os.path.basename(p)}").triggered.connect(
                lambda _c=False, p=p: self.open_path(p))
        if not items:
            a = m.addAction("(none)")
            a.setEnabled(False)

    def save(self):
        self.commit_tools()
        doc = self.doc
        fmt = doc.fmt if doc.fmt in D.SAVE_FORMATS else None
        if doc.path and fmt is None:
            fmt = D.format_for_path(doc.path)
        if not doc.path or fmt is None:
            return self.save_as()
        if doc.multi_image:
            kind = "multiple pages" if fmt == "tiff" else "multiple frames"
            ans = ui.ask(
                self, APP_NAME,
                f"{os.path.basename(doc.path)} contains {kind}.\n\n"
                "Saving in place will overwrite the file and keep only the first image.",
                ("Save &As...", "&Overwrite", "Cancel"), default=0, escape=2,
            )
            if ans == 0:
                return self.save_as()
            if ans != 1:
                return False
        q = doc.quality if doc.quality is not None else self.s.get(f"{fmt}_quality") if fmt in D.LOSSY else None
        ok = self._write(doc.path, fmt, q)
        if ok:
            doc.multi_image = False
        return ok

    def save_as(self):
        self.commit_tools()
        doc = self.doc
        base = os.path.splitext(os.path.basename(doc.path))[0] if doc.path else "Untitled"
        fmt0 = doc.fmt if doc.fmt in D.SAVE_FORMATS else "png"
        path, fmt = self._file_dialog(True, "Save as", base + D.SAVE_FORMATS[fmt0][0][0])
        if not path:
            return False
        q = None
        if fmt in D.LOSSY:
            from dialogs import QualityDialog
            q0 = doc.quality if (doc.quality is not None and doc.fmt == fmt) else self.s.get(f"{fmt}_quality", 92)
            dlg = QualityDialog(self, D.SAVE_FORMATS[fmt][2], q0, lossless=fmt == "webp")
            if dlg.exec() != dlg.DialogCode.Accepted:
                return False
            q = dlg.value()
            if not (fmt == "webp" and q == 100):
                self.s[f"{fmt}_quality"] = q
        if not self._write(path, fmt, q):
            return False
        doc.path = os.path.abspath(path)
        doc.fmt = fmt
        doc.quality = q
        doc.multi_image = False
        self._add_recent(path)
        self.update_title()
        return True

    def _write(self, path, fmt, quality):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        t0 = time.perf_counter()
        try:
            n = D.save_image(self.doc.image, path, fmt, quality)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            ui.ask(self, APP_NAME, f"Could not save {os.path.basename(path)}.\n\n{e}\n\n"
                                 "The file on disk was not changed.")
            return False
        QApplication.restoreOverrideCursor()
        self.doc.mark_saved()
        self.update_title()
        self.status_note(f"Saved {D.SAVE_FORMATS[fmt][2]}, {_human(n)} in {(time.perf_counter() - t0) * 1000:.0f} ms.")
        return True

    def show_in_folder(self):
        if not self.doc.path:
            return
        from nfua_common import apps
        import subprocess
        argv = apps.run_args("nfua-explorer", "--select", self.doc.path)
        if argv:
            subprocess.Popen(argv, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.doc.path)))

    # ---------------------------------------------------------------- drag and drop
    def dragEnterEvent(self, ev):
        md = ev.mimeData()
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()) or md.hasImage():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        md = ev.mimeData()
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    QTimer.singleShot(0, lambda p=u.toLocalFile(): self.open_path(p))
                    ev.acceptProposedAction()
                    return
        if md.hasImage():
            img = QImage(md.imageData())
            if not img.isNull():
                try:
                    D.check_image_bounds(img, label="Dropped picture")
                    self.paste_image(D.normalize(img))
                except D.LoadError as e:
                    ui.ask(self, APP_NAME, str(e))
                ev.acceptProposedAction()

    # ------------------------------------------------- settings changed from outside
    def watch_settings(self):
        """Follow `paint.py --set` and other windows: when the config file changes, take in the
        new values and apply them through the same code the menus use."""
        from PyQt6.QtCore import QFileSystemWatcher
        os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
        self._cfg_watch = QFileSystemWatcher([os.path.dirname(CONFIG)], self)
        self._cfg_timer = QTimer(self)
        self._cfg_timer.setSingleShot(True)
        self._cfg_timer.setInterval(120)
        self._cfg_timer.timeout.connect(self.follow_settings)
        self._cfg_watch.directoryChanged.connect(lambda _p: self._cfg_timer.start())

    def follow_settings(self):
        for key in self.s.refresh():
            v = cfgcli.flatten(self.s).get(key)
            if key == "grid":
                self.act_grid.setChecked(bool(v))
            elif key == "statusbar":
                self.act_status.setChecked(bool(v))
            elif key == "tool":
                if v != self._tool_name and v in dict((t[0], 1) for t in TOOLS) and v != "crop":
                    self.set_tool(v)
            elif key in ("color1", "color2"):
                c = QColor(v)
                if c.isValid() and c != (self.color1 if key == "color1" else self.color2):
                    self.set_color(1 if key == "color1" else 2, c)
            elif key.startswith("opts."):
                _o, t, ok = key.split(".", 2)
                self.options.sync(t)
                self.optbox.update()

    # ---------------------------------------------------------------- window
    def closeEvent(self, ev):
        if not self.maybe_save():
            ev.ignore()
            return
        if not self.isFullScreen():
            self.s["maximized"] = self.isMaximized()
            if not self.isMaximized():
                g = self.geometry()
                self.s["geometry"] = [g.x(), g.y(), g.width(), g.height()]
        self.s["color1"] = self.color1.name(QColor.NameFormat.HexArgb)
        self.s["color2"] = self.color2.name(QColor.NameFormat.HexArgb)
        self.s.save()
        ev.accept()

    def changeEvent(self, ev):
        super().changeEvent(ev)


def _human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024.0
    return str(n)


# ------------------------------------------------------------------ clipboard
SHOT_DIR = os.environ.get("NFUA_PAINT_SAVE_DIR") or os.environ.get("SNIP_DIR") or \
    os.path.expanduser("~/Desktop/Screenshots")


def auto_save_path():
    """~/Desktop/Screenshots/Paint_YYYYMMDD_HHMMSS.png (Snip's folder), never an existing name."""
    os.makedirs(SHOT_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    n = 0
    while True:
        name = f"Paint_{stamp}{'' if n == 0 else '_' + str(n + 1)}.png"
        path = os.path.join(SHOT_DIR, name)
        if not os.path.exists(path):
            return path
        n += 1


class PaintMime(QMimeData):
    """Clipboard data: the picture, plus the file URL when it is saved.  Notes when
    another program fetched it (the clipboard manager does that right after a copy)."""

    def __init__(self, img, path=None):
        super().__init__()
        self.fetched_at = None
        self.setImageData(img)
        if path:
            self.setUrls([QUrl.fromLocalFile(path)])

    def retrieveData(self, fmt, kind):
        if self.fetched_at is None:
            self.fetched_at = time.monotonic()
        return super().retrieveData(fmt, kind)


class Toast(QWidget):
    """A short dark note near the bottom of the window (stays even while Paint closes)."""
    current = None
    until = 0.0

    def __init__(self, text):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.text = text
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.font_ = ui.ui_font(10)
        self.resize(int(ui.text_width(text, self.font_) + 36), 34)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), ui.C_TOAST_BG)
        p.fillRect(0, 0, 4, self.height(), ui.C_ACCENT)
        p.setPen(ui.C_TOAST_BORDER)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        ui.draw_text(p, self.rect().adjusted(16, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                     self.text, ui.C_TEXT, self.font_)
        p.end()

    @classmethod
    def show_for(cls, win, text, ms=1600):
        if cls.current is not None:
            cls.current.hide()
        t = cls(text)
        g = win.frameGeometry()
        t.move(g.center().x() - t.width() // 2, g.bottom() - t.height() - 90)
        t.show()
        cls.current = t
        cls.until = time.monotonic() + ms / 1000.0
        QTimer.singleShot(ms, t.hide)


def hold_clipboard(qapp, app):
    """After the last window closed: if Paint still owns the clipboard, stay alive (no
    windows) as its owner, like Snip, until something else is copied (at most 12 hours),
    so a copied picture survives closing Paint with every format it was copied in
    (picture + file URL).  Not left to the clipboard history daemon: it restores an item
    that has a file URL as the file only, without the picture data.  Also lets a toast
    finish."""
    cb = QGuiApplication.clipboard()
    mime = getattr(app, "clip_mime", None)
    owns = mime is not None and cb.ownsClipboard()
    if not owns and Toast.until <= time.monotonic():
        return
    qapp.setQuitOnLastWindowClosed(False)
    t0 = time.monotonic()

    def tick():
        now = time.monotonic()
        if now < Toast.until:
            return
        if not owns or not cb.ownsClipboard() or now - t0 > 12 * 3600:
            qapp.quit()
    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(100)
    qapp.exec()


# ------------------------------------------------------------------ app
class MnemonicFilter(QObject):
    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Alt:
            self._set(True)
        elif t == QEvent.Type.KeyRelease and ev.key() == Qt.Key.Key_Alt:
            QTimer.singleShot(0, lambda: self._set(False) if QApplication.activePopupWidget() is None else None)
        elif t in (QEvent.Type.MouseButtonPress, QEvent.Type.ApplicationDeactivate) and ui.Style.mnemonics:
            if QApplication.activePopupWidget() is None:
                self._set(False)
        return False

    def _set(self, on):
        if ui.Style.mnemonics != on:
            ui.Style.mnemonics = on
            for w in QApplication.topLevelWidgets():
                if w.isVisible():
                    w.update()
                    for c in w.findChildren(QWidget):
                        c.update()


def make_icon():
    """The window icon (slot paint.app): the user's set picture carried in icons/app, every size."""
    import appicon
    return appicon.qicon()


class PaintApp:
    def __init__(self, qapp):
        self.qapp = qapp
        self.settings = Settings()
        self.icon = make_icon()
        qapp.setWindowIcon(self.icon)
        qapp.setFont(ui.ui_font(9))
        qapp.setStyle(ui.Style(QStyleFactory.create("Fusion")))
        # dark / light follows the shell-wide "apps" mode (contract: notes/theme-mode.md)
        self._stop_follow = qmode.follow(qapp, self.restyle, which="apps", set_palette=False)
        self._mn = MnemonicFilter()
        qapp.installEventFilter(self._mn)


    def restyle(self, colours, mode):
        """The ONE place that applies the interface colours: table, palette, style sheet, then
        everything that cached or captured a colour."""
        ui.apply(mode)
        self.qapp.setPalette(ui.make_palette(mode))
        self.qapp.setStyleSheet(ui.style_sheet(mode))
        for lab in list(_dim_labels):
            try:
                lab.setStyleSheet("color:%s" % ui.T["dim"])
            except RuntimeError:                      # the C++ label is gone
                pass
        for w in self.qapp.topLevelWidgets():
            for cv in w.findChildren(CanvasView):
                cv.invalidate()                       # its cache holds the surroundings colour
            w.update()
            for c in w.findChildren(QWidget):
                c.update()


_fault_file = None


def install_error_log():
    """Python exceptions -> error.log; native crashes (segfault, abort) -> faulthandler.log
    with the Python stack of every thread."""
    global _fault_file
    try:
        import faulthandler
        os.makedirs(os.path.dirname(ERROR_LOG), exist_ok=True)
        _fault_file = open(os.path.join(os.path.dirname(ERROR_LOG), "faulthandler.log"), "a")
        faulthandler.enable(_fault_file, all_threads=True)
    except OSError:
        pass

    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        sys.stderr.write(text)
        try:
            os.makedirs(os.path.dirname(ERROR_LOG), exist_ok=True)
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass
    sys.excepthook = hook


def place_window(win, stored):
    """The saved place (client rectangle [x, y, w, h]); a window saved off-screen (a screen that
    is gone) comes back fully inside the nearest screen.  No saved place: the default size."""
    ms = win.minimumSize()
    rect = winstate.fit(stored, qws.work_areas(), min_size=(max(1, ms.width()), max(1, ms.height())))
    if rect:
        win.setGeometry(*rect)
    else:
        win.resize(*fit_to_screen(DEFAULT_SIZE, win))


DEFAULT_SIZE = (1800, 1100)          # first-run size (logical px), shrunk to fit a smaller screen


def fit_to_screen(size, win=None, frac=0.9, area=None):
    """SIZE (w, h) when it fits in FRAC of the primary screen's available area, else shrunk to it
    keeping the aspect (never larger than the screen; never below the window's minimum, which wins
    on a screen smaller than it). AREA (w, h) overrides the screen's available area (tests). Local copy until the
    library offers one (qt.fit_to_screen)."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QGuiApplication
    w, h = size
    if area is None:
        scr = (win.screen() if win is not None else None) or QGuiApplication.primaryScreen()
        if scr is None:
            return w, h
        a = scr.availableGeometry().size()
    else:
        a = QSize(*area)
    mw, mh = a.width() * frac, a.height() * frac
    f = min(1.0, mw / w, mh / h)
    w, h = int(w * f), int(h * f)
    if win is not None:
        ms = win.minimumSize()
        w, h = max(w, ms.width()), max(h, ms.height())       # a screen below the minimum: the minimum
    return w, h


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    args = argv[1:]
    cfgcli.migrate()
    want_clip = "--clipboard" in args or "--paste" in args
    want_crop = "--crop" in args
    files = [a for a in args if not a.startswith("--")]
    saved_theme = os.environ.get("QT_QPA_PLATFORMTHEME")
    os.environ["QT_QPA_PLATFORMTHEME"] = os.environ.get("NFUA_PAINT_PLATFORMTHEME", "generic")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(argv[:1])
    if saved_theme is None:
        os.environ.pop("QT_QPA_PLATFORMTHEME", None)
    else:
        os.environ["QT_QPA_PLATFORMTHEME"] = saved_theme
    qapp.setApplicationName("nfua-paint")
    qapp.setDesktopFileName("nfua-paint")
    install_error_log()
    app = PaintApp(qapp)
    doc = None
    error = None
    if files:
        path = files[0]
        if path.startswith("file://"):
            path = QUrl(path).toLocalFile()
        try:
            doc = D.load_document(path)
        except D.LoadError as e:
            error = str(e)
    if doc is None and want_clip:
        md = QGuiApplication.clipboard().mimeData()
        if md is not None and md.hasImage():
            img = QImage(md.imageData())
            if not img.isNull():
                try:
                    D.check_image_bounds(img, label="Clipboard")
                    doc = D.Document(img)
                    doc.untouched = False
                except D.LoadError as e:
                    error = str(e)
    if doc is None:
        w, h = app.settings.get("new_size") or [1600, 900]
        img = QImage(int(w), int(h), QImage.Format.Format_RGB32)
        img.fill(QColor("#ffffff"))
        doc = D.Document(img)
    win = MainWindow(app, doc)
    win.watch_settings()
    cfgcli.register()
    if doc.path:
        win._add_recent(doc.path)
    place_window(win, app.settings.get("geometry"))
    ready = os.environ.get("NFUA_PAINT_READY_FILE")
    if ready:
        orig = win.view.paintEvent

        def first_paint(ev, orig=orig):
            orig(ev)
            if not getattr(win, "_ready_written", False):
                win._ready_written = True
                with open(ready, "w") as f:
                    f.write(f"{time.time():.6f} {(time.perf_counter() - T0) * 1000:.1f}\n")
        win.view.paintEvent = first_paint
    if app.settings.get("maximized"):
        win.showMaximized()
    else:
        win.show()
    win.view.setFocus()
    if want_crop:
        QTimer.singleShot(0, lambda: win.set_tool("crop"))
    if error:
        QTimer.singleShot(0, lambda: ui.ask(win, APP_NAME, error))
    rc = qapp.exec()
    cfgcli.unregister()
    app.settings.save()
    try:
        hold_clipboard(qapp, app)
    except Exception:
        traceback.print_exc()
    # Leave without Python's teardown: PyQt destroying Qt objects in arbitrary order at
    # interpreter exit segfaulted (sip_api_get_address from Py_Exit, 2026-11-11).
    # Settings are saved in closeEvent; the clipboard history daemon keeps a copy of
    # whatever Paint had on the clipboard.
    app.settings.save()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
