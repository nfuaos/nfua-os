"""Gate A (README 3 step 2, 5; plan 4.3; decision Q2): the NFUA sources before anything is built.

One source of truth with the shell (wave 0b): check_all() runs `nfua-shell --brand-check --tree
build/src/<repo>... --shipped --release --json` and reads per repo: personal details (every file),
the release problems (root LICENSE, licence classes of the shipped files) and `shipped.brand`. A shell
without exported-tree support gets the same rules in-process (fallback, said in the build log).

Per exported repo (build/src/<repo>):
  * personal = 0, hard: the shared library's personal rules (this machine's user, host and home, the
    local rules file, the hashed e-mail list) over every exported file (names and text);
  * licence, hard: a root LICENSE with the Unlicense text and every file classed by the shell's
    licence classifier (no font, picture or vendored file of unknown licence);
  * brand terms: the hits in the shipped files (names and text) may not exceed the repo's budget
    in config/brand-budget.toml (a repo without a line has budget 0). Budgets only go down (the unit
    suite compares the file with the main branch); hard 0 at M5.
"""
import os
import re
import tomllib

from . import gate, packages, paths, runner

BUDGET_FILE = os.path.join(paths.CONFIG, "brand-budget.toml")
# what a repo's package never carries (plan 3.1 step 1): used to seed budgets of repos not packaged yet
NOT_SHIPPED_DIRS = packages.COPY_SKIP_DIRS | {"docs", "doc"}


class Problems(Exception):
    pass


TABLES = ("budget", "icon_source", "icon_unassigned")
# the licence class that is a budget at M3 (decision 2026-11-28; hard 0 at M5): an icon slot whose
# source picture lies outside every icon source root of the build (the user's icon sets are not shipped
# yet: nfua-icons at M5). Every other licence problem is hard.
ICON_SOURCE_RX = re.compile(r"is not under any source root")
# the second icon class that is a budget at M3 (coordinator 2026-11-28; hard 0 at M5): an icon slot the
# user has not assigned a source to yet (no source in a user set, or origin not "ours"). Icons are assigned
# by the user only (never picked by a build or an agent), so a release before M5 carries these as a count
# that may only go down.
ICON_UNASSIGNED_RX = re.compile(r"^icons: \S+: (?:no source \(a release needs the picture's source in a user set\)"
                                r"|origin '[^']*' \(a release needs \"ours\"\))")


def budgets(path=None, table="budget"):
    """{repo: allowed count} of one table of config/brand-budget.toml (checked): "budget" = brand-term
    hits in the shipped files, "icon_source" = icon slots whose source is outside every source root,
    "icon_unassigned" = icon slots with no source in a user set yet (or an origin that is not "ours")."""
    path = path or BUDGET_FILE
    try:
        with open(path, "rb") as f:
            doc = tomllib.load(f)
    except FileNotFoundError:
        return {}
    extra = sorted(set(doc) - set(TABLES))
    if extra:
        raise runner.BuildError("%s: unknown key(s): %s" % (path, ", ".join(extra)))
    if table not in TABLES:
        raise runner.BuildError("no budget table %r" % table)
    out = {}
    for k, v in doc.get(table, {}).items():
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise runner.BuildError("%s: [%s] %s: a budget is a whole number >= 0" % (path, table, k))
        out[k] = v
    return out


def split_licence(problems):
    """(budget-class problems, hard problems) of a repo's licence problems."""
    soft = [p for p in problems if ICON_SOURCE_RX.search(p)]
    return soft, [p for p in problems if not ICON_SOURCE_RX.search(p)]


def split_unassigned(problems):
    """(unassigned icon slots, the rest) of a repo's licence problems (ICON_UNASSIGNED_RX)."""
    soft = [p for p in problems if ICON_UNASSIGNED_RX.search(p)]
    return soft, [p for p in problems if not ICON_UNASSIGNED_RX.search(p)]


def rules():
    brand, r = gate.load_rules()
    if r is None:
        raise runner.BuildError("gate A: the shared library (nfua_common) was not found: set NFUA_COMMON")
    return brand, r


def personal(src, brand=None, r=None):
    """[(file, line, label)] of personal details in an exported tree (names and text)."""
    if r is None:
        brand, r = rules()
    rep = brand.scan_paths(src, packages.rel_files(src), r)
    return [(h["file"], h["line"], h["label"]) for h in rep["personal"]]


def licence(src):
    """(licence classes, [problem]) of the shipped files of an exported tree (the shell's release rule;
    a test fixture picture under tests/ does not count: plan 4.3)."""
    import re
    files = shipped_rels(src)
    files += [f for f in packages.rel_files(src) if "/" not in f and re.match(r"^(?:LICEN[CS]E|COPYING)", f)
              and f not in files]
    res = packages.licences().classify(src, files=sorted(files))
    return res, list(packages.licences().release_problems(res))


def brand_hits(tree, brand=None, r=None, rels=None):
    """The brand-term hits (file names + text) in TREE's files (RELS: a subset)."""
    if r is None:
        brand, r = rules()
    rels = packages.rel_files(tree) if rels is None else rels
    return brand.scan_paths(tree, rels, r)["hits"]


def shipped_rels(src):
    """The files of an exported repo a package would carry (tests, docs, shots, packaging left out):
    the seed of a budget for a repo whose package does not exist yet."""
    out = []
    for rel in packages.rel_files(src):
        parts = rel.split("/")
        if any(p in NOT_SHIPPED_DIRS for p in parts[:-1]) or rel.endswith((".md", ".pyc")) \
                or rel in packages.COPY_SKIP_FILES:
            continue
        out.append(rel)
    return out


def check_source(name, src, brand=None, r=None):
    """(licence classes, {"personal": [...], "licence": [...]}) of one exported repo."""
    if r is None:
        brand, r = rules()
    pers = ["%s:%s %s" % h for h in personal(src, brand, r)]
    res, lic = licence(src)
    return res, {"personal": pers, "licence": lic}


def check_all(rs):
    """{repo: {"personal": [...], "licence": [...], "brand": n, "via": "shell" | "in-process"}} of every
    exported repo of RS (build/src/<repo>)."""
    srcs = [(r["name"], paths.sub("src", r["name"])) for r in rs]
    if not srcs:
        return {}
    if packages.shell_ok():
        args = ["--brand-check"]
        for _n, src in srcs:
            args += ["--tree", src]
        rc, data, err = packages.shell_json(args + ["--shipped", "--release", "--json"])
        if rc == 2 or not isinstance(data, list):
            raise runner.BuildError("gate A: nfua-shell --brand-check failed (exit %d): %s" % (rc, err.strip()[-400:]))
        rows = {}
        for row in data:
            rep = row.get("report") or {}
            pers = ["%s:%s %s" % (h.get("file"), h.get("line"), h.get("label")) for h in rep.get("personal", [])]
            if row.get("personal") and not pers:
                pers = ["%d personal details" % row["personal"]]
            rows[row["repo"]] = {"personal": pers, "licence": list(row.get("release") or []),
                                 "brand": int(row.get("shipped", {}).get("brand", 0)), "via": "shell"}
        missing = sorted(n for n, _s in srcs if n not in rows)
        if missing:
            raise runner.BuildError("gate A: the shell gave no row for %s" % ", ".join(missing))
        return rows
    brand, r = rules()
    rows = {}
    for name, src in srcs:
        _res, probs = check_source(name, src, brand, r)
        rows[name] = dict(probs, brand=len(brand_hits(src, brand, r, shipped_rels(src))), via="in-process")
    return rows


def over_budget(rows, budget, key="brand", what="brand-term hits in the shipped files", table="budget"):
    """[problem] of every repo whose count (ROWS[repo][KEY]) exceeds its budget."""
    return ["%s: %d %s, the budget is %d (config/brand-budget.toml [%s])"
            % (n, x[key], what, budget.get(n, 0), table) for n, x in sorted(rows.items())
            if x.get(key, 0) > budget.get(n, 0)]


def report(results):
    """Text lines of a gate A run: RESULTS = {repo: {"personal": [...], "licence": [...], "brand": n, "budget": n}}."""
    out = []
    for name in sorted(results):
        x = results[name]
        bits = ["personal %d" % len(x.get("personal", [])), "licence %d" % len(x.get("licence", []))]
        if "brand" in x:
            bits.append("brand %d / budget %d" % (x["brand"], x.get("budget", 0)))
        if "icon_source" in x:
            bits.append("icon sources %d / budget %d" % (x["icon_source"], x.get("icon_budget", 0)))
        if "icon_unassigned" in x:
            bits.append("unassigned icons %d / budget %d" % (x["icon_unassigned"], x.get("unassigned_budget", 0)))
        if x.get("via"):
            bits.append("via " + x["via"])
        out.append("  %-22s %s" % (name, ", ".join(bits)))
        for k in ("personal", "licence", "over"):
            for p in x.get(k, [])[:20]:
                out.append("      %s: %s" % (k, p))
    return out
