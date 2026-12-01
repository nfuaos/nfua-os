"""Live evdev / js gamepad stick, trigger & button tester widget (M-107).

Reads /dev/input/js* only while the Controllers & Audio page is visible (showEvent starts polling,
hideEvent closes file descriptors -> zero idle RAM or file handles when page is closed).
Supports NFUA_GAMEPAD_ROOT sandbox / synthetic state injection for automated testing.
"""
import fcntl
import glob
import os
import struct

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import look

JSIOCGAXES = 0x80016a11
JSIOCGBUTTONS = 0x80016a12
JS_EVENT_FMT = "<IhBB"
JS_EVENT_SIZE = struct.calcsize(JS_EVENT_FMT)
JS_EVENT_BUTTON = 0x01
JS_EVENT_AXIS = 0x02
JS_EVENT_INIT = 0x80


def _dev_root():
    return os.environ.get("NFUA_GAMEPAD_ROOT") or os.environ.get("NFUA_SETTINGS_ROOT") or ""


def _jsiocgname(length=128):
    return 0x80006a13 | (length << 16)


def list_controllers():
    """List connected /dev/input/js* devices cleanly without blocking."""
    root = _dev_root()
    pat = os.path.join(root, "dev/input/js*") if root else "/dev/input/js*"
    out = []
    for path in sorted(glob.glob(pat)):
        base = os.path.basename(path)
        sys_name_p = os.path.join(root, "sys/class/input", base, "device/name") if root else "/sys/class/input/%s/device/name" % base
        name = ""
        try:
            with open(sys_name_p, "r", encoding="utf-8", errors="replace") as f:
                name = f.read().strip()
        except OSError:
            pass
        if not name:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                try:
                    buf = bytearray(128)
                    fcntl.ioctl(fd, _jsiocgname(128), buf)
                    name = buf.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
                finally:
                    os.close(fd)
            except OSError:
                name = base
        out.append({"path": path, "id": base, "name": name or base})
    return out


class StickCanvas(QWidget):
    """Draws Left & Right analog stick targets plus axis & button state cleanly with QPainter."""

    def __init__(self):
        super().__init__()
        self.axes = [0.0] * 8
        self.buttons = [False] * 16
        self.num_axes = 0
        self.num_buttons = 0
        self.setMinimumHeight(132)
        self.setMinimumWidth(360)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = QColor(look.col("s_card"))
        border = QColor(look.col("s_rule"))
        fg = QColor(look.col("s_text"))
        dim = QColor(look.col("s_dim"))
        acc = QColor(look.col("s_accent"))
        p.fillRect(self.rect(), bg)
        p.setPen(QPen(border, 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

        # Left and Right stick circles
        r = 42.0
        centers = [QPointF(68, 66), QPointF(176, 66)]
        pairs = ((0, 1, "L"), (3, 4, "R") if self.num_axes >= 5 else (2, 3, "R"))
        for idx, (cx_p, (ax_x, ax_y, tag)) in enumerate(zip(centers, pairs)):
            p.setPen(QPen(border, 1.5))
            p.drawEllipse(cx_p, r, r)
            p.setPen(QPen(dim, 1, Qt.PenStyle.DotLine))
            p.drawLine(QPointF(cx_p.x() - r, cx_p.y()), QPointF(cx_p.x() + r, cx_p.y()))
            p.drawLine(QPointF(cx_p.x(), cx_p.y() - r), QPointF(cx_p.x(), cx_p.y() + r))
            xv = max(-1.0, min(1.0, self.axes[ax_x])) if ax_x < len(self.axes) else 0.0
            yv = max(-1.0, min(1.0, self.axes[ax_y])) if ax_y < len(self.axes) else 0.0
            dot = QPointF(cx_p.x() + xv * (r - 6), cx_p.y() + yv * (r - 6))
            p.setBrush(acc)
            p.setPen(QPen(fg, 1))
            p.drawEllipse(dot, 5.5, 5.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(fg)
            p.drawText(QRectF(cx_p.x() - r, 112, r * 2, 18), Qt.AlignmentFlag.AlignCenter,
                       "%s (%.2f, %.2f)" % (tag, xv, yv))

        # Button grid on the right
        bx0, by0 = 246, 18
        p.setPen(dim)
        p.drawText(bx0, by0, "Buttons (%d)" % self.num_buttons)
        shown = max(12, min(16, self.num_buttons or 12))
        for i in range(shown):
            col, row = i % 4, i // 4
            rc = QRectF(bx0 + col * 28, by0 + 10 + row * 24, 24, 20)
            pressed = i < len(self.buttons) and self.buttons[i]
            p.fillRect(rc, acc if pressed else QColor(look.col("s_field")))
            p.setPen(QPen(fg if pressed else border, 1))
            p.drawRect(rc)
            p.setPen(QColor("#ffffff") if pressed else dim)
            p.drawText(rc, Qt.AlignmentFlag.AlignCenter, str(i))
        p.end()


class GamepadTester(QWidget):
    """On-demand gamepad stick & button tester for Gaming > Controllers & Audio."""

    def __init__(self, win=None):
        super().__init__()
        self.win = win
        self.fd = None
        self.devices = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.combo = controls.Combo()
        self.combo.setObjectName("gamepadSelect")
        self.combo.currentIndexChanged.connect(self._opened_selected)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("gamepadRefresh")
        self.refresh_btn.clicked.connect(self.refresh)
        top.addWidget(self.combo, 1)
        top.addWidget(self.refresh_btn)
        lay.addLayout(top)
        self.status = QLabel("Checking for game controllers...")
        self.status.setObjectName("dim")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.canvas = StickCanvas()
        lay.addWidget(self.canvas)
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._poll)

    def _close_fd(self):
        self.timer.stop()
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def refresh(self):
        self._close_fd()
        self.devices = list_controllers()
        self.combo.blockSignals(True)
        self.combo.clear()
        for d in self.devices:
            self.combo.addItem("%s (%s)" % (d["name"], d["id"]), d["path"])
        self.combo.blockSignals(False)
        if not self.devices:
            self.status.setText("No game controller detected (/dev/input/js*). Connect via USB or Bluetooth and click Refresh.")
            self.canvas.axes = [0.0] * 8
            self.canvas.buttons = [False] * 16
            self.canvas.num_axes = 0
            self.canvas.num_buttons = 0
            self.canvas.update()
        elif self.isVisible():
            self._opened_selected()

    def _opened_selected(self):
        self._close_fd()
        path = self.combo.currentData()
        if not path:
            return
        try:
            self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            ab = bytearray(1)
            bb = bytearray(1)
            try:
                fcntl.ioctl(self.fd, JSIOCGAXES, ab)
                fcntl.ioctl(self.fd, JSIOCGBUTTONS, bb)
            except OSError:
                ab[0], bb[0] = 6, 12
            self.canvas.num_axes = max(2, ab[0])
            self.canvas.num_buttons = max(4, bb[0])
            self.canvas.axes = [0.0] * max(8, self.canvas.num_axes)
            self.canvas.buttons = [False] * max(16, self.canvas.num_buttons)
            self.status.setText("Live input active (%d axes, %d buttons): move sticks or press buttons." % (
                ab[0], bb[0]))
            self.timer.start()
        except OSError as e:
            self.fd = None
            self.status.setText("Could not open %s (%s). Input testing needs read permission on /dev/input/js*." % (
                os.path.basename(path), e.strerror or str(e)))
        self.canvas.update()

    def feed_event(self, ev_type, number, value):
        """Apply one decoded js_event (used both by live /dev/input/js* and unit tests)."""
        base = ev_type & ~JS_EVENT_INIT
        if base == JS_EVENT_AXIS and 0 <= number < len(self.canvas.axes):
            self.canvas.axes[number] = max(-1.0, min(1.0, value / 32767.0))
        elif base == JS_EVENT_BUTTON and 0 <= number < len(self.canvas.buttons):
            self.canvas.buttons[number] = bool(value)

    def _poll(self):
        if self.fd is None:
            return
        changed = False
        try:
            while True:
                data = os.read(self.fd, JS_EVENT_SIZE)
                if len(data) < JS_EVENT_SIZE:
                    break
                _ts, val, etype, num = struct.unpack(JS_EVENT_FMT, data)
                self.feed_event(etype, num, val)
                changed = True
        except BlockingIOError:
            pass
        except OSError:
            self._close_fd()
            self.status.setText("Controller disconnected.")
            changed = True
        if changed:
            self.canvas.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def hideEvent(self, e):
        self._close_fd()
        super().hideEvent(e)
