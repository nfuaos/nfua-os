"""Dialogs of the Notepad clone: Find, Replace, Go To, the save prompt, Page Setup, About,
Open / Save As with an Encoding box, and printing."""

import os
import sys
import time

from PyQt6.QtCore import QMarginsF, QPointF, QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QPageLayout, QPageSize, QPainter,
                         QTextLayout, QTextOption)
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog,
                             QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QRadioButton, QSizePolicy, QDoubleSpinBox,
                             QVBoxLayout, QWidget)

import textio as T
from crisp import CrispLabel

try:
    import wire  # noqa: F401
except ImportError:
    pass
from nfua_common import fonts as _nfonts
from nfua_common.qt import about as _nabout

APP_NAME = "Notepad"


def _btn(text, default=False):
    b = QPushButton(text)
    b.setAutoDefault(default)
    b.setDefault(default)
    b.setMinimumWidth(75)
    return b


class FindDialog(QDialog):
    """Find (replace=False) and Replace (replace=True) dialogs, modeless like Notepad's."""
    findNext = pyqtSignal()
    replaceOne = pyqtSignal()
    replaceAll = pyqtSignal()

    def __init__(self, parent, replace, state):
        super().__init__(parent)
        self.replace_mode = replace
        self.setWindowTitle("Replace" if replace else "Find")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.state = state
        g = QGridLayout(self)
        g.setContentsMargins(10, 10, 10, 10)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        lab = QLabel("Fi&nd what:")
        self.what = QLineEdit(state.get("what", ""))
        self.what.setMinimumWidth(210)
        lab.setBuddy(self.what)
        g.addWidget(lab, 0, 0)
        g.addWidget(self.what, 0, 1)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.b_next = _btn("&Find Next", True)
        col.addWidget(self.b_next)
        if replace:
            lab2 = QLabel("Re&place with:")
            self.repl = QLineEdit(state.get("repl", ""))
            lab2.setBuddy(self.repl)
            g.addWidget(lab2, 1, 0)
            g.addWidget(self.repl, 1, 1)
            self.b_rep = _btn("&Replace")
            self.b_all = _btn("Replace &All")
            col.addWidget(self.b_rep)
            col.addWidget(self.b_all)
            self.b_rep.clicked.connect(self._replace)
            self.b_all.clicked.connect(self._replace_all)
        self.b_cancel = _btn("Cancel")
        col.addWidget(self.b_cancel)
        col.addStretch(1)
        g.addLayout(col, 0, 2, 4, 1, Qt.AlignmentFlag.AlignTop)
        opts = QVBoxLayout()
        opts.setSpacing(4)
        self.case = QCheckBox("Match &case")
        self.case.setChecked(state.get("case", False))
        self.wrap = QCheckBox("W&rap around")
        self.wrap.setChecked(state.get("wrap", False))
        opts.addStretch(1)
        opts.addWidget(self.case)
        opts.addWidget(self.wrap)
        bottom = QHBoxLayout()
        bottom.addLayout(opts)
        if not replace:
            box = QGroupBox("Direction")
            bl = QHBoxLayout(box)
            bl.setContentsMargins(8, 4, 8, 6)
            self.up = QRadioButton("&Up")
            self.down = QRadioButton("&Down")
            (self.down if state.get("down", True) else self.up).setChecked(True)
            bl.addWidget(self.up)
            bl.addWidget(self.down)
            bottom.addWidget(box)
        g.addLayout(bottom, 2 if replace else 1, 0, 2, 2)
        self.b_next.clicked.connect(self._next)
        self.b_cancel.clicked.connect(self.close)
        from PyQt6.QtGui import QShortcut, QKeySequence
        QShortcut(QKeySequence("F3"), self, activated=self._next)
        self.prevRequested = None
        sc = QShortcut(QKeySequence("Shift+F3"), self)
        sc.activated.connect(lambda: self.prevRequested and (self.save_state(), self.prevRequested()))
        self.what.textChanged.connect(self._sync)
        self.what.returnPressed.connect(self._next)
        self._sync()
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def _sync(self):
        has = bool(self.what.text())
        self.b_next.setEnabled(has)
        if self.replace_mode:
            self.b_rep.setEnabled(has)
            self.b_all.setEnabled(has)

    def save_state(self):
        self.state["what"] = self.what.text()
        self.state["case"] = self.case.isChecked()
        self.state["wrap"] = self.wrap.isChecked()
        if self.replace_mode:
            self.state["repl"] = self.repl.text()
        else:
            self.state["down"] = self.down.isChecked()

    def _next(self):
        self.save_state()
        self.findNext.emit()

    def _replace(self):
        self.save_state()
        self.replaceOne.emit()

    def _replace_all(self):
        self.save_state()
        self.replaceAll.emit()

    def closeEvent(self, ev):
        self.save_state()
        super().closeEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)


class GoToDialog(QDialog):
    def __init__(self, parent, current, total):
        super().__init__(parent)
        self.setWindowTitle("Go To Line")
        self.total = total
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        lab = QLabel("&Line number:")
        self.edit = QLineEdit(str(current))
        self.edit.selectAll()
        lab.setBuddy(self.edit)
        from PyQt6.QtGui import QIntValidator
        self.edit.setValidator(QIntValidator(1, 2 ** 31 - 1, self))
        v.addWidget(lab)
        v.addWidget(self.edit)
        h = QHBoxLayout()
        h.addStretch(1)
        ok = _btn("Go To", True)
        cancel = _btn("Cancel")
        h.addWidget(ok)
        h.addWidget(cancel)
        v.addSpacing(6)
        v.addLayout(h)
        ok.clicked.connect(self._go)
        cancel.clicked.connect(self.reject)
        self.setFixedWidth(max(self.sizeHint().width(), 260))
        self.line = None

    def _go(self):
        try:
            n = int(self.edit.text())
        except ValueError:
            return
        if n > self.total or n < 1:
            message(self, "Notepad - Goto Line", "The line number is beyond the total number of lines")
            self.edit.selectAll()
            self.edit.setFocus()
            return
        self.line = n
        self.accept()


# ------------------------------------------------------------------------------------------------
# Task-dialog style prompt: blue main instruction on white, buttons on a grey band
# ------------------------------------------------------------------------------------------------

class Prompt(QDialog):
    def __init__(self, parent, title, instruction, text="", buttons=("OK",), default=0, cancel=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("Prompt")
        self.result_index = cancel if cancel is not None else len(buttons) - 1
        self.cancel_index = self.result_index
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QFrame()
        top.setObjectName("PromptTop")
        tl = QVBoxLayout(top)
        tl.setContentsMargins(12, 12, 24, 16)
        tl.setSpacing(8)
        ins = CrispLabel(instruction)
        ins.setObjectName("PromptInstruction")
        ins.setWordWrap(True)
        tl.addWidget(ins)
        if text:
            t = CrispLabel(text)
            t.setWordWrap(True)
            t.setObjectName("PromptText")
            tl.addWidget(t)
        v.addWidget(top, 1)
        band = QFrame()
        band.setObjectName("PromptBand")
        bl = QHBoxLayout(band)
        bl.setContentsMargins(12, 10, 12, 10)
        bl.addStretch(1)
        self.buttons = []
        for i, b in enumerate(buttons):
            btn = _btn(b, i == default)
            btn.clicked.connect(lambda _=False, i=i: self._done(i))
            bl.addWidget(btn)
            self.buttons.append(btn)
        v.addWidget(band)
        self.setMinimumWidth(360)
        self.setMaximumWidth(560)
        if self.buttons:
            self.buttons[default].setFocus()

    def _done(self, i):
        self.result_index = i
        self.accept()

    def reject(self):
        self.result_index = self.cancel_index
        super().reject()

    def ask(self):
        self.exec()
        return self.result_index


def message(parent, title, text, icon=None):
    d = Prompt(parent, title, text, buttons=("OK",))
    d.setObjectName("Message")
    d.exec()


# ------------------------------------------------------------------------------------------------
# Open / Save As with an Encoding box (like Notepad's)
# ------------------------------------------------------------------------------------------------

FILTERS = ["Text Documents (*.txt)", "All Files (*)"]


def _places():
    from PyQt6.QtCore import QStandardPaths as SP
    urls = []
    for loc in (SP.StandardLocation.DesktopLocation, SP.StandardLocation.DocumentsLocation,
                SP.StandardLocation.DownloadLocation, SP.StandardLocation.HomeLocation):
        p = SP.writableLocation(loc)
        if p and os.path.isdir(p):
            urls.append(QUrl.fromLocalFile(p))
    base = "/run/media/" + os.environ.get("USER", "")
    try:
        for n in sorted(os.listdir(base)):
            p = os.path.join(base, n)
            if os.path.ismount(p):
                urls.append(QUrl.fromLocalFile(p))
    except OSError:
        pass
    # network shares are already listed above when mounted under /run/media or /mnt
    urls.append(QUrl.fromLocalFile("/"))
    return urls


class FileDialog(QFileDialog):
    def __init__(self, parent, save, directory, enc_key=None, name=""):
        super().__init__(parent)
        self.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        self.setWindowTitle("Save As" if save else "Open")
        self.setAcceptMode(QFileDialog.AcceptMode.AcceptSave if save else QFileDialog.AcceptMode.AcceptOpen)
        self.setFileMode(QFileDialog.FileMode.AnyFile if save else QFileDialog.FileMode.ExistingFile)
        self.setNameFilters(FILTERS)
        self.setViewMode(QFileDialog.ViewMode.Detail)
        self.setSidebarUrls(_places())
        if directory and os.path.isdir(directory):
            self.setDirectory(directory)
        if name:
            self.selectFile(name)
        if not save or (name and not name.lower().endswith(".txt")):
            self.selectNameFilter(FILTERS[1] if save and name else FILTERS[0])
        self.combo = QComboBox()
        self.keys = []
        if not save:
            self.combo.addItem("Auto-Detect")
            self.keys.append(None)
        for e in T.ENCODINGS:
            if save and e.key not in T.SAVE_CHOICES and e.key != enc_key:
                continue
            self.combo.addItem(e.menu)
            self.keys.append(e.key)
        if save and enc_key in self.keys:
            self.combo.setCurrentIndex(self.keys.index(enc_key))
        lay = self.layout()
        if isinstance(lay, QGridLayout):
            row = lay.rowCount()
            lab = QLabel("&Encoding:")
            lab.setBuddy(self.combo)
            lay.addWidget(lab, row, 0)
            lay.addWidget(self.combo, row, 1)
        from PyQt6.QtWidgets import QSplitter
        sp = self.findChild(QSplitter)
        if sp is not None:
            sp.setSizes([200, 700])
        self.resize(900, 560)

    def encoding(self):
        return self.keys[self.combo.currentIndex()]

    def path(self):
        files = self.selectedFiles()
        if not files:
            return None
        p = files[0]
        if self.acceptMode() == QFileDialog.AcceptMode.AcceptSave and \
                self.selectedNameFilter() == FILTERS[0] and not os.path.splitext(os.path.basename(p))[1]:
            p += ".txt"
        return p


# ------------------------------------------------------------------------------------------------
# Open / Save As through the shell's file chooser (nfua_common.qt.filedialog)
# ------------------------------------------------------------------------------------------------
# The shell's chooser is the desktop's FileChooser portal (the shell's own Open / Save dialog
# answers there). Notepad's Encoding box goes along as a portal "choice" (a combo box in that
# dialog), so the shell dialog shows it next to the file name. Without a portal Notepad shows
# its own FileDialog above (Qt's dialog plus the same Encoding box): the library's own Qt
# fallback cannot show choices, so Notepad keeps that one. Line endings are not a dialog
# choice in Notepad: they stay as the file has them (status bar: convert).

ENC_CHOICE = "encoding"
AUTO = "auto"                        # the portal's value for Open's "Auto-Detect"


def encoding_list(save, enc_key=None):
    """[(key or None, label)] the Encoding box offers: Open = Auto-Detect + every encoding;
    Save As = the common ones + the document's own."""
    out = [] if save else [(None, "Auto-Detect")]
    for e in T.ENCODINGS:
        if save and e.key not in T.SAVE_CHOICES and e.key != enc_key:
            continue
        out.append((e.key, e.menu))
    return out


def _txt_rule(path, save, filter_name):
    """Save As with "Text Documents" and a name without an extension gets ".txt" (as the own dialog)."""
    if save and path and filter_name == FILTERS[0].split(" (")[0] and \
            not os.path.splitext(os.path.basename(path))[1]:
        return path + ".txt"
    return path


def _confirm_appended_overwrite(parent, raw_path, final_path):
    """If post-dialog '.txt' appending targeted an already existing file, confirm overwrite."""
    if not final_path or final_path == raw_path or not os.path.lexists(final_path):
        return True
    name = os.path.basename(final_path)
    r = Prompt(parent, "Confirm Save As", f"{name} already exists.",
               "Do you want to replace it?",
               buttons=("&Yes", "&No"), default=1, cancel=1).ask()
    return r == 0


def _own_dialog(parent, save, directory, enc_key, name):
    dlg = FileDialog(parent, save, directory, enc_key, name)
    if not dlg.exec():
        return None, None
    path = dlg.path()
    if save and path:
        files = dlg.selectedFiles()
        raw = files[0] if files else path
        if not _confirm_appended_overwrite(parent, raw, path):
            return None, None
    return (path, dlg.encoding()) if path else (None, None)


def ask_file(parent, save, directory, enc_key=None, name=""):
    """Open (save=False) or Save As (save=True) -> (path, encoding key) or (None, None) when
    cancelled. Open's key is None for Auto-Detect. The shell's chooser first, with the Encoding
    box as a portal choice; Notepad's own FileDialog when there is no portal. A portal that does
    not hand the choice back leaves Open on Auto-Detect and Save As on the document's encoding.
    `$NFUA_COMMON_FILEDIALOG` (the library's switch) = qt: always the own dialog; portal: never."""
    from nfua_common import legacy
    from nfua_common.qt import filedialog as F
    way = (legacy.getenv(F.ENV) or "auto").strip().lower()
    if way != "qt":
        items = encoding_list(save, enc_key)
        default = (enc_key if enc_key in [k for k, _l in items] else "utf-8") if save else AUTO
        choices = [(ENC_CHOICE, "Encoding:", [(k or AUTO, label) for k, label in items], default)]
        current = FILTERS[0].split(" (")[0]
        if save and name and not name.lower().endswith(".txt"):
            current = FILTERS[1].split(" (")[0]
        try:
            r = F.portal_ask("save" if save else "open", parent, "Save As" if save else "Open",
                             folder=directory if directory and os.path.isdir(directory) else None,
                             filters=";;".join(FILTERS), current_filter=current, name=name or None,
                             choices=choices)
        except Exception:                    # noqa: BLE001  no usable portal (missing, refused, gone)
            from PyQt6.QtCore import QCoreApplication
            if way == "portal" or QCoreApplication.closingDown():   # no new dialog while Notepad goes away
                return None, None
            r = None
        if r is not None:
            if r.cancelled or not r.paths:
                return None, None
            key = r.choices.get(ENC_CHOICE, default)
            if key == AUTO or key not in T.BY_KEY:
                key = None if not save else (default if default in T.BY_KEY else "utf-8")
            final = _txt_rule(r.paths[0], save, r.filter)
            if save and not _confirm_appended_overwrite(parent, r.paths[0], final):
                return None, None
            return final, key
    return _own_dialog(parent, save, directory, enc_key, name)


# ------------------------------------------------------------------------------------------------
# Page Setup and printing
# ------------------------------------------------------------------------------------------------

PAPERS = [("A4", QPageSize.PageSizeId.A4), ("Letter", QPageSize.PageSizeId.Letter),
          ("Legal", QPageSize.PageSizeId.Legal), ("A3", QPageSize.PageSizeId.A3),
          ("A5", QPageSize.PageSizeId.A5), ("B5", QPageSize.PageSizeId.B5)]

DEFAULT_PAGE = {"paper": "A4", "landscape": False, "left": 20.0, "right": 20.0, "top": 25.0,
                "bottom": 25.0, "header": "&f", "footer": "Page &p"}


class PageSetupDialog(QDialog):
    def __init__(self, parent, page):
        super().__init__(parent)
        self.setWindowTitle("Page Setup")
        self.page = dict(DEFAULT_PAGE, **(page or {}))
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        left = QVBoxLayout()
        pbox = QGroupBox("Paper")
        pl = QGridLayout(pbox)
        self.paper = QComboBox()
        lz = QLabel("Si&ze:")
        lz.setBuddy(self.paper)
        pl.addWidget(lz, 0, 0)
        for name, _ in PAPERS:
            self.paper.addItem(name)
        self.paper.setCurrentIndex(max(0, [n for n, _ in PAPERS].index(self.page["paper"])
                                       if self.page["paper"] in [n for n, _ in PAPERS] else 0))
        pl.addWidget(self.paper, 0, 1)
        left.addWidget(pbox)
        row = QHBoxLayout()
        obox = QGroupBox("Orientation")
        ol = QVBoxLayout(obox)
        self.portrait = QRadioButton("P&ortrait")
        self.landscape = QRadioButton("L&andscape")
        (self.landscape if self.page["landscape"] else self.portrait).setChecked(True)
        ol.addWidget(self.portrait)
        ol.addWidget(self.landscape)
        row.addWidget(obox)
        mbox = QGroupBox("Margins (millimeters)")
        ml = QGridLayout(mbox)
        self.m = {}
        for i, (key, lab) in enumerate((("left", "&Left:"), ("right", "&Right:"), ("top", "&Top:"),
                                         ("bottom", "&Bottom:"))):
            sb = QDoubleSpinBox()
            sb.setRange(0, 100)
            sb.setDecimals(1)
            sb.setValue(float(self.page[key]))
            l = QLabel(lab)
            l.setBuddy(sb)
            ml.addWidget(l, i // 2, (i % 2) * 2)
            ml.addWidget(sb, i // 2, (i % 2) * 2 + 1)
            self.m[key] = sb
        row.addWidget(mbox)
        left.addLayout(row)
        hf = QGridLayout()
        self.header = QLineEdit(self.page["header"])
        self.footer = QLineEdit(self.page["footer"])
        for row, (txt, ed) in enumerate((("&Header:", self.header), ("&Footer:", self.footer))):
            lb = QLabel(txt)
            lb.setBuddy(ed)
            hf.addWidget(lb, row, 0)
            hf.addWidget(ed, row, 1)
        left.addLayout(hf)
        top.addLayout(left, 1)
        self.preview = _PagePreview(self)
        top.addWidget(self.preview)
        v.addLayout(top)
        hint = CrispLabel("Header/footer codes: &f file name, &p page, &d date, &t time, "
                      "&l &c &r left/centre/right, && an ampersand")
        hint.setWordWrap(True)
        hint.setObjectName("Hint")
        v.addWidget(hint)
        bb = QHBoxLayout()
        bb.addStretch(1)
        ok = _btn("OK", True)
        cancel = _btn("Cancel")
        bb.addWidget(ok)
        bb.addWidget(cancel)
        v.addLayout(bb)
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        for w in (self.portrait, self.landscape):
            w.toggled.connect(self.preview.update)
        self.paper.currentIndexChanged.connect(self.preview.update)
        for sb in self.m.values():
            sb.valueChanged.connect(self.preview.update)

    def current(self):
        p = dict(self.page)
        p["paper"] = self.paper.currentText()
        p["landscape"] = self.landscape.isChecked()
        for k, sb in self.m.items():
            p[k] = sb.value()
        p["header"] = self.header.text()
        p["footer"] = self.footer.text()
        return p

    def _ok(self):
        self.page = self.current()
        self.accept()


class _PagePreview(QWidget):
    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg
        self.setFixedSize(150, 190)

    def paintEvent(self, ev):
        p = QPainter(self)
        page = self.dlg.current()
        size = page_size_mm(page)
        w, h = size
        scale = min((self.width() - 20) / w, (self.height() - 20) / h)
        pw, ph = w * scale, h * scale
        x0 = (self.width() - pw) / 2
        y0 = (self.height() - ph) / 2
        p.fillRect(QRectF(x0 + 3, y0 + 3, pw, ph), QColor("#808080"))
        p.fillRect(QRectF(x0, y0, pw, ph), QColor("#ffffff"))
        p.setPen(QColor("#000000"))
        p.drawRect(QRectF(x0, y0, pw, ph))
        l, r, t, b = (page["left"] * scale, page["right"] * scale, page["top"] * scale, page["bottom"] * scale)
        p.setPen(QColor("#c0c0c0"))
        y = y0 + t
        while y < y0 + ph - b:
            p.drawLine(QPointF(x0 + l, y), QPointF(x0 + pw - r, y))
            y += 4
        p.end()


def page_size_mm(page):
    pid = dict(PAPERS).get(page.get("paper"), QPageSize.PageSizeId.A4)
    s = QPageSize(pid).size(QPageSize.Unit.Millimeter)
    w, h = s.width(), s.height()
    return (h, w) if page.get("landscape") else (w, h)


def expand_codes(fmt, name, page_no):
    """Notepad header/footer codes -> (left, centre, right) texts."""
    parts = {"l": "", "c": "", "r": ""}
    where = "c"
    i = 0
    out = []
    now = time.localtime()
    from PyQt6.QtCore import QLocale, QDate, QTime
    loc = QLocale.system()
    while i < len(fmt):
        ch = fmt[i]
        if ch == "&" and i + 1 < len(fmt):
            code = fmt[i + 1].lower()
            i += 2
            if code == "f":
                out.append(name)
            elif code == "p":
                out.append(str(page_no))
            elif code == "d":
                out.append(loc.toString(QDate.currentDate(), QLocale.FormatType.ShortFormat))
            elif code == "t":
                out.append(loc.toString(QTime.currentTime(), QLocale.FormatType.ShortFormat))
            elif code in "lcr":
                parts[where] += "".join(out)
                out = []
                where = code
            elif code == "&":
                out.append("&")
            continue
        out.append(ch)
        i += 1
    parts[where] += "".join(out)
    return parts["l"], parts["c"], parts["r"]


def print_document(printer, buffer, font_family, font_pt, style_name, page, doc_name, progress=None):
    """Render the document onto a QPrinter (or PDF writer) with Notepad's page layout."""
    from editor import display_text
    pid = dict(PAPERS).get(page.get("paper"), QPageSize.PageSizeId.A4)
    layout = QPageLayout(QPageSize(pid),
                         QPageLayout.Orientation.Landscape if page.get("landscape") else QPageLayout.Orientation.Portrait,
                         QMarginsF(page["left"], page["top"], page["right"], page["bottom"]),
                         QPageLayout.Unit.Millimeter)
    printer.setPageLayout(layout)
    painter = QPainter()
    if not painter.begin(printer):
        raise OSError("The printer could not be started.")
    try:
        font = QFont(font_family)
        font.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        if style_name:
            font.setStyleName(style_name)
        font.setPointSizeF(font_pt)
        painter.setFont(font)
        fm = QFontMetricsF(font, printer)
        rect = printer.pageLayout().paintRectPixels(printer.resolution())
        W, H = rect.width(), rect.height()
        row_h = fm.lineSpacing()
        head_h = row_h * 2 if page.get("header") else 0
        foot_h = row_h * 2 if page.get("footer") else 0
        body_top = head_h
        body_bottom = H - foot_h
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        opt.setTabStopDistance(fm.horizontalAdvance(" ") * 8)
        page_no = 1
        y = body_top

        def decorate():
            for text, ypos in ((page.get("header", ""), 0), (page.get("footer", ""), H - row_h)):
                if not text:
                    continue
                l, c, r = expand_codes(text, doc_name, page_no)
                box = QRectF(0, ypos, W, row_h)
                painter.drawText(box, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, l)
                painter.drawText(box, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, c)
                painter.drawText(box, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, r)

        decorate()
        n = len(buffer)
        for i, s in enumerate(buffer.lines_iter()):
            if progress is not None and i % 2000 == 0:
                if progress(i, n) is False:
                    break
            for k in range(0, max(1, len(s)), 4096):
                lay = QTextLayout(display_text(s[k:k + 4096]), font, printer)
                lay.setTextOption(opt)
                lay.beginLayout()
                rows = []
                while True:
                    ln = lay.createLine()
                    if not ln.isValid():
                        break
                    ln.setLineWidth(W)
                    rows.append(ln)
                lay.endLayout()
                for ln in rows or [None]:
                    if y + row_h > body_bottom:
                        printer.newPage()
                        page_no += 1
                        decorate()
                        y = body_top
                    if ln is not None:
                        ln.draw(painter, QPointF(0, y - ln.y()))
                    y += row_h
    finally:
        painter.end()
    return page_no


# ------------------------------------------------------------------------------------------------
# About
# ------------------------------------------------------------------------------------------------

NOTEPAD_FEATURES = (
    "Preserves original encoding, line endings (LF / CRLF / CR / mixed), and raw invalid bytes",
    "Atomic saves with external-change checks and crash-safe unsaved session restore",
    "Find, Replace, Go To, word wrap, zoom, printing, and clickable status bar controls",
    "Super User Mode with syntax highlighting, line numbers, indent guides, and bracket matching",
)

NOTEPAD_SHORTCUTS = (
    ("Ctrl+N / Ctrl+Shift+N", "New document / new window"),
    ("Ctrl+O / Ctrl+S / Ctrl+Shift+S", "Open / save / save as"),
    ("Ctrl+P", "Print document"),
    ("Ctrl+Z / Ctrl+Y", "Undo / redo (also Alt+Backspace / Ctrl+Shift+Z)"),
    ("Ctrl+X / Ctrl+C / Ctrl+V", "Cut / copy / paste (also Shift+Del / Ctrl+Ins / Shift+Ins)"),
    ("Ctrl+F / F3 / Shift+F3", "Find / find next / find previous"),
    ("Ctrl+H / Ctrl+G", "Replace / go to line"),
    ("Ctrl+A / F5", "Select all / insert time and date"),
    ("Ctrl+E", "Search selected text on the web"),
    ("Ctrl++ / Ctrl+- / Ctrl+0", "Zoom in / zoom out / restore 100% (or Ctrl+Wheel)"),
    ("Ctrl+Shift+U", "Toggle Super User Mode"),
    ("Ctrl+Up / Ctrl+Down", "Scroll view one line without moving cursor"),
    ("Ctrl+Left / Ctrl+Right", "Move by word (Ctrl+Home / End: start / end of file)"),
    ("Ctrl+Backspace / Ctrl+Del", "Delete word left / right"),
)


class AboutDialog(_nabout.AboutDialog):
    def __init__(self, parent, icon=None, version=""):
        from PyQt6.QtCore import QT_VERSION_STR, PYQT_VERSION_STR
        app = getattr(parent, "app", None)
        dark = None
        if app is not None and app.settings["theme"] != "follow":
            dark = app.effective_dark()
        if icon is None and parent is not None:
            icon = parent.windowIcon()
        super().__init__(
            parent=parent,
            title=APP_NAME,
            version=str(version or ""),
            summary="A classic plain text editor that opens any text file without altering its bytes.",
            features=NOTEPAD_FEATURES,
            shortcuts=NOTEPAD_SHORTCUTS,
            icon=icon,
            extra=f"Python {sys.version.split()[0]} · Qt {QT_VERSION_STR} · PyQt {PYQT_VERSION_STR}",
            dark=dark,
            which="apps",
        )

    def restyle(self, dark=None):
        super().restyle(dark=dark)
        # Notepad's app-wide `* { font-family:...; font-size:9pt; }` rule overrides setFont() on
        # child widgets; restore AboutDialog's exact typography via higher-specificity ID rules.
        ui_fam = (_nfonts.family("ui") or "Sans Serif").replace("'", "").replace("\\", "")
        mono_fam = (_nfonts.family("mono") or "monospace").replace("'", "").replace("\\", "")
        s = self.scale
        font_qss = (
            "QLabel#nfuaAboutTitle { font-family:'%s'; font-size:%.2fpt; font-weight:bold; }\n"
            "QLabel#nfuaAboutVersion { font-family:'%s'; font-size:%.2fpt; font-weight:600; }\n"
            "QLabel#nfuaAboutSummary, QLabel#nfuaAboutSectionHeading "
            "{ font-family:'%s'; font-size:%.2fpt; }\n"
            "QLabel#nfuaAboutSectionHeading { font-weight:bold; }\n"
            "QLabel#nfuaAboutBullet { font-family:'%s'; font-size:%.2fpt; font-weight:bold; }\n"
            "QLabel#nfuaAboutFeature, QLabel#nfuaAboutShortcutDesc, QPushButton#nfuaAboutOk "
            "{ font-family:'%s'; font-size:%.2fpt; }\n"
            "QLabel#nfuaAboutKeycap { font-family:'%s'; font-size:%.2fpt; font-weight:600; }\n"
            "QLabel#nfuaAboutExtra { font-family:'%s'; font-size:%.2fpt; }\n"
        ) % (
            ui_fam, 13.5 * s,
            ui_fam, 8.5 * s,
            ui_fam, 9.5 * s,
            ui_fam, 9.0 * s,
            ui_fam, 9.0 * s,
            mono_fam, 8.5 * s,
            ui_fam, 8.5 * s,
        )
        self.setStyleSheet(self.styleSheet() + "\n" + font_qss)
