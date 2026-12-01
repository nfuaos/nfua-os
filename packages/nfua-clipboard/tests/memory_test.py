#!/usr/bin/env python3
"""Driver of memory.sh: the daemon's memory with real-size pictures (4K screenshots of
~10 MB PNG each), captured, pasted back (restores) and served to another program, then
the flyout opened.  stress.sh uses solid-colour pictures that compress to a few KB, so it
never saw glibc keeping the freed multi-MB buffers (555 MB after 3.5 h, 2026-11-13).

    ROUNDS (default 4) rounds of PICS (default 8) pictures; RssAnon must stay flat."""
import json, os, random, socket, subprocess, sys, time
OUT, HERE = sys.argv[1], sys.argv[2]
assert os.environ.get("DISPLAY") not in (":0", None)
sys.path.insert(0, HERE)
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication
import run
app = QApplication(sys.argv[:1])
res = []
ROUNDS = int(os.environ.get("ROUNDS", "4"))
PICS = int(os.environ.get("PICS", "8"))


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


def ask(cmd):
    c = socket.socket(socket.AF_UNIX); c.settimeout(0.3); c.connect(run.server_path())
    c.sendall(cmd.encode() + b"\n"); c.setblocking(False)
    data, end = b"", time.time() + 30
    while not data.endswith(b"\n") and time.time() < end:
        try:
            d = c.recv(1 << 20)
            if not d:
                break
            data += d
        except BlockingIOError:
            app.processEvents(); time.sleep(0.001)
    c.close(); return data.decode()


def stats():
    return json.loads(ask("STATS"))


PID = stats()["pid"]


def anon():
    pump(3.6)                                    # the daemon trims 3 s after picture work
    for line in open(f"/proc/{PID}/status"):
        if line.startswith("RssAnon:"):
            return int(line.split()[1]) / 1024


def screenshot(seed):
    """A 4K picture with real content: noise in a third of it -> PNG of ~10 MB."""
    rnd = random.Random(seed)
    img = QImage(3840, 2160, QImage.Format.Format_RGB32)
    img.fill(QColor(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    noise = QImage(rnd.randbytes(1280 * 2160 * 4), 1280, 2160, QImage.Format.Format_RGB32)
    p = QPainter(img); p.drawImage(rnd.randrange(2560), 0, noise)
    p.fillRect(rnd.randrange(3000), rnd.randrange(2000), 400, 100, QColor("white")); p.end()
    ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG", 1)
    return bytes(ba)


t = time.time()
PNGS = [screenshot(s) for s in range(PICS)]
print(f"     {PICS} test pictures, {sum(map(len, PNGS)) / PICS / 1e6:.1f} MB PNG each "
      f"({time.time() - t:.1f} s)", flush=True)

OWNER_EXITS = ("import sys;from PyQt6.QtWidgets import QApplication;from PyQt6.QtCore import QTimer;"
               "a=QApplication([]);a.clipboard().setText(sys.argv[1]);QTimer.singleShot(400,a.quit);a.exec()")


def one_round(r):
    for i, png in enumerate(PNGS):
        # text copied in between (real use): small items that stay alive among the
        # freed picture buffers
        md = QMimeData(); md.setText(f"text {r} {i} " + "abc " * random.Random(r * 100 + i).randrange(10, 60000))
        c0 = stats()["captures"]
        app.clipboard().setMimeData(md)
        pump(5, lambda: stats()["captures"] > c0)
        ask("SHOW"); pump(0.15); ask("HIDE")
        # a new picture each time (distinct pixels), so every capture is decoded + stored
        img = QImage.fromData(png); p = QPainter(img)
        p.fillRect(0, 0, 64, 64, QColor((r * 31 + i * 7) % 256, r % 256, i % 256)); p.end()
        ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.OpenModeFlag.WriteOnly); img.save(buf, "PNG", 1)
        md = QMimeData(); md.setData("image/png", bytes(ba))
        c0 = stats()["captures"]
        app.clipboard().setMimeData(md)
        pump(15, lambda: stats()["captures"] > c0)
    # the owner of the clipboard quits -> the daemon puts the newest picture back and
    # serves it; another program then reads it as a picture
    app.clipboard().clear()
    r0 = stats()["restores"]
    pump(5, lambda: stats()["restores"] > r0)
    got = app.clipboard().image()
    for _ in range(3):                           # open / close the flyout with 25 picture cards
        ask("SHOW"); pump(0.3); ask("HIDE"); pump(0.1)
    return not got.isNull() and got.width() == 3840


base = anon()
print(f"     RssAnon after start: {base:.1f} MB", flush=True)
seen = []
for r in range(ROUNDS):
    ok = one_round(r)
    seen.append(anon())
    print(f"     round {r + 1}: RssAnon {seen[-1]:.1f} MB, restored picture read back: {ok}", flush=True)
s = stats()
check("pictures recorded", s["items"] >= min(25, PICS) and s["previews"][0][0] == "image", s["items"])
check("restored 4K picture can be read back by another program", ok)
check(f"RssAnon stays under 120 MB with 4K pictures (max {max(seen):.0f} MB)", max(seen) < 120, f"{max(seen):.1f} MB")
check("no growth from round 2 to the last round (< 25 MB)", seen[-1] - seen[1] < 25,
      f"{seen[1]:.1f} -> {seen[-1]:.1f} MB")
print(f"     malloc_trim runs: {s.get('trims')}, last {s.get('trim_ms')} ms", flush=True)
print(f"\n{sum(res)}/{len(res)} passed", flush=True)
from nfua_common import testing
testing.qt_exit(0 if all(res) else 1)
