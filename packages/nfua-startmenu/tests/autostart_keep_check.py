"""install.py keeps the user's on / off lines of the login autostart (Wave A 2026-11-27).

NFUA Startup's Low-RAM profile turns the menu's autostart off with Hidden=true (other tools with
X-GNOME-Autostart-enabled=false; Xfce marks X-XFCE-Autostart-Override). Before, install.py wrote the file
from a fixed text and a reinstall switched the menu back on. Screenless, in throwaway HOMEs; the real
home's autostart is checked to be untouched.
   autostart_keep_check.py INSTALL.py"""
import atexit, json, os, pwd, subprocess, sys, tempfile

INST = sys.argv[1]
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
REAL_AUT = os.path.join(REAL_HOME, '.config/autostart/nfua-startmenu.desktop')
ok = bad = 0


def check(name, cond, info=''):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('PASS ' if cond else 'FAIL ') + 'autostart: ' + name + ('' if cond else '  ' + str(info)), flush=True)


def sig(p):
    return os.lstat(p).st_mtime_ns if os.path.lexists(p) else None


real0 = sig(REAL_AUT)
ROOT = tempfile.mkdtemp(prefix='startmenu-autostart-')


@atexit.register
def _clean():
    if ROOT.startswith(tempfile.gettempdir() + os.sep) and '/startmenu-autostart-' in ROOT:
        subprocess.run(['rm', '-r', '--', ROOT])


assert os.path.realpath(ROOT) != os.path.realpath(REAL_HOME)
here = os.path.dirname(os.path.realpath(INST))
EXEC = 'Exec=/usr/bin/python3 %s --restart' % os.path.join(here, 'nfua-startmenu.py')
OLD_TEXT = ('[Desktop Entry]\nType=Application\nName=Start menu (background)\n'
            'Comment=Keeps the Start menu loaded so it opens instantly (user unit nfua-startmenu)\n'
            'Exec=/usr/bin/python3 /somewhere/else/nfua-startmenu.py --restart\nIcon=nfua-startmenu\n'
            'Terminal=false\nNoDisplay=true\n')


def home(name, files):
    h = os.path.join(ROOT, name)
    os.makedirs(os.path.join(h, '.config/autostart'))
    for rel, text in files.items():
        with open(os.path.join(h, '.config/autostart', rel), 'w') as f:
            f.write(text)
    return h


def inst(h, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('XDG_CONFIG_HOME', 'XDG_DATA_HOME'))}
    env['HOME'] = h
    return subprocess.run([sys.executable, INST, *a], capture_output=True, text=True, env=env, timeout=60)


def keys(path):
    out = {}
    for ln in open(path).read().splitlines():
        if '=' in ln:
            k, _s, v = ln.partition('=')
            out.setdefault(k, []).append(v)
    return out


# 1. switched off by NFUA Startup (Hidden=true) + another tool's line: a reinstall keeps both, Exec is the new one
h = home('off', {'nfua-startmenu.desktop': OLD_TEXT + 'Hidden=true\nX-GNOME-Autostart-enabled=false\n'})
ap = os.path.join(h, '.config/autostart/nfua-startmenu.desktop')
before = open(ap).read()
r = inst(h, '--dry-run')
check('--dry-run: the file is unchanged', r.returncode == 0 and open(ap).read() == before, r.stdout[-300:])
r = inst(h)
k = keys(ap)
check('reinstall over an entry switched off: Hidden=true and X-GNOME-Autostart-enabled=false kept (once each), '
      'Exec is this copy\'s', r.returncode == 0 and k.get('Hidden') == ['true']
      and k.get('X-GNOME-Autostart-enabled') == ['false'] and EXEC in open(ap).read(), (r.stdout[-400:], r.stderr[-300:], k))
st = json.loads(inst(h, '--status').stdout)
check('--status: current (the kept lines count as ours), names the kept lines',
      st.get('autostart_current') and st.get('autostart_user_keys') == {'Hidden': 'true', 'X-GNOME-Autostart-enabled': 'false'}, st)
r = inst(h)
check('a second install: the autostart is not written again', r.returncode == 0 and ('write ' + ap) not in r.stdout
      and keys(ap).get('Hidden') == ['true'], r.stdout[-300:])
r = inst(h, '--undo')
check('--undo removes our file also with the kept lines', r.returncode == 0 and not os.path.exists(ap), r.stdout[-300:])

# 2. an entry the user switched on again (Hidden=false) stays on; an Xfce override line stays as it is
h = home('on', {'nfua-startmenu.desktop': OLD_TEXT + 'Hidden=false\nX-XFCE-Autostart-Override=true\n'})
ap = os.path.join(h, '.config/autostart/nfua-startmenu.desktop')
r = inst(h)
k = keys(ap)
check('Hidden=false and X-XFCE-Autostart-Override=true kept as they are', r.returncode == 0
      and k.get('Hidden') == ['false'] and k.get('X-XFCE-Autostart-Override') == ['true'], k)

# 3. a plain entry: no on / off line is added
h = home('plain', {'nfua-startmenu.desktop': OLD_TEXT})
ap = os.path.join(h, '.config/autostart/nfua-startmenu.desktop')
r = inst(h)
k = keys(ap)
check('a plain entry gets no Hidden / enabled line', r.returncode == 0 and EXEC in open(ap).read()
      and not any(x in k for x in ('Hidden', 'X-GNOME-Autostart-enabled', 'X-XFCE-Autostart-Override')), k)

# 4. a fresh install: none either
h = home('fresh', {})
ap = os.path.join(h, '.config/autostart/nfua-startmenu.desktop')
r = inst(h)
check('a fresh install: the entry is on (no Hidden line)', r.returncode == 0 and os.path.isfile(ap)
      and 'Hidden' not in keys(ap), r.stdout[-300:])

# 5. only the old-name entry, switched off: the new entry is written off too
OLDN = 'win' + '7startmenu'
h = home('oldname', {OLDN + '.desktop': OLD_TEXT.replace('--restart', '--daemon') + 'Hidden=true\n'})
ap = os.path.join(h, '.config/autostart/nfua-startmenu.desktop')
r = inst(h)
check('the old-name entry was off: the new one is written with Hidden=true, the old one removed',
      r.returncode == 0 and keys(ap).get('Hidden') == ['true']
      and not os.path.exists(os.path.join(h, '.config/autostart', OLDN + '.desktop')), (r.stdout[-300:], keys(ap) if os.path.exists(ap) else None))

check('the real home\'s autostart untouched', sig(REAL_AUT) == real0, (real0, sig(REAL_AUT)))
print(f'{ok} passed, {bad} failed')
sys.exit(1 if bad else 0)
