"""The Sound dialog on a private hidden screen (run through nfua_hidden), against the pactl /
parec / paplay stand-ins: lists, badges, meters, Set Default, Disable / Enable, Show Disabled /
Disconnected, hot-plug through `pactl subscribe`, the Properties dialog (connector, profile,
device usage, volume, mute, balance, Listen), the Sounds and Communications tabs, server down,
and the end of every child process. Screenshots in shots/. Never touches :0 or the real sound
server (no real pactl is ever found: pa.tool() refuses tools outside the sandbox, and
PULSE_SERVER points nowhere)."""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

W0 = os.environ["W"]
FAKE = os.path.join(W0, "fake-gui")
BIN = subprocess.run([sys.executable, os.path.join(HERE, "tests", "fakepactl.py"), "install", FAKE],
                     stdout=subprocess.PIPE, check=True).stdout.decode().strip()
os.environ["W"] = FAKE
os.environ["NFUA_SOUND_SANDBOX"] = FAKE
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["PULSE_SERVER"] = "unix:/nonexistent/nfua-sound-test"
os.environ["NFUA_SOUND_SERVER"] = os.path.join(W0, "sound-gui.sock")
os.environ["NFUA_SOUND_RETRY_MS"] = "300"
# a private sound theme and xsettings file (the sandbox HOME)
THEME = os.path.join(os.environ["HOME"], ".local", "share", "sounds", "testtheme")
os.makedirs(os.path.join(THEME, "stereo"), exist_ok=True)
with open(os.path.join(THEME, "index.theme"), "w") as f:
    f.write("[Sound Theme]\nName=Test Theme\nDirectories=stereo\n\n[stereo]\nOutputProfile=stereo\n")
for n in ("device-added", "bell", "audio-test-signal", "audio-channel-front-left", "my-own-event"):
    open(os.path.join(THEME, "stereo", n + ".oga"), "wb").close()
XS = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ["HOME"], ".config"),
                  "xfce4", "xfconf", "xfce-perchannel-xml")
os.makedirs(XS, exist_ok=True)
with open(os.path.join(XS, "xsettings.xml"), "w") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0">\n'
            ' <property name="Net" type="empty">\n  <property name="SoundThemeName" type="string" value="testtheme"/>\n'
            '  <property name="EnableEventSounds" type="bool" value="true"/>\n </property>\n</channel>\n')

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-sound")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QRadioButton   # noqa: E402

from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import fakepactl   # noqa: E402
import app   # noqa: E402
import pa   # noqa: E402

t = Checks("gui")
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
USB_OUT = "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo"
USB_IN = "alsa_input.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.mono-fallback"
HDMI = "alsa_output.pci-0000_2b_00.1.hdmi-stereo"
ONB_OUT = "alsa_output.pci-0000_2d_00.4.analog-stereo"
ONB_51 = "alsa_output.pci-0000_2d_00.4.analog-surround-51"
ONB_IN = "alsa_input.pci-0000_2d_00.4.analog-stereo"
USB_CARD = "alsa_card.usb-C-Media_Electronics_Inc._USB_Audio_Device-00"
ONB_CARD = "alsa_card.pci-0000_2d_00.4"


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        spin(40)
    try:
        return bool(cond())
    except Exception:
        return False


def shot(path, wid):
    """A picture of one window, after it has painted its latest state."""
    from nfua_common.qt import widgets
    for w in QApplication.topLevelWidgets():
        if w.isVisible() and int(w.winId()) == wid:
            widgets.wait_painted(w, 3.0)
    spin(350)
    hidden.shot(path, wid)


def calls():
    with open(os.path.join(FAKE, "sound.calls")) as f:
        return [l.strip() for l in f]


def state():
    with open(os.path.join(FAKE, "sound.json")) as f:
        return json.load(f)


def edit_state(fn, *events):
    def change(st):
        fn(st)
        return 0, True
    fakepactl.locked(change)
    for e in events:
        fakepactl.event(e)


def settled(dlg, seconds=6.0):
    spin(150)
    return until(lambda: not dlg.jobs.busy() and not dlg.debounce.isActive(), seconds)


def shown_titles(dlg, direction):
    return [(dlg.snap.device(k).title, dlg.snap.device(k).status) for k in
            [dlg.lists[direction].item(i).data(app.ROLE) for i in range(dlg.lists[direction].count())]]


def select(dlg, direction, key):
    lst = dlg.lists[direction]
    for i in range(lst.count()):
        if lst.item(i).data(app.ROLE) == key:
            lst.setCurrentRow(i)
            return True
    return False


def menu_texts(dlg):
    return [a.text().replace("&", "") for a in dlg.menu.actions() if a.text()]


def trigger(dlg, text):
    for a in dlg.menu.actions():
        if a.text().replace("&", "") == text:
            dlg.menu.close()
            a.trigger()
            return True
    dlg.menu.close()
    return False


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(") ")[1][0] != "Z"
    except OSError:
        return False


qa, dlg = app.build(2.0)
dlg.show()
dlg.start()


def s_start():
    t.ok(until(lambda: dlg.snap is not None and dlg.paint_watch.painted), "the devices are read and painted")
    t.eq(shown_titles(dlg, "playback"), [("MON27Q", "Ready"), ("Speakers", "Default Device"), ("Line Out", "Ready")],
         "Playback: monitor name, Speakers (Default Device), Line Out")
    t.eq(shown_titles(dlg, "recording"), [("Microphone", "Default Device"), ("Front Microphone", "Not plugged in")],
         "Recording: USB microphone (default), on-board mic Not plugged in (monitors left out)")
    t.ok(dlg.sub is not None and until(lambda: os.path.exists(os.path.join(FAKE, "sound.subscribe.pid"))),
         "pactl subscribe runs while the window is open")
    t.ok(until(lambda: sorted(dlg.meters) == sorted([HDMI, USB_OUT, ONB_OUT])), "a meter per playback device on the Playback tab")
    t.ok(all("node.passive=true" in " ".join(p.arguments()) for p in dlg.meters.values()), "... each a passive parec")
    select(dlg, "playback", USB_OUT)
    sd, pr = dlg.buttons["playback"]
    t.ok(not sd.isEnabled() and pr.isEnabled(), "default device selected: Set Default off, Properties on")
    select(dlg, "playback", HDMI)
    t.ok(sd.isEnabled(), "another device selected: Set Default on")
    shot(os.path.join(SHOTS, "sound-playback-dark.png"), int(dlg.winId()))


def s_meter():
    with open(os.path.join(FAKE, "levels.json"), "w") as f:
        json.dump({HDMI + ".monitor": 20000}, f)
    t.ok(until(lambda: dlg.levels.get(HDMI, 0) > 0.4), "the meter of the HDMI device follows its monitor's level")
    t.ok(dlg.levels.get(USB_OUT, 0) == 0, "... the others stay at 0")
    spin(200)
    shot(os.path.join(SHOTS, "sound-meter-dark.png"), int(dlg.winId()))
    with open(os.path.join(FAKE, "levels.json"), "w") as f:
        json.dump({}, f)
    t.ok(until(lambda: dlg.levels.get(HDMI, 0) < 0.05), "... and falls back to 0")


def s_default():
    n = len(calls())
    select(dlg, "playback", HDMI)
    dlg.buttons["playback"][0].click()
    t.ok(until(lambda: state()["default_sink"] == HDMI), "Set Default: pactl set-default-sink")
    t.ok(settled(dlg) and until(lambda: dict(shown_titles(dlg, "playback"))["MON27Q"] == "Default Device"),
         "... the list shows MON27Q as Default Device (from the subscribe event)")
    t.ok(any(c == "pactl set-default-sink %s" % HDMI for c in calls()[n:]), "... exactly one set-default-sink call")
    log = open(pa.log_path()).read().splitlines()
    t.ok(log and "undo: pactl set-default-sink %s" % USB_OUT in log[-1], "changes.log line with the undo command")
    dlg.set_default_selected("playback")              # already default: nothing happens
    spin(200)
    t.eq(len([c for c in calls()[n:] if "set-default" in c]), 1, "Set Default on the default device runs nothing")


def s_tabs_meters():
    dlg.show_tab("recording")
    t.ok(until(lambda: sorted(dlg.meters) == [USB_IN]), "Recording tab: meters for the recording devices only (none for an unplugged one)")
    def live():
        pids = [int(x) for x in open(os.path.join(FAKE, "parec.pids")).read().split()]
        return [open("/proc/%d/cmdline" % p).read().split("\0")[3] for p in pids if alive(p)]
    t.ok(until(lambda: live() == ["--device=" + USB_IN]), "the playback meters have ended", live())
    dlg.showMinimized()
    t.ok(until(lambda: dlg.meters == {}), "minimized: no meters")
    dlg.showNormal()
    dlg.activateWindow()
    t.ok(until(lambda: sorted(dlg.meters) == [USB_IN]), "restored: the meter is back")
    shot(os.path.join(SHOTS, "sound-recording-dark.png"), int(dlg.winId()))


def s_show_toggles():
    lst = dlg.lists["recording"]
    dlg.context_menu("recording", lst.visualItemRect(lst.item(1)).center())
    texts = menu_texts(dlg)
    t.ok("Show Disabled Devices" in texts and "Show Disconnected Devices" in texts and "Properties" in texts,
         "right-click: Show Disabled / Disconnected, Properties", texts)
    t.ok("Disable" in texts and "Test" not in texts, "... Disable; no Test on a recording device", texts)
    trigger(dlg, "Show Disconnected Devices")
    t.ok(until(lambda: shown_titles(dlg, "recording") == [("Microphone", "Default Device")]),
         "Show Disconnected Devices off: the unplugged mic is hidden")
    t.eq(json.load(open(app.cfg_path())).get("show_disconnected"), False, "... saved")
    dlg.apply_setting("show_disconnected", True)
    t.eq(len(shown_titles(dlg, "recording")), 2, "on again: shown again")


def s_hotplug():
    def plug(st):
        c = fakepactl.card_of(st, ONB_CARD)
        c["ports"]["analog-input-front-mic"]["availability"] = "available"
    edit_state(plug, "Event 'change' on card #50")
    t.ok(until(lambda: ("Front Microphone", "Ready") in shown_titles(dlg, "recording")),
         "a jack plugged in elsewhere: the mic turns Ready (pactl subscribe, no polling)")
    t.ok(until(lambda: ONB_IN in dlg.meters), "... and gets its meter")


def s_disable_enable():
    dlg.show_tab("playback")
    lst = dlg.lists["playback"]
    select(dlg, "playback", USB_OUT)
    dlg.context_menu("playback", lst.visualItemRect(lst.currentItem()).center())
    texts = menu_texts(dlg)
    t.ok("Test" in texts and "Disable" in texts and "Set as Default Device" in texts, "playback right-click: Test, Disable, Set as Default Device", texts)
    trigger(dlg, "Disable")
    t.ok(until(lambda: fakepactl.card_of(state(), USB_CARD)["active"] == "input:mono-fallback"),
         "Disable the USB speakers: card profile input-only (the mic stays)")
    t.ok(settled(dlg) and until(lambda: ("Speakers", "Disabled") in shown_titles(dlg, "playback")),
         "... shown as Disabled (Show Disabled Devices)")
    t.ok(("Microphone", "Default Device") in shown_titles(dlg, "recording"), "... the USB mic is still there")
    st = json.load(open(app.state_path()))
    t.eq(st["before_disable"].get(USB_CARD + ":playback"), "output:analog-stereo+input:mono-fallback", "the profile before Disable is remembered")
    dlg.apply_setting("show_disabled", False)
    t.ok(("Speakers", "Disabled") not in shown_titles(dlg, "playback"), "Show Disabled Devices off: hidden")
    dlg.apply_setting("show_disabled", True)
    shot(os.path.join(SHOTS, "sound-disabled-dark.png"), int(dlg.winId()))
    key = "card:%s:playback" % USB_CARD
    select(dlg, "playback", key)
    dlg.context_menu("playback", lst.visualItemRect(lst.currentItem()).center())
    texts = menu_texts(dlg)
    t.ok("Enable" in texts and "Test" not in texts and "Set as Default Device" not in texts, "disabled device: Enable only", texts)
    trigger(dlg, "Enable")
    t.ok(until(lambda: fakepactl.card_of(state(), USB_CARD)["active"] == "output:analog-stereo+input:mono-fallback"),
         "Enable: back to the remembered profile")
    t.ok(settled(dlg) and until(lambda: ("Speakers", "Ready") in shown_titles(dlg, "playback")), "... the speakers are back")


def s_test_sound():
    lst = dlg.lists["playback"]
    select(dlg, "playback", ONB_OUT)
    dlg.context_menu("playback", lst.visualItemRect(lst.currentItem()).center())
    n = len(calls())
    trigger(dlg, "Test")
    t.ok(until(lambda: any(c.startswith("paplay") and "--device=%s" % ONB_OUT in c and "audio-test-signal." in c
                           for c in calls()[n:])), "Test: paplay of the theme's test signal on that device")


def s_props():
    n = len(calls())
    dlg.show_tab("playback")
    pd = dlg.open_props(ONB_OUT)
    t.ok(pd is not None and until(lambda: pd.isVisible()), "Properties opens")
    t.eq(pd.windowTitle(), "Line Out Properties", "title")
    t.eq([pd.tabs.tabText(i) for i in range(pd.tabs.count()) if pd.tabs.isTabVisible(i)], ["General", "Levels", "Advanced"],
         "tabs of a playback device (no Listen)")
    t.eq([pd.port.itemData(i) for i in range(pd.port.count())], ["analog-output-lineout", "analog-output-headphones"], "connectors")
    t.eq(pd.port.itemText(1), "Headphones (unplugged)", "an unplugged connector says so")
    t.eq(pd.usage.currentIndex(), 0, "Device usage: Use this device")
    t.ok(not pd.devprops.isEnabled(), "controller Properties off without Device Manager in the sandbox")
    shot(os.path.join(SHOTS, "sound-props-general-dark.png"), int(pd.winId()))
    t.ok(not pd.apply_btn.isEnabled(), "Apply off before a change")
    pd.port.setCurrentIndex(1)
    pd.port.activated.emit(1)
    t.ok(pd.apply_btn.isEnabled(), "a connector chosen: Apply on")
    t.eq(len([c for c in calls()[n:] if "set-sink-port" in c]), 0, "... nothing sent before Apply")
    pd.apply_btn.click()
    t.ok(until(lambda: [d for d in state()["sinks"] if d["name"] == ONB_OUT][0]["active_port"] == "analog-output-headphones"),
         "Apply: pactl set-sink-port ... analog-output-headphones")
    t.ok(settled(dlg) and until(lambda: dlg.snap.device(ONB_OUT).title == "Headphones"), "the list shows Headphones now")
    t.ok(until(lambda: pd.windowTitle() == "Headphones Properties"), "the open dialog follows")
    log = open(pa.log_path()).read().splitlines()
    t.ok("undo: pactl set-sink-port %s analog-output-lineout" % ONB_OUT in log[-1], "changes.log: undo puts Line Out back")

    # Levels: live volume, the last value always sent, balance kept
    pd.tabs.setCurrentIndex(1)
    n = len(calls())
    pd.slider.sliderPressed.emit()
    for v in range(40, 71, 3):
        pd.slider.setValue(v)
        spin(5)
    pd.slider.setValue(70)
    pd.slider.sliderReleased.emit()
    t.ok(until(lambda: [d for d in state()["sinks"] if d["name"] == ONB_OUT][0]["vol"] == [70, 70]),
         "volume slider: the value it ends on is sent (70 %)")
    sent = [c for c in calls()[n:] if "set-sink-volume" in c]
    t.ok(1 <= len(sent) <= 11, "... only the newest values while moving (%d calls for 11 moves)" % len(sent))
    pd.open_balance()
    t.ok(pd.bal_box.isVisible() and len(pd.bal_sliders) == 2, "Balance: one slider per channel (L, R)")
    pd.bal_sliders[1].setValue(50)
    t.ok(until(lambda: [d for d in state()["sinks"] if d["name"] == ONB_OUT][0]["vol"] == [70, 50]), "balance: R to 50 %")
    settled(dlg)
    pd.slider.setValue(35)
    pd.send_volume()
    t.ok(until(lambda: [d for d in state()["sinks"] if d["name"] == ONB_OUT][0]["vol"] == [35, 25]),
         "master volume keeps the balance (70/50 -> 35/25)")
    pd.mute.click()
    t.ok(until(lambda: [d for d in state()["sinks"] if d["name"] == ONB_OUT][0]["mute"]), "mute button: pactl set-sink-mute 1")
    settled(dlg)
    shot(os.path.join(SHOTS, "sound-props-levels-dark.png"), int(pd.winId()))
    pd.mute.click()
    t.ok(until(lambda: not [d for d in state()["sinks"] if d["name"] == ONB_OUT][0]["mute"]), "... and unmute")

    pd.tabs.setCurrentIndex(2)
    t.eq(pd.format.currentText(), "2 channel, 32 bit, 48000 Hz (Studio Quality)", "Advanced: the format, read-only")
    t.ok(not pd.format.isEnabled() and pd.test.isVisible(), "... not changeable; Test button there")
    shot(os.path.join(SHOTS, "sound-props-advanced-dark.png"), int(pd.winId()))

    # profile: surround 5.1 has no input: the on-board mic turns Disabled; usage follows the profile
    pd.tabs.setCurrentIndex(0)
    i = pd.profile.findData("output:analog-surround-51")
    t.ok(i >= 0, "profile list has Analog Surround 5.1 Output")
    t.ok(not pd.profile.model().item(pd.profile.findData("input:analog-stereo")).isEnabled(), "an unavailable profile cannot be chosen")
    pd.profile.setCurrentIndex(i)
    pd.profile.activated.emit(i)
    t.eq(pd.usage.currentIndex(), 0, "5.1 keeps the output: usage still Use this device")
    pd.ok.click()
    t.ok(until(lambda: fakepactl.card_of(state(), ONB_CARD)["active"] == "output:analog-surround-51"), "OK: pactl set-card-profile ... surround-51")
    t.ok(settled(dlg) and until(lambda: len(dlg.snap.device(ONB_51).channels) == 6),
         "the device is now the 5.1 sink (a new name, as PipeWire does) with 6 channels")
    t.ok(until(lambda: ("Microphone", "Disabled") in shown_titles(dlg, "recording")), "... and the on-board mic shows as Disabled")
    t.ok(ONB_OUT not in dlg.props and ONB_51 not in dlg.props, "OK closed the dialog")


def s_usage():
    pd = dlg.open_props(ONB_51)
    pd.usage.setCurrentIndex(1)
    pd.usage.activated.emit(1)
    t.eq(pd.profile.currentData(), "off", "Don't use this device: the profile drop-down goes to Off (no input-only profile available)")
    pd.apply_btn.click()
    t.ok(until(lambda: fakepactl.card_of(state(), ONB_CARD)["active"] == "off"), "Apply: card off")
    t.ok(settled(dlg) and until(lambda: pd.dev.disabled), "the open dialog follows to the disabled device")
    t.ok(not pd.tabs.isTabVisible(1) and not pd.tabs.isTabVisible(2), "... Levels and Advanced hidden for a disabled device")
    pd.usage.setCurrentIndex(0)
    pd.usage.activated.emit(0)
    t.eq(pd.profile.currentData(), "output:analog-surround-51", "Use this device: the profile from before comes back")
    pd.ok.click()
    t.ok(until(lambda: fakepactl.card_of(state(), ONB_CARD)["active"] == "output:analog-surround-51"), "OK: enabled again")
    settled(dlg)
    pd = dlg.open_props(ONB_51)
    i = pd.profile.findData("output:analog-stereo+input:analog-stereo")
    pd.profile.setCurrentIndex(i)
    pd.profile.activated.emit(i)
    pd.ok.click()
    t.ok(until(lambda: fakepactl.card_of(state(), ONB_CARD)["active"] == "output:analog-stereo+input:analog-stereo"), "back to duplex")
    settled(dlg)


def s_listen():
    n = len(calls())
    dlg.show_tab("recording")
    pd = dlg.open_props(USB_IN)
    t.ok(pd.tabs.isTabVisible(pd.listen_index), "a recording device has the Listen tab")
    pd.tabs.setCurrentIndex(pd.listen_index)
    t.ok(not pd.listen.isChecked() and not pd.through.isEnabled(), "Listen off at first; drop-down off")
    pd.listen.setChecked(True)
    i = pd.through.findData(HDMI)
    pd.through.setCurrentIndex(i)
    pd.through.activated.emit(i)
    shot(os.path.join(SHOTS, "sound-props-listen-dark.png"), int(pd.winId()))
    pd.apply_btn.click()
    t.ok(until(lambda: any(m["name"] == "module-loopback" and "nfua-sound.listen=" + USB_IN in m["argument"]
                           for m in state()["modules"])), "Apply: a loopback module tagged nfua-sound.listen")
    m = [m for m in state()["modules"] if "nfua-sound.listen" in m["argument"]][0]
    t.ok("source=%s" % USB_IN in m["argument"] and "sink=%s" % HDMI in m["argument"], "... from the mic to the HDMI device")
    t.ok(settled(dlg) and until(lambda: pd.listen.isChecked()), "the dialog reads it back as on")
    pd.through.setCurrentIndex(0)
    pd.through.activated.emit(0)
    pd.apply_btn.click()
    t.ok(until(lambda: [x for x in state()["modules"] if "nfua-sound.listen" in x["argument"]] and
               "sink=" not in [x for x in state()["modules"] if "nfua-sound.listen" in x["argument"]][0]["argument"]),
         "another playback device (Default): the module is replaced")
    settled(dlg)
    pd.listen.setChecked(False)
    pd.apply_btn.click()
    t.ok(until(lambda: not [x for x in state()["modules"] if "nfua-sound.listen" in x["argument"]]), "Listen off: our module unloaded")
    t.ok(any(x["argument"] == "source=foreign sink=elsewhere" for x in state()["modules"]), "the foreign loopback is untouched")
    t.ok(not any("unload-module 536870917" in c for c in calls()), "... never unloaded")
    log = open(pa.log_path()).read()
    t.ok("listen to %s" % USB_IN in log and "undo: pactl unload-module" in log, "changes.log: Listen with its undo")
    pd.close()
    settled(dlg)


def s_sounds():
    from PyQt6.QtWidgets import QFileDialog
    dlg.show_tab("sounds")
    t.ok(until(lambda: dlg.events.count() > 0), "Sounds tab: events listed")
    t.ok(dlg.scheme.isEnabled(), "Sound Scheme selector is unlocked")
    t.ok(dlg.enable_sounds_cb.isChecked(), "Enable event sounds is checked by default")
    t.eq(dlg.scheme.currentData(), "nfua-default", "default scheme is NFUA Default")
    t.eq(dlg.scheme.currentText(), "NFUA Default", "default scheme label")
    names = [dlg.events.item(i).text() for i in range(dlg.events.count())]
    for must in ("Notification", "Error", "Exclamation", "Device Connect", "Device Disconnect", "Empty Trash"):
        t.ok(must in names, "Sounds tab lists %s" % must)
    t.ok(not dlg.test_btn.isEnabled(), "Test off before a choice")
    row_notif = names.index("Notification")
    dlg.events.setCurrentRow(row_notif)
    t.eq(dlg.event_file.text(), "message.wav", "Notification uses message.wav in NFUA Default")
    n = len(calls())
    dlg.test_btn.click()
    t.ok(until(lambda: any(c.startswith("paplay") and c.endswith("message.wav") for c in calls()[n:])),
         "Test plays NFUA Default Notification (paplay)")

    # switch to Test Theme (discovered in sandbox XDG_DATA_HOME)
    idx_tt = dlg.scheme.findData("testtheme")
    t.ok(idx_tt >= 0, "discovered testtheme appears in Sound Scheme selector")
    dlg.scheme.setCurrentIndex(idx_tt)
    dlg.scheme_chosen(idx_tt)
    dc_row = [dlg.events.item(i).text() for i in range(dlg.events.count())].index("Device Connect")
    dlg.events.setCurrentRow(dc_row)
    t.eq(dlg.event_file.text(), "device-added.oga", "testtheme Device Connect uses device-added.oga")
    n = len(calls())
    dlg.test_btn.click()
    t.ok(until(lambda: any(c.startswith("paplay") and c.endswith("device-added.oga") for c in calls()[n:])),
         "Test plays testtheme Device Connect")

    # No Sounds disables event sounds cleanly
    idx_none = dlg.scheme.findData("none")
    dlg.scheme.setCurrentIndex(idx_none)
    dlg.scheme_chosen(idx_none)
    dlg.events.setCurrentRow(0)
    t.eq(dlg.event_file.text(), "(None)", "No Sounds clears event sounds")
    t.ok(not dlg.test_btn.isEnabled() and not dlg.none_btn.isEnabled(), "Test and (None) off when sound is (None)")

    # Back to NFUA Default, test (None) override + Browse… override + Enable event sounds toggle
    idx_def = dlg.scheme.findData("nfua-default")
    dlg.scheme.setCurrentIndex(idx_def)
    dlg.scheme_chosen(idx_def)
    names = [dlg.events.item(i).text() for i in range(dlg.events.count())]
    dlg.events.setCurrentRow(names.index("Notification"))
    dlg.none_btn.click()
    t.eq(dlg.scheme.currentData(), "custom", "(None) override switches scheme to Custom")
    t.eq(dlg.event_file.text(), "(None)", "Notification overridden to (None)")
    custom_pick = os.path.join(THEME, "stereo", "my-own-event.oga")
    orig_fd = QFileDialog.getOpenFileName
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **kw: (custom_pick, ""))
    try:
        dlg.browse_btn.click()
    finally:
        QFileDialog.getOpenFileName = orig_fd
    t.eq(dlg.event_file.text(), "my-own-event.oga", "Browse… override applies selected file")
    t.eq(dlg.scheme.currentData(), "custom", "scheme stays Custom")
    dlg.enable_sounds_cb.setChecked(False)
    t.eq(json.load(open(app.cfg_path())).get("enable_event_sounds"), False, "Enable event sounds=False saved")
    dlg.enable_sounds_cb.setChecked(True)
    # reset back to NFUA Default
    dlg.scheme.setCurrentIndex(idx_def)
    dlg.scheme_chosen(idx_def)
    t.ok(until(lambda: dlg.meters == {}), "no meters on the Sounds tab")
    shot(os.path.join(SHOTS, "sound-sounds-dark.png"), int(dlg.winId()))


def s_comms():
    dlg.show_tab("communications")
    rbs = dlg.findChildren(QRadioButton)
    t.eq([(r.isEnabled(), r.isChecked()) for r in rbs], [(False, False), (False, False), (False, False), (True, True)],
         "Communications: only Do nothing is real (and chosen)")
    shot(os.path.join(SHOTS, "sound-comms-dark.png"), int(dlg.winId()))


def s_open_device():
    r = app.open_device(dlg, "MON27Q")
    t.eq(r, "OK", "--device by title")
    t.ok(dlg.current_tab() == "playback" and HDMI in dlg.props, "... its Properties open on the Playback tab")
    dlg.props[HDMI].close()
    t.ok(app.open_device(dlg, "no such device").startswith("ERR"), "--device unknown: ERR")


def _usb_sink():
    return [d for d in state()["sinks"] if d["name"] == USB_OUT][0]


def s_over_100():
    """Wave B2: a level above 100 % (set elsewhere) is not cut to 100 % by moving another control."""
    def loud(st):
        [d for d in st["sinks"] if d["name"] == USB_OUT][0]["vol"] = [130, 120]
    edit_state(loud, "Event 'change' on sink #%d" % _usb_sink()["index"])
    t.ok(settled(dlg) and until(lambda: dlg.snap.device(USB_OUT).volume == 130), "the stand-in sink is at 130 / 120 %")
    pd = dlg.open_props(USB_OUT)
    t.ok(pd is not None and until(lambda: pd.isVisible()), "Properties of the loud device")
    pd.tabs.setCurrentIndex(1)
    t.eq((pd.slider.value(), pd.vol_value.text()), (100, "130"), "the slider shows its end, the box the real 130")
    t.ok("Above 100" in pd.vol_value.toolTip(), "... with a tip that says so", pd.vol_value.toolTip())
    pd.open_balance()
    pd.bal_sliders[0].setValue(90)                 # L moved: R keeps its 120 %
    t.ok(until(lambda: _usb_sink()["vol"] == [90, 120]), "balance: L to 90 %, R stays at 120 % (was cut to 100)",
         _usb_sink()["vol"])
    settled(dlg)
    pd.slider.setValue(60)
    pd.send_volume()
    t.ok(until(lambda: _usb_sink()["vol"] == [45, 60]), "master to 60 %: the balance from the real levels (90/120 -> 45/60)",
         _usb_sink()["vol"])
    settled(dlg)
    pd.reject()
    t.ok(until(lambda: USB_OUT not in dlg.props), "closed")


def s_unplug():
    """Wave B2: the USB card is pulled out while its Properties are open, then plugged in again."""
    pd = dlg.open_props(USB_OUT)
    t.ok(pd is not None and until(lambda: pd.isVisible()), "Properties of the USB speakers")
    pd.tabs.setCurrentIndex(1)
    keep = {}

    def pull(st):
        keep["card"] = fakepactl.card_of(st, USB_CARD)
        keep["sinks"] = [d for d in st["sinks"] if d.get("card") == USB_CARD]
        keep["sources"] = [d for d in st["sources"] if d.get("card") == USB_CARD]
        st["cards"] = [c for c in st["cards"] if c["name"] != USB_CARD]
        st["sinks"] = [d for d in st["sinks"] if d.get("card") != USB_CARD]
        st["sources"] = [d for d in st["sources"] if d.get("card") != USB_CARD]
    idx = _usb_sink()["index"]
    edit_state(pull, "Event 'remove' on sink #%d" % idx, "Event 'remove' on card #49")
    t.ok(until(lambda: pd.gone), "unplugged: the open dialog knows the device is gone")
    t.ok(pd.message.isVisible() and "gone" in pd.message.text(), "... says so")
    t.ok(not pd.levels_page.isEnabled() and not pd.tabs.widget(0).isEnabled(), "... and every page is greyed")
    n = len(calls())
    pd.slider.setValue(20)
    pd.send_volume()
    pd.mute_clicked(True)
    pd.mark("port")
    t.eq((pd.apply(), pd.apply_btn.isEnabled()), (0, False), "Apply sends nothing for a gone device")
    spin(300)
    t.eq([c for c in calls()[n:] if "set-sink" in c or "set-card" in c], [], "nothing was sent to the server for it")
    t.ok(pd.isVisible(), "the dialog stays open (no crash)")

    def back(st):
        st["cards"].append(keep["card"])
        st["sinks"].extend(keep["sinks"])
        st["sources"].extend(keep["sources"])
    edit_state(back, "Event 'new' on card #49", "Event 'new' on sink #%d" % idx)
    t.ok(until(lambda: not pd.gone), "plugged in again: the dialog follows the device")
    t.ok(not pd.message.isVisible() and pd.levels_page.isEnabled(), "... the message goes, the pages wake up")
    pd.reject()
    t.ok(until(lambda: USB_OUT not in dlg.props), "closed")
    t.eq(props_amp(), "Speakers &&&& Mic", "a controller name with & is doubled in its label")


def props_amp():
    import props
    return props.amp("Speakers && Mic")


def s_buddy():
    from PyQt6.QtWidgets import QLabel
    lab = [l for l in dlg.findChildren(QLabel) if l.text() == "Sound Sc&heme:"]
    t.ok(lab and lab[0].buddy() is dlg.scheme, "Sound Scheme's access key has its field (setBuddy)")


def s_server_down():
    open(os.path.join(FAKE, "sound.fail"), "w").close()
    fakepactl.event("Event 'change' on server #0")
    t.ok(until(lambda: dlg.error is not None and dlg.lists["playback"].count() == 0), "server down: the lists say so")
    t.ok("does not answer" in dlg.lists["playback"].message, "... with the reason")
    dlg.show_tab("playback")
    spin(100)
    shot(os.path.join(SHOTS, "sound-serverdown-dark.png"), int(dlg.winId()))
    os.remove(os.path.join(FAKE, "sound.fail"))
    t.ok(until(lambda: dlg.error is None and dlg.lists["playback"].count() == 3, 6), "server back: read again, listed again")
    t.ok(until(lambda: dlg.sub is not None), "... and subscribed again")


def s_safety():
    real = [c for c in calls() if not c.startswith(("pactl", "parec", "paplay"))]
    t.eq(real, [], "every call went to a stand-in")
    t.ok(os.path.realpath(pa.tool("pactl")).startswith(os.path.realpath(FAKE)), "pa.tool finds only the sandbox pactl")


def s_close():
    sub_pid = int(open(os.path.join(FAKE, "sound.subscribe.pid")).read())
    parecs = [int(x) for x in open(os.path.join(FAKE, "parec.pids")).read().split()]
    dlg.show_tab("playback")
    until(lambda: len(dlg.meters) == 3)
    dlg.close()
    t.ok(until(lambda: not alive(sub_pid)), "closed: pactl subscribe has ended")
    parecs = [int(x) for x in open(os.path.join(FAKE, "parec.pids")).read().split()]
    t.ok(until(lambda: not any(alive(p) for p in parecs)), "closed: every meter (parec) has ended")


for fn in (s_start, s_meter, s_default, s_tabs_meters, s_show_toggles, s_hotplug, s_disable_enable, s_test_sound,
           s_props, s_usage, s_listen, s_sounds, s_comms, s_open_device, s_over_100, s_unplug, s_buddy, s_server_down,
           s_safety, s_close):
    t.section(fn)
rc = t.finish()
os.environ["NFUA_COMMON_LEAVE"] = os.environ.get("NFUA_COMMON_LEAVE", "")
from nfua_common.qt import leave   # noqa: E402
leave.leave(rc)
