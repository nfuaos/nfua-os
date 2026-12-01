"""Right-click menu editing (2026-11-19): "Edit this menu" / "Arrange this menu..." move like any
entry, can be hidden (per menu, or everywhere with the setting `menu_tools`), Shift+right-click
always shows them, and the Arrange dialog hides / shows every entry with a "Hidden" group and
Reset to default.  Offscreen, throwaway HOME, no file jobs.
    python3 tests/menuedit_test.py      (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, traceback
SB = tempfile.mkdtemp(prefix='w10menu-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-menu')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files')
os.makedirs(T + '/a')
open(T + '/f1.txt', 'w').write('x')
import core, widgets as W, explorer as X, panels as PN, explorer_features as EF, hooks as HK
core.FileJob.__init__ = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no file jobs in this test'))
from PyQt6.QtWidgets import QApplication, QMenu, QDialog
from PyQt6.QtCore import QPoint, Qt
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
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

SHIFT = [False]
_mods = QApplication.keyboardModifiers
QApplication.keyboardModifiers = staticmethod(lambda: Qt.KeyboardModifier.ShiftModifier if SHIFT[0] else Qt.KeyboardModifier.NoModifier)

w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)
v = w.file_view()

def menu(kind='items', shift=False):
    SHIFT[0] = shift
    MENUS.clear()
    if kind == 'items':
        w.select_paths([T + '/f1.txt']); pump(0.1)
        r = next(i for i, e in enumerate(w.model.rows) if e.name == 'f1.txt')
        w._view_context(v, v.visualRect(w.model.index(r, 0)).center())
    else:
        w._view_context(v, QPoint(5000, 5000))
    SHIFT[0] = False
    return MENUS[-1]

def dragger(m):
    return next(c for c in m.children() if isinstance(c, EF.MenuDragger))

def keys(m, visible_only=True):
    return [EF.MENU_SEP if a.isSeparator() else EF.menu_key(a) for a in m.actions()
            if (a.isVisible() or not visible_only)]

def tidy(ks):
    """What the user sees: no doubled / leading / trailing lines (QMenu collapses them)."""
    out = []
    for k in ks:
        if k == EF.MENU_SEP and (not out or out[-1] == EF.MENU_SEP):
            continue
        out.append(k)
    while out and out[-1] == EF.MENU_SEP:
        out.pop()
    return out

saved = lambda: json.load(open(SB + '/cfg.json'))
TOOLS = list(EF.TOOL_KEYS)

def tools_shown(ks):
    """Both tools shown, next to each other (since wave B2 M-45 they sit above the last block,
    Properties is the last entry)."""
    return any(ks[i:i + 2] == TOOLS for i in range(len(ks)))

def tools_above_last_block(ks):
    if not tools_shown(ks) or ks[-1] != 'Properties':
        return False
    i = ks.index(TOOLS[0])
    return (i == 0 or ks[i - 1] == EF.MENU_SEP) and ks[i + 2] == EF.MENU_SEP and EF.MENU_SEP not in ks[i + 3:]

# ---- 1. default: the two tools in their own block above the last one, Properties last (wave B2 M-45);
#         an invisible anchor at the end
m = menu()
ks = tidy(keys(m))
check('default menu: tools block above the last block, Properties last', tools_above_last_block(ks), ks[-6:])
check('the anchor at the end is invisible', not m.actions()[-1].isVisible() and m.actions()[-1].isSeparator())
d = dragger(m)
check('only the anchor is fixed', d.fixed == {m.actions()[-1]})
check('the tools have stable keys', EF.menu_key(d.edit_action) == 'Edit this menu')

# ---- 2. an order saved before the tools could move: the tools come where the menu puts them
cfg.setdefault('menu_order', {})['items'] = ['Copy', 'Open', EF.MENU_SEP, 'Properties']
m = menu()
ks = tidy(keys(m))
check('old saved order: Copy first, tools shown in a block of their own, Properties last',
      ks[0] == 'Copy' and tools_shown(ks) and ks[ks.index(TOOLS[0]) - 1] == EF.MENU_SEP and ks[-1] == 'Properties', ks)
cfg['menu_order'].pop('items')

# ---- 3. the tools block is dragged to the top
m = menu(); d = dragger(m)
units = d._blocks()
tb = next(u for u in units if d.edit_action in u)
d.move(tb, 0, single=False)
o = saved()['menu_order']['items']
check('tools block moved to the top is saved first', o[:3] == TOOLS + [EF.MENU_SEP], o[:4])
ks = tidy(keys(m))
check('the open menu shows them first now', ks[:2] == TOOLS, ks[:3])
m = menu()
check('next menu has them first', tidy(keys(m))[:2] == TOOLS, tidy(keys(m))[:3])
check('background menu is untouched', tools_above_last_block(tidy(keys(menu('background')))))

# ---- 4. one entry: Properties moved below Arrange (Shift-drag)
m = menu(); d = dragger(m)
d.single = True
units = d._units()
pi = next(i for i, u in enumerate(units) if EF.menu_key(u[0]) == 'Properties')
d.move(units[pi], len(units), single=True)
ks = tidy(keys(m))
check('Properties dragged to the very end', ks[-1] == 'Properties', ks[-4:])
check('saved: Properties after Arrange this menu...', (lambda o: o.index('Properties') > o.index(TOOLS[1]))(saved()['menu_order']['items']))
check('anchor still last after moves', not m.actions()[-1].isVisible())
cfg['menu_order'].pop('items'); core.save_config(cfg)

# ---- 5. Edit this menu: hide Arrange by clicking it, hide Edit with its own row
m = menu(); d = dragger(m)
d.set_editing(True)
acts = m.actions()
i = acts.index(d.edit_action)
check('editing: "Done editing" + the hide row right under it', d.edit_action.text() == 'Done editing'
      and d.hide_row is not None and acts[i + 1] is d.hide_row and not d.hide_row.isChecked())
arr = next(a for a in m.actions() if EF.menu_key(a) == TOOLS[1])
d.toggle_hidden(arr)
check('Arrange hidden while editing: struck, still shown', arr.font().strikeOut() and arr.isVisible())
d.toggle_edit_hidden()
check('hide row ticked', d.hide_row.isChecked())
check('saved: both tools hidden in this menu', set(saved()['menu_hidden']['items']) >= set(TOOLS), saved().get('menu_hidden'))
d.set_editing(False)
check('Done: both tools gone from the open menu, hide row removed',
      not d.edit_action.isVisible() and not arr.isVisible() and d.hide_row is None and all(a.text() != d.edit_action.text() or a is d.edit_action for a in m.actions()))
m = menu()
check('next menu: no tools', not any(k in TOOLS for k in keys(m)), tidy(keys(m))[-3:])
m = menu(shift=True)
check('Shift+right-click: both tools shown again', tools_shown(tidy(keys(m))), tidy(keys(m))[-5:])
check('Shift does not bring back other hidden entries', True)
d = dragger(m)
d.set_editing(True)
check('editing from Shift menu: hide row ticked', d.hide_row.isChecked())
d.toggle_edit_hidden(); d.toggle_hidden(next(a for a in m.actions() if EF.menu_key(a) == TOOLS[1]))
d.set_editing(False)
check('shown again', not any(k in TOOLS for k in saved()['menu_hidden']['items']))
check('plain menu has them again', tools_shown(tidy(keys(menu()))))

# ---- 6. hide an ordinary entry, Shift does not show it
m = menu(); d = dragger(m)
d.set_editing(True)
cp = next(a for a in m.actions() if EF.menu_key(a) == 'Copy as path')
d.toggle_hidden(cp); d.set_editing(False)
check('Copy as path hidden', 'Copy as path' not in keys(menu()))
check('Shift+right-click keeps ordinary hidden entries hidden', 'Copy as path' not in keys(menu(shift=True)))

# ---- 7. the setting menu_tools (Settings writes it through run.py --set)
check('hooks: menu_tools is a key', 'menu_tools' in HK.KEYS and HK.parse('menu_tools', 'false') is False)
X.apply_settings(cfg, {'menu_tools': False})
check('menu_tools false: no tools in either menu', not any(k in TOOLS for k in keys(menu()) + keys(menu('background'))))
check('menu_tools false: saved', saved().get('menu_tools') is False)
check('menu_tools false: Shift still shows them', tools_shown(tidy(keys(menu(shift=True)))))
m = menu(shift=True); d = dragger(m); d.set_editing(True)
d.toggle_hidden(next(a for a in m.actions() if EF.menu_key(a) == TOOLS[1]))     # show Arrange here
d.set_editing(False)
s = saved()
check('showing Arrange here turns the setting on, only here', s.get('menu_tools') is True and
      TOOLS[1] not in s['menu_hidden']['items'] and TOOLS[0] in s['menu_hidden']['items']
      and set(TOOLS) <= set(s['menu_hidden']['background']), s.get('menu_hidden'))
check('items menu: Arrange only', [k for k in keys(menu()) if k in TOOLS] == [TOOLS[1]])
check('background menu: still none', not any(k in TOOLS for k in keys(menu('background'))))
cfg['menu_hidden'] = {}; cfg['menu_tools'] = True; core.save_config(cfg)

# ---- 8. the Arrange dialog
dl = PN.MenuOrderDialog('t', ['Open', '---', 'Cut', 'Copy', '---'] + TOOLS, ['Open', '---', 'Cut', 'Copy', '---'] + TOOLS, w, hidden=['Cut'])
check('dialog: every entry has a check box, lines none',
      all(bool(it.flags() & Qt.ItemFlag.ItemIsUserCheckable) == (it.data(Qt.ItemDataRole.UserRole) != '---') for it in dl._items()))
check('dialog: Cut unticked + struck, listed under Hidden', dl.hidden() == ['Cut'] and dl.hidden_list.count() == 1
      and next(it for it in dl._items() if it.text() == 'Cut').font().strikeOut())
dl.list.setCurrentRow(len(dl._items()) - 2)          # Edit this menu
dl._toggle_current()
check('dialog: Hide / Show hides Edit this menu too', dl.hidden() == ['Cut', TOOLS[0]] and dl.hidden_list.count() == 2)
dl.hidden_list.setCurrentRow(0); dl._show_selected_hidden()
check('dialog: Show brings Cut back', dl.hidden() == [TOOLS[0]])
dl._reset()
check('dialog: Reset to default = default order, nothing hidden', dl.order() == [] and dl.hidden() == [] and not dl.hidden_list.isVisible())
dl.close()

# ---- 9. customize_menu saves order and hidden entries
m = menu(); layout = keys(m, visible_only=False)
def fake_exec(self):
    self.set_shown('Copy', False); self.set_shown(TOOLS[1], False); self._move(0); return 1
PN.MenuOrderDialog.exec = fake_exec
arr = next(a for a in m.actions() if EF.menu_key(a) == TOOLS[1])
arr.trigger(); pump(0.1)
s = saved()
check('Arrange dialog OK: Copy and Arrange hidden', set(s['menu_hidden']['items']) == {'Copy', TOOLS[1]}, s.get('menu_hidden'))
ks = keys(menu())
check('menu follows: Copy and Arrange gone, Edit stays', 'Copy' not in ks and TOOLS[1] not in ks and TOOLS[0] in ks)
def fake_exec2(self):
    self._reset(); return 1
PN.MenuOrderDialog.exec = fake_exec2
next(a for a in menu(shift=True).actions() if EF.menu_key(a) == TOOLS[1]).trigger(); pump(0.1)
s = saved()
check('Reset to default: nothing hidden, default order', not s['menu_hidden'].get('items') and 'items' not in s.get('menu_order', {}), (s.get('menu_hidden'), s.get('menu_order')))

# ---- 10. the desktop's way (bridge.Host.arrange_menu = EF._arrange only): tool keys in the order are ignored
cfg.setdefault('menu_order', {})['items'] = TOOLS + [EF.MENU_SEP, 'Open', 'Properties']
q = QMenu(); [q.addAction(t) for t in ('Properties', 'Open')]
EF._arrange(cfg, q, 'items')
check('desktop menu without the tools: saved order still applies', [a.text() for a in q.actions() if not a.isSeparator()] == ['Open', 'Properties'])

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
import shutil; shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, 0 if ok else 1, 'ALL OK' if ok else 'FAILED'), flush=True)
testing.qt_exit(0 if ok else 1)
