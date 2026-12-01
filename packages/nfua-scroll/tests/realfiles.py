#!/usr/bin/python3 -I
"""Snapshot of every REAL file the switch / undo could touch (system and the real home), taken
before the suite and compared after it: proves no test reached the real system.
  realfiles.py snap FILE      write the snapshot
  realfiles.py compare FILE   PASS / FAIL lines, one per path group
Read-only. The real home comes from the account, not from $HOME."""
import hashlib, json, os, pwd, sys

HOME = pwd.getpwuid(os.getuid()).pw_dir
SYSTEM = ['/usr/lib/xorg/modules/input/libinput_drv.so',
          '/usr/local/sbin/nfua-scroll-driver', '/etc/systemd/system/nfua-scroll-guard.service',
          '/etc/systemd/system/graphical.target.wants/nfua-scroll-guard.service',
          '/etc/systemd/system/multi-user.target.wants/nfua-scroll-guard.service',
          '/usr/lib/nfua/nfua-scroll/libinput_drv.so', '/usr/bin/nfua-scroll', '/usr/bin/nfua-scroll-watch',
          '/etc/xdg/xdg-nfua/autostart/nfua-scroll-watch.desktop']
DIRS = ['/var/lib/nfua-scroll', '/run/nfua-scroll', '/run/nfua-scroll/drop']
REFS = '/usr/lib/x86_64-linux-gnu/local-patches-backup'
HOMEFILES = [os.path.join(HOME, p) for p in (
    '.config/autostart/nfua-scroll.desktop', '.config/autostart/imwheel.desktop',
    '.local/bin/nfua-scroll', '.local/bin/nfua-scroll-watch',
    '.config/nfua/scroll/install-state.json', '.config/nfua/scroll/config.json')]


def fact(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as e:
        return 'unreadable: %s' % e.strerror
    if os.path.islink(path):
        return {'link': os.readlink(path)}
    if os.path.isdir(path):
        return {'dir': sorted(os.listdir(path)) if os.access(path, os.R_OK | os.X_OK) else 'unreadable'}
    out = {'size': st.st_size, 'mtime_ns': st.st_mtime_ns, 'mode': st.st_mode, 'uid': st.st_uid}
    try:
        with open(path, 'rb') as f:
            out['sha256'] = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        pass
    return out


def snapshot():
    groups = {'driver and guard (system)': SYSTEM, 'home: switch files': HOMEFILES}
    d = list(DIRS)
    for base in DIRS:
        f = fact(base)
        if isinstance(f, dict) and isinstance(f.get('dir'), list):
            d += [os.path.join(base, n) for n in f['dir']]
    groups['state and run folders (both names)'] = d
    try:
        refs = [os.path.join(REFS, n) for n in sorted(os.listdir(REFS)) if n.startswith('libinput_drv.so')]
    except OSError:
        refs = []
    groups['check-patches references'] = [REFS] + refs
    return {g: {p: fact(p) for p in paths} for g, paths in groups.items()}


def main(argv):
    if len(argv) != 3 or argv[1] not in ('snap', 'compare'):
        print(__doc__.strip()); return 2
    if argv[1] == 'snap':
        with open(argv[2], 'w') as f:
            json.dump(snapshot(), f)
        return 0
    before, after = json.load(open(argv[2])), snapshot()
    bad = 0
    for g in sorted(set(before) | set(after)):
        b, a = before.get(g, {}), after.get(g, {})
        diff = [p for p in sorted(set(b) | set(a)) if b.get(p) != a.get(p)]
        if diff:
            bad += 1
            print('FAIL: real system untouched by the suite: %s changed: %s' % (g, ', '.join(diff)))
        else:
            print('PASS: real system untouched by the suite: %s (%d paths)' % (g, len(a)))
    print('%d passed, %d failed' % (len(set(before) | set(after)) - bad, bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
