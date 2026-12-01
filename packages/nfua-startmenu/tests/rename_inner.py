"""NFUA rename, phase 4 wave 1 (2026-11-20): the menu runs as nfua-startmenu.py and the old names keep
working for one more round. Run by tests/sandbox_inner.py inside the harness (throwaway HOME, private
runtime folder); every file here lives in its own temp folder.
  - win7startmenu.py (old script name) is a stub that runs the new script with the same arguments
  - socket nfua-startmenu_<n>.0.sock; the old name win7startmenu_<n>.0.sock is a link to it while the
    menu runs (a dead old socket file is replaced), removed at quit
  - state file nfua-startmenu.state only (win7startmenu.state never written: audit H-29)
  - settings / pins of the old name copied once to ~/.config/nfua/startmenu, ~/.local/share/nfua/startmenu
  - the old environment names still work (WIN7STARTMENU_CONFIG, WIN7MENU_*)"""
import json, os, shutil, socket, subprocess, sys, tempfile, time

PY = os.environ['W7_PY']
STUB = os.path.join(os.path.dirname(PY), 'win' + '7startmenu.py')
OLDN = 'win' + '7startmenu'
assert os.environ.get('REAL_HOME') and os.environ['HOME'] != os.environ['REAL_HOME'], 'not in the sandbox (nfua_hidden)'
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    if cond:
        ok += 1; print('PASS', name, flush=True)
    else:
        bad += 1; print('FAIL', name, info, flush=True)


ROOT = tempfile.mkdtemp(prefix='w7m-rename.', dir=os.environ['HOME'])
RT = tempfile.mkdtemp(prefix='w7r.', dir=os.environ['XDG_RUNTIME_DIR'])   # short: a socket path has ~107 bytes
CONFH, DATA = os.path.join(ROOT, 'config'), os.path.join(ROOT, 'data')


def env(**extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith(('NFUA_STARTMENU_', 'WIN7MENU_', 'WIN7STARTMENU_'))}
    e.update(XDG_CONFIG_HOME=CONFH, XDG_DATA_HOME=DATA, XDG_RUNTIME_DIR=RT, NFUA_STARTMENU_DRYRUN='1', NFUA_STARTMENU_SAVE='1')
    e.update(extra)
    return e


def run(script, *a, timeout=20, **extra):
    return subprocess.run([sys.executable, script, *a], capture_output=True, text=True, timeout=timeout, env=env(**extra))


def wait_for(fn, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


def ask(path, line='PING'):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(path)
        s.sendall((line + '\n').encode())
        out = s.recv(4096).decode().strip()
        s.close()
        return out
    except OSError:
        return None


# ---- settings + pins of the old name: copied at the menu's first start, the old folders stay
os.makedirs(os.path.join(CONFH, OLDN))
os.makedirs(os.path.join(DATA, OLDN, 'pins'))
json.dump({'pinned': ['x.desktop', 'pin-abc.desktop'], 'left_theme': 'dark'}, open(os.path.join(CONFH, OLDN, 'config.json'), 'w'))
json.dump({'x.desktop': 5}, open(os.path.join(CONFH, OLDN, 'usage.json'), 'w'))
open(os.path.join(DATA, OLDN, 'pins', 'pin-abc.desktop'), 'w').write(
    '[Desktop Entry]\nType=Application\nName=Old pin\nExec=true\nX-NFUA-Pin-Path=%s\n' % ROOT)
r = run(PY, '--get', 'left_theme')
NEWC, NEWD = os.path.join(CONFH, 'nfua', 'startmenu'), os.path.join(DATA, 'nfua', 'startmenu')
check('first start copies ~/.config/<old name> to ~/.config/nfua/startmenu (setting kept)',
      r.stdout.strip().strip('"') == 'dark' and json.load(open(os.path.join(NEWC, 'usage.json'))) == {'x.desktop': 5}, (r.stdout, r.stderr[-400:]))
check('first start copies the pins folder to ~/.local/share/nfua/startmenu/pins',
      os.path.isfile(os.path.join(NEWD, 'pins', 'pin-abc.desktop')), os.listdir(DATA))
check('the old folders stay (a copy, never a move)', os.path.isfile(os.path.join(CONFH, OLDN, 'config.json'))
      and os.path.isfile(os.path.join(DATA, OLDN, 'pins', 'pin-abc.desktop')))
json.dump({'pinned': ['changed.desktop']}, open(os.path.join(CONFH, OLDN, 'config.json'), 'w'))
r = run(PY, '--get', 'pinned')
check('copied once: a later change in the old folder is not copied again', 'changed' not in r.stdout and 'x.desktop' in r.stdout, r.stdout)
r = run(PY, '--get', 'pinned', NFUA_STARTMENU_CONFIG=os.path.join(CONFH, OLDN, 'config.json'))
check('environment name NFUA_STARTMENU_CONFIG names the settings file', 'changed.desktop' in r.stdout, r.stdout)

# ---- the old script name runs the new script
a, b = run(PY, '--status'), run(STUB, '--status')
try:
    ja, jb = json.loads(a.stdout), json.loads(b.stdout)
except ValueError:
    ja, jb = {}, {'x': 1}
check('win7startmenu.py (stub) answers like nfua-startmenu.py (--status, not running)',
      ja == jb and ja.get('running') is False and ja.get('config') == os.path.join(NEWC, 'config.json'), (a.stdout[:300], b.stdout[:300], b.stderr[-300:]))

# ---- the running menu: new socket only (no old-name link made; one left by wave 1 is removed), state file
SOCK, OLD = os.path.join(RT, 'nfua-startmenu_%s.0.sock'), os.path.join(RT, OLDN + '_%s.0.sock')
disp = os.environ['DISPLAY'].lstrip(':').split('.')[0]
SOCK, OLD = SOCK % disp, OLD % disp
os.symlink(SOCK, OLD)                                # a link left by wave 1
log = open(os.path.join(ROOT, 'menu.log'), 'w')
p = subprocess.Popen([sys.executable, STUB, '--daemon'], stdout=log, stderr=subprocess.STDOUT, env=env(NFUA_STARTMENU_DRYRUN='0'))
up = wait_for(lambda: ask(SOCK) is not None, 20)
check('menu started by the old script name listens on nfua-startmenu_<n>.0.sock', up, open(log.name).read()[-800:])
check('no socket under the old name: the link left by wave 1 removed, none made', wait_for(lambda: not os.path.lexists(OLD)), os.listdir(RT))
cmd = open('/proc/%d/cmdline' % p.pid, 'rb').read().split(b'\0')
check('resident runs the stub in one process (no second interpreter)', p.poll() is None and STUB.encode() in cmd, cmd)
st_new, st_old = os.path.join(RT, 'nfua-startmenu.state'), os.path.join(RT, OLDN + '.state')
r = run(PY)                                          # Start press: open
check('state file nfua-startmenu.state says open; the old name is not created',
      wait_for(lambda: open(st_new).read().strip() == 'open') and not os.path.exists(st_old), os.listdir(RT))
r = run(STUB)                                        # a press through the old script name closes it
check('a press through the old script name reaches the menu (closed)',
      wait_for(lambda: open(st_new).read().strip() == 'closed'), os.listdir(RT))
open(st_old, 'w').write('closed\n')                  # what the taskbar's file watcher may leave there
time.sleep(1.0)
r = run(PY)
check('H-29: an old state file that is still there is never written (new one says open, old one unchanged)',
      wait_for(lambda: open(st_new).read().strip() == 'open') and open(st_old).read().strip() == 'closed',
      os.listdir(RT))
time.sleep(0.3)
run(PY)
s = json.loads(run(PY, '--status').stdout or '{}')
check('--status: running, pid of the resident', s.get('running') is True and s.get('pid') == p.pid, s)
def xclass():
    return subprocess.run(['xdotool', 'search', '--class', 'nfua-startmenu'], capture_output=True, text=True, timeout=10).stdout.strip()


if shutil.which('xdotool'):
    time.sleep(1.0)                                  # past the menu's guard against a re-open right after a close
    run(PY)                                          # open: the menu window exists
    found = wait_for(xclass, 8)
    check('window class is nfua-startmenu (started by the old script name)', found,
          subprocess.run(['xwininfo', '-root', '-tree'], capture_output=True, text=True).stdout[-800:])
    run(PY)
run(PY, '--quit')
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill(); p.wait()
log.close()
check('after quit: still no socket under the old name', not os.path.lexists(OLD), os.listdir(RT))
errors = [l for l in open(log.name) if 'Traceback' in l]
check('no tracebacks in the menu log', not errors, open(log.name).read()[-1500:] if errors else '')

# ---- started through a link in another folder (~/.local/bin/nfua-startmenu): the app's own files are found
LINK = os.path.join(ROOT, 'bin', 'nfua-startmenu')
os.makedirs(os.path.dirname(LINK))
os.symlink(PY, LINK)
log2 = open(os.path.join(ROOT, 'menu-link.log'), 'w')
p2 = subprocess.Popen([LINK, '--daemon'], stdout=log2, stderr=subprocess.STDOUT, env=env())
up = wait_for(lambda: ask(SOCK) is not None, 20)
check('menu started through a link in another folder runs (own files found from the real path)',
      up and json.loads(run(PY, '--status').stdout or '{}').get('pid') == p2.pid, open(log2.name).read()[-600:])
run(PY, '--quit')
try:
    p2.wait(10)
except subprocess.TimeoutExpired:
    p2.kill(); p2.wait()
log2.close()
errs = [l for l in open(log2.name) if 'Traceback' in l or 'Error' in l and not l.startswith('qt.qpa')]
check('menu through a link: no errors in its log', not errs, open(log2.name).read()[-1500:])

if ROOT.startswith(os.path.join(os.environ['HOME'], 'w7m-rename.')):
    shutil.rmtree(ROOT, ignore_errors=True)
if RT.startswith(os.path.join(os.environ['XDG_RUNTIME_DIR'], 'w7r.')):
    shutil.rmtree(RT, ignore_errors=True)
print(f'{ok} passed, {bad} failed', flush=True)
sys.exit(1 if bad else 0)
