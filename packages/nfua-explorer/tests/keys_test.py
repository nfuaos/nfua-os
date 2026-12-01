"""`run.py --keys [--json]` and `copydialog.py keys [--json]` (Batch 2 follow-up of audit H-30): the
key tables without a running Explorer and without a screen, like the other shell apps' --keys
(nfua_common.cli).  DISPLAY unset, throwaway HOME and runtime folder, nothing started.
    python3 tests/keys_test.py        (exit 1 on failure; V=1 prints every check)"""
import json, os, pwd, shutil, subprocess, sys, tempfile, time
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SB = tempfile.mkdtemp(prefix='nfx-keys-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
os.makedirs(H + '/.config'); os.makedirs(SB + '/run', mode=0o700)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else repr(x)[:500], flush=True)


env = {k: v for k, v in os.environ.items()
       if not k.startswith(('NFUA_EXPLORER_', 'XDG_')) and k not in ('DISPLAY', 'WAYLAND_DISPLAY')}
env.update(HOME=H, XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache', XDG_DATA_HOME=H + '/.local/share',
           XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_SERVER='nfx-keys-test')


def run(script, *args):
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, script)] + list(args), env=env, cwd=ROOT,
                           capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired as e:      # e.g. an Explorer that took --keys for a start: killed
        r = subprocess.CompletedProcess(e.cmd, -9, e.stdout or '', 'timed out')
        r.stdout = r.stdout if isinstance(r.stdout, str) else r.stdout.decode(errors='replace')
    return r, time.monotonic() - t0


sys.path.insert(0, ROOT)
os.environ.update(HOME=H, XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache')
import hooks as HK  # noqa: E402  (finds the library)

r, took = run('run.py', '--keys')
rows = [ln for ln in r.stdout.splitlines() if ln.startswith('| `')]
check('--keys with no DISPLAY and no Explorer: exit 0, at once', r.returncode == 0 and took < 5.0,
      (r.returncode, took, r.stderr[-300:]))
check('... prints the README table: one row per settable key', len(rows) == len(HK.KEYS)
      and all(any(ln.startswith('| `%s` |' % k) for ln in rows) for k in HK.KEYS), r.stdout[:600])
r, _ = run('run.py', '--keys', '--json')
try:
    data = json.loads(r.stdout)
except ValueError:
    data = None
check('--keys --json: exit 0, every key with kind / default / help', r.returncode == 0 and isinstance(data, dict)
      and set(data) == set(HK.KEYS) and all({'kind', 'default', 'help'} <= set(v) for v in data.values()),
      (r.returncode, r.stdout[:400], r.stderr[-300:]))
check('... view lists its choices', (data or {}).get('view', {}).get('choices')
      == ['xlarge', 'large', 'medium', 'small', 'list', 'details'], (data or {}).get('view'))
check('... the same keys --get / --set take (none of the copy window\'s)', not set(data or {}) & set(HK.COPY_KEYS))
r, _ = run('run.py', '--keys', 'extra')
check('--keys with a stray word: usage error, exit 2', r.returncode == 2 and 'usage' in r.stderr, (r.returncode, r.stderr))
r, _ = run('copydialog.py', 'keys')
crow = [ln for ln in r.stdout.splitlines() if ln.startswith('| `')]
check('copydialog.py keys: the copy window\'s table', r.returncode == 0 and len(crow) == len(HK.COPY_KEYS)
      and all(any(ln.startswith('| `%s` |' % k) for ln in crow) for k in HK.COPY_KEYS), (r.returncode, r.stdout, r.stderr))
r, _ = run('copydialog.py', 'keys', '--json')
try:
    cdata = json.loads(r.stdout)
except ValueError:
    cdata = None
check('copydialog.py keys --json: every copy key', r.returncode == 0 and isinstance(cdata, dict)
      and set(cdata) == set(HK.COPY_KEYS), (r.returncode, r.stdout[:300], r.stderr[-300:]))
r, _ = run('copydialog.py', 'keys', 'x')
check('copydialog.py keys x: usage, exit 2', r.returncode == 2 and 'usage' in r.stderr, (r.returncode, r.stderr))
made = [os.path.join(dp, f) for dp, dn, fs in os.walk(SB) for f in fs]
check('nothing was started or written: no socket, no settings file', not os.listdir(SB + '/run') and not made,
      (os.listdir(SB + '/run'), made))

shutil.rmtree(SB, ignore_errors=True)
print('keys_test: %d checks, %d failed%s' % (count, len(failed), (': ' + '; '.join(failed)) if failed else ''), flush=True)
sys.exit(0 if ok else 1)
