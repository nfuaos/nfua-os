"""The Benchmarks window: every saved run (game, label, settings, measures), the live frame cap /
V-Sync for the next runs, and charts on demand: frame times over the run and average / 1 % low /
0.1 % low side by side for the ticked runs (up to four)."""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
                             QMessageBox, QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import fmt

from .. import DISPLAY_NAME, bench, gate, stats
from . import look

COLS = ("Chart", "Game", "Label", "Date", "Average", "1 % low", "0.1 % low", "Worst frame", "Length")
SERIES = ("graph_a", "graph_b", "graph_c", "graph_d")


class Chart(QWidget):
    """Frame times (lines) on top, the three FPS measures (bars) below."""

    def __init__(self, lk):
        super().__init__()
        self.lk = lk
        self.runs = []
        self.series = []
        self.setMinimumHeight(lk.px(260))

    def set_runs(self, runs):
        self.runs = runs[:4]
        self.series = [bench.frame_series(r) for r in self.runs]
        self.update()

    def colour(self, i):
        return QColor(look.C.get(SERIES[i % 4], "#4aa3ff"))

    def paintEvent(self, _ev):
        p = QPainter(self)
        px = self.lk.px
        c = look.C
        p.fillRect(self.rect(), QColor(c["window"]))
        p.setFont(self.lk.font(11))
        if not self.runs:
            p.setPen(QColor(c["text_dim"]))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Tick up to four runs to compare them")
            return
        w, h = self.width(), self.height()
        top = QRectF(px(48), px(30), w - px(60), h * 0.55 - px(38))     # a strip above for the legend
        # ---- frame times
        ymax = max((max(v for _t, v in s) for s in self.series if s), default=20.0)
        ymax = min(ymax, 200.0)
        xmax = max((s[-1][0] for s in self.series if s), default=1.0)
        grid = QPen(QColor(c["graph_grid"]))
        p.setPen(grid)
        for k in range(5):
            y = top.bottom() - top.height() * k / 4
            p.drawLine(QPointF(top.left(), y), QPointF(top.right(), y))
            p.setPen(QColor(c["text_dim"]))
            p.drawText(QRectF(0, y - px(8), top.left() - px(4), px(16)), Qt.AlignmentFlag.AlignRight,
                       fmt.num(ymax * k / 4, 0))
            p.setPen(grid)
        p.setPen(QColor(c["text_dim"]))
        p.drawText(QRectF(top.left(), top.bottom() + px(2), top.width(), px(16)), Qt.AlignmentFlag.AlignRight,
                   "frame time (ms) over %s s" % fmt.num(xmax, 0))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for i, s in enumerate(self.series):
            pen = QPen(self.colour(i))
            pen.setWidthF(max(1.0, self.lk.s))
            p.setPen(pen)
            pts = [QPointF(top.left() + top.width() * t / xmax, top.bottom() - top.height() * min(v, ymax) / ymax)
                   for t, v in s]
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        # ---- legend (which colour is which run)
        lx = top.left() + px(8)
        for i, r in enumerate(self.runs):
            text = "%s · %s · %s" % (r["game"], r["label"], fmt.time(r["t"]))
            p.fillRect(QRectF(lx, px(8), px(10), px(10)), self.colour(i))
            p.setPen(QColor(c["text"]))
            tw = p.fontMetrics().horizontalAdvance(text)
            p.drawText(QRectF(lx + px(14), px(4), tw + px(4), px(18)), Qt.AlignmentFlag.AlignLeft, text)
            lx += px(14) + tw + px(16)
        # ---- bars
        bot = QRectF(px(48), h * 0.55 + px(14), w - px(60), h * 0.45 - px(40))
        measures = (("avg_fps", "Average"), ("low1_fps", "1 % low"), ("low01_fps", "0.1 % low"))
        vmax = max((r.get(k) or 0 for r in self.runs for k, _n in measures), default=1) or 1
        gw = bot.width() / len(measures)
        bw = min(px(40), (gw - px(20)) / max(1, len(self.runs)))
        for g, (k, name) in enumerate(measures):
            x0 = bot.left() + g * gw + (gw - bw * len(self.runs)) / 2
            for i, r in enumerate(self.runs):
                v = r.get(k) or 0
                bh = (bot.height() - px(18)) * v / vmax
                rect = QRectF(x0 + i * bw, bot.bottom() - px(18) - bh, bw - px(2), bh)
                p.fillRect(rect, self.colour(i))
                p.setPen(QColor(c["text"]))
                p.drawText(QRectF(rect.left() - px(10), rect.top() - px(16), rect.width() + px(20), px(15)),
                           Qt.AlignmentFlag.AlignHCenter, fmt.num(v, 0))
            p.setPen(QColor(c["text_dim"]))
            p.drawText(QRectF(bot.left() + g * gw, bot.bottom() - px(16), gw, px(16)), Qt.AlignmentFlag.AlignHCenter,
                       name + " (FPS)")
        p.end()


class BenchWindow(QWidget):
    def __init__(self, lk, on_close=None):
        super().__init__(None)
        self.lk, self.on_close = lk, on_close
        self.setObjectName("settings")
        self.setWindowTitle("%s: benchmarks" % DISPLAY_NAME)
        px = lk.px
        self.resize(px(980), px(640))
        root = QVBoxLayout(self)
        root.setContentsMargins(px(12), px(10), px(12), px(10))
        top = QHBoxLayout()
        top.addWidget(QLabel("Next runs: frame &cap"))
        self.cap = QSpinBox()
        self.cap.setRange(0, 1000)
        self.cap.setSpecialValueText("none")
        self.cap.setSuffix(" FPS")
        top.itemAt(0).widget().setBuddy(self.cap)
        top.addWidget(self.cap)
        lv = QLabel("&V-Sync")
        top.addWidget(lv)
        self.vsync = QComboBox()
        for v, t in (("game", "As the game sets it"), ("off", "Off"), ("on", "On")):
            self.vsync.addItem(t, v)
        lv.setBuddy(self.vsync)
        top.addWidget(self.vsync)
        self.apply = QPushButton("&Apply now")
        self.apply.clicked.connect(self.apply_live)
        top.addWidget(self.apply)
        top.addStretch(1)
        root.addLayout(top)
        self.livenote = QLabel("Written into MangoHud's own settings file: the frame cap changes at once in a "
                               "running game, V-Sync when the game makes its window again. The graphics "
                               "card's power limit is shown per run.")
        self.livenote.setObjectName("hint")
        self.livenote.setWordWrap(True)
        root.addWidget(self.livenote)
        lo = QHBoxLayout()
        lo.addWidget(QLabel("Steam launch option:"))
        self.launch = QLineEdit()
        self.launch.setReadOnly(True)
        lo.addWidget(self.launch, 1)
        copy = QPushButton("C&opy")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.launch.text()))
        lo.addWidget(copy)
        root.addLayout(lo)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(list(COLS))
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(lambda *_a: self.redraw())
        root.addWidget(self.tree, 1)
        bar = QHBoxLayout()
        self.rename = QPushButton("&Label…")
        self.rename.clicked.connect(self.relabel)
        self.delete = QPushButton("&Delete…")
        self.delete.clicked.connect(self.remove)
        self.engine = QLabel("")
        self.engine.setObjectName("hint")
        bar.addWidget(self.rename)
        bar.addWidget(self.delete)
        bar.addStretch(1)
        bar.addWidget(self.engine)
        root.addLayout(bar)
        self.chart = Chart(lk)
        root.addWidget(self.chart, 1)
        ro = gate.gate()
        for wdg in (self.apply, self.rename, self.delete):
            wdg.setEnabled(not ro)
        self.runs = []

    def closeEvent(self, ev):
        super().closeEvent(ev)
        if self.on_close:
            self.on_close()

    def load(self):
        b = stats.bench_settings()
        self.cap.setValue(b["fps_limit"])
        self.vsync.setCurrentIndex(max(0, self.vsync.findData(b["vsync"])))
        try:
            self.launch.setText(stats.launch_option() if not gate.gate() else "")
        except OSError:
            self.launch.setText("")
        self.engine.setText("Measured with " + bench.engine_name())
        self.runs = bench.runs()
        self.tree.blockSignals(True)
        self.tree.clear()
        for i, r in enumerate(self.runs):
            it = QTreeWidgetItem(["", r["game"], r["label"], fmt.datetime(r["t"]), fmt.num(r["avg_fps"], 1),
                                  fmt.num(r["low1_fps"], 1), fmt.num(r["low01_fps"], 1),
                                  "%s ms" % fmt.num(r["worst_ms"], 1), "%s s" % fmt.num(r["seconds"], 0)])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if i < 2 else Qt.CheckState.Unchecked)
            it.setData(0, Qt.ItemDataRole.UserRole, r["id"])
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self.redraw()

    def ticked(self):
        ids = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                ids.append(it.data(0, Qt.ItemDataRole.UserRole))
        return [r for r in self.runs if r["id"] in ids]

    def redraw(self):
        self.chart.set_runs(self.ticked())

    def apply_live(self):
        bench.set_live(fps_limit=self.cap.value(), vsync=self.vsync.currentData())

    def current(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def relabel(self):
        rid = self.current()
        if not rid:
            return
        old = next((r["label"] for r in self.runs if r["id"] == rid), "")
        text, ok = QInputDialog.getText(self, "Label", "Label of this run:", text=old)
        if ok:
            bench.set_label(rid, text)
            self.load()

    def remove(self):
        rid = self.current()
        if not rid:
            return
        if QMessageBox.question(self, "Forget run", "Hide this run from the list?\n%s" % rid) == \
                QMessageBox.StandardButton.Yes:
            bench.remove(rid)
            self.load()
