#!/usr/bin/python3
"""Switch the wheel speed from imwheel to nfua-scroll, or back, or stage for packaging.

  python3 <repo>/install.py            the switch (asks for nothing; uses sudo for ONE step)
  python3 <repo>/install.py --undo     back to imwheel and the stock driver
  python3 <repo>/install.py --home-only   only the home-folder part, NO sudo, when the driver is
                    already switched (checked read-only): links, autostart entry, helper restarted.
  sudo -n python3 <repo>/install.py --root-tool [--undo] [--dry-run]
                    the installed root tool /usr/local/sbin/nfua-scroll-driver brought up to this
                    repository's copy (the old copy kept in /var/backups/nfua-scroll-tool; --undo puts
                    it back). Only while the guard is not armed. Nothing else is touched.
  python3 <repo>/install.py --system --destdir DIR
                    NFUA OS packaging (contract K1): builds nfua-scroll-watch and libinput_drv.so
                    offline from source and stages the package layout under DIR (nothing in HOME).
  --limit SECONDS   time to confirm after the next X start (default 300, 60 to 3600)
  --dry-run         print what would be done, change nothing

What the switch does:
  1. checks the built driver (driver/out/libinput_drv.so) against the installed stock file;
  2. sudo: keeps the stock driver, arms the one-shot fall-back guard, puts the patched driver in
     place (system/nfua-scroll-driver install; every system path is listed in README.md);
  3. home folder: links ~/.local/bin/nfua-scroll and nfua-scroll-watch, writes
     ~/.config/autostart/nfua-scroll.desktop, marks ~/.config/autostart/imwheel.desktop Hidden=true.
  imwheel keeps running until you log off. The patched driver and the helper start at the next
  log-on. THEN CONFIRM within the time limit: press a key and roll the wheel, and click
  "Keep it" in the notification, or run:  nfua-scroll --confirm
  If keyboard and mouse work, nothing happens without the confirmation except that it keeps
  asking (at each log-on; the countdown starts again at each boot). Only when no keyboard and
  mouse input arrives within the time limit does the stock driver come back by itself and the
  login screen restart once.
"""
import importlib.util, json, os, pwd, shlex, shutil, signal, subprocess, sys, time

TEST_MARKERS = ('NFUA_HIDDEN_DISPLAY', 'NFUA_HARNESS', 'NFUA_COMMON_HIDDEN', 'NFUA_COMMON_RESTART_TEST',
                'NFUA_SHELL_INSIDE_TEST', 'NFUA_HIDDEN_PID')
ROOT_STEPS = {'--root-tool': ('refresh-tool', 'refresh-tool --undo')}


def _find_library(here, env=None):
    """Find nfua_common: $NFUA_COMMON, sibling nfua-common, or installed."""
    env = os.environ if env is None else env
    parent = os.path.dirname(here)
    cands = [env.get('NFUA_COMMON'), os.path.join(parent, 'nfua-common')]
    try:
        cands += [os.path.join(parent, n) for n in sorted(os.listdir(parent)) if not n.endswith('-dev')]
    except OSError:
        pass
    for c in cands:
        if c and os.path.isfile(os.path.join(c, 'nfua_common', 'automation.py')):
            return c
    spec = importlib.util.find_spec('nfua_common.automation')
    if spec and spec.origin:
        return os.path.dirname(os.path.dirname(spec.origin))
    return ''


def _load_automation(me, env, here):
    """Load nfua_common.automation (refusing fail-closed if missing)."""
    lib = _find_library(here, env)
    if not lib:
        print('%s: refused: the nfua_common library (its automation-session gate) was not found. Nothing was changed.' % me)
        return None
    if os.geteuid() == 0:
        sys.dont_write_bytecode = True
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from nfua_common import automation
    return automation


def root_gate(me, env, here):
    """The library's agent-session gate for the real root step: nfua_common.automation.refuse()
    (exit 3; walks parent processes when run as root, closing the sudo bypass). Not found = refused."""
    auto = _load_automation(me, env, here)
    if auto is None:
        return 1
    auto.refuse(me, env)
    return 0


def root_tool_main(args, env=None):
    """sudo -n python3 install.py --root-tool [--undo] [--dry-run]: refresh /usr/local/sbin/nfua-scroll-driver.
    Handled BEFORE the rest of the library is imported (under sudo HOME is /root).
    Refused (real system, not --dry-run): agent env vars, test markers, root_gate, not root."""
    env = os.environ if env is None else env
    here = os.path.dirname(os.path.realpath(__file__))
    tool = os.path.join(here, 'system', 'nfua-scroll-driver')
    left = [a for a in args if a not in ('--root-tool', '--undo', '--dry-run')]
    if left:
        print('usage: sudo -n python3 %s --root-tool [--undo] [--dry-run]' % os.path.join(here, 'install.py'))
        return 2
    back, dry = '--undo' in args, '--dry-run' in args
    me = 'install.py --root-tool%s' % (' --undo' if back else '')
    fake = env.get('NFUA_SCROLL_ROOT') or ''
    fake_bin = env.get('NFUA_SCROLL_BIN') or ''
    markers = [m for m in TEST_MARKERS if env.get(m)]
    if fake:
        if not (fake_bin and markers):
            print('%s: refused: $NFUA_SCROLL_ROOT is for the test suite only (with $NFUA_SCROLL_BIN, inside a test harness)' % me)
            return 1
        if os.path.realpath(fake) == '/':
            print('%s: refused: a fake root of / is the real root' % me)
            return 1
    elif not dry:
        auto = _load_automation(me, env, here)
        if auto is None:
            return 1
        agent_keys = auto.keys(env)
        if agent_keys:
            print('%s: refused: an %s (%s): the USER runs this step. Nothing was changed.' % (me, auto.label(), ', '.join(agent_keys)))
            return 1
        if markers:
            print('%s: refused: a test run (%s) without a fake root. Nothing was changed.' % (me, ', '.join(markers)))
            return 1
        auto.refuse(me, env)
        if os.geteuid() != 0:
            print('%s: run it as root:  sudo -n python3 %s --root-tool%s' % (me, os.path.join(here, 'install.py'), ' --undo' if back else ''))
            return 1
    argv = ['/usr/bin/python3', '-I', '-B', tool] + ROOT_STEPS['--root-tool'][1 if back else 0].split() + (['--dry-run'] if dry else [])
    print('%s%s' % ('dry run: ' if dry else '', ' '.join(argv)), flush=True)
    return subprocess.run(argv, env=dict(env)).returncode


if __name__ == '__main__' and '--root-tool' in sys.argv[1:] and '--system' not in sys.argv[1:]:
    sys.exit(root_tool_main(sys.argv[1:]))

HERE = os.path.dirname(os.path.realpath(__file__))
_LIB = _find_library(HERE)
if _LIB and _LIB not in sys.path:
    sys.path.insert(0, _LIB)
from nfua_common import automation, installer, instance, paths, restart  # noqa: E402

APP = 'nfua-scroll'


# ---------------------------------------------------------------- the package (NFUA OS M3, contract K1)
def system(st):
    """install.py --system --destdir DIR: build and stage the nfua-scroll package under DIR."""
    app = st.app_dir()
    st.file(app + '/nfua-scroll', os.path.join(HERE, 'nfua-scroll'), 0o755)
    st.file(app + '/selftest.py', os.path.join(HERE, 'selftest.py'), 0o644)
    st.file(app + '/system/nfua-scroll-driver', os.path.join(HERE, 'system', 'nfua-scroll-driver'), 0o755)
    st.file(app + '/LICENSE', os.path.join(HERE, 'LICENSE'), 0o644)
    st.file(app + '/driver/LICENSE', os.path.join(HERE, 'driver', 'dl', 'LICENSE'), 0o644)
    st.cc(app + '/nfua-scroll-watch', ['nfua-scroll.c'], cflags=('-O2', '-Wall', '-Wextra'), libs=('-lX11', '-lXi', '-lm'))
    work = st.scratch('driver')
    out = os.path.join(work, 'out')
    dl = os.environ.get('NFUA_SCROLL_DL') or os.path.join(HERE, 'driver', 'dl')
    st.build(['bash', os.path.join(HERE, 'driver', 'build.sh')],
             cwd=os.path.join(HERE, 'driver'),
             env={'NFUA_SCROLL_DL': dl, 'NFUA_SCROLL_WORK': work, 'NFUA_SCROLL_OUT': out})
    st.file(app + '/libinput_drv.so', os.path.join(out, 'libinput_drv.so'), 0o644)
    st.file(app + '/build-info.json', os.path.join(out, 'build-info.json'), 0o644)
    st.launcher('nfua-scroll', script='nfua-scroll')
    st.launcher('nfua-scroll-watch', argv=[app + '/nfua-scroll-watch'])
    st.autostart('nfua-scroll-watch', Name='Mouse wheel speed',
                 Comment='Sets how many lines one notch of the mouse wheel scrolls',
                 Exec='nfua-scroll-watch', Icon='input-mouse')
    return 0


def _no_user_step():
    return 2


if __name__ == '__main__' and '--system' in sys.argv[1:]:
    sys.exit(installer.main_flags(sys.argv[1:], _no_user_step, _no_user_step, system=system, app=APP))

HOME = os.environ.get('HOME') or pwd.getpwuid(os.getuid()).pw_dir
CONF = os.environ.get('XDG_CONFIG_HOME') or os.path.join(HOME, '.config')
AUTOSTART = os.path.join(CONF, 'autostart')
OURS = os.path.join(AUTOSTART, 'nfua-scroll.desktop')
IMWHEEL = os.path.join(AUTOSTART, 'imwheel.desktop')
STATE = paths.config_dir('scroll', 'install-state.json')
BIN = os.path.join(HOME, '.local', 'bin')
LINKS = {'nfua-scroll': os.path.join(HERE, 'nfua-scroll'), 'nfua-scroll-watch': os.path.join(HERE, 'nfua-scroll-watch')}
TOOL = os.path.join(HERE, 'system', 'nfua-scroll-driver')        # the root part
BUILT = os.path.join(HERE, 'driver', 'out', 'libinput_drv.so')
INFO = os.path.join(HERE, 'driver', 'out', 'build-info.json')
FAKE_ROOT = os.environ.get('NFUA_SCROLL_ROOT', '')   # tests: a throwaway tree, no sudo
FAKE_BIN = os.environ.get('NFUA_SCROLL_BIN', '')
DRY = '--dry-run' in sys.argv
HOME_ONLY = '--home-only' in sys.argv

DESKTOP = """[Desktop Entry]
Type=Application
Name=Mouse wheel speed
Comment=Sets how many lines one notch of the mouse wheel scrolls
Exec=%s
Icon=input-mouse
NoDisplay=true
OnlyShowIn=XFCE;
"""


def say(text):
    print(('would: ' if DRY else '') + text)


def write(path, text):
    say('write %s' % path)
    if DRY:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def hidden_line(text):
    return any(l.strip().replace(' ', '').lower() == 'hidden=true' for l in text.splitlines())


def set_hidden(path, hide):
    try:
        text = open(path).read()
    except OSError:
        return False
    if hidden_line(text) == hide:
        return False
    lines = [l for l in text.splitlines() if l.strip().replace(' ', '').lower() not in ('hidden=true', 'hidden=false')]
    if hide:
        lines.append('Hidden=true')
    write(path, '\n'.join(lines) + '\n')
    return True


def imwheel_pids():
    """imwheel processes of this user on THIS display (by pid facts, never by name alone)."""
    out, mine = [], instance.display_id()
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        p = '/proc/' + name
        try:
            if os.stat(p).st_uid != os.getuid():
                continue
            if os.path.basename(os.readlink(p + '/exe')).replace(' (deleted)', '') != 'imwheel':
                continue
            env = open(p + '/environ', 'rb').read().split(b'\0')
        except OSError:
            continue
        disp = next((e[8:].decode() for e in env if e.startswith(b'DISPLAY=')), '')
        if instance.display_id(disp) == mine:
            out.append(int(name))
    return out


def state(new=None):
    if new is None:
        try:
            return json.load(open(STATE))
        except (OSError, ValueError):
            return {}
    write(STATE, json.dumps(new, indent=1) + '\n')


def real_system_refusal(env=None, uid=None):
    """'' when the REAL system may be changed (real sudo); else the reason it may not.
    Real sudo only for the user's own run: no test marker of any kind, HOME (and XDG_CONFIG_HOME,
    if set) the account's real home, not root, not an agent session. A test that forgets its fake
    root therefore stops here instead of swapping the user's X input driver."""
    env = os.environ if env is None else env
    uid = os.getuid() if uid is None else uid
    found = [m for m in TEST_MARKERS if env.get(m)]
    if found:
        return 'test run (%s)' % ', '.join(found)
    if automation.session_problem(env):
        return 'an %s (%s)' % (automation.label(), ', '.join(automation.keys(env)))
    if uid == 0:
        return 'run as root (run it as your own user; it asks sudo for the one system step)'
    try:
        real = pwd.getpwuid(uid).pw_dir
    except KeyError:
        return 'no account for uid %d' % uid
    home = env.get('HOME') or ''
    if not home or os.path.realpath(home) != os.path.realpath(real):
        return 'HOME is %r, not the real home %s' % (home, real)
    conf = env.get('XDG_CONFIG_HOME')
    if conf and os.path.realpath(conf) != os.path.realpath(os.path.join(real, '.config')):
        return 'XDG_CONFIG_HOME is %r, not %s/.config' % (conf, real)
    return ''


def root_tool(*args):
    """The one privileged step. In a test tree it runs as the test user against $NFUA_SCROLL_ROOT;
    real sudo only when real_system_refusal() is empty (checked again here, right before sudo)."""
    argv = ['/usr/bin/python3', '-I', TOOL] + list(args)
    if not FAKE_ROOT:
        why = real_system_refusal()
        if why and not DRY:
            print('install.py: refused to use sudo on the real system: %s' % why)
            return 1
        argv = ['sudo'] + argv
    say(' '.join(shlex.quote(a) for a in argv))
    if DRY:
        return 0
    return subprocess.run(argv).returncode


def home_links():
    """Links of the new names; 1 when a non-link stands in the way (nothing changed)."""
    for name, target in LINKS.items():
        link = os.path.join(BIN, name)
        if os.path.lexists(link) and not os.path.islink(link):
            print('%s exists and is not a link: left alone, nothing changed' % link)
            return 1
    for name, target in LINKS.items():
        link = os.path.join(BIN, name)
        if os.path.islink(link) and os.readlink(link) == target:
            continue
        say('link %s -> %s' % (link, target))
        if not DRY:
            os.makedirs(BIN, exist_ok=True)
            if os.path.islink(link):
                os.unlink(link)
            os.symlink(target, link)
    return 0


def home_only():
    """The home-folder part only, no sudo (the driver must already be switched)."""
    if not os.path.exists(LINKS['nfua-scroll-watch']):
        print('missing %s: run ./build.sh first; nothing changed' % LINKS['nfua-scroll-watch'])
        return 1
    try:
        r = subprocess.run(['/usr/bin/python3', '-I', TOOL, 'status'], capture_output=True, text=True, timeout=10)
        installed = bool(json.loads(r.stdout).get('installed'))
    except (OSError, ValueError, subprocess.SubprocessError):
        installed = False
    if not installed:
        print('the patched driver is not switched on: run the full switch (install.py without --home-only); nothing changed')
        return 1
    if home_links():
        return 1
    write(OURS, DESKTOP % os.path.join(BIN, 'nfua-scroll-watch'))
    st = state()
    st['home_only'] = time.strftime('%Y-%m-%d %H:%M:%S')
    state(st)
    if not os.environ.get('DISPLAY'):
        print('files changed (no desktop): the helper starts at the next log-on')
        return 0
    say('restart nfua-scroll (user unit nfua-scroll)')
    if DRY:
        return 0
    rc = subprocess.run([LINKS['nfua-scroll'], '--restart']).returncode
    if rc == 0:
        print('done. Status: nfua-scroll --status')
    return rc


def install(limit):
    for f in (BUILT, INFO, LINKS['nfua-scroll-watch']):
        if not os.path.exists(f):
            print('missing %s: run driver/build.sh and ./build.sh first; nothing changed' % f)
            return 1
    r = subprocess.run(['/usr/bin/python3', '-I', TOOL, 'verify', BUILT, INFO], capture_output=True, text=True)
    print(r.stdout.rstrip())
    if r.returncode != 0:
        print('the built driver did not pass the checks: nothing changed')
        return 1
    for name, target in LINKS.items():
        link = os.path.join(BIN, name)
        if os.path.lexists(link) and not os.path.islink(link):
            print('%s exists and is not a link: left alone, nothing changed' % link)
            return 1
    args = ['install', BUILT, INFO] + (['--limit', str(limit)] if limit else [])
    if root_tool(*args) != 0:
        print('the driver was NOT switched; the home folder was not changed either')
        return 1
    home_links()
    write(OURS, DESKTOP % os.path.join(BIN, 'nfua-scroll-watch'))
    st = state()
    if set_hidden(IMWHEEL, True):
        st['hid_imwheel'] = True
    st['installed'] = time.strftime('%Y-%m-%d %H:%M:%S')
    state(st)
    if DRY:
        print('(dry run: nothing was changed)')
        return 0
    print('\nSwitched. Nothing changes in this session: imwheel keeps running until you log off.\n'
          'NEXT: log off and on (or restart). Then press a key and roll the wheel; a notification asks\n'
          '"does everything work?": click "Keep it", or run   nfua-scroll --confirm\n'
          'Log in within %d s of the login screen appearing. If keyboard and mouse work, nothing happens\n'
          'without the confirmation except that it keeps asking (each log-on; new countdown each boot).\n'
          'Only when no keyboard and mouse input arrives in time does the original driver come back by\n'
          'itself and the login screen restart once. Back to imwheel: install.py --undo' % (limit or 300))
    return 0


def undo():
    st = state()
    rc = root_tool('restore')
    if rc != 0:
        print('the system part of the undo failed (see above); the home folder part follows anyway')
    say('stop nfua-scroll (the plain wheel stays)')
    if not DRY:
        subprocess.run([LINKS['nfua-scroll'], '--quit'])
        restart.stop_unit('nfua-scroll')
    if os.path.exists(OURS):
        say('remove %s' % OURS)
        if not DRY:
            os.unlink(OURS)
    for name, target in LINKS.items():
        link = os.path.join(BIN, name)
        if os.path.islink(link) and os.readlink(link) == target:
            say('remove link %s' % link)
            if not DRY:
                os.unlink(link)
    # imwheel back, if it is still installed. The imwheel package may have been removed after the
    # switch (the user's choice): then the stock driver comes back and the wheel stays plain.
    try:
        text = open(IMWHEEL).read()
    except OSError:
        text = None
    exe = next((l.split('=', 1)[1] for l in (text or '').splitlines() if l.startswith('Exec=')), '')
    try:
        argv = shlex.split(exe)
    except ValueError:
        argv = []
    if text is not None and argv and not shutil.which(argv[0]):
        print('imwheel is not installed: the stock driver comes back, and the wheel scrolls 1 step per notch.\n'
              'For the old 3x wheel: sudo apt install imwheel  and then run  install.py --undo  once more\n'
              '(it shows imwheel\'s login entry again and starts it).')
        if st.get('hid_imwheel'):
            state({'hid_imwheel': True, 'undone': time.strftime('%Y-%m-%d %H:%M:%S')})
        print('undo done: the stock driver is active from the next X start')
        return rc
    if st.get('hid_imwheel'):
        set_hidden(IMWHEEL, False)
    if os.path.exists(STATE):
        say('remove %s' % STATE)
        if not DRY:
            os.unlink(STATE)
    if text is None:
        print('no %s: imwheel not started' % IMWHEEL)
        print('undo done: the stock driver is active from the next X start')
        return rc
    text = open(IMWHEEL).read()
    if hidden_line(text):
        print('%s is still Hidden=true (hidden before nfua-scroll came): imwheel not started' % IMWHEEL)
        return rc
    if imwheel_pids():
        print('imwheel runs already')
    elif os.environ.get('DISPLAY') and argv:
        say('start: %s' % exe)
        if not DRY:
            try:
                restart.launch(argv)
            except OSError as e:
                print('imwheel could not be started (%s): it starts at the next log-on' % e)
    print('undo done: imwheel does the wheel again; the stock driver is active from the next X start')
    return rc


def main():
    args = sys.argv[1:]
    limit = 0
    if '--limit' in args:
        i = args.index('--limit')
        try:
            limit = int(args[i + 1])
        except (IndexError, ValueError):
            limit = -1
        if not 60 <= limit <= 3600:
            print('--limit SECONDS: 60 to 3600')
            return 2
        del args[i:i + 2]
    left = [a for a in args if a not in ('--dry-run', '--undo', '--home-only')]
    if left or '--help' in sys.argv:
        print(__doc__.strip())
        return 0 if '--help' in sys.argv else 2
    inside_test = bool(os.environ.get('NFUA_HIDDEN_DISPLAY')) and bool(FAKE_ROOT) and bool(FAKE_BIN)
    if FAKE_ROOT and not inside_test:
        print('install.py: $NFUA_SCROLL_ROOT is for the test suite only (with $NFUA_HIDDEN_DISPLAY and $NFUA_SCROLL_BIN)')
        return 1
    if not FAKE_ROOT and not DRY:
        automation.refuse('install.py')
        why = real_system_refusal()
        if why:
            print('install.py: this is the switch the USER runs on the real system; refused: %s.\n'
                  'Nothing was changed. Tests: set $NFUA_SCROLL_ROOT (fake root) inside the hidden harness;\n'
                  'an %s may only use --dry-run.' % (why, automation.label()))
            return 1
    if HOME_ONLY and '--undo' in args:
        print('--home-only is for the switch only (the undo always puts the stock driver back)')
        return 2
    if HOME_ONLY:
        return home_only()
    return undo() if '--undo' in args else install(limit)


if __name__ == '__main__':
    sys.exit(main())
