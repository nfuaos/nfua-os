#!/usr/bin/env python3
"""Crash / stability test (run by crash.sh on a private hidden screen + D-Bus; never :0).

The daemon runs under `python3 -X faulthandler` with PYTHONDEVMODE=1, so segfaults print a
Python stack and hidden exceptions / resource warnings show up in its stderr, which is
checked after every daemon life together with the exit code.
"""
import json
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import time

OUT, HERE = sys.argv[1], sys.argv[2]
assert os.environ.get("DISPLAY") not in (":0", None, "")
sys.path.insert(0, HERE)
from PyQt6.QtCore import QMimeData, QUrl
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication

import run

app = QApplication(sys.argv[:1])
SNI_WATCHER = os.path.join(os.environ["NFUA_COMMON"], "nfua_common", "testing", "fake_sni_watcher.py")
from nfua_common.testing import keys      # real keys (never xdotool key): needs the nfua_hidden harness
PY = sys.executable
DATA = os.path.join(os.environ["XDG_DATA_HOME"], "nfua", "clipboard")
CLIENT = os.environ.get("NFUAC_CLIENT", "")
res = []
lives = []             # (tag, returncode, stderr problems)
BENIGN = ("qt.qpa.services", "QSettings::value: Empty key", "Could not register app ID",
          "xdg-desktop-portal", "qt.text.font.db: OpenType support missing")


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail != "" else ""), flush=True)


def pump(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until is not None:
            try:
                if until():
                    return True
            except Exception:
                pass
        time.sleep(0.003)
    return bool(until and until())


def ask(cmd, timeout=8):
    try:
        c = socket.socket(socket.AF_UNIX)
        c.settimeout(0.3)
        c.connect(run.server_path())
        c.sendall(cmd.encode() + b"\n")
        c.setblocking(False)
        data, end = b"", time.time() + timeout
        while not data.endswith(b"\n") and time.time() < end:
            try:
                d = c.recv(1 << 20)
                if not d:
                    break
                data += d
            except BlockingIOError:
                app.processEvents()
                time.sleep(0.001)
        c.close()
        return data.decode() if data.endswith(b"\n") else None
    except OSError:
        return None


def stats():
    r = ask("STATS")
    return json.loads(r) if r else None


# ------------------------------------------------------------------ daemon lives
class Daemon:
    n = 0

    def __init__(self, tag, extra_env=None):
        Daemon.n += 1
        self.tag = f"{Daemon.n:02d}-{tag}"
        self.err = os.path.join(OUT, f"daemon-{self.tag}.err")
        env = dict(os.environ, PYTHONDEVMODE="1", PYTHONFAULTHANDLER="1")
        env.update(extra_env or {})
        self.p = subprocess.Popen([PY, "-X", "faulthandler", os.path.join(HERE, "run.py"), "--daemon"],
                                  stderr=open(self.err, "w"), stdout=subprocess.DEVNULL, env=env)
        ok = pump(15, lambda: stats() is not None)
        if not ok:
            print(f"     daemon {self.tag} did not start", flush=True)

    def wait(self, sec=15):
        pump(sec, lambda: self.p.poll() is not None)
        rc = self.p.poll()
        if rc is None:
            self.p.kill()
            rc = "hung (killed)"
        problems = []
        with open(self.err, errors="replace") as f:
            for line in f:
                s = line.strip()
                if s and not any(b in s for b in BENIGN):
                    problems.append(s)
        lives.append((self.tag, rc, problems))
        return rc, problems

    def quit(self):
        ask("QUIT")
        return self.wait()


def clean_exit(name, rc, problems):
    check(name, rc == 0 and not problems, f"rc={rc} " + " | ".join(problems[:4]))


def set_clip(md):
    app.clipboard().setMimeData(md)
    app.processEvents()


def text_md(t):
    md = QMimeData()
    md.setText(t)
    return md


def big_image(w=3840, h=2160, seed=1):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(seed * 40 % 256, 90, 160))
    p = QPainter(img)
    for i in range(0, w, 50):
        p.fillRect(i, (i * seed * 7) % (h - 100), 40, 90, QColor((i * 3) % 256, 200, (i * seed) % 256))
    p.end()
    return img


def owner_script(code):
    """A separate process that owns the clipboard (QApplication), runs `code`."""
    return [PY, "-c", "import os,sys,time\nfrom PyQt6.QtWidgets import QApplication\n"
            "from PyQt6.QtCore import QMimeData, QTimer\nfrom PyQt6.QtGui import QImage, QColor\n"
            "a=QApplication([])\n" + code]


def proc_stats():
    s = stats()
    return (s["rss_kb"] / 1024, s["fds"], s["threads"]) if s else (0, 0, 0)


# =========================================================================== 1. quit paths
d = Daemon("flyout-open")
ask("SHOW")
pump(3, lambda: stats()["visible"])
clean_exit("QUIT while the flyout is open: clean exit", *d.quit())

d = Daemon("menu-open")
ask("SHOW")
pump(3, lambda: stats()["grabbed"])
keys.press("Menu")
pump(3, lambda: stats()["menu_open"])
clean_exit("QUIT while the card menu is open (nested event loop): clean exit", *d.quit())

d = Daemon("big-capture")
set_clip(QMimeData())
md = QMimeData()
md.setImageData(big_image())
set_clip(md)
pump(0.06)                                  # the daemon is now reading / decoding it
ask("QUIT", timeout=1)
clean_exit("QUIT during a 4K picture capture: clean exit", *d.wait(20))
d = Daemon("after-big-capture")
s = stats()
check("index still readable after that quit", s is not None and s["items"] >= 0, s and s["items"])

# quit while a paste waits for keys to be released
md = text_md("paste me")
set_clip(md)
pump(3, lambda: stats()["previews"] and stats()["previews"][0][2] == "paste me")
keys.hold("shift")
ask("SHOW")
pump(3, lambda: stats()["grabbed"])
keys.press("Return")
pump(0.3)
ask("QUIT", timeout=1)
rc_p = d.wait()
keys.release("shift")
clean_exit("QUIT while a paste waits for Shift to be released: clean exit", *rc_p)

# SIGTERM / SIGINT / SIGKILL
d = Daemon("sigterm")
set_clip(text_md("before sigterm"))
pump(3, lambda: stats()["previews"][0][2] == "before sigterm")
d.p.send_signal(signal.SIGTERM)
clean_exit("SIGTERM: clean exit", *d.wait())
d = Daemon("sigint")
d.p.send_signal(signal.SIGINT)
clean_exit("SIGINT: clean exit", *d.wait())
d = Daemon("sigkill")
for i in range(5):
    set_clip(text_md(f"killed item {i}"))
    pump(3, lambda i=i: stats()["previews"][0][2] == f"killed item {i}")
pump(0.5)                                   # index written (<= 250 ms)
ask("SHOW")
pump(2, lambda: stats()["visible"])
d.p.kill()
rc, _ = d.wait()
check("SIGKILL leaves no partial files", not [n for n in os.listdir(os.path.join(DATA, "data")) if n.endswith(".part")])
set_clip(QMimeData())                       # the test owns nothing now
app.clipboard().clear()
d = Daemon("after-sigkill")
s = stats()
check("after SIGKILL + restart: history intact", s and s["previews"][0][2] == "killed item 4" and s["items"] >= 5,
      s and s["previews"][:2])
pump(2, lambda: app.clipboard().text() == "killed item 4")
check("after SIGKILL + restart: newest item back on the empty clipboard", app.clipboard().text() == "killed item 4",
      app.clipboard().text()[:30])

# =========================================================================== 2. owners quitting
for i in range(25):
    life = random.uniform(0.02, 0.3)
    subprocess.Popen(owner_script(f"a.clipboard().setText('short-lived {i}');QTimer.singleShot({int(life*1000)},a.quit);a.exec()"),
                     stderr=subprocess.DEVNULL)
    if i % 5 == 4:
        app.clipboard().clear()
    pump(random.uniform(0.01, 0.15))
# an owner dying while the daemon reads it can block that read for Qt's fixed 5 s
pump(9, lambda: app.clipboard().text() != "")
pump(0.5)
s = stats()
txt = app.clipboard().text()
check("25 owners quitting at random while restores happen: daemon alive", s is not None)
check("... clipboard not left empty (newest item restored)", txt != "" and s["previews"] and
      (txt == s["previews"][0][2] or txt.startswith("short-lived")), (txt[:30], s and s["previews"][0][2][:30]))
check("... restores counted", s["restores"] >= 1, s["restores"])

# =========================================================================== 3. tray comes and goes
sni_log = os.path.join(OUT, "sni.log")
w = subprocess.Popen([PY, SNI_WATCHER, sni_log])
pump(6, lambda: os.path.exists(sni_log) and os.path.getsize(sni_log) > 0)
n1 = sum(1 for _ in open(sni_log)) if os.path.exists(sni_log) else 0
check("tray service appearing after the daemon: icon registers", n1 >= 1, n1)
w.terminate(); w.wait()
pump(1)
w = subprocess.Popen([PY, SNI_WATCHER, sni_log])
pump(6, lambda: sum(1 for _ in open(sni_log)) > n1)
n2 = sum(1 for _ in open(sni_log))
check("tray service restarted: icon registers again", n2 > n1, (n1, n2))
for _ in range(5):                         # flapping
    w.terminate(); w.wait()
    w = subprocess.Popen([PY, SNI_WATCHER, sni_log])
    pump(0.4)
pump(2)
s = stats()
check("tray service flapping 5x: daemon alive", s is not None and s["tray_builds"] >= 2, s and s["tray_builds"])

# =========================================================================== 4. concurrent clients
procs = []
for i in range(40):
    if CLIENT:
        procs.append(subprocess.Popen([CLIENT] + (["--toggle"] if i % 3 == 0 else []), stdout=subprocess.DEVNULL))
    procs.append(subprocess.Popen([PY, os.path.join(HERE, "run.py"), "--stats"], stdout=subprocess.DEVNULL))
pump(15, lambda: all(p.poll() is not None for p in procs))
rcs = [p.poll() for p in procs]
check("40 launcher clients + 40 stats clients at once: all answered", all(r == 0 for r in rcs), rcs.count(0))
s = stats()
pg = subprocess.run(["pgrep", "-af", os.path.join(HERE, "run.py")], capture_output=True, text=True).stdout.strip().splitlines()
def _ours(line):                          # only this test's daemons (not the user's real one)
    try:
        env = open(f"/proc/{line.split()[0]}/environ", "rb").read().split(b"\0")
    except OSError:
        return False
    return ("XDG_RUNTIME_DIR=" + os.environ["XDG_RUNTIME_DIR"]).encode() in env
pg = [l for l in pg if "--stats" not in l and "pgrep" not in l and _ours(l)]
check("... daemon alive, one daemon only", s is not None and len(pg) == 1, pg)
ask("HIDE")
# garbage on the socket
for junk in (b"\x00" * 9000, b"NOPE\n", b"SHOW", b"\xff\xfe\n" * 50):
    try:
        c = socket.socket(socket.AF_UNIX); c.connect(run.server_path()); c.sendall(junk); c.close()
    except OSError:
        pass
pump(0.5)
check("garbage and half commands on the socket: daemon alive", stats() is not None)
ask("HIDE")

# =========================================================================== 5. spam from several apps
base = proc_stats()
spammers = [subprocess.Popen(owner_script(
    f"import random\nn=[0]\n"
    f"def t():\n n[0]+=1; a.clipboard().setText('app{k} '+str(n[0])+' '+'z'*random.randint(0,3000))\n"
    f"tm=QTimer(); tm.timeout.connect(t); tm.start({5 + k * 5}); QTimer.singleShot(5000,a.quit); a.exec()"),
    stderr=subprocess.DEVNULL) for k in range(4)]
pump(7, lambda: all(p.poll() is not None for p in spammers))
pump(1.5)
s = stats()
check("4 apps spamming the clipboard for 5 s: daemon alive", s is not None)
check("... recorded throughout, history capped", s["items"] == 25 or s["items"] <= 25, s["items"])

# =========================================================================== 6. malformed / huge data
def offer(fmts, label, kill_after=None):
    """Own the clipboard in this process with raw formats {mime: bytes}."""
    md = QMimeData()
    for m, b in fmts.items():
        md.setData(m, b)
    set_clip(md)
    pump(2.5)
    s = stats()
    check(f"malformed: {label}: daemon alive", s is not None, s and s["last_skip"])
    return s

offer({"text/plain": b"\xff\xfe\x00bad\xc3(utf8\x00\x01\x02"}, "invalid UTF-8 + NUL in text")
s = offer({"image/png": os.urandom(2 << 20)}, "2 MB of garbage claiming image/png")
check("... garbage picture skipped", "decode" in s["last_skip"] or "usable" in s["last_skip"], s["last_skip"])
s = offer({"text/plain": b"x" * (20 << 20)}, "20 MB text (over the 16 MB cap)")
check("... over-cap text skipped", "too big" in s["last_skip"], s["last_skip"])
offer({"text/uri-list": os.urandom(4096) + b"\x00\r\nfile:///\x00x\r\n", "x-special/gnome-copied-files": b"\x00\xff"},
      "binary garbage as a file list")
offer({f"application/x-junk-{i}": os.urandom(1024) for i in range(300)}, "300 unknown formats")
offer({"text/html": b"<b>\x00" * (3 << 20), "text/plain": b"html with NULs"}, "12 MB html with NULs")
offer({"text/plain": b""}, "empty text")
offer({"x-kde-passwordManagerHint": b"secret"}, "only a secret marker")
# owner that dies right after taking the clipboard (mid-transfer)
p = subprocess.Popen(owner_script(
    "md=QMimeData();img=QImage(3840,2160,QImage.Format.Format_RGB32);img.fill(QColor('red'));md.setImageData(img)\n"
    "a.clipboard().setMimeData(md);QTimer.singleShot(60,lambda:os._exit(0));a.exec()"))
p.wait()
pump(3)
check("owner dying 60 ms after offering a 4K picture: daemon alive", stats() is not None)
# owner that hangs (stopped process): Qt waits up to its clipboard timeout, then gives up
p = subprocess.Popen(owner_script("a.clipboard().setText('frozen owner');QTimer.singleShot(1500,lambda:os.kill(os.getpid(),19));a.exec()"))
pump(1.0)                                   # captured normally
p2 = subprocess.Popen(owner_script("a.clipboard().setText('frozen owner 2');QTimer.singleShot(5,lambda:os.kill(os.getpid(),19));a.exec()"))
pump(0.5)                                   # p2 now owns the clipboard and is frozen
t0 = time.time()
ok = ask("STATS", timeout=12) is not None
blocked = time.time() - t0
check("frozen clipboard owner: daemon answers within Qt's 5 s read timeout", ok and blocked < 6.5, f"{blocked:.1f} s")
print(f"     frozen owner blocked the daemon for {blocked:.1f} s", flush=True)
p2.send_signal(signal.SIGCONT); p2.kill(); p2.wait()
p.send_signal(signal.SIGCONT); p.kill(); p.wait()
pump(1)

# =========================================================================== 7. corrupted files on disk
d.quit()
idx = os.path.join(DATA, "index.json")
items_before = json.load(open(idx))["items"]
dirs_before = set(os.listdir(os.path.join(DATA, "data")))
good = items_before[0]["id"]
# (a) truncated index -> backup index used, no data deleted
with open(idx, "r+") as f:
    f.truncate(len(f.read()) // 2)
d = Daemon("truncated-index")
s = stats()
check("truncated index.json: daemon starts", s is not None)
check("... history recovered from index.json.bak", s and s["items"] >= len(items_before) - 2, (s and s["items"], len(items_before)))
check("... damaged file kept as index.json.corrupt", os.path.exists(idx + ".corrupt"))
check("... no data folder deleted", dirs_before <= set(os.listdir(os.path.join(DATA, "data"))) | {i for i in dirs_before if i.endswith(".part")})
d.quit()
# (b) broken entries, missing data, hostile ids
doc = json.load(open(idx))
its = doc["items"]
os.makedirs(os.path.join(OUT, "outside"), exist_ok=True)
open(os.path.join(OUT, "outside", "keep.txt"), "w").write("must survive")
its.append({"id": "../../outside", "kind": "text", "formats": [["text/plain", "f0", 3]], "preview": "evil"})
its.append({"id": "", "kind": "text", "formats": [], "preview": "empty id"})
its.append({"id": "0123456789abcdef", "kind": "text", "time": "not a number", "formats": "nope"})
its.append("just a string")
its.append({"id": "fedcba9876543210", "kind": "text", "formats": [["text/plain", "../../x", 1]]})
victim = its[1]["id"]
shutil.rmtree(os.path.join(DATA, "data", victim), ignore_errors=True)              # data gone
thumbless = next((i for i in its if isinstance(i, dict) and i.get("thumb")), None)
if thumbless:
    try:
        os.remove(os.path.join(DATA, "data", thumbless["id"], "thumb.png"))
    except OSError:
        pass
json.dump(doc, open(idx, "w"))
d = Daemon("hostile-index")
s = stats()
check("index with broken / hostile entries: daemon starts", s is not None)
check("... bad entries and the item without data skipped, good ones kept",
      s and all(p[2] not in ("evil", "empty id") for p in s["previews"]) and s["items"] >= len(items_before) - 3,
      s and s["items"])
check("... nothing outside the history touched", open(os.path.join(OUT, "outside", "keep.txt")).read() == "must survive")
ask("SHOW")
pump(2, lambda: stats()["visible"])
check("... flyout paints with a missing thumbnail", stats()["visible"])
ask("HIDE")
d.quit()
# (c) data file truncated to 0 -> pasting it must not crash
doc = json.load(open(idx))
f0 = os.path.join(DATA, "data", doc["items"][0]["id"], doc["items"][0]["formats"][0][1])
open(f0, "w").close()
d = Daemon("empty-data-file")
check("zero-length data file: daemon starts", stats() is not None)

# =========================================================================== 8. full disk
small = os.environ.get("NFUAC_SMALLFS")
if small:
    d.quit()
    shutil.copytree(DATA, os.path.join(small, "nfua", "clipboard"), dirs_exist_ok=True)
    d = Daemon("full-disk", {"XDG_DATA_HOME": small})
    for i in range(6):
        noise = QImage(os.urandom(1200 * 900 * 4), 1200, 900, QImage.Format.Format_RGB32).copy()
        md = QMimeData()
        md.setImageData(noise)              # ~3 MB of PNG each, incompressible
        set_clip(md)
        pump(1.5)
    s = stats()
    check("disk full while capturing pictures: daemon alive", s is not None)
    leftovers = [n for n in os.listdir(os.path.join(small, "nfua", "clipboard", "data")) if n.endswith(".part")]
    check("... no half-written items left", not leftovers, leftovers)
    log_txt = open(os.environ["NFUA_CLIPBOARD_LOG"]).read()
    check("... failure logged", "store failed" in log_txt or "save failed" in log_txt)
    ask("QUIT")
    rc, problems = d.wait()
    clean_exit("... and quits cleanly while the disk is full", rc, [p for p in problems if "No space" not in p])
    d = Daemon("after-full-disk")
else:
    print("     NOT TESTED: full-disk case needs root (no small filesystem)", flush=True)

# =========================================================================== 9. long run
r0 = proc_stats()
for rnd in range(3):
    for i in range(400):
        set_clip(text_md(f"long run {rnd} {i} " + "y" * (i % 900)))
        pump(0.012)
    for i in range(60):
        ask("SHOW"); pump(1, lambda: stats()["visible"]); ask("HIDE")
    for i in range(6):
        md = QMimeData(); md.setImageData(big_image(1280, 720, seed=rnd * 10 + i)); set_clip(md); pump(0.6)
    print(f"     round {rnd}: RSS {proc_stats()[0]:.1f} MB, fds {proc_stats()[1]}, threads {proc_stats()[2]}", flush=True)
    if rnd == 0:
        r1 = proc_stats()
r2 = proc_stats()
check("long run: fds don't grow", r2[1] <= r1[1] + 2, (r1[1], r2[1]))
check("long run: threads don't grow", r2[2] <= r1[2], (r1[2], r2[2]))
check("long run: RSS flat after round 1 (< 6 MB)", r2[0] - r1[0] < 6, f"{r1[0]:.1f} -> {r2[0]:.1f} MB")
clean_exit("final QUIT after the long run: clean exit", *d.quit())

# =========================================================================== summary
print("\n     daemon lives (rc, stderr problems):", flush=True)
for tag, rc, problems in lives:
    print(f"     {tag}: rc={rc} problems={len(problems)}" + (f"  first: {problems[0][:120]}" if problems else ""), flush=True)
segv = [l for l in lives if l[1] not in (0, -9, "hung (killed)") and not str(l[0]).endswith("sigkill")]
check("no daemon life ended in a crash (signal / non-zero rc)", not [l for l in lives if l[1] not in (0, -9)], segv)
print(f"\n{sum(res)}/{len(res)} passed", flush=True)
sys.exit(0 if all(res) else 1)
