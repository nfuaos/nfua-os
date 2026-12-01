"""A private test screen for the track tests: Xvfb on :100 and up (never :0 .. :99), a private
session bus (dbus-run-session with its own XDG_RUNTIME_DIR on the command itself, no portal) and a
throwaway xfwm4 (the stock /usr/bin/xfwm4, compositor off) with a throwaway HOME. Every child gets
RLIMIT_CORE = 1 byte (a crash never reaches the journal) and is ended by its pid only.

    from xenv import Screen
    with Screen(workdir) as s:          # s.env: the environment for programs on that screen
        subprocess.run([...], env=s.env)
"""
import os
import resource
import shutil
import signal
import subprocess
import time


def _no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    os.setsid()


DROP = ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER", "XDG_SESSION_ID",
        "XDG_SESSION_PATH", "DESKTOP_STARTUP_ID", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "GDK_SCALE",
        "GDK_DPI_SCALE", "QT_QPA_PLATFORM")


class Screen:
    def __init__(self, workdir, size="1920x1080", wm=True):
        self.w = os.path.realpath(workdir)
        self.size, self.wm = size, wm
        self.procs, self.display, self.env = [], None, None

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *exc):
        self.stop()

    def _spawn(self, args, env, **kw):
        p = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, preexec_fn=_no_core, **kw)
        self.procs.append(p)
        return p

    def start(self):
        xvfb = shutil.which("Xvfb")
        if not xvfb:
            raise RuntimeError("no Xvfb")
        home = os.path.join(self.w, "home")
        run = os.path.join(self.w, "run")
        for d in (home, run):
            os.makedirs(d, exist_ok=True)
        os.chmod(run, 0o700)
        env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("CLAUDE")}
        env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   XDG_DATA_HOME=os.path.join(home, ".local", "share"), XDG_CACHE_HOME=os.path.join(home, ".cache"),
                   XDG_STATE_HOME=os.path.join(self.w, "state"), XDG_RUNTIME_DIR=run, QT_NO_XDG_DESKTOP_PORTAL="1",
                   NO_AT_BRIDGE="1")
        for n in range(100, 200):
            if os.path.exists("/tmp/.X%d-lock" % n) or os.path.exists("/tmp/.X11-unix/X%d" % n):
                continue
            rfd, wfd = os.pipe()
            p = self._spawn([xvfb, ":%d" % n, "-displayfd", str(wfd), "-screen", "0", self.size + "x24",
                             "-nolisten", "tcp", "-noreset"], env, pass_fds=(wfd,),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.close(wfd)
            with os.fdopen(rfd) as fh:
                got = fh.read().strip()
            if got:
                self.display = int(got)
                break
            p.wait()
            self.procs.remove(p)
        if self.display is None or self.display < 100:
            raise RuntimeError("no private display :100 or up (got %r)" % self.display)
        env["DISPLAY"] = ":%d" % self.display
        # the private bus: XDG_RUNTIME_DIR on dbus-run-session itself, so nothing lands in the real one
        busfile = os.path.join(self.w, "bus")
        self._spawn(["env", "XDG_RUNTIME_DIR=" + run, "QT_NO_XDG_DESKTOP_PORTAL=1", "dbus-run-session", "--",
                     "sh", "-c", 'printf %s "$DBUS_SESSION_BUS_ADDRESS" > "$1.tmp" && mv "$1.tmp" "$1"; '
                     'exec sleep infinity', "sh", busfile], env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if os.path.exists(busfile):
                break
            time.sleep(0.05)
        with open(busfile) as fh:
            bus = fh.read().strip()
        if not bus or ("unix:path=" in bus and run not in bus and "/tmp/" not in bus):
            raise RuntimeError("unexpected private bus %r" % bus)
        env["DBUS_SESSION_BUS_ADDRESS"] = bus
        self.env = env
        if self.wm:
            self.wm_proc = self._spawn(["/usr/bin/xfwm4", "--replace", "--compositor=off"], env,
                                       stdout=open(os.path.join(self.w, "xfwm4.log"), "w"),
                                       stderr=subprocess.STDOUT)
            self._wait_wm()

    def _wait_wm(self):
        """Until the window manager has set _NET_SUPPORTING_WM_CHECK on the root (max 10 s)."""
        import ctypes
        import ctypes.util
        X = ctypes.CDLL(ctypes.util.find_library("X11"))
        X.XOpenDisplay.restype = ctypes.c_void_p
        X.XOpenDisplay.argtypes = [ctypes.c_char_p]
        X.XInternAtom.restype = ctypes.c_ulong
        X.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        X.XCloseDisplay.argtypes = [ctypes.c_void_p]
        dpy = X.XOpenDisplay((":%d" % self.display).encode())
        try:
            for _ in range(200):
                if X.XInternAtom(dpy, b"_NET_SUPPORTING_WM_CHECK", 1) and X.XInternAtom(dpy, b"_NET_CLIENT_LIST", 1):
                    time.sleep(0.5)                      # let it finish taking the screen
                    return
                time.sleep(0.05)
        finally:
            X.XCloseDisplay(dpy)
        raise RuntimeError("xfwm4 did not start on :%d (see %s/xfwm4.log)" % (self.display, self.w))

    def stop(self):
        for p in reversed(self.procs):            # by pid (and its own session group: dbus-run-session's bus)
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except OSError:
                    p.terminate()
        for p in self.procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
        self.procs = []
