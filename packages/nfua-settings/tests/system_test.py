#!/usr/bin/env python3
"""The classic System window on a private screen with a sandbox HOME (run by tests/all.sh).
Known values come from stand-in system files under $W/root (no program is run for them); one
read-only pass reads the real system and saves shots/system-classic.png."""
import json
import os
import re
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
R = W + "/root"
os.environ["NFUA_SETTINGS_ROOT"] = R
from fixtures import w  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def seed():
    core = "processor\t: %d\nmodel name\t: Test  CPU 9000 8-Core Processor\ncpu MHz\t\t: %s\n\n"
    w(R + "/proc/cpuinfo", core % (0, "3500.000") + core % (1, "3600.000") + core % (2, "3700.000"))
    w(R + "/proc/meminfo", "MemTotal:       32505856 kB\nMemFree:         1000000 kB\n")
    w(R + "/cmd/dmidecode-memory", "Memory Device\n\tSize: 16 GB\nMemory Device\n\tSize: No Module Installed\n"
                                   "Memory Device\n\tSize: 16384 MB\n\tVolatile Size: 16 GB\n")
    w(R + "/cmd/xfce4-session-version", "xfce4-session 4.20.4 (Xfce 4.20)\n")
    w(R + "/etc/hostname", "test-box\n")
    w(R + "/etc/machine-info", 'PRETTY_HOSTNAME="The test box"\n')
    w(R + "/etc/samba/smb.conf", "[global]\n   workgroup = LAB\n")
    w(R + "/etc/os-release", 'NAME="Testix"\nPRETTY_NAME="Testix 1.2 LTS"\n')
    w(R + "/proc/sys/kernel/osrelease", "9.9.9-test\n")
    w(R + "/etc/machine-id", "0123456789abcdef0123456789abcdef\n")
    w(R + "/proc/driver/nvidia/gpus/0000:01:00.0/information", "Model: \t\t Test GeForce 1\nIRQ: 5\n")
    w(R + "/proc/bus/input/devices", 'I: Bus=0003\nN: Name="Plain Mouse"\n\nN: Name="Some Keyboard"\n')
    os.makedirs(R + "/var/log/installer", exist_ok=True)
    t = time.mktime((2026, 3, 9, 12, 0, 0, 0, 0, -1))
    os.utime(R + "/var/log/installer", (t, t))


seed()
import sysinfo  # noqa: E402

# ---------------------------------------------------------------- the reader, known values
d = sysinfo.collect()
want = {"edition": "NFUA OS", "real": "Testix 1.2 LTS · Xfce 4.20 · Linux 9.9.9",
        "processor": "Test CPU 9000 8-Core Processor   3.60 GHz", "memory": "32.0 GB (31.0 GB usable)",
        "graphics": "Test GeForce 1", "pen": "No Pen or Touch Input is available for this Display",
        "name": "test-box", "full_name": "test-box", "description": "The test box", "workgroup": "LAB",
        "machine_id": "01234567…", "installed": "03/09/2026"}
for k, v in want.items():
    check("reader: %s" % k, d[k] == v, "%r != %r" % (d[k], v))
check("reader: system type is one of the Windows lines", "Operating System" in d["type"], d["type"])
w(R + "/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", "3400000\n")
check("clock: the cpufreq maximum wins when there is one", sysinfo.processor().endswith("   3.40 GHz"), sysinfo.processor())
os.remove(R + "/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
os.rename(R + "/cmd/dmidecode-memory", R + "/cmd/dm.off")
check("memory: modules not readable -> the usable figure alone", sysinfo.memory() == "31.0 GB", sysinfo.memory())
os.rename(R + "/cmd/dm.off", R + "/cmd/dmidecode-memory")
os.rename(R + "/etc/samba/smb.conf", R + "/etc/samba/off")
check("workgroup: none set -> WORKGROUP", sysinfo.workgroup() == "WORKGROUP")
os.rename(R + "/etc/samba/off", R + "/etc/samba/smb.conf")
w(R + "/proc/bus/input/devices", 'N: Name="Plain Mouse"\n\nN: Name="ELAN Touchscreen"\n')
check("pen and touch: a touch screen is reported", "ELAN Touchscreen" in sysinfo.pen_touch(), sysinfo.pen_touch())
w(R + "/proc/bus/input/devices", 'N: Name="Plain Mouse"\n')
os.rename(R + "/proc/cpuinfo", R + "/proc/off")
check("processor: unreadable -> said so, no invented name", sysinfo.processor() == "Not available")
os.rename(R + "/proc/off", R + "/proc/cpuinfo")
check("numbers use a decimal point", "," not in sysinfo.memory() and "," not in sysinfo.processor())

# ---------------------------------------------------------------- the window
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import classic  # noqa: E402
import store  # noqa: E402
import wire  # noqa: E402

qapp = classic.make_app()
started = []
classic.start = lambda cmd: started.append(list(cmd)) or True


def pump(ms=60):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(widget.width() // 4 or 3, widget.height() // 2))
    pump()


run_py = os.path.join(ROOT, "run.py")
win = classic.SystemWindow()
win.show()
pump(200)
check("window title is System", win.windowTitle() == "System")
check("own icon (not the Settings gear)", not win.windowIcon().isNull() and
      win.windowIcon().pixmap(32, 32).toImage() != __import__("app").app_icon().pixmap(32, 32).toImage())
check("heading", win.title.text() == "View basic information about your computer")
check("breadcrumb", [c.text() for c in win.crumbs] == ["Control Panel", "System and Security", "System"])
check("search box", win.search.placeholderText() == "Search Control Panel")
check("arrows are drawn inactive", all(not g.isEnabled() for g in win.arrows))
for k in ("processor", "memory", "graphics", "pen", "name", "full_name", "description", "workgroup",
          "machine_id", "installed", "edition"):
    check("shown: %s" % k, win.values[k].text() == want[k], win.values[k].text())
check("shown: the real system under the edition", win.values["real"].text() == "Based on " + want["real"], win.values["real"].text())
check("licence instead of activation: free, the two licences, nothing to activate",
      "activated" not in win.values["activation"].text().lower() and "Unlicense" in win.values["activation"].text()
      and "CC0" in win.values["activation"].text() and "nothing to activate" in win.values["activation"].text() and
      not any("Product ID" in lab.text() for lab in win.findChildren(classic.QLabel)))
# ---- the NFUA art: the user's logo and shield, drawn from their exact files; no old brand word on the page
import brandart  # noqa: E402
from PyQt6.QtGui import QImage, QRegion  # noqa: E402
from PyQt6.QtWidgets import QLabel, QWidget  # noqa: E402


def _same(a, b):
    a = a.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    b = b.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return a.size() == b.size() and a.constBits().asstring(a.sizeInBytes()) == b.constBits().asstring(b.sizeInBytes())


def _render(widget):
    d = widget.devicePixelRatioF()
    img = QImage(int(widget.width() * d), int(widget.height() * d), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    img.setDevicePixelRatio(d)
    widget.render(img, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    return img, d


img, d = _render(win.logo)
dev = int(round(classic.NfuaLogo.BOX * d))
top = int(round(((win.logo.height() - classic.NfuaLogo.BOX) // 2) * d))
check("the logo is the user's %d px file, pixel for pixel, at its place" % dev,
      dev in brandart.logo_files() and _same(img.copy(int(round(2 * d)), top, dev, dev), QImage(brandart.logo_files()[dev])))
check("a device size without its own file comes from the 540 master scaled once (81 px at 1.5x)",
      brandart.logo_pixmap(54, 1.5).width() == 81 and brandart.logo_pixmap(54, 1.0).toImage() == QImage(brandart.logo_files()[54]).convertToFormat(brandart.logo_pixmap(54, 1.0).toImage().format()))
ink = {"#%06x" % (img.pixel(x, y) & 0xffffff) for x in range(int(win.logo.width() * d) - 200, int(win.logo.width() * d))
       for y in range(img.height()) if (img.pixel(x, y) >> 24) == 255}
check("the wordmark NFUA OS beside it in the logo's colour #38bdf8", "#38bdf8" in ink, str(sorted(ink)[:6]))
sh = [ln.shield for ln in win.findChildren(classic.Link) if ln.shield is not None]
lone = classic.Shield()                       # an enabled one (the page's may be faded: no program in the sandbox)
lone.resize(16, 16)
simg, sd = _render(lone)
check("the shields are the user's shield p0 (its %d px file, pixel for pixel)" % int(16 * sd),
      len(sh) == 5 and _same(simg, QImage(brandart.shield_files()[int(16 * sd)])), str(len(sh)))
texts = " ".join(l.text() for l in win.findChildren(QLabel)) + " " + " ".join(ln.label.text() for ln in win.findChildren(classic.Link))
check("no Windows / Microsoft word on the page", not re.search(r"\b(Windows|Microsoft)\b", texts), texts[:300])
check("the edition section is named after the system", "NFUA OS edition" in texts)

check("left pane links in order", [ln.label.text() for ln in win.findChildren(classic.Link)][:5] ==
      ["Control Panel Home", "Device Manager", "Remote settings", "System protection", "Advanced system settings"])
check("shields on the four tasks and on Change settings",
      all(win.links[k].shield is not None for k in ("device", "remote", "protection", "advanced", "change")) and
      win.links["home"].shield is None and win.links["security"].shield is None)

# links: alive only with a target
check("sandbox: no Device Manager yet", store.tool("nfua-devmgr") is None, str(store.tool("nfua-devmgr")))
for k in ("device", "remote", "security", "perfinfo", "syscheck"):
    ln = win.links[k]
    check("no target -> drawn disabled: %s" % k, not ln.alive() and not ln.isEnabled() and
          classic.C["text_disabled"] in ln.label.styleSheet() and ln.cursor().shape() != Qt.CursorShape.PointingHandCursor)
    click(ln)
check("a disabled link starts nothing", started == [], str(started))
check("no bench history yet -> rating unavailable", "not available" in win.values["rating"].text())
check("pre-run PerfIndexCard has no summary and starts nothing without nfua-bench",
      win.perf_card.summary is None and not win.perf_card._alive)
click(win.perf_card)
check("clicking disabled PerfIndexCard starts nothing", started == [], str(started))
ln = win.links["home"]
del started[:]
click(ln)
check("link Control Panel Home -> the classic Control Panel's home", ln.isEnabled() and
      started == [["/usr/bin/python3", run_py, "--control", "home"]], str(started))
for k, page in (("protection", "storage"), ("advanced", "about"), ("change", "about")):
    ln = win.links[k]
    del started[:]
    click(ln)
    check("link %s -> Settings page %s" % (k, page), ln.isEnabled() and
          started == [["/usr/bin/python3", run_py, "--page", page]], str(started))
ev = W + "/ev.py"
w(ev, "print('ev')\n")
w(os.environ["HOME"] + "/.local/share/applications/nfua-eventviewer.desktop",
  "[Desktop Entry]\nType=Application\nName=Event Viewer\nExec=/usr/bin/python3 %s %%u\n" % ev)
sec_py = W + "/sec.py"
w(sec_py, "print('sec')\n")
w(R + "/usr/share/applications/nfua-security.desktop",
  "[Desktop Entry]\nType=Application\nName=NFUA Security\nExec=/usr/bin/python3 %s\n" % sec_py)
bench = os.environ["HOME"] + "/.local/bin/nfua-bench"
w(bench, "#!/bin/sh\nexit 0\n", 0o755)
syscheck = os.environ["HOME"] + "/.local/bin/nfua-syscheck"
w(syscheck, "#!/bin/sh\nexit 0\n", 0o755)
w(os.environ["HOME"] + "/.local/share/nfua/bench/history.json",
  json.dumps({"format": 1, "runs": [{"total_points": 28400, "tier": "Master"}]}))
dm = os.environ["HOME"] + "/.local/bin/nfua-devmgr"
w(dm, "#!/bin/sh\nexit 0\n", 0o755)
win2 = classic.SystemWindow()
win2.show()
pump(150)
check("Rating row reads legacy v2.0 bench history.json", win2.values["rating"].text() == "28,400 · Master", win2.values["rating"].text())
check("read_bench_rating preserves legacy v2.0 (points, tier) tuple",
      classic.read_bench_rating() == (28400, "Master"), str(classic.read_bench_rating()))
leg_sum = classic.read_bench_summary()
check("read_bench_summary marks legacy v2.0 with is_v3=False and maps tier_id/color",
      leg_sum is not None and leg_sum["is_v3"] is False and leg_sum["points"] == 28400 and leg_sum["tier"] == "Master"
      and bool(leg_sum["tier_id"]) and leg_sum["color"].startswith("#"), str(leg_sum))
check("swapped Rating row order: link comes before #ratingbadge",
      win2.links["rating_link"].x() < win2.values["rating"].x()
      and win2.values["rating"].objectName() == "ratingbadge"
      and win2.values["rating"].pixmap().isNull(),
      (win2.links["rating_link"].geometry(), win2.values["rating"].geometry()))
del started[:]
click(win2.perf_card)
check("clicking PerfIndexCard launches nfua-bench",
      win2.perf_card._alive and started == [[bench]], str(started))
del started[:]
click(win2.links["device"])
check("Device Manager -> the installed nfua-devmgr", win2.links["device"].isEnabled() and started == [[dm]], str(started))
import pages  # noqa: E402
about = [it for it in pages.registry().pages["about"].build() if it.key == "device-manager"]
check("About page: Device Manager link when it is installed", len(about) == 1 and about[0].kind == "link")
del started[:]
click(win2.links["security"])
check("Security and Maintenance -> nfua-security (found in /usr/share/applications)",
      win2.links["security"].isEnabled() and started == [["/usr/bin/python3", sec_py]], str(started))
del started[:]
click(win2.links["perfinfo"])
check("See also: Performance Information and Tools -> nfua-bench",
      win2.links["perfinfo"].isEnabled() and started == [[bench]], str(started))
del started[:]
click(win2.links["rating_link"])
check("Rating link -> NFUA Performance Index (nfua-bench)",
      win2.links["rating_link"].isEnabled() and started == [[bench]], str(started))
del started[:]
click(win2.links["syscheck"])
check("See also: System Check -> nfua-syscheck",
      win2.links["syscheck"].isEnabled() and started == [[syscheck]], str(started))
check("desktop_exec finds Event Viewer launcher", classic.desktop_exec("nfua-eventviewer") == ["/usr/bin/python3", ev])
os.remove(ev)
check("a launcher whose program is gone gives no target", classic.desktop_exec("nfua-eventviewer") is None)
win2.close()

# ---- NFUA-IDX v3.0 history.json, tier assets, PerfIndexCard + light/dark themes
import look  # noqa: E402
from nfua_common import theme as _theme  # noqa: E402
with open(os.path.join(ROOT, "assets", "tiers", "tiers.json"), encoding="utf-8") as _tf:
    tiers_meta = json.load(_tf)["tiers"]
check("all 7 tier icons exist and load at 104 px (1x and 2x)",
      len(tiers_meta) == 7 and all(
          classic.tier_pixmap(t["id"], 104, 1.0) is not None
          and classic.tier_pixmap(t["id"], 104, 2.0).width() == 208
          for t in tiers_meta))

w(os.environ["HOME"] + "/.local/share/nfua/bench/history.json",
  json.dumps({"format": 1, "runs": [
      {"total_elo": 3050},
      {"total_elo": "bad"},
      {"total_elo": float("nan")},
  ]}, allow_nan=True))
min_sum = classic.read_bench_summary()
check("v3.0 minimal entry skips trailing corrupt/non-finite entries and auto-resolves Supercomputer",
      min_sum is not None and min_sum["is_v3"] is True and min_sum["elo"] == 3050
      and min_sum["tier"] == "Supercomputer" and min_sum["tier_id"] == "supercomputer"
      and min_sum["color"] == "#F5B700" and min_sum["highlight"] == "#FFE066"
      and min_sum["top_pct_label"].startswith("Top "), str(min_sum))

w(os.environ["HOME"] + "/.local/share/nfua/bench/history.json",
  json.dumps({"format": 1, "runs": [
      {"total_elo": 2634, "world_label": "Top 13% globally", "world_percentile": float("nan")},
  ]}, allow_nan=True))
wl_sum = classic.read_bench_summary()
check("world_label accepted and non-finite world_percentile falls back cleanly",
      wl_sum is not None and wl_sum["top_pct_label"] == "Top 13% globally"
      and wl_sum["world_percentile"] > 0.0, str(wl_sum))

w(os.environ["HOME"] + "/.local/share/nfua/bench/history.json",
  json.dumps({"format": 1, "runs": [
      {"total_points": 28400, "tier": "Master"},
      {"index_version": "NFUA-IDX v3.0", "total_elo": 2634, "tier": "Gaming PC",
       "tier_id": "gaming-pc", "world_percentile": 14},
  ]}))
v3_sum = classic.read_bench_summary()
check("read_bench_rating returns (elo, tier) for v3.0 entry",
      classic.read_bench_rating() == (2634, "Gaming PC"), str(classic.read_bench_rating()))
check("read_bench_summary returns full v3.0 metadata",
      v3_sum == {"elo": 2634, "points": 2634, "tier": "Gaming PC", "tier_id": "gaming-pc",
                 "color": "#E879F9", "highlight": "#F5D0FE", "world_percentile": 14.0,
                 "top_pct_label": "Top 14% in the world", "is_v3": True}, str(v3_sum))

win_v3 = classic.SystemWindow()
win_v3.show()
pump(200)
check("v3.0 Rating badge shows Elo · Tier", win_v3.values["rating"].text() == "2,634 · Gaming PC",
      win_v3.values["rating"].text())
check("v3.0 swapped Rating row: link before #ratingbadge",
      win_v3.links["rating_link"].x() < win_v3.values["rating"].x()
      and abs(win_v3.links["rating_link"].geometry().center().y()
              - win_v3.values["rating"].geometry().center().y()) <= 4)
check("v3.0 #ratingbadge is text-only with tier border",
      win_v3.values["rating"].objectName() == "ratingbadge"
      and win_v3.values["rating"].pixmap().isNull()
      and "#E879F9" in win_v3.values["rating"].styleSheet())
cimg_dark, _cd = _render(win_v3.perf_card)
dark_cols = {"#%06x" % (cimg_dark.pixel(x, y) & 0xffffff)
             for x in range(0, cimg_dark.width(), 2) for y in range(0, cimg_dark.height(), 2)}
check("v3.0 PerfIndexCard renders dark card with tier color and gold highlight",
      len(dark_cols) >= 12 and "#e879f9" in dark_cols and "#ffe066" in dark_cols,
      str(sorted(dark_cols)[:10]))
del started[:]
click(win_v3.perf_card)
check("clicking v3.0 PerfIndexCard launches nfua-bench", started == [[bench]], str(started))

os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
win_v3.grab().save(os.path.join(ROOT, "shots", "system-classic-v3.png"))
for narrow_w, narrow_h in ((900, 640), (720, 480)):
    win_v3.resize(narrow_w, narrow_h)
    pump(120)
    vp = win_v3.scroll.viewport()
    card_right = win_v3.perf_card.mapTo(vp, win_v3.perf_card.rect().topRight()).x()
    check("no right-edge clipping of PerfIndexCard at %dx%d" % (narrow_w, narrow_h),
          card_right <= vp.width() and win_v3.perf_card.width() >= win_v3.perf_card.MIN_W,
          "card_right=%d vp_w=%d card_w=%d" % (card_right, vp.width(), win_v3.perf_card.width()))
win_v3.resize(win_v3.sizeHint())
pump(100)
look.apply("light", qapp, palette=True)
pump(150)
cimg_light, _cl = _render(win_v3.perf_card)
light_cols = {"#%06x" % (cimg_light.pixel(x, y) & 0xffffff)
              for x in range(0, cimg_light.width(), 2) for y in range(0, cimg_light.height(), 2)}
check("v3.0 PerfIndexCard switches cleanly to light mode",
      "#f4f5f9" in light_cols and "#8a5a00" in light_cols and len(light_cols) >= 12,
      str(sorted(light_cols)[:10]))
win_v3.grab().save(os.path.join(ROOT, "shots", "system-classic-v3-light.png"))
for mode_name in ("dark", "light"):
    look.apply(mode_name, qapp, palette=True)
    for t in tiers_meta:
        s_tier = {"elo": max(100, t["elo_min"]), "points": max(100, t["elo_min"]), "tier": t["name"],
                  "tier_id": t["id"], "color": t["color"], "highlight": t["highlight"],
                  "world_percentile": 14.0, "top_pct_label": "Top 14% in the world", "is_v3": True}
        qss = classic._rating_badge_sheet(s_tier)
        bg_m = re.search(r"background:(#[0-9a-fA-F]{6})", qss)
        fg_m = re.search(r"color:(#[0-9a-fA-F]{6})", qss)
        check("badge contrast >= 7.0 in %s for %s" % (mode_name, t["id"]),
              bg_m and fg_m and _theme.contrast(fg_m.group(1), bg_m.group(1)) >= 7.0, qss)
look.apply("dark", qapp, palette=True)
pump(100)
win_v3.close()

os.remove(dm)
os.remove(sec_py)
os.remove(bench)
os.remove(syscheck)
os.remove(R + "/usr/share/applications/nfua-security.desktop")
os.remove(os.environ["HOME"] + "/.local/share/nfua/bench/history.json")
sp = os.environ["HOME"] + "/.local/bin/nfua-sysprop"
w(sp, "#!/bin/sh\nexit 0\n", 0o755)
win3 = classic.SystemWindow()
win3.show()
pump(150)
for k, tab in (("remote", "remote"), ("protection", "protection"), ("advanced", "advanced"), ("change", "name")):
    del started[:]
    click(win3.links[k])
    check("System Properties installed: %s -> nfua-sysprop --tab %s" % (k, tab), win3.links[k].isEnabled() and
          started == [[sp, "--tab", tab]] and win3.links[k].toolTip().startswith("Open System Properties"),
          "%s %s" % (started, win3.links[k].toolTip()))
win3.close()
os.remove(sp)
check("About page: no Device Manager link without the program",
      not [it for it in pages.registry().pages["about"].build() if it.key == "device-manager"])

del started[:]
win.search.setText("clipboard")
QTest.keyClick(win.search, Qt.Key.Key_Return)
pump()
check("search: Enter opens the first matching Settings page",
      started == [["/usr/bin/python3", run_py, "--page", "clipboard"]], str(started))
del started[:]
win.search.setText("zzqqxx")
QTest.keyClick(win.search, Qt.Key.Key_Return)
pump()
check("search: no match starts nothing", started == [])

# values are re-read on demand
w(R + "/etc/hostname", "renamed-box\n")
win.reload()
pump()
check("reload reads the system again", win.values["name"].text() == "renamed-box")
w(R + "/etc/hostname", "test-box\n")

# the window keeps its place
win.resize(900, 560)
win.move(60, 50)
pump(400)
win.close()
pump()
check("place saved under its own keys", store.own_get("system_geometry")[2:] == [900, 560] and
      store.own_get("geometry") is None, str(store.own_get("system_geometry")))
win3 = classic.SystemWindow()
check("place restored", (win3.width(), win3.height()) == (900, 560))
store.own_set("system_geometry", [9000, 9000, 900, 560])
win4 = classic.SystemWindow()
scr = qapp.primaryScreen().availableGeometry()
check("a window saved on a gone screen comes back on screen",
      scr.contains(win4.geometry()), "%s in %s" % (win4.geometry(), scr))

# ---------------------------------------------------------------- one read-only pass on the real system
del os.environ["NFUA_SETTINGS_ROOT"]
live = sysinfo.collect()
check("live: processor with its clock", re.search(r"\S   \d+\.\d\d GHz$", live["processor"]) is not None, live["processor"])
check("live: memory", re.match(r"^\d+\.\d GB( \(\d+\.\d GB usable\))?$", live["memory"]) is not None, live["memory"])
check("live: computer name", live["name"] == os.uname().nodename, live["name"])
import re as _re  # noqa: E402
check("live: real system line", "Linux " + _re.sub(r"-[a-z][a-z0-9]*$", "", os.uname().release) in live["real"]
      and " · " in live["real"], live["real"])
store.own_set("system_geometry", None)
store.own_set("system_maximized", False)
shot = classic.SystemWindow()
shot.resize(shot.sizeHint())
shot.show()
pump(400)
os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
check("screenshot saved", shot.grab().save(os.path.join(ROOT, "shots", "system-classic.png")))
shot.close()
os.environ["NFUA_SETTINGS_ROOT"] = R
print("live system: %s | %s | %s" % (live["processor"], live["memory"], live["real"]))

# ---------------------------------------------------------------- the command line (own single instance)
run = [sys.executable, run_py]
sock = wire.SYS_SOCK
assert sock.startswith(W + "/"), sock


def windows():
    return subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^System$"], capture_output=True, text=True).stdout.split()


def status(*more):
    return json.loads(subprocess.run(run + list(more) + ["--status"], capture_output=True, text=True,
                                     timeout=10).stdout or "{}")


check("--system --status when not running", status("--system").get("running") is False)
first = subprocess.Popen(run + ["--system"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
for _ in range(100):
    if os.path.exists(sock) and windows():
        break
    time.sleep(0.1)
time.sleep(0.4)
check("--system opens one window named System", len(windows()) == 1 and first.poll() is None, str(windows()))
cls = subprocess.run(["xprop", "-id", windows()[0], "WM_CLASS"], capture_output=True, text=True).stdout if windows() else ""
check("its window class is nfua-settings-system (own taskbar button)", "nfua-settings-system" in cls.lower(), cls)
t0 = time.time()
r = subprocess.run(run + ["--system"], capture_output=True, text=True, timeout=10)
check("a second call hands over and exits", r.returncode == 0 and time.time() - t0 < 2 and first.poll() is None and
      len(windows()) == 1, "%s %s %s" % (r.returncode, r.stderr, windows()))
st = status("--system")
check("--system --status of the running window", st.get("running") is True and st.get("pid") == first.pid and
      st.get("visible") is True and st.get("page") == "system-classic", str(st))
check("the main Settings window is a separate instance (not running)", status().get("running") is False)
r = subprocess.run(run + ["--page", "about", "--list-pages"], capture_output=True, text=True, timeout=10)
check("--page about is still the modern About page", "about" in r.stdout and "About" in r.stdout)
subprocess.run(run + ["--system", "--quit"], timeout=10)
try:
    first.wait(5)
except subprocess.TimeoutExpired:
    first.kill()
check("--system --quit ends it", first.returncode == 0 and not windows(), str(first.returncode))
two = [subprocess.Popen(run + ["--system"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(2)]
end = time.time() + 15
while time.time() < end and sum(p.poll() is None for p in two) != 1:
    time.sleep(0.1)
time.sleep(0.6)
check("two starts at once leave one window", sum(p.poll() is None for p in two) == 1 and len(windows()) == 1 and
      [p.returncode for p in two if p.poll() is not None] == [0], "%s %s" % ([p.returncode for p in two], windows()))
subprocess.run(run + ["--system", "--quit"], timeout=10)
for p in two:
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill()

# ---- a test run never uses the real sudo (smartctl, dmidecode read through sudo -n)
keep_path = os.environ["PATH"]
os.environ["PATH"] = "/usr/bin:/bin"                  # only the real sudo on PATH
p_, why = store.sudo_for("smartctl")
check("a test run refuses the real sudo", p_ is None and "no real sudo" in why, str((p_, why)))
os.environ["PATH"] = keep_path
import storage  # noqa: E402
r = storage.smart("/dev/disk/by-id/real-disk-never")
check("SMART in a test without a stand-in sudo: not available, nothing run", "no real sudo" in (r.get("error") or "")
      or "not installed" in (r.get("error") or ""), str(r))
print("system: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
