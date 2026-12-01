"""The rebind editor: a key combination + what it should do, with a live dry-run plan below
(what it replaces, where it would write, conflicts, safety). In this version Apply stays off:
the writers come in milestone 3, and an automation session never writes."""
import html

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                             QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton,
                             QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)

from . import catalog, combo, gate, plan, xkb
from .view import COLOURS

KINDS = [("program", "Launch app"), ("shell", "System action"), ("wm", "Window action"),
         ("key", "Remap key"), ("none", "Disable"), ("default", "Default")]
APPLY_NOW = "Apply writes the change; it can be undone (Undo, or nfua-keybinder --undo)."

_QT_KEYSYM = {
    Qt.Key.Key_Escape: "Escape", Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backtab: "ISO_Left_Tab",
    Qt.Key.Key_Backspace: "BackSpace", Qt.Key.Key_Return: "Return", Qt.Key.Key_Enter: "Return",
    Qt.Key.Key_Insert: "Insert", Qt.Key.Key_Delete: "Delete", Qt.Key.Key_Pause: "Pause",
    Qt.Key.Key_Print: "Print", Qt.Key.Key_SysReq: "Sys_Req", Qt.Key.Key_Home: "Home",
    Qt.Key.Key_End: "End", Qt.Key.Key_Left: "Left", Qt.Key.Key_Up: "Up",
    Qt.Key.Key_Right: "Right", Qt.Key.Key_Down: "Down", Qt.Key.Key_PageUp: "Prior",
    Qt.Key.Key_PageDown: "Next", Qt.Key.Key_CapsLock: "Caps_Lock", Qt.Key.Key_NumLock: "Num_Lock",
    Qt.Key.Key_ScrollLock: "Scroll_Lock", Qt.Key.Key_Space: "space", Qt.Key.Key_Menu: "Menu",
    Qt.Key.Key_VolumeMute: "XF86AudioMute", Qt.Key.Key_VolumeDown: "XF86AudioLowerVolume",
    Qt.Key.Key_VolumeUp: "XF86AudioRaiseVolume", Qt.Key.Key_MediaPlay: "XF86AudioPlay",
    Qt.Key.Key_MediaStop: "XF86AudioStop", Qt.Key.Key_MediaPrevious: "XF86AudioPrev",
    Qt.Key.Key_MediaNext: "XF86AudioNext", Qt.Key.Key_MediaPause: "XF86AudioPause",
    Qt.Key.Key_MicMute: "XF86AudioMicMute", Qt.Key.Key_HomePage: "XF86HomePage",
    Qt.Key.Key_Search: "XF86Search", Qt.Key.Key_LaunchMail: "XF86Mail",
    Qt.Key.Key_Calculator: "XF86Calculator", Qt.Key.Key_MonBrightnessUp: "XF86MonBrightnessUp",
    Qt.Key.Key_MonBrightnessDown: "XF86MonBrightnessDown", Qt.Key.Key_Sleep: "XF86Sleep",
    Qt.Key.Key_PowerOff: "XF86PowerOff",
    Qt.Key.Key_QuoteLeft: "grave", Qt.Key.Key_AsciiTilde: "asciitilde",
    Qt.Key.Key_Minus: "minus", Qt.Key.Key_Equal: "equal",
    Qt.Key.Key_BracketLeft: "bracketleft", Qt.Key.Key_BracketRight: "bracketright",
    Qt.Key.Key_Backslash: "backslash", Qt.Key.Key_Semicolon: "semicolon",
    Qt.Key.Key_Apostrophe: "apostrophe", Qt.Key.Key_Comma: "comma",
    Qt.Key.Key_Period: "period", Qt.Key.Key_Slash: "slash",
}
_MOD_QT_KEYS = {Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_AltGr,
                Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R}


def qt_event_to_combo(e):
    """(mods_set, keysym_or_None) from a QKeyEvent."""
    qt_mods = e.modifiers()
    mods = set()
    if qt_mods & Qt.KeyboardModifier.ControlModifier:
        mods.add("ctrl")
    if qt_mods & Qt.KeyboardModifier.ShiftModifier:
        mods.add("shift")
    if qt_mods & Qt.KeyboardModifier.AltModifier:
        mods.add("alt")
    if qt_mods & Qt.KeyboardModifier.MetaModifier:
        mods.add("super")
    k = e.key()
    if k in _MOD_QT_KEYS or k == 0 or k == Qt.Key.Key_unknown:
        nv = e.nativeVirtualKey()
        if nv and nv not in (0xFFE1, 0xFFE2, 0xFFE3, 0xFFE4, 0xFFE9, 0xFFEA, 0xFFEB, 0xFFEC):
            sym = _native_keysym_name(nv)
            if sym:
                return frozenset(mods), sym
        return frozenset(mods), None
    if k in _QT_KEYSYM:
        return frozenset(mods), _QT_KEYSYM[k]
    if Qt.Key.Key_F1 <= k <= Qt.Key.Key_F35:
        return frozenset(mods), "F%d" % (k - Qt.Key.Key_F1 + 1)
    if Qt.Key.Key_A <= k <= Qt.Key.Key_Z:
        return frozenset(mods), chr(ord("a") + (k - Qt.Key.Key_A))
    if Qt.Key.Key_0 <= k <= Qt.Key.Key_9:
        return frozenset(mods), chr(ord("0") + (k - Qt.Key.Key_0))
    nv = e.nativeVirtualKey()
    if nv:
        sym = _native_keysym_name(nv)
        if sym:
            return frozenset(mods), sym
    txt = (e.text() or "").strip()
    if len(txt) == 1 and txt.isascii() and txt.isprintable():
        return frozenset(mods), txt.lower() if txt.isalpha() else txt
    return frozenset(mods), None


def _native_keysym_name(nv):
    try:
        L = xkb._load()
        import ctypes
        b = ctypes.create_string_buffer(64)
        L.xkb_keysym_get_name(nv, b, 64)
        name = b.value.decode("ascii", "replace")
        return name if name and name != "NoSymbol" else None
    except Exception:
        return None


QSS = """
QDialog { background: %(bg)s; }
QLabel, QCheckBox, QRadioButton { color: %(text)s; }
QLabel#head { font-size: 16px; font-weight: bold; color: %(select)s; }
QLabel#dim { color: %(text_dim)s; }
QFrame#summary { background: %(board)s; border: 1px solid %(board_line)s; border-radius: 6px; padding: 6px 10px; }
QComboBox, QLineEdit, QSpinBox { background: %(key_bottom)s; color: %(text)s; border: 1px solid %(key_edge)s;
  border-radius: 4px; padding: 4px 8px; min-width: 200px; }
QComboBox QAbstractItemView { background: %(key_bottom)s; color: %(text)s; selection-background-color: %(sel_row)s;
  selection-color: %(text)s; }
QTextBrowser { background: %(board)s; color: %(text)s; border: 1px solid %(board_line)s; border-radius: 4px; }
QPushButton { background: %(key_top)s; color: %(text)s; border: 1px solid %(key_edge)s; border-radius: 4px; padding: 5px 14px; }
QPushButton:disabled { color: %(text_dim)s; }
QPushButton:hover { border-color: %(select)s; }
QPushButton#capture { background: %(board)s; border: 2px dashed %(key_edge_hi)s; border-radius: 6px;
  padding: 10px 16px; font-size: 14px; font-weight: bold; text-align: center; }
QPushButton#capture[recording="true"] { border: 2px solid %(select)s; color: %(select)s; background: %(alt_row)s; }
QPushButton#link { background: transparent; border: none; color: %(select)s; padding: 2px 4px; text-align: left; }
QPushButton#link:hover { text-decoration: underline; }
"""


def spin_colours(c=None):
    """The gamer table in the names spinlook wants (button, hover, pressed, text, borders)."""
    c = COLOURS if c is None else c
    return {"button": c["key_top"], "button_hover": c["sel_row"], "pressed": c["key_edge_hi"],
            "button_border": c["key_edge"], "button_border_disabled": c["key_edge"],
            "text": c["text"], "text_disabled": c["disabled"], "field_border": c["key_edge"]}


def spin_css():
    """Clear up / down buttons on the number boxes (spinlook; Qt scales: logical sizes, @2x arrows)."""
    from nfua_common import paths
    from . import spinlook
    return spinlook.spin_css(spin_colours(), scale=1, folder=paths.cache_dir("keybinder", "arrows"))


def dialog_qss(spin=True):
    """The dialog sheet + the shell's accent check boxes / radio buttons (house look) + the
    up / down buttons of number boxes."""
    from . import look
    sheet = QSS % COLOURS
    if spin:
        sheet += spin_css()
    try:
        from nfua_common import theme
        from nfua_common.qt import marks
        lib_c = look.library_table()
        sheet += theme.indicator_qss(lib_c, theme.METRICS, **marks.for_sheet(lib_c, theme.METRICS["indicator"]))
        sheet += theme.menu_qss(lib_c) + theme.scrollbar_qss(lib_c)
    except Exception:
        pass
    return sheet


def plain_buttons(bb):
    """No stock icons on the buttons (icons only come from slots)."""
    for b in bb.buttons():
        b.setIcon(QIcon())


class KeyCaptureButton(QPushButton):
    """Click and press any physical key combination to fill modifiers + keysym."""
    captured = pyqtSignal(object, str)

    def __init__(self, parent=None):
        super().__init__("Press keys to record\u2026", parent)
        self.setObjectName("capture")
        self.recording = False
        self._label = ""
        self.clicked.connect(self.toggle_recording)

    def set_display(self, text):
        self._label = text
        if not self.recording:
            self.setText(("Shortcut: %s  (click to change)" % text) if text else "Press keys to record\u2026")

    def toggle_recording(self):
        if self.recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self):
        self.recording = True
        self.setProperty("recording", True)
        self.style().unpolish(self)
        self.style().polish(self)
        self.setText("Press keys to record\u2026 (Esc to cancel)")
        self.setFocus()

    def stop_recording(self):
        self.recording = False
        self.setProperty("recording", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self.set_display(self._label)

    def focusOutEvent(self, e):
        if self.recording:
            self.stop_recording()
        super().focusOutEvent(e)

    def event(self, e):
        if self.recording and e.type() == QEvent.Type.KeyPress:
            self.keyPressEvent(e)
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if not self.recording:
            super().keyPressEvent(e)
            return
        if e.key() == Qt.Key.Key_Escape and e.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.stop_recording()
            return
        mods, sym = qt_event_to_combo(e)
        if sym:
            self.recording = False
            self.setProperty("recording", False)
            self.style().unpolish(self)
            self.style().polish(self)
            self.captured.emit(mods, sym)
        else:
            held = [combo.MOD_TEXT[m] for m in combo.MODS if m in mods]
            self.setText((" + ".join(held) + " + \u2026") if held else "Press keys to record\u2026 (Esc to cancel)")


class EditDialog(QDialog):
    def __init__(self, result, mods=(), keysym=None, parent=None, on_apply=None):
        super().__init__(parent)
        self.on_apply = on_apply
        self.result = result
        self.setWindowTitle("Edit shortcut")
        self.setStyleSheet(dialog_qss())
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        head = QLabel("Edit shortcut")
        head.setObjectName("head")
        lay.addWidget(head)

        self.capture = KeyCaptureButton(self)
        self.capture.captured.connect(self._on_captured)
        lay.addWidget(self.capture)

        self.advanced_btn = QPushButton("Advanced: manual modifiers & keysym \u25b8")
        self.advanced_btn.setObjectName("link")
        self.advanced_btn.setCheckable(True)
        self.advanced_btn.toggled.connect(self._toggle_advanced)
        lay.addWidget(self.advanced_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.advanced_box = QWidget()
        adv_l = QHBoxLayout(self.advanced_box)
        adv_l.setContentsMargins(0, 0, 0, 0)
        adv_l.addWidget(QLabel("Keys:"))
        self.mod_boxes = {}
        for m in combo.MODS:
            b = QCheckBox(combo.MOD_TEXT[m])
            b.setChecked(m in mods)
            b.toggled.connect(self.refresh)
            self.mod_boxes[m] = b
            adv_l.addWidget(b)
        adv_l.addWidget(QLabel("+"))
        self.key = QLineEdit(keysym or "")
        self.key.setPlaceholderText("key name (s, F5, Delete, XF86AudioMute ...)")
        self.key.textChanged.connect(self.refresh)
        adv_l.addWidget(self.key, 1)
        self.advanced_box.hide()
        lay.addWidget(self.advanced_box)

        kinds = QHBoxLayout()
        kinds.addWidget(QLabel("Action:"))
        self.kind_group = QButtonGroup(self)
        self.stack = QStackedWidget()
        self.kind_buttons = {}
        for i, (k, text) in enumerate(KINDS):
            rb = QRadioButton(text)
            self.kind_group.addButton(rb, i)
            self.kind_buttons[k] = rb
            kinds.addWidget(rb)
        kinds.addStretch(1)
        lay.addLayout(kinds)

        # program (searchable picker with runtime icons + command line)
        pw = QWidget()
        pv = QVBoxLayout(pw)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(6)
        self.app_search = QLineEdit()
        self.app_search.setPlaceholderText("Search installed apps\u2026")
        self.app_search.setClearButtonEnabled(True)
        self.app_search.textChanged.connect(self._filter_programs)
        pv.addWidget(self.app_search)
        pl = QHBoxLayout()
        pl.setContentsMargins(0, 0, 0, 0)
        self.program = QComboBox()
        self.program.setIconSize(QSize(18, 18))
        self._all_programs = sorted((p for p in catalog.programs() if not p["hidden"]),
                                    key=lambda p: p["name"].lower())
        self._populate_programs("")
        self.program.currentIndexChanged.connect(self._program_picked)
        self.command = QLineEdit()
        self.command.setPlaceholderText("or type command line")
        self.command.textChanged.connect(self.refresh)
        pl.addWidget(self.program, 1)
        pl.addWidget(self.command, 1)
        pv.addLayout(pl)
        self.stack.addWidget(pw)
        # shell action
        self.shell = QComboBox()
        for a in catalog.data("actions.json")["actions"]:
            self.shell.addItem(a["label"], a["id"])
        self.shell.currentIndexChanged.connect(self.refresh)
        self.stack.addWidget(self.shell)
        # window action
        self.wm = QComboBox()
        for name, label in sorted(catalog.data("wm-actions.json")["actions"].items(), key=lambda x: x[1]):
            self.wm.addItem(label, name)
        self.wm.currentIndexChanged.connect(self.refresh)
        self.stack.addWidget(self.wm)
        # another key
        self.target = QComboBox()
        for s in plan.REMAP_TARGETS:
            self.target.addItem(combo.key_text(s), s)
        self.target.currentIndexChanged.connect(self.refresh)
        self.stack.addWidget(self.target)
        self.stack.addWidget(QLabel("The key does nothing (the binding stays, empty)."))
        self.stack.addWidget(QLabel("The desktop's default comes back for this combination."))
        lay.addWidget(self.stack)
        self.kind_group.idToggled.connect(self._kind_changed)

        self.summary_frame = QFrame()
        self.summary_frame.setObjectName("summary")
        sl = QVBoxLayout(self.summary_frame)
        sl.setContentsMargins(10, 8, 10, 8)
        self.summary_label = QLabel("")
        self.summary_label.setTextFormat(Qt.TextFormat.RichText)
        self.summary_label.setWordWrap(True)
        sl.addWidget(self.summary_label)
        lay.addWidget(self.summary_frame)

        self.details_btn = QPushButton("Details \u25b8")
        self.details_btn.setObjectName("link")
        self.details_btn.setCheckable(True)
        self.details_btn.toggled.connect(self._toggle_details)
        lay.addWidget(self.details_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.preview = QTextBrowser()
        self.preview.setMinimumHeight(180)
        self.preview.hide()
        lay.addWidget(self.preview, 1)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Close)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.reject)
        plain_buttons(self.buttons)
        apply_b = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        apply_b.clicked.connect(self._apply)
        self.apply_button = apply_b
        lay.addWidget(self.buttons)
        self.kind_buttons["shell"].setChecked(True)
        self.resize(820, 460)
        self.plan = None
        self.error = None
        self.refresh()

    def _on_captured(self, mods, sym):
        for m in combo.MODS:
            self.mod_boxes[m].blockSignals(True)
            self.mod_boxes[m].setChecked(m in mods)
            self.mod_boxes[m].blockSignals(False)
        self.key.setText(sym)

    def _toggle_advanced(self, on):
        self.advanced_box.setVisible(on)
        self.advanced_btn.setText("Advanced: manual modifiers & keysym " + ("\u25be" if on else "\u25b8"))

    def _toggle_details(self, on):
        self.preview.setVisible(on)
        self.details_btn.setText("Details " + ("\u25be" if on else "\u25b8"))

    def _populate_programs(self, query):
        cur = self.program.currentData() if hasattr(self, "program") and self.program.count() else ""
        self.program.blockSignals(True)
        self.program.clear()
        self.program.addItem("(pick an app or type a command)", "")
        q = (query or "").strip().lower()
        for p in self._all_programs:
            if q and q not in p["name"].lower() and q not in p["exec"].lower():
                continue
            ic = QIcon.fromTheme(p["icon"]) if p.get("icon") else QIcon()
            self.program.addItem(ic, p["name"], p["exec"])
        if cur:
            idx = self.program.findData(cur)
            if idx >= 0:
                self.program.setCurrentIndex(idx)
        self.program.blockSignals(False)

    def _filter_programs(self, text):
        self._populate_programs(text)
        if text.strip() and self.program.count() > 1:
            self.program.setCurrentIndex(1)
            self._program_picked(1)

    def restyle(self):
        """The colours in force now (a live Dark <-> Light switch): sheet and preview again."""
        self.setStyleSheet(dialog_qss())
        self.refresh()

    # ------------------------------------------------------------------
    def _kind_changed(self, i, on):
        if on:
            self.stack.setCurrentIndex(i)
            self.refresh()

    def _program_picked(self, _i):
        ex = self.program.currentData()
        if ex:
            self.command.setText(ex)
        self.refresh()

    def choose(self, kind, value=None):
        """Set the action from code (tests, the panel's buttons)."""
        self.kind_buttons[kind].setChecked(True)
        box = {"shell": self.shell, "wm": self.wm, "key": self.target}.get(kind)
        if box is not None and value is not None:
            i = box.findData(value)
            if i >= 0:
                box.setCurrentIndex(i)
        if kind == "program" and value is not None:
            self.command.setText(value)
        self.refresh()

    def spec(self):
        mods = [combo.MOD_TEXT[m] for m in combo.MODS if self.mod_boxes[m].isChecked()]
        key = self.key.text().strip()
        kind = KINDS[self.kind_group.checkedId()][0] if self.kind_group.checkedId() >= 0 else "none"
        if kind == "program":
            act = "program:" + self.command.text().strip()
        elif kind == "shell":
            act = "shell:%s" % self.shell.currentData()
        elif kind == "wm":
            act = "wm:%s" % self.wm.currentData()
        elif kind == "key":
            act = "key:%s" % self.target.currentData()
        else:
            act = kind
        return "+".join(mods + [key]) + "=" + act

    def refresh(self, *_):
        self.kind_buttons["key"].setEnabled(not any(b.isChecked() for b in self.mod_boxes.values()))
        mods = frozenset(m for m in combo.MODS if self.mod_boxes[m].isChecked())
        ksym = self.key.text().strip()
        self.capture.set_display(combo.text(mods, ksym) if ksym else "")
        try:
            self.plan = plan.make(self.spec(), self.result)
            self.error = None
        except (ValueError, IndexError) as e:
            self.plan, self.error = None, str(e)
        self.summary_label.setText(_summary_html(self.plan, self.error))
        self.preview.setHtml(plan_html(self.plan, self.error))
        ok = bool(self.plan) and self.plan["would_write_here"] and self.on_apply is not None \
            and not any(n.startswith("cannot be applied") for n in self.plan["notes"])
        self.apply_button.setEnabled(ok)
        self.apply_button.setToolTip(APPLY_NOW if ok else (self.plan["why_not"] if self.plan and not self.plan["would_write_here"]
                                                           else (self.error or "this change cannot be applied")))

    def _apply(self):
        if self.plan and self.on_apply and self.on_apply(self.plan, self):
            self.accept()


def _summary_html(p, error=None):
    c = COLOURS
    if error:
        return "<span style='color:%s'><b>Not ready:</b> %s</span>" % (c["conflict"], html.escape(error))
    if p is None:
        return ""
    parts = ["<b>%s</b> \u2192 %s" % (html.escape(p["combo"]), html.escape(_action_text(p["action"])))]
    if p["safety"]["level"] == "red":
        parts.append("<br><span style='color:%s'><b>Safety:</b> %s (auto-reverts in %d s unless kept)</span>" % (
            c["conflict"], html.escape(p["safety"]["why"]), p["safety"]["keep_or_revert_s"]))
    elif p.get("conflict"):
        names = ", ".join(x["label"] for x in p["conflict"])
        parts.append("<br><span style='color:%s'>Replaces existing: %s</span>" % (c["search"], html.escape(names)))
    else:
        parts.append("<br><span style='color:%s'>Free shortcut — nothing replaced</span>" % c["text_dim"])
    return "".join(parts)


def plan_html(p, error=None):
    c = COLOURS
    if error:
        return "<p style='color:%s'><b>Not possible:</b> %s</p>" % (c["conflict"], html.escape(error))
    if p is None:
        return ""
    out = ["<p><b style='font-size:15px'>%s</b> → %s</p>" % (html.escape(p["combo"]), html.escape(_action_text(p["action"])))]
    if p["safety"]["level"] == "red":
        out.append("<p style='color:%s'><b>Warning:</b> this %s. Applying it will ask again and undo itself "
                   "after %d s unless you keep it.</p>" % (c["conflict"], html.escape(p["safety"]["why"]),
                                                          p["safety"]["keep_or_revert_s"]))
    if p.get("game_warning"):
        out.append("<p style='color:%s'><b>Games:</b> %s.</p>" % (c["search"], html.escape(p["game_warning"])))
    if p.get("conflict"):
        out.append("<p><b>Already used</b> — applying replaces:</p><ul>")
        for x in p["conflict"]:
            extra = " (changed only in its own settings: both would act)" if x["own_settings"] else ""
            out.append("<li>%s <i>(%s)</i>%s</li>" % (html.escape(x["label"]), html.escape(x["source"]), extra))
        out.append("</ul>")
    elif not p["replaces"]:
        out.append("<p>Free combination: nothing is replaced.</p>")
    out.append("<p><b>Would write:</b></p><ul>")
    for w in p["writes"]:
        out.append("<li><code>%s</code>%s</li>" % (html.escape(w["where"]),
                   (" = <code>%s</code>" % html.escape(str(w["value"]))) if "value" in w else ""))
    out.append("</ul>")
    for n in p["notes"]:
        out.append("<p style='color:%s'>%s</p>" % (c["text_dim"], html.escape(n)))
    out.append("<p style='color:%s'>%s</p>" % (c["text_dim"], html.escape(
        APPLY_NOW if p["would_write_here"] else p["why_not"])))
    return "".join(out)


def _action_text(a):
    t = a["type"]
    if t == "program":
        return "run " + a["command"]
    if t == "shell":
        return a["label"]
    if t == "wm":
        return a["label"]
    if t == "remap":
        return "gives " + combo.key_text(a["keysym"])
    if t == "none":
        return "nothing (disabled)"
    return "the default"


def restore_all_html(r):
    c = COLOURS
    n = r["counts"]
    out = ["<p><b style='font-size:15px'>Restore all</b>: the Xfce shortcut lists back to their defaults.</p>",
           "<p style='color:%s'><b>Warning:</b> this %s. It will undo itself after %d s unless you keep it.</p>" % (
               c["conflict"], html.escape(r["safety"]["why"]), r["safety"]["keep_or_revert_s"]),
           "<p>%d back to their default, %d own bindings removed, %d defaults come back.</p>" % (
               n["back_to_default"], n["removed"], n["defaults_back"])]
    for title, rows, fmt in (("Back to default", r["back_to_default"], lambda x: "%s: %s → %s" % (x["combo"], x["now"], x["default"])),
                             ("Removed", r["removed"], lambda x: "%s: %s" % (x["combo"], x["now"])),
                             ("Defaults back", r["defaults_back"], lambda x: "%s: %s" % (x["combo"], x["default"]))):
        if rows:
            out.append("<p><b>%s</b></p><ul>" % title)
            out.extend("<li>%s</li>" % html.escape(fmt(x)) for x in rows)
            out.append("</ul>")
    if r.get("backup"):
        out.append("<p>A backup of every shortcut was just made: <code>%s</code></p>" % html.escape(r["backup"]))
    out.append("<p style='color:%s'>%s</p>" % (c["text_dim"], html.escape(APPLY_NOW if r["would_write_here"] else r["why_not"])))
    return "".join(out)


class KeepDialog(QDialog):
    """Keep or revert: counts down and undoes the change unless the user keeps it (default:
    undo, so a keyboard that no longer works fixes itself)."""

    def __init__(self, seconds=15, what="", parent=None):
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QPushButton
        super().__init__(parent)
        self.setWindowTitle("Keep these key changes?")
        self.setStyleSheet(dialog_qss())
        self.left = int(seconds)
        lay = QVBoxLayout(self)
        head = QLabel("Keep these key changes?")
        head.setObjectName("head")
        lay.addWidget(head)
        what_l = QLabel(what)
        what_l.setTextFormat(Qt.TextFormat.PlainText)     # a command line may hold "<" or "&"
        lay.addWidget(what_l)
        self.label = QLabel("")
        lay.addWidget(self.label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.keep_b = QPushButton("Keep changes")
        self.undo_b = QPushButton("Undo now")
        self.undo_b.setDefault(True)
        self.undo_b.setAutoDefault(True)
        self.keep_b.clicked.connect(self.accept)
        self.undo_b.clicked.connect(self.reject)
        row.addWidget(self.keep_b)
        row.addWidget(self.undo_b)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self._show()

    def restyle(self):
        self.setStyleSheet(dialog_qss())

    def _show(self):
        self.label.setText("The change is undone by itself in %d s unless you keep it." % self.left)

    def _tick(self):
        self.left -= 1
        if self.left <= 0:
            self.timer.stop()
            self.reject()
        else:
            self._show()


class PlanDialog(QDialog):
    """A read-only plan (Restore this key / Restore all): text + Apply (off) + Close."""

    def __init__(self, title, text_html, parent=None, on_apply=None, allowed=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(dialog_qss())
        lay = QVBoxLayout(self)
        self.text = QTextBrowser()
        self._html = text_html if callable(text_html) else (lambda: text_html)   # a builder: repainted on a theme switch
        self.text.setHtml(self._html())
        lay.addWidget(self.text, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.reject)
        plain_buttons(bb)
        ap = bb.button(QDialogButtonBox.StandardButton.Apply)
        ok, why = gate.writes_allowed()
        ap.setEnabled(bool(on_apply) and ok and allowed)
        ap.setToolTip(APPLY_NOW if ap.isEnabled() else (why or "nothing to apply"))
        ap.clicked.connect(lambda: (on_apply(self) if on_apply else False) and self.accept())
        self.apply_button = ap
        lay.addWidget(bb)
        self.resize(760, 520)

    def restyle(self):
        """The colours in force now (a live Dark <-> Light switch): sheet and text again."""
        self.setStyleSheet(dialog_qss())
        self.text.setHtml(self._html())


class OverlayDialog(QDialog):
    """Overlay settings: the key that shows it (none by default: the user picks one), toggle or
    hold, the idle time. Saving is a write of the app's own settings (gated like every write)."""

    def __init__(self, result, parent=None, on_bind=None, on_show=None):
        from PyQt6.QtWidgets import QPushButton, QSpinBox
        from . import overlay
        super().__init__(parent)
        self.setWindowTitle("Key overlay")
        self.setStyleSheet(dialog_qss())
        s = overlay.settings()
        lay = QVBoxLayout(self)
        head = QLabel("Key overlay (cheat sheet)")
        head.setObjectName("head")
        lay.addWidget(head)
        lay.addWidget(QLabel("A see-through keyboard over the desktop with the bindings of the modifiers you hold.\n"
                             "It never takes the keyboard or the mouse and never shows over a full-screen game."))
        self.bound = QLabel("")
        self.bound.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.bound)
        self.refresh(result)
        row = QHBoxLayout()
        self.mode = QButtonGroup(self)
        self.toggle_rb = QRadioButton("Toggle: the key shows it, again hides it")
        self.hold_rb = QRadioButton("Hold: shown while keys are held")
        self.mode.addButton(self.toggle_rb, 0)
        self.mode.addButton(self.hold_rb, 1)
        (self.hold_rb if s["mode"] == "hold" else self.toggle_rb).setChecked(True)
        row.addWidget(self.toggle_rb)
        row.addWidget(self.hold_rb)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Hide after (toggle mode, no key held):"))
        self.idle = QSpinBox()
        self.idle.setRange(3, 600)
        self.idle.setSuffix(" s")
        self.idle.setValue(s["idle_s"])
        row.addWidget(self.idle)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.bind_b = QPushButton("Bind a key…")
        self.show_b = QPushButton("Show it now")
        self.bind_b.clicked.connect(lambda: on_bind and on_bind())
        self.show_b.clicked.connect(lambda: on_show and on_show())
        row.addWidget(self.bind_b)
        row.addWidget(self.show_b)
        row.addStretch(1)
        lay.addLayout(row)
        self.msg = QLabel("")
        self.msg.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.msg)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        plain_buttons(bb)
        bb.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.reject)
        self.save_b = bb.button(QDialogButtonBox.StandardButton.Save)
        self.save_b.clicked.connect(self.save)
        ok, why = gate.writes_allowed()
        self.save_b.setEnabled(ok)
        self.bind_b.setEnabled(ok)
        if not ok:
            self.save_b.setToolTip(why)
            self.bind_b.setToolTip(why)
        lay.addWidget(bb)

    def refresh(self, result=None):
        """"Shown by" from RESULT (the window's newest read after Bind a key applied a key, or
        after an undo), so the dialog never names a key that is gone or misses a new one."""
        from . import overlay
        if result is not None:
            self.result = result
        keys = overlay.bound_keys(self.result)
        self.bound.setText("Shown by: " + (", ".join(keys) if keys else "no key yet (pick one with Bind a key)"))

    def restyle(self):
        self.setStyleSheet(dialog_qss())

    def values(self):
        return {"mode": "hold" if self.hold_rb.isChecked() else "toggle", "idle_s": self.idle.value()}

    def save(self):
        from . import overlay
        try:
            overlay.save_settings(self.values())
            self.msg.setText("Saved.")
            return True
        except (PermissionError, OSError) as e:
            self.msg.setText(str(e))
            return False
