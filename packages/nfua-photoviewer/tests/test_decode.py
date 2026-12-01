#!/usr/bin/env python3
"""Decode every corpus file and check it against the manifest (size, colours, frames,
pages, errors).  Offscreen, no window.

    QT_QPA_PLATFORM=offscreen python3 tests/test_decode.py [corpus_root] [-v]
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _isolate  # noqa: E402  private bus / HOME first
sys.path.insert(0, os.path.dirname(HERE))
os.environ["QT_QPA_PLATFORM"] = "offscreen"          # never the real display
os.environ.pop("DISPLAY", None)

from PyQt6.QtCore import qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QImageReader

import decode as D
import meta
import wire  # noqa: F401
from nfua_common import testing

ROOT = _isolate.ROOT
args = [a for a in sys.argv[1:] if not a.startswith("-")]
if args:
    ROOT = args[0]
VERBOSE = "-v" in sys.argv
BOX = (3840, 1980)

fails = []
checks = [0]


def check(cond, name, msg):
    checks[0] += 1
    if not cond:
        fails.append(f"{name}: {msg}")
    return cond


def color_near(c, want, tol):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


def corners(img):
    w, h = img.width(), img.height()
    pts = [(w // 8, h // 8), (w * 7 // 8, h // 8), (w // 8, h * 7 // 8), (w * 7 // 8, h * 7 // 8)]
    return [img.pixelColor(x, y).getRgb()[:3] for x, y in pts]


def run_corpus():
    cdir = os.path.join(ROOT, "corpus")
    man = json.load(open(os.path.join(cdir, "manifest.json")))
    for name, m in sorted(man.items()):
        path = os.path.join(cdir, name)
        t = time.perf_counter()
        pic = D.decode(path, BOX, full=True)
        ms = (time.perf_counter() - t) * 1000
        exp = m["expect"]
        line = f"{name:28s} {ms:7.1f} ms  "
        if pic.error is not None:
            line += f"ERROR {pic.error.kind}: {pic.error.detail[:60]}"
        else:
            line += f"{pic.width}x{pic.height} via={pic.via} fmt={pic.fmt} partial={pic.partial} " \
                    f"frames={pic.frames} pages={pic.pages} alpha={pic.alpha} {pic.depth}"
        if VERBOSE:
            print(line)
        if exp == "error":
            check(pic.error is not None, name, "should fail cleanly but decoded")
            continue
        if exp == "any":
            continue
        if not check(pic.error is None, name, f"failed: {pic.error and pic.error.kind} {pic.error and pic.error.detail}"):
            continue
        check(pic.preview.format() in (D.F.Format_RGB32, D.F.Format_ARGB32_Premultiplied), name,
              f"preview format {pic.preview.format()}")
        if exp == "partial":
            check(pic.partial, name, "partial file not flagged as partial")
        if "size" in m and not m.get("raw_decode"):
            check([pic.width, pic.height] == m["size"], name, f"size {pic.width}x{pic.height} != {m['size']}")
        if "corners" in m:
            img = pic.full if pic.full is not None else pic.preview
            got = corners(img)
            tol = m.get("tolerance", 30)
            for i, (g, w) in enumerate(zip(got, m["corners"])):
                check(color_near(g, w, tol), name, f"corner {i} colour {g} != {w}")
        if "frames" in m and not m.get("video"):
            check(pic.frames > 1, name, f"not animated (frames={pic.frames})")
            src = D.FrameSource(path, pic.fmt, pic.via, BOX)
            n = 0
            while n < 200:
                f = src.next()
                if f is None:
                    break
                n += 1
                if f[2]:
                    break
            src.close()
            check(n == m["frames"], name, f"{n} frames read, want {m['frames']}")
        if "pages" in m:
            check(pic.pages == m["pages"], name, f"pages {pic.pages} != {m['pages']}")
            p2 = D.decode(path, BOX, page=1)
            check(p2.ok and p2.page == 1 and (p2.width, p2.height) != (pic.width, pic.height), name, "page 2 not decoded")
        if m.get("icc"):
            c = pic.preview.pixelColor(10, 10).getRgb()[:3]
            check(c != (40, 160, 90) and c != (40, 160, 89), name, f"ICC profile not applied: {c}")
        if m.get("alpha"):
            check(pic.alpha, name, "transparency not detected")
        if m.get("video"):
            check(pic.video and pic.duration > 0, name, f"video poster / duration {pic.video} {pic.duration}")
        if m.get("gps"):
            gps = meta.camera_info(path).get("gps")
            check(gps and abs(gps[0] - m["gps"][0]) < 1e-3 and abs(gps[1] - m["gps"][1]) < 1e-3, name, f"GPS {gps}")
        if m.get("camera"):
            check(meta.camera_info(path).get("model") == m["camera"], name, "EXIF not read")
        if m.get("vector"):
            check(pic.vector, name, "not treated as vector")


def run_huge():
    hdir = os.path.join(ROOT, "huge")
    if not os.path.isdir(hdir):
        return
    import resource
    man = json.load(open(os.path.join(hdir, "manifest.json")))
    for name, m in sorted(man.items()):
        path = os.path.join(hdir, name)
        t = time.perf_counter()
        pic = D.decode(path, BOX, full=False)
        ms = (time.perf_counter() - t) * 1000
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
        print(f"  huge {name:30s} preview {ms:7.0f} ms  peak RSS {rss} MB  ->",
              pic.error.kind + ": " + pic.error.detail if pic.error else
              f"{pic.width}x{pic.height} preview {pic.preview.width()}x{pic.preview.height()} region={pic.region_mode}")
        if m["expect"] == "ok":
            check(pic.ok and [pic.width, pic.height] == m["size"], name, "huge picture not shown")
            t = time.perf_counter()
            full = D.decode_full(path, 0, pic)
            ms = (time.perf_counter() - t) * 1000
            print(f"       full decode {ms:7.0f} ms ->", "None" if full is None else f"{full.width()}x{full.height()}")
            del full
        else:
            check(pic.ok or (pic.error and pic.error.kind == "large"), name, "neither shown nor 'too large'")


def run_regressions():
    """Files that once made a reader raise instead of failing cleanly."""
    import shutil
    d = os.path.join(ROOT, "regress")
    os.makedirs(d, exist_ok=True)
    src = open(os.path.join(ROOT, "corpus", "psd_raw.psd"), "rb").read()
    bad = bytearray(src)
    bad[26:30] = b"\0\0\0\x10"                 # colour data length lies
    bad[34:38] = b"\0\0\xff\xff"                 # layer section claims more than there is
    p = os.path.join(d, "psd_bad_layers.psd")
    open(p, "wb").write(bytes(bad))
    keep = os.path.join(HERE, "regress", "psd_pillow_layers.psd")   # tests/fuzz_decode.py seed 1, file 766
    for f in [p] + ([keep] if os.path.exists(keep) else []):
        try:
            pic = D.decode(f, BOX, full=True)
            D.decode_full(f, 0, pic)
            import panels
            panels.make_thumb(f)
            q, *_ = (None,)
            try:
                D.decode_pillow(f)
            except D.DecodeError:
                pass
        except Exception as e:
            fails.append(f"{os.path.basename(f)}: raised {type(e).__name__}: {e}")


def run_meta():
    # orientation algebra
    check(meta.turned(1, 1) == 6 and meta.turned(6, 1) == 3 and meta.turned(3, 1) == 8 and meta.turned(8, 1) == 1,
          "meta", "clockwise turns")
    check(meta.turned(1, 3) == 8 and meta.turned(2, 1) == 7 and meta.turned(5, 2) == 7, "meta", "turn algebra")
    for o in range(1, 9):
        check(meta.turned(meta.turned(o, 1), 3) == o, "meta", f"turn back {o}")


if __name__ == "__main__":
    app = QGuiApplication([])
    qInstallMessageHandler(D.qt_message)
    QImageReader.setAllocationLimit(D.FULL_LIMIT // D.MB)
    t0 = time.perf_counter()
    run_meta()
    run_regressions()
    run_corpus()
    if "--no-huge" not in sys.argv:
        run_huge()
    import test_untrusted_media
    u_pass, u_fails = test_untrusted_media.run_checks()
    checks[0] += u_pass + len(u_fails)
    fails.extend(u_fails)
    print(f"{len(fails)} failures, {time.perf_counter() - t0:.1f} s")
    print(f"{checks[0] - len(fails)} passed, {len(fails)} failed")
    for f in fails:
        print("  FAIL", f)
    testing.qt_exit(1 if fails else 0)
