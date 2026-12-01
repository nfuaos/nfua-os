"""The five tabs. Each tab = collapsible sections on the left, graphs on the right, and a
`refresh(win)` that fills only what is open and visible.

Ticking a process (the tick box in front of its image) adds it to the window's shared set:
every other table of every tab then shows only the ticked processes (its header says
"Filtered by ..."), and the ticked processes stay on top of the process tables."""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter
from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea,
                             QSizePolicy, QSplitter, QToolButton, QVBoxLayout, QWidget)

from nfua_common import fmt
from nfua_common.qt import crisp

from .. import details, firewall
from . import look
from .graph import Graph
from .table import Col, RowModel, Section, Table, body_with_note

# ------------------------------------------------------------------ formats


def n0(v):
    return fmt.num(int(round(v)), 0)


def n2(v):
    return fmt.num(v, 2)


def kb(v):
    return fmt.num(int(v) // 1024, 0)


def mb(v):
    return fmt.num(int(v) // (1024 * 1024), 0)


def pct0(v):
    return fmt.num(int(round(v)), 0)


def ms0(v):
    return fmt.num(int(round(v)), 0) if v is not None else ""


def loss(v):
    return fmt.num(v, 0) if v is not None else ""


def bits(v):
    """bytes per second -> 'N Kbps' / 'N Mbps' for the header summaries"""
    b = v * 8
    if b >= 1e6:
        return "%s Mbps" % fmt.num(b / 1e6, 1)
    return "%s Kbps" % fmt.num(b / 1e3, 0)


def bps_text(v):
    if v >= 1 << 20:
        return "%s MB/sec" % fmt.num(v / (1 << 20), 1)
    if v >= 1024:
        return "%s KB/sec" % fmt.num(v / 1024, 0)
    return "%s B/sec" % fmt.num(int(v), 0)


def top_bytes(top):
    return bps_text(top).replace("/sec", "/sec")


def proc_key(r):
    return (r["pid"], r.get("_start"))


def tick_key(r):
    return (r["pid"], r.get("_start"))


def dim_row(r):
    st = r.get("status")
    if st == "Terminated":
        return "ended"
    if st == "Suspended":
        return "suspended"
    return None


IMAGE = Col("image", "Image", width=150)
PID = Col("pid", "PID", str, right=True, width=60)


# ------------------------------------------------------------------ base
class Tab(QWidget):
    name = ""
    want = ("procs",)
    request_menu = pyqtSignal(object, object)            # (row dict, global pos)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.lk = win.lk
        self.sections = []
        self.graphs = []
        self.models = {}
        self.tables = {}
        split = QSplitter(Qt.Orientation.Horizontal)
        self.split = split
        left = QWidget()
        left.setObjectName("leftpane")
        self.left_split = QSplitter(Qt.Orientation.Vertical)
        self.left_split.setChildrenCollapsible(False)
        self.left_split.setHandleWidth(self.lk.px(4))
        ll = QVBoxLayout(left)
        ll.setContentsMargins(self.lk.px(6), self.lk.px(6), self.lk.px(3), self.lk.px(6))
        ll.addWidget(self.left_split)
        right = QWidget()
        right.setObjectName("rightpane")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(self.lk.px(3), self.lk.px(6), self.lk.px(6), self.lk.px(6))
        rl.setSpacing(self.lk.px(4))
        top = QHBoxLayout()
        top.addStretch(1)
        self.views = QToolButton()
        self.views.setObjectName("views")
        self.views.setText("Views ▾")
        self.views.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(self.views)
        self.size_actions = {}
        for key, text in (("large", "&Large"), ("medium", "&Medium"), ("small", "&Small")):
            a = m.addAction(text)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, k=key: self.win.set_graph_size(k))
            self.size_actions[key] = a
        self.views.setMenu(m)
        top.addWidget(self.views)
        rl.addLayout(top)
        self.graph_area = QScrollArea()
        self.graph_area.setObjectName("graphs")
        self.graph_area.setWidgetResizable(True)
        self.graph_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.graph_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("graphsInner")
        self.graph_box = QVBoxLayout(inner)
        self.graph_box.setContentsMargins(0, 0, 0, 0)
        self.graph_box.setSpacing(self.lk.px(6))
        self.graph_area.setWidget(inner)
        rl.addWidget(self.graph_area, 1)
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        self.build()
        self.graph_box.addStretch(1)
        QTimer.singleShot(0, lambda: split.setSizes([self.lk.px(760), self.lk.px(300)]))

    # -------------------------------------------------------- building
    def add_table(self, sid, title, cols, key, checkable=False, open_=True, note=None, top=None, sort=None):
        model = RowModel(cols, key, checkable=checkable)
        if checkable:
            model.ticked = self.win.ticked
            model.tick_key = tick_key
            model.ticked_changed.connect(self.win.ticks_changed)
        model.dim = dim_row
        tv = Table(model, self.lk)
        if sort is not None:
            tv.sortByColumn(sort[0], sort[1])
        tv.menu_requested.connect(lambda r, gpos, t=tv: self._menu(t, r, gpos))
        body = body_with_note(tv, note, top) if (note is not None or top is not None) else tv
        sec = Section(sid, title, body, self.lk, open_)
        sec.changed.connect(self.win.section_toggled)
        self.left_split.addWidget(sec)
        self.sections.append(sec)
        self.models[sid] = model
        self.tables[sid] = tv
        return sec

    def add_widget_section(self, sid, title, widget, open_=True):
        sec = Section(sid, title, widget, self.lk, open_)
        sec.changed.connect(self.win.section_toggled)
        self.left_split.addWidget(sec)
        self.sections.append(sec)
        return sec

    def add_graph(self, g):
        self.graph_box.addWidget(g)
        self.graphs.append(g)
        return g

    def _menu(self, tv, r, gpos):
        m = tv.model()
        row = m.rows[r] if 0 <= r < len(m.rows) else None
        if row is not None and row.get("pid"):
            self.win.process_menu(row, gpos)

    def section(self, sid):
        return next(s for s in self.sections if s.sid == sid)

    def is_open(self, sid):
        return self.section(sid).is_open()

    def fill(self, sid, rows):
        if self.is_open(sid):
            self.models[sid].set_rows(rows, view=self.tables[sid])

    def filtered(self, rows):
        """Rows of the ticked processes only, when anything is ticked."""
        t = self.win.ticked_pids()
        if not t:
            return rows
        return [r for r in rows if r.get("pid") in t]

    def filter_part(self):
        names = self.win.ticked_names()
        return [(None, "Filtered by " + ", ".join(names))] if names else []

    def build(self):
        raise NotImplementedError

    def refresh(self, s):
        raise NotImplementedError

    def repaint_graphs(self):
        for g in self.graphs:
            if g.isVisible():
                g.update()

    def set_graph_size(self, name):
        for k, a in self.size_actions.items():
            a.setChecked(k == name)
        for g in self.graphs:
            g.set_size(name)


def cpu_cols():
    return [IMAGE, PID, Col("description", "Description", width=170), Col("status", "Status", width=80),
            Col("threads", "Threads", n0, right=True, width=62), Col("cpu", "CPU", pct0, right=True, width=48),
            Col("cpu_avg", "Average CPU", n2, right=True, width=86)]


def mem_cols():
    return [IMAGE, PID, Col("hard_faults", "Hard Faults/sec", n0, right=True, width=104),
            Col("commit", "Commit (KB)", kb, right=True, width=90),
            Col("working_set", "Working Set (KB)", kb, right=True, width=112),
            Col("shareable", "Shareable (KB)", kb, right=True, width=100),
            Col("private", "Private (KB)", kb, right=True, width=90)]


def rate_cols(a="read_bps", b="write_bps", ta="Read (B/sec)", tb="Write (B/sec)", extra=()):
    return [IMAGE, PID] + list(extra) + [Col(a, ta, n0, right=True, width=96), Col(b, tb, n0, right=True, width=96),
                                         Col("total_bps", "Total (B/sec)", n0, right=True, width=96)]


DESC = Qt.SortOrder.DescendingOrder
ASC = Qt.SortOrder.AscendingOrder


def proc_rows(s):
    out = []
    for p in s.procs.values():
        r = p.row()
        r["_start"] = p.start
        out.append(r)
    return out


# ------------------------------------------------------------------ Overview
class OverviewTab(Tab):
    name = "overview"
    want = ("procs", "io", "net", "freq")

    def build(self):
        self.add_table("cpu", "CPU", cpu_cols(), proc_key, checkable=True, sort=(6, DESC))
        self.add_table("disk", "Disk", rate_cols(), proc_key, sort=(4, DESC))
        self.add_table("network", "Network", rate_cols("send_bps", "receive_bps", "Send (B/sec)", "Receive (B/sec)",
                                                       (Col("address", "Address", width=130),)),
                       lambda r: (r["pid"], r["address"]), sort=(5, DESC))
        self.add_table("memory", "Memory", mem_cols(), proc_key, sort=(4, DESC))
        s = self.win.sampler
        self.add_graph(Graph("CPU", [(lambda: s.hist["cpu"], "cpu", True), (lambda: self.win.freq_hist, "cpu2", False)],
                             self.lk, value_text=lambda: "%s%%" % pct0(s.cpu_total)))
        self.add_graph(Graph("Disk", [(lambda: s.hist["disk_bps"], "disk", True)], self.lk, scale="auto",
                             fmt_top=top_bytes, floor=1024 * 100))
        self.add_graph(Graph("Network", [(lambda: s.hist["net_bps"], "net", True)], self.lk, scale="auto",
                             fmt_top=lambda t: bits(t), floor=1024 * 12.5))
        self.add_graph(Graph("Memory", [(lambda: s.hist["faults"], "mem", True)], self.lk, scale="auto",
                             fmt_top=lambda t: "%s Hard Faults/sec" % n0(t), floor=100))

    def refresh(self, s):
        rows = self.win.rows
        self.fill("cpu", rows)
        disk = [dict(r, total_bps=r["read_bps"] + r["write_bps"]) for r in self.filtered(rows)
                if r["read_bps"] + r["write_bps"] > 0]
        self.fill("disk", disk)
        net = [dict(a, _start=None) for a in self.filtered(s.net_activity)]
        self.fill("network", net)
        self.fill("memory", self.filtered(rows))
        fp = self.filter_part()
        self.section("cpu").header.set_parts([("cpu", "%s%% CPU Usage" % pct0(s.cpu_total)),
                                              ("cpu2", ("%s%% Maximum Frequency" % pct0(s.freq_pct)) if s.freq
                                               else "Maximum Frequency n/a")])
        self.section("disk").header.set_parts([("disk", "%s Disk I/O" % bps_text(sum(s.disk_total))),
                                               ("disk2", "%s%% Highest Active Time" % pct0(s.disk_busiest))] + fp)
        util = max([a["util"] for a in s.adapters.values()] + [0.0])
        self.section("network").header.set_parts([("net", "%s Network I/O" % bits(sum(s.net_total))),
                                                  ("net2", "%s%% Network Utilization" % pct0(util))] + fp)
        self.section("memory").header.set_parts([("mem", "%s Hard Faults/sec" % n0(s.hard_faults)),
                                                 ("mem2", "%s%% Used Physical Memory" % pct0(s.mem.get("used_pct", 0)))]
                                                + fp)


# ------------------------------------------------------------------ CPU
class CpuTab(Tab):
    name = "cpu"
    want = ("procs", "freq")

    def build(self):
        self.add_table("processes", "Processes", cpu_cols(), proc_key, checkable=True, sort=(6, DESC))
        self.add_table("services", "Services",
                       [Col("name", "Name", width=160), PID, Col("description", "Description", width=220),
                        Col("status", "Status", width=70), Col("group", "Group", width=60),
                        Col("cpu", "CPU", pct0, right=True, width=48),
                        Col("cpu_avg", "Average CPU", n2, right=True, width=86)],
                       lambda r: (r["unit"], r["pid"]), sort=(6, DESC))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search Handles")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.run_search)
        self.search.textChanged.connect(lambda t: (not t) and self.clear_search())
        self.search_note = QLabel("")
        self.search_note.setObjectName("note")
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.search_note, 1)
        tl.addWidget(self.search)
        self.search.setFixedWidth(self.lk.px(220))
        self.add_table("handles", "Associated Handles",
                       [IMAGE, PID, Col("type", "Type", width=80), Col("name", "Handle Name", width=420)],
                       lambda r: (r["pid"], r["fd"]), open_=False, top=top, sort=(1, ASC))
        self.add_table("modules", "Associated Modules",
                       [IMAGE, PID, Col("name", "Module Name", width=180), Col("version", "Version", width=80),
                        Col("path", "Full Path", width=360)],
                       lambda r: (r["pid"], r["path"]), open_=False, sort=(2, ASC))
        self.search_rows = None
        self.detail_for = None
        s = self.win.sampler
        self.add_graph(Graph("CPU - Total", [(lambda: s.hist["cpu"], "cpu", True), (lambda: self.win.freq_hist, "cpu2", False)],
                             self.lk, value_text=lambda: "%s%%" % pct0(s.cpu_total)))
        self.add_graph(Graph("Service CPU Usage", [(lambda: self.win.service_hist, "cpu", True)], self.lk))
        self.core_grid = QWidget()
        self.core_lay = QGridLayout(self.core_grid)
        self.core_lay.setContentsMargins(0, 0, 0, 0)
        self.core_lay.setSpacing(self.lk.px(6))
        self.core_graphs = []
        self.graph_box.addWidget(self.core_grid)

    def ensure_cores(self, n):
        s = self.win.sampler
        while len(self.core_graphs) < n:
            i = len(self.core_graphs)
            g = Graph("CPU %d" % i, [(lambda i=i: s.hist["core%d" % i], "cpu", True)], self.lk,
                      size=self.win.graph_size)
            self.core_lay.addWidget(g, i // 2, i % 2)
            self.core_graphs.append(g)
            self.graphs.append(g)

    def run_search(self):
        text = self.search.text().strip()
        if not text:
            self.clear_search()
            return
        rows, denied = details.find_handles(text, self.win.sampler.live())
        self.search_rows = rows
        note = "%d handle(s) match “%s”" % (len(rows), text)
        if denied:
            note += " (%d processes of other users not searched: Access denied)" % denied
        self.search_note.setText(look.amp(note))
        self.section("handles").set_open(True)
        self.models["handles"].set_rows(list(rows), force=True, view=self.tables["handles"])

    def clear_search(self):
        self.search_rows = None
        self.search_note.setText("")
        self.detail_for = None

    def refresh(self, s):
        rows = self.win.rows
        self.fill("processes", rows)
        self.fill("services", details.services([p for p in s.procs.values()
                                                if p.pid in self.win.ticked_pids()] if self.win.ticked
                                               else list(s.procs.values())))
        fp = self.filter_part()
        self.section("processes").header.set_parts([("cpu", "%s%% CPU Usage" % pct0(s.cpu_total)),
                                                    ("cpu2", ("%s%% Maximum Frequency" % pct0(s.freq_pct)) if s.freq
                                                     else "Maximum Frequency n/a")])
        svc = sum(p.cpu for p in s.procs.values() if p.unit)
        self.section("services").header.set_parts([("cpu", "%s%% Service CPU Usage" % pct0(svc))] + fp)
        ticked = self.win.ticked_pids()
        key = tuple(sorted(ticked))
        if self.search_rows is None:
            if (self.is_open("handles") or self.is_open("modules")) and key != self.detail_for:
                self.detail_for = key
                hs, ms, denied = [], [], 0
                for p in s.live():
                    if p.pid in ticked:
                        h, d1 = details.handles(p.pid, p.image)
                        m, d2 = details.modules(p.pid, p.image)
                        hs += h
                        ms += m
                        denied += d1 or d2
                self.models["handles"].set_rows(hs, force=True, view=self.tables["handles"])
                self.models["modules"].set_rows(ms, force=True, view=self.tables["modules"])
                note = "" if ticked else "Tick processes above to see their handles and modules, or search."
                if denied:
                    note = "Access denied for %d ticked process(es) of other users." % denied
                self.search_note.setText(look.amp(note))
        self.section("handles").header.set_parts(fp if self.search_rows is None else
                                                 [(None, "Search results")])
        self.section("modules").header.set_parts(fp)
        self.ensure_cores(len(s.cpu_cores))


# ------------------------------------------------------------------ Memory
class MemoryBar(QWidget):
    """The physical memory bar: hardware reserved, in use, modified, standby, free; numbers below."""
    PARTS = (("reserved", "Hardware Reserved", "graph_frame"), ("in_use", "In Use", "disk"),
             ("modified", "Modified", "net"), ("standby", "Standby", "cpu"), ("free", "Free", "graph_grid"))

    def __init__(self, lk):
        super().__init__()
        self.lk = lk
        self.mem = {}
        # as tall as what it draws (bar + legend + four lines): at 150 px the last line ("Installed") was cut
        self.setMinimumHeight(self.content_height())
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def content_height(self):
        px = self.lk.px
        return px(12) + px(30) + px(10) + px(46) + 4 * px(17) + px(12)

    def set_mem(self, m):
        if m != self.mem:
            self.mem = dict(m)
            self.update()

    def paintEvent(self, _e):
        c = look.C
        px = self.lk.px
        m = self.mem
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c["table"]))
        f = self.lk.font(12)
        fb = self.lk.font(12, bold=True)
        if not m:
            p.end()
            return
        parts = [max(0, m.get(key, 0) or 0) for key, _l, _c in self.PARTS]
        # never more than the frame: when the parts add up to more than the installed size (an estimate,
        # rounding) the bar used to run past its right edge; a negative part used to move it back
        total = max(1, m.get("installed") or m.get("total", 1), sum(parts))
        x0, y0, w, h = px(12), px(12), self.width() - px(24), px(30)
        x = x0
        p.save()
        p.setClipRect(QRectF(x0, y0, max(0, w), h))
        for (key, _label, ck), v in zip(self.PARTS, parts):
            ww = w * v / total
            if ww > 0:
                p.fillRect(QRectF(x, y0, ww, h), QColor(c[ck]))
            x += ww
        p.restore()
        p.setPen(QColor(c["graph_frame"]))
        p.drawRect(QRectF(x0, y0, w, h))
        # legend under the bar
        y = y0 + h + px(10)
        col_w = w / 5.0
        for i, (key, label, ck) in enumerate(self.PARTS):
            lx = x0 + col_w * i
            p.fillRect(QRectF(lx, y + px(3), px(10), px(10)), QColor(c[ck]))
            room = max(1, int(col_w - px(16)))
            crisp.draw_text(p, QRectF(lx + px(14), y, col_w - px(16), px(16)), Qt.AlignmentFlag.AlignLeft,
                            QFontMetrics(fb).elidedText(label, Qt.TextElideMode.ElideRight, room),
                            QColor(c["table_text"]), fb)
            crisp.draw_text(p, QRectF(lx + px(14), y + px(16), col_w - px(16), px(16)), Qt.AlignmentFlag.AlignLeft,
                            "%s MB" % mb(m.get(key, 0)), QColor(c["table_text"]), f)
        y += px(46)
        lines = (("Available", m.get("available", 0)), ("Cached", m.get("cached", 0)),
                 ("Total", m.get("total", 0)),
                 ("Installed" if m.get("installed_source") == "modules" else "Installed (est.)", m.get("installed", 0)))
        for i, (label, v) in enumerate(lines):
            crisp.draw_text(p, QRectF(x0 + px(14), y + i * px(17), px(120), px(16)), Qt.AlignmentFlag.AlignLeft,
                            label, QColor(c["text_dim"]), f)
            crisp.draw_text(p, QRectF(x0 + px(134), y + i * px(17), px(160), px(16)), Qt.AlignmentFlag.AlignLeft,
                            "%s MB" % mb(v), QColor(c["table_text"]), f)
        p.end()


class MemoryTab(Tab):
    name = "memory"
    want = ("procs",)

    def build(self):
        self.add_table("processes", "Processes", mem_cols(), proc_key, checkable=True, sort=(4, DESC))
        self.bar = MemoryBar(self.lk)
        self.add_widget_section("physical", "Physical Memory", self.bar)
        s = self.win.sampler
        self.add_graph(Graph("Used Physical Memory", [(lambda: s.hist["mem"], "mem", True)], self.lk,
                             value_text=lambda: "%s%%" % pct0(s.mem.get("used_pct", 0))))
        self.add_graph(Graph("Commit Charge", [(lambda: s.hist["commit"], "mem", True)], self.lk,
                             value_text=lambda: "%s%%" % pct0(s.hist["commit"][-1] if s.hist["commit"] else 0)))
        self.add_graph(Graph("Hard Faults/sec", [(lambda: s.hist["faults"], "mem", True)], self.lk, scale="auto",
                             fmt_top=lambda t: n0(t), floor=100))

    def refresh(self, s):
        self.fill("processes", self.win.rows)
        m = s.mem
        self.section("processes").header.set_parts([("mem", "%s%% Used Physical Memory" % pct0(m.get("used_pct", 0)))])
        self.section("physical").header.set_parts([(None, "%s MB In Use" % mb(m.get("in_use", 0))),
                                                   (None, "%s MB Available" % mb(m.get("available", 0)))])
        if self.is_open("physical"):
            self.bar.set_mem(m)


# ------------------------------------------------------------------ Disk
class DiskTab(Tab):
    name = "disk"
    want = ("procs", "io", "files")

    def build(self):
        self.add_table("processes", "Processes with Disk Activity", rate_cols(), proc_key, checkable=True,
                       sort=(4, DESC))
        self.files_note = QLabel("Per file: from the file positions of your own processes. Positioned and mapped "
                                 "reads / writes and other users' processes are not seen without root.")
        self.files_note.setObjectName("note")
        self.files_note.setWordWrap(True)
        self.add_table("files", "Disk Activity", rate_cols(extra=(Col("file", "File", width=330),)),
                       lambda r: (r["pid"], r["file"]), note=self.files_note, sort=(5, DESC))
        self.add_table("storage", "Storage",
                       [Col("mount", "Logical Disk", width=200), Col("disk", "Physical Disk", width=100),
                        Col("active", "Active Time (%)", pct0, right=True, width=104),
                        Col("free", "Available Space (MB)", mb, right=True, width=136),
                        Col("total", "Total Space (MB)", mb, right=True, width=120),
                        Col("queue", "Disk Queue Length", n2, right=True, width=120)],
                       lambda r: r["mount"], sort=(0, ASC))
        s = self.win.sampler
        self.add_graph(Graph("Disk", [(lambda: s.hist["disk_bps"], "disk", True)], self.lk, scale="auto",
                             fmt_top=top_bytes, floor=1024 * 100))
        self.disk_graphs = {}
        self.storage_at = -1e9
        self.storage_rows = []

    def refresh(self, s):
        rows = [dict(r, total_bps=r["read_bps"] + r["write_bps"]) for r in self.win.rows
                if r["read_bps"] + r["write_bps"] > 0 or r["pid"] in self.win.ticked_pids()]
        self.fill("processes", rows)
        self.fill("files", self.filtered(s.file_activity))
        import time
        now = time.monotonic()
        if self.is_open("storage") and now - self.storage_at > 5:
            self.storage_at = now
            self.storage_rows = s.storage()
        st = [dict(r, active=s.disks.get(r["disk"], {}).get("active", 0.0),
                   queue=s.disks.get(r["disk"], {}).get("queue", 0.0)) for r in self.storage_rows]
        self.fill("storage", st)
        fp = self.filter_part()
        self.section("processes").header.set_parts([("disk", "%s Disk I/O" % bps_text(sum(s.disk_total))),
                                                    ("disk2", "%s%% Highest Active Time" % pct0(s.disk_busiest))])
        self.section("files").header.set_parts(fp)
        self.section("storage").header.set_parts([(None, "%d disk(s)" % len(s.disks))])
        for name in s.disks:
            if name not in self.disk_graphs:
                g = Graph("%s Queue Length" % name, [(lambda n=name: s.hist["disk_queue:" + n], "disk", True)],
                          self.lk, scale="auto", fmt_top=lambda t: n2(t), floor=1.0, size=self.win.graph_size,
                          value_text=lambda n=name: "%s%% Active" % pct0(s.disks.get(n, {}).get("active", 0)))
                self.graph_box.insertWidget(self.graph_box.count() - 1, g)
                self.graphs.append(g)
                self.disk_graphs[name] = g


# ------------------------------------------------------------------ Network
class NetworkTab(Tab):
    name = "network"
    want = ("procs", "net", "listen")

    def build(self):
        self.add_table("processes", "Processes with Network Activity",
                       rate_cols("send_bps", "receive_bps", "Send (B/sec)", "Receive (B/sec)"), proc_key,
                       checkable=True, sort=(4, DESC))
        self.add_table("activity", "Network Activity",
                       rate_cols("send_bps", "receive_bps", "Send (B/sec)", "Receive (B/sec)",
                                 (Col("address", "Address", width=150),)),
                       lambda r: (r["pid"], r["address"]), sort=(5, DESC))
        self.add_table("tcp", "TCP Connections",
                       [IMAGE, PID, Col("local", "Local Address", width=130), Col("lport", "Local Port", str, True, 74),
                        Col("remote", "Remote Address", width=130), Col("rport", "Remote Port", str, True, 84),
                        Col("loss", "Packet Loss (%)", loss, True, 100), Col("latency_ms", "Latency (ms)", ms0, True, 86)],
                       lambda r: (r["inode"], r["lport"], r["remote"], r["rport"]), sort=(0, ASC))
        self.add_table("listen", "Listening Ports",
                       [IMAGE, PID, Col("address", "Address", width=130), Col("port", "Port", str, True, 60),
                        Col("protocol", "Protocol", width=64), Col("firewall", "Firewall Status", width=160)],
                       lambda r: (r["inode"], r["protocol"], r["address"], r["port"]), open_=False, sort=(3, ASC))
        s = self.win.sampler
        self.add_graph(Graph("Network", [(lambda: s.hist["net_bps"], "net", True)], self.lk, scale="auto",
                             fmt_top=lambda t: bits(t), floor=1024 * 12.5))
        self.add_graph(Graph("TCP Connections", [(lambda: self.win.tcp_hist, "net", True)], self.lk, scale="auto",
                             fmt_top=lambda t: n0(t), floor=10))
        self.adapter_graphs = {}
        self.fw = None
        self.fw_at = -1e9

    def firewall_now(self):
        import time
        now = time.monotonic()
        if now - self.fw_at > 30:
            self.fw_at = now
            self.win.run_later(firewall.read, self._got_fw)
        return self.fw

    def _got_fw(self, fw):
        self.fw = fw

    def refresh(self, s):
        rows = [dict(r, total_bps=r["send_bps"] + r["receive_bps"]) for r in self.win.rows
                if r["send_bps"] + r["receive_bps"] > 0 or r["pid"] in self.win.ticked_pids()]
        self.fill("processes", rows)
        self.fill("activity", self.filtered(s.net_activity))
        self.fill("tcp", self.filtered(s.conns))
        if self.is_open("listen"):
            fw = self.firewall_now()
            lst = [dict(r, firewall=firewall.status_of(fw, r["port"], r["protocol"]) if fw else "")
                   for r in self.filtered(s.listen)]
            self.fill("listen", lst)
        fp = self.filter_part()
        util = max([a["util"] for a in s.adapters.values()] + [0.0])
        self.section("processes").header.set_parts([("net", "%s Network I/O" % bits(sum(s.net_total))),
                                                    ("net2", "%s%% Network Utilization" % pct0(util))])
        self.section("activity").header.set_parts(fp)
        self.section("tcp").header.set_parts([(None, "%d Active TCP Connections" % len(s.conns))] + fp)
        self.section("listen").header.set_parts(fp)
        for name, a in s.adapters.items():
            if name not in self.adapter_graphs:
                g = Graph(name, [(lambda n=name: s.hist["net_util:" + n], "net", True)], self.lk,
                          size=self.win.graph_size,
                          value_text=lambda n=name: "%s%% Network Utilization" % n2(s.adapters.get(n, {}).get("util", 0)))
                self.graph_box.insertWidget(self.graph_box.count() - 1, g)
                self.graphs.append(g)
                self.adapter_graphs[name] = g


TAB_CLASSES = (OverviewTab, CpuTab, MemoryTab, DiskTab, NetworkTab)

