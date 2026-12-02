#!/usr/bin/env python3
"""End to end: the REAL lightdm 1.32 (--test-mode, sandbox config, private buses, pam_wrapper,
fake user nfuatest) runs nfua-greeter-launch → greeter.py on the hidden screen. Keys and clicks
are XTest events on that screen. Run only inside nfua_hidden --no-wm (tests/all.sh does).

    test_greeter.py [section ...]     sections: basic power fallback users manual switch switch_reset reset idlecode noreset idle
                                       autologin hard gtkfallback lockout monitors package
Pictures go to $SHOTS (200 %, 3840x2160)."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")      # old name: read fallback only
                or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "nfua-common"))
from nfua_common.testing.check import Checks          # noqa: E402
from nfua_common import testing                         # noqa: E402
from nfua_common.testing import keys, mouse, hidden  # noqa: E402
import ldmtest as T                                    # noqa: E402

T.guard()
W = os.environ["W"]
SHOTS = os.environ.get("SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
ONLY = set(sys.argv[1:])
t = Checks("nfua-greeter end to end")
GREETER_DIR = os.path.join(ROOT, "greeter")
LAUNCH = os.path.join(GREETER_DIR, "nfua-greeter-launch")
FALLBACK = os.path.join(HERE, "fallback_greeter.py")
PW = T.TEST_PASSWORD
keys.target(0)
keys.layouts("us,ua")
N = [0]


def run(conf="", env=None, **kw):
    """An LDM whose greeter is our launcher; `conf`: extra lines of nfua-greeter.conf."""
    N[0] += 1
    cpath = os.path.join(W, "greeter%d.conf" % N[0])
    with open(cpath, "w") as f:
        f.write("[greeter]\n%s" % conf)            # no font-dir: the system fonts (role font)
    fb_log = os.path.join(W, "fallback%d.log" % N[0])
    genv = {"NFUA_GREETER_DIR": GREETER_DIR, "NFUA_GREETER_FALLBACK": FALLBACK, "NFUA_GREETER_CONF": cpath,
            "NFUA_GREETER_FIXED_TIME": "2026-11-16 10:24", "FALLBACK_LOG": fb_log, "FALLBACK_USER": T.USER}
    genv.update(env or {})
    L = T.LDM(LAUNCH, greeter_env=genv, **kw)
    L.fallback_log = fb_log
    return L


def ui_is(L, **want):
    u = L.ui()
    return u if all(u.get(k) == v for k, v in want.items()) else None


def wait_ui(L, seconds=15, **want):
    return T.wait(lambda: ui_is(L, **want), seconds)


def click(L, name):
    r = L.ui().get("rects", {}).get(name)
    if not r:
        return False
    mouse.click(r[0] + r[2] // 2, r[1] + r[3] // 2)
    return True


def shot(name):
    p = os.path.join(SHOTS, name + ".png")
    hidden.shot(p)
    return p


def fell_back(L):
    return "starting lightdm-gtk-greeter instead" in L.greeter_log()


def proc_has(text):
    """pids whose cmdline or environ contains `text` (only processes of this hidden session)."""
    hits = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            env = open("/proc/%s/environ" % d, "rb").read()
            cmd = open("/proc/%s/cmdline" % d, "rb").read()
        except OSError:
            continue
        if W.encode() not in env and W.encode() not in cmd:
            continue
        if text.encode() in env or text.encode() in cmd:
            hits.append(int(d))
    return hits


def files_with(root, text, skip=()):
    out = []
    for dp, _dn, fns in os.walk(root):
        for fn in fns:
            p = os.path.join(dp, fn)
            if any(s in p for s in skip):
                continue
            try:
                if text.encode() in open(p, "rb").read():
                    out.append(p)
            except OSError:
                pass
    return out


# ---------------------------------------------------------------- sections
PC = "scale=2\nnumlock=true\n"             # this PC's installed settings (the look of every picture)


def basic():
    with run(conf=PC) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "greeter up on the clock view", L.greeter_log()[-1500:])
        if not u:
            return
        t.eq(u.get("users"), [T.USER], "user list from the stand-in AccountsService")
        t.eq(u.get("scale"), 2.0, "scale 2 from the settings file (this PC)")
        t.eq(u.get("power_items"), ["Shut down", "Restart"], "power: no Sleep when logind says CanSuspend=no")
        t.eq(u.get("layout"), "ENG", "layout indicator ENG")
        t.eq(u.get("numlock"), True, "NumLock switched on (numlock=true, this PC)")
        t.ok("ready in" in L.greeter_log(), "greeter reported ready")
        shot("clock")
        keys.press("space")
        u = wait_ui(L, 5, state="signin", slide=1.0)
        t.ok(u and u["dots"] == 0, "Space lifts the clock and types nothing")
        t.ok(T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5), "LightDM's PAM prompt arrived")
        shot("signin")
        keys.type_text("wrong-one")
        t.ok(wait_ui(L, 3, dots=9), "9 dots for 9 characters")
        shot("typing")
        keys.press("Return")
        t.ok(wait_ui(L, 8, state="wrong"), "wrong password: the error view")
        shot("wrong")
        keys.press("Return")
        t.ok(wait_ui(L, 5, state="signin", dots=0), "Enter on OK: back to the box")
        t.ok(T.wait(lambda: L.greeter_log().count("prompt 'Password: '") >= 2, 5), "a new PAM prompt after OK")
        # Caps Lock (the hidden screen has no caps:menu)
        keys.press("Caps_Lock")
        t.ok(wait_ui(L, 3, caps=True), "Caps Lock warning on")
        shot("caps")
        keys.press("Caps_Lock")
        t.ok(wait_ui(L, 3, caps=False), "Caps Lock warning off")
        # Ctrl+Shift switches on release
        keys.hold("Control_L")
        keys.hold("Shift_L")
        keys.release("Shift_L")
        keys.release("Control_L")
        t.ok(wait_ui(L, 3, layout="УКР"), "Ctrl+Shift: УКР")
        keys.type_text("пароль")
        t.ok(wait_ui(L, 3, dots=6), "Ukrainian letters type into the box")
        shot("layout-ua")
        keys.press("ctrl+u")
        t.ok(wait_ui(L, 3, dots=0), "Ctrl+U clears the box")
        # layout menu by mouse
        t.ok(click(L, "layout") and wait_ui(L, 3, layout_menu=True), "click on УКР opens the layout menu")
        mouse.move(*_center(L, "lmenu:0"))
        time.sleep(0.2)
        shot("layout-menu")
        t.ok(click(L, "lmenu:0") and wait_ui(L, 3, layout="ENG", layout_menu=False), "menu: English chosen")
        # power menu
        t.ok(click(L, "power") and wait_ui(L, 3, power_menu=True), "power button opens the menu")
        mouse.move(*_center(L, "menu:Shut down"))
        time.sleep(0.2)
        shot("power")
        mouse.click(200, 200)
        t.ok(wait_ui(L, 3, power_menu=False), "click elsewhere closes the menu")
        # Esc → clock; the first letter lifts AND types
        keys.press("Escape")
        t.ok(wait_ui(L, 4, state="lock"), "Esc: back to the clock")
        keys.type_text("G")
        t.ok(wait_ui(L, 5, state="signin", dots=1), "first letter lifts the clock and goes into the box")
        keys.press("BackSpace")
        t.ok(wait_ui(L, 3, dots=0), "Backspace")
        keys.type_text(PW)
        t.ok(wait_ui(L, 3, dots=len(PW)), "password typed")
        secret_pids = proc_has(PW)
        t.eq(secret_pids, [], "the password is in no /proc environ or cmdline")
        keys.press("Return")
        t.ok(T.wait(lambda: L.sessions(), 10), "right password: LightDM started the session")
        s = L.sessions()
        t.ok(s and s[0][2] == T.USER and s[0][-1] == "xfce", "session of nfuatest, session xfce", str(s))
        t.ok("resettable=false" in L.log(), "default: the greeter tells LightDM it is not resettable")
        t.ok(T.wait(lambda: "session started: leaving" in L.greeter_log() or "signal 15: leaving" in L.greeter_log(), 5),
             "greeter left after the session start (itself or ended by LightDM)")
        time.sleep(1.0)
        t.ok(not fell_back(L), "no fallback after a normal sign-in", L.greeter_log()[-800:])
        t.eq(files_with(L.S, PW, skip=("/pam/",)), [], "the password is in no file of the run (logs, state)")
        t.ok(os.path.exists(os.path.join(L.S, "home/.xsession-errors")), "the session's log went to the sandbox home")


def _center(L, name):
    r = L.ui().get("rects", {}).get(name) or [0, 0, 0, 0]
    return r[0] + r[2] // 2, r[1] + r[3] // 2


def lift_and_sign_in(L, pw=PW):
    keys.press("space")
    if not wait_ui(L, 5, state="signin"):
        return False
    T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5)
    keys.type_text(pw)
    keys.press("Return")
    return True


def power():
    with run(can={"suspend": "yes"}) as L:
        u = wait_ui(L, 20, state="lock")
        t.eq(u and u["power_items"], ["Sleep", "Shut down", "Restart"], "Sleep shown when logind says CanSuspend=yes")
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        click(L, "power")
        wait_ui(L, 3, power_menu=True)
        mouse.move(*_center(L, "menu:Sleep"))
        time.sleep(0.2)
        shot("power-sleep")
        t.ok(click(L, "menu:Restart"), "clicked Restart")
        t.ok(T.wait(lambda: any("login1 Reboot" in c for c in L.standin_calls()), 5),
             "Restart went to logind's Reboot (stand-in)", L.standin_calls()[-5:])
        t.ok(wait_ui(L, 3, state="bye"), "Restarting shown")
        t.ok(not any("PowerOff" in c for c in L.standin_calls()), "nothing else was called")
    with run(fail=["PowerOff"]) as L:
        wait_ui(L, 20, state="lock")
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        click(L, "power")
        wait_ui(L, 3, power_menu=True)
        t.ok(click(L, "menu:Shut down"), "clicked Shut down")
        u = wait_ui(L, 5, state="notice")
        t.ok(u and u["notice"].startswith("Couldn't shut down.") and "A session is still open on this PC" in u["notice"],
             "logind's refusal (another session open) is shown in words, with OK", u and u.get("notice"))
        t.ok("InteractiveAuthorizationRequired" in L.greeter_log() and "ConsoleKit" not in L.ui().get("notice", ""),
             "logind's own reason, not liblightdm's ConsoleKit error")
        shot("power-refused")
        t.ok(click(L, "ok") and wait_ui(L, 5, state="signin"), "OK: back to the box")
        t.ok(T.wait(lambda: L.greeter_log().count("prompt 'Password: '") >= 2, 5), "and a new prompt")


def broken_dir():
    d = os.path.join(W, "broken-greeter")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "greeter.py"), "w") as f:
        f.write("import nfua_greeter_module_that_is_not_there\n")
    return d


def distro_defaults():
    """No scale / numlock in the settings file (a fresh distro install): the scale is measured on
    the PRIMARY output (RandR size + DPI), NumLock is switched ON by default (R32: numlockx on or
    XKB fallback; opt-out via numlock=false or NFUA_GREETER_NO_NUMLOCK=1; failing numlockx falls
    back cleanly to XKB), and a crash after the measurement starts the fallback at that same scale
    (whole number for GTK)."""
    sys.path.insert(0, os.path.join(ROOT, "greeter"))
    sys.path.insert(0, os.path.join(ROOT, "greeter/vendor"))
    import screens
    from x11 import X
    import xkb
    x = X()
    want, how = screens.primary_scale(x)
    xkb.set_numlock(x, False)                  # basic() left it on in this shared hidden X server
    # Direct hidden-Xvfb check: XKB fallback flips NumLock from OFF -> ON when numlockx is absent
    t.eq(xkb.enable_numlock(x, numlockx_bin=""), (True, "xkb"),
         "R32 hidden-Xvfb: enable_numlock falls back to XKB when numlockx is absent")
    xkb.set_numlock(x, False)
    x.close()
    with run() as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "defaults: greeter up", L.greeter_log()[-1500:])
        if not u:
            return
        t.eq(u.get("scale"), want, "auto scale = the primary output's (%s)" % how)
        t.ok("scale %g (" % want in L.greeter_log() and "root" not in L.greeter_log().split("scale %g (" % want, 1)[1][:30],
             "the greeter measured the primary output, not the whole root", L.greeter_log()[-600:])
        t.eq(u.get("numlock"), True, "R32: NumLock switched on by default at login screen")
        t.ok("numlock: on (" in L.greeter_log(), "R32: greeter logged NumLock activation", L.greeter_log()[-400:])
    # Opt-out via NFUA_GREETER_NO_NUMLOCK=1 leaves NumLock off
    x = X()
    xkb.set_numlock(x, False)
    x.close()
    with run(env={"NFUA_GREETER_NO_NUMLOCK": "1"}) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "R32 opt-out env: greeter up", L.greeter_log()[-1000:])
        if u:
            t.eq(u.get("numlock"), False, "R32: NFUA_GREETER_NO_NUMLOCK=1 leaves NumLock off")
            t.ok("numlock: not set (disabled)" in L.greeter_log(), "R32: logged disabled", L.greeter_log()[-400:])
    # Explicit numlock=false in settings leaves NumLock off
    x = X()
    xkb.set_numlock(x, False)
    x.close()
    with run(conf="numlock=false\n") as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "R32 numlock=false: greeter up", L.greeter_log()[-1000:])
        if u:
            t.eq(u.get("numlock"), False, "R32: explicit numlock=false leaves NumLock off")
    # Failing stand-in numlockx on PATH: greeter fails open to XKB and still turns NumLock on
    bad_bin = os.path.join(W, "bad-numlockx-bin")
    os.makedirs(bad_bin, exist_ok=True)
    bad_nx = os.path.join(bad_bin, "numlockx")
    with open(bad_nx, "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(bad_nx, 0o755)
    x = X()
    xkb.set_numlock(x, False)
    x.close()
    with run(env={"PATH": bad_bin + ":" + os.environ.get("PATH", "/usr/bin:/bin")}) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "R32 failing numlockx: greeter starts cleanly", L.greeter_log()[-1000:])
        if u:
            t.eq(u.get("numlock"), True, "R32: failing numlockx falls back to XKB and turns NumLock on")
            t.ok("numlock: on (xkb)" in L.greeter_log(), "R32: logged XKB fallback", L.greeter_log()[-400:])
    # Working stand-in numlockx on PATH: greeter invokes `numlockx on`
    good_bin = os.path.join(W, "good-numlockx-bin")
    os.makedirs(good_bin, exist_ok=True)
    good_log = os.path.join(W, "good-numlockx.log")
    good_nx = os.path.join(good_bin, "numlockx")
    with open(good_nx, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> %s\nexit 0\n" % good_log)
    os.chmod(good_nx, 0o755)
    with run(env={"PATH": good_bin + ":" + os.environ.get("PATH", "/usr/bin:/bin")}) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "R32 stand-in numlockx: greeter starts cleanly", L.greeter_log()[-1000:])
        if u:
            t.ok("numlock: on (numlockx)" in L.greeter_log(), "R32: logged numlockx method", L.greeter_log()[-400:])
            t.eq(T.txt(good_log).strip(), "on", "R32: stand-in numlockx called with 'on'")
    gdk = str(max(1, min(4, int(want + 0.25))))
    fallback_case("crash after connecting, auto scale", {"NFUA_GREETER_CRASH": "after-connect"},
                  "greeter killed by signal 9", conf="", gdk=gdk)

def package():
    """The package's staged copy (install.py --system --destdir) under the real LightDM, with the
    package's own settings file (the distro picture, which is not installed here, automatic scale, the
    distro's font) and its launcher (the package's folder baked in): up on the clock with the built-in blue, the right password
    starts the session; then the same staged launcher with its greeter broken falls back to the
    gtk greeter, which signs in."""
    from nfua_common.testing import stage
    st = stage.run(os.path.join(ROOT, "install.py"))
    t.eq(st.rc, 0, "package: staged", (st.err or st.out)[-400:])
    app = st.dest + "/usr/lib/nfua/nfua-greeter"
    cpath = st.dest + "/etc/xdg/nfua/greeter/nfua-greeter.conf"
    N[0] += 1
    fb_log = os.path.join(W, "fallback%d.log" % N[0])
    genv = {"NFUA_GREETER_DIR": app, "NFUA_GREETER_FALLBACK": FALLBACK, "NFUA_GREETER_CONF": cpath,
            "NFUA_GREETER_FIXED_TIME": "2026-11-16 10:24", "FALLBACK_LOG": fb_log, "FALLBACK_USER": T.USER,
            "FALLBACK_PW": PW}
    try:
        with T.LDM(app + "/nfua-greeter-launch", greeter_env=genv) as L:
            u = wait_ui(L, 25, state="lock")
            t.ok(u, "package: the staged greeter is up on the clock view", L.greeter_log()[-1500:])
            if not u:
                return
            t.ok(not fell_back(L), "package: no fallback", L.greeter_log()[-600:])
            t.ok("ready in" in L.greeter_log(), "package: greeter reported ready")
            t.ok(isinstance(u.get("scale"), (int, float)) and u["scale"] >= 1,
                 "package: scale auto measured from the screen", u.get("scale"))
            t.eq(u.get("numlock"), True, "package: NumLock switched on by default (R32)")
            shot("package-clock")
            keys.press("space")
            t.ok(wait_ui(L, 5, state="signin", slide=1.0), "package: Space lifts the clock")
            t.ok(T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5), "package: LightDM's PAM prompt arrived")
            keys.type_text(PW)
            keys.press("Return")
            t.ok(T.wait(lambda: L.sessions(), 10), "package: the right password starts the session")
        with open(os.path.join(app, "greeter.py"), "w") as f:      # the staged copy only (a throwaway tree)
            f.write("import sys\nsys.exit(1)\n")
        N[0] += 1
        fb_log = os.path.join(W, "fallback%d.log" % N[0])
        genv["FALLBACK_LOG"] = fb_log
        with T.LDM(app + "/nfua-greeter-launch", greeter_env=genv) as L:
            ok = T.wait(lambda: "complete True" in T.txt(fb_log), 30)
            t.ok(ok, "package: a broken staged greeter falls back and the fallback signs in",
                 (L.greeter_log()[-700:], T.txt(fb_log)))
            t.ok("greeter exited with 1" in L.greeter_log(), "package: the staged launcher says why", L.greeter_log()[-400:])
            t.ok(T.wait(lambda: L.sessions(), 10), "package: LightDM started the session after the fallback")
    finally:
        st.cleanup()


def fallback_case(what, env, expect, conf=PC, gdk="2"):
    env = dict(env, FALLBACK_PW=PW)
    with run(conf=conf, env=env) as L:
        ok = T.wait(lambda: "complete True" in T.txt(L.fallback_log), 30)
        t.ok(ok, "%s: the fallback greeter signed in" % what, (L.greeter_log()[-700:], T.txt(L.fallback_log)))
        t.ok(expect in L.greeter_log(), "%s: launcher says %r" % (what, expect), L.greeter_log()[-500:])
        t.ok("GDK_SCALE=%s" % gdk in T.txt(L.fallback_log), "%s: fallback runs with GDK_SCALE=%s" % (what, gdk),
             T.txt(L.fallback_log)[-300:])
        t.ok(T.wait(lambda: L.sessions(), 10), "%s: LightDM started the session" % what)
        t.ok(L.alive(), "%s: LightDM still runs" % what)
        return L


def fallback():
    fallback_case("broken install", {"NFUA_GREETER_DIR": broken_dir()}, "greeter exited with 1")
    fallback_case("no greeter files", {"NFUA_GREETER_DIR": os.path.join(W, "nothing-here")}, "no %s/nothing-here/greeter.py" % W)
    L = fallback_case("crash after connecting", {"NFUA_GREETER_CRASH": "after-connect"}, "greeter killed by signal 9")
    t.ok(L.log().count("Greeter connected") >= 2, "LightDM accepted the second connect on the same pipes")
    fallback_case("no picture (hang)", {"NFUA_GREETER_CRASH": "hang", "NFUA_GREETER_WAIT": "15"}, "no picture within 3 s")
    # LightDM ends the greeter: no fallback
    L = run()
    L.start()
    wait_ui(L, 20, state="lock")
    pid = L.ui().get("pid")
    L.stop()
    t.ok(T.wait(lambda: "signal 15: leaving" in L.greeter_log(), 5), "TERM from LightDM reaches the greeter")
    t.ok(not fell_back(L) and not os.path.exists(L.fallback_log), "no fallback when LightDM ends the greeter")
    t.ok(pid and not os.path.exists("/proc/%d" % pid), "greeter process gone")


def users():
    pic = os.path.join(W, "maria.png")
    from PyQt6.QtGui import QImage, QColor
    img = QImage(96, 96, QImage.Format.Format_RGB32)
    img.fill(QColor("#c0504d"))
    img.save(pic)
    us = [{"name": T.USER, "real_name": "Test User", "uid": os.getuid(), "session": "xfce"},
          {"name": "maria", "real_name": "Maria Example", "uid": 1001, "home": "/nonexistent", "icon": pic,
           "session": "xfce"}]
    with run(users=us) as L:
        u = wait_ui(L, 20, state="lock")
        t.eq(sorted(u and u["users"] or []), sorted([T.USER, "maria"]), "two users listed")
        names = (u or {}).get("users") or [T.USER, "maria"]
        im, it = names.index("maria"), names.index(T.USER)
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        t.ok("user:%d" % im in L.ui().get("rects", {}), "user list shown bottom left")
        if L.ui().get("sel") != it:
            click(L, "user:%d" % it)
            wait_ui(L, 5, sel=it)
        t.ok(click(L, "user:%d" % im) and wait_ui(L, 5, sel=im), "click on Maria selects her")
        t.ok(T.wait(lambda: "authenticate maria" in L.greeter_log(), 5), "LightDM asked for Maria's password")
        time.sleep(0.4)
        shot("users")
        keys.type_text("not-hers")
        keys.press("Return")
        t.ok(wait_ui(L, 8, state="wrong"), "wrong password for Maria")
        keys.press("Return")
        t.ok(click(L, "user:%d" % it) and wait_ui(L, 5, sel=it), "back to Test User")
        T.wait(lambda: L.greeter_log().count("authenticate nfuatest") >= 2, 5)
        T.wait(lambda: L.ui().get("prompt") == "Password", 3)
        time.sleep(0.3)
        keys.type_text(PW)
        keys.press("Return")
        t.ok(T.wait(lambda: L.sessions(), 10), "Test User signed in")


def preselect():
    """Several users, nobody signed in through this greeter yet (Wave A 2026-11-27): the sign-in view
    starts on the user who signed in last (AccountsService LoginTime), not on the alphabetical first."""
    us = [{"name": T.USER, "real_name": "Test User", "uid": os.getuid(), "session": "xfce", "login_time": 1795000000},
          {"name": "aaron", "real_name": "Aaron Example", "uid": 1002, "home": "/nonexistent", "session": "xfce",
           "login_time": 1790000000},
          {"name": "maria", "real_name": "Maria Example", "uid": 1001, "home": "/nonexistent", "session": "xfce",
           "login_time": 1795726611}]
    with run(users=us) as L:
        u = wait_ui(L, 20, state="lock")
        names = (u or {}).get("users") or []
        t.eq(sorted(names), sorted([T.USER, "aaron", "maria"]), "three users listed")
        t.ok(names and names[0] != "maria", "maria is not the list's first (the test means something)", names)
        t.ok(u and "maria" in names and u.get("sel") == names.index("maria"),
             "pre-selected: maria, the newest sign-in (not the list's first %r)" % (names[:1],), (names, u and u.get("sel")))
        t.ok("pre-selected maria (last sign-in (AccountsService))" in L.greeter_log(), "the greeter log names why")
        keys.press("space")
        t.ok(wait_ui(L, 5, state="signin", slide=1.0) and T.wait(lambda: "authenticate maria" in L.greeter_log(), 5),
             "the sign-in view asks LightDM for maria's password")
    us = [dict(x, login_time=0) for x in us]
    with run(users=us) as L:
        u = wait_ui(L, 20, state="lock")
        names = (u or {}).get("users") or []
        t.ok(u and names and u.get("sel") == 0, "no login times known: the list's first, as before", (names, u and u.get("sel")))


def manual():
    with run(seat_conf={"Seat:*": {"greeter-show-manual-login": "true"}}) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u and u["manual"], "Other user offered (greeter-show-manual-login)")
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        t.ok(click(L, "user:other") and wait_ui(L, 5, sel=-1), "click on Other user")
        t.ok(T.wait(lambda: ui_is(L, prompt="User name", secret=False), 5), "User name box (LightDM asked login:)")
        keys.type_text(T.USER)
        t.ok(wait_ui(L, 3, text=T.USER), "the user name shows as text")
        shot("other-user")
        keys.press("Return")
        t.ok(T.wait(lambda: ui_is(L, prompt="Password", secret=True, state="signin"), 5), "then the password box")
        keys.type_text(PW)
        keys.press("Return")
        t.ok(T.wait(lambda: L.sessions(), 10), "signed in through Other user")
    with run(seat_conf={"Seat:*": {"greeter-hide-users": "true"}}) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u and u["users"] == [] and u["sel"] == -1, "greeter-hide-users: no list, user name asked")
        keys.press("space")
        t.ok(T.wait(lambda: ui_is(L, prompt="User name", secret=False, state="signin"), 5), "User name box first")


def idle():
    with run(conf="idle-seconds=10\n") as L:
        wait_ui(L, 20, state="lock")
        keys.press("space")
        t.ok(wait_ui(L, 5, state="signin"), "lifted")
        keys.type_text("abc")
        t0 = time.monotonic()
        u = wait_ui(L, 14, state="lock")
        t.ok(u and u["dots"] == 0 and 9 <= time.monotonic() - t0 <= 13,
             "after 10 s without keys: back to the clock, box emptied", round(time.monotonic() - t0, 1))
        t.ok(T.wait(lambda: "idle: back to the clock" in L.greeter_log(), 2), "logged")


def autologin():
    conf = {"Seat:*": {"autologin-user": T.USER, "autologin-user-timeout": "3", "autologin-session": "xfce"}}
    with run(seat_conf=conf) as L:
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "greeter shown during the autologin countdown")
        t.ok(T.wait(lambda: L.sessions(), 10), "after 3 s: LightDM's autologin started the session")
        t.ok("autologin timer expired" in L.greeter_log(), "greeter answered the autologin timer")
    # this PC's own setting: autologin-user without a countdown. After that session ends (Sign
    # out), the greeter must ask the autologin user for the PASSWORD (service lightdm, not
    # lightdm-autologin).
    conf = {"Seat:*": {"autologin-user": T.USER, "autologin-session": "xfce"}}
    with run(seat_conf=conf, session_seconds=2) as L:
        t.ok(T.wait(lambda: L.sessions(), 15), "autologin at start (no greeter)")
        u = wait_ui(L, 20, state="lock")
        t.ok(u, "after that session ended: the greeter")
        keys.press("space")
        t.ok(T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5), "the autologin user is asked for a password")
        keys.type_text("not-the-password")
        keys.press("Return")
        t.ok(wait_ui(L, 8, state="wrong"), "a wrong password is refused")
        t.ok("Started with service 'lightdm', username '%s'" % T.USER in L.log(), "LightDM used the password service")
        n = len([s for s in L.sessions() if s[0] == "start"])
        t.eq(n, 1, "no second session from the greeter without the password")


def hard():
    with run(conf="smooth-text=false\n") as L:
        wait_ui(L, 20, state="lock")
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        time.sleep(0.3)
        shot("signin-hard-pixel")
        fc = os.path.join(L.S, "greeter-home/.cache/nfua-greeter/fonts-hard.conf")
        t.ok("<bool>false</bool>" in T.txt(fc), "hard pixels: antialias off in the greeter's fontconfig file")


def on_display(L, display, *argv):
    """keys / mouse on lightdm's own Xvfb (xlocal seat): a child that names that screen as its own,
    with lightdm's X authority file for it."""
    env = dict(os.environ, DISPLAY=display, NFUA_HIDDEN_DISPLAY=display,
               XAUTHORITY=os.path.join(L.S, "run", "root", display))
    mod = "keys" if argv[0] in ("press", "type") else "mouse"
    return subprocess.run([sys.executable, "-m", "nfua_common.testing." + mod] + list(argv), env=env,
                          capture_output=True, text=True, timeout=30)


def switch():
    with run(seat="xlocal", fail=["PowerOff"]) as L:
        u = wait_ui(L, 25, state="lock")
        d1 = u and u.get("display")
        t.ok(d1 and int(d1[1:]) >= 200, "xlocal seat: greeter on lightdm's own Xvfb", d1)
        if not d1:
            return
        r = on_display(L, d1, "press", "space")
        t.eq(r.returncode, 0, "keys on lightdm's own Xvfb", (r.stdout + r.stderr)[-400:])
        wait_ui(L, 5, state="signin")
        T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5)
        on_display(L, d1, "type", PW)
        on_display(L, d1, "press", "Return")
        t.ok(T.wait(lambda: L.sessions(), 10), "first sign-in started the session")
        pid1 = u["pid"]
        r = L.dm_tool("switch-to-greeter")
        t.eq(r.returncode, 0, "dm-tool switch-to-greeter (private bus)", r.stderr)
        u2 = T.wait(lambda: ui_is(L, state="lock") if L.ui().get("pid") != pid1 else None, 20)
        d2 = u2 and u2.get("display")
        t.ok(d2 and d2 != d1, "Switch user: a new greeter on a new display", (d1, d2))
        if not d2:
            return
        t.eq(u2.get("signed_in"), [T.USER], "the switched greeter knows nfuatest is signed in")
        on_display(L, d2, "press", "space")
        wait_ui(L, 5, state="signin", slide=1.0)
        r = L.ui().get("rects", {})
        if "power" in r:
            on_display(L, d2, "click", str(r["power"][0] + r["power"][2] // 2), str(r["power"][1] + r["power"][3] // 2))
            wait_ui(L, 3, power_menu=True)
            m = L.ui().get("rects", {}).get("menu:Shut down")
            if m:
                on_display(L, d2, "click", str(m[0] + m[2] // 2), str(m[1] + m[3] // 2))
        u3 = wait_ui(L, 5, state="notice")
        t.ok(u3 and "Test User is still signed in to this PC." in u3["notice"]
             and "Sign out of Test User first, or shut down from its desktop." in u3["notice"],
             "Shut down refused while a session is open: the notice names who to sign out", u3 and u3.get("notice"))
        on_display(L, d2, "press", "Return")
        wait_ui(L, 5, state="signin")
        T.wait(lambda: L.greeter_log().count("prompt 'Password: '") >= 2, 5)
        on_display(L, d2, "type", PW)
        on_display(L, d2, "press", "Return")
        t.ok(T.wait(lambda: "Returning to existing user session " + T.USER in L.log(), 10),
             "the same user again: LightDM returns to the existing session")
        time.sleep(1)
        t.eq(len([s for s in L.sessions() if s[0] == "start"]), 1, "no second session started")
        t.ok(not fell_back(L), "no fallback in the switch-user flow")


def switch_reset():
    """Switch user with resettable=true: the same idle greeter is shown again."""
    with run(seat="xlocal", fail=["PowerOff"], conf="resettable=true\n") as L:
        u = wait_ui(L, 25, state="lock")
        d1 = u and u.get("display")
        t.ok(d1 and int(d1[1:]) >= 200, "xlocal seat: greeter on lightdm's own Xvfb", d1)
        if not d1:
            return
        r = on_display(L, d1, "press", "space")
        t.eq(r.returncode, 0, "keys on lightdm's own Xvfb", (r.stdout + r.stderr)[-400:])
        wait_ui(L, 5, state="signin")
        T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5)
        on_display(L, d1, "type", PW)
        on_display(L, d1, "press", "Return")
        t.ok(T.wait(lambda: L.sessions(), 10), "first sign-in started the session")
        pid1 = u["pid"]
        s1 = L.sessions()
        t.ok(s1 and s1[0][4] != d1, "resettable greeter: the session gets its own X server, the greeter keeps %s" % d1,
             str(s1))
        t.ok(T.wait(lambda: "LightDM: idle" in L.greeter_log(), 10), "the greeter is idled while the session runs")
        r = L.dm_tool("switch-to-greeter")
        t.eq(r.returncode, 0, "dm-tool switch-to-greeter (private bus)", r.stderr)
        t.ok(T.wait(lambda: L.log().count("Switching to existing greeter") >= 1, 20),
             "Switch user: LightDM shows the idle greeter again (lightdm 1.32 sends no reset for switch-to-greeter)",
             L.log()[-800:])
        u2 = wait_ui(L, 10, state="lock", pid=pid1, dots=0, starting=False)
        d2 = u2 and u2.get("display")
        t.ok(d2 == d1, "Switch user: the SAME greeter (same process, same display) instead of a new one", (d1, d2))
        t.eq(L.log().count("Greeter connected"), 1, "one greeter connection in the whole run (no second greeter)")
        if not d2:
            return
        t.ok(wait_ui(L, 5, signed_in=[T.USER]), "the switched greeter knows nfuatest is signed in", L.ui().get("signed_in"))
        on_display(L, d2, "press", "space")
        wait_ui(L, 5, state="signin", slide=1.0)
        r = L.ui().get("rects", {})
        if "power" in r:
            on_display(L, d2, "click", str(r["power"][0] + r["power"][2] // 2), str(r["power"][1] + r["power"][3] // 2))
            wait_ui(L, 3, power_menu=True)
            m = L.ui().get("rects", {}).get("menu:Shut down")
            if m:
                on_display(L, d2, "click", str(m[0] + m[2] // 2), str(m[1] + m[3] // 2))
        u3 = wait_ui(L, 5, state="notice")
        t.ok(u3 and "Test User is still signed in to this PC." in u3["notice"]
             and "Sign out of Test User first, or shut down from its desktop." in u3["notice"],
             "Shut down refused while a session is open: the notice names who to sign out", u3 and u3.get("notice"))
        on_display(L, d2, "press", "Return")
        wait_ui(L, 5, state="signin")
        T.wait(lambda: L.greeter_log().count("prompt 'Password: '") >= 2, 5)
        on_display(L, d2, "type", PW)
        on_display(L, d2, "press", "Return")
        t.ok(T.wait(lambda: "Returning to existing user session " + T.USER in L.log(), 10),
             "the same user again: LightDM returns to the existing session")
        time.sleep(1)
        t.eq(len([s for s in L.sessions() if s[0] == "start"]), 1, "no second session started")
        t.ok(T.wait(lambda: L.greeter_log().count("LightDM: idle") >= 2, 10), "back in the session: the greeter idle again")
        t.ok(not fell_back(L), "no fallback in the switch-user flow")


def _sign_in(L, d):
    on_display(L, d, "press", "space")
    wait_ui(L, 5, state="signin")
    n = L.greeter_log().count("prompt 'Password: '")
    T.wait(lambda: L.greeter_log().count("prompt 'Password: '") > n or "prompt 'Password: '" in L.greeter_log(), 5)
    on_display(L, d, "type", PW)
    on_display(L, d, "press", "Return")


def reset():
    """Sign out and sign in again with a resettable greeter (lightdm resets it, no second greeter, the
    second sign-in starts its session: the 'starting' flag of the first one is gone)."""
    us = [{"name": T.USER, "real_name": "Test User", "uid": os.getuid(), "session": "xfce"},
          {"name": "maria", "real_name": "Maria Example", "uid": 1001, "home": "/nonexistent", "session": "xfce"}]
    L = run(seat="xlocal", users=us, conf="resettable=true\n")
    cache = os.path.join(L.S, "greeter-home", ".cache", "nfua-greeter")
    os.makedirs(cache, exist_ok=True)
    with open(os.path.join(cache, "state.json"), "w") as f:      # nfuatest pre-selected (the sandbox home)
        json.dump({"last_user": T.USER}, f)
    with L:
        u = wait_ui(L, 25, state="lock")
        d1 = u and u.get("display")
        if not t.ok(d1, "xlocal seat: greeter up", L.greeter_log()[-600:]):
            return
        pid1 = u["pid"]
        t.eq(u["users"][u["sel"]], T.USER, "nfuatest pre-selected (its last sign-in)")
        _sign_in(L, d1)
        t.ok(T.wait(lambda: L.sessions(), 10), "first sign-in: session started")
        t.ok(T.wait(lambda: "LightDM: idle" in L.greeter_log(), 10), "the greeter is idled")
        start = [s for s in L.sessions() if s[0] == "start"][0]
        t.ok(start[4] != d1, "the session runs on its own X server (%s), not the greeter's" % start[4], d1)
        os.kill(int(start[1]), signal.SIGTERM)                  # Sign out: the session ends
        t.ok(T.wait(lambda: "Switching to existing greeter" in L.log(), 20),
             "Sign out: LightDM shows the same greeter again (no reset message for this in lightdm 1.32)", L.log()[-800:])
        u2 = wait_ui(L, 10, state="lock", pid=pid1, dots=0, starting=False)
        t.ok(u2 and u2.get("display") == d1, "after Sign out: the same process on the same display, on the clock", u2)
        t.ok(wait_ui(L, 6, signed_in=[]), "after Sign out: nobody shown as signed in (users read again)",
             L.ui().get("signed_in"))
        _sign_in(L, d1)
        t.ok(T.wait(lambda: len([s for s in L.sessions() if s[0] == "start"]) == 2, 10),
             "the second sign-in starts a session again (the first one's flags are gone)",
             str(L.sessions()) + L.greeter_log()[-600:])
        t.ok(T.wait(lambda: L.greeter_log().count("LightDM: idle") >= 2, 10), "idled again after the second sign-in")
        # Lock (dm-tool lock = the seat's Lock: lock-screen hint) and switch to a named user: LightDM sends reset
        on_display(L, d1, "press", "space")                    # a half-started attempt that the reset must clear
        r = L.dm_tool("lock")
        t.eq(r.returncode, 0, "dm-tool lock (private bus)", r.stderr)
        t.ok(T.wait(lambda: "LightDM: reset (lock True" in L.greeter_log(), 20),
             "Lock: LightDM resets the greeter with the lock-screen hint", L.greeter_log()[-600:])
        t.ok(wait_ui(L, 10, state="lock", pid=pid1, dots=0, starting=False), "after the reset: the clock, nothing left")
        _sign_in(L, d1)
        t.ok(T.wait(lambda: "Returning to existing user session " + T.USER in L.log(), 10),
             "after Lock: signing in returns to the open session")
        t.ok(T.wait(lambda: L.greeter_log().count("LightDM: idle") >= 3, 10), "idled again")
        r = L.dm_tool("switch-to-user", "maria")              # a user with no open session: the greeter asks
        t.ok(T.wait(lambda: "LightDM: reset (lock False, select 'maria')" in L.greeter_log(), 20),
             "switch-to-user: LightDM resets the greeter with select-user", (r.stderr, L.greeter_log()[-600:]))
        u3 = wait_ui(L, 10, state="lock", pid=pid1, dots=0, starting=False)
        t.ok(u3 and u3["users"][u3["sel"]] == "maria", "after that reset: the hinted user is pre-selected",
             u3 and (u3["users"], u3["sel"]))
        t.eq(L.log().count("Greeter connected"), 1, "one greeter for the whole run: Sign out, Lock, switch (no login loop)")
        t.eq(len([s for s in L.sessions() if s[0] == "start"]), 2, "two sessions in all (the first ended, one open)")
        t.ok(not fell_back(L) and L.alive(), "no fallback, lightdm still running")


def idlecode():
    """A refreshed install while the resettable greeter is idle: it leaves only when logind says it is not
    on the screen; LightDM then starts no greeter until the next sign-in screen, which runs the new copy."""
    copy = os.path.join(W, "greeter-copy")
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(GREETER_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
    logind = os.path.join(W, "logind-sessions")
    os.makedirs(logind, exist_ok=True)
    sfile = os.path.join(logind, "g1")
    with open(sfile, "w") as f:
        f.write("UID=1\nCLASS=greeter\nACTIVE=1\n")
    env = {"NFUA_GREETER_DIR": copy, "NFUA_GREETER_WATCH_MS": "200", "NFUA_GREETER_SESSIONS": logind,
           "NFUA_GREETER_SESSION_ID": "g1"}
    with run(seat="xlocal", env=env, conf="resettable=true\n") as L:
        u = wait_ui(L, 25, state="lock")
        d1 = u and u.get("display")
        if not t.ok(d1, "xlocal seat: greeter (a copy of the program) up", L.greeter_log()[-600:]):
            return
        pid1 = u["pid"]
        _sign_in(L, d1)
        t.ok(T.wait(lambda: "LightDM: idle" in L.greeter_log(), 15), "signed in, the greeter idle")
        with open(os.path.join(copy, "MANIFEST.json"), "w") as f:
            f.write('{"commit": "next"}\n')                       # what install.py rewrites at every install
        t.ok(T.wait(lambda: "the installed greeter changed; staying" in L.greeter_log(), 5),
             "changed while logind says ACTIVE=1: the greeter stays", L.greeter_log()[-400:])
        time.sleep(0.8)
        t.ok(os.path.exists("/proc/%d" % pid1) and "leaving" not in L.greeter_log().split("changed; staying")[-1],
             "still running while it may be on the screen")
        with open(sfile, "w") as f:
            f.write("UID=1\nCLASS=greeter\nACTIVE=0\n")
        t.ok(T.wait(lambda: "changed while idle and not on the screen: leaving" in L.greeter_log(), 5),
             "ACTIVE=0: the greeter leaves for the new copy", L.greeter_log()[-400:])
        time.sleep(2)
        # On a real seat LightDM starts no greeter here: its active session is the one on the foreground VT
        # (the user's), not the stopped display (lightdm 1.32 seat_local_get_active_session + the check before
        # "Active display server stopped, starting greeter"). Test mode has no VTs, so no active session, and it
        # starts a fresh greeter at once. Either way: the session keeps running and the next greeter is new.
        t.ok(L.alive() and not [s for s in L.sessions() if s[0] == "end"], "lightdm and the session keep running")
        t.ok(not fell_back(L), "no fallback (the greeter left with 0)", L.greeter_log()[-400:])
        r = L.dm_tool("switch-to-greeter")
        t.ok(T.wait(lambda: L.log().count("Greeter connected") == 2, 20), "the next sign-in screen runs a new greeter",
             (r.stderr, L.log()[-600:]))
        u2 = T.wait(lambda: ui_is(L, state="lock") if L.ui().get("pid") not in (None, pid1) else None, 20)
        t.ok(u2, "the new greeter is up on the clock", L.greeter_log()[-400:])
        if u2:
            _sign_in(L, u2["display"])
            t.ok(T.wait(lambda: "Returning to existing user session " + T.USER in L.log(), 10),
                 "signing in at the new copy returns to the open session")
        t.ok(not fell_back(L), "no fallback in the whole run")


def noreset():
    """The default (no resettable key) = the behaviour before Wave B1: LightDM reuses the greeter's X server
    and ends the greeter; resettable=false written out says the same."""
    for conf in ("", "resettable=false\n"):
        _noreset(conf)


def _noreset(conf):
    with run(seat="xlocal", conf=conf) as L:
        u = wait_ui(L, 25, state="lock")
        d1 = u and u.get("display")
        if not t.ok(d1, "xlocal seat: greeter up", L.greeter_log()[-600:]):
            return
        t.ok("resettable=false" in L.log(), "resettable=false: LightDM is told so")
        _sign_in(L, d1)
        t.ok(T.wait(lambda: L.sessions(), 10), "session started")
        start = [s for s in L.sessions() if s[0] == "start"][0]
        t.eq(start[4], d1, "not resettable: the session reuses the greeter's X server")
        t.ok(T.wait(lambda: "session started: leaving" in L.greeter_log() or "signal 15: leaving" in L.greeter_log(), 5),
             "not resettable: the greeter leaves after the session start")
        t.ok(not fell_back(L), "no fallback")


def gtkfallback():
    """The REAL lightdm-gtk-greeter as the fallback (reads /etc/lightdm/lightdm-gtk-greeter.conf,
    writes only below the sandbox greeter HOME)."""
    env = {"NFUA_GREETER_CRASH": "after-connect", "NFUA_GREETER_FALLBACK": "/usr/sbin/lightdm-gtk-greeter"}
    with run(conf=PC, env=env) as L:
        t.ok(T.wait(lambda: L.log().count("Greeter connected") >= 2, 30),
             "real lightdm-gtk-greeter connected after the crash", L.greeter_log()[-600:])
        t.ok("greeter killed by signal 9: starting lightdm-gtk-greeter instead" in L.greeter_log(), "launcher logged why")
        time.sleep(3)
        shot("fallback-gtk-greeter")
        keys.type_text(PW)
        keys.press("Return")
        t.ok(T.wait(lambda: L.sessions(), 15), "signed in through lightdm-gtk-greeter", L.log()[-600:])


def lockout():
    """PAM's own words for a failed attempt (Wave B0 E2): the REAL pam_faillock (tally in the sandbox, deny=1)
    locks the account after one wrong password and says so at the next prompt. The greeter keeps both lines
    (it kept only the last one) and shows them in the "wrong" view after the failed answer (they were cleared
    at the answer and the view said only "The password is incorrect"); the right password does not sign in."""
    with run(conf=PC, faillock=True) as L:
        wait_ui(L, 20, state="lock")
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5)
        keys.type_text("wrong-one")
        keys.press("Return")
        u = wait_ui(L, 8, state="wrong")
        t.ok(u and not u.get("message"), "first wrong password: no PAM text yet, the plain words", u and u.get("message"))
        keys.press("Return")
        u = wait_ui(L, 5, state="signin")
        t.ok(u and T.wait(lambda: L.greeter_log().count("prompt 'Password: '") >= 2, 5), "OK: a new attempt")
        msg = T.wait(lambda: L.ui().get("message") if "minutes left" in (L.ui().get("message") or "") else None, 5) or ""
        t.ok("The account is locked due to 1 failed logins." in msg and "(10 minutes left to unlock)" in msg,
             "the new attempt: both lockout lines under the box", msg or L.ui().get("message"))
        shot("signin-locked-out")
        keys.type_text(PW)
        keys.press("Return")
        u = wait_ui(L, 8, state="wrong")
        msg = (u or {}).get("message") or ""
        t.ok(msg.startswith("The password is incorrect. Try again.\n") and "The account is locked due to 1 failed logins."
             in msg and "minutes left to unlock" in msg,
             "the failed answer: the wrong view keeps PAM's lockout lines", msg or L.greeter_log()[-800:])
        shot("wrong-locked-out")
        t.ok("authentication failed (PAM said: The account is locked" in L.greeter_log(), "the greeter log names PAM's reason")
        t.ok("ok" in (L.ui().get("rects") or {}), "OK is there under the longer text")
        t.eq(L.sessions(), [], "no session while the account is locked")
    with run(conf=PC) as L:                      # the normal service: no PAM text, the usual words
        wait_ui(L, 20, state="lock")
        keys.press("space")
        wait_ui(L, 5, state="signin", slide=1.0)
        T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5)
        keys.type_text("wrong-one")
        keys.press("Return")
        u = wait_ui(L, 8, state="wrong")
        t.ok(u and not u.get("message"), "a plain wrong password: no PAM text (the view says the password is incorrect)",
             u and u.get("message"))


class Monitors:
    """Two RandR monitors on the hidden Xvfb (xrandr --setmonitor; the real Qt xcb sees them): L (the Xvfb's own
    output) and R (primary, right). A held X connection keeps them (Xvfb resets user monitors when its last
    client leaves). Restored to the single screen afterwards."""

    def __init__(self):
        import ctypes
        self.x = ctypes.cdll.LoadLibrary("libX11.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.d = self.x.XOpenDisplay(None)

    @staticmethod
    def xrandr(*a):
        return subprocess.run(["xrandr"] + list(a), capture_output=True, text=True, timeout=10)

    def two(self):
        self.xrandr("--setmonitor", "L", "1920/500x2160/560+0+0", "screen")
        self.xrandr("--setmonitor", "*R", "1920/500x2160/560+1920+0", "none")
        return self.xrandr("--listactivemonitors").stdout

    def restore(self):
        for m in ("R", "L"):
            self.xrandr("--delmonitor", m)
        out = self.xrandr("--listactivemonitors").stdout
        if self.d:
            self.x.XCloseDisplay(self.d)
            self.d = None
        return out


def monitors():
    """RandR hotplug (Wave B0 E2): one view per monitor, the sign-in view on the primary one, kept in step
    when monitors come and go (before: made once at the start, so the sign-in view stayed on a monitor that
    was gone and a new monitor stayed empty)."""
    M = Monitors()
    try:
        mons = M.two()
        t.ok("*R 1920/500x2160/560+1920+0" in mons and "L 1920/500x2160/560+0+0" in mons,
             "stand-in: two RandR monitors on the hidden screen, R primary", mons)
        with run(conf="scale=1\n") as L:
            u = wait_ui(L, 20, state="lock")
            views = (u or {}).get("views") or []
            t.eq([v[:5] for v in views], [["R", 1920, 0, 1920, 2160], ["L", 0, 0, 1920, 2160]],
                 "start: the sign-in view on the primary monitor R, the picture on L", views)
            keys.press("space")
            u = T.wait(lambda: ui_is(L, state="signin", slide=1.0) if all(v[5] == 1.0 for v in L.ui().get("views", []))
                       else None, 5)
            t.ok(u, "slide-up: the other monitor follows", L.ui().get("views"))
            M.xrandr("--delmonitor", "R")             # the primary monitor is unplugged
            u = T.wait(lambda: L.ui() if [v[:5] for v in L.ui().get("views", [])] == [["L", 0, 0, 1920, 2160]] else None, 6)
            t.ok(u, "primary monitor unplugged: the sign-in view moves to L, no view left on the gone monitor",
                 L.ui().get("views"))
            t.ok("screens: sign-in on L 1920x2160+0+0, 0 other(s)" in L.greeter_log(), "the greeter logged the move")
            r = (L.ui().get("rects") or {}).get("field")
            t.ok(r and r[0] < 1920, "the password box is on L now", r)
            shot("monitor-unplugged")
            M.xrandr("--setmonitor", "*R", "1920/500x2160/560+1920+0", "none")   # plugged in again, primary
            u = T.wait(lambda: L.ui() if [v[:5] for v in L.ui().get("views", [])] ==
                       [["R", 1920, 0, 1920, 2160], ["L", 0, 0, 1920, 2160]] else None, 6)
            t.ok(u, "monitor plugged in again (primary): sign-in back on R, a picture view on L", L.ui().get("views"))
            t.ok(u and all(v[5] == 1.0 and v[6] for v in u["views"]),
                 "the new view is shown at the sign-in view's slide", u and u.get("views"))
            shot("monitor-plugged")
            keys.type_text(PW)
            keys.press("Return")
            t.ok(T.wait(lambda: L.sessions(), 10), "the keyboard still reaches the sign-in view: signed in")
    finally:
        out = M.restore()
        t.ok(" L" not in out and " R" not in out, "monitors restored to the hidden screen's own one", out)


SECTIONS = {"basic": basic, "defaults": distro_defaults, "power": power, "fallback": fallback, "users": users, "preselect": preselect, "manual": manual,
            "switch": switch, "switch_reset": switch_reset, "reset": reset, "idlecode": idlecode, "noreset": noreset, "idle": idle, "autologin": autologin, "hard": hard,
            "gtkfallback": gtkfallback, "lockout": lockout, "monitors": monitors, "package": package}

if __name__ == "__main__":
    for name, fn in SECTIONS.items():
        if not ONLY or name in ONLY:
            t.section(fn, name)
    testing.qt_exit(t)
