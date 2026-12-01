"""Inside wm_test.sh's hidden session (nfua_hidden with xfwm4): the window place of a real
Explorer window.  The harness gives the throwaway HOME, the private screen and bus."""
import json, os, sys, time
if os.environ.get('DISPLAY') in (None, '', ':0', ':0.0') or os.environ.get('NFUA_COMMON_HIDDEN') != '1':
    sys.exit('run it through tests/wm_test.sh (hidden screen of the harness), never on :0')
W_ = os.environ['W']; T = os.path.join(os.environ['HOME'], 'files'); os.makedirs(T + '/a')
os.environ.update(NFUA_EXPLORER_CONFIG=W_ + '/cfg.json', NFUA_EXPLORER_SERVER=W_ + '/server.sock', NFUA_EXPLORER_FENCE=T)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
json.dump({"pins": [T], "view": "details", "geometry": [300, 200, 900, 600]}, open(W_ + '/cfg.json', 'w'))
import core, widgets as W, explorer as X
from nfua_common.testing import wmcheck
from nfua_common.testing.check import Checks
from nfua_common.qt import winstate as qws
from PyQt6.QtWidgets import QApplication
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = W_ + '/thumbs'
t = Checks('nfua-explorer wm')
saved = lambda: json.load(open(W_ + '/cfg.json'))
w = X.open_window(cfg, ('dir', T)); wmcheck.spin(1200)
t.eq((w.x(), w.y(), w.width(), w.height()), (300, 200, 900, 600), 'the first window comes up at the remembered place')
wmcheck.maximize_restore(t, w, tracker=w.track)
wmcheck.save_restore(t, w, lambda: X.ExplorerWindow(cfg, ('dir', T + '/a')), tracker=w.track)
w.move(420, 260); w.resize(1000, 640); wmcheck.spin(600)
w.showMaximized(); wmcheck.until(lambda: qws.is_big(w)); wmcheck.spin(500)
w.close(); wmcheck.spin(500)
t.eq((saved().get('geometry'), saved().get('maximized')), ([420, 260, 1000, 640], True), 'closed while maximized: the file has the normal place and maximized')
w = X.open_window(cfg, ('dir', T)); wmcheck.until(lambda: qws.is_big(w)); wmcheck.spin(600)
t.ok(qws.is_big(w), 'the next first window opens maximized')
w.showNormal(); wmcheck.until(lambda: not qws.is_big(w)); wmcheck.spin(600)
t.eq((w.x(), w.y(), w.width(), w.height()), (420, 260, 1000, 640), '... and un-maximizes to the remembered normal place')
w.close(); wmcheck.spin(400)
t.eq((saved().get('geometry'), saved().get('maximized')), ([420, 260, 1000, 640], False), 'closed normal: same place, not maximized (no creep by the frame size)')
sys.stdout.flush()
os._exit(t.finish())
