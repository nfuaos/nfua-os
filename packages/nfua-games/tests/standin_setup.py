"""Stand-ins for the setup tests (never the real programs):

  proton run wineboot -u          makes a prefix skeleton (pfx/drive_c/windows, version)
  proton run FILE.exe ARGS        acts out the test payload appended to FILE (pebuild.payload): writes
                                  its files into the folder named by /DIR= / /D= / TARGETDIR= (quiet),
                                  else into drive C's Program Files (its "own window"); may sleep (with a
                                  child process, for Cancel) and end with a given code
  proton run msiexec /i Z:\\F.msi  the same for an MSI (payload after the compound file)
  proton run OTHER.exe            a program started once / by a launcher: prints and ends 0
  bwrap ARGS -- CMD               checks the bind sources exist and knows every option, then runs
                                  CMD (no sandbox)
  gio trash -- PATH               moves PATH to $W/trash
  pkaction --action-id A          0 when $NFUA_TEST_PK says installed=1
  pkcheck --action-id A ...       ends with $NFUA_TEST_PK's result= (0 ok, 1 denied, 3 dismissed)

Every call is appended to $NFUA_GAMES_TEST_CALLS as one JSON line."""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import pebuild  # noqa: E402

CALLS = os.environ.get("NFUA_GAMES_TEST_CALLS") or os.path.join(os.environ.get("W", "/tmp"), "calls.log")


def note(**d):
    with open(CALLS, "a", encoding="utf-8") as f:
        f.write(json.dumps(d) + "\n")


def posix(win):
    if win[:2].upper() == "Z:":
        return win[2:].replace("\\", "/")
    return win


def payload_of(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    i = data.rfind(pebuild.PAYLOAD_MARK)
    if i < 0:
        return None
    line = data[i + len(pebuild.PAYLOAD_MARK):].split(b"\n", 1)[0]
    return json.loads(line.decode())


def make_files(target, files):
    for rel, spec in files.items():
        p = os.path.join(target, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if isinstance(spec, dict) and "pe" in spec:
            o = spec["pe"]
            data = pebuild.pe(o.get("bits", 32), o.get("version"), icon=o.get("icon", True),
                              console=o.get("console", False), overlay=b"\0" * int(o.get("pad", 0)))
            with open(p, "wb") as f:
                f.write(data)
        elif isinstance(spec, dict) and spec.get("dir"):
            os.makedirs(p, exist_ok=True)
        else:
            with open(p, "w") as f:
                f.write(str(spec))


def proton(args):
    compat = os.environ.get("STEAM_COMPAT_DATA_PATH", "")
    note(prog="proton", tool=os.path.basename(os.path.dirname(os.path.realpath(sys.argv[0]))), args=args,
         compat=compat, cwd=os.getcwd(), sandbox=os.environ.get("NFUA_GAMES_SANDBOX", ""),
         client=os.environ.get("STEAM_COMPAT_CLIENT_INSTALL_PATH", ""), mangohud=os.environ.get("MANGOHUD", ""),
         dlls=os.environ.get("WINEDLLOVERRIDES", ""))
    if args[:1] != ["run"] or len(args) < 2:
        print("stand-in proton: usage", file=sys.stderr)
        return 2
    prog, rest = args[1], args[2:]
    if not compat:
        print("stand-in proton: no STEAM_COMPAT_DATA_PATH", file=sys.stderr)
        return 3
    if prog == "wineboot":
        os.makedirs(os.path.join(compat, "pfx", "drive_c", "windows", "system32"), exist_ok=True)
        os.makedirs(os.path.join(compat, "pfx", "drive_c", "users", "steamuser"), exist_ok=True)
        with open(os.path.join(compat, "pfx", "drive_c", "windows", "system32", "winecfg.exe"), "wb") as f:
            f.write(pebuild.pe(64, None, icon=False))
        with open(os.path.join(compat, "version"), "w") as f:
            f.write("10.0-99\n")
        print("wineboot: prefix ready")
        return 0
    if prog == "msiexec":
        file = posix(rest[rest.index("/i") + 1]) if "/i" in rest else ""
    else:
        file = prog
    pl = payload_of(file)
    if pl is None:
        print("ran %s" % os.path.basename(file))
        return 0
    target = None
    for a in rest:
        for key in ("/DIR=", "/D=", "TARGETDIR="):
            if a.upper().startswith(key):
                target = posix(a[len(key):])
    quiet = any(a.upper() in ("/VERYSILENT", "/S", "/QB", "/QN") for a in rest)
    if not quiet or not target:
        target = os.path.join(compat, "pfx", "drive_c", "Program Files", pl.get("default_dir", "Game"))
    print("setup: installing into %s" % target, flush=True)
    if pl.get("sleep"):
        child = subprocess.Popen(["sleep", str(pl["sleep"])])
        if pl.get("pidfile"):
            with open(pl["pidfile"], "w") as f:
                f.write("%d %d" % (os.getpid(), child.pid))
        for i in range(int(pl["sleep"] * 10)):
            print("working %d" % i, flush=True)
            time.sleep(0.1)
        child.wait()
    make_files(target, pl.get("files") or {})
    print("setup: done", flush=True)
    return int(pl.get("exit", 0))


def bwrap(args):
    note(prog="bwrap", args=args)
    if "--" not in args:
        return 2
    i = args.index("--")
    opts, cmd = args[:i], args[i + 1:]
    k = 0
    while k < len(opts):
        o = opts[k]
        if o in ("--bind", "--ro-bind", "--dev-bind"):
            if not os.path.exists(opts[k + 1]):
                print("bwrap: Can't find source path %s" % opts[k + 1], file=sys.stderr)
                return 1
            k += 3
        elif o in ("--bind-try", "--ro-bind-try", "--dev-bind-try"):
            k += 3
        elif o in ("--tmpfs", "--proc", "--dev", "--dir", "--perms"):
            k += 2
        elif o == "--setenv":
            os.environ[opts[k + 1]] = opts[k + 2]
            k += 3
        elif o in ("--unshare-net", "--unshare-pid", "--unshare-ipc", "--new-session", "--die-with-parent"):
            k += 1
        else:                            # a word the real bwrap would not take the same way
            print("bwrap: Unknown option %s" % o, file=sys.stderr)
            return 1
    os.execvp(cmd[0], cmd)


def gio(args):
    note(prog="gio", args=args)
    if args[:1] != ["trash"]:
        return 2
    paths = [a for a in args[1:] if a != "--"]
    trash = os.path.join(os.environ["W"], "trash")
    os.makedirs(trash, exist_ok=True)
    rc = 0
    for p in paths:
        if not os.path.lexists(p):
            print("gio: %s: No such file" % p, file=sys.stderr)
            rc = 1
            continue
        dest = os.path.join(trash, "%d-%s" % (time.time_ns(), os.path.basename(p)))
        shutil.move(p, dest)
    return rc


def _pk():
    d = {}
    for part in os.environ.get("NFUA_TEST_PK", "installed=0 result=0").split():
        k, _eq, v = part.partition("=")
        d[k] = v
    return d


def pkaction(args):
    note(prog="pkaction", args=args)
    return 0 if _pk().get("installed") == "1" and "--action-id" in args else 1


def pkcheck(args):
    note(prog="pkcheck", args=args)
    return int(_pk().get("result", "0"))


if __name__ == "__main__":
    which, rest = sys.argv[1], sys.argv[2:]
    sys.argv = [os.environ.get("NFUA_STANDIN_ARGV0", sys.argv[0])] + rest
    sys.exit({"proton": proton, "bwrap": bwrap, "gio": gio, "pkaction": pkaction,
                     "pkcheck": pkcheck}[which](rest))
