#!/usr/bin/python3
"""Stand-in commands for the tests (rsync and cp wrappers, btrfs, mount, systemctl, plymouth, loginctl). Each logs its call
to $STANDIN_LOG and acts only inside $STANDIN_ROOT (the test's own folder); anything else is refused.
# nfua-harness: exempt (started by the tests' engine with the test's own PATH)"""
import json
import os
import shutil
import subprocess
import sys
import time

name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
ROOT = os.path.realpath(os.environ.get("STANDIN_ROOT", "/nonexistent"))


def log(**extra):
    p = os.environ.get("STANDIN_LOG")
    if p:
        with open(p, "a") as f:
            f.write(json.dumps(dict(cmd=name, args=args, **extra)) + "\n")


def inside(p):
    rp = os.path.realpath(p)
    if not (rp == ROOT or rp.startswith(ROOT + os.sep)) or ROOT in ("/", "/nonexistent"):
        print("standin %s: refused, %s is outside the test folder" % (name, p), file=sys.stderr)
        sys.exit(97)
    return p


if name == "rsync":
    log()
    for a in args:
        if a.startswith("/"):
            inside(a)
    if os.environ.get("STANDIN_RSYNC_FAIL") and "--delete" in args and \
            os.environ["STANDIN_RSYNC_FAIL"] in "".join(args):
        print("rsync: stand-in failure", file=sys.stderr)
        sys.exit(23)
    if os.environ.get("STANDIN_RSYNC_SLOW"):
        time.sleep(float(os.environ["STANDIN_RSYNC_SLOW"]))
    os.execv("/usr/bin/rsync", ["rsync"] + args)
elif name == "cp":
    # the btrfs restore carries kept paths over with cp -a; STANDIN_CP_FAIL=<text> fails the copy whose
    # arguments hold that text (after the copies before it worked: a failure in the middle)
    log()
    for a in args:
        if a.startswith("/"):
            inside(a)
    if os.environ.get("STANDIN_CP_FAIL") and os.environ["STANDIN_CP_FAIL"] in " ".join(args):
        print("cp: stand-in failure", file=sys.stderr)
        sys.exit(1)
    os.execv("/usr/bin/cp", ["cp"] + args)
elif name == "btrfs":
    # a "subvolume" is a folder; a nested one holds a .standin-subvol marker and, like a real snapshot,
    # is left out of a snapshot (an empty folder stays in its place)
    log()
    if args[:2] == ["subvolume", "snapshot"]:
        ro = "-r" in args
        src, dst = [a for a in args[2:] if a != "-r"]
        inside(src), inside(dst)
        if os.path.exists(dst):
            print("btrfs: target exists", file=sys.stderr)
            sys.exit(1)

        def skip_nested(d, names_):
            return [n for n in names_ if os.path.isfile(os.path.join(d, n, ".standin-subvol"))]
        shutil.copytree(src, dst, symlinks=True, ignore=skip_nested)
        for d, dirs, _f in os.walk(src):
            sub_dirs = [n for n in sorted(dirs) if os.path.isfile(os.path.join(d, n, ".standin-subvol"))]
            for n in sub_dirs:
                os.makedirs(os.path.join(dst, os.path.relpath(os.path.join(d, n), src)), exist_ok=True)
            if sub_dirs:
                dirs[:] = [n for n in dirs if n not in sub_dirs]
        if ro:
            open(os.path.join(dst, ".standin-readonly"), "w").close()
    elif args[:3] == ["subvolume", "list", "-o"]:
        base = os.path.realpath(inside(args[3]))
        top = os.path.realpath(os.environ.get("STANDIN_BTRFS_TOP", base))
        n = 300
        for d, dirs, _f in os.walk(base):
            for x in sorted(dirs):
                full = os.path.join(d, x)
                if os.path.isfile(os.path.join(full, ".standin-subvol")):
                    n += 1
                    print("ID %d gen 10 top level 256 path %s" % (n, os.path.relpath(full, top)))
    elif args[:2] == ["subvolume", "delete"]:
        base = inside(args[2])
        for d, dirs, _f in os.walk(base):          # like btrfs: a subvolume that holds another is not deleted
            if any(os.path.isfile(os.path.join(d, n, ".standin-subvol")) for n in dirs):
                print("btrfs: cannot delete %s: Directory not empty" % base, file=sys.stderr)
                sys.exit(1)
        shutil.rmtree(base)
    elif args[:2] == ["property", "set"]:
        open(os.path.join(inside(args[3]), ".standin-readonly"), "w").close()
    else:
        sys.exit(2)
elif name == "mount":
    log()
    target = inside(args[-1])
    top = os.environ.get("STANDIN_BTRFS_TOP")
    if not top:
        print("mount: no stand-in volume", file=sys.stderr)
        sys.exit(32)
    if os.path.isdir(target) and not os.path.islink(target):
        os.rmdir(target)
    os.symlink(inside(top), target)
elif name == "loginctl":
    # the active session of seat0 belongs to $STANDIN_SEAT_UID (none when unset); only the two questions
    # nfua_restore.auto asks are answered
    log()
    uid = os.environ.get("STANDIN_SEAT_UID")
    if not uid:
        sys.exit(1)
    if args == ["show-seat", "seat0", "--property=ActiveSession", "--value"]:
        print("c7")
    elif args == ["show-session", "c7", "--property=User", "--value"]:
        print(uid)
    else:
        sys.exit(1)
elif name == "blkid":
    log()
    rc = int(os.environ.get("STANDIN_BLKID_RC", "0"))
    out = os.environ.get("STANDIN_BLKID", "")
    if out:
        sys.stdout.write(out if out.endswith("\n") else out + "\n")
    sys.exit(rc)
elif name in ("systemctl", "plymouth", "update-grub"):
    log()
    sys.exit(int(os.environ.get("STANDIN_%s_RC" % name.upper().replace("-", "_"), "0")))
else:
    sys.exit(2)
