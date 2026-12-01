"""Resident Action Center daemon: the desktop's notification server (notifserver.py), keeps
the notification history, the tray icon and the panel ready, and opens the
panel when the launcher (Meta+A) asks over the local socket.

Socket commands ($XDG_RUNTIME_DIR/nfua-actioncenter-<uid>.sock, one line, answer "OK"/JSON):
    SHOW / TOGGLE / HIDE / QUIT / PING
    STATS        JSON: timings, counts, memory, tile states, rows (for tests)
"""

import json
import math
import os
import signal
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, QSocketNotifier, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication

import caffeine
import icons
import look
import notifyprune
import taskbar_geom
import options as options_mod
from nfua_common import apps, automation, cli, config, gameactive, instance, lockwatch, paths, theme
from nfua_common.qt.instance import QtLineServer
from nfua_common.qt.tray import TrayIcon
import store as store_mod
import tiles as tiles_mod

LOG = os.environ.get("NFUA_AC_LOG") or os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nfua", "actioncenter", "actioncenter.log")
CONFIG = options_mod.config_path()
# per-app switches (INI: [Applications][x] ShowPopups / ShowInHistory = false), also written by
# Notification Area Icons (nfua-tray) for "Hide icon and notifications"
NOTIFYRC = os.environ.get("NFUA_AC_NOTIFYRC") or os.path.join(os.path.dirname(CONFIG), "notifyrc")
OLD_NOTIFYRC = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                            "plasmanotifyrc")      # the name until 2026-11-14; only adopt_old_notifyrc() knows it


def adopt_old_notifyrc(new=None, old=None):
    """Once: if our switch file is missing and the old-named one exists, move its content
    over and delete the old file.  With our file present the old name is never looked at."""
    new, old = new or NOTIFYRC, old or OLD_NOTIFYRC
    if os.path.exists(new) or not os.path.isfile(old):
        return False
    try:
        with open(old, "rb") as f:
            data = f.read()
        os.makedirs(os.path.dirname(new), exist_ok=True)
        tmp = new + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, new)
        os.unlink(old)
        return True
    except OSError as e:
        log(f"could not move the old switch file: {e!r}")
        return False

UNDO_MS = 8000                          # how long a dismissed notification can be brought back

DEFAULTS = {
    "collapsed": False,
    "dnd": False,                       # focus assist (kept across restarts)
    "keep_low_urgency": True,           # low-urgency ones stay in the history too
    "seen_uid": 0,
    "muted": [],                        # [[key, app name]] sources turned off
    "quiet": [],                        # [[key, app name]] delivered quietly: history only, no toast
    "dnd_until": 0,                     # focus assist switches itself off at this unix time (0 = no timer)
    "v": 1,                             # settings version (2 = v2 tile set)
    "toast_ms": 0,                      # 0 = 5000 ms
    "toasts_over_fullscreen": False,    # no popups over a full-screen window
    "low_urgency_toasts": False,        # low-urgency ones only go to the history
    "tray_icon": False,                 # own tray icon (the taskbar button shows the count)
    "xfce_button": "genmon-25",
    "panel_width": 396,                 # look keys (options.LOOK_KEYS; presets)
    "tile_columns": 4,
    "tile_height": 58,
    "accent_tiles": True,
    "toast_corner": "auto",         # Xfce panel plugin to refresh when the count changes ("" = off)
}


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), mode=0o700, exist_ok=True)
        if os.path.exists(LOG) and os.path.getsize(LOG) > 512 << 10:
            os.replace(LOG, LOG + ".1")
        with open(LOG, "a") as f:
            f.write(time.strftime("%F %T ") + msg + "\n")
    except OSError:
        pass


def _rss_kb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return 0


def _tray_hidden_apps():
    """Apps/services the switch file keeps out of the history ([Applications][x] ShowInHistory=false)."""
    out = set()
    try:
        cur = None
        with open(NOTIFYRC, errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    parts = line.replace("][", "\x00").strip("[]").split("\x00")
                    cur = parts[1] if len(parts) == 2 and parts[0] in ("Applications", "Services") else None
                elif cur and line.replace(" ", "") == "ShowInHistory=false":
                    out.add(cur)
    except OSError:
        pass
    return out


def _tray_app_keys(want):
    """{[Applications][x] keys} → set of x whose keys in `want` are all 'false'."""
    found = {}
    try:
        cur = None
        with open(NOTIFYRC, errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    parts = line.replace("][", "\x00").strip("[]").split("\x00")
                    cur = parts[1] if len(parts) == 2 and parts[0] == "Applications" else None
                elif cur and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() in want and v.strip() == "false":
                        found.setdefault(cur, set()).add(k.strip())
    except OSError:
        pass
    return {k for k, v in found.items() if v >= set(want)}


def _tray_apps_off():
    return _tray_app_keys(("ShowPopups", "ShowInHistory"))


def _clear_tray_app(entry):
    """Turn an app back on that was turned off in the switch file (by the
    Notification Area Icons window): drop its ShowPopups/ShowInHistory=false lines.
    Plain text edit."""
    try:
        with open(NOTIFYRC, errors="replace") as f:
            lines = f.read().split("\n")
    except OSError:
        return
    out, cur = [], None
    for line in lines:
        st = line.strip()
        if st.startswith("["):
            cur = st
        elif cur == f"[Applications][{entry}]" and st.replace(" ", "") in (
                "ShowPopups=false", "ShowInHistory=false"):
            continue
        out.append(line)
    tmp = NOTIFYRC + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(out))
    os.replace(tmp, NOTIFYRC)


_APP_DIRS = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "applications"),
             "/usr/local/share/applications",
             "/usr/share/applications", "/var/lib/flatpak/exports/share/applications"]


def _launch_desktop(desktop_id):
    """Launch a desktop entry through Gio.DesktopAppInfo, falling back to gtk-launch."""
    if not tiles_mod.STUB:
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            cand = desktop_id if desktop_id.endswith(".desktop") else desktop_id + ".desktop"
            info = (Gio.DesktopAppInfo.new_from_filename(desktop_id)
                    if os.path.isabs(desktop_id) else Gio.DesktopAppInfo.new(cand))
            if info is not None:
                ctx = Gio.AppLaunchContext()
                for k, v in tiles_mod.child_env().items():
                    ctx.setenv(k, v)
                if info.launch([], ctx):
                    return True
        except Exception:
            pass
    return tiles_mod.spawn(["gtk-launch", desktop_id])


def _desktop_file(entry):
    if not entry or "/" in entry:
        return ""
    for d in _APP_DIRS:
        p = os.path.join(d, entry if entry.endswith(".desktop") else entry + ".desktop")
        if os.path.isfile(p):
            return p
    return ""


def _desktop_name(entry):
    p = _desktop_file(entry)
    try:
        with open(p, errors="replace") as f:
            for line in f:
                if line.startswith("Name="):
                    return line[5:].strip()
    except OSError:
        pass
    return ""


def _tray_popups_off():
    """Apps whose popups are off in the switch file ([Applications][x] ShowPopups=false)."""
    out = set()
    try:
        cur = None
        with open(NOTIFYRC, errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    parts = line.replace("][", "\x00").strip("[]").split("\x00")
                    cur = parts[1] if len(parts) == 2 and parts[0] in ("Applications", "Services") else None
                elif cur and line.replace(" ", "") == "ShowPopups=false":
                    out.add(cur)
    except OSError:
        pass
    return out


_SOUND_DIRS = ["/usr/share/sounds/freedesktop/stereo"]


def _sound_for(name):
    """freedesktop sound-name → a file of the installed sound themes ('' if none)."""
    if "/" in name:
        return ""
    for d in _SOUND_DIRS:
        for ext in (".oga", ".ogg", ".wav"):
            p = os.path.join(d, name + ext)
            if os.path.isfile(p):
                return p
    return ""


class _Bridge(QObject):
    done = pyqtSignal(object, object)          # callback, result (delivered on the GUI thread)
    locked = pyqtSignal(str)


class Daemon:
    def __init__(self, app):
        self.app = app
        if adopt_old_notifyrc():
            log("switch file moved to " + NOTIFYRC)
        # leftover app entries of apps that are gone (notifyprune.py): at start and when an app is
        # seen for the first time in this run; never on a timer
        self._apps_known = set()
        self.prunes = []
        self.prune_switch_file("start")
        self.settings = self._load_settings()
        self.store = store_mod.Store().load()
        if self.store.recovered:
            log(f"history.json was damaged (kept as .corrupt): {self.store.recovered}")
        self.pool = ThreadPoolExecutor(4, thread_name_prefix="tile")
        self.bridge = _Bridge()
        self.bridge.done.connect(lambda cb, r: cb(r))
        self.bridge.locked.connect(self._on_lock, Qt.ConnectionType.QueuedConnection)
        self._quitting = False
        self.tray = None
        self._tray_menu = None
        self._tray_key = None
        self.t_request = 0.0
        self.open_ms = []
        self.received = 0
        self.muted_hits = 0
        self.skipped = 0
        self.invoked = []
        self._vol_pending = None
        self._vol_busy = False
        self._tile_busy = set()
        self._bri_pending = None
        self._bri_busy = False
        self._app_pending = {}
        self._app_busy = False
        self._media_art = None
        self._glance_at = 0.0
        self._focus_missed = 0
        self._undo_close = []
        self._undo_timer = QTimer(singleShot=True, interval=UNDO_MS, timeout=self._undo_expire)
        self._snooze_timer = QTimer(singleShot=True, timeout=self._snooze_due)
        self._dnd_timer = QTimer(singleShot=True, timeout=self._dnd_check)
        self.caffeine = caffeine.Inhibitor()
        self._awake_timer = QTimer(singleShot=True, timeout=self._awake_check)
        self._save_timer = QTimer(singleShot=True, interval=400, timeout=self._save)
        self._poll = QTimer(interval=2000, timeout=self._poll_open)
        all_tiles = {c.id: c(self) for c in tiles_mod.ALL}
        self.all_tiles = all_tiles
        if self.settings.get("v", 1) < 2:           # v2: brightness is a slider, clipboard tile is new
            saved = self.settings.get("tiles")
            if saved:
                saved = [i for i in saved if i != "brightness"]
                if "clipboard" not in saved:
                    saved.insert(saved.index("settings") if "settings" in saved else len(saved), "clipboard")
                self.settings["tiles"] = saved
            self.settings["v"] = 2
            self.save_settings()
        if self.settings.get("v", 1) < 3:           # v3: tiles at the bottom in the classic order, Network tile
            saved = self.settings.get("tiles")
            if saved == tiles_mod.OLD_DEFAULT_ORDER:  # never edited: the new default
                self.settings["tiles"] = list(tiles_mod.DEFAULT_ORDER)
            elif saved and "network" not in saved:
                saved.insert(saved.index("settings") + 1 if "settings" in saved else 0, "network")
            self.settings["v"] = 3
            self.save_settings()
        order = [i for i in (self.settings.get("tiles") or tiles_mod.DEFAULT_ORDER) if i in all_tiles]
        self.tiles = [all_tiles[i] for i in order]
        from panel import Panel
        self.panel = Panel(self.store, self.tiles)
        self.panel.all_tiles = all_tiles
        self.panel.collapsed = bool(self.settings.get("collapsed"))
        p = self.panel
        p.activateEntry.connect(self.activate_entry)
        p.actionEntry.connect(self.action_entry)
        p.dismissEntry.connect(self.dismiss_entry)
        p.dismissGroup.connect(self.dismiss_group)
        p.muteSource.connect(self.mute_source)
        p.clearAll.connect(self.clear_all)
        p.tileClicked.connect(self.tile_clicked)
        p.tileSettings.connect(self.tile_settings)
        p.volumeChanged.connect(self.volume_changed)
        p.muteToggled.connect(self.mute_toggled)
        p.manageMenu.connect(self.manage_menu)
        p.tilesEdited.connect(self._tiles_edited)
        p.openLink.connect(self._open_link)
        p.forwarded.connect(lambda code: setattr(self, "forwarded", getattr(self, "forwarded", 0) + 1))
        p.collapsedChanged.connect(self._collapsed)
        p.undoClicked.connect(self.undo)
        p.snoozeEntry.connect(self.snooze_entry)
        p.quietSource.connect(self.quiet_source)
        p.focusFor.connect(self.focus_until)
        p.awakeToggled.connect(self.toggle_awake)
        p.awakeFor.connect(self.awake_until)
        p.brightnessChanged.connect(self.brightness_changed)
        p.brightnessToggled.connect(self.brightness_toggled)
        p.mixerToggled.connect(lambda on: self.refresh_mixer())
        p.appVolumeChanged.connect(self.app_volume_changed)
        p.appMuteToggled.connect(self.app_mute_toggled)
        p.sinkChosen.connect(self.sink_chosen)
        p.mediaCommand.connect(self.media_command)
        p.openTaskManager.connect(self.open_task_manager)
        p.searchPC.connect(self.search_pc)
        p.btDevice.connect(self.bt_device)
        p.btPower.connect(self.bt_power)
        p.btPair.connect(self.bt_pair)
        p.quiet_keys = self.quiet_keys()
        p.shown.connect(self._shown)
        p.hidden.connect(self._hidden)
        self.watcher = None
        import toasts as toasts_mod
        self.toasts = toasts_mod.Toasts(self, (self.panel._entry_pix,
                                               lambda e: self.panel._group_pix(e.get("key") or "", e)))
        self.svc = None
        self.sounds = 0
        self.restyles = 0
        import events as events_mod             # tile states by event (xfconf, NetworkManager, PipeWire)
        self.events = events_mod.Events(self)
        from nfua_common.qt import mode as qmode   # shell-wide dark / light ("shell" = the shell's mode)
        self._stop_mode = qmode.follow(app, self.restyle, which="shell")
        # the taskbar's position (any screen edge): live only with the library's watch(); without
        # it, the bar is read again each time the panel opens or a toast is placed
        self.bar_changes = 0
        self._bar_watch = taskbar_geom.watch(self._bar_changed)
        self.apply_look()                       # look keys (presets) before the first layout
        self._warm_up()
        self.refresh_bt()                       # Bluetooth tiles shown only with an adapter
        self.toasts.warm_up()
        self._arm_snooze()
        self._dnd_check()
        self.lockwatch = lockwatch.LockWatch(on_lock=self.bridge.locked.emit)
        import xwin as xwin_mod
        self._win_watch = xwin_mod.ActiveWindowWatcher(self._on_active_window_changed)
        self._toast_fs_timer = QTimer(interval=500, timeout=self._toast_fs_check)
        app.aboutToQuit.connect(self._close_lockwatch)

    def _close_lockwatch(self):
        if getattr(self, "_toast_fs_timer", None) is not None:
            self._toast_fs_timer.stop()
        if getattr(self, "_win_watch", None) is not None:
            self._win_watch.close()
            self._win_watch = None
        if getattr(self, "lockwatch", None) is not None:
            self.lockwatch.close()
            self.lockwatch = None

    def is_locked(self):
        """True while the session is locked or preparing for sleep."""
        if getattr(self, "lockwatch", None) is not None and self.lockwatch.is_locked():
            return True
        if paths.allow_test_switches():
            override = os.environ.get("NFUA_LOCK_STATE")
            if override is not None:
                return override.strip().lower() in ("1", "true", "yes", "on", "locked")
        return False

    def _game_in_front(self, fresh=False):
        if fresh:
            gameactive.clear_cache()
        try:
            return bool(gameactive.is_game_in_front(
                exclude_classes=("nfua-actioncenter",),
                max_age=0.0 if fresh else 0.25,
            ))
        except Exception:
            return False

    def _on_toasts_changed(self):
        if not self.toasts.shown:
            self._toast_fs_timer.stop()
        elif not self.settings.get("toasts_over_fullscreen") and not self._toast_fs_timer.isActive():
            self._toast_fs_timer.start()

    def _toast_fs_check(self):
        if not self.toasts.shown or self.settings.get("toasts_over_fullscreen"):
            self._toast_fs_timer.stop()
            return
        if self._game_in_front(fresh=True):
            self.toasts.hide_all()

    def _on_active_window_changed(self):
        if self.toasts.shown and not self.settings.get("toasts_over_fullscreen"):
            if self._game_in_front(fresh=True):
                self.toasts.hide_all()

    def _on_lock(self, _reason=""):
        """Close the panel, any open QMenus, and all toasts on session lock or sleep."""
        from PyQt6.QtWidgets import QMenu
        app = QApplication.instance()
        if app is not None:
            for _ in range(16):
                p = app.activePopupWidget()
                if p is None:
                    break
                try:
                    wh = p.windowHandle()
                    if wh is not None:
                        wh.setKeyboardGrabEnabled(False)
                        wh.setMouseGrabEnabled(False)
                except Exception:
                    pass
                p.releaseKeyboard()
                p.releaseMouse()
                p.close()
                p.hide()
            for w in list(app.topLevelWidgets()):
                if isinstance(w, QMenu) and w.isVisible():
                    w.close()
        if getattr(self, "_tray_menu", None) is not None:
            self._tray_menu.close()
        for m in self.panel.findChildren(QMenu):
            m.close()
        for t in getattr(self.toasts, "pool", []):
            for m in t.findChildren(QMenu):
                m.close()
        wh = self.panel.windowHandle()
        if wh is not None:
            wh.setKeyboardGrabEnabled(False)
            wh.setMouseGrabEnabled(False)
        self.panel.releaseKeyboard()
        self.panel.releaseMouse()
        self.panel.dismiss()
        self.toasts.hide_all()

    # ------------------------------------------------------------------ settings
    def _load_settings(self):
        s = dict(DEFAULTS)
        data = config.read(CONFIG)              # {} when missing or broken
        s.update(data)
        s["muted"] = [list(m) for m in s.get("muted") or [] if isinstance(m, (list, tuple)) and len(m) == 2]
        s["quiet"] = [list(m) for m in s.get("quiet") or [] if isinstance(m, (list, tuple)) and len(m) == 2]
        try:
            s["dnd_until"] = float(s.get("dnd_until") or 0)
        except (TypeError, ValueError):
            s["dnd_until"] = 0
        self._since = config.baseline(data, s)  # only what changes from here on is written
        return s

    def save_settings(self, force=()):
        """Write the keys that changed since the last save (and the keys in `force`, set on
        purpose even when equal to what we had); every other key stays as the file has it now
        (an outside --set while we run survives).  A broken file is replaced."""
        for k in force:
            self._since.pop(k, None)
        try:
            self._since = config.save_changes(CONFIG, self.settings, self._since, replace_broken=True)
        except (OSError, ValueError) as e:
            log(f"cannot save settings: {e}")

    def _collapsed(self, on):
        self.settings["collapsed"] = on
        self.save_settings()

    def _warm_up(self):
        """Create the native window and render text/glyphs once, so the first Meta+A is as
        fast as the others."""
        p = self.panel
        p.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        g = taskbar_geom.geometry()             # the screen it will open on (audit H-24)
        scr = (taskbar_geom.screen_for(g, QGuiApplication.screens()) if g else None) or QGuiApplication.primaryScreen()
        if scr:
            p.resize(p.width() if p.width() > 100 else 396, scr.availableGeometry().height())
        p.relayout()
        p.show()
        p.grab()
        p.hide()
        p.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        p.winId()

    # ------------------------------------------------------------------ notifications
    def start_watcher(self):
        from notifserver import Server
        self.watcher = Server(log=log)
        self.watcher.received.connect(self.on_notify)
        self.watcher.closed.connect(self.on_closed)
        self.watcher.ownerChanged.connect(self._server_changed)
        self.watcher.registered.connect(self._registered)
        if hasattr(self.watcher, "inhibitedChanged"):
            self.watcher.inhibitedChanged.connect(lambda: self.events.changed("focus"))
        self.watcher.register()

    def _registered(self, ok):
        if ok:
            log(f"notification server: we own org.freedesktop.Notifications as {self.watcher.owner}")

    def _server_changed(self, owner):
        log(f"notification server is now {owner or '(none)'}")

    def prune_switch_file(self, why):
        """Drop Seen-only entries of apps that are gone from notifyrc; mark kept ones (a real choice)
        Installed=false.  Returns the report (None: no file)."""
        try:
            rep = notifyprune.prune_file(NOTIFYRC, notifyprune.make_exists(), log=log)
        except Exception as ex:                 # never stop the daemon over this
            log(f"notifyrc prune failed: {ex!r}")
            return None
        if rep is not None:
            self.prunes.append({"why": why, **{k: v for k, v in rep.items() if v}})
            del self.prunes[:-20]
        return rep

    def on_notify(self, n):
        try:
            self._on_notify(n)
        except Exception as ex:             # one odd notification must never stop the daemon
            import traceback
            log("notification failed: " + "".join(traceback.format_exception(ex))[-1500:])

    def _on_notify(self, n):
        h = n["hints"]
        if h.get("transient") in (True, 1, b"\x01"):
            self.skipped += 1
            return
        desktop = str(h.get("desktop-entry") or "")
        hidden = _tray_hidden_apps()
        if desktop in hidden or n["app"] in hidden:
            self.skipped += 1
            return
        urg = h.get("urgency", 1)
        if isinstance(urg, (bytes, bytearray)):
            urg = urg[0] if urg else 1
        try:
            urg = int(urg)
        except (TypeError, ValueError):
            urg = 1
        if urg == 0 and not self.settings.get("keep_low_urgency", True):
            self.skipped += 1
            return
        key = desktop or n["app"] or "Notifications"
        if key not in self._apps_known:
            self._apps_known.add(key)
            self.prune_switch_file("new app " + key)
        if key in self.muted_keys():
            # turned off: keep it out of history and close its popup right away
            self.skipped += 1
            self.muted_hits += 1
            if self.watcher and n.get("owner") == self.watcher.owner:
                self.watcher.close_notification(n["nid"])
            return
        acts = n["actions"]
        actions = [[acts[i], acts[i + 1]] for i in range(0, len(acts) - 1, 2)]
        pid = h.get("sender-pid") or 0
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            pid = 0
        markup = True
        e = {"uid": self.store.new_uid(), "nid": n["nid"], "owner": n["owner"],
             "replaces": n["replaces"],
             "key": desktop or n["app"] or "Notifications", "app": n["app"] or desktop or "Notifications",
             "desktop": desktop, "icon": n["icon"] or "",
             "summary": store_mod.plain(n["summary"], markup=False)[:500],
             "body": store_mod.plain(n["body"], markup)[:4000],
             "actions": actions, "time": time.time(), "urgency": urg, "pid": pid,
             "image": "", "image_icon": ""}
        e["resident"] = bool(h.get("resident"))
        val = h.get("value")                       # progress (0..100), e.g. downloads
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            e["value"] = max(0, min(100, int(val)))
        e["links"] = store_mod.links(n["body"])
        self._take_image(e, h)
        self.store.add(e)
        self.received += 1
        self._changed()
        self._maybe_toast(e, h, n["replaces"])

    def _maybe_toast(self, e, h, replaces):
        """Show a toast unless the session is locked, the panel is open, focus assist is on,
        the app's popups are off in the switch file, a full-screen window is active, or it is low urgency."""
        if self.is_locked():
            self.toasts.suppressed += 1
            return
        if self.panel.isVisible():
            return
        if e["urgency"] < 2 and self.dnd_active():
            self.toasts.suppressed += 1
            self._focus_missed += 1
            return
        if e["key"] in self.quiet_keys() and e["urgency"] < 2:
            self.toasts.suppressed += 1            # delivered quietly: history only
            return
        if e["urgency"] == 0 and not self.settings.get("low_urgency_toasts"):
            return
        if e["key"] in _tray_popups_off() or e["app"] in _tray_popups_off():
            return
        if not self.settings.get("toasts_over_fullscreen") and self._game_in_front():
            self.toasts.suppressed += 1
            return
        if replaces:
            e = dict(e, replaced_nid=replaces)
        self.toasts.notify(e)
        if not h.get("suppress-sound"):
            self._play_sound(h, e)

    def _sound_cmd(self):
        override = os.environ.get("NFUA_AC_SOUND_CMD")
        if override:
            return [override]
        try:
            return apps.run_args("nfua-sound")
        except Exception:
            return None

    def _play_sound(self, h, entry=None):
        if h.get("suppress-sound") or self.dnd_active() or self.is_locked():
            return
        path = str(h.get("sound-file") or "")
        if path and os.path.isfile(path):
            self.sounds += 1
            tiles_mod.spawn(["pw-play", path])
            return
        name = str(h.get("sound-name") or "").strip()
        if not name:
            if entry and entry.get("replaced_nid") and "value" in entry:
                return
            cat = str(h.get("category") or "").lower()
            urg = entry.get("urgency", 1) if entry else 1
            name = "error" if urg == 2 or "error" in cat else ("exclamation" if "warn" in cat else "notification")
        cmd = self._sound_cmd()
        if cmd:
            argv = cmd + ["--play", name]
            if tiles_mod.STUB:
                self.sounds += 1
                tiles_mod.spawn(argv)
                return
            try:
                p = subprocess.Popen(
                    argv,
                    env=tiles_mod.child_env(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
                threading.Thread(target=p.wait, name="ac-sound-reap", daemon=True).start()
                self.sounds += 1
                return
            except OSError:
                pass
        if h.get("sound-name"):
            p = _sound_for(name)
            if p and os.path.isfile(p):
                self.sounds += 1
                tiles_mod.spawn(["pw-play", p])

    def _take_image(self, e, h):
        """Copy the notification's picture (avatar, preview) into our img/ folder, scaled,
        since apps delete their temp files and image-data exists only in the message."""
        img = None
        data = h.get("image-data") or h.get("image_data") or h.get("icon_data")
        path = h.get("image-path") or h.get("image_path") or ""
        try:
            if isinstance(data, (tuple, list)) and len(data) >= 7:
                w, hh, stride, alpha, bits, ch, raw = data[:7]
                raw = bytes(raw)
                if 0 < w <= 4096 and 0 < hh <= 4096 and stride * hh <= len(raw) and bits == 8 and ch in (3, 4):
                    fmt = QImage.Format.Format_RGBA8888 if alpha and ch == 4 else (
                        QImage.Format.Format_RGBX8888 if ch == 4 else QImage.Format.Format_RGB888)
                    img = QImage(raw, w, hh, stride, fmt).copy()
            elif isinstance(path, str) and path:
                p = path[7:] if path.startswith("file://") else path
                if p.startswith("/"):
                    if os.path.isfile(p) and os.path.getsize(p) < (64 << 20):
                        img = QImage(p)
                else:
                    e["image_icon"] = p           # an icon name
        except Exception as ex:
            log(f"picture skipped: {ex!r}")
            img = None
        if img is not None and not img.isNull():
            side = 96
            if img.width() > side or img.height() > side:
                img = img.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            name = f"{e['uid']}.png"
            if img.save(os.path.join(self.store.img_dir, name), "PNG"):
                e["image"] = name

    def on_closed(self, owner, nid, reason):
        if reason != 3:                           # expired / dismissed popups stay in history
            return
        e = self.store.find_nid(owner, nid)
        if e is not None:
            self.toasts.remove(e["uid"])
            self.store.remove(e["uid"])
            self._changed()

    def _changed(self):
        self._save_timer.start()
        self._update_tray()
        self._publish()
        if self.panel.isVisible():
            self.panel.relayout()

    def _save(self):
        if self.store.dirty:
            try:
                self.store.save()
            except OSError as e:
                log(f"cannot save history: {e}")

    def _publish(self):
        if self.svc:
            self.svc.update(Unseen=self.unseen(), Total=self.store.visible_count(),
                            FocusAssist=self.dnd_active(), Visible=self.panel.isVisible())

    def unseen(self):
        s = self.settings.get("seen_uid", 0)
        now = time.time()
        return sum(1 for e in self.store.entries if e["uid"] > s and e.get("snooze_until", 0) <= now)

    # ------------------------------------------------------------------ panel actions
    def _entry_alive(self, e):
        return bool(self.watcher and e.get("owner") and e.get("owner") == self.watcher.owner)

    def activate_entry(self, uid):
        if uid < 0:                                # our own toast (focus assist summary)
            self.show()
            return
        e = self.store.get(uid)
        if e is None:
            return
        self.panel.close()
        before = self._active()
        has_default = any(a[0] == "default" for a in e.get("actions", []))
        if has_default and self._entry_alive(e):
            self.watcher.invoke_action(e["nid"], "default")
            self.invoked.append([e["nid"], "default"])
        elif self._entry_alive(e) and not e.get("resident"):
            # no default action: the click still takes the card away, so tell the app (reason 2)
            # instead of leaving its notification open for ever (Phone Link, 2026-11-20)
            self.watcher.close_notification(e["nid"])
        QTimer.singleShot(350, lambda: self._focus_app(e, before))
        self.store.remove(uid)
        self._changed()

    def action_entry(self, uid, key):
        e = self.store.get(uid)
        if e is None:
            return
        self.panel.close()
        if self._entry_alive(e):
            self.watcher.invoke_action(e["nid"], key)
            self.invoked.append([e["nid"], key])
        self.store.remove(uid)
        self._changed()

    def _active(self):
        try:
            import xwin
            return xwin.active_window()
        except (OSError, AttributeError):
            return 0

    def _focus_app(self, e, before):
        """After a click: if the app did not come forward by itself, bring its window up,
        or start it when it has a desktop entry and no window."""
        try:
            import xwin
            now = xwin.active_window()
            if now and now != before:
                return
            names = [e.get("desktop", ""), e.get("desktop", "").rsplit(".", 1)[-1], e.get("app", "")]
            w = xwin.find_app_window(e.get("pid", 0), names)
            if w:
                from nfua_common import x11
                x11.activate(w)
                return
        except (OSError, AttributeError):
            pass
        if e.get("desktop") and not tiles_mod.STUB:
            _launch_desktop(e["desktop"])

    def _close_in_server(self, entries):
        """Tell the apps their notifications were dismissed (NotificationClosed reason 2)."""
        if not self.watcher:
            return
        for e in entries:
            if self._entry_alive(e):
                self.watcher.close_notification(e["nid"])

    def _trashed(self, gone):
        """Dismissed notifications can be brought back for a few seconds ("Undo"); the apps
        are told only when that time is over.  CRITICAL ones (a ringing alarm or timer) are closed
        in the server AT ONCE (NotificationClosed reason 2: the app stops its sound) and cannot be
        brought back (the usual rule for alarm / reminder toasts)."""
        crit = [e for e in gone if e.get("urgency") == 2]
        if crit:
            self._close_in_server(crit)
            ids = {id(e) for e in crit}
            for e in crit:
                self.store._drop_image(e)
            self.store.trash = [e for e in self.store.trash if id(e) not in ids]
            gone = [e for e in gone if id(e) not in ids]
            self.closed_now = getattr(self, "closed_now", 0) + len(crit)
        self._undo_close = list(gone)
        self.panel.undo_n = len(self.store.trash)
        if self.store.trash:
            self._undo_timer.start()
        self._changed()

    def dismiss_entry(self, uid):
        e = self.store.get(uid)
        if e is None:
            return
        self._undo_expire()
        self.toasts.remove(uid)
        self.store.remove(uid, keep=True)
        self._trashed([e])

    def dismiss_group(self, key):
        self._undo_expire()
        gone = self.store.remove_group(key, keep=True)
        self.toasts.remove_key(key)
        self._trashed(gone)

    def clear_all(self):
        self._undo_expire()
        gone = [e for e in self.store.entries if e.get("snooze_until", 0) <= time.time()]
        for e in gone:                             # reminders set for later are kept
            self.store.remove(e["uid"], keep=True)
        self.toasts.hide_all()
        self._trashed(gone)

    def undo(self):
        self._undo_timer.stop()
        back = self.store.undo()
        self._undo_close = []
        self.panel.undo_n = 0
        self.undone = getattr(self, "undone", 0) + len(back)
        self._changed()
        self.panel.update()

    def _undo_expire(self):
        """The undo time is over: the dismissed batch is gone for good."""
        self._undo_timer.stop()
        if self._undo_close:
            self._close_in_server(self._undo_close)
        self._undo_close = []
        self.store.purge_trash()
        if self.panel.undo_n:
            self.panel.undo_n = 0
            self.panel.update()

    # ------------------------------------------------------------------ remind me later
    def snooze_entry(self, uid, until):
        if self.store.snooze(uid, until) is None:
            return
        self.toasts.remove(uid)
        self._arm_snooze()
        self._changed()

    def _arm_snooze(self):
        nxt = min((e["snooze_until"] for e in self.store.entries if e.get("snooze_until", 0) > 0), default=0)
        if nxt:
            self._snooze_timer.start(int(max(0.05, min(600.0, nxt - time.time())) * 1000))
        else:
            self._snooze_timer.stop()

    def _snooze_due(self):
        due = self.store.wake_due()
        for e in due:
            e["uid"] = self.store.new_uid()        # counts as new (badge), shows as a toast again
            self.reminded = getattr(self, "reminded", 0) + 1
            self._maybe_toast(e, {}, 0)
        if due:
            self._changed()
        self._arm_snooze()

    # ------------------------------------------------------------------ quiet sources
    def quiet_keys(self):
        return {m[0] for m in self.settings.get("quiet", []) if m}

    def quiet_source(self, key, app, on=True):
        lst = [m for m in self.settings.get("quiet", []) if m and m[0] != key]
        if on:
            lst.append([key, app or key])
            self.toasts.remove_key(key)
        self.settings["quiet"] = lst
        self.save_settings()
        self.panel.quiet_keys = self.quiet_keys()

    # ------------------------------------------------------------------ turned-off sources
    def muted_keys(self):
        return {m[0] for m in self.settings.get("muted", []) if m}

    def mute_source(self, key, app):
        """Turn an app off: kept out of the history, popups closed at once (own `muted` list)."""
        if key not in self.muted_keys():
            self.settings.setdefault("muted", []).append([key, app or key])
            self.save_settings()
        self.dismiss_group(key)          # its notifications go too
        self._publish()

    def unmute_source(self, key):
        self.settings["muted"] = [m for m in self.settings.get("muted", []) if m and m[0] != key]
        self.save_settings()
        if key in _tray_apps_off():
            _clear_tray_app(key)

    def muted_list(self):
        """[(key, name)]: ours plus apps turned off in the switch file (read only)."""
        out = {m[0]: m[1] for m in self.settings.get("muted", []) if m}
        for k in _tray_apps_off():
            out.setdefault(k, _desktop_name(k) or k)
        return sorted(out.items(), key=lambda kv: kv[1].casefold())

    def manage_menu(self, gpos):
        """The gear: turned-off and quiet apps, focus assist timers, a few switches."""
        from PyQt6.QtWidgets import QMenu
        from panel import MENU_STYLE, Panel
        m = QMenu(self.panel)
        m.setStyleSheet(MENU_STYLE)
        off = m.addMenu("Turned-off apps")
        off.setStyleSheet(MENU_STYLE)
        lst = self.muted_list()
        if not lst:
            off.addAction("None").setEnabled(False)
        for key, name in lst:
            off.addAction(look.amp(f"Turn on {name}"), lambda k=key: self.unmute_source(k))
        qm = m.addMenu("Quiet apps")
        qm.setStyleSheet(MENU_STYLE)
        quiet = self.settings.get("quiet", [])
        if not quiet:
            qm.addAction("None").setEnabled(False)
        for key, name in quiet:
            qm.addAction(look.amp(f"Show toasts from {name} again"),
                         lambda k=key, n=name: self.quiet_source(k, n, False))
        fm = m.addMenu("Focus assist")
        fm.setStyleSheet(MENU_STYLE)
        for label, until in Panel.focus_choices():
            fm.addAction(label, lambda u=until: self.focus_until(u))
        fm.addSeparator()
        a = fm.addAction("Until I turn it off", lambda: (self.set_dnd(True), self.refresh_tiles(only={"dnd"})))
        a = fm.addAction("Off", lambda: (self.set_dnd(False), self.refresh_tiles(only={"dnd"})))
        a.setEnabled(bool(self.settings.get("dnd")))
        n = len(self.store.snoozed())
        if n:
            m.addAction(f"Show {n} reminder" + ("s" if n != 1 else "") + " now", self.wake_all)
        m.addSeparator()
        for key, label in (("toasts_over_fullscreen", "Toasts over full-screen windows"),
                           ("low_urgency_toasts", "Toasts for low-priority notifications")):
            a = m.addAction(label, lambda k=key: (self.settings.__setitem__(k, not self.settings.get(k)),
                                                  self.save_settings()))
            a.setCheckable(True)
            a.setChecked(bool(self.settings.get(key)))
        m.addAction("Edit quick actions", self.panel.toggle_edit)
        m.addAction("Notification settings", self.open_notification_settings)
        m.addAction("Task Manager", lambda: self.open_task_manager("processes"))
        self.panel._menu_open = True
        try:
            m.exec(gpos)
        finally:
            self.panel._menu_open = False
            m.deleteLater()

    def wake_all(self):
        for e in self.store.snoozed():
            e["snooze_until"] = time.time() - 1
        self._snooze_due()

    # ------------------------------------------------------------------ do not disturb
    def dnd_active(self):
        """Our switch, an app's Inhibit() on our server, or a focus assist hold (Game Mode)."""
        return bool(self.settings.get("dnd") or self.focus_holds()
                    or (self.watcher and self.watcher.inhibited()))

    def focus_holds(self):
        """The `who` of every HoldFocusAssist() (dbus_service); never stored in settings."""
        return self.svc.hold_names() if self.svc else []

    def _holds_changed(self, was_held):
        was = bool(self.settings.get("dnd") or was_held or (self.watcher and self.watcher.inhibited()))
        self.events.changed("focus")
        self._focus_edge(was)
        self._update_tray()
        self._publish()
        self.refresh_tiles(only={"dnd"})

    def set_dnd(self, on, until=0):
        """The user's own focus assist setting (holds and Inhibit() never write it)."""
        was = self.dnd_active()
        self.settings["dnd"] = bool(on)
        self.settings["dnd_until"] = float(until) if on else 0
        self.save_settings()
        self.events.changed("focus")
        if on:
            self.toasts.hide_all()
        self._focus_edge(was)
        self._dnd_check()
        if hasattr(self, "all_tiles") and "dnd" in self.all_tiles:
            self.refresh_tiles(only={"dnd"}, volume=False)
        self._update_tray()
        self._publish()

    def toggle_dnd(self):
        """Immediate Focus Assist toggle (middle-click, D-Bus ToggleFocusAssist, hotkey)."""
        self.set_dnd(not self.settings.get("dnd"))
        return self.dnd_active()

    # ------------------------------------------------------------------ Keep Awake (Caffeine)
    def set_awake(self, on, until=0.0):
        """Temporarily inhibit sleep and screen blanking without altering Power Options."""
        if on:
            self.caffeine.start(until)
        else:
            self.caffeine.stop()
        self.panel.awake = self.caffeine.active
        self.panel.awake_until = self.caffeine.until
        self._awake_check()
        self.panel.update()

    def toggle_awake(self):
        self.set_awake(not self.caffeine.active)
        return self.caffeine.active

    def awake_until(self, until):
        if until < 0:
            self.set_awake(False)
        else:
            self.set_awake(True, float(until))

    def _awake_check(self):
        if not (self.caffeine.active and self.caffeine.until > 0):
            self._awake_timer.stop()
            return
        left = self.caffeine.until - time.time()
        if left <= 0:
            self.set_awake(False)
        else:
            self._awake_timer.start(int(min(left, 600.0) * 1000) + 50)

    def _focus_edge(self, was):
        """Effective focus assist went on: start counting; went off: one summary toast."""
        now = self.dnd_active()
        if now and not was:
            self.toasts.hide_all()
            self._focus_missed = 0
        elif was and not now and self._focus_missed:
            n, self._focus_missed = self._focus_missed, 0
            if (not self.panel.isVisible() and not self.is_locked()
                    and (self.settings.get("toasts_over_fullscreen") or not self._game_in_front())):
                self.toasts.notify({"uid": -2, "key": "nfua-actioncenter", "app": "Notification Center",
                                    "summary": "Focus assist is off",
                                    "body": f"{n} notification" + ("s" if n != 1 else "") + " arrived while it was on.",
                                    "actions": [], "urgency": 1, "image": "", "image_icon": "",
                                    "icon": "nfua-actioncenter"})

    def focus_until(self, until):
        """Focus assist with a timer (tile right-click, gear menu)."""
        self.set_dnd(True, until)
        self.refresh_tiles(only={"dnd"})

    def _dnd_check(self):
        until = self.settings.get("dnd_until") or 0
        if not (self.settings.get("dnd") and until):
            self._dnd_timer.stop()
            return
        left = until - time.time()
        if left <= 0:
            self.set_dnd(False)
            self.refresh_tiles(only={"dnd"})
        else:
            self._dnd_timer.start(int(min(left, 600.0) * 1000) + 50)

    # ------------------------------------------------------------------ tiles
    def _in_pool(self, fn, cb, *args):
        fut = self.pool.submit(fn, *args)

        def done(f):
            try:
                r = f.result()
            except Exception as ex:      # a broken tile must not take the daemon down
                log(f"tile error: {ex!r}")
                r = None
            if not self._quitting:
                self.bridge.done.emit(cb, r)
        fut.add_done_callback(done)

    def refresh_volume(self):
        self._in_pool(tiles_mod.read_volume, self._volume_state)

    def refresh_tiles(self, only=None, volume=True):
        for t in self.tiles:
            if only and t.id not in only:
                continue
            if t.id in self._tile_busy:
                continue
            if t.threaded:
                self._in_pool(t.read, lambda st, tid=t.id: self._tile_state(tid, st))
            else:
                try:
                    self._tile_state(t.id, t.read())
                except Exception as ex:
                    log(f"tile {t.id} read error: {ex!r}")
        if volume:
            self.refresh_volume()

    def _tile_state(self, tid, st):
        if st is None or tid in self._tile_busy:
            return
        prev = self.panel.tile_states.get(tid)
        if prev != st:
            self.panel.tile_states[tid] = st
            if tid in ("network", "wifi") and (prev or {}).get("icon") != st.get("icon"):
                self.panel.relayout()
            else:
                self.panel.update()

    def _volume_state(self, v):
        if self.panel._drag == ("vol",) or self._vol_busy or self._vol_pending is not None:
            return
        if v != self.panel.volume:
            self.panel.volume = v
            self.panel.update()

    def tile_clicked(self, tid):
        t = next((t for t in self.tiles if t.id == tid), None)
        if t is None or tid in self._tile_busy:
            return
        cur = (self.panel.tile_states.get(tid) or {}).get("on")
        if t.close_first:
            self.panel.close()
            QTimer.singleShot(250, lambda: self._run_tile(t, cur))
            return
        if getattr(t, "pane", False):             # Connect: the pane opens inside the panel
            self.panel.connect_open = not self.panel.connect_open
            if self.panel.connect_open:
                self.panel.make_room("connect")
            self.panel.hover = None
            self.panel.relayout()
            if self.panel.connect_open:
                self.refresh_bt()
            return
        if getattr(t, "opens", False):            # lit by its state, a click opens a page
            self.panel.close()
            self._run_tile(t, cur)
            return
        if t.toggle and cur is not None:          # answer at once, confirm with a re-read
            st = dict(self.panel.tile_states.get(tid) or t.state(None))
            st["on"] = not cur
            st["icon"] = t.icon if st["on"] or not t.icon_off else t.icon_off
            self.panel.tile_states[tid] = st
            self.panel.update()
        if not t.toggle:
            self.panel.close()
        self._run_tile(t, cur)

    def _run_tile(self, t, cur):
        def after(st, t=t):
            self._tile_busy.discard(t.id)
            if st is not None:
                self._tile_state(t.id, st)
                if t.id == "airplane":
                    self.refresh_tiles(only={"wifi", "network"}, volume=False)
            else:                                 # changes land asynchronously (xfwm4)
                for ms in (300, 1200):
                    QTimer.singleShot(ms, lambda t=t: self.refresh_tiles(only={t.id}))
        self._tile_busy.add(t.id)
        if t.threaded:
            self._in_pool(t.activate, after, cur)
        else:
            try:
                r = t.activate(cur)
            except Exception as ex:
                log(f"tile {t.id} error: {ex!r}")
                r = None
            after(r)

    def _tiles_edited(self, order):
        self.tiles = list(self.panel.tiles)
        self.settings["tiles"] = order
        self.save_settings()
        self.refresh_tiles()

    def _open_link(self, url):
        if url.startswith(("http://", "https://")):
            self.panel.close()
            tiles_mod.spawn(["xdg-open", url])

    # ------------------------------------------------------------------ dark / light
    def _bar_changed(self, _g=None):
        self.bar_changes += 1
        self.panel.reposition()
        if self.toasts.shown:
            self.toasts._place()

    def restyle(self, colours, mode):
        """qmode.follow's callback: the open panel, showing toasts and the tray glyph change at
        once; nothing else (history, selection, filter, toasts' timers) is touched."""
        look.apply(mode)
        self.restyles += 1
        self.panel.update()
        for t in getattr(self.toasts, "shown", []) if hasattr(self, "toasts") else []:
            t.update()
        self._tray_key = None
        self._update_tray()
        if getattr(self, "_tray_menu", None) is not None:
            self._style_tray_menu()

    # ------------------------------------------------------------------ outside settings
    def status(self):
        st = {"visible": self.panel.isVisible(), "unseen": self.unseen(), "entries": self.store.count()}
        st.update(theme.status_fields("shell", has_light=True))
        return st

    def set_option(self, key, v):
        """cli.serve_hook's apply(key, value): the value is checked already (options.KEYS);
        applied through the same methods the panel's menus use."""
        if key in ("toast_ms", "keep_low_urgency", "toasts_over_fullscreen", "low_urgency_toasts"):
            self.settings[key] = v
            self.save_settings(force=(key,))
        elif key == "tray_icon":
            self.settings[key] = v
            self.save_settings(force=(key,))
            if v and self.tray is None and os.environ.get("NFUA_AC_NO_TRAY") != "1":
                self.make_tray()
            elif self.tray is not None:
                self.tray.set_visible(v)
        elif key in options_mod.LOOK_KEYS:
            self.settings[key] = v
            self.save_settings(force=(key,))
            self.apply_look()
        elif key == "tiles":
            self.panel.edit_tiles = False
            self.panel.tiles = [self.all_tiles[i] for i in v if i in self.all_tiles]
            self._tiles_edited(v)
            self.panel.relayout()
        elif key == "muted":
            want = {k: n for k, n in v}
            for k in [m[0] for m in self.settings.get("muted", []) if m and m[0] not in want]:
                self.unmute_source(k)
            for k, n in v:
                if k not in self.muted_keys():
                    self.mute_source(k, n)
        elif key == "quiet":
            want = {k: n for k, n in v}
            for k, n in [tuple(m) for m in self.settings.get("quiet", []) if m and m[0] not in want]:
                self.quiet_source(k, n, False)
            for k, n in v:
                if k not in self.quiet_keys():
                    self.quiet_source(k, n, True)
        elif key == "focus_assist":
            if v["on"] and v["until"]:
                self.focus_until(v["until"])
            else:
                self.set_dnd(v["on"])
                self.refresh_tiles(only={"dnd"})

    def apply_look(self):
        """The look keys (panel width, tile grid, accent on tiles, toast corner) onto the panel and
        the toasts; live, also while the panel is open."""
        import panel as panel_mod
        s = self.settings
        panel_mod.set_look(width=s.get("panel_width", 396), cols=s.get("tile_columns", 4),
                           tile_h=s.get("tile_height", 58), accent_tiles=s.get("accent_tiles", True))
        self.toasts.corner = s.get("toast_corner", "auto")
        p = self.panel
        if p.isVisible() and p.width() != panel_mod.WIDTH:
            p.place()
        p.relayout()
        self.toasts.restack()

    def open_notification_settings(self):
        self.panel.close()
        tiles_mod.spawn(tiles_mod.NOTIFY_SETTINGS)

    def tile_settings(self, tid):
        t = next((t for t in self.tiles if t.id == tid), None)
        if t and t.settings:
            self.panel.close()
            tiles_mod.spawn(t.settings)

    def volume_changed(self, v):
        self._vol_pending = v
        self._vol_kick()

    def _vol_kick(self):
        if self._vol_busy or self._vol_pending is None:
            return
        v, self._vol_pending = self._vol_pending, None
        self._vol_busy = True

        def done(_):
            self._vol_busy = False
            self._vol_kick()
        self._in_pool(tiles_mod.set_volume, done, v)

    def mute_toggled(self):
        vol = self.panel.volume
        if not vol:
            return
        self.panel.volume = (vol[0], not vol[1])
        self.panel.update()
        self._in_pool(tiles_mod.set_mute, lambda _: None, not vol[1])

    # ------------------------------------------------------------------ brightness
    def refresh_brightness(self, fresh=False):
        t = self.all_tiles.get("brightness")
        if t is None or self._bri_busy or self._bri_pending is not None or self.panel._drag == ("bri",):
            return
        self._in_pool(lambda: t.value(fresh), self._bri_state)

    def _bri_state(self, v):
        if v is None or self._bri_busy or self._bri_pending is not None or self.panel._drag == ("bri",):
            return
        if v != self.panel.brightness:
            self.panel.brightness = int(v)
            self.panel.update()

    def brightness_changed(self, pct):
        self._bri_pending = int(pct)
        self._bri_kick()

    def _bri_kick(self):
        """One DDC write at a time (each takes ~0.1-0.3 s); only the newest value is sent."""
        if self._bri_busy or self._bri_pending is None:
            return
        v, self._bri_pending = self._bri_pending, None
        self._bri_busy = True

        def done(_):
            self._bri_busy = False
            self._bri_kick()
        self._in_pool(self.all_tiles["brightness"].set_value, done, v)

    def brightness_toggled(self):
        """Click on the sun: the Alt+Q toggle (100 % / 60 %)."""
        t = self.all_tiles["brightness"]
        b = self.panel.brightness
        if b is not None:
            self.panel.brightness = 60 if b > 80 else 100
            self.panel.update()
        self._in_pool(t.activate, lambda _: QTimer.singleShot(1500, lambda: self.refresh_brightness(True)), None)

    # ------------------------------------------------------------------ Bluetooth (Connect pane)
    def bt_read(self, st):
        """Called by the Bluetooth tile's read in a worker thread: hand the state to the GUI thread."""
        if not self._quitting:
            self.bridge.done.emit(self._bt_state, st)

    def refresh_bt(self):
        import bluetooth
        self._in_pool(bluetooth.state, self._bt_state)

    def _bt_state(self, st):
        if not isinstance(st, dict):
            return
        p = self.panel
        old = p.bt
        p.bt = st
        if p.connect_open and p.mixer_open:   # the pane shows only now (first read): the last opened stays
            p.make_room(p.last_pane)
        live = {d["path"] for d in st.get("devices", [])}
        p.bt_busy = {k: v for k, v in p.bt_busy.items() if k in live}
        if old is None or old.get("present") != st.get("present") or old.get("powered") != st.get("powered") \
                or len(old.get("devices", [])) != len(st.get("devices", [])):
            if old is not None and old.get("present") != st.get("present"):
                log(f"bluetooth: {'adapter found' if st.get('present') else 'no adapter'}")
            p.relayout()                      # tiles and the pane change size
        elif old != st:
            p.update()

    def bt_device(self, path, want):
        import bluetooth

        def work():
            try:
                (bluetooth.connect if want else bluetooth.disconnect)(path)
                return None
            except Exception as e:            # GLib.Error, Refused
                msg = str(e).rsplit(":", 1)[-1].strip() or "failed"
                log(f"bluetooth {'connect' if want else 'disconnect'} {path}: {e}")
                return "error:" + ("Couldn't connect" if want else "Couldn't disconnect") + " (" + msg + ")"

        def done(err):
            if err:
                self.panel.bt_busy[path] = err
            else:
                self.panel.bt_busy.pop(path, None)
            self.panel.update()
            self.refresh_bt()
        self._in_pool(work, done)

    def bt_power(self, on):
        t = self.all_tiles.get("bluetooth")
        if t is None:
            return

        def done(st):
            self.refresh_tiles(only={"bluetooth"}, volume=False)
            self.refresh_bt()
        self._in_pool(t.activate, done, not on)

    def bt_pair(self):
        """"Pair a new device": Devices and Printers (nfua-devices) does the pairing."""
        args = tiles_mod.devices_args()
        self.panel.close()
        if args:
            tiles_mod.spawn(args)
        else:
            log("bluetooth: Pair a new device: nfua-devices is not installed")

    # ------------------------------------------------------------------ mixer
    def refresh_mixer(self):
        if not self.panel.mixer_open or self._app_busy or self._app_pending:
            return
        import audio
        self._in_pool(audio.snapshot, self._mixer_state)

    def _mixer_state(self, snap):
        p = self.panel
        if not snap or (p._drag and p._drag[0] == "appvol") or self._app_busy or self._app_pending:
            return
        if snap != p.mixer:
            p.mixer = snap
            p.relayout()

    def app_volume_changed(self, idx, v):
        self._app_pending[idx] = v
        self._app_kick()

    def _app_kick(self):
        if self._app_busy or not self._app_pending:
            return
        idx, v = self._app_pending.popitem()
        self._app_busy = True
        import audio

        def done(_):
            self._app_busy = False
            self._app_kick()
        self._in_pool(audio.set_app_volume, done, idx, v)

    def app_mute_toggled(self, idx):
        import audio
        a = next((a for a in self.panel.mixer.get("apps", []) if a["id"] == idx), None)
        if a is not None:
            self._in_pool(audio.set_app_mute, lambda _: None, idx, bool(a.get("muted")))

    def sink_chosen(self, name):
        import audio

        def done(_):
            self.refresh_mixer()
            self._in_pool(tiles_mod.read_volume, self._volume_state)
        self._in_pool(audio.set_default_sink, done, name)

    # ------------------------------------------------------------------ now playing
    def refresh_media(self):
        import media
        self._in_pool(media.players, self._media_state)

    def _media_state(self, players):
        p = self.panel
        m = players[0] if players else None
        if m != p.media:
            had = bool(p.media)
            p.media = m
            if bool(m) != had:
                p.relayout()
            else:
                p.update()
        art = (m or {}).get("art") or ""
        if art != self._media_art:
            self._media_art = art
            if art:
                import media
                self._in_pool(media.art_file, lambda path, a=art: p.set_media_art(path or "")
                              if a == self._media_art else None, art)
            else:
                p.set_media_art("")

    def media_command(self, what):
        import media
        m = self.panel.media
        if not m:
            return
        if what == "Raise":
            self.panel.close()
        self._in_pool(media.command, lambda _: QTimer.singleShot(350, self.refresh_media), m["bus"], what)

    # ------------------------------------------------------------------ Task Manager / Search
    def refresh_load(self):
        def got(g):
            if isinstance(g, dict) and g and g != self.panel.load:
                self.panel.load = g
                self.panel.update()
        self._in_pool(tiles_mod.system_load, got)

    def open_task_manager(self, tab="performance"):
        self.panel.close()
        tiles_mod.spawn(tiles_mod.app_cmd("nfua-taskmgr", "--show", tab))

    def search_pc(self, text):
        """The typed filter goes to Search (Win+S flyout) as its query."""
        text = (text or "").strip()[:200]
        self.panel.close()
        tiles_mod.spawn(tiles_mod.app_cmd("nfua-search", *(["--query", text] if text else ["--show"])))

    # ------------------------------------------------------------------ room climate
    def refresh_glance(self):
        if time.time() - self._glance_at < 60:
            return
        self._glance_at = time.time()

        def got(g):
            if isinstance(g, dict) and g != self.panel.glance:
                self.panel.glance = g
                self.panel.update()
        self._in_pool(tiles_mod.home_glance, got)

    def _poll_open(self):
        if self.panel.isVisible():
            # tiles, volume and mixer follow events (events.py); these have none
            self._polls = getattr(self, "_polls", 0) + 1
            if self._polls % 3 == 0:             # night light: the schedule can switch it (6 s)
                self.refresh_tiles(only={"nightlight"}, volume=False)
            self.refresh_media()
            self.refresh_glance()
            self.refresh_load()
            if self.caffeine.active and self.caffeine.until > 0:
                self.panel.update()
        else:
            self._poll.stop()

    # ------------------------------------------------------------------ show / hide
    def show(self):
        self.t_request = time.perf_counter()
        if self.is_locked():
            return False
        if self.panel.isVisible():
            self.panel.raise_()
            return True
        self.toasts.hide_all()               # as in the classic look: the panel takes over
        self.panel.open()
        return True

    def toggle(self, from_tray=False):
        if self.panel.isVisible():
            self.panel.dismiss()
            return True
        elif self.is_locked():
            return False
        elif from_tray and time.monotonic() - self.panel.outside_closed_at < 0.3:
            return False        # the click on the tray icon itself just closed the panel (popup grab)
        else:
            return self.show()

    def _shown(self):
        if self.t_request:
            self.open_ms = (self.open_ms + [round((time.perf_counter() - self.t_request) * 1000, 1)])[-50:]
        # everything slower than painting happens after the first frame
        QTimer.singleShot(0, self._after_open)

    def _after_open(self):
        if not self.panel.isVisible():         # closed again before this ran
            return
        if self.store.entries:
            top = self.store.entries[-1]["uid"]
            if top != self.settings.get("seen_uid"):
                self.settings["seen_uid"] = top
                self.save_settings()
        self._update_tray()
        self._publish()
        self.refresh_tiles()
        self.refresh_media()
        self.refresh_mixer()
        self.refresh_brightness()
        self.refresh_glance()
        self.refresh_load()
        self.refresh_bt()
        self.events.panel_open(True)
        self._poll.start()

    def _hidden(self):
        self._poll.stop()
        self.events.panel_open(False)
        self._publish()

    # ------------------------------------------------------------------ tray
    def make_tray(self):
        """Own tray icon (setting tray_icon): nfua_common's TrayIcon, rebuilt when the tray
        host (org.kde.StatusNotifierWatcher, a wire name) comes back after a taskbar restart."""
        if not self.settings.get("tray_icon") or self._quitting:
            return
        from PyQt6.QtWidgets import QMenu
        if self._tray_menu is None:
            from panel import MENU_STYLE
            m = QMenu()
            m.setStyleSheet(MENU_STYLE)
            m.addAction("Open Notification Center", self.toggle)
            self._dnd_action = m.addAction("Focus assist", lambda: (self.set_dnd(not self.settings.get("dnd")),
                                                                     self.refresh_tiles(only={"dnd"})))
            self._dnd_action.setCheckable(True)
            m.addAction("Clear all notifications", self.clear_all)
            self._muted_menu = m.addMenu("Turned-off apps")
            self._muted_menu.setStyleSheet(MENU_STYLE)
            m.addSeparator()
            m.addAction("Quit", self.quit)
            m.aboutToShow.connect(self._style_tray_menu)
            m.aboutToShow.connect(lambda: self._dnd_action.setChecked(self.dnd_active()))
            m.aboutToShow.connect(self._fill_muted_menu)
            self._tray_menu = m
        self.tray = TrayIcon(self._tray_pixmaps, self._tray_tip, self._tray_menu,
                             on_click=self._tray_clicked, on_middle_click=self.toggle_dnd, parent=self.app)
        if self.tray.tray is None:
            log("no system tray yet")

    def _style_tray_menu(self):
        """The tray menu is built once: it takes the current mode's style whenever it opens and at
        every live Dark <-> Light switch (it kept the first mode's colours)."""
        import panel
        if self._tray_menu is not None:
            self._tray_menu.setStyleSheet(panel.MENU_STYLE)
            self._muted_menu.setStyleSheet(panel.MENU_STYLE)

    def _fill_muted_menu(self):
        mm = self._muted_menu
        mm.clear()
        muted = self.settings.get("muted", [])
        if not muted:
            a = mm.addAction("None")
            a.setEnabled(False)
        for key, app in muted:
            mm.addAction(look.amp(f"Turn on {app}"), lambda k=key: self.unmute_source(k))

    def _tray_clicked(self):
        self.t_request = time.perf_counter()
        self.toggle(from_tray=True)

    def _tray_state(self):
        return (self.unseen() if not self.panel.isVisible() else 0), self.dnd_active()

    def _tray_pixmaps(self):
        n, dnd = self._tray_state()
        return tray_icon(n, dnd)

    def _tray_tip(self):
        n, dnd = self._tray_state()
        tip = "Notification Center"
        if n:
            tip += f"\n{n} new notification" + ("s" if n != 1 else "")
        elif not self.store.entries:
            tip += "\nNo new notifications"
        if dnd:
            tip += "\nFocus assist is on"
        return tip

    def _update_tray(self):
        if self.tray is None:
            return
        n, dnd = self._tray_state()
        key = (min(n, 10), dnd, bool(n) or bool(self.store.entries))
        if key == self._tray_key:               # a rebuilt icon draws itself afresh
            return
        self._tray_key = key
        self.tray.refresh()

    # ------------------------------------------------------------------ stats / exit
    def stats(self):
        p = self.panel
        rows = [[r.kind, r.key, r.title if r.kind != "group" else r.app, r.y, r.h,
                 r.entry["uid"] if r.kind == "card" else 0] for r in p.rows]

        def rc(r):
            return list(r.getRect())
        lt = p.list_top()
        geom = {"top": p.top(), "head_y": p.bottom_h(), "list_top": lt, "view": rc(p.view_rect()),
                "awake": rc(p._awake_rect()), "awake_drop": rc(p._awake_drop_rect()),
                "tiles": {(t.id if t else "+"): rc(r) for t, r in p._tile_rects()},
                "collapse": rc(p._collapse_rect()), "edit": rc(p._edit_rect()), "clear": rc(p._clear_rect()), "undo_link": rc(p._undo_rect()), "manage": rc(p._manage_rect()),
                "load": rc(p._load_rect()) if p.load else None, "searchpc": rc(p._searchpc_rect()),
                "sun": rc(p._sun_rect()), "bri": rc(p._bri_track()), "speaker": rc(p._speaker_rect()),
                "vol": rc(p._track_rect()), "mixchev": rc(p._mixchev_rect()),
                "media": rc(p._media_rect()) if p.media_on() else None,
                "media_btns": {n: rc(r) for n, r in p._media_buttons()} if p.media_on() else {},
                "mixer": [[k, (d.get("name") if k == "sink" else d.get("id")) if isinstance(d, dict) else d, rc(r)]
                          for k, d, r in p._mixer_rects()],
                "connect": [[k, d.get("path") if isinstance(d, dict) else d, rc(r)] for k, d, r in p._connect_rects()],
                "connect_btns": {d["path"]: rc(p._bt_btn_rect(r)) for k, d, r in p._connect_rects() if k == "dev"},
                "cards": {str(r.entry["uid"]): rc(p.card_rect(r)) for r in p.rows if r.kind == "card"},
                "more": {r.key: [8, lt + r.y, p.card_w(), r.h] for r in p.rows if r.kind == "more"},
                "groups": {r.key: [8, lt + r.y, p.card_w(), r.h] for r in p.rows if r.kind == "group"}}
        return {"pid": os.getpid(), "open_ms": self.open_ms[-20:],
                "visible": p.isVisible(), "grabbed": p.keyboard_grabbed(),
                "geometry": list(p.geometry().getRect()), "entries": self.store.count(),
                "received": self.received, "muted": self.settings.get("muted", []),
                "quiet": self.settings.get("quiet", []), "muted_hits": self.muted_hits,
                "skipped": self.skipped, "unseen": self.unseen(),
                "registered": bool(self.watcher and self.watcher.is_registered),
                "owner": self.watcher.owner if self.watcher else "",
                "rejected": self.watcher.rejected if self.watcher else 0,
                "dnd": self.dnd_active(), "dnd_until": self.settings.get("dnd_until") or 0,
                "awake": self.caffeine.active, "awake_until": self.caffeine.until,
                "focus_missed": self._focus_missed, "focus_holds": self.focus_holds(),
                "dnd_own": bool(self.settings.get("dnd")),
                "tiles": p.tile_states, "tile_order": [t.id for t in p.tiles],
                "volume": p.volume, "brightness": p.brightness, "glance": p.glance, "load": p.load,
                "media": p.media, "media_art": not p.media_pix.isNull(),
                "mixer_open": p.mixer_open, "mixer": p.mixer, "collapsed": p.collapsed,
                "bt": p.bt, "bt_busy": p.bt_busy, "connect_open": p.connect_open,
                "shown_tiles": [t.id for t in p.shown_tiles()],
                "filter": p.filter, "sel": p.sel, "undo": p.undo_n, "undone": getattr(self, "undone", 0),
                "snoozed": len(self.store.snoozed()), "reminded": getattr(self, "reminded", 0),
                "open_groups": sorted(p.open_groups), "expanded": sorted(p.expanded),
                "rows": rows, "scroll": p.view_rect().top() - lt,   # view top minus list top (tests)
                "geom": geom, "invoked": self.invoked[-20:],
                "paints": p.paints, "look": look.current, "restyles": self.restyles, "bar_changes": self.bar_changes, "prunes": self.prunes,
                "bar_edge": (self.panel.bar or {}).get("edge"), "tray_builds": self.tray.builds if self.tray else 0,
                "rss_kb": _rss_kb(), "fds": len(os.listdir("/proc/self/fd")),
                "threads": len(os.listdir("/proc/self/task")), "menu_open": p._menu_open,
                "forwarded": getattr(self, "forwarded", 0),
                "toasts": self.toasts.visible_uids(),
                "toast_geom": [list(t.geometry().getRect()) for t in self.toasts.shown],
                "toasts_shown": self.toasts.count, "toasts_suppressed": self.toasts.suppressed,
                "toast_queue": len(self.toasts.queue), "sounds": self.sounds,
                "dbus": bool(self.svc and self.svc.ok)}

    def quit(self):
        if self._quitting:
            return
        self._quitting = True
        self._awake_timer.stop()
        self.set_awake(False)
        self.panel.close()
        self._undo_expire()
        self._save_timer.stop()
        self._save()
        self.toasts.hide_all()
        self._close_lockwatch()
        if self.svc:
            self.svc.close()
        if self.watcher:
            self.watcher.unregister()
        self.pool.shutdown(wait=False, cancel_futures=True)
        if getattr(self, "server", None):
            self.server.close()
        if self.tray:
            self.tray.hide()
        self.app.quit()

    # ------------------------------------------------------------------ socket
    def listen(self):
        self.server = QtLineServer(options_mod.SOCK, self.command, parent=self.app)
        if not self.server.listen():
            log(f"cannot listen on {options_mod.SOCK}")
            return False
        return True

    def command(self, line, pid=None):
        """One line from the socket (run.py, client.c, the taskbar): the reply, or (reply,
        what to do after it was sent)."""
        r = cli.serve_hook(line, options_mod.KEYS, settings=lambda: options_mod.public(self.settings),
                           apply=self.set_option, state=self.status)
        if r is not None:                       # STATUS / GET / SET / SETMANY (run.py flattens --status)
            return r
        cmd = line.split(" ", 1)[0].upper()
        if cmd in ("SHOW", "TOGGLE"):
            def go():
                self.t_request = time.perf_counter()
                self.show() if cmd == "SHOW" else self.toggle()
            return "OK", go
        if cmd == "QUIT":
            return "OK", lambda: QTimer.singleShot(0, self.quit)
        if cmd == "HIDE":
            self.panel.dismiss()
        elif cmd == "STATS":
            try:
                return json.dumps(self.stats())
            except Exception as ex:
                import traceback
                log("STATS failed: " + "".join(traceback.format_exception(ex))[-1200:])
                return "ERR stats"
        elif cmd == "REFRESH":
            self._glance_at = 0
            self.refresh_tiles()
            self.refresh_media()
            self.refresh_mixer()
            self.refresh_brightness(True)
            self.refresh_glance()
        elif cmd == "UNDO":
            self.undo()
        elif cmd == "WAKE":
            self.wake_all()
        elif cmd in ("TOGGLE_DND", "TOGGLE_FOCUS_ASSIST"):
            self.toggle_dnd()
        elif cmd != "PING":
            return "ERR unknown command"
        return "OK"


# ---------------------------------------------------------------------------- tray icon
def _has_tray_override(size):
    try:
        from nfua_common import assets
        r = assets.resolve("symbol.actioncenter", max(1, int(round(size))))
        return r.step in ("user", "source", "current") and r.kind != "none"
    except Exception:
        return False


def _tray_bubble_pixmap(size, unseen, dnd):
    tc = look.tray_colours()                  # for the taskbar's background ("shell")
    ink = tc["glyph"]
    if _has_tray_override(size):
        from nfua_common.qt import assets as qassets
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        qassets.draw_slot(p, "symbol.actioncenter", size / 2, size / 2, size, ink.name(), 1.0)
        p.end()
        return pm
    try:
        import cairo
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surf)
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        sc = size / 16.0
        cr.scale(sc, sc)
        # Unified 16 px logical box, 14 px optical height, 1.5 px stroke weight (M-116)
        cr.set_source_rgba(ink.redF(), ink.greenF(), ink.blueF(), ink.alphaF())
        cr.set_line_width(1.5)
        bx, by, bw, bh, rad = 1.75, 1.75, 12.5, 9.5, 1.5
        tx = 11.0
        # Speech bubble outline with integrated lower-right tail
        cr.new_path()
        cr.move_to(bx + rad, by)
        cr.line_to(bx + bw - rad, by)
        cr.arc(bx + bw - rad, by + rad, rad, -math.pi / 2, 0)
        cr.line_to(bx + bw, by + bh - rad)
        cr.arc(bx + bw - rad, by + bh - rad, rad, 0, math.pi / 2)
        cr.line_to(tx, by + bh)
        cr.line_to(tx, by + bh + 3.0)
        cr.line_to(tx - 3.0, by + bh)
        cr.line_to(bx + rad, by + bh)
        cr.arc(bx + rad, by + bh - rad, rad, math.pi / 2, math.pi)
        cr.line_to(bx, by + rad)
        cr.arc(bx + rad, by + rad, rad, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.stroke()
        if unseen:
            for y_ln, x_end in ((4.75, 11.25), (7.5, 11.25)):
                cr.move_to(4.75, y_ln)
                cr.line_to(x_end, y_ln)
                cr.stroke()
        surf.flush()
        buf = bytes(surf.get_data())
        img = QImage(buf, size, size, surf.get_stride(), QImage.Format.Format_ARGB32_Premultiplied).copy()
        pm = QPixmap.fromImage(img)
    except Exception:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        icons.draw(p, "bell_dot" if unseen else "bell", size / 2, size / 2, size * 0.875, ink)
        p.end()
    if dnd or unseen:
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if dnd:
            amber = QColor("#f7c948" if look.current == "dark" else "#9a6b00")
            icons.draw(p, "night", size * 0.24, size * 0.76, size * 0.42, amber)
        if unseen:
            r = size * 0.24
            cx, cy = size - r - 0.5, size - r - 0.5
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tc["badge"])
            p.drawEllipse(QRectF_(cx - r, cy - r, 2 * r, 2 * r))
            if size >= 22:
                import crisp
                f = crisp.font(max(6, int(r * 1.45)), bold=True)
                p.setFont(f)
                p.setPen(tc["badge_text"])
                p.drawText(QRectF_(cx - r, cy - r, 2 * r, 2 * r), int(Qt.AlignmentFlag.AlignCenter),
                           str(unseen) if unseen < 10 else "9+")
        p.end()
    return pm


def tray_icon(unseen, dnd):
    ic = QIcon()
    for size in (16, 22, 24, 32, 44, 48, 64):
        ic.addPixmap(_tray_bubble_pixmap(size, unseen, dnd))
    return ic


def QRectF_(x, y, w, h):
    from PyQt6.QtCore import QRectF
    return QRectF(x, y, w, h)


# ---------------------------------------------------------------------------- main
def _crash_logging():
    """Unhandled Python exceptions (also inside Qt slots, which PyQt6 would turn into an
    abort) are logged and the daemon carries on; native crashes leave a stack trace."""
    import faulthandler
    import traceback

    def hook(tp, val, tb):
        log("unhandled: " + "".join(traceback.format_exception(tp, val, tb))[-3000:])
    sys.excepthook = hook
    try:
        path = os.path.join(os.path.dirname(LOG), "actioncenter-faulthandler.log")
        _crash_logging.f = open(path, "a")
        faulthandler.enable(_crash_logging.f)
    except OSError:
        pass


def main():
    show = "--show" in sys.argv
    lock = instance.lock(options_mod.APP)     # kept for the whole run (released at exit)
    if lock is None:
        if show:
            instance.hand_over(options_mod.SOCK, "SHOW", wait=8.0)
        return 0
    for _k in automation.keys():              # never pass agent markers on to apps started from here
        os.environ.pop(_k, None)
    _crash_logging()
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    # raster only: no GL stack (saves memory and the driver's/llvmpipe's worker threads)
    os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("nfua-actioncenter")
    app.setDesktopFileName("nfua-actioncenter")
    app.setQuitOnLastWindowClosed(False)
    app.setQuitLockEnabled(False)             # a deleted tray icon must not quit the daemon
    d = Daemon(app)
    if not d.listen():
        return 1
    if os.environ.get("NFUA_AC_NO_DBUS") != "1":
        try:
            d.start_watcher()
        except Exception as e:
            log(f"notification watcher unavailable: {e!r}")
    if os.environ.get("NFUA_AC_NO_DBUS") != "1":
        try:
            import dbus_service
            d.svc = dbus_service.Service(d)
            d.svc.on_holds = d._holds_changed
            if not d.svc.ok:
                log("cannot own the Notification Center's D-Bus names on the session bus")
            d._publish()
        except Exception as e:
            log(f"D-Bus service unavailable: {e!r}")
    if os.environ.get("NFUA_AC_NO_TRAY") != "1":
        d.make_tray()
    rsock, wsock = socket.socketpair()
    rsock.setblocking(False)
    wsock.setblocking(False)
    signal.set_wakeup_fd(wsock.fileno())
    sn = QSocketNotifier(rsock.fileno(), QSocketNotifier.Type.Read)
    sn.activated.connect(lambda *a: (rsock.recv(64), d.quit()))
    signal.signal(signal.SIGTERM, lambda *a: None)
    signal.signal(signal.SIGINT, lambda *a: None)
    signal.signal(signal.SIGHUP, lambda *a: None)
    log(f"started (pid {os.getpid()}, {d.store.count()} notifications)")
    if show:
        QTimer.singleShot(0, d.show)
    rc = app.exec()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_IGN)  # a second signal during shutdown must not kill us
    log("stopped")                            # history and settings were saved by quit()
    from nfua_common.qt import leave
    return leave.leave(rc)                    # end without Qt's destructors (no crash at exit)


if __name__ == "__main__":
    sys.exit(main())
