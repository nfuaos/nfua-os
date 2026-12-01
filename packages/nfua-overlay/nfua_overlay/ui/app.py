"""The panel process: QApplication, the panel, the settings window, the panel socket.

Socket `nfua-overlay-panel`: TOGGLE · SHOW · HIDE · KEY <name> (raw keys from the helper) ·
SETTINGS · STATE (JSON: open, grabbed, focus) · QUIT. The process stays after the panel closes
(the next open is instant) and quits 10 minutes after the last close; nothing ticks meanwhile."""
import json
import os
import signal
import subprocess

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from nfua_common import apps, instance, lockwatch, restart, scale
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, client, gate, hotkeys, settings
from . import look

SOCK = hotkeys.panel_sock()
IDLE_QUIT_MS = int(os.environ.get("NFUA_OVERLAY_PANEL_IDLE_MS", 600000))


class Actions:
    flag = hotkeys.panel_flag()

    def __init__(self, shell):
        self.shell = shell

    def send(self, line):
        rc, res = client.send(line)
        if rc != 0:
            hotkeys.toast(res.get("why", "not done"))
        else:
            self.shell.splash_for_command(line, res)
        return rc, res

    def screenshot(self):
        """The panel's Screenshot: the whole screen like Alt+F1 when Snip can do it by command,
        else Snip's own overlay (pick an area)."""
        cmd = hotkeys.snip_command()
        if hotkeys.snip_can_full(cmd):
            import threading
            threading.Thread(target=hotkeys.screenshot, daemon=True).start()
        else:
            launch([cmd])

    def open_folder(self):
        """The folder of the last clip (else the clips folder)."""
        last = hotkeys.last_clip()
        folder = os.path.dirname(last) if last else settings.clips_root()
        os.makedirs(folder, exist_ok=True)
        launch([os.environ.get("NFUA_OVERLAY_OPEN", "xdg-open"), folder])

    def open_last(self):
        hotkeys.open_last()

    def last_clip(self):
        return hotkeys.last_clip()

    def settings(self, page=None):
        self.shell.open_settings(page)

    def benchmarks(self):
        self.shell.open_bench()

    def bench_toggle(self):
        from .. import bench
        bench.hotkey(hotkeys.toast, splash_fn=self.shell.splash.show_event)

    def bench_state(self):
        try:
            from .. import bench
            return bench.running()
        except Exception:                                # noqa: BLE001
            return None

    def gpu(self):
        """The numbers of the card that renders the game in front (asked only with several cards)."""
        from .. import games, stats

        def pid():
            try:
                return (games.focused_game() or {}).get("pid")
            except Exception:                            # noqa: BLE001
                return None
        return stats.gpu(pid=pid)

    def close_panel(self):
        self.shell.hide_panel()


def launch(argv):
    """Start another program with the desktop's own scale variables (this process turned Qt's
    scaling off), detached."""
    try:
        restart.launch(argv, env=scale.child_env())
    except TypeError:
        restart.launch(argv)
    except Exception:                                    # noqa: BLE001
        try:
            subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=scale.child_env())
        except OSError:
            pass


class Shell:
    def __init__(self, scale_factor=None):
        app = QApplication.instance()
        if app is None:
            with widgets.plain_platform_theme():
                app = QApplication([APP])
        self.app = app
        app.setApplicationName(APP)
        app.setApplicationDisplayName("")
        app.setDesktopFileName(APP)
        app.setQuitOnLastWindowClosed(False)
        if not getattr(app, "_nfua_common_accesskey_style", None):
            accesskeys.install(app)
        s = scale_factor or scale.app_scale(APP)
        self.lk = look.Look(s if s and s >= 1 else 1.0)
        app.setFont(self.lk.font())

        from .splash import SplashManager
        self.splash = SplashManager(self.lk, parent=app)

        def restyle(c, m):
            look.use(m)
            app.setStyleSheet(self.lk.qss())
            for w in app.topLevelWidgets():
                own = getattr(w, "restyle", None)        # a window with its own sheet (Settings) builds it again
                if callable(own):
                    own()
                w.update()
            if getattr(self, "splash", None):
                self.splash.restyle()

        self.follow = qmode.follow(app, restyle, which="apps", colours=look.table)
        from .icons import app_icon
        app.setWindowIcon(app_icon())
        self.actions = Actions(self)
        from .panel import Panel
        self.panel = Panel(self.lk, self.actions)
        self.panel.on_closed = self.after_panel_closed
        self.settings_win = None
        self.bench_win = None
        self.idle = QTimer(app)
        self.idle.setSingleShot(True)
        self.idle.setInterval(IDLE_QUIT_MS)
        self.idle.timeout.connect(self.idle_quit)

    def show_panel(self):
        if lockwatch.is_session_locked():
            return
        self.idle.stop()
        self.panel.open()

    def hide_panel(self):
        if self.panel.isVisible():
            self.panel.close_panel()
        if not self.windows_open():
            self.idle.start()

    def windows_open(self):
        return any(w is not None and w.isVisible() for w in (self.settings_win, self.bench_win))

    def after_panel_closed(self):
        """However the panel closed (Esc, an action, its hotkey): quit later when nothing is open."""
        if not self.windows_open():
            self.idle.start()

    def after_window_closed(self):
        """The settings or the benchmarks window closed: the idle quit starts only when the
        other window and the panel are closed too (closing Settings over an open Benchmarks
        window must not end that window 10 minutes later). Looked at once the closing window
        is really hidden (inside its closeEvent it still counts as visible)."""
        def check():
            if not self.windows_open() and not self.panel.isVisible():
                self.idle.start()
        QTimer.singleShot(0, check)

    def idle_quit(self):
        """The idle time ran out: quit, unless a window or the panel is open again by now."""
        if self.windows_open() or self.panel.isVisible():
            return
        self.quit()

    def toggle(self):
        if self.panel.isVisible():
            self.hide_panel()
        else:
            self.show_panel()

    def open_settings(self, page=None):
        from .settingswin import SettingsWindow
        self.idle.stop()
        if self.settings_win is None:
            self.settings_win = SettingsWindow(self.lk, on_close=self.after_window_closed,
                                               open_panel=self.show_panel, on_results=self.open_bench)
        self.settings_win.load()
        if page:
            self.settings_win.show_page(page)
        self.settings_win.show()
        widgets.raise_window(self.settings_win)

    def open_bench(self):
        from .benchwin import BenchWindow
        self.idle.stop()
        if self.bench_win is None:
            self.bench_win = BenchWindow(self.lk, on_close=self.after_window_closed)
        self.bench_win.load()
        self.bench_win.show()
        widgets.raise_window(self.bench_win)

    @staticmethod
    def drop_flag():
        try:
            os.unlink(Actions.flag)
        except OSError:
            pass

    def splash_for_command(self, line, res):
        verb = (line or "").strip().split(" ", 1)[0].upper()
        if verb == "REPLAY":
            if res.get("replay"):
                from .. import plan
                secs = res.get("effective_replay_seconds") or plan.capped_replay_seconds(settings.load())[0]
                self.splash.show_event("replay_on", waiting=bool(res.get("waiting")), seconds=secs)
            else:
                self.splash.show_event("replay_off")
        elif verb == "RECORD":
            if res.get("recording"):
                self.splash.show_event("recording_started", path=res.get("file"))
            else:
                self.splash.show_event("recording_saved", path=res.get("file"))
        elif verb == "SAVE":
            self.splash.show_event("replay_saved", path=res.get("saving"), seconds=res.get("seconds"),
                                   game=res.get("game"))
        elif verb == "MIC":
            self.splash.show_event("mic_muted" if res.get("mic_muted") else "mic_live")

    def quit(self):
        self.drop_flag()
        self.splash.hide_now()
        try:
            self.panel.close_lock_watch()
            self.panel.releaseKeyboard()
            self.panel.releaseMouse()
            win = self.panel.windowHandle()
            if win:
                win.setMouseGrabEnabled(False)
        except Exception:                                # noqa: BLE001
            pass
        leave.quit_loop(0)

    def handle(self, line, pid):
        verb, _, rest = line.strip().partition(" ")
        if verb == "TOGGLE":
            self.toggle()
            return "OK"
        if verb == "SHOW":
            self.show_panel()
            return "OK"
        if verb == "HIDE":
            self.hide_panel()
            return "OK"
        if verb == "SETTINGS":
            self.open_settings(rest.strip() or None)
            return "OK"
        if verb == "SETTINGSDEBUG":                     # tests only: drive and read the settings window
            if self.settings_win is None:
                return "ERR no settings window"
            try:
                return json.dumps(self.settings_win.debug(json.loads(rest or "{}")))
            except (ValueError, KeyError) as e:
                return "ERR %s" % e
        if verb == "BENCH":
            self.open_bench()
            return "OK"
        if verb == "KEY":
            self.panel.raw_key(rest)
            return "OK"
        if verb == "SPLASH":
            try:
                data = json.loads(rest or "{}")
            except ValueError as e:
                return "ERR %s" % e
            kind = data.pop("kind", "")
            if not kind:
                return "ERR missing splash kind"
            self.splash.show_event(kind, **data)
            return "OK"
        if verb == "STATE":
            focus = self.panel.focus()

            def geo(w):
                g = w.mapToGlobal(w.rect().topLeft())
                return [g.x(), g.y(), w.width(), w.height()]
            return json.dumps({"open": self.panel.isVisible(), "grabbed": self.panel.grabbed, "focus": focus,
                               "mouse_grabbed": self.panel.mouse_grabbed,
                               "drawer": self.panel.open_drawer,
                               "fps_limit": self.panel.live_bench.get("fps_limit", 0),
                               "vsync": self.panel.live_bench.get("vsync", "game"),
                               "tile_geometry": {k: geo(b) for k, b in self.panel.tiles.items() if b.isVisible()},
                               "hover": [k for k, b in self.panel.tiles.items() if b.isVisible() and b.underMouse()],
                               "settings_open": bool(self.settings_win and self.settings_win.isVisible()),
                               "settings_page": self.settings_win.current if self.settings_win else None,
                               "bench_open": bool(self.bench_win and self.bench_win.isVisible()),
                               "bench_rows": self.bench_win.tree.topLevelItemCount() if self.bench_win else 0,
                               "bench_chart": len(self.bench_win.chart.runs) if self.bench_win else 0,
                               "geometry": [self.panel.x(), self.panel.y(), self.panel.width(), self.panel.height()],
                               "status": self.panel.status.text(), "stats": self.panel.stats.text(),
                               "note": self.panel.note.text(),
                               "splash": self.splash.state(),
                               "tiles": {k: [b.text(), b.isEnabled(), b.isChecked() if hasattr(b, "isChecked") else False]
                                         for k, b in self.panel.tiles.items()}})
        if verb == "TESTBLOCK" and gate.in_harness():   # tests only: the main thread stuck in C
            import time as _t
            return "OK", lambda: _t.sleep(30)
        if verb == "QUIT":
            return "OK", self.quit
        return None


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT, signal.SIGHUP), hard_after=1.0,
                    cleanup=None):
    """Quit within about a second on SIGTERM / SIGINT / SIGHUP, whatever the main thread is doing.

    The C-level handler writes the signal number into a socket pair (signal.set_wakeup_fd). A
    small thread is the only reader: it runs `cleanup` (the panel flag), pokes a second socket pair
    that Qt's loop watches (so an idle loop wakes and quits the normal way), and if the process is
    still alive `hard_after` seconds later (the main thread stuck in a dialog or a blocking call: a
    live panel ignored SIGTERM) ends it with os._exit. X drops the window's grabs with the
    connection."""
    import socket
    import threading
    import time
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)
    qr, qw = socket.socketpair()
    qr.setblocking(False)
    wanted = {int(x) for x in signals}

    def poked():
        try:
            while qr.recv(64):
                pass
        except OSError:
            pass
        quit_fn()

    def watcher():
        while True:
            try:
                data = r.recv(64)
            except OSError:
                return
            if any(b in wanted for b in data):
                break
        if cleanup:
            try:
                cleanup()
            except Exception:                            # noqa: BLE001
                pass
        try:
            qw.send(b"q")                                # wake Qt's loop: the normal quit
        except OSError:
            pass
        time.sleep(hard_after)
        os._exit(0)                                      # still here: the main thread is stuck

    note = QSocketNotifier(qr.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: poked())
    for sig in signals:
        signal.signal(sig, lambda *_: None)             # Python handler: only so the C handler writes the byte
    threading.Thread(target=watcher, name="signal-watch", daemon=True).start()
    return r, w, qr, qw, note


def main(show="SHOW"):
    lk = instance.lock(APP + "-panel")
    if lk is None:
        return 0 if instance.hand_over(SOCK, show, wait=8) else 1
    scale.qt_scaling_off(APP)
    sh = Shell()
    srv = QtLineServer(SOCK, sh.handle, parent=sh.app)
    if not srv.listen():
        return 1
    sh.signal_wake = wake_on_signals(sh.app, sh.quit, cleanup=sh.drop_flag)
    if show == "SHOW":
        QTimer.singleShot(0, sh.show_panel)
    elif show.startswith("SETTINGS"):
        page = show.partition(" ")[2] or None
        QTimer.singleShot(0, lambda: sh.open_settings(page))
    elif show == "BENCH":
        QTimer.singleShot(0, sh.open_bench)
    rc = sh.app.exec()
    return leave.leave(rc)
