"""The Run box (PyQt6). Started by run.py with Qt's own scaling turned off: every size here is a
size at 100 % (measured from the familiar Run box, in dialog units of its 8 pt dialog font:
x 1.5 px, y 1.625 px) multiplied by the desktop scale; text is the "ui" font role at 9 pt
drawn 1:1 in device pixels without smoothing.

Layout at 100 % (client area 397 x 141):
    icon 32 x 32 at (11, 17); text at (54, 17), 332 x 30, two lines
    "Open:" at x 11; the drop-down at (54, 59), 332 x 23
    bottom strip from y 97 (line on top); OK / Cancel / Browse... 75 x 23 at y 108,
    6 px apart, the last 11 px from the right edge
"""

import os
import shlex
import sys
import time

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import (QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap,
                         QShortcut)
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QLabel, QListView, QListWidget,
                             QListWidgetItem, QPushButton, QWidget)

import wire                                  # noqa: F401  (finds the library first)
from nfua_common import cli, config, instance, paths, scale, theme
from nfua_common.qt import accesskeys, crisp, filedialog, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

import complete
import hooks
import launch
import resolver

APP = wire.APP
SOCK = wire.socket_path()
DESCRIPTION = "Enter the name of a program, folder, document or web address, and it opens."
# Own roles over the library's table, in pairs (dark = the look before the switch existed,
# light = the familiar light Run dialog: white body, #f0f0f0 button strip).
OVERRIDES = {
    "dark": {"body": "#202020", "strip": "#2b2b2b", "strip_line": "#3a3a3a", "edit": "#191919",
             "edit_border": "#9b9b9b", "edit_hover": "#d6d6d6", "button_hover": "#454545",
             "list": "#2b2b2b", "list_border": "#767676",
             "button_hover_line": "#ffffff", "focus_line": "#ffffff", "on_accent": "#ffffff"},
    "light": {"body": "#ffffff", "strip": "#f0f0f0", "strip_line": "#dfdfdf", "edit": "#ffffff",
              "edit_border": "#7a7a7a", "edit_hover": "#171717", "button_hover": "#e5f1fb",
              "list": "#ffffff", "list_border": "#646464",
              "button_hover_line": "#0078d7", "focus_line": "#0078d7", "on_accent": "#ffffff"},
}


def colours(mode):
    """The box's full table for a mode (library table + own pairs)."""
    base = theme.LIGHT if mode == "light" else theme.DARK
    return dict(base, **OVERRIDES["light" if mode == "light" else "dark"])


C = colours(theme.mode("apps"))     # read at paint / style time, refilled by restyle()
FRAME_CACHE = paths.cache_dir(wire.ID, "frame.json")


# ------------------------------------------------------------------ where the taskbar is
def taskbar_geometry():
    """The taskbar's geometry dict (contract notes/taskbar-geometry.md), or None (no taskbar,
    unreadable file): nfua_common.taskbar ($NFUA_TASKBAR_GEOMETRY_FILE in tests)."""
    from nfua_common import taskbar as _tb
    return _tb.geometry()


def box_corner(geo, avail, frame_w, frame_h, margin, ratio=1.0):
    """Top-left of the box's frame: the work area's corner next to Start (as the familiar box).
    geo: the taskbar dict or None; avail: (x, y, w, h) work area as Qt gives it (the fallback);
    frame sizes and margin in Qt px; ratio: screen px per Qt px (the file is in screen px).
    bottom bar / no file: bottom left; top or left bar: top left; right bar: top right."""
    x, y, w, h = avail
    edge = "bottom"
    if isinstance(geo, dict):
        edge = geo.get("edge") if geo.get("edge") in ("bottom", "top", "left", "right") else "bottom"
        wa = geo.get("workarea")
        if isinstance(wa, (list, tuple)) and len(wa) == 4 and all(isinstance(v, (int, float)) for v in wa) \
                and wa[2] > 0 and wa[3] > 0:
            r = ratio or 1.0
            x, y, w, h = (round(v / r) for v in wa)
    if edge == "bottom":
        return x + margin, y + h - margin - frame_h
    if edge == "right":
        return x + w - margin - frame_w, y + margin
    return x + margin, y + margin


# ------------------------------------------------------------------ icons (slots, else drawn)
_manifest = []


def manifest():
    """The app's icon slots (assets/slots.json; None when it cannot be read)."""
    if not _manifest:
        try:
            from nfua_common import assets
            _manifest.append(assets.load(os.path.join(wire.HERE, "assets", "slots.json")))
        except Exception:                # noqa: BLE001 - a broken manifest leaves the own drawings
            _manifest.append(None)
    return _manifest[0]


USER_STEPS = ("user", "source")


def user_image(slot, size, steps=USER_STEPS):
    """QImage of SLOT (run.app, run.error) when the user assigned a picture to it, else None: the
    own drawing stays until the user chooses (never a picked stand-in). Assigned = the user's own
    choice in NFUA Studio (the library's step "user", ~/.config/nfua/shell/icons.json; it wins
    over the manifest) or the slot's "source" picture found under the source roots. STEPS narrows
    which of the two count."""
    m = manifest()
    if m is None:
        return None
    try:
        res = m.resolve(slot, size)
        if res.step not in steps:
            return None
        from nfua_common.qt import assets as qassets
        pm = qassets.pixmap(res, size)
    except Exception:                    # noqa: BLE001 - unknown slot, unreadable file: own drawing
        return None
    if pm.isNull():
        return None
    return pm.toImage().scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)


def run_icon_image(size):
    """Slot run.app: a picture the user chose for it in NFUA Studio, else the user's set picture
    carried in icons/app (appicon.py), the exact PNG for SIZE."""
    img = user_image("run.app", size, steps=("user",))
    if img is not None:
        return img
    import appicon
    return appicon.image(size)


def error_icon_image(size):
    """Slot run.error; until the user assigns one: a red circle with a white cross (own drawing)."""
    img = user_image("run.error", size)
    if img is not None:
        return img
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    u = size / 32.0
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(C["critical"]))
    p.drawEllipse(QRectF(1 * u, 1 * u, 30 * u, 30 * u))
    pen = QPen(QColor("#ffffff"), 2.6 * u)
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    p.setPen(pen)
    p.drawLine(QPointF(11 * u, 11 * u), QPointF(21 * u, 21 * u))
    p.drawLine(QPointF(21 * u, 11 * u), QPointF(11 * u, 21 * u))
    p.end()
    return img


def run_icon():
    """The window icon: the NFUA Studio choice for run.app at every slot size, else the carried PNGs."""
    sizes = []
    m = manifest()
    if m is not None:
        try:
            sizes = list(m.slot("run.app")["sizes"])
        except Exception:                # noqa: BLE001 - no slot: the carried icon
            sizes = []
    imgs = [(z, user_image("run.app", z, steps=("user",))) for z in sizes]
    if imgs and all(img is not None for _z, img in imgs):
        ic = QIcon()
        for _z, img in imgs:
            ic.addPixmap(QPixmap.fromImage(img))
        return ic
    import appicon
    return appicon.qicon()


# ------------------------------------------------------------------ style
class Look:
    def __init__(self, s):
        self.s = s
        self.m = scale.Metrics(s)

    def px(self, v):
        return self.m.px(v)

    def font(self):
        return crisp.px_font(round(12 * self.s))

    def qss(self):
        L = self.px
        return """
QWidget { color: %(text)s; }
#RunDialog, ErrorBox { background: %(body)s; }
QLabel { background: transparent; }
QPushButton {
    background: %(button)s; color: %(text)s; border: %(b1)dpx solid %(button_border)s;
    border-radius: 0; padding: 0;
}
QPushButton:hover { background: %(button_hover)s; border-color: %(button_hover_line)s; }
QPushButton:pressed { background: %(pressed)s; }
QPushButton:focus { border: %(b2)dpx solid %(focus_line)s; }
QPushButton:default { border: %(b2)dpx solid %(accent)s; }
QPushButton:default:hover { border-color: %(accent_hover)s; }
QPushButton:disabled { color: %(text_disabled)s; border-color: %(button_border_disabled)s; background: %(button)s; }
QComboBox {
    background: %(edit)s; color: %(text)s; border: %(b1)dpx solid %(edit_border)s;
    border-radius: 0; padding: 0 0 0 %(pad)dpx;
}
QComboBox:hover { border-color: %(edit_hover)s; }
QComboBox:focus { border-color: %(accent)s; }
QComboBox::drop-down { width: %(arrow)dpx; border: none; background: transparent; }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QLineEdit {
    background: %(edit)s; color: %(text)s; border: none; padding: 0;
    selection-background-color: %(accent)s; selection-color: %(on_accent)s;
}
QComboBox QAbstractItemView {
    background: %(list)s; color: %(text)s; border: %(b1)dpx solid %(list_border)s;
    outline: 0; padding: 0; selection-background-color: %(accent)s; selection-color: %(on_accent)s;
}
QComboBox QAbstractItemView::item { min-height: %(row)dpx; padding: 0 %(pad)dpx; border: none; }
QComboBox QAbstractItemView::item:hover { background: %(hover)s; }
QComboBox QAbstractItemView::item:selected { background: %(accent)s; color: %(on_accent)s; }
QListWidget#SuggestPopup {
    background: %(list)s; color: %(text)s; border: %(b1)dpx solid %(list_border)s;
    outline: 0; padding: 0;
}
QListWidget#SuggestPopup::item { min-height: %(row)dpx; padding: %(pad)dpx %(pad)dpx; border: none; }
QListWidget#SuggestPopup::item:hover { background: %(hover)s; }
QListWidget#SuggestPopup::item:selected { background: %(accent)s; color: %(on_accent)s; }
QPushButton#SuggestBtn {
    text-align: left; padding: 0 %(pad2)dpx;
}
QScrollBar:vertical { background: %(scroll_track)s; width: %(sb)dpx; margin: 0; }
QScrollBar::handle:vertical { background: %(scroll_handle)s; min-height: %(sbmin)dpx; }
QScrollBar::handle:vertical:hover { background: %(scroll_handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
""" % dict(C, b1=L(1), b2=L(2), pad=L(3), pad2=L(8), arrow=L(17), row=L(20), sb=L(17), sbmin=L(24))


class RunCombo(QComboBox):
    """The editable drop-down; draws its own chevron (a style sheet cannot)."""

    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.look = look
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setCompleter(None)
        self.setMaxVisibleItems(10)
        self.setView(QListView())
        self.setDuplicatesEnabled(False)

    def paintEvent(self, e):
        super().paintEvent(e)
        L = self.look.px
        p = QPainter(self)
        w = L(17)
        r = QRect(self.width() - w - L(1), L(1), w, self.height() - 2 * L(1))
        cx, cy = r.center().x() + 1, r.center().y() + 1
        pen = QPen(QColor(C["text"] if self.isEnabled() else C["text_disabled"]), L(1))
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        p.setPen(pen)
        a = L(4)
        p.drawLine(cx - a, cy - a // 2, cx, cy + a // 2)
        p.drawLine(cx, cy + a // 2, cx + a, cy - a // 2)
        p.end()


class Strip(QWidget):
    """The lighter strip at the bottom with a line on top."""

    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.look = look

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(C["strip"]))
        p.fillRect(QRect(0, 0, self.width(), self.look.px(1)), QColor(C["strip_line"]))
        p.end()


def button(look, text, parent, x, y):
    b = QPushButton(text, parent)
    b.setGeometry(look.px(x), look.px(y), look.px(75), look.px(23))
    b.setFont(look.font())
    return b


# ------------------------------------------------------------------ the error box
class ErrorBox(QDialog):
    """"'...' was not found" with the red icon, optional 'Did you mean...?' buttons, 'Search with Win+S', and OK; the title is the name."""

    def __init__(self, look, title, message, parent=None, suggestions=(), show_search=False):
        super().__init__(parent)
        self.look = look
        self.chosen_suggestion = None
        self.search_clicked = False
        L = look.px
        self.setWindowTitle(title)
        self.setWindowIcon(QIcon(QPixmap.fromImage(error_icon_image(64))))
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint |
                            Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowSystemMenuHint)
        f = look.font()
        icon = QLabel(self)
        icon.setPixmap(QPixmap.fromImage(error_icon_image(L(32))))
        icon.setGeometry(L(25), L(26), L(32), L(32))
        text = QLabel(message, self)
        text.setTextFormat(Qt.TextFormat.PlainText)      # the typed name: "<b>" or "&" shown as typed
        text.setFont(f)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.setObjectName("message")
        width = L(330)
        h = text.heightForWidth(width)
        text.setGeometry(L(70), L(26) + max(0, (L(32) - h) // 2) if h < L(32) else L(26), width, h)
        body = max(L(26) + L(32), text.geometry().bottom())
        self.suggestion_buttons = []
        sugs = list(suggestions or ())[:3]
        if sugs:
            body += L(14)
            hdr = QLabel("Did you mean\u2026?", self)
            hdr.setFont(f)
            hdr.setGeometry(L(70), body, width, L(20))
            body += L(24)
            for sug in sugs:
                lbl = sug["label"]
                if sug.get("detail") and sug["detail"].lower() != lbl.lower():
                    lbl = "%s  (%s)" % (lbl, sug["detail"])
                btn = QPushButton(lbl, self)
                btn.setObjectName("SuggestBtn")
                btn.setFont(f)
                btn.setAutoDefault(False)
                btn.setGeometry(L(70), body, width, L(25))
                btn.clicked.connect(lambda _c=False, s=sug: self._pick(s))
                self.suggestion_buttons.append(btn)
                body += L(29)
            body += L(14)
        else:
            body += L(26)
        strip = Strip(look, self)
        W = L(70) + width + L(25)
        strip.setGeometry(0, body, W, L(42))
        self.search_btn = None
        if show_search:
            self.search_btn = QPushButton("Search with Win+S", strip)
            self.search_btn.setFont(f)
            self.search_btn.setAutoDefault(False)
            self.search_btn.setGeometry(L(11), L(10), L(138), L(23))
            self.search_btn.clicked.connect(self._search)
        self.ok = button(look, "OK", strip, 0, 10)
        self.ok.move(W - L(11) - L(75), L(10))
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        self.setFixedSize(W, body + L(42))
        self.message = message

    def _pick(self, sug):
        self.chosen_suggestion = sug
        self.accept()

    def _search(self):
        self.search_clicked = True
        self.accept()

    def showEvent(self, e):
        super().showEvent(e)
        par = self.parentWidget()
        if par is not None:
            g = par.frameGeometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + (g.height() - self.height()) // 2)
        self.ok.setFocus()


# ------------------------------------------------------------------ the Run box
class RunDialog(QDialog):
    def __init__(self, look, text=None, ctx=None):
        super().__init__()
        self.look = look
        L = look.px
        self.ctx = ctx or resolver.Context(env=launch.child_env())
        self.completer = None
        self.typed = ""
        self.last_result = None
        self.error_box = None
        self.settings = hooks.settings()
        self.setWindowTitle("Run")
        self.setWindowIcon(run_icon())
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowTitleHint |
                            Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowSystemMenuHint)
        self.setObjectName("RunDialog")
        f = look.font()

        icon = QLabel(self)
        icon.setPixmap(QPixmap.fromImage(run_icon_image(L(32))))
        icon.setGeometry(L(11), L(17), L(32), L(32))
        self.description = QLabel(DESCRIPTION, self)
        self.description.setFont(f)
        self.description.setWordWrap(True)
        self.description.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.description.setGeometry(L(54), L(17), L(332), L(32))

        self.combo = RunCombo(look, self)
        self.combo.setFont(f)
        self.combo.lineEdit().setFont(f)
        self.combo.setGeometry(L(54), L(59), L(332), L(23))
        self.label = QLabel("&Open:", self)
        self.label.setFont(f)
        self.label.setBuddy(self.combo)
        self.label.setGeometry(L(11), L(59), L(42), L(23))
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.strip = Strip(look, self)
        self.strip.setGeometry(0, L(97), L(397), L(141) - L(97))
        y = 108 - 97
        self.ok = button(look, "OK", self.strip, 149, y)
        self.cancel = button(look, "Cancel", self.strip, 230, y)
        self.browse = button(look, "&Browse...", self.strip, 311, y)
        self.ok.setDefault(True)
        self.ok.setAutoDefault(False)
        self.cancel.setAutoDefault(False)
        self.browse.setAutoDefault(False)
        self.ok.clicked.connect(self.run)
        self.cancel.clicked.connect(self.reject)
        self.browse.clicked.connect(self.choose_file)
        self.setFixedSize(L(397), L(141))
        self.setTabOrder(self.combo, self.ok)
        self.setTabOrder(self.ok, self.cancel)
        self.setTabOrder(self.cancel, self.browse)

        edit = self.combo.lineEdit()
        edit.textEdited.connect(self.on_edited)
        self.combo.editTextChanged.connect(self.update_ok)
        edit.installEventFilter(self)
        self.suggest_popup = QListWidget(self)
        self.suggest_popup.setObjectName("SuggestPopup")
        self.suggest_popup.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.suggest_popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.suggest_popup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.suggest_popup.setFont(f)
        self.suggest_popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.suggest_popup.itemClicked.connect(self._pick_popup_item)
        self.suggest_popup._navigated = False
        self.suggest_popup.hide()
        self.fill_history()
        self.set_text(text)
        self.place()

    # ---------------------------------------------------------------- text, history
    def fill_history(self):
        self.history = hooks.load_history() if self.settings["history"] else []
        keep = self.combo.currentText()
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItems(self.history)
        self.combo.setCurrentIndex(-1)
        self.combo.setEditText(keep)
        self.combo.blockSignals(False)
        self.completer = None
        self.hide_suggestions()
        self.update_ok()

    def set_text(self, text):
        """None = the last command (Win+R shows it selected, as the familiar box does)."""
        if text is None:
            text = self.history[0] if self.history else ""
        self.combo.setEditText(text)
        self.typed = text
        self.combo.lineEdit().selectAll()
        self.hide_suggestions()
        self.update_ok()

    def text(self):
        return self.combo.currentText()

    def update_ok(self, *_a):
        self.ok.setEnabled(bool(self.text().strip()))

    def hide_suggestions(self):
        if getattr(self, "suggest_popup", None) is not None:
            self.suggest_popup._navigated = False
            self.suggest_popup.hide()

    def _pick_popup_item(self, item):
        sug = item.data(Qt.ItemDataRole.UserRole)
        self.hide_suggestions()
        if not sug:
            return
        self.combo.setEditText(sug["run_text"])
        self.typed = sug["run_text"]
        self.combo.lineEdit().setCursorPosition(len(self.typed))

    def update_suggestions(self, text):
        if not self.settings["autocomplete"] or not text.strip() or self.combo.view().isVisible():
            self.hide_suggestions()
            return
        if self.completer is None:
            self.completer = complete.Completer(self.ctx, self.history)
        sugs = self.completer.suggest(text, limit=6)
        if not sugs:
            self.hide_suggestions()
            return
        L = self.look.px
        self.suggest_popup.clear()
        for sug in sugs:
            txt = sug["label"]
            if sug.get("detail") and sug["detail"].lower() != txt.lower():
                txt = "%s  —  %s" % (txt, sug["detail"])
            it = QListWidgetItem(txt)
            it.setData(Qt.ItemDataRole.UserRole, sug)
            self.suggest_popup.addItem(it)
        self.suggest_popup._navigated = False
        self.suggest_popup.setCurrentRow(-1)
        rows = min(len(sugs), 6)
        h = rows * L(22) + L(4)
        self.suggest_popup.setFixedSize(self.combo.width(), h)
        pos = self.combo.mapToGlobal(QPoint(0, self.combo.height() + L(2)))
        self.suggest_popup.move(pos)
        self.suggest_popup.show()

    def on_edited(self, text):
        """Inline completion + live semantic suggestions while the user types."""
        edit = self.combo.lineEdit()
        grew = len(text) > len(self.typed)
        self.typed = text
        if not self.settings["autocomplete"] or edit.cursorPosition() != len(text):
            self.hide_suggestions()
            return
        if self.completer is None:
            self.completer = complete.Completer(self.ctx, self.history)
        if grew:
            cand = self.completer.complete(text)
            if cand and len(cand) > len(text) and cand.lower().startswith(text.lower()):
                full = text + cand[len(text):]
                edit.setText(full)
                edit.setSelection(len(full), -(len(full) - len(text)))
        self.update_suggestions(self.typed)

    def eventFilter(self, obj, e):
        if obj is self.combo.lineEdit() and e.type() == QEvent.Type.KeyPress:
            if self.suggest_popup.isVisible():
                if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                    cnt = self.suggest_popup.count()
                    if cnt:
                        cur = self.suggest_popup.currentRow()
                        nxt = (0 if cur < 0 else (cur + 1) % cnt) if e.key() == Qt.Key.Key_Down else (
                            cnt - 1 if cur <= 0 else cur - 1)
                        self.suggest_popup.setCurrentRow(nxt)
                        self.suggest_popup._navigated = True
                    return True
                if e.key() == Qt.Key.Key_Tab:
                    it = self.suggest_popup.currentItem() or self.suggest_popup.item(0)
                    if it:
                        self._pick_popup_item(it)
                        return True
                if e.key() == Qt.Key.Key_Escape:
                    self.hide_suggestions()
                    return True
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.combo.view().isVisible():
                if self.suggest_popup.isVisible() and self.suggest_popup._navigated and self.suggest_popup.currentItem():
                    self._pick_popup_item(self.suggest_popup.currentItem())
                    return True
                self.hide_suggestions()
                if self.ok.isEnabled():
                    self.run()
                return True
        return super().eventFilter(obj, e)

    def closeEvent(self, e):
        self.hide_suggestions()
        super().closeEvent(e)

    def hideEvent(self, e):
        self.hide_suggestions()
        super().hideEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.cancel.hasFocus():
                self.reject()
            elif self.browse.hasFocus():
                self.choose_file()
            elif self.ok.hasFocus() or self.ok.isEnabled():
                self.run()
            return
        super().keyPressEvent(e)

    # ---------------------------------------------------------------- OK
    def run(self):
        self.hide_suggestions()
        text = self.text()
        if not text.strip():
            return
        r = resolver.resolve(text, self.ctx)
        self.last_result = r
        if not r["ok"]:
            sugs = complete.suggest_for_miss(text.strip(), self.ctx, limit=3) if r.get("kind") == "notfound" else []
            self.show_error(r["title"], r["message"], suggestions=sugs, query=text.strip())
            return
        done, err = launch.start(r)
        if not done:
            self.show_error(text.strip(), err)
            return
        hooks.add_history(text)
        self.accept()

    def search_with_wins(self, query):
        argv = self.ctx.app("search")
        if not argv:
            return False
        cmd = [argv[0], "--query", query] if query else list(argv)
        done, err = launch.start({"argv": cmd, "cwd": self.ctx.home, "kind": "alias", "text": query})
        if done:
            self.accept()
            return True
        self.show_error(query or "Search", err)
        return False

    def show_error(self, title, message, suggestions=(), query=""):
        self.hide_suggestions()
        show_search = bool(self.ctx.app("search")) and bool(query)
        box = ErrorBox(self.look, title, message, self, suggestions=suggestions, show_search=show_search)
        self.error_box = box
        box.exec()
        chosen = box.chosen_suggestion
        search_clicked = box.search_clicked
        self.error_box = None
        if search_clicked:
            self.search_with_wins(query)
            return
        if chosen:
            self.combo.setEditText(chosen["run_text"])
            self.typed = chosen["run_text"]
            self.run()
            return
        self.combo.lineEdit().selectAll()
        self.combo.setFocus()

    # ---------------------------------------------------------------- Browse...
    def choose_file(self):
        """The shell's own Open dialog (nfua_common.qt.filedialog: the FileChooser portal; Qt's dialog only
        as the fallback), starting in the home folder."""
        path = filedialog.open(self, "Browse", folder=self.ctx.home, filters="Programs (*);;All files (*)")
        if path:
            self.combo.setEditText(quote_path(path))
            self.typed = self.text()
            self.ok.setFocus()

    # ---------------------------------------------------------------- place
    def place(self):
        """The work area's corner next to Start, 12 px from the edges: bottom left for a
        bottom bar (and with no taskbar file), top left for a top or left bar, top right for a
        right bar. Frame size from the last time, corrected once the frame is known."""
        scr = QApplication.primaryScreen()
        if scr is None:
            return
        a = scr.availableGeometry()
        ext = config.read(FRAME_CACHE)
        top = int(ext.get("top", self.look.px(31)))
        bottom = int(ext.get("bottom", self.look.px(1)))
        side = int(ext.get("side", self.look.px(1)))
        self.move(*box_corner(taskbar_geometry(), (a.x(), a.y(), a.width(), a.height()),
                              self.width() + 2 * side, self.height() + top + bottom,
                              self.look.px(12), scr.devicePixelRatio()))

    def fix_place(self):
        fg, g = self.frameGeometry(), self.geometry()
        top, bottom, side = g.y() - fg.y(), fg.bottom() - g.bottom(), g.x() - fg.x()
        if top < 0 or bottom < 0 or side < 0 or top > self.look.px(80):
            return
        old = config.read(FRAME_CACHE)
        if old.get("top") != top or old.get("bottom") != bottom or old.get("side", side) != side \
                or "side" not in old:
            try:
                config.atomic_write(FRAME_CACHE, {"top": top, "bottom": bottom, "side": side})
            except OSError:
                pass
            self.place()

    def paintEvent(self, e):
        super().paintEvent(e)
        t0 = wire.env("T0")
        if t0 and not getattr(self, "_painted", False):
            self._painted = True
            print("%s: visible after %.0f ms" % (APP, (time.time() - float(t0)) * 1000),
                  file=sys.stderr, flush=True)

    def apply_setting(self, key, value):
        hooks.write_setting(key, value)
        self.settings = hooks.settings()
        if key in ("history", "history_size"):
            self.fill_history()

    def do_action(self, name, arg=None):
        hooks.do(name, arg)
        self.fill_history()


def quote_path(p):
    if not any(c in p for c in " \t\"'$&;|<>()`*?#!\\{}[]"):
        return p
    if '"' in p or "$" in p or "`" in p or "\\" in p:
        return shlex.quote(p)
    return '"%s"' % p


# ------------------------------------------------------------------ program
def build(text=None, scale_factor=None):
    """The application and the dialog (not shown). For tests and main()."""
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())
    if not isinstance(getattr(app, "_nfua_common_accesskey_style", None), accesskeys.Style):
        accesskeys.install(app)       # house rule: access-key underlines only while Alt is held

    def restyle(c, m):                          # the ONE place that applies colours
        C.clear()
        C.update(c)
        app.setStyleSheet(look.qss())

    app._nfua_run_theme_stop = qmode.follow(app, restyle, which="apps", colours=colours)
    app.setWindowIcon(run_icon())
    dlg = RunDialog(look, text)
    return app, dlg


def main(text=None):
    lock = instance.lock(APP)
    if lock is None:                            # another box is starting right now
        return 0 if instance.hand_over(SOCK, "SHOW\t" + ("" if text is None else "=" + text), wait=8) else 1
    app, dlg = build(text)

    def command(line, pid):
        r = cli.serve_hook(line, hooks.KEYS, settings=lambda: config.read(hooks.config_file()),
                           apply=dlg.apply_setting, do=dlg.do_action,
                           state=lambda: {"visible": dlg.isVisible(), "text": dlg.text(),
                                          "ok_enabled": dlg.ok.isEnabled(),
                                          "history_items": len(hooks.load_history()),
                                          "error_box": dlg.error_box.message if dlg.error_box else None,
                                          **theme.status_fields("apps", has_light=True)})
        if r is not None:
            return r
        if line.startswith("SHOW\t") or line == "SHOW":
            arg = line[5:]
            if arg.startswith("="):
                dlg.set_text(arg[1:])
            target = dlg.error_box or dlg
            widgets.raise_window(target)
            if target is dlg:
                dlg.combo.setFocus()
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", dlg.reject
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    dlg.finished.connect(lambda *_a: QTimer.singleShot(0, app.quit))
    dlg.show()
    widgets.raise_window(dlg)
    dlg.combo.setFocus()
    dlg.combo.lineEdit().selectAll()
    QTimer.singleShot(150, dlg.fix_place)
    app.exec()
    # history and settings are written when they change (add_history at OK, --set at once):
    # nothing is left to save here. Leave without taking Qt apart (no crash at exit).
    server.close()
    return leave.leave(0, app=app, threads=resolver.workers(), wait=1.0)
