#!/usr/bin/python3
"""Alt+Tab task switcher of the NFUA OS shell for Xfce / xfwm4 on X11.

  nfua-alttab --daemon     run the switcher (what the systemd unit runs)
  nfua-alttab --start      start it as the user unit `nfua-alttab` (session environment)
  nfua-alttab --status     JSON: running, pid, key grab, last timings, settings (exit 0 also when
                           not running: "running": false)
  nfua-alttab --get KEY    one setting;  --set KEY VALUE (or K1=V1 K2=V2 ...): change settings
  nfua-alttab --restart    quit + start
  nfua-alttab --quit       stop it (Alt+Tab then does nothing until it is started again)
  nfua-alttab --reload     re-read the config file
  nfua-alttab --taskview   open / close Task View (Win+Tab; the taskbar's Task View button)
  nfua-alttab --desktop new|close|left|right
                           virtual desktops (xfwm4 workspaces), as Win+Ctrl+D / F4 / Left / Right

See README.md. Code map: x.py (X11), windows.py (which windows, order), thumbs.py (pictures),
panel.py (the panel), taskview.py (Task View), desktops.py (workspaces), apps.py (launcher
icons), install.py (take over / give back Alt+Tab), oldnames.py (the names before the rename).
"""
import json
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
_LIB = os.environ.get("NFUA_COMMON")
if not (_LIB and os.path.isfile(os.path.join(_LIB, "nfua_common", "__init__.py"))):
    _LIB = os.path.join(os.path.dirname(HERE), "nfua-common")
if os.path.isfile(os.path.join(_LIB, "nfua_common", "__init__.py")) and _LIB not in sys.path:
    sys.path.insert(0, _LIB)
if HERE not in sys.path:
    sys.path.insert(1, HERE)
from nfua_common import cli, config, instance, lockwatch, paths, restart  # noqa: E402

import oldnames  # noqa: E402

SCRIPT = os.path.join(HERE, "nfua_alttab.py")
APP = UNIT = "nfua-alttab"                         # command, unit, runtime file prefix
CONF = "alttab"                                    # ~/.config/nfua/alttab, ~/.cache/nfua/alttab
ARGV = ["/usr/bin/python3", SCRIPT, "--daemon"]
DESCRIPTION = "Task switcher (Alt+Tab)"
TEST = bool(restart.test_file())                   # inside an nfua_common test harness
KEYS = {
    "show_delay_ms": cli.Int(120, 0, 2000, "a quicker Alt+Tab tap switches without showing the panel (ms)", clamp=True),
    "thumb_height": cli.Int(180, 48, 400, "picture height in logical px (shrinks with many windows)", clamp=True),
    "font": cli.Text("", "title font; empty = the shell's ui font role", max=100, empty=True),
    "font_px": cli.Int(12, 8, 40, "title size in logical px (24 screen px at 200 %)", clamp=True),
    "scale": cli.Num(0, 0, 4, "0 = the desktop's own scale (Qt's factor: 2 at 200 %, 1.5 at 150 %)"),
    "live": cli.Bool(True, "keep the pictures live while the panel is open"),
    "live_fps": cli.Int(15, 1, 60, "at most this many refreshes per second per window", clamp=True),
    "snapshot_on_focus": cli.Bool(True, "one small picture of a window after it came to the front"),
    "this_workspace_only": cli.Bool(False, "only the windows of the current workspace"),
    "sticky": cli.Bool(True, "Ctrl+Alt+Tab: the panel stays until Enter / Esc / click"),
    "snap_assist": cli.Bool(True, "after a window is snapped to a half / quarter, offer the other windows for the free half"),
}
SNAP_AREAS = ("left", "right", "topleft", "topright", "bottomleft", "bottomright")
DEFAULTS = {k: spec.default for k, spec in KEYS.items()}


def display_name():
    d = os.environ.get("DISPLAY", "")
    host, _, rest = d.rpartition(":")
    return host + ":" + rest.split(".")[0]


def runtime_dir():
    return instance.runtime_dir()


def runtime_file(suffix, prefix=APP):
    """<runtime>/<prefix><host>:<n><suffix>: one switcher per display."""
    return os.path.join(runtime_dir(), "%s%s%s" % (prefix, display_name().replace("/", "_"), suffix))


def sock_path():
    return runtime_file(".sock")


def lock_path():
    return runtime_file(".lock")


def old_runtime_files():
    """The runtime files of the legacy name (socket, lock): never created any more (audit H-29);
    a stale one left by an older build is removed once at the start (oldnames.retire_runtime)."""
    old = oldnames.old_name()
    if not old:
        return []
    return [runtime_file(".sock", old), runtime_file(".lock", old)]


def log_path():
    return oldnames.getenv("LOG") or paths.cache_dir(CONF, "alttab.log")


def log(*words):
    try:
        p = log_path()
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > 1 << 20:
            os.replace(p, p + ".old")
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(w) for w in words) + "\n")
    except OSError:
        pass


def config_path():
    """~/.config/nfua/alttab/config.json ($NFUA_ALTTAB_CONFIG overrides, tests)."""
    return oldnames.getenv("CONFIG") or paths.config_dir(CONF, "config.json")


def load_config():
    """The settings in force: the file's values of the right type, clamped to their range
    (a value out of range is clamped, not dropped: as before the move)."""
    data, err = config.read_checked(config_path())
    if err:
        log("config ignored:", err)
    cfg = dict(DEFAULTS)
    for k, v in data.items():
        if k in DEFAULTS and (type(v) is type(DEFAULTS[k]) or (
                isinstance(KEYS[k], cli.Num) and type(v) in (int, float))):   # scale 1.5 (default 0)
            cfg[k] = v
    return {k: KEYS[k].effective(v) if getattr(KEYS[k], "clamp", False) else v      # clamp=True: out of range -> bound
            for k, v in cfg.items()}


def save_settings(values):
    """--set when the switcher is not running, and the running one's own path: only these keys."""
    config.merge_write(config_path(), values)


# ------------------------------------------------------------------------------ client side
def live_sock():
    """The socket to ask (the name before the rename is no longer served or asked: audit H-29)."""
    return sock_path()


def ask(command, timeout=3.0):
    """Send one command to the running daemon. Returns the answer (dict) or None."""
    r = instance.ask(live_sock(), command, timeout=timeout)
    try:
        return json.loads(r) if r else None
    except ValueError:
        return None


def alive():
    return ask("ping", 0.5) is not None


def start():
    if ask("ping"):
        print("nfua-alttab: already running")
        return 0
    ok, detail = restart.start_unit(ARGV, UNIT, restart_on_failure=True, description=DESCRIPTION,
                                    log=log_path() + ".out")
    if not ok:
        print("nfua-alttab: " + detail, file=sys.stderr)
        return 1
    if restart.wait_until(lambda: ask("ping", 0.5), 5):
        return 0
    print("nfua-alttab: started but not answering (see %s)" % log_path(), file=sys.stderr)
    return 1


def quit_daemon():
    was = ask("quit")
    restart.wait_until(lambda: not alive(), 3)
    restart.stop_unit(UNIT)
    return bool(was)


def restart_daemon():
    ok, detail = restart.restart(ARGV, UNIT, quit=lambda: ask("quit"), alive=alive,
                                 ready=lambda: bool(ask("ping", 0.5)), restart_on_failure=True,
                                 description=DESCRIPTION, log=log_path() + ".out")
    if not ok:
        print("nfua-alttab: " + detail, file=sys.stderr)
    return 0 if ok else 1


# ------------------------------------------------------------------------------ the daemon
def starts_path():
    return runtime_file(".starts")


def crash_guard():
    """Started 4 times within a minute = it keeps crashing: hand Alt+Tab back to xfwm4 and stay
    down, so Alt+Tab is never dead. (`install.py` takes it over again once the cause is fixed.)
    4 is below systemd's own limit (5 starts in 10 s), so this runs before systemd gives up."""
    p = starts_path()                              # removed again on every clean stop
    now = time.time()
    try:
        with open(p) as f:
            stamps = [float(v) for v in f.read().split() if now - float(v) < 60]
    except (OSError, ValueError):
        stamps = []
    stamps.append(now)
    try:
        with open(p, "w") as f:
            f.write(" ".join("%.1f" % v for v in stamps))
    except OSError:
        pass
    if len(stamps) < 4:
        return
    log("started %d times in a minute: giving Alt+Tab back to xfwm4" % len(stamps))
    try:
        os.remove(p)
        sys.path.insert(0, HERE)
        import install
        install.restore_bindings()
        if not TEST:
            subprocess.run(["notify-send", "-u", "critical", "Alt+Tab switcher keeps failing",
                            "Alt+Tab is back on the window manager's own switcher. Log: " + log_path()],
                           capture_output=True, timeout=5)
    except Exception as e:                         # noqa: BLE001
        log("fallback failed:", e)
    sys.exit(0)


class Scale(float):
    """A fractional desktop scale (1.5 at 150 %, 2.5 at 250 %). Every box in panel.py / taskview.py
    is whole logical px times the scale; with this type `v * s` is whole screen px (rounded half up)
    and `v // s` whole logical px, so the drawing code works unchanged. Whole scales are plain ints
    (desktop_scale), so 100 % / 200 % run exactly the code they always ran."""

    def __mul__(self, other):
        return math.floor(float(self) * other + 0.5) if isinstance(other, (int, float)) else NotImplemented
    __rmul__ = __mul__

    def __rfloordiv__(self, other):
        return math.floor(other / float(self)) if isinstance(other, (int, float)) else NotImplemented

    def __index__(self):                           # a lone `s` (1-logical-px lines, pen widths)
        return max(1, math.floor(float(self) + 0.5))


SESSION_ENV = None                                 # the environment before the daemon drops Qt's scaling


def desktop_scale(cfg, env=None):
    """How much the desktop is enlarged: the config's `scale` when set, else the session's factor
    through nfua_common.scale.app_scale (Qt's factor first: QT_SCREEN_SCALE_FACTORS=1.5 at 150 %,
    not the GDK integer 1; then GDK_SCALE, then xfconf). A plain int when whole (2 at 200 %),
    else a Scale."""
    from nfua_common import scale as scalemod
    v = scalemod.app_scale(APP, env=oldnames.with_new_env(env if env is not None else (SESSION_ENV or os.environ)),
                           configured=cfg.get("scale") or None, ask_xfconf=True)
    v = round(max(1.0, min(4.0, float(v))) * 4) / 4    # quarter steps: 1, 1.25, 1.5 ... 4
    return int(v) if v == int(v) else Scale(v)


def icon_theme():
    try:
        r = subprocess.run(["xfconf-query", "-c", "xsettings", "-p", "/Net/IconThemeName"],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _daemon_types():
    from PyQt6.QtCore import QObject, QSocketNotifier, Qt, QTimer, pyqtSignal
    from PyQt6.QtWidgets import QApplication, QWidget

    import apps
    import panel as panelmod
    import taskview as taskviewmod
    import thumbs as thumbsmod
    import windows as winlistmod
    import x as xmod
    from x import (CONFIGURE_NOTIFY, CONTROL, DESTROY_NOTIFY, KEY_PRESS, KEY_RELEASE, LOCK, MAPPING_NOTIFY, MOD1,
                   PROPERTY_NOTIFY, SHIFT, STRUCTURE_NOTIFY_MASK, UNMAP_NOTIFY, XK)

    # Alt+Tab held by another program: try again after these waits (ms), the last one for good;
    # back to the first after a success, a keyboard mapping change, a new window manager or
    # --reload (Wave A 2026-11-27; before, every 2 s forever: ~50 wake-ups / 10 s on a laptop)
    GRAB_RETRY_MS = (200, 1000, 5000, 30000)

    class Session:
        def __init__(self):
            self.wins, self.sel, self.sticky, self.shown = [], 0, False, False
            self.grabbed = False
            self.time = 0                  # X time of the newest key event
            self.t_press = self.t_ready = self.t_show = self.t_drawn = 0.0
            self.queue = []                # windows still to be redirected
            self.timers = []
            self.snap = None               # Snap Assist: {"xid", "frame", "free": (x, y, w, h) frame px, ...}

    class LockBridge(QObject):
        locked = pyqtSignal(str)

    class Switcher:
        def __init__(self, app, every, once):
            self._app, self._every, self._once = app, every, once
            self.cfg = load_config()
            self.x = xmod.X()
            self.x.select_root_properties()
            self.windows = winlistmod.WindowList(self.x)
            self.thumbs = thumbsmod.Thumbs(self.x)
            self.icons = panelmod.Icons(apps.AppIndex(), self.x, icon_theme())
            self.scale = desktop_scale(self.cfg)
            self.panel = panelmod.Panel(self.icons, self.thumbs, self.cfg, self.scale,
                                        self.click_activate, self.click_close)
            self.session = None
            self.grabs = []                # (keycode, mods) we hold
            self.grab_ok = False
            self.sticky_ok = False
            self.tab = 0
            self.alt_codes = set()
            self.keysyms = {}
            self._retry = None
            self._retry_n = 0              # failed tries since the last success / reset (GRAB_RETRY_MS)
            self._retry_ms = 0             # the pending try's wait (0 = none pending)
            self._snap = None
            self._drain = False
            self._grab_watchdog = None
            self.stats = {"opens": 0, "quick_taps": 0, "shown": 0, "cancelled": 0, "snapshots": 0,
                          "snap_assist": 0, "snap_assist_placed": 0, "started": time.time()}
            self.placed = (0, 0.0)         # (window we snapped ourselves, when): its own snap report is ours
            self.panel.on_empty = self.click_empty
            self.tv = taskviewmod.TaskView(self, log, self._every, self._once)
            self.tv_grabs, self.tv_grab_ok, self.super_mask = [], False, 0
            self.a_wm_check = self.x.atom("_NET_SUPPORTING_WM_CHECK")   # a new window manager: try again now
            self.desk_atoms = {self.x.atom(n) for n in ("_NET_NUMBER_OF_DESKTOPS", "_NET_CURRENT_DESKTOP",
                                                        "_NET_DESKTOP_NAMES", "_NET_WORKAREA")}
            self.last = {}
            self.notifier = QSocketNotifier(self.x.fd, QSocketNotifier.Type.Read)
            self.notifier.activated.connect(lambda *_: self.pump())
            self._lock_bridge = LockBridge(self._app)
            self._lock_bridge.locked.connect(self._on_lock, Qt.ConnectionType.QueuedConnection)
            self.lockwatch = lockwatch.LockWatch(
                on_lock=lambda reason="": self._lock_bridge.locked.emit(str(reason or ""))
            )
            self._app.aboutToQuit.connect(self.lockwatch.close)
            self.grab_keys()
            self.pump()

        def is_locked(self):
            if lockwatch._allow_override(os.environ, None) and os.environ.get("NFUA_LOCK_STATE") is not None:
                return lockwatch.is_session_locked()
            if self.lockwatch is not None:
                return self.lockwatch.is_locked() or lockwatch._lockscreen_marker_up(os.environ)
            return lockwatch.is_session_locked()

        def _grab_active_desired(self):
            """True only when Switcher or Task View is open and legitimately owns keyboard input."""
            return self.session is not None or bool(getattr(getattr(self, "tv", None), "is_open", False))

        def ensure_ungrabbed(self, force=False, why=""):
            """Invariant check: whenever Switcher and Task View are both closed, ensure neither our
            Xlib connection nor Qt holds an active or frozen keyboard grab."""
            if self._grab_active_desired():
                return False
            released = False
            try:
                grabber = QWidget.keyboardGrabber()
                if grabber is not None:
                    grabber.releaseKeyboard()
                    released = True
            except Exception:                      # noqa: BLE001
                pass
            x_grabbed = bool(getattr(self.x, "keyboard_grabbed", False))
            if force or x_grabbed or released:
                if x_grabbed and why:
                    log("grab watchdog (%s): releasing leaked keyboard grab" % why)
                try:
                    self.x.ungrab_keyboard()
                except Exception:                  # noqa: BLE001
                    pass
                released = True
            return released

        def _schedule_grab_watchdog(self):
            """One-shot post-close safety check (50 ms): confirms no keyboard grab survived
            dismissal without creating any periodic wake-ups while idle."""
            if getattr(self, "_grab_watchdog", None) is not None:
                try:
                    self._grab_watchdog.stop()
                    self._grab_watchdog.deleteLater()
                except RuntimeError:
                    pass
                self._grab_watchdog = None
            if hasattr(self, "_once") and callable(self._once):
                self._grab_watchdog = self._once(50, self._on_grab_watchdog)

        def _on_grab_watchdog(self):
            w = getattr(self, "_grab_watchdog", None)
            self._grab_watchdog = None
            if w is not None:
                try:
                    w.deleteLater()
                except RuntimeError:
                    pass
            if not self._grab_active_desired():
                self.ensure_ungrabbed(force=True, why="post-close")

        def _on_lock(self, _reason=""):
            try:
                self.tv.close()
            finally:
                try:
                    self.cancel()
                finally:
                    self.x.ungrab_keyboard()
                    self.x.flush()

        # ---- keys ------------------------------------------------------------------------
        def grab_keys(self):
            x = self.x
            for code, mods in self.grabs:
                x.ungrab_key(code, mods)
            self.grabs = []
            mods = x.modifier_keys()
            self.tab = x.keycode(XK["Tab"])
            self.alt_codes = set(mods.get(3, [])) or {c for c in (x.keycode(XK["Alt_L"]), x.keycode(XK["Alt_R"])) if c}
            self.keysyms = {}
            ignorable = [LOCK]
            for name in ("Num_Lock", "Scroll_Lock"):
                code = x.keycode(XK[name])
                for mod, codes in mods.items():
                    if code and code in codes and (1 << mod) not in (SHIFT, LOCK, CONTROL, MOD1) \
                            and (1 << mod) not in ignorable:
                        ignorable.append(1 << mod)
            combos = [0]
            for bit in ignorable:
                combos += [c | bit for c in combos]
            ok = {}
            for base in (MOD1, MOD1 | SHIFT, MOD1 | CONTROL, MOD1 | CONTROL | SHIFT):
                if base & CONTROL and not self.cfg["sticky"]:
                    continue
                before = xmod.X.errors
                for c in combos:
                    x.grab_key(self.tab, base | c)
                x.sync()
                ok[base] = xmod.X.errors == before
                if ok[base]:
                    self.grabs += [(self.tab, base | c) for c in combos]
                else:
                    for c in combos:
                        x.ungrab_key(self.tab, base | c)
                    x.sync()
            self.grab_taskview(mods, combos)
            was = self.grab_ok
            self.grab_ok = bool(self.tab) and ok.get(MOD1, False) and ok.get(MOD1 | SHIFT, False)
            self.sticky_ok = ok.get(MOD1 | CONTROL, False)
            if self.grab_ok:
                self.retry_reset()
            elif self._retry is None:
                self._retry_ms = GRAB_RETRY_MS[min(self._retry_n, len(GRAB_RETRY_MS) - 1)]
                self._retry_n += 1
                self._retry = self._once(self._retry_ms, self._grab_again)
            # one line per change, and per step of the backoff (none once it waits the longest)
            if self.grab_ok != was or (not self.grab_ok and self._retry_n <= len(GRAB_RETRY_MS)):
                log("Alt+Tab grab:", "ok" if self.grab_ok else
                    "FAILED (another program holds it; next try in %d ms)" % self._retry_ms, "sticky:", self.sticky_ok)

        def retry_reset(self):
            """The backoff starts again from its first wait (the pending try is dropped)."""
            if self._retry is not None:
                self._retry.stop()
                self._retry = None
            self._retry_n, self._retry_ms = 0, 0

        def regrab(self):
            """Something that may have freed Alt+Tab happened: try at once, the backoff from the start."""
            self.retry_reset()
            self.grab_keys()

        def grab_taskview(self, mods, combos):
            """Win+Tab for Task View. Taken only when nobody holds it (on the real desktop xfwm4
            has it as switch_window_key until the user frees it, then `nfua-alttab --reload`).
            No retry timer: nothing runs while idle."""
            x = self.x
            for code, m in self.tv_grabs:
                x.ungrab_key(code, m)
            self.tv_grabs = []
            supers = {c for c in (x.keycode(XK["Super_L"]), x.keycode(XK["Super_R"])) if c}
            self.super_mask = 0
            for mod, codes in mods.items():
                if mod >= 3 and supers & set(codes) and (1 << mod) != MOD1:
                    self.super_mask = 1 << mod
                    break
            was = self.tv_grab_ok
            self.tv_grab_ok = False
            if self.super_mask and self.tab:
                before = xmod.X.errors
                for c in combos:
                    x.grab_key(self.tab, self.super_mask | c)
                x.sync()
                if xmod.X.errors == before:
                    self.tv_grabs = [(self.tab, self.super_mask | c) for c in combos]
                    self.tv_grab_ok = True
                else:
                    for c in combos:
                        x.ungrab_key(self.tab, self.super_mask | c)
                    x.sync()
            if was != self.tv_grab_ok or not self.tv_grab_ok:
                log("Win+Tab grab:", "ok" if self.tv_grab_ok else
                    "not taken (another program holds it, xfwm4's switch_window_key?)")

        def _grab_again(self):
            self._retry = None
            self._retry_ms = 0
            self.grab_keys()

        def sym(self, keycode):
            s = self.keysyms.get(keycode)
            if s is None:
                s = self.keysyms[keycode] = self.x.keysym(keycode)
            return s

        # ---- events of our X connection ----------------------------------------------------
        def drain_soon(self):
            """A call that waits for an answer may have pulled events into Xlib's queue, where the
            socket watch does not see them: look once more when idle."""
            if not self._drain and self.x.queued():
                self._drain = True
                QTimer.singleShot(0, self._drain_now)

        def _drain_now(self):
            self._drain = False
            self.pump()

        def pump(self):
            x = self.x
            had_error = False
            try:
                for ev in x.events():
                    try:
                        t = ev.type
                        if t == KEY_PRESS or t == KEY_RELEASE:
                            self.key(ev.xkey.keycode, ev.xkey.state, ev.xkey.time, t == KEY_PRESS)
                        elif t == PROPERTY_NOTIFY:
                            if ev.xproperty.window != x.root:
                                continue
                            if ev.xproperty.atom == self.windows.a_active:
                                self.active_changed()
                                self.snap_active_changed()
                                self.tv.active_changed()
                            elif ev.xproperty.atom == self.windows.a_clients:
                                alive = self.windows.prune()        # ids of closed windows get reused
                                self.thumbs.prune(alive)
                                self.icons.prune(alive)
                                if self.session and self.session.shown:
                                    self.reflow()
                                self.tv.windows_changed()
                            elif ev.xproperty.atom in self.desk_atoms:
                                self.tv.desktops_changed()
                            elif ev.xproperty.atom == self.a_wm_check and not self.grab_ok:
                                self.regrab()                       # a new window manager may have let go
                        elif t in (CONFIGURE_NOTIFY, UNMAP_NOTIFY, DESTROY_NOTIFY):
                            self.snap_frame_event(ev.xany.window, t)
                        elif t == MAPPING_NOTIFY:
                            x.refresh_mapping(ev)
                            self.regrab()
                        elif x.damage_event is not None and t == x.damage_event:
                            self.thumbs.damaged(ev.xdamage.drawable)
                    except Exception:                  # noqa: BLE001
                        had_error = True
                        import traceback
                        log("event error:", traceback.format_exc())
            finally:
                if not self._grab_active_desired():
                    self.ensure_ungrabbed(force=had_error, why="pump-finally")

        def key(self, code, state, when, press):
            if self.tv.is_open:
                if press:
                    self.tv.key(self.sym(code), state, XK, self.super_mask)
                return
            s = self.session
            if s is None:
                try:
                    if press and code == self.tab and self.super_mask and state & self.super_mask \
                            and not state & MOD1:
                        self.tv.open(when, "Win+Tab")
                    elif press and code == self.tab and state & MOD1:
                        self.begin(bool(state & SHIFT), bool(state & CONTROL), when)
                finally:
                    # A KeyPress arriving while idle came from a passive XGrabKey activation;
                    # if neither Switcher nor Task View opened, release the grab at once.
                    if not self._grab_active_desired():
                        self.ensure_ungrabbed(force=press, why="idle-key")
                return
            s.time = when
            if not press:
                if not s.sticky and code in self.alt_codes and not (self.x.keys_down() & self.alt_codes):
                    self.commit()
                return
            sym = self.sym(code)
            if sym in (XK["Tab"], XK["ISO_Left_Tab"]):
                self.step(-1 if state & SHIFT else 1)
            elif sym == XK["Right"]:
                self.step(1)
            elif sym == XK["Left"]:
                self.step(-1)
            elif sym in (XK["Down"], XK["Up"]):
                self.step_row(1 if sym == XK["Down"] else -1)
            elif sym == XK["Home"]:
                self.select(0)
            elif sym == XK["End"]:
                self.select(len(s.wins) - 1)
            elif sym in (XK["Delete"], XK["KP_Delete"]):
                self.close_tile(s.sel)
            elif sym == XK["Escape"]:
                self.cancel()
            elif sym in (XK["Return"], XK["KP_Enter"], XK["space"]):
                self.commit()

        # ---- a switch ------------------------------------------------------------------------
        def begin(self, back, sticky, when):
            t0 = time.perf_counter()
            if self.tv.is_open or self.is_locked():
                if not self.tv.is_open:
                    self.ensure_ungrabbed(force=True, why="begin-locked")
                return
            wins = self.windows.list(self.cfg["this_workspace_only"])
            if not wins:
                self.ensure_ungrabbed(force=True, why="begin-empty")
                return
            s = self.session = Session()
            try:
                s.t_press, s.time, s.wins = t0, when, wins
                n = len(wins)
                front = wins[0].xid == self.windows.active
                s.sel = (n - 1) if back else (1 if front and n > 1 else 0)
                s.grabbed = self.x.grab_keyboard(when, int(self.panel.winId()))
                s.sticky = sticky and self.cfg["sticky"] and s.grabbed
                self.stats["opens"] += 1
                s.timers.append(self._every(25, self._poll))
                s.t_ready = time.perf_counter()
                if s.sticky or self.cfg["show_delay_ms"] <= 0:
                    self.show()
                else:
                    s.timers.append(self._once(self.cfg["show_delay_ms"], self._show_timer))
            except Exception:                      # noqa: BLE001
                import traceback
                log("begin error:", traceback.format_exc())
                self.cancel()

        def _poll(self):
            """Safety net while a switch is on: Alt is up but we saw no release (the keyboard grab
            was refused or lost) -> switch now."""
            try:
                s = self.session
                if s is None:
                    self.ensure_ungrabbed(why="poll-idle")
                    return False
                self.pump()
                s = self.session
                if s is None:
                    self.ensure_ungrabbed(why="poll-after-pump")
                    return False
                if not s.sticky and not (self.x.keys_down() & self.alt_codes):
                    self.commit()
                    return False
                return True
            except Exception:                      # noqa: BLE001
                import traceback
                log("poll error:", traceback.format_exc())
                self.cancel()
                return False

        def _show_timer(self):
            try:
                if self.session is not None and not self.session.shown:
                    self.show()
                elif self.session is None:
                    self.ensure_ungrabbed(why="show-timer-idle")
            except Exception:                      # noqa: BLE001
                import traceback
                log("show timer error:", traceback.format_exc())
                self.cancel()

        def _watch_candidates(self, wins, tiles=None):
            """Shown window tiles that need live Composite redirect (skipping fullscreen/bypass/minimized,
            and reusing cached thumbnails under uncomposited X11 when a fullscreen/bypass window is active)."""
            shown = wins if tiles is None else [w for w, _t in zip(wins, tiles)]
            composited = bool(getattr(self.x, "compositor_running", lambda: False)())
            active_win = next((w for w in wins if w.xid == self.windows.active), None)
            reuse_cached = (not composited) and bool(active_win and (active_win.fullscreen or active_win.bypass))
            watched = self.thumbs.watched
            cache = self.thumbs.cache
            return [
                w for w in shown
                if w.mapped and not w.minimized and not w.fullscreen and not w.bypass
                and w.xid not in watched
                and not (reuse_cached and w.xid in cache)
            ]

        def show(self):
            s = self.session
            if s is None:
                self.ensure_ungrabbed(why="show-no-session")
                return
            if self.is_locked():
                self.cancel()
                return
            try:
                s.shown = True
                s.t_show = time.perf_counter()
                self.stats["shown"] += 1
                self.thumbs.spent, self.thumbs.captures = 0.0, 0
                alive = {w.xid for w in s.wins}
                self.thumbs.prune(alive)
                self.icons.prune(alive)
                self.panel.set_tiles(s.wins, s.sel, s.snap["free"] if s.snap else None)
                if not s.snap and s.wins and s.wins[0].xid == self.windows.active and s.wins[0].mapped:
                    w0 = s.wins[0]
                    need_snap = w0.xid not in self.thumbs.cache or (
                        not w0.fullscreen and not w0.bypass and not (self.cfg["live"] and self.thumbs.live)
                    )
                    if need_snap:
                        self.thumbs.snapshot(w0, *self.panel.thumb_box(0))      # it is in front: read it as shown
                self.panel.on_first_paint = self._first_paint
                self.panel.show()
                if self.session is not s:
                    self.panel.hide()
                    self.ensure_ungrabbed(force=True, why="show-raced")
                    return
                if s.grabbed:
                    QApplication.sync()
                    if self.session is not s or self.is_locked():
                        self.cancel()
                        return
                    regrab_ok = self.x.grab_keyboard(0, int(self.panel.winId()))
                    s.grabbed = regrab_ok or bool(getattr(self.x, "keyboard_grabbed", False))
                if self.cfg["live"] and self.thumbs.live:
                    s.queue = self._watch_candidates(s.wins, self.panel.tiles)
                    s.timers.append(self._every(16, self._live))
                self.drain_soon()
            except Exception:                      # noqa: BLE001
                import traceback
                log("show error:", traceback.format_exc())
                self.cancel()

        def _first_paint(self):
            QTimer.singleShot(0, self._on_screen)

        def _on_screen(self):
            s = self.session
            if s is not None and not s.t_drawn:
                s.t_drawn = time.perf_counter()
                self.last = {"windows": len(s.wins),
                             "prepare_ms": round((s.t_ready - s.t_press) * 1000, 2),
                             "show_ms": round((s.t_drawn - s.t_show) * 1000, 2),
                             "press_to_panel_ms": round((s.t_drawn - s.t_press) * 1000, 2),
                             "delay_ms": 0 if s.sticky else self.cfg["show_delay_ms"]}
                self.last["work_ms"] = round(self.last["prepare_ms"] + self.last["show_ms"], 2)

        def _live(self):
            """While the panel shows: start watching windows (a few per tick), refresh the pictures
            of the ones that drew something."""
            try:
                s = self.session
                if s is None or not s.shown:
                    if s is None:
                        self.ensure_ungrabbed(why="live-idle")
                    return False
                t0 = time.perf_counter()
                while s.queue and time.perf_counter() - t0 < 0.004:
                    self.thumbs.watch(s.queue.pop(0))
                self.pump()
                s = self.session
                if s is None or not s.shown:
                    if s is None:
                        self.ensure_ungrabbed(why="live-after-pump")
                    return False
                due = set(self.thumbs.due(time.monotonic()))
                if due:
                    interval = 1.0 / self.cfg["live_fps"]
                    for i, w in enumerate(s.wins):
                        if w.xid in due:
                            if self.thumbs.capture(w, *self.panel.thumb_box(i), interval):
                                self.panel.redraw_tile(i)
                            if time.perf_counter() - t0 > 0.006:
                                break
                return True
            except Exception:                      # noqa: BLE001
                import traceback
                log("live error:", traceback.format_exc())
                if self.session is None:
                    self.ensure_ungrabbed(why="live-error")
                    return False
                return True

        def select(self, i):
            s = self.session
            if s and s.wins:
                s.sel = i % len(s.wins)
                self.panel.select(s.sel)

        def step(self, d):
            s = self.session
            if s and s.wins:
                self.select(s.sel + d)

        def step_row(self, d):
            s = self.session
            if s is None or not s.wins:
                return
            tiles = self.panel.tiles if s.shown else None
            if not tiles or len(tiles) != len(s.wins):
                return self.step(d)
            cur = tiles[s.sel]
            rows = max(t["row"] for t in tiles) + 1
            if rows == 1:
                return
            row = (cur["row"] + d) % rows
            cx = cur["x"] + cur["w"] / 2
            best = min((i for i, t in enumerate(tiles) if t["row"] == row),
                       key=lambda i: abs(tiles[i]["x"] + tiles[i]["w"] / 2 - cx))
            self.select(best)

        def end(self):
            s, self.session = self.session, None
            ungrabbed = False
            try:
                if s is None:
                    return None
                for t in list(s.timers):
                    try:
                        t.stop()
                        t.deleteLater()
                    except RuntimeError:
                        pass
                s.timers.clear()
                self.x.ungrab_keyboard()
                ungrabbed = True
                s.grabbed = False
                if s.snap:
                    self.x.select_input(s.snap["frame"], 0)
                if s.shown:
                    ox, oy = self.panel.origin
                    pw, ph = self.panel.size_l[0] * self.panel.s, self.panel.size_l[1] * self.panel.s
                    try:
                        self.panel.hide()
                        QApplication.sync()
                    finally:
                        self.panel.hover, self.panel.hover_close = -1, False
                        self.last["captures"] = self.thumbs.captures
                        self.last["capture_ms_total"] = round(self.thumbs.spent * 1000, 2)
                        self.last["open_ms"] = round((time.perf_counter() - s.t_show) * 1000)
                        self.thumbs.release()
                    if pw > 0 and ph > 0:
                        self.x.clear_root_area(ox, oy, pw, ph)
                        self.x.sync()
                self.x.flush()
                return s
            finally:
                tv_open = bool(getattr(getattr(self, "tv", None), "is_open", False))
                if not ungrabbed and not tv_open:
                    try:
                        self.x.ungrab_keyboard()
                    except Exception:              # noqa: BLE001
                        pass
                if hasattr(self, "_schedule_grab_watchdog"):
                    self._schedule_grab_watchdog()

        def commit(self, index=None):
            s = self.session
            if s is None:
                self.ensure_ungrabbed(why="commit-no-session")
                return
            try:
                idx = s.sel if index is None else index
                target = s.wins[idx] if (s.wins and 0 <= idx < len(s.wins)) else None
            finally:
                self.end()
            if s.snap:
                if target is not None:
                    self.snap_place(target, s.snap, s.time)
                self.drain_soon()
                return
            if not s.shown:
                self.stats["quick_taps"] += 1
            if target is not None and (target.xid != self.windows.active or target.minimized):
                self.windows.activate(target, s.time)
            self.drain_soon()

        def cancel(self):
            if self.session is not None:
                self.end()
                self.stats["cancelled"] += 1
                self.drain_soon()
            else:
                self.ensure_ungrabbed(force=True, why="cancel-idle")

        def close_tile(self, i):
            s = self.session
            if s and 0 <= i < len(s.wins):
                self.windows.close(s.wins[i], s.time)

        def click_activate(self, i):
            if self.session is not None:
                self.commit(i)

        def click_close(self, i):
            self.close_tile(i)

        def reflow(self):
            """The window list changed while the panel shows: drop closed windows, add new ones."""
            s = self.session
            if s is None:
                return
            sel_xid = s.wins[s.sel].xid if (s.wins and 0 <= s.sel < len(s.wins)) else 0
            old = [w.xid for w in s.wins]
            now = {w.xid: w for w in (self.snap_candidates(s.snap["xid"]) if s.snap
                                      else self.windows.list(self.cfg["this_workspace_only"]))}
            wins = [now[xid] for xid in old if xid in now] + [w for xid, w in now.items() if xid not in old]
            for xid in old:
                if xid not in now:
                    self.thumbs.forget(xid)
            if not wins:
                return self.cancel()
            ids = [w.xid for w in wins]
            s.sel = ids.index(sel_xid) if sel_xid in ids else min(s.sel, len(wins) - 1)
            s.wins = wins
            self.panel.set_tiles(wins, s.sel, s.snap["free"] if s.snap else None)
            s.queue = self._watch_candidates(wins, self.panel.tiles) \
                if self.cfg["live"] and self.thumbs.live else []
            QTimer.singleShot(30, self.panel.pointer_moved)

        # ---- Snap Assist ------------------------------------------------------------------------
        # edge-grab sees xfwm4 snap a window into a half / quarter and sends
        # "snap <window> <area> <work area x y w h>". The free part of the work area then shows the
        # other windows of this workspace (the same tiles, thumbnails and keys as a Ctrl+Alt+Tab
        # panel); the chosen one is put into that part with xfwm4's own tile arithmetic, so the two
        # frames meet to the pixel. Esc, a click on no tile, another active window or the snapped
        # window moving / closing dismisses it with nothing changed.
        @staticmethod
        def tile_rect(area, wa):
            """xfwm4's tile rectangle (frame px) of an area in the work area (its full_w / 2)."""
            ax, ay, aw, ah = wa
            hw, hh = aw // 2, ah // 2
            x = ax if "left" in area else ax + hw
            if area in ("left", "right"):
                return (x, ay, hw, ah)
            return (x, ay if area.startswith("top") else ay + hh, hw, hh)

        def frames_now(self, skip):
            """Frames (x, y, w, h) of the other mapped, not minimized windows of this workspace."""
            out = []
            for w in self.windows.list(True):
                if w.xid == skip or w.minimized or not w.mapped:
                    continue
                a = self.x.attributes(w.frame)
                if a is not None:
                    out.append((a.x, a.y, a.width + 2 * a.border_width, a.height + 2 * a.border_width))
            return out

        def free_area(self, area, wa):
            """Where the picker goes, or None when that part is already taken by snapped windows.
            Half -> the other half. Quarter -> the other half if nothing is snapped there, else the
            quarter above / below it (when that is free)."""
            flip = {"left": "right", "right": "left"}
            frames = self.frames_now(self.snap_pending)

            def taken(rect):
                """Another window is snapped there (exactly the half, or a quarter of it). A loose
                window that merely lies in that part does not count, as in the original."""
                x, y, w, h = rect
                tiles = [rect]
                if h == wa[3]:
                    tiles += [(x, y, w, wa[3] // 2), (x, y + wa[3] // 2, w, wa[3] // 2)]
                return any(abs(fx - tx) <= 2 and abs(fy - ty) <= 2 and abs(fw - tw) <= 2 and abs(fh - th) <= 2
                           for fx, fy, fw, fh in frames for tx, ty, tw, th in tiles)
            if area in flip:
                r = self.tile_rect(flip[area], wa)
                return None if taken(r) else r
            side = "left" if "left" in area else "right"
            other = self.tile_rect(flip[side], wa)
            if not taken(other):
                return other
            vert = ("bottom" if area.startswith("top") else "top") + side
            r = self.tile_rect(vert, wa)
            return None if taken(r) else r

        def snap_candidates(self, skip):
            return [w for w in self.windows.list(True) if w.xid != skip]

        snap_pending = 0

        def snap_request(self, words):
            """The line from edge-grab. Returns a short answer (for the tests and the log)."""
            try:
                xid, area = int(words[0]), words[1]
                wa = tuple(int(v) for v in words[2:6])
                if area not in SNAP_AREAS or len(wa) != 4 or wa[2] <= 0 or wa[3] <= 0:
                    raise ValueError
            except (ValueError, IndexError):
                return {"error": "usage: snap WINDOW AREA X Y W H"}
            if not self.cfg["snap_assist"]:
                return {"shown": False, "why": "off"}
            if self.is_locked():
                return {"shown": False, "why": "locked"}
            if self.session is not None or self.tv.is_open:
                return {"shown": False, "why": "busy"}
            if xid == self.placed[0] and time.monotonic() - self.placed[1] < 2:
                return {"shown": False, "why": "ours"}
            frame = self.x.frame_of(xid)
            if not frame:
                return {"shown": False, "why": "gone"}
            self.snap_pending = xid
            free = self.free_area(area, wa)
            if free is None:
                return {"shown": False, "why": "taken"}
            wins = self.snap_candidates(xid)
            if not wins:
                return {"shown": False, "why": "alone"}
            s = self.session = Session()
            try:
                s.t_press = time.perf_counter()
                s.wins, s.sel, s.sticky = wins, 0, True
                s.snap = {"xid": xid, "frame": frame, "area": area, "free": free, "wa": wa}
                s.grabbed = self.x.grab_keyboard(0, int(self.panel.winId()))
                self.x.select_input(frame, STRUCTURE_NOTIFY_MASK)
                s.t_ready = time.perf_counter()
                self.stats["snap_assist"] += 1
                log("snap assist: %#x %s -> picker at %s, %d windows" % (xid, area, free, len(wins)))
                self.show()
                if self.session is None:
                    return {"shown": False, "why": "cancelled"}
                return {"shown": True, "free": free, "windows": len(wins)}
            except Exception:                      # noqa: BLE001
                import traceback
                log("snap assist error:", traceback.format_exc())
                self.cancel()
                return {"shown": False, "why": "error"}

        def snap_active_changed(self):
            s = self.session
            if s is not None and s.snap and self.windows.active not in (0, s.snap["xid"]):
                self.cancel()                      # the user went on with another window

        def snap_frame_event(self, window, kind):
            s = self.session
            if s is None or not s.snap or window != s.snap["frame"]:
                return
            if kind == CONFIGURE_NOTIFY:
                a = self.x.attributes(window)
                rect = self.tile_rect(s.snap["area"], s.snap["wa"])
                if a is not None and (a.x, a.y, a.width + 2 * a.border_width,
                                      a.height + 2 * a.border_width) == rect:
                    return                         # only a restack / repaint
            self.cancel()

        def click_empty(self):
            if self.session is not None and self.session.snap:
                self.cancel()

        def snap_place(self, win, snap, when):
            """Put a window into the free part: frame exactly there (its own frame extents taken
            off for the client size), restored first if minimized or maximized, then in front."""
            x = self.x
            fx, fy, fw, fh = snap["free"]
            ext = x.longs(win.xid, "_NET_FRAME_EXTENTS") or [0, 0, 0, 0]
            left, right, top, bottom = (list(ext) + [0, 0, 0, 0])[:4]
            self.placed = (win.xid, time.monotonic())
            state = x.longs(win.xid, "_NET_WM_STATE")
            mv, mh = x.atom("_NET_WM_STATE_MAXIMIZED_VERT"), x.atom("_NET_WM_STATE_MAXIMIZED_HORZ")
            if mv in state or mh in state:
                x.root_message("_NET_WM_STATE", win.xid, [0, mv, mh, 2])
            self.windows.activate(win, when)        # also restores a minimized one
            # NorthWest gravity, x y w h set, source 2 (a pager): x / y place the frame
            x.root_message("_NET_MOVERESIZE_WINDOW", win.xid,
                           [1 | (0xF << 8) | (2 << 12), fx, fy, max(1, fw - left - right), max(1, fh - top - bottom)])
            x.flush()
            self.stats["snap_assist_placed"] += 1
            log("snap assist: %#x placed at %s" % (win.xid, snap["free"]))

        def snap_from_taskview(self, win, side):
            """Task View's Snap left / right: the window takes that half with Snap Assist's own
            placement, then Snap Assist offers the other windows for the free half."""
            wa = self.tv.D.workarea() or (0, 0) + self.windows.screen
            self.snap_place(win, {"free": self.tile_rect(side, wa)}, 0)

            def assist():
                if self.session is None and not self.tv.is_open:
                    self.placed = (0, 0.0)             # this one is the user's snap, not Snap Assist's
                    self.snap_request([str(win.xid), side] + [str(v) for v in wa])
                    self.drain_soon()
            QTimer.singleShot(250, assist)

        # ---- while closed ----------------------------------------------------------------------
        def active_changed(self):
            a = self.windows.note_active()
            if a and self.cfg["snapshot_on_focus"] and self.session is None:
                if self._snap is not None:
                    self._snap.stop()
                    self._snap.deleteLater()
                self._snap = self._once(500, self._snapshot)

        def _snapshot(self):
            """The window in front has been there for a moment: keep one small picture of it (what
            its tile shows once it is minimized). Fullscreen windows are left alone."""
            if self._snap is not None:
                self._snap.deleteLater()
                self._snap = None
            if self.session is None and self.windows.active:
                self.windows._screen_size()        # monitors as they are now (a hotplug since)
                w = self.windows.info(self.windows.active)
                if w is not None and w.mapped and not w.fullscreen and not w.bypass:
                    if self.thumbs.snapshot(w, *self.panel.thumb_box()):
                        self.stats["snapshots"] += 1
                        self.stats["last_snapshot_ms"] = round(self.thumbs.last_cost * 1000, 2)
            self.drain_soon()

        # ---- control socket --------------------------------------------------------------------
        def status(self):
            s = self.session
            if s is None and not self.tv.is_open and getattr(self.x, "keyboard_grabbed", False):
                self.ensure_ungrabbed(force=True, why="status-invariant")
            return {"pid": os.getpid(), "display": display_name(), "grab": self.grab_ok,
                    "grab_retry": {"tries": self._retry_n, "next_ms": self._retry_ms if self._retry is not None else 0},
                    "sticky_grab": self.sticky_ok, "open": s is not None, "shown": bool(s and s.shown),
                    "keyboard_grabbed": bool(getattr(self.x, "keyboard_grabbed", False)),
                    "live_thumbnails": bool(self.cfg["live"] and self.thumbs.live), "scale": self.scale,
                    "redirected_now": len(self.thumbs.watched), "cached_pictures": len(self.thumbs.cache),
                    "last": self.last, "stats": self.stats, "x_errors": xmod.X.errors,
                    # always dark by design, the classic look (switcher and Snap Assist picker):
                    # shell notes: theme-mode.md "Always dark", so no theme_wanted
                    "theme": "dark", "theme_note": "always dark (the classic look)",
                    "lockwatch": self.lockwatch.state(),
                    "taskview": self.tv_status()}

        def tv_status(self):
            from nfua_common import theme
            tv = self.tv
            return dict({"grab": self.tv_grab_ok, "open": tv.is_open, "last": tv.last, "stats": tv.stats,
                         "desktops": tv.D.count(), "current_desktop": tv.D.current() + 1},
                        **theme.status_fields("shell", has_light=True))

        def state(self):
            """Test hook: everything about the open panel, tile boxes in root screen px."""
            s = self.session
            out = {"open": s is not None, "shown": bool(s and s.shown), "active": self.windows.active,
                   "mru": self.windows.mru, "watched": sorted(self.thumbs.watched),
                   "cached": sorted(self.thumbs.cache), "font_family": self.panel.font_.family()}
            if s is not None and s.snap:
                out["snap"] = {k: v for k, v in s.snap.items()}
            out["tv"] = self.tv.state()
            if s is not None:
                k = self.scale
                ox, oy = self.panel.origin
                out.update(sel=s.sel, sticky=s.sticky, grabbed=s.grabbed, queue=len(s.queue),
                           wins=[{"xid": w.xid, "title": w.title, "minimized": w.minimized} for w in s.wins])
                if s.shown:
                    out["thumb_h"] = self.panel.thumb_h * k
                    out["panel"] = [ox, oy, self.panel.size_l[0] * k, self.panel.size_l[1] * k]
                    out["visible"] = self.panel.isVisible()
                    out["tiles"] = [{"box": [ox + t["x"] * k, oy + t["y"] * k, t["w"] * k, t["h"] * k],
                                     "row": t["row"],
                                     "close": [ox + c[0] * k, oy + c[1] * k, c[2] * k, c[3] * k]}
                                    for t in self.panel.tiles for c in [self.panel.close_rect(t)]]
                    out["hover"] = [self.panel.hover, self.panel.hover_close]
            return out

        def command(self, line):
            words = line.split(None, 1)
            cmd = words[0] if words else ""
            if cmd == "ping":
                return {"pid": os.getpid()}
            if cmd == "status":                    # the line's old form, kept for its readers
                return dict(self.status(), config=self.cfg)
            if cmd == "quit":
                return {"ok": True}, self.quit     # reply first, then quit
            if cmd == "snap":
                return self.snap_request(words[1].split() if len(words) > 1 else [])
            if cmd == "taskview":
                return self.tv.toggle(0, "command")
            if cmd == "desktop":
                return self.tv.desktop_command(words[1].strip() if len(words) > 1 else "")
            if TEST and cmd == "tvshot" and len(words) > 1 and self.tv.is_open:
                self.tv.view.render_png(words[1])
                return {"ok": True}
            if cmd == "reload":
                self.reload()
                return {"ok": True, "config": self.cfg}
            if TEST and cmd == "state":
                return self.state()
            if TEST and cmd == "shot" and len(words) > 1 and self.session and self.session.shown:
                self.panel.render_png(words[1])
                return {"ok": True}
            return {"error": "unknown command"}

        def reload(self):
            try:
                self.tv.close()
            finally:
                try:
                    if self.session is not None:
                        self.end()
                finally:
                    self.ensure_ungrabbed(force=True, why="reload")
            self.cfg.clear()
            self.cfg.update(load_config())
            self.scale = self.panel.s = desktop_scale(self.cfg)
            self.panel.set_font()
            self.regrab()

        def set_many(self, values):
            """--set while running: the file gets these keys, then the same path as --reload."""
            save_settings(values)
            self.reload()

        def quit(self):
            try:
                self.tv.close()
                self.tv.forget_state()
            finally:
                try:
                    if self.session is not None:
                        self.end()
                finally:
                    self.x.ungrab_keyboard()
                    if getattr(self, "lockwatch", None) is not None:
                        self.lockwatch.close()
                    for code, mods in self.grabs + self.tv_grabs:
                        self.x.ungrab_key(code, mods)
                    self.x.sync()
                    self._app.quit()

    return Session, Switcher


def daemon():
    crash_guard()
    sys.path.insert(0, HERE)
    lock = instance.lock(path=lock_path())         # held for the whole life (freed on a crash too)
    if lock is None:
        log("another copy is running: leaving")
        return 0
    gone = oldnames.retire_runtime(old_runtime_files() + oldnames.old_state_paths())   # once (H-29)
    if gone:
        log("removed stale runtime files of the old name:", " ".join(gone))
    # Qt draws in real screen px (no Qt scaling: hard-pixel text, 1:1 pictures) and is no
    # session-managed client.
    global SESSION_ENV
    SESSION_ENV = dict(os.environ)                 # desktop_scale reads Qt's factor from this
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
    os.environ["QT_QPA_PLATFORM"] = "xcb"
    for var in ("QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "QT_AUTO_SCREEN_SCALE_FACTOR", "SESSION_MANAGER"):
        os.environ.pop(var, None)
    import signal
    import socket

    from PyQt6.QtCore import QSocketNotifier, Qt, QTimer
    from PyQt6.QtWidgets import QApplication

    from nfua_common.qt.instance import QtLineServer

    app = QApplication([sys.argv[0]])
    from nfua_common.qt import crash
    crash.install(app, APP)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP)
    keep = []                                      # timers / notifiers that must stay alive

    def every(ms, fn):
        """Call fn every ms until it returns False. Returns the timer (stop() ends it)."""
        t = QTimer()
        t.setTimerType(Qt.TimerType.PreciseTimer)
        t.setInterval(ms)

        def tick():
            try:
                if fn() is False:
                    t.stop()
            except Exception:                      # noqa: BLE001
                import traceback
                log("timer error:", traceback.format_exc())
                t.stop()
        t.timeout.connect(tick)
        t.start()
        return t

    def once(ms, fn):
        t = QTimer()
        t.setTimerType(Qt.TimerType.PreciseTimer)
        t.setSingleShot(True)
        t.timeout.connect(fn)
        t.start(ms)
        return t

    _Session, Switcher = _daemon_types()
    sw = Switcher(app, every, once)

    def handle(line, _peer):
        try:
            if line == instance.PING:
                return None                        # the library answers PONG
            r = cli.serve_hook(line, KEYS, settings=lambda: dict(sw.cfg),
                               apply=lambda k, v: sw.set_many({k: v}), apply_many=sw.set_many,
                               state=sw.status)
            if r is not None:
                return r
            r = sw.command(line)
            if isinstance(r, tuple):
                return json.dumps(r[0]), r[1]
            return r if isinstance(r, str) else json.dumps(r)
        finally:
            sw.drain_soon()

    srv = QtLineServer(sock_path(), handle, parent=app)
    if not srv.listen():
        log("another copy answers on %s: leaving" % sock_path())
        os._exit(0)
    # SIGTERM / SIGINT: Python runs handlers only when it gets control, so a pipe wakes Qt's loop
    rd, wr = socket.socketpair()
    wr.setblocking(False)
    signal.set_wakeup_fd(wr.fileno())
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: None)
    n2 = QSocketNotifier(rd.fileno(), QSocketNotifier.Type.Read)
    n2.activated.connect(lambda *_: (rd.recv(64), sw.quit()))
    keep.extend([srv, n2, rd, wr])
    log("started pid %d on %s, scale %g, live pictures: %s" % (os.getpid(), display_name(), sw.scale, sw.thumbs.live))
    app.exec()
    srv.close()                                    # removes the socket file
    try:
        os.unlink(starts_path())                   # a clean stop is not a crash
    except OSError:
        pass
    log("stopped")
    os._exit(0)                                    # skip PyQt's teardown (it can crash at exit)


def main():
    oldnames.migrate()                             # once: the settings folder before the rename
    # --status / --get KEY / --set KEY VALUE (nfua_common.cli): JSON, exit 0 also when not running
    rc = cli.run_hooks(sys.argv[1:], APP, KEYS, live_sock(), load_config, strict=True,
                       write=lambda k, v: save_settings({k: v}), write_many=save_settings)
    if rc is not None:
        return rc
    arg = sys.argv[1] if len(sys.argv) > 1 else "--help"
    if arg == "--daemon":
        return daemon()
    if arg == "--start":
        return start()
    if arg == "--quit":
        print("stopped" if quit_daemon() else "was not running")
        return 0
    if arg == "--restart":
        return restart_daemon()
    if arg == "--taskview":
        r = ask("taskview")
        if r is None:
            print("nfua-alttab: not running", file=sys.stderr)
        return 0 if r else 1
    if arg == "--desktop":
        r = ask("desktop " + (sys.argv[2] if len(sys.argv) > 2 else ""))
        print(json.dumps(r) if r else "not running")
        return 0 if r and r.get("ok") else 1
    if arg == "--reload":
        r = ask("reload")
        print(json.dumps(r, indent=2) if r else "not running")
        return 0 if r else 1
    print(__doc__.strip())
    return 0 if arg in ("--help", "-h") else 2


if __name__ == "__main__":
    sys.exit(main())
