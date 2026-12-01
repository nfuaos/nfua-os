"""Folder Options: the dialog (General / View / Search), View > Options, and
"run.py --options [general|view|search]" through a running Explorer and on its own.
Part 1 in this process, part 2 with real Explorer processes; all offscreen, in a throwaway
HOME with its own config and socket: nothing here reaches the real Explorer or the screen.
No question box is shown: the one of Reset Folders is answered by the test.
    python3 tests/options_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, traceback, subprocess, atexit
SB = tempfile.mkdtemp(prefix='w10opt-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'files/a', 'files/b'): os.makedirs(H + '/' + d)
T = os.path.realpath(H + '/files')
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
CFGF, SOCK = SB + '/cfg.json', SB + '/server.sock'
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SOCK, NFUA_EXPLORER_FENCE=T)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
json.dump({"pins": [T], "view": "details", "address_history": [T + '/a', T + '/b'],
           "folders": {T + '/a': {"view": "icons"}}}, open(CFGF, 'w'))
import core, widgets as W, explorer as X, options as OPT, hooks as HK
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox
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
menus = []; questions = []
def menu_exec(self, *a, **k): menus.append(self); return None
QMenu.exec = menu_exec
def question(*a, **k): questions.append(a[2] if len(a) > 2 else ''); return QMessageBox.StandardButton.Yes
QMessageBox.question = staticmethod(question)
saved = lambda: json.load(open(CFGF))

# ---------------------------------------------------------------- tab names
check('tab_of: names, any case, numbers, empty = general',
      [OPT.tab_of(x) for x in ('general', 'VIEW', 'Search', '1', '3', '', None)] == ['general', 'view', 'search', 'general', 'search', 'general', 'general'])
check('tab_of: unknown words and numbers give None', [OPT.tab_of(x) for x in ('colors', '0', '4', 'view;rm')] == [None] * 4)
check('every key on the dialog is an outside-hook key', all(k in HK.KEYS for k in OPT.GENERAL_KEYS + OPT.VIEW_KEYS + OPT.SEARCH_KEYS))

# ---------------------------------------------------------------- the dialog in an Explorer
w = X.ExplorerWindow(cfg, ('dir', T)); w.resize(1000, 600); w.show(); X.WINDOWS.append(w) if w not in X.WINDOWS else None; pump(1.0)
del menus[:]; w.tab_menu('View', w.mapToGlobal(w.rect().center())); pump(0.1)
opt = next((a for a in menus[-1].actions() if a.text() == 'Options'), None) if menus else None
check('View tab menu has "Options"', opt is not None and opt.isEnabled())
opt.trigger(); pump(0.3)
d = X.OPTIONS[0]
check('it opens Folder Options on the View tab', d is not None and d.isVisible() and d.windowTitle() == 'Folder Options' and d.tab() == 'view')
check('three tabs: General, View, Search', [d.tabs.tabText(i) for i in range(d.tabs.count())] == ['General', 'View', 'Search'])
check('from a window: Apply to Folders and Reset Folders are on', d.apply_folders_btn.isEnabled() and d.reset_folders_btn.isEnabled())
v = d.values()
check('it shows the values in force', v['show_hidden'] is False and v['show_ext'] is True and v['nav_visible'] is True
      and v['index_search'] is True and v['confirm_trash'] is True, v)
check('"Hide extensions" is unticked while extensions are shown', d.boxes['show_ext'][0].checkState(0) == Qt.CheckState.Unchecked)
check('"Don\'t use the index" is unticked while the index is used', not d.boxes['index_search'][0].isChecked())
check('nothing changed: Apply is off', not d.apply_btn.isEnabled())

# hidden files: the two rows act as radio buttons
d.hidden_radio[True].click(); pump(0.05)
check('choosing "Show hidden files" (a radio button in the row) clears "Don\'t show"', not d.hidden_radio[False].isChecked()
      and d.values()['show_hidden'] is True and d.apply_btn.isEnabled())
d.boxes['show_ext'][0].setCheckState(0, Qt.CheckState.Checked); pump(0.05)
check('changes: exactly the two keys', d.changes() == {'show_hidden': True, 'show_ext': False}, d.changes())
check('nothing applied before Apply', cfg['show_hidden'] is False and cfg['show_ext'] is True)
d.apply_btn.click(); pump(0.3)
check('Apply: in force and saved', cfg['show_hidden'] is True and cfg['show_ext'] is False
      and saved().get('show_hidden') is True and saved().get('show_ext') is False)
check('Apply is off again; the dialog stays open', not d.apply_btn.isEnabled() and d.isVisible())

# a change from elsewhere while the dialog is open
d.boxes['folders_first'][0].setCheckState(0, Qt.CheckState.Unchecked); pump(0.05)   # pending here
X.apply_settings(cfg, {'show_hidden': False, 'folders_first': True}); pump(0.2)       # e.g. Ctrl+H, run.py --set
check('a change elsewhere shows in the open dialog', d.values()['show_hidden'] is False)
check('a pending change made here is kept', d.values()['folders_first'] is False and d.changes() == {'folders_first': False}, d.changes())
d.restore_defaults(OPT.VIEW_KEYS); pump(0.05)
check('Restore Defaults (View): every View key back to its default',
      all(d.values()[k] == HK.KEYS[k].default for k in OPT.VIEW_KEYS), d.values())
check('... which differs from what is in force only in show_ext', d.changes() == {'show_ext': True}, d.changes())

# Search and General tabs, OK
d.show_tab('search'); d.boxes['index_search'][0].setChecked(True)
d.show_tab('general'); d.boxes['autoscroll'][0].setChecked(False); pump(0.05)
d.ok.click(); pump(0.3)
check('OK applies and closes', cfg['show_ext'] is True and cfg['index_search'] is False and cfg['autoscroll'] is False
      and saved().get('index_search') is False and X.OPTIONS[0] is None)

# Cancel
d = X.show_options(cfg, 'general', w); pump(0.2)
d.boxes['confirm_trash'][0].setChecked(False); d.cancel.click(); pump(0.2)
check('Cancel changes nothing', cfg.get('confirm_trash', True) is True and X.OPTIONS[0] is None)

# the buttons that act at once
d = X.show_options(cfg, 'general', w); pump(0.2)
d.clear_btn.click(); pump(0.1)
check('Clear (history): the address history is empty and saved', cfg['address_history'] == [] and saved().get('address_history') == [])
d.show_tab('view'); d.reset_folders_btn.click(); pump(0.3)
check('Reset Folders asks first, then forgets every folder\'s own view', len(questions) == 1 and cfg['folders'] == {} and saved().get('folders') == {})

# one dialog: a second request brings it forward on the asked tab
d2 = X.show_options(cfg, 'search'); pump(0.1)
check('one dialog: a second request reuses it and switches tab', d2 is d and d.tab() == 'search')
check('the socket command opens it too, and says which tab', X.command(cfg, None, 'PROPS:OPTIONS\tview') == 'OK OPTIONS view')
pump(0.2)
check('... same dialog, now on View', X.OPTIONS[0] is d and d.tab() == 'view')
check('an unknown tab is refused', X.command(cfg, None, 'PROPS:OPTIONS\tcolors').startswith('ERR unknown tab'))
check('status shows the open dialog and its tab', X.hook_state()['options_dialog'] == 'view')
d.reject(); pump(0.2)
check('closed: status says none', X.hook_state()['options_dialog'] is None)

# opened from outside with no window: Apply to Folders has no folder to take; the process ends with the dialog
X.WINDOWS.remove(w); w.hide()
quits = []; orig_quit = app.quit; app.quit = lambda: quits.append(1)
X.ONESHOT[0] = True
d = X.show_options(cfg, 'general'); pump(0.2)
check('from outside: Apply to Folders is off, Reset Folders on', not d.apply_folders_btn.isEnabled() and d.reset_folders_btn.isEnabled())
X.maybe_quit(); pump(0.1)
check('no window, dialog open: the process stays', quits == [])
d.reject(); pump(0.3)
check('dialog closed, no window: the process ends (not resident)', quits == [1])
X.ONESHOT[0] = False
d = X.show_options(cfg, 'general'); pump(0.2); quits.clear(); d.reject(); pump(0.3)
check('in the resident Explorer the process stays after the dialog', quits == [])
app.quit = orig_quit
check('no exceptions in part 1', errs == [], errs[:1])

# ---------------------------------------------------------------- part 2: run.py --options, real processes
RUN = [sys.executable, ROOT + '/run.py']
PROCS = []
def start(*a):
    p = subprocess.Popen(RUN + list(a), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True); PROCS.append(p); return p
def run(*a, t=30):
    t0 = time.time(); p = subprocess.run(RUN + list(a), capture_output=True, text=True, timeout=t)
    return p.returncode, p.stdout.strip(), p.stderr.strip(), time.time() - t0
def status():
    rc, out, err, _ = run('--status'); return json.loads(out or '{}')
def wait(cond, t=20):
    end = time.time() + t
    while time.time() < end:
        if cond(): return True
        time.sleep(0.05)
    return False
def cleanup():
    for p in PROCS:
        if p.poll() is None:
            try: p.kill()
            except OSError: pass
    shutil.rmtree(SB, ignore_errors=True)
atexit.register(cleanup)

st = status()
check('stopped status has options_dialog: null', st.get('running') is False and 'options_dialog' in st and st['options_dialog'] is None)
for bad in (['--options', 'colors'], ['--options', 'view', 'search'], ['--options', '']):
    rc, out, err, dt = run(*bad)
    check('usage error %r: exit 2, says why, starts nothing' % bad[1:], rc == 2 and 'nfua-explorer:' in err and status().get('running') is False, (rc, err))

# no Explorer: this process becomes it, with the dialog only
p = start('--options', 'view')
check('no Explorer: --options view starts one showing only the dialog',
      wait(lambda: status().get('options_dialog') == 'view'), p.stderr.read() if p.poll() is not None else '')
st = status()
check('... it is the instance (pid, lock), no window', st.get('pid') == p.pid and st.get('windows') == [])
check('... and the command waits while the dialog is open', p.poll() is None)
rc, out, err, dt = run('--options', 'search')
check('a second --options goes to it: exit 0, quick, same process, Search tab', rc == 0 and dt < 3 and p.poll() is None
      and wait(lambda: status().get('options_dialog') == 'search'), (rc, err, dt))
rc, out, err, dt = run('--options')
check('no tab = General', rc == 0 and wait(lambda: status().get('options_dialog') == 'general'), (rc, err))
rc, out, err, dt = run('--quit')
check('--quit closes the dialog and the process ends, exit 0', rc == 0 and wait(lambda: p.poll() is not None) and p.returncode == 0,
      (rc, err, p.returncode))
check('nothing runs afterwards', wait(lambda: status().get('running') is False))

# a resident Explorer with a window: the dialog joins it
b = start('--background')
check('background Explorer up', wait(lambda: status().get('running') is True))
rc, out, err, dt = run(T + '/a')
rc, out, err, dt = run('--options', 'Search')
st = status()
check('running Explorer: exit 0 at once, its dialog on Search, the window stays', rc == 0 and dt < 3
      and wait(lambda: status().get('options_dialog') == 'search') and len(status()['windows']) == 1 and status()['pid'] == b.pid, (rc, err, dt, st))
rc, out, err, dt = run('--set', 'show_hidden', 'true')
check('a --set while it is open is fine', rc == 0, err)
rc, out, err, dt = run('--quit')
check('--quit ends it with dialog and window', rc == 0 and wait(lambda: b.poll() is not None), (rc, err))

print('%s: %d checks, %d failed' % ('OK' if ok else 'FAILED', count, len(failed)))
for f in failed: print('  FAIL', f)
cleanup()
testing.qt_exit(0 if ok else 1)
