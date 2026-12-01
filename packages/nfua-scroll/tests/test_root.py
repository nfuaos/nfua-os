#!/usr/bin/python3
"""Tests of system/nfua-scroll-driver (verify, install, guard, restore, rename) against a FAKE root:
a throwaway tree ($NFUA_SCROLL_ROOT) and stand-ins for systemctl / logger / dpkg-query
($NFUA_SCROLL_BIN). Nothing outside the work folder is written; sudo is never used."""
import hashlib, json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.realpath(__file__))
PROJ = os.path.dirname(HERE)
TOOL = os.path.join(PROJ, 'system', 'nfua-scroll-driver')
BUILT = os.path.join(PROJ, 'driver', 'out', 'libinput_drv.so')
INFO = os.path.join(PROJ, 'driver', 'out', 'build-info.json')
REAL_MOD = '/usr/lib/xorg/modules/input/libinput_drv.so'
MODREL = 'usr/lib/xorg/modules/input/libinput_drv.so'
passed = failed = 0


def check(name, ok, detail=''):
    global passed, failed
    if ok:
        passed += 1; print('PASS: %s' % name)
    else:
        failed += 1; print('FAIL: %s %s' % (name, detail))
    sys.stdout.flush()


def sha(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


# stand-in systemctl: logs each call with the driver file's md5 (first 8), fails when _systemctl_fail
# exists, and remembers enable / disable (is-enabled answers from that) in <root>/_enabled
SYSTEMCTL = """#!/usr/bin/python3
import hashlib, os, shutil, sys
root, mod, calls = %r, %r, %r
a = sys.argv[1:]
swap = os.path.join(root, '_swap')            # "SRC\\nDST": copied at daemon-reload (between the check and put())
if a == ['daemon-reload'] and os.path.exists(swap):
    src, dst = open(swap).read().split('\\n')[:2]
    shutil.copyfile(src, dst)
with open(calls, 'a') as f:
    f.write('systemctl %%s | driver %%s\\n' %% (' '.join(a), hashlib.md5(open(mod, 'rb').read()).hexdigest()[:8]))
if os.path.exists(os.path.join(root, '_systemctl_fail')):
    sys.exit(1)
e = os.path.join(root, '_enabled')
os.makedirs(e, exist_ok=True)
a = [x for x in a if x != '--now']
if a and a[0] == 'enable':
    open(os.path.join(e, a[1]), 'w').close()
elif a and a[0] == 'disable' and os.path.exists(os.path.join(e, a[1])):
    os.unlink(os.path.join(e, a[1]))
elif a and a[0] == 'is-enabled':
    on = os.path.exists(os.path.join(e, a[1]))
    print('enabled' if on else 'disabled')
    sys.exit(0 if on else 1)
"""


class Root:
    def __init__(self, base, stock=None):
        self.r = tempfile.mkdtemp(prefix='root-', dir=base)
        self.bin = os.path.join(self.r, '_bin')
        self.calls = os.path.join(self.r, '_calls.txt')
        os.makedirs(self.bin)
        self.mod = os.path.join(self.r, MODREL)
        os.makedirs(os.path.dirname(self.mod))
        shutil.copyfile(stock or self.real_stock(), self.mod)
        os.makedirs(os.path.join(self.r, 'var/lib/dpkg/info'))
        with open(os.path.join(self.r, 'var/lib/dpkg/info/xserver-xorg-input-libinput.md5sums'), 'w') as f:
            f.write('%s  %s\n' % (hashlib.md5(open(self.mod, 'rb').read()).hexdigest(), MODREL))
        os.makedirs(os.path.join(self.r, 'proc/sys/kernel/random'))
        self.boot('boot-A')
        info = json.load(open(INFO))
        self.versions = {'xserver-xorg-input-libinput': info['driver_version'], 'xserver-xorg-core': info['xserver_xorg_core'],
                         'libinput10': info['libinput10']}
        self.write_versions()
        for name, body in (
            ('systemctl', SYSTEMCTL % (self.r, self.mod, self.calls)),
            ('logger', '#!/bin/sh\nprintf "logger %%s\\n" "$*" >> %s\n' % self.calls),
            ('dpkg-query', '#!/usr/bin/python3\nimport json,sys\nv=json.load(open(%r))\nn=sys.argv[-1]\nsys.exit(1) if n not in v else print(v[n])\n' % os.path.join(self.r, '_versions.json'))):
            p = os.path.join(self.bin, name)
            with open(p, 'w') as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.env = dict(os.environ, NFUA_SCROLL_ROOT=self.r, NFUA_SCROLL_BIN=self.bin, NFUA_SCROLL_POLL='0.05')

    @staticmethod
    def real_stock():
        """Ubuntu's stock file: the installed one, or the kept copy once the user has switched."""
        try:
            st = json.load(open('/var/lib/nfua-scroll/state.json'))
            if os.path.exists(st['stock_copy']) and sha(st['stock_copy']) == st['stock_sha256']:
                return st['stock_copy']
        except (OSError, ValueError, KeyError):
            pass
        return REAL_MOD

    def write_versions(self):
        json.dump(self.versions, open(os.path.join(self.r, '_versions.json'), 'w'))

    def boot(self, ident):
        open(os.path.join(self.r, 'proc/sys/kernel/random/boot_id'), 'w').write(ident + '\n')

    def run(self, *args, timeout=60):
        return subprocess.run([sys.executable, '-I', TOOL] + list(args), env=self.env, capture_output=True, text=True, timeout=timeout)

    def popen(self, *args):
        return subprocess.Popen([sys.executable, '-I', TOOL] + list(args), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def state(self):
        try:
            return json.load(open(os.path.join(self.r, 'var/lib/nfua-scroll/state.json')))
        except (OSError, ValueError):
            return {}

    def set_state(self, **kw):
        st = self.state(); st.update(kw)
        json.dump(st, open(os.path.join(self.r, 'var/lib/nfua-scroll/state.json'), 'w'))

    def called(self):
        try:
            return open(self.calls).read().splitlines()
        except OSError:
            return []

    def fake_x(self, pid='4242', deleted=False, comm='Xorg', uid=0, exe='/usr/lib/xorg/Xorg'):
        """A stand-in process in the fake proc/: name, uids of its status line, its exe link, its maps."""
        d = os.path.join(self.r, 'proc', pid)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, 'comm'), 'w').write(comm + '\n')
        open(os.path.join(d, 'status'), 'w').write('Name:\t%s\nUid:\t%s\nGid:\t0\t0\t0\t0\n' % (
            comm, '\t'.join(str(u) for u in (uid if isinstance(uid, tuple) else (uid,) * 4))))
        if os.path.lexists(os.path.join(d, 'exe')):
            os.unlink(os.path.join(d, 'exe'))
        if exe:
            os.symlink(exe, os.path.join(d, 'exe'))
        open(os.path.join(d, 'maps'), 'w').write(
            '7f00 r-xp 00000000 103:02 999 /usr/lib/x86_64-linux-gnu/libc.so.6\n'
            '7f10 r-xp 00000000 103:02 123 /%s%s\n' % (MODREL, ' (deleted)' if deleted else ''))

    def p(self, rel):
        return os.path.join(self.r, rel)

    def log(self):
        try:
            return open(self.p('var/lib/nfua-scroll/guard.log')).read()
        except OSError:
            return ''

    def wait_file(self, rel, there=True, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if os.path.exists(self.p(rel)) == there:
                return True
            time.sleep(0.02)
        return False


REAL_PATHS = ('/var/lib/nfua-scroll', '/var/backups/nfua-scroll-tool', '/run/nfua-scroll',
              '/usr/local/sbin/nfua-scroll-driver', REAL_MOD,
              '/etc/systemd/system/nfua-scroll-guard.service',
              '/etc/systemd/system/multi-user.target.wants/nfua-scroll-guard.service')


def fake_chain(R, chain):
    """A stand-in process chain in the fake root's proc/: [(pid, comm, environ dict or None = unreadable,
    ppid or None = no status file)], first = the tool itself."""
    for pid, comm, env, ppid in chain:
        d = R.p('proc/%d' % pid)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, 'comm'), 'w').write(comm + '\n')
        e = os.path.join(d, 'environ')
        if os.path.lexists(e):
            os.unlink(e)
        with open(e, 'wb') as f:
            f.write(b''.join(('%s=%s' % kv).encode() + b'\0' for kv in (env or {}).items()))
        os.chmod(e, 0o400 if env is not None else 0)
        st = os.path.join(d, 'status')
        if ppid is None:
            if os.path.exists(st):
                os.unlink(st)
        else:
            open(st, 'w').write('Name:\t%s\nState:\tS (sleeping)\nPid:\t%d\nPPid:\t%d\n' % (comm, pid, ppid))


def gate_tests(work, built_sha):
    """The root-only automation-session gate of the tool (user decision 2026-11-26, as the library's
    automation.session_problem() as root): every changing command refuses (exit 3) when the tool or any
    parent has an agent marker variable, and when a parent's /proc entries cannot be read (fail closed).
    Run against the fake root's proc/ tree with $NFUA_SCROLL_GATE_TEST=1 (the stand-in for root)."""
    clean = {'PATH': '/usr/bin', 'HOME': '/home/u'}
    claude = dict(clean, CLAUDECODE='1')
    tool_env = lambda R, pid=500: dict(R.env, NFUA_SCROLL_GATE_TEST='1', NFUA_SCROLL_GATE_PID=str(pid))
    def runas(R, *args, pid=500):
        return subprocess.run([sys.executable, '-I', TOOL] + list(args), env=tool_env(R, pid), capture_output=True, text=True, timeout=60)
    # sudo (with the marker variables) between an agent shell and the tool
    R = Root(work)
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', claude, 300), (300, 'bash', claude, 1)])
    before = content(R)
    r = runas(R, 'install', BUILT, INFO)
    check('gate: install under sudo from an automation session (sudo\'s environment has CLAUDECODE): refused, exit 3, says which parent',
          r.returncode == 3 and 'automation session' in r.stderr and 'CLAUDECODE' in r.stderr and '400 (sudo)' in r.stderr, r.stdout + r.stderr)
    check('gate: ... nothing changed (driver file stock, no state, no tool, no unit), no systemctl call',
          content(R) == before and not R.state() and not any(c.startswith('systemctl') for c in R.called()), str(R.called()))
    for args in (('restore',), ('guard',), ('refresh-tool',), ('refresh-tool', '--undo')):
        r = runas(R, *args)
        check('gate: %s refused the same way (exit 3), nothing changed' % ' '.join(args),
              r.returncode == 3 and 'CLAUDECODE' in r.stderr and content(R) == before, r.stdout + r.stderr)
    for args in (('status',), ('verify', BUILT, INFO), ('refresh-tool', '--dry-run')):
        r = runas(R, *args)
        check('gate: read-only %s is not refused' % ' '.join(args), r.returncode != 3 and 'automation session' not in r.stderr,
              r.stdout + r.stderr)
    # the marker variable only further up (a terminal started by the session)
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', clean, 200), (200, 'claude', claude, 1)])
    r = runas(R, 'restore')
    check('gate: a CLAUDE* variable three parents up refuses too', r.returncode == 3 and '200 (claude)' in r.stderr, r.stderr)
    # ANTIGRAVITY_* and AGY_* markers trigger the exact same refusal
    for marker in ('ANTIGRAVITY_AGENT', 'AGY_SESSION'):
        fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', dict(clean, **{marker: '1'}), 1)])
        r = runas(R, 'restore')
        check('gate: %s in a parent refuses (exit 3)' % marker,
              r.returncode == 3 and 'automation session' in r.stderr and marker in r.stderr and '300 (bash)' in r.stderr, r.stderr)
        fake_chain(R, [(500, 'python3', dict(clean, **{marker: '1'}), 1)])
        r = runas(R, 'restore')
        check('gate: %s in tool env refuses (exit 3)' % marker,
              r.returncode == 3 and 'automation session' in r.stderr and marker in r.stderr and '500 (python3)' in r.stderr, r.stderr)
    # the tool's own stand-in environment counts (as root this process's os.environ)
    fake_chain(R, [(500, 'python3', claude, 1)])
    r = runas(R, 'restore')
    check('gate: a CLAUDE* variable in the tool\'s own environment refuses', r.returncode == 3 and '500 (python3)' in r.stderr, r.stderr)
    # fail closed
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', None, 1)])
    r = runas(R, 'restore')
    check('gate: a parent whose environ cannot be read: refused (fail closed)', r.returncode == 3 and 'fail closed' in r.stderr and
          '/proc/400/environ' in r.stderr, r.stderr)
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', clean, None)])
    r = runas(R, 'restore')
    check('gate: a parent whose status cannot be read: refused (fail closed)', r.returncode == 3 and 'fail closed' in r.stderr, r.stderr)
    fake_chain(R, [(500, 'python3', clean, 0)])
    r = runas(R, 'restore')
    check('gate: ppid=0 before pid 1: refused (fail closed)', r.returncode == 3 and 'fail closed' in r.stderr, r.stderr)
    r = runas(R, 'restore', pid=0)
    check('gate: pid=0: refused (fail closed)', r.returncode == 3 and 'fail closed' in r.stderr, r.stderr)
    r = runas(R, 'restore', pid=777)
    check('gate: the start pid missing from /proc: refused (fail closed)', r.returncode == 3 and 'fail closed' in r.stderr, r.stderr)
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', clean, 500)])
    r = runas(R, 'restore')
    check('gate: a parent chain that loops: refused', r.returncode == 3 and 'loops' in r.stderr, r.stderr)
    # depth bound 128 (fail closed at depth > 128)
    deep = [(1000 + i, 'p', clean, 1000 + i + 1 if i < 128 else 1) for i in range(129)]
    fake_chain(R, deep)
    r = runas(R, 'restore', pid=1000)
    check('gate: parent chain deeper than 128 refuses (fail closed)', r.returncode == 3 and 'fail closed' in r.stderr, r.stderr)
    noproc = lambda c: {k: v for k, v in c.items() if k.split(os.sep)[0] != 'proc'}
    check('gate: all those refusals changed nothing (the stand-in proc/ tree aside)', noproc(content(R)) == noproc(before))
    # the user's own run (no marker variable anywhere) and the guard unit (parent pid 1) pass
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', clean, 1)])
    r = runas(R, 'install', BUILT, INFO, '--limit', '60')
    check('gate: the user\'s own sudo run (no CLAUDE* anywhere) installs as before', r.returncode == 0 and sha(R.mod) == built_sha and
          R.state().get('armed') is True, r.stdout + r.stderr)
    fake_chain(R, [(500, 'python3', clean, 1)])
    R.set_state(limit=1)
    g = subprocess.Popen([sys.executable, '-I', TOOL, 'guard'], env=tool_env(R), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(0.8)
    check('gate: the guard as the systemd unit starts it (parent pid 1) is not refused (still waiting for an X server)', g.poll() is None)
    g.terminate(); g.wait()                                 # own child, by pid
    # same verdicts as the library (nfua_common.automation.session_problem as root) on the same trees
    lib = os.environ.get('NFUA_COMMON') or os.path.join(os.path.dirname(PROJ), 'nfua-common')
    sys.path.insert(0, lib)
    try:
        from nfua_common import automation as libauto
        import inspect
        has_walk = 'proc' in inspect.signature(libauto.session_problem).parameters
    except ImportError:
        has_walk = False
    if has_walk:
        import importlib.machinery, importlib.util
        os.environ['NFUA_SCROLL_ROOT'] = R.r                 # loaded as a module against the fake root, then dropped
        try:
            ld = importlib.machinery.SourceFileLoader('nfua_scroll_driver_under_test', TOOL)
            spec = importlib.util.spec_from_loader(ld.name, ld)
            mod = importlib.util.module_from_spec(spec); ld.exec_module(mod)
        finally:
            os.environ.pop('NFUA_SCROLL_ROOT', None)
        real_home = os.path.realpath(os.path.expanduser('~'))
        trees = (
            [(500, 'python3', clean, 400), (400, 'sudo', claude, 1)],
            [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', clean, 1)],
            [(500, 'python3', clean, 400), (400, 'sudo', None, 1)],
            [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', dict(clean, CLAUDE_CODE_ENTRYPOINT='x'), 1)],
            [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', dict(clean, ANTIGRAVITY_AGENT='1'), 1)],
            [(500, 'python3', clean, 400), (400, 'sudo', clean, 300), (300, 'bash', dict(clean, AGY_SESSION='1'), 1)],
        )
        same = []
        for t in trees:
            fake_chain(R, t)
            ours = bool(mod.ancestor_problem(R.p('proc'), 400))
            theirs = bool(libauto.session_problem({'HOME': real_home}, euid=0, proc=R.p('proc'), pid=400))
            same.append((ours, theirs))
        check('gate: same verdict as the library\'s root walk on stand-in trees',
              same == [(True, True), (False, False), (True, True), (True, True), (True, True), (True, True)], str(same))
    else:
        check('gate: the library with the root walk (nfua_common.automation) is on the path for the comparison', False, lib)
    # Dev-installed root helper (/usr/local/sbin/nfua-scroll-driver) bundles minimal nfua_common + automation.txt
    # and enforces the gate under python3 -I -B even without NFUA_COMMON or a sibling checkout
    inst_tool = R.p('usr/local/sbin/nfua-scroll-driver')
    bundle_txt = R.p('var/lib/nfua-scroll/lib/nfua_common/data/automation.txt')
    check('install bundled automation.txt for -I -B root helper', os.path.isfile(bundle_txt))
    fake_chain(R, [(500, 'python3', clean, 400), (400, 'sudo', claude, 1)])
    benv = {k: v for k, v in tool_env(R, 500).items() if k != 'NFUA_COMMON'}
    rb = subprocess.run([sys.executable, '-I', '-B', inst_tool, 'restore'], env=benv, capture_output=True, text=True, timeout=60)
    check('installed dev helper (-I -B, no NFUA_COMMON) refuses via bundled automation.txt (exit 3)',
          rb.returncode == 3 and 'automation session' in rb.stderr and 'CLAUDECODE' in rb.stderr, rb.stdout + rb.stderr)


def refresh_tool_tests(work):
    """install.py --root-tool [--undo] [--dry-run]: the installed tool brought up to the repo's copy (the
    root route of this batch: an installed tool from before the gate gets it), old copy kept, undo exact."""
    R = Root(work)
    r = R.run('refresh-tool')
    check('refresh-tool without an installed tool: nothing to do', r.returncode == 0 and 'nothing to do' in r.stdout, r.stdout + r.stderr)
    assert R.run('install', BUILT, INFO, '--limit', '60').returncode == 0
    inst = R.p('usr/local/sbin/nfua-scroll-driver')
    oldbytes = open(TOOL, 'rb').read().replace(b'def agent_gate(', b'def agent_gate_was(') + b'\n# an older copy\n'
    open(inst, 'wb').write(oldbytes)
    r = install_py(R, '--root-tool')
    check('install.py --root-tool while the guard is armed: refused, installed copy untouched', r.returncode == 1 and 'armed' in r.stdout and
          open(inst, 'rb').read() == oldbytes, r.stdout + r.stderr)
    R.set_state(armed=False, confirmed='2026-11-26 00:00:00')
    before = content(R)
    r = install_py(R, '--root-tool', '--dry-run')
    check('install.py --root-tool --dry-run: says what it would keep and copy, nothing changed', r.returncode == 0 and 'dry run' in r.stdout and
          'keep /usr/local/sbin/nfua-scroll-driver' in r.stdout and content(R) == before, r.stdout + r.stderr)
    r = install_py(R, '--root-tool')
    kept = sorted(os.listdir(R.p('var/backups/nfua-scroll-tool'))) if os.path.isdir(R.p('var/backups/nfua-scroll-tool')) else []
    check('install.py --root-tool: the installed tool is now the repo copy (0755), the old copy kept (0600)', r.returncode == 0 and
          open(inst, 'rb').read() == open(TOOL, 'rb').read() and os.stat(inst).st_mode & 0o777 == 0o755 and len(kept) == 1 and
          open(R.p('var/backups/nfua-scroll-tool/' + kept[0]), 'rb').read() == oldbytes and
          os.stat(R.p('var/backups/nfua-scroll-tool/' + kept[0])).st_mode & 0o777 == 0o600, r.stdout + r.stderr)
    changed = {k for k in set(content(R)) | set(before) if content(R).get(k) != before.get(k)}
    allowed = {'usr/local/sbin/nfua-scroll-driver', 'var/backups', 'var/backups/nfua-scroll-tool',
               'var/backups/nfua-scroll-tool/' + (kept or ['x'])[0]}
    unexpected = {k for k in changed if k not in allowed and not k.startswith('var/lib/nfua-scroll/lib/')}
    check('install.py --root-tool: nothing else changed (driver file, state, unit)', not unexpected, str(changed))
    r = install_py(R, '--root-tool')
    check('install.py --root-tool again: already this version, nothing changed', r.returncode == 0 and 'already' in r.stdout and
          len(os.listdir(R.p('var/backups/nfua-scroll-tool'))) == 1, r.stdout)
    r = install_py(R, '--root-tool', '--undo')
    check('install.py --root-tool --undo: the old copy back byte for byte, the backup folder gone', r.returncode == 0 and
          open(inst, 'rb').read() == oldbytes and not os.path.exists(R.p('var/backups/nfua-scroll-tool')), r.stdout + r.stderr)
    r = install_py(R, '--root-tool', '--undo')
    check('install.py --root-tool --undo again: nothing to undo', r.returncode == 0 and 'nothing to undo' in r.stdout, r.stdout)
    r = R.run('refresh-tool', '--bogus')
    check('refresh-tool with an unknown option: usage, exit 2', r.returncode == 2 and 'usage' in r.stdout, r.stdout)
    real0 = real_facts()
    base = {k: v for k, v in os.environ.items() if not k.startswith(('NFUA_SCROLL_', 'CLAUDE', 'ANTIGRAVITY_', 'AGY_'))}
    for marker in ('CLAUDE_TOOL_TEST', 'ANTIGRAVITY_AGENT', 'AGY_SESSION'):
        r = install_py(R, '--root-tool', env=dict(base, **{marker: '1'}))
        check('refused: --root-tool with %s and no fake root' % marker, r.returncode == 1 and 'automation session' in r.stdout, r.stdout + r.stderr)
    bare = {'PATH': '/usr/bin:/bin', 'HOME': work, 'LANG': 'C.UTF-8'}
    r = install_py(R, '--root-tool', env=bare)
    check('refused: --root-tool as an ordinary user: "run it as root"', r.returncode in (1, 3) and
          ('run it as root' in r.stdout or 'refused' in r.stdout + r.stderr), r.stdout + r.stderr)
    check('--root-tool refusals: the real root files unchanged', real_facts() == real0)


def real_facts():
    """mode, mtime, link target, sha256 (when readable) of every real path the tool could touch, and of
    every file in the real state folder (read-only)."""
    import glob
    paths = list(REAL_PATHS) + glob.glob('/var/lib/nfua-scroll*')
    for d in ('/var/lib/nfua-scroll',):
        try:
            paths += [os.path.join(d, n) for n in os.listdir(d)]
        except OSError:
            pass
    out = {}
    for p in sorted(set(paths)):
        try:
            st = os.lstat(p)
        except OSError:
            out[p] = None
            continue
        f = [st.st_mode, st.st_mtime_ns, os.readlink(p) if os.path.islink(p) else None, None]
        if os.path.isfile(p) and not os.path.islink(p):
            try:
                f[3] = sha(p)
            except OSError:
                f[3] = 'unreadable'
        out[p] = f
    return out


INSTALL = os.path.join(PROJ, 'install.py')


def install_py(R, *args, env=None):
    """install.py as a real subprocess, as the launcher runs it: python3 -I (no script folder,
    no PYTHON* variables) and a library path that does not exist (under sudo HOME is /root,
    where the library is not); real --root-tool finds the library via its fallback gate."""
    e = dict(R.env if env is None else env)
    e['NFUA_COMMON'] = os.path.join(R.r, '_no-library-here')
    return subprocess.run([sys.executable, '-I', INSTALL] + list(args), env=e, capture_output=True, text=True, timeout=120)


def packaged_driver_status_tests(work, built_sha):
    """When Xorg's module path is a symlink to /usr/lib/nfua/nfua-scroll/libinput_drv.so (K2 package layout),
    nfua-scroll-driver status reports driver_file == 'patched'."""
    R = Root(work)
    pkg_drv = R.p('usr/lib/nfua/nfua-scroll/libinput_drv.so')
    os.makedirs(os.path.dirname(pkg_drv), exist_ok=True)
    shutil.copyfile(BUILT, pkg_drv)
    os.unlink(R.mod)
    os.symlink('/usr/lib/nfua/nfua-scroll/libinput_drv.so', R.mod)
    r = R.run('status')
    st = json.loads(r.stdout) if r.returncode == 0 else {}
    check('packaged symlinked driver: status reports driver_file == "patched" (sha matches)',
          r.returncode == 0 and st.get('driver_file') == 'patched' and sha(pkg_drv) == built_sha, r.stdout + r.stderr)


def packaged_verify_tests(work, built_sha):
    """nfua-scroll-driver verify --root DIR --packaged checks against diverted .nfua-orig and libinput.so.10."""
    R = Root(work)
    pkg_dir = R.p('usr/lib/nfua/nfua-scroll')
    os.makedirs(pkg_dir, exist_ok=True)
    shutil.copyfile(BUILT, os.path.join(pkg_dir, 'libinput_drv.so'))
    info = json.load(open(INFO))
    info['control_build_identical_to_ubuntu'] = None
    json.dump(info, open(os.path.join(pkg_dir, 'build-info.json'), 'w'))
    orig = R.mod + '.nfua-orig'
    os.rename(R.mod, orig)
    os.symlink('/usr/lib/nfua/nfua-scroll/libinput_drv.so', R.mod)
    r = R.run('verify', '--root', R.r, '--packaged', '/usr/lib/nfua/nfua-scroll/libinput_drv.so',
              '/usr/lib/nfua/nfua-scroll/build-info.json')
    check('packaged verify: passes against .nfua-orig with minimal-root control=null',
          r.returncode == 0 and 'verify: ok' in r.stdout, r.stdout + r.stderr)
    r_alias = R.run('--verify', '--root=' + R.r, '--packaged', '/usr/lib/nfua/nfua-scroll/libinput_drv.so',
                    '/usr/lib/nfua/nfua-scroll/build-info.json')
    check('packaged verify: --verify alias and --root=DIR accepted', r_alias.returncode == 0, r_alias.stdout + r_alias.stderr)

    # Missing libinput_* symbol in libinput.so.10 inside DPKG_ROOT
    li_dir = R.p('usr/lib/x86_64-linux-gnu')
    os.makedirs(li_dir, exist_ok=True)
    li_stub_c = os.path.join(work, 'li_stub.c')
    open(li_stub_c, 'w').write('int unrelated_fn(void) { return 1; }\n')
    subprocess.run(['cc', '-shared', '-fPIC', '-o', os.path.join(li_dir, 'libinput.so.10'), li_stub_c], check=True)
    r_li = R.run('verify', '--root', R.r, '--packaged', '/usr/lib/nfua/nfua-scroll/libinput_drv.so',
                 '/usr/lib/nfua/nfua-scroll/build-info.json')
    check('packaged verify: refuses when libinput.so.10 lacks imported libinput_* symbols',
          r_li.returncode == 1 and 'lacks required symbol' in r_li.stdout, r_li.stdout + r_li.stderr)
    os.unlink(os.path.join(li_dir, 'libinput.so.10'))

    # Version mismatch for xserver-xorg-core / libinput10 / driver
    R.versions['xserver-xorg-core'] = '2:21.99.0-1'; R.write_versions()
    r_core = R.run('verify', '--root', R.r, '--packaged', '/usr/lib/nfua/nfua-scroll/libinput_drv.so',
                   '/usr/lib/nfua/nfua-scroll/build-info.json')
    check('packaged verify: refuses on xserver-xorg-core version mismatch', r_core.returncode == 1, r_core.stdout)
    R.versions['xserver-xorg-core'] = info['xserver_xorg_core']; R.write_versions()

    # Missing .nfua-orig
    os.unlink(orig)
    r_miss = R.run('verify', '--root', R.r, '--packaged', '/usr/lib/nfua/nfua-scroll/libinput_drv.so',
                   '/usr/lib/nfua/nfua-scroll/build-info.json')
    check('packaged verify: refuses when .nfua-orig is missing', r_miss.returncode == 1 and 'missing' in r_miss.stdout, r_miss.stdout)


def root_tool_refusal_tests(work):
    """Refusal tests for install.py --root-tool outside a fake root (real sudo never called)."""
    R = Root(work)
    real0 = real_facts()
    base = {k: v for k, v in os.environ.items() if not k.startswith(('NFUA_SCROLL_', 'CLAUDE', 'ANTIGRAVITY_', 'AGY_'))}
    for marker in ('CLAUDE_TOOL_TEST', 'ANTIGRAVITY_AGENT', 'AGY_SESSION'):
        e = dict(base, **{marker: '1'})
        r = install_py(R, '--root-tool', env=e)
        check('refused: --root-tool with %s and no fake root (exit 1, says why)' % marker,
              r.returncode == 1 and 'automation session' in r.stdout and marker in r.stdout, r.stdout + r.stderr)
        r = install_py(R, '--root-tool', '--undo', env=e)
        check('refused: --root-tool --undo with %s and no fake root' % marker,
              r.returncode == 1 and 'automation session' in r.stdout, r.stdout + r.stderr)
    r = install_py(R, '--root-tool', env=dict(base))
    check('refused: --root-tool inside a test harness without a fake root (no agent variable)',
          r.returncode == 1 and 'test run' in r.stdout, r.stdout + r.stderr)
    bare = {'PATH': '/usr/bin:/bin', 'HOME': work, 'LANG': 'C.UTF-8'}
    r = install_py(R, '--root-tool', env=bare)
    check('refused: --root-tool as an ordinary user, no marker: "run it as root"',
          r.returncode == 1 and 'run it as root' in r.stdout, r.stdout + r.stderr)
    # Stand-in library gate records automation.refuse() before the root check (closes sudo bypass).
    stub = os.path.join(work, 'gate-stub', 'nfua_common')
    os.makedirs(stub, exist_ok=True)
    open(os.path.join(stub, '__init__.py'), 'w').close()
    with open(os.path.join(stub, 'automation.py'), 'w') as f:
        f.write('import os, sys\n'
                'def refuse(app="install.py", environ=None):\n'
                '    open(os.environ["GATE_LOG"], "a").write(app + "\\n")\n'
                '    print(app + ": stand-in refusal", file=sys.stderr)\n'
                '    raise SystemExit(3)\n'
                'def keys(environ=None): return []\n'
                'def label(): return "automation session"\n')
    glog = os.path.join(work, 'gate.log')
    genv = dict(bare, NFUA_COMMON=os.path.dirname(stub), GATE_LOG=glog)
    rs = [subprocess.run([sys.executable, '-I', INSTALL, '--root-tool'] + a, env=genv, capture_output=True, text=True, timeout=60)
          for a in ([], ['--undo'])]
    gl = open(glog).read().splitlines() if os.path.exists(glog) else []
    check('refused: --root-tool [--undo] calls automation.refuse() before the root check: exit 3, nothing run',
          [r.returncode for r in rs] == [3, 3] and gl == ['install.py --root-tool', 'install.py --root-tool --undo'] and
          not any('run it as root' in r.stdout for r in rs),
          [(r.returncode, r.stdout[-300:], r.stderr[-300:]) for r in rs] + gl)
    r = subprocess.run([sys.executable, '-I', INSTALL, '--root-tool', '--dry-run'], env=genv, capture_output=True, text=True, timeout=60)
    check('--root-tool --dry-run does not need the gate (read-only)', r.returncode == 0 and 'dry run' in r.stdout and
          (open(glog).read().splitlines() if os.path.exists(glog) else []) == gl, r.stdout + r.stderr)
    r = install_py(R, '--root-tool', env=dict(bare, NFUA_SCROLL_ROOT=R.r, NFUA_SCROLL_BIN=R.bin))
    check('refused: a fake root outside a test harness', r.returncode == 1 and 'test suite only' in r.stdout, r.stdout + r.stderr)
    r = install_py(R, '--root-tool', env=dict(base, NFUA_SCROLL_ROOT='/', NFUA_SCROLL_BIN=R.bin))
    check('refused: a fake root of /', r.returncode == 1 and 'real root' in r.stdout, r.stdout + r.stderr)
    check('refusals: the real root files unchanged (mode, mtime, link, sha256)', real_facts() == real0, str(real_facts()))


def content(R):
    """{relative path: what it is} of the fake root (stand-in bookkeeping '_*' left out): a file by
    mode + sha256, a link by its target, a folder by its mode. Equal = byte for byte the same tree."""
    out = {}
    for dirpath, dirs, files in os.walk(R.r):
        rel = os.path.relpath(dirpath, R.r)
        if rel.split(os.sep)[0].startswith('_'):
            dirs[:] = []
            continue
        for n in dirs + files:
            q = os.path.join(dirpath, n)
            k = os.path.relpath(q, R.r)
            if k.startswith('_'):
                continue
            st = os.lstat(q)
            if os.path.islink(q):
                out[k] = ('link', os.readlink(q).replace(R.r, '<root>'))
            elif os.path.isdir(q):
                out[k] = ('dir', st.st_mode & 0o7777)
            else:
                out[k] = ('file', st.st_mode & 0o7777, sha(q))
    return out


def main(work):
    stock_sha = sha(Root.real_stock())
    built_sha = sha(BUILT)

    # ---- verify
    R = Root(work)
    r = R.run('verify', BUILT, INFO)
    check('verify: the real build passes against the real stock file', r.returncode == 0 and 'verify: ok' in r.stdout, r.stdout)
    check('verify: names ABI class and version', 'X.Org XInput driver' in r.stdout and 'exported symbols equal' in r.stdout, r.stdout)
    R.versions['xserver-xorg-input-libinput'] = '1.6.0-1'; R.write_versions()
    r = R.run('verify', BUILT, INFO)
    check('verify: another driver package version is refused', r.returncode == 1 and 'rebuild' in r.stdout, r.stdout)
    R.versions['xserver-xorg-input-libinput'] = json.load(open(INFO))['driver_version']
    R.versions['xserver-xorg-core'] = '2:21.1.99-1'; R.write_versions()
    r = R.run('verify', BUILT, INFO)
    check('verify: another X server version is refused', r.returncode == 1, r.stdout)
    r = R.run('install', BUILT, INFO)
    check('install with a version mismatch: refused, driver file untouched, no state', r.returncode == 1 and sha(R.mod) == stock_sha and not R.state(), r.stdout)
    R = Root(work)
    bad = os.path.join(work, 'tampered.so')
    data = bytearray(open(BUILT, 'rb').read()); data[len(data) // 2] ^= 0xff
    open(bad, 'wb').write(bytes(data))
    r = R.run('verify', bad, INFO)
    check('verify: a file that is not the one build.sh made is refused', r.returncode == 1 and 'checksum differs' in r.stdout, r.stdout)
    info2 = os.path.join(work, 'info2.json')
    d = json.load(open(INFO)); d['control_build_identical_to_ubuntu'] = False
    json.dump(d, open(info2, 'w'))
    r = R.run('verify', BUILT, info2)
    check('verify: refused when the control build was not Ubuntu\'s code', r.returncode == 1 and 'control build' in r.stdout, r.stdout)
    # a module with another export list / needed libraries
    src = os.path.join(work, 'odd.c')
    open(src, 'w').write('int libinputModuleData = 1; int extra_symbol(void) { return 2; }\n')
    odd = os.path.join(work, 'odd.so')
    subprocess.run(['cc', '-shared', '-fPIC', '-o', odd, src, '-Wl,-soname,libinput_drv.so'], check=True)
    d = json.load(open(INFO)); d['built_sha256'] = sha(odd)
    json.dump(d, open(info2, 'w'))
    r = R.run('verify', odd, info2)
    check('verify: a module with other exports / libraries is refused', r.returncode == 1 and ('exported symbols differ' in r.stdout or 'cannot read the module' in r.stdout), r.stdout)
    open(R.mod, 'ab').write(b'x')
    r = R.run('verify', BUILT, INFO)
    check('verify: an installed file that is neither stock nor ours is left alone', r.returncode == 1 and 'neither' in r.stdout, r.stdout)
    r = subprocess.run([sys.executable, '-I', TOOL, 'install', BUILT, INFO], env={k: v for k, v in os.environ.items() if not k.startswith('NFUA_SCROLL_')},
                       capture_output=True, text=True)
    check('install without root and without a test tree: refused before anything happens', r.returncode != 0 and 'needs root' in (r.stdout + r.stderr), r.stdout + r.stderr)

    # ---- install
    R = Root(work)
    r = R.run('install', BUILT, INFO, '--limit', '60')
    st = R.state()
    check('install: exit 0', r.returncode == 0, r.stdout + r.stderr)
    check('install: the patched driver is in place', sha(R.mod) == built_sha)
    ver = st.get('driver_version', '')
    kept = R.p('var/lib/nfua-scroll/libinput_drv.so.stock-%s' % ver)
    check('install: stock copy kept beside its checksum', os.path.exists(kept) and sha(kept) == stock_sha and
          open(kept + '.sha256').read().split()[0] == stock_sha)
    kb = R.p('usr/lib/x86_64-linux-gnu/local-patches-backup/libinput_drv.so.%s' % ver)
    check('install: check-patches gets the stock reference (.bak) but NOT the patched one before the confirmation', sha(kb + '.bak') == stock_sha and not os.path.exists(kb + '.patched'))
    check('install: guard armed (state: armed, limit, boot id, checksums)', st.get('armed') is True and st.get('limit') == 60 and
          st.get('armed_boot_id') == 'boot-A' and st.get('stock_sha256') == stock_sha and st.get('patched_sha256') == built_sha, str(st))
    check('install: tool copied to /usr/local/sbin, unit written', os.access(R.p('usr/local/sbin/nfua-scroll-driver'), os.X_OK) and
          'nfua-scroll-driver guard' in open(R.p('etc/systemd/system/nfua-scroll-guard.service')).read())
    calls = [c for c in R.called() if c.startswith('systemctl')]
    stock_md5_8 = hashlib.md5(open(kept, 'rb').read()).hexdigest()[:8]
    check('install: daemon-reload, enable, restart of the guard, all BEFORE the driver file was replaced',
          [c.split(' | ')[0] for c in calls] == ['systemctl daemon-reload', 'systemctl enable nfua-scroll-guard.service', 'systemctl restart nfua-scroll-guard.service']
          and all(c.endswith('driver ' + stock_md5_8) for c in calls), str(calls))
    r = R.run('status')
    check('status: driver file "patched", armed', json.loads(r.stdout)['driver_file'] == 'patched' and json.loads(r.stdout)['state']['armed'] is True, r.stdout)
    r = R.run('install', BUILT, INFO)
    check('install again over our own file: accepted, stock copy still the stock file', r.returncode == 0 and sha(kept) == stock_sha and sha(R.mod) == built_sha, r.stdout)

    # ---- install: only a root-only copy of the build is checked and put in place (no swap after the check)
    R3 = Root(work)
    mine = os.path.join(work, 'users-build.so')
    shutil.copyfile(BUILT, mine)
    open(R3.p('_swap'), 'w').write('%s\n%s' % (os.path.join(work, 'tampered.so'), mine))
    r = R3.run('install', mine, INFO)
    check("install: the user's file swapped after the check (at daemon-reload): the CHECKED copy is put in place, not the swapped file",
          r.returncode == 0 and sha(R3.mod) == built_sha and sha(mine) != built_sha and R3.state().get('patched_sha256') == built_sha,
          r.stdout + r.stderr)
    stdir = R3.p('var/lib/nfua-scroll')
    check('install: the staging folder is gone afterwards', not [n for n in os.listdir(stdir) if n.startswith('.stage-')], str(os.listdir(stdir)))
    R4 = Root(work)
    link = os.path.join(work, 'link-to-build.so')
    if os.path.lexists(link):
        os.unlink(link)
    os.symlink(BUILT, link)
    r = R4.run('install', link, INFO)
    check('install: a link as the build is refused (not followed), nothing changed', r.returncode == 1 and 'NOT installed' in r.stdout
          and sha(R4.mod) == stock_sha and not R4.state(), r.stdout + r.stderr)
    fifo = os.path.join(work, 'fifo.so')
    if not os.path.exists(fifo):
        os.mkfifo(fifo)
    r = R4.run('install', fifo, INFO, timeout=20)
    check('install: a FIFO as the build is refused at once (no hang), nothing changed', r.returncode == 1 and 'not a regular file' in r.stdout
          and sha(R4.mod) == stock_sha, r.stdout + r.stderr)
    r = R4.run('install', BUILT, fifo, timeout=20)
    check('install: a FIFO as build-info.json is refused at once', r.returncode == 1 and 'not a regular file' in r.stdout, r.stdout + r.stderr)
    os.makedirs(R4.p('var/lib/nfua-scroll'), exist_ok=True)
    os.chmod(R4.p('var/lib/nfua-scroll'), 0o777)
    r = R4.run('install', BUILT, INFO)
    check('install: a state folder others can write to is refused (no staging there)', r.returncode == 1 and 'changed by others' in r.stdout
          and sha(R4.mod) == stock_sha, r.stdout + r.stderr)
    os.chmod(R4.p('var/lib/nfua-scroll'), 0o755)

    R2 = Root(work)
    open(R2.p('_systemctl_fail'), 'w').close()
    r = R2.run('install', BUILT, INFO)
    check('install: guard cannot be armed (systemctl fails) -> driver file NOT replaced', r.returncode == 1 and sha(R2.mod) == stock_sha and R2.state().get('armed') is False, r.stdout)

    # ---- guard: same boot, waits for an X server with the patched driver, then confirmed
    def armed_root(limit=2):
        X = Root(work)
        assert X.run('install', BUILT, INFO, '--limit', '60').returncode == 0
        X.set_state(limit=limit)
        open(X.calls, 'w').close()
        return X
    R = armed_root()
    g = R.popen('guard')
    time.sleep(0.6)
    check('guard: no X server with the patched driver yet: waits, nothing touched', g.poll() is None and sha(R.mod) == built_sha and not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(deleted=True)
    time.sleep(0.4)
    check('guard: an X server that still maps the REPLACED (deleted) file does not start the countdown', g.poll() is None and not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(pid='777', comm='webbrowser', exe='/opt/browser/webbrowser')
    time.sleep(0.3)
    check('guard: another program mapping the file does not count', not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(pid='778', comm='Xorg', uid=1000, exe='/usr/lib/xorg/Xorg')
    time.sleep(0.3)
    check("guard: a USER's process named Xorg running the X binary does not count (status uids not 0)", g.poll() is None and not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(pid='779', comm='Xorg', uid=(1000, 0, 0, 0), exe='/usr/lib/xorg/Xorg')
    time.sleep(0.3)
    check('guard: a process whose real uid is not root does not count', not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(pid='780', comm='Xorg', uid=0, exe='/home/someone/fake-x')
    time.sleep(0.3)
    check('guard: a root process named Xorg whose exe is not the X server binary does not count', not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(pid='781', comm='Xorg', uid=0, exe='')
    time.sleep(0.3)
    check('guard: a process whose exe cannot be read does not count', not os.path.exists(R.p('run/nfua-scroll/pending')))
    R.fake_x(comm='Xorg.bin', exe='/usr/lib/xorg/Xorg (deleted)')
    check('guard: a root X server (status uids 0, exe the X binary, even replaced by an update) with the patched driver: countdown starts (pending file)', R.wait_file('run/nfua-scroll/pending'))
    pend = json.load(open(R.p('run/nfua-scroll/pending')))
    check('guard: pending names the limit and a deadline', pend.get('limit') == 2 and pend.get('deadline', 0) > time.time() - 1, str(pend))
    open(R.p('run/nfua-scroll/drop/confirm'), 'w').write('yes\n')
    try:
        g.wait(10)
    except subprocess.TimeoutExpired:
        g.kill()
    st = R.state()
    check('guard: confirmed -> exit 0, disarmed, patched driver stays', g.returncode == 0 and st.get('armed') is False and st.get('confirmed') and sha(R.mod) == built_sha, str(st))
    check('guard: confirmed -> unit disabled, display manager NOT restarted', any('systemctl disable nfua-scroll-guard.service' in c for c in R.called())
          and not any('display-manager' in c for c in R.called()), str(R.called()))
    check('guard: pending file removed after the confirmation', not os.path.exists(R.p('run/nfua-scroll/pending')))
    kbp = R.p('usr/lib/x86_64-linux-gnu/local-patches-backup/libinput_drv.so.%s.patched' % st['driver_version'])
    check('guard: confirmed -> check-patches now has the patched reference copy', os.path.exists(kbp) and sha(kbp) == built_sha)
    r = R.run('restore')
    check('undo after a confirmation: stock back and the patched reference removed (check-patches cannot re-apply)', sha(R.mod) == stock_sha and not os.path.exists(kbp))

    # ---- guard: not confirmed -> one fall-back
    R = armed_root()
    R.fake_x()
    g = R.popen('guard')
    t0 = time.monotonic()
    try:
        g.wait(20)
    except subprocess.TimeoutExpired:
        g.kill()
    took = time.monotonic() - t0
    st = R.state()
    check('guard: no confirmation -> stock driver back after the limit (%.1f s for a 2 s limit)' % took, sha(R.mod) == stock_sha and 1.8 <= took < 8, '%.1f' % took)
    check('guard: fall-back -> disarmed, time recorded', st.get('armed') is False and st.get('fell_back'), str(st))
    check('guard: fall-back -> no patched reference for check-patches', not os.path.exists(R.p('usr/lib/x86_64-linux-gnu/local-patches-backup/libinput_drv.so.%s.patched' % st['driver_version'])))
    dm = [c for c in R.called() if 'restart display-manager.service' in c]
    check('guard: display manager restarted exactly once, with the stock file already in place',
          len(dm) == 1 and dm[0].endswith('driver ' + hashlib.md5(open(R.mod, 'rb').read()).hexdigest()[:8]), str(R.called()))
    order = [c.split(' | ')[0] for c in R.called() if c.startswith('systemctl')]
    check('guard: disabled BEFORE the restart (never a loop)', order.index('systemctl disable nfua-scroll-guard.service') < order.index('systemctl restart display-manager.service'), str(order))
    check('guard: log line for the Event Viewer (logger, error priority) and guard.log', 'NOT confirmed' in R.log() and
          any(c.startswith('logger') and 'daemon.err' in c and 'NOT confirmed' in c for c in R.called()), R.log())
    open(R.calls, 'w').close()
    r = R.run('guard')
    check('guard run again after the fall-back: "not armed", nothing done', r.returncode == 0 and 'not armed' in r.stdout and not R.called() and sha(R.mod) == stock_sha, r.stdout)
    r = R.run('status')
    check('status after the fall-back: stock file, fell_back set', 'stock' in json.loads(r.stdout)['driver_file'] and json.loads(r.stdout)['state']['fell_back'], r.stdout)

    # ---- guard: new boot, X never starts
    R = armed_root()
    R.boot('boot-B')
    g = R.popen('guard')
    try:
        g.wait(20)
    except subprocess.TimeoutExpired:
        g.kill()
    check('guard: after a restart with NO X server at all, the stock driver comes back by itself', sha(R.mod) == stock_sha and
          len([c for c in R.called() if 'restart display-manager.service' in c]) == 1 and 'first start since the switch' in R.log(), R.log())

    # ---- guard: session reports working input -> no fall-back, still waits for the confirmation
    R = armed_root()
    R.fake_x()
    g = R.popen('guard')
    R.wait_file('run/nfua-scroll/pending')
    open(R.p('run/nfua-scroll/drop/input-seen'), 'w').close()
    time.sleep(3.5)
    check('guard: time up but the session reported working keyboard and mouse: no fall-back, session not thrown out',
          g.poll() is None and sha(R.mod) == built_sha and not any('display-manager' in c for c in R.called()) and 'no fall-back' in R.log(), R.log())
    check('guard: ... and it is still armed', R.state().get('armed') is True)
    open(R.p('run/nfua-scroll/drop/confirm'), 'w').close()
    try:
        g.wait(10)
    except subprocess.TimeoutExpired:
        g.kill()
    check('guard: a late confirmation still disarms it', g.returncode == 0 and R.state().get('armed') is False and sha(R.mod) == built_sha)

    # ---- guard: a confirmation written BEFORE the countdown does not count
    R = armed_root()
    os.makedirs(R.p('run/nfua-scroll/drop'))
    open(R.p('run/nfua-scroll/drop/confirm'), 'w').close()
    R.fake_x()
    g = R.popen('guard')
    try:
        g.wait(20)
    except subprocess.TimeoutExpired:
        g.kill()
    check('guard: a stale confirmation from before the countdown is thrown away (fall-back happens)', sha(R.mod) == stock_sha and R.state().get('fell_back'))

    # ---- guard: kept copies damaged
    R = armed_root()
    R.fake_x()
    ver = R.state()['driver_version']
    open(R.p('var/lib/nfua-scroll/libinput_drv.so.stock-%s' % ver), 'ab').write(b'broken')
    g = R.popen('guard'); g.wait(20)
    check('guard: first stock copy damaged -> the second copy (check-patches .bak) is used', sha(R.mod) == stock_sha and R.state().get('fell_back'))
    R = armed_root()
    R.fake_x()
    open(R.p('var/lib/nfua-scroll/libinput_drv.so.stock-%s' % ver), 'ab').write(b'broken')
    open(R.p('usr/lib/x86_64-linux-gnu/local-patches-backup/libinput_drv.so.%s.bak' % ver), 'ab').write(b'broken')
    g = R.popen('guard'); g.wait(20)
    check('guard: no copy with the right checksum -> nothing is put in place, error logged, no restart, disarmed',
          sha(R.mod) == built_sha and g.returncode == 1 and 'reinstall' in R.log() and not any('display-manager' in c for c in R.called()) and R.state().get('armed') is False, R.log())

    # ---- guard: a package update replaced the file while armed
    R = armed_root()
    shutil.copyfile(os.path.join(work, 'tampered.so'), R.mod)
    r = R.run('guard')
    check('guard: driver file no longer ours (package update) -> disarms, touches nothing', r.returncode == 0 and R.state().get('armed') is False and
          sha(R.mod) == sha(os.path.join(work, 'tampered.so')) and not any('display-manager' in c for c in R.called()), r.stdout)

    # ---- restore (undo)
    R = armed_root()
    r = R.run('restore')
    check('undo: exit 0, stock driver back', r.returncode == 0 and sha(R.mod) == stock_sha, r.stdout + r.stderr)
    check('undo: guard unit, tool and state removed', not os.path.exists(R.p('etc/systemd/system/nfua-scroll-guard.service')) and
          not os.path.exists(R.p('usr/local/sbin/nfua-scroll-driver')) and not R.state())
    check('undo: guard stopped and disabled, units reloaded', any('disable --now nfua-scroll-guard.service' in c for c in R.called()) and
          any('daemon-reload' in c for c in R.called()), str(R.called()))
    check('undo: display manager not restarted', not any('display-manager' in c for c in R.called()))
    r = R.run('restore')
    check('undo twice: harmless', r.returncode == 0 and sha(R.mod) == stock_sha, r.stdout)
    R = armed_root()
    g = R.popen('guard'); time.sleep(0.4)
    r = R.run('restore')
    try:
        g.wait(5)
    except subprocess.TimeoutExpired:
        g.kill()
    check('undo while the guard waits: the guard ends by itself without a fall-back', g.returncode == 0 and sha(R.mod) == stock_sha and
          not any('display-manager' in c for c in R.called()), str(g.returncode))
    R = armed_root()
    shutil.copyfile(os.path.join(work, 'tampered.so'), R.mod)
    r = R.run('restore')
    check('undo after a package update: the new file is left alone', sha(R.mod) == sha(os.path.join(work, 'tampered.so')) and 'left alone' in r.stdout, r.stdout)
    R = armed_root()
    ver = R.state()['driver_version']
    open(R.p('var/lib/nfua-scroll/libinput_drv.so.stock-%s' % ver), 'ab').write(b'broken')
    open(R.p('usr/lib/x86_64-linux-gnu/local-patches-backup/libinput_drv.so.%s.bak' % ver), 'ab').write(b'broken')
    r = R.run('restore')
    check('undo with damaged copies: nothing wrong is put in place, exit 1, says how to get the stock file', r.returncode == 1 and
          sha(R.mod) == built_sha and 'reinstall' in r.stdout, r.stdout)

    packaged_driver_status_tests(work, built_sha)
    packaged_verify_tests(work, built_sha)
    root_tool_refusal_tests(work)
    gate_tests(work, built_sha)
    refresh_tool_tests(work)

    # ---- nothing outside the work folder
    check('real system untouched: driver file, state folder, tool and unit', sha(Root.real_stock()) == stock_sha and
          real_facts() == REAL_BEFORE, str(real_facts()))
    print('%d passed, %d failed' % (passed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    REAL_BEFORE = real_facts()
    base = os.path.join(os.path.expanduser('~'), '.cache', 'nfua-scroll-test')
    os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix='fakeroot-', dir=base)
    try:
        rc = main(work)
    finally:
        if work.startswith(base + '/fakeroot-'):
            shutil.rmtree(work, ignore_errors=True)
    sys.exit(rc)
