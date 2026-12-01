#!/usr/bin/env python3
"""Read-only guard over the REAL installed login screen: tests/all.sh takes a snapshot before the
first suite and checks it after the last, so any test that touched the real system fails loudly
(after Device Manager's install test ran a real --undo on 2026-11-16). Nothing is written here
except the snapshot file the caller names (in its sandbox).

    realguard.py snapshot FILE      record hashes, sizes, modes, mtimes
    realguard.py check FILE         PASS / FAIL per path ("real ... unchanged"), then
                                    "N passed, M failed"; exit 0 / 1
"""
import hashlib
import json
import os
import sys

REAL = [
    "/usr/local/share/nfua-greeter",                                       # program, fonts, settings
    "/usr/local/share/lightdm/greeters/lightdm-gtk-greeter-hidpi.desktop",  # the bridge
    "/usr/share/xgreeters/nfua-greeter.desktop",
    "/etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf",
    "/usr/share/xgreeters/lightdm-gtk-greeter-hidpi.desktop",               # today's fallback name
    "/etc/lightdm/lightdm.conf.d/50-local.conf",
    "/etc/lightdm/lightdm.conf",                                            # autologin lines
    # the names before the rename (phase 4 wave 3; --root-rename tests run on copies of these only)
    "/usr/local/share/" + "win" + "10greeter",
    "/usr/share/xgreeters/" + "win" + "10greeter.desktop",
    "/etc/lightdm/lightdm.conf.d/60-" + "win" + "10greeter.conf",
]


def one(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "missing"
    except OSError as e:
        return "error %s" % e.errno
    if os.path.isdir(path) and not os.path.islink(path):
        out = {}
        for dp, dn, fns in os.walk(path):
            dn.sort()
            for n in sorted(fns):
                p = os.path.join(dp, n)
                out[os.path.relpath(p, path)] = one(p)
        return {"dir": out, "mode": oct(st.st_mode)}
    try:
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
    except OSError as e:
        digest = "unreadable %s" % e.errno
    return {"sha256": digest, "size": st.st_size, "mode": oct(st.st_mode), "mtime_ns": st.st_mtime_ns}


def snapshot():
    return {p: one(p) for p in REAL}


def main(argv):
    if len(argv) != 2 or argv[0] not in ("snapshot", "check"):
        print(__doc__)
        return 2
    if argv[0] == "snapshot":
        with open(argv[1], "w") as f:
            json.dump(snapshot(), f)
        return 0
    with open(argv[1]) as f:
        before = json.load(f)
    now, bad = snapshot(), 0
    for p in REAL:
        same = before.get(p) == now.get(p)
        bad += not same
        kind = "missing" if now.get(p) == "missing" else "present"
        print("%s real %s unchanged (%s)" % ("PASS" if same else "FAIL", p, kind))
    print("%d passed, %d failed" % (len(REAL) - bad, bad))     # the result line the runners count
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
