"""The resident Ctrl+Alt+Del window (started at login, shown on SHOW).

Threads:
  UI (Qt)      paints the pre-built override-redirect page, answers the socket, runs the model
  input        own X connection (cadx): raw XI2 keys / buttons / motion, our grabs (retried,
               settled), pongs, the active-window history, keep-on-top; blocked in poll() while
               hidden (only root property changes wake it)
  workers      the ping round (own connection), End / Force / Kill game (own connection),
               commands (actions.py); the UI never waits for one
"""
import collections
import json
import os
import queue
import stat
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication

from nfua_cad import wire
from nfua_common import cli, config, instance, lockwatch, qt, scale, theme
from nfua_common.qt import leave, widgets
from nfua_common.qt.instance import QtLineServer

from nfua_cad import actions, cadx, hang, model as modelmod, procs
from nfua_cad.page import Banner, Page
from nfua_cad import env as cadenv  # noqa: E402

APP = wire.APP
XC_CROSSHAIR = 34


_LOGIND_CACHE_TTL = 0.15
_SESSION_CACHE_TTL = 5.0
_logind_lock = threading.Lock()
_logind_cache = {"locked": False, "ts": 0.0, "inflight": False}
_session_cache = {"key": None, "path": None, "ts": 0.0}
_warned_logind = False


def _in_test_harness():
    return bool(cadenv("TEST") == "1" or os.environ.get("NFUA_HARNESS") or os.environ.get("NFUA_HIDDEN_DISPLAY"))


def _encode_session_id(sid):
    enc = "".join(c if c.isalnum() and c.isascii() and not (i == 0 and c.isdigit())
                  else "_%02x" % ord(c) for i, c in enumerate(sid))
    return "/org/freedesktop/login1/session/" + enc


def _run_dbus_cmd(busctl_argv, gdbus_argv, timeout=0.15):
    """Run busctl, falling back to gdbus on any error or timeout. Returns stdout or None."""
    for argv in (busctl_argv, gdbus_argv):
        try:
            r = subprocess.run(
                argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
            )
            if r.returncode == 0:
                return r.stdout
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _resolve_session_object_path():
    sid = os.environ.get("XDG_SESSION_ID")
    if sid:
        return _encode_session_id(sid)
    disp = os.environ.get("DISPLAY", "").split(".")[0]
    harness = _in_test_harness()
    key = (disp, harness, os.getuid())
    now = time.monotonic()
    if _session_cache["key"] == key and (now - _session_cache["ts"]) < _SESSION_CACHE_TTL:
        return _session_cache["path"]

    uid = os.getuid()
    resolved = None
    out = _run_dbus_cmd(
        ["busctl", "--json=short", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
         "org.freedesktop.login1.Manager", "ListSessions"],
        ["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
         "--object-path", "/org/freedesktop/login1",
         "--method", "org.freedesktop.login1.Manager.ListSessions"],
    )
    if out and disp:
        candidates = []
        try:
            data = json.loads(out)
            rows = (data.get("data") or [[]])[0]
            candidates = [row[4] for row in rows if len(row) >= 5 and row[1] == uid and isinstance(row[4], str)]
        except ValueError:
            import re
            for m in re.finditer(r"\('([^']+)',\s*uint32\s+(\d+),\s*'[^']*',\s*'[^']*',\s*(?:objectpath\s+)?'([^']+)'\)", out):
                if int(m.group(2)) == uid:
                    candidates.append(m.group(3))
        fallback_x11 = None
        for obj in candidates:
            dout = _run_dbus_cmd(
                ["busctl", "get-property", "org.freedesktop.login1", obj,
                 "org.freedesktop.login1.Session", "Display"],
                ["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                 "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
                 "org.freedesktop.login1.Session", "Display"],
            )
            if not dout:
                continue
            if ('"%s"' % disp) in dout or ("'%s'" % disp) in dout:
                tout = _run_dbus_cmd(
                    ["busctl", "get-property", "org.freedesktop.login1", obj,
                     "org.freedesktop.login1.Session", "Type"],
                    ["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                     "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
                     "org.freedesktop.login1.Session", "Type"],
                )
                if tout and "x11" in tout.lower():
                    resolved = obj
                    break
                if fallback_x11 is None:
                    fallback_x11 = obj
        if resolved is None:
            resolved = fallback_x11

    if resolved is None:
        if harness:
            resolved = None
        else:
            uout = _run_dbus_cmd(
                ["busctl", "get-property", "org.freedesktop.login1", "/org/freedesktop/login1/user/self",
                 "org.freedesktop.login1.User", "Display"],
                ["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                 "--object-path", "/org/freedesktop/login1/user/self",
                 "--method", "org.freedesktop.DBus.Properties.Get",
                 "org.freedesktop.login1.User", "Display"],
            )
            if uout and "/org/freedesktop/login1/session/" in uout:
                import re
                m = re.search(r"(/org/freedesktop/login1/session/[A-Za-z0-9_]+)", uout)
                if m:
                    resolved = m.group(1)
            if resolved is None:
                resolved = "/org/freedesktop/login1/session/auto"

    _session_cache.update(key=key, path=resolved, ts=now)
    return resolved


def _dir_has_live_marker(rdir, uid):
    """True if UID-owned directory `rdir` contains a live UID-owned 'locked-<pid>' marker."""
    try:
        st_dir = os.lstat(rdir)
    except OSError:
        return False
    if not stat.S_ISDIR(st_dir.st_mode) or st_dir.st_uid != uid:
        return False
    try:
        entries = os.listdir(rdir)
    except OSError:
        return False
    for name in entries:
        if not name.startswith("locked-"):
            continue
        try:
            pid = int(name[7:])
            if pid <= 0:
                continue
            mst = os.lstat(os.path.join(rdir, name))
            if not stat.S_ISREG(mst.st_mode) or mst.st_uid != uid:
                continue
            pst = os.stat("/proc/%d" % pid)
            if pst.st_uid != uid:
                continue
            with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
                st = f.read().rsplit(")", 1)[1].split()[0]
            if st not in ("Z", "X"):
                return True
        except (ValueError, IndexError, OSError):
            continue
    return False


def _lockscreen_marker_up():
    """True if nfua-lockscreen's live 'locked-<pid>' marker exists for a running process."""
    uid = os.getuid()
    candidates = []
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        candidates.append(os.path.join(xdg, "nfua", "lockscreen"))
    candidates.append("/tmp/nfua-lockscreen-%d" % uid)
    return any(_dir_has_live_marker(d, uid) for d in candidates)


def _query_logind_locked(in_harness=None):
    """Query logind Session.LockedHint (busctl with gdbus fallback on any error/timeout).
    Fails open (False) when logind lock state is unknown (callers check the live lockscreen
    marker separately so emergency Ctrl+Alt+Del rescue remains available under pressure)."""
    _ = in_harness
    obj = _resolve_session_object_path()
    if obj is None:
        return False
    out = _run_dbus_cmd(
        ["busctl", "get-property", "org.freedesktop.login1", obj,
         "org.freedesktop.login1.Session", "LockedHint"],
        ["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
         "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
         "org.freedesktop.login1.Session", "LockedHint"],
    )
    if out is not None:
        low = out.strip().lower()
        toks = low.split()
        if toks[-1:] == ["true"] or "true" in low:
            return True
        if toks[-1:] == ["false"] or "false" in low:
            return False
    global _warned_logind
    if not _warned_logind:
        _warned_logind = True
        print("nfua-cad: warning: logind LockedHint unavailable; failing open without lockscreen marker", file=sys.stderr)
    return False


def _refresh_logind_locked():
    try:
        val = _query_logind_locked()
    except Exception:
        val = False
    with _logind_lock:
        _logind_cache["locked"] = bool(val)
        _logind_cache["ts"] = time.monotonic()
        _logind_cache["inflight"] = False
    return val


def _schedule_logind_refresh():
    now = time.monotonic()
    with _logind_lock:
        if _logind_cache["inflight"] or (now - _logind_cache["ts"]) < _LOGIND_CACHE_TTL:
            return
        _logind_cache["inflight"] = True
    threading.Thread(target=_refresh_logind_locked, name="nfua-cad-lockcheck", daemon=True).start()


def is_session_locked(refresh=False):
    """True when the session is locked ($NFUA_CAD_LOCKED, lockscreen marker, or logind LockedHint).
    By default reads the cached logind LockedHint and schedules an async refresh if stale so UI/motion
    paths never block on D-Bus; pass refresh=True on Show to query synchronously."""
    override = cadenv("LOCKED")
    if override is not None:
        val = override.strip().lower()
        if val in ("1", "true"):
            return True
        if val in ("0", "false"):
            return False
    if _lockscreen_marker_up():
        return True
    if refresh:
        return _refresh_logind_locked()
    with _logind_lock:
        locked = _logind_cache["locked"]
        stale = (time.monotonic() - _logind_cache["ts"]) >= _LOGIND_CACHE_TTL
    if stale:
        _schedule_logind_refresh()
    return locked


class Bridge(QObject):
    event = pyqtSignal(int, list)        # input thread -> UI
    mode = pyqtSignal(bool, bool, bool)  # raw_kbd, raw_ptr, settling
    rows = pyqtSignal(object)            # probe -> UI (candidates)
    done = pyqtSignal(object, object)    # worker -> UI (callable, argument)
    locked = pyqtSignal()                # input thread -> UI (hide on lock)
    lock_signal = pyqtSignal(str)        # lockwatch background thread -> UI (proactive drop + hide)


class Input(threading.Thread):
    """The input thread. Commands come through `send()` (a queue + a wake pipe)."""

    def __init__(self, bridge, pongs, settle_ms, is_locked=is_session_locked):
        super().__init__(name="nfua-cad-input", daemon=True)
        self.x = cadx.X()
        self.bridge, self.pongs = bridge, pongs
        self.settle_ms = settle_ms
        self.is_locked = is_locked
        self.q = queue.Queue()
        self.rfd, self.wfd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.x.set_wake(self.rfd)
        self.history = collections.deque(maxlen=8)          # last active windows, newest first
        self.hlock = threading.Lock()
        self.selected = threading.Event()                   # raw + pongs selected (shown)
        self.win = 0
        self.shown = False
        self.pick = 0                                       # banner window while picking
        self.kbd = self.ptr = False                         # our grabs held
        self.raw_kbd = self.raw_ptr = False
        self.settling = True
        self.shown_at = 0.0
        self.keys_up_at = None
        self.stop = False
        self.core_keys = 0
        self.raised = 0
        self.grab_tries = 0
        self.x.select(False)
        a = self.x.active()
        if a:
            self.history.appendleft(a)

    def send(self, *cmd):
        self.q.put(cmd)
        try:
            os.write(self.wfd, b"x")
        except OSError:
            pass

    def active_history(self):
        with self.hlock:
            return list(self.history)

    # ---- grabs
    def _drop_on_lock(self):
        self._ungrab()
        was_shown = self.shown or bool(self.pick)
        self.shown, self.pick = False, 0
        self.selected.clear()
        if was_shown:
            self.x.select(False)
            self.bridge.locked.emit()

    def _try_grabs(self):
        if self.is_locked and self.is_locked():
            self._drop_on_lock()
            return
        now = time.monotonic()
        target = self.pick or self.win
        want_k = not self.kbd
        want_p = not self.ptr
        if not (want_k or want_p) or not target:
            return
        cursor = self.cross if self.pick else 0
        k, p = self.x.grab(target, kbd=want_k, ptr=want_p, cursor=cursor)
        self.grab_tries += 1
        if want_k and k == 0:
            self.kbd = True
        if want_p and p == 0:
            self.ptr = True
        down = self.x.keys_down()
        if down:
            self.keys_up_at = None
        elif self.keys_up_at is None:
            self.keys_up_at = now
        settled = (self.keys_up_at is not None and (now - self.keys_up_at) * 1000 >= self.settle_ms) or \
                  (now - self.shown_at) >= 1.0
        rk = not self.kbd and settled
        rp = not self.ptr and settled
        settling = not settled and not (self.kbd and self.ptr)
        if (rk, rp, settling) != (self.raw_kbd, self.raw_ptr, self.settling):
            self.raw_kbd, self.raw_ptr, self.settling = rk, rp, settling
            self.bridge.mode.emit(rk, rp, settling)

    def _ungrab(self):
        if self.kbd or self.ptr:
            self.x.ungrab(self.kbd, self.ptr)
        self.kbd = self.ptr = False

    def _command(self, cmd):
        what = cmd[0]
        if what == "show":
            if self.is_locked and self.is_locked():
                self._drop_on_lock()
                return
            self.win, self.shown, self.pick = cmd[1], True, 0
            self.shown_at = time.monotonic()
            self.keys_up_at = None
            self.raw_kbd = self.raw_ptr = False
            self.settling = True
            self.x.select(True)
            self.selected.set()
            self._try_grabs()
        elif what == "hide":
            self._ungrab()
            self.shown, self.pick = False, 0
            self.selected.clear()
            self.x.select(False)
        elif what == "pick":
            self._ungrab()
            if self.is_locked and self.is_locked():
                self._drop_on_lock()
                return
            self.pick = cmd[1]
            self.shown_at = time.monotonic() - 1.0          # no settling: the chord is long released
            self._try_grabs()
        elif what == "unpick":
            self._ungrab()
            if self.is_locked and self.is_locked():
                self._drop_on_lock()
                return
            self.pick = 0
            self._try_grabs()
        elif what == "regrab":
            if self.is_locked and self.is_locked():
                self._drop_on_lock()
                return
            self._try_grabs()
        elif what == "lock":
            self._drop_on_lock()
        elif what == "quit":
            self.stop = True

    def run(self):
        self.cross = self.x.cursor(XC_CROSSHAIR)
        last_tick = 0.0
        while not self.stop:
            if not self.shown:
                timeout = -1
            elif not (self.kbd and self.ptr):
                timeout = 40
            else:
                timeout = 250
            k, out = self.x.next(timeout)
            if k == cadx.EV_LOST:
                self.bridge.event.emit(cadx.EV_LOST, [])
                return
            if k == cadx.EV_WAKE:
                try:
                    os.read(self.rfd, 4096)
                except OSError:
                    pass
                while True:
                    try:
                        self._command(self.q.get_nowait())
                    except queue.Empty:
                        break
            elif k == cadx.EV_PONG:
                self.pongs.add(out[0], out[1])
            elif k == cadx.EV_ACTIVE:
                if out[0]:
                    with self.hlock:
                        if out[0] in self.history:
                            self.history.remove(out[0])
                        if out[0] not in (self.win, self.pick):
                            self.history.appendleft(out[0])
            elif k == cadx.EV_CORE_KEY:
                self.core_keys += 1
            elif k != cadx.EV_NONE and self.shown:
                self.bridge.event.emit(k, out)
            if self.shown:
                if self.is_locked and self.is_locked():
                    self._drop_on_lock()
                    continue
                now = time.monotonic()
                if not (self.kbd and self.ptr):
                    self._try_grabs()
                if self.shown and now - last_tick >= 0.25:
                    last_tick = now
                    top = self.x.top()
                    want = self.pick or self.win
                    if want and top and top != want:
                        self.x.raise_(want)
                        self.raised += 1


class Cad(QObject):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.s = wire.settings()
        scr = app.primaryScreen()
        virt = scr.virtualGeometry()
        geo = scr.geometry()
        self.sc = float(cadenv("SCALE") or 0) or scale.app_scale(APP) or 1.0
        self.model = modelmod.Model(virt.width(), virt.height(), self.sc,
                                    (geo.x() - virt.x(), geo.y() - virt.y(), geo.width(), geo.height()))
        self.page = Page(self.model)
        self.page.setGeometry(virt)
        self.page.footer = self.s["show_footer_limits"]
        self.banner = Banner(self.model)
        self.page.winId()                                  # native window now: SHOW only maps it
        self.banner.place()
        self.banner.winId()
        self.page.grab()                                   # warm fonts / paths once (no mapping)
        self.bridge = Bridge()
        self.pongs = hang.Pongs()
        self.lockwatch = None
        self.input = Input(self.bridge, self.pongs, self.s["grab_settle_ms"], is_locked=self._is_locked)
        self.ui_x = cadx.X()
        self.probe_x = cadx.X()
        self.act_x = cadx.X()
        self.act_lock = threading.Lock()
        self.probe_lock = threading.Lock()
        self.bridge.event.connect(self.on_event)
        self.bridge.mode.connect(self.on_mode)
        self.bridge.rows.connect(self.on_cands)
        self.bridge.done.connect(lambda fn, arg: fn(arg))
        self.bridge.locked.connect(self.hide)
        self.bridge.lock_signal.connect(self._on_lock_signal, Qt.ConnectionType.QueuedConnection)
        self.lockwatch = lockwatch.LockWatch(on_lock=self._emit_lock_signal)
        if app is not None:
            app.aboutToQuit.connect(self.close)
        self._lock_timer = QTimer(self)
        self._lock_timer.setInterval(150)
        self._lock_timer.timeout.connect(self._check_lock_timer)
        self.shown = False
        self.picking = False
        self.cands = []
        self.keylog = []
        self.generation = 0
        self.stats = {"shows": 0, "already": 0, "late": 0, "blocked_locked": 0, "sources": {},
                      "show_ms": [], "end_to_end_ms": [], "actions": 0, "kills": 0, "raw_shows": 0,
                      "last_action": "", "last_error": ""}
        self.apply_theme()
        self.input.start()

    # ---------------------------------------------------------------- look
    def mode_now(self):
        t = self.s["theme"]
        return t if t in ("dark", "light") else theme.mode("shell")

    def apply_theme(self):
        mode = self.mode_now()
        accent = theme.named(mode).get("accent", "#0078d7")
        self.page.set_mode(mode, accent)
        from nfua_cad.page import look
        self.banner.c = look(mode, accent)
        self.banner.update()

    def _is_locked(self, refresh=False):
        override = cadenv("LOCKED")
        if override is not None:
            val = override.strip().lower()
            if val in ("1", "true"):
                return True
            if val in ("0", "false"):
                return False
        if _lockscreen_marker_up():
            return True
        lw = self.__dict__.get("lockwatch")
        if lw is not None:
            return lw.is_locked()
        return is_session_locked(refresh=refresh)

    def _emit_lock_signal(self, reason=""):
        inp = self.__dict__.get("input")
        if inp is not None:
            inp.send("lock")
        self.bridge.lock_signal.emit(str(reason or ""))

    def _on_lock_signal(self, _reason=""):
        inp = self.__dict__.get("input")
        if inp is not None:
            inp.send("lock")
        self.hide()

    def _check_lock_timer(self):
        if (self.shown or self.picking) and self._is_locked():
            self.hide()

    # ---------------------------------------------------------------- show / hide
    def show(self, source="cli", mono=None, wait=None):
        """Returns the reply text, or an instance.Later answered after the paint."""
        self.stats["sources"][source] = self.stats["sources"].get(source, 0) + 1
        if self._is_locked():
            self.stats["blocked_locked"] += 1
            return "REFUSED locked"
        if self.shown or self.picking:
            self.stats["already"] += 1
            return "OK already %s" % self.mode_word()
        t_recv = time.monotonic()
        deadline = (mono + wait - 10) / 1000.0 if mono is not None and wait else None
        if deadline is not None and t_recv > deadline:
            self.stats["late"] += 1
            return "LATE"
        self.generation += 1
        gen = self.generation
        self.model.reset()
        self.model.status = ""
        self.page.pointer = None
        self.shown = True
        later = instance.Later(limit=3.0, fallback="ERR not painted in 3 s")

        def painted():
            if gen != self.generation:
                return
            if self._is_locked():
                self.stats["blocked_locked"] += 1
                self.hide()
                later.reply("REFUSED locked")
                return
            self.ui_x.sync()
            now = time.monotonic()
            if deadline is not None and now > deadline:
                self.stats["late"] += 1
                self.hide()
                later.reply("LATE")
                return
            ms = (now - t_recv) * 1000
            self.stats["shows"] += 1
            self.stats["show_ms"] = (self.stats["show_ms"] + [round(ms, 1)])[-20:]
            if mono is not None:
                self.stats["end_to_end_ms"] = (self.stats["end_to_end_ms"] + [round(now * 1000 - mono, 1)])[-20:]
            later.reply("OK shown %.1f %s" % (ms, self.mode_word()))
        self.page.paint_hooks.append(painted)
        self.page.show()
        self.page.raise_()
        self.input.send("show", int(self.page.winId()))
        self.start_probe(gen)
        t = self.__dict__.get("_lock_timer")
        if t is not None:
            t.start()
        return later

    def mode_word(self):
        if self.model.raw:
            return "raw"
        return "settling" if self.model.settling else "grab"

    def hide(self):
        t = self.__dict__.get("_lock_timer")
        if t is not None:
            t.stop()
        self.generation += 1
        self.shown = False
        self.picking = False
        self.page.hide()
        self.banner.hide()
        self.input.send("hide")
        self.model.reset()
        self.cands = []

    def close(self):
        self.hide()
        lw = self.__dict__.get("lockwatch")
        if lw is not None:
            lw.close()
        inp = self.__dict__.get("input")
        if inp is not None:
            inp.send("quit")

    # ---------------------------------------------------------------- probe
    def start_probe(self, gen):
        """Ping rounds every second while this showing lasts (hang.Monitor: Not responding only
        after `not_responding_s` without an answer)."""
        mon = self.model.mon
        own = (int(self.page.winId()), int(self.banner.winId()))
        ping_ms, hung_after = self.s["ping_ms"], float(self.s["not_responding_s"])

        def job():
            if not self.input.selected.wait(1.0):
                return
            with self.probe_lock:
                m = hang.Monitor(self.probe_x, self.pongs, mon, own, ping_ms, hung_after)
                while gen == self.generation and self.shown:
                    t0 = time.monotonic()
                    try:
                        cands = m.round(raw=True)
                    except Exception as e:                # noqa: BLE001
                        self.stats["last_error"] = "probe: %s" % e
                        cands = []
                    if gen != self.generation:
                        break
                    self.stats["ping_rounds"] = self.stats.get("ping_rounds", 0) + 1
                    self.bridge.rows.emit((gen, cands))
                    rest = 1.0 - (time.monotonic() - t0)
                    end = time.monotonic() + max(0.0, rest)
                    while time.monotonic() < end and gen == self.generation and self.shown:
                        time.sleep(0.05)
        threading.Thread(target=job, name="nfua-cad-probe", daemon=True).start()

    def on_cands(self, arg):
        gen, cands = arg
        if gen != self.generation or not self.shown:
            return
        self.cands = cands
        self.rebuild_rows()

    def rebuild_rows(self):
        hist = self.input.active_history()
        rows = hang.build_rows(self.cands, hist, self.model.raw, mon=self.model.mon)
        self.model.checking_n = sum(1 for c in self.cands if c.get("checking"))
        # keep states of rows already shown (Closing…)
        old = {hang.row_key(r): r for r in self.model.rows}
        for r in rows:
            rk = hang.row_key(r)
            if rk in old:
                r["state"] = old[rk].get("state", "")
        self.model.set_rows(rows)
        self.page.update()

    def on_mode(self, rk, rp, settling):
        if not self.shown:
            return
        was_raw = self.model.raw
        self.model.raw_kbd, self.model.raw_ptr, self.model.settling = rk, rp, settling
        if self.model.raw and not was_raw:
            self.stats["raw_shows"] += 1
        if self.model.raw != was_raw and not self.model.checking:
            self.rebuild_rows()
        elif self.model.raw and not was_raw and self.model.auto:
            self.model.default_focus()
        self.page.update()

    # ---------------------------------------------------------------- input from the thread
    def on_event(self, k, out):
        if k == cadx.EV_LOST:
            self.app.quit()
            return
        if self._is_locked():
            self.hide()
            return
        m = self.model
        if self.picking:
            if k == cadx.EV_KEY_DOWN and out[2] == modelmod.XK["Escape"]:
                self.end_pick(None)
            elif k == cadx.EV_BTN_DOWN and out[0] == 1:
                self.end_pick((out[2], out[3]))
            return
        if k in (cadx.EV_KEY_DOWN, cadx.EV_KEY_UP):
            before = m.focus
            act = m.key(out[2], down=k == cadx.EV_KEY_DOWN)
            if k == cadx.EV_KEY_DOWN:
                self.keylog = (self.keylog + [[hex(out[2]), before, m.focus, act]])[-12:]
            self.page.update()
            if act:
                self.do(act)
        elif k == cadx.EV_BTN_DOWN and out[0] in (4, 5) and m.page == "main":
            pr = m.panel_rect()                              # the wheel scrolls the program list
            if pr and pr[0] <= out[2] < pr[0] + pr[2] and pr[1] <= out[3] < pr[1] + pr[3] and \
                    m.scroll(-1 if out[0] == 4 else 1):
                m.hover = None
                self.page.update()
        elif k == cadx.EV_BTN_DOWN and out[0] == 1:
            m.press(out[2], out[3])
            self.page.update()
        elif k == cadx.EV_BTN_UP and out[0] == 1:
            act = m.release(out[2], out[3])
            self.page.update()
            if act:
                self.do(act)
        elif k == cadx.EV_MOTION:
            changed = m.motion(out[1], out[2])
            if m.raw_ptr:
                self.page.pointer = (out[1], out[2])
                changed = True
            if changed:
                self.page.update()

    # ---------------------------------------------------------------- actions
    def run_cmd(self, name, hide=True, timeout=None, on_exit=None, unit=None):
        argv = actions.table(wire.commands()).get(name)
        self.stats["actions"] += 1
        self.stats["last_action"] = name
        if hide:
            self.hide()
        ok, detail = actions.start(name, argv, on_exit=on_exit, timeout=timeout, unit=unit)
        if not ok:
            self.stats["last_error"] = "%s: %s" % (name, detail)
        return ok, detail

    def later(self, fn):
        """A function a worker calls with one argument; it runs on the UI thread."""
        return lambda arg: self.bridge.done.emit(fn, arg)

    def say(self, text):
        self.model.status = text
        self.page.update()

    def do(self, act):
        m = self.model
        if act in ("cancel", "pick:cancel"):
            self.hide()
        elif act in ("lock", "switch", "password", "taskmgr", "power:shutdown", "power:restart"):
            self.run_cmd(act)
        elif act == "power:dialog":
            def after(code):
                if code != 0:
                    r = self.show("fallback")
                    if isinstance(r, str) and not r.startswith("OK"):
                        return
                    QTimer.singleShot(50, lambda: self._power_fallback())
            self.run_cmd(act, timeout=2.0, on_exit=lambda code, _d: self.later(after)(code))
        elif act == "signout":
            gen = self.generation
            self.say("Signing out…")

            def after(code):
                if gen != self.generation:
                    return
                if code == 0:
                    self.hide()
                else:
                    self.say("The session didn't answer the sign-out request. Nothing was forced.")
            ok, detail = self.run_cmd("signout", hide=False, timeout=3.0,
                                      on_exit=lambda code, _d: self.later(after)(code))
            if not ok:
                self.say("Sign out could not start: %s" % detail)
        elif act == "troubleshoot":
            m.page, m.power_open = "troubleshoot", False
            m.default_focus()
            m.status = ""
        elif act == "back":
            m.page = "main"
            m.focus_to("troubleshoot", m.focus_visible)
            m.status = ""
        elif act == "power":
            m.power_open = not m.power_open
            if m.power_open:
                m.focus_to(modelmod.POWER_ROWS[0][0])
        elif act.startswith("ts:"):
            gen = self.generation
            self.say(actions.DONE_TEXT.get(act, ""))

            def after(arg):
                code, detail = arg
                if gen != self.generation:
                    return
                what = actions.DONE_TEXT.get(act, act).rstrip("…")
                self.say(("%s: done." % what) if code == 0 else
                         ("%s: no answer yet (still running)." % what) if code is None else
                         ("%s: failed (%s)." % (what, detail or "exit %s" % code)))
            ok, detail = self.run_cmd(act, hide=False, timeout=15.0, unit="nfua-cad-xfwm4" if act == "ts:wm" else None,
                                      on_exit=lambda code, d: self.later(after)((code, d)))
            if not ok:
                self.say("Could not start: %s" % detail)
        elif act == "pick":
            self.start_pick()
        elif act.startswith(("end:", "force:", "game:")):
            verb, _, i = act.partition(":")
            i = int(i)
            if i < len(m.rows):
                self.row_action(verb, m.rows[i])
        elif act.startswith("confirm:"):
            self.confirm_action(act.split(":", 1)[1])
        self.page.update()

    def _power_fallback(self):
        if not self.shown or self._is_locked():
            return
        self.model.power_open = True
        self.model.focus_to(modelmod.POWER_ROWS[0][0])
        self.say("The taskbar didn't answer. Use Shut down or Restart here.")

    # ---------------------------------------------------------------- ending programs
    def row_action(self, verb, row, confirmed=False):
        if row.get("protection") == "critical":
            self.say("%s is part of the system and can't be ended here." % row.get("app"))
            return
        if verb == "game" and not confirmed:
            self.ask_confirm(row, "game")
            return
        if row.get("protection") == "session" and not confirmed:
            self.ask_confirm(row, "session")
            return
        if procs.automation_blocked():
            self.say("Refused in %s: no process was signalled." % procs.automation.label())
            return
        if verb == "end":
            self.end_task(row)
        elif verb == "force":
            self.force_kill(row)
        elif verb == "game":
            self.kill_game(row)

    def ask_confirm(self, row, why):
        lines = []
        primary = "confirm:force"
        if why == "game":
            names, kept = [], []
            for p in row.get("group", []):
                d = procs.describe(p)
                (kept if procs.protection(p) == "critical" else names).append(d["comm"] or str(p))
            lines.append("Kill game ends %d %s: %s" % (len(names), "process" if len(names) == 1 else "processes",
                                                       ", ".join(names[:8]) + (", …" if len(names) > 8 else "")))
            if kept:
                lines.append("Not ended (protected): %s" % ", ".join(kept[:6]))
            if row.get("window_hidden"):
                lines.append("Window hidden: the game is still running in the background.")
            lines.append("The game launcher itself keeps running.")
            primary = "confirm:game"
        elif why == "session":
            lines.append("%s is part of the session. Ending it may make the session unstable." % row.get("app"))
            lines.append("It is usually started again by the session.")
            primary = "confirm:end"
        else:
            lines.append(row_line(row))
            if row.get("protection") == "session":
                lines.append("Part of the session: ending it may make the session unstable.")
        self.model.confirm = {"row": row, "why": why, "title": "End %s?" % (row.get("title") or row.get("app")),
                              "lines": lines, "group": bool(row.get("group")), "primary": primary,
                              "no_end": False}
        self.model.page = "confirm"
        self.model.focus_to(primary)
        self.page.update()

    def confirm_action(self, what):
        cf = self.model.confirm or {}
        row = cf.get("row")
        self.model.page, self.model.confirm = "main", None
        self.model.default_focus()
        if what == "cancel" or row is None:
            return
        if row.get("protection") == "critical":
            self.say("That window belongs to a part of the system and can't be ended here.")
            return
        if procs.automation_blocked():
            self.say("Refused in %s: no process was signalled." % procs.automation.label())
            return
        if row not in self.model.rows:
            row["culprit"] = True
            self.model.rows.insert(0, row)
            for r in self.model.rows[1:]:
                r["culprit"] = False
            self.model.checking = False
        {"end": self.end_task, "force": self.force_kill, "game": self.kill_game}[what](row)

    def _set_state(self, row, text):
        row["state"] = text
        self.page.update()

    def _row_gone(self, row):
        rk = hang.row_key(row)
        self.cands = [c for c in self.cands if hang.row_key(c) != rk]
        if row in self.model.rows:
            self.model.rows.remove(row)
            for i, r in enumerate(self.model.rows):
                r["culprit"] = i == 0
            self.model.default_focus()
        self.input.send("regrab")
        self.page.update()

    def window_alive(self, win):
        if not win:
            return False
        with self.act_lock:
            g = self.act_x.geometry(win)
        return bool(g)

    def kill_hard(self, win, pid, owner=0, pid_start=None, owner_start=None):
        """SIGKILL the program and the window's X owner (when it is another, endable process),
        drop the X client (when `win` > 0), then end the Wine helpers of its prefix that nothing
        else uses. Verifies PID start times and respects nfua_common.automation. Runs in a worker.
        True when the program is gone."""
        if procs.automation_blocked():
            return False
        targets = [p for p in dict.fromkeys((pid, owner)) if p and procs.protection(p) is None]
        targets = targets or ([pid] if pid else [])
        starts = {}
        if pid and pid_start is not None:
            starts[pid] = pid_start
        if owner and owner_start is not None:
            starts[owner] = owner_start
        for p in targets:
            if p not in starts:
                starts[p] = procs.pid_start(p)
        helpers = procs.wine_helpers(pid, targets) if (pid and procs.same_process(pid, starts.get(pid))) else []
        helper_starts = procs.snapshot_identities(helpers) if helpers else {}
        for p in targets:
            procs.send(p, procs.SIGKILL, expected_start=starts.get(p))
        if win:
            with self.act_lock:
                self.act_x.kill_client(win)
        gone = procs.wait_gone(targets, 2.0, starts=starts) if targets else True
        if gone and pid and helpers:
            helpers = [p for p in helpers if p in procs.wine_helpers(pid, targets)
                       or not procs.same_process(pid, starts.get(pid))]
            for p in helpers:
                procs.send(p, procs.SIGKILL, expected_start=helper_starts.get(p))
            procs.wait_gone(helpers, 1.0, starts=helper_starts)
        self.stats["last_kill"] = {"pid": pid, "owner": owner, "helpers": helpers, "gone": gone}
        return gone

    def end_task(self, row):
        if procs.automation_blocked():
            self.say("Refused in %s: no process was signalled." % procs.automation.label())
            return
        self._set_state(row, "Closing…")
        wait = self.s["end_wait_ms"] / 1000.0
        win, pid, owner = row["win"], row.get("pid") or 0, row.get("owner") or 0
        pid_start = row.get("pid_start")
        owner_start = row.get("owner_start")
        hung = row.get("kind") in ("hung", "slow")

        def job():
            if procs.automation_blocked():
                return "refused"
            if hung and pid:
                # a program that doesn't answer gets a short grace, then it is ended for sure
                procs.send(pid, procs.SIGTERM, expected_start=pid_start)
                procs.wait_gone([pid], min(wait, 1.5), starts={pid: pid_start} if pid_start is not None else None)
                return "ended" if self.kill_hard(win, pid, owner, pid_start, owner_start) else "still running"
            if not hung and win:
                with self.act_lock:
                    sent = self.act_x.close_window(win)
                if sent:
                    end = time.monotonic() + wait
                    while time.monotonic() < end and self.window_alive(win):
                        time.sleep(0.05)
                    if not self.window_alive(win):
                        return "closed"
            if pid and procs.send(pid, procs.SIGTERM, expected_start=pid_start):
                if procs.wait_gone([pid], wait, starts={pid: pid_start} if pid_start is not None else None):
                    return "ended"
            return "still running"

        def after(result):
            if result == "refused":
                self._set_state(row, "")
                self.say("Refused in %s: no process was signalled." % procs.automation.label())
                return
            self.stats["kills"] += result in ("closed", "ended")
            if result in ("closed", "ended"):
                self._row_gone(row)
            else:
                self._set_state(row, "didn't close: press F to force kill")
                if row in self.model.rows:
                    self.model.focus_to("force:%d" % self.model.rows.index(row))
        threading.Thread(target=lambda: self.later(after)(job()), daemon=True).start()

    def force_kill(self, row):
        if procs.automation_blocked():
            self.say("Refused in %s: no process was signalled." % procs.automation.label())
            return
        self._set_state(row, "Ending…")
        win, pid, owner = row["win"], row.get("pid") or 0, row.get("owner") or 0
        pid_start = row.get("pid_start")
        owner_start = row.get("owner_start")

        def job():
            if procs.automation_blocked():
                return False
            if pid:
                return self.kill_hard(win, pid, owner, pid_start, owner_start)
            if win:
                with self.act_lock:
                    self.act_x.kill_client(win)
            return True

        def after(ok):
            if not ok and procs.automation_blocked():
                self._set_state(row, "")
                self.say("Refused in %s: no process was signalled." % procs.automation.label())
                return
            self.stats["kills"] += 1
            self._row_gone(row)
        threading.Thread(target=lambda: self.later(after)(job()), daemon=True).start()

    def kill_game(self, row):
        if procs.automation_blocked():
            self.say("Refused in %s: no process was signalled." % procs.automation.label())
            return
        self._set_state(row, "Ending the game…")
        win = row["win"]
        members = [p for p in row.get("group") or [] if procs.protection(p) != "critical"]
        starts = dict(row.get("group_starts") or {})
        root = row.get("group_root")
        root_start = starts.get(root) if root else None

        def job():
            res = procs.terminate_group(members, starts=starts, root=root, root_start=root_start,
                                        grace=0.5, wait=2.5)
            if res["refused"]:
                return res
            if win:
                with self.act_lock:
                    self.act_x.kill_client(win)
            self.stats["last_kill"] = {"group": res["signaled"] or res["killed"], "killed": res["killed"],
                                       "skipped": res["skipped"], "gone": res["gone"]}
            return res

        def after(res):
            if isinstance(res, dict) and res.get("refused"):
                self._set_state(row, "")
                self.say("Refused in %s: no process was signalled." % procs.automation.label())
                return
            self.stats["kills"] += 1
            self._row_gone(row)
        threading.Thread(target=lambda: self.later(after)(job()), daemon=True).start()

    # ---------------------------------------------------------------- pick mode
    def start_pick(self):
        self.picking = True
        self.model.page = "pick"
        self.page.hide()
        self.banner.raw = self.model.raw_ptr
        self.banner.place()
        self.banner.show()
        self.banner.raise_()
        self.input.send("pick", int(self.banner.winId()))

    def end_pick(self, at):
        win = 0
        if at is not None:
            skip = [int(self.page.winId()), int(self.banner.winId())]
            win = self.ui_x.window_at(at[0], at[1], skip)
        self.picking = False
        self.banner.hide()
        self.input.send("unpick")
        self.model.page = "main"
        self.page.show()
        self.page.raise_()
        if not win:
            self.model.default_focus()
            if at is not None:
                self.say("No window there.")
            return
        pid, sure = self.ui_x.pid(win)
        owner, claimed = pid, self.ui_x.claimed_pid(win)
        if claimed and claimed != pid:
            pid, owner = procs.resolve(pid if sure else 0, claimed)
        title, name, klass = self.ui_x.text(win)
        klass = procs.exe_name(pid) if pid and procs.exe_name(pid) else klass
        root, members = procs.game_group(pid) if pid else (None, [])
        row = {"win": win, "title": title or klass or "window 0x%x" % win, "app": klass or name,
               "appid": procs.appid_of(pid) if pid else "",
               "pid": pid, "pid_start": procs.pid_start(pid) if pid else None,
               "owner": owner, "owner_start": procs.pid_start(owner) if owner else None,
               "sure": sure, "hint": "", "kind": "picked", "window_hidden": False,
               "protection": procs.protection(pid) if pid else None,
               "group": members if (len(members) > 1 or root is not None) else [],
               "group_root": root, "group_starts": procs.snapshot_identities(members) if members else {},
               "culprit": True, "state": ""}
        if row["protection"] == "critical":
            comm = procs.describe(pid)["comm"] if pid else ""
            self.say("%s is part of the system and can't be ended here." % (comm or row["app"] or "That window"))
            return
        self.ask_confirm(row, "pick")

    # ---------------------------------------------------------------- status
    def state(self):
        st = {"visible": self.shown, "picking": self.picking, "page": self.model.page, "mode": self.mode_word()
              if self.shown else "", "raw_keyboard": self.model.raw_kbd, "raw_mouse": self.model.raw_ptr,
              "rows": [{k: r.get(k) for k in ("win", "title", "app", "appid", "pid", "owner", "kind", "window_hidden",
                                              "protection", "state", "culprit", "age", "group")}
                       for r in self.model.rows],
              "checking": self.model.checking, "checking_windows": self.model.checking_n,
              "cands": [{k: c.get(k) for k in ("win", "title", "pid", "type", "answered", "checking", "hung", "miss_age",
                                               "window_hidden")}
                        for c in self.cands],
              "focus": self.model.focus, "focus_visible": self.model.focus_visible, "keylog": self.keylog,
              "top": self.model.top,
              "confirm_lines": (self.model.confirm or {}).get("lines", []), "status_line": self.model.status,
              "painted": self.page.painted, "grab_keyboard": self.input.kbd, "grab_mouse": self.input.ptr,
              "raised": self.input.raised, "core_keys": self.input.core_keys,
              "active_history": self.input.active_history(), "xi2": self.ui_x.xi2, "xres": self.ui_x.xres,
              "scale": self.sc, "monitor": list(self.model.mon), "socket": wire.SOCK,
              "window": int(self.page.winId()), "banner": int(self.banner.winId())}
        st.update(self.stats)
        st.update(theme.status_fields("shell"))
        st["look"] = self.page.mode
        lw = self.__dict__.get("lockwatch")
        if lw is not None:
            st["lockwatch"] = lw.state()
        return st

    def apply_setting(self, key, value):
        data = config.read(wire.config_file()) or {}
        data[key] = value
        config.write(wire.config_file(), data)
        self.s = wire.settings()
        self.input.settle_ms = self.s["grab_settle_ms"]
        self.page.footer = self.s["show_footer_limits"]
        if key == "theme":
            self.apply_theme()

    def command(self, line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=wire.settings, apply=self.apply_setting, state=self.state)
        if r is not None:
            return r
        verb, _, rest = line.partition(" ")
        if verb == "SHOW":
            source, mono, wait = parse_show(rest)
            return self.show(source, mono, wait)
        if verb == "HIDE":
            self.hide()
            return "OK"
        if verb == "PING":
            return "OK %d" % os.getpid()
        if verb == "QUIT":
            return "OK", self.app.quit
        if verb == "KEY" and cadenv("TEST") == "1":     # tests: one action by name
            self.do(rest.strip())
            return "OK"
        return None


def row_line(row):
    from nfua_cad.page import row_detail
    return row_detail(row)


def parse_show(rest):
    """'keys mono=123 wait=300' -> ("keys", 123.0, 300.0); fields optional."""
    parts = rest.split()
    source = parts[0] if parts and "=" not in parts[0] else "cli"
    mono = wait = None
    for p in parts:
        k, eq, v = p.partition("=")
        if not eq:
            continue
        try:
            if k == "mono":
                mono = float(v)
            elif k == "wait":
                wait = float(v)
        except ValueError:
            pass
    return source, mono, wait


def main(first_show=None):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(wire.SOCK, "SHOW " + first_show if first_show else "PING", wait=8) else 1
    scale.qt_scaling_off(APP)
    os.environ["QT_ACCESSIBILITY"] = "0"
    os.environ["QT_NO_XDG_DESKTOP_PORTAL"] = "1"
    os.environ.pop("QT_LINUX_ACCESSIBILITY_ALWAYS_ON", None)
    with widgets.plain_platform_theme(drop_gl=True):
        app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP)
    qt.install_crash_hook(app, APP)
    try:                                 # slot cad.app: the user's set picture, every size
        import appicon
        app.setWindowIcon(appicon.qicon())
    except (ImportError, OSError):       # a missing picture never keeps the resident from starting
        pass
    cad = Cad(app)
    stop_theme = theme.on_change(lambda *_a: cad.apply_theme())
    server = QtLineServer(wire.SOCK, cad.command, parent=app)
    if not server.listen():
        print("nfua-cad: cannot listen on %s" % wire.SOCK, file=sys.stderr)
        return 1
    if first_show:
        QTimer.singleShot(0, lambda: cad.show(first_show))
    # SIGTERM / SIGINT / SIGHUP end the loop cleanly (systemd stop, --quit by pid)
    import signal
    from PyQt6.QtCore import QSocketNotifier
    rfd, wfd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    signal.set_wakeup_fd(wfd)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_a: None)
    note = QSocketNotifier(rfd, QSocketNotifier.Type.Read)
    note.activated.connect(lambda *_a: (os.read(rfd, 512), app.quit()))
    rc = app.exec()
    cad.close()
    try:
        stop_theme()
    except Exception:
        pass
    server.close()
    return leave.leave(rc)
