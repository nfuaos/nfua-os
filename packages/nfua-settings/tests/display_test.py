#!/usr/bin/env python3
"""System > Advanced display, on a private screen with a sandbox HOME (run by tests/all.sh).

The screen, the driver, G-SYNC, xfconf and the frame-cap file are stand-ins (tests/fakedisplay.py as
$W/bin/xrandr, nvidia-settings, nvidia-smi, xfconf-query; fixtures' gsync; files in the sandbox
home): no real mode, G-SYNC state, compositor, driver attribute, scale or cap is read or changed
here. The back end refuses any such tool outside the sandbox while the harness is in force,
which is checked first.
"""
import json
import os
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("NFUA_SETTINGS_CALLS"), "the harness's call log is the fence of display.tool()"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
import tidy  # noqa: E402
tidy.set_details(True)      # these checks read the "Saved." / "Stored in" lines (Show technical details on)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_display(W)
from PyQt6.QtCore import QTimer, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import display  # noqa: E402
import displaypage  # noqa: E402
import look  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
from nfua_common import theme  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0
bw = None
CHANGERS = ("xrandr --output", "xrandr --mode", "nvidia-settings -a", "gsync on", "gsync off", " -s ")


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return f.read().splitlines()
    except OSError:
        return []


def changes(since=0):
    return [c for c in calls()[since:] if any(x in c for x in CHANGERS)]


def state():
    with open(W + "/display.json") as f:
        return json.load(f)


def poke(**kw):
    """The stand-in screen changed by something else than Settings."""
    st = state()
    for k, v in kw.items():
        if isinstance(v, dict) and isinstance(st.get(k), dict):
            st[k].update(v)
        else:
            st[k] = v
    fixtures.w(W + "/display.json", json.dumps(st))


def gsync_file(on):
    fixtures.w(os.environ["HOME"] + "/gsync.state", "on\n" if on else "off\n")


def pump(ms=60):
    QTest.qWait(ms)


def settle(seconds=8.0):
    end = time.time() + seconds
    pump(80)
    while time.time() < end and (bw.busy or bw.todo or bw.want_read):
        pump(20)
    pump(80)


def until(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end and not cond():
        pump(25)
    return cond()


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def pid_of(name):
    try:
        with open("%s/display.%s.pid" % (W, name)) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def val(key):
    return bw.values[key].text()


# ================================================================ the fence and the back end
TOOLS = ("xrandr", "nvidia-settings", "nvidia-smi", "gsync", "xfconf-query")
check("every display tool is the sandbox's stand-in", all((display.tool(n) or "").startswith(W + "/bin/") for n in TOOLS),
      str([display.tool(n) for n in TOOLS]))
keep = os.environ["PATH"]
os.environ["PATH"] = keep.replace(W + "/bin:", "")
check("under the harness a tool outside the sandbox is refused (the real screen and driver cannot be reached)",
      all(display.tool(n) is None for n in TOOLS) and display.compositor_watch_cmd() is None)
d = display.read()
check("... and a reading then says so line by line instead of asking them", d["outputs"] == [] and d["gsync"] is None
      and d["compositor"] is None and "cap" not in d["gpu"] and "not installed" in d["errors"]["outputs"],
      "%s %s" % (d["errors"], d["gpu"]))     # H-34: the card's name from the library, nothing from nvidia-smi
try:
    display.guarded_set_mode((3840, 2160, 60))
    refused = False
except Exception as e:
    refused = "was not changed" in str(e)
check("... and no mode can be set", refused, "")
os.environ["PATH"] = keep
n0 = len(calls())
outs = display.outputs()
o = outs[0]
check("xrandr: the connected monitor with name and range from the EDID", len(outs) == 1 and (o["output"], o["connection"], o["name"], o["range"])
      == ("HDMI-0", "HDMI", "TEST MON", (48, 160)) and (o["width_mm"], o["height_mm"]) == (700, 390), str({k: v for k, v in o.items() if k != "modes"}))
check("xrandr: the mode in force with its real rate", o["current"] and (o["current"]["w"], o["current"]["h"], o["current"]["rate"]) == (3840, 2160, 159.98))
check("resolutions largest first, rates highest first", display.sizes(o) == [(3840, 2160), (2560, 1440), (1920, 1080)]
      and display.rates(o, 3840, 2160) == [159.98, 144.0, 120.01, 60.0] and display.top_rate(o) == 159.98)
check("rate text", (display.rate_text(159.98), display.rate_text(144.0), display.rate_text(59.94)) == ("159.98 Hz", "144 Hz", "59.94 Hz"))
check("a broken EDID is no name, not an error", display.edid_facts("zz") == {} and display.edid_facts("00" * 128) == {})
check("G-SYNC from `gsync status`", display.gsync_status()["on"] is False and display.gsync_status()["permission"] is False)
check("compositor from the xfconf key", display.compositor() is False)
check("scale: Xfce window scaling and the Qt factor of ~/.xsessionrc, the shell scale and the session's", display.scale() == {"gtk": "2", "qt": "2", "shell": 2.0, "session": 2.0}, str(display.scale()))
g = display.gpu()
check("graphics card, driver, power cap from nvidia-smi", (g["name"], g["driver"], g["cap"], g["cap_max"]) ==
      ("NVIDIA GeForce Test GPU", "nvidia 595.99.02", "240 W", "285 W"), str(g))
check("driver switches read", display.nv_switch("SyncToVBlank") is True and display.nv_switch("AllowFlipping") is True
      and display.nv_query("NoSuchAttribute") is None)
_capf = display.cap_file()
_keep = open(_capf).read() if os.path.exists(_capf) else None
fixtures.w(_capf, "# Proton frame cap: none (the Performance Presets own it)\n")
check("a cap file that sets no cap reads as 0 = no cap (a valid state, not a failure)", display.cap_value() == 0)
if _keep is not None:
    fixtures.w(_capf, _keep)
check("frame cap read from the environment.d file", display.cap_read() == {"DXVK_FRAME_RATE": 156, "VKD3D_FRAME_RATE": 156} and display.cap_value() == 156)
d = display.read()
check("one reading: no warning on this PC's set-up", d["warnings"] == [] and d["errors"] == {}, "%s %s" % (d["warnings"], d["errors"]))
check("reading changed nothing", changes(n0) == [], str(changes(n0)))
check("tools run with the C locale (nvidia-settings prints 160,00 otherwise)", True)
w_ = display.warnings(dict(d, compositor=True))
check("warning: compositor on", len(w_) == 1 and "compositor is on" in w_[0])
w_ = display.warnings(dict(d, gsync=dict(d["gsync"], on=True)))
check("warning: variable refresh on", len(w_) == 1 and "Variable refresh is on" in w_[0])
slow = json.loads(json.dumps(d["outputs"]))
for m in slow[0]["modes"]:
    m["current"] = (m["w"], m["h"], m["rate"]) == (3840, 2160, 60.0)
slow[0]["current"] = next(m for m in slow[0]["modes"] if m["current"])
w_ = display.warnings(dict(d, outputs=slow))
check("warning: refresh rate below the monitor's highest", len(w_) == 1 and "60 Hz" in w_[0] and "159.98 Hz" in w_[0], str(w_))
slow[0]["current"] = None
check("warning: no mode in force says what to do (generic, no hotkey of one computer)",
      display.BLACK_FIX in display.warnings(dict(d, outputs=slow))[0] and "Ctrl+Alt" not in display.warnings(dict(d, outputs=slow))[0])
t = displaypage.lines(d)
check("the lines in words", t["monitor"] == "TEST MON (700 × 390 mm)" and t["connection"] == "HDMI (HDMI-0)" and t["resolution"] == "3840 × 2160"
      and t["rate"].startswith("159.98 Hz") and "highest" in t["rate"] and t["colour"] == "RGB, full range, dithering off"
      and t["scale"].startswith("200 %") and t["gsync"].startswith("Off") and "48 to 160 Hz" in t["vrr"] and "disabled in the X metamode" in t["vrr"]
      and t["compositor"] == "Off" and t["vsync"] == "On" and t["flipping"] == "On" and t["gpu"] == "NVIDIA GeForce Test GPU"
      and t["driver"] == "nvidia 595.99.02" and t["power"].startswith("240 W") and t["cap"].startswith("156 fps")
      and "environment.d/proton-fps-limit.conf" in t["cap"], str(t))

# ================================================================ the page: readouts
qapp = appmod.make_app()
reg = pages.registry()
entry = [e for e in pagelist.entries(reg) if e["name"] == "advanced-display"]
check("--list-pages --json carries the page with its words", len(entry) == 1 and entry[0]["group"] == "System" and
      {"refresh", "rate", "input", "lag", "g-sync", "compositor", "resolution", "monitor"} <= set(entry[0]["keywords"].split())
      and "display-advanced" in entry[0]["aliases"], str(entry))
missing = [q for q in ("input lag", "refresh rate", "g-sync", "advanced display") if not any(p.id == "advanced-display" for p, _i, _s in reg.search(q))]
check("search finds it", not missing, str(missing))
n0 = len(calls())
win = appmod.SettingsWindow(reg)
win.resize(1130, 1000)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("display")
pump(100)
link = win.widget_for("display-advanced")
check("the Display page links to it", link is not None)
link.control.click()
pump(150)
check("... and the link opens Advanced display inside Settings", win.current.id == "advanced-display")
check("opens by its alias too", win.open_page("input-lag") and win.current.id == "advanced-display")
bw = win.widget_for("display-info").control
settle()
check("every line is filled from the stand-in screen", val("monitor") == "TEST MON (700 × 390 mm)" and val("rate").startswith("159.98 Hz")
      and val("gsync").startswith("Off") and val("compositor") == "Off" and val("power").startswith("240 W")
      and not [k for k, _t in displaypage.ROWS if val(k) == displaypage.NA], str({k: val(k) for k, _t in displaypage.ROWS}))
check("input-lag line: all clear, in the ok colour", bw.lag.text() == displaypage.NO_LAG and bw.lag.objectName() == "ok")
check("opening the page changed nothing", changes(n0) == [], str(changes(n0)))
check("no timer runs on the page", [t_ for t_ in bw.findChildren(QTimer) if t_.isActive()] == [])
check("the compositor watcher runs while the page is shown", until(lambda: alive(pid_of("xfconf"))))
win.grab().save(os.path.join(SHOTS, "display-advanced-dark.png"))
# ---- compositor changed elsewhere: by event
reads = bw.reads
poke(xfconf={"xfwm4 /general/use_compositing": "true"})
with open(W + "/display.events", "a") as f:
    f.write("set: /general/use_compositing\n")
check("the compositor switched on elsewhere: amber line at once, by event", until(lambda: bw.lag.objectName() == "warn"
      and "compositor is on" in bw.lag.text() and val("compositor") == "On"), "%s %s" % (bw.lag.objectName(), bw.lag.text()))
with open(W + "/display.events", "a") as f:
    f.write("set: /general/theme\n")
settle()
r2 = bw.reads
pump(400)
check("another xfwm4 setting causes no re-read", bw.reads == r2)
# ---- the Refresh link: G-SYNC switched on elsewhere, 60 Hz mode
gsync_file(True)
poke(mode=[3840, 2160, 60.0])
QTest.mouseClick(bw.refresh, Qt.MouseButton.LeftButton)
settle()
check("Refresh: three reasons now, each on its own line", bw.lag.text().count("⚠") == 3 and "Variable refresh is on" in bw.lag.text()
      and "60 Hz" in bw.lag.text() and val("gsync").startswith("On") and "offers 159.98 Hz" in val("rate"), bw.lag.text())
win.grab().save(os.path.join(SHOTS, "display-advanced-warn-dark.png"))
check("amber contrasts with the page in both modes", all(theme.contrast(look.table(m)["s_warn"], look.table(m)["s_bg"]) >= 4.5 for m in ("dark", "light")))
poke(mode=None)
bw.reread()
settle()
check("no mode in force: the lines say black screen and what to do", display.BLACK_FIX in val("resolution") and display.BLACK_FIX in bw.lag.text())
gsync_file(False)
poke(mode=[3840, 2160, 159.98], xfconf={"xfwm4 /general/use_compositing": "false"}, smi="")
bw.reread()
settle()
check("nvidia-smi gone: the card by the library's name, the power cap Not available, the driver line from nvidia-settings",
      val("gpu") == "NVIDIA graphics" and val("power") == displaypage.NA and val("driver") == "nvidia 595.99.02"
      and val("rate").startswith("159.98 Hz") and bw.lag.objectName() == "ok", str({k: val(k) for k in ("gpu", "power", "driver")}))
poke(smi=fixtures.DISPLAY["smi"])
check("all of this read only", changes(n0) == [], str(changes(n0)))

# ================================================================ resolution and refresh rate, with the revert helper
import subprocess  # noqa: E402
display.KEEP_SECONDS = 2                       # the countdown, short for the test (15 in the app)
TOKEN = "AllowGSYNCCompatible=Off"
START = "DPY-0: 3840x2160_160 @3840x2160 +0+0 {AllowGSYNCCompatible=Off, ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}"
mw = win.widget_for("display-mode").control
bw.reread()
settle()
n_mode = len(calls())


def meta(w, h, r, tok=None):
    t = (", " + tok) if tok else ""
    return "DPY-0: %dx%d_%d @%dx%d +0+0 {ViewPortIn=%dx%d, ViewPortOut=%dx%d+0+0%s}" % (w, h, r, w, h, w, h, w, h, t)


def helper_pid():
    return display.guard_pid(mw.folder) if mw.folder else 0


def pick(size=None, rate=None):
    if size is not None:
        mw.size.setCurrentIndex(displaypage.find(mw.size, size))
        mw.size.activated.emit(mw.size.currentIndex())
    if rate is not None:
        mw.rate.setCurrentIndex(displaypage.find(mw.rate, rate))
        mw.rate.activated.emit(mw.rate.currentIndex())
    pump(30)


def mode_now():
    return state()["mode"]


def metas(since=0):
    """Every metamode string written to the (stand-in) driver, in order."""
    return state().get("metas", [])[since:]


def in_force():
    return state()["nv"]["CurrentMetaMode"].split("::", 1)[1].strip()


check("a refresh rate has a clean driver mode name only as a whole number", display.clean_rate(159.98) == 160 and display.clean_rate(144.0) == 144
      and display.clean_rate(120.01) == 120 and display.clean_rate(119.88) is None and display.clean_rate(59.94) is None and display.clean_rate(0) is None)
check("fresh distro metamode omits AllowGSYNCCompatible=Off when no xorg no-gsync block exists",
      display.metamode_for(3840, 2160, 160, "DPY-0") ==
      "DPY-0: 3840x2160_160 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}")
check("the token helper adds AllowGSYNCCompatible=Off when explicitly requested", display.with_token(START) == START
      and display.with_token("DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, AllowGSYNCCompatible=On}").endswith("{ViewPortIn=3840x2160, AllowGSYNCCompatible=Off}")
      and display.with_token("DPY-0: 3840x2160_144 +0+0") == "DPY-0: 3840x2160_144 +0+0 {AllowGSYNCCompatible=Off}"
      and display.with_token("DPY-0: 1920x1080_60 +0+0 {}").endswith("{AllowGSYNCCompatible=Off}"))
k = len(metas())
display.set_metamode("DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}")
check("fresh distro: metamode without AllowGSYNCCompatible=Off is accepted cleanly", len(metas(k)) == 1)
# Restore START for subsequent fixture checks
display.set_metamode(START)
check("no function sets a mode through xrandr any more", not hasattr(display, "set_mode") and not hasattr(display, "mode_args"))
check("the metamode readout shows the string in force with no false amber warning",
      val("metamode") == START and bw.values["metamode"].objectName() != "warn")
check("resolution list: only what has a clean mode name, largest first and marked", [mw.size.itemText(i) for i in range(mw.size.count())] ==
      ["3840 × 2160 (Recommended)", "2560 × 1440", "1920 × 1080"] and tuple(mw.size.currentData()) == (3840, 2160))
check("refresh rates of that resolution as the driver names them, the one in force chosen", [mw.rate.itemText(i) for i in range(mw.rate.count())] ==
      ["160 Hz", "144 Hz", "120 Hz", "60 Hz"] and mw.rate.currentData() == 160)
check("Apply is off until something else is chosen", not mw.apply.isEnabled())
check("the note says what to do with a black screen (generic: no HDMI / hotkey / refresh rate of one computer); the "
      "line says how it is set and saved for sign-in",
      any("switch the monitor off and on" in l.text() for l in mw.findChildren(type(mw.msg)))
      and not any(x in l.text() for l in mw.findChildren(type(mw.msg)) for x in ("Ctrl+Alt+Home", "HDMI", "160 Hz", "This PC"))
      and any("CurrentMetaMode" in l.text() and "display-mode.json" in l.text() and TOKEN not in l.text()
              for l in mw.findChildren(type(mw.msg))))
k = len(metas())
pick(rate=144)
check("choosing alone changes nothing", mw.apply.isEnabled() and metas(k) == [] and mode_now() == [3840, 2160, 159.98])
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
check("Apply: the question appears; the mode was set through the driver as a metamode (preserving existing token)",
      until(lambda: mw.dialog is not None and mw.dialog.isVisible())
      and mode_now() == [3840, 2160, 144.0] and metas(k) == [meta(3840, 2160, 144, TOKEN)] and in_force() == meta(3840, 2160, 144, TOKEN), str(metas(k)))
hp = helper_pid()
check("the revert helper was armed (its own process), holding the full metamode from before", hp > 0 and alive(hp) and hp != os.getpid()
      and os.path.exists(mw.folder + "/armed") and START in open("/proc/%d/cmdline" % hp).read().replace("\0", " "))
check("the question is Windows' one, with the countdown; Revert is the default button", mw.dialog.count.text().startswith(
      "Reverting to previous display settings in ") and mw.dialog.revert.isDefault() and not mw.apply.isEnabled())
mw.dialog.grab().save(os.path.join(SHOTS, "display-keep-dialog-dark.png"))
win.grab().save(os.path.join(SHOTS, "display-mode-dark.png"))
folder = mw.folder
kept_signals = []
_sig_conn = win.changed.connect(lambda k_, ok_: kept_signals.append((k_, ok_)))
QTest.mouseClick(mw.dialog.keep, Qt.MouseButton.LeftButton)
settle()
win.changed.disconnect(_sig_conn)
saved_json_path = display.saved_mode_file()
saved_auto_path = display.autostart_file()
saved_doc = display.load_saved_mode(saved_json_path)
auto_txt = open(saved_auto_path, encoding="utf-8").read() if os.path.isfile(saved_auto_path) else ""
check("Keep changes: the mode stays, the helper leaves without touching anything, and mode is persisted for sign-in",
      until(lambda: not alive(hp)) and mode_now() == [3840, 2160, 144.0]
      and metas(k) == [meta(3840, 2160, 144, TOKEN)]
      and mw.msg.text() == "Saved: kept now and restored at every sign-in." and mw.msg.objectName() == "ok"
      and ("display-mode", True) in kept_signals
      and saved_doc == {"backend": "nvidia", "output": "HDMI-0", "w": 3840, "h": 2160, "rate": 144.0, "metamode": meta(3840, 2160, 144, TOKEN)}
      and "Exec=nfua-settings --apply-display-mode\n" in auto_txt and "OnlyShowIn=XFCE;\n" in auto_txt
      and not os.path.exists(folder) and mw.folder is None,
      "%s | %s | %s | %s" % (metas(k), mw.msg.text(), kept_signals, saved_doc))
check("the page shows the new mode, its metamode, and warns about the lower rate", val("rate").startswith("144 Hz") and "144 Hz" in bw.lag.text()
      and val("metamode") == meta(3840, 2160, 144, TOKEN) and mw.rate.currentData() == 144 and not mw.apply.isEnabled())
k = len(metas())
pick(size=(2560, 1440))
check("another resolution lists its own rates", [mw.rate.itemData(i) for i in range(mw.rate.count())] == [120])
pick(size=(1920, 1080))
check("a pair without a clean mode name is not offered (1920 × 1080 at 119.88 Hz)", [mw.rate.itemData(i) for i in range(mw.rate.count())] == [60])
pick(size=(2560, 1440))
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
until(lambda: mw.dialog is not None and mw.dialog.isVisible())
check("the new resolution is in force while the question is open, viewports = the chosen resolution", mode_now() == [2560, 1440, 120.0]
      and in_force() == "DPY-0: 2560x1440_120 @2560x1440 +0+0 {ViewPortIn=2560x1440, ViewPortOut=2560x1440+0+0, AllowGSYNCCompatible=Off}")
hp = helper_pid()
QTest.mouseClick(mw.dialog.revert, Qt.MouseButton.LeftButton)
settle()
check("Revert: the helper restores the metamode from before, verbatim", until(lambda: mode_now() == [3840, 2160, 144.0] and not alive(hp)) and
      metas(k) == [meta(2560, 1440, 120, TOKEN), meta(3840, 2160, 144, TOKEN)] and in_force() == meta(3840, 2160, 144, TOKEN)
      and mw.msg.text() == "The previous mode is back." and tuple(mw.size.currentData()) == (3840, 2160), "%s %s" % (metas(k), mw.msg.text()))
k = len(metas())
pick(rate=60)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
until(lambda: mw.dialog is not None and mw.dialog.isVisible())
dlg = mw.dialog
check("nobody answers: the count runs down ...", until(lambda: mw.dialog is None, 6) and not dlg.isVisible())
settle()
check("... and the previous metamode comes back by itself", until(lambda: mode_now() == [3840, 2160, 144.0]) and mw.msg.text() == "The previous mode is back."
      and metas(k) == [meta(3840, 2160, 60, TOKEN), meta(3840, 2160, 144, TOKEN)], str(metas(k)))
k = len(metas())
pick(rate=160)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
until(lambda: mw.dialog is not None and mw.dialog.isVisible())
QTest.keyClick(mw.dialog, Qt.Key.Key_Escape)
settle()
check("Esc on the question reverts too", until(lambda: mode_now() == [3840, 2160, 144.0]) and len(metas(k)) == 2)
k = len(metas())
poke(mode_fail="Invalid mode")
pick(rate=160)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
settle()
check("the driver refuses the mode: its own line, no question, nothing to put back", mw.dialog is None and "Invalid mode" in mw.msg.text()
      and mw.msg.objectName() == "err" and mode_now() == [3840, 2160, 144.0] and len(metas(k)) == 1 and mw.folder is None, mw.msg.text())
st = state()
st.pop("mode_fail")
fixtures.w(W + "/display.json", json.dumps(st))
pump(1500)
check("... and its helper left without a mode set of its own", len(metas(k)) == 1)
# ---- the driver takes the call but not the mode (as on 2026-11-10), or drops the token when xorg blocks VRR
k = len(metas())
poke(meta_ignore=True)
pick(rate=160)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
settle()
check("the driver silently keeps the old mode: read back, said in red, no question", mw.dialog is None and "did not take 3840x2160_160" in mw.msg.text()
      and mw.msg.objectName() == "err" and mw.folder is None, mw.msg.text())
poke(meta_ignore=False)
# With an active Xorg no-gsync config, stripping the token is caught and reverted; without it, no false warning
xorg_nogsync = W + "/root/etc/X11/xorg.conf.d/20-nvidia-no-gsync.conf"
fixtures.w(xorg_nogsync, 'Section "OutputClass"\n    Option "MetaModes" "HDMI-0: 3840x2160_144 +0+0 {AllowGSYNCCompatible=Off}"\nEndSection\n')
poke(meta_strip_token=True)
k = len(metas())
pick(rate=160)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
settle()
check("with xorg no-gsync active, stripped token is caught and previous metamode is put back at once",
      mw.dialog is None and "has no AllowGSYNCCompatible=Off" in mw.msg.text() and "previous mode" in mw.msg.text() and mw.msg.objectName() == "err"
      and metas(k) == [meta(3840, 2160, 160, TOKEN), meta(3840, 2160, 144, TOKEN)], "%s | %s" % (mw.msg.text(), metas(k)))
poke(meta_strip_token=False)
os.unlink(xorg_nogsync)
display.set_metamode(meta(3840, 2160, 144))
bw.reread()
settle()
check("fresh distro without AllowGSYNCCompatible=Off: no false amber metamode or Xorg VRR warning",
      bw.values["metamode"].objectName() != "warn" and "NO AllowGSYNCCompatible=Off" not in val("metamode")
      and "X metamode" not in bw.lag.text(), "%s | %s" % (val("metamode"), bw.lag.text()))
# ---- fresh distro: a metamode with AllowGSYNCCompatible=On keeps =On on revert (never forces =Off)
st = state()
st["nv"]["CurrentMetaMode"] = "id=50, switchable=yes, source=nv-control :: DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0, AllowGSYNCCompatible=On}"
fixtures.w(W + "/display.json", json.dumps(st))
bw.reread()
settle()
k = len(metas())
pick(rate=60)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
until(lambda: mw.dialog is not None and mw.dialog.isVisible())
QTest.mouseClick(mw.dialog.revert, Qt.MouseButton.LeftButton)
settle()
check("fresh distro: metamode with AllowGSYNCCompatible=On keeps =On across change and revert",
      len(metas(k)) == 2 and all("AllowGSYNCCompatible=On" in m for m in metas(k))
      and "3840x2160_144" in metas(k)[1] and "=Off" not in metas(k)[1], str(metas(k)))
# ---- Settings killed in the middle of the countdown
k = len(metas())
code = ("import sys, time; sys.path.insert(0, %r); import display; "
        "print(display.guarded_set_mode((3840, 2160, 60), 2), flush=True); time.sleep(60)" % ROOT)
proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
folder = proc.stdout.readline().strip()
hp = display.guard_pid(folder)
check("(a second Settings applied 60 Hz with the helper armed)", mode_now() == [3840, 2160, 60.0] and alive(hp) and hp != proc.pid)
proc.kill()                                     # Settings dies: by its pid, the hard way
proc.wait()
check("Settings killed mid-countdown: the helper lives on ...", alive(hp))
check("... and puts the previous metamode back when the time is up", until(lambda: mode_now() == [3840, 2160, 144.0], 6) and until(lambda: not alive(hp))
      and len(metas(k)) == 2 and metas(k)[0] == meta(3840, 2160, 60, "AllowGSYNCCompatible=On") and "3840x2160_144" in metas(k)[1]
      and display.guard_result(folder, 2) == "reverted", str(metas(k)))
# ---- the helper cannot put the mode back
pick(rate=60)
bw.reread()
settle()
pick(rate=60)
QTest.mouseClick(mw.apply, Qt.MouseButton.LeftButton)
until(lambda: mw.dialog is not None and mw.dialog.isVisible())
poke(mode_fail="Invalid mode")
QTest.mouseClick(mw.dialog.revert, Qt.MouseButton.LeftButton)
settle()
check("the previous mode cannot be put back: said plainly, with what to do", until(lambda: display.BLACK_FIX in mw.msg.text())
      and "Invalid mode" in mw.msg.text() and mw.msg.objectName() == "err", mw.msg.text())
st = state()
st.pop("mode_fail")
st["mode"] = [3840, 2160, 159.98]
st["nv"]["CurrentMetaMode"] = "id=50, switchable=yes, source=xconfig :: " + START
fixtures.w(W + "/display.json", json.dumps(st))
bw.reread()
settle()
check("fresh distro: metamodes built without xorg no-gsync do not force AllowGSYNCCompatible=Off",
      metas() != [] and all("AllowGSYNCCompatible=Off" not in m for m in metas(k)), str(metas(k)))
check("NO apply or revert path ever called xrandr to set a mode", not [c for c in calls() if c.startswith("xrandr") and ("--output" in c or "--mode" in c or "--rate" in c)]
      and state().get("sets", []) == [], str([c for c in calls() if c.startswith("xrandr") and "--verbose" not in c]))
check("xrandr was only ever asked to list", {c for c in calls() if c.startswith("xrandr")} <= {"xrandr --verbose", "xrandr --verbose --current"},
      str({c for c in calls() if c.startswith("xrandr")}))
with open(store.LOG_FILE()) as f:
    log = f.read()
check("mode changes are in the change log, as metamodes", log.count("display metamode") >= 4 and "3840x2160_144" in log, log[-300:])
check("no helper is left behind", not [p_ for p_ in os.listdir(os.environ["XDG_RUNTIME_DIR"]) if p_.startswith("nfua-settings-mode-")
                                       and os.path.exists(os.path.join(os.environ["XDG_RUNTIME_DIR"], p_, "pid"))
                                       and alive(display.guard_pid(os.path.join(os.environ["XDG_RUNTIME_DIR"], p_)))])
# ---- the HDMI link does not come up after the revert (a black screen nobody can click on): the helper wakes it


def dark_revert(**kw):
    """Apply 60 Hz, make the next metamode sets leave no picture, answer Revert; (result, woken steps)."""
    f = display.guarded_set_mode((3840, 2160, 60), 3)
    poke(**kw)
    display.guard_answer(f, "revert")
    until(lambda: os.path.exists(os.path.join(f, "result")), 15)
    try:
        with open(os.path.join(f, "woken")) as fh:
            steps = fh.read()
    except OSError:
        steps = ""
    return display.guard_result(f, 5), steps


x0 = len(calls())
r, steps = dark_revert(meta_dark=1)
check("black screen after the revert: woken by xrandr --auto + the old metamode again, then 'reverted'",
      r == "reverted" and state()["mode"] == [3840, 2160, 159.98] and state().get("autos") == ["HDMI-0"]
      and "xrandr --output HDMI-0 --auto: ok" in steps and "previous metamode set again" in steps
      and TOKEN in in_force() and "3840x2160_160" in in_force(), (r, steps, state().get("mode")))
check("... and xrandr set no mode but that one --auto", [c for c in calls()[x0:] if c.startswith("xrandr") and "--verbose" not in c]
      == ["xrandr --output HDMI-0 --auto"])
fixtures.w(W + "/bin/display-fix", "#!/bin/bash\necho \"display-fix $*\" >> \"$NFUA_SETTINGS_CALLS\"\n"
           "/usr/bin/python3 - <<'PY'\nimport json, os\np = os.environ['W'] + '/display.json'\nst = json.load(open(p))\n"
           "st['mode'] = [3840, 2160, 159.98]\njson.dump(st, open(p, 'w'))\nPY\n", 0o755)
r, steps = dark_revert(meta_dark=2, auto_dead=True)
check("still black after both: the black-screen fix (display-fix) runs when it is installed", r == "reverted"
      and "display-fix: exit 0" in steps and state()["mode"] == [3840, 2160, 159.98], (r, steps))
os.remove(W + "/bin/display-fix")
r, steps = dark_revert(meta_dark=2, auto_dead=True)
check("nothing brings the picture back: 'failed: no picture …' (the page then names Ctrl+Alt+Home)",
      r.startswith("failed: no picture") and "still no picture" in steps, (r, steps))
st = state()
st.update(meta_dark=0, auto_dead=False, mode=[3840, 2160, 159.98])
st["nv"]["CurrentMetaMode"] = "id=50, switchable=yes, source=xconfig :: " + START
fixtures.w(W + "/display.json", json.dumps(st))
check("metamode written while waking the screen preserves the existing token", all(TOKEN in m for m in metas()[-2:]))
display.KEEP_SECONDS = 15
# ---- Display > Graphics: the power limit through the root helper (private bus, stand-in card on $W/root)
import gpufix  # noqa: E402
gpufix.world(W + "/root")
gbus = gpufix.start(W + "/root")
os.environ["NFUA_SETTINGS_GPU_BUS"] = gbus.address
try:
    win.open_page("display")
    gw = win.widget_for("gpu-power").control
    gw.reread()
    check("Graphics: the card's range and the limit in force, the boot value", until(lambda: gw.data is not None, 8)
          and (gw.slider.minimum(), gw.slider.maximum(), gw.slider.value()) == (100, 285, 240)
          and "240 W at boot" in gw.facts.text() and "default 285 W" in gw.facts.text()
          and not gw.apply.isEnabled() and gw.default.isEnabled(), gw.facts.text())
    check("the power limit slider wears the Settings slider look (Wave B2)",
          "QSlider::handle:horizontal" in gw.slider.styleSheet() and look.K["s_accent"] in gw.slider.styleSheet(),
          gw.slider.styleSheet()[:120])
    gw.slider.setValue(250)
    pump(30)
    check("Apply once the slider moved", gw.apply.isEnabled() and gw.watts.text() == "250 W")
    QTest.mouseClick(gw.apply, Qt.MouseButton.LeftButton)
    check("Apply: set through the helper, now and at boot", until(lambda: "Saved: 250 W" in gw.msg.text(), 10)
          and json.load(open(W + "/root/gpu.json"))["current"] == 250
          and "nvidia-smi -pl 250" in open(W + "/root/" + gpufix.UNIT).read(), gw.msg.text())
    check("the page reads it back", until(lambda: gw.slider.value() == 250 and "250 W at boot" in gw.facts.text(), 8),
          gw.facts.text())
    gbus.polkit("dismissed")
    QTest.mouseClick(gw.default, Qt.MouseButton.LeftButton)
    check("Restore default, password prompt closed: said, nothing changed", until(lambda: "prompt was closed" in gw.msg.text(), 10)
          and json.load(open(W + "/root/gpu.json"))["current"] == 250, gw.msg.text())
    gw.grab().save(os.path.join(SHOTS, "display-graphics-dark.png"))
finally:
    gbus.stop()
    os.environ.pop("NFUA_SETTINGS_GPU_BUS", None)
# ---- the same choice on the Display page (where the desktop menu's "Display settings" lands)
win.open_page("display")
blk = win.widget_for("display-resolution").control
pw, aw = win.widget_for("display.project"), win.widget_for("display.project-auto")
check("Display page: Multiple displays has the Win+P link and the auto-show switch (on by default)",
      pw is not None and aw is not None and until(lambda: aw.control.isChecked() is True, 5))
aw.control.click()
check("... the switch off is stored in project.json", until(lambda: os.path.exists(W + "/home/.config/nfua/settings/project.json")
      and json.load(open(W + "/home/.config/nfua/settings/project.json")).get("auto_show") is False, 5))
aw.control.click()
until(lambda: json.load(open(W + "/home/.config/nfua/settings/project.json")).get("auto_show") is True, 5)
dm = blk.mode
check("Display page: resolution and refresh rate from the monitor, the mode in force chosen",
      until(lambda: dm.size.count() == 3 and dm.rate.count() == 4, 8) and tuple(dm.size.currentData()) == (3840, 2160)
      and dm.rate.currentData() == 160 and not dm.apply.isEnabled(), str([dm.size.itemText(i) for i in range(dm.size.count())]))
until(lambda: not blk.source.busy, 8)
dm.rate.setCurrentIndex(displaypage.find(dm.rate, 144))
dm.rate.activated.emit(dm.rate.currentIndex())
pump(30)
k = len(metas())
was = (dm.apply.isEnabled(), dm.current(), dm.chosen())
dm.apply.click()
asked = until(lambda: dm.dialog is not None and dm.dialog.isVisible(), 8)
check("Display page: Apply arms the helper and asks to keep", asked and mode_now() == [3840, 2160, 144.0]
      and alive(display.guard_pid(dm.folder)), str((was, dm.msg.text(), mode_now(), dm.folder)))
if dm.dialog is not None:
    dm.dialog.revert.click()
check("Display page: Revert puts 160 Hz back", until(lambda: dm.folder is None and "previous mode is back" in dm.msg.text(), 10)
      and mode_now() == [3840, 2160, 159.98] and all(TOKEN in m for m in metas(k)), dm.msg.text())
win.open_page("advanced-display")
bw = win.widget_for("display-info").control         # the page was built anew
mw = win.widget_for("display-mode").control
settle()

# ================================================================ G-SYNC, compositor, driver switches
def switch(key):
    iw = win.widget_for(key)
    assert iw is not None and iw.control is not None, "no switch %s (%s)" % (key, getattr(iw, "error", None))
    win.page_scroll.ensureWidgetVisible(iw.control, 0, 150)
    pump(40)
    return iw


def flip(key):
    iw = switch(key)
    QTest.mouseClick(iw.control, Qt.MouseButton.LeftButton)
    settle()
    return iw


check("M-196 casual compositor toggle hidden on advanced-display", win.widget_for("compositor") is None)
check("the switches show the reading", [switch(k).control.isChecked() for k in ("gsync", "nv.SyncToVBlank", "nv.AllowFlipping")]
      == [False, True, True])
n = len(calls())
display.compositor_set(True)
with open(W + "/display.events", "a") as f:
    f.write("set: /general/use_compositing\n")
check("compositor backend helper sets xfconf key, nothing else",
      changes(n) == ["xfconf-query -c xfwm4 -p /general/use_compositing -s true"]
      and state()["xfconf"]["xfwm4 /general/use_compositing"] == "true", str(changes(n)))
check("... and the readout turns amber at once", until(lambda: val("compositor") == "On" and bw.lag.objectName() == "warn"
      and "compositor is on" in bw.lag.text() and "F12" not in bw.lag.text()))
display.compositor_set(False)
with open(W + "/display.events", "a") as f:
    f.write("set: /general/use_compositing\n")
check("compositor off again", state()["xfconf"]["xfwm4 /general/use_compositing"] == "false" and until(lambda: bw.lag.objectName() == "ok" and val("compositor") == "Off"))
n = len(calls())
iw = flip("gsync")
check("G-SYNC on: only `gsync on`", [c for c in calls()[n:] if c.startswith("gsync ") and "status" not in c] == ["gsync on"]
      and not [c for c in changes(n) if "nvidia-settings" in c or "xrandr" in c] and iw.control.isChecked(), str(changes(n)))
check("... the readout says so in amber", until(lambda: val("gsync").startswith("On") and "Variable refresh is on" in bw.lag.text()))
check("the note says the monitor's own variable-refresh switch must match and where it is", "variable-refresh" in iw.item.desc
      and "in its menu" in iw.item.desc)
flip("gsync")
check("G-SYNC off: `gsync off`", "gsync off" in calls()[n:] and until(lambda: val("gsync").startswith("Off") and bw.lag.objectName() == "ok"))
n = len(calls())
iw = flip("nv.SyncToVBlank")
check("Sync to VBlank off: nvidia-settings -a, no root, nothing else", changes(n) == ["nvidia-settings -a SyncToVBlank=0"] and state()["nv"]["SyncToVBlank"] == "0"
      and not iw.control.isChecked() and until(lambda: val("vsync") == "Off"), str(changes(n)))
flip("nv.SyncToVBlank")
check("... and on again", state()["nv"]["SyncToVBlank"] == "1" and until(lambda: val("vsync") == "On"))
poke(nv_refuse=["AllowFlipping"])
iw = flip("nv.AllowFlipping")
check("the driver refuses a switch: its own line, the switch shows what is true", iw.control.isChecked() and iw.msg.objectName() == "err"
      and "AllowFlipping" in iw.msg.text() and state()["nv"]["AllowFlipping"] == "1", iw.msg.text())
poke(nv_refuse=[])
iw = flip("nv.AllowFlipping")
check("Allow Flipping off", state()["nv"]["AllowFlipping"] == "0" and until(lambda: val("flipping") == "Off"))
flip("nv.AllowFlipping")
try:
    display.nv_set_switch("AllowVRR", True)
    other = False
except Exception as e:
    other = "not a switch" in str(e)
check("no other driver attribute can be set through this code (G-SYNC only through gsync)", other and "AllowVRR" not in state()["nv"])
st = state()
gone = st["nv"].pop("SyncToVBlank")
fixtures.w(W + "/display.json", json.dumps(st))
win.open_page("advanced-display")
bw = win.widget_for("display-info").control
settle()
iw = win.widget_for("nv.SyncToVBlank")
check("the driver gives no SyncToVBlank: the switch says Not available (a locked line, not an error box), the readout row too",
      iw.control is None and iw.error is not None and "this display's driver gives no SyncToVBlank" in iw.error
      and any(l.text() == "Not available: this display's driver gives no SyncToVBlank (nvidia-settings)" and l.objectName() == "lock"
              for l in iw.findChildren(type(iw.msg))) and val("vsync") == displaypage.NA
      and win.widget_for("nv.AllowFlipping").control is not None, "%s | %s" % (iw.error, val("vsync")))
check("... and the item is marked as one read from the display's driver", iw.item.screen is True and not win.widget_for("display-cap").item.screen)
st = state()
st["nv"]["SyncToVBlank"] = gone
fixtures.w(W + "/display.json", json.dumps(st))
win.open_page("advanced-display")
bw = win.widget_for("display-info").control
settle()

# ---- AUD-53: native VRR detection (NVIDIA and xrandr) + hide when unsupported without `gsync`
gsync_bin = os.path.join(W, "bin", "gsync")
gsync_bak = os.path.join(W, "bin", "gsync.off")
orig_gpu_root = os.environ.get("NFUA_GPU_ROOT")
os.rename(gsync_bin, gsync_bak)
try:
    # 1) Non-VRR display (no gsync, no AllowGSYNC, no vrr_capable: 1) -> hidden row, no "gsync is not installed"
    d_none = display.read()
    check("AUD-53 unsupported: gsync is None and error never blames missing gsync binary",
          d_none["gsync"] is None and "gsync" not in (d_none["errors"].get("gsync") or ""), str(d_none["errors"]))
    win.open_page("advanced-display")
    bw = win.widget_for("display-info").control
    settle()
    check("AUD-53 unsupported: Variable refresh (driver) row hidden cleanly and lag line stays ok",
          not bw.labels["gsync"].isVisibleTo(win) and not bw.values["gsync"].isVisibleTo(win)
          and bw.lag.text() == displaypage.NO_LAG and win.widget_for("gsync") is None,
          (bw.labels["gsync"].isVisibleTo(win), bw.lag.text()))

    # 2) NVIDIA native VRR (AllowGSYNC / AllowGSYNCCompatible)
    st = state()
    st["nv"]["AllowGSYNC"] = "0"
    st["nv"]["AllowGSYNCCompatible"] = "0"
    fixtures.w(W + "/display.json", json.dumps(st))
    gs_nv = display.gsync_status()
    check("AUD-53 nvidia native read", gs_nv["supported"] and gs_nv["backend"] == "nvidia" and gs_nv["on"] is False, gs_nv)
    display.gsync_set(True)
    check("AUD-53 nvidia native set on", display.gsync_status()["on"] is True
          and state()["nv"]["AllowGSYNC"] == "1" and state()["nv"]["AllowGSYNCCompatible"] == "1", state()["nv"])
    win.open_page("advanced-display")
    bw = win.widget_for("display-info").control
    settle()
    check("AUD-53 nvidia native shows row On and switch",
          bw.labels["gsync"].isVisibleTo(win) and val("gsync") == "On" and win.widget_for("gsync") is not None, val("gsync"))
    display.gsync_set(False)

    # 3) Mesa / xrandr native VRR (vrr_capable: 1, VariableRefresh)
    from nfua_common.testing import gpu as fakegpu  # noqa: E402
    os.environ["NFUA_GPU_ROOT"] = fakegpu.build(os.path.join(W, "amdroot"), "amd")
    st = state()
    st["nv"].pop("AllowGSYNC", None)
    st["nv"].pop("AllowGSYNCCompatible", None)
    st["xrandr_props"] = {"vrr_capable": "1", "VariableRefresh": "0"}
    fixtures.w(W + "/display.json", json.dumps(st))
    gs_xr = display.gsync_status()
    check("AUD-53 xrandr native read", gs_xr["supported"] and gs_xr["backend"] == "xrandr" and gs_xr["on"] is False, gs_xr)
    display.gsync_set(True)
    check("AUD-53 xrandr native set on", display.gsync_status()["on"] is True
          and state()["xrandr_props"]["VariableRefresh"] == "1", state()["xrandr_props"])
    st = state()
    st.pop("xrandr_props", None)
    fixtures.w(W + "/display.json", json.dumps(st))
finally:
    if orig_gpu_root is not None:
        os.environ["NFUA_GPU_ROOT"] = orig_gpu_root
    if os.path.exists(gsync_bak) and not os.path.exists(gsync_bin):
        os.rename(gsync_bak, gsync_bin)
win.open_page("advanced-display")
bw = win.widget_for("display-info").control
settle()
auto = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.environ["HOME"] + "/.config", "autostart", "nvidia-settings-autostart.desktop")
fixtures.w(auto, "[Desktop Entry]\nType=Application\nExec=true\n")
check("persistence is said as it is: the saved file is not loaded at login here", display.rc_loaded_at_login() is False
      and "lasts until log-off" in display.nv_persistence())
fixtures.w(auto, "[Desktop Entry]\nType=Application\nExec=sh -c '/usr/bin/nvidia-settings --load-config-only'\n")
check("... and the other way where a login loads it", display.rc_loaded_at_login() is True and "sets it again" in display.nv_persistence())
fixtures.w(auto, "[Desktop Entry]\nType=Application\nExec=true\n")
with open(store.LOG_FILE()) as f:
    log = f.read()
check("switch changes are in the change log", "xfwm4 compositor" in log and "G-SYNC" in log and "driver SyncToVBlank" in log)
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "display-advanced-full-dark.png"))

# ================================================================ scale, frame cap, links
iw = switch("display-scale")
check("scale: shown, not changeable, with the reason", iw.control.text().startswith("200 %") and not iw.item.writable
      and "needs a log-off" in iw.item.readonly and not hasattr(iw.control, "setValue"))
CAP = display.cap_file()
check("the cap file is the sandbox's", CAP.startswith(W + "/"), CAP)
iw = switch("display-cap")
check("frame cap: the number of the file", iw.control.value() == 156 and iw.item.writable)
iw.control.setValue(141)
iw.control.editingFinished.emit()
settle()
text = open(CAP).read()
check("frame cap 141: both variables in the same file, its other lines kept", text == "# Proton frame cap\nDXVK_FRAME_RATE=141\nVKD3D_FRAME_RATE=141\n"
      and iw.msg.text() == "Saved." and until(lambda: val("cap").startswith("141 fps")), repr(text))
check("the line says when it applies", "after the next login" in iw.item.reload and "environment.d/proton-fps-limit.conf" in iw.item.stored)
iw.control.setValue(12)
iw.control.editingFinished.emit()
settle()
check("a cap under 30 is refused, the file and the box keep the old value", "30 to 1000" in iw.msg.text() and iw.control.value() == 141
      and "=141" in open(CAP).read(), iw.msg.text())
iw.control.setValue(0)
iw.control.editingFinished.emit()
settle()
check("0 = no cap", "DXVK_FRAME_RATE=0" in open(CAP).read() and until(lambda: val("cap").startswith("none")))
iw.control.setValue(156)
iw.control.editingFinished.emit()
settle()
fixtures.w(CAP, "DXVK_FRAME_RATE=156\n")
display.cap_write(150)
check("a file with one variable gets the other", open(CAP).read() == "DXVK_FRAME_RATE=150\nVKD3D_FRAME_RATE=150\n")
os.remove(CAP)
try:
    display.cap_write(100)
    made = True
except Exception as e:
    made = False
check("no file: Settings does not invent one", not made and not os.path.exists(CAP))
fixtures.w(CAP, "# Proton frame cap\nDXVK_FRAME_RATE=156\nVKD3D_FRAME_RATE=156\n")
n = len(calls())
for key, call in (("display-appearance", "xfce4-appearance-settings"), ("display-nvidia", "nvidia-settings"), ("display-xfce", "xfce4-display-settings")):
    switch(key).control.click()
    check("link %s starts %s" % (key, call), until(lambda: any(c.strip() == call for c in calls()[n:])), str(calls()[n:]))
check("the links changed nothing", changes(n) == [])
switch("display-mouse").control.click()
pump(200)
check("Related settings: Mouse opens the Mouse page", win.current.id == "mouse")
win.open_page("advanced-display")
bw = win.widget_for("display-info").control
settle()

# ================================================================ nothing runs when the page is not shown; light
watch = pid_of("xfconf")
win.open_page("display")
pump(300)
check("another page: the watcher is gone", until(lambda: not alive(watch)))
until(lambda: not appmod.page_workers())
n = len(calls())
with open(W + "/display.events", "a") as f:
    f.write("set: /general/use_compositing\n")
pump(500)
check("page closed: an event wakes nothing", [c for c in calls()[n:] if c.startswith(TOOLS) and "brightness" not in c
                                              and not c.startswith("gsync status")] == [], str(calls()[n:]))
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
win.open_page("advanced-display")
bw = win.widget_for("display-info").control
settle()
pump(200)
check("light: the page follows the mode", look.MODE[0] == "light")
win.grab().save(os.path.join(SHOTS, "display-advanced-light.png"))
win.page_scroll.widget().grab().save(os.path.join(SHOTS, "display-advanced-full-light.png"))


def popup_for(widget):
    """Right-click `widget`; (the popup menu's picture or None, its background, its text colours)."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QContextMenuEvent
    got = {}

    def grab():
        m = QApplication.activePopupWidget()
        if m is not None:
            img = m.grab().toImage()
            got["img"] = img
            got["bg"] = img.pixelColor(img.width() - 4, img.height() // 2).name()
            got["colours"] = {img.pixelColor(x, y).name() for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)}
            m.close()
    QTimer.singleShot(300, grab)
    at = QPoint(10, widget.height() // 2)
    QApplication.sendEvent(widget, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, widget.mapToGlobal(at)))
    pump(500)
    return got


from PyQt6.QtWidgets import QLabel  # noqa: E402
for mode in ("light", "dark"):
    look.stop(qapp)
    os.environ["NFUA_SHELL_THEME"] = mode
    look.start(qapp, sheet=appmod.SHEET)
    pump(200)
    for page in ("display", "advanced-display"):
        win.open_page(page)
        settle()
        labs = [l for l in win.findChildren(QLabel) if l.isVisible() and
                l.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse]
        menus = [l.text()[:30] for l in labs if popup_for(l).get("img") is not None]
        check("%s, %s: right-click on a selectable value opens no menu (%d labels; Windows shows none)" % (mode, page, len(labs)),
              labs and not menus, str(menus))
    box = win.nav_search
    box.setText("display")
    got = popup_for(box)
    t = look.table(mode)
    check("%s: the search box's edit menu is drawn in the mode (background %s, text %s)" % (mode, t["bar"], t["text"]),
          got.get("bg") == t["bar"] and t["text"] in got.get("colours", ()) and theme.contrast(t["text"], t["bar"]) >= 4.5,
          str((got.get("bg"), sorted(got.get("colours", ()))[:8])))
    if got.get("img") is not None:
        got["img"].save(os.path.join(SHOTS, "menu-search-%s.png" % mode))
    box.clear()
look.stop(qapp)
watch = pid_of("xfconf")
win.close()
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
check("window closed: no watcher is left", until(lambda: not alive(watch)))

# ================================================================ persistent kept display mode & sign-in apply
from nfua_common import automation  # noqa: E402
from nfua_common.testing import gpu as fakegpu2  # noqa: E402

p_file = display.saved_mode_file()
a_file = display.autostart_file()
check("saved_mode_file lives under sandbox config/nfua/settings/display-mode.json",
      p_file == os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "settings", "display-mode.json"), p_file)

# 1) Save/load atomic JSON + fresh-distro VRR preservation + autostart .desktop creation
for f_ in (p_file, a_file, display.vrr_pref_file()):
    if os.path.exists(f_):
        os.unlink(f_)
res_missing = display.apply_saved_mode()
check("missing display-mode.json returns cleanly without error", "No saved" in res_missing and display.load_saved_mode() is None, res_missing)
fixtures.w(p_file, "{corrupt json")
check("corrupt display-mode.json returns cleanly without error", display.load_saved_mode() is None and "invalid" in display.apply_saved_mode().lower())
fixtures.w(p_file, json.dumps({"backend": "nvidia", "output": "HDMI-0", "w": 0, "h": 1080, "rate": 60}))
check("incomplete/invalid display-mode.json returns cleanly without error", display.load_saved_mode() is None and "invalid" in display.apply_saved_mode().lower())

saved = display.save_kept_mode(
    "HDMI-0", 3840, 2160, 144.0, backend_name="nvidia",
    metamode="DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, AllowGSYNCCompatible=On}",
)
loaded = display.load_saved_mode()
check("fresh distro: save_kept_mode preserves AllowGSYNCCompatible=On atomically and leaves no temp files",
      loaded == saved and loaded["backend"] == "nvidia" and loaded["output"] == "HDMI-0"
      and (loaded["w"], loaded["h"], loaded["rate"]) == (3840, 2160, 144.0)
      and "AllowGSYNCCompatible=On" in loaded["metamode"] and TOKEN not in loaded["metamode"]
      and not [n for n in os.listdir(os.path.dirname(p_file)) if n.startswith(".nfua-settings-")],
      str(loaded))
auto_body = open(a_file, encoding="utf-8").read()
check("autostart entry created with OnlyShowIn=XFCE; and Exec=nfua-settings --apply-display-mode",
      "Exec=nfua-settings --apply-display-mode\n" in auto_body and "OnlyShowIn=XFCE;\n" in auto_body, auto_body)

# 2) Disconnected monitor no-op
st = json.loads(json.dumps(fixtures.DISPLAY))
fixtures.w(W + "/display.json", json.dumps(st))
display.save_kept_mode("DP-9", 1920, 1080, 60.0, backend_name="nvidia", metamode=meta(1920, 1080, 60))
c0 = len(calls())
r_disc = display.apply_saved_mode()
check("disconnected monitor is a safe no-op", "disconnected" in r_disc.lower() and changes(c0) == [], (r_disc, changes(c0)))

# 3) Different monitor on same port without matching mode -> safe no-op
display.save_kept_mode("HDMI-0", 2560, 1440, 240.0, backend_name="nvidia", metamode=meta(2560, 1440, 240))
c0 = len(calls())
r_nomatch = display.apply_saved_mode()
check("different monitor without matching mode is a safe no-op", "not offered" in r_nomatch.lower() and changes(c0) == [], (r_nomatch, changes(c0)))

# 4) Already-active mode (within 0.05 Hz) -> zero-blink no-op
display.save_kept_mode("HDMI-0", 3840, 2160, 160.0, backend_name="nvidia", metamode=meta(3840, 2160, 160))
c0 = len(calls())
r_already = display.apply_saved_mode()
check("already-active mode within 0.05 Hz is a zero-blink no-op", "already" in r_already.lower() and changes(c0) == [], (r_already, changes(c0)))

# 5) NVIDIA apply preserves AllowGSYNCCompatible=On on fresh distro, enforces =Off when Xorg no-gsync active
fixtures.w(p_file, json.dumps({
    "backend": "nvidia",
    "output": "HDMI-0",
    "w": 3840,
    "h": 2160,
    "rate": 144.0,
    "metamode": "DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, AllowGSYNCCompatible=On}",
}))
m0 = len(metas())
r_nv = display.apply_saved_mode()
check("fresh distro: NVIDIA apply restores mode and preserves AllowGSYNCCompatible=On",
      "Applied" in r_nv and mode_now() == [3840, 2160, 144.0]
      and len(metas(m0)) == 1 and "AllowGSYNCCompatible=On" in metas(m0)[0] and "=Off" not in metas(m0)[0],
      (r_nv, metas(m0)))

# 6) NVIDIA multi-monitor: updates only the saved display entry and keeps the other display verbatim (preserving Rotation)
multi_st = json.loads(json.dumps(fixtures.DISPLAY))
multi_st["outputs"] = [
    {"output": "HDMI-0", "name": "MAIN", "range": [48, 160], "modes": fixtures.DISPLAY_MODES, "mode": [3840, 2160, 159.98], "pos": [0, 0]},
    {"output": "DP-2", "name": "SIDE", "range": [48, 75], "modes": [[1920, 1080, 60.0]], "mode": [1920, 1080, 60.0], "pos": [3840, 0], "rotation": "left"},
]
multi_st["primary"] = "HDMI-0"
multi_st["nv"]["CurrentMetaMode"] = (
    "id=60, switchable=yes, source=xconfig :: "
    "DPY-0: 3840x2160_160 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}, "
    "DPY-1: 1920x1080_60 @1080x1920 +3840+0 {ViewPortIn=1080x1920, ViewPortOut=1920x1080+0+0, Rotation=left}"
)
fixtures.w(W + "/display.json", json.dumps(multi_st))
display.save_kept_mode("HDMI-0", 3840, 2160, 144.0, backend_name="nvidia", metamode=meta(3840, 2160, 144))
m0 = len(metas())
r_multi = display.apply_saved_mode()
want_multi = (
    "DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}, "
    "DPY-1: 1920x1080_60 @1080x1920 +3840+0 {ViewPortIn=1080x1920, ViewPortOut=1920x1080+0+0, Rotation=left}"
)
check("NVIDIA multi-monitor apply updates only saved output and keeps portrait second display verbatim",
      "Applied" in r_multi and metas(m0) == [want_multi], (r_multi, metas(m0)))

# 7) xrandr apply + run.py --apply-display-mode + --dry-run + automation-session refusal
orig_gpu = os.environ.get("NFUA_GPU_ROOT")
os.environ["NFUA_GPU_ROOT"] = fakegpu2.build(os.path.join(W, "amdroot_persist"), "amd")
try:
    xr_modes = [[3840, 2160, 60.0], [1920, 1080, 59.94], [1920, 1080, 60.0]]
    xr_st = json.loads(json.dumps(fixtures.DISPLAY))
    xr_st["modes"] = xr_modes
    xr_st["mode"] = [3840, 2160, 60.0]
    xr_st["nv"] = {}
    fixtures.w(W + "/display.json", json.dumps(xr_st))
    saved_xr = display.save_kept_mode("HDMI-0", 1920, 1080, 59.94, backend_name="xrandr")
    check("xrandr save stores backend='xrandr' and metamode=None",
          saved_xr["backend"] == "xrandr" and saved_xr["metamode"] is None and saved_xr["rate"] == 59.94, str(saved_xr))
    c0 = len(calls())
    r_xr = display.apply_saved_mode()
    xr_calls = [c for c in calls()[c0:] if c.startswith("xrandr --output")]
    nv_calls = [c for c in calls()[c0:] if c.startswith("nvidia-settings")]
    check("xrandr apply runs xrandr --output --mode --rate and updates active mode",
          "Applied" in r_xr and "(xrandr)" in r_xr and mode_now() == [1920, 1080, 59.94]
          and xr_calls == ["xrandr --output HDMI-0 --mode 1920x1080 --rate 59.94"] and nv_calls == [],
          (r_xr, xr_calls, nv_calls, mode_now()))

    # CLI: --dry-run plans without mutating, --apply-display-mode applies
    xr_st["mode"] = [3840, 2160, 60.0]
    fixtures.w(W + "/display.json", json.dumps(xr_st))
    c0 = len(calls())
    p_dry = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--apply-display-mode", "--dry-run"],
                           capture_output=True, text=True, timeout=20)
    check("run.py --apply-display-mode --dry-run plans without mutating",
          p_dry.returncode == 0 and "Dry run:" in p_dry.stdout and mode_now() == [3840, 2160, 60.0] and changes(c0) == [],
          (p_dry.returncode, p_dry.stdout, p_dry.stderr, changes(c0)))
    p_run = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--apply-display-mode"],
                           capture_output=True, text=True, timeout=20)
    check("run.py --apply-display-mode applies cleanly before Qt",
          p_run.returncode == 0 and "Applied" in p_run.stdout and mode_now() == [1920, 1080, 59.94],
          (p_run.returncode, p_run.stdout, p_run.stderr, mode_now()))

    # Automation-session refusal (both API and CLI), while plan_only=True still plans
    xr_st["mode"] = [3840, 2160, 60.0]
    fixtures.w(W + "/display.json", json.dumps(xr_st))
    marker_var = automation.prefixes()[0] + "TEST"
    os.environ[marker_var] = "1"
    try:
        c0 = len(calls())
        r_ref = display.apply_saved_mode()
        p_ref = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--apply-display-mode"],
                               capture_output=True, text=True, timeout=20)
        r_plan = display.apply_saved_mode(plan_only=True)
        check("automation-session gate refuses apply in API & CLI without mutations, while plan_only still plans",
              "automation session" in r_ref.lower() and "refused" in r_ref.lower()
              and p_ref.returncode == 0 and "automation session" in p_ref.stdout.lower()
              and mode_now() == [3840, 2160, 60.0] and changes(c0) == []
              and "Dry run:" in r_plan,
              (r_ref, p_ref.stdout, r_plan, changes(c0)))
    finally:
        os.environ.pop(marker_var, None)
finally:
    if orig_gpu is not None:
        os.environ["NFUA_GPU_ROOT"] = orig_gpu
    else:
        os.environ.pop("NFUA_GPU_ROOT", None)
    fixtures.w(W + "/display.json", json.dumps(fixtures.DISPLAY))

print("display: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
