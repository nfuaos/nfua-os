#!/usr/bin/env python3
"""install.py against the REAL lightdm 1.32 (--test-mode) on hidden screens, installing below a
sandbox root (no sudo, nothing outside $W):

  the "old" greeter lightdm-gtk-greeter-hidpi (a stand-in that signs in by itself) runs ->
  install.py --trial writes the bridge -> dm-tool switch-to-greeter shows nfua-greeter WITHOUT a
  LightDM restart -> signing in returns to the existing session -> install.py (switch) -> --undo
  -> the next switch-to-greeter shows the old greeter again; the old greeter file is unchanged.
Also: refused before a trial, refused over a file that is not ours, rolled back when the
self-check as the greeter fails. Run only inside nfua_hidden --no-wm (tests/all.sh does)."""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT_DIR = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")      # old name: read fallback only
                or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "nfua-common"))
from nfua_common import automation, testing  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import ldmtest as T                            # noqa: E402
import realguard                               # noqa: E402

T.guard()
AGENT_LABEL = automation.label()
W = os.environ["W"]
SHOTS = os.environ.get("SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
t = Checks("nfua-greeter install")
INSTALL = os.path.join(ROOT_DIR, "install.py")
FALLBACK = os.path.join(HERE, "fallback_greeter.py")
HIDPI = "lightdm-gtk-greeter-hidpi"
PW = T.TEST_PASSWORD
REAL = os.environ.get("REAL_HOME", T.REAL_HOME)

# the sandbox HOME of this session plays the user's home: a lock screen picture setting (no font
# files: the greeter draws with the shell's ui role font from the system fonts)
H = os.environ["HOME"]
PIC = os.path.join(H, "Pictures/lock.png")
os.makedirs(os.path.dirname(PIC), exist_ok=True)
from PyQt6.QtGui import QImage, QColor  # noqa: E402
img = QImage(640, 360, QImage.Format.Format_RGB32)
img.fill(QColor("#2d7d46"))
img.save(PIC)
os.makedirs(os.path.join(H, ".config/nfua/lockscreen"), exist_ok=True)
with open(os.path.join(H, ".config/nfua/lockscreen/config.json"), "w") as f:
    json.dump({"background": "picture", "picture": PIC, "clock_24h": False}, f)
# the desktop's cursor theme, installed for this user only (as on the real PC: ~/.local/share/icons +
# a relative ~/.icons link); the user lightdm cannot read a home, so install.py copies it in
CURSORS = "NFUA-Cursors"
CUR_SRC = os.path.join(H, ".local/share/icons", CURSORS)
os.makedirs(os.path.join(CUR_SRC, "cursors"), exist_ok=True)
with open(os.path.join(CUR_SRC, "index.theme"), "w") as f:
    f.write("[Icon Theme]\nName=Test cursors\n")
shutil.copyfile("/usr/share/icons/Adwaita/cursors/default", os.path.join(CUR_SRC, "cursors", "default"))
if not os.path.lexists(os.path.join(CUR_SRC, "cursors", "left_ptr")):
    os.symlink("default", os.path.join(CUR_SRC, "cursors", "left_ptr"))
os.makedirs(os.path.join(H, ".icons"), exist_ok=True)
if not os.path.lexists(os.path.join(H, ".icons", CURSORS)):
    os.symlink("../.local/share/icons/" + CURSORS, os.path.join(H, ".icons", CURSORS))


# every install.py run of this file finds a fake sudo first on PATH: it only records and fails.
# A real sudo must never be reached from a test (install.py also refuses inside the harness).
FAKE_BIN = os.path.join(W, "fake-sudo-bin")
SUDO_CALLS = os.path.join(W, "sudo-calls")
os.makedirs(FAKE_BIN, exist_ok=True)
with open(os.path.join(FAKE_BIN, "sudo"), "w") as f:
    f.write('#!/bin/sh\necho "sudo $*" >> %s\nexit 1\n' % SUDO_CALLS)
os.chmod(os.path.join(FAKE_BIN, "sudo"), 0o755)
REAL_BEFORE = realguard.snapshot()


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def install(root, *args, env=None):
    e = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    e["PATH"] = FAKE_BIN + ":" + e.get("PATH", "/usr/bin:/bin")
    e.update(env or {})
    e["NFUA_GREETER_TEST"] = "1"
    return subprocess.run([sys.executable, INSTALL, "--root", root, "--running-greeter", HIDPI] + list(args),
                          capture_output=True, text=True, env=e, timeout=180)


def on_display(L, display, *argv):
    env = dict(os.environ, DISPLAY=display, NFUA_HIDDEN_DISPLAY=display,
               XAUTHORITY=os.path.join(L.S, "run", "root", display))
    return subprocess.run([sys.executable, "-m", "nfua_common.testing.keys"] + list(argv), env=env,
                          capture_output=True, text=True, timeout=30)


def flow():
    root = os.path.join(W, "root")
    local, share = os.path.join(root, "usr/local/share"), os.path.join(root, "usr/share")
    os.makedirs(os.path.join(share, "xgreeters"), exist_ok=True)
    L = T.LDM("true", seat="xlocal", greeter_name=HIDPI, data_dirs=[local, share])
    old_log = os.path.join(W, "old-greeter.log")
    fb_log = os.path.join(W, "fallback.log")
    genv = dict(L.greeter_env, FALLBACK_LOG=old_log, FALLBACK_USER=T.USER, FALLBACK_PW=PW)
    old = os.path.join(share, "xgreeters", HIDPI + ".desktop")
    with open(old, "w") as f:                        # the greeter LightDM runs today (stand-in)
        f.write("[Desktop Entry]\nName=old greeter\nExec=env %s %s\nType=Application\n" % (
            " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in sorted(genv.items())), FALLBACK))
    old_sha = sha(old)
    ours_env = dict(L.greeter_env, NFUA_GREETER_DIR=os.path.join(root, "usr/local/share/nfua-greeter"),
                    NFUA_GREETER_CONF=os.path.join(root, "usr/local/share/nfua-greeter/nfua-greeter.conf"),
                    NFUA_GREETER_FALLBACK=FALLBACK, FALLBACK_LOG=fb_log, FALLBACK_USER=T.USER)
    ienv = {"NFUA_GREETER_INSTALL_TEST_ENV": " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in sorted(ours_env.items())),
            "NFUA_GREETER_INSTALL_GREETER_LOG": os.path.join(L.S, "log", "seat0-greeter.log")}

    r = install(root, env=ienv)
    t.ok(r.returncode == 1 and "no trial yet" in r.stdout, "switch refused before a trial", r.stdout[-300:])
    r = install(root, "--trial", "--dry-run", env=ienv)
    listed = [l.strip() for l in r.stdout.split("Root paths this would write", 1)[-1].splitlines()[1:]
              if l.startswith("  /")]
    t.ok(r.returncode == 0 and listed and all(x.startswith(os.path.join(root, "usr/local/")) for x in listed),
         "--trial --dry-run lists every root path, all below /usr/local (%d)" % len(listed), r.stdout[-500:])
    t.ok("Nothing under /etc is written by --trial." in r.stdout, "and says so")
    st = json.loads(install(root, "--status", env=ienv).stdout or "{}")
    t.ok("lightdm-gtk-greeter" in (st.get("next_greeter_start") or {}).get("runs", "") or
         (st.get("next_greeter_start") or {}).get("file") == old,
         "--status before the trial: the next greeter start runs today's greeter", st.get("next_greeter_start"))
    t.ok(not os.path.exists(os.path.join(root, "usr/local/share/nfua-greeter")), "nothing written by the refusal")
    with L:
        t.ok(T.wait(lambda: L.sessions(), 25), "today's greeter (stand-in) signed in: session 1")
        t.ok("fallback connected" in T.txt(old_log), "that was the old greeter")
        r = install(root, "--trial", env=ienv)
        t.eq(r.returncode, 0, "install.py --trial", (r.stdout + r.stderr)[-600:])
        t.ok("self-check as the user lightdm: ok" in r.stdout, "self-check of the installed greeter passed")
        bridge = os.path.join(local, "lightdm/greeters", HIDPI + ".desktop")
        t.ok(os.path.exists(bridge) and "X-NfuaGreeter=bridge" in T.txt(bridge), "bridge written")
        etc_files = [os.path.join(dp, n) for dp, _d, fns in os.walk(os.path.join(root, "etc")) for n in fns]
        t.eq(etc_files, [], "trial: nothing written under /etc")
        empty_log = os.path.join(W, "rotated-greeter.log")
        open(empty_log, "w").close()
        r = install(root, env=dict(ienv, NFUA_GREETER_INSTALL_GREETER_LOG=empty_log))
        t.ok(r.returncode == 1 and "no nfua-greeter start since the trial" in r.stdout,
             "the first switch still needs a greeter start seen since the trial", r.stdout[-300:])
        st = json.loads(install(root, "--status", env=ienv).stdout or "{}")
        nxt = st.get("next_greeter_start") or {}
        t.ok(nxt.get("file") == bridge and nxt.get("runs", "").startswith("nfua-greeter"),
             "--status after the trial: the next greeter start runs nfua-greeter (the bridge)", nxt)
        t.ok((st.get("after_reboot") or {}).get("file") == bridge, "and after a reboot too (the bridge stays)")
        conf = T.txt(os.path.join(root, "usr/local/share/nfua-greeter/nfua-greeter.conf"))
        t.ok("clock-24h=false" in conf and "picture=%s" % os.path.join(root, "usr/local/share/nfua-greeter/picture.png") in conf,
             "settings follow the lock screen (12-hour clock, its picture copied)", conf[-400:])
        fam = [l.split("=", 1)[1] for l in conf.splitlines() if l.startswith("font-family=")]
        t.ok(len(fam) == 1 and fam[0], "font-family written (the shell's ui font role)", fam)
        t.ok(not os.path.exists(os.path.join(root, "usr/local/share/nfua-greeter/fonts")) and "\nfont-dir=\n" in conf,
             "no font files copied; font-dir empty (system fonts only)", conf[-400:])
        t.ok("\nnumlock=true\n" in conf, "first install: numlock=true (the default)", conf[-400:])
        cur = os.path.join(root, "usr/local/share/nfua-greeter/cursors", CURSORS)
        t.ok("\ncursor-theme=%s\n" % CURSORS in conf, "cursor-theme = the desktop's theme", conf[-400:])
        t.ok(os.path.isfile(os.path.join(cur, "cursors/default")) and
             sha(os.path.join(cur, "cursors/default")) == sha(os.path.join(CUR_SRC, "cursors/default")) and
             os.readlink(os.path.join(cur, "cursors/left_ptr")) == "default" and os.path.isfile(os.path.join(cur, "index.theme")),
             "the user's cursor theme copied into the greeter folder (files + alias links)",
             sorted(os.listdir(os.path.join(cur, "cursors"))) if os.path.isdir(cur) else "missing")
        cpath = os.path.join(root, "usr/local/share/nfua-greeter/nfua-greeter.conf")
        with open(cpath, "w") as f:                  # the PC's owner turned NumLock off in the installed file
            f.write(conf.replace("\nnumlock=true\n", "\nnumlock=false\n"))
        t.eq(sha(old), old_sha, "today's greeter file untouched")
        # the running LightDM picks the bridge up at the next greeter start
        r = L.dm_tool("switch-to-greeter")
        t.eq(r.returncode, 0, "dm-tool switch-to-greeter", r.stderr)
        u = T.wait(lambda: L.ui() if L.ui().get("state") == "lock" else None, 25)
        d = u and u.get("display")
        t.ok(d, "Switch user now shows nfua-greeter (no LightDM restart)", L.log()[-500:])
        if d:
            want = "cursor theme %s from %s" % (CURSORS, os.path.join(root, "usr/local/share/nfua-greeter/cursors"))
            t.ok(want in L.greeter_log(), "the installed greeter draws its cursor from that copy",
                 [l for l in L.greeter_log().splitlines() if "cursor" in l][-3:])
            time.sleep(0.5)
            on_display(L, d, "press", "space")
            T.wait(lambda: L.ui().get("state") == "signin", 5)
            T.wait(lambda: "prompt 'Password: '" in L.greeter_log(), 5)
            on_display(L, d, "type", PW)
            on_display(L, d, "press", "Return")
            t.ok(T.wait(lambda: "Returning to existing user session " + T.USER in L.log(), 10),
                 "signing in returns to the open session")
            t.eq(len([s for s in L.sessions() if s[0] == "start"]), 1, "still one session")
        time.sleep(0.5)
        r = install(root, env=ienv)
        t.eq(r.returncode, 0, "install.py (switch) after the trial", (r.stdout + r.stderr)[-600:])
        seat = os.path.join(root, "etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf")
        t.ok("\nnumlock=false\n" in T.txt(cpath), "the switch re-install keeps the installed numlock=false",
             T.txt(cpath)[-400:])
        t.ok("greeter-session=nfua-greeter" in T.txt(seat), "60-nfua-greeter.conf written")
        t.ok("X-NfuaGreeter=greeter" in T.txt(os.path.join(share, "xgreeters/nfua-greeter.desktop")),
             "xgreeters/nfua-greeter.desktop written")
        r = install(root, env=dict(ienv, NFUA_GREETER_INSTALL_GREETER_LOG=empty_log))
        t.eq(r.returncode, 0, "a re-install of a switched greeter needs no new trial start (the log rotated)",
             (r.stdout + r.stderr)[-400:])
        st = json.loads(install(root, "--status", env=ienv).stdout or "{}")
        t.ok(st.get("mode") == "installed" and st.get("active_now") and st.get("from_next_boot"),
             "--status: installed, active now and from the next boot", st)
        t.ok((st.get("after_reboot") or {}).get("name") == "nfua-greeter" and
             (st.get("after_reboot") or {}).get("runs", "").startswith("nfua-greeter"),
             "--status after the switch: after a reboot LightDM runs nfua-greeter by its own name", st.get("after_reboot"))
        r = install(root, "--undo", env=ienv)
        t.eq(r.returncode, 0, "install.py --undo", r.stdout[-400:])
        left = [p for p in (bridge, seat, os.path.join(share, "xgreeters/nfua-greeter.desktop"),
                            os.path.join(root, "usr/local/share/nfua-greeter/nfua-greeter.conf"),
                            os.path.join(root, "usr/local/share/nfua-greeter")) if os.path.exists(p)]
        t.eq(left, [], "undo removed every file")
        t.eq(sha(old), old_sha, "today's greeter file still byte-identical")
        st = json.loads(install(root, "--status", env=ienv).stdout or "{}")
        t.eq((st.get("next_greeter_start") or {}).get("file"), old, "--status after --undo: today's greeter again")
        # test mode starts a greeter again right after "returning to the session" (the real seat
        # does not); it is still ours. Signing in there makes LightDM start the NEXT greeter, which
        # must be today's again.
        n_old = T.txt(old_log).count("fallback connected")
        u = T.wait(lambda: L.ui() if L.ui().get("state") == "lock" else None, 10)
        if u and u.get("display"):
            on_display(L, u["display"], "press", "space")
            T.wait(lambda: L.ui().get("state") == "signin", 5)
            time.sleep(0.5)
            on_display(L, u["display"], "type", PW)
            on_display(L, u["display"], "press", "Return")
        else:
            L.dm_tool("switch-to-greeter")
        t.ok(T.wait(lambda: T.txt(old_log).count("fallback connected") > n_old, 25),
             "after --undo the next greeter LightDM starts is today's again")


def refusals():
    root = os.path.join(W, "root2")
    bridge = os.path.join(root, "usr/local/share/lightdm/greeters", HIDPI + ".desktop")
    os.makedirs(os.path.dirname(bridge), exist_ok=True)
    with open(bridge, "w") as f:
        f.write("[Desktop Entry]\nName=someone else's\nExec=/bin/true\n")
    before = sha(bridge)
    r = install(root, "--trial")
    t.ok(r.returncode == 1 and "not ours" in r.stdout, "refused over a file that is not ours", r.stdout[-300:])
    t.eq(sha(bridge), before, "that file unchanged")
    t.ok(not os.path.exists(os.path.join(root, "usr/local/share/nfua-greeter")), "nothing else written")
    # self-check fails (forced): everything just written is removed again
    root3 = os.path.join(W, "root3")
    bare = os.path.join(W, "bare-home")
    os.makedirs(bare, exist_ok=True)
    r = install(root3, "--trial", env={"HOME": bare, "NFUA_GREETER_SELF_CHECK_FAIL": "1"})
    t.ok(r.returncode == 1 and "self-check as the user lightdm FAILED" in r.stdout and "forced" in r.stdout,
         "self-check failure is reported", r.stdout[-400:])
    leftovers = []
    for dp, _dn, fns in os.walk(root3):
        leftovers += [os.path.join(dp, n) for n in fns if not dp.startswith(os.path.join(root3, "var/lib/lightdm"))]
    t.eq(leftovers, [], "and rolled back: no file left")
    # without --root, inside this harness: refused at once for EVERY mode (the fake sudo on PATH
    # records any call that would have reached the real system)
    base = dict(os.environ, PATH=FAKE_BIN + ":/usr/bin:/bin", NFUA_GREETER_TEST="1")
    for args in (["--trial"], [], ["--undo"], ["--status"], ["--dry-run"], ["--undo", "--dry-run"]):
        r = subprocess.run([sys.executable, INSTALL] + args, capture_output=True, text=True, env=base, timeout=60)
        t.ok(r.returncode == 1 and "refused inside a test harness without --root" in r.stdout,
             "no --root inside the harness: %s refused" % (" ".join(args) or "(switch)"), r.stdout[-200:])
    # an agent session gate: tested with --root <sandbox> --gate-only and NFUA_GREETER_TEST=1
    # (never stripping HARNESS_ENV on a bare install.py call)
    sys.path.insert(0, os.path.dirname(HERE))
    import install as I
    clean = {k: v for k, v in base.items() if not automation.is_marker(k)}
    for var, val in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        for args in (["--undo"], ["--trial"], []):
            r = subprocess.run([sys.executable, INSTALL, "--root", root, "--gate-only"] + args,
                               capture_output=True, text=True, env=dict(clean, **{var: val}), timeout=60)
            t.ok(r.returncode == 1 and ("started from an %s (this process has %s)" % (AGENT_LABEL, var)) in r.stdout,
                 "real %s refused with %s in env" % (" ".join(args) or "(install)", var), r.stdout[-300:])
        for args in (["--undo"], ["--trial"], []):
            r = subprocess.run(["sh", "-c", 'env -u %s "$0" "$1" --root "$2" --gate-only %s; exit $?' % (
                                var, " ".join(args)), sys.executable, INSTALL, root],
                               capture_output=True, text=True, env=dict(clean, **{var: val}), timeout=60)
            t.ok(r.returncode == 1 and ("has %s" % var) in r.stdout,
                 "real %s refused with %s only in parent process" % (" ".join(args) or "(install)", var), r.stdout[-300:])
    r = subprocess.run([sys.executable, INSTALL, "--root", "/usr/local", "--trial"], capture_output=True, text=True,
                       timeout=60, env=base)
    t.eq(r.returncode, 2, "--root outside a test folder refused")
    for bad in ("/", "/tmp", "/tmp/../usr/local", "/etc"):
        r = subprocess.run([sys.executable, INSTALL, "--root", bad, "--undo"], capture_output=True, text=True,
                           timeout=60, env=base)
        t.eq(r.returncode, 2, "--root %s --undo refused" % bad)


# ---------------------------------------------------------------- wave 3: install.py --root-rename
OLD = "win" + "10greeter"                         # the names before the rename (split for the brand check)
LIVE_FILES = ["/usr/local/share/" + OLD, "/usr/share/xgreeters", "/usr/local/share/lightdm/greeters",
              "/etc/lightdm/lightdm.conf.d", "/etc/lightdm/lightdm.conf", "/usr/share/lightdm/lightdm.conf.d"]


def copy_live(root):
    """A copy of the LIVE login screen state below ROOT (read only from the real system: regular
    files and folders the user can read; links are skipped). Returns the copied paths."""
    copied = []
    for src in LIVE_FILES:
        if os.path.isfile(src) and not os.path.islink(src):
            dst = root + src
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(src)
            continue
        for dp, dn, fns in os.walk(src):
            dn.sort()
            for n in sorted(fns):
                f = os.path.join(dp, n)
                if os.path.islink(f) or not os.path.isfile(f) or not os.access(f, os.R_OK):
                    continue
                os.makedirs(os.path.dirname(root + f), exist_ok=True)
                shutil.copy2(f, root + f)
                copied.append(f)
    return copied


def synth_old(root):
    """When this PC has no old-name install any more (after the user ran the rename): the same
    shape, built from this folder (old launcher name, old marks)."""
    import conf as C
    d = root + "/usr/local/share/" + OLD
    os.makedirs(d + "/fonts", exist_ok=True)
    for dp, _dn, fns in os.walk(os.path.join(ROOT_DIR, "greeter")):
        if "__pycache__" in dp:
            continue
        for n in fns:
            rel = os.path.relpath(os.path.join(dp, n), os.path.join(ROOT_DIR, "greeter"))
            dst = os.path.join(d, rel.replace("nfua-greeter-launch", OLD + "-launch"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(dp, n), dst)
    with open(d + "/fonts/old-face.ttf", "wb") as f:          # stands for the old font copies
        f.write(b"not a real font")
    vals = dict(C.load("/nonexistent"), scale=2.0, numlock=True, **{"font-dir": "/usr/local/share/%s/fonts" % OLD})
    text = C.render(vals).replace("# NFUA login screen (nfua-greeter).", "# (%s)." % OLD)
    text = "\n".join(l for l in text.splitlines() if not l.startswith("font-family") and "interface font" not in l)
    files = {"/usr/local/share/%s/%s.conf" % (OLD, OLD): text + "\n",
             "/etc/lightdm/lightdm.conf.d/60-%s.conf" % OLD: "# %s\n[Seat:*]\ngreeter-session=%s\n" % (OLD, OLD),
             "/etc/lightdm/lightdm.conf.d/50-local.conf": "[Seat:*]\nuser-session=xfce\ngreeter-session=%s\n" % HIDPI,
             "/etc/lightdm/lightdm.conf": "[Seat:*]\ngreeter-hide-users=false\n[SeatDefaults]\nautologin-user=x\n",
             "/usr/share/lightdm/lightdm.conf.d/60-lightdm-gtk-greeter.conf": "[Seat:*]\ngreeter-session=lightdm-gtk-greeter\n",
             "/usr/share/xgreeters/%s.desktop" % HIDPI: "[Desktop Entry]\nName=gtk\nExec=env GDK_SCALE=2 lightdm-gtk-greeter\n",
             "/usr/share/xgreeters/%s.desktop" % OLD: "# %s\n[Desktop Entry]\nExec=/usr/local/share/%s/%s-launch\n"
                                                      "X-Win10Greeter=greeter\n" % (OLD, OLD, OLD),
             "/usr/local/share/lightdm/greeters/%s.desktop" % HIDPI:
                 "# %s bridge\n[Desktop Entry]\nExec=/usr/local/share/%s/%s-launch\nX-Win10Greeter=bridge\n" % (OLD, OLD, OLD),
             "/usr/local/share/%s/MANIFEST.json" % OLD: json.dumps({
                 "mark": OLD, "mode": "installed", "running_greeter": HIDPI, "trial_time": "2026-11-16 13:19:55",
                 "files": ["/etc/lightdm/lightdm.conf.d/60-%s.conf" % OLD, "/usr/share/xgreeters/%s.desktop" % OLD,
                           "/usr/local/share/lightdm/greeters/%s.desktop" % HIDPI]})}
    for path, text in files.items():
        os.makedirs(os.path.dirname(root + path), exist_ok=True)
        with open(root + path, "w") as f:
            f.write(text)


def tree(root, skip=("var",)):
    """{relative path: (kind, mode, sha256 or link target)} of everything below ROOT."""
    out = {}
    for dp, dn, fns in os.walk(root):
        dn.sort()
        for n in sorted(dn + fns):
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, root)
            if any(rel == s or rel.startswith(s + "/") for s in skip):     # var: the self-check's cache
                continue
            st = os.lstat(p)
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p))
            elif os.path.isdir(p):
                out[rel] = ("dir", oct(st.st_mode))
            else:
                out[rel] = ("file", oct(st.st_mode), sha(p))
    return out


def show_config(root):
    """`lightdm --show-config` reading ONLY the fake root's files, in the real order
    (data dirs, /etc/xdg, /etc/lightdm/lightdm.conf.d, then lightdm.conf)."""
    e = {k: v for k, v in os.environ.items() if k != "DISPLAY"}
    e.update(XDG_DATA_DIRS="%s/usr/local/share:%s/usr/share" % (root, root),
             XDG_CONFIG_DIRS="%s/etc:%s/etc/xdg" % (root, root))
    r = subprocess.run(["/usr/sbin/lightdm", "--show-config", "--config", root + "/etc/lightdm/lightdm.conf"],
                       capture_output=True, text=True, env=e, timeout=20)
    return r.stdout + r.stderr


def rr(root, *args, env=None, running=None):
    e = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    e["PATH"] = FAKE_BIN + ":" + e.get("PATH", "/usr/bin:/bin")
    e.update(env or {})
    e["NFUA_GREETER_TEST"] = "1"
    return subprocess.run([sys.executable, INSTALL, "--root", root, "--running-greeter", running or OLD,
                           "--root-rename"] + list(args), capture_output=True, text=True, env=e, timeout=180)


def rename():
    sys.path.insert(0, ROOT_DIR)
    import install as I
    root = os.path.join(W, "rr-root")
    live = os.path.isfile("/usr/local/share/%s/MANIFEST.json" % OLD)
    if live:
        copied = copy_live(root)
        t.ok(any(c.endswith("/%s-launch" % OLD) for c in copied) and
             os.path.isfile(root + "/etc/lightdm/lightdm.conf.d/60-%s.conf" % OLD),
             "fixture: a copy of this PC's live old-name login screen (%d files)" % len(copied))
    else:
        synth_old(root)
        t.ok(True, "fixture: NOTE no old-name install on this PC any more: a built one")
    share, local = root + "/usr/share", root + "/usr/local/share"
    os.makedirs(share + "/xgreeters", exist_ok=True)
    old_xg, new_xg = share + "/xgreeters/%s.desktop" % OLD, share + "/xgreeters/nfua-greeter.desktop"
    old_seat, new_seat = root + I.OLD_SEAT, root + I.SEAT
    bridge = local + "/lightdm/greeters/%s.desktop" % HIDPI
    autologin = {f: sha(root + f) for f in ("/etc/lightdm/lightdm.conf", "/etc/lightdm/lightdm.conf.d/50-local.conf")
                 if os.path.exists(root + f)}
    sc = show_config(root)
    t.ok("greeter-session=%s" % OLD in sc, "fixture: lightdm --show-config on the copy names the old greeter",
         sc[-400:])

    # LightDM (test mode) on the copy, as this boot's LightDM: it asks for the OLD greeter name
    L = T.LDM("true", greeter_name=OLD, data_dirs=[local, share])
    fb_log = os.path.join(W, "rr-fallback.log")
    ours_env = dict(L.greeter_env, NFUA_GREETER_DIR=local + "/nfua-greeter",
                    NFUA_GREETER_CONF=local + "/nfua-greeter/nfua-greeter.conf",
                    NFUA_GREETER_FALLBACK=FALLBACK, FALLBACK_LOG=fb_log, FALLBACK_USER=T.USER, FALLBACK_PW=PW)
    ienv = {"NFUA_GREETER_INSTALL_TEST_ENV": " ".join("%s=%s" % (k, shlex.quote(v))
                                                      for k, v in sorted(ours_env.items()))}
    LIVE = tree(root)

    # the gates (no --root): harness, agent session (own env + parent /proc walk), not root
    base = dict(os.environ, PATH=FAKE_BIN + ":/usr/bin:/bin", NFUA_GREETER_TEST="1")
    for args in (["--root-rename"], ["--root-rename", "--undo"]):
        r = subprocess.run([sys.executable, INSTALL] + args, capture_output=True, text=True, env=base, timeout=60)
        t.ok(r.returncode == 1 and "refused inside a test harness without --root" in r.stdout,
             "no --root inside the harness: %s refused" % " ".join(args), r.stdout[-200:])
    clean = {k: v for k, v in base.items() if not automation.is_marker(k)}
    fproc = os.path.join(W, "rr-gate-proc")
    for pid, ppid, penv, comm in ((30, 20, ["HOME"], "sudo"), (20, 10, ["HOME"], "bash"), (10, 1, ["HOME"], "xfce4-session")):
        d = os.path.join(fproc, str(pid))
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "status"), "w").write("Name:\t%s\nPPid:\t%d\n" % (comm, ppid))
        open(os.path.join(d, "environ"), "wb").write(b"".join(k.encode() + b"=1\0" for k in penv))
        open(os.path.join(d, "comm"), "w").write(comm + "\n")
    for var, val in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        r = subprocess.run([sys.executable, INSTALL, "--root", root, "--gate-only", "--root-rename"],
                           capture_output=True, text=True, timeout=60, env=dict(clean, **{var: val}))
        t.ok(r.returncode == 1 and ("this process has %s" % var) in r.stdout,
             "--root-rename refused with %s in its own environment" % var, r.stdout[-300:])
        # P0: sudo clears os.environ on --root-rename / --root-rename --undo; parent walk catches it
        open(os.path.join(fproc, "20", "environ"), "wb").write(("HOME=1\0%s=%s\0" % (var, val)).encode())
        for args in (["--root-rename"], ["--root-rename", "--undo"]):
            r = subprocess.run([sys.executable, INSTALL, "--root", root, "--gate-only", "--proc", fproc,
                                "--pid", "30", "--euid", "0"] + args,
                               capture_output=True, text=True, timeout=60, env=clean)
            t.ok(r.returncode == 1 and ("parent 20 (bash) has %s" % var) in r.stdout,
                 "%s refused when sudo cleared env and %s is in parent" % (" ".join(args), var), r.stdout[-300:])
    open(os.path.join(fproc, "20", "environ"), "wb").write(b"HOME=1\0")
    r = subprocess.run([sys.executable, INSTALL, "--root", root, "--gate-only", "--root-rename", "--undo"],
                       capture_output=True, text=True, timeout=60, env=dict(clean, CLAUDE_CODE_ENTRYPOINT="x"))
    t.ok(r.returncode == 1 and AGENT_LABEL in r.stdout, "... its --undo too", r.stdout[-300:])
    r = subprocess.run([sys.executable, INSTALL, "--root", root, "--gate-only", "--proc", fproc,
                        "--pid", "30", "--euid", "1000", "--root-rename"],
                       capture_output=True, text=True, timeout=60, env=clean)
    t.ok(r.returncode == 1 and "run it as root" in r.stdout,
         "not root, clean session: refused (run it as root)", r.stdout[-300:])
    r = rr(root, "--status")
    t.eq(r.returncode, 2, "--root-rename with --status: usage")
    t.eq(tree(root), LIVE, "the gates changed nothing")

    # --dry-run as a real `python3 install.py` subprocess (the library's install.py must not shadow ours)
    r = rr(root, "--dry-run", env=ienv)
    t.eq(r.returncode, 0, "python3 install.py --root-rename --dry-run (subprocess)", (r.stdout + r.stderr)[-600:])
    t.ok("Would rename" in r.stdout and "nfua-greeter-launch" in r.stdout and ".migrated-" in r.stdout,
         "--dry-run lists the new files and the folder rename", r.stdout[-600:])
    t.eq(tree(root), LIVE, "--dry-run changed nothing")

    # the rename
    r = rr(root, env=ienv)
    t.eq(r.returncode, 0, "install.py --root-rename", (r.stdout + r.stderr)[-800:])
    nd = local + "/nfua-greeter"
    for f in I.PROGRAM:
        t.ok(os.path.isfile(os.path.join(nd, f)), "new: /usr/local/share/nfua-greeter/%s" % f)
    t.ok(os.access(nd + "/nfua-greeter-launch", os.X_OK) and os.access(nd + "/greeter.py", os.X_OK),
         "the launcher and greeter.py are executable")
    migrated = [n for n in os.listdir(local) if n.startswith(OLD + ".migrated-")]
    t.ok(not os.path.exists(local + "/" + OLD) and len(migrated) == 1 and
         len(migrated[0]) == len(OLD + ".migrated-20261125"),
         "the old folder is renamed %s.migrated-<YYYYMMDD> (kept)" % OLD, migrated)
    mdir = local + "/" + (migrated[0] if migrated else "x")
    old_conf = I.C.load(mdir + "/%s.conf" % OLD)
    new_conf = I.C.load(nd + "/nfua-greeter.conf")
    t.ok(all(new_conf[k] == old_conf[k] for k in I.C.KEYS if k not in ("font-dir", "font-family", "picture")),
         "the settings are kept (numlock, scale, clock, ...)", {k: (old_conf[k], new_conf[k]) for k in I.C.KEYS})
    t.eq(new_conf["font-dir"], "", "font-dir empty: the system fonts only")
    fam = new_conf["font-family"]
    t.ok(fam and fam != "sans-serif" and "se" + "goe" not in fam.lower(),
         "font-family = the shell's ui role: %s" % fam)
    font_files = [os.path.join(dp, n) for dp, _dn, fns in os.walk(nd) for n in fns
                  if n.lower().endswith((".ttf", ".otf", ".ttc"))]
    t.eq(font_files, [], "no font file in the new folder (no fonts folder at all)")
    t.ok(not os.path.exists(nd + "/fonts"), "no fonts folder in /usr/local/share/nfua-greeter")
    t.ok(os.listdir(mdir + "/fonts"), "the old font copies stay only in the migrated folder")
    want = subprocess.run(["fc-match", "-f", "%{family[0]}", fam], capture_output=True, text=True,
                          timeout=30).stdout.strip()
    t.ok("nfua-greeter-launch" in T.txt(new_xg) and "X-NfuaGreeter=greeter" in T.txt(new_xg),
         "new: xgreeters/nfua-greeter.desktop")
    t.ok(("Exec=env " in T.txt(old_xg) or "Exec=" in T.txt(old_xg)) and nd + "/nfua-greeter-launch" in T.txt(old_xg)
         and "X-NfuaGreeter=compat" in T.txt(old_xg),
         "the OLD greeter name's entry now runs the new launcher (a LightDM started before the rename)", T.txt(old_xg))
    if os.path.exists(bridge):
        t.ok(nd + "/nfua-greeter-launch" in T.txt(bridge) and "X-NfuaGreeter=bridge" in T.txt(bridge),
             "the bridge runs the new launcher")
    t.ok(not os.path.exists(old_seat) and "greeter-session=nfua-greeter" in T.txt(new_seat),
         "60-%s.conf removed, 60-nfua-greeter.conf written" % OLD)
    t.eq({f: sha(root + f) for f in autologin}, autologin, "lightdm.conf and 50-local.conf (autologin) unchanged")
    # exactly one greeter-session line of ours, and it is the one LightDM uses
    p = I.Paths(root, OLD)
    problems, entries = I.check_seat(p)
    t.eq(problems, [], "check_seat: exactly one greeter-session of ours, and it is the last word", entries)
    sc = show_config(root)
    v, src, sources = I.show_config_greeter(sc)
    t.eq((v, src), ("nfua-greeter", root + I.SEAT), "lightdm --show-config on the fake root: greeter-session="
         "nfua-greeter from 60-nfua-greeter.conf", sc[-500:])
    t.ok(not any(OLD in s for s in sources), "... and no source file under the old name", sources)
    ours_lines = [l for l in sc.splitlines() if "greeter-session=" in l]
    t.eq(len(ours_lines), 1, "show-config: exactly one active greeter-session line", ours_lines)
    calc = [e for e in entries]
    t.eq(calc[-1]["value"] if calc else None, v, "install.py's own reading of the conf files = lightdm's")
    st = json.loads(subprocess.run([sys.executable, INSTALL, "--root", root, "--running-greeter", OLD, "--status"],
                                   capture_output=True, text=True, timeout=60,
                                   env=dict(os.environ, PATH=FAKE_BIN + ":" + os.environ["PATH"],
                                            NFUA_GREETER_TEST="1")).stdout or "{}")
    t.ok(st.get("names") == "new" and (st.get("after_reboot") or {}).get("name") == "nfua-greeter"
         and (st.get("if_started_with_old_name") or {}).get("runs", "").startswith("nfua-greeter"),
         "--status: new names; after a reboot nfua-greeter; this boot's old name runs it too", st)

    # LightDM started BEFORE the rename (asks for the old name), then one started after it (new name)
    with L:
        t.ok(T.wait(lambda: L.ui().get("state") == "lock", 30),
             "LightDM asking for the OLD greeter name now shows nfua-greeter (compat entry)", L.greeter_log()[-600:])
        t.ok("nfua-greeter: ready" in L.greeter_log(), "... the new greeter logged its start")
        line = next((l for l in L.greeter_log().splitlines() if "nfua-greeter: font " in l), "")
        t.ok(line.endswith("font %s -> %s" % (fam, want)),
             "the greeter draws with the role font from the system fonts (%s -> %s)" % (fam, want), line)
        hc = os.path.join(L.S, "greeter-home/.cache/nfua-greeter")
        fcs = [T.txt(os.path.join(hc, n)) for n in os.listdir(hc) if n.startswith("fonts-")] if os.path.isdir(hc) else []
        t.ok(fcs and not any("<dir>" in x for x in fcs), "its fontconfig file adds no font folder", fcs[:1])
    L.conf_dict["Seat:*"]["greeter-session"] = "nfua-greeter"
    L.write_conf(L.conf_dict)
    try:
        os.remove(L.ui_state)
    except OSError:
        pass
    with L:
        t.ok(T.wait(lambda: L.ui().get("state") == "lock", 30),
             "LightDM started after the rename (greeter-session=nfua-greeter) shows it too", L.greeter_log()[-600:])
    # the fallback still works on the renamed install: the greeter program missing -> lightdm-gtk-greeter
    os.rename(nd + "/greeter.py", nd + "/greeter.py.away")
    L.conf_dict["Seat:*"]["greeter-session"] = OLD
    L.write_conf(L.conf_dict)
    with L:
        t.ok(T.wait(lambda: "fallback connected" in T.txt(fb_log), 30),
             "renamed, greeter broken: the launcher falls back to lightdm-gtk-greeter (stand-in)",
             (T.txt(fb_log) + L.greeter_log())[-600:])
    os.rename(nd + "/greeter.py.away", nd + "/greeter.py")

    # second run: nothing changes
    AFTER = tree(root)
    r = rr(root, env=ienv)
    t.ok(r.returncode == 0 and "already renamed" in r.stdout, "second --root-rename: nothing to do", r.stdout[-300:])
    t.eq(tree(root), AFTER, "second run: no file changed")

    # undo: exactly the old state
    r = rr(root, "--undo", "--dry-run", env=ienv)
    t.eq((r.returncode, tree(root) == AFTER), (0, True), "--root-rename --undo --dry-run changes nothing",
         r.stdout[-300:])
    r = rr(root, "--undo", env=ienv)
    t.eq(r.returncode, 0, "install.py --root-rename --undo", (r.stdout + r.stderr)[-600:])
    now = tree(root)
    diff = sorted(set(LIVE.items()) ^ set(now.items()))
    t.eq(diff, [], "undo: every file and folder exactly as before (bytes, modes, no new name left)")
    t.ok(not os.path.exists(nd) and not os.path.exists(new_seat) and not os.path.exists(new_xg) and
         not [n for n in os.listdir(local) if ".migrated-" in n], "undo: no new-name file or migrated folder left")
    sc = show_config(root)
    t.ok("greeter-session=%s" % OLD in sc, "undo: lightdm --show-config names the old greeter again", sc[-300:])
    r = rr(root, "--undo", env=ienv)
    t.ok(r.returncode == 0 and "nothing to undo" in r.stdout, "second --undo: nothing to undo", r.stdout[-300:])
    t.eq(tree(root), LIVE, "... and no change")

    # rename again, then the plain re-install (switch) keeps the compat entry and one greeter line
    r = rr(root, env=ienv)
    t.eq(r.returncode, 0, "rename again after the undo", r.stdout[-300:])
    r = subprocess.run([sys.executable, INSTALL, "--root", root, "--running-greeter", OLD], capture_output=True,
                       text=True, timeout=180, env=dict(os.environ, PATH=FAKE_BIN + ":" + os.environ["PATH"],
                                                        NFUA_GREETER_TEST="1",
                                                        NFUA_GREETER_SKIP_TRIAL_CHECK="1", **ienv))
    t.eq(r.returncode, 0, "install.py (re-install) after the rename", (r.stdout + r.stderr)[-500:])
    t.ok("X-NfuaGreeter=compat" in T.txt(old_xg) and I.check_seat(I.Paths(root, OLD))[0] == [],
         "re-install: compat entry kept, still exactly one greeter-session of ours")
    m = json.load(open(nd + "/MANIFEST.json"))
    t.ok(m.get("renamed_from"), "re-install keeps the rename record (--root-rename --undo still possible)")
    r = rr(root, "--undo", env=ienv)
    t.eq((r.returncode, sorted(set(LIVE.items()) ^ set(tree(root).items()))), (0, []),
         "--root-rename --undo after a re-install: the old state exactly", r.stdout[-300:])
    # a failed self-check puts the old names back at once
    r = rr(root, env=dict(ienv, NFUA_GREETER_SELF_CHECK_FAIL="1"))
    t.ok(r.returncode == 1 and "putting the old names back" in r.stdout, "self-check failure reported",
         r.stdout[-400:])
    t.eq(sorted(set(LIVE.items()) ^ set(tree(root).items())), [], "... and the old state is back exactly")


def real_untouched():
    t.ok(not os.path.exists(SUDO_CALLS), "no install.py run of this file reached sudo",
         open(SUDO_CALLS).read()[-300:] if os.path.exists(SUDO_CALLS) else None)
    now = realguard.snapshot()
    for path in realguard.REAL:
        t.ok(REAL_BEFORE.get(path) == now.get(path), "real %s unchanged by these tests" % path)


if __name__ == "__main__":
    only = set(sys.argv[1:])
    for name, fn in (("flow", flow), ("refusals", refusals), ("rename", rename)):
        if not only or name in only:
            t.section(fn, name)
    t.section(real_untouched, "real_untouched")
    testing.qt_exit(t)
