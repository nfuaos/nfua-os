"""Format... (Disk Management's own Format dialog, nfua-diskmgmt --plan format X --json then
--format X) and Write to USB drive... (nfua-usbwriter FILE on .iso / .img).  Stand-in commands that
only write down their argv (never the real ones, never a real drive); fake drives, throwaway HOME,
offscreen.        python3 tests/formatusb_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10fmt-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'files', 'mnt/data', 'mnt/usb'):
    os.makedirs((H + '/' + d) if not d.startswith('mnt') else (SB + '/' + d))
os.makedirs(SB + '/bin'); os.makedirs(SB + '/run'); os.chmod(SB + '/run', 0o700)
for n in ('debian.iso', 'raspi.img', 'notes.txt'):
    open(H + '/files/' + n, 'w').write('x')
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = SB + '/calls.log'
DM = SB + '/bin/nfua-diskmgmt'
open(DM, 'w').write(f'''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
open({LOG!r}, "a").write(json.dumps(["diskmgmt"] + a) + "\\n")
if a[:2] == ["--plan", "format"]:
    t = a[2]
    if t == "/dev/fake-os":
        print(json.dumps({{"action": "format", "target": t, "allowed": False, "tier": "A",
                           "reason": "You cannot format this volume: the running system is on it."}}))
    else:
        print(json.dumps({{"action": "format", "target": t, "tier": "C", "warnings": []}}))
    sys.exit(0)
if a[:1] == ["--format"]:
    if a[1] == "/dev/fake-usb-gone":
        print("The volume is gone.", file=sys.stderr); sys.exit(1)
    sys.exit(0)
sys.exit(2)
''')
UW = SB + '/bin/nfua-usbwriter'
open(UW, 'w').write(f'#!/bin/sh\necho \'["usbwriter", "\'"$1"\'"]\' >> {LOG}\n')
for f in (DM, UW):
    os.chmod(f, 0o755)


def drive(key, mount, kind, dev):
    return {"key": key, "label": key, "mount": mount, "dev": dev, "parent": None, "fstype": "ext4", "kind": kind,
            "total": 10**12, "free": 10**11, "mounted": True, "network": False}


json.dump({"local": [drive('System', '/', 'os', '/dev/fake-os'), drive('Data', SB + '/mnt/data', 'fixed', '/dev/fake-data'),
                     drive('Stick', SB + '/mnt/usb', 'usb', '/dev/fake-usb-gone')], "network": []}, open(SB + '/drives.json', 'w'))
json.dump({"pins": [H], "view": "details"}, open(SB + '/cfg.json', 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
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


import core, explorer as X, explorer_features as EF
from PyQt6.QtWidgets import QApplication, QMenu
from PyQt6.QtCore import QPoint
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
        if cond and cond():
            return True
    return bool(cond and cond())


def calls():
    try:
        return [json.loads(l) for l in open(LOG)]
    except OSError:
        return []


def item(text):
    return next((a for a in MENUS[-1].actions() if not a.isSeparator() and EF.menu_key(a) == text), None)


w = X.open_window(cfg, ('pc',)); w.resize(1000, 600); pump(1, lambda: w.local)
drives = {d['key']: d for d in w.local}
MSG = []
w.message = lambda title, text, kind='warning', buttons=None: MSG.append((title, text))

MENUS.clear(); w._pc_context(drives['Data'], QPoint(5, 5)); a = item('Format...')
check('a data drive: Format... in its menu, enabled (Disk Management said tier C)', a is not None and a.isEnabled(), (calls(), [EF.menu_key(x) for x in MENUS[-1].actions()]))
check('... asked read-only first: --plan format <device> --json', ['diskmgmt', '--plan', 'format', '/dev/fake-data', '--json'] in calls(), calls())
a.trigger(); pump(3, lambda: ['diskmgmt', '--format', '/dev/fake-data'] in calls())
check('... runs nfua-diskmgmt --format <device> (only its Format dialog)', ['diskmgmt', '--format', '/dev/fake-data'] in calls())
MENUS.clear(); w._pc_context(drives['System'], QPoint(5, 5)); a = item('Format...')
check('the system volume: Format... greyed, the reason as its tooltip', a is not None and not a.isEnabled()
      and 'running system' in a.toolTip(), (a and a.toolTip()))
MENUS.clear(); w._nav_context({"kind": "drive", "drive": drives['Stick']}, QPoint(5, 5)); a = item('Format...')
check('navigation pane: Format... too', a is not None and a.isEnabled())
MSG.clear(); a.trigger(); pump(3, lambda: MSG)
check('... refused while running (exit 1): its line in a message', MSG and MSG[-1][1] == 'The volume is gone.', MSG)
w.pc.canvas.select('Data'); MENUS.clear(); w.tab_menu('Drive Tools', QPoint(0, 0))
check('Drive Tools tab: Format', MENUS and item('Format') is not None and item('Format').isEnabled())

# ---- Write to USB drive...
w.navigate(('dir', H + '/files')); pump(1, lambda: w.model.rowCount() == 3)
v = w.file_view()
for name, want in (('debian.iso', True), ('raspi.img', True), ('notes.txt', False)):
    w.select_paths([H + '/files/' + name]); MENUS.clear()
    w._view_context(v, v.visualRect(w.model.index(w.model.row_of(H + '/files/' + name), 0)).center())
    a = item('Write to USB drive...')
    check('%s: Write to USB drive... %s' % (name, 'offered' if want else 'not offered'), (a is not None) == want)
    if a is not None and name == 'debian.iso':
        a.trigger(); pump(2, lambda: ['usbwriter', H + '/files/debian.iso'] in calls())
        check('... runs nfua-usbwriter FILE', ['usbwriter', H + '/files/debian.iso'] in calls(), calls()[-2:])

# ---- the tools missing: nothing offered
os.remove(DM); os.remove(UW)
w.navigate(('pc',)); pump(0.5)
MENUS.clear(); w._pc_context(drives['Data'], QPoint(5, 5))
check('Disk Management missing: no Format...', item('Format...') is None)
w.navigate(('dir', H + '/files')); pump(1, lambda: w.model.rowCount() == 3)
w.select_paths([H + '/files/debian.iso']); MENUS.clear()
w._view_context(v, v.visualRect(w.model.index(w.model.row_of(H + '/files/debian.iso'), 0)).center())
check('the USB writer missing: no Write to USB drive...', item('Write to USB drive...') is None)

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
