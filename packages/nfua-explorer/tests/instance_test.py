"""One Explorer per session: the lifetime lock, the command socket (nfua_common.instance),
two starts at once, a start right after --quit, a stale socket, a silent (stopped) Explorer and
an Explorer from before the move.  Real Explorer processes, offscreen, in a throwaway HOME with
their own socket; nothing here reaches the real Explorer or the real screen.
    python3 tests/instance_test.py        (prints failures only; V=1 prints every check)"""
import os, sys, time, json, tempfile, shutil, subprocess, signal, socket, threading, atexit
SB = tempfile.mkdtemp(prefix='w10inst-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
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
from nfua_common import instance
SOCK, CFGF = SB + '/server.sock', SB + '/cfg.json'
json.dump({"pins": [T], "view": "details"}, open(CFGF, 'w'))
RUN = [sys.executable, ROOT + '/run.py']
ok = True; count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
PROCS = []
def start(*a):
    p = subprocess.Popen(RUN + list(a), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True); PROCS.append(p); return p
def run(*a, t=30):
    t0 = time.time(); p = subprocess.run(RUN + list(a), capture_output=True, text=True, timeout=t)
    return p.returncode, p.stdout.strip(), p.stderr.strip(), time.time() - t0
def status():
    rc, out, err, _ = run('--status'); return json.loads(out or '{}')
def wait(cond, t=15):
    end = time.time() + t
    while time.time() < end:
        if cond(): return True
        time.sleep(0.05)
    return False
def alive(p): return p.poll() is None
def mine():
    """pids of the Explorer processes of this test that still run"""
    return sorted(p.pid for p in PROCS if alive(p))
def cleanup():
    for p in PROCS:
        if alive(p):
            try: os.kill(p.pid, signal.SIGCONT); p.kill()
            except OSError: pass
    shutil.rmtree(SB, ignore_errors=True)
atexit.register(cleanup)

# ---------------------------------------------------------------- one resident copy
check('nothing runs at first', status().get('running') is False and instance.lock_pid('nfua-explorer') is None)
a = start('--background')
check('background start answers', wait(lambda: status().get('running') is True), a.stderr.read() if not alive(a) else '')
st = status()
check('status pid is the process', st.get('pid') == a.pid, (st.get('pid'), a.pid))
check('it holds the lifetime lock', instance.lock_pid('nfua-explorer') == a.pid and os.path.exists(SB + '/server.lock'))
check('no window yet', st['windows'] == [])
check('PING is answered', instance.ask(SOCK, 'PING') == 'PONG')
check('an unknown line gets the empty answer and opens nothing', instance.ask(SOCK, 'FROBNICATE\t' + T) == '' and status()['windows'] == [])
b = start('--background'); b.wait(20)
check('a second background start ends at once, exit 0', b.returncode == 0 and mine() == [a.pid], (b.returncode, mine()))
rc, out, err, dt = run(T + '/a')
check('a window request is handed over', rc == 0 and dt < 3 and [w['path'] for w in status()['windows']] == [T + '/a'], (rc, err, dt))
check('still one process', mine() == [a.pid])

# ---------------------------------------------------------------- --quit, then a start right after it
rc, out, err, dt = run('--quit'); c = start('--background')
check('--quit exits 0', rc == 0, (rc, err))
check('the start right after --quit becomes the new instance', wait(lambda: status().get('pid') == c.pid), status().get('pid'))
check('the old one ends', wait(lambda: not alive(a)) and a.returncode == 0, a.returncode)
check('the new one holds the lock', instance.lock_pid('nfua-explorer') == c.pid)
run('--quit'); check('quit again', wait(lambda: not alive(c)))
check('socket file gone after a normal end', wait(lambda: not os.path.exists(SOCK)))

# ---------------------------------------------------------------- two starts at once
p1, p2 = start(T + '/a'), start(T + '/b')
check('two starts at once: one process stays', wait(lambda: len(mine()) == 1 and len(status().get('windows', [])) == 2, 25), (mine(), status().get('windows')))
st = status()
check('... with both windows', sorted(w['path'] for w in st['windows']) == [T + '/a', T + '/b'], st['windows'])
check('... the other one ended with exit 0', sorted(x.returncode for x in (p1, p2) if not alive(x)) == [0])
keep = next(x for x in (p1, p2) if alive(x))
check('... and it is the lock holder', instance.lock_pid('nfua-explorer') == keep.pid == st['pid'])
three = [start(T + '/a') for _ in range(3)]
check('three more at once: all handed over', wait(lambda: all(not alive(x) for x in three) and len(status()['windows']) == 5, 25), len(status()['windows']))
check('still one process', mine() == [keep.pid])

# ---------------------------------------------------------------- a silent Explorer (stopped)
hidden_now = lambda: json.load(open(CFGF)).get('show_hidden')
os.kill(keep.pid, signal.SIGSTOP)
rc, out, err, dt = run('--status'); st = json.loads(out)
check('status of a silent Explorer: answers within 2 s, says so', rc == 0 and dt < 2 and st.get('running') is False and 'did not answer' in st.get('note', ''), (rc, dt, st.get('note')))
was = hidden_now()
rc, out, err, dt = run('--set', 'show_hidden=true')
check('--set to a silent Explorer: exit 1 with a line, the file is not written here', rc == 1 and 'did not answer' in err and hidden_now() == was and was is not True, (rc, err, was))
t0 = time.time(); s1 = start(T + '/b')
check('window request to a silent Explorer: a window process of its own comes up', wait(lambda: time.time() - t0 > 6) and alive(s1), s1.returncode)
check('... which is not the instance (lock stays with the silent one)', instance.lock_pid('nfua-explorer') == keep.pid)
os.kill(keep.pid, signal.SIGCONT)
check('the Explorer answers again after it wakes', wait(lambda: status().get('pid') == keep.pid))
check('... and did the window request it had taken (the known cost: that window twice)', wait(lambda: len(status()['windows']) == 6), len(status()['windows']))
check('... and the --set it had taken', wait(lambda: hidden_now() is True) and status()['settings']['show_hidden'] is True)
s1.terminate(); s1.wait(10)
check('the window process ended, the instance stays', mine() == [keep.pid] and status().get('pid') == keep.pid)
os.kill(keep.pid, signal.SIGSTOP)
rc, out, err, dt = run('--quit')
check('--quit to a silent Explorer: exit 1 with a line', rc == 1 and 'did not answer' in err, (rc, err))
b = start('--background'); b.wait(20)
check('background start beside a silent Explorer: no second resident copy', b.returncode == 0 and mine() == [keep.pid])
os.kill(keep.pid, signal.SIGCONT)
check('awake again it does the --quit it had taken', wait(lambda: not alive(keep)) and keep.returncode == 0, keep.returncode)

# ---------------------------------------------------------------- a stale socket file (killed Explorer)
d = start('--background'); wait(lambda: status().get('pid') == d.pid)
d.kill(); d.wait(10)
check('killed: the socket file is left behind, nobody holds the lock', os.path.exists(SOCK) and instance.lock_pid('nfua-explorer') is None)
check('status says not running', status().get('running') is False)
e = start('--background')
check('the next start takes the stale socket over', wait(lambda: status().get('pid') == e.pid), status())
run('--quit'); wait(lambda: not alive(e))

# ---------------------------------------------------------------- an Explorer from before the move (no lock)
got = []
def old_explorer():
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(SOCK); srv.listen(8); srv.settimeout(0.2)
    while not stop.is_set():
        try: c, _ = srv.accept()
        except OSError: continue
        line = c.recv(65536).decode().strip(); got.append(line); c.sendall(b'OK\n'); c.close()
    srv.close(); os.unlink(SOCK)
stop = threading.Event(); th = threading.Thread(target=old_explorer); th.start(); time.sleep(0.3)
rc, out, err, dt = run('--status'); st = json.loads(out or '{}')
check('old Explorer: --status says running, with a note, from the file', rc == 0 and st.get('running') is True and 'restart' in st.get('note', '') and 'settings' in st, (rc, out[:200], err))
was = json.load(open(CFGF)).get('view')
rc, out, err, dt = run('--set', 'view=large'); check('old Explorer: --set refused, file untouched', rc == 1 and 'restart' in err and json.load(open(CFGF)).get('view') == was != 'large', (rc, err))
rc, out, err, dt = run('--copy', T + '/a'); check('old Explorer: --copy refused', rc == 1 and 'restart' in err, (rc, err))
check('old Explorer: it never got a line it would take for a folder to open', all(x.startswith('PROPS:') for x in got) and got, got)
rc, out, err, dt = run(T + '/a'); check('old Explorer: a window request still goes to it', rc == 0 and got[-1] == 'OPEN\t' + T + '/a', (rc, got[-1:]))
stop.set(); th.join()

# ---------------------------------------------------------------- a running Explorer that answers a window request with an error
lock = instance.lock('nfua-explorer'); seen = []
def failing(line, pid):
    seen.append(line); return 'ERR failed' if line.startswith('OPEN') else None
srv = instance.SelectLineServer(SOCK, failing); srv.listen(); srv.start_thread()
t0 = time.time(); s2 = start(T + '/a')
check('window request answered with an error: a window process of its own comes up', wait(lambda: time.time() - t0 > 4) and alive(s2) and seen.count('OPEN\t' + T + '/a') >= 1, (s2.returncode, seen))
s2.terminate(); s2.wait(10); srv.stop(); time.sleep(0.3); os.close(lock)

check('no Explorer of this test is left', wait(lambda: mine() == []), mine())
print('%d checks, errors 0 -> %s' % (count, 'ALL OK' if ok else 'SOME FAILED'), flush=True)
sys.exit(0 if ok else 1)
