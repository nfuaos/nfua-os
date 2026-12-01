"""Sound tracks: a reader program (parec / pw-record, or a stand-in in tests) writes raw PCM;
a pump thread passes it to ffmpeg through a FIFO. Muting the microphone replaces its samples by
silence (the track stays, the device itself is untouched). When the reader stops (a device was
unplugged), the pump writes silence at the real rate and starts the reader again, so the track
never stops and stays in step with the picture."""
import os
import select
import signal
import subprocess
import threading
import time

from . import plan


def _child_setup(sig=signal.SIGTERM):
    """Children end with the daemon (PR_SET_PDEATHSIG), even after kill -9. Note: the signal
    comes when the THREAD that started the child ends, so start children only from threads
    that live as long as the child should."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, int(sig))
    except Exception:                                    # noqa: BLE001
        pass


def _child_setup_kill():
    """For the capture program: SIGKILL (a capture still waiting to open a sound FIFO would
    sleep through SIGTERM forever once the daemon is gone)."""
    _child_setup(signal.SIGKILL)


class Pump:
    def __init__(self, track, fifo, log=None):
        self.track, self.fifo, self.log = track, fifo, log
        self.muted = False
        self.bytes_per_s = plan.RATE * 2 * track["channels"]
        self.proc = None
        self.stop_flag = threading.Event()
        self.thread = None
        self.restarts = 0
        self.written = 0

    def start(self):
        if os.path.exists(self.fifo):
            os.unlink(self.fifo)
        os.mkfifo(self.fifo, 0o600)
        self.thread = threading.Thread(target=self._run, name="pump-" + self.track["name"], daemon=True)
        self.thread.start()

    def _spawn(self):
        if not self.track.get("reader"):
            return None
        try:
            err = open(self.log, "ab") if self.log else subprocess.DEVNULL
            p = subprocess.Popen(self.track["reader"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=err, preexec_fn=_child_setup, close_fds=True)
            if err is not subprocess.DEVNULL:
                err.close()
            return p
        except OSError:
            return None

    def _run(self):
        try:
            out = os.open(self.fifo, os.O_WRONLY)       # waits until ffmpeg opens its end
        except OSError:
            return
        self.proc = self._spawn()
        last = time.monotonic()
        next_try = 0.0
        frame = 2 * self.track["channels"]
        try:
            while not self.stop_flag.is_set():
                now = time.monotonic()
                fd = self.proc.stdout.fileno() if self.proc else None
                data = b""
                if fd is not None:
                    r, _w, _x = select.select([fd], [], [], 0.05)
                    if r:
                        data = os.read(fd, 65536)
                        if not data:                     # reader ended
                            self._reap()
                            next_try = now + 1.0
                else:
                    time.sleep(0.02)
                    if now >= next_try and self.track.get("reader"):
                        self.proc = self._spawn()
                        self.restarts += 1
                        next_try = now + 1.0
                if data:
                    last = now
                    if self.muted:
                        data = bytes(len(data))
                elif self.proc is None or now - last > 0.25:
                    # no reader (or it stalls): silence for the time that passed
                    n = int((now - last) * self.bytes_per_s)
                    n -= n % frame
                    if n > 0:
                        data = bytes(n)
                        last = now
                if data:
                    try:
                        os.write(out, data)
                        self.written += len(data)
                    except BrokenPipeError:
                        break
                    except OSError:
                        break
        finally:
            os.close(out)
            self._reap(kill=True)

    def _reap(self, kill=False):
        p, self.proc = self.proc, None
        if p is None:
            return
        if kill and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    p.kill()
                except OSError:
                    pass
        try:
            p.stdout.close()
            p.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired, AttributeError):
            pass

    def stop(self):
        self.stop_flag.set()
        if self.thread:
            # unblock a pump that still waits in open(): open the read end once ourselves
            if self.thread.is_alive():
                try:
                    fd = os.open(self.fifo, os.O_RDONLY | os.O_NONBLOCK)
                    os.close(fd)
                except OSError:
                    pass
            self.thread.join(timeout=3)
        try:
            os.unlink(self.fifo)
        except OSError:
            pass
