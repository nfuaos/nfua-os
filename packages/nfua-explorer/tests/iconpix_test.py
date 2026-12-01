"""The user's icon sets (2026-11-19: Quick Access, Drives, This PC large art) are drawn pixel for
pixel: each draw size has its own file and that file lands on the screen 1:1, never a rescale of
another size.  Navigation pane rows (16 px: _16 at 1x, _20 at 1.25x, _24 at 1.5x, _32 at 2x),
This PC tiles (48 px) and the Quick access page in medium / large / extra large views at 1x and 2x.

How: render the widget (grab), and look for the expected pixels = the source file drawn 1:1 by
Qt on the background found there; byte-for-byte equal, found inside the item's rect.  Also
proves the check can fail: the next size's file scaled down is NOT found.
Runs on a private hidden screen: bash tests/iconpix_test.sh (one process per scale)."""
import os, sys, time, json, tempfile, shutil, traceback
if os.environ.get('DISPLAY') in (None, '', ':0', ':0.0') or os.environ.get('ICONPIX_PRIVATE') != '1':
    sys.exit('run it through tests/iconpix_test.sh (private hidden screen), never on :0')
SCALE = os.environ.get('ICONPIX_SCALE', '1')
SB = tempfile.mkdtemp(prefix='w10pix-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache', 'Desktop', 'Documents', 'Downloads', 'Music', 'Pictures', 'Videos', 'Render'):
    os.makedirs(H + '/' + d)
for d in ('mnt/os', 'mnt/data', 'mnt/usb', 'mnt/dvd', 'mnt/net'):
    os.makedirs(SB + '/' + d)


def drive(key, mount, kind, network=False, mounted=True, **k):
    d = {"key": key, "label": key, "mount": mount, "dev": "/dev/fake-" + key, "parent": None, "fstype": "ext4",
         "kind": kind, "total": 10**12, "free": 4 * 10**11, "mounted": mounted, "network": network}
    d.update(k)
    return d


json.dump({"local": [drive('System', SB + '/mnt/os', 'os'), drive('Data', SB + '/mnt/data', 'fixed'),
                     drive('Stick', SB + '/mnt/usb', 'usb'), drive('Disc', SB + '/mnt/dvd', 'optical')],
           "network": [drive('//nas/share', SB + '/mnt/net', 'net', True, host='NAS'),
                       drive('//old/gone', '', 'disconnected', True, False, host='OLD')]}, open(SB + '/drives.json', 'w'))
PINS = [H + '/Desktop', H + '/Documents', H + '/Downloads', H + '/Music', H + '/Pictures', H + '/Videos', H + '/Render']
json.dump({"pins": PINS, "view": "details"}, open(SB + '/cfg.json', 'w'))
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_SCALE_FACTOR=SCALE, NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER=SB + '/s.sock',
                  NFUA_EXPLORER_FAKE_DRIVES=SB + '/drives.json')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import core, widgets as W, explorer as X
from nfua_common import testing
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage, QPainter, QColor, QPixmap
from PyQt6.QtCore import Qt, QRect
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
X.ExplorerWindow.message = lambda self, *a, **k: X.QMessageBox.StandardButton.No
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))
ICONS = os.path.join(ROOT, 'icons')
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', '[%sx]' % SCALE, n, '' if c else x, flush=True)


def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.005)
        if cond and cond():
            break


def argb(img):
    return img.convertToFormat(QImage.Format.Format_ARGB32)


def expected(path, bg, scaled_from=None, size=None):
    """The file drawn 1:1 by Qt (as a pixmap, the way the icon engine draws it) on a plain
    background; for the negative check, the other file scaled to `size` first."""
    src = QPixmap(path) if scaled_from is None else \
        QPixmap(scaled_from).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out = QPixmap(src.width(), src.height())
    out.fill(bg)
    p = QPainter(out); p.drawPixmap(0, 0, src); p.end()
    return out.toImage()


def rows_of(img):
    img = argb(img)
    w, bpl = img.width(), img.bytesPerLine()
    raw = bytes(img.constBits().asarray(img.sizeInBytes()))
    return [raw[y * bpl:y * bpl + w * 4] for y in range(img.height())]


def found(shot, region, exp):
    """Is `exp` inside `region` (device pixels) of `shot`, byte for byte?"""
    sub = argb(shot.copy(region))
    srows, erows = rows_of(sub), rows_of(exp)
    if not erows or len(erows) > len(srows):
        return False
    probe = max(range(len(erows)), key=lambda i: len(set(erows[i][k:k + 4] for k in range(0, len(erows[i]), 4))))
    for y in range(len(srows) - len(erows) + 1):
        row = srows[y + probe]
        start = row.find(erows[probe])
        while start >= 0:
            if start % 4 == 0:
                x = start
                if all(srows[y + i][x:x + len(erows[i])] == erows[i] for i in range(len(erows))):
                    return True
            start = row.find(erows[probe], start + 1)
    return False


def shoot(widget):
    pm = widget.grab()
    return pm.toImage(), pm.devicePixelRatio()


def dev(rect, dpr):
    return QRect(int(rect.x() * dpr), int(rect.y() * dpr), int(rect.width() * dpr + 1), int(rect.height() * dpr + 1))


def base_of(name):
    return os.path.join(ICONS, 'folders', core.folder_icons()) if name in core.FOLDER_ICON_NAMES else ICONS


def file_of(name, px):
    return os.path.join(base_of(name), '%s_%d.png' % (name, px))


def svg_of(name):
    f = os.path.join(base_of(name), 'svg', name + '.svg')
    return f if os.path.isfile(f) else None


def larger(name, px):
    sizes = sorted(int(f[len(name) + 1:-4]) for f in os.listdir(base_of(name))
                   if f.startswith(name + '_') and f[len(name) + 1:-4].isdigit())
    return next((s for s in sizes if s > px), None)


def svg_expected(path, bg, px):
    from PyQt6.QtGui import QImageReader
    from PyQt6.QtCore import QSize
    r = QImageReader(path); r.setScaledSize(QSize(px, px)); img = r.read()
    out = QPixmap(px, px); out.fill(bg)
    p = QPainter(out); p.drawPixmap(0, 0, QPixmap.fromImage(img)); p.end()
    return out.toImage()


def expect_exact(label, shot, region, name, px, bg):
    f = file_of(name, px)
    if px > 256:              # above the largest file: the set's svg at exactly that size
        svg = svg_of(name)
        check('%s: %s has an svg for %d px' % (label, name, px), svg is not None)
        if svg:
            hit = found(shot, region, svg_expected(svg, bg, px))
            if not hit and os.environ.get('ICONPIX_DUMP'):
                d = os.environ['ICONPIX_DUMP']; os.makedirs(d, exist_ok=True)
                tag = label.replace(' ', '_')
                shot.copy(region).save(os.path.join(d, tag + '-shot.png')); svg_expected(svg, bg, px).save(os.path.join(d, tag + '-want.png'))
            check('%s: %s svg rendered at %d px, 1:1' % (label, name, px), hit)
            up = QPixmap(file_of(name, 256)).scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation)
            tmp = os.path.join(SB, 'up.png'); up.save(tmp)
            check('%s: (the check tells) %s_256 scaled UP is not what is there' % (label, name),
                  not found(shot, region, expected(tmp, bg)))
        return
    if not os.path.isfile(f):
        check('%s: %s has a %d px file' % (label, name, px), False)
        return
    check('%s: %s_%d drawn 1:1' % (label, name, px), found(shot, region, expected(f, bg)))
    big = larger(name, px)
    if big:
        check('%s: (the check tells) %s_%d scaled down is not what is there' % (label, name, big),
              not found(shot, region, expected(None, bg, file_of(name, big), px)))


w = X.open_window(cfg, ('qa',)); w.setGeometry(20, 20, 1300, 900); w.show(); pump(1.5, lambda: w.local)
w.raise_(); pump(0.5)
nav = w.nav
DPR = nav.devicePixelRatioF()
check('device pixel ratio is the scale asked', abs(DPR - float(SCALE)) < 0.01, DPR)
PX16 = round(16 * DPR)

# ---- the Recycle Bin is the sandbox's own: its home bin + the fake drives' .Trash-UID, never a
# real drive's bin (2026-11-25: a full .Trash-1000 on a real data drive turned this row trash_full)
import extras
_tdirs = extras.trash_dirs()
check('the bins counted are only the test\'s own (no real drive)', all(d.startswith(SB + '/') for d in _tdirs), _tdirs)
_fake_bin = SB + '/mnt/data/.Trash-%d' % os.getuid()
os.makedirs(_fake_bin + '/files'); os.makedirs(_fake_bin + '/info')
check('a fake drive\'s own bin is counted', _fake_bin in extras.trash_dirs(), extras.trash_dirs())
os.rmdir(_fake_bin + '/files'); os.rmdir(_fake_bin + '/info'); os.rmdir(_fake_bin)
check('the test\'s bins are empty (the row shows trash_empty)', not w._trash_full(), extras.trash_dirs())

# ---- navigation pane rows
nav.current = None; nav.hover_item = None
nav.expandAll(); pump(0.5)
img, _ = shoot(nav.viewport())
want = {"quick_access": "Quick access", "qa_desktop": "Desktop", "qa_documents": "Documents", "qa_downloads": "Downloads",
        "qa_music": "Music", "qa_pictures": "Pictures", "qa_videos": "Videos", "qa_folder": "Render",
        "qa_recent": "Recent files", "drive_os": "System", "drive": "Data", "drive_usb": "Stick",
        "drive_optical": "Disc", "drive_net": "share", "drive_disconnected": "gone",
        "this_pc": "This PC", "trash_empty": "Recycle Bin"}
items = {}


def walk(it):
    n = it.data(0, W.ROLE) or {}
    if n.get('icon'):
        items.setdefault(n['icon'], it)
    for i in range(it.childCount()):
        walk(it.child(i))


for i in range(nav.topLevelItemCount()):
    walk(nav.topLevelItem(i))
for name, what in want.items():
    it = items.get(name)
    if it is None:
        check('nav pane: a row with %s (%s)' % (name, what), False, sorted(items))
        continue
    rc = dev(nav.visualItemRect(it), DPR)
    bg = img.pixelColor(rc.x() + 1, rc.y() + 1)
    expect_exact('nav pane row %s' % what, img, rc, name, PX16, bg)

# ---- This PC tiles (48 px)
w.navigate(('pc',)); pump(1)
canvas = w.pc.canvas; canvas.selected = canvas.hover = None; canvas.update(); pump(0.3)
img, _ = shoot(canvas)
tiles = {d['key']: rc for kind, key, rc, d in [(k, key, rc, d) for k, key, rc, d in canvas.items if k == 'tile']}
for key, name in (('System', 'drive_os'), ('Data', 'drive'), ('Stick', 'drive_usb'), ('Disc', 'drive_optical'),
                  ('//nas/share', 'drive_net'), ('//old/gone', 'drive_disconnected')):
    if key not in tiles:
        check('This PC tile %s' % key, False, sorted(tiles))
        continue
    rc = dev(tiles[key], DPR)
    if float(SCALE) in (1.0, 2.0):
        expect_exact('This PC tile %s' % key, img, rc, name, round(48 * DPR), img.pixelColor(rc.x() + 1, rc.y() + 1))

# ---- the Quick access page: medium / large / extra large
if float(SCALE) in (1.0, 2.0):
    w.navigate(('qa',)); pump(1)
    for mode, logical in (('medium', 48), ('large', 96), ('xlarge', 256)):
        px = round(logical * DPR)
        w.set_view(mode, save=False); pump(1)
        v = w.icons
        v.selectionModel().clearSelection(); v.setCurrentIndex(v.model().index(-1, 0)); pump(0.3)
        img, _ = shoot(v.viewport())
        for path, name in ((H + '/Desktop', 'qa_desktop'), (H + '/Render', 'qa_folder'), (H + '/Pictures', 'qa_pictures')):
            r = w.model.row_of(path)
            if r < 0:
                check('Quick access page lists %s' % path, False)
                continue
            rc = dev(v.visualRect(w.model.index(r, 0)), DPR)
            v.scrollTo(w.model.index(r, 0)); pump(0.2); img, _ = shoot(v.viewport())
            rc = dev(v.visualRect(w.model.index(r, 0)), DPR)
            expect_exact('Quick access page %s %s' % (mode, os.path.basename(path)), img, rc, name, px,
                         img.pixelColor(rc.x() + 1, rc.y() + 1))

# ---- the folder sets (key folder_icons): switched LIVE with the window open (no reopening),
# folder previews ON (the default): plain folders show the set's file, a folder with a picture
# gets the picture on the set's folder
FD = H + '/folders'
for d in ('Desktop', 'Documents', 'Downloads', 'Music', 'Pictures', 'Videos', 'plain', 'withpic'):
    os.makedirs(FD + '/' + d)
open(FD + '/archive.zip', 'wb').write(b'PK\x05\x06' + b'\0' * 18)
from PIL import Image as _I
_I.new('RGB', (300, 200), (30, 140, 220)).save(FD + '/withpic/photo.png')
core.SPECIAL_DIRS.update({FD + '/' + d: d.lower() for d in ('Desktop', 'Documents', 'Downloads', 'Music', 'Pictures', 'Videos')})
cfg['folder_previews'] = True
W.THUMB_DIR = SB + '/thumbs'
FOLDERS = (('Desktop', 'desktop'), ('Documents', 'documents'), ('Pictures', 'pictures'), ('plain', 'folder'),
           ('archive.zip', 'zip_folder'))
X.apply_settings(cfg, {'folder_icons': 'classic'})
w.navigate(('dir', FD)); pump(1, lambda: w.model.rowCount() >= 9)
modes = [('details', 16)] + ([('medium', 48), ('large', 96), ('xlarge', 256)] if float(SCALE) in (1.0, 2.0) else [])
from PyQt6.QtCore import QSize as _QS
for mode, logical in modes:
    px = round(logical * DPR)
    w.set_view(mode, save=False); pump(0.8)
    v = w.details if mode == 'details' else w.icons
    v.selectionModel().clearSelection(); pump(0.2)
    pics = {}
    for st in ('classic', 'esports', 'classic'):
        loc_before = w.loc
        X.apply_settings(cfg, {'folder_icons': st}); pump(0.5)
        check('%s: folder_icons = %s in force, the window not reopened' % (mode, st),
              core.folder_icons() == st and w.loc == loc_before)
        for fname, name in FOLDERS:
            r = w.model.row_of(FD + '/' + fname)
            if r < 0:
                check('folder listing has %s' % fname, False)
                continue
            idx = w.model.index(r, 0)
            v.scrollTo(idx); pump(0.2)
            img, _ = shoot(v.viewport())
            rc = dev(v.visualRect(idx), DPR)
            expect_exact('live %s %s %s' % (st, mode, fname), img, rc, name, px, img.pixelColor(rc.x() + 4, rc.y() + 4))
        if mode != 'details':
            idx = w.model.index(w.model.row_of(FD + '/withpic'), 0)
            want = W._load_folder_thumb(FD + '/withpic')
            got = lambda: w.model.data(idx, Qt.ItemDataRole.DecorationRole)
            pump(4, lambda: got() is not None and got().cacheKey() != core.icon('folder').cacheKey())
            pic = got().pixmap(_QS(512, 512)).toImage().convertToFormat(QImage.Format.Format_ARGB32)
            pics.setdefault(st, []).append(pic)
            check('%s %s: the folder with a picture is drawn on the %s folder' % (mode, st, st),
                  want is not None and pic == want.convertToFormat(QImage.Format.Format_ARGB32))
    if mode != 'details':
        check('%s: the picture folder changed with the set and came back' % mode,
              pics['classic'][0] != pics['esports'][0] and pics['classic'][0] == pics['classic'][1])

# the navigation pane: a folder row under an expanded drive, switched live
sub = SB + '/mnt/data/sub'; os.makedirs(sub)
w.navigate(('dir', SB + '/mnt/data')); pump(1)


def find_row():
    for i in range(nav.topLevelItemCount()):
        stack = [nav.topLevelItem(i)]
        while stack:
            it = stack.pop(); stack += [it.child(k) for k in range(it.childCount())]
            n = it.data(0, W.ROLE) or {}
            if n.get('kind') == 'drive' and n.get('path') == SB + '/mnt/data' and not it.isExpanded():
                it.setExpanded(True)          # loads its sub-folders (in the background)
            if n.get('path') == sub:
                return it
    return None


nav.reload_children(SB + '/mnt/data')         # the drive was expanded before sub existed
pump(5, lambda: find_row() is not None)
row = find_row()
check('nav pane shows the folder under the drive', row is not None)
if row is not None:
    nav.current = nav.hover_item = None
    for st in ('esports', 'classic'):
        X.apply_settings(cfg, {'folder_icons': st}); pump(0.5)
        img, _ = shoot(nav.viewport())
        rc = dev(nav.visualItemRect(row), DPR)
        expect_exact('nav pane live %s' % st, img, rc, 'folder', PX16, img.pixelColor(rc.x() + 1, rc.y() + 1))
X.apply_settings(cfg, {'folder_icons': 'classic'})

# ---- the help button's H on the tab row: whole device pixels at every scale, the live accent
hdr = w.header
img, _ = shoot(hdr)
rc = dev(hdr._rects()["tab:?"], DPR)
px = round(16 * DPR)
bgc = img.pixelColor(rc.x() + 1, rc.y() + 1)
exp = QImage(px, px, QImage.Format.Format_ARGB32); exp.fill(bgc)
from look import K as _K
for x, y, side in W.help_h_cells(px):
    for i in range(side):
        for j in range(side):
            exp.setPixelColor(x + i, y + j, QColor(_K.accent))
_hit = found(img, rc, exp)
if not _hit and os.environ.get('ICONPIX_DUMP'):
    img.copy(rc).save(os.path.join(os.environ['ICONPIX_DUMP'], 'help-shot.png')); exp.save(os.path.join(os.environ['ICONPIX_DUMP'], 'help-want.png'))
check('help button: the H on whole pixels in the accent colour (%d px)' % px, _hit)

check('no exceptions', not errs, errs[:1])
w.close(); pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed[:12])), flush=True)
testing.qt_exit(0 if ok else 1)
