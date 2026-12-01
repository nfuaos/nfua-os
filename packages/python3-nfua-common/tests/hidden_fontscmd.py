#!/usr/bin/python3
"""Inside a hidden session (own xfconfd + xfsettingsd, throwaway HOME with copies of the real
xsettings): the `nfua-fonts` command for real, in the sandbox (0.1.22).

on -> off -> undo -> undo: byte-for-byte fonts.conf, xfconf values, X resources, backups, today/;
--dry-run writes nothing; without xfsettingsd: fontconfig + setting written, xsettings "not running",
the X resources merged by hand; the restart list names a Qt program and the fixed exceptions."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import json
import os
import shutil
import signal
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("fontscmd")
HOME, REAL = os.environ["HOME"], os.environ["REAL_HOME"]
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0") or os.path.realpath(HOME) == os.path.realpath(REAL) \
        or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""):
    print("FAIL refusing: not inside a hidden session")
    sys.exit(2)

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)
from nfua_common import fonts

TODAY = os.path.join(ROOT, "tests", "fixtures", "fonts.conf.2026-11-16")
fc = fonts.fontconfig_file()
os.makedirs(os.path.dirname(fc), exist_ok=True)
shutil.copy(TODAY, fc)
today = open(TODAY, "rb").read()
OFF_TODAY = today.replace(b"<const>hintslight</const>", b"<const>hintfull</const>")   # 0.2.41: off writes hintfull
sf = fonts.setting_file()
if os.path.exists(sf):
    os.remove(sf)
ENV = {k: v for k, v in os.environ.items() if k not in fonts.TEST_MARKS}   # what a user's shell would have
ENV["PYTHONPATH"] = ROOT


def cmd(*args):
    r = subprocess.run([sys.executable, "-m", "nfua_common.fonts"] + list(args), capture_output=True, text=True,
                       timeout=60, env=ENV)
    try:
        out = json.loads(r.stdout) if r.stdout.strip() else None
    except ValueError:
        out = r.stdout
    return r.returncode, out, r.stderr


def wait(cond, secs=6.0):
    end = time.time() + secs
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


def xs():
    return {k: (fonts.xsettings_values() or {}).get(k) for k in ("Antialias", "HintStyle")}


def xr():
    v = fonts.xresources_values() or {}
    return (v.get("Xft.antialias"), v.get("Xft.hintstyle"))


t.ok(wait(lambda: xr() == ("0", "hintfull")), "start: the sandbox mirrors today (Xft 0 / hintfull)", xr())
t.eq(fonts.guard(ENV), "sandbox", "guard: this session is a sandbox")
root = fonts.backup_root()
t.ok(os.path.realpath(root).startswith(os.path.realpath(HOME) + "/"), "backups go to the sandbox's ~/.local/state", root)

# ---- a Qt program and two exceptions run, for the restart list
qt = subprocess.Popen([sys.executable, "-c", "from PyQt6.QtWidgets import QApplication, QLabel\nimport sys\n"
                       "a = QApplication(sys.argv); l = QLabel('x'); l.show(); a.exec()", "nfua-qt-standin"], env=ENV)
binf = os.path.join(os.environ["W"], "fixed-bin")
os.makedirs(binf, exist_ok=True)
for name in ("qbittorrent", "nfua-lockscreen"):
    with open(os.path.join(binf, name), "w") as f:
        f.write("#!/bin/sh\nsleep 300\n")            # comm = the script's name
    os.chmod(os.path.join(binf, name), 0o755)
fixed = [subprocess.Popen([os.path.join(binf, n), "300"], env=ENV) for n in ("qbittorrent", "nfua-lockscreen")]
time.sleep(1.5)

# ---- --dry-run writes nothing
rc, out, err = cmd("--smoothing", "on", "--dry-run")
t.eq(rc, 0, "--dry-run runs", err)
t.ok(isinstance(out, dict) and out["plan"]["fontconfig"]["changes"] and out["plan"]["xsettings"] == fonts.WANT["on"]["xsettings"],
     "--dry-run: the plan names the fontconfig change and the xsettings values", out)
t.eq((open(fc, "rb").read() == today, os.path.exists(sf), os.path.exists(root), xs()["Antialias"]),
     (True, False, False, "0"), "--dry-run: nothing written, no backup")

# ---- on
rc, out, err = cmd("--smoothing", "on")
t.eq(rc, 0, "--smoothing on runs", err)
t.eq(out.get("done"), {"fontconfig": "written", "xsettings": "written", "xresources": "follows"},
     "on: fontconfig written, xsettings written, X resources followed by themselves", out.get("done"))
t.eq(fonts.fontconfig_values(open(fc).read())["antialias"], "true", "on: fonts.conf antialias true")
t.eq(fonts.fontconfig_values(open(fc).read())["hintstyle"], "hintslight", "on: fonts.conf hintstyle hintslight")
t.eq(xs(), {"Antialias": "1", "HintStyle": "hintslight"}, "on: xsettings 1 / hintslight")
t.eq(xr(), ("1", "hintslight"), "on: X resources 1 / hintslight")
t.eq(json.load(open(sf)), {"smoothing": "on"}, "on: fonts.json")
t.ok(out["layers"]["agree"], "on: --status agrees")
t.eq(open(os.path.join(root, "today", "fonts.conf"), "rb").read(), today, "today/ holds today's fonts.conf bytes")
td = json.load(open(os.path.join(root, "today", "state.json")))
t.eq((td["xsettings"], td["xresources"], td["setting_exists"]),
     ({"Antialias": "0", "HintStyle": "hintfull"}, {"Xft.antialias": "0", "Xft.hintstyle": "hintfull"}, False),
     "today/state.json: xsettings and resources of today, no setting file")
names = [x["name"] for x in out["restart_needed"]]
t.ok("nfua-qt-standin" in names,
     "the restart list names the running Qt program", out["restart_needed"])
t.eq(sorted(x["what"] for x in out["fixed"]), ["lock screen", "qBittorrent"], "the fixed exceptions are named, not in the restart list",
     out["fixed"])
t.ok(not any(x["name"] in ("qbittorrent", "nfua-lockscreen") for x in out["restart_needed"]), "exceptions not in the restart list")

# ---- off: today's exact state again
rc, out, err = cmd("--smoothing", "off")
t.eq(rc, 0, "--smoothing off runs", err)
t.eq(open(fc, "rb").read(), OFF_TODAY, "off: fonts.conf = today's bytes with hintslight -> hintfull (0.2.41; was byte-identical)")
t.eq(fonts.fontconfig_values(open(fc).read()).get("hintstyle"), "hintfull", "off: fontconfig hintstyle hintfull")
t.ok(out["layers"]["agree"], "off: --status agrees (fontconfig too)")
t.eq(xs(), {"Antialias": "0", "HintStyle": "hintfull"}, "off: xsettings today's")
t.eq(xr(), ("0", "hintfull"), "off: X resources today's")
t.eq(json.load(open(sf)), {"smoothing": "off"}, "off: fonts.json off")
t.eq(len(fonts.backups()), 2, "two change backups (+ today/)")
t.eq(open(os.path.join(root, "today", "fonts.conf"), "rb").read(), today, "today/ not overwritten by the second change")

# ---- undo, undo, undo
rc, out, err = cmd("--undo")
t.eq((rc, out.get("smoothing")), (0, "on"), "undo #1: back to the state before off (on)", err)
t.eq((fonts.fontconfig_values(open(fc).read())["antialias"], xs()["Antialias"], xr()), ("true", "1", ("1", "hintslight")),
     "undo #1: every layer on again")
rc, out, err = cmd("--undo")
t.eq((rc, out.get("smoothing")), (0, "off"), "undo #2: back to before the first change", err)
t.eq((open(fc, "rb").read() == today, os.path.exists(sf), xs(), xr()),
     (True, False, {"Antialias": "0", "HintStyle": "hintfull"}, ("0", "hintfull")),
     "undo #2: fonts.conf bytes, no fonts.json, xsettings and resources exactly today's")
rc, out, err = cmd("--undo")
t.eq((rc, out.get("note")), (0, "nothing to undo"), "undo #3: nothing left")
t.eq(cmd("--smoothing", "maybe")[0], 2, "a bad value: usage, exit 2")

# ---- no xfsettingsd: fontconfig + setting written, xsettings "not running", resources merged by hand
xsd = [int(d) for d in os.listdir("/proc") if d.isdigit() and fonts._same_session(int(d))
       and open("/proc/%s/comm" % d).read().strip() == "xfsettingsd"]
t.eq(len(xsd), 1, "this session's own xfsettingsd found (pid checked by DISPLAY)")
for pid in xsd:
    os.kill(pid, signal.SIGTERM)                 # by pid, after the DISPLAY check above
t.ok(wait(lambda: not fonts.xfsettingsd_running()), "xfsettingsd stopped")
rc, out, err = cmd("--smoothing", "on")
t.eq(rc, 0, "on without xfsettingsd runs", err)
t.eq(out.get("done"), {"fontconfig": "written", "xsettings": "not running", "xresources": "merged by hand"},
     "without xfsettingsd: xsettings not running, X resources merged by hand", out.get("done"))
t.eq((fonts.fontconfig_values(open(fc).read())["antialias"], json.load(open(sf))["smoothing"], xr()),
     ("true", "on", ("1", "hintslight")), "fontconfig, setting and X resources on")
rc, out, err = cmd("--undo")
t.eq((rc, open(fc, "rb").read() == today, os.path.exists(sf), xr()), (0, True, False, ("0", "hintfull")),
     "undo without xfsettingsd: back to today")

t.eq(fonts._prog_name(["/usr/bin/python3", "-u", "/home/x/Claude/nfua-notepad/notepad.py"], "python3"), ("notepad.py", "nfua-notepad"),
     "a Python program is named by its script and folder")
t.eq(fonts._prog_name(["/usr/bin/python3", "-m", "nfua_common.fonts"], "python3"), ("nfua_common.fonts", ""), "-m module")
t.ok(not fonts.FIXED.get("claude") and not fonts.FIXED.get("claude-desktop"), "no agent entry in fonts.FIXED")
for p in [qt] + fixed:
    p.terminate()
    p.wait(10)
sys.exit(t.finish())
