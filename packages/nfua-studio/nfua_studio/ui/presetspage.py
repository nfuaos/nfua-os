"""The Presets page: the built-in NFUA default and the user's presets; apply (with a backup),
roll back, make one from the look now, duplicate, rename, edit, delete, import, export.

Reading and applying run the apps' own commands, which can take seconds (the window frames
rebuild their theme per key): that work runs on a worker thread, the page shows what it does,
and the answer comes back on the main thread."""
import copy
import json
import os
import threading

from PyQt6 import sip
from PyQt6.QtCore import QObject, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                             QListWidgetItem, QMessageBox, QPushButton, QSplitter, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import gate, iconlook, packs, presets
from . import dialogs, look

ROLE = Qt.ItemDataRole.UserRole


def show_value(v):
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, dict) and "source" in v:
        return v["source"] + ("" if "tint" not in v else ("  (recoloured)" if v["tint"] else "  (own colours)"))
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return "" if v is None else str(v)


class Worker(QObject):
    """Runs FN on a thread; CB(result) on the main thread, but only while the page that owns the worker is
    still there and its window has not closed (B1 follow-up: an answer that came after the window closed or
    the page was deleted ran CB on deleted widgets: RuntimeError in the slot, a crash under PyQt's default
    hook; a page deleted while the job ran made the thread's emit raise)."""
    done = pyqtSignal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.threads = []
        self.stopped = False
        self.done.connect(self._deliver)        # a bound slot: Qt drops it with this object

    def stop(self):
        """The window closed: answers that come now are dropped."""
        self.stopped = True

    def resume(self):
        self.stopped = False

    def alive(self):
        if self.stopped or sip.isdeleted(self):
            return False
        owner = self.parent()
        return owner is not None and not sip.isdeleted(owner)

    def _deliver(self, cb, res):
        if self.alive():
            cb(res)

    def run(self, fn, cb):
        def go():
            try:
                res = fn()
            except Exception as e:          # the page never dies of an app's answer
                res = e
            try:
                if self.alive():
                    self.done.emit(cb, res)
            except RuntimeError:            # the page (and this worker) went away meanwhile
                pass
        th = threading.Thread(target=go, daemon=True, name="studio-presets")
        self.threads = [t for t in self.threads if t.is_alive()] + [th]
        th.start()
        return th


class EditDialog(QDialog):
    """Which parts a preset holds, and every value of them (values as text; lists / objects as JSON)."""

    def __init__(self, preset, part_titles, parent=None):
        super().__init__(parent)
        self.preset = copy.deepcopy(preset)
        self.setWindowTitle("Edit preset - %s" % preset.get("name", ""))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Tick the parts this preset sets. Double-click a value to change it."))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Part / setting", "Value"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for pid, values in sorted(self.preset["parts"].items()):
            top = QTreeWidgetItem([part_titles.get(pid, pid), ""])
            top.setData(0, ROLE, pid)
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            top.setCheckState(0, Qt.CheckState.Checked)
            self.tree.addTopLevelItem(top)
            if pid == "icons":
                top.setText(1, "%d icons" % len(values))
                continue
            for k, v in sorted(values.items()):
                ch = QTreeWidgetItem([k, show_value(v) if not isinstance(v, (list, dict)) else json.dumps(v)])
                ch.setData(0, ROLE, k)
                ch.setData(1, ROLE, json.dumps(v))
                ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsEditable)
                top.addChild(ch)
            top.setExpanded(True)
        self.tree.itemDoubleClicked.connect(lambda it, col: self.tree.editItem(it, 1) if col == 1 and it.parent() else None)
        lay.addWidget(self.tree, 1)
        self.error = QLabel()
        self.error.setObjectName("banner")
        self.error.hide()
        lay.addWidget(self.error)
        bb = QDialogButtonBox()
        bb.addButton("&Save", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.try_accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        dialogs.fit_to_screen(self, QSize(720, 640))

    def result_preset(self):
        """The edited preset, or raises ValueError with the setting that is wrong."""
        out = copy.deepcopy(self.preset)
        parts = {}
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            pid = top.data(0, ROLE)
            if top.checkState(0) != Qt.CheckState.Checked:
                continue
            if pid == "icons":
                parts[pid] = out["parts"][pid]
                continue
            vals = {}
            for j in range(top.childCount()):
                ch = top.child(j)
                k, text = ch.data(0, ROLE), ch.text(1)
                old = json.loads(ch.data(1, ROLE))
                vals[k] = parse_value(text, old, "%s / %s" % (pid, k))
            parts[pid] = vals
        out["parts"] = parts
        return out

    def try_accept(self):
        try:
            self.edited = self.result_preset()
        except ValueError as e:
            self.error.setText(str(e))
            self.error.show()
            return
        self.accept()


def parse_value(text, old, where):
    """TEXT typed for a setting whose old value is OLD, in OLD's type."""
    t = text.strip()
    if isinstance(old, bool):
        if t.lower() in ("on", "true", "yes", "1"):
            return True
        if t.lower() in ("off", "false", "no", "0"):
            return False
        raise ValueError("%s needs on or off" % where)
    if isinstance(old, int) and not isinstance(old, bool):
        try:
            return int(t)
        except ValueError:
            if t == "auto":
                return t
            raise ValueError("%s needs a whole number" % where) from None
    if isinstance(old, float):
        try:
            return float(t)
        except ValueError:
            raise ValueError("%s needs a number" % where) from None
    if isinstance(old, (list, dict)):
        try:
            v = json.loads(t)
        except ValueError:
            raise ValueError("%s needs JSON like %s" % (where, json.dumps(old)[:40])) from None
        return v
    return text


class ThemeCard(QAbstractButton):
    """Visual theme preview card for the Themes & Presets page."""

    def __init__(self, spec, parent=None):
        super().__init__(parent)
        self.spec = spec
        self.setCheckable(True)
        self.setFixedSize(166, 98)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(spec["title"])
        self.setToolTip(spec.get("desc", spec["title"]))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sp = self.spec
        acc = QColor(sp["accent"])
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(QColor(look.C["panel"]))
        pen = QPen(acc if self.isChecked() else QColor(look.C["border"]))
        pen.setWidth(2 if self.isChecked() else 1)
        p.setPen(pen)
        p.drawRoundedRect(r, 7, 7)

        # Miniature desktop scene
        scr = QRectF(8, 7, self.width() - 16, 56)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(sp["bg"]))
        p.drawRoundedRect(scr, 4, 4)

        win = QRectF(scr.left() + 14, scr.top() + 7, scr.width() - 28, 34)
        p.setBrush(QColor(sp["win"]))
        p.drawRoundedRect(win, 3, 3)
        p.setBrush(acc)
        p.drawRect(QRectF(win.left(), win.top(), win.width(), 7))

        bar = QRectF(scr.left(), scr.bottom() - 9, scr.width(), 9)
        p.setBrush(QColor(sp["bar"]))
        p.drawRect(bar)
        ic_x = bar.center().x() - 10 if sp.get("center") else bar.left() + 5
        for k in range(4):
            p.setBrush(acc if k == 0 else QColor(sp["fg"]))
            p.drawRect(QRectF(ic_x + k * 6, bar.top() + 2.5, 4, 4))

        p.setPen(QColor(look.C["text"]))
        f = self.font()
        f.setBold(self.isChecked())
        p.setFont(f)
        p.drawText(QRectF(8, 66, self.width() - 16, 26), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                   sp["title"])
        p.end()


VISUAL_THEMES = (
    {"id": "nfua-default", "preset": "NFUA default", "title": "NFUA Default",
     "desc": "Default dark look, clean accent and system fonts",
     "bg": "#151922", "win": "#20242c", "bar": "#101217", "accent": "#0078d7", "fg": "#cccccc", "center": False},
    {"id": "classic-dark", "title": "Classic Dark",
     "desc": "Dark theme with classic left-aligned taskbar",
     "bg": "#14161b", "win": "#202020", "bar": "#101010", "accent": "#0078d7", "fg": "#d0d0d0", "center": False,
     "parts": {"mode": {"apps": "dark", "shell": "dark"}, "taskbar": {"style": "classic", "alignment": "left", "accent": False}}},
    {"id": "classic-light", "title": "Classic Light",
     "desc": "Crisp light theme with classic taskbar",
     "bg": "#dce4f0", "win": "#ffffff", "bar": "#e6e6e6", "accent": "#0067c0", "fg": "#333333", "center": False,
     "parts": {"mode": {"apps": "light", "shell": "light"}, "taskbar": {"style": "classic", "alignment": "left", "accent": False}}},
    {"id": "modern-centered", "title": "Modern Centered",
     "desc": "Dark theme with centered taskbar icons",
     "bg": "#161b26", "win": "#222630", "bar": "#12151c", "accent": "#4cc2ff", "fg": "#d8dee9", "center": True,
     "parts": {"mode": {"apps": "dark", "shell": "dark"}, "taskbar": {"style": "modern", "alignment": "center", "accent": False}}},
    {"id": "accent-bar", "title": "Accent Bar",
     "desc": "Accent colour across taskbar and window frames",
     "bg": "#1a1824", "win": "#23212d", "bar": "#005a9e", "accent": "#0078d7", "fg": "#ffffff", "center": False,
     "parts": {"mode": {"apps": "dark", "shell": "dark"}, "taskbar": {"accent": True}, "frames": {"accent_border": True}}},
    {"id": "high-contrast", "title": "High Contrast",
     "desc": "Pure black background with bright border contrast",
     "bg": "#000000", "win": "#0a0a0a", "bar": "#000000", "accent": "#ffd400", "fg": "#ffffff", "center": False,
     "parts": {"mode": {"apps": "dark", "shell": "dark"}, "frames": {"border_color": "#ffffff", "accent_color": "#ffd400", "accent_border": True}}},
)


class PresetsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.worker = Worker(self)
        self.busy = False
        self.last_result = None
        self.part_titles = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        intro = QLabel("Pick a visual theme preset or manage saved looks. Applying a theme saves a backup first so Roll back can restore your previous setup anytime.")
        intro.setWordWrap(True)
        intro.setObjectName("dim")
        lay.addWidget(intro)

        strip = QFrame()
        strip.setObjectName("themeStrip")
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(8)
        self.theme_cards = []
        for sp in VISUAL_THEMES:
            tc = ThemeCard(sp, strip)
            tc.clicked.connect(lambda _c=False, s=sp: self._pick_theme_card(s))
            self.theme_cards.append(tc)
            sl.addWidget(tc)
        sl.addStretch(1)
        lay.addWidget(strip)
        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setObjectName("presetList")
        self.list.currentItemChanged.connect(lambda *_a: self.show_preset())
        ll.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.new_btn = QPushButton("&New from the look now...")
        self.import_btn = QPushButton("I&mport...")
        row.addWidget(self.new_btn)
        row.addWidget(self.import_btn)
        ll.addLayout(row)
        # Icon look: one variant per icon family, applied in one click (backup + Roll back)
        self.look_box = QGroupBox("Icon look")
        self.look_box.setObjectName("iconLook")
        lb = QVBoxLayout(self.look_box)
        self.look_form = QFormLayout()
        lb.addLayout(self.look_form)
        lrow = QHBoxLayout()
        self.look_apply = QPushButton("Apply icon &look")
        self.look_save = QPushButton("Save as pre&set...")
        lrow.addWidget(self.look_apply)
        lrow.addWidget(self.look_save)
        lb.addLayout(lrow)
        self.look_note = QLabel()
        self.look_note.setObjectName("dim")
        self.look_note.setWordWrap(True)
        lb.addWidget(self.look_note)
        ll.addWidget(self.look_box)
        self.look_combos, self.look_now = {}, None
        self.look_apply.clicked.connect(lambda: self.apply_look())
        self.look_save.clicked.connect(lambda: self.save_look())
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 0, 0, 0)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.sub = QLabel()
        self.sub.setObjectName("dim")
        self.tree = QTreeWidget()
        self.tree.setObjectName("presetParts")
        self.tree.setHeaderLabels(["Part / setting", "In the preset", "Now"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.status = QLabel()
        self.status.setWordWrap(True)
        btns = QHBoxLayout()
        self.apply_btn = QPushButton("&Apply")
        self.compare_btn = QPushButton("&Compare with now")
        self.edit_btn = QPushButton("&Edit...")
        self.dup_btn = QPushButton("D&uplicate")
        self.rename_btn = QPushButton("Re&name...")
        self.export_btn = QPushButton("E&xport...")
        self.delete_btn = QPushButton("&Delete")
        for b in (self.apply_btn, self.compare_btn, self.edit_btn, self.dup_btn, self.rename_btn,
                  self.export_btn, self.delete_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        self.rollback_btn = QPushButton("&Roll back the last apply")
        rl.addWidget(self.title)
        rl.addWidget(self.sub)
        rl.addLayout(btns)
        rl.addWidget(self.tree, 1)
        rl.addWidget(self.status)
        rb = QHBoxLayout()
        rb.addWidget(self.rollback_btn)
        rb.addStretch(1)
        rl.addLayout(rb)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 900])
        lay.addWidget(split, 1)
        self.new_btn.clicked.connect(lambda: self.new_from_now())
        self.import_btn.clicked.connect(lambda: self.import_file())
        self.apply_btn.clicked.connect(lambda: self.apply_current())
        self.compare_btn.clicked.connect(lambda: self.compare())
        self.edit_btn.clicked.connect(lambda: self.edit_current())
        self.dup_btn.clicked.connect(lambda: self.duplicate())
        self.rename_btn.clicked.connect(lambda: self.rename())
        self.export_btn.clicked.connect(lambda: self.export_current())
        self.delete_btn.clicked.connect(lambda: self.delete_current())
        self.rollback_btn.clicked.connect(lambda: self.roll_back())
        self.build_look()
        self.reload()
        self.read_look()

    def _pick_theme_card(self, spec):
        for tc in self.theme_cards:
            tc.setChecked(tc.spec["id"] == spec["id"])
        target_name = spec.get("preset")
        if target_name:
            for i in range(self.list.count()):
                _p, d = self.list.item(i).data(ROLE)
                if d and d.get("name") == target_name:
                    self.list.setCurrentRow(i)
                    return
        if "parts" in spec and not self.win.gate_text:
            pre = {"format": presets.FORMAT, "kind": presets.KIND, "name": spec["title"], "author": "NFUA OS",
                   "parts": copy.deepcopy(spec["parts"])}
            if self.win.confirm("Apply theme", "Apply “%s”?\n\nA backup is saved first so Roll back can restore your previous look." % spec["title"]):
                self._start("Applying “%s” ..." % spec["title"], lambda: presets.apply(pre), self._applied)

    # ------------------------------------------------------------ list
    def reload(self, select=None):
        self.part_titles = {p.id: p.title for p in presets.parts()}
        self.part_titles.setdefault("wallpaper", "Desktop background")
        keep = select or (self.current()[1].get("name") if self.current()[1] else None)
        self.list.blockSignals(True)
        self.list.clear()
        pick = 0
        for b in [presets.builtin_default()] + presets.builtin_looks():
            it = QListWidgetItem("%s  (built in)" % b["name"])
            it.setData(ROLE, (None, b))
            self.list.addItem(it)
            if keep and b["name"] == keep:
                pick = self.list.count() - 1
        for path, data in presets.user_presets():
            it = QListWidgetItem(data.get("name") or os.path.basename(path))
            it.setData(ROLE, (path, data))
            self.list.addItem(it)
            if keep and data.get("name") == keep:
                pick = self.list.count() - 1
        self.list.setCurrentRow(pick)
        self.list.blockSignals(False)
        self.show_preset()
        self.update_buttons()

    def current(self):
        it = self.list.currentItem()
        return it.data(ROLE) if it else (None, None)

    def update_buttons(self):
        path, data = self.current()
        ro = bool(self.win.gate_text) or self.busy
        own = path is not None
        for b, on in ((self.apply_btn, data is not None and not ro), (self.compare_btn, data is not None and not self.busy),
                      (self.edit_btn, own and not ro), (self.dup_btn, data is not None and not ro),
                      (self.rename_btn, own and not ro), (self.export_btn, data is not None and not self.busy),
                      (self.delete_btn, own and not ro), (self.new_btn, not ro), (self.import_btn, not ro),
                      (self.rollback_btn, bool(presets.backups()) and not ro),
                      (self.look_apply, bool(self.look_combos) and not ro), (self.look_save, bool(self.look_combos) and not ro)):
            b.setEnabled(on)

    def show_preset(self, now=None):
        path, data = self.current()
        self.tree.clear()
        if data is None:
            self.title.setText("")
            self.sub.setText("")
            return
        self.title.setText(data.get("name", ""))
        bits = []
        if data.get("builtin"):
            bits.append("Built in: the look of a new account (dark mode, the default accent and fonts, every icon "
                        "back to its default)." if data["name"] == presets.DEFAULT_NAME
                        else "A built-in icon look (from the icon families file).")
        if data.get("author"):
            bits.append("By %s." % data["author"])
        if data.get("made"):
            bits.append("Made %s." % data["made"])
        self.sub.setText(" ".join(bits))
        for pid, values in data.get("parts", {}).items():
            top = QTreeWidgetItem([self.part_titles.get(pid, pid + " (not on this system)"), "", ""])
            self.tree.addTopLevelItem(top)
            if pid == "icons":
                top.setText(1, "%d icons%s" % (len(values), "" if values else " (every icon back to its default)"))
            for k, v in sorted(values.items()):
                ch = QTreeWidgetItem([k, show_value(v), ""])
                if now is not None and pid in now:
                    ch.setText(2, show_value(now[pid].get(k)) if k in now[pid] else "")
                    if now[pid].get(k) != v:
                        f = ch.font(1)
                        f.setBold(True)
                        ch.setFont(1, f)
                        ch.setFont(2, f)
                        ch.setToolTip(1, "differs from the look now")
                top.addChild(ch)
            top.setExpanded(pid != "icons")
        self.update_buttons()

    # ------------------------------------------------------------ icon look
    MIXED = "(your own picks)"

    def build_look(self):
        """One choice per family of the icon families file (a variant whose set folder is not
        there is shown but cannot be chosen)."""
        while self.look_form.rowCount():
            self.look_form.removeRow(0)
        self.look_combos = {}
        data = iconlook.listing()
        for fam in data["families"]:
            c = QComboBox()
            c.setObjectName("look-" + fam["id"])
            for v in fam["variants"]:
                c.addItem(v["title"], v["id"])
                if v.get("available") is False:
                    i = c.count() - 1
                    c.model().item(i).setEnabled(False)
                    c.setItemData(i, "the set folder is not there", Qt.ItemDataRole.ToolTipRole)
            self.look_form.addRow(fam["title"].replace("&", "&&"), c)    # X3: the user's file may name one "A & B"
            self.look_combos[fam["id"]] = c
        bad = data["problems"]
        from .. import apply as applymod
        if getattr(self.win, "dev", False):
            self.look_note.setText(("Families file: %s. " % "; ".join(bad) if bad else "") +
                                   ("" if applymod.library_renders_launchers() else
                                    "App icons change in the apps' own windows; Start menu and pins update after "
                                    "the next library update. ") +
                                   "Families and looks are data: %s adds your own." % data["file"])
        else:
            self.look_note.setText("Choose an icon pack per category and apply in one click.")
            self.look_box.setToolTip("Custom families file: %s" % data["file"])
        self.look_box.setVisible(bool(self.look_combos))

    def read_look(self, keep=None):
        """Read the look in force into the box; KEEP = the status text to show again afterwards
        (the result of an apply)."""
        return self._start("Reading the icon look now ...", lambda: presets.IconLookPart().read(),
                           lambda res: self._look_read(res, keep))

    def _look_read(self, res, keep=None):
        if isinstance(res, Exception):
            self.status.setText("Could not read the icon look: %s" % res)
            return
        self.look_now = res
        for fid, c in self.look_combos.items():
            v = res.get(fid, "missing")
            if v == "missing":
                c.setEnabled(False)
                c.setToolTip("its app is not on this system")
                continue
            c.setEnabled(not self.win.gate_text)
            i = c.findData(v) if v is not None else -1
            if i < 0:
                if c.findData(None) < 0:
                    c.insertItem(0, self.MIXED, None)
                i = c.findData(None)
            c.setCurrentIndex(i)
        self.status.setText(keep or "")

    def look_values(self):
        """{family: variant} chosen in the box (families shown as "your own picks" left out)."""
        return {fid: c.currentData() for fid, c in self.look_combos.items()
                if c.isEnabled() and c.currentData() is not None}

    def apply_look(self):
        if self.win.gate_text:
            return None
        vals = self.look_values()
        if self.look_now:
            vals = {k: v for k, v in vals.items() if self.look_now.get(k) != v}
        if not vals:
            self.status.setText("The icon look is already like this.")
            return None
        pre = {"format": presets.FORMAT, "kind": presets.KIND, "name": "Icon look", "parts": {"iconlook": vals}}

        def done(res):
            self._applied(res)
            self.read_look(keep=self.status.text())
        return self._start("Applying the icon look ...", lambda: presets.apply(pre), done)

    def save_look(self, name=None):
        if self.win.gate_text:
            return None
        name = name or dialogs.ask_text(self, "Save icon look", "Name of the preset (this icon look):", "My icons")
        if not name:
            return None
        pre = {"format": presets.FORMAT, "kind": presets.KIND, "name": name, "author": "",
               "parts": {"iconlook": self.look_values()}}
        try:
            presets.store_preset(pre)
        except (gate.Refused, OSError) as e:
            self.status.setText(str(e))
            return None
        self.status.setText("Saved “%s”." % name)
        self.reload(select=name)
        return name

    # ------------------------------------------------------------ actions
    def _start(self, text, fn, cb):
        self.busy = True
        self.status.setText(text)
        self.update_buttons()

        def finish(res):
            self.busy = False
            self.update_buttons()
            cb(res)
        return self.worker.run(fn, finish)

    def compare(self):
        _path, data = self.current()
        if data is None:
            return None
        ids = set(data.get("parts", {}))
        return self._start("Reading the look now ...", lambda: presets.snapshot(ids=ids), self._compared)

    def _compared(self, res):
        if isinstance(res, Exception):
            self.status.setText("Could not read the look now: %s" % res)
            return
        self.show_preset(now=res["parts"])
        bad = res.get("unreadable") or {}
        self.status.setText("Compared with the look now." + (" Not readable: %s." % ", ".join(sorted(bad)) if bad else ""))

    def apply_current(self):
        _path, data = self.current()
        if data is None or self.win.gate_text:
            return None
        parts = [self.part_titles.get(p, p) for p in data.get("parts", {})]
        if not self.win.confirm("Apply preset", "Apply “%s”?\n\nIt sets: %s.\n\nA backup of all of it is "
                                                "kept first: “Roll back the last apply” puts everything back."
                                % (data.get("name", ""), ", ".join(parts))):
            return None
        return self._start("Applying “%s” ..." % data.get("name", ""), lambda: presets.apply(data), self._applied)

    def _applied(self, res):
        self.last_result = res
        if isinstance(res, gate.Refused):
            self.status.setText(str(res))
            return
        if isinstance(res, Exception):
            self.status.setText("Not applied: %s" % res)
            return
        lines = []
        for pid, r in res.parts.items():
            t = self.part_titles.get(pid, pid)
            if r.get("error"):
                lines.append("%s: %s" % (t, r["error"]))
            elif r.get("refused"):
                lines.append("%s: %d set, not set: %s" % (t, len(r["done"]), ", ".join("%s (%s)" % kv for kv in sorted(r["refused"].items()))))
            else:
                lines.append("%s: done" % t)
        from .. import apply as applymod
        ln = applymod.summary(res.launchers)
        if ln:
            lines.append(ln)
        self.status.setText(("Applied." if res.ok else "Applied, with notes:") + "\n" + "\n".join(lines))
        self.win.reload_choices()

    def roll_back(self):
        if self.win.gate_text or not presets.backups():
            return None
        return self._start("Rolling back ...", lambda: presets.roll_back(), self._rolled)

    def _rolled(self, res):
        self.last_result = res
        if isinstance(res, Exception):
            self.status.setText("Not rolled back: %s" % res)
            return
        from .. import apply as applymod
        ln = applymod.summary(res.launchers) if res else None
        if res and not res.ok:
            lines = []
            for pid, r in res.parts.items():
                t = self.part_titles.get(pid, pid)
                if r.get("error"):
                    lines.append("%s: %s" % (t, r["error"]))
                elif r.get("refused"):
                    lines.append("%s: %d set, not set: %s" % (
                        t, len(r["done"]), ", ".join("%s (%s)" % kv for kv in sorted(r["refused"].items()))))
            if ln:
                lines.append(ln)
            has_err = any(r.get("error") for r in res.parts.values())
            head = "Roll back had errors (backup kept):" if has_err else "Rolled back, with notes:"
            self.status.setText(head + ("\n" + "\n".join(lines) if lines else ""))
        else:
            self.status.setText("Rolled back: the look before the last apply is in place again."
                                + ("\n" + ln if ln else ""))
        self.win.reload_choices()

    def new_from_now(self, name=None):
        if self.win.gate_text:
            return None
        name = name or dialogs.ask_text(self, "New preset", "Name of the new preset (the look now):", "My look")
        if not name:
            return None

        def make():
            snap = presets.snapshot(name=name)
            snap.pop("unreadable", None)
            return presets.store_preset(snap)
        return self._start("Reading the look now ...", make, lambda res: self._stored(res, name))

    def _stored(self, res, name):
        if isinstance(res, Exception):
            self.status.setText("Not saved: %s" % res)
            return
        self.status.setText("Saved “%s”." % name)
        self.reload(select=name)

    def duplicate(self):
        _path, data = self.current()
        if data is None or self.win.gate_text:
            return None
        d = copy.deepcopy(data)
        d.pop("builtin", None)
        d["name"] = "%s copy" % data.get("name", "Preset")
        try:
            presets.store_preset(d)
        except (gate.Refused, OSError) as e:
            self.status.setText(str(e))
            return None
        self.reload(select=d["name"])
        return d["name"]

    def rename(self, name=None):
        path, data = self.current()
        if path is None or self.win.gate_text:
            return None
        name = name or dialogs.ask_text(self, "Rename preset", "New name:", data.get("name", ""))
        if not name:
            return None
        data = dict(data, name=name)
        try:
            presets.store_preset(data, path=path)
        except (gate.Refused, OSError, ValueError) as e:
            return self._not_done("Rename preset", "Not renamed", e)
        self.reload(select=name)
        return name

    def edit_current(self):
        path, data = self.current()
        if path is None or self.win.gate_text:
            return None
        d = EditDialog(data, self.part_titles, self)
        if self.win.run_dialog(d) != QDialog.DialogCode.Accepted:
            return None
        edited = getattr(d, "edited", None) or d.result_preset()
        try:
            presets.store_preset(edited, path=path)
        except (gate.Refused, OSError, ValueError) as e:
            return self._not_done("Edit preset", "Not saved", e)
        self.reload(select=edited.get("name"))
        return edited

    def delete_current(self):
        path, data = self.current()
        if path is None or self.win.gate_text:
            return False
        if not self.win.confirm("Delete preset", "Delete “%s” from your presets?" % data.get("name", "")):
            return False
        try:
            presets.delete_preset(path)
        except (gate.Refused, OSError, ValueError) as e:
            self._not_done("Delete preset", "Not deleted", e)
            return False
        self.reload()
        return True

    def _not_done(self, title, what, err):
        """A preset file that cannot be written or removed (read-only or missing folder, file gone,
        the automation gate): say so in a message and on the page, list the files as they are now."""
        why = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
        where = getattr(err, "filename", None) if isinstance(err, OSError) else None
        text = "%s: %s%s" % (what, why, (" (%s)" % where) if where else "")
        self.status.setText(text)
        self.win.tell(title, text, QMessageBox.Icon.Warning)
        self.reload()
        return None

    def export_current(self, dest=None):
        _path, data = self.current()
        if data is None:
            return None
        dest = dest or self.win.ask_save("Export preset", (data.get("name") or "preset").replace(" ", "-") + presets.EXT,
                                         [("Presets", ["*" + presets.EXT])])
        if not dest:
            return None
        try:
            presets.save_file(data, dest)
        except (OSError, packs.PackError, ValueError) as e:
            self.status.setText("Not exported: %s" % e)
            return None
        self.status.setText("Exported to %s" % dest)
        return dest

    def import_file(self, path=None):
        if self.win.gate_text:
            return None
        path = path or self.win.ask_open("Import preset", [("Presets", ["*" + presets.EXT, "*.json"]), ("All files", ["*"])])
        if not path:
            return None
        try:
            data, notes = presets.load_file(path, self.win.cat)
            presets.store_preset(data)
        except (packs.PackError, gate.Refused, OSError, ValueError) as e:
            self.win.tell("Import preset", "This preset cannot be used:\n%s" % e, QMessageBox.Icon.Warning)
            return None
        self.reload(select=data.get("name"))
        self.status.setText("Imported “%s”.%s" % (data.get("name", ""), ("\n" + "\n".join(notes)) if notes else ""))
        return data


__all__ = ["PresetsPage", "EditDialog", "QCheckBox"]
