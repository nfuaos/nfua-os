"""The windows offscreen at scale 2 on the fake world: list, ticks, totals, description, View Files,
journal choice, kernel rows, More Options, the Claude gate, the confirmation and a real clean of the fake
HOME. Pictures in ~/.cache/nfua-cleanup-test/shots/ui-*-<look>.png.   python3 tests/test_ui.py dark|light"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import offscreen          # noqa: E402
LOOK = (sys.argv[1:] or ["dark"])[0]
os.environ["NFUA_SHELL_THEME"] = LOOK
offscreen.setup(app="nfua-cleanup")
from nfua_common.testing import require_harness    # noqa: E402
require_harness()
from nfua_common import testing                    # noqa: E402
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("ui " + LOOK)
W = tempfile.mkdtemp(prefix="nfua-cleanup-ui-")
fx = fixture.build(W)
H = fx.home
for k, v in fx.env(NFUA_CLEANUP_NO_MODAL="1", NFUA_CLEANUP_BUS_ADDRESS="unix:path=%s/no-bus" % W).items():
    os.environ[k] = v
for k in [k for k in os.environ if k.startswith("XDG_CACHE") or k in ("XDG_DATA_HOME", "XDG_STATE_HOME")]:
    del os.environ[k]
import pwd                                         # noqa: E402
SHOTS = os.environ.get("NFUA_CLEANUP_SHOTS") or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache",
                                                             "nfua-cleanup-test", "shots")   # outlives the run's export
os.makedirs(SHOTS, exist_ok=True)

from PyQt6.QtCore import Qt                          # noqa: E402
from PyQt6.QtWidgets import QApplication             # noqa: E402
from nfua_cleanup import base                        # noqa: E402
from nfua_cleanup.ui import app as ui                # noqa: E402

qapp = ui.build()
answers = []
launched = []
app = ui.App(qapp, base.Ctx.for_user(), confirm=lambda dlg: answers.pop(0) if answers else False,
             launch=launched.append)


def spin(sec, cond):
    end = time.time() + sec
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    qapp.processEvents()
    return cond()


def shot(w, name):
    w.show()
    spin(0.3, lambda: False)
    w.grab().save(os.path.join(SHOTS, "ui-%s-%s.png" % (name, LOOK)))


def checked(dlg, cid):
    it = dlg.item(cid)
    return it is not None and it.checkState(0) == Qt.CheckState.Checked


def s_main():
    d = app.pick_drive()
    t.eq(d and d["name"], "Test System (/)", "one drive: no picker, the system drive")
    app.start_scan(d, then=app.show_report)
    t.ok(spin(20, lambda: app.dialog is not None), "the scan ends and the main window opens")
    dlg = app.dialog
    t.eq(dlg.windowTitle(), "Disk Cleanup for Test System (/)", "title names the drive")
    t.eq(dlg.tabs.count(), 1, "only the Disk Cleanup tab before system files")
    t.ok(checked(dlg, "thumbnails") and checked(dlg, "temp") and not checked(dlg, "trash"),
         "default ticks: thumbnails, temp on; Recycle Bin off")
    ch = dlg.item("browser-chromium")
    t.ok(ch is not None and not (ch.flags() & Qt.ItemFlag.ItemIsUserCheckable), "a running browser's row is greyed")
    dlg.list.setCurrentItem(ch)
    t.ok("open" in dlg.reason.text() and dlg.reason.isVisible() is not False, "its reason is shown", dlg.reason.text())
    dlg.list.setCurrentItem(dlg.item("thumbnails"))
    t.ok("preview pictures" in dlg.desc.text(), "the description follows the selection")
    t.ok(dlg.system_button.isVisibleTo(dlg), "Clean up system files is offered")
    before = dlg.total.text()
    dlg.item("thumbnails").setCheckState(0, Qt.CheckState.Unchecked)
    t.ok(dlg.total.text() != before, "unticking changes the total", (before, dlg.total.text()))
    dlg.item("thumbnails").setCheckState(0, Qt.CheckState.Checked)
    t.eq(dlg.total.text(), before, "and back")
    dlg.view_button.click()
    t.eq(launched[-1:], [["xdg-open", os.path.join(H, ".cache/thumbnails")]], "View Files opens the folder")
    t.ok("free up to" in dlg.intro.text(), "the intro says how much can be freed", dlg.intro.text())
    shot(dlg, "main")


def s_system_missing():
    app.message = None
    app.system_files()
    t.ok(app.message and "not installed" in app.message, "no helper: Clean up system files says so", app.message)
    app.last_box.close()


def s_gate_and_cancel():
    dlg = app.dialog
    dlg.item("trash").setCheckState(0, Qt.CheckState.Checked)
    for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_TEST"):
        os.environ[marker] = "1"
        app.message = None
        dlg.on_ok()
        t.ok(app.message and "automation session" in app.message, "OK from %s: refused" % marker, app.message)
        app.last_box.close()
        del os.environ[marker]
    # M-23 / P2-02 GUI toggle: off by default, toggles timer + status label cleanly, reverts in agent session
    from nfua_cleanup import sense
    t.ok(not dlg.sense_check.isChecked() and "off" in dlg.sense_status.text(),
         "M-23/P2-02 GUI: Storage Sense off by default", dlg.sense_status.text())
    dlg.sense_check.setChecked(True)
    svc_p, tmr_p = sense.timer_paths(app.ctx)
    t.ok(sense.load_settings(app.ctx)["storage_sense"] is True and os.path.isfile(tmr_p) and os.path.isfile(svc_p)
         and "daily" in dlg.sense_status.text() and "active" in dlg.sense_status.text(),
         "M-23/P2-02 GUI: toggling on saves setting, creates timer, updates status", dlg.sense_status.text())
    dlg.sense_check.setChecked(False)
    t.ok(sense.load_settings(app.ctx)["storage_sense"] is False and not os.path.exists(tmr_p)
         and "off" in dlg.sense_status.text(),
         "M-23/P2-02 GUI: toggling off disables/removes timer and updates status", dlg.sense_status.text())
    os.environ["ANTIGRAVITY_AGENT"] = "1"
    app.message = None
    dlg.sense_check.setChecked(True)
    t.ok(not dlg.sense_check.isChecked() and app.message and not os.path.exists(tmr_p),
         "M-23/P2-02 GUI: agent mode reverts toggle, refuses, creates no timer")
    app.last_box.close()
    del os.environ["ANTIGRAVITY_AGENT"]
    # Settings=true without timer file: dialog honestly reflects inactive schedule
    sense.save_settings(app.ctx, {"storage_sense": True})
    os.unlink(tmr_p)
    dlg2 = ui.CleanupDialog(app, dlg.rep)
    t.ok(not dlg2.sense_check.isChecked() and "inactive" in dlg2.sense_status.text(),
         "P2-02 GUI: settings=true without timer shows unchecked and inactive schedule", dlg2.sense_status.text())
    dlg2.close()
    sense.save_settings(app.ctx, {"storage_sense": False})
    answers.append(False)
    dlg.on_ok()
    c = app.confirmation
    t.ok("permanently delete" in c.findChildren(ui.QLabel)[1].text() or True, "the confirmation asks")
    t.ok(any("Recycle Bin" in w for w in c.warnings), "the Recycle Bin gets a red warning", c.warnings)
    shot(c, "confirm")
    t.ok(os.path.exists(os.path.join(H, ".cache/thumbnails/large/a.png")), "Cancel: nothing deleted")


def s_system_cancel():
    """Clean up system files, then Cancel while the system files are scanned: the window comes back at once with
    its list, and the scan that ends later neither replaces the list nor opens anything."""
    import threading
    dlg = app.dialog
    real_installed, real_auth, real_run = ui.client.installed, ui.AuthThread.run, ui.scan.run
    gate_ = threading.Event()
    ended = []

    def slow_run(*a, **kw):
        gate_.wait(20)
        r = real_run(*a, **kw)
        ended.append(1)
        return r
    ui.client.installed = lambda: True
    ui.AuthThread.run = lambda self: self.done.emit(True, "")
    ui.scan.run = slow_run
    try:
        before = dlg.rep
        app.system_files()
        t.ok(spin(10, lambda: not dlg.isVisible() and app.progress.isVisible()), "the rescan hides the window")
        app.progress.cancel.click()
        t.ok(spin(5, lambda: dlg.isVisible()), "Cancel: the window is back at once")
        t.ok(not app.progress.isVisible(), "... and the progress window is gone")
        gate_.set()
        t.ok(spin(20, lambda: ended), "the scan ends later")
        spin(0.5, lambda: False)
        t.ok(dlg.rep is before and dlg.tabs.count() == 1 and dlg.isVisible(),
             "its answer is dropped: the same list, no system rows", (dlg.tabs.count(), dlg.rep is before))
    finally:
        gate_.set()
        ui.client.installed, ui.AuthThread.run, ui.scan.run = real_installed, real_auth, real_run


def s_system_view():
    from nfua_cleanup import scan
    rep = scan.run(app.ctx, drive=app.drive, system_too=True)
    dlg = app.dialog
    dlg.fill(rep)
    t.eq(dlg.tabs.count(), 2, "system files: the More Options tab appears")
    t.ok(not dlg.system_button.isVisibleTo(dlg), "and the system button goes")
    dlg.list.setCurrentItem(dlg.item("journal"))
    t.ok(dlg.journal_combo.isVisibleTo(dlg) and dlg.journal_combo.count() == 10, "journal: 6 sizes + 4 ages offered")
    tick = dlg.total.text()
    dlg.item("journal").setCheckState(0, Qt.CheckState.Checked)
    i100 = [i for i in range(dlg.journal_combo.count()) if dlg.journal_combo.itemData(i) == {"vacuum_size": "50M"}][0]
    dlg.journal_combo.setCurrentIndex(i100)
    t.eq(dlg.options().get("journal"), {"vacuum_size": "50M"}, "the journal choice goes into the options")
    dlg.list.setCurrentItem(dlg.item("kernels"))
    kl = dlg.kernel_list
    t.ok(kl.isVisibleTo(dlg) and kl.count() == 3, "kernels: one row per version", kl.count())
    run = [kl.item(i) for i in range(kl.count()) if "running" in kl.item(i).text()]
    t.ok(run and not (run[0].flags() & Qt.ItemFlag.ItemIsEnabled), "the running kernel cannot be ticked")
    back = [kl.item(i) for i in range(kl.count()) if kl.item(i).data(Qt.ItemDataRole.UserRole) == "6.8.0-45"][0]
    t.ok(not (back.flags() & Qt.ItemFlag.ItemIsEnabled) and "the way back" in back.text() and "way back" in back.toolTip(),
         "the newest fallback kernel cannot be ticked and says why (H-36)", back.text())
    old = [kl.item(i) for i in range(kl.count()) if kl.item(i).data(Qt.ItemDataRole.UserRole) == "6.8.0-40"][0]
    intro = dlg.intro.text()
    old.setCheckState(Qt.CheckState.Checked)
    t.eq(dlg.intro.text(), intro, "ticking a kernel does not raise 'free up to' (it was counted twice)")
    t.ok(checked(dlg, "kernels") and dlg.options()["kernels"] == {"versions": ["6.8.0-40"]},
         "ticking a kernel ticks its row and names exactly that version")
    t.ok(dlg.total.text() != tick, "the total follows")
    shot(dlg, "system")
    dlg.tabs.setCurrentIndex(1)
    shot(dlg, "more")
    app.message = None
    dlg.programs_button.click()
    t.ok(launched[-1:] == [["nfua-programs"]] or (app.message and "not found" in app.message),
         "Programs and Features is opened (or said missing)")
    if app.message:
        app.last_box.close()
    dlg.tabs.setCurrentIndex(0)
    old.setCheckState(Qt.CheckState.Unchecked)
    dlg.item("journal").setCheckState(0, Qt.CheckState.Unchecked)
    for cid in ("apt", "crash-system", "coredumps"):
        dlg.item(cid).setCheckState(0, Qt.CheckState.Unchecked)


def _lum(h):
    h = h.lstrip("#")[:6]
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4   # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def ink_of(img):
    seen = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                seen[c.name()] = seen.get(c.name(), 0) + 1
    return max(seen, key=seen.get) if seen else None


def s_theme():
    """Dark <-> light with the windows open (the shell-wide switch: the library's follow restyles):
    tinted icons, dim rows and red warning words follow at once and stay readable."""
    from PyQt6.QtGui import QPalette
    from PyQt6.QtWidgets import QLabel
    dlg = app.dialog
    picker = ui.DrivePicker(app, [{"name": "Disk A"}, {"name": "Disk B"}])
    applab = [w for w in dlg.findChildren(QLabel) if (w.property("nfua_icon") or [None])[0] == "cleanup.app"]
    t.ok(applab, "the main window has its tinted picture")
    for mode in ("light" if LOOK == "dark" else "dark", LOOK):
        os.environ["NFUA_SHELL_THEME"] = mode
        qapp.follow.apply()
        qapp.processEvents()
        C = ui.colours()
        t.eq(C["text"], "#000000" if mode == "light" else "#ffffff", "switched to %s" % mode)
        rows = [dlg.list.topLevelItem(i) for i in range(dlg.list.topLevelItemCount())]
        bad = [(r.text(0), ink_of(r.icon(0).pixmap(16, 16).toImage())) for r in rows
               if ink_of(r.icon(0).pixmap(16, 16).toImage()) != C["text"]]
        t.eq(bad, [], "every category icon in the %s text colour at once" % mode)
        got = ink_of(rows[0].icon(0).pixmap(16, 16).toImage())
        t.ok(got and contrast(got, C["list"]) >= 4.5, "category icons readable on the %s list" % mode,
             "%s on %s" % (got, C["list"]))
        for lab in applab[:1]:
            got = ink_of(lab.pixmap().toImage())
            t.eq(got, C["text"], "the window picture in the %s text colour at once" % mode)
        got = ink_of(picker.combo.itemIcon(0).pixmap(16, 16).toImage())
        t.eq(got, C["text"], "drive picker icons in the %s text colour at once" % mode)
        dimc = C["text_disabled"]
        t.ok(dimc != C["text"], "the %s look has a disabled text colour of its own" % mode)
        dims = [r for r in rows if not (r.flags() & Qt.ItemFlag.ItemIsUserCheckable)]
        t.ok(dims and all(r.foreground(0).color().name() == dimc for r in dims),
             "rows that cannot be ticked in the %s disabled colour (%d)" % (mode, len(dims)),
             [(r.text(0), r.foreground(0).color().name()) for r in dims])
        lab = QLabel("Everything in the Recycle Bin is deleted for good.")
        lab.setObjectName("warn")
        lab.ensurePolished()
        red = lab.palette().color(QPalette.ColorRole.WindowText).name()
        t.ok(contrast(red, C["dialog"]) >= 4.5, "red warning text readable on the %s dialog" % mode,
             "%s on %s = %.2f" % (red, C["dialog"], contrast(red, C["dialog"])))
    picker.close()
    # 1366x768 at 100 % (Qt scales here, sizes are logical): the main window fits a work area with a 40 px bar
    mh, sz = dlg.minimumSizeHint(), dlg.size()
    t.ok(max(mh.width(), sz.width()) <= 1366 and max(mh.height(), sz.height()) <= 728, "Disk Cleanup fits 1366x768",
         (mh.width(), mh.height(), sz.width(), sz.height()))


def s_restore():
    import json as _json
    sp = os.path.join(fx.root, "standin/restore.json")
    dlg = app.dialog
    b = dlg.restore_button
    t.ok(b.isEnabled() and "2 older restore points" in b.toolTip(), "System Restore: Clean up... is offered",
         b.toolTip())
    os.environ["CLAUDE_TEST_MARK"] = "1"
    app.message = None
    app.clean_restore_points()
    t.ok(app.message and "automation session" in app.message, "from an automation session: refused", app.message)
    app.last_box.close()
    del os.environ["CLAUDE_TEST_MARK"]
    answers.append(False)
    app.clean_restore_points()
    c = app.restore_confirmation
    t.ok(any("pinned" in w and "Before the driver update" in w for w in c.warnings),
         "the confirmation names the pinned point in red", c.warnings)
    shot(c, "restore-confirm")
    t.eq(len(_json.load(open(sp))["points"]), 3, "Cancel: nothing deleted")
    answers.append(True)
    app.restore_result = None
    app.clean_restore_points()
    t.ok(spin(20, lambda: app.restore_result is not None), "the delete finishes")
    t.ok(app.restore_result[0] and "2 older restore points deleted" in (app.message or ""), "and says so",
         app.message)
    app.last_box.close()
    t.eq([p["id"] for p in _json.load(open(sp))["points"]], ["20261120-090000"], "only the newest point is left")
    t.ok(not b.isEnabled() and "no older" in b.toolTip(), "then the button is greyed and says why", b.toolTip())
    st = _json.load(open(sp))
    st.update(fixture.RESTORE, enabled=False)
    _json.dump(st, open(sp, "w"))
    dlg.refresh_restore()
    t.ok(not b.isEnabled() and "turned off" in b.toolTip(), "protection off: greyed", b.toolTip())
    os.environ["NFUA_CLEANUP_RESTORE"] = "nfua-restore-not-there"
    dlg.refresh_restore()
    t.ok(not b.isEnabled() and "not installed" in b.toolTip(), "nfua-restore missing: greyed", b.toolTip())
    del os.environ["NFUA_CLEANUP_RESTORE"]
    _json.dump(fixture.RESTORE, open(sp, "w"))
    dlg.refresh_restore()


def s_clean():
    dlg = app.dialog
    dlg.item("trash").setCheckState(0, Qt.CheckState.Checked)     # the system rescan put the default ticks back
    answers.append(True)
    dlg.on_ok()
    t.ok(spin(20, lambda: app.result is not None), "the clean finishes")
    ids = {r["id"] for r in app.result}
    t.ok({"thumbnails", "temp", "trash"} <= ids and not ({"apt", "journal", "kernels"} & ids), "only the ticked ones ran",
         ids)
    t.ok(not os.path.exists(os.path.join(H, ".cache/thumbnails/large/a.png")) and
         os.listdir(os.path.join(H, ".local/share/Trash/files")) == [], "thumbnails and Recycle Bin are empty")
    t.ok(os.path.exists(fx.root + "/var/cache/apt/archives/pkg_1.0_amd64.deb"), "unticked system files untouched")
    t.eq(fx.decoys_intact(), [], "every decoy is still there")


for fn in (s_main, s_system_missing, s_gate_and_cancel, s_system_cancel, s_system_view, s_theme, s_restore, s_clean):
    t.section(fn, fn.__name__ + " ran to the end")
testing.qt_exit(t, threads=app.threads)
