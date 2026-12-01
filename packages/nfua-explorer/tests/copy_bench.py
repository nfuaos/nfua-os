"""Copy-engine benchmark: core.FileJob vs cp, big file + many small files.
Not run by `win10shell --test`: a benchmark (prints times, no pass / fail).
    python3 tests/copy_bench.py [core_dir]     (core_dir: folder holding the core.py to test)
Works only inside a throwaway folder in ~/.cache, removed at the end."""
import os, sys, time, shutil, subprocess, tempfile, resource
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, here)
if len(sys.argv) > 1:
    sys.path.insert(0, os.path.abspath(sys.argv[1]))
import pwd
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer')      # offscreen forced, no DISPLAY, no session bus, throwaway HOME
import core
SB = tempfile.mkdtemp(prefix='w10bench-', dir=os.path.expanduser('~/.cache'))
real = os.path.realpath(SB)
def fenced(*ps):
    for p in ps:
        assert os.path.realpath(p).startswith(real + os.sep), p
try:
    big, small = SB + '/src/big', SB + '/src/small'
    os.makedirs(big); os.makedirs(small)
    with open(big + '/movie.mkv', 'wb') as f:
        for _ in range(64): f.write(os.urandom(32 << 20))           # 2 GiB
    for i in range(3000):
        with open(f'{small}/f{i:05}.txt', 'wb') as f: f.write(os.urandom(16 << 10))
    subprocess.run(['cat', big + '/movie.mkv'], stdout=subprocess.DEVNULL)  # warm the cache
    def cpu():
        r = resource.getrusage(resource.RUSAGE_SELF); return r.ru_utime + r.ru_stime
    def run_job(src, name):
        dst = SB + '/dst-' + name; os.makedirs(dst); fenced(src, dst)
        job = core.FileJob('copy', [src], dst)
        c0, t0 = cpu(), time.perf_counter(); job.run(); t = time.perf_counter() - t0; c = cpu() - c0
        assert not job.errors, job.errors
        shutil.rmtree(dst); return t, c
    def run_cp(src, name):
        dst = SB + '/cp-' + name; os.makedirs(dst); fenced(src, dst)
        t0 = time.perf_counter(); r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        subprocess.run(['cp', '-a', src, dst], check=True)
        r1 = resource.getrusage(resource.RUSAGE_CHILDREN); t = time.perf_counter() - t0
        shutil.rmtree(dst); return t, (r1.ru_utime + r1.ru_stime) - (r0.ru_utime + r0.ru_stime)
    for label, src in (('2 GiB file', big), ('3000 x 16 KiB', small)):
        for who, fn in (('cp', run_cp), ('FileJob', run_job)):
            best = min((fn(src, who + label.split()[0]) for _ in range(3)), key=lambda x: x[0])
            print(f'{label:14} {who:8} {best[0]*1000:7.0f} ms   cpu {best[1]*1000:6.0f} ms')
finally:
    shutil.rmtree(SB, ignore_errors=True)
