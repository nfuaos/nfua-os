"""Network sharing hook (sharinghook.py): "Give access to" before Send to for one folder, and the
Sharing tab (General | Sharing) in a folder's Properties, only while win10sharing is INSTALLED
(its launcher in an applications folder) and its hook loads with API 1.  Stand-in hooks: a good
one, a broken one, one with another API, one whose add_menu fails; then the real
win10sharing/explorer_hook.py next to this app when it is there (only built, nothing clicked: no
win10sharing process is started).  Offscreen, throwaway HOME; the Desktop's Host is checked too.
Pictures of the menu and the tab in both looks go to $SHARING_SHOTS when that is set.
    python3 tests/sharing_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, traceback, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10share-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share/applications', '.config', '.cache', 'files/Music', 'files/Other', 'share'):
    os.makedirs(H + '/' + d if not d.startswith('share') else SB + '/' + d)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_DATA_DIRS=SB + '/share', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER=SB + '/s.sock', WIN10DESKTOP_FENCE=SB, NFUA_DESKTOP_FENCE=SB)
F = os.path.realpath(H + '/files')
open(F + '/song.mp3', 'w').write('x'); os.symlink(F + '/Music', F + '/MusicLink')
LAUNCHER = H + '/.local/share/applications/win10sharing.desktop'
CALLS = SB + '/hook-calls.txt'
GOOD = '''API = 1
from PyQt6.QtWidgets import QLabel
def add_menu(menu, path, parent=None):
    open(%(log)r, 'a').write('add_menu ' + path + '\\n')
    sub = menu.addMenu("Give access to"); sub.addAction("Remove access"); sub.addAction("Specific people..."); return sub
def sharing_page(path, parent=None):
    open(%(log)r, 'a').write('sharing_page ' + path + '\\n')
    w = QLabel("Network File and Folder Sharing (stand-in)", parent); w.setObjectName("standin_page"); return w
''' % {'log': CALLS}
HOOKS = {'good': GOOD, 'broken': 'raise RuntimeError("broken sharing install")\n',
         'api2': GOOD.replace('API = 1', 'API = 2'),
         'failing': GOOD.replace('    open(%r, \'a\').write(\'add_menu \' + path + \'\\n\')' % CALLS, '    raise OSError("add_menu failed")')}
for name, text in HOOKS.items():
    open(SB + '/hook-%s.py' % name, 'w').write(text)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
json.dump({"pins": [F], "view": "details"}, open(SB + '/cfg.json', 'w'))
import core, widgets as W, explorer as X, sharinghook as SH, look
from PyQt6.QtWidgets import QApplication, QMenu, QTabWidget
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
errs = []
def hook_exc(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook_exc
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.002)
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)
menus = []
QMenu.exec = lambda self, *a, **k: menus.append(self)
props = []
W.PropertiesDialog.exec = lambda self: (props.append(self), 0)[-1]
def use(name, installed=True):
    SH.reset()
    os.environ['NFUA_EXPLORER_SHARING_HOOK'] = SB + '/hook-%s.py' % name if name else SB + '/no-such-hook.py'
    if installed: open(LAUNCHER, 'w').write('[Desktop Entry]\nType=Application\nName=Sharing\nExec=true\n')
    elif os.path.exists(LAUNCHER): os.remove(LAUNCHER)
def calls(): return open(CALLS).read().splitlines() if os.path.exists(CALLS) else []
w = X.ExplorerWindow(cfg, ('dir', F)); w.resize(1000, 600); w.show(); pump(1.0)
def item_menu(names, host=None):
    host = host or w
    host.select_paths([F + '/' + n for n in names]); pump(0.2)
    v = host.file_view(); idx = v.currentIndex() if v.currentIndex().isValid() else v.selectedIndexes()[0]
    del menus[:]; host._view_context(v, v.visualRect(idx).center()); pump(0.1)
    return menus[-1]
def texts(m): return [a.text() for a in m.actions() if not a.isSeparator()]
def tabs_of(paths, host=None):
    del props[:]; (host or w).show_properties(paths); pump(0.2)
    d = props[-1]; t = d.tabs
    r = [t.tabText(i) for i in range(t.count())] if t is not None else None
    d.close(); return r

# ---------------------------------------------------------------- not installed: nothing, even with a hook file
use('good', installed=False)
check('not installed (no win10sharing launcher): no "Give access to"', 'Give access to' not in texts(item_menu(['Music'])))
check('... and Properties of a folder stays one page (no tabs)', tabs_of([F + '/Music']) is None)
check('... and the hook was never even loaded', calls() == [] and SH.hook() is None)

# installing win10sharing while the Explorer runs: picked up without a restart
os.environ['NFUA_EXPLORER_SHARING_HOOK'] = SB + '/hook-good.py'
open(LAUNCHER, 'w').write('[Desktop Entry]\nType=Application\nName=Sharing\nExec=true\n')
check('installed while the Explorer runs: the next menu has "Give access to" (no restart)', 'Give access to' in texts(item_menu(['Music'])))
# ---------------------------------------------------------------- installed + good hook
use('good')
t = texts(item_menu(['Music']))
check('installed: one folder\'s menu has "Give access to", right before Send to',
      'Give access to' in t and t.index('Give access to') == t.index('Send to') - 1, t)
sub = next(a.menu() for a in menu_actions(menus[-1]) if a.text() == 'Give access to') if False else \
    next(a.menu() for a in menus[-1].actions() if a.text() == 'Give access to')
check('... with the hook\'s entries (Remove access, Specific people...)', [a.text() for a in sub.actions()] == ['Remove access', 'Specific people...'])
check('... the hook got the folder\'s path', calls()[-1] == 'add_menu ' + F + '/Music', calls())
check('a file: no "Give access to"', 'Give access to' not in texts(item_menu(['song.mp3'])))
check('two folders: no "Give access to"', 'Give access to' not in texts(item_menu(['Music', 'Other'])))
check('a link to a folder: no "Give access to"', 'Give access to' not in texts(item_menu(['MusicLink'])))
check('Properties of a folder: tabs General | Sharing', tabs_of([F + '/Music']) == ['General', 'Sharing'])
check('... the Sharing tab is the hook\'s page for that folder', props[-1].sharing_page.objectName() == 'standin_page' and calls()[-1] == 'sharing_page ' + F + '/Music')
check('Properties of a file, of two folders, of a link: one page, no tabs',
      tabs_of([F + '/song.mp3']) is None and tabs_of([F + '/Music', F + '/Other']) is None and tabs_of([F + '/MusicLink']) is None)
check('the root folder never gets a Sharing tab', SH.sharing_page('/') is None)

# ---------------------------------------------------------------- broken installs never break anything
for name, why in (('broken', 'raises when loaded'), ('api2', 'has another API'), ('', 'is missing')):
    use(name)
    t = texts(item_menu(['Music']))
    check('a hook that %s: no item, the menu is whole (Send to there), no tab' % why,
          'Give access to' not in t and 'Send to' in t and tabs_of([F + '/Music']) is None, t)
use('failing')
t = texts(item_menu(['Music']))
check('a hook whose add_menu fails: the menu is still built', 'Send to' in t and 'Properties' in t, t)

# ---------------------------------------------------------------- the Desktop (its Host builds the same menu and Properties)
DESK = os.path.join(REAL_HOME, 'Claude', 'nfua-desktop')
if os.path.isfile(DESK + '/bridge.py'):
    sys.path.insert(0, DESK)
    import bridge
    use('good')
    host = bridge.Host(cfg, F); pump(0.5)
    dm = item_menu(['Music'], host)
    check('Desktop: a folder icon\'s menu has "Give access to" before Send to (after its tidy-up)',
          isinstance(dm, bridge.DesktopMenu) and texts(dm).index('Give access to') == texts(dm).index('Send to') - 1, texts(dm))
    check('Desktop: Properties of a folder has General | Sharing', tabs_of([F + '/Music'], host) == ['General', 'Sharing'])
    if host in X.WINDOWS: X.WINDOWS.remove(host)
    host.close()

# ---------------------------------------------------------------- the real hook (built only; nothing clicked)
REAL = os.path.join(REAL_HOME, 'Claude', 'nfua-sharing', 'explorer_hook.py')
if os.path.isfile(REAL):
    SH.reset(); os.environ['NFUA_EXPLORER_SHARING_HOOK'] = REAL
    open(LAUNCHER, 'w').write('[Desktop Entry]\nType=Application\nName=Sharing\nExec=true\n')
    check('the real win10sharing hook loads (API 1)', SH.hook() is not None and SH.hook().API == 1)
    m = item_menu(['Music']); sub = next((a.menu() for a in m.actions() if a.text() == 'Give access to'), None)
    check('real hook: "Give access to" > Remove access / Specific people...', sub is not None
          and [a.text() for a in sub.actions()] == ['Remove access', 'Specific people...'], [a.text() for a in sub.actions()] if sub else None)
    check('real hook: Properties of a folder has General | Sharing', tabs_of([F + '/Music']) == ['General', 'Sharing'])
    shots = os.environ.get('SHARING_SHOTS')
    if shots:
        os.makedirs(shots, exist_ok=True)
        for mode in ('dark', 'light'):
            look.apply(mode); pump(0.2)
            m = item_menu(['Music']); m.popup(w.mapToGlobal(w.rect().center())); pump(0.3)
            m.grab().save('%s/menu-%s.png' % (shots, mode))
            sub = next(a.menu() for a in m.actions() if a.text() == 'Give access to'); sub.popup(w.mapToGlobal(w.rect().center())); pump(0.3)
            sub.grab().save('%s/submenu-%s.png' % (shots, mode)); sub.close(); m.close()
            W.PropertiesDialog.exec = lambda self: (self.show(), self.tabs.setCurrentIndex(1), pump(0.5),
                                                    self.grab().save('%s/sharing-tab-%s.png' % (shots, mode)),
                                                    self.tabs.setCurrentIndex(0), pump(0.3),
                                                    self.grab().save('%s/general-tab-%s.png' % (shots, mode)), self.close(), 0)[-1]
            w.show_properties([F + '/Music']); pump(0.2)
        look.apply('dark')
        print('pictures in', shots)
else:
    print('SKIP the real hook: no win10sharing/explorer_hook.py next to this app')

w.close(); pump(0.2)
check('no exception', not errs, errs[:1])
shutil.rmtree(SB, ignore_errors=True)
for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
os._exit(0 if ok else 1)
