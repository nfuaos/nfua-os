"""A start and a quit of the Explorer (what a restart does) never change a value the user chose
(2026-11-20: folder_previews was found false after a restart; a restart only rewrites the drive cache
and the letters).  Real run.py processes on a sandbox copy of a config with non-default user values;
offscreen, throwaway HOME and socket.        python3 tests/restartkeep_test.py"""
import os, sys, json, time, tempfile, shutil, subprocess, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10keep-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'):
    os.makedirs(H + '/' + d)
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = {"folder_previews": False, "show_hidden": True, "show_ext": False, "view": "list", "folders_first": False,
        "confirm_trash": False, "folder_icons": "esports", "menu_tools": False, "pins": [H],
        "features": {"fast_start": True}}
CFG = SB + '/cfg.json'
json.dump(USER, open(CFG, 'w'))
env = dict(os.environ, HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
           XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFG, NFUA_EXPLORER_SERVER=SB + '/s.sock')
env.pop('DISPLAY', None)
RUN = [sys.executable, os.path.join(ROOT, 'run.py')]
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


def running():
    r = subprocess.run(RUN + ['--status'], env=env, capture_output=True, text=True, timeout=20)
    try:
        return json.loads(r.stdout).get('running')
    except ValueError:
        return False


def wait(cond, t=20):
    e = time.time() + t
    while time.time() < e:
        if cond():
            return True
        time.sleep(0.2)
    return False


for round_ in (1, 2):
    p = subprocess.Popen(RUN + ['--background', '--in-unit'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    up = wait(running, 30)
    subprocess.run(RUN + ['--quit'], env=env, capture_output=True, timeout=30)
    gone = wait(lambda: p.poll() is not None, 20)
    if p.poll() is None:
        p.kill()
    saved = json.load(open(CFG))
    changed = {k: (v, saved.get(k)) for k, v in USER.items() if k != 'features' and saved.get(k) != v}
    check('restart %d: started and ended' % round_, up and gone)
    check('restart %d: every value the user chose is unchanged' % round_, not changed, changed)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
sys.exit(0 if ok else 1)
