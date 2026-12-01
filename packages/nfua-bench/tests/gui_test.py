#!/usr/bin/env python3
"""Hidden-screen PyQt6 UI test for nfua-bench (NFUA-IDX v3.0: Overview rows, 7-tier Hero,
Flex badges, Load warning banner, Submit dialog preview, Tiers & Guide tab, 1.5x/2.0x clipcheck)."""
import json
import os
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_bench import wire  # noqa: E402,F401
from nfua_bench import APP, scoring  # noqa: E402
from nfua_common import scale, testing  # noqa: E402
from nfua_common.qt import crisp, mode as qmode  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
from nfua_common.testing import clipcheck  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

mode_arg = sys.argv[1] if len(sys.argv) > 1 else "dark"
t = Checks("gui %s" % mode_arg)

scale.qt_scaling_off(APP)
from PyQt6.QtGui import QFontInfo  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_bench.ui import app as ui_app  # noqa: E402
from nfua_bench.ui import look  # noqa: E402

with widgets.plain_platform_theme():
    qa = QApplication([APP])

lk = look.Look(scale.app_scale(APP))
qa.setFont(lk.font(12))


def restyle(_c, m):
    look.use(m)
    qa.setStyleSheet(lk.qss())


mf = qmode.follow(qa, restyle, which="apps", colours=look.table, pin=mode_arg)
win = ui_app.BenchWindow(qa, lk, mf)
win.resize(lk.px(1160), lk.px(740))
win.show()
QApplication.processEvents()

t.ok(win.isVisible(), "BenchWindow visible")
t.eq(len(win.cat_cards), 6, "6 category cards rendered")
t.eq(win.cat_cards["graphics_3d"].title_lbl.text(), "GPU", "graphics_3d row labeled GPU")
t.ok(all(not cc.icon_lbl.pixmap().isNull() for cc in win.cat_cards.values()),
     "All 6 category cards carry non-null floating transparent icons")

# Verify app_icon() loads all Option 3B multi-size transparent RGBA PNGs
ic = ui_app.app_icon()
t.ok(not ic.isNull(), "app_icon() is non-null")
ic_sizes = sorted(s.width() for s in ic.availableSizes())
t.eq(ic_sizes, [16, 24, 32, 48, 64, 128, 256, 512], "app_icon() includes all 8 multi-size PNGs", ic_sizes)

# Verify 2.0x scaling geometry, 3 sidebar nav items, and zero overlap
t.ok(lk.s >= 1.5, "GUI test runs at scaled 4K factor >= 1.5", lk.s)
t.eq(crisp.screen_dpr(), 1.0, "Model B active: Qt DPR is 1.0 (no double scaling)")
t.eq(win.nav.count(), 3, "Sidebar has 3 tabs (Benchmark, History & Compare, Tiers & Guide)")
r0 = win.nav.visualItemRect(win.nav.item(0))
r1 = win.nav.visualItemRect(win.nav.item(1))
r2 = win.nav.visualItemRect(win.nav.item(2))
t.ok(not r0.intersects(r1) and not r1.intersects(r2) and r2.top() > r1.bottom() > r0.bottom(),
     "Sidebar nav items do not overlap", (r0, r1, r2))

qa_rects = [b.geometry() for b, _cmd in win.qa_buttons]
qa_overlaps = [
    (i, j) for i in range(len(qa_rects)) for j in range(i + 1, len(qa_rects))
    if qa_rects[i].intersects(qa_rects[j])
]
t.eq(qa_overlaps, [], "Sidebar QUICK ACTIONS buttons do not overlap", qa_rects)
t.ok(qa_rects[-1].bottom() < win.theme_cb.geometry().top(),
     "Sidebar QUICK ACTIONS stay top-aligned above Theme selector")

for wname, w in (
    ("quick_btn", win.quick_btn),
    ("run_btn", win.run_btn),
    ("mount_cb", win.mount_cb),
    ("theme_cb", win.theme_cb),
    ("nav", win.nav),
    ("specs_lbl", win.specs_lbl),
    ("world_lbl", win.world_lbl),
    ("weak_hdr", win.weak_hdr),
    ("qa_hdr", win.qa_hdr),
    ("qa_btn0", win.qa_buttons[0][0]),
):
    fi = QFontInfo(w.font())
    t.ok(fi.pixelSize() >= lk.px(10), "%s font is properly scaled (px=%d >= %d)" % (
        wname, fi.pixelSize(), lk.px(10)))

# Run quick benchmark via GUI button
win.quick_btn.click()
deadline = 0
while win.running and deadline < 300:
    QApplication.processEvents()
    time.sleep(0.05)
    deadline += 1

QApplication.processEvents()
t.ok(not win.running, "GUI Quick Run completed without hanging")
t.ok(win.current_result is not None and win.current_result.get("total_elo", 0) > 0,
     "GUI benchmark populated total_elo")
g3d = (win.current_result.get("categories") or {}).get("graphics_3d") or {}
t.ok(bool(g3d.get("gl_available")), "OpenGL 3D offscreen pass succeeded under Xvfb")
t.ok(bool(g3d.get("software_renderer")), "Software GL (llvmpipe) cleanly flagged under Xvfb", g3d)
t.ok(win.copy_btn.isEnabled() and win.save_btn.isEnabled() and win.export_json_btn.isEnabled(),
     "Flex Card & JSON export buttons enabled")
t.ok(not win.submit_btn.isEnabled(), "Submit to Leaderboard is disabled on Quick Run")
t.ok("Top " in win.world_lbl.text() and "in the world" in win.world_lbl.text(),
     "Hero shows Top X% in the world", win.world_lbl.text())

# Verify ELO_BAR_MAX bar ceiling
t.ok(all(cc.bar.maximum() == scoring.ELO_BAR_MAX and cc.bar.value() <= scoring.ELO_BAR_MAX
         for cc in win.cat_cards.values()),
     "All subsystem bars use ELO_BAR_MAX and clamp fill cleanly")

# Copy Flex Card to clipboard & verify dimensions
win._copy_flex_card()
QApplication.processEvents()
clip_img = QApplication.clipboard().image()
t.ok(not clip_img.isNull(), "Clipboard holds Flex Card image")
t.eq((clip_img.width(), clip_img.height()), (1200, 675), "Clipboard Flex Card is 1200x675")

# Verify no clipped controls or labels on Overview at 4K 2x
bad = clipcheck.find_clipped(win, tolerance_px=2, include_labels=True)
t.eq(bad, [], "no clipped controls or labels in Overview", bad)

# Apply a rich Full-Calibration result with flex badges + CPU load_warning banner + share_url
saved_real = win.current_result
full_eval = scoring.evaluate({
    "cpu_single": {"mops": 16000.0},
    "cpu_multi": {"threads": 32, "mops": 265000.0, "throttle_pct": 0.0},
    "memory": {"bandwidth_gb_s": 180.0, "latency_ns": 42.0},
    "graphics_3d": {"gl_available": True, "software_renderer": False, "fps": 1100.0,
                    "mpix_s": scoring.ANCHOR_3D_MPIX_S * 1.35},
    "storage": {"seq_read_mb_s": 16000.0, "seq_write_mb_s": 15000.0,
                "qd1_rand_read_iops": 135000.0, "qd1_rand_write_iops": 110000.0,
                "qd32_rand_read_iops": 550000.0, "qd32_rand_write_iops": 420000.0, "direct_io": True},
    "desktop_media": {"fps_1080p_eq": 2000.0, "vaapi_available": True, "hw_decode": "NVDEC / VA-API Bridge"},
}, specs=dict(saved_real.get("specs") or {}, ram_gb=64))
full_eval["index_version"] = "NFUA-IDX v3.0"
full_eval["quick"] = False
full_eval["load_warning"] = "High background CPU load (22.4%) detected — close heavy apps for best accuracy."
full_eval["share_url"] = "http://insecure.example/leaderboard?rig=bad"
win._apply_result(full_eval)
QApplication.processEvents()
t.ok(not win.share_url_lbl.isVisible() and win.share_url_lbl.text() == "",
     "H-1: http:// share_url rejected and share_url_lbl hidden")

full_eval["share_url"] = 'https://nfuaos.org/leaderboard?rig=1&tag="<b>x</b>"'
win._apply_result(full_eval)
QApplication.processEvents()
t.ok(win.share_url_lbl.isVisible(), "H-1: https:// share_url shown in share_url_lbl")
lbl_txt = win.share_url_lbl.text()
t.ok("&amp;" in lbl_txt and "&quot;" in lbl_txt and "&lt;b&gt;" in lbl_txt and "<b>" not in lbl_txt,
     "H-1: share_url HTML special chars are escaped in rich-text label", lbl_txt)
t.ok(win.load_warn_banner.isVisible(), "CPU load_warning banner visible when > 15%")
t.ok(win.flex_box.isVisible(), "Flex badges container visible for 64GB + Flagship GPU")
t.eq(win.tier_pill.text(), "SUPERCOMPUTER", "Hero tier pill shows SUPERCOMPUTER")
bad_full = clipcheck.find_clipped(win, tolerance_px=2, include_labels=True)
t.eq(bad_full, [], "no clipped controls or labels in Full + Flex + LoadWarning view", bad_full)

# Test LeaderboardSubmitDialog preview generation (without network)
dlg = ui_app.LeaderboardSubmitDialog(full_eval, lk, parent=win)
prev_txt = dlg.preview_box.toPlainText()
t.ok(len(prev_txt) > 50, "LeaderboardSubmitDialog renders JSON preview")
t.ok("rig_hash" in prev_txt and "build_commitment" in prev_txt and "qd32_read_iops" in prev_txt,
     "LeaderboardSubmitDialog preview includes rig_hash, build_commitment, and qd32_read_iops")
dlg.close()

# Test JSON export in GUI
with tempfile.TemporaryDirectory(prefix="nfua-gui-json-") as jtmp:
    jout = os.path.join(jtmp, "gui_export.json")
    os.environ["NFUA_BENCH_EXPORT_JSON_PATH"] = jout
    try:
        win.export_json_btn.click()
        QApplication.processEvents()
    finally:
        os.environ.pop("NFUA_BENCH_EXPORT_JSON_PATH", None)
    t.ok(os.path.isfile(jout), "Export Sanitized JSON button wrote file")
    with open(jout, "r", encoding="utf-8") as jf:
        jdata = json.load(jf)
    t.eq(jdata.get("index_version"), "NFUA-IDX v3.0", "GUI exported JSON has NFUA-IDX v3.0")

win._apply_result(saved_real)
QApplication.processEvents()

# Switch to Tiers & Guide tab (index 2) and verify 7 tiers + zero clipping
win.nav.setCurrentRow(2)
QApplication.processEvents()
t.eq(len(win.tier_guide_items), 7, "Tiers & Guide tab renders all 7 tiers")
bad_tiers = clipcheck.find_clipped(win, tolerance_px=2, include_labels=True)
t.eq(bad_tiers, [], "no clipped controls or labels on Tiers & Guide tab at 2.0x", bad_tiers)

# Verify 1.5x scale geometry & zero clipping on Overview + Tiers & Guide
lk15 = look.Look(1.5)
t.eq(lk15.px(12), 18, "Look(1.5) scales 12px -> 18px cleanly")
t.eq(look.Look(2.0).px(12), 24, "Look(2.0) scales 12px -> 24px cleanly")
win15 = ui_app.BenchWindow(qa, lk15, mf)
qa.setStyleSheet(lk15.qss())
win15.resize(lk15.px(1160), lk15.px(740))
win15.show()
QApplication.processEvents()
bad15 = clipcheck.find_clipped(win15, tolerance_px=2, include_labels=True)
t.eq(bad15, [], "no clipped controls or labels at 1.5x scale (Overview)", bad15)
win15.nav.setCurrentRow(2)
QApplication.processEvents()
bad15_t = clipcheck.find_clipped(win15, tolerance_px=2, include_labels=True)
t.eq(bad15_t, [], "no clipped controls or labels at 1.5x scale (Tiers & Guide)", bad15_t)
win15.close()
qa.setStyleSheet(lk.qss())

# Switch to History & Compare tab (index 1) and test Clear History reset
win.nav.setCurrentRow(1)
QApplication.processEvents()
t.eq(win.hist_table.rowCount(), 1, "History table shows 1 saved run")

win._clear_history()
QApplication.processEvents()
t.eq(win.hist_table.rowCount(), 0, "Clear History empties table")
t.ok(not win.copy_btn.isEnabled() and not win.save_btn.isEnabled()
     and not win.export_json_btn.isEnabled() and not win.submit_btn.isEnabled(),
     "Clear History disables export and submit buttons")
t.eq(win.cat_cards["cpu_single"].pts_lbl.text(), "—", "Clear History resets overview card score")

# Test cancel_active() terminates active subprocess cleanly
dummy = subprocess.Popen(["sleep", "30"])
win._proc_holder["proc"] = dummy
win.cancel_active()
t.ok(dummy.poll() is not None, "cancel_active terminates running worker subprocess")

win.close()
QApplication.processEvents()
testing.qt_exit(t)
