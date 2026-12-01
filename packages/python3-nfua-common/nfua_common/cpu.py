"""What instruction sets the processor has (0.2.37; standard library only, read only, no root).

    flags = cpu.flags()          # the flags EVERY processor of /proc/cpuinfo lists, or None
    cpu.x86_level(flags)         # 0 (not x86-64 / unknown), 1 baseline, 2, 3 (AVX2 ...), 4 (AVX-512)
    cpu.has(flags, "avx2")       # True / False / None (unknown: say nothing)

None means "unknown" (not x86, cpuinfo unreadable): callers then claim nothing about any program.
Levels are the x86-64 psABI's, as /proc/cpuinfo names the flags: LZCNT is "abm", OSXSAVE is not
listed by the kernel and "xsave" stands for it. Moved in from Programs and Features (cpucheck.py
cpu_flags / cpu_level) and System Information (info.py cpu_flags / x86_level); see the README's
0.2.37 changes for the one place they differed.

root: the system root to read under. The default "/" follows $NFUA_SYSROOT like every
nfua_common.hw read (tests: a fake tree); any other value is used as given.
"""
import os

LEVELS = {1: ("lm", "cmov", "cx8", "fpu", "fxsr", "mmx", "sse", "sse2"),
          2: ("cx16", "lahf_lm", "popcnt", "pni", "sse4_1", "sse4_2", "ssse3"),
          3: ("avx", "avx2", "bmi1", "bmi2", "f16c", "fma", "abm", "movbe", "xsave"),
          4: ("avx512f", "avx512bw", "avx512cd", "avx512dq", "avx512vl")}
MAX_CPUINFO = 1 << 22


def level_flags(n):
    """Every flag x86-64-vN needs (levels 1..N together)."""
    out = []
    for k in range(1, int(n) + 1):
        out += LEVELS[k]
    return tuple(out)


def _root(root):
    if root in (None, "", "/"):
        from nfua_common import hw
        return hw.root() or "/"
    return root


def parse_flags(text):
    """The flags all processors in a /proc/cpuinfo TEXT share, or None when it lists none."""
    sets = []
    for blk in (text or "").split("\n\n"):
        for line in blk.splitlines():
            k, sep, v = line.partition(":")
            if sep and k.strip() == "flags":
                sets.append(set(v.split()))
                break
    return set.intersection(*sets) if sets else None


def flags(root="/"):
    """The instruction set flags every processor of ROOT/proc/cpuinfo has (their common part), or
    None when the file lists none (not x86) or cannot be read."""
    try:
        with open(os.path.join(_root(root), "proc/cpuinfo"), encoding="utf-8", errors="replace") as f:
            text = f.read(MAX_CPUINFO)
    except OSError:
        return None
    return parse_flags(text)


def x86_level(flags):
    """The highest x86-64 level (1-4) FLAGS meet; 0 when they do not even meet the baseline
    (not x86-64, or None / empty = unknown)."""
    if not flags:
        return 0
    n = 0
    for k in (1, 2, 3, 4):
        if not all(f in flags for f in LEVELS[k]):
            break
        n = k
    return n


def has(flags, name):
    """True / False for one flag, None when FLAGS is unknown."""
    return None if flags is None else name in flags
