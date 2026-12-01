"""The Key Binder window (read-only in this version: see every binding, where it comes from)."""
import os
import sys

from . import lib  # noqa: F401
from . import APP, NAME, VERSION, combo, look, readers
from .model import KINDS, SHOWN
from .view import COLOURS, KIND_TEXT, KeyboardView

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QHeaderView, QLabel, QSizePolicy,
                             QLineEdit, QMenu, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)
import html

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

QSS = """
QWidget#root { background: %(bg)s; }
QLabel { color: %(text)s; }
QLabel#title { font-size: 20px; font-weight: bold; letter-spacing: 3px; color: %(select)s; }
QLabel#sub { color: %(text_dim)s; }
QLabel#modHead { font-size: 11px; font-weight: bold; color: %(text_dim)s; }
QLabel#hint { color: %(text_dim)s; font-size: 12px; }
QLabel#legend { color: %(text)s; }
QPushButton#mod { color: %(text_dim)s; background: %(key_bottom)s; border: 1px solid %(key_edge)s;
  border-radius: 16px; padding: 6px 4px; font-size: 14px; min-width: 84px; min-height: 22px; }
QPushButton#mod:hover { border-color: %(hover)s; color: %(text)s; }
QPushButton#mod:checked { color: %(on_checked)s; background: %(mod_on_bg)s; border: 2px solid %(layer_mod)s; }
QPushButton#group { color: %(text_dim)s; background: %(key_bottom)s; border: 1px solid %(key_edge)s;
  padding: 4px 10px; min-width: 34px; }
QPushButton#group:checked { color: %(on_checked)s; border-color: %(select)s; }
QLineEdit { background: %(key_bottom)s; color: %(text)s; border: 1px solid %(key_edge)s; border-radius: 4px;
  padding: 4px 8px; selection-background-color: %(layer_mod)s; min-width: 190px; }
QLineEdit:focus { border-color: %(select)s; }
QTreeWidget { background: %(board)s; color: %(text)s; border: 1px solid %(board_line)s;
  alternate-background-color: %(alt_row)s; selection-background-color: %(sel_row)s; selection-color: %(text)s; }
QHeaderView::section { background: %(key_bottom)s; color: %(text_dim)s; border: none;
  border-right: 1px solid %(board_line)s; padding: 4px 6px; }
QFrame#details { background: %(board)s; border: 1px solid %(board_line)s; }
QLabel#detail, QLabel#tech { color: %(text)s; }
QPushButton#act { background: %(key_top)s; color: %(text)s; border: 1px solid %(key_edge)s; border-radius: 4px; padding: 5px 12px; }
QPushButton#act:hover { border-color: %(select)s; }
QPushButton#act:disabled { color: %(text_dim)s; }
QPushButton#act::menu-indicator { image: none; width: 0px; }
QPushButton#primary { background: %(mod_on_bg)s; color: %(on_checked)s; border: 1px solid %(select)s;
  border-radius: 4px; padding: 5px 14px; font-weight: bold; }
QPushButton#primary:hover { border-width: 2px; }
QPushButton#primary:disabled { color: %(text_dim)s; background: %(key_top)s; border-color: %(key_edge)s; font-weight: normal; }
QPushButton#link { background: transparent; border: none; color: %(select)s; padding: 2px 0; text-align: left; }
QPushButton#link:hover { text-decoration: underline; }
QToolTip { background: %(tooltip_bg)s; color: %(text)s; border: 1px solid %(select)s; padding: 4px; }
"""


class Window(QWidget):
    def __init__(self, result=None, font_family=""):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle(NAME)
        self.result = result
        self.layer = set()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)

        top = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        t = QLabel(NAME.upper())
        t.setObjectName("title")
        title_col.addWidget(t)
        self.sub = QLabel("")
        self.sub.setObjectName("sub")
        title_col.addWidget(self.sub)
        top.addLayout(title_col)
        top.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find: a key (alt+s) or what it does (terminal)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.on_search)
        top.addWidget(self.search)
        self.new_b = QPushButton("+ New shortcut")
        self.new_b.setObjectName("primary")
        self.new_b.setToolTip("Create or edit a keyboard shortcut")
        self.new_b.clicked.connect(self.on_new_shortcut)
        top.addWidget(self.new_b)
        self.restore_all_b = QPushButton("Restore all\u2026")
        self.restore_all_b.setObjectName("act")
        self.restore_all_b.setToolTip("See what going back to the default shortcuts would change")
        self.restore_all_b.clicked.connect(self.on_restore_all)
        top.addWidget(self.restore_all_b)
        self.overlay_b = QPushButton("Overlay\u2026")
        self.overlay_b.setObjectName("act")
        self.overlay_b.setToolTip("The key overlay: a cheat sheet over the desktop on a key you pick")
        self.overlay_b.clicked.connect(self.on_overlay)
        top.addWidget(self.overlay_b)
        self.undo_b = QPushButton("Undo")
        self.undo_b.setObjectName("act")
        self.undo_b.clicked.connect(self.on_undo)
        top.addWidget(self.undo_b)
        self.theme_b = QPushButton("Theme \u25be")
        self.theme_b.setObjectName("act")
        self.theme_b.setToolTip("Light, dark, or follow the apps setting (Settings > Colours)")
        self.theme_menu = QMenu(self.theme_b)
        self.theme_actions = {}
        for value in look.SETTINGS:
            a = self.theme_menu.addAction(look.SETTING_TEXT[value])
            a.setCheckable(True)
            a.triggered.connect(lambda _on, v=value: self.set_theme(v))
            self.theme_actions[value] = a
        self.theme_menu.aboutToShow.connect(self._tick_theme)
        self.theme_b.setMenu(self.theme_menu)
        top.addWidget(self.theme_b)
        self.follow = None                        # the library's mode follower (main() sets it)
        self.theme_choice = look.setting()        # follow / dark / light, as shown now
        self.group_buttons = QButtonGroup(self)
        self.group_box = QHBoxLayout()
        self.group_box.setSpacing(0)
        top.addLayout(self.group_box)
        lay.addLayout(top)

        mid = QHBoxLayout()
        mods = QVBoxLayout()
        mods.addStretch(1)
        mod_head = QLabel("HOLD / LAYER")
        mod_head.setObjectName("modHead")
        mod_head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mods.addWidget(mod_head)
        mods.addSpacing(4)
        self.mod_buttons = {}
        for m in combo.MODS:
            b = QPushButton(combo.MOD_TEXT[m])
            b.setObjectName("mod")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.toggled.connect(lambda on, m=m: self.on_mod(m, on))
            mods.addWidget(b)
            mods.addSpacing(8)
            self.mod_buttons[m] = b
        mods.addStretch(1)
        mid.addLayout(mods)
        board_col = QVBoxLayout()
        board_col.setSpacing(4)
        self.view = KeyboardView(font_family=font_family)
        self.view.selected.connect(self.on_selected)
        self.view.modifierClicked.connect(lambda m: self.mod_buttons[m].toggle())
        self.view.keyDoubleClicked.connect(self.on_key_double_clicked)
        board_col.addWidget(self.view, 1)
        self.hint = QLabel("Click a key to inspect, double-click to bind \u2014 toggle Ctrl/Shift/Alt/Super for combos")
        self.hint.setObjectName("hint")
        board_col.addWidget(self.hint)
        mid.addLayout(board_col, 1)
        lay.addLayout(mid, 3)

        self.legend = QLabel("")
        self.legend.setObjectName("legend")
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.legend)

        self.panel = QTreeWidget()
        self.panel.setColumnCount(5)
        self.panel.setHeaderLabels(["Keys", "Does", "Kind", "Comes from", "State"])
        self.panel.setRootIsDecorated(False)
        self.panel.setAlternatingRowColors(True)
        self.panel.setUniformRowHeights(True)
        h = self.panel.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (2, 3, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.panel.currentItemChanged.connect(lambda cur, _prev: self.show_details(self.item_binding(cur)))
        self.panel.itemDoubleClicked.connect(lambda it, _c: self.on_double_click())

        self.details = QFrame()
        self.details.setObjectName("details")
        dl = QVBoxLayout(self.details)
        self.detail_text = QLabel("")
        self.detail_text.setObjectName("detail")
        self.detail_text.setTextFormat(Qt.TextFormat.RichText)
        self.detail_text.setWordWrap(True)
        self.detail_text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        dl.addWidget(self.detail_text)
        self.tech_toggle = QPushButton("Details \u25b8")
        self.tech_toggle.setObjectName("link")
        self.tech_toggle.setCheckable(True)
        self.tech_toggle.toggled.connect(self._toggle_tech_details)
        dl.addWidget(self.tech_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.tech_text = QLabel("")
        self.tech_text.setObjectName("tech")
        self.tech_text.setTextFormat(Qt.TextFormat.RichText)
        self.tech_text.setWordWrap(True)
        self.tech_text.hide()
        dl.addWidget(self.tech_text)
        dl.addStretch(1)
        btns = QHBoxLayout()
        self.change_b = QPushButton("Edit shortcut\u2026")
        self.add_b = QPushButton("Bind this key\u2026")
        self.restore_b = QPushButton("Restore default\u2026")
        for b, fn in ((self.change_b, self.on_change), (self.add_b, self.on_add), (self.restore_b, self.on_restore)):
            b.setObjectName("act")
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        dl.addLayout(btns)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.panel)
        split.addWidget(self.details)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 2)
        self.current = None
        self.last_dialog = None
        self.ask_confirm = self._ask_confirm      # (title, html) -> bool      (tests replace these)
        self.ask_keep = self._ask_keep            # (seconds, what) -> bool
        self.notify = self._notify                # (title, text)
        self.update_undo()

        self.setStyleSheet(self.sheet())
        if result is not None:
            self.set_result(result)

    # ------------------------------------------------------------------ theme
    def sheet(self):
        from nfua_common import theme
        lib_c = look.library_table()
        return QSS % COLOURS + theme.menu_qss(lib_c) + theme.scrollbar_qss(lib_c)

    def restyle(self):
        """Paint everything again with the table in force (look.COLOURS)."""
        self.setStyleSheet(self.sheet())
        self.theme_menu.setStyleSheet(self.sheet())
        self.update_legend()
        for i in range(self.panel.topLevelItemCount()):
            self._colour_item(self.panel.topLevelItem(i))
        self.show_details(self.current)
        self.view.update()
        for d in self.open_dialogs():
            d.restyle()

    def open_dialogs(self):
        """This window's dialogs that are still there (Change, Restore, Overlay, Keep ...)."""
        from PyQt6 import sip
        from PyQt6.QtWidgets import QDialog
        return [d for d in self.findChildren(QDialog) if not sip.isdeleted(d) and hasattr(d, "restyle")]

    def _tick_theme(self):
        cur = self.theme_choice
        for v, a in self.theme_actions.items():
            a.setChecked(v == cur)

    def set_theme(self, value):
        """The Theme menu: show the choice at once; save it (an automation session only reads: then it
        lasts until the window closes). Returns the mode shown."""
        saved, why = True, ""
        try:
            look.save_setting(value)
        except (PermissionError, OSError) as e:
            saved, why = False, str(e)
        self.theme_choice = value
        if self.follow is not None:
            m = self.follow.set_pin(value)
        else:
            look.use(look.wanted(value))
            m = look.mode_now()
            self.restyle()
        self._tick_theme()
        self.theme_b.setToolTip("Theme: %s%s" % (look.SETTING_TEXT[value], "" if saved else " (not saved: %s)" % why))
        return m

    # ------------------------------------------------------------------
    def set_result(self, result):
        self.result = result
        self.view.set_result(result)
        for b in list(self.group_buttons.buttons()):
            self.group_buttons.removeButton(b)
            self.group_box.removeWidget(b)     # out of the row now (deleteLater waits for the event loop)
            b.hide()
            b.deleteLater()
        layouts = result.spec.layouts if result.spec else ["us"]
        for i, name in enumerate(layouts):
            b = QPushButton((name.upper() or "?").replace("&", "&&"))
            b.setObjectName("group")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip("Show the key labels of layout %d (%s)" % (
                i + 1, (result.keymap.layout_names[i] if result.keymap and i < len(result.keymap.layout_names) else name)))
            b.setChecked(i == self.view.group)
            b.clicked.connect(lambda _c, i=i: self.view.set_group(i))
            self.group_buttons.addButton(b, i)
            self.group_box.addWidget(b)
        self.group_buttons.setExclusive(True)
        spec = result.spec
        short_summary = "%d bindings · %d active · %d conflicts" % (
            len(result.bindings), len(result.active()), len(result.conflicts))
        full_summary = "%s · %s" % (
            short_summary, (", ".join(spec.option_list) if spec and spec.option_list else "no XKB options"))
        self.sub.setText(short_summary)
        self.sub.setToolTip(full_summary)          # the full XKB options summary stays in the tooltip
        self.update_legend()
        self.fill_panel()

    def update_legend(self):
        if not self.result:
            return
        layer = frozenset(self.layer)
        bs = [b for b in self.result.bindings if b.state in SHOWN and b.mods == layer]
        parts = []
        for k in KINDS:
            n = sum(1 for b in bs if b.kind == k)
            parts.append("<span style='color:%s'>■</span> %s <b>%d</b>" % (COLOURS[k], KIND_TEXT[k], n))
        self.legend.setText("Layer <b>%s</b>: %d bindings &nbsp;&nbsp; %s" % (
            combo.layer_name(layer) if layer else "no modifier", len(bs), " &nbsp;&nbsp; ".join(parts)))

    def on_mod(self, m, on):
        if on:
            self.layer.add(m)
        else:
            self.layer.discard(m)
        self.view.set_layer(self.layer)
        self.update_legend()
        self.fill_panel()

    def on_selected(self, _key):
        self.fill_panel()

    def on_search(self, text):
        if not self.result:
            return
        hits = [b for b in self.result.bindings if b.state in SHOWN and b.matches(text)] if text.strip() else []
        self.view.set_search({k for b in hits for k in b.keys})
        self.fill_panel()

    def panel_bindings(self):
        if not self.result:
            return []
        text = self.search.text().strip()
        if text:
            bs = [b for b in self.result.bindings if b.state in SHOWN and b.matches(text)]
        elif self.view.selected_key:
            bs = [b for b in self.result.bindings if self.view.selected_key in b.keys]
        else:
            layer = frozenset(self.layer)
            bs = [b for b in self.result.bindings if b.state in SHOWN and b.mods == layer]
        layer = frozenset(self.layer)
        order = {"active": 0, "missing": 1, "planned": 2, "inactive": 3}
        bs.sort(key=lambda b: (order.get(b.state, 3), b.mods != layer, len(b.mods), b.combo))
        return bs

    def fill_panel(self):
        self.panel.clear()
        for b in self.panel_bindings():
            state = {"active": "in use", "inactive": "not used", "missing": "missing",
                     "planned": "planned"}.get(b.state, b.state)
            if b.changed:
                state += ", changed"
            it = QTreeWidgetItem([b.combo, b.label, KIND_TEXT.get(b.kind, b.kind), b.source["label"], state])
            it.setData(0, Qt.ItemDataRole.UserRole, b.id)
            self._colour_item(it, b)
            tip = b.where + (("\n" + b.note) if b.note else "")
            if b.default:
                tip += "\ndefault: " + b.default.get("label", "")
            for c in range(5):
                it.setToolTip(c, tip)
            self.panel.addTopLevelItem(it)
        if self.panel.topLevelItemCount():
            self.panel.setCurrentItem(self.panel.topLevelItem(0))
        else:
            self.show_details(None)


    def _colour_item(self, it, b=None):
        b = b or self.item_binding(it)
        if b is None:
            return
        it.setForeground(2, QColor(COLOURS[b.kind]))
        for c in (0, 1, 3, 4):
            it.setForeground(c, QColor(COLOURS["text"] if b.state == "active" else COLOURS["text_dim"]))

    # ------------------------------------------------------------------ details + editing
    def item_binding(self, it):
        if it is None or not self.result:
            return None
        bid = it.data(0, Qt.ItemDataRole.UserRole)
        return next((b for b in self.result.bindings if b.id == bid), None)

    def _toggle_tech_details(self, on):
        self.tech_text.setVisible(on and bool(self.tech_text.text()))
        self.tech_toggle.setText("Details " + ("\u25be" if on else "\u25b8"))

    def show_details(self, b):
        self.current = b
        c = COLOURS
        key = self.view.selected_key
        if b is None:
            where = ("the key <b>%s</b>" % html.escape(key)) if key else "this layer"
            self.detail_text.setText("<p style='color:%s'>Nothing on %s in the layer <b>%s</b>.</p>" % (
                c["text_dim"], where, html.escape(combo.layer_name(frozenset(self.layer)))))
            self.tech_text.setText("")
            self.tech_toggle.hide()
            self.tech_text.hide()
        else:
            rows = ["<p><b style='font-size:17px'>%s</b> &nbsp; <span style='color:%s'>\u25a0 %s</span></p>" % (
                        html.escape(b.combo), c[b.kind], KIND_TEXT.get(b.kind, b.kind)),
                    "<p style='font-size:15px'>%s</p>" % html.escape(b.label)]
            if b.state == "inactive":
                rows.append("<p style='color:%s'>Not in use: %s</p>" % (c["text_dim"], html.escape(b.note)))
            elif b.state == "missing":
                rows.append("<p style='color:%s'>Missing: %s</p>" % (c["missing"], html.escape(b.label)))
            elif b.state == "planned":
                rows.append("<p style='color:%s'>Planned: reserved for %s, which is not installed yet</p>" % (
                    c["search"], html.escape(b.source["label"])))
            elif b.changed:
                d = b.default["label"] if b.default else "nothing (your own addition)"
                rows.append("<p style='color:%s'>Changed \u2014 the default is: %s</p>" % (c["search"], html.escape(d)))
            elif b.source["id"].startswith("xfconf-"):
                rows.append("<p style='color:%s'>Default</p>" % c["text_dim"])
            if b.expected_by:
                rows.append("<p style='color:%s'>Expected by: %s</p>" % (
                    c["text_dim"], html.escape(", ".join(b.expected_by))))
            others = [x for x in self.result.conflicts if b.id in x["bindings"]]
            for x in others:
                rows.append("<p style='color:%s'><b>Conflict:</b> %s</p>" % (c["conflict"], html.escape(" / ".join(x["labels"]))))
            self.detail_text.setText("".join(rows))
            tech_rows = ["<p style='color:%s'>Source: %s<br><code>%s</code></p>" % (
                c["text_dim"], html.escape(b.source["label"]), html.escape(b.where))]
            if b.note and b.state != "inactive":
                tech_rows.append("<p style='color:%s'>%s</p>" % (c["text_dim"], html.escape(b.note)))
            self.tech_text.setText("".join(tech_rows))
            self.tech_toggle.show()
            self.tech_text.setVisible(self.tech_toggle.isChecked())
        editable = b is not None and b.keysym is not None and not b.chord and b.source["id"] != "xkb" \
            and not b.source["id"].startswith("watcher:")
        self.change_b.setEnabled(bool(editable) or (b is not None and b.source["id"] == "xkb"))
        # Restore default: a changed Xfce shortcut, or an own key remap (Key Binder's XKB symbols file:
        # the remap goes, the key gives its own symbol again). A keyboard layout option (source xkb) is
        # the keyboard setup's own choice: not undone here.
        self.restore_b.setEnabled(b is not None and b.state == "active" and (
            (b.changed and b.source["id"].startswith("xfconf-")) or b.source["id"] == "remaps"))
        self.restore_b.setToolTip("" if self.restore_b.isEnabled() or b is None else
                                  "a keyboard layout option: changed in the keyboard settings"
                                  if b.source["id"] == "xkb" else "already the default")
        self.add_b.setEnabled(bool(key) and not key.startswith("sym:"))
        self.change_b.setToolTip("" if self.change_b.isEnabled() else
                                 "this one is changed in its own program's settings")
        # highlight primary action button
        for btn, primary in ((self.change_b, self.change_b.isEnabled()),
                             (self.add_b, not self.change_b.isEnabled() and self.add_b.isEnabled())):
            btn.setObjectName("primary" if primary else "act")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _open(self, dlg):
        self.last_dialog = dlg
        if not getattr(self, "no_modal", False):
            dlg.exec()
        else:
            dlg.show()
        return dlg

    def on_double_click(self):
        """A double-click on a row = Change…, only when Change is on for that row (a watcher's
        key, a chord or a missing key is changed in its own program's settings)."""
        if not self.change_b.isEnabled():
            return None
        return self.on_change()

    def on_change(self):
        from .editor import EditDialog
        b = self.current
        if b is None:
            return None
        if b.source["id"] == "xkb":
            dlg = EditDialog(self.result, (), b.action.get("from") or b.keysym, self, on_apply=self.apply_plan)
            dlg.choose("key", b.action.get("to"))
        elif b.source["id"] == "remaps":
            sym = self.result.keymap.sym(b.keys[0], 0, 0) if self.result.keymap else b.keysym
            dlg = EditDialog(self.result, (), sym or b.keysym, self, on_apply=self.apply_plan)
            dlg.choose("key", b.action.get("to"))
        else:
            dlg = EditDialog(self.result, b.mods, b.keysym, self, on_apply=self.apply_plan)
            kind = {"shell": "shell", "window": "wm", "disabled": "none"}.get(b.kind, "program")
            dlg.choose(kind, b.action.get("shell") if kind == "shell" else
                       b.action.get("value") if kind in ("wm", "program") else None)
        return self._open(dlg)

    def on_add(self):
        from .editor import EditDialog
        key = self.view.selected_key
        if not key or not self.result.keymap:
            return None
        sym = self.result.keymap.sym(key, 0, 0) or ""
        return self._open(EditDialog(self.result, frozenset(self.layer), sym, self, on_apply=self.apply_plan))

    def on_new_shortcut(self):
        from .editor import EditDialog
        key = self.view.selected_key
        sym = self.result.keymap.sym(key, 0, 0) if (key and self.result and self.result.keymap and not key.startswith("sym:")) else ""
        dlg = EditDialog(self.result, frozenset(self.layer), sym or "", self, on_apply=self.apply_plan)
        if not sym:
            dlg.capture.start_recording()
        return self._open(dlg)

    def on_key_double_clicked(self, key):
        if self.change_b.isEnabled():
            return self.on_change()
        if self.add_b.isEnabled():
            return self.on_add()
        return self.on_new_shortcut()

    def on_restore(self):
        from . import plan
        from .editor import PlanDialog, plan_html
        b = self.current
        if b is None:
            return None
        if b.source["id"] == "remaps":
            try:
                p = plan.restore_remap(b.keys[0], self.result)
            except ValueError as e:
                self.notify("Not changed", str(e))
                return None
        else:
            p = plan.make("%s=default" % b.accel, self.result)
        return self._open(PlanDialog("Restore default", lambda: plan_html(p), self,
                                     on_apply=lambda dlg: self.apply_plan(p, dlg), allowed=p["would_write_here"]))

    def on_restore_all(self):
        from . import plan
        from .editor import PlanDialog, restore_all_html
        r = plan.restore_all(self.result)
        return self._open(PlanDialog("Restore all", lambda: restore_all_html(r), self,
                                     on_apply=lambda dlg: self.apply_restore_all(r, dlg), allowed=r["would_write_here"]))

    # ------------------------------------------------------------------ writing
    def _ask_confirm(self, title, text_html):
        from PyQt6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Icon.NoIcon, title, text_html, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _ask_keep(self, seconds, what):
        from .editor import KeepDialog
        return KeepDialog(seconds, what, self).exec() == 1

    def _notify(self, title, text):
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.information(self, title, text)

    def keep_seconds(self):
        try:
            return max(1, int(os.environ.get("NFUA_KEYBINDER_KEEP_S", "15")))
        except ValueError:
            return 15

    def _run_change(self, ops, what, red, warn_html=None):
        from . import apply, store
        if red and not self.ask_confirm("Change keys", warn_html or ""):
            return False
        try:
            entry = apply.run(ops, what, safety="red" if red else "normal")
        except PermissionError as e:
            self.notify("Not changed", str(e))
            return False
        except (ValueError, store.WriteError, OSError) as e:
            self.notify("Not changed", str(e))
            self.reload()
            return False
        self.reload()
        if red and not self.ask_keep(self.keep_seconds(), what):
            try:
                apply.undo(entry["id"])
            except Exception as e:  # the undo itself failed: say so loudly
                self.notify("Undo failed", "%s\nUse: nfua-keybinder --undo %d" % (e, entry["id"]))
            self.reload()
            return False
        return True

    def apply_plan(self, p, _dlg=None):
        from . import apply
        try:
            ops = apply.ops_for_plan(p, self.result)
        except ValueError as e:
            self.notify("Not changed", str(e))
            return False
        red = p["safety"]["level"] == "red"
        warn = ("<p style='color:%s'><b>%s</b> touches %s.</p><p>After applying, the change undoes itself "
                "in %d s unless you keep it.</p><p>Apply?</p>" % (
                    COLOURS["conflict"], html.escape(p["combo"]), html.escape(p["safety"].get("why", "")[8:] or "input"),
                    self.keep_seconds()))
        from .editor import _action_text
        return self._run_change(ops, "%s: %s" % (p["combo"], _action_text(p["action"])), red, warn)

    def apply_restore_all(self, r, _dlg=None):
        from . import apply
        try:
            backup = apply.ensure_backup()
        except Exception as e:
            self.notify("Not changed", "no backup could be made: %s" % e)
            return False
        n = r["counts"]
        warn = ("<p style='color:%s'><b>Restore all</b> changes many keys at once, Ctrl+Alt+Del and Alt+Tab among them:</p>"
                "<p>%d back to their default, <b>%d of your own bindings removed</b>, %d defaults come back.</p>"
                "<p>A backup of every shortcut was just made:<br><code>%s</code></p>"
                "<p>It is one change: Undo brings everything back. After applying it undoes itself in %d s unless you keep it.</p>"
                "<p>Apply?</p>" % (COLOURS["conflict"], n["back_to_default"], n["removed"], n["defaults_back"],
                                   html.escape(backup), self.keep_seconds()))
        return self._run_change(apply.ops_restore_all(self.result), "restore all shortcuts to their defaults", True, warn)

    def on_overlay(self):
        from .editor import OverlayDialog
        return self._open(OverlayDialog(self.result, self, on_bind=self.bind_overlay, on_show=self.show_overlay))

    def bind_overlay(self):
        """The editor with the overlay as a shell action; the user picks the keys."""
        from .editor import EditDialog
        dlg = EditDialog(self.result, frozenset({"super"}), "", self, on_apply=self.apply_plan)
        dlg.choose("shell", "key-overlay")
        return self._open(dlg)

    def show_overlay(self):
        from nfua_common import restart
        from . import store
        restart.launch([store.launcher(), "--overlay"])

    def on_undo(self):
        from . import apply, journal, store
        e = journal.last_undoable()
        if e is None:
            return False
        try:
            apply.undo()
        except (PermissionError, ValueError, store.WriteError, OSError) as ex:
            self.notify("Not undone", str(ex))
            return False
        self.reload()
        return True

    def update_undo(self):
        from . import gate, journal
        e = journal.last_undoable()
        ok, why = gate.writes_allowed()
        self.undo_b.setEnabled(e is not None and ok)
        self.undo_b.setToolTip(("Undo: " + e["what"]) if e and ok else (why or "nothing to undo"))

    def reload(self):
        sel, layer = self.view.selected_key, set(self.layer)
        self.set_result(readers.collect())
        self.view.selected_key = sel
        self.fill_panel()
        self.update_undo()
        from .editor import OverlayDialog
        for d in self.open_dialogs():          # an open Key overlay dialog names the keys of the new read
            if isinstance(d, OverlayDialog):
                d.refresh(self.result)


DEFAULT_SIZE = (1500, 820)           # first-run size (logical px), shrunk to fit a smaller screen


def fit_to_screen(size, win=None, frac=0.9, area=None):
    """SIZE (w, h) when it fits in FRAC of the primary screen's available area, else shrunk to it
    keeping the aspect (never larger than the screen; never below the window's minimum, which wins
    on a screen smaller than it). AREA (w, h) overrides the screen's available area (tests). Local
    copy until the library offers one (qt.fit_to_screen)."""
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
    f = min(1.0, a.width() * frac / w, a.height() * frac / h)
    w, h = int(w * f), int(h * f)
    if win is not None:
        ms = win.minimumSize()
        w, h = max(w, ms.width()), max(h, ms.height())
    return w, h


def follow_theme(app, windows):
    """Show the mode the user chose (look.json: follow the shell's apps mode, or pinned) now and
    after every change of the shell's mode; the windows get restyle() calls. None when the
    library has no follower (the look stays as it is)."""
    def restyle(_c, m):
        look.use(m)
        for w in windows:
            w.restyle()
    try:
        from nfua_common.qt import mode as qmode
        return qmode.follow(app, restyle, which="apps", set_palette=True, pin=look.setting)
    except Exception:
        return None


def open_window(result=None, font_family=""):
    """The main window, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/keybinder/windows.json, key "main"; the first time DEFAULT_SIZE, shrunk to fit,
    centred on the screen under the pointer)."""
    from nfua_common.qt import winstate as qws
    win = Window(readers.collect() if result is None else result, font_family=font_family)
    win.saver = qws.remember(win, "nfua/keybinder", "main", default=fit_to_screen(DEFAULT_SIZE, win))
    return win


def main(args=()):
    from nfua_common import fonts
    from nfua_common.qt import widgets
    with widgets.plain_platform_theme():
        app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    try:
        family = fonts.family("ui")
    except Exception:
        family = ""
    if family:
        f = app.font()
        f.setFamily(family)
        app.setFont(f)
    look.use(look.wanted())
    win = open_window(readers.collect(), font_family=family)
    win.follow = follow_theme(app, [win])
    try:
        from nfua_common import assets
        from nfua_common.qt import assets as qassets
        m = assets.load(os.path.join(HERE, "assets", "slots.json"))
        win.setWindowIcon(qassets.icon(m, "keybinder.app"))
    except Exception:
        pass
    args = list(args)

    def opt(name):
        if name in args:
            i = args.index(name)
            return args[i + 1] if i + 1 < len(args) else ""
        return None
    if opt("--layer") is not None:
        for m in combo.layer_from_text(opt("--layer")):
            win.mod_buttons[m].setChecked(True)
    if opt("--group") is not None and opt("--group").isdigit():
        b = win.group_buttons.button(int(opt("--group")))
        if b is not None:
            b.click()
    if opt("--key"):
        win.view.select(opt("--key").upper())
    win.show()
    rc = app.exec()
    from nfua_common.qt import leave
    leave.leave(rc)
