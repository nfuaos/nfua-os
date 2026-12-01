"""Main PyQt6 window for System Check (`nfua-syscheck`, M-55)."""
import json
import os
import signal
import sys
import tempfile
import threading

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nfua_common import instance, scale
from nfua_common.qt import accesskeys, crash, filedialog, svgpaint, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

from .. import (
    APP,
    CFG_APP,
    DISPLAY_NAME,
    audio_net,
    gpu_display,
    hw_audit,
    processes,
    safety,
    settings,
    shell_report,
    storage_mem,
    watchdog,
)
from . import look

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SVG_ICON = os.path.join(HERE, "assets", "nfua-syscheck.svg")
SOCK = instance.socket_path(APP)

TABS = (
    "Processes, GPU & Gaming",
    "Graphics, Display & Video",
    "Audio & Network",
    "Storage, Memory & Packages",
    "Shell Integrity & Export",
)

TAB_SLOTS = (
    "symbol.diagnostic",
    "symbol.monitor",
    "symbol.network",
    "symbol.backup",
    "symbol.shield",
)


class _SafeMnemonicStyle(accesskeys.Style):
    """Preserve literal '&' in labels/headers without mnemonic flags while keeping Alt underlines for buttons."""

    def drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role):
        mnemonic_mask = int(Qt.TextFlag.TextShowMnemonic) | int(Qt.TextFlag.TextHideMnemonic)
        if not (int(text_flags) & mnemonic_mask):
            return QProxyStyle.drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role)
        return super().drawItemText(painter, rect, text_flags, palette, enabled, text, *role)


def _nav_icon(slot, size, text_colour, selected_colour):
    ic = QIcon()
    for mode, col in ((QIcon.Mode.Normal, text_colour), (QIcon.Mode.Selected, selected_colour)):
        pm = qassets.slot_pixmap(slot, size, col, 1.0)
        if not pm.isNull():
            ic.addPixmap(pm, mode)
    return ic


def _plain_label(text="", obj_name=None, wrap=True):
    lbl = QLabel(text)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    if obj_name:
        lbl.setObjectName(obj_name)
    if wrap:
        lbl.setWordWrap(True)
    return lbl


class _FitTable(QTableWidget):
    """QTableWidget that distributes column widths proportionally inside its viewport with clean word-wrap."""

    def __init__(self, rows, cols, weights, lk, parent=None):
        super().__init__(rows, cols, parent)
        self._weights = list(weights)
        self._lk = lk
        self._fitting = False
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        hdr = self.horizontalHeader()
        hdr.setMinimumSectionSize(lk.px(44))
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setStretchLastSection(False)
        for col in range(cols):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)

    def fit_columns(self):
        if self._fitting:
            return
        vp_w = self.viewport().width()
        cols = self.columnCount()
        if vp_w <= 0 or cols <= 0 or len(self._weights) != cols:
            return
        self._fitting = True
        try:
            total = sum(self._weights) or cols
            used = 0
            for col in range(cols - 1):
                w = max(self.horizontalHeader().minimumSectionSize(), int(round(vp_w * self._weights[col] / total)))
                w = min(w, max(0, vp_w - used - (cols - 1 - col) * self.horizontalHeader().minimumSectionSize()))
                self.setColumnWidth(col, w)
                used += w
            self.setColumnWidth(cols - 1, max(self.horizontalHeader().minimumSectionSize(), vp_w - used))
            self.resizeRowsToContents()
        finally:
            self._fitting = False

    def showEvent(self, ev):
        super().showEvent(ev)
        self.fit_columns()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.fit_columns()


def svg_pixmap(size):
    if os.path.isfile(SVG_ICON):
        with open(SVG_ICON, "rb") as f:
            img = svgpaint.render(f.read(), size)
        if img is not None and not img.isNull():
            return QPixmap.fromImage(img)
        pm = QPixmap(SVG_ICON)
        if not pm.isNull():
            return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    return pm


def app_icon():
    ic = QIcon()
    for z in (16, 24, 32, 48, 64):
        pm = svg_pixmap(z)
        if not pm.isNull():
            ic.addPixmap(pm)
    return ic


def _wrap_scroll(w):
    sc = QScrollArea()
    sc.setObjectName("pageScroll")
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.Shape.NoFrame)
    sc.setWidget(w)
    return sc


def _make_card(lk):
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(lk.px(16), lk.px(14), lk.px(16), lk.px(14))
    lay.setSpacing(lk.px(8))
    return card, lay


def _fit_btn(btn, lk, obj_name=None):
    if obj_name:
        btn.setObjectName(obj_name)
    btn.setFont(lk.font())
    btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return btn


class WorkerBridge(QObject):
    ram_progress = pyqtSignal(int, int)
    ram_done = pyqtSignal(object)
    tab1_done = pyqtSignal(int, object, object)
    tab2_done = pyqtSignal(int, object)
    tab3_done = pyqtSignal(int, object)
    tab4_done = pyqtSignal(int, object)
    tab5_done = pyqtSignal(int, object)
    action_done = pyqtSignal(str, object)


class SystemCheckWindow(QMainWindow):
    def __init__(self, app, lk, mode_follow, initial_tab=0):
        super().__init__()
        self.app = app
        self.lk = lk
        self.mode_follow = mode_follow
        self.cfg = settings.load()
        self.data = {}
        self._closing = False
        self._tab_gen = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        self._scans_inflight = 0
        self._ram_cancel = False
        self._ram_running = False
        self.bridge = WorkerBridge(self)
        self.bridge.ram_progress.connect(self._on_ram_progress)
        self.bridge.ram_done.connect(self._on_ram_done)
        self.bridge.tab1_done.connect(self._on_tab1_done)
        self.bridge.tab2_done.connect(self._on_tab2_done)
        self.bridge.tab3_done.connect(self._on_tab3_done)
        self.bridge.tab4_done.connect(self._on_tab4_done)
        self.bridge.tab5_done.connect(self._on_tab5_done)
        self.bridge.action_done.connect(self._on_action_done)

        self.setWindowTitle(DISPLAY_NAME)
        self.setWindowIcon(app_icon())

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar
        sb = QWidget()
        sb.setObjectName("sidebar")
        sb.setFixedWidth(lk.px(256))
        sbl = QVBoxLayout(sb)
        sbl.setContentsMargins(lk.px(12), lk.px(16), lk.px(12), lk.px(14))
        sbl.setSpacing(lk.px(10))

        brand_row = QHBoxLayout()
        brand_row.setSpacing(lk.px(8))
        ico_lbl = QLabel()
        ico_lbl.setPixmap(svg_pixmap(lk.px(26)))
        brand_row.addWidget(ico_lbl)
        t_lbl = _plain_label(DISPLAY_NAME, "h2", wrap=False)
        brand_row.addWidget(t_lbl, 1)
        sbl.addLayout(brand_row)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setIconSize(QSize(lk.px(18), lk.px(18)))
        self.nav.setSpacing(lk.px(3))
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for title, slot in zip(TABS, TAB_SLOTS):
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, slot)
            item.setSizeHint(QSize(0, lk.px(40)))
            self.nav.addItem(item)
        self.nav.currentRowChanged.connect(self._on_tab_changed)
        self.restyle_icons()
        sbl.addWidget(self.nav, 1)

        self.scan_btn = _fit_btn(QPushButton("Run All Checks"), lk, "primary")
        self.scan_btn.clicked.connect(self.run_all_scans)
        self.scan_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sbl.addWidget(self.scan_btn)
        root.addWidget(sb)

        # Main stack + optional gate banner
        main_col = QVBoxLayout()
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(0)

        self.gate_banner = QFrame()
        self.gate_banner.setObjectName("gate")
        gl = QHBoxLayout(self.gate_banner)
        gl.setContentsMargins(lk.px(12), lk.px(8), lk.px(12), lk.px(8))
        self.gate_lbl = QLabel("")
        self.gate_lbl.setWordWrap(True)
        gl.addWidget(self.gate_lbl, 1)
        why_gate = safety.gate()
        if why_gate:
            self.gate_lbl.setText(why_gate)
            self.gate_banner.setVisible(True)
        else:
            self.gate_banner.setVisible(False)
        main_col.addWidget(self.gate_banner)

        self.stack = QStackedWidget()
        main_col.addWidget(self.stack, 1)
        root.addLayout(main_col, 1)

        self._build_tab1()
        self._build_tab2()
        self._build_tab3()
        self._build_tab4()
        self._build_tab5()

        self.nav.setCurrentRow(max(0, min(len(TABS) - 1, int(initial_tab))))
        QTimer.singleShot(0, self.run_all_scans)

    def restyle_icons(self):
        icon_px = self.lk.px(18)
        text_col = look.C.get("text", "#f0f3f7")
        sel_col = look.C.get("nav_sel_text", "#ffffff")
        for i in range(self.nav.count()):
            it = self.nav.item(i)
            slot = it.data(Qt.ItemDataRole.UserRole)
            if slot:
                it.setIcon(_nav_icon(slot, icon_px, text_col, sel_col))

    def changeEvent(self, ev):
        if ev.type() == QEvent.Type.StyleChange and hasattr(self, "nav"):
            self.restyle_icons()
        super().changeEvent(ev)

    def closeEvent(self, ev):
        self._closing = True
        super().closeEvent(ev)

    def is_scanning(self):
        return self._scans_inflight > 0

    def _on_tab_changed(self, idx):
        if 0 <= idx < self.stack.count():
            self.stack.setCurrentIndex(idx)

    # ---------------------------------------------------------------- Tab 1: Processes, GPU & Gaming
    def _build_tab1(self):
        lk = self.lk
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(lk.px(20), lk.px(16), lk.px(20), lk.px(16))
        v.setSpacing(lk.px(12))

        hdr = _plain_label("Processes, GPU & Gaming", "h1", wrap=False)
        v.addWidget(hdr)

        # Stuck / orphan processes card
        c1, l1 = _make_card(lk)
        top1 = QHBoxLayout()
        t1 = _plain_label("Invisible GPU Processes & Game Leftovers", "h2")
        top1.addWidget(t1, 1)
        self.btn_scan_procs = _fit_btn(QPushButton("Scan Processes"), lk, "secondary")
        self.btn_scan_procs.clicked.connect(self.refresh_tab1)
        top1.addWidget(self.btn_scan_procs)
        l1.addLayout(top1)

        self.proc_summary = _plain_label(
            "Click Scan Processes to inspect hidden GPU handles, Wine/Proton orphans, and wakeups.", "dim"
        )
        l1.addWidget(self.proc_summary)

        self.proc_table = _FitTable(0, 4, (24, 11, 16, 49), lk)
        self.proc_table.setHorizontalHeaderLabels(["Process", "PID", "Idle / CPU", "Reason"])
        self.proc_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.proc_table.setMinimumHeight(lk.px(140))
        l1.addWidget(self.proc_table)

        act1 = QHBoxLayout()
        self.btn_close_proc = _fit_btn(QPushButton("Close Cleanly (SIGTERM)"), lk, "danger")
        self.btn_close_proc.clicked.connect(self._close_selected_proc)
        act1.addWidget(self.btn_close_proc)
        self.btn_ignore_proc = _fit_btn(QPushButton("Ignore App"), lk, "secondary")
        self.btn_ignore_proc.clicked.connect(self._ignore_selected_proc)
        act1.addWidget(self.btn_ignore_proc)
        act1.addStretch(1)
        l1.addLayout(act1)
        v.addWidget(c1)

        # Gaming Hardware Path & Latency Audit card
        c2, l2 = _make_card(lk)
        t2 = _plain_label("Gaming Hardware Path & Latency Audit (Read-Only)", "h2")
        l2.addWidget(t2)
        self.hw_audit_table = _FitTable(0, 4, (20, 22, 29, 29), lk)
        self.hw_audit_table.setHorizontalHeaderLabels(["Device", "Bus / Path", "Status", "Advice"])
        self.hw_audit_table.setMinimumHeight(lk.px(170))
        l2.addWidget(self.hw_audit_table)
        v.addWidget(c2)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    # ---------------------------------------------------------------- Tab 2: Graphics, Display & Video
    def _build_tab2(self):
        lk = self.lk
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(lk.px(20), lk.px(16), lk.px(20), lk.px(16))
        v.setSpacing(lk.px(12))

        hdr = _plain_label("Graphics, Display & Video", "h1", wrap=False)
        v.addWidget(hdr)

        c1, l1 = _make_card(lk)
        top = QHBoxLayout()
        t1 = _plain_label("GPU Driver, Decode, Vulkan & Environment", "h2")
        top.addWidget(t1, 1)
        self.btn_scan_gpu = _fit_btn(QPushButton("Scan Graphics"), lk, "secondary")
        self.btn_scan_gpu.clicked.connect(self.refresh_tab2)
        top.addWidget(self.btn_scan_gpu)
        l1.addLayout(top)
        self.gpu_info_lbl = _plain_label("")
        l1.addWidget(self.gpu_info_lbl)
        v.addWidget(c1)

        # 2-tier VRAM Health
        c2, l2 = _make_card(lk)
        vrow = QHBoxLayout()
        t2 = _plain_label("2-Tier GPU VRAM Health & Memory Test", "h2")
        vrow.addWidget(t2, 1)
        self.btn_vram_test = _fit_btn(QPushButton("Run Quick VRAM Pattern Test"), lk, "primary")
        self.btn_vram_test.clicked.connect(self._run_vram_test)
        vrow.addWidget(self.btn_vram_test)
        l2.addLayout(vrow)
        self.vram_lbl = _plain_label("")
        l2.addWidget(self.vram_lbl)
        self.vram_test_lbl = _plain_label("On-demand pattern check has not been run yet.", "dim")
        l2.addWidget(self.vram_test_lbl)
        v.addWidget(c2)

        # Live Display Link, DSC & Cable Health Telemetry
        c3, l3 = _make_card(lk)
        t3 = _plain_label("Live Display Link, DSC & Cable Health Telemetry", "h2")
        l3.addWidget(t3)
        self.disp_table = _FitTable(0, 5, (22, 17, 18, 17, 26), lk)
        self.disp_table.setHorizontalHeaderLabels(["Output", "Mode", "Link Rate", "Compression", "Cable Health"])
        self.disp_table.setMinimumHeight(lk.px(120))
        l3.addWidget(self.disp_table)
        v.addWidget(c3)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    # ---------------------------------------------------------------- Tab 3: Audio & Network
    def _build_tab3(self):
        lk = self.lk
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(lk.px(20), lk.px(16), lk.px(20), lk.px(16))
        v.setSpacing(lk.px(12))

        hdr = _plain_label("Audio & Network", "h1", wrap=False)
        v.addWidget(hdr)

        ca, la = _make_card(lk)
        arow = QHBoxLayout()
        ta = _plain_label("Audio Stack (PipeWire, WirePlumber, Dummy Output, BT HFP)", "h2")
        arow.addWidget(ta, 1)
        self.btn_restart_audio = _fit_btn(QPushButton("Restart Audio Stack"), lk, "secondary")
        self.btn_restart_audio.clicked.connect(self._restart_audio)
        arow.addWidget(self.btn_restart_audio)
        la.addLayout(arow)
        self.audio_lbl = _plain_label("")
        la.addWidget(self.audio_lbl)
        v.addWidget(ca)

        cb, lb = _make_card(lk)
        tb = _plain_label("Bluetooth Controller (Firmware & USB Radio)", "h2")
        lb.addWidget(tb)
        self.bt_lbl = _plain_label("")
        lb.addWidget(self.bt_lbl)
        v.addWidget(cb)

        cn, ln = _make_card(lk)
        nrow = QHBoxLayout()
        tn = _plain_label("Network Troubleshooter (Link -> Router -> DNS -> Internet)", "h2")
        nrow.addWidget(tn, 1)
        self.btn_probe_net = _fit_btn(QPushButton("Test Internet Reachability"), lk, "secondary")
        self.btn_probe_net.clicked.connect(lambda: self.refresh_tab3(probe_internet=True))
        nrow.addWidget(self.btn_probe_net)
        self.btn_flush_dns = _fit_btn(QPushButton("Flush DNS Cache"), lk, "secondary")
        self.btn_flush_dns.clicked.connect(self._flush_dns)
        nrow.addWidget(self.btn_flush_dns)
        ln.addLayout(nrow)
        self.net_lbl = _plain_label("")
        ln.addWidget(self.net_lbl)
        v.addWidget(cn)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    # ---------------------------------------------------------------- Tab 4: Storage, Memory & Packages
    def _build_tab4(self):
        lk = self.lk
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(lk.px(20), lk.px(16), lk.px(20), lk.px(16))
        v.setSpacing(lk.px(12))

        hdr = _plain_label("Storage, Memory & Packages", "h1", wrap=False)
        v.addWidget(hdr)

        cs, ls = _make_card(lk)
        srow = QHBoxLayout()
        ts = _plain_label("Storage, TRIM, NTFS & Packages", "h2")
        srow.addWidget(ts, 1)
        self.btn_scan_storage = _fit_btn(QPushButton("Check SMART && Packages"), lk, "secondary")
        self.btn_scan_storage.clicked.connect(lambda: self.refresh_tab4(run_smart=True))
        srow.addWidget(self.btn_scan_storage)
        self.btn_repair_pkg = _fit_btn(QPushButton("Repair Packages"), lk, "secondary")
        self.btn_repair_pkg.clicked.connect(self._repair_packages)
        srow.addWidget(self.btn_repair_pkg)
        ls.addLayout(srow)
        self.storage_lbl = _plain_label("")
        ls.addWidget(self.storage_lbl)
        v.addWidget(cs)

        cm, lm = _make_card(lk)
        tm = _plain_label("3-Tier RAM Diagnostics", "h2")
        lm.addWidget(tm)
        self.ram_lbl = _plain_label("")
        lm.addWidget(self.ram_lbl)

        rbtns = QHBoxLayout()
        self.btn_ram_test = _fit_btn(QPushButton("Run Quick Live RAM Test"), lk, "primary")
        self.btn_ram_test.clicked.connect(self._start_ram_test)
        rbtns.addWidget(self.btn_ram_test)

        self.btn_ram_cancel = _fit_btn(QPushButton("Cancel"), lk, "secondary")
        self.btn_ram_cancel.setEnabled(False)
        self.btn_ram_cancel.clicked.connect(self._cancel_ram_test)
        rbtns.addWidget(self.btn_ram_cancel)

        self.btn_boot_memtest = _fit_btn(QPushButton("Boot Memory Test && Instructions"), lk, "danger")
        self.btn_boot_memtest.clicked.connect(self._trigger_boot_memtest)
        rbtns.addWidget(self.btn_boot_memtest)
        rbtns.addStretch(1)
        lm.addLayout(rbtns)

        self.ram_prog = QProgressBar()
        self.ram_prog.setRange(0, 5)
        self.ram_prog.setValue(0)
        self.ram_prog.setVisible(False)
        lm.addWidget(self.ram_prog)

        self.ram_test_lbl = _plain_label("Live RAM pattern test has not been run yet.", "dim")
        lm.addWidget(self.ram_test_lbl)
        v.addWidget(cm)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    # ---------------------------------------------------------------- Tab 5: Shell Integrity & Export
    def _build_tab5(self):
        lk = self.lk
        body = QWidget()
        body.setObjectName("pageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(lk.px(20), lk.px(16), lk.px(20), lk.px(16))
        v.setSpacing(lk.px(12))

        hdr = _plain_label("Shell Integrity & Support Export", "h1", wrap=False)
        v.addWidget(hdr)

        cd, ld = _make_card(lk)
        drow = QHBoxLayout()
        td = _plain_label("Shell Health (`nfua-shell --doctor`) & Failed Units", "h2")
        drow.addWidget(td, 1)
        self.btn_doctor = _fit_btn(QPushButton("Run Shell Doctor"), lk, "secondary")
        self.btn_doctor.clicked.connect(self.refresh_tab5)
        drow.addWidget(self.btn_doctor)
        self.btn_restart_svc = _fit_btn(QPushButton("Restart Failed Shell Service"), lk, "secondary")
        self.btn_restart_svc.clicked.connect(self._restart_failed_service)
        drow.addWidget(self.btn_restart_svc)
        ld.addLayout(drow)

        self.shell_lbl = _plain_label("")
        ld.addWidget(self.shell_lbl)
        self.doctor_log = QPlainTextEdit()
        self.doctor_log.setReadOnly(True)
        self.doctor_log.setMaximumHeight(lk.px(140))
        ld.addWidget(self.doctor_log)
        v.addWidget(cd)

        # Opt-in Background Watchdog card
        cw, lw = _make_card(lk)
        tw = _plain_label("Opt-In Background Watchdog (0 MB Idle RAM via Systemd Timer)", "h2")
        lw.addWidget(tw)
        self.chk_watchdog = QCheckBox("Enable background System Check timer (every 2-3 hours; skips fullscreen games)")
        self.chk_watchdog.setChecked(bool(self.cfg.get("watchdog_enabled", False)))
        self.chk_watchdog.toggled.connect(self._on_watchdog_toggled)
        lw.addWidget(self.chk_watchdog)

        wmode_row = QHBoxLayout()
        wmode_row.addWidget(_plain_label("Watchdog mode:", wrap=False))
        self.cmb_watchdog_mode = QComboBox()
        self.cmb_watchdog_mode.addItem("Notify in Action Center (default, safest)", "notify")
        self.cmb_watchdog_mode.addItem("Auto-close clearly stuck idle hidden GPU apps", "autoclose")
        idx = max(0, self.cmb_watchdog_mode.findData(self.cfg.get("watchdog_mode", "notify")))
        self.cmb_watchdog_mode.setCurrentIndex(idx)
        self.cmb_watchdog_mode.setMinimumWidth(self.cmb_watchdog_mode.sizeHint().width() + lk.px(12))
        self.cmb_watchdog_mode.currentIndexChanged.connect(self._on_watchdog_mode_changed)
        wmode_row.addWidget(self.cmb_watchdog_mode)
        wmode_row.addStretch(1)
        lw.addLayout(wmode_row)

        self.history_lbl = _plain_label("Recent watchdog/cleanup history: none yet.", "dim")
        lw.addWidget(self.history_lbl)
        v.addWidget(cw)

        # Privacy-Scrubbed Support Export card
        ce, le = _make_card(lk)
        erow = QHBoxLayout()
        te = _plain_label("Privacy-Scrubbed Support Report", "h2")
        erow.addWidget(te, 1)
        self.btn_copy_report = _fit_btn(QPushButton("Copy Support Report"), lk, "primary")
        self.btn_copy_report.clicked.connect(self._copy_support_report)
        erow.addWidget(self.btn_copy_report)
        self.btn_save_report = _fit_btn(QPushButton("Save Support Report (.txt)…"), lk, "secondary")
        self.btn_save_report.clicked.connect(self._save_support_report)
        erow.addWidget(self.btn_save_report)
        le.addLayout(erow)
        note_e = _plain_label(
            "Automatically removes username, home path, hostname, LAN/host IPs, MACs, serials, UUIDs, and tokens.",
            "dim",
        )
        le.addWidget(note_e)
        v.addWidget(ce)
        v.addStretch(1)
        self.stack.addWidget(_wrap_scroll(body))

    # ---------------------------------------------------------------- Refreshes (off the UI thread)
    def _begin_scan(self, tab_num, btn=None):
        self._tab_gen[tab_num] += 1
        gen = self._tab_gen[tab_num]
        self._scans_inflight += 1
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Scanning…")
        if btn is not None:
            btn.setEnabled(False)
        return gen

    def _end_scan(self, btn=None):
        self._scans_inflight = max(0, self._scans_inflight - 1)
        if btn is not None:
            btn.setEnabled(True)
        if self._scans_inflight == 0:
            self.scan_btn.setEnabled(True)
            self.scan_btn.setText("Run All Checks")

    def _launch_tab_worker(self, tab_num, btn, fn, emit_fn):
        gen = self._begin_scan(tab_num, btn)

        def worker():
            try:
                res = fn()
            except Exception as e:
                res = {"__scan_error": str(e)}
            if not self._closing:
                emit_fn(gen, res)

        threading.Thread(target=worker, daemon=True).start()

    def run_all_scans(self):
        self.refresh_tab1()
        self.refresh_tab2()
        self.refresh_tab3(probe_internet=False)
        self.refresh_tab4(run_smart=False)
        self.refresh_tab5()

    def refresh_tab1(self):
        self.proc_summary.setText("Scanning processes and gaming hardware…")
        self._launch_tab_worker(
            1,
            self.btn_scan_procs,
            lambda: (processes.scan(), hw_audit.scan()),
            lambda gen, res: self.bridge.tab1_done.emit(
                gen,
                None if isinstance(res, dict) and "__scan_error" in res else res[0],
                res if isinstance(res, dict) and "__scan_error" in res else res[1],
            ),
        )

    def _on_tab1_done(self, gen, proc, hw_aud):
        if self._closing:
            return
        self._end_scan(self.btn_scan_procs)
        if gen != self._tab_gen[1]:
            return
        if proc is None:
            err = (hw_aud or {}).get("__scan_error", "Scan failed.")
            self.proc_summary.setText("Scan failed: %s" % err)
            return
        self.data["processes"] = proc
        self.data["hw_audit"] = hw_aud

        items = proc["stuck_gpu"] + proc["orphans"]
        self.proc_table.setRowCount(len(items))
        for i, it in enumerate(items):
            r0 = QTableWidgetItem(it["name"])
            r0.setData(Qt.ItemDataRole.UserRole, it)
            self.proc_table.setItem(i, 0, r0)
            self.proc_table.setItem(i, 1, QTableWidgetItem(str(it["pid"])))
            self.proc_table.setItem(i, 2, QTableWidgetItem("%dm / %.1f%%" % (it["idle_min"], it["cpu_pct"])))
            self.proc_table.setItem(i, 3, QTableWidgetItem("; ".join(it["reasons"])))
        self.proc_table.fit_columns()

        parts = [
            "%d stuck hidden GPU process(es)" % len(proc["stuck_gpu"]),
            "%d orphaned Wine/Proton helper(s)" % len(proc["orphans"]),
        ]
        if proc["is_laptop"]:
            parts.append("%d high-wakeup process(es)" % len(proc["high_wakeup"]))
        if proc["ignore_list"]:
            parts.append("ignored: %s" % ", ".join(proc["ignore_list"]))
        self.proc_summary.setText(" · ".join(parts))

        hw_rows = []
        for u in hw_aud["usb_peripherals"]:
            hw_rows.append((u["name"], u["controller_label"], ", ".join(u["issues"]) or "Clean", u["advice"]))
        for p in hw_aud["pcie_devices"]:
            hw_rows.append(("%s (%s)" % (p["type"], p["driver"]), p["bdf"], p["note"], p["advice"] or "Healthy link"))
        self.hw_audit_table.setRowCount(len(hw_rows))
        for i, (d, b, s, a) in enumerate(hw_rows):
            self.hw_audit_table.setItem(i, 0, QTableWidgetItem(d))
            self.hw_audit_table.setItem(i, 1, QTableWidgetItem(b))
            self.hw_audit_table.setItem(i, 2, QTableWidgetItem(s))
            self.hw_audit_table.setItem(i, 3, QTableWidgetItem(a))
        self.hw_audit_table.fit_columns()

    def refresh_tab2(self):
        if not self.gpu_info_lbl.text():
            self.gpu_info_lbl.setText("Scanning graphics, display links, and VRAM health…")
        self._launch_tab_worker(
            2,
            self.btn_scan_gpu,
            lambda: gpu_display.scan(include_display_links=True),
            self.bridge.tab2_done.emit,
        )

    def _on_tab2_done(self, gen, gd):
        if self._closing:
            return
        self._end_scan(self.btn_scan_gpu)
        if gen != self._tab_gen[2]:
            return
        if "__scan_error" in gd:
            self.gpu_info_lbl.setText("Graphics scan failed: %s" % gd["__scan_error"])
            return
        self.data["gpu_display"] = gd
        card_names = ", ".join("%s (%s)" % (c["name"], c["driver"] or "none") for c in gd["cards"]) or "None"
        lines = [
            "Cards: %s | Driver family: %s | Hybrid dual-GPU: %s" % (
                card_names, gd["driver_family"], "Yes" if gd["hybrid_dual_gpu"] else "No"
            ),
            "VA-API: %s | NVDEC: %s | %s" % (
                "Ready" if gd["vaapi_ready"] else "No",
                "Ready" if gd["nvdec_ready"] else "No",
                gd["av1_status"],
            ),
            "Vulkan ICDs: %d | 32-bit multiarch libs: %s | Controller udev rules: %s | Compositor: %s | Scale: %sx" % (
                len(gd["vulkan_icds"]),
                "Present" if gd["has_32bit_libs"] else "Missing",
                "Present" if gd["controller_udev_rules"] else "Missing",
                "ON" if gd["compositor_on"] else ("OFF" if gd["compositor_on"] is False else "Unknown"),
                gd["shell_scale"],
            ),
        ]
        if gd["issues"]:
            lines.append("Issues: " + "; ".join(gd["issues"]))
        self.gpu_info_lbl.setText("\n".join(lines))

        vram = gd["vram"]
        vlines = []
        for vc in vram["cards"]:
            if vc.get("state") and vc["state"] != "awake":
                vlines.append("%s: %s" % (vc["name"], vc["state"]))
            else:
                tot = "%d MB" % vc["vram_total_mb"] if vc["vram_total_mb"] is not None else "Unknown"
                usd = "%d MB" % vc["vram_used_mb"] if vc["vram_used_mb"] is not None else "?"
                vlines.append("%s: VRAM %s used / %s total (RAS UE=%s CE=%s)" % (
                    vc["name"], usd, tot, vc["ras_ue"] if vc["ras_ue"] is not None else "n/a",
                    vc["ras_ce"] if vc["ras_ce"] is not None else "n/a",
                ))
        if vram["errors"]:
            vlines.append("Kernel/VRAM Errors: " + " | ".join(vram["errors"]))
        else:
            vlines.append("Tier 1 kernel/DRM VRAM scan: No Xid, RAS, or GPU hang errors detected.")
        self.vram_lbl.setText("\n".join(vlines))

        conns = (gd.get("display_links") or {}).get("connectors", [])
        self.disp_table.setRowCount(len(conns))
        for i, c in enumerate(conns):
            self.disp_table.setItem(i, 0, QTableWidgetItem("%s (%s)" % (c["connector"], c["monitor"])))
            self.disp_table.setItem(i, 1, QTableWidgetItem(c["mode"]))
            self.disp_table.setItem(i, 2, QTableWidgetItem(c["link"]))
            self.disp_table.setItem(i, 3, QTableWidgetItem(c["dsc_state"]))
            self.disp_table.setItem(i, 4, QTableWidgetItem(c["cable_health"]))
        self.disp_table.fit_columns()

    def refresh_tab3(self, probe_internet=False):
        if probe_internet:
            self.net_lbl.setText("Testing link, gateway, DNS, and internet reachability…")
        elif not self.audio_lbl.text():
            self.audio_lbl.setText("Scanning audio stack…")
            self.net_lbl.setText("Scanning network configuration…")
        self._launch_tab_worker(
            3,
            self.btn_probe_net,
            lambda: audio_net.scan(probe_internet=probe_internet),
            self.bridge.tab3_done.emit,
        )

    def _on_tab3_done(self, gen, an):
        if self._closing:
            return
        self._end_scan(self.btn_probe_net)
        if gen != self._tab_gen[3]:
            return
        if "__scan_error" in an:
            self.net_lbl.setText("Audio/network scan failed: %s" % an["__scan_error"])
            return
        self.data["audio_net"] = an
        aud = an["audio"]
        alines = [
            "Default sink: %s | Dummy Output: %s" % (aud["default_sink"], "YES (Problem)" if aud["dummy_output"] else "No"),
            "Services: " + (", ".join("%s=%s" % kv for kv in aud["services"].items()) or "none checked"),
        ]
        if aud["issues"]:
            alines.append("Issues: " + " ".join(aud["issues"]))
        self.audio_lbl.setText("\n".join(alines))

        bt = an.get("bluetooth") or {}
        if bt.get("ok", True):
            blines = ["Bluetooth controller: OK (no firmware download lockup detected)"]
        else:
            blines = ["Bluetooth controller: Firmware download lockup (-19) detected"]
            if bt.get("issues"):
                blines.append("Issues: " + " ".join(bt["issues"]))
            if bt.get("tip"):
                blines.append("Recovery tip: " + bt["tip"])
        self.bt_lbl.setText("\n".join(blines))

        net = an["network"]
        nlines = [
            "1. Link: %s (%d interface(s))" % ("OK" if net["link_ok"] else "DOWN", len(net["interfaces"])),
            "2. Router/Gateway: %s (%s)" % ("OK" if net["router_ok"] else "Missing", net["gateway_iface"] or "none"),
            "3. DNS: %s (%d server(s))%s" % (
                "OK" if net["dns_ok"] else "Missing",
                len(net["nameservers"]),
                " [Stuck VPN DNS detected!]" if net["stuck_vpn_dns"] else "",
            ),
            "4. Internet: %s" % net["internet_status"],
        ]
        if net["issues"]:
            nlines.append("Issues: " + " ".join(net["issues"]))
        self.net_lbl.setText("\n".join(nlines))

    def refresh_tab4(self, run_smart=False):
        if run_smart or not self.storage_lbl.text():
            self.storage_lbl.setText("Scanning storage, SMART, and package health…")
        self._launch_tab_worker(
            4,
            self.btn_scan_storage,
            lambda: storage_mem.scan(run_smart=run_smart),
            self.bridge.tab4_done.emit,
        )

    def _on_tab4_done(self, gen, sm):
        if self._closing:
            return
        self._end_scan(self.btn_scan_storage)
        if gen != self._tab_gen[4]:
            return
        if "__scan_error" in sm:
            self.storage_lbl.setText("Storage/memory scan failed: %s" % sm["__scan_error"])
            return
        self.data["storage_mem"] = sm
        st = sm["storage"]
        pkg = sm["packages"]
        slines = []
        if st["root"]:
            slines.append("Root (/): %.2f GB free (%.1f%% used)" % (st["root"]["free_gb"], st["root"]["used_pct"]))
        if st["efi"]:
            slines.append("EFI (/boot/efi): %d MB free (%.1f%% used)" % (st["efi"]["free_mb"], st["efi"]["used_pct"]))
        slines.append("SSD TRIM timer: %s | NVMe devices: %d | Read-only NTFS mounts: %d" % (
            st["trim_timer"], len(st["nvme"]), len(st["ntfs_ro"]),
        ))
        if st["smart"]:
            slines.append("SMART: " + ", ".join("%s (%s, wear %s)" % (
                x["device"], "OK" if x["healthy"] else "WARN", x["wear"]
            ) for x in st["smart"]))
        slines.append("Packages (dpkg --audit / apt check): %s" % ("OK" if pkg["ok"] else "Needs Repair"))
        if st["issues"] or pkg["issues"]:
            slines.append("Notes: " + " ".join(st["issues"] + pkg["issues"]))
        self.storage_lbl.setText("\n".join(slines))

        ram = sm["ram"]
        dmi = ram["dmi"]
        avail = "%d MB" % ram["available_mb"] if ram.get("available_mb") is not None else "Unknown"
        rlines = [
            "Total RAM: %d MB | Available: %s | Channel mode: %s" % (
                ram["total_mb"], avail, dmi.get("channel_mode"),
            ),
            "Tier 1 Health: EDAC CE=%d UE=%d | OOM kills=%d | MCE logs=%d | Boot memtest86+: %s" % (
                ram["edac_ce"], ram["edac_ue"], ram["oom_kills"], len(ram["mce_errors"]),
                ram["memtest_entry"] or "Not installed",
            ),
        ]
        if ram["issues"]:
            rlines.append("Warnings: " + " ".join(ram["issues"]))
        self.ram_lbl.setText("\n".join(rlines))

    def refresh_tab5(self):
        if not self.shell_lbl.text():
            self.shell_lbl.setText("Running shell integrity checks…")
        self._launch_tab_worker(
            5,
            self.btn_doctor,
            shell_report.scan,
            self.bridge.tab5_done.emit,
        )

    def _on_tab5_done(self, gen, sh):
        if self._closing:
            return
        self._end_scan(self.btn_doctor)
        if gen != self._tab_gen[5]:
            return
        if "__scan_error" in sh:
            self.shell_lbl.setText("Shell check failed: %s" % sh["__scan_error"])
            return
        self.data["shell"] = sh
        doc = sh["doctor"]
        fu = sh["failed_units"]
        stopped = doc.get("stopped_residents") or []
        lines = [
            "nfua-shell --doctor: %s" % doc["summary"],
            "Failed systemd units: user=%s | system=%s" % (fu["user"] or "none", fu["system"] or "none"),
            "Stopped shell residents: %s" % (", ".join(stopped) if stopped else "none"),
            "Recent crash logs (~/.cache/nfua/*/crash.log): %d app(s)" % len(sh["crashes"]),
        ]
        self.shell_lbl.setText("\n".join(lines))
        self.doctor_log.setPlainText("\n".join(doc.get("lines") or [doc.get("summary", "")]))

        hist = settings.load_history(limit=5)
        if hist:
            hlines = ["%s — %s (%s)" % (h.get("time", "?"), h.get("action", "?"), h.get("app") or h.get("found", ""))
                      for h in reversed(hist)]
            self.history_lbl.setText("Recent watchdog/cleanup history:\n" + "\n".join(hlines))
        else:
            self.history_lbl.setText("Recent watchdog/cleanup history: none yet.")

    # ---------------------------------------------------------------- Actions
    def _selected_proc(self):
        row = self.proc_table.currentRow()
        if row < 0:
            return None
        it = self.proc_table.item(row, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _close_selected_proc(self):
        item = self._selected_proc()
        if not item:
            QMessageBox.information(self, DISPLAY_NAME, "Select a flagged process row first.")
            return
        why = safety.gate()
        if why:
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        ans = QMessageBox.question(
            self, DISPLAY_NAME,
            "Send a clean shutdown signal (SIGTERM) to %s (PID %s)?" % (item["name"], item["pid"]),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = processes.close_cleanly(item["pid"])
        QMessageBox.information(self, DISPLAY_NAME, res["message"])
        self.refresh_tab1()

    def _ignore_selected_proc(self):
        item = self._selected_proc()
        if not item:
            QMessageBox.information(self, DISPLAY_NAME, "Select a flagged process row first.")
            return
        try:
            settings.add_ignore(item["key"])
        except PermissionError as e:
            QMessageBox.warning(self, DISPLAY_NAME, str(e))
            return
        self.refresh_tab1()

    def _run_vram_test(self):
        res = gpu_display.run_quick_vram_test()
        if not res["ran"]:
            self.vram_test_lbl.setText(res["skipped_reason"])
        elif res["ok"]:
            self.vram_test_lbl.setText(
                "PASSED (%s): tested %d MB VRAM buffer patterns with 0 errors." % (
                    res.get("renderer", "GPU"), res.get("tested_mb", 0),
                )
            )
        else:
            self.vram_test_lbl.setText(
                "FAILED (%s): %d mismatch(es) detected during VRAM pattern test!" % (
                    res.get("renderer", "GPU"), res.get("mismatches", 0),
                )
            )

    def _run_async_action(self, kind, fn, buttons=()):
        for b in buttons:
            b.setEnabled(False)

        def worker():
            try:
                res = fn()
            except Exception as e:
                res = {"ok": False, "message": str(e)}
            if not self._closing:
                self.bridge.action_done.emit(kind, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_action_done(self, kind, res):
        if self._closing:
            return
        for b in (self.btn_restart_audio, self.btn_flush_dns, self.btn_restart_svc):
            b.setEnabled(True)
        QMessageBox.information(self, DISPLAY_NAME, res.get("message", "Done."))
        if kind in ("restart_audio", "flush_dns"):
            self.refresh_tab3()
        elif kind == "restart_shell":
            self.refresh_tab5()

    def _restart_audio(self):
        why = safety.gate()
        if why:
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        ans = QMessageBox.question(
            self, DISPLAY_NAME,
            "Restart PipeWire and WirePlumber now? Active audio/calls may pause briefly.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._run_async_action("restart_audio", audio_net.restart_audio_stack, (self.btn_restart_audio,))

    def _flush_dns(self):
        why = safety.gate()
        if why:
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        self._run_async_action("flush_dns", audio_net.flush_dns, (self.btn_flush_dns,))

    def _repair_packages(self):
        why = safety.gate(root=True)
        if why:
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        res = storage_mem.repair_packages()
        QMessageBox.information(self, DISPLAY_NAME, res["message"])

    def _start_ram_test(self):
        if self._ram_running:
            return
        self._ram_running = True
        self._ram_cancel = False
        self.btn_ram_test.setEnabled(False)
        self.btn_ram_cancel.setEnabled(True)
        self.ram_prog.setVisible(True)
        self.ram_prog.setValue(0)
        self.ram_test_lbl.setText("Running live RAM pattern test (preserving OS headroom)…")

        def worker():
            res = storage_mem.run_quick_ram_test(
                target_mb=32,
                progress_cb=lambda cur, tot: self.bridge.ram_progress.emit(cur, tot),
                cancel_flag=lambda: self._ram_cancel,
            )
            self.bridge.ram_done.emit(res)

        threading.Thread(target=worker, daemon=True).start()

    def _cancel_ram_test(self):
        self._ram_cancel = True

    def _on_ram_progress(self, cur, tot):
        self.ram_prog.setMaximum(max(1, tot))
        self.ram_prog.setValue(cur)

    def _on_ram_done(self, res):
        self._ram_running = False
        self.btn_ram_test.setEnabled(True)
        self.btn_ram_cancel.setEnabled(False)
        self.ram_test_lbl.setText(res.get("message", "Done."))

    def _trigger_boot_memtest(self):
        why = safety.gate(root=True)
        if why:
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        res = storage_mem.trigger_boot_memtest(reboot_now=True)
        QMessageBox.information(self, DISPLAY_NAME, res["message"])

    def _restart_failed_service(self):
        why = safety.gate()
        if why:
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        sh = self.data.get("shell") or {}
        fu = sh.get("failed_units") or {}
        user_failed = fu.get("user") or []
        doc = sh.get("doctor") or {}
        stopped_residents = doc.get("stopped_residents") or []
        if user_failed:
            target = user_failed[0]
            prompt = "Restart failed user unit '%s'?" % target
        elif stopped_residents:
            target = stopped_residents[0]
            prompt = "Restart stopped shell service '%s'?" % target
        else:
            QMessageBox.information(
                self, DISPLAY_NAME,
                "No failed user systemd units or stopped shell services detected.",
            )
            return
        ans = QMessageBox.question(
            self, DISPLAY_NAME,
            prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._run_async_action(
                "restart_shell",
                lambda t=target: shell_report.restart_shell_service(t),
                (self.btn_restart_svc,),
            )

    def _on_watchdog_toggled(self, checked):
        why = safety.gate()
        if why:
            self.chk_watchdog.blockSignals(True)
            self.chk_watchdog.setChecked(not checked)
            self.chk_watchdog.blockSignals(False)
            QMessageBox.warning(self, DISPLAY_NAME, why)
            return
        res = watchdog.set_timer_enabled(bool(checked), hours=self.cfg.get("watchdog_hours", 2))
        if not res.get("ok"):
            self.chk_watchdog.blockSignals(True)
            self.chk_watchdog.setChecked(not checked)
            self.chk_watchdog.blockSignals(False)
            QMessageBox.warning(self, DISPLAY_NAME, res.get("message", "Failed."))
        else:
            self.cfg["watchdog_enabled"] = bool(checked)

    def _on_watchdog_mode_changed(self):
        mode_val = self.cmb_watchdog_mode.currentData()
        try:
            settings.save({"watchdog_mode": mode_val})
            self.cfg["watchdog_mode"] = mode_val
        except PermissionError as e:
            QMessageBox.warning(self, DISPLAY_NAME, str(e))

    def _copy_support_report(self):
        if not self.data:
            if not self.is_scanning():
                self.run_all_scans()
            QMessageBox.information(self, DISPLAY_NAME, "Diagnostics are scanning; please try again in a moment.")
            return
        text = shell_report.build_support_report(self.data)
        QApplication.clipboard().setText(text)
        QMessageBox.information(self, DISPLAY_NAME, "Privacy-scrubbed Support Report copied to clipboard.")

    def _save_support_report(self):
        if not self.data:
            if not self.is_scanning():
                self.run_all_scans()
            QMessageBox.information(self, DISPLAY_NAME, "Diagnostics are scanning; please try again in a moment.")
            return
        text = shell_report.build_support_report(self.data)
        out_path = filedialog.save(
            self,
            "Save Support Report",
            name="nfua-syscheck-report.txt",
            filters="Text files (*.txt);;All files (*)",
        )
        if not out_path:
            return
        parent = os.path.dirname(os.path.abspath(out_path)) or "."
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(prefix=".syscheck-report-", dir=parent)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp_path, out_path)
        except OSError as e:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            QMessageBox.warning(self, DISPLAY_NAME, "Could not save Support Report: %s" % e)
            return
        QMessageBox.information(self, DISPLAY_NAME, "Saved Support Report to %s" % out_path)


def build(scale_factor=None, initial_tab=0):
    app = QApplication.instance()
    if app is None:
        scale.qt_scaling_off(APP)
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        cur = accesskeys._unwrap_stylesheet_style(app.style())
        base = cur if cur is not None else (app.style().name() or "Fusion")
        accesskeys.install(app, style=_SafeMnemonicStyle(base))
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    dpr = max(1.0, float(app.devicePixelRatio() or 1.0))
    lk = look.Look(s, dpr=dpr)
    app.setFont(lk.font())

    def restyle(_c, m):
        look.use(m)
        app.setStyleSheet(lk.qss())

    app._sc_follow = qmode.follow(app, restyle, which="apps", colours=look.table)
    app.setWindowIcon(app_icon())
    win = SystemCheckWindow(app, lk, app._sc_follow, initial_tab=initial_tab)
    win.saver = qws.remember(win, "nfua/" + CFG_APP, "main", default=(lk.px(980), lk.px(660)))
    return app, win


def main(initial_tab=0):
    scale.qt_scaling_off(APP)
    if instance.ask(SOCK, "SHOW"):
        return 0
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW", wait=8) else 1
    app, win = build(initial_tab=initial_tab)

    def command(line, _pid):
        if line == "SHOW":
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return "OK"
        if line == "STATUS":
            return json.dumps({"visible": win.isVisible(), "tab": win.nav.currentRow()})
        if line == "QUIT":
            return "OK", app.quit
        return None

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.show()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: QTimer.singleShot(0, app.quit))
    rc = app.exec()
    os._exit(rc)
