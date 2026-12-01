#!/usr/bin/env python3
"""Targeted regression tests for M-149, M-129, M-132, M-133, M-134, M-135, M-136, M-126, and M-152.
Runs offscreen in a sandbox HOME (no real display or user files touched)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCREEN_SCALE_FACTORS"] = "1.5"
os.environ.pop("DISPLAY", None)
for _k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(_k)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402

W = tempfile.mkdtemp(prefix="nfua-settings-m132-")
os.environ["W"] = W
os.environ["HOME"] = W + "/home"
os.environ["XDG_CONFIG_HOME"] = W + "/home/.config"
os.environ["XDG_DATA_HOME"] = W + "/home/.local/share"
os.environ["XDG_CACHE_HOME"] = W + "/home/.cache"
os.environ["XDG_STATE_HOME"] = W + "/home/.local/state"
os.environ["NFUA_SETTINGS_CALLS"] = W + "/calls"
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["NFUA_SETTINGS_APPS"] = W + "/home/apps"
os.environ["NFUA_SETTINGS_SERVER"] = W + "/run/settings-m132.sock"
os.makedirs(W + "/run", exist_ok=True)
os.environ["PATH"] = W + "/bin:/usr/local/bin:/usr/bin:/bin"

import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_control(W)
fixtures.tool(W + "/bin", "nfua-install")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton  # noqa: E402

import accentpage  # noqa: E402
import app as appmod  # noqa: E402
import classic  # noqa: E402
import cpitems  # noqa: E402
import iconlook  # noqa: E402
import netedit  # noqa: E402
import pages  # noqa: E402
import pages.apps as apps_page  # noqa: E402
import pages.gaming as gaming_page  # noqa: E402
import pages.personalisation as pers_page  # noqa: E402
import store  # noqa: E402

qapp = appmod.make_app()

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"], encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


# ---- M-149(a): App options -> Snip resolves nfua-snip first, fallback snip
check("M-149(a) SNIP prefers nfua-snip when present",
      apps_page.SNIP.cmd()[0].endswith("/nfua-snip"), apps_page.SNIP.cmd())
os.unlink(W + "/bin/nfua-snip")
check("M-149(a) SNIP falls back to snip when nfua-snip is absent",
      apps_page.SNIP.cmd()[0].endswith("/snip"), apps_page.SNIP.cmd())
os.symlink("snip", W + "/bin/nfua-snip")
snip_keys = [it.key for it in apps_page.app_options() if getattr(it, "key", "").startswith("snip.")]
check("M-149(a) all 8 Snip settings + expander present",
      len([k for k in snip_keys if k != "snip.advanced"]) == 8, snip_keys)
apps_page.SNIP.set("png_quality", 95)
check("M-149(a) Snip setting writes cleanly through hook",
      json.loads(open(W + "/hooks/snip.json").read())["settings"]["png_quality"] == 95)

# ---- M-149(b): Game Mode CPU core assignment uses where='settings' and reads split at top level
gm_items = {it.key: it for it in gaming_page.gamemode_page() if getattr(it, "key", None)}
check("M-149(b) GAMEMODE_HOOK where == 'settings' and reads cpu_mode",
      gaming_page.GAMEMODE_HOOK.where == "settings" and gm_items["gaming.gm.cpu_mode"].get() == "auto",
      (gaming_page.GAMEMODE_HOOK.where, gm_items["gaming.gm.cpu_mode"].get()))
check("M-149(b) summary still reads top-level split",
      "CPU split active: No" in gm_items["gaming.gm.summary"].get(), gm_items["gaming.gm.summary"].get())
gm_items["gaming.gm.cpu_mode"].set("manual")
check("M-149(b) cpu_mode writes cleanly",
      json.loads(open(W + "/hooks/nfua-gamemode.json").read())["settings"]["cpu_mode"] == "manual")

# ---- M-149(c): desktop_exec searches /usr/share/applications/ and shutil.which()
ev_local = W + "/home/.local/share/applications/nfua-eventviewer.desktop"
ev_orig = open(ev_local).read()
os.remove(ev_local)
sys_apps = W + "/root/usr/share/applications"
fixtures.tool(W + "/bin", "nfua-eventviewer")
fixtures.w(sys_apps + "/nfua-eventviewer.desktop",
           "[Desktop Entry]\nType=Application\nName=Event Viewer\nExec=nfua-eventviewer %u\n")
check("M-149(c) cpitems.desktop_exec finds /usr/share/applications/ + shutil.which()",
      cpitems.desktop_exec("nfua-eventviewer") == [W + "/bin/nfua-eventviewer"],
      cpitems.desktop_exec("nfua-eventviewer"))
check("M-149(c) classic.desktop_exec finds /usr/share/applications/ + shutil.which()",
      classic.desktop_exec("nfua-eventviewer") == [W + "/bin/nfua-eventviewer"],
      classic.desktop_exec("nfua-eventviewer"))
os.remove(sys_apps + "/nfua-eventviewer.desktop")
check("M-149(c) desktop_exec falls back to shutil.which() when .desktop is absent",
      cpitems.desktop_exec("nfua-eventviewer") == [W + "/bin/nfua-eventviewer"])
os.remove(W + "/bin/nfua-eventviewer")
fixtures.w(ev_local, ev_orig)

# ---- M-149(d): Uninstalled optional component shows ONE clean Not installed card + Install button
for gone in ("nfua-gamemode", "nfua-overlay", "nfua-presets", "nfua-voice", "nfua-dictate", "nfua-phonelink"):
    p_bin = W + "/bin/" + gone
    if os.path.exists(p_bin):
        os.rename(p_bin, p_bin + ".off")
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
qapp.processEvents()

for pid, card_key, expected_arg in (
    ("gaming-gamemode", "gaming.gm.not_installed", "nfua-install --page extras --select gamemode"),
    ("gaming-overlay", "gaming.ov.not_installed", "nfua-install --page extras"),
    ("gaming-presets", "gaming.pre.not_installed", "nfua-install --page extras --select presets"),
    ("phone-link", "phone.not_installed", "nfua-install --page extras"),
):
    win.open_page(pid)
    qapp.processEvents()
    cw = win.widget_for(card_key)
    btns = cw.findChildren(QPushButton) if cw else []
    lbls = [l.text() for l in cw.findChildren(QLabel)] if cw else []
    dead = [w for w in win.item_widgets if getattr(w, "error", None) is not None]
    n0 = len(calls())
    if btns:
        btns[0].click()
        QTest.qWait(150)
    check("M-149(d) %s shows Not installed card + Install button, no dead rows" % pid,
          cw is not None and "Not installed" in lbls and any("Install in App Installer" in b.text() for b in btns)
          and not dead and expected_arg in calls()[n0:], (lbls, dead, calls()[n0:]))

win.open_page("a11y-voice")
qapp.processEvents()
check("M-149(d) Voice & Dictation shows both Not installed cards",
      win.widget_for("a11y.voice.not_installed") is not None and win.widget_for("a11y.dictate.not_installed") is not None)

for gone in ("nfua-gamemode", "nfua-overlay", "nfua-presets", "nfua-voice", "nfua-dictate", "nfua-phonelink"):
    p_off = W + "/bin/" + gone + ".off"
    if os.path.exists(p_off):
        os.rename(p_off, W + "/bin/" + gone)

# ---- M-129: Home screen hides redundant top-left Settings title & wraps cleanly at 150% DPI without clipping
win.go_home()
qapp.processEvents()
visible_settings_labels = [l for l in win.home.findChildren(QLabel)
                           if l.text() == "Settings" and l.isVisibleTo(win)]
check("M-129 only centered hometitle 'Settings' is visible (no redundant top-left title)",
      len(visible_settings_labels) == 1 and visible_settings_labels[0].objectName() == "hometitle",
      [(l.objectName(), l.geometry()) for l in visible_settings_labels])

clip_errs = []
for w in (1130, 1000, 900, 819, 700, 500):
    win.resize(w, 720)
    qapp.processEvents()
    gw = win.grid.width()
    pt = next(t for t in win.tiles if t.cat.id == "personalisation")
    if pt.x() < 0 or pt.x() + pt.width() > gw:
        clip_errs.append((w, "tile out of grid", pt.geometry(), gw))
    if getattr(pt, "title_label", None) and pt.title_label.height() < pt.title_label.fontMetrics().height():
        clip_errs.append((w, "title clipped", pt.title_label.height(), pt.title_label.fontMetrics().height()))
    # Check no overlapping tiles
    rects = [(t.x(), t.y(), t.x() + t.width(), t.y() + t.height()) for t in win.tiles]
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            ax0, ay0, ax1, ay1 = rects[i]
            bx0, by0, bx1, by1 = rects[j]
            if ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0:
                clip_errs.append((w, "overlap", i, j))
check("M-129 Home tile grid wraps cleanly at 150% DPI without clipping Personalisation",
      not clip_errs, clip_errs)

# ---- M-132: Pure Black (#000000) in SWATCHES with subtle dark-mode border + Window frames live on-the-fly
check("M-132 Pure Black #000000 is in iconlook.SWATCHES", iconlook.SWATCHES[-1] == "#000000")
aw = accentpage.AccentWidget(win)
aw.show()
qapp.processEvents()
blk = aw.swatches.get("#000000")
check("M-132 AccentWidget has #000000 swatch", blk is not None)
if blk is not None:
    pos = aw.grid.getItemPosition(aw.grid.indexOf(blk))[:2]
    last_36 = aw.swatches[iconlook.SWATCHES[35]]
    check("M-132 Pure Black #000000 sits in right-hand column of row 3 without row 4 or overlap",
          aw.grid.rowCount() == 4 and pos == (3, accentpage.COLS + 1)
          and blk.y() == last_36.y() and blk.x() >= last_36.x() + accentpage.SWATCH + 8,
          (aw.grid.rowCount(), pos, last_36.geometry(), blk.geometry()))
    img = blk.grab().toImage()
    dpr_b = img.devicePixelRatio()
    edge = QColor(img.pixel(0, int((accentpage.SWATCH // 2) * dpr_b))).name()
    mid = QColor(img.pixel(int((accentpage.SWATCH // 2) * dpr_b), int((accentpage.SWATCH // 2) * dpr_b))).name()
    check("M-132 Pure Black swatch has subtle visible border in dark mode",
          edge != "#000000" and mid == "#000000", (edge, mid))
aw.close()

# ---- M-134: Window frames palette target combines title_follow_accent + title_active in ONE call
aw2 = accentpage.AccentWidget(None)
aw2.set_target("frames")
n0 = len(calls())
aw2.swatches["#e81123"].click()
frames_calls = [c for c in calls()[n0:] if c.startswith("nfua-frames --set")]
check("M-134 swatch combines title_follow_accent + title_active into ONE --set call",
      frames_calls == ["nfua-frames --set title_follow_accent false title_active #e81123"], frames_calls)
n0 = len(calls())
aw2.reset.click()
frames_reset_calls = [c for c in calls()[n0:] if c.startswith("nfua-frames --set")]
check("M-134 reset combines title_follow_accent + title_active default into ONE --set call",
      frames_reset_calls == ["nfua-frames --set title_follow_accent false title_active default"], frames_reset_calls)
n0 = len(calls())
aw2.follow_btn.click()
frames_follow_calls = [c for c in calls()[n0:] if c.startswith("nfua-frames --set")]
check("M-134 follow uses ONE --set title_follow_accent true call",
      frames_follow_calls == ["nfua-frames --set title_follow_accent true"], frames_follow_calls)

# ---- M-133: Taskbar Reset to default vs Follow accent
aw2.set_target("taskbar")
check("M-133 initially default (accent=False): Follow enabled, Reset disabled",
      aw2.follow_btn.isEnabled() and not aw2.reset.isEnabled())
n0 = len(calls())
aw2.follow_btn.click()
tb_follow_calls = [c for c in calls()[n0:] if c.startswith("nfua-taskbar --set")]
tb_s = json.loads(open(W + "/hooks/nfua-taskbar.json").read())["settings"]
check("M-133 Follow accent sets accent=true & colors.accent=null; Reset enabled, Follow disabled",
      tb_s["accent"] is True and tb_s["colors.accent"] is None
      and not aw2.follow_btn.isEnabled() and aw2.reset.isEnabled(), (tb_s, tb_follow_calls))
n0 = len(calls())
aw2.reset.click()
tb_reset_calls = [c for c in calls()[n0:] if c.startswith("nfua-taskbar --set")]
tb_s2 = json.loads(open(W + "/hooks/nfua-taskbar.json").read())["settings"]
check("M-133 Reset to default sets accent=false & colors.accent=null; Follow enabled, Reset disabled",
      tb_s2["accent"] is False and tb_s2["colors.accent"] is None
      and aw2.follow_btn.isEnabled() and not aw2.reset.isEnabled(), (tb_s2, tb_reset_calls))

# ---- M-135 & M-132 on-the-fly Window frames & Start menu
check("M-135 Start page renamed to 'Start menu'", reg.find("start").title == "Start menu")
win.open_page("start")
qapp.processEvents()
cat_iw = win.widget_for("start.category_icons")
check("M-135 Start menu exposes All Programs category icons",
      cat_iw is not None and cat_iw.control.currentData() == "multi")
cat_iw.control.setCurrentIndex(cat_iw.control.findData("nfua"))
cat_iw.control.activated.emit(cat_iw.control.currentIndex())
qapp.processEvents()
check("M-135 category_icons writes through startmenu --set",
      json.loads(open(W + "/hooks/startmenu.json").read())["settings"]["category_icons"] == "nfua")

win.open_page("window-frames")
qapp.processEvents()
bs_iw = win.widget_for("frames.button_style")
bside_iw = win.widget_for("frames.button_side")
align_iw = win.widget_for("frames.title_alignment")
check("M-135 Title bar buttons dropdown widened with AdjustToContents",
      bs_iw.control.objectName() == "widecombo"
      and bs_iw.control.sizeAdjustPolicy() == QComboBox.SizeAdjustPolicy.AdjustToContents
      and bs_iw.control.width() > 250, (bs_iw.control.width(), bs_iw.control.sizeHint().width()))
check("M-135 Left preset label has no 'CHM|'",
      bside_iw.control.itemText(bside_iw.control.findData("left")) == "Left (title centred)",
      [bside_iw.control.itemText(i) for i in range(bside_iw.control.count())])
n0 = len(calls())
align_iw.control.setCurrentIndex(align_iw.control.findData("right"))
align_iw.control.activated.emit(align_iw.control.currentIndex())
qapp.processEvents()
check("M-132 Title alignment applies immediately without 200 ms wait",
      "nfua-frames --set title_alignment right" in calls()[n0:]
      and json.loads(open(W + "/hooks/nfua-frames.json").read())["settings"]["title_alignment"] == "right",
      calls()[n0:])
win.close()

# ---- M-126: UID-0 and non-same-UID ancestor boundary
class _St:
    def __init__(self, uid):
        self.st_uid = uid

np_dir = os.path.join(W, "m126_proc")
for pnum, ppnum, envb in ((100, 90, b"HOME=/home/u\0"), (90, 10, b"PATH=/usr/bin\0"), (10, 1, b"ROOT=1\0")):
    os.makedirs(os.path.join(np_dir, str(pnum)), exist_ok=True)
    fixtures.w(os.path.join(np_dir, str(pnum), "environ"), envb.decode("latin1"))
    fixtures.w(os.path.join(np_dir, str(pnum), "stat"), "%d (x) S %d %d 1\n" % (pnum, ppnum, pnum))

def _deny_10(path, mode="r"):
    if path.endswith("/10/environ"):
        raise PermissionError("denied")
    return open(path, mode)

check("M-126 netedit allows UID-0 ancestor boundary",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(0), open_fn=_deny_10) is False)

# ---- M-152: run.py offscreen launch smoke test (--list-pages --json, --status, and full window launch + QUIT)
r_list = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--list-pages", "--json"],
                        capture_output=True, text=True, timeout=20)
check("M-152 run.py --list-pages --json works offscreen",
      r_list.returncode == 0 and any(e["name"] == "start" and e["title"] == "Start menu" for e in json.loads(r_list.stdout)),
      r_list.stderr[-300:])

r_stat = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"],
                        capture_output=True, text=True, timeout=20)
check("M-152 run.py --status works offscreen", r_stat.returncode == 0 and "running" in r_stat.stdout, r_stat.stderr)

proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py"), "--page", "home"],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
sock_path = os.environ["NFUA_SETTINGS_SERVER"]
import socket, time  # noqa: E402
ready = False
for _ in range(50):
    if os.path.exists(sock_path):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.connect(sock_path)
                s.sendall(b"PING\n")
                if s.recv(128).startswith(b"OK"):
                    ready = True
                    break
        except OSError:
            pass
    time.sleep(0.1)
if ready:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(sock_path)
        s.sendall(b"QUIT\n")
        _ = s.recv(128)
out_p, err_p = proc.communicate(timeout=15)
check("M-152 run.py launches offscreen window cleanly and exits 0 on QUIT",
      ready and proc.returncode == 0, (ready, proc.returncode, err_p[-300:]))

shutil.rmtree(W, ignore_errors=True)
print("wave_m132: %d checks, %s" % (PASS + FAIL, "ALL OK" if not FAIL else "%d failed" % FAIL))
testing.qt_exit(1 if FAIL else 0, threads=appmod.page_workers())
