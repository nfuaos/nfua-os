"""The window on a private hidden screen (run through nfua_hidden, with xfwm4), fed by the
stand-in machine: tree, overview, task list and details, the Actions pane, Run / End /
Enable / Disable / Delete against the stand-in tools, keys, the Create Basic Task wizard,
Create Task and Properties, dark and light looks (own switch and the shell-wide file), a
change found through the file watch, window-manager checks, and the pictures in shots/.

Never touches :0 and never the real schedule: $NFUA_TASKSCHED_BIN points at the stand-ins
(model.Tools uses nothing else while it is set) and HOME is the harness's throwaway one."""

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

import fixture   # noqa: E402

W = os.environ["W"]
ENV = fixture.build(os.path.join(W, "fake"))
os.environ.update(ENV)
os.environ["NFUA_TASKSCHED_DEBOUNCE_MS"] = "150"
os.environ["NFUA_TASKSCHED_SERVER"] = os.path.join(W, "tasksched-gui.sock")
os.environ["NFUA_TASKSCHED_CONFIRM"] = "yes"
OPENED = os.path.join(W, "opened")                    # the stand-in opener writes its argument here
with open(os.path.join(W, "opener"), "w") as f:
    f.write('#!/bin/sh\nprintf "%%s\\n" "$1" > %s\n' % OPENED)
os.chmod(os.path.join(W, "opener"), 0o755)
os.environ["NFUA_TASKSCHED_OPENER"] = os.path.join(W, "opener")
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire   # noqa: E402
from nfua_common import scale, theme   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, Qt, QTimer   # noqa: E402
from PyQt6.QtTest import QTest   # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton, QToolButton   # noqa: E402

from nfua_common.testing import wmcheck   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402
import look as looks   # noqa: E402
import model   # noqa: E402
import units   # noqa: E402

t = Checks("gui")
WARNINGS = []


def _warn(parent, title, text, *a, **k):            # message boxes are recorded, never modal here
    WARNINGS.append(text)


for _m in (app, dialogs):
    _m.QMessageBox.warning = staticmethod(_warn)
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
win.resize(1900, 1150)
win.show()
from nfua_common.qt import widgets   # noqa: E402
widgets.wait_painted(win, 5.0)
S = {}


def rows():
    return [win.tasks.topLevelItem(i).text(0) for i in range(win.tasks.topLevelItemCount())]


def pick(name):
    for i in range(win.tasks.topLevelItemCount()):
        it = win.tasks.topLevelItem(i)
        if it.text(0) == name:
            win.tasks.setCurrentItem(it)
            spin(30)
            return it
    raise AssertionError("no row %r in %r" % (name, rows()))


def folder(name):
    it = win.lib_item if name == "" else win.folder_items[name]
    win.nav.setCurrentItem(it)
    spin(30)


def pane_keys():
    return {k: b.isEnabled() for k, b in win.pane.rows.items()}


def grab(w, name):
    spin(150)
    return w.grab().save(os.path.join(SHOTS, name))


def calls_since(n):
    return fixture.calls(ENV)[n:]


# ---------------------------------------------------------------------------------------------
def s_icons():
    from PyQt6.QtGui import QColor, QImage, QPainter
    import icons
    sizes = (16, 22, 24, 32, 48, 64, 96, 128, 256)
    sheet = QImage(sum(sizes) + 10 * len(sizes) + 10, 548, QImage.Format.Format_ARGB32)
    sheet.fill(QColor("#808080"))
    p = QPainter(sheet)
    x = 10
    for s in sizes:
        p.fillRect(x - 2, 8, s + 4, 262, QColor("#202020"))
        p.fillRect(x - 2, 278, s + 4, 262, QColor("#f0f0f0"))
        im = icons.image("app", s)
        p.drawImage(x, 10, im)
        p.drawImage(x, 280, im)
        t.ok(im.pixelColor(s // 2, s // 2).alpha() > 0, "app icon drawn at %d px" % s)
        x += s + 10
    p.end()
    t.ok(sheet.save(os.path.join(SHOTS, "icon-sheet.png")), "picture: icon sheet")


def s_start():
    t.eq(win.windowTitle(), "Task Scheduler", "window title")
    t.eq(win.root_item.text(0), "Task Scheduler (Local)", "root node")
    t.eq(win.lib_item.text(0), "Task Scheduler Library", "library node")
    t.eq([win.lib_item.child(i).text(0) for i in range(win.lib_item.childCount())],
         ["NFUA shell", "User timers", "System timers", "Cron", "At log on"], "folders")
    t.eq(win.snap.counts(), fixture.COUNTS, "counts per folder")
    t.eq(win.middle.currentIndex(), 0, "the root shows the overview")
    t.ok(win.status_grid.topLevelItemCount() >= 5, "Task Status lists the runs of the last 24 hours",
         win.status_grid.topLevelItemCount())
    t.ok("failed" in win.status_sum.text() and "1 running" in win.status_sum.text(), "Task Status summary",
         win.status_sum.text())
    names = [win.active_grid.topLevelItem(i).text(0) for i in range(win.active_grid.topLevelItemCount())]
    t.ok("old-cleanup" not in names and "backup-photos" in names and "logrotate" in names,
         "Active Tasks: enabled timers only", names)
    t.eq(win.active_sum.text(), "Summary: %d total" % len(names), "Active Tasks summary")
    # the order follows the stand-in times, which move with the clock (logrotate's next run is the
    # coming midnight, sync-mail's is now + 10 min): compute it, never assume it
    want = [x.name for x in model.active_order(x for x in win.snap.tasks if x.enabled and x.kind == "timer")]
    t.eq(names, want, "Active Tasks sorted by next run time, then by name")
    times = [win.snap.get(win.active_grid.topLevelItem(i).data(0, app.ROLE)).next_run
             for i in range(win.active_grid.topLevelItemCount())]
    t.ok(all(a <= b for a, b in zip(times, times[1:]) if a and b), "... next run times never go down")
    t.ok(grab(win, "main-overview-dark.png"), "picture: overview (dark)")
    t.eq([k for k in win.pane.rows], ["basic", "create", "refresh", "help"], "Actions pane on the root")


def s_folder():
    folder("User timers")
    t.eq(win.middle.currentIndex(), 1, "a folder shows the task list")
    t.eq(sorted(rows()), ["backup-photos", "long-job", "old-cleanup", "sync-mail"], "user timers listed")
    t.eq([win.tasks.headerItem().text(i) for i in range(8)], list(app.COLUMNS), "the classic columns")
    it = pick("sync-mail")
    t.eq((it.text(1), it.text(5)), ("Ready", "Exit code 2. (0x2)"), "status and last result")
    t.ok("repeat every 15 minutes" in it.text(2), "trigger column", it.text(2))
    t.ok(it.text(3) and it.text(4), "next and last run times shown")
    det = win.details
    t.eq(det.task.name, "sync-mail", "details follow the selection")
    t.eq(det.trig.topLevelItem(0).text(0), "At startup", "Triggers tab kind")
    t.ok("OnBootSec=2min" in det.trig.raw.text(), "raw expression visible in the Triggers tab", det.trig.raw.text())
    t.eq(det.acts.topLevelItem(0).text(1), "/usr/bin/mbsync -a", "Actions tab")
    det.setCurrentWidget(det.history)
    spin(50)
    t.ok(det.history.grid.topLevelItemCount() >= 10, "History tab from the journal",
         det.history.grid.topLevelItemCount())
    t.eq(det.history.grid.topLevelItem(0).text(3) in ("Action start failed", "Task failed"), True, "newest first")
    det.setCurrentIndex(0)
    k = pane_keys()
    t.eq((k["run"], k["end"], k["disable"], k["properties"], k["delete"], k["change"]), (True, False, True, True, True, True),
         "Actions pane for another user timer: Delete and Edit too (full control)")
    t.ok("export" not in k, "no Export for a timer not created here")
    pick("long-job")
    t.eq(win.tasks.currentItem().text(1), "Running", "running task")
    k = pane_keys()
    t.eq((k["run"], k["end"]), (False, True), "running: End, not Run")
    pick("old-cleanup")
    t.ok("enable" in pane_keys() and "disable" not in pane_keys(), "disabled task offers Enable")
    pick("backup-photos")
    t.ok(grab(win, "main-folder-dark.png"), "picture: folder (dark)")
    folder("System timers")
    pick("logrotate")
    k = pane_keys()
    t.eq((k["run"], k["end"], k["disable"], k["delete"], k["properties"], k["change"]), (True, False, True, True, True, True),
         "system timer: every action (each one warns and asks polkit)")
    t.eq(win.tasks.currentItem().text(5), "Exit code 1. (0x1)", "system last result")
    folder("At log on")
    pick("Clipboard history")
    t.ok("autoruns" in pane_keys(), "log-on entry links to NFUA Startup")
    t.eq(win.tasks.currentItem().text(2), "At log on of %s" % model.user_name(), "log-on trigger")
    folder("Cron")
    t.eq(len(rows()), 4, "cron jobs")
    pick("true (crontab, line 3)")
    k = pane_keys()
    t.ok(k["change"] and k["disable"] and k["delete"] and "run" in k and not k["run"], "cron line: Edit / Disable / Delete")
    folder("NFUA shell")
    t.eq(rows(), ["shell-doctor"], "shell job folder")
    folder("")
    t.eq(rows(), ["Water the plants"], "own task in the library root")
    k = pane_keys()
    t.ok(k["delete"] and k["export"], "own task: Delete and Export")


def s_actions():
    folder("User timers")
    pick("backup-photos")
    n = len(fixture.calls(ENV))
    win.do_action("run")
    t.ok(until(lambda: win.snap.get("user:backup-photos.timer").status == "Running"), "Run: the task runs")
    t.ok(["systemctl", "--user", "start", "--no-block", "backup-photos.service"] in calls_since(n), "Run command")
    pick("backup-photos")
    win.do_action("end")
    t.ok(until(lambda: win.snap.get("user:backup-photos.timer").status == "Ready"), "End: the task stops")
    pick("backup-photos")
    win.do_action("disable")
    t.ok(until(lambda: win.snap.get("user:backup-photos.timer").status == "Disabled"), "Disable")
    t.eq(win.tasks.currentItem().text(0), "backup-photos", "selection kept across the refresh")
    win.do_action("enable")
    t.ok(until(lambda: win.snap.get("user:backup-photos.timer").status == "Ready"), "Enable")
    # delete a user timer not created here (plain confirmation; the file goes to deleted/)
    pick("old-cleanup")
    win.do_action("delete")
    t.ok(until(lambda: win.snap.get("user:old-cleanup.timer") is None), "Delete: a user timer not created here goes")
    t.ok(not os.path.exists(os.path.join(model.unit_dir(), "old-cleanup.timer")), "... its file moved to deleted/")
    # Edit: a drop-in
    pick("backup-photos")
    d = win.do_action("change")
    spin(100)
    t.ok(isinstance(d, dialogs.TimerEdit) and "OnCalendar=*-*-* 03:00:00" in d.schedule.toPlainText(),
         "Edit opens with the timer's systemd lines")
    t.ok("At 3:00 AM every day" in d.words.text(), "... and plain words under them", d.words.text())
    d.schedule.setPlainText("OnCalendar=Mon *-*-* 06:00:00")
    t.ok("Monday" in d.words.text(), "the words follow the typing", d.words.text())
    t.ok(grab(d, "edit-timer-dark.png"), "picture: Edit timer (dark)")
    d.schedule.setPlainText("Nonsense=1")
    d.accept()
    t.ok(d.isVisible() and "Not a schedule line" in d.error.text(), "a wrong line is refused in the dialog")
    d.schedule.setPlainText("OnCalendar=Mon *-*-* 06:00:00")
    d.accept()
    dp = os.path.join(model.unit_dir(), "backup-photos.timer.d", model.DROPIN)
    t.ok(until(lambda: os.path.exists(dp)), "OK: the drop-in is written")
    t.ok(until(lambda: "Monday" in win.snap.get("user:backup-photos.timer").trigger_text), "the list shows the new trigger")
    pick("backup-photos")
    t.ok(pane_keys().get("revert"), "'Use the unit file's schedule' offered now")
    win.do_action("revert")
    t.ok(until(lambda: not os.path.exists(dp)), "revert: drop-in removed")
    # system timers: the red warning first, then systemctl without --user (polkit asks)
    folder("System timers")
    pick("logrotate")
    n = len(fixture.changing_calls(ENV))
    box = win.do_action("run")
    spin(100)
    t.ok(isinstance(box, dialogs.WarningBox) and "system task" in box.head.text() and "polkit" in box.text.text(),
         "system Run: the red warning", box.text.text() if box else None)
    t.ok(box.strip.buttons["no"].isDefault(), "No is the default")
    t.ok(grab(box, "warning-system-dark.png"), "picture: system warning (dark)")
    box.press("no")
    spin(150)
    t.eq(len(fixture.changing_calls(ENV)), n, "No: nothing sent")
    box = win.do_action("run")
    spin(50)
    box.press("yes")
    t.ok(until(lambda: ["systemctl", "start", "--no-block", "logrotate.service"] in fixture.calls(ENV)),
         "Yes: systemctl start (system scope; polkit asks)")
    # Edit a system timer: dialog, then the warning, then systemd-run's root helper
    pick("logrotate")
    d = win.do_action("change")
    spin(80)
    t.ok("/etc/systemd/system/logrotate.timer.d/" in d.note.text() and "polkit" in d.note.text(), "Edit says where and polkit")
    d.schedule.setPlainText("OnCalendar=*-*-* 01:30:00")
    d.accept()
    spin(100)
    box = [x for x in win.dialogs if isinstance(x, dialogs.WarningBox)][-1]
    t.ok("drop-in" in box.text.text(), "the warning names the drop-in")
    box.press("yes")
    local = os.path.join(ENV["NFUA_TASKSCHED_ETC"], "systemd", "system", "logrotate.timer.d", model.DROPIN)
    t.ok(until(lambda: os.path.exists(local)), "system drop-in written by the root helper")
    t.ok(any(c[0] == "systemd-run" and "--wait" in c for c in fixture.calls(ENV)), "... through systemd-run --wait")
    # polkit says no: a message, nothing changed
    st = fixture.state(ENV)
    st["polkit"] = "deny"
    _save(st)
    pick("logrotate")
    n = len(WARNINGS)
    box = win.do_action("disable")
    spin(50)
    box.press("yes")
    t.ok(until(lambda: len(WARNINGS) > n), "polkit refusal: a message")
    t.ok("Access denied" in WARNINGS[-1], "... in words", WARNINGS[-1])
    st = fixture.state(ENV)
    st["polkit"] = "allow"
    _save(st)
    # cron: a line of /etc/cron.d (warning with the package) and the user's crontab (no warning)
    folder("Cron")
    pick("test (e2scrub_all, line 2)")
    box = win.do_action("disable")
    spin(80)
    t.ok(isinstance(box, dialogs.WarningBox) and "e2fsprogs" in box.text.text() and "dpkg" in box.text.text(),
         "cron.d: warning names the package and dpkg")
    t.ok(grab(box, "warning-cron-dark.png"), "picture: cron.d warning (dark)")
    box.press("yes")
    f = os.path.join(ENV["NFUA_TASKSCHED_ETC"], "cron.d", "e2scrub_all")
    t.ok(until(lambda: model.DISABLED_TAG.strip() in open(f).read()), "cron.d line disabled")
    t.ok(until(lambda: win.snap.get("cron:%s:2" % f) is not None and win.snap.get("cron:%s:2" % f).status == "Disabled"),
         "... and listed as Disabled")
    pick("true (crontab, line 3)")
    d = win.do_action("change")
    spin(80)
    t.ok(isinstance(d, dialogs.CronEdit) and d.schedule.text() == "*/5 * * * *", "Edit a cron line")
    d.schedule.setText("0 * * * *")
    t.eq(d.words.text(), "Every hour", "cron words follow the typing")
    t.ok(grab(d, "edit-cron-dark.png"), "picture: Edit cron line (dark)")
    d.accept()
    t.ok(until(lambda: fixture.state(ENV)["crontab"].splitlines()[2].startswith("0 * * * * ")), "crontab changed")
    log = open(model.log_path()).read()
    t.ok("\tRUN\t" in log and "\tDISABLE\t" in log and "\tCRON CHANGE\t" in log and "undo:" in log,
         "changes.log with undo hints")


def _save(st):
    import fcntl
    with open(ENV["NFUA_TASKSCHED_FAKE"] + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(ENV["NFUA_TASKSCHED_FAKE"] + ".t", "w") as fh:
            json.dump(st, fh)
        os.replace(ENV["NFUA_TASKSCHED_FAKE"] + ".t", ENV["NFUA_TASKSCHED_FAKE"])


def s_keys():
    folder("User timers")
    pick("sync-mail")
    win.tasks.setFocus()
    n = win.scans
    QTest.keyClick(win.tasks, Qt.Key.Key_F5)
    t.ok(until(lambda: win.scans > n), "F5 refreshes")
    QTest.keyClick(win.tasks, Qt.Key.Key_Down)
    t.ok(win.tasks.currentItem() is not None, "arrows move in the list")
    pick("sync-mail")
    QTest.keyClick(win.tasks, Qt.Key.Key_Return)
    t.ok(until(lambda: any(d.objectName() == "taskDialog" for d in win.dialogs)), "Enter opens Properties")
    dlg = [d for d in win.dialogs if d.objectName() == "taskDialog"][0]
    t.ok(dlg.windowTitle() == "sync-mail Properties (Local Computer)", "properties title", dlg.windowTitle())
    t.ok(not dlg.name.isEnabled() and dlg.findChild(type(dlg.name).__mro__[0], "name") is not None,
         "foreign task: read-only fields")
    t.ok("read-only" in dlg.findChild(type(win.status_sum), "readOnlyNote").text(), "the reason is shown")
    t.eq([dlg.tabs.tabText(i) for i in range(dlg.tabs.count())],
         ["General", "Triggers", "Actions", "Conditions", "Settings", "History"], "the classic tabs")
    ob = dlg.strip.buttons.get("open_file")
    t.ok(ob is not None and ob.isVisible() and ob.isEnabled(), "read-only Properties has Open unit file")
    t.ok("Open unit file" in dlg.findChild(type(win.status_sum), "readOnlyNote").text(), "the note names it")
    ob.click()
    t.ok(until(lambda: os.path.exists(OPENED)), "Open unit file runs the opener")
    t.eq(open(OPENED).read().strip(), os.path.join(model.unit_dir(), "sync-mail.timer"),
         "... with the .timer file")
    t.ok(grab(dlg, "properties-readonly-dark.png"), "picture: read-only properties")
    dlg.reject()
    spin(50)
    folder("System timers")
    pick("logrotate")
    d2 = win.do_action("properties")
    t.ok("open_file" in d2.strip.buttons, "system timer: Open unit file too (viewing only)")
    d2.reject()
    folder("")
    pick("Water the plants")
    d3 = win.do_action("properties")
    t.ok("open_file" not in d3.strip.buttons, "own task: edited in the dialog, no Open unit file")
    d3.reject()
    folder("Cron")
    win.tasks.setCurrentItem(win.tasks.topLevelItem(0))
    d4 = win.do_action("properties")
    t.ok("open_file" not in d4.strip.buttons, "cron: no unit file")
    d4.reject()
    folder("User timers")
    pick("sync-mail")
    win.tasks.setFocus()
    n = len(fixture.changing_calls(ENV))
    os.environ["NFUA_TASKSCHED_CONFIRM"] = "no"
    QTest.keyClick(win.tasks, Qt.Key.Key_Delete)
    spin(200)
    os.environ["NFUA_TASKSCHED_CONFIRM"] = "yes"
    t.eq(len(fixture.changing_calls(ENV)), n, "Del asks first; No keeps the task")
    t.ok(os.path.exists(os.path.join(model.unit_dir(), "sync-mail.timer")), "... its file stays")


def s_wizard():
    folder("")
    w = win.create_basic()
    spin(100)
    t.eq(w.windowTitle(), "Create Basic Task Wizard", "wizard title")
    t.ok(grab(w, "wizard-1-name-dark.png"), "picture: wizard page 1")
    w.strip.buttons["next"].click()
    t.eq((w.at, WARNINGS[-1:]), (0, ["Enter a name for the task."]), "Next without a name stays, with a message")
    w.name.setText("Clean downloads")
    w.desc.setPlainText("Empty the Downloads folder")
    w.next()
    t.eq(w.at, 1, "page 2: trigger")
    w.trig_radios["weekly"].setChecked(True)
    w.next()
    t.eq((w.at, w.head.text().strip()), (2, "Weekly"), "page 3: weekly")
    w.sched.time.setTime(w.sched.time.time().fromString("18:45", "HH:mm"))
    w.sched.days.boxes[0].setChecked(True)
    w.sched.days.boxes[4].setChecked(True)
    t.ok(grab(w, "wizard-3-weekly-dark.png"), "picture: wizard weekly page")
    w.next()
    w.next()
    t.eq(w.at, 4, "page 5: start a program")
    w.fields.program.setText("/usr/bin/find")
    w.fields.arguments.setText("%s/Downloads -mtime +30 -delete" % os.environ["HOME"])
    w.next()
    t.eq(w.at, 5, "summary page")
    t.ok("At 6:45 PM every Monday, Friday of every week" in w.summary.text(), "summary trigger", w.summary.text())
    t.ok(grab(w, "wizard-6-summary-dark.png"), "picture: wizard summary")
    w.back()
    t.eq(w.at, 4, "Back")
    w.next()
    n = len(fixture.calls(ENV))
    w.finish()
    t.ok(until(lambda: win.snap.get("user:nfua-task-clean-downloads.timer") is not None), "Finish creates the task")
    p = os.path.join(model.unit_dir(), "nfua-task-clean-downloads.timer")
    t.ok(units.is_own_file(p), "own unit file with the marker")
    sec = units.parse(open(p).read())["Timer"]
    t.eq(sec["OnCalendar"], ["Mon,Fri *-*-* 18:45:00"], "OnCalendar written")
    t.eq(calls_since(n)[:2], [["systemctl", "--user", "daemon-reload"],
                              ["systemctl", "--user", "enable", "--now", "nfua-task-clean-downloads.timer"]],
         "reload + enable --now")
    t.eq(win.tasks.currentItem().text(0), "Clean downloads", "the new task is selected")
    # boot trigger: the wizard skips the time page
    w = win.create_basic()
    w.name.setText("At start")
    w.next()
    w.trig_radios["boot"].setChecked(True)
    w.next()
    t.eq(w.at, 3, "start-up trigger skips the time page")
    w.reject()


def s_properties_own():
    folder("")
    pick("Water the plants")
    d = win.do_action("properties")
    spin(100)
    t.ok(d.editable and d.name.isEnabled(), "own task: Properties editable")
    t.eq(d.trig_list.topLevelItem(0).text(1), "At 7:15 AM every day", "trigger listed")
    t.ok(grab(d, "properties-general-dark.png"), "picture: properties (dark)")
    d.tabs.setCurrentIndex(1)
    t.ok(grab(d, "properties-triggers-dark.png"), "picture: properties triggers")
    td = dialogs.TriggerDialog(win.look, d, {"kind": "monthly", "time": "09:00", "monthdays": [1], "last_day": True})
    t.ok(grab(td, "trigger-monthly-dark.png"), "picture: new trigger (monthly)")
    d.triggers.append(td.trigger())
    td.reject()
    d.desc.setPlainText("Twice now")
    d.persistent.setChecked(False)
    n = len(fixture.calls(ENV))
    d.accept()
    t.ok(until(lambda: win.snap.get("user:nfua-task-water-the-plants.timer").description == "Twice now"),
         "OK writes the change")
    sec = units.parse(open(os.path.join(model.unit_dir(), "nfua-task-water-the-plants.timer")).read())["Timer"]
    t.eq(sec["OnCalendar"], ["*-*-* 07:15:00", "*-*-01 09:00:00", "*-*~01 09:00:00"], "triggers written")
    t.ok("Persistent" not in sec, "Persistent switched off")
    t.ok(["systemctl", "--user", "restart", "nfua-task-water-the-plants.timer"] in calls_since(n), "timer restarted")
    # Create Task (full dialog) with a pre-filled task, as `--create` without --dry-run opens it
    spec = units.spec_from_args({"name": "Health", "trigger": "daily", "time": "03:40", "program": "/bin/true"})
    c = win.create_task(spec)
    spin(100)
    t.eq((c.windowTitle(), c.name.text()), ("Create Task", "Health"), "Create Task pre-filled")
    c.tabs.setCurrentIndex(4)
    t.ok(grab(c, "create-task-settings-dark.png"), "picture: create task settings")
    before = (win.scan_seq, (win.snap, win.runs, win.summary))     # a read started before the create
    c.accept()
    t.ok(until(lambda: win.snap.get("user:nfua-task-health.timer") is not None), "Create Task OK creates")
    t.eq(win.current_task().id, "user:nfua-task-health.timer", "the created task is selected")
    # the answer of a read started before the create comes late: it must not bring back the old list
    # (it used to: the selection jumped to the first task and the Delete below hit Clean downloads)
    win._show(*before)
    spin(30)
    t.ok("Health" in rows() and win.current_task().id == "user:nfua-task-health.timer",
         "a late older read leaves the new task and the selection alone", (rows(), win.current_task().id))
    pick("Health")
    win.do_action("delete")
    t.ok(until(lambda: win.snap.get("user:nfua-task-health.timer") is None), "Delete of an own task")
    t.ok("Clean downloads" in rows(), "... and only that one")
    # the snapshot can drop the task before the delete job has moved the files: wait for them too
    t.ok(until(lambda: not os.path.exists(os.path.join(model.unit_dir(), "nfua-task-health.timer")), 10),
         "files moved away")
    gone = os.path.join(model.app_data(), "deleted")
    t.ok(until(lambda: os.path.isdir(gone) and os.listdir(gone), 10), "kept in deleted/")


def s_b2_dialogs():
    """Wave B2: Triggers > Edit..., the delay row on a schedule trigger, & in dynamic labels."""
    from PyQt6.QtWidgets import QLabel
    infos = []
    keep = dialogs.QMessageBox.information
    dialogs.QMessageBox.information = staticmethod(lambda _p, _t, text, *a, **k: infos.append(text))
    try:
        # a task not created here: its rows are unit file lines; Edit... used to do nothing at all
        folder("User timers")
        pick("sync-mail")
        d = win.do_action("properties")
        spin(80)
        d.tabs.setCurrentIndex(1)
        edit = d.findChild(QPushButton, "btn_trig_edit")
        d.trig_list.clearSelection()
        d.trig_list.setCurrentItem(None)
        spin(20)
        t.ok(not edit.isEnabled(), "Triggers: Edit... greyed with no row picked")
        d.trig_list.setCurrentItem(d.trig_list.topLevelItem(0))
        spin(20)
        t.ok(edit.isEnabled(), "Triggers: Edit... enabled on a picked row (read-only task too)")
        t.ok(not d.findChild(QPushButton, "btn_trig_del").isEnabled(), "... Delete stays greyed (read-only)")
        n = len(infos)
        edit.click()
        spin(30)
        raw = d.task.triggers[0][1]
        t.ok(len(infos) == n + 1 and raw in infos[-1], "Edit... on a unit file trigger shows its line", infos[-n:])
        d.reject()
        # own task: Edit... opens the trigger dialog of the picked row
        folder("")
        pick("Water the plants")
        d = win.do_action("properties")
        spin(80)
        opened = []
        keep_exec = dialogs.TriggerDialog.exec
        dialogs.TriggerDialog.exec = lambda self: opened.append(self.windowTitle()) or 0
        try:
            d.trig_list.setCurrentItem(d.trig_list.topLevelItem(0))
            spin(20)
            d.findChild(QPushButton, "btn_trig_edit").click()
        finally:
            dialogs.TriggerDialog.exec = keep_exec
        t.eq(opened, ["Edit Trigger"], "own task: Edit... opens Edit Trigger")
        d.reject()
    finally:
        dialogs.QMessageBox.information = keep
    # the delay row: greyed on a schedule trigger (systemd has no per-calendar delay), live for log on / startup
    td = dialogs.TriggerDialog(win.look, win, {"kind": "daily", "time": "03:00"})
    t.ok(not td.delay_on.isEnabled() and not td.delay.isEnabled(),
         "schedule trigger: the delay row is greyed (it was enabled and its value dropped)")
    t.ok("random delay" in td.note.text(), "... and the note names the timer-wide random delay", td.note.text())
    td.delay_on.setChecked(True)
    t.ok("delay" not in td.trigger(), "schedule trigger: no delay key")
    td.begin.setCurrentIndex(td.begin.findData("logon"))
    t.ok(td.delay_on.isEnabled() and td.delay.isEnabled(), "log on trigger: the delay row is live")
    t.eq(td.trigger().get("delay"), td.delay.currentData(), "log on trigger: the delay is kept")
    td.reject()
    ro = dialogs.TriggerDialog(win.look, win, {"kind": "boot", "delay": 60}, editable=False)
    t.ok(not ro.delay_on.isEnabled(), "read-only trigger: the delay row stays greyed")
    ro.reject()
    # & in dynamic plain labels is doubled (the access-key style would eat a single one)
    box = dialogs.WarningBox(win.look, win, "Run backup && sync?", "text")
    t.eq(box.head.text(), "Run backup &&&& sync?", "warning head: & doubled")
    box.reject()
    t.eq(looks.amp("a & b"), "a && b", "amp doubles &")


def s_b2_bus_and_splitter():
    t.eq(app._bus_escape("nfua-task-x.timer"), "nfua_2dtask_2dx_2etimer", "bus path: plain name")
    t.eq(app._bus_escape("0anacron.timer"), "_30anacron_2etimer", "bus path: a leading digit is escaped")
    t.eq(app._bus_escape("a0.timer"), "a0_2etimer", "bus path: a later digit stays")
    t.eq(app._bus_escape(""), "_", "bus path: empty name")
    t.eq(app._bus_escape("caf\u00e9.timer"), "caf_c3_a9_2etimer", "bus path: UTF-8 bytes escaped one by one")
    # the saved splitter comes back (it was saved and never applied)
    win.split.setSizes([310, 900, 260])
    win.vsplit.setSizes([400, 500])
    spin(30)
    want, wantv = win.split.sizes(), win.vsplit.sizes()
    win.save_state()
    st = json.load(open(app.state_path()))
    t.eq((st.get("splitter"), st.get("vsplit")), (want, wantv), "splitter sizes saved")
    win.split.setSizes([200, 1000, 200])
    win.vsplit.setSizes([100, 800])
    t.ok(app.restore_sizes(win.split, st["splitter"]) and app.restore_sizes(win.vsplit, st["vsplit"]),
         "saved sizes accepted")
    spin(30)
    t.eq((win.split.sizes(), win.vsplit.sizes()), (want, wantv), "splitter sizes restored")
    t.ok(not app.restore_sizes(win.split, [1, 2]) and not app.restore_sizes(win.split, ["a", 1, 2])
         and not app.restore_sizes(win.split, [0, 0, 0]), "a broken saved list keeps the defaults")
    w2 = app.TaskScheduler(win.look, win.cfg)        # a new window reads the state file at start
    w2.show()
    widgets.wait_painted(w2, 5.0)
    spin(100)
    near = lambda a, b: len(a) == len(b) and all(abs(x - y) <= 3 for x, y in zip(a, b))
    share = lambda a: a[0] / float(sum(a) or 1)      # the folder page is not on screen yet: its split keeps the share
    t.ok(near(w2.split.sizes(), want) and abs(share(w2.vsplit.sizes()) - share(wantv)) < 0.01,
         "a new window starts with the saved splitter", (w2.split.sizes(), w2.vsplit.sizes(), want, wantv))
    w2.hide()
    w2.deleteLater()


def s_light():
    win.set_theme("light")
    spin(200)
    t.eq(looks.MODE["now"], "light", "own switch: Light")
    t.eq(win.status()["theme"], "light", "status says light")
    c = looks.C
    t.ok(theme.contrast(c["text"], c["window"]) >= 4.5 and theme.contrast(c["tree_text"], c["tree"]) >= 4.5,
         "light: text contrasts with its background")
    folder("")
    win.nav.setCurrentItem(win.root_item)
    spin(100)
    t.ok(grab(win, "main-overview-light.png"), "picture: overview (light)")
    folder("User timers")
    pick("sync-mail")
    t.ok(grab(win, "main-folder-light.png"), "picture: folder (light)")
    img = win.grab().toImage()
    t.ok(img.pixelColor(img.width() // 2, img.height() - 20).lightness() > 128, "the window really is light")
    w = win.create_basic()
    w.name.setText("Light")
    w.next()
    t.ok(grab(w, "wizard-2-trigger-light.png"), "picture: wizard (light)")
    w.reject()
    folder("")
    pick("Water the plants")
    d = win.do_action("properties")
    t.ok(grab(d, "properties-general-light.png"), "picture: properties (light)")
    d.reject()
    folder("System timers")
    pick("fstrim")
    box = win.do_action("delete")
    t.ok(grab(box, "warning-system-light.png"), "picture: system warning (light)")
    box.press("no")
    d = win.do_action("change")
    t.ok(grab(d, "edit-timer-light.png"), "picture: Edit timer (light)")
    d.reject()
    folder("Cron")
    pick("test (e2scrub_all, line 2)")
    box = win.do_action("enable")
    t.ok(grab(box, "warning-cron-light.png"), "picture: cron.d warning (light)")
    box.press("no")
    pick("echo (crontab, line 4)")
    d = win.do_action("change")
    t.ok(grab(d, "edit-cron-light.png"), "picture: Edit cron line (light)")
    d.reject()
    win.set_theme("dark")
    spin(100)
    t.eq(looks.MODE["now"], "dark", "own switch: Dark")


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


def s_watch():
    n, e = win.scans, win.events
    p = os.path.join(model.unit_dir(), "new-thing.timer")
    with open(p, "w") as f:
        f.write(fixture.timer_text("New thing", OnCalendar="*-*-* 05:00:00"))
    with open(p[:-6] + ".service", "w") as f:
        f.write(fixture.service_text("New thing", "/bin/true"))
    t.ok(until(lambda: win.snap.get("user:new-thing.timer") is not None, 5), "a new unit file shows up by itself")
    t.ok(win.events > e and win.scans > n, "found through the file watch (no polling)")
    t.ok(win.wake.isSingleShot() and win.debounce.isSingleShot(), "the only timers are single shots (next run, quiet time)")


def s_about():
    ab = win.about()
    spin(50)
    txt = " ".join(w.text() for w in ab.findChildren(app.QLabel))
    t.ok(ab.isVisible() and ab.objectName() == "nfuaAboutDialog", "About is shown")
    t.ok("F5" in txt and "Delete" in txt and units.PREFIX in txt, "About shows shortcuts and timer prefix", txt)
    ab.accept()


def s_wm():
    wmcheck.maximize_restore(t, win, tracker=win.track)
    wmcheck.raise_from_behind(t, win)


def s_safety():
    t.ok(all(c[0] in ("systemctl", "journalctl", "crontab", "systemd-run", "dpkg-query") for c in fixture.calls(ENV)),
         "only the stand-ins ran")
    sr = [c for c in fixture.calls(ENV) if c[0] == "systemd-run"]
    t.ok(sr and all("--wait" in c and "/bin/sh" in c for c in sr), "systemd-run only for the root helper")


for fn in (s_icons, s_start, s_folder, s_actions, s_keys, s_wizard, s_properties_own, s_b2_dialogs,
           s_b2_bus_and_splitter, s_light, s_follow_file, s_watch, s_about,
           s_wm, s_safety):
    t.section(fn, "section %s ran to the end" % fn.__name__[2:])
from nfua_common.testing import qt_exit   # noqa: E402
qt_exit(t)                         # windows closed while the app stands; no Qt teardown by the interpreter
