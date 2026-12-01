"""The window on a private hidden screen (run through nfua_hidden), at scale 2, in a fenced fake
world: Back up now, the Game Mode question, What to back up + estimate, the schedule, restore
files (keep both) with preview, restore settings (with the copy of the replaced files), delete a
version, the Claude-session gate. Screenshots in shots/<page>-<dark|light>.png.

    gui_test.py dark|light
Never touches :0, the real home, a real drive or the real systemd folder."""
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

from nfua_backup import wire   # noqa: E402,F401
from nfua_common import scale, testing   # noqa: E402
import sandbox   # noqa: E402
import spin_check   # noqa: E402

testing.require_harness()
before = sandbox.fingerprint()
w = sandbox.World()
w.apply(NFUA_SHELL_THEME=PASS)
import tempfile   # noqa: E402
tempfile.tempdir = None
scale.qt_scaling_off("nfua-backup")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_backup import engine, runner, settings   # noqa: E402
from nfua_backup.ui import app as appmod   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


def shot(name):
    spin(300)
    p = os.path.join(SHOTS, "%s-%s.png" % (name, PASS))
    hidden.shot(p, int(win.winId()))
    return p


def spin_boxes(*boxes):
    """The up / down buttons of number and time boxes (spin_check), before / after pictures."""
    from nfua_backup.ui import look
    for tag, box, label in boxes:
        spin_check.check(t, box, win, look.table(PASS), 2.0, app.setStyleSheet, win.lk.qss(spin=False),
                         win.lk.qss(), SHOTS, "%s-%s" % (tag, PASS), spin, label)


class Answers:
    """Clicks every message box that comes up: Yes / No by `self.yes`, else OK; keeps the texts."""

    def __init__(self):
        self.yes, self.seen = True, []
        self.kind, self.pw, self.pw_shot = "encrypted", "correct horse battery staple", True
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)

    def tick(self):
        m = QApplication.activeModalWidget()
        if isinstance(m, appmod.TypeDialog) and m.isVisible():
            self.seen.append("type dialog")
            (m.r_enc if self.kind == "encrypted" else m.r_plain).setChecked(True)
            m.done_ok()
            return
        if isinstance(m, appmod.PasswordDialog) and m.isVisible():
            self.seen.append("password dialog new=%s" % m.new)
            if self.pw_shot:
                self.pw_shot = False
                spin(300)
                hidden.shot(os.path.join(SHOTS, "password-%s.png" % PASS), int(m.winId()))
            m.e1.setText(self.pw)
            m.e2.setText(self.pw)
            m.check()
            return
        if isinstance(m, QMessageBox) and m.isVisible():
            self.seen.append(m.text())
            b = m.button(QMessageBox.StandardButton.Yes if self.yes else QMessageBox.StandardButton.No) or \
                m.button(QMessageBox.StandardButton.Ok)
            if b:
                b.click()

    def last(self):
        return self.seen[-1] if self.seen else ""


snap_dir = os.path.join(w.usb, "NFUA Backup", "jdoe-testpc")
try:
    runner.set_target(w.usb)
    app, win = appmod.build(scale_factor=2)
    ans = Answers()
    win.show()
    t.ok(until(lambda: win.painted, 8), "the window paints")
    t.eq(win.status()["theme"], PASS, "the look follows the apps mode")
    t.ok("STICK" in win.home_vals["location"].text(), "the drive is shown by its label")
    t.eq(win.home_vals["last"].text(), "Never", "no backup yet")
    t.eq(win.home_vals["next"].text(), "Not scheduled", "the schedule is off")
    t.ok(win.now_btn.isEnabled(), "Back up now is ready")
    shot("home-empty")

    # ---------------------------------------------------------------- back up now
    win.backup_now()
    t.ok(until(lambda: win.prog_row.isVisible(), 5), "the progress row shows while it runs")
    t.ok(until(lambda: win.proc is None and not runner.running_pid(), 60), "the backup ends")
    t.ok(runner.read_state().get("last", {}).get("done"), "and is done: %s" % runner.read_state().get("last", {}).get("why"))
    t.ok(win.home_vals["last"].text() not in ("Never", ""), "Last backup is filled: %s" % win.home_vals["last"].text())
    t.ok(not win.prog_row.isVisible(), "the progress row hides again")
    shot("home")

    # ---------------------------------------------------------------- Game Mode question
    os.environ["NFUA_BACKUP_GAMEMODE"] = "on"
    ans.yes = False
    n = len(ans.seen)
    time.sleep(1.1)
    win.backup_now()
    t.ok(until(lambda: win.proc is None and len(ans.seen) > n, 30), "Game Mode on: the window asks")
    t.ok("Game Mode" in ans.last() and "anyway" in ans.last(), "the question names it: %r" % ans.last()[:80])
    t.ok("Game Mode" in win.status_label.text(), "No: the reason stays on the page")
    t.eq(len(engine.snapshots(snap_dir)), 1, "and nothing was backed up")
    ans.yes = True
    win.backup_now()
    t.ok(until(lambda: win.proc is None and len(engine.snapshots(snap_dir)) == 2, 60), "Yes: backed up anyway")
    os.environ["NFUA_BACKUP_GAMEMODE"] = "off"

    # ---------------------------------------------------------------- what to back up
    win.go("what")
    spin(200)
    win.chk_files["Music"].setChecked(False)
    t.ok("Music" not in settings.load()["my_files"], "unticking Music is saved at once")
    win.ex_edit.setText("*.iso")
    win.add_exclude()
    t.eq(settings.load()["excludes"], ["*.iso"], "an exclude pattern is added")
    win.estimate()
    t.ok(until(lambda: "files" in win.est_label.text(), 30), "the estimate: %s" % win.est_label.text())
    shot("what")
    win.chk_all.setChecked(True)
    t.ok(settings.load()["everything"] and not win.chk_files["Documents"].isEnabled(),
         "Everything greys the single folders")
    win.chk_all.setChecked(False)

    # ---------------------------------------------------------------- schedule
    win.go("schedule")
    spin(200)
    win.sched_radio["daily"].setChecked(True)
    t.ok("not saved yet" in win.sched_next.text(), "a change is marked as not saved")
    win.save_schedule()
    conf = os.path.join(w.home, ".config", "systemd", "user", "nfua-backup.timer.d", "schedule.conf")
    svc_user = os.path.join(w.home, ".config", "systemd", "user", "nfua-backup.service")
    tmr_user = os.path.join(w.home, ".config", "systemd", "user", "nfua-backup.timer")
    t.ok(os.path.isfile(conf) and not os.path.exists(svc_user) and not os.path.exists(tmr_user) and
         "enable --now nfua-backup.timer" in w.calls(), "Save: the timer drop-in is made and switched on")
    t.ok(win.home_vals["next"].text() != "Not scheduled", "the next backup time shows")
    shot("schedule")
    spin_boxes(("schedule-time", win.sched_time, "schedule time box"), ("schedule-wait", win.sched_wait, "wait box"))
    win.sched_radio["off"].setChecked(True)
    win.save_schedule()
    t.ok(not os.path.exists(conf), "Off: the timer drop-in is removed")

    # ---------------------------------------------------------------- restore files
    rpt = os.path.join(w.home, "Documents", "report.txt")
    sandbox.write(rpt, "changed after the backup\n")
    win.go("restore")
    t.ok(until(lambda: win.ver_list.count() == 2, 5), "both versions are listed")
    win.ver_list.setCurrentRow(1)
    t.ok(until(lambda: win.tree_ready and win.current_version()["name"] == engine.snapshots(snap_dir)[1]["name"], 10),
         "the older version is opened")
    t.ok(until(lambda: win.select_rel("home/Documents/report.txt"), 5), "a file is picked in the tree")
    t.ok(until(lambda: "quarterly numbers" in win.prev.toPlainText(), 3), "its preview shows the old text")
    t.ok("Goes back to" in win.prev.toPlainText(), "and where it goes back to")
    shot("restore")
    n = len(ans.seen)
    win.restore_files(False)
    t.ok(until(lambda: not win.busy_restore and "Restored" in win.rest_status.text(), 20), "restore runs: %s" % win.rest_status.text())
    t.ok(any("kept beside" in x for x in ans.seen[n:]), "the confirmation counts what happens")
    with open(rpt) as f:
        t.eq(f.read(), "changed after the backup\n", "keep both: the current file is untouched")
    both = [x for x in os.listdir(os.path.join(w.home, "Documents")) if x.startswith("report (restored")]
    t.eq(len(both), 1, "the old one is beside it")

    # ---------------------------------------------------------------- restore settings
    cfgf = os.path.join(w.home, ".config", "nfua", "taskbar", "settings.json")
    sandbox.write(cfgf, '{"size": 99}\n')
    n = len(ans.seen)
    win.restore_settings(win.current_version())
    t.ok(until(lambda: not win.busy_restore and "Restored" in win.rest_status.text() and len(ans.seen) > n + 1, 20),
         "restore settings runs")
    t.ok(any("Close your other programs" in x for x in ans.seen[n:]), "the warning says to close programs first")
    with open(cfgf) as f:
        t.eq(f.read(), '{"size": 40}\n', "the setting is back")
    kept = [os.path.join(r, f) for r, _d, fs in os.walk(os.path.join(w.home, ".local", "state", "nfua", "backup"))
            for f in fs if f == "settings.json" and "settings-before-restore" in r]
    t.eq(len(kept), 1, "the replaced settings file is kept as a copy")

    # ---------------------------------------------------------------- versions
    win.go("versions")
    t.ok(until(lambda: win.ver_table.rowCount() == 2, 5), "the versions table")
    shot("versions")
    spin_boxes(("keep-last", win.keep["keep_last"], "keep newest box"))
    win.ver_table.selectRow(1)
    win.delete_version()
    t.ok(until(lambda: win.ver_table.rowCount() == 1, 5), "a version is deleted after the question")
    t.eq(len(engine.snapshots(snap_dir)), 1, "on the drive too")
    win.keep["keep_last"].setValue(3)
    t.eq(settings.load()["keep_last"], 3, "a keep rule is saved at once")

    # ---------------------------------------------------------------- drive away
    w.mount(usb=False)
    win.go("home")
    win.refresh_all()
    t.ok("not connected" in win.status_label.text(), "the drive away is said on the page: %s" % win.status_label.text())
    shot("home-drive-away")
    n = len(ans.seen)
    t0 = time.monotonic()
    win.restore_settings(None)             # G14: waited 60 s for versions that were read at once
    t.ok(time.monotonic() - t0 < 5 and len(ans.seen) > n and "not connected" in ans.seen[-1],
         "Restore settings with the drive away answers at once (%.1f s): %r"
         % (time.monotonic() - t0, ans.seen[n:]))
    w.mount(usb=True)
    win.refresh_all()

    # ---------------------------------------------------------------- encrypted
    n = len(ans.seen)
    win.go("home")
    win.change_type()
    t.ok("type dialog" in ans.seen[n:] and "password dialog new=True" in ans.seen[n:], "Change type: type, then a new password")
    t.eq(settings.load()["kind"], "encrypted", "the type is encrypted now")
    t.ok("Encrypted" in win.home_vals["kind"].text(), "the page says so")
    with open(w.secrets) as f:
        t.eq(list(__import__("json").load(f).values()), [ans.pw], "the password is in the (stand-in) keyring")
    time.sleep(1.1)
    win.backup_now()
    t.ok(until(lambda: win.proc is None and not runner.running_pid(), 120), "an encrypted backup runs")
    t.ok(runner.read_state().get("last", {}).get("kind") == "encrypted" and runner.read_state()["last"].get("done"),
         "and is done: %s" % runner.read_state().get("last", {}).get("why"))
    shot("home-encrypted")
    with open(w.secrets, "w") as f:
        f.write("{}")
    n = len(ans.seen)
    time.sleep(1.1)
    win.backup_now()
    t.ok(until(lambda: win.proc is None and not runner.running_pid() and len(ans.seen) > n, 120), "keyring empty: ...")
    t.ok("password dialog new=False" in ans.seen[n:], "the window asks for the password of the backup on the drive")
    t.ok(until(lambda: win.proc is None and not runner.running_pid(), 120) and
         runner.read_state().get("last", {}).get("done"), "then the backup runs")
    with open(w.secrets, "w") as f:           # G14: the password typed again through Change type
        f.write("{}")
    n = len(ans.seen)
    win.change_type()
    t.ok("type dialog" in ans.seen[n:] and "password dialog new=False" in ans.seen[n:],
         "Encrypted already, keyring empty: Change type asks the password again: %r" % ans.seen[n:])
    with open(w.secrets) as f:
        t.eq(list(__import__("json").load(f).values()), [ans.pw], "and keeps it in the (stand-in) keyring")
    t.eq(settings.load()["kind"], "encrypted", "the type stays encrypted")
    win.go("restore")
    t.ok(until(lambda: win.ver_list.count() == 2 and win.tree_ready, 30), "two encrypted versions listed")
    t.ok(until(lambda: win.select_rel("home/Documents/report.txt"), 10), "a file is picked in the encrypted tree")
    t.ok(until(lambda: "changed after the backup" in win.prev.toPlainText(), 10), "its preview is read through restic")
    shot("restore-encrypted")
    sandbox.write(rpt, "changed again\n")
    win.restore_files(False)
    t.ok(until(lambda: not win.busy_restore and "Restored" in win.rest_status.text(), 60), "encrypted restore: %s" % win.rest_status.text())
    both = [x for x in os.listdir(os.path.join(w.home, "Documents")) if x.startswith("report (restored")]
    t.eq(len(both), 2, "keep both again (a second copy beside it)")
    win.go("versions")
    t.ok(until(lambda: win.ver_table.rowCount() == 2, 30), "the versions table shows the encrypted versions")
    win.ver_table.selectRow(1)
    win.delete_version()
    t.ok(until(lambda: win.ver_table.rowCount() == 1 and not win.busy_restore, 60), "an encrypted version is deleted")
    ans.kind = "folders"
    win.change_type()
    t.eq(settings.load()["kind"], "folders", "back to plain folders")

    # ---------------------------------------------------------------- no drive chosen
    runner.set_target("")
    win.refresh_all()
    n = len(ans.seen)
    t0 = time.monotonic()
    win.restore_settings(None)             # G14: was a 60 s hang
    t.ok(time.monotonic() - t0 < 5 and any("No backup location" in x for x in ans.seen[n:]),
         "Restore settings with no drive set answers at once (%.1f s): %r" % (time.monotonic() - t0, ans.seen[n:]))
    t0 = time.monotonic()
    win.restore_settings(None)             # again, now on the Restore page itself
    t.ok(time.monotonic() - t0 < 5, "and again from the Restore page (%.1f s)" % (time.monotonic() - t0))
    runner.set_target(w.usb)
    win.refresh_all()

    # ---------------------------------------------------------------- About dialog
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
    win.about()
    spin(50)
    t.ok(len(about_seen) == 1, "Help > About opens shared AboutDialog", about_seen)
    if about_seen:
        t.eq(about_seen[0][0], "Backup and Restore", "AboutDialog title")
        t.eq([k for k, _d in about_seen[0][3]], ["Ctrl+B", "F5"],
             "AboutDialog lists verified Backup shortcuts")

    # ---------------------------------------------------------------- gate
    os.environ["CLAUDECODE"] = "1"
    g = appmod.Main(win.lk)
    t.ok(g.gate_text and not g.now_btn.isEnabled() and not g.rest_btn.isEnabled() and not g.del_btn.isEnabled(),
         "from a Claude session every change is greyed")
    g.backup_now()
    t.ok(g.proc is None, "and Back up now does nothing")
    saved = settings.load()                # G14: the read-only gate in save_keys()
    n = len(ans.seen)
    g.keep["keep_last"].setValue(saved["keep_last"] + 4)
    g.chk_files["Pictures"].setChecked("Pictures" not in saved["my_files"])
    g.ex_edit.setText("*.tmpx")
    g.add_exclude()
    g.set_theme("dark" if saved.get("theme") != "dark" else "light")
    t.eq(settings.load(), saved, "from a Claude session no setting is written (keep rule, folder, exclude, theme)")
    t.ok(g.keep["keep_last"].value() == saved["keep_last"]
         and g.chk_files["Pictures"].isChecked() == ("Pictures" in saved["my_files"]),
         "and the boxes are put back")
    t.ok(any(appmod.safety.GATE_TEXT == x for x in ans.seen[n:]), "with the reason")
    g.hide()
    g.deleteLater()
    del os.environ["CLAUDECODE"]
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[marker] = "1"
        try:
            g2 = appmod.Main(win.lk)
            t.ok(g2.gate_text and not g2.now_btn.isEnabled(), "agent session (%s) greys actions" % marker)
            g2.hide()
            g2.deleteLater()
        finally:
            os.environ.pop(marker, None)
    t.eq([m for m in ans.seen if "Traceback" in m], [], "no error box")
finally:
    try:
        w.close()
    except Exception:
        pass
    t.eq(sandbox.fingerprint(), before, "the real settings / state / timer files are unchanged")
testing.qt_exit(t)
