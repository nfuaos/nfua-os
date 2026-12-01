"""Test drag source for tools/drop_inner.py (hidden screen only): a small top-most window that
starts a real drag (XDND) of the paths listed in PAYLOAD when the left button is pressed and moved.
Writes its device-pixel rectangle to RECT once shown.   drag_source.py PAYLOAD RECT"""
import sys
from PyQt6.QtCore import QMimeData, Qt, QUrl
from PyQt6.QtGui import QDrag
from PyQt6.QtWidgets import QApplication, QWidget

PAYLOAD, RECT = sys.argv[1], sys.argv[2]


class Source(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet('background: #c04040;')
        self.press = None

    def mousePressEvent(self, ev):
        self.press = ev.position()

    def mouseMoveEvent(self, ev):
        if self.press is None or (ev.position() - self.press).manhattanLength() < 6:
            return
        self.press = None
        md = QMimeData()
        lines = [l.strip() for l in open(PAYLOAD) if l.strip()]
        md.setUrls([QUrl.fromLocalFile(p) for p in lines if p.startswith('/')])
        ids = [l for l in lines if not l.startswith('/')]
        if ids:
            md.setData('application/x-desktop-file', '\n'.join(ids).encode())
        d = QDrag(self); d.setMimeData(md)
        r = d.exec(Qt.DropAction.CopyAction | Qt.DropAction.LinkAction)
        print('DRAG ended', r, flush=True)

    def showEvent(self, ev):
        dpr = self.devicePixelRatioF()
        g = self.geometry()
        open(RECT, 'w').write('%d %d %d %d\n' % (g.x() * dpr, g.y() * dpr, g.width() * dpr, g.height() * dpr))


app = QApplication(sys.argv)
w = Source(); w.setGeometry(1200, 150, 200, 120); w.show()
app.exec()
