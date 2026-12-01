"""Runs inside nfua_hidden (tests/sandbox.sh; Wave B1 G6, 2026-11-27), in process against MENU.py:

1. Recent Items: a .xbel href holds XML text (a file "a&b" is stored as a&amp;b): the item is listed
   under its real name and opens with xdg-open (its default program), not with the Explorer's launcher;
2. icons: a dark <-> light switch of the left pane changes the icon theme variant (stand-in themes
   "nfuatest-dark" red / "nfuatest" blue): the drawn icon caches (_ICONS, _HOME_ICONS) are dropped, so
   the lists show the new variant (before: the old theme's pixmaps stayed);
3. a nested All Programs folder title shows a literal & (escaped &&, not a mnemonic);
4. a Desktop Action of the jump list runs with its launcher's Terminal and Path;
5. keys: Up with nothing selected takes the last row (before: the first); Right opens the selected
   row's jump list with its first entry selected, Enter in it runs it, Left closes it;
6. power: in a Claude session (any CLAUDE* variable) every power action is refused, also in a dry
   run, no box; otherwise Shut down / Switch user ask in a box of the shell's dark / light look
   (before: a light Fusion box in the dark shell), No runs nothing, Yes runs the command;
   Switch user = the display manager's switch (dm-tool switch-to-greeter) in the arrow submenu.
Power commands are only recorded (the launch function is replaced, dry run on) and a folder of
stand-in power programs is first on PATH: the test proves none of them ever started.
   g6_inner.py MENU.py"""
import html, importlib.util, io, json, os, stat, sys, time, contextlib
from urllib.parse import quote

F = sys.argv[1]
HOME, REAL = os.environ['HOME'], os.environ['REAL_HOME']
assert HOME != REAL and os.environ.get('DISPLAY', ':0').split('.')[0] not in (':0', '')
for k in [k for k in os.environ if k.startswith(('CLAUDE', 'ANTIGRAVITY_', 'AGY_'))]:   # the harness gives none; be sure
    del os.environ[k]
os.environ['NFUA_STARTMENU_DRYRUN'] = '1'
os.environ['QT_NO_XDG_DESKTOP_PORTAL'] = '1'
os.environ['XDG_CURRENT_DESKTOP'] = 'XFCE'
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(info)), flush=True)


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(path, mode)


# ---------------------------------------------------------------- stand-ins (all inside the throwaway HOME)
STAND = os.path.join(HOME, 'g6-standins')
STAND_LOG = os.path.join(HOME, 'g6-standins.log')
for prog in ('systemctl', 'dm-tool', 'loginctl', 'xfce4-session-logout'):
    write(os.path.join(STAND, prog), '#!/bin/sh\necho "%s $*" >> "%s"\n' % (prog, STAND_LOG), 0o755)
os.environ['PATH'] = STAND + os.pathsep + os.environ.get('PATH', '')
APPS = os.path.join(HOME, '.local', 'share', 'applications')
# the Explorer's launcher (a stand-in): the old Recent Items code opened files with it
write(os.path.join(APPS, 'nfua-explorer.desktop'),
      '[Desktop Entry]\nType=Application\nName=File Explorer\nExec=/bin/true --explorer-standin %u\nIcon=folder\n')
WORK = os.path.join(HOME, 'g6-work')
os.makedirs(WORK, exist_ok=True)
write(os.path.join(APPS, 'nfuatest-term.desktop'),
      '[Desktop Entry]\nType=Application\nName=Test Console\nExec=/bin/true --console\nIcon=nfuatest-app\n'
      'Terminal=true\nPath=%s\nActions=newwin;\n\n[Desktop Action newwin]\nName=New Window\n'
      'Exec=/bin/true --new-window\n' % WORK)
CONF = os.path.join(HOME, '.config', 'nfua', 'startmenu', 'config.json')
write(CONF, json.dumps({'pinned': ['nfuatest-term.desktop']}))
# recently-used.xbel the way GLib writes it: the URI keeps & and ' and the XML escapes them
DOCS = os.path.join(HOME, 'g6-docs')
NAMES = ["Tom's a&b report.txt", 'plain.txt', 'x&lt;y.txt']
for i, n in enumerate(NAMES):
    write(os.path.join(DOCS, n), 'doc %d\n' % i)
rows = []
for i, n in enumerate(NAMES):
    uri = 'file://' + quote(os.path.join(DOCS, n), safe="/!$&'()*+,;=:@")
    rows.append('  <bookmark href="%s" added="2026-11-2%dT10:00:00Z" modified="2026-11-2%dT10:00:00Z" '
                'visited="2026-11-2%dT10:00:00Z">\n  </bookmark>' % (html.escape(uri, quote=True), i, i, i))
write(os.path.join(HOME, '.local', 'share', 'recently-used.xbel'),
      '<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0">\n%s\n</xbel>\n' % '\n'.join(rows))

# two stand-in icon themes: the -dark variant draws the test icon red, the light one blue
from PyQt6.QtGui import QColor, QIcon, QImage   # noqa: E402
ICONS = os.path.join(HOME, '.local', 'share', 'icons')
for theme_name, colour in (('nfuatest-dark', '#ff0000'), ('nfuatest', '#0000ff')):
    write(os.path.join(ICONS, theme_name, 'index.theme'),
          '[Icon Theme]\nName=%s\nDirectories=48x48/apps\n\n[48x48/apps]\nSize=48\nType=Scalable\nMinSize=8\n'
          'MaxSize=256\nContext=Applications\n' % theme_name)

# ---------------------------------------------------------------- the module, in process
spec = importlib.util.spec_from_file_location('w7', F)
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
from nfua_common.testing import qt_exit  # noqa: E402
from PyQt6.QtCore import Qt, QTimer                                  # noqa: E402
from PyQt6.QtTest import QTest                                       # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QTreeWidgetItem   # noqa: E402

app = QApplication(['nfua-startmenu'])
for theme_name, colour in (('nfuatest-dark', '#ff0000'), ('nfuatest', '#0000ff')):
    img = QImage(48, 48, QImage.Format.Format_ARGB32)
    img.fill(QColor(colour))
    os.makedirs(os.path.join(ICONS, theme_name, '48x48', 'apps'), exist_ok=True)
    img.save(os.path.join(ICONS, theme_name, '48x48', 'apps', 'nfuatest-app.png'))
QIcon.setThemeSearchPaths([ICONS] + QIcon.themeSearchPaths())
QIcon.setThemeName('nfuatest-dark')
w7.BASE_ICON_THEME = 'nfuatest-dark'
w7.set_look('dark')
w7.set_icon_theme()

runs = []
w7.run = lambda cmd, cwd=None: runs.append((list(cmd), cwd))          # launches are only recorded
menu = w7.StartMenu()

# ---------------------------------------------------------------- 1. Recent Items
got = w7.recent_files()
want = [os.path.join(DOCS, n) for n in reversed(NAMES)]                 # newest first
check('recent files: names with & and \' (XML-escaped in the .xbel) are listed under their real names',
      got == want, got)
rm = menu.recent_menu()
acts = [a for a in rm.actions() if not a.isSeparator() and a.isEnabled()]
check('Recent Items shows every file, & as a literal (&&)',
      [a.text() for a in acts] == [n.replace('&', '&&') for n in reversed(NAMES)], [a.text() for a in acts])
del runs[:]
if acts:
    acts[0].trigger()
check('a Recent Item opens with xdg-open (its default program), not the Explorer\'s launcher',
      runs and runs[0][0] == ['xdg-open', want[0]], runs)
rm.deleteLater()

# M-141: Explorer-recorded nfua_common.recent.record entries honor $XDG_DATA_HOME and show up in Start menu
import pwd as _pwd
from nfua_common import recent as _recent
_real_xbel = os.path.join(_pwd.getpwuid(os.getuid()).pw_dir, '.local', 'share', 'recently-used.xbel')
_real_xbel_before = open(_real_xbel, 'rb').read() if os.path.exists(_real_xbel) else None
_old_xdg_data = os.environ.get('XDG_DATA_HOME')
_m141_xdg = os.path.join(HOME, 'm141-xdg-data')
os.makedirs(_m141_xdg, exist_ok=True)
os.environ['XDG_DATA_HOME'] = _m141_xdg
try:
    _exp_file = os.path.join(DOCS, 'Explorer & Report.pdf')
    write(_exp_file, 'pdf-bytes\n')
    _gone_file = os.path.join(DOCS, 'Removed.txt')
    write(_gone_file, 'gone\n')
    _dir_entry = os.path.join(DOCS, 'SubFolder')
    os.makedirs(_dir_entry, exist_ok=True)
    rec1 = _recent.record(_gone_file, app_name='nfua-explorer', now=1795900000)
    rec2 = _recent.record(_dir_entry, app_name='nfua-explorer', now=1795900010)
    rec3 = _recent.record(_exp_file, app_name='nfua-explorer', now=1795900020)
    os.remove(_gone_file)
    m141_got = w7.recent_files()
    m141_rm = menu.recent_menu()
    m141_acts = [a for a in m141_rm.actions() if not a.isSeparator() and a.isEnabled()]
    check('M-141: Explorer recent.record honors $XDG_DATA_HOME and shows in Start menu recent items (no dirs/missing)',
          rec1 and rec2 and rec3 and m141_got == [os.path.realpath(_exp_file)]
          and [a.text() for a in m141_acts] == ['Explorer && Report.pdf'],
          (rec1, rec2, rec3, m141_got, [a.text() for a in m141_acts]))
    del runs[:]
    if m141_acts:
        m141_acts[0].trigger()
    check('M-141: Explorer-recorded Start menu recent item opens with xdg-open',
          runs == [(['xdg-open', os.path.realpath(_exp_file)], None)], runs)
    m141_rm.deleteLater()
finally:
    if _old_xdg_data is None:
        os.environ.pop('XDG_DATA_HOME', None)
    else:
        os.environ['XDG_DATA_HOME'] = _old_xdg_data
_real_xbel_after = open(_real_xbel, 'rb').read() if os.path.exists(_real_xbel) else None
check('M-141: real home recently-used.xbel untouched', _real_xbel_before == _real_xbel_after)


# ---------------------------------------------------------------- 2. icon caches on dark <-> light
def colour_of(icon):
    pm = icon.pixmap(24, 24)
    c = pm.toImage().pixelColor(pm.width() // 2, pm.height() // 2)
    return 'red' if c.red() > 200 and c.blue() < 60 else 'blue' if c.blue() > 200 and c.red() < 60 else c.name()


def home_row_icon():
    t = menu.trees['home']
    for i in range(t.topLevelItemCount()):
        it = t.topLevelItem(i)
        d = it.data(0, Qt.ItemDataRole.UserRole)
        if d and d[0] == 'app' and d[1]['id'] == 'nfuatest-term.desktop':
            return colour_of(it.icon(0))
    return None


before = (colour_of(w7.fast_icon('nfuatest-app', 24)), colour_of(w7.home_icon('nfuatest-app')), home_row_icon())
check('stand-in: the dark pane draws the test icon from the -dark theme (red)', before == ('red', 'red', 'red'), before)
menu.restyle(None, 'light')
light = (QIcon.themeName(), colour_of(w7.fast_icon('nfuatest-app', 24)), colour_of(w7.home_icon('nfuatest-app')),
         home_row_icon())
check('dark -> light: the light icon theme, every drawn icon cache is new (fast_icon, home_icon, the first page)',
      light == ('nfuatest', 'blue', 'blue', 'blue'), light)
menu.restyle(None, 'dark')
dark = (QIcon.themeName(), colour_of(w7.fast_icon('nfuatest-app', 24)), colour_of(w7.home_icon('nfuatest-app')),
        home_row_icon())
check('light -> dark: back to the -dark variant everywhere', dark == ('nfuatest-dark', 'red', 'red', 'red'), dark)

# ---------------------------------------------------------------- 3. nested folder title
top = QTreeWidgetItem(['Tools'])
top.setData(0, Qt.ItemDataRole.UserRole, ('folder', '/Tools'))
sub = QTreeWidgetItem(top, ['Tools & Kits'])
sub.setData(0, Qt.ItemDataRole.UserRole, ('folder', '/Tools/Tools & Kits'))
leaf = QTreeWidgetItem(sub, ['Test Console'])
leaf.setData(0, Qt.ItemDataRole.UserRole, ('app', menu.apps['nfuatest-term.desktop']))
fm = menu.folder_menu(top)
titles = [a.menu().title() for a in fm.actions() if a.menu() is not None]
check('a nested All Programs folder "Tools & Kits" is titled "Tools && Kits" (a literal &, no mnemonic)',
      titles == ['Tools && Kits'], titles)
fm.deleteLater()

# ---------------------------------------------------------------- 4 + 5. keys and the jump list
menu.popup()
for _ in range(30):
    app.processEvents(); time.sleep(0.02)
home = menu.trees['home']
selectable = [home.topLevelItem(i) for i in range(home.topLevelItemCount())
              if home.topLevelItem(i).flags() & Qt.ItemFlag.ItemIsSelectable]
home.setCurrentItem(None)
QTest.keyClick(menu.search, Qt.Key.Key_Up)
check('Up with nothing selected takes the last row of the list (before: the first)',
      len(selectable) >= 2 and home.currentItem() is selectable[-1],
      (len(selectable), home.currentItem().text(0) if home.currentItem() else None))
home.setCurrentItem(None)
QTest.keyClick(menu.search, Qt.Key.Key_Down)
check('Down with nothing selected takes the first row', home.currentItem() is selectable[0],
      home.currentItem().text(0) if home.currentItem() else None)
row = next(it for it in selectable if it.data(0, Qt.ItemDataRole.UserRole)[1]['id'] == 'nfuatest-term.desktop')
home.setCurrentItem(row)
QTest.keyClick(menu.search, Qt.Key.Key_Right)
for _ in range(15):
    app.processEvents(); time.sleep(0.02)
pop = QApplication.activePopupWidget()
check('Right opens the selected row\'s jump list with its first entry selected',
      isinstance(pop, QMenu) and pop is not menu and pop.activeAction() is not None
      and pop.activeAction().text() == 'New Window', (type(pop).__name__, pop.activeAction().text()
                                                      if isinstance(pop, QMenu) and pop.activeAction() else None))
if isinstance(pop, QMenu) and pop is not menu:
    QTest.keyClick(pop, Qt.Key.Key_Left)
    for _ in range(15):
        app.processEvents(); time.sleep(0.02)
check('Left closes the jump list again, the row stays selected',
      QApplication.activePopupWidget() is not pop and home.currentItem() is row,
      type(QApplication.activePopupWidget()).__name__)
del runs[:]
QTest.keyClick(menu.search, Qt.Key.Key_Right)
for _ in range(15):
    app.processEvents(); time.sleep(0.02)
pop = QApplication.activePopupWidget()
if isinstance(pop, QMenu) and pop is not menu:
    QTest.keyClick(pop, Qt.Key.Key_Return)
    for _ in range(15):
        app.processEvents(); time.sleep(0.02)
check('Enter in the jump list runs the Desktop Action with its launcher\'s Terminal and Path',
      runs == [(['xfce4-terminal', '-x', '/bin/true', '--new-window'], WORK)], runs)
a = menu.apps['nfuatest-term.desktop']
act = w7.action_app(a, '/bin/true --x') if hasattr(w7, 'action_app') else {}
check('action_app: the action\'s Exec, the launcher\'s Terminal / Path / id',
      act == {'exec': '/bin/true --x', 'terminal': True, 'path': WORK, 'id': 'nfuatest-term.desktop'}, act)
menu.hide()
app.processEvents()


# ---------------------------------------------------------------- 6. power
def lum(c):
    return (0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF())


seen = {}


def answer(button):
    def go():
        box = getattr(menu, 'confirm', None) or QApplication.activeModalWidget()
        if box is None:
            seen['box'] = None
            return
        img = box.grab().toImage()
        lbl = next((w for w in box.findChildren(QLabel) if 'now?' in w.text()), None)
        limg = lbl.grab().toImage() if lbl is not None else None
        texts = [limg.pixelColor(x, y) for x in range(limg.width()) for y in range(limg.height())] if limg else []
        seen['box'] = {'title': box.windowTitle(), 'text': lbl.text() if lbl else None,
                       'info': box.informativeText(),
                       'btn_icons': [not b.icon().isNull() for b in box.buttons()],
                       'bg': lum(img.pixelColor(2, 2)), 'ink_max': max((lum(c) for c in texts), default=None),
                       'ink_min': min((lum(c) for c in texts), default=None)}
        b = box.button(box.StandardButton.Yes if button == 'yes' else box.StandardButton.No)
        b.click()
    return go


def press(key, button, mode, gated=None):
    seen.clear()
    del runs[:]
    menu.restyle(None, mode)
    if gated:
        os.environ[gated] = '1'
    w7.CONFIRM_DRYRUN = True
    QTimer.singleShot(400, answer(button))
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            menu.power_do(key)
    finally:
        if gated:
            os.environ.pop(gated, None)
    for _ in range(30):                 # let the timer fire when no box was opened
        app.processEvents(); time.sleep(0.02)
    return list(runs), seen.get('box'), err.getvalue()


for marker in ('CLAUDE_G6_TEST', 'ANTIGRAVITY_G6_TEST', 'AGY_G6_TEST'):
    for key in ('shutdown', 'restart', 'logoff', 'switch', 'sleep', 'lock'):
        r, box, err = press(key, 'yes', 'dark', gated=marker) if key in getattr(w7, 'POWER', {}) else ([None], None, '')
        check('agent session (%s): %s refused, no box, nothing run, said on stderr' % (marker, key),
              r == [] and box is None and 'REFUSED' in err, (r, box, err[-200:]))
r, box, err = press('shutdown', 'no', 'dark')
check('dark shell: Shut down asks in a dark box (dark background, light text) titled "Shut down"',
      box is not None and box['title'] == 'Shut down' and box['text'] == 'Shut down now?' and box['bg'] < 0.25
      and box['ink_max'] is not None and box['ink_max'] > 0.8 and not any(box['btn_icons']), box)
check('No: nothing runs', r == [], r)
r, box, err = press('logoff', 'no', 'dark')
check('M-111 Log off now? box: concise info copy, no stock button icons, dark themed',
      box is not None and box['title'] == 'Log off' and box['text'] == 'Log off now?'
      and bool(box['info']) and not any(box['btn_icons']) and box['bg'] < 0.25, box)
r, box, err = press('shutdown', 'yes', 'light')
check('light shell: a light box with dark text; Yes runs systemctl poweroff',
      box is not None and box['bg'] > 0.75 and box['ink_min'] is not None and box['ink_min'] < 0.2
      and not any(box['btn_icons']) and r == [(['systemctl', 'poweroff'], None)], (box, r))
pm = menu.power_menu()
labels = [a.text() for a in pm.actions()]
check('the arrow submenu lists Switch user first (the main button restart / shutdown not repeated)',
      labels[:1] == ['Switch user'] and menu.shut.text() not in labels, labels)
sw = next((a for a in pm.actions() if a.text() == 'Switch user'), None)
seen.clear(); del runs[:]
menu.restyle(None, 'dark')
QTimer.singleShot(400, answer('yes'))
if sw is not None:
    sw.trigger()
for _ in range(30):
    app.processEvents(); time.sleep(0.02)
box = seen.get('box')
check('Switch user asks the same way ("Switch user now?", dark box) and then runs dm-tool switch-to-greeter',
      box is not None and box['title'] == 'Switch user' and box['text'] == 'Switch user now?' and box['bg'] < 0.25
      and runs == [(['dm-tool', 'switch-to-greeter'], None)], (box, runs))
pm.deleteLater()
check('power_refused: CLAUDE*, ANTIGRAVITY_*, AGY_* refuse, none = allowed',
      hasattr(w7, 'power_refused')
      and bool(w7.power_refused({'CLAUDE_X': '1'}))
      and bool(w7.power_refused({'ANTIGRAVITY_AGENT': '1'}))
      and bool(w7.power_refused({'AGY_ACCOUNT': '1'}))
      and not w7.power_refused({'HOME': '/x'}))
check('no stand-in power program ever started (dry run + recorded launches)', not os.path.exists(STAND_LOG),
      open(STAND_LOG).read() if os.path.exists(STAND_LOG) else '')
check('the user\'s real config was not touched (throwaway HOME)', CONF.startswith(HOME + '/') and HOME != REAL)
menu.deleteLater()
app.processEvents()
print(f'{ok} passed, {bad} failed')
qt_exit(1 if bad else 0)
