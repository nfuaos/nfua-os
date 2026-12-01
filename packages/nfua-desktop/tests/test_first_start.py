"""A fresh account's first start, end to end (NFUA OS M3 W-DEFAULTS): the real desktop.py in a
fresh HOME with a stand-in distro picture, a stand-in menu folder holding nfua-install.desktop and a
stand-in xfconf-query with an empty xfce4-desktop channel (never the real xfconfd):
  - the desktop answers --status with the distro picture as its background;
  - the App Installer launcher is a file on the Desktop and an icon of the desktop;
  - config.json gets no black background written over the default;
  - a second start (the user deleted the shortcut) does not bring it back.
Runs inside the shell's hidden-screen harness (private Xvfb on :100 and up, never :0); private HOME
and config folder.   tests/all.sh runs it as:
    nfua_hidden --app nfua-desktop --no-wm -- python3 tests/test_first_start.py"""
import json, os, pwd, re, shutil, subprocess, sys, tempfile, time
disp = os.environ.get("DISPLAY", "")
m = re.fullmatch(r":(\d+)(\.\d+)?", disp)
if not m or int(m.group(1)) < 100:
    print("refused: needs the hidden test screen (:100 and up), DISPLAY=%r" % disp, flush=True)
    sys.exit(2)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-first-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop"):
    os.makedirs(H + "/" + d)
os.makedirs(SB + "/run", mode=0o700)
os.makedirs(SB + "/bin")
os.makedirs(SB + "/data/applications")
XQ = SB + "/bin/xfconf-query"             # an empty xfce4-desktop channel (a fresh account)
with open(XQ, "w") as f:
    f.write("#!/bin/sh\nexit 0\n")
os.chmod(XQ, 0o755)
ENTRY = ("[Desktop Entry]\nType=Application\nName=App Installer\nExec=nfua-install %f\nIcon=nfua-install\n"
         "Categories=System;PackageManager;Settings;\n")
with open(SB + "/data/applications/nfua-install.desktop", "w") as f:
    f.write(ENTRY)
PIC = SB + "/nfua-crimson-chevron-4k.jpg"
CFG = SB + "/dcfg"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB + "/run", QT_QPA_PLATFORM="xcb",
                  QT_NO_XDG_DESKTOP_PORTAL="1", NFUA_EXPLORER_CONFIG=SB + "/excfg.json",
                  NFUA_EXPLORER_SERVER=SB + "/run/ex.sock", NFUA_DESKTOP_FENCE=H,
                  NFUA_DESKTOP_CONFIG_DIR=CFG, NFUA_DESKTOP_LOG=SB + "/desktop.log",
                  NFUA_DESKTOP_DEFAULT_PICTURE=PIC, XDG_DATA_DIRS=SB + "/data",
                  PATH=SB + "/bin:" + os.environ.get("PATH", "/usr/bin:/bin"))
for k in ("QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "SESSION_MANAGER"):
    os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
DESKTOP = os.path.join(ROOT, "desktop.py")
json.dump({"view": "details"}, open(SB + "/excfg.json", "w"))
fails, count = [], [0]

from PyQt6.QtGui import QColor, QGuiApplication, QImage   # noqa: E402
_app = QGuiApplication(["x", "-platform", "offscreen"])    # only to write the stand-in picture
img = QImage(64, 36, QImage.Format.Format_RGB32)
img.fill(QColor("#203040"))
img.save(PIC, "JPG")
del _app


def check(name, cond, extra=""):
    count[0] += 1
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:800]), flush=True)
    if not cond:
        fails.append(name)


def status():
    r = subprocess.run([sys.executable, DESKTOP, "--status"], cwd=H, capture_output=True, text=True, timeout=30)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def has_installer(st):
    return any("nfua-install.desktop" in json.dumps(i) for i in st.get("items") or [])


def start_and_wait(cond, sec=60):
    proc = subprocess.Popen([sys.executable, DESKTOP], cwd=H, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end, st = time.time() + sec, {}
    while time.time() < end and proc.poll() is None:
        st = status()
        if st.get("running") and cond(st):
            break
        time.sleep(0.5)
    return proc, st


def stop(proc):
    subprocess.run([sys.executable, DESKTOP, "--quit", "--force"], cwd=H, capture_output=True, timeout=30)
    try:
        proc.wait(20)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(5)


def log():
    try:
        return open(SB + "/desktop.log").read()
    except OSError:
        return ""


proc, st = start_and_wait(lambda s: has_installer(s) and (s.get("wallpaper") or {}).get("loaded"))
check("first start in a fresh HOME: the desktop runs", st.get("running") is True, log()[-800:])
check("... the App Installer launcher is an icon of the desktop", has_installer(st),
      [i.get("name") if isinstance(i, dict) else i for i in st.get("items") or []])
check("... and an executable file on the Desktop",
      os.access(H + "/Desktop/nfua-install.desktop", os.X_OK)
      and open(H + "/Desktop/nfua-install.desktop").read() == ENTRY)
wp = st.get("wallpaper") or {}
check("... the background is the distro picture, drawn", wp.get("image") == PIC and wp.get("loaded") is True
      and (st.get("settings") or {}).get("wallpaper.image") == PIC, wp)
check("... the log says the default stays (nothing of xfdesktop's to take over)", "the default stays" in log(),
      log()[-600:])
user = json.load(open(SB + "/dcfg/config.json")) if os.path.exists(SB + "/dcfg/config.json") else {}
check("... config.json holds no black background over the default", "wallpaper" not in user, user)
stop(proc)

os.remove(H + "/Desktop/nfua-install.desktop")
for p in ("config.json", "positions.json"):        # even with nothing saved, it is a first start no more
    if os.path.exists(os.path.join(CFG, p)):
        os.remove(os.path.join(CFG, p))
proc, st = start_and_wait(lambda s: True)
time.sleep(2)
st = status()
check("second start after the user deleted the shortcut: running, no App Installer brought back",
      st.get("running") is True and not has_installer(st) and not os.path.exists(H + "/Desktop/nfua-install.desktop"),
      (st.get("running"), log()[-400:]))
stop(proc)

shutil.rmtree(SB, ignore_errors=True)
print("%d checks, %d failed -> %s" % (count[0], len(fails), "ALL OK" if not fails else "FAILED: " + "; ".join(fails)),
      flush=True)
from nfua_common import testing  # noqa: E402
testing.qt_exit(1 if fails else 0)
