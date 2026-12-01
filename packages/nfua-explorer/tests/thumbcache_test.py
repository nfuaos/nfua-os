"""Preview pictures in memory are bounded per view (2026-11-26, after the resident Explorer peaked
at 15.8 GB): FileModel keeps the most recently shown previews up to THUMB_BUDGET bytes (the
"no preview" marks up to THUMB_MAX_ENTRIES), across every folder it shows; an evicted picture is
asked for again when shown.  Before, a view kept up to 3000 pictures of every folder it had
shown (~0.4 MB each, 1 MB for a folder face).  Throwaway HOME, offscreen, no window.
    python3 tests/thumbcache_test.py        (exit 1 on failure; V=1 prints every check)"""
import os, sys, time, tempfile, shutil, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix='nfx-thumbcache-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'):
    os.makedirs(H + '/' + d)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-thumbcache')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
open(SB + '/cfg.json', 'w').write('{}')
import core, widgets as W
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage, QColor
from PyQt6.QtCore import Qt
app = QApplication([])
core.init_async(); cfg = core.load_config()
W.THUMB_DIR = SB + '/thumbs'
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else repr(x)[:400], flush=True)


def pump(cond, t=60):
    e = time.time() + t
    while time.time() < e and not cond():
        app.processEvents(); time.sleep(0.005)


T = SB + '/pics'
img = QImage(1200, 900, QImage.Format.Format_RGB32)
for f in range(3):
    os.makedirs('%s/f%d' % (T, f))
    for i in range(10):
        img.fill(QColor(40 * f, 20 * i, 90)); img.save('%s/f%d/p%02d.png' % (T, f, i))
os.makedirs(T + '/broken')
for i in range(10):
    open('%s/broken/b%02d.png' % (T, i), 'w').write('not a picture')

check('the per-view budget is a few hundred MB at most', 0 < W.THUMB_BUDGET <= 256 * 1024 * 1024, W.THUMB_BUDGET)
one = 320 * 320 * 4                     # a 1200 x 900 picture's preview: 320 px square, 32-bit
W.THUMB_BUDGET = 12 * one               # room for 12 of the 30 pictures below
m = W.FileModel(cfg); m.thumbs = True


def show(folder):
    m.set_entries(core.list_dir(folder))
    for r in range(m.rowCount()):
        m.data(m.index(r, 0), Qt.ItemDataRole.DecorationRole)
    pump(lambda: not m._pending)


def kept():
    return [k for k, v in m._thumbs.items() if v]


show(T + '/f0')
check('one folder: every preview is made and kept', len(kept()) == 10 and m._thumb_bytes == 10 * one, (len(kept()), m._thumb_bytes))
show(T + '/f1')
show(T + '/f2')
k = kept()
check('three folders: the pictures in memory stay within the budget', m._thumb_bytes <= W.THUMB_BUDGET and len(k) == 12,
      (len(k), m._thumb_bytes, W.THUMB_BUDGET))
check('... the folder shown now keeps all its previews', all(os.path.dirname(p) == T + '/f2' for p, _t in k[-10:]),
      [os.path.basename(os.path.dirname(p)) for p, _t in k])
check('... the oldest folder\'s are the ones dropped', not [p for p, _t in k if os.path.dirname(p) == T + '/f0'], k)
check('... the byte count matches what is kept', m._thumb_bytes == sum(m._thumb_px.values()) == len(k) * one
      and set(m._thumb_px) <= set(m._thumbs), (m._thumb_bytes, len(k)))
show(T + '/f0')
check('back in a dropped folder: its previews are made again and kept',
      all(isinstance(m._thumbs.get((e.path, e.mtime)), W.QIcon) for e in m.raw) and m._thumb_bytes <= W.THUMB_BUDGET,
      (len(kept()), m._thumb_bytes))
# a preview shown again counts as recent: it survives a newer folder
e0 = m.raw[0]
m.data(m.index(m.row_of(e0.path), 0), Qt.ItemDataRole.DecorationRole)
W.THUMB_MAX_ENTRIES = 15
show(T + '/broken')
check('"no preview" marks are bounded too (THUMB_MAX_ENTRIES)', len(m._thumbs) <= 15, len(m._thumbs))
check('... a preview shown again just before is still kept (least recently SHOWN go first)',
      isinstance(m._thumbs.get((e0.path, e0.mtime)), W.QIcon), list(m._thumbs)[:3])
check('... and never cost picture bytes', m._thumb_bytes == sum(m._thumb_px.values()) and m._thumb_bytes <= W.THUMB_BUDGET,
      m._thumb_bytes)
m.icons_changed()
check('a new folder icon set empties it all', not m._thumbs and not m._thumb_px and m._thumb_bytes == 0)

# ---------------------------------------------------------------- M-67: malformed / bomb image corpus
import struct, zlib
HDIR = T + '/hostile'
os.makedirs(HDIR)

def _png_header(w, h):
    ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(b'\x00' * 16)) + chunk(b'IEND', b'')

open(HDIR + '/huge_dim.png', 'wb').write(_png_header(100000, 100000))
open(HDIR + '/huge_px.png', 'wb').write(_png_header(15000, 15000))  # 225M px > THUMB_MAX_PIXELS
open(HDIR + '/huge.svg', 'w').write('<svg xmlns="http://www.w3.org/2000/svg" width="100000" height="100000"><rect width="100%" height="100%"/></svg>')
open(HDIR + '/corrupt.png', 'wb').write(b'\x89PNG\r\n\x1a\ngarbage-not-valid')
open(HDIR + '/corrupt.jpg', 'wb').write(b'\xff\xd8\xff\xe0garbage-not-jpeg')
with open(HDIR + '/oversize.png', 'wb') as f:
    f.truncate(W.THUMB_MAX_BYTES + 1)
with open(HDIR + '/oversize.svg', 'wb') as f:
    f.truncate(W.THUMB_MAX_SVG_BYTES + 1)

check('huge-dimension PNG header rejected cleanly', W._load_thumb(HDIR + '/huge_dim.png') is None)
check('huge-pixel PNG header rejected cleanly', W._load_thumb(HDIR + '/huge_px.png') is None)
check('huge-dimension SVG rejected cleanly', W._load_thumb(HDIR + '/huge.svg') is None)
check('corrupt PNG rejected cleanly', W._load_thumb(HDIR + '/corrupt.png') is None)
check('corrupt JPG rejected cleanly', W._load_thumb(HDIR + '/corrupt.jpg') is None)
check('oversized PNG source rejected cleanly', W._load_thumb(HDIR + '/oversize.png') is None)
check('oversized SVG source rejected cleanly', W._load_thumb(HDIR + '/oversize.svg') is None)

show(HDIR)
check('model lists hostile corpus and marks all as no-preview without crash or OOM',
      len(m.raw) == 7 and all(m._thumbs.get((e.path, e.mtime)) is False for e in m.raw),
      [(e.name, m._thumbs.get((e.path, e.mtime))) for e in m.raw])

# ---------------------------------------------------------------- Wave 4A Item 5: THUMB_DIR 0700, cache 0600, ffmpeg/ffprobe protocol_whitelist
import stat as _stat, shutil as _shutil, subprocess as _sp
_tdir_w4 = SB + '/thumbs_w4'
os.makedirs(_tdir_w4, mode=0o755, exist_ok=True)
os.chmod(_tdir_w4, 0o755)
W.THUMB_DIR = _tdir_w4
_empty_sub = T + '/empty_w4'
os.makedirs(_empty_sub, exist_ok=True)
W._load_folder_thumb(_empty_sub)
_none_files = [f for f in os.listdir(_tdir_w4) if f.endswith('.none')]
check('Wave4A: THUMB_DIR enforced 0700 and .none marker 0600',
      _stat.S_IMODE(os.stat(_tdir_w4).st_mode) == 0o700
      and len(_none_files) == 1
      and _stat.S_IMODE(os.stat(os.path.join(_tdir_w4, _none_files[0])).st_mode) == 0o600,
      (oct(_stat.S_IMODE(os.stat(_tdir_w4).st_mode)), _none_files))

_big_png = T + '/big_w4.png'
_noise_img = QImage(900, 900, QImage.Format.Format_RGB32)
for _y in range(900):
    _noise_img.setPixel(_y % 900, _y, 0xFF000000 | ((_y * 2654435761) & 0xFFFFFF))
# Pad a valid PNG comment/tEXt or use raw uncompressed-like size > 512KB so save=True
_noise_img.save(_big_png, 'PNG')
if os.path.getsize(_big_png) <= 512 * 1024:
    # Fill with pseudo-random pixels so PNG exceeds 512 KB
    import random as _rnd
    _rng = _rnd.Random(42)
    _raw = bytes(_rng.getrandbits(8) for _ in range(900 * 900 * 4))
    _noise_img = QImage(_raw, 900, 900, QImage.Format.Format_ARGB32)
    _noise_img.save(_big_png, 'PNG')
_res_big = W._load_thumb(_big_png)
_png_files = [f for f in os.listdir(_tdir_w4) if f.endswith('.png')]
check('Wave4A: cached thumbnail PNG written with 0600',
      _res_big is not None and len(_png_files) == 1
      and _stat.S_IMODE(os.stat(os.path.join(_tdir_w4, _png_files[0])).st_mode) == 0o600,
      (len(_png_files), os.path.getsize(_big_png)))

_calls = []
_orig_popen = W.subprocess.Popen
def _fake_popen(cmd, **kw):
    _calls.append((list(cmd), kw))
    raise OSError('stop after recording args')

W.subprocess.Popen = _fake_popen
_dummy_mp4 = T + '/clip_w4.mp4'
open(_dummy_mp4, 'wb').write(b'0' * 16)
_orig_ffmpeg, _orig_ffprobe = W.FFMPEG, W.FFPROBE
W.FFMPEG = '/usr/bin/ffmpeg'
W.FFPROBE = '/usr/bin/ffprobe'
try:
    W._load_thumb(_dummy_mp4)
finally:
    W.subprocess.Popen = _orig_popen
    W.FFMPEG, W.FFPROBE = _orig_ffmpeg, _orig_ffprobe

_ffp_call = next((c for c in _calls if c[0][0] == '/usr/bin/ffprobe'), None)
_ffm_call = next((c for c in _calls if c[0][0] == '/usr/bin/ffmpeg'), None)
check('Wave4A: ffprobe uses -protocol_whitelist file, file: URI, and stdin=DEVNULL',
      _ffp_call is not None
      and '-protocol_whitelist' in _ffp_call[0]
      and _ffp_call[0][_ffp_call[0].index('-protocol_whitelist') + 1] == 'file'
      and ('file:' + os.path.abspath(_dummy_mp4)) in _ffp_call[0]
      and _ffp_call[1].get('stdin') == _sp.DEVNULL,
      _ffp_call)
check('Wave4A: ffmpeg uses -protocol_whitelist file before -i, file: URI, and stdin=DEVNULL',
      _ffm_call is not None
      and '-protocol_whitelist' in _ffm_call[0]
      and _ffm_call[0][_ffm_call[0].index('-protocol_whitelist') + 1] == 'file'
      and _ffm_call[0].index('-protocol_whitelist') < _ffm_call[0].index('-i')
      and _ffm_call[0][_ffm_call[0].index('-i') + 1] == ('file:' + os.path.abspath(_dummy_mp4))
      and _ffm_call[1].get('stdin') == _sp.DEVNULL,
      _ffm_call)

shutil.rmtree(SB, ignore_errors=True)
print('%d checks, errors %d -> %s' % (count, len(failed), 'ALL OK' if ok else 'FAILED: ' + '; '.join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
