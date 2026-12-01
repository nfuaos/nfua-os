#!/usr/bin/env python3
"""Golden-picture test: the default look of the bar must not change while options are added.

Runs inside tests/hidden.sh (never :0):   hidden.sh <workdir> python3 tests/golden.py [--make]
Starts a taskbar (from $TB_ROOT, default: this checkout) with a fixed configuration shaped like the
user's live one (Start, the Search launcher, Task View, three pinned apps, two running windows, tray,
network, volume, layout, clock, Action Center, Show desktop) in the dark and the light look, takes a
picture of the whole bar with the pointer away from it, blanks the clock (it shows the time of the
run) and compares the rest pixel for pixel with tests/golden/bar-<look>.png.
--make writes those references instead. Made from the commit before the options work (677c0c8), and
made again on 2026-11-16 when the user chose Windows' sizes as the default (icons, buttons, Start and
the Search / Task View glyphs follow the bar's height; running apps as Windows 10 draws them,
tasks.running_style "windows"; the user's reference:
../notes/shots/windows10-taskbar-reference-40px-200pct.png), and again on 2026-11-16 when
the notification area and the system icons took Windows 10's small-icon sizes (measured on a real
Windows 10 screen, the user's reference screenshot), and again on 2026-11-18 when the NFUA
Start logo came to be drawn square by square (the default 36 px logo, before a soft SVG render, now
2/9/2 whole pixels; nothing else differs), and on 2026-11-20 for the user's Tray-Net network
icon (only its 40 x 38 px box, taken from the official run's own picture: a local --make also
moved the Search glyph's pixels, its look differs outside the official harness), and on 2026-11-20 for
Search's new taskbar glyph (win10search c3f1a35: the library's shared search symbol; only its 30 x 30 px
box at x 155, from the official run's picture the same way), and on 2026-11-20 for the user's hand-built magnifier set
(win10search f00fd1f: only the Search button's box, in every picture), and on 2026-11-27 (Wave B2) for the system
glyphs drawn in code (M-36: ^, network, speaker, bubble; only the notification area's box of each picture) and the
small bar's 28 px pitch, 16 px logo and drawn magnifier (M-38; the small pictures), and on 2026-11-28 for the
user's approved Tray-Net SVG network icon at the harmonised glyph height (only the network icon's 31 x 29 px box
of each picture; everything else was pixel for pixel the same), and on 2026-11-29 (Wave C2-2 M-116) for the
unified 16 px / 1.5 px optical spec across Search magnifier (all sizes) and notification-area glyphs (^, network,
speaker, Action Center bubble; #1a1a1a light ink), and for M-124 (1.0 px logical stroke weight across
code-drawn glyphs). Re-make only for an intended change of the default look.
Last line: "N checks, M failed"."""
import json
import os
import subprocess
import sys
import time

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.environ.get("TB_ROOT") or os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
GOLDEN = os.path.join(HERE, "golden")
MAKE = "--make" in sys.argv
SEARCH_ICON = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "win10search", "icons", "search-taskbar_40.png")
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)


def state():
    out = subprocess.run([sys.executable, TASKBAR, "--status"], capture_output=True, text=True, timeout=15).stdout
    try:
        return json.loads(out)
    except ValueError:
        return {}


def wait(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(0.2)
    return None


def config():
    return {
        # the user's live bar: the Search launcher of the "custom" block, Task View on by default
        "height": 46,      # the references were made at the 46 px bar (the default until the size presets)
        "items": ["start", "search", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"],
        "custom": {"search": {"type": "launcher", "icon": SEARCH_ICON, "icon_size": 20, "padding": 14,
                              "command": "true", "tooltip": "Search (Win+S)"}},
        "start": {"command": "true", "drag_command": ""},
        "taskview": {"command": "true"},
        "tasks": {"pinned": ["goldapp", "goldtwo", "goldthree"]},
        "actioncenter": {"command": "true", "hooks": "/nonexistent/hooks", "settings": "true"},
        "tray": {"shown": [], "order": []},
        "network": {"settings": "true"},
        "menu": {"task_manager": "true", "settings_editor": "true", "taskbar_settings": "true",
                 "datetime_settings": "true", "tray_settings": "true"},
        "power": dict({k: "true" for k in ("shutdown", "restart", "signout")}, others=[
            {"id": i, "name": "Restart to %s" % i, "command": "true", "icon": icon} for i, icon in
            (("windows", "restart_windows"), ("clone", "restart_windows"), ("firmware", "restart_bios"))]),
    }


def setup():
    data = os.path.join(W, "data", "applications")
    os.makedirs(data, exist_ok=True)
    for name, cls, icon in (("goldapp", "Goldapp", "utilities-terminal"), ("goldtwo", "Goldtwo", "accessories-calculator"),
                            ("goldthree", "Goldthree", "accessories-text-editor")):
        with open(os.path.join(data, name + ".desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=true\nIcon=%s\nStartupWMClass=%s\n" % (name, icon, cls))
    os.environ["XDG_DATA_HOME"] = os.path.join(W, "data")
    os.makedirs(os.environ["NFUA_TASKBAR_CONFIG_DIR"], exist_ok=True)
    with open(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json"), "w") as f:
        json.dump(config(), f)


def write_config(over=None):
    cfg = config()
    # the clock is blanked, but its width (time + date) moves the parts left of it: pin both
    # so the pictures do not depend on the time or calendar date of the run
    clk = dict(cfg.get("clock") or {}, time="10:00")
    if not (over and over.get("size") == "small"):
        clk["date"] = "29.11.2026"
    cfg["clock"] = clk
    cfg.update(over or {})
    with open(os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json"), "w") as f:
        json.dump(cfg, f)


def edge_rows_clear(im, name):
    """Nothing of a part reaches the bar's first or last row: each is one colour (the edge line on
    top, the bar's own colour at the bottom: a part laid out too tall would be cut off there)."""
    top = {im.getpixel((x, 0)) for x in range(im.size[0])} - {(255, 0, 255)}          # (the clock is blanked)
    bottom = {im.getpixel((x, im.size[1] - 1)) for x in range(im.size[0])} - {(255, 0, 255)}
    check(name + ": no part touches the bar's top line or bottom row (nothing cut off)",
          len(top) == 1 and len(bottom) == 1, (sorted(top)[:6], sorted(bottom)[:6]))


def one(look, variant=None):
    """variant: None = the default bar (bar-<look>.png); (size, alignment) = the modern style at
    that button size and alignment (bar-modern-<size>-<alignment>-<look>.png)."""
    preset = variant == ("preset",)              # the default bar with the max-fps preset active (its steady glow)
    write_config(None if variant is None or preset else {"style": "modern", "size": variant[0], "alignment": variant[1]})
    name = look if variant is None else "preset %s" % look if preset else "modern %s %s %s" % (variant[0], variant[1], look)
    file = ("bar-%s.png" % look if variant is None else "bar-preset-%s.png" % look if preset
            else "bar-modern-%s-%s-%s.png" % (variant[0], variant[1], look))
    pfile = os.path.join(W, "presets-state.json")
    with open(pfile, "w") as f:
        json.dump({"active": "max-fps"} if preset else {"active": "normal"}, f)
    env = dict(os.environ, NFUA_SHELL_THEME=look, NFUA_PRESETS_STATE=pfile)
    tb = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wins = []
    try:
        if not wait(lambda: state().get("rect")):
            check(name + ": the taskbar starts", False)
            return
        for cls, title in (("Goldapp", "one"), ("Goldtwo", "two")):
            wins.append(subprocess.Popen([sys.executable, os.path.join(HERE, "fakewin.py"), cls, title],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            time.sleep(0.6)                      # Goldtwo opens last: it is the active window
        wait(lambda: sum(1 for b in state()["tasks"]["buttons"] if "running" in b["classes"]) == 2)
        subprocess.run(["/usr/bin/xdotool", "mousemove", "1900", "600"])
        time.sleep(2.0)                          # icons, the network and volume pictures settle
        st = state()
        bar = st["rect"]
        shot = os.path.join(W, "golden-" + file)
        subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), shot] + [str(v) for v in bar], check=True)
        from PIL import Image, ImageDraw
        im = Image.open(shot).convert("RGB")
        c = st["parts"]["clock"]
        ImageDraw.Draw(im).rectangle((c[0] - bar[0], c[1] - bar[1], c[0] - bar[0] + c[2] - 1, c[1] - bar[1] + c[3] - 1),
                                     fill=(255, 0, 255))
        ref = os.path.join(GOLDEN, file)
        if variant is not None and not preset:
            want = {"small": 60, "normal": 96, "large": 120}[variant[0]]
            check(name + ": the bar is %d px high (200 %%)" % want, bar[3] == want, bar)
            edge_rows_clear(im, name)
        if MAKE:
            os.makedirs(GOLDEN, exist_ok=True)
            im.save(ref)
            check(name + ": reference written (%s, parts %s)" % (ref, list(st["parts"])), True)
            return
        if not os.path.exists(ref):
            check(name + ": a reference exists", False, ref)
            return
        old = Image.open(ref).convert("RGB")
        same = old.size == im.size and old.tobytes() == im.tobytes()
        detail = ""
        if not same and old.size == im.size:
            from PIL import ImageChops
            box = ImageChops.difference(old, im).getbbox()
            diff = os.path.join(W, "golden-diff-" + file)
            ImageChops.difference(old, im).point(lambda v: 255 if v else 0).save(diff)
            detail = "differs in %s (picture %s, diff %s)" % (box, shot, diff)
        elif not same:
            detail = "size %s instead of %s" % (im.size, old.size)
        check(name + ": the %s is pixel for pixel today's bar (clock blanked)" % ("default bar" if variant is None else "bar"),
              same, detail)
    finally:
        for w in wins:
            w.terminate()
        subprocess.run([sys.executable, TASKBAR, "--quit"], capture_output=True, timeout=15)
        if not wait(lambda: tb.poll() is not None, 6):
            tb.terminate()
            tb.wait(5)


if __name__ == "__main__":
    setup()
    for look in ("dark", "light"):
        one(look)
    # the modern style at its three button sizes, centred and at the left (2026-11-20: the user's
    # "small buttons are cut off" and "large changes nothing"; Start draws the NFUA 3 x 3 logo)
    for size in ("small", "normal", "large"):
        for align in ("center", "left"):
            for look in ("dark", "light"):
                one(look, (size, align))
    # a performance preset active (the presets wheel's --logo-state preset-max-fps on): its glow
    for look in ("dark", "light"):
        one(look, ("preset",))
    print("\n%d checks, %d failed" % (len(results), results.count(False)), flush=True)
    sys.exit(1 if False in results else 0)
