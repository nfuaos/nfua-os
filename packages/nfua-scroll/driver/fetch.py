#!/usr/bin/python3 -I
"""Signature-verified download of the driver build's inputs (driver/build.sh --fetch). Nothing is trusted
on first use and nothing travels over plain HTTP:

  the driver SOURCE package (.dsc, orig tarball, Debian diff), by one of two ways:
    apt    when apt has deb-src entries: `apt-get source --download-only PKG=VER` (apt checks every file
           against its signature-checked Sources index), then each file again against that same index
           (`apt-cache showsrc`);
    https  otherwise: the InRelease file of the suite that serves the installed binary package (taken from
           apt's own configuration: `apt-cache madison`, the keyring from its Signed-By), fetched over
           HTTPS only and checked with gpgv against that archive keyring; the suite's
           <component>/source/Sources.xz by the SHA256 in the signed text; the package's files by the
           SHA256 and size in its Sources entry. A suite whose signed text names another suite is refused.
  the header packages (.deb): `apt-get download NAME=VER` and each file against the SHA256 that apt's
    signature-checked package lists give for exactly that version (`apt-cache show`).

Only when EVERY file passed does anything move into DL_DIR (a file there that differs from the verified
one is replaced, and said so) and RECORD (SOURCES.sha256) is written with the verified checksums. Any
failure: exit 1, DL_DIR and RECORD untouched. Downloads go to a fresh folder inside DL_DIR first.

    fetch.py DL_DIR RECORD --source PKG=VER [--deb NAME=VER ...]

Settings (any user; for another archive or the tests): NFUA_SCROLL_FETCH=auto|apt|https (auto: apt when
deb-src entries exist), NFUA_SCROLL_ARCHIVE (https base URL), NFUA_SCROLL_SUITES (comma list, with
NFUA_SCROLL_ARCHIVE), NFUA_SCROLL_KEYRING (keyring file), NFUA_SCROLL_FETCH_BIN (a folder of stand-ins for
curl / gpgv / apt-get / apt-cache: tests only)."""
import gzip, hashlib, lzma, os, shutil, subprocess, sys, tempfile

BIN = os.environ.get('NFUA_SCROLL_FETCH_BIN', '')
TIMEOUT = 300


class Refused(Exception):
    pass


def tool(name):
    return os.path.join(BIN, name) if BIN else '/usr/bin/' + name


def run(argv, cwd=None, env=None):
    try:
        return subprocess.run([tool(argv[0])] + argv[1:], cwd=cwd, env=env, capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused('%s failed: %s' % (argv[0], e))


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def https(url):
    """The https form of an archive URL from apt's configuration; anything else is refused."""
    if url.startswith('http://'):
        url = 'https://' + url[len('http://'):]
    if not url.startswith('https://'):
        raise Refused('not an https URL: %s' % url)
    return url.rstrip('/')


def download(url, dest):
    if not url.startswith('https://'):
        raise Refused('refused to fetch %s: HTTPS only' % url)
    r = run(['curl', '-fsS', '--proto', '=https', '--proto-redir', '=https', '--tlsv1.2', '-m', str(TIMEOUT),
             '-o', dest, url])
    if r.returncode != 0 or not os.path.isfile(dest):
        raise Refused('download failed: %s (%s)' % (url, r.stderr.decode(errors='replace').strip()[:200]))


def stanzas(text):
    """Debian control paragraphs -> list of {field: value} (continuation lines joined with newlines)."""
    out, cur, key = [], {}, None
    for line in text.split('\n'):
        if not line.strip():
            if cur:
                out.append(cur)
            cur, key = {}, None
        elif line[0] in ' \t' and key:
            cur[key] += '\n' + line.strip()
        elif ':' in line:
            key, _, val = line.partition(':')
            key = key.strip()
            cur[key] = val.strip()
    if cur:
        out.append(cur)
    return out


def checksums(field):
    """A Checksums-Sha256 / SHA256 field -> {name: (sha256, size)}."""
    res = {}
    for line in field.split('\n'):
        f = line.split()
        if len(f) == 3:
            res[f[2]] = (f[0].lower(), int(f[1]))
    return res


def check_file(path, want_sha, want_size=None):
    if want_size is not None and os.path.getsize(path) != want_size:
        raise Refused('%s: size %d, the signed index says %d' % (os.path.basename(path), os.path.getsize(path), want_size))
    got = sha256(path)
    if got != want_sha:
        raise Refused('%s: SHA256 %s, the signed index says %s' % (os.path.basename(path), got, want_sha))
    return got


# ---------------------------------------------------------------- the source package

def deb_src_configured():
    r = run(['apt-get', 'indextargets', '--format', '$(CREATED_BY)'])
    return r.returncode == 0 and b'Sources' in r.stdout.split()


def source_by_apt(pkg, ver, tmp):
    r = run(['apt-get', 'source', '--download-only', '--', '%s=%s' % (pkg, ver)], cwd=tmp)
    if r.returncode != 0:
        raise Refused('apt-get source %s=%s failed: %s' % (pkg, ver, r.stderr.decode(errors='replace').strip()[-300:]))
    r = run(['apt-cache', 'showsrc', '--only-source', pkg])
    entry = [s for s in stanzas(r.stdout.decode(errors='replace')) if s.get('Package') == pkg and s.get('Version') == ver]
    if r.returncode != 0 or not entry:
        raise Refused("apt's source index has no %s %s" % (pkg, ver))
    files = checksums(entry[0].get('Checksums-Sha256', ''))
    if not files:
        raise Refused('the source index entry of %s %s has no SHA256 checksums' % (pkg, ver))
    for name, (h, size) in files.items():
        if not os.path.isfile(os.path.join(tmp, name)):
            raise Refused('apt-get source did not fetch %s' % name)
        check_file(os.path.join(tmp, name), h, size)
    return files


def apt_origins(pkg, ver):
    """[(https base, suite, component, keyring)] of the suites that serve binary package `pkg` `ver`."""
    if os.environ.get('NFUA_SCROLL_ARCHIVE'):
        base = https(os.environ['NFUA_SCROLL_ARCHIVE'])
        if not os.environ['NFUA_SCROLL_ARCHIVE'].startswith('https://'):
            raise Refused('NFUA_SCROLL_ARCHIVE must be an https URL')
        key = os.environ.get('NFUA_SCROLL_KEYRING', '')
        if not key:
            raise Refused('NFUA_SCROLL_ARCHIVE needs NFUA_SCROLL_KEYRING (the archive keyring file)')
        suites = [s for s in os.environ.get('NFUA_SCROLL_SUITES', '').split(',') if s]
        if not suites:
            raise Refused('NFUA_SCROLL_ARCHIVE needs NFUA_SCROLL_SUITES')
        return [(base, s, '', key) for s in suites]
    r = run(['apt-cache', 'madison', pkg])
    seen = []
    for line in r.stdout.decode(errors='replace').splitlines():
        f = [x.strip() for x in line.split('|')]
        if len(f) < 3 or f[0] != pkg or f[1] != ver:
            continue
        where = f[2].split()
        if len(where) < 2 or '/' not in where[1]:
            continue
        uri, (suite, comp) = where[0], where[1].split('/', 1)
        key = os.environ.get('NFUA_SCROLL_KEYRING', '') or signed_by(uri, suite)
        seen.append((https(uri), suite, comp, key))
    if not seen:
        raise Refused("apt does not know where %s %s comes from (apt-cache madison)" % (pkg, ver))
    return seen


def signed_by(uri, suite):
    r = run(['apt-get', 'indextargets', '--format', '$(REPO_URI) $(RELEASE) $(SIGNED_BY)', 'Created-By: Packages'])
    want = uri.rstrip('/')
    for line in r.stdout.decode(errors='replace').splitlines():
        f = line.split(None, 2)
        if len(f) == 3 and f[0].rstrip('/') == want and f[1] == suite:
            for k in f[2].split(','):
                k = k.strip()
                if k.startswith('/') and os.path.isfile(k):
                    return k
    raise Refused('no keyring file for %s %s in apt\'s configuration (Signed-By); set NFUA_SCROLL_KEYRING' % (uri, suite))


def verified_release(base, suite, key, tmp):
    """The signed text of <base>/dists/<suite>/InRelease, checked with gpgv against `key`."""
    raw = os.path.join(tmp, 'InRelease-' + suite)
    download('%s/dists/%s/InRelease' % (base, suite), raw)
    home = tempfile.mkdtemp(prefix='gnupg-', dir=tmp)
    out = os.path.join(tmp, 'InRelease-%s.signed' % suite)
    r = run(['gpgv', '--status-fd', '1', '--keyring', key, '--output', out, raw], env=dict(os.environ, GNUPGHOME=home))
    if r.returncode != 0 or b'[GNUPG:] VALIDSIG' not in r.stdout or not os.path.isfile(out):
        raise Refused('the signature of %s/dists/%s/InRelease does not check out against %s' % (base, suite, key))
    info = stanzas(open(out, encoding='utf-8', errors='replace').read())
    if not info or suite not in (info[0].get('Suite'), info[0].get('Codename')):
        raise Refused('the signed InRelease of %s names suite %r, not %r' % (base, info and info[0].get('Suite'), suite))
    return info[0]


def source_by_https(pkg, ver, tmp):
    problems = []
    for base, suite, comp, key in apt_origins(pkg, ver):
        try:
            rel = verified_release(base, suite, key, tmp)
        except Refused as e:
            problems.append(str(e))
            continue
        listed = checksums(rel.get('SHA256', ''))
        comps = [comp] if comp else rel.get('Components', '').split()
        for c in comps:
            for name, unpack in (('%s/source/Sources.xz' % c, lzma.decompress), ('%s/source/Sources.gz' % c, gzip.decompress)):
                if name not in listed:
                    continue
                path = os.path.join(tmp, '%s-%s' % (suite, name.replace('/', '_')))
                download('%s/dists/%s/%s' % (base, suite, name), path)
                check_file(path, *listed[name])
                text = unpack(open(path, 'rb').read()).decode('utf-8', errors='replace')
                entry = [s for s in stanzas(text) if s.get('Package') == pkg and s.get('Version') == ver]
                if not entry:
                    break
                files = checksums(entry[0].get('Checksums-Sha256', ''))
                where = entry[0].get('Directory', '')
                if not files or not where or where.startswith('/') or '..' in where.split('/'):
                    raise Refused('the Sources entry of %s %s has no usable checksums / directory' % (pkg, ver))
                for fname, (h, size) in files.items():
                    if '/' in fname or fname.startswith('.'):
                        raise Refused('odd file name in the Sources entry: %r' % fname)
                    dest = os.path.join(tmp, fname)
                    download('%s/%s/%s' % (base, where, fname), dest)
                    check_file(dest, h, size)
                return files
        problems.append('%s %s is not in the signed source index of %s %s' % (pkg, ver, base, suite))
    raise Refused('; '.join(problems) or 'no archive to fetch %s %s from' % (pkg, ver))


# ---------------------------------------------------------------- the header packages

def debs(specs, tmp):
    files = {}
    for spec in specs:
        name, _, ver = spec.partition('=')
        r = run(['apt-cache', 'show', '%s=%s' % (name, ver)])
        want = set(s.get('SHA256', '').lower() for s in stanzas(r.stdout.decode(errors='replace'))
                   if s.get('Package') == name and s.get('Version') == ver and s.get('SHA256'))
        if r.returncode != 0 or not want:
            raise Refused("apt's package lists have no SHA256 for %s %s (run: sudo apt update)" % (name, ver))
        d = tempfile.mkdtemp(prefix='deb-', dir=tmp)
        r = run(['apt-get', 'download', '%s=%s' % (name, ver)], cwd=d)
        got = [f for f in os.listdir(d) if f.endswith('.deb')]
        if r.returncode != 0 or len(got) != 1:
            raise Refused('apt-get download %s=%s failed: %s' % (name, ver, r.stderr.decode(errors='replace').strip()[-300:]))
        h = sha256(os.path.join(d, got[0]))
        if h not in want:
            raise Refused('%s: SHA256 %s, apt\'s signed package list says %s' % (got[0], h, ', '.join(sorted(want))))
        os.replace(os.path.join(d, got[0]), os.path.join(tmp, got[0]))
        files[got[0]] = (h, None)
    return files


def main(argv):
    if len(argv) < 4 or argv[2] != '--source':
        print(__doc__.strip())
        return 2
    dl, record, source = os.path.abspath(argv[0]), os.path.abspath(argv[1]), argv[3]
    rest = argv[4:]
    if len(rest) % 2 or any(rest[i] != '--deb' for i in range(0, len(rest), 2)):
        print('usage: fetch.py DL_DIR RECORD --source PKG=VER [--deb NAME=VER ...]')
        return 2
    pkg, _, ver = source.partition('=')
    how = os.environ.get('NFUA_SCROLL_FETCH', 'auto')
    os.makedirs(dl, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='.fetch-', dir=dl)
    try:
        return fetch_into(dl, record, pkg, ver, how, rest[1::2], tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fetch_into(dl, record, pkg, ver, how, deb_specs, tmp):
    try:
        if how == 'auto':
            how = 'apt' if deb_src_configured() else 'https'
        if how not in ('apt', 'https'):
            raise Refused('NFUA_SCROLL_FETCH must be auto, apt or https')
        print('fetch: %s %s by %s (signature-checked)' % (pkg, ver, 'apt-get source' if how == 'apt' else 'HTTPS + gpgv'))
        files = (source_by_apt if how == 'apt' else source_by_https)(pkg, ver, tmp)
        files.update(debs(deb_specs, tmp))
    except Refused as e:
        print('fetch: REFUSED: %s. Nothing was changed in %s or %s.' % (e, dl, record))
        return 1
    rel = os.path.relpath(dl, os.path.dirname(record))
    lines = []
    for name in sorted(files):
        src, dst = os.path.join(tmp, name), os.path.join(dl, name)
        h = files[name][0]
        if os.path.isfile(dst) and not os.path.islink(dst) and sha256(dst) == h:
            print('ok  %s (already there, verified)' % name)
        else:
            if os.path.lexists(dst):
                print('!!  %s in %s differed from the verified file: replaced' % (name, rel))
            os.replace(src, dst)
            print('ok  %s (fetched, verified)' % name)
        lines.append('%s  %s/%s\n' % (h, rel, name))
    with open(record + '.tmp', 'w') as f:
        f.writelines(lines)
    os.replace(record + '.tmp', record)
    print('fetch: %d verified checksums recorded in %s' % (len(lines), os.path.basename(record)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
