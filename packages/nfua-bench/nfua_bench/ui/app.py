"""Main Qt6 window for NFUA Performance Index (`nfua-bench`, NFUA-IDX v3.0)."""
import html
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nfua_common import cli, instance, paths, scale
from nfua_common.qt import crash, svgpaint, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

from .. import (
    APP,
    DISPLAY_NAME,
    INDEX_VERSION,
    SEASON,
    benchmarks,
    card,
    graphics,
    history,
    privacy,
    safety,
    scoring,
    settings,
    sysinfo,
    upload,
)
from . import look

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
ICON_DIR = os.path.join(HERE, "assets", "icons")
PARTS_DIR = os.path.join(HERE, "assets", "parts")
TIERS_DIR = os.path.join(HERE, "assets", "tiers")
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
SVG_ICON = os.path.join(HERE, "assets", "nfua-bench.svg")
SOCK = instance.socket_path(APP)

QUICK_ACTIONS = (
    ("Power Plan", "nfua-power", []),
    ("Game Mode", "nfua-gamemode", []),
    ("Disk Cleanup", "nfua-cleanup", []),
    ("Security", "nfua-security", []),
    ("Resource Monitor", "nfua-resmon", []),
    ("System Info", "nfua-msinfo", []),
    ("Task Manager", "nfua-taskmgr", []),
    ("System Settings", "nfua-settings", ["--page", "system"]),
)


def _icon_candidates(size):
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return (
        os.path.join(ICON_DIR, "%s-%d.png" % (APP, size)),
        os.path.join(xdg_data, "icons", "hicolor", "%dx%d" % (size, size), "apps", APP + ".png"),
        "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (size, size, APP),
    )


def _find_icon_png(size):
    for p in _icon_candidates(size):
        if os.path.isfile(p):
            return p
    return None


def load_asset_pixmap(base_dir, filename, size):
    """Load a crisp transparent PNG asset scaled smoothly to SIZE x SIZE device pixels."""
    pref = ("png36", "png64", "png256") if size <= 44 else (("png64", "png256", "png36") if size <= 84 else ("png256", "png64", "png36"))
    for sub in pref:
        p = os.path.join(base_dir, sub, filename)
        if os.path.isfile(p):
            pm = QPixmap(p)
            if not pm.isNull():
                if pm.width() != size or pm.height() != size:
                    pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                return pm
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    return pm


def brand_pixmap(size):
    """Load the crisp Option 3B PNG icon scaled smoothly to SIZE device pixels."""
    ordered = [z for z in ICON_SIZES if z >= size] + list(reversed([z for z in ICON_SIZES if z < size]))
    for z in ordered:
        p = _find_icon_png(z)
        if p:
            pm = QPixmap(p)
            if not pm.isNull():
                if pm.width() != size or pm.height() != size:
                    pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                return pm
    if os.path.isfile(SVG_ICON):
        with open(SVG_ICON, "rb") as f:
            img = svgpaint.render(f.read(), size)
        if img is not None and not img.isNull():
            return QPixmap.fromImage(img)
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    return pm


def app_icon():
    """Load multi-size Option 3B transparent RGBA PNGs for desktop/menu/taskbar/window."""
    ic = QIcon()
    for z in ICON_SIZES:
        p = _find_icon_png(z)
        if p:
            ic.addFile(p, QSize(z, z))
    if not ic.isNull() and ic.availableSizes():
        return ic
    for z in (16, 24, 32, 48, 64):
        pm = brand_pixmap(z)
        if not pm.isNull():
            ic.addPixmap(pm)
    return ic


def _qa_icon(cmd, color_hex, size):
    """Draw a subtle crisp 15px vector glyph icon for sidebar quick action rows."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 16.0, size / 16.0)
    col = QColor(color_hex)
    p.setPen(QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if cmd == "nfua-power":
        p.drawPolyline(QPolygonF([QPointF(9.5, 1.8), QPointF(4.2, 8.8), QPointF(8.2, 8.8),
                                  QPointF(6.5, 14.2), QPointF(11.8, 7.2), QPointF(7.8, 7.2), QPointF(9.5, 1.8)]))
    elif cmd == "nfua-gamemode":
        p.drawRoundedRect(QRectF(2.0, 4.5, 12.0, 7.0), 3.0, 3.0)
        p.drawLine(QPointF(4.8, 8.0), QPointF(7.2, 8.0))
        p.drawLine(QPointF(6.0, 6.8), QPointF(6.0, 9.2))
        p.drawPoint(QPointF(10.5, 7.2))
        p.drawPoint(QPointF(11.6, 8.6))
    elif cmd == "nfua-cleanup":
        p.drawRoundedRect(QRectF(2.5, 8.5, 11.0, 4.8), 1.5, 1.5)
        p.drawLine(QPointF(4.5, 8.5), QPointF(6.0, 3.2))
        p.drawLine(QPointF(6.0, 3.2), QPointF(10.0, 3.2))
        p.drawLine(QPointF(10.0, 3.2), QPointF(11.5, 8.5))
    elif cmd == "nfua-security":
        p.drawPolygon(QPolygonF([QPointF(8.0, 2.0), QPointF(13.0, 4.0), QPointF(12.2, 9.5),
                                 QPointF(8.0, 14.0), QPointF(3.8, 9.5), QPointF(3.0, 4.0)]))
    elif cmd == "nfua-resmon":
        p.drawPolyline(QPolygonF([QPointF(1.8, 8.5), QPointF(4.5, 8.5), QPointF(6.3, 3.5),
                                  QPointF(9.4, 12.5), QPointF(11.4, 7.2), QPointF(14.2, 7.2)]))
    elif cmd == "nfua-msinfo":
        p.drawEllipse(QPointF(8.0, 8.0), 5.6, 5.6)
        p.drawLine(QPointF(8.0, 7.2), QPointF(8.0, 11.2))
        p.drawPoint(QPointF(8.0, 4.8))
    elif cmd == "nfua-taskmgr":
        p.drawRect(QRectF(2.2, 2.6, 11.6, 10.8))
        p.drawLine(QPointF(4.8, 11.2), QPointF(4.8, 7.6))
        p.drawLine(QPointF(8.0, 11.2), QPointF(8.0, 5.0))
        p.drawLine(QPointF(11.2, 11.2), QPointF(11.2, 6.4))
    else:
        p.drawEllipse(QPointF(8.0, 8.0), 2.4, 2.4)
        p.drawEllipse(QPointF(8.0, 8.0), 5.3, 5.3)
    p.end()
    return QIcon(pm)


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


class BenchBridge(QObject):
    stage = pyqtSignal(int, int, str, str)
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)


class CategoryCard(QFrame):
    """One of the 6 NFUA-IDX v3.0 hardware channel rows with floating transparent icon & unique gradient."""

    def __init__(self, key, title, lk, parent=None):
        super().__init__(parent)
        self.key = key
        self.lk = lk
        self.style_info = scoring.PART_STYLES[key]
        self._last_row = None
        self._last_delta = None
        self.setObjectName("card")

        outer = QHBoxLayout(self)
        outer.setContentsMargins(lk.px(6), lk.px(9), lk.px(12), lk.px(9))
        outer.setSpacing(lk.px(10))

        # Colored left accent stripe
        self.accent_strip = QFrame()
        self.accent_strip.setFixedWidth(max(3, lk.px(3)))
        self.accent_strip.setStyleSheet("background:%s; border-radius:%dpx;" % (
            self.style_info["grad_start"], max(1, lk.px(2))))
        outer.addWidget(self.accent_strip)

        # Plain floating transparent part icon (NO square box behind icon)
        icon_sz = lk.px(40)
        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(icon_sz, icon_sz)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setStyleSheet("background:transparent; border:none;")
        self.icon_lbl.setPixmap(load_asset_pixmap(PARTS_DIR, self.style_info["icon"], icon_sz))
        outer.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(lk.px(4))

        top = QHBoxLayout()
        top.setSpacing(lk.px(8))
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("catTitle")
        self.title_lbl.setFont(lk.font(14, bold=True))

        self.delta_lbl = QLabel("")
        self.delta_lbl.setObjectName("deltaGood")
        self.delta_lbl.setFont(lk.font(11, bold=True))

        self.pts_lbl = QLabel("—")
        self.pts_lbl.setObjectName("catPts")
        self.pts_lbl.setFont(lk.font(15, bold=True))
        self.pts_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        top.addWidget(self.title_lbl)
        top.addStretch(1)
        top.addWidget(self.delta_lbl)
        top.addWidget(self.pts_lbl)
        lay.addLayout(top)

        self.summary_lbl = QLabel("Ready to benchmark")
        self.summary_lbl.setObjectName("small")
        self.summary_lbl.setFont(lk.font(11))
        self.summary_lbl.setWordWrap(True)
        lay.addWidget(self.summary_lbl)

        self.bar = QProgressBar()
        self.bar.setRange(0, scoring.ELO_BAR_MAX)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(lk.px(8))
        lay.addWidget(self.bar)
        outer.addLayout(lay, 1)

        self._apply_channel_style(0)

    def _apply_channel_style(self, elo):
        st = self.style_info
        is_light = look.MODE["now"] == "light"
        score_hex = st["grad_start"] if is_light else st["text_hex"]
        self.pts_lbl.setStyleSheet("color:%s; font-size:%dpx; font-weight:bold;" % (score_hex, self.lk.px(15)))
        r_px = self.lk.px(4)
        self.bar.setStyleSheet(
            "QProgressBar { background:%s; border:none; border-radius:%dpx; }"
            "QProgressBar::chunk { background:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %s, stop:1 %s); "
            "border-radius:%dpx; }" % (look.C["track"], r_px, st["grad_start"], st["grad_end"], r_px)
        )
        bg_c = QColor(st["grad_start"])
        if is_light:
            self.setStyleSheet(
                "QFrame#card { background:%s; border:%dpx solid rgba(%d,%d,%d,65); border-radius:%dpx; }"
                % (look.C["card"], self.lk.px(1), bg_c.red(), bg_c.green(), bg_c.blue(), self.lk.px(12))
            )
        else:
            self.setStyleSheet(
                "QFrame#card { background:%s; border:%dpx solid rgba(%d,%d,%d,72); border-radius:%dpx; }"
                % (look.C["card"], self.lk.px(1), bg_c.red(), bg_c.green(), bg_c.blue(), self.lk.px(12))
            )

    def set_result(self, row, delta_row=None):
        self._last_row = row
        self._last_delta = delta_row
        elo = int((row or {}).get("elo") if (row and row.get("elo") is not None) else ((row or {}).get("points") or 0))
        self.pts_lbl.setText("{:,} ELO".format(elo) if elo > 0 else "0 ELO")
        self.summary_lbl.setText((row or {}).get("summary") or "Completed")
        self.bar.setRange(0, scoring.ELO_BAR_MAX)
        self.bar.setValue(min(scoring.ELO_BAR_MAX, max(0, elo)))
        self._apply_channel_style(elo)
        if delta_row and delta_row.get("delta_pct") is not None and delta_row.get("delta_elo") not in (None, 0):
            dp = float(delta_row["delta_pct"])
            sign = "+" if dp > 0 else ""
            arrow = "▲" if dp >= 0 else "▼"
            self.delta_lbl.setText("%s %s%.1f%%" % (arrow, sign, dp))
            self.delta_lbl.setObjectName("deltaGood" if dp >= 0 else "deltaBad")
            self.delta_lbl.style().unpolish(self.delta_lbl)
            self.delta_lbl.style().polish(self.delta_lbl)
        else:
            self.delta_lbl.setText("")

    def reset(self):
        self._last_row = None
        self._last_delta = None
        self.pts_lbl.setText("—")
        self.delta_lbl.setText("")
        self.summary_lbl.setText("Ready to benchmark")
        self.bar.setRange(0, scoring.ELO_BAR_MAX)
        self.bar.setValue(0)
        self._apply_channel_style(0)


class LeaderboardSubmitDialog(QDialog):
    """1-click opt-in preview & confirmation dialog before posting sanitized JSON to leaderboard."""

    def __init__(self, result, lk, parent=None):
        super().__init__(parent)
        self.result = result
        self.lk = lk
        self.upload_response = None
        self.setWindowTitle("Submit to NFUA Leaderboard")
        self.setMinimumWidth(lk.px(540))
        self.setMinimumHeight(lk.px(480))

        px = lk.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(14), px(16), px(14))
        lay.setSpacing(px(10))

        hdr = QLabel("Opt-In Leaderboard Submission Preview")
        hdr.setObjectName("h2")
        hdr.setFont(lk.font(16, bold=True))
        lay.addWidget(hdr)

        sub = QLabel("Only sanitized hardware telemetry and an anonymous salted rig_hash are uploaded. "
                     "Zero hostnames, usernames, mount paths, serials, or IP addresses are sent.")
        sub.setObjectName("dim")
        sub.setWordWrap(True)
        sub.setFont(lk.font(11))
        lay.addWidget(sub)

        specs = result.get("specs") or {}
        if specs.get("is_vm"):
            vm_box = QFrame()
            vm_box.setObjectName("loadWarn")
            vl = QHBoxLayout(vm_box)
            vl.setContentsMargins(px(10), px(6), px(10), px(6))
            vm_lbl = QLabel("Virtual Machine detected (%s) — submission will be tagged as VM." % (specs.get("virt") or "vm"))
            vm_lbl.setWordWrap(True)
            vl.addWidget(vm_lbl)
            lay.addWidget(vm_box)

        form_row = QHBoxLayout()
        form_row.setSpacing(px(10))

        h_col = QVBoxLayout()
        h_lbl = QLabel("Display Handle (optional)")
        h_lbl.setObjectName("small")
        self.handle_edit = QLineEdit()
        self.handle_edit.setMaxLength(32)
        self.handle_edit.setPlaceholderText("Anonymous")
        self.handle_edit.setText(settings.load().get("display_handle", ""))
        self.handle_edit.textChanged.connect(self._refresh_preview)
        h_col.addWidget(h_lbl)
        h_col.addWidget(self.handle_edit)
        form_row.addLayout(h_col, 2)

        ff_col = QVBoxLayout()
        ff_lbl = QLabel("Form Factor")
        ff_lbl.setObjectName("small")
        self.ff_cb = QComboBox()
        for label, val in (("Desktop", "desktop"), ("Laptop", "laptop"), ("Handheld", "handheld"), ("Server / VM", "server")):
            self.ff_cb.addItem(label, val)
        detected_ff = str(specs.get("form_factor") or sysinfo.detect_form_factor()).lower()
        if specs.get("is_vm") or detected_ff == "vm":
            detected_ff = "server"
        idx = self.ff_cb.findData(detected_ff)
        if idx >= 0:
            self.ff_cb.setCurrentIndex(idx)
        self.ff_cb.currentIndexChanged.connect(self._refresh_preview)
        ff_col.addWidget(ff_lbl)
        ff_col.addWidget(self.ff_cb)
        form_row.addLayout(ff_col, 1)
        lay.addLayout(form_row)

        self.size_lbl = QLabel("Payload Preview")
        self.size_lbl.setObjectName("small")
        lay.addWidget(self.size_lbl)

        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setFont(lk.font(11))
        lay.addWidget(self.preview_box, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("secondary")
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = QPushButton("Upload Result")
        self.confirm_btn.setObjectName("primary")
        self.confirm_btn.clicked.connect(self._do_upload)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.confirm_btn)
        lay.addLayout(btns)

        self._refresh_preview()

    def _refresh_preview(self):
        handle = self.handle_edit.text().strip()
        ff = self.ff_cb.currentData()
        try:
            payload = upload.build_submit_payload(
                self.result, display_handle=handle, form_factor=ff, nonce="<server-nonce>",
            )
            txt = json.dumps(payload, indent=2, ensure_ascii=False)
            sz_kb = len(json.dumps(payload, separators=(",", ":")).encode("utf-8")) / 1024.0
            self.size_lbl.setText("Payload Preview (%.1f KB / 15.0 KB limit · %s)" % (sz_kb, upload.DEFAULT_BASE_URL))
            self.preview_box.setPlainText(txt)
        except Exception as e:
            self.preview_box.setPlainText("Preview error: %s" % e)

    def _do_upload(self):
        handle = self.handle_edit.text().strip()
        ff = self.ff_cb.currentData()
        if not safety.gate():
            try:
                settings.save({"display_handle": handle})
            except Exception:
                pass
        self.confirm_btn.setEnabled(False)
        self.confirm_btn.setText("Uploading...")
        QApplication.processEvents()
        try:
            resp = upload.submit(self.result, display_handle=handle, form_factor=ff)
            self.upload_response = resp
            self.accept()
        except Exception as e:
            self.confirm_btn.setEnabled(True)
            self.confirm_btn.setText("Upload Result")
            QMessageBox.warning(self, DISPLAY_NAME, "Leaderboard upload failed:\n%s" % e)


class BenchWindow(QMainWindow):
    def __init__(self, app, lk, mode_follow, quick_mode=False):
        super().__init__()
        self.app = app
        self.lk = lk
        self.mode_follow = mode_follow
        self.quick_mode = quick_mode
        self.current_result = history.latest()
        self.running = False
        self._cancelled = False
        self._worker = None
        self._proc_holder = {"proc": None}

        self.setWindowTitle(DISPLAY_NAME)
        self.setWindowIcon(app_icon())

        self.bridge = BenchBridge(self)
        self.bridge.stage.connect(self._on_stage)
        self.bridge.finished.connect(self._on_finished)
        self.bridge.failed.connect(self._on_failed)

        self._build_ui()
        self._load_initial()

    def _after(self, ms, fn):
        t = QTimer(self)
        t.setSingleShot(True)
        t.timeout.connect(fn)
        t.start(ms)
        return t

    def cancel_active(self):
        self._cancelled = True
        proc = self._proc_holder.get("proc")
        if proc is not None:
            benchmarks.terminate_proc(proc)

    def closeEvent(self, ev):
        self.cancel_active()
        super().closeEvent(ev)

    def _build_ui(self):
        lk = self.lk
        px = lk.px
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Left sidebar
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(px(224))
        slay = QVBoxLayout(side)
        slay.setContentsMargins(px(10), px(14), px(10), px(12))
        slay.setSpacing(px(8))

        brand_row = QHBoxLayout()
        brand_row.setSpacing(px(8))
        ico = QLabel()
        ico.setPixmap(brand_pixmap(px(28)))
        brand_txt = QLabel("NFUA Index")
        brand_txt.setObjectName("h2")
        brand_row.addWidget(ico)
        brand_row.addWidget(brand_txt, 1)
        slay.addLayout(brand_row)

        nav_item_h = px(38)
        nav_gap = px(4)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setSpacing(nav_gap)
        self.nav.setUniformItemSizes(True)
        self.nav.setFrameShape(QFrame.Shape.NoFrame)
        self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setFont(lk.font(13))
        for nav_txt in ("Benchmark", "History & Compare", "Tiers & Guide"):
            it = QListWidgetItem(nav_txt)
            it.setSizeHint(QSize(0, nav_item_h))
            self.nav.addItem(it)
        self.nav.setCurrentRow(0)
        self.nav.setFixedHeight(3 * nav_item_h + 4 * nav_gap + px(4))
        self.nav.currentRowChanged.connect(lambda idx: self.pages.setCurrentIndex(idx))
        slay.addWidget(self.nav)

        qa_lay = QVBoxLayout()
        qa_lay.setContentsMargins(0, px(4), 0, 0)
        qa_lay.setSpacing(px(4))
        self.qa_hdr = QLabel("QUICK ACTIONS")
        self.qa_hdr.setObjectName("qaHeader")
        self.qa_hdr.setContentsMargins(px(8), 0, 0, px(2))
        qa_lay.addWidget(self.qa_hdr)

        self.qa_buttons = []
        qa_icon_sz = px(15)
        for label_txt, cmd, extra_args in QUICK_ACTIONS:
            b = QPushButton(label_txt)
            b.setObjectName("quickAction")
            b.setFixedHeight(px(32))
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setFont(lk.font(12))
            b.setIcon(_qa_icon(cmd, look.C["text_dim"], qa_icon_sz))
            b.setIconSize(QSize(qa_icon_sz, qa_icon_sz))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=cmd, ea=extra_args, l=label_txt: self._launch_tool(l, c, ea))
            qa_lay.addWidget(b)
            self.qa_buttons.append((b, cmd))
        slay.addLayout(qa_lay)

        slay.addStretch(1)

        # Theme selector
        th_row = QHBoxLayout()
        th_lbl = QLabel("Theme")
        th_lbl.setObjectName("small")
        self.theme_cb = QComboBox()
        self.theme_cb.addItem("Follow Shell", "follow")
        self.theme_cb.addItem("Dark", "dark")
        self.theme_cb.addItem("Light", "light")
        cur_th = settings.load().get("theme", "follow")
        idx = self.theme_cb.findData(cur_th)
        if idx >= 0:
            self.theme_cb.setCurrentIndex(idx)
        self.theme_cb.currentIndexChanged.connect(self._on_theme_changed)
        th_row.addWidget(th_lbl)
        th_row.addWidget(self.theme_cb, 1)
        slay.addLayout(th_row)
        root.addWidget(side)

        # Main stack inside right panel
        right_wrap = QWidget()
        rw_lay = QVBoxLayout(right_wrap)
        rw_lay.setContentsMargins(px(18), px(14), px(18), px(14))
        rw_lay.setSpacing(px(10))

        # Gate banner when in an agent session
        gate_why = safety.gate()
        if gate_why:
            gf = QFrame()
            gf.setObjectName("gate")
            gl = QHBoxLayout(gf)
            gl.setContentsMargins(px(10), px(6), px(10), px(6))
            g_lbl = QLabel(gate_why)
            g_lbl.setWordWrap(True)
            gl.addWidget(g_lbl)
            rw_lay.addWidget(gf)

        # Header: Row 1 = title + version pill + run buttons; Row 2 = wrapped hardware subtitle + drive selector
        hdr = QHBoxLayout()
        hdr.setSpacing(px(10))
        title_row = QHBoxLayout()
        title_row.setSpacing(px(8))
        h1 = QLabel(DISPLAY_NAME)
        h1.setObjectName("h1")
        ver = QLabel(INDEX_VERSION)
        ver.setObjectName("verPill")
        title_row.addWidget(h1)
        title_row.addWidget(ver)
        title_row.addStretch(1)
        hdr.addLayout(title_row, 1)

        self.quick_btn = QPushButton("Quick Run (~2 s)")
        self.quick_btn.setObjectName("secondary")
        self.quick_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.quick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_btn.clicked.connect(lambda: self.start_benchmark(quick=True))
        hdr.addWidget(self.quick_btn)

        self.run_btn = QPushButton("Run Full Benchmark")
        self.run_btn.setObjectName("primary")
        self.run_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.clicked.connect(lambda: self.start_benchmark(quick=False))
        hdr.addWidget(self.run_btn)
        rw_lay.addLayout(hdr)

        sub_hdr = QHBoxLayout()
        sub_hdr.setSpacing(px(10))
        self.specs_lbl = QLabel("Inspecting hardware...")
        self.specs_lbl.setObjectName("dim")
        self.specs_lbl.setWordWrap(True)
        sub_hdr.addWidget(self.specs_lbl, 1)

        self.mount_cb = QComboBox()
        for m_lbl, m_path in sysinfo.storage_mounts():
            self.mount_cb.addItem(m_lbl, m_path)
        self.mount_cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.mount_cb.setMinimumWidth(px(220))
        self.mount_cb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        sub_hdr.addWidget(self.mount_cb)
        rw_lay.addLayout(sub_hdr)

        # CPU load warning banner (visible when background_cpu_pct > 15%)
        self.load_warn_banner = QFrame()
        self.load_warn_banner.setObjectName("loadWarn")
        lwl = QHBoxLayout(self.load_warn_banner)
        lwl.setContentsMargins(px(10), px(6), px(10), px(6))
        self.load_warn_lbl = QLabel("")
        self.load_warn_lbl.setWordWrap(True)
        lwl.addWidget(self.load_warn_lbl)
        self.load_warn_banner.hide()
        rw_lay.addWidget(self.load_warn_banner)

        # Live status progress bar (shown during runs)
        self.prog_row = QFrame()
        self.prog_row.setObjectName("card")
        pl = QHBoxLayout(self.prog_row)
        pl.setContentsMargins(px(12), px(6), px(12), px(6))
        self.prog_lbl = QLabel("Idle")
        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 6)
        self.prog_bar.setValue(0)
        self.prog_bar.setTextVisible(False)
        self.prog_bar.setFixedHeight(px(8))
        pl.addWidget(self.prog_lbl, 1)
        pl.addWidget(self.prog_bar, 2)
        self.prog_row.hide()
        rw_lay.addWidget(self.prog_row)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_overview_page())
        self.pages.addWidget(self._build_history_page())
        self.pages.addWidget(self._build_tiers_page())
        rw_lay.addWidget(self.pages, 1)

        root.addWidget(right_wrap, 1)

    def _build_overview_page(self):
        lk = self.lk
        px = lk.px
        scroll = QScrollArea()
        scroll.setObjectName("mainScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        body = QWidget()
        body.setObjectName("scrollContent")
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, px(4), 0, 0)
        lay.setSpacing(px(14))

        # Left: 6 Hardware Channel rows
        left_col = QVBoxLayout()
        left_col.setSpacing(px(8))
        self.cat_cards = {}
        for key in scoring.CATEGORY_ORDER:
            cc = CategoryCard(key, scoring.CATEGORY_LABELS[key], lk)
            self.cat_cards[key] = cc
            left_col.addWidget(cc)
        left_col.addStretch(1)
        lay.addLayout(left_col, 3)

        # Right: 7-Tier Hero Emblem + Elo + World Percentile + Flex Badges + Limiting Factor + Actions
        hero = QFrame()
        hero.setObjectName("heroCard")
        hero.setMinimumWidth(px(300))
        hlay = QVBoxLayout(hero)
        hlay.setContentsMargins(px(16), px(14), px(16), px(14))
        hlay.setSpacing(px(8))

        emb_sz = px(106)
        self.tier_emblem = QLabel()
        self.tier_emblem.setFixedSize(emb_sz, emb_sz)
        self.tier_emblem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tier_emblem.setStyleSheet("background:transparent; border:none;")
        self.tier_emblem.setPixmap(load_asset_pixmap(TIERS_DIR, "office-pc.png", emb_sz))
        hlay.addWidget(self.tier_emblem, 0, Qt.AlignmentFlag.AlignHCenter)

        self.hero_elo_lbl = QLabel("—")
        self.hero_elo_lbl.setObjectName("heroScore")
        self.hero_elo_lbl.setFont(lk.font(32, bold=True))
        self.hero_elo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hlay.addWidget(self.hero_elo_lbl)

        self.tier_pill = QLabel("READY")
        self.tier_pill.setObjectName("tierPill")
        self.tier_pill.setFont(lk.font(13, bold=True))
        self.tier_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hlay.addWidget(self.tier_pill, 0, Qt.AlignmentFlag.AlignHCenter)

        self.world_lbl = QLabel("Run a benchmark for your %s score." % SEASON)
        self.world_lbl.setObjectName("dim")
        self.world_lbl.setFont(lk.font(12, bold=True))
        self.world_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.world_lbl.setWordWrap(True)
        hlay.addWidget(self.world_lbl)

        self.hero_delta_lbl = QLabel("")
        self.hero_delta_lbl.setObjectName("deltaGood")
        self.hero_delta_lbl.setFont(lk.font(11, bold=True))
        self.hero_delta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hero_delta_lbl.hide()
        hlay.addWidget(self.hero_delta_lbl)

        # Auto Flex / Roast Badges container
        self.flex_box = QWidget()
        self.flex_lay = QVBoxLayout(self.flex_box)
        self.flex_lay.setContentsMargins(0, px(2), 0, px(2))
        self.flex_lay.setSpacing(px(5))
        self.flex_box.hide()
        hlay.addWidget(self.flex_box)

        # Limiting Factor / System Balance callout
        weak_box = QFrame()
        weak_box.setObjectName("card")
        wlay = QVBoxLayout(weak_box)
        wlay.setContentsMargins(px(10), px(8), px(10), px(8))
        wlay.setSpacing(px(3))
        self.weak_hdr = QLabel("Limiting Factor: —")
        self.weak_hdr.setObjectName("warnText")
        self.weak_hdr.setWordWrap(True)
        self.weak_tip = QLabel("Run a benchmark to identify the lowest-scoring hardware channel.")
        self.weak_tip.setObjectName("small")
        self.weak_tip.setWordWrap(True)
        wlay.addWidget(self.weak_hdr)
        wlay.addWidget(self.weak_tip)
        hlay.addWidget(weak_box)

        hlay.addStretch(1)

        # Flex Card + 1-Click Opt-In Leaderboard Submit + Export JSON
        btns = QHBoxLayout()
        btns.setSpacing(px(8))
        self.copy_btn = QPushButton("Copy Flex Card")
        self.copy_btn.setObjectName("secondary")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_flex_card)
        self.save_btn = QPushButton("Save PNG…")
        self.save_btn.setObjectName("secondary")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save_flex_card)
        btns.addWidget(self.copy_btn, 1)
        btns.addWidget(self.save_btn)
        hlay.addLayout(btns)

        self.submit_btn = QPushButton("Submit to Leaderboard")
        self.submit_btn.setObjectName("primary")
        self.submit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit_btn.clicked.connect(self._open_submit_dialog)
        hlay.addWidget(self.submit_btn)

        self.share_url_lbl = QLabel("")
        self.share_url_lbl.setObjectName("small")
        self.share_url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.share_url_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.share_url_lbl.setOpenExternalLinks(True)
        self.share_url_lbl.setWordWrap(True)
        self.share_url_lbl.hide()
        hlay.addWidget(self.share_url_lbl)

        self.export_json_btn = QPushButton("Export Sanitized JSON…")
        self.export_json_btn.setObjectName("secondary")
        self.export_json_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_json_btn.clicked.connect(lambda: self._export_json_leaderboard())
        hlay.addWidget(self.export_json_btn)

        lay.addWidget(hero, 2)
        scroll.setWidget(body)
        return scroll

    def _build_history_page(self):
        lk = self.lk
        px = lk.px
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, px(4), 0, 0)
        lay.setSpacing(px(10))

        cmp_bar = QHBoxLayout()
        cmp_lbl = QLabel("Before / After Compare:")
        cmp_lbl.setObjectName("catTitle")
        self.base_cb = QComboBox()
        self.base_cb.currentIndexChanged.connect(self._refresh_compare)
        self.cmp_summary = QLabel("Need at least 2 runs to compare.")
        self.cmp_summary.setObjectName("dim")
        cmp_bar.addWidget(cmp_lbl)
        cmp_bar.addWidget(self.base_cb)
        cmp_bar.addWidget(self.cmp_summary, 1)
        lay.addLayout(cmp_bar)

        self.hist_table = QTableWidget(0, 8)
        self.hist_table.setHorizontalHeaderLabels([
            "Date", "Total Elo", "Tier", "CPU 1T", "CPU MT", "Memory", "GPU", "Storage",
        ])
        self.hist_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.hist_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.hist_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        lay.addWidget(self.hist_table, 1)

        foot = QHBoxLayout()
        self.hist_export_btn = QPushButton("Export Selected Card…")
        self.hist_export_btn.setObjectName("secondary")
        self.hist_export_btn.clicked.connect(self._export_selected_history)
        self.hist_clear_btn = QPushButton("Clear History")
        self.hist_clear_btn.setObjectName("secondary")
        self.hist_clear_btn.clicked.connect(self._clear_history)
        foot.addWidget(self.hist_export_btn)
        foot.addStretch(1)
        foot.addWidget(self.hist_clear_btn)
        lay.addLayout(foot)
        return page

    def _build_tiers_page(self):
        """Build 'Tiers & Guide' sidebar tab matching nfua_idx_v3_tiers_legend_page.png."""
        lk = self.lk
        px = lk.px
        scroll = QScrollArea()
        scroll.setObjectName("mainScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        page = QWidget()
        page.setObjectName("scrollContent")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, px(4), 0, 0)
        lay.setSpacing(px(12))

        title = QLabel("%s — Performance Tiers & Scoring Guide" % INDEX_VERSION)
        title.setObjectName("h1")
        title.setWordWrap(True)
        lay.addWidget(title)

        sub = QLabel("At-a-glance hardware ladder · +400 composite ELO ≈ 2× balanced system speed · Zero resets for future GPUs & CPUs")
        sub.setObjectName("dim")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        # Single unified horizontal 7-tier bar (identical clean style for all 7 tiers, no sub-captions)
        ladder_card = QFrame()
        ladder_card.setObjectName("card")
        l_lay = QHBoxLayout(ladder_card)
        l_lay.setContentsMargins(px(12), px(22), px(12), px(22))
        l_lay.setSpacing(px(4))

        self.tier_guide_items = []
        icon_sz = px(72)
        for idx, t_def in enumerate(scoring.TIER_DEFS):
            if idx > 0:
                chev = QLabel("›")
                chev.setObjectName("dim")
                chev.setFont(lk.font(14, bold=True))
                chev.setAlignment(Qt.AlignmentFlag.AlignCenter)
                l_lay.addWidget(chev, 0, Qt.AlignmentFlag.AlignVCenter)

            col = QVBoxLayout()
            col.setContentsMargins(px(2), 0, px(2), 0)
            col.setSpacing(px(8))
            col.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

            img_lbl = QLabel()
            img_lbl.setFixedSize(icon_sz, icon_sz)
            img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            img_lbl.setStyleSheet("background:transparent; border:none;")
            img_lbl.setPixmap(load_asset_pixmap(TIERS_DIR, t_def["icon"], icon_sz))
            col.addWidget(img_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

            name_lbl = QLabel(t_def["name"].upper())
            name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            name_lbl.setFont(lk.font(11, bold=True))
            col.addWidget(name_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

            pill_txt = "3,000+ ELO" if t_def["elo_max"] is None else t_def["range"]
            pill_lbl = QLabel(pill_txt)
            pill_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill_lbl.setFont(lk.font(10, bold=True))
            col.addWidget(pill_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

            self.tier_guide_items.append((name_lbl, pill_lbl, t_def))
            l_lay.addLayout(col, 1)

        lay.addWidget(ladder_card)

        # 3-bullet scoring footer
        footer_card = QFrame()
        footer_card.setObjectName("card")
        f_lay = QVBoxLayout(footer_card)
        f_lay.setContentsMargins(px(16), px(14), px(16), px(14))
        f_lay.setSpacing(px(10))

        bullets = (
            ("Logarithmic Elo Scale (Composite K ≈ 400):",
             "Every +400 composite ELO corresponds to ~2× balanced overall hardware speed; Compare mode computes per-channel % deltas directly from raw measured metrics (no flat-slope distortion)."),
            ("6 Hardware Channels & Bottlenecks:",
             "Weighted average across CPU Single, CPU Multi, Memory (RAM), GPU, Primary Storage (QD1 + QD32 4K IOPS + sequential), and Desktop & Media — exposes exact Elo drag."),
            ("World Percentile & Hardware Tags:",
             "Every run shows your global standing (Top X% in the world), real % deltas in Compare mode, and auto Flex Card badges (RAM Millionaire, Sold a Kidney, Zero Load Screens)."),
        )
        for head, body in bullets:
            row = QHBoxLayout()
            row.setSpacing(px(8))
            dot = QLabel("◆")
            dot.setStyleSheet("color:%s; font-size:%dpx;" % (look.C["accent"], px(11)))
            dot.setAlignment(Qt.AlignmentFlag.AlignTop)
            txt = QLabel("<b>%s</b> %s" % (head, body))
            txt.setWordWrap(True)
            txt.setTextFormat(Qt.TextFormat.RichText)
            txt.setFont(lk.font(12))
            row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(txt, 1)
            f_lay.addLayout(row)

        lay.addWidget(footer_card)
        lay.addStretch(1)

        self._style_tiers_guide()
        scroll.setWidget(page)
        return scroll

    def _style_tiers_guide(self):
        is_light = look.MODE["now"] == "light"
        px = self.lk.px
        for name_lbl, pill_lbl, t_def in getattr(self, "tier_guide_items", ()):
            c = QColor(t_def["color"])
            name_hex = t_def["color"] if is_light else t_def["highlight"]
            name_lbl.setStyleSheet("color:%s; font-size:%dpx; font-weight:bold;" % (name_hex, px(11)))
            pill_bg = "rgba(%d,%d,%d,%d)" % (c.red(), c.green(), c.blue(), 26 if is_light else 38)
            pill_fg = "#111827" if is_light else "#f8fafc"
            pill_lbl.setStyleSheet(
                "color:%s; background:%s; border:%dpx solid %s; border-radius:%dpx; "
                "padding:%dpx %dpx; font-size:%dpx; font-weight:bold;"
                % (pill_fg, pill_bg, max(1, px(1)), t_def["color"], px(10), px(3), px(9), px(10))
            )

    def _rebuild_flex_badges(self, tags, tier_info):
        while self.flex_lay.count():
            item = self.flex_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                sub = item.layout()
                while sub.count():
                    w = sub.takeAt(0).widget()
                    if w:
                        w.deleteLater()
        if not tags:
            self.flex_box.hide()
            return
        px = self.lk.px
        is_light = look.MODE["now"] == "light"
        accent = QColor(tier_info["color"])
        shown = [t for t in tags if isinstance(t, dict) and t.get("label")][:6]
        for i in range(0, len(shown), 2):
            row = QHBoxLayout()
            row.setSpacing(px(6))
            row.addStretch(1)
            for t in shown[i:i + 2]:
                lbl = QLabel(str(t["label"]))
                lbl.setFont(self.lk.font(10, bold=True))
                lbl.setToolTip(str(t.get("detail") or ""))
                tone = t.get("tone", "flex")
                if tone == "roast":
                    bc = QColor(look.C["warn"])
                elif tone == "warn":
                    bc = QColor(look.C["bad"])
                else:
                    bc = accent
                fg = "#111827" if is_light else "#e2e8f0"
                bg = "rgba(%d,%d,%d,%d)" % (bc.red(), bc.green(), bc.blue(), 28 if is_light else 42)
                lbl.setStyleSheet(
                    "color:%s; background:%s; border:%dpx solid rgba(%d,%d,%d,150); "
                    "border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:bold;"
                    % (fg, bg, max(1, px(1)), bc.red(), bc.green(), bc.blue(), px(9), px(2), px(8), px(10))
                )
                row.addWidget(lbl)
            row.addStretch(1)
            self.flex_lay.addLayout(row)
        self.flex_box.show()

    def _load_initial(self):
        specs = sysinfo.collect(mount_path=self.mount_cb.currentData())
        self.specs_lbl.setText("%s · %s · %s · 6 Distinct Hardware Channels" % (
            specs["cpu"], specs["gpu"], specs["ram"]))
        if self.current_result:
            delta = history.compare_latest()
            self._apply_result(self.current_result, delta)
        else:
            self.copy_btn.setEnabled(False)
            self.save_btn.setEnabled(False)
            self.submit_btn.setEnabled(False)
            self.export_json_btn.setEnabled(False)
        self._refresh_history()

    def _apply_result(self, res, delta=None):
        self.current_result = res
        specs = res.get("specs") or {}
        self.specs_lbl.setText("%s · %s · %s · %s · 6 Distinct Hardware Channels" % (
            specs.get("cpu", ""), specs.get("gpu", ""), specs.get("ram", ""), specs.get("storage", ""),
        ))

        warn_txt = res.get("load_warning")
        if warn_txt:
            self.load_warn_lbl.setText(str(warn_txt))
            self.load_warn_banner.show()
        else:
            self.load_warn_banner.hide()

        cats = res.get("categories") or {}
        d_cats = (delta or {}).get("categories") or {}
        for key in scoring.CATEGORY_ORDER:
            self.cat_cards[key].set_result(cats.get(key), d_cats.get(key))

        elo = int(res.get("total_elo") if res.get("total_elo") is not None else (res.get("total_points") or 0))
        tier = str(res.get("tier") or scoring.tier_for(elo))
        t_info = scoring.tier_info(tier)
        w_pct = int(res.get("world_percentile") if res.get("world_percentile") is not None else scoring.world_percentile(elo))

        emb_sz = self.lk.px(106)
        self.tier_emblem.setPixmap(load_asset_pixmap(TIERS_DIR, t_info["icon"], emb_sz))
        self.hero_elo_lbl.setText("{:,} ELO".format(elo) if elo > 0 else "—")

        is_light = look.MODE["now"] == "light"
        pill_fg = "#111827" if (tier == "Supercomputer" and not is_light) else "#ffffff"
        self.tier_pill.setText(tier.upper())
        self.tier_pill.setStyleSheet(
            "background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; "
            "font-size:%dpx; font-weight:bold;"
            % (t_info["color"], pill_fg, self.lk.px(12), self.lk.px(4), self.lk.px(14), self.lk.px(13))
        )

        w_color = t_info["color"] if is_light else t_info["highlight"]
        self.world_lbl.setText("Top %d%% in the world" % w_pct)
        self.world_lbl.setStyleSheet("color:%s; font-size:%dpx; font-weight:bold;" % (w_color, self.lk.px(13)))

        if delta and delta.get("delta_elo") not in (None, 0):
            d_elo = int(delta["delta_elo"])
            self.hero_delta_lbl.setText(delta.get("delta_text") or scoring.format_elo_delta(d_elo))
            self.hero_delta_lbl.setObjectName("deltaGood" if d_elo >= 0 else "deltaBad")
            self.hero_delta_lbl.style().unpolish(self.hero_delta_lbl)
            self.hero_delta_lbl.style().polish(self.hero_delta_lbl)
            self.hero_delta_lbl.show()
        else:
            self.hero_delta_lbl.hide()

        tags = res.get("flex_tags")
        if tags is None:
            tags = scoring.compute_flex_tags(cats, specs=specs)
        self._rebuild_flex_badges(tags, t_info)

        weak = res.get("weakest") or {}
        if weak.get("balanced") or (weak.get("key") is None and weak.get("label")):
            self.weak_hdr.setText("System Balance: Well Balanced")
        else:
            w_elo = int(weak.get("elo") if weak.get("elo") is not None else (weak.get("points") or 0))
            self.weak_hdr.setText("Limiting Factor: %s (%s ELO)" % (
                weak.get("label", "—"), "{:,}".format(w_elo)))
        self.weak_tip.setText(weak.get("tip") or "")

        self.copy_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.export_json_btn.setEnabled(True)

        can_sub, why_not = upload.can_submit(res)
        self.submit_btn.setEnabled(can_sub)
        self.submit_btn.setToolTip("" if can_sub else why_not)
        if res.get("quick"):
            self.submit_btn.setText("Submit (Full Run Only)")
        else:
            self.submit_btn.setText("Submit to Leaderboard")

        share_url = upload.sanitize_share_url(res.get("share_url"))
        if share_url:
            esc_url = html.escape(share_url, quote=True)
            self.share_url_lbl.setText('<a href="%s">%s</a>' % (esc_url, esc_url))
            self.share_url_lbl.show()
        else:
            self.share_url_lbl.setText("")
            self.share_url_lbl.hide()

    def start_benchmark(self, quick=False):
        if self.running:
            return
        self.running = True
        self._cancelled = False
        self.run_btn.setEnabled(False)
        self.quick_btn.setEnabled(False)
        self.prog_row.show()
        self.prog_bar.setValue(0)
        self.prog_lbl.setText("Starting benchmark...")
        mount_dir = self.mount_cb.currentData()

        def worker():
            try:
                def on_stage(idx, _tot, _key, label):
                    if not self._cancelled:
                        self.bridge.stage.emit(idx, _tot, _key, label)

                bg_pct = benchmarks.measure_background_cpu(quick=quick)
                mount_ok = benchmarks.resolve_mount_dir(mount_dir)
                raw = {}
                stages = (
                    ("cpu_single", "cpu-single", "CPU Single-Core"),
                    ("cpu_multi", "cpu-multi", "CPU Multi-Core"),
                    ("memory", "memory", "Memory (RAM)"),
                    ("storage", "storage", "Primary Storage"),
                )
                for idx, (key, c_mode, label) in enumerate(stages, 1):
                    if self._cancelled:
                        return
                    on_stage(idx, 6, key, label)
                    res = benchmarks.run_native_part(
                        c_mode, mount_ok, quick=quick, proc_holder=self._proc_holder
                    )
                    raw[key] = res[key]
                if not self._cancelled:
                    self.bridge.finished.emit({
                        "raw": raw, "quick": quick, "mount": mount_ok, "bg_pct": bg_pct,
                    })
            except Exception as e:
                if not self._cancelled:
                    self.bridge.failed.emit(str(e))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _on_stage(self, idx, total, _key, label):
        self.prog_bar.setRange(0, total)
        self.prog_bar.setValue(max(0, idx - 1))
        self.prog_lbl.setText("Running %d/%d: %s..." % (idx, total, label))

    def _on_finished(self, payload):
        if self._cancelled:
            return
        self.prog_bar.setValue(4)
        self.prog_lbl.setText("Running 5/6: GPU...")
        self._after(0, lambda: self._finish_step_3d(payload))

    def _finish_step_3d(self, payload):
        if self._cancelled:
            return
        try:
            payload["raw"]["graphics_3d"] = graphics.run_graphics_3d(quick=payload["quick"])
        except Exception as e:
            self._on_failed(str(e))
            return
        self.prog_bar.setValue(5)
        self.prog_lbl.setText("Running 6/6: Desktop & Media...")
        self._after(0, lambda: self._finish_step_media(payload))

    def _finish_step_media(self, payload):
        if self._cancelled:
            return
        try:
            raw = payload["raw"]
            quick = payload["quick"]
            mount_ok = payload["mount"]
            bg_pct = payload.get("bg_pct")
            raw["desktop_media"] = graphics.run_desktop_media(quick=quick)

            specs = sysinfo.collect(mount_path=mount_ok, gl_renderer=raw["graphics_3d"].get("renderer"))
            scored = scoring.evaluate(raw, specs=specs)
            full = {
                "index_version": INDEX_VERSION,
                "season": SEASON,
                "quick": bool(quick),
                "background_cpu_pct": bg_pct,
                "load_warning": benchmarks.load_warning_for(bg_pct),
                "build_hash": benchmarks.build_hash(),
                "compiler": benchmarks.compiler_version(),
                "specs": specs,
                **scored,
            }
            if safety.can_save_history(history.path()):
                saved = history.save_run(full)
                delta = history.compare_latest()
            else:
                saved = full
                delta = None
            self._apply_result(saved, delta)
            self._refresh_history()
            self.prog_bar.setValue(6)
            self.prog_lbl.setText("Completed!")
            self._after(1400, self.prog_row.hide)
        except Exception as e:
            self._on_failed(str(e))
            return
        finally:
            self.running = False
            self.run_btn.setEnabled(True)
            self.quick_btn.setEnabled(True)

    def _on_failed(self, msg):
        self.running = False
        self.run_btn.setEnabled(True)
        self.quick_btn.setEnabled(True)
        self.prog_row.hide()
        QMessageBox.warning(self, DISPLAY_NAME, "Benchmark failed:\n%s" % msg)

    def _active_delta(self):
        runs = history.load()
        if not self.current_result or len(runs) < 2:
            return None
        base_id = self.base_cb.currentData() if hasattr(self, "base_cb") else None
        if base_id and base_id != self.current_result.get("id"):
            base = history.find_run(base_id)
            if base:
                return history.compare_runs(self.current_result, base)
        return history.compare_latest()

    def _copy_flex_card(self):
        if not self.current_result:
            return
        img = card.render_image(self.current_result, delta=self._active_delta())
        QApplication.clipboard().setImage(img)
        self.copy_btn.setText("Copied ✓")
        self._after(1800, lambda: self.copy_btn.setText("Copy Flex Card"))

    def _save_flex_card(self):
        if not self.current_result:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save Flex Card PNG", "nfua-performance-card.png", "PNG Images (*.png)")
        if not out:
            return
        if not out.lower().endswith(".png"):
            out += ".png"
        try:
            card.save_png(self.current_result, out, delta=self._active_delta())
        except OSError as e:
            QMessageBox.warning(self, DISPLAY_NAME, "Could not save Flex Card:\n%s" % e)

    def _open_submit_dialog(self):
        if not self.current_result:
            return
        allowed, reason = upload.can_submit(self.current_result)
        if not allowed:
            QMessageBox.information(self, DISPLAY_NAME, reason)
            return
        dlg = LeaderboardSubmitDialog(self.current_result, self.lk, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.upload_response:
            resp = dlg.upload_response
            updated = dict(self.current_result)
            updated["world_percentile"] = resp["world_percentile"]
            updated["world_label"] = "Top %d%% in the world" % resp["world_percentile"]
            share_url = upload.sanitize_share_url(resp.get("share_url"))
            if share_url:
                updated["share_url"] = share_url
            self._apply_result(updated, self._active_delta())
            self._refresh_history()
            msg = "Submitted! Standing: Top %d%% in the world." % resp["world_percentile"]
            if share_url:
                msg += "\nShare URL: %s" % share_url
            box = QMessageBox(QMessageBox.Icon.Information, DISPLAY_NAME, msg, QMessageBox.StandardButton.Ok, self)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.exec()

    def _export_json_leaderboard(self, out_path=None):
        if not self.current_result:
            return None
        out = out_path or paths.test_env("NFUA_BENCH_EXPORT_JSON_PATH") or None
        if not out:
            desk = os.path.expanduser("~/Desktop")
            base_dir = desk if os.path.isdir(desk) else os.path.expanduser("~")
            default_name = os.path.join(base_dir, "nfua-bench-%s.json" % time.strftime("%Y-%m-%d"))
            out, _ = QFileDialog.getSaveFileName(
                self, "Export Sanitized Leaderboard JSON", default_name, "JSON Files (*.json)"
            )
        if not out:
            return None
        if not out.lower().endswith(".json"):
            out += ".json"
        try:
            saved_path = privacy.save_export_json(self.current_result, out)
        except OSError as e:
            QMessageBox.warning(self, DISPLAY_NAME, "Could not export JSON:\n%s" % e)
            return None
        self.export_json_btn.setText("Exported JSON ✓")
        self._after(1800, lambda: self.export_json_btn.setText("Export Sanitized JSON…"))
        return saved_path

    def _refresh_history(self):
        runs = list(reversed(history.load()))
        self.hist_table.setRowCount(len(runs))
        self.base_cb.blockSignals(True)
        self.base_cb.clear()
        ref_run = self.current_result or (runs[0] if runs else None)
        for r_idx, r in enumerate(runs):
            cats = r.get("categories") or {}
            tot = int(r.get("total_elo") if r.get("total_elo") is not None else (r.get("total_points") or 0))
            def _ce(k):
                row = cats.get(k) or {}
                return str(int(row.get("elo") if row.get("elo") is not None else (row.get("points") or 0)))
            mode_tag = "Quick" if r.get("quick") else "Full"
            vals = (
                "%s [%s]" % (r.get("iso_time", ""), mode_tag),
                "{:,} ELO".format(tot),
                str(r.get("tier") or ""),
                _ce("cpu_single"),
                _ce("cpu_multi"),
                _ce("memory"),
                _ce("graphics_3d"),
                _ce("storage"),
            )
            for c_idx, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                if c_idx > 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it.setData(Qt.ItemDataRole.UserRole, r.get("id"))
                self.hist_table.setItem(r_idx, c_idx, it)
            if r_idx > 0 and ref_run is not None and history.is_compatible(ref_run, r):
                self.base_cb.addItem("%s [%s] (%s ELO)" % (r.get("iso_time", ""), mode_tag, "{:,}".format(tot)), r.get("id"))
        self.base_cb.blockSignals(False)
        self._refresh_compare()

    def _refresh_compare(self):
        if not self.current_result or self.base_cb.count() == 0:
            if self.current_result and len(history.load()) >= 2:
                self.cmp_summary.setText("No compatible baseline run (Quick vs Full cannot be compared).")
            else:
                self.cmp_summary.setText("Need at least 2 runs to compare.")
            return
        delta = self._active_delta()
        if not delta:
            self.cmp_summary.setText("Select a compatible baseline run.")
            return
        msg = "vs baseline: %s" % delta["delta_text"]
        if delta.get("notes"):
            msg += " · Note: %s" % "; ".join(delta["notes"])
        self.cmp_summary.setText(msg)
        self._apply_result(self.current_result, delta)

    def _export_selected_history(self):
        rows = self.hist_table.selectionModel().selectedRows()
        if not rows:
            return
        it = self.hist_table.item(rows[0].row(), 0)
        rid = it.data(Qt.ItemDataRole.UserRole) if it else None
        run = history.find_run(rid) if rid else None
        if not run:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Export Flex Card PNG", "nfua-performance-card.png", "PNG Images (*.png)")
        if out:
            if not out.lower().endswith(".png"):
                out += ".png"
            try:
                card.save_png(run, out)
            except OSError as e:
                QMessageBox.warning(self, DISPLAY_NAME, "Could not save Flex Card:\n%s" % e)

    def _reset_overview(self):
        self.current_result = None
        self.load_warn_banner.hide()
        for cc in self.cat_cards.values():
            cc.reset()
        emb_sz = self.lk.px(106)
        self.tier_emblem.setPixmap(load_asset_pixmap(TIERS_DIR, "office-pc.png", emb_sz))
        self.hero_elo_lbl.setText("—")
        self.tier_pill.setText("READY")
        self.tier_pill.setStyleSheet("")
        self.world_lbl.setText("Run a benchmark for your %s score." % SEASON)
        self.world_lbl.setStyleSheet("")
        self.hero_delta_lbl.hide()
        self._rebuild_flex_badges([], scoring.tier_info("Office PC"))
        self.weak_hdr.setText("Limiting Factor: —")
        self.weak_tip.setText("Run a benchmark to identify the lowest-scoring hardware channel.")
        self.copy_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.submit_btn.setEnabled(False)
        self.submit_btn.setText("Submit to Leaderboard")
        self.share_url_lbl.hide()
        self.export_json_btn.setEnabled(False)

    def _clear_history(self):
        if not safety.can_save_history(history.path()):
            QMessageBox.information(self, DISPLAY_NAME, safety.AGENT_GATE)
            return
        history.clear()
        self._reset_overview()
        self._refresh_history()

    def refresh_theme(self):
        qa_icon_sz = self.lk.px(15)
        for b, cmd in getattr(self, "qa_buttons", ()):
            b.setIcon(_qa_icon(cmd, look.C["text_dim"], qa_icon_sz))
        self._style_tiers_guide()
        if self.current_result:
            self._apply_result(self.current_result, self._active_delta())
        else:
            for cc in self.cat_cards.values():
                cc._apply_channel_style(0)

    def _on_theme_changed(self):
        val = self.theme_cb.currentData()
        if safety.gate():
            return
        settings.save({"theme": val})
        self.mode_follow.set_pin(val)

    def _launch_tool(self, label, cmd, extra_args):
        why = safety.gate()
        if why:
            QMessageBox.information(self, DISPLAY_NAME, safety.dry_run_message(label, cmd))
            return
        local_exe = os.path.expanduser("~/.local/bin/" + cmd)
        exe = shutil.which(cmd) or (local_exe if os.path.isfile(local_exe) and os.access(local_exe, os.X_OK) else None)
        if not exe:
            QMessageBox.information(self, DISPLAY_NAME, "%s (%s) is not installed on this system." % (label, cmd))
            return
        subprocess.Popen([exe] + list(extra_args), env=scale.child_env(), start_new_session=True)


def main(quick_mode=False):
    scale.qt_scaling_off(APP)
    with widgets.plain_platform_theme():
        app = QApplication(sys.argv)
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setWindowIcon(app_icon())

    lk = look.Look(scale.app_scale(APP))
    app.setFont(lk.font(12))

    win_holder = {"win": None}

    def restyle(_c, mode):
        look.use(mode)
        app.setStyleSheet(lk.qss())
        if win_holder["win"] is not None:
            win_holder["win"].refresh_theme()
        for w in app.topLevelWidgets():
            w.update()

    mf = qmode.follow(
        app,
        restyle,
        which="apps",
        colours=look.table,
        pin=lambda: settings.load().get("theme", "follow"),
    )

    win = BenchWindow(app, lk, mf, quick_mode=quick_mode)
    win_holder["win"] = win

    def handle_socket(line, caller_pid=None):
        cmd = (line or "").strip()
        if cmd == "SHOW":
            widgets.raise_window(win)
            return "OK"
        if cmd == "QUIT":
            win.cancel_active()
            QTimer.singleShot(0, app.quit)
            return "OK"
        if cmd == "STATUS":
            st = {"running": True, "pid": os.getpid(), "visible": win.isVisible(),
                  "index_version": INDEX_VERSION, "season": SEASON}
            st.update(mf.status_fields(has_light=True))
            return json.dumps(st)
        reply = cli.serve_hook(
            cmd,
            settings.KEYS,
            settings=settings.load,
            apply=lambda k, v: _apply_remote_setting(k, v, mf, caller_pid),
            state=lambda: {"visible": win.isVisible(), "index_version": INDEX_VERSION, "season": SEASON},
        )
        return reply if reply is not None else "ERR unknown"

    srv = QtLineServer(SOCK, handle_socket, parent=app)
    srv.listen()
    app._sig_watch = wake_on_signals(app, lambda: (win.cancel_active(), app.quit()))

    default_w, default_h = lk.px(1160), lk.px(740)
    win.setMinimumSize(lk.px(1000), lk.px(640))
    qws.remember(win, APP, "main", default=(default_w, default_h))
    widgets.raise_window(win)
    if quick_mode:
        win._after(80, lambda: win.start_benchmark(quick=True))
    rc = app.exec()
    win.cancel_active()
    srv.close()
    return rc


def _apply_remote_setting(k, v, mf, caller_pid):
    why = safety.gate_pid(caller_pid)
    if why:
        raise ValueError(why)
    settings.save({k: v})
    if k == "theme":
        mf.set_pin(v)
    return v
