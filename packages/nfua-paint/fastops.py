"""Fast pixel helpers: flood-fill mask, border trimming (auto-crop), straight content edges.

The work is done by fastops.c through ctypes (built next to this file on first use,
rebuilt when the source is newer; the call releases the GIL).  When no compiler is around
the same results come from slow pure-Python versions.

The packaged copy (/usr/lib/nfua/nfua-paint, read-only, built at package time without the C
source) is never rebuilt: only a writable folder that holds fastops.c builds (`stale()`)."""

import ctypes
import os
import subprocess
import sys
import threading

from PyQt6.QtGui import QImage

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "fastops.c")
LIB = os.path.join(HERE, "_fastops.so")

_lib = None
_lock = threading.Lock()
F = QImage.Format


def stale(lib=None, src=None, folder=None):
    """True when the helper must be (re)built here: the C source is in this folder, the folder is
    writable, and the library is missing or older than the source. A packaged copy (read-only
    folder, no source) loads the library it was built with."""
    lib, src, folder = lib or LIB, src or SRC, folder or HERE
    if not os.path.isfile(src) or not os.access(folder, os.W_OK):
        return False
    return not os.path.exists(lib) or os.path.getmtime(lib) < os.path.getmtime(src)


def _load():
    global _lib
    if _lib is not None:
        return _lib or None
    with _lock:
        if _lib is not None:
            return _lib or None
        try:
            if stale():
                tmp = LIB + f".{os.getpid()}.{threading.get_ident()}.tmp"
                subprocess.run(["gcc", "-O2", "-shared", "-fPIC", "-o", tmp, SRC], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
                os.replace(tmp, LIB)
            lib = ctypes.CDLL(LIB)
            vp, i, ip = ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)
            lib.flood_mask.argtypes = [vp, i, i, i, i, i, i, i, vp, ip]
            lib.flood_mask.restype = ctypes.c_long
            lib.trim_bounds.argtypes = [vp, i, i, i, i, i, i, ip]
            lib.trim_bounds.restype = i
            lib.edge_runs.argtypes = [vp, i, i, i, i, i, ip, ip]
            lib.edge_runs.restype = None
            lib.count_diff.argtypes = [vp, i, vp, i, i, i]
            lib.count_diff.restype = ctypes.c_long
            _lib = lib
        except Exception as e:                       # no gcc, read-only folder ...
            print(f"nfua-paint: fast pixel helpers unavailable ({e}); using Python", file=sys.stderr)
            _lib = False
        return _lib or None


def have_c():
    return _load() is not None


def as32(img):
    """(image, use_alpha) with 32-bit pixels; other formats are converted (a copy)."""
    f = img.format()
    if f == F.Format_RGB32:
        return img, 0
    if f in (F.Format_ARGB32, F.Format_ARGB32_Premultiplied):
        return img, 1
    if img.hasAlphaChannel():
        return img.convertToFormat(F.Format_ARGB32), 1
    return img.convertToFormat(F.Format_RGB32), 0


def _ptr(img):
    return ctypes.c_void_p(int(img.constBits()))


def _rows(img):
    """Pure-Python access: list of row byte strings."""
    b = img.constBits()
    b.setsize(img.sizeInBytes())
    data = bytes(b)
    s = img.bytesPerLine()
    return [data[y * s:y * s + img.width() * 4] for y in range(img.height())]


def _pdiff(a, i, b, j, use_alpha):
    d = max(abs(a[i] - b[j]), abs(a[i + 1] - b[j + 1]), abs(a[i + 2] - b[j + 2]))
    if use_alpha:
        d = max(d, abs(a[i + 3] - b[j + 3]))
    return d


# ------------------------------------------------------------------ flood fill
def flood_mask(img, x, y, tol):
    """Mask of the region a bucket fill at (x, y) covers.  Returns (mask QImage
    Format_Alpha8 of the bbox size, bbox (x0, y0, x1, y1)) or (None, None)."""
    src, ua = as32(img)
    w, h = src.width(), src.height()
    if not (0 <= x < w and 0 <= y < h):
        return None, None
    lib = _load()
    if lib is not None:
        buf = ctypes.create_string_buffer(w * h)
        bbox = (ctypes.c_int * 4)()
        n = lib.flood_mask(_ptr(src), w, h, src.bytesPerLine(), x, y, int(tol), ua, buf, bbox)
        if n <= 0:
            return None, None
        x0, y0, x1, y1 = bbox
        full = QImage(buf, w, h, w, F.Format_Alpha8)
        return full.copy(x0, y0, x1 - x0, y1 - y0), (x0, y0, x1, y1)
    rows = _rows(src)
    seed = rows[y][x * 4:x * 4 + 4]
    mask = bytearray(w * h)
    stack = [(x, y)]
    bx0, by0, bx1, by1 = x, y, x, y

    def inside(px, py):
        return not mask[py * w + px] and _pdiff(rows[py], px * 4, seed, 0, ua) <= tol
    while stack:
        cx, cy = stack.pop()
        if not inside(cx, cy):
            continue
        lft, rgt = cx, cx
        while lft > 0 and inside(lft - 1, cy):
            lft -= 1
        while rgt < w - 1 and inside(rgt + 1, cy):
            rgt += 1
        mask[cy * w + lft:cy * w + rgt + 1] = b"\xff" * (rgt - lft + 1)
        bx0, bx1, by0, by1 = min(bx0, lft), max(bx1, rgt), min(by0, cy), max(by1, cy)
        for ny in (cy - 1, cy + 1):
            if 0 <= ny < h:
                run = False
                for i in range(lft, rgt + 1):
                    ok = inside(i, ny)
                    if ok and not run:
                        stack.append((i, ny))
                    run = ok
    data = bytes(mask)
    full = QImage(data, w, h, w, F.Format_Alpha8)
    return full.copy(bx0, by0, bx1 + 1 - bx0, by1 + 1 - by0), (bx0, by0, bx1 + 1, by1 + 1)


# ------------------------------------------------------------------ auto-crop
def tol_to_channel(tol_percent):
    """Tolerance in percent (0..100) -> max channel difference (0..255)."""
    return max(0, min(255, int(round(float(tol_percent) * 2.55))))


def trim_bounds(img, tol, noise_permille=0):
    """(x0, y0, x1, y1) of the picture without near-uniform borders (exclusive ends);
    None when everything is border.  tol = max channel difference 0..255.  Each side's
    border colour comes from its full outer line (see fastops.c)."""
    src, ua = as32(img)
    w, h = src.width(), src.height()
    if w == 0 or h == 0:
        return None
    lib = _load()
    if lib is not None:
        out = (ctypes.c_int * 4)()
        ok = lib.trim_bounds(_ptr(src), w, h, src.bytesPerLine(), int(tol), ua, int(noise_permille), out)
        return tuple(out) if ok else None
    rows = _rows(src)

    def ref_of(get, n):
        a, b, c = get(0), get(n // 2), get(n - 1)
        return b if b == c else a

    def outliers(get, n, ref):
        return sum(1 for i in range(n) if _pdiff(get(i), 0, ref, 0, ua) > tol)
    rt = ref_of(lambda i: rows[0][i * 4:i * 4 + 4], w)
    rb = ref_of(lambda i: rows[h - 1][i * 4:i * 4 + 4], w)
    rl = ref_of(lambda i: rows[i][0:4], h)
    rr = ref_of(lambda i: rows[i][(w - 1) * 4:w * 4], h)
    allow = w * noise_permille // 1000
    y0, y1, x0, x1 = 0, h, 0, w
    while y0 < y1 and outliers(lambda i: rows[y0][i * 4:i * 4 + 4], w, rt) <= allow:
        y0 += 1
    if y0 == y1:
        return None
    while y1 > y0 and outliers(lambda i: rows[y1 - 1][i * 4:i * 4 + 4], w, rb) <= allow:
        y1 -= 1
    n = y1 - y0
    allow = n * noise_permille // 1000
    while x0 < x1 and outliers(lambda i: rows[y0 + i][x0 * 4:x0 * 4 + 4], n, rl) <= allow:
        x0 += 1
    while x1 > x0 and outliers(lambda i: rows[y0 + i][(x1 - 1) * 4:x1 * 4], n, rr) <= allow:
        x1 -= 1
    if x0 == x1:
        return None
    return (x0, y0, x1, y1)


# ------------------------------------------------------------------ content edges
def edge_runs(img, thr=24):
    """(hrun, vrun): per row / column boundary the longest run of differing pixels."""
    src, ua = as32(img)
    w, h = src.width(), src.height()
    lib = _load()
    if lib is not None:
        hr = (ctypes.c_int * max(1, h))()
        vr = (ctypes.c_int * max(1, w))()
        lib.edge_runs(_ptr(src), w, h, src.bytesPerLine(), int(thr), ua, hr, vr)
        return list(hr)[:h], list(vr)[:w]
    rows = _rows(src)
    hrun, vrun, cur = [0] * h, [0] * w, [0] * w
    for y in range(h):
        row, up = rows[y], rows[y - 1] if y else None
        run = best = 0
        for x in range(w):
            i = x * 4
            if up is not None:
                if _pdiff(row, i, up, i, ua) > thr:
                    run += 1
                    best = max(best, run)
                else:
                    run = 0
            if x:
                if _pdiff(row, i, row, i - 4, ua) > thr:
                    cur[x] += 1
                    vrun[x] = max(vrun[x], cur[x])
                else:
                    cur[x] = 0
        if y:
            hrun[y] = best
    return hrun, vrun


def strong_edges(runs, length, min_frac=0.04, min_px=24):
    """Boundaries whose run is long enough and a local maximum: snap targets."""
    need = max(min_px, int(length * min_frac))
    out = []
    n = len(runs)
    for i in range(1, n):
        r = runs[i]
        if r >= need and r >= (runs[i - 1] if i > 1 else 0) and (i + 1 >= n or r >= runs[i + 1]):
            out.append(i)
    return out


def count_diff(a, b):
    """Number of differing pixels of two same-size pictures (compared as ARGB32)."""
    a = a.convertToFormat(F.Format_ARGB32)
    b = b.convertToFormat(F.Format_ARGB32)
    if a.size() != b.size():
        return -1
    lib = _load()
    if lib is not None:
        return lib.count_diff(_ptr(a), a.bytesPerLine(), _ptr(b), b.bytesPerLine(), a.width(), a.height())
    ra, rb = _rows(a), _rows(b)
    return sum(1 for y in range(a.height()) for x in range(a.width())
               if ra[y][x * 4:x * 4 + 4] != rb[y][x * 4:x * 4 + 4])
