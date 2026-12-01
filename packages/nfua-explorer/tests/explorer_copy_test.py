"""End-to-end: copies started the way the Explorer starts them (window -> run_job ->
    copy queue -> progress window), fenced to a throwaway HOME like regress.py.
    python3 tests/explorer_copy_test.py      (SHOTS=<dir> saves screenshots)"""
import os, sys, time, json, tempfile, shutil, traceback
SB = tempfile.mkdtemp(prefix='w10reg-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-reg')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files')
for d in ('a', 'b', 'c/sub'): os.makedirs(T + '/' + d)
for n in ('f1.txt', 'f2.txt', 'g.log'): open(T + '/' + n, 'w').write('hello world ' + n)
def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep) or rp.startswith(H + '/.local/share/Trash')
class Outside(Exception): pass
import core, widgets as W, explorer as X, features as F, extras as XT, panels as PN, explorer_features as EF
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not inside(p): raise Outside(p)
    _fj(self, mode, sources, dest, parent)
core.FileJob.__init__ = fj
_aj = XT.ArchiveJob.__init__
def aj(self, mode, sources, dest, fmt=None, parent=None):
    for p in list(sources) + [dest]:
        if not inside(p): raise Outside(p)
    _aj(self, mode, sources, dest, fmt, parent)
XT.ArchiveJob.__init__ = aj
from PyQt6.QtWidgets import QApplication, QMenu, QDialog
from PyQt6.QtCore import QPoint
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
shown = []
QMenu.exec = lambda self, *a: shown.append([x.text() for x in self.actions()])
X.ExplorerWindow.message = lambda self, *a, **k: X.QMessageBox.StandardButton.No
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond(): break
ok = True
def check(n, c, x=''):
    global ok; ok &= bool(c)
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
import copydialog as CD
SHOTS = os.environ.get('SHOTS') or SB
os.environ['V'] = '1'
for n in ('big1.mkv', 'big2.mkv'):
    with open(T + '/a/' + n, 'wb') as f: f.write(os.urandom(48 << 20))
core.FileJob.COPY_CHUNK = 1 << 20
_tick = core.FileJob._tick
def slow(self, name, force=False):
    time.sleep(0.08); _tick(self, name, force)
core.FileJob._tick = slow
w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)
wait = lambda c, t=8: (pump(t, c), pump(0.3))
check('job queue feature on', w.feat('job_queue'))
w.run_job('copy', [T + '/a/big1.mkv'], T + '/b')
w.run_job('copy', [T + '/a/big2.mkv'], T + '/c')
pump(1.2)
jw = X.JOBS_WINDOW
check('queue window is the Win10 JobsDialog', isinstance(jw, CD.JobsDialog), type(jw).__name__)
check('queue window shown', jw is not None and jw.isVisible())
check('two jobs listed', jw is not None and len(jw.panels) == 2)
panels = list(jw.panels.values()) if jw else []
check('second job waits', len(panels) == 2 and panels[1].waiting and panels[1].pct.text() == 'Waiting...',
      panels[1].pct.text() if len(panels) == 2 else '')
check('title "2 operations"', jw is not None and jw.windowTitle() == '2 operations', jw.windowTitle() if jw else '')
check('first job shows percent', panels and panels[0].pct.text().endswith('% complete'), panels[0].pct.text() if panels else '')
check('window width', jw is not None and jw.width() == CD.WIDTH, jw.width() if jw else '')
if jw: jw.grab().save(SHOTS + '/queue-2.png')
wait(lambda: not X.JOBS, 60)
check('both copies done', os.path.getsize(T + '/b/big1.mkv') == 48 << 20 and os.path.getsize(T + '/c/big2.mkv') == 48 << 20)
check('window hidden when queue empty', jw is not None and not jw.isVisible() and not jw.panels)
# a single job afterwards: same window, title is its percentage, time remaining shown
w.run_job('copy', [T + '/a/big1.mkv'], T + '/c')
pump(2.5)
jw2 = X.JOBS_WINDOW
p = list(jw2.panels.values())[0] if jw2 and jw2.panels else None
check('single job: title is percent', p is not None and jw2.windowTitle().endswith('% complete'), jw2.windowTitle() if jw2 else '')
check('single job: time remaining line', p is not None and p.time_small.text().startswith('Time remaining: '), p.time_small.text() if p else '')
check('single job: speed and items visible without details', p is not None and p.speed_small.text().startswith('Speed: ') and p.items_small.text().startswith('Items remaining: 1 '), (p.speed_small.text(), p.items_small.text()) if p else '')
if jw2: jw2.grab().save(SHOTS + '/queue-1.png')
wait(lambda: not X.JOBS, 60)
# a queued job cancelled while waiting is forgotten at once; the running one carries on
os.makedirs(T + '/c1', exist_ok=True); os.makedirs(T + '/c2', exist_ok=True)     # fresh folders: no Replace question
w.run_job('copy', [T + '/a/big1.mkv'], T + '/c1')
w.run_job('copy', [T + '/a/big2.mkv'], T + '/c2'); pump(0.8)
jw3 = X.JOBS_WINDOW; ps = list(jw3.panels.values())
n_q, n_j = len(X.QUEUE), len(X.JOBS)
ps[1].cancel(); pump(0.3)
check('cancelled waiting job leaves queue, jobs list and window at once',
      n_q == 2 and len(X.QUEUE) == 1 and len(X.JOBS) == n_j - 1 and len(jw3.panels) == 1 and len(w.jobs) == 1, (n_q, len(X.QUEUE), len(X.JOBS), len(jw3.panels), len(w.jobs)))
wait(lambda: not X.JOBS, 60)
check('the running job finished normally, the cancelled one copied nothing', not os.path.exists(T + '/c2/big2.mkv') and not X.QUEUE)
# switch to the original window and back, without restarting
check('prefs file is in the sandbox', CD._PREFS.startswith(SB))
CD._set_pref('classic', True)
w.run_job('copy', [T + '/a/big2.mkv'], T + '/b'); pump(1.0)
check('classic switch: original queue window', isinstance(X.JOBS_WINDOW, PN.JobsWindow), type(X.JOBS_WINDOW).__name__)
wait(lambda: not X.JOBS, 60)
check('classic copy done', os.path.getsize(T + '/b/big2.mkv') == 48 << 20)
CD._set_pref('classic', False)
w.run_job('copy', [T + '/a/big1.mkv'], T + '/a/..'); pump(1.0)
check('back to Win10 window', isinstance(X.JOBS_WINDOW, CD.JobsDialog), type(X.JOBS_WINDOW).__name__)
wait(lambda: not X.JOBS, 60)
# Queue switch: one at a time -> all at once starts the waiting copy; all at once runs both
for d in ('p1', 'p2', 'p3', 'p4'): os.makedirs(T + '/' + d, exist_ok=True)
w.run_job('copy', [T + '/a/big1.mkv'], T + '/p1')
w.run_job('copy', [T + '/a/big2.mkv'], T + '/p2'); pump(0.8)
jw4 = X.JOBS_WINDOW; ps = list(jw4.panels.values())
check('queue switch shown with two copies', jw4.queue_btn.isVisible() and jw4.queue_btn.text() == 'Queue: one at a time', jw4.queue_btn.text())
check('second waits before the switch', ps[1].waiting and not ps[1].job.isRunning())
jw4.grab().save(SHOTS + '/queue-switch-off.png')
jw4.toggle_parallel(); pump(0.6)
check('switch to all at once starts the waiting copy', not ps[1].waiting and ps[1].job.isRunning() and ps[0].job.isRunning()
      and jw4.queue_btn.text() == 'Queue: all at once')
jw4.grab().save(SHOTS + '/queue-switch-on.png')
wait(lambda: not X.JOBS, 60)
check('parallel copies done', os.path.getsize(T + '/p1/big1.mkv') == 48 << 20 and os.path.getsize(T + '/p2/big2.mkv') == 48 << 20)
check('setting saved', CD.parallel() is True)
w.run_job('copy', [T + '/a/big1.mkv'], T + '/p3')
w.run_job('copy', [T + '/a/big2.mkv'], T + '/p4'); pump(0.8)
ps = list(X.JOBS_WINDOW.panels.values())
check('all at once: new copies start together', len(ps) == 2 and not ps[1].waiting and all(p.job.isRunning() for p in ps))
X.JOBS_WINDOW.toggle_parallel(); pump(0.2)
check('back to one at a time while both run: both carry on', all(p.job.isRunning() for p in ps))
wait(lambda: not X.JOBS, 60)
check('setting back off', CD.parallel() is False)
# Move: safe / quick switch in More details
os.makedirs(T + '/mv', exist_ok=True)
w.run_job('copy', [T + '/a/big2.mkv'], T + '/mv')       # running, so the move waits in the window
w.run_job('move', [T + '/p3/big1.mkv'], T + '/mv'); pump(0.6)
jw5 = X.JOBS_WINDOW
if not jw5.toggle.more: jw5.toggle_details(); pump(0.2)
check('move switch shown in More details', jw5.flush_btn.isVisible() and jw5.flush_btn.text() == 'Move: safe', (jw5.flush_btn.isVisible(), jw5.flush_btn.text()))
j5 = [j for j in jw5.panels if j.mode == 'move'][0]
jw5.toggle_flush()
check('move switch reaches the running job', j5.flush_moves is False and jw5.flush_btn.text() == 'Move: quick' and CD.flush_moves() is False)
jw5.grab().save(SHOTS + '/move-switch.png')
jw5.toggle_flush(); jw5.toggle_details()
wait(lambda: not X.JOBS, 60)
check('move done', os.path.getsize(T + '/mv/big1.mkv') == 48 << 20 and not os.path.exists(T + '/p3/big1.mkv'))
# folder links in the copy window (wave B0 E1): a link opens that folder as a ("dir", path)
# location (a bare path string was read as a tuple: "h is not accessible"), and the shared
# window is not tied to the JobUI (or window) that made it
import gc, weakref
msgs = []
X.ExplorerWindow.message = lambda self, *a, **k: (msgs.append(a), X.QMessageBox.StandardButton.No)[1]
os.makedirs(T + '/lk1', exist_ok=True); os.makedirs(T + '/lk2', exist_ok=True)
w2 = X.open_window(cfg, ('dir', T)); pump(0.5)
if X.JOBS_WINDOW is not None and not X.QUEUE:   # the next job makes the shared window afresh
    X.JOBS_WINDOW.deleteLater(); X.JOBS_WINDOW = None
ui1 = w2.run_job('copy', [T + '/a/big2.mkv'], T + '/lk1'); pump(0.6)
jw6 = X.JOBS_WINDOW
p1 = jw6.panels[ui1.job]; p1.tick(); p1.head.setText(p1._headline())
check('link targets are the folders', p1._links.get('src') == T + '/a' and p1._links.get('dst') == T + '/lk1', p1._links)
before = list(X.WINDOWS)
p1._open_link('dst'); pump(0.5)
new = [x for x in X.WINDOWS if x not in before]
check('destination link opens that folder', len(new) == 1 and new[0].loc == ('dir', T + '/lk1'),
      [x.loc for x in new])
check('no "not accessible" message', not any('not accessible' in str(m) for m in msgs), msgs)
for x in new: x.close()
pump(0.3)
check('link location forms', hasattr(X, 'job_link_loc') and X.job_link_loc(T + '/a') == ('dir', T + '/a')
      and X.job_link_loc('mtp://Phone_1/Internal/DCIM') == ('dev', 'mtp://Phone_1/', 'Internal/DCIM')
      and X.job_link_loc(('trash',)) == ('trash',))
wait(lambda: not X.JOBS, 60)
ref1 = weakref.ref(ui1); job1 = None; p1 = None; ui1 = None
w2.close(); pump(0.5); gc.collect(); pump(0.2); gc.collect()
check('first JobUI is not kept alive by the shared window', ref1() is None, ref1())
# a second job in the same window (the first job's window is closed now): its link works too
ui2 = w.run_job('copy', [T + '/a/big1.mkv'], T + '/lk2'); pump(0.6)
same = X.JOBS_WINDOW is jw6
p2 = X.JOBS_WINDOW.panels[ui2.job]; p2.head.setText(p2._headline())
calls = []
real_ow = X.open_window
X.open_window = lambda c, loc=None, select=None: calls.append((c, loc))
try:
    p2._open_link('dst'); pump(0.2)
finally:
    X.open_window = real_ow
check('second job: link opens its own folder with this process settings', same and calls == [(X.CFG, ('dir', T + '/lk2'))],
      (same, [c[1] for c in calls]))
wait(lambda: not X.JOBS, 60)
check('no exceptions', not errs, errs[:1])
shutil.rmtree(SB, ignore_errors=True)
print('ALL OK' if ok else 'FAILED')
# exit like explorer.py does (os._exit): PyQt's own atexit teardown can segfault
# on objects Qt already deleted, after every check has run
sys.stdout.flush(); sys.stderr.flush()
os._exit(0 if ok else 1)
