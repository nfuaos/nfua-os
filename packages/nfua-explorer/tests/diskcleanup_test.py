"""Disk Cleanup for drives (2026-11-19, user: "add disk cleanup into context menus in my computer"):
This PC's drive menu, the navigation pane's drive menu, the Drive Tools tab and the drive's
Properties (button under the pie) run `nfua-cleanup --drive <mount>` (found through
nfua_common.apps); left out for unmounted and network drives and while nfua-cleanup is not
installed; the drive menu takes part in Arrange / Edit this menu (kind "drive").  Fake drives
(NFUA_EXPLORER_FAKE_DRIVES), a stand-in nfua-cleanup that only writes down its argv, throwaway
HOME and config, PATH without the real ~/.local/bin; offscreen.
    python3 tests/diskcleanup_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10dc-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.local/bin', '.config', '.cache', 'mnt/data', 'mnt/usb', 'mnt/share', 'bin'):
    os.makedirs((H if not d.startswith(('mnt', 'bin')) else SB) + '/' + d)
os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)


def drive(key, label, mount, dev, kind='fixed', network=False, **k):
    d = {"key": key, "label": label, "mount": mount, "dev": dev, "parent": None, "fstype": "ext4", "kind": kind,
         "total": 10**12, "free": 10**11, "mounted": bool(mount), "network": network}
    d.update(k)
    return d


FAKE = {"local": [drive('/', 'Disk', '/', '/dev/fake1', 'os'),
                  drive('Data', 'Data', SB + '/mnt/data', '/dev/fake2'),
                  drive('STICK', 'STICK', SB + '/mnt/usb', '/dev/fake3', 'usb'),
                  drive('Off', 'Off', '', '/dev/fake4', mounted=False)],
        "network": [drive('//nas/music', 'music', SB + '/mnt/share', '//nas/music', 'net', True, host='NAS')]}
json.dump(FAKE, open(SB + '/drives.json', 'w'))
CFGF = SB + '/cfg.json'
json.dump({"pins": [H], "view": "details"}, open(CFGF, 'w'))
LOG = SB + '/cleanup.log'
STAND_IN = SB + '/bin/nfua-cleanup'
open(STAND_IN, 'w').write('#!/bin/sh\nprintf "%%s|" "$@" >> "%s"\necho >> "%s"\n' % (LOG, LOG))
os.chmod(STAND_IN, 0o755)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FAKE_DRIVES=SB + '/drives.json',
                  PATH=SB + '/bin:/usr/bin:/bin')            # the real ~/.local/bin (a real nfua-cleanup) is not on it
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


import core, widgets as W, explorer as X, explorer_features as EF
from PyQt6.QtWidgets import QApplication, QMenu, QDialog, QPushButton
from PyQt6.QtCore import QPoint
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
DIALOGS = []
QDialog.exec = lambda self: (DIALOGS.append(self), 0)[1]
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            break


def calls():
    try:
        return [l.rstrip('|').split('|') for l in open(LOG).read().splitlines() if l]
    except OSError:
        return []


def texts(m):
    return [EF.menu_key(a) for a in m.actions() if not a.isSeparator() and a.isVisible()]


def entry(m, key):
    return next((a for a in m.actions() if not a.isSeparator() and EF.menu_key(a) == key), None)


w = X.open_window(cfg, ('pc',)); w.resize(1100, 650); pump(1, lambda: w.local)
drives = {d['key']: d for d in w.local + w.network}
check('fake drives loaded', {'/', 'Data', 'STICK', 'Off', '//nas/music'} <= set(drives), sorted(drives))
DATA = SB + '/mnt/data'

# ---- core
check('core.cleanup_args: the stand-in, --drive, the mount', core.cleanup_args(DATA) == [STAND_IN, '--drive', DATA],
      core.cleanup_args(DATA))
check('core.can_clean: mounted local yes; unmounted / network no',
      core.can_clean(drives['Data']) and core.can_clean(drives['/']) and core.can_clean(drives['STICK'])
      and not core.can_clean(drives['Off']) and not core.can_clean(drives['//nas/music']))

# ---- This PC's drive menu
MENUS.clear(); w._pc_context(drives['Data'], QPoint(10, 10)); m = MENUS[-1]
t = texts(m)
check('This PC drive menu: Disk Cleanup in the last block, Properties last (wave B2 M-45)', 'Disk Cleanup' in t
      and t[-1] == 'Properties' and t.index(EF.TOOL_ARRANGE) < t.index('Disk Cleanup') < t.index('Properties'), t)
check('... and the menu tools (kind "drive")', EF.TOOL_EDIT in t and EF.TOOL_ARRANGE in t, t)
entry(m, 'Disk Cleanup').trigger()
pump(2, lambda: calls())
check('Disk Cleanup runs nfua-cleanup --drive <mount>', calls() == [['--drive', DATA]], calls())
for key in ('Off', '//nas/music'):
    MENUS.clear(); w._pc_context(drives[key], QPoint(10, 10))
    check('no Disk Cleanup for %s' % ('an unmounted drive' if key == 'Off' else 'a network place'),
          'Disk Cleanup' not in texts(MENUS[-1]), texts(MENUS[-1]))

# ---- navigation pane
MENUS.clear(); w._nav_context({"kind": "drive", "drive": drives['STICK']}, QPoint(10, 10)); m = MENUS[-1]
check('navigation pane drive menu: Disk Cleanup', 'Disk Cleanup' in texts(m), texts(m))
entry(m, 'Disk Cleanup').trigger()
pump(2, lambda: len(calls()) == 2)
check('... for that drive', calls()[-1:] == [['--drive', SB + '/mnt/usb']], calls())

# ---- hide / move it like any entry (Arrange this menu)
EF.set_hidden(cfg, 'drive', 'Disk Cleanup', True); core.save_config(cfg)
MENUS.clear(); w._pc_context(drives['Data'], QPoint(10, 10))
check('hidden with the menu editing: gone from the drive menu', 'Disk Cleanup' not in texts(MENUS[-1]), texts(MENUS[-1]))
EF.set_hidden(cfg, 'drive', 'Disk Cleanup', False)
cfg.setdefault('menu_order', {})['drive'] = ['Disk Cleanup', EF.MENU_SEP, 'Open']
MENUS.clear(); w._pc_context(drives['Data'], QPoint(10, 10))
check('moved with Arrange: Disk Cleanup first', texts(MENUS[-1])[0] == 'Disk Cleanup', texts(MENUS[-1]))
cfg['menu_order'].pop('drive'); core.save_config(cfg)
check('the Arrange dialog knows the drive menu', 'drive' in EF.MENU_TITLES)

# ---- Properties: the button under the pie
DIALOGS.clear(); w.show_properties(drive=dict(drives['Data'], letter='D')); dlg = DIALOGS[-1]
b = dlg.findChild(QPushButton, 'disk_cleanup')
check('drive Properties: Disk Cleanup button', b is not None and b.text() == 'Disk Cleanup')
if b is not None:
    b.click()
    pump(2, lambda: len(calls()) == 3)
    check('... runs it for that drive', calls()[-1:] == [['--drive', DATA]], calls())
dlg.close()
DIALOGS.clear(); w.show_properties(drive=dict(drives['Off'], letter='E', total=10**12, free=10**11)); dlg = DIALOGS[-1]
check('Properties of an unmounted drive: no button', dlg.findChild(QPushButton, 'disk_cleanup') is None)
dlg.close()

# ---- not installed: nowhere
os.remove(STAND_IN)
MENUS.clear(); w._pc_context(drives['Data'], QPoint(10, 10))
check('nfua-cleanup not installed: no Disk Cleanup in the drive menu', 'Disk Cleanup' not in texts(MENUS[-1]), texts(MENUS[-1]))
DIALOGS.clear(); w.show_properties(drive=dict(drives['Data'], letter='D')); dlg = DIALOGS[-1]
check('... and no button in Properties', dlg.findChild(QPushButton, 'disk_cleanup') is None)
dlg.close()

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
