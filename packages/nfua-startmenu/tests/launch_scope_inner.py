"""Programs started from the menu go into their own transient scope, not the menu's unit (2026-11-19:
the fixed unit name win7startmenu stayed taken after a reload while programs it had started still ran
in it). Run by sandbox_inner.py inside the sandbox. Stand-ins only: a fake `systemd-run` first on PATH
and a fake manager socket in a private runtime folder; the real user manager is never asked.
Prints PASS / FAIL lines."""
import importlib.util, os, re, stat, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp(prefix='w7m-scope.')
BIN, RT, REC, MARK = os.path.join(T, 'bin'), os.path.join(T, 'run'), os.path.join(T, 'calls'), os.path.join(T, 'started')
os.makedirs(BIN); os.makedirs(os.path.join(RT, 'systemd'))
open(os.path.join(RT, 'systemd', 'private'), 'w').close()      # a stand-in for the manager's socket
fake = os.path.join(BIN, 'systemd-run')
with open(fake, 'w') as f:      # records its arguments, then runs what follows "--" (as systemd-run --scope does)
    f.write('#!/bin/sh\nprintf "%%s\\n" "$*" >> %s\nwhile [ "$1" != "--" ]; do shift; done; shift\nexec "$@"\n' % REC)
os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
os.environ.update(PATH=BIN + os.pathsep + os.environ['PATH'], XDG_RUNTIME_DIR=RT)
os.environ.pop('NFUA_STARTMENU_DRYRUN', None)

spec = importlib.util.spec_from_file_location('w7m', os.path.join(HERE, 'nfua-startmenu.py'))
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
w7.DRYRUN = False
ok = True


def out(cond, name, info=''):
    global ok
    ok &= bool(cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else ' %r' % (info,)), flush=True)


a = w7.scope_argv(['/usr/bin/my-app.bin', '--x'])
out(a[0] == fake and a[1:6] == ['--user', '--scope', '--collect', '--quiet', '--slice=app.slice'] and a[-3:] == ['--', '/usr/bin/my-app.bin', '--x'],
    'launch: own transient scope in app.slice, collected when it ends', a)
u = [x for x in a if x.startswith('--unit=')]
out(u and re.fullmatch(r'--unit=app-startmenu-my_app_bin-[0-9a-f]{8}', u[0]), 'launch: unit name app-startmenu-<program>-<id>', u)
out(w7.scope_argv(['a'])[6] != w7.scope_argv(['a'])[6], 'launch: every start gets its own scope name')
out(w7.scope_argv(['prog'], env=dict(os.environ, XDG_RUNTIME_DIR=os.path.join(T, 'none'))) == ['prog'],
    'launch: no user manager -> started plainly as before')
out(w7.scope_argv(['prog'], env=dict(os.environ, PATH='/nonexistent')) == ['prog'], 'launch: no systemd-run -> started plainly')
w7.run(['/bin/sh', '-c', 'echo yes > %s' % MARK])
end = time.monotonic() + 5
while time.monotonic() < end and not os.path.exists(MARK):
    time.sleep(0.05)
calls = open(REC).read() if os.path.exists(REC) else ''
out(os.path.exists(MARK) and '--scope' in calls and 'app-startmenu-sh-' in calls, 'run(): the program starts through the scope wrapper', calls)
import shutil
shutil.rmtree(T)
sys.exit(0 if ok else 1)
