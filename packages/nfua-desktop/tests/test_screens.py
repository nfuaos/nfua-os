"""Screens plugged in and out (wave B1 G2b, 2026-11-27): the desktop keeps no Qt screen object of
a screen that is gone (view._watched held every screen ever seen, also the deleted ones), follows
a screen plugged in again exactly once, and still re-flows on the screens left.  Runs inside the
shell's hidden-screen harness (private Xvfb on :100 and up, never :0): a second screen is a RandR
monitor added and removed with xrandr --setmonitor / --delmonitor on that private X server only.
Private HOME and config folder.     tests/all.sh runs it as:
    nfua_hidden --app nfua-desktop --no-wm -- python3 tests/test_screens.py"""
import json, os, pwd, re, shutil, subprocess, sys, tempfile, time, traceback
disp = os.environ.get("DISPLAY", "")
m = re.fullmatch(r":(\d+)(\.\d+)?", disp)
if not m or int(m.group(1)) < 100:
    print("refused: needs the hidden test screen (:100 and up), DISPLAY=%r" % disp, flush=True)
    sys.exit(2)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-screens-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop"):
    os.makedirs(H + "/" + d)
os.makedirs(SB + "/run", mode=0o700)
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB + "/run", QT_QPA_PLATFORM="xcb",
                  QT_NO_XDG_DESKTOP_PORTAL="1", NFUA_EXPLORER_CONFIG=SB + "/excfg.json",
                  NFUA_EXPLORER_SERVER=SB + "/run/ex.sock", NFUA_DESKTOP_FENCE=H,
                  NFUA_DESKTOP_CONFIG_DIR=SB + "/dcfg")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
json.dump({"view": "details"}, open(SB + "/excfg.json", "w"))
fails, count, made = [], [0], []


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:600]), flush=True)
    if not cond:
        fails.append(name)


def xrandr(*args):
    return subprocess.run(["xrandr", "-d", disp, *args], capture_output=True, text=True, timeout=10)


def finish():
    for name in made:                     # only the monitors this test made, on the hidden screen
        xrandr("--delmonitor", name)
    shutil.rmtree(SB, ignore_errors=True)
    print("%d checks, %d failed -> %s" % (count[0], len(fails), "ALL OK" if not fails else "FAILED: " + "; ".join(fails)),
          flush=True)
    os._exit(1 if fails else 0)


from PyQt6 import sip                                    # noqa: E402
from PyQt6.QtWidgets import QApplication                 # noqa: E402
app = QApplication([])
errs = []
sys.excepthook = lambda t, v, tb: errs.append("".join(traceback.format_exception(t, v, tb)))


def pump(sec, cond=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if cond and cond():
            return True
        time.sleep(0.02)
    return bool(cond and cond())


try:
    import bridge                                        # noqa: E402
    import config as C                                   # noqa: E402
    import layout as L                                   # noqa: E402
    from view import DesktopView                         # noqa: E402
    ex_cfg = bridge.setup(app)
    settings, _err = C.load()
    host = bridge.Host(ex_cfg, H + "/Desktop")
    view = DesktopView(host, settings, L.Store(C.POSITIONS))
    view.show()
    pump(1.0)
except Exception:
    check("the desktop starts on the hidden screen", False, traceback.format_exc())
    finish()

first = app.primaryScreen()
mon = xrandr("--listmonitors").stdout
check("one screen to start with", len(app.screens()) == 1 and len(view._watched) == 1, (mon, app.screens()))
w, h = first.size().width() * first.devicePixelRatio(), first.size().height() * first.devicePixelRatio()
half = int(w // 2)
applies = [0]
real_apply = view.apply_geometry


def counted():
    applies[0] += 1
    return real_apply()


view._area_timer.timeout.disconnect()
view._area_timer.timeout.connect(counted)

for rnd in range(3):                      # plug in, unplug; three times over
    name = "NFDTEST%d" % rnd
    r = xrandr("--setmonitor", name, "%d/300x%d/170+%d+0" % (half, int(h), half), "none")
    if r.returncode == 0:
        made.append(name)
    pump(3, lambda: len(app.screens()) == 2)
    check("round %d: the second screen is there" % rnd, len(app.screens()) == 2, (r.stderr, app.screens()))
    pump(1.0)
    check("round %d: ... and followed once (geometry signals)" % rnd,
          len(view._watched) == 2 and all(not sip.isdeleted(s) for s in view._watched), view._watched)
    applies[0] = 0
    xrandr("--delmonitor", name)
    made.remove(name)
    pump(3, lambda: len(app.screens()) == 1)
    pump(1.0)
    check("round %d: unplugged: no deleted screen kept" % rnd,
          len(app.screens()) == 1 and all(not sip.isdeleted(s) for s in view._watched) and len(view._watched) == 1,
          [(s, sip.isdeleted(s)) for s in view._watched])
    check("round %d: ... and the icons re-flow on the screen left" % rnd, applies[0] >= 1, applies[0])

check("no exceptions on the way", not errs, errs[:1])
finish()
