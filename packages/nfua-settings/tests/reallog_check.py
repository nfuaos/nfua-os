#!/usr/bin/env python3
"""Around the whole suite (tests/all.sh): no TEST may write into the REAL account's Settings change log.
    reallog_check.py --save FILE      remember its size and sha256 (read only)
    reallog_check.py --compare FILE   fail when lines with a test's fingerprint were added
The user may use Settings while the suite runs (2026-11-20: light / dark and the icon look clicked live during a run),
so new lines alone are only listed; a line fails the suite when it names a sandbox / temp path, a stand-in, or is the
GPU test's stand-in round (240 -> 250 -> 285 -> 220 -> 230: the leak this check was made for).
The real path comes from the password database (a test's HOME may be a sandbox)."""
import hashlib
import json
import os
import pwd
import sys

LOGS = [os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "share", *d, "changes.log")
        for d in (("nfua", "settings"), ("win10settings",))]      # the new folder and the old one (until it moves)
LOG = LOGS[0]


def now():
    out = {}
    for p in LOGS:
        try:
            with open(p, "rb") as f:
                data = f.read()
            out[p] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        except OSError:
            out[p] = {"size": None, "sha256": None}
    return out


if len(sys.argv) != 3 or sys.argv[1] not in ("--save", "--compare"):
    sys.exit(__doc__)
if sys.argv[1] == "--save":
    with open(sys.argv[2], "w") as f:
        json.dump(now(), f)
    print("real changes.log remembered")
    sys.exit(0)
with open(sys.argv[2]) as f:
    before = json.load(f)
after = now()
if after == before:
    print("reallog: the real changes.log is unchanged")
    sys.exit(0)
added = []
for p in LOGS:
    if after.get(p) == before.get(p):
        continue
    try:
        with open(p, "rb") as f:
            f.seek((before.get(p) or {}).get("size") or 0)
            added += f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        pass
MARKS = ("nfua-settings-test", "/tmp/", "/run-", "TestOne", "TestTwo", "stand-in", "fake")
GPU_ROUND = ("240.0 -> 250", "250.0 -> 285", "285.0 -> 220", "220.0 -> 230")
bad = [ln for ln in added if any(m in ln for m in MARKS)]
gpu = [ln for ln in added if "GPU power limit" in ln]
if [g.split("\t")[2] for g in gpu][:4] == list(GPU_ROUND):
    bad += gpu[:4]
if bad:
    print("FAIL a test wrote into the real changes.log:")
    for ln in bad:
        print("    " + ln)
    sys.exit(1)
print("reallog: %d line(s) added during the suite, none from a test (the user's own changes):" % len(added))
for ln in added:
    print("    " + ln[:160])
