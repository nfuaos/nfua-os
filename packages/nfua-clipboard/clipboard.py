"""Resident clipboard-history daemon: watches the clipboard, keeps the history, shows the
Win+V flyout when the launcher asks over the local socket and pastes the chosen item.

    clipboard.py [--show]          (normally started through run.py)

Socket commands (one line each, answer "OK ..." or JSON):
    SHOW          open the flyout at the mouse pointer
    TOGGLE        open, or close when open
    HIDE          close the flyout
    QUIT          save and exit
    STATS         JSON: items, last open timings, last capture timing
    PING
"""

import bargeo
import json
import os
import signal
import socket
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QEventLoop, QMimeData, QObject, QSocketNotifier, QTimer, Qt, pyqtSignal
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QClipboard, QCursor, QGuiApplication
from PyQt6.QtWidgets import QApplication

import wire                                 # first: puts nfua_common on the path
import settings
from nfua_common import cli, config, theme
from nfua_common.qt import crash, mode as qmode
import popup as popup_mod
import capture
import xutil
from popup import Popup
from emojipicker import EmojiPicker
from store import Store

LOG = wire.log_file()


_CFG = {"path": wire.config_file(), "mtime": None, "data": {}}


def _config():
    """Settings file, re-read only when it changed (one stat per open)."""
    try:
        m = os.stat(_CFG["path"]).st_mtime
    except OSError:
        return {}
    if m != _CFG["mtime"]:
        try:
            with open(_CFG["path"]) as f:
                _CFG["data"] = json.load(f)
        except (OSError, ValueError):
            _CFG["data"] = {}
        _CFG["mtime"] = m
    return _CFG["data"] if isinstance(_CFG["data"], dict) else {}


def _load_json(path):
    try:
        with open(path) as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _malloc_setup():
    """Make glibc give freed picture buffers back to the kernel.  By default its mmap
    threshold grows to the size of the biggest buffer freed so far (up to 32 MB), so after
    the first screenshot every multi-MB PNG / clipboard transfer is carved from the heap,
    and small items allocated in between pin the freed holes: the daemon sat at 555 MB
    anonymous memory after 37 captures (2026-11-13; 665 of 691 MB malloc'ed was free,
    malloc_trim gave back 380 MB).  A fixed threshold puts anything >= 1 MB in its own
    mapping (unmapped on free), arenas are capped, and _trim() returns free heap pages
    after picture work.  Returns malloc_trim, or None without glibc."""
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.mallopt(-3, 1 << 20)           # M_MMAP_THRESHOLD (fixed: no dynamic growth)
        libc.mallopt(-1, 4 << 20)           # M_TRIM_THRESHOLD
        libc.mallopt(-8, 4)                 # M_ARENA_MAX (Qt's image-scaling threads)
        libc.malloc_trim.argtypes = [ctypes.c_size_t]
        return libc.malloc_trim
    except (OSError, AttributeError):
        return None


_MALLOC_TRIM = None


def _rss_kb(field="VmRSS:"):
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith(field):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


DEBUG = wire.env("DEBUG") == "1"


def dbg(msg):
    if DEBUG:
        log("debug: " + msg)


def log(msg):
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 512 << 10:
            os.replace(LOG, LOG + ".1")
        with open(LOG, "a") as f:
            f.write(time.strftime("%F %T ") + msg + "\n")
    except OSError:
        pass


class _Bridge(QObject):
    done = pyqtSignal(object, object)     # emitted from the worker, delivered on the GUI thread


class Daemon:
    def __init__(self, app):
        self.app = app
        eff = settings.effective(_config())
        self.store = Store(max_recent=eff["history_size"], image_budget=eff["size_budget_mb"] << 20,
                           max_pinned=eff["pinned_limit"]).load()
        self._applied = eff
        if not eff["persistence"]:          # history is not kept across restarts
            self._drop_unpinned()
        if self.store.recovered:
            log(f"index.json was damaged (kept as index.json.corrupt); recovered from: {self.store.recovered}")
        self.popup = Popup(self.store)
        self.popup.pasteRequested.connect(self.paste)
        self.popup.pastePlainRequested.connect(lambda it: self.paste(it, plain=True))
        self.popup.deleteRequested.connect(lambda it: self.delete(it, "flyout"))
        self.popup.pinRequested.connect(self.pin)
        self.popup.copyPathRequested.connect(self.set_text)
        self.popup.clearRequested.connect(lambda: self.clear("flyout"))
        self.popup.restoreRequested.connect(lambda: self.restore_cleared("flyout"))
        self.popup.shown.connect(self._shown)
        self.emoji = EmojiPicker(self.store.path)
        self.emoji.insertRequested.connect(self.insert_text)
        self.emoji.shown.connect(self._shown)
        self.cb = app.clipboard()
        self.cb.dataChanged.connect(self._clipboard_changed)
        self._cap_timer = QTimer(singleShot=True, interval=40, timeout=self._capture)
        self._cap_first = 0.0               # first change of a burst (debounce can't starve)
        self._save_timer = QTimer(singleShot=True, interval=250, timeout=self._save)
        self._no_restore = False            # we emptied the clipboard on purpose
        self.restores = 0
        self.captures = 0
        self.api = None                     # net.local.Clipboard (own, desktop-neutral)
        self.tray = None
        self._quitting = False
        self._owner_win = 0
        self.set_retries = 0
        self.stale_fixes = 0
        self._tray_menu = None
        self._tray_file = os.path.join(self.store.path, "tray.json")
        self.prev_window = 0
        self.t_request = 0.0
        self.open_ms = []                   # request -> first paint, last 50
        self.capture_ms = []
        self.last_skip = ""
        self.pastes = 0
        self.inserts = 0
        self.shown_at = 0.0
        self.pasted_at = 0.0
        self._paste_job = None
        self.trims = 0
        self.trim_ms = 0.0
        self._trim_timer = QTimer(self.app)
        self._trim_timer.setSingleShot(True)
        self._trim_timer.setInterval(3000)
        self._trim_timer.timeout.connect(self._trim)
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="picture")
        self._bridge = _Bridge()
        self._bridge.done.connect(self._image_done)
        self._warm_up()

    def _warm_up(self):
        """Create the native window and touch fonts/glyphs once, so the first Win+V is
        as fast as every other one."""
        p = self.popup
        p.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        p.show()
        p.grab()
        p.hide()
        p.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        p.winId()

    # ------------------------------------------------------------------ socket
    def listen(self):
        from nfua_common.qt.instance import QtLineServer
        path = wire.server_path()
        self.server = QtLineServer(path, self._command, self.app)
        try:
            ok = self.server.listen()
        except OSError as e:
            log(f"cannot listen on {path}: {e}")
            return False
        if not ok:
            log(f"another daemon answers on {path}")
        return ok

    def _drop_unpinned(self):
        for it in [i for i in self.store.items() if not i.pinned]:
            self.store.delete(it)
        self.store.dirty = True

    def apply_config(self):
        """Take the limits from the settings file (cheap: one stat); trims at once when
        they got smaller.  Called at each capture, each open and after SET."""
        eff = settings.effective(_config())
        if eff == self._applied:
            return eff
        old, self._applied = self._applied, eff
        st = self.store
        st.max_recent, st.image_budget, st.MAX_PINNED = (eff["history_size"], eff["size_budget_mb"] << 20,
                                                         eff["pinned_limit"])
        if (old["history_size"], old["size_budget_mb"]) != (eff["history_size"], eff["size_budget_mb"]):
            st._trim()
            self._changed()
        if old["persistence"] and not eff["persistence"]:
            log("persistence off: unpinned history is dropped at quit")
        return eff

    def _excluded(self):
        """True when the window that has focus (the likely source of the copy) is excluded."""
        names = self._applied["excluded_apps"]
        if not names:
            return False
        try:
            cls = xutil.window_class(xutil.active_window())
        except OSError:
            return False
        want = {n.lower() for n in names}
        return any(c in want for c in cls)

    def _command(self, line, pid):
        """One socket command -> reply (bytes), or (reply, action to run after it was sent)."""
        hooked = cli.serve_hook(line, settings.KEYS, settings=_config, apply=self._apply_setting,
                                apply_many=self._apply_settings, state=self._state)
        if hooked is not None:                  # STATUS / GET / SET / SETMANY, from nfua_common.cli
            return hooked
        cmd = line.split("\t", 1)[0].upper()
        ok = b"OK\n"
        if cmd == "HIDE":
            self.popup.close()
            return ok, None
        if cmd in ("SHOW", "TOGGLE"):
            if cmd == "TOGGLE" and self.popup.isVisible():
                self.popup.close()
                return ok, None
            self.t_request = time.perf_counter()
            return ok, self.show
        if cmd in ("EMOJI", "EMOJI_TOGGLE"):
            if cmd == "EMOJI_TOGGLE" and self.emoji.isVisible():
                self.emoji.close()
                return ok, None
            self.t_request = time.perf_counter()
            return ok, self.show_emoji
        if cmd == "QUIT":
            log(f"quit: QUIT command on the socket from {_peer_pid(pid)}")
            return ok, lambda: QTimer.singleShot(0, self.quit)
        if cmd == "STATS":
            return (json.dumps(self.stats()) + "\n").encode(), None
        if cmd == "PING":
            return ok, None
        if cmd in ("PIN", "UNPIN", "CLEAR"):
            return self._outside(cmd, line.split("\t")[1:]), None
        return b"ERR unknown command\n", None

    def _apply_settings(self, values):
        """run.py --set while the daemon runs: write the file (one atomic merge), take the
        limits at once."""
        config.merge_write(_CFG["path"], values)
        _CFG["mtime"] = None
        self.apply_config()
        for k, v in values.items():
            log(f"setting {k} = {v!r} (from outside)")

    def _apply_setting(self, key, value):
        self._apply_settings({key: value})

    def _outside(self, cmd, args):
        """The command-line hooks --pin / --unpin / --clear (settings go through cli)."""
        try:
            if cmd == "CLEAR":
                self.clear("command line")
                return b"OK\n"
            items = self.store.items()
            i = int(args[0])
            if not 0 <= i < len(items):
                return b"ERR no such item\n"
            if cmd == "PIN" and not self.store.can_pin() and not items[i].pinned:
                return b"ERR pinned limit reached\n"
            self.pin(items[i], cmd == "PIN")
            return b"OK\n"
        except (ValueError, IndexError) as e:
            return f"ERR {e if isinstance(e, ValueError) else 'missing argument'}\n".encode()

    def _state(self):
        """What `run.py --status` shows besides running, pid and the settings."""
        items = self.store.items()
        self.apply_config()
        return {"visible": self.popup.isVisible() or self.emoji.isVisible(), "items": len(items),
                "pinned": sum(1 for i in items if i.pinned),
                "desktop": _desktop(), "config_file": _CFG["path"],
                **theme.status_fields("apps"), "tray_theme": theme.mode("shell")}

    def restyle(self, c, mode):
        """Dark / light (the shell-wide apps mode): the flyout and the menus take the new
        colours at once; an open flyout keeps its state."""
        popup_mod.restyle(c, mode)
        if self._tray_menu is not None:
            self._tray_menu.setStyleSheet(popup_mod.MENU_STYLE)
        self.popup.update()
        self.emoji.update()

    def restyle_shell(self, c, mode):
        """The tray glyph is drawn for the taskbar's background: it follows the shell mode."""
        if self.tray is not None:
            self.tray.refresh()

    def stats(self):
        return {"items": len(self.store.items()), "open_ms": self.open_ms[-20:],
                "capture_ms": self.capture_ms[-20:], "last_skip": self.last_skip,
                "emoji_visible": self.emoji.isVisible(),
                "emoji_grabbed": self.emoji.isVisible() and self.emoji.keyboard_grabbed(),
                "emoji_geometry": list(self.emoji.geometry().getRect()), "inserts": self.inserts,
                "visible": self.popup.isVisible(), "grabbed": self.popup.isVisible() and self.popup.keyboard_grabbed(),
                "pastes": self.pastes, "pid": os.getpid(), "shown_at": self.shown_at,
                "served": self.server.served if getattr(self, "server", None) else 0,
                "captures": self.captures, "tray_builds": self.tray.builds if self.tray else 0, "stale_fixes": self.stale_fixes, "set_retries": self.set_retries,
                "fds": len(os.listdir("/proc/self/fd")), "threads": len(os.listdir("/proc/self/task")), "restores": self.restores, "rss_kb": _rss_kb(),
                "anon_kb": _rss_kb("RssAnon:"), "trims": self.trims, "trim_ms": self.trim_ms,
                "api_dbus": bool(self.api and self.api.ok), "desktop": _desktop(),
                "pasted_at": self.pasted_at, "menu_open": self.popup._menu_open,
                "geometry": list(self.popup.geometry().getRect()),
                "cards": [[c.y - self.popup.scroll, c.h] for c in self.popup.cards],
                "scroll": self.popup.scroll, "max_scroll": self.popup._max_scroll(),
                "previews": [[i.kind, i.pinned, i.preview[:60]] for i in self.store.items()]}

    # ------------------------------------------------------------------ flyout
    def show(self):
        self.t_request = time.perf_counter()
        self.apply_config()
        if self._paste_job is not None:
            return
        try:
            self.prev_window = xutil.active_window()
        except OSError:
            self.prev_window = 0
        if self.popup.isVisible():
            self.popup.raise_()
            return
        self.popup.open_at(**self._placement())

    def show_emoji(self):
        """Open the emoji and symbol picker (never together with the clipboard flyout)."""
        self.t_request = time.perf_counter()
        if self._paste_job is not None:
            return
        try:
            self.prev_window = xutil.active_window()
        except OSError:
            self.prev_window = 0
        if self.popup.isVisible():
            self.popup.close()
        if self.emoji.isVisible():
            self.emoji.raise_()
            return
        mode = settings.effective(_config())["emoji_position"]
        where = self._placement(mode)
        self.emoji.open_at(**where)

    def _placement(self, mode=None):
        """Where the flyout opens (setting "position" in ~/.config/nfua/clipboard/clipboard.json):
        "tray" (default) = above the tray icon (where it was last clicked; bottom right of
        the screen until then); "screen" = always the centre of the screen; "window" = centred on the
        window the paste goes to (screen centre on the desktop); "mouse" = at the pointer."""
        mode = mode or _config().get("position", "tray")
        if mode == "mouse":
            return {}
        scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if mode == "tray":
            return {"tray": self._tray_point(scr)}
        if mode == "window":
            try:
                r = xutil.window_rect(self.prev_window)
            except OSError:
                r = None
            dpr = scr.devicePixelRatio() if scr else 1.0
            if r and r[2] > 1 and r[3] > 1:
                sg = scr.geometry() if scr else None
                # a window covering the whole screen (the desktop itself) counts as none
                if not (sg and r[2] / dpr >= sg.width() and r[3] / dpr >= sg.height() and
                        self._is_desktop(self.prev_window)):
                    return {"center": QPoint(int((r[0] + r[2] / 2) / dpr), int((r[1] + r[3] / 2) / dpr))}
        return {"center": bargeo.work_area(bargeo.geometry(), scr.geometry(), scr.availableGeometry()).center()} if scr else {}

    def _tray_point(self, scr):
        """Global logical point of the tray icon: remembered from the last click on it,
        else the bottom right of the screen (where the system tray sits)."""
        st = _load_json(self._tray_file)
        area = scr.availableGeometry() if scr else None
        g = bargeo.geometry()
        if g and isinstance(st.get("x"), int) and isinstance(st.get("y"), int):
            pt = QPoint(st["x"], st["y"])
            if scr is None or scr.geometry().contains(pt):
                return pt
        if g and bargeo.tray_point(g) is not None:
            return bargeo.tray_point(g)
        if isinstance(st.get("x"), int) and isinstance(st.get("y"), int):
            pt = QPoint(st["x"], st["y"])
            if area is None or scr.geometry().contains(pt):
                return pt
        if area is None:
            return QPoint(0, 0)
        return QPoint(area.right() - 150, area.bottom())

    # ------------------------------------------------------------------ tray icon
    def make_tray(self):
        """Tray icon (nfua_common.qt.tray): rebuilt whenever the tray service
        (org.kde.StatusNotifierWatcher, a wire name) appears or comes back: at login the
        daemon may start before the taskbar's tray, and a restarted tray would otherwise not
        know the icon."""
        from PyQt6.QtWidgets import QMenu
        from nfua_common.qt.tray import TrayIcon
        import trayicon
        m = QMenu()
        m.setStyleSheet(popup_mod.MENU_STYLE)
        m.addAction("Open clipboard", self._tray_open)
        m.addAction("Clear all", lambda: self.clear("tray menu"))
        self._restore_act = m.addAction("Restore cleared items", lambda: self.restore_cleared("tray menu"))
        m.aboutToShow.connect(self._tray_menu_shown)
        m.addSeparator()
        m.addAction("Quit", lambda: (log("quit: tray menu"), self.quit()))
        self._tray_menu = m
        self.tray = TrayIcon(icon=lambda: trayicon.icon(theme.colours_now("shell")["text"]), tooltip="Clipboard",
                             menu=m, on_click=self._tray_open, parent=self.app)

    def _tray_menu_shown(self):
        b = self.store.cleared_batches()
        self._restore_act.setEnabled(bool(b))
        self._restore_act.setText(f"Restore cleared items ({b[0][1]})" if b else "Restore cleared items")

    def _tray_open(self):
        if self.popup.isVisible():
            self.popup.close()
            return
        pos = QCursor.pos()                  # the click on the icon: remember where it is
        g = self.tray.tray.geometry() if getattr(self, "tray", None) and self.tray.tray else None
        if g is not None and g.isValid() and not g.isEmpty():
            pos = g.center()
        try:
            _save_json(self._tray_file, {"x": pos.x(), "y": pos.y()})
        except OSError:
            pass
        self.show()

    @staticmethod
    def _is_desktop(win):
        return xutil.window_type(win) == "_NET_WM_WINDOW_TYPE_DESKTOP"

    def _shown(self):
        self.shown_at = time.time()
        self.trim_soon()
        if self.t_request:
            ms = (time.perf_counter() - self.t_request) * 1000
            self.open_ms = (self.open_ms + [round(ms, 2)])[-50:]
            self.t_request = 0.0

    # ------------------------------------------------------------------ history changes
    def _changed(self):
        if self.popup.isVisible():          # hidden: open_at() rebuilds the cards anyway
            self.popup.reload()
        if not self._save_timer.isActive():  # at most one write per 250 ms, never postponed
            self._save_timer.start()
        if self.api:
            self.api.updated()
        self.trim_soon()

    def trim_soon(self):
        """malloc_trim 3 s after the last capture / paste / restore / flyout close."""
        self._trim_timer.start()

    def _trim(self):
        if _MALLOC_TRIM is not None:
            t = time.perf_counter()
            _MALLOC_TRIM(0)
            self.trims += 1
            self.trim_ms = round((time.perf_counter() - t) * 1000, 2)

    def _save(self):
        try:
            self.store.save()
        except OSError as e:
            log(f"save failed: {e}")

    def delete(self, item, source="?"):
        log(f"delete 1 item ({item.kind}) from {source}")
        self.store.delete(item)
        self._changed()

    def pin(self, item, on):
        self.store.pin(item, on)
        self._changed()

    def clear(self, source="?"):
        """Clear all (pinned items stay).  Logged with where it came from; the items are
        kept aside so Restore brings them back."""
        try:
            n = self.store.clear()
        except OSError as e:
            log(f"clear failed: {e}")
            return
        log(f"clear all: {n} items from {source} (restorable)")
        self._changed()

    def restore_cleared(self, source="?"):
        try:
            n = self.store.restore_cleared()
        except (OSError, ValueError) as e:
            log(f"restore failed: {e}")
            return
        log(f"restore cleared: {n} items from {source}")
        self._changed()

    # ------------------------------------------------------------------ watcher
    def _clipboard_changed(self):
        # owners often set the clipboard twice in a row: wait 40 ms for quiet, but a
        # program that changes it nonstop still gets recorded every 200 ms
        now = time.monotonic()
        if not self._cap_timer.isActive():
            self._cap_first = now
            self._cap_timer.start()
        elif now - self._cap_first < 0.2:
            self._cap_timer.start()

    def _owns(self):
        """Do we really own the clipboard?  Qt's own answer is a cached timestamp and goes
        stale when another app takes ownership with the same X timestamp (Qt ignores that
        SelectionClear), after which nothing new would ever be recorded."""
        if not self.cb.ownsClipboard():
            return False
        if not self._owner_win:
            return True
        try:
            real = xutil.selection_owner()
        except OSError:
            return True
        if real == self._owner_win:
            return True
        self.stale_fixes += 1
        log(f"Qt thought it owned the clipboard but {real:#x} does; resyncing")
        xutil.nudge_selection_clear(self._owner_win)
        QTimer.singleShot(30, self._capture)
        return None                         # caller stops; a fresh capture follows

    def _set_clipboard(self, payload, tries=3):
        """Own the clipboard with `payload`.  Qt stamps the request with the time of the
        last X event it saw; when another app took the clipboard later than that, the X
        server silently ignores the request while Qt believes it worked (no input reached
        the daemon in between: D-Bus setClipboardContents, restores).  So give Qt the
        current server time first, then check with the server that we really own it."""
        try:
            xutil.bump_time(int(self.popup.winId()))
            for _ in range(3):
                self.app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        except OSError:
            pass
        try:
            prev = xutil.selection_owner()
        except OSError:
            prev = None
        self.cb.setMimeData(capture.ItemMime(payload), QClipboard.Mode.Clipboard)
        self.trim_soon()
        if prev is None:
            return True
        if prev and prev == self._owner_win:
            return True                     # it was ours already; Qt just swapped the data
        # wait (<= 40 ms) until the server shows a new owner: Qt sends its request on flush
        end = time.monotonic() + 0.04
        real = prev
        while time.monotonic() < end:
            self.app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            try:
                real = xutil.selection_owner()
            except OSError:
                return True
            if real != prev and real != 0:
                break
            time.sleep(0.001)
        if (real == prev or real == 0) and tries > 1:   # refused: retry with a fresh time
            self.set_retries += 1
            log("clipboard ownership was refused by the X server; retrying")
            return self._set_clipboard(payload, tries - 1)
        if real and real != prev:
            self._owner_win = real
        return real not in (0, prev)

    def _capture(self):
        self.apply_config()
        owns = self._owns()
        if owns is None:
            return
        if owns:                            # our own paste / restore
            dbg("capture: we own it")
            return
        t = time.perf_counter()
        try:
            md = self.cb.mimeData(QClipboard.Mode.Clipboard)
            fmts = md.formats() if md is not None else []
            dbg(f"capture: formats {fmts[:6]}")
            if not fmts:
                # the owner quit (or cleared it): put the newest item back.
                self._restore()
                return
            if self._excluded():
                self.last_skip = "excluded app"
                return
            item, payload, thumb, pending = capture.capture(md)
            if capture.MISSED:
                log(f"owner advertised but did not deliver: {capture.MISSED}")
                capture.MISSED.clear()
        except capture.Skip as e:
            self.last_skip = str(e)
            dbg(f"capture: skip {e}")
            if str(e) == "empty":
                # the owner may have died while we read it: if nobody owns it now, restore
                QTimer.singleShot(50, self._check_empty)
            return
        except Exception as e:              # a broken owner must never stop the watcher
            self.last_skip = f"error: {e}"
            log(f"capture failed: {e!r}")
            return
        if pending is not None:                 # picture: decode off the GUI thread
            fut = self._pool.submit(capture.finish_image, item, pending)
            fut.add_done_callback(lambda f: self._bridge.done.emit(f, (item, payload, t)))
            return
        self._store_item(item, payload, thumb, t)

    def _image_done(self, fut, ctx):
        if self._quitting:
            return
        item, payload, t = ctx
        try:
            thumb = fut.result()
        except capture.Skip as e:
            self.last_skip = str(e)
            return
        except Exception as e:
            self.last_skip = f"error: {e}"
            log(f"picture failed: {e!r}")
            return
        self._store_item(item, payload, thumb, t, keep_time=True)

    def _store_item(self, item, payload, thumb, t, keep_time=False):
        try:
            self.store.add(item, payload, thumb, keep_time)
        except OSError as e:
            log(f"store failed: {e}")
            return
        self.last_skip = ""
        self.captures += 1
        self.capture_ms = (self.capture_ms + [round((time.perf_counter() - t) * 1000, 2)])[-50:]
        self._changed()
        if item.kind == "image":
            # find its file in Screenshots ahead of time (Snip saves it right after
            # copying), so the right-click menu's "Copy file location" needs no decoding
            QTimer.singleShot(2000, lambda it=item: self._find_shot(it))

    def _find_shot(self, item):
        if self._quitting or item.file:
            return
        import shotfile
        try:
            self._pool.submit(shotfile.find, self.store, item)
        except RuntimeError:            # pool already shut down (quitting)
            pass

    def _check_empty(self):
        md = self.cb.mimeData(QClipboard.Mode.Clipboard)
        if self._owns() is False and (md is None or not md.formats()):
            self._restore()

    def _restore(self):
        if self._no_restore:
            self._no_restore = False
            dbg("restore: suppressed (cleared on purpose)")
            return
        items = sorted(self.store.items(), key=lambda i: i.time, reverse=True)
        if not items:
            return
        payload = self.store.read_formats(items[0])
        if payload:
            self._set_clipboard(payload)
            self.restores += 1
            dbg(f"restore: {items[0].preview[:30]!r}")

    # ------------------------------------------------------------------ D-Bus API
    def set_text(self, text):
        """Own the clipboard with this text and record it."""
        md = QMimeData()
        md.setText(text)
        try:
            item, payload, thumb, _ = capture.capture(md)
        except capture.Skip:
            payload = None
        self._set_clipboard({"text/plain": text.encode("utf-8", "surrogatepass")})
        if payload:
            self._store_item(item, payload, thumb, time.perf_counter())

    def clear_clipboard(self):
        self._no_restore = True
        self.cb.clear(QClipboard.Mode.Clipboard)

    def history_text(self, i, short=False):
        items = self.store.items()
        if not 0 <= i < len(items):
            return ""
        it = items[i]
        if it.kind == "image":
            return f"▣ {it.preview}"
        if it.kind == "files" or short:
            return it.preview if not short else it.preview[:200]
        data = self.store.read_formats(it).get("text/plain", b"")
        return data.decode("utf-8", "replace")

    # ------------------------------------------------------------------ pasting
    @staticmethod
    def _plain_payload(payload, item):
        """Strip rich formatting / non-text MIME types down to plain UTF-8 text."""
        if "text/plain" in payload:
            txt = payload["text/plain"].decode("utf-8", "replace")
            return {"text/plain": txt.encode("utf-8", "surrogatepass")}
        if item.kind == "files" and item.files:
            return {"text/plain": "\n".join(item.files).encode("utf-8", "surrogatepass")}
        if "text/html" in payload:
            import html as _html
            import re as _re
            raw = payload["text/html"].decode("utf-8", "replace")
            txt = _html.unescape(_re.sub(r"<[^>]+>", "", raw))
            if txt:
                return {"text/plain": txt.encode("utf-8", "surrogatepass")}
        return payload

    def paste(self, item, plain=False):
        """Put the item on the clipboard, give focus back, wait until Meta/Alt/Shift/Enter
        are physically released, then press Ctrl+V. When `plain=True`, strip rich formats."""
        payload = self.store.read_formats(item)
        self.popup.close()
        if not payload:
            log(f"item {item.id} has no data (files gone?), removed")
            self.store.delete(item)
            self._changed()
            return
        send = self._plain_payload(payload, item) if plain else payload
        self._set_clipboard(send)
        self.store.touch(item)
        self._changed()
        self._paste_job = {"t0": time.perf_counter(), "phase": "keys", "target": self.prev_window}
        QTimer.singleShot(0, self._paste_step)

    def _snapshot(self):
        """The clipboard as it is now (payload dict), or None when empty / not storable."""
        md = self.cb.mimeData(QClipboard.Mode.Clipboard)
        if md is None or not md.formats():
            return None
        try:
            return capture.capture(md)[1]
        except capture.Skip:
            return None
        except Exception as e:
            log(f"emoji: clipboard snapshot failed: {e!r}")
            return None

    def insert_text(self, text):
        """Type `text` into the window that had focus: borrow the clipboard for one paste and
        put the old contents back afterwards (neither the text nor the restore enters the history)."""
        self.emoji.close()
        if self._paste_job is not None or not text:
            return
        snap = self._snapshot()
        self._set_clipboard({"text/plain": text.encode("utf-8", "surrogatepass")})
        self._paste_job = {"t0": time.perf_counter(), "phase": "keys", "target": self.prev_window,
                           "give_back": True, "snap": snap}
        QTimer.singleShot(0, self._paste_step)

    def _give_back(self, snap):
        """After an insert: the clipboard the user had (or empty)."""
        if self._quitting or not self._owns():     # someone copied meanwhile: theirs stays
            return
        if snap:
            self._set_clipboard(snap)
        else:
            self.clear_clipboard()

    def _paste_step(self):
        job = self._paste_job
        if job is None:
            return
        waited = (time.perf_counter() - job["t0"]) * 1000
        try:
            if job["phase"] == "keys":
                if xutil.held() and waited < 1500:
                    QTimer.singleShot(5, self._paste_step)
                    return
                job["phase"] = "focus"
                tgt = job["target"]
                if tgt and xutil.active_window() != tgt:
                    xutil.activate(tgt)
                job["t1"] = time.perf_counter()
            if job["phase"] == "focus":
                tgt = job["target"]
                if tgt and xutil.active_window() != tgt and (time.perf_counter() - job["t1"]) < 0.4:
                    QTimer.singleShot(10, self._paste_step)
                    return
                if xutil.send_paste():
                    self.pastes += 1
                    self.pasted_at = time.time()
        except OSError as e:
            log(f"paste failed: {e}")
        if job.get("give_back"):
            self.inserts += 1
            # the receiving app reads the selection a moment after Ctrl+V
            QTimer.singleShot(450, lambda s=job["snap"]: self._give_back(s))
        self._paste_job = None

    # ------------------------------------------------------------------ exit
    def quit(self):
        if self._quitting:
            return
        self._quitting = True
        self.popup.close()
        self.emoji.close()
        # the picture worker may still be decoding: let it finish before Qt goes away,
        # so its result never reaches a deleted object (it is dropped, see _image_done)
        self._pool.shutdown(wait=True, cancel_futures=True)
        if not self._applied["persistence"]:
            self._drop_unpinned()
        if self.store.dirty:
            self._save()
        self.server.close()
        if self.tray:
            self.tray.visible = False        # a late watcher signal must not rebuild it
            self.tray.hide()
        self.app.quit()


def _peer_pid(pid):
    """'pid N (cmdline) runtime DIR' of a socket client, for the log."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()[:200]
        with open(f"/proc/{pid}/environ", "rb") as f:
            env = f.read().split(b"\0")
        rt = next((e.decode()[16:] for e in env if e.startswith(b"XDG_RUNTIME_DIR=")), "?")
        return f"pid {pid} ({cmd}) runtime {rt}"
    except OSError:
        return f"pid {pid}"


def _desktop():
    return (os.environ.get("XDG_CURRENT_DESKTOP") or "").upper()


def _xfce_qt_setup():
    """Run Qt with its generic platform theme (the session exports qt6ct for other apps):
    the flyout draws everything itself, and the tray icon uses Qt's own StatusNotifierItem.  File icons keep
    following Xfce's icon theme (xsettings Net/IconThemeName)."""
    if wire.env("QT_THEME"):
        return None
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    theme = None
    try:
        import xml.etree.ElementTree as ET
        conf = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        root = ET.parse(os.path.join(conf, "xfce4", "xfconf", "xfce-perchannel-xml", "xsettings.xml")).getroot()
        for p in root.iter("property"):
            if p.get("name") == "IconThemeName" and p.get("value"):
                theme = p.get("value")
    except (OSError, Exception):
        pass
    return theme


def main():
    wire.migrate()                              # also when started without run.py
    show = "--show" in sys.argv or "--show-emoji" in sys.argv
    emoji = "--show-emoji" in sys.argv
    lock = wire.instance.lock(wire.APP)         # held for the whole life; a second start hands over
    if lock is None:
        if show:
            wire.instance.hand_over(wire.server_path(), "EMOJI" if emoji else "SHOW", wait=8, ok=lambda r: r.startswith("OK"))
        return 0
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    global _MALLOC_TRIM
    if wire.env("GLIBC_DEFAULTS") != "1":   # tests compare both
        _MALLOC_TRIM = _malloc_setup()
    # `kill -USR2 <pid>` writes every thread's Python stack (diagnosing a stall)
    try:
        import faulthandler
        _stacks = open(os.path.join(os.path.dirname(LOG), "clipboard-stacks.log"), "a")
        faulthandler.register(signal.SIGUSR2, file=_stacks, all_threads=True)
    except (OSError, AttributeError, ValueError):
        pass
    icon_theme = _xfce_qt_setup()
    app = QApplication(sys.argv[:1])
    crash.install(app, "nfua-clipboard")
    if icon_theme:
        from PyQt6.QtGui import QIcon
        QIcon.setThemeName(icon_theme)
    app.setApplicationName(wire.APP)
    app.setDesktopFileName(wire.APP)
    app.setQuitOnLastWindowClosed(False)
    # a tray icon may hold a QEventLoopLocker; deleting the icon (the tray service
    # restarted) would otherwise quit the whole daemon with rc 0
    app.setQuitLockEnabled(False)
    d = Daemon(app)
    d._session_end = 0.0

    def _commit(manager):
        d._session_end = time.time()
        if d.store.dirty:
            d._save()
        log("session manager: commit data (logout coming)")
    app.commitDataRequest.connect(_commit)
    if not d.listen():
        return 1
    qmode.follow(app, d.restyle, which="apps", colours=popup_mod.table)
    qmode.follow(app, d.restyle_shell, which="shell", set_palette=False)
    if wire.env("NO_TRAY") != "1":
        d.make_tray()
    # signals wake the event loop through a socket (no polling timer)
    rsock, wsock = socket.socketpair()
    rsock.setblocking(False)
    wsock.setblocking(False)
    signal.set_wakeup_fd(wsock.fileno())
    sn = QSocketNotifier(rsock.fileno(), QSocketNotifier.Type.Read)
    def _on_signal(*_):
        try:
            got = rsock.recv(64)
        except BlockingIOError:
            return                          # spurious wake-up: not a signal
        log(f"quit: signal {list(got)}")
        d.quit()
    sn.activated.connect(_on_signal)
    signal.signal(signal.SIGTERM, lambda *a: None)
    signal.signal(signal.SIGINT, lambda *a: None)
    if wire.env("NO_DBUS") != "1":
        try:
            from clip_dbus import ClipboardService
            d.api = ClipboardService(d)
            if not d.api.ok:
                log("net.local.Clipboard D-Bus API could not be registered")
        except Exception as e:              # no D-Bus: everything else still works
            log(f"D-Bus API unavailable: {e!r}")
    QTimer.singleShot(300, d._capture)      # what is on the clipboard already
    if show:
        QTimer.singleShot(0, d.show_emoji if emoji else d.show)
    log(f"started pid {os.getpid()} with {len(d.store.items())} items")
    rc = app.exec()
    while not d._quitting:                  # the loop ended without QUIT/SIGTERM
        if time.time() - d._session_end < 120:
            # the session manager (xfce4-session, ksmserver) asked to save, then told the
            # app to quit: that is a logout, so leave cleanly instead of being killed
            log("quit: session manager (logout)")
            d._quitting = True
            break
        log(f"event loop ended unexpectedly (rc {rc}); continuing")
        rc = app.exec()
    if d.store.dirty:
        d._save()
    log(f"stopped pid {os.getpid()} rc {rc}")
    # Skip Python's teardown of the Qt objects: PyQt deleting them in arbitrary order at
    # interpreter exit is the usual source of segfaults on quit (Paint's close crash).
    # Everything worth keeping is saved; the kernel closes sockets and X connections.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
