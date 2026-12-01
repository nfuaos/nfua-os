"""Icon views: every item sits in its grid cell and no two items overlap, also after drags
inside the view (Qt's icon mode used to shift dropped items off the grid), late thumbnails,
resize, sort, refresh, new files and autoscroll.  Needs a real (private, hidden) X screen for
the drags: start it with  bash tests/icongrid_test.sh   (V=1 prints every check)."""
import os, sys, time, json, tempfile, shutil, subprocess, threading, traceback
if os.environ.get('DISPLAY') in (None, '', ':0', ':0.0') or os.environ.get('ICONGRID_PRIVATE') != '1':
    sys.exit('run it through tests/icongrid_test.sh (private hidden screen), never on :0')
SB = tempfile.mkdtemp(prefix='w10grid-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/s.sock')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files'); os.makedirs(T + '/adir')
LONG = 'Other.Story.2026.1080p.WEB-DL.DDP5.1.H.264-GROUP.with.a.very.long.name'
for i in range(12): open(T + '/%s.%02d.zip' % (LONG, i), 'w').write('x')
for i in range(10): open(T + '/note_%02d.txt' % i, 'w').write('x')
try:
    from PIL import Image
    for i, size in enumerate([(640, 360), (360, 640), (500, 500), (1200, 300), (300, 1200), (64, 48)]):
        Image.new('RGB', size, (40 * i, 120, 200 - 30 * i)).save(T + '/image_%s_%d.jpeg' % ('x'.join(map(str, size)), i))
except Exception as ex:
    print('note: no test pictures (%r)' % (ex,))
if shutil.which('ffmpeg'):
    for name, size in (('IMG_wide.MOV', '320x180'), ('IMG_tall.MOV', '180x320'), ('IMG_sq.mp4', '200x200')):
        subprocess.run(['ffmpeg', '-loglevel', 'quiet', '-f', 'lavfi', '-i', 'testsrc=size=%s:rate=10:duration=1' % size,
                        '-pix_fmt', 'yuv420p', '-y', T + '/' + name], timeout=60)
def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep)
class Outside(Exception): pass
import core, widgets as W, explorer as X
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not inside(p): raise Outside(p)
    if mode not in ('copy', 'move'): raise Outside(mode)
    _fj(self, mode, sources, dest, parent)
core.FileJob.__init__ = fj
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QPoint
json.dump({"pins": [T], "view": "large"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
X.ExplorerWindow.message = lambda self, *a, **k: X.QMessageBox.StandardButton.No
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.005)
        if cond and cond(): break
ok = True; count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
w = X.open_window(cfg, ('dir', T)); w.setGeometry(20, 20, 1500, 950); pump(1.5)
v = w.icons; m = w.model; DPR = v.devicePixelRatioF()
row = lambda name: m.row_of(T + '/' + name)
def rects(): return [v.rectForIndex(m.index(i, 0)) for i in range(m.rowCount())]
def grid(tag):
    """No item off its cell, none on top of another."""
    pump(0.15); rs = rects(); off = v.off_grid()
    hit = [(i, j) for i in range(len(rs)) for j in range(i + 1, len(rs)) if rs[i].intersects(rs[j])]
    check(tag + ': every item in its cell', not off and len(rs) > 20, [m.rows[i].name for i in off][:5])
    check(tag + ': no two items overlap', not hit, hit[:5])
def drag(src_row, dest, hold=None):
    """Press on an item, move to a viewport point, release.  The mouse runs in its own thread:
    Qt's drag has its own event loop."""
    a = v.viewport().mapToGlobal(v.visualRect(m.index(src_row, 0)).center()); b = v.viewport().mapToGlobal(dest)
    x1, y1, x2, y2 = (round(q * DPR) for q in (a.x(), a.y(), b.x(), b.y()))
    def mouse():
        xd = lambda *a: subprocess.run(['xdotool'] + [str(x) for x in a], check=True)
        xd('mousemove', x1, y1); time.sleep(0.25); xd('mousedown', 1); time.sleep(0.25)
        for k in range(1, 16):
            xd('mousemove', x1 + (x2 - x1) * k // 15, y1 + (y2 - y1) * k // 15); time.sleep(0.03)
        time.sleep(0.25); xd('mouseup', 1)
    th = threading.Thread(target=mouse); th.start(); pump(6, lambda: not th.is_alive()); th.join(); pump(0.5)
free = lambda: QPoint(v.viewport().width() - 40, v.viewport().height() - 30)      # no item there

for mode in ('large', 'medium', 'xlarge'):
    w.set_view(mode); pump(1.2); v.scrollToTop(); pump(0.2)
    check(mode + ': icon view shown', w.file_view() is v and v.viewMode() == W.QListView.ViewMode.IconMode)
    grid(mode + ' at start')
    before = sorted(os.listdir(T))
    c = v.visualRect(m.index(row('note_05.txt'), 0)).center()
    w.select_paths([T + '/note_01.txt']); drag(row('note_01.txt'), c + QPoint(37, 41)); grid(mode + ' after dropping a file onto another file')
    drag(row('note_02.txt'), free()); grid(mode + ' after dropping a file onto free space')
    w.select_paths([T + '/note_03.txt', T + '/note_04.txt', T + '/note_06.txt']); pump(0.1)
    drag(row('note_04.txt'), c + QPoint(-70, 90)); grid(mode + ' after dropping three selected files')
    check(mode + ': those drops changed no file', sorted(os.listdir(T)) == before, set(before) ^ set(os.listdir(T)))
    pump(2.0); grid(mode + ' after thumbnails arrived')
    w.resize(1100, 800); pump(0.5); grid(mode + ' after making the window narrower')
    w.resize(1500, 950); pump(0.5); grid(mode + ' after making it wider again')
    w.sort_by(col=0, desc=True); pump(0.4); grid(mode + ' after sorting descending')
    w.sort_by(col=0, desc=False); pump(0.4)
    open(T + '/new_%s.txt' % mode, 'w').write('n'); open(T + '/' + LONG + '.new.%s.mkv' % mode, 'w').write('n')
    w.reload(); pump(1.0); check(mode + ': new files listed', row('new_%s.txt' % mode) >= 0); grid(mode + ' after new files and refresh')
    if W.autoscroller().can_scroll(v):
        mid = v.viewport().mapToGlobal(v.viewport().rect().center())
        W.autoscroller().start(v, mid); W.QCursor.setPos(mid + QPoint(0, 120)); pump(0.6); W.autoscroller().stop(); pump(0.2)
        grid(mode + ' after autoscroll')
        drag(m.rowCount() - 1, v.visualRect(m.index(m.rowCount() - 3, 0)).center() + QPoint(20, 20)) if v.visualRect(m.index(m.rowCount() - 1, 0)).intersects(v.viewport().rect()) else None
        grid(mode + ' after a drop while scrolled')

# a drop on a folder still moves the file there
w.set_view('large'); pump(0.8); v.scrollToTop(); pump(0.2)
drag(row('note_07.txt'), v.visualRect(m.index(row('adir'), 0)).center()); pump(2, lambda: os.path.exists(T + '/adir/note_07.txt') and not X.JOBS); pump(0.5)
check('drop on a folder moves the file into it', os.path.exists(T + '/adir/note_07.txt') and not os.path.exists(T + '/note_07.txt'), os.listdir(T + '/adir'))
grid('large after a drop on a folder')
# small icons and list keep their places too
for mode in ('small', 'list'):
    w.set_view(mode); pump(0.8)
    vis = lambda: [(r.x(), r.y(), r.width(), r.height()) for r in (v.visualRect(m.index(i, 0)) for i in range(m.rowCount()))]
    r0 = vis(); drag(row('note_01.txt'), v.visualRect(m.index(row('note_05.txt'), 0)).center() + QPoint(60, 8)); drag(row('note_02.txt'), free())
    check(mode + ': drops inside the view move nothing', vis() == r0)
for x in list(X.WINDOWS): x.close()
pump(0.4)
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
shutil.rmtree(SB, ignore_errors=True); os._exit(0 if ok and not errs else 1)
