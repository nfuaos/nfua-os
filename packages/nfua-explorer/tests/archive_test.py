"""Native zip support: engine (no window) and the Explorer around it.  Offscreen, throwaway
HOME, every job fenced to it.   python3 tests/archive_test.py   (V=1 prints every check)"""
import os, sys, time, json, tempfile, shutil, traceback, subprocess, zipfile, stat, struct
SB = tempfile.mkdtemp(prefix='w10arc-', dir=os.path.expanduser('~/.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'): os.makedirs(H + '/' + d)
T = os.path.realpath(H + '/files'); os.makedirs(T)
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)      # offscreen forced, no DISPLAY, no session bus
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', QT_SCALE_FACTOR='2', NFUA_EXPLORER_CONFIG=SB + '/cfg.json',
                  NFUA_EXPLORER_SERVER=SB + '/server.sock', NFUA_EXPLORER_FENCE=T)
for k in ('DISPLAY', 'QT_SCREEN_SCALE_FACTORS', 'SESSION_MANAGER'): os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import archive as AR, atexit
atexit.register(lambda: shutil.rmtree(SB, ignore_errors=True))
ok = True; count = 0
def check(n, c, x=''):
    global ok, count; ok &= bool(c); count += 1
    if not c or os.environ.get('V'): print('PASS' if c else 'FAIL', n, x, flush=True)
def tree(root):
    """{relative path: content | 'DIR' | 'LINK ->target'} of everything below root."""
    out = {}
    for dp, dn, fn in os.walk(root):
        for n in dn + fn:
            p = os.path.join(dp, n); r = os.path.relpath(p, root)
            out[r] = 'LINK ->' + os.readlink(p) if os.path.islink(p) else 'DIR' if os.path.isdir(p) else open(p, 'rb').read() if os.path.isfile(p) else 'SPECIAL'
    return out
def parts_left(root): return [r for r in tree(root) if r.endswith(AR.PART)]
class Stop(BaseException): pass
class Job:
    """Stands in for core.FileJob: the four things the engine uses."""
    def __init__(self, answer='replace', stop_after=None):
        self.total = self.done = self.items_total = self.items_done = 0
        self.errors, self.asked, self.cancelled, self.measured = [], [], False, False
        self.answer, self.stop_after, self.checks = answer, stop_after, 0
    def _check(self):
        self.checks += 1
        if self.stop_after is not None and self.checks > self.stop_after:
            self.cancelled = True; raise Stop()
    def _tick(self, name, force=False): pass
    def _ask(self, src, dst):
        self.asked.append((src, dst, AR.VIRTUAL.get(src))); return self.answer(src, dst) if callable(self.answer) else self.answer

# ================================================================ engine: round trip
S = T + '/src'; os.makedirs(S + '/tree/sub dir/deep'); os.makedirs(S + '/tree/empty folder'); os.makedirs(S + '/tree/Тека з файлами')
LONGN = 'a very long file name ' + 'x' * 180 + '.txt'
files = {'tree/plain.txt': b'hello', 'tree/with space.txt': b'spaces ' * 100, 'tree/zero.bin': b'',
         'tree/sub dir/deep/data.bin': os.urandom(300000), 'tree/Тека з файлами/Привіт світ їжак.txt': 'вміст'.encode(),
         'tree/' + LONGN: b'long', 'tree/packed.jpg': os.urandom(5000), 'tree/text big.log': b'line of text\n' * 200000}
for r, data in files.items(): open(S + '/' + r, 'wb').write(data)
os.utime(S + '/tree/plain.txt', (1500000000, 1500000000)); os.utime(S + '/tree/empty folder', (1400000000, 1400000000))
os.symlink('plain.txt', S + '/tree/link inside'); os.symlink('/etc/hostname', S + '/tree/link outside')
os.symlink(S + '/tree/sub dir', S + '/tree/dir link'); os.mkfifo(S + '/tree/a fifo')
open(S + '/single.txt', 'w').write('single')
j = Job(); out = AR.create_zip(j, [S + '/tree', S + '/single.txt'], T + '/out.zip')
check('create: archive written under its name', out == T + '/out.zip' and os.path.isfile(out) and not parts_left(T))
check('create: the fifo is reported, nothing else', len(j.errors) == 1 and 'a fifo' in j.errors[0], j.errors)
with zipfile.ZipFile(out) as z:
    names = z.namelist(); infos = {i.filename: i for i in z.infolist()}
    check('create: names are UTF-8 with the flag', 'tree/Тека з файлами/Привіт світ їжак.txt' in names and infos['tree/Тека з файлами/Привіт світ їжак.txt'].flag_bits & 0x800)
    check('create: empty folder kept', 'tree/empty folder/' in names)
    check('create: links stored as links, not followed', stat.S_ISLNK(infos['tree/link outside'].external_attr >> 16) and z.read('tree/link outside') == b'/etc/hostname'
          and stat.S_ISLNK(infos['tree/dir link'].external_attr >> 16) and not any(n.startswith('tree/dir link/') for n in names))
    check('create: packed types stored, text deflated', infos['tree/packed.jpg'].compress_type == zipfile.ZIP_STORED and infos['tree/text big.log'].compress_type == zipfile.ZIP_DEFLATED
          and infos['tree/text big.log'].compress_size < 100000)
    check('create: modification time kept', infos['tree/plain.txt'].date_time == time.localtime(1500000000)[:6])
    check('create: readable by any zip tool (testzip)', z.testzip() is None)
check('create: byte and item counters', j.done == sum(len(v) for v in files.values()) + len('single') and j.items_done == len(files) + 1 + 3, (j.done, j.items_done))
if shutil.which('unzip'):
    r = subprocess.run(['unzip', '-tq', out], capture_output=True, text=True); check('create: Info-ZIP unzip accepts it', r.returncode == 0, r.stdout[-200:])
j = Job(); D = T + '/x1'; AR.extract_zip(j, out, D); got = tree(D)
check('extract: every file back, same bytes', all(got.get(r) == data for r, data in files.items()) and got.get('single.txt') == b'single', [r for r in files if got.get(r) != files[r]])
check('extract: empty folder back', got.get('tree/empty folder') == 'DIR' and os.listdir(D + '/tree/empty folder') == [])
check('extract: times back (file and folder)', os.stat(D + '/tree/plain.txt').st_mtime == 1500000000 and abs(os.stat(D + '/tree/empty folder').st_mtime - 1400000000) < 2)
check('extract: link inside made, link outside and absolute dir link refused', got.get('tree/link inside') == 'LINK ->plain.txt' and 'tree/link outside' not in got and 'tree/dir link' not in got
      and sum('link pointing outside' in e for e in j.errors) == 2, j.errors)
check('extract: counters and no temp files', j.done == j.total and not parts_left(D), (j.done, j.total))
# second source with the same name, and the archive lying inside what is zipped
os.makedirs(T + '/other'); open(T + '/other/single.txt', 'w').write('2')
j = Job(); o2 = AR.create_zip(j, [S + '/single.txt', T + '/other/single.txt'], T + '/dup.zip')
check('create: second item with the same name left out and reported', zipfile.ZipFile(o2).namelist() == ['single.txt'] and len(j.errors) == 1, j.errors)
j = Job(); o3 = AR.create_zip(j, [S], S + '/self.zip')
check('create: an archive inside its own source does not swallow itself', 'src/self.zip' not in zipfile.ZipFile(o3).namelist() and not any(AR.PART in n for n in zipfile.ZipFile(o3).namelist()))
os.unlink(o3)
open(T + '/taken.zip', 'w').write('x'); j = Job(); o4 = AR.create_zip(j, [S + '/single.txt'], T + '/taken.zip')
check('create: never overwrites a file that appeared meanwhile', o4 == T + '/taken (2).zip' and open(T + '/taken.zip').read() == 'x')
check('naming: one file loses its extension', AR.zip_name_for([S + '/single.txt']) == S + '/single.zip')
check('naming: a folder keeps its name', AR.zip_name_for([S + '/tree']) == S + '/tree.zip')
check('naming: several take the clicked one', AR.zip_name_for([S + '/tree', S + '/single.txt'], S + '/single.txt') == S + '/single.zip')
open(S + '/single.zip', 'w').write('x'); check('naming: (2) on a clash', AR.zip_name_for([S + '/single.txt']) == S + '/single (2).zip'); os.unlink(S + '/single.zip')

# ================================================================ engine: cancel
j = Job(stop_after=6)
try: AR.create_zip(j, [S + '/tree'], T + '/cancelled.zip'); stopped = False
except Stop: stopped = True
check('cancel while compressing: no archive, no temp file', stopped and not os.path.exists(T + '/cancelled.zip') and not parts_left(T), os.listdir(T))
j = Job(stop_after=9); D = T + '/x-cancel'
try: AR.extract_zip(j, out, D); stopped = False
except Stop: stopped = True
check('cancel while extracting: stops, leaves no temp file', stopped and not parts_left(D) and 0 < len(tree(D)) < len(got), len(tree(D)))
check('cancel while extracting: every file written is complete', all(v == files[r] for r, v in tree(D).items() if r in files))

# ================================================================ engine: conflicts
D = T + '/x-conf'; os.makedirs(D + '/tree'); open(D + '/tree/plain.txt', 'w').write('OLD'); open(D + '/tree/with space.txt', 'w').write('OLD2')
j = Job('skip'); AR.extract_zip(j, out, D)
check('conflict skip: asked for both, old files kept', len(j.asked) == 2 and open(D + '/tree/plain.txt').read() == 'OLD' and open(D + '/tree/with space.txt').read() == 'OLD2', j.asked)
check('conflict: the question knows size and date of the entry', j.asked[0][0] == out + '/tree/plain.txt' and j.asked[0][2] == (5, 1500000000.0), j.asked[0])
j = Job('keep'); AR.extract_zip(j, out, D)
check('conflict keep both: numbered copy next to the old file', open(D + '/tree/plain.txt').read() == 'OLD' and open(D + '/tree/plain (2).txt').read() == 'hello')
j = Job(lambda s, d: 'replace' if d.endswith('plain.txt') else 'skip'); AR.extract_zip(j, out, D)
check('conflict replace: only the confirmed file replaced', open(D + '/tree/plain.txt').read() == 'hello' and open(D + '/tree/with space.txt').read() == 'OLD2')
check('never overwrites without asking', len(j.asked) >= len(files))
os.makedirs(T + '/x-way/single.txt'); j = Job(); AR.extract_zip(j, T + '/dup.zip', T + '/x-way')
check('a folder in the way is an error, not replaced', os.path.isdir(T + '/x-way/single.txt') and any('in the way' in e for e in j.errors) and not j.asked, j.errors)

# ================================================================ engine: name encodings
def legacy_zip(path, raw_names, flag_utf8=False, extra_for=None):
    """A zip whose names are these raw bytes (zipfile itself only writes ASCII or flagged UTF-8)."""
    with zipfile.ZipFile(path, 'w') as z:
        for i, raw in enumerate(raw_names):
            zi = zipfile.ZipInfo(('%04d' % i) + 'p' * (len(raw) - 4))
            if extra_for and i in extra_for:
                import zlib
                u = extra_for[i].encode('utf-8'); zi.extra = struct.pack('<HHBI', 0x7075, 5 + len(u), 1, zlib.crc32(raw) & 0xFFFFFFFF) + u
            z.writestr(zi, b'x')
    blob = open(path, 'rb').read()
    for i, raw in enumerate(raw_names):
        ph = (('%04d' % i) + 'p' * (len(raw) - 4)).encode(); assert blob.count(ph) == 2; blob = blob.replace(ph, raw)
    open(path, 'wb').write(blob)
def names_of(path):
    with zipfile.ZipFile(path) as z: return AR.zip_names(z.infolist())
cases = [('cp866 (Russian, DOS page)', ['Привет мир.txt', 'Документы/Отчёт за год.doc'], 'cp866'),
         ('cp1125 (Ukrainian DOS page)', ['Привіт їжак.txt', 'Звіт/Підсумки року.doc'], 'cp1125'),
         ('cp1251 (Windows page)', ['Документы/Отчёт за год.doc', 'Привіт їжак.txt'], 'cp1251'),
         ('cp1251 lower case only', ['файл.txt', 'это текст.txt'], 'cp1251'),
         ('cp437 (western DOS page)', ['résumé über.txt', 'año/niño.txt'], 'cp437'),
         ('UTF-8 without the flag (Linux, macOS)', ['Привіт їжак.txt', 'résumé.txt', '日本語.txt'], 'utf-8')]
for label, names, enc in cases:
    legacy_zip(T + '/enc.zip', [n.encode(enc) for n in names]); check('names: ' + label, names_of(T + '/enc.zip') == names, names_of(T + '/enc.zip'))
legacy_zip(T + '/enc.zip', [b'plain ascii.txt', b'dir/file.txt']); check('names: plain ASCII untouched', names_of(T + '/enc.zip') == ['plain ascii.txt', 'dir/file.txt'])
legacy_zip(T + '/enc.zip', ['Привіт.txt'.encode('cp1125'), b'abcd.txt'], extra_for={0: 'Привіт (точна назва).txt'})
check('names: Unicode Path extra field wins', names_of(T + '/enc.zip') == ['Привіт (точна назва).txt', 'abcd.txt'], names_of(T + '/enc.zip'))
j = Job(); legacy_zip(T + '/enc.zip', [n.encode('cp866') for n in cases[0][1]]); AR.extract_zip(j, T + '/enc.zip', T + '/x-enc')
check('names: extracted under the right names', sorted(tree(T + '/x-enc')) == ['Документы', 'Документы/Отчёт за год.doc', 'Привет мир.txt'], sorted(tree(T + '/x-enc')))

# ================================================================ engine: hostile archives
OUTSIDE = SB + '/outside'; os.makedirs(OUTSIDE); open(OUTSIDE + '/victim.txt', 'w').write('VICTIM')
def snapshot(): return (tree(OUTSIDE), sorted(os.listdir(SB)), sorted(os.listdir(T)))
def evil(path, items):
    """items: (name, data, unix mode or None)."""
    with zipfile.ZipFile(path, 'w') as z:
        for name, data, mode in items:
            zi = zipfile.ZipInfo(name)
            if mode is not None: zi.create_system = 3; zi.external_attr = mode << 16
            z.writestr(zi, data)
def run_evil(items, dest_setup=None):
    p = T + '/evil.zip'; evil(p, items); D = tempfile.mkdtemp(prefix='x-evil-', dir=T)
    if dest_setup: dest_setup(D)
    before = snapshot(); j = Job(); AR.extract_zip(j, p, D); after = snapshot()
    return D, j, (before[0] == after[0] and before[1] == after[1] and [x for x in after[2] if x not in before[2]] == [])
D, j, clean = run_evil([('../escaped.txt', 'E', None), ('ok.txt', 'fine', None)])
check('evil: ../ refused, the rest extracted', clean and tree(D) == {'ok.txt': b'fine'} and len(j.errors) == 1, (tree(D), j.errors))
D, j, clean = run_evil([('a/b/../../../escaped.txt', 'E', None), ('..\\..\\escaped-backslash.txt', 'E', None), ('/tmp/w10arc-abs.txt', 'E', None),
                        ('C:\\Windows\\evil.txt', 'E', None), ('C:/evil.txt', 'E', None), ('//server/share/x.txt', 'E', None)])
check('evil: nested .., backslashes, absolute paths, drive letters all refused', clean and tree(D) == {} and len(j.errors) == 6 and not os.path.exists('/tmp/w10arc-abs.txt'), (tree(D), j.errors))
D, j, clean = run_evil([('lnk', OUTSIDE, stat.S_IFLNK | 0o777), ('lnk/planted.txt', 'P', None)])
check('evil: link to an outside folder, then a file through it', clean and tree(D) == {'lnk': 'DIR', 'lnk/planted.txt': b'P'} and not os.path.exists(OUTSIDE + '/planted.txt') and len(j.errors) == 1, (tree(D), j.errors))
D, j, clean = run_evil([('up', '../..', stat.S_IFLNK | 0o777), ('up/planted.txt', 'P', None), ('sub/back', '../../../' + 'outside', stat.S_IFLNK | 0o777)])
check('evil: relative links climbing out', clean and tree(D) == {'sub': 'DIR', 'up': 'DIR', 'up/planted.txt': b'P'} and len(j.errors) == 2, (tree(D), j.errors))
D, j, clean = run_evil([('d/inner', '..', stat.S_IFLNK | 0o777), ('d/inner/x.txt', 'stays inside', None)])
check('evil: a link that stays inside is allowed and writes stay inside', clean and tree(D).get('x.txt') == b'stays inside', tree(D))
D, j, clean = run_evil([('d/inner', '..', stat.S_IFLNK | 0o777), ('d/inner/esc', '../outside', stat.S_IFLNK | 0o777), ('d/inner/esc/p.txt', 'P', None)])
check('evil: chained symlink escaping via earlier symlink refused', clean and not os.path.islink(D + '/esc') and not os.path.exists(OUTSIDE + '/p.txt') and len(j.errors) >= 1, (tree(D), j.errors))
D, j, clean = run_evil([('fwd', 'sub/c/b/..', stat.S_IFLNK | 0o777), ('sub/c/b', '../..', stat.S_IFLNK | 0o777)])
check('evil: forward-referenced chained symlink escaping root is unlinked', clean and not os.path.islink(D + '/fwd') and os.path.islink(D + '/sub/c/b') and len(j.errors) >= 1, (tree(D), j.errors))
D, j, clean = run_evil([('trap/planted.txt', 'P', None), ('fine.txt', 'ok', None)], lambda D: os.symlink(OUTSIDE, D + '/trap'))
check('evil: a link already lying in the destination is not followed', clean and not os.path.exists(OUTSIDE + '/planted.txt') and tree(D).get('fine.txt') == b'ok' and len(j.errors) == 1, j.errors)
D, j, clean = run_evil([('victim.txt', 'NEW', None)], lambda D: os.symlink(OUTSIDE + '/victim.txt', D + '/victim.txt'))
check('evil: replacing a link replaces the link, not what it points to', clean and open(OUTSIDE + '/victim.txt').read() == 'VICTIM' and tree(D) == {'victim.txt': b'NEW'} and len(j.asked) == 1, tree(D))
D, j, clean = run_evil([('x.txt', 'DATA', None)], lambda D: os.symlink(OUTSIDE + '/victim.txt', D + '/.x.txt' + AR.PART))
check('evil: a link planted under the temporary name is not written through', clean and open(OUTSIDE + '/victim.txt').read() == 'VICTIM' and tree(D) == {'x.txt': b'DATA'}, tree(D))
D, j, clean = run_evil([('dev', '', stat.S_IFCHR | 0o666), ('pipe', '', stat.S_IFIFO | 0o666), ('sock', '', stat.S_IFSOCK | 0o666), ('blk', '', stat.S_IFBLK | 0o660)])
check('evil: device files, fifo, socket never made', clean and tree(D) == {} and len(j.errors) == 4, (tree(D), j.errors))
D, j, clean = run_evil([('suid', 'x', stat.S_IFREG | 0o6755), ('noperm', 'y', stat.S_IFREG | 0o000)])
m1 = stat.S_IMODE(os.stat(D + '/suid').st_mode); m2 = stat.S_IMODE(os.stat(D + '/noperm').st_mode)
check('evil: no set-uid / set-gid bits, owner can always read', m1 == 0o755 and m2 & 0o600 == 0o600, (oct(m1), oct(m2)))
D, j, clean = run_evil([('x' * 300 + '.txt', 'long', None), ('good.txt', 'g', None)])
check('evil: over-long name refused, no crash', clean and tree(D) == {'good.txt': b'g'} and len(j.errors) == 1, j.errors)
with zipfile.ZipFile(T + '/bomb.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for i in range(3): z.writestr('zeros%d.bin' % i, b'\0' * (100 * 1024 * 1024))
info = AR.inspect(T + '/bomb.zip')
check('bomb: reported before anything is written', info['bomb'] and info['total'] == 300 * 1024 * 1024 and info['packed'] < 1024 * 1024 and info['files'] == 3, (info['bomb'], info['total'], info['packed']))
check('bomb: a normal archive is not flagged', not AR.inspect(out)['bomb'] and AR.inspect(out)['top'] == ['single.txt', 'tree'])
blob = bytearray(open(out, 'rb').read()); k = blob.find(b'line of text'); 
with zipfile.ZipFile(out) as z: off = z.getinfo('tree/sub dir/deep/data.bin').header_offset
blob[off + 200:off + 210] = b'\xff' * 10; open(T + '/corrupt.zip', 'wb').write(bytes(blob))
j = Job(); AR.extract_zip(j, T + '/corrupt.zip', T + '/x-corrupt')
check('corrupt entry: reported, not written, the rest extracted', 'tree/sub dir/deep/data.bin' not in tree(T + '/x-corrupt') and tree(T + '/x-corrupt').get('tree/plain.txt') == b'hello'
      and any('data.bin' in e for e in j.errors) and not parts_left(T + '/x-corrupt'), j.errors)
open(T + '/notazip.zip', 'w').write('this is not a zip')
try: AR.inspect(T + '/notazip.zip'); bad = False
except AR.ArchiveError as ex: bad = 'cannot be opened' in str(ex)
check('not a zip: clear error', bad)
# password (classic zip encryption, made with the zip tool if it is there)
if shutil.which('zip'):
    subprocess.run(['zip', '-q', '-P', 'sekret', T + '/locked.zip', 'single.txt'], cwd=S, check=True)
    info = AR.inspect(T + '/locked.zip'); check('password: seen as encrypted', info['encrypted'] and not info['unsupported'])
    check('password: wrong refused, right accepted', not AR.password_ok(T + '/locked.zip', 'nope') and AR.password_ok(T + '/locked.zip', 'sekret'))
    j = Job(); AR.extract_zip(j, T + '/locked.zip', T + '/x-lock', pwd='sekret'); check('password: extracts with it', tree(T + '/x-lock') == {'single.txt': b'single'}, j.errors)
    j = Job(); AR.extract_zip(j, T + '/locked.zip', T + '/x-lock2'); check('password: without it an error and no file', tree(T + '/x-lock2') == {} and 'password' in ' '.join(j.errors), j.errors)
# zip64: a sparse file over 4 GB (deflates to a few MB)
if os.environ.get('SKIP_BIG') != '1':
    t0 = time.time(); big = T + '/big sparse.dat'
    with open(big, 'wb') as f: f.truncate(4400 * 1024 * 1024); f.seek(4300 * 1024 * 1024); f.write(b'END')
    j = Job(); bz = AR.create_zip(j, [big], T + '/big.zip'); os.unlink(big)
    with zipfile.ZipFile(bz) as z:
        bi = z.getinfo('big sparse.dat'); check('zip64: file over 4 GB stored with its real size', bi.file_size == 4400 * 1024 * 1024 and os.path.getsize(bz) < 50 * 1024 * 1024, (bi.file_size, os.path.getsize(bz)))
        with z.open(bi) as f: f.seek(4300 * 1024 * 1024); tail = f.read(3)
        check('zip64: content readable past 4 GB', tail == b'END', tail)
    check('zip64: flagged as a possible bomb (ratio)', AR.inspect(bz)['bomb'])
    os.unlink(bz); print('note: zip64 part took %.0f s' % (time.time() - t0), flush=True)
# ================================================================ engine: tar family
import tarfile, io
check('kinds', [AR.kind(n) for n in ('a.zip', 'A.ZIP', 'a.tar', 'a.tar.gz', 'a.tgz', 'a.tar.xz', 'a.tar.bz2', 'a.tar.zst', 'a.7z', 'a.rar', 'a.gz', 'a.txt')]
      == ['zip', 'zip', 'tar', 'tar', 'tar', 'tar', 'tar', 'tar', 'tool' if AR.SEVENZIP else None, 'tool' if AR.SEVENZIP else None, None, None])
check('stem of double endings', AR.stem('data.tar.gz') == 'data' and AR.stem('x.y.tar.zst') == 'x.y' and AR.stem('a.b.zip') == 'a.b' and AR.stem('n.tgz') == 'n')
os.unlink(S + '/tree/a fifo')
for ext, mode in (('tar', 'w'), ('tar.gz', 'w:gz'), ('tar.xz', 'w:xz'), ('tar.bz2', 'w:bz2'), ('tar.zst', 'w:zst')):
    p = T + '/round.' + ext
    with tarfile.open(p, mode) as tf: tf.add(S + '/tree', 'tree'); tf.add(S + '/single.txt', 'single.txt')
    info = AR.inspect(p); j = Job(); D = T + '/t-' + ext; AR.extract(j, p, D); got = tree(D)
    check(ext + ': every file back, same bytes, empty folder, times', all(got.get(r) == data for r, data in files.items()) and got.get('single.txt') == b'single' and got.get('tree/empty folder') == 'DIR'
          and os.stat(D + '/tree/plain.txt').st_mtime == 1500000000 and info['kind'] == 'tar' and info['top'] == ['single.txt', 'tree'], [r for r in files if got.get(r) != files[r]])
    check(ext + ': link inside made, links leading out refused, no temp files', got.get('tree/link inside') == 'LINK ->plain.txt' and 'tree/link outside' not in got and 'tree/dir link' not in got
          and sum('link pointing outside' in e for e in j.errors) == 2 and not parts_left(D) and j.done == j.total, j.errors)
j = Job(); AR.extract(j, T + '/round.tar.xz', T + '/t-members', members=['tree/sub dir', 'single.txt'], strip='')
check('tar: only the wanted entries', sorted(tree(T + '/t-members')) == ['single.txt', 'tree', 'tree/sub dir', 'tree/sub dir/deep', 'tree/sub dir/deep/data.bin'], sorted(tree(T + '/t-members')))
j = Job(stop_after=8)
try: AR.extract(j, T + '/round.tar.gz', T + '/t-cancel'); stopped = False
except Stop: stopped = True
check('tar: cancel leaves no temp file', stopped and not parts_left(T + '/t-cancel'))
def evil_tar(items):
    p = T + '/evil.tar'
    with tarfile.open(p, 'w') as tf:
        for name, kind, extra in items:
            ti = tarfile.TarInfo(name); ti.type = kind; ti.mode = 0o644
            if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE): ti.linkname = extra; tf.addfile(ti)
            elif kind == tarfile.REGTYPE:
                data = extra if isinstance(extra, bytes) else extra[0]; ti.size = len(data)
                if not isinstance(extra, bytes): ti.mode = extra[1]
                tf.addfile(ti, io.BytesIO(data))
            else: tf.addfile(ti)
    D = tempfile.mkdtemp(prefix='x-eviltar-', dir=T); before = snapshot(); j = Job(); AR.extract(j, p, D); after = snapshot()
    return D, j, (before[0] == after[0] and before[1] == after[1] and [x for x in after[2] if x not in before[2]] == [])
D, j, clean = evil_tar([('../escaped.txt', tarfile.REGTYPE, b'E'), ('/tmp/w10arc-abs-tar.txt', tarfile.REGTYPE, b'E'), ('a/../../x.txt', tarfile.REGTYPE, b'E'), ('ok.txt', tarfile.REGTYPE, b'fine')])
check('evil tar: .., absolute path refused, the rest extracted', clean and tree(D) == {'ok.txt': b'fine'} and len(j.errors) == 3 and not os.path.exists('/tmp/w10arc-abs-tar.txt'), (tree(D), j.errors))
D, j, clean = evil_tar([('lnk', tarfile.SYMTYPE, OUTSIDE), ('lnk/planted.txt', tarfile.REGTYPE, b'P'), ('up', tarfile.SYMTYPE, '../..'), ('up/p2.txt', tarfile.REGTYPE, b'P')])
check('evil tar: links to outside, then files through them', clean and not os.path.exists(OUTSIDE + '/planted.txt') and not os.path.islink(D + '/lnk') and not os.path.islink(D + '/up') and len(j.errors) == 2, (tree(D), j.errors))
D, j, clean = evil_tar([('d/inner', tarfile.SYMTYPE, '..'), ('d/inner/esc', tarfile.SYMTYPE, '../outside'), ('fwd', tarfile.SYMTYPE, 'sub/c/b/..'), ('sub/c/b', tarfile.SYMTYPE, '../..')])
check('evil tar: chained symlinks escaping root refused/unlinked', clean and not os.path.islink(D + '/esc') and not os.path.islink(D + '/fwd') and os.path.islink(D + '/sub/c/b') and len(j.errors) >= 2, (tree(D), j.errors))
D, j, clean = evil_tar([('hard', tarfile.LNKTYPE, OUTSIDE + '/victim.txt'), ('hard2', tarfile.LNKTYPE, '../outside/victim.txt'), ('real.txt', tarfile.REGTYPE, b'R'), ('hard3', tarfile.LNKTYPE, 'real.txt')])
check('evil tar: hard links never reach outside files; one to a file in the archive becomes a copy', clean and 'hard' not in tree(D) and 'hard2' not in tree(D) and tree(D).get('hard3') == b'R'
      and os.stat(D + '/hard3').st_nlink == 1 and open(OUTSIDE + '/victim.txt').read() == 'VICTIM', (tree(D), j.errors))
D, j, clean = evil_tar([('dev', tarfile.CHRTYPE, None), ('blk', tarfile.BLKTYPE, None), ('pipe', tarfile.FIFOTYPE, None), ('suid', tarfile.REGTYPE, (b'x', 0o6755))])
check('evil tar: no devices or fifos, no set-uid bit', clean and sorted(tree(D)) == ['suid'] and stat.S_IMODE(os.stat(D + '/suid').st_mode) == 0o755 and len(j.errors) == 3, (tree(D), j.errors))
D, j, clean = evil_tar([('trap/planted.txt', tarfile.REGTYPE, b'P')]); os.symlink(OUTSIDE, T + '/t-trap-link') if False else None
with tarfile.open(T + '/cyr.tar', 'w', format=tarfile.USTAR_FORMAT, encoding='cp1251') as tf:
    ti = tarfile.TarInfo('Документы/Отчёт.txt'); ti.size = 1; tf.addfile(ti, io.BytesIO(b'x'))
check('tar: old Cyrillic (cp1251) names read right', [e.name for e in AR.inspect(T + '/cyr.tar')['entries']] == ['Документы/Отчёт.txt'], [e.name for e in AR.inspect(T + '/cyr.tar')['entries']])
open(T + '/broken.tar.gz', 'wb').write(b'\x1f\x8b\x08\x00garbage-not-gzip-data')
try: AR.inspect(T + '/broken.tar.gz'); bad = False
except AR.ArchiveError as ex: bad = 'cannot be opened' in str(ex)
check('tar: a broken archive gives a clear error', bad)
with tarfile.open(T + '/bomb.tar.xz', 'w:xz') as tf:
    ti = tarfile.TarInfo('zeros.bin'); ti.size = 300 * 1024 * 1024; tf.addfile(ti, io.BytesIO(bytes(1024 * 1024) * 0) if False else type('Z', (), {'n': ti.size, 'read': lambda self, k=-1: (lambda m: (setattr(self, 'n', self.n - m), bytes(m))[1])(min(k if k > 0 else self.n, self.n))})())
check('tar bomb: reported before anything is written', AR.inspect(T + '/bomb.tar.xz')['bomb'])
# 7z through the installed tool
if AR.SEVENZIP:
    subprocess.run([AR.SEVENZIP, 'a', '-bso0', '-bsp0', T + '/tool.7z', 'tree/plain.txt', 'tree/sub dir', 'tree/Тека з файлами', 'single.txt'], cwd=S, check=True)
    info = AR.inspect(T + '/tool.7z'); nm = sorted(e.name for e in info['entries'])
    check('7z: listed by the installed 7-Zip', info['kind'] == 'tool' and 'tree/Тека з файлами/Привіт світ їжак.txt' in nm and 'single.txt' in nm and info['total'] > 300000 and info['top'] == ['single.txt', 'tree'], nm)
    tr = AR.folders_of(T + '/tool.7z'); check('7z: folder tree for browsing', sorted(r[0] for r in tr['']) == ['single.txt', 'tree'] and sorted(r[0] for r in tr['tree/sub dir/deep']) == ['data.bin'], tr.get(''))
    open(T + '/broken.7z', 'w').write('not a 7z')
    try: AR.inspect(T + '/broken.7z'); bad = False
    except AR.ArchiveError as ex: bad = 'cannot be opened' in str(ex)
    check('7z: a broken archive gives a clear error', bad)
else: print('note: no 7z tool, 7z part skipped')

# ---- M-67: hard resource caps & malformed/bomb corpus
# 1) Direct extraction refuses compression-ratio bomb cleanly without writing
j_bomb = Job()
try:
    AR.extract(j_bomb, T + '/bomb.zip', T + '/x-bomb-direct')
    bomb_refused = False
except AR.ArchiveError as ex:
    bomb_refused = 'decompression bomb' in str(ex)
check('bomb: direct extract refuses decompression bomb without writing',
      bomb_refused and not os.path.exists(T + '/x-bomb-direct'), bomb_refused)

# 2) Path nesting depth cap (MAX_DEPTH)
deep_arc = '/'.join(['d'] * (AR.MAX_DEPTH + 5)) + '/deep.txt'
evil(T + '/deep.zip', [(deep_arc, b'deep', None), ('ok.txt', b'ok', None)])
deep_info = AR.inspect(T + '/deep.zip')
j_deep = Job()
AR.extract(j_deep, T + '/deep.zip', T + '/x-deep')
check('depth cap: over-deep path rejected in inspect and extract, valid entry kept',
      deep_arc in deep_info['rejected'] and tree(T + '/x-deep') == {'ok.txt': b'ok'}
      and any('too deep' in e for e in j_deep.errors), (deep_info['rejected'], j_deep.errors))
check('depth cap: folders_of ignores over-deep entry cleanly',
      sorted(AR.folders_of(T + '/deep.zip')) == [''] and [r[0] for r in AR.folders_of(T + '/deep.zip')['']] == ['ok.txt'])

# 3) Max entry count cap (MAX_ENTRIES)
many_zip = T + '/many.zip'
with zipfile.ZipFile(many_zip, 'w', zipfile.ZIP_STORED) as z:
    for i in range(AR.MAX_ENTRIES + 1):
        z.writestr('f%d' % i, b'')
for fn_name, fn in (('inspect', lambda: AR.inspect(many_zip)), ('extract', lambda: AR.extract(Job(), many_zip, T + '/x-many'))):
    try:
        fn(); got_many = False
    except AR.ArchiveError as ex:
        got_many = 'too many entries' in str(ex)
    check('entry cap (%s): over MAX_ENTRIES rejected cleanly' % fn_name, got_many and not os.path.exists(T + '/x-many'))

# 4) Hard total decompressed bytes cap (MAX_TOTAL_BYTES) via tar header declaring > 16 GiB
huge_tar = T + '/huge_total.tar'
ti_huge = tarfile.TarInfo('huge.bin')
ti_huge.size = AR.MAX_TOTAL_BYTES + 1024 * 1024
with open(huge_tar, 'wb') as f:
    f.write(ti_huge.tobuf(tarfile.PAX_FORMAT))
    f.write(b'\0' * 1024)
for fn_name, fn in (('inspect', lambda: AR.inspect(huge_tar)), ('extract', lambda: AR.extract(Job(), huge_tar, T + '/x-huge'))):
    try:
        fn(); got_huge = False
    except AR.ArchiveError as ex:
        got_huge = 'maximum archive size' in str(ex)
    check('size cap (%s): declared > MAX_TOTAL_BYTES rejected cleanly' % fn_name, got_huge and not os.path.exists(T + '/x-huge'))

# 5) Corrupt compressed tar variants and truncated zip
for cname, data in (('broken.tar.xz', b'\xfd7zXZ\x00garbage'),
                    ('broken.tar.bz2', b'BZh9garbage'),
                    ('broken.tar.zst', b'\x28\xb5\x2f\xfdgarbage'),
                    ('trunc.zip', open(out, 'rb').read()[:120])):
    cp = T + '/' + cname
    open(cp, 'wb').write(data)
    ok_corrupt = True
    for fn in (lambda: AR.inspect(cp), lambda: AR.extract(Job(), cp, T + '/x-cor-' + cname)):
        try:
            fn(); ok_corrupt = False
        except AR.ArchiveError as ex:
            ok_corrupt = ok_corrupt and 'cannot be opened' in str(ex)
    check('corrupt corpus (%s): inspect and extract fail cleanly with ArchiveError' % cname, ok_corrupt)

engine_checks = count

# ================================================================ the Explorer around it
def inside(p):
    rp = os.path.realpath(p); return rp == T or rp.startswith(T + os.sep) or rp.startswith(H + '/.cache/nfua/explorer/zip-open/')
class Outside(Exception): pass
import core, widgets as W, explorer as X, panels as PN, copydialog as CD, hooks as HK, explorer_features as EF
_fj = core.FileJob.__init__
def fj(self, mode, sources, dest=None, parent=None):
    for p in list(sources) + ([dest] if dest else []):
        if not inside(p): raise Outside(p)
    if mode not in ('zip', 'unzip'): raise Outside(mode)
    _fj(self, mode, sources, dest, parent)
core.FileJob.__init__ = fj
import extras as XT
_aj = XT.ArchiveJob.__init__
def aj(self, mode, sources, dest, fmt=None, parent=None):
    for p in list(sources) + [dest]:
        if not inside(p): raise Outside(p)
    if mode != 'extract': raise Outside(mode)
    _aj(self, mode, sources, dest, fmt, parent)
XT.ArchiveJob.__init__ = aj
from PyQt6.QtWidgets import QApplication, QMenu, QDialog, QInputDialog, QAbstractItemDelegate
from PyQt6.QtCore import QPoint, qInstallMessageHandler
json.dump({"pins": [T], "view": "details"}, open(SB + '/cfg.json', 'w'))
app = QApplication([]); app.setStyle('Fusion'); app.setStyleSheet(W.STYLE)
core.init_async(); cfg = core.load_config(); X.__dict__['CFG'] = cfg
W.THUMB_DIR = SB + '/thumbs'
MSG = []; ANSWER_MSG = [X.QMessageBox.StandardButton.No]
X.ExplorerWindow.message = lambda self, title, text='', *a, **k: (MSG.append(text), ANSWER_MSG[0])[1]
ASKED = []; CONFLICT = ['skip']
X.JobUI.on_conflict = lambda self, src, dst: (ASKED.append((src, dst)), self.job.answer(CONFLICT[0], False))
errs = []
def hook(t, v, tb): errs.append(''.join(traceback.format_exception(t, v, tb))); print('EXC', errs[-1], flush=True)
sys.excepthook = hook
def pump(t=0.3, cond=None):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.005)
        if cond and cond(): break
idle = lambda t=15: (pump(0.25), pump(t, lambda: not X.JOBS and not core._pool.activeThreadCount()), pump(0.4))
server = X.serve(cfg, app)
G = T + '/gui'; os.makedirs(G + '/Folder One/inner'); open(G + '/Folder One/inner/i.txt', 'w').write('inner'); open(G + '/Folder One/top.txt', 'w').write('top')
open(G + '/report.final.txt', 'w').write('report'); open(G + '/photo.jpg', 'wb').write(os.urandom(2000))
w = X.open_window(cfg, ('dir', G)); w.resize(1100, 650); pump(1)
def sel(*names, current=None):
    w.select_paths([G + '/' + n for n in names]); pump(0.05)
    if current:
        from PyQt6.QtCore import QItemSelectionModel
        w.details.selectionModel().setCurrentIndex(w.model.index(w.model.row_of(G + '/' + current), 0), QItemSelectionModel.SelectionFlag.NoUpdate); pump(0.05)
shown = []; QMenu.exec = lambda self, *a: shown.append([x.text() for x in self.actions()] + [y.text() for x in self.actions() if x.menu() for y in x.menu().actions()])
def menu_for_path(p):
    w.select_paths([p]); pump(0.05); shown.clear(); w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(w.model.row_of(p), 0)).center()); return shown[-1] if shown else []
def menu_for(name):
    sel(name); shown.clear(); w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(w.model.row_of(G + '/' + name), 0)).center()); return shown[-1] if shown else []
m = menu_for('report.final.txt'); check('menu: Send to > Compressed (zipped) folder on a file', 'Compressed (zipped) folder' in m and 'Extract All...' not in m, m)
# create: one file
sel('report.final.txt'); w.zip_selected(); idle()
check('zip one file: named after it without the extension', os.path.isfile(G + '/report.final.zip') and zipfile.ZipFile(G + '/report.final.zip').namelist() == ['report.final.txt'], os.listdir(G))
check('zip: new archive selected and in rename mode', w.selected_paths() == [G + '/report.final.zip'] and w.details.state() == W.QAbstractItemView.State.EditingState, (w.selected_paths(), w.details.state()))
w.details.setFocus(); ed = w.details.findChild(W.QLineEdit); ed and w.details.closeEditor(ed, QAbstractItemDelegate.EndEditHint.NoHint); pump(0.2)
row = w.model.rows[w.model.row_of(G + '/report.final.zip')]; check('zip: type text is Compressed (zipped) Folder', 'Compressed (zipped) Folder' in str(w.model.data(w.model.index(w.model.row_of(G + '/report.final.zip'), 2))), w.model.data(w.model.index(w.model.row_of(G + '/report.final.zip'), 2)))
sel('report.final.txt'); w.zip_selected(); idle(); check('zip again: (2) on a clash', os.path.isfile(G + '/report.final (2).zip'))
os.unlink(G + '/report.final (2).zip')
sel('Folder One', 'photo.jpg', 'report.final.txt', current='photo.jpg'); w.zip_selected(); idle()
check('zip several: named after the clicked item', os.path.isfile(G + '/photo.zip') and sorted(zipfile.ZipFile(G + '/photo.zip').namelist()) == ['Folder One/', 'Folder One/inner/', 'Folder One/inner/i.txt', 'Folder One/top.txt', 'photo.jpg', 'report.final.txt'],
      os.path.exists(G + '/photo.zip') and zipfile.ZipFile(G + '/photo.zip').namelist())
pump(0.3); w.reload(); pump(0.6)
m = menu_for('photo.zip'); check('menu on a zip: Extract All..., Extract here, Extract to "photo\\"', 'Extract All...' in m and 'Extract here' in m and 'Extract to "photo\\"' in m, m)
shown.clear(); sel('photo.zip'); w.tab_menu('Share', QPoint(0, 0)); check('ribbon Share: Extract all', any('Extract all' in x for x in shown[-1]), shown[-1] if shown else None)
# Extract All... dialog
d = PN.ExtractDialog(G + '/photo.zip', w)
check('Extract All dialog: Windows texts and default folder', d.windowTitle() == 'Extract Compressed (Zipped) Folders' and d.path.text() == G + '/photo' and d.show_files.isChecked()
      and any(l.text() == 'Select a Destination and Extract Files' for l in d.findChildren(PN.QLabel)) and d.ok.text() == 'Extract')
d.path.setText('relative/path'); d._accept(); check('Extract All dialog: a relative path is refused', d.result() == 0 and d.note.text() != '')
d.path.setText(G + '/report.final.txt'); d._accept(); check('Extract All dialog: a file in the way is refused', d.result() == 0)
d.path.setText(G + '/chosen dir'); d._accept(); check('Extract All dialog: accepts a new folder', d.result() == 1 and d.dest() == G + '/chosen dir')
PN.ExtractDialog.exec = lambda self: (self.path.setText(G + '/wizard out'), 1)[1]
n_win = len(X.WINDOWS); sel('photo.zip'); w.extract_selected(); idle()
check('Extract All: into the chosen folder', sorted(tree(G + '/wizard out')) == ['Folder One', 'Folder One/inner', 'Folder One/inner/i.txt', 'Folder One/top.txt', 'photo.jpg', 'report.final.txt'], sorted(tree(G + '/wizard out')) if os.path.isdir(G + '/wizard out') else None)
check('Extract All: shows the extracted files in a new window', len(X.WINDOWS) == n_win + 1 and X.WINDOWS[-1].loc == ('dir', G + '/wizard out'), [x.loc for x in X.WINDOWS])
X.WINDOWS[-1].close(); pump(0.3)
PN.ExtractDialog.exec = lambda self: (self.path.setText(G + '/wizard quiet'), self.show_files.setChecked(False), 1)[2]
sel('photo.zip'); w.extract_selected(); idle(); check('Extract All: box unticked opens no window', os.path.isdir(G + '/wizard quiet') and len(X.WINDOWS) == n_win)
# Extract to "name\" and Extract here
sel('photo.zip'); w.extract('folder'); idle(); check('Extract to "photo\\"', os.path.isfile(G + '/photo/Folder One/inner/i.txt') and os.path.isfile(G + '/photo/photo.jpg'))
ASKED.clear(); CONFLICT[0] = 'skip'; open(G + '/photo/photo.jpg', 'w').write('MINE'); sel('photo.zip'); w.extract('folder'); idle()
check('extract again into the same folder: asks, skip keeps my file', len(ASKED) == 4 and open(G + '/photo/photo.jpg').read() == 'MINE' and all(a[0].startswith(G + '/photo.zip/') for a in ASKED), ASKED)
rd = CD.ReplaceDialog(G + '/photo.zip/photo.jpg', G + '/photo/photo.jpg', w); AR.VIRTUAL[G + '/photo.zip/photo.jpg'] = (2000, 1500000000.0)
rd2 = CD.ReplaceDialog(G + '/photo.zip/photo.jpg', G + '/photo/photo.jpg', w); txt = ' | '.join(str(getattr(o, 'sub', '')) for o in rd2.findChildren(CD._Option))
AR.VIRTUAL.clear(); check('Replace question shows size and date of the file in the archive', 'Source: ' + core.fmt_size(2000) + ', modified ' + core.fmt_date(1500000000.0) in txt, txt[:400])
w.undo() if False else None
ASKED.clear(); sel('report.final.zip'); w.extract('smart'); idle()
check('Extract here, one loose file inside: into a folder named after the archive, nothing asked, nothing spilled', tree(G + '/report.final') == {'report.final.txt': b'report'} and not ASKED and open(G + '/report.final.txt').read() == 'report', (ASKED, os.listdir(G)))
os.makedirs(T + '/smart'); shutil.copy(G + '/photo.zip', T + '/smart/many.zip'); w.navigate(('dir', T + '/smart')); pump(0.6)
w.select_paths([T + '/smart/many.zip']); w.extract('smart'); idle(); check('Extract here, several items inside: into its own folder', sorted(os.listdir(T + '/smart')) == ['many', 'many.zip'] and os.path.isfile(T + '/smart/many/photo.jpg'), os.listdir(T + '/smart'))
w.undo(); idle(); pump(0.5); check('Undo takes the extracted folder away (to the Recycle Bin)', sorted(os.listdir(T + '/smart')) == ['many.zip'], os.listdir(T + '/smart')) if hasattr(w, 'undo') else None
# questions before extracting
MSG.clear(); ANSWER_MSG[0] = X.QMessageBox.StandardButton.No; w.extract_native([T + '/bomb.zip'], T + '/bomb out', 'exact'); idle()
check('bomb: asked first, No writes nothing', len(MSG) == 1 and 'would unpack to' in MSG[0] and not os.path.exists(T + '/bomb out'), MSG)
MSG.clear(); w.extract_native([T + '/notazip.zip'], T + '/nz', 'exact'); idle(); check('broken archive: one clear message, nothing written', len(MSG) == 1 and 'cannot be opened' in MSG[0] and not os.path.exists(T + '/nz'), MSG)
if os.path.exists(T + '/locked.zip'):
    tries = iter([('wrong', True), ('sekret', True)]); labels = []
    QInputDialog.getText = staticmethod(lambda parent, title, label, *a, **k: (labels.append(label), next(tries))[1])
    w.extract_native([T + '/locked.zip'], T + '/locked out', 'exact'); idle()
    check('password: asked again after a wrong one, then extracts', len(labels) == 2 and 'does not open' in labels[1] and tree(T + '/locked out') == {'single.txt': b'single'}, (labels, os.path.exists(T + '/locked out')))
    EF.ZIP_PASSWORDS.clear(); QInputDialog.getText = staticmethod(lambda *a, **k: ('', False)); w.extract_native([T + '/locked.zip'], T + '/locked out 2', 'exact'); idle()
    check('password: Cancel extracts nothing', not os.path.exists(T + '/locked out 2'))
MSG.clear(); w.extract_native([T + '/evil.zip'], T + '/evil gui', 'exact'); idle()
# ================================================================ browsing inside
gui_checks = count
Z = G + '/photo.zip'; w.navigate(('dir', G)); pump(0.6)
names = lambda: sorted(e.name for e in w.model.rows)
loaded = lambda: pump(5, lambda: not core._pool.activeThreadCount() and w.details.empty_text != 'Working on it...') or pump(0.3)
w.open_entry(w.model.rows[w.model.row_of(Z)]); loaded()
check('browse: a zip opens like a folder', w.loc == ('zip', Z, '') and names() == ['Folder One', 'photo.jpg', 'report.final.txt'], (w.loc, names()))
check('browse: title, address text and breadcrumbs', w.windowTitle() == 'photo.zip' and w.crumbs(w.loc)[-1] == ('photo.zip', ('zip', Z, '')) and w.crumbs(w.loc)[-2][0] == 'gui'
      and w.addr.edit_text == Z if hasattr(w.addr, 'edit_text') else True, w.crumbs(w.loc)[-2:])
r = w.model.row_of(Z + '/report.final.txt'); e = w.model.rows[r]
check('browse: columns (type, size, compressed size with ratio, date)', w.model.data(w.model.index(r, 3)) == core.fmt_kb(6) and w.model.COLS[4] == 'Compressed size' and e.col4.startswith(core.fmt_kb(e.packed))
      and w.model.data(w.model.index(r, 4)) == e.col4 and w.model.data(w.model.index(r, 1)) != '' and not w.details.isColumnHidden(4) and 'Text' in w.model.data(w.model.index(r, 2)), (w.model.data(w.model.index(r, 4)), w.model.data(w.model.index(r, 2))))
fo = w.model.rows[w.model.row_of(Z + '/Folder One')]; check('browse: folders are folders', fo.is_dir and fo.type == 'File folder' and fo.icon == 'folder')
check('browse: read-only in there', w.model.readonly and w.current_dir() is None)
shown.clear(); w.select_paths([Z + '/report.final.txt']); w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(r, 0)).center())
check('browse: menu on an entry', shown and shown[-1][:2] == ['Open', 'Extract...'] and 'Copy' in shown[-1] and 'Properties' in shown[-1] and not any(x in shown[-1] for x in ('Delete', 'Rename', 'Cut')), shown[-1:])
shown.clear(); w._view_context(w.file_view(), QPoint(5000, 5000)); check('browse: menu on the background has Extract All...', shown and 'Extract All...' in shown[-1], shown[-1:])
MSG.clear(); w.show_properties(); check('browse: Properties of an entry', len(MSG) == 1 and 'Compressed size:' in MSG[0] and 'report.final.txt' in MSG[0] and Z in MSG[0], MSG)
before_files = tree(G); w.delete(); w.delete(permanent=True); pump(0.3); check('browse: Delete does nothing', tree(G) == before_files and zipfile.ZipFile(Z).testzip() is None)
w.copy(cut=True); check('browse: Cut only copies', X.ExplorerWindow.clipboard_files() == ([Z + '/report.final.txt'], False))
w.open_entry(fo); loaded(); check('browse: into a subfolder', w.loc == ('zip', Z, 'Folder One') and names() == ['inner', 'top.txt'] and w.windowTitle() == 'Folder One' and [c[0] for c in w.crumbs(w.loc)[-2:]] == ['photo.zip', 'Folder One'], (w.loc, names()))
w.open_entry(w.model.rows[w.model.row_of(Z + '/Folder One/inner')]); loaded(); check('browse: two levels down', w.loc == ('zip', Z, 'Folder One/inner') and names() == ['i.txt'])
w.go_up(); loaded(); check('browse: Up goes one level', w.loc == ('zip', Z, 'Folder One'))
w.go_back() if hasattr(w, 'go_back') else None; loaded(); w.navigate(('zip', Z, 'Folder One')); loaded()
# copy out with the clipboard
os.makedirs(T + '/out1'); w.select_paths([Z + '/Folder One/inner', Z + '/Folder One/top.txt']); w.copy(); pump(0.1)
w2 = X.open_window(cfg, ('dir', T + '/out1')); pump(0.8); w2.paste(); idle()
check('browse: copy inside, paste in a folder extracts just those', tree(T + '/out1') == {'inner': 'DIR', 'inner/i.txt': b'inner', 'top.txt': b'top'}, tree(T + '/out1'))
os.makedirs(T + '/out2'); w2.drop_files([Z + '/Folder One', Z + '/photo.jpg'], T + '/out2'); idle()
check('browse: dragging entries onto a folder extracts them', sorted(tree(T + '/out2')) == ['Folder One', 'Folder One/inner', 'Folder One/inner/i.txt', 'Folder One/top.txt', 'photo.jpg'], sorted(tree(T + '/out2')))
ASKED.clear(); CONFLICT[0] = 'skip'; open(T + '/out2/photo.jpg', 'w').write('MINE'); w2.drop_files([Z + '/photo.jpg'], T + '/out2'); idle()
check('browse: drag-out asks before replacing', len(ASKED) == 1 and open(T + '/out2/photo.jpg').read() == 'MINE', ASKED)
w2.close(); pump(0.3)
os.makedirs(T + '/out3'); w.select_paths([Z + '/Folder One/top.txt']); w.zip_extract_selected(T + '/out3'); idle(); check('browse: Extract... of the selection', tree(T + '/out3') == {'top.txt': b'top'}, tree(T + '/out3'))
os.makedirs(T + '/out4'); w.clearSelection() if hasattr(w, 'clearSelection') else w.select_paths([]); w.zip_extract_selected(T + '/out4'); idle()
check('browse: Extract... with nothing selected takes this folder', tree(T + '/out4') == {'inner': 'DIR', 'inner/i.txt': b'inner', 'top.txt': b'top'}, tree(T + '/out4'))
PN.ExtractDialog.exec = lambda self: (self.path.setText(T + '/out5'), self.show_files.setChecked(False), 1)[2]
w.zip_extract_all(); idle(); check('browse: Extract All... from inside', os.path.isfile(T + '/out5/Folder One/inner/i.txt') and os.path.isfile(T + '/out5/photo.jpg'))
# open a file that is inside
OPENED = []; core.open_file = lambda p: (OPENED.append(p), True)[1]
w.open_entry(w.model.rows[w.model.row_of(Z + '/Folder One/top.txt')]); idle()
tmp_root = EF.ZIP_TEMP + '/%d' % os.getpid()
check('open inside: extracted to the temporary folder and opened', len(OPENED) == 1 and OPENED[0].startswith(tmp_root + '/') and os.path.basename(OPENED[0]) == 'top.txt' and open(OPENED[0]).read() == 'top', OPENED)
check('open inside: the copy is read-only and private', OPENED and stat.S_IMODE(os.stat(OPENED[0]).st_mode) == 0o444 and stat.S_IMODE(os.stat(os.path.dirname(OPENED[0])).st_mode) == 0o700)
check('open inside: the archive and its folder are untouched', tree(G) == before_files)
os.makedirs(EF.ZIP_TEMP + '/999999999/1'); open(EF.ZIP_TEMP + '/999999999/1/old.txt', 'w').write('o'); os.chmod(EF.ZIP_TEMP + '/999999999/1/old.txt', 0o444)
os.makedirs(EF.ZIP_TEMP + '/1/1'); os.makedirs(EF.ZIP_TEMP + '/not-a-pid'); EF.zip_temp_sweep()
check('temp folders: those of dead Explorers go at start, live ones stay', not os.path.exists(EF.ZIP_TEMP + '/999999999') and os.path.isdir(EF.ZIP_TEMP + '/1/1') and os.path.isdir(tmp_root) and os.path.isdir(EF.ZIP_TEMP + '/not-a-pid'), os.listdir(EF.ZIP_TEMP))
EF.zip_temp_sweep(own=True); check('temp folders: ours goes at exit', not os.path.exists(tmp_root) and os.path.isdir(EF.ZIP_TEMP + '/1/1'))
# the sweep with read-only folders, a link to a file outside and a chmod that fails (wave B0 E1):
# folders get 0700 (0600 left them unsearchable), the link's target is never changed, an
# OSError never stops the sweep (it runs at the Explorer's start)
_dz = EF.ZIP_TEMP + '/999999998'
os.makedirs(_dz + '/1/sub'); open(_dz + '/1/sub/f.txt', 'w').write('f'); os.chmod(_dz + '/1/sub/f.txt', 0o444)
_outside = T + '/sweep-outside.txt'; open(_outside, 'w').write('o'); os.chmod(_outside, 0o444)
os.symlink(_outside, _dz + '/1/sub/link'); os.chmod(_dz + '/1/sub', 0o500)
os.makedirs(_dz + '/1/locked/deeper'); open(_dz + '/1/locked/deeper/h.txt', 'w').write('h')
os.chmod(_dz + '/1/locked/deeper', 0o000); os.chmod(_dz + '/1/locked', 0o000); os.chmod(_dz + '/1', 0o500)
try:
    EF.zip_temp_sweep(); _swept0 = True
except Exception as _ex:
    _swept0 = _ex
check('temp sweep: folders it cannot read do not stop it', _swept0 is True, _swept0)
check('temp sweep: read-only folders inside go (0700, not 0600)', not os.path.exists(_dz), os.path.exists(_dz) and list(os.walk(_dz)))
check('temp sweep: a link inside never changes its target', stat.S_IMODE(os.stat(_outside).st_mode) == 0o444
      and open(_outside).read() == 'o', oct(os.stat(_outside).st_mode))
_rc0 = os.chmod; [_rc0(os.path.join(_p, _x), 0o700) for _p, _dn, _f in os.walk(_dz) for _x in _dn] if os.path.isdir(_dz) else None
shutil.rmtree(_dz, ignore_errors=True); os.makedirs(_dz + '/1'); open(_dz + '/1/g.txt', 'w').write('g'); os.chmod(_dz + '/1', 0o500)
_rc = os.chmod
def _bad_chmod(p, *a, **k):
    raise PermissionError(1, 'stand-in: not permitted', p)
os.chmod = _bad_chmod
try:
    EF.zip_temp_sweep(); _swept = True
except Exception as _ex:
    _swept = _ex
finally:
    os.chmod = _rc
check('temp sweep: a chmod that fails does not stop it', _swept is True, _swept)
for _dp, _dn, _fn in os.walk(_dz):
    for _x in _dn: _rc(os.path.join(_dp, _x), 0o700)
_rc(_dz + '/1', 0o700) if os.path.isdir(_dz + '/1') else None; shutil.rmtree(_dz, ignore_errors=True)
# address bar, command line, changes on disk, broken and special archives
w.go_typed(Z + '/Folder One/inner'); loaded(); check('address: a typed path into the archive', w.loc == ('zip', Z, 'Folder One/inner') and names() == ['i.txt'], w.loc)
w.go_typed(Z); loaded(); check('address: the zip itself', w.loc == ('zip', Z, ''))
check('command line: run.py some.zip opens inside', X.start_target(Z) == (('zip', Z, ''), None) and X.start_target(X.SELECT + Z) == (('dir', G), [Z]))
w.go_up(); pump(0.8); check('Up from the top leaves the archive and selects it', w.loc == ('dir', G) and w.selected_paths() == [Z], (w.loc, w.selected_paths()))
with zipfile.ZipFile(T + '/implicit.zip', 'w') as z:
    z.writestr('a/b/c.txt', 'c'); z.writestr('../../evil.txt', 'e'); z.writestr('a/d.txt', 'd'); z.writestr('пап ка/файл.txt', 'f')
w.navigate(('zip', T + '/implicit.zip', '')); loaded(); check('browse: folders without their own entry are shown, bad names are not', names() == ['a', 'пап ка'], names())
w.navigate(('zip', T + '/implicit.zip', 'a')); loaded(); check('browse: inside such a folder', names() == ['b', 'd.txt'])
with zipfile.ZipFile(T + '/implicit.zip', 'a') as z: z.writestr('a/new.txt', 'n')
w.refresh(); loaded(); check('browse: Refresh sees a changed archive', names() == ['b', 'd.txt', 'new.txt'], names())
w.navigate(('zip', T + '/notazip.zip', '')); loaded(); check('browse: a broken zip says so in the empty view', names() == [] and 'cannot be opened' in w.details.empty_text, w.details.empty_text)
w.navigate(('zip', T + '/implicit.zip', 'gone')); loaded(); check('browse: a missing folder inside says so', names() == [] and 'not in the archive' in w.details.empty_text, w.details.empty_text)
if os.path.exists(T + '/locked.zip'):
    w.navigate(('zip', T + '/locked.zip', '')); loaded(); check('browse: an encrypted zip lists its names', names() == ['single.txt'] and w.model.rows[0].locked)
    EF.ZIP_PASSWORDS.clear(); asked_pw = []; QInputDialog.getText = staticmethod(lambda *a, **k: (asked_pw.append(1), ('sekret', True))[1])
    OPENED.clear(); w.open_entry(w.model.rows[0]); idle(); check('browse: opening a locked file asks for the password', len(asked_pw) == 1 and len(OPENED) == 1 and open(OPENED[0]).read() == 'single', (asked_pw, OPENED))
    w.open_entry(w.model.rows[0]); idle(); check('browse: the password is not asked twice', len(asked_pw) == 1 and len(OPENED) == 2)
# other formats in the window, the ribbon tab, the icon
w.navigate(('zip', Z, '')); loaded()
check('ribbon: Compressed Folder Tools tab while inside', w.header.ctx == ('Extract', 'Compressed Folder Tools'), w.header.ctx)
shown.clear(); w.tab_menu('Compressed Folder Tools', QPoint(0, 0)); check('ribbon: its entries', shown and shown[-1][0] == 'Extract all' and 'Extract this folder...' in shown[-1], shown[-1:])
w.navigate(('dir', G)); pump(0.6); check('ribbon: tab gone outside', w.header.ctx is None, w.header.ctx)
ze = w.model.rows[w.model.row_of(Z)]; check('zip file: Windows zipped-folder icon and type', ze.icon == 'zip_folder' and not core.icon('zip_folder').isNull() and ze.type == 'Compressed (zipped) Folder'
      and all(os.path.isfile(ROOT + '/icons/folders/%s/zip_folder_%d.png' % (st, s)) for st in ('classic', 'esports')
              for s in (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)))
TG = T + '/round.tar.gz'; w.navigate(('dir', T)); pump(0.8); w.open_entry(w.model.rows[w.model.row_of(TG)]); loaded()
check('tar.gz: opens like a folder', w.loc == ('zip', TG, '') and names() == ['single.txt', 'tree'], (w.loc, names()))
w.navigate(('zip', TG, 'tree/sub dir')); loaded(); os.makedirs(T + '/out-tar'); w.select_paths([TG + '/tree/sub dir/deep']); w.zip_extract_selected(T + '/out-tar'); idle()
check('tar.gz: extract a folder from inside', tree(T + '/out-tar') == {'deep': 'DIR', 'deep/data.bin': files['tree/sub dir/deep/data.bin']}, sorted(tree(T + '/out-tar')))
w.navigate(('dir', T)); pump(0.8); w.select_paths([T + '/round.tar.zst']); w.extract('folder'); idle(); check('tar.zst: Extract to "round\\"', tree(T + '/round').get('tree/plain.txt') == b'hello', os.path.isdir(T + '/round'))
m = menu_for_path(T + '/round.tar.xz'); check('menu on a tar.xz: Extract All..., Extract here', 'Extract All...' in m and 'Extract here' in m, m)
if AR.SEVENZIP:
    SZ = T + '/tool.7z'; w.open_entry(w.model.rows[w.model.row_of(SZ)]); loaded(); check('7z: opens like a folder', w.loc == ('zip', SZ, '') and names() == ['single.txt', 'tree'], (w.loc, names()))
    w.navigate(('zip', SZ, 'tree')); loaded(); check('7z: subfolder with Cyrillic names', names() == ['plain.txt', 'sub dir', 'Тека з файлами'], names())
    os.makedirs(T + '/out-7z'); w.select_paths([SZ + '/tree/sub dir', SZ + '/tree/plain.txt']); w.zip_extract_selected(T + '/out-7z'); idle()
    check('7z: extract a selection from inside (through 7-Zip, checked folder)', tree(T + '/out-7z') == {'plain.txt': b'hello', 'sub dir': 'DIR', 'sub dir/deep': 'DIR', 'sub dir/deep/data.bin': files['tree/sub dir/deep/data.bin']}, sorted(tree(T + '/out-7z')))
    ASKED.clear(); CONFLICT[0] = 'skip'; open(T + '/out-7z/plain.txt', 'w').write('MINE'); w.zip_extract_selected(T + '/out-7z'); idle()
    check('7z: asks before replacing; Skip keeps my file', len(ASKED) == 2 and open(T + '/out-7z/plain.txt').read() == 'MINE' and not [n for n in os.listdir(T + '/out-7z') if n.startswith('.nfx')], (ASKED, os.listdir(T + '/out-7z')))
    check('7z: the question shows the real new file (size and date known)', os.path.basename(ASKED[0][0]) in ('plain.txt', 'data.bin') and ASKED[0][1].startswith(T + '/out-7z/'), ASKED[:1])
    CONFLICT[0] = 'keep'; w.select_paths([SZ + '/tree/plain.txt']); w.zip_extract_selected(T + '/out-7z'); idle()
    check('7z: Keep both gives the new file a number', open(T + '/out-7z/plain.txt').read() == 'MINE' and open(T + '/out-7z/plain (2).txt').read() == 'hello', os.listdir(T + '/out-7z'))
    CONFLICT[0] = 'replace'; w.select_paths([SZ + '/tree/plain.txt']); w.zip_extract_selected(T + '/out-7z'); idle()
    check('7z: Replace replaces', open(T + '/out-7z/plain.txt').read() == 'hello'); CONFLICT[0] = 'skip'
    os.makedirs(T + '/out-7z-way/plain.txt'); w.select_paths([SZ + '/tree/plain.txt']); w.zip_extract_selected(T + '/out-7z-way'); idle()
    check('7z: a folder in the way is never replaced', os.path.isdir(T + '/out-7z-way/plain.txt') and any('in the way' in x for x in MSG[-1:]), MSG[-1:])
    # passwords: over standard input, never an argument
    ARGS = []; _spawn0 = XT.ArchiveJob._spawn; XT.ArchiveJob._spawn = lambda self, args, **kw: (ARGS.append(list(args)), _spawn0(self, args, **kw))[1]
    import subprocess as _sp; _run0 = _sp.run; _sp.run = lambda args, *a, **k: (ARGS.append(list(args)), _run0(args, *a, **k))[1]
    subprocess.run([AR.SEVENZIP, 'a', '-bso0', '-bsp0', '-pTopSecret7', T + '/locked.7z', 'single.txt'], cwd=S, check=True)
    subprocess.run([AR.SEVENZIP, 'a', '-bso0', '-bsp0', '-mhe=on', '-pHidden7', T + '/hidden.7z', 'single.txt', 'tree/plain.txt'], cwd=S, check=True)
    ARGS.clear(); AR.PASSWORDS.clear()
    QInputDialog.getText = staticmethod(lambda *a, **k: ('TopSecret7', True)); w.extract_native([T + '/locked.7z'], T + '/out-l7', 'exact'); idle()
    check('7z password: extracts with the right one', tree(T + '/out-l7') == {'single.txt': b'single'}, tree(T + '/out-l7') if os.path.isdir(T + '/out-l7') else None)
    AR.PASSWORDS.clear(); MSG.clear(); QInputDialog.getText = staticmethod(lambda *a, **k: ('wrong', True)); w.extract_native([T + '/locked.7z'], T + '/out-l7b', 'exact'); idle()
    check('7z password: a wrong one writes nothing and says so', tree(T + '/out-l7b') == {} and any('assword' in x for x in MSG), (MSG, os.listdir(T + '/out-l7b') if os.path.isdir(T + '/out-l7b') else None))
    AR.PASSWORDS.clear()
    try: AR.inspect(T + '/hidden.7z'); need = False
    except AR.NeedsPassword: need = True
    check('7z with hidden names: says it needs the password', need)
    tries = iter([('nope', True), ('Hidden7', True)]); labels = []
    QInputDialog.getText = staticmethod(lambda parent, title, label, *a, **k: (labels.append(label), next(tries))[1])
    w.navigate(('zip', T + '/hidden.7z', '')); loaded(); pump(0.5); loaded()
    check('7z with hidden names: asks (again after a wrong one), then lists', len(labels) == 2 and 'does not open' in labels[1] and names() == ['single.txt', 'tree'], (labels, names(), w.details.empty_text))
    w.extract_native([T + '/hidden.7z'], T + '/out-h7', 'exact'); idle(); check('7z with hidden names: extracts without asking again', len(labels) == 2 and tree(T + '/out-h7').get('tree/plain.txt') == b'hello', tree(T + '/out-h7') if os.path.isdir(T + '/out-h7') else None)
    flat = [x for a in ARGS if a and a[0] == AR.SEVENZIP for x in a]
    check('7z password: never on the command line', len([a for a in ARGS if a and a[0] == AR.SEVENZIP]) >= 4 and not any('TopSecret7' in x or 'Hidden7' in x or x.startswith('-p') for x in flat if not x.startswith(T) and x not in ('a',)), [x for x in flat if x.startswith('-p')])
    XT.ArchiveJob._spawn = _spawn0; _sp.run = _run0; w.navigate(('zip', SZ, 'tree')); loaded()
    OPENED.clear(); w.open_entry(w.model.rows[w.model.row_of(SZ + '/tree/plain.txt')]); idle(); check('7z: open a file from inside', len(OPENED) == 1 and open(OPENED[0]).read() == 'hello', OPENED)
    w.navigate(('dir', T)); pump(0.8); w.select_paths([SZ]); w.extract('folder'); idle(); check('7z: Extract to "tool\\"', tree(T + '/tool').get('tree/Тека з файлами/Привіт світ їжак.txt') == 'вміст'.encode() and not [n for n in os.listdir(T + '/tool') if n.startswith('.nfx')], os.path.isdir(T + '/tool'))
    os.symlink('/etc', S + '/evil link'); subprocess.run([AR.SEVENZIP, 'a', '-snl', '-bso0', '-bsp0', T + '/evil.7z', 'evil link', 'single.txt'], cwd=S, check=True); os.unlink(S + '/evil link')
    w.extract_native([T + '/evil.7z'], T + '/out-evil7z', 'exact'); idle()
    check('7z: a link leading out is not left in the destination', not os.path.islink(T + '/out-evil7z/evil link') and tree(T + '/out-evil7z').get('single.txt') == b'single', tree(T + '/out-evil7z') if os.path.isdir(T + '/out-evil7z') else None)
    # Wave 4A: 7z Extract here (strip="Album") must validate symlinks against base (hold/Album), not just hold
    os.makedirs(S + '/Album', exist_ok=True)
    open(S + '/Album/good.txt', 'w').write('ok')
    os.symlink('../escape_sibling', S + '/Album/esc')
    subprocess.run([AR.SEVENZIP, 'a', '-snl', '-bso0', '-bsp0', T + '/strip_esc.7z', 'Album'], cwd=S, check=True)
    shutil.rmtree(S + '/Album')
    os.makedirs(T + '/strip_dest', exist_ok=True)
    MSG.clear(); w.navigate(('dir', T)); pump(0.5); w.select_paths([T + '/strip_esc.7z'])
    w.extract_native([T + '/strip_esc.7z'], T + '/strip_dest', 'smart'); idle()
    check('7z Extract here (strip): dangerous link and stub are left out',
          not os.path.lexists(T + '/strip_dest/Album/esc')
          and os.path.isfile(T + '/strip_dest/Album/good.txt')
          and any('Dangerous link' in m for m in MSG),
          (os.listdir(T + '/strip_dest/Album') if os.path.isdir(T + '/strip_dest/Album') else None, MSG))

    # Direct ArchiveJob test: symlink extracted inside hold/Album pointing to ../escape_sibling (inside hold, outside base)
    _strip_mock_dest = T + '/strip_mock_dest'
    os.makedirs(_strip_mock_dest, exist_ok=True)
    _orig_pipe = XT.ArchiveJob._pipe
    def _fake_pipe(self, args, name, cwd=None, feed=None):
        hold_dir = next(a[2:] for a in args if a.startswith('-o'))
        os.makedirs(os.path.join(hold_dir, 'Album'), exist_ok=True)
        open(os.path.join(hold_dir, 'Album', 'good.txt'), 'w').write('ok2')
        os.symlink('../escape_sibling', os.path.join(hold_dir, 'Album', 'esc'))
        return True
    XT.ArchiveJob._pipe = _fake_pipe
    try:
        _job_mock = XT.ArchiveJob('extract', [T + '/strip_esc.7z'], _strip_mock_dest, fmt='smart')
        _job_mock.run()
    finally:
        XT.ArchiveJob._pipe = _orig_pipe
    check('7z Extract here (strip): symlink escaping stripped base into hold is caught and unlinked',
          not os.path.lexists(_strip_mock_dest + '/Album/esc')
          and os.path.isfile(_strip_mock_dest + '/Album/good.txt')
          and any('link pointing outside' in e for e in _job_mock.errors),
          (os.listdir(_strip_mock_dest + '/Album') if os.path.isdir(_strip_mock_dest + '/Album') else None, _job_mock.errors))
# ---------------------------------------------------------------- Extract here: the rule, clashes, several archives, Undo
H2 = T + '/here'; os.makedirs(H2)
with zipfile.ZipFile(H2 + '/onefolder.zip', 'w') as z:
    z.writestr('Album/a.txt', 'a'); z.writestr('Album/sub/b.txt', 'b')
with zipfile.ZipFile(H2 + '/loose.zip', 'w') as z:
    z.writestr('x.txt', 'x'); z.writestr('y/z.txt', 'z')
import tarfile as _tf
with _tf.open(H2 + '/pack.tar.gz', 'w:gz') as t_:
    t_.add(G + '/Folder One', arcname='Folder One')
w.navigate(('dir', H2)); pump(0.8)
here = lambda *n: (w.select_paths([H2 + '/' + x for x in n]), pump(0.05), w.extract('smart'), idle(), pump(0.3))
m = menu_for_path(H2 + '/onefolder.zip'); check('menu on an archive: Extract here beside Extract All...', m.index('Extract here') == m.index('Extract All...') + 1, m)
w.select_paths([H2 + '/onefolder.zip', H2 + '/loose.zip']); pump(0.05); shown.clear(); w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(w.model.row_of(H2 + '/loose.zip'), 0)).center())
check('menu on several archives: Extract here and Extract each to its own folder', 'Extract here' in shown[-1] and 'Extract each to its own folder' in shown[-1], shown[-1])
ASKED.clear(); here('onefolder.zip')
check('Extract here, one top-level folder: lands as that folder', tree(H2 + '/Album') == {'a.txt': b'a', 'sub': 'DIR', 'sub/b.txt': b'b'} and not os.path.exists(H2 + '/onefolder'), os.listdir(H2))
open(H2 + '/Album/a.txt', 'w').write('MINE'); here('onefolder.zip')
check('... again: "Album (2)", the first one untouched, nothing asked', tree(H2 + '/Album (2)') == {'a.txt': b'a', 'sub': 'DIR', 'sub/b.txt': b'b'} and open(H2 + '/Album/a.txt').read() == 'MINE' and not ASKED, (os.listdir(H2), ASKED))
w.undo(); idle(); pump(0.5); check('Undo takes away exactly what was extracted', not os.path.exists(H2 + '/Album (2)') and open(H2 + '/Album/a.txt').read() == 'MINE', os.listdir(H2))
here('loose.zip'); here('loose.zip')
check('Extract here, loose items: folder named after the archive, then "loose (2)"', tree(H2 + '/loose') == {'x.txt': b'x', 'y': 'DIR', 'y/z.txt': b'z'} == tree(H2 + '/loose (2)') and not os.path.exists(H2 + '/x.txt'), os.listdir(H2))
open(H2 + '/pack', 'w').write('a FILE named like the folder'); here('pack.tar.gz', 'loose.zip')
check('several archives at once (tar.gz + zip): each by the rule', os.path.isfile(H2 + '/Folder One/inner/i.txt') and tree(H2 + '/loose (3)').get('x.txt') == b'x' and open(H2 + '/pack').read().startswith('a FILE'), os.listdir(H2))
w.undo(); idle(); pump(0.5); check('Undo of several: both folders go', not os.path.exists(H2 + '/Folder One') and not os.path.exists(H2 + '/loose (3)') and os.path.isdir(H2 + '/loose (2)'), os.listdir(H2))
check('nothing loose was ever put into the folder itself', sorted(os.listdir(H2)) == ['Album', 'loose', 'loose (2)', 'loose.zip', 'onefolder.zip', 'pack', 'pack.tar.gz'], sorted(os.listdir(H2)))

# ---------------------------------------------------------------- rar: real RAR 5 archives built from bytes (tests/rar5.py), read through 7-Zip
import rar5
R = T + '/rar'; os.makedirs(R)
RITEMS = [('top.txt', b'hello rar'), ('Folder', None), ('Folder/inner', None), ('Folder/inner/deep.bin', bytes(range(256)) * 40),
          ('Folder/Привіт світ.txt', 'їжак'.encode()), ('Other/b.txt', b'bbb')]
open(R + '/multi.rar', 'wb').write(rar5.archive(RITEMS))
open(R + '/single.rar', 'wb').write(rar5.archive([('Data', None), ('Data/one.txt', b'1'), ('Data/two/2.txt', b'22')]))
_enc = rar5.vint(1) + rar5.vint(0) + rar5.vint(0) + bytes([15]) + b'S' * 16 + b'I' * 16
open(R + '/locked.rar', 'wb').write(rar5.archive([('secret.txt', os.urandom(32))], extra=rar5.vint(len(_enc)) + _enc))
open(R + '/hidden.rar', 'wb').write(rar5.SIG + rar5.block(rar5.vint(4) + rar5.vint(0) + rar5.vint(0) + rar5.vint(0) + bytes([15]) + b'S' * 16) + os.urandom(256))
open(R + '/packed.rar', 'wb').write(rar5.archive([('a.txt', os.urandom(300))], method=3))        # says "compressed", holds noise
open(R + '/damaged.rar', 'wb').write(rar5.archive([('a.txt', b'x' * 300)], crc=12345))
open(R + '/old.rar', 'wb').write(b'Rar!\x1a\x07\x00' + os.urandom(200))
RTREE = {'top.txt': b'hello rar', 'Folder': 'DIR', 'Folder/inner': 'DIR', 'Folder/inner/deep.bin': bytes(range(256)) * 40, 'Folder/Привіт світ.txt': 'їжак'.encode(), 'Other': 'DIR', 'Other/b.txt': b'bbb'}
if AR.SEVENZIP:
    r_ = subprocess.run([AR.SEVENZIP, 't', R + '/multi.rar'], capture_output=True, text=True)
    check('rar: the archive from the writer is a real RAR 5 (7-Zip tests it Ok)', r_.returncode == 0 and 'Everything is Ok' in r_.stdout and 'Type = Rar5' in r_.stdout, r_.stdout[-200:])
    info = AR.inspect(R + '/multi.rar')
    check('rar: listed (names, sizes, folders, Cyrillic)', info['kind'] == 'tool' and info['files'] == 4 and info['total'] == 10260 and info['top'] == ['Folder', 'Other', 'top.txt'] and 'Folder/Привіт світ.txt' in [e.name for e in info['entries']] and not info['encrypted'], (info['files'], info['total'], info['top']))
    w.navigate(('dir', R)); pump(0.8)
    m = menu_for_path(R + '/multi.rar'); check('rar: menu has Extract here and Extract to "multi\\"', 'Extract here' in m and 'Extract to "multi\\"' in m, m)
    w.open_entry(w.model.rows[w.model.row_of(R + '/multi.rar')]); loaded(); check('rar: opens like a folder', w.loc == ('zip', R + '/multi.rar', '') and names() == ['Folder', 'Other', 'top.txt'], (w.loc, names()))
    w.navigate(('zip', R + '/multi.rar', 'Folder')); loaded(); check('rar: a folder inside', names() == ['inner', 'Привіт світ.txt'], names())
    w.navigate(('dir', R)); pump(0.8)
    w.select_paths([R + '/multi.rar']); w.extract('folder'); idle(); check('rar: Extract to "multi\\": every folder and file, byte for byte', tree(R + '/multi') == RTREE, tree(R + '/multi'))
    w.select_paths([R + '/multi.rar']); w.extract('smart'); idle(); check('rar: Extract here, several top items: "multi (2)" (the name is taken)', tree(R + '/multi (2)') == RTREE and not os.path.exists(R + '/top.txt'), os.listdir(R))
    w.select_paths([R + '/single.rar']); w.extract('smart'); idle(); w.select_paths([R + '/single.rar']); w.extract('smart'); idle()
    check('rar: Extract here, one top-level folder: "Data", then "Data (2)"', tree(R + '/Data') == {'one.txt': b'1', 'two': 'DIR', 'two/2.txt': b'22'} == tree(R + '/Data (2)') and not os.path.exists(R + '/single'), os.listdir(R))
    w.undo(); idle(); pump(0.5); check('rar: Undo takes the extracted folder away', not os.path.exists(R + '/Data (2)') and os.path.isdir(R + '/Data'), os.listdir(R))
    check('rar: no holding folder left behind', not [n for d_, _dn, fn_ in os.walk(R) for n in _dn + fn_ if n.startswith('.nfx')])
    # what the user sees for archives that cannot be read
    AR.PASSWORDS.clear(); labels = []; MSG.clear()
    QInputDialog.getText = staticmethod(lambda parent, title, label, *a, **k: (labels.append(label), ('guess', True))[1])
    before = sorted(os.listdir(R)); w.select_paths([R + '/locked.rar']); w.extract('smart'); idle(); pump(0.3)
    check('rar with a password: asks for it; a wrong one gives a message that says so and leaves nothing behind', len(labels) == 1 and 'protected with a password' in labels[0] and len(MSG) == 1 and 'Wrong password' in MSG[0] and sorted(os.listdir(R)) == before, (labels, MSG, sorted(set(os.listdir(R)) - set(before))))
    AR.PASSWORDS.clear(); labels.clear(); MSG.clear(); QInputDialog.getText = staticmethod(lambda parent, title, label, *a, **k: (labels.append(label), ('', False))[1])
    w.select_paths([R + '/locked.rar']); w.extract('smart'); idle(); check('rar with a password: Cancel at the question does nothing', len(labels) == 1 and not MSG and sorted(os.listdir(R)) == before, (labels, MSG))
    QInputDialog.getText = staticmethod(lambda parent, title, label, *a, **k: (labels.append(label), ('guess', len(labels) < 3))[1])
    labels.clear(); w.navigate(('zip', R + '/hidden.rar', '')); loaded(); pump(0.5); loaded()
    check('rar with hidden names: asks for the password; without it the folder stays closed', len(labels) >= 1 and 'password' in labels[0].lower() and names() == [], (labels, names(), w.loc))
    w.navigate(('dir', R)); pump(0.8)
    for name, word in (('old.rar', 'cannot be opened'), ('packed.rar', 'Unsupported Method'), ('damaged.rar', 'CRC Failed')):
        MSG.clear(); before = sorted(os.listdir(R)); w.select_paths([R + '/' + name]); w.extract('smart'); idle(); pump(0.3)
        check('rar that cannot be read (%s): one message with the reason, nothing left behind' % name, len(MSG) == 1 and word in MSG[0] and sorted(os.listdir(R)) == before, (MSG, sorted(set(os.listdir(R)) - set(before))))
    open(R + '/half.rar', 'wb').write(rar5.SIG + rar5.block(rar5.vint(1) + rar5.vint(0) + rar5.vint(0)) + rar5.file_block('good.txt', b'good') + rar5.file_block('bad.txt', b'y' * 50, crc=1) + rar5.block(rar5.vint(5) + rar5.vint(0) + rar5.vint(0)))
    w.navigate(('dir', R)); pump(0.8); MSG.clear(); w.select_paths([R + '/half.rar']); w.extract('smart'); idle(); pump(0.3)
    check('rar with one damaged file: the good file is extracted, the damaged one is not kept, the message names it', tree(R + '/half') == {'good.txt': b'good'} and len(MSG) == 1 and 'bad.txt' in MSG[0], (MSG, tree(R + '/half') if os.path.isdir(R + '/half') else None))
    w.undo(); idle(); pump(0.5); check('... and Undo still takes that folder', not os.path.exists(R + '/half'))
else: print('note: no 7z tool, rar part skipped')
w.navigate(('zip', Z, '')); loaded()
st = w.session_state(); check('session: a location inside an archive can be saved', json.loads(json.dumps(st)) is not None)
w.navigate(('dir', G)); pump(0.6)

# commands
def run(*a):
    t0 = time.time(); p = subprocess.Popen([sys.executable, ROOT + '/run.py'] + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    while p.poll() is None and time.time() - t0 < 20: pump(0.02)
    out, err = p.communicate(); return p.returncode, err.strip()
rc, err = run('--compress', T + '/cmd.zip', G + '/Folder One', G + '/photo.jpg'); idle()
check('run.py --compress', rc == 0 and os.path.isfile(T + '/cmd.zip') and 'Folder One/inner/i.txt' in zipfile.ZipFile(T + '/cmd.zip').namelist(), (rc, err))
rc, err = run('--compress', T + '/cmd.zip', G + '/photo.jpg'); check('--compress refuses an existing archive', rc != 0 and 'already there' in err, (rc, err))
rc, err = run('--compress', T + '/cmd.7z', G + '/photo.jpg'); check('--compress refuses another ending', rc != 0, (rc, err))
rc, err = run('--compress', T + '/c2.zip', '/etc/hostname'); check('--compress outside the fence refused', rc != 0 and 'fence' in err and not os.path.exists(T + '/c2.zip'), (rc, err))
rc, err = run('--extract', T + '/cmd.zip'); idle(); check('run.py --extract ARCHIVE: into <folder>/<name>', rc == 0 and os.path.isfile(T + '/cmd/Folder One/inner/i.txt'), (rc, err))
rc, err = run('--extract', T + '/cmd.zip', T + '/cmd dest'); idle(); check('run.py --extract ARCHIVE DEST: straight into DEST', rc == 0 and os.path.isfile(T + '/cmd dest/photo.jpg'), (rc, err))
rc, err = run('--extract', T + '/cmd.zip', H + '/escape'); check('--extract to outside the fence refused', rc != 0 and 'fence' in err and not os.path.exists(H + '/escape'), (rc, err))
rc, err = run('--extract', T + '/missing.zip'); check('--extract of a missing file fails', rc != 0, (rc, err))
rc, err = run('--extract', G + '/photo.jpg'); check('--extract of a non-archive fails', rc != 0 and 'not an archive' in err, (rc, err))
for x in list(X.WINDOWS): x.close()
pump(0.5); rc, err = run('--extract', T + '/cmd.zip', T + '/cmd nowin'); idle()
check('--extract with no window open', rc == 0 and os.path.isfile(T + '/cmd nowin/photo.jpg') and not X.WINDOWS, (rc, err)); pump(0.5); check('hidden host gone', not X.PROPS_HOSTS)
check('nothing left the sandbox', tree(OUTSIDE) == {'victim.txt': b'VICTIM'} and sorted(x for x in os.listdir(SB) if x != 'thumbs') == ['cfg.json', 'cfg.json.lock', 'home', 'outside', 'server.lock', 'server.sock'], os.listdir(SB))   # server.lock: the instance's lifetime lock; cfg.json.lock: the settings writers' lock
check('no temporary files anywhere', not parts_left(T), parts_left(T))
print('%d checks (%d engine), errors %d -> %s' % (count, engine_checks, len(errs), 'ALL OK' if ok and not errs else 'SOME FAILED'), flush=True)
server.close(); shutil.rmtree(SB, ignore_errors=True); os._exit(0 if ok and not errs else 1)
