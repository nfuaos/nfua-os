#!/usr/bin/env python3
"""The panel on the harness's private hidden screen (never :0), 200 %, xfwm4, stand-in sink.

    gui_test.py            behaviour: start on first key, place, fade, hover, slider, mute
                           click, wheel, live follow, media panel and buttons, brightness,
                           position, enabled, one panel for parallel cold starts, no
                           wake-ups while hidden; pictures in ~/.cache/nfua-osd-test/shots
    gui_test.py light      the light look (NFUA_SHELL_THEME=light): colours + pictures
    gui_test.py file       the mode FILE (throwaway): the shown panel changes at once
    gui_test.py compositor with the xfwm4 compositor on: the fade uses the window opacity
    gui_test.py edges      a stand-in taskbar geometry file at each edge (and none): the
                           top-left indicator stays in the work area; pictures per edge
    gui_test.py mpris      a stand-in player on the private bus (tests/fake_player.py): the
                           real MPRIS path, title and buttons
    gui_test.py screens    two RandR monitors on the private hidden screen (needs --screen
                           5760x2160): the panel on the taskbar's monitor (none: the primary)
                           and its fade picture taken from that monitor (audit H-24)"""

import json
import os
import pwd
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
WHAT = sys.argv[1] if len(sys.argv) > 1 else "dark"
if WHAT == "light":
    os.environ["NFUA_SHELL_THEME"] = "light"
import common as c  # noqa: E402
if WHAT == "mpris":
    os.environ.pop("NFUA_OSD_MEDIA_STUB", None)

THEME_FILE = os.path.join(c.WORK, "theme", "theme.json")
if WHAT == "file":
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME_FILE
    os.makedirs(os.path.dirname(THEME_FILE))
    with open(THEME_FILE, "w") as f:
        json.dump({"apps": "light", "shell": "dark"}, f)

from PIL import Image  # noqa: E402
from nfua_common import instance  # noqa: E402
from nfua_common.testing import hidden, mouse  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import wire  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
SHOTS = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "nfua-osd-test", "shots")
os.makedirs(SHOTS, exist_ok=True)
t = Checks("nfua-osd gui " + WHAT)


def st():
    r = instance.ask(wire.SOCK, "STATUS", timeout=3)
    return json.loads(r) if r and r.startswith("{") else {}


def send(line):
    return instance.ask(wire.SOCK, line, timeout=3)


def visible():
    return st().get("visible") is True


def hidden_now():
    return st().get("visible") is False


def root_size():
    out = subprocess.run(["xwininfo", "-root"], capture_output=True, text=True).stdout
    w = int(out.split("Width:")[1].split()[0])
    h = int(out.split("Height:")[1].split()[0])
    return w, h


def shot(name, margin=24):
    """PNG of the panel (plus a margin) -> SHOTS/<name>.png; returns the PIL image."""
    g = st()["geometry"]
    full = os.path.join(c.WORK, "full.png")
    hidden.shot(full)
    im = Image.open(full).convert("RGB")
    box = (max(0, g[0] - margin), max(0, g[1] - margin), g[0] + g[2] + margin, g[1] + g[3] + margin)
    crop = im.crop(box)
    crop.save(os.path.join(SHOTS, "%s.png" % name))
    return im


def pixel(im, x, y):
    return "#%02x%02x%02x" % im.getpixel((x, y))[:3]


def daemons():
    out = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % pid, "rb") as f:
                cmd = f.read().split(b"\0")
            with open("/proc/%s/environ" % pid, "rb") as f:
                env = f.read()
        except OSError:
            continue
        if b"--daemon" in cmd and any(a.endswith(b"run.py") for a in cmd) and \
                ("NFUA_OSD_STUB=" + c.STUB).encode() in env:
            out.append(int(pid))
    return out


def children(pid):
    try:
        with open("/proc/%d/task/%d/children" % (pid, pid)) as f:
            return f.read().split()
    except OSError:
        return []


def wakeups(pid):
    total = 0
    for tid in os.listdir("/proc/%d/task" % pid):
        with open("/proc/%d/task/%s/status" % (pid, tid)) as f:
            for line in f:
                if line.startswith("voluntary_ctxt_switches") or line.startswith("nonvoluntary_ctxt_switches"):
                    total += int(line.split()[1])
    return total, len(os.listdir("/proc/%d/task" % pid))


def away():
    mouse.move(5, root_size()[1] - 5)


BG = {"dark": "#1f1f1f", "light": "#f2f2f2"}
LOOKNAME = "light" if WHAT == "light" else "dark"
away()

if WHAT == "compositor":
    c.run("--set", "timeout=1000")
    c.run("volume", "up")
    t.ok(c.wait(visible, 10), "shown")
    seen = set()
    end = time.time() + 4
    while time.time() < end and visible():
        seen.add(st().get("fade"))
        time.sleep(0.02)
    t.ok(not visible(), "gone after the timeout")
    t.ok("opacity" in seen and "blend" not in seen, "compositor on: faded by window opacity", seen)
    send("QUIT")
    sys.exit(t.finish())

if WHAT == "mpris":
    plog = os.path.join(c.WORK, "player.log")
    fake = subprocess.Popen([sys.executable, os.path.join(c.HERE, "fake_player.py"), plog],
                            stdout=subprocess.PIPE, text=True)
    t.eq(fake.stdout.readline().strip(), "ready", "stand-in player on the private bus")
    try:
        c.sink(40)
        c.run("volume", "up")
        t.ok(c.wait(lambda: st().get("wide") is True, 10), "real MPRIS path: wide panel")
        m = st().get("media") or {}
        t.eq((m.get("name"), m.get("title"), m.get("artist"), m.get("status")),
             ("Test Player", "Bus Song", "Bus Artist", "Playing"), "name, title, artist, status")
        shot("%s-mpris" % LOOKNAME)
        bx0 = 112 + 130 + (580 - 3 * 96 - 2 * 16) // 2
        by = 120 + 280 - 24 - 40
        mouse.click(bx0 + 96 + 16 + 48, by)
        t.ok(c.wait(lambda: open(plog).read().split() == ["PlayPause"], 3), "PlayPause reached the player")
        t.ok(c.wait(lambda: (st().get("media") or {}).get("status") == "Paused", 3),
             "the panel reads back Paused from the player")
        mouse.click(bx0 + 2 * (96 + 16) + 48, by)
        t.ok(c.wait(lambda: open(plog).read().split() == ["PlayPause", "Next"], 3), "Next reached the player")
    finally:
        send("QUIT")
        fake.terminate()
        fake.wait(5)
    sys.exit(t.finish())

if WHAT == "screens":
    # LEFT 1920 x 1080 at 0,0 and RIGHT 3840 x 2160 at 1920,0 (primary) on the 5760 x 2160 hidden
    # screen, set before the panel starts; coloured stand-in windows mark what lies behind the
    # panel's place on each monitor (red: RIGHT's top-left, blue: LEFT's top-left, green: where
    # RIGHT's coordinates would land if they were counted from the wrong monitor)
    W, H = root_size()
    t.eq((W, H), (5760, 2160), "the suite gives this mode a 5760 x 2160 hidden screen")
    for args in (["--setmonitor", "LEFT", "1920/300x1080/170+0+0", "screen"],
                 ["--setmonitor", "*RIGHT", "3840/600x2160/340+1920+0", "none"]):
        subprocess.run(["xrandr"] + args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mons = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True).stdout
    t.ok("*RIGHT 3840/600x2160/340+1920+0" in mons and "LEFT 1920/300x1080/170+0+0" in mons, "two monitors, RIGHT primary", mons)
    painter = subprocess.Popen([sys.executable, "-c", r"""
import sys
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QWidget
a = QApplication(sys.argv[:1])
ws = []
for x, y, col in ((1920 + 40, 40, "#ff0000"), (40, 40, "#0000ff"), (3840 + 40, 40, "#00ff00")):
    w = QWidget()
    w.setWindowFlags(Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint)
    w.setStyleSheet("background: %s" % col)
    w.setGeometry(x, y, 400, 500)
    w.show()
    ws.append(w)
print("ready", flush=True)
a.exec()
"""], env=dict(os.environ, QT_ENABLE_HIGHDPI_SCALING="0", QT_SCREEN_SCALE_FACTORS="", QT_SCALE_FACTOR=""),
        stdout=subprocess.PIPE, text=True)
    t.ok(painter.stdout.readline().strip() == "ready", "stand-in windows shown")
    time.sleep(0.5)
    os.makedirs(os.path.dirname(c.TASKBAR_FILE), exist_ok=True)
    T = 92
    BARS = {None: None,
            "RIGHT": {"monitor": [1920, 0, 3840, 2160], "rect": [1920, 2160 - T, 3840, T], "workarea": [1920, 0, 3840, 2160 - T]},
            "LEFT": {"monitor": [0, 0, 1920, 1080], "rect": [0, 1080 - T, 1920, T], "workarea": [0, 0, 1920, 1080 - T]}}
    WANT = {None: ("RIGHT", (1920 + 112, 120), "#ff0000"), "RIGHT": ("RIGHT", (1920 + 112, 120), "#ff0000"),
            "LEFT": ("LEFT", (112, 120), "#0000ff")}
    c.set_media(None)
    try:
        for where in (None, "RIGHT", "LEFT", "RIGHT"):
            b = BARS[where]
            if b is None:
                if os.path.exists(c.TASKBAR_FILE):
                    os.remove(c.TASKBAR_FILE)
            else:
                with open(c.TASKBAR_FILE + ".tmp", "w") as f:
                    json.dump(dict(b, version=1, pid=os.getpid(), scale=2, edge="bottom", shown_rect=b["rect"],
                                   autohide={"on": False, "shown": True}), f)
                os.replace(c.TASKBAR_FILE + ".tmp", c.TASKBAR_FILE)
            send("HIDE")
            c.wait(hidden_now, 3)
            c.sink(40)
            c.run("volume", "up")
            t.ok(c.wait(visible, 10), "shown (taskbar %s)" % (where or "none"))
            s = st()
            scr, pos, px = WANT[where]
            label = "taskbar on %s" % where if where else "no taskbar file: the primary monitor"
            t.eq((s.get("screen"), tuple(s["geometry"][:2])), (scr, pos), "%s: panel at %s's top-left" % (label, scr))
            t.eq(s.get("backdrop_px"), px, "%s: the fade picture is what lies behind the panel on %s" % (label, scr))
    finally:
        painter.terminate()
        painter.wait(5)
        if os.path.exists(c.TASKBAR_FILE):
            os.remove(c.TASKBAR_FILE)
    send("QUIT")
    sys.exit(t.finish())

if WHAT == "edges":
    from PIL import ImageDraw, ImageFont  # noqa: E402
    W, H = root_size()
    T = 92                                   # the bar at 200 %
    RECT = {"bottom": [0, H - T, W, T], "top": [0, 0, W, T], "left": [0, 0, T, H], "right": [W - T, 0, T, H]}
    WA = {"bottom": [0, 0, W, H - T], "top": [0, T, W, H - T], "left": [T, 0, W - T, H], "right": [0, 0, W - T, H]}
    WANT = {None: (112, 120), "bottom": (112, 120), "top": (112, T + 120), "left": (T + 112, 120), "right": (112, 120)}
    os.makedirs(os.path.dirname(c.TASKBAR_FILE), exist_ok=True)
    sheet = []
    c.set_media(None)
    for edge in (None, "bottom", "top", "left", "right"):
        if edge is None:
            if os.path.exists(c.TASKBAR_FILE):
                os.remove(c.TASKBAR_FILE)
        else:
            tmp = c.TASKBAR_FILE + ".tmp"
            with open(tmp, "w") as f:            # as the taskbar writes it: temp + rename
                json.dump({"version": 1, "pid": os.getpid(), "scale": 2, "monitor": [0, 0, W, H],
                           "edge": edge, "rect": RECT[edge], "shown_rect": RECT[edge],
                           "autohide": {"on": False, "shown": True}, "workarea": WA[edge]}, f)
            os.replace(tmp, c.TASKBAR_FILE)
        send("HIDE")
        c.wait(hidden_now, 3)
        c.sink(40)
        c.run("volume", "up")
        t.ok(c.wait(visible, 10), "shown (%s)" % (edge or "no file"))
        s = st()
        t.eq(tuple(s["geometry"][:2]), WANT[edge],
             "top-left indicator, %s" % ("no file: exactly today's place" if edge is None else "%s bar" % edge))
        t.eq(s.get("taskbar_edge"), edge, "--status names the edge")
        if edge is not None:
            gx, gy, gw, gh = s["geometry"]
            rx, ry, rw, rh = RECT[edge]
            t.ok(gx >= rx + rw or gx + gw <= rx or gy >= ry + rh or gy + gh <= ry,
                 "clear of the %s bar" % edge)
        full = os.path.join(c.WORK, "full.png")
        hidden.shot(full)
        im = Image.open(full).convert("RGB")
        d = ImageDraw.Draw(im)
        if edge:                              # the stand-in bar drawn in (no taskbar runs here)
            x, y, w, h = RECT[edge]
            d.rectangle([x, y, x + w - 1, y + h - 1], fill="#101010", outline="#0078d7", width=4)
        try:
            font = ImageFont.load_default(size=40)
        except TypeError:
            font = ImageFont.load_default()
        label = "taskbar: %s" % (edge or "no file")
        name = "edge-%s" % (edge or "nofile")
        im.resize((W // 4, H // 4)).save(os.path.join(SHOTS, name + ".png"))   # whole screen
        tile = im.crop((0, 0, 720, 560))      # close-up of the top-left corner
        ImageDraw.Draw(tile).text((300, 480), label, fill="#ffffff", font=font)
        sheet.append((name, tile))
    # the file is read on each show: moving the bar between shows moves the next panel
    send("HIDE")
    c.wait(hidden_now, 3)
    c.run("--set", "position=top-right")
    c.run("volume", "up")
    c.wait(visible, 10)
    t.eq(tuple(st()["geometry"][:2]), (W - T - 112 - 130, 120), "top-right: left of a right bar")
    c.run("--set", "position=top-left")
    with open(c.TASKBAR_FILE, "w") as f:
        json.dump({"version": 1, "pid": 999999999, "edge": "top", "workarea": WA["top"]}, f)
    send("HIDE")
    c.wait(hidden_now, 3)
    c.run("volume", "up")
    c.wait(visible, 10)
    t.eq(tuple(st()["geometry"][:2]), (112, 120), "a dead taskbar's left-over file is ignored")
    os.remove(c.TASKBAR_FILE)
    pw, ph = sheet[0][1].size
    out = Image.new("RGB", (pw * len(sheet) + 8 * (len(sheet) - 1), ph), "#808080")
    for i, (_, p) in enumerate(sheet):
        out.paste(p, (i * (pw + 8), 0))
    out.save(os.path.join(SHOTS, "edges-sheet.png"))
    print("info: pictures %s/edge-*.png, edges-sheet.png" % SHOTS)
    send("QUIT")
    sys.exit(t.finish())

# ---------------------------------------------------------------------------- first key
print("== first key starts the panel")
c.set_media(None)
c.sink(37)
rc, out, err = c.run("volume", "up")
t.eq(rc, 0, "volume up with no panel running: exit 0")
t.ok(c.wait(visible, 10), "the panel came up after the first key (started on first use)", err)
s = st()
t.eq((s.get("kind"), s.get("level"), s.get("muted"), c.sink()), ("volume", 38, False, (38, False)),
     "volume 38 shown and set")
t.eq(s.get("scale"), 2.0, "200 %")
t.eq(s.get("geometry"), [112, 120, 130, 280], "classic place and size at 200 %: 56 / 60 in, 65 x 140")
t.eq((s.get("theme"), s.get("theme_which")), ("light" if WHAT == "light" else "dark", "shell"),
     "follows the dark / light mode (shell key)")
t.ok(s.get("watching_volume"), "follows the volume while shown")
im = shot("%s-volume" % LOOKNAME)
g = s["geometry"]
t.eq(pixel(im, g[0] + 6, g[1] + g[3] // 2), BG[LOOKNAME], "background colour of the %s look" % LOOKNAME)
t.eq(pixel(im, g[0] + g[2] // 2, g[1] + 2 * 100), "#0078d7", "accent fill of the slider (low part)")

if WHAT == "file":
    with open(THEME_FILE, "w") as f:
        json.dump({"apps": "dark", "shell": "light"}, f)
    t.ok(c.wait(lambda: st().get("theme") == "light", 3), "theme file -> light: --status says light")
    time.sleep(0.3)
    im = shot("file-light")
    t.eq(pixel(im, g[0] + 6, g[1] + g[3] // 2), BG["light"], "the shown panel turned light at once")
    with open(THEME_FILE, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    t.ok(c.wait(lambda: st().get("theme") == "dark", 3), "and back to dark")
    time.sleep(0.3)
    im = shot("file-dark")
    t.eq(pixel(im, g[0] + 6, g[1] + g[3] // 2), BG["dark"], "the shown panel turned dark again")
    send("QUIT")
    sys.exit(t.finish())

# ---------------------------------------------------------------------------- mute / brightness pictures
c.run("volume", "mute")
t.ok(c.wait(lambda: st().get("muted") is True, 3), "mute key: muted speaker shown")
t.eq(c.sink(), (38, True), "sink muted")
shot("%s-mute" % LOOKNAME)
c.run("brightness", "60")
t.ok(c.wait(lambda: st().get("kind") == "brightness", 3), "brightness 60 shown")
s = st()
t.eq((s.get("level"), s.get("wide"), s.get("geometry")), (60, False, [112, 120, 130, 280]),
     "brightness: compact, 60")
t.ok(not s.get("watching_volume"), "no volume follow for brightness")
shot("%s-brightness" % LOOKNAME)
mouse.click(g[0] + g[2] // 2, g[1] + 240)          # the sun: shows only
time.sleep(0.4)
t.eq(c.sink(), (38, True), "clicking the sun changes nothing")
mouse.click(g[0] + g[2] // 2, g[1] + 2 * 90)
time.sleep(0.4)
t.eq((c.sink(), st().get("level")), ((38, True), 60), "clicking the brightness bar changes nothing")
away()

# ---------------------------------------------------------------------------- media panel
print("== media")
send("HIDE")
c.set_media([c.PLAYER])
c.run("volume", "up")
t.ok(c.wait(lambda: st().get("wide") is True, 3), "a playing player: the wide panel")
s = st()
t.eq(s.get("geometry"), [112, 120, 710, 280], "wide panel: 355 x 140 at 200 %")
t.eq((s["media"] or {}).get("title"), "Night Drive", "title from MPRIS")
t.eq((s.get("level"), s.get("muted")), (40, False), "volume up from muted 38: 40 and unmuted")
shot("%s-media" % LOOKNAME)
# buttons: three 48 x 40 at 100 %, centred in the 290 px part, bottom 12 px in
bx0 = 112 + 130 + (580 - 3 * 96 - 2 * 16) // 2
by = 120 + 280 - 24 - 40
mouse.click(bx0 + 96 + 16 + 48, by)
t.ok(c.wait(lambda: any(a.startswith("PlayPause org.mpris.MediaPlayer2.mpv") for a in c.actions()), 3),
     "play / pause button -> PlayPause on the player")
t.eq((st().get("media") or {}).get("status"), "Paused", "shows paused at once")
mouse.click(bx0 + 2 * (96 + 16) + 48, by)
mouse.click(bx0 + 48, by)
t.ok(c.wait(lambda: [a.split()[0] for a in c.actions()] == ["PlayPause", "Next", "Previous"], 3),
     "next and previous buttons", c.actions())
t.ok(visible(), "still shown while the pointer is on it")
away()
c.run("--set", "show_media=false")
t.ok(c.wait(lambda: st().get("wide") is False, 3), "show_media=false: back to compact at once")
c.run("--set", "show_media=true")
c.set_media(None)

print("== media: disabled buttons")
send("HIDE")
n0 = len(c.actions())
c.set_media([dict(c.PLAYER, status="Paused", can_prev=False, can_next=False, can_play=False)])
c.run("volume", "up")
t.ok(c.wait(lambda: st().get("wide") is True, 3), "a player that allows nothing: the wide panel")
for x in (bx0 + 48, bx0 + 96 + 16 + 48, bx0 + 2 * (96 + 16) + 48):
    mouse.click(x, by)
time.sleep(0.6)
t.eq(c.actions()[n0:], [], "disabled previous / play / next: a click sends nothing to the player")
t.eq((st().get("media") or {}).get("status"), "Paused", "a disabled play button does not flip the shown state")
c.set_media([dict(c.PLAYER, status="Paused", can_prev=False, can_next=True, can_play=False)])
send("HIDE")
c.run("volume", "up")
t.ok(c.wait(lambda: st().get("wide") is True, 3), "shown again (only Next allowed)")
mouse.click(bx0 + 48, by)
mouse.click(bx0 + 2 * (96 + 16) + 48, by)
t.ok(c.wait(lambda: [a.split()[0] for a in c.actions()[n0:]] == ["Next"], 3),
     "only the enabled button acts (Next), the disabled Previous does not", c.actions()[n0:])
away()
send("HIDE")
c.set_media(None)

# ---------------------------------------------------------------------------- fade and hover
print("== fade, hover")
c.run("--set", "timeout=1000")
send("HIDE")
c.run("volume", "down")
t.ok(c.wait(visible, 3), "shown")
saw = {"blend": False, "alpha": False}
end = time.time() + 4
while time.time() < end:
    s = st()
    if s.get("fade") == "blend":
        saw["blend"] = True
    if 0 < s.get("alpha", 1) < 1:
        saw["alpha"] = True
    if s.get("visible") is False:
        break
    time.sleep(0.02)
t.ok(not visible(), "gone after the timeout")
t.ok(saw["blend"] and saw["alpha"], "faded out by blending (no compositor)", saw)
t.ok(not st().get("watching_volume"), "volume follow stopped when hidden")
pid = st().get("pid")
time.sleep(0.3)
t.eq(children(pid), [], "no child process while hidden")
c.run("volume", "down")
t.ok(c.wait(visible, 3), "shown again")
g = st()["geometry"]
mouse.move(g[0] + 20, g[1] + 20)
time.sleep(2.0)
t.ok(visible() and st().get("hovered"), "stays while the pointer is on it (2 s > 1 s timeout)")
away()
t.ok(c.wait(hidden_now, 3), "goes after the pointer left")

# ---------------------------------------------------------------------------- slider, glyph, wheel
print("== slider, mute click, wheel")
c.run("--set", "timeout=5000")
c.sink(50)
c.run("volume", "up")
t.ok(c.wait(visible, 3), "shown at 52")
g = st()["geometry"]
cx = g[0] + g[2] // 2
top, bottom = g[1] + 2 * 46, g[1] + 2 * 102
mouse.drag((cx, bottom - 10), (cx, top - 6), steps=12)
t.ok(c.wait(lambda: c.sink() == (100, False), 3), "drag to the top: 100", c.sink())
mouse.click(cx, (top + bottom) // 2)
t.ok(c.wait(lambda: c.sink() == (50, False), 3), "click in the middle of the slider: 50", c.sink())
t.eq(st().get("level"), 50, "the panel shows 50")
mouse.click(cx, g[1] + 240)
t.ok(c.wait(lambda: c.sink() == (50, True), 3), "click the speaker: muted")
t.ok(c.wait(lambda: st().get("muted") is True, 2), "muted speaker shown")
mouse.click(cx, g[1] + 240)
t.ok(c.wait(lambda: c.sink() == (50, False), 3), "click again: unmuted")
mouse.scroll(1, cx, g[1] + 150)
t.ok(c.wait(lambda: c.sink() == (52, False), 3), "wheel up: one step", c.sink())
mouse.scroll(-2, cx, g[1] + 150)
t.ok(c.wait(lambda: c.sink() == (48, False), 3), "wheel down twice: 48", c.sink())
away()

# ---------------------------------------------------------------------------- live follow + P2-14 + P1-3
print("== follows changes made elsewhere while shown")
subprocess.run([os.environ["NFUA_OSD_WPCTL"], "set-volume", "@DEFAULT_AUDIO_SINK@", "0.70"])
t.ok(c.wait(lambda: st().get("level") == 70, 3), "a mixer change while shown: the panel shows 70")
# P2-14: stream sink-input events must NOT trigger wpctl get-volume reads
before_si = len(c.calls())
with open(os.path.join(c.STUB, "events"), "a") as evf:
    evf.write("Event 'change' on sink-input #77\n")
time.sleep(0.15)
t.eq([l for l in c.calls()[before_si:] if "get-volume" in l], [],
     "P2-14: sink-input subscribe noise triggers 0 wpctl reads")

# P1-3: burst of 15 KEY up requests via socket coalesces into minimal wpctl updates
c.sink(20)
before_burst = len(c.calls())
import install as _inst  # noqa: E402
_inst._compile_cli_binary()
cli_bin = os.path.join(c.ROOT, "build", "nfua-osd")
for _ in range(15):
    t.eq(subprocess.run([cli_bin, "volume", "up"], env=os.environ, capture_output=True).returncode, 0,
         "C binary KEY up exit 0")
t.ok(c.wait(lambda: c.sink() == (50, False), 3), "P1-3: 15 coalesced presses reach 50", c.sink())
t.ok(c.wait(lambda: st().get("level") == 50, 3), "P1-3: OSD reflects final level 50")
burst_sets = [l for l in c.calls()[before_burst:] if "set-volume" in l]
t.ok(len(burst_sets) <= 3, "P1-3: 15 rapid presses coalesced to <= 3 set-volume calls (%d)" % len(burst_sets),
     burst_sets)

send("HIDE")
shows = st().get("shows")
subprocess.run([os.environ["NFUA_OSD_WPCTL"], "set-volume", "@DEFAULT_AUDIO_SINK@", "0.30"])
time.sleep(0.6)
t.ok(not visible() and st().get("shows") == shows, "a change made elsewhere does not show the panel")

# ---------------------------------------------------------------------------- position, enabled
print("== settings")
c.run("--set", "position=top-right")
c.run("volume", "up")
t.ok(c.wait(visible, 3), "shown")
w, h = root_size()
t.eq(st().get("geometry"), [w - 112 - 130, 120, 130, 280], "top-right of the work area")
c.run("--set", "position=bottom-left")
t.eq(st().get("geometry"), [112, h - 120 - 280, 130, 280], "bottom-left, moved while shown")
c.run("--set", "position=top-left")
c.run("--set", "enabled=false")
t.ok(not visible(), "enabled=false hides it")
before = c.sink()
shows = st().get("shows")
c.run("volume", "up")
time.sleep(0.4)
t.eq((c.sink()[0], visible(), st().get("shows")), (before[0] + 2, False, shows),
     "enabled=false: the key still changes the volume, nothing shown")
c.run("--set", "enabled=true")

# ---------------------------------------------------------------------------- text panel
print("== text panel")
home = os.path.expanduser("~")
t.ok(home != pwd.getpwuid(os.getuid()).pw_dir, "private HOME for the icon fixtures", home)
icon_dir = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"),
                        "icons", "hicolor", "48x48", "apps")
os.makedirs(icon_dir, exist_ok=True)
Image.new("RGB", (48, 48), (255, 0, 0)).save(os.path.join(icon_dir, "osdtest-red.png"))
green = os.path.join(c.WORK, "green.png")
Image.new("RGB", (64, 64), (0, 200, 0)).save(green)
TXT = {"dark": "#ffffff", "light": "#000000"}[LOOKNAME]
DIM = {"dark": "#a6a6a6", "light": "#575757"}[LOOKNAME]
c.run("--set", "timeout=5000")
send("HIDE")
t0 = time.time()
rc = c.run("text", "Game Mode on", "--sub", "1 app frozen · 2 lowered · game on CPUs 0–7",
           "--icon", "osdtest-red")[0]
took = time.time() - t0
t.eq(rc, 0, "text with the panel running: exit 0")
t.ok(took < 0.6, "returns quickly (%.0f ms incl. python start)" % (took * 1000))
t.ok(c.wait(lambda: st().get("kind") == "text", 3), "text panel shown")
s = st()
t.eq(s.get("geometry"), [112, 120, 710, 144], "with --sub: 355 x 72 at 200 %, top-left")
tx = s.get("text") or {}
t.eq((tx.get("title"), tx.get("icon_loaded")), ("Game Mode on", True), "title + theme icon loaded")
t.ok(not s.get("watching_volume"), "no volume follow for text")
im = shot("%s-text" % LOOKNAME)
t.eq(pixel(im, 112 + 64, 120 + 72), "#ff0000", "icon (theme name) drawn at the left, centred")
t.eq(pixel(im, 112 + 700, 120 + 10), BG[LOOKNAME], "panel background")
title_px = {pixel(im, x, y) for x in range(112 + 120, 112 + 400) for y in range(120 + 28, 120 + 72)}
sub_px = {pixel(im, x, y) for x in range(112 + 120, 112 + 500) for y in range(120 + 78, 120 + 114)}
t.ok(TXT in title_px, "title line in the text colour")
t.ok(DIM in sub_px and TXT not in sub_px, "second line in the dim colour")

print("== replace while showing")
shows = s.get("shows")
c.run("text", "Second message", "--icon", green)
t.ok(c.wait(lambda: (st().get("text") or {}).get("title") == "Second message", 3), "replaced")
s = st()
t.eq((s.get("geometry"), s.get("shows")), ([112, 120, 710, 104], shows + 1),
     "no --sub: 355 x 52, same place, one more show")
t.eq(len(daemons()), 1, "still one panel process")
im = shot("%s-text-nosub" % LOOKNAME)
t.eq(pixel(im, 112 + 64, 120 + 52), "#00c800", "icon from an absolute PNG path")

print("== long text clipped")
long = "Game Mode on with a very long title " * 4
c.run("text", long, "--sub", "and an even longer second line " * 6, "--icon", "")
t.ok(c.wait(lambda: (st().get("text") or {}).get("title", "").startswith("Game Mode on with"), 3),
     "long text shown")
s = st()
t.eq((s.get("geometry"), (s.get("text") or {}).get("icon_loaded")), ([112, 120, 710, 144], False),
     "width stays 355; no icon")
im = shot("%s-text-long" % LOOKNAME)
edge = {pixel(im, x, y) for x in range(112 + 710 - 31, 112 + 709) for y in range(121, 120 + 143)}
t.eq(edge, {BG[LOOKNAME]}, "nothing drawn in the 16 px right margin (cut with an ellipsis)")
left = {pixel(im, x, y) for x in range(112 + 32, 112 + 60) for y in range(120 + 28, 120 + 72)}
t.ok(TXT in left, "no icon: the title starts at the left margin")
c.run("text", "Missing icon", "--icon", "osdtest-does-not-exist")
t.ok(c.wait(lambda: (st().get("text") or {}).get("title") == "Missing icon", 3), "missing icon: shown")
t.eq((st().get("text") or {}).get("icon_loaded"), False, "missing icon: none drawn")

print("== text and the other panels, --ms")
c.run("volume", "up")
t.ok(c.wait(lambda: st().get("kind") == "volume", 3), "a volume key replaces the text")
t.ok(c.wait(lambda: (st().get("visible"), st().get("geometry"), st().get("text")) ==
           (True, [112, 120, 130, 280], None), 3), "compact volume panel again", st())
c.run("text", "Back to text")
t.ok(c.wait(lambda: st().get("kind") == "text", 3), "text replaces the volume panel")
t.ok(not st().get("watching_volume"), "volume follow stopped")
send("HIDE")
c.run("text", "Short", "--ms", "500")
t.ok(c.wait(visible, 3), "--ms 500 shown")
t.eq((st().get("text") or {}).get("ms"), 500, "ms carried")
t.ok(c.wait(hidden_now, 2.0), "--ms 500: gone within 2 s although timeout=5000")
c.run("--set", "enabled=false")
t.eq(c.run("text", "Off")[0], 1, "enabled=false: exit 1, not shown")
t.ok(not visible(), "nothing shown")
c.run("--set", "enabled=true")
send("QUIT")
t.ok(c.wait(lambda: not daemons(), 5), "quit for the cold start")
t0 = time.time()
rc = c.run("text", "Cold start", "--sub", "panel started by text")[0]
t.ok(rc == 0 and time.time() - t0 < 0.6, "cold start: exit 0 at once")
t.ok(c.wait(lambda: (st().get("text") or {}).get("title") == "Cold start", 10), "cold start shows the text")
send("HIDE")

# ---------------------------------------------------------------------------- idle
print("== idle")
send("HIDE")
pid = st().get("pid")
time.sleep(0.5)
a, threads = wakeups(pid)
time.sleep(5)
b, threads2 = wakeups(pid)
t.eq(b - a, 0, "no wake-up in 5 s while hidden (all threads)", "threads %d" % threads2)
t.eq(children(pid), [], "no child process while hidden")
with open("/proc/%d/status" % pid) as f:
    rss = [int(l.split()[1]) for l in f if l.startswith("VmRSS")][0]
t.ok(rss < 120000, "memory %d MB (< 120 MB)" % (rss // 1024))
print("info: resident memory %d MB, %d threads" % (rss // 1024, threads2))

# ---------------------------------------------------------------------------- one panel for a burst of cold starts
print("== cold-start burst")
send("QUIT")
t.ok(c.wait(lambda: not daemons(), 5), "quit")
c.sink(10)
procs = [subprocess.Popen(c.RUN + ["volume", "up"]) for _ in range(6)]
rcs = [p.wait(20) for p in procs]
t.eq(set(rcs), {0}, "six presses at once with no panel: all exit 0")
t.ok(c.wait(visible, 10), "a panel is up")
time.sleep(1.5)
t.eq(len(daemons()), 1, "exactly one panel process", daemons())
t.eq(c.sink(), (22, False), "six steps from 10: 22")
t.eq(st().get("level"), 22, "it shows the last level")

t.ok(all(l.split()[0] in ("wpctl", "pactl") for l in c.calls()), "only the stand-ins were called")
send("QUIT")
c.wait(lambda: not daemons(), 5)
sys.exit(t.finish())
