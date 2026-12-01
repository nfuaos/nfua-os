"""Running build steps: a clean environment, a private user namespace, logs, the tool tree.

Nothing here uses sudo or mounts anything on the host. The user namespace maps the user to
root and the user's subordinate id range to the other ids, with private mount, PID, UTS and
IPC namespaces, so the image's own files keep their owners while the host stays untouched.
"""
import os
import shutil
import subprocess
import time

from . import paths

CLEAN_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
USERNS = ["unshare", "--user", "--map-root-user", "--map-auto", "--mount", "--pid", "--fork",
          "--kill-child", "--uts", "--ipc"]


class BuildError(Exception):
    pass


def clean_env(extra=None):
    """A fresh environment: no session, display or assistant variables reach a build step."""
    env = {
        "PATH": CLEAN_PATH,
        "HOME": paths.folder("home"),
        "LANG": "C.UTF-8",
        "TMPDIR": paths.folder("tmp"),
        "SOURCE_DATE_EPOCH": os.environ.get("SOURCE_DATE_EPOCH") or "",
    }
    if not env["SOURCE_DATE_EPOCH"]:
        del env["SOURCE_DATE_EPOCH"]
    env.update(extra or {})
    return env


def log_path(name):
    return os.path.join(paths.folder("logs"), name + ".log")


def say(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def run(cmd, log, env=None, cwd=None, stdin=None, stdout=None, check=True):
    """Run CMD with its output appended to LOG. Returns the exit code (raises when CHECK)."""
    with open(log, "a", encoding="utf-8") as lf:
        lf.write("\n$ %s\n" % " ".join(cmd))
        lf.flush()
        rc = subprocess.call(cmd, env=env if env is not None else clean_env(), cwd=cwd,
                             stdin=stdin if stdin is not None else subprocess.DEVNULL,
                             stdout=stdout if stdout is not None else lf, stderr=lf)
    if check and rc != 0:
        raise BuildError("%s failed (exit %d), log: %s" % (os.path.basename(cmd[0]), rc, log))
    return rc


def in_userns(cmd):
    return USERNS + list(cmd)


# Runs inside the namespace: $1 = the tree, then "host-path tree-path ro|rw" triples, "--", the command.
_CHROOT_SH = r"""set -eu
T="$1"; shift
mount -t proc proc "$T/proc"
for d in null zero full random urandom tty; do
    [ -e "$T/dev/$d" ] || : > "$T/dev/$d"
    mount --bind "/dev/$d" "$T/dev/$d"
done
mount -t tmpfs -o mode=1777 tmpfs "$T/tmp"
while [ "$1" != "--" ]; do
    src="$1"; dst="$T$2"; mode="$3"; shift 3
    if [ -d "$src" ]; then mkdir -p "$dst"; else mkdir -p "$(dirname "$dst")"; [ -e "$dst" ] || : > "$dst"; fi
    mount --bind "$src" "$dst"
    [ "$mode" = rw ] || mount -o remount,bind,ro "$dst"
done
shift
exec chroot "$T" "$@"
"""


def chroot_cmd(tree, argv, binds=(), env=None):
    """The command line that runs ARGV inside TREE (a root tree of plain user files: the tool or
    builder tree) as root of a private user namespace with its own mount, PID, UTS, IPC and network
    namespaces (no network), /proc, the basic /dev nodes bound from the host and a private /tmp.
    BINDS = [(host path, absolute path in the tree, "ro" | "rw")]; ENV = the whole environment of
    the command (nothing else reaches it). Nothing is mounted on the host: the mounts end with the
    namespace."""
    tree = paths.inside(tree)
    args = []
    for src, dst, mode in binds:
        if not dst.startswith("/") or ".." in dst.split("/") or mode not in ("ro", "rw"):
            raise BuildError("bad bind %r -> %r (%s)" % (src, dst, mode))
        args += [os.path.realpath(src), dst, mode]
    env = dict(env or {"PATH": CLEAN_PATH, "HOME": "/root", "LANG": "C.UTF-8"})
    envargs = ["%s=%s" % kv for kv in sorted(env.items())]
    return USERNS + ["--net", "sh", "-c", _CHROOT_SH, "sh", tree] + args + ["--", "/usr/bin/env", "-i"] \
        + envargs + list(argv)


def remove_tree(path):
    """Remove a folder that may hold files owned by the subordinate ids (a stopped image build)."""
    real = paths.inside(path)
    if not os.path.lexists(real):
        return
    try:
        shutil.rmtree(real)
    except OSError:
        rc = subprocess.call(in_userns(["rm", "-rf", "--one-file-system", "--", real]),
                             env=clean_env(), stdin=subprocess.DEVNULL)
        if rc != 0 or os.path.lexists(real):
            raise BuildError("could not remove %s" % real)


# ---- the tool tree -------------------------------------------------------------------------

def tree_dir():
    return paths.sub("tools", "tree")


def tool(name, *args):
    """The command line that runs NAME from the tool tree with the tree's own loader and
    libraries (no namespace needed: these tools only read and write plain files)."""
    tree = tree_dir()
    for d in ("usr/bin", "usr/sbin"):
        exe = os.path.join(tree, d, name)
        if os.path.isfile(exe):
            break
    else:
        raise BuildError("tool %s not in the tool tree (run: nfua-iso tools)" % name)
    loader = os.path.join(tree, "usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2")
    libs = ":".join(os.path.join(tree, d) for d in ("usr/lib/x86_64-linux-gnu", "lib/x86_64-linux-gnu"))
    return [loader, "--library-path", libs, exe] + list(args)
