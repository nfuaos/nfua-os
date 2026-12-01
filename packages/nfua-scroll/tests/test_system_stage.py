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
PKG_INFO = LIBDIR + '/build-info.json'
PKG_TOOL = LIBDIR + '/system/nfua-scroll-driver'
TOOL = os.path.join(ROOT, 'system', 'nfua-scroll-driver')
BUILT = os.path.join(ROOT, 'driver', 'out', 'libinput_drv.so')
INFO = os.path.join(ROOT, 'driver', 'out', 'build-info.json')


def keys(text):
    return dict(line.split('=', 1) for line in text.splitlines() if '=' in line)


def test_packaging_metadata(t):
    rep = packaging.check_repo(ROOT)
    t.eq(rep.get('problems'), [], 'packaging/package.toml has 0 problems')
    t.eq(rep.get('warnings'), [], 'packaging/package.toml has 0 warnings')
    t.eq(sorted(rep.get('scripts') or []), ['postinst', 'postrm', 'preinst', 'triggers'], 'preinst, postinst, postrm, and triggers files present')
    t.ok(not os.path.exists(os.path.join(ROOT, 'packaging', 'prerm')), 'obsolete packaging/prerm removed')
    trig_path = os.path.join(ROOT, 'packaging', 'triggers')
    t.ok(os.path.isfile(trig_path), 'packaging/triggers present')
    trig_lines = [l.strip() for l in open(trig_path).read().splitlines() if l.strip() and not l.strip().startswith('#')]
    t.ok('interest-noawait /usr/lib/xorg/modules/input' in trig_lines and
         'interest-noawait /usr/lib/xorg/modules' in trig_lines and
         'interest-noawait /usr/lib/x86_64-linux-gnu/libinput.so.10' in trig_lines,
         'packaging/triggers watches Xorg input modules and libinput10 with interest-noawait', trig_lines)
    pkg = rep['data'].get('package', rep['data'])
    t.eq(pkg.get('name'), APP, 'package name is nfua-scroll')
    t.eq(pkg.get('architecture'), 'amd64', 'architecture is amd64')
    t.ok({'python3', 'python3-nfua-common', 'xserver-xorg-input-libinput', 'xorg-input-abi-24',
          'libinput10', 'libx11-6', 'libxi6', 'libc6'}
         <= set(pkg.get('depends', [])), 'runtime Depends include Python, nfua_common, Xorg input and C libs',
         pkg.get('depends'))
    for script_name in ('preinst', 'postinst', 'postrm'):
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
        LIBDIR + '/build-info.json',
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


def _real_stock_bytes():
    try:
        st = json.load(open('/var/lib/nfua-scroll/state.json'))
        if os.path.exists(st['stock_copy']):
            return open(st['stock_copy'], 'rb').read()
    except (OSError, ValueError, KeyError):
        pass
    return open(DRV_MOD, 'rb').read()


def _write_dpkg_status(admin, vers):
    with open(os.path.join(admin, 'status'), 'w') as f:
        for pkg, ver in vers.items():
            f.write('Package: %s\nStatus: install ok installed\nArchitecture: amd64\nVersion: %s\n'
                    'Maintainer: Test <test@example.invalid>\nDescription: test stub\n\n' % (pkg, ver))


def test_dpkg_divert_maintainer_scripts(t):
    """Exercise packaging/preinst, postinst, postrm with real dpkg-divert, DPKG_ROOT, and verify fallback."""
    preinst_frag = open(os.path.join(ROOT, 'packaging', 'preinst')).read()
    postinst_frag = open(os.path.join(ROOT, 'packaging', 'postinst')).read()
    postrm_frag = open(os.path.join(ROOT, 'packaging', 'postrm')).read()
    stock_bytes = _real_stock_bytes()
    stock_v2 = b'STOCK-XORG-LIBINPUT-DRIVER-V2\n'
    patched_bytes = open(BUILT, 'rb').read()
    info = json.load(open(INFO))
    base_vers = {
        'xserver-xorg-input-libinput': info['driver_version'],
        'xserver-xorg-core': info['xserver_xorg_core'],
        'libinput10': info['libinput10'],
    }
    host_div_before = open('/var/lib/dpkg/diversions', 'rb').read()

    with tempfile.TemporaryDirectory(prefix='nfua-scroll-divert.') as root:
        admin = os.path.join(root, 'var', 'lib', 'dpkg')
        os.makedirs(os.path.join(admin, 'updates'))
        os.makedirs(os.path.join(admin, 'info'))
        open(os.path.join(admin, 'diversions'), 'w').close()
        _write_dpkg_status(admin, base_vers)

        preinst = os.path.join(root, 'preinst.sh')
        postinst = os.path.join(root, 'postinst.sh')
        postrm = os.path.join(root, 'postrm.sh')
        open(preinst, 'w').write('#!/bin/sh\nset -e\n' + preinst_frag)
        open(postinst, 'w').write('#!/bin/sh\nset -e\n' + postinst_frag)
        open(postrm, 'w').write('#!/bin/sh\nset -e\n' + postrm_frag)
        env = {'PATH': os.environ.get('PATH', '/usr/sbin:/usr/bin:/sbin:/bin'),
               'DPKG_ROOT': root, 'DPKG_ADMINDIR': admin, 'LANG': 'C.UTF-8'}

        mod = root + DRV_MOD
        div = root + DRV_DIV
        pkg = root + PKG_DRV
        pkg_info = root + PKG_INFO
        pkg_tool = root + PKG_TOOL
        os.makedirs(os.path.dirname(mod))
        os.makedirs(os.path.dirname(pkg_tool))
        open(mod, 'wb').write(stock_bytes)
        open(pkg, 'wb').write(patched_bytes)
        info_pkg = dict(info, control_build_identical_to_ubuntu=None)
        open(pkg_info, 'w').write(json.dumps(info_pkg))
        shutil.copy2(TOOL, pkg_tool)

        # Non-action maintainer states are no-ops
        for scr, act in ((preinst, 'abort-upgrade'), (postinst, 'abort-upgrade'), (postinst, 'abort-remove'),
                         (postinst, 'abort-deconfigure'), (postrm, 'upgrade'), (postrm, 'abort-upgrade')):
            r = subprocess.run(['/bin/sh', scr, act], env=env, capture_output=True, text=True)
            t.eq(r.returncode, 0, '%s %s succeeds as no-op' % (os.path.basename(scr), act), r.stderr)
        t.ok(not os.path.islink(mod) and open(mod, 'rb').read() == stock_bytes, 'non-action states leave stock intact')

        # 1. preinst install diverts stock driver with --root "$DPKG_ROOT"
        r = subprocess.run(['/bin/sh', preinst, 'install'], env=env, capture_output=True, text=True)
        t.eq(r.returncode, 0, 'preinst install exits 0', r.stdout + r.stderr)
        lp = subprocess.run(['dpkg-divert', '--root=' + root, '--listpackage', DRV_MOD], env=env, capture_output=True, text=True).stdout.strip()
        t.eq(lp, APP, 'dpkg-divert registers package nfua-scroll in DPKG_ROOT')
        t.ok(not os.path.lexists(mod) and os.path.isfile(div) and open(div, 'rb').read() == stock_bytes,
             'preinst moved stock driver to .nfua-orig')

        # 2. postinst configure verifies and symlinks our patched build
        r = subprocess.run(['/bin/sh', postinst, 'configure'], env=env, capture_output=True, text=True)
        t.eq(r.returncode, 0, 'postinst configure exits 0', r.stdout + r.stderr)
        t.ok(os.path.islink(mod) and os.readlink(mod) == PKG_DRV, 'libinput_drv.so symlinks to /usr/lib/nfua/nfua-scroll/libinput_drv.so')

        # 3. Idempotent upgrade (preinst upgrade + postinst configure)
        r_pu = subprocess.run(['/bin/sh', preinst, 'upgrade', '0.1'], env=env, capture_output=True, text=True)
        r = subprocess.run(['/bin/sh', postinst, 'configure', '0.1'], env=env, capture_output=True, text=True)
        t.eq((r_pu.returncode, r.returncode), (0, 0), 'preinst upgrade + postinst configure is idempotent', r_pu.stderr + r.stderr)
        t.ok(os.path.islink(mod) and os.readlink(mod) == PKG_DRV and open(div, 'rb').read() == stock_bytes,
             'idempotent upgrade keeps symlink and original stock')

        # 4. Simulated distribution xserver-xorg-input-libinput security update -> trigger falls back to .nfua-orig
        truename = subprocess.run(['dpkg-divert', '--root=' + root, '--truename', DRV_MOD], env=env, capture_output=True, text=True).stdout.strip()
        t.eq(truename, DRV_DIV, 'dpkg-divert --truename points to .nfua-orig')
        open(root + truename, 'wb').write(stock_v2)
        _write_dpkg_status(admin, dict(base_vers, **{'xserver-xorg-input-libinput': '1.5.0-1ubuntu0.1'}))
        rt = subprocess.run(['/bin/sh', postinst, 'triggered', '/usr/lib/xorg/modules/input'], env=env, capture_output=True, text=True)
        t.eq(rt.returncode, 0, 'postinst triggered exits 0 on driver upgrade fallback', rt.stdout + rt.stderr)
        t.ok(os.path.islink(mod) and os.readlink(mod) == 'libinput_drv.so.nfua-orig' and 'falling back' in rt.stderr,
             'upstream driver update triggers safe fallback to libinput_drv.so.nfua-orig', rt.stderr)

        # 5. Simulated xserver-xorg-core ABI/version update -> trigger falls back even with original .nfua-orig
        open(div, 'wb').write(stock_bytes)
        _write_dpkg_status(admin, base_vers)
        subprocess.run(['/bin/sh', postinst, 'configure'], env=env, check=True)
        t.eq(os.readlink(mod), PKG_DRV, 'restored patched symlink when versions match')
        _write_dpkg_status(admin, dict(base_vers, **{'xserver-xorg-core': '2:21.99.0-1'}))
        rc = subprocess.run(['/bin/sh', postinst, 'triggered', '/usr/lib/xorg/modules'], env=env, capture_output=True, text=True)
        t.eq(rc.returncode, 0, 'postinst triggered exits 0 on xserver-xorg-core bump')
        t.ok(os.path.islink(mod) and os.readlink(mod) == 'libinput_drv.so.nfua-orig',
             'xserver-xorg-core bump triggers safe fallback to libinput_drv.so.nfua-orig')

        # 6. Simulated libinput10 symbol mismatch -> trigger falls back to .nfua-orig
        _write_dpkg_status(admin, base_vers)
        subprocess.run(['/bin/sh', postinst, 'configure'], env=env, check=True)
        li_dir = os.path.join(root, 'usr', 'lib', 'x86_64-linux-gnu')
        os.makedirs(li_dir, exist_ok=True)
        li_c = os.path.join(root, 'li_stub.c')
        open(li_c, 'w').write('int unrelated_sym(void) { return 0; }\n')
        subprocess.run(['cc', '-shared', '-fPIC', '-o', os.path.join(li_dir, 'libinput.so.10'), li_c], check=True)
        rl = subprocess.run(['/bin/sh', postinst, 'triggered', '/usr/lib/x86_64-linux-gnu/libinput.so.10'],
                            env=env, capture_output=True, text=True)
        t.eq(rl.returncode, 0, 'postinst triggered exits 0 on libinput10 symbol mismatch')
        t.ok(os.path.islink(mod) and os.readlink(mod) == 'libinput_drv.so.nfua-orig',
             'libinput10 symbol mismatch triggers safe fallback to libinput_drv.so.nfua-orig')
        os.unlink(os.path.join(li_dir, 'libinput.so.10'))

        # 7. postrm remove restores exact diverted driver and removes diversion
        open(div, 'wb').write(stock_v2)
        rr = subprocess.run(['/bin/sh', postrm, 'remove'], env=env, capture_output=True, text=True)
        t.eq(rr.returncode, 0, 'postrm remove exits 0', rr.stdout + rr.stderr)
        lp_after = subprocess.run(['dpkg-divert', '--root=' + root, '--listpackage', DRV_MOD], env=env, capture_output=True, text=True).stdout.strip()
        t.eq(lp_after, '', 'dpkg-divert entry removed cleanly on postrm remove')
        t.ok(not os.path.islink(mod) and os.path.isfile(mod) and open(mod, 'rb').read() == stock_v2 and not os.path.lexists(div),
             'stock driver (v2) restored to original path and .nfua-orig removed')

        # 8. preinst install + postrm abort-install restores cleanly
        open(mod, 'wb').write(stock_bytes)
        subprocess.run(['/bin/sh', preinst, 'install'], env=env, check=True)
        ra = subprocess.run(['/bin/sh', postrm, 'abort-install'], env=env, capture_output=True, text=True)
        t.eq(ra.returncode, 0, 'postrm abort-install exits 0', ra.stderr)
        t.ok(not os.path.islink(mod) and open(mod, 'rb').read() == stock_bytes and not os.path.lexists(div),
             'postrm abort-install restores original driver')

        # 9. Install + remove when no stock driver file exists yet
        os.unlink(mod)
        subprocess.run(['/bin/sh', preinst, 'install'], env=env, check=True)
        r_no_stock = subprocess.run(['/bin/sh', postinst, 'configure'], env=env, capture_output=True, text=True)
        t.eq(r_no_stock.returncode, 0, 'postinst configure exits cleanly when no stock file exists yet', r_no_stock.stderr)
        t.ok(not os.path.lexists(mod), 'no dangling .nfua-orig symlink created when no stock file existed')
        r_rm_no_stock = subprocess.run(['/bin/sh', postrm, 'remove'], env=env, capture_output=True, text=True)
        t.eq(r_rm_no_stock.returncode, 0, 'postrm remove succeeds cleanly when no .nfua-orig existed', r_rm_no_stock.stderr)
        t.ok(not os.path.lexists(mod), 'module path clean after remove')

    t.eq(open('/var/lib/dpkg/diversions', 'rb').read(), host_div_before, 'host /var/lib/dpkg/diversions untouched')


def main():
    t = Checks('system stage')
    t.section(lambda: test_packaging_metadata(t), 'packaging metadata')
    t.section(lambda: test_offline_driver_build(t), 'offline driver build')
    t.section(lambda: test_system_stage(t), 'system stage')
    t.section(lambda: test_dpkg_divert_maintainer_scripts(t), 'dpkg-divert maintainer scripts')
    return t.finish()


if __name__ == '__main__':
    sys.exit(main())
