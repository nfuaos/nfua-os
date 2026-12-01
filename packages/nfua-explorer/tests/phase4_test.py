"""Rebrand phase 4, wave 1 (2026-11-20): the Explorer's own folders and runtime names.
- config: the old ~/.config/win10explorer is copied once to ~/.config/nfua/explorer (nfua_common
  paths.migrate, with its .migrated-from mark); the Explorer then reads and writes only the new
  folder; the old one stays as it was; a later change of the old one is not copied again;
- data: ~/.local/share/win10explorer (install.sh's backups) the same way (launcher/migrate.py);
- socket: the Explorer listens on nfua-explorer-<uid>.sock only; since audit H-29 nothing under
  the old name (win10explorer-<uid>.sock / .lock) is made in the runtime folder and no client
  (exwire, fmproxy) tries the old socket.
Throwaway HOME and runtime folder only (no NFUA_EXPLORER_CONFIG / _SERVER: the default names
are what is tested); offscreen.
    python3 tests/phase4_test.py"""
import json
import os
import pwd
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='nfx-phase4-test-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
RUNDIR = SB + '/run'
for d in ('.local/share', '.config', '.cache'):
    os.makedirs(H + '/' + d)
os.makedirs(RUNDIR); os.chmod(RUNDIR, 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
from nfua_common import instance
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env = {k: v for k, v in os.environ.items() if not k.startswith(('WIN10EXPLORER_', 'NFUA_EXPLORER_', 'XDG_'))}
env.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
           XDG_RUNTIME_DIR=RUNDIR, QT_QPA_PLATFORM='offscreen')
for k in ('DISPLAY', 'INVOCATION_ID'):
    env.pop(k, None)
RUN = [sys.executable, os.path.join(ROOT, 'run.py')]
UID = os.getuid()
NEW_SOCK, OLD_SOCK = '%s/nfua-explorer-%d.sock' % (RUNDIR, UID), '%s/win10explorer-%d.sock' % (RUNDIR, UID)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else repr(x)[:500], flush=True)


def run(*args, timeout=30):
    r = subprocess.run(RUN + list(args), env=env, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    return r.returncode, r.stdout, r.stderr


def wait(cond, t=25):
    e = time.time() + t
    while time.time() < e:
        if cond():
            return True
        time.sleep(0.2)
    return False


def rd(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return None


# ---------------------------------------------------------------- config
OLD, NEW = H + '/.config/win10explorer', H + '/.config/nfua/explorer'
os.makedirs(OLD)
old_cfg = {"pins": [H], "view": "list", "letters": {"/": "C"}, "show_hidden": True}
json.dump(old_cfg, open(OLD + '/config.json', 'w'))
json.dump({"classic": True}, open(OLD + '/copydialog.json', 'w'))
old_text = rd(OLD + '/config.json')
rc, out, err = run('--get', 'view')
check('first start: the old settings are read (view = list)', rc == 0 and 'list' in out, (rc, out, err))
check('... copied once to ~/.config/nfua/explorer (config.json byte for byte, copydialog.json too)',
      rd(NEW + '/config.json') == old_text and json.loads(rd(NEW + '/copydialog.json') or '{}') == {"classic": True},
      sorted(os.listdir(NEW)) if os.path.isdir(NEW) else None)
check('... with its .migrated-from mark naming the old folder', OLD in (rd(NEW + '/.migrated-from') or ''))
check('... the old folder is left as it was', rd(OLD + '/config.json') == old_text)
rc, out, err = run('--set', 'view=details')
check('a change is written to the new file only', rc == 0 and json.loads(rd(NEW + '/config.json'))['view'] == 'details'
      and rd(OLD + '/config.json') == old_text, (rc, out, err, rd(NEW + '/config.json')))
json.dump(dict(old_cfg, view='tiles'), open(OLD + '/config.json', 'w'))
rc, out, err = run('--get', 'view')
check('a later change of the old file is not copied again (the new one is the settings)',
      rc == 0 and 'details' in out and json.loads(rd(NEW + '/config.json'))['view'] == 'details', (rc, out, err))
rc, out, err = run('--status')
st = json.loads(out or '{}')
check('--status names the new config file and socket', st.get('config') == NEW + '/config.json' and st.get('socket') == NEW_SOCK, st)

# ---------------------------------------------------------------- data (install.sh's backups)
OLD_DATA = H + '/.local/share/win10explorer/install-backup'
os.makedirs(OLD_DATA)
open(OLD_DATA + '/mimeapps.list.before-x', 'w').write('kept')
r = subprocess.run([sys.executable, os.path.join(ROOT, 'launcher', 'migrate.py'), 'backup-dir'], env=env,
                   capture_output=True, text=True, timeout=30)
nb = H + '/.local/share/nfua/explorer/install-backup'
check('data: install.sh\'s backup folder is ~/.local/share/nfua/explorer/install-backup, the old one copied there',
      r.returncode == 0 and r.stdout.strip() == nb and rd(nb + '/mimeapps.list.before-x') == 'kept'
      and os.path.isfile(OLD_DATA + '/mimeapps.list.before-x'), (r.stdout, r.stderr[-300:]))

# ---------------------------------------------------------------- install.sh --retire-old / --undo
r = subprocess.run(['bash', os.path.join(ROOT, 'launcher', 'install.sh'), '--retire-old'], env=env,
                   capture_output=True, text=True, timeout=60)
cfgs = [n for n in os.listdir(H + '/.config') if n.startswith('win10explorer.migrated-')]
datas = [n for n in os.listdir(H + '/.local/share') if n.startswith('win10explorer.migrated-')]
check('--retire-old: the old config and data folders renamed to <old>.migrated-<date>, nothing deleted',
      r.returncode == 0 and not os.path.exists(OLD) and len(cfgs) == 1 and len(datas) == 1
      and os.path.isfile(H + '/.config/' + cfgs[0] + '/copydialog.json'), (r.stdout, r.stderr[-300:], cfgs, datas))
check('... the settings in use are untouched', json.loads(rd(NEW + '/config.json'))['view'] == 'details')
r = subprocess.run([sys.executable, os.path.join(ROOT, 'launcher', 'migrate.py'), 'undo'], env=env,
                   capture_output=True, text=True, timeout=60)
check('--undo puts both old folders back under their names', r.returncode == 0 and os.path.isdir(OLD)
      and os.path.isdir(H + '/.local/share/win10explorer'), (r.stdout, r.stderr[-300:]))

# ---------------------------------------------------------------- socket: both names, one restart
a = subprocess.Popen(RUN + ['--background'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=ROOT)
check('the background Explorer listens on the new socket', wait(lambda: instance.ask(NEW_SOCK, 'PING', timeout=1.0) is not None),
      a.stderr.read() if a.poll() is not None else '')
check('... and makes nothing under an old name in the runtime folder (H-29)',
      not os.path.exists(OLD_SOCK) and not [n for n in os.listdir(RUNDIR) if n.startswith(('win10', 'win7'))],
      os.listdir(RUNDIR))
check('... its lock file has the new name', os.path.exists('%s/nfua-explorer-%d.lock' % (RUNDIR, UID))
      and not os.path.exists('%s/win10explorer-%d.lock' % (RUNDIR, UID)), os.listdir(RUNDIR))
rc, out, err = run('--quit')
check('--quit ends it; both sockets are gone', wait(lambda: a.poll() is not None)
      and wait(lambda: not os.path.exists(NEW_SOCK) and not os.path.exists(OLD_SOCK), 5), os.listdir(RUNDIR))
cache = H + '/.cache/nfua/explorer'
check('its cache files are in ~/.cache/nfua/explorer, nothing under the old name',
      not os.path.exists(H + '/.cache/win10explorer'), os.listdir(H + '/.cache'))

# an Explorer of before phase 4 (only the old socket): no client goes there any more (H-29)
seen = []
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(OLD_SOCK); srv.listen(2)


def serve():
    for _ in range(2):
        try:
            c, _a = srv.accept()
        except OSError:
            return
        data = b''
        while not data.endswith(b'\n'):
            part = c.recv(4096)
            if not part:
                break
            data += part
        seen.append(data.decode().strip())
        c.sendall(b'OK\n'); c.close()


t = threading.Thread(target=serve, daemon=True); t.start()
r = subprocess.run([sys.executable, '-c', 'import exwire; print(exwire.ask("PING"))'], env=env, cwd=ROOT,
                   capture_output=True, text=True, timeout=30)
check('a client no longer tries the old socket', r.stdout.strip() == 'None' and seen == [], (r.stdout, r.stderr[-300:], seen))
r = subprocess.run([sys.executable, '-c', 'import fmproxy; print(fmproxy._server_paths())'], env=env, cwd=ROOT,
                   capture_output=True, text=True, timeout=30)
check('fmproxy tries only the new socket', r.stdout.strip() == repr([NEW_SOCK]), (r.stdout, r.stderr[-300:]))
srv.close()

shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
sys.exit(0 if ok else 1)
