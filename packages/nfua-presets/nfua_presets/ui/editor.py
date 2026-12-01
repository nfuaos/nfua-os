"""The Wheel tab of "Start button & wheel": the wheel's sectors (2..6, order = around the wheel),
per sector name (shown or not), icon (slot or a picture file the user picks), colour and what it
sets; a live preview drawn by the wheel's own paint code in both looks, with the Start glow colour
each sector gives (store.glow_colour, the taskbar reads it as state.json active_colour)."""
import copy
import html
import math
import os

from PyQt6.QtCore import QRectF, Qt, QSize, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                             QSpinBox, QVBoxLayout, QWidget)

from nfua_common import theme
from nfua_common.qt import filedialog
from nfua_presets import DISPLAY_NAME, fence, levers, store
from nfua_presets.levers import PLAN_TITLES, TITLES
from nfua_presets.ui.cards import SegBar, SurfaceCard

ICON_TITLES = {"presets.maxfps": "Speed", "presets.smooth": "Gauge", "presets.normal": "Back",
               "presets.custom": "Flash", "presets.beauty": "Sparkle"}

PICTURE_FILTER = "Pictures (*.png *.svg *.jpg *.jpeg *.webp *.bmp *.gif *.ico *.xpm)"


class WheelPreview(QWidget):
    """Single interactive wheel preview: renders Split Arc Blades in dark/light look, pops hovered
    blade, highlights selected preset, and selects clicked preset in the editor."""

    SIZE = 320

    def __init__(self, on_select=None, pixmap_for=None, parent=None):
        super().__init__(parent)
        self.on_select = on_select
        self.pixmap_for = pixmap_for
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setMouseTracking(True)
        self._order = []
        self._mode = "dark"
        self._active = None
        self._selected_id = None
        self._hover = None
        self.pixmap = QPixmap()

    def _rerender(self):
        from nfua_presets.ui import wheel as wheelmod
        if not self._order:
            self.pixmap = QPixmap()
            self.update()
            return
        ratio = self.devicePixelRatioF() or 1.0
        pm = wheelmod.render(self._order, self._mode, self._active, self.pixmap_for, ratio, hover=self._hover)
        self.pixmap = pm.scaled(int(self.SIZE * ratio), int(self.SIZE * ratio),
                                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.pixmap.setDevicePixelRatio(ratio)
        self.update()

    def set_data(self, order, mode, active, selected_id):
        self._order = list(order)
        self._mode = mode
        self._active = active
        self._selected_id = selected_id
        self._rerender()

    def slice_at(self, pos):
        from nfua_presets.ui import wheel as wheelmod
        if not self._order:
            return None
        cx, cy = self.width() / 2.0, self.height() / 2.0
        dx, dy = pos.x() - cx, pos.y() - cy
        r = math.hypot(dx, dy)
        full = 2 * wheelmod.OUTER_BOUND
        sc = self.SIZE / float(full)
        if r < wheelmod.R_IN * sc or r > wheelmod.R_OUT * sc:
            return None
        ang = math.degrees(math.atan2(-dy, dx))
        return wheelmod.index_for_angle(len(self._order), ang)

    def mouseMoveEvent(self, e):
        idx = self.slice_at(e.position())
        if idx != self._hover:
            self._hover = idx
            self.setCursor(Qt.CursorShape.PointingHandCursor if idx is not None else Qt.CursorShape.ArrowCursor)
            self.setToolTip(("Click to edit %s" % self._order[idx]["name"]) if idx is not None
                            else "Click any wheel slice to select that preset")
            self._rerender()

    def leaveEvent(self, e):
        if self._hover is not None:
            self._hover = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self._rerender()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            idx = self.slice_at(e.position())
            if idx is not None and self.on_select:
                self.on_select(self._order[idx]["id"])

    def paintEvent(self, _e):
        from nfua_presets.ui import wheel as wheelmod
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.pixmap.isNull():
            p.drawPixmap(0, 0, self.pixmap)
        if self._order:
            n = len(self._order)
            full = 2 * wheelmod.OUTER_BOUND
            sc = self.SIZE / float(full)
            cx, cy = self.width() / 2.0, self.height() / 2.0
            for idx, pr in enumerate(self._order):
                if pr["id"] != self._selected_id or idx == self._hover:
                    continue
                start, span = wheelmod.slice_angles_for(n, idx)
                b_start = start + wheelmod.GAP_DEG / 2.0
                b_span = max(4.0, span - wheelmod.GAP_DEG)
                r_sel = (wheelmod.R_RIM + 5.5) * sc
                rim = QRectF(cx - r_sel, cy - r_sel, 2 * r_sel, 2 * r_sel)
                c = QColor("#ffffff" if self._mode == "dark" else "#111111")
                c.setAlpha(175)
                arc = QPainterPath()
                arc.arcMoveTo(rim, b_start + 1.5)
                arc.arcTo(rim, b_start + 1.5, max(2.0, b_span - 3.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(c, 2.0, Qt.PenStyle.DashLine, cap=Qt.PenCapStyle.RoundCap))
                p.drawPath(arc)
        p.end()


class Editor(QWidget):
    def __init__(self, pixmap_for=None, on_apply=None, embedded=False, on_status=None):
        super().__init__()
        self.embedded = embedded         # a tab of the configurator: window renders unified footer
        self.on_status = on_status
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName("nfua-presets-editor")
        self.pixmap_for = pixmap_for
        self.on_apply = on_apply
        self.ctx = levers.Ctx()
        self.items, err = store.load()
        self.saved = copy.deepcopy(self.items)
        self._active_id = store.read_state().get("active")
        self.cur = -1
        self._loading = False
        self._preview_mode = theme.mode("apps") if theme.mode("apps") in ("dark", "light") else "dark"
        self._preview_timer = QTimer(self, singleShot=True, interval=20, timeout=self._flush_preview)
        self.status_text = err or ""
        self._build()
        self.fill_list(0)

    # -- layout --------------------------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(14)
        root.addLayout(top, 1)

        # left: preset list card
        left_card = SurfaceCard("Wheel presets")
        left_card.setFixedWidth(280)
        top.addWidget(left_card)
        self.list = QListWidget()
        self.list.setObjectName("presetList")
        self.list.setIconSize(QSize(16, 16))
        self.list.setSpacing(2)
        self.list.currentRowChanged.connect(self.select)
        left_card.vbox.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.b_add = QPushButton("&Add")
        self.b_del = QPushButton("&Remove")
        self.b_up = QPushButton("Up")
        self.b_down = QPushButton("Down")
        for b, fn in ((self.b_add, self.add), (self.b_del, self.remove), (self.b_up, lambda: self.move(-1)),
                      (self.b_down, lambda: self.move(1))):
            b.setObjectName("listBtn")
            b.clicked.connect(fn)
            row.addWidget(b)
        left_card.vbox.addLayout(row)

        # middle: preset details + settings cards
        right = QVBoxLayout()
        right.setSpacing(12)
        top.addLayout(right, 1)

        meta_card = SurfaceCard("Preset details")
        right.addWidget(meta_card)
        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(12)
        meta_card.vbox.addLayout(form)
        self.e_name = QLineEdit()
        self.e_name.setMaxLength(32)
        self.e_name.textEdited.connect(lambda t: self._set("name", t))
        form.addRow("&Name:", self.e_name)
        self.b_colour = QPushButton()
        self.b_colour.clicked.connect(self.pick_colour)
        form.addRow("Colour:", self.b_colour)
        self.c_icon = QComboBox()
        for slot in store.ICONS:
            self.c_icon.addItem(ICON_TITLES[slot], slot)
        self.c_icon.currentIndexChanged.connect(lambda _i: self._set("icon", self.c_icon.currentData()))
        self.b_pic = QPushButton("&Picture file...")
        self.b_pic.clicked.connect(self.pick_picture)
        self.b_nopic = QPushButton("Use icon")
        self.b_nopic.clicked.connect(lambda: self._set_picture(None))
        icon_row = QHBoxLayout()
        icon_row.setSpacing(6)
        icon_row.addWidget(self.c_icon, 1)
        icon_row.addWidget(self.b_pic)
        icon_row.addWidget(self.b_nopic)
        form.addRow("Icon:", icon_row)
        self.l_pic = QLabel()
        self.l_pic.setObjectName("note")
        self.l_pic.setWordWrap(True)
        form.addRow("", self.l_pic)
        self.x_text = QCheckBox("Show name and summary on the wheel")
        self.x_text.toggled.connect(lambda v: self._set("show_text", v, immediate=True))
        form.addRow("", self.x_text)
        self.x_restore = QCheckBox("Restore previous desktop settings (like Normal)")
        self.x_restore.toggled.connect(lambda v: self._set("restore", v))
        form.addRow("", self.x_restore)

        self.g_set = SurfaceCard("What this preset sets")
        right.addWidget(self.g_set)
        g = QFormLayout()
        g.setVerticalSpacing(8)
        g.setHorizontalSpacing(12)
        self.g_set.vbox.addLayout(g)
        self.rows = {}

        def tri(key, on="On", off="Off"):
            c = QComboBox()
            c.addItem("Leave as is", None)
            c.addItem(on, True)
            c.addItem(off, False)
            c.currentIndexChanged.connect(lambda _i, k=key, w=c: self._set_setting(k, w.currentData()))
            return c

        self.c_gm = tri("gamemode")
        self.c_comp = tri("compositor", "On (costs frames in games)", "Off")
        self.c_fx = None
        if levers.beauty and getattr(levers.beauty, "BETA1_VISIBLE", True):
            self.c_fx = QComboBox()
            self.c_fx.addItem("Leave as is", None)
            self.c_fx.addItem("See-through while dragging, window contents while dragging", True)
            self.c_fx.currentIndexChanged.connect(lambda _i: self._fx_changed())
        self.c_cpu = QComboBox()
        for t, d in (("Leave as is", None), ("Automatic split", "auto"), ("Your CPU map (manual)", "manual"),
                     ("No split", "off")):
            self.c_cpu.addItem(t, d)
        self.c_cpu.currentIndexChanged.connect(lambda _i: self._set_setting("gamemode_cpu", self.c_cpu.currentData()))
        self.c_vs = tri("vsync")
        self.c_cap = QComboBox()
        for t, d in (("Leave as is", None), ("No cap", 0), ("Refresh rate - 3", "auto"), ("Fixed", "fixed")):
            self.c_cap.addItem(t, d)
        self.s_cap = QSpinBox()
        self.s_cap.setRange(1, 1000)
        self.s_cap.setSuffix(" FPS")
        self.c_cap.currentIndexChanged.connect(lambda _i: self._cap_changed())
        self.s_cap.valueChanged.connect(lambda _v: self._cap_changed(coalesce=True))
        cap = QHBoxLayout()
        cap.setSpacing(6)
        cap.addWidget(self.c_cap)
        cap.addWidget(self.s_cap)
        self.c_gpu = QComboBox()
        self.c_gpu.addItem("Leave as is", None)
        self.c_gpu.addItem("Set to", "set")
        self.s_gpu = QSpinBox()
        self.s_gpu.setRange(30, 1000)
        self.s_gpu.setSuffix(" W")
        self.s_gpu.setValue(200)
        self.c_gpu.currentIndexChanged.connect(lambda _i: self._gpu_changed())
        self.s_gpu.valueChanged.connect(lambda _v: self._gpu_changed(coalesce=True))
        gpu = QHBoxLayout()
        gpu.setSpacing(6)
        gpu.addWidget(self.c_gpu)
        gpu.addWidget(self.s_gpu)
        self.c_plan = QComboBox()
        self.c_plan.currentIndexChanged.connect(lambda _i: self._set_setting("power_plan", self.c_plan.currentData()))
        self.when = {}
        self.controls = {}
        rows = [("compositor", self.c_comp)] + ([(levers.beauty.SETTING, self.c_fx)] if self.c_fx else [])
        for key, w in rows + [("gamemode", self.c_gm), ("gamemode_cpu", self.c_cpu), ("fps_cap", cap),
                               ("vsync", self.c_vs), ("gpu_watts", gpu), ("power_plan", self.c_plan)]:
            box = QVBoxLayout()
            box.setSpacing(2)
            if isinstance(w, QHBoxLayout):
                box.addLayout(w)
                self.controls[key] = [w.itemAt(idx).widget() for idx in range(w.count()) if w.itemAt(idx).widget()]
            else:
                box.addWidget(w)
                self.controls[key] = [w]
            note = QLabel()
            note.setObjectName("note")
            note.setWordWrap(True)
            note.setVisible(False)
            box.addWidget(note)
            self.when[key] = note
            g.addRow(TITLES[key] + ":", box)
        right.addStretch(1)

        # right: balanced hero preview column (Split Arc Blades preview + SegBar + Start glow swatches)
        hero = SurfaceCard(object_name="heroCard", padding=(16, 14, 16, 16), spacing=10)
        top.addWidget(hero)
        prow = QHBoxLayout()
        prow.setSpacing(8)
        ptitle = QLabel("Live preview")
        ptitle.setObjectName("cardTitle")
        prow.addWidget(ptitle)
        prow.addStretch(1)
        seg = SegBar()
        self.b_prev_dark = seg.add_option("Dark", checked=(self._preview_mode == "dark"),
                                          on_click=lambda: self.set_preview_mode("dark"))
        self.b_prev_light = seg.add_option("Light", checked=(self._preview_mode == "light"),
                                           on_click=lambda: self.set_preview_mode("light"))
        prow.addWidget(seg)
        hero.vbox.addLayout(prow)

        self.preview_wheel = WheelPreview(on_select=self._select_id, pixmap_for=self.pixmap_for)
        hero.vbox.addWidget(self.preview_wheel, 0, Qt.AlignmentFlag.AlignCenter)

        phint = QLabel("Click any blade to select it")
        phint.setObjectName("note")
        phint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero.vbox.addWidget(phint)

        glow_head = QLabel("Start button glow")
        glow_head.setObjectName("cardTitle")
        hero.vbox.addWidget(glow_head)
        self.glow_panel = QWidget()
        self.glow_box = QVBoxLayout(self.glow_panel)
        self.glow_box.setContentsMargins(0, 0, 0, 0)
        self.glow_box.setSpacing(4)
        hero.vbox.addWidget(self.glow_panel)
        self.glow_rows = []            # QLabels, reused (never deleted while shown)
        hero.vbox.addStretch(1)

        self.l_snap = QLabel()
        self.l_snap.setObjectName("note")
        self.l_snap.setWordWrap(True)
        root.addWidget(self.l_snap)
        self.l_status = QLabel()
        self.l_status.setObjectName("status")
        self.l_status.setWordWrap(True)
        self.b_defaults = QPushButton("Reset to &defaults")
        self.b_defaults.clicked.connect(self.defaults)
        self.b_apply = QPushButton("Apply &now")
        self.b_apply.clicked.connect(self.apply_now)
        self.b_save = QPushButton("&Save")
        self.b_save.setDefault(True)
        self.b_save.clicked.connect(self.save)
        self.b_close = QPushButton("&Close")
        self.b_close.clicked.connect(self.close)
        self._footer = QWidget()
        bottom = QHBoxLayout(self._footer)
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.addWidget(self.b_defaults)
        bottom.addWidget(self.l_status, 1)
        bottom.addWidget(self.b_apply)
        bottom.addWidget(self.b_save)
        bottom.addWidget(self.b_close)
        self._footer.setVisible(not self.embedded)
        root.addWidget(self._footer)
        gate = fence.gate(self.ctx.env)
        if gate:
            self.b_apply.setEnabled(False)
            self.b_apply.setToolTip(gate)
        self.resize(1120, 660)

    # -- list ----------------------------------------------------------------------------------
    def _swatch(self, colour):
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        pa = QPainter(pm)
        pa.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pa.setPen(Qt.PenStyle.NoPen)
        pa.setBrush(QColor(colour))
        pa.drawEllipse(2, 2, 12, 12)
        pa.end()
        return QIcon(pm)

    def _select_id(self, pid):
        for i, p in enumerate(self.items):
            if p["id"] == pid:
                self.select(i)
                return

    def set_preview_mode(self, mode):
        self._preview_mode = "light" if mode == "light" else "dark"
        self.b_prev_dark.setChecked(self._preview_mode == "dark")
        self.b_prev_light.setChecked(self._preview_mode == "light")
        self.preview()

    def preview_pixmap(self):
        if self._preview_timer.isActive():
            self._flush_preview()
        return self.preview_wheel.pixmap

    def fill_list(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        st = store.read_state()
        self._active_id = st.get("active")
        for p in self.items:
            it = QListWidgetItem(self._swatch(p["colour"]), p["name"] + ("  •  Active" if p["id"] == self._active_id else ""))
            self.list.addItem(it)
        self.list.blockSignals(False)
        n = len(self.items)
        self.b_add.setEnabled(n < store.MAX_PRESETS)
        self.b_del.setEnabled(n > store.MIN_PRESETS)
        snap = st.get("snapshot")
        if snap:
            from nfua_common import fmt
            self.l_snap.setText("Saved settings for Normal: from %s (%d file(s), %s)." % (
                fmt.datetime(snap.get("taken_at")), len(snap.get("files") or {}),
                ", ".join(TITLES[k] for k in (snap.get("commands") or {})) or "no switches"))
        else:
            self.l_snap.setText("Nothing saved for Normal yet: the first preset you apply saves the settings it changes.")
        self.select(min(max(select if select is not None else self.cur, 0), n - 1), force=True)

    def select(self, i, force=False):
        if i < 0 or i >= len(self.items):
            return
        if i == self.cur and not force:
            return
        self.cur = i
        if self.list.currentRow() != i:
            self.list.blockSignals(True)
            self.list.setCurrentRow(i)
            self.list.blockSignals(False)
        self._load(self.items[i])
        self.b_up.setEnabled(i > 0)
        self.b_down.setEnabled(i < len(self.items) - 1)

    def _load(self, p):
        self._loading = True
        try:
            self.e_name.setText(p["name"])
            self.b_colour.setText(p["colour"])
            self.b_colour.setIcon(self._swatch(p["colour"]))
            self.c_icon.setCurrentIndex(max(0, self.c_icon.findData(p["icon"])))
            self.x_text.setChecked(p.get("show_text", True) is not False)
            self._pic_label(p)
            self.x_restore.setChecked(p["restore"])
            self.g_set.setEnabled(not p["restore"])
            st = p["settings"]
            for key, c in (("gamemode", self.c_gm), ("vsync", self.c_vs), ("compositor", self.c_comp)):
                c.setCurrentIndex({None: 0, True: 1, False: 2}[st.get(key)])
            if self.c_fx is not None:
                self.c_fx.setCurrentIndex(0 if not st.get(levers.beauty.SETTING) else 1)
            self.c_cpu.setCurrentIndex(max(0, self.c_cpu.findData(st.get("gamemode_cpu"))))
            cap = st.get("fps_cap")
            if cap is None or cap == 0 or cap == "auto":
                self.c_cap.setCurrentIndex(self.c_cap.findData(cap))
            else:
                self.c_cap.setCurrentIndex(3)
                self.s_cap.setValue(int(cap))
            cap_fixed = self.c_cap.currentData() == "fixed"
            self.s_cap.setEnabled(cap_fixed)
            self.s_cap.setVisible(cap_fixed)
            gw = st.get("gpu_watts")
            self.c_gpu.setCurrentIndex(0 if gw is None else 1)
            if gw is not None:
                self.s_gpu.setValue(int(gw))
            self.s_gpu.setEnabled(gw is not None)
            self.s_gpu.setVisible(gw is not None)
            self.c_plan.clear()
            self.c_plan.addItem("Leave as is", None)
            info = levers.power_info(self.ctx) or {}
            offered = info.get("offered") or []
            for name in offered:
                self.c_plan.addItem(PLAN_TITLES.get(name, name), name)
            want = st.get("power_plan")
            if want and want not in offered:
                self.c_plan.addItem("%s (not offered on this PC)" % PLAN_TITLES.get(want, want), want)
            self.c_plan.setCurrentIndex(max(0, self.c_plan.findData(want)))
            self.c_gpu.setEnabled(levers.gpu_info(self.ctx) is not None or gw is not None)
        finally:
            self._loading = False
        self._notes()

    def _pic_label(self, p):
        f = p.get("icon_file")
        self.b_nopic.setEnabled(bool(f))
        if not f:
            self.l_pic.setText("")
            self.l_pic.setVisible(False)
        elif os.path.isfile(os.path.expanduser(f)):
            self.l_pic.setText("Picture: %s (replaces icon)" % os.path.basename(f))
            self.l_pic.setVisible(True)
        else:
            self.l_pic.setText("Picture %s cannot be read: showing icon" % os.path.basename(f))
            self.l_pic.setVisible(True)

    def _schedule_preview(self):
        self._preview_timer.start()

    def _flush_preview(self):
        self._preview_timer.stop()
        self.preview()

    def _update_glow_rows(self):
        while len(self.glow_rows) < store.MAX_PRESETS:
            row = QLabel(self.glow_panel)
            row.setObjectName("glow-row")
            self.glow_box.addWidget(row)
            self.glow_rows.append(row)
        for n, row in enumerate(self.glow_rows):
            row.setVisible(n < len(self.items))
        for p, row in zip(self.items, self.glow_rows):
            g = store.glow_colour(p)
            if g:                   # rich text: the preset's own name escaped (a "<" or "&" in it is text)
                row.setTextFormat(Qt.TextFormat.RichText)
                row.setText('<span style="background:%s; border-radius:3px;">&nbsp;&nbsp;&nbsp;</span>&nbsp; %s'
                            % (g, html.escape(p["name"])))
                row.setToolTip("%s Start button glow: %s" % (p["name"], g))
            else:
                row.setTextFormat(Qt.TextFormat.PlainText)
                row.setText("%s: no glow" % p["name"])
                row.setToolTip("%s restores your previous settings without a glow" % p["name"])
            row.setProperty("glow", g)

    def preview(self):
        """Redraw the interactive preview wheel and glow swatches from the list being edited."""
        self._preview_timer.stop()
        order = store.wheel_order(self.items)
        sel_id = self.items[self.cur]["id"] if 0 <= self.cur < len(self.items) else None
        self.preview_wheel.set_data(order, self._preview_mode, self._active_id, sel_id)
        self._update_glow_rows()

    def _update_notes(self):
        p = self.items[self.cur]
        for key, label in self.when.items():
            v = p["settings"].get(key)
            if p["restore"]:
                label.setText("")
                label.setVisible(False)
                continue
            if v is None:
                if key == "gpu_watts" and not self.ctx.has_nvidia():
                    msg = levers.NOT_GPU
                elif key == "gpu_watts" and levers.gpu_info(self.ctx) is None:
                    msg = levers.NOT_YET
                else:
                    msg = ""
                label.setText(msg)
                label.setVisible(bool(msg))
                continue
            pl = levers.plan(key, v, self.ctx)
            bits = []
            short = levers.short_when(pl["when"]) if pl["when"] else ""
            if short and short != "now":
                bits.append(short)
            bits += pl["notes"]
            txt = " · ".join(bits)
            tip = "\n".join(pl["when"] + pl["notes"])
            label.setText(txt)
            label.setVisible(bool(txt))
            label.setToolTip(tip)
            for w in self.controls.get(key, ()):
                w.setToolTip(tip)

    def _notes(self, coalesce_preview=False):
        if coalesce_preview:
            self._schedule_preview()
        else:
            self.preview()
        self._update_notes()

    # -- edits ---------------------------------------------------------------------------------
    def _set(self, key, value, immediate=False):
        if self._loading or self.cur < 0:
            return
        p = self.items[self.cur]
        p[key] = value
        if key in ("name", "colour"):
            it = self.list.item(self.cur)
            if it:
                it.setText(p["name"] + ("  •  Active" if p["id"] == self._active_id else ""))
                it.setIcon(self._swatch(p["colour"]))
            self._update_glow_rows()
        if key == "restore":
            self.g_set.setEnabled(not value)
            self._notes()
        elif immediate:
            self.preview()
        else:
            self._schedule_preview()
        self._dirty()

    def _set_setting(self, key, value, coalesce=False):
        if self._loading or self.cur < 0:
            return
        self.items[self.cur]["settings"][key] = value
        self._notes(coalesce_preview=coalesce)
        self._dirty()

    def _cap_changed(self, coalesce=False):
        d = self.c_cap.currentData()
        cap_fixed = d == "fixed"
        self.s_cap.setEnabled(cap_fixed)
        self.s_cap.setVisible(cap_fixed)
        self._set_setting("fps_cap", self.s_cap.value() if cap_fixed else d, coalesce=coalesce)

    def _fx_changed(self):
        p = self.items[self.cur] if self.cur >= 0 else None
        if p is None or self._loading:
            return
        cur = p["settings"].get(levers.beauty.SETTING)
        want = self.c_fx.currentData()
        self._set_setting(levers.beauty.SETTING, cur if (want and cur) else want)

    def _gpu_changed(self, coalesce=False):
        d = self.c_gpu.currentData()
        gpu_set = d == "set"
        self.s_gpu.setEnabled(gpu_set)
        self.s_gpu.setVisible(gpu_set)
        self._set_setting("gpu_watts", self.s_gpu.value() if gpu_set else None, coalesce=coalesce)

    def _set_status(self, text):
        self.l_status.setText(text)
        if self.on_status:
            self.on_status()

    def _dirty(self):
        self._set_status("Changed: not saved yet." if self.changed() else "")

    def changed(self):
        return self.items != self.saved

    def pick_picture(self):
        """The desktop's Open dialog (nfua_common.qt.filedialog: the chooser portal, Qt's dialog in the
        shell's look without one); it returns the path, "" when cancelled."""
        if not 0 <= self.cur < len(self.items):
            return
        p = self.items[self.cur]
        start = os.path.dirname(os.path.expanduser(p.get("icon_file") or "")) or os.path.expanduser("~/Pictures")
        path = filedialog.open(self, "Picture for %s" % p["name"], folder=start, filters=PICTURE_FILTER)
        if isinstance(path, str) and path:
            self._set_picture(path)

    def _set_picture(self, path):
        if self.cur < 0:
            return
        home = os.path.expanduser("~")
        if path and path.startswith(home + os.sep):
            path = "~" + path[len(home):]
        self._set("icon_file", path or None, immediate=True)
        self._pic_label(self.items[self.cur])

    def pick_colour(self):
        p = self.items[self.cur]
        c = QColorDialog.getColor(QColor(p["colour"]), self, "Colour of %s" % p["name"])
        if c.isValid():
            self._set("colour", c.name(), immediate=True)
            self.b_colour.setText(c.name())
            self.b_colour.setIcon(self._swatch(c.name()))

    def add(self):
        if len(self.items) >= store.MAX_PRESETS:
            return
        names = {p["name"].lower() for p in self.items}
        n = 1
        while "preset %d" % n in names:
            n += 1
        self.items.append({"id": "preset-%d" % n, "name": "Preset %d" % n, "colour": "#8764b8",
                           "icon": "presets.custom", "icon_file": None, "show_text": True, "restore": False,
                           "settings": {k: None for k in levers.SETTINGS}})
        self.fill_list(len(self.items) - 1)
        self._dirty()

    def remove(self):
        if len(self.items) <= store.MIN_PRESETS or self.cur < 0:
            return
        del self.items[self.cur]
        self.fill_list(min(self.cur, len(self.items) - 1))
        self._dirty()

    def move(self, step):
        i, j = self.cur, self.cur + step
        if not (0 <= j < len(self.items)):
            return
        self.items[i], self.items[j] = self.items[j], self.items[i]
        self.fill_list(j)
        self._dirty()

    def defaults(self):
        self.items = store.check_presets(copy.deepcopy(store.DEFAULTS))
        self.fill_list(0)
        self._dirty()

    def save(self):
        try:
            self.items = store.save(self.items)
        except (ValueError, OSError, fence.Refused) as e:
            self._set_status("Not saved: %s" % e)
            return False
        self.saved = copy.deepcopy(self.items)
        self._set_status("Saved.")
        self.fill_list(self.cur)
        return True

    def apply_now(self):
        if self.changed() and not self.save():
            return
        if self.on_apply and 0 <= self.cur < len(self.items):
            self.on_apply(self.items[self.cur])
            self._set_status("Applying %s..." % self.items[self.cur]["name"])

    def closeEvent(self, e):
        if self.embedded:
            e.accept()
            return
        if self.changed() and not getattr(self, "quiet_close", False):
            r = QMessageBox.question(self, DISPLAY_NAME, "Save the changed presets?",
                                     QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                     | QMessageBox.StandardButton.Cancel)
            if r == QMessageBox.StandardButton.Cancel or (r == QMessageBox.StandardButton.Save and not self.save()):
                e.ignore()
                return
        self._preview_timer.stop()
        e.accept()

    def state(self):
        return {"visible": self.isVisible(), "presets": [p["name"] for p in self.items], "current": self.cur,
                "changed": self.changed(), "status": self.l_status.text(),
                "glow": {p["id"]: store.glow_colour(p) for p in self.items}}
