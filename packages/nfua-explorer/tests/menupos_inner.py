"""Context-menu placement on a hidden 4K screen at 200 % with a 96 px taskbar strut (runs inside
tests/menupos_test.sh's nfua_hidden session: Xvfb + xfwm4).  Windows opens a context menu with
its TOP-LEFT corner at the pointer and flips only on a side that lacks room.  Every menu is
really popped up (QMenu.popup), its geometry read, then closed.
Prints PASS / FAIL lines and "N checks, ..."; pictures into $OUT when set."""
import os, sys, time, json, tempfile, shutil, ctypes, ctypes.util, traceback
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
SB = tempfile.mkdtemp(prefix='w10menu-', dir=os.environ['HOME'])
T = SB + '/files'
for i in range(40):
    os.makedirs(T + '/folder %02d' % i)
open(T + '/note.txt', 'w').write('x')
os.environ.update(NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/s.sock')
json.dump({"pins": [T], "view": "details", "maximized": True}, open(SB + '/cfg.json', 'w'))
import core, widgets as W, explorer as X, features as F
from PyQt6.QtWidgets import QApplication, QMenu, QWidget
from PyQt6.QtCore import QPoint, Qt, QRect
from PyQt6.QtGui import QGuiApplication
app = QApplication([]); app.setStyle('Fusion'); X.start_look(app)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
F.set_all(cfg, True)
W.THUMB_DIR = SB + '/thumbs'
errs = []
sys.excepthook = lambda t, v, tb: (errs.append(''.join(traceback.format_exception(t, v, tb))), print('EXC', errs[-1], flush=True))
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.005)
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)

# ---- a taskbar stand-in: a dock window with a 96 device px bottom strut (what win10taskbar sets)
_x = ctypes.CDLL(ctypes.util.find_library('X11') or 'libX11.so.6')
_x.XOpenDisplay.restype = ctypes.c_void_p; _x.XInternAtom.restype = ctypes.c_ulong
_x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
_x.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
dpy = _x.XOpenDisplay(None)
def atom(n): return _x.XInternAtom(dpy, n.encode(), 0)
def cardinals(xid, name, vals, typ='CARDINAL'):
    arr = (ctypes.c_long * len(vals))(*vals)
    _x.XChangeProperty(dpy, xid, atom(name), atom(typ), 32, 0, arr, len(vals)); _x.XFlush(dpy)
scr = QGuiApplication.primaryScreen(); dpr = scr.devicePixelRatio()
bar = QWidget(); bar.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
geo = scr.geometry(); bar.setGeometry(0, geo.height() - int(96 / dpr), geo.width(), int(96 / dpr))
bar.winId()
cardinals(int(bar.winId()), '_NET_WM_WINDOW_TYPE', [atom('_NET_WM_WINDOW_TYPE_DOCK')], 'ATOM')
cardinals(int(bar.winId()), '_NET_WM_STRUT', [0, 0, 0, 96])
cardinals(int(bar.winId()), '_NET_WM_STRUT_PARTIAL', [0, 0, 0, 96, 0, 0, 0, 0, 0, 0, 0, int(geo.width() * dpr) - 1])
bar.show(); pump(1.5)
avail = scr.availableGeometry()
print('screen', geo, 'dpr', dpr, 'available', avail, flush=True)
check('the work area leaves the taskbar out (1920 x 1032 logical at 200 %)', avail == QRect(0, 0, 1920, 1032), avail)

# ---- every menu is popped up for real, its place read, then closed
placed = []
CASE = ['']
def menu_exec(self, *a, **k):
    pos = a[0] if a and isinstance(a[0], QPoint) else None
    QMenu.popup(self, pos); pump(0.25)
    placed.append((pos, self.geometry(), self))
    print('   popup asked at', pos, '-> placed', self.geometry(), 'cursor', __import__('PyQt6.QtGui', fromlist=['QCursor']).QCursor.pos(), flush=True)
    shot = os.environ.get('OUT')
    if shot and CASE[0]:
        QGuiApplication.primaryScreen().grabWindow(0).save('%s/%s.png' % (shot, CASE[0]))
    self.close(); pump(0.05)
    return None
QMenu.exec = menu_exec

from nfua_common.testing import mouse
w = X.open_window(cfg, ('dir', T)); pump(2.0)

def expect(pos, g):
    """Windows: top-left just right of / below the pointer; a side without room flips."""
    ex = pos.x() + 1 if pos.x() + 1 + g.width() <= avail.right() + 1 else pos.x() - g.width()
    ey = pos.y() + 1 if pos.y() + 1 + g.height() <= avail.bottom() + 1 else pos.y() - g.height()
    return QPoint(max(avail.left(), ex), max(avail.top(), ey))

def right_click(gpos):
    """A real right click (XTest) at a logical screen point; the menu it opened, or None."""
    del placed[:]
    mouse.click(int(gpos.x() * dpr), int(gpos.y() * dpr), button=3); pump(0.6)
    return placed[-1] if placed else None

def run_case(label):
    w.raise_(); w.activateWindow(); pump(0.5)
    vp = w.file_view().viewport(); tl = vp.mapToGlobal(QPoint(0, 0))
    first = w.file_view().visualRect(w.model.index(0, 0)).center()
    cases = [('item menu, first item', tl + first),
             ('menu at the centre', tl + QPoint(vp.width() // 2, vp.height() // 2)),
             ('menu near the right edge', tl + QPoint(vp.width() - 12, 40)),
             ('menu near the bottom', tl + QPoint(vp.width() // 3, vp.height() - 8))]
    nav = w.nav; ntl = nav.viewport().mapToGlobal(QPoint(0, 0))
    cases.append(('navigation pane menu', ntl + QPoint(40, 60)))
    for name, gpos in cases:
        CASE[0] = ''.join(c if c.isalnum() else '-' for c in (label + ' ' + name)).strip('-')
        r = right_click(gpos)
        if r is None:
            check('%s / %s at %d,%d: a menu opened' % (label, name, gpos.x(), gpos.y()), False); continue
        pos, g, m = r
        want = expect(gpos, g)
        check('%s / %s: pointer %d,%d -> menu %d,%d %dx%d (Windows: %d,%d)' % (
            label, name, gpos.x(), gpos.y(), g.x(), g.y(), g.width(), g.height(), want.x(), want.y()),
            g.topLeft() == want and avail.contains(g), (pos, g))

for view in ('details', 'large'):                    # 'large' = Large icons, the user's view
    w.set_view(view); pump(0.3)
    check('the view is %s' % view, w.view_mode == view and (w.file_view() is w.icons) == (view != 'details'), w.view_mode)
    w.showMaximized(); pump(1.0)
    run_case('%s, maximized' % view)
    w.showNormal(); pump(0.5); w.setGeometry(200, 300, 1100, 700); pump(1.0)
    run_case('%s, 1100x700 at 200,300' % view)

# the Desktop's menus are its own QMenu subclass (bridge.DesktopMenu, exec -> tidy -> super().exec);
# derived from widgets.ContextMenu instead, they get the same placement: shown with such a class
CASE[0] = ''
class TidyMenu(W.ContextMenu):
    def exec(self, *args):
        return super().exec(*args)
m = TidyMenu(w)
for i in range(18): m.addAction('Entry %d' % i)
del placed[:]; m.exec(QPoint(1900, 300)); pump(0.2)
g = placed[-1][1]
check('a subclass with its own exec (the DesktopMenu shape) flips at the right edge too', g.right() == 1900 - 1 and g.top() == 301, g)
check('no exception', not errs, errs[:1])
w.close(); bar.close(); pump(0.3)
shutil.rmtree(SB, ignore_errors=True)
for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
os._exit(0 if ok else 1)
