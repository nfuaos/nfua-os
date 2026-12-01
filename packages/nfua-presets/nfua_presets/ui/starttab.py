"""The "Start button" tab of "Start button & wheel": a pattern library (built-ins read only), a
constructor on the logo's 3x3 grid (per square a colour, ink, accent, off or "what is under"; the
background glow; pulse / breathe), the whole Start button previewed at Small / Medium / Large in
both looks, the program rules ("when <program> runs / is in front -> pattern", list order =
priority, each can be switched off) and the off switch (+ the privacy signals option and
low-contrast tile handling).
Data and the taskbar's commands: nfua_presets/logopatterns.py (the taskbar's contract v1)."""
import copy
import math
import os

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPalette, QPen, QPixmap, QPolygonF, QRadialGradient
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QFormLayout, QFrame, QGridLayout,
                             QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from nfua_presets import fence, levers, logopatterns as lp
from nfua_presets.ui.cards import SegBar, SurfaceCard, ToggleCard

LOOK = {"dark": {"bar": "#101010", "ink": "#ffffff", "dark": "#3a3a3a"},
        "light": {"bar": "#e6e6e6", "ink": "#000000", "dark": "#3a3a3a"}}
BARS = {"dark": ("#101010", "#262626", "#1c1c1c"),
        "light": ("#cccccc", "#e0e0e0", "#b2b2b2")}
MIN_CONTRAST = 1.8
BY_TITLES = {"process": "Process name", "exe": "Program file (path or name)", "wm_class": "Window class"}
WHEN_TITLES = {"running": "runs", "front": "is in front"}
ANIM_TITLES = {"none": "Steady", "pulse": "Pulse", "breathe": "Breathe"}
SPEC_TITLES = {"off": "Off (transparent)", "base": "Base (inherits preset/theme)",
               "ink": "Ink (auto light/dark)", "accent": "Accent colour"}
LOW_CONTRAST_TITLES = {"outline": "Thin outline", "shade": "Shaded", "as-is": "As they are"}
QUICK = (("Red", "#e81123"), ("Orange", "#ff7a00"), ("Yellow", "#fce100"), ("Green", "#16c60c"),
         ("Teal", "#008080"), ("Blue", "#0078d7"), ("Violet", "#a855f7"))
EFFECTS_TEXT = "Enable Start button effects (glow, custom patterns, and activity signals)"
PRIVACY_TEXT = "Still show microphone and camera signals when effects are off"


def _rgb(spec, look, off="hidden"):
    if spec in ("base", "ink"):
        return QColor(LOOK[look]["ink"])
    if spec == "accent":
        return QColor(lp.ACCENT)
    if spec == "off":
        return QColor(LOOK[look]["dark"]) if off == "dark" else None
    return QColor(spec)


def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _srgb_lum(rgb):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = sorted((_srgb_lum(a), _srgb_lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _worst_contrast(rgb, look):
    return min(_contrast(rgb, _hex_rgb(bg)) for bg in BARS[look])


def _shade_colour(rgb, look):
    out = rgb
    for _ in range(40):
        if _worst_contrast(out, look) >= MIN_CONTRAST:
            return out
        if look == "light":
            out = tuple(int(v * 0.93) for v in out)
        else:
            out = tuple(min(255, int(v + (255 - v) * 0.12) + 1) for v in out)
    return out


def _pattern_thumb(pattern, size=20):
    """Mini 3x3 Start-logo icon thumbnail with glow halo for the pattern list (sharp 90° corners)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#14171f"))
    p.drawRect(0, 0, size, size)
    g = pattern.get("glow")
    if g and g.get("strength"):
        col = QColor(lp.ACCENT if g["colour"] == "accent" else g["colour"])
        grad = QRadialGradient(size / 2, size / 2, size * 0.55)
        a = QColor(col)
        a.setAlphaF(min(0.75, g["strength"] / 120.0))
        z = QColor(col)
        z.setAlphaF(0.0)
        grad.setColorAt(0.0, a)
        grad.setColorAt(1.0, z)
        p.fillRect(pm.rect(), grad)
    cell, gap, pad = 4, 1, (size - 14) // 2
    off_mode = pattern.get("off", "hidden")
    for i, spec in enumerate(pattern.get("squares") or ["base"] * 9):
        col = _rgb(spec, "dark", off_mode)
        if col is None:
            continue
        r_, c_ = divmod(i, 3)
        p.fillRect(pad + c_ * (cell + gap), pad + r_ * (cell + gap), cell, cell, col)
    p.end()
    return QIcon(pm)


def draw_button(pattern, style, bar, look, ratio=1.0, glow_scale=1.0, low_contrast="outline"):
    """Render the Start button preview with optional animated glow_scale and low-contrast handling."""
    logo, bw, bh = lp.SIZES[style][bar]
    w, h = int(round(bw * ratio)), int(round(bh * ratio))
    pm = QPixmap(w, h)
    pm.fill(QColor(LOOK[look]["bar"]))
    p = QPainter(pm)
    g = pattern.get("glow")
    if g and g.get("strength") and glow_scale > 0:
        col = QColor(lp.ACCENT if g["colour"] == "accent" else g["colour"])
        r = math.hypot(w, h) / 2 * g.get("size", 100) / 100.0
        grad = QRadialGradient(w / 2, h / 2, r)
        a, z = QColor(col), QColor(col)
        a.setAlphaF(min(1.0, (g["strength"] / 100.0) * glow_scale))
        z.setAlphaF(0.0)
        grad.setColorAt(0.0, a)
        grad.setColorAt(1.0, z)
        p.fillRect(pm.rect(), grad)
    dn = int(round(logo * ratio))
    u = dn / 16.0
    m, s = max(1, int(round(u))), max(1, int(round(4 * u)))
    gap = max(1, (dn - 2 * m - 3 * s) // 2)
    x0, y0 = (w - dn) // 2, (h - dn) // 2
    ink = QColor(LOOK[look]["ink"])
    for i, spec in enumerate(pattern["squares"]):
        col = _rgb(spec, look, pattern.get("off", "hidden"))
        if col is None:
            continue
        r_, c_ = divmod(i, 3)
        sx, sy = x0 + m + c_ * (s + gap), y0 + m + r_ * (s + gap)
        low = spec not in ("ink", "base") and _worst_contrast((col.red(), col.green(), col.blue()), look) < MIN_CONTRAST
        if low and low_contrast == "shade":
            col = QColor(*_shade_colour((col.red(), col.green(), col.blue()), look))
        if low and low_contrast == "outline" and s >= 4:
            p.fillRect(sx, sy, s, s, ink)
            p.fillRect(sx + 1, sy + 1, s - 2, s - 2, col)
        else:
            p.fillRect(sx, sy, s, s, col)
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


class LogoCell(QPushButton):
    """Visual tile button for one square of the 3x3 Start-logo painter (sharp 90° corners)."""

    def __init__(self, idx, on_right=None, parent=None):
        super().__init__(parent)
        self.idx = idx
        self.on_right = on_right
        self.spec = "base"
        self.off_mode = "hidden"
        self.fg = "#ffffff"
        self.setFixedSize(48, 48)
        self.setObjectName("logo-cell")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_visual(self, spec, off_mode, fg, outline_fg=None):
        self.spec = spec
        self.off_mode = off_mode
        self.fg = outline_fg or fg
        self.setStyleSheet("QPushButton#logo-cell { color: %s; background: transparent; border: none; "
                           "min-width: 0; min-height: 0; padding: 0; }" % fg)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton and self.on_right:
            self.on_right(self.idx)
            e.accept()
            return
        super().mousePressEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        alpha = 140 if not self.isEnabled() else 255
        if self.spec == "off" and self.off_mode != "dark":
            pen_col = QColor(self.fg)
            pen_col.setAlpha(120 if self.isEnabled() else 70)
            p.setPen(QPen(pen_col, 1.2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            c = r.center()
            p.setPen(QPen(pen_col, 1.5))
            p.drawLine(QPointF(c.x() - 4, c.y() - 4), QPointF(c.x() + 4, c.y() + 4))
            p.drawLine(QPointF(c.x() + 4, c.y() - 4), QPointF(c.x() - 4, c.y() + 4))
        elif self.spec == "ink":
            p.setPen(QPen(QColor("#808080"), 1))
            p.setBrush(QColor(255, 255, 255, alpha))
            p.drawRect(r)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(24, 24, 24, alpha))
            p.drawPolygon(QPolygonF([r.topRight(), r.bottomRight(), r.bottomLeft()]))
        elif self.spec == "base":
            fill = QColor(208, 214, 224, alpha)
            p.setPen(QPen(QColor("#808080"), 1))
            p.setBrush(fill)
            p.drawRect(r)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(90, 98, 112, alpha))
            c = r.center()
            p.drawEllipse(c, 3.0, 3.0)
        else:
            col = _rgb(self.spec, "dark", self.off_mode) or QColor(lp.ACCENT)
            col.setAlpha(alpha)
            p.setPen(QPen(QColor("#ffffff" if col.lightness() < 90 else "#555555"), 1))
            p.setBrush(col)
            p.drawRect(r)
            if self.spec == "accent":
                p.setPen(QPen(QColor(255, 255, 255, min(alpha, 170)), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r.adjusted(4, 4, -4, -4))
        p.end()


class _ExactRenderWorker(QObject):
    """Background worker rendering the 6 taskbar PNG previews off the GUI thread."""

    finished_gen = pyqtSignal(int, dict)

    def __init__(self, renderer, pat, style, ratio, gen, is_current):
        super().__init__()
        self.renderer = renderer
        self.pat = copy.deepcopy(pat)
        self.style = style
        self.ratio = ratio
        self.gen = gen
        self.is_current = is_current

    def run(self):
        out = {}
        for look in ("dark", "light"):
            for bar in ("small", "normal", "large"):
                if not self.is_current(self.gen):
                    self.finished_gen.emit(self.gen, {})
                    return
                png = self.renderer.png(self.pat, self.style, bar, self.ratio, look, tag=str(self.gen))
                if not png:
                    self.finished_gen.emit(self.gen, {})
                    return
                img = QImage(png)
                try:
                    os.remove(png)
                except OSError:
                    pass
                if img.isNull():
                    self.finished_gen.emit(self.gen, {})
                    return
                out[(look, bar)] = img
        self.finished_gen.emit(self.gen, out)


class StartTab(QWidget):
    def __init__(self, ctx=None, embedded=False, on_status=None):
        super().__init__()
        self.embedded = embedded
        self.on_status = on_status
        self.setObjectName("nfua-presets-start-tab")
        self.ctx = ctx or levers.Ctx()
        self.builtins, self.builtins_from = lp.taskbar_builtins(self.ctx)
        self.data, err = lp.load(self.builtins)
        self.saved = copy.deepcopy(self.data)
        self.effects = lp.get_setting(self.ctx, lp.EFFECTS_KEY, True) is not False
        self.privacy = lp.get_setting(self.ctx, lp.PRIVACY_KEY, False) is True
        lc = lp.get_setting(self.ctx, lp.LOW_CONTRAST_KEY, "outline")
        self.low_contrast = lc if lc in lp.LOW_CONTRASTS else "outline"
        self.saved_switches = (self.effects, self.privacy, self.low_contrast)
        self.renderer = lp.Renderer(self.ctx)
        self.cur = None                  # pattern id
        self.rule = -1
        self._loading = False
        self._painting = False
        self.active_brush = None         # None = menu on click, else quick-paint spec
        self._anim_phase = 0.0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(40)
        self._anim_timer.timeout.connect(self._anim_tick)
        self._render_gen = 0
        self._render_timer = QTimer(self, singleShot=True, interval=200, timeout=self._start_exact_render)
        self._render_threads = []
        self._build()
        self.fill_patterns(self.all_ids()[0])
        self.fill_rules(0)
        self._set_status(err or "")

    # -- layout --------------------------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # top master toggle card
        card = SurfaceCard(object_name="effectsCard", padding=(12, 8, 12, 8), spacing=4)
        self.x_effects = QCheckBox(EFFECTS_TEXT)
        self.x_effects.toggled.connect(self._switches)
        card.vbox.addWidget(self.x_effects)
        priv = QHBoxLayout()
        priv.addSpacing(22)
        self.x_priv = QCheckBox(PRIVACY_TEXT)
        self.x_priv.toggled.connect(self._switches)
        priv.addWidget(self.x_priv)
        priv.addStretch(1)
        card.vbox.addLayout(priv)
        root.addWidget(card)

        # patterns & designer card
        self.g_patterns = SurfaceCard("Patterns & button designer", padding=(12, 10, 12, 10), spacing=6)
        root.addWidget(self.g_patterns, 1)
        top = QHBoxLayout()
        top.setSpacing(16)
        self.g_patterns.vbox.addLayout(top, 1)

        left = QVBoxLayout()
        left.setSpacing(6)
        top.addLayout(left)
        left.addWidget(QLabel("Patterns:"))
        self.l_pats = QListWidget()
        self.l_pats.setObjectName("patList")
        self.l_pats.setIconSize(QSize(20, 20))
        self.l_pats.setSpacing(2)
        self.l_pats.setFixedWidth(225)
        self.l_pats.currentRowChanged.connect(self._pick_row)
        left.addWidget(self.l_pats, 1)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.b_new = QPushButton("&New")
        self.b_dup = QPushButton("D&uplicate")
        self.b_delp = QPushButton("Delete")
        for b, fn in ((self.b_new, lambda: self.new_pattern()), (self.b_dup, lambda: self.duplicate()),
                      (self.b_delp, lambda: self.delete_pattern())):
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)

        mid = QVBoxLayout()
        mid.setSpacing(8)
        top.addLayout(mid, 1)
        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(12)
        mid.addLayout(form)
        self.e_name = QLineEdit()
        self.e_name.setMaxLength(60)
        self.e_name.textEdited.connect(lambda t: self._set("name", t))
        form.addRow("Na&me:", self.e_name)
        self.l_builtin = QLabel()
        self.l_builtin.setObjectName("note")
        self.l_builtin.setWordWrap(True)
        form.addRow("", self.l_builtin)

        painter_box = QVBoxLayout()
        painter_box.setSpacing(8)
        gridw = QWidget()
        grid = QGridLayout(gridw)
        grid.setSpacing(4)
        grid.setContentsMargins(0, 0, 0, 0)
        self.cells = []
        for i in range(9):
            b = LogoCell(i, on_right=self.cell_menu)
            b.clicked.connect(lambda _c=False, k=i: self._cell_clicked(k))
            grid.addWidget(b, i // 3, i % 3)
            self.cells.append(b)
        gridw.setFixedSize(3 * 48 + 2 * 4, 3 * 48 + 2 * 4)
        painter_box.addWidget(gridw)

        brush_wrap = QVBoxLayout()
        brush_wrap.setSpacing(4)
        brush_modes = QHBoxLayout()
        brush_modes.setSpacing(4)
        brush_swatches = QHBoxLayout()
        brush_swatches.setSpacing(4)
        self.brush_grp = QButtonGroup(self)
        self.brush_grp.setExclusive(True)
        self.brush_btns = {}
        for label, spec, tip in (("Menu", None, "Click a tile to pick from menu"),
                                 ("Base", "base", "Paint Base (theme/preset colour)"),
                                 ("Ink", "ink", "Paint Ink (auto dark/light contrast)"),
                                 ("Accent", "accent", "Paint Accent colour"),
                                 ("Off", "off", "Paint transparent / dark off tile")):
            btn = QPushButton(label)
            btn.setObjectName("brushBtn")
            btn.setCheckable(True)
            btn.setChecked(spec is None)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _c=False, sp=spec: self._pick_brush(sp))
            self.brush_grp.addButton(btn)
            self.brush_btns[spec] = btn
            brush_modes.addWidget(btn)
        brush_modes.addStretch(1)
        for name, hexv in QUICK:
            btn = QPushButton()
            btn.setObjectName("brushSwatch")
            btn.setCheckable(True)
            btn.setFixedSize(22, 22)
            btn.setIcon(self._swatch(hexv))
            btn.setIconSize(QSize(14, 14))
            btn.setToolTip("Paint " + name)
            btn.clicked.connect(lambda _c=False, sp=hexv: self._pick_brush(sp))
            self.brush_grp.addButton(btn)
            self.brush_btns[hexv] = btn
            brush_swatches.addWidget(btn)
        b_pickcol = QPushButton("Custom...")
        b_pickcol.setObjectName("brushBtn")
        b_pickcol.setToolTip("Pick a custom brush colour")
        b_pickcol.clicked.connect(self._pick_custom_brush)
        brush_swatches.addWidget(b_pickcol)
        brush_swatches.addStretch(1)
        brush_wrap.addLayout(brush_modes)
        brush_wrap.addLayout(brush_swatches)
        painter_box.addLayout(brush_wrap)
        form.addRow("Tile painter:", painter_box)

        self.c_off = QComboBox()
        self.c_off.addItem("Not drawn", "hidden")
        self.c_off.addItem("Dark squares", "dark")
        self.c_off.currentIndexChanged.connect(lambda _i: self._set("off", self.c_off.currentData()))
        form.addRow("\"Off\" tiles:", self.c_off)

        self.c_low_contrast = QComboBox()
        for k in lp.LOW_CONTRASTS:
            self.c_low_contrast.addItem(LOW_CONTRAST_TITLES[k], k)
        self.c_low_contrast.setCurrentIndex(max(0, self.c_low_contrast.findData(self.low_contrast)))
        self.c_low_contrast.currentIndexChanged.connect(lambda _i: self._low_contrast_changed())
        form.addRow("Low-contrast tiles:", self.c_low_contrast)

        self.g_glow = ToggleCard("Background glow", padding=(12, 10, 12, 12), spacing=6)
        self.g_glow.toggled.connect(self._glow_toggled)
        gf = QFormLayout()
        gf.setVerticalSpacing(6)
        gf.setHorizontalSpacing(10)
        self.g_glow.body_vbox.addLayout(gf)
        self.c_gcol = QComboBox()
        self.c_gcol.addItem("Accent colour", "accent")
        self.c_gcol.addItem("Own colour...", "own")
        self.c_gcol.activated.connect(lambda _i: self._glow_colour_changed())
        gf.addRow("Colour:", self.c_gcol)
        self.s_gstr = QSpinBox()
        self.s_gstr.setRange(0, 100)
        self.s_gstr.setSuffix(" %")
        self.s_gstr.valueChanged.connect(lambda _v: self._glow_changed())
        gf.addRow("Strength:", self.s_gstr)
        self.s_gsize = QSpinBox()
        self.s_gsize.setRange(40, 100)
        self.s_gsize.setSuffix(" % of the button")
        self.s_gsize.valueChanged.connect(lambda _v: self._glow_changed())
        gf.addRow("Size:", self.s_gsize)
        mid.addWidget(self.g_glow)
        anim = QHBoxLayout()
        anim.setSpacing(6)
        self.c_anim = QComboBox()
        for k in lp.ANIMS:
            self.c_anim.addItem(ANIM_TITLES[k], k)
        self.c_anim.currentIndexChanged.connect(lambda _i: self._anim_changed())
        self.s_period = QSpinBox()
        self.s_period.setRange(600, 10000)
        self.s_period.setSingleStep(100)
        self.s_period.setSuffix(" ms")
        self.s_period.valueChanged.connect(lambda _v: self._anim_changed())
        anim.addWidget(self.c_anim)
        anim.addWidget(self.s_period)
        f2 = QFormLayout()
        f2.setHorizontalSpacing(12)
        f2.addRow("Glow animation:", anim)
        mid.addLayout(f2)
        mid.addStretch(1)

        # right: balanced hero preview column
        right_card = SurfaceCard(object_name="heroCard", padding=(14, 12, 14, 14), spacing=10)
        top.addWidget(right_card)
        prow = QHBoxLayout()
        prow.setSpacing(8)
        ptitle = QLabel("Live preview")
        ptitle.setObjectName("cardTitle")
        prow.addWidget(ptitle)
        prow.addStretch(1)
        # Keep c_style synced bidirectionally with segmented bar style pills
        self.c_style = QComboBox()
        self.c_style.addItem("Classic taskbar", "classic")
        self.c_style.addItem("Modern taskbar", "modern")
        self.c_style.setVisible(False)
        style_seg = SegBar()
        self.b_style_classic = style_seg.add_option("Classic", checked=True,
                                                    on_click=lambda: self.c_style.setCurrentIndex(0))
        self.b_style_modern = style_seg.add_option("Modern", checked=False,
                                                   on_click=lambda: self.c_style.setCurrentIndex(1))
        self.c_style.currentIndexChanged.connect(self._style_changed)
        prow.addWidget(style_seg)
        right_card.vbox.addLayout(prow)

        pg = QGridLayout()
        pg.setSpacing(10)
        self.previews = {}
        for c, bar in enumerate(("small", "normal", "large")):
            head = QLabel(lp.SIZE_TITLES[bar])
            head.setObjectName("note")
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pg.addWidget(head, 0, c)
            for r, look in enumerate(("dark", "light")):
                lab = QLabel()
                lab.setObjectName("logo-preview")
                lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lab.setToolTip("%s taskbar, %s look" % (lp.SIZE_TITLES[bar], look))
                pg.addWidget(lab, r + 1, c)
                self.previews[(look, bar)] = lab
        right_card.vbox.addLayout(pg)
        self.l_render = QLabel()
        self.l_render.setObjectName("note")
        self.l_render.setWordWrap(True)
        self.l_render.setMaximumWidth(320)
        right_card.vbox.addWidget(self.l_render)
        self.b_layers = QPushButton("Layer priority ▸")
        self.b_layers.setObjectName("layerToggle")
        self.b_layers.setCheckable(True)
        self.b_layers.toggled.connect(self._toggle_layers)
        right_card.vbox.addWidget(self.b_layers)
        self.l_layers = QLabel("\n".join("%d. %s" % (i + 1, t) for i, t in enumerate(lp.LAYER_ORDER)))
        self.l_layers.setObjectName("note")
        self.l_layers.setWordWrap(True)
        self.l_layers.setMaximumWidth(320)
        self.l_layers.setVisible(False)
        right_card.vbox.addWidget(self.l_layers)
        right_card.vbox.addStretch(1)

        # rules card
        self.g_rules = SurfaceCard("Program rules (first matching rule wins)", padding=(12, 10, 12, 10), spacing=6)
        root.addWidget(self.g_rules)
        rl = QHBoxLayout()
        rl.setSpacing(14)
        self.g_rules.vbox.addLayout(rl)
        lcol = QVBoxLayout()
        lcol.setSpacing(6)
        rl.addLayout(lcol, 1)
        self.l_rules = QListWidget()
        self.l_rules.setObjectName("ruleList")
        self.l_rules.setMinimumHeight(88)
        self.l_rules.currentRowChanged.connect(self.select_rule)
        lcol.addWidget(self.l_rules)
        rb = QHBoxLayout()
        rb.setSpacing(4)
        self.b_radd = QPushButton("&Add rule")
        self.b_rdel = QPushButton("Remove rule")
        self.b_rup = QPushButton("Up")
        self.b_rdown = QPushButton("Down")
        for b, fn in ((self.b_radd, lambda: self.add_rule()), (self.b_rdel, lambda: self.remove_rule()),
                      (self.b_rup, lambda: self.move_rule(-1)), (self.b_rdown, lambda: self.move_rule(1))):
            b.clicked.connect(fn)
            rb.addWidget(b)
        lcol.addLayout(rb)
        rf = QFormLayout()
        rf.setVerticalSpacing(8)
        rf.setHorizontalSpacing(12)
        rl.addLayout(rf, 1)
        self.x_enabled = QCheckBox("This rule is on")
        self.x_enabled.toggled.connect(lambda _v: self._rule_set())
        rf.addRow("", self.x_enabled)
        self.c_by = QComboBox()
        for k in lp.BYS:
            self.c_by.addItem(BY_TITLES[k], k)
        self.c_by.currentIndexChanged.connect(lambda _i: self._rule_set())
        rf.addRow("Match by:", self.c_by)
        val = QHBoxLayout()
        val.setSpacing(6)
        self.e_value = QLineEdit()
        self.e_value.setPlaceholderText("e.g. mygame")
        self.e_value.textEdited.connect(lambda _t: self._rule_set())
        self.b_running = QPushButton("&Running programs...")
        self.b_running.clicked.connect(lambda: self.pick_running())
        val.addWidget(self.e_value, 1)
        val.addWidget(self.b_running)
        rf.addRow("Program:", val)
        self.c_when = QComboBox()
        for k in lp.WHENS:
            self.c_when.addItem(WHEN_TITLES[k], k)
        self.c_when.currentIndexChanged.connect(lambda _i: self._rule_set())
        rf.addRow("When it:", self.c_when)
        self.c_rpat = QComboBox()
        self.c_rpat.currentIndexChanged.connect(lambda _i: self._rule_set())
        rf.addRow("Show pattern:", self.c_rpat)

        self.l_status = QLabel()
        self.l_status.setObjectName("status")
        self.l_status.setWordWrap(True)
        self._footer = QWidget()
        bottom = QHBoxLayout(self._footer)
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.addWidget(self.l_status, 1)
        self.b_save = QPushButton("&Save")
        self.b_save.clicked.connect(lambda: self.save())
        bottom.addWidget(self.b_save)
        self._footer.setVisible(not self.embedded)
        root.addWidget(self._footer)

    def _style_changed(self, idx):
        self.b_style_classic.setChecked(idx == 0)
        self.b_style_modern.setChecked(idx == 1)
        self.preview()

    def _toggle_layers(self, on):
        self.l_layers.setVisible(bool(on))
        self.b_layers.setText("Layer priority ▾" if on else "Layer priority ▸")

    def _pick_brush(self, spec):
        self.active_brush = spec

    def _pick_custom_brush(self):
        c = QColorDialog.getColor(QColor("#0078d7"), self, "Brush colour")
        if c.isValid():
            self.active_brush = c.name()
            for btn in self.brush_btns.values():
                btn.setChecked(False)

    def _cell_clicked(self, i):
        if self.is_builtin():
            return
        if self.active_brush is not None:
            self.set_square(i, self.active_brush)
        else:
            self.cell_menu(i)

    # -- helpers -------------------------------------------------------------------------------
    def pattern(self, pid=None):
        pid = pid or self.cur
        return self.data["patterns"].get(pid) or self.builtins.get(pid)

    def is_builtin(self, pid=None):
        return (pid or self.cur) in self.builtins

    def all_ids(self):
        return list(self.builtins) + list(self.data["patterns"])

    def _swatch(self, spec, look="dark"):
        pm = QPixmap(14, 14)
        col = _rgb(spec, look, "dark")
        pm.fill(col if col is not None else QColor(0, 0, 0, 0))
        return QIcon(pm)

    # -- patterns ------------------------------------------------------------------------------
    def fill_patterns(self, select=None):
        self.l_pats.blockSignals(True)
        self.l_pats.clear()
        for pid in self.all_ids():
            p = self.pattern(pid)
            it = QListWidgetItem(_pattern_thumb(p), p["name"] + ("  (built in)" if pid in self.builtins else ""))
            it.setData(Qt.ItemDataRole.UserRole, pid)
            self.l_pats.addItem(it)
        self.l_pats.blockSignals(False)
        ids = self.all_ids()
        pid = select if select in ids else (self.cur if self.cur in ids else ids[0])
        self.l_pats.setCurrentRow(ids.index(pid))
        self.select_pattern(pid, force=True)
        self._fill_rule_patterns()

    def _refresh_current_thumb(self):
        it = self.l_pats.currentItem()
        if it and self.cur:
            it.setIcon(_pattern_thumb(self.pattern()))

    def _pick_row(self, i):
        ids = self.all_ids()
        if 0 <= i < len(ids):
            self.select_pattern(ids[i])

    def select_pattern(self, pid, force=False):
        if pid == self.cur and not force:
            return
        self.cur = pid
        p = self.pattern()
        b = self.is_builtin()
        self._loading = True
        try:
            self.e_name.setText(p["name"])
            self.e_name.setEnabled(not b)
            self.l_builtin.setText("Built in: Duplicate to customize" if b else "")
            self.l_builtin.setVisible(b)
            for i, spec in enumerate(p["squares"]):
                self._paint_cell(i, spec)
                self.cells[i].setEnabled(not b)
            for btn in self.brush_btns.values():
                btn.setEnabled(not b)
            self.c_off.setCurrentIndex(lp.OFFS.index(p.get("off", "hidden")))
            self.c_off.setEnabled(not b)
            g = p.get("glow")
            self.g_glow.setChecked(g is not None)
            self.g_glow.setEnabled(not b)
            own = bool(g) and g["colour"] != "accent"
            self.c_gcol.setCurrentIndex(1 if own else 0)
            self.c_gcol.setItemText(1, "Own: %s" % g["colour"] if own else "Own colour...")
            self.s_gstr.setValue((g or {}).get("strength", 60))
            self.s_gsize.setValue((g or {}).get("size", 100))
            self.c_anim.setCurrentIndex(lp.ANIMS.index(p.get("anim") or "none"))
            self.s_period.setValue(p.get("period_ms", 2400))
            self.s_period.setEnabled(not b and (p.get("anim") or "none") != "none")
            self.c_anim.setEnabled(not b)
            self.b_delp.setEnabled(not b)
        finally:
            self._loading = False
        self._anim_phase = 0.0
        self._sync_anim_timer()
        self.preview()

    def _paint_cell(self, i, spec):
        b = self.cells[i]
        off_mode = self.pattern().get("off", "hidden")
        col = _rgb(spec, "dark", off_mode)
        theme_fg = self.palette().color(QPalette.ColorRole.ButtonText).name()
        fg = theme_fg if col is None else ("#ffffff" if col.lightness() < 128 else "#000000")
        b.set_visual(spec, off_mode, fg, outline_fg=theme_fg)
        b.setToolTip("Square %d: %s (left click: apply/menu, right click: menu)" % (i + 1, SPEC_TITLES.get(spec, spec)))

    def changeEvent(self, e):
        """X4: a live Dark <-> Light switch gives the window a new palette: the squares' text follows."""
        if e.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange,
                        QEvent.Type.StyleChange) and self.cur is not None and not self._painting:
            self._painting = True               # a cell's own style sheet must not loop back here
            try:
                for i, spec in enumerate(self.pattern()["squares"]):
                    self._paint_cell(i, spec)
            finally:
                self._painting = False
        super().changeEvent(e)

    def cell_menu(self, i):
        if self.is_builtin():
            return
        m = QMenu(self)
        acts = {}
        acts[m.addAction("Colour...")] = "pick"
        m.addSeparator()
        for name, hexv in QUICK:
            acts[m.addAction(self._swatch(hexv), name)] = hexv
        m.addSeparator()
        for w in ("ink", "accent", "off", "base"):
            acts[m.addAction(SPEC_TITLES[w])] = w
        a = m.exec(self.cells[i].mapToGlobal(self.cells[i].rect().bottomLeft()))
        if a is None:
            return
        v = acts[a]
        if v == "pick":
            cur = self.pattern()["squares"][i]
            c = QColorDialog.getColor(_rgb(cur, "dark", "dark") or QColor("#ffffff"), self, "Square %d" % (i + 1))
            if not c.isValid():
                return
            v = c.name()
        self.set_square(i, v)

    def set_square(self, i, spec):
        if self.is_builtin():
            return
        self.pattern()["squares"][i] = spec
        self._paint_cell(i, spec)
        self._changed()

    def _set(self, key, value):
        if self._loading or self.is_builtin():
            return
        self.pattern()[key] = value
        if key == "name":
            it = self.l_pats.currentItem()
            if it:
                it.setText(value)
            self._fill_rule_patterns()
            self._fill_rule_list()
        if key == "off":
            for i, spec in enumerate(self.pattern()["squares"]):
                self._paint_cell(i, spec)
        self._changed()

    def _low_contrast_changed(self):
        if self._loading:
            return
        val = self.c_low_contrast.currentData()
        self.low_contrast = val if val in lp.LOW_CONTRASTS else "outline"
        self.preview()
        self._set_status("Changed: not saved yet." if self.changed() else "")

    def _glow_toggled(self, on):
        if self._loading or self.is_builtin():
            return
        self.pattern()["glow"] = {"colour": "accent", "strength": self.s_gstr.value() or 60,
                                  "size": self.s_gsize.value() or 100} if on else None
        self.select_pattern(self.cur, force=True)
        self._changed()

    def _glow_colour_changed(self, colour=None):
        if self._loading or self.is_builtin() or not self.pattern().get("glow"):
            return
        g = self.pattern()["glow"]
        if colour:
            g["colour"] = colour
        elif self.c_gcol.currentData() == "accent":
            g["colour"] = "accent"
        else:
            c = QColorDialog.getColor(QColor(g["colour"] if g["colour"].startswith("#") else "#ff6978"), self,
                                      "Glow colour")
            if c.isValid():
                g["colour"] = c.name()
        self.select_pattern(self.cur, force=True)
        self._changed()

    def _glow_changed(self):
        if self._loading or self.is_builtin() or not self.pattern().get("glow"):
            return
        self.pattern()["glow"].update(strength=self.s_gstr.value(), size=self.s_gsize.value())
        self._changed()

    def _anim_changed(self):
        if self._loading or self.is_builtin():
            return
        p = self.pattern()
        p["anim"] = self.c_anim.currentData()
        p["period_ms"] = self.s_period.value()
        self.s_period.setEnabled(p["anim"] != "none")
        self._changed()

    def new_pattern(self, base=None, name=None):
        src = copy.deepcopy(base or {"name": "", "squares": ["base"] * 9, "off": "hidden", "glow": None,
                                     "anim": "none", "period_ms": 2400})
        for k in ("priority", "builtin", "id"):
            src.pop(k, None)
        src.setdefault("off", "hidden")
        src.setdefault("period_ms", 2400)
        name = name or "My pattern"
        names = {self.pattern(i)["name"].lower() for i in self.all_ids()}
        n, nm = 2, name
        while nm.lower() in names:
            nm, n = "%s %d" % (name, n), n + 1
        src["name"] = nm
        pid = lp.new_id(self.data, nm, self.builtins)
        self.data["patterns"][pid] = src
        self.fill_patterns(pid)
        self._changed()
        return pid

    def duplicate(self):
        p = self.pattern()
        return self.new_pattern(p, p["name"] + " copy")

    def delete_pattern(self):
        if self.is_builtin():
            return
        used = [r for r in self.data["rules"] if r["pattern"] == self.cur]
        if used:
            self.l_status.setText("Not deleted: %d rule(s) use this pattern; change them first." % len(used))
            return
        del self.data["patterns"][self.cur]
        self.cur = None
        self.fill_patterns(self.all_ids()[0])
        self._changed()

    # -- preview -------------------------------------------------------------------------------
    def _glow_scale(self):
        p = self.pattern()
        anim = (p.get("anim") or "none") if p else "none"
        if anim == "none" or not p.get("glow"):
            return 1.0
        wave = 0.5 - 0.5 * math.cos(2.0 * math.pi * self._anim_phase)
        return (0.20 + 0.80 * wave) if anim == "pulse" else (0.45 + 0.55 * wave)

    def _sync_anim_timer(self):
        p = self.pattern() if self.cur else None
        animated = bool(p and p.get("glow") and (p.get("anim") or "none") != "none" and self.isVisible())
        if animated and not self._anim_timer.isActive():
            self._anim_timer.start()
        elif not animated and self._anim_timer.isActive():
            self._anim_timer.stop()

    def _anim_tick(self):
        p = self.pattern() if self.cur else None
        period = max(600, int((p or {}).get("period_ms", 2400)))
        self._anim_phase = (self._anim_phase + 40.0 / period) % 1.0
        self.preview(animate_only=True)

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_anim_timer()

    def hideEvent(self, e):
        self._anim_timer.stop()
        super().hideEvent(e)

    def stop_workers(self):
        """Cancel pending debounce timers and wait cleanly for any running background render thread."""
        self._render_gen += 1
        self._render_timer.stop()
        self._anim_timer.stop()
        for th in list(self._render_threads):
            th.quit()
            th.wait(5000)
        self.renderer.cleanup()

    def closeEvent(self, e):
        self.stop_workers()
        super().closeEvent(e)

    def _start_exact_render(self):
        if not self.renderer.cmd or self.low_contrast != self.saved_switches[2]:
            return
        p = self.pattern()
        if not p:
            return
        pat = {"builtin": self.cur[len("builtin:"):]} if self.is_builtin() else p
        ratio = self.devicePixelRatioF() or 1.0
        style = self.c_style.currentData()
        gen = self._render_gen
        th = QThread()
        worker = _ExactRenderWorker(self.renderer, pat, style, ratio, gen, lambda g: g == self._render_gen)
        th._worker = worker
        worker.moveToThread(th)
        th.started.connect(worker.run)
        worker.finished_gen.connect(lambda g, imgs, r=ratio: self._on_exact_rendered(g, imgs, r))
        worker.finished_gen.connect(th.quit)
        th.finished.connect(worker.deleteLater)
        th.finished.connect(lambda t=th: self._cleanup_thread(t))
        self._render_threads.append(th)
        th.start()

    def _cleanup_thread(self, th):
        if th in self._render_threads:
            self._render_threads.remove(th)
        th.deleteLater()

    def _on_exact_rendered(self, gen, images, ratio=None):
        if gen != self._render_gen or len(images) != len(self.previews):
            return
        ratio = ratio or (self.devicePixelRatioF() or 1.0)
        for (look, bar), img in images.items():
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(ratio)
            self.previews[(look, bar)].setPixmap(pm)
        self.l_render.setText("Taskbar pixel exact preview")
        self.l_render.setToolTip("Rendered directly by the taskbar")

    def preview(self, animate_only=False):
        p = self.pattern()
        ratio = self.devicePixelRatioF() or 1.0
        style = self.c_style.currentData()
        scale = self._glow_scale()
        for (look, bar), lab in self.previews.items():
            pm = draw_button(p, style, bar, look, ratio, glow_scale=scale, low_contrast=self.low_contrast)
            lab.setPixmap(pm)
        if not animate_only:
            self._render_gen += 1
            if self.renderer.cmd and self.low_contrast == self.saved_switches[2]:
                self._render_timer.start()
                self.l_render.setText("Live preview (updating exact...)")
                self.l_render.setToolTip("Taskbar exact preview scheduled")
            else:
                self._render_timer.stop()
                animated = (p.get("anim") or "none") != "none" and bool(p.get("glow"))
                self.l_render.setText("Live animated preview" if animated else "Live preview")
                self.l_render.setToolTip(self.renderer.why or "Standalone live renderer")

    # -- rules ---------------------------------------------------------------------------------
    def _fill_rule_patterns(self):
        self.c_rpat.blockSignals(True)
        self.c_rpat.clear()
        for pid in self.all_ids():
            if pid in lp.NO_RULES:
                continue
            self.c_rpat.addItem(self.pattern(pid)["name"], pid)
        if 0 <= self.rule < len(self.data["rules"]):      # keep showing the selected rule's own pattern
            self.c_rpat.setCurrentIndex(max(0, self.c_rpat.findData(self.data["rules"][self.rule]["pattern"])))
        self.c_rpat.blockSignals(False)

    def _rule_text(self, r):
        p = self.pattern(r["pattern"])
        return "%sWhen %s %s → %s" % ("" if r.get("enabled", True) else "(off) ", r["program"]["value"],
                                      WHEN_TITLES[r["when"]], p["name"] if p else r["pattern"])

    def _fill_rule_list(self):
        self.l_rules.blockSignals(True)
        self.l_rules.clear()
        for r in self.data["rules"]:
            self.l_rules.addItem(self._rule_text(r))
        if 0 <= self.rule < len(self.data["rules"]):      # the selected rule stays selected
            self.l_rules.setCurrentRow(self.rule)
        self.l_rules.blockSignals(False)

    def fill_rules(self, select=None):
        self._fill_rule_list()
        n = len(self.data["rules"])
        self.rule = -1
        if n:
            self.select_rule(min(max(select or 0, 0), n - 1))
        else:
            self._rule_fields(None)
        for w, v in ((self.x_effects, self.effects), (self.x_priv, self.privacy)):
            w.blockSignals(True)
            w.setChecked(v)
            w.blockSignals(False)
        self.c_low_contrast.blockSignals(True)
        self.c_low_contrast.setCurrentIndex(max(0, self.c_low_contrast.findData(self.low_contrast)))
        self.c_low_contrast.blockSignals(False)
        self.x_priv.setEnabled(not self.effects)

    def _rule_fields(self, r):
        self._loading = True
        try:
            on = r is not None
            for w in (self.x_enabled, self.c_by, self.e_value, self.b_running, self.c_when, self.c_rpat, self.b_rdel):
                w.setEnabled(on)
            self.b_rup.setEnabled(on and self.rule > 0)
            self.b_rdown.setEnabled(on and self.rule < len(self.data["rules"]) - 1)
            if on:
                self.x_enabled.setChecked(r.get("enabled", True))
                self.c_by.setCurrentIndex(lp.BYS.index(r["program"]["by"]))
                self.e_value.setText(r["program"]["value"])
                self.c_when.setCurrentIndex(lp.WHENS.index(r["when"]))
                self.c_rpat.setCurrentIndex(max(0, self.c_rpat.findData(r["pattern"])))
            else:
                self.e_value.setText("")
        finally:
            self._loading = False

    def select_rule(self, i):
        if not 0 <= i < len(self.data["rules"]):
            return
        self.rule = i
        if self.l_rules.currentRow() != i:
            self.l_rules.blockSignals(True)
            self.l_rules.setCurrentRow(i)
            self.l_rules.blockSignals(False)
        self._rule_fields(self.data["rules"][i])

    def _rule_set(self):
        if self._loading or not 0 <= self.rule < len(self.data["rules"]):
            return
        r = self.data["rules"][self.rule]
        r["program"] = dict(r.get("program") or {}, by=self.c_by.currentData(), value=self.e_value.text().strip())
        r["when"] = self.c_when.currentData()
        r["pattern"] = self.c_rpat.currentData()
        r["enabled"] = self.x_enabled.isChecked()
        it = self.l_rules.item(self.rule)
        if it:
            it.setText(self._rule_text(r))
        self._changed()

    def add_rule(self, value="", pattern=None):
        own = list(self.data["patterns"])
        cur = self.cur if self.cur not in lp.NO_RULES else None
        pat = pattern or cur or (own[0] if own else "builtin:base")
        self.data["rules"].append({"program": {"by": "process", "value": value or "program"}, "when": "running",
                                   "pattern": pat, "enabled": True})
        self.fill_rules(len(self.data["rules"]) - 1)
        self._changed()

    def remove_rule(self):
        if 0 <= self.rule < len(self.data["rules"]):
            del self.data["rules"][self.rule]
            self.fill_rules(self.rule)
            self._changed()

    def move_rule(self, step):
        i, j = self.rule, self.rule + step
        rs = self.data["rules"]
        if 0 <= i < len(rs) and 0 <= j < len(rs):
            rs[i], rs[j] = rs[j], rs[i]
            self.fill_rules(j)
            self._changed()

    def running_choices(self):
        """[(label, by, value)] for the picker: the taskbar's open windows, else the user's processes."""
        wins = lp.taskbar_windows(self.ctx)
        if wins:
            out, seen = [], set()
            for w in wins:
                proc = str(w.get("process") or "").strip()
                if proc and proc.lower() not in seen:
                    seen.add(proc.lower())
                    out.append(("%s  (%s)" % (proc, w.get("title") or w.get("wm_class") or ""), "process", proc))
            return sorted(out, key=lambda x: x[0].lower())
        return [(n, "process", n) for n in lp.running_programs()]

    def pick_running(self):
        choices = self.running_choices()
        labels = [c[0] for c in choices]
        name, ok = QInputDialog.getItem(self, "Running programs", "Program:", labels, 0, True)
        if not ok or not name.strip():
            return
        by, value = next(((b, v) for lab, b, v in choices if lab == name), ("process", name.strip()))
        self.c_by.setCurrentIndex(lp.BYS.index(by))
        self.e_value.setText(value)
        self._rule_set()

    def _switches(self, *_a):
        self.effects = self.x_effects.isChecked()
        self.privacy = self.x_priv.isChecked()
        self.x_priv.setEnabled(not self.effects)
        self._changed()

    # -- saving --------------------------------------------------------------------------------
    def _set_status(self, text):
        self.l_status.setText(text)
        if self.on_status:
            self.on_status()

    def _changed(self):
        self._refresh_current_thumb()
        self._sync_anim_timer()
        self.preview()
        self._set_status("Changed: not saved yet." if self.changed() else "")

    def changed(self):
        return self.data != self.saved or (self.effects, self.privacy, self.low_contrast) != self.saved_switches

    def save(self):
        try:
            self.data = lp.save(self.data, self.builtins, self.ctx)
        except (ValueError, OSError, fence.Refused) as e:
            self._set_status("Not saved: %s" % e)
            return False
        self.saved = copy.deepcopy(self.data)
        notes = []
        for key, val, was in ((lp.EFFECTS_KEY, self.effects, self.saved_switches[0]),
                              (lp.PRIVACY_KEY, self.privacy, self.saved_switches[1]),
                              (lp.LOW_CONTRAST_KEY, self.low_contrast, self.saved_switches[2])):
            if val != was:
                ok, detail = lp.set_setting(self.ctx, key, val)
                if not ok:
                    notes.append("%s not set (%s)" % (key, detail or "refused"))
        if notes:
            self._set_status("Saved the patterns; " + "; ".join(notes) + ".")
            return False
        self.saved_switches = (self.effects, self.privacy, self.low_contrast)
        self._set_status("Saved.")
        self.preview()
        return True

    def state(self):
        return {"patterns": self.all_ids(), "current": self.cur, "rules": len(self.data["rules"]),
                "effects": self.effects, "privacy": self.privacy, "low_contrast": self.low_contrast,
                "changed": self.changed(), "builtins_from": self.builtins_from,
                "exact_preview": bool(self.renderer.cmd), "status": self.l_status.text()}
