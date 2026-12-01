#!/usr/bin/python3
"""Tests of driver/fetch.py and the input checks of driver/build.sh with stand-ins only: a fake archive
folder, stand-ins for curl / gpgv / apt-get / apt-cache (NFUA_SCROLL_FETCH_BIN), a stand-in signature
scheme (the stand-in gpgv accepts a block whose checksum and key id match the test keyring). No network,
no real keyring, nothing outside the work folder; driver/build.sh runs from a COPY in the work folder and
is stopped by a stand-in dpkg-deb before it would build anything.
Last line: "N passed, M failed"."""
import gzip, hashlib, json, lzma, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
PROJ = os.path.dirname(HERE)
FETCH = os.path.join(PROJ, 'driver', 'fetch.py')
BUILD = os.path.join(PROJ, 'driver', 'build.sh')
PKG, VER = 'xserver-xorg-input-libinput', '9.9.0-1test1'
passed = failed = 0


def check(name, ok, detail=''):
    global passed, failed
    if ok:
        passed += 1; print('PASS: %s' % name)
    else:
        failed += 1; print('FAIL: %s %s' % (name, str(detail)[-1500:]))
    sys.stdout.flush()


def sha(b):
    return hashlib.sha256(b).hexdigest()


CURL = r'''#!/usr/bin/python3
import os, shutil, sys
a = sys.argv[1:]
calls, mirror = %r, %r
url = a[-1]
open(calls, 'a').write('curl ' + url + '\n')
if not url.startswith('https://') or '=https' not in a or '--proto-redir' not in a:
    sys.exit(1)
dest = a[a.index('-o') + 1]
src = os.path.join(mirror, url[len('https://'):])
if not os.path.isfile(src):
    sys.stderr.write('404 ' + url + '\n'); sys.exit(22)
shutil.copyfile(src, dest)
'''

GPGV = r'''#!/usr/bin/python3
import hashlib, os, sys
a = sys.argv[1:]
calls = %r
open(calls, 'a').write('gpgv ' + ' '.join(a) + ' GNUPGHOME=' + os.environ.get('GNUPGHOME', '') + '\n')
key, out, raw = a[a.index('--keyring') + 1], a[a.index('--output') + 1], a[-1]
text = open(raw).read()
try:
    body = text.split('-----BEGIN PGP SIGNED MESSAGE-----\n\n', 1)[1].split('\n-----BEGIN PGP SIGNATURE-----\n', 1)
    content, sig = body[0] + '\n', body[1].split('\n')[0].split()
except IndexError:
    print('[GNUPG:] NODATA 1'); sys.exit(2)
keys = open(key).read().split()
if sig[0] == 'SIG' and sig[1] == hashlib.sha256(content.encode()).hexdigest() and sig[2] in keys:
    open(out, 'w').write(content)
    print('[GNUPG:] GOODSIG %%s test key' %% sig[2]); print('[GNUPG:] VALIDSIG %%s' %% sig[2]); sys.exit(0)
print('[GNUPG:] BADSIG %%s test key' %% sig[2]); sys.exit(1)
'''

APT = r'''#!/usr/bin/python3
import json, os, shutil, sys
a = sys.argv[1:]
calls, conf = %r, %r
c = json.load(open(conf))
me = os.path.basename(sys.argv[0])
open(calls, 'a').write(me + ' ' + ' '.join(a) + '\n')
if me == 'apt-cache':
    if a[0] == 'madison':
        for line in c['madison'].get(a[1], []):
            print(line)
    elif a[0] == 'show':
        print(c['show'].get(a[1], '')); sys.exit(0 if a[1] in c['show'] else 100)
    elif a[0] == 'showsrc':
        print(c['showsrc'].get(a[-1], ''))
    sys.exit(0)
if a[0] == 'indextargets':
    if '$(CREATED_BY)' in a:
        print('Packages'); print('Sources' if c['deb_src'] else 'Translations')
    else:
        for line in c['targets']:
            print(line)
    sys.exit(0)
if a[0] == 'download':
    f = c['pool'].get(a[1])
    if not f:
        sys.exit(100)
    shutil.copy(f, os.getcwd()); sys.exit(0)
if a[0] == 'source':
    if not c['deb_src']:
        sys.stderr.write('You must put some deb-src URIs in your sources list\n'); sys.exit(100)
    for f in c['source_files']:
        shutil.copy(f, os.getcwd())
    sys.exit(0)
sys.exit(2)
'''


class World:
    """A fake archive (https://archive.test/repo, suite 'testsuite', component universe) + apt stand-ins."""

    def __init__(self, base, deb_src=False):
        self.w = tempfile.mkdtemp(prefix='fetch-', dir=base)
        self.mirror = os.path.join(self.w, 'mirror')
        self.repo = os.path.join(self.mirror, 'archive.test', 'repo')
        self.bin = os.path.join(self.w, 'bin')
        self.calls = os.path.join(self.w, 'calls.txt')
        self.conf = os.path.join(self.w, 'apt.json')
        self.keyring = os.path.join(self.w, 'archive-keyring.gpg')
        open(self.keyring, 'w').write('TESTKEY1\n')
        self.dl = os.path.join(self.w, 'driver', 'dl')
        self.record = os.path.join(self.w, 'driver', 'SOURCES.sha256')
        os.makedirs(self.dl)
        os.makedirs(self.bin)
        for name, body in (('curl', CURL % (self.calls, self.mirror)), ('gpgv', GPGV % self.calls),
                           ('apt-get', APT % (self.calls, self.conf)), ('apt-cache', APT % (self.calls, self.conf))):
            p = os.path.join(self.bin, name)
            open(p, 'w').write(body)
            os.chmod(p, 0o755)
        # the source package
        self.src = {'%s_9.9.0.orig.tar.gz' % PKG: b'orig tarball bytes',
                    '%s_%s.diff.gz' % (PKG, VER): b'debian diff bytes',
                    '%s_%s.dsc' % (PKG, VER): b'dsc bytes'}
        pool = os.path.join(self.repo, 'pool/universe/x', PKG)
        os.makedirs(pool)
        for n, b in self.src.items():
            open(os.path.join(pool, n), 'wb').write(b)
        entry = ('Package: %s\nVersion: %s\nDirectory: pool/universe/x/%s\nChecksums-Sha256:\n' % (PKG, VER, PKG) +
                 ''.join(' %s %d %s\n' % (sha(b), len(b), n) for n, b in sorted(self.src.items())))
        self.entry = entry
        other = 'Package: something-else\nVersion: 1.0\nDirectory: pool/main/s/x\nChecksums-Sha256:\n aa 1 x.dsc\n'
        self.sources = (other + '\n' + entry).encode()
        self.write_index()
        # the header packages
        self.debs = {}
        debdir = os.path.join(self.w, 'apt-pool')
        os.makedirs(debdir)
        show, pool_map = {}, {}
        for name, ver in (('xserver-xorg-dev', '2:21.1.99-1'), ('libinput-dev', '1.99-1'), ('libudev-dev', '299-1')):
            fn = '%s_%s_amd64.deb' % (name, ver.replace(':', '%3a'))
            data = ('deb of %s %s' % (name, ver)).encode()
            open(os.path.join(debdir, fn), 'wb').write(data)
            self.debs[fn] = data
            show['%s=%s' % (name, ver)] = 'Package: %s\nVersion: %s\nSHA256: %s\n' % (name, ver, sha(data))
            pool_map['%s=%s' % (name, ver)] = os.path.join(debdir, fn)
        self.apt = dict(deb_src=deb_src, show=show, pool=pool_map,
                        madison={PKG: ['%s | %s | http://archive.test/repo testsuite/universe amd64 Packages' % (PKG, VER),
                                       '%s | 1.0-1 | http://archive.test/repo oldsuite/universe amd64 Packages' % PKG]},
                        targets=['http://archive.test/repo/ testsuite %s' % self.keyring,
                                 'http://archive.test/repo/ testsuite-updates %s' % self.keyring],
                        showsrc={PKG: entry}, source_files=[os.path.join(pool, n) for n in self.src])
        self.write_apt()

    def write_apt(self):
        json.dump(self.apt, open(self.conf, 'w'))

    def write_index(self, suite='testsuite', key='TESTKEY1', sources=None, tamper_sig=False, named=None):
        d = os.path.join(self.repo, 'dists', suite)
        os.makedirs(os.path.join(d, 'universe/source'), exist_ok=True)
        xz = lzma.compress(sources if sources is not None else self.sources)
        open(os.path.join(d, 'universe/source/Sources.xz'), 'wb').write(xz)
        gz = gzip.compress(self.sources)
        open(os.path.join(d, 'universe/source/Sources.gz'), 'wb').write(gz)
        listed = lzma.compress(self.sources)
        content = ('Origin: Test\nSuite: %s\nCodename: %s\nComponents: main universe\nSHA256:\n %s %d universe/source/Sources.xz\n'
                   ' %s %d universe/source/Sources.gz\n' % (named or suite, named or suite, sha(listed), len(listed), sha(gz), len(gz)))
        sig = sha(content.encode()) if not tamper_sig else '0' * 64
        open(os.path.join(d, 'InRelease'), 'w').write(
            '-----BEGIN PGP SIGNED MESSAGE-----\n\n%s-----BEGIN PGP SIGNATURE-----\nSIG %s %s\n-----END PGP SIGNATURE-----\n'
            % (content, sig, key))

    def env(self, **kw):
        e = {k: v for k, v in os.environ.items() if not k.startswith('NFUA_SCROLL_')}
        e.update(NFUA_SCROLL_FETCH_BIN=self.bin, **kw)
        return e

    def fetch(self, *debs, **kw):
        argv = [sys.executable, '-I', FETCH, self.dl, self.record, '--source', '%s=%s' % (PKG, VER)]
        for d in debs or ('xserver-xorg-dev=2:21.1.99-1', 'libinput-dev=1.99-1', 'libudev-dev=299-1'):
            argv += ['--deb', d]
        return subprocess.run(argv, env=self.env(**kw), capture_output=True, text=True, timeout=60)

    def called(self):
        try:
            return open(self.calls).read().splitlines()
        except OSError:
            return []

    def dl_state(self):
        return sorted((n, sha(open(os.path.join(self.dl, n), 'rb').read())) for n in os.listdir(self.dl))


def nothing_changed(W, before):
    return W.dl_state() == before and not os.path.exists(W.record) and not [n for n in os.listdir(W.dl) if n.startswith('.fetch-')]


def fetch_tests(work):
    # ---- HTTPS + gpgv, the good path
    W = World(work)
    r = W.fetch()
    out = r.stdout + r.stderr
    check('https: exit 0 when every file checks out', r.returncode == 0, out)
    check('https: said how (HTTPS + gpgv)', 'HTTPS + gpgv' in r.stdout, out)
    rec = open(W.record).read() if os.path.exists(W.record) else ''
    want = sorted(['%s  dl/%s' % (sha(b), n) for n, b in list(W.src.items()) + list(W.debs.items())])
    check('https: SOURCES.sha256 = the verified checksums of the source files and the header packages', sorted(rec.splitlines()) == want, rec)
    check('https: the files are in dl/ with exactly those contents', all(open(os.path.join(W.dl, n), 'rb').read() == b
                                                                           for n, b in list(W.src.items()) + list(W.debs.items())))
    curls = [c for c in W.called() if c.startswith('curl')]
    check('https: every download was https (never plain http, though apt\'s source list says http)', curls and all(c.startswith('curl https://') for c in curls), curls)
    check('https: the InRelease of the suite that serves the installed version (not the other suite)',
          any('/dists/testsuite/InRelease' in c for c in curls) and not any('oldsuite' in c for c in curls), curls)
    g = [c for c in W.called() if c.startswith('gpgv')]
    check('https: gpgv checked it against the keyring from apt\'s Signed-By, with its own empty GNUPGHOME',
          g and ('--keyring %s' % W.keyring) in g[0] and 'GNUPGHOME=' + W.dl in g[0], g)
    check('https: no temporary folder left in dl/', not [n for n in os.listdir(W.dl) if n.startswith('.fetch-')], os.listdir(W.dl))
    r = W.fetch()
    check('https: a second run finds the files already there and verified', r.returncode == 0 and 'already there, verified' in r.stdout, r.stdout)

    # ---- refusals: nothing in dl/ or the record changes
    W = World(work)
    W.write_index(tamper_sig=True)
    before = W.dl_state()
    r = W.fetch()
    check('https: a bad signature on InRelease is refused, nothing written', r.returncode == 1 and 'signature' in r.stdout and nothing_changed(W, before), r.stdout)
    check('https: ... and nothing else was downloaded after the bad signature', not any('Sources' in c or 'pool/' in c for c in W.called()), W.called())
    W = World(work)
    W.write_index(key='OTHERKEY')
    r = W.fetch()
    check('https: a signature by a key that is not in the archive keyring is refused', r.returncode == 1 and nothing_changed(W, []), r.stdout)
    W = World(work)
    W.write_index(named='othersuite')
    r = W.fetch()
    check('https: a signed InRelease of ANOTHER suite served under this suite\'s name is refused', r.returncode == 1 and 'names suite' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    W.write_index(sources=W.sources.replace(b'Package: something-else', b'Package: something-other'))
    r = W.fetch()
    check('https: a Sources index that is not the one the signed InRelease lists is refused', r.returncode == 1 and 'signed index says' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    open(os.path.join(W.repo, 'pool/universe/x', PKG, '%s_%s.diff.gz' % (PKG, VER)), 'wb').write(b'debian diff bytez')
    r = W.fetch()
    check('https: a source file changed on the server (same size) is refused by its SHA256', r.returncode == 1 and 'diff.gz' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    open(os.path.join(W.repo, 'pool/universe/x', PKG, '%s_9.9.0.orig.tar.gz' % PKG), 'ab').write(b'+')
    r = W.fetch()
    check('https: a source file of another size is refused', r.returncode == 1 and 'size' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    W.apt['madison'][PKG] = ['%s | 1.0-1 | http://archive.test/repo oldsuite/universe amd64 Packages' % PKG]
    W.write_apt()
    r = W.fetch()
    check('https: apt does not know the installed version: refused (no guessing a URL)', r.returncode == 1 and 'madison' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    W.apt['targets'] = []
    W.write_apt()
    r = W.fetch()
    check('https: no Signed-By keyring in apt\'s configuration: refused', r.returncode == 1 and 'keyring' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    r = W.fetch(NFUA_SCROLL_ARCHIVE='http://archive.test/repo', NFUA_SCROLL_KEYRING=W.keyring, NFUA_SCROLL_SUITES='testsuite')
    check('https: an http archive given by hand is refused, no download at all', r.returncode == 1 and not any(c.startswith('curl') for c in W.called()) and nothing_changed(W, []), r.stdout)
    W = World(work)
    W.apt['madison'][PKG] = ['%s | %s | ftp://archive.test/repo testsuite/universe amd64 Packages' % (PKG, VER)]
    W.write_apt()
    r = W.fetch()
    check('https: an archive that is neither http nor https in apt\'s configuration is refused', r.returncode == 1 and nothing_changed(W, []), r.stdout)
    W = World(work)
    r = W.fetch(NFUA_SCROLL_ARCHIVE='https://archive.test/repo', NFUA_SCROLL_KEYRING=W.keyring, NFUA_SCROLL_SUITES='testsuite')
    check('https: another https archive + keyring + suite by hand works', r.returncode == 0, r.stdout + r.stderr)

    # ---- header packages
    W = World(work)
    k = 'libinput-dev=1.99-1'
    open(W.apt['pool'][k], 'wb').write(b'deb of libinput-dev 1.99-X')
    r = W.fetch()
    check('debs: a header package that is not the one apt\'s signed lists name is refused', r.returncode == 1 and 'libinput-dev' in r.stdout and nothing_changed(W, []), r.stdout)
    W = World(work)
    del W.apt['show']['libudev-dev=299-1']
    W.write_apt()
    r = W.fetch()
    check('debs: a version apt\'s lists do not know is refused (no checksum to trust)', r.returncode == 1 and 'libudev-dev' in r.stdout and nothing_changed(W, []), r.stdout)

    # ---- files already in dl/
    W = World(work)
    bad = os.path.join(W.dl, '%s_%s.diff.gz' % (PKG, VER))
    open(bad, 'wb').write(b'an old unverified download')
    r = W.fetch()
    check('dl: an earlier file that differs from the verified one is replaced, and said', r.returncode == 0 and 'replaced' in r.stdout and
          open(bad, 'rb').read() == W.src['%s_%s.diff.gz' % (PKG, VER)], r.stdout)
    W = World(work)
    open(W.record, 'w').write('old record\n')
    W.write_index(tamper_sig=True)
    r = W.fetch()
    check('dl: a refused fetch leaves an existing record exactly as it was', r.returncode == 1 and open(W.record).read() == 'old record\n', r.stdout)

    # ---- the apt way (deb-src entries)
    W = World(work, deb_src=True)
    r = W.fetch()
    check('apt: with deb-src entries the source comes from apt-get source --download-only', r.returncode == 0 and 'apt-get source' in r.stdout and
          any(c.startswith('apt-get source --download-only -- %s=%s' % (PKG, VER)) for c in W.called()), r.stdout + str(W.called()))
    check('apt: no curl, no gpgv (apt checks the signature chain itself)', not any(c.startswith(('curl', 'gpgv')) for c in W.called()), W.called())
    rec = open(W.record).read() if os.path.exists(W.record) else ''
    check('apt: the same verified record', sorted(rec.splitlines()) == want, rec)
    W = World(work, deb_src=True)
    W.apt['showsrc'][PKG] = W.entry.replace(sha(b'debian diff bytes'), sha(b'something else'))
    W.write_apt()
    r = W.fetch()
    check('apt: a file that does not match apt\'s signed source index is refused', r.returncode == 1 and nothing_changed(W, []), r.stdout)
    W = World(work, deb_src=True)
    r = W.fetch(NFUA_SCROLL_FETCH='https')
    check('apt: NFUA_SCROLL_FETCH=https takes the HTTPS + gpgv way even with deb-src', r.returncode == 0 and 'HTTPS + gpgv' in r.stdout, r.stdout)
    W = World(work)
    r = W.fetch(NFUA_SCROLL_FETCH='apt')
    check('apt: NFUA_SCROLL_FETCH=apt without deb-src entries: refused with apt\'s words', r.returncode == 1 and 'deb-src' in r.stdout and nothing_changed(W, []), r.stdout)

    # ---- the code itself
    code = open(FETCH).read()
    check('fetch.py: no plain http URL anywhere in the code', 'http://' not in code.replace("'http://'", '').replace("len('http://')", ''), '')


DPKGQ = '#!/bin/sh\ncase "$3" in xserver-xorg-input-libinput) echo %s;; xserver-xorg-core) echo 2:21.1.99-1;; libinput10) echo 1.99-1;; libudev1) echo 299-1;; esac\n'


def build_tests(work):
    """driver/build.sh's input checks, run from a copy (its own folder) with a stand-in dpkg-query and a
    stand-in dpkg-deb that stops it right after the checks (nothing is built)."""
    text = open(BUILD).read()
    check('build.sh: no plain http, no curl, no "recording them now" (trust on first use) left', 'http://' not in text and 'curl' not in text
          and 'recording them now' not in text)
    W = World(work)
    d = os.path.join(W.w, 'driver')
    shutil.copy(BUILD, os.path.join(d, 'build.sh'))
    shim = os.path.join(W.w, 'shim')
    os.makedirs(shim)
    for name, body in (('dpkg-query', DPKGQ % VER), ('dpkg-deb', '#!/bin/sh\necho STOPPED-AFTER-THE-CHECKS; exit 7\n')):
        open(os.path.join(shim, name), 'w').write(body)
        os.chmod(os.path.join(shim, name), 0o755)
    for n, b in list(W.src.items()) + list(W.debs.items()):
        open(os.path.join(W.dl, n), 'wb').write(b)
    env = dict(os.environ, PATH=shim + ':/usr/bin:/bin')
    for k in [k for k in env if k.startswith('NFUA_SCROLL_')]:
        del env[k]
    run = lambda *a: subprocess.run(['bash', os.path.join(d, 'build.sh')] + list(a), env=env, capture_output=True, text=True, timeout=60)
    r = run()
    check('build.sh: inputs present but NO recorded checksum: refused (no trust on first use), says --fetch', r.returncode == 1 and '--fetch' in r.stdout
          and 'STOPPED' not in r.stdout and not os.path.exists(W.record), r.stdout + r.stderr)
    open(W.record, 'w').write(''.join('%s  dl/%s\n' % (sha(b), n) for n, b in W.src.items() if 'orig' in n or 'diff' in n))
    r = run()
    check('build.sh: the header packages not recorded: refused', r.returncode == 1 and 'no verified checksum' in r.stdout and 'STOPPED' not in r.stdout, r.stdout)
    open(W.record, 'w').write(''.join('%s  dl/%s\n' % (sha(b), n) for n, b in list(W.src.items()) + list(W.debs.items())))
    r = run()
    check('build.sh: every input recorded and matching: the checks pass (stopped by the stand-in right after)', 'STOPPED-AFTER-THE-CHECKS' in r.stdout, r.stdout + r.stderr)
    open(os.path.join(W.dl, '%s_%s.diff.gz' % (PKG, VER)), 'wb').write(b'debian diff bytez')
    r = run()
    check('build.sh: an input that does not match its record: refused', r.returncode == 1 and 'does not match' in r.stdout and 'STOPPED' not in r.stdout, r.stdout)
    # --fetch goes through fetch.py with the installed versions
    stub = os.path.join(d, 'fetch.py')
    open(stub, 'w').write('import sys\nprint("FETCH-ARGS", " ".join(sys.argv[1:]))\nsys.exit(1)\n')
    r = run('--fetch')
    check('build.sh --fetch: runs fetch.py with the source and the three header packages of the installed versions, stops when it fails',
          r.returncode == 1 and ('--source %s=%s' % (PKG, VER)) in r.stdout and '--deb xserver-xorg-dev=2:21.1.99-1' in r.stdout
          and '--deb libinput-dev=1.99-1' in r.stdout and '--deb libudev-dev=299-1' in r.stdout and 'nothing was recorded' in r.stdout
          and 'STOPPED' not in r.stdout, r.stdout + r.stderr)


def main(work):
    fetch_tests(work)
    build_tests(work)
    real = os.path.join(PROJ, 'driver', 'SOURCES.sha256')
    check('the repo\'s own driver/SOURCES.sha256 and dl/ were not touched', open(real).read() == REAL_RECORD and sorted(os.listdir(os.path.join(PROJ, 'driver', 'dl'))) == REAL_DL)
    print('%d passed, %d failed' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    REAL_RECORD = open(os.path.join(PROJ, 'driver', 'SOURCES.sha256')).read()
    REAL_DL = sorted(os.listdir(os.path.join(PROJ, 'driver', 'dl')))
    base = os.path.join(os.path.expanduser('~'), '.cache', 'nfua-scroll-test')
    os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix='fetchtest-', dir=base)
    try:
        rc = main(work)
    finally:
        if work.startswith(base + '/fetchtest-'):
            shutil.rmtree(work, ignore_errors=True)
    sys.exit(rc)
