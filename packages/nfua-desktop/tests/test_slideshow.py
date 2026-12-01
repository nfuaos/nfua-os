"""Wallpaper slideshow logic (slideshow.py) and the background keys (deskhooks.py, config.py):
order, shuffle rounds, the state file across a restart, the full-screen pause, an emptied
folder, settings changes; `--get / --set` with no desktop running.  Offscreen, private HOME and
settings folder, a fake clock, no real desktop.        python3 tests/test_slideshow.py"""
import json, os, subprocess, sys, tempfile, time
SB = tempfile.mkdtemp(prefix="w10d-ss-", dir=os.path.expanduser("~/.cache"))
H = SB + "/home"
for d in (".config", ".cache"):
    os.makedirs(H + "/" + d)
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
os.environ.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB,
                  QT_QPA_PLATFORM="offscreen", NFUA_DESKTOP_CONFIG_DIR=SB + "/cfg", NFUA_DESKTOP_SERVER=SB + "/none.sock")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: F401  (finds the library)
wire.setup()
import config as C, deskhooks as HK, slideshow as SS
from PyQt6.QtCore import QCoreApplication
app = QCoreApplication([])
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)


def touch(*parts):
    p = os.path.join(SB, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write(b"x")
    return p


# ---- folder listing
F = os.path.join(SB, "pics")
b, a, c = touch("pics", "b.jpg"), touch("pics", "A.png"), touch("pics", "sub", "c.webp")
touch("pics", "notes.txt"), touch("pics", ".hidden.jpg"), touch("pics", ".dot", "d.jpg")
touch("pics", "1", "2", "3", "4", "deep.jpg")
check("pictures: by name, subfolders, no text / hidden / too deep", SS.pictures(F) == [a, b, c], SS.pictures(F))
check("pictures of a missing folder: none", SS.pictures(F + "/nope") == [] and SS.pictures("") == [])

# ---- modes and settings
check("mode: auto picture / colour", SS.mode_of({"image": "/x"}) == "picture" and SS.mode_of({"image": ""}) == "color")
check("mode: explicit wins", SS.mode_of({"image": "/x", "mode": "slideshow"}) == "slideshow"
      and SS.mode_of({"image": "/x", "mode": "color"}) == "color")
check("settings: bad values = defaults, interval clamped",
      SS.settings_of({"slideshow": {"folder": 5, "interval_min": 99999, "shuffle": "yes"}}) ==
      {"folder": "", "interval_min": 1440, "shuffle": False})


class Clock:
    t = 1_000_000.0

    def __call__(self):
        return self.t


clock, FS = Clock(), [False]
state = os.path.join(SB, "state.json")


def show(**kw):
    s = SS.Slideshow(state_path=state, clock=clock, fullscreen=lambda: FS[0])
    got = []
    s.changed.connect(got.append)
    return s, got


def wp(**ss):
    return {"image": "", "mode": "slideshow", "slideshow": dict({"folder": F, "interval_min": 10, "shuffle": False}, **ss)}


s, got = show()
s.apply(wp())
check("on: the first picture by name at once", got == [a], got)
check("... next change in 10 minutes", abs(s.timer.remainingTime() - 600_000) < 2000, s.timer.remainingTime())
check("... state file written", json.load(open(state))["current"] == a)
s.apply(wp())
check("same settings again: nothing happens", got == [a])
clock.t += 600
s._due()
check("due: next by name", got[-1] == b, got)
FS[0] = True
clock.t += 600
s._due()
check("full screen on top: no change, looked at again in 30 s", got[-1] == b and s.waiting_fullscreen
      and abs(s.timer.remainingTime() - 30_000) < 2000, (got, s.timer.remainingTime()))
check("... status says so", s.status()["waiting_fullscreen"] is True)
FS[0] = False
s._due()
check("full screen gone: the change comes", got[-1] == c and not s.waiting_fullscreen, got)
s.next()
check("after the last: round again", got[-1] == a, got)
clock.t += 120
s.apply(wp(interval_min=1))
check("interval changed: same picture, re-timed from when it came", got[-1] == a and len(got) == 4
      and s.timer.remainingTime() <= 1000 + 50, (got, s.timer.remainingTime()))
s.timer.stop()

# ---- a restart goes on where it was
clock.t += 5
s2, got2 = show()
s2.apply(wp(interval_min=1))
check("restart: the same picture, not the first again", got2 == [a] or (got2 == [a] and s2.current == a), got2)
s2.next()
clock.t += 10
s3, got3 = show()
s3.apply(wp(interval_min=1))
check("restart: keeps the picture shown last (b) and the time left (~50 s)", got3 == [b]
      and 45_000 <= s3.timer.remainingTime() <= 51_000, (got3, s3.timer.remainingTime()))
s2.timer.stop()

# ---- shuffle: each picture once per round, never the same twice in a row
s4, got4 = show()
s4.apply(wp(shuffle=True))
for _ in range(8):
    s4.next()
rounds = [got4[1:4], got4[4:7]]
check("shuffle: every picture once per round", all(sorted(r) == sorted([a, b, c]) for r in rounds), got4)
check("shuffle: never the same one twice in a row", all(x != y for x, y in zip(got4, got4[1:])), got4)
s4.timer.stop()

# ---- a picture removed, the folder emptied, slideshow off
s5, got5 = show()
s5.apply(wp())
cur = s5.current
os.remove(b)
s5.current = b
s5.next()
check("the shown picture was deleted: the one after it by name", got5[-1] == c, got5)
for p in (a, c):
    os.remove(p)
s5.next()
check("folder without pictures: no picture (plain colour)", got5[-1] == "" and s5.timer.isActive(), got5)
s5.apply({"image": "", "mode": "color"})
check("mode colour: slideshow stops", s5.cfg is None and not s5.timer.isActive() and s5.status() is None)

# ---- config.py and deskhooks.py
C.write_json(C.CONFIG, {"wallpaper": {"mode": "movie"}})
_cfg, err = C.load()
check("config: a bad mode is an error (defaults in force)", err and "wallpaper.mode" in err, err)
C.write_json(C.CONFIG, {"wallpaper": {"slideshow": {"interval_min": 0}}})
check("config: interval 0 is an error", "wallpaper.slideshow" in (C.load()[1] or ""))
os.remove(C.CONFIG)
cfg, err = C.load()
check("config defaults: mode \"\", slideshow off", not err and cfg["wallpaper"]["mode"] == ""
      and cfg["wallpaper"]["slideshow"] == {"folder": "", "interval_min": 30, "shuffle": False}, cfg["wallpaper"])
check("hooks: flatten / nest round trip", HK.nest(HK.flatten(cfg))["wallpaper"]["slideshow"] == cfg["wallpaper"]["slideshow"]
      and set(HK.flatten(cfg)) == set(HK.KEYS), HK.flatten(cfg))

touch("pics", "e.png")
run = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "desktop.py"), *a], capture_output=True, text=True)
r = run("--set", "wallpaper.mode=slideshow", "wallpaper.slideshow.folder=" + F, "wallpaper.slideshow.shuffle=on")
saved = json.load(open(C.CONFIG))
check("--set with no desktop running writes the file (nested)", r.returncode == 0 and saved["wallpaper"]["mode"] == "slideshow"
      and saved["wallpaper"]["slideshow"]["folder"] == F and saved["wallpaper"]["slideshow"]["shuffle"] is True, (r, saved))
r = run("--get", "wallpaper.slideshow.shuffle")
check("--get with no desktop running", r.returncode == 0 and r.stdout.strip() == "true", r)
for bad in (["wallpaper.slideshow.interval_min=0"], ["wallpaper.mode=movie"], ["wallpaper.slideshow.folder=" + F + "/nope"],
            ["wallpaper.style=zoom"], ["show_icons=off"]):
    r = run("--set", *bad)
    check("--set refused: %s" % bad[0], r.returncode == 1 and json.load(open(C.CONFIG)) == saved, (r.returncode, r.stderr))
r = run("--status")
st = json.loads(r.stdout)
check("--status lists the keys", set(st["settings"]) == set(HK.KEYS) and st["settings"]["wallpaper.mode"] == "slideshow", st.get("settings"))

# ---- the look keys NFUA Studio's presets use
pic = touch("wall.png")
r = run("--set", "wallpaper.image=" + pic, "wallpaper.color=#102030", "icon_size=96", "label.font=Sans",
        "label.size_pt=10.5", "label.shadow=off", "label.lines=3", "margin=4,8")
saved = json.load(open(C.CONFIG))
cfg, err = C.load()
check("look keys in one --set (not running): written, valid", r.returncode == 0 and not err and cfg["wallpaper"]["image"] == pic
      and cfg["wallpaper"]["color"] == "#102030" and cfg["icon_size"] == 96 and cfg["label"]["size_pt"] == 10.5
      and cfg["label"]["shadow"] is False and cfg["label"]["lines"] == 3 and cfg["margin"] == [4, 8], (r.stderr, err, saved))
check("a picture set = Background Picture (slideshow ends), recent list updated",
      cfg["wallpaper"]["mode"] == "picture" and cfg["wallpaper_history"][0] == pic, cfg["wallpaper"])
check("other label keys kept", cfg["label"]["font"] == "Sans" and cfg["label"]["line_height"] == 16)
r = run("--set", "wallpaper.image=")
check("wallpaper.image \"\" = Solid colour", r.returncode == 0 and C.load()[0]["wallpaper"]["mode"] == "color", r.stderr)
keep = json.load(open(C.CONFIG))
for bad in (["wallpaper.image=" + touch("notes.md")], ["wallpaper.image=" + SB + "/none.png"], ["wallpaper.color=red"],
            ["icon_size=4"], ["label.lines=9"], ["margin=-1,0"], ["icon_size=64", "label.size_pt=99"]):
    r = run("--set", *bad)
    check("look key refused, nothing written: %s" % " ".join(bad)[-40:], r.returncode == 1 and json.load(open(C.CONFIG)) == keep,
          (r.returncode, r.stderr))
r = run("--set", "label.font=")
check('label.font "" = the shell\'s interface font role (wave B2: no family by default)',
      r.returncode == 0 and C.load()[0]["label"]["font"] == "", r.stderr)
r = run("--set", "middle_click", "nfua-presets --wheel")
check("--set middle_click (a command with spaces)", r.returncode == 0 and C.load()[0]["middle_click"] == "nfua-presets --wheel", r.stderr)
r = run("--get", "middle_click")
check("--get middle_click", r.returncode == 0 and json.loads(r.stdout) == "nfua-presets --wheel", r)
r = run("--set", "middle_click=")
check("--set middle_click= puts it back to nothing", r.returncode == 0 and C.load()[0]["middle_click"] == "", r.stderr)
r = run("--set", "middle_click", "a\nb")
check("--set middle_click refuses two lines", r.returncode == 1, r)
r = run("--get", "margin")
check("--get margin", r.returncode == 0 and json.loads(r.stdout) == [4, 8], r)

import shutil
shutil.rmtree(SB, ignore_errors=True)
print("%d checks, %s" % (count[0], "ALL OK" if not fails else "%d FAILED" % len(fails)), flush=True)
from nfua_common import testing  # noqa: E402
testing.qt_exit(1 if fails else 0)
