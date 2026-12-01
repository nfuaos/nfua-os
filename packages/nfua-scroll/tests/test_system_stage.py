#!/usr/bin/env python3
"""K1/K2 packaging tests for nfua-scroll:
1. nfua_common.packaging.check_repo(ROOT): 0 problems, 0 warnings, valid postinst/prerm fragments.
2. Offline driver/build.sh with NFUA_SCROLL_DL, NFUA_SCROLL_WORK, NFUA_SCROLL_OUT and a minimal-chroot
   dpkg-query returning empty strings (version fallback from SOURCES.sha256); verifies libinput_drv.so
   is ELF x86-64 and passes nfua-scroll-driver verify.
3. install.py --system --destdir DIR (nfua_common.testing.stage): exact staged tree, 0 HOME writes,
   no scratch left behind, stage_report clean (arch=amd64, allow_warnings=False), staged CLI defaults
   (lines=3, rules=[nfua-explorer, cs2|steam_app, mpv]), --system without --destdir rejected (exit 2).
4. Wrapped packaging/postinst and packaging/prerm against a fake DPKG_ROOT + DPKG_ADMINDIR using
   real dpkg-divert: install over stock driver, idempotent reconfigure, upstream file update while
   diverted, remove/deconfigure rollback byte-for-byte, and install/remove without prior stock file.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.environ.get('NFUA_COMMON') or os.path.join(os.path.dirname(ROOT), 'nfua-common')
if LIB and LIB not in sys.path:
    sys.path.insert(0, LIB)

from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = 'nfua-scroll'
LIBDIR = '/usr/lib/nfua/' + APP
AUTO = '/etc/xdg/xdg-nfua/autostart/%s-watch.desktop' % APP
DRV_MOD = '/usr/lib/xorg/modules/input/libinput_drv.so'
DRV_DIV = DRV_MOD + '.nfua-orig'
PKG_DRV = LIBDIR + '/libinput_drv.so'
TOOL = os.path.join(ROOT, 'system', 'nfua-scroll-driver')


def keys(text):
    return dict(line.split('=', 1) for line in text.splitlines() if '=' in line)


def test_packaging_metadata(t):
    rep = packaging.check_repo(ROOT)
    t.eq(rep.get('problems'), [], 'packaging/package.toml has 0 problems')
    t.eq(rep.get('warnings'), [], 'packaging/package.toml has 0 warnings')
    t.eq(sorted(rep.get('scripts') or []), ['postinst', 'prerm'], 'postinst and prerm maintainer fragments present')
    pkg = rep['data'].get('package', rep['data'])
    t.eq(pkg.get('name'), APP, 'package name is nfua-scroll')
    t.eq(pkg.get('architecture'), 'amd64', 'architecture is amd64')
    t.ok({'python3', 'python3-nfua-common', 'xserver-xorg-input-libinput', 'xorg-input-abi-24',
          'libinput10', 'libx11-6', 'libxi6', 'libc6'}
         <= set(pkg.get('depends', [])), 'runtime Depends include Python, nfua_common, Xorg input and C libs',
         pkg.get('depends'))
    for script_name in ('postinst', 'prerm'):
        path = os.path.join(ROOT, 'packaging', script_name)
        frag = open(path).read()
        t.ok(not frag.startswith('#!'), '%s has no #! shebang line' % script_name)
        t.ok('exit ' not in frag, '%s has no top-level exit' % script_name)
        r = subprocess.run(['sh', '-n', '-c', frag], capture_output=True, text=True)
        t.eq(r.returncode, 0, '%s passes sh -n syntax check' % script_name, r.stderr)


def _export_clean_driver(dst_driver):
    """Create a clean archive-like driver/ directory with NO .deb files or build outputs."""
    src_driver = os.path.join(ROOT, 'driver')
    if os.path.exists(os.path.join(ROOT, '.git')):
        st = subprocess.run(['git', '-C', ROOT, 'status', '--porcelain', '--', 'driver'],
                            capture_output=True, text=True)
        if st.returncode == 0 and not st.stdout.strip():
            os.makedirs(os.path.dirname(dst_driver), exist_ok=True)
            arc = subprocess.Popen(['git', '-C', ROOT, 'archive', '--format=tar', 'HEAD', 'driver'],
                                   stdout=subprocess.PIPE)
            tar = subprocess.run(['tar', '-x', '-C', os.path.dirname(dst_driver)], stdin=arc.stdout)
            arc.stdout.close()
            if arc.wait() == 0 and tar.returncode == 0:
                return
    os.makedirs(os.path.join(dst_driver, 'dl'), exist_ok=True)
    for name in ('build.sh', 'fetch.py', 'scroll-wheel-factor.patch', 'test-wheel.c', 'SOURCES.sha256'):
        shutil.copy2(os.path.join(src_driver, name), os.path.join(dst_driver, name))
    for name in os.listdir(os.path.join(src_driver, 'dl')):
        if not name.endswith('.deb'):
            shutil.copy2(os.path.join(src_driver, 'dl', name), os.path.join(dst_driver, 'dl', name))


def test_offline_driver_build(t):
    """Build driver from an archive-clean export (no .deb files in $SRC/driver/dl) using NFUA_SCROLL_DL
    -> main repo driver/dl, separate NFUA_SCROLL_OUT != NFUA_SCROLL_WORK/out, poisoned $SRC/driver/out,
    and a stand-in dpkg-query returning mismatched version '9.9.9-different'."""
    with tempfile.TemporaryDirectory(prefix='nfua-scroll-dlbuild.') as tmp:
        src_export = os.path.join(tmp, 'src-export')
        src_driver = os.path.join(src_export, 'driver')
        _export_clean_driver(src_driver)
        dl_files = os.listdir(os.path.join(src_driver, 'dl'))
        t.ok(not any(n.endswith('.deb') for n in dl_files),
             'exported source tree contains no .deb files', dl_files)

        # Put a poison stale header under $src_driver/out to verify -I"$OUT" never picks it up
        stale_out = os.path.join(src_driver, 'out')
        os.makedirs(stale_out, exist_ok=True)
        open(os.path.join(stale_out, 'scale_wheel_value.inc'), 'w').write('#error STALE D/out INCLUDED\n')

        work = os.path.join(tmp, 'work-dir')
        out = os.path.join(tmp, 'custom-out')  # deliberately != work/out
        fakebin = os.path.join(tmp, 'bin')
        os.makedirs(fakebin)
        # Stand-in dpkg-query returns a DIFFERENT version than SOURCES.sha256
        dq = os.path.join(fakebin, 'dpkg-query')
        with open(dq, 'w') as f:
            f.write('#!/bin/sh\necho "9.9.9-different"\n')
        os.chmod(dq, 0o755)
        env = dict(os.environ, PATH=fakebin + ':' + os.environ.get('PATH', '/usr/bin:/bin'),
                   NFUA_SCROLL_DL=os.path.join(ROOT, 'driver', 'dl'),
                   NFUA_SCROLL_WORK=work, NFUA_SCROLL_OUT=out)
        r = subprocess.run(['bash', os.path.join(src_driver, 'build.sh')],
                           cwd=src_driver, env=env, capture_output=True, text=True, timeout=180)
        built = os.path.join(out, 'libinput_drv.so')
        info = os.path.join(out, 'build-info.json')
        t.eq(r.returncode, 0, 'clean export build with NFUA_SCROLL_DL, out!=work/out, mismatched dpkg-query succeeds',
             (r.stdout + r.stderr)[-500:])
        t.ok(os.path.isfile(built) and os.path.isfile(info) and os.path.isfile(os.path.join(out, 'test-wheel')),
             'libinput_drv.so, build-info.json, and test-wheel written to NFUA_SCROLL_OUT')
        t.ok(not os.path.exists(os.path.join(work, 'out')), 'nothing written to $NFUA_SCROLL_WORK/out')
        t.ok(not any(n.endswith('.deb') for n in os.listdir(os.path.join(src_driver, 'dl'))),
             'exported $SRC/driver/dl still contains no .deb files after build')
        if os.path.isfile(info):
            meta = json.load(open(info))
            t.ok('9.9.9-different' not in json.dumps(meta) and meta.get('driver_version') == '1.5.0-1build1',
                 'build-info.json strictly uses SOURCES.sha256 versions instead of mismatched dpkg-query', meta)
        if os.path.isfile(built):
            finfo = subprocess.run(['file', '-b', built], capture_output=True, text=True).stdout.strip()
            t.ok('ELF 64-bit LSB shared object' in finfo and 'x86-64' in finfo,
                 'built libinput_drv.so is ELF 64-bit LSB x86-64 shared object', finfo)
            vr = subprocess.run(['/usr/bin/python3', '-I', TOOL, 'verify', built, info],
                                capture_output=True, text=True, timeout=30)
            t.eq(vr.returncode, 0, 'nfua-scroll-driver verify accepts offline-built driver', vr.stdout + vr.stderr)


def test_system_stage(t):
    install_py = os.path.join(ROOT, 'install.py')
    r0 = subprocess.run(['/usr/bin/python3', '-I', '-B', install_py, '--system'],
                        env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'NFUA_COMMON': LIB},
                        capture_output=True, text=True, timeout=30)
    t.eq(r0.returncode, 2, 'install.py --system without --destdir refuses cleanly (exit 2)', r0.stdout + r0.stderr)

    must = [
        '/usr/bin/' + APP,
        '/usr/bin/' + APP + '-watch',
        AUTO,
        LIBDIR + '/' + APP,
        LIBDIR + '/' + APP + '-watch',
        LIBDIR + '/selftest.py',
        LIBDIR + '/system/nfua-scroll-driver',
        LIBDIR + '/libinput_drv.so',
        LIBDIR + '/LICENSE',
        LIBDIR + '/driver/LICENSE',
    ]
    run = stage.run(install_py, timeout=600)
    try:
        rep = stage.check(t, run, arch='amd64', must=must, autostart=[APP + '-watch'], allow_warnings=False)
        d = run.dest
        t.eq(sorted(run.staged), sorted(must), 'staged tree contains exact expected paths only')
        t.ok(not os.path.exists(os.path.join(d, '.nfua-build')), 'no .nfua-build scratch dir left in DESTDIR')
        t.eq(sorted(rep.get('elf') or []), sorted([LIBDIR + '/nfua-scroll-watch', LIBDIR + '/libinput_drv.so']),
             'staged ELFs are nfua-scroll-watch and libinput_drv.so')
        for elf_rel in (LIBDIR + '/nfua-scroll-watch', LIBDIR + '/libinput_drv.so'):
            finfo = subprocess.run(['file', '-b', d + elf_rel], capture_output=True, text=True).stdout.strip()
            t.ok('ELF 64-bit LSB' in finfo and 'x86-64' in finfo, '%s is ELF x86-64' % elf_rel, finfo)

        # Wrapper scripts & desktop entry
        t.eq(open(d + '/usr/bin/' + APP).read(), '#!/bin/sh\nexec /usr/bin/python3 %s/%s "$@"\n' % (LIBDIR, APP),
             '/usr/bin/nfua-scroll launcher runs staged script')
        t.eq(open(d + '/usr/bin/' + APP + '-watch').read(), '#!/bin/sh\nexec %s/%s-watch "$@"\n' % (LIBDIR, APP),
             '/usr/bin/nfua-scroll-watch launcher runs staged C helper')
        desk = keys(open(d + AUTO).read())
        t.eq((desk.get('Exec'), desk.get('OnlyShowIn'), desk.get('NoDisplay')),
             ('nfua-scroll-watch', 'XFCE;', 'true'), 'autostart entry has NFUA session keys and Exec')

        # Staged driver ABI / symbol / patch property sanity
        drv = d + LIBDIR + '/libinput_drv.so'
        syms = subprocess.run(['nm', '-D', '--defined-only', drv], capture_output=True, text=True).stdout
        raw_drv = open(drv, 'rb').read()
        t.ok('libinputModuleData' in syms and b'X.Org XInput driver' in raw_drv and
             b'libinput Scroll Wheel Factor' in raw_drv,
             'staged libinput_drv.so exports Xorg input module data and wheel factor property')

        # Staged CLI sanity (fresh temp XDG_CONFIG_HOME, never touches real HOME)
        staged_cli = d + LIBDIR + '/' + APP
        with tempfile.TemporaryDirectory(prefix='nfua-scroll-cli.') as cli_tmp:
            cli_env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': cli_tmp,
                       'XDG_CONFIG_HOME': os.path.join(cli_tmp, '.config'),
                       'XDG_RUNTIME_DIR': cli_tmp, 'NFUA_COMMON': LIB}
            gl = subprocess.run(['/usr/bin/python3', staged_cli, '--get', 'lines'], env=cli_env,
                                capture_output=True, text=True, timeout=15)
            t.eq((gl.returncode, gl.stdout.strip()), (0, '3'), 'staged CLI default --get lines == 3', gl.stderr)
            rl = subprocess.run(['/usr/bin/python3', staged_cli, '--rules'], env=cli_env,
                                capture_output=True, text=True, timeout=15)
            rules = json.loads(rl.stdout) if rl.returncode == 0 else []
            t.eq([x.get('match') for x in rules], ['^nfua-explorer$', 'cs2|steam_app', 'mpv'],
                 'staged CLI default rules have clean nfua-explorer rule', rl.stdout + rl.stderr)
    finally:
        run.cleanup()


def test_dpkg_divert_maintainer_scripts(t):
    """Exercise packaging/postinst and packaging/prerm with real dpkg-divert inside fake DPKG_ROOT."""
    postinst_frag = open(os.path.join(ROOT, 'packaging', 'postinst')).read()
    prerm_frag = open(os.path.join(ROOT, 'packaging', 'prerm')).read()
    stock_bytes = b'STOCK-XORG-LIBINPUT-DRIVER-V1\n'
    stock_v2 = b'STOCK-XORG-LIBINPUT-DRIVER-V2\n'
    patched_bytes = b'PATCHED-NFUA-LIBINPUT-DRIVER\n'

    with tempfile.TemporaryDirectory(prefix='nfua-scroll-divert.') as root:
        admin = os.path.join(root, 'var', 'lib', 'dpkg')
        os.makedirs(admin)
        open(os.path.join(admin, 'diversions'), 'w').close()
        postinst = os.path.join(root, 'postinst.sh')
        prerm = os.path.join(root, 'prerm.sh')
        open(postinst, 'w').write('#!/bin/sh\nset -e\n' + postinst_frag)
        open(prerm, 'w').write('#!/bin/sh\nset -e\n' + prerm_frag)
        env = {'PATH': os.environ.get('PATH', '/usr/sbin:/usr/bin:/sbin:/bin'),
               'DPKG_ROOT': root, 'DPKG_ADMINDIR': admin, 'LANG': 'C.UTF-8'}

        mod = root + DRV_MOD
        div = root + DRV_DIV
        pkg = root + PKG_DRV
        os.makedirs(os.path.dirname(mod))
        os.makedirs(os.path.dirname(pkg))
        open(mod, 'wb').write(stock_bytes)
        open(pkg, 'wb').write(patched_bytes)

        # Non-action maintainer states are no-ops
        for act in ('abort-upgrade', 'abort-remove', 'abort-deconfigure'):
            r = subprocess.run(['/bin/sh', postinst, act], env=env, capture_output=True, text=True)
            t.eq(r.returncode, 0, 'postinst %s succeeds as no-op' % act, r.stderr)
        t.ok(not os.path.islink(mod) and open(mod, 'rb').read() == stock_bytes, 'postinst non-configure leaves stock intact')

        # 1. postinst configure diverts stock driver and symlinks our patched build
        r = subprocess.run(['/bin/sh', postinst, 'configure'], env=env, capture_output=True, text=True)
        t.eq(r.returncode, 0, 'postinst configure exits 0', r.stdout + r.stderr)
        lp = subprocess.run(['dpkg-divert', '--listpackage', DRV_MOD], env=env, capture_output=True, text=True).stdout.strip()
        t.eq(lp, APP, 'dpkg-divert registers package nfua-scroll for libinput_drv.so')
        t.ok(os.path.islink(mod) and os.readlink(mod) == PKG_DRV, 'libinput_drv.so symlinks to /usr/lib/nfua/nfua-scroll/libinput_drv.so')
        t.ok(os.path.isfile(div) and not os.path.islink(div) and open(div, 'rb').read() == stock_bytes,
             'original stock driver preserved intact at .nfua-orig')

        # 2. Idempotent reconfigure / package upgrade
        r = subprocess.run(['/bin/sh', postinst, 'configure', '0.1'], env=env, capture_output=True, text=True)
        t.eq(r.returncode, 0, 'postinst configure is idempotent on upgrade', r.stdout + r.stderr)
        t.ok(os.path.islink(mod) and open(div, 'rb').read() == stock_bytes, 'idempotent reconfigure keeps symlink and original stock')

        # 3. Simulated distribution xserver-xorg-input-libinput update writes to --truename
        truename = subprocess.run(['dpkg-divert', '--truename', DRV_MOD], env=env, capture_output=True, text=True).stdout.strip()
        t.eq(truename, DRV_DIV, 'dpkg-divert --truename points to .nfua-orig')
        open(root + truename, 'wb').write(stock_v2)
        t.ok(os.path.islink(mod) and os.readlink(mod) == PKG_DRV, 'distribution update leaves patched symlink untouched')

        # 4. prerm upgrade should keep diversion intact; prerm remove restores exact diverted driver
        ru = subprocess.run(['/bin/sh', prerm, 'upgrade', '0.2'], env=env, capture_output=True, text=True)
        t.eq(ru.returncode, 0, 'prerm upgrade succeeds cleanly')
        t.ok(os.path.islink(mod) and os.path.isfile(div), 'prerm upgrade preserves active diversion')

        rr = subprocess.run(['/bin/sh', prerm, 'remove'], env=env, capture_output=True, text=True)
        t.eq(rr.returncode, 0, 'prerm remove exits 0', rr.stdout + rr.stderr)
        lp_after = subprocess.run(['dpkg-divert', '--listpackage', DRV_MOD], env=env, capture_output=True, text=True).stdout.strip()
        t.eq(lp_after, '', 'dpkg-divert entry removed cleanly on prerm remove')
        t.ok(not os.path.islink(mod) and os.path.isfile(mod) and open(mod, 'rb').read() == stock_v2 and not os.path.lexists(div),
             'stock driver (v2) restored to original path and .nfua-orig removed')

        # 5. prerm deconfigure restores cleanly after fresh configure
        open(mod, 'wb').write(stock_bytes)
        subprocess.run(['/bin/sh', postinst, 'configure'], env=env, check=True)
        rd = subprocess.run(['/bin/sh', prerm, 'deconfigure'], env=env, capture_output=True, text=True)
        t.eq(rd.returncode, 0, 'prerm deconfigure exits 0', rd.stdout + rd.stderr)
        t.ok(not os.path.islink(mod) and open(mod, 'rb').read() == stock_bytes and not os.path.lexists(div),
             'prerm deconfigure restores original driver')

        # 6. Install + remove when no stock driver file exists yet
        os.unlink(mod)
        r_no_stock = subprocess.run(['/bin/sh', postinst, 'configure'], env=env, capture_output=True, text=True)
        t.eq(r_no_stock.returncode, 0, 'postinst configure succeeds even before stock file exists', r_no_stock.stderr)
        t.ok(os.path.islink(mod), 'symlink placed when no prior stock file existed')
        r_rm_no_stock = subprocess.run(['/bin/sh', prerm, 'remove'], env=env, capture_output=True, text=True)
        t.eq(r_rm_no_stock.returncode, 0, 'prerm remove succeeds cleanly when no .nfua-orig existed', r_rm_no_stock.stderr)
        t.ok(not os.path.lexists(mod), 'symlink cleanly removed')


def main():
    t = Checks('system stage')
    t.section(lambda: test_packaging_metadata(t), 'packaging metadata')
    t.section(lambda: test_offline_driver_build(t), 'offline driver build')
    t.section(lambda: test_system_stage(t), 'system stage')
    t.section(lambda: test_dpkg_divert_maintainer_scripts(t), 'dpkg-divert maintainer scripts')
    return t.finish()


if __name__ == '__main__':
    sys.exit(main())
