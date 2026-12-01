#!/usr/bin/env python3
"""The laptop / media keys (Wave B item 3): airplane mode key, media keys, touchpad key.

    test_keys.py cli      no screen (nfua_noscreen), the panel off: the airplane key on a stand-in
                          laptop (fake sysfs radios + fake /proc/bus/input/handlers, stand-in rfkill
                          and nmcli), the decision kernel / here, THIS PC's real read-only state (no
                          radios: nothing runs); the touchpad on a stand-in xinput (a switched-off
                          touchpad is still found by name), the saved copy in a stand-in xfconf
                          store; no touchpad: nothing changes; the media keys on the stub players
    test_keys.py panel    the private hidden screen + private bus + private xfconfd: the panels
                          "Airplane mode on / off" and "Touchpad on / off" (slot stand-in glyphs,
                          pictures), the media keys on a stand-in MPRIS player (wide panel with the
                          new track, Stop), the real xinput of the hidden X server (no touchpad:
                          nothing changes), the saved copy written by the REAL xfconf-query into the
                          private xfconfd, and install.py --keys against the private xfconfd"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
WHAT = sys.argv[1] if len(sys.argv) > 1 else "cli"
import common as c  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

os.environ["XDG_DATA_HOME"] = os.path.join(c.WORK, "data")    # the airplane snapshot: throwaway
SYS = os.environ["NFUA_OSD_SYSFS"]
HANDLERS = os.path.join(c.WORK, "input-handlers")
XIN = os.path.join(c.WORK, "xinput.json")
XFSTORE = os.path.join(c.WORK, "xfconf.json")
os.environ.update({"NFUA_OSD_INPUT_HANDLERS": HANDLERS, "NFUA_OSD_XINPUT_STATE": XIN,
                   "NFUA_OSD_XINPUT": os.path.join(c.STUBS, "xinput"),
                   "NFUA_OSD_XFCONF": os.path.join(c.STUBS, "xfconf-query"),
                   "NFUA_OSD_XFCONF_STORE": XFSTORE,
                   "NFUA_OSD_UDEV": os.path.join(c.WORK, "udev")})
t = Checks("nfua-osd keys " + WHAT)


def set_radios(*soft):
    """The fake sysfs: one radio per value (0 on, 1 blocked); none = no radios (a desktop)."""
    base = os.path.join(SYS, "class", "rfkill")
    if os.path.isdir(base):
        import shutil
        shutil.rmtree(base)
    os.makedirs(base)
    for i, v in enumerate(soft):
        d = os.path.join(base, "rfkill%d" % i)
        os.makedirs(d)
        for k, val in (("type", ("wlan", "bluetooth")[i % 2]), ("name", ("phy0", "hci0")[i % 2]),
                       ("soft", str(v)), ("hard", "0")):
            with open(os.path.join(d, k), "w") as f:
                f.write(val + "\n")


def softs():
    base = os.path.join(SYS, "class", "rfkill")
    return [open(os.path.join(base, n, "soft")).read().strip() for n in sorted(os.listdir(base))]


def handlers(kernel):
    with open(HANDLERS, "w") as f:
        f.write(("N: Number=0 Name=rfkill\n" if kernel else "") +
                "N: Number=1 Name=kbd\nN: Number=2 Name=sysrq (filter)\nN: Number=4 Name=evdev Minor=64\n")


def radio_calls():
    return [l for l in c.calls() if l.startswith(("rfkill", "nmcli"))]


def pads(*devs):
    with open(XIN, "w") as f:
        json.dump(list(devs), f)


PAD = {"id": "12", "name": "Test Laptop TouchPad",
       "props": {"Device Enabled": "1", "libinput Tapping Enabled": "1", "libinput Accel Speed": "0.0"}}
MOUSE = {"id": "13", "name": "Test USB Mouse",
         "props": {"Device Enabled": "1", "libinput Accel Speed": "0.0"}}


def pad_on():
    return [d["props"]["Device Enabled"] for d in json.load(open(XIN))]


def xinput_calls():
    try:
        return open(XIN + ".log").read().splitlines()
    except OSError:
        return []


def xf():
    try:
        return json.load(open(XFSTORE))
    except (OSError, ValueError):
        return {}


SAVED = "/Test_Laptop_TouchPad/Properties/Device_Enabled"

# ---------------------------------------------------------------------------------- cli
if WHAT == "cli":
    import radios as R
    import touchpad as T
    c.run("--set", "enabled=false")
    print("==", "airplane: how the key arrives, who toggles")
    handlers(True)
    t.ok(R.kernel_handles(), "the kernel's rfkill input handler is read from the handlers list")
    t.eq([R.decide(m) for m in ("auto", "toggle", "show")], ["show", "toggle", "show"],
         "kernel handler: auto = only show; the setting overrides")
    handlers(False)
    t.ok(not R.kernel_handles(), "no handler line: the kernel does not toggle")
    t.eq(R.decide("auto"), "toggle", "no handler: auto = toggle here")
    with open(HANDLERS, "w") as f:
        f.write("N: Number=0 Name=rfkill-like\nN: Number=1 Name=kbd\n")
    t.ok(not R.kernel_handles(), "only the exact handler name counts")
    t.ok(not R.kernel_handles(os.path.join(c.WORK, "missing")), "no handlers file: False")

    print("==", "library helpers (nfua_common 0.2.37, Wave C): no copies left in touchpad.py / radios.py")
    import ast
    import nfua_common.airplane as LA
    import nfua_common.input as LI

    def tree_of(mod):
        return ast.parse(open(mod.__file__, encoding="utf-8").read())

    def defs(tree):
        return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    def assigned(tree):
        return {tg.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for tg in n.targets if isinstance(tg, ast.Name)}

    def requires(tree):
        return any(isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "require"
                   and getattr(getattr(n.func, "value", None), "id", "") == "nfua_common"
                   and len(n.args) == 2 and getattr(n.args[1], "value", "") == "0.2.37" for n in ast.walk(tree))
    tt, rt = tree_of(T), tree_of(R)
    t.eq(sorted(defs(tt) & {"props", "_flag", "xf_name", "udev_dir"}) + sorted(assigned(tt) & {"LINE", "PROP", "TAP"}), [],
         "touchpad.py: no xinput parser / name rule / udev reader of its own")
    t.ok(not any("Name=" in ast.unparse(f) for f in ast.walk(rt) if isinstance(f, ast.FunctionDef))
         and "handlers_file" not in defs(rt),
         "radios.py: no handlers-file reader of its own")
    t.ok(requires(tt) and requires(rt), "touchpad.py and radios.py ask for nfua_common 0.2.37 (nfua_common.require)")
    t.ok(T.Error is LI.Error, "touchpad.Error is nfua_common.input.Error")
    seen = []
    real_tp, real_pr, real_kh = LI.touchpads, LI.touchpad_present, LA.kernel_handles_key
    try:
        LI.touchpads = lambda xinput="xinput": seen.append(("touchpads", xinput)) or []
        LI.touchpad_present = lambda udev_dir=None: seen.append(("present", udev_dir)) or False
        LA.kernel_handles_key = lambda path=None: seen.append(("kernel", path)) or False
        T.touchpads(); T.present(); R.kernel_handles(); R.kernel_handles("/x/handlers")
    finally:
        LI.touchpads, LI.touchpad_present, LA.kernel_handles_key = real_tp, real_pr, real_kh
    t.eq(seen, [("touchpads", os.environ.get("NFUA_OSD_XINPUT") or "xinput"),
                ("present", os.environ.get("NFUA_OSD_UDEV") or None),
                ("kernel", os.environ.get("NFUA_OSD_INPUT_HANDLERS") or None), ("kernel", "/x/handlers")],
         "the library is asked, with this app's stand-ins (NFUA_OSD_XINPUT / _UDEV / _INPUT_HANDLERS)")
    t.eq(T.saved_prop("Test Laptop TouchPad (2)"), "/Test_Laptop_TouchPad_2/Properties/Device_Enabled",
         "the saved copy's name by the library's xf_pointer_name rule")

    print("==", "airplane key: the kernel already toggled (no second toggle)")
    set_radios(1, 1)                                 # the kernel blocked both before the key reached X
    handlers(True)
    open(os.path.join(c.STUB, "calls.log"), "a").close()
    n0 = len(radio_calls())
    rc, out, err = c.run("airplane", "key")
    t.eq(rc, 0, "airplane key with the kernel handler: exit 0", err)
    t.eq(radio_calls()[n0:], [], "no rfkill / nmcli call: nothing toggled a second time")
    t.eq(softs(), ["1", "1"], "the radios stay as the kernel left them")
    rc, out, err = c.run("airplane", "status", "--json")
    st = json.loads(out)
    t.eq((st["on"], st["kernel_handles_key"], st["key_does"]), (True, True, "show"), "status: on, kernel, show")

    print("==", "airplane key: no kernel handler -> toggled here, through nfua_common.airplane")
    set_radios(0, 0)
    handlers(False)
    n0 = len(radio_calls())
    rc, out, err = c.run("airplane", "key")
    t.eq(rc, 0, "airplane key toggles on: exit 0", err)
    t.eq(softs(), ["1", "1"], "every radio soft-blocked")
    t.ok("rfkill block all" in radio_calls()[n0:] and "nmcli radio all off" in radio_calls()[n0:],
         "rfkill block all + NetworkManager off (the library's on())", radio_calls()[n0:])
    snap = os.path.join(c.WORK, "data", "nfua", "shell", "airplane.json")
    t.ok(os.path.isfile(snap), "the shared snapshot is in the throwaway data folder")
    rc, out, err = c.run("airplane", "key")
    t.eq((rc, softs()), (0, ["0", "0"]), "pressed again: back off, both radios on again")
    t.ok(not os.path.exists(snap), "the snapshot is used up")
    set_radios(0, 1)                                 # Bluetooth was off before airplane mode
    c.run("airplane", "key")
    c.run("airplane", "key")
    t.eq(softs(), ["0", "1"], "on + off: a radio that was off stays off (put back as it was)")
    rc, out, err = c.run("--set", "airplane_key=show")
    set_radios(0, 0)
    n0 = len(radio_calls())
    c.run("airplane", "key")
    t.eq((softs(), radio_calls()[n0:]), (["0", "0"], []), "airplane_key=show: only shown, even without the handler")
    c.run("--set", "airplane_key=toggle")
    handlers(True)
    c.run("airplane", "key")
    t.eq(softs(), ["1", "1"], "airplane_key=toggle: toggled even with the kernel handler")
    c.run("--set", "airplane_key=auto")
    rc, out, err = c.run("airplane", "off")
    t.eq((rc, softs()), (0, ["0", "0"]), "airplane off")
    rc, out, err = c.run("airplane", "on", "--json")
    t.eq(rc, 2, "on --json: usage")

    print("==", "airplane key on a PC without radios (stand-in of this desktop)")
    set_radios()
    n0 = len(radio_calls())
    for sub in ("key", "toggle", "on"):
        rc, out, err = c.run("airplane", sub)
        t.eq(rc, 1, "airplane %s with no radios: exit 1" % sub)
    t.ok("no radios" in err, "says there are no radios", err)
    t.eq(radio_calls()[n0:], [], "no rfkill / nmcli call at all (NetworkManager's switches untouched)")
    rc, out, err = c.run("airplane", "status", "--json")
    t.eq((json.loads(out)["on"], json.loads(out)["key_does"]), (None, "nothing"), "status: unavailable")

    print("==", "airplane key on THIS PC's real read-only state (real /sys, real handlers list)")
    env = dict(os.environ)
    for k in ("NFUA_OSD_SYSFS", "NFUA_OSD_INPUT_HANDLERS", "NFUA_SYSROOT"):
        env.pop(k, None)
    n0 = len(radio_calls())
    r = subprocess.run(c.RUN + ["airplane", "status", "--json"], capture_output=True, text=True,
                       env=env, timeout=20)
    real = json.loads(r.stdout)
    import glob
    have = bool(glob.glob("/sys/class/rfkill/rfkill*"))
    t.eq(real["on"] is None, not have, "real state read (radios here: %s)" % have, real)
    if not have:
        r = subprocess.run(c.RUN + ["airplane", "key"], capture_output=True, text=True, env=env, timeout=20)
        t.eq(r.returncode, 1, "this PC: the key changes nothing (exit 1)", r.stderr)
        t.eq(radio_calls()[n0:], [], "this PC: no rfkill / nmcli call")
    t.eq(real["kernel_handles_key"], "Name=rfkill" in open("/proc/bus/input/handlers").read(),
         "the real handlers list is read")

    print("==", "touchpad: a switched-off touchpad is still found (floating slave)")
    pads(PAD, MOUSE)
    t.eq([(d["name"], d["enabled"]) for d in T.touchpads()], [("Test Laptop TouchPad", True)],
         "the touchpad (tapping property) and not the mouse")
    rc, out, err = c.run("touchpad", "toggle")
    t.eq((rc, pad_on()), (0, ["0", "1"]), "toggle: the touchpad off, the mouse untouched", err)
    t.ok("∼ Test Laptop TouchPad" in subprocess.run([os.environ["NFUA_OSD_XINPUT"], "list"],
                                                    capture_output=True, text=True).stdout,
         "the stand-in lists it as X does: a floating slave")
    t.eq([(d["name"], d["enabled"], d["floating"]) for d in T.touchpads()],
         [("Test Laptop TouchPad", False, True)], "found again while off (by its floating line)")
    t.eq(xf().get(SAVED), "0", "the saved copy (xfconf pointers Device_Enabled) says 0")
    rc, out, err = c.run("touchpad", "toggle")
    t.eq((rc, pad_on(), xf().get(SAVED)), (0, ["1", "1"], "1"), "toggle again: on, saved copy 1", err)
    rc, out, err = c.run("touchpad", "off")
    rc2, out2, err2 = c.run("touchpad", "off")
    t.eq((rc, rc2, pad_on()[0]), (0, 0, "0"), "off twice: stays off")
    rc, out, err = c.run("touchpad", "status", "--json")
    t.eq(json.loads(out)["on"], False, "status --json: off")
    rc, out, err = c.run("touchpad", "on")
    t.eq((rc, pad_on()[0], xf().get(SAVED)), (0, "1", "1"), "on")
    rc, out, err = c.run("touchpad", "sideways")
    t.eq(rc, 2, "unknown word: usage")

    print("==", "touchpad: none here (this desktop's case)")
    pads(MOUSE)
    before_xf = dict(xf())
    n0 = len(xinput_calls())
    rc, out, err = c.run("touchpad", "toggle")
    t.eq(rc, 1, "toggle without a touchpad: exit 1")
    t.ok("no touchpad" in err, "says no touchpad", err)
    t.ok(not any(l.startswith("set-prop") for l in xinput_calls()[n0:]), "no set-prop call")
    t.eq((pad_on(), xf()), (["1"], before_xf), "the mouse and the saved settings untouched")
    rc, out, err = c.run("touchpad", "status")
    t.eq((rc, out.strip()), (0, "no touchpad"), "status: no touchpad")
    t.ok(not T.present(), "udev: no touchpad in an empty database")
    os.makedirs(os.environ["NFUA_OSD_UDEV"], exist_ok=True)
    with open(os.path.join(os.environ["NFUA_OSD_UDEV"], "c13:70"), "w") as f:
        f.write("E:ID_INPUT=1\nE:ID_INPUT_TOUCHPAD=1\n")
    t.ok(T.present(), "udev: a touchpad (ID_INPUT_TOUCHPAD=1)")

    print("==", "media keys on the stub players")
    c.set_media(None)
    rc, out, err = c.run("media", "play")
    t.eq(rc, 1, "no player: exit 1")
    c.set_media([dict(c.PLAYER, status="Paused", bus="org.mpris.MediaPlayer2.b"), c.PLAYER])
    for word, method in (("prev", "Previous"), ("play", "PlayPause"), ("next", "Next"),
                         ("stop", "Stop"), ("pause", "Pause")):
        n0 = len(c.actions())
        rc, out, err = c.run("media", word)
        t.eq((rc, c.actions()[n0:]), (0, ["%s org.mpris.MediaPlayer2.mpv" % method]),
             "media %s -> %s to the PLAYING player" % (word, method))
    c.set_media([dict(c.PLAYER, status="Stopped", title="")])
    rc, out, err = c.run("media", "play")
    t.eq((rc, c.actions()[-1:]), (0, ["PlayPause org.mpris.MediaPlayer2.mpv"]),
         "only a stopped player: play still reaches it")
    rc, out, err = c.run("media", "louder")
    t.eq(rc, 2, "unknown media word: usage")

    print("==", "an automation session outside a test harness changes nothing (stand-ins first on PATH)")
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY",
                                                             "NFUA_OSD_MEDIA_STUB")}
    env["CLAUDE_TEST_SESSION"] = "1"
    set_radios(0, 0)
    handlers(False)
    pads(PAD)
    n0, x0 = len(radio_calls()), len(xinput_calls())
    for args in (["airplane", "key"], ["airplane", "on"], ["touchpad", "toggle"], ["media", "next"]):
        r = subprocess.run(c.RUN + args, capture_output=True, text=True, env=env, timeout=20)
        t.ok(r.returncode == 1 and "refused from an automation session" in r.stderr,
             "%s: refused" % " ".join(args), r.stderr)
    t.eq((softs(), radio_calls()[n0:], pad_on()), (["0", "0"], [], ["1"]), "radios and touchpad untouched")
    t.ok(not any(l.startswith("set-prop") for l in xinput_calls()[x0:]), "no set-prop")
    r = subprocess.run(c.RUN + ["airplane", "status", "--json"], capture_output=True, text=True, env=env, timeout=20)
    t.eq(r.returncode, 0, "status stays allowed (read only)")
    sys.exit(t.finish())

# ---------------------------------------------------------------------------------- panel
from nfua_common import instance  # noqa: E402
from nfua_common.testing import hidden  # noqa: E402
import wire  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
import pwd  # noqa: E402
SHOTS = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "nfua-osd-test", "shots")
os.makedirs(SHOTS, exist_ok=True)


def st():
    r = instance.ask(wire.SOCK, "STATUS", timeout=3)
    return json.loads(r) if r and r.startswith("{") else {}


def shot(name):
    from PIL import Image
    g = st()["geometry"]
    full = os.path.join(c.WORK, "full.png")
    hidden.shot(full)
    im = Image.open(full).convert("RGB")
    im.crop((max(0, g[0] - 24), max(0, g[1] - 24), g[0] + g[2] + 24, g[1] + g[3] + 24)).save(
        os.path.join(SHOTS, "%s.png" % name))
    return im, g


def text_is(title):
    return lambda: st().get("visible") and (st().get("text") or {}).get("title") == title


try:
    print("==", "airplane panel")
    set_radios(0, 0)
    handlers(False)
    rc, out, err = c.run("airplane", "key")
    t.eq(rc, 0, "airplane key (toggled here)", err)
    t.ok(c.wait(text_is("Airplane mode on"), 10), "panel: Airplane mode on", st())
    tx = st().get("text") or {}
    t.eq((tx.get("slot"), tx.get("slot_drawn")), ("osd.airplane-on", "glyph"),
         "icon slot osd.airplane-on, drawn by its stand-in glyph (no picture assigned)")
    im, g = shot("dark-airplane-on")
    t.eq((g[2], g[3]), (710, 104), "the text panel's size at 200 % (355 x 52)")
    # the glyph sits in the 32 px icon box at the left: some pixels there are the text colour
    box = [im.getpixel((x, y)) for x in range(g[0] + 32, g[0] + 96) for y in range(g[1] + 20, g[1] + 84)]
    t.ok(sum(1 for p in box if p[0] > 200 and p[1] > 200 and p[2] > 200) > 40,
         "the airplane glyph is painted (white strokes on the dark panel)")
    handlers(True)                               # the kernel toggles; here: only shown
    set_radios(0, 0)
    rc, out, err = c.run("airplane", "key")
    t.ok(c.wait(text_is("Airplane mode off"), 5), "kernel did it: panel shows the state (off)")
    t.eq(st()["text"]["slot"], "osd.airplane-off", "slot osd.airplane-off")
    shot("dark-airplane-off")

    print("==", "touchpad panel")
    pads(PAD)
    rc, out, err = c.run("touchpad", "toggle")
    t.eq(rc, 0, "touchpad toggle", err)
    t.ok(c.wait(text_is("Touchpad off"), 5), "panel: Touchpad off")
    t.eq((st()["text"]["slot"], st()["text"]["slot_drawn"]), ("osd.touchpad-off", "glyph"), "slot osd.touchpad-off")
    shot("dark-touchpad-off")
    c.run("touchpad", "toggle")
    t.ok(c.wait(text_is("Touchpad on"), 5), "panel: Touchpad on")
    shot("dark-touchpad-on")

    print("==", "an assigned picture replaces the stand-in glyph (the slot is live)")
    svg = os.path.join(c.WORK, "square.svg")
    with open(svg, "w") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
                '<rect x="4" y="4" width="24" height="24" fill="currentColor"/></svg>')
    icons = os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "shell", "icons.json")
    os.makedirs(os.path.dirname(icons), exist_ok=True)
    with open(icons, "w") as f:
        json.dump({"format": 1, "slots": {"osd.airplane-on": {"source": svg}}}, f)
    set_radios(1, 1)
    handlers(True)
    c.run("airplane", "key")
    t.ok(c.wait(lambda: text_is("Airplane mode on")() and st()["text"].get("slot_drawn") == "picture", 5),
         "the user's picture for osd.airplane-on is drawn", st().get("text"))
    im, g = shot("dark-airplane-on-picture")
    t.eq(im.getpixel((g[0] + 64, g[1] + 52))[:3], (255, 255, 255),
         "the filled square, tinted with the text colour, sits in the icon box")
    os.unlink(icons)

    print("==", "touchpad: the saved copy through the REAL xfconf-query into the private xfconfd")
    real_xf = "/usr/bin/xfconf-query"
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    assert bus and "/run/user/" not in bus, "private bus only"
    env = dict(os.environ, NFUA_OSD_XFCONF=real_xf)
    subprocess.run(c.RUN + ["touchpad", "off"], env=env, capture_output=True, timeout=20)
    q = subprocess.run([real_xf, "-c", "pointers", "-p", SAVED], capture_output=True, text=True)
    t.eq((q.returncode, q.stdout.strip()), (0, "0"), "private xfconfd: pointers %s = 0 (created as int)" % SAVED)
    subprocess.run(c.RUN + ["touchpad", "on"], env=env, capture_output=True, timeout=20)
    q = subprocess.run([real_xf, "-c", "pointers", "-p", SAVED], capture_output=True, text=True)
    t.eq(q.stdout.strip(), "1", "and 1 again")

    print("==", "touchpad: the hidden X server's real devices (no touchpad, like this PC)")
    env = dict(os.environ, NFUA_OSD_XINPUT="/usr/bin/xinput", NFUA_OSD_XFCONF=real_xf)
    before = subprocess.run([real_xf, "-c", "pointers", "-l", "-v"], capture_output=True, text=True).stdout
    r = subprocess.run(c.RUN + ["touchpad", "toggle"], env=env, capture_output=True, text=True, timeout=20)
    t.eq(r.returncode, 1, "real xinput, no touchpad: exit 1", r.stderr)
    t.ok("no touchpad" in r.stderr, "says no touchpad", r.stderr)
    after = subprocess.run([real_xf, "-c", "pointers", "-l", "-v"], capture_output=True, text=True).stdout
    t.eq(after, before, "the pointers channel is unchanged")
    props = subprocess.run(["/usr/bin/xinput", "list", "--short"], capture_output=True, text=True).stdout
    t.ok("floating" not in props, "no device was switched off on the hidden X server")

    print("==", "media keys on a stand-in MPRIS player (private bus)")
    instance.ask(wire.SOCK, "QUIT", timeout=3)    # the panel again without the stub players
    t.ok(c.wait(lambda: instance.ask(wire.SOCK, instance.PING, timeout=1) is None, 5), "panel quit")
    os.environ.pop("NFUA_OSD_MEDIA_STUB", None)
    plog = os.path.join(c.WORK, "player.log")
    fake = subprocess.Popen([sys.executable, os.path.join(c.HERE, "fake_player.py"), plog],
                            stdout=subprocess.PIPE, text=True, env=dict(os.environ))
    t.eq(fake.stdout.readline().strip(), "ready", "stand-in player on the private bus")
    try:
        c.sink(30)
        rc, out, err = c.run("media", "next")
        t.eq(rc, 0, "media next", err)
        t.ok(c.wait(lambda: open(plog).read().split() == ["Next"], 3), "Next reached the player")
        t.ok(c.wait(lambda: (st().get("media") or {}).get("title") == "Bus Song 2", 5),
             "the wide panel shows the NEW track (read again after the key)", st().get("media"))
        s = st()
        t.eq((s.get("kind"), s.get("wide"), s.get("level"), s.get("media_key")), ("volume", True, 30, True),
             "the volume panel with the media (classic media flyout), level 30")
        shot("dark-media-key")
        rc, out, err = c.run("media", "play")
        t.ok(c.wait(lambda: open(plog).read().split() == ["Next", "PlayPause"], 3), "play -> PlayPause")
        t.ok(c.wait(lambda: (st().get("media") or {}).get("status") == "Paused", 5), "panel: Paused")
        rc, out, err = c.run("media", "pause")
        t.ok(c.wait(lambda: open(plog).read().split()[-1:] == ["Pause"], 3), "pause -> Pause")
        rc, out, err = c.run("media", "prev")
        t.ok(c.wait(lambda: open(plog).read().split()[-1:] == ["Previous"], 3), "prev -> Previous")
        rc, out, err = c.run("media", "stop")
        t.ok(c.wait(lambda: open(plog).read().split()[-1:] == ["Stop"], 3), "stop -> Stop")
        t.ok(c.wait(text_is("Stopped"), 5), "panel: Stopped", st().get("text"))
        rc, out, err = c.run("media", "play")
        t.eq(rc, 0, "a stopped player still gets the play key")
        t.ok(c.wait(lambda: open(plog).read().split()[-1:] == ["PlayPause"], 3), "stopped + play -> PlayPause")
    finally:
        fake.terminate()
        fake.wait(5)

    print("==", "install.py --keys against the private xfconfd (real xfconf-query)")
    path = ":".join(p for p in os.environ["PATH"].split(":") if os.path.realpath(p) != os.path.realpath(c.STUBS))
    ienv = dict(os.environ, PATH=path)
    for k in ("NFUA_OSD_XFCONF", "NFUA_OSD_SYSFS", "NFUA_OSD_UDEV"):
        ienv.pop(k, None)
    real = pwd.getpwuid(os.getuid()).pw_dir
    assert os.path.realpath(os.environ["HOME"]) != os.path.realpath(real), "throwaway HOME only"
    KEYS = "xfce4-keyboard-shortcuts"

    def key(k):
        r = subprocess.run([real_xf, "-c", KEYS, "-p", "/commands/custom/" + k], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    subprocess.run([real_xf, "-c", KEYS, "-p", "/commands/custom/XF86AudioPlay", "-n", "-t", "string",
                    "-s", "someplayer --toggle"], check=True)
    plan = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--keys", "--dry-run"],
                          env=ienv, capture_output=True, text=True, timeout=60)
    t.eq(plan.returncode, 0, "--keys --dry-run", plan.stderr)
    t.eq(key("XF86AudioNext"), None, "--dry-run wrote nothing")
    rows = {l.split()[0]: l.split()[1] for l in plan.stdout.splitlines() if l.strip()}
    t.eq(rows.get("XF86AudioPlay"), "taken", "dry-run: a bound key is reported as taken")
    # this PC's real read-only hardware (real /sys and udev): only what exists here is bound
    ins = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--keys"],
                         env=ienv, capture_output=True, text=True, timeout=60)
    t.eq(ins.returncode, 0, "install.py --keys (throwaway HOME, private xfconfd)", ins.stderr[-400:])
    B = os.path.join(os.environ["HOME"], ".local", "bin", "nfua-osd")
    t.eq([key(k) for k in ("XF86AudioPrev", "XF86AudioNext", "XF86AudioStop", "XF86AudioPause")],
         ["%s media %s" % (B, w) for w in ("prev", "next", "stop", "pause")], "free media keys bound")
    t.eq(key("XF86AudioPlay"), "someplayer --toggle", "the taken key is NOT overwritten")
    t.ok("XF86AudioPlay is taken (someplayer --toggle)" in ins.stdout, "and reported", ins.stdout)
    t.eq(key("XF86AudioMute"), "%s volume mute" % B, "volume keys as before")
    import glob
    here_radios = bool(glob.glob("/sys/class/rfkill/rfkill*"))
    here_panel = bool(glob.glob("/sys/class/backlight/*"))
    t.eq(key("XF86RFKill") is not None, here_radios, "airplane key bound only with radios (here: %s)" % here_radios)
    t.eq(key("XF86MonBrightnessUp") is not None, here_panel, "brightness keys only with a laptop panel (here: %s)" % here_panel)
    import touchpad as T
    os.environ.pop("NFUA_OSD_UDEV", None)
    here_pad = T.present()
    t.eq(key("XF86TouchpadToggle") is not None, here_pad, "touchpad key only with a touchpad (here: %s)" % here_pad)
    # a stand-in laptop: radios, a backlight panel, a touchpad in udev's database
    set_radios(0, 0)
    bl = os.path.join(SYS, "class", "backlight", "test_backlight")
    os.makedirs(bl, exist_ok=True)
    for k, v in (("type", "firmware"), ("max_brightness", "100"), ("brightness", "50"),
                 ("actual_brightness", "50")):
        with open(os.path.join(bl, k), "w") as f:
            f.write(v + "\n")
    udev = os.path.join(c.WORK, "udev-laptop")
    os.makedirs(udev, exist_ok=True)
    with open(os.path.join(udev, "c13:70"), "w") as f:
        f.write("E:ID_INPUT_TOUCHPAD=1\n")
    subprocess.run([real_xf, "-c", KEYS, "-p", "/commands/custom/XF86MonBrightnessDown", "-n", "-t",
                    "string", "-s", "my-brightness down"], check=True)
    lenv = dict(ienv, NFUA_OSD_SYSFS=SYS, NFUA_OSD_UDEV=udev)
    ins = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--keys"],
                         env=lenv, capture_output=True, text=True, timeout=60)
    t.eq(ins.returncode, 0, "install.py --keys on the stand-in laptop", ins.stderr[-400:])
    t.eq([key(k) for k in ("XF86RFKill", "XF86TouchpadToggle", "XF86TouchpadOn", "XF86TouchpadOff",
                           "XF86MonBrightnessUp")],
         ["%s %s" % (B, w) for w in ("airplane key", "touchpad toggle", "touchpad on", "touchpad off",
                                      "brightness up")], "laptop keys bound where free")
    t.eq(key("XF86MonBrightnessDown"), "my-brightness down", "a taken brightness key is left alone")
    ins = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--undo"],
                         env=lenv, capture_output=True, text=True, timeout=60)
    t.eq([key(k) for k in ("XF86AudioNext", "XF86RFKill", "XF86TouchpadToggle", "XF86MonBrightnessUp")],
         [None] * 4, "--undo removes the keys it bound")
    t.eq((key("XF86AudioPlay"), key("XF86MonBrightnessDown")), ("someplayer --toggle", "my-brightness down"),
         "--undo leaves the taken keys as they were")
finally:
    instance.ask(wire.SOCK, "QUIT", timeout=3)
sys.exit(t.finish())
