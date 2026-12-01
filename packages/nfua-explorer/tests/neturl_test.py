"""Network addresses from outside: run.py / the socket's OPEN take smb://, \\\\server\\share,
sftp://, ssh:// (mounted the address bar's way, then the window goes there) and ftp:// (a
message: no FTP file system here).  NO real network mount: shares go through gvfs (no root since
2026-11-20): a stand-in mount helper (NFUA_EXPLORER_NETMOUNT) and a stand-in `gio` on the PATH play
gvfs (a share = a folder appearing in a fake gvfs-fuse folder, NFUA_EXPLORER_GVFS_DIR), a stand-in `sshfs`, and a trap `sudo` that refuses
everything and writes it down; all write down what they got.
Real Explorer processes, offscreen, throwaway HOME and socket.
    python3 tests/neturl_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, subprocess, atexit, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10net-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
os.makedirs(SB + '/bin'); os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)        # offscreen forced, no DISPLAY
LOG = SB + '/standin.log'
GV = SB + '/gvfs'; os.makedirs(GV)
SUDO = '''#!/bin/sh
# trap sudo: nothing here may need root; any call is written down and refused
echo "sudo $*" >> "%(log)s"; echo "stand-in sudo: refused $*" >&2; exit 1
''' % {'log': LOG}
GIO = '''#!/bin/sh
# stand-in gio: "gio mount smb://HOST/SHARE/" or "sftp://[user@]HOST[:port]/" makes its gvfs-fuse folder; badhost fails
echo "gio $*" >> "%(log)s"
if [ "$1" = mount ] && [ "$2" = -l ]; then exit 0; fi
if [ "$1" = info ] && [ $# -eq 2 ]; then
  echo "gio_info_locale LC_ALL=${LC_ALL:-} LANGUAGE=${LANGUAGE:-}" >> "%(log)s"
  case "$2" in
    sftp://infomock/*)
      d="%(gv)s/sftp-info-custom"
      mkdir -p "$d/pub"
      echo "uri: $2"
      if [ "${LC_ALL:-}" = "C.UTF-8" ]; then
        echo "local path: $d"
      else
        echo "lokalnyj shlyakh: $d"
      fi
      exit 0
      ;;
  esac
fi
if [ "$1" = mount ] && [ $# -eq 2 ]; then
  case "$2" in
    smb://badhost/*) echo "gio: $2: Failed to mount Windows share: Connection refused" >&2; exit 2;;
    sftp://badhost/*) echo "gio: $2: Connection refused" >&2; exit 2;;
    sftp://infomock/*)
      mkdir -p "%(gv)s/sftp-info-custom/pub"
      exit 0
      ;;
    "sftp://me@[::1]:2222/"|"sftp://[::1]/")
      d="%(gv)s/sftp:host=[::1],port=2222,user=me"
      [ "$2" = "sftp://[::1]/" ] && d="%(gv)s/sftp:host=::1"
      mkdir -p "$d/srv/data" && echo ipv6 > "$d/srv/data/ok.txt"
      exit 0
      ;;
    sftp://*)
      auth_host=$(echo "$2" | cut -d/ -f3)
      case "$auth_host" in
        *@*) user="${auth_host%%@*}"; hp="${auth_host#*@}";;
        *)   user=""; hp="$auth_host";;
      esac
      case "$hp" in
        *:*) host="${hp%%:*}"; port="${hp#*:}";;
        *)   host="$hp"; port="";;
      esac
      d="%(gv)s/sftp:host=$(echo "$host" | tr A-Z a-z)"
      [ -n "$port" ] && d="$d,port=$port"
      [ -n "$user" ] && d="$d,user=$user"
      mkdir -p "$d/srv/data" && echo standin > "$d/srv/data/from-gvfs.txt"
      exit 0
      ;;
  esac
  h=$(echo "$2" | cut -d/ -f3 | tr A-Z a-z); s=$(echo "$2" | cut -d/ -f4 | tr A-Z a-z)
  d="%(gv)s/smb-share:server=$h,share=$s"; mkdir -p "$d/sub" && echo standin > "$d/from-the-share.txt"; exit 0
fi
exec /usr/bin/gio "$@"
''' % {'log': LOG, 'gv': GV}
NETMOUNT = '''#!/bin/sh
# stand-in netmount_helper.py (every share mount goes through it: Gio MountOperation): credentials
# JSON on stdin ({} here), "netmount URI" written down; badhost fails, a share = its gvfs-fuse folder
cat > /dev/null
echo "netmount $*" >> "%(log)s"
case "$1" in smb://badhost/*) echo "Failed to mount Windows share: Connection refused" >&2; exit 1;; esac
h=$(echo "$1" | cut -d/ -f3 | tr A-Z a-z); s=$(echo "$1" | cut -d/ -f4 | tr A-Z a-z)
d="%(gv)s/smb-share:server=$h,share=$s"; mkdir -p "$d/sub" && echo standin > "$d/from-the-share.txt"; exit 0
''' % {'log': LOG, 'gv': GV}
SSHFS = '''#!/bin/sh
echo "sshfs $*" >> "%(log)s"
mkdir -p "$2" && echo standin > "$2/from-sftp.txt"; exit 0
''' % {'log': LOG}
for name, text in (('sudo', SUDO), ('sshfs', SSHFS), ('gio', GIO), ('netmount', NETMOUNT)):
    open(SB + '/bin/' + name, 'w').write(text); os.chmod(SB + '/bin/' + name, 0o755)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_GVFS_DIR=GV,
                  NFUA_EXPLORER_NETMOUNT=SB + '/bin/netmount', PATH=SB + '/bin:' + os.environ.get('PATH', ''))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
json.dump({"pins": [H], "view": "details"}, open(SB + '/cfg.json', 'w'))
NET = H + '/.cache/nfua/explorer/net'
ok = True; count = 0; failed = []
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c: failed.append('%s %s' % (n, x))
    print('PASS' if c else 'FAIL', n, x, flush=True)
def log():
    return open(LOG).read().splitlines() if os.path.exists(LOG) else []

# ---------------------------------------------------------------- the stand-ins really are the ones used
check('the test PATH finds the stand-in gio, sudo and sshfs first', shutil.which('sudo') == SB + '/bin/sudo'
      and shutil.which('sshfs') == SB + '/bin/sshfs' and shutil.which('gio') == SB + '/bin/gio')
r = subprocess.run(['sudo', '-n', 'true'], capture_output=True, text=True)
check('the trap sudo refuses everything', r.returncode == 1 and 'refused' in r.stderr)
open(LOG, 'w').close()

# ---------------------------------------------------------------- in this process: parsing, ftp, failures
import extras as X
check('is_net_url: smb, sftp, ssh, ftp, \\\\server\\share; not paths or other URLs',
      [X.is_net_url(t) for t in ('smb://nas/music', 'SFTP://u@h/x', 'ssh://h', 'ftp://h/', '\\\\nas\\music', '/home/x', 'file:///x', 'http://h', 'nas')]
      == [True, True, True, True, True, False, False, False, False])
p = X.parse_net_url('\\\\nas\\music\\Old Songs')
check('\\\\nas\\music\\Old Songs = smb, host nas, share music, folder "Old Songs"', p and p['scheme'] == 'smb' and p['host'] == 'nas' and p['parts'] == ['music', 'Old Songs'], p)
p = X.parse_net_url('sftp://me@box:2222/srv/my%20data')
check('sftp://me@box:2222/srv/my%20data = user, host, port, decoded parts', p and (p['user'], p['host'], p['port'], p['parts']) == ('me', 'box', '2222', ['srv', 'my data']), p)
p6 = X.parse_net_url('sftp://me@[::1]:2222/srv/data')
check('sftp://me@[::1]:2222/srv/data parses bracketed IPv6 host cleanly',
      p6 and (p6['scheme'], p6['user'], p6['host'], p6['port'], p6['parts']) == ('sftp', 'me', '::1', '2222', ['srv', 'data']), p6)
check('invalid bracketed IPv6 host rejected by parse_net_url',
      X.parse_net_url('sftp://[not-ipv6]/x') is None)
import core, widgets as W, explorer as EXP
from PyQt6.QtWidgets import QApplication
app = QApplication([]); core.init_async(); cfg = core.load_config(); EXP.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e: app.processEvents(); time.sleep(0.002)
msgs = []
w = EXP.ExplorerWindow(cfg, EXP.PC); w.message = lambda title, text, kind='warning', buttons=None: msgs.append(text)
w.go_network_address('ftp://ftp.example.org/pub'); pump(0.2)
check('ftp:// gets a message (no FTP file system installed), nothing is run', msgs and 'FTP addresses are not supported' in msgs[-1] and log() == [], msgs)
w.go_network_address('smb://badhost/share'); pump(2.0)
check('a share that cannot be mounted: an error box, the window stays', msgs and "\\\\badhost\\share can't be accessed" in msgs[-1]
      and 'Connection refused' in msgs[-1] and w.loc == EXP.PC, msgs[-1:])
real_which = shutil.which
shutil.which = lambda n, *a, **k: None if n in ('sshfs', 'gio') else real_which(n, *a, **k)
mp, err = X.mount_sftp('me', 'box', None, '/')
shutil.which = real_which
check('without sshfs or gio installed: a clear message, nothing run',
      mp is None and 'gio' in err.lower() and 'sshfs' in err.lower(), err)

shutil.which = lambda n, *a, **k: None if n == 'sshfs' else real_which(n, *a, **k)
mp_gv, err_gv = X.mount_sftp('me', 'box', '2222', '/srv/data')
check('without sshfs: sftp:// routes via gio mount and resolves gvfs-fuse path',
      err_gv is None and mp_gv == GV + '/sftp:host=box,port=2222,user=me/srv/data'
      and os.path.isfile(os.path.join(mp_gv, 'from-gvfs.txt'))
      and any(l == 'gio mount sftp://me@box:2222/' for l in log()), (mp_gv, err_gv, log()))
mp_info, err_info = X.mount_sftp(None, 'infomock', None, '/pub')
check('without sshfs: gio info local path fallback resolves custom gvfs mount path',
      err_info is None and mp_info == GV + '/sftp-info-custom/pub', (mp_info, err_info))
os.environ['LC_ALL'] = 'uk_UA.UTF-8'; os.environ['LANGUAGE'] = 'uk'
mp_loc = X._gio_sftp_local_path('sftp://infomock/')
os.environ.pop('LC_ALL', None); os.environ.pop('LANGUAGE', None)
check('gio info forces LC_ALL=C.UTF-8 regardless of session locale',
      mp_loc == GV + '/sftp-info-custom' and 'gio_info_locale LC_ALL=C.UTF-8 LANGUAGE=' in log(), (mp_loc, log()[-3:]))
mp_bad, err_bad = X.mount_sftp(None, 'badhost', None, '/')
check('without sshfs: gio mount failure returns actionable error',
      mp_bad is None and 'Connection refused' in (err_bad or ''), (mp_bad, err_bad))

# IPv6 bracketing + gvfs empty-host rejection
check('_sftp_uri brackets IPv6 literals and validates port',
      X._sftp_uri('me', '::1', 2222) == 'sftp://me@[::1]:2222/'
      and X._sftp_uri(None, '[2001:db8::1]', None) == 'sftp://[2001:db8::1]/')
os.makedirs(GV + '/sftp:host=,user=me', exist_ok=True)
check('_gvfs_sftp_path ignores empty host= entries',
      X._gvfs_sftp_path('me', 'otherhost', None) is None)
mp_v6, err_v6 = X.mount_sftp('me', '[::1]', '2222', '/srv/data')
check('without sshfs: bracketed IPv6 SFTP mounts via gio and matches bracketed gvfs folder',
      err_v6 is None and mp_v6 == GV + '/sftp:host=[::1],port=2222,user=me/srv/data'
      and os.path.isfile(os.path.join(mp_v6, 'ok.txt')), (mp_v6, err_v6))
mp_v6_bare, err_v6_bare = X.mount_sftp(None, '::1', None, '/srv/data')
check('without sshfs: bare IPv6 SFTP matches unbracketed gvfs host=::1',
      err_v6_bare is None and mp_v6_bare == GV + '/sftp:host=::1/srv/data', (mp_v6_bare, err_v6_bare))

# Path traversal & invalid host/user/port rejection
mp_trav, err_trav = X.mount_sftp('me', 'box', '2222', '/../../etc')
mp_trav_gio, err_trav_gio = X._mount_sftp_gio('me', 'box', '2222', '/../../etc')
os.symlink('/etc', GV + '/sftp:host=box,port=2222,user=me/escape_link')
mp_sym, err_sym = X._mount_sftp_gio('me', 'box', '2222', '/escape_link')
check('SFTP path traversal (/../../etc and symlink outside mount) is blocked',
      mp_trav is None and 'invalid remote path' in (err_trav or '').lower()
      and mp_trav_gio is None and 'invalid remote path' in (err_trav_gio or '').lower()
      and mp_sym is None and 'invalid remote path' in (err_sym or '').lower(),
      (err_trav, err_trav_gio, err_sym))
bad_inputs = [
    X.mount_sftp('me', '', None, '/'),
    X.mount_sftp('me', '../evil', None, '/'),
    X.mount_sftp('me', 'bad/host', None, '/'),
    X.mount_sftp('me', 'bad?host', None, '/'),
    X.mount_sftp('me', 'bad#host', None, '/'),
    X.mount_sftp('me', 'a@b', None, '/'),
    X.mount_sftp('me', 'bad host', None, '/'),
    X.mount_sftp('me', 'box\n', None, '/'),
    X.mount_sftp('bad/user', 'box', None, '/'),
    X.mount_sftp('..', 'box', None, '/'),
    X.mount_sftp('bad user', 'box', None, '/'),
    X.mount_sftp('me', 'box', '0', '/'),
    X.mount_sftp('me', 'box', '70000', '/'),
]
check('invalid SFTP host/user/port values are rejected cleanly',
      all(m is None and 'invalid sftp' in (e or '').lower() for m, e in bad_inputs), bad_inputs)
shutil.which = real_which
for name in os.listdir(GV):
    if name.startswith('sftp'):
        shutil.rmtree(os.path.join(GV, name), ignore_errors=True)
w.close(); pump(0.2)
os.remove(LOG) if os.path.exists(LOG) else None

# ---------------------------------------------------------------- real processes: run.py and the socket's OPEN
RUN = [sys.executable, ROOT + '/run.py']
PROCS = []
def start(*a):
    p = subprocess.Popen(RUN + list(a), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True); PROCS.append(p); return p
def run(*a, t=30):
    t0 = time.time(); p = subprocess.run(RUN + list(a), capture_output=True, text=True, timeout=t)
    return p.returncode, p.stdout.strip(), p.stderr.strip(), time.time() - t0
def status():
    rc, out, err, _ = run('--status'); return json.loads(out or '{}')
def wait(cond, t=20):
    end = time.time() + t
    while time.time() < end:
        try:
            if cond(): return True
        except Exception: pass
        time.sleep(0.1)
    return False
def paths(): return [x['path'] for x in status().get('windows', [])]
def cleanup():
    for p in PROCS:
        if p.poll() is None:
            try: p.kill()
            except OSError: pass
    shutil.rmtree(SB, ignore_errors=True)
atexit.register(cleanup)

share = GV + '/smb-share:server=standin-nas,share=music'
a = start('smb://standin-nas/music/sub')
check('no Explorer running: run.py smb://host/share/sub starts one, mounts the share, opens the folder in it',
      wait(lambda: paths() == [share + '/sub']), (paths() if status().get('running') else 'not running', log()))
check('... through gvfs in user space (the mount helper, smb://standin-nas/music/), never sudo',
      'netmount smb://standin-nas/music/' in log() and not any(l.startswith('sudo') for l in log()), log())
rc, out, err, dt = run('\\\\standin-nas\\music')
check('\\\\server\\share goes to the running Explorer: exit 0 at once, a window on the share', rc == 0 and dt < 3 and wait(lambda: share in paths()) and status()['pid'] == a.pid, (rc, err, paths()))
rc, out, err, dt = run('sftp://me@standin-box:2222/srv/data')
sp = NET + '/sftp/me@standin-box'
check('sftp://user@host:port/path: sshfs with key login only (BatchMode), port, then a window on it',
      rc == 0 and wait(lambda: sp in paths()) and any(l == 'sshfs me@standin-box:/srv/data %s -o reconnect,BatchMode=yes -p 2222' % sp for l in log()), (log(), paths()))
rc, out, err, dt = run('ssh://standin-box2/')
check('ssh://host/ works the same way', rc == 0 and wait(lambda: NET + '/sftp/standin-box2' in paths()))
rc, out, err, dt = run('smb://standin-nas')
check('smb://host alone: a window with the host\'s shares (Network location)', rc == 0 and wait(lambda: any(x['location'] == 'net' for x in status()['windows'])),
      [x['location'] for x in status()['windows']])
n = len(status()['windows'])
rc, out, err, dt = run('ftp://standin-ftp/pub')
check('ftp:// is handed over as it is (not turned into a local path)', rc == 0 and wait(lambda: len(status()['windows']) == n + 1)
      and not any('ftp:' in (p or '') for p in paths()), paths())
check('no password anywhere in the settings file', 'password' not in open(SB + '/cfg.json').read())
rc, out, err, dt = run('--quit')
check('--quit ends it', rc == 0 and wait(lambda: a.poll() is not None))

# ---------------------------------------------------------------- the launcher
L = open(ROOT + '/launcher/nfua-explorer.desktop').read()
mt = [l for l in L.splitlines() if l.startswith('MimeType=')][0]
check('launcher: handler for smb, sftp, ssh (Exec takes the URL with %u); not ftp',
      all('x-scheme-handler/%s;' % s in mt for s in ('smb', 'sftp', 'ssh')) and 'x-scheme-handler/ftp' not in mt and 'run.py %u' in L)

for f in failed: print('FAILED CHECK:', f, flush=True)
print('%d checks, %s' % (count, 'ALL OK' if ok else '%d FAILED' % len(failed)), flush=True)
cleanup()
testing.qt_exit(0 if ok else 1)
