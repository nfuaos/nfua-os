"""Same-drive big-file copy benchmark (the 'copy a movie into the same folder' case).
Not run by `win10shell --test`: a benchmark that needs a folder on the drive to measure and 20 GiB there.
    python3 tests/same_drive_bench.py <folder on the drive> [GiB=20] [core_dir]
Makes a hidden temp folder inside <folder>, writes one test file, drops it from RAM
(that file only), copies it into the same folder through core.FileJob, and reports
total time, speed over time and the most unwritten data held in RAM ('Dirty').
Everything it created is deleted at the end."""
import os, sys, time, shutil, tempfile, threading, statistics
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, here)
if len(sys.argv) > 3:
    sys.path.insert(0, os.path.abspath(sys.argv[3]))
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer')      # offscreen forced, no DISPLAY, no session bus, throwaway HOME
import core
if os.environ.get('STEADY_WINDOW_MB'):
    core.FileJob.STEADY_WINDOW = int(os.environ['STEADY_WINDOW_MB']) << 20
print('steady window', core.FileJob.STEADY_WINDOW >> 20, 'MB', flush=True)

target = sys.argv[1]
gib = float(sys.argv[2]) if len(sys.argv) > 2 else 20
SB = tempfile.mkdtemp(prefix='.w10bench-', dir=target)
REAL = os.path.realpath(SB)


def meminfo(key):
    with open('/proc/meminfo') as f:
        for line in f:
            if line.startswith(key + ':'):
                return int(line.split()[1]) * 1024
    return 0


def drop_from_ram(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fdatasync(fd) if os.access(path, os.W_OK) else None
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(fd)


try:
    src = os.path.join(SB, 'movie.mkv')
    block = os.urandom(64 << 20)
    t0 = time.time()
    with open(src, 'wb') as f:
        for _ in range(int(gib * 16)):
            f.write(block)
        f.flush(); os.fsync(f.fileno())
    drop_from_ram(src)
    size = os.path.getsize(src)
    print(f'test file {size / 2**30:.1f} GiB written in {time.time() - t0:.0f} s', flush=True)
    time.sleep(3)
    assert os.path.realpath(src).startswith(REAL + os.sep)

    job = core.FileJob('copy', [src], SB)      # same folder -> "movie - Copy.mkv"
    samples = []                               # (t, done, dirty)
    th = threading.Thread(target=job.run)
    cached0 = meminfo('Cached')
    t0 = time.time(); th.start()
    while th.is_alive():
        samples.append((time.time() - t0, job.done, meminfo('Dirty') + meminfo('Writeback')))
        time.sleep(0.25)
    th.join()
    copy_s = time.time() - t0
    # wait until the copy is really on the disk
    t1 = time.time()
    os.sync()
    flush_s = time.time() - t1
    assert not job.errors, job.errors
    speeds = []
    for (ta, da, _), (tb, db, _) in zip(samples[::4], samples[4::4]):   # per second
        speeds.append((db - da) / (tb - ta) / 1e6)
    first10 = speeds[:10]
    rest = speeds[10:] or speeds
    print(f'copy reported done after {copy_s:.1f} s, then sync took {flush_s:.1f} s '
          f'-> really on disk after {copy_s + flush_s:.1f} s = {size / (copy_s + flush_s) / 1e6:.0f} MB/s')
    print(f'speed per second: first 10 s avg {statistics.mean(first10):.0f} MB/s; '
          f'after that avg {statistics.mean(rest):.0f}, min {min(rest):.0f}, max {max(rest):.0f}, '
          f'stdev {statistics.pstdev(rest):.0f} MB/s')
    print(f'most unwritten data in RAM: {max(s[2] for s in samples) / 2**30:.2f} GiB; '
          f'page cache grew by {(meminfo("Cached") - cached0) / 2**30:.1f} GiB')
    print('timeline (s: MB/s):', ' '.join(f'{i}:{v:.0f}' for i, v in enumerate(speeds)))
finally:
    shutil.rmtree(SB, ignore_errors=True)
    print('cleaned up' if not os.path.exists(SB) else f'LEFT BEHIND: {SB}')
