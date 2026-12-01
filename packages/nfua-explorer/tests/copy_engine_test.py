"""Edge-case tests of core.FileJob copy/move (no GUI).  Every path is fenced to a
throwaway folder in ~/.cache, removed at the end.
    python3 tests/copy_engine_test.py        (prints PASS/FAIL per check, exit 1 on failure)"""
import errno, os, stat, sys, time, shutil, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer')      # offscreen forced, no DISPLAY, no session bus, throwaway HOME
import core

SB = tempfile.mkdtemp(prefix='w10eng-', dir=os.path.expanduser('~/.cache'))
REAL = os.path.realpath(SB)
FAILS = []


def fenced(*ps):
    for p in ps:
        assert os.path.realpath(p).startswith(REAL + os.sep), f'outside sandbox: {p}'


def check(cond, msg, detail=None):
    print(('PASS ' if cond else 'FAIL ') + msg + ('' if cond or detail is None else f'  {detail!r}'))
    if not cond:
        FAILS.append(msg)


def fresh(name):
    d = os.path.join(SB, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(data)


def read(p):
    with open(p, 'rb') as f:
        return f.read()


def job(mode, srcs, dst, answer=None):
    fenced(*srcs, dst)
    j = core.FileJob(mode, srcs, dst)
    if answer:
        j.conflict.connect(lambda s, d: j.answer(answer, False))   # same thread: direct call
    return j


def no_parts(d):
    return not [n for root, _ds, fs in os.walk(d) for n in fs if n.endswith('.nfxpart')]


try:
    # 1 metadata, mode and xattr tags survive
    t = fresh('t1'); src = t + '/src/a.txt'; write(src, b'hello' * 1000)
    os.chmod(src, 0o640); os.utime(src, ns=(1_600_000_000_000_000_000, 1_600_000_000_123_456_789))
    try:
        os.setxattr(src, 'user.xdg.tags', b'red')
        has_x = True
    except OSError:
        has_x = False
    os.makedirs(t + '/dst'); j = job('copy', [src], t + '/dst'); j.run()
    d = t + '/dst/a.txt'; st = os.stat(d)
    check(read(d) == read(src) and not j.errors, 'copy: content identical')
    check(st.st_mtime_ns == 1_600_000_000_123_456_789 and (st.st_mode & 0o777) == 0o640, 'copy: mtime and mode kept')
    check(not has_x or os.getxattr(d, 'user.xdg.tags') == b'red', 'copy: xattr tag kept')
    check(j.items_done == j.items_total == 1 and j.done == j.total, 'copy: counters complete')

    # 2 kernel copy unavailable (EXDEV) and kernel copy reporting 0 -> read/write fallback
    real_cfr = os.copy_file_range
    for label, fake in (('EXDEV', lambda *a: (_ for _ in ()).throw(OSError(errno.EXDEV, 'x'))),
                        ('returns 0', lambda *a: 0)):
        t = fresh('t2'); src = t + '/src/b.bin'; data = os.urandom(9 << 20); write(src, data)
        os.makedirs(t + '/dst'); os.copy_file_range = fake
        try:
            j = job('copy', [src], t + '/dst'); j.run()
        finally:
            os.copy_file_range = real_cfr
        check(read(t + '/dst/b.bin') == data and not j.errors, f'fallback when kernel copy {label}')

    # 3 kernel copy fails half way (EXDEV after the first chunk) -> continues correctly
    t = fresh('t3'); src = t + '/src/c.bin'; data = os.urandom(40 << 20); write(src, data)
    os.makedirs(t + '/dst'); calls = [0]
    def flaky(fi, fo, n, *a):
        calls[0] += 1
        if calls[0] > 1:
            raise OSError(errno.EXDEV, 'x')
        return real_cfr(fi, fo, n, *a)
    os.copy_file_range = flaky
    try:
        j = job('copy', [src], t + '/dst'); j.run()
    finally:
        os.copy_file_range = real_cfr
    check(read(t + '/dst/c.bin') == data, 'kernel copy failing mid-file: rest copied by read/write, file intact')

    # 4 replace keeps the old file when the copy is cancelled; no .nfxpart left
    t = fresh('t4'); src = t + '/src/v.bin'; write(src, os.urandom(64 << 20))
    write(t + '/dst/v.bin', b'OLD CONTENT')
    j = job('copy', [src], t + '/dst', answer='replace')
    orig_tick = core.FileJob._tick
    def cancel_mid(self, name, force=False):
        if self.done > (16 << 20):
            self.cancelled = True
        orig_tick(self, name, force)
    core.FileJob._tick = cancel_mid
    try:
        j.run()
    finally:
        core.FileJob._tick = orig_tick
    check(read(t + '/dst/v.bin') == b'OLD CONTENT' and no_parts(t), 'cancelled replace: old file untouched, no partial file')

    # 5 replace that finishes swaps the file; skip leaves it; keep both numbers it
    for answer, expect in (('replace', 'new'), ('skip', 'old'), ('keep', 'both')):
        t = fresh('t5' + answer); write(t + '/src/k.txt', b'new'); write(t + '/dst/k.txt', b'old')
        j = job('copy', [t + '/src/k.txt'], t + '/dst', answer=answer); j.run()
        names = sorted(os.listdir(t + '/dst'))
        if expect == 'both':
            ok = names == ['k (2).txt', 'k.txt'] and read(t + '/dst/k (2).txt') == b'new' and read(t + '/dst/k.txt') == b'old'
        else:
            ok = names == ['k.txt'] and read(t + '/dst/k.txt') == expect.encode()
        check(ok and no_parts(t) and j.items_done == 1, f'conflict answer {answer}')

    # 6 symlinks are copied as links (also over an existing name)
    t = fresh('t6'); os.makedirs(t + '/src'); os.symlink('target-elsewhere', t + '/src/link')
    write(t + '/dst/link', b'file in the way')
    j = job('copy', [t + '/src/link'], t + '/dst', answer='replace'); j.run()
    check(os.path.islink(t + '/dst/link') and os.readlink(t + '/dst/link') == 'target-elsewhere', 'symlink copied as link, replacing a file')

    # 7 empty files and empty folders: finishes, counted, 100 %
    t = fresh('t7'); os.makedirs(t + '/src/emptydir/inner'); write(t + '/src/e1', b''); write(t + '/src/emptydir/e2', b'')
    os.makedirs(t + '/dst'); j = job('copy', [t + '/src'], t + '/dst'); j.run()
    check(os.path.isdir(t + '/dst/src/emptydir/inner') and os.path.isfile(t + '/dst/src/emptydir/e2')
          and j.total == 0 and j.items_total == 2 and j.items_done == 2 and j.measured, 'empty files and folders')

    # 8 unreadable file: error reported, the others copied, no partial
    if os.geteuid() != 0:
        t = fresh('t8'); write(t + '/src/ok1', b'1'); write(t + '/src/secret', b's'); write(t + '/src/ok2', b'2')
        os.chmod(t + '/src/secret', 0)
        os.makedirs(t + '/dst'); j = job('copy', [t + '/src'], t + '/dst'); j.run()
        os.chmod(t + '/src/secret', 0o600)
        check(len(j.errors) == 1 and 'secret' in j.errors[0] and os.path.exists(t + '/dst/src/ok1')
              and os.path.exists(t + '/dst/src/ok2') and not os.path.exists(t + '/dst/src/secret'), 'unreadable file: one error, rest copied')

    # 9 disk full in the middle: error, partial file removed
    t = fresh('t9'); write(t + '/src/big', os.urandom(40 << 20)); os.makedirs(t + '/dst'); n = [0]
    def full(fi, fo, size, *a):
        n[0] += 1
        if n[0] > 1:
            raise OSError(errno.ENOSPC, 'No space left on device')
        return real_cfr(fi, fo, size, *a)
    os.copy_file_range = full
    try:
        j = job('copy', [t + '/src/big'], t + '/dst'); j.run()
    finally:
        os.copy_file_range = real_cfr
    check(j.errors and 'No space' in j.errors[0] and not os.listdir(t + '/dst'), 'disk full: error shown, no partial file')

    # 10 move across drives (rename fails with EXDEV) -> copy + delete source
    t = fresh('t10'); write(t + '/src/m/a', b'A' * 5000); write(t + '/src/m/sub/b', b'B'); os.makedirs(t + '/dst')
    real_rename, real_replace = os.rename, os.replace
    def xdev(a, b, **k):
        if os.path.realpath(a).startswith(REAL + '/t10/src'):
            raise OSError(errno.EXDEV, 'cross-device')
        return real_replace(a, b, **k)
    os.rename = os.replace = xdev
    try:
        j = job('move', [t + '/src/m'], t + '/dst'); j.run()
    finally:
        os.rename, os.replace = real_rename, real_replace
    check(not os.path.exists(t + '/src/m') and read(t + '/dst/m/a') == b'A' * 5000 and read(t + '/dst/m/sub/b') == b'B'
          and not j.errors, 'move across drives: copied, source removed')

    # 11 folder into itself is refused
    t = fresh('t11'); write(t + '/f/x', b'x')
    j = job('copy', [t + '/f'], t + '/f/'); j.run()
    check(j.errors and 'subfolder' in j.errors[0], 'copy folder into itself refused')

    # 12 long unicode names (255 bytes)
    t = fresh('t12'); name = ('файл-' * 40)[:120] + '.txt'
    while len(name.encode()) > 255:
        name = name[1:]
    write(t + '/src/' + name, b'u'); os.makedirs(t + '/dst')
    j = job('copy', [t + '/src/' + name], t + '/dst'); j.run()
    check(os.path.exists(t + '/dst/' + name) and not j.errors, 'long unicode file name')

    # 13 pause blocks the worker; cancel while paused ends it at once
    t = fresh('t13'); write(t + '/src/p', os.urandom(64 << 20)); os.makedirs(t + '/dst')
    j = job('copy', [t + '/src/p'], t + '/dst'); j.paused = True
    th = threading.Thread(target=j.run); th.start(); time.sleep(0.5)
    stuck = j.done
    j.cancel(); th.join(5)
    check(stuck == 0 and not th.is_alive() and not os.listdir(t + '/dst'), 'paused worker copies nothing; cancel while paused ends it')

    # 14 copy into the same folder makes "name - Copy"
    t = fresh('t14'); write(t + '/doc.txt', b'd')
    j = job('copy', [t + '/doc.txt'], t); j.run()
    names = os.listdir(t)
    check(len(names) == 2 and all(read(t + '/' + n) == b'd' for n in names) and not j.errors,
          f'copy into same folder creates a copy {sorted(names)}')
    # 15 steady write (big files written to disk as they are copied): content right,
    #    windows actually flushed, falls back cleanly when the file system refuses
    old = (core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK)
    core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK = 4 << 20, 2 << 20, 1 << 20
    real_sync = core.sync_range
    try:
        calls = []
        core.sync_range = lambda fd, off, n, fl: (calls.append((off, n, fl)), real_sync(fd, off, n, fl))[1]
        t = fresh('t15'); data = os.urandom(23 << 20); write(t + '/src/s.bin', data); os.makedirs(t + '/dst')
        j = job('copy', [t + '/src/s.bin'], t + '/dst'); j.run()
        waits = [c for c in calls if c[2] & 4]
        check(read(t + '/dst/s.bin') == data and not j.errors and len(waits) >= 8
              and all(c[0] + c[1] <= len(data) for c in calls), f'steady write: content intact, {len(waits)} windows flushed')
        def refuse(*a):
            raise OSError(errno.EINVAL, 'not supported')
        core.sync_range = refuse
        t = fresh('t15b'); write(t + '/src/s.bin', data); os.makedirs(t + '/dst')
        j = job('copy', [t + '/src/s.bin'], t + '/dst'); j.run()
        check(read(t + '/dst/s.bin') == data and not j.errors, 'steady write refused by file system: plain copy, intact')
        core.sync_range = real_sync
        t = fresh('t15c'); write(t + '/src/s.bin', data); os.makedirs(t + '/dst')
        j = job('copy', [t + '/src/s.bin'], t + '/dst')
        orig_tick = core.FileJob._tick
        def cancel_mid(self, name, force=False):
            if self.done > (9 << 20):
                self.cancelled = True
            orig_tick(self, name, force)
        core.FileJob._tick = cancel_mid
        try:
            j.run()
        finally:
            core.FileJob._tick = orig_tick
        check(not os.listdir(t + '/dst'), 'steady write cancelled mid-file: no partial file')
        # write step / steps in flight: every combination copies correctly and keeps
        # exactly `depth` steps in flight (RAM cache: no syncing at all)
        big = os.urandom(70 << 20)
        real_write = os.write
        real_cfr2 = os.copy_file_range
        for step, depth in ((64, 1), (128, 2), (256, 3), (512, 8), (64, 8), (1024, 4), (0, 1), (-1, 1), (-2, 1)):
            sizes = []
            if step == -1:      # plain copier within one file system: kernel copy in 512 KB steps
                os.copy_file_range = lambda fi, fo, n, *a: (sizes.append(n), real_cfr2(fi, fo, n, *a))[1]
            elif step == -2:    # plain copier across file systems: read/write in 512 KB blocks
                def nocfr(*a):
                    raise OSError(errno.EXDEV, 'cross-device')
                os.copy_file_range = nocfr
                os.write = lambda fd, b: (sizes.append(len(b)), real_write(fd, b))[1]
                step = -1
            calls = []
            core.sync_range = lambda fd, off, n, fl: (calls.append((off, n, fl)), real_sync(fd, off, n, fl))[1]
            t = fresh(f't16-{step}-{depth}'); write(t + '/src/s.bin', big); os.makedirs(t + '/dst')
            j = job('copy', [t + '/src/s.bin'], t + '/dst'); j.write_step_mb, j.write_depth = step, depth
            try:
                j.run()
            finally:
                os.write = real_write
                os.copy_file_range = real_cfr2
            starts = [c for c in calls if c[2] == 2]
            waits = [c for c in calls if c[2] & 4]
            win = core.FileJob.STEADY_WINDOW * step // 64
            ok_flight = (not calls and (step == 0 or (sizes and set(sizes) == {512 << 10}))) if step <= 0 else \
                (len(starts) - len(waits) == min(depth, len(starts)) and all(c[1] >= win for c in starts))
            check(read(t + '/dst/s.bin') == big and not j.errors and ok_flight,
                  f'step {"plain copier" if step < 0 else step or "RAM cache"} x{depth}: intact, {len(starts)} started, '
                  f'{len(waits)} waited' + (f', {len(sizes)} writes of {set(sizes)} bytes' if step < 0 else ''))
        core.sync_range = real_sync
        # changing step and depth on every 1 MB of one file (what the buttons do live)
        t = fresh('t17'); write(t + '/src/s.bin', big); os.makedirs(t + '/dst')
        j = job('copy', [t + '/src/s.bin'], t + '/dst')
        orig_tick = core.FileJob._tick
        steps, depths = core.FileJob.WRITE_STEPS, core.FileJob.WRITE_DEPTHS
        def cycle(self, name, force=False):
            k = self.done >> 20
            self.write_step_mb, self.write_depth = steps[k % len(steps)], depths[(k // 2) % len(depths)]
            orig_tick(self, name, force)
        core.FileJob._tick = cycle
        try:
            j.run()
        finally:
            core.FileJob._tick = orig_tick
        check(read(t + '/dst/s.bin') == big and not j.errors, 'switching write mode on every step: file intact')
    finally:
        core.sync_range = real_sync
        core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK = old
    # --- fixes from the 2026-11-11 code review ---
    # merge move: a subfolder renamed whole is counted (progress reaches 100 %)
    t = fresh('t20'); write(t + '/s/A/sub/f', b'x' * (1 << 20)); write(t + '/s/A/g', b'y' * 1000)
    os.makedirs(t + '/d/A')
    j = job('move', [t + '/s/A'], t + '/d'); j.run()
    check(not j.errors and j.done == j.total and j.items_done == j.items_total == 2
          and read(t + '/d/A/sub/f') == b'x' * (1 << 20), f'merge move counted fully {j.done}/{j.total} {j.items_done}/{j.items_total}')

    # a real disk error during steady write fails the file; a cross-drive move keeps the source
    old = (core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK)
    core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK = 4 << 20, 2 << 20, 1 << 20
    real_sync = core.sync_range
    real_rename, real_replace = os.rename, os.replace
    try:
        n = [0]
        def eio(fd, off, ln, fl):
            n[0] += 1
            if n[0] > 3:
                raise OSError(errno.EIO, 'Input/output error')
            return real_sync(fd, off, ln, fl)
        core.sync_range = eio
        t = fresh('t21'); data = os.urandom(23 << 20); write(t + '/src/m.bin', data); os.makedirs(t + '/dst')
        def xdev(a, b, **k):
            if '/t21/src' in os.path.realpath(a):
                raise OSError(errno.EXDEV, 'cross-device')
            return real_replace(a, b, **k)
        os.rename = os.replace = xdev
        try:
            j = job('move', [t + '/src/m.bin'], t + '/dst'); j.run()
        finally:
            os.rename, os.replace = real_rename, real_replace
        check(j.errors and 'Input/output' in j.errors[0] and read(t + '/src/m.bin') == data
              and not os.listdir(t + '/dst'), 'disk error during steady write: file fails, source kept, no partial copy')
    finally:
        core.sync_range = real_sync
        core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK = old

    # error when closing the copy (SMB reports delayed write errors there): no partial file
    t = fresh('t22'); write(t + '/src/c.bin', os.urandom(3 << 20)); os.makedirs(t + '/dst')
    real_open, real_close = os.open, os.close
    dst_fds = set()
    def rec_open(p, flags, *a, **k):
        fd = real_open(p, flags, *a, **k)
        if '/t22/dst' in str(p) and flags & os.O_WRONLY:
            dst_fds.add(fd)
        return fd
    def bad_close(fd):
        real_close(fd)
        if fd in dst_fds:
            dst_fds.discard(fd)
            raise OSError(errno.EIO, 'Input/output error')
    os.open, os.close = rec_open, bad_close
    try:
        j = job('copy', [t + '/src/c.bin'], t + '/dst'); j.run()
    finally:
        os.open, os.close = real_open, real_close
    check(j.errors and not os.listdir(t + '/dst'), f'error on close: reported, no partial file {os.listdir(t + "/dst")}')

    # replace whose final rename fails: old file kept, no hidden .nfxpart left
    t = fresh('t23'); write(t + '/src/r.txt', b'new'); write(t + '/dst/r.txt', b'old')
    def deny(a, b, **k):
        if str(a).endswith('.nfxpart'):
            raise OSError(errno.EACCES, 'Permission denied')
        return real_replace(a, b, **k)
    os.replace = deny
    try:
        j = job('copy', [t + '/src/r.txt'], t + '/dst', answer='replace'); j.run()
    finally:
        os.replace = real_replace
    check(j.errors and read(t + '/dst/r.txt') == b'old' and no_parts(t), 'failed replace: old file kept, no .nfxpart left')

    # 7-Zip / tar job cancelled while queued never starts its process
    import extras
    spawned = []
    real_popen = extras.subprocess.Popen
    extras.subprocess.Popen = lambda *a, **k: spawned.append(a) or real_popen(['true'])
    try:
        t = fresh('t24'); write(t + '/f.txt', b'z')
        aj = extras.ArchiveJob('compress', [t + '/f.txt'], t + '/out.tar.gz', 'tar.gz')
        aj.cancel(); aj.run()
        aj2 = extras.ArchiveJob('compress', [t + '/f.txt'], t + '/out.7z', '7z')
        aj2.cancel(); aj2.run()
    finally:
        extras.subprocess.Popen = real_popen
    check(not spawned and not os.path.exists(t + '/out.tar.gz'), f'cancelled archive job never runs tar/7z {spawned}')
    # --- pipeline audit 2026-11-11 ---
    import socket, types, subprocess
    def run_timed(j, secs=10):
        th = threading.Thread(target=j.run, daemon=True); th.start(); th.join(secs); return not th.is_alive()

    # named pipe / socket inside a copied folder: no hang; pipe recreated, socket reported
    t = fresh('a1'); write(t + '/src/ok.txt', b'x'); os.mkfifo(t + '/src/pipe', 0o640)
    sk = socket.socket(socket.AF_UNIX); sk.bind(t + '/src/sock'); os.makedirs(t + '/dst')
    j = job('copy', [t + '/src'], t + '/dst'); fin = run_timed(j, 6); sk.close()
    if not fin:
        j.cancel(); fd = os.open(t + '/src/pipe', os.O_WRONLY | os.O_NONBLOCK); os.close(fd)
    check(fin and read(t + '/dst/src/ok.txt') == b'x' and stat.S_ISFIFO(os.lstat(t + '/dst/src/pipe').st_mode)
          and len(j.errors) == 1 and 'socket' in j.errors[0] and not os.path.lexists(t + '/dst/src/sock'),
          f'named pipe recreated, socket reported, no hang {j.errors}')
    os.makedirs(t + '/zip'); j = job('zip', [t + '/src'], t + '/zip/a.zip'); fin = run_timed(j, 6)
    check(fin and os.path.exists(t + '/zip/a.zip') and len(j.errors) == 2, f'zip skips pipe and socket without hanging {j.errors}')

    # replacing a file whose name is at the 255-byte limit
    t = fresh('a2'); name = 'n' * 251 + '.txt'; write(t + '/src/' + name, b'new'); write(t + '/dst/' + name, b'old')
    j = job('copy', [t + '/src/' + name], t + '/dst', answer='replace'); j.run()
    check(read(t + '/dst/' + name) == b'new' and not j.errors and no_parts(t), f'replace works for a 255-byte name {j.errors[:1]}')

    # "same folder" reached through a symlink: a copy is made, nothing is asked
    t = fresh('a3'); write(t + '/real/doc.txt', b'd'); os.symlink(t + '/real', t + '/link')
    asked = []
    j = job('copy', [t + '/real/doc.txt'], t + '/link'); j.conflict.connect(lambda s, d: (asked.append(d), j.answer('replace', False))); j.run()
    check(sorted(os.listdir(t + '/real')) == ['doc - Copy.txt', 'doc.txt'] and not asked and not j.errors, f'same folder via symlink makes a copy {sorted(os.listdir(t + "/real"))}')
    j = job('move', [t + '/real/doc.txt'], t + '/link'); j.run()
    check(os.path.exists(t + '/real/doc.txt') and not j.errors, 'move into its own folder via symlink: nothing happens')
    # the same file through a hard link in another folder: refused, not "replaced"
    os.makedirs(t + '/other'); os.link(t + '/real/doc.txt', t + '/other/doc.txt'); asked = []
    j = job('copy', [t + '/real/doc.txt'], t + '/other'); j.conflict.connect(lambda s, d: (asked.append(d), j.answer('replace', False))); j.run()
    check(j.errors and 'same file' in j.errors[0] and not asked and read(t + '/real/doc.txt') == b'd', f'same file via hard link refused {j.errors}')
    # a folder in the way of a file: asked; Keep both / Skip work, "Replace" can't touch the folder
    for answer in ('keep', 'skip', 'replace'):
        t = fresh('a4' + answer); write(t + '/src/x', b'f'); write(t + '/dst/x/inside', b'i'); asked = []
        j = job('copy', [t + '/src/x'], t + '/dst'); j.conflict.connect(lambda s, d: (asked.append(d), j.answer(answer, False))); j.run()
        folder_ok = read(t + '/dst/x/inside') == b'i'
        if answer == 'keep':
            ok = not j.errors and read(t + '/dst/x (2)') == b'f'
        elif answer == 'skip':
            ok = not j.errors and sorted(os.listdir(t + '/dst')) == ['x']
        else:
            ok = j.errors and 'in the way' in j.errors[0] and sorted(os.listdir(t + '/dst')) == ['x']
        check(asked and folder_ok and ok, f'folder in the way, answer {answer}: asked, folder untouched {j.errors[:1]}')

    # sparse files keep their holes (start, middle, end), in every copy path
    def make_sparse(p):
        with open(p, 'wb') as f:
            f.seek(8 << 20); f.write(os.urandom(300000)); f.seek(40 << 20); f.write(os.urandom(5 << 20))
            f.seek(90 << 20); f.write(b'tail'); f.truncate(120 << 20)
    real_cfr3 = os.copy_file_range
    for label, patch, step in (('kernel copy', None, 64), ('read/write fallback', 'exdev', 64), ('plain copier', None, -1), ('plain copier fallback', 'exdev', -1)):
        t = fresh('a5'); os.makedirs(t + '/src'); make_sparse(t + '/src/disk.img'); os.makedirs(t + '/dst')
        if patch:
            def nocfr(*a):
                raise OSError(errno.EXDEV, 'x')
            os.copy_file_range = nocfr
        try:
            j = job('copy', [t + '/src/disk.img'], t + '/dst'); j.write_step_mb = step; j.run()
        finally:
            os.copy_file_range = real_cfr3
        a, b = os.stat(t + '/src/disk.img'), os.stat(t + '/dst/disk.img')
        same = subprocess.run(['cmp', '-s', t + '/src/disk.img', t + '/dst/disk.img']).returncode == 0
        check(same and b.st_size == a.st_size and b.st_blocks * 512 < 12 << 20 and j.done == j.total and not j.errors,
              f'sparse file via {label}: identical, {b.st_blocks * 512 >> 20} MB on disk of {b.st_size >> 20} MB (source {a.st_blocks * 512 >> 20} MB)')
    # a sparse file that is ONLY a hole
    t = fresh('a6'); os.makedirs(t + '/src'); os.makedirs(t + '/dst')
    with open(t + '/src/empty.img', 'wb') as f: f.truncate(64 << 20)
    j = job('copy', [t + '/src/empty.img'], t + '/dst'); j.run()
    b = os.stat(t + '/dst/empty.img')
    check(b.st_size == 64 << 20 and b.st_blocks == 0 and j.done == j.total and not j.errors, 'all-hole file: size kept, nothing written')

    # setuid / setgid bits are not kept on a copy of somebody else's file
    t = fresh('a7'); write(t + '/f', b'x'); fi = os.open(t + '/f', os.O_RDONLY); fo = os.open(t + '/g', os.O_WRONLY | os.O_CREAT, 0o600)
    st0 = os.stat(t + '/f')
    fake = types.SimpleNamespace(st_mode=stat.S_IFREG | 0o6755, st_uid=0, st_atime_ns=st0.st_atime_ns, st_mtime_ns=st0.st_mtime_ns)
    core.FileJob._copy_meta(fi, fo, fake); m_other = os.fstat(fo).st_mode & 0o7777
    fake.st_uid = os.geteuid(); core.FileJob._copy_meta(fi, fo, fake); m_own = os.fstat(fo).st_mode & 0o7777
    os.close(fi); os.close(fo)
    check(m_other == 0o755 and m_own & 0o4000, f"setuid dropped for another user's file ({oct(m_other)}), kept for your own ({oct(m_own)})")

    # big files: the tail is flushed before "done"; an error there fails the file and a move keeps the source
    old = (core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK)
    core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK = 4 << 20, 2 << 20, 1 << 20
    real_fds, real_rename, real_replace = os.fdatasync, os.rename, os.replace
    try:
        synced = []
        os.fdatasync = lambda fd: (synced.append(fd), real_fds(fd))[1]
        t = fresh('a8'); data = os.urandom(11 << 20); write(t + '/src/b.bin', data); write(t + '/src/small.bin', b's' * 1000); os.makedirs(t + '/dst')
        j = job('copy', [t + '/src'], t + '/dst'); j.run()
        check(len(synced) == 1 and read(t + '/dst/src/b.bin') == data and not j.errors, f'big file flushed once at the end, small file not ({len(synced)} flushes)')
        synced.clear(); j = job('copy', [t + '/src/b.bin'], t); j.write_step_mb = 0; j.run()
        check(not synced, 'RAM cache mode: no flush (unchanged)')
        def bad_sync(fd):
            raise OSError(errno.EIO, 'Input/output error')
        os.fdatasync = bad_sync
        def xdev(a, b, **k):
            if '/a9/src' in os.path.realpath(a):
                raise OSError(errno.EXDEV, 'cross-device')
            return real_replace(a, b, **k)
        os.rename = os.replace = xdev
        t = fresh('a9'); write(t + '/src/m.bin', data); os.makedirs(t + '/dst')
        j = job('move', [t + '/src/m.bin'], t + '/dst'); j.run()
        check(j.errors and read(t + '/src/m.bin') == data and not os.listdir(t + '/dst'), 'write error in the tail of a moved big file: source kept, no partial copy')
    finally:
        os.fdatasync, os.rename, os.replace = real_fds, real_rename, real_replace
        core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW, core.FileJob.COPY_CHUNK = old

    # a cancel that races with a question never leaves the worker waiting
    t = fresh('a10'); write(t + '/src/q', b'1'); write(t + '/dst/q', b'2')
    j = job('copy', [t + '/src/q'], t + '/dst')
    th = threading.Thread(target=j.run, daemon=True); th.start()
    end = time.time() + 5
    while not j.asking and time.time() < end: time.sleep(0.01)
    j.cancelled = True                       # cancelled, but the wake-up (event.set) got lost
    th.join(3)
    check(j.asking is False and not th.is_alive() and read(t + '/dst/q') == b'2', 'cancel during a Replace question: worker stops, file untouched')
    # batched flush before a move between drives deletes the originals
    real_rename, real_replace, real_sync = os.rename, os.replace, core.sync_fs
    def xdev(a, b, **k):
        if '/fl/src' in os.path.realpath(a):
            raise OSError(errno.EXDEV, 'cross-device')
        return real_replace(a, b, **k)
    syncs = []
    def seen_sync(path):
        fenced(path)
        syncs.append(sorted(os.listdir(SB + '/fl/src/m')) if os.path.isdir(SB + '/fl/src/m') else None)
        real_sync(path)
    old_files = core.FileJob.FLUSH_FILES
    os.rename = os.replace = xdev
    core.sync_fs = seen_sync
    try:
        core.FileJob.FLUSH_FILES = 10
        t = fresh('fl')
        for i in range(25):
            write(t + f'/src/m/d{i % 3}/f{i}', b'x' * (i + 1))
        os.makedirs(t + '/dst')
        j = job('move', [t + '/src/m'], t + '/dst'); j.run()
        ok = all(read(t + f'/dst/m/d{i % 3}/f{i}') == b'x' * (i + 1) for i in range(25))
        check(ok and not os.path.exists(t + '/src/m') and not j.errors and len(syncs) == 3,
              f'flushed move: all copied, originals and folders gone, 3 batches of 10 (got {len(syncs)})')
        check(syncs and syncs[0] == ['d0', 'd1', 'd2'], 'flushed move: originals still there when the first flush runs')
        # flush fails: originals stay
        syncs.clear()
        def bad_sync(path):
            raise OSError(errno.EIO, 'I/O error')
        core.sync_fs = bad_sync
        t = fresh('fl'); write(t + '/src/m/a', b'A'); write(t + '/src/m/b', b'B'); os.makedirs(t + '/dst')
        j = job('move', [t + '/src/m'], t + '/dst'); j.run()
        check(j.errors and 'kept' in j.errors[0] and read(t + '/src/m/a') == b'A' and read(t + '/dst/m/b') == b'B',
              'flush fails: originals kept, error shown')
        # quick mode: no flush, each original deleted at once
        core.sync_fs = seen_sync
        t = fresh('fl'); write(t + '/src/m/a', b'A'); write(t + '/src/m/s/b', b'B'); os.makedirs(t + '/dst')
        j = job('move', [t + '/src/m'], t + '/dst'); j.flush_moves = False; j.run()
        check(not syncs and not os.path.exists(t + '/src/m') and read(t + '/dst/m/s/b') == b'B' and not j.errors,
              'quick move: no flush, source removed')
        # switched to quick in the middle: earlier batch still deleted, empty folders removed
        t = fresh('fl')
        for i in range(15):
            write(t + f'/src/m/s/f{i}', b'y')
        os.makedirs(t + '/dst')
        j = job('move', [t + '/src/m'], t + '/dst')
        real_moved = j._moved
        def switch(src, dst, size):
            real_moved(src, dst, size)
            if len(j._pending) == 5:
                j.flush_moves = False
        j._moved = switch
        j.run()
        check(not os.path.exists(t + '/src/m') and len(os.listdir(t + '/dst/m/s')) == 15 and not j.errors,
              'switched to quick during a move: everything moved, nothing left behind')
        # cancel: finished files are flushed and deleted, the rest stays at the source
        syncs.clear()
        core.sync_fs = seen_sync
        core.FileJob.FLUSH_FILES = 1000
        t = fresh('fl')
        for i in range(20):
            write(t + f'/src/m/f{i:02d}', b'z' * 10)
        os.makedirs(t + '/dst')
        j = job('move', [t + '/src/m'], t + '/dst')
        real_copy = j._copy_file
        def cancel_at(src, dst, st, **k):
            if len(j._pending) == 7:
                j.cancel()
            return real_copy(src, dst, st, **k)
        j._copy_file = cancel_at
        j.run()
        left = sorted(os.listdir(t + '/src/m')); moved = sorted(os.listdir(t + '/dst/m'))
        check(len(syncs) == 1 and len(left) + len(moved) == 20 and not set(left) & set(moved) and len(moved) >= 7,
              f'cancelled move: {len(moved)} moved and flushed, {len(left)} left at the source, none in both')
    finally:
        os.rename, os.replace, core.sync_fs = real_rename, real_replace, real_sync
        core.FileJob.FLUSH_FILES = old_files

    # copies onto a network share: times set later (never on the open file), still kept
    real_fs = core.fs_type
    core.fs_type = lambda p: 'cifs' if '/net/dst' in p else real_fs(p)
    try:
        t = fresh('net')
        for i in range(30):
            write(t + f'/src/d/f{i}', b'n' * 100)
            os.utime(t + f'/src/d/f{i}', ns=(1_500_000_000_000_000_000, 1_500_000_000_000_000_000 + i))
        os.chmod(t + '/src/d/f0', 0o444)
        os.makedirs(t + '/dst')
        calls = []
        real_utime = os.utime
        def spy(p, *a, **k):
            calls.append(p); return real_utime(p, *a, **k)
        os.utime = spy
        try:
            j = job('copy', [t + '/src/d'], t + '/dst'); j.run()
        finally:
            os.utime = real_utime
        ok = all(os.stat(t + f'/dst/d/f{i}').st_mtime_ns == 1_500_000_000_000_000_000 + i for i in range(30))
        check(ok and not j.errors and not j._late, 'network copy: every file keeps its time')
        check(not any(isinstance(c, int) for c in calls), 'network copy: times never set on the open file')
        check(not os.stat(t + '/dst/d/f0').st_mode & 0o222, 'network copy: read-only source stays read-only')
        # big file on a share: steady write, but no fdatasync (= SMB FLUSH, the pause per file)
        old = core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW
        core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW = 1 << 20, 1 << 20
        fsyncs = []; real_fds = os.fdatasync
        os.fdatasync = lambda fd: (fsyncs.append(fd), real_fds(fd))
        try:
            data = os.urandom(5 << 20); write(t + '/src/big.bin', data)
            j = job('copy', [t + '/src/big.bin'], t + '/dst'); j.run()
            check(read(t + '/dst/big.bin') == data and not fsyncs and not j.errors, 'network copy: big file copied without fdatasync')
            os.makedirs(t + '/local')
            j = job('copy', [t + '/src/big.bin'], t + '/local'); j.run()
            check(read(t + '/local/big.bin') == data and fsyncs, 'local copy: big file still ends with fdatasync')
        finally:
            os.fdatasync = real_fds
            core.FileJob.STEADY_MIN, core.FileJob.STEADY_WINDOW = old
    finally:
        core.fs_type = real_fs

    # Undo records only what a job really made (wave B0 E1): Undo of a copy sends job.created
    # to the Recycle Bin, so a path that was there before must never be in it
    import extras as XT
    t = fresh('undo')
    TRASHED = []

    def fake_run(args, timeout=30, **kw):         # stand-in for `gio trash`: fenced, recorded
        import subprocess as sp
        assert args[:3] == ['gio', 'trash', '--'], args
        fenced(*args[3:])
        bin_ = os.path.join(t, 'bin'); os.makedirs(bin_, exist_ok=True)
        for x in args[3:]:
            TRASHED.append(x)
            os.rename(x, os.path.join(bin_, '%d-%s' % (len(TRASHED), os.path.basename(x))))
        return sp.CompletedProcess(args, 0, '', '')
    real_run = XT._run; XT._run = fake_run
    try:
        # a Skipped conflict: the user's own file stays out of job.created
        write(t + '/s1/a.txt', b'new'); write(t + '/d1/a.txt', b'MINE')
        j = job('copy', [t + '/s1/a.txt'], t + '/d1', answer='skip'); j.run()
        check(j.created == [] and read(t + '/d1/a.txt') == b'MINE', 'undo: a skipped conflict is not recorded')
        XT.UndoStack.reverse({'kind': 'copy', 'items': j.created})
        check(read(t + '/d1/a.txt') == b'MINE' and not TRASHED, 'undo: skipped conflict -> Undo leaves the old file')
        # the same as a move: no move pair, the old file is not moved over the source
        j = job('move', [t + '/s1/a.txt'], t + '/d1', answer='skip'); j.run()
        check(j.created == [] and j.pairs == [], 'undo: a skipped move conflict is not recorded')
        # Keep both: the new name is recorded, the old one not
        j = job('copy', [t + '/s1/a.txt'], t + '/d1', answer='keep'); j.run()
        check(j.created == [t + '/d1/a (2).txt'], 'undo: Keep both records the new name only', j.created)
        # Replace: the file was there before, so a copy does not count it as made
        write(t + '/d1/r.txt', b'old'); write(t + '/s1/r.txt', b'rep')
        j = job('copy', [t + '/s1/r.txt'], t + '/d1', answer='replace'); j.run()
        check(j.created == [] and read(t + '/d1/r.txt') == b'rep', 'undo: a replaced file is not a new item')

        # a merge into an existing folder: only the new items inside are recorded
        write(t + '/s2/F/new.txt', b'n'); write(t + '/s2/F/sub/x.txt', b'x'); write(t + '/s2/F/keep/y.txt', b'y')
        write(t + '/d2/F/mine.txt', b'MINE'); write(t + '/d2/F/keep/old.txt', b'MINE2')
        j = job('copy', [t + '/s2/F'], t + '/d2'); j.run()
        check(sorted(j.created) == sorted([t + '/d2/F/new.txt', t + '/d2/F/sub', t + '/d2/F/keep/y.txt'])
              and not j.errors, 'undo: a merge records the new items, not the existing folders', j.created)
        del TRASHED[:]
        XT.UndoStack.reverse({'kind': 'copy', 'items': [p for p in j.created if os.path.lexists(p)]})
        check(read(t + '/d2/F/mine.txt') == b'MINE' and read(t + '/d2/F/keep/old.txt') == b'MINE2'
              and not os.path.lexists(t + '/d2/F/new.txt') and not os.path.lexists(t + '/d2/F/sub')
              and not os.path.lexists(t + '/d2/F/keep/y.txt'),
              'undo: Undo of a merge copy takes the copied items only, the folder and its old files stay')
        # merge as a move: pairs are the new items, Undo puts them back, the old files stay
        write(t + '/s3/F/new.txt', b'n'); write(t + '/d3/F/mine.txt', b'MINE')
        j = job('move', [t + '/s3/F'], t + '/d3'); j.run()
        check(j.pairs == [(t + '/s3/F/new.txt', t + '/d3/F/new.txt')], 'undo: a merge move pairs only the moved item', j.pairs)
        XT.UndoStack.reverse({'kind': 'move', 'items': j.pairs})
        check(read(t + '/d3/F/mine.txt') == b'MINE' and read(t + '/s3/F/new.txt') == b'n',
              'undo: Undo of a merge move leaves the old files where they were')
        # a new folder is recorded once (not every file in it)
        write(t + '/s4/G/a/b.txt', b'b')
        os.makedirs(t + '/d4'); j = job('copy', [t + '/s4/G'], t + '/d4'); j.run()
        check(j.created == [t + '/d4/G'], 'undo: a new folder is recorded as one item', j.created)

        # an exception mid-transfer: the item never arrived, and what is at dst stays out
        write(t + '/s5/a.txt', b'new'); write(t + '/s5/b.txt', b'bbb'); os.makedirs(t + '/d5/a.txt')
        write(t + '/d5/a.txt/inner.txt', b'MINE')
        j = job('copy', [t + '/s5/a.txt', t + '/s5/b.txt'], t + '/d5', answer='replace'); j.run()
        check(j.errors and t + '/d5/a.txt' not in j.created and j.created == [t + '/d5/b.txt'],
              'undo: a failed item (folder in the way) is not recorded, the next one is', (j.created, j.errors))
        real_copy = core.FileJob._copy_file

        def boom(self, src, dst, st, replace=False):
            if src.endswith('c.txt'):
                raise OSError(errno.EIO, 'stand-in read error')
            return real_copy(self, src, dst, st, replace=replace)
        write(t + '/s5/c.txt', b'c'); write(t + '/d5/c.txt', b'MINE')
        core.FileJob._copy_file = boom
        try:
            j = job('copy', [t + '/s5/c.txt'], t + '/d5', answer='replace'); j.run()
            check(j.errors and j.created == [] and j.pairs == [] and read(t + '/d5/c.txt') == b'MINE',
                  'undo: an exception during the copy leaves the item unrecorded', (j.created, j.errors))
            # a move between drives (rename refused) whose copy fails: no pair, the source stays
            real_rep = os.replace
            os.replace = lambda a, b, **k: (_ for _ in ()).throw(OSError(errno.EXDEV, 'x'))
            os.makedirs(t + '/d5x')
            try:
                j = job('move', [t + '/s5/c.txt'], t + '/d5x'); j.run()
            finally:
                os.replace = real_rep
        finally:
            core.FileJob._copy_file = real_copy
        check(j.errors and j.created == [] and j.pairs == [] and read(t + '/s5/c.txt') == b'c',
              'undo: a failed move between drives is not recorded', (j.created, j.pairs, j.errors))
        # source == destination folder through a link: the error case never lists the source
        os.makedirs(t + '/s6/H'); write(t + '/s6/H/z.txt', b'z'); os.makedirs(t + '/d6')
        os.symlink(t + '/s6/H', t + '/d6/H')
        j = job('copy', [t + '/s6/H'], t + '/d6'); j.run()
        check(j.errors and j.created == [], 'undo: "same folder" error records nothing', (j.created, j.errors))

        # zip: a failed archive leaves the file that was there before out of job.created
        import archive as AR
        write(t + '/z/in.txt', b'i'); write(t + '/z/out.zip', b'MINE')
        real_cz = AR.create_zip
        AR.create_zip = lambda *a: (_ for _ in ()).throw(OSError(errno.ENOSPC, 'stand-in disk full'))
        try:
            j = job('zip', [t + '/z/in.txt'], t + '/z/out.zip'); j.run()
        finally:
            AR.create_zip = real_cz
        check(j.errors and j.created == [], 'undo: a failed zip does not record the old file of that name', j.created)

        # Undo of "create": an empty new folder goes, a filled one stays (and is reported)
        os.makedirs(t + '/c/empty'); os.makedirs(t + '/c/full'); write(t + '/c/full/work.txt', b'WORK')
        write(t + '/c/new.txt', b'')
        del TRASHED[:]
        redo, _touched, errors = XT.UndoStack.reverse({'kind': 'create', 'items': [t + '/c/empty', t + '/c/full', t + '/c/new.txt']})
        check(not os.path.lexists(t + '/c/empty') and not os.path.lexists(t + '/c/new.txt'),
              'undo create: the empty folder and the new file go to the bin')
        check(read(t + '/c/full/work.txt') == b'WORK' and t + '/c/full' not in TRASHED and errors
              and 'not empty' in errors[0], 'undo create: a filled folder stays and is reported', errors)
        # a link to a filled folder is just the link (Create shortcut)
        os.symlink(t + '/c/full', t + '/c/link')
        XT.UndoStack.reverse({'kind': 'create', 'items': [t + '/c/link']})
        check(not os.path.lexists(t + '/c/link') and os.path.exists(t + '/c/full/work.txt'),
              'undo create: a link goes, its target stays')
        # many items: gio gets them in batches
        calls = []
        def count_run(args, timeout=30, **kw):
            calls.append(len(args) - 3); return fake_run(args, timeout, **kw)
        XT._run = count_run
        many = []
        for i in range(1203):
            write(t + '/m/f%d' % i, b'')
            many.append(t + '/m/f%d' % i)
        XT.UndoStack.reverse({'kind': 'copy', 'items': many})
        check(calls == [500, 500, 203] and not os.listdir(t + '/m'), 'undo: 1203 items trashed in batches of 500', calls)
    finally:
        XT._run = real_run

    # NTFS names: one table, ntfs-3g included (a second definition used to drop it)
    import re as _re
    src_core = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core.py')).read()
    check(len(_re.findall(r'(?m)^NTFS_TYPES\s*=', src_core)) == 1
          and {'ntfs', 'ntfs3', 'ntfs-3g', 'fuseblk'} <= set(core.NTFS_TYPES),
          'NTFS_TYPES: defined once, with ntfs, ntfs3, ntfs-3g and fuseblk', core.NTFS_TYPES)

    # batch rename never replaces anything, also when rolling back (wave B0 E1)
    t = fresh('ren')
    for n in ('a', 'b', 'c'):
        write(t + '/' + n, n.encode())
    done, errors = core.rename_pairs([(t + '/a', t + '/b'), (t + '/b', t + '/a')])     # a swap
    check(read(t + '/a') == b'b' and read(t + '/b') == b'a' and not errors, 'rename_pairs: a swap works', errors)
    real_rn = core.rename_noreplace
    def flaky(a, b):                 # x cannot take its new name ...
        if os.path.basename(b) == 'NEWX':
            raise OSError(errno.EACCES, 'stand-in refusal')
        return real_rn(a, b)
    write(t + '/x', b'X')
    core.rename_noreplace = flaky
    try:
        done, errors = core.rename_pairs([(t + '/x', t + '/NEWX'), (t + '/c', t + '/c2')])
    finally:
        core.rename_noreplace = real_rn
    check(read(t + '/x') == b'X' and read(t + '/c2') == b'c' and done == [(t + '/c', t + '/c2')] and len(errors) == 1,
          'rename_pairs: an item that fails goes back to its old name', (done, errors))
    # ... and when its old name was taken meanwhile by another item of the batch, nothing is overwritten
    write(t + '/p', b'P'); write(t + '/q', b'Q')
    def flaky2(a, b):
        if os.path.basename(b) == 'NEWP':
            raise OSError(errno.EACCES, 'stand-in refusal')
        return real_rn(a, b)
    core.rename_noreplace = flaky2
    try:
        done, errors = core.rename_pairs([(t + '/q', t + '/p'), (t + '/p', t + '/NEWP')])
    finally:
        core.rename_noreplace = real_rn
    check(read(t + '/p') == b'Q' and read(t + '/p (2)') == b'P' and errors and 'p (2)' in errors[0],
          'rename_pairs: rollback onto a taken name keeps both (x (2)), never replaces', (sorted(os.listdir(t)), errors))
    write(t + '/m', b'M'); write(t + '/n', b'N')
    try:
        core.rename_noreplace(t + '/m', t + '/n'); refused = False
    except FileExistsError:
        refused = True
    check(refused and read(t + '/n') == b'N' and read(t + '/m') == b'M', 'rename_noreplace: an existing name is never replaced')

    # sync_fs itself works on a real folder
    core.sync_fs(SB)
    check(True, 'sync_fs runs')
finally:
    shutil.rmtree(SB, ignore_errors=True)

print('ALL OK' if not FAILS else f'{len(FAILS)} FAILED')
sys.exit(1 if FAILS else 0)
