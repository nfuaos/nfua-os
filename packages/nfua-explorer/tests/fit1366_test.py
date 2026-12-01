"""Every Explorer window and dialog fits a small screen (wave B2 X5): a 1366 x 768 screen at 100 %
with a 40 px taskbar leaves 1366 x 728; nothing may be larger than that or start outside it.
Offscreen with a 1366 x 768 screen of its own (scale 1), throwaway HOME, no file jobs.
    python3 tests/fit1366_test.py      (prints failures only; V=1 prints every size)"""
import os, sys, time, json, tempfile, traceback
SB = tempfile.mkdtemp(prefix='nfx-fit1366-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
SCREEN = SB + '/screen.json'
json.dump({"synchronousWindowSystemEvents": False, "windowFrameMargins": False,
           "screens": [{"name": "small", "x": 0, "y": 0, "width": 1366, "height": 768,
                        "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, open(SCREEN, 'w'))
for k in ('QT_SCREEN_SCALE_FACTORS', 'QT_SCALE_FACTOR', 'QT_AUTO_SCREEN_SCALE_FACTOR', 'QT_ENABLE_HIGHDPI_SCALING'):
    os.environ.pop(k, None)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen:configfile=' + SCREEN, NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER='nfx-fit1366')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
T = os.path.realpath(H + '/files')
os.makedirs(T + '/a')
for i in range(300):
    open(T + '/file %03d.txt' % i, 'w').write('x' * i)
import zipfile
with zipfile.ZipFile(T + '/pack.zip', 'w') as z:
    z.writestr('inside.txt', 'x')
import core, widgets as W, explorer as X, panels as PN, options as OP, features as F, openwith as OW, copydialog as CD
core.FileJob.__init__ = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('no file jobs in this test'))
from PyQt6.QtWidgets import QApplication, QDialog
from PyQt6.QtCore import QRect
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.style_sheet())
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
errs = []
sys.excepthook = lambda t, v, tb: errs.append(''.join(traceback.format_exception(t, v, tb)))
def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
ok, count = True, 0
def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c or os.environ.get('V'):
        print(('ok   ' if c else 'FAIL ') + n + (('  ' + str(x)) if x and (not c or os.environ.get('V')) else ''), flush=True)

scr = app.primaryScreen()
check('the test screen is 1366 x 768 at scale 1', scr.geometry() == QRect(0, 0, 1366, 768) and scr.devicePixelRatio() == 1,
      (scr.geometry(), scr.devicePixelRatio()))
AREA = QRect(0, 0, 1366, 728)          # the screen without a 40 px taskbar

def fits(name, wdg):
    wdg.show(); pump(0.2)
    g = wdg.frameGeometry()
    mh = wdg.minimumSizeHint()
    check('%s fits 1366 x 728 (%d x %d, smallest %d x %d)' % (name, g.width(), g.height(), mh.width(), mh.height()),
          g.width() <= AREA.width() and g.height() <= AREA.height() and mh.width() <= AREA.width()
          and mh.height() <= AREA.height(), g)
    check('%s lies on the screen' % name, scr.availableGeometry().contains(g), g)
    wdg.close() if not isinstance(wdg, X.ExplorerWindow) else None
    pump(0.05)

w = X.open_window(cfg, ('dir', T)); pump(1)
fits('Explorer window (first start)', w)
w.select_paths([T + '/file 001.txt']); pump(0.1)
for label, paths, drive in (('Properties of a file', [T + '/file 005.txt'], None),
                            ('Properties of a folder', [T + '/a'], None),
                            ('Properties of 300 files', [T + '/file %03d.txt' % i for i in range(300)], None),
                            ('Properties of a drive', [], {"key": "/dev/x", "name": "Data (D:)", "label": "Data",
                             "mount": T, "mounted": True, "kind": "fixed", "network": False, "fstype": "ext4",
                             "total": 2 << 40, "free": 1 << 40, "dev": "/dev/x", "parent": None, "letter": "D:"})):
    extra = w.properties_extra
    try:
        d = W.PropertiesDialog(paths, drive, w, extra)
    except Exception as ex:                 # a drive the dialog cannot read here is not this test's business
        check(label + ' builds', False, repr(ex)); continue
    fits(label, d)
# a video: media details (many rows) + rights + checksums + rating / tags: taller than the screen,
# so the page scrolls inside a dialog that fits
import explorer_features as EF
open(T + '/clip.mp4', 'wb').write(b'\0' * 64)
EF.X.media_info = lambda path: [('Detail %d' % i, 'value %d' % i) for i in range(16)]
d = W.PropertiesDialog([T + '/clip.mp4'], None, w, w.properties_extra)
d.show(); pump(0.6)
fits('Properties of a video (16 media rows)', d)
area = d.findChild(W.FitScroll)
check('... its page scrolls instead of being cut off', area is not None and area.verticalScrollBar().maximum() > 0,
      area and area.verticalScrollBar().maximum())
for tab in ('general', 'view', 'search'):
    fits('Folder Options (%s tab)' % tab, OP.OptionsDialog(cfg, tab, parent=w))
fits('Features', F.FeaturesDialog(cfg, w))
fits('How do you want to open this file?', OW.ChooseAppDialog(T + '/file 001.txt', parent=w))
fits('Rename 300 items', PN.BatchRenameDialog([T + '/file %03d.txt' % i for i in range(300)], w))
keys = ['Entry number %d' % i for i in range(60)]
fits('Arrange this menu (60 entries)', PN.MenuOrderDialog('Item menu', keys, keys, w, hidden=keys[:20]))
fits('Extract Compressed (Zipped) Folders', PN.ExtractDialog(T + '/pack.zip', w))
fits('Map network drive', PN.MapDriveDialog(['Z:', 'Y:'], [], w))
fits('Enter network credentials', PN.CredentialsDialog('\\\\server\\share', 'Wrong password.\n' * 3, w))
fits('Disconnect network drive (40 drives)', PN.DisconnectDialog([('Z:', '\\\\server\\share%d' % i) for i in range(40)], w))
fits('Replace or Skip Files', CD.ReplaceDialog(T + '/file 001.txt', T + '/file 002.txt', w))
fits('About File Explorer', X.ExplorerAboutDialog(w, X.icon('app')))

# the copy window with eight copies (7-Zip-style jobs: they only send their progress), details shown
from PyQt6.QtCore import QObject, pyqtSignal
class FakeJob(QObject):
    progress = pyqtSignal(float, str, str)
    finished_job = pyqtSignal(list, list)
    def __init__(self, i):
        super().__init__()
        self.mode, self.sources, self.dest, self.cancelled = 'copy', [T + '/file %03d.txt' % i], T + '/a', False
    def headline(self):
        return 'Copying 1 item from files to a'
    def cancel(self):
        self.cancelled = True
    def isRunning(self):
        return True
jd = CD.JobsDialog(w)
jobs = [FakeJob(i) for i in range(8)]
for i, j in enumerate(jobs):
    jd.add(j, waiting=i > 0)
for j in jobs:
    j.progress.emit(0.4, j.headline(), 'Name: x')
jd.toggle.more = False
jd.toggle_details()                      # More details on (saved in the test HOME only)
jd.show(); pump(0.4)
fits('Copy window with eight copies, More details', jd)
check('... its job list scrolls instead of growing off the screen', jd.jobs_area.verticalScrollBar().maximum() > 0)
jd1 = CD.JobsDialog(w)
jd1.add(FakeJob(0)); jd1.show(); pump(0.3)
check('one copy: no scroll bar (looks as before)', jd1.jobs_area.verticalScrollBar().maximum() == 0,
      jd1.jobs_area.verticalScrollBar().maximum())
check('no exceptions', not errs, errs[:1])
for x in list(X.WINDOWS): x.close()
pump(0.2)
import shutil; shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
os._exit(0 if ok and not errs else 1)
