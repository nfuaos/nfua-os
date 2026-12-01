#!/usr/bin/env python3
"""Runs inside tests/hidden.sh: "Pin to Start" end to end, with the real start menu program
(win7startmenu, next to this checkout) as a resident on the private screen and the flyout NOT in dry run, so
the real `win7startmenu.py --pin` command and the menu's own saving are exercised.

Everything is private: the menu runs with the throwaway HOME (its pin list is written to
<sandbox>/home/.config/win7startmenu/config.json, WIN7MENU_DRYRUN=1 so it starts nothing) and
with its socket in the private runtime folder.  The only thing this test ever clicks in the
flyout is the pin row, checked by its label first.

    tests/hidden.sh <sandbox> python3 tests/pin_inner.py [shots dir]
"""
import json
import os
import shutil
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
from harness import Check
import pwd
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common.testing import keys              # real keys, private screen only (nfua_hidden)

check = Check()
SB = os.environ["SEARCH_TEST_SANDBOX"]
HOME = os.environ["HOME"]
RT = os.environ["XDG_RUNTIME_DIR"]
DISP = os.environ.get("DISPLAY") or ""
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
assert DISP not in ("", ":0", ":0.0"), "refusing to run on the real display"
assert os.path.realpath(HOME).startswith(os.path.realpath(SB) + os.sep), "refusing to run with the real HOME"
PY = sys.executable
HIDDEN_SHOT = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "bin", "hidden-shot")   # the real user's tool
MENU = os.path.join(os.path.dirname(W), "nfua-startmenu", "nfua-startmenu.py")   # the start menu next to this checkout
# a launcher the menu knows (it reads /usr/share/applications): the first one installed. Galculator
# was the only one until it was uninstalled 2026-11-15 (the suite then skipped without a word)
CANDIDATES = (("galculator", "Galculator", "galcul"), ("xfce4-appfinder", "Application Finder", "applicat"),
              ("htop", "Htop", "htop"))
LAUNCHER, NAME, QUERY = next((("/usr/share/applications/%s.desktop" % f, n, q) for f, n, q in CANDIDATES
                              if os.path.exists("/usr/share/applications/%s.desktop" % f)),
                             ("/usr/share/applications/galculator.desktop", "Galculator", "galcul"))
MENU_CFGS = [os.path.join(HOME, ".config", "nfua", "startmenu", "config.json"),     # the menu's folder since its rename,
             os.path.join(HOME, ".config", "win7startmenu", "config.json")]       # then the old one
MENU_DISP = DISP + ".0"              # like the real session: the menu has ":0.0", the flyout ":0"
MENU_SOCKS = [os.path.join(RT, "%s%s.sock" % (n, MENU_DISP.replace(":", "_"))) for n in ("nfua-startmenu", "win7startmenu")]
os.environ["NFUA_APPS_DIR"] = os.path.join(HOME, "Claude")
FLY_ENV = {k: v for k, v in os.environ.items() if k != "NFUA_SEARCH_DRYRUN"}
MENU_ENV = dict(os.environ, DISPLAY=MENU_DISP, NFUA_STARTMENU_DRYRUN="1", NFUA_STARTMENU_SAVE="1",
                NFUA_STARTMENU_STATE_FILE=os.path.join(RT, "menu.state"), PULSE_SERVER="unix:/nonexistent")


def fly(*args):
    return subprocess.run([PY, os.path.join(W, "run.py")] + list(args), capture_output=True, text=True,
                          timeout=20, env=FLY_ENV).stdout.strip()


def stats():
    out = fly("--stats")
    return json.loads(out[3:]) if out.startswith("OK ") else {}


def wait(fn, timeout=6.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def pins():
    try:
        with open(next((c for c in MENU_CFGS if os.path.exists(c)), MENU_CFGS[0])) as f:
            return json.load(f).get("pinned", [])
    except (OSError, ValueError):
        return None


def pin_row(st):
    """(index, label) of the start-menu pin row in the preview pane."""
    for i, a in enumerate(st.get("actions") or []):
        if a in ("startpin", "startunpin"):
            return i, st["action_labels"][i]
    return None, None


def click_pin(expect):
    """Click the pin row, but only when it is the row we mean (never Open / Run as administrator)."""
    st = stats()
    i, label = pin_row(st)
    assert i is not None and label == expect, "pin row is %r, expected %r" % (label, expect)
    for k, v, x, y, w, h in st["hits"]:
        if k == "act" and v == i:
            gx, gy = st["geometry"][:2]
            s = st["scale"]
            subprocess.run(["xdotool", "mousemove", str(int((gx + x + w // 2) * s)), str(int((gy + y + h // 2) * s))],
                           check=True)
            time.sleep(0.15)
            subprocess.run(["xdotool", "click", "1"], check=True)
            return
    raise AssertionError("the pin row is not on screen")


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        subprocess.run([PY, HIDDEN_SHOT, os.path.join(SHOTS, name + ".png"), DISP],
                       capture_output=True)


def main():
    if not (os.path.exists(MENU) and os.path.exists(LAUNCHER)):
        print("SKIP: the start menu or %s is not on this PC" % LAUNCHER)
        check(False, "a launcher for the test is installed (none of %s)" % [c[0] for c in CANDIDATES])
        return 1
    # the flyout looks for the menu in HOME's app folder: a link in the throwaway HOME to the real program
    os.makedirs(os.path.join(HOME, "Claude", "nfua-startmenu"), exist_ok=True)
    link = os.path.join(HOME, "Claude", "nfua-startmenu", "nfua-startmenu.py")
    if not os.path.lexists(link):
        os.symlink(MENU, link)
    # the user's own launcher folder of the throwaway HOME: read by the flyout's catalog and by the
    # menu (since its ce8fc40 a launcher outside the menu's folders is pinned as a new "pin-<hash>")
    apps = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "applications")
    assert os.path.realpath(apps).startswith(os.path.realpath(SB) + os.sep), apps
    os.makedirs(apps, exist_ok=True)
    shutil.copy(LAUNCHER, apps)
    desktop = os.path.join(apps, os.path.basename(LAUNCHER))
    lid = os.path.basename(LAUNCHER)
    log = open(os.path.join(SB, "menu-pin.log"), "w")
    menu = subprocess.Popen([PY, MENU, "--daemon"], env=MENU_ENV, stdout=log, stderr=subprocess.STDOUT)
    fd = None
    try:
        check.section("the real pin command (no flyout)")
        check(wait(lambda: any(os.path.exists(x) for x in MENU_SOCKS), 20), "the start menu runs on the private screen", MENU_SOCKS)
        time.sleep(1.0)
        os.environ.pop("NFUA_SEARCH_DRYRUN", None)
        sys.path.insert(0, W)
        import launch
        assert not launch.DRYRUN and launch.STARTMENU == link
        item = {"type": "app", "desktop": desktop}
        check(launch._startmenu_display() == MENU_DISP, "the menu's socket is found although DISPLAY differs (%s / %s)"
              % (DISP, MENU_DISP), launch._startmenu_display())
        check(launch.start_pinned(item) is False, "not pinned at first", pins())
        t0 = time.perf_counter()
        ok = launch.start_pin(item, True)
        ms = (time.perf_counter() - t0) * 1000
        check(ok, "start_pin: the menu took the request (%.0f ms)" % ms)
        check(wait(lambda: lid in (pins() or []), 3), "the menu saved it in its own pin list", pins())
        check(launch.start_pinned(item) is True, "start_pinned follows the menu's list")
        check(launch.start_pin(item, False) and wait(lambda: lid not in (pins() or [lid]), 3),
              "unpin: removed from the menu's list", pins())
        check(launch.start_pinned({"type": "app"}) is None and not launch.start_pin({"type": "app"}, True),
              "a result without a launcher file has no pin")
        before = pins()

        check.section("in the flyout")
        fd = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], env=FLY_ENV)
        check(wait(lambda: fly("--stats").startswith("OK"), 20), "the flyout runs (not a dry run)")
        time.sleep(1.0)
        fly()
        check(wait(lambda: stats()["visible"]), "opened")
        keys.type_text(QUERY)
        check(wait(lambda: stats()["selected_name"] == NAME), "%s is the best match for '%s'" % (NAME, QUERY),
              stats().get("selected_name"))
        check(pin_row(stats())[1] == "Pin to Start", "its preview pane has Pin to Start", stats().get("action_labels"))
        click_pin("Pin to Start")
        check(wait(lambda: pin_row(stats())[1] == "Unpin from Start", 4), "a click turns the row into Unpin from Start",
              pin_row(stats()))
        check(lid in (pins() or []), "... and the menu's list has the launcher", pins())
        check(stats()["visible"], "the flyout stays open")
        shot("pin-1-pinned")
        click_pin("Unpin from Start")
        check(wait(lambda: pin_row(stats())[1] == "Pin to Start", 4), "a second click unpins it", pin_row(stats()))
        check(pins() == before, "the menu's list is as before", (pins(), before))

        check.section("start menu not running")
        subprocess.run([PY, MENU, "--quit"], env=MENU_ENV, timeout=20)
        check(wait(lambda: menu.poll() is not None, 10), "the menu quit")
        # since the menu's ce8fc40 its --pin writes the settings file itself when no menu runs
        click_pin("Pin to Start")
        check(wait(lambda: pin_row(stats())[1] == "Unpin from Start", 4), "a click still pins (the menu's file is written)",
              pin_row(stats()))
        check(lid in (pins() or []), "... and the menu's list has the launcher", pins())
        shot("pin-2-not-running")
        click_pin("Unpin from Start")
        check(wait(lambda: pin_row(stats())[1] == "Pin to Start", 4), "... and a second click unpins it", pin_row(stats()))
        check(pins() == before, "the menu's list is as before", (pins(), before))
        gone = {"type": "app", "desktop": os.path.join(SB, "share", "applications", "zyx-missing.desktop")}
        check(launch.start_pin(gone, True) is False, "a launcher file that is gone is refused by the menu")
        keys.press("Escape")
        check(wait(lambda: not stats()["visible"]), "Esc closes the flyout")
    finally:
        if fd is not None:
            fly("--quit")
            try:
                fd.wait(10)
            except subprocess.TimeoutExpired:
                fd.kill()
        if menu.poll() is None:
            menu.terminate()
            try:
                menu.wait(5)
            except subprocess.TimeoutExpired:
                menu.kill()
        log.close()
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
