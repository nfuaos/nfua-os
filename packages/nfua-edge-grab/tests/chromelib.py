"""Helpers for driving a real Chrome window on a hidden test display (refuses :0-:99).
Pointer only (xdotool mousemove/mousedown/mouseup), never keys."""
import os, re, subprocess, sys, time
D = os.environ.get('DISPLAY', ':0')
if not re.fullmatch(r':(\d+)(\.\d+)?', D) or int(re.match(r':(\d+)', D).group(1)) < 100:
    sys.exit(f'refusing display {D}: tests use :100 and up')
X = '/usr/bin/xdotool'


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout


def x(*a):
    subprocess.run([X, *map(str, a)], capture_output=True)


def chrome_window(cls='google-chrome'):
    for w in sh(X, 'search', '--class', cls).split():
        if 'IsViewable' in sh('xwininfo', '-id', w) and 'Chrome' in sh('xprop', '-id', w, 'WM_NAME'):
            return int(w)
    return None


def cardinals(w, prop):
    o = sh('xprop', '-id', str(w), prop)
    return [int(v) for v in re.findall(r'-?\d+', o.split('=', 1)[1])] if '=' in o else None


def geo(w):
    """frame rect (root child) and visible rect (frame minus _GTK_FRAME_EXTENTS)"""
    t = sh('xwininfo', '-id', str(w))
    g = {k: int(v) for k, v in re.findall(r'(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)', t)}
    cx, cy, cw, ch = g['Absolute upper-left X'], g['Absolute upper-left Y'], g['Width'], g['Height']
    l, r, tp, b = cardinals(w, '_GTK_FRAME_EXTENTS') or (0, 0, 0, 0)
    return (cx, cy, cw, ch), (cx + l, cy + tp, cw - l - r, ch - tp - b)


def vmax(w):
    return 'MAXIMIZED_VERT' in sh('xprop', '-id', str(w), '_NET_WM_STATE')


def unmax(w):
    """_NET_WM_STATE remove MAXIMIZED_VERT + _HORZ, source 2 (a pager), through libX11"""
    import ctypes, ctypes.util
    xl = ctypes.CDLL(ctypes.util.find_library('X11'))
    xl.XOpenDisplay.restype = ctypes.c_void_p
    xl.XInternAtom.restype = ctypes.c_ulong
    xl.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    xl.XDefaultRootWindow.restype = ctypes.c_ulong
    xl.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    d = xl.XOpenDisplay(D.encode())
    class CM(ctypes.Structure):
        _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int),
                    ('display', ctypes.c_void_p), ('window', ctypes.c_ulong), ('message_type', ctypes.c_ulong),
                    ('format', ctypes.c_int), ('l', ctypes.c_long * 5), ('pad', ctypes.c_long * 20)]
    a = lambda n: xl.XInternAtom(d, n, 0)
    ev = CM(type=33, window=w, message_type=a(b'_NET_WM_STATE'), format=32)
    ev.l[0], ev.l[1], ev.l[2], ev.l[3] = 0, a(b'_NET_WM_STATE_MAXIMIZED_VERT'), a(b'_NET_WM_STATE_MAXIMIZED_HORZ'), 2
    xl.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
    xl.XSendEvent(d, xl.XDefaultRootWindow(d), 0, (1 << 19) | (1 << 20), ctypes.byref(ev))
    xl.XFlush.argtypes = [ctypes.c_void_p]; xl.XFlush(d)
    xl.XCloseDisplay.argtypes = [ctypes.c_void_p]; xl.XCloseDisplay(d)


def reset(w, x0=600, y0=400, ww=1800, hh=1200):
    for _ in range(5):
        if vmax(w) or 'MAXIMIZED_HORZ' in sh('xprop', '-id', str(w), '_NET_WM_STATE'):
            unmax(w); time.sleep(0.5)
        x('windowsize', w, ww, hh); x('windowmove', w, x0, y0); time.sleep(0.4)
        if not vmax(w):
            break
    x('mousemove', 50, 2100); time.sleep(0.2)


def drag(px, py, ty, steps=12, delay=0.03, hold=0.15, tx=None):
    """press at (px,py), move in `steps` to (tx or px, ty) (ty may be < 0: the pointer clamps), release"""
    x('mousemove', px, py); time.sleep(0.05)
    x('mousemove_relative', 0, 1); x('mousemove_relative', '--', 0, -1); time.sleep(0.15)
    x('mousedown', 1); time.sleep(hold)
    tx = px if tx is None else tx
    for i in range(1, steps + 1):
        x('mousemove', px + (tx - px) * i // steps, max(0, py + (ty - py) * i // steps)); time.sleep(delay)
    if ty < 0:
        for _ in range(3):
            x('mousemove_relative', '--', 0, ty); time.sleep(delay)
    time.sleep(0.12)
    x('mouseup', 1); time.sleep(0.6)
