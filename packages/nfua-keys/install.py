#!/usr/bin/python3
"""Switch the lone-Win-key tap from xcape to nfua-keys, or back. The USER runs this.

  python3 <repo>/install.py           switch to nfua-keys:
        builds the helper if needed, links ~/.local/bin/nfua-keys and nfua-keys-watch,
        writes ~/.config/autostart/nfua-keys.desktop, marks xcape-meta.desktop Hidden=true,
        stops the running xcape of this display (by pid) and starts nfua-keys.
        Settings: any legacy settings folder is copied once to ~/.config/nfua/keys and
        then renamed to <legacy>.migrated-<date> (kept). Leftovers of the legacy names (autostart
        entry, ~/.local/bin links, old build output) are removed.
  python3 <repo>/install.py --undo    switch back to xcape:
        stops nfua-keys, removes its autostart entry and links (and legacy-name leftovers), renames any
        legacy settings folder back, shows xcape-meta.desktop again and starts
        xcape with the command line of that file.
  --no-start    change the files only (takes effect at the next log-on)
  --dry-run     print what would be done, change nothing
  python3 <repo>/install.py --system --destdir DIR
        the package layout for the distro (nfua_common Stage, contract K1), nothing else: the
        front end and the helper (nfua-keys-watch built there from nfua-keys.c + cadmenu.c, with
        the installed library's protected list baked in) in DIR/usr/lib/nfua/nfua-keys, the
        command DIR/usr/bin/nfua-keys and the NFUA session's login entry
        DIR/etc/xdg/xdg-nfua/autostart/nfua-keys.desktop (OnlyShowIn=XFCE;). No xcape step (the
        distro has none), no home folder, nothing started or stopped.

Nothing outside the home folder is touched; no package is installed or removed.
"""
import json, os, pwd, shlex, shutil, signal, subprocess, sys, time
HOME = os.environ.get('HOME') or pwd.getpwuid(os.getuid()).pw_dir
HERE = os.path.dirname(os.path.realpath(__file__))


def _find_lib():
    parent = os.path.dirname(HERE)
    cands = [os.environ.get('NFUA_COMMON') or '', os.path.join(parent, 'nfua-common')]
    try:
        cands += [os.path.join(parent, n) for n in sorted(os.listdir(parent)) if not n.endswith('-dev')]
    except OSError:
        pass
    for d in cands:
        if d and os.path.isfile(os.path.join(d, 'nfua_common', '__init__.py')):
            if d not in sys.path:
                sys.path.insert(0, d)
            return


_find_lib()
from nfua_common import apps, automation, installer, instance, legacy, paths, restart

CONF = os.environ.get('XDG_CONFIG_HOME') or os.path.join(HOME, '.config')
AUTOSTART = os.path.join(CONF, 'autostart')
OURS = os.path.join(AUTOSTART, 'nfua-keys.desktop')
XCAPE = os.path.join(AUTOSTART, 'xcape-meta.desktop')
_OLD = (legacy.old('name', 'nfua-keys') or apps.names('nfua-keys', 'folder')[1:] or [''])[0]
_OLD_WATCH = (legacy.old('name', 'nfua-keys-watch') or [''])[0]
OLD_AUTOSTART = os.path.join(AUTOSTART, _OLD + '.desktop') if _OLD else ''
OLD_DIR = os.path.join(CONF, _OLD) if _OLD else ''
STATE = paths.config_dir('keys', 'install-state.json')
OLD_STATE = os.path.join(OLD_DIR, 'install-state.json') if OLD_DIR else ''
BIN = os.path.join(HOME, '.local', 'bin')
LINKS = {'nfua-keys': os.path.join(HERE, 'nfua-keys'), 'nfua-keys-watch': os.path.join(HERE, 'nfua-keys-watch')}
OLD_LINKS = tuple(x for x in (_OLD, _OLD_WATCH) if x)
OLD_EXE = _OLD_WATCH
DRY = '--dry-run' in sys.argv

DESKTOP = """[Desktop Entry]
Type=Application
Name=Win key opens Start
Comment=A lone tap of the Win key opens the Start menu (no key is faked)
Exec=%s
Icon=input-keyboard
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
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        f.write(text)
    os.replace(tmp, path)


def hidden_line(text):
    return any(l.strip().replace(' ', '').lower() == 'hidden=true' for l in text.splitlines())


def set_hidden(path, hide):
    """Add or drop the Hidden=true line of an autostart file. True = the file was changed."""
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


def xcape_pids():
    """xcape processes of this user on THIS display (found by pid facts, never by name alone)."""
    out = []
    mine = instance.display_id()
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        p = '/proc/' + name
        try:
            if os.stat(p).st_uid != os.getuid():
                continue
            exe = os.path.basename(os.readlink(p + '/exe')).replace(' (deleted)', '')
            if exe != 'xcape':
                continue
            env = open(p + '/environ', 'rb').read().split(b'\0')
        except OSError:
            continue
        disp = next((e[8:].decode() for e in env if e.startswith(b'DISPLAY=')), '')
        if instance.display_id(disp) == mine:
            out.append(int(name))
    return out


def stop_xcape():
    pids = xcape_pids()
    for pid in pids:
        say('stop xcape pid %d (SIGTERM)' % pid)
        if not DRY:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    if not pids:
        print('xcape is not running on this display')
    if not DRY and pids:
        end = time.monotonic() + 3
        while time.monotonic() < end and xcape_pids():
            time.sleep(0.05)
        left = xcape_pids()
        if left:
            print('WARNING: xcape still runs (pid %s): a tap would toggle the menu twice. End it and '
                  'run install.py again.' % ', '.join(map(str, left)))
            return False
    return True


def state(new=None):
    if new is None:
        for f in (STATE, OLD_STATE):
            if not f:
                continue
            try:
                return json.load(open(f))
            except (OSError, ValueError):
                pass
        return {}
    write(STATE, json.dumps(new, indent=1) + '\n')


# Markers of a test run: the hidden harness (nfua_hidden), nfua-shell --test, the library's test modes.
TEST_MARKERS = ('NFUA_HIDDEN_DISPLAY', 'NFUA_HARNESS', 'NFUA_COMMON_HIDDEN', 'NFUA_COMMON_RESTART_TEST',
                'NFUA_SHELL_INSIDE_TEST', 'NFUA_HIDDEN_PID')


def _same(a, b):
    return bool(a) and bool(b) and os.path.realpath(a) == os.path.realpath(b)


def _inside(path, top):
    p, t = os.path.realpath(path), os.path.realpath(top)
    return p == t or p.startswith(t.rstrip('/') + '/')


def target_refusal(env=None, uid=None):
    """'' when this run may change what it targets; else the reason it may not.
    - A test run (any marker): only a throwaway home on the hidden screen: $NFUA_HIDDEN_DISPLAY set,
      DISPLAY is that screen (never :0), HOME and XDG_CONFIG_HOME not the real ones and not inside
      the real home's .config / .local. So an undo from a test never removes the user's Win key
      handling (incident 2026-11-16 15:58 in another project: a test undo hit the real install).
    - Otherwise the real home: only the user's own run: HOME (and XDG_CONFIG_HOME, if set) the
      account's real ones, not root, not an automation session (marker variables from
      nfua_common.automation; main() also calls automation.refuse() first)."""
    env = os.environ if env is None else env
    uid = os.getuid() if uid is None else uid
    try:
        real = pwd.getpwuid(uid).pw_dir
    except KeyError:
        return 'no account for uid %d' % uid
    home = env.get('HOME') or ''
    conf = env.get('XDG_CONFIG_HOME') or (os.path.join(home, '.config') if home else '')
    found = [m for m in TEST_MARKERS if env.get(m)]
    if found:
        hidden = env.get('NFUA_HIDDEN_DISPLAY') or ''
        disp = env.get('DISPLAY') or ''
        if not hidden or hidden.split('.')[0] in (':0', ''):
            return 'test run (%s) without a hidden screen' % ', '.join(found)
        if disp and disp.split('.')[0] != hidden.split('.')[0]:
            return 'test run on DISPLAY %s, not the hidden screen %s' % (disp, hidden)
        if not home or _same(home, real):
            return 'test run (%s) with the real HOME %s' % (', '.join(found), real)
        for top in (os.path.join(real, '.config'), os.path.join(real, '.local')):
            for what, path in (('HOME', home), ('XDG_CONFIG_HOME', conf)):
                if path and _inside(path, top):
                    return 'test run with %s inside the real %s' % (what, top)
        return ''
    if automation.session_problem(env):
        return 'an %s (%s)' % (automation.label(), ', '.join(automation.keys(env)))
    if uid == 0:
        return 'run as root (run it as your own user)'
    if not _same(home, real):
        return 'HOME is %r, not the real home %s' % (home, real)
    if env.get('XDG_CONFIG_HOME') and not _same(env['XDG_CONFIG_HOME'], os.path.join(real, '.config')):
        return 'XDG_CONFIG_HOME is %r, not %s/.config' % (env['XDG_CONFIG_HOME'], real)
    return ''


def move_config():
    """Settings of the legacy name: copied once to ~/.config/nfua/keys (paths.migrate), then the old
    folder is renamed to <legacy>.migrated-<date> (never deleted; the undo renames it back)."""
    if not OLD_DIR:
        return None
    try:
        res = paths.migrate('keys', OLD_DIR)
    except OSError as e:
        print('settings not copied from %s (%s): the old folder is left as it is' % (OLD_DIR, e))
        return None
    if res.get('done'):
        say('copied the settings %s -> %s' % (OLD_DIR, res['new']))
    if not os.path.isdir(OLD_DIR) or os.path.islink(OLD_DIR) or not os.path.isdir(res['new']):
        return None
    base = OLD_DIR + '.migrated-' + time.strftime('%Y%m%d')
    to, n = base, 1
    while os.path.lexists(to):
        n += 1
        to = '%s-%d' % (base, n)
    say('rename the old settings folder %s -> %s' % (OLD_DIR, to))
    if not DRY:
        os.rename(OLD_DIR, to)
    return to


def restore_config(st):
    """Undo: the old settings folder back under its own name (the new copy stays)."""
    if not OLD_DIR or os.path.lexists(OLD_DIR):
        return
    cands = [st.get('old_config_moved_to')] if st.get('old_config_moved_to') else []
    import glob
    cands += sorted(glob.glob(OLD_DIR + '.migrated-*'), key=os.path.getmtime, reverse=True)
    for c in cands:
        if c and os.path.isdir(c) and not os.path.islink(c):
            say('rename %s back to %s' % (c, OLD_DIR))
            if not DRY:
                os.rename(c, OLD_DIR)
            return


def remove_old_names():
    """Leftovers of the old name: autostart entry, ~/.local/bin links (only links: anything else
    stays), the old build output."""
    if OLD_AUTOSTART and os.path.exists(OLD_AUTOSTART):
        say('remove %s' % OLD_AUTOSTART)
        if not DRY:
            os.unlink(OLD_AUTOSTART)
    for name in OLD_LINKS:
        link = os.path.join(BIN, name)
        if os.path.islink(link):
            say('remove old link %s' % link)
            if not DRY:
                os.unlink(link)
    if OLD_EXE:
        stale = os.path.join(HERE, OLD_EXE)      # the old build output (untracked since the rename)
        if os.path.isfile(stale) and not os.path.islink(stale):
            say('remove the old build %s' % stale)
            if not DRY:
                os.unlink(stale)


HOTKEY_CMDS = {
    '<Primary><Super>t': '--toggle-top',
    '<Shift><Super>c': '--pick-color',
}


def _xfconf_get(prop):
    if not shutil.which('xfconf-query'):
        return None
    r = subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', prop],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def set_hotkeys(st):
    if not shutil.which('xfconf-query'):
        return
    before = st.setdefault('hotkeys_before', {})
    exe = os.path.join(BIN, 'nfua-keys')
    for k, flag in HOTKEY_CMDS.items():
        prop = '/commands/custom/' + k
        cmd = '%s %s' % (exe, flag)
        old = _xfconf_get(prop)
        if old == cmd:
            continue
        if k not in before and not (old and ('nfua-keys ' + flag in old)):
            before[k] = old
        say('bind %s -> %s' % (k, cmd))
        if not DRY:
            subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', prop,
                            '-n', '-t', 'string', '-s', cmd], capture_output=True, text=True)


def unset_hotkeys(st):
    if not shutil.which('xfconf-query'):
        return
    before = st.get('hotkeys_before') or {}
    for k, flag in HOTKEY_CMDS.items():
        prop = '/commands/custom/' + k
        cur = _xfconf_get(prop)
        if cur and ('nfua-keys ' + flag in cur):
            old = before.get(k)
            if old:
                say('restore %s -> %s' % (k, old))
                if not DRY:
                    subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', prop,
                                    '-n', '-t', 'string', '-s', old], capture_output=True, text=True)
            else:
                say('unbind %s' % k)
                if not DRY:
                    subprocess.run(['xfconf-query', '-c', 'xfce4-keyboard-shortcuts', '-p', prop, '-r'],
                                   capture_output=True, text=True)


def install(start):
    binary = LINKS['nfua-keys-watch']
    src = os.path.join(HERE, 'nfua-keys.c')
    if not os.path.exists(binary) or os.path.getmtime(binary) < os.path.getmtime(src):
        say('build %s' % binary)
        if not DRY and subprocess.run([os.path.join(HERE, 'build.sh')]).returncode != 0:
            print('build failed: nothing changed')
            return 1
    for name, target in LINKS.items():
        link = os.path.join(BIN, name)
        if os.path.islink(link) and os.readlink(link) == target:
            continue
        if os.path.lexists(link) and not os.path.islink(link):
            print('%s exists and is not a link: left alone, nothing changed' % link)
            return 1
        say('link %s -> %s' % (link, target))
        if not DRY:
            os.makedirs(BIN, exist_ok=True)
            if os.path.islink(link):
                os.unlink(link)
            os.symlink(target, link)
    write(OURS, DESKTOP % os.path.join(BIN, 'nfua-keys-watch'))
    st = state()
    moved = move_config()
    if moved:
        st['old_config_moved_to'] = moved
    remove_old_names()
    if set_hidden(XCAPE, True):
        st['hid_xcape'] = True
    set_hotkeys(st)
    st['installed'] = time.strftime('%Y-%m-%d %H:%M:%S')
    state(st)
    if not start:
        print('files changed; the running helper stays until the next log-on')
        return 0
    ok = stop_xcape()
    say('start nfua-keys (user unit nfua-keys)')
    if DRY:
        return 0
    rc = subprocess.run([LINKS['nfua-keys'], '--restart']).returncode
    if rc != 0:
        return rc
    if ok:
        print('done: a lone tap of the Win key now goes through nfua-keys. Back: install.py --undo')
    return 0 if ok else 1


def undo(start):
    st = state()
    if start:
        say('stop nfua-keys')
        if not DRY:
            subprocess.run([LINKS['nfua-keys'], '--quit'])
            restart.stop_unit('nfua-keys')
    if os.path.exists(OURS):
        say('remove %s' % OURS)
        if not DRY:
            os.unlink(OURS)
    unset_hotkeys(st)
    remove_old_names()
    restore_config(st)
    for name, target in LINKS.items():
        link = os.path.join(BIN, name)
        if os.path.islink(link) and os.readlink(link) == target:
            say('remove link %s' % link)
            if not DRY:
                os.unlink(link)
    # xcape back, if it is still installed. The xcape package may have been removed after the
    # switch (the user's choice): then the lone Win tap simply does nothing any more.
    try:
        text = open(XCAPE).read()
    except OSError:
        text = None
    exe = next((l.split('=', 1)[1] for l in (text or '').splitlines() if l.startswith('Exec=')), '')
    try:
        argv = shlex.split(exe)
    except ValueError:
        argv = []
    if text is not None and argv and not shutil.which(argv[0]):
        # keep its login entry hidden (an entry for a missing program) and the note that we hid it,
        # so `install.py --undo` run again after `sudo apt install xcape` finishes the job
        print('xcape is not installed: a lone tap of the Win key now does nothing (Alt+F1 and the Start\n'
              'button still open the menu; Win+key shortcuts are not affected).\n'
              'To have xcape back: sudo apt install xcape  and then run  install.py --undo  once more\n'
              '(it shows xcape\'s login entry again and starts it).')
        if st.get('hid_xcape'):
            state({'hid_xcape': True, 'undone': time.strftime('%Y-%m-%d %H:%M:%S')})
        print('undo done: nfua-keys is off')
        return 0
    if st.get('hid_xcape'):
        set_hidden(XCAPE, False)
    for f in (STATE, OLD_STATE):
        if f and os.path.exists(f):
            say('remove %s' % f)
            if not DRY:
                os.unlink(f)
    if not start:
        return 0
    if text is None:
        print('no %s: xcape not started' % XCAPE)
        return 1
    text = open(XCAPE).read()
    if hidden_line(text):
        print('%s is still Hidden=true (it was hidden before nfua-keys came): xcape not started' % XCAPE)
        return 0
    if not argv:
        print('no Exec line in %s' % XCAPE)
        return 1
    if xcape_pids():
        print('xcape already runs')
        return 0
    say('start: %s' % exe)
    if not DRY:
        try:
            restart.launch(argv)
        except OSError as e:
            print('xcape could not be started (%s): it starts at the next log-on' % e)
            return 0
        print('done: the Win key tap is xcape\'s again')
    return 0


def main():
    args = [a for a in sys.argv[1:] if a not in ('--dry-run', '--no-start', '--undo')]
    if args or '--help' in sys.argv:
        print(__doc__.strip())
        return 0 if '--help' in sys.argv else 2
    if not DRY:
        # the library's automation-session gate first (exit 3; walks parent processes when run as
        # root), then this switch's own rules
        automation.refuse('install.py')
    why = target_refusal()
    if why and not DRY:
        print('install.py: this is the switch the USER runs on the real desktop; refused: %s.\n'
              'Nothing was changed. Tests: a throwaway home on the hidden screen only;\n'
              'an %s may only use --dry-run.' % (why, automation.label()))
        return 1
    start = '--no-start' not in sys.argv
    if start and not DRY and not os.environ.get('DISPLAY'):
        print('install.py: no DISPLAY: run it in a terminal of the desktop, or with --no-start')
        return 1
    return undo(start) if '--undo' in sys.argv else install(start)


# the package's library folder (python3-nfua-common on the distro, nfua-iso's LIBRARY_DEST)
PACKAGED_LIBRARY = '/usr/lib/python3/dist-packages/nfua_common'
HELPER_SOURCES = ['nfua-keys.c', 'cadmenu.c']
HELPER_LIBS = ('-lX11', '-lXi', '-lXft', '-lfontconfig', '-lXrandr', '-lXRes', '-lm')


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package
    nfua-keys. The helper is compiled here like build.sh does, plus NFUA_KEYS_PROTECTED_FILE."""
    app = st.app_dir()
    st.file(app + '/nfua-keys', os.path.join(HERE, 'nfua-keys'), 0o755)
    st.file(app + '/LICENSE', os.path.join(HERE, 'LICENSE'))
    xft = subprocess.run(['pkg-config', '--cflags', 'xft'], capture_output=True, text=True, env=st.build_env())
    if xft.returncode != 0:
        st._refuse('pkg-config --cflags xft failed: %s' % (xft.stderr.strip() or 'exit %d' % xft.returncode))
    st.cc(app + '/nfua-keys-watch', HELPER_SOURCES,
          defines={'NFUA_KEYS_PROTECTED_FILE': PACKAGED_LIBRARY + '/data/protected.txt'},
          cflags=('-O2', '-Wall', '-Wextra') + tuple(shlex.split(xft.stdout)), libs=HELPER_LIBS)
    st.launcher('nfua-keys', script='nfua-keys')
    st.autostart('nfua-keys', Name='Win key opens Start',
                 Comment='A lone tap of the Win key opens the Start menu (no key is faked)',
                 Exec=app + '/nfua-keys-watch', Icon='input-keyboard')
    return 0


def _no_user_step():
    return 2


if __name__ == '__main__':
    if '--system' in sys.argv[1:]:                  # the package layout; before every user-install step
        sys.exit(installer.main_flags(sys.argv[1:], _no_user_step, _no_user_step, system=system, app='nfua-keys'))
    sys.exit(main())
