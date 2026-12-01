#!/usr/bin/env python3
"""Wave C2-1 Group 5 tests on the hidden screen (run through tests/hidden.sh; never :0):

  M-90  Multi-window stacked indicator (.task.multi) across Classic/Modern, 4 edges, Dark/Light, Accent
  M-15  Speaker flyout inline per-app volume sliders, mute, output routing (move-sink-input),
        Simple/Expanded toggle, lazy loading (0 idle queries when closed), plus Mixer app routing
  M-14  Quick Bluetooth A2DP / HFP profile toggle in Speaker flyout when BT card is active
  M-21  Auto-detected "Restart to BIOS / UEFI" in Power menu & Shut Down box when logind
        CanRebootToFirmwareSetup returns "yes" (and hidden on "no", preserves custom entries)
  M-43  EN/UA right-click menu (switch layout, Keyboard/Language/Region settings), LayoutFlyout
        settings footer link, and tooltip showing the real active switch-key shortcut

Last line: "N checks, M failed"."""
import json
import os
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
W = os.environ["W"]
XDO = "/usr/bin/xdotool"
PA = os.path.join(HERE, "bin", "pactl")

count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]), flush=True)
    return bool(ok)


def sh(*a, env=None):
    return subprocess.run(a, capture_output=True, text=True, timeout=20, env=env)


def run_tb(*a):
    return sh(sys.executable, TASKBAR, *a)


def state():
    for _ in range(5):
        try:
            return json.loads(run_tb("--status").stdout)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.25)
    return {}


def wait(cond, timeout=8.0, step=0.12):
    end = time.monotonic() + timeout
    v = None
    while time.monotonic() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def centre(rect):
    return rect[0] + rect[2] // 2, rect[1] + rect[3] // 2


def move(x, y):
    sh(XDO, "mousemove", str(int(x)), str(int(y)))


def click(rect_or_pt, button=1):
    x, y = centre(rect_or_pt) if len(rect_or_pt) == 4 else rect_or_pt
    sh(XDO, "mousemove", str(int(x)), str(int(y)), "click", str(button))


def key(*keys):
    for k in keys:
        sh(XDO, "key", k)


def setv(*pairs):
    r = run_tb("--set", *pairs)
    time.sleep(1.0)
    return r.returncode == 0


def buttons():
    return ((state().get("tasks") or {}).get("buttons")) or []


def shot(name, r):
    path = os.path.join(W, name)
    subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path] + [str(v) for v in r], check=True)
    from PIL import Image
    return Image.open(path).convert("RGB")


def set_theme(mode, accent="#0078d7"):
    theme = os.path.join(os.environ["HOME"], ".config", "nfua", "shell", "theme.json")
    os.makedirs(os.path.dirname(theme), exist_ok=True)
    with open(theme + ".tmp", "w") as f:
        json.dump({"shell": mode, "mode": mode, "accent": accent}, f)
    os.replace(theme + ".tmp", theme)
    time.sleep(0.7)


try:
    # Stand-in nfua-settings logging calls to $W/settings-opened
    bindir = os.path.join(W, "bin")
    os.makedirs(bindir, exist_ok=True)
    os.environ["PATH"] = bindir + ":" + os.environ["PATH"]
    fake_settings = os.path.join(bindir, "nfua-settings")
    with open(fake_settings, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> %s/settings-opened\n" % W)
    os.chmod(fake_settings, 0o755)
    for fn in ("settings-opened", "pactl-calls", "pa-state.json", "pactl-events", "power.log"):
        p = os.path.join(W, fn)
        if os.path.exists(p):
            os.remove(p)

    # Start private system bus + fake logind on NFUA_TASKBAR_LOGIND_BUS
    logind_addr = os.environ["NFUA_TASKBAR_LOGIND_BUS"]
    logind_sock = logind_addr.split("unix:path=", 1)[1]
    if os.path.exists(logind_sock):
        os.remove(logind_sock)
    bus_conf = os.path.join(W, "logind-bus.conf")
    with open(bus_conf, "w") as f:
        f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" '
                '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>system</type>'
                '<listen>unix:path=%s</listen><policy context="default"><allow send_destination="*"/>'
                '<allow own="*"/><allow eavesdrop="false"/></policy></busconfig>' % logind_sock)
    bus = subprocess.Popen(["dbus-daemon", "--config-file=" + bus_conf, "--nofork", "--print-address"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    procs.append(bus)
    check("private logind bus ready", bus.stdout.readline().strip().startswith("unix:path=" + logind_sock))
    logind = subprocess.Popen([sys.executable, os.path.join(HERE, "fakelogind.py"), logind_addr],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    procs.append(logind)
    check("fake logind ready", logind.stdout.readline().strip() == "ready")

    cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfg_dir, exist_ok=True)
    cfg_file = os.path.join(cfg_dir, "config.json")
    with open(cfg_file, "w") as f:
        json.dump({
            "items": ["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"],
            "start": {"command": "true"},
            "tasks": {"pinned": [], "previews": False},
            "tray": {"shown": [], "order": []},
            "power": {"shutdown": "true", "restart": "true", "signout": "true", "others": []},
            "accent": False,
        }, f)

    set_theme("dark", "#0078d7")
    sh("setxkbmap", "-layout", "us,ua", "-option", "grp:alt_shift_toggle")

    tb = subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    check("taskbar started on hidden screen", wait(lambda: state().get("rect"), 15))

    # ================================================================ M-90: .task.multi across styles / edges / themes / accent
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    css_errs = []
    prov = Gtk.CssProvider()
    prov.connect("parsing-error", lambda _p, _s, err: css_errs.append(err.message))
    prov.load_from_path(os.path.join(ROOT, "style.css"))
    check("M-90: style.css parses with zero CSS errors", not css_errs, css_errs)

    # Open 1 window of SingleApp and 2 windows of MultiApp
    w_single = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), "SingleApp", "Single"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    w_multi1 = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), "MultiApp", "Multi 1"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    w_multi2 = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), "MultiApp", "Multi 2"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.extend([w_single, w_multi1, w_multi2])
    b_s = wait(lambda: next((b for b in buttons() if "singleapp" in b["key"].lower() and len(b["windows"]) == 1), None), 10)
    b_m = wait(lambda: next((b for b in buttons() if "multiapp" in b["key"].lower() and len(b["windows"]) == 2), None), 10)
    check("M-90: 1-window button lacks .multi, 2-window button has .multi",
          bool(b_s and b_m) and "multi" not in b_s["classes"] and "multi" in b_m["classes"], (b_s, b_m))

    def diff_edge_pixels(im_a, im_b):
        return sum(1 for y in range(min(im_a.size[1], im_b.size[1]))
                   for x in range(min(im_a.size[0], im_b.size[0]))
                   if im_a.getpixel((x, y)) != im_b.getpixel((x, y)))

    # Keep pointer away from the bar so hover doesn't interfere
    move(1900, 600)
    for style, look_name, edge, use_accent in (
        ("classic", "dark", "bottom", False),
        ("classic", "light", "bottom", False),
        ("classic", "dark", "top", False),
        ("classic", "dark", "left", False),
        ("classic", "dark", "right", False),
        ("classic", "dark", "bottom", True),
        ("modern", "dark", "bottom", False),
        ("modern", "light", "bottom", False),
        ("modern", "dark", "top", False),
        ("modern", "dark", "left", False),
        ("modern", "dark", "right", False),
        ("modern", "dark", "bottom", True),
    ):
        set_theme(look_name, "#0078d7")
        setv("style=" + style, "edge=" + edge, "accent=" + ("true" if use_accent else "false"))
        move(1900, 600)
        time.sleep(0.35)
        bs = wait(lambda: next((b for b in buttons() if "singleapp" in b["key"].lower()), None), 5)
        bm = wait(lambda: next((b for b in buttons() if "multiapp" in b["key"].lower()), None), 5)
        if bs and bm and bs.get("rect") and bm.get("rect"):
            # Compare right 4px slice (horizontal) or bottom 4px slice (vertical)
            vert = edge in ("left", "right")
            ra, rb = bs["rect"], bm["rect"]
            if vert:
                sa = [ra[0], ra[1] + ra[3] - 8, ra[2], 8]
                sb = [rb[0], rb[1] + rb[3] - 8, rb[2], 8]
            else:
                sa = [ra[0] + ra[2] - 8, ra[1], 8, ra[3]]
                sb = [rb[0] + rb[2] - 8, rb[1], 8, rb[3]]
            ima = shot("m90-s-%s-%s-%s-%s.png" % (style, look_name, edge, int(use_accent)), sa)
            imb = shot("m90-m-%s-%s-%s-%s.png" % (style, look_name, edge, int(use_accent)), sb)
            n_diff = diff_edge_pixels(ima, imb)
            ok_stack = True
            if style == "modern":
                ok_stack = bm.get("multi_stack") is not None and bs.get("multi_stack") is None
            check("M-90: %s %s %s accent=%s renders distinct multi-window indicator (diff=%d)"
                  % (style, look_name, edge, use_accent, n_diff),
                  n_diff >= 8 and ok_stack, (n_diff, bm.get("multi_stack"), bs.get("multi_stack")))

    set_theme("dark", "#0078d7")
    setv("style=classic", "edge=bottom", "accent=false")
    # M-140: verify Classic active .task.multi renders 2px @bar_bg gap + 3px shaded right card + notched bottom bar
    bm_act = wait(lambda: next((b for b in buttons() if "multiapp" in b["key"].lower()), None), 5)
    if bm_act and bm_act.get("rect"):
        click(bm_act["rect"], 1)
        time.sleep(0.25)
        move(1900, 600)
        time.sleep(0.25)
        bm_act = wait(lambda: next((b for b in buttons() if "multiapp" in b["key"].lower() and "active" in b["classes"]), None), 5)
        if bm_act and bm_act.get("rect"):
            rb = bm_act["rect"]
            # Right 16 screen px slice (2px/logical -> 10px = 4px gap + 6px shaded right edge)
            im_m140 = shot("m140-active-multi.png", [rb[0] + rb[2] - 16, rb[1], 16, rb[3]])
            mid_y = rb[3] // 2
            bot_y = rb[3] - 2
            front_mid = im_m140.getpixel((2, mid_y))
            gap_mid = im_m140.getpixel((7, mid_y))
            card_mid = im_m140.getpixel((13, mid_y))
            front_bot = im_m140.getpixel((2, bot_y))
            gap_bot = im_m140.getpixel((7, bot_y))
            card_bot = im_m140.getpixel((13, bot_y))
            check("M-140: Classic active .task.multi shows @bar_bg gap, 3px shaded right card, and notched bottom bar",
                  gap_mid == (16, 16, 16) and gap_bot == (16, 16, 16)
                  and card_mid != gap_mid and card_mid != front_mid
                  and front_bot != gap_bot and card_bot != front_bot,
                  (front_mid, gap_mid, card_mid, front_bot, gap_bot, card_bot))
    for w in (w_single, w_multi1, w_multi2):
        w.terminate()
    for w in (w_single, w_multi1, w_multi2):
        w.wait(5)
        procs.remove(w)

    # ================================================================ M-15 & M-14: Speaker flyout lazy load, per-app sliders, routing & BT profile
    calls_before = read(W + "/pactl-calls")
    check("M-15: closed Speaker flyout issues 0 list sink-inputs / list cards queries at idle",
          "list sink-inputs" not in calls_before and "list cards" not in calls_before, calls_before)

    sh(PA, "fake-add-sink", "fake_hdmi", "Fake HDMI (test)")
    sh(PA, "fake-add-input", "101", "Discord", "discord")
    sh(PA, "fake-add-input", "102", "Game", "utilities-terminal")
    bt_profiles = json.dumps({
        "a2dp-sink": {"description": "High Fidelity Playback (A2DP Sink)", "priority": 20, "available": True},
        "headset-head-unit": {"description": "Headset Head Unit (HSP/HFP)", "priority": 10, "available": True},
    })
    sh(PA, "fake-add-card", "50", "bluez_card.AA_BB_CC_DD_EE_FF", "BT Studio Headset", "a2dp-sink", bt_profiles)

    st = state()
    click(st["parts"]["volume"])
    fly = wait(lambda: state()["volume"]["flyout"] and state()["volume"]["device"], 5)
    apps_list = wait(lambda: (state()["volume"]["device"] or {}).get("apps")
                     if len((state()["volume"]["device"] or {}).get("apps") or []) == 2
                     and all(a.get("scale") and a.get("mute") for a in (state()["volume"]["device"] or {}).get("apps") or [])
                     else None, 5)
    check("M-15: opening Speaker flyout lazily loads both per-app sliders",
          bool(fly and apps_list) and [a["name"] for a in apps_list] == ["Discord", "Game"],
          apps_list)

    # Adjust Discord's per-app volume slider
    discord = apps_list[0]
    sc = discord["scale"]
    click((sc[0] + sc[2] // 4, sc[1] + sc[3] // 2))
    pa = lambda: json.loads(read(W + "/pa-state.json"))  # noqa: E731
    check("M-15: per-app slider changes Discord volume without changing Game",
          wait(lambda: pa()["inputs"][0]["level"] < 50 and pa()["inputs"][1]["level"] == 100, 4), pa()["inputs"])

    # Mute & unmute Discord inline
    discord = wait(lambda: next(a for a in state()["volume"]["device"]["apps"] if a["name"] == "Discord"), 4)
    click(discord["mute"])
    check("M-15: inline app mute button mutes Discord",
          wait(lambda: pa()["inputs"][0]["mute"] is True and pa()["inputs"][1]["mute"] is False, 4), pa()["inputs"])
    time.sleep(0.35)
    click(discord["mute"])
    check("M-15: clicking again unmutes Discord",
          wait(lambda: pa()["inputs"][0]["mute"] is False, 4), pa()["inputs"])

    # Route Discord to Fake HDMI (test) via compact per-app output picker
    discord = wait(lambda: next(a for a in state()["volume"]["device"]["apps"] if a["name"] == "Discord"), 4)
    check("M-15: per-app output device picker is visible with 2 sinks", bool(discord.get("sink_picker")), discord)
    click(discord["sink_picker"])
    wait(lambda: state()["volume"]["device"].get("menu"), 4)
    key("Down", "Down", "Return")
    check("M-15: per-app routing runs pactl move-sink-input and moves Discord to Fake HDMI",
          wait(lambda: pa()["inputs"][0]["sink"] == 2 and pa()["inputs"][1]["sink"] == 1, 5)
          and "move-sink-input 101 fake_hdmi" in read(W + "/pactl-calls"),
          (pa()["inputs"], read(W + "/pactl-calls")))

    # Verify M-14 Bluetooth toggle inside the same flyout
    bt = wait(lambda: state()["volume"]["device"].get("bluetooth"), 4)
    check("M-14: active Bluetooth card shows profile toggle in a2dp mode",
          bool(bt) and bt["mode"] == "a2dp" and bt["description"] == "BT Studio Headset", bt)
    if bt:
        click(bt["headset"])
        check("M-14: clicking Headset (With Mic) switches card to headset-head-unit",
              wait(lambda: (state()["volume"]["device"].get("bluetooth") or {}).get("mode") == "headset"
                   and pa()["cards"][0]["active_profile"] == "headset-head-unit", 5), pa()["cards"])
        bt2 = state()["volume"]["device"]["bluetooth"]
        click(bt2["hq"])
        check("M-14: clicking High Quality Audio (No Mic) switches back to a2dp-sink",
              wait(lambda: (state()["volume"]["device"].get("bluetooth") or {}).get("mode") == "a2dp"
                   and pa()["cards"][0]["active_profile"] == "a2dp-sink", 5), pa()["cards"])

    # M-125: VolumeFlyout anchors Master Volume at bottom above speaker on bottom taskbar, mixer above it
    st_bot = state()
    bar_bot = st_bot["rect"]
    fly_bot = (st_bot.get("flyout") or {}).get("rect")
    dv_bot = st_bot["volume"]["device"]
    master_scale_bot = st_bot["volume"]["scale"]
    app_scales_bot = [a["scale"] for a in dv_bot["apps"]]
    check("M-125: bottom taskbar anchors Master Volume below Volume Mixer apps and above speaker icon",
          bool(fly_bot and master_scale_bot and len(app_scales_bot) == 2)
          and all(sc[1] + sc[3] <= dv_bot["picker"][1] < master_scale_bot[1] for sc in app_scales_bot)
          and abs((fly_bot[1] + fly_bot[3]) - bar_bot[1]) <= 2,
          (bar_bot, fly_bot, dv_bot["picker"], master_scale_bot, app_scales_bot))

    # Toggle Simple / Expanded mode
    dv = state()["volume"]["device"]
    master_bottom_offset = (fly_bot[1] + fly_bot[3]) - state()["volume"]["scale"][1]
    click(dv["mode_button"])
    check("M-15: Simple toggle switches flyout to simple mode and hides per-app sliders",
          wait(lambda: (state()["volume"]["device"] or {}).get("mode") == "simple"
               and (state()["volume"]["device"] or {}).get("apps") == [], 4)
          and state()["settings"]["volume.flyout_mode"] == "simple", state()["volume"])
    st_simple = state()
    fly_simple = (st_simple.get("flyout") or {}).get("rect")
    simple_bottom_offset = (fly_simple[1] + fly_simple[3]) - st_simple["volume"]["scale"][1]
    check("M-125: Master Volume stays anchored at the bottom when toggling Simple / Per-app",
          abs(master_bottom_offset - simple_bottom_offset) <= 4,
          (master_bottom_offset, simple_bottom_offset))
    click(state()["volume"]["device"]["mode_button"])
    check("M-15: Per-app toggle switches back to expanded mode",
          wait(lambda: (state()["volume"]["device"] or {}).get("mode") == "expanded"
               and len((state()["volume"]["device"] or {}).get("apps") or []) == 2, 4), state()["volume"])

    key("Escape")
    check("M-15: Esc closes Speaker flyout (grab restored after app sink menu)",
          wait(lambda: not state()["volume"]["flyout"], 4))

    # M-125: top taskbar flips VolumeFlyout cleanly (Master anchored at top below speaker, mixer below it)
    setv("edge=top")
    st_top_bar = wait(lambda: state().get("settings", {}).get("edge") == "top" and state(), 5)
    click(st_top_bar["parts"]["volume"])
    fly_top_ready = wait(lambda: state()["volume"]["flyout"] and len((state()["volume"]["device"] or {}).get("apps") or []) == 2, 5)
    st_top = state()
    bar_top = st_top["rect"]
    fly_top = (st_top.get("flyout") or {}).get("rect")
    dv_top = st_top["volume"]["device"]
    master_scale_top = st_top["volume"]["scale"]
    app_scales_top = [a["scale"] for a in dv_top["apps"]]
    check("M-125: top taskbar flips VolumeFlyout so Master Volume sits at top below speaker and mixer rows below it",
          bool(fly_top_ready and fly_top and master_scale_top and len(app_scales_top) == 2)
          and abs(fly_top[1] - (bar_top[1] + bar_top[3])) <= 2
          and all(dv_top["picker"][1] < master_scale_top[1] + master_scale_top[3] <= sc[1] for sc in app_scales_top),
          (bar_top, fly_top, dv_top["picker"], master_scale_top, app_scales_top))
    key("Escape")
    wait(lambda: not state()["volume"]["flyout"], 4)
    setv("edge=bottom")

    # Also test Mixer window per-app sink routing
    sh(PA, "fake-remove-card", "bluez_card.AA_BB_CC_DD_EE_FF")
    run_tb("--mixer")
    mx = wait(lambda: (state().get("mixer") or {}).get("open") and state()["mixer"], 6)
    check("M-15: Volume Mixer opens with 2 apps", bool(mx) and len(mx.get("apps") or []) == 2, mx)
    key("Escape")
    wait(lambda: not (state().get("mixer") or {}).get("open"), 5)
    sh(PA, "fake-remove-input", "101")
    sh(PA, "fake-remove-input", "102")
    sh(PA, "fake-remove-sink", "fake_hdmi")

    # ================================================================ M-21: Auto-detected Restart to BIOS / UEFI
    logind.stdin.write("fw no\n")
    logind.stdin.flush()
    logind.stdout.readline()
    click(state()["parts"]["start"], 3)
    m = wait(lambda: state()["power"]["menu"], 4)
    check("M-21: CanRebootToFirmwareSetup='no' omits Restart to BIOS / UEFI",
          bool(m) and m[-2][1] == ["Sign out", "Shut down", "Restart"], m)
    key("Escape")
    wait(lambda: state()["power"]["menu"] is None, 3)

    logind.stdin.write("fw yes\n")
    logind.stdin.flush()
    logind.stdout.readline()
    click(state()["parts"]["start"], 3)
    m = wait(lambda: state()["power"]["menu"], 4)
    check("M-21: CanRebootToFirmwareSetup='yes' adds Restart to BIOS / UEFI to Power submenu",
          bool(m) and m[-2][1] == ["Sign out", "Shut down", "Restart", "-", "Restart to BIOS / UEFI"], m)
    key("Escape")
    wait(lambda: state()["power"]["menu"] is None, 3)

    run_tb("--shutdown-dialog", "bios")
    d = wait(lambda: (state()["power"].get("dialog") or {}).get("active") and state()["power"]["dialog"], 5)
    check("M-21: --shutdown-dialog bios selects built-in Restart to BIOS / UEFI tile",
          bool(d) and d["options"] == ["shutdown", "restart", "signout", "bios"] and d["selected"] == "bios", d)
    key("Return")
    check("M-21: Confirming Restart to BIOS / UEFI invokes systemctl reboot --firmware-setup",
          wait(lambda: "bios\tsystemctl reboot --firmware-setup" in read(W + "/power.log"), 4), read(W + "/power.log"))

    # Custom BIOS entry in config.json is preserved and not duplicated when CanRebootToFirmwareSetup='yes'
    c = json.loads(read(cfg_file))
    c["power"]["others"] = [{"id": "bios", "label": "Custom _BIOS", "name": "Custom BIOS",
                             "command": "true", "icon": "restart"}]
    with open(cfg_file, "w") as f:
        json.dump(c, f)
    time.sleep(0.8)
    click(state()["parts"]["start"], 3)
    m = wait(lambda: state()["power"]["menu"], 4)
    check("M-21: custom BIOS entry in config.json is preserved without duplicating auto entry",
          bool(m) and m[-2][1] == ["Sign out", "Shut down", "Restart", "-", "Custom BIOS"], m)
    key("Escape")
    wait(lambda: state()["power"]["menu"] is None, 3)

    # ================================================================ M-43: EN/UA right-click menu, settings link, real shortcut tooltip
    st = state()
    check("M-43: tooltip shows real active XKB switch shortcut (Alt+Shift, not stale Ctrl+Shift)",
          st["layout"]["tooltip"] == "Keyboard layout (Alt+Shift)" and st["layout"]["switch_shortcut"] == "Alt+Shift",
          st["layout"])
    sh("setxkbmap", "-layout", "us,ua", "-option", "grp:win_space_toggle")
    move(*centre(st["parts"]["layout"]))
    time.sleep(0.25)
    st = state()
    check("M-43: tooltip updates live when XKB switch shortcut changes to Super+Space",
          st["layout"]["tooltip"] == "Keyboard layout (Super+Space)", st["layout"])
    sh("setxkbmap", "-layout", "us,ua", "-option", "")
    move(1900, 600)
    move(*centre(st["parts"]["layout"]))
    time.sleep(0.25)
    st = state()
    check("M-43: with no switch shortcut active, tooltip drops stale shortcut text",
          st["layout"]["tooltip"] == "Keyboard layout" and st["layout"]["switch_shortcut"] is None, st["layout"])

    # Right-click menu on EN/UA
    click(st["parts"]["layout"], 3)
    lm = wait(lambda: state()["layout"]["menu"], 4)
    check("M-43: right-click EN/UA opens context menu with layouts and settings shortcuts",
          lm is not None and "Keyboard & switch key…" in lm and "Language settings…" in lm and "Region & format…" in lm, lm)
    key("Down", "Down", "Return")
    check("M-43: clicking second layout in right-click menu switches to UA",
          wait(lambda: state()["layout"]["label"] == "UA" and state()["layout"]["menu"] is None, 4), state()["layout"])

    click(st["parts"]["layout"], 3)
    lm = wait(lambda: state()["layout"]["menu"], 4)
    steps_kb = sum(1 for x in lm[:lm.index("Keyboard & switch key…")] if x != "-") + 1
    for _ in range(steps_kb):
        key("Down")
    key("Return")
    check("M-43: Keyboard & switch key… launches nfua-settings --page keyboard-layouts",
          wait(lambda: "--page keyboard-layouts" in read(W + "/settings-opened"), 4), read(W + "/settings-opened"))

    # LayoutFlyout footer link
    click(st["parts"]["layout"], 1)
    slink = wait(lambda: state()["layout"].get("settings_link"), 4)
    check("M-43: LayoutFlyout shows Language & keyboard settings footer link", bool(slink), state()["layout"])
    if slink:
        click(slink)
        check("M-43: clicking footer link closes flyout and opens keyboard-layouts settings",
              wait(lambda: not state()["layout"]["flyout"]
                   and read(W + "/settings-opened").count("--page keyboard-layouts") == 2, 4),
              (state()["layout"], read(W + "/settings-opened")))

    # ================================================================ M-135: Start menu settings (Start & taskbar right-click)
    st_m135 = state()
    t_rect = st_m135["parts"]["tasks"]
    empty_bar_pt = (t_rect[0] + t_rect[2] // 2, st_m135["rect"][1] + st_m135["rect"][3] // 2)
    click(empty_bar_pt, 3)
    bm = wait(lambda: state().get("menu"), 4)
    check("M-135: taskbar right-click menu includes Start menu settings after Taskbar settings",
          bool(bm) and "Start menu settings" in bm and "Taskbar settings" in bm
          and bm.index("Start menu settings") == bm.index("Taskbar settings") + 1, bm)
    if bm and "Start menu settings" in bm:
        at = bm.index("Start menu settings")
        for _ in range(at + 1 - bm[:at].count("-")):
            key("Down")
        time.sleep(0.2)
        key("Return")
        check("M-135: taskbar menu Start menu settings launches nfua-settings --page start",
              wait(lambda: read(W + "/settings-opened").splitlines().count("--page start") == 1, 4),
              read(W + "/settings-opened"))
        wait(lambda: state().get("menu") is None, 3)

    # Start button right-click (default winx) includes Start menu settings
    c = json.loads(read(cfg_file))
    c.pop("winx", None)
    with open(cfg_file, "w") as f:
        json.dump(c, f)
    time.sleep(0.8)
    click(state()["parts"]["start"], 3)
    wm = wait(lambda: state()["power"]["menu"], 4)
    w_rows = [x if isinstance(x, str) else x[0] for x in (wm or [])]
    check("M-135: Start button right-click menu includes Start menu settings",
          "Start menu settings" in w_rows, w_rows)
    if "Start menu settings" in w_rows:
        at_w = w_rows.index("Start menu settings")
        for _ in range(at_w + 1 - w_rows[:at_w].count("-")):
            key("Down")
        time.sleep(0.2)
        key("Return")
        check("M-135: Start button Start menu settings launches nfua-settings --page start",
              wait(lambda: read(W + "/settings-opened").splitlines().count("--page start") == 2, 4),
              read(W + "/settings-opened"))
        wait(lambda: state()["power"]["menu"] is None, 3)

    # When menu.start_settings is missing/empty, taskbar menu omits Start menu settings cleanly
    c = json.loads(read(cfg_file))
    c.setdefault("menu", {})["start_settings"] = ""
    with open(cfg_file, "w") as f:
        json.dump(c, f)
    time.sleep(0.8)
    st_m135b = state()
    t_rect2 = st_m135b["parts"]["tasks"]
    click((t_rect2[0] + t_rect2[2] // 2, st_m135b["rect"][1] + st_m135b["rect"][3] // 2), 3)
    bm2 = wait(lambda: state().get("menu"), 4)
    check("M-135: empty menu.start_settings omits Start menu settings cleanly",
          bool(bm2) and "Start menu settings" not in bm2, bm2)
    key("Escape")
    wait(lambda: state().get("menu") is None, 3)

finally:
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()

print("\n%d checks, %d failed" % (count, fails), flush=True)
sys.exit(1 if fails else 0)
