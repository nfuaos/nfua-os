#!/usr/bin/env python3
"""Offscreen tests for Wave C2 Group 6a:
- M-89 Display Link & Cable Health Inspector (SCDC/DPCD/EDID, badges, non-root fallback)
- M-93 HiDPI launcher_pixmap crisp native size + devicePixelRatio
- M-08 Unified 3-button Color Palette (Accent / Window frames / Taskbar)
- M-106 & M-107 System -> Performance, Gaming 6-page hub, GamepadTester, Accessibility, Phone Link, Printers
"""
import json
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
for _k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(_k)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

W = tempfile.mkdtemp(prefix="nfua-settings-c2-")
os.environ["W"] = W
os.environ["HOME"] = W + "/home"
os.environ["XDG_CONFIG_HOME"] = W + "/home/.config"
os.environ["XDG_DATA_HOME"] = W + "/home/.local/share"
os.environ["NFUA_SETTINGS_CALLS"] = W + "/calls"
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["NFUA_SETTINGS_APPS"] = W + "/home/apps"
os.environ["PATH"] = W + "/bin:" + os.environ.get("PATH", "")

import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_control(W)

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

import accentpage  # noqa: E402
import app as appmod  # noqa: E402
import camerapage  # noqa: E402
import controlpanel  # noqa: E402
import displaylink  # noqa: E402
import displaypage  # noqa: E402
import gamepadwidget  # noqa: E402
import netedit  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import performancepage  # noqa: E402
import project  # noqa: E402
import projectflyout  # noqa: E402
import sysinfo  # noqa: E402

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, extra)


# ---- M-89: Display Link & Cable Health
scdc_clean = displaylink.parse_scdc_bytes({0x31: 0x06, 0x40: 0x1f, 0x50: 0, 0x51: 0x80, 0x52: 0, 0x53: 0x80,
                                           0x54: 0, 0x55: 0x80, 0x57: 0, 0x58: 0x80, 0x59: 0, 0x5a: 0x80})
check("M-89 SCDC FRL 48G clean decode", scdc_clean["frl_gbps"] == 48.0 and scdc_clean["lane_locks"] is True
      and scdc_clean["error_total"] == 0, scdc_clean)

scdc_err = displaylink.parse_scdc_bytes({0x31: 0x05, 0x40: 0x0f, 0x50: 12, 0x51: 0x80, 0x59: 3, 0x5a: 0x80})
check("M-89 SCDC CED + RS-FEC error decode", scdc_err["ced_total"] == 12 and scdc_err["rsfec_errors"] == 3
      and scdc_err["error_total"] == 15, scdc_err)

dp_dsc = displaylink.parse_dpcd_bytes(bytes([0x1e, 0x04]), bytes([0x01]), bytes(8))
check("M-89 DPCD HBR3 + DSC Active decode", dp_dsc["link_gbps_per_lane"] == 8.10 and dp_dsc["lanes"] == 4
      and dp_dsc["dsc_enabled"] is True and dp_dsc["symbol_errors"] == 0, dp_dsc)

drm_dir = os.path.join(W, "root/sys/class/drm/card0-DP-1")
os.makedirs(drm_dir, exist_ok=True)
fixtures.w(drm_dir + "/status", "connected\n")
dpcd_blob = bytearray(0x220)
dpcd_blob[0x100:0x102] = b"\x1e\x04"
dpcd_blob[0x160] = 0x01
with open(drm_dir + "/dpcd", "wb") as f:
    f.write(dpcd_blob)
rep_dsc = displaylink.inspect([{"output": "DP-1", "current": {"w": 3840, "h": 2160, "rate": 240.0}}],
                              {"CurrentColorSpace": "0", "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "3"})
check("M-89 inspect detects DSC Active badge", rep_dsc["badge"] == "DSC Active" and rep_dsc["tone"] == "warn", rep_dsc)

dpcd_blob[0x160] = 0x00
dpcd_blob[0x210:0x212] = b"\x05\x80"
with open(drm_dir + "/dpcd", "wb") as f:
    f.write(dpcd_blob)
rep_err = displaylink.inspect([{"output": "DP-1", "current": {"w": 3840, "h": 2160, "rate": 160.0}}], {})
check("M-89 inspect detects Cable Errors badge", rep_err["badge"] == "Cable Errors" and rep_err["errors"] == 5, rep_err)

os.unlink(drm_dir + "/dpcd")
rep_ok = displaylink.inspect([{"output": "DP-1", "current": {"w": 1920, "h": 1080, "rate": 60.0}}], {})
check("M-89 inspect graceful fallback -> Uncompressed", rep_ok["badge"] == "Uncompressed" and rep_ok["tone"] == "ok", rep_ok)

# P0 safety: raw /dev/i2c-* without DRM ddc symlink MUST NEVER be opened or scanned
os.makedirs(os.path.join(W, "root/dev"), exist_ok=True)
fixtures.w(os.path.join(W, "root/dev/i2c-99"), "UNBOUND")
called_paths = []
orig_open = os.open
def spy_open(path, *a, **kw):
    called_paths.append(str(path))
    return orig_open(path, *a, **kw)
os.open = spy_open
try:
    _ = displaylink.inspect([{"output": "HDMI-A-1", "current": {"w": 1920, "h": 1080, "rate": 60.0}}], {})
finally:
    os.open = orig_open
check("M-89 P0 never opens raw /dev/i2c-* without connector-bound ddc symlink",
      not any("i2c-99" in p for p in called_paths), called_paths)
check("M-89 connector-bound discovery rejects i2c on DP connectors",
      displaylink._connector_bound_devices(drm_dir, "dp") == [] and
      displaylink._connector_bound_devices(drm_dir, "hdmi") == [])

# P1 parsing: read_mitigations_local last-token-wins, # comments, 90-custom.cfg override, dangling symlink ignored
os.makedirs(os.path.join(W, "root/etc/default/grub.d"), exist_ok=True)
fixtures.w(os.path.join(W, "root/proc/cmdline"), "BOOT_IMAGE=/vmlinuz mitigations=off mitigations=auto quiet\n")
fixtures.w(os.path.join(W, "root/etc/default/grub"),
           "GRUB_DEFAULT=0\nGRUB_CMDLINE_LINUX_DEFAULT='quiet splash' # don't change # mitigations=off\n")
mit_comment = performancepage.read_mitigations_local()
check("M-106 P1 cmdline last-token-wins + # comment ignored in read_mitigations_local",
      mit_comment["current_boot"] is True and mit_comment["next_boot"] is True, mit_comment)
fixtures.w(os.path.join(W, "root/etc/default/grub.d/60-nfua-mitigations.cfg"),
           'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT} mitigations=off"\n')
fixtures.w(os.path.join(W, "root/etc/default/grub.d/90-custom.cfg"),
           'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT} mitigations=auto"\n')
mit_ovr = performancepage.read_mitigations_local()
check("M-106 P1 90-custom.cfg override restores next_boot=True",
      mit_ovr["next_boot"] is True and mit_ovr["external_off"] == [], mit_ovr)
os.unlink(os.path.join(W, "root/etc/default/grub.d/90-custom.cfg"))
os.unlink(os.path.join(W, "root/etc/default/grub.d/60-nfua-mitigations.cfg"))
os.symlink("/nonexistent/link", os.path.join(W, "root/etc/default/grub.d/60-nfua-mitigations.cfg"))
check("M-106 P1 symlink in grub.d ignored",
      performancepage.read_mitigations_local()["next_boot"] is True)
os.unlink(os.path.join(W, "root/etc/default/grub.d/60-nfua-mitigations.cfg"))

# ---- M-93: HiDPI launcher_pixmap crispness
svg_icon = W + "/test-tool.png"
img = QImage(64, 64, QImage.Format.Format_ARGB32)
img.fill(0xff1177cc)
img.save(svg_icon)
fixtures.w(W + "/home/.local/share/applications/nfua-test-tool.desktop",
           "[Desktop Entry]\nType=Application\nName=Test\nExec=true\nIcon=%s\n" % svg_icon)
pm = controlpanel.launcher_pixmap("nfua-test-tool", 32, 2.0)
check("M-93 launcher_pixmap renders native 64x64 at 2x DPR",
      pm.width() == 64 and pm.height() == 64 and pm.devicePixelRatio() == 2.0,
      (pm.width(), pm.height(), pm.devicePixelRatio()))

# ---- M-08: Unified 3-button Color Palette
aw = accentpage.AccentWidget(None)
check("M-08 3 palette target buttons exist",
      set(aw.target_btns) == {"accent", "frames", "taskbar"} and aw.target == "accent")
aw.set_target("frames")
aw.swatches["#e81123"].click()
f_st = json.loads(open(W + "/hooks/nfua-frames.json").read())["settings"]
check("M-08 Window frames swatch sets title_active & clears follow",
      f_st["title_active"] == "#e81123" and f_st["title_follow_accent"] is False, f_st)
aw.follow_btn.click()
f_st2 = json.loads(open(W + "/hooks/nfua-frames.json").read())["settings"]
check("M-08 Window frames Follow accent enables title_follow_accent", f_st2["title_follow_accent"] is True, f_st2)
aw.set_target("taskbar")
aw.swatches["#107c10"].click()
tb_st = json.loads(open(W + "/hooks/nfua-taskbar.json").read())["settings"]
check("M-08 Taskbar swatch sets colors.accent & accent=True",
      tb_st["colors.accent"] == "#107c10" and tb_st["accent"] is True, tb_st)
aw.follow_btn.click()
tb_st2 = json.loads(open(W + "/hooks/nfua-taskbar.json").read())["settings"]
check("M-08/M-133 Taskbar Follow accent sets accent=True and colors.accent=None",
      tb_st2["accent"] is True and tb_st2["colors.accent"] is None, tb_st2)
aw.reset.click()
tb_st3 = json.loads(open(W + "/hooks/nfua-taskbar.json").read())["settings"]
check("M-133 Taskbar Reset to default sets accent=False and colors.accent=None",
      tb_st3["accent"] is False and tb_st3["colors.accent"] is None, tb_st3)

# ---- M-106 & M-107: Registry + Performance + Gaming + GamepadTester + Hidden utilities
reg = pages.registry()
check("M-107 6-page Gaming category exists",
      [p.id for p in next(c for c in reg.categories if c.id == "gaming").pages] ==
      ["gaming-gamemode", "gaming-latency", "gaming-overlay", "gaming-presets", "gaming-compat", "gaming-controllers"])
check("M-107 Accessibility hub includes Voice & Dictation",
      "a11y-voice" in [p.id for p in next(c for c in reg.categories if c.id == "accessibility").pages])
check("M-107 Phone category & Printers page present",
      reg.find("phone-link") is not None and reg.find("printers") is not None and reg.find("performance") is not None)

fixtures.w(W + "/root/proc/meminfo", "MemTotal:       65536000 kB\nMemAvailable:   49152000 kB\nSwapTotal:      16777216 kB\nSwapFree:       16000000 kB\n")
os.makedirs(W + "/root/sys/block/zram0", exist_ok=True)
fixtures.w(W + "/root/sys/block/zram0/comp_algorithm", "lzo [zstd]\n")
fixtures.w(W + "/root/sys/block/zram0/disksize", "17179869184\n")
fixtures.w(W + "/root/sys/block/zram0/mm_stat", "4000000 1000000 1100000 0 1100000 0 0 0\n")
mz = performancepage.read_memory_zram()
check("M-107 Memory & ZRAM readout works cleanly",
      mz["ram_total"] == 65536000 * 1024 and len(mz["zram"]) == 1 and mz["zram"][0]["alg"] == "zstd", mz)

gt = gamepadwidget.GamepadTester()
gt.feed_event(gamepadwidget.JS_EVENT_AXIS, 0, 16384)
gt.feed_event(gamepadwidget.JS_EVENT_BUTTON, 2, 1)
check("M-107 GamepadTester updates sticks & buttons",
      abs(gt.canvas.axes[0] - 0.5) < 0.01 and gt.canvas.buttons[2] is True)

# ---- M-46: --list-pages Control Panel icons (own icon, never generic nfua-settings)
plist = pagelist.entries(pages.registry())
cpl_pw = next((e for e in plist if e["name"] == "cpl-power"), None)
check("M-46 pagelist emits Control Panel item's own icon",
      cpl_pw is not None and cpl_pw.get("icon") == "nfua-settings-cp-power"
      and (cpl_pw.get("icon_file") or "").endswith("power-48.png"), cpl_pw)

# ---- M-10: Personalisation Window buttons Right <-> Left + 3-layer sync
import pages.personalisation as pers  # noqa: E402
import store  # noqa: E402
fixtures.w(W + "/bin/xfconf-query", '#!/bin/sh\necho "xfconf-query $*" >> "$NFUA_SETTINGS_CALLS"\nexit 0\n', 0o755)
fixtures.w(W + "/bin/gsettings", '#!/bin/sh\necho "gsettings $*" >> "$NFUA_SETTINGS_CALLS"\nexit 0\n', 0o755)
wf_items = {it.key: it for it in pers.frames() if getattr(it, "key", None)}
check("M-10 Window buttons preset exists at top level", "frames.button_side" in wf_items)
wf_items["frames.button_side"].set("left")
f_after = json.loads(open(W + "/hooks/nfua-frames.json").read())["settings"]
calls_txt = open(W + "/calls").read() if os.path.exists(W + "/calls") else ""
check("M-10/M-132 Left preset applies immediately: CHM| + center + xfwm4 + xsettings + gsettings",
      f_after["button_layout"] == "CHM|" and f_after["title_alignment"] == "center"
      and "nfua-frames --set button_side left" in calls_txt
      and "/Gtk/DecorationLayout -n -t string -s close,maximize,minimize:menu" in calls_txt
      and "org.gnome.desktop.wm.preferences button-layout close,maximize,minimize:appmenu" in calls_txt,
      (f_after, calls_txt[-400:]))
wf_items["frames.button_side"].set("right")
f_right = json.loads(open(W + "/hooks/nfua-frames.json").read())["settings"]
check("M-10 Right preset restores O|HMC + left immediately", f_right["button_layout"] == "O|HMC" and f_right["title_alignment"] == "left")

# ---- M-22: Devices -> Camera Test camera widget
cw = camerapage.CameraWidget()
check("M-22 Camera fallback when no webcam attached",
      not cw.btn.isEnabled() and "No camera" in cw.preview.text(), cw.preview.text())
os.makedirs(W + "/root/dev", exist_ok=True)
os.makedirs(W + "/root/sys/class/video4linux/video0", exist_ok=True)
fixtures.w(W + "/root/dev/video0", "")
fixtures.w(W + "/root/sys/class/video4linux/video0/name", "Test USB Webcam\n")
fixtures.w(W + "/root/sys/class/video4linux/video0/index", "0\n")
cw.reload_devices()
check("M-22 Camera lists fake video0", cw.btn.isEnabled() and "Test USB Webcam" in cw.combo.itemText(0))
cw.start_test()
check("M-22 Offscreen headless mode falls back safely without spawning",
      not cw.testing and "headless" in cw.preview.text().lower(), cw.preview.text())
# Destroy / stale-process race cleanup test
from PyQt6.QtCore import QEvent, QProcess  # noqa: E402
cw_live = camerapage.CameraWidget()
stale_p = QProcess()
cur_p = QProcess()
cw_live.testing = True
cw_live.proc = cur_p
cw_live._proc_state["proc"] = cur_p
proc_state = cw_live._proc_state
cw_live._frame_done(stale_p, 1, QProcess.ExitStatus.NormalExit)
check("M-22 stale QProcess completion ignored when active proc differs",
      cw_live.proc is cur_p and cw_live.testing is True)
cw_live.deleteLater()
app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
app.processEvents()
check("M-22 CameraWidget destroyed cleanup clears proc state cleanly",
      proc_state.get("proc") is None)

# ---- M-23, M-31, M-58, M-122 #3 toggles wired in Settings pages
sys_storage = {it.key: it for it in next(p for c in reg.categories for p in c.pages if p.id == "storage").build() if getattr(it, "key", None)}
sys_storage["storage.sense"].set(True)
check("M-23 Storage Sense toggle updates nfua-cleanup hook",
      json.loads(open(W + "/hooks/nfua-cleanup.json").read())["settings"]["storage_sense"] is True)
sys_sound = {it.key: it for it in next(p for c in reg.categories for p in c.pages if p.id == "sound").build() if getattr(it, "key", None)}
sys_sound["sound.event_sounds"].set(False)
check("M-31 Event sounds toggle updates nfua-sound hook",
      json.loads(open(W + "/hooks/nfua-sound.json").read())["settings"]["enable_event_sounds"] is False)
gam_compat = {it.key: it for it in next(p for c in reg.categories for p in c.pages if p.id == "gaming-compat").build() if getattr(it, "key", None)}
gam_compat["gaming.auto_fps_sync"].set(True)
check("M-58 Auto-sync FPS toggle updates nfua-presets hook & triggers --sync-fps",
      json.loads(open(W + "/hooks/nfua-presets.json").read())["settings"]["auto_fps_sync"] is True
      and "--sync-fps" in open(W + "/calls").read())
exp_items = {it.key: it for it in next(p for c in reg.categories for p in c.pages if p.id == "explorer").build() if getattr(it, "key", None)}
exp_items["ex.double_click_up"].set(False)
check("M-122 #3 double_click_up toggle updates nfua-explorer hook",
      json.loads(open(W + "/hooks/explorer.json").read())["settings"]["double_click_up"] is False)

# ---- M-55: ModeWidget shows (DSC) pill only when live telemetry confirms dsc_active
mw = displaypage.ModeWidget(None, displaypage.ModeSource(None))
mw.show_reading({"backend": "nvidia", "outputs": [{"output": "DP-1", "name": "TestMon",
                 "current": {"w": 3840, "h": 2160, "rate": 240.0},
                 "modes": [{"w": 3840, "h": 2160, "rate": 240.0}, {"w": 3840, "h": 2160, "rate": 60.0}]}],
                 "link": {"dsc_active": True}})
check("M-55 (DSC) pill visible when dsc_active=True", not mw.dsc_pill.isHidden() and mw.dsc_pill.text() == "(DSC)")
mw.show_reading({"backend": "nvidia", "outputs": [{"output": "DP-1", "name": "TestMon",
                 "current": {"w": 1920, "h": 1080, "rate": 60.0},
                 "modes": [{"w": 1920, "h": 1080, "rate": 60.0}]}],
                 "link": {"dsc_active": False}})
check("M-55 (DSC) pill hidden when uncompressed", mw.dsc_pill.isHidden())

# ---- M-122 #7: Win+P rate_choices & dynamic pills
rc_info = project.rate_choices({
    "main": "HDMI-0",
    "outs": [{"output": "HDMI-0", "current": {"w": 3840, "h": 2160, "rate": 160.0},
              "modes": [{"w": 3840, "h": 2160, "rate": float(r)} for r in (60, 120, 144, 160)]}]
})
check("M-122 #7 rate_choices filters supported rates cleanly",
      rc_info["rates"] == [60, 120, 144, 160] and rc_info["current"] == 160, rc_info)
pf = projectflyout.Flyout(resident=False)
pf.info = {"main": "HDMI-0", "choice": "pc", "outs": [
    {"output": "HDMI-0", "current": {"w": 3840, "h": 2160, "rate": 160.0},
     "modes": [{"w": 3840, "h": 2160, "rate": float(r)} for r in (60, 120, 144, 160)]},
    {"output": "DP-1", "current": None, "modes": [{"w": 1920, "h": 1080, "rate": 60.0}]}]}
pf._fill_rates()
check("M-122 #7 Flyout creates quick refresh-rate pills",
      [b.text() for b in pf.rate_btns] == ["60 Hz", "120 Hz", "144 Hz", "160 Hz"]
      and pf.rate_btns[-1].property("current") == "1")
pf.close()

# ---- M-123 #4: Copy specs block free of hostname/username/IP/serial
fixtures.w(W + "/root/etc/os-release", 'NAME="NFUA OS"\nPRETTY_NAME="Ubuntu 26.04.1 LTS"\n')
fixtures.w(W + "/root/proc/cpuinfo", "model name\t: Test CPU 16-Core\ncpu MHz\t\t: 4000.0\n")
fixtures.w(W + "/root/proc/meminfo", "MemTotal:       33554432 kB\n")
fixtures.w(W + "/root/etc/hostname", "secret-host-123\n")
import pwd  # noqa: E402
specs = sysinfo.specs_block()
me_user = pwd.getpwuid(os.getuid()).pw_name
check("M-123 #4 specs_block has OS/CPU/RAM/Display and zero hostname/user",
      "OS:" in specs and "CPU: Test CPU 16-Core" in specs and "RAM:" in specs and "Display:" in specs
      and "secret-host-123" not in specs and me_user not in specs, specs)

# ---- M-110: ANTIGRAVITY_* and AGY_* markers trigger netedit gates
for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TEST"):
    os.environ[var] = "1"
    check("M-110 session_gate refuses " + var, netedit.session_gate("test") is not None)
    del os.environ[var]

print("%d passed, %d failed" % (PASS, FAIL))
testing.qt_exit(1 if FAIL else 0)
