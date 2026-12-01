#!/usr/bin/env python3
"""Event Viewer tray watcher: follows the journal for Critical / Error events, shows a tray icon with
a red badge counting new ones, notifies on Critical, and writes critical events to the inbox for the
error-handler chat (see errorwatch.py and ERROR-HANDLER-CHAT.md).

    watcher.py            run (one copy per user; a second start exits)
    watcher.py --quit     stop the running copy
    watcher.py --status | --get KEY | --set KEY VALUE | --keys [--json] | --restart   (watchercli.py; no Qt)
Idle cost: the journal reader blocks in sd_journal_wait (inotify) and the Qt loop has no timers.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import libpath  # noqa: E402,F401  (the common library)
if __name__ == "__main__" and sys.argv[1:2] and sys.argv[1] in ("--status", "--get", "--set", "--keys", "--quit", "--restart"):
    import watchercli                          # no Qt: answers fast, also when the watcher is not running
    sys.exit(watchercli.main(sys.argv[1:]))
if __name__ == "__main__":
    # a signal during start-up (imports, Qt) would kill us half-way: remember it, quit once ready
    import signal as _signal
    _EARLY_QUIT = []
    for _s in (_signal.SIGTERM, _signal.SIGINT, _signal.SIGHUP):
        _signal.signal(_s, lambda *_a: _EARLY_QUIT.append(1))
os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")       # see eventviewer.main()
os.environ["QT_QPA_PLATFORMTHEME"] = os.environ.get("EVENTVIEWER_TRAY_THEME", "generic")

import fcntl  # noqa: E402
import queue  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import threading  # noqa: E402

from PyQt6.QtCore import QObject, QRectF, Qt, QTimer, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402
from nfua_common.qt.config import ConfigWatcher  # noqa: E402
from nfua_common.qt.tray import TrayIcon  # noqa: E402

import crashlog  # noqa: E402
import errorwatch as W  # noqa: E402
import journal as J  # noqa: E402
import oldnames  # noqa: E402

HERE = J.HERE
WATCH_SPEC = J.LogSpec("watch", "Errors", flags=0, matches=[f"PRIORITY={p}" for p in range(4)])
STATUS_TEXT = {"new": "", "investigating": "investigating", "fix-proposed": "fix proposed", "fixed": "fixed",
               "ignored": "ignored"}


def log(msg):
    if os.environ.get("EVENTVIEWER_WATCHER_LOG"):
        sys.stderr.write(time.strftime("%H:%M:%S ") + msg + "\n")
        sys.stderr.flush()


class Watcher(QObject):
    """The logic, no tray: also used by the tests."""
    got = pyqtSignal(str, object)          # from the loader thread
    changed = pyqtSignal()                 # badge / recent list changed
    notify = pyqtSignal(str, str)          # title, text
    written = pyqtSignal(str)              # inbox file path

    def __init__(self, cfg=None, state=None):
        super().__init__()
        self.cfg = cfg or W.load_config()
        st = state if state is not None else W.load_state()
        now = int(time.time() * 1_000_000)
        self.seen = int(st.get("seen", now))
        self.processed = int(st.get("processed", now))
        # journald stamps every line it reads in one go with the same time, so "handled" is the
        # newest time plus which events at exactly that time were done
        self.processed_at = set(st.get("processed_at", []))
        self.badge = int(st.get("badge", 0))
        self.critical = int(st.get("critical", 0))
        self.recent = list(st.get("recent", []))[:30]
        self.dedup = W.Dedup(self.cfg.get("dedup_minutes", 10), st.get("dedup"))
        self.inbox_rate = W.RateLimit(self.cfg.get("inbox_per_hour", 12), st.get("inbox_times"))
        self.notify_rate = W.RateLimit(self.cfg.get("notify_per_hour", 6), st.get("notify_times"))
        self.automation = dict(st.get("automation_sessions", {}))
        self.xfce_tray_shown = bool(st.get("xfce_tray_shown"))
        self.reader = None
        self.strings = []
        self.history = []
        self.history_done = False
        self.held_critical = 0
        self.dropped_inbox = int(st.get("dropped_inbox", 0))
        self.jobs = queue.Queue()
        self._current = None
        self._stopping = threading.Event()
        self.pending_inbox = []
        for ev, sup in st.get("pending_inbox", []):        # left over when the last run quit
            self.jobs.put((ev, sup))
        try:                                               # half-written files of a killed run
            for n in os.listdir(W.INBOX):
                p = os.path.join(W.INBOX, n)
                if n.startswith(".") and n.endswith(".tmp") and time.time() - os.path.getmtime(p) > 60:
                    os.remove(p)
        except OSError:
            pass
        self.writer = None                  # started on the first inbox job: no thread while the inbox is off
        if not self.jobs.empty():
            self._ensure_writer()
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(2000)
        self.save_timer.timeout.connect(self.save)
        self.got.connect(self._on, Qt.ConnectionType.QueuedConnection)
        lookback = now - int(self.cfg.get("lookback_hours", 72) * 3600e6)
        since = max(min(self.seen, self.processed), lookback)
        self.loader = J.Loader(WATCH_SPEC, follow=True, since=since)
        self.loader.start(lambda kind, data: self.got.emit(kind, data))
        log(f"following from {J.fmt_time(since)}")

    def stop(self):
        """Quit cleanly: let the inbox writer finish the file it is on (up to 3 s) and keep the
        events still waiting for the inbox in the state, so the next start writes them."""
        self.loader.stop()
        self._stopping.set()
        if self.writer is not None:
            self.jobs.put(None)
            self.writer.join(timeout=3)
        left = []
        if self._current is not None:              # the job the writer was waiting on (or still writing)
            left.append(self._current)
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                break
            if job is not None:
                left.append(job)
        self.pending_inbox = [({k: v for k, v in ev.items() if k != "fields"}, sup) for ev, sup in left]
        self.save()
        log(f"stopped: {len(self.pending_inbox)} inbox event(s) kept for the next start")

    def save(self):
        W.save_state({"seen": self.seen, "processed": self.processed, "processed_at": sorted(self.processed_at),
                      "badge": self.badge,
                      "critical": self.critical, "recent": self.recent[:30], "dedup": self.dedup.last,
                      "inbox_times": self.inbox_rate.times, "notify_times": self.notify_rate.times,
                      "dropped_inbox": self.dropped_inbox, "automation_sessions": self.automation,
                      "pending_inbox": self.pending_inbox, "xfce_tray_shown": self.xfce_tray_shown})

    def reload_config(self):
        self.cfg = W.load_config()
        W.reset_secrets()
        self.dedup.window = self.cfg.get("dedup_minutes", 10) * 60_000_000
        self.inbox_rate.per_hour = self.cfg.get("inbox_per_hour", 12)
        self.notify_rate.per_hour = self.cfg.get("notify_per_hour", 6)
        log("settings reloaded")

    # -- events from the reader
    def _on(self, kind, data):
        if kind == "strings":
            for sid, text in data:
                while len(self.strings) <= sid:
                    self.strings.append("")
                self.strings[sid] = text
        elif kind == "block":
            st = J.Store()
            st.strings = self.strings
            J.apply_block(st, data)
            rows = [self._event(st, i) for i in range(st.n)]
            if data[2]:                       # live: oldest first already
                for ev in rows:
                    self.handle(ev, live=True)
            else:
                self.history += rows          # newest first; handled in time order at the end
        elif kind == "done":
            self.history_done = True
            for ev in reversed(self.history):
                self.handle(ev, live=False)
            self.history = []
            self.save()                       # the starting point survives a restart
            if self.held_critical:
                self._notify("Critical errors while you were away",
                             f"{self.held_critical} new critical event(s). Click the tray icon to see them.")
                self.held_critical = 0
            log(f"caught up: badge {self.badge}")
        elif kind == "error":
            log(f"reader error: {data}")
        self.changed.emit()

    @staticmethod
    def _event(st, i):
        return {"rt": st.rt[i], "prio": st.prio[i], "level": st.level(i), "source": st.source(i),
                "eid": st.eid[i], "message": st.message(i), "uid": st.uid[i], "flags": st.flg[i]}

    def handle(self, ev, live):
        cfg = self.cfg
        lvl = ev["level"]
        badge_lv, inbox_lv = W.levels(cfg, "badge_levels"), W.levels(cfg, "inbox_levels")
        if lvl not in badge_lv and lvl not in inbox_lv:
            return
        if W.is_ignored(cfg, ev["source"], ev["eid"], ev["message"]):
            return
        key = (ev["source"], ev["eid"])
        if self.dedup.is_dup(key, ev["rt"]):          # cheap first: a burst of repeats costs no lookups
            return
        if cfg.get("ignore_automation_sessions", True) and ev.get("flags", 0) & J.FLAG_AUTOMATION:
            self._count_automation(ev)    # decided by the reader from the entry's own fields: no lookup
            return
        self.dedup.fresh(key, ev["rt"])
        new = ev["rt"] > self.seen
        if new and lvl in badge_lv:
            self.badge += 1
            if lvl == J.CRITICAL:
                self.critical += 1
            self.recent.insert(0, {"rt": ev["rt"], "level": lvl, "source": ev["source"], "eid": ev["eid"],
                                   "message": W.redact(ev["message"].split("\n", 1)[0][:200], cfg)})
            del self.recent[30:]
        if lvl in inbox_lv and (live or not self._handled_before(ev)):
            if self.inbox_rate.allow():
                self.jobs.put((ev, self.dedup.take_suppressed(key)))
                self._ensure_writer()
            else:
                self.dropped_inbox += 1
                log(f"inbox rate limit: dropped {ev['source']} {ev['eid']}")
        self._mark_handled(ev)
        if new and lvl == J.CRITICAL and cfg.get("notify_critical", True):
            if not live:
                self.held_critical += 1
            elif self.notify_rate.allow():
                self._notify(f"Critical: {ev['source']}", W.redact(ev["message"].split("\n", 1)[0][:300], cfg))
        self.save_timer.start()

    def _notify(self, title, text):
        self.notify.emit(title, text)

    @staticmethod
    def _ev_key(ev):
        import zlib
        return f"{ev['source']}\t{ev['eid']}\t{zlib.crc32(ev['message'].encode('utf-8', 'replace'))}"

    def _handled_before(self, ev):
        return ev["rt"] < self.processed or (ev["rt"] == self.processed and self._ev_key(ev) in self.processed_at)

    def _mark_handled(self, ev):
        if ev["rt"] > self.processed:
            self.processed = ev["rt"]
            self.processed_at = {self._ev_key(ev)}
        elif ev["rt"] == self.processed and len(self.processed_at) < 5000:
            self.processed_at.add(self._ev_key(ev))

    def fields_of(self, ev, reader=None):
        """All journal fields of a watched event (found again by time + message)."""
        st = J.Store()
        enc = J.PyBlockEncoder()
        enc.add(ev["rt"], 0, ev["uid"], ev["message"].encode("utf-8", "replace")[:65536], ev["eid"],
                ev["prio"], 0, 0)
        st.add_string(0, ev["source"])
        J.apply_block(st, enc.take(False))
        if reader is None:
            if self.reader is None:
                self.reader = J.DetailReader()
            reader = self.reader
        return reader.fields(J.LogSpec("all", "all", flags=0), st, 0)

    def _count_automation(self, ev):
        """Skipped as an automation session's own error: counted, so a crash storm stays visible."""
        c = self.automation
        c["total"] = c.get("total", 0) + 1
        now = time.time()
        c["times"] = [t for t in c.get("times", []) if now - t < 3600] + [now]
        c["recent"] = ([{"rt": ev["rt"], "level": ev["level"], "source": ev["source"], "eid": ev["eid"],
                         "message": W.redact(ev["message"].split("\n", 1)[0][:160], self.cfg)}]
                       + c.get("recent", []))[:10]
        log(f"skipped (automation session): {ev['source']} {ev['eid']}")
        self.save_timer.start()

    def mark_seen(self):
        self.seen = max(self.processed, int(time.time() * 1_000_000))
        self.badge = self.critical = 0
        self.save()
        self.changed.emit()

    def _ensure_writer(self):
        if self.writer is None and not self._stopping.is_set():
            self.writer = threading.Thread(target=self._write_loop, daemon=True, name="inbox-writer")
            self.writer.start()

    # -- inbox files (a worker thread: journal context and systemctl take a moment)
    def _write_loop(self):
        reader = J.DetailReader()
        while True:
            job = self.jobs.get()
            if job is None:
                return
            self._current = job
            ev, suppressed = job
            wait = ev["rt"] / 1e6 + float(self.cfg.get("context_delay_seconds", 5)) - time.time()
            if 0 < wait < 60 and self._stopping.wait(wait):   # let the aftermath reach the journal
                return                        # quitting: stop() keeps this job for the next start
            try:
                fields = ev.get("fields") or self.fields_of(ev, reader)
                doc = W.event_document(ev, fields, self.cfg, suppressed)
                path = W.write_inbox(doc)
                W.run_hook(self.cfg, path)
                log(f"inbox: {os.path.basename(path)}")
                self.written.emit(path)
            except Exception as e:          # one bad event must not stop the watcher
                log(f"inbox write failed: {type(e).__name__}: {e}")
            self._current = None


# ======================================================================= tray
def badge_icon(count, critical):
    import style as S
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        pm = QPixmap(S.app_icon_file(size) or "")     # slot eventviewer.app, the size's own picture
        if pm.width() != size:
            pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        if count:
            from PyQt6.QtGui import QFontMetricsF
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            text = str(count) if count < 100 else "99+"
            h = round(size * 0.5)
            f = QFont(S.ui_family())
            f.setBold(True)
            f.setPixelSize(max(round(h * 0.78), 7))
            tw = QFontMetricsF(f).horizontalAdvance(text)
            w = min(max(h, tw + h * 0.45), size)
            rect = QRectF(size - w, 0, w, h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#c50f1f" if critical else "#e81123"))
            p.drawRoundedRect(rect, h / 2, h / 2)
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            p.end()
        icon.addPixmap(pm)
    return icon


class Tray(QObject):
    def __init__(self, watcher):
        super().__init__()
        self.w = watcher
        self.menu = QMenu()
        self.last_icon = (watcher.badge, watcher.critical > 0)
        # rebuilt when the tray host (the taskbar) comes back; left click / double click = open viewer
        self.tray = TrayIcon(badge_icon(*self.last_icon), menu=self.menu, on_click=self.open_viewer,
                             parent=self, visible=self._visible())
        self.menu.aboutToShow.connect(self._fill_menu)
        watcher.changed.connect(self.update)
        watcher.notify.connect(self._notify)
        os.makedirs(W.OUTBOX, exist_ok=True)
        # watcher.json changed from outside (--set, an editor, the viewer's Ignore): apply at once
        self.cfg_watch = ConfigWatcher(W.settings(), lambda _keys: self._config_changed(), parent=self)
        self.update()

    def _config_changed(self):
        self.w.reload_config()
        self.update()

    def update(self):
        key = (self.w.badge, self.w.critical > 0)
        if key != self.last_icon:
            self.last_icon = key
            self.tray.set_icon(badge_icon(*key))
        n, c = self.w.badge, self.w.critical
        tip = "Event Viewer: no new errors" if not n else \
            f"Event Viewer: {J.fmt.num(n)} new error{'s' if n != 1 else ''}" + (f" ({J.fmt.num(c)} critical)" if c else "")
        self.tray.set_tooltip(tip)
        # all quiet: no icon at all; it appears when something needs a look (setting show_icon)
        if self._visible() != self.tray.visible:
            self.tray.set_visible(self._visible())

    def _visible(self):
        return W.icon_visible(self.w.cfg, self.w.badge, self.w.critical)

    def open_viewer(self, all_errors=False):
        since = 0 if all_errors else self.w.seen
        args = [sys.executable, os.path.join(HERE, "eventviewer.py"), "admin", "--levels", "1,2"]
        if since:
            args += ["--since", str(since)]
        subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL)
        self.w.mark_seen()

    def _notify(self, title, text):
        import style
        icon = style.app_icon_file(64) or ""
        try:
            subprocess.Popen(["notify-send", "-a", "Event Viewer", "-i", icon, "-u", "critical", title, text],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            if self.tray.tray is not None:
                self.tray.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Critical)

    def _fill_menu(self):
        m = self.menu
        m.clear()
        n = self.w.badge
        a = m.addAction(f"Open Event Viewer ({J.fmt.num(n)} new)" if n else "Open Event Viewer (errors)", self.open_viewer)
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        m.addSeparator()
        idx = W.StatusIndex() if W.inbox_on(self.w.cfg) else None   # no handler talk while the inbox is off
        if self.w.recent:
            for ev in self.w.recent[:10]:
                hit = idx.lookup(ev["rt"], ev["source"]) if idx else None
                st = STATUS_TEXT.get(hit[1], "") if hit else ""
                mark = "✖" if ev["level"] == J.CRITICAL else "●"
                text = f"{mark} {J.fmt_short(ev['rt'])}  {ev['source']}: " \
                       f"{ev['message'][:60]}" + (f"   [{st}]" if st else (" [in inbox]" if hit else ""))
                # X3: journal messages often hold "&": text, not a mnemonic
                m.addAction(text.replace("&", "&&"), lambda: self.open_viewer(all_errors=True))
        else:
            m.addAction("No recent errors").setEnabled(False)
        cs = self.w.automation
        if cs.get("total"):
            hour = sum(1 for t in cs.get("times", []) if time.time() - t < 3600)
            m.addAction(f"{cs['total']} error(s) from assistant dev sessions skipped ({hour} in the last hour)"
                        ).setEnabled(False)
        if self.w.dropped_inbox:
            m.addAction(f"{self.w.dropped_inbox} critical event(s) not sent (rate limit)").setEnabled(False)
        m.addSeparator()
        m.addAction("Mark all as seen", self.w.mark_seen).setEnabled(n > 0)
        a = QAction("Notify on Critical", m)
        a.setCheckable(True)
        a.setChecked(bool(self.w.cfg.get("notify_critical", True)))
        a.toggled.connect(self._toggle_notify)
        m.addAction(a)
        if W.inbox_on(self.w.cfg):
            m.addAction("Open error-handler inbox", lambda: self._open(W.INBOX))
        m.addAction("Edit settings...", lambda: (W.ensure_config_file(), self._open(W.CONFIG)))
        m.addSeparator()
        m.addAction("Quit tray watcher", QApplication.quit)

    def _toggle_notify(self, on):
        W.change_config({"notify_critical": on})
        self.w.reload_config()

    @staticmethod
    def _open(path):
        os.makedirs(path if not path.endswith(".json") else os.path.dirname(path), exist_ok=True)
        subprocess.Popen(["xdg-open", path], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


MENU_QSS = ("* { font-family:'%(ui_font)s'; font-size:9pt; } "
            "QMenu { background:%(menu)s; color:%(text)s; border:1px solid %(menu_border)s; padding:2px 0; } "
            "QMenu::item { padding:4px 24px 4px 24px; } QMenu::item:selected { background:%(menu_sel)s; } "
            "QMenu::item:disabled { color:%(menu_dis)s; } "
            "QMenu::separator { height:1px; background:%(menu_sep)s; margin:3px 0 3px 20px; }")


def restyle_tray(app, mode):
    """The tray menu sits on the taskbar: it follows the shell mode ("shell").  The tray
    icon is the colour app icon with a red badge (white digits): it reads on both taskbars."""
    import style as S
    app.setStyleSheet(MENU_QSS % dict(S.colours(mode), ui_font=S.ui_family()))


def follow_shell_mode(app):
    from nfua_common.qt import mode as qmode
    return qmode.follow(app, lambda _c, m: restyle_tray(app, m), which="shell", set_palette=False)


def main():
    oldnames.migrate()                           # once: copy the settings / state of the build before the rename
    os.makedirs(W.DATA, exist_ok=True)
    lock = open(os.path.join(W.DATA, "watcher.lock"), "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return                                   # one copy runs already
    old = oldnames.old_lock()
    if old:
        old_lock = open(old, "a+")               # kept open (and locked) for the whole run
        try:
            fcntl.flock(old_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return                               # a watcher of the build before the rename runs
        globals()["_OLD_LOCK"] = old_lock
    lock.seek(0)
    lock.truncate()
    lock.write(str(os.getpid()))
    lock.flush()
    crashlog.install("watcher")
    # X not there yet (sign-in, a relaunch while X restarts): wait briefly, else exit 75 (EX_TEMPFAIL)
    # with one clear line instead of Qt's abort + core dump. The autostart entry starts us only once, so
    # displayretry starts us again after a 75 (pause NFUA_EVENTVIEWER_DISPLAY_PAUSE, 2 s; at most
    # NFUA_EVENTVIEWER_DISPLAY_TRIES, 5, in a row), with both locks freed first; the last 75 frees them
    # with the process
    import nfua_common
    from nfua_common import x11
    import displayretry
    nfua_common.require(1, "0.2.38")             # x11.require_display

    def free_locks():
        lock.close()
        old_lock = globals().pop("_OLD_LOCK", None)
        if old_lock is not None:
            old_lock.close()
    displayretry.call(lambda: x11.require_display("nfua-eventviewer-watcher"), "nfua-eventviewer-watcher",
                      "NFUA_EVENTVIEWER", log_path=os.path.join(crashlog.LOG_DIR, "watcher-display.log"),
                      before_retry=free_locks, stop=lambda: bool(globals().get("_EARLY_QUIT")))
    QApplication.setDesktopFileName("nfua-eventviewer")
    QApplication.setApplicationName("nfua-eventviewer-watcher")    # the tray icon's ID (was "watcher.py")
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    crashlog.no_session_restart(app)
    follow_shell_mode(app)
    W.ensure_config_file()
    watcher = Watcher()
    st = W.load_state()
    if not st.get("xfce_tray_shown"):          # once: the alert icon must not be collapsed by Xfce's tray
        import xfcetray
        if xfcetray.ensure_shown("nfua-eventviewer-watcher"):
            watcher.xfce_tray_shown = True
            watcher.save()
    tray = Tray(watcher)
    # Python runs signal handlers only when it gets control: a socket the C-level handler writes to
    # wakes the Qt loop (no polling timer, so nothing runs while idle)
    crashlog.quit_on_signals(app, app.quit)
    if globals().get("_EARLY_QUIT"):
        QTimer.singleShot(0, app.quit)
    rc = app.exec()
    watcher.stop()
    del tray
    sys.stdout.flush()
    os._exit(rc)


if __name__ == "__main__":
    main()
