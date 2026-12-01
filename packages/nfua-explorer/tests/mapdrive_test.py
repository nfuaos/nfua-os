"""Map network drive (2026-11-20, user: "i need option to attach new path to disk to a letter like in
windows in explorer"): netmap.py, the Map / Disconnect dialogs, This PC, \\\\server\\share through
gvfs (no root).  Never a real share: a stand-in `gio` plays gvfs (shares = folders in the sandbox,
gvfs-fuse = a fake gvfs folder), a stand-in mount helper takes the credentials, a trap `sudo`
records any call; fake drives, throwaway HOME and config; offscreen.
    python3 tests/mapdrive_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10map-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'Projects/game'):
    os.makedirs(H + '/' + d)
for d in ('bin', 'run', 'gvfs', 'servers/srv/Open/music', 'servers/srv/Secret/docs'):
    os.makedirs(SB + '/' + d)
os.chmod(SB + '/run', 0o700)
open(SB + '/servers/srv/Open/music/song.mp3', 'w').write('x')
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET = 'pa55-not-real'
STATE = SB + '/state.json'
json.dump({"auth": {"Secret": ["bob", SECRET]}}, open(STATE, 'w'))
GV = SB + '/gvfs'
open(SB + '/bin/gio', 'w').write(f'''#!/usr/bin/env python3
import json, os, sys, shutil
a = sys.argv[1:]
open({SB!r} + "/gio.log", "a").write(json.dumps(a) + "\\n")
st = json.load(open({STATE!r}))
gv = os.environ.get("NFUA_EXPLORER_GVFS_DIR") or {GV!r}
def name(uri):
    rest = uri.split("://", 1)[1].strip("/").split("/")
    return rest[0], rest[1]
if a[:2] == ["mount", "-l"]:
    for f in sorted(os.listdir({GV!r})):
        h = f.split("server=")[1].split(",")[0]; s = f.split("share=")[1].split(",")[0]
        print("Mount(0): %s on %s -> smb://%s/%s/" % (s, h, h, s))
    sys.exit(0)
if a[:2] == ["mount", "-u"]:
    h, s = name(a[2]); p = os.path.join({GV!r}, "smb-share:server=%s,share=%s" % (h.lower(), s.lower()))
    if os.path.isdir(p): os.rmdir(p); sys.exit(0)
    print("gio: " + a[2] + ": Containing mount for file not found", file=sys.stderr); sys.exit(1)
if a[:1] == ["mount"] and len(a) == 2:
    h, s = name(a[1])
    open({SB!r} + "/gio-env.log", "a").write(json.dumps({{"stdin": os.path.realpath("/proc/self/fd/0"),
        "lc_all": os.environ.get("LC_ALL"), "language": os.environ.get("LANGUAGE")}}) + "\\n")
    if not os.path.isdir({SB!r} + "/servers/%s/%s" % (h, s)):
        print("gio: " + a[1] + ": Failed to mount Windows share: No such file or directory", file=sys.stderr); sys.exit(2)
    if s in st["auth"] and not st.get("saved", {{}}).get(s):
        # what gio mount prints with stdin at /dev/null (gio-tool-mount + gvfs' smb backend): the
        # message, then the prompt; EOF -> newline, Cancel, nothing more on stderr.  "noise" = the
        # volume monitors' proxy lines on stderr (masked monitors on this PC)
        form = st.get("prompt", "user")
        c = os.environ.get("LC_ALL") == "C.UTF-8"
        if form == "noise":
            print("Error creating proxy: Error calling StartServiceByName for org.gtk.vfs.GoaVolumeMonitor: "
                  "GDBus.Error:org.freedesktop.systemd1.UnitMasked: Unit gvfs-goa-volume-monitor.service is masked. "
                  "(g-io-error-quark, 36)", file=sys.stderr)
        if form == "password":
            print("Authentication Required\\nEnter password for share \\u201c%s\\u201d on \\u201c%s\\u201d:\\nPassword: " % (s, h))
        elif form == "domain":
            print("Authentication Required\\nEnter user and password for share \\u201c%s\\u201d on \\u201c%s\\u201d:\\n"
                  "User [bob]: bob\\nDomain [WORKGROUP]: " % (s, h))
        elif form == "translated" and not c and os.environ.get("LANGUAGE") == "uk":
            print("\\u041f\\u043e\\u0442\\u0440\\u0456\\u0431\\u043d\\u0430 \\u0430\\u0432\\u0442\\u043e\\u0440\\u0438\\u0437\\u0430\\u0446\\u0456\\u044f\\n"
                  "\\u041a\\u043e\\u0440\\u0438\\u0441\\u0442\\u0443\\u0432\\u0430\\u0447 [bob]: ")
        else:
            print("Authentication Required\\nEnter user and password for share \\u201c%s\\u201d on \\u201c%s\\u201d:\\nUser [bob]: " % (s, h))
        sys.exit(2)
    os.makedirs(os.path.join({GV!r}, "smb-share:server=%s,share=%s" % (h.lower(), s.lower())), exist_ok=True)
    sys.exit(0)
os.execv("/usr/bin/gio", ["gio"] + a)
''')
open(SB + '/bin/netmount', 'w').write(f'''#!/usr/bin/env python3
import json, os, sys
c = json.loads(sys.stdin.read()); uri = sys.argv[1]
h, s = uri.split("://", 1)[1].strip("/").split("/")[:2]
st = json.load(open({STATE!r}))
seen = open("/proc/self/cmdline", "rb").read() + open("/proc/self/environ", "rb").read()
leak = {SECRET!r}.encode() in seen                  # what another process could read in /proc
if st.get("helper_rc"):                             # 4 = no Python GObject bindings here
    sys.exit(st["helper_rc"])
if not os.path.isdir({SB!r} + "/servers/%s/%s" % (h, s)):
    print("Failed to mount Windows share: No such file or directory", file=sys.stderr); sys.exit(1)
if not c:                                           # no credentials: gvfs asks only when it has none
    asks = s in st["auth"] and not st.get("saved", {{}}).get(s)
    open({SB!r} + "/helper.log", "a").write(json.dumps({{"uri": uri, "probe": True, "asks": asks, "leak": leak}}) + "\\n")
    if asks:
        print("The share asks for a user name and password.", file=sys.stderr); sys.exit(3)
    os.makedirs(os.path.join({GV!r}, "smb-share:server=%s,share=%s" % (h.lower(), s.lower())), exist_ok=True)
    sys.exit(0)
ok = st["auth"].get(s) == [c.get("user"), c.get("password")]
open({SB!r} + "/helper.log", "a").write(json.dumps({{"uri": uri, "user": c.get("user"), "remember": c.get("remember"), "ok": ok, "leak": leak}}) + "\\n")
if not ok:
    print("Access denied: the user name or password is incorrect.", file=sys.stderr); sys.exit(3)
if c.get("remember"):
    st.setdefault("saved", {{}})[s] = True; json.dump(st, open({STATE!r}, "w"))
os.makedirs(os.path.join({GV!r}, "smb-share:server=%s,share=%s" % (h.lower(), s.lower())), exist_ok=True)
''')
open(SB + '/bin/sudo', 'w').write(f'#!/bin/sh\necho "$@" >> {SB}/sudo.log\nexit 1\n')
for f in ('gio', 'netmount', 'sudo'):
    os.chmod(SB + '/bin/' + f, 0o755)
json.dump({"local": [], "network": []}, open(SB + '/drives.json', 'w'))
CFGF = SB + '/cfg.json'
json.dump({"pins": [H], "view": "details"}, open(CFGF, 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FAKE_DRIVES=SB + '/drives.json',
                  NFUA_EXPLORER_GVFS_DIR=GV, NFUA_EXPLORER_NETMOUNT=SB + '/bin/netmount',
                  PATH=SB + '/bin:/usr/bin:/bin')
sys.path.insert(0, ROOT)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


import core, netmap as NM, explorer as X, explorer_features as EF, panels as P
from PyQt6.QtWidgets import QApplication, QMenu, QDialog
from PyQt6.QtCore import QPoint
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
ANSWERS = []                       # what the next credentials dialogs answer: values dict or None (Cancel)


def cred_exec(self):
    if not ANSWERS:
        return 0
    v = ANSWERS.pop(0)
    if v is None:
        return 0
    self.user.setText(v['user']); self.password.setText(v['password']); self.remember.setChecked(v.get('remember', False))
    return 1


P.CredentialsDialog.exec = cred_exec
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            return True
    return bool(cond and cond())


def log(f):
    try:
        return [json.loads(l) for l in open(SB + '/' + f)]
    except OSError:
        return []


def texts(m):
    return [EF.menu_key(a) for a in m.actions() if not a.isSeparator() and a.isVisible()]


def drives():
    local, network = core.list_drives(cfg)
    return {d['key']: d for d in local + network}


# ---- targets
check('parse: \\\\server\\share\\sub', NM.parse_target('\\\\srv\\Open\\music') ==
      {"kind": "smb", "server": "srv", "share": "Open", "rest": ["music"]})
check('parse: smb://server/share and //server/share', NM.parse_target('smb://srv/Open')['share'] == 'Open'
      and NM.parse_target('//srv/Open')['server'] == 'srv')
check('parse: a folder on this PC; not a missing one; not a server without a share',
      NM.parse_target(H + '/Projects')['kind'] == 'local' and NM.parse_target(H + '/nope') is None
      and NM.parse_target('\\\\srv') is None)
check('fake gvfs-fuse in use', NM.fuse_ready())

w = X.open_window(cfg, ('pc',)); w.resize(1100, 650); pump(1)
MSG = []
w.message = lambda title, text, kind='warning', buttons=None: MSG.append((title, text))

# ---- the dialog
free = [c for c in reversed(core.letter_table(cfg)['free']) if c not in 'AB']
dlg = P.MapDriveDialog(free, ['\\\\srv\\Open'])
check('dialog: free letters from Z down, history in Folder', dlg.letter.itemData(0) == 'Z' and dlg.folder.count() == 1
      and dlg.reconnect.isChecked() and not dlg.other.isChecked())
dlg.folder.setCurrentText('\\\\nowhere'); dlg._accept()
check('dialog: a server without a share is refused with a note', dlg.result() == 0 and dlg.note.text())
dlg.folder.setCurrentText(H + '/Projects'); dlg._accept()
check('dialog: a folder on this PC is taken', dlg.result() == 1 and dlg.values()['target'] == H + '/Projects')

# ---- a folder on this PC (like subst)
w.connect_mapped(H + '/Projects', 'P', True, new=True)
pump(3, lambda: w.loc == ('dir', H + '/Projects'))
d = drives().get('map:' + H + '/Projects')
check('folder mapped: drive P: in This PC, opened', d is not None and d['letter'] == 'P' and d['mounted']
      and d['name'] == 'Projects (P:)' and w.loc == ('dir', H + '/Projects'), (d, w.loc))
check('... saved in the config (target + reconnect) and the letters table',
      json.load(open(CFGF)).get('letters', {}).get('map:' + H + '/Projects') == 'P'
      and {'target': H + '/Projects', 'reconnect': True} in json.load(open(CFGF)).get('mapped', []))

# ---- an open share: gvfs mount, opened in its gvfs-fuse folder
w.connect_mapped('\\\\srv\\Open', 'Y', True, new=True)
FUSE_OPEN = GV + '/smb-share:server=srv,share=open'
pump(4, lambda: w.loc == ('dir', FUSE_OPEN))
check('share mapped: mounted through the helper (Gio MountOperation, no credentials), opened in the gvfs-fuse folder',
      {'uri': 'smb://srv/Open/', 'probe': True, 'asks': False, 'leak': False} in log('helper.log')
      and w.loc == ('dir', FUSE_OPEN), (w.loc, log('helper.log')[-2:]))
d = drives().get('//srv/Open')
check('... drive Y: under Network locations, connected', d is not None and d['letter'] == 'Y' and d['network']
      and d['mounted'] and d['name'] == 'Open (\\\\srv) (Y:)', d)
check('... Disk Management / the file dialog see the letter', any(e['letter'] == 'Y' and e['key'] == '//srv/Open'
                                                                  for e in core.letter_table(cfg)['drives']))

# ---- a share with a password: asked, the helper gets it over stdin, remembered by gvfs
ANSWERS[:] = [{'user': 'bob', 'password': 'wrong'}, {'user': 'bob', 'password': SECRET, 'remember': True}]
w.connect_mapped('smb://srv/Secret', 'S', False, new=True)
FUSE_SECRET = GV + '/smb-share:server=srv,share=secret'
pump(6, lambda: w.loc == ('dir', FUSE_SECRET))
check('password share: gvfs asked (helper exit 3), the dialog came, asked again after a wrong password, then connected',
      w.loc == ('dir', FUSE_SECRET) and [h['ok'] for h in log('helper.log') if 'user' in h] == [False, True]
      and {'uri': 'smb://srv/Secret/', 'probe': True, 'asks': True, 'leak': False} in log('helper.log')
      and not MSG and not ANSWERS, (log('helper.log'), MSG))
check('... the password was on no command line and in no environment (/proc of the helper)',
      log('helper.log') and not any(h['leak'] for h in log('helper.log')), log('helper.log'))
check('... "Remember my credentials" went to gvfs (the helper)', (log('helper.log') or [{}])[-1].get('remember') is True)
everything = ''.join(open(os.path.join(dp, f), errors='replace').read() for dp, _d, fs in os.walk(SB)
                     for f in fs if f.endswith(('.log', '.json')) and 'state.json' not in f)
check('the password is in no log, command line or config', SECRET not in everything)
ANSWERS[:] = [None]
MSG.clear()
NM.unmount(NM.parse_target('\\\\srv\\Secret'))
json.dump({"auth": {"Secret": ["bob", SECRET]}}, open(STATE, 'w'))      # gvfs forgot it
w.connect_mapped('\\\\srv\\Secret', new=False)
pump(2)
check('Cancel in the credentials dialog: nothing opened, no error box', w.loc == ('dir', FUSE_SECRET) and not MSG, (w.loc, MSG))

# ---- double-click a password share (\\\\srv\\Secret typed / opened, audit round 2 item 7): the
# credentials dialog, never an error box, whatever gio would print
NM.unmount(NM.parse_target('\\\\srv\\Secret'))
json.dump({"auth": {"Secret": ["bob", SECRET]}}, open(STATE, 'w'))      # gvfs keeps nothing
ANSWERS[:] = [{'user': 'bob', 'password': SECRET}]
MSG.clear(); w.navigate(('pc',)); pump(0.2)
w.open_share('srv', 'Secret'); pump(6, lambda: w.loc == ('dir', FUSE_SECRET))
check('open a password share: the credentials dialog, then it opens (no error box)', w.loc == ('dir', FUSE_SECRET)
      and not MSG and not ANSWERS, (w.loc, MSG, ANSWERS))
NM.unmount(NM.parse_target('\\\\srv\\Secret'))

# ---- without the helper (no Python GObject bindings): gio mount, whose real output ends in a prompt
st0 = {"auth": {"Secret": ["bob", SECRET]}, "helper_rc": 4}
for form, what in (('user', '"User [bob]: " last, nothing on stderr'),
                   ('noise', '"User [bob]: " on stdout, only volume-monitor proxy noise on stderr'),
                   ('password', '"Password: " (gvfs knows the user)'),
                   ('domain', '"Domain [WORKGROUP]: " after the user'),
                   ('translated', 'the session in another language (gio runs in the C locale)')):
    json.dump(dict(st0, prompt=form), open(STATE, 'w'))
    os.environ['LANGUAGE'] = 'uk'
    try:
        NM.mount(NM.parse_target('\\\\srv\\Secret'))
        got = 'mounted'
    except NM.NeedsCredentials as ex:
        got = 'needs: ' + str(ex)
    except Exception as ex:
        got = '%s: %s' % (type(ex).__name__, ex)
    finally:
        os.environ.pop('LANGUAGE', None)
    check('gio fallback, %s -> NeedsCredentials (credentials dialog)' % what, got.startswith('needs: '), got)
envs = [e for e in (log('gio-env.log')) if e]
check('... gio never waits for typing (stdin /dev/null) and runs in the C locale', envs and all(
      e['stdin'] == '/dev/null' and e['lc_all'] == 'C.UTF-8' and not e['language'] for e in envs), envs[-1:])
try:
    NM.mount(NM.parse_target('\\\\srv\\Gone'))
    got = 'mounted'
except NM.NeedsCredentials:
    got = 'needs'
except NM.MapError as ex:
    got = 'error: ' + str(ex)
check('... a share that is not there stays a plain error', got.startswith('error: ') and 'No such file' in got, got)
json.dump({"auth": {"Secret": ["bob", SECRET]}, "helper_rc": 4}, open(STATE, 'w'))
try:
    NM.mount(NM.parse_target('\\\\srv\\Secret'), {'user': 'bob', 'password': SECRET})
    got = 'mounted'
except NM.MapError as ex:
    got = str(ex)
check('... credentials never go to gio (no bindings: a clear error, the password nowhere)',
      'python3-gi' in got and SECRET not in open(SB + '/gio.log').read(), got)
json.dump({"auth": {"Secret": ["bob", SECRET]}}, open(STATE, 'w'))

# ---- the real netmount_helper.py against a fake GVfs mount operation (its own process, no gvfs)
import subprocess
_env = {k: v for k, v in os.environ.items() if k not in ('DBUS_SESSION_BUS_ADDRESS', 'DISPLAY', 'WAYLAND_DISPLAY')}
_env.update(GIO_USE_VFS='local', GIO_USE_VOLUME_MONITOR='unix')
try:
    _r = subprocess.run([sys.executable, ROOT + '/tests/netmount_fake.py', ROOT], input=SECRET, capture_output=True,
                        text=True, timeout=60, env=_env)
    FK = json.loads(_r.stdout or '{}')
except (subprocess.TimeoutExpired, ValueError):
    FK, _r = {}, None
check('helper, no credentials, gvfs asks: Cancel to gvfs, exit 3 (needs credentials)',
      FK.get('probe_asks', {}).get('code') == 3 and [x['result'] for x in FK['probe_asks']['replies']] == ['aborted']
      and not FK['probe_asks']['replies'][0]['user'], FK.get('probe_asks') or (_r and _r.stderr[-300:]))
check('helper, no credentials, gvfs has them (keyring / guest) or it is mounted: exit 0, nothing asked',
      FK.get('probe_keyring', {}).get('code') == 0 and FK.get('probe_already', {}).get('code') == 0
      and not FK['probe_keyring']['replies'])
g = FK.get('good', {})
check('helper, credentials: user / domain / password handed to gvfs, "remember" = gvfs keeps them (permanently)',
      g.get('code') == 0 and g.get('secret_seen') and [(x['result'], x['user'], x['domain'], x['save'])
      for x in g['replies']] == [('handled', 'bob', 'WORKGROUP', 'permanently')], g)
g = FK.get('good_once', {})
check('helper, credentials without "remember": this mount only, gvfs\' default domain kept',
      g.get('code') == 0 and [(x['domain'], x['save']) for x in g.get('replies', [])] == [('WORKGROUP', 'never')], g)
g = FK.get('wrong', {})
check('helper, a refused password: asked again -> Cancel, exit 3 "Access denied" (the dialog again, no loop)',
      g.get('code') == 3 and 'Access denied' in g.get('message', '') and [x['result'] for x in g['replies']]
      == ['handled', 'aborted'], g)
check('helper, a question (ask-question): never answered blindly, a plain error',
      FK.get('question', {}).get('code') == 1 and FK['question']['replies'][0]['result'] == 'aborted', FK.get('question'))
check('helper never prints the password', _r is not None and SECRET not in _r.stdout.replace(
      json.dumps(SECRET), '') and SECRET not in _r.stderr, _r and _r.stderr[-200:])
# the real helper end to end, local GIO only (no gvfs, no network): never waits, no hang
for creds in ('{}', json.dumps({'user': 'bob', 'password': SECRET})):
    t0 = time.time()
    try:
        _r = subprocess.run([sys.executable, ROOT + '/netmount_helper.py', 'smb://srv/Secret/'], input=creds,
                            capture_output=True, text=True, timeout=30, env=_env)
        res = (_r.returncode, _r.stdout + _r.stderr)
    except subprocess.TimeoutExpired:
        res = ('hang', '')
    check('real helper without gvfs (%s): exits with an error at once, nothing secret printed (%.1f s)'
          % ('no credentials' if creds == '{}' else 'credentials', time.time() - t0),
          res[0] == 1 and SECRET not in res[1] and time.time() - t0 < 20, res)

# ---- menus
MENUS.clear(); w.navigate(('pc',)); pump(0.5); w._pc_context(None, QPoint(5, 5))
t = texts(MENUS[-1])
check('This PC menu: Map network drive... and Disconnect network drive...', 'Map network drive...' in t
      and 'Disconnect network drive...' in t, t)
MENUS.clear(); w._pc_context(drives()['//srv/Open'], QPoint(5, 5))
check('mapped drive menu: Disconnect (no Eject)', 'Disconnect' in texts(MENUS[-1]) and 'Eject' not in texts(MENUS[-1]),
      texts(MENUS[-1]))
MENUS.clear(); w._pc_context(drives()['map:' + H + '/Projects'], QPoint(5, 5))
check('mapped folder menu: Disconnect, no Eject', 'Disconnect' in texts(MENUS[-1]) and 'Eject' not in texts(MENUS[-1]))

# ---- not connected: opening it connects (Reconnect at sign-in / later)
NM.unmount(NM.parse_target('\\\\srv\\Open'))
d = drives()['//srv/Open']
check('disconnected share keeps its letter, shown as disconnected', d['letter'] == 'Y' and not d['mounted']
      and d['kind'] == 'disconnected')
w.navigate(('pc',)); pump(0.3)
w.open_drive(d); pump(4, lambda: w.loc == ('dir', FUSE_OPEN))
check('opening it mounts it again and opens it', w.loc == ('dir', FUSE_OPEN), w.loc)
NM.unmount(NM.parse_target('\\\\srv\\Open')); NM.unmount(NM.parse_target('\\\\srv\\Secret'))
errs_r = NM.reconnect_all(cfg)
check('reconnect at sign-in: only the shares marked so (Open yes, Secret no)', os.path.isdir(FUSE_OPEN)
      and not os.path.isdir(FUSE_SECRET) and not errs_r, (os.listdir(GV), errs_r))

# ---- \\server\share from the address bar: gvfs, never sudo
NM.unmount(NM.parse_target('\\\\srv\\Open'))
w.navigate(('pc',)); pump(0.2)
w.go_typed('\\\\srv\\Open\\music'); pump(4, lambda: w.loc == ('dir', FUSE_OPEN + '/music'))
check('\\\\srv\\Open\\music typed: mounted through gvfs, opened inside', w.loc == ('dir', FUSE_OPEN + '/music'), w.loc)
check('no sudo anywhere', not os.path.exists(SB + '/sudo.log'))

# ---- disconnect
w.navigate(('dir', FUSE_OPEN)); pump(0.5)
w.disconnect_mapped(['//srv/Open']); pump(3, lambda: not os.path.isdir(FUSE_OPEN) and w.loc == ('pc',))
c = json.load(open(CFGF))
check('Disconnect: unmounted, the letter freed, the mapping gone, the window back on This PC',
      not os.path.isdir(FUSE_OPEN) and '//srv/Open' not in c.get('letters', {})
      and all(m['target'] != '\\\\srv\\Open' for m in c.get('mapped', [])) and w.loc == ('pc',), (os.listdir(GV), c.get('letters'), w.loc))
w.disconnect_mapped(['map:' + H + '/Projects']); pump(1)
check('Disconnect a mapped folder: gone from This PC, the folder itself untouched',
      'map:' + H + '/Projects' not in drives() and os.path.isdir(H + '/Projects/game'))

# ---- without gvfs-fuse: read-only through gio
os.environ['NFUA_EXPLORER_GVFS_DIR'] = SB + '/no-fuse'
check('no gvfs-fuse detected', not NM.fuse_ready())
place = NM.mount(NM.parse_target('\\\\srv\\Open\\music'))
check('... a share mounts and opens as smb:// (the read-only device location)', place == 'smb://srv/Open/music', place)
w._open_place(place); pump(0.5)
check('... the window is in the gio location of that folder', w.loc == ('dev', 'smb://srv/', 'Open/music'), w.loc)
os.environ['NFUA_EXPLORER_GVFS_DIR'] = GV

# ---- a mapped folder whose place stalls (a sleeping server): the drive list never hangs on it
# (audit H-10: netmap's size look goes through core's statvfs with a time limit)
import threading
STALLED = H + '/Stalled'; os.makedirs(STALLED)
cfg.setdefault('mapped', []).append({"target": STALLED, "reconnect": False})
_release = threading.Event(); _real_sv = os.statvfs
def _sv(path, *a, **k):
    if isinstance(path, str) and path.startswith(STALLED):
        _release.wait(8)                     # bounded, so an old build cannot hang the suite
    return _real_sv(path, *a, **k)
os.statvfs = _sv
_t0 = time.time(); _loc, _net = NM.drives(cfg); _dt = time.time() - _t0
_release.set(); os.statvfs = _real_sv
_d = [d for d in _loc if d['mount'] == STALLED]
check('mapped folder on a stalled place: the drive list answers within the time limit (%.1f s)' % _dt,
      _dt < 5 and len(_d) == 1 and _d[0]['total'] is None, (_dt, _d))
time.sleep(0.3)
_d = [d for d in NM.drives(cfg)[0] if d['mount'] == STALLED]
check('... and once it answers the folder has its size again', len(_d) == 1 and _d[0]['total'], _d)
cfg['mapped'] = [m for m in cfg['mapped'] if m['target'] != STALLED]
# ---- folders inside a share (wave B0 E1): \\srv\Open\music is its own drive, opened in that
# folder; two folders of one share never replace each other; "mounted" compares whole addresses
os.makedirs(SB + '/servers/srv/Open/films')
check('subfolder keys: one per folder, the whole share keeps the fstab form',
      NM.key_of(NM.parse_target('\\\\srv\\Open\\music')) == '//srv/Open/music'
      and NM.key_of(NM.parse_target('\\\\srv\\Open')) == '//srv/Open')
w.connect_mapped('\\\\srv\\Open\\music', 'M', True, new=True)
pump(4, lambda: w.loc == ('dir', FUSE_OPEN + '/music'))
check('subfolder mapped: opened in that folder', w.loc == ('dir', FUSE_OPEN + '/music'), w.loc)
w.connect_mapped('\\\\srv\\Open\\films', 'N', True, new=True)
pump(4, lambda: w.loc == ('dir', FUSE_OPEN + '/films'))
dd = drives()
check('two folders of one share: two drives, each with its letter and its own folder',
      dd.get('//srv/Open/music', {}).get('letter') == 'M' and dd.get('//srv/Open/films', {}).get('letter') == 'N'
      and dd['//srv/Open/music']['mount'] == FUSE_OPEN + '/music' and dd['//srv/Open/films']['mount'] == FUSE_OPEN + '/films'
      and dd['//srv/Open/music']['label'] == 'music', {k: (v.get('letter'), v.get('mount')) for k, v in dd.items()})
check('... both kept in the config', sorted(m['target'] for m in json.load(open(CFGF)).get('mapped', [])
                                            if m['target'].startswith('\\\\srv\\Open\\')) ==
      ['\\\\srv\\Open\\films', '\\\\srv\\Open\\music'], json.load(open(CFGF)).get('mapped'))
w.navigate(('pc',)); pump(0.3)
w.open_drive(drives()['//srv/Open/films']); pump(3, lambda: w.loc == ('dir', FUSE_OPEN + '/films'))
check('opening the drive goes to its folder, not the share', w.loc == ('dir', FUSE_OPEN + '/films'), w.loc)
w.disconnect_mapped(['//srv/Open/music']); pump(2)
check('disconnecting one folder keeps the share connected for the other', os.path.isdir(FUSE_OPEN)
      and '//srv/Open/music' not in drives() and drives()['//srv/Open/films']['mounted'], os.listdir(GV))
w.disconnect_mapped(['//srv/Open/films']); pump(3, lambda: not os.path.isdir(FUSE_OPEN))
check('... the last one disconnects it', not os.path.isdir(FUSE_OPEN), os.listdir(GV))
# exact address match: smb://srv/Open2 mounted is not smb://srv/Open
os.environ['NFUA_EXPLORER_GVFS_DIR'] = SB + '/no-fuse'
for f in os.listdir(GV):
    os.rmdir(os.path.join(GV, f))
os.makedirs(GV + '/smb-share:server=srv,share=open2')
check('mounted(): a share whose name only starts the same is not "mounted"',
      not NM.mounted(NM.parse_target('\\\\srv\\Open')) and NM.mounted(NM.parse_target('\\\\srv\\Open2')))
check('mount_uris: whole addresses', NM.mount_uris('Mount(0): a on h -> smb://h/A/\nMount(1): b -> smb://h/b2\n') ==
      {'smb://h/a', 'smb://h/b2'})
os.rmdir(GV + '/smb-share:server=srv,share=open2')
os.environ['NFUA_EXPLORER_GVFS_DIR'] = GV

# ---- Wave 4A: CIFS /etc/fstab automount disabled for Beta 1
dlg_auto = P.MapDriveDialog(free, ['\\\\srv\\Open'])
dlg_auto.folder.setCurrentText('\\\\srv\\Open')
dlg_auto.automount.setChecked(True)
check('Beta 1: MapDriveDialog keeps kernel CIFS automount hidden and False for SMB',
      dlg_auto.automount.isHidden() and dlg_auto.values()['automount'] is False)
dlg_auto.close()
check('Beta 1: install_cifs_automount immediately returns (False, "Disabled for Beta 1")',
      NM.install_cifs_automount('\\\\srv\\Open', {'user': 'bob', 'password': SECRET}) == (False, 'Disabled for Beta 1')
      and not os.path.exists(SB + '/sudo.log'))
_rem_cred = NM.write_creds('//srv/KeepCreds', 'bob', SECRET)
_rem_err = NM.remove_cifs_automount('\\\\srv\\KeepCreds', fstab_path=SB + '/fake_fstab',
                                    run_priv=lambda _c: type('R', (), {'returncode': 1, 'stderr': 'denied', 'stdout': ''})())
check('Beta 1: remove_cifs_automount preserves credentials on non-zero exit',
      bool(_rem_err) and os.path.exists(_rem_cred))
NM.remove_creds('//srv/KeepCreds')

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
