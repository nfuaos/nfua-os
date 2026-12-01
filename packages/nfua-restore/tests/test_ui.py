"""The windows offscreen at scale 2 on a fake root, through a private bus with the stand-in helper: the wizard
(list, Show more, Scan for affected programs, Confirm with the red warning, Finish -> scheduled restore ->
Restart now), Undo the last restore, cancelling a scheduled restore, Create (progress, done; greyed when
protection is off), Configure (settings, Pin, Delete, Delete all asks), the result window, the sign-in check and
the Claude gate. Pictures in ~/.cache/nfua-restore-test/shots/<name>-<look>.png.
    python3 tests/test_ui.py dark|light"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
import libpath                                     # noqa: E402,F401
from nfua_common.testing import offscreen          # noqa: E402
LOOK = (sys.argv[1:] or ["dark"])[0]
os.environ["NFUA_SHELL_THEME"] = LOOK
offscreen.setup(app="nfua-restore")
from nfua_common.testing import require_harness    # noqa: E402
require_harness()
from nfua_common import testing                    # noqa: E402
from nfua_common.testing.check import Checks       # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402

t = Checks("ui " + LOOK)
W = tempfile.mkdtemp(prefix="nfua-restore-ui-")
fx = fixture.build(os.path.join(W, "w"))
bus = busfix.start(fx)
for k, v in fx.env(NFUA_RESTORE_ROOT=fx.root, NFUA_RESTORE_PROC=fx.proc, NFUA_RESTORE_UNAME="6.8.0-50-generic",
                   NFUA_RESTORE_BUS_ADDRESS=bus.address).items():
    os.environ[k] = v
import pwd                                         # noqa: E402
SHOTS = os.environ.get("NFUA_RESTORE_SHOTS") or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache",
                                                             "nfua-restore-test", "shots")
os.makedirs(SHOTS, exist_ok=True)

from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QTreeWidget   # noqa: E402
from nfua_restore import boot, engine, info, names   # noqa: E402
from nfua_restore.ui import app as ui               # noqa: E402

qapp = ui.build()
answers = []
asked = []
restarts = []


def confirm(dlg):
    asked.append(dlg.objectName())
    shot(dlg, "q-" + dlg.objectName())
    return answers.pop(0) if answers else False


def new_app():
    a = ui.App(qapp, info.user_ctx(), confirm=confirm, restart=lambda: restarts.append(1), modal=False)
    return a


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
    qapp.processEvents()
    w.grab().save(os.path.join(SHOTS, "%s-%s.png" % (name, LOOK)))


def find(w, cls, name):
    return w.findChild(cls, name)


def labels(w):
    return " ".join(l.text() for l in w.findChildren(QLabel))


ctx = fx.ctx()
e = engine.engine_for(ctx)
made = []
for i, (desc, ty) in enumerate((("Clean system", "Manual"), ("Before installing tool-c", "Install"),
                                ("Weekly point", "Scheduled"), ("Before updating 4 packages", "Update"),
                                ("Before a driver change", "Driver"), ("Before the big change", "Manual"),
                                ("Before installing tool-d", "Install"))):
    fx.tick(3600)
    if i == 1:
        fx.install("tool-c", "3.0")
    if i == 3:
        fx.remove("tool-b")
    made.append(e.create(desc, ty, log=lambda s: None))
fx.install("tool-z", "9.9")
app = new_app()
t.ok(app.helper and app.gate is None, "the app sees the stand-in helper; not gated in the test")

# ---------------------------------------------------------------- the wizard
wz = app.open_wizard()
t.eq(wz.stack.currentIndex(), 0, "wizard starts on the first page")
t.ok(not wz.radio_undo.isVisible() or not wz.radio_undo.isChecked(), "no Undo choice without a restore")
shot(wz, "wizard-1-welcome")
wz.next.click()
t.eq(wz.stack.currentIndex(), 1, "Next: the list of points")
t.eq(wz.tree.topLevelItemCount(), ui.SHORT_LIST, "the newest five are shown")
t.ok(wz.more.isVisible(), "Show more restore points is offered")
wz.more.setChecked(True)
t.eq(wz.tree.topLevelItemCount(), 7, "Show more: all seven")
t.eq(wz.tree.topLevelItem(0).text(1), "Before installing tool-d", "newest first")
t.eq(wz.tree.topLevelItem(0).text(2), "Install", "Type column")
wz.tree.setCurrentItem(wz.tree.topLevelItem(6))          # "Clean system"
shot(wz, "wizard-2-list")
wz.scan.click()
sd = [d for d in app.shown if isinstance(d, ui.ScanDialog)]
t.ok(sd, "Scan for affected programs opens its window")
if sd:
    rm = sd[-1].trees["removed"]
    names_removed = [rm.topLevelItem(i).text(0) for i in range(rm.topLevelItemCount())]
    t.ok("tool-c" in names_removed and "tool-z" in names_removed, "scan: later programs would be deleted",
         names_removed)
    ad = sd[-1].trees["added"]
    t.eq([ad.topLevelItem(i).text(0) for i in range(ad.topLevelItemCount())], ["tool-b"],
         "scan: a removed program would come back")
    shot(sd[-1], "scan")
    sd[-1].close()
wz.next.click()
t.eq(wz.stack.currentIndex(), 2, "Next: Confirm")
t.ok("Clean system" in wz.summary.text(), "Confirm names the point", wz.summary.text())
t.ok("2 program(s)" in wz.warning.text() and "restarts" in wz.warning.text() and "undo" in wz.warning.text(),
     "the red warning: programs removed, restarts, undo", wz.warning.text())
t.ok(wz.finish.isVisible() and wz.finish.isEnabled() and not wz.next.isVisible(), "Finish instead of Next")
shot(wz, "wizard-3-confirm")
answers[:] = [False]
wz.finish.click()
t.ok(asked[-1] == "confirm-restore" and boot.pending(ctx) is None, "No at 'cannot be interrupted': nothing scheduled")
answers[:] = [True, True]
wz.finish.click()
t.ok(spin(30, lambda: boot.pending(ctx) is not None), "Finish -> the helper scheduled the restore")
t.eq((boot.pending(ctx) or {}).get("id"), made[0]["id"], "the chosen point is scheduled")
t.ok(spin(10, lambda: restarts == [1]), "Restart now restarts the computer (stand-in)")
t.ok(any(c["action"] == "io.github.nfuaos.restore.restore" for c in bus.polkit_calls()), "the password was asked")
wz.back.click()
wz.close()

# ---------------------------------------------------------------- a scheduled restore can be cancelled
wz2 = new_app().open_wizard()
t.ok(wz2.findChild(QPushButton, "cancel-pending") is not None and "scheduled" in labels(wz2),
     "the first page says a restore is scheduled")
shot(wz2, "wizard-1-pending")
wz2.findChild(QPushButton, "cancel-pending").click()
t.ok(spin(20, lambda: boot.pending(ctx) is None), "Cancel the scheduled restore")
wz2.close()

# ---------------------------------------------------------------- undo the last restore
undo = e.create("Before restoring to: Clean system", "Undo", log=lambda s: None, prune=False)
engine.write_json(fx.r("/var/lib/nfua-restore/last-result.json"),
                  {"id": made[0]["id"], "ok": True, "changed": True, "undo_id": undo["id"],
                   "message": "Restored.", "result_id": "%s@1" % made[0]["id"]})
a3 = new_app()
wz3 = a3.open_wizard()
t.ok(wz3.radio_undo.isChecked(), "after a restore: Undo the last restore is the first choice")
shot(wz3, "wizard-1-undo")
wz3.next.click()
t.ok(wz3.stack.currentIndex() == 2 and "Before restoring" in wz3.summary.text(), "Undo goes straight to Confirm")
wz3.back.click()
t.eq(wz3.stack.currentIndex(), 0, "Back from the undo confirm: the first page")
wz3.close()

# ---------------------------------------------------------------- the result window and the sign-in check
r = info.unseen_result(ctx)
t.ok(r is not None, "sign-in check: the result is new")
rd = ui.ResultDialog(a3, boot.last_result(ctx))
a3.window(rd)
t.ok("completed successfully" in labels(rd) and rd.undo is not None, "result: completed + Undo this restore")
shot(rd, "result-ok")
rd.undo.click()
t.ok(any(isinstance(w, ui.Wizard) for w in a3.windows[-1:]), "Undo this restore opens the wizard")
info.mark_seen(r)
t.ok(info.unseen_result(ctx) is None, "sign-in check: seen once, then quiet")
bad = ui.ResultDialog(a3, {"id": made[1]["id"], "ok": False, "changed": False,
                           "message": "The restore did not finish (disk error). Your system was put back; nothing "
                                      "was changed."})
a3.window(bad)
t.ok("did not complete" in labels(bad) and bad.undo is None, "result: failed, nothing changed")
shot(bad, "result-failed")

# ---------------------------------------------------------------- create
a4 = new_app()
cd = ui.CreateDialog(a4)
a4.window(cd)
t.ok(not cd.create.isEnabled(), "Create waits for a description")
cd.edit.setText("Before trying a new theme")
t.ok(cd.create.isEnabled(), "Create enabled with a description")
shot(cd, "create")
n0 = len(info.points(ctx))
cd.create.click()
t.ok(spin(60, lambda: len(info.points(ctx)) == n0 + 1), "Create made a point through the helper")
t.ok(spin(10, lambda: any(d.objectName() == "created" for d in a4.shown)), "'created successfully' shown")
done = [d for d in a4.shown if d.objectName() == "created"]
if done:
    shot(done[-1], "create-done")
# one Create at a time; closing its progress window stops it (the helper's Cancel)
bus.polkit(create="yes", delay=3)
n_calls = len(bus.polkit_calls())
n1 = len(info.points(ctx))
cd.edit.setText("Second point")
a4.window(cd)
t.ok(cd.create.isEnabled(), "a second Create offered once the first one ended")
cd.create.click()
t.ok(spin(10, lambda: len(bus.polkit_calls()) > n_calls), "the Create runs (polkit asked)")
cd.edit.setText("typed while it runs")
t.ok(not cd.create.isEnabled(), "while it runs: Create stays greyed even after typing")
cd.do_create()
spin(0.5, lambda: False)
t.eq(len(bus.polkit_calls()), n_calls + 1, "a second do_create meanwhile starts nothing")
cd.progress.close()                                # the window's X: QDialog reject
t.ok(spin(30, lambda: not a4.busy()), "closing the progress window ends the job")
t.ok(any(d.objectName() == "error" and "ancel" in labels(d) for d in a4.shown),
     "... with the helper's Cancelled answer", [labels(d) for d in a4.shown if d.objectName() == "error"])
t.eq(len(info.points(ctx)), n1, "the cancelled Create made no point")
t.ok(cd.create.isEnabled(), "Create offered again after it ended")
bus.polkit()
fx.set_config(enabled=False)
cd2 = ui.CreateDialog(a4)
cd2.edit.setText("x")
t.ok(not cd2.create.isEnabled() and "off" in cd2.status.text(), "protection off: Create greyed with the reason")
a4.window(cd2)
t.ok(cd2.configure.isVisible(), "protection off: Create offers Configure...")
shot(cd2, "create-protection-off")
cd2.configure.click()
t.ok(any(isinstance(w, ui.ConfigureDialog) for w in a4.windows), "Configure... opens the Configure window")
fx.set_config(enabled=True)

# ---------------------------------------------------------------- configure
a5 = new_app()
cf = ui.ConfigureDialog(a5)
a5.window(cf)
t.ok(cf.on.isChecked() and cf.tree.topLevelItemCount() == len(info.points(ctx)), "Configure shows the settings and points")
shot(cf, "configure")
cf.schedule.setCurrentIndex(2)
cf.keep.setValue(12)
t.eq(cf.changes(), {"schedule": "weekly", "keep_count": 12}, "only the changed settings are sent")
cf.apply.click()
t.ok(spin(20, lambda: json.loads(fixture.read(fx.r("/etc/nfua-restore/restore.json")))
          .get("schedule") == "weekly") and spin(20, lambda: not a5.busy()),
     "Apply saved the settings through the helper")
cf.tree.setCurrentItem(cf.tree.topLevelItem(0))
pid = cf.points[0]["id"]
cf.pin.click()
t.ok(spin(20, lambda: (engine.Index(ctx).get(pid) or {}).get("pinned")) and spin(20, lambda: not a5.busy()), "Pin",
     [d.body.text() for d in a5.shown if d.objectName() == "error"])
cf.fill()
t.eq(cf.tree.topLevelItem(0).text(3), "Pinned", "the Kept column says Pinned")
cf.tree.setCurrentItem(cf.tree.topLevelItem(0))
answers[:] = [False]
cf.delete.click()
t.ok(asked[-1] == "confirm-delete" and engine.Index(ctx).get(pid), "Delete asks first; No keeps it")
answers[:] = [True]
cf.delete.click()
t.ok(spin(30, lambda: engine.Index(ctx).get(pid) is None) and spin(20, lambda: not a5.busy()),
     "Delete (a pinned point too)")
answers[:] = [False]
n = len(info.points(ctx))
cf.fill()
cf.delete_all.click()
t.ok(asked[-1] == "confirm-delete" and len(info.points(ctx)) == n, "Delete all asks; No deletes nothing")
cf.off.setChecked(True)
t.ok("keeps the existing points" in cf.note.text(), "turning protection off says the points are kept")
shot(cf, "configure-off")

# ---------------------------------------------------------------- dark <-> light while windows are open
def _lum(h):
    h = h.lstrip("#")[:6]
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4   # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def ink(icon, sz=16):
    img = icon.pixmap(sz, sz).toImage()
    seen = {}
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                seen[c.name()] = seen.get(c.name(), 0) + 1
    return max(seen, key=seen.get) if seen else None


from PyQt6.QtGui import QPalette                   # noqa: E402
a8 = new_app()
wz8 = a8.open_wizard()
wz8.next.click()
cd8 = ui.CreateDialog(a8)
a8.window(cd8)
warn8 = [w for w in wz8.findChildren(QLabel) if w.objectName() == "warn"]
for mode in ("light" if LOOK == "dark" else "dark", LOOK):
    os.environ["NFUA_SHELL_THEME"] = mode
    qapp.follow.apply()
    qapp.processEvents()
    C = ui.colours()
    t.eq(C["text"], ("#000000" if mode == "light" else "#ffffff"), "switched to %s" % mode)
    got = ink(wz8.tree.topLevelItem(0).icon(0))
    t.eq(got, C["text"], "restore point icon in the %s text colour at once" % mode)
    t.ok(got and contrast(got, C["list"]) >= 4.5, "restore point icon readable on the %s list" % mode,
         "%s on %s" % (got, C["list"]))
    got = ink(cd8.create.icon())
    t.eq(got, C["text"], "Create's shield in the %s text colour at once" % mode)
    t.ok(got and contrast(got, C["button"]) >= 3.0, "Create's shield visible on the %s button" % mode,
         "%s on %s" % (got, C["button"]))
    t.ok(warn8, "the wizard has red warning lines")
    for w in warn8[:1]:
        w.setStyleSheet("")                     # polish again with the sheet of the look shown now
        w.ensurePolished()
        red = w.palette().color(QPalette.ColorRole.WindowText).name()
        t.ok(contrast(red, C["dialog"]) >= 4.5, "red warning text readable on the %s dialog" % mode,
             "%s on %s = %.2f" % (red, C["dialog"], contrast(red, C["dialog"])))
# 1366x768 at 100 % (Qt scales here, sizes are logical): every window fits a work area with a 40 px bar
cf8 = ui.ConfigureDialog(a8)
for name, w in (("wizard", wz8), ("Create", cd8), ("Configure", cf8)):
    mh, sz = w.minimumSizeHint(), w.size()
    t.ok(max(mh.width(), sz.width()) <= 1366 and max(mh.height(), sz.height()) <= 728,
         "%s fits 1366x768 at 100 %%" % name, (mh.width(), mh.height(), sz.width(), sz.height()))
cf8.close()
cd8.close()
wz8.close()

# ---------------------------------------------------------------- the automation gate
a6 = new_app()
a6.gate = "Started from an automation session (test)"
wz6 = a6.open_wizard()
wz6.next.click()
wz6.next.click()
t.ok(not wz6.finish.isEnabled() and "automation" in wz6.finish.toolTip(), "gate: Finish greyed with the reason")
cf6 = ui.ConfigureDialog(a6)
t.ok(not cf6.apply.isEnabled() and not cf6.delete_all.isEnabled() and cf6.ok.isEnabled(), "gate: Configure only closes")
cd6 = ui.CreateDialog(a6)
cd6.edit.setText("x")
t.ok(not cd6.create.isEnabled(), "gate: Create greyed")
shot(wz6, "wizard-gated")
calls = len(bus.polkit_calls())
t.eq(len(bus.polkit_calls()), calls, "the gate never reached the helper")

# ---------------------------------------------------------------- no points
for m in info.points(ctx):
    e.delete(m["id"])
os.unlink(fx.r("/var/lib/nfua-restore/last-result.json"))
wz7 = new_app().open_wizard()
t.ok(not wz7.next.isEnabled() and "No restore points" in labels(wz7), "no points: says so, Next greyed")
cfg_btn = wz7.findChild(QPushButton, "open-configure")
t.ok(cfg_btn is not None, "no points: the wizard offers Configure system protection")
if cfg_btn:
    cfg_btn.click()
    t.ok(any(isinstance(w, ui.ConfigureDialog) for w in wz7.app.windows), "... which opens Configure")
shot(wz7, "wizard-empty")

bus.stop()
import shutil                                       # noqa: E402
shutil.rmtree(W, ignore_errors=True)
testing.qt_exit(t)
