#!/usr/bin/env python3
"""Broken-input fuzz for the decoders: corpus files with flipped bytes, cuts, zeroed or
repeated blocks and garbage headers, decoded (preview, full size, thumbnail, animation
frames) in child processes, so a crash inside a Qt or codec plugin shows up as a dead
child instead of killing the test.

    tests/fuzz_decode.py [files] [seed]"""

import json
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import _isolate  # noqa: E402  private bus / HOME first
ROOT = _isolate.ROOT
N = int(sys.argv[1]) if len(sys.argv) > 1 else 600
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
OUT = os.path.join(ROOT, "fuzz-decode")
BATCH = 40

CHILD = r'''
import os, sys, json
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
sys.path.insert(0, PROJ)
from PyQt6.QtGui import QGuiApplication, QImageReader
from PyQt6.QtCore import qInstallMessageHandler
import decode as D, panels, meta
app = QGuiApplication([])
qInstallMessageHandler(lambda *a: None)
QImageReader.setAllocationLimit(D.FULL_LIMIT // D.MB)
D.tune_malloc()
for p in json.loads(sys.argv[1]):
    sys.stderr.write("FILE " + p + "\n"); sys.stderr.flush()
    pic = D.decode(p, (1600, 1000), full=True)
    if pic.ok:
        D.decode_full(p, 0, pic)
        D.histogram(pic.preview)
        if pic.frames > 1:
            src = D.FrameSource(p, pic.fmt, pic.via, (800, 600))
            for _ in range(30):
                if src.next() is None:
                    break
            src.close()
        if pic.pages > 1:
            D.decode(p, (1600, 1000), page=1)
    panels.make_thumb(p)
    meta.camera_info(p); meta.exif_orientation(p)
    print(json.dumps([p, "ok" if pic.ok else (pic.error.kind if pic.error else "?")]), flush=True)
'''.replace("PROJ", repr(PROJ))


def mutate(data, rnd):
    d = bytearray(data)
    kind = rnd.choice(["flip", "flip", "cut", "zero", "repeat", "garbage-head", "splice", "flip-head"])
    if not d:
        return bytes(d), kind
    if kind == "flip":
        for _ in range(rnd.randint(1, 40)):
            d[rnd.randrange(len(d))] ^= 1 << rnd.randrange(8)
    elif kind == "flip-head":
        for _ in range(rnd.randint(1, 8)):
            d[rnd.randrange(min(len(d), 512))] = rnd.randrange(256)
    elif kind == "cut":
        d = d[:rnd.randrange(1, len(d))]
    elif kind == "zero":
        a = rnd.randrange(len(d))
        d[a:a + rnd.randint(16, 4096)] = bytes(min(len(d) - a, rnd.randint(16, 4096)))
    elif kind == "repeat":
        a = rnd.randrange(len(d))
        d[a:a] = d[a:a + rnd.randint(16, 2048)] * rnd.randint(2, 20)
    elif kind == "garbage-head":
        d[8:8 + 64] = rnd.randbytes(64)
    elif kind == "splice":
        a = rnd.randrange(len(d))
        d[a:a] = rnd.randbytes(rnd.randint(1, 512))
    return bytes(d), kind


def main():
    rnd = random.Random(SEED)
    os.makedirs(OUT, exist_ok=True)
    for n in os.listdir(OUT):
        os.remove(os.path.join(OUT, n))
    corpus = os.path.join(ROOT, "corpus")
    srcs = [os.path.join(corpus, n) for n in sorted(os.listdir(corpus)) if n != "manifest.json"
            and os.path.getsize(os.path.join(corpus, n)) < 3_000_000]
    files, kinds = [], {}
    for i in range(N):
        src = rnd.choice(srcs)
        data, kind = mutate(open(src, "rb").read(), rnd)
        kinds[kind] = kinds.get(kind, 0) + 1
        name = f"{i:04d}-{kind}-{os.path.basename(src)}"
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(data)
        files.append(os.path.join(OUT, name))
    crashes, results, t0 = [], {}, time.time()
    env = dict(os.environ, PYTHONFAULTHANDLER="1")
    env.pop("DISPLAY", None)
    i = 0
    while i < len(files):
        batch = files[i:i + BATCH]
        r = subprocess.run([sys.executable, "-c", CHILD, json.dumps(batch)], capture_output=True, text=True,
                           env=env, timeout=600)
        done = [json.loads(l)[0] for l in r.stdout.splitlines() if l.startswith("[")]
        for l in r.stdout.splitlines():
            if l.startswith("["):
                p, res = json.loads(l)
                results[res] = results.get(res, 0) + 1
        if r.returncode != 0:
            started = [l[5:] for l in r.stderr.splitlines() if l.startswith("FILE ")]
            culprit = started[-1] if started else "?"
            crashes.append((r.returncode, culprit, "\n".join(r.stderr.splitlines()[-12:])))
            i += max(1, files.index(culprit) - i + 1) if culprit in files else len(batch)
        else:
            i += len(batch)
    print(f"{N} mutated files {kinds} in {time.time() - t0:.0f} s; outcomes {results}")
    for code, f, tail in crashes:
        print(f"CRASH exit {code} on {f}\n{tail}\n")
    print(f"{len(crashes)} crashes")
    sys.exit(1 if crashes else 0)


if __name__ == "__main__":
    main()
