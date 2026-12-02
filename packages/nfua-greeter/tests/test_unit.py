#!/usr/bin/env python3
"""Checks without a screen or LightDM (run under nfua_noscreen): settings file, prompt wording,
the launcher's fallback logic with stand-in greeters, the greeter's guards, the binding's
symbols, and the pinned copy of the lock screen's look."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "greeter"))
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")      # old name: read fallback only
                or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "nfua-common"))
from nfua_common.testing.check import Checks  # noqa: E402

if os.environ.get("DISPLAY"):
    sys.exit("test_unit: run without a screen (nfua_noscreen)")
t = Checks("nfua-greeter unit")
TMP = tempfile.mkdtemp(prefix="nfua-greeter-unit-", dir=os.environ.get("W") or None)
LAUNCH = os.path.join(ROOT, "greeter", "nfua-greeter-launch")
GREETER = os.path.join(ROOT, "greeter", "greeter.py")


def lockscreen_folder():
    """The lock screen project, found the way tools/sync-lockui.py finds it (apps.folder)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync_lockui", os.path.join(ROOT, "tools", "sync-lockui.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.LOCKSCREEN


def font_tests():
    """The interface font: settings key, the hook into the pinned drawing code, install's lookup."""
    import conf as C
    p = os.path.join(TMP, "font.conf")
    with open(p, "w") as f:
        f.write("[greeter]\nfont-family=Liberation Sans\n")
    t.eq(C.load(p)["font-family"], "Liberation Sans", "font-family with a space is read")
    with open(p, "w") as f:
        f.write("[greeter]\nfont-family=../evil<x>\n")
    t.eq(C.load(p)["font-family"], "sans-serif", "a bad font-family keeps the default")
    t.eq(C.load(os.path.join(TMP, "missing.conf"))["font-family"], "sans-serif", "no settings file: sans-serif")
    import view
    view.set_font_family("Liberation Sans")
    t.eq(view.lockui.ui_family(), "Liberation Sans", "the drawing code uses the greeter's family")
    view.set_font_family("")
    t.eq(view.lockui.ui_family(), "sans-serif", "empty family: sans-serif")
    sys.path.insert(0, ROOT)
    import install as I
    fam = I.ui_font_family()
    t.ok(isinstance(fam, str) and fam and C._value("family", fam, None) == fam,
         "install.py finds the shell's ui font role (or sans-serif)", fam)
    saved = os.environ.pop("NFUA_COMMON", None), os.environ.pop("WIN10COMMON", None)
    try:
        r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import install; "
                            "print(install.ui_font_family())" % ROOT], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "HOME": TMP, "NFUA_COMMON": os.path.join(TMP, "no-lib")})
        t.eq(r.stdout.strip(), "sans-serif", "no library found: sans-serif", r.stderr[-300:])
    finally:
        for k, v in zip(("NFUA_COMMON", "WIN10COMMON"), saved):
            if v is not None:
                os.environ[k] = v
    # H-39: fonts by role only: no tracked file (code, docs, tests) names the old proprietary
    # family; the greeter itself (user lightdm, no library) takes the family from its settings file
    old = ("se" + "goe").encode()
    files = subprocess.run(["git", "-C", ROOT, "ls-files", "-z"], capture_output=True).stdout.split(b"\0")
    named = []
    for rel in (f.decode() for f in files if f):
        try:
            with open(os.path.join(ROOT, rel), "rb") as f:
                if old in f.read().lower():
                    named.append(rel)
        except OSError:
            pass
    t.ok(files and not named, "no tracked file names the old font family (fonts by role)", named)
    gsrc = open(GREETER, encoding="utf-8").read() + open(os.path.join(ROOT, "greeter", "view.py"), encoding="utf-8").read()
    t.ok("from nfua_common import fonts" not in gsrc, "the greeter takes its family from its settings, not the library")
    import lockscreen as L
    from lockscreen import settings as S
    t.eq(L.env("CANSUSPEND", environ={"NFUA_LOCKSCREEN_CANSUSPEND": "no"}), "no", "stand-in env(): the new name")
    t.eq(L.env("CANSUSPEND", "d", environ={}), "d", "stand-in env(): default")
    old = os.environ.get("XDG_CACHE_HOME")
    os.environ["XDG_CACHE_HOME"] = os.path.join(TMP, "cache")
    try:
        t.eq(S.cache_dir(), os.path.join(TMP, "cache", L.APP), "stand-in cache_dir(): the greeter's own cache folder")
    finally:
        if old is None:
            os.environ.pop("XDG_CACHE_HOME")
        else:
            os.environ["XDG_CACHE_HOME"] = old


def conf_tests():
    import conf as C
    d = C.load(os.path.join(TMP, "missing.conf"))
    t.eq(d["scale"], "auto", "missing file: defaults")
    p = os.path.join(TMP, "bad.conf")
    with open(p, "w") as f:
        f.write("[greeter]\nscale=9\nclock-24h=perhaps\nidle-seconds=3\ncursor-theme=../../evil\n"
                "show-users=false\nsmooth-text=off\ncursor-size=48\n")
    d = C.load(p)
    t.eq(d["scale"], 4.0, "scale clamped to 4")
    t.eq(d["clock-24h"], True, "a bad bool keeps the default")
    t.eq(d["idle-seconds"], 10, "idle-seconds clamped to 10")
    t.eq(d["cursor-theme"], "NFUA-Cursors", "a cursor theme with / is refused (the default: the desktop's theme)")
    t.eq(C.KEYS["cursor-theme"][0], "NFUA-Cursors", "default cursor theme = the desktop's NFUA-Cursors")
    t.eq(d["show-users"], False, "show-users=false")
    t.eq(d["smooth-text"], False, "smooth-text=off")
    t.eq(d["cursor-size"], 48, "cursor-size=48")
    with open(p, "w") as f:
        f.write("not an ini file at all [[[")
    t.eq(C.load(p)["show-power"], True, "a broken file: defaults, no exception")
    vals = dict(C.load(os.path.join(TMP, "x")), picture="/usr/local/share/nfua-greeter/picture.png", scale=2.0,
                **{"clock-24h": False})
    p2 = os.path.join(TMP, "round.conf")
    with open(p2, "w") as f:
        f.write(C.render(vals))
    back = C.load(p2)
    t.eq({k: back[k] for k in vals}, vals, "render -> load gives the same values")
    cfg = C.lockview_cfg(back)
    t.ok(cfg["background"] == "picture" and cfg["clock_24h"] is False and cfg["show_network"] is False,
         "LockView cfg: picture, 12-hour clock, no network icon")
    t.eq(C.lockview_cfg(C.load(os.path.join(TMP, "x")))["background"], "blue", "no picture: the built-in blue")


def prompt_tests():
    import greeter as G
    P = G.Controller.placeholder
    t.eq(P("Password: ", True), "Password", "PAM 'Password: ' -> Password")
    t.eq(P("Пароль:", True), "Password", "Ukrainian PAM prompt -> Password")
    t.eq(P("login:", False), "User name", "'login:' -> User name")
    t.eq(P("New password: ", True), "New password", "other prompts keep their words")


def preselect_tests():
    """Which user the sign-in view starts on (Wave A 2026-11-27): stand-in user lists, no LightDM."""
    import greeter as G
    C = G.choose_user
    three = ["aaron", "maria", "nfuatest"]          # as liblightdm lists them: the alphabetical first is aaron
    t.eq(C(three, "", "", 0, {}, "", []), ("aaron", "first in the list"), "nothing known: the first (as before)")
    t.eq(C(three, "", "", 0, {"aaron": 100, "maria": 300, "nfuatest": 200}, "", [])[0], "maria",
         "multi-user: the newest AccountsService LoginTime wins over the alphabetical first")
    t.eq(C(three, "", "", 0, {"maria": 300, "nfuatest": 900}, "maria", [])[0], "nfuatest",
         "the newest sign-in wins over this greeter's cache (an autologin after it counts)")
    t.eq(C(three, "", "", 0, {"ghost": 999, "maria": 5}, "", [])[0], "maria", "a time for a user not listed is ignored")
    t.eq(C(three, "", "", 0, {}, "maria", []), ("maria", "this greeter's last user"),
         "no login times: this greeter's last user (as before)")
    t.eq(C(three, "", "nfuatest", 0, {}, "", []), ("nfuatest", "autologin user"),
         "no times, no cache: the autologin user (timeout 0), not the alphabetical first")
    t.eq(C(three, "", "nfuatest", 0, {}, "maria", [])[0], "maria", "the greeter's last user before the autologin user")
    t.eq(C(three, "", "", 0, {}, "", ["maria"])[0], "maria", "then a user with an open session")
    t.eq(C(three, "maria", "nfuatest", 5, {"aaron": 999}, "aaron", []), ("maria", "LightDM select-user hint"),
         "LightDM's select-user hint first")
    t.eq(C(three, "", "nfuatest", 5, {"aaron": 999}, "aaron", []), ("nfuatest", "autologin timer"),
         "the autologin user while its timer runs")
    t.eq(C(three, "", "", 0, {}, "gone", []), ("aaron", "first in the list"), "a cached user no longer listed is skipped")
    t.eq(C(["solo"], "", "", 0, {}, "", []), ("solo", "first in the list"), "single user: that user")
    t.eq(C(["solo"], "", "", 0, {"solo": 1}, "x", [])[0], "solo", "single user: unchanged whatever is known")
    t.eq(C([], "x", "y", 5, {"x": 1}, "x", ["x"]), ("", "none"), "no users: none selected")


def launcher(greeter_body, env=None, wait=None, term_after=None):
    """Runs the launcher with a stand-in greeter.py; returns (rc, stderr, fallback-log)."""
    d = tempfile.mkdtemp(dir=TMP)
    with open(os.path.join(d, "greeter.py"), "w") as f:
        f.write(greeter_body)
    fb = os.path.join(d, "fallback.sh")
    with open(fb, "w") as f:
        f.write('#!/bin/sh\necho "fallback GDK_SCALE=$GDK_SCALE" >> %s/fallback.log\n' % d)
    os.chmod(fb, 0o755)
    run = os.path.join(d, "run")
    os.makedirs(run)
    e = {"PATH": "/usr/bin:/bin", "NFUA_HARNESS": os.environ.get("NFUA_HARNESS", "noscreen"),
         "NFUA_GREETER_TEST": "1", "NFUA_GREETER_DIR": d, "NFUA_GREETER_FALLBACK": fb,
         "XDG_RUNTIME_DIR": run, "MARK": d}
    if wait:
        e["NFUA_GREETER_WAIT"] = str(wait)
    e.update(env or {})
    p = subprocess.Popen(["/bin/sh", LAUNCH], env=e, stderr=subprocess.PIPE, text=True, start_new_session=True)
    if term_after:
        end = time.monotonic() + 10
        while time.monotonic() < end and not os.path.exists(os.path.join(d, "started")):
            time.sleep(0.05)
        time.sleep(term_after)
        p.send_signal(signal.SIGTERM)
    try:
        _out, err = p.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        _out, err = p.communicate()
    fbl = open(os.path.join(d, "fallback.log")).read() if os.path.exists(os.path.join(d, "fallback.log")) else ""
    return p.returncode, err, fbl, d


READY = ("import os, sys, time, signal\nopen(os.environ['MARK'] + '/started', 'w').close()\n"
         "signal.signal(signal.SIGTERM, lambda *a: (open(os.environ['MARK'] + '/got-term', 'w').close(), os._exit(0)))\n"
         "open(os.environ['NFUA_GREETER_READY'], 'w').write('ready\\n')\n")


def launcher_tests():
    rc, err, fb, _ = launcher(READY + "sys.exit(0)\n")
    t.ok(rc == 0 and not fb, "greeter exits 0 after a session: launcher exits 0, no fallback", err)
    rc, err, fb, _ = launcher("raise SystemExit(1)\n")
    t.ok("fallback GDK_SCALE=1" in fb and "greeter exited with 1" in err,
         "exit 1 before anything was measured, scale auto: fallback at 1x", (err, fb))
    for conf, measured, want in (("scale=2\n", None, "2"), ("scale=1.5\n", None, "1"), ("scale=1.75\n", None, "2"),
                                 ("scale=3\n", "1", "3"), ("scale=auto\n", "2", "2"), ("", "1.5", "1"),
                                 ("", "2.25", "2"), ("", "1.75", "2"), ("", "x;rm -rf /", "1"), ("scale=bad\n", None, "1")):
        body = ("import os, sys\n" + ("open(os.environ['NFUA_GREETER_READY'] + '.scale', 'w').write(%r)\n" % measured
                                       if measured is not None else "") + "sys.exit(1)\n")
        cf = os.path.join(TMP, "launch-scale.conf")
        with open(cf, "w") as f:
            f.write("[greeter]\n" + conf)
        rc, err, fb, _ = launcher(body, env={"NFUA_GREETER_CONF": cf})
        t.ok("fallback GDK_SCALE=%s\n" % want in fb, "fallback scale: settings %r, measured %r -> GDK_SCALE=%s"
             % (conf.strip() or "(none)", measured, want), (err, fb))
    rc, err, fb, _ = launcher(READY + "time.sleep(0.3); sys.exit(70)\n")
    t.ok(fb and "greeter exited with 70" in err, "exit 70 after ready (a Python error): fallback", err)
    rc, err, fb, _ = launcher(READY + "time.sleep(0.3); os.kill(os.getpid(), 9)\n")
    t.ok(fb and "killed by signal 9" in err, "killed after ready: fallback", err)
    t0 = time.monotonic()
    rc, err, fb, d = launcher("import time, os\nopen(os.environ['MARK'] + '/pid', 'w').write(str(os.getpid()))\n"
                              "time.sleep(60)\n", wait=5)
    pid = int(open(os.path.join(d, "pid")).read())
    t.ok(fb and "no picture within 1 s" in err and time.monotonic() - t0 < 6, "no picture in time: fallback", err)
    t.ok(not os.path.exists("/proc/%d" % pid), "the hanging greeter was killed (by pid)")
    rc, err, fb, d = launcher(READY + "time.sleep(30)\n", term_after=0.5)
    t.ok(rc == 0 and not fb and os.path.exists(os.path.join(d, "got-term")),
         "TERM from LightDM: passed to the greeter, exit 0, no fallback", (rc, err))
    rc, err, fb, _ = launcher("", env={"NFUA_GREETER_DIR": os.path.join(TMP, "nowhere")})
    t.ok(fb and "no %s/nowhere/greeter.py" % TMP in err, "greeter files missing: fallback", err)
    rc, err, fb, d = launcher(READY + "sys.exit(0)\n")
    t.eq([n for n in os.listdir(os.path.join(d, "run")) if n.startswith("nfua-greeter-ready")], [],
         "the ready mark is removed")
    text = open(LAUNCH).read()
    test_block = text.split('if [ "$NFUA_GREETER_TEST" = 1 ]; then', 1)[1].split("fi", 1)[0]
    outside = text.replace(test_block, "")
    t.ok("NFUA_GREETER_DIR" not in outside and "NFUA_GREETER_FALLBACK:-" not in outside,
         "test overrides are read only with NFUA_GREETER_TEST=1")
    r = subprocess.run(["dash", "-n", LAUNCH], capture_output=True)
    t.eq(r.returncode, 0, "launcher is POSIX sh (dash -n)")


def guard_tests():
    base = {"PATH": "/usr/bin:/bin", "HOME": TMP}
    r = subprocess.run(["/usr/bin/python3", "-I", GREETER], env=dict(base, NFUA_HARNESS="noscreen", NFUA_GREETER_TEST="1",
                       DBUS_SYSTEM_BUS_ADDRESS="unix:path=/run/dbus/system_bus_socket", DISPLAY=":77"),
                       capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 3, "test mode on the real system bus: refused (exit 3)", r.stderr)
    r = subprocess.run(["/usr/bin/python3", "-I", GREETER], env=dict(base, NFUA_HARNESS="noscreen", NFUA_GREETER_TEST="1",
                       DBUS_SYSTEM_BUS_ADDRESS="unix:path=/tmp/x", DISPLAY=":0"), capture_output=True, text=True,
                       timeout=30)
    t.eq(r.returncode, 3, "test mode on :0: refused (exit 3)")
    r_no_h = subprocess.run(["/usr/bin/python3", "-I", GREETER], env=dict(base, NFUA_GREETER_TEST="1",
                            DBUS_SYSTEM_BUS_ADDRESS="unix:path=/run/dbus/system_bus_socket", DISPLAY=":77"),
                            capture_output=True, text=True, timeout=30)
    t.ok(r_no_h.returncode == 2 and "not started by LightDM" in r_no_h.stderr,
         "X-4: NFUA_GREETER_TEST=1 without harness marker does not activate test mode", r_no_h.stderr)
    r = subprocess.run(["/usr/bin/python3", "-I", GREETER], env=base, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 2 and "not started by LightDM" in r.stderr, "without LightDM's pipes: exit 2", r.stderr)
    r = subprocess.run(["/usr/bin/python3", "-I", GREETER, "--demo", "clock", "--shot", "/tmp/x.png"],
                       env=dict(base, DISPLAY=":0"), capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 2, "--demo refuses the real screen")


def status_cli_tests():
    """M-161: greeter.py --status is stdlib-only, fast (< 0.5 s), needs no DISPLAY/DBUS/LightDM, exits 0."""
    keys = {"app", "mode", "installed", "xgreeter", "seat_conf", "settings_conf", "greeter_log"}
    for label, env in (
        ("minimal env", {"PATH": "/usr/bin:/bin"}),
        ("NFUA_GREETER_TEST=1 without DISPLAY or DBUS", {"PATH": "/usr/bin:/bin", "NFUA_GREETER_TEST": "1"}),
    ):
        t0 = time.monotonic()
        r = subprocess.run(["/usr/bin/python3", "-I", GREETER, "--status"], env=env,
                           capture_output=True, text=True, timeout=10)
        dt = time.monotonic() - t0
        t.eq(r.returncode, 0, "--status (%s): exit 0" % label, r.stderr)
        t.ok(dt < 0.5, "--status (%s): fast (%.3fs < 0.5s)" % (label, dt), dt)
        t.eq(r.stderr, "", "--status (%s): no stderr" % label)
        try:
            data = json.loads(r.stdout)
        except ValueError:
            data = None
        t.ok(isinstance(data, dict) and keys.issubset(data), "--status (%s): valid JSON with expected keys" % label, r.stdout)
        if isinstance(data, dict):
            t.eq(data.get("app"), "nfua-greeter", "--status (%s): app name" % label)
            t.ok(data.get("mode") in ("packaged", "local"), "--status (%s): mode" % label, data.get("mode"))
            t.ok(isinstance(data.get("installed"), bool) and isinstance(data.get("xgreeter"), bool),
                 "--status (%s): boolean installed/xgreeter fields" % label, data)
    probe = ("import json, runpy, sys; sys.argv = ['greeter.py', '--status'];\n"
             "try:\n    runpy.run_path(%r, run_name='__main__')\n"
             "except SystemExit as e:\n    rc = e.code\nelse:\n    rc = 0\n"
             "bad = [m for m in ('PyQt6', 'ldm', 'x11', 'view', 'screens', 'conf', 'xkb') if m in sys.modules]\n"
             "print('MODS', json.dumps({'rc': rc, 'bad': bad}))\n" % GREETER)
    r = subprocess.run(["/usr/bin/python3", "-I", "-c", probe], env={"PATH": "/usr/bin:/bin"},
                       capture_output=True, text=True, timeout=10)
    mods_line = [ln for ln in r.stdout.splitlines() if ln.startswith("MODS ")]
    t.ok(r.returncode == 0 and mods_line, "--status stdlib-only probe ran", (r.stdout, r.stderr))
    if mods_line:
        info = json.loads(mods_line[0][5:])
        t.eq(info, {"rc": 0, "bad": []}, "--status imports no GUI/LightDM/X11/conf modules")
    r_bad = subprocess.run(["/usr/bin/python3", "-I", GREETER, "--status", "--unknown-flag"],
                           env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=10)
    t.eq(r_bad.returncode, 2, "--status with unknown flag still exits 2")


def binding_tests():
    import ldm
    t.ok(callable(ldm.Greeter) and callable(ldm.power), "binding loads liblightdm (no call made: no bus here)")
    names = [n for n in dir(ldm) if n.startswith("_") and not n.startswith("__")]
    t.ok(len(names) > 30, "every liblightdm symbol bound at import (%d)" % len(names))
    buf = bytearray(b"secret")
    import ctypes
    seen = {}

    def fake(g, ptr, err):
        seen["v"] = ctypes.string_at(ptr)
        return 1
    real = ldm._respond
    try:
        ldm._respond = lambda g, ptr, err: fake(g, ptr, err)
        gr = ldm.Greeter.__new__(ldm.Greeter)
        gr.g = None
        gr.respond(buf)
    finally:
        ldm._respond = real
    t.eq(seen.get("v"), b"secret", "respond hands liblightdm a C string from the buffer itself")
    t.eq(bytes(buf), b"secret", "the buffer is left as it was (the greeter wipes it)")


def lockscreen_head(src, path):
    """PATH as committed at the lock screen project's HEAD, or None when SRC is not its own git work tree
    (an exported snapshot without .git: `git show` then prints nothing, or a parent repo answers)."""
    try:
        top = subprocess.run(["git", "-C", src, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             timeout=20)
        if top.returncode != 0 or os.path.realpath(top.stdout.strip()) != os.path.realpath(src):
            return None
        r = subprocess.run(["git", "-C", src, "show", "HEAD:" + path], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 and r.stdout.strip() else None


def lockscreen_drift(src):
    """Compares the pinned copy and the stand-in settings with the lock screen at SRC. Returns None when
    checked, else why it was NOT TESTED (no project there, or a snapshot without git history)."""
    if not src or not os.path.isdir(src):
        return "no lock screen project at %s" % src
    real = lockscreen_head(src, "lockscreen/settings.py")
    if real is None or "LAYOUT_LABELS =" not in real or "KEYS = {" not in real:
        return "%s has no git history with lockscreen/settings.py (an exported snapshot?)" % src
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/sync-lockui.py"), "--check"], capture_output=True,
                       text=True, env=dict(os.environ, NFUA_LOCKSCREEN_SRC=src))
    print("NOTE lock screen drift check: %s" % (r.stdout.strip() or r.stderr.strip()[-200:]))
    ns = {}
    labels = real.split("LAYOUT_LABELS =", 1)[1].split("\n", 1)[0]
    ns["L"] = eval(labels, {})                       # a dict literal from the lock screen's own file
    sys.path.insert(0, os.path.join(ROOT, "greeter/vendor"))
    from lockscreen import settings as S
    t.eq(S.LAYOUT_LABELS, ns["L"], "stand-in LAYOUT_LABELS = the lock screen's")
    import re
    block = real.split("KEYS = {", 1)[1].split("\n}", 1)[0]
    keys = set(re.findall(r'^    "([a-z_0-9]+)"', block, re.M))
    t.eq(set(S.DEFAULTS), keys, "stand-in settings keys = the lock screen's keys")
    return None


def vendor_tests():
    v = json.load(open(os.path.join(ROOT, "greeter/vendor/VENDOR.json")))
    import hashlib
    for name, digest in v["files"].items():
        t.eq(hashlib.sha256(open(os.path.join(ROOT, "greeter/vendor", name), "rb").read()).hexdigest(), digest,
             "pinned copy %s unchanged since the sync (%s)" % (name, v["commit"]))
    why = lockscreen_drift(lockscreen_folder())
    if why:
        print("NOTE lock screen drift check: NOT TESTED (%s)" % why)


def vendor_licence_tests():
    """greeter/vendor/ is NFUA's own lock-screen code: its SOURCE.txt says so with a Licence: line the shell's licence
    classifier reads (nfua-shell licences.py), so the release gate finds no unknown file there (M3 W-FIX c)."""
    src = open(os.path.join(ROOT, "greeter/vendor/SOURCE.txt")).read()
    t.ok("Licence: Unlicense" in src and "VENDOR.json" in src and "not third-party" in src,
         "vendor/SOURCE.txt: NFUA's own code, Unlicense, points at VENDOR.json")
    shell = os.environ.get("NFUA_SHELL_DIR") or os.path.join(os.path.dirname(ROOT), "nfua-shell")
    if not os.path.isfile(os.path.join(shell, "licences.py")):
        print("NOTE vendor licence class: NOT TESTED (no nfua-shell licences.py at %s)" % shell)
        return
    sys.path.insert(0, shell)
    try:
        import licences
    finally:
        sys.path.remove(shell)
    res = licences.classify(ROOT)
    t.eq([f for f, _why in res["unknown"] if f.startswith("greeter/vendor/")], [],
         "the shell's licence classifier finds no unknown file under greeter/vendor/")
    t.eq((res["third"].get("greeter/vendor") or {}).get("spdx"), "Unlicense",
         "greeter/vendor/ is classed Unlicense (its SOURCE.txt)")
    t.ok("SOURCE.txt" not in open(os.path.join(ROOT, "install.py")).read(),
         "the note is not installed (install.py's program file list is unchanged)")


def vendor_snapshot_tests():
    """A whole-shell run may hand over the lock screen as an exported snapshot without .git: the drift
    check then says NOT TESTED instead of failing with an exception (it once did: IndexError)."""
    src = lockscreen_folder()
    snap = os.path.join(TMP, "lockscreen-snapshot")
    os.makedirs(os.path.join(snap, "lockscreen"), exist_ok=True)
    real = os.path.join(src, "lockscreen", "settings.py") if src else ""
    with open(os.path.join(snap, "lockscreen", "settings.py"), "w") as f:
        f.write(open(real).read() if os.path.isfile(real) else 'LAYOUT_LABELS = {}\nKEYS = {\n}\n')
    before = t.failed
    try:
        why = lockscreen_drift(snap)
    except Exception as e:  # noqa: BLE001
        why = e
    t.ok(isinstance(why, str) and "no git history" in why, "snapshot without .git: drift check NOT TESTED", why)
    t.eq(t.failed, before, "... and no check failed")
    t.ok(isinstance(lockscreen_drift(os.path.join(TMP, "no-such-project")), str), "no project: NOT TESTED")


def cursor_tests():
    """The cursor theme: the greeter's own copy first, then the system folders; install.py copies a theme
    that only the user's home has (the user lightdm cannot read it)."""
    import greeter as G
    t.eq(G.cursor_path()[0], os.path.join(ROOT, "greeter", "cursors"), "cursor path: the greeter's own copy first")
    t.ok({"/usr/share/icons", "/usr/local/share/icons"} <= set(G.cursor_path()), "then the system folders")
    sysd, own = os.path.join(TMP, "cur-sys"), os.path.join(TMP, "cur-own")
    os.makedirs(os.path.join(sysd, "Plain", "cursors"), exist_ok=True)
    os.makedirs(os.path.join(own, "Plain", "cursors"), exist_ok=True)
    os.makedirs(os.path.join(sysd, "NoCursors"), exist_ok=True)
    t.eq(G.cursor_theme_dir("Plain", [own, sysd]), os.path.join(own, "Plain"), "the first folder on the path wins")
    t.eq(G.cursor_theme_dir("NoCursors", [own, sysd]), None, "a folder without cursors/ is no theme")
    t.eq(G.cursor_theme_dir("Missing", [own, sysd]), None, "missing theme: None (the system default cursor)")
    sys.path.insert(0, ROOT)
    import install as I
    home = os.path.join(TMP, "cur-home")
    theme = os.path.join(home, ".local/share/icons/Test-Cursors")
    os.makedirs(os.path.join(theme, "cursors"), exist_ok=True)
    with open(os.path.join(theme, "index.theme"), "w") as f:
        f.write("[Icon Theme]\nName=Test\n")
    with open(os.path.join(theme, "cursors", "default"), "wb") as f:
        f.write(b"Xcur" + b"\0" * 60)
    os.symlink("default", os.path.join(theme, "cursors", "left_ptr"))
    os.symlink("/etc/hostname", os.path.join(theme, "cursors", "abs_link"))
    os.symlink("../../../secret", os.path.join(theme, "cursors", "escape"))
    with open(os.path.join(home, ".local/share/icons/secret"), "w") as f:
        f.write("x")
    os.makedirs(os.path.join(home, ".icons"), exist_ok=True)
    os.symlink("../.local/share/icons/Test-Cursors", os.path.join(home, ".icons", "Test-Cursors"))
    root = os.path.join(TMP, "cur-root")
    p = I.Paths(root, running="lightdm-gtk-greeter")
    t.eq(I.cursor_source(p, "Test-Cursors", home), os.path.realpath(theme), "a theme only the user has: copied")
    t.eq(I.cursor_source(p, "Other", home), None, "a theme nobody has: nothing to copy")
    t.eq(I.cursor_source(p, "..", home), None, "a dot name: refused")
    t.eq(sorted(I.cursor_entries(os.path.realpath(theme))),
         [("cursors/default", None), ("cursors/left_ptr", "default"), ("index.theme", None)],
         "files + relative alias links; absolute and escaping links left out")
    os.makedirs(os.path.join(root, "usr/share/icons/Test-Cursors/cursors"), exist_ok=True)
    t.eq(I.cursor_source(p, "Test-Cursors", home), None, "the system has the theme: no copy")


def install_guard_tests():
    sys.path.insert(0, ROOT)
    import install as I
    t.ok(I.in_test_harness(), "this run counts as a test harness for install.py")
    t.raises(I.Refused, lambda: I.sudo(["rm", "-f", "/nonexistent"]), "install.sudo() refuses inside the harness")
    t.raises(I.Refused, lambda: I.sudo(["cat", "/nonexistent"], write=False), "even for reading")
    trap = tempfile.mkdtemp(dir=TMP)
    rec = os.path.join(trap, "sudo-calls")
    with open(os.path.join(trap, "sudo"), "w") as f:
        f.write('#!/bin/sh\nprintf "%%s\\n" "$*" >> %s\nexit 1\n' % rec)
    os.chmod(os.path.join(trap, "sudo"), 0o755)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--undo"], capture_output=True, text=True,
                       timeout=60, env=dict(os.environ, NFUA_GREETER_TEST="1", PATH=trap + ":/usr/bin:/bin"))
    t.ok(r.returncode == 1 and "refused inside a test harness" in r.stdout and not os.path.exists(rec),
         "install.py --undo without --root inside harness: refused without calling sudo", r.stdout[-200:])


def scale_tests():
    sys.path.insert(0, os.path.join(ROOT, "greeter"))
    import screens as S

    def o(w, h, mm_w, mm_h, x=0, y=0, primary=False, name="o"):
        return {"name": name, "x": x, "y": y, "w": w, "h": h, "mm_w": mm_w, "mm_h": mm_h, "primary": primary}
    two = [o(1920, 1080, 531, 299, name="left"), o(1920, 1080, 531, 299, x=1920, name="right")]
    t.eq(S.auto_scale(S.pick_primary(two)), 1.0, "2 x 24\" 1080p (3840 px root): 100 %, not 200 %")
    t.eq(S.pick_primary(two)["name"], "left", "no primary set: the output at 0,0")
    two[1]["primary"] = True
    t.eq(S.pick_primary(two)["name"], "right", "the primary output when one is set")
    t.eq(S.auto_scale(o(3440, 1440, 800, 335)), 1.0, "34\" 3440x1440 ultrawide: 100 %")
    t.eq(S.auto_scale(o(3840, 2160, 698, 393)), 1.5, "32\" 4K: 150 %")
    t.eq(S.auto_scale(o(3840, 2160, 597, 336)), 1.75, "27\" 4K: 175 %")
    t.eq(S.auto_scale(o(2560, 1440, 597, 336)), 1.0, "27\" 1440p: 100 %")
    t.eq(S.auto_scale(o(1920, 1080, 344, 194)), 1.5, "15.6\" 1080p laptop: 150 %")
    t.eq(S.auto_scale(o(2560, 1600, 286, 179)), 2.0, "13\" 2560x1600 laptop: 200 % (225 would leave < 720 px)")
    t.eq(S.auto_scale(o(1366, 768, 293, 165)), 1.0, "1366x768 laptop: 100 % (720 logical px stay)")
    t.eq(S.auto_scale(o(1280, 800, 0, 0)), 1.0, "VM 1280x800 without a size: 100 %")
    t.eq(S.auto_scale(o(3840, 2160, 16, 9)), 2.0, "4K TV whose EDID gives the aspect (16x9) as size: by height, 200 %")
    t.eq(S.auto_scale(o(3840, 2160, 1600, 900)), 1.0, "72\" 4K TV (61 dpi): 100 %")
    t.eq(S.auto_scale(o(3840, 2160, 0, 0)), 2.0, "4K without a size: 200 %")
    t.eq(S.auto_scale(o(1920, 1080, 0, 0)), 1.0, "1080p without a size: 100 %")
    t.eq(S.auto_scale(o(1600, 900, 120, 68)), 1.25, "tiny high-DPI panel: capped so 720 logical px stay")
    t.eq(S.auto_scale(None), 1.0, "no output at all: 100 %")
    # AUD-37: aligned with nfua_common.scale (multi-monitor FIT_MIN_HEIGHT clamp + clean import)
    t.ok(S._scale_mod() is not None, "AUD-37: nfua_common.scale imported cleanly")
    docked = [o(1366, 768, 293, 165, name="eDP-1"), o(3840, 2160, 597, 336, x=1366, primary=True, name="DP-1")]
    t.eq(S.fit_outputs(docked), 1.0, "AUD-37: docked 4K primary + 1366x768 laptop clamps to 1.0 (FIT_MIN_HEIGHT)")
    dual = [o(1920, 1080, 531, 299, name="HDMI-1"), o(3840, 2160, 597, 336, x=1920, primary=True, name="DP-1")]
    t.eq(S.fit_outputs(dual), 1.5, "AUD-37: 27\" 4K primary (1.75) + 1080p clamps to 1.5 (1080/1.5 = 720)")


def keep_tests():
    sys.path.insert(0, ROOT)
    import install as I
    d = tempfile.mkdtemp(dir=TMP)

    class P:
        conf = os.path.join(d, "nfua-greeter.conf")
    t.eq(I.kept_values(P), {}, "first install (no settings file): nothing kept, numlock = default")
    import conf as C
    t.eq(C.KEYS["numlock"][0], True, "R32: numlock default on at login screen")
    with open(P.conf, "w") as f:
        f.write("[greeter]\nnumlock=true\nscale=2\nclock-24h=false\n")
    t.eq(I.kept_values(P), {"numlock": True}, "re-install keeps the installed numlock=true (this PC), nothing else")
    with open(P.conf, "w") as f:
        f.write("[greeter]\nnumlock=false\n")
    t.eq(I.kept_values(P), {"numlock": False}, "and an installed numlock=false")
    with open(P.conf, "w") as f:
        f.write("[greeter]\nresettable=false\n")
    t.eq(I.kept_values(P), {"resettable": False}, "re-install keeps an installed resettable=false")
    t.eq(C.KEYS["resettable"][0], False, "resettable default off everywhere (the user, 2026-11-27: until the :0 "
         "assumptions are fixed)")
    t.eq(C.load(os.path.join(TMP, "no-such.conf"))["resettable"], False, "no settings file: not resettable")
    with open(P.conf, "w") as f:
        f.write("not an ini file")
    t.eq(I.kept_values(P), {}, "a broken file: nothing kept")

def agent_gate_tests():
    """install.py refuses the real install / undo / trial / --root-rename when this process or ANY
    parent has an automation-session marker from nfua_common.automation (or fails closed at euid=0 on
    pid<=0, cycle, or unreadable /proc); --status and --dry-run stay allowed. All subprocess runs force
    NFUA_GREETER_TEST=1, pass --root <sandbox>, and keep a recording fake sudo first on PATH."""
    sys.path.insert(0, ROOT)
    import install as I
    from nfua_common import automation
    label = automation.label()
    t.eq(I.agent_prefixes(), automation.prefixes(), "install.py reads marker prefixes from nfua_common.automation")
    t.eq(I.agent_label(), label, "install.py reads session label from nfua_common.automation")
    proc = tempfile.mkdtemp(dir=TMP)

    def fake(pid, ppid, env, comm="sh"):
        d = os.path.join(proc, str(pid))
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "status"), "w").write("Name:\t%s\nPPid:\t%d\n" % (comm, ppid))
        open(os.path.join(d, "environ"), "wb").write(b"".join(k.encode() + b"=1\0" for k in env))
        open(os.path.join(d, "comm"), "w").write(comm + "\n")
    fake(30, 20, ["HOME", "PATH"]), fake(20, 10, ["HOME"]), fake(10, 1, ["HOME"], "xfce4-session")
    t.eq(I.agent_session(environ={"HOME": "/h"}, pid=30, proc=proc), None, "no agent env anywhere: allowed")
    t.ok((I.agent_session(environ={"CLAUDE_CODE_SESSION_ID": "x"}, pid=30, proc=proc) or "").startswith(
        "this process has CLAUDE_CODE_SESSION_ID"), "a CLAUDE* variable here (not only CLAUDECODE): refused")
    t.ok((I.agent_session(environ={"ANTIGRAVITY_AGENT": "1"}, pid=30, proc=proc) or "").startswith(
        "this process has ANTIGRAVITY_AGENT"), "ANTIGRAVITY_AGENT in env: refused")
    t.ok((I.agent_session(environ={"AGY_ACCOUNT": "x"}, pid=30, proc=proc) or "").startswith(
        "this process has AGY_ACCOUNT"), "AGY_ACCOUNT in env: refused")
    for pvar in ("CLAUDE_DESKTOP_STARTED_PATH", "ANTIGRAVITY_CLI", "AGY_ACCOUNT"):
        fake(20, 10, ["HOME", pvar], "bash")
        t.eq(I.agent_session(environ={"HOME": "/h"}, pid=30, proc=proc),
             "parent 20 (bash) has %s" % pvar, "a parent two levels up with %s: refused" % pvar)
    fake(20, 10, ["HOME"], "bash")
    fake(40, 40, ["HOME"])
    t.eq(I.agent_session(environ={}, pid=40, proc=proc), None, "non-root parent loop ends cleanly")
    t.ok(I.agent_session(environ={}, pid=40, proc=proc, euid=0) is not None,
         "root walk hitting ancestor cycle fails closed")
    t.ok(I.agent_session(environ={}, pid=0, proc=proc, euid=0) is not None,
         "root walk with pid <= 0 fails closed")
    t.ok(I.agent_session(environ={}, pid=-5, proc=proc) is not None,
         "invalid pid <= 0 fails closed")
    t.eq(I.agent_session(environ={}, pid=99, proc=proc), None, "an unreadable / gone parent is skipped (non-root)")
    t.ok(I.agent_session(environ={}, pid=99, proc=proc, euid=0) is not None,
         "root walk hitting unreadable / gone parent fails closed")
    # root walk with a readable clean tree up to pid 1 succeeds (normal user `sudo` run)
    t.eq(I.agent_session(environ={"HOME": "/h"}, pid=30, proc=proc, euid=0), None,
         "root walk with clean readable tree to pid 1: allowed")
    # deep parent chain exceeds max_depth and fails closed
    for idx in range(5):
        fake(100 + idx, 100 + idx + 1, ["HOME"], "sh")
    t.ok(I.agent_session(environ={}, pid=100, proc=proc, max_depth=3) is not None,
         "deep parent chain exceeding max_depth fails closed")

    bin_ = tempfile.mkdtemp(dir=TMP)
    sandbox = tempfile.mkdtemp(dir=TMP)
    rec = os.path.join(bin_, "sudo-calls")
    with open(os.path.join(bin_, "sudo"), "w") as f:
        f.write('#!/bin/sh\nprintf "%%s\\n" "$*" >> %s\nexit 1\n' % rec)
    os.chmod(os.path.join(bin_, "sudo"), 0o755)
    base = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    base["PATH"] = bin_ + ":/usr/bin:/bin"
    base["NFUA_GREETER_TEST"] = "1"
    inst = os.path.join(ROOT, "install.py")
    for var, val in (("CLAUDE_CODE_SESSION_ID", "gate-test"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        for args in (["--undo"], [], ["--trial"]):
            r = subprocess.run([sys.executable, inst, "--root", sandbox, "--gate-only"] + args,
                               capture_output=True, text=True, timeout=60, env=dict(base, **{var: val}))
            t.ok(r.returncode == 1 and ("started from an %s (this process has %s)" % (label, var)) in r.stdout,
                 "install.py %s with %s: refused" % (" ".join(args) or "(switch)", var), r.stdout[-300:])
        # the variable only in a PARENT shell (the child's own environment is clean)
        for args in (["--undo"], [], ["--trial"]):
            r = subprocess.run(["sh", "-c", 'env -u %s "$0" "$1" --root "$2" --gate-only %s; exit $?' % (
                                var, " ".join(args)), sys.executable, inst, sandbox],
                               capture_output=True, text=True, timeout=60, env=dict(base, **{var: val}))
            t.ok(r.returncode == 1 and label in r.stdout and ("has %s" % var) in r.stdout,
                 "install.py %s, %s only in the parent shell: refused" % (" ".join(args) or "(switch)", var), r.stdout[-300:])
        # P0: sudo clears os.environ on --root-rename / --root-rename --undo, parent walk still catches it
        fake(20, 10, ["HOME", var], "bash")
        for args in (["--root-rename"], ["--root-rename", "--undo"]):
            r = subprocess.run([sys.executable, inst, "--root", sandbox, "--gate-only", "--proc", proc,
                                "--pid", "30", "--euid", "0"] + args,
                               capture_output=True, text=True, timeout=60, env=base)
            t.ok(r.returncode == 1 and ("parent 20 (bash) has %s" % var) in r.stdout,
                 "install.py %s with sudo-cleared env + %s parent: refused" % (" ".join(args), var), r.stdout[-300:])
    fake(20, 10, ["HOME"], "bash")
    t.ok(not os.path.exists(rec), "the gate refused before any sudo (fake sudo never called)",
         open(rec).read() if os.path.exists(rec) else "")
    for args in (["--status"], ["--dry-run"], ["--undo", "--dry-run"]):
        r = subprocess.run([sys.executable, inst, "--root", sandbox, "--gate-only"] + args,
                           capture_output=True, text=True, timeout=60, env=dict(base, CLAUDE_CODE_SESSION_ID="gate-test"))
        t.ok(r.returncode == 0 and label not in r.stdout,
             "install.py %s stays allowed in an agent session" % " ".join(args), r.stdout[-300:])
    t.ok(not os.path.exists(rec), "gate-only never reached sudo")


def other_config_tests():
    """install.py reads lock screen / desktop / shell settings from ~/.config/nfua/<app> (with
    legacy.xdg_dir fallback for shell while legacy-names.txt is present); a fake HOME only."""
    sys.path.insert(0, ROOT)
    import install as I
    home, saved = tempfile.mkdtemp(dir=TMP), I.HOME
    I.HOME = home
    try:
        t.eq(I.lockscreen_settings(), {}, "no lock screen config: {}")
        ls_dir = os.path.join(home, ".config/nfua/lockscreen")
        os.makedirs(ls_dir)
        with open(os.path.join(ls_dir, "config.json"), "w") as f:
            json.dump({"background": "blue", "clock_24h": False}, f)
        t.eq(I.lockscreen_settings().get("clock_24h"), False, "lock screen settings from ~/.config/nfua/lockscreen")
        t.eq(I.shell_scale(), "auto", "no shell scale file in either folder: auto")
        os.makedirs(os.path.join(home, ".config/win10shell"))
        with open(os.path.join(home, ".config/win10shell/scale.json"), "w") as f:
            json.dump({"scale": 1.5}, f)
        t.eq(I.shell_scale(), 1.5, "shell scale from legacy folder when nfua/shell does not exist yet")
        os.makedirs(os.path.join(home, ".config/nfua/shell"))
        with open(os.path.join(home, ".config/nfua/shell/scale.json"), "w") as f:
            json.dump({"scale": 2}, f)
        t.eq(I.shell_scale(), 2.0, "shell scale from ~/.config/nfua/shell once it exists")
        pic = os.path.join(home, "wall.png")
        open(pic, "wb").close()
        os.makedirs(os.path.join(home, ".config/nfua/desktop"))
        with open(os.path.join(home, ".config/nfua/desktop/config.json"), "w") as f:
            json.dump({"wallpaper": {"image": pic}}, f)
        t.eq(I.lockscreen_picture({"background": "wallpaper"}), pic, "wallpaper picture from ~/.config/nfua/desktop")
        t.eq(I.other_config("desktop", "config.json"),
             os.path.join(home, ".config/nfua/desktop/config.json"), "other_config: ~/.config/nfua/desktop")
    finally:
        I.HOME = saved


def root_step_tests():
    """--root-rename runs as root (sudo -n python3 install.py --root-rename): commands then run
    without a sudo prefix, the self-check as lightdm through runuser, and BOTH the harness guard
    and agent_session() still hold even as root. euid faked here; nothing is run."""
    sys.path.insert(0, ROOT)
    import install as I
    saved = I.os.geteuid, I.ROOT_STEP[0], I.agent_session, {k: os.environ.get(k) for k in I.HARNESS_ENV}
    try:
        I.os.geteuid = lambda: 0
        I.ROOT_STEP[0] = True
        t.raises(I.Refused, lambda: I.sudo(["rm", "-f", "/nonexistent"]), "root step, inside the harness: sudo() refuses")
        t.raises(I.Refused, lambda: I.as_user("lightdm", ["true"]), "... and as_user() too")
        for k in I.HARNESS_ENV:
            os.environ.pop(k, None)
        I.agent_session = lambda *a, **k: "parent 20 (bash) has ANTIGRAVITY_AGENT"
        t.raises(I.Refused, lambda: I.sudo(["install", "-m", "0644", "a", "b"]),
                 "root step as root in agent session: sudo() still refuses")
        t.raises(I.Refused, lambda: I.as_user("lightdm", ["env", "-i", "x"]),
                 "root step as root in agent session: as_user() still refuses")
        I.agent_session = lambda *a, **k: None
        t.eq(I.sudo(["install", "-m", "0644", "a", "b"]), ["install", "-m", "0644", "a", "b"],
             "root step as root (clean session): the command runs as is (no sudo)")
        t.eq(I.as_user("lightdm", ["env", "-i", "x"]), ["runuser", "-u", "lightdm", "--", "env", "-i", "x"],
             "root step as root (clean session): the self-check runs as lightdm through runuser")
        I.ROOT_STEP[0] = False
        t.eq(I.sudo(["cat", "/x"], write=False), ["sudo", "-n", "cat", "/x"], "not the root step: sudo -n as before")
    finally:
        I.os.geteuid, I.ROOT_STEP[0], I.agent_session = saved[0], saved[1], saved[2]
        for k, v in saved[3].items():
            if v is not None:
                os.environ[k] = v
    t.ok(I.in_test_harness(), "harness variables restored")


RESET_CHILD = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, os.path.join(sys.argv[1], "vendor"))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
app = QApplication([])
import conf as C
import greeter as G
from view import GreeterView
out = {"screens": [s.name() for s in app.screens()], "primary": app.primaryScreen().name()}


class FakeG:
    hide_users = show_manual_login = False
    select_user = autologin_user = ""
    autologin_timeout = 0
    in_authentication = False
    is_authenticated = False
    lock_hint = False
    default_session = "xfce"
    cancelled = 0

    def __init__(self):
        self.calls = []

    def cancel(self):
        self.cancelled += 1

    def set_resettable(self, on=True):
        self.calls.append("set_resettable(%s)" % on)

    def connect(self):
        self.calls.append("connect")

    def start_session(self, key):
        self.calls.append("start_session(%s)" % key)


class FakeLdm:
    LightDMError = RuntimeError

    @staticmethod
    def users():
        return [{"name": "alex", "display_name": "Alex", "image": "", "logged_in": False, "session": "xfce"}]

    @staticmethod
    def login_times(names):
        return {}

    @staticmethod
    def can(what):
        return what != "suspend"


ctl = G.Controller.__new__(G.Controller)       # no LightDM, no X: only what on_reset / on_message / on_complete use
ctl.app, ctl.scale, ctl.g, ctl.ldm = app, 1.0, FakeG(), FakeLdm()
ctl.c = C.load(os.path.join(sys.argv[2], "none.conf"))
ctl.cfg = C.lockview_cfg(ctl.c)
ctl.pw, ctl.pw_lens, ctl.in_signin_auth, ctl.said_before = bytearray(), [], True, ""
ctl.GreeterView, ctl.shown, ctl.views = GreeterView, False, []
ctl.idle = QTimer()
ctl.state_file = None
ctl.v = ctl.new_view(secondary=False)
ctl.views = [ctl.v]
ctl.v.anim.valueChanged.connect(ctl.follow_slide)
ctl.sync_screens()
ctl.load_users()
out["views"] = [[getattr(v, "screen_name", ""), v.secondary, v.x()] for v in ctl.views]
# the sign-in view is up on every screen, with a half-typed attempt and a PAM line
for v in ctl.views:
    v.slide = 1.0
ctl.v.state, ctl.v.dots, ctl.v.message, ctl.v.power_menu = "signin", 3, "an old line", True
ctl.on_reset()
out["after_reset"] = [[v.state if v is ctl.v else "-", v.slide] for v in ctl.views]
out["reset_left"] = [ctl.v.dots, ctl.v.message, ctl.v.power_menu, ctl.g.cancelled]
# PAM's lines: both kept, shown with the failed answer
ctl.v.state, ctl.v.sel = "signin", 0
ctl.on_message("The account is locked due to 3 failed logins.", False)
ctl.on_message("(10 minutes left to unlock)", False)
out["message"] = ctl.v.message
ctl.on_complete()
out["wrong"] = [ctl.v.state, ctl.v.message]
ctl.v.slide = 1.0
ctl.v.grab()                                     # paint once: the OK button is placed under the text
out["ok_rect"] = "ok" in ctl.v.rects
# said at the prompt, then the answer failed: the plain text + PAM's lines
ctl.v.state, ctl.v.message, ctl.waiting_prompt, ctl.pending_submit = "signin", "", False, False
ctl.on_message("The account is locked due to 3 failed logins.", True)
ctl.g.respond = lambda secret: None
ctl.submit()
ctl.on_complete()
out["said_before"] = [ctl.v.state, ctl.v.message]
# Other user (no user selected): the notice
ctl.v.state, ctl.v.sel, ctl.v.message = "signin", -1, ""
ctl.on_message("Account expired.", True)
ctl.on_complete()
out["notice"] = [ctl.v.state, ctl.v.notice]
# resettable: set_resettable goes BEFORE connect (liblightdm sends it with the connect message and
# ignores it once connected); resettable=false never calls it
ctl.g = FakeG()
ctl.connect()
out["connect_calls_default"] = ctl.g.calls
ctl.c = dict(ctl.c, resettable=True)
ctl.g = FakeG()
ctl.connect()
out["connect_calls"] = ctl.g.calls
ctl.c = dict(ctl.c, resettable=False)
ctl.g = FakeG()
ctl.connect()
out["connect_calls_off"] = ctl.g.calls
# off (the default): the greeter leaves after starting the session, as before Wave B1
ctl.g = FakeG()
ctl.ldm.sessions = staticmethod(lambda: [{"key": "xfce", "name": "Xfce"}])
G.fatal_exit = lambda code=0: out.setdefault("exited_off", code)
ctl.v.state, ctl.v.sel, ctl.starting = "welcome", 0, False
ctl.start_session("alex")
QTimer.singleShot(300, app.quit)
app.exec()
out["off_start"] = [ctl.g.calls, out.get("exited_off"), getattr(ctl, "watch", None) is None or not ctl.watch.isActive()]
ctl.starting = False
# a started session, then LightDM's idle (lightdm 1.32 shows an idle greeter again after Sign out /
# switch-to-greeter WITHOUT a reset): everything the next sign-in needs is cleared at idle
ctl.c = dict(ctl.c, resettable=True)
ctl.g = FakeG()
G.fatal_exit = lambda code=0: out.setdefault("exited", code)
ctl.v.state, ctl.v.sel = "welcome", 0
ctl.start_session("alex")
out["after_start"] = [ctl.starting, "exited" in out, list(ctl.g.calls)]
for v in ctl.views:
    v.slide = 1.0
ctl.pw.extend(b"left")
ctl.pending_submit, ctl.waiting_prompt, ctl.in_signin_auth = True, False, True
ctl.on_idle()
out["after_idle"] = [ctl.starting, ctl.v.state, [v.slide for v in ctl.views], bytes(ctl.pw).decode(),
                     ctl.pending_submit, ctl.waiting_prompt, ctl.in_signin_auth, ctl.idled]
ctl.start_session("alex")
out["second_start"] = ctl.g.calls
QTimer.singleShot(50, app.quit)
app.exec()                                         # the late users refresh after idle must not fail
print("RESULT " + json.dumps(out))
"""


def reset_tests():
    """on_reset() puts EVERY screen back to the clock (it reset only the sign-in view's slide, so the other
    monitors stayed blurred), and PAM's lines of a failed attempt reach the wrong / notice views (only the last
    line was kept, and a failed answer hid it). Two offscreen screens; LightDM and X are stand-ins."""
    cfgfile = os.path.join(TMP, "screens.json")
    with open(cfgfile, "w") as f:
        json.dump({"screens": [{"name": "A", "x": 0, "y": 0, "width": 800, "height": 600, "logicalDpi": 96,
                                "logicalBaseDpi": 96, "dpr": 1},
                               {"name": "B", "x": 800, "y": 0, "width": 800, "height": 600, "logicalDpi": 96,
                                "logicalBaseDpi": 96, "dpr": 1}]}, f)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("QT_SCALE", "QT_SCREEN_SCALE", "DISPLAY"))}
    env.update(QT_QPA_PLATFORM="offscreen:configfile=" + cfgfile, QT_ENABLE_HIGHDPI_SCALING="0",
               XDG_CACHE_HOME=os.path.join(TMP, "cache"), NFUA_GREETER_CONF=os.path.join(TMP, "none.conf"))
    r = subprocess.run([sys.executable, "-c", RESET_CHILD, os.path.join(ROOT, "greeter"), TMP], env=env,
                       capture_output=True, text=True, timeout=60)
    line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
    t.ok(line, "the stand-in controller ran", (r.stdout + r.stderr)[-800:])
    if not line:
        return
    out = json.loads(line[0][7:])
    t.eq(out["views"], [["A", False, 0], ["B", True, 800]], "a view per screen: sign-in on the primary A, picture on B")
    t.eq(out["after_reset"], [["lock", 0.0], ["-", 0.0]], "LightDM reset: every screen back to the clock")
    t.eq(out["reset_left"], [0, "", False, 1], "reset: no dots, no PAM line, menus shut, auth cancelled")
    t.eq(out["message"], "The account is locked due to 3 failed logins.\n(10 minutes left to unlock)",
         "two PAM lines are both kept")
    t.eq(out["wrong"], ["wrong", "The account is locked due to 3 failed logins.\n(10 minutes left to unlock)"],
         "a failed attempt shows PAM's lines in the wrong view")
    t.ok(out["ok_rect"], "the wrong view with PAM's lines still has OK")
    t.eq(out["said_before"], ["wrong", "The password is incorrect. Try again.\nThe account is locked due to 3 failed logins."],
         "said at the prompt, answer failed: the plain text and PAM's line")
    t.eq(out["notice"], ["notice", "Account expired."], "Other user: PAM's reason is the notice")
    t.eq(out["connect_calls_default"], ["connect"], "default (off): set_resettable never called")
    t.eq(out["off_start"], [["start_session(xfce)"], 0, True],
         "off: the greeter leaves (exit 0) after starting the session, as before; no idle watch")
    t.eq(out["connect_calls"], ["set_resettable(True)", "connect"], "resettable=true: set_resettable before connect")
    t.eq(out["connect_calls_off"], ["connect"], "resettable=false: set_resettable never called")
    t.eq(out["after_start"], [True, False, ["start_session(xfce)"]],
         "resettable: the greeter stays after starting the session (LightDM idles it; leaving = a second greeter)")
    t.eq(out["after_idle"], [False, "lock", [0.0, 0.0], "", False, True, False, True],
         "idle: session-start flag, secret, pending answer cleared; every screen on the clock")
    t.eq(out["second_start"], ["start_session(xfce)", "start_session(xfce)"],
         "after idle (no reset): the next sign-in starts its session again")


AVATAR_CHILD = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication
import conf as C, view as V
from view import GreeterView

app = QApplication([])
lockui = V.lockui
tmp = sys.argv[2]

def sample(img, x0, y0, x1, y1):
    out = []
    for y in range(max(0, y0), min(img.height(), y1)):
        for x in range(max(0, x0), min(img.width(), x1)):
            out.append(img.pixelColor(x, y))
    return out

corrupt = os.path.join(tmp, "corrupt.face")
with open(corrupt, "wb") as f:
    f.write(b"not-an-image")

eps_payload = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 64 64\n0 0 64 64 rectfill\nshowpage\n"
eps_raw = os.path.join(tmp, "avatar.eps")
with open(eps_raw, "wb") as f:
    f.write(eps_payload)
eps_disguised = os.path.join(tmp, "disguised_eps.png")
with open(eps_disguised, "wb") as f:
    f.write(eps_payload)
bmp_disguised = os.path.join(tmp, "disguised_bmp.png")
src_bmp = QImage(64, 64, QImage.Format.Format_ARGB32)
src_bmp.fill(QColor("#ff00ff"))
src_bmp.save(bmp_disguised, "BMP")

cases = {}
saved_defaults = lockui.DEFAULT_AVATAR_PATHS
lockui.DEFAULT_AVATAR_PATHS = ()
try:
    for label, path in (("empty", ""), ("missing", os.path.join(tmp, "no-such.face")), ("corrupt", corrupt)):
        for size in (48, 96, 192, 384):
            img = lockui.user_picture(path, size)
            step = max(1, size // 48)
            non_transparent = 0
            colors = set()
            for y in range(0, size, step):
                for x in range(0, size, step):
                    c = img.pixelColor(x, y)
                    if c.alpha() > 0:
                        non_transparent += 1
                    colors.add((c.red() >> 3, c.green() >> 3, c.blue() >> 3, c.alpha() >> 4))
            sampled = ((size + step - 1) // step) ** 2
            edge = max(2, round(size * 0.08))
            rim = sample(img, size // 2 - max(1, size // 16), 0,
                         size // 2 + max(1, size // 16) + 1, max(3, round(size * 0.14)))
            visor = sample(img, round(size * 0.42), round(size * 0.37),
                           round(size * 0.58), round(size * 0.46))
            helm = sample(img, round(size * 0.46), round(size * 0.25),
                          round(size * 0.54), round(size * 0.31))
            backdrop = img.pixelColor(round(size * 0.22), round(size * 0.25))
            cases["%s_%d" % (label, size)] = {
                "dims": [img.width(), img.height()],
                "non_blank": non_transparent > sampled * 0.45,
                "buckets": len(colors),
                "corners_clear": all(img.pixelColor(cx, cy).alpha() == 0
                                     for cx, cy in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1))),
                "edges_opaque": all(img.pixelColor(mx, my).alpha() >= 200
                                    for mx, my in ((size // 2, edge), (size // 2, size - 1 - edge),
                                                   (edge, size // 2), (size - 1 - edge, size // 2))),
                "rim_accent": any(c.alpha() > 0 and c.blue() > c.red() + 20 for c in rim),
                "visor_core": any(c.blue() >= 170 and c.blue() > c.red() + 35 for c in visor),
                "helm_contrast": any(c.red() > 170 and c.green() > 180 and c.blue() > 190 for c in helm),
                "dark_backdrop": backdrop.red() < 75 and backdrop.green() < 90 and backdrop.blue() < 110,
            }
    proc_192 = lockui.user_picture("", 192)
    rejected_non_png_jpeg = {
        label: {
            "face_null": lockui._load_face_image(p).isNull(),
            "falls_back_to_proc": lockui.user_picture(p, 192) == proc_192,
        }
        for label, p in (("eps", eps_raw), ("eps_as_png", eps_disguised), ("bmp_as_png", bmp_disguised))
    }
finally:
    lockui.DEFAULT_AVATAR_PATHS = saved_defaults

# M-144 shipped avatar fallback paths + GreeterView.avatar(...) integration
greeter_dir = sys.argv[1]
expected_paths = [
    "/usr/share/nfua/avatars/nfua-default-avatar.png",
    "/usr/share/pixmaps/nfua-default-avatar.png",
    os.path.join(os.path.dirname(greeter_dir), "nfua-backgrounds", "avatars", "default", "nfua-default-avatar.png"),
    os.path.join(os.path.dirname(os.path.dirname(greeter_dir)), "nfua-backgrounds", "avatars", "default",
                 "nfua-default-avatar.png"),
]

shipped_green = os.path.join(tmp, "shipped-green.png")
src_g = QImage(128, 128, QImage.Format.Format_ARGB32)
src_g.fill(QColor("#20b050"))
src_g.save(shipped_green)
shipped_blue = os.path.join(tmp, "shipped-blue.png")
src_b = QImage(128, 128, QImage.Format.Format_ARGB32)
src_b.fill(QColor("#1860d0"))
src_b.save(shipped_blue)
custom = os.path.join(tmp, "custom.png")
src = QImage(128, 128, QImage.Format.Format_ARGB32)
src.fill(QColor("#e05520"))
src.save(custom)

base_cfg = C.lockview_cfg(C.load(os.path.join(tmp, "none.conf")))
gv_real = GreeterView(1.0, base_cfg, secondary=False)
real_hit = next((p for p in lockui.DEFAULT_AVATAR_PATHS if os.path.isfile(p)), "")
gv_real_img = gv_real.avatar("", 192)
gv_real.clock.stop()
gv_real_matches = (gv_real_img == lockui.user_picture("", 192))
gv_real_differs_proc = (gv_real_img != proc_192)
gv_real_corner = gv_real_img.pixelColor(0, 0).alpha()
gv_real_center_alpha = gv_real_img.pixelColor(96, 96).alpha()

fallback_cases = {}
try:
    lockui.DEFAULT_AVATAR_PATHS = (os.path.join(tmp, "absent.png"), corrupt, shipped_green)
    for label, path, sz in (("empty", "", 192), ("none", None, 48),
                            ("missing", os.path.join(tmp, "missing.face"), 192), ("corrupt", corrupt, 96),
                            ("eps_as_png", eps_disguised, 96), ("bmp_as_png", bmp_disguised, 96)):
        gv_fb = GreeterView(1.0, base_cfg, secondary=False)
        img = gv_fb.avatar(path, sz)
        gv_fb.clock.stop()
        mid = img.pixelColor(sz // 2, sz // 2)
        fallback_cases[label] = {
            "dims": [img.width(), img.height()],
            "rgb": [mid.red(), mid.green(), mid.blue(), mid.alpha()],
            "corner_alpha": img.pixelColor(0, 0).alpha(),
        }
    lockui.DEFAULT_AVATAR_PATHS = (shipped_blue, shipped_green)
    gv_prec = GreeterView(1.0, base_cfg, secondary=False)
    prec_c = gv_prec.avatar("", 96).pixelColor(48, 48)
    gv_prec.clock.stop()
    gv_custom = GreeterView(1.0, base_cfg, secondary=False)
    cust_c = gv_custom.avatar(custom, 192).pixelColor(96, 96)
    gv_custom.clock.stop()
finally:
    lockui.DEFAULT_AVATAR_PATHS = saved_defaults

cimg = lockui.user_picture(custom, 192)
cc = cimg.pixelColor(96, 96)
ce = cimg.pixelColor(8, 96)
ci = cimg.pixelColor(19, 96)

renders = {}
for scale, signin_pic in ((1.0, True), (2.0, False)):
    c = C.load(os.path.join(tmp, "none.conf"))
    c["signin-picture"] = signin_pic
    cfg = C.lockview_cfg(c)
    w, h = round(800 * scale), round(600 * scale)
    gv = GreeterView(scale, cfg, secondary=False)
    gv.resize(w, h)
    gv.users = [{"name": "nfuatest", "display": "NFUA User", "image": "", "logged_in": False},
                {"name": "guest", "display": "Guest", "image": "", "logged_in": True}]
    gv.sel = 0
    gv.manual = True
    gv.state = "signin"
    gv.slide = 1.0
    canvas = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(QColor(0, 0, 0, 255))
    gv.render(canvas)
    gv.clock.stop()
    samples = {canvas.pixelColor(x, y).rgb()
               for y in range(0, h, max(1, h // 24))
               for x in range(0, w, max(1, w // 24))}
    renders["%g_%s" % (scale, signin_pic)] = len(samples)

print("RESULT " + json.dumps({
    "cases": cases,
    "rejected_non_png_jpeg": rejected_non_png_jpeg,
    "default_paths": list(lockui.DEFAULT_AVATAR_PATHS),
    "expected_paths": expected_paths,
    "real_hit": real_hit,
    "gv_real": [gv_real_matches, gv_real_differs_proc, gv_real_corner, gv_real_center_alpha],
    "fallback_cases": fallback_cases,
    "prec_rgb": [prec_c.red(), prec_c.green(), prec_c.blue(), prec_c.alpha()],
    "gv_custom_rgb": [cust_c.red(), cust_c.green(), cust_c.blue(), cust_c.alpha()],
    "custom_center": [cc.red(), cc.green(), cc.blue(), cc.alpha()],
    "custom_circle_edge": [ce.red(), ce.green(), ce.blue(), ce.alpha()],
    "custom_circle_inner": [ci.red(), ci.green(), ci.blue(), ci.alpha()],
    "custom_corner_alpha": cimg.pixelColor(0, 0).alpha(),
    "renders": renders,
}), flush=True)
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
"""


def avatar_tests():
    """M-144 shipped avatar fallback + tactical octagon fallback and GreeterView offscreen render."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("QT_SCALE", "QT_SCREEN_SCALE", "DISPLAY", "WAYLAND_DISPLAY"))
           and k not in ("SESSION_MANAGER", "QT_QPA_PLATFORMTHEME")}
    env.update(QT_QPA_PLATFORM="offscreen", QT_ENABLE_HIGHDPI_SCALING="0",
               QT_NO_XDG_DESKTOP_PORTAL="1",
               XDG_CACHE_HOME=os.path.join(TMP, "avatar-cache"),
               NFUA_GREETER_CONF=os.path.join(TMP, "none.conf"))
    r = subprocess.run([sys.executable, "-c", AVATAR_CHILD, os.path.join(ROOT, "greeter"), TMP],
                       env=env, capture_output=True, text=True, timeout=60)
    t.eq(r.returncode, 0, "avatar offscreen child exited cleanly", (r.stdout + r.stderr)[-600:])
    line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
    t.ok(line, "avatar offscreen child ran", (r.stdout + r.stderr)[-600:])
    if not line:
        return
    out = json.loads(line[0][7:])
    for key, info in sorted(out["cases"].items()):
        t.ok(info["dims"][0] == info["dims"][1] and info["non_blank"], "%s non-blank" % key, info)
        t.ok(info["buckets"] >= 10, "%s pixel variation (%d buckets)" % (key, info["buckets"]))
        t.ok(info["corners_clear"] and info["edges_opaque"], "%s beveled octagon silhouette" % key, info)
        t.ok(info["rim_accent"] and info["visor_core"] and info["helm_contrast"] and info["dark_backdrop"],
             "%s rim glow + tactical visor contrast" % key, info)
    for label, info in sorted(out["rejected_non_png_jpeg"].items()):
        t.ok(info["face_null"], "lockui._load_face_image(%s) rejects non-PNG/JPEG avatar" % label, info)
        t.ok(info["falls_back_to_proc"], "lockui.user_picture(%s) falls back instead of rendering non-PNG/JPEG" % label, info)
    t.eq(out["default_paths"], out["expected_paths"],
         "lockui.DEFAULT_AVATAR_PATHS order matches M-144 spec (including vendored greeter depth)")
    for label, info in sorted(out["fallback_cases"].items()):
        r_c, g_c, b_c, a_c = info["rgb"]
        t.ok(g_c > 150 and r_c < 60 and a_c >= 250 and info["corner_alpha"] == 0,
             "GreeterView.avatar(%s) falls back through lockui.user_picture to shipped M-144 PNG" % label, info)
    pr, pg, pb, pa = out["prec_rgb"]
    t.ok(pb > 170 and pg < 120 and pa >= 250,
         "earlier shipped fallback candidate takes precedence in GreeterView.avatar", out["prec_rgb"])
    gr, gg, gb, ga = out["gv_custom_rgb"]
    t.ok(gr > 200 and gg < 110 and gb < 60 and ga >= 250,
         "explicit custom avatar overrides shipped fallback in GreeterView.avatar", out["gv_custom_rgb"])
    if out["real_hit"]:
        t.ok(out["gv_real"][0] and out["gv_real"][1] and out["gv_real"][2] == 0 and out["gv_real"][3] >= 200,
             "GreeterView.avatar('', 192) loads real M-144 default avatar (%s)" % out["real_hit"], out["gv_real"])
    for label in ("custom_center", "custom_circle_edge", "custom_circle_inner"):
        r_c, g_c, b_c, a_c = out[label]
        t.ok(r_c > 200 and g_c < 110 and b_c < 60 and a_c >= 250,
             "custom avatar %s keeps circular photo" % label, out[label])
    t.eq(out["custom_corner_alpha"], 0, "custom avatar keeps corner transparency")
    for key, cnt in sorted(out["renders"].items()):
        t.ok(cnt >= 8, "offscreen GreeterView render (%s) non-blank (%d colors)" % (key, cnt))


def xkb_and_x4_tests():
    """Hardware P2-5 (evdev.xml layout names) and Fable X-4 (test switch gating)."""
    import xkb
    import conf as C
    from nfua_common import paths

    t.eq(xkb.layout_name("es"), "Spanish", "P2-5: Spanish parsed from evdev.xml")
    t.eq(xkb.layout_name("br"), "Portuguese (Brazil)", "P2-5: Brazilian Portuguese parsed from evdev.xml")
    t.eq(xkb.layout_label("es"), "ES", "P2-5: short label from evdev.xml")
    t.eq(xkb.layout_label("us", {"us": "ENG"}), "ENG", "P2-5: overrides keep ENG")
    fb = xkb.layout_names(os.path.join(TMP, "missing-evdev.xml"))
    t.eq(fb["us"], xkb.FALLBACK_NAMES["us"], "P2-5: missing evdev.xml falls back cleanly")
    t.ok(xkb.layout_names(os.path.join(TMP, "missing-evdev.xml")) is fb, "P2-5: evdev.xml catalog cached")

    t.ok(not paths.allow_test_switches(environ={"NFUA_HARNESS": "1"}, entry="/usr/lib/nfua/nfua-greeter/greeter.py"),
         "X-4: packaged /usr entry refuses allow_test_switches")
    saved = {k: os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_GREETER_CONF")}
    try:
        os.environ.pop("NFUA_HARNESS", None)
        os.environ.pop("NFUA_HIDDEN_DISPLAY", None)
        os.environ["NFUA_GREETER_CONF"] = os.path.join(TMP, "evil.conf")
        t.eq(C.path(), C.PATH, "X-4: conf.path() ignores NFUA_GREETER_CONF outside harness")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # Launcher ignores NFUA_GREETER_TEST=1 when NFUA_HARNESS/NFUA_HIDDEN_DISPLAY are absent
    fb = os.path.join(TMP, "x4-fb.sh")
    fb_log = os.path.join(TMP, "x4-fb.log")
    with open(fb, "w") as f:
        f.write("#!/bin/sh\necho ran >> %s\nexit 0\n" % fb_log)
    os.chmod(fb, 0o755)
    r = subprocess.run(["/bin/sh", LAUNCH], env={"PATH": "/usr/bin:/bin", "NFUA_GREETER_TEST": "1",
                       "NFUA_GREETER_DIR": os.path.join(TMP, "nonexistent-dir"),
                       "NFUA_GREETER_FALLBACK": fb}, capture_output=True, text=True, timeout=10)
    t.ok("nonexistent-dir" not in r.stderr and not os.path.exists(fb_log),
         "X-4: launcher ignores test switches without harness marker", r.stderr)


def numlock_tests():
    """R32: enable_numlock prefers `numlockx on`, falls back to XKB XkbLockModifiers, honours
    NFUA_GREETER_NO_NUMLOCK=1, bounds timeouts, and fails open without raising."""
    import xkb

    d = tempfile.mkdtemp(dir=TMP)
    log_ok = os.path.join(d, "numlockx.log")
    ok_bin = os.path.join(d, "numlockx")
    with open(ok_bin, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> %s\nexit 0\n" % log_ok)
    os.chmod(ok_bin, 0o755)

    # 1. Opt-out via NFUA_GREETER_NO_NUMLOCK=1 skips both numlockx and XKB
    called_xkb = []
    orig_set = xkb.set_numlock
    class FakeX:
        d = 1

    try:
        xkb.set_numlock = lambda x, on=True: (called_xkb.append(on), True)[1]
        t.eq(xkb.enable_numlock(FakeX(), env={"PATH": d, "NFUA_GREETER_NO_NUMLOCK": "1"}),
             (False, "disabled"), "R32: NFUA_GREETER_NO_NUMLOCK=1 skips numlock")
        t.ok(not os.path.exists(log_ok) and not called_xkb, "R32: disabled invokes neither numlockx nor XKB")

        # 2. Stand-in numlockx on PATH is preferred and called with 'on'
        t.eq(xkb.enable_numlock(FakeX(), env={"PATH": d}), (True, "numlockx"),
             "R32: available numlockx on PATH turns NumLock on")
        t.eq(open(log_ok).read().strip(), "on", "R32: numlockx called with 'on'")
        t.eq(called_xkb, [], "R32: XKB fallback skipped when numlockx succeeded")

        # 3. Failing numlockx (exit 1) falls back cleanly to XKB, and fails open with x=None
        fail_dir = os.path.join(d, "fail")
        os.makedirs(fail_dir)
        fail_bin = os.path.join(fail_dir, "numlockx")
        with open(fail_bin, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(fail_bin, 0o755)
        t.eq(xkb.enable_numlock(None, env={"PATH": fail_dir}), (False, "unavailable"),
             "R32: failing numlockx with no X fails open cleanly")
        t.eq(xkb.enable_numlock(FakeX(), env={"PATH": fail_dir}), (True, "xkb"),
             "R32: failing numlockx falls back to XKB XkbLockModifiers")
        t.eq(called_xkb, [True], "R32: XKB fallback called set_numlock(x, True)")

        # 4. Hanging numlockx times out cleanly without blocking and falls back
        hang_dir = os.path.join(d, "hang")
        os.makedirs(hang_dir)
        hang_bin = os.path.join(hang_dir, "numlockx")
        with open(hang_bin, "w") as f:
            f.write("#!/bin/sh\nexec /bin/sleep 5\n")
        os.chmod(hang_bin, 0o755)
        called_xkb.clear()
        t0 = time.monotonic()
        res = xkb.enable_numlock(FakeX(), timeout=0.2, env={"PATH": hang_dir})
        dt = time.monotonic() - t0
        t.eq(res, (True, "xkb"), "R32: timed-out numlockx falls back to XKB")
        t.ok(0.15 <= dt < 2.0, "R32: timed-out numlockx bounded by timeout (%.2fs)" % dt, dt)

        # 5. Missing numlockx with no X or failing XKB fails open cleanly
        empty_dir = os.path.join(d, "empty")
        os.makedirs(empty_dir)
        t.eq(xkb.enable_numlock(None, env={"PATH": empty_dir}), (False, "unavailable"),
             "R32: absent numlockx and no X fails open cleanly")
        t.eq(xkb.enable_numlock(None, numlockx_bin=""), (False, "unavailable"),
             "R32: forced-absent numlockx_bin='' and no X fails open cleanly")

        def boom(_x, _on=True):
            raise RuntimeError("simulated XKB failure")
        xkb.set_numlock = boom
        t.eq(xkb.enable_numlock(FakeX(), env={"PATH": empty_dir}), (False, "unavailable"),
             "R32: XKB exception fails open cleanly")
    finally:
        xkb.set_numlock = orig_set


for fn in (conf_tests, prompt_tests, preselect_tests, launcher_tests, guard_tests, status_cli_tests, binding_tests, vendor_tests, vendor_licence_tests, vendor_snapshot_tests,
           cursor_tests, scale_tests, keep_tests,
           agent_gate_tests, install_guard_tests, other_config_tests, font_tests, root_step_tests, reset_tests, avatar_tests, xkb_and_x4_tests, numlock_tests):
    t.section(fn, fn.__name__)
sys.exit(t.finish())
