"""The "Desktop" page (stage C, "Paint for settings"): the miniature desktop, the chosen element's
properties (colour editor, numbers, choices), one undo stack, "Live sync to desktop", Apply,
Roll back, Save as preset. Reading and writing the apps run on a worker thread."""
import os

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from .. import gate, presets, scene
from . import dialogs
from .canvas import Canvas
from .colour import ColourEditor, OptionalColour
from .presetspage import Worker

SYNC_DELAY_MS = 700
TITLES = {"mode": "Dark and light mode", "taskbar": "Taskbar", "frames": "Window frames",
          "alttab": "Task switcher", "startmenu": "Start menu", "wallpaper": "Desktop background",
          "accent": "Accent colour", "fonts": "Fonts by role", "desktop": "Desktop icons",
          "notes": "Notification Center"}


def _blank_scene():
    vals = {pid: dict(v) for pid, v in scene.DEFAULTS.items()}
    return scene.Scene(vals, {pid: "not read yet" for pid in vals})


class LivePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.worker = Worker(self)
        self.scene = _blank_scene()
        self.loaded = False
        self.loading = False
        self.syncing = False
        self.sync_again = False
        self.last_sync = None
        self.editors = {}
        self._drag_key = None
        self.sync_timer = QTimer(self)
        self.sync_timer.setSingleShot(True)
        self.sync_timer.setInterval(SYNC_DELAY_MS)
        self.sync_timer.timeout.connect(self.sync)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        top = QHBoxLayout()
        self.show_start = QCheckBox("&Start menu")
        self.show_notes = QCheckBox("&Notifications")
        self.show_alttab = QCheckBox("&Task switcher")
        for cb in (self.show_start, self.show_notes, self.show_alttab):
            cb.toggled.connect(self.overlays)
            top.addWidget(cb)
        top.addStretch(1)
        self.live = QCheckBox("&Live sync to desktop")
        self.live.setToolTip("Every change goes to the real desktop a moment later (the first one keeps a backup)")
        self.live.toggled.connect(lambda on: self.schedule() if on else None)
        top.addWidget(self.live)
        lay.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.canvas = Canvas(self.scene)
        self.canvas.picked.connect(self.pick)
        self.canvas.changed.connect(self.changed)
        self.canvas.sampled.connect(self.sampled)
        split.addWidget(self.canvas)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 0, 0, 0)
        self.el_title = QLabel()
        self.el_title.setObjectName("title")
        self.el_note = QLabel()
        self.el_note.setObjectName("dim")
        self.el_note.setWordWrap(True)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setWidget(self.form_host)
        sl.addWidget(self.el_title)
        sl.addWidget(self.el_note)
        sl.addWidget(sc, 1)
        split.addWidget(side)
        split.setStretchFactor(0, 1)
        split.setSizes([980, 460])
        lay.addWidget(split, 1)
        bottom = QHBoxLayout()
        self.undo_btn = QPushButton("&Undo")
        self.redo_btn = QPushButton("&Redo")
        self.apply_btn = QPushButton("&Apply to desktop")
        self.rollback_btn = QPushButton("Roll &back")
        self.save_btn = QPushButton("Save as &preset...")
        self.reload_btn = QPushButton("Read the desktop a&gain")
        for b in (self.undo_btn, self.redo_btn, self.apply_btn, self.rollback_btn, self.save_btn, self.reload_btn):
            bottom.addWidget(b)
        bottom.addStretch(1)
        self.undo_btn.clicked.connect(lambda: self.undo())
        self.redo_btn.clicked.connect(lambda: self.redo())
        self.apply_btn.clicked.connect(lambda: self.sync())
        self.rollback_btn.clicked.connect(lambda: self.roll_back())
        self.save_btn.clicked.connect(lambda: self.save_preset())
        self.reload_btn.clicked.connect(lambda: self.load())
        lay.addLayout(bottom)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.pick("title")
        self.update_buttons()

    # ------------------------------------------------------------ loading
    def load(self):
        if self.loading:
            return None
        self.loading = True
        self.status.setText("Reading the desktop ...")
        self.update_buttons()
        return self.worker.run(lambda: scene.Scene.load(), self._loaded)

    def _loaded(self, res):
        self.loading = False
        if isinstance(res, Exception):
            self.status.setText("The desktop could not be read: %s" % res)
            self.update_buttons()
            return
        self.scene = res
        self.canvas.scene = res
        self.loaded = True
        res.listeners.append(lambda part, key: self.after_change())
        missing = ["%s (%s)" % (TITLES.get(p, p), why) for p, why in res.readable.items() if why is not True]
        self.status.setText("Read." + (" Shown with defaults, not changeable: %s." % ", ".join(missing) if missing else ""))
        self.pick(self.canvas.selected)
        self.canvas.update()
        self.update_buttons()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self.loaded and not self.loading:
            QTimer.singleShot(0, self.load)

    # ------------------------------------------------------------ the element panel
    def pick(self, el):
        if el not in scene.ELEMENTS:
            el = "wallpaper"
        self.canvas.selected = el
        title, props = scene.ELEMENTS[el]
        self.el_title.setText(title)
        while self.form.rowCount():
            self.form.removeRow(0)
        self.editors = {}
        notes = []
        for part, key, kind, label, extra in props:
            ok = self.scene.editable(part)
            if not ok:
                why = self.scene.readable.get(part)
                notes.append("%s: %s" % (TITLES.get(part, part), why))
            w = self.editor_for(part, key, kind, extra)
            w.setEnabled(ok)
            w.setObjectName("prop-%s-%s" % (part, key))
            self.form.addRow(label, w)
            self.editors[(part, key)] = w
        self.el_note.setText(" ".join(sorted(set(notes))) + ("" if not self.win.gate_text else
                                                          " Preview only: nothing is written from an automation session."))
        self.canvas.update()

    def editor_for(self, part, key, kind, extra):
        val = self.scene.get(part, key)
        if kind == "colour":
            w = ColourEditor()
            w.set_colour(val)
            w.changed.connect(lambda v, final, p=part, k=key: self.edit(p, k, v, final))
            w.eyedrop.connect(lambda p=part, k=key: self.start_eyedrop(p, k))
            return w
        if kind == "colour_opt":
            w = OptionalColour()
            w.set_value(val, self.scene.shown_colour(part, extra))
            w.changed.connect(lambda v, final, p=part, k=key: self.edit(p, k, v, final))
            w.eyedrop.connect(lambda p=part, k=key: self.start_eyedrop(p, k))
            return w
        if kind == "int":
            w = QSpinBox()
            w.setRange(*extra)
            w.setSpecialValueText("")
            if isinstance(val, int):
                w.setValue(val)
            w.valueChanged.connect(lambda v, p=part, k=key: self.edit(p, k, v, True))
            return w
        if kind == "choice":
            w = QComboBox()
            for c in extra:
                w.addItem(c, c)
            if val in extra:
                w.setCurrentIndex(extra.index(val))
            w.currentIndexChanged.connect(lambda _i, ww=w, p=part, k=key: self.edit(p, k, ww.currentData(), True))
            return w
        if kind == "font":
            w = QComboBox()
            w.setEditable(True)
            for c in extra:
                w.addItem(c, c)
            if val not in extra:
                w.addItem(val, val)
            w.setCurrentIndex(w.findData(val))
            w.activated.connect(lambda _i, ww=w, p=part, k=key: self.edit(p, k, ww.currentText(), True))
            w.lineEdit().editingFinished.connect(lambda ww=w, p=part, k=key: self.edit(p, k, ww.currentText(), True))
            return w
        if kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(val))
            w.toggled.connect(lambda v, p=part, k=key: self.edit(p, k, v, True))
            return w
        host = QWidget()
        hl = QHBoxLayout(host)
        hl.setContentsMargins(0, 0, 0, 0)
        e = QLineEdit(val or "")
        e.setReadOnly(True)
        b = QPushButton("&Browse...")
        b.clicked.connect(lambda _c=False, p=part, k=key, ee=e: self.browse(p, k, ee))
        hl.addWidget(e, 1)
        hl.addWidget(b)
        return host

    def refresh_editors(self):
        """Show the scene's values in the panel without firing edits (after undo / a drag)."""
        for (part, key), w in self.editors.items():
            v = self.scene.get(part, key)
            w.blockSignals(True)
            if isinstance(w, OptionalColour):
                w.set_value(v, self.scene.shown_colour(part, key.split(".", 1)[-1]))
            elif isinstance(w, ColourEditor):
                w.set_colour(v)
            elif isinstance(w, QSpinBox) and isinstance(v, int):
                w.setValue(v)
            elif isinstance(w, QComboBox):
                i = w.findData(v)
                if i < 0 and w.isEditable():
                    w.addItem(v, v)
                    i = w.findData(v)
                if i >= 0:
                    w.setCurrentIndex(i)
            elif isinstance(w, QCheckBox):
                w.setChecked(bool(v))
            else:
                le = w.findChild(QLineEdit)
                if le is not None:
                    le.setText(v or "")
            w.blockSignals(False)

    # ------------------------------------------------------------ edits
    def edit(self, part, key, value, final):
        el = self.canvas.selected
        kind, extra = None, None
        for p in scene.ELEMENTS[el][1]:
            if p[0] == part and p[1] == key:
                kind, extra = p[2], p[4]
        try:
            value = scene.valid(kind, extra, value)
        except ValueError as e:
            self.status.setText("%s: %s" % (key, e))
            return False
        bad = scene.pair_problem(self.scene.values, part, key, value)
        if bad:
            self.status.setText("%s: %s" % (key, bad))
            self.refresh_editors()
            return False
        merge = self._drag_key == (part, key)
        changed = self.scene.set(part, key, value, merge=merge)
        self._drag_key = None if final else (part, key)
        if changed:
            if value is None:                 # the look's own colour: show it in the editor
                self.refresh_editors()
            self.canvas.update()
        return changed

    def start_eyedrop(self, part, key):
        self._eyedrop_target = (part, key)
        self.canvas.eyedropper = True
        self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        self.status.setText("Click anywhere in the picture of the desktop to take its colour.")

    def sampled(self, hexv):
        target = getattr(self, "_eyedrop_target", None)
        if not target:
            return
        self._eyedrop_target = None
        self._drag_key = None
        self.scene.set(target[0], target[1], hexv)
        self.refresh_editors()
        self.status.setText("Took %s." % hexv)
        self.canvas.update()

    def browse(self, part, key, edit):
        path = self.win.ask_open("Background picture", [("Pictures", ["*.png", "*.jpg", "*.jpeg", "*.webp", "*.svg"]),
                                                        ("All files", ["*"])])
        if path and os.path.isfile(path):
            self.scene.set(part, key, path)
            if part == "wallpaper" and self.scene.get("wallpaper", "mode") != "picture":
                self.scene.set("wallpaper", "mode", "picture")       # as the desktop does for a picture
                self.refresh_editors()
            edit.setText(path)
            self.canvas.update()

    def changed(self):
        self.refresh_editors()

    def after_change(self):
        """Every change of the scene (edits, drags, undo, redo)."""
        self.update_buttons()
        n = sum(len(v) for v in self.scene.pending().values())
        if n and not self.syncing:
            self.status.setText("%d change%s not on the desktop yet." % (n, "" if n == 1 else "s"))
        self.schedule()

    def schedule(self):
        if self.live.isChecked() and self.scene.pending() and not self.win.gate_text:
            self.sync_timer.start()

    def undo(self):
        r = self.scene.undo()
        self.refresh_editors()
        self.canvas.update()
        return r

    def redo(self):
        r = self.scene.redo()
        self.refresh_editors()
        self.canvas.update()
        return r

    def overlays(self):
        self.canvas.show_start = self.show_start.isChecked()
        self.canvas.show_notes = self.show_notes.isChecked()
        self.canvas.show_alttab = self.show_alttab.isChecked()
        self.canvas.update()

    # ------------------------------------------------------------ writing
    def sync(self):
        if self.win.gate_text or not self.loaded:
            return None
        if self.syncing:
            self.sync_again = True
            return None
        if not self.scene.pending():
            return None
        self.syncing = True
        self.update_buttons()
        self.status.setText("Writing to the desktop ...")
        return self.worker.run(lambda: self.scene.sync(), self._synced)

    def _synced(self, res):
        self.syncing = False
        self.last_sync = res
        if isinstance(res, Exception):
            self.status.setText("Not written: %s" % res)
        elif res is not None:
            bad = ["%s: %s" % (TITLES.get(p, p), r.get("error") or ", ".join(sorted(r.get("refused", {}))))
                   for p, r in res.parts.items() if r.get("error") or r.get("refused")]
            self.status.setText("On the desktop." + (" Not taken: %s." % "; ".join(bad) if bad else ""))
        self.update_buttons()
        if self.sync_again:
            self.sync_again = False
            self.schedule() if self.live.isChecked() else None

    def roll_back(self):
        if self.win.gate_text or not presets.backups():
            return None
        self.syncing = True
        self.update_buttons()
        self.status.setText("Rolling back ...")

        def go():
            r = presets.roll_back()
            return r, scene.Scene.load()
        return self.worker.run(go, self._rolled)

    def _rolled(self, res):
        self.syncing = False
        if isinstance(res, Exception):
            self.status.setText("Not rolled back: %s" % res)
            self.update_buttons()
            return
        _r, sc = res
        self._loaded(sc)
        if _r and not _r.ok:
            errs = ["%s: %s" % (pid, v["error"]) for pid, v in _r.parts.items() if v.get("error")]
            refs = ["%s: %s" % (pid, ", ".join("%s (%s)" % kv for kv in sorted(v["refused"].items())))
                    for pid, v in _r.parts.items() if v.get("refused")]
            notes = "; ".join(errs + refs)
            head = "Roll back had errors (backup kept)" if errs else "Rolled back, with notes"
            self.status.setText("%s: %s" % (head, notes) if notes else head)
        else:
            self.status.setText("Rolled back: the desktop is as it was before editing.")

    def save_preset(self, name=None):
        if self.win.gate_text or not self.loaded:
            return None
        name = name or dialogs.ask_text(self, "Save as preset", "Name of the preset:", "My desktop")
        if not name:
            return None
        try:
            path = presets.store_preset(self.scene.to_preset(name))
        except (gate.Refused, OSError) as e:
            self.status.setText("Not saved: %s" % e)
            return None
        self.status.setText("Saved as the preset “%s” (Presets page)." % name)
        self.win.presets_page.reload(select=name)
        return path

    def update_buttons(self):
        ro = bool(self.win.gate_text)
        busy = self.syncing or self.loading
        self.undo_btn.setEnabled(bool(self.scene.undo_stack))
        self.redo_btn.setEnabled(bool(self.scene.redo_stack))
        self.apply_btn.setEnabled(not ro and not busy and bool(self.scene.pending()))
        self.rollback_btn.setEnabled(not ro and not busy and bool(presets.backups()))
        self.save_btn.setEnabled(not ro and self.loaded)
        self.live.setEnabled(not ro)
        self.reload_btn.setEnabled(not busy)

    def status_fields(self):
        return {"loaded": self.loaded, "selected": self.canvas.selected, "pending": self.scene.pending(),
                "undo": len(self.scene.undo_stack), "redo": len(self.scene.redo_stack),
                "live": self.live.isChecked(), "syncing": self.syncing, "paints": self.canvas.paints}
