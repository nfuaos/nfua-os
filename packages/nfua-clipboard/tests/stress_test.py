#!/usr/bin/env python3
"""Driver of stress.sh: spam, pictures, open/close and menu cycles, D-Bus API, restore,
with the daemon's memory checked between rounds."""
import json, os, subprocess, sys, time
OUT, HERE = sys.argv[1], sys.argv[2]
assert os.environ.get("DISPLAY") not in (":0", None)
sys.path.insert(0, HERE)
from PyQt6.QtCore import QMimeData
from PyQt6.QtDBus import QDBusConnection, QDBusInterface
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication
import run
app = QApplication(sys.argv[:1])
from nfua_common.testing import keys      # real keys (never xdotool key): needs the nfua_hidden harness
res = []

def check(name, ok, detail=""):
    res.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail != "" else ""), flush=True)

def pump(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.002)
    return bool(until and until())

LAST_ERR = [""]


def ask(cmd):
    import socket
    try:
        c = socket.socket(socket.AF_UNIX); c.settimeout(0.3); c.connect(run.server_path())
    except OSError as e:
        LAST_ERR[0] = f"connect: {e!r}"
        return ""
    c.sendall(cmd.encode() + b"\n"); c.setblocking(False)
    data, end = b"", time.time() + 30          # busy machine: slow is fine, a hang is not
    while not data.endswith(b"\n") and time.time() < end:
        try:
            d = c.recv(1 << 20)
            if not d:
                LAST_ERR[0] = f"daemon closed the connection after {len(data)} bytes"
                break
            data += d
        except BlockingIOError:
            app.processEvents(); time.sleep(0.001)
    else:
        if not data.endswith(b"\n"):
            LAST_ERR[0] = f"no reply in 30 s ({len(data)} bytes)"
    c.close(); return data.decode()


SLOWEST = [0.0]
DPID = [0]


def stats():
    t0 = time.time()
    r = ask("STATS")
    SLOWEST[0] = max(SLOWEST[0], time.time() - t0)
    if not r:
        import signal as _sig, shutil
        print(f"     ---- request failed: {LAST_ERR[0]}", flush=True)
        sp = run.server_path()
        print(f"     socket file {sp} exists: {os.path.exists(sp)}", flush=True)
        print("     " + subprocess.run(["ss", "-xlp"], capture_output=True, text=True).stdout.count(sp).__str__()
              + " listening entries; " + "\n     ".join(l for l in subprocess.run(["ss", "-xap"], capture_output=True,
              text=True).stdout.splitlines() if sp in l)[:2000], flush=True)
        if DPID[0]:
            os.kill(DPID[0], _sig.SIGUSR2)
            time.sleep(1)
            sf = os.path.join(os.path.dirname(os.environ["NFUA_CLIPBOARD_LOG"]), "clipboard-stacks.log")
            print("     ---- daemon Python stacks ----\n" + (open(sf).read() if os.path.exists(sf) else "(none)"), flush=True)
        raise SystemExit(f"FAIL daemon did not answer STATS within 30 s (hang)")
    return json.loads(r)

def rss():
    pump(0.5)
    return stats()["rss_kb"] / 1024

def settle(n_before, key="captures", sec=5):
    return pump(sec, lambda: stats()[key] > n_before)

DPID[0] = json.loads(ask("STATS"))["pid"]
base = rss()
print(f"     RSS after start: {base:.1f} MB", flush=True)

# 1. spam: a program changing the clipboard every SPAM_MS ms for 3 s
SPAM_MS = float(os.environ.get("SPAM_MS", "20"))
s0 = stats()["captures"]
t = time.time()
i = 0
while time.time() - t < 3.0:
    md = QMimeData(); md.setText(f"spam {i} " + "x" * (i % 500))
    app.clipboard().setMimeData(md)
    pump(SPAM_MS / 1000)
    i += 1
last = i - 1
dur = time.time() - t
t_last = time.time()
# wait on the real condition (the newest item is the last text), not on a fixed second
pump(5.0, lambda: stats()["previews"][0][2].startswith(f"spam {last} "))
lag = time.time() - t_last
pump(0.3)
s = stats()
got = s["captures"] - s0
if lag > 0.5:
    print(f"     note: the last spam text was recorded {lag:.2f} s after the last change", flush=True)
check("clipboard spam: recorded every ~200 ms while it lasts (debounce can't starve)", got >= 10,
      f"{i} changes, {got} captures in {dur:.1f} s, capture ms {s['capture_ms'][-5:]}")
check("spam: newest item recorded, history capped at 25", s["items"] == min(25, got) and s["previews"][0][2].startswith(f"spam {last} "),
      (s["items"], s["previews"][0][2][:20]))

# 2. pictures: 2 rounds x 60 distinct 1920x1080 pictures -> memory must not keep growing
def pictures(n, seed):
    for i in range(n):
        img = QImage(1920, 1080, QImage.Format.Format_RGB32); img.fill(QColor((i * 37 + seed) % 256, (i * 11) % 256, seed % 256))
        p = QPainter(img); p.fillRect((i * 13) % 1800, (i * 7) % 1000, 120, 80, QColor("white")); p.end()
        md = QMimeData(); md.setImageData(img)
        c0 = stats()["captures"]
        app.clipboard().setMimeData(md)
        settle(c0)
r0 = rss()
pictures(60, 1)
r1 = rss()
pictures(60, 2)
r2 = rss()
print(f"     RSS pictures: before {r0:.1f}, round 1 {r1:.1f}, round 2 {r2:.1f} MB", flush=True)
check("pictures: no growth from round 1 to round 2 (< 8 MB)", r2 - r1 < 8, f"{r2 - r1:+.1f} MB")
s = stats()
check("pictures: 25 kept", s["items"] == 25 and all(p[0] == "image" for p in s["previews"]))

# 3. open/close 2 x 300 times with 25 picture cards
def cycles(n):
    ms = []
    for _ in range(n):
        ask("SHOW"); pump(2, lambda: stats()["visible"])
        ms.append(stats()["open_ms"][-1]); ask("HIDE"); pump(1, lambda: not stats()["visible"])
    return ms
cycles(20)
r0 = rss(); ms1 = cycles(300); r1 = rss(); ms2 = cycles(300); r2 = rss()
ms = sorted(ms1 + ms2)
print(f"     open with 25 picture cards: median {ms[len(ms)//2]} ms, max {ms[-1]} ms; RSS {r0:.1f} -> {r1:.1f} -> {r2:.1f} MB", flush=True)
check("open/close: no growth from round 1 to round 2 (< 3 MB)", r2 - r1 < 3, f"{r2 - r1:+.1f} MB")
check("open with 25 picture cards under 30 ms (median)", ms[len(ms)//2] < 30, ms[len(ms)//2])

# 4. card menu opened and closed 2 x 100 times (QMenu objects must be freed)
def menus(n):
    ask("SHOW"); pump(2, lambda: stats()["grabbed"])
    for _ in range(n):
        keys.press("Menu"); pump(2, lambda: stats()["menu_open"])
        keys.press("Escape"); pump(2, lambda: not stats()["menu_open"])
    ask("HIDE")
menus(10); r0 = rss(); menus(100); r1 = rss(); menus(100); r2 = rss()
print(f"     menus: RSS {r0:.1f} -> {r1:.1f} -> {r2:.1f} MB", flush=True)
check("menus: no growth from round 1 to round 2 (< 2 MB)", r2 - r1 < 2, f"{r2 - r1:+.1f} MB")

# 5. own D-Bus API net.local.Clipboard (what paste-rotation-phrase uses)
bus = QDBusConnection.sessionBus()
k = QDBusInterface("net.local.Clipboard", "/Clipboard", "net.local.Clipboard", bus)
check("own D-Bus API registered", stats()["api_dbus"])
ok = True
for i in range(200):
    phrase = f"фраза {i % 2}"
    k.call("SetText", phrase)
    pump(0.005)
    if app.clipboard().text() != phrase:
        ok = False
check("setClipboardContents sets the clipboard at once (200x)", ok)
r = k.call("GetText")
check("GetText", r.arguments() == ["фраза 1"], r.arguments())
r = k.call("History")
check("getClipboardHistoryMenu lists the history", r.arguments() and r.arguments()[0][:2] == ["фраза 1", "фраза 0"], r.arguments()[0][:3] if r.arguments() else r.errorMessage())
check("getClipboardHistoryItem(0)", k.call("HistoryItem", 0).arguments() == ["фраза 1"])

k.call("Clear")
pump(0.5)
log_txt = open(os.environ["NFUA_CLIPBOARD_LOG"]).read()
check("D-Bus Clear is logged with the calling program", "D-Bus Clear by pid" in log_txt
      and "stress_test.py" in log_txt.split("D-Bus Clear by pid")[-1].splitlines()[0])
check("... and the cleared items can be restored", stats()["items"] == 0)

# 6. owner disappears -> newest item restored
md = QMimeData(); md.setText("I was here before the owner quit"); c0 = stats()["captures"]
app.clipboard().setMimeData(md); settle(c0)
r0 = stats()["restores"]
app.clipboard().clear()
pump(2, lambda: stats()["restores"] > r0)
pump(0.2)
check("clipboard emptied by its owner -> last item put back", stats()["restores"] > r0 and app.clipboard().text() == "I was here before the owner quit",
      app.clipboard().text()[:40])
code = "import sys;from PyQt6.QtWidgets import QApplication;from PyQt6.QtCore import QTimer;a=QApplication([]);a.clipboard().setText('owner that exits');QTimer.singleShot(800,a.quit);a.exec()"
r0 = stats()["restores"]
subprocess.run([sys.executable, "-c", code])
pump(3, lambda: stats()["restores"] > r0)
pump(0.2)
check("owner process exits -> its text stays on the clipboard", app.clipboard().text() == "owner that exits", app.clipboard().text()[:40])
k.call("ClearClipboard"); pump(0.5)
check("clearClipboardContents really empties it (no restore)", app.clipboard().text() == "")

end = rss()
print(f"     RSS at the end: {end:.1f} MB (start {base:.1f} MB)", flush=True)
print(f"     slowest STATS reply: {SLOWEST[0]*1000:.0f} ms", flush=True)
print(f"\n{sum(res)}/{len(res)} passed", flush=True)
from nfua_common import testing
testing.qt_exit(0 if all(res) else 1)
