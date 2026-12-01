#!/usr/bin/env python3
"""Hidden-screen PyQt6 UI test for nfua-syscheck (5 tabs, dark & light mode, clipcheck, RAM/VRAM tests, Support Export)."""
import os
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_syscheck import wire  # noqa: E402,F401
from nfua_syscheck import APP, settings  # noqa: E402
from nfua_common import scale  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
from nfua_common.testing import clipcheck, qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

mode_arg = sys.argv[1] if len(sys.argv) > 1 else "dark"
t = Checks("gui %s" % mode_arg)

# Isolate GUI test completely from real /sys, /proc, journalctl, and nfua-shell --doctor
_sr_tmp = tempfile.TemporaryDirectory(prefix="nfua-sc-gui-sysroot-")
_sr = _sr_tmp.name
for _rel, _txt in (
    ("/proc/uptime", "3600.0 0.0\n"),
    ("/proc/vmstat", "oom_kill 0\n"),
    ("/proc/meminfo", "MemTotal:       16384000 kB\nMemAvailable:    8192000 kB\n"),
    ("/proc/net/route", "Iface\tDestination\tGateway\tFlags\neth0\t00000000\t010200C0\t0003\n"),
    ("/etc/resolv.conf", "nameserver 192.0.2.53\n"),
    ("/sys/class/net/eth0/operstate", "up\n"),
    ("/run/user/1000/syscheck_audio_sink", "alsa_output.pci-0000_00_1f.3.analog-stereo\n"),
):
    _p = os.path.join(_sr, _rel.lstrip("/"))
    os.makedirs(os.path.dirname(_p), exist_ok=True)
    with open(_p, "w") as _f:
        _f.write(_txt)
os.environ["NFUA_SYSROOT"] = _sr

scale.qt_scaling_off(APP)
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QTableWidgetItem  # noqa: E402
from nfua_syscheck.ui import app as ui_app  # noqa: E402
from nfua_syscheck.ui import look  # noqa: E402

with widgets.plain_platform_theme():
    qa = QApplication([APP])

lk = look.Look(scale.app_scale(APP))
qa.setFont(lk.font())


def restyle(_c, m):
    look.use(m)
    qa.setStyleSheet(lk.qss())


mf = qmode.follow(qa, restyle, which="apps", colours=look.table, pin=mode_arg)
win = ui_app.SystemCheckWindow(qa, lk, mf)
win.resize(lk.px(980), lk.px(660))
win.show()
QApplication.processEvents()

# P2-04: run_all_scans returns immediately (non-blocking) and completes all 5 tabs on worker threads
t0_scan = time.monotonic()
win.run_all_scans()
scan_call_dt = time.monotonic() - t0_scan
t.ok(scan_call_dt < 0.25, "P2-04: run_all_scans does not block the Qt main thread", scan_call_dt)
scan_deadline = 0
while win.is_scanning() and scan_deadline < 200:
    QApplication.processEvents()
    time.sleep(0.05)
    scan_deadline += 1
QApplication.processEvents()
t.ok(not win.is_scanning(), "P2-04: background scans complete cleanly")
t.ok({"processes", "hw_audit", "gpu_display", "audio_net", "storage_mem", "shell"} <= set(win.data),
     "P2-04: all 5 diagnostic tabs populated win.data asynchronously", sorted(win.data))

t.ok(win.isVisible(), "SystemCheckWindow visible")
t.eq(win.nav.count(), 5, "5 diagnostic tabs listed")
t.ok(not win.chk_watchdog.isChecked(), "background watchdog checkbox is OFF by default")

# M-192: Sidebar row heights >= 38px (logical), crisp category icons, no horizontal overflow
row_hs = [win.nav.visualItemRect(win.nav.item(i)).height() for i in range(win.nav.count())]
t.ok(all(h >= win.lk.px(38) for h in row_hs),
     "M-192: sidebar row heights >= 38 logical px", (row_hs, win.lk.px(38)))
t.ok(all(not win.nav.item(i).icon().isNull() for i in range(win.nav.count())),
     "M-192: every sidebar category has a crisp non-null icon")
t.eq(win.nav.horizontalScrollBar().maximum(), 0, "M-192: sidebar has zero horizontal overflow")

# M-192: Headings preserve '&' cleanly (PlainText on labels, escaped '&&' on buttons)
h1_labels = [lbl for lbl in win.findChildren(QLabel) if lbl.objectName() == "h1"]
h2_labels = [lbl for lbl in win.findChildren(QLabel) if lbl.objectName() == "h2"]
t.eq(len(h1_labels), 5, "M-192: 5 tab h1 headings found")
t.ok(all(lbl.textFormat() == Qt.TextFormat.PlainText for lbl in h1_labels + h2_labels),
     "M-192: all h1/h2 QLabel headings use PlainText format")
t.ok(all("&" in lbl.text() and "&&" not in lbl.text() for lbl in h1_labels),
     "M-192: all h1 headings retain literal '&' text", [lbl.text() for lbl in h1_labels])
t.ok("&&" in win.btn_scan_storage.text() and "&&" in win.btn_boot_memtest.text(),
     "M-192: buttons containing '&' escape it as '&&' against mnemonic stripping")

# M-192: Status column non-clipping, word wrapping, and zero horizontal overflow on tables
win.nav.setCurrentRow(0)
QApplication.processEvents()
win.hw_audit_table.setRowCount(1)
win.hw_audit_table.setItem(0, 0, QTableWidgetItem("Gaming Wireless Mouse Receiver"))
win.hw_audit_table.setItem(0, 1, QTableWidgetItem("Chipset PCIe switch xHCI (0000:02:00.0)"))
win.hw_audit_table.setItem(
    0, 2, QTableWidgetItem("Through USB hub (Monitor Hub), USB autosuspend is 'auto', Shares xHCI controller")
)
win.hw_audit_table.setItem(0, 3, QTableWidgetItem("Plug directly into a CPU-direct rear motherboard USB port."))
win.hw_audit_table.fit_columns()
QApplication.processEvents()
t.eq(win.hw_audit_table.horizontalScrollBar().maximum(), 0,
     "M-192: hw_audit_table has zero horizontal scrollbar overflow")
t.ok(not win.hw_audit_table.horizontalScrollBar().isVisible(),
     "M-192: hw_audit_table horizontal scrollbar stays hidden")
t.ok(win.hw_audit_table.columnWidth(2) >= win.lk.px(140),
     "M-192: hw_audit_table Status column has generous non-clipped width",
     (win.hw_audit_table.columnWidth(2), win.lk.px(140)))
t.ok(sum(win.hw_audit_table.columnWidth(c) for c in range(4)) <= win.hw_audit_table.viewport().width(),
     "M-192: hw_audit_table columns fit inside viewport width")
t.ok(win.hw_audit_table.rowHeight(0) >= win.hw_audit_table.fontMetrics().height() * 2,
     "M-192: hw_audit_table wraps long Status text onto multiple lines without vertical clipping",
     (win.hw_audit_table.rowHeight(0), win.hw_audit_table.fontMetrics().height()))

# Cycle all 5 tabs and verify zero clipped controls or labels at default size
for idx in range(5):
    win.nav.setCurrentRow(idx)
    QApplication.processEvents()
    bad = clipcheck.find_clipped(win, tolerance_px=2, include_labels=True)
    t.eq(bad, [], "tab %d has no clipped interactive controls or labels" % idx, bad)
for tbl_name, tbl in (("proc_table", win.proc_table), ("disp_table", win.disp_table)):
    t.eq(tbl.horizontalScrollBar().maximum(), 0, "M-192: %s has zero horizontal overflow" % tbl_name)

# Test VRAM pattern button (cleanly skips under llvmpipe / Xvfb)
win.nav.setCurrentRow(1)
QApplication.processEvents()
win._run_vram_test()
t.ok(bool(win.vram_test_lbl.text()), "VRAM test status updated")

# Test Quick Live RAM Test via worker thread
win.nav.setCurrentRow(3)
QApplication.processEvents()
win._start_ram_test()
deadline = 0
while win._ram_running and deadline < 200:
    QApplication.processEvents()
    time.sleep(0.05)
    deadline += 1
QApplication.processEvents()
t.ok(not win._ram_running, "Quick Live RAM Test finished without hanging")
t.ok("Passed" in win.ram_test_lbl.text() or "Skipped" in win.ram_test_lbl.text(),
     "Quick Live RAM Test updated status", win.ram_test_lbl.text())

# Test Support Report text generation (privacy scrubbed) and portal filedialog.save usage
win.nav.setCurrentRow(4)
QApplication.processEvents()
rep = ui_app.shell_report.build_support_report(win.data)
t.ok("NFUA OS System Check Support Report" in rep, "Support Report generated cleanly")

saved_report_path = os.path.join(_sr, "exported-report.txt")
orig_fd_save = ui_app.filedialog.save
orig_qmb_info = ui_app.QMessageBox.information
ui_app.filedialog.save = lambda *_a, **_kw: saved_report_path
ui_app.QMessageBox.information = lambda *_a, **_kw: ui_app.QMessageBox.StandardButton.Ok
try:
    win._save_support_report()
finally:
    ui_app.filedialog.save = orig_fd_save
    ui_app.QMessageBox.information = orig_qmb_info
t.ok(os.path.isfile(saved_report_path) and "Support Report" in open(saved_report_path, encoding="utf-8").read(),
     "P2-04: _save_support_report uses filedialog.save and writes report atomically")

# P2-04: _restart_failed_service picks up stopped shell residents when failed systemd units are empty
win.data["shell"] = {
    "doctor": {"ok": False, "summary": "1 issue", "lines": [], "stopped_residents": ["taskbar"]},
    "failed_units": {"user": [], "system": []},
    "crashes": [],
}
restarted_targets = []
orig_gate_svc = ui_app.safety.gate
orig_qmb_q = ui_app.QMessageBox.question
orig_restart_svc = ui_app.shell_report.restart_shell_service
ui_app.safety.gate = lambda *_a, **_kw: None
ui_app.QMessageBox.question = lambda *_a, **_kw: ui_app.QMessageBox.StandardButton.Yes
ui_app.QMessageBox.information = lambda *_a, **_kw: ui_app.QMessageBox.StandardButton.Ok
ui_app.shell_report.restart_shell_service = lambda target: (restarted_targets.append(target), {"ok": True, "message": "ok"})[1]
try:
    win._restart_failed_service()
    dl_svc = 0
    while not restarted_targets and dl_svc < 100:
        QApplication.processEvents()
        time.sleep(0.02)
        dl_svc += 1
    QApplication.processEvents()
finally:
    ui_app.safety.gate = orig_gate_svc
    ui_app.QMessageBox.question = orig_qmb_q
    ui_app.QMessageBox.information = orig_qmb_info
    ui_app.shell_report.restart_shell_service = orig_restart_svc
t.eq(restarted_targets, ["taskbar"],
     "P2-04: _restart_failed_service restarts stopped shell resident from doctor report", restarted_targets)

win.close()
QApplication.processEvents()
_sr_tmp.cleanup()
qt_exit(t)
