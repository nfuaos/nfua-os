"""NTFS drives Windows left behind (2026-11-19, user: "Clean NTFS mounting" for dual-boot users):
opening a drive asks Disk Management's read-only hook `nfua-diskmgmt --ntfs-state DRIVE --json`
(through nfua_common.apps) and, for a hibernated / unclean / dirty volume, mounts it with the
options it gives (read-only) and shows its message in the yellow bar above the list, with the
"How to turn Fast Startup off" link and Check and Repair.  Quiet when the tool is missing.
Stand-in nfua-diskmgmt and udisksctl (they only write down their argv), fake drives, throwaway
HOME and config, PATH without the real ~/.local/bin; offscreen.
    python3 tests/ntfsnote_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10ntfs-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.local/bin', '.config', '.cache'):
    os.makedirs(H + '/' + d)
for d in ('bin', 'run', 'mnt/Win', 'mnt/Win/Users', 'mnt/Data', 'mnt/Linux', 'elsewhere'):
    os.makedirs(SB + '/' + d)
os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HOW_TO = "Control Panel > Power Options > Choose what the power buttons do > untick Turn on fast startup."
MSG_HIB = "Windows didn't fully shut down (Fast Startup). Opened read-only, so nothing Windows still keeps open on this drive gets damaged."
MSG_DIRTY = "This drive is marked as needing a check. It opens normally; Check and Repair fixes the usual problems."
RO = [{"fstype": "ntfs", "options": "ro"}, {"options": "ro"}]
STATES = SB + '/states.json'


def states(**kw):
    json.dump(kw, open(STATES, 'w'))


DM_LOG, UD_LOG = SB + '/diskmgmt.log', SB + '/udisks.log'
DM = SB + '/bin/nfua-diskmgmt'
open(DM, 'w').write(f'''#!/usr/bin/env python3
import json, sys
open({DM_LOG!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")
a = sys.argv[1:]
if a[:1] == ["--ntfs-state"]:
    s = json.load(open({STATES!r})).get(a[1])
    if s is None:
        sys.exit(1)
    print(json.dumps(s)); sys.exit(0)
sys.exit(0)
''')
open(SB + '/bin/udisksctl', 'w').write(f'''#!/usr/bin/env python3
import json, os, sys
open({UD_LOG!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")
a = sys.argv[1:]
dev = a[a.index("-b") + 1]
if os.path.exists({SB!r} + "/refuse-plain") and "-o" not in a:
    print("Error mounting " + dev + ": The disk contains an unclean file system (0, 0). Metadata kept in Windows cache, refused to mount.", file=sys.stderr)
    sys.exit(1)
mp = {SB!r} + "/mnt/m-" + os.path.basename(dev)
os.makedirs(mp, exist_ok=True)
print("Mounted " + dev + " at " + mp)
''')
for f in (DM, SB + '/bin/udisksctl'):
    os.chmod(f, 0o755)


def drive(key, mount, dev, fstype, mounted=True):
    return {"key": key, "label": key, "mount": mount, "dev": dev, "parent": None, "fstype": fstype, "kind": "fixed",
            "total": 10**12, "free": 10**11, "mounted": mounted, "network": False}


json.dump({"local": [drive('Win', SB + '/mnt/Win', '/dev/fakeW', 'ntfs'),
                     drive('Data', SB + '/mnt/Data', '/dev/fakeD', 'ntfs'),
                     drive('Linux', SB + '/mnt/Linux', '/dev/fakeL', 'ext4'),
                     drive('Off', '', '/dev/fakeO', 'ntfs', False),
                     drive('Off2', '', '/dev/fakeP', 'ntfs', False)], "network": []},
          open(SB + '/drives.json', 'w'))
CFGF = SB + '/cfg.json'
json.dump({"pins": [H], "view": "details"}, open(CFGF, 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FAKE_DRIVES=SB + '/drives.json',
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


import core, explorer as X
from PyQt6.QtWidgets import QApplication, QDialog, QMenu
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
QMenu.exec = lambda self, *a: None
QDialog.exec = lambda self: 0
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
        return [json.loads(l) for l in open(f)]
    except OSError:
        return []


hib = {"state": "hibernated", "read_only": True, "mount_options": RO, "message": MSG_HIB,
       "link": "How to turn Fast Startup off", "how_to": HOW_TO, "repair": False, "read_only_mount": True}
dirty = {"state": "dirty", "read_only": False, "mount_options": [{}, None], "message": MSG_DIRTY,
         "link": "", "how_to": "", "repair": True}
clean = {"state": "clean", "read_only": False, "mount_options": [{}, None], "message": "", "repair": False}
states(**{SB + '/mnt/Win': hib, SB + '/mnt/Data': clean, '/dev/fakeO': hib, '/dev/fakeP': dirty})

w = X.open_window(cfg, ('pc',)); w.resize(1100, 650); pump(2, lambda: w.local)
drives = {d['key']: d for d in w.local}
MSG = []
w.message = lambda title, text, kind='warning', buttons=None: MSG.append((title, text))
bar = lambda: w.pane.notice

# ---- a mounted drive Windows left hibernated
w.open_drive(drives['Win'])
pump(3, lambda: bar().isVisible())
check('mounted hibernated drive: the hook is asked for its mount point', ['--ntfs-state', SB + '/mnt/Win', '--json'] in log(DM_LOG),
      log(DM_LOG))
check('... the yellow bar shows the hook\'s own message', bar().isVisible() and MSG_HIB.replace("'", "&#x27;") in bar().text.text()
      or MSG_HIB in bar().text.text(), bar().text.text())
check('... with the link text from the JSON', 'How to turn Fast Startup off' in bar().text.text())
check('... no Check and Repair when the JSON says no', not bar().button.isVisible())
bar().linkClicked.emit(); pump(0.2)
check('link: a message with how_to', MSG and MSG[-1][1] == HOW_TO, MSG)
w.navigate(('dir', SB + '/mnt/Win/Users')); pump(0.5)
check('a folder inside the drive keeps the bar', bar().isVisible())
w.navigate(('dir', SB + '/elsewhere')); pump(0.5)
check('elsewhere: no bar', not bar().isVisible())
w.navigate(('dir', SB + '/mnt/Win')); pump(0.5)
check('back on the drive: the bar again', bar().isVisible())
bar().close_btn.click(); pump(0.1)
w.navigate(('dir', SB + '/mnt/Win/Users')); pump(0.5)
check('closed: stays closed while on that drive', not bar().isVisible())
w.navigate(('pc',)); pump(0.3); w.navigate(('dir', SB + '/mnt/Win')); pump(0.5)
check('... and comes back on the next visit', bar().isVisible())

# ---- clean / not NTFS
n = len(log(DM_LOG))
w.open_drive(drives['Data']); pump(2, lambda: len(log(DM_LOG)) > n); pump(0.3)
check('clean NTFS drive: asked, no bar', len(log(DM_LOG)) == n + 1 and not bar().isVisible())
n = len(log(DM_LOG))
w.open_drive(drives['Linux']); pump(1)
check('ext4 drive: the hook is not asked, no bar', len(log(DM_LOG)) == n and not bar().isVisible())

# ---- an unmounted hibernated drive: mounted read-only as the hook says
w.open_drive(drives['Off'])
pump(4, lambda: w.loc[0] == 'dir' and w.loc[1].endswith('m-fakeO') and bar().isVisible())
check('unmounted hibernated: udisks mount with the hook\'s first option (ntfs, ro)',
      log(UD_LOG)[:1] == [['mount', '-b', '/dev/fakeO', '-t', 'ntfs', '-o', 'ro']], log(UD_LOG))
check('... opened, with the bar', w.loc == ('dir', SB + '/mnt/m-fakeO') and bar().isVisible(), (w.loc, bar().isVisible()))

# ---- dirty: plain mount, bar with Check and Repair
open(UD_LOG, 'w').close()
w.open_drive(drives['Off2'])
pump(4, lambda: w.loc == ('dir', SB + '/mnt/m-fakeP') and bar().isVisible())
check('dirty: a plain mount ({} = no options)', log(UD_LOG)[:1] == [['mount', '-b', '/dev/fakeP']], log(UD_LOG))
check('... the needs-check message and Check and Repair', MSG_DIRTY in bar().text.text() and bar().button.isVisible()
      and bar().button.text() == 'Check and Repair')
bar().buttonClicked.emit(); pump(1, lambda: ['--properties', '/dev/fakeP'] in log(DM_LOG))
check('Check and Repair opens nfua-diskmgmt --properties DRIVE', ['--properties', '/dev/fakeP'] in log(DM_LOG), log(DM_LOG)[-2:])

# ---- the tool missing: quiet, plain mount; a hibernation refusal is retried read-only
os.remove(DM)
X.NTFS_NOTES.clear()
for k in ('Off', 'Off2'):
    drives[k].update(mounted=False, mount='')
open(UD_LOG, 'w').close(); open(SB + '/refuse-plain', 'w').close()
MSG.clear()
w.open_drive(drives['Off'])
pump(4, lambda: w.loc == ('dir', SB + '/mnt/m-fakeO'))
check('no nfua-diskmgmt: plain mount refused for hibernation, then read-only (ntfs, ro)',
      [c[3:] for c in log(UD_LOG)] == [[], ['-t', 'ntfs', '-o', 'ro']] and w.loc == ('dir', SB + '/mnt/m-fakeO'), log(UD_LOG))
check('... quiet: no bar, no message', not bar().isVisible() and not MSG, MSG)

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
