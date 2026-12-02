#!/usr/bin/env python3
"""End-to-end test: a real desktop driven with real mouse and keyboard input on the private
display that tests/hidden.sh sets up.   Run:  tests/all.sh [workdir] [section...]

Never :0, never the real ~/Desktop: HOME is the work dir, the desktop runs with
NFUA_DESKTOP_FENCE (it refuses file operations outside the work dir), the Explorer and the
programs that would open files are fakes that only write down what they were asked.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

DISPLAY = os.environ.get("DISPLAY")
assert DISPLAY not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HOME = os.environ["HOME"]
assert HOME == os.path.join(W, "home") and os.environ.get("NFUA_DESKTOP_FENCE") == W, "not inside hidden.sh"
REAL_HOME = os.environ["REAL_HOME"]
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
DESKTOP = os.path.join(ROOT, "desktop.py")
DESK = os.path.join(HOME, "Desktop")
XDO = "/usr/bin/xdotool"
# the keys of `--get / --set` (deskhooks.KEYS); --status lists them under "settings"
LOOK_KEYS = ("wallpaper.mode", "wallpaper.style", "wallpaper.slideshow.folder", "wallpaper.slideshow.interval_min",
             "wallpaper.slideshow.shuffle", "wallpaper.image", "wallpaper.color", "wallpaper_hue_shift",
             "icon_size", "label.font",
             "label.size_pt", "label.smooth", "label.shadow", "label.lines", "label.line_height",
             "label.letter_spacing", "margin", "middle_click")            # mouse only; keys go through nfua_common.testing.keys
# The shell's one key sender (XTest; `xdotool key` is forbidden and presses Alt with every
# function key on Xvfb).  It refuses :0, any display but $W10_HIDDEN_DISPLAY, and a non-Xvfb server.
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
from nfua_common.testing import keys as KEYS      # noqa: E402
SECTIONS = ["basics", "select", "keys", "rename", "open", "delete", "menu", "clipboard", "move", "dropin",
            "rightdrag", "external", "dragout", "live", "wallpaper", "settings", "icons", "showdesktop", "sizes", "layouts",
            "storm", "explorerapi", "altf4", "lifecycle", "theme", "taskbar", "menupos"]
ONLY = [a for a in sys.argv[1:] if a in SECTIONS] or SECTIONS
results, procs = [], []


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw).stdout.strip()


def spawn(*argv, **kw):
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    procs.append(p)
    return p


def st():
    out = ""
    for _ in range(8):
        out = sh(sys.executable, DESKTOP, "--status")
        try:
            d = json.loads(out)
            if d.get("running"):
                return d
        except ValueError:
            pass
        time.sleep(0.3)
    raise RuntimeError("no status from the desktop: %r" % out)


def up():
    """A desktop answers with its status (since the move onto nfua_common `--status` prints
    JSON and exits 0 also when none runs: "running" tells)."""
    try:
        return bool(json.loads(cmd("--status")).get("running"))
    except ValueError:
        return False


def cmd(*args):
    return sh(sys.executable, DESKTOP, *args)


def wait(cond, timeout=6.0, step=0.1):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail != "" and not ok else ""),
          flush=True)
    if not ok:
        shot("fail-%d" % len(results))
    return bool(ok)


def shot(name):
    sh(sys.executable, os.path.join(HERE, "shot.py"), os.path.join(W, name + ".png"))


def item(name, s=None):
    return next((i for i in (s or st())["items"] if i["id"] == name), None)


def names(s=None):
    return [i["id"] for i in (s or st())["items"]]


def xy(name):
    i = item(name)
    return (i["x"], i["y"])


def cell_xy(col, row, s=None):
    """Screen pixel in the middle of the icon place of a cell."""
    s = s or st()
    g = s["grid"]
    sc = s["scale"]
    return (int((g["area"][0] + (col + 0.5) * g["cell"][0]) * sc),
            int((g["area"][1] + row * g["cell"][1] + 3.5 + s["icon_size"] / 2) * sc))


def move(x, y):
    sh(XDO, "mousemove", str(int(x)), str(int(y)))


def click(p, button=1, mods=None, pause=0.25):
    move(*p)
    time.sleep(0.08)
    for m in mods or []:
        KEYS.hold(m)
    sh(XDO, "click", str(button))
    for m in mods or []:
        KEYS.release(m)
    time.sleep(pause)


def dclick(p):
    move(*p)
    time.sleep(0.08)
    sh(XDO, "click", "--repeat", "2", "--delay", "60", "1")
    time.sleep(0.4)


def drag(a, b, mods=None, steps=12, hold=0.0, release=True, button="1"):
    (x1, y1), (x2, y2) = a, b
    move(x1, y1)
    time.sleep(0.12)
    sh(XDO, "mousedown", button)
    time.sleep(0.05)
    for i in range(1, steps + 1):
        move(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        time.sleep(0.03)
    move(x2 + 3, y2 + 2)
    time.sleep(0.06)
    move(x2, y2)
    time.sleep(0.1 + hold)
    for m in mods or []:
        KEYS.hold(m)
    if mods:
        time.sleep(0.15)                    # the drag source sees the key at its next move
        move(x2 + 1, y2)
        time.sleep(0.15)
        move(x2, y2)
        time.sleep(0.1)
    if release:
        sh(XDO, "mouseup", button)
        if mods:
            time.sleep(0.3)                 # as a hand does: the key is let go after the button
        for m in mods or []:                # (the drop target asks for the keys when the drop arrives)
            KEYS.release(m)
        time.sleep(0.4)


def key(*keys):
    for k in keys:
        KEYS.press(k)
    time.sleep(0.2)


def typ(text):
    KEYS.type_text(text)
    time.sleep(0.2)


def empty_spot(s=None, left=False):
    """A screen pixel on the empty desktop (middle of a free cell far from the icons);
    left=True: in the left half of the grid's free columns (a menu opens rightwards there)."""
    s = s or st()
    used = {(round(i["cell"][0]), round(i["cell"][1])) for i in s["items"]}
    cols = range(s["grid"]["cols"] - 3, 2, -1)
    if left:
        cols = range(s["grid"]["cols"] // 2, 2, -1)
    for col in cols:
        for row in range(2, s["grid"]["rows"] - 2):
            if all((c, r) not in used for c in (col - 1, col, col + 1) for r in (row - 1, row, row + 1)):
                return cell_xy(col, row, s)
    return cell_xy(s["grid"]["cols"] - 2, 1, s)


def focus_desktop():
    click(empty_spot())


def menu_entry(text, level=-1, timeout=3.0):
    def find():
        ms = st()["menus"]
        if not ms:
            return None
        for m in (ms if level is None else [ms[level]]):
            for e in m["entries"]:
                if e["text"] == text:
                    return e
        return None
    return wait(find, timeout)


def menu_texts():
    ms = wait(lambda: st()["menus"], 3)
    return [e["text"] for e in ms[-1]["entries"]] if ms else []


def menu_click(text, level=-1):
    e = menu_entry(text, level)
    if e is None:
        return False
    r = e["rect"]
    click((r[0] + r[2] // 2, r[1] + r[3] // 2))
    return True


def close_menus():
    for _ in range(4):
        if not st()["menus"]:
            return
        key("Escape")


def dialog(title=None, timeout=4.0):
    def find():
        for d in st()["dialogs"]:
            if title is None or d["title"] == title:
                return d
        return None
    return wait(find, timeout)


def press_button(text, title=None):
    d = dialog(title)
    if d is None:
        return False
    b = next((b for b in d["buttons"] if b["text"].replace("&", "") == text), None)
    if b is None:
        return False
    r = b["rect"]
    click((r[0] + r[2] // 2, r[1] + r[3] // 2))
    return True


def write(name, text="x", folder=DESK):
    with open(os.path.join(folder, name), "w") as f:
        f.write(text)


def exists(name):
    return os.path.lexists(os.path.join(DESK, name))


def trash_names():
    d = os.path.join(HOME, ".local/share/Trash/files")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def pixel(x, y, w=1, h=1):
    """Colours on the private screen: (r, g, b) of one pixel."""
    out = os.path.join(W, "px.png")
    sh(sys.executable, os.path.join(HERE, "shot.py"), out, str(x), str(y), str(max(w, 1)), str(max(h, 1)))
    from PIL import Image
    im = Image.open(out).convert("RGB")
    return im.getpixel((0, 0)) if (w, h) == (1, 1) else im


# ------------------------------------------------------------------ fakes
class FakeExplorer(threading.Thread):
    """Stands in for the running Explorer: writes down what it is asked to open."""

    def __init__(self):
        super().__init__(daemon=True)
        self.path = os.environ["NFUA_EXPLORER_SERVER"]
        self.asked = []
        if os.path.exists(self.path):
            os.unlink(self.path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(8)

    def run(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            try:
                line = c.recv(4096).decode("utf-8", "replace").strip()
                self.asked.append(line)
                c.sendall(b"OK\n")
            finally:
                c.close()


def fake_bin():
    """xdg-open and `gio launch` only write down what they were asked (gio's other commands,
    like `gio trash`, are the real ones: they work inside the private HOME)."""
    b = os.path.join(W, "bin")
    os.makedirs(b, exist_ok=True)
    with open(os.path.join(b, "xdg-open"), "w") as f:
        f.write('#!/bin/sh\necho "xdg-open $*" >> "%s/opened.log"\n' % W)
    with open(os.path.join(b, "gio"), "w") as f:
        f.write('#!/bin/sh\nif [ "$1" = launch ]; then echo "gio $*" >> "%s/opened.log"; exit 0; fi\n'
                'exec /usr/bin/gio "$@"\n' % W)
    with open(os.path.join(b, "xfce4-display-settings"), "w") as f:
        f.write('#!/bin/sh\necho "display-settings" >> "%s/opened.log"\n' % W)
    with open(os.path.join(b, "w10d-test-notepad"), "w") as f:
        f.write('#!/bin/sh\necho "notepad $*" >> "%s/opened.log"\n' % W)
    # Settings (found through nfua_common.apps by its new or old name) and NVIDIA's program:
    # stand-ins first on PATH, so the real ones never start
    for n, word in (("nfua-settings", "settings-path"), ("win10settings", "settings-path"),
                    ("nvidia-settings", "nvidia-settings")):
        with open(os.path.join(b, n), "w") as f:
            f.write('#!/bin/sh\necho "%s $*" >> "%s/opened.log"\n' % (word, W))
    for n in ("xdg-open", "gio", "xfce4-display-settings", "w10d-test-notepad", "nfua-settings", "win10settings",
              "nvidia-settings"):
        os.chmod(os.path.join(b, n), 0o755)
    os.environ["PATH"] = b + ":" + os.environ["PATH"]
    text_handler(b)


def text_handler(b):
    """A program for text files in the private HOME, as win10notepad.desktop is on the real PC:
    without one the Explorer's code asks "How do you want to open this file?" (as Windows does)
    instead of opening.  Registered the standard way: a desktop entry, its mimeinfo.cache
    (update-desktop-database) and the default in mimeapps.list."""
    apps = os.path.join(HOME, ".local", "share", "applications")
    assert apps.startswith(W + "/"), apps
    os.makedirs(apps, exist_ok=True)
    mimes = ("text/plain", "text/markdown", "text/x-markdown")
    with open(os.path.join(apps, "w10d-test-notepad.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Test Notepad\nExec=%s %%f\n"
                "Icon=accessories-text-editor\nMimeType=%s;\n" % (os.path.join(b, "w10d-test-notepad"), ";".join(mimes)))
    subprocess.run(["update-desktop-database", apps], capture_output=True)
    cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"))
    assert cfg.startswith(W + "/"), cfg
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "mimeapps.list"), "w") as f:
        f.write("[Default Applications]\n" + "".join("%s=w10d-test-notepad.desktop\n" % m for m in mimes))


def opened():
    try:
        with open(os.path.join(W, "opened.log")) as f:
            return f.read().splitlines()
    except OSError:
        return []


# ------------------------------------------------------------------ the sandbox desktop
def populate():
    os.makedirs(DESK, exist_ok=True)
    for n in os.listdir(DESK):
        p = os.path.join(DESK, n)
        assert p.startswith(W + "/")
        shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
    for d in ("Folder A", "Home Assistant", "DesktopConcepts"):
        os.mkdir(os.path.join(DESK, d))
    for n in ("alpha.txt", "beta.txt", "gamma.txt", "TOP_100_ACTIVE_TRADERS.txt", "New Text Document.txt",
              "ArgonScript (2).ahk", "notes.md"):
        write(n, "text of " + n)
    write(".dotfile", "hidden")
    write("hidden-by-list.txt", "x")
    write(".hidden", "hidden-by-list.txt\n")
    write("inner.txt", "inside", os.path.join(DESK, "Folder A"))
    os.symlink("/usr/share", os.path.join(DESK, "share link"))
    write("calc.desktop", "[Desktop Entry]\nType=Application\nName=Calculator\nComment=Adds numbers\n"
          "Exec=true %F\nIcon=accessories-calculator\n")
    os.chmod(os.path.join(DESK, "calc.desktop"), 0o755)
    write("trash.desktop", "[Desktop Entry]\nType=Link\nName=Trash\nURL=trash:/\nOnlyShowIn=KDE;\n")
    write("My PC.desktop", "[Desktop Entry]\nType=Application\nName=This PC\n"
          'Exec=/usr/bin/python3 /home/x/Claude/nfua-explorer/run.py "This PC"\nIcon=computer\n')
    write("site.desktop", "[Desktop Entry]\nType=Link\nName=Example Site\nURL=https://example.com/\nIcon=text-html\n")
    os.chmod(os.path.join(DESK, "site.desktop"), 0o755)
    from PIL import Image
    Image.new("RGB", (640, 360), (200, 60, 30)).save(os.path.join(DESK, "pic.png"))
    im = Image.new("RGB", (400, 300), (0, 0, 255))
    for x in range(200):
        for y in range(150):
            im.putpixel((x, y), (255, 0, 0))
    im.save(os.path.join(W, "wall.png"))


def start_desktop():
    p = spawn(sys.executable, DESKTOP)
    ok = wait(up, 12)
    assert ok, "desktop did not start: " + open(os.path.join(W, "desktop.log")).read()[-2000:]
    wait(lambda: len(st()["items"]) >= 3, 5)
    return p


def real_desktop_snapshot():
    """Names in the real ~/Desktop, the folder's own change time (it moves when anything is added,
    removed or renamed there) and each file's size and time.  Read only.  Sub-folders' times are
    left out: the user's own work (a new Snip in ~/Desktop/Screenshots) changes those."""
    d = os.path.join(REAL_HOME, "Desktop")
    try:
        out = [(".", os.lstat(d).st_mtime_ns)]
        for n in sorted(os.listdir(d)):
            st_ = os.lstat(os.path.join(d, n))
            import stat as _s
            out.append((n, None) if _s.S_ISDIR(st_.st_mode) else (n, st_.st_size, st_.st_mtime_ns))
        return out
    except OSError:
        return None


# ================================================================== sections
def t_basics():
    s = st()
    ids = names(s)
    check("no Python Qt message handler in the running desktop (a warning thread could freeze it)",
          s.get("python_message_handler") is False, s.get("python_message_handler"))
    check("built-in icons shown: This PC, home, Recycle Bin", all(i in ids for i in ("::pc", "::home", "::trash")), ids)
    check("files and folders of the Desktop folder shown", all(n in ids for n in (
        "alpha.txt", "Folder A", "pic.png", "calc.desktop", "share link")), ids)
    check("dot files, .hidden entries, other-desktop launchers not shown",
          not any(n in ids for n in (".dotfile", ".hidden", "hidden-by-list.txt", "trash.desktop")), ids)
    check("launcher twin of This PC not shown twice", "My PC.desktop" not in ids and s["twins"].get("::pc") ==
          "My PC.desktop", s["twins"])
    check("launcher shows its Name", item("calc.desktop", s)["label"] == "Calculator")
    t = item("TOP_100_ACTIVE_TRADERS.txt", s)["lines"]
    check("long name without spaces: uses both lines, only the second may be cut",
          len(t) == 2 and "…" not in t[0], t)
    check("name with spaces: broken at the space", item("Home Assistant", s)["lines"] == ["Home", "Assistant"],
          item("Home Assistant", s)["lines"])
    check("two lines at most, second one cut", len(item("New Text Document.txt", s)["lines"]) == 2,
          item("New Text Document.txt", s)["lines"])
    check("grid like Windows 10 at 200 %: 25 x 10 cells of 76 x 101", s["grid"]["cols"] == 25 and
          s["grid"]["rows"] == 10 and s["grid"]["cell"] == [76.0, 101.0], s["grid"])
    cells = [tuple(i["cell"]) for i in s["items"]]
    check("no two icons in one cell", len(set(cells)) == len(cells), cells)
    wid = s["window"]
    props = sh("xprop", "-id", str(wid), "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE")
    check("window is a desktop-type window, off the taskbar", "_NET_WM_WINDOW_TYPE_DESKTOP" in props and
          "SKIP_TASKBAR" in props, props)
    geo = sh(XDO, "getwindowgeometry", str(wid))
    check("covers the whole screen", "3840x2160" in geo, geo)
    x, y = xy("::pc")
    im = pixel(x - 48, y - 48, 96, 96)
    lit = sum(1 for px in im.getdata() if max(px) > 60)
    check("icon is drawn where the status says", lit > 1500, lit)
    check("nothing but black around the icons (xfdesktop's background taken over)", pixel(*empty_spot(s)) == (0, 0, 0))
    check("no config error", s["config_error"] is None, s["config_error"])
    check("file watcher (inotify) running", s["inotify"])
    x, y = xy("notes.md")
    move(x - 6, y - 6)
    time.sleep(0.2)
    move(x, y)
    tip = wait(lambda: st()["tooltip"], 4)
    check("resting on a file shows its type, size and date", tip and "Type:" in tip and "Size:" in tip, tip)
    x, y = xy("calc.desktop")
    move(x - 6, y - 6)
    time.sleep(0.2)
    move(x, y)
    tip = wait(lambda: (st()["tooltip"] or "").startswith("Adds") and st()["tooltip"], 4)
    check("resting on a launcher shows its comment", tip == "Adds numbers", tip)
    move(*empty_spot(s))
    time.sleep(0.3)


def t_select():
    focus_desktop()
    click(xy("alpha.txt"))
    check("click selects one icon", st()["selected"] == ["alpha.txt"], st()["selected"])
    click(xy("beta.txt"), mods=["ctrl"])
    check("Ctrl+click adds", st()["selected"] == ["alpha.txt", "beta.txt"], st()["selected"])
    click(xy("alpha.txt"), mods=["ctrl"])
    check("Ctrl+click on a selected icon takes it out", st()["selected"] == ["beta.txt"], st()["selected"])
    click(xy("gamma.txt"))
    check("plain click replaces the selection", st()["selected"] == ["gamma.txt"], st()["selected"])
    click(empty_spot())
    check("click on the empty desktop clears", st()["selected"] == [], st()["selected"])
    s = st()
    a, b = item("::pc", s), item("::trash", s)
    click((a["x"], a["y"]))
    click((b["x"], b["y"]), mods=["shift"])
    sel = st()["selected"]
    check("Shift+click selects the range in between", sel == ["::home", "::pc", "::trash"], sel)
    click(empty_spot())
    # rubber band around the first three cells of column 0
    s = st()
    col0 = sorted((i for i in s["items"] if i["cell"][0] == 0), key=lambda i: i["cell"][1])[:3]
    x0, y0 = col0[0]["frame"][0], col0[0]["frame"][1]
    last = col0[-1]["frame"]
    start = (x0 + 152 + 60, y0 + 2) if not any(i["cell"] == [1, 0] for i in s["items"]) else None
    if start is None:                     # column 1 is used: come from below-right of the three
        start = (last[0] + last[2] + 300, last[1] + last[3] + 4)
        end = (x0 + 40, y0 + 30)
    else:
        end = (x0 + 40, last[1] + last[3] - 20)
    drag(start, end, release=False)
    mid = st()
    sh(XDO, "mouseup", "1")
    time.sleep(0.3)
    sel = st()["selected"]
    want = sorted(i["id"] for i in col0)
    check("selection rectangle selects the icons it touches", set(want) <= set(sel) and len(sel) <= len(want) + 3, sel)
    check("selection updates while the rectangle is dragged", set(want) <= set(mid["selected"]), mid["selected"])
    click(empty_spot())
    click(xy("alpha.txt"))
    start = empty_spot()
    drag((start[0] + 150, start[1] + 150), (start[0] - 150, start[1] - 150))
    check("an empty selection rectangle clears", st()["selected"] == [], st()["selected"])
    click(xy("alpha.txt"), button=3)
    sel = st()["selected"]
    close_menus()
    check("right click selects the icon under it", sel == ["alpha.txt"], sel)


def t_keys():
    focus_desktop()
    click(xy("::pc"))
    key("Down")
    check("Down moves to the icon below", st()["selected"] == ["::home"], st()["selected"])
    key("Up")
    check("Up moves back", st()["selected"] == ["::pc"], st()["selected"])
    s = st()
    right = sorted((i for i in s["items"] if i["cell"][1] == 0 and i["cell"][0] > 0), key=lambda i: i["cell"][0])
    key("Right")
    if right:
        check("Right moves to the next column", st()["selected"] == [right[0]["id"]], st()["selected"])
    key("Left")
    key("shift+Down")
    check("Shift+Down extends the selection", st()["selected"] == ["::home", "::pc"], st()["selected"])
    key("End")
    order = [i["id"] for i in st()["items"]]
    check("End goes to the last icon", st()["selected"] == [order[-1]], st()["selected"])
    key("Home")
    check("Home goes to the first icon", st()["selected"] == [order[0]], st()["selected"])
    key("ctrl+a")
    check("Ctrl+A selects everything", len(st()["selected"]) == len(order), len(st()["selected"]))
    click(empty_spot())
    typ("ga")
    check("typing a name jumps to it", st()["selected"] == ["gamma.txt"], st()["selected"])
    time.sleep(1.2)
    typ("b")
    check("the next letter after a pause starts over", st()["selected"] == ["beta.txt"], st()["selected"])
    key("ctrl+Up" if item("beta.txt")["cell"][1] > 0 else "ctrl+Down")
    cur = st()
    check("Ctrl+arrow moves the focus only", cur["selected"] == ["beta.txt"] and cur["current"] != "beta.txt", cur["current"])
    key("space")
    check("Space selects the focused icon", st()["selected"] == [cur["current"]], st()["selected"])


def t_rename():
    focus_desktop()
    before = item("alpha.txt")["cell"]
    click(xy("alpha.txt"))
    key("F2")
    check("F2 opens the rename box", wait(lambda: st()["editing"], 3))
    typ("renamed")
    key("Return")
    ok = wait(lambda: exists("renamed.txt") and not exists("alpha.txt"), 4)
    check("F2 rename: the name part is replaced, the extension stays", ok, sorted(os.listdir(DESK)))
    it = wait(lambda: item("renamed.txt"), 4)
    check("renamed file keeps its place", it and it["cell"] == before, (it or {}).get("cell"))
    check("renamed file stays selected", st()["selected"] == ["renamed.txt"], st()["selected"])
    key("F2")
    wait(lambda: st()["editing"], 3)
    typ("nope")
    key("Escape")
    time.sleep(0.4)
    check("Esc cancels a rename", exists("renamed.txt") and not exists("nope.txt") and not st()["editing"])
    # rename by a slow second click on the name
    it = item("renamed.txt")
    click((it["x"], it["label_y"]))
    time.sleep(0.9)
    click((it["x"], it["label_y"]))
    ok = wait(lambda: st()["editing"], 3)
    check("a slow second click on the name starts renaming", ok)
    key("ctrl+a")
    typ("alpha.txt")
    click(empty_spot())
    ok = wait(lambda: exists("alpha.txt") and not exists("renamed.txt"), 4)
    check("clicking elsewhere confirms the rename", ok, sorted(os.listdir(DESK)))
    # launcher: its shown name changes, the file name stays
    click(xy("calc.desktop"))
    key("F2")
    wait(lambda: st()["editing"], 3)
    key("ctrl+a")
    typ("Sums")
    key("Return")
    ok = wait(lambda: (item("calc.desktop") or {}).get("label") == "Sums", 4)
    check("renaming a launcher changes its Name, not its file", ok and exists("calc.desktop") and
          "Name=Sums" in open(os.path.join(DESK, "calc.desktop")).read())
    # built-in icon
    click(xy("::trash"))
    key("F2")
    wait(lambda: st()["editing"], 3)
    key("ctrl+a")
    typ("Bin")
    key("Return")
    ok = wait(lambda: (item("::trash") or {}).get("label") == "Bin", 4)
    check("a built-in icon can be renamed", ok)
    click(xy("::trash"))
    key("F2")
    wait(lambda: st()["editing"], 3)
    key("ctrl+a")
    typ("Recycle Bin")
    key("Return")
    wait(lambda: (item("::trash") or {}).get("label") == "Recycle Bin", 4)
    # name clash
    click(xy("beta.txt"))
    key("F2")
    wait(lambda: st()["editing"], 3)
    key("ctrl+a")
    typ("gamma.txt")
    key("Return")
    d = dialog("Rename File")
    check("renaming onto an existing name is refused with a message", d is not None, st()["dialogs"])
    press_button("OK")
    check("... and both files are still there", exists("beta.txt") and exists("gamma.txt"))


def t_open(fake):
    focus_desktop()
    fake.asked.clear()
    dclick(xy("Folder A"))
    check("double click on a folder opens it in the Explorer",
          wait(lambda: "OPEN\t" + os.path.join(DESK, "Folder A") in fake.asked, 3), fake.asked)
    dclick(xy("::pc"))
    check("This PC asks the Explorer for This PC by name (never its last session)",
          wait(lambda: "OPEN\tThis PC" in fake.asked, 3) and "OPEN" not in fake.asked, fake.asked)
    fake.asked.clear()
    click(xy("Folder A"))                   # (a second click on This PC itself would rename it)
    click(xy("::pc"))
    key("Return")
    check("... with Enter too", wait(lambda: fake.asked == ["OPEN\tThis PC"], 3), fake.asked)
    fake.asked.clear()
    click(xy("::pc"), button=3)
    menu_click("Open")
    check("... and with its menu's Open", wait(lambda: fake.asked == ["OPEN\tThis PC"], 3), fake.asked)
    fake.asked.clear()
    click(xy("::trash"))
    key("Return")
    check("Enter opens the Recycle Bin as well", wait(lambda: fake.asked == ["OPEN\ttrash:"], 3), fake.asked)
    dclick(xy("::trash"))
    check("Recycle Bin opens the Explorer's Recycle Bin", wait(lambda: "OPEN\ttrash:" in fake.asked, 3), fake.asked)
    dclick(xy("::home"))
    check("the home icon opens the home folder", wait(lambda: "OPEN\t" + HOME in fake.asked, 3), fake.asked)
    dclick(xy("notes.md"))
    check("double click on a file opens it with its program",
          wait(lambda: any(p + os.path.join(DESK, "notes.md") in opened() for p in ("notepad ", "xdg-open ")), 3),
          opened())
    dclick(xy("calc.desktop"))
    check("double click on a launcher starts it",
          wait(lambda: "gio launch " + os.path.join(DESK, "calc.desktop") in opened(), 3), opened())
    dclick(xy("site.desktop"))
    check("an internet shortcut opens its address",
          wait(lambda: "xdg-open https://example.com/" in opened(), 3), opened())
    # untrusted 0644 .desktop launchers (Application and Type=Link) must confirm first, never run blindly
    u_app = os.path.join(DESK, "untrusted_app.desktop")
    u_link = os.path.join(DESK, "untrusted_link.desktop")
    write("untrusted_app.desktop", "[Desktop Entry]\nType=Application\nName=Untrusted App\n"
          "Exec=sh -c '<b>evil</b>' %F\nIcon=utilities-terminal\n")
    os.chmod(u_app, 0o644)
    write("untrusted_link.desktop", "[Desktop Entry]\nType=Link\nName=Untrusted Link\n"
          "URL=https://untrusted.example/<b>x</b>\nIcon=text-html\n")
    os.chmod(u_link, 0o644)
    wait(lambda: item("untrusted_app.desktop") is not None and item("untrusted_link.desktop") is not None, 5)
    n_log = len(opened())
    dclick(xy("untrusted_app.desktop"))
    d = dialog("Untrusted Application Launcher")
    check("untrusted 0644 .desktop shows confirmation warning instead of gio launch",
          d is not None and "Exec: sh -c '<b>evil</b>' %F" in (d.get("text") or "")
          and not any("untrusted_app.desktop" in l for l in opened()[n_log:]),
          (d, opened()[n_log:]))
    press_button("Cancel", "Untrusted Application Launcher")
    wait(lambda: dialog("Untrusted Application Launcher") is None, 3)
    time.sleep(0.3)
    check("... Cancel refuses gio launch",
          not any("untrusted_app.desktop" in l for l in opened()[n_log:]), opened()[n_log:])
    dclick(xy("untrusted_app.desktop"))
    dialog("Untrusted Application Launcher")
    press_button("Run anyway", "Untrusted Application Launcher")
    wait(lambda: dialog("Untrusted Application Launcher") is None, 3)
    check("... Run anyway launches the untrusted .desktop",
          wait(lambda: ("gio launch " + u_app) in opened()[n_log:], 3), opened()[n_log:])
    n_log = len(opened())
    dclick(xy("untrusted_link.desktop"))
    d = dialog("Untrusted Application Launcher")
    check("untrusted 0644 Type=Link .desktop shows URL= confirmation instead of opening",
          d is not None and "URL: https://untrusted.example/<b>x</b>" in (d.get("text") or "")
          and not any("untrusted.example" in l for l in opened()[n_log:]),
          (d, opened()[n_log:]))
    press_button("Cancel", "Untrusted Application Launcher")
    wait(lambda: dialog("Untrusted Application Launcher") is None, 3)
    time.sleep(0.3)
    check("... Cancel refuses Type=Link open",
          not any("untrusted.example" in l for l in opened()[n_log:]), opened()[n_log:])
    dclick(xy("untrusted_link.desktop"))
    dialog("Untrusted Application Launcher")
    press_button("Run anyway", "Untrusted Application Launcher")
    wait(lambda: dialog("Untrusted Application Launcher") is None, 3)
    check("... Run anyway opens the untrusted Type=Link URL",
          wait(lambda: "xdg-open https://untrusted.example/<b>x</b>" in opened()[n_log:], 3), opened()[n_log:])
    for p in (u_app, u_link):
        if os.path.lexists(p):
            os.unlink(p)
    wait(lambda: item("untrusted_app.desktop") is None and item("untrusted_link.desktop") is None, 5)
    click(xy("beta.txt"))
    key("Return")
    check("Enter opens the selected file",
          wait(lambda: any(p + os.path.join(DESK, "beta.txt") in opened() for p in ("notepad ", "xdg-open ")), 3),
          opened())
    # a zip opens in the real Explorer like a folder (the Explorer browses it; not inside the desktop)
    import zipfile
    zp = os.path.join(DESK, "pack.zip")
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("inside.txt", "hello")
    wait(lambda: item("pack.zip") is not None, 5)
    n_items = len(st()["items"])
    fake.asked.clear()
    dclick(xy("pack.zip"))
    check("double click on a zip opens it in the Explorer", wait(lambda: fake.asked == ["OPEN\t" + zp], 3), fake.asked)
    fake.asked.clear()
    click(xy("Folder A"))
    click(xy("pack.zip"))
    key("Return")
    check("... Enter too", wait(lambda: fake.asked == ["OPEN\t" + zp], 3), fake.asked)
    fake.asked.clear()
    click(xy("pack.zip"), button=3)
    menu_click("Open")
    check("... and Open in its menu", wait(lambda: fake.asked == ["OPEN\t" + zp], 3), fake.asked)
    s = st()
    check("the desktop still shows the Desktop folder, nothing went to xdg-open",
          len(s["items"]) == n_items and item("::pc", s) is not None and not any("pack.zip" in l for l in opened()), opened())
    # Send to > Compressed (zipped) folder: the new zip is ready to be renamed
    click(xy("alpha.txt"), button=3)
    menu_click("Send to")
    wait(lambda: len(st()["menus"]) > 1, 3)
    menu_click("Compressed (zipped) folder")
    ok = wait(lambda: exists("alpha.zip") and st()["editing"], 8)
    check("Send to > Compressed (zipped) folder makes alpha.zip and starts renaming it", ok,
          (sorted(os.listdir(DESK)), st()["editing"]))
    key("Escape")
    time.sleep(0.3)
    for n in ("alpha.zip", "pack.zip"):
        if exists(n):
            os.unlink(os.path.join(DESK, n))
    wait(lambda: item("pack.zip") is None and item("alpha.zip") is None, 5)
    check("the Explorer was never opened inside the desktop's own process", len(st()["dialogs"]) == 0, st()["dialogs"])


def t_delete():
    focus_desktop()
    write("del1.txt")
    write("del2.txt")
    write("del3.txt")
    wait(lambda: item("del3.txt"), 4)
    click(xy("del1.txt"))
    key("Delete")
    d = dialog("Delete File")
    check("Delete asks like Windows", d is not None and "Recycle Bin" in (d.get("text") or ""), d)
    press_button("No")
    time.sleep(0.4)
    check("No keeps the file", exists("del1.txt"))
    key("Delete")
    dialog("Delete File")
    press_button("Yes")
    ok = wait(lambda: not exists("del1.txt") and "del1.txt" in trash_names(), 6)
    check("Delete moves the file to the Recycle Bin", ok, trash_names())
    check("the Recycle Bin icon turns full", wait(lambda: item("::trash")["icon"] == "trash_full", 4), item("::trash"))
    check("the icon leaves the desktop", wait(lambda: item("del1.txt") is None, 4))
    click(xy("del2.txt"))
    key("shift+Delete")
    d = dialog()
    check("Shift+Delete asks about deleting for good", d is not None and "permanently" in (d.get("text") or ""), d)
    press_button("Yes")
    ok = wait(lambda: not exists("del2.txt"), 6)
    check("Shift+Delete deletes for good (not in the Recycle Bin)", ok and "del2.txt" not in trash_names(), trash_names())
    # built-in icons are never deleted with the files
    click(xy("del3.txt"))
    click(xy("::home"), mods=["ctrl"])
    key("Delete")
    d = dialog()
    check("Delete with a built-in icon selected only asks about the file", d is not None and
          "del3.txt" in (d.get("text") or ""), d)
    press_button("Yes")
    ok = wait(lambda: not exists("del3.txt"), 6)
    check("... and the home folder is untouched", ok and os.path.isdir(HOME) and os.path.isdir(DESK) and
          item("::home") is not None)
    key("ctrl+z")
    ok = wait(lambda: exists("del3.txt"), 6)
    check("Ctrl+Z brings the deleted file back", ok, sorted(os.listdir(DESK)))
    # empty the bin from its menu
    click(xy("::trash"), button=3)
    texts = menu_texts()
    check("Recycle Bin menu: Open, Empty Recycle Bin, Properties", all(t in texts for t in (
        "Open", "Empty Recycle Bin", "Rename", "Properties")), texts)
    menu_click("Empty Recycle Bin")
    dialog()
    press_button("Yes")
    ok = wait(lambda: trash_names() == [], 6)
    check("Empty Recycle Bin empties it", ok, trash_names())
    check("the Recycle Bin icon turns empty", wait(lambda: item("::trash")["icon"] == "trash_empty", 5))


def t_menu():
    focus_desktop()
    spot = empty_spot()
    click(spot, button=3)
    texts = menu_texts()
    check("desktop menu: View, Sort by, Refresh, Paste, New, Display settings, Personalize",
          all(t in texts for t in ("View", "Sort by", "Refresh", "Paste", "Paste shortcut", "New",
                                   "Display settings", "Personalize")), texts)
    with_icon = [e["text"] for e in st()["menus"][-1]["entries"] if e.get("icon")] if st()["menus"] else []
    check("icons only on Display settings and Personalize (and NVIDIA's own entry when it is there)",
          set(with_icon) - {"NVIDIA Graphics Settings"} == {"Display settings", "Personalize"}, with_icon)
    paste = menu_entry("Paste")
    check("Paste is grey with nothing copied", paste is not None and not paste["enabled"], paste)
    menu_click("New")
    sub = wait(lambda: len(st()["menus"]) > 1 and [e["text"] for e in st()["menus"][-1]["entries"]], 3)
    check("New > Folder, Shortcut, Text Document", sub and all(t in sub for t in ("Folder", "Shortcut", "Text Document")), sub)
    menu_click("Folder")
    ok = wait(lambda: exists("New folder") and st()["editing"], 5)
    check("New > Folder creates it and starts renaming", ok, sorted(os.listdir(DESK)))
    typ("Made Here")
    key("Return")
    it = wait(lambda: item("Made Here"), 5)
    s = st()
    want = [int(spot[0] / s["scale"] // s["grid"]["cell"][0]), int(spot[1] / s["scale"] // s["grid"]["cell"][1])]
    check("the new folder sits where the menu was opened", it and it["cell"] == want, (it or {}).get("cell"))
    click(empty_spot(), button=3)
    menu_click("New")
    menu_click("Text Document")
    ok = wait(lambda: exists("New Text Document (2).txt") or exists("New Text Document.txt") and st()["editing"], 5)
    key("Escape")
    check("New > Text Document creates a text file", ok and any(n.startswith("New Text Document") for n in os.listdir(DESK)))
    # View
    click(empty_spot(), button=3)
    menu_click("View")
    sub = wait(lambda: len(st()["menus"]) > 1 and st()["menus"][-1]["entries"], 3)
    tx = [e["text"] for e in sub or []]
    check("View: icon sizes, Auto arrange, Align to grid, Show desktop icons", all(t in tx for t in (
        "Large icons", "Medium icons", "Small icons", "Auto arrange icons", "Align icons to grid",
        "Show desktop icons")), tx)
    med = next((e for e in sub or [] if e["text"] == "Medium icons"), {})
    check("Medium icons is the ticked size", med.get("checked") is True, med)
    menu_click("Large icons")
    check("View > Large icons makes the icons 96 px", wait(lambda: st()["icon_size"] == 96, 4), st()["icon_size"])
    click(empty_spot(), button=3)
    menu_click("View")
    menu_click("Medium icons")
    check("View > Medium icons puts them back to 48 px", wait(lambda: st()["icon_size"] == 48, 4))
    # Sort by
    click(empty_spot(), button=3)
    menu_click("Sort by")
    menu_click("Name")
    time.sleep(0.5)
    order = [i["id"] for i in st()["items"]]
    files = [i for i in order if not i.startswith("::")]
    check("Sort by > Name lines everything up: built-ins, folders, files", order[:3] == ["::pc", "::home", "::trash"]
          and files.index("Folder A") < files.index("alpha.txt"), order)
    cells = [tuple(i["cell"]) for i in st()["items"]]
    check("... packed from the top left", cells[:11] == [(0.0, float(r)) for r in range(10)] + [(1.0, 0.0)], cells[:11])
    # file menu = the Explorer's
    click(xy("beta.txt"), button=3)
    texts = menu_texts()
    check("file menu is the Explorer's: Open, Cut, Copy, Delete, Rename, Properties",
          all(t in texts for t in ("Open", "Cut", "Copy", "Delete", "Rename", "Properties", "Copy as path")), texts)
    check("... without the entries that need an Explorer window", not any(t in texts for t in (
        "Open in new tab", "Pin to Quick access", "Arrange this menu...")), texts)
    close_menus()
    click(xy("Folder A"), button=3)
    texts = menu_texts()
    check("folder menu: Open in new window, Open in Terminal, Paste", all(t in texts for t in (
        "Open", "Open in new window", "Open in Terminal")) and "Open in new tab" not in texts, texts)
    close_menus()
    click(xy("pic.png"), button=3)
    texts = menu_texts()
    check("picture menu has Set as desktop background", "Set as desktop background" in texts, texts)
    menu_click("Set as desktop background")
    ok = wait(lambda: st()["wallpaper"]["image"] == os.path.join(DESK, "pic.png") and st()["wallpaper"]["loaded"], 5)
    check("Set as desktop background sets it", ok, st()["wallpaper"])
    cmd("--color", "#000000")
    wait(lambda: not st()["wallpaper"]["loaded"], 4)
    # properties
    click(xy("beta.txt"), button=3)
    menu_click("Properties")
    d = dialog()
    check("Properties opens the Explorer's Properties window", d is not None and d["class"] == "PropertiesDialog", d)
    # the Explorer's "Edit" (choose the parts Properties shows) is there and switches
    names = lambda: [b["text"].replace("&", "") for b in (dialog() or {}).get("buttons", [])]
    check("Properties has the Explorer's Edit button", any(n.startswith("Edit") for n in names()), names())
    press_button(next((n for n in names() if n.startswith("Edit")), "Edit"))
    check("Edit switches to choosing parts", wait(lambda: "Done" in names(), 3), names())
    press_button("Done")
    check("Done ends it", wait(lambda: any(n.startswith("Edit") for n in names()), 3), names())
    # the desktop must stay usable while Properties is open (it froze: the Explorer opens it modal)
    click(xy("gamma.txt"))
    check("desktop still takes clicks while Properties is open",
          wait(lambda: st()["selected"] == ["gamma.txt"], 3), st()["selected"])
    click(xy("beta.txt"), button=3)
    menu_click("Properties")
    time.sleep(0.5)
    n = len([x for x in st()["dialogs"] if x["class"] == "PropertiesDialog"])
    check("Properties of the same file again: still one window", n == 1, st()["dialogs"])
    click(xy("gamma.txt"), button=3)
    menu_click("Properties")
    ok = wait(lambda: len([x for x in st()["dialogs"] if x["class"] == "PropertiesDialog"]) == 2, 3)
    check("a second file gets its own Properties window", ok, st()["dialogs"])
    for _ in range(4):                      # the newest one lies on top of the other's OK
        ds = [x for x in st()["dialogs"] if x["class"] == "PropertiesDialog"]
        if not ds:
            break
        top = next((x for x in ds if x["title"].startswith("gamma")), ds[0])     # opened last
        r = next(b["rect"] for b in top["buttons"] if b["text"].replace("&", "") == "OK")
        click((r[0] + r[2] // 2, r[1] + r[3] // 2))
        time.sleep(0.4)
    ok = wait(lambda: not [x for x in st()["dialogs"] if x["class"] == "PropertiesDialog"], 3)
    check("both Properties windows close", ok, st()["dialogs"])
    click(empty_spot(), button=3)
    texts = menu_texts()
    check("NVIDIA Graphics Settings in its own block above New (nvidia-settings installed)",
          "NVIDIA Graphics Settings" in texts and texts.index("Open in Terminal") < texts.index("NVIDIA Graphics Settings")
          < texts.index("New"), texts)
    menu_click("NVIDIA Graphics Settings")
    check("NVIDIA Graphics Settings starts nvidia-settings", wait(lambda: "nvidia-settings " in opened(), 3), opened())
    click(empty_spot(), button=3)
    menu_click("Display settings")
    check("Display settings opens Settings' Display page", wait(lambda: "settings-path --page display" in opened(), 3), opened())
    check("... not the Xfce display dialog", "display-settings" not in opened(), opened())
    click(empty_spot(), button=3)
    menu_click("Personalize")
    d = dialog("Personalization")
    check("Personalize opens the background window", d is not None, st()["dialogs"])
    press_button("Close")
    time.sleep(0.3)
    click(xy("::pc"), button=3)
    texts = menu_texts()
    check("This PC menu: Open, Delete, Rename, Properties", all(t in texts for t in ("Open", "Delete", "Rename", "Properties")), texts)
    check("... with Properties at the bottom, as in Windows", texts and texts[-1] == "Properties", texts)
    check("... no Manage while Computer Management is not installed", "Manage" not in texts, texts)
    close_menus()
    # This PC > Manage = Computer Management (a stand-in in the private HOME), its own process
    b = os.path.join(HOME, ".local", "bin")
    os.makedirs(b, exist_ok=True)
    cm = os.path.join(b, "nfua-compmgmt")
    with open(cm, "w") as f:
        f.write('#!/bin/sh\necho "compmgmt $*" >> "%s/opened.log"\n' % W)
    os.chmod(cm, 0o755)
    click(xy("::pc"), button=3)
    texts = menu_texts()
    check("This PC menu: Open | Manage | Open Settings ... once Computer Management is installed",
          "Manage" in texts and texts.index("Open") < texts.index("Manage") < texts.index("Open Settings"), texts)
    menu_click("Manage")
    check("This PC > Manage starts Computer Management",
          wait(lambda: any(l.startswith("compmgmt") for l in opened()), 3), opened())
    check("... as its own window, nothing opens inside the desktop", not st()["dialogs"], st()["dialogs"])
    os.remove(cm)
    click(xy("::pc"), button=3)
    texts = menu_texts()
    check("... and Manage goes away again when it is removed", "Manage" not in texts and "Properties" in texts, texts)
    # This PC's Properties = the System page of the Settings app (here a stand-in in the private HOME)
    b = os.path.join(HOME, ".local", "bin")
    os.makedirs(b, exist_ok=True)
    with open(os.path.join(b, "nfua-settings"), "w") as f:
        f.write('#!/bin/sh\necho "settings $*" >> "%s/opened.log"\n' % W)
    os.chmod(os.path.join(b, "nfua-settings"), 0o755)
    sysp = lambda: [l.replace("settings-path ", "settings ") for l in opened() if l.startswith(("settings ", "settings-path "))]
    n0 = len(sysp())
    menu_click("Properties")             # Settings found through nfua_common.apps: the PATH stand-in or this one
    check("This PC > Properties opens the System page", wait(lambda: sysp()[n0:] == ["settings --system"], 3), opened())
    check("... as its own window, nothing opens inside the desktop", not st()["dialogs"], st()["dialogs"])
    click(xy("Folder A"))
    click(xy("::pc"))
    key("alt+Return")
    check("Alt+Enter on This PC does the same", wait(lambda: sysp()[n0:] == ["settings --system"] * 2, 3), opened())
    check("... and no file Properties window", not st()["dialogs"], st()["dialogs"])
    click(xy("beta.txt"))
    key("Menu")
    texts = menu_texts()
    check("the Menu key opens the menu of the selected icon", "Copy" in texts, texts)
    close_menus()


def t_clipboard():
    focus_desktop()
    click(xy("gamma.txt"))
    key("ctrl+c")
    spot = empty_spot()
    click(spot, button=3)
    paste = menu_entry("Paste")
    check("Paste is on after a copy", paste is not None and paste["enabled"], paste)
    menu_click("Paste")
    ok = wait(lambda: exists("gamma - Copy.txt"), 6)
    check("Copy + Paste on the desktop makes 'gamma - Copy.txt'", ok, sorted(os.listdir(DESK)))
    it = wait(lambda: item("gamma - Copy.txt"), 5)
    s = st()
    want = [int(spot[0] / s["scale"] // s["grid"]["cell"][0]), int(spot[1] / s["scale"] // s["grid"]["cell"][1])]
    check("the pasted file lands where the menu was opened", it and it["cell"] == want, (it or {}).get("cell"))
    key("ctrl+z")
    check("Ctrl+Z undoes the paste", wait(lambda: not exists("gamma - Copy.txt"), 6), sorted(os.listdir(DESK)))
    click(xy("gamma.txt"))
    key("ctrl+x")
    click(xy("Folder A"), button=3)
    ok = menu_click("Paste")
    moved = wait(lambda: os.path.exists(os.path.join(DESK, "Folder A", "gamma.txt")) and not exists("gamma.txt"), 6)
    check("Cut + Paste into a folder moves the file", ok and moved, os.listdir(os.path.join(DESK, "Folder A")))
    key("ctrl+z")
    check("Ctrl+Z moves it back", wait(lambda: exists("gamma.txt"), 6))
    wait(lambda: item("gamma.txt"), 4)


def t_move():
    focus_desktop()
    s = st()
    src = item("alpha.txt", s)
    dest_cell = (12, 4)
    drag((src["x"], src["y"]), cell_xy(*dest_cell, s))
    it = item("alpha.txt")
    check("dragging an icon moves it to the cell under the pointer", it["cell"] == [12.0, 4.0], it["cell"])
    check("... and the file itself stays where it is", exists("alpha.txt"))
    time.sleep(0.7)
    pos = json.load(open(os.path.join(os.environ["NFUA_DESKTOP_CONFIG_DIR"], "positions.json")))
    saved = pos["layouts"][s["grid"]["key"]]["pos"].get("alpha.txt")
    check("the new place is saved", saved == [12.0, 4.0], saved)
    # onto an occupied cell: nearest free one
    b = item("beta.txt")
    drag((b["x"], b["y"]), cell_xy(12, 4))
    it = item("beta.txt")
    check("dropping on a used cell puts the icon next to it", it["cell"] != [12.0, 4.0] and
          abs(it["cell"][0] - 12) + abs(it["cell"][1] - 4) <= 1, it["cell"])
    # two icons at once keep their arrangement
    click(xy("alpha.txt"))
    click(xy("beta.txt"), mods=["ctrl"])
    a0, b0 = item("alpha.txt")["cell"], item("beta.txt")["cell"]
    a = item("alpha.txt")
    drag((a["x"], a["y"]), (a["x"] + 3 * 152, a["y"] + 2 * 202))
    a1, b1 = item("alpha.txt")["cell"], item("beta.txt")["cell"]
    check("two selected icons move together", (a1[0] - a0[0], a1[1] - a0[1]) == (3, 2) and
          (b1[0] - b0[0], b1[1] - b0[1]) == (3, 2), (a0, a1, b0, b1))
    # built-in icon can be moved too
    t = item("::trash")
    drag((t["x"], t["y"]), cell_xy(23, 9))
    check("the Recycle Bin can be put in the bottom right corner", item("::trash")["cell"] == [23.0, 9.0], item("::trash")["cell"])
    # free placement
    cmd("--reload")
    click(empty_spot(), button=3)
    menu_click("View")
    menu_click("Align icons to grid")
    wait(lambda: not st()["align_to_grid"], 3)
    a = item("alpha.txt")
    drag((a["x"], a["y"]), (a["x"] + 70, a["y"] + 50))
    c = item("alpha.txt")["cell"]
    check("Align to grid off: the icon stays exactly where it is dropped", abs(c[0] - a["cell"][0] - 70 / 152) < 0.02
          and abs(c[1] - a["cell"][1] - 50 / 202) < 0.02, (a["cell"], c))
    click(empty_spot(), button=3)
    menu_click("View")
    menu_click("Align icons to grid")
    wait(lambda: st()["align_to_grid"], 3)
    c = item("alpha.txt")["cell"]
    check("Align to grid on again: icons snap back into cells", c[0] == int(c[0]) and c[1] == int(c[1]), c)
    # auto arrange
    click(empty_spot(), button=3)
    menu_click("View")
    menu_click("Auto arrange icons")
    wait(lambda: st()["auto_arrange"], 3)
    cells = [tuple(i["cell"]) for i in st()["items"]]
    n = len(cells)
    check("Auto arrange packs the icons from the top left", cells == [(float(k // 10), float(k % 10)) for k in range(n)], cells)
    order = [i["id"] for i in st()["items"]]
    last = item(order[-1])
    drag((last["x"], last["y"]), cell_xy(0, 0))
    new = [i["id"] for i in st()["items"]]
    check("Auto arrange: dragging an icon to the front inserts it there", new[0] == order[-1] and new[1:] == order[:-1], new)
    click(empty_spot(), button=3)
    menu_click("View")
    menu_click("Auto arrange icons")
    wait(lambda: not st()["auto_arrange"], 3)


def t_dropin():
    focus_desktop()
    write("into1.txt")
    write("into2.txt")
    write("bin1.txt")
    write("app1.txt")
    wait(lambda: item("app1.txt"), 4)
    a = item("into1.txt")
    f = item("Folder A")
    drag((a["x"], a["y"]), (f["x"], f["y"]), hold=0.2)
    ok = wait(lambda: os.path.exists(os.path.join(DESK, "Folder A", "into1.txt")) and not exists("into1.txt"), 6)
    check("dropping an icon on a folder moves the file into it", ok, os.listdir(os.path.join(DESK, "Folder A")))
    a = item("into2.txt")
    f = item("Folder A")
    drag((a["x"], a["y"]), (f["x"], f["y"]), mods=["ctrl"], hold=0.2)
    ok = wait(lambda: os.path.exists(os.path.join(DESK, "Folder A", "into2.txt")), 6)
    check("Ctrl held at the drop copies instead", ok and exists("into2.txt"), os.listdir(os.path.join(DESK, "Folder A")))
    a = item("bin1.txt")
    t = item("::trash")
    drag((a["x"], a["y"]), (t["x"], t["y"]), hold=0.2)
    ok = wait(lambda: not exists("bin1.txt") and "bin1.txt" in trash_names(), 6)
    check("dropping an icon on the Recycle Bin deletes it", ok, trash_names())
    a = item("app1.txt")
    c = item("calc.desktop")
    drag((a["x"], a["y"]), (c["x"], c["y"]), hold=0.2)
    want = "gio launch %s %s" % (os.path.join(DESK, "calc.desktop"), os.path.join(DESK, "app1.txt"))
    check("dropping a file on a launcher opens it with that program", wait(lambda: want in opened(), 4), opened()[-3:])
    check("... and the file stays on the desktop", exists("app1.txt"))
    write("untrusted_drop.desktop", "[Desktop Entry]\nType=Application\nName=Untrusted Drop\n"
          "Exec=true %F\nIcon=utilities-terminal\n")
    u_drop = os.path.join(DESK, "untrusted_drop.desktop")
    os.chmod(u_drop, 0o644)
    wait(lambda: item("untrusted_drop.desktop") is not None, 4)
    a = item("app1.txt")
    u = item("untrusted_drop.desktop")
    n_log = len(opened())
    drag((a["x"], a["y"]), (u["x"], u["y"]), hold=0.2)
    d = dialog("Untrusted Application Launcher")
    check("dropping a file on an untrusted .desktop asks confirmation instead of gio launch",
          d is not None and not any("untrusted_drop.desktop" in l for l in opened()[n_log:]),
          (d, opened()[n_log:]))
    press_button("Cancel", "Untrusted Application Launcher")
    wait(lambda: dialog("Untrusted Application Launcher") is None, 3)
    time.sleep(0.3)
    check("... Cancel refuses launch on drop",
          not any("untrusted_drop.desktop" in l for l in opened()[n_log:]), opened()[n_log:])
    os.unlink(u_drop)
    wait(lambda: item("untrusted_drop.desktop") is None, 4)
    a = item("app1.txt")
    p = item("::pc")
    before = a["cell"]
    drag((a["x"], a["y"]), (p["x"], p["y"]), hold=0.2)
    check("dropping on an icon that takes no files just moves the icon", exists("app1.txt") and
          item("app1.txt")["cell"] != before, item("app1.txt")["cell"])


def t_rightdrag():
    focus_desktop()
    write("rd1.txt")
    write("rd2.txt")
    wait(lambda: item("rd2.txt"), 4)
    s = st()
    a = item("rd1.txt")
    drag((a["x"], a["y"]), cell_xy(9, 7, s), button="3", hold=0.2)
    texts = menu_texts()
    check("right-button drag: Windows' drop menu (Copy here, Move here, Create shortcuts here, Cancel)",
          texts == ["Copy here", "Move here", "Create shortcuts here", "Cancel"], texts)
    menu_click("Move here")
    check("Move here on the empty desktop moves the icon", wait(lambda: item("rd1.txt")["cell"] == [9, 7], 4), item("rd1.txt")["cell"])
    a = item("rd1.txt")
    drag((a["x"], a["y"]), cell_xy(9, 8, s), button="3", hold=0.2)
    menu_click("Copy here")
    it = wait(lambda: item("rd1 - Copy.txt"), 6)
    check("Copy here makes a copy at the drop place", it and it["cell"] == [9, 8], it)
    a = item("rd2.txt")
    drag((a["x"], a["y"]), cell_xy(10, 7, s), button="3", hold=0.2)
    menu_click("Create shortcuts here")
    ok = wait(lambda: os.path.islink(os.path.join(DESK, "rd2.txt - Shortcut")), 5)
    it = wait(lambda: item("rd2.txt - Shortcut"), 5)
    check("Create shortcuts here makes a link at the drop place", ok and it and it["cell"] == [10, 7], it)
    a = item("rd2.txt")
    f = item("Folder A")
    drag((a["x"], a["y"]), (f["x"], f["y"]), button="3", hold=0.2)
    menu_click("Copy here")
    ok = wait(lambda: os.path.exists(os.path.join(DESK, "Folder A", "rd2.txt")), 6)
    check("right-drag onto a folder + Copy here copies into it", ok and exists("rd2.txt"))
    a = item("rd2.txt")
    before = a["cell"]
    drag((a["x"], a["y"]), cell_xy(11, 7, s), button="3", hold=0.2)
    menu_click("Cancel")
    time.sleep(0.3)
    check("Cancel leaves everything as it was", item("rd2.txt")["cell"] == before and exists("rd2.txt"))
    click(xy("rd2.txt"), button=3)
    texts = menu_texts()
    close_menus()
    check("a plain right click still opens the file menu", "Copy" in texts and "Properties" in texts, texts)


def t_external():
    focus_desktop()
    out = os.path.join(W, "ext")
    os.makedirs(out, exist_ok=True)
    for n in ("ext1.txt", "ext2.txt", "ext3.txt", "ext4.txt"):
        write(n, "from outside", out)
    res = os.path.join(W, "peer.json")
    s = st()
    spot = (14, 6)
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "source", res, "2600", "300", "files",
              os.path.join(out, "ext1.txt"), os.path.join(out, "ext2.txt"))
    time.sleep(1.2)
    drag((2700, 400), cell_xy(*spot, s), hold=0.3)
    ok = wait(lambda: exists("ext1.txt") and exists("ext2.txt"), 6)
    check("files dragged in from another program arrive in the Desktop folder", ok, sorted(os.listdir(DESK)))
    check("same drive: they are moved (the Windows rule)", not os.path.exists(os.path.join(out, "ext1.txt")))
    it = wait(lambda: item("ext1.txt"), 4)
    it2 = item("ext2.txt")
    check("they land where they were dropped", it and it["cell"] == [14.0, 6.0] and it2 and
          abs(it2["cell"][0] - 14) + abs(it2["cell"][1] - 6) <= 1, ((it or {}).get("cell"), (it2 or {}).get("cell")))
    p.terminate()
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "source", res, "2600", "300", "files",
              os.path.join(out, "ext3.txt"))
    time.sleep(1.2)
    drag((2700, 400), cell_xy(16, 6, s), mods=["ctrl"], hold=0.3)
    ok = wait(lambda: exists("ext3.txt"), 6)
    check("Ctrl held at the drop copies", ok and os.path.exists(os.path.join(out, "ext3.txt")),
          {"arrived": ok, "source kept": os.path.exists(os.path.join(out, "ext3.txt"))})
    p.terminate()
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "source", res, "2600", "300", "files",
              os.path.join(out, "ext4.txt"))
    time.sleep(1.2)
    f = item("Folder A")
    drag((2700, 400), (f["x"], f["y"]), hold=0.3)
    ok = wait(lambda: os.path.exists(os.path.join(DESK, "Folder A", "ext4.txt")), 6)
    check("a file dropped on a folder icon goes into that folder", ok, os.listdir(os.path.join(DESK, "Folder A")))
    p.terminate()
    # a file that is already on the desktop (dragged from an Explorer window showing Desktop): icon moves
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "source", res, "2600", "300", "files",
              os.path.join(DESK, "notes.md"))
    time.sleep(1.2)
    drag((2700, 400), cell_xy(10, 2, s), hold=0.3)
    check("a Desktop file dropped from another window just moves its icon",
          wait(lambda: item("notes.md")["cell"] == [10.0, 2.0], 4) and exists("notes.md"), item("notes.md")["cell"])
    p.terminate()
    # a link from a browser
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "source", res, "2600", "300", "link",
              "https://www.example.org/some/page", "Example: The Page")
    time.sleep(1.2)
    drag((2700, 400), cell_xy(18, 4, s), hold=0.3)
    ok = wait(lambda: exists("Example: The Page.desktop"), 5)
    check("a link dragged from a browser becomes an internet shortcut named like the page", ok, sorted(os.listdir(DESK)))
    if ok:
        text = open(os.path.join(DESK, "Example: The Page.desktop")).read()
        check("... that opens the address", "Type=Link" in text and "URL=https://www.example.org/some/page" in text, text)
        it = wait(lambda: item("Example: The Page.desktop"), 4)
        check("... shown with the page title, where it was dropped", it and it["label"] == "Example: The Page"
              and it["cell"] == [18.0, 4.0], it)
    p.terminate()
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "source", res, "2600", "300", "text",
              "some dragged words")
    time.sleep(1.2)
    drag((2700, 400), cell_xy(20, 4, s), hold=0.3)
    ok = wait(lambda: exists("Dropped Text.txt"), 5)
    check("dragged text becomes a text file", ok and open(os.path.join(DESK, "Dropped Text.txt")).read() ==
          "some dragged words", sorted(os.listdir(DESK)))
    p.terminate()
    time.sleep(0.3)


def t_dragout():
    focus_desktop()
    res = os.path.join(W, "target.json")
    if os.path.exists(res):
        os.unlink(res)
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "target", res, "2600", "900")
    time.sleep(1.2)
    click(xy("beta.txt"))
    click(xy("ext1.txt"), mods=["ctrl"])
    a = item("beta.txt")
    drag((a["x"], a["y"]), (2750, 1000), hold=0.3)
    got = wait(lambda: os.path.exists(res) and json.load(open(res)), 5)
    check("dragging icons into another program hands it the files", got and sorted(got["files"]) == sorted(
        [os.path.join(DESK, "beta.txt"), os.path.join(DESK, "ext1.txt")]), got)
    check("... also as plain text for programs that only take text", got and os.path.join(DESK, "beta.txt") in got["text"], got)
    check("... and the files stay (the other program decides what to do)", exists("beta.txt") and exists("ext1.txt"))
    check("the icons did not move", item("beta.txt")["cell"] == a["cell"], item("beta.txt")["cell"])
    p.terminate()
    time.sleep(0.3)


def t_live():
    write("live1.txt")
    it = wait(lambda: item("live1.txt"), 5)
    check("a file created by another program appears by itself", it is not None)
    cell = it["cell"] if it else None
    os.rename(os.path.join(DESK, "live1.txt"), os.path.join(DESK, "live2.txt"))
    it = wait(lambda: item("live2.txt"), 5)
    check("a file renamed by another program keeps its place", it and it["cell"] == cell and item("live1.txt") is None,
          (cell, (it or {}).get("cell")))
    os.unlink(os.path.join(DESK, "live2.txt"))
    check("a deleted file disappears by itself", wait(lambda: item("live2.txt") is None, 5))
    os.mkdir(os.path.join(DESK, "Live Folder"))
    check("a new folder appears", wait(lambda: (item("Live Folder") or {}).get("dir"), 5))
    os.rmdir(os.path.join(DESK, "Live Folder"))
    wait(lambda: item("Live Folder") is None, 5)
    from PIL import Image
    path = os.path.join(DESK, "live.png")
    Image.new("RGB", (300, 300), (255, 0, 0)).save(path)
    it = wait(lambda: item("live.png"), 5)
    time.sleep(1.0)
    red = pixel(it["x"], it["y"])
    Image.new("RGB", (300, 300), (0, 255, 0)).save(path)
    ok = wait(lambda: pixel(it["x"], it["y"])[1] > 200, 6)
    check("a picture shows as its own thumbnail", red[0] > 200 and red[1] < 60, red)
    check("... and the thumbnail follows when the picture is saved again", ok, pixel(it["x"], it["y"]))
    write(".hidden", "hidden-by-list.txt\nlive.png\n")
    check("a name added to .hidden disappears", wait(lambda: item("live.png") is None, 5))
    write(".hidden", "hidden-by-list.txt\n")
    wait(lambda: item("live.png"), 5)
    os.unlink(path)


def t_wallpaper():
    wall = os.path.join(W, "wall.png")          # 400x300: red top-left quarter, blue elsewhere
    out = cmd("--set-wallpaper", wall, "--style", "stretch")
    ok = wait(lambda: st()["wallpaper"]["loaded"], 5)
    time.sleep(0.4)
    spot = empty_spot()
    check("--set-wallpaper stretch: the picture covers the screen", ok and out == "ok" and
          pixel(3000, 1900) == (0, 0, 255) and pixel(spot[0], 1900)[2] > 200, (out, pixel(3000, 1900)))
    check("... stretched: its top-left quarter is the screen's", pixel(1900, 1000)[0] > 200 and pixel(1940, 1000)[2] > 200,
          (pixel(1900, 1000), pixel(1940, 1000)))
    cmd("--set-wallpaper", wall, "--style", "center")
    time.sleep(0.8)
    check("center: the picture at its own size in the middle, colour around it", pixel(1920 - 150, 1080 - 100)[0] > 200
          and pixel(1920 + 150, 1080 + 100)[2] > 200 and pixel(3000, 1900) == (0, 0, 0),
          (pixel(1770, 980), pixel(2070, 1180), pixel(3000, 1900)))
    cmd("--set-wallpaper", wall, "--style", "tile")
    time.sleep(0.8)
    check("tile: repeated from the top left", pixel(3000 + 10, 1900)[2] > 200 and pixel(2800 + 50, 1800 + 50)[0] > 200,
          (pixel(3010, 1900), pixel(2850, 1850)))
    cmd("--set-wallpaper", wall, "--style", "fit")
    time.sleep(0.8)
    # 4:3 picture on a 16:9 screen: 2880 wide in the middle, bars of 480 px
    check("fit: whole picture, bars left and right", pixel(3700, 1900) == (0, 0, 0) and pixel(3000, 1900)[2] > 200
          and pixel(600, 300)[0] > 200, (pixel(3700, 1900), pixel(3000, 1900), pixel(600, 300)))
    cmd("--set-wallpaper", wall, "--style", "fill")
    time.sleep(0.8)
    check("fill: no bars, picture cropped", pixel(3830, 2100)[2] > 200 and pixel(3700, 1900)[2] > 200,
          (pixel(3830, 2100), pixel(3700, 1900)))
    r = cmd("--set-wallpaper", os.path.join(DESK, "beta.txt"))
    check("a file that is no picture is refused", r.startswith("error"), r)
    check("icons are still drawn over the wallpaper", item("::pc") is not None)
    cmd("--color", "#102030")
    ok = wait(lambda: not st()["wallpaper"]["loaded"], 4)
    time.sleep(0.4)
    check("--color sets a plain colour", ok and pixel(3000, 1900) == (16, 32, 48), pixel(3000, 1900))
    cmd("--color", "#000000")
    time.sleep(0.4)
    # slideshow: two plain pictures, keys through --set (Settings' Personalisation page writes the same)
    from PIL import Image
    sl = os.path.join(W, "slides")
    os.makedirs(sl, exist_ok=True)
    Image.new("RGB", (64, 36), (0, 200, 0)).save(os.path.join(sl, "a green.png"))
    Image.new("RGB", (64, 36), (200, 0, 200)).save(os.path.join(sl, "b purple.png"))
    green = lambda: pixel(3000, 1900) == (0, 200, 0)
    purple = lambda: pixel(3000, 1900) == (200, 0, 200)
    r = subprocess.run([sys.executable, DESKTOP, "--set", "wallpaper.slideshow.folder=" + sl, "wallpaper.slideshow.interval_min=1",
                        "wallpaper.style=stretch", "wallpaper.mode=slideshow"], capture_output=True, text=True)
    r = (r.returncode, r.stdout.strip(), r.stderr.strip())
    ok = wait(lambda: st()["wallpaper"].get("shown", "").endswith("a green.png") and st()["wallpaper"]["loaded"], 5)
    time.sleep(0.4)
    check("slideshow on through --set: the first picture by name, stretched", ok and green(), (r, st()["wallpaper"], pixel(3000, 1900)))
    ss = st()["wallpaper"]["slideshow_now"]
    check("... status: folder, 1 minute, next change within it", ss and ss["interval_min"] == 1 and 0 < ss["next_in_s"] <= 60, ss)
    click(empty_spot(), button=3)
    texts = menu_texts()
    check("menu: Next desktop background above Display settings while the slideshow runs",
          "Next desktop background" in texts and texts.index("Next desktop background") + 1 == texts.index("Display settings"), texts)
    menu_click("Next desktop background")
    ok = wait(lambda: st()["wallpaper"]["shown"].endswith("b purple.png") and st()["wallpaper"]["loaded"], 5)
    time.sleep(0.4)
    check("Next desktop background: the second picture", ok and purple(), (st()["wallpaper"], pixel(3000, 1900)))
    out = cmd("--next-background")
    ok = wait(lambda: st()["wallpaper"]["shown"].endswith("a green.png"), 5)
    time.sleep(0.4)
    check("--next-background: round again to the first", out == "ok" and ok and green(), (out, st()["wallpaper"]))
    check("--get reads a key", sh(sys.executable, DESKTOP, "--get", "wallpaper.slideshow.interval_min") == "1")
    r = subprocess.run([sys.executable, DESKTOP, "--set", "wallpaper.slideshow.folder=" + os.path.join(W, "nope")],
                       capture_output=True, text=True)
    check("--set refuses a folder that does not exist", r.returncode == 1 and "no such folder" in r.stderr, (r.returncode, r.stderr))
    cmd("--set-wallpaper", wall, "--style", "stretch")
    ok = wait(lambda: st()["wallpaper"]["mode"] == "picture" and st()["wallpaper"]["slideshow_now"] is None, 5)
    time.sleep(0.6)
    check("choosing a picture ends the slideshow (Background = Picture, as in Windows)", ok and pixel(3000, 1900) == (0, 0, 255),
          (st()["wallpaper"], pixel(3000, 1900)))
    click(empty_spot(), button=3)
    check("... and the menu has no Next desktop background", "Next desktop background" not in menu_texts())
    close_menus()
    # the look keys (NFUA Studio's presets): several in one --set, applied by the running desktop at once
    r = subprocess.run([sys.executable, DESKTOP, "--set", "wallpaper.image=", "wallpaper.color=#203040", "icon_size=32"],
                       capture_output=True, text=True)
    ok = wait(lambda: st()["icon_size"] == 32 and st()["wallpaper"]["mode"] == "color", 5)
    time.sleep(0.4)
    check("--set wallpaper.image= wallpaper.color icon_size: applied live in one go", r.returncode == 0 and ok
          and pixel(3000, 1900) == (32, 48, 64), (r.stderr, st()["icon_size"], pixel(3000, 1900)))
    r = subprocess.run([sys.executable, DESKTOP, "--set", "icon_size=48"], capture_output=True, text=True)
    check("... icon size back", r.returncode == 0 and wait(lambda: st()["icon_size"] == 48, 5))
    # middle_click through --set (the Performance Presets wheel's installer sets it): live at the next click
    r = subprocess.run([sys.executable, DESKTOP, "--set", "middle_click", 'echo "middle-click" >> "%s/opened.log"' % W],
                       capture_output=True, text=True)
    time.sleep(0.3)
    click(empty_spot(), button=2)
    check("--set middle_click: a middle click on the empty desktop runs it", r.returncode == 0
          and wait(lambda: "middle-click" in opened(), 3), (r.stderr, opened()))
    subprocess.run([sys.executable, DESKTOP, "--set", "middle_click="], capture_output=True)
    cmd("--color", "#000000")
    time.sleep(0.4)


def t_settings():
    cfg = os.path.join(os.environ["NFUA_DESKTOP_CONFIG_DIR"], "config.json")
    data = json.load(open(cfg))
    data["icon_size"] = 32
    json.dump(data, open(cfg, "w"))
    check("saving config.json applies at once (icon size 32)", wait(lambda: st()["icon_size"] == 32, 5), st()["icon_size"])
    open(cfg, "w").write("{ this is not json")
    s = wait(lambda: st()["config_error"] and st(), 5)
    check("a broken config.json: error shown in --status, desktop keeps running with defaults",
          bool(s) and s["icon_size"] == 48 and len(s["items"]) > 5, s and s["config_error"])
    json.dump(data, open(cfg, "w"))
    wait(lambda: st()["icon_size"] == 32, 5)
    data["icon_size"] = 48
    data["special"] = {"home": False}
    json.dump(data, open(cfg, "w"))
    check("built-in icons can be switched off in the settings", wait(lambda: item("::home") is None, 5), names())
    data.pop("special")
    json.dump(data, open(cfg, "w"))
    check("... and on again", wait(lambda: item("::home") is not None and st()["icon_size"] == 48, 5))
    check("no error left", st()["config_error"] is None, st()["config_error"])
    # the Explorer's own settings are followed, never written
    ecfg = os.environ["NFUA_EXPLORER_CONFIG"]
    before = open(ecfg).read() if os.path.exists(ecfg) else None
    edata = json.loads(before) if before else {}
    edata["show_hidden"] = True
    json.dump(edata, open(ecfg, "w"))
    check("the Explorer's 'show hidden files' is followed", wait(lambda: item(".dotfile") is not None, 6), names())
    edata["show_hidden"] = False
    json.dump(edata, open(ecfg, "w"))
    check("... both ways", wait(lambda: item(".dotfile") is None, 6))
    # the Explorer's folder icon set (key folder_icons) is followed live: the folders repaint
    if "folder_icons" in st():
        f = item("Folder A")
        side = int(st()["icon_size"] * 2) if f else 0
        grab = lambda: pixel(f["x"] - side // 2, f["y"] - side // 2, side, side).tobytes() if f else b""
        classic = grab()
        edata["folder_icons"] = "esports"
        json.dump(edata, open(ecfg, "w"))
        check("the Explorer's folder_icons = esports is followed", wait(lambda: st()["folder_icons"] == "esports", 6),
              st().get("folder_icons"))
        check("... and the folder on the desktop is drawn with the other set",
              bool(f) and wait(lambda: grab() != classic, 6))
        edata["folder_icons"] = "classic"
        json.dump(edata, open(ecfg, "w"))
        check("... and back to classic, the same pixels as before", wait(lambda: st()["folder_icons"] == "classic", 6)
              and wait(lambda: grab() == classic, 6))
    time.sleep(0.5)
    check("the desktop never writes the Explorer's settings file", json.load(open(ecfg)) == edata)
    # the Region setting (Settings app) changes how sizes and dates are written: followed at once
    from nfua_common import fmt as FMT
    rf = FMT.region_file()                  # the file the desktop under test follows (the throwaway home's)
    assert rf.startswith(W + "/") and not os.environ.get("NFUA_SHELL_REGION_FILE"), rf
    os.makedirs(os.path.dirname(rf), exist_ok=True)
    json.dump({"numbers": "en_US", "dates": "en_US"}, open(rf, "w"))
    logp = os.path.join(W, "desktop.log")
    check("a change of the Region setting is noticed at once",
          wait(lambda: "regional format changed" in open(logp).read(), 6), open(logp).read()[-600:])
    check("... and the desktop is fine after it", len(st()["items"]) > 5 and "Traceback" not in open(logp).read())


def t_icons():
    focus_desktop()
    x, y = xy("::pc")
    r = cmd("--toggle-icons")
    time.sleep(0.4)
    s = st()
    check("--toggle-icons (Alt+C) hides the icons", r == "hidden" and not s["icons_shown"], r)
    im = pixel(x - 48, y - 48, 96, 96)
    check("... nothing is drawn any more", sum(1 for px in im.getdata() if max(px) > 30) == 0)
    click((x, y))
    check("... and clicks select nothing", st()["selected"] == [], st()["selected"])
    click((x, y), button=3)
    texts = menu_texts()
    check("the desktop menu still opens (to turn them back on)", "View" in texts, texts)
    menu_click("View")
    e = menu_entry("Show desktop icons")
    check("Show desktop icons is unticked", e is not None and e["checked"] is False, e)
    menu_click("Show desktop icons")
    check("ticking it shows the icons again", wait(lambda: st()["icons_shown"], 4))
    r = cmd("--icons", "off")
    r2 = cmd("--icons", "on")
    check("--icons off / on", r == "hidden" and r2 == "shown", (r, r2))
    cfg = json.load(open(os.path.join(os.environ["NFUA_DESKTOP_CONFIG_DIR"], "config.json")))
    check("the choice is remembered", cfg.get("show_icons") is True, cfg.get("show_icons"))


def t_showdesktop():
    res = os.path.join(W, "sd.json")
    p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "target", res, "1500", "600")
    time.sleep(1.2)
    wid = sh(XDO, "search", "--name", "dndpeer target").split("\n")[0]
    check("a normal window is above the desktop", pixel(1600, 700) == (32, 80, 128), pixel(1600, 700))
    key("ctrl+alt+d")
    time.sleep(0.6)
    check("Show Desktop hides the window, the desktop stays", pixel(1600, 700) == (0, 0, 0) and
          item("::pc") is not None, pixel(1600, 700))
    act = sh("xprop", "-root", "_NET_ACTIVE_WINDOW")
    s = st()
    check("... and the desktop takes the keyboard", hex(s["window"])[2:] in act.lower() or s["active"], act)
    click(xy("::pc"))
    key("Down")
    check("keys work on the desktop while it is shown", st()["selected"] not in ([], ["::pc"]), st()["selected"])
    key("ctrl+alt+d")
    time.sleep(0.6)
    check("Show Desktop again brings the window back", pixel(1600, 700) == (32, 80, 128), pixel(1600, 700))
    sh(XDO, "windowactivate", wid)
    time.sleep(0.4)
    s = st()
    check("the desktop is never raised over a window", pixel(1600, 700) == (32, 80, 128))
    p.terminate()
    time.sleep(0.3)


def t_layouts():
    """Saved icon layouts (snapshots.py): Sort by keeps the old arrangement and offers Undo arrange
    (menu + Ctrl+Z); View has Save / Restore icon layout; Restore puts the icons back."""
    focus_desktop()
    def cells():
        return {i["id"]: tuple(i["cell"]) for i in st()["items"]}
    if st().get("auto_arrange"):
        cmd("--set", "auto_arrange=off")
    before, n0 = cells(), st()["layout_snapshots"]
    click(empty_spot(), button=3)
    menu_click("View")
    sub = wait(lambda: len(st()["menus"]) > 1 and [e["text"] for e in st()["menus"][-1]["entries"]], 3) or []
    check("View: Save icon layout..., Restore icon layout; no Undo arrange yet",
          "Save icon layout..." in sub and "Restore icon layout" in sub and "Undo arrange" not in sub, sub)
    key("Escape"); key("Escape")
    click(empty_spot(), button=3)
    menu_click("Sort by")
    wait(lambda: len(st()["menus"]) > 1, 3)
    menu_click("Size")
    moved = wait(lambda: cells() != before and st(), 5)
    check("Sort by: the icons move, the old arrangement is kept (a snapshot), Undo arrange offered",
          bool(moved) and moved["layout_snapshots"] == n0 + 1 and moved["undo_arrange"] is True,
          (moved and moved.get("layout_snapshots"), n0))
    key("ctrl+z")
    check("Ctrl+Z right after: every icon back where it was", wait(lambda: cells() == before, 5), cells())
    check("... and Undo arrange is gone", st()["undo_arrange"] is False)
    click(empty_spot(), button=3)
    menu_click("Sort by")
    wait(lambda: len(st()["menus"]) > 1, 3)
    menu_click("Size")
    wait(lambda: cells() != before, 5)
    click(empty_spot(), button=3)
    menu_click("View")
    wait(lambda: len(st()["menus"]) > 1, 3)
    menu_click("Restore icon layout")
    entries = wait(lambda: len(st()["menus"]) > 2 and [e["text"] for e in st()["menus"][-1]["entries"]], 3) or []
    check("Restore icon layout: the saved ones (newest first) and More...", entries and entries[-1] == "More..."
          and entries[0].startswith("Before"), entries)
    if entries:
        menu_click(entries[0])
    check("Restore: the icons back as they were before the last Sort by", wait(lambda: cells() == before, 5), cells())


def t_sizes():
    focus_desktop()
    before = {i["id"]: i["cell"] for i in st()["items"]}
    spot = empty_spot()
    move(*spot)
    KEYS.hold("ctrl")
    sh(XDO, "click", "4")
    KEYS.release("ctrl")
    check("Ctrl+wheel up: larger icons", wait(lambda: st()["icon_size"] == 64, 4), st()["icon_size"])
    s = st()
    cells = [tuple(i["cell"]) for i in s["items"]]
    check("... still one icon per cell, all on screen", len(set(cells)) == len(cells) and
          all(c[0] < s["grid"]["cols"] and c[1] < s["grid"]["rows"] for c in cells), cells)
    KEYS.hold("ctrl")
    sh(XDO, "click", "5")
    KEYS.release("ctrl")
    check("Ctrl+wheel down: back to 48 px", wait(lambda: st()["icon_size"] == 48, 4), st()["icon_size"])
    after = {i["id"]: i["cell"] for i in st()["items"]}
    check("the 48 px layout is exactly as it was (each size keeps its own layout)", after == before,
          {k: (before.get(k), after.get(k)) for k in after if before.get(k) != after.get(k)})


def t_storm():
    """150 files appear and vanish at once, three times: everything shows, nothing piles up,
    memory stays flat, the desktop keeps answering."""
    focus_desktop()
    base = len(names())
    rss, slow = [], 0.0
    ok_in = ok_out = cells_ok = True
    for rnd in range(3):
        for i in range(150):
            write("storm%03d.txt" % i)
        ok_in = wait(lambda: sum(1 for n in names() if n.startswith("storm")) == 150, 25) and ok_in
        t0 = time.time()
        s = st()
        slow = max(slow, time.time() - t0)
        cells = [tuple(i["cell"]) for i in s["items"]]
        cells_ok = cells_ok and len(set(cells)) == len(cells)
        for i in range(150):
            os.unlink(os.path.join(DESK, "storm%03d.txt" % i))
        ok_out = wait(lambda: not any(n.startswith("storm") for n in names()), 25) and ok_out
        rss.append(st()["health"]["rss_mb"])
    check("150 files created at once all appear", ok_in)
    check("... each in a cell of its own", cells_ok)
    check("... and all disappear again", ok_out and len(names()) == base, (len(names()), base))
    check("the desktop answers within a second with 180 icons", slow < 1.0, slow)
    check("memory stays flat over three rounds", rss[-1] - rss[0] <= 15, rss)


def t_explorerapi():
    """The pieces of the Explorer the desktop relies on are still there (run after changing the Explorer)."""
    code = ("import sys, os\n"
            "sys.path.insert(0, %r)\n"
            "os.environ['QT_QPA_PLATFORM'] = 'offscreen'\n"
            "from PyQt6.QtWidgets import QApplication\n"
            "app = QApplication([])\n"
            "import bridge\n"
            "E = bridge.EX.ExplorerWindow\n"
            "need = ['_view_context', 'run_job', 'job_finished', 'drop_files', 'set_clipboard', 'clipboard_files',\n"
            "        'copy', 'paste', 'paste_shortcut', 'delete', 'rename_selected', 'rename_entry', '_create',\n"
            "        'new_folder', 'new_text', 'show_properties', '_view_key', 'select_paths', 'selected_entries',\n"
            "        '_loaded', 'load_dir', 'reload', 'refresh', 'navigate', 'new_tab', 'open_entry', 'menu', 'act',\n"
            "        'message', 'set_view', '_remember', '_undo_actions', 'refresh_drives', 'arrange_menu',\n"
            "        'trash_empty', 'record', 'undo', 'redo', '_trash_full', 'confirm_untrusted_desktop']\n"
            "missing = [n for n in need if not hasattr(E, n)]\n"
            "for mod, names in ((bridge.EX, ['open_window', 'maybe_quit', 'make_spare', 'windows', 'JOBS', 'JobUI',\n"
            "                                'dark_palette', 'PC']),\n"
            "                   (bridge.core, ['save_config', 'load_config', 'init_async', 'run_async', 'Entry', 'icon',\n"
            "                                  'unique_path', 'open_file', 'open_terminal', '_spawn', 'FileJob',\n"
            "                                  'CFG_PATH', 'is_trusted_desktop', 'parse_desktop_entry']),\n"
            "                   (bridge.W, ['FileModel', 'DRAG_HOOK', 'STYLE', 'PropertiesDialog', '_load_thumb']),\n"
            "                   (bridge.EF, ['_arrange', 'FeatureMixin']),\n"
            "                   (bridge.XT, ['trash_dirs', 'list_trash', 'trash_size', 'empty_trash'])):\n"
            "    missing += [mod.__name__ + '.' + n for n in names if not hasattr(mod, n)]\n"
            "print('MISSING', missing)\n" % ROOT)
    out = sh(sys.executable, "-c", code, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    check("every Explorer function the desktop imports exists", "MISSING []" in out, out[-600:])


def t_altf4(proc):
    """Alt+F4 on the desktop = the "Shut Down Windows" box (the taskbar's; here a stand-in in the
    private HOME that only writes down that it was asked and stays open for 3 s)."""
    b = os.path.join(HOME, ".local", "bin")
    os.makedirs(b, exist_ok=True)
    stand_in = os.path.join(b, "nfua-taskbar")
    with open(stand_in, "w") as f:
        f.write('#!/bin/sh\necho "box $*" >> "%s/opened.log"\nsleep 3\n' % W)
    os.chmod(stand_in, 0o755)
    try:
        asked = lambda: [l for l in opened() if l.startswith("box ")]
        pid = st()["health"]["pid"]
        n0 = len(asked())
        focus_desktop()
        act = sh("xprop", "-root", "_NET_ACTIVE_WINDOW")
        s = st()
        check("a click on the empty desktop gives it the keyboard", s["active"] and hex(s["window"])[2:] in act.lower(), act)
        key("alt+F4")
        check("Alt+F4 on the desktop asks for the Shut Down Windows box",
              wait(lambda: asked()[n0:] == ["box --shutdown-dialog"], 3), asked())
        s = st()
        check("... and the desktop is still there, same process, icons shown",
              s["health"]["pid"] == pid and proc.poll() is None and item("::pc") is not None and
              pixel(*empty_spot()) is not None, s["health"])
        key("alt+F4")
        key("alt+F4")
        time.sleep(0.8)
        check("Alt+F4 again while the box is open: no second box", len(asked()) == n0 + 1, asked())
        time.sleep(3.2)
        key("alt+F4")
        check("after the box is closed Alt+F4 opens it again", wait(lambda: len(asked()) == n0 + 2, 3), asked())
        time.sleep(3.2)
        # a normal window keeps its own Alt+F4
        res = os.path.join(W, "af4.json")
        p = spawn(sys.executable, os.path.join(HERE, "dndpeer.py"), "target", res, "1500", "600")
        time.sleep(1.2)
        wid = sh(XDO, "search", "--name", "dndpeer target").split("\n")[0]
        sh(XDO, "windowactivate", wid)
        time.sleep(0.4)
        key("alt+F4")
        check("Alt+F4 in another window closes that window, no box",
              wait(lambda: p.poll() is not None, 4) and len(asked()) == n0 + 2, (p.poll(), asked()))
        if p.poll() is None:
            p.terminate()
        check("nothing was asked of the real power tools", not os.path.exists(os.path.join(W, "power-dryrun.log")))
        r = cmd("--reload")
        check("the desktop still answers its commands", r == "ok" and proc.poll() is None, r)
    finally:
        if os.path.exists(stand_in):
            os.remove(stand_in)


def t_lifecycle(proc):
    s = st()
    pid = s["health"]["pid"]
    before = {i["id"]: i["cell"] for i in s["items"]}
    out = sh(sys.executable, DESKTOP)
    check("a second copy does not start", "already running" in out, out)
    # the keeper (`launch`) beside a running desktop: it ends, and starts no xfdesktop
    fb = os.path.join(W, "bin", "fallback-desktop")
    with open(fb, "w") as f:
        f.write('#!/bin/sh\necho started >> "%s/fallback.log"\n' % W)
    os.chmod(fb, 0o755)

    def keeper():
        t0 = time.time()
        r = subprocess.run([os.path.join(ROOT, "launch")], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, NFUA_DESKTOP_FALLBACK=fb))
        return r.returncode, r.stdout.strip(), time.time() - t0, os.path.exists(os.path.join(W, "fallback.log"))
    k = keeper()
    check("the launcher beside a running desktop: 'already running', exit code 0 at once, no xfdesktop fallback",
          k[0] == 0 and "already running" in k[1] and k[2] < 5 and not k[3] and st()["pid"] == pid, k)
    from nfua_common import instance as INST
    sys.path.insert(0, ROOT)
    import wire
    check("--status is the shell-wide form: running, pid, settings, and what the desktop shows",
          s.get("running") is True and s.get("pid") == pid and set(s.get("settings") or {}) == set(LOOK_KEYS) and "items" in s
          and s.get("socket") == wire.server_path(), {k: s.get(k) for k in ("running", "pid", "settings", "socket")})
    check("the desktop holds its lifetime lock beside the socket (same name, .lock)",
          INST.lock_pid(path=wire.lock_file()) == pid and wire.lock_file() == wire.server_path()[:-5] + ".lock",
          (wire.lock_file(), INST.lock_pid(path=wire.lock_file())))
    check("PING is answered", INST.ask(wire.server_path(), "PING") == "PONG" and INST.ask(wire.server_path(), "ping") == "ok")
    rundir = os.path.dirname(wire.server_path())
    check("... and nothing under the name of before the rename in the runtime folder (audit H-29)",
          not [n for n in os.listdir(rundir) if n.startswith("win10desktop")], sorted(os.listdir(rundir)))
    r = cmd("--restart")
    time.sleep(1.0)
    ok = wait(up, 10)
    s2 = st()
    check("--restart: same process number, fresh program", ok and r == "ok" and s2["health"]["pid"] == pid and
          s2["health"]["uptime_s"] <= 5, (r, s2["health"]))
    check("... and it still holds the lock (handed to the fresh program, never free in between)",
          INST.lock_pid(path=wire.lock_file()) == pid, INST.lock_pid(path=wire.lock_file()))
    wait(lambda: len(st()["items"]) == len(before), 5)
    after = {i["id"]: i["cell"] for i in st()["items"]}
    check("icon positions survive a restart", after == before,
          {k: (before.get(k), after.get(k)) for k in set(before) | set(after) if before.get(k) != after.get(k)})
    h = st()["health"]
    check("memory under 250 MB, a handful of threads", h.get("rss_mb", 999) < 250 and h.get("threads", 99) < 40, h)
    log = open(os.path.join(W, "desktop.log")).read()
    check("no Python error in the log", "ERROR" not in log and "Traceback" not in log, log[-1500:])
    # idle = asleep: nothing ticks while nobody touches the desktop (a once-a-second timer did)
    def switches():
        with open("/proc/%d/status" % pid) as f:
            return int(next(l for l in f if l.startswith("voluntary_ctxt_switches")).split()[1])
    move(3000, 1800)
    time.sleep(9.0)                    # start-up work ends within ~6 s (one late re-read at 5 s)
    a = switches()
    time.sleep(5.0)
    woke = switches() - a
    check("idle for 5 s: the desktop does not wake up (at most 2 times)", woke <= 2, woke)
    # signals are still acted on at once, without that timer
    import signal as _signal
    logp = os.path.join(W, "desktop.log")
    n = open(logp).read().count("signal 1: reloading")
    t0 = time.time()
    os.kill(pid, _signal.SIGHUP)
    ok = wait(lambda: open(logp).read().count("signal 1: reloading") > n, 3)
    check("SIGHUP reloads within half a second", ok and time.time() - t0 < 0.9, time.time() - t0)
    r = cmd("--quit")
    gone = wait(lambda: proc.poll() is not None, 6)
    check("--quit stops it", r == "ok" and gone, (r, proc.poll()))
    check("... with exit code 0 (the launcher does not restart it)", proc.poll() == 0, proc.poll())
    # ---- not running: the shell-wide answer
    r = subprocess.run([sys.executable, DESKTOP, "--status"], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = None
    check("--status with no desktop: JSON says not running (with the theme fields), exit code 0",
          r.returncode == 0 and d is not None and set(d.pop("settings", {})) == set(LOOK_KEYS)
          and d == {"running": False, "pid": 0, "theme": "dark", "theme_which": "apps"},
          (r.returncode, r.stdout, r.stderr))
    r = subprocess.run([sys.executable, DESKTOP, "--reload"], capture_output=True, text=True)
    check("a command with no desktop: one line, exit code 1", r.returncode == 1 and "not running" in r.stderr,
          (r.returncode, r.stderr))
    check("socket and lock are given back", not os.path.exists(wire.server_path())
          and INST.lock_pid(path=wire.lock_file()) is None)
    # ---- never a second desktop: a silent copy holds the socket (taken, never answered)
    silent = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    silent.bind(wire.server_path())
    silent.listen(8)
    n = open(logp).read().count("started in")
    t0 = time.time()
    r = subprocess.run([sys.executable, DESKTOP], capture_output=True, text=True, timeout=30)
    took = time.time() - t0
    check("a start beside a silent desktop ends with a message and exit code 0 (the launcher starts nothing else)",
          r.returncode == 0 and "does not answer" in r.stdout and "not starting a second one" in r.stdout
          and took < 5, (r.returncode, r.stdout, r.stderr, took))
    check("... no second desktop was started, and the reason is in the log",
          open(logp).read().count("started in") == n and "not started: a desktop holds" in open(logp).read())
    k = keeper()
    check("the launcher beside a silent desktop: the same message, exit code 0, no retry, no xfdesktop fallback",
          k[0] == 0 and "does not answer" in k[1] and k[2] < 5 and not k[3]
          and open(logp).read().count("started in") == n and "giving up" not in open(logp).read(), k)
    r = subprocess.run([sys.executable, DESKTOP, "--status"], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {}
    check("--status beside a silent desktop: not running, with a note, exit code 0, in under 2 s",
          r.returncode == 0 and d.get("running") is False and "did not answer" in d.get("note", ""), (r.returncode, r.stdout))
    r = subprocess.run([sys.executable, DESKTOP, "--reload"], capture_output=True, text=True, timeout=30)
    check("a command to a silent desktop: exit code 1 and one line", r.returncode == 1 and "did not answer" in r.stderr,
          (r.returncode, r.stderr))
    silent.close()
    # ---- a socket file left by a killed desktop is taken over; two starts at once give one desktop
    check("the dead socket file is still there", os.path.exists(wire.server_path()))
    a, b = spawn(sys.executable, DESKTOP), spawn(sys.executable, DESKTOP)
    ok = wait(up, 12)
    wait(lambda: a.poll() is not None or b.poll() is not None, 8)
    alive = [p for p in (a, b) if p.poll() is None]
    ended = [p for p in (a, b) if p.poll() is not None]
    check("two starts at once: one desktop runs, the other ended with exit code 0",
          ok and len(alive) == 1 and len(ended) == 1 and ended[0].returncode == 0
          and st()["pid"] == alive[0].pid, ([p.poll() for p in (a, b)], ok))
    if alive:
        os.kill(alive[0].pid, _signal.SIGKILL)
        alive[0].wait()
    check("a killed desktop: its lock is free at once, its socket file stays",
          INST.lock_pid(path=wire.lock_file()) is None and os.path.exists(wire.server_path()))
    c = spawn(sys.executable, DESKTOP)
    ok = wait(up, 12)
    check("the next start takes the dead socket over", ok and st()["pid"] == c.pid)
    r = cmd("--quit")
    check("and quits cleanly", r == "ok" and wait(lambda: c.poll() is not None, 6) and c.poll() == 0, (r, c.poll()))


def t_theme():
    """Dark / light (notes/theme-mode.md, key "apps"): the menus and dialogs follow the mode,
    the wallpaper, icons and labels never do.  Runs after `lifecycle`, which leaves no desktop:
    one desktop pinned to light, then one that follows the theme FILE of the throwaway home."""
    from nfua_common import theme as TH
    if up():
        cmd("--quit", "--force")
        wait(lambda: not up(), 6)
    tf = TH.mode_file()                     # the file the desktop under test follows (the throwaway home's)
    assert tf.startswith(W + "/") and not os.environ.get("NFUA_SHELL_THEME_FILE"), tf
    if os.path.exists(tf):
        os.remove(tf)

    def hx(c):
        return "#%02x%02x%02x" % tuple(c[:3])

    def colours(rect, inset=0):
        """(background, text) inside a rectangle of the screen: the most common colour, and
        the one that contrasts most with it among those with at least 8 pixels."""
        x, y, w, h = rect
        im = pixel(x + inset, y + inset, w - 2 * inset, h - 2 * inset)
        cs = sorted(im.getcolors(1 << 22), reverse=True)
        bg = hx(cs[0][1])
        fg = max((hx(c) for n, c in cs[1:] if n >= 8), key=lambda c: TH.contrast(c, bg), default=bg)
        return bg, fg

    def light(c):
        return TH.contrast(c, "#000000") > 10

    def start(pin):
        env = dict(os.environ, NFUA_SHELL_THEME=pin)
        p = spawn(sys.executable, DESKTOP, env=env)
        assert wait(up, 12), "desktop did not start: " + open(os.path.join(W, "desktop.log")).read()[-2000:]
        wait(lambda: len(st()["items"]) >= 3, 5)
        return p

    def stop(p):
        cmd("--quit", "--force")
        wait(lambda: p.poll() is not None, 6)

    def open_menu():
        click(empty_spot(), button=3)
        return menu_entry("Refresh")

    def menu_look(mode, what):
        e = menu_entry("Refresh")
        bg, fg = colours(e["rect"], 4) if e else ("#000000", "#000000")
        check("%s: the right-click menu is %s, text contrast >= 4.5" % (what, mode),
              e is not None and light(bg) == (mode == "light") and TH.contrast(bg, fg) >= 4.5, (bg, fg))

    def dialog_look(title, mode, what, buttons):
        last = [[]]

        def ready():
            d = dialog(title, timeout=0.5)
            if not d:
                last[0] = []
                return False
            im = pixel(*d["rect"])
            face = hx(sorted(im.getcolors(1 << 22), reverse=True)[0][1])
            seen = [("window", face)]
            ok = light(face) == (mode == "light") and len(im.getcolors(1 << 22)) > 3
            for b in d["buttons"]:
                if b["text"].replace("&", "") in buttons:
                    bg, fg = colours(b["rect"], 6)
                    seen.append((b["text"], bg, fg))
                    ok = ok and light(bg) == (mode == "light") and TH.contrast(bg, fg) >= 4.5
            ok = ok and {x[0].replace("&", "") for x in seen[1:]} == set(buttons)   # each one there (Personalize has
                                                                                   # two "Custom color": background, accent)
            last[0] = seen
            return ok

        ok = wait(ready, 2.0)
        check("%s: %s is %s, button text contrast >= 4.5" % (what, title or "the dialog", mode), ok, last[0])

    def labels_white():
        """The icon labels on the wallpaper stay white in both modes."""
        r = item("beta.txt")["rect"] if item("beta.txt") and "rect" in item("beta.txt") else None
        if r is None:
            x, y = xy("beta.txt")
            r = [x - 60, y - 60, 120, 140]
        im = pixel(*r)
        return any(c[:3] == (255, 255, 255) and n >= 8 for n, c in im.getcolors(1 << 22))

    # ---- pass 1: pinned to light
    p = start("light")
    s = st()
    check("light: --status says theme light, key apps", s.get("theme") == "light" and s.get("theme_which") == "apps",
          (s.get("theme"), s.get("theme_which")))
    check("light: the icon labels on the wallpaper stay white", labels_white())
    wall = pixel(*empty_spot())
    open_menu()
    menu_look("light", "light")
    menu_click("Personalize")
    dialog_look("Personalization", "light", "light", ("Custom color", "Close"))
    click(xy("beta.txt"), button=3)
    menu_look_item = menu_entry("Properties")
    check("light: the item menu opens", menu_look_item is not None)
    menu_click("Properties")
    d = wait(lambda: next((x for x in st()["dialogs"] if x["class"] == "PropertiesDialog"), None), 4)
    dialog_look(d["title"] if d else "Properties", "light", "light", ("OK",))
    open_menu()
    shot("theme-light")
    close_menus()
    press_button("OK", d["title"] if d else None)
    press_button("Close", "Personalization")
    wait(lambda: not st()["dialogs"], 3)
    check("light: the wallpaper is the same as before the menu", pixel(*empty_spot()) == wall)
    stop(p)

    # ---- pass 2: following the file (none yet = dark), changed while a menu / a dialog is open
    p = start("")
    pid = st()["pid"]
    check("no theme file: dark", st().get("theme") == "dark", st().get("theme"))
    open_menu()
    menu_look("dark", "no file")
    before = menu_texts()
    os.makedirs(os.path.dirname(tf), exist_ok=True)
    json.dump({"apps": "light", "shell": "dark"}, open(tf, "w"))
    check("the file says light while the menu is open: followed at once", wait(lambda: st().get("theme") == "light", 5),
          st().get("theme"))
    time.sleep(0.4)
    check("... the menu is still open with the same entries", menu_texts() == before and bool(before), menu_texts())
    menu_look("light", "changed while open")
    menu_click("Personalize")
    dialog_look("Personalization", "light", "after the change", ("Custom color", "Close"))
    json.dump({"apps": "dark", "shell": "light"}, open(tf, "w"))
    check("the file says dark while Personalize is open: followed at once", wait(lambda: st().get("theme") == "dark", 5),
          st().get("theme"))
    time.sleep(0.4)
    dialog_look("Personalization", "dark", "changed while open", ("Custom color", "Close"))
    open_menu()
    menu_look("dark", "back to dark")
    shot("theme-dark")
    close_menus()
    press_button("Close", "Personalization")
    json.dump({"apps": "nonsense"}, open(tf, "w"))
    time.sleep(0.8)
    check("a value that is not a mode means dark", st().get("theme") == "dark", st().get("theme"))
    os.remove(tf)
    logt = open(os.path.join(W, "desktop.log")).read()
    check("same process all along, no error in the log, icons still there",
          st()["pid"] == pid and "Traceback" not in logt and len(st()["items"]) > 5, logt[-800:])
    check("the desktop did not write the theme file", not os.path.exists(tf))
    stop(p)


def t_taskbar():
    """Taskbar on any edge (notes/taskbar-geometry.md): the icon grid lives inside the work area
    the taskbar writes in its geometry file and re-flows when the file changes; no file = the
    grid as it always was.  A stand-in file through NFUA_TASKBAR_GEOMETRY_FILE (no real taskbar)."""
    if up():
        cmd("--quit", "--force")
        wait(lambda: not up(), 6)
    gf = os.path.join(W, "tb", "geometry.json")
    os.makedirs(os.path.dirname(gf), exist_ok=True)
    if os.path.exists(gf):
        os.remove(gf)
    env = dict(os.environ, NFUA_TASKBAR_GEOMETRY_FILE=gf)
    p = spawn(sys.executable, DESKTOP, env=env)
    assert wait(up, 12), "desktop did not start: " + open(os.path.join(W, "desktop.log")).read()[-2000:]
    wait(lambda: len(st()["items"]) >= 3, 5)
    s0 = st()
    pid = s0["pid"]
    base = (s0["grid"]["area"], s0["grid"]["key"], {i["id"]: i["cell"] for i in s0["items"]})
    if s0["grid"].get("taskbar") == "no reader":
        # a library without nfua_common.taskbar (before 0.1.24): the desktop must behave as always
        put_old = {"version": 1, "edge": "left", "workarea": [124, 0, 3716, 2160]}
        json.dump(put_old, open(gf, "w"))
        time.sleep(1.5)
        check("library without the taskbar reader: a geometry file changes nothing (grid as always)",
              (st()["grid"]["area"], st()["grid"]["key"]) == base[:2], (st()["grid"], base[:2]))
        print("note: the library has no taskbar reader yet; edge checks need nfua_common 0.1.24 or later", flush=True)
        os.remove(gf)
        cmd("--quit", "--force")
        wait(lambda: p.poll() is not None, 6)
        return
    sw, sh_ = s0["screen"] if "screen" in s0 else (3840, 2160)
    d = s0["scale"]
    mx, my = 0.0, 0.0
    try:
        m = json.load(open(os.path.join(os.environ["NFUA_DESKTOP_CONFIG_DIR"], "config.json"))).get("margin")
        if m:
            mx, my = float(m[0]), float(m[1])
    except (OSError, ValueError):
        pass
    bars = {"bottom": ([0, 2068, 3840, 92], [0, 0, 3840, 2068]),
            "top": ([0, 0, 3840, 92], [0, 92, 3840, 2068]),
            "left": ([0, 0, 124, 2160], [124, 0, 3716, 2160]),
            "right": ([3716, 0, 124, 2160], [0, 0, 3716, 2160])}

    def put(edge):
        rect, wa = bars[edge]
        g = {"version": 1, "pid": 1, "scale": 2, "monitor": [0, 0, 3840, 2160], "edge": edge, "style": "win10",
             "rect": rect, "shown_rect": rect, "autohide": {"on": False, "shown": True}, "workarea": wa}
        tmp = gf + ".tmp"
        json.dump(g, open(tmp, "w"))
        os.replace(tmp, gf)                        # one step, as the taskbar writes it
        return wa

    def inside(wa):
        s = st()
        out = [i["id"] for i in s["items"]
               if not (wa[0] <= i["frame"][0] and wa[1] <= i["frame"][1]
                       and i["frame"][0] + i["frame"][2] <= wa[0] + wa[2] and i["frame"][1] + i["frame"][3] <= wa[1] + wa[3])]
        return out

    for edge in ("bottom", "left", "top", "right"):
        wa = put(edge)
        want = [wa[0] / d + mx, wa[1] / d + my]
        ok = wait(lambda: st()["grid"].get("taskbar") == edge and
                  [round(v, 2) for v in st()["grid"]["area"][:2]] == [round(v, 2) for v in want], 5)
        s = st()
        check("taskbar at the %s: the grid moves into its work area at once" % edge, ok, (s["grid"], want))
        time.sleep(0.3)
        out = inside(wa)
        check("... every icon is inside the work area (%s)" % edge, not out, out)
        shot("taskbar-%s" % edge)
    os.remove(gf)
    check("the taskbar quits (file removed): the grid is as it always was",
          wait(lambda: (st()["grid"]["area"], st()["grid"]["key"]) == base[:2], 5), (st()["grid"], base[:2]))
    check("... and the icons are back in their cells", {i["id"]: i["cell"] for i in st()["items"]} == base[2])
    logt = open(os.path.join(W, "desktop.log")).read()
    check("same desktop process all along, no error in the log", st()["pid"] == pid and "Traceback" not in logt, logt[-800:])
    cmd("--quit", "--force")
    wait(lambda: p.poll() is not None, 6)


def t_menupos():
    """Right-click menus open where Windows opens them (the Explorer's widgets.ContextMenu):
    top-left 1 px right of and below the pointer; at the right / bottom edge the menu flips to
    the pointer's other side on that side only (Qt alone slides it along the edge), and it stays
    inside the work area.  A stand-in 96 px taskbar strut (tests/strutbar.py), 4K at 200 %."""
    own = None
    if not up():
        own = spawn(sys.executable, DESKTOP)
        assert wait(up, 12), "desktop did not start"
        wait(lambda: len(st()["items"]) >= 3, 5)
    close_menus()
    s0 = st()
    sc = s0["scale"]
    bar = spawn(sys.executable, os.path.join(HERE, "strutbar.py"), "96")
    bottom = lambda s: s["grid"]["area"][1] + s["grid"]["area"][3]
    check("the stand-in taskbar strut takes 96 px off the work area (grid ends at 1032 logical)",
          wait(lambda: bottom(st()) == 1032, 6), (st()["grid"]["area"], s0["grid"]["area"]))
    WA = (3840, 2160 - 96)
    exdir = wire.env("EXPLORER") or os.path.join(os.path.dirname(ROOT), "nfua-explorer")
    if "class ContextMenu" not in open(os.path.join(exdir, "widgets.py")).read():
        print("note: this Explorer has no widgets.ContextMenu; placement checks skipped", flush=True)
        bar.terminate()
        return

    def menu_at(p, label):
        close_menus()
        click(p, button=3, pause=0.4)
        ms = wait(lambda: st()["menus"], 3)
        if not ms:
            check(label + ": a menu opens", False, p)
            return None
        m = ms[-1]
        texts = [e["text"] for e in m["entries"]]
        check(label + ": it is the desktop's own menu", "Personalize" in texts, texts)
        return m["rect"]

    near = lambda a, b: abs(a - b) <= 1              # screen px; 1 logical px = 2 here
    inside = lambda r: r[0] >= 0 and r[1] >= 0 and r[0] + r[2] <= WA[0] and r[1] + r[3] <= WA[1]
    sp = empty_spot(left=True)                       # room to the right for the whole menu
    r = menu_at(sp, "open desktop")
    if r:
        check("open desktop: the menu's top-left is 1 px right of and below the pointer",
              near(r[0], sp[0] + sc) and near(r[1], sp[1] + sc), (r, sp))
    p = (WA[0] - 10, 700)
    r = menu_at(p, "right edge")
    if r:
        check("right edge: the menu flips left and ends at the pointer (no slide along the edge)",
              near(r[0] + r[2], p[0]) and near(r[1], p[1] + sc), (r, p))
        check("right edge: inside the work area", inside(r), r)
    p = (2400, WA[1] - 14)
    r = menu_at(p, "bottom edge (just above the taskbar)")
    if r:
        check("bottom edge: the menu flips up and ends at the pointer, x as usual",
              near(r[1] + r[3], p[1]) and near(r[0], p[0] + sc), (r, p))
        check("bottom edge: nothing over the taskbar", inside(r), r)
    p = (WA[0] - 10, WA[1] - 14)
    r = menu_at(p, "bottom-right corner")
    if r:
        check("bottom-right corner: flips on both sides, its bottom-right corner at the pointer",
              near(r[0] + r[2], p[0]) and near(r[1] + r[3], p[1]), (r, p))
        check("bottom-right corner: inside the work area", inside(r), r)
        shot("menupos-corner")
        sub = next((e for e in st()["menus"][-1]["entries"] if e["text"] == "View"), None)
        if sub:
            x, y, w, h = sub["rect"]
            move(x + w // 2, y + h // 2)
            ms = wait(lambda: len(st()["menus"]) >= 2 and st()["menus"], 3)
            sr = ms[-1]["rect"] if ms else None
            check("... its View submenu opens inside the work area as well", sr and inside(sr), sr)
            shot("menupos-corner-view")
    p = (WA[0] - 10, 300)
    r = menu_at(p, "right edge, high up")
    if r:
        shot("menupos-right")
    close_menus()
    bar.terminate()
    bar.wait(5)
    check("taskbar stand-in gone: the work area is the whole screen again",
          wait(lambda: bottom(st()) == s0["grid"]["area"][1] + s0["grid"]["area"][3], 6), st()["grid"]["area"])
    if own:
        cmd("--quit", "--force")
        wait(lambda: own.poll() is not None, 6)


def main():
    snap = real_desktop_snapshot()
    fake_bin()
    fake = FakeExplorer()
    fake.start()
    populate()
    proc = start_desktop()
    try:
        for name in ONLY:
            print("--- " + name, flush=True)
            fn = globals()["t_" + name]
            try:
                if name == "open":
                    fn(fake)
                elif name in ("lifecycle", "altf4"):
                    fn(proc)
                else:
                    fn()
            except Exception as ex:
                import traceback
                traceback.print_exc()
                check("section %s ran through" % name, False, repr(ex))
                close_menus()
                for _ in range(3):
                    if st()["dialogs"]:
                        key("Escape")
            time.sleep(0.2)
    finally:
        try:
            cmd("--quit", "--force")
        except Exception:
            pass
        for p in procs:
            try:
                p.terminate()
            except OSError:
                pass
    check("the real ~/Desktop was not touched", real_desktop_snapshot() == snap)
    bad = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed%s" % (len(results), len(bad), (": " + "; ".join(bad)) if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
