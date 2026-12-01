#!/usr/bin/python3 -I
"""Snapshot of every REAL file the switch / undo could touch (the real home) and the real helper's
processes on the real screens, taken
before the suite and compared after it: proves no test reached the real system.
  realfiles.py snap FILE      write the snapshot
  realfiles.py compare FILE   PASS / FAIL lines, one per path group
Read-only. The real home comes from the account, not from $HOME."""
import hashlib, json, os, pwd, sys

HOME = pwd.getpwuid(os.getuid()).pw_dir
HOMEFILES = [os.path.join(HOME, p) for p in (
    '.config/autostart/win10keys.desktop', '.config/autostart/nfua-keys.desktop', '.config/autostart/xcape-meta.desktop',
    '.local/bin/win10keys', '.local/bin/win10keys-watch', '.local/bin/nfua-keys', '.local/bin/nfua-keys-watch',
    '.config/win10keys/install-state.json', '.config/win10keys/config.json',
    '.config/nfua/keys/install-state.json', '.config/nfua/keys/config.json'
    )]


def real_helpers():
    """pids of this user's nfua-keys-watch / win10keys-watch / xcape whose DISPLAY is a real screen (:0 to :99)."""
    out = []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            if os.stat('/proc/' + name).st_uid != os.getuid():
                continue
            exe = os.path.basename(os.readlink('/proc/%s/exe' % name)).replace(' (deleted)', '')
            if exe not in ('nfua-keys-watch', 'win10keys-watch', 'xcape'):
                continue
            env = open('/proc/%s/environ' % name, 'rb').read().split(b'\0')
        except OSError:
            continue
        disp = next((e[8:].decode() for e in env if e.startswith(b'DISPLAY=')), '')
        num = disp.split(':')[-1].split('.')[0]
        if num.isdigit() and int(num) < 100:
            out.append('%s pid %s on %s' % (exe, name, disp))
    return sorted(out)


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
    out = {'home: switch files': {p: fact(p) for p in HOMEFILES}}
    out['helpers on the real screens'] = {'pids': real_helpers()}
    return out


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
            print('FAIL: real home and real helper untouched by the suite: %s changed: %s' % (g, ', '.join(diff)))
        else:
            print('PASS: real home and real helper untouched by the suite: %s (%d paths)' % (g, len(a)))
    print('%d passed, %d failed' % (len(set(before) | set(after)) - bad, bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
