"""Phones and cameras under This PC (2026-11-19, user: "Android (MTP) / iPhone photo import
working as smoothly as USB drives"): devices.py + the Explorer's "dev" location.

A stand-in `gio` (tests/stand_in_gio.py) plays an Android phone (mtp), an iPhone (afc) and a
camera (gphoto2) with folders on disk; a stand-in nfua-import writes down its argv; fake drives,
throwaway HOME and config, PATH without the real ~/.local/bin; offscreen.  Never a real device.
    python3 tests/devices_test.py        (exit 1 on failure)"""
import os, sys, time, json, tempfile, shutil, pwd, traceback
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='w10dev-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.local/bin', '.config', '.cache', 'Pictures'):
    os.makedirs(H + '/' + d)
for d in ('bin', 'gio', 'out', 'run', 'mnt/data'):
    os.makedirs(SB + '/' + d)
os.chmod(SB + '/run', 0o700)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)

# ---- the devices: folders that play their storage
PHONE, IPHONE, CAMERA = 'mtp://Google_Pixel_7_ABC123/', 'afc://00008110-000A/', 'gphoto2://Canon_EOS_R50/'
T = {}
for name in ('phone', 'iphone', 'camera'):
    T[name] = SB + '/dev-' + name
OLD = 1_700_000_000


def put(path, data=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(data)
    os.utime(path, (OLD, OLD))


put(T['phone'] + '/Internal shared storage/DCIM/Camera/IMG_0001.jpg', b'A' * 3000)
put(T['phone'] + '/Internal shared storage/DCIM/Camera/IMG 0002 é.jpg', b'B' * 5000)
put(T['phone'] + '/Internal shared storage/DCIM/Camera/sub/VID_0003.mp4', b'C' * 7000)
put(T['phone'] + '/Internal shared storage/Download/notes.txt', b'hello')
put(T['iphone'] + '/DCIM/100APPLE/IMG_1000.HEIC', b'H' * 100)
put(T['camera'] + '/DCIM/100CANON/IMG_9000.JPG', b'J' * 100)
STATE = SB + '/gio/state.json'
json.dump({"devices": [
    {"uri": PHONE, "label": "Pixel 7", "monitor": "MTP", "mounted": False, "tree": T['phone']},
    {"uri": IPHONE, "label": "My iPhone", "monitor": "Afc", "mounted": False, "locked": True, "tree": T['iphone']},
    {"uri": CAMERA, "label": "Canon EOS R50", "monitor": "GPhoto2", "mounted": True, "tree": T['camera']}]},
    open(STATE, 'w'))
shutil.copy(os.path.join(HERE, 'stand_in_gio.py'), SB + '/bin/gio'); os.chmod(SB + '/bin/gio', 0o755)
IMPORT_LOG = SB + '/import.log'
STAND_IN = SB + '/bin/nfua-import'
open(STAND_IN, 'w').write('#!/bin/sh\nprintf "%%s|" "$@" >> "%s"\necho >> "%s"\n' % (IMPORT_LOG, IMPORT_LOG))
os.chmod(STAND_IN, 0o755)
json.dump({"local": [{"key": "Data", "label": "Data", "mount": SB + '/mnt/data', "dev": "/dev/fake2", "parent": None,
                      "fstype": "ext4", "kind": "fixed", "total": 10**12, "free": 10**11, "mounted": True,
                      "network": False}],
           "network": [], "devices": "gio"}, open(SB + '/drives.json', 'w'))
CFGF = SB + '/cfg.json'
json.dump({"pins": [H], "view": "details"}, open(CFGF, 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  XDG_RUNTIME_DIR=SB + '/run', QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=CFGF,
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FAKE_DRIVES=SB + '/drives.json',
                  GIO_FAKE=SB + '/gio', PATH=SB + '/bin:/usr/bin:/bin')     # no real ~/.local/bin, the stand-in gio first
sys.path.insert(0, ROOT)
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else x, flush=True)


import core, devices as DV, explorer as X, explorer_features as EF, widgets as W
from PyQt6.QtWidgets import QApplication, QMenu, QDialog, QMessageBox, QFileDialog
from PyQt6.QtCore import QPoint, QMimeData
app = QApplication([]); app.setStyle('Fusion')
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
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


def calls():
    try:
        return [json.loads(l) for l in open(SB + '/gio/calls.log')]
    except OSError:
        return []


def texts(m):
    return [EF.menu_key(a) for a in m.actions() if not a.isSeparator() and a.isVisible()]


def entry(m, key):
    return next((a for a in m.actions() if not a.isSeparator() and EF.menu_key(a) == key), None)


def names():
    return [e.name for e in w.model.rows]


def state():
    return {d['uri']: d for d in json.load(open(STATE))['devices']}


# ---- parsing gio's list (real-shaped output: drives and file mounts are not devices)
sample = """Drive(0): Samsung SSD
  Type: GProxyDrive (GProxyVolumeMonitorUDisks2)
  Volume(0): Torrent
    Type: GProxyVolume (GProxyVolumeMonitorUDisks2)
    Mount(0): Torrent -> file:///run/media/u/Torrent
      default_location=file:///run/media/u/Torrent
Volume(0): Pixel 7
  Type: GProxyVolume (GProxyVolumeMonitorMTP)
  activation_root=mtp://Google_Pixel_7_ABC123/
  Mount(0): Pixel 7 -> mtp://Google_Pixel_7_ABC123/
    default_location=mtp://Google_Pixel_7_ABC123/
Volume(1): iPhone
  activation_root=afc://00008110-000A/
Mount(0): Canon -> gphoto2://Canon_EOS_R50/
Mount(1): sftp host -> sftp://host/
"""
got = DV.parse_mounts(sample)
check('parse: the three devices only, in order', [d['uri'] for d in got] == [PHONE, IPHONE, CAMERA], got)
check('parse: kinds and mounted', [(d['kind'], d['mounted']) for d in got] ==
      [('phone', True), ('iphone', False), ('camera', True)], got)
check('parse: labels', [d['label'] for d in got] == ['Pixel 7', 'iPhone', 'Canon'], got)
check('is_uri', DV.is_uri(PHONE + 'x') and DV.is_uri(IPHONE) and not DV.is_uri('/tmp/x') and not DV.is_uri('sftp://h/s'))
check('smb: a location (mapped share without gvfs-fuse), never listed as a phone',
      DV.is_uri('smb://h/s') and DV.parse_mounts('Mount(0): s on h -> smb://h/s/\n') == [])
check('friendly: a locked iPhone says what to do',
      DV.friendly('Device Locked: The device is locked.', IPHONE).startswith('Unlock your phone or tablet and tap Trust.'))
check('friendly: an Android phone in charging mode says what to do',
      DV.friendly('Unable to connect to MTP device', PHONE).startswith('Unlock your phone'))
check('a real test HOME never asks the real gio', DV.in_test())

# ---- This PC and the navigation pane
w = X.open_window(cfg, ('pc',)); w.resize(1100, 650)
pump(3, lambda: any(d.get('device') for d in w.local))
devs = {d['key']: d for d in w.local if d.get('device')}
check('This PC lists the phone, the iPhone and the camera', set(devs) == {PHONE, IPHONE, CAMERA}, list(devs))
check('... after the drives, without a letter', w.local[0]['key'] == 'Data' and all(d['letter'] is None for d in devs.values()))
check('... in the canvas', {d['key'] for d in w.pc.canvas.drives()} >= {PHONE, IPHONE, CAMERA})
check('... with the device icons (slot or the USB drive icon)', not core.icon('drive_phone').isNull()
      and not core.icon('drive_iphone').isNull() and not core.icon('drive_camera').isNull())
labels = []
it = w.nav.topLevelItem(0)
for i in range(w.nav.topLevelItemCount()):
    top = w.nav.topLevelItem(i)
    for k in range(top.childCount()):
        labels.append((top.child(k).data(0, W.ROLE) or {}).get('label'))
check('navigation pane lists them under This PC', {'Pixel 7', 'My iPhone', 'Canon EOS R50'} <= set(labels), labels)

# ---- the device menu
MENUS.clear(); w._pc_context(devs[PHONE], QPoint(10, 10)); m = MENUS[-1]
t = texts(m)
check('device menu: Open, new window, Import pictures and videos ... Properties last',
      t[:3] == ['Open', 'Open in new window', 'Import pictures and videos'] and t[-1] == 'Properties', t)
check('... no drive verbs (Eject, Format, Disk Cleanup, Rename)', not {'Eject', 'Format...', 'Disk Cleanup', 'Rename'} & set(t), t)
check('... arrangeable (kind "device")', EF.TOOL_EDIT in t and 'device' in EF.MENU_TITLES, t)
entry(m, 'Import pictures and videos').trigger()
pump(2, lambda: os.path.exists(IMPORT_LOG))
check('Import runs nfua-import --device <uri>', open(IMPORT_LOG).read().split('\n')[0].rstrip('|').split('|') == ['--device', PHONE]
      if os.path.exists(IMPORT_LOG) else False)
MENUS.clear(); w._nav_context({"kind": "drive", "drive": devs[CAMERA]}, QPoint(10, 10))
check('navigation pane: the same device menu', texts(MENUS[-1])[:2] == ['Open', 'Open in new window'], texts(MENUS[-1]))
EF.set_hidden(cfg, 'device', 'Properties', True)
MENUS.clear(); w._pc_context(devs[PHONE], QPoint(10, 10))
check('hidden with Edit this menu', 'Properties' not in texts(MENUS[-1]), texts(MENUS[-1]))
EF.set_hidden(cfg, 'device', 'Properties', False)

# ---- open: mounted first, then browsed
MSG = []
answer = [QMessageBox.StandardButton.No]
w.message = lambda title, text, kind='warning', buttons=None: (MSG.append((title, text)), answer[0])[1]
w.open_drive(devs[PHONE])
pump(3, lambda: w.loc[0] == 'dev' and names())
check('opening an unmounted phone mounts it (gio mount <uri>)', ['mount', PHONE] in calls(), calls()[-3:])
check('... and shows its storage', w.loc == ('dev', PHONE, '') and names() == ['Internal shared storage'], (w.loc, names()))
check('... title = the device name', w.loc_title(w.loc) == 'Pixel 7', w.loc_title(w.loc))
w.open_entry(w.model.rows[0]); pump(3, lambda: 'DCIM' in names())
w.open_entry(next(e for e in w.model.rows if e.name == 'DCIM')); pump(3, lambda: 'Camera' in names())
w.open_entry(next(e for e in w.model.rows if e.name == 'Camera'))
pump(3, lambda: 'IMG_0001.jpg' in names())
check('folders open inside the device', w.loc == ('dev', PHONE, 'Internal shared storage/DCIM/Camera'), w.loc)
check('... files with sizes and dates', sorted((e.name, e.size, int(e.mtime)) for e in w.model.rows if not e.is_dir) ==
      [('IMG 0002 é.jpg', 5000, OLD), ('IMG_0001.jpg', 3000, OLD)], [(e.name, e.size, e.mtime) for e in w.model.rows])
check('address bar crumbs: This PC > Pixel 7 > ... > Camera', [c[0] for c in w.crumbs(w.loc)] ==
      ['This PC', 'Pixel 7', 'Internal shared storage', 'DCIM', 'Camera'], w.crumbs(w.loc))
check('model read-only (no rename / new folder there)', w.model.readonly)

# ---- right-click inside
w.select_paths([e.path for e in w.model.rows if e.name == 'IMG_0001.jpg'])
MENUS.clear(); w._dev_context(QMenu(), w.selected_entries()) if False else None
m = QMenu(); w._dev_context(m, w.selected_entries()); t = texts(m)
check('item menu: Open, Copy to..., Copy, Delete, Properties', t == ['Open', 'Copy to...', 'Copy', 'Delete', 'Properties'], t)
m = QMenu(); w._dev_context(m, []); t = texts(m)
check('background menu: Import pictures and videos, Refresh', t == ['Import pictures and videos', 'Refresh'], t)

# ---- copy out: clipboard + paste, with the copy dialog's job
OUT = SB + '/out'
w.select_paths([e.path for e in w.model.rows if not e.is_dir] + [e.path for e in w.model.rows if e.name == 'sub'])
w.copy(cut=True)
paths, cut = w.clipboard_files()
check('Copy puts the device uris on the clipboard (Cut copies there)', not cut and len(paths) == 3 and all(DV.is_uri(p) for p in paths),
      (paths, cut))
w.paste(OUT)
want = {OUT + '/IMG_0001.jpg': 3000, OUT + '/IMG 0002 é.jpg': 5000, OUT + '/sub/VID_0003.mp4': 7000}
pump(10, lambda: all(os.path.isfile(p) for p in want) and not w.jobs)
check('Paste copies the files and the folder out', {p: os.path.getsize(p) for p in want if os.path.isfile(p)} == want,
      os.listdir(OUT))
check('... with their dates', all(int(os.path.getmtime(p)) == OLD for p in want if os.path.isfile(p)))
check('... no .part files left', not [f for _r, _d, fs in os.walk(OUT) for f in fs if f.endswith('.part')])
check('... nothing deleted on the phone', os.path.isfile(T['phone'] + '/Internal shared storage/DCIM/Camera/IMG_0001.jpg'))
# again: the conflict question comes; "skip" for all
asked = []
orig_job_ui = X.JobUI
w.paste(OUT)
pump(1, lambda: w.jobs and getattr(w.jobs[0].job, 'asking', False))
if w.jobs:
    asked.append(True)
    w.jobs[0].job.answer('skip', True)
pump(10, lambda: not w.jobs)
check('copying again asks Replace or Skip (and Skip keeps the files)', asked and
      all(os.path.getsize(p) == n for p, n in want.items()), asked)

# ---- drag out = drop on a folder of this PC
OUT2 = SB + '/out2'; os.makedirs(OUT2)
md = DV.mime_with(QMimeData(), [w.model.rows[[e.name for e in w.model.rows].index('IMG_0001.jpg')].path])
check('drag data carries the uri as given', DV.paths_of_mime(md) == [PHONE + 'Internal%20shared%20storage/DCIM/Camera/IMG_0001.jpg'],
      DV.paths_of_mime(md))
w.drop_files(DV.paths_of_mime(md), OUT2)
pump(10, lambda: os.path.isfile(OUT2 + '/IMG_0001.jpg') and not w.jobs)
check('dropped on a folder: copied there (never moved)', os.path.getsize(OUT2 + '/IMG_0001.jpg') == 3000
      and os.path.isfile(T['phone'] + '/Internal shared storage/DCIM/Camera/IMG_0001.jpg'))
check('mixed lists: local paths survive', DV.paths_of_mime(DV.mime_with(QMimeData(), ['/tmp/a b', PHONE])) == ['/tmp/a b', PHONE])

# ---- delete on the phone: only after the usual confirm
target = T['phone'] + '/Internal shared storage/DCIM/Camera/IMG 0002 é.jpg'
w.select_paths([e.path for e in w.model.rows if e.name == 'IMG 0002 é.jpg'])
MSG.clear(); answer[0] = QMessageBox.StandardButton.No
w.delete()
pump(1)
check('Delete asks first (permanently, no Recycle Bin)', MSG and 'permanently delete' in MSG[0][1] and 'Recycle Bin' in MSG[0][1], MSG)
check('... No keeps it', os.path.isfile(target) and not any(c[:1] == ['remove'] for c in calls()))
MSG.clear(); answer[0] = QMessageBox.StandardButton.Yes
w.select_paths([e.path for e in w.model.rows if e.name == 'IMG 0002 é.jpg'])
w.delete()
pump(3, lambda: not os.path.exists(target) and 'IMG 0002 é.jpg' not in names() and 'sub' in names())
check('... Yes deletes it on the device (gio remove)', not os.path.exists(target) and any(c[:1] == ['remove'] for c in calls()))
check('... and the folder is read again', 'IMG 0002 é.jpg' not in names(), names())
w.select_paths([e.path for e in w.model.rows if e.name == 'sub'])
w.delete()
pump(3, lambda: not os.path.exists(T['phone'] + '/Internal shared storage/DCIM/Camera/sub'))
check('deleting a folder: everything in it', not os.path.exists(T['phone'] + '/Internal shared storage/DCIM/Camera/sub'), (MSG[-2:], names(), w.selected_paths(), calls()[-4:]))

# ---- up, typed address
w.go_up(); pump(3, lambda: 'Camera' in names())
check('Up: the parent folder on the device', w.loc == ('dev', PHONE, 'Internal shared storage/DCIM'), w.loc)
w.go_typed(PHONE + 'Internal%20shared%20storage/Download'); pump(3, lambda: 'notes.txt' in names())
check('typed mtp:// address opens that folder', w.loc == ('dev', PHONE, 'Internal shared storage/Download') and names() == ['notes.txt'],
      (w.loc, names()))
w.go_up(); w.go_up(); w.go_up(); pump(1)
check('Up from the top of the device: This PC', w.loc == ('pc',), w.loc)

# ---- an iPhone that is locked / not trusted yet
MSG.clear()
w.open_drive(devs[IPHONE])
pump(3, lambda: MSG)
check('locked AFC phone: "Unlock your phone or tablet and tap Trust"', MSG and 'Unlock your phone or tablet and tap Trust' in MSG[-1][1], MSG)
check('... stays on This PC', w.loc == ('pc',), w.loc)
s = json.load(open(STATE)); [d.update(locked=False) for d in s['devices'] if d['uri'] == IPHONE]; json.dump(s, open(STATE, 'w'))
MSG.clear()
w.open_drive(devs[IPHONE]); pump(3, lambda: w.loc[0] == 'dev' and names())
check('unlocked: it opens', w.loc == ('dev', IPHONE, '') and names() == ['DCIM'] and not MSG, (w.loc, names(), MSG))

# ---- a camera already mounted: no mount call
n_mount = sum(1 for c in calls() if c[:1] == ['mount'] and c[1:] != ['-li'])
w.open_drive(devs[CAMERA]); pump(3, lambda: w.loc == ('dev', CAMERA, '') and names())
check('mounted camera opens without mounting again', names() == ['DCIM'] and
      sum(1 for c in calls() if c[:1] == ['mount'] and c[1:] != ['-li']) == n_mount, names())

# ---- nfua-import not installed: the verb is gone
os.remove(STAND_IN)
MENUS.clear(); w._pc_context(devs[PHONE], QPoint(10, 10))
check('nfua-import missing: no Import in the device menu', 'Import pictures and videos' not in texts(MENUS[-1]), texts(MENUS[-1]))
m = QMenu(); w._dev_context(m, []);
check('... nor inside the device', 'Import pictures and videos' not in texts(m), texts(m))

# ---- the Desktop shares this code: a phone item never becomes a shortcut / pin
w.navigate(('dir', OUT)); pump(2)
QApplication.clipboard().setMimeData(DV.mime_with(QMimeData(), [PHONE + 'x.jpg'], False))
before = set(os.listdir(OUT)); w.paste_shortcut(OUT); pump(0.3)
check('Paste shortcut ignores device items', set(os.listdir(OUT)) == before)

# ---- a phone folder asked for from outside (wave B1 G2: the Desktop's copy window links hand a
#      phone / camera address to this process as OPEN <uri>; it opened This PC)
import run as RUN
uri = PHONE + 'Internal%20shared%20storage/DCIM/Camera'
check('start_target: a phone address is that folder on the device',
      X.start_target(uri) == (('dev', PHONE, 'Internal shared storage/DCIM/Camera'), None), X.start_target(uri))
check('... a camera address too', X.start_target(CAMERA + 'DCIM') == (('dev', CAMERA, 'DCIM'), None), X.start_target(CAMERA + 'DCIM'))
check('... smb:// stays a network address (mounted the address bar way)', X.start_target('smb://h/s/x') == (('pc',), None))
check('run.py hands phone / camera addresses and trash: over as they are (never made a path)',
      [RUN.open_arg(a) for a in (uri, IPHONE, CAMERA + 'DCIM', 'trash:', 'This PC', 'smb://h/s')] ==
      [uri, IPHONE, CAMERA + 'DCIM', 'trash:', 'This PC', 'smb://h/s'],
      [RUN.open_arg(a) for a in (uri, IPHONE, 'trash:')])
check('... a plain path is still made absolute', RUN.open_arg('rel/x') == os.path.abspath('rel/x'), RUN.open_arg('rel/x'))
def open_now():
    return [x for x in QApplication.topLevelWidgets() if isinstance(x, X.ExplorerWindow) and not x.isHidden()]


before_open = set(open_now())
reply = X.command(cfg, None, 'OPEN\t' + uri)
w2 = next((x for x in open_now() if x not in before_open), None)
pump(3, lambda: w2 is not None and w2.loc[0] == 'dev' and 'IMG_0001.jpg' in [e.name for e in w2.model.rows])
check('OPEN <phone address> opens a window in that phone folder (not This PC)',
      reply == 'OK' and w2 is not None and w2.loc == ('dev', PHONE, 'Internal shared storage/DCIM/Camera')
      and 'IMG_0001.jpg' in [e.name for e in w2.model.rows], (reply, w2 and w2.loc))
st = [x for x in X.hook_state()['windows'] if x['location'] == 'dev']
check('--status names the device folder of such a window', st and st[-1]['path'] == DV.folder_uri(w2.loc), st)
if w2 is not None:
    w2.close(); pump(0.2)

# ---- Wave 4A Item 4: GVFS/MTP path sanitization
import stat as _stat
for bad in ('', '.', '..', 'a/b', 'a\\b', 'a\x00b'):
    try:
        DV._safe_name(bad)
        ok_bad = False
    except DV.DeviceError:
        ok_bad = True
    check('Wave4A: _safe_name rejects %r' % bad, ok_bad)

for bad_uri in (PHONE + '%2e%2e', PHONE + '%2e', PHONE + 'a%2fb', PHONE + 'a%5cb', PHONE + 'a%00b'):
    try:
        DV.name_of(bad_uri)
        ok_u = False
    except DV.DeviceError:
        ok_u = True
    check('Wave4A: name_of rejects %s' % bad_uri, ok_u)

_orig_gio = DV._gio
_fake_out = "\n".join([
    f"{PHONE}%2e%2e\t0\t(directory)\t",
    f"{PHONE}a%2fb.jpg\t10\t(regular)\t",
    f"{PHONE}x%5cy.jpg\t10\t(regular)\t",
    f"{PHONE}disp.jpg\t10\t(regular)\tstandard::display-name=../evil",
    f"{PHONE}good.jpg\t123\t(regular)\tstandard::display-name=good.jpg",
])
DV._gio = lambda *a, **kw: type('R', (), {'returncode': 0, 'stdout': _fake_out, 'stderr': ''})()
try:
    lf = DV.list_folder(PHONE)
    check('Wave4A: list_folder skips unsafe decoded/display names and keeps valid ones',
          [e.name for e in lf] == ['good.jpg'], [e.name for e in lf])
finally:
    DV._gio = _orig_gio

_orig_lf = DV.list_folder
DV.list_folder = lambda _u: [DV.DevEntry('../escape', PHONE + '../escape', False, 5, 0.0)]
try:
    DV.walk(PHONE)
    walk_bad = False
except DV.DeviceError:
    walk_bad = True
finally:
    DV.list_folder = _orig_lf
check('Wave4A: walk rejects unsafe entry names', walk_bad)

_trap_dest = SB + '/dev_dest'
_trap_out = SB + '/dev_outside'
os.makedirs(_trap_dest, exist_ok=True)
os.makedirs(_trap_out, exist_ok=True)
_j_bad = DV.CopyOutJob([(PHONE + '%2e%2e%2fdev_outside%2fpwn.txt', False, 5, None)], _trap_dest)
_j_bad.run()
check('Wave4A: CopyOutJob rejects unquoted traversal URI and writes nothing outside dest',
      bool(_j_bad.errors) and not os.path.exists(_trap_out + '/pwn.txt'), (_j_bad.errors, os.listdir(_trap_out)))

os.symlink(_trap_out, _trap_dest + '/sub')
_orig_walk = DV.walk
DV.walk = lambda _u: ([(PHONE + 'sub/pwn2.txt', 'pwn2.txt', 5, None)], [])
_j_sym = DV.CopyOutJob([(PHONE + 'sub', True, 0, None)], _trap_dest)
_j_sym.run()
DV.walk = _orig_walk
check('Wave4A: CopyOutJob verifies realpath stays strictly inside dest',
      bool(_j_sym.errors) and not os.path.exists(_trap_out + '/pwn2.txt'), (_j_sym.errors, os.listdir(_trap_out)))

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
