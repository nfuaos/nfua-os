#!/usr/bin/env python3
"""Wave C2-2 Stage C2-2B integration tests on the hidden screen (run through tests/hidden.sh; never :0):

  M-113  Classic Centered alignment across horizontal bars + Taskbar style (Classic / Modern) menu
  M-116  All-size Search magnifier (small / normal / large) + nfua_common.assets user override preservation
  M-122  Action Center middle-click Focus Assist toggle, Battery wheel brightness up/down, hover preview
         card middle-click _NET_CLOSE_WINDOW
  M-47   1-click VPN card in Network flyout + VPN shield badge on tray network icon
  M-123  Right-click "Copy local IP" on Network tray icon
  M-110  AGENT_ENV_PREFIXES detection in drives._claude_session()

Last line: "N checks, M failed"."""
import json
import os
import shutil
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


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def write_atom(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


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
    time.sleep(0.9)
    return r.returncode == 0


def shot(name, r):
    path = os.path.join(W, name)
    subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path] + [str(v) for v in r], check=True)
    from PIL import Image
    return Image.open(path).convert("RGBA")


try:
    bindir = os.path.join(W, "c2b-bin")
    nm_dir = os.environ["FAKE_PACTL_DIR"]
    ps_dir = os.path.join(W, "c2b-ps")
    sys_dir = os.path.join(W, "c2b-sys")
    osd_dir = os.path.join(W, "c2b-osd")
    for d in (bindir, ps_dir, sys_dir, osd_dir):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)

    # Stand-in nmcli backed by FAKE_PACTL_DIR/nm-*
    write_atom(os.path.join(nm_dir, "nm-general"), "connected:full:enabled:enabled:missing:enabled\n")
    write_atom(os.path.join(nm_dir, "nm-devices"), "eth0:ethernet:connected:Wired LAN:/org/freedesktop/NetworkManager/Devices/1\n")
    write_atom(os.path.join(nm_dir, "nm-wifi"), "")
    write_atom(os.path.join(nm_dir, "nm-connections"),
               "Wired LAN:802-3-ethernet:uuid-eth-1:yes:activated\n"
               "Home WireGuard:wireguard:uuid-wg-1:yes:activated\n"
               "Office Tunnel:vpn:uuid-vpn-2:no:\n")
    open(os.path.join(nm_dir, "nm-events"), "w").close()

    # Stand-in battery + backlight + OSD
    write_atom(os.path.join(ps_dir, "BAT0", "type"), "Battery\n")
    write_atom(os.path.join(ps_dir, "BAT0", "present"), "1\n")
    write_atom(os.path.join(ps_dir, "BAT0", "status"), "Discharging\n")
    write_atom(os.path.join(ps_dir, "BAT0", "capacity"), "72\n")
    os.makedirs(os.path.join(sys_dir, "class", "backlight", "panel0"), exist_ok=True)
    write_atom(os.path.join(osd_dir, "devices.json"), json.dumps({"devices": [{"id": "panel0"}], "default": "panel0", "level": 60}))

    # Stand-in Action Center hooks script
    fa_state = os.path.join(W, "fa-state.json")
    fa_log = os.path.join(W, "fa-calls.log")
    write_atom(fa_state, json.dumps({"on": False, "until": 0}))
    open(fa_log, "w").close()
    hooks_py = os.path.join(bindir, "fake-ac-hooks")
    write_atom(hooks_py, """#!/usr/bin/env python3
import json, os, sys
st_path, log_path = %r, %r
with open(log_path, "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
with open(st_path) as f:
    d = json.load(f)
if sys.argv[1:] == ["--get", "focus_assist"]:
    print(json.dumps(d))
elif len(sys.argv) == 4 and sys.argv[1:3] == ["--set", "focus_assist"]:
    d["on"] = sys.argv[3] in ("on", "alarms", "+30", "+60")
    with open(st_path, "w") as f:
        json.dump(d, f)
""" % (fa_state, fa_log))
    os.chmod(hooks_py, 0o755)

    net_log = os.path.join(W, "c2b-net.log")
    open(net_log, "w").close()
    cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
    write_atom(cfgfile, json.dumps({
        "style": "classic",
        "size": "normal",
        "items": ["start", "search", "tasks", "tray", "battery", "network", "volume", "clock", "actioncenter", "peek"],
        "search": {"mode": "icon", "command": "true"},
        "actioncenter": {"hooks": hooks_py, "command": "true"},
        "network": {"settings": "", "app": ""},
        "system_icons": {"battery": True, "network": True, "volume": True, "actioncenter": True, "clock": True},
    }))

    env = dict(os.environ)
    env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    env["NFUA_TASKBAR_NET_DRYRUN"] = net_log
    env["NFUA_TASKBAR_LOCAL_IP"] = "192.0.2.42"
    env["NFUA_TASKBAR_POWER_SUPPLY"] = ps_dir
    env["NFUA_TASKBAR_SYSFS"] = sys_dir
    env["NFUA_TASKBAR_OSD"] = os.path.join(HERE, "fakeosd.py")
    env["FAKE_OSD_DIR"] = osd_dir
    os.environ.update(env)

    sh(sys.executable, TASKBAR, "--quit")
    tb_log = open(os.path.join(W, "tb.log"), "w")
    tb = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=tb_log, stderr=subprocess.STDOUT)
    procs.append(tb)

    st = wait(lambda: "start" in (state().get("parts") or {}) and "network" in state()["parts"] and state(), 10)
    check("taskbar started for Stage C2-2B tests", bool(st), st)

    # ---- M-113: Classic defaults to Left; Centered unlocked in Classic; Taskbar style in menu
    check("M-113: fresh classic starts Left (start.x == 0, alignment == left)",
          st["parts"]["start"][0] == 0 and st["settings"]["alignment"] == "left",
          (st["parts"]["start"], st["settings"]))

    # Open bar context menu on peek/free space
    click((1900, st["rect"][1] + st["rect"][3] // 2), 3)
    m = wait(lambda: state().get("menu") and state(), 4)
    labels = m.get("menu", []) if m else []
    sub = m.get("menu_sub", {}) if m else {}
    check("M-113: right-click menu places Taskbar style directly above Icon position",
          "Taskbar style" in labels and "Icon position" in labels
          and labels.index("Taskbar style") == labels.index("Icon position") - 1
          and sub.get("Taskbar style") == ["Classic", "Modern"]
          and sub.get("Icon position") == ["Left", "Centered"]
          and "Centered" not in (m.get("menu_disabled") or []),
          (labels, sub, m and m.get("menu_disabled")))
    key("Escape")
    wait(lambda: not state().get("menu"), 3)

    # Spawn a window so TaskStrip has content, then test Classic Centered on bottom and top bars
    w1 = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), "C2BWin1", "alpha"], env=env)
    procs.append(w1)
    wait(lambda: any("c2bwin1" in b["key"] for b in ((state().get("tasks") or {}).get("buttons") or [])), 8)

    setv("alignment", "center")
    st_c = wait(lambda: state()["parts"]["start"][0] > 400 and state(), 5)
    check("M-113: Classic + Centered centres Start+tasks across bottom bar without w11 class",
          bool(st_c) and st_c["settings"]["style"] == "classic" and st_c["settings"]["alignment"] == "center"
          and st_c["parts"]["start"][0] > 400, st_c and (st_c["parts"]["start"], st_c["settings"]))

    setv("edge", "top")
    st_top = wait(lambda: state()["settings"]["edge"] == "top" and state()["parts"]["start"][0] > 400 and state(), 5)
    check("M-113: Classic + Centered also centres across top bar",
          bool(st_top) and st_top["settings"]["alignment"] == "center", st_top and st_top["settings"])
    setv("edge=bottom", "alignment=left")

    # ---- M-116: Search magnifier on ALL sizes (small / normal / large) + assets override preservation
    for sz in ("small", "normal", "large"):
        setv("size", sz)
        s_st = state().get("search") or {}
        check("M-116: Search magnifier uses unified glyphs.magnifier on size=%s" % sz,
              str(s_st.get("icon_file") or "").startswith("glyphs.magnifier:"), (sz, s_st))
    setv("size", "normal")

    # Check nfua_common.assets user override on Volume slot (taskbar.vol.3)
    user_pack = os.path.join(W, "xdg-data", "nfua", "assets", "user")
    os.makedirs(user_pack, exist_ok=True)
    # Use a tiny valid custom SVG for user icon pack test via env XDG_DATA_HOME?
    # Better: verify directly in a clean subprocess with XDG_DATA_HOME pointed at fake pack!
    r_ov = subprocess.run([sys.executable, "-c", """
import os, sys, tempfile
d = tempfile.mkdtemp(prefix="tb-assets-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(d, "cfg")
os.environ["XDG_DATA_HOME"] = os.path.join(d, "data")
pack = os.path.join(d, "pack")
os.makedirs(pack)
svg = os.path.join(pack, "custom-vol.svg")
with open(svg, "w") as f:
    f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" fill="currentColor"/></svg>')
sys.path.insert(0, %r)
import wire, items
from nfua_common import assets
ufile = assets.user_file()
os.makedirs(os.path.dirname(ufile), exist_ok=True)
import json
with open(ufile, "w") as f:
    json.dump({"format": 1, "slots": {"taskbar.vol.3": {"source": svg}}}, f)
v = items.Volume.__new__(items.Volume)
v.level, v.muted = 90, False
pb, used = v._vol_slot_override(32)
print(pb is not None, used)
""" % ROOT], capture_output=True, text=True, timeout=15)
    check("M-116: nfua_common.assets user override is preserved for Volume slot",
          r_ov.returncode == 0 and r_ov.stdout.strip() == "True custom-vol.svg", (r_ov.stdout, r_ov.stderr))

    # ---- M-122 (#1 & #2): Action Center middle-click Focus Assist + Battery wheel + preview middle-click
    ac_rect = state()["parts"]["actioncenter"]
    click(ac_rect, 2)
    check("M-122: middle-click Action Center toggles Focus Assist ON",
          wait(lambda: json.loads(read(fa_state)).get("on") is True, 4), read(fa_log))
    click(ac_rect, 2)
    check("M-122: second middle-click Action Center toggles Focus Assist OFF",
          wait(lambda: json.loads(read(fa_state)).get("on") is False, 4), read(fa_log))

    bat_rect = state()["parts"]["battery"]
    click(bat_rect, 4)
    check("M-122: scroll UP on Battery triggers nfua-osd brightness up",
          wait(lambda: "brightness up" in read(os.path.join(osd_dir, "osd.log")), 4),
          read(os.path.join(osd_dir, "osd.log")))
    click(bat_rect, 5)
    check("M-122: scroll DOWN on Battery triggers nfua-osd brightness down",
          wait(lambda: "brightness down" in read(os.path.join(osd_dir, "osd.log")), 4),
          read(os.path.join(osd_dir, "osd.log")))

    # Hover preview thumbnail middle-click closes window
    w2 = subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), "C2BClose", "beta"], env=env)
    procs.append(w2)
    btn2 = wait(lambda: next((b for b in ((state().get("tasks") or {}).get("buttons") or []) if "c2bclose" in b["key"]), None), 8)
    check("second test window appeared on taskbar", bool(btn2), btn2)
    if btn2:
        move(*centre(btn2["rect"]))
        hov = wait(lambda: (state().get("tasks") or {}).get("list", {}).get("visible") and state()["tasks"]["list"], 5)
        rows = (hov or {}).get("rows") or []
        check("hover preview thumbnail opened for C2BClose", len(rows) == 1, hov)
        if rows:
            click(rows[0]["rect"], 2)
            check("M-122: middle-click preview card closes window via _NET_CLOSE_WINDOW",
                  wait(lambda: w2.poll() is not None, 5), w2.poll())

    # ---- M-47 (#3) & M-123 (#4): VPN card + tray badge + Copy local IP
    nw = state().get("network") or {}
    check("M-47: NetState reports saved VPN & WireGuard profiles and vpn_active=True",
          nw.get("vpn_active") is True and len(nw.get("vpns") or []) == 2, nw)

    net_rect = state()["parts"]["network"]
    move(1900, 900)
    time.sleep(0.3)
    img_vpn_on = shot("net-vpn-on.png", net_rect)

    click(net_rect, 1)
    fly = wait(lambda: (state().get("network") or {}).get("flyout") or {}, 5)
    cards = (fly or {}).get("vpn_cards") or []
    check("M-47: Network flyout renders VPN cards within 360 logical px width",
          len(cards) == 2 and fly["rect"][2] <= 724 and cards[0]["name"] == "Home WireGuard" and cards[0]["active"],
          (cards, fly, read(os.path.join(W, "tb.log"))[-800:]))
    if len(cards) == 2:
        click(cards[1]["button"], 1)
        check("M-47: 1-click Connect on Office Tunnel triggers vpn-up",
              wait(lambda: "vpn-up uuid-vpn-2\n" in read(net_log), 4), read(net_log))
        click(cards[0]["button"], 1)
        check("M-47: 1-click Disconnect on Home WireGuard triggers vpn-down",
              wait(lambda: "vpn-down uuid-wg-1\n" in read(net_log), 4), read(net_log))
    key("Escape")
    wait(lambda: not ((state().get("network") or {}).get("flyout")), 3)

    # Disconnecting all VPNs removes tray shield badge (pixels differ cleanly)
    write_atom(os.path.join(nm_dir, "nm-connections"),
               "Wired LAN:802-3-ethernet:uuid-eth-1:yes:activated\n"
               "Home WireGuard:wireguard:uuid-wg-1:no:\n"
               "Office Tunnel:vpn:uuid-vpn-2:no:\n")
    write_atom(os.path.join(nm_dir, "nm-events"), "vpn off\n")
    check("M-47: vpn_active clears when VPNs disconnect",
          wait(lambda: (state().get("network") or {}).get("vpn_active") is False, 5))
    move(1900, 900)
    time.sleep(0.3)
    img_vpn_off = shot("net-vpn-off.png", net_rect)
    check("M-47: tray network icon pixels show subtle shield badge when VPN active vs inactive",
          img_vpn_on.tobytes() != img_vpn_off.tobytes())

    # M-123: right-click Network -> Copy local IP
    click(net_rect, 3)
    time.sleep(0.4)
    key("Down", "Return")
    check("M-123: right-click Copy local IP copies 192.0.2.42 cleanly",
          wait(lambda: (state().get("network") or {}).get("copied_ip") == "192.0.2.42", 4),
          state().get("network"))
    clip = subprocess.run([sys.executable, "-c",
                           "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk, Gdk; "
                           "print(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text() or '')"],
                          capture_output=True, text=True, timeout=5)
    check("M-123: X11 clipboard holds 192.0.2.42", clip.stdout.strip() == "192.0.2.42", clip.stdout)

    # P2 #1: implicit modern -> switching to classic with alignment=center stores alignment explicitly
    write_atom(cfgfile, json.dumps({
        "style": "modern",
        "size": "normal",
        "items": ["start", "search", "tasks", "tray", "battery", "network", "volume", "clock", "actioncenter", "peek"],
        "search": {"mode": "icon", "command": "true"},
        "actioncenter": {"hooks": hooks_py, "command": "true"},
        "network": {"settings": "", "app": ""},
        "system_icons": {"battery": True, "network": True, "volume": True, "actioncenter": True, "clock": True},
    }))
    sh(sys.executable, TASKBAR, "--reload")
    wait(lambda: state()["settings"]["style"] == "modern" and state()["settings"]["alignment"] == "center", 5)
    ok_mc = setv("style=classic", "alignment=center")
    st_mc = wait(lambda: state()["settings"]["style"] == "classic" and state(), 5)
    check("P2 #1: implicit modern -> apply_settings(style=classic, alignment=center) keeps centered",
          ok_mc and bool(st_mc) and st_mc["settings"]["alignment"] == "center" and st_mc["parts"]["start"][0] > 400,
          (ok_mc, st_mc and (st_mc["settings"], st_mc["parts"]["start"])))

    # P2 #4: with_vpn_badge handles RGB24 (no-alpha) pixbuf cleanly without black margin
    r_rgb = subprocess.run([sys.executable, "-c", """
import sys; sys.path.insert(0, %r)
import gi; gi.require_version('GdkPixbuf', '2.0'); from gi.repository import GdkPixbuf
import net
pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 32, 32)
pb.fill(0xffffffff)
out = net.with_vpn_badge(pb, False)
px = out.get_pixels(); rs, n = out.get_rowstride(), out.get_n_channels()
print(out.get_has_alpha(), any(px[y * rs + x * n + 3] == 0 for y in range(16) for x in range(16, 32)))
""" % ROOT], capture_output=True, text=True, timeout=10)
    check("P2 #4: with_vpn_badge clears cleanly on RGB24 no-alpha pixbuf",
          r_rgb.returncode == 0 and r_rgb.stdout.strip() == "True True", (r_rgb.stdout, r_rgb.stderr))

    # ---- M-110: automation session gate across drives._automation_session
    for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TEST"):
        r_m = subprocess.run([sys.executable, "-c",
                              "import os, sys; sys.path.insert(0, %r); "
                              "os.environ.clear(); os.environ[%r] = '1'; "
                              "import drives; print(drives._automation_session())" % (ROOT, var)],
                             capture_output=True, text=True, timeout=10)
        check("M-110: drives._automation_session detects %s" % var, r_m.stdout.strip() == "True", (r_m.stdout, r_m.stderr))
    r_none = subprocess.run([sys.executable, "-c",
                             "import os, sys; sys.path.insert(0, %r); "
                             "os.environ.clear(); import drives; print(drives._automation_session())" % ROOT],
                            capture_output=True, text=True, timeout=10)
    check("M-110: drives._automation_session is False when clean", r_none.stdout.strip() == "False", (r_none.stdout, r_none.stderr))

finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
    for p in procs:
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()

print("\n%d checks, %d failed" % (count, fails), flush=True)
sys.exit(1 if fails else 0)
