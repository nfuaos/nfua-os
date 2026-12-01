"""Night light: a warmer screen colour by schedule or on demand, through XRandR CRTC gamma ramps
(libXrandr through ctypes: no extra package). Its own small resident process `nfua-nightlight`
(socket + lifetime lock of that name), started by `nfua-osd nightlight --daemon`.

How it keeps the screen safe
- The ramps found at start are the ORIGINALS; warmth is applied on top of them (a calibrated
  ramp stays calibrated) and the originals are written back exactly on off, quit, SIGTERM /
  SIGINT / SIGHUP, a lost X connection and any Python error.
- A crash it cannot catch (SIGKILL): the originals also sit in
  $XDG_RUNTIME_DIR/nfua-nightlight-<display>.ramps.json while warmth is applied; the next start
  (or `nfua-osd nightlight --restore`) writes them back first.
- Someone else changes a ramp (xrandr --gamma, a driver mode set that resets it, a hot-plugged
  screen): the next check (every 30 s while warm, and before each fade) takes the new ramp as
  the original and puts the warmth back on top. While off and settled there is no check: nothing
  warm to put back, and the change that starts the next fade adopts the ramps first. Brightness over DDC/CI and DPMS screen-off touch neither the
  ramps nor this process, so they never fight.

What wakes it (2026-11-27; it used to stat its two files every second and rewrite the crash file
with every fade frame): inotify on the settings folder (a burst of writes, a slider drag, settles
for SETTLE_S first), a CLOCK_REALTIME timerfd at the schedule's next change (fires at once after a
suspend that slept past it, and when the clock is set), the socket, and the 30 s ramp check
(only while warm: one select() wake-up plus three X round trips). A
fade paints ~30 frames a second (only ramps that changed go to the X server); the crash file is
written once when warmth starts or the originals change, not per frame. Without inotify or
timerfd it falls back to the old 1 s look.

Schedule (settings in nfua-osd's config): nightlight_schedule off | hours | sunset;
hours nightlight_from -> nightlight_to (default 21:00 -> 07:00); sunset needs nightlight_lat /
nightlight_lon (empty: falls back to the hours). "Turn on now" / "off now" (state file) holds
until the schedule's next change; with schedule off it holds until changed.
"""

import ctypes
import ctypes.util
import datetime
import json
import math
import os
import select
import signal
import sys
import time

APP = "nfua-nightlight"
CHECK_S = 30                      # re-check ramps / config while idle
STEP_S = 0.033                    # fade frame
SETTLE_S = 0.05                   # settings writes in a row (a slider drag) are one change
POLL_S = 1.0                      # the fallback look when inotify / timerfd are not there


# --------------------------------------------------------------------------- colour
def temperature(strength):
    """strength 0..100 -> kelvin (0 = 6500 K neutral, 100 = 2000 K)."""
    return 6500 - max(0, min(100, strength)) * 45


def whitepoint(kelvin):
    """Relative R, G, B gains for a black-body colour, 6500 K = (1, 1, 1)."""
    def raw(k):
        t = k / 100.0
        r = 255.0 if t <= 66 else 329.698727446 * (t - 60) ** -0.1332047592
        g = (99.4708025861 * math.log(t) - 161.1195681661) if t <= 66 else \
            288.1221695283 * (t - 60) ** -0.0755148492
        b = 255.0 if t >= 66 else (0.0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307)
        return [max(0.0, min(255.0, x)) for x in (r, g, b)]
    w, n = raw(kelvin), raw(6500)
    return tuple(min(1.0, a / b) if b else 1.0 for a, b in zip(w, n))


def warm(orig, gains):
    """Original ramps {'r','g','b'} scaled by the gains (ints 0..65535)."""
    return {c: [int(v * g + 0.5) for v in orig[c]] for c, g in zip("rgb", gains)}


# --------------------------------------------------------------------------- schedule
def hm(text, default):
    try:
        h, m = (int(x) for x in str(text).split(":"))
        if 0 <= h < 24 and 0 <= m < 60:
            return h * 60 + m
    except (ValueError, TypeError):
        pass
    return default


def sun_times(lat, lon, day):
    """(sunrise, sunset) as local minutes of `day` (NOAA approximation), None in polar day /
    night."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                   - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    c = math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(decl)) - math.tan(la) * math.tan(decl)
    if not -1 <= c <= 1:
        return None
    ha = math.degrees(math.acos(c))
    noon = datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.timezone.utc)
    off = noon.astimezone().utcoffset() or datetime.timedelta(0)
    off = datetime.datetime(day.year, day.month, day.day, 12).astimezone().utcoffset() or off
    tz = off.total_seconds() / 60
    rise = 720 - 4 * (lon + ha) - eq + tz
    sets = 720 - 4 * (lon - ha) - eq + tz
    return int(round(rise)) % 1440, int(round(sets)) % 1440


def window(s, day):
    """(start, end) minutes of the night for `day`'s evening, or None (schedule off)."""
    mode = s["nightlight_schedule"]
    if mode == "off":
        return None
    start, end = hm(s["nightlight_from"], 21 * 60), hm(s["nightlight_to"], 7 * 60)
    if mode == "sunset":
        try:
            lat, lon = float(s["nightlight_lat"]), float(s["nightlight_lon"])
            st = sun_times(lat, lon, day)
            if st:
                end, start = st
        except (TypeError, ValueError):
            pass
    return start, end


def scheduled(s, now):
    """(on, next change as datetime or None) by the schedule alone."""
    if window(s, now.date()) is None:
        return False, None
    best_on, nxt = False, None
    # walk the boundaries from yesterday to the day after tomorrow
    marks = []
    for d in range(-1, 3):
        day = now.date() + datetime.timedelta(days=d)
        start, end = window(s, day)
        base = datetime.datetime(day.year, day.month, day.day)
        st = base + datetime.timedelta(minutes=start)
        en = base + datetime.timedelta(minutes=end)
        if en <= st:
            en += datetime.timedelta(days=1)
        marks.append((st, en))
    for st, en in marks:
        if st <= now < en:
            best_on = True
            nxt = en
    if not best_on:
        nxt = min(st for st, _ in marks if st > now)
    return best_on, nxt


def state_file():
    from wire import config_file
    return os.path.join(os.path.dirname(config_file()), "nightlight-state.json")


def read_state():
    try:
        with open(state_file()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(on, s, now=None):
    """'Turn on / off now': holds until the schedule's next change (or forever with none)."""
    now = now or datetime.datetime.now()
    sched_on, nxt = scheduled(s, now)
    d = {"on": bool(on), "until": nxt.timestamp() if nxt and sched_on != bool(on) else None}
    if nxt is not None and sched_on == bool(on):
        d = {}                            # same as the schedule: just follow it
    if s["nightlight_schedule"] == "off":
        d = {"on": bool(on), "until": None}
    from nfua_common import config
    os.makedirs(os.path.dirname(state_file()), exist_ok=True)
    config.atomic_write(state_file(), d)
    return d


def wanted(s, now=None, state=None):
    """(on, why, next change datetime or None)."""
    now = now or datetime.datetime.now()
    state = read_state() if state is None else state
    sched_on, nxt = scheduled(s, now)
    if "on" in state:
        until = state.get("until")
        if until is None or now.timestamp() < until:
            return bool(state["on"]), "manual", (datetime.datetime.fromtimestamp(until) if until else nxt)
    return sched_on, "schedule" if s["nightlight_schedule"] != "off" else "off", nxt


# --------------------------------------------------------------------------- X / RandR
class _Res(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("configTimestamp", ctypes.c_ulong),
                ("ncrtc", ctypes.c_int), ("crtcs", ctypes.POINTER(ctypes.c_ulong)),
                ("noutput", ctypes.c_int), ("outputs", ctypes.POINTER(ctypes.c_ulong)),
                ("nmode", ctypes.c_int), ("modes", ctypes.c_void_p)]


class _Gamma(ctypes.Structure):
    _fields_ = [("size", ctypes.c_int), ("red", ctypes.POINTER(ctypes.c_ushort)),
                ("green", ctypes.POINTER(ctypes.c_ushort)), ("blue", ctypes.POINTER(ctypes.c_ushort))]


_ERR = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_IOERR = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)


class XGamma:
    """CRTC gamma ramps of one X display."""

    def __init__(self, display=None):
        self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.r = ctypes.CDLL(ctypes.util.find_library("Xrandr") or "libXrandr.so.2")
        x, r = self.x, self.r
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x.XConnectionNumber.argtypes = [ctypes.c_void_p]
        r.XRRGetScreenResourcesCurrent.restype = ctypes.POINTER(_Res)
        r.XRRGetScreenResourcesCurrent.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        r.XRRFreeScreenResources.argtypes = [ctypes.POINTER(_Res)]
        r.XRRGetCrtcGammaSize.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        r.XRRGetCrtcGamma.restype = ctypes.POINTER(_Gamma)
        r.XRRGetCrtcGamma.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        r.XRRAllocGamma.restype = ctypes.POINTER(_Gamma)
        r.XRRAllocGamma.argtypes = [ctypes.c_int]
        r.XRRSetCrtcGamma.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_Gamma)]
        r.XRRFreeGamma.argtypes = [ctypes.POINTER(_Gamma)]
        self.errors = 0

        def on_error(d, e):
            self.errors += 1
            return 0
        self._err = _ERR(on_error)                       # a bad CRTC must not end the process
        x.XSetErrorHandler(self._err)
        self.dpy = x.XOpenDisplay(display.encode() if display else None)
        if not self.dpy:
            raise OSError("cannot open display %s" % (display or os.environ.get("DISPLAY")))
        self.root = x.XDefaultRootWindow(self.dpy)

    def fileno(self):
        return self.x.XConnectionNumber(self.dpy)

    def crtcs(self):
        res = self.r.XRRGetScreenResourcesCurrent(self.dpy, self.root)
        if not res:
            return []
        try:
            out = []
            for i in range(res.contents.ncrtc):
                c = res.contents.crtcs[i]
                n = self.r.XRRGetCrtcGammaSize(self.dpy, c)
                if n > 0:
                    out.append((int(c), n))
            return out
        finally:
            self.r.XRRFreeScreenResources(res)

    def get(self, crtc):
        g = self.r.XRRGetCrtcGamma(self.dpy, crtc)
        if not g:
            return None
        try:
            n = g.contents.size
            return {"r": g.contents.red[:n], "g": g.contents.green[:n], "b": g.contents.blue[:n]}
        finally:
            self.r.XRRFreeGamma(g)

    def set(self, crtc, ramp):
        n = len(ramp["r"])
        g = self.r.XRRAllocGamma(n)
        try:
            for i in range(n):
                g.contents.red[i] = max(0, min(65535, ramp["r"][i]))
                g.contents.green[i] = max(0, min(65535, ramp["g"][i]))
                g.contents.blue[i] = max(0, min(65535, ramp["b"][i]))
            self.r.XRRSetCrtcGamma(self.dpy, crtc, g)
        finally:
            self.r.XRRFreeGamma(g)

    def sync(self):
        self.x.XSync(self.dpy, 0)

    def close(self):
        if self.dpy:
            self.x.XCloseDisplay(self.dpy)
            self.dpy = None


# --------------------------------------------------------------------------- crash file
def display_id():
    d = os.environ.get("DISPLAY", "")
    return d.split(":")[-1].split(".")[0] or "none"


def ramps_file():
    run = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(run, "%s-%s.ramps.json" % (APP, display_id()))


def save_originals(orig):
    tmp = ramps_file() + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"pid": os.getpid(), "ramps": {str(k): v for k, v in orig.items()}}, f)
    os.replace(tmp, ramps_file())


def drop_originals():
    try:
        os.unlink(ramps_file())
    except OSError:
        pass


def restore_saved(xg):
    """Write back the ramps a killed copy left in the crash file. True when it did."""
    try:
        with open(ramps_file()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    have = dict(xg.crtcs())
    for k, ramp in (d.get("ramps") or {}).items():
        c = int(k)
        if have.get(c) == len(ramp.get("r", [])):
            xg.set(c, ramp)
    xg.sync()
    drop_originals()
    return True


# --------------------------------------------------------------------------- the daemon
class _Stop(Exception):
    pass


class Night:
    def __init__(self, xg, settings):
        self.xg, self.settings = xg, settings
        self.orig, self.applied = {}, {}         # crtc -> ramp
        self.level = 0.0                          # 0 neutral .. 1 full strength
        self.target = 0.0
        self.on, self.why, self.next = False, "off", None
        self.saved = None                         # the originals now in the crash file (None = no file)
        self.paints = 0                           # ramp paints (tests: a fade is smooth, a drag settles)

    def gains(self, level):
        k = 6500 - (6500 - temperature(self.settings()["nightlight_strength"])) * level
        return whitepoint(k)

    def adopt(self):
        """Take new / changed CRTCs' ramps as originals (someone else set them)."""
        seen = set()
        for c, n in self.xg.crtcs():
            seen.add(c)
            cur = self.xg.get(c)
            if cur is None:
                continue
            known = self.orig.get(c)
            if known is None or len(known["r"]) != n or (cur != self.applied.get(c) and cur != known):
                self.orig[c] = cur
                self.applied[c] = cur
        for c in list(self.orig):
            if c not in seen:
                self.orig.pop(c)
                self.applied.pop(c, None)

    def paint(self, level, force=False):
        """Ramps for `level` on every CRTC; only ramps that changed are sent (force: all, to put
        the warmth back over someone else's ramp). The crash file holds the originals while any
        warmth is on: written when they change, not with every fade frame."""
        self.level = level
        self.paints += 1
        if level <= 0:
            for c, ramp in self.orig.items():
                self.xg.set(c, ramp)
                self.applied[c] = ramp
            self.xg.sync()
            drop_originals()
            self.saved = None
            return
        if self.saved != self.orig or not os.path.exists(ramps_file()):
            save_originals(self.orig)
            self.saved = {c: r for c, r in self.orig.items()}
        g = self.gains(level)
        sent = 0
        for c, ramp in self.orig.items():
            w = warm(ramp, g)
            if force or w != self.applied.get(c):
                self.xg.set(c, w)
                sent += 1
            self.applied[c] = w
        if sent:
            self.xg.sync()

    def restore(self):
        try:
            self.paint(0)
        except Exception:
            pass

    def decide(self):
        s = self.settings()
        self.on, self.why, self.next = wanted(s)
        self.target = 1.0 if self.on else 0.0

    def status(self):
        s = self.settings()
        return {"running": True, "pid": os.getpid(), "on": self.on, "why": self.why,
                "level": round(self.level, 3), "strength": s["nightlight_strength"],
                "kelvin": int(6500 - (6500 - temperature(s["nightlight_strength"])) * self.level),
                "next_change": self.next.isoformat(timespec="minutes") if self.next else None,
                "schedule": s["nightlight_schedule"], "paints": self.paints,
                "crtcs": [{"id": c, "size": len(r["r"])} for c, r in sorted(self.orig.items())]}


# --------------------------------------------------------------------------- what wakes the daemon
class FolderWatch:
    """inotify on a folder for some of its file names (a replaced file is a rename in the folder,
    so a watch on the file itself would end with every write). The folder is made when missing
    (the settings folder; write_state makes it too). OSError when inotify is not there."""
    MASK = 0x8 | 0x40 | 0x80 | 0x100 | 0x200 | 0x400 | 0x800    # close-write, moves, create, delete, self

    def __init__(self, paths):
        import ctypes
        self.folder = os.path.dirname(paths[0])
        self.names = {os.fsencode(os.path.basename(p)) for p in paths}
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1 failed")
        self.wd = -1
        self.arm()

    def arm(self):
        import ctypes
        os.makedirs(self.folder, exist_ok=True)
        self.wd = self.libc.inotify_add_watch(self.fd, os.fsencode(self.folder), self.MASK)
        if self.wd < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch failed")

    def read(self):
        """True when one of the files may have changed."""
        import struct
        hit = rearm = False
        while True:
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            at = 0
            while at + 16 <= len(data):
                wd, mask, _cookie, length = struct.unpack_from("iIII", data, at)
                name = data[at + 16:at + 16 + length].rstrip(b"\0")
                at += 16 + length
                if mask & (0x400 | 0x800 | 0x8000):          # the folder itself went / was moved
                    rearm = hit = True
                elif name in self.names:
                    hit = True
        if rearm:
            try:
                self.arm()
            except OSError:
                pass
        return hit

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


class WallTimer:
    """A CLOCK_REALTIME timerfd at an absolute wall-clock time (the schedule's next change). Unlike
    a select() timeout it counts a suspend, and TFD_TIMER_CANCEL_ON_SET makes it fire when the
    clock is set. OSError / AttributeError when timerfd is not there."""

    def __init__(self):
        self.fd = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)

    def arm(self, when):
        if when is None:
            os.timerfd_settime(self.fd, initial=0.0)                 # disarmed
            return
        try:
            os.timerfd_settime(self.fd, flags=os.TFD_TIMER_ABSTIME | os.TFD_TIMER_CANCEL_ON_SET,
                               initial=max(1e-3, when.timestamp() + 0.2))
        except OSError:                                              # ECANCELED: set again
            os.timerfd_settime(self.fd, flags=os.TFD_TIMER_ABSTIME, initial=max(1e-3, when.timestamp() + 0.2))

    def read(self):
        try:
            os.read(self.fd, 8)
        except OSError:                                              # ECANCELED (clock set) / EAGAIN
            pass

    def close(self):
        os.close(self.fd)


def neutral(n):
    """Off and settled: no warmth on any screen, none coming."""
    return n.level <= 0 and n.target <= 0


def _least(a, b):
    """The smaller select() timeout; None = no timeout."""
    return b if a is None else min(a, b)


def run_daemon():
    import wire
    from nfua_common import config, instance
    lock = instance.lock(APP)
    if lock is None:
        return 0
    sock = instance.listen_socket(instance.socket_path(APP, per_display=True))
    if sock is None:
        return 0
    xg = XGamma()
    restore_saved(xg)
    cur = {"s": wire.settings()}                  # settings, read again only when the file changed
    n = Night(xg, lambda: cur["s"])
    n.adopt()
    done = []

    def stop(*_):
        done.append(1)
        raise _Stop()                       # break out of select() at once
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop)
    try:
        watch = FolderWatch([wire.config_file(), state_file()])
    except OSError as e:
        print("%s: no inotify (%s): the settings are looked at every second" % (APP, e), file=sys.stderr)
        watch = None
    try:
        wall = WallTimer()
    except (AttributeError, OSError) as e:
        print("%s: no timerfd (%s): the schedule is looked at every second" % (APP, e), file=sys.stderr)
        wall = None

    def sigs():
        return config.signature(wire.config_file()), config.signature(state_file())
    cfg_sig = sigs()
    n.decide()
    if wall:
        wall.arm(n.next)
    start_level, t0 = n.level, time.monotonic()
    last_check = time.monotonic()
    settle = None                                 # when the first of a burst of settings writes came
    try:
        while not done:
            fade = max(0, cur["s"]["nightlight_fade_ms"]) / 1000.0
            fading = abs(n.level - n.target) > 1e-4
            now = time.monotonic()
            if fading:
                p = 1.0 if fade <= 0 else min(1.0, (now - t0) / fade)
                n.paint(start_level + (n.target - start_level) * p)
                timeout = STEP_S
            else:
                # the ramp check only while warm: neutral has no warmth to put back, and any change
                # that starts a fade adopts the ramps first (4 wake-ups every 30 s while off before)
                timeout = None if neutral(n) else max(0.0, CHECK_S - (now - last_check))
                if n.next is not None and wall is None:
                    timeout = _least(timeout, max(0.5, (n.next - datetime.datetime.now()).total_seconds() + 0.5))
            if settle is not None:
                timeout = _least(timeout, max(0.0, settle + SETTLE_S - now))
            if watch is None or wall is None:
                timeout = _least(timeout, POLL_S)
            fds = [sock] + ([watch.fd] if watch else []) + ([wall.fd] if wall else [])
            r, _, _ = select.select(fds, [], [], timeout)
            changed = due = False
            if sock in r:
                try:
                    conn, _ = sock.accept()
                except OSError:
                    conn = None
                if conn:
                    with conn:
                        conn.settimeout(1)
                        try:
                            line = conn.recv(4096).decode(errors="replace").strip()
                        except OSError:
                            line = ""
                        if line == "QUIT":
                            conn.sendall(b"OK\n")
                            done.append(1)
                        elif line == instance.PING:
                            conn.sendall(b"PONG\n")
                        elif line == "STATUS":
                            conn.sendall((json.dumps(n.status()) + "\n").encode())
                        else:                       # WAKE: settings or state changed
                            conn.sendall(b"OK\n")
                            changed = True
            if watch and watch.fd in r and watch.read() and settle is None:
                settle = time.monotonic()
            if wall and wall.fd in r:
                wall.read()
                due = True
            now = time.monotonic()
            if settle is not None and now - settle >= SETTLE_S:
                changed = True
            if watch is None:                       # fallback: a stat of each file every second
                changed = changed or sigs() != cfg_sig
            due = due or (n.next is not None and datetime.datetime.now() >= n.next)
            if changed or due or (not neutral(n) and now - last_check >= CHECK_S):
                settle = None
                if changed:
                    cfg_sig = sigs()
                    cur["s"] = wire.settings()
                last_check = now
                if not fading:
                    n.adopt()                       # someone else's ramp / a new screen
                    if n.level > 0:
                        n.paint(n.level, force=True)    # warmth back on top (a mode set reset it)
                old_target, old_strength = n.target, getattr(n, "_strength", None)
                n.decide()
                if wall:
                    wall.arm(n.next)
                strength = cur["s"]["nightlight_strength"]
                n._strength = strength
                if n.target != old_target:
                    start_level, t0 = n.level, time.monotonic()
                elif old_strength is not None and strength != old_strength and n.level > 0:
                    n.paint(n.level)                # slider: at once
    except _Stop:
        pass
    finally:
        n.restore()
        xg.close()
        for w in (watch, wall):
            if w is not None:
                w.close()
        try:
            os.unlink(instance.socket_path(APP, per_display=True))
        except OSError:
            pass
    return 0


# --------------------------------------------------------------------------- front end
def ask(line, timeout=2.5):
    from nfua_common import instance
    return instance.ask(instance.socket_path(APP, per_display=True), line, timeout=timeout)


def restore_now():
    """`--restore`: the crash file's ramps back (a killed copy), for recovery."""
    if ask("PING") is not None:
        return "a copy is running: `nfua-osd nightlight --quit` restores the ramps"
    xg = XGamma()
    try:
        return "restored" if restore_saved(xg) else "nothing to restore"
    finally:
        xg.close()
