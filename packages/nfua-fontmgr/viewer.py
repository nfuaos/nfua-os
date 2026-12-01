"""The Font Viewer (a window per font file): one font file, its name, version and kind, the
alphabet, the numbers, and "The quick brown fox jumps over the lazy dog." at 12, 18, 24, 36,
48, 60 and 72 pt, with Install (and Print, a later item). Samples are drawn the way text is
drawn on this PC (the shell-wide font-smoothing setting, named in the window)."""

import os

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QShortcut
from PyQt6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMainWindow, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

import fontdb
import icons
import installflow
import smooth
from look import C

SIZES = (12, 18, 24, 36, 48, 60, 72)
PANGRAM = "The quick brown fox jumps over the lazy dog. 1234567890"
ALPHABET = ("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            "1234567890.:,; ' \" (!?) +-*/=")


class Sheet(QWidget):
    """The white (light) / dark (dark look) sheet with the texts, painted line by line."""

    def __init__(self, viewer):
        super().__init__()
        self.v = viewer
        self.setObjectName("doc")
        self.setAutoFillBackground(False)
        self.lines = []
        self.ui_fonts = (None, None)

    def build(self):
        v = self.v
        lk = v.look
        px = lk.px
        ui = lk.font(12)
        ui_big = lk.font(15)
        self.ui_fonts = (ui, ui_big)
        face = v.face
        out = []                                      # (kind, text, font, colour, height)

        def add(text, font, colour, gap=0):
            h = QFontMetrics(font).height()
            out.append(("text", text, font, colour, h, gap))
        if face is None:
            add("This file is not a font this PC can read.", ui_big, "doc_text")
            add(v.path, ui, "doc_dim", px(6))
            self.lines = out
            return
        info = v.info
        add("Font name: %s" % face.name, ui_big, "doc_text")
        add("Version: %s" % (info.get("version") or face.version_text() or "unknown"), ui, "doc_text", px(6))
        add(fontdb.kind_text(info, v.path), ui, "doc_text", px(2))
        if info.get("copyright"):
            add(info["copyright"].replace("\r", " ").replace("\n", " "), ui, "doc_dim", px(2))
        add(v.where, ui, "doc_dim", px(2))
        add(smooth.describe(), ui, "doc_dim", px(2))
        out.append(("rule", None, None, "doc_rule", px(1), px(10)))
        f = icons.face_font(face, lk.pt_px(18))
        latin = icons.sample_for(face) == icons.LATIN_SAMPLE
        rows = ALPHABET if latin else (own_alphabet(face), "1234567890")
        for i, row in enumerate(rows):
            add(row, f, "doc_text", px(10) if i == 0 else px(2))
        out.append(("rule", None, None, "doc_rule", px(1), px(12)))
        sentence = PANGRAM if latin else own_alphabet(face) + " 1234567890"
        for pt in SIZES:
            f = icons.face_font(face, lk.pt_px(pt))
            h = QFontMetrics(f).height()
            out.append(("sized", sentence, f, "doc_text", h, px(8), "%d" % pt))
        self.lines = out

    def sizeHint(self):
        return self.content_size()

    def content_size(self):
        px = self.v.look.px
        w, h = 0, px(16)
        for ln in self.lines:
            h += ln[5] + ln[4]
            if ln[0] == "text":
                w = max(w, QFontMetrics(ln[2]).horizontalAdvance(ln[1]))
            elif ln[0] == "sized":
                w = max(w, px(36) + QFontMetrics(ln[2]).horizontalAdvance(ln[1]))
        return QSize(w + px(40), h + px(16))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(C["doc_bg"]))
        px = self.v.look.px
        x, y = px(20), px(16)
        for ln in self.lines:
            kind, text, font, colour, h, gap = ln[:6]
            y += gap
            if kind == "rule":
                p.fillRect(QRect(x, y, self.width() - 2 * x, max(1, h)), QColor(C[colour]))
            elif kind == "text":
                p.setFont(font)
                p.setPen(QColor(C[colour]))
                if font is self.ui_fonts[0] or font is self.ui_fonts[1]:       # info lines: "..." at the edge
                    text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, self.width() - 2 * x)
                p.drawText(QRect(x, y, 100000, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), text)
            else:
                label = self.v.look.font(12)
                p.setFont(label)
                p.setPen(QColor(C["doc_dim"]))
                fm = QFontMetrics(font)
                base = y + fm.ascent()
                p.drawText(x, base, ln[6])
                p.setFont(font)
                p.setPen(QColor(C[colour]))
                p.drawText(x + px(36), base, text)
            y += h
        p.end()


def own_alphabet(face):
    """The first letters of the face's own script (for a font without Latin letters)."""
    s = icons.sample_for(face, 40)
    return s


class FontViewer(QMainWindow):
    def __init__(self, look, path, index, host):
        super().__init__()
        self.look = look
        self.host = host
        self.path = os.path.abspath(path)
        self.setObjectName("fontview")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = look.px
        self.faces = fontdb.scan_file(self.path)
        self.face = None
        self.index = index or 0
        self.install_job = None
        self.installs = 0
        central = QWidget()
        central.setObjectName("central")
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("viewerBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(px(8), px(6), px(8), px(6))
        h.setSpacing(px(6))
        self.print_btn = QPushButton("&Print")
        self.print_btn.setEnabled(False)
        self.print_btn.setToolTip("Printing comes in a later version")
        self.install_btn = QPushButton("&Install")
        self.install_btn.clicked.connect(self.install)
        for b in (self.print_btn, self.install_btn):
            b.setMinimumWidth(px(75))
            h.addWidget(b)
        self.face_box = QComboBox()
        self.face_box.setVisible(len(self.faces) > 1)
        for f in self.faces:
            self.face_box.addItem(f.name)
        self.face_box.currentIndexChanged.connect(self.choose_face)
        h.addSpacing(px(8))
        h.addWidget(self.face_box)
        h.addStretch(1)
        self.state_label = QLabel("")
        self.state_label.setObjectName("dim")
        h.addWidget(self.state_label)
        v.addWidget(bar)
        self.sheet = Sheet(self)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("docScroll")
        self.scroll.setWidget(self.sheet)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        # long sample lines are cut at the window's edge, no sideways scroll
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().setSingleStep(px(20))
        v.addWidget(self.scroll, 1)
        self.setCentralWidget(central)
        QShortcut(QKeySequence("Escape"), self, activated=self.close)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Close), self, activated=self.close)
        pick = 0
        for i, f in enumerate(self.faces):
            if f.index == self.index:
                pick = i
        self.smooth_stop = smooth.on_change(self.rebuild)
        if self.faces:
            self.face_box.setCurrentIndex(pick)
        self.choose_face(pick)
        self.resize(px(760), px(640))

    def choose_face(self, i):
        self.face = self.faces[i] if 0 <= i < len(self.faces) else None
        self.info = fontdb.font_info(self.path, self.face.index) if self.face else {}
        self.setWindowTitle(self.face.name if self.face else os.path.basename(self.path))
        self.update_state()
        self.rebuild()

    def update_state(self):
        """Is this font installed? (the file itself is in fontconfig's list, or a face of the
        same name is)."""
        self.installed_as = None
        if not self.face:
            self.where = ""
            self.install_btn.setEnabled(False)
            self.state_label.setText("")
            return
        plan = fontdb.plan_install([self.path])
        pl = plan[0] if plan else None
        real = os.path.realpath(self.path)
        if fontdb.is_user_file(self.path) or (pl and pl.conflict == "self"):
            user = fontdb.is_user_file(self.path)
            if user:
                self.where = "Installed in your fonts: %s" % self.path
            else:
                pk = fontdb.owners([self.path]).get(self.path)
                self.where = "Installed system font%s: %s" % (" (package %s)" % pk if pk else "", self.path)
            self.installed_as = "this file"
            self.install_btn.setEnabled(False)
            self.state_label.setText("Installed")
        elif pl and pl.conflict:
            self.where = "A font of this name is installed already (%s). File: %s" % (
                "your fonts" if pl.conflict == "user" else "system font", real)
            self.installed_as = pl.conflict
            self.install_btn.setEnabled(True)
            self.state_label.setText("Same name installed")
        else:
            self.where = "Not installed. File: %s" % real
            self.install_btn.setEnabled(True)
            self.state_label.setText("Not installed")

    def rebuild(self):
        icons._samples.clear()
        self.sheet.build()
        self.sheet.setMinimumHeight(self.sheet.content_size().height())
        self.sheet.update()

    def restyle(self):
        self.rebuild()

    def install(self):
        if self.install_job and self.install_job.state == "running":
            return
        job = installflow.Job(self, self.look, [self.path], None)
        job.done.connect(lambda _p, j=job: self._installed(j))
        self.install_job = job
        if not job.start():
            return

    def _installed(self, job):
        self.installs += 1
        self.host.installed(job.plans)
        job.report_errors()
        if job.installed():
            self.install_btn.setEnabled(False)
            self.state_label.setText("Installed")
            dest = job.installed()[0].dest
            self.where = "Installed in your fonts: %s" % dest
            self.rebuild()

    def closeEvent(self, ev):
        try:
            self.smooth_stop()
        except Exception:
            pass
        self.host.viewer_closed(self)
        super().closeEvent(ev)

    def status(self):
        return {"file": self.path, "face": self.face.name if self.face else None,
                "faces": len(self.faces), "install_enabled": self.install_btn.isEnabled(),
                "state": self.state_label.text(), "installs": self.installs,
                "job": self.install_job.state if self.install_job else None,
                "lines": len(self.sheet.lines), "visible": self.isVisible()}
