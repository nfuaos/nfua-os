"""Regional format: every number, size and date the Explorer shows follows the shell-wide
setting (nfua_common.fmt, region.json) and an open window follows a change.  Offscreen,
throwaway HOME, a private region file (never the real one).
    python3 tests/region_test.py      (V=1 prints every check)"""
import os, sys, time, json, tempfile, shutil, traceback, re, atexit
SB = tempfile.mkdtemp(prefix='w10reg2-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
atexit.register(lambda: shutil.rmtree(SB, ignore_errors=True))
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
REGION = SB + '/region/region.json'; os.makedirs(SB + '/region')
def region(numbers, dates): 
    tmp = REGION + '.tmp'; json.dump({'numbers': numbers, 'dates': dates}, open(tmp, 'w')); os.replace(tmp, REGION)
region('uk_UA', 'uk_UA')
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_SHELL_REGION_FILE=REGION)
for k in ('DISPLAY', 'QT_SCREEN_SCALE_FACTORS', 'SESSION_MANAGER', 'NFUA_SHELL_REGION'): os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
T = os.path.realpath(H + '/files'); os.makedirs(T + '/sub')
open(T + '/small.txt', 'wb').write(b'x' * 1536)
with open(T + '/big.bin', 'wb') as f: f.truncate(1213000000)
with open(T + '/mid.bin', 'wb') as f: f.truncate(15 * 1024 * 1024 + 700000)
for n in ('small.txt', 'big.bin', 'mid.bin'): os.utime(T + '/' + n, (1500000000, 1500000000))
import locale
import core, widgets as W, explorer as X, explorer_features as EF
ok = True; count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
check('the shared format module is loaded', core.FMT is not None)
class Outside(Exception): pass
def fj(self, *a, **k): raise Outside(a)
core.FileJob.__init__ = fj
from PyQt6.QtWidgets import QApplication, QLabel
from PyQt6.QtCore import qInstallMessageHandler
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
LC = locale.setlocale(locale.LC_ALL)             # as Qt left it at start
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg; W.THUMB_DIR = SB + '/thumbs'
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.005)
        if cond and cond(): break
core.FMT.on_change(X.refresh_formats)                 # as main() does
w = X.open_window(cfg, ('dir', T)); w.resize(1200, 700); pump(1)
m = w.model; row = lambda n: m.row_of(T + '/' + n)
cell = lambda n, col: m.data(m.index(row(n), col))
def shown_texts():
    """Everything with numbers the window shows now: list cells, status bar, helper outputs."""
    out = [str(m.data(m.index(r, c)) or '') for r in range(m.rowCount()) for c in range(m.columnCount())]
    out += [w.status.items_text, w.status.sel_text]
    a = EF.ArcEntry('/x.zip', '', 'f.bin', False, 5000000, 1234567, 1500000000)
    out += [a.col4, a.ratio, core.fmt_size(1213000000000), core.fmt_size(1610612736), core.fmt_bytes(1234567), core.fmt_num(12345), core.fmt_num(29.97, max_decimals=3),
            core.fmt_num(1.5, 1), core.fmt_pct(63), core.fmt_size(12345678) + '/s', core.fmt_kb(1234567890)]
    return out
order = lambda: [e.name for e in m.rows]
NB = ' '
# ---- Ukrainian: decimal comma, space groups, day.month.year
w.select_paths([T + '/big.bin', T + '/mid.bin']); pump(0.2); uk = shown_texts()
check('uk_UA: size column with space groups', cell('big.bin', 3) == '1' + NB + '184' + NB + '571 KB' and cell('small.txt', 3) == '2 KB', cell('big.bin', 3))
check('uk_UA: decimal comma in sizes', core.fmt_size(1213000000000) == '1,10 TB' and core.fmt_size(1610612736) == '1,50 GB' and core.fmt_num(29.97, max_decimals=3) == '29,97')
check('uk_UA: date column day.month.year, 24 hours', cell('big.bin', 1) == '14.07.2017 ' + time.strftime('%H:%M', time.localtime(1500000000)), cell('big.bin', 1))
check('uk_UA: status bar size of the selection', any('1,14 GB' in s for s in uk), [s for s in uk if 'GB' in s or 'selected' in s])
check('uk_UA: nothing shows a decimal point or a comma group', not any(re.search(r'\d\.\d+ (KB|MB|GB|TB)|\d,\d{3}\b', s) for s in uk), [s for s in uk if re.search(r'\d\.\d+ (KB|MB|GB|TB)|\d,\d{3}\b', s)])
w.sort_by(col=3, desc=True); pump(0.3); by_size_uk = order(); w.sort_by(col=1, desc=False); pump(0.2); by_date_uk = order(); w.sort_by(col=3, desc=True); pump(0.3)
# ---- the Region page switches to English (United States) while the window is open
changed = []; m.dataChanged.connect(lambda *a: changed.append(1))
region('en_US', 'en_US'); pump(3, lambda: bool(changed)); pump(0.4); us = shown_texts()
check('change: the open window redraws its cells', bool(changed))
check('en_US: size column with comma groups', cell('big.bin', 3) == '1,184,571 KB' and cell('small.txt', 3) == '2 KB', cell('big.bin', 3))
check('en_US: decimal point in sizes', core.fmt_size(1213000000000) == '1.10 TB' and core.fmt_size(1610612736) == '1.50 GB' and core.fmt_num(29.97, max_decimals=3) == '29.97' and core.fmt_num(12345) == '12,345' and core.fmt_bytes(1234567) == '1,234,567 bytes')
check('en_US: date column month/day/year, AM/PM', re.fullmatch(r'07/1[34]/2017 \d{1,2}:\d\d [AP]M', cell('big.bin', 1) or '') is not None, cell('big.bin', 1))
check('en_US: status bar follows without a click', any('1.14 GB' in s for s in us), [s for s in us if 'GB' in s or 'selected' in s])
check('en_US: no decimal comma and no space group anywhere', not any(re.search(r'\d,\d{1,2}(?!\d)|\d[ ' + NB + r']\d{3}\b', s) for s in us), [s for s in us if re.search(r'\d,\d{1,2}(?!\d)|\d[ ' + NB + r']\d{3}\b', s)])
check('archive entries follow too (compressed size, ratio)', EF.ArcEntry('/x.zip', '', 'f.bin', False, 5000000, 1234567, 0).col4 == '1,206 KB  (75%)', EF.ArcEntry('/x.zip', '', 'f.bin', False, 5000000, 1234567, 0).col4)
check('sorting does not depend on the shown text', order() == by_size_uk == ['big.bin', 'mid.bin', 'small.txt', 'sub'] or order() == by_size_uk, (order(), by_size_uk))
w.sort_by(col=1, desc=False); pump(0.2); check('date sorting the same in both formats', order() == by_date_uk)
# ---- numbers one way, dates the other (today's real setting: numbers en_US, dates system)
region('en_US', 'uk_UA'); pump(3, lambda: cell('big.bin', 1).startswith('14.07')); pump(0.3)
check('numbers en_US with dates uk_UA', cell('big.bin', 3) == '1,184,571 KB' and cell('big.bin', 1).startswith('14.07.2017 '), (cell('big.bin', 3), cell('big.bin', 1)))
region('system', 'system'); pump(1.5); check('"system" and a missing file do not break anything', cell('small.txt', 3) == '2 KB')
os.unlink(REGION); pump(1.0); check('file removed: still formats', cell('small.txt', 3) == '2 KB' and core.fmt_size(1024) != '')
check('the process locale was not changed', locale.setlocale(locale.LC_ALL) == LC, (LC, locale.setlocale(locale.LC_ALL)))
check('the real region file was not touched', not os.path.exists(H + '/.config/win10shell/region.json') and not os.path.exists(H + '/.config/nfua/shell/region.json'))
for x in list(X.WINDOWS): x.close()
pump(0.4)
print('%d checks, errors %d -> %s' % (count, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
shutil.rmtree(SB, ignore_errors=True); os._exit(0 if ok and not errs else 1)
