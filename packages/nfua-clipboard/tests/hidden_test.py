#!/usr/bin/env python3
"""Driver of the hidden-screen end-to-end test (run by run-hidden.sh, never on :0).

Owns the clipboard like a real app, presses Meta+V through the real kglobalacceld and the
launcher, picks items with keys/mouse and checks what the target app received on Ctrl+V.
"""

import hashlib
import json
import os
import subprocess
import sys
import time

OUT, HERE = sys.argv[1], sys.argv[2]
assert os.environ.get("DISPLAY", ":0") not in (":0", ""), "never on the real desktop"
sys.path.insert(0, HERE)

from PyQt6.QtCore import QMimeData, QUrl
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication

import run

app = QApplication(sys.argv[:1])
TARGET_LOG = os.path.join(OUT, "target.json")
XDO = "/usr/bin/xdotool"
from nfua_common.testing import keys      # real keys (never xdotool key): needs the nfua_hidden harness
results = []
timings = {"open_e2e_ms": [], "open_daemon_ms": [], "paste_after_release_ms": []}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""), flush=True)
    return ok


def sha(b):
    return hashlib.sha1(b).hexdigest()


def pump(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(0.004)
    return until() if until is not None else True


def ask(cmd, timeout=5.0):
    """Like run.ask, but keeps this process's event loop running while it waits: the
    daemon may be reading the clipboard from us at that moment."""
    import socket
    try:
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.settimeout(0.3)
        c.connect(run.server_path())
        c.sendall(cmd.encode() + b"\n")
        c.setblocking(False)
        data, end = b"", time.time() + timeout
        while not data.endswith(b"\n") and time.time() < end:
            try:
                chunk = c.recv(65536)
                if not chunk:
                    break
                data += chunk
            except BlockingIOError:
                app.processEvents()
                time.sleep(0.002)
        c.close()
        return data.decode("utf-8", "replace") if data.endswith(b"\n") else None
    except OSError:
        return None


def stats():
    r = ask("STATS")
    try:
        return json.loads(r) if r else None
    except ValueError:
        return None


def xdo(*a):
    """Mouse and window calls go to xdotool; keys go straight to nfua_common.testing.keys."""
    subprocess.run([XDO, *a], check=False)


def target_log():
    try:
        with open(TARGET_LOG) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def set_clip(md, expect_new=True):
    before = stats() or {"items": 0, "previews": []}
    app.clipboard().setMimeData(md)
    if not expect_new:
        pump(0.6)
        return stats()

    def changed():
        s = stats()
        return s and (s["previews"] != before["previews"]) and s
    pump(5, changed)
    return stats()


def open_popup():
    t = time.time()
    keys.press("super+v")
    ok = pump(5, lambda: (lambda s: s and s["visible"] and s["grabbed"] and s["shown_at"] > t)(stats()))
    s = stats()
    if ok:
        timings["open_e2e_ms"].append(round((s["shown_at"] - t) * 1000, 1))
        if s["open_ms"]:
            timings["open_daemon_ms"].append(s["open_ms"][-1])
    return ok


def find(pred):
    s = stats()
    for i, (kind, pinned, prev) in enumerate(s["previews"]):
        if pred(kind, pinned, prev):
            return i
    return -1


def paste_by_keys(idx):
    n0 = len(target_log())
    if not open_popup():
        return None
    for _ in range(idx):
        keys.press("Down")
    keys.press("Return")
    if not pump(5, lambda: len(target_log()) > n0):
        return None
    return target_log()[-1]


def activate_target():
    ids = subprocess.run([XDO, "search", "--name", "Paste target"], capture_output=True, text=True).stdout.split()
    if ids:
        xdo("windowactivate", "--sync", ids[0])
        pump(0.3)


# ----------------------------------------------------------------------------- start
tgt = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "target.py"), TARGET_LOG])
pump(3, lambda: subprocess.run([XDO, "search", "--name", "Paste target"], capture_output=True).returncode == 0)
pump(0.5)
activate_target()

# 1. cold start: no daemon yet, Meta+V runs the launcher, which starts the daemon itself
t = time.time()
keys.press("super+v")
cold = pump(15, lambda: (lambda s: s and s["visible"])(stats()))
cold_ms = (time.time() - t) * 1000
check("Meta+V with no daemon starts it and opens the flyout", cold, f"{cold_ms:.0f} ms")
print(f"     cold start: {cold_ms:.0f} ms", flush=True)
keys.press("Escape")
check("Esc closes", pump(2, lambda: not stats()["visible"]))
s0 = stats()
check("empty history at start", s0["items"] == 0, s0["previews"])

# 2. capture every kind
T_PLAIN = "Hello, clipboard!"
T_UA = "Привіт, світе! Ґанок, їжак, ще є… — «лапки» 😀"
T_BIG = "".join(f"line {i:07d} Українська абетка abcdefghijklmnopqrstuvwxyz\n" for i in range(90000))
H_RICH = "<html><body><b>Жирний</b> and <i>italic</i></body></html>"
T_RICH = "Жирний and italic"

md = QMimeData(); md.setText(T_PLAIN); set_clip(md)
md = QMimeData(); md.setText(T_UA); set_clip(md)
md = QMimeData(); md.setText(T_BIG); s = set_clip(md)
check("multi-MB text captured", s["previews"][0][2].startswith("line 0000000"), f"{len(T_BIG.encode())} bytes")
md = QMimeData(); md.setHtml(H_RICH); md.setText(T_RICH); set_clip(md)
img = QImage(3840, 2160, QImage.Format.Format_RGB32)
img.fill(QColor("#204060"))
p = QPainter(img)
for i in range(0, 3840, 64):
    p.fillRect(i, (i * 7) % 2000, 60, 150, QColor((i * 3) % 256, (i * 5) % 256, 200))
p.end()
img_hash = (lambda im: (lambda ptr: (ptr.setsize(im.sizeInBytes()), sha(bytes(ptr)))[1])(im.constBits()))(img)
md = QMimeData(); md.setImageData(img); s = set_clip(md)
check("4K picture captured", s["previews"][0][0] == "image", s["previews"][0])
FILES = [f"/home/test/Documents/file {i}.txt" for i in range(4)] + ["/home/test/Pictures/Фото.jpg"]
URIS = "".join(QUrl.fromLocalFile(f).toString(QUrl.ComponentFormattingOption.FullyEncoded) + "\r\n" for f in FILES)
GNOME = "copy\n" + "\n".join(QUrl.fromLocalFile(f).toString(QUrl.ComponentFormattingOption.FullyEncoded) for f in FILES)
md = QMimeData(); md.setData("text/uri-list", URIS.encode()); md.setData("x-special/gnome-copied-files", GNOME.encode())
md.setData("application/x-kde-cutselection", b"0"); md.setText("\n".join(FILES))
s = set_clip(md)
check("file list captured", s["previews"][0][0] == "files", s["previews"][0])
md = QMimeData(); md.setText("hunter2-password"); md.setData("x-kde-passwordManagerHint", b"secret")
s = set_clip(md, expect_new=False)
check("secret item skipped", s["last_skip"] == "secret" and not any("hunter2" in p[2] for p in s["previews"]), s["last_skip"])
md = QMimeData(); md.setText(T_PLAIN); s = set_clip(md)
check("same content again moves to the top (no duplicate)", s["items"] == 6 and s["previews"][0][2] == T_PLAIN,
      [p[2][:20] for p in s["previews"]])
print(f"     capture ms: {s['capture_ms']}", flush=True)

# screenshot of the flyout with every kind of card (hidden screen only)
open_popup()
pump(0.3)
s = stats()
shot = os.path.join(OUT, "flyout-full.png")
subprocess.run([sys.executable, os.path.join(os.environ["NFUA_COMMON"], "nfua_common", "testing", "hidden.py"), "--shot", shot], capture_output=True)
gx, gy, gw, gh = s["geometry"]
full = QImage(shot)
if not full.isNull():
    full.copy(gx * 2 - 40, gy * 2 - 40, gw * 2 + 80, gh * 2 + 80).save(os.path.join(OUT, "flyout.png"))
    os.remove(shot)
keys.press("Escape")
pump(1, lambda: not stats()["visible"])

# 3. paste each kind with the keyboard into the target window
activate_target()
# scrolling with the real mouse (the flyout holds a pointer grab)
n0 = len(target_log())
open_popup()
s = stats()
gx, gy, gw, gh = s["geometry"]
check("history long enough to scroll", s["max_scroll"] > 0, s["max_scroll"])
sx = (gx + gw - 6) * 2
xdo("mousemove", str(sx), str((gy + 46 + 20) * 2))
pump(0.2)
xdo("mousedown", "1")
for yy in range(gy + 66, gy + gh + 200, 40):
    xdo("mousemove", str(sx), str(yy * 2))
pump(0.3)
xdo("mouseup", "1")
pump(0.3)
s = stats()
check("dragging the scrollbar to the bottom scrolls to the end", s["scroll"] == s["max_scroll"], (s["scroll"], s["max_scroll"]))
cx, cy = (gx + 100) * 2, (gy + gh - 60) * 2
xdo("mousemove", str(cx), str(cy)); pump(0.1)
xdo("mousedown", "1")
for k in range(1, 9):
    xdo("mousemove", str(cx), str(cy + k * 40))
pump(0.3)
xdo("mouseup", "1")
pump(0.4)
s = stats()
check("dragging the list down scrolls back to the top", s["scroll"] == 0, (s["scroll"], s["max_scroll"]))
check("... and does not paste", len(target_log()) == n0 and s["visible"])
keys.press("Escape")
pump(1, lambda: not stats()["visible"])
# the flyout opens at the tray (bottom right until the icon was clicked), wherever the mouse is
xdo("mousemove", "100", "2000")
open_popup()
s = stats()
gx, gy, gw, gh = s["geometry"]
check("no tray click yet: flyout opens bottom right, flush on the panel / screen edge",
      gx + gw == 1920 and gy + gh == 1080, s["geometry"])
keys.press("Escape")
pump(1, lambda: not stats()["visible"])
tray_file = os.path.join(os.environ["XDG_DATA_HOME"], "nfua", "clipboard", "tray.json")
with open(tray_file, "w") as f:
    json.dump({"x": 1200, "y": 1075}, f)
open_popup()
s = stats()
gx, gy, gw, gh = s["geometry"]
check("flyout opens centred above the remembered tray icon", abs(gx + gw / 2 - 1200) <= 1 and gy + gh == 1080,
      s["geometry"])
keys.press("Escape")
pump(1, lambda: not stats()["visible"])
i = find(lambda k, p, t: t == T_UA)
d = paste_by_keys(i)
check("paste Ukrainian/emoji text", d and d.get("text_sha1") == sha(T_UA.encode()) and d["editor_tail"].endswith(T_UA[-20:]),
      d and d.get("text_head"))
i = find(lambda k, p, t: t.startswith("line 0000000"))
d = paste_by_keys(i)
check("paste 5 MB text", d and d.get("text_sha1") == sha(T_BIG.encode()) and d.get("text_len") == len(T_BIG),
      d and d.get("text_len"))
i = find(lambda k, p, t: t == T_RICH)
d = paste_by_keys(i)
check("paste rich text (html + plain)", d and "<b>Жирний</b>" in d.get("text/html", "") and d.get("text_head") == T_RICH, d)
i = find(lambda k, p, t: k == "image")
d = paste_by_keys(i)
check("paste 4K picture (pixel-identical)", d and d.get("image") == [3840, 2160, img_hash] and "image/png" in d["formats"],
      d and (d.get("image"), d["formats"][:6]))
i = find(lambda k, p, t: k == "files")
d = paste_by_keys(i)
check("paste file list (uri-list + gnome-copied-files)",
      d and d.get("text/uri-list") == URIS and d.get("x-special/gnome-copied-files") == GNOME, d)
s = stats()
check("pasted item moved to the top", s["previews"][0][0] == "files", s["previews"][0])

# 4. Meta still held while choosing: Ctrl+V only after Meta is released
n0 = len(target_log())
keys.hold("super")
keys.press("v")
pump(3, lambda: (lambda s: s and s["visible"] and s["grabbed"])(stats()))
i = find(lambda k, p, t: t == T_PLAIN)
for _ in range(i):
    keys.press("Down")
keys.press("Return")
pump(0.5)
early = len(target_log()) > n0
t_rel = time.time()
keys.release("super")
got = pump(3, lambda: len(target_log()) > n0)
d = target_log()[-1] if got else None
check("no paste while Meta is held", not early)
check("paste right after Meta is released", got and d.get("text_head") == T_PLAIN and d["t"] >= t_rel, d)
if got:
    timings["paste_after_release_ms"].append(round((stats()["pasted_at"] - t_rel) * 1000, 1))

# 5. typing filters (Ukrainian), Enter pastes the match
n0 = len(target_log())
open_popup()
keys.layouts("us,ua"); keys.type_text("світе")   # Ukrainian text needs the second layout
pump(0.4)
s = stats()
check("typing filters the list", len(s["cards"]) == 1, s["cards"])
keys.press("Return")
pump(4, lambda: len(target_log()) > n0)
d = target_log()[-1]
check("Enter pastes the filtered item", d.get("text_head") == T_UA, d.get("text_head"))

# 6. mouse: click the second card
n0 = len(target_log())
open_popup()
s = stats()
gx, gy, gw, gh = s["geometry"]
cy, ch = s["cards"][1]
expect = s["previews"][1]
xdo("mousemove", str((gx + 100) * 2), str((gy + cy + ch // 2) * 2))
xdo("click", "1")
got = pump(4, lambda: len(target_log()) > n0)
d = target_log()[-1] if got else {}
check("clicking a card pastes it", got and (d.get("text_head", "")[:20] == expect[2][:20] or
                                             (expect[0] == "image" and d.get("image"))), (expect, d.get("text_head")))

# 7. pin, delete, clear all (keyboard + menu)
open_popup()
i = find(lambda k, p, t: t == T_RICH)
for _ in range(i):
    keys.press("Down")
keys.press("Menu")
pump(2, lambda: stats()["menu_open"])
keys.press("Down"); keys.press("Down"); keys.press("Return")      # Delete, *Pin*, Clear all
pump(2, lambda: not stats()["menu_open"])
s = stats()
check("menu Pin pins the item and moves it to the top", s["previews"][0] == ["text", True, T_RICH], s["previews"][:2])
i = find(lambda k, p, t: t == T_PLAIN)
keys.press("Home")
for _ in range(i):
    keys.press("Down")
n_before = s["items"]
keys.press("Delete")
pump(2, lambda: stats()["items"] == n_before - 1)
s = stats()
check("Delete key removes the item", s["items"] == n_before - 1 and find(lambda k, p, t: t == T_PLAIN) < 0, s["previews"])
check("flyout stays open after Delete", s["visible"])
keys.press("Menu")
pump(2, lambda: stats()["menu_open"])
keys.press("Down"); keys.press("Down"); keys.press("Down"); keys.press("Return")   # Clear all
pump(2, lambda: stats()["items"] == 1)
s = stats()
check("Clear all keeps only pinned items", s["previews"] == [["text", True, T_RICH]], s["previews"])
keys.press("Escape")
pump(1, lambda: not stats()["visible"])
check("Esc closes without pasting", not stats()["visible"])

# header "Clear all" with the mouse
md = QMimeData(); md.setText("temporary one"); set_clip(md)
md = QMimeData(); md.setText("temporary two"); set_clip(md)
open_popup()
s = stats()
gx, gy, gw, gh = s["geometry"]
xdo("mousemove", str((gx + gw - 40) * 2), str((gy + 23) * 2))
xdo("click", "1")
pump(2, lambda: stats()["items"] == 1)
check("header Clear all", stats()["previews"] == [["text", True, T_RICH]], stats()["previews"])
keys.press("Escape")
pump(1, lambda: not stats()["visible"])

# 8. persistence across a daemon restart
md = QMimeData(); md.setText(T_UA); set_clip(md)
md = QMimeData(); md.setImageData(img); set_clip(md)
before = stats()["previews"]
ask("QUIT")
pump(3, lambda: stats() is None)
subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"])
pump(10, lambda: stats() is not None)
pump(0.6)
after = stats()["previews"]
check("history and pins survive a restart", after == before, (before, after))
activate_target()
d = paste_by_keys(0)
check("pinned item pastes after restart", d and d.get("text/html", "").find("<b>Жирний</b>") >= 0, d)
i = find(lambda k, p, t: k == "image")
d = paste_by_keys(i)
check("picture pastes after restart", d and d.get("image") == [3840, 2160, img_hash], d and d.get("image"))

# Insert (second shortcut) opens it too, and Enter still pastes
n0 = len(target_log())
t = time.time()
keys.press("Insert")
ok = pump(5, lambda: (lambda s: s and s["visible"] and s["grabbed"] and s["shown_at"] > t)(stats()))
check("Insert opens the flyout", ok)
keys.press("Return")
check("... and Enter pastes after it", pump(4, lambda: len(target_log()) > n0))

# 9. speed of a warm open (10 more)
for _ in range(10):
    open_popup()
    keys.press("Escape")
    pump(1, lambda: not stats()["visible"])
for k, v in timings.items():
    if v:
        vs = sorted(v)
        print(f"     {k}: n={len(v)} median={vs[len(vs) // 2]} max={vs[-1]}", flush=True)
med = sorted(timings["open_e2e_ms"])[len(timings["open_e2e_ms"]) // 2]
check("Meta+V opens in under 50 ms (median, key press to painted)", med < 50, med)

# Xfce: own D-Bus API, no KF6 libraries (run-hidden-xfce.sh sets NFUAC_XFCE=1)
if os.environ.get("NFUAC_XFCE") == "1":
    s = stats()
    check("Xfce: daemon sees the Xfce desktop", s["desktop"] == "XFCE", s["desktop"])
    check("Xfce: net.local.Clipboard D-Bus API registered", s["api_dbus"])
    maps = open(f"/proc/{s['pid']}/maps").read()
    kf = sorted({l.split()[-1].rsplit("/", 1)[-1] for l in maps.splitlines()
                  if any(k in l for k in ("KF6PlatformTheme", "KF6StatusNotifierItem", "KF6WindowSystem",
                                          "KF6GlobalAccel", "KF6ConfigGui", "KF6IconThemes"))})
    # (libKF6Archive may appear: the system's kimageformats picture codecs use it)
    check("Xfce: no KF6 theme / tray / window-system / shortcut libraries loaded", not kf, kf)

    def gdbus(method, *args, timeout=10):
        p = subprocess.Popen(["gdbus", "call", "--session", "--dest", "net.local.Clipboard", "--object-path",
                              "/Clipboard", "--method", "net.local.Clipboard." + method, *args],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pump(timeout, lambda: p.poll() is not None)
        return p.returncode, (p.stdout.read() if p.stdout else "")

    PHRASE = "Alt+N phrase через gdbus ✓"
    n0 = len(target_log())
    activate_target()
    rc, _ = gdbus("SetText", PHRASE)
    pump(0.3)
    check("SetText: clipboard holds the text when the call returns", rc == 0 and app.clipboard().text() == PHRASE,
          (rc, app.clipboard().text()[:40]))
    rc, out = gdbus("GetText")
    check("GetText", rc == 0 and PHRASE in out, out[:60])
    rc, out = gdbus("History")
    first_unpinned = [p[2] for p in stats()["previews"] if not p[1]][:1]
    check("History lists the SetText phrase as the newest unpinned item", rc == 0 and PHRASE in out
          and first_unpinned and first_unpinned[0].startswith(PHRASE[:20]), out[:80])
    rc, out = gdbus("HistoryItem", "0")
    check("HistoryItem(0)", rc == 0 and (PHRASE in out or "pinned" in out or out.strip() != "()"), out[:60])
    rc, _ = gdbus("Show")
    check("Show opens the flyout", rc == 0 and pump(3, lambda: stats()["visible"]))
    rc, _ = gdbus("Toggle")
    check("Toggle closes it", rc == 0 and pump(3, lambda: not stats()["visible"]))
    # what paste-rotation-phrase does: set via D-Bus, then Ctrl+V into the focused window
    activate_target()
    gdbus("SetText", PHRASE)
    tid = subprocess.run([XDO, "search", "--name", "Paste target"], capture_output=True, text=True).stdout.split()
    keys.press("ctrl+v", window=int(tid[0]) if tid else None)   # waits until the paste target is active
    got = pump(4, lambda: len(target_log()) > n0)
    check("set via D-Bus + Ctrl+V pastes it (Alt+N path)", got and target_log()[-1].get("text_head") == PHRASE,
          got and target_log()[-1].get("text_head"))
    pins = [p for p in stats()["previews"] if p[1]]
    rc, _ = gdbus("Clear")
    pump(1)
    check("Clear keeps only pinned items", rc == 0 and [p for p in stats()["previews"]] == pins, stats()["previews"][:3])
    # right-click menu: Copy file location of a picture saved in Screenshots
    shot_dir = os.environ.get("NFUA_CLIPBOARD_SHOT_DIR")
    if shot_dir:
        pic = QImage(1200, 700, QImage.Format.Format_RGB32); pic.fill(QColor("#3a7d44"))
        pp = QPainter(pic); pp.fillRect(100, 100, 300, 200, QColor("#ffcc00")); pp.end()
        shot = os.path.join(shot_dir, "Snip_20261114_120000_1.png"); pic.save(shot)
        md = QMimeData(); md.setImageData(pic); set_clip(md)
        pump(4)                                   # capture + the 2 s background lookup
        open_popup()
        i = find(lambda k, p, t: k == "image" and t.startswith("1200 x 700"))
        keys.press("Home")
        for _ in range(i):
            keys.press("Down")
        keys.press("Menu")
        pump(2, lambda: stats()["menu_open"])
        for _ in range(3):                        # Delete, Pin/Unpin, Copy file location
            keys.press("Down")
        keys.press("Return")
        pump(3, lambda: app.clipboard().text() == shot)
        check("menu Copy file location puts the Screenshots path on the clipboard",
              app.clipboard().text() == shot, app.clipboard().text()[:80])
        keys.press("Escape")
        pump(1, lambda: not stats()["visible"])

if os.environ.get("NFUAC_XFCE") == "1":
    RUNPY = os.path.join(HERE, "run.py")

    def cli(*args, timeout=10):
        p = subprocess.Popen([sys.executable, RUNPY, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pump(timeout, lambda: p.poll() is not None)
        return p.returncode, p.stdout.read().strip(), p.stderr.read().strip()

    cfgp = os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "clipboard", "clipboard.json")
    rc, out, _ = cli("--status")
    st = json.loads(out) if rc == 0 and out else {}
    check("--status: running, pid, items and every setting",
          st.get("running") is True and st.get("pid") == stats()["pid"] and "items" in st and "pinned" in st
          and set(st.get("settings", {})) == {"history_size", "pinned_limit", "size_budget_mb", "persistence",
                                              "excluded_apps", "position", "emoji_position"}, out[:120])
    check("--status defaults are today's behaviour", st["settings"]["history_size"] == 25
          and st["settings"]["pinned_limit"] == 100 and st["settings"]["size_budget_mb"] == 256
          and st["settings"]["persistence"] is True and st["settings"]["excluded_apps"] == [])
    rc, out, _ = cli("--get", "history_size")
    check("--get history_size", rc == 0 and out == "25", out)
    want_mode = os.environ.get("NFUA_SHELL_THEME", "dark")
    check("--status: theme fields (apps mode in force, tray glyph follows the shell)",
          st.get("theme") == want_mode and st.get("theme_which") == "apps" and st.get("tray_theme") == want_mode
          and "theme_wanted" not in st, {k: v for k, v in st.items() if k.startswith(("theme", "tray_theme"))})
    # --restart: nfua_common.restart in the harness's test mode (no systemd; the unit calls are recorded)
    from nfua_common import restart as _rs
    _rs.test_calls(clear=True)
    pid0 = stats()["pid"]
    ask("SHOW")
    pump(3, lambda: stats()["visible"])
    rc, _o, err = cli("--restart")
    check("--restart is refused while the flyout is open", rc == 1 and "open" in err and not _rs.test_calls(), err)
    ask("HIDE")
    pump(3, lambda: not stats()["visible"])
    rc, out, err = cli("--restart", timeout=40)
    s2 = stats()
    calls = _rs.test_calls(clear=True)
    starts = [c for c in calls if c["op"] == "start"]
    st1 = starts[-1] if starts else {}
    check("--restart gives a new daemon", rc == 0 and s2 and s2["pid"] != pid0, (rc, out, err))
    check("--restart: stops, then starts the fixed unit nfua-clipboard (recorded, systemd untouched)",
          [c["op"] for c in calls][-1:] == ["start"] and any(c["op"] == "stop" for c in calls)
          and all(c["unit"] == "nfua-clipboard" for c in calls) and st1.get("fixed"), str(calls)[:200])
    check("--restart: its own command line, restarted on failure, no agent variable",
          st1.get("argv", [])[-2:] == [RUNPY, "--daemon"] and st1.get("restart_on_failure")
          and not any(n.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for n in st1.get("env", [])), str(st1)[:200])
    rc, _o, err = cli("--get", "nope")
    check("--get unknown key: non-zero and a one-line reason", rc != 0 and "unknown key" in err and "\n" not in err, err)
    for k, v in (("history_size", "0"), ("history_size", "abc"), ("position", "moon"), ("nope", "1")):
        rc, _o, err = cli("--set", k, v)
        check(f"--set {k} {v} rejected, nothing written", rc != 0 and err and "\n" not in err
              and (not os.path.exists(cfgp) or k not in json.load(open(cfgp))), err)
    before = len(stats()["previews"])
    rc, _o, err = cli("--set", "history_size=40")
    check("--set KEY=VALUE form", rc == 0 and json.load(open(cfgp))["history_size"] == 40, err)
    rc, _o, err = cli("--set", "history_size=0")
    check("--set KEY=VALUE bad value rejected", rc != 0 and err and "\n" not in err, err)
    rc, _o, err = cli("--set", "history_size")
    check("--set with no value: usage reason", rc != 0 and "usage" in err, err)
    rc, _o, err = cli("--set", "history_size", "3")
    check("--set history_size 3 applies at once (history trimmed to 3 unpinned)",
          rc == 0 and pump(3, lambda: len([p for p in stats()["previews"] if not p[1]]) <= 3)
          and json.load(open(cfgp))["history_size"] == 3, err)
    check("--set saved atomically (no temp files)", not [n for n in os.listdir(os.path.dirname(cfgp)) if n.endswith(".tmp")])
    # pin / unpin from outside
    rc, _o, err = cli("--pin", "0")
    pump(0.5)
    check("--pin 0 pins the newest item", rc == 0 and stats()["previews"][0][1] is True, err)
    rc, _o, err = cli("--unpin", "0")
    pump(0.5)
    check("--unpin 0 unpins it", rc == 0 and stats()["previews"][0][1] is False, err)
    rc, _o, err = cli("--pin", "999")
    check("--pin with a bad index fails with a reason", rc != 0 and err, err)
    # excluded apps: copies made while the target window has focus are not recorded
    activate_target()
    import xutil
    cls = (xutil.window_class(xutil.active_window()) or [""])[-1]
    rc, _o, err = cli("--set", "excluded_apps", cls or "x")
    n_before = stats()["captures"]
    md = QMimeData(); md.setText("excluded-app-copy-1"); app.clipboard().setMimeData(md)
    pump(1.0)
    check("excluded app: its copy is not recorded", cls != "" and stats()["captures"] == n_before
          and not any("excluded-app-copy-1" in p[2] for p in stats()["previews"]), (cls, stats()["last_skip"]))
    cli("--set", "excluded_apps", "[]")
    md = QMimeData(); md.setText("excluded-app-copy-2"); app.clipboard().setMimeData(md)
    pump(1.0, lambda: any("excluded-app-copy-2" in p[2] for p in stats()["previews"]))
    check("after clearing the list the copy is recorded again",
          any("excluded-app-copy-2" in p[2] for p in stats()["previews"]))
    cli("--set", "history_size", "25")
    rc, out, _ = cli("--status")
    check("--set history_size 25 restores the default", json.loads(out)["settings"]["history_size"] == 25)
    # persistence off drops unpinned items at quit; pinned stay
    cli("--set", "persistence", "off")
    cli("--pin", "0")
    pump(0.5)
    npin = len([p for p in stats()["previews"] if p[1]])
    cli("--quit")
    pump(2, lambda: ask("PING", 0.3) is None)
    idx = json.load(open(os.path.join(os.environ["XDG_DATA_HOME"], "nfua", "clipboard", "index.json")))
    ents = idx.get("items", idx) if isinstance(idx, dict) else idx
    check("persistence off: only pinned items are on disk after quit", len(ents) == npin and npin >= 1, (len(ents), npin))
    rc, out, _ = cli("--status")
    check("--status with no daemon: running false, settings from the file, read-only",
          rc == 0 and json.loads(out)["running"] is False and json.loads(out)["settings"]["persistence"] is False, out[:100])
    rc, _o, err = cli("--set", "persistence", "on")
    check("--set with no daemon writes the file", rc == 0 and json.load(open(cfgp))["persistence"] is True, err)

    sni = open(os.path.join(OUT, "sni.log")).read() if os.path.exists(os.path.join(OUT, "sni.log")) else ""
    check("tray icon registered with the tray service (Qt's own SNI)", bool(sni.strip()), sni[:80])

tgt.terminate()
with open(os.path.join(OUT, "timings.json"), "w") as f:
    json.dump(timings, f)
fails = [r for r in results if not r[1]]
print(f"\n{len(results) - len(fails)}/{len(results)} passed", flush=True)
from nfua_common import testing
testing.qt_exit(1 if fails else 0)
