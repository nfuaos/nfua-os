"""Send to > Start menu (pin): the entry is in the Send to menu of files, folders, programs and
.desktop launchers; it runs the pin command of the settings once per selected item; a missing
or failing command gives the error box and nothing else.  Offscreen in a throwaway HOME with a
STAND-IN pin command (a script that writes the paths it gets into a file): the real Start menu
is never called and none of its files is read or written.
    python3 tests/startpin_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, traceback, stat
SB = tempfile.mkdtemp(prefix='w10pin-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-pin')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
T = os.path.realpath(H + '/files'); os.makedirs(T + '/folder')
open(T + '/notes.txt', 'w').close()
open(T + '/tool.sh', 'w').write('#!/bin/sh\n'); os.chmod(T + '/tool.sh', 0o755)
open(T + '/app.desktop', 'w').write('[Desktop Entry]\nType=Application\nName=App\nExec=true\n')
LOG = SB + '/pinned.txt'
PIN = SB + '/standin-pin.sh'                              # the stand-in: logs its last word; "refuse" in the name = fails
open(PIN, 'w').write('#!/bin/sh\n[ "$1" = --pin ] || exit 9\ncase "$2" in *refuse*) echo "stand-in: will not pin $2"; exit 3;; esac\n'
                     'printf "%%s\\n" "$2" >> "%s"\n' % LOG)
os.chmod(PIN, 0o755)
import core, widgets as W, explorer as X
def no_jobs(*a, **k): raise RuntimeError('file job in a menu-only test')
core.FileJob.__init__ = no_jobs
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox
json.dump({"pins": [T], "view": "details", "start_pin_command": [PIN, "--pin"]}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.002)
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)
menus = []; boxes = []
def menu_exec(self, *a, **k): menus.append(self); return None          # no menu is shown, it is only kept
def box_exec(self, *a, **k): boxes.append(self.text()); return 0       # error boxes: text kept, nothing pressed
QMenu.exec = menu_exec; QMessageBox.exec = box_exec
pinned = lambda: open(LOG).read().splitlines() if os.path.exists(LOG) else []

DEF = core.DEFAULTS['start_pin_command']
check('the default command is the Start menu\'s own launcher with --pin', DEF[-1] == '--pin' and 'startmenu' in ' '.join(DEF), DEF)
check('core.start_pin_command gives the words of the settings', core.start_pin_command(cfg) == [PIN, '--pin'], core.start_pin_command(cfg))
check('"~" in it means the home folder', core.start_pin_command({'start_pin_command': ['~/x', '--pin']}) == [H + '/x', '--pin'])
check('a setting that is not a list of words gives no command', core.start_pin_command({'start_pin_command': 'rm -rf'}) == []
      and core.start_pin_command({'start_pin_command': []}) == [] and core.start_pin_command({'start_pin_command': ['a', 3]}) == [])

w = X.ExplorerWindow(cfg, ('dir', T)); w.resize(1000, 600); w.show(); pump(1.2)
def send_menu(names):
    """The Send to submenu of the item menu for these names (built as a right click builds it)."""
    w.select_paths([T + '/' + n for n in names]); pump(0.2)
    v = w.file_view(); idx = v.currentIndex() if v.currentIndex().isValid() else v.selectedIndexes()[0]
    del menus[:]; w._view_context(v, v.visualRect(idx).center()); pump(0.1)
    for a in menus[-1].actions():
        if a.menu() is not None and a.text() == 'Send to':
            return a.menu()
def entry(sub): return next((a for a in sub.actions() if a.text() == 'Start menu (pin)'), None) if sub else None

for name in ('notes.txt', 'folder', 'tool.sh', 'app.desktop'):
    a = entry(send_menu([name]))
    check('Send to of %s has "Start menu (pin)", enabled, with the Start icon' % name,
          a is not None and a.isEnabled() and not a.icon().pixmap(16, 16).isNull())
    if a is not None: a.trigger(); pump(0.1)
check('each was handed to the pin command, full path, once', pinned() == [T + '/' + n for n in ('notes.txt', 'folder', 'tool.sh', 'app.desktop')], pinned())
check('no error box', boxes == [], boxes)
texts = [a.text() for a in send_menu(['notes.txt']).actions()]
check('it sits right after "Desktop (create shortcut)"', texts.index('Start menu (pin)') == texts.index('Desktop (create shortcut)') + 1, texts)

os.remove(LOG)
entry(send_menu(['app.desktop', 'folder', 'notes.txt'])).trigger(); pump(0.1)
check('three selected: three calls, one item each', sorted(pinned()) == sorted(T + '/' + n for n in ('app.desktop', 'folder', 'notes.txt')), pinned())

# ---- the command fails for one item: error box with what it said, the rest is not tried
os.remove(LOG); open(T + '/a refuse me.txt', 'w').close(); open(T + '/zz last.txt', 'w').close(); w.refresh() if hasattr(w, 'refresh') else None; pump(1.0)
r = w.pin_to_start([T + '/a refuse me.txt', T + '/zz last.txt'])
check('a failing command: error box names the item and says what the command said',
      r is False and len(boxes) == 1 and 'a refuse me.txt' in boxes[0] and 'stand-in: will not pin' in boxes[0], boxes)
check('nothing else is done after the failure', pinned() == [], pinned())

# ---- the command is missing / not set
del boxes[:]; cfg['start_pin_command'] = [SB + '/no-such-command', '--pin']
r = w.pin_to_start([T + '/notes.txt'])
check('a missing command: the error box, nothing pinned', r is False and len(boxes) == 1 and 'could not be run' in boxes[0] and pinned() == [], boxes)
del boxes[:]; cfg['start_pin_command'] = None
r = w.pin_to_start([T + '/notes.txt'])
check('no command set: the error box', r is False and len(boxes) == 1 and 'start_pin_command' in boxes[0], boxes)
del boxes[:]; cfg['start_pin_command'] = ['/bin/sh', '-c', 'exit 5', 'x']
r = w.pin_to_start([T + '/notes.txt'])
check('a command that fails without a word: the box gives the exit code', r is False and 'exit code 5' in boxes[0], boxes)
check('the Explorer created nothing in the folder or the home', sorted(os.listdir(T)) == sorted(['folder', 'notes.txt', 'tool.sh', 'app.desktop', 'a refuse me.txt', 'zz last.txt'])
      and not os.path.exists(H + '/.config/win7startmenu') and not os.path.exists(H + '/Desktop'), os.listdir(T))
check('no exception', not errs, errs[:1])
shutil.rmtree(SB, ignore_errors=True)
for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
os._exit(0 if ok else 1)
