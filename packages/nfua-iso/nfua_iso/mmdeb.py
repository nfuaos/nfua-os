"""mmdebstrap, run as root inside a private user namespace (mode `root`).

Why not its own `unshare` mode: that maps root to the subordinate range only, and those ids
cannot enter a home folder with mode 750. Here the user is root inside the namespace (so the
build folder is reachable) and the subordinate range covers the image's other owners.
mmdebstrap supports root mode inside a user namespace (it falls back to bind mounts).
"""
import fcntl
import os

from . import config, paths, runner

MMDEBSTRAP = ("tools", "mmdebstrap", "usr", "bin", "mmdebstrap")
NICE = ["nice", "-n", "19", "ionice", "-c3"]
APT_OPTS = (
    'Acquire::Retries "10"',
    'Acquire::Retries::Delay::Maximum "15"',
    'Acquire::http::Pipeline-Depth "0"',
    'Acquire::https::Pipeline-Depth "0"',
    'Acquire::http::Timeout "60"',
    'Acquire::https::Timeout "60"',
)


def executable():
    p = paths.sub(*MMDEBSTRAP)
    if not os.path.isfile(p):
        raise runner.BuildError("mmdebstrap is not unpacked in build/tools (see README section 2)")
    return p


def command(v, packages, out, cache, hooks=(), setup_hooks=(), essential_hooks=(), variant="apt", late_hooks=(),
            extra_sources=()):
    """The full command line. CACHE is the package cache folder (synced in and out); EXTRA_SOURCES
    are more sources lines (the build's local repository)."""
    os.makedirs(cache, exist_ok=True)
    cmd = ["perl", executable(), "--mode=root", "--format=tar", "--variant=" + variant,
           "--skip=essential/unlink"]
    cmd += ["--aptopt=" + opt for opt in APT_OPTS]
    cmd += ["--include=" + ",".join(packages),
            '--setup-hook=mkdir -p "$1"/var/cache/apt/archives/',
            "--setup-hook=sync-in %s /var/cache/apt/archives/" % cache]
    cmd += ["--setup-hook=" + h for h in setup_hooks]
    cmd += ["--essential-hook=" + h for h in essential_hooks]
    cmd += ["--customize-hook=" + h for h in hooks]
    cmd += ["--customize-hook=" + h for h in late_hooks]
    cmd += ['--customize-hook=rm -rf "$1"/var/cache/apt/archives/partial "$1"/var/cache/apt/archives/lock',
            "--customize-hook=sync-out /var/cache/apt/archives %s" % cache,
            v["suite"], out] + config.mirror_lines(v) + list(extra_sources)
    return NICE + runner.in_userns(cmd)


def run(v, packages, out, cache_name, log, hooks=(), setup_hooks=(), essential_hooks=(), env_extra=None,
        late_hooks=(), extra_sources=()):
    """Build OUT (a .tar) from PACKAGES; the tar is written to OUT.part first."""
    paths.inside(out)
    part = out + ".part"
    if os.path.isdir(part):
        runner.remove_tree(part)
    elif os.path.lexists(part):
        os.unlink(part)
    cache = paths.folder("cache", "apt", cache_name)
    cmd = command(v, packages, part, cache, hooks=hooks, setup_hooks=setup_hooks, essential_hooks=essential_hooks,
                  late_hooks=late_hooks, extra_sources=extra_sources)
    with open(paths.sub("build.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise runner.BuildError("another build is running (build/build.lock)")
        for leftover in os.listdir(paths.folder("tmp")):
            if leftover.startswith("mmdebstrap."):
                runner.remove_tree(os.path.join(paths.sub("tmp"), leftover))
        runner.run(cmd, log, env=runner.clean_env(env_extra))
    os.replace(part, out)
    return out
