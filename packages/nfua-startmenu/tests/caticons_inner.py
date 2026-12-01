"""Category icons at one screen scale (run by sandbox_inner.py inside the sandbox, once per scale with
QT_SCALE_FACTOR = 1, 1.25, 1.5, 2): every size the menu can draw a category icon at (logical 16-48:
the All Programs list 18, stretched rows 18-32, icon_size 16-48) has its exact file, and the icon is
drawn 1:1 from it (pixmap and a real paint compared pixel for pixel with the file). Prints PASS / FAIL."""
import importlib.util, os, sys
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QIcon, QImage, QPainter
from PyQt6.QtWidgets import QApplication

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = QApplication(sys.argv[:1])
spec = importlib.util.spec_from_file_location('w7m', os.path.join(HERE, 'nfua-startmenu.py'))
w7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w7)
sys.path.insert(0, os.path.join(HERE, 'tools'))
import make_category_icons as mk

dpr = app.primaryScreen().devicePixelRatio()
SCALE = os.environ.get('W7_SCALE', '1')
FOLDERS = {'development': 'Development', 'games': 'Games', 'graphics': 'Graphics', 'help': 'Help', 'internet': 'Internet',
           'multimedia': 'Multimedia', 'system': 'Settings', 'utilities': 'Utilities', 'lost-and-found': 'Lost & Found',
           'nfua-administrative-tools': 'NFUA Administrative Tools', 'nfua-system': 'NFUA System', 'office': 'Office'}


def out(ok, name, info=''):
    print(('PASS ' if ok else 'FAIL ') + name + (' ' + str(info) if info and not ok else ''), flush=True)


def same(a, b):
    a = a.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    b = b.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return a.size() == b.size() and all(a.pixel(x, y) == b.pixel(x, y) for y in range(a.height()) for x in range(a.width()))


out(abs(dpr - float(SCALE)) < 1e-6, 'scale %s: screen device pixel ratio' % SCALE, dpr)
for cw in mk.COLOURWAYS:
    w7.set_category_icons(cw)
    for name, folder in FOLDERS.items():
        out(w7.category_icon(folder) == 'catslot:' + name, 'scale %s %s: folder %r has its own icon' % (SCALE, cw, folder),
            w7.category_icon(folder))
        bad = []
        for n in mk.LOGICAL:
            px = w7.qround(n * dpr)
            f = os.path.join(HERE, 'icons', 'category', '%s-%s_%d.png' % (name, cw, px))
            if not os.path.isfile(f):
                bad.append('%d: no file %s' % (n, os.path.basename(f))); continue
            ic = w7.fast_icon(w7.category_icon(folder), n)
            pm = ic.pixmap(QSize(n, n), dpr)
            want = QImage(f)
            if pm.width() != px or not same(pm.toImage(), want):
                bad.append('%d: pixmap %dx%d not the file %s' % (n, pm.width(), pm.height(), os.path.basename(f))); continue
            used = w7._CAT_USED.get(name, '')
            if os.path.realpath(used) != os.path.realpath(f):
                bad.append('%d: drawn from %s' % (n, used)); continue
            # a real paint, as the list's delegate does it: the icon lands 1:1 on a device-pixel canvas
            canvas = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
            canvas.setDevicePixelRatio(dpr); canvas.fill(Qt.GlobalColor.transparent)
            p = QPainter(canvas); ic.paint(p, QRect(0, 0, n, n)); p.end()
            canvas.setDevicePixelRatio(1.0)
            if not same(canvas, want):
                bad.append('%d: painted picture differs from %s' % (n, os.path.basename(f)))
        out(not bad, 'scale %s %s: %s exact file and 1:1 at all %d sizes' % (SCALE, cw, name, len(mk.LOGICAL)), bad[:3])
# plain folder icon: the user's Folder set (classic | esports, the Explorer's folder_icons), exact file 1:1
for fs in w7.FOLDER_SETS:
    w7.set_folder_set(fs)
    bad = []
    for n in mk.LOGICAL:
        px = w7.qround(n * dpr)
        f = os.path.join(HERE, 'icons', 'folder', 'folder-%s_%d.png' % (fs, px))
        if not os.path.isfile(f):
            bad.append('%d: no file %s' % (n, os.path.basename(f))); continue
        ic = w7.fast_icon('folder', n)
        want = QImage(f)
        canvas = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.setDevicePixelRatio(dpr); canvas.fill(Qt.GlobalColor.transparent)
        p = QPainter(canvas); ic.paint(p, QRect(0, 0, n, n)); p.end()
        canvas.setDevicePixelRatio(1.0)
        if os.path.realpath(w7._CAT_USED.get('folder', '')) != os.path.realpath(f) or not same(canvas, want):
            bad.append('%d: drawn from %s' % (n, w7._CAT_USED.get('folder')))
    out(not bad, 'scale %s: folder icon (%s set) exact file and 1:1 at all %d sizes' % (SCALE, fs, len(mk.LOGICAL)), bad[:3])
    # a folder with no category icon shows it too
    out(w7.category_icon('Some Other Folder') == 'folder', 'scale %s: unknown folder uses the folder icon' % SCALE)
w7.set_folder_set('classic')
