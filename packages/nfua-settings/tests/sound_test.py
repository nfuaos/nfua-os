#!/usr/bin/env python3
"""System > Sound, on a private screen with a sandbox HOME (run by tests/all.sh).

The sound server is a stand-in (tests/fakesound.py as $W/bin/pactl and $W/bin/parec, devices in
$W/sound.json): no real volume, mute, default device or profile is read or changed here. The
back end refuses any pactl / parec outside the sandbox while the harness is in force, which is
checked first.
"""
import json
import os
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("NFUA_SETTINGS_CALLS"), "the harness's call log is the fence of sound.tool()"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import sound  # noqa: E402
import soundpage  # noqa: E402
import store  # noqa: E402
from nfua_common import theme  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0
bw = None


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


def state():
    with open(W + "/sound.json") as f:
        return json.load(f)


def dev(plural, name):
    return [d for d in state()[plural] if d["name"] == name][0]


def outside(change, line):
    """A change made by another program: the state file, then the line pactl subscribe prints."""
    st = state()
    change(st)
    fixtures.w(W + "/sound.json", json.dumps(st))
    with open(W + "/sound.events", "a") as f:
        f.write(line + "\n")


def pump(ms=60):
    QTest.qWait(ms)


def settle(seconds=6.0):
    end = time.time() + seconds
    pump(80)
    while time.time() < end and (bw.busy or bw.todo or bw.pending or bw.want_read):
        pump(20)
    pump(80)


def until(cond, seconds=4.0):
    end = time.time() + seconds
    while time.time() < end and not cond():
        pump(25)
    return cond()


def pid_of(name):
    try:
        with open("%s/sound.%s.pid" % (W, name)) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def sets(since=0):
    return [c for c in calls()[since:] if c.startswith("pactl set-")]


# ---------------------------------------------------------------- the fence and the back end
check("pactl and parec are the sandbox's stand-ins", all((sound.tool(n) or "").startswith(W + "/bin/") for n in ("pactl", "parec")),
      "%s %s" % (sound.tool("pactl"), sound.tool("parec")))
keep = os.environ["PATH"]
os.environ["PATH"] = keep.replace(W + "/bin:", "")
check("under the harness a tool outside the sandbox is refused (the real server cannot be reached)",
      sound.tool("pactl") is None and sound.tool("parec") is None and sound.subscribe_cmd() is None
      and sound.meter_cmd("x") is None, str(sound.tool("pactl")))
try:
    sound.read()
    refused = False
except store.Missing as e:
    refused = "not installed" in str(e)
check("... and reading says so instead of asking it", refused)
os.environ["PATH"] = keep
d = sound.read()
check("read: the outputs with the default marked", [(x["name"], x["title"], x["volume"], x["mute"], x["default"]) for x in d["outputs"]] ==
      [("out.hdmi", "Test HDMI Output", 40, False, False), ("out.usb", "Test USB Speakers", 30, False, True)], str(d["outputs"]))
check("read: the inputs, monitors of outputs left out", [(x["name"], x["volume"], x["default"]) for x in d["inputs"]] ==
      [("in.usb", 94, True), ("in.line", 100, False)], str(d["inputs"]))
check("read: the server's name", d["server"] == "PulseAudio (on Fake 1.0)")
check("reading changed nothing", sets() == [])
check("per cent from pactl's volume object (loudest channel)", sound.percent({"l": {"value": 32768}, "r": {"value": 19661}}) == 50
      and sound.percent({}) == 0 and sound.percent(None) == 0)
check("peak of a block of samples", abs(sound.peak(b"\x00\x40\x00\xc0\x00\x00") - 0.5) < 0.01 and sound.peak(b"") == 0.0 and sound.peak(b"\x01") == 0.0)
check("only device lines count as device events", sound.concerns_devices("Event 'change' on sink #50") and
      sound.concerns_devices("Event 'new' on source #3") and sound.concerns_devices("Event 'change' on server #0") and
      sound.concerns_devices("Event 'remove' on card #4") and not sound.concerns_devices("Event 'new' on sink-input #7")
      and not sound.concerns_devices("Event 'change' on client #9") and not sound.concerns_devices("Event 'new' on source-output #2"))
n = len(calls())
check("volume: clamped to 0..100, sent in per cent", sound.set_volume("output", "out.hdmi", 250) == 100 and dev("sinks", "out.hdmi")["volume"] == 100
      and sound.set_volume("output", "out.hdmi", -3) == 0 and sets(n) == ["pactl set-sink-volume out.hdmi 100%", "pactl set-sink-volume out.hdmi 0%"], str(sets(n)))
sound.set_volume("output", "out.hdmi", 40, log=False)
try:
    sound.set_default("output", "nope")
    err = ""
except Exception as e:
    err = str(e)
check("a refused change is an error with pactl's own line", "No such entity" in err, err)

# ---------------------------------------------------------------- the page
qapp = appmod.make_app()
reg = pages.registry()
entry = [e for e in pagelist.entries(reg) if e["name"] == "sound"]
check("--list-pages --json carries the page with its words", len(entry) == 1 and entry[0]["group"] == "System" and
      {"sound", "volume", "mute", "microphone", "output", "input", "mixer", "device"} <= set(entry[0]["keywords"].split())
      and "audio" in entry[0]["aliases"], str(entry))
missing = [q for q in ("sound", "microphone", "master volume", "mixer", "mute") if not any(p.id == "sound" for p, _i, _s in reg.search(q))]
check("search finds it", not missing, str(missing))
n0 = len(calls())
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
check("opens by its name and by an alias", win.open_page("volume") and win.current.id == "sound")
bw = win.widget_for("sound").control
settle()
o, i = bw.out, bw.inp
check("output drop-down: the real sinks, the default chosen", [o.combo.itemText(k) for k in range(o.combo.count())] ==
      ["Test HDMI Output", "Test USB Speakers"] and o.combo.currentData() == "out.usb", str(o.combo.currentData()))
check("master volume: slider and number", o.slider.value() == 30 and o.value.text() == "30" and (o.slider.minimum(), o.slider.maximum()) == (0, 100))
check("the slider has the Windows width (300 logical pixels), left-aligned", o.slider.width() == 300 and i.slider.width() == 300
      and bw.meter.width() == 300)
check("input drop-down: the real sources without monitors", [i.combo.itemData(k) for k in range(i.combo.count())] == ["in.usb", "in.line"]
      and i.combo.currentData() == "in.usb" and i.slider.value() == 94 and i.value.text() == "94")
check("speaker icon by loudness", o.glyph.glyph.code == soundpage.G_VOL[1] and soundpage.speaker_glyph(0, False) == soundpage.G_VOL[0]
      and soundpage.speaker_glyph(50, False) == soundpage.G_VOL[2] and soundpage.speaker_glyph(100, False) == soundpage.G_VOL[3]
      and soundpage.speaker_glyph(100, True) == soundpage.G_MUTE)
check("opening the page changed nothing", sets(n0) == [], str(sets(n0)))
check("no error line, the stored line names the server", not bw.note.isVisible() and "Fake 1.0" in bw.stored.text())
check("events: pactl subscribe runs while the page is shown", until(lambda: alive(pid_of("subscribe"))) and
      "pactl subscribe" in calls()[n0:])
check("meter: parec listens to the chosen input", until(lambda: alive(pid_of("parec"))) and
      any(c.startswith("parec --device=in.usb ") for c in calls()[n0:]), str([c for c in calls()[n0:] if c.startswith("parec")]))
check("no timer runs on the page", [t for t in bw.findChildren(QTimer) if t.isActive()] == [])
win.grab().save(os.path.join(SHOTS, "sound-dark.png"))

# ---- output
n = len(calls())
o.combo.setCurrentIndex(o.combo.findData("out.hdmi"))
o.combo.activated.emit(o.combo.currentIndex())
settle()
check("another output device: set-default-sink, and its volume is shown", sets(n) == ["pactl set-default-sink out.hdmi"]
      and state()["default_sink"] == "out.hdmi" and o.slider.value() == 40 and o.value.text() == "40", "%s %s" % (sets(n), o.slider.value()))
n = len(calls())
o.slider.setValue(55)                                # keys / wheel / a click on the groove: one final value
settle()
check("master volume 55: one write, the server has it", sets(n) == ["pactl set-sink-volume out.hdmi 55%"] and dev("sinks", "out.hdmi")["volume"] == 55
      and o.value.text() == "55" and o.glyph.glyph.code == soundpage.G_VOL[2], str(sets(n)))
n = len(calls())
o.slider.setSliderDown(True)
for v in range(56, 96):
    o.slider.setValue(v)
    pump(2)
o.slider.setSliderDown(False)                        # the release
settle()
w_ = sets(n)
check("dragging: only the newest value is sent while moving, the end value always", 1 <= len(w_) < 40 and
      w_[-1] == "pactl set-sink-volume out.hdmi 95%" and dev("sinks", "out.hdmi")["volume"] == 95 and o.slider.value() == 95, str(len(w_)))
n = len(calls())
o.glyph.clicked.emit()
settle()
check("a click on the speaker mutes", sets(n) == ["pactl set-sink-mute out.hdmi 1"] and dev("sinks", "out.hdmi")["mute"] is True
      and o.glyph.glyph.code == soundpage.G_MUTE and o.glyph.toolTip() == "Unmute", str(sets(n)))
o.glyph.clicked.emit()
settle()
check("... and unmutes", dev("sinks", "out.hdmi")["mute"] is False and o.glyph.glyph.code == soundpage.G_VOL[3])
with open(store.LOG_FILE()) as f:
    log = f.read()
check("changes are in the change log (not every step of a drag)", "default output device" in log and "output mute of out.hdmi" in log
      and "\t40 -> 55\t" in log and "\t55 -> 95\t" in log and "-> 56" not in log and "-> 94" not in log, log[-600:])

# ---- input
fixtures.w(W + "/sound.level", "16384")
check("meter: shows the microphone's level", until(lambda: abs(bw.meter.level - 0.5) < 0.03), str(bw.meter.level))
fixtures.w(W + "/sound.level", "0")
check("meter: silence is an empty bar", until(lambda: bw.meter.level == 0.0), str(bw.meter.level))
n = len(calls())
old_rec = pid_of("parec")
i.combo.setCurrentIndex(i.combo.findData("in.line"))
i.combo.activated.emit(i.combo.currentIndex())
settle()
check("another input device: set-default-source", sets(n) == ["pactl set-default-source in.line"] and state()["default_source"] == "in.line"
      and i.slider.value() == 100)
check("the meter follows to the new device (the old listener is gone)", until(lambda: any(c.startswith("parec --device=in.line ") for c in calls()[n:]))
      and until(lambda: not alive(old_rec)) and until(lambda: alive(pid_of("parec")) and pid_of("parec") != old_rec))
n = len(calls())
i.slider.setValue(70)
settle()
check("input volume 70", sets(n) == ["pactl set-source-volume in.line 70%"] and dev("sources", "in.line")["volume"] == 70 and i.value.text() == "70")
fixtures.w(W + "/sound.level", "20000")
until(lambda: bw.meter.level > 0.3)
n = len(calls())
i.glyph.clicked.emit()
settle()
check("a click on the microphone mutes it: grey icon, empty meter", sets(n) == ["pactl set-source-mute in.line 1"] and
      dev("sources", "in.line")["mute"] is True and i.glyph.glyph.colour == "s_disabled" and until(lambda: bw.meter.level == 0.0))
i.glyph.clicked.emit()
settle()
check("... and unmutes", dev("sources", "in.line")["mute"] is False and i.glyph.glyph.colour == "s_text" and until(lambda: bw.meter.level > 0.3))
fixtures.w(W + "/sound.level", "0")

# ---- changes from outside, by event
n, reads = len(calls()), bw.reads
outside(lambda st: st["sinks"][0].update(volume=77), "Event 'change' on sink #50")
check("a volume changed elsewhere (taskbar, keys) shows at once, by event", until(lambda: o.slider.value() == 77 and o.value.text() == "77")
      and sets(n) == [], "%s %s" % (o.slider.value(), sets(n)))
reads = bw.reads
outside(lambda st: st["sinks"].append({"name": "out.bt", "description": "Test Headphones", "volume": 20, "mute": False}),
        "Event 'new' on card #9\nEvent 'new' on sink #52")
check("a device plugged in appears in the drop-down", until(lambda: o.combo.count() == 3 and o.combo.findData("out.bt") == 2) and
      o.combo.currentData() == "out.hdmi")
outside(lambda st: (st["sinks"].pop(0), st.update(default_sink="out.bt")), "Event 'remove' on sink #50\nEvent 'change' on server #0")
check("the default device unplugged: the new default and its volume are shown", until(lambda: o.combo.count() == 2 and o.combo.currentData() == "out.bt"
      and o.slider.value() == 20), "%s %s" % (o.combo.currentData(), o.slider.value()))
settle()
reads = bw.reads
with open(W + "/sound.events", "a") as f:
    f.write("Event 'new' on sink-input #7\nEvent 'change' on client #3\nEvent 'remove' on sink-input #7\n")
pump(500)
check("streams and clients starting or ending cause no re-read", bw.reads == reads, "%d -> %d" % (reads, bw.reads))
check("none of this wrote anything", sets(n) == [], str(sets(n)))
outside(lambda st: st.update(sources=[s for s in st["sources"] if s.get("monitor_of")]), "Event 'remove' on source #51\nEvent 'remove' on source #52")
check("no input device left: the line says so, the input controls are off, the meter listener is gone",
      until(lambda: i.none.isVisible() and not i.slider.isEnabled() and not i.glyph.isEnabled() and bw.rec is None) and o.slider.isEnabled(),
      "%s %s" % (i.none.isVisible(), i.slider.isEnabled()))
outside(lambda st: st["sources"].append({"name": "in.usb", "description": "Test USB Microphone", "volume": 94, "mute": False}) or
        st.update(default_source="in.usb"), "Event 'new' on source #53")
check("plugged in again: it is back, with the meter", until(lambda: i.combo.count() == 1 and i.slider.isEnabled() and i.slider.value() == 94
      and bw.rec is not None and alive(pid_of("parec"))))

# ---- the links
n = len(calls())
win.widget_for("sound-mixer").control.click()
check("App volume and device preferences opens the taskbar's Volume Mixer", until(lambda: "nfua-taskbar --mixer" in calls()[n:]), str(calls()[n:]))
n = len(calls())
link = win.widget_for("sound-control-panel")
check("Sound Control Panel is offered (the classic Sound dialog, nfua-sound, is installed)", link is not None)
if link is not None:
    link.control.click()
    check("... and starts nfua-sound, not pavucontrol", until(lambda: any(c.strip() == "nfua-sound" for c in calls()[n:]))
          and not any(c.startswith("pavucontrol") for c in calls()[n:]), str(calls()[n:]))
started = []
soundpage.start = lambda cmd: started.append(list(cmd)) or True       # record, start nothing
WS = W + "/bin/nfua-sound"
bw.out.props.clicked.emit()
check("output Device properties: nfua-sound --device <the sink shown>", started == [[WS, "--device", bw.out.device["name"]]], str(started))
del started[:]
bw.inp.props.clicked.emit()
bw.inp.manage.clicked.emit()
check("input Device properties: --device <the source>; Recording devices: --tab recording",
      started == [[WS, "--device", bw.inp.device["name"]], [WS, "--tab", "recording"]], str(started))

# ---- nothing runs when the page is not shown
sub, rec = pid_of("subscribe"), pid_of("parec")
check("both listeners run while the page is shown", alive(sub) and alive(rec))
win.showMinimized()
check("window minimised: no listener is left", until(lambda: not alive(sub) and not alive(rec)) and bw.sub is None and bw.rec is None)
win.showNormal()
win.activateWindow()
bw.reread()
check("shown again: they are back", until(lambda: bw.sub is not None and bw.rec is not None and alive(pid_of("subscribe"))
      and alive(pid_of("parec")) and pid_of("subscribe") != sub))
sub, rec = pid_of("subscribe"), pid_of("parec")
settle()
n = len(calls())
win.open_page("display")
pump(300)
check("another page: the Sound page's processes are gone", until(lambda: not alive(sub) and not alive(rec)))
with open(W + "/sound.events", "a") as f:
    f.write("Event 'change' on sink #51\n")
pump(600)
check("page closed: an event wakes nothing (no pactl, no parec call)", [c for c in calls()[n:] if c.startswith(("pactl", "parec"))] == [],
      str(calls()[n:]))

# ---- the server does not answer
fixtures.w(W + "/sound.fail", "")
win.open_page("sound")
bw = win.widget_for("sound").control
settle()
check("no answer: one line, everything greyed out, no crash", bw.note.isVisible() and "does not answer" in bw.note.text()
      and "Connection refused" in bw.note.text() and not bw.out.slider.isEnabled() and not bw.inp.combo.isEnabled()
      and not bw.out.glyph.isEnabled(), bw.note.text())
n = len(calls())
bw.out.glyph.clicked.emit()
bw._moved("output", 10)
settle()
check("... and a click then changes nothing", sets(n) == [])
os.remove(W + "/sound.fail")
bw.reread()
settle()
check("the server is back: the page too", not bw.note.isVisible() and bw.out.slider.isEnabled() and bw.out.combo.currentData() == "out.bt"
      and until(lambda: bw.sub is not None))

# ---- light
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
img = bw.out.slider.grab().toImage()
check("light: the page follows the mode", look.MODE[0] == "light" and "#%06x" % (win.grab().toImage().pixel(appmod.NAV_W * 2 + 10, 10) & 0xffffff) == "#ffffff")
check("light: icon and meter colours contrast", theme.contrast(look.K["s_text"], look.K["s_bg"]) >= 4.5 and
      theme.contrast(look.K["s_accent"], look.K["s_bar_bg"]) >= 3.0)
fixtures.w(W + "/sound.level", "9000")
until(lambda: bw.meter.level > 0.2)
win.grab().save(os.path.join(SHOTS, "sound-light.png"))
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "dark"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.grab().save(os.path.join(SHOTS, "sound-dark-meter.png"))
sub, rec = pid_of("subscribe"), pid_of("parec")
win.close()
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
check("window closed: no listener is left", until(lambda: not alive(sub) and not alive(rec)))
look.stop(qapp)
print("sound: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
