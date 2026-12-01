#!/usr/bin/env python3
"""Hardening batch 2 (audit 2026-11-25), no screen, stand-ins only (run by tests/all.sh):

  H-19  the NVIDIA tools (nvidia-smi, nvidia-settings) are started only while NVIDIA's driver drives a card
        (nfua_common.gpu.nvidia_present on a stand-in GPU tree, $NFUA_GPU_ROOT): an installed tool or a static
        /dev/nvidiactl alone never counts
  H-21  the scale shown is the effective one (175 % at 1.75x, 150 % at 1.5x), not GDK's whole number (100 %)
  H-27  a touchpad switched off ("Device Enabled" 0 → X lists it as "∼ … [floating slave]") stays in Settings and
        can be switched on again; a floating keyboard is not taken for a pointer

Never the real tools, screen, driver or account files: every tool is a stand-in in this test's own folder,
$NFUA_SETTINGS_CALLS makes Settings refuse anything outside it, HOME / XDG folders are the test's own.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
assert os.environ.get("NFUA_HARNESS") or os.environ.get("W10_HARNESS"), "run through tests/all.sh"
T = tempfile.mkdtemp(prefix="nfua-settings-hardening2-")
W = os.path.join(T, "w")
os.makedirs(os.path.join(W, "bin"))
CALLS = os.path.join(W, "calls.log")
os.environ.update(W=W, NFUA_SETTINGS_CALLS=CALLS, HOME=os.path.join(W, "home"),
                  XDG_CONFIG_HOME=os.path.join(W, "home", ".config"), XDG_DATA_HOME=os.path.join(W, "home", ".local", "share"),
                  PATH=os.path.join(W, "bin") + ":" + os.environ.get("PATH", ""))
for k in ("DISPLAY", "WAYLAND_DISPLAY", "NFUA_SHELL_SCALE", "NFUA_SHELL_SCALE_FILE", "QT_SCALE_FACTOR",
          "NFUA_COMMON_ENV_SAVED"):
    os.environ.pop(k, None)
os.makedirs(os.environ["XDG_CONFIG_HOME"])
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library on sys.path)
from nfua_common.testing import gpu as fakegpu  # noqa: E402
import display  # noqa: E402
import gpu  # noqa: E402
import store  # noqa: E402
import mouse  # noqa: E402
import touchpad  # noqa: E402
from model import SetError  # noqa: E402

fails = checks = 0
nvidia_driver = getattr(display, "nvidia_driver", lambda: None)            # (a run without the fix fails, not crashes)
scale_parts = getattr(display, "scale_parts", lambda sc: None)


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def standin(name, body):
    p = os.path.join(W, "bin", name)
    with open(p, "w") as f:
        f.write("#!/bin/bash\necho \"%s $*\" >> \"$NFUA_SETTINGS_CALLS\"\n%s\n" % (name, body))
    os.chmod(p, 0o755)


def calls():
    try:
        with open(CALLS) as f:
            return f.read().splitlines()
    except OSError:
        return []


def reset_calls():
    open(CALLS, "w").close()


def nv_calls():
    return [c for c in calls() if c.startswith(("nvidia-smi", "nvidia-settings"))]


try:
    # ================================================================ H-19: driver-present rule
    standin("nvidia-smi", 'case "$*" in\n'
            '  *power.limit,power.default_limit,power.min_limit*) echo "00000000:2B:00.0, 240.00, 285.00, 100.00, 285.00";;\n'
            '  *) echo "00000000:2B:00.0, Stand-in RTX, 595.10, 240.00 W, 285.00 W, 285.00 W";;\nesac')
    standin("nvidia-settings", 'case "$*" in\n  *CurrentMetaMode*) echo "DPY-1: nvidia-auto-select @3840x2160 +0+0 '
            '{AllowGSYNCCompatible=Off}";;\n  *-a*) exit 0;;\n  *) echo 1;;\nesac')
    roots = os.path.join(T, "gpu")
    for profile in ("stale-nvidiactl", "intel-i915", "none", "amd"):
        os.environ["NFUA_GPU_ROOT"] = fakegpu.build(roots, profile)
        reset_calls()
        check("%s: no NVIDIA driver" % profile, nvidia_driver() is False)
        g = display.gpu()                  # H-34: the card's own name from the library, no power cap, no nvidia-smi
        check("%s: GPU info without the NVIDIA tools" % profile, (g == {}) if profile == "none" else
              (g.get("name") and "cap" not in g and not g["name"].startswith("Stand-in RTX")), str(g))
        try:
            gpu.limits()
            check("%s: the power limits are not available" % profile, False, "limits() answered")
        except store.Missing as e:
            check("%s: the power limits are not available, with the reason" % profile, "no NVIDIA driver" in str(e), str(e))
        check("%s: no driver attribute, the xrandr path" % profile,
              display.nv_query("SyncToVBlank") is None and display.backend() == "xrandr" and display.dpy_aliases() == {})
        try:
            display.nv_set_switch("SyncToVBlank", False)
            check("%s: a driver switch is refused" % profile, False)
        except SetError as e:
            check("%s: a driver switch is refused with the reason" % profile, "no NVIDIA driver" in str(e), str(e))
        check("%s: neither nvidia-smi nor nvidia-settings was started (an installed tool is not a driver)" % profile,
              nv_calls() == [], str(calls()))
    check("the stale profile really has the static device node and no driver folder",
          os.path.exists(os.path.join(roots, "stale-nvidiactl", "dev", "nvidiactl"))
          and not os.path.exists(os.path.join(roots, "stale-nvidiactl", "proc", "driver", "nvidia")))
    for profile in ("nvidia", "hybrid-intel-nvidia"):
        os.environ["NFUA_GPU_ROOT"] = fakegpu.build(roots, profile)
        reset_calls()
        check("%s: the NVIDIA driver is active" % profile, nvidia_driver() is True)
        g = display.gpu()
        check("%s: GPU info through nvidia-smi" % profile, g.get("cap") == "240 W" and (
            g.get("name") == "Stand-in RTX" if profile == "nvidia" else g.get("cap_card") == "Stand-in RTX"), str(g))
        check("%s: power limits through nvidia-smi" % profile, gpu.limits() == {"current": 240.0, "default": 285.0,
                                                                                 "min": 100.0, "max": 285.0,
                                                                                 "bus": "0000:2b:00.0"}, str(gpu.limits()))
        check("%s: the driver path" % profile, display.backend() == "nvidia" and display.nv_query("SyncToVBlank") == "1")
        check("%s: the tools were asked" % profile, any(c.startswith("nvidia-smi") for c in calls())
              and any(c.startswith("nvidia-settings") for c in calls()), str(calls()))
    os.environ["NFUA_GPU_ROOT"] = os.path.join(T, "no-such-root")
    reset_calls()
    check("an unreadable GPU tree counts as no driver", nvidia_driver() is False and display.gpu() == {}
          and nv_calls() == [])

    # ================================================================ H-21: the effective scale
    standin("xfconf-query", 'case "$*" in\n  *WindowScalingFactor*) cat "$W/gdk";;\n  *) exit 1;;\nesac')
    import displaypage  # noqa: E402  (Qt classes are only defined, no window)

    def scale_row(gdk, session, shell):
        with open(os.path.join(W, "gdk"), "w") as f:
            f.write("%s\n" % gdk)
        os.environ["QT_SCREEN_SCALE_FACTORS"] = session
        os.environ["NFUA_SHELL_SCALE"] = shell
        sc = display.scale()
        return sc, displaypage.lines({"scale": sc, "outputs": [], "errors": {}})["scale"]

    sc, row = scale_row(1, "1.75", "1.75")
    check("1.75x laptop: the reading has the shell and session scale", sc.get("gtk") == "1" and sc.get("shell") == 1.75
          and sc.get("session") == 1.75, str(sc))
    check("1.75x laptop: Advanced display shows 175 %, GDK's 1 only as a detail",
          row.startswith("175 %") and "Xfce window scaling 1" in row and "100 %" not in row, row)
    sc, row = scale_row(1, "1.5", "1.5")
    check("1.5x: 150 %", row.startswith("150 %") and "100 %" not in row, row)
    sc, row = scale_row(2, "2", "2")
    check("2x: 200 %, nothing about the next sign-in", row.startswith("200 %") and "next sign-in" not in row, row)
    sc, row = scale_row(2, "2", "1.5")
    check("setting changed this session: the session's 200 % first, 150 % from the next sign-in",
          row.startswith("200 %   ·   150 % from the next sign-in"), row)
    check("scale_parts: per-screen Qt value and no GDK value",
          scale_parts({"gtk": None, "qt": None, "shell": 1.25, "session": None}) == ("125 %", []))
    check("scale_parts: nothing says the scale", scale_parts({}) == (None, []))
    os.environ.pop("NFUA_SHELL_SCALE", None)
    os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)

    # ================================================================ H-27: a switched-off touchpad stays
    for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
        os.environ.pop(k)      # the desktop's own process (a screenless run keeps the caller's names): the touchpad
                               # gate (G8) lets this run's stand-in xinput through, never the real one (mouse._tool)
    state = os.path.join(W, "xinput.json")
    with open(state, "w") as f:
        json.dump({"12": "0", "15": "0"}, f)        # touchpad 12 and keyboard 15 switched off
    # the real X server's text: a device with "Device Enabled" 0 is listed as a floating slave
    standin("xinput", r'''S="$W/xinput.json"
en() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], "1"))' "$S" "$1"; }
case "$1" in
list)
  echo "⎡ Virtual core pointer                    	id=2	[master pointer  (3)]"
  echo "⎜   ↳ Virtual core XTEST pointer              	id=4	[slave  pointer  (2)]"
  echo "⎜   ↳ Test Wireless Mouse                     	id=9	[slave  pointer  (2)]"
  [ "$(en 12)" = 1 ] && echo "⎜   ↳ Test Touchpad                          	id=12	[slave  pointer  (2)]"
  echo "⎣ Virtual core keyboard                   	id=3	[master keyboard (2)]"
  echo "    ↳ Virtual core XTEST keyboard             	id=5	[slave  keyboard (3)]"
  [ "$(en 12)" = 0 ] && echo "∼ Test Touchpad                          	id=12	[floating slave]"
  echo "∼ Test Keyboard                            	id=15	[floating slave]"
  exit 0;;
list-props)
  case "$2" in
  9) printf "Device 'Test Wireless Mouse':\n\tDevice Enabled (170):\t1\n\tlibinput Accel Speed (300):\t0.000000\n\tDevice Accel Profile (290):\t0\n";;
  12) printf "Device 'Test Touchpad':\n\tDevice Enabled (170):\t%s\n\tlibinput Tapping Enabled (310):\t1\n\tlibinput Accel Speed (300):\t0.000000\n" "$(en 12)";;
  15) printf "Device 'Test Keyboard':\n\tDevice Enabled (170):\t0\n\tlibinput Send Events Mode Enabled (320):\t0, 0\n";;
  *) echo "unable to find device $2" >&2; exit 1;;
  esac;;
set-prop)
  [ "$3" = "Device Enabled" ] || exit 0
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); d[sys.argv[2]]=sys.argv[3]; json.dump(d,open(sys.argv[1],"w"))' "$S" "$2" "$4";;
*) exit 2;;
esac''')
    standin("xfconf-query", "exit 0")
    reset_calls()
    devs = mouse.devices()
    names = [(d["name"], d["floating"]) for d in devs]
    check("xinput list: the attached mouse and the FLOATING touchpad, not the floating keyboard, not XTEST",
          names == [("Test Wireless Mouse", False), ("Test Touchpad", True)], str(names))
    check("the switched-off touchpad is found and reads as off", len(touchpad.touchpads()) == 1
          and touchpad.enabled() is False)
    try:
        touchpad.set_enabled(True)
        ok, why = True, ""
    except SetError as e:
        ok, why = False, str(e)
    check("touchpad.set_enabled(True) on the floating touchpad succeeds", ok, why)
    check("... through xinput set-prop on its id, kept in xfconf", "xinput set-prop 12 Device Enabled 1" in calls()
          and any(c.startswith("xfconf-query -c pointers -p /Test_Touchpad/Properties/Device_Enabled") for c in calls()),
          str(calls()))
    check("... and it is attached again, on", not touchpad.touchpads()[0]["floating"] and touchpad.enabled() is True)
    check("the floating keyboard was never touched", not [c for c in calls() if "set-prop 15" in c])
finally:
    shutil.rmtree(T, ignore_errors=True)

print("hardening2: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
