#!/usr/bin/env python3
"""Stand-in gpu-screen-recorder for the tests: the same command line and signals; every "save"
writes a short clip (test pattern + one tone per -a track) into -o / -ro and prints its path, as
the real program does. Logs its argv and the signals it got to $FAKE_GSR_LOG. $FAKE_GSR_FAIL=1:
exits at once with an error (as on a card it cannot capture)."""
import json
import os
import signal
import subprocess
import sys
import time

args = sys.argv[1:]
log = os.environ.get("FAKE_GSR_LOG")


def note(what):
    if log:
        with open(log, "a") as f:
            f.write(json.dumps(what) + "\n")


note({"argv": args})
if os.environ.get("FAKE_GSR_FAIL"):
    print("gsr error: capture failed: NvFBC is not available on this card", file=sys.stderr)
    sys.exit(1)


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


outdir, recdir, cont = opt("-o"), opt("-ro"), opt("-c", "mkv")
tracks = [args[i + 1] for i, a in enumerate(args) if a == "-a"]
flags = []
recording = {"on": False, "since": 0}


def clip(folder, prefix, seconds):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "%s_%s.%s" % (prefix, time.strftime("%Y-%m-%d_%H-%M-%S"), cont))
    n = 2
    while os.path.exists(path):
        path = path.replace(".%s" % cont, "_%d.%s" % (n, cont))
        n += 1
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
           "testsrc2=size=320x180:rate=30"]
    for i, _t in enumerate(tracks):
        cmd += ["-f", "lavfi", "-i", "sine=f=%d:sample_rate=48000" % (440 * (i + 1))]
    cmd += ["-t", str(max(1, min(seconds, 4))), "-map", "0:v"]
    for i in range(len(tracks)):
        cmd += ["-map", "%d:a" % (i + 1)]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", path]
    subprocess.run(cmd, check=False)
    print(path, flush=True)


if os.environ.get("FAKE_GSR_IGNORE_INT"):              # a capture program that will not stop on its own
    signal.signal(signal.SIGINT, signal.SIG_IGN)
for sig in [signal.SIGUSR1, signal.SIGTERM] + ([] if os.environ.get("FAKE_GSR_IGNORE_INT") else [signal.SIGINT]) \
        + [signal.SIGRTMIN + n for n in range(7)]:
    signal.signal(sig, lambda s, _f: flags.append(signal.Signals(s) if s < signal.SIGRTMIN else s))
print("gsr info: capturing the focused window", file=sys.stderr, flush=True)
while True:
    time.sleep(0.05)
    while flags:
        s = flags.pop(0)
        note({"signal": s.name if isinstance(s, signal.Signals) and int(s) < int(signal.SIGRTMIN) else int(s)})
        if s == signal.SIGUSR1 or signal.SIGRTMIN + 1 <= s <= signal.SIGRTMIN + 6:
            if os.environ.get("FAKE_GSR_IGNORE_SAVE"):
                continue                                 # the save never comes (the stuck case)
            clip(outdir, "Replay", 3)
        elif s == signal.SIGRTMIN:
            if os.environ.get("FAKE_GSR_IGNORE_RECORD"):
                continue                                 # like a gsr that is busy saving: no answer
            if recording["on"]:
                recording["on"] = False
                print("gsr info: Stopped recording", file=sys.stderr, flush=True)
                clip(recdir, "Video", time.time() - recording["since"])
            else:
                recording.update(on=True, since=time.time())
                print("gsr info: Started recording", file=sys.stderr, flush=True)
        elif s in (signal.SIGINT, signal.SIGTERM):
            if recording["on"]:
                clip(recdir, "Video", time.time() - recording["since"])
            sys.exit(0)
