"""The start when the X display is not there (yet) (library 0.2.38, nfua_common.x11.require_display):
- `run.py --background` on the xcb platform with a display that never answers (DISPLAY=:987, a number no
  harness hands out) waits briefly (NFUA_DISPLAY_WAIT=1 here) and exits 75 (EX_TEMPFAIL) with one clear
  line: no Qt abort, no core (RLIMIT_CORE 0), no lock or socket left, a later start is not blocked;
- offscreen (QT_QPA_PLATFORM=offscreen) nothing waits, also with that DISPLAY in the environment;
- on a private hidden screen (nfua_common.testing.hidden, :100 and up) it starts as before: --status
  answers "running", no wait line, --quit ends it.
Throwaway HOME and runtime folder; nothing reaches the real Explorer or the real screen.
    python3 tests/displaywait_test.py        (exit 1 on failure; V=1 prints every check)"""
import json, os, pwd, resource, subprocess, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = [sys.executable, os.path.join(ROOT, 'run.py')]
DEAD = ':987'                     # never :0-:99; nothing serves it
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else repr(x)[:700], flush=True)


def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(args, env, t=60):
    t0 = time.monotonic()
    p = subprocess.run(RUN + list(args), env=env, capture_output=True, text=True, timeout=t, preexec_fn=no_core)
    return p.returncode, p.stdout, p.stderr, time.monotonic() - t0


def status(env):
    rc, out, err, _ = run(['--status'], env)
    try:
        return json.loads(out or '{}')
    except ValueError:
        return {}


def wait(cond, t=20):
    end = time.monotonic() + t
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


# ------------------------------------------------------------------ inside the hidden session
if sys.argv[1:2] == ['--inner']:
    env = dict(os.environ)
    env.pop('NFUA_DISPLAY_WAIT', None)
    p = subprocess.Popen(RUN + ['--background', '--in-unit'], env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True, preexec_fn=no_core)
    up = wait(lambda: status(env).get('running') is True or p.poll() is not None)
    st = status(env)
    check('harness display %s: the Explorer starts as before (--status running)' % env.get('DISPLAY'),
          up and st.get('running') is True and st.get('pid') == p.pid, (p.poll(), st))
    run(['--quit'], env)
    try:
        rc = p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill(); rc = p.wait(5)                  # our own child, by its object (pid)
    err = p.stderr.read()
    check('harness display: --quit ends it with 0', rc == 0, (rc, err[-500:]))
    check('harness display: no display wait was needed', 'does not answer' not in err and 'no X display' not in err, err[-500:])
    print('inner: %d checks, %d failed' % (count, len(failed)), flush=True)
    sys.exit(0 if ok else 1)

# ------------------------------------------------------------------ outside: a display that never answers
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen                    # noqa: E402
offscreen.setup(app='nfua-explorer', sandbox=False)         # no DISPLAY, no session bus, no core dumps, NFUA_HARNESS
SB = tempfile.mkdtemp(prefix='nfx-dispwait-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'files'):
    os.makedirs(H + '/' + d)
os.makedirs(SB + '/run', mode=0o700)
base = dict(os.environ, HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config',
            XDG_CACHE_HOME=H + '/.cache', XDG_RUNTIME_DIR=SB + '/run', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
            NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FENCE=os.path.realpath(H + '/files'))
base.pop('WAYLAND_DISPLAY', None)
json.dump({'pins': [], 'view': 'details'}, open(SB + '/cfg.json', 'w'))
try:
    dead = dict(base, QT_QPA_PLATFORM='xcb', DISPLAY=DEAD, NFUA_DISPLAY_WAIT='1')
    rc, out, err, took = run(['--background', '--in-unit'], dead)
    check('no display: exits 75 (EX_TEMPFAIL), not a Qt abort', rc == 75, (rc, err[-700:]))
    check('no display: one clear line names the app and the display',
          'nfua-explorer: no X display %s' % DEAD in err and 'exit 75' in err, err[-700:])
    check('no display: Qt never tried to connect', 'could not connect to display' not in err, err[-700:])
    check('no display: it waited about NFUA_DISPLAY_WAIT (1 s), not for ever', 0.8 <= took < 20, took)
    check('no display: no signal, no core', rc >= 0, rc)
    check('no display: no socket left behind', not os.path.exists(SB + '/server.sock'))
    check('no display: --status says nothing runs', status(base).get('running') is False, status(base))

    # a folder start (not --background) goes the same way once no Explorer answers
    rc, out, err, took = run([H + '/files'], dead)
    check('no display, folder start: exits 75 with the line', rc == 75 and 'no X display' in err, (rc, err[-500:]))

    # offscreen: nothing to wait for, also with the dead DISPLAY in the environment
    off = dict(base, QT_QPA_PLATFORM='offscreen', DISPLAY=DEAD, NFUA_DISPLAY_WAIT='5')
    t0 = time.monotonic()
    p = subprocess.Popen(RUN + ['--background', '--in-unit'], env=off, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True, preexec_fn=no_core)
    up = wait(lambda: status(off).get('running') is True or p.poll() is not None)
    took = time.monotonic() - t0
    check('offscreen: starts at once, no display wait', up and p.poll() is None and took < 5, (p.poll(), took))
    run(['--quit'], off)
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        p.kill(); p.wait(5)
    err = p.stderr.read()
    check('offscreen: no wait line', 'does not answer' not in err and 'no X display' not in err, err[-500:])

    # the harness display (:100 and up): starts as before
    from nfua_common.testing import hidden                    # noqa: E402
    with hidden.Session(app='nfua-explorer', wm=False, quiet=True) as s:
        rc = s.run([sys.executable, os.path.abspath(__file__), '--inner'], timeout=120)
    check('harness display part passed', rc == 0, rc)
finally:
    import shutil
    shutil.rmtree(SB, ignore_errors=True)
print('displaywait: %d checks, %d failed%s' % (count, len(failed), (': ' + '; '.join(failed)) if failed else ''), flush=True)
sys.exit(0 if ok else 1)
