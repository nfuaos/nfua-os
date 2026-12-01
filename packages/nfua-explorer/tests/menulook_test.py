"""Right-click menu look and order (wave B2 M-45, 2026-11-27): Edit with Notepad and Open with
right under Open, Properties the last entry of every menu (also with an order saved by older
code that put entries below it), the two menu tools in their own block above the last one,
a tighter icon gutter, and crisp muted line symbols drawn in code on Open in new tab / window,
Pin to Quick access, Cut, Copy, Paste, Delete, Rename, Properties (Dark and Light).
Offscreen, throwaway HOME, no file jobs.
    python3 tests/menulook_test.py      (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, traceback
SB = tempfile.mkdtemp(prefix='nfx-menulook-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='1', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-menulook')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files')
os.makedirs(T + '/a')
open(T + '/f1.txt', 'w').write('x')
NOTEPAD = SB + '/notepad-standin'
open(NOTEPAD, 'w').write('#!/bin/sh\nexit 0\n'); os.chmod(NOTEPAD, 0o755)
import core, widgets as W, explorer as X, explorer_features as EF, look, menuglyphs as MG
core.FileJob.__init__ = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no file jobs in this test'))
X.ExplorerWindow.NOTEPAD = NOTEPAD
from PyQt6.QtWidgets import QApplication, QMenu
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.style_sheet())
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
MENUS = []
_exec = W.ContextMenu.exec
def fake_exec(self, *a):
    MG.decorate(self)              # what ContextMenu.exec does before it shows
    MENUS.append(self)
W.ContextMenu.exec = fake_exec
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
ok, count = True, 0
def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c or os.environ.get('V'):
        print(('ok   ' if c else 'FAIL ') + n + (('  ' + str(x)) if x and not c else ''), flush=True)

w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)
v = w.file_view()

def menu(name=None):
    MENUS.clear()
    if name:
        w.select_paths([T + '/' + name]); pump(0.1)
        r = next(i for i, e in enumerate(w.model.rows) if e.name == name)
        w._view_context(v, v.visualRect(w.model.index(r, 0)).center())
    else:
        w._view_context(v, QPoint(5000, 5000))
    return MENUS[-1]

def keys(m):
    out = []
    for a in m.actions():
        if not a.isVisible():
            continue
        k = EF.MENU_SEP if a.isSeparator() else EF.menu_key(a)
        if k == EF.MENU_SEP and (not out or out[-1] == EF.MENU_SEP):
            continue
        out.append(k)
    while out and out[-1] == EF.MENU_SEP:
        out.pop()
    return out

TOOLS = list(EF.TOOL_KEYS)
OPENW = ('Open with', 'Open with...')

def order_checks(tag, ks):
    real = [k for k in ks if k != EF.MENU_SEP]
    check(tag + ': Edit with Notepad right under Open', real[:2] == ['Open', 'Edit with Notepad'], real[:4])
    check(tag + ': Open with right under Edit with Notepad', real[2] in OPENW, real[:4])
    check(tag + ': Properties is the last entry', real[-1] == 'Properties', real[-5:])
    if TOOLS[0] in ks:
        i = ks.index(TOOLS[0])
        check(tag + ': the menu tools are a block of their own above the last block',
              ks[i - 1] == EF.MENU_SEP and ks[i:i + 3] == TOOLS + [EF.MENU_SEP] and EF.MENU_SEP not in ks[i + 3:], ks[i - 2:])

# ---- 1. a text file, nothing saved
order_checks('text file, default', keys(menu('f1.txt')))
ks = keys(menu('a'))
check('folder, default: Open, Open in new tab, Open in new window, Pin to Quick access', [k for k in ks if k != EF.MENU_SEP][:4]
      == ['Open', 'Open in new tab', 'Open in new window', 'Pin to Quick access'], ks[:6])
check('folder, default: Properties last', ks[-1] == 'Properties', ks[-4:])
bk = keys(menu())
check('background, default: Properties last, alone in its block', bk[-2:] == [EF.MENU_SEP, 'Properties'], bk[-5:])
check('background, default: tools right above it', bk[-5:-2] == [EF.MENU_SEP] + TOOLS, bk[-6:])

# ---- 2. an order saved by older code: entries the menu did not show then were appended after Properties
OLD = ["Open", "Open in new tab", "Open in new window", "Pin to Quick access", "Open in Terminal", "Actions",
       "Give access to", "---", "Send to", "Rating", "---", "Cut", "Copy", "Paste", "Copy to", "Move to", "---",
       "Duplicate", "Create link in...", "Create shortcut", "Delete", "Rename", "---", "Copy as path", "Properties",
       "Mount", "Unpin from Quick access", "Extract All...", "Extract here", "Extract to", "Edit with Notepad",
       "Open with", "---", "Edit this menu", "Arrange this menu...", "Open file location"]
cfg.setdefault('menu_order', {})['items'] = list(OLD)
ks = keys(menu('f1.txt'))
order_checks('text file, old saved order', ks)
real = [k for k in ks if k != EF.MENU_SEP]
check('old saved order still applies to the rest (Cut before Copy before Delete before Rename)',
      real.index('Cut') < real.index('Copy') < real.index('Delete') < real.index('Rename') < real.index('Properties'), real)
check('fix_order drops what older code appended after Properties', EF.fix_order(OLD)[-1] == 'Properties'
      and 'Open with' not in EF.fix_order(OLD) and EF.fix_order(OLD)[:3] == OLD[:3])
check('fix_order leaves an order without Properties alone', EF.fix_order(['Copy', '---', 'Open']) == ['Copy', '---', 'Open'])
ks = keys(menu('a'))
check('folder, old saved order: Properties last', ks[-1] == 'Properties', ks[-5:])
# the Arrange dialog starts from the fixed order: nothing below Properties, Open with near Open
from PyQt6.QtWidgets import QDialog
import panels as PN
got = {}
class FakeDlg:
    def __init__(self, title, start, layout, parent, hidden=()):
        got['start'] = list(start)
    def exec(self):
        return 0
_real = PN.MenuOrderDialog
PN.MenuOrderDialog = FakeDlg
m = menu('f1.txt')
next(a for a in m.actions() if EF.menu_key(a) == TOOLS[1]).trigger(); pump(0.1)
PN.MenuOrderDialog = _real
st = [k for k in got.get('start', []) if k != EF.MENU_SEP]
check('Arrange dialog: no entry listed after Properties', st and st[-1] == 'Properties', st[-4:])
check('Arrange dialog: Edit with Notepad / Open with listed in the top block, not at the end',
      any(o in st and st.index(o) < st.index('Cut') for o in OPENW) and st.index('Edit with Notepad') < st.index('Cut'), st)
cfg['menu_order'].pop('items')

# ---- 3. natural_layout on hand-built menus (drive menus put Rename / Hide after Properties)
q = QMenu()
for t in ('Open', None, 'Disk Cleanup', 'Format...', 'Properties', 'Rename', 'Hide this drive', None) + tuple(TOOLS):
    q.addSeparator() if t is None else q.addAction(t)
EF.natural_layout(q)
qk = [EF.MENU_SEP if a.isSeparator() else a.text() for a in q.actions()]
check('drive menu: Properties after Rename / Hide this drive, tools above the last block',
      qk == ['Open', EF.MENU_SEP] + TOOLS + [EF.MENU_SEP, 'Disk Cleanup', 'Format...', 'Rename', 'Hide this drive', 'Properties'], qk)
q = QMenu(); [q.addAction(t) for t in ('Properties', 'Open')]
EF.natural_layout(q)
check('a menu without tools: Properties moves last', [a.text() for a in q.actions() if not a.isSeparator()] == ['Open', 'Properties'])

# ---- 4. symbols: which entries, real app icons, crisp, muted, Dark <-> Light
m = menu('a')
by = {EF.menu_key(a): a for a in m.actions() if not a.isSeparator()}
for k in ('Open in new tab', 'Open in new window', 'Pin to Quick access', 'Cut', 'Copy', 'Delete', 'Rename', 'Properties'):
    check('folder menu: %s has its line symbol' % k, by.get(k) is not None and by[k].property('menu_glyph') == MG.FOR_TEXT[k],
          by.get(k) and by[k].property('menu_glyph'))
check('folder menu: Open has no symbol (as in Windows)', by['Open'].icon().isNull())
m = menu('f1.txt')
by = {EF.menu_key(a): a for a in m.actions() if not a.isSeparator()}
check('Edit with Notepad shows the Notepad app icon (not a symbol)', not by['Edit with Notepad'].icon().isNull()
      and by['Edit with Notepad'].property('menu_glyph') is None)
bm = menu()
by = {EF.menu_key(a): a for a in bm.actions() if not a.isSeparator()}
check('background menu: Paste and Properties have their symbols', by['Paste'].property('menu_glyph') == 'paste'
      and by['Properties'].property('menu_glyph') == 'properties')
w.navigate(('dir', T + '/a')); pump(0.5)                     # a folder that is not pinned
by = {EF.menu_key(a): a for a in menu().actions() if not a.isSeparator()}
check('Pin this folder to Quick access: the pin symbol', by.get('Pin this folder to Quick access') is not None
      and by['Pin this folder to Quick access'].property('menu_glyph') == 'pin', sorted(by))
w.navigate(('dir', T)); pump(0.5)
own = QMenu()
own.addAction(MG.icon('paste'), 'Copy')
MG.decorate(own)
check('an entry with an icon of its own keeps it', own.actions()[0].property('menu_glyph') is None)
plain = QMenu(); plain.addAction('Paste'); plain.setProperty('plain_entries', True)
MG.decorate(plain)
check('a menu marked plain_entries (the Desktop background) gets no symbols', plain.actions()[0].icon().isNull())
# crisp: straight-line symbols are whole pixels only (no half-covered pixels) at every common scale
for name in MG.NAMES:
    if name == 'cut':
        continue
    for s in (1.0, 1.25, 1.5, 2.0):
        img = MG.image(name, int(round(16 * s)), QColor('#ff0000'))
        alphas = {img.pixelColor(x, y).alpha() for x in range(img.width()) for y in range(img.height())}
        if alphas - {0, 255}:
            check('symbol %s at %gx is pixel-snapped' % (name, s), False, sorted(alphas)[:6])
            break
    else:
        check('symbol %s is pixel-snapped at 1x / 1.25x / 1.5x / 2x' % name, True)
def lum(c):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c.red()) + 0.7152 * ch(c.green()) + 0.0722 * ch(c.blue())
def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)
for mode in ('dark', 'light'):
    look.apply(mode)
    g, bg, txt = look.K.menu_glyph, look.K.menu_bg, look.K.text
    check('%s: symbols readable on the menu (contrast >= 4.5) and on the hovered row (>= 3)' % mode,
          contrast(g, bg) >= 4.5 and contrast(g, look.K.menu_hover) >= 3, (contrast(g, bg), contrast(g, look.K.menu_hover)))
    check('%s: symbols muted (less contrast than the text)' % mode, contrast(g, bg) < contrast(txt, bg))
    m = menu('a')
    a = next(a for a in m.actions() if EF.menu_key(a) == 'Copy')
    img = a.icon().pixmap(16, 16).toImage()
    inks = {img.pixelColor(x, y).name() for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).alpha() == 255}
    check('%s: a menu built after the switch draws its symbols in the %s colour' % (mode, mode),
          inks == {look.K.menu_glyph.name()}, inks)
    dis = a.icon().pixmap(16, 16, a.icon().Mode.Disabled).toImage()
    dinks = {dis.pixelColor(x, y).name() for x in range(16) for y in range(16) if dis.pixelColor(x, y).alpha() == 255}
    check('%s: greyed entries draw the symbol in the disabled colour' % mode, dinks == {look.K.disabled.name()}, dinks)
look.apply('dark')

# ---- 5. gutter: icon and text closer to the edge and to each other, one row height
q = W.ContextMenu(); q.setStyleSheet('')
for t in ('Plain', 'Copy', 'Properties'):
    q.addAction(t)
MG.decorate(q)
q.popup(QPoint(0, 0)); pump(0.1)
img = q.grab().toImage()
r = q.actionGeometry(q.actions()[1])
edge = img.pixelColor(img.width() - 3, r.center().y())
ink = [x for x in range(img.width() - 2) if any(img.pixelColor(x, y) != edge for y in range(r.top() + 2, r.bottom() - 1))]
runs, cur = [], [ink[0]]
for x in ink[1:]:
    if x == cur[-1] + 1:
        cur.append(x)
    else:
        runs.append(cur); cur = [x]
runs.append(cur)
icon_run = next(rr for rr in runs if rr[0] > 1)
text_x = next(rr[0] for rr in runs if rr[0] > icon_run[-1] + 1)
check('symbol starts within 10 px of the menu edge', icon_run[0] <= 10, icon_run[0])
check('text starts at most 12 px after the 16 px icon box (was 32)', text_x - (icon_run[0] + 16) <= 12, (icon_run[0], text_x))
check('text column at most 36 px from the edge (was 52)', text_x <= 36, text_x)
check('every row the same height, with and without an icon', len({q.actionGeometry(a).height() for a in q.actions()}) == 1,
      [q.actionGeometry(a).height() for a in q.actions()])
q.close()

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
import shutil; shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
os._exit(0 if ok and not errs else 1)
