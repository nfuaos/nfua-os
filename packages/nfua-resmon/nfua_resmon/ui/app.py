"""The Resource Monitor window (PyQt6, model B: Qt's own scaling off, sizes x the session scale).

One QTimer a second; each tick reads only what the shown tab needs (Sampler.tick(want)) and
refreshes only the open sections of that tab. Minimised or hidden: only the system totals are
read (graph history), nothing is drawn. Monitor > Stop Monitoring stops the timer entirely."""
import collections
import os
import signal
import threading
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton,
                             QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import assets, cli, config, instance, scale, theme
from nfua_common.qt import about, accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

from .. import APP, DISPLAY_NAME, TABS, TAB_TITLES, VERSION, actions, details
from ..sampler import Sampler
from . import look
from .tabs import TAB_CLASSES

SOCK = instance.socket_path(APP)
KEYS = {
    "graph_size": cli.Word("medium", ("large", "medium", "small"), "size of the graphs (Views menu)"),
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or pinned light / dark (View > Theme)"),
    "refresh": cli.Action("read everything again now"),
}
THEMES = (("follow", "&Follow the Apps Setting"), ("light", "&Light"), ("dark", "&Dark"))


def theme_setting():
    v = config.read(cfg_path()).get("theme", "follow")
    return v if v in ("follow", "light", "dark") else "follow"
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")


def cfg_path():
    return config.path(APP, "settings.json")


def state_file():
    return config.path(APP, "state.json")


_manifest = []


def slot_pixmap(slot, size, colour=None):
    """A picture by slot name (the app's manifest, else the library's shared slots)."""
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        m = _manifest[0]
        r = m.resolve(slot, size) if slot.startswith("resmon.") else assets.resolve(slot, size)
        return qassets.pixmap(r, size, colour=colour or look.C.get("text"))
    except Exception:
        return None


def app_icon():
    from PyQt6.QtGui import QIcon
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("resmon.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


class Worker(QObject):
    """Runs a slow read (the firewall's listing) off the window's thread; the answer comes back
    on the main thread."""
    done = pyqtSignal(object, object)

    def run(self, fn, cb):
        def go():
            try:
                res = fn()
            except Exception as e:      # the window never dies of a helper
                res = {"error": str(e)}
            self.done.emit(cb, res)
        th = threading.Thread(target=go, daemon=True)
        th.start()
        return th


class ResMon(QMainWindow):
    def __init__(self, lk, sampler=None):
        super().__init__()
        self.lk = lk
        self.sampler = sampler or Sampler()
        self.ticked = set()                       # {(pid, start)} shared by every process table
        self.rows = []
        self._row_cache = {}
        self.freq_hist = collections.deque(maxlen=120)
        self.service_hist = collections.deque(maxlen=120)
        self.tcp_hist = collections.deque(maxlen=120)
        self.monitoring = True
        self._have = set()                        # what the last reads covered (a stopped redraw needs it)
        self.ticks = 0
        self.last_tick_ms = 0.0
        self.threads = []
        self.worker = Worker()
        self.worker.done.connect(lambda cb, res: cb(res))
        self.dialogs = []
        self.cfg = config.Config(cfg_path(), {"graph_size": "medium", "theme": "follow"})
        self.graph_size = self.cfg.data.get("graph_size", "medium")
        if self.graph_size not in ("large", "medium", "small"):
            self.graph_size = "medium"
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName(APP)
        self.paint_watch = widgets.PaintWatch(self)
        self.build_ui()
        st = config.read(state_file())
        # 660, not 720: with its title bar the first window must fit a 1366x768 screen over a 40 px
        # taskbar at 100 % (720 + the frame was 754 px, its bottom under the taskbar)
        qws.restore(self, st.get("geometry"), default=(lk.px(1080), lk.px(660)))
        self.track = qws.NormalTracker(self)
        self.restore_sections(st.get("sections") or {})
        tab = st.get("tab")
        if tab in TABS:
            self.tabs.setCurrentIndex(TABS.index(tab))
        self.set_graph_size(self.graph_size, save=False)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.sampler.tick(self.want())
        self._have = set(self.want())
        QTimer.singleShot(250, self.tick)
        self.timer.start()

    # ------------------------------------------------------------ UI
    def build_ui(self):
        a = self.actions = {}

        def act(key, text, slot, shortcut=None):
            x = QAction(text, self)
            x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            a[key] = x
            return x

        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(act("exit", "E&xit", self.close))
        m = mb.addMenu("&Monitor")
        m.addAction(act("stop", "&Stop Monitoring", lambda: self.set_monitoring(False)))
        m.addAction(act("start", "S&tart Monitoring", lambda: self.set_monitoring(True)))
        m.addSeparator()
        m.addAction(act("refresh", "&Refresh", self.refresh_now, "F5"))
        m = mb.addMenu("&View")
        tm = m.addMenu("&Theme")
        self.theme_actions = {}
        for key, text in THEMES:
            x = tm.addAction(text)
            x.setCheckable(True)
            x.setObjectName("theme-" + key)
            x.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            self.theme_actions[key] = x
        self._check_theme()
        m = mb.addMenu("&Help")
        m.addAction(act("about", "&About %s" % DISPLAY_NAME, self.about))
        a["start"].setEnabled(False)
        central = QWidget()
        central.setObjectName("central")
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, self.lk.px(4), 0, 0)
        self.tabs = QTabWidget()
        self.tab_widgets = []
        for cls in TAB_CLASSES:
            t = cls(self)
            self.tab_widgets.append(t)
            self.tabs.addTab(t, TAB_TITLES[cls.name])
        self.tabs.currentChanged.connect(lambda _i: self.tick())        # stopped: the frozen data, drawn
        lay.addWidget(self.tabs)
        self.setCentralWidget(central)
        self.gate_text = actions.gate()

    def current(self):
        return self.tab_widgets[self.tabs.currentIndex()]

    def tab(self, name):
        return self.tab_widgets[TABS.index(name)]

    def want(self):
        if not self.isVisible() or self.isMinimized():
            return ()
        return self.current().want

    # ------------------------------------------------------------ the tick
    def tick(self):
        """The timer's step and every redraw (tab switch, a ticked process, a section opened). With
        monitoring stopped nothing new is read: the tables are drawn again from the last data (the
        filter, a new tab and sections work; they used to stay empty or stale), and only a tab whose
        data was never read since the stop gets one read."""
        if self.monitoring:
            return self._tick(sample=True)
        want = set(self.want())
        return self._tick(sample=bool(want - self._have))

    def refresh_now(self):
        """F5 / Monitor > Refresh / `--do refresh`: one fresh read now, also while monitoring is stopped
        (it did nothing then); monitoring stays as it is."""
        return self._tick(sample=True)

    def _tick(self, sample=True):
        t0 = time.perf_counter()
        idle = not self.isVisible() or self.isMinimized()
        s = self.sampler
        if sample:
            want = self.want()
            s.tick(want)
            self._have = set(want) if self.monitoring else (self._have | set(want))
            self.freq_hist.append(s.freq_pct if s.freq else 0.0)
            self.service_hist.append(min(100.0, sum(p.cpu for p in s.procs.values() if p.unit)))
            self.tcp_hist.append(float(len(s.conns)))
            self.ticks += 1
        if idle:
            self.last_tick_ms = (time.perf_counter() - t0) * 1000
            return
        alive = {(p.pid, p.start) for p in s.procs.values()}
        if self.ticked - alive:
            self.ticked &= alive
        rows = []
        cache = self._row_cache
        fresh = {}
        for p in s.procs.values():
            key = (p.pid, p.start, p.version, p.ended is not None)
            r = cache.get(key)
            if r is not None:
                rows.append(r)
                fresh[key] = r
                continue
            r = p.row()
            r["_start"] = p.start
            # rounded to what the tables show, so a row whose shown text did not change is not repainted
            r["cpu"] = round(p.cpu)
            r["hard_faults"] = round(p.faults)
            for k in ("read_bps", "write_bps", "send_bps", "receive_bps"):
                r[k] = round(r[k])
            for k in ("commit", "working_set", "shareable", "private"):
                r[k] = r[k] // 1024 * 1024
            rows.append(r)
            fresh[key] = r
        self._row_cache = fresh
        self.rows = rows
        tab = self.current()
        tab.refresh(s)
        tab.repaint_graphs()
        self.last_tick_ms = (time.perf_counter() - t0) * 1000

    def set_monitoring(self, on):
        self.monitoring = on
        self.actions["stop"].setEnabled(on)
        self.actions["start"].setEnabled(not on)
        if on:
            self.timer.start()
            self.tick()
        else:
            self.timer.stop()
        self.setWindowTitle(DISPLAY_NAME if on else "%s (Monitoring Stopped)" % DISPLAY_NAME)

    def run_later(self, fn, cb):
        th = self.worker.run(fn, cb)
        self.threads = [t for t in self.threads if t.is_alive()] + [th]

    # ------------------------------------------------------------ ticks (filter)
    def ticked_pids(self):
        return {pid for pid, _s in self.ticked}

    def ticked_names(self):
        procs = self.sampler.procs
        out = []
        for pid, st in sorted(self.ticked):
            p = procs.get(pid)
            if p is not None and p.start == st:
                out.append(p.image)
        return out

    def ticks_changed(self):
        for t in self.tab_widgets:
            for m in t.models.values():
                if m.checkable:
                    m.set_rows(list(m.rows), force=True)
        self.tick()

    def tick_pid(self, pid, on=True):
        p = self.sampler.procs.get(pid)
        if p is None:
            return False
        if on:
            self.ticked.add((pid, p.start))
        else:
            self.ticked.discard((pid, p.start))
        self.ticks_changed()
        return True

    # ------------------------------------------------------------ sections and graphs
    def section_toggled(self):
        if hasattr(self, "timer"):
            self.tick()

    def restore_sections(self, st):
        for t in self.tab_widgets:
            for sec in t.sections:
                v = st.get("%s.%s" % (t.name, sec.sid))
                if isinstance(v, bool):
                    sec.set_open(v)

    def set_graph_size(self, name, save=True):
        self.graph_size = name
        for t in self.tab_widgets:
            t.set_graph_size(name)
        if save:
            self.cfg.set("graph_size", name)

    # ------------------------------------------------------------ theme
    def theme(self):
        v = self.cfg.data.get("theme", "follow")
        return v if v in ("follow", "light", "dark") else "follow"

    def _check_theme(self):
        cur = self.theme()
        for k, x in self.theme_actions.items():
            x.setChecked(k == cur)

    def set_theme(self, value, save=True):
        if value not in ("follow", "light", "dark"):
            value = "follow"
        if save:
            self.cfg.set("theme", value)
        else:
            self.cfg.data["theme"] = value
        self._check_theme()
        f = getattr(QApplication.instance(), "_resmon_follow", None)
        if f is not None:
            f.set_pin(value)
        for t in self.tab_widgets:
            for g in t.graphs:
                g.update()

    # ------------------------------------------------------------ process actions
    def process_menu(self, row, gpos):
        """The process menu of a row. A row whose process the sampler no longer knows still
        gets the menu, every entry greyed (never nothing at all)."""
        pid = row.get("pid")
        p = self.sampler.procs.get(pid)
        m = QMenu(self)
        self.menu = m
        ended = p is None or p.ended is not None
        items = [("end", "&End Process"), ("end-tree", "End Process &Tree"), None,
                 ("chain", "&Analyze Wait Chain..."), None,
                 ("suspend", "&Suspend Process"), ("resume", "&Resume Process")]
        for it in items:
            if it is None:
                m.addSeparator()
                continue
            key, text = it
            a = m.addAction(text)
            a.setObjectName(key)
            if key == "suspend":
                sb = None if (ended or p.state in ("T", "t")) else actions.suspend_block_reason(pid, p.comm, p.cmdline)
                a.setEnabled(not ended and p.state not in ("T", "t") and sb is None)
                if sb:
                    a.setToolTip(sb)
            elif key == "resume":
                a.setEnabled(not ended and p.state in ("T", "t"))
            else:
                a.setEnabled(not ended)
            if self.gate_text and key != "chain":
                a.setEnabled(False)
                a.setToolTip(self.gate_text)
            a.triggered.connect(lambda _c=False, k=key, pid=pid, st=(p.start if p else None): self.do_action(k, pid, st))
        m.setToolTipsVisible(True)
        if gpos is not None:
            m.popup(gpos)
        return m

    def do_action(self, key, pid, start, confirm=None):
        """confirm: None = ask with a dialog; True / False = the answer (tests)."""
        if key == "chain":
            return self.show_wait_chain(pid)
        p = self.sampler.procs.get(pid)
        if p is None or p.start != start:
            return "gone"
        name = p.image
        try:
            comm, argv, warning = actions.check(pid, start, action=key)
        except actions.Refused as e:
            self.message("Resource Monitor", str(e), warn=True)
            return "refused"
        targets = [(pid, start)]
        if key == "end-tree":
            by_pid = {q.pid: q for q in self.sampler.live()}
            targets = [(c, by_pid[c].start) for c in details.children(by_pid, pid) if c in by_pid] + targets
        if key in ("end", "end-tree"):
            title = "End %s?" % name if key == "end" else "End process tree of %s?" % name
            text = ("If an open program is associated with this process, it will close and you will lose "
                    "any unsaved data.")
            if key == "end-tree":
                text = ("This ends %s and the %d process(es) it started. Open programs among them close and "
                        "unsaved data is lost." % (name, len(targets) - 1))
            if warning:
                text = warning + "\n\n" + text
            ok = confirm if confirm is not None else self.confirm(title, text, "End process" if key == "end"
                                                                  else "End process tree", red=bool(warning))
            if not ok:
                return "cancelled"
            errs = []
            for tp, ts in targets:
                try:
                    e = actions.end(tp, ts)
                except actions.Refused as ex:
                    e = str(ex)
                if e:
                    errs.append(e)
            QTimer.singleShot(2000, lambda t=list(targets): self._kill_left(t))
        elif key in ("suspend", "resume"):
            if key == "suspend":
                text = ("Suspending %s pauses it until you resume it. Any window or task waiting on it "
                        "will stop responding." % name)
                if warning:
                    text = warning + "\n\n" + text
                ok = confirm if confirm is not None else self.confirm(
                    "Suspend %s?" % name, text, "Suspend", red=bool(warning))
                if not ok:
                    return "cancelled"
            fn = actions.suspend if key == "suspend" else actions.resume
            try:
                e = fn(pid, start)
            except actions.Refused as ex:
                e = str(ex)
            errs = [e] if e else []
        else:
            return "unknown"
        if errs:
            self.message("Resource Monitor", "\n".join(errs), warn=True)
            return "error"
        QTimer.singleShot(150, self.tick)
        return "done"

    def _kill_left(self, targets):
        for tp, ts in targets:
            if actions.alive(tp, ts):
                try:
                    actions.kill(tp, ts)
                except actions.Refused:
                    pass

    def _dialog(self, title, text, red=False):
        d = QDialog(self)
        d.setWindowTitle(title)
        d.setObjectName("confirm")
        lay = QVBoxLayout(d)
        row = QHBoxLayout()
        pm = slot_pixmap("symbol.warning", 32, look.C["warn_red"] if red else look.C["text"])
        if pm is not None and not pm.isNull():
            ic = QLabel()
            ic.setPixmap(pm)
            ic.setAlignment(Qt.AlignmentFlag.AlignTop)
            row.addWidget(ic)
        t = QLabel(look.amp(text))
        t.setWordWrap(True)
        t.setObjectName("warnText" if red else "body")
        t.setMinimumWidth(self.lk.px(360))
        row.addWidget(t, 1)
        lay.addLayout(row)
        return d, lay

    def confirm(self, title, text, yes_text, red=False):
        d, lay = self._dialog(title, text, red)
        b = QHBoxLayout()
        b.addStretch(1)
        yes = QPushButton(yes_text)
        yes.setObjectName("yes")
        no = QPushButton("Cancel")
        no.setObjectName("no")
        no.setDefault(True)                     # the safe answer is the default
        yes.clicked.connect(d.accept)
        no.clicked.connect(d.reject)
        b.addWidget(yes)
        b.addWidget(no)
        lay.addLayout(b)
        self.dialogs.append(d)
        r = d.exec()
        self.dialogs.remove(d)
        return r == QDialog.DialogCode.Accepted

    def message(self, title, text, warn=False):
        d, lay = self._dialog(title, text, red=False)
        b = QHBoxLayout()
        b.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(d.accept)
        b.addWidget(ok)
        lay.addLayout(b)
        d.setModal(False)
        d.show()
        self.dialogs.append(d)
        d.finished.connect(lambda _r, dd=d: dd in self.dialogs and self.dialogs.remove(dd))
        return d

    def show_wait_chain(self, pid):
        info = details.wait_chain(pid)
        d = QDialog(self)
        d.setObjectName("waitchain")
        d.setWindowTitle("Analyze Wait Chain")
        lay = QVBoxLayout(d)
        if info.get("error"):
            head = QLabel(look.amp(info["error"]))
        else:
            head = QLabel(look.amp("%s (PID %d): %s" % (info["image"], pid, info["state"])))
        head.setWordWrap(True)
        lay.addWidget(head)
        tree = QTreeWidget()
        tree.setObjectName("chain")
        tree.setHeaderLabels(["Thread", "State", "Waits in", "On", "Other end held by"])
        for th in info.get("threads", []):
            holders = ", ".join("%s (%d)" % (n, p) for p, n in th["holders"])
            it = QTreeWidgetItem(["%s (%d)" % (th["name"], th["tid"]), th["state"],
                                  th["syscall"] or th["wchan"] or "", th["on"] or "", holders])
            tree.addTopLevelItem(it)
        for i, w in enumerate((160, 170, 120, 200, 200)):
            tree.setColumnWidth(i, self.lk.px(w))
        lay.addWidget(tree, 1)
        for n in info.get("notes", []):
            q = QLabel(look.amp(n))
            q.setObjectName("note")
            q.setWordWrap(True)
            lay.addWidget(q)
        b = QHBoxLayout()
        b.addStretch(1)
        close = QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(d.accept)
        b.addWidget(close)
        lay.addLayout(b)
        d.resize(self.lk.px(820), self.lk.px(360))
        d.setModal(False)
        d.show()
        self.dialogs.append(d)
        d.finished.connect(lambda _r, dd=d: dd in self.dialogs and self.dialogs.remove(dd))
        self.chain_info = info
        return d

    def about(self):
        t = self.theme()
        about.show_about(
            self,
            title=DISPLAY_NAME,
            version=VERSION,
            summary="Live system monitor showing per-process processor, memory, disk, and network activity.",
            features=(
                "Overview, CPU, Memory, Disk, and Network tabs with live graphs",
                "Per-process filtering across tables, plus handle, module, and port views",
                "Process controls: End, End Tree, Suspend, Resume, and Wait Chain",
            ),
            shortcuts=(
                ("F5", "Refresh readings now"),
            ),
            icon=app_icon(),
            dark=None if t == "follow" else (t == "dark"),
            scale=self.lk.s,
        )

    # ------------------------------------------------------------ state
    def closeEvent(self, ev):
        st = config.read(state_file())
        st["geometry"] = qws.save(self, self.track)
        st["tab"] = self.current().name
        st["sections"] = {"%s.%s" % (t.name, s.sid): s.is_open() for t in self.tab_widgets for s in t.sections}
        try:
            config.atomic_write(state_file(), st)
        except OSError:
            pass
        self.timer.stop()
        super().closeEvent(ev)

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == ev.Type.WindowStateChange and not self.isMinimized() and hasattr(self, "timer"):
            QTimer.singleShot(0, self.tick)

    def status(self):
        s = self.sampler
        st = {"visible": self.isVisible(), "minimized": self.isMinimized(), "tab": self.current().name,
              "monitoring": self.monitoring, "ticked": sorted(self.ticked_pids()), "graph_size": self.graph_size,
              "ticks": self.ticks, "last_tick_ms": round(self.last_tick_ms, 2),
              "costs": {k: round(v, 2) for k, v in s.costs.items()},
              "sections": {t.name: {sec.sid: sec.is_open() for sec in t.sections} for t in self.tab_widgets},
              "gate": self.gate_text, "painted": bool(self.paint_watch.painted)}
        f = getattr(QApplication.instance(), "_resmon_follow", None)
        st.update(f.status_fields(True) if f is not None and hasattr(f, "status_fields")
                  else theme.status_fields("apps", has_light=True, setting=self.theme()))
        return st

    def dump(self, rows=20):
        """Every table of the shown tab: the first rows as shown (tests)."""
        out = {}
        for sid, m in self.current().models.items():
            out[sid] = {"rows": len(m.rows), "open": self.current().is_open(sid),
                        "first": [{c.key: m.data(m.index(i, j)) for j, c in enumerate(m.cols)}
                                  for i in range(min(rows, len(m.rows)))]}
        return out


def build(scale_factor=None, sampler=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    lk = look.Look(s)
    app.setFont(lk.font())

    def restyle(c, m):                      # the ONE place that applies colours (dark / light)
        look.use(m)
        app.setStyleSheet(lk.qss())
        from .table import Table
        for w in app.allWidgets():
            if isinstance(w, Table):
                w.apply_palette()
                w.apply_widths()
        for w in app.topLevelWidgets():
            w.update()

    app._resmon_follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=theme_setting)
    app.setWindowIcon(app_icon())
    win = ResMon(lk, sampler)
    return app, win


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT)):
    """Quit at once on SIGTERM / SIGINT. Python runs a signal handler only when the interpreter
    gets control, and Qt's loop sleeps in C while nothing happens (monitoring stopped: no
    sampling timer), so the C-level handler also writes a byte into a socket pair that Qt's loop
    watches: the loop wakes, the Python handler runs. Nothing while idle.
    (Same as nfua-sticky's; a library version will replace both.)"""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


def main(tab=None):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + (tab or ""), wait=8) else 1
    app, win = build()

    def apply_setting(key, value):
        if key == "graph_size":
            win.set_graph_size(value)
        elif key == "theme":
            win.set_theme(value)       # applies AND saves (serve_hook's contract): `--set theme=` used to be
            #                            forgotten at the next start

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(win.cfg.data), apply=apply_setting,
                           state=win.status, do=lambda name, arg: (win.refresh_now(), None)[1])
        if r is not None:
            return r
        if line.startswith("SHOW"):
            t = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if t in TABS:
                win.tabs.setCurrentIndex(TABS.index(t))
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if tab in TABS:
        win.tabs.setCurrentIndex(TABS.index(tab))
    win.show()
    widgets.raise_window(win)
    win.wake = wake_on_signals(app, win.close)
    app.exec()
    server.close()
    return leave.leave(0, threads=[t for t in win.threads if t.is_alive()])

