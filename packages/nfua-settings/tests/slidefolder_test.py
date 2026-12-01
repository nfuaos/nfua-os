#!/usr/bin/env python3
"""Personalisation > Background > Slideshow > Browse (user 2026-11-20: Qt's bare folder dialog was unreadable): the
shell's own Select Folder through the FileChooser portal (nfua_common.qt.filedialog). A stand-in portal (the
library's tests/portal_standin.py) owns org.freedesktop.portal.Desktop on the hidden session's PRIVATE bus (tests/all.sh
runs this with --allow for that name); the real portal is never started. Sandbox HOME / desktop config only."""
import json
import os
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
if "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"):
    sys.exit("refusing: not the private bus")
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
import wire  # noqa: E402,F401
import nfua_common  # noqa: E402
from nfua_common import testing  # noqa: E402
from nfua_common.qt import filedialog  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


LIB_TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(filedialog.__file__))), "..", "tests")
STANDIN = os.path.realpath(os.path.join(LIB_TESTS, "portal_standin.py"))
LOG, SCRIPT = W + "/portal.log", W + "/portal.script"
BLOCK = os.path.join(W, "share", "dbus-1", "services", "org.freedesktop.portal.Desktop.service")
PICS = W + "/home/Slides here"
os.makedirs(PICS, exist_ok=True)
check("the library's stand-in portal is there", os.path.isfile(STANDIN), STANDIN)


def block_real_portal(on):
    """Never let this bus start the real xdg-desktop-portal while no stand-in owns the name."""
    if on:
        os.makedirs(os.path.dirname(BLOCK), exist_ok=True)
        with open(BLOCK, "w") as f:
            f.write("[D-BUS Service]\nName=org.freedesktop.portal.Desktop\nExec=/bin/false\n")
    elif os.path.exists(BLOCK):
        os.remove(BLOCK)
    subprocess.run(["dbus-send", "--session", "--type=method_call", "--dest=org.freedesktop.DBus", "/org/freedesktop/DBus",
                    "org.freedesktop.DBus.ReloadConfig"], capture_output=True)
    time.sleep(0.2)


def start_portal(answers):
    block_real_portal(False)
    with open(SCRIPT, "w") as f:
        f.write("\n".join(json.dumps(a) for a in answers) + "\n")
    open(LOG, "w").close()
    p = subprocess.Popen([sys.executable, STANDIN], env=dict(os.environ, PORTAL_LOG=LOG, PORTAL_SCRIPT=SCRIPT,
                                                            PORTAL_DELAY="0.2"),
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    check("stand-in portal ready", p.stdout.readline().strip() == "READY")
    return p


def stop(p):
    p.kill()
    p.wait()
    block_real_portal(True)


def portal_calls():
    return [json.loads(x) for x in open(LOG) if x.strip()]


def folder_now():
    try:
        return json.load(open(store.app_config("nfua-desktop", "config.json")))["wallpaper"]["slideshow"]["folder"]
    except (OSError, KeyError, ValueError):
        return None


qt_used = []
filedialog.qt_dialog = lambda mode, **kw: (qt_used.append(mode), filedialog.Result(via="qt", cancelled=True))[1]
qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("background")
QTest.qWait(150)
it = [i for i in pages.registry().find("background").build() if i.key == "wallpaper.slideshow.browse"]
check("Background has the slideshow Browse button", len(it) == 1)
browse = it[0].action

p = start_portal([{"code": 0, "uris": ["file://" + PICS.replace(" ", "%20")]}])
r = browse()
c = portal_calls()
check("Browse asks the portal once (OpenFile, a folder, our title)", len(c) == 1 and c[0].get("method") == "OpenFile"
      and c[0].get("title") == "Choose a folder for the slideshow" and (c[0].get("options") or {}).get("directory") is True,
      str(c))
check("... starting in ~/Pictures", "Pictures" in json.dumps(c[0].get("options", {}).get("current_folder", "")), str(c))
check("the chosen folder is the slideshow folder", folder_now() == PICS and r == ("page", "background"), "%s %s" % (folder_now(), r))
check("Qt's own dialog was not used", qt_used == [])
stop(p)

p = start_portal([{"code": 1}])
before = folder_now()
r = browse()
check("Cancel: nothing changes", r is None and folder_now() == before and qt_used == [])
stop(p)
win.close()
print("slidefolder: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
