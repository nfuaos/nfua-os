"""Which CPUs the game gets: detected from the real CPU layout (/sys; standard library only).

Everything works on PHYSICAL cores (`topology/core_cpus_list`): both threads of a core (SMT /
Hyper-Threading) always go to the same side, so the game gets whole cores.

Auto, per kind of CPU:
  hybrid    Intel P-cores + E-cores (/sys/devices/cpu_core + cpu_atom; else `cpu_capacity` with
            a >= 1.2x ratio): game on the P-cores when there are >= 6 P-cores (background on the
            E-cores); if < 6 P-cores, game gets P + E cores while keeping 2 to 4 E-cores for
            background.
  x3d       AMD with cache groups of different L3 size (when the larger L3 group has >= 6
            physical cores): game on the larger-L3 group (V-cache die), background on the others.
            The `amd_x3d_vcache` driver's mode is shown read-only when present (needs root).
  ccds      several cache groups with the same L3 and >= 6 physical cores per group (e.g. 5950X):
            game on the first group, background on the others. Smaller L3 groups (e.g. Zen/Zen2
            2x3 or 2x4 CCXs) fall through to the `single` rule across all physical cores.
  single    one cache group (or small multi-CCX), not hybrid: more than 4 physical cores -> the
            last max(2, 25%) physical cores are the background, the rest the game; 4 cores or
            fewer -> no split (Manual still can).
Manual: the user's own game cores (saved per machine). Off: no split.
"Lower priority" apps get the last two physical cores of the background (all of it when it is
smaller).

$NFUA_GAMEMODE_SYS points the reader at a fake /sys tree (tests).
"""

import glob
import os

MODES = ("auto", "manual", "off")


def _sys():
    return os.environ.get("NFUA_GAMEMODE_SYS") or "/sys"


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def parse_list(text):
    """"0-3,8,10-11" -> {0, 1, 2, 3, 8, 10, 11}."""
    out = set()
    for part in (text or "").replace("\n", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if a.isdigit() and b.isdigit():
                out.update(range(int(a), int(b) + 1))
        elif part.isdigit():
            out.add(int(part))
    return out


def span(cpus):
    """{0,1,2,3,8} -> "0–3, 8" (for texts)."""
    s = sorted(cpus)
    out, i = [], 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[j] + 1:
            j += 1
        out.append(str(s[i]) if i == j else "%d–%d" % (s[i], s[j]))
        i = j + 1
    return ", ".join(out) or "–"


def _size_kb(text):
    t = (text or "").strip().upper()
    mult = 1
    if t.endswith("K"):
        t = t[:-1]
    elif t.endswith("M"):
        t, mult = t[:-1], 1024
    return int(t) * mult if t.isdigit() else 0


def _cores(n, word="core"):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


# ------------------------------------------------------------------ the machine
class Layout:
    """What /sys says: online CPUs, physical cores, cache groups, core types."""

    def __init__(self, ncpu=None):
        self.base = os.path.join(_sys(), "devices", "system", "cpu")
        cpus = parse_list(_read(os.path.join(self.base, "online")))
        self.cpus = cpus or set(range(ncpu or os.cpu_count() or 1))
        self.cores = []                         # [frozenset of the core's threads], by first cpu
        seen = set()
        for c in sorted(self.cpus):
            if c in seen:
                continue
            sib = None
            for name in ("core_cpus_list", "thread_siblings_list"):
                t = _read(os.path.join(self.base, "cpu%d" % c, "topology", name))
                if t:
                    sib = frozenset(parse_list(t) & self.cpus)
                    break
            sib = sib or frozenset([c])
            sib = sib | {c}
            seen |= sib
            self.cores.append(frozenset(sib))
        self.groups = self._cache_groups()
        self.p, self.e, self.hybrid_how = self._hybrid()
        self.x3d_mode = self._x3d_mode()
        self.model = self._model()

    def core_of(self, cpu):
        return next((c for c in self.cores if cpu in c), frozenset([cpu]))

    def whole(self, cpus):
        """`cpus` widened to whole physical cores."""
        out = set()
        for c in cpus:
            out |= self.core_of(c)
        return out & self.cpus

    def _cache_groups(self):
        groups = []
        for c in sorted(self.cpus):
            cdir = os.path.join(self.base, "cpu%d" % c, "cache")
            try:
                idx = sorted(n for n in os.listdir(cdir) if n.startswith("index"))
            except OSError:
                idx = []
            for n in idx:
                if _read(os.path.join(cdir, n, "level")) == "3":
                    g = frozenset(parse_list(_read(os.path.join(cdir, n, "shared_cpu_list"))) & self.cpus)
                    if g and g not in [x[0] for x in groups]:
                        groups.append((g, _size_kb(_read(os.path.join(cdir, n, "size")))))
                    break
        covered = set().union(*[g for g, _s in groups]) if groups else set()
        return groups if covered == self.cpus else []

    def phys_of(self, cpus):
        """Physical core frozensets wholly contained in `cpus`."""
        return [c for c in self.cores if c <= cpus]

    def _hybrid(self):
        core_dir = os.path.join(_sys(), "devices", "cpu_core")
        atom_dir = os.path.join(_sys(), "devices", "cpu_atom")
        pc = parse_list(_read(os.path.join(core_dir, "cpus"))) & self.cpus
        ec = parse_list(_read(os.path.join(atom_dir, "cpus"))) & self.cpus
        if pc and ec:
            return self.whole(pc), set(self.cpus) - self.whole(pc), "core types"
        has_core_types = os.path.isdir(core_dir) and os.path.isdir(atom_dir)
        checks = [("cpu_capacity", "core capacity", 1.2)]
        if has_core_types:
            checks.append((os.path.join("cpufreq", "cpuinfo_max_freq"), "maximum frequency", 1.15))
        for name, how, gap in checks:
            vals = {}
            for c in self.cpus:
                v = _read(os.path.join(self.base, "cpu%d" % c, name))
                if v and v.isdigit():
                    vals[c] = int(v)
            if len(vals) != len(self.cpus) or not vals:
                continue
            hi, lo = max(vals.values()), min(vals.values())
            if lo <= 0 or hi < lo * gap or hi == lo:
                continue
            cut = (hi + lo) / 2.0
            p = self.whole({c for c, v in vals.items() if v >= cut})
            e = set(self.cpus) - p
            if p and e:
                return p, e, how
        return set(), set(), ""

    def _x3d_mode(self):
        for path in glob.glob(os.path.join(_sys(), "bus", "platform", "drivers", "amd_x3d_vcache", "*", "amd_x3d_mode")):
            v = _read(path)
            if v:
                return v
        return ""

    def _model(self):
        try:
            with open(os.environ.get("NFUA_GAMEMODE_CPUINFO") or "/proc/cpuinfo") as f:
                for line in f:
                    if line.startswith("model name"):
                        return line.split(":", 1)[1].strip()
        except OSError:
            pass
        return ""

    def machine_key(self):
        """Key for the user's manual choice: the CPU model and its CPUs (no machine id)."""
        return "%s|%s" % (self.model or "cpu", span(self.cpus).replace("–", "-").replace(" ", ""))

    def map(self):
        """Groups for the window's CPU map: [(title, [core frozensets])]."""
        if self.p and self.e:
            return [("Performance cores", [c for c in self.cores if c <= self.p]),
                    ("Efficient cores", [c for c in self.cores if c <= self.e])]
        if len(self.groups) >= 2:
            return [("Cache group %d (L3 %d MB)" % (i + 1, s // 1024), [c for c in self.cores if c <= g])
                    for i, (g, s) in enumerate(self.groups)]
        return [("Cores", list(self.cores))]


# ------------------------------------------------------------------ the choice
class Topology:
    def __init__(self, cpus, game, rest, low, split, kind, reason, layout=None):
        self.cpus, self.game, self.rest, self.low = set(cpus), set(game), set(rest), set(low)
        self.split, self.kind, self.reason, self.layout = split, kind, reason, layout

    def as_dict(self):
        return {"cpus": sorted(self.cpus), "game": sorted(self.game), "rest": sorted(self.rest),
                "low": sorted(self.low), "split": self.split, "kind": self.kind, "reason": self.reason}


def _low(lay, rest):
    """The last two physical cores of `rest` (all of it when smaller)."""
    cores = [c for c in lay.cores if c <= rest]
    pick = cores[-2:] if len(cores) > 2 else cores
    out = set()
    for c in pick:
        out |= c
    return out or set(rest)


def auto(lay):
    cpus = lay.cpus
    ncores = len(lay.cores)
    smt = any(len(c) > 1 for c in lay.cores)
    if lay.p and lay.e:
        p = lay.phys_of(lay.p)
        e = lay.phys_of(lay.e)
        if len(p) >= 6:
            return Topology(cpus, lay.p, lay.e, _low(lay, lay.e), True, "hybrid",
                            "Hybrid CPU (%s): game on %s, background on %s" % (
                                lay.hybrid_how, _cores(len(p), "P-core"), _cores(len(e), "E-core")))
        if ncores > 4 and len(e) >= 3:
            need_e = max(1, 6 - len(p))
            bg_count = min(len(e) - 1, max(2, min(4, len(e) - need_e)))
            rest = set().union(*e[-bg_count:])
            game = cpus - rest
            game_e = len(e) - bg_count
            return Topology(cpus, game, rest, _low(lay, rest), True, "hybrid",
                            "Hybrid CPU (%s): game on %s + %s, background on %s" % (
                                lay.hybrid_how, _cores(len(p), "P-core"), _cores(game_e, "E-core"),
                                _cores(bg_count, "E-core")))
        if ncores > 4 and len(e) >= 2:
            return Topology(cpus, lay.p, lay.e, _low(lay, lay.e), True, "hybrid",
                            "Hybrid CPU (%s): game on %s, background on %s" % (
                                lay.hybrid_how, _cores(len(p), "P-core"), _cores(len(e), "E-core")))
    if len(lay.groups) >= 2:
        sizes = {s for _g, s in lay.groups}
        if len(sizes) > 1:
            g = max(lay.groups, key=lambda gs: (gs[1], -min(gs[0])))[0]
            game = lay.whole(g)
            if len(lay.phys_of(game)) >= 6:
                rest = cpus - game
                mode = ("; the V-cache driver prefers %s (changing that needs root)" % lay.x3d_mode) if lay.x3d_mode else ""
                return Topology(cpus, game, rest, _low(lay, rest), True, "x3d",
                                "AMD X3D: game on the V-cache die (%s, %d MB L3), background on the other die%s" % (
                                    _cores(len(lay.phys_of(game))), max(sizes) // 1024, mode))
        else:
            game = lay.whole(lay.groups[0][0])
            if len(lay.phys_of(game)) >= 6:
                rest = cpus - game
                return Topology(cpus, game, rest, _low(lay, rest), True, "ccds",
                                "%d cache groups: game on the first (%s), background on the others (%s)" % (
                                    len(lay.groups), _cores(len(lay.phys_of(game))),
                                    _cores(len(lay.phys_of(rest)))))
    if ncores > 4:
        bg_count = max(2, (ncores + 3) // 4)
        rest = set().union(*lay.cores[-bg_count:])
        game = cpus - rest
        head = "One cache group" if len(lay.groups) <= 1 else "%d small cache groups" % len(lay.groups)
        return Topology(cpus, game, rest, _low(lay, rest), True, "single",
                        "%s: game on %s, background on the last %s (%s)%s" % (
                            head, _cores(ncores - bg_count), _cores(bg_count), span(rest),
                            ", both threads each" if smt else ""))
    return Topology(cpus, cpus, cpus, _low(lay, cpus), False, "small",
                    "%s%s: too few to split (Manual can still do it)" % (
                        _cores(ncores), " with SMT" if smt else ""))


def manual_game(settings, lay):
    """The cores the user ticked for this machine in Manual (whole cores, online CPUs only): what the
    CPU map shows, also when every core is ticked (then there is no split, but the ticks stay)."""
    mine = ((settings or {}).get("manual_game") or {}).get(lay.machine_key())
    return lay.whole(set(mine or ()) & lay.cpus)


def choose(settings=None, ncpu=None, layout=None):
    """The Topology for the settings: cpu_mode auto / manual / off."""
    settings = settings or {}
    lay = layout or Layout(ncpu)
    mode = settings.get("cpu_mode") or "auto"
    a = auto(lay)
    a.layout = lay
    if mode == "off":
        return Topology(lay.cpus, lay.cpus, lay.cpus, a.low, False, "off", "Off: the game shares all CPUs", lay)
    if mode == "manual":
        game = manual_game(settings, lay)
        rest = lay.cpus - game
        if game and rest:
            return Topology(lay.cpus, game, rest, _low(lay, rest), True, "manual",
                            "Manual: game on %s (%s), background on %s" % (
                                _cores(len([c for c in lay.cores if c <= game])), span(game), span(rest)), lay)
        if game:
            return Topology(lay.cpus, lay.cpus, lay.cpus, a.low, False, "manual",
                            "Manual: every core is ticked, so nothing is left for the background and the game "
                            "shares all CPUs (untick at least one core)", lay)
        return Topology(lay.cpus, lay.cpus, lay.cpus, a.low, False, "manual",
                        "Manual: no game cores chosen yet (tick them in the CPU map)", lay)
    return a


def read(ncpu=None):
    """Auto on this machine (or the fake /sys tree)."""
    return choose({}, ncpu)
