#!/usr/bin/env python3
"""Drives the Event Viewer window on real journal data, offscreen or on a hidden X screen.

    python3 tests/test_ui.py          (offscreen.setup() inside: never a real screen; or via tests/all.sh)
    SHOTS=<dir>  also saves screenshots of the main states (window.grab(), never the real screen)
Settings go to a throwaway file; dialogs that would block are driven or replaced.
"""

import os as _os
import pwd as _pwd
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen as _offscreen  # noqa: E402
_offscreen.setup(app="nfua-eventviewer")   # Qt offscreen, forced; throwaway HOME: never :0
import csv
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
TMP = tempfile.mkdtemp(prefix="evtv-ui-", dir=os.environ.get("TMPDIR"))
os.environ["NFUA_SHELL_REGION_FILE"] = os.path.join(TMP, "region", "region.json")   # watched folder: private
os.environ["NFUA_EVENTVIEWER_CONFIG"] = os.path.join(TMP, "config.json")
_CORES_DIR = os.path.join(TMP, "cores")
os.makedirs(_CORES_DIR, exist_ok=True)
with open(os.path.join(_CORES_DIR, "core.ui-crash.1000.abcdef1234567890abcdef1234567890.5555.1700000000000000.zst"), "wb") as _cf:
    _cf.write(b"zst")
os.environ["EVENTVIEWER_COREDUMP_DIR"] = _CORES_DIR
os.environ["EVENTVIEWER_COREDUMPCTL"] = "/nonexistent/coredumpctl"

from PyQt6.QtCore import QTimer, Qt  # noqa: E402
from PyQt6.QtGui import QFont, QGuiApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox  # noqa: E402
from nfua_common.qt import filedialog as FD  # noqa: E402  (the file dialog helper, replaced below)

import eventviewer as EV  # noqa: E402
import journal as J  # noqa: E402
import style as S  # noqa: E402
import dialogs as D  # noqa: E402

sys.stdout.reconfigure(line_buffering=True)
SHOTS = os.environ.get("SHOTS")
FAILS = []
CHECKS = 0


def check(cond, what):
    global CHECKS
    CHECKS += 1
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def pump(sec=0.05):
    t = time.time()
    while time.time() - t < sec:
        QApplication.processEvents()
        time.sleep(0.005)


def wait(cond, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


def shot(w, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        w.grab().save(os.path.join(SHOTS, name + ".png"))


def rss_mb():
    return int(open("/proc/self/statm").read().split()[1]) * 4096 / 2 ** 20


def test_accesskeys_and_numbers(app):
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QStyle
    from nfua_common.qt import accesskeys
    w = EV.EventViewer(EV.load_config(), "system")
    w.show()
    pump(0.3)
    hint = QStyle.StyleHint.SH_UnderlineShortcut
    check(isinstance(app.style(), accesskeys.Style) or app.style().inherits("QStyleSheetStyle"),
          "access keys: the Fusion style is wrapped")
    check(not accesskeys.shown() and not app.style().styleHint(hint, None, w.menuBar()),
          "access keys: no underlines while Alt is up")
    QTest.keyPress(w.menuBar(), Qt.Key.Key_Alt)
    pump(0.1)
    check(accesskeys.shown(), "access keys: underlines while Alt is held")
    QTest.keyRelease(w.menuBar(), Qt.Key.Key_Alt)
    pump(0.1)
    if w.menuBar().activeAction():                  # Alt alone selects the menu bar
        QTest.keyClick(w.menuBar(), Qt.Key.Key_Escape)
        pump(0.1)
    QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
    pump(0.2)
    m = app.activePopupWidget()
    check(m is not None and m.title() == "&Action", f"Alt+A opens the Action menu ({m.title() if m else None})")
    if m:
        m.close()
    pump(0.1)
    # Region setting (Settings > Region) in a private file: en_US, then uk_UA while the window is open
    import re as _re
    import dialogs as D
    rf = os.environ["NFUA_SHELL_REGION_FILE"]
    os.makedirs(os.path.dirname(rf), exist_ok=True)
    with open(rf, "w") as f:
        json.dump({"numbers": "en_US", "dates": "en_US"}, f)
    pump(0.4)
    os.environ["NFUA_SHELL_REGION"] = ""
    wait(lambda: w.session.store.n > 0, 30)
    w._update_header()
    us = w.header.top.text()
    t_us = w.model.data(w.model.index(0, 1))
    check(_re.search(r"\d,\d{3}", us) and _re.match(r"\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d\d:\d\d [AP]M", t_us or "")
          and D._size(12345678) == "11.8 MB (12,345,678 bytes)",
          f"en_US region: {us[-30:]!r}, {t_us!r}, {D._size(12345678)!r}")
    with open(rf + ".tmp", "w") as f:
        json.dump({"numbers": "uk_UA", "dates": "uk_UA"}, f)
    os.replace(rf + ".tmp", rf)
    check(wait(lambda: w.header.top.text() != us, 10), "an open window follows a Region change")
    uk = w.header.top.text()
    t_uk = w.model.data(w.model.index(0, 1))
    check(_re.search(r"\d[\u00a0\u202f ]\d{3}", uk) and _re.match(r"\d\d\.\d\d\.\d{4} \d\d:\d\d:\d\d$", t_uk or "")
          and "," in D._size(12345678),
          f"uk_UA region: {uk[-30:]!r}, {t_uk!r}, {D._size(12345678)!r}")
    os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
    w.close()


def main():
    QApplication.setDesktopFileName(EV.APP_ID)
    app = QApplication(sys.argv[:1])
    EV.install_accesskeys(app)
    app.setPalette(S.dark_palette())
    app.setFont(QFont(S.ui_family(), 9))
    app.setStyleSheet(S.style_sheet(S.branch_images(os.path.join(TMP, "img")), "dark"))
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    QMessageBox.warning = staticmethod(lambda *a, **k: None)

    t0 = time.perf_counter()
    w = EV.EventViewer(EV.load_config(), "system")
    w.resize(1500, 900)
    w.show()
    ok = wait(lambda: w.session and w.session.first_at)
    first_ms = (time.perf_counter() - t0) * 1000
    check(ok and w.model.rowCount() > 0, f"System shows events {first_ms:.0f} ms after the window was made")
    wait(lambda: w.details.info is not None, 5)
    check(w.view.currentIndex().row() == 0 and w.details.info is not None, "first event selected with details")
    wait(lambda: w.session.store.history_done, 60)
    s = w.session
    pump(0.3)
    check(w.model.rowCount() == s.store.n, f"all {s.store.n:,} System events listed")
    check("Number of events: " + f"{s.store.n:,}" in w.header.top.text(), "header shows the count")
    # journal order = write order, like journalctl; a clock step (chronyd correcting the clock after
    # boot) makes a few neighbours go back in time, so allow rare inversions, never a jumbled list
    rows, rt = s.rows, s.store.rt
    inv = sum(1 for i in range(len(rows) - 1) if rt[rows[i]] < rt[rows[i + 1]] - 2_000_000)
    check(inv <= max(20, len(rows) // 10000), f"newest first ({inv} clock-step inversions)")
    wait(lambda: "folder:apps/System Services" in w.items, 10)
    check("folder:apps/System Services" in w.items, "Applications and Services Logs filled with units")
    shot(w, "1-system")

    # details: General and Details tabs
    info = w.details.info
    check(info["log"] == "System" and info["fields"], "details read all journal fields")
    w.details.tabs.setCurrentIndex(1)
    pump()
    check(w.details.ftree.topLevelItemCount() == 2, "Details tab: friendly view with System / EventData")
    shot(w, "2-details-friendly")
    w.details.textview.setChecked(True)
    pump()
    check("MESSAGE=" in w.details.ttext.toPlainText(), "Details tab: text view lists the fields")
    shot(w, "3-details-text")
    w.details.friendly.setChecked(True)
    w.details.tabs.setCurrentIndex(0)

    # sorting by every column and back
    for col in (0, 2, 3, 4, 1):
        t = time.perf_counter()
        w._header_clicked(col)
        pump()
        ms = (time.perf_counter() - t) * 1000
        check(w.model.rowCount() == s.store.n, f"sort by column {col} ({ms:.0f} ms)")
    check(s.sort_col == J.COL_DATE and s.sort_desc, "date sort newest first again")

    # filter
    f = J.Filter()
    f.levels = {J.ERROR, J.CRITICAL, J.WARNING}
    t = time.perf_counter()
    w.apply_filter(f)
    ms = (time.perf_counter() - t) * 1000
    want = len(J.select(s.store, f))
    check(w.model.rowCount() == want and want > 0, f"filter warnings+ shows {want:,} events ({ms:.0f} ms)")
    check(all(s.store.level(r) <= J.WARNING for r in s.rows), "only warnings and worse")
    check(not w.header.filt.isHidden() and "Filtered: Log: System" in w.header.filt.text(), "filter line shown")
    shot(w, "4-filtered")
    w.clear_filter()
    check(w.model.rowCount() == s.store.n and w.header.filt.isHidden(), "Clear Filter shows everything again")

    # the Filter dialog itself
    d = D.FilterDialog(s.filter, "System", [x for x in s.store.strings if x], ["Kernel", "Daemon"], w)
    d.lvl[J.ERROR].setChecked(True)
    d.kw.setText("failed")
    d.ids.setText("1-65535,-2")
    d.show()
    pump()
    shot(d, "5-filter-dialog")
    d._ok()
    check(d.result() == QDialog.DialogCode.Accepted and d.flt.levels == {J.ERROR} and d.flt.keywords == "failed",
          "Filter dialog builds the filter")
    d2 = D.FilterDialog(s.filter, "System", [], [], w)
    d2.ids.setText("5-3")
    d2._ok()
    check(d2.result() != QDialog.DialogCode.Accepted, "bad event ID list is refused")
    # a custom range and a --since start survive reopening the dialog (and its plain OK)
    now_us = int(time.time() * 1_000_000)
    d3 = D.FilterDialog(J.Filter(), "System", [], [], w)
    d3.custom = (now_us - 3600 * 1_000_000, now_us)
    d3.when.setCurrentIndex(len(D.RANGES) - 1)
    d3._ok()
    custom = d3.flt
    check((custom.since, custom.until) == d3.custom and custom.range_name.startswith("From "), "custom range filter")
    d4 = D.FilterDialog(custom, "System", [], [], w)
    check(d4.when.currentIndex() == len(D.RANGES) - 1 and d4.custom == (custom.since, custom.until)
          and d4.when.currentText() == custom.range_name, "reopened: the custom range is still chosen")
    d4._ok()
    check((d4.flt.since, d4.flt.until, d4.flt.range_name) == (custom.since, custom.until, custom.range_name),
          "reopened + OK keeps the custom range (not Any time)")
    started = J.Filter()
    started.since = now_us - 600 * 1_000_000
    started.range_name = f"From {J.fmt_time(started.since)}"     # what --since USEC sets
    d5 = D.FilterDialog(started, "System", [], [], w)
    d5._ok()
    check(d5.when.currentIndex() == len(D.RANGES) - 1 and (d5.flt.since, d5.flt.until) == (started.since, None)
          and d5.flt.range_name == started.range_name, "reopened + OK keeps the --since start")
    last = J.Filter()
    last.since, last.range_name, last.range_secs = now_us - 3600 * 1_000_000, "Last hour", 3600
    d6 = D.FilterDialog(last, "System", [], [], w)
    check(d6.when.currentText() == "Last hour" and d6.custom == (None, None), "a Last N range stays that row")
    for x in (d3, d4, d5, d6):
        x.deleteLater()
    w.apply_filter(d.flt)
    check(all(b"failed" in s.store.raw(r).lower() and s.store.level(r) == J.ERROR for r in s.rows),
          f"dialog filter applied ({len(s.rows)} events)")
    w.clear_filter()

    # find
    target = next((r for r in range(s.store.n // 2, s.store.n) if b"Started" in s.store.raw(r)), None)
    w.view.setCurrentIndex(w.model.index(0, 0))
    w.find("Started", False, True)
    cur = w.current_row()
    check(cur is not None and b"started" in s.store.raw(cur).lower(), "Find selects a matching event")
    first_hit = w.view.currentIndex().row()
    w.find_next()
    check(w.view.currentIndex().row() > first_hit, "Find Next moves down")
    w.find("Started", False, False)
    check(w.view.currentIndex().row() < w.view.currentIndex().row() + 1 and
          w.view.currentIndex().row() <= first_hit, "Find upwards")
    w.find("zzzz-no-such-text-zzzz", False, True)
    check(True, "Find with no match does not crash")
    del target

    # export (file dialog replaced)
    out = os.path.join(TMP, "sys.csv")
    FD.ask = lambda *a, **k: FD.Result(paths=[out], filter="CSV (Comma delimited)", via="qt")
    f = J.Filter()
    f.levels = {J.ERROR}
    w.apply_filter(f)
    t = time.perf_counter()
    w.save_all()
    ms = (time.perf_counter() - t) * 1000
    with open(out, newline="", encoding="utf-8") as fh:
        back = list(csv.reader(fh))
    check(len(back) == len(s.rows) + 1 and all(r[0] == "Error" for r in back[1:]),
          f"Save Filtered Log File As: {len(back) - 1} events ({ms:.0f} ms)")
    w.clear_filter()
    w.view.selectAll()
    out2 = os.path.join(TMP, "sel.txt")
    FD.ask = lambda *a, **k: FD.Result(paths=[out2], filter="Text (Tab delimited)", via="qt")
    w.view.clearSelection()
    sm = w.view.selectionModel()
    for r in range(5):
        sm.select(w.model.index(r, 0), sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
    w.save_selected()
    lines = open(out2, encoding="utf-8").read().count("\n")
    check(lines >= 6, "Save Selected Events (text)")

    # copy
    w.view.setCurrentIndex(w.model.index(0, 0))
    w.copy_events()
    clip = QGuiApplication.clipboard().text()
    check(clip.startswith("Log Name:      System") and "Description:" in clip, "Copy Details as Text")

    # event and log properties
    w.event_properties()
    pump()
    dlg = w.props_dlg
    check(dlg.isVisible() and dlg.windowTitle().startswith("Event Properties - Event"), "Event Properties dialog")
    before = w.view.currentIndex().row()
    dlg.step(1)
    check(w.view.currentIndex().row() == before + 1, "Event Properties: next event")
    shot(dlg, "6-event-properties")
    dlg.close()
    lp = D.LogPropertiesDialog(s.spec, s.store, "", w)
    lp.show()
    pump()
    shot(lp, "7-log-properties")
    lp.close()

    # navigation: root summary, folder, Setup, Security, Admin
    w.select_key("root")
    wait(lambda: ("admin", None) in w.sessions and w.sessions[("admin", None)].store.history_done, 30)
    pump(0.2)
    check(w.stack.currentIndex() == 1 and w.summary.topLevelItemCount() >= 4, "root shows the summary")
    shot(w, "8-root-summary")
    w.select_key("folder:main")
    check(w.summary.topLevelItemCount() == 5, "System Logs folder lists 5 logs")
    for key in ("setup", "crashes", "security", "admin", "application"):
        t = time.perf_counter()
        w.select_key(key)
        ok = wait(lambda: w.session.first_at or w.session.store.history_done or w.session.error, 30)
        ms = (time.perf_counter() - t) * 1000
        check(ok and w.model.rowCount() > 0, f"{key}: first events in {ms:.0f} ms")
        if key in ("setup", "crashes"):
            wait(lambda: w.session.store.history_done)
            w.view.setCurrentIndex(w.model.index(0, 0))
            w.show_details()
            check(w.details.info and w.details.info["fields"], f"{key} event has details")
            if key == "setup":
                shot(w, "9-setup")
            elif key == "crashes":
                from PyQt6.QtWidgets import QLabel
                lp_c = D.LogPropertiesDialog(w.session.spec, w.session.store, "", w)
                texts = [lb.text() for lb in lp_c.findChildren(QLabel)]
                check(any(_CORES_DIR in t for t in texts)
                      and any("systemd-coredump" in t for t in texts)
                      and not any("/var/log/journal" in t for t in texts)
                      and not any("Maximum log size:" in t for t in texts),
                      "Log Properties for System Crashes shows coredump path and source")
                lp_c.close()
    app_s = w.session
    t = time.perf_counter()
    wait(lambda: app_s.store.history_done, 120)
    pump(0.3)
    check(w.model.rowCount() == app_s.store.n, f"Application: all {app_s.store.n:,} events "
                                               f"({(app_s.loaded_at - app_s.started):.1f} s to load)")
    shot(w, "10-application")
    # keyword filter on the big log
    f = J.Filter()
    f.keywords = "error"
    t = time.perf_counter()
    w.apply_filter(f)
    check(w.model.rowCount() > 0, f"keyword filter on {app_s.store.n:,} events: {(time.perf_counter() - t) * 1000:.0f} ms")
    w.clear_filter()
    t = time.perf_counter()
    w._header_clicked(2)
    check(True, f"sort {app_s.store.n:,} events by source: {(time.perf_counter() - t) * 1000:.0f} ms")
    w._header_clicked(1)
    w._header_clicked(1)
    print(f"     memory with System + Application + others loaded: {rss_mb():.0f} MB")

    # switching back is instant (cached session)
    t = time.perf_counter()
    w.select_key("system")
    check(w.model.rowCount() == s.store.n, f"switch back to System: {(time.perf_counter() - t) * 1000:.0f} ms")

    # a unit log
    unit = next((k for k in w.items if k.startswith("unit:System Services/")), None)
    if unit:
        w.items[unit].parent().setExpanded(True)
        w.select_key(unit)
        wait(lambda: w.session.store.history_done, 30)
        check(w.session.spec.key == unit, f"unit log opens ({w.session.store.n} events)")
        shot(w, "11-unit")

    # live rows: simulate one coming in while scrolled down; the visible rows must stay put
    w.select_key("system")
    s = w.session
    wait(lambda: s.store.history_done, 30)
    pump()
    sb = w.view.verticalScrollBar()
    sb.setValue(sb.maximum() // 2)
    pump()
    top_before = w.view.indexAt(w.view.viewport().rect().topLeft()).row()
    row_before = s.rows[top_before]
    enc = J.PyBlockEncoder()
    enc.add(s.store.rt[0] + 1, 0, 0, b"synthetic live event", 1, 3, 3, 0)
    s._sink("block", enc.take(True))
    wait(lambda: s.store.n > s.store.hist_n, 5)
    pump(0.2)
    top_after = w.view.indexAt(w.view.viewport().rect().topLeft()).row()
    check(s.rows[0] == s.store.n - 1, "live event on top")
    check(s.rows[top_after] == row_before, "scrolled list keeps its place when a live event arrives")
    pump(0.3)
    check("new since opened" in w.header.top.text(), "header counts new events")

    # boot selector
    w._fill_boot_menu(w.boot_menu)
    acts = [a for a in w.boot_menu.actions() if a.text().startswith("Current boot")]
    check(bool(acts), "boot menu lists boots")
    if acts:
        acts[0].trigger()
        wait(lambda: w.session.store.history_done, 30)
        check(w.session.boot is not None and w.session.store.n < s.store.n, f"current boot only: {w.session.store.n:,}")
        w.set_boot(None)

    # saved journal file
    jdir = next(os.path.join("/var/log/journal", x) for x in os.listdir("/var/log/journal"))
    small = min((os.path.join(jdir, f) for f in os.listdir(jdir) if "@" in f and f.endswith(".journal")),
                key=os.path.getsize)
    w.add_saved([small])
    wait(lambda: w.session.store.history_done, 30)
    check(w.session.store.n > 0 and "folder:saved" in w.items, f"Open Saved Log ({w.session.store.n:,} events)")

    # refresh keeps filter and sort
    w.select_key("system")
    f = J.Filter()
    f.levels = {J.WARNING}
    w.apply_filter(f)
    w._header_clicked(2)
    w.refresh()
    check(w.a_clear.isEnabled(), "right after Refresh: Clear Filter on (the filter is kept)")
    wait(lambda: w.session.store.history_done, 30)
    pump(0.3)
    check(w.session.filter.levels == {J.WARNING} and w.session.sort_col == 2
          and all(w.session.store.level(r) == J.WARNING for r in w.session.rows), "Refresh keeps filter and sort")
    w.clear_filter()

    # extra columns
    w.select_key("system")
    s = w.session
    w.toggle_column(5)
    w.toggle_column(6)
    pump()
    r0 = s.rows[0]
    check(not w.view.isColumnHidden(6) and w.model.index(0, 6).data() == s.store.first_line(r0)[:400]
          and w.model.index(0, 5).data() == J.user_name(s.store.uid[r0]), "User and Message columns")
    t = time.perf_counter()
    w._header_clicked(5)
    check(w.model.rowCount() == s.store.n, f"sort by user ({(time.perf_counter() - t) * 1000:.0f} ms)")
    t = time.perf_counter()
    w._header_clicked(6)
    check(w.model.rowCount() == s.store.n, f"sort by message ({(time.perf_counter() - t) * 1000:.0f} ms)")
    w._header_clicked(1)
    if not s.sort_desc:
        w._header_clicked(1)

    # custom view: current log + filter, saved, reopened with its filter, deleted
    from PyQt6.QtWidgets import QInputDialog
    f = J.Filter()
    f.levels = {J.ERROR}
    w.apply_filter(f)
    QInputDialog.getText = staticmethod(lambda *a, **k: ("System errors", True))
    w.create_custom_view()
    key = w.current_key
    wait(lambda: w.session.store.history_done, 30)
    pump(0.3)
    check(key.startswith("custom:") and w.session.filter.levels == {J.ERROR}
          and all(w.session.store.level(r) == J.ERROR for r in w.session.rows) and len(w.session.rows) > 0,
          f"custom view opens with its filter ({len(w.session.rows)} events)")
    check(any(v["name"] == "System errors" for v in EV.load_config().get("custom_views", [])), "custom view saved")
    w.clear_filter()                      # the view's own filter cleared, then Refresh: Clear Filter stays off
    w.refresh()
    check(not w.session.filter.active() and not w.a_clear.isEnabled(), "custom view, filter cleared, Refresh: Clear Filter off")
    wait(lambda: w.session.store.history_done, 30)
    pump(0.3)
    check(not w.a_clear.isEnabled() and len(w.session.rows) == w.session.store.n, "... and after the reload")
    w.select_key("system")
    w.clear_filter()
    w2 = EV.EventViewer(EV.load_config(), key)
    check(key in w2.items and w2.current_key == key, "custom view comes back after a restart")
    w2.close()
    w.delete_custom_view(key)
    check(key not in w.items and not EV.load_config().get("custom_views"), "custom view deleted")

    # Setup log reloads when apt/dpkg write
    w.select_key("setup")
    wait(lambda: w.session.store.history_done, 10)
    old = w.session
    w._setup_changed()
    wait(lambda: w.session.store.history_done, 10)
    check(w.session is not old and w.session.store.n == old.store.n, "Setup log reloads after a package change")
    w.select_key("system")
    w.toggle_column(5)
    w.toggle_column(6)

    # panes and remembered state
    w.toggle_preview()
    check(w.preview.isHidden(), "preview pane hides")
    w.toggle_preview()
    w.view.header().resizeSection(2, 222)
    w.close()
    cfg = EV.load_config()
    check(cfg.get("last_log") == "system" and cfg.get("columns", [0, 0, 0])[2] == 222 and cfg.get("geometry"),
          "geometry, column widths and last log remembered")
    w2 = EV.EventViewer(EV.load_config())
    check(w2.current_key == "system" and w2.view.header().sectionSize(2) == 222, "reopens on the last log")
    c = EV.load_config()
    c["outside_key"] = "kept"                       # written by someone else while w2 is open
    with open(EV.CONFIG, "w") as f:
        json.dump(c, f)
    w2.view.header().resizeSection(2, 230)
    w2.save_state()
    c = EV.load_config()
    check(c.get("outside_key") == "kept" and c.get("columns", [0, 0, 0])[2] == 230,
          "saving the window state keeps an outside change (only changed keys written)")
    w2.close()

    # About dialog (nfua_common.qt.about)
    seen_about = {}

    def _close_about():
        for top in QApplication.topLevelWidgets():
            if top.objectName() == "nfuaAboutDialog" and top.isVisible():
                seen_about["title"] = top.windowTitle()
                seen_about["text"] = " ".join(lbl.text() for lbl in top.findChildren(QLabel))
                top.ok_button.click()
                return

    QTimer.singleShot(50, _close_about)
    w_ab = EV.EventViewer(EV.load_config(), "system")
    w_ab.about()
    w_ab.close()
    check(seen_about.get("title") == "About Event Viewer"
          and "Ctrl+F" in seen_about.get("text", "")
          and "Reader:" in seen_about.get("text", ""),
          f"About dialog shows title, shortcuts, and reader ({seen_about.get('title')!r})")

    test_accesskeys_and_numbers(app)

    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} checks passed")
    if SHOTS:
        print("screenshots in", SHOTS)
    os._exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
