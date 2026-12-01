"""The builder tree (plan 2.3 step 3): one root tree from the same archive snapshot as the image,
with the compilers and the development files the NFUA apps build with, made once per snapshot and
package list and cached like the tool tree (build/builder/tree + tree.json). Each repo is staged
inside it (step 4): `python3 -E -s -B /src/install.py --system --destdir /out` as root of a private
user namespace (runner.chroot_cmd: no network, a clean environment, an empty HOME that must stay
empty), with the exported source read-only at /src and the staged (pinned) library read-only in its
installed place ($NFUA_COMMON points there)."""
import json
import os
import tarfile

from . import mmdeb, paths, runner, tools

PACKAGES = ["build-essential", "pkg-config", "cmake", "qt6-base-dev", "libx11-dev", "libxi-dev", "libxft-dev",
            "libxrandr-dev", "libxres-dev", "libxfixes-dev", "libxext-dev", "libxcb1-dev", "libxcb-xfixes0-dev",
            "libsystemd-dev", "libobs-dev", "libvulkan-dev", "libegl-dev", "libpixman-1-dev", "libpciaccess-dev",
            "file", "python3", "python3-pil", "python3-gi", "gir1.2-gdkpixbuf-2.0", "python3-pyqt6",
            "python3-pyqt6.qtsvg", "python3-xdg", "python3-dbus", "python3-cryptography"]
LIBRARY_DEST = "/usr/lib/python3/dist-packages/nfua_common"
STAGE_ENV = {"PATH": runner.CLEAN_PATH, "HOME": "/home/stage", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
             "QT_QPA_PLATFORM": "offscreen"}


class StageError(runner.BuildError):
    """A failed staging run; RC = the install.py exit code (the session's hotkey check exits 2)."""
    def __init__(self, msg, rc):
        super().__init__(msg)
        self.rc = rc


def tree_dir():
    return paths.sub("builder", "tree")


def _stamp(v):
    return {"snapshot": v["snapshot"], "suite": v["suite"], "packages": PACKAGES}


def ensure(v, force=False):
    """The builder tree for variant V's snapshot (built when missing or when the list changed)."""
    tree = tree_dir()
    stamp_file = paths.sub("builder", "tree.json")
    want = _stamp(v)
    if not force and os.path.isdir(tree):
        try:
            with open(stamp_file) as f:
                if json.load(f) == want:
                    return tree
        except (OSError, ValueError):
            pass
    runner.say("builder tree: building (%s)" % v["snapshot"])
    paths.folder("builder")
    tar = paths.sub("builder", "builder.tar")
    mmdeb.run(v, PACKAGES, tar, "builder", runner.log_path("buildertree"))
    runner.remove_tree(tree)
    os.makedirs(tree)
    with tarfile.open(tar) as t:
        members = [m for m in t.getmembers() if not (m.isdev() or m.isfifo())]
        t.extractall(tree, members=members, filter=tools._plain)
    os.unlink(tar)
    with open(stamp_file, "w") as f:
        json.dump(want, f)
    runner.say("builder tree: ready")
    return tree


def stage_command(tree, src, out, home, library=None, extra=(), extra_binds=(), env_extra=None, installer="install.py"):
    """The command line that stages SRC (an exported repo) into OUT inside TREE (K1)."""
    binds = [(src, "/src", "ro"), (out, "/out", "rw"), (home, STAGE_ENV["HOME"], "rw")]
    env = dict(STAGE_ENV)
    if library:
        binds.append((library, LIBRARY_DEST, "ro"))
        env["NFUA_COMMON"] = os.path.dirname(LIBRARY_DEST)      # the pinned library, never a checkout
    binds += list(extra_binds)
    env.update(env_extra or {})
    # -E -s (no PYTHON* variables, no user site) instead of -I: -I implies -P, which drops the
    # script's own folder from sys.path and breaks installers that import their sibling modules
    argv = ["python3", "-E", "-s", "-B", "/src/" + installer, "--system", "--destdir", "/out"] + list(extra)
    return runner.chroot_cmd(tree, argv, binds=binds, env=env)


def stage(tree, src, out, log, library=None, extra=(), extra_binds=(), env_extra=None, installer="install.py"):
    """Stage SRC into OUT (made empty first). Checks K1: exit 0, only usr/ and etc/ at the top of
    OUT, the HOME of the run still empty. Returns OUT."""
    for p in (src, out):
        paths.inside(p)
    if os.path.lexists(out):
        runner.remove_tree(out)
    os.makedirs(out)
    home = out + ".home"
    runner.remove_tree(home)
    os.makedirs(home)
    try:
        cmd = stage_command(tree, src, out, home, library, extra, extra_binds, env_extra, installer)
        rc = runner.run(cmd, log, env=runner.clean_env(), check=False)
        if rc != 0:
            raise StageError("%s: %s --system --destdir failed (exit %d), log: %s"
                             % (os.path.basename(src), installer, rc, log), rc)
        if os.listdir(home):
            raise runner.BuildError("%s: install.py --system wrote into HOME (%s): K1 allows only DESTDIR"
                                    % (os.path.basename(src), ", ".join(sorted(os.listdir(home)))))
    finally:
        runner.remove_tree(home)
    top = sorted(os.listdir(out))
    bad = [t for t in top if t not in ("usr", "etc")]
    if bad:
        raise runner.BuildError("%s: install.py --system wrote outside usr/ and etc/ of DESTDIR: %s"
                                % (os.path.basename(src), ", ".join(bad)))
    if not top:
        raise runner.BuildError("%s: install.py --system staged nothing" % os.path.basename(src))
    return out
