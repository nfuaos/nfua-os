#!/usr/bin/env python3
"""Offscreen Qt regression test for M-75: WifiList.connect() and refresh() lifetime safety.

Proves that triggering live Wi-Fi list rebuilds mid-confirm() and mid-connect() (and even deleting
Row widgets before async callbacks fire) causes 0 segfaults and 0
RuntimeError: wrapped C/C++ object has been deleted.
"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_network import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

from PyQt6 import sip  # noqa: E402
from PyQt6.QtCore import QEvent, QObject, QTimer, Qt, pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog  # noqa: E402

from nfua_network import actions, consts as K, nm  # noqa: E402
from nfua_network.ui import dialogs, look  # noqa: E402
from nfua_network.ui.wifiui import WRONG_KEY, WifiList  # noqa: E402

t = Checks("nfua-network wifi-uaf")

app = QApplication([sys.argv[0]])
look.use("dark")


class FakeCtl(QObject):
    changed = pyqtSignal()

    def __init__(self, snap):
        super().__init__()
        self.snap = snap
        self.gate = None
        self.client = self
        self.pending_runs = []
        self.deactivated = []
        self.forgotten = []

    def run(self, fn, *args, done=None):
        self.pending_runs.append((fn, args, done))

    def deactivate(self, path):
        self.deactivated.append(path)


class FakeShell:
    def __init__(self, ctl):
        self.ctl = ctl


def make_snap(nets, state=K.DISCONNECTED, active_path="", reason=0, wifi_primary=True):
    devices = [{
        "kind": "wifi",
        "iface": "wlan0",
        "path": "/org/freedesktop/NetworkManager/Devices/2",
        "primary": wifi_primary,
        "connection_id": "CurrentWifi" if wifi_primary else "",
        "state": K.ACTIVATED if wifi_primary and state == K.DISCONNECTED else state,
        "active": active_path,
        "reason": reason,
        "networks": list(nets),
    }]
    return {
        "running": True,
        "wireless": {"enabled": True, "hardware": True},
        "wwan": {"enabled": False, "hardware": False},
        "devices": devices,
        "profiles": [],
    }


def net_entry(ssid, bars=4, strength=85, security="wpa-psk", saved=False, connected=False, path=None):
    return {
        "ssid": ssid,
        "bars": bars,
        "strength": strength,
        "security": security,
        "saved": saved,
        "connected": connected,
        "band": "5 GHz",
        "path": path or ("/org/freedesktop/NetworkManager/AccessPoint/" + ssid),
    }


def pump(n=5):
    for _ in range(n):
        app.processEvents()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def top_warning():
    for w in app.topLevelWidgets():
        if isinstance(w, dialogs.Warning) and w.isVisible():
            return w
    return None


def test_mid_confirm_reject_and_accept():
    nets0 = [net_entry("TargetNet"), net_entry("BetaNet", bars=3, strength=60)]
    ctl = FakeCtl(make_snap(nets0))
    wl = WifiList(FakeShell(ctl))
    wl.refresh()
    row = wl.select("TargetNet")
    t.ok(row is not None, "TargetNet row created")
    row.auto.setChecked(False)

    # 1) Start connect (red tier because wired is primary) -> opens Warning confirm dialog
    wl.connect(row, "secret-key-1")
    dlg = top_warning()
    t.ok(dlg is not None and wl._confirming, "confirm dialog opened and _confirming active")

    # Mutate snapshot mid-confirm() so TargetNet vanishes and FreshNet appears
    ctl.snap = make_snap([net_entry("BetaNet"), net_entry("FreshNet")])
    ctl.changed.emit()
    wl.refresh()
    pump()
    t.ok("TargetNet" in wl.rows and not sip.isdeleted(row), "list rebuild deferred while confirm dialog is open")
    t.ok(wl._needs_refresh, "_needs_refresh recorded while deferred")

    # Reject confirm -> deferred refresh flushes cleanly AND expanded row removal clears currentRow
    dlg.reject()
    pump()
    t.ok(not wl._confirming and "TargetNet" not in wl.rows and "FreshNet" in wl.rows,
         "rejecting confirm flushes deferred list rebuild cleanly")
    t.eq(wl.expanded, None, "expanded reset when selected row disappears")
    t.eq(wl.list.currentRow(), -1, "QListWidget currentRow cleared when expanded row disappears")

    # 2) Re-select BetaNet, start connect, rebuild mid-confirm(), then ACCEPT confirm
    row_b = wl.select("BetaNet")
    row_b.auto.setChecked(False)
    ap_b = row_b.net["path"]
    wl.connect(row_b, "beta-secret-99")
    dlg2 = top_warning()
    t.ok(dlg2 is not None, "second confirm dialog opened")

    # Force a mid-confirm refresh attempt AND even delete row_b directly to test worst-case UAF
    ctl.snap = make_snap([net_entry("FreshNet")])
    wl.refresh()
    pump()
    t.ok("BetaNet" in wl.rows, "rebuild deferred mid-confirm before accept")

    dlg2.accept()
    pump()
    t.ok(not wl._confirming and wl.connecting is not None, "accept transitions cleanly to connecting")
    t.ok("row" not in wl.connecting, "self.connecting does not retain raw Qt Row pointer")
    t.eq(len(ctl.pending_runs), 1, "wifi_connect queued after accept")
    fn, args, done = ctl.pending_runs.pop(0)
    t.ok(fn is actions.wifi_connect and args[3] == "BetaNet" and args[5] == "beta-secret-99"
         and args[6] is False and args[7] is False and args[8] == ap_b,
         "snapshotted ssid/key/auto_connect/hidden/ap_path passed into worker call", args[3:])

    # Mid-connect() rebuild attempt must also defer
    wl.refresh()
    pump()
    t.ok("BetaNet" in wl.rows and wl._needs_refresh, "rebuild deferred while connecting")

    # Now simulate BetaNet row widget being forcibly deleted before done() fires
    _it, old_row = wl.rows.pop("BetaNet")
    wl.list.takeItem(wl.list.row(_it))
    old_row.deleteLater()
    pump()
    t.ok(sip.isdeleted(old_row), "simulated Row C++ deletion before async done()")

    # Fire done() with an error -> must NOT raise RuntimeError or segfault
    done(None, nm.NMError("Failed", "simulated error"))
    pump()
    t.ok(wl.connecting is None and "FreshNet" in wl.rows,
         "done(err) survived deleted row and flushed deferred refresh cleanly")
    wl.deleteLater()
    pump()


def test_mid_watch_deleted_row_and_failure():
    ctl = FakeCtl(make_snap([net_entry("AlphaNet"), net_entry("GammaNet")], wifi_primary=False))
    wl = WifiList(FakeShell(ctl))
    wl.refresh()
    row = wl.select("AlphaNet")

    # Tier is none -> synchronous transition to connecting
    wl.connect(row, "alpha-secret")
    t.ok(wl.connecting is not None and len(ctl.pending_runs) == 1, "direct connect started")
    _fn, _args, done = ctl.pending_runs.pop(0)

    # Worker returns active object
    done({"active": "/org/freedesktop/NetworkManager/ActiveConnection/9",
          "profile": "/org/freedesktop/NetworkManager/Settings/9", "new": True}, None)
    pump()

    # Mid-watch: trigger refresh() while connecting -> deferred
    ctl.snap = make_snap([net_entry("GammaNet")], state=K.NEED_AUTH,
                         active_path="/org/freedesktop/NetworkManager/ActiveConnection/9",
                         reason=K.WRONG_KEY_REASONS[0], wifi_primary=False)
    wl.refresh()
    pump()
    t.ok(wl._needs_refresh and "AlphaNet" in wl.rows, "watch-phase rebuild deferred")

    # Also forcibly delete AlphaNet row while _watch is pending to prove sip.isdeleted guard holds
    _it, old_row = wl.rows.pop("AlphaNet")
    wl.list.takeItem(wl.list.row(_it))
    old_row.deleteLater()
    pump()
    t.ok(sip.isdeleted(old_row), "AlphaNet row deleted mid-_watch")

    wl._watch()
    pump()
    t.ok(wl.connecting is None and not wl.timer.isActive(), "_watch ended cleanly on NEED_AUTH")
    t.ok("AlphaNet" not in wl.rows and "GammaNet" in wl.rows, "deferred refresh flushed after _watch failure")
    t.eq(len(ctl.pending_runs), 1, "wrong-key new profile queued for forget")
    t.ok(ctl.pending_runs[0][0] is actions.wifi_forget, "wifi_forget queued")
    wl.deleteLater()
    pump()


def test_live_row_watch_need_auth():
    """Live row (not pre-deleted) hitting NEED_AUTH in _watch keeps Row alive, shows WRONG_KEY, and forgets."""
    ctl = FakeCtl(make_snap([net_entry("LiveNet"), net_entry("OtherNet")], wifi_primary=False))
    wl = WifiList(FakeShell(ctl))
    wl.refresh()
    row = wl.select("LiveNet")
    wl.connect(row, "bad-key-1")
    _fn, _args, done = ctl.pending_runs.pop(0)
    done({"active": "/org/freedesktop/NetworkManager/ActiveConnection/15",
          "profile": "/org/freedesktop/NetworkManager/Settings/15", "new": True}, None)
    pump()
    ctl.snap = make_snap([net_entry("LiveNet"), net_entry("OtherNet")], state=K.NEED_AUTH,
                         active_path="/org/freedesktop/NetworkManager/ActiveConnection/15",
                         reason=K.WRONG_KEY_REASONS[0], wifi_primary=False)
    wl._watch()
    pump(2)
    t.ok(wl.connecting is None and not sip.isdeleted(row), "LiveNet row alive after NEED_AUTH")
    t.eq(row.error.text(), WRONG_KEY, "LiveNet row displays WRONG_KEY error")
    t.eq(len(ctl.pending_runs), 1, "wifi_forget queued for new bad profile")
    t.ok(ctl.pending_runs[0][0] is actions.wifi_forget, "wifi_forget action matched")
    wl.deleteLater()
    pump()


def test_hidden_network_and_error_preserved_across_refresh():
    ctl = FakeCtl(make_snap([net_entry("OneNet")], wifi_primary=True))
    wl = WifiList(FakeShell(ctl))
    wl.refresh()
    hr = wl.select("")
    t.ok(hr is not None and hr.hidden, "hidden row selected")
    hr.ssid.setText("HiddenLab")
    hr.auto.setChecked(False)
    wl.connect(hr, "hidden-key-1")
    dlg = top_warning()
    t.ok(dlg is not None, "confirm dialog opened for hidden network")

    # Rebuild mid-confirm
    ctl.snap = make_snap([net_entry("TwoNet"), net_entry("OneNet")], wifi_primary=True)
    wl.refresh()
    pump()
    dlg.accept()
    pump()
    t.ok(wl.connecting is not None and wl.connecting["key"] == "", "hidden row uses '' key in self.rows")
    _fn, args, done = ctl.pending_runs.pop(0)
    t.ok(args[3] == "HiddenLab" and args[6] is False and args[7] is True,
         "hidden snapshot preserved ssid, auto_connect=False, hidden=True", args[3:])

    done({"active": "/org/freedesktop/NetworkManager/ActiveConnection/11",
          "profile": "/org/freedesktop/NetworkManager/Settings/11", "new": False}, None)
    ctl.snap = make_snap([net_entry("TwoNet"), net_entry("OneNet")], state=K.ACTIVATED,
                         active_path="/org/freedesktop/NetworkManager/ActiveConnection/11", wifi_primary=True)
    wl._watch()
    pump()
    t.ok(wl.connecting is None and "TwoNet" in wl.rows and wl.expanded is None,
         "hidden network ACTIVATED collapsed and flushed deferred refresh")

    # Also check wrong_key error text is not wiped when list reorders while expanded
    r_one = wl.select("OneNet")
    r_one.wrong_key(WRONG_KEY)
    t.eq(r_one.error.text(), WRONG_KEY, "wrong_key sets error text")
    ctl.snap = make_snap([net_entry("ZeroNet"), net_entry("OneNet"), net_entry("TwoNet")], wifi_primary=True)
    wl.refresh()
    pump()
    t.eq(wl.rows["OneNet"][1].error.text(), WRONG_KEY, "reordering list preserves expanded row's wrong_key error")
    wl.deleteLater()
    pump()


def test_pure_reorder_by_signal():
    """Pure reorder (same SSIDs, swapped order [Alpha, Beta] -> [Beta, Alpha]) must not reuse
    a takeItem()-deleted Row widget across processEvents() + DeferredDelete rounds."""
    ctl = FakeCtl(make_snap([
        net_entry("Alpha", bars=4, strength=90),
        net_entry("Beta", bars=3, strength=60),
    ], wifi_primary=False))
    wl = WifiList(FakeShell(ctl))
    wl.show()
    wl.refresh()
    pump(2)
    t.eq([wl.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(wl.list.count())], ["Alpha", "Beta", ""],
         "initial order [Alpha, Beta, '']")

    # Swap signal strengths/order -> pure reorder [Beta, Alpha]
    ctl.snap = make_snap([
        net_entry("Beta", bars=4, strength=92),
        net_entry("Alpha", bars=2, strength=45),
    ], wifi_primary=False)
    wl.refresh()
    pump(3)  # runs QApplication.processEvents() + DeferredDelete multiple times

    t.eq([wl.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(wl.list.count())], ["Beta", "Alpha", ""],
         "reordered to [Beta, Alpha, '']")
    for ssid in ("Alpha", "Beta"):
        it, r = wl.rows[ssid]
        t.ok(r is not None and not sip.isdeleted(r) and not sip.isdeleted(r.name)
             and wl.list.itemWidget(it) is r and r.net["ssid"] == ssid,
             f"pure reorder left {ssid} Row widget intact and live")
    t.eq(wl.rows["Beta"][1].net["strength"], 92, "Beta signal updated to 92%")
    t.eq(wl.rows["Alpha"][1].net["strength"], 45, "Alpha signal updated to 45%")
    wl.deleteLater()
    pump()


def test_deleted_parent_before_async_completion():
    """AUD-06: Deleting a dialog parent before Controller async completion must not crash or raise RuntimeError."""
    from nfua_network.ui.controller import Controller

    class StubClient:
        def watch(self, _cb):
            return lambda: None

        def running(self):
            return False

    ctl = Controller(client=StubClient())

    # 1) _on_finished swallows RuntimeError from a deleted-widget callback
    called = []
    dead_dlg = QDialog()
    dead_dlg.deleteLater()
    pump(2)
    t.ok(sip.isdeleted(dead_dlg), "stub dialog deleted before async callback")
    ctl._on_finished(lambda _r, _e: (called.append("reached"), dead_dlg.windowTitle()), None, None)
    t.eq(called, ["reached"], "_on_finished ran callback and swallowed RuntimeError for deleted widget")

    # 2) apply_change replaces deleted parent with main window (or None) on error and KeepDialog paths
    main_win = QDialog()
    shell = FakeShell(ctl)
    shell.main = main_win
    ctl.shell = shell

    parent_dlg = QDialog()
    parent_dlg.setWindowTitle("EphemeralParent")

    def fake_run(fn, *args, done=None):
        ctl.pending_runs = getattr(ctl, "pending_runs", [])
        ctl.pending_runs.append((fn, args, done))

    orig_run = ctl.run
    ctl.run = fake_run
    try:
        done_calls = []

        def touch_deleted_parent(ok):
            done_calls.append(ok)
            parent_dlg.setEnabled(True)  # raises RuntimeError when parent_dlg is deleted

        ctl.apply_change(parent_dlg, "Test op", lambda: None, done=touch_deleted_parent)
        parent_dlg.deleteLater()
        pump(2)
        t.ok(sip.isdeleted(parent_dlg), "parent dialog deleted while async apply_change is in flight")

        _fn, _args, after = ctl.pending_runs.pop(0)
        # Error path: dialogs.error must fall back to main_win without raising RuntimeError
        ctl._on_finished(after, None, nm.NMError("Failed", "simulated failure"))
        pump()
        t.eq(done_calls, [False], "error path invoked done(False) despite deleted parent")
        boxes = [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.objectName() == "messageBox" and w.isVisible()]
        t.ok(len(boxes) >= 1 and boxes[-1].parent() is main_win, "error dialog fell back to main window parent")
        for b in boxes:
            b.accept()
            b.deleteLater()
        pump()

        # KeepDialog path with deleted parent and deleted main_win -> falls back to None
        main_win.deleteLater()
        pump(2)
        t.ok(sip.isdeleted(main_win), "main window also deleted -> fallback to None")
        pending = actions.Pending("/p", type("B", (), {"id": "TestConn"})(), None, "/d", None, True, "test")
        pending.note = "test"
        parent_dlg2 = QDialog()
        ctl.apply_change(parent_dlg2, "Test keep", lambda: None, done=lambda ok: None)
        parent_dlg2.deleteLater()
        pump(2)
        _fn2, _args2, after2 = ctl.pending_runs.pop(0)
        ctl._on_finished(after2, pending, None)
        pump()
        keeps = [w for w in app.topLevelWidgets() if isinstance(w, dialogs.KeepDialog) and w.isVisible()]
        t.ok(len(keeps) >= 1 and keeps[-1].parent() is None, "KeepDialog fell back to None when parent & main deleted")
        for kd in keeps:
            kd.reject()
            kd.deleteLater()
        pump()
    finally:
        ctl.run = orig_run


test_mid_confirm_reject_and_accept()
test_mid_watch_deleted_row_and_failure()
test_live_row_watch_need_auth()
test_hidden_network_and_error_preserved_across_refresh()
test_pure_reorder_by_signal()
test_deleted_parent_before_async_completion()
QTimer.singleShot(0, app.quit)
app.exec()
testing.qt_exit(t)
