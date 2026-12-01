"""Hardware portability (audit 2026-11-19): the tiles' REAL code paths (not the stub files) against
stand-in commands on a private PATH and a fake sysfs tree; nothing real is read or changed.

    brightness   laptop panel through the OSD's CLI, this PC's brightness-toggle kept, a DDC/CI
                 monitor through the OSD, none = greyed
    screen off   the PC's own screen-off-keyonly if it has one, else DPMS (xset)
    audio        PipeWire (wpctl) first, PulseAudio (pactl) path, no device = None / "No microphone"
    GPU          nvidia-smi (only with NVIDIA's driver on an awake card), else gpu_busy_percent, else "GPU —"
    laptop tiles Wi-Fi, Airplane mode, Battery saver: hidden without the hardware, real toggles
"""
import common
from common import check
from nfua_common import testing
import json
import os
import sys
import types

TMP = common.TMP
FAKE = os.path.join(TMP, "fakebin")
HOMEBIN = os.path.join(TMP, "homebin")          # stands for ~/.local/bin
SYS = os.path.join(TMP, "sys")
LOG = os.path.join(TMP, "calls.log")
STATE = os.path.join(TMP, "state")
for d in (FAKE, HOMEBIN, SYS, STATE):
    os.makedirs(d, exist_ok=True)
os.environ["NFUA_AC_SYSFS"] = SYS


def tool(name, body, where=FAKE):
    p = os.path.join(where, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\necho \"%s $*\" >> '%s'\nS='%s'\n%s\n" % (name, LOG, STATE, body))
    os.chmod(p, 0o755)
    return p


def untool(name, where=FAKE):
    try:
        os.unlink(os.path.join(where, name))
    except OSError:
        pass


def calls():
    try:
        return open(LOG).read().splitlines()
    except OSError:
        return []


def clear():
    open(LOG, "w").close()


def put(rel, text):
    p = os.path.join(SYS, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


os.environ["PATH"] = FAKE + os.pathsep + "/usr/bin:/bin"   # /bin/sh for the stand-ins only
from PyQt6.QtWidgets import QApplication  # noqa: E402
app = QApplication(sys.argv[:1])
import tiles as T  # noqa: E402
import panel as P  # noqa: E402
T.STUB = ""                                      # the real code paths, against the stand-ins
T.BIN = HOMEBIN
# no real tool may be reachable through /usr/bin: shadow every one the tiles call
for name in ("wpctl", "pactl", "nmcli", "rfkill", "powerprofilesctl", "nvidia-smi", "xset", "ddcutil"):
    tool(name, "exit 127")
    untool(name)                                 # created then removed: absent unless a case adds it
real_which = T.shutil.which
T.shutil.which = lambda n, *a, **k: real_which(n, path=FAKE)   # /usr/bin tools never count

# ---------------------------------------------------------------- brightness
OSD = os.path.join(FAKE, "osd")
os.environ["NFUA_AC_OSD"] = OSD


def osd(get_json, ddc_json=None):
    tool("osd", 'case "$*" in *--ddc*) echo \'%s\';; *--get-brightness*) echo \'%s\';; *) exit 0;; esac'
         % (json.dumps(ddc_json or get_json), json.dumps(get_json)))


def fresh_brightness():
    T.Brightness._backend = (0.0, None)
    T.Brightness._cache = (0.0, None)
    T.Brightness._ddc_at = 0.0
    return T.Brightness(None)


LAP = {"devices": [{"id": "backlight:intel_backlight", "kind": "internal", "level": 40}],
       "default": "backlight:intel_backlight", "level": 40, "preferred": "auto"}
NONE = {"devices": [], "default": None, "level": None, "preferred": "auto"}
DDC = {"devices": [{"id": "ddc:5", "kind": "external", "type": "ddc", "level": 75, "bus": 5}],
       "default": None, "level": None, "preferred": "auto"}

osd(LAP)
b = fresh_brightness()
clear()
check(b.backend() == ("osd", "backlight:intel_backlight"), "laptop: the OSD's default panel", b.backend())
check(b.value(fresh=True) == 40, "laptop: level read through --get-brightness")
b.set_value(70)
check("osd brightness 70 --device backlight:intel_backlight --no-show" in calls(), "laptop: slider writes via OSD", calls())
b._activate(None)
check("osd brightness 100 --device backlight:intel_backlight --no-show" in calls(), "sun button: 70 -> 100")
check(not any(c.startswith(("ddcutil", "brightness-toggle")) for c in calls()), "laptop: no DDC, no toggle script")

osd(NONE, DDC)
tool("brightness-toggle", "exit 0", where=HOMEBIN)
b = fresh_brightness()
clear()
check(b.backend() == ("toggle",), "this PC (no panel, brightness-toggle): unchanged path", b.backend())
b.set_value(55)
check("brightness-toggle 55" in calls() and not any(c.startswith("osd brightness") for c in calls())
      and not any("--ddc" in c for c in calls()), "this PC: brightness-toggle N, OSD never sets, no --ddc probe", calls())
untool("brightness-toggle", where=HOMEBIN)

b = fresh_brightness()
clear()
check(b.backend() == ("osd", "ddc:5"), "desktop without the script: first DDC/CI monitor via the OSD", b.backend())
check(b.value(fresh=True) == 75, "DDC level read")
b.set_value(30)
check("osd brightness 30 --device ddc:5 --no-show" in calls(), "DDC: slider writes via the OSD", calls())
n_ddc = sum(c.startswith("osd --get-brightness --json --ddc") for c in calls())
b.backend(fresh=True)
check(sum(c.startswith("osd --get-brightness --json --ddc") for c in calls()) == n_ddc,
      "the slow --ddc monitor lookup is not repeated within 10 min")

untool("osd")
b = fresh_brightness()
check(b.backend() is None and b.value(fresh=True) is None and b._read()["available"] is False,
      "no OSD, no script: slider greyed")

# ---------------------------------------------------------------- screen off
so = T.ScreenOff(None)
check(so.args == ["xset", "dpms", "force", "off"], "default: DPMS", so.args)
tool("screen-off-keyonly", "exit 0", where=HOMEBIN)
check(so.args == [os.path.join(HOMEBIN, "screen-off-keyonly")], "a PC with its own script keeps it")
untool("screen-off-keyonly", where=HOMEBIN)

# ---------------------------------------------------------------- audio
check(T.read_volume() is None, "no audio tool: volume None (slider greyed)")
mic = T.Mic(None)
st = mic._read()
check(st["available"] is False and st["label"] == "No microphone", "no audio tool: No microphone", st)
tool("pactl", '''case "$1" in
 get-sink-volume) echo "Volume: front-left: 19661 /  30% / -31.37 dB,   front-right: 19661 /  30% / -31.37 dB";;
 get-sink-mute) echo "Mute: no";;
 get-source-mute) [ -f "$S/nomic" ] && exit 1; [ -f "$S/micmuted" ] && echo "Mute: yes" || echo "Mute: no";;
 set-source-mute) [ "$3" = 1 ] && touch "$S/micmuted" || rm -f "$S/micmuted";;
esac''')
clear()
check(T.read_volume() == (0.3, False), "PulseAudio: volume 30 %, not muted", T.read_volume())
T.set_volume(0.5)
T.set_mute(True)
check("pactl set-sink-volume @DEFAULT_SINK@ 50%" in calls() and "pactl set-sink-mute @DEFAULT_SINK@ 1" in calls(),
      "PulseAudio: set volume / mute", calls())
st = mic._read()
check(st["on"] is True and st["available"], "PulseAudio: mic on")
st = T.Mic.activate(mic, True)
check(st["on"] is False and "pactl set-source-mute @DEFAULT_SOURCE@ 1" in calls(), "PulseAudio: mic muted", st)
open(os.path.join(STATE, "nomic"), "w").close()
check(mic._read()["label"] == "No microphone", "PulseAudio without a source: No microphone")
os.unlink(os.path.join(STATE, "nomic"))
tool("wpctl", '''case "$1" in get-volume) echo "Volume: 0.45";; esac''')
clear()
check(T.read_volume() == (0.45, False) and not any(c.startswith("pactl") for c in calls()),
      "PipeWire first (this PC's path): pactl not used", calls())
T.set_volume(0.6)
check("wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.60" in calls() and not any(c.startswith("pactl set") for c in calls()),
      "PipeWire: wpctl set-volume")
untool("wpctl")
untool("pactl")

# ---------------------------------------------------------------- GPU
check(T.gpu_busy() is None, "no GPU reader: None")
put("class/drm/card1/device/gpu_busy_percent", "37\n")
check(T.gpu_busy() == 37, "amdgpu gpu_busy_percent", T.gpu_busy())
# nvidia-smi only with NVIDIA's driver really driving an awake card (audit H-19): the stand-in tree
# has sys/ and proc/ side by side under TMP (nfua_common.gpu's root = the folder above the stand-in sysfs)
if not hasattr(T, "nvidia_state"):
    T.nvidia_state = lambda: "missing"            # an old tiles.py: the checks below fail, not crash
tool("nvidia-smi", "echo 12")
put("../dev/nvidiactl", "")                       # a static device node without any NVIDIA card
clear()
check(T.nvidia_state() is None and T.gpu_busy() == 37 and not any(c.startswith("nvidia-smi") for c in calls()),
      "nvidia-smi installed + bare /dev/nvidiactl, no NVIDIA driver: nvidia-smi never runs", calls())
NV = "class/drm/card2/device"
put(NV + "/vendor", "0x10de\n")
put(NV + "/uevent", "DRIVER=nvidia\nPCI_SLOT_NAME=0000:01:00.0\n")
put("../proc/driver/nvidia/gpus/0000:01:00.0/information", "Model: stand-in\n")
put(NV + "/power/runtime_status", "active\n")
clear()
check(T.nvidia_state() == "awake" and T.gpu_busy() == 12 and any(c.startswith("nvidia-smi") for c in calls()),
      "NVIDIA driver, card awake: nvidia-smi first", calls())
for st, want in (("suspended", "asleep"), ("suspending", "asleep"), ("error", "unavailable")):
    put(NV + "/power/runtime_status", st + "\n")
    clear()
    got = (T.nvidia_state(), T.gpu_busy())
    check(got == (want, 37) and not any(c.startswith("nvidia-smi") for c in calls()),
          "NVIDIA card %s: nvidia-smi not run (it would wake the card), the other card's 37 %%" % st, (got, calls()))
for f in ("vendor", "uevent", "power/runtime_status"):   # a GPU without a DRM card: its PCI device's status
    os.unlink(os.path.join(SYS, NV, f))
put("bus/pci/devices/0000:01:00.0/power/runtime_status", "suspended\n")
clear()
check(T.nvidia_state() == "asleep" and not any(c.startswith("nvidia-smi") for c in calls()),
      "driver GPU without a DRM card, PCI device suspended: nvidia-smi not run", calls())
put("bus/pci/devices/0000:01:00.0/power/runtime_status", "active\n")
check(T.nvidia_state() == "awake" and T.gpu_busy() == 12, "... and run once it is awake")
os.unlink(os.path.join(SYS, "../proc/driver/nvidia/gpus/0000:01:00.0/information"))
os.rmdir(os.path.join(SYS, "../proc/driver/nvidia/gpus/0000:01:00.0"))
check(T.nvidia_state() is None and T.gpu_busy() == 37, "driver gone: back to the kernel's numbers")
untool("nvidia-smi")
# a sleeping card is never woken (audit H-09): only power/runtime_status is read for it
OPENED = []


def _audit(event, args):
    if OPENED and OPENED[0] is True and event == "open" and args and isinstance(args[0], str):
        OPENED.append(os.path.realpath(args[0]))


sys.addaudithook(_audit)


def busy_opens():
    OPENED[:] = [True]
    try:
        v = T.gpu_busy()
        return v, [p for p in OPENED[1:] if p.endswith("gpu_busy_percent")]
    finally:
        OPENED[:] = []


put("class/drm/card1/device/power/runtime_status", "active\n")
check(busy_opens() == (37, [os.path.realpath(os.path.join(SYS, "class/drm/card1/device/gpu_busy_percent"))]),
      "awake card (active): gpu_busy_percent read as before", busy_opens())
for st, want in (("suspended", 0), ("suspending", 0), ("error", None)):
    put("class/drm/card1/device/power/runtime_status", st + "\n")
    got = busy_opens()
    check(got == (want, []), "card %s: %s, gpu_busy_percent never opened" % (st, want), got)
put("class/drm/card0/device/gpu_busy_percent", "20\n")
put("class/drm/card1-DP-1/device/gpu_busy_percent", "99\n")       # a connector folder is not a card
check(busy_opens() == (20, [os.path.realpath(os.path.join(SYS, "class/drm/card0/device/gpu_busy_percent"))]),
      "awake card0 + card1 in error: card0's load only, card1 untouched", busy_opens())
put("class/drm/card1/device/power/runtime_status", "suspended\n")
check(busy_opens()[0] == 20, "awake card0 at 20 % + sleeping card1 (0 %): 20")
for f in ("class/drm/card0/device/gpu_busy_percent", "class/drm/card1-DP-1/device/gpu_busy_percent",
          "class/drm/card1/device/power/runtime_status"):
    os.unlink(os.path.join(SYS, f))
check(T.gpu_busy() == 37, "status file gone: card1 read as before")
pn = types.SimpleNamespace(load={"cpu": 5, "ram": 30, "gpu": None})
check(P.Panel._load_text(pn) == "CPU 5 %    RAM 30 %    GPU —", "header: GPU —", P.Panel._load_text(pn))

# M-80(c): Intel gt_busy_percent read cleanly; missing GPU busy omits "gpu" from system_load()
os.unlink(os.path.join(SYS, "class/drm/card1/device/gpu_busy_percent"))
check(T.gpu_busy() is None and "gpu" not in T.system_load(), "no gpu busy -> system_load omits 'gpu' cleanly")
put("class/drm/card1/device/gt/gt0/gt_busy_percent", "42\n")
check(T.gpu_busy() == 42 and T.system_load().get("gpu") == 42, "M-80(c): Intel gt_busy_percent read cleanly", T.gpu_busy())
os.unlink(os.path.join(SYS, "class/drm/card1/device/gt/gt0/gt_busy_percent"))

# ---------------------------------------------------------------- laptop tiles: absent
W, A, BS = T.Wifi(None), T.Airplane(None), T.BatterySaver(None)
check(not W.present() and not A.present() and not BS.present(), "desktop tree: Wi-Fi / Airplane / Battery saver hidden")
check(T.Bluetooth(None).present() is False, "Bluetooth hidden too (no stand-in BlueZ here)")
import options  # noqa: E402
check(options.TILE_IDS == [c.id for c in T.ALL] and options.DEFAULT_TILES == T.DEFAULT_ORDER
      and {"wifi", "airplane", "battery_saver"} <= set(T.DEFAULT_ORDER), "pinned by default, options table matches")
put("class/power_supply/hidpp_battery_0/type", "Battery\n")
put("class/power_supply/hidpp_battery_0/scope", "Device\n")
tool("powerprofilesctl", '''case "$1" in get) cat "$S/profile" 2>/dev/null || echo balanced;; set) echo "$2" > "$S/profile";; esac''')
check(not T.BatterySaver(None).present(), "a wireless mouse's battery is not a laptop battery")

# ---------------------------------------------------------------- laptop tiles: present
put("class/net/wlan0/wireless/.keep", "")
RADIOS = (("0", "wlan", "phy0", "0"), ("1", "bluetooth", "hci0", "0"), ("2", "bluetooth", "hci1", "1"))
for idx, typ, name, soft in RADIOS:           # hci1 was off before airplane mode: it must stay off
    put("class/rfkill/rfkill%s/type" % idx, typ + "\n")
    put("class/rfkill/rfkill%s/name" % idx, name + "\n")
    put("class/rfkill/rfkill%s/soft" % idx, soft + "\n")
    put("class/rfkill/rfkill%s/hard" % idx, "0\n")
put("class/power_supply/BAT0/type", "Battery\n")
tool("nmcli", '''case "$*" in
 "-t radio wifi") cat "$S/wifi" 2>/dev/null || echo enabled;;
 "-t radio wwan") cat "$S/wwan" 2>/dev/null || echo enabled;;
 "radio wifi off") echo disabled > "$S/wifi";;
 "radio wifi on") echo enabled > "$S/wifi";;
 "radio wwan off") echo disabled > "$S/wwan";;
 "radio wwan on") echo enabled > "$S/wwan";;
 "radio all off") echo disabled > "$S/wifi"; echo disabled > "$S/wwan";;
 "radio all on") echo enabled > "$S/wifi"; echo enabled > "$S/wwan";;
 *"connection show --active"*) echo "Home 5G:802-11-wireless"; echo "lo:loopback";;
esac''')
tool("rfkill", '''[ -f "$S/rfkill_fail" ] && exit 1
R="%s/class/rfkill"
case "$1 $2" in
 "block all") for f in "$R"/rfkill*/soft; do echo 1 > "$f"; done;;
 "unblock all") for f in "$R"/rfkill*/soft; do echo 0 > "$f"; done;;
 "block "*) echo 1 > "$R/rfkill$2/soft";;
 "unblock "*) echo 0 > "$R/rfkill$2/soft";;
esac''' % SYS)


def soft():
    base = os.path.join(SYS, "class/rfkill")
    return {d[6:]: open(os.path.join(base, d, "soft")).read().strip() for d in sorted(os.listdir(base))}


def nm(kind):
    try:
        return open(os.path.join(STATE, kind)).read().strip()
    except OSError:
        return "enabled"


W, A, BS = T.Wifi(None), T.Airplane(None), T.BatterySaver(None)
import store  # noqa: E402
from nfua_common import airplane as LIB_AP  # noqa: E402
SAVED = LIB_AP.snapshot_path()                  # 0.2.34: the shell's one snapshot (nfua_common.airplane)
OLD_SAVED = os.path.join(store.data_dir(), "airplane.json")
check(SAVED == os.path.join(os.environ["XDG_DATA_HOME"], "nfua", "shell", "airplane.json") and A.saved_path() == SAVED
      and A.old_path() == OLD_SAVED, "airplane: the tile uses the library's shared snapshot", (SAVED, A.saved_path()))
AP_SRC = open(os.path.join(common.ROOT, "tiles.py")).read().split("class Airplane", 1)[1].split("class BatterySaver")[0]
check("_run(" not in AP_SRC and '"rfkill"' not in AP_SRC and '"nmcli"' not in AP_SRC and "json." not in AP_SRC,
      "airplane: no private rfkill / nmcli / snapshot code left in the tile (the library does it)")
check(W.present() and A.present() and BS.present(), "laptop tree: all three shown")
st = W._read()
check(st["on"] is True and st["label"] == "Home 5G", "Wi-Fi on, network named", st)
clear()
st = W._activate(True)
check(st["on"] is False and "nmcli radio wifi off" in calls(), "Wi-Fi off through nmcli", st)
check(W._activate(False)["on"] is True, "Wi-Fi on again")
open(os.path.join(STATE, "wwan"), "w").write("disabled\n")     # mobile broadband was off before
check(A._read()["on"] is False, "airplane off (radios unblocked)")
clear()
st = A._activate(False)
check(st["on"] is True and "rfkill block all" in calls(), "airplane on: rfkill block all", st)
check(soft() == {"0": "1", "1": "1", "2": "1"}, "airplane on: Wi-Fi AND Bluetooth soft-blocked", soft())
check("nmcli radio all off" in calls() and nm("wifi") == "disabled",
      "airplane on: NetworkManager's switches off too (it would unblock Wi-Fi again)", calls())
check(os.path.exists(SAVED), "airplane on: the radios' state saved first", SAVED)
check(W._read()["on"] is False, "Wi-Fi tile agrees: off")
clear()
st = A._activate(True)
check(st["on"] is False and soft() == {"0": "0", "1": "0", "2": "1"},
      "airplane off: Wi-Fi + hci0 back on, hci1 (off before) stays off", soft())
check(nm("wifi") == "enabled" and nm("wwan") == "disabled" and "nmcli radio wifi on" in calls()
      and "nmcli radio all on" not in calls() and "rfkill unblock all" not in calls(),
      "airplane off: NetworkManager's Wi-Fi back, WWAN (off before) stays off", (calls(), nm("wwan")))
check(not os.path.exists(SAVED), "airplane off: saved state used up")
check(W._read()["on"] is True, "Wi-Fi tile agrees: on")
# a radio got another index while airplane mode was on (replugged adapter): found by type + name
A._activate(False)
os.rename(os.path.join(SYS, "class/rfkill/rfkill1"), os.path.join(SYS, "class/rfkill/rfkill5"))
clear()
A._activate(True)
check(soft() == {"0": "0", "2": "1", "5": "0"} and "rfkill unblock 5" in calls(),
      "airplane off after a replug: hci0 (now rfkill5) back on by its name", (soft(), calls()))
os.rename(os.path.join(SYS, "class/rfkill/rfkill5"), os.path.join(SYS, "class/rfkill/rfkill1"))
# the tile's own snapshot of 0.2.33 and before is moved to the shared place once and used
A._activate(False)
os.makedirs(os.path.dirname(OLD_SAVED), exist_ok=True)
os.replace(SAVED, OLD_SAVED)
clear()
A._activate(True)
check(not os.path.exists(OLD_SAVED) and not os.path.exists(SAVED) and soft() == {"0": "0", "1": "0", "2": "1"}
      and "rfkill unblock all" not in calls(), "airplane off with the old airplane.json: moved, used (hci1 stays off)",
      (soft(), calls()))
# turned on elsewhere (no saved state): everything back on
for i in ("0", "1", "2"):
    put("class/rfkill/rfkill%s/soft" % i, "1\n")
check(A._read()["on"] is True and not os.path.exists(SAVED), "airplane on from elsewhere, nothing saved")
clear()
check(A._activate(True)["on"] is False and "rfkill unblock all" in calls() and "nmcli radio all on" in calls()
      and soft() == {"0": "0", "1": "0", "2": "0"}, "no saved state: every radio back on", (calls(), soft()))
put("class/rfkill/rfkill2/soft", "1\n")
open(os.path.join(STATE, "wwan"), "w").write("disabled\n")
# rfkill refused (no /dev/rfkill access): NetworkManager's switches + BlueZ's adapter power
import bluetooth  # noqa: E402
BT = {"powered": True, "sets": []}
real_bt = (bluetooth.state, bluetooth.set_powered)
bluetooth.state = lambda: {"present": True, "powered": BT["powered"], "adapter": "/org/bluez/hci0", "devices": []}


def _set_powered(on):
    BT["sets"].append(on)
    BT["powered"] = on
    return bluetooth.state()


bluetooth.set_powered = _set_powered
open(os.path.join(STATE, "rfkill_fail"), "w").close()
clear()
A._activate(False)
check(nm("wifi") == "disabled" and BT["sets"] == [False] and BT["powered"] is False,
      "rfkill refused: Wi-Fi off through NetworkManager, Bluetooth off through BlueZ", (calls(), BT))
A._activate(True)
check(nm("wifi") == "enabled" and nm("wwan") == "disabled" and BT["sets"] == [False, True],
      "rfkill refused: airplane off brings Wi-Fi and Bluetooth back, WWAN stays off", (calls(), BT))
BT["powered"], BT["sets"] = False, []
A._activate(False)
A._activate(True)
check(BT["sets"] == [], "Bluetooth that was off stays off (no change either way)", BT)
os.unlink(os.path.join(STATE, "rfkill_fail"))
bluetooth.state, bluetooth.set_powered = real_bt
check(BS._read()["on"] is False, "battery saver off (balanced)")
check(BS._activate(False)["on"] is True and "powerprofilesctl set power-saver" in calls(), "battery saver on")
check(BS._activate(True)["on"] is False and "powerprofilesctl set balanced" in calls(), "battery saver off")
tool("nfua-settings", "exit 0")
check(W.settings and W.settings[-2:] == ["--page", "network"], "Wi-Fi right-click: Network settings", W.settings)

# ---------------------------------------------------------------- Night light (stand-in OSD only)
tool("osd", '''case "$*" in
 "nightlight status --json")
   on=$(cat "$S/nl" 2>/dev/null || echo false)
   if [ -f "$S/nlsched" ]; then echo "{\\"running\\": true, \\"on\\": $on, \\"why\\": \\"schedule\\", \\"level\\": 40, \\"schedule\\": \\"hours\\", \\"next_change\\": \\"2026-11-21T07:00\\"}"
   else echo "{\\"running\\": true, \\"on\\": $on, \\"why\\": \\"manual\\", \\"level\\": 40, \\"schedule\\": \\"off\\", \\"next_change\\": null}"; fi;;
 "nightlight toggle") [ "$(cat "$S/nl" 2>/dev/null)" = true ] && echo false > "$S/nl" || echo true > "$S/nl";;
 *) exit 0;;
esac''')
NL = T.NightLight(None)
check(NL.present(), "night light shown when the OSD is installed")
clear()
st = NL.read()
check(st["on"] is False and st["available"] and "sub" not in st, "night light off", st)
st = NL.activate(False)
check(st["on"] is True and "osd nightlight toggle" in calls(), "click = osd nightlight toggle", (st, calls()))
open(os.path.join(STATE, "nlsched"), "w").close()
st = NL.read()
check(st["on"] is True and st.get("sub", "").startswith("until ") and "7" in st["sub"], "scheduled: until 07:00", st)
check(NL.activate(True)["on"] is False and NL.read()["sub"].startswith("from "), "off until the schedule's next change")
check(NL.settings and NL.settings[-2:] == ["--page", "nightlight"], "right-click: Settings > Night light", NL.settings)
check(not any("nightlight on" in c or "nightlight off" in c or "--restore" in c for c in calls()),
      "only status / toggle are used")
untool("osd")
NL = T.NightLight(None)
check(not NL.present() and NL.read()["available"] is False, "no OSD: night light hidden")
testing.qt_exit(common.done("hardware"))
