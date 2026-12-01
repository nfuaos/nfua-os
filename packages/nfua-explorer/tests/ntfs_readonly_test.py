"""Read-only folders on NTFS (Windows marks Desktop/Documents read-only; ntfs3 makes that
'no write permission').  Builds a 64 MB NTFS image in ~/.cache, loop-mounts it with ntfs3
like mount-drives.sh does (needs passwordless sudo + mkntfs), runs copy/move/delete/trash
into and out of a read-only folder, checks the attribute is restored, unmounts, deletes.
    python3 tests/ntfs_readonly_test.py"""
import os, sys, shutil, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer')      # offscreen forced, no DISPLAY, no session bus, throwaway HOME
import core

SB = tempfile.mkdtemp(prefix='w10ntfs-', dir=os.path.expanduser('~/.cache'))
IMG, MNT = SB + '/disk.img', SB + '/mnt'
FAILS = []
def check(c, m):
    print(('PASS ' if c else 'FAIL ') + m)
    if not c: FAILS.append(m)
def sh(*a):
    return subprocess.run(a, check=True, capture_output=True, text=True)
mounted = False
try:
    with open(IMG, 'wb') as f: f.truncate(64 << 20)
    sh('mkntfs', '-q', '-F', '-f', '-L', 'W10TEST', IMG)
    os.makedirs(MNT)
    sh('sudo', '-n', 'mount', '-t', 'ntfs3', '-o', f'loop,uid={os.getuid()},gid={os.getgid()},acl,iocharset=utf8,prealloc', IMG, MNT)
    mounted = True
    check(core.fs_type(MNT) == 'ntfs3', 'image mounted as ntfs3')
    desk = MNT + '/Users/Administrator/Desktop'
    os.makedirs(desk)
    with open(desk + '/old.txt', 'w') as f: f.write('old')
    os.makedirs(desk + '/folder/sub'); open(desk + '/folder/sub/x', 'w').write('x')
    os.chmod(desk, 0o555)                       # = Windows read-only attribute
    check(not os.access(desk, os.W_OK), 'Desktop is read-only like on the real drive')
    local = SB + '/local'; os.makedirs(local)
    open(local + '/movie.mkv', 'wb').write(os.urandom(3 << 20))
    open(local + '/move-me.txt', 'w').write('m')
    def run(mode, srcs, dst=None):
        j = core.FileJob(mode, srcs, dst); j.run(); return j
    j = run('copy', [local + '/movie.mkv'], desk)
    check(not j.errors and os.path.getsize(desk + '/movie.mkv') == 3 << 20, f'copy into read-only Desktop {j.errors}')
    check(not os.access(desk, os.W_OK) and (os.stat(desk).st_mode & 0o777) == 0o555, 'read-only attribute restored after copy')
    j = run('move', [local + '/move-me.txt'], desk)
    check(not j.errors and os.path.exists(desk + '/move-me.txt') and not os.path.exists(local + '/move-me.txt'), f'move into it {j.errors}')
    j = run('move', [desk + '/old.txt'], local)
    check(not j.errors and os.path.exists(local + '/old.txt') and not os.path.exists(desk + '/old.txt'), f'move out of it (cross-drive) {j.errors}')
    os.chmod(desk + '/folder/sub', 0o555)        # nested read-only folder
    j = run('delete', [desk + '/folder'])
    check(not j.errors and not os.path.exists(desk + '/folder'), f'delete folder with read-only subfolder {j.errors}')
    j = run('delete', [desk + '/movie.mkv'])
    check(not j.errors and not os.path.exists(desk + '/movie.mkv'), f'delete file from it {j.errors}')
    check((os.stat(desk).st_mode & 0o777) == 0o555, 'still read-only after all jobs')
    # two jobs at once on the same read-only folder: it stays open until the last one ends
    a = core.FileJob('copy', [local + '/old.txt'], desk); b = core.FileJob('copy', [local + '/old.txt'], desk)
    a._writable(desk); b._writable(desk)
    a._relock()
    still_open = os.access(desk, os.W_OK)
    b._relock()
    check(still_open and (os.stat(desk).st_mode & 0o777) == 0o555 and not core._UNLOCKED,
          'two jobs share a read-only folder: relocked only after the last one')
    # a folder we do not own / not NTFS is never touched
    ro = SB + '/ext4-ro'; os.makedirs(ro); os.chmod(ro, 0o555)
    j = run('copy', [local + '/old.txt'], ro)
    check(j.errors and (os.stat(ro).st_mode & 0o777) == 0o555, 'read-only folder on ext4 is left alone (error as before)')
    os.chmod(ro, 0o755)
finally:
    if mounted:
        subprocess.run(['sudo', '-n', 'umount', MNT])
    shutil.rmtree(SB, ignore_errors=True)
print('ALL OK' if not FAILS else f'{len(FAILS)} FAILED')
sys.exit(1 if FAILS else 0)
