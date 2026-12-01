"""Does a program need a newer processor than this one? Read-only, and never a guess.

The processor: the instruction set flags every processor in /proc/cpuinfo shares. When there
are none (not x86, not readable) nothing is said about any program.

What a program needs comes from two sources only:

1. The marker in the program's own files: the GNU property note "x86 ISA needed" (x86-64
   baseline / v2 / v3 / v4) the build tools write into an ELF file. The system's loader reads
   the same note and refuses to start a file whose level the processor lacks ("CPU ISA level is
   lower than required"), so a marked file really cannot run here. Read are only the files a
   program STARTS with: the bin folders of a package, the files its launchers start, the top of
   a program folder (and its bin/). Never libraries: a program may carry x86-64-v3 copies it
   loads only on processors that have AVX2 (glibc-hwcaps folders and the like). A file built
   for AVX2 without the marker is not found: then only source 2 can tell.
2. cpu-needs.toml (this folder) and the user's own ~/.config/nfua/programs/cpu-needs.toml:
   programs whose makers SAY they need a feature. Every entry names its source; an entry without
   one, or with an unknown need, is ignored (counted in `ignored`). This is for what files cannot
   show: AppImages (the program is packed inside), Steam games (often files for another system), snaps,
   flatpaks, programs that check the processor themselves.

`gap(program, inv)` -> None or {"needs", "missing", "label", "text", "why"}: only when the
processor lacks what the program needs. A processor that has it gets nothing at all.

The processor's flags / level and the ELF marker are the shared library's (nfua_common.cpu and
nfua_common.elf, 0.2.37; this file's own copies before Wave C gave the same answers).
"""

import fnmatch
import os

import wire  # noqa: F401  (puts nfua_common on the path)
import nfua_common
nfua_common.require(1, "0.2.37")    # nfua_common.cpu / elf (this file's own copies until Wave C)
from nfua_common import cpu, elf    # the processor's flags + x86-64 level; the ELF "ISA needed" marker
import inventory
from tools import HOME, ROOT, sys_path

try:
    import tomllib
except ImportError:          # Python < 3.11
    tomllib = None

APP_DIR = os.path.dirname(os.path.realpath(__file__))
DATA_FILES = (os.path.join(APP_DIR, "cpu-needs.toml"),
              os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"),
                           "nfua", "programs", "cpu-needs.toml"))

NAMES = {"avx2": "AVX2", "avx512f": "AVX-512", "avx": "AVX", "sse4_2": "SSE4.2", "fma": "FMA3",
         "popcnt": "POPCNT", "ssse3": "SSSE3", "sse4_1": "SSE4.1", "bmi2": "BMI2", "movbe": "MOVBE"}
# the first missing one of these names the badge ("needs AVX2"): the feature people know
HEADLINE = ("avx512f", "avx2", "avx", "fma", "sse4_2", "sse4_1", "ssse3", "popcnt")


# what an entry of cpu-needs.toml may say -> (label, the flags it means)
NEEDS = {"avx": ("AVX", ("avx",)), "avx2": ("AVX2", ("avx2",)), "fma": ("FMA3", ("fma",)),
         "avx512": ("AVX-512", ("avx512f",)), "sse4.2": ("SSE4.2", ("sse4_2",)),
         "x86-64-v2": ("x86-64-v2", cpu.level_flags(2)), "x86-64-v3": ("x86-64-v3", cpu.level_flags(3)),
         "x86-64-v4": ("x86-64-v4", cpu.level_flags(4))}

BIN_DIRS = ("/usr/bin/", "/usr/sbin/", "/usr/games/", "/bin/", "/sbin/", "/usr/local/bin/")
MAX_FILES = 64                     # start files read per program (each: the header and its notes)


# ------------------------------------------------------------------ the processor
def cpu_flags():
    """The flags all processors share (nfua_common.cpu.flags under this app's sandbox root), or
    None (unknown: then nothing is claimed)."""
    return cpu.flags(ROOT or "/")


# ------------------------------------------------------------------ the data file
def load_needs(files=DATA_FILES):
    """-> (entries, ignored): entries [{"match", "needs", "source"}] with a known need and a source."""
    entries, ignored = [], 0
    for path in files:
        if tomllib is None or not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, ValueError):
            ignored += 1
            continue
        for e in data.get("program", []) if isinstance(data.get("program"), list) else []:
            if not isinstance(e, dict):
                ignored += 1
                continue
            m, n, s = (str(e.get(k) or "").strip() for k in ("match", "needs", "source"))
            if ":" not in m or n.lower() not in NEEDS or not s:
                ignored += 1
                continue
            entries.append({"match": m, "needs": n.lower(), "source": s, "file": path})
    return entries, ignored


def names_of(p):
    """What a cpu-needs.toml `match` may name for this row: kind:name."""
    if p.kind == "deb":
        return ["deb:" + n.split(":", 1)[0] for n in p.packages]
    if p.kind in ("appimage", "folder"):
        return ["%s:%s" % (p.kind, os.path.basename(p.path))]
    if p.kind == "steam":
        return ["steam:" + str(p.extra.get("appid", ""))]
    if p.kind in ("snap", "flatpak"):
        return [p.key]
    return []


def matches(entry, p):
    kind, _, pat = entry["match"].partition(":")
    return any(n.partition(":")[0] == kind and fnmatch.fnmatch(n.partition(":")[2].lower(), pat.lower())
               for n in names_of(p))


# ------------------------------------------------------------------ the start files
def _launcher_targets(p):
    out = []
    for lp in p.launchers:
        l = inventory.read_launcher(lp, lp.startswith(HOME + "/"))
        w = inventory.exec_words(l.exec) if l else []
        while w and os.path.basename(w[0]) in inventory.INTERPRETERS:
            w = [x for x in w[1:] if not x.startswith("-")]
        t = inventory.which(w[0]) if w else None
        if t:
            out.append(t)
    return out


def _package_list(name):
    base = sys_path("/var/lib/dpkg/info/")
    for cand in (name, name.split(":", 1)[0]):
        try:
            with open(base + cand + ".list", encoding="utf-8", errors="replace") as f:
                return f.read().splitlines()
        except OSError:
            continue
    return []


def start_files(p):
    """The files this row starts with (system paths already inside the sandbox root)."""
    cands = []
    if p.kind == "deb":
        for n in p.packages:
            cands += [sys_path(x) for x in _package_list(n) if x.startswith(BIN_DIRS)]
        cands += _launcher_targets(p)
    elif p.kind == "folder" and p.path:
        top = os.path.realpath(p.path)
        cands += [t for t in _launcher_targets(p) if os.path.realpath(t).startswith(top + "/")]
        for d in (top, os.path.join(top, "bin")):
            try:
                cands += sorted(os.path.join(d, n) for n in os.listdir(d))
            except OSError:
                pass
    out, seen = [], set()
    for c in cands:
        r = os.path.realpath(c)
        if r in seen or "/glibc-hwcaps/" in r or not os.path.isfile(r) or not os.access(r, os.X_OK):
            continue
        seen.add(r)
        out.append(r)
        if len(out) >= MAX_FILES:
            break
    return out


# ------------------------------------------------------------------ the verdict
def _missing(flags, need):
    return [f for f in need if f not in flags]


def _headline(missing, label):
    for f in HEADLINE:
        if f in missing:
            return NAMES[f]
    return label


def text_of(g):
    return "needs %s: this processor doesn't have it" % g["needs"]


class Checker:
    """One processor, one data file: `gap(p)` for each row (thread-safe: reads only)."""

    def __init__(self, flags=None, entries=None):
        self.flags = cpu_flags() if flags is None else flags
        self.level = cpu.x86_level(self.flags)
        if entries is None:
            entries, self.ignored = load_needs()
        else:
            self.ignored = 0
        self.entries = entries

    def known(self):
        return self.flags is not None

    def gap(self, p):
        if self.flags is None or p.system or p.kind == "shell":
            return None
        for e in self.entries:
            if matches(e, p):
                label, need = NEEDS[e["needs"]]
                miss = _missing(self.flags, need)
                if miss:
                    return self._out(miss, label, "%s says so: %s" % (os.path.basename(e["file"]), e["source"]))
        if self.level >= 4:
            return None                         # no marker asks for more than x86-64-v4
        for f in start_files(p):
            lvl = elf.isa_needed(f)
            if lvl and lvl > 1:
                miss = _missing(self.flags, cpu.level_flags(lvl))
                if miss:
                    from tools import unroot
                    return self._out(miss, "x86-64-v%d" % lvl,
                                     "%s is built for x86-64-v%d (the marker in the file; the system will "
                                     "not start it on this processor)" % (unroot(f), lvl))
        return None

    def _out(self, miss, label, why):
        g = {"needs": _headline(miss, label), "label": label, "missing": [NAMES.get(f, f) for f in miss], "why": why}
        g["text"] = text_of(g)
        return g
