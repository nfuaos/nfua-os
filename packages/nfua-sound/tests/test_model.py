"""The back end (pa.py) against the pactl stand-in: reading, the device list as the classic dialog shows
it, every change and its line in changes.log, Disable / Enable by card profile, Listen with a
tagged loopback that never touches a foreign module, and the fence (no real tool under a
harness). No screen. Never talks to the real sound server."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

W = tempfile.mkdtemp(prefix="nfua-sound-model-", dir=os.environ.get("XDG_RUNTIME_DIR") or None)
os.environ["W"] = W
os.environ["NFUA_SOUND_SANDBOX"] = W
os.environ["XDG_CONFIG_HOME"] = os.path.join(W, "config")
os.environ["PULSE_SERVER"] = "unix:/nonexistent/nfua-sound-test"
REAL_PATH = os.environ.get("PATH", "")
BIN = subprocess.run([sys.executable, os.path.join(HERE, "tests", "fakepactl.py"), "install", W],
                     stdout=subprocess.PIPE, check=True).stdout.decode().strip()
os.environ["PATH"] = BIN + ":" + REAL_PATH

import wire  # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
import pa   # noqa: E402

t = Checks("model")
USB_OUT = "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo"
USB_IN = "alsa_input.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.mono-fallback"
HDMI = "alsa_output.pci-0000_2b_00.1.hdmi-stereo"
ONB_OUT = "alsa_output.pci-0000_2d_00.4.analog-stereo"
ONB_IN = "alsa_input.pci-0000_2d_00.4.analog-stereo"
USB_CARD = "alsa_card.usb-C-Media_Electronics_Inc._USB_Audio_Device-00"
ONB_CARD = "alsa_card.pci-0000_2d_00.4"


def calls():
    with open(os.path.join(W, "sound.calls")) as f:
        return [l.strip() for l in f]


def log_lines():
    try:
        with open(pa.log_path()) as f:
            return [l.rstrip("\n") for l in f]
    except OSError:
        return []


def state():
    with open(os.path.join(W, "sound.json")) as f:
        return json.load(f)


print("--", "fence")
t.ok(pa.tool("pactl") == os.path.join(BIN, "pactl"), "the stand-in pactl is used")
os.environ["PATH"] = REAL_PATH
t.ok(pa.tool("pactl") is None, "under a harness the real pactl is never used (outside the sandbox)")
t.ok(pa.tool("paplay") is None and pa.tool("parec") is None, "... nor the real paplay / parec")
t.raises(pa.Missing, pa.read, "read() without a stand-in: Missing, no real call")
os.environ["PATH"] = BIN + ":" + REAL_PATH

print("--", "read")
s = pa.read()
t.eq(s.server, "PulseAudio (on PipeWire 1.6.2)", "server name")
pb = {d.name: d for d in s.devices["playback"]}
rc = {d.name: d for d in s.devices["recording"]}
t.eq(sorted(pb), sorted([HDMI, USB_OUT, ONB_OUT]), "three playback devices, no monitors")
t.eq(sorted(rc), sorted([USB_IN, ONB_IN]), "two recording devices, monitors left out")
t.eq((pb[HDMI].title, pb[HDMI].controller, pb[HDMI].icon), ("MON27Q", "AD104 High Definition Audio Controller", "hdmi"),
     "HDMI: the monitor's name, the controller, the monitor icon")
t.eq((pb[USB_OUT].title, pb[USB_OUT].status, pb[USB_OUT].icon), ("Speakers", "Default Device", "speakers"),
     "USB speakers: Default Device")
t.eq((pb[ONB_OUT].title, pb[ONB_OUT].status, pb[ONB_OUT].icon), ("Line Out", "Ready", "line"), "on-board Line Out: Ready")
t.eq((rc[ONB_IN].title, rc[ONB_IN].status), ("Front Microphone", "Not plugged in"), "on-board mic: Not plugged in")
t.eq((rc[USB_IN].title, rc[USB_IN].icon, rc[USB_IN].channels), ("Microphone", "mic", [("mono", 94)]), "USB mic, mono 94 %")
t.eq(pb[HDMI].card.sysfs, "/sys/devices/pci0000:00/0000:00:03.1/0000:2b:00.1/sound/card0", "card sysfs path (for Device Manager)")
t.eq(s.counts(), {"playback": 3, "playback_disabled": 0, "recording": 2, "recording_disabled": 0, "cards": 3}, "counts")
t.ok(s.find("MON27Q") is pb[HDMI] and s.find(USB_IN) is rc[USB_IN] and s.find("starship") is not None, "find by title / name / controller")
t.eq(pa.format_text("s16le 2ch 48000Hz"), "2 channel, 16 bit, 48000 Hz (DVD Quality)", "format text (DVD)")
t.eq(pa.format_text("s32le 2ch 48000Hz"), "2 channel, 32 bit, 48000 Hz (Studio Quality)", "format text (Studio)")
t.eq(pa.format_text("s16le 2ch 44100Hz"), "2 channel, 16 bit, 44100 Hz (CD Quality)", "format text (CD)")

print("--", "changes")
n0 = len(calls())
pa.set_default(pb[HDMI], old=USB_OUT)
t.eq(state()["default_sink"], HDMI, "Set Default: pactl set-default-sink")
t.ok(log_lines() and "do: pactl set-default-sink %s" % HDMI in log_lines()[-1]
     and "undo: pactl set-default-sink %s" % USB_OUT in log_lines()[-1], "changes.log: the command and its undo")
pa.set_volume(pb[ONB_OUT], [55, 45])
t.eq([d["vol"] for d in state()["sinks"] if d["name"] == ONB_OUT], [[55, 45]], "per-channel volume")
t.ok("undo: pactl set-sink-volume %s 40%% 40%%" % ONB_OUT in log_lines()[-1], "... undo puts back the old per-channel values")
s = pa.read()
d = s.device(ONB_OUT)
t.eq(pa.scaled_volumes(d, 22), [22, 18], "master volume keeps the balance (55/45 -> 22/18)")
pa.set_mute(d, True)
t.ok(pa.read().device(ONB_OUT).mute, "mute")
t.ok("undo: pactl set-sink-mute %s 0" % ONB_OUT in log_lines()[-1], "... undo unmutes")
pa.set_port(d, "analog-output-headphones")
t.eq(pa.read().device(ONB_OUT).active_port, "analog-output-headphones", "connector (port) changed")
t.ok("undo: pactl set-sink-port %s analog-output-lineout" % ONB_OUT in log_lines()[-1], "... undo puts Line Out back")
t.raises(pa.Refused, lambda: pa.set_port(d, "no-such-port"), "unknown port refused before pactl runs")
t.ok(all("set-sink-volume" not in c or "%" in c for c in calls()[n0:]), "every volume call has per cent values")

print("--", "disable / enable")
s = pa.read()
usb = s.cards[USB_CARD]
t.eq(pa.disable_profile(usb, "playback"), "input:mono-fallback", "disable USB speakers keeps the mic (input-only profile)")
t.eq(pa.disable_profile(usb, "recording"), "output:analog-stereo", "disable USB mic keeps the speakers")
onb = s.cards[ONB_CARD]
t.eq(pa.disable_profile(onb, "recording"), "output:analog-stereo", "disable on-board mic keeps line out")
t.eq(pa.disable_profile(onb, "playback"), "off", "disable on-board output: no available input-only profile, card off")
pa.set_profile(usb, "input:mono-fallback")
s = pa.read()
ph = [x for x in s.devices["playback"] if x.disabled]
t.eq([(x.card.name, x.status, x.title) for x in ph], [(USB_CARD, "Disabled", "Speakers")], "a disabled place-holder for the USB card")
t.ok(s.device(USB_OUT) is None and s.device(USB_IN) is not None, "the speakers are gone, the mic stays")
t.eq(pa.enable_profile(s.cards[USB_CARD], "playback", "output:analog-stereo+input:mono-fallback"),
     "output:analog-stereo+input:mono-fallback", "enable goes back to the remembered profile")
t.eq(pa.enable_profile(s.cards[USB_CARD], "playback"), "output:analog-stereo+input:mono-fallback",
     "enable without memory: best profile keeping the mic")
t.ok("undo: pactl set-card-profile %s output:analog-stereo+input:mono-fallback" % USB_CARD in log_lines()[-1], "profile undo line")
pa.set_profile(s.cards[USB_CARD], "output:analog-stereo+input:mono-fallback")
s = pa.read()
t.eq(s.device(USB_OUT).volume, 30, "re-enabled speakers come back with their volume")
t.raises(pa.Refused, lambda: pa.set_profile(s.cards[USB_CARD], "nope"), "unknown profile refused")
t.raises(pa.Refused, lambda: pa.set_default(ph[0]), "a disabled device cannot be default")

print("--", "listen")
s = pa.read()
foreign = [m for m in s.modules if m["name"] == "module-loopback"]
t.eq(len(foreign), 1, "one foreign loopback exists (not ours)")
t.ok(not pa.is_ours(foreign[0]) and s.loopback("foreign") is None, "... and is not taken for ours")
idx = pa.listen_on(s.device(USB_IN), HDMI)
s = pa.read()
m = s.loopback(USB_IN)
t.ok(m is not None and m["index"] == idx and pa.is_ours(m), "Listen: a tagged loopback module, found again")
t.eq(pa.arg_value(m["argument"], "sink"), HDMI, "... through the chosen playback device")
t.ok("undo: pactl unload-module %d" % idx in log_lines()[-1], "... changes.log undo = unload that module")
t.ok(pa.listen_off(s, s.device(USB_IN)), "Listen off")
s = pa.read()
t.ok(s.loopback(USB_IN) is None, "... our module is gone")
t.eq(len([m for m in s.modules if m["name"] == "module-loopback"]), 1, "... the foreign loopback is untouched")
t.ok(not pa.listen_off(s, s.device(USB_IN)), "Listen off again: nothing to unload, nothing run")
t.ok(not any("unload-module 536870917" in c for c in calls()), "the foreign module was never unloaded")
t.raises(pa.Refused, lambda: pa.listen_on(s.device(HDMI)), "listen to a playback device refused")
t.ok("sink_input_properties=nfua-sound.listen=" in m["argument"], "the loopback carries the new tag", m["argument"])
if not wire.old_names():
    _apps = os.path.join(W, "legacy-apps")
    os.makedirs(os.path.join(_apps, "nfua-shell"), exist_ok=True)
    with open(os.path.join(_apps, "nfua-shell", "legacy-names.txt"), "w") as _f:
        _f.write("folder nfua-sound legacysound\n")
    os.environ["NFUA_APPS_DIR"] = _apps
_old_tag = wire.old_names()[0] + ".listen"
old = {"name": "module-loopback", "argument": f"source=x sink_input_properties={_old_tag}=x"}
t.ok(pa.is_ours(old), "a loopback of the build before the rename (old tag) is still ours (Listen off works)")
t.ok(not pa.is_ours({"name": "module-loopback", "argument": "source=x sink_input_properties=other.listen=x"}),
     "... a loopback with another tag is not")

print("--", "server down")
open(os.path.join(W, "sound.fail"), "w").close()
t.raises(pa.Missing, pa.read, "read: Missing when the server does not answer")
t.raises(pa.Refused, lambda: pa.set_mute(s.device(HDMI), True), "a change: Refused with the reason")
os.remove(os.path.join(W, "sound.fail"))

print("--", "meters, sounds, subscribe")
s = pa.read()
cmd = pa.meter_cmd(s.device(HDMI))
t.ok(cmd and "--device=%s.monitor" % HDMI in cmd and "--property=node.passive=true" in cmd, "playback meter: passive parec of the monitor")
t.ok(pa.meter_cmd(s.device(ONB_IN)) is None, "no meter for an unplugged device")
t.eq(pa.peak(b"\x00\x40\x00\xc0"), min(1.0, 16384 / 32767.0), "peak of a block")
p = pa.play_cmd("/x.oga", HDMI, "front-left")
t.ok(p and p[0] == os.path.join(BIN, "paplay") and "--device=%s" % HDMI in p and "--channel-map=front-left" in p, "paplay command")
t.ok(pa.concerns("Event 'change' on card #49") and not pa.concerns("Event 'new' on sink-input #3"), "subscribe filter")

print("--", "M-31 sound schemes & event player")
import wave  # noqa: E402
import sounds  # noqa: E402
from nfua_common import automation  # noqa: E402

rs = sounds.read_scheme({"enable_event_sounds": True, "sound_scheme": "nfua-default"})
t.eq(rs["scheme"], "nfua-default", "default scheme is nfua-default")
ev_map = {eid: (lbl, path) for lbl, eid, path in rs["events"]}
for eid, lbl in (("message", "Notification"), ("dialog-error", "Error"), ("dialog-warning", "Exclamation"),
                 ("device-added", "Device Connect"), ("device-removed", "Device Disconnect"),
                 ("trash-empty", "Empty Trash")):
    t.ok(eid in ev_map and ev_map[eid][0] == lbl and ev_map[eid][1] and os.path.isfile(ev_map[eid][1]),
         "NFUA Default has %s (%s)" % (lbl, eid), ev_map.get(eid))
    with wave.open(ev_map[eid][1], "rb") as wf:
        t.ok(wf.getnchannels() == 1 and wf.getsampwidth() == 2 and wf.getframerate() == 44100 and wf.getnframes() > 500,
             "valid synthesized PCM WAV for %s" % eid)

for alias, want in (("empty_trash", "trash-empty"), ("Empty Trash", "trash-empty"),
                    ("empty_recycle_bin", "trash-empty"),
                    ("notification", "message"), ("Notification", "message"),
                    ("error", "dialog-error"), ("Error", "dialog-error"),
                    ("exclamation", "dialog-warning"), ("Exclamation", "dialog-warning"),
                    ("device_connect", "device-added"), ("Device Connect", "device-added"),
                    ("device_disconnect", "device-removed"), ("Device Disconnect", "device-removed")):
    t.eq(sounds.canonical_event(alias), want, "alias %r -> %s" % (alias, want))

n0 = len(calls())
t.ok(sounds.play_event("Notification", cfg_data={"enable_event_sounds": True, "sound_scheme": "nfua-default"}, blocking=True),
     "play_event plays Notification when enabled")
t.ok(any("paplay" in c and "message.wav" in c for c in calls()[n0:]), "... invoked paplay with message.wav")

n1 = len(calls())
t.ok(not sounds.play_event("notification", cfg_data={"enable_event_sounds": False, "sound_scheme": "nfua-default"}, blocking=True),
     "play_event silent when enable_event_sounds=False")
t.ok(not sounds.play_event("error", cfg_data={"enable_event_sounds": True, "sound_scheme": "none"}, blocking=True),
     "play_event silent when sound_scheme=none")
t.ok(not sounds.play_event("empty_trash", cfg_data={"enable_event_sounds": True, "sound_scheme": "custom",
                                                    "sound_base": "nfua-default", "sound_overrides": {"trash-empty": ""}},
                           blocking=True),
     "play_event silent when event overridden to (None)")
t.eq(calls()[n1:], [], "disabled / No Sounds / (None) invoked zero player calls")

custom_wav = ev_map["bell"][1]
t.eq(sounds.resolve_event_path("empty_trash", cfg_data={
    "enable_event_sounds": True, "sound_scheme": "custom", "sound_base": "nfua-default",
    "sound_overrides": {"trash-empty": custom_wav}}), custom_wav, "custom override resolves chosen file")

os.environ["PATH"] = REAL_PATH
t.ok(not sounds.play_event("notification", cfg_data={"enable_event_sounds": True, "sound_scheme": "nfua-default"}, blocking=True),
     "play_event fails gracefully (returns False) when player missing in sandbox")
os.environ["PATH"] = BIN + ":" + REAL_PATH

# M-110: agent session markers block xfconf mutation
for marker in ("CLAUDE_TEST", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    os.environ[marker] = "1"
    t.ok(automation.in_environ() and not sounds.sync_xfconf(enabled=True),
         "M-110: sync_xfconf refused when %s is set" % marker)
    os.environ.pop(marker, None)

shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
