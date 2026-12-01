"""The window on a private hidden screen (run through nfua_hidden), at the session scale.

    gui_test.py dark|light     every tab, screenshots, ticks / filter, menus, actions on stand-ins,
                               wait chain, graph sizes, sections, minimised = no table work
Never touches :0 or the real theme file; signals only the test's own stand-ins (by pid)."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
os.environ["NFUA_SHELL_THEME"] = PASS
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common import automation, scale, testing   # noqa: E402
for k in automation.keys():
    del os.environ[k]
scale.qt_scaling_off("nfua-resmon")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common.testing import hidden, keys, mouse   # noqa: E402
from PyQt6.QtGui import QColor   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu   # noqa: E402

import standins   # noqa: E402
from nfua_resmon import TABS   # noqa: E402
from nfua_resmon.ui import app as appmod   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
CACHE = os.path.join(os.path.expanduser("~/.cache"), "nfua-resmon-tests")
disk_dir = os.path.join(CACHE, "gui-%d" % os.getpid())
os.makedirs(disk_dir, exist_ok=True)
fw = os.path.join(disk_dir, "fw.sh")
with open(fw, "w") as f:
    f.write('#!/bin/sh\necho \'{"enabled": true, "defaults": {"incoming": "drop"}, "inbound": []}\'\n')
os.chmod(fw, 0o755)
os.environ["NFUA_RESMON_FIREWALL"] = fw


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


def shot(name):
    p = os.path.join(SHOTS, "%s-%s.png" % (name, PASS))
    hidden.shot(p, int(win.winId()))
    return p


s_factor = float(os.environ.get("NFUA_RESMON_TEST_SCALE", "2"))
app, win = appmod.build(scale_factor=s_factor)
writer, _ = standins.start("writer", os.path.join(disk_dir, "data.bin"))
net, info = standins.start("net")
sleeper, _ = standins.start("sleep")
try:
    win.resize(int(1100 * s_factor), int(760 * s_factor))
    win.show()
    t.ok(until(lambda: win.paint_watch.painted, 8), "the window paints")
    t.ok(until(lambda: win.ticks >= 3, 8), "it ticks once a second")
    # ------------------------------------------------------------ every tab
    for i, name in enumerate(TABS):
        win.tabs.setCurrentIndex(i)
        spin(100)
        until(lambda: list(win.dump().values())[0]["rows"] > 0, 6)
        until(lambda: False, 1.0)
        dump = win.dump()
        t.eq(win.current().name, name, "tab %s shows" % name)
        first = list(dump.values())[0]
        t.ok(first["rows"] > 0, "%s: its first table has rows" % name, {k: v["rows"] for k, v in dump.items()})
        shot("tab-%s" % name)
        t.ok(all(g.paints > 0 for g in win.current().graphs if g.isVisible()), "%s: graphs painted" % name)
    short = []
    for tb in win.tab_widgets:
        for sid, tv in tb.tables.items():
            for i in range(tv.model().columnCount()):
                if tv.header().sectionSize(i) < tv.header().sectionSizeHint(i):
                    short.append("%s/%s/%s" % (tb.name, sid, tv.model().cols[i].title))
    t.eq(short, [], "every column heading fits (text, padding, sort arrow)")
    win.tabs.setCurrentIndex(0)
    until(lambda: False, 1.2)
    ov = win.dump()
    t.ok(any(r["pid"] == str(writer.pid) for r in ov["disk"]["first"]),
         "Overview > Disk lists the writing stand-in", ov["disk"]["first"][:3])
    # ------------------------------------------------------------ tick a process: filter everywhere
    t.ok(win.tick_pid(net.pid), "tick the net stand-in")
    until(lambda: False, 1.2)
    m = win.tab("overview").models["cpu"]
    t.eq(m.rows[0]["pid"], net.pid, "the ticked process moves to the top of the process table")
    net_rows = win.tab("overview").models["network"].rows
    t.ok(net_rows and all(r["pid"] == net.pid for r in net_rows), "Overview > Network shows only the ticked process",
         [(r["pid"], r["address"]) for r in net_rows][:4])
    t.ok(any("Filtered by" in (txt or "") for _c, txt in win.tab("overview").section("network").header.parts),
         "the section header says it is filtered")
    win.tabs.setCurrentIndex(TABS.index("network"))
    until(lambda: False, 2.3)
    tcp = win.tab("network").models["tcp"].rows
    t.ok(tcp and all(r["pid"] == net.pid for r in tcp), "Network > TCP Connections filtered to the ticked process")
    win.tab("network").section("listen").set_open(True)
    until(lambda: win.tab("network").models["listen"].rows and win.tab("network").fw is not None, 5)
    win.tick()
    lst = win.tab("network").models["listen"].rows
    t.ok(any(r["port"] == int(info[0]) and r["firewall"] == "Not allowed" for r in lst),
         "Listening Ports: the stand-in's port with its firewall status", lst[:3])
    shot("network-filtered")
    win.tabs.setCurrentIndex(TABS.index("cpu"))
    cpu = win.tab("cpu")
    cpu.section("handles").set_open(True)
    cpu.section("modules").set_open(True)
    until(lambda: cpu.models["handles"].rows and cpu.models["modules"].rows, 4)
    t.ok(any(r["type"] == "Socket" for r in cpu.models["handles"].rows), "CPU > handles of the ticked process")
    t.ok(any(".so" in r["name"] for r in cpu.models["modules"].rows), "CPU > modules of the ticked process")
    cpu.search.setText("data.bin")
    cpu.run_search()
    t.ok(any(r["pid"] == writer.pid for r in cpu.models["handles"].rows), "handle search finds the writer's file")
    shot("cpu-handles")
    cpu.search.setText("no&such")
    cpu.run_search()
    t.ok("no&&such" in cpu.search_note.text(), "a searched text with & is doubled in the note label", cpu.search_note.text())
    cpu.search.clear()
    win.tick_pid(net.pid, False)
    until(lambda: False, 1.2)
    t.eq(win.ticked, set(), "untick")
    # ------------------------------------------------------------ Monitoring stopped: F5, tabs, filter still work
    win.tabs.setCurrentIndex(TABS.index("overview"))
    until(lambda: False, 1.2)
    win.set_monitoring(False)
    n0 = win.ticks
    win.tabs.setCurrentIndex(TABS.index("memory"))
    spin(150)
    t.ok(win.tab("memory").models["processes"].rowCount() > 0, "stopped: a tab switch still shows the (frozen) rows")
    t.eq(win.ticks, n0, "... without a new read (memory needs only the process list read before the stop)")
    win.tabs.setCurrentIndex(TABS.index("network"))
    spin(200)
    t.ok(win.tab("network").models["tcp"].rowCount() > 0, "stopped: the Network tab gets one read, then its rows show")
    n1 = win.ticks
    win.tabs.setCurrentIndex(TABS.index("overview"))
    spin(150)
    win.tabs.setCurrentIndex(TABS.index("network"))
    spin(150)
    t.eq(win.ticks, n1, "stopped: back and forth needs no new read")
    win.tick_pid(net.pid)
    spin(150)
    tcp = win.tab("network").models["tcp"].rows
    t.ok(tcp and all(r["pid"] == net.pid for r in tcp), "stopped: ticking a process still filters the tables")
    win.tick_pid(net.pid, False)
    spin(150)
    t.ok(len({r["pid"] for r in win.tab("network").models["tcp"].rows}) > 1 or not tcp,
         "stopped: unticking shows every process again")
    win.actions["refresh"].trigger()
    spin(100)
    t.eq((win.ticks, win.monitoring), (n1 + 1, False), "stopped: F5 reads once and monitoring stays stopped")
    t.ok(not win.timer.isActive(), "... no timer started")
    win.set_monitoring(True)
    t.ok(until(lambda: win.ticks >= n1 + 3, 4), "Start Monitoring: ticks again")
    # ------------------------------------------------------------ real clicks: select, right-click, Menu key
    from nfua_common.qt import widgets as qwidgets
    from nfua_resmon.ui import look as lookmod
    win.tabs.setCurrentIndex(0)
    until(lambda: False, 1.2)
    qwidgets.raise_window(win)
    keys.target(int(win.winId()))
    keys.wait_active(int(win.winId()))
    tv = win.tab("overview").tables["cpu"]
    tm = tv.model()

    def dev_point(r, col):
        rect = tv.visualRect(tm.index(r, col))
        g = tv.viewport().mapToGlobal(rect.center())
        dpr = tv.devicePixelRatioF()
        return int(g.x() * dpr), int(g.y() * dpr)

    def row_pixel(r):
        """Colour in the empty left part of the PID cell (right-aligned text) of row r."""
        img = tv.viewport().grab().toImage()
        rect = tv.visualRect(tm.index(r, 1))
        dpr = img.devicePixelRatio()
        return img.pixelColor(int((rect.left() + 3) * dpr), int(rect.center().y() * dpr)).name()

    def key_of(r):
        return tm.keys[r]

    win.set_monitoring(False)               # no re-sorting while points are computed and clicked
    spin(200)
    mouse.click(*dev_point(2, 2))
    spin(250)
    sel = [i.row() for i in tv.selectionModel().selectedRows()]
    t.eq(len(sel), 1, "a real left click selects one row", sel)
    k_sel = key_of(sel[0]) if sel else None
    t.ok(tv.hasFocus(), "the clicked table has the focus")
    t.eq(row_pixel(sel[0]) if sel else None, QColor(lookmod.C["row_sel"]).name(),
         "the selected row is painted in the selection colour (whole row)")
    other = 4 if sel and sel[0] != 4 else 5
    t.eq(row_pixel(other), QColor(lookmod.C["table"]).name(), "a row not selected keeps the list colour")
    t.eq(tm.is_ticked(tm.rows[sel[0]]) if sel else None, False, "a click on the row (not the box) ticks nothing")
    keys.press("Down")
    spin(250)
    sel2 = [i.row() for i in tv.selectionModel().selectedRows()]
    t.ok(sel2 and k_sel is not None and key_of(sel2[0]) == key_of(sel[0] + 1), "keyboard Down moves the selection", sel2)
    mouse.click(*dev_point(3, 2), button=3)
    t.ok(until(lambda: isinstance(QApplication.activePopupWidget(), QMenu), 3), "a real right-click opens a menu")
    pop = QApplication.activePopupWidget()
    names = [a.objectName() for a in pop.actions() if a.objectName()] if pop else []
    t.eq(names, ["end", "end-tree", "chain", "suspend", "resume"], "the right-click menu has the process entries")
    rsel = [i.row() for i in tv.selectionModel().selectedRows()]
    t.eq(rsel, [3], "the right-clicked row is selected first")
    shot("rightclick-menu")
    keys.press("Escape")
    t.ok(until(lambda: QApplication.activePopupWidget() is None, 3), "Escape closes the menu")
    keys.press("Menu")
    t.ok(until(lambda: isinstance(QApplication.activePopupWidget(), QMenu), 3), "the Menu key opens the same menu")
    keys.press("Escape")
    until(lambda: QApplication.activePopupWidget() is None, 3)
    for sid in ("disk", "network", "memory"):
        tv2 = win.tab("overview").tables[sid]
        if tv2.model().rowCount() == 0 or not tv2.isVisible():
            continue
        rect = tv2.visualRect(tv2.model().index(0, 0))
        g = tv2.viewport().mapToGlobal(rect.center())
        mouse.click(int(g.x() * tv2.devicePixelRatioF()), int(g.y() * tv2.devicePixelRatioF()), button=3)
        ok = until(lambda: isinstance(QApplication.activePopupWidget(), QMenu), 3)
        t.ok(ok, "Overview > %s: right-click opens the menu" % sid)
        t.eq([i.row() for i in tv2.selectionModel().selectedRows()], [0], "Overview > %s: right-clicked row selected" % sid)
        keys.press("Escape")
        until(lambda: QApplication.activePopupWidget() is None, 3)
    # the selection stays on its process while the list re-sorts (the test's own long-lived stand-in)
    net_row = next(i for i, r in enumerate(tm.rows) if r["pid"] == net.pid)
    tv.scrollTo(tm.index(net_row, 0))
    spin(150)
    mouse.click(*dev_point(net_row, 2))
    spin(200)
    t.eq([tm.rows[i.row()]["pid"] for i in tv.selectionModel().selectedRows()], [net.pid], "click the stand-in's row")
    win.set_monitoring(True)
    until(lambda: False, 2.3)
    t.eq([tm.rows[i.row()]["pid"] for i in tv.selectionModel().selectedRows()], [net.pid],
         "the selection stays on the same process across refreshes")
    m_gone = win.process_menu({"pid": 999999999}, None)
    t.ok(m_gone is not None and not any(a.isEnabled() for a in m_gone.actions() if a.objectName()),
         "a row whose process is gone still gets the menu, greyed")
    m_gone.close()
    # ------------------------------------------------------------ View > Theme (pinned light / dark / follow)
    gr = win.tab("overview").graphs[0]

    def graph_bg():
        img = gr.grab().toImage()
        dpr = img.devicePixelRatio()
        return img.pixelColor(int(win.lk.px(4) * dpr), int(win.lk.px(22) * dpr)).name()

    want = {"light": ("#ffffff", "#000000"), "dark": ("#191919", "#191919")}
    win.set_monitoring(False)               # rows stay put while their pixels are read

    def plain_row():
        top_row = max(0, tv.indexAt(tv.viewport().rect().topLeft()).row())
        selected_now = {i.row() for i in tv.selectionModel().selectedRows()}
        return next(r for r in range(top_row, top_row + 3) if r not in selected_now)
    for pin in ("light", "dark", "follow"):
        win.theme_actions[pin].trigger()
        spin(300)
        st = win.status()
        shown = PASS if pin == "follow" else pin
        t.eq((st.get("theme"), st.get("theme_setting")), (shown, pin), "View > Theme > %s: --status reports it" % pin)
        t.eq(win.theme_actions[pin].isChecked(), True, "View > Theme > %s is checked" % pin)
        t.eq(row_pixel(plain_row()), want[shown][0], "theme %s: list background" % pin)
        t.eq(graph_bg(), want[shown][1], "theme %s: graph area (classic black in light)" % pin)
        if pin != "follow":
            shot("theme-pinned-%s" % pin)
    t.eq(win.cfg.data.get("theme"), "follow", "the theme choice is saved")
    win.set_monitoring(True)
    # ------------------------------------------------------------ tick boxes: the shell's accent look, every state
    win.tick_pid(net.pid)
    win.tick_pid(sleeper.pid)
    until(lambda: False, 1.2)
    win.set_monitoring(False)               # rows stay put while their boxes are read
    spin(200)
    cell = tv.itemDelegate()
    C = lookmod.C

    def box_colours(r):
        """The set of colours inside row r's tick box (the box's own rect, device pixels)."""
        img = tv.viewport().grab().toImage()
        dpr = img.devicePixelRatio()
        rect = tv.visualRect(tm.index(r, 0))
        n = cell.h - 2 * cell.pad
        x0, y0 = rect.x() + cell.pad, rect.y() + (rect.height() - n) // 2
        return {img.pixelColor(int(x * dpr), int(y * dpr)).name() for x in range(x0, x0 + n) for y in range(y0, y0 + n)}

    def select(r):
        tv.setFocus()
        tv.selectionModel().select(tm.index(r, 0), tv.selectionModel().SelectionFlag.ClearAndSelect
                                   | tv.selectionModel().SelectionFlag.Rows)
        tv.setCurrentIndex(tm.index(r, 0))
        spin(200)

    def strip(r):
        img = tv.viewport().grab().toImage()
        dpr = img.devicePixelRatio()
        return img.copy(0, 0, int(tv.viewport().width() * dpr), int(tv.visualRect(tm.index(r + 2, 0)).bottom() * dpr))
    hex_ = lambda k: QColor(C[k]).name()   # noqa: E731
    tk = [r for r in range(tm.rowCount()) if tm.is_ticked(tm.rows[r])]
    un = [r for r in range(tm.rowCount()) if not tm.is_ticked(tm.rows[r])][:2]
    t.ok(len(tk) == 2 and len(un) == 2, "two ticked and two unticked rows to look at", (tk, un))
    if len(tk) == 2 and len(un) == 2:
        tv.scrollToTop()
        select(un[1])
        plain, ticked = box_colours(un[0]), box_colours(tk[0])
        t.ok(hex_("box_bg") in plain and hex_("box_border") in plain and hex_("accent") not in plain,
             "unticked box: the field colour inside its outline", sorted(plain))
        t.ok(hex_("accent") in ticked and "#ffffff" in ticked, "ticked box: accent fill with a white tick", sorted(ticked))
        sel_un = box_colours(un[1])
        # old look: the field colour (dark: a black square) inside a box_border outline
        no_field = lambda cs: hex_("box_border") not in cs and (hex_("box_bg") == hex_("row_sel_text") or hex_("box_bg") not in cs)  # noqa: E731
        t.ok(no_field(sel_un) and hex_("row_sel_text") in sel_un and hex_("row_sel") in sel_un,
             "unticked box on the selected row: a white outline on the selection, no black square", sorted(sel_un))
        sheet = [strip(un[1])]
        select(tk[1])
        sel_tk = box_colours(tk[1])
        t.ok(hex_("accent") in sel_tk and hex_("row_sel_text") in sel_tk and no_field(sel_tk),
             "ticked box on the selected row: accent fill, white outline and tick", sorted(sel_tk))
        sheet.append(strip(tk[1]))
        tv.setEnabled(False)
        spin(200)
        off_un, off_tk = box_colours(un[0]), box_colours(tk[0])
        t.ok(hex_("box_disabled") in off_un and hex_("accent") not in off_un, "disabled unticked box: grey", sorted(off_un))
        t.ok(hex_("box_disabled") in off_tk and hex_("accent") not in off_tk, "disabled ticked box: grey fill", sorted(off_tk))
        sheet.append(strip(un[1]))
        tv.setEnabled(True)
        from PyQt6.QtGui import QImage, QPainter
        gap = 6
        out = QImage(max(i.width() for i in sheet), sum(i.height() for i in sheet) + gap * (len(sheet) - 1),
                     QImage.Format.Format_RGB32)
        out.fill(QColor("#ff00ff"))
        pnt, y = QPainter(out), 0
        for i in sheet:
            pnt.drawImage(0, y, i)
            y += i.height() + gap
        pnt.end()
        out.save(os.path.join(SHOTS, "tick-boxes-%s.png" % PASS))
    tv.clearSelection()
    win.tick_pid(net.pid, False)
    win.tick_pid(sleeper.pid, False)
    win.set_monitoring(True)
    # ------------------------------------------------------------ menus and actions on a stand-in
    mnu = win.process_menu({"pid": sleeper.pid}, None)
    names = [a.objectName() for a in mnu.actions() if a.objectName()]
    t.eq(names, ["end", "end-tree", "chain", "suspend", "resume"], "process menu entries (no search online)")
    t.ok(all(a.isEnabled() for a in mnu.actions() if a.objectName() in ("end", "suspend", "chain")),
         "menu entries usable outside a Claude session")
    mnu.close()
    win.gate_text = "test gate"
    mnu = win.process_menu({"pid": sleeper.pid}, None)
    t.ok(not any(a.isEnabled() for a in mnu.actions() if a.objectName() in ("end", "end-tree", "suspend", "resume")),
         "with the gate every changing entry is greyed (Analyze Wait Chain stays)")
    mnu.close()
    win.gate_text = None
    st = win.sampler.procs[sleeper.pid].start
    t.eq(win.do_action("suspend", sleeper.pid, st, confirm=False), "cancelled", "Suspend always confirms")
    t.eq(standins.state(sleeper.pid) in ("S", "R"), True, "still running after Suspend Cancel")
    self_pid = os.getpid()
    if self_pid in win.sampler.procs:
        self_mnu = win.process_menu({"pid": self_pid}, None)
        susp_act = next(a for a in self_mnu.actions() if a.objectName() == "suspend")
        t.ok(not susp_act.isEnabled(), "Suspend menu entry is disabled for Resource Monitor itself")
        self_mnu.close()
        t.eq(win.do_action("suspend", self_pid, win.sampler.procs[self_pid].start, confirm=True),
             "refused", "Suspend refuses Resource Monitor itself")
        if win.dialogs:
            win.dialogs[-1].close()
    t.eq(win.do_action("suspend", sleeper.pid, st, confirm=True), "done", "Suspend from the window")
    t.ok(until(lambda: standins.state(sleeper.pid) == "T", 3), "the stand-in is stopped")
    win.tabs.setCurrentIndex(TABS.index("cpu"))
    until(lambda: win.sampler.procs[sleeper.pid].status == "Suspended", 3)
    t.eq(win.sampler.procs[sleeper.pid].status, "Suspended", "the table shows it as Suspended")
    t.eq(win.do_action("resume", sleeper.pid, st, confirm=True), "done", "Resume from the window")
    t.ok(until(lambda: standins.state(sleeper.pid) in ("S", "R"), 3), "it runs again")
    d = win.do_action("chain", sleeper.pid, st)
    spin(200)
    t.ok(win.chain_info.get("threads"), "Analyze Wait Chain lists the threads", win.chain_info)
    shot("waitchain")
    d.close()
    t.eq(win.do_action("end", sleeper.pid, st, confirm=False), "cancelled", "End process: Cancel keeps it")
    t.eq(standins.state(sleeper.pid) in ("S", "R"), True, "still running after Cancel")
    t.eq(win.do_action("end", sleeper.pid, st, confirm=True), "done", "End process from the window")
    t.ok(standins.gone(sleeper.pid), "the stand-in ended")
    # ------------------------------------------------------------ views, sections
    for size in ("large", "small", "medium"):
        win.set_graph_size(size)
        spin(100)
        t.eq({g.size_name for tb in win.tab_widgets for g in tb.graphs}, {size}, "graph size %s everywhere" % size)
    sec = win.tab("cpu").section("services")
    sec.set_open(False)
    t.ok(not sec.body.isVisible() and sec.maximumHeight() == sec.header.height(), "a section folds to its header")
    sec.set_open(True)
    # ------------------------------------------------------------ About dialog
    from nfua_common.qt import about as _about   # noqa: E402
    about_seen = []

    def _accept_about():
        w = QApplication.activeModalWidget()
        if isinstance(w, _about.AboutDialog) and w.isVisible():
            about_seen.append((
                w.title_label.text(),
                w.version_label.text() if w.version_label else "",
                list(w.features_list),
                list(w.shortcuts_list),
            ))
            w.ok_button.click()

    QTimer.singleShot(80, _accept_about)
    win.actions["about"].trigger()
    spin(50)
    t.ok(len(about_seen) == 1, "Help > About opens shared AboutDialog", about_seen)
    if about_seen:
        t.eq(about_seen[0][0], "Resource Monitor", "AboutDialog title")
        t.ok(("F5", "Refresh readings now") in about_seen[0][3], "AboutDialog lists F5 shortcut", about_seen[0][3])
    # ------------------------------------------------------------ minimised: no table work
    win.tabs.setCurrentIndex(0)
    until(lambda: False, 1.1)
    resets = sum(m.resets for tb in win.tab_widgets for m in tb.models.values())
    paints = sum(g.paints for tb in win.tab_widgets for g in tb.graphs)
    win.showMinimized()
    spin(300)
    n0 = win.ticks
    until(lambda: win.ticks >= n0 + 2, 4)
    t.eq(win.want(), (), "minimised: the sampler reads only the system totals")
    t.eq(sum(m.resets for tb in win.tab_widgets for m in tb.models.values()), resets, "minimised: no table updates")
    t.eq(sum(g.paints for tb in win.tab_widgets for g in tb.graphs), paints, "minimised: no graph paints")
    t.ok(win.last_tick_ms < 20, "minimised tick is cheap", win.last_tick_ms)
    win.showNormal()
    until(lambda: False, 1.2)
    st = win.status()
    t.ok(st["visible"] and st["theme"] == PASS, "status: visible, theme %s" % PASS, st)
    print("STATUS " + json.dumps(st))
finally:
    standins.stop_all()
    import shutil
    if os.path.dirname(disk_dir) == CACHE and os.path.basename(disk_dir).startswith("gui-"):
        shutil.rmtree(disk_dir, ignore_errors=True)
testing.qt_exit(t)
