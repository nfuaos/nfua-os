"""Settings file: the Explorer saves only the keys it changed (nfua_common.config), so a value
another program put into config.json survives a running Explorer's next save and its close;
window place through nfua_common's qt.winstate.  Offscreen, throwaway HOME, own socket.
    python3 tests/config_test.py        (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, shutil, traceback, subprocess, atexit
SB = tempfile.mkdtemp(prefix='w10cfg-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'files/a', 'files/b'): os.makedirs(H + '/' + d)
T = os.path.realpath(H + '/files')
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/server.sock',
                  NFUA_EXPLORER_FENCE=T)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
CFGF = SB + '/cfg.json'
FIRST = {"pins": [T], "view": "details", "not_ours": {"kept": [1, 2]}, "geometry": [40, 30, 500, 300]}
json.dump(FIRST, open(CFGF, 'w'))
ok = True; count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
RUN = [sys.executable, ROOT + '/run.py']
saved = lambda: json.load(open(CFGF))
sig = lambda: (os.stat(CFGF).st_mtime_ns, open(CFGF).read())
PROCS = []
def cleanup():
    for p in PROCS:
        if p.poll() is None: p.kill()
    shutil.rmtree(SB, ignore_errors=True)
atexit.register(cleanup)

def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep)
class Outside(Exception): pass
import core, widgets as W, explorer as X, hooks as HK, copydialog as CD
from nfua_common import config
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None): raise Outside(mode)       # no file job in this test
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
def run(*a):
    t0 = time.time(); p = subprocess.Popen(RUN + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    while p.poll() is None and time.time() - t0 < 20: pump(0.02)
    if p.poll() is None: p.kill()
    out, err = p.communicate(); return p.returncode, out.strip(), err.strip()
server = X.serve(cfg, app)

# ---------------------------------------------------------------- only what changed is written
check('the settings file is where nfua_common puts it', str(core.CFG_PATH) == CFGF == HK.config_path())
before = sig(); core.save_config(cfg)
check('a save with nothing changed does not touch the file', sig() == before)
cfg['pins'].append(T + '/a'); core.save_config(cfg)
check('a save writes the changed key and nothing else (no dump of every default)', saved() == dict(FIRST, pins=[T, T + '/a']), sorted(saved()))
check('a lock file beside the settings file, no temp file left', sorted(x for x in os.listdir(SB) if x.startswith('cfg.json')) == ['cfg.json', 'cfg.json.lock'], os.listdir(SB))
cfg['scratch'] = 1; core.save_config(cfg); cfg.pop('scratch'); core.save_config(cfg)
check('a key the Explorer dropped leaves the file', 'scratch' not in saved() and saved()['not_ours'] == {"kept": [1, 2]})

# ---------------------------------------------------------------- a change from outside survives the next save and the close
config.merge_write(CFGF, {"view": "large", "show_hidden": True, "from_outside": [1, 2]})     # another program wrote the file
w = X.open_window(cfg, ('dir', T)); pump(0.8)
check('first window comes up at the remembered place and size', (w.width(), w.height()) == (500, 300), (w.x(), w.y(), w.width(), w.height()))
w.toggle_confirm_trash(); pump(0.1)
s = saved()
check('next save: our key is written', s.get('confirm_trash') is False)
check('next save: the outside values are still there', s['view'] == 'large' and s['show_hidden'] is True and s['from_outside'] == [1, 2] and s['not_ours'] == {"kept": [1, 2]}, s)
w.pin_many([T + '/b']) if hasattr(w, 'pin_many') else None; pump(0.1)
check('a pin is saved, outside values kept', T + '/b' in saved()['pins'] and saved()['view'] == 'large', saved()['pins'])
w.resize(620, 410); pump(0.2); w.close(); pump(0.4)
s = saved()
check('closing a window saves its place as [x, y, w, h] and the maximized flag', s['geometry'][2:] == [620, 410] and len(s['geometry']) == 4 and s.get('maximized', False) is False, (s['geometry'], s.get('maximized')))
check('closing a window keeps the outside values', s['view'] == 'large' and s['show_hidden'] is True and s['from_outside'] == [1, 2])
core.save_config(cfg)                                    # what the end of the run does
check('the save at the end of the run keeps them too', saved()['view'] == 'large' and saved()['from_outside'] == [1, 2])
check('the running Explorer still works with its own values (it did not re-read)', cfg['view'] == 'details')

# an outside --set (through the socket, the Explorer's own code path) and then saves and a close
rc, out, err = run('--set', 'view=medium', 'folders_first=false')
check('--set from outside', rc == 0 and cfg['view'] == 'medium' and saved()['view'] == 'medium' and saved()['folders_first'] is False, (rc, err))
w = X.open_window(cfg, ('dir', T)); pump(0.6); w.toggle_confirm_trash(); pump(0.1); w.close(); pump(0.4); core.save_config(cfg)
s = saved()
check('--set survives the next save and the close', s['view'] == 'medium' and s['folders_first'] is False and s['confirm_trash'] is True and s['from_outside'] == [1, 2], s)

# ---------------------------------------------------------------- the desktop's way: a dict of its own
fresh = json.load(open(CFGF)); fresh['props_hidden'] = ['MD5']
config.merge_write(CFGF, {"view": "small"})                 # someone writes between its read and its save
core.save_config(fresh)
check('a dict that was not loaded here: what differs from the file as it is now is written', saved()['props_hidden'] == ['MD5'] and saved()['from_outside'] == [1, 2], saved().get('view'))
config.merge_write(CFGF, {"view": "medium"})
import threading
def ask(msg):
    box = []; th = threading.Thread(target=lambda: box.append(HK.ask(msg))); th.start()
    pump(5, lambda: not th.is_alive()); th.join(); return box[0]
check('the desktop\'s layout message is saved the same way', ask('PROPS:CFG\t{"menu_hidden": {"file": ["x"]}}') == 'OK CFG' and saved()['menu_hidden'] == {"file": ["x"]} and saved()['from_outside'] == [1, 2])

# ---------------------------------------------------------------- several processes write at once
code = ("import sys, os; sys.path.insert(0, %r); import core; c = core.load_config(); "
        "c['proc_' + sys.argv[1]] = int(sys.argv[1]); core.save_config(c)" % ROOT)
ps = [subprocess.Popen([sys.executable, '-c', code, str(i)]) for i in range(8)]
for i in range(8): cfg['mine_%d' % i] = i; core.save_config(cfg)
for p in ps: p.wait(30)
s = saved()
check('eight processes and this one saving at once: no key is lost', all(s.get('proc_%d' % i) == i and s.get('mine_%d' % i) == i for i in range(8)) and s['from_outside'] == [1, 2], sorted(k for k in s if k.startswith(('proc_', 'mine_'))))

# ---------------------------------------------------------------- a file that is not valid JSON
open(CFGF, 'w').write('{"pins": [broken')
rc, out, err = run('--get', 'view')
check('--get beside a broken file still answers (from the running Explorer)', rc == 0 and out == '"medium"', (rc, out, err))
cfg['pins'].append(T + '/c'); core.save_config(cfg)
check('a broken file is replaced by the whole state at the next save', saved().get('pins') == cfg['pins'] and saved().get('view') == 'medium')
check('... and its text is kept once as config.json.broken', open(CFGF + '.broken').read() == '{"pins": [broken')
for x in list(X.WINDOWS): x.close()
pump(0.3); server.close()
X.stop_serving(server)
open(CFGF, 'w').write('not json')
rc, out, err = run('--set', 'view=list')
check('--set with no Explorer running refuses a broken file and leaves it alone', rc == 1 and 'cannot write' in err and open(CFGF).read() == 'not json', (rc, err))
os.remove(CFGF)
rc, out, err = run('--set', 'view=list')
check('--set with no Explorer and no file writes just that key', rc == 0 and saved() == {"view": "list"}, (rc, err))

# ---------------------------------------------------------------- window place (qt.winstate), offscreen part
scr = app.primaryScreen().availableGeometry()
cfg['geometry'] = [scr.x() + scr.width() + 5000, scr.y() + 9000, 400, 300]; cfg['maximized'] = False
w = X.open_window(cfg, ('dir', T)); pump(0.5)
check('a remembered place that is on no screen any more comes back inside the screen', scr.contains(w.frameGeometry().topLeft()) and (w.width(), w.height()) == (min(400, scr.width()), min(300, scr.height())), (w.x(), w.y(), w.width(), w.height(), scr))
w2 = X.open_window(cfg, ('dir', T)); pump(0.3)
check('a second window opens a step down and right of the first', w2.pos() == w.pos() + X.QPoint(26, 26), (w.pos(), w2.pos()))
w2.close(); pump(0.2); normal = [w.x(), w.y(), w.width(), w.height()]; w.showMaximized(); pump(0.4)
w.close(); pump(0.3)
check('closing a maximized window keeps its normal place and says maximized', cfg['maximized'] is True and cfg['geometry'] == normal, (cfg['geometry'], normal))
cfg['geometry'] = 'nonsense'; w = X.open_window(cfg, ('dir', T)); pump(0.3)
check('a stored place that is not one: the default size', (w.width(), w.height()) == (1010, 640) or w.isMaximized(), (w.width(), w.height()))
w.close(); pump(0.2)

# ---------------------------------------------------------------- the copy window's file
P = H + '/.config/nfua/explorer/copydialog.json'
CD._set_pref('write_step', 256); config.merge_write(P, {"outside": True}); CD._set_pref('parallel', True)
check('copy window settings: one key at a time, the rest of the file stays', json.load(open(P)) == {"write_step": 256, "outside": True, "parallel": True}, json.load(open(P)))

# ---------------------------------------------------------------- a real Explorer process: outside write, then its close
os.remove(CFGF); json.dump(FIRST, open(CFGF, 'w'))
p = subprocess.Popen(RUN + [T], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); PROCS.append(p)
def status():
    r = subprocess.run(RUN + ['--status'], capture_output=True, text=True, timeout=20); return json.loads(r.stdout or '{}')
end = time.time() + 20
while time.time() < end and len(status().get('windows', [])) != 1: time.sleep(0.1)
check('a real Explorer process runs with one window', status().get('pid') == p.pid and len(status()['windows']) == 1)
time.sleep(1.0); config.merge_write(CFGF, {"view": "large", "from_outside": "yes"})
subprocess.run(RUN + ['--set', 'show_ext=false'], capture_output=True, timeout=20)
subprocess.run(RUN + ['--quit'], capture_output=True, timeout=20)
try: p.wait(20)
except subprocess.TimeoutExpired: pass
s = saved()
check('it ended', p.poll() == 0, p.poll())
check('after its close: the outside write, the --set and its own window place are all in the file', s.get('view') == 'large' and s.get('from_outside') == 'yes' and s.get('show_ext') is False and len(s.get('geometry') or []) == 4 and s['not_ours'] == {"kept": [1, 2]}, s)
check('... and it did not dump its whole state (keys it never changed are not in the file)', not ({'nav_width', 'sort', 'hosts', 'show_hidden', 'folders', 'native_frame', 'folder_previews', 'collapsed'} & set(s)), sorted(s))

# rebrand phase 4 wave 1: own folders and socket names (tests/phase4_test.py, its own throwaway HOME)
_p4 = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'phase4_test.py')],
                     capture_output=True, text=True, timeout=600)
check('phase 4 names: config / data copied once to nfua/explorer, socket on the new name only (%s)'
      % (_p4.stdout.strip().splitlines() or ['no output'])[-1], _p4.returncode == 0, (_p4.stdout[-1500:], _p4.stderr[-500:]))

print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
cleanup(); os._exit(0 if ok and not errs else 1)
