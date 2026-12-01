"""Inside idle_measure.sh's hidden session: wake-ups of the resident Explorer in 10 quiet seconds."""
import glob, os, subprocess, sys, time
run = [sys.executable, os.path.join(os.environ["EXPLORER_DIR"], "run.py")]
p = subprocess.Popen(run + ["--background"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def switches():
    out = {}
    for f in glob.glob("/proc/%d/task/*/status" % p.pid):
        try:
            text = open(f).read()
        except OSError:
            continue
        name = text.split("Name:\t", 1)[1].split("\n", 1)[0]
        out[f.split("/")[4] + " " + name] = int(text.split("voluntary_ctxt_switches:\t", 1)[1].split("\n", 1)[0])
    return out
time.sleep(12)                      # start, the spare window (after 0.8 s), memory trim
if p.poll() is not None:
    sys.exit("the Explorer did not stay (exit %s)" % p.returncode)
a = switches(); time.sleep(10); b = switches()
rows = sorted(((b[k] - a.get(k, 0)), k) for k in b)
for n, k in rows:
    if n:
        print("%5d  %s" % (n, k))
print("main thread: %d wake-ups in 10 s; all threads: %d" % (b.get("%d python3" % p.pid, 0) - a.get("%d python3" % p.pid, 0), sum(n for n, _ in rows)))
subprocess.run(run + ["--quit"], timeout=20)
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
