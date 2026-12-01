"""The window on a private hidden screen (run through nfua_hidden, with xfwm4), fed by the two
stand-in managers: tree nodes, the list and its columns, Extended / Standard, the Actions pane,
links, Start / Stop (with "Stop Other Services") / Pause / Resume / Restart, the protected
refusal, polkit's refusal, Properties (General, Log On, Recovery, Dependencies, the startup
type through Apply), a change found through the managers' signals, keys, dark and light looks
(own switch and the shell-wide file), window-manager checks, the pictures in shots/.

Never touches :0 and never a real manager: both addresses point at the stand-ins and HOME is
the harness's throwaway one."""

import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402

W = os.environ["W"]
ENV, PROCS = fixture.start(os.path.join(W, "fake"))
os.environ.update(ENV)
os.environ["NFUA_SERVICES_DEBOUNCE_MS"] = "150"

from nfua_common import scale, theme   # noqa: E402
import wire   # noqa: E402
scale.qt_scaling_off(wire.APP)
import protect   # noqa: E402

from PyQt6.QtCore import QEventLoop, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402

from nfua_common.testing import wmcheck   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402
import icons   # noqa: E402
import look as looks   # noqa: E402
import model   # noqa: E402

t = Checks("gui")
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


qa, win = app.build(scale_factor=2.0)
win.load_now()
win.resize(2560, 1300)
win.show()
from nfua_common.qt import widgets   # noqa: E402
widgets.wait_painted(win, 5.0)


def rows():
    return [win.list.topLevelItem(i).text(0) for i in range(win.list.topLevelItemCount())]


def row(name):
    for i in range(win.list.topLevelItemCount()):
        it = win.list.topLevelItem(i)
        if it.text(0) == name:
            return it
    raise AssertionError("no row %r in %r" % (name, rows()))


def pick(name):
    win.list.setCurrentItem(row(name))
    spin(30)


def node(key):
    win.nav.setCurrentItem(win.nav_items[key])
    spin(30)


def pane_keys():
    return {k: b.isEnabled() for k, b in win.pane.rows.items()}


def grab(w, name):
    spin(150)
    return w.grab().save(os.path.join(SHOTS, name))


def dialog(name):
    for x in win.dialogs:
        if x.objectName() == name:
            return x
    return None


def writes_since(n):
    return fixture.writes(ENV)[n:]


# ---------------------------------------------------------------------------------------------
def s_icons():
    from PyQt6.QtGui import QColor, QImage, QPainter
    names = ("app", "service", "shell", "user_services", "shield", "start", "stop", "pause", "resume", "restart",
             "properties", "refresh", "export", "help", "back", "forward", "tree", "pane", "warning", "blocked")
    sheet = QImage(40 * len(names) + 20, 100, QImage.Format.Format_ARGB32)
    sheet.fill(QColor("#808080"))
    p = QPainter(sheet)
    for i, n in enumerate(names):
        for j, mode in enumerate(("dark", "light")):
            c = looks.table(mode)
            p.fillRect(10 + 40 * i - 2, 8 + 46 * j, 36, 36, QColor(c["tree"]))
            im = icons.image(n, 32, c)
            p.drawImage(10 + 40 * i, 10 + 46 * j, im)
            t.ok(any(im.pixelColor(x, y).alpha() > 0 for x in range(0, 32, 2) for y in range(0, 32, 2)),
                 "icon %s drawn (%s)" % (n, mode))
    p.end()
    t.ok(sheet.save(os.path.join(SHOTS, "icon-sheet.png")), "picture: icon sheet")


def s_start():
    t.eq(win.windowTitle(), "Services", "window title")
    t.eq([win.list.headerItem().text(i) for i in range(5)], list(app.COLUMNS), "the classic columns")
    t.eq(win.node, "system", "opens on Services (Local)")
    t.eq(len(rows()), fixture.COUNTS["system"], "every system service listed")
    t.eq(rows(), sorted(rows(), key=str.lower), "sorted by name")
    it = row("CUPS Scheduler")
    t.eq([it.text(i) for i in range(5)], ["CUPS Scheduler", "Common UNIX Printing System(tm) - daemon", "Running",
                                          "Automatic (Trigger Start)", "Local System"], "a row's five columns")
    t.eq(row("OpenBSD Secure Shell server").text(2), "", "stopped: blank status as the classic console")
    st = win.status()
    t.ok(st["visible"] and st["watching"], "status: visible, watching the managers' signals", st)
    t.eq(st["counts"]["user"]["services"], fixture.COUNTS["user"], "status counts")
    node("user")
    t.eq(len(rows()), fixture.COUNTS["user"], "Services (User) lists the user manager's services")
    t.ok(win.nav_items["user"].text(0).startswith("Services (User: "), "user node names the user")
    node("shell")
    t.eq(sorted(rows()), sorted(["Search: search service", "Power Options: power button handler",
                                 "[systemd-run] %s/.local/bin/nfua-notepad" % os.environ["HOME"]]),
         "This shell's services: only the shell's units")
    node("system")
    win.list.sortByColumn(2, Qt.SortOrder.AscendingOrder)
    spin(30)
    st2 = [win.list.topLevelItem(i).text(2) for i in range(win.list.topLevelItemCount())]
    t.ok(st2.index("") > st2.index("Running"), "Status sort: Running before blank")
    win.list.sortByColumn(0, Qt.SortOrder.AscendingOrder)


def s_extended():
    node("system")
    pick("CUPS Scheduler")
    e = win.extended
    t.eq(e.name.text(), "CUPS Scheduler", "Extended: the service's name")
    vis = sorted(k for k, lab in e.links.items() if lab.isVisibleTo(e))
    t.eq(vis, ["pause", "restart", "stop"], "Extended: Stop / Pause / Restart links for a running service")
    t.ok("Common UNIX Printing" in e.desc.text() and "cups.service" in e.desc.text(), "Extended: description + unit")
    t.ok(grab(win, "main-extended-dark.png"), "picture: Extended view (dark)")
    pick("OpenBSD Secure Shell server")
    t.eq(sorted(k for k, lab in e.links.items() if lab.isVisibleTo(e)), ["start"], "stopped: only Start the service")
    pk = pane_keys()
    t.ok(pk["start"] and not pk["stop"] and not pk["pause"] and pk["properties"], "Actions pane follows the selection", pk)
    pick("Network Manager")
    t.ok(e.prot.isVisibleTo(e) and "network" in e.prot.text(), "Extended: protected note")
    win.set_view("standard")
    spin(50)
    t.ok(not e.isVisible() and win.cfg.data["view"] == "standard", "Standard tab hides the Extended part (saved)")
    t.ok(grab(win, "main-standard-dark.png"), "picture: Standard view (dark)")
    win.tabs.setCurrentIndex(0)
    spin(50)
    t.ok(e.isVisible() and win.cfg.data["view"] == "extended", "Extended tab brings it back")


def s_stop():
    node("system")
    pick("CUPS Scheduler")
    n = len(fixture.writes(ENV))
    d = win.do_action("stop")
    spin(100)
    t.ok(d is not None and d.objectName() == "stopConfirm", "Stop asks first")
    t.eq([d.items.item(i).text() for i in range(d.items.count())], ["Make remote CUPS printers available locally"],
         "Stop Other Services lists the dependent that stops too")
    t.eq(d.windowTitle(), "Stop Other Services", "the classic title")
    t.ok(grab(d, "stop-confirm-dark.png"), "picture: stop confirmation (dark)")
    d.press("no")
    spin(150)
    t.eq(writes_since(n), [], "No: nothing sent")
    d = win.do_action("stop")
    spin(50)
    d.press("yes")
    t.ok(until(lambda: row("CUPS Scheduler").text(2) == "", 5), "Yes: CUPS stops (row updated from the signal)")
    t.ok(until(lambda: row("Make remote CUPS printers available locally").text(2) == "", 5), "... and its dependent")
    w = writes_since(n)
    t.eq([(x["method"], x["args"][0], x["interactive"]) for x in w], [("StopUnit", "cups.service", True)],
         "one StopUnit, with polkit's interactive flag")
    t.ok(until(lambda: not win.busy, 3), "the Service Control window closed")
    pick("CUPS Scheduler")
    win.do_action("start")
    t.ok(until(lambda: row("CUPS Scheduler").text(2) == "Running", 5), "Start: running again")
    with open(model.changes_log_path()) as f:
        log = f.read()
    t.ok("cups.service\tstop\tdone" in log and "cups.service\tstart\tdone" in log, "changes.log has both")


def s_protected():
    node("system")
    pick("Network Manager")
    n = len(fixture.writes(ENV))
    t.ok(win.acts["stop"].isEnabled(), "Stop is offered for a warned service (full control)")
    d = win.do_action("stop")
    spin(100)
    t.ok(d is not None and d.objectName() == "dangerWarning", "warned service: the red warning first")
    t.ok("network connection" in d.text.text() and d.head is not None and d.head.isVisibleTo(d),
         "the warning says what happens, with the red headline", d.text.text())
    t.eq(d.strip.buttons["no"].isDefault(), True, "No is the default button")
    t.ok(grab(d, "warning-stop-dark.png"), "picture: red warning (dark)")
    d.press("no")
    spin(100)
    t.eq(writes_since(n), [], "No: nothing sent")
    d = win.do_action("stop")
    spin(80)
    d.press("yes")
    t.ok(until(lambda: row("Network Manager").text(2) == "", 5), "Yes: Network Manager stops (no second question)")
    t.eq([(x["method"], x["interactive"]) for x in writes_since(n)], [("StopUnit", True)], "one StopUnit, polkit flag")
    win.do_action("start")
    t.ok(until(lambda: row("Network Manager").text(2) == "Running", 5), "Start: no warning, running again")
    # a hard block: greyed, and a refusal with the reason
    pick("Light Display Manager")
    t.ok(not win.acts["stop"].isEnabled() and not win.acts["restart"].isEnabled(), "lightdm: Stop / Restart greyed")
    e = win.extended
    t.ok(not e.links["stop"].isVisibleTo(e) and "Not offered" in e.prot.text(), "Extended: no Stop link, the note says why")
    n = len(fixture.writes(ENV))
    d = win.request(win.current(), "stop", None)
    spin(80)
    t.ok(d is not None and d.objectName() == "blockedRefusal" and "this session and every open program" in d.text.text(),
         "lightdm stop: refused with the reason", d.text.text())
    t.ok(grab(d, "blocked-stop-dark.png"), "picture: hard block (dark)")
    d.press("ok")
    # the typed name: lightdm Disabled
    d = win.request(win.current(), "startup", "Disabled")
    spin(80)
    t.ok(d is not None and d.objectName() == "dangerWarning" and d.typed is not None, "lightdm Disabled: warning + name field")
    t.ok("sudo systemctl unmask lightdm.service" in d.text.text(), "... with the recovery command")
    t.ok(not d.strip.buttons["yes"].isEnabled(), "Yes greyed until the name is typed")
    QTest.keyClicks(d.typed, "lightdm")
    t.ok(d.strip.buttons["yes"].isEnabled(), "typed: Yes offered")
    t.ok(grab(d, "warning-typed-dark.png"), "picture: typed-name warning (dark)")
    d.press("no")
    spin(80)
    t.eq(writes_since(n), [], "nothing sent")
    node("user")
    pick("Search: search service")
    d = win.do_action("restart")
    spin(80)
    t.ok(d is not None and d.objectName() == "dangerWarning" and (protect.shell_tool() + " --restart search") in d.text.text(),
         "a shell app: warning that points to the shell tool's --restart")
    d.press("no")
    pick("Power Options: power button handler")
    t.ok(not win.acts["stop"].isEnabled() and win.acts["restart"].isEnabled(),
         "nfua-power without xfce4-power-manager: Stop greyed, Restart offered")
    d = win.request(win.current(), "stop", None)
    spin(80)
    t.ok(d.objectName() == "blockedRefusal" and "power button" in d.text.text(), "nfua-power stop: refused, says why")
    d.press("ok")
    t.eq(writes_since(n), [], "still nothing sent")


def s_polkit():
    node("system")
    pick("OpenBSD Secure Shell server")
    fixture.control("system", "SetPolkit", "deny", env=ENV)
    win.do_action("start")
    t.ok(until(lambda: dialog("changeFailed") is not None, 5), "polkit says no: a message")
    d = dialog("changeFailed")
    t.ok("Access is denied" in d.text.text() and "start" in d.text.text(), "the message says access is denied", d.text.text())
    d.press("ok")
    fixture.control("system", "SetPolkit", "allow", env=ENV)
    t.eq(row("OpenBSD Secure Shell server").text(2), "", "ssh still stopped")
    win.do_action("start")
    t.ok(until(lambda: row("OpenBSD Secure Shell server").text(2) == "Running", 5), "allowed: ssh starts")


def s_pause():
    node("user")
    pick("Syncthing - Open Source Continuous File Synchronization")
    win.do_action("pause")
    t.ok(until(lambda: row("Syncthing - Open Source Continuous File Synchronization").text(2) == "Paused", 5),
         "Pause: Paused (cgroup freezer)")
    t.ok(win.acts["resume"].isEnabled() and not win.acts["pause"].isEnabled(), "Resume offered, Pause not")
    win.do_action("resume")
    t.ok(until(lambda: row("Syncthing - Open Source Continuous File Synchronization").text(2) == "Running", 5), "Resume: Running")
    w = fixture.writes(ENV)[-2:]
    t.eq([(x["method"], x["interactive"]) for x in w], [("FreezeUnit", False), ("ThawUnit", False)],
         "user manager: no polkit")


def s_properties():
    node("system")
    pick("CUPS Scheduler")
    d = win.do_action("properties")
    spin(150)
    t.ok(isinstance(d, dialogs.Properties), "Properties opens")
    t.eq(d.windowTitle(), "CUPS Scheduler Properties (Local Computer)", "title as the classic console")
    t.eq((d.v_name.text(), d.v_exec.text(), d.v_startup.currentText(), d.v_status.text()),
         ("cups.service", "/usr/sbin/cupsd -l", "Automatic", "Running"), "General: name, path, startup type, status")
    m = d.v_startup.model()
    t.ok(not m.item(d.v_startup.findData("Automatic (Delayed Start)")).isEnabled(), "Delayed Start greyed (no systemd form)")
    t.ok(d.btn["stop"].isEnabled() and not d.btn["start"].isEnabled() and d.btn["pause"].isEnabled(), "status buttons")
    t.ok(not d.v_params.isEnabled() and "template" in d.v_params.toolTip(), "Start parameters greyed with the reason")
    t.ok(grab(d, "properties-general-dark.png"), "picture: Properties General (dark)")
    d.tabs.setCurrentIndex(1)
    t.ok(d.r_system.isChecked() and not d.r_system.isEnabled(), "Log On: Local System, read-only")
    t.ok(grab(d, "properties-logon-dark.png"), "picture: Log On (dark)")
    d.tabs.setCurrentIndex(2)
    t.eq((d.v_restart.currentData(), d.v_restart.isEnabled(), d.v_burst.isEnabled()), ("on-failure", True, True),
         "Recovery: Restart= policy, editable")
    t.ok("/etc/systemd/system/cups.service.d/90-nfua-services.conf" in d.v_recovery_note.text() and
         "polkit" in d.v_recovery_note.text(), "Recovery: says where it writes and that polkit asks", d.v_recovery_note.text())
    t.ok(not d.b_unitfile.isEnabled(), "no drop-in of ours: 'Use the unit file's settings' greyed")
    t.ok(grab(d, "properties-recovery-dark.png"), "picture: Recovery (dark)")
    n = len(fixture.writes(ENV))
    d.v_restart.setCurrentIndex(d.v_restart.findData("always"))
    d.v_restart_after.setValue(5)
    d.v_burst.setValue(3)
    d.v_interval.setValue(60)
    t.ok(d.strip.buttons["apply"].isEnabled(), "Recovery change: Apply offered")
    d.apply()
    t.ok(until(lambda: d.s.recovery()["ours"] and d.v_restart.currentData() == "always", 5),
         "Apply: the dialog shows the settings from our drop-in")
    t.eq([(x["method"], x["interactive"]) for x in writes_since(n)], [("StartTransientUnit", True), ("Reload", True)],
         "root helper + reload, both with polkit's flag")
    f = os.path.join(ENV["NFUA_SERVICES_ETC"], "systemd", "system", "cups.service.d", model.DROPIN)
    t.ok(os.path.exists(f) and "Restart=always" in open(f).read(), "drop-in written")
    t.ok(d.b_unitfile.isEnabled(), "'Use the unit file's settings' offered now")
    t.ok(grab(d, "properties-recovery-changed-dark.png"), "picture: Recovery after Apply (dark)")
    d.b_unitfile.click()
    t.ok(until(lambda: not d.s.recovery()["ours"] and d.v_restart.currentData() == "on-failure", 5),
         "'Use the unit file's settings': back to the unit file")
    t.ok(not os.path.exists(f), "drop-in removed")
    d.tabs.setCurrentIndex(3)
    up = [d.t_up.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) for i in range(d.t_up.topLevelItemCount())]
    down = [d.t_down.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) for i in range(d.t_down.topLevelItemCount())]
    t.eq(up, ["Requires", "Wants", "After"], "Dependencies: what it depends on")
    t.eq(down, ["RequiredBy", "WantedBy", "TriggeredBy", "Before"], "Dependencies: what depends on it")
    t.eq(d.t_down.topLevelItem(0).child(0).text(0), "Make remote CUPS printers available locally",
         "dependents by display name")
    t.ok(grab(d, "properties-dependencies-dark.png"), "picture: Dependencies (dark)")
    d.reject()
    spin(50)
    # the startup type through Apply (user service, no polkit)
    node("user")
    pick("Copy new pictures")
    d = win.do_action("properties")
    spin(100)
    t.eq(d.v_startup.currentText(), "Manual", "photo-backup: Manual")
    t.ok(not d.strip.buttons["apply"].isEnabled(), "Apply greyed before a change")
    n = len(fixture.writes(ENV))
    d.v_startup.setCurrentIndex(d.v_startup.findData("Automatic"))
    t.ok(d.strip.buttons["apply"].isEnabled(), "Apply after a change")
    d.apply()
    t.ok(until(lambda: row("Copy new pictures").text(3) == "Automatic", 5), "Apply: Automatic in the list")
    t.eq([x["method"] for x in writes_since(n)], ["EnableUnitFiles", "Reload"], "enable + reload sent")
    t.ok(until(lambda: d.v_startup.currentText() == "Automatic", 3), "the open dialog follows")
    d.reject()
    spin(50)
    # Startup type AND Recovery changed in one Apply: two changes on one service at once, each closes its own
    # Service Control window (the second used to take the first one's slot: that window stayed open for good)
    node("system")
    pick("CUPS Scheduler")
    d = win.do_action("properties")
    spin(100)
    n = len(fixture.writes(ENV))
    d.v_startup.setCurrentIndex(d.v_startup.findData("Manual"))
    d.tabs.setCurrentIndex(2)
    d.v_restart.setCurrentIndex(d.v_restart.findData("always"))
    d.apply()
    progs = [x for x in win.dialogs if x.objectName() == "serviceControl"]
    t.eq(len(progs), 2, "two changes: two Service Control windows", [x.objectName() for x in win.dialogs])
    t.ok(until(lambda: not win.busy and not any(x.isVisible() for x in progs), 8),
         "both changes done: both Service Control windows closed, nothing busy",
         (win.status()["busy"], [x.isVisible() for x in progs]))
    t.ok(sorted(x["method"] for x in writes_since(n)).count("Reload") >= 1 and
         any(x["method"] == "DisableUnitFiles" for x in writes_since(n)), "both changes were sent",
         [x["method"] for x in writes_since(n)])
    f = os.path.join(ENV["NFUA_SERVICES_ETC"], "systemd", "system", "cups.service.d", model.DROPIN)
    t.ok(until(lambda: os.path.exists(f), 3), "the Recovery drop-in was written too")
    d.reject()
    spin(50)
    win.request(win.current(), "recovery", "remove")       # back as it was for the scenarios after this one
    win.request(win.current(), "startup", "Automatic")
    t.ok(until(lambda: not win.busy and not os.path.exists(f) and row("CUPS Scheduler").text(3).startswith("Automatic"), 8),
         "put back: unit file's recovery, Automatic", (win.status()["busy"], os.path.exists(f),
                                                       row("CUPS Scheduler").text(3), win.messages[-2:]))
    # a protected one: the box is greyed with the reason
    node("system")
    pick("Network Manager")
    d = win.do_action("properties")
    spin(80)
    t.ok(d.v_startup.isEnabled() and d.v_protected.isVisibleTo(d) and "Warning" in d.v_protected.text(),
         "warned: startup type offered, warning note shown")
    d.reject()
    # Disabled on a running service asks first (it stops)
    pick("Network Time Synchronization")
    n = len(fixture.writes(ENV))
    win.request(win.current(), "startup", "Disabled")
    spin(80)
    c = dialog("stopConfirm")
    t.ok(c is not None, "Disabled on a running service asks first")
    c.press("no")
    spin(80)
    t.eq(writes_since(n), [], "No: nothing sent")


def s_live():
    node("system")
    n = win.events
    fixture.control("system", "Set", "anacron.service", "ActiveState", '"active"', env=ENV)
    t.ok(until(lambda: row("Run anacron jobs").text(2) == "Running", 5), "a change elsewhere shows up by itself")
    t.ok(win.events > n, "found through the manager's signal (no polling)")
    fixture.control("system", "Set", "anacron.service", "ActiveState", '"inactive"', env=ENV)
    t.ok(until(lambda: row("Run anacron jobs").text(2) == "", 5), "... and back")
    t.ok(win.debounce.isSingleShot() and win.unit_timer.isSingleShot(), "the only timers are single shots")


def s_stale_reads():
    """A slow read of one service that started before a newer scan, a newer read of that service or
    a finished change must not overwrite the newer state (row, model, open Properties) when it ends."""
    sid, name = "system:anacron.service", "Run anacron jobs"
    real = model.read_one
    gate = {"armed": False, "obj": None, "last": None}
    held, entered, left = threading.Event(), threading.Event(), threading.Event()

    def slow(mgr, old, path):           # stand-in: reads the stand-in manager now, answers when released
        fresh = real(mgr, old, path)
        if gate["armed"] and old.id == sid:
            gate["armed"] = False
            gate["obj"] = fresh
            entered.set()
            held.wait(10)
            left.set()
        elif old.id == sid:
            gate["last"] = fresh
        return fresh

    def hold():                         # start the read that will be late
        for e in (held, entered, left):
            e.clear()
        gate["armed"] = True
        win.pending_units.add(sid)
        win._read_pending()
        return until(entered.is_set, 5)

    def release():
        held.set()
        ok = left.wait(5)
        spin(200)                       # its answer reaches the window (queued signal)
        return ok

    def shows(status):
        s = win.scan.by_id().get(sid)
        return (row(name).text(2), s.status if s else None, d.v_status.text()) == (status, status, status or "Stopped")

    def state():
        s = win.scan.by_id().get(sid)
        return row(name).text(2), s.status if s else None, d.v_status.text()

    model.read_one = slow
    win._relay.bus.disconnect(win._bus_event)       # only the reads this test starts
    try:
        node("system")
        pick(name)
        d = win.do_action("properties")
        spin(100)
        t.ok(isinstance(d, dialogs.Properties) and shows(""), "anacron stopped, Properties open", state())
        # 1. an older read of the service lands after a newer scan
        t.ok(hold(), "a read of anacron is held (it saw: stopped)")
        fixture.control("system", "Set", "anacron.service", "ActiveState", '"active"', env=ENV)
        n = win.scans
        win.rescan()
        t.ok(until(lambda: win.scans > n and shows("Running"), 5), "a newer scan shows it running", state())
        t.ok(release(), "the held read ends")
        t.ok(shows("Running"), "after a newer scan: the late read is dropped (row, model, Properties)", state())
        # 2. an older read lands after a newer read of the same service
        t.ok(hold(), "a read of anacron is held (it saw: running)")
        fixture.control("system", "Set", "anacron.service", "ActiveState", '"inactive"', env=ENV)
        gate["last"] = None
        win.pending_units.add(sid)
        win._read_pending()
        t.ok(until(lambda: gate["last"] is not None and win.scan.by_id().get(sid) is gate["last"] and shows(""), 5),
             "a newer read shows it stopped", state())
        t.ok(release(), "the held read ends")
        t.ok(shows(""), "after a newer read: the late read is dropped (row, model, Properties)", state())
        # 3. an older read lands after a finished change (before the read that follows the change)
        t.ok(hold(), "a read of anacron is held (it saw: stopped)")
        quiet = lambda _r: (win.unit_timer.stop(), win.debounce.stop())    # runs right after _done
        win._relay.done.connect(quiet)
        try:
            win.run_change(win.lookup("system", "anacron.service"), "start", None, confirmed=True)
            t.ok(until(lambda: not win.busy, 5), "Start of anacron done")
        finally:
            win._relay.done.disconnect(quiet)
        stale = gate["obj"]
        t.ok(release(), "the held read ends")
        t.ok(win.scan.by_id().get(sid) is not stale and d.s is not stale,
             "after a finished change: the late read is dropped (model, Properties)")
        win._read_pending()             # the read that follows the change
        t.ok(until(lambda: shows("Running"), 5), "the read after the change shows it running", state())
        win.run_change(win.lookup("system", "anacron.service"), "stop", None, confirmed=True)
        t.ok(until(lambda: not win.busy and shows(""), 5), "stopped again", state())
        # 4. an older scan lands after a newer read of the service: shown, then that service is read again
        real_scan = model.scan
        sheld, sentered, sleft = threading.Event(), threading.Event(), threading.Event()

        def slow_scan(managers):
            r = real_scan(managers)
            sentered.set()
            sheld.wait(10)
            sleft.set()
            return r
        t.ok(until(lambda: not win.debounce.isActive() and not win.scanning, 5), "no scan pending (the Stop's is done)")
        model.scan = slow_scan
        try:
            n = win.scans
            win.rescan()
            t.ok(until(sentered.is_set, 5), "a scan is held (it saw: stopped)")
        finally:
            model.scan = real_scan
        fixture.control("system", "Set", "anacron.service", "ActiveState", '"active"', env=ENV)
        gate["last"] = None
        win.pending_units.add(sid)
        win._read_pending()
        t.ok(until(lambda: win.scan.by_id().get(sid) is gate["last"] and shows("Running"), 5),
             "a newer read shows it running", state())
        t.ok(not win.again, "no second scan queued behind it")
        sheld.set()
        t.ok(sleft.wait(5) and until(lambda: win.scans > n, 5), "the held scan ends and is shown")
        t.ok(until(lambda: shows("Running"), 5), "after an older scan: the service is read again (row, model, Properties)",
             state())
        fixture.control("system", "Set", "anacron.service", "ActiveState", '"inactive"', env=ENV)
        win.pending_units.add(sid)
        win._read_pending()
        t.ok(until(lambda: shows(""), 5), "anacron stopped as before", state())
        d.reject()
        spin(50)
    finally:
        model.read_one = real
        win._relay.bus.connect(win._bus_event)


def s_keys():
    node("system")
    pick("OpenBSD Secure Shell server")
    win.list.setFocus()
    n = len(win.dialogs)
    QTest.keyClick(win.list, Qt.Key.Key_Return)
    spin(150)
    t.ok(len(win.dialogs) == n + 1 and isinstance(win.dialogs[-1], dialogs.Properties), "Enter opens Properties")
    win.dialogs[-1].reject()
    spin(50)
    s = win.scans
    QTest.keyClick(win, Qt.Key.Key_F5)
    t.ok(until(lambda: win.scans > s, 5), "F5 reads again")
    QTest.keyClicks(win.list, "net")
    spin(80)
    t.eq(win.list.currentItem().text(0), "Network Manager", "type-to-find in the list")


def s_export():
    path = os.path.join(W, "list.txt")
    node("system")
    t.eq(win.export_to(path), path, "Export List writes the file")
    lines = open(path).read().splitlines()
    t.eq(lines[0].split("\t"), list(app.COLUMNS), "header row")
    t.eq(len(lines), fixture.COUNTS["system"] + 1, "one line per service")


def s_light():
    win.set_theme("light")
    spin(200)
    t.eq(looks.MODE["now"], "light", "own switch: Light")
    t.eq(win.status()["theme"], "light", "status says light")
    c = looks.C
    t.ok(theme.contrast(c["text"], c["window"]) >= 4.5 and theme.contrast(c["tree_text"], c["tree"]) >= 4.5,
         "light: text contrasts with its background")
    t.ok(theme.contrast(c["link"], c["tree"]) >= 4.5, "light: links readable")
    node("system")
    pick("CUPS Scheduler")
    t.ok(grab(win, "main-extended-light.png"), "picture: Extended view (light)")
    d = win.do_action("properties")
    t.ok(grab(d, "properties-general-light.png"), "picture: Properties General (light)")
    d.tabs.setCurrentIndex(3)
    t.ok(grab(d, "properties-dependencies-light.png"), "picture: Dependencies (light)")
    d.reject()
    d = win.do_action("stop")
    t.ok(grab(d, "stop-confirm-light.png"), "picture: stop confirmation (light)")
    d.press("no")
    pick("Network Manager")
    d = win.do_action("stop")
    t.ok(grab(d, "warning-stop-light.png"), "picture: red warning (light)")
    d.press("no")
    pick("Light Display Manager")
    d = win.request(win.current(), "stop", None)
    t.ok(grab(d, "blocked-stop-light.png"), "picture: hard block (light)")
    d.press("ok")
    d = win.request(win.current(), "startup", "Disabled")
    QTest.keyClicks(d.typed, "lightdm")
    t.ok(grab(d, "warning-typed-light.png"), "picture: typed-name warning (light)")
    d.press("no")
    pick("CUPS Scheduler")
    d = win.do_action("properties")
    d.tabs.setCurrentIndex(2)
    t.ok(grab(d, "properties-recovery-light.png"), "picture: Recovery (light)")
    d.reject()
    p = dialogs.Progress(win.look, win, "stop", "CUPS Scheduler", "Local Computer")
    p.note.setText("If an authentication window opens, answer it there (polkit).")
    p.show()
    t.ok(grab(p, "service-control-light.png"), "picture: Service Control (light)")
    p.close()
    win.set_theme("dark")
    spin(150)
    p = dialogs.Progress(win.look, win, "stop", "CUPS Scheduler", "Local Computer")
    p.show()
    t.ok(grab(p, "service-control-dark.png"), "picture: Service Control (dark)")
    p.close()
    t.eq(looks.MODE["now"], "dark", "own switch: Dark again")


def s_follow_file():
    os.environ["NFUA_SHELL_THEME"] = ""
    f = theme.mode_file()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, "w") as fh:
        json.dump({"apps": "dark", "shell": "dark"}, fh)
    theme.rewatch()
    win.set_theme("follow")
    spin(200)
    t.eq(looks.MODE["now"], "dark", "follow: dark from the file")
    with open(f, "w") as fh:
        json.dump({"apps": "light", "shell": "dark"}, fh)
    t.ok(until(lambda: looks.MODE["now"] == "light", 5), "follow: the open window turns light when the file changes")
    with open(f, "w") as fh:
        json.dump({"apps": "dark", "shell": "dark"}, fh)
    t.ok(until(lambda: looks.MODE["now"] == "dark", 5), "... and dark again")
    os.environ["NFUA_SHELL_THEME"] = "dark"
    theme.rewatch()


def s_wm():
    wmcheck.maximize_restore(t, win, tracker=win.track)
    wmcheck.raise_from_behind(t, win)


def s_safety():
    calls = fixture.calls(ENV)
    t.ok(calls and all(c["scope"] in ("system", "user") for c in calls), "every call went to a stand-in")
    sys_writes = [c for c in fixture.writes(ENV) if c["scope"] == "system"]
    t.ok(sys_writes and all(c["interactive"] for c in sys_writes), "every system change carried the polkit flag")


try:
    for fn in (s_icons, s_start, s_extended, s_stop, s_protected, s_polkit, s_pause, s_properties, s_live, s_stale_reads, s_keys,
               s_export, s_light, s_follow_file, s_wm, s_safety):
        t.section(fn, "section %s ran to the end" % fn.__name__[2:])
finally:
    fixture.stop(PROCS)
from nfua_common.testing import qt_exit   # noqa: E402
qt_exit(t)                         # windows closed while the app stands; no Qt teardown by the interpreter
