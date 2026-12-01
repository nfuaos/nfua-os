"""Middle-click autoscroll (widgets.AutoScroller), offscreen in a throwaway HOME.  No file is
changed: the test only scrolls.
    python3 tests/autoscroll_test.py        (SHOTS=<dir> saves pictures; exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, traceback
SB = tempfile.mkdtemp(prefix='w10as-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
for k in ('DISPLAY', 'QT_SCREEN_SCALE_FACTORS', 'SESSION_MANAGER'): os.environ.pop(k, None)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-as')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files'); os.makedirs(T)
for i in range(400): open(T + '/file%03d.txt' % i, 'w').close()
P = os.path.realpath(H + '/pins')
for i in range(60): os.makedirs(P + '/dir%02d' % i)
os.makedirs(T + '/adir')
os.makedirs(T + '/few'); open(T + '/few/one.txt', 'w').close()
import core, widgets as W, explorer as X
def no_jobs(*a, **k): raise RuntimeError('file job in a scroll-only test')
core.FileJob.__init__ = no_jobs
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QPoint, QPointF, Qt, QEvent
from PyQt6.QtGui import QCursor, QMouseEvent, QKeyEvent, QWheelEvent
json.dump({"pins": [P + '/dir%02d' % i for i in range(60)], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.002)
        if cond and cond(): break
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)
def mouse(kind, widget, pos, button=Qt.MouseButton.MiddleButton):
    g = widget.mapToGlobal(pos)
    down = button if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    app.sendEvent(widget, QMouseEvent(kind, QPointF(pos), QPointF(g), button, down, Qt.KeyboardModifier.NoModifier))
def shot(name):
    if os.environ.get('SHOTS'): w.grab().save(os.path.join(os.environ['SHOTS'], name + '.png'))
w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); w.show(); w.activateWindow(); pump(1.5)
A = W.autoscroller()
p = w.active
tabs_on = w.feat('tabs')

def run(view, name, at, horizontal=False):
    vp = view.viewport(); bar = view.horizontalScrollBar() if horizontal else view.verticalScrollBar()
    step = QPoint(120, 0) if horizontal else QPoint(0, 120)
    bar.setValue(0); pump(0.05)
    g = vp.mapToGlobal(at); QCursor.setPos(g)
    mouse(QEvent.Type.MouseButtonPress, vp, at); mouse(QEvent.Type.MouseButtonRelease, vp, at); pump(0.2)
    check(name + ': a middle click starts it and shows the sign', A.active() and A.anchor.isVisible() and A.area is view)
    check(name + ': sign centred on the click', (A.anchor.geometry().center() - view.mapFromGlobal(g)).manhattanLength() <= 2)
    check(name + ': nothing moves while the pointer stays on the sign', bar.value() == 0)
    QCursor.setPos(g + step); pump(0.5); v1 = bar.value()
    shot(name.replace(' ', '_'))
    QCursor.setPos(g + step * 2); pump(0.5); v2 = bar.value() - v1
    check(name + ': pointer away scrolls that way, faster when further', 0 < v1 < v2, (v1, v2))
    QCursor.setPos(g - step); pump(0.4)
    check(name + ': pointer on the other side scrolls back', bar.value() < v1 + v2, bar.value())
    QCursor.setPos(g); pump(0.1); v = bar.value(); pump(0.2)
    check(name + ': back on the sign it stops', bar.value() == v)
    return vp, g, bar, step

vp, g, bar, step = run(p.details, 'details', QPoint(400, 300))
sel = len(p.details.selectionModel().selectedRows())
mouse(QEvent.Type.MouseButtonPress, vp, QPoint(400, 200), Qt.MouseButton.LeftButton)
mouse(QEvent.Type.MouseButtonRelease, vp, QPoint(400, 200), Qt.MouseButton.LeftButton); pump(0.1)
check('a click of another button ends it and does nothing else', not A.active() and len(p.details.selectionModel().selectedRows()) == sel)
check('the sign and the special pointer are gone', QApplication.overrideCursor() is None)

# sticky mode ended by a key; the key itself is swallowed
at = QPoint(400, 300); QCursor.setPos(vp.mapToGlobal(at))
mouse(QEvent.Type.MouseButtonPress, vp, at); mouse(QEvent.Type.MouseButtonRelease, vp, at); pump(0.1)
n = len(w.model.rows)
for k in (Qt.Key.Key_Escape,):
    app.sendEvent(vp, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier)); pump(0.1)
check('Esc ends it', not A.active())
mouse(QEvent.Type.MouseButtonPress, vp, at); mouse(QEvent.Type.MouseButtonRelease, vp, at); pump(0.1)
app.sendEvent(p.details, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier)); pump(0.2)
check('any key ends it and is not acted on (Delete deletes nothing)', not A.active() and len(w.model.rows) == n and len(os.listdir(T)) == 402)

# hold and drag: scrolls while held, over on release
bar.setValue(0); QCursor.setPos(vp.mapToGlobal(at))
mouse(QEvent.Type.MouseButtonPress, vp, at); pump(0.05)
QCursor.setPos(vp.mapToGlobal(at) + QPoint(0, 150)); pump(0.4)
check('held and dragged: scrolls while the button is down', A.active() and bar.value() > 0, bar.value())
mouse(QEvent.Type.MouseButtonRelease, vp, at + QPoint(0, 150)); pump(0.1)
v = bar.value(); pump(0.2)
check('... and ends on release', not A.active() and bar.value() == v)

# the wheel ends it
mouse(QEvent.Type.MouseButtonPress, vp, at); mouse(QEvent.Type.MouseButtonRelease, vp, at); pump(0.1)
app.sendEvent(vp, QWheelEvent(QPointF(at), QPointF(vp.mapToGlobal(at)), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                              Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)); pump(0.1)
check('the wheel ends it', not A.active())

# middle click on a folder: a background tab when Tabs is on, autoscroll otherwise
ix = next(p.model.index(r, 0) for r in range(len(p.model.rows)) if p.model.rows[r].is_dir)
bar.setValue(0); pump(0.1); fpos = p.details.visualRect(ix).center()
tabs_before = len(w.tabs)
mouse(QEvent.Type.MouseButtonPress, vp, fpos); mouse(QEvent.Type.MouseButtonRelease, vp, fpos); pump(0.3)
if tabs_on:
    check('Tabs on: middle click on a folder still opens a background tab, no autoscroll',
          not A.active() and len(w.tabs) == tabs_before + 1, (A.active(), tabs_before, len(w.tabs)))
else:
    check('Tabs off: middle click on a folder autoscrolls', A.active())
A.stop()

# other views
view = p.icons
w.set_view('medium'); pump(0.5)
run(view, 'icons', QPoint(500, 300)); A.stop()
w.set_view('list'); pump(1.0)
hv, vv = W.AutoScroller.can_scroll(view)
run(view, 'list (sideways)' if vv and not hv else 'list', QPoint(500, 300), horizontal=vv and not hv); A.stop()
nav = w.nav
check('navigation tree is long enough to scroll', nav.verticalScrollBar().maximum() > 0)
run(nav, 'navigation tree', QPoint(60, 200)); A.stop()

# nothing to scroll: no autoscroll
w.navigate(('dir', T + '/few')); pump(1.0)
w.set_view('details'); pump(0.3)
vp = p.details.viewport()
mouse(QEvent.Type.MouseButtonPress, vp, QPoint(400, 300)); mouse(QEvent.Type.MouseButtonRelease, vp, QPoint(400, 300)); pump(0.1)
check('a view with nothing to scroll does not start it', not A.active())

# switched off in the settings
w.navigate(('dir', T)); pump(1.0)
w.set_view('details'); pump(0.5)
cfg['autoscroll'] = False
mouse(QEvent.Type.MouseButtonPress, vp, QPoint(400, 300)); mouse(QEvent.Type.MouseButtonRelease, vp, QPoint(400, 300)); pump(0.1)
check('"autoscroll": false turns it off', not A.active())
cfg['autoscroll'] = True

# smoothness at a moderate distance.  The scroller moves by the real time passed, so what makes
# it smooth is: a 4 ms precise timer that never is the bottleneck (it steps in every round the
# event loop manages), no step bigger than the time since the last one warrants, and the
# distance covered follows the speed.  How many rounds fit into a second is the machine's
# doing: offscreen every step repaints the whole window (about 9 ms here), and beside other
# suites or with every core busy a round takes 17 to 25 ms.  A fixed "90 steps a second, none
# over 8 px" failed then (2026-11-15) although the scroller was right, so the pace is compared
# with what the same window manages at that moment when the bar is moved by hand (control).
import statistics
bar = p.details.verticalScrollBar(); bar.setValue(0); seen = []
bar.valueChanged.connect(lambda v: seen.append((time.monotonic(), v)))
at = QPoint(400, 300); QCursor.setPos(vp.mapToGlobal(at))
mouse(QEvent.Type.MouseButtonPress, vp, at); mouse(QEvent.Type.MouseButtonRelease, vp, at)
QCursor.setPos(vp.mapToGlobal(at) + QPoint(0, 80)); t_go = time.monotonic(); pump(1.0); A.stop()
v = A.speed(80)                                                  # px per second at this distance
steps = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(seen, seen[1:])]
gaps, jumps = [g for g, _ in steps], [j for _, j in steps]
SMOOTH = dict(rate=round(len(seen) / max(seen[-1][0] - seen[0][0], 0.001)) if len(seen) > 1 else 0,
              median_gap_ms=round(statistics.median(gaps) * 1000, 1) if gaps else None, max_gap_ms=round(max(gaps) * 1000, 1) if gaps else None,
              median_jump=statistics.median(jumps) if jumps else None, max_jump=max(jumps) if jumps else None)
if os.environ.get('V'): print('  smoothness', SMOOTH, flush=True)
check('smooth: a 4 ms precise timer', A.TICK_MS == 4 and A.timer.interval() == 4 and A.timer.timerType() == Qt.TimerType.PreciseTimer)
# (offscreen every step also repaints the whole window, which caps the rate well under the real screen's)
dist, took = seen[-1][1] - seen[0][1], seen[-1][0] - seen[0][0]
ctl = []                                                         # control: the same loop, the bar moved by hand
for i in range(40):
    t0 = time.monotonic(); bar.setValue(bar.value() - 5); app.processEvents(); time.sleep(0.002); ctl.append(time.monotonic() - t0)
SMOOTH['control_round_ms'] = round(statistics.median(ctl) * 1000, 1)
if os.environ.get('V'): print('  control', SMOOTH['control_round_ms'], flush=True)
check('smooth: it steps in every round the loop manages (median gap at most 1.5 control rounds + 2 ms)', len(seen) > 15 and SMOOTH['median_gap_ms'] <= 1.5 * SMOOTH['control_round_ms'] + 2, SMOOTH)
check('smooth: the typical step matches the pace (median step = speed x median gap, within 2 px)', abs(SMOOTH['median_jump'] - v * SMOOTH['median_gap_ms'] / 1000) <= 2, (SMOOTH['median_jump'], round(v * SMOOTH['median_gap_ms'] / 1000, 1)))
check('smooth: no step is bigger than the time since the last one warrants', all(j <= v * min(g, 0.1) + v * 0.006 + 2 for g, j in steps), [(round(g * 1000, 1), j) for g, j in steps if j > v * min(g, 0.1) + v * 0.006 + 2][:5])
check('smooth: the distance follows the speed (within 15 %)', abs(dist - v * took) <= 0.15 * v * took + 4, (dist, round(v * took)))

# closing the window while it runs
mouse(QEvent.Type.MouseButtonPress, vp, at); mouse(QEvent.Type.MouseButtonRelease, vp, at); pump(0.1)
w.close(); pump(0.5)
check('closing the window ends it', not A.active() and QApplication.overrideCursor() is None)
check('no exceptions', not errs, errs[:1])
check('nothing in the folder changed', len(os.listdir(T)) == 402)
shutil.rmtree(SB, ignore_errors=True)
for f in failed: print('FAILED CHECK:', f[:300], flush=True)       # again at the end, so a sweep's last lines name it
print('%d checks, %d failed -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED'), flush=True)
testing.qt_exit(0 if ok else 1)
