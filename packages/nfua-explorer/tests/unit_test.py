"""The Explorer's background copy is the fixed user unit nfua-explorer, "File Explorer (background)"
(notes/briefs/fixed-unit-names.md): run.py --background hands itself to the library's restart helper;
never a numbered copy, never a second copy, never inside a unit that already runs it.  Only in the
library's restart test mode ($NFUA_COMMON_RESTART_TEST: systemd is never touched, the unit is written
down and the command started detached).  Throwaway HOME, socket and config; offscreen.
    python3 tests/unit_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, subprocess, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10unit-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'):
    os.makedirs(H + '/' + d)
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import automation
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REC = SB + '/units.jsonl'
json.dump({"pins": [H], "view": "details", "features": {"fast_start": True}}, open(SB + '/cfg.json', 'w'))
env = dict(os.environ, HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config',
           XDG_CACHE_HOME=H + '/.cache', XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen',
           NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_COMMON_RESTART_TEST=REC,
           NFUA_EXPLORER_UNIT_TEST='1', ANTIGRAVITY_AGENT='1', AGY_ACCOUNT='test')
for k in ('DISPLAY', 'INVOCATION_ID'):
    env.pop(k, None)
RUN = [sys.executable, os.path.join(ROOT, 'run.py')]
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


def records():
    try:
        return [json.loads(l) for l in open(REC)]
    except OSError:
        return []


def ping():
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


# NFUA Startup switched the login item off before this login (a Low-RAM profile: Hidden=true added
# after the last line, the XDG way), and the entry still names an older folder: the start keeps the
# off switch and only brings the Exec line up to date (2026-11-26: the Explorer's start rewrote the
# entry without Hidden=true, so Low-RAM's "File Explorer (fast start)" came back on after a reboot)
af = H + '/.config/autostart/nfua-explorer-background.desktop'
os.makedirs(os.path.dirname(af))
open(af, 'w').write('[Desktop Entry]\nType=Application\nName=File Explorer (background)\n'
                    'Exec=/usr/bin/python3 /old/place/run.py --background\nNoDisplay=true\nHidden=true\n')
r = subprocess.run(RUN + ['--background'], env=env, capture_output=True, text=True, timeout=30)
starts = [x for x in records() if x.get('op') == 'start']
check('run.py --background: handed to the library, exits at once', r.returncode == 0 and len(starts) == 1, (r.returncode, r.stderr[-300:], records()))
s = starts[0] if starts else {}
check('... as the fixed unit nfua-explorer, "File Explorer (background)", not a numbered one',
      s.get('unit') == 'nfua-explorer' and s.get('fixed') is True and s.get('description') == 'File Explorer (background)', s)
check('... the unit runs run.py --background --in-unit', s.get('argv', [])[-3:] == [os.path.join(ROOT, 'run.py'), '--background', '--in-unit'],
      s.get('argv'))
check('... no agent variable travels into it', not any(automation.is_marker(k) for k in s.get('env', [])),
      [k for k in s.get('env', []) if automation.is_marker(k)])
check('the started copy comes up (detached in test mode)', wait(ping, 30))
CANON = ('[Desktop Entry]\nType=Application\nName=File Explorer (background)\n'
         'Exec=/usr/bin/python3 %s/run.py --background\nNoDisplay=true\n' % os.path.realpath(ROOT))
txt = open(af).read()
check('an Explorer start keeps the off switch NFUA Startup put on its login item (Hidden=true)',
      txt == CANON + 'Hidden=true\n', txt)
n = len(records())
r = subprocess.run(RUN + ['--background'], env=env, capture_output=True, text=True, timeout=30)
check('a second --background while it runs: nothing started, nothing stopped', r.returncode == 0 and len(records()) == n, records()[n:])
r = subprocess.run(RUN + ['--background'], env=dict(env, INVOCATION_ID='x'), capture_output=True, text=True, timeout=30)
check('inside a unit (INVOCATION_ID, as win10shell --restart starts it): runs in place, no new unit',
      r.returncode == 0 and len(records()) == n, records()[n:])
txt = open(af).read() if os.path.exists(af) else ''
check('the autostart entry: plain name, --background (which becomes the unit)', 'Name=File Explorer (background)' in txt
      and 'run.py --background' in txt and 'Windows' not in txt, txt)
subprocess.run(RUN + ['--quit'], env=env, capture_output=True, text=True, timeout=30)
check('--quit ends it', wait(lambda: not ping(), 20))


# sync_autostart itself (it runs at every start), on a second throwaway home
H2 = SB + '/home2'
AS2 = H2 + '/.config/autostart'
os.makedirs(AS2)
env2 = dict(env, HOME=H2, XDG_CONFIG_HOME=H2 + '/.config', XDG_DATA_HOME=H2 + '/.local/share', XDG_CACHE_HOME=H2 + '/.cache')
names = subprocess.run([sys.executable, '-c', 'import sys, os; sys.path.insert(0, sys.argv[1]); import explorer; '
                        'print(explorer.AUTOSTART); print(explorer.OLD_AUTOSTART)', ROOT],
                       env=env2, capture_output=True, text=True, timeout=60).stdout.split()
af2 = AS2 + '/nfua-explorer-background.desktop'
old2 = names[1] if len(names) == 2 else AS2 + '/missing'          # the entry's name from before the rename
check('the entry names live in the throwaway home', names[:1] == [af2] and os.path.dirname(old2) == AS2, names)


def sync():
    r = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import explorer; '
                        'explorer.sync_autostart({"features": {"fast_start": True}})', ROOT],
                       env=env2, capture_output=True, text=True, timeout=60)
    if r.returncode:
        check('sync_autostart runs', False, r.stderr[-300:])


def rd(p):
    return open(p).read() if os.path.exists(p) else None


def startup_on(text):
    """NFUA Startup's on switch: the Hidden line removed (inifile.set_key(text, DE, 'Hidden', None))."""
    return ''.join(l for l in text.splitlines(True) if l.strip() != 'Hidden=true')


sync()
check('no entry yet + Fast start: the entry is written, switched on', rd(af2) == CANON, rd(af2))
open(af2, 'w').write(CANON + 'Hidden=true\n')                      # NFUA Startup: off (profile or untick)
st = os.stat(af2).st_mtime_ns
for n in range(3):                                                   # three "reboots": the Explorer starts each time
    sync()
check('switched off in NFUA Startup: three Explorer starts leave the file untouched (byte for byte, not rewritten)',
      rd(af2) == CANON + 'Hidden=true\n' and os.stat(af2).st_mtime_ns == st, rd(af2))
open(af2, 'w').write(CANON.replace('NoDisplay=true\n', 'NoDisplay=true\nX-GNOME-Autostart-enabled=false\n'))
sync()
check('the older off key (X-GNOME-Autostart-enabled=false) also stays off', rd(af2) == CANON + 'Hidden=true\n', rd(af2))
open(af2, 'w').write(startup_on(rd(af2)))                            # the user turns fast start back on in NFUA Startup
sync()
check('turned back on in NFUA Startup: an Explorer start keeps it on (full control)', rd(af2) == CANON, rd(af2))
os.remove(af2)
open(old2, 'w').write('[Desktop Entry]\nExec=/x/run.py --background\nHidden=true\n')
sync()
check('an entry of the old name switched off: the new name takes the off switch along, the old one goes',
      rd(af2) == CANON + 'Hidden=true\n' and not os.path.exists(old2), (rd(af2), os.listdir(AS2)))
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
sys.exit(0 if ok else 1)
