"""Qt tests without any screen. Call `setup()` BEFORE the first PyQt6 import:

    import os, pwd, sys
    sys.path.insert(0, os.environ.get("NFUA_COMMON") or
                    os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "<apps>", "nfua-common"))
    from nfua_common.testing import offscreen
    TMP = offscreen.setup(app="nfua-paint")       # also a throwaway HOME / XDG folders
    TMP = offscreen.setup(app="nfua-calc", model="B")   # an app that turns Qt's scaling off
    from PyQt6.QtWidgets import QApplication

The agent shell exports QT_QPA_PLATFORM=xcb and DISPLAY=:0, so `setdefault(..., "offscreen")`
does nothing and the windows (and clipboard writes) land on the real desktop. Here the platform
is set unconditionally and DISPLAY is dropped.

Model: nfua-actioncenter/tests/common.py, nfua-paint/tests/common.py.
"""

import atexit
import os
import pwd
import shutil
import tempfile

from nfua_common.instance import env_name
from nfua_common import automation, legacy

DROP = ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR",
        "WINIT_X11_SCALE_FACTOR",
        "SESSION_MANAGER", "DESKTOP_STARTUP_ID", "XDG_ACTIVATION_TOKEN",
        "DBUS_SESSION_BUS_ADDRESS", "DBUS_SESSION_BUS_PID", "QT_QPA_PLATFORMTHEME")

# 0.1.21: a session bus address that leads nowhere. Only UNSETTING the address is not enough:
# libdbus, GDBus and xfconf then fall back to $XDG_RUNTIME_DIR/bus, the user's REAL session
# bus (/run/user/<uid>/bus); found by the Settings chat with strace (xfconf-query woke the real
# xfconfd during suites). Every screenless helper sets this and a runtime folder of its own.
NO_BUS = "unix:path=/nonexistent/nfua-common-no-bus"


SWEEP_AGE = 3600          # 0.1.26: leftovers older than this (seconds) and used by no process are removed
_swept = False


def _uses(roots):
    """The roots (real paths) that a process of this user still uses: in its environment, as its
    working folder or through an open file."""
    uid, used = os.getuid(), set()
    pre = [(r, r + os.sep) for r in roots]

    def hit(v):
        for r, rs in pre:
            if v == r or v.startswith(rs):
                used.add(r)
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        d = "/proc/" + pid
        try:
            if os.stat(d).st_uid != uid:
                continue
            with open(d + "/environ", "rb") as f:
                for kv in f.read().split(b"\0"):
                    _k, _e, v = kv.partition(b"=")
                    for part in os.fsdecode(v).split(":"):
                        hit(part)
            hit(os.readlink(d + "/cwd"))
            for fd in os.listdir(d + "/fd"):
                try:
                    hit(os.readlink(d + "/fd/" + fd))
                except OSError:
                    pass
        except OSError:
            continue
    return used


def _newest(path, cap=2000):
    """The newest modification time in `path` (at most `cap` entries looked at)."""
    newest, n = os.lstat(path).st_mtime, 0
    for top, dirs, files in os.walk(path):
        for name in dirs + files:
            n += 1
            try:
                newest = max(newest, os.lstat(os.path.join(top, name)).st_mtime)
            except OSError:
                pass
            if n >= cap:
                return newest
    return newest


def leftovers(max_age=SWEEP_AGE, now=None, tmp=None, cache=None):
    """Throwaway folders of earlier test runs that may go: `<tmp>/nfua-run-*` (runtime folders of
    offscreen.setup and the screenless helpers) and `~/.cache/<name>-test/off-*` (sandboxes of
    offscreen.setup), owned by this user, real folders (no links), nothing in them newer than
    `max_age` seconds, and no process of this user using them."""
    import glob
    import time
    now = time.time() if now is None else now
    tmp = tmp or tempfile.gettempdir()
    cache = cache or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache")   # home-scan: ok (the sandbox base under ~/.cache)
    cand = []
    for pat, parent_ok in ((os.path.join(tmp, "nfua-run-*"), lambda d: d == os.path.realpath(tmp)),
                           (os.path.join(cache, "*-test", "off-*"),
                            lambda d: os.path.dirname(d) == os.path.realpath(cache) and d.endswith("-test"))):
        for p in glob.glob(pat):
            try:
                st = os.lstat(p)
            except OSError:
                continue
            import stat as _stat
            if not _stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
                continue
            rp = os.path.realpath(p)
            if not parent_ok(os.path.dirname(rp)):
                continue
            try:
                if now - _newest(rp) < max_age:
                    continue
            except OSError:
                continue
            cand.append(rp)
    if not cand:
        return []
    used = _uses(cand)
    return [p for p in cand if p not in used]


def sweep(max_age=SWEEP_AGE, **kw):
    """Remove `leftovers()` (0.1.26; 46 runtime folders and 150 sandboxes had piled up by
    2026-11-16: a test that ends through os._exit or a crash never runs atexit). Returns them."""
    gone = []
    for p in leftovers(max_age, **kw):
        base = os.path.basename(p)
        if not (base.startswith("nfua-run-") or base.startswith("off-")) or os.path.islink(p):
            continue
        shutil.rmtree(p, ignore_errors=True)
        if not os.path.exists(p):
            gone.append(p)
    return gone


def _on_exit(fn, *args):
    """Run fn at the end of the process: atexit, AND nfua_common.qt.leave's own list (leave()
    and testing.qt_exit end through os._exit, which skips atexit)."""
    atexit.register(fn, *args)
    try:
        from nfua_common.qt import leave
        leave.at_exit(fn, *args)
    except ImportError:
        pass


def real_bus(address):
    """True when `address` is a bus to talk to (not empty and not NO_BUS)."""
    return bool(address) and address != NO_BUS


def _real_runtime(path):
    return not path or path.startswith("/run/user/")


def setup(app=None, scale="2", sandbox=True, keep_bus=False, env=None, model="A"):
    """Force the offscreen platform. Returns the throwaway folder (None with sandbox=False).

    scale + model say how the test is enlarged ("2" = like the real session, None = not at all).
    The two models of scale.py need different things, so say which one the app is:
      model="A" (default; the app lets Qt scale): QT_SCALE_FACTOR=<scale>, sizes in the test
        are logical pixels.
      model="B" (the app calls scale.qt_scaling_off and draws at its own factor): Qt is left
        at 1:1 (QT_ENABLE_HIGHDPI_SCALING=0, no QT_SCALE_FACTOR) and `$<APP>_SCALE=<scale>` is
        set, which is what `scale.app_scale(app)` reads; sizes in the test are device pixels.
        Needs `app`. (Before 0.1.4 such apps passed scale=None and set their variable by hand;
        that still works.)
    sandbox: HOME, XDG_CONFIG_HOME, XDG_CACHE_HOME, XDG_DATA_HOME, XDG_STATE_HOME, XDG_BIN_HOME,
    XDG_RUNTIME_DIR point into a
    fresh folder under ~/.cache/<app>-test/ that is removed when the process ends.
    keep_bus: leave DBUS_SESSION_BUS_ADDRESS alone (only inside a private bus!). Otherwise it
    is set to NO_BUS, an address that leads nowhere (since 0.1.21; unset, libraries fell back
    to the real bus in /run/user/<uid>), and DBUS_SESSION_BUS_PID is dropped.
    XDG_RUNTIME_DIR is never the real /run/user/<uid> (0.1.21): with sandbox=False a
    throwaway folder is made for it too (kept: a runtime folder the caller set elsewhere).
    The regional format of `nfua_common.fmt` is pinned to en_US (numbers and dates) unless
    `$NFUA_SHELL_REGION` is already set; a test of the format itself sets it to "" and writes
    its own region file in the throwaway config folder."""
    global _swept
    if not _swept:                      # once per process: leftovers of earlier runs (0.1.26)
        _swept = True
        try:
            sweep()
        except Exception:
            pass
    e = os.environ if env is None else env
    e["QT_QPA_PLATFORM"] = "offscreen"
    for k in DROP:
        if k.startswith("DBUS_SESSION_BUS") and keep_bus:
            continue
        e.pop(k, None)
    if not keep_bus:
        e["DBUS_SESSION_BUS_ADDRESS"] = NO_BUS
    for k in automation.keys(e):
        e.pop(k, None)
    if model not in ("A", "B"):
        raise ValueError("offscreen.setup: model is 'A' (Qt scales) or 'B' (own metrics)")
    if model == "B":
        if not app:
            raise ValueError("offscreen.setup: model='B' needs app= (for $<APP>_SCALE)")
        e.pop("QT_SCALE_FACTOR", None)
        e["QT_ENABLE_HIGHDPI_SCALING"] = "0"
        name = env_name(app, "SCALE")
        if scale:
            e[name] = str(scale)
        else:
            e.pop(name, None)
    elif scale:
        e["QT_SCALE_FACTOR"] = str(scale)
    else:
        e.pop("QT_SCALE_FACTOR", None)
    e["XDG_CURRENT_DESKTOP"] = "XFCE"
    legacy.setdefault("NFUA_COMMON_RESTART_TEST", os.devnull, e)   # nfua_common.restart: never touch systemd in tests
    legacy.setdefault("NFUA_SHELL_REGION", "en_US:en_US", e)     # nfua_common.fmt: fixed format in tests
    e.setdefault("NFUA_LANGUAGE", "en")                           # nfua_common.i18n: English texts in tests (0.2.9)
    legacy.setdefault("NFUA_SHELL_FONT_SMOOTHING", "off", e)     # nfua_common.fonts: hard-pixel text in tests (0.1.22)
    legacy.setdefault("NFUA_SHELL_SCALE_DEFAULT", "2", e)       # 0.2.15: the fresh-user scale without the real screen
    legacy.setdefault("NFUA_SHELL_THEME", "dark", e)             # nfua_common.theme: fixed look in tests ("" = read the file)
    e.setdefault("NFUA_SYSTEM_XFCONF_DIR", "")
    e["QT_NO_XDG_DESKTOP_PORTAL"] = "1"
    e.setdefault("GIO_USE_VFS", "local")                 # 0.1.28: no gvfs (it may start wsdd, which we cannot end)
    legacy.setdefault("NFUA_HARNESS", "offscreen.setup", e)        # testing.require_harness (0.1.23)
    from nfua_common.testing import apply_sudo_shim       # 0.1.27: no root for tests (sudo shim first)
    apply_sudo_shim(e)
    from nfua_common.testing import no_core_dumps         # 0.1.29: this process and its children
    no_core_dumps()
    if not sandbox:
        if _real_runtime(e.get("XDG_RUNTIME_DIR", "")) and not keep_bus:
            run = tempfile.mkdtemp(prefix="nfua-run-")
            os.chmod(run, 0o700)
            e["XDG_RUNTIME_DIR"] = run
            _on_exit(_remove_run, run)
        return None
    real = pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (the sandbox base under ~/.cache)
    base = os.path.join(real, ".cache", (app or "nfua") + "-test")
    os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="off-", dir=base)
    for name, sub in (("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"), ("XDG_CACHE_HOME", "home/.cache"),
                      ("XDG_DATA_HOME", "home/.local/share"), ("XDG_STATE_HOME", "home/.local/state"),
                      ("XDG_BIN_HOME", "home/.local/bin"), ("XDG_RUNTIME_DIR", "run")):
        p = os.path.join(tmp, sub)
        os.makedirs(p, exist_ok=True)
        e[name] = p
    os.chmod(os.path.join(tmp, "run"), 0o700)
    fonts = os.path.join(real, ".local", "share", "fonts")          # the user's fonts, read only
    fc = os.path.join(real, ".config", "fontconfig")
    if os.path.isdir(fc):
        shutil.copytree(fc, os.path.join(tmp, "home/.config/fontconfig"))
    if os.path.isdir(fonts):         # named in fontconfig, NOT linked into the HOME (0.1.11: no write-through)
        from xml.sax.saxutils import escape
        os.makedirs(os.path.join(tmp, "home/.config/fontconfig/conf.d"), exist_ok=True)
        with open(os.path.join(tmp, "home/.config/fontconfig/conf.d/00-nfua-look.conf"), "w") as f:
            f.write('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
                    '<fontconfig><dir>%s</dir></fontconfig>\n' % escape(fonts))
    e["REAL_HOME"] = real
    if legacy.getenv("NFUA_COMMON_RESTART_TEST", None, e) == os.devnull:
        legacy.setenv("NFUA_COMMON_RESTART_TEST", os.path.join(tmp, "restart-calls"), e)
    if env is None:
        _on_exit(_remove, tmp, base)
    return tmp


def _remove_run(run):
    if not os.path.exists(run):
        return
    base = tempfile.gettempdir()
    if (os.path.realpath(run).startswith(os.path.realpath(base) + os.sep + "nfua-run-")
            and not os.path.islink(run)):
        shutil.rmtree(run, ignore_errors=True)


def _remove(tmp, base):
    if not os.path.exists(tmp):
        return
    if os.path.realpath(tmp).startswith(os.path.realpath(base) + os.sep) and not os.path.islink(tmp):
        shutil.rmtree(tmp, ignore_errors=True)


def is_offscreen():
    return os.environ.get("QT_QPA_PLATFORM") == "offscreen" and "DISPLAY" not in os.environ
