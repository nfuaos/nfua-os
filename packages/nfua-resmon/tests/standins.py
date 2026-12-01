"""Starting and ending the tests' stand-in processes (by pid; never by name)."""
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
_started = []


def start(*args, stdin=None, lifetime=120):
    env = dict(os.environ, NFUA_RESMON_STANDIN="1", STANDIN_LIFETIME=str(lifetime))
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "standin.py")] + [str(a) for a in args],
                         stdout=subprocess.PIPE, stdin=stdin, env=env, text=True)
    line = p.stdout.readline().strip()
    if not line.startswith("READY"):
        raise RuntimeError("stand-in did not start: %r" % line)
    _started.append(p)
    return p, line[6:].split()


def gone(pid, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with open("/proc/%d/stat" % pid) as f:
                st = f.read()
            if st[st.rfind(")") + 2] in "ZX":
                return True
        except OSError:
            return True
        time.sleep(0.05)
    return False


def state(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            st = f.read()
        return st[st.rfind(")") + 2]
    except OSError:
        return None


def stop_all():
    for p in _started:
        if p.poll() is None:
            try:
                os.kill(p.pid, signal.SIGCONT)
                os.kill(p.pid, signal.SIGKILL)
            except OSError:
                pass
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass
