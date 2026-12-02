"""Outside hooks: run.py --status / --get / --set / --copy / --cut / --paste and
copydialog.py set / get.  Offscreen, throwaway HOME, every file job fenced to it.
    python3 tests/hooks_test.py        (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, shutil, traceback, subprocess
SB = tempfile.mkdtemp(prefix='w10hook-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
T = os.path.realpath(H + '/files')
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FENCE=T)
for k in ('DISPLAY', 'QT_SCREEN_SCALE_FACTORS', 'SESSION_MANAGER'): os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for d in ('a', 'b', 'c'): os.makedirs(T + '/' + d)
for n in ('f1.txt', 'f2.txt', '.secret'): open(T + '/' + n, 'w').write('hello ' + n)
CFGF = SB + '/cfg.json'
json.dump({"pins": [T], "view": "details"}, open(CFGF, 'w'))
ok = True
count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
RUN = [sys.executable, ROOT + '/run.py']; CDL = [sys.executable, ROOT + '/copydialog.py']
pump = None
def run(cmd, *a):
    """(exit code, stdout, stderr, seconds); keeps the in-process Explorer answering meanwhile."""
    t0 = time.time()
    p = subprocess.Popen(cmd + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    while p.poll() is None and time.time() - t0 < 20:
        pump(0.02) if pump else time.sleep(0.02)
    if p.poll() is None: p.kill()
    out, err = p.communicate()
    return p.returncode, out.strip(), err.strip(), time.time() - t0
saved = lambda: json.load(open(CFGF))

# ---------------------------------------------------------------- no Explorer running
before = (os.stat(CFGF).st_mtime_ns, open(CFGF).read(), sorted(os.listdir(SB)))
rc, out, err, dt = run(RUN, '--status'); st = json.loads(out or '{}')
check('status, not running', rc == 0 and st.get('running') is False and st.get('pid') == 0 and st['windows'] == [] and st['jobs'] == [], (rc, out[:200], err))
check('status lists every setting', set(st.get('settings', {})) == {'pins', 'show_hidden', 'show_ext', 'hide_empty_drives', 'view', 'sort', 'folders_first', 'folder_previews', 'nav_visible', 'confirm_trash', 'index_search', 'autoscroll', 'double_click_up', 'menu_tools', 'folder_icons', 'resolve_convert_menu'}, st.get('settings'))
check('status defaults', st['settings']['folders_first'] is True and st['settings']['view'] == 'details' and st['settings']['sort'] == [0, 0])
check('status copy window part', set(st.get('copy_window', {})) == {'classic', 'more_details', 'write_step', 'write_depth', 'parallel', 'flush_moves'})
check('status under a second', dt < 1.0, dt)
check('status wrote nothing', before == (os.stat(CFGF).st_mtime_ns, open(CFGF).read(), sorted(os.listdir(SB))))
rc, out, err, _ = run(RUN, '--get', 'show_ext'); check('get, not running', rc == 0 and out == 'true', (rc, out, err))
rc, out, err, _ = run(RUN, '--get', 'nope'); check('get unknown key fails', rc != 0 and err and not out, (rc, out, err))
rc, out, err, _ = run(RUN, '--set', 'show_hidden', 'true'); check('set, not running', rc == 0 and saved().get('show_hidden') is True and saved().get('pins') == [T], (rc, err))
rc, out, err, _ = run(RUN, '--set', 'view=large', 'sort=date,desc'); check('set two, not running', rc == 0 and saved()['view'] == 'large' and saved()['sort'] == [1, 1], (rc, err, saved()))
keep = open(CFGF).read()
# pins (Quick access), no Explorer running: checked, written by the settings code, nothing else touched
check('status shows the pins in order', st['settings']['pins'] == [T], st['settings'].get('pins'))
P2 = [T + '/b', '---', T + '/a', '/not/there/yet']
rc, out, err, _ = run(RUN, '--set', 'pins', json.dumps(P2 + [T + '/c/../c/'])); check('set pins, not running: saved in order, tidy, other keys kept',
    rc == 0 and saved()['pins'] == P2 + [T + '/c'] and saved()['view'] == 'large' and saved()['show_hidden'] is True, (rc, err, saved().get('pins')))
rc, out, err, _ = run(RUN, '--get', 'pins'); check('get pins', rc == 0 and json.loads(out) == P2 + [T + '/c'], (rc, out, err))
keep = open(CFGF).read()
for badp in ('/etc', '"/etc"', '{"a": 1}', '["relative/path"]', '[5]', '[""]', json.dumps([T, T]), json.dumps([T, T + '/']), json.dumps(['/p%d' % i for i in range(201)]), '["/a\\nb"]'):
    rc, out, err, _ = run(RUN, '--set', 'pins', badp); check('bad pins refused with exit 1: %s' % badp[:30], rc == 1 and len(err.splitlines()) == 1 and open(CFGF).read() == keep, (rc, err))
rc, out, err, _ = run(RUN, '--set', 'pins', json.dumps([T])); check('pins back', rc == 0 and saved()['pins'] == [T])
keep = open(CFGF).read()
for bad in (['nope=1'], ['show_hidden=maybe'], ['view=huge'], ['sort=9'], ['sort=name,sideways'], ['pins=/etc'], ['show_hidden'], []):
    rc, out, err, _ = run(RUN, '--set', *bad); check('bad set refused %s' % bad, rc != 0 and len(err.splitlines()) == 1 and open(CFGF).read() == keep, (rc, err))
rc, out, err, _ = run(RUN, '--copy', T + '/f1.txt'); check('copy needs a running Explorer', rc != 0 and 'not running' in err, (rc, err))
# exit codes (nfua_common's rule: 0 done, 1 refused, 2 the command line is wrong) and what --set prints
codes = lambda *a: run(RUN, *a)[0]
check('exit 1 for an unknown key or a value that is not allowed', [codes('--set', 'nope=1'), codes('--set', 'view=huge'), codes('--get', 'nope'), codes('--copy', T + '/f1.txt')] == [1, 1, 1, 1])
check('exit 2 for a wrong command line', [codes('--set'), codes('--set', 'show_hidden'), codes('--get'), codes('--get', 'a', 'b'), codes('--copy'), codes('--paste', T, T), codes('--extract'), codes('--compress', T + '/x.zip')] == [2] * 8)
rc, out, err, _ = run(RUN, '--set', 'view', 'LARGE'); check('--set prints the value now in force (one key)', rc == 0 and out == '"large"' and saved()['view'] == 'large', (rc, out, err))
rc, out, err, _ = run(RUN, '--set', 'view=details', 'sort=type,desc'); check('--set prints the values now in force (several keys)', rc == 0 and json.loads(out) == {'view': 'details', 'sort': [2, 1]}, (rc, out, err))
check('settings file: a lock file beside it, no temp file left', sorted(os.listdir(SB)) == ['cfg.json', 'cfg.json.lock', 'home'], os.listdir(SB))
rc, out, err, _ = run(CDL, 'set'); check('copydialog: exit 2 for a wrong command line, 1 for a refused value', rc == 2 and run(CDL, 'set', 'write_depth', '9')[0] == 1 and run(CDL, 'get', 'nope')[0] == 1, rc)
run(RUN, '--set', 'show_hidden=false', 'view=details', 'sort=name')

# copy window file
rc, out, err, _ = run(CDL, 'set', 'write_step', '256'); pj = lambda: json.load(open(H + '/.config/nfua/explorer/copydialog.json'))
check('copydialog set write_step', rc == 0 and pj() == {'write_step': 256}, (rc, err))
rc, out, err, _ = run(CDL, 'set', 'parallel', 'on'); check('copydialog set keeps other keys', rc == 0 and pj() == {'write_step': 256, 'parallel': True}, (rc, err))
for k, v, want in (('more_details', 'true', True), ('write_depth', '5', 5), ('flush_moves', 'false', False), ('write_step', '-1', -1), ('classic', 'true', True)):
    rc, out, err, _ = run(CDL, 'set', k, v); check('copydialog set %s' % k, rc == 0 and pj().get(k) == want, (rc, err, pj()))
keep = pj()
for k, v in (('write_step', '100'), ('write_depth', '9'), ('write_depth', '0'), ('parallel', 'x'), ('write_mode', 'cache'), ('nope', '1')):
    rc, out, err, _ = run(CDL, 'set', k, v); check('copydialog bad %s=%s refused' % (k, v), rc != 0 and err and pj() == keep, (rc, err))
rc, out, err, _ = run(CDL, 'get', 'write_depth'); check('copydialog get', rc == 0 and out == '5', (rc, out, err))
rc, out, err, _ = run(CDL, 'get', 'flush_moves'); check('copydialog get bool', rc == 0 and out == 'false', (rc, out))
rc, out, err, _ = run(CDL, 'modern'); check('copydialog modern works', rc == 0 and pj()['classic'] is False and 'modern' in out, (rc, out, err))
rc, out, err, _ = run(CDL); check('copydialog no argument prints the choice', rc == 0 and out == 'copy window: modern', (rc, out))
rc, out, err, _ = run(CDL, 'bogus'); check('copydialog usage error', rc != 0 and 'usage' in err)
os.remove(H + '/.config/nfua/explorer/copydialog.json')

# ---------------------------------------------------------------- Explorer running (in this process)
def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep)
class Outside(Exception): pass
import core, widgets as W, explorer as X, hooks as HK
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not inside(p): raise Outside(p)
    if mode not in ('copy', 'move'): raise Outside(mode)
    _fj(self, mode, sources, dest, parent)
core.FileJob.__init__ = fj
from PyQt6.QtWidgets import QApplication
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
server = X.serve(cfg, app)
w = X.open_window(cfg, ('dir', T)); w.resize(1100, 650); pump(1)
w2 = X.open_window(cfg, ('dir', T)); pump(0.6)
names = lambda win=None: sorted(e.name for e in (win or w).model.rows)
check('listed', names() == ['a', 'b', 'c', 'f1.txt', 'f2.txt'], names())
w.select_paths([T + '/f2.txt']); pump(0.1)

rc, out, err, dt = run(RUN, '--status'); st = json.loads(out or '{}')
check('status, running', rc == 0 and st.get('running') is True and st.get('pid') == os.getpid(), (rc, out[:300], err))
check('status windows', len(st.get('windows', [])) == 2 and all(x['path'] == T and x['location'] == 'dir' for x in st['windows']), st.get('windows'))
check('status selection', st['windows'][0]['selection'] == [T + '/f2.txt'] and st['windows'][0]['selection_count'] == 1 and st['windows'][1]['selection'] == [])
check('status no jobs', st['jobs'] == [])
check('status under a second, running', dt < 1.0, dt)
check('status opened no window', len(X.WINDOWS) == 2)

rc, out, err, _ = run(RUN, '--set', 'show_hidden', 'true')
check('set show_hidden: both windows list it', rc == 0 and '.secret' in names() and '.secret' in names(w2), (rc, err, names()))
check('set show_hidden: selection kept', w.selected_paths() == [T + '/f2.txt'], w.selected_paths())
check('set show_hidden: saved', saved().get('show_hidden') is True and cfg['show_hidden'] is True)
rc, out, err, _ = run(RUN, '--get', 'show_hidden'); check('get follows', rc == 0 and out == 'true', out)
rc, out, err, _ = run(RUN, '--set', 'show_hidden=false'); check('set show_hidden off', rc == 0 and '.secret' not in names() and '.secret' not in names(w2))
w.toggle_opt('show_hidden'); pump(0.1); check('menu toggle goes the same way', '.secret' in names(w2) and saved()['show_hidden'] is True)
w.toggle_opt('show_hidden'); pump(0.1)
i = w.model.index(w.model.row_of(T + '/f1.txt'), 0)
rc, out, err, _ = run(RUN, '--set', 'show_ext=false'); check('set show_ext', rc == 0 and w.model.data(i) == 'f1' and saved()['show_ext'] is False, w.model.data(i))
run(RUN, '--set', 'show_ext=true'); check('set show_ext back', w.model.data(w.model.index(w.model.row_of(T + '/f1.txt'), 0)) == 'f1.txt')
rc, out, err, _ = run(RUN, '--set', 'view', 'large'); pump(0.2)
check('set view', rc == 0 and w.view_mode == 'large' and w2.view_mode == 'large' and saved()['view'] == 'large', (rc, err, w.view_mode))
run(RUN, '--set', 'view=details'); pump(0.2); check('set view back', w.view_mode == 'details')
rc, out, err, _ = run(RUN, '--set', 'sort=size,desc'); pump(0.2)
check('set sort', rc == 0 and (w.model.sort_col, bool(w.model.sort_desc)) == (3, True) and saved()['sort'] == [3, 1], (rc, err, w.model.sort_col, w.model.sort_desc))
rc, out, err, _ = run(RUN, '--set', 'sort=[0,0]'); pump(0.2); check('set sort as JSON', rc == 0 and (w2.model.sort_col, bool(w2.model.sort_desc)) == (0, False))
run(RUN, '--set', 'sort=name,desc'); pump(0.2); first_desc = w.model.rows[0].name
rc, out, err, _ = run(RUN, '--set', 'folders_first=false'); pump(0.2)
check('set folders_first', rc == 0 and first_desc == 'c' and w.model.rows[0].name == 'f2.txt' and saved()['folders_first'] is False, (first_desc, [e.name for e in w.model.rows]))
run(RUN, '--set', 'folders_first=true', 'sort=name'); pump(0.2); check('set folders_first back', w.model.rows[0].name == 'a')
rc, out, err, _ = run(RUN, '--set', 'nav_visible=false'); check('set nav_visible', rc == 0 and not w.nav.isVisible() and not w2.nav.isVisible() and saved()['nav_visible'] is False)
run(RUN, '--set', 'nav_visible=true'); check('set nav_visible back', w.nav.isVisible() and w2.nav.isVisible())
# pins while windows are open: both navigation panes follow at once, the list the windows hold stays the same object
def nav_pins(win):
    out = []
    def walk(it):
        for i in range(it.childCount()):
            c = it.child(i); out.append(str(c.data(0, 0x0100))); walk(c)
    for i in range(win.nav.topLevelItemCount()): walk(win.nav.topLevelItem(i))
    return out
held = w.cfg['pins']
rc, out, err, _ = run(RUN, '--set', 'pins', json.dumps([T + '/b', T + '/a'])); pump(0.4)
check('set pins live: saved, same list object, status shows it', rc == 0 and saved()['pins'] == [T + '/b', T + '/a'] and w.cfg['pins'] is held
      and w.cfg['pins'] == [T + '/b', T + '/a'] and json.loads(run(RUN, '--status')[1])['settings']['pins'] == [T + '/b', T + '/a'], (rc, err, w.cfg['pins']))
for win in (w, w2):
    np_ = ' '.join(nav_pins(win))
    check('set pins live: the navigation pane lists them in the new order', (T + '/b') in np_ and (T + '/a') in np_ and np_.index(T + '/b') < np_.index(T + '/a'), np_[:300])
rc, out, err, _ = run(RUN, '--set', 'pins', '["nope"]'); check('bad pins live: exit 1, nothing changed', rc == 1 and w.cfg['pins'] == [T + '/b', T + '/a'] and saved()['pins'] == [T + '/b', T + '/a'], (rc, err))
rc, out, err, _ = run(RUN, '--set', 'pins', json.dumps([T])); pump(0.3); check('pins back live', rc == 0 and w.cfg['pins'] == [T] and saved()['pins'] == [T])

for k in ('confirm_trash', 'index_search', 'autoscroll', 'folder_previews', 'menu_tools'):
    rc, out, err, _ = run(RUN, '--set', k, 'off'); check('set %s off' % k, rc == 0 and cfg[k] is False and saved()[k] is False, (rc, err))
    rc, out, err, _ = run(RUN, '--set', k + '=1'); check('set %s on' % k, rc == 0 and cfg[k] is True and saved()[k] is True, (rc, err))
import core as _core
rc, out, err, _ = run(RUN, '--set', 'folder_icons', 'esports'); pump(0.3)
check('set folder_icons esports live: saved, the set in force', rc == 0 and cfg['folder_icons'] == 'esports'
      and saved()['folder_icons'] == 'esports' and _core.folder_icons() == 'esports', (rc, err))
rc, out, err, _ = run(RUN, '--set', 'folder_icons=classic'); pump(0.3)
check('set folder_icons classic live', rc == 0 and _core.folder_icons() == 'classic' and saved()['folder_icons'] == 'classic', (rc, err))
keep = json.dumps(cfg, sort_keys=True)
for bad in (['folder_icons=metal'], ['nope=1'], ['view=huge'], ['sort=7,asc'], ['native_frame=true'], ['show_ext=2']):
    rc, out, err, _ = run(RUN, '--set', *bad); check('bad set refused, running %s' % bad, rc != 0 and len(err.splitlines()) == 1 and json.dumps(cfg, sort_keys=True) == keep, (rc, err))
# the socket itself checks too (a caller that skips run.py)
import threading
def ask(msg):
    box = []; th = threading.Thread(target=lambda: box.append(HK.ask(msg))); th.start()
    pump(5, lambda: not th.is_alive()); th.join(); return box[0]
check('socket: bad value', ask('SETMANY {"view": "huge"}').startswith('ERR '))
check('socket: unknown key, nothing applied', ask('SETMANY {"show_hidden": true, "native_frame": true}').startswith('ERR ') and cfg['show_hidden'] is False and cfg['pins'] == [T])
check('socket: not JSON', ask('SETMANY garbage').startswith('ERR '))
check('socket: good', ask('SETMANY {"autoscroll": true}') == 'OK {"autoscroll": true}')
check('socket: STATUS is the status as JSON', json.loads(ask('STATUS'))['pid'] == os.getpid() and json.loads(ask('STATUS'))['settings']['autoscroll'] is True)
check('socket: GET / SET one key', ask('GET view') == 'OK "details"' and ask('SET view "large"') == 'OK "large"' and cfg['view'] == 'large' and ask('SET view "details"') == 'OK "details"')
check('socket: PING', ask('PING') == 'PONG')
check('socket: the lines of before the move are no longer hooks and open nothing', ask('PROPS:STATUS') == '' and ask('PROPS:SET\t{"view": "large"}') == '' and cfg['view'] == 'details' and len(X.WINDOWS) == 2)
check('old layout message still works', ask('PROPS:CFG\t{"props_hidden": ["MD5"]}') == 'OK CFG' and cfg.get('props_hidden') == ['MD5'])
check('no window opened by the hooks', len(X.WINDOWS) == 2)

# clipboard: copy / cut / paste
wait = lambda c, t=8: (pump(t, c), pump(0.3))
rc, out, err, _ = run(RUN, '--copy', T + '/f1.txt', T + '/f2.txt')
check('copy to clipboard', rc == 0 and X.ExplorerWindow.clipboard_files() == ([T + '/f1.txt', T + '/f2.txt'], False), (rc, err, X.ExplorerWindow.clipboard_files()))
rc, out, err, _ = run(RUN, '--paste', T + '/a'); wait(lambda: os.path.exists(T + '/a/f2.txt') and not X.JOBS)
check('paste copies', rc == 0 and os.path.exists(T + '/a/f1.txt') and os.path.exists(T + '/a/f2.txt') and os.path.exists(T + '/f1.txt'), (rc, err, os.listdir(T + '/a')))
rc, out, err, _ = run(RUN, '--cut', T + '/a/f1.txt')
check('cut to clipboard', rc == 0 and X.ExplorerWindow.clipboard_files() == ([T + '/a/f1.txt'], True), (rc, err))
rc, out, err, _ = run(RUN, '--paste', T + '/b'); wait(lambda: os.path.exists(T + '/b/f1.txt') and not X.JOBS)
check('paste moves', rc == 0 and os.path.exists(T + '/b/f1.txt') and not os.path.exists(T + '/a/f1.txt'), (rc, err))
pump(0.3); check('clipboard empty after a move', X.ExplorerWindow.clipboard_files()[0] == [])
rc, out, err, _ = run(RUN, '--paste', T + '/c'); check('paste with nothing on the clipboard fails', rc != 0 and 'clipboard' in err, (rc, err))
rc, out, err, _ = run(RUN, '--copy', T + '/missing.txt'); check('copy of a missing path fails', rc != 0 and 'not found' in err, (rc, err))
rc, out, err, _ = run(RUN, '--copy', '/etc/hostname'); check('copy outside the fence refused', rc != 0 and 'fence' in err and X.ExplorerWindow.clipboard_files()[0] == [], (rc, err))
run(RUN, '--copy', T + '/f2.txt')
rc, out, err, _ = run(RUN, '--paste', H); check('paste outside the fence refused', rc != 0 and 'fence' in err and not os.path.exists(H + '/f2.txt') and not X.JOBS, (rc, err))
rc, out, err, _ = run(RUN, '--paste', T + '/f1.txt'); check('paste into a file refused', rc != 0 and 'folder' in err, (rc, err))
QApplication.clipboard().setMimeData(X.clip_mime(['/etc/hostname'], False))
rc, out, err, _ = run(RUN, '--paste', T + '/c'); check('paste of outside files refused', rc != 0 and 'fence' in err and os.listdir(T + '/c') == [] and not X.JOBS, (rc, err))
# with no window open a hidden one owns the job and goes away afterwards
for x in list(X.WINDOWS): x.close()
pump(0.5); check('windows closed', not X.WINDOWS)
rc, out, err, _ = run(RUN, '--copy', T + '/f2.txt'); check('copy with no window', rc == 0 and X.ExplorerWindow.clipboard_files() == ([T + '/f2.txt'], False), (rc, err))
rc, out, err, _ = run(RUN, '--paste', T + '/c'); wait(lambda: os.path.exists(T + '/c/f2.txt') and not X.JOBS)
check('paste with no window', rc == 0 and os.path.exists(T + '/c/f2.txt'), (rc, err))
pump(0.5); check('hidden host gone, no window opened', not X.PROPS_HOSTS and not X.WINDOWS)
rc, out, err, _ = run(RUN, '--status'); st = json.loads(out or '{}'); check('status with no window', rc == 0 and st.get('running') is True and st['windows'] == [] and st['jobs'] == [])
check('settings survived', saved()['pins'] == [T] and saved()['show_hidden'] is False)
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
server.close(); shutil.rmtree(SB, ignore_errors=True); os._exit(0 if ok and not errs else 1)
