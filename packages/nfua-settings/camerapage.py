"""Devices -> Camera: compact live webcam test widget (M-22).

Safe enumeration from /sys/class/video4linux + /dev/video*; never opens a camera until the user
presses "Test camera", cleans up on close/hide, and falls back gracefully when no camera is
attached or in headless offscreen mode.
"""
import os

from PyQt6.QtCore import QProcess, Qt, QTimer
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import look
import store


def _sys_root():
    return os.environ.get("NFUA_SETTINGS_ROOT", "")


def _tool_ffmpeg():
    exe = store.tool("ffmpeg")
    if exe and os.environ.get("NFUA_SETTINGS_CALLS"):
        w = os.environ.get("W", "")
        if not (w and os.path.realpath(exe).startswith(os.path.realpath(w) + os.sep)):
            return None
    return exe


def list_cameras(root=None):
    """Return [{"device": "/dev/video0", "name": "..."}] for capture-capable video4linux nodes."""
    base = _sys_root() if root is None else root
    v4l_dir = os.path.join(base, "sys", "class", "video4linux")
    out = []
    if os.path.isdir(v4l_dir):
        for entry in sorted(os.listdir(v4l_dir)):
            if not entry.startswith("video"):
                continue
            sub = os.path.join(v4l_dir, entry)
            idx_path = os.path.join(sub, "index")
            if os.path.isfile(idx_path):
                try:
                    idx = open(idx_path, encoding="utf-8", errors="replace").read().strip()
                except OSError:
                    idx = ""
                if idx.isdigit() and int(idx) != 0:
                    continue
            dev_path = "/dev/" + entry
            real_dev = os.path.join(base, "dev", entry) if base else dev_path
            if not os.path.exists(real_dev):
                continue
            try:
                label = open(os.path.join(sub, "name"), encoding="utf-8", errors="replace").read().strip()
            except OSError:
                label = entry
            out.append({"device": dev_path, "real_device": real_dev, "name": label or entry})
    return out


def _cleanup_proc_state(state):
    """Standalone non-self QObject::destroyed cleanup so QProcess never outlives widget teardown."""
    timer = state.get("timer")
    if timer is not None:
        try:
            timer.stop()
        except RuntimeError:
            pass
    proc = state.pop("proc", None)
    if proc is not None:
        try:
            proc.finished.disconnect()
        except (TypeError, RuntimeError):
            pass
        try:
            proc.kill()
            proc.waitForFinished(300)
            proc.deleteLater()
        except RuntimeError:
            pass


class CameraWidget(QWidget):
    """Compact live 'Test camera' preview block with clean fallback messages."""

    def __init__(self, win=None):
        super().__init__()
        self.win = win
        self.testing = False
        self.proc = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._grab_frame)
        self._proc_state = {"proc": None, "timer": self.timer}
        self.destroyed.connect(lambda *_a, st=self._proc_state: _cleanup_proc_state(st))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 6)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.combo = controls.Combo()
        self.combo.setMinimumWidth(220)
        self.btn = QPushButton("Test camera")
        self.btn.clicked.connect(self.toggle_test)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.reload_devices)
        bar.addWidget(self.combo)
        bar.addWidget(self.btn)
        bar.addWidget(self.refresh_btn)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.frame = QFrame()
        self.frame.setObjectName("camera-frame")
        self.frame.setFixedSize(320, 180)
        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(1, 1, 1, 1)
        self.preview = QLabel("No camera attached.")
        self.preview.setObjectName("camera-preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setWordWrap(True)
        fl.addWidget(self.preview)
        lay.addWidget(self.frame, 0, Qt.AlignmentFlag.AlignLeft)

        self.status = QLabel("")
        self.status.setObjectName("dim")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        look.styled(
            self.frame,
            "QFrame#camera-frame { background:%(s_output)s; border:1px solid %(s_output_border)s; border-radius:4px; }")
        look.styled(
            self.preview,
            "QLabel#camera-preview { background:%(s_output)s; color:%(s_text)s; border:none; padding:12px; }")
        self.reload_devices()

    def reload_devices(self):
        self.stop_test()
        cams = list_cameras()
        self.combo.clear()
        for c in cams:
            self.combo.addItem("%s (%s)" % (c["name"], c["device"]), c["device"])
        has = bool(cams)
        self.combo.setVisible(has)
        self.combo.setEnabled(has)
        self.btn.setEnabled(has)
        if has:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Press 'Test camera' to preview %s." % cams[0]["name"])
            self.status.setText("")
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("No camera attached.")
            self.status.setText("Connect a webcam and press Refresh.")

    def toggle_test(self):
        if self.testing:
            self.stop_test()
            return
        self.start_test()

    def start_test(self):
        dev = self.combo.currentData()
        if not dev:
            self.status.setText("No camera attached.")
            return
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" and not os.environ.get("NFUA_SETTINGS_CAMERA_TEST_ALLOW"):
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Camera preview unavailable in headless mode.")
            self.status.setText("Preview skipped (offscreen mode).")
            return
        exe = _tool_ffmpeg()
        if not exe:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Camera preview requires ffmpeg.")
            self.status.setText("Install ffmpeg to enable live camera preview.")
            return
        self.testing = True
        self.btn.setText("Stop test")
        self.status.setText("Starting camera %s..." % dev)
        self._grab_frame()

    def stop_test(self):
        self.testing = False
        self.timer.stop()
        p = self.proc
        self.proc = None
        self._proc_state["proc"] = None
        if p is not None:
            try:
                p.finished.disconnect()
            except (TypeError, RuntimeError):
                pass
            try:
                p.kill()
                p.waitForFinished(300)
                p.deleteLater()
            except RuntimeError:
                pass
        if hasattr(self, "btn"):
            self.btn.setText("Test camera")

    def _grab_frame(self):
        if not self.testing or self.proc is not None:
            return
        dev = self.combo.currentData()
        exe = _tool_ffmpeg()
        if not dev or not exe:
            self.stop_test()
            return
        p = QProcess()
        self.proc = p
        self._proc_state["proc"] = p
        p.finished.connect(lambda code, st, proc=p: self._frame_done(proc, code, st))
        p.start(exe, ["-nostdin", "-hide_banner", "-loglevel", "error", "-f", "v4l2",
                      "-video_size", "320x240", "-i", dev, "-vframes", "1",
                      "-f", "image2pipe", "-vcodec", "png", "-"])

    def _frame_done(self, proc, code, _status):
        try:
            proc.deleteLater()
        except RuntimeError:
            pass
        if proc is not self.proc:
            return
        self.proc = None
        self._proc_state["proc"] = None
        if not self.testing:
            return
        raw = bytes(proc.readAllStandardOutput())
        err = bytes(proc.readAllStandardError()).decode("utf-8", "replace").strip()
        if code == 0 and raw:
            img = QImage.fromData(raw)
            if not img.isNull():
                pm = QPixmap.fromImage(img).scaled(self.preview.size(),
                                                   Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation)
                self.preview.setPixmap(pm)
                self.status.setText("Live preview active (%s)" % (self.combo.currentData() or ""))
                self.timer.start(100)
                return
        self.stop_test()
        self.preview.setPixmap(QPixmap())
        self.preview.setText("Could not capture from camera.")
        self.status.setText(err.splitlines()[-1] if err else "Camera did not return a frame.")

    def hideEvent(self, e):
        super().hideEvent(e)
        self.stop_test()

    def closeEvent(self, e):
        self.stop_test()
        super().closeEvent(e)
