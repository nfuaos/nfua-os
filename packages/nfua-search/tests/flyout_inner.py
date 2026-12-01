#!/usr/bin/env python3
"""Runs inside tests/hidden.sh: the search flyout on a private screen against a sandbox searchd.
Real key presses (nfua_common.testing.keys) and clicks (xdotool mouse, private display only); everything it "opens" is a
dry run (printed, never started).

    tests/hidden.sh <sandbox> python3 tests/flyout_inner.py [shots dir]
"""
import json
import os
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check
import pwd
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common import testing              # noqa: E402
from nfua_common.testing import keys              # real keys, private screen only (nfua_hidden)

check = Check()
SB = os.environ["SEARCH_TEST_SANDBOX"]
HOME = os.environ["HOME"]
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
assert os.environ.get("DISPLAY") not in (None, ":0", ":0.0"), "refusing to run on the real display"
assert os.environ.get("NFUA_SEARCH_DRYRUN") == "1"
PY = sys.executable
HIDDEN_SHOT = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "bin", "hidden-shot")   # the real user's tool


def run(*argv, timeout=20):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def searchd(*args):
    return run(PY, os.path.join(W, "searchd.py"), *args).stdout


def stats():
    out = run(PY, os.path.join(W, "run.py"), "--stats").stdout.strip()
    return json.loads(out[3:]) if out.startswith("OK ") else {}


def fly(*args):
    return run(PY, os.path.join(W, "run.py"), *args).stdout.strip()


def key(*names):
    for n in names:
        keys.press(n)
    time.sleep(0.25)


def typ(text, settle=0.45):
    keys.type_text(text)
    time.sleep(settle)


def click(x, y, button=1):
    st = stats()
    gx, gy, _w, _h = st["geometry"]
    k = st["scale"]
    subprocess.run(["xdotool", "mousemove", str(int((gx + x) * k)), str(int((gy + y) * k))], check=True)
    time.sleep(0.15)
    subprocess.run(["xdotool", "click", str(button)], check=True)
    time.sleep(0.4)


def hit(st, kind, val=None):
    for k, v, x, y, w, h in st["hits"]:
        if k == kind and (val is None or v == val):
            return x + w // 2, y + h // 2
    return None


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        subprocess.run([PY, HIDDEN_SHOT, os.path.join(SHOTS, name + ".png"),
                        os.environ["DISPLAY"]], capture_output=True)


def grab(name):
    """A screenshot of the private screen as a QImage (also saved with the shots when asked)."""
    from PyQt6.QtGui import QImage
    f = os.path.join(SHOTS or os.environ["XDG_RUNTIME_DIR"], name + ".png")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    subprocess.run([PY, HIDDEN_SHOT, f, os.environ["DISPLAY"]], capture_output=True)
    return QImage(f)


def colours_in(img, x0, y0, x1, y1, step=3):
    return {img.pixel(x, y) & 0xffffff for x in range(x0, x1, step) for y in range(y0, y1, step)}


def theme_mode():
    """The shell-wide dark/light switch: the flyout follows "shell", live; the settings window "apps"."""
    check.section("dark / light mode")
    sys.path.insert(0, W)
    import flyout as F
    import settings as S
    from nfua_common import theme
    lt = F.LOOKS["light"]
    bad = [(t, b, round(theme.contrast(lt[t], lt[b]), 2)) for t, bgs in
           (("text", ("bg", "pane", "hover", "sel", "pane_hover", "pane_sel", "tile", "tile_hover")),
            ("dim", ("bg", "pane", "hover", "sel", "pane_hover")), ("faint", ("bg", "pane", "hover", "sel", "pane_hover")),
            ("accent_text", ("accent",)), ("box_text", ("box",)), ("box_hint", ("box",)), ("box_glyph", ("box",)),
            ("menu_text", ("menu", "menu_sel")))
           for b in bgs if theme.contrast(lt[t], lt[b]) < 4.5]
    check(not bad, "flyout, light: text contrast >= 4.5 on every background it is drawn on", bad)
    sl = S.LOOKS["light"]
    bad = [(t, b, round(theme.contrast(sl[t], sl[b]), 2)) for t, b in
           (("text", "window"), ("dim", "window"), ("text", "field"), ("text", "button"), ("text", "button_hover"),
            ("accent_text", "accent"), ("accent_text", "accent_hover"), ("list_sel_text", "list_sel"),
            ("text", "tooltip")) if theme.contrast(sl[t], sl[b]) < 4.5]
    check(not bad, "settings window, light: text contrast >= 4.5", bad)
    check(F.LOOKS["dark"]["bg"] == "#1f1f1f" and S.LOOKS["dark"]["window"] == "#202020",
          "dark is the look it always had", "")

    # live: a flyout that reads the FILE (not the harness's pinned dark) is open with a query
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
    from nfua_common import paths as _paths       # the library's shell theme file (nfua/shell, or its old folder)
    tfile = _paths.shell_file("theme.json")
    os.makedirs(os.path.dirname(tfile), exist_ok=True)
    if os.path.exists(tfile):
        os.unlink(tfile)
    env = dict(os.environ, NFUA_SHELL_THEME="", WIN10SHELL_THEME="")
    ft = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], env=env)
    try:
        check(wait(lambda: stats().get("geometry") is not None, 15), "flyout up again (theme file, no pin)")
        fly("--show")
        time.sleep(0.6)
        typ("beach", 1.2)
        st = stats()
        check(st.get("theme") == "dark", "no theme file: dark", st.get("theme"))
        gx, gy, gw, gh = st["geometry"]
        k = st["scale"]
        empty = (int((gx + 200) * k), int((gy + gh - 120) * k))         # the list's empty lower part
        img = grab("11-dark")
        dark_bg = img.pixel(*empty) & 0xffffff
        with open(tfile + ".tmp", "w") as f:
            json.dump({"apps": "light", "shell": "light"}, f)
        os.replace(tfile + ".tmp", tfile)
        check(wait(lambda: stats().get("theme") == "light", 5), "the open flyout turns light at once (theme.json changed)",
              stats().get("theme"))
        time.sleep(0.4)
        st2 = stats()
        check(st2.get("visible", True) and st2.get("selected_name") == st.get("selected_name"),
              "... and keeps its state (open, same query, same selection)", (st2.get("selected_name"), st.get("selected_name")))
        img = grab("11-light")
        light_bg = img.pixel(*empty) & 0xffffff
        check(dark_bg == 0x1f1f1f and light_bg == 0xf2f2f2, "the list background: #1f1f1f dark, #f2f2f2 light",
              (hex(dark_bg), hex(light_bg)))
        full = colours_in(img, int(gx * k), int(gy * k), int((gx + gw) * k), int((gy + gh) * k), 4)
        check(len(full) > 8, "the light flyout is not one flat colour (text, icons, panes)", len(full))
        with open(tfile + ".tmp", "w") as f:
            json.dump({"apps": "light", "shell": "dark"}, f)
        os.replace(tfile + ".tmp", tfile)
        check(wait(lambda: stats().get("theme") == "dark", 5), "back to dark when \"shell\" is dark again (\"apps\" does not count)")
        key("Escape")
    finally:
        fly("--quit")
        if not wait(lambda: ft.poll() is not None, 10):
            ft.kill()
        if os.path.exists(tfile):
            os.unlink(tfile)

    # the settings window follows "apps": light look and the shared light marks
    out = os.path.join(SHOTS or os.environ["XDG_RUNTIME_DIR"], "settings-light.png")
    r = subprocess.run([PY, os.path.join(W, "settings.py"), "--shot", out], capture_output=True, text=True, timeout=40,
                       env=dict(os.environ, NFUA_SHELL_THEME="light", WIN10SHELL_THEME="light"))
    from PyQt6.QtGui import QImage
    img = QImage(out) if r.returncode == 0 else None
    if img is not None and not img.isNull():
        px = colours_in(img, 0, 0, img.width(), img.height(), 5)
        top = img.pixel(img.width() // 2, 4) & 0xffffff
        check(((top >> 16) + (top >> 8 & 255) + (top & 255)) / 3 > 200 and len(px) > 8,
              "settings window, light: light background, not one flat colour", (hex(top), len(px)))
    else:
        check(False, "settings window, light: it draws", r.stderr[-300:])
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.environ["HOME"], ".cache")
    mks = [os.path.join(cache, *sub, "marks") for sub in (("nfua", "common"), ("win10common",))]   # library 0.2: nfua/common
    ticks = [f for mk in mks for f in (os.listdir(mk) if os.path.isdir(mk) else []) if "0067c0" in f]   # the light accent
    check(ticks, "the shared marks are drawn in the light accent (library 0.1.21)", ticks)


def clear():
    key("ctrl+a", "BackSpace")


def wait(fn, timeout=6):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def clipboard():
    code = ("import os,sys\nfrom PyQt6.QtGui import QGuiApplication\napp=QGuiApplication([])\n"
            "sys.stdout.write(app.clipboard().text())\nsys.stdout.flush()\nos._exit(0)\n")
    return run(PY, "-c", code).stdout


GEO = os.path.join(SB, "taskbar-geometry.json")   # a stand-in of the taskbar's file (absent = no taskbar)


def bar_edges():
    """The flyout next to a taskbar on each screen edge (notes/taskbar-geometry.md), from a stand-in
    file; then the file removed again = the old place at the bottom left."""
    from test_place import bar
    check.section("taskbar on each edge (stand-in geometry file)")
    for edge in ("bottom", "top", "left", "right"):
        tmp = GEO + ".tmp"
        with open(tmp, "w") as f:
            json.dump(bar(edge), f)
        os.replace(tmp, GEO)                             # the taskbar writes it the same way
        fly("--show")
        check(wait(lambda: stats().get("visible")), "%s bar: opened" % edge)
        st = stats()
        x, y, w, h = st["geometry"]
        want = {"bottom": (52, 1034 - h), "top": (52, 46), "left": (62, 46), "right": (1858 - w, 46)}[edge]
        check((x, y) == want and st.get("bar_edge") == edge, "%s bar: at the Search button %s" % (edge, want),
              (x, y, st.get("bar_edge")))
        check(st.get("box_top") == (edge == "top"), "%s bar: the search box at the %s" % (edge, "top" if edge == "top" else "bottom"),
              st.get("box_top"))
        if edge == "top":                                # typing still works with the box up there
            clear()
            typ("beach sun", 1.0)
            check(wait(lambda: stats()["selected_name"] in ("beach sunrise.png", "beach sunset.png"), 6),
                  "top bar: typing in the box at the top finds the file", stats()["selected_name"])
        shot("12-bar-%s" % edge)
        key("Escape")
        check(wait(lambda: not stats()["visible"]), "%s bar: Esc closes it" % edge)
    os.unlink(GEO)
    fly("--show")
    check(wait(lambda: stats().get("visible")), "no file: opened")
    st = stats()
    check(st["geometry"][0] == 0 and st["geometry"][1] + st["geometry"][3] == 2160 / st["scale"]
          and st.get("bar_edge") is None and st.get("box_top") is False,
          "no file (no taskbar): the old place at the bottom left, box at the bottom", st["geometry"])
    key("Escape")
    check(wait(lambda: not stats()["visible"]), "... and Esc closes it")


def main():
    os.environ["NFUA_TASKBAR_GEOMETRY_FILE"] = GEO   # inherited by the flyout; never the real file
    keys.layouts("us,ua")                       # the session's layouts: "іефке руку" is "start here" on the UA layer
    with open(os.path.join(SB, "cfg", "config.json"), "w") as f:
        json.dump({"locations": ["~", SB + "/drives/*"], "pause": {"fullscreen": False, "cpu_percent": 0},
                   "nightly": ""}, f)
    # stand-ins for the start menu and the taskbar in the throwaway HOME: the flyout only looks at
    # whether they exist and at their pin lists; in a dry run their commands are printed, not run
    menu_cfg = os.path.join(HOME, ".config", "nfua", "startmenu", "config.json")   # the apps' new names (wave 2a)
    for path, text in ((os.path.join(HOME, "Claude", ".nosearch"), ""),
                       (os.path.join(HOME, "Claude", "nfua-startmenu", "nfua-startmenu.py"), "# stand-in\n"),
                       (os.path.join(HOME, ".local", "bin", "nfua-taskbar"), "#!/bin/sh\n"),
                       (menu_cfg, json.dumps({"pinned": ["google-chrome.desktop"], "hidden": []})),
                       (os.path.join(HOME, ".config", "nfua", "taskbar", "config.json"),
                        json.dumps({"tasks": {"pinned": ["code"]}}))):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    import pwd
    import shutil
    real_apps = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "share", "applications")
    from catalog import app_name          # new launcher name first (nfua-programs), else the old one
    for f in ("win10programs.desktop", "win10devmgr.desktop", "win10taskbar-mixer.desktop"):        # read-only copies of real launchers
        for name in (app_name(f) + ".desktop", f):
            if os.path.exists(os.path.join(real_apps, name)):
                shutil.copy(os.path.join(real_apps, name), os.path.join(SB, "share", "applications"))
                break
    sd = subprocess.Popen([PY, os.path.join(W, "searchd.py")])
    assert wait(lambda: "pid" in searchd("ping"), 15), "searchd did not start"
    assert wait(lambda: '"state": "idle"' in searchd("status"), 120), "index not built"
    import client
    client.call("opened", key="app:code.desktop", name="Visual Studio Code", q="")
    client.call("opened", key="file:" + os.path.join(HOME, "Documents", "meeting-notes.md"), name="meeting-notes.md", q="meet")
    # the flyout's stdout is kept: in dry run every start it would make is a "RUN [...]" line there
    fly_out = os.path.join(SB, "flyout-stdout.txt")
    fd = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], stdout=open(fly_out, "w"),
                          env=dict(os.environ, NFUA_APPS_DIR=os.path.join(HOME, "Claude")))
    check(wait(lambda: fly("--stats").startswith("OK"), 20), "the flyout daemon starts hidden")
    time.sleep(1.5)
    check(not stats()["visible"], "... and stays hidden until asked")

    check.section("open / empty state")
    fly()
    check(wait(lambda: stats()["visible"]), "Win+S (toggle) opens it")
    st = stats()
    check(st["show_ms"] is not None and st["show_ms"] < 150, "painted %.0f ms after the request" % (st["show_ms"] or -1))
    check(wait(lambda: stats()["home"].get("apps") and stats()["home"].get("recent")), "top apps and recent files are listed",
          st["home"])
    st = stats()
    check(st["geometry"][0] == 0 and st["geometry"][1] + st["geometry"][3] == 2160 / st["scale"], "sits at the bottom left",
          st["geometry"])
    check("Indexing complete" in st["status"], "index status line: %s" % st["status"])
    check(st["selected_name"] == "Visual Studio Code", "the first top app is selected", st["selected_name"])
    shot("01-empty")
    key("Down")
    check(stats()["selected_name"] == "meeting-notes.md", "Down moves into the recent list", stats()["selected_name"])
    key("Return")
    st = stats()
    check(not st["visible"] and st["launched"][-1][0] == "xdg-open" and st["launched"][-1][1].endswith("meeting-notes.md"),
          "Enter opens the selected recent file and closes the flyout", st["launched"][-1:])

    check.section("typing")
    fly("--show")
    typ("rep")
    st = stats()
    check(st["text"] == "rep" and st["rows"] > 5, "results appear while typing", st["rows"])
    check(st["items"][0]["name"] == "Best match" and st["items"][1]["kind"] == "best", "Best match on top")
    first = st["selected_name"]
    shot("02-rep")
    key("Down", "Down")
    st = stats()
    second = st["selected_name"]
    check(second != first, "Down moves the selection", (first, second))
    key("Up", "Up")
    check(stats()["selected_name"] == first, "Up moves it back")
    key("Down")
    name = stats()["selected_name"]
    key("Return")
    st = stats()
    check(not st["visible"] and st["launched"][-1][-1].endswith(name), "Enter opens the selected result", st["launched"][-1:])
    fly()
    time.sleep(0.4)
    st = stats()
    check(st["visible"] and st["text"] == "rep", "reopened: the last text is still there (selected)")
    typ("vsc")
    st = stats()
    check(st["text"] == "vsc" and st["selected_name"] == "Visual Studio Code", "typing replaces it; an app is the best match",
          (st["text"], st["selected_name"]))
    check(st["actions"][:3] == ["open", "admin", "location"] and "jump:0" in st["actions"],
          "app actions: Open, Run as administrator, Open file location, jump list", st["actions"])
    shot("03-app")
    key("Right")
    check(stats()["pane_focus"], "Right moves into the preview pane's actions")
    key("Down")
    check(stats()["act_sel"] == 1, "Down moves along the actions")
    shot("04-actions")
    key("Return")
    st = stats()
    adm = st["launched"][-1]
    check(os.path.basename(adm[0]) == "pkexec" and adm[1:3] == ["--disable-internal-agent", "/usr/bin/env"]
          and "/usr/bin/true" in adm and any(a.startswith("DISPLAY=") for a in adm) and "sudo" not in adm,
          "Run as administrator starts it through polkit (pkexec, the display passed on; no sudo -n)", adm)
    fly()
    time.sleep(0.4)
    key("Right", "Left")
    check(not stats()["pane_focus"], "Left returns to the list")
    key("ctrl+shift+Return")
    check(os.path.basename(stats()["launched"][-1][0]) == "pkexec", "Ctrl+Shift+Enter = run as administrator")

    check.section("pin to Start / taskbar")
    fly()
    time.sleep(0.4)
    st = stats()
    check(st["selected_name"] == "Visual Studio Code" and st["actions"][:5] == ["open", "admin", "location", "startpin", "unpin"],
          "an app has Pin to Start before the taskbar pin", st["actions"])
    check(st["action_labels"][3:5] == ["Pin to Start", "Unpin from taskbar"], "labels follow both pin lists",
          st["action_labels"][3:5])
    click(*hit(st, "act", 3))
    st = stats()
    cmd = st["launched"][-1]
    check(st["visible"], "Pin to Start leaves the flyout open")
    check(cmd[1].endswith("nfua-startmenu/nfua-startmenu.py") and cmd[2] == "--pin" and cmd[3].endswith("/code.desktop"),
          "... and asks the start menu to pin the launcher", cmd)
    with open(menu_cfg, "w") as f:                     # what the menu does next: it saves its list
        json.dump({"pinned": ["google-chrome.desktop", "code.desktop"], "hidden": []}, f)
    check(wait(lambda: stats()["action_labels"][3] == "Unpin from Start", 4), "the row turns into Unpin from Start",
          stats()["action_labels"][3])
    shot("04b-pinned")
    st = stats()
    check(st["actions"][3] == "startunpin", "action id follows", st["actions"][3])
    click(*hit(st, "act", 3))
    cmd = stats()["launched"][-1]
    check(cmd[2] == "--unpin" and cmd[3].endswith("/code.desktop"), "Unpin from Start asks the menu to unpin it", cmd)
    with open(menu_cfg, "w") as f:
        json.dump({"pinned": ["google-chrome.desktop"], "hidden": []}, f)
    check(wait(lambda: stats()["action_labels"][3] == "Pin to Start", 4), "... and the row is Pin to Start again")
    clear()
    typ("chrome")
    st = stats()
    check(st["selected_name"] == "Google Chrome" and st["action_labels"][3:5] == ["Unpin from Start", "Pin to taskbar"],
          "another app shows its own pin state", (st["selected_name"], st["action_labels"]))
    clear()
    typ("displ")
    st = stats()
    check(st["selected_name"] == "Display" and not [a for a in st["actions"] if "pin" in a],
          "settings pages have no pin rows", st["actions"])
    key("Escape")
    check(not stats()["visible"], "Esc closes")

    check.section("files")
    fly()
    time.sleep(0.4)
    typ("beach sun", 0.9)
    st = stats()
    check(st["selected_name"] in ("beach sunrise.png", "beach sunset.png"), "a picture is found", st["selected_name"])
    check(st["actions"] == ["open", "location", "copy"], "file actions: Open, Open file location, Copy path", st["actions"])
    time.sleep(0.8)
    shot("05-picture")
    key("ctrl+c")
    time.sleep(0.3)
    check(clipboard().endswith(stats()["selected_name"]) and clipboard().startswith(HOME), "Ctrl+C copies the path",
          clipboard())
    check(stats()["visible"], "... and leaves the flyout open")
    key("ctrl+Return")
    st = stats()
    check(not st["visible"] and st["launched"][-1][0] == "gdbus" and "ShowItems" in " ".join(st["launched"][-1]) and
          "beach%20sun" in " ".join(st["launched"][-1]), "Ctrl+Enter opens the file's location", st["launched"][-1:])
    fly()
    time.sleep(0.4)
    typ("zebrafinch", 0.9)
    st = stats()
    check(st["selected_name"] == "Annual Report 2024 (final).txt", "a word inside a document finds it", st["selected_name"])
    shot("06-content")
    clear()
    typ("іефке руку")                      # "start here" typed on the Ukrainian layer
    check(stats()["selected_name"] == "start here.txt", "wrong keyboard layout (іефке руку, Ukrainian layer)", stats()["selected_name"])
    clear()
    typ("summer trip")
    st = stats()
    check(st["selected_name"] == "Summer Trip", "a folder is found")
    key("Return")
    check(stats()["launched"][-1][-1].endswith("Summer Trip"), "... and opens in the file manager", stats()["launched"][-1:])

    check.section("tabs")
    fly()
    time.sleep(0.4)
    typ("a")
    key("Tab")
    check(stats()["tab"] == "apps", "Tab goes to the next category")
    st = stats()
    check(all(i["type"] == "app" for i in st["items"] if i["type"]), "Apps tab lists only apps")
    key("Tab")
    st = stats()
    check(st["tab"] == "documents" and st["rows"] > 3, "Tab again: Documents")
    shot("07-documents")
    key("shift+Tab", "shift+Tab")
    check(stats()["tab"] == "all", "Shift+Tab goes back")
    key("shift+Tab")
    check(stats()["tab"] == "web", "... and wraps around")
    key("Return")
    st = stats()
    check(st["launched"][-1][-1].startswith("https://www.google.com/search?q=a"), "Web tab: Enter searches the web",
          st["launched"][-1:])
    fly()
    time.sleep(0.4)
    check(stats()["tab"] == "all", "a new open starts on All again")

    check.section("answers")
    typ("brightness")
    check(stats()["selected_name"] == "Display", "'brightness' -> the Display settings page", stats()["selected_name"])
    shot("08a-settings-page")
    clear()
    typ("appwiz.cpl")
    # the Programs app's launcher is "Uninstall a program" since its rename (nfua-programs.desktop): either is right
    check(stats()["selected_name"] in ("Programs and Features", "Uninstall a program"),
          "'appwiz.cpl' -> Programs and Features or Uninstall a program",
          stats()["selected_name"])
    shot("08c-control-panel")
    clear()
    mixer_paths = [os.path.join(SB, "share", "applications", n)
                   for n in ("win10taskbar-mixer.desktop", app_name("win10taskbar-mixer") + ".desktop")]
    if any(os.path.isfile(p) and "X-NFUA-Search=true" in open(p, encoding="utf-8", errors="replace").read()
           for p in mixer_paths):
        typ("sndvol")
        check(stats()["selected_name"] == "Volume Mixer", "'sndvol' -> Volume Mixer", stats()["selected_name"])
        shot("08d-volume-mixer")
        clear()
    typ("12*(3+4)")
    st = stats()
    check(st["selected_name"] == "= 84", "a sum is answered", st["selected_name"])
    shot("08-calc")
    key("Return")
    time.sleep(0.3)
    check(clipboard() == "84", "Enter copies the result", clipboard())
    fly()
    time.sleep(0.4)
    typ("2^10")
    st = stats()
    check(st["selected_name"] == "= 1,024", "the answer in the Region's number format (tests: en_US)",
          st["selected_name"])
    check(st["action_labels"][:2] == ["Copy result", "Open in Calculator"], "a second action opens the Calculator",
          st["action_labels"])
    shot("08b-calc-actions")
    click(*hit(st, "act", 1))
    time.sleep(0.4)
    check(stats()["launched"][-1][-2:] == ["--expr", "2^10"] and stats()["launched"][-1][0].endswith(("/nfua-calc", "/win10calc")),
          "... with the expression (the Calculator's --expr)", stats()["launched"][-1:])
    fly()
    time.sleep(0.4)
    typ("2^10")
    key("Return")
    time.sleep(0.3)
    check(clipboard() == "1024", "... and Enter copies the plain number", clipboard())
    fly()
    time.sleep(0.4)
    typ("240w to kw")
    check(stats()["selected_name"] == "= 0.24 kW", "unit converter shows = 0.24 kW", stats()["selected_name"])
    key("Return")
    time.sleep(0.3)
    check(clipboard() == "0.24 kW", "... Enter copies the converted answer", clipboard())
    fly()
    time.sleep(0.4)
    typ("0xff")
    check(stats()["selected_name"] == "= 255", "hex literal shows = 255", stats()["selected_name"])
    key("Return")
    time.sleep(0.3)
    check(clipboard() == "255", "... Enter copies 255", clipboard())
    fly()
    time.sleep(0.4)
    typ("resolution")
    check(stats()["selected_name"] == "Display settings", "a settings page by a Windows word")
    key("Return")
    check(stats()["launched"][-1] == ["xfce4-display-settings"], "... opens its dialog", stats()["launched"][-1:])

    check.section("mouse")
    fly()
    time.sleep(0.4)
    typ("annual")
    st = stats()
    rows = [h for h in st["hits"] if h[0] == "row"]
    target = rows[2]
    names = [i["name"] for i in st["items"] if i["kind"] in ("best", "item")]
    click(target[2] + 60, target[3] + target[5] // 2)
    st2 = stats()
    check(not st2["visible"] and st2["launched"][-1][-1].endswith(names[2]), "a click on a row opens it",
          (names[2], st2["launched"][-1:]))
    fly()
    time.sleep(0.6)
    st = stats()
    names = [i["name"] for i in st["items"] if i["kind"] in ("best", "item")]     # the click changed the ranking
    chev = [h for h in st["hits"] if h[0] == "chev"][3]
    click(chev[2] + chev[4] // 2, chev[3] + chev[5] // 2)
    st2 = stats()
    check(st2["visible"] and st2["selected_name"] == names[3], "a click on > previews without opening",
          (names[3], st2["selected_name"]))
    x, y = hit(st2, "act", 2)
    click(x, y)
    check(clipboard().endswith(names[3]) and not stats()["visible"], "a click on 'Copy path' copies it", clipboard())
    fly()
    time.sleep(0.4)
    st = stats()
    x, y = hit(st, "tab", 4)
    click(x, y)
    check(stats()["tab"] == "pictures", "a click on a tab switches the category")
    st = stats()
    click(st["geometry"][2] + 200, -200)
    check(not stats()["visible"], "a click outside closes it")
    fly()
    time.sleep(0.4)
    st = stats()
    rows = [h for h in st["hits"] if h[0] == "row"]
    click(rows[1][2] + 60, rows[1][3] + 10, button=3)
    time.sleep(0.3)
    shot("09-context-menu")
    key("Escape")
    time.sleep(0.2)
    key("Escape")

    check.section("open / close")
    fly()
    time.sleep(0.4)
    key("Escape")
    check(not stats()["visible"], "Esc closes")
    fly()
    time.sleep(0.5)
    fly()
    time.sleep(0.5)
    check(not stats()["visible"], "Win+S while open closes")
    fly("--query", "beach")
    check(wait(lambda: stats()["visible"] and stats()["text"] == "beach" and stats()["rows"] > 2),
          "--query opens with the text typed in")
    clear()
    client_c = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua-search-client")
    r = run("cc", "-O2", "-o", client_c, os.path.join(W, "client.c"))
    if r.returncode == 0:
        key("Escape")
        t0 = time.perf_counter()
        run(client_c)
        dt = (time.perf_counter() - t0) * 1000
        check(wait(lambda: stats()["visible"]), "the C client opens it (%.1f ms)" % dt)
        run(client_c)
        check(wait(lambda: not stats()["visible"]), "... and closes it")
    fly("--show")
    time.sleep(0.4)
    # a long typing run for the latency numbers
    for word in ("report", "annual", "budget", "holiday", "music"):
        clear()
        typ(word, 0.3)
    st = stats()
    lat = st["latency_ms"]
    print("   key -> results painted: n=%d median %.1f ms, p95 %.1f ms, max %.1f ms" % (
        lat["n"], lat["median"], lat["p95"], lat["max"]))
    check(lat["n"] > 40 and lat["p95"] < 50, "results painted within 50 ms of a key press (95 %% of %d keys)" % lat["n"], lat)
    with open(os.path.join(SB, "flyout-latency.json"), "w") as f:
        json.dump({"latency_ms": lat, "show_ms": st["show_ms"]}, f)

    check.section("searchd away")
    searchd("quit")
    sd.wait(15)
    clear()
    typ("vsc", 1.0)
    st = stats()
    check(st["selected_name"] == "Visual Studio Code", "without searchd apps are still found", st["selected_name"])
    check("not running" in st["note"], "... and the flyout says the service is not running", st["note"])
    shot("10-offline")
    key("Return")
    check(stats()["launched"][-1][0] == "/usr/bin/true", "... and they still open")
    sd2 = subprocess.Popen([PY, os.path.join(W, "searchd.py")])
    wait(lambda: "pid" in searchd("ping"), 15)
    wait(lambda: '"state": "idle"' in searchd("status"), 60)
    fly("--show")
    time.sleep(0.5)
    clear()
    time.sleep(2.2)
    typ("beach sun", 1.0)
    check(wait(lambda: stats()["selected_name"] in ("beach sunrise.png", "beach sunset.png"), 8),
          "searchd back: file results return by themselves", stats()["selected_name"])
    key("Escape")
    check(wait(lambda: not stats()["visible"]), "Esc closes it")
    bar_edges()

    check.section("settings window")
    out = os.path.join(SHOTS or os.environ["XDG_RUNTIME_DIR"], "settings.png")
    r = run(PY, os.path.join(W, "settings.py"), "--shot", out, timeout=40)
    check(r.returncode == 0 and os.path.getsize(out) > 20000, "the settings window opens and draws", r.stderr[-300:])

    check.section("command socket (nfua_common instance)")
    import stat as _stat
    sock = os.path.join(os.environ.get("NFUA_SEARCH_RUNTIME_DIR") or os.environ["XDG_RUNTIME_DIR"],
                        "nfua-search-flyout-%d.sock" % os.getuid())
    check(os.path.exists(sock) and _stat.S_IMODE(os.stat(sock).st_mode) == 0o600, "the socket is private (0600)",
          oct(_stat.S_IMODE(os.stat(sock).st_mode)) if os.path.exists(sock) else "missing")
    t0 = time.time()
    r2 = subprocess.run([PY, os.path.join(W, "run.py"), "--daemon"], capture_output=True, timeout=20)
    check(r2.returncode == 0 and time.time() - t0 < 5 and fd.poll() is None,
          "a second --daemon start ends at once and the first keeps running", (r2.returncode, fd.poll()))
    check(fly("--stats").startswith("OK {"), "STATS still answers after that")

    check.section("nothing opens on stop (a restart of the service and the flyout)")
    def runs():
        with open(fly_out, encoding="utf-8", errors="replace") as f:
            return [ln for ln in f if ln.startswith("RUN ")]
    check(any("/usr/bin/true" in ln for ln in runs()), "the stand-in opener records starts (the Return above)")
    fly("--show")
    time.sleep(0.5)
    clear()
    time.sleep(2.2)
    typ("beach sun", 1.0)
    check(wait(lambda: stats()["selected_name"] in ("beach sunrise.png", "beach sunset.png"), 8),
          "the flyout is open with a file result selected", stats()["selected_name"])
    n0, l0 = len(runs()), len(stats()["launched"])
    searchd("quit")                                # what `systemctl --user restart nfua-search` does first
    sd2.wait(15)
    time.sleep(1.5)
    check(len(stats()["launched"]) == l0 and len(runs()) == n0,
          "searchd stopping under the open flyout opens nothing", runs()[n0:])
    check(stats()["visible"], "... and the flyout is still open")
    out = fly("--quit")                            # then install.py / nfua_common.restart: QUIT
    check(out == "OK", "QUIT is answered before the flyout goes", out)
    check(wait(lambda: fd.poll() is not None, 10) and fd.returncode == 0, "the flyout daemon quits cleanly", fd.returncode)
    time.sleep(0.5)
    check(len(runs()) == n0, "QUIT with a result selected opens nothing", runs()[n0:])
    # SIGTERM (systemctl stop of the flyout unit) with a result selected
    fly_out2 = os.path.join(SB, "flyout-stdout-2.txt")
    fd3 = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], stdout=open(fly_out2, "w"))
    check(wait(lambda: fly("--stats").startswith("OK"), 20), "a second flyout starts")
    fly("--show")
    time.sleep(0.5)
    typ("vsc", 1.0)
    check(wait(lambda: stats()["selected_name"] == "Visual Studio Code", 8), "... open, an app selected",
          stats()["selected_name"])
    fd3.terminate()
    check(wait(lambda: fd3.poll() is not None, 10), "SIGTERM ends it", fd3.poll())
    time.sleep(0.5)
    with open(fly_out2, encoding="utf-8", errors="replace") as f:
        r3 = [ln for ln in f if ln.startswith("RUN ")]
    check(not r3, "SIGTERM with a result selected opens nothing", r3)
    # no flyout running: `--query TEXT` (Start menu "See more results", Action Center, voice) starts one
    # that opens with the text typed in (Wave B1 G9: the cold start used to drop the text and open empty)
    check.section("cold start with --query")
    fd4 = subprocess.Popen([PY, os.path.join(W, "run.py"), "--query", "beach", "sun"], stdout=subprocess.DEVNULL)
    check(wait(lambda: stats().get("visible") and stats().get("text") == "beach sun", 20),
          "a cold start by --query opens the new flyout with the text typed in", stats().get("text"))
    check(fly("--quit") == "OK" and wait(lambda: fd4.poll() is not None, 10), "... and it quits", fd4.poll())
    theme_mode()
    return check.done()


if __name__ == "__main__":
    testing.qt_exit(main())
