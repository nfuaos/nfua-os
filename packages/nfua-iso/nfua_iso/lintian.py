"""lintian on every package of the build (plan 2.3 step 6): run from the tool tree (same archive
snapshot) inside its own user namespace (runner.chroot_cmd: no network, the packages read-only at
/debs). An error tag fails the build unless config/lintian-allow.txt lists it (each line reviewed:
`TAG [PACKAGE-GLOB]  # reason`); warnings and the rest only go to the build log."""
import fnmatch
import os
import re

from . import paths, runner

ALLOW_FILE = os.path.join(paths.CONFIG, "lintian-allow.txt")
LINE_RX = re.compile(r"^([EWIPXO]): ([a-z0-9][a-z0-9+.-]*)(?: \w+)?: ([a-z0-9][a-z0-9-]*)(?:\s+(.*))?$")


def allow_rules(path=None):
    """[(tag, package glob)] of the allow-list (a line without a package glob allows every package)."""
    out = []
    try:
        with open(path or ALLOW_FILE, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                words = line.split("#", 1)[0].split()
                if not words:
                    continue
                if len(words) > 2 or not re.match(r"^[a-z0-9][a-z0-9-]*$", words[0]):
                    raise runner.BuildError("%s:%d: `TAG [PACKAGE-GLOB]  # reason`" % (path or ALLOW_FILE, n))
                if "#" not in line:
                    raise runner.BuildError("%s:%d: every allowed tag needs its reason (# ...)" % (path or ALLOW_FILE, n))
                out.append((words[0], words[1] if len(words) > 1 else "*"))
    except FileNotFoundError:
        pass
    return out


def parse(text):
    """[(level, package, tag, detail)] of lintian's output."""
    out = []
    for line in text.splitlines():
        m = LINE_RX.match(line.strip())
        if m:
            out.append((m.group(1), m.group(2), m.group(3), (m.group(4) or "").strip()))
    return out


def problems(tags, allow):
    """The error tags (E:) the allow-list does not name, as text lines."""
    out = []
    for level, pkg, tag, detail in tags:
        if level != "E":
            continue
        if any(t == tag and fnmatch.fnmatch(pkg, g) for t, g in allow):
            continue
        out.append("%s: %s %s" % (pkg, tag, detail))
    return out


def command(tree, debs_dir, names):
    argv = ["lintian", "--tag-display-limit", "0", "--display-level", ">=info", "--allow-root"] + \
           ["/debs/" + n for n in names]
    env = {"PATH": runner.CLEAN_PATH, "HOME": "/tmp", "LANG": "C.UTF-8", "TMPDIR": "/tmp"}
    return runner.chroot_cmd(tree, argv, binds=[(debs_dir, "/debs", "ro")], env=env)


def check(tree, debs_dir, log):
    """Run lintian on every .deb of DEBS_DIR; raise on an error tag the allow-list does not name."""
    names = sorted(n for n in os.listdir(debs_dir) if n.endswith(".deb"))
    if not names:
        return []
    if not os.path.isfile(os.path.join(tree, "usr", "bin", "lintian")):
        raise runner.BuildError("lintian is not in the tool tree (run: nfua-iso tools)")
    out = log + ".out"
    with open(out, "w", encoding="utf-8") as f:
        rc = runner.run(command(tree, debs_dir, names), log, env=runner.clean_env(), stdout=f, check=False)
    with open(out, encoding="utf-8", errors="replace") as f:
        text = f.read()
    with open(log, "a", encoding="utf-8") as lf:
        lf.write(text)
    tags = parse(text)
    bad = problems(tags, allow_rules())
    if rc not in (0, 1, 2) or (rc != 0 and not tags):
        raise runner.BuildError("lintian did not run (exit %d), log: %s" % (rc, log))
    if bad:
        raise runner.BuildError("lintian errors (config/lintian-allow.txt lists the reviewed ones):\n  "
                                + "\n  ".join(bad))
    runner.say("lintian: %d packages, %d tags (%d warnings), log %s" % (
        len(names), len(tags), sum(1 for t in tags if t[0] == "W"), log))
    return tags
