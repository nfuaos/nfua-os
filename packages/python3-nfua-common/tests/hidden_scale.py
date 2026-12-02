#!/usr/bin/python3
"""Inside a hidden session WITHOUT xfconfd / xfsettingsd / xfwm4 at the start (as ~/.xsessionrc sees
a sign-in): `nfua-scale-signin` (0.1.23) for real, in the sandbox, with copies of today's
xsettings.xml / xfwm4.xml (fixtures of 2026-11-16).

  S = 2 (missing file, broken file, {"scale": 2}): the exports are today's (the factor once per screen slot, 0.2.37), no xfconf-query runs, no
  xfconfd starts, both XML files keep their bytes and mtime.
  S = 1: the xfconf values, then xfsettingsd and xfwm4 started AFTER the step pick them up
  (cursor resource, frame of the -100 stand-in theme); back to 2: today's values and bytes.
  Theme rules, the 1.5 DPI write and its restore, a hanging xfconf-query (prints nothing)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("scale")
HOME, REAL = os.environ["HOME"], os.environ["REAL_HOME"]
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0") or os.path.realpath(HOME) == os.path.realpath(REAL) \
        or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""):
    print("FAIL refusing: not inside a hidden session")
    sys.exit(2)

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)
from nfua_common import fonts, scale, signin

W = os.environ["W"]
FIX = os.path.join(ROOT, "tests", "fixtures")
XD = signin.xfconf_dir()
os.makedirs(XD, exist_ok=True)
# 0.2.40: the cursor size is 32 x S snapped to the active cursor theme's sizes; no system theme is
# read here (an empty cursor path): the exact 32 x S. The 2026-11-16 files hold the old 60; "today"
# from 0.2.40 on is those files after the first sign-in: CursorThemeSize 64 (checked first below).
CURSORS = os.path.join(W, "cursor-themes")
os.makedirs(CURSORS, exist_ok=True)
os.environ["XCURSOR_PATH"] = CURSORS
OLD_FILES = {ch: open(os.path.join(FIX, ch + ".xml.2026-11-16"), "rb").read() for ch in ("xsettings", "xfwm4")}
for ch in ("xsettings", "xfwm4"):
    shutil.copy(os.path.join(FIX, ch + ".xml.2026-11-16"), os.path.join(XD, ch + ".xml"))
TODAY = dict(OLD_FILES)
TODAY["xsettings"] = OLD_FILES["xsettings"].replace(b'name="CursorThemeSize" type="int" value="60"',
                                                    b'name="CursorThemeSize" type="int" value="64"')
FIRST_PLAN = None                          # computed once the seeded theme's stand-in is in place (below)
SF = scale.shell_scale_file()
os.makedirs(os.path.dirname(SF), exist_ok=True)
THEMES = os.path.join(HOME, ".local", "share", "themes")
# the seeded (real, 2026-11-16) theme name: the old family while the move to the new names runs
import re as _re  # noqa: E402
SEED = _re.search(r'name="theme" type="string" value="([^"]+)"', open(os.path.join(FIX, "xfwm4.xml.2026-11-16")).read()).group(1)
STANDIN = os.path.join(THEMES, SEED + "-100")
# 0.2.31: the old family's real folders are gone from this PC since the rename (only NFUA / NFUA-100):
# the seeded family's BASE theme is a stand-in too (Default-hdpi: another frame than the -100 stand-in)
BASE_STANDIN = os.path.join(THEMES, SEED)
if not any(os.path.isdir(os.path.join(d, "themes", SEED)) for d in os.environ.get("XDG_DATA_DIRS", "").split(":") if d):
    shutil.copytree("/usr/share/themes/Default-hdpi/xfwm4", os.path.join(BASE_STANDIN, "xfwm4"))
_dirs = os.environ.get("XDG_DATA_DIRS")      # the theme folders the sign-in command sees (ENV, set below)

# a logging stand-in for xfconf-query, first on PATH: proves which runs started it
BIN = os.path.join(W, "scale-bin")
os.makedirs(BIN, exist_ok=True)
CALLS = os.path.join(W, "xfconf-calls")
with open(os.path.join(BIN, "xfconf-query"), "w") as f:
    f.write('#!/bin/sh\necho "$*" >> "%s"\n[ -n "$XFCONF_HANG" ] && sleep 10\nexec /usr/bin/xfconf-query "$@"\n' % CALLS)
os.chmod(os.path.join(BIN, "xfconf-query"), 0o755)
ENV = {k: v for k, v in os.environ.items() if k not in fonts.TEST_MARKS}
ENV.update(PYTHONPATH=ROOT, PATH=BIN + ":" + os.environ["PATH"])
ENV.pop(scale.ENV_SCALE_PIN, None)
ENV["XCURSOR_PATH"] = CURSORS
# 0.2.10: the sign-in step moves either family to the NFUA name when that theme is installed, and the
# real look folder (read-only, on XDG_DATA_DIRS) now has the NFUA themes (nfua-frames 6fd8372): the
# step under test sees only the sandbox's own theme folder, so the old-family rules below stay what
# they test; section 5b adds NFUA stand-ins.
def _look_without_new(src):
    """A copy of the read-only look folder as links, its themes without the NFUA family."""
    dst = os.path.join(W, "look-old-family")
    for sub in sorted(os.listdir(src)) if os.path.isdir(src) else []:
        if sub != "themes":
            os.makedirs(dst, exist_ok=True)
            os.symlink(os.path.join(src, sub), os.path.join(dst, sub))
            continue
        os.makedirs(os.path.join(dst, "themes"), exist_ok=True)
        for n in sorted(os.listdir(os.path.join(src, "themes"))):
            if n != signin.OUR_THEME and not n.startswith(signin.OUR_THEME + "-"):
                os.symlink(os.path.join(src, "themes", n), os.path.join(dst, "themes", n))
    return dst


ENV["XDG_DATA_DIRS"] = ":".join(_look_without_new(p) if p.rstrip("/").endswith("/look") else p
                                for p in os.environ.get("XDG_DATA_DIRS", "").split(":") if p)
os.environ["XDG_DATA_DIRS"] = ENV["XDG_DATA_DIRS"]
FIRST_PLAN = signin.plan(2.0)              # the 2026-11-16 files (cursor 60), as at the first 0.2.40 sign-in
if _dirs is None:
    os.environ.pop("XDG_DATA_DIRS", None)
else:
    os.environ["XDG_DATA_DIRS"] = _dirs
for ch in ("xsettings", "xfwm4"):
    with open(os.path.join(XD, ch + ".xml"), "wb") as f:
        f.write(TODAY[ch])


def sh(extra=None):
    e = dict(ENV, **(extra or {}))
    r = subprocess.run([sys.executable, "-m", "nfua_common.signin", "--sh"], capture_output=True, text=True,
                       timeout=30, env=e)
    return r.returncode, r.stdout


def calls():
    try:
        return open(CALLS).read().splitlines()
    except OSError:
        return []


def files():
    out = {}
    for ch in ("xsettings", "xfwm4"):
        p = os.path.join(XD, ch + ".xml")
        st = os.stat(p)
        out[ch] = (hashlib.md5(open(p, "rb").read()).hexdigest(), st.st_mtime_ns)
    return out


def xfconfd_up():
    r = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                        "org.freedesktop.DBus.NameHasOwner", "string:org.xfce.Xfconf"], capture_output=True, text=True)
    return "boolean true" in r.stdout


def session_pids(comm):
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit() and fonts._same_session(int(d)):
            try:
                if open("/proc/%s/comm" % d).read().strip() == comm:
                    out.append(int(d))
            except OSError:
                pass
    return out


def q(ch, prop):
    r = subprocess.run(["/usr/bin/xfconf-query", "-c", ch, "-p", prop], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def wait(cond, secs=8.0):
    end = time.time() + secs
    while time.time() < end and not cond():
        time.sleep(0.1)
    return cond()


def write_setting(text):
    with open(SF, "w") as f:
        f.write(text)


TODAY_SH = "export QT_SCREEN_SCALE_FACTORS='2;2;2;2;2;2;2;2'\nexport XCURSOR_SIZE=64\nexport WINIT_X11_SCALE_FACTOR=2\n"    # 0.2.37: once per screen slot (was =2); 0.2.40: 64 (was 60); 0.2.54: WINIT_X11_SCALE_FACTOR

# ---- 0. (0.2.40) the files of 2026-11-16 (cursor 60) at S = 2: the one change of the first sign-in
t.eq(FIRST_PLAN["differs_in_files"], {"xsettings:/Gtk/CursorThemeSize": ("int", "64")},
     "0.2.40, 2026-11-16 files at S=2: the only change is the cursor size 60 -> 64", FIRST_PLAN["differs_in_files"])
t.ok(TODAY["xsettings"] != OLD_FILES["xsettings"], "the 64 copy of the fixture differs from the 60 one (the replace worked)")

# ---- 1. S = 2: today's exports, xfconf never contacted, files untouched
t.ok(not xfconfd_up() and not session_pids("xfconfd"), "start: no xfconfd in the session (as at ~/.xsessionrc time)")
before = files()
for label, text in (("no scale.json", None), ("a broken scale.json", "{not json"), ('{"scale": 2}', '{"scale": 2}'),
                    ('{"scale": "big"}', '{"scale": "big"}')):
    if text is None:
        if os.path.exists(SF):
            os.remove(SF)
    else:
        write_setting(text)
    rc, out = sh()
    t.eq((rc, out), (0, TODAY_SH), "S=2 (%s): exactly today's exports" % label)
time.sleep(0.5)
t.eq(calls(), [], "S=2: no xfconf-query was run")
t.ok(not xfconfd_up() and not session_pids("xfconfd"), "S=2: no xfconfd was started")
t.eq(files(), before, "S=2: xsettings.xml and xfwm4.xml keep their bytes and mtime")
t.eq({ch: open(os.path.join(XD, ch + ".xml"), "rb").read() == TODAY[ch] for ch in TODAY}, {"xsettings": True, "xfwm4": True},
     "S=2: both files are today's bytes")
st = signin.state_file()
t.ok(not os.path.exists(st), "S=2: no state file written")

# ---- 2. S = 1 with the -100 stand-in theme (another theme with another frame), daemons started after
shutil.copytree("/usr/share/themes/Default/xfwm4", os.path.join(STANDIN, "xfwm4"))
write_setting('{"scale": 1}')
rc, out = sh()
t.eq((rc, out), (0, "export QT_SCREEN_SCALE_FACTORS='1;1;1;1;1;1;1;1'\nexport XCURSOR_SIZE=32\nexport WINIT_X11_SCALE_FACTOR=1\n"), "S=1: the exports")
t.ok(len(calls()) > 0, "S=1: xfconf contacted (a change is due)", len(calls()))
DPI0 = q("xsettings", "/Xft/DPI")       # today: an empty property in the file = the system default through xfconf
t.eq((q("xsettings", "/Gdk/WindowScalingFactor"), q("xsettings", "/Gtk/CursorThemeSize"), q("xfwm4", "/general/theme"),
      DPI0), ("1", "32", SEED + "-100", "96"), "S=1: factor 1, cursor 32, theme -100, DPI as today (96 by default)")
t.ok(not any("/Xft/DPI" in c and (" -s " in c or " -r" in c) for c in calls()), "S=1: /Xft/DPI never written")

helpers = []


def spawn(argv):
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    helpers.append(p)
    return p


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(5)


def xr(key):
    r = subprocess.run(["xrdb", "-query"], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        k, _, v = line.partition(":")
        if k.strip() == key:
            return v.strip()
    return None


def frame_top():
    """The top frame extent xfwm4 gives a small window."""
    code = ("from PyQt6.QtWidgets import QApplication, QLabel\nfrom PyQt6.QtCore import QTimer\nimport sys, subprocess\n"
            "a = QApplication(sys.argv); l = QLabel('frame'); l.resize(300, 100); l.show()\n"
            "def done():\n"
            "    r = subprocess.run(['xprop', '-id', str(int(l.winId())), '_NET_FRAME_EXTENTS'], capture_output=True, text=True)\n"
            "    print(r.stdout.strip()); a.quit()\n"
            "QTimer.singleShot(1500, done); a.exec()\n")
    e = dict(os.environ, QT_QPA_PLATFORM="xcb")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30, env=e)
    try:
        return int(r.stdout.split("=")[1].split(",")[2])
    except (IndexError, ValueError):
        return None


def daemons_up():
    xs = spawn(["xfsettingsd", "--no-daemon"])
    wm = spawn(["xfwm4", "--compositor=off", "--sm-client-disable"])
    wait(lambda: "window id" in subprocess.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], capture_output=True,
                                                text=True).stdout)
    return xs, wm


xs, wm = daemons_up()
t.ok(wait(lambda: xr("Xcursor.size") == "32"), "S=1: xfsettingsd started after the step gives Xcursor.size 32", xr("Xcursor.size"))
top1 = frame_top()
stop(wm)
stop(xs)

# ---- 3. back to 2: today's values, then today's bytes once xfconfd has saved
write_setting('{"scale": 2}')
rc, out = sh()
t.eq((rc, out), (0, TODAY_SH), "back to S=2: today's exports")
t.eq((q("xsettings", "/Gdk/WindowScalingFactor"), q("xsettings", "/Gtk/CursorThemeSize"), q("xfwm4", "/general/theme")),
     ("2", "64", SEED), "back to S=2: factor 2, cursor 64, theme %s (the seeded family is kept)" % SEED)
saved = wait(lambda: all(open(os.path.join(XD, ch + ".xml"), "rb").read() == TODAY[ch] for ch in TODAY), 15)
t.ok(saved, "back to S=2: xfconfd saved both files byte-identical to today",
     {ch: open(os.path.join(XD, ch + ".xml"), "rb").read() == TODAY[ch] for ch in TODAY})
xs, wm = daemons_up()
t.ok(wait(lambda: xr("Xcursor.size") == "64"), "S=2: Xcursor.size 64 again", xr("Xcursor.size"))
top2 = frame_top()
t.ok(top1 is not None and top2 is not None and top1 != top2,
     "xfwm4 started after the step drew the -100 theme's frame at S=1, today's at S=2", (top1, top2))
stop(wm)
stop(xs)
n = len(calls())
rc, out = sh()
t.ok(rc == 0 and out == TODAY_SH and len(calls()) > n,
     "S=2 again with xfconfd running: xfconf is asked (it may hold unsaved values), nothing differs", (rc, out, len(calls()) - n))

# ---- 4. theme rules
shutil.rmtree(STANDIN)
write_setting('{"scale": 1}')
rc, out = sh({"XDG_DATA_DIRS": "/usr/local/share:/usr/share"})   # no real -100 either (the frames chat ships one)
t.eq((rc, q("xfwm4", "/general/theme"), q("xsettings", "/Gdk/WindowScalingFactor")), (0, SEED, "1"),
     "S=1 without a %s-100 folder: the theme is kept, the rest set" % SEED)
write_setting('{"scale": 2}')
sh()
subprocess.run(["/usr/bin/xfconf-query", "-c", "xfwm4", "-p", "/general/theme", "-s", "Default"])
shutil.copytree("/usr/share/themes/Default/xfwm4", os.path.join(STANDIN, "xfwm4"))
write_setting('{"scale": 1}')
sh()
t.eq(q("xfwm4", "/general/theme"), "Default", "a theme that is not ours is never switched")
write_setting('{"scale": 2}')
sh()
subprocess.run(["/usr/bin/xfconf-query", "-c", "xfwm4", "-p", "/general/theme", "-s", SEED])
B = signin.OUR_THEME
t.ok(signin.is_our_theme(B + "-150") and not signin.is_our_theme(B + "y")
     and not signin.is_our_theme(B + "-x"), "is_our_theme: %s and %s-<n> only" % (B, B))
t.ok(SEED in signin.our_bases() and signin.is_our_theme(SEED + "-150") and signin.base_of(SEED + "-150") == SEED,
     "the seeded family counts as ours while the move runs (old name from the legacy table)", signin.our_bases())

# ---- 5. 1.5 (stage 2, library only): DPI written, then put back
write_setting('{"scale": 1.5}')
rc, out = sh()
t.eq((rc, out), (0, "export QT_SCREEN_SCALE_FACTORS='1.5;1.5;1.5;1.5;1.5;1.5;1.5;1.5'\nexport XCURSOR_SIZE=48\nexport WINIT_X11_SCALE_FACTOR=1.5\nexport QT_FONT_DPI=96\n"), "S=1.5: the exports")
t.eq((q("xsettings", "/Gdk/WindowScalingFactor"), q("xsettings", "/Xft/DPI")), ("1", "144"),
     "S=1.5: factor 1, /Xft/DPI 144 dpi")
t.eq(json.load(open(st)).get("dpi_before"), ["empty", None], "the DPI before the first write is saved (an empty property)")
write_setting('{"scale": 2}')
rc, out = sh()
t.eq((rc, q("xsettings", "/Xft/DPI"), json.load(open(st)).get("dpi_written")), (0, DPI0, False),
     "back to 2: /Xft/DPI as today again (own value removed), state cleared")

# ---- 5b. NFUA themes installed (stand-ins): either family moves to the NFUA name for the scale (0.2.10)
NEW = signin.OUR_THEME
for n in (NEW, NEW + "-100"):
    shutil.copytree("/usr/share/themes/Default/xfwm4", os.path.join(THEMES, n, "xfwm4"))
subprocess.run(["/usr/bin/xfconf-query", "-c", "xfwm4", "-p", "/general/theme", "-s", SEED])
write_setting('{"scale": 1}')
rc, out = sh()
t.eq((rc, q("xfwm4", "/general/theme")), (0, NEW + "-100"), "NFUA installed: the old family at S=1 moves to %s-100" % NEW)
write_setting('{"scale": 2}')
rc, out = sh()
t.eq((rc, q("xfwm4", "/general/theme")), (0, NEW), "...and back at S=2 to %s" % NEW)
subprocess.run(["/usr/bin/xfconf-query", "-c", "xfwm4", "-p", "/general/theme", "-s", SEED])
for n in (NEW, NEW + "-100"):
    shutil.rmtree(os.path.join(THEMES, n))
sh()

# ---- 6. a hanging xfconf-query: M-112 still emits sh_lines(s) even when xfconf times out (at ~8 s)
write_setting('{"scale": 1}')
t0 = time.time()
rc, out = sh({"XFCONF_HANG": "1"})
t.eq((rc, out), (0, "export QT_SCREEN_SCALE_FACTORS='1;1;1;1;1;1;1;1'\nexport XCURSOR_SIZE=32\nexport WINIT_X11_SCALE_FACTOR=1\n"),
     "a hanging xfconf: --sh still emits scale exports (M-112)", rc)
t.ok(time.time() - t0 < 12, "and gives up in about 8 s", round(time.time() - t0, 1))
write_setting('{"scale": 2}')
sh()

# ---- 7. --status / --dry-run start nothing; the guard
n = len(calls())
for a in ("--status", "--dry-run"):
    r = subprocess.run([sys.executable, "-m", "nfua_common.signin", a], capture_output=True, text=True, env=ENV, timeout=30)
    t.ok(r.returncode == 0 and json.loads(r.stdout)["scale"] == 2, "%s runs" % a, r.stderr)
t.eq(len(calls()), n, "--status / --dry-run run no xfconf-query")
t.eq(signin.guard(ENV), "sandbox", "the guard: this session is a sandbox")
real = dict(ENV, HOME=REAL, XDG_CONFIG_HOME="", DISPLAY=":0")
r = subprocess.run([sys.executable, "-m", "nfua_common.signin", "--sh"], capture_output=True, text=True,
                   env=dict(real, XDG_CONFIG_HOME=os.path.join(REAL, ".config")), timeout=30)
t.eq((r.returncode, r.stdout), (3, ""), "real HOME without the launcher: refused, nothing printed")
for p in helpers:
    stop(p)
sys.exit(t.finish())
