"""Hostile file and folder names reaching a shell (wave B0 E1):
  - the terminal panel's `cd` (termproxy.py): a real bash on its own pseudo-terminal behind the
    real termproxy, folder names with \r, \n, Ctrl+C, Ctrl+U, Esc, quotes, $(...), `!`, bytes
    that are not UTF-8; the shell must end up in exactly that folder and run nothing else;
  - service-menu actions (extras.run_service_action): the Exec line becomes an argument list,
    no `sh -c`; a stand-in program records the arguments it got.
Everything happens in a throwaway folder in ~/.cache; nothing outside it is touched.
    python3 tests/injection_test.py        (exit 1 on failure; V=1 prints every check)"""
import os, pwd, pty, select, shutil, signal, socket, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = os.path.realpath(tempfile.mkdtemp(prefix='nfx-inject-', dir=os.path.join(REAL_HOME, '.cache')))
H = SB + '/home'
os.makedirs(H)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer')      # offscreen forced, no DISPLAY, no session bus, throwaway HOME
sys.path.insert(0, ROOT)
ok, count = True, 0


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else repr(x)[:600], flush=True)


def pwned():
    # a file a command made: exactly "PWNEDn" (the hostile folder names only contain the word)
    return [os.path.join(dp, f) for dp, dn, fn in os.walk(SB) for f in fn + dn
            if f.startswith('PWNED') and f[5:].isdigit()]


HOSTILE = [
    'a\x03\x15>PWNED1\r',          # Ctrl+C ends the line, Ctrl+U clears it, then a command + Enter
    'b\n>PWNED2\n',                 # newline in the name
    "c'; >PWNED3; '",               # closes the old single quotes
    'd$(>PWNED4)',                  # command substitution
    'e`>PWNED5`',
    'f\x1b\x7f\x08x',                    # Esc, DEL, Backspace
    'g!!>PWNED6',                   # history expansion
    'h\\x27 tail ',                      # a literal backslash sequence, blanks at the end
    'i\r>PWNED7\r',
    'j\x05\x0b>PWNED8\r',           # Ctrl+E Ctrl+K
    'k é ü ‮',                      # plain non-ASCII (and a direction mark)
]

try:
    import termproxy as TP
    # ---- unit: the keys never hold anything but printable ASCII between the fixed prefix and Enter
    for n in HOSTILE:
        k = TP.cd_keys(SB + '/' + n)
        body = k[len(b'\x05\x15 cd -- '):-1]
        check('cd keys printable only: %r' % n, k.startswith(b'\x05\x15 cd -- $\'') and k.endswith(b"'\r")
              and all(0x20 <= b < 0x7f for b in body) and b'!' not in body, k)
    check('cd keys: a relative path is refused', TP.cd_keys('rel/x') is None and TP.cd_keys('') is None)
    check('request: only the last newline ends it', TP.read_request(b'CD\t/a b \n') == '/a b '
          and TP.read_request(b'CD\t/a\nb\n') == '/a\nb' and TP.read_request(b'XX\t/a\n') is None)

    # ---- end to end: real termproxy + real bash on a pseudo-terminal
    rc = SB + '/rc'
    with open(rc, 'w') as f:
        f.write("PS1='$ '\nPS2='> '\nHISTFILE=/dev/null\nset -o histexpand\n")
    sock = SB + '/t.sock'
    out = SB + '/out'
    dirs = []
    for i, n in enumerate(HOSTILE):
        d = os.path.join(SB, 'w', n)
        os.makedirs(d)
        dirs.append(d)
    raw = os.path.join(os.fsencode(SB), b'w', b'l\xff\xfe\x03x')     # not UTF-8 at all
    os.makedirs(raw)
    dirs.append(os.fsdecode(raw))
    env = dict(os.environ, HOME=H, TERM='dumb', LC_ALL='C.UTF-8')
    pid, master = pty.fork()
    if pid == 0:
        os.chdir(SB)
        os.execve(sys.executable, [sys.executable, os.path.join(ROOT, 'termproxy.py'), sock, rc], env)
    buf = bytearray()

    def drain(t):
        end = time.monotonic() + t
        while time.monotonic() < end:
            r, _, _ = select.select([master], [], [], 0.05)
            if r:
                try:
                    buf.extend(os.read(master, 65536))
                except OSError:
                    return

    def wait_for(cond, t=6):
        end = time.monotonic() + t
        while time.monotonic() < end:
            drain(0.05)
            if cond():
                return True
        return False

    check('termproxy started (socket)', wait_for(lambda: os.path.exists(sock)))
    import stat as _stat
    check('Wave4A: termproxy socket created with 0600 permissions',
          _stat.S_IMODE(os.stat(sock).st_mode) == 0o600, oct(_stat.S_IMODE(os.stat(sock).st_mode)))
    drain(0.5)

    def ask_cd(path):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1)
        s.connect(sock)
        s.sendall(('CD\t' + path + '\n').encode('utf-8', 'surrogateescape'))   # as panels.TerminalPanel.follow
        s.close()

    for d in dirs:
        try:
            os.unlink(out)
        except OSError:
            pass
        ask_cd(d)
        drain(0.8)                         # termproxy types the cd at the next idle prompt
        os.write(master, b"pwd > '" + os.fsencode(out) + b"'\r")
        got = wait_for(lambda: os.path.exists(out) and open(out, 'rb').read().endswith(b'\n'))
        here = open(out, 'rb').read()[:-1] if got else b''
        check('cd into %r: the shell is in exactly that folder' % os.path.basename(d), here == os.fsencode(d),
              (here, bytes(buf[-300:])))
        check('cd into %r: nothing else ran' % os.path.basename(d), not pwned(), pwned())
    os.write(master, b'exit\r')
    drain(1)
    try:
        os.kill(pid, signal.SIGTERM)       # our own child, by pid
    except ProcessLookupError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    os.close(master)

    # ---- service-menu actions: argument list, no shell
    import extras as XT
    rec = SB + '/argv'
    prog = SB + '/bin/record args'                 # a blank in the program's own path too
    os.makedirs(SB + '/bin')
    with open(prog, 'w') as f:
        f.write('#!%s\nimport sys, os\nopen(%r, "wb").write(b"\\0".join(os.fsencode(a) for a in sys.argv[1:]))\n'
                % (sys.executable, rec))
    os.chmod(prog, 0o755)
    files = [os.path.join(SB, 'w', HOSTILE[i]) for i in (0, 1, 2, 3)] + [SB + '/w/%f %u %F', SB + '/w/50%%']
    for p in files[-2:]:
        open(p, 'w').close()

    def run(exec_line, paths):
        try:
            os.unlink(rec)
        except OSError:
            pass
        started = XT.run_service_action({'exec': exec_line, 'name': 'N', 'icon': ''}, paths)
        end = time.monotonic() + 5
        while time.monotonic() < end and not os.path.exists(rec):
            time.sleep(0.02)
        time.sleep(0.1)
        return started, ([os.fsdecode(a) for a in open(rec, 'rb').read().split(b'\0')] if os.path.exists(rec) else None)

    q = '"' + prog.replace('\\', '\\\\').replace('"', '\\"') + '"'
    started, got = run(q + ' %F', files)
    check('action %F: every file is one argument, as it is', started and got == files, got)
    started, got = run(q + ' --file=%f %u', files)
    check('action --file=%f %u: the first file, plain', got == ['--file=' + files[0], 'file://' + XT.urllib.parse.quote(files[0])], got)
    started, got = run(q + ' %f', [files[4]])
    check('action: a name holding %u / %F is not read again', got == [files[4]], got)
    started, got = run(q + ' 100%% %c', [files[5]])
    check('action: %% and %c', got == ['100%', 'N'], got)
    # a quoted script with a code in it (not allowed by the specification): never filled in
    started, got = run('sh -c "touch %f; ' + q.replace('"', '\\"') + ' done" ignored', [files[0]])
    time.sleep(0.3)
    check('action sh -c "... %f": the name never becomes shell code', not pwned(), pwned())
    check('exec tokens: quotes and escapes', XT.exec_tokens('"/a b/c" x\\ y \'p q\' "e\\"f"') ==
          [('/a b/c', True), ('x y', False), ('p q', True), ('e"f', True)], XT.exec_tokens('"/a b/c" x\\ y \'p q\' "e\\"f"'))
    try:
        XT.exec_tokens('"open')
        check('exec tokens: an open quote is refused', False)
    except ValueError:
        check('exec tokens: an open quote is refused', True)
    check('action with an open quote does not start', XT.run_service_action({'exec': '"x %f'}, files[:1]) is False)
    check('nothing outside the sandbox: no PWNED anywhere in it', not pwned(), pwned())

    # ---- Wave 4A Item 6: termproxy runtime_sock_dir + SO_PEERCRED
    import stat as _stat, struct as _struct
    _xdg_rt = SB + '/rt_xdg'
    os.makedirs(_xdg_rt, mode=0o700, exist_ok=True)
    _prev_xdg = os.environ.get('XDG_RUNTIME_DIR')
    _prev_tmp = os.environ.get('TMPDIR')
    os.environ['XDG_RUNTIME_DIR'] = _xdg_rt
    d_xdg = TP.runtime_sock_dir()
    check('Wave4A: runtime_sock_dir uses $XDG_RUNTIME_DIR/nfua/explorer with 0700',
          d_xdg == os.path.join(_xdg_rt, 'nfua', 'explorer')
          and _stat.S_IMODE(os.stat(d_xdg).st_mode) == 0o700
          and os.stat(d_xdg).st_uid == os.geteuid(), d_xdg)
    os.environ.pop('XDG_RUNTIME_DIR', None)
    _tmp_fb = SB + '/tmp_fb'
    os.makedirs(_tmp_fb, exist_ok=True)
    os.environ['TMPDIR'] = _tmp_fb
    tempfile.tempdir = None
    d_fb = TP.runtime_sock_dir()
    check('Wave4A: runtime_sock_dir fallback without XDG_RUNTIME_DIR uses private 0700 dir in tempdir',
          d_fb.startswith(_tmp_fb) and _stat.S_IMODE(os.stat(d_fb).st_mode) == 0o700
          and os.stat(d_fb).st_uid == os.geteuid(), d_fb)
    if _prev_xdg is not None:
        os.environ['XDG_RUNTIME_DIR'] = _prev_xdg
    if _prev_tmp is not None:
        os.environ['TMPDIR'] = _prev_tmp
    else:
        os.environ.pop('TMPDIR', None)
    tempfile.tempdir = None

    sa, sb_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        check('Wave4A: SO_PEERCRED accepts matching UID', TP.peer_allowed(sa) is True)
    finally:
        sa.close(); sb_sock.close()

    class _FakeConn:
        def getsockopt(self, lvl, opt, ln):
            return _struct.pack('3i', 99999, os.geteuid() + 1, os.getegid())

    check('Wave4A: SO_PEERCRED rejects mismatched UID', TP.peer_allowed(_FakeConn()) is False)
finally:
    shutil.rmtree(SB, ignore_errors=True)
print('%d checks -> %s' % (count, 'ALL OK' if ok else 'SOME FAILED'), flush=True)
sys.exit(0 if ok else 1)
