"""The "What to play?" card above the games: up to four picks (cover, name, why), each with Play
(Install for a Steam game not installed) and Not this one; Shuffle again; a box for games that
are not installed; Close. Picking comes from nfua_games.picks; the window feeds it its shown games."""
from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import look, widgets
from .look import qc


class PickCover(QWidget):
    clicked = pyqtSignal()

    def __init__(self, lk, loader, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.loader = loader
        self.game = None
        self.setFixedSize(lk.px(56), lk.px(84))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        loader.loaded.connect(lambda *_: self.update())

    def set_game(self, g):
        self.game = g
        self.update()

    def mousePressEvent(self, _e):
        self.clicked.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        path = look.chamfer_path(r, self.lk.cut(8))
        p.setClipPath(path)
        p.fillRect(r, qc("tile_a"))
        g = self.game or {}
        cov = g.get("covers") or {}
        drawn = False
        if cov.get("portrait"):
            img = self.loader.get(cov["portrait"], self.width(), self.height(), "crop")
            if img is not None and not img.isNull():
                p.drawImage(0, 0, img)
                drawn = True
        if not drawn and cov.get("icon"):
            n = self.lk.px(32)
            img = self.loader.get(cov["icon"], n, n, "fit")
            if img is not None and not img.isNull():
                p.drawImage((self.width() - img.width()) // 2, (self.height() - img.height()) // 2, img)
                drawn = True
        if not drawn:
            p.setPen(qc("chip_text"))
            p.setFont(self.lk.heading(13, 1))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, widgets.initials(g.get("name") or "?"))
        p.setClipping(False)
        p.end()


class PickTile(QWidget):
    def __init__(self, card, parent=None):
        super().__init__(parent)
        lk = card.lk
        px = lk.px
        self.card = card
        self.gid = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(10))
        self.cover = PickCover(lk, card.loader)
        self.cover.clicked.connect(lambda: self.gid and card.choose.emit(self.gid))
        lay.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(4))
        self.name = QLabel("")
        self.name.setFont(lk.font(12, bold=True))
        self.name.setWordWrap(True)
        col.addWidget(self.name)
        self.why = QLabel("")
        self.why.setObjectName("dim")
        self.why.setWordWrap(True)
        self.why.setFont(lk.font(11))
        col.addWidget(self.why)
        col.addStretch(1)
        self.play = QPushButton("Play")
        self.play.setObjectName("primary")
        self.play.clicked.connect(lambda: self.gid and card.play.emit(self.gid))
        self.skip = QPushButton("Not this one")
        self.skip.setToolTip("Leaves it out of the picks for a month")
        self.skip.clicked.connect(lambda: self.gid and card.snooze.emit(self.gid))
        for b in (self.play, self.skip):
            b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            col.addWidget(b)
        lay.addLayout(col, 1)
        self.setMinimumWidth(card.tile_min())
        self.setMaximumWidth(px(320))

    def set_pick(self, pick, g):
        self.gid = pick["id"]
        self.name.setText(pick["name"])
        self.why.setText(pick["why"])
        self.cover.set_game(g)
        self.play.setText("Install" if not pick["installed"] else "Play")


class PicksCard(QWidget):
    play = pyqtSignal(str)
    choose = pyqtSignal(str)
    snooze = pyqtSignal(str)
    shuffle = pyqtSignal()
    include = pyqtSignal(bool)
    closed = pyqtSignal()
    MAX = 5

    def tile_min(self):
        return self.lk.px(200)

    def capacity(self, width=None):
        """How many picks fit side by side (at least one, at most MAX)."""
        px = self.lk.px
        w = (width if width is not None else (self.width() if self.isVisible() else 0)) or self._outer_width()
        inner = w - px(22) * 2 - px(20) - px(16)
        return max(1, min(self.MAX, (inner + px(14)) // (self.tile_min() + px(14))))

    def _outer_width(self):
        par = self.parentWidget()
        return par.width() if par is not None else self.lk.px(900)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cap = self.capacity(self.width())
        for i, tl in enumerate(self.tiles):
            tl.setVisible(i < min(cap, len(self.picks)))

    def __init__(self, lk, loader, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.loader = loader
        px = lk.px
        outer = QVBoxLayout(self)
        outer.setContentsMargins(px(22), px(14), px(22), px(4))
        self.card = widgets.Card(lk)
        outer.addWidget(self.card)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(px(20), px(14), px(16), px(14))
        lay.setSpacing(px(10))
        head = QHBoxLayout()
        title = QLabel("WHAT TO PLAY?")
        title.setFont(lk.heading(14, 2))
        head.addWidget(title)
        self.sub = QLabel("")
        self.sub.setObjectName("dim")
        head.addWidget(self.sub, 1)
        lay.addLayout(head)
        self.row = QHBoxLayout()
        self.row.setSpacing(px(14))
        self.tiles = [PickTile(self) for _ in range(self.MAX)]
        for tl in self.tiles:
            self.row.addWidget(tl, 1)
        self.row.addStretch(0)
        lay.addLayout(self.row)
        self.empty = QLabel("Nothing to pick from here: change the filter, tick the box for games that are not "
                            "installed, or play something new.")
        self.empty.setObjectName("dim")
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        bottom = QHBoxLayout()
        self.all_box = QCheckBox("Also games that are &not installed")
        self.all_box.toggled.connect(self.include.emit)
        bottom.addWidget(self.all_box)
        bottom.addStretch(1)
        self.again = QPushButton("&Shuffle again")
        self.again.clicked.connect(self.shuffle.emit)
        bottom.addWidget(self.again)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.closed.emit)
        bottom.addWidget(self.close_btn)
        lay.addLayout(bottom)
        self.picks = []
        self.hide()

    def sizeHint(self):
        return QSize(self.lk.px(900), super().sizeHint().height())

    def show_picks(self, picks, games_by_id, pool_text=""):
        self.picks = list(picks)
        cap = self.capacity()
        for i, tl in enumerate(self.tiles):
            if i < len(picks) and i < cap:
                tl.set_pick(picks[i], games_by_id.get(picks[i]["id"]) or {})
                tl.show()
            else:
                tl.hide()
                tl.gid = None
        self.empty.setVisible(not picks)
        self.sub.setText(pool_text)
        self.show()
