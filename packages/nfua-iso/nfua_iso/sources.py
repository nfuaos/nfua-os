"""NFUA repos in the image (README 3 step 1, 4.3): `git archive` of each pinned commit of
config/repos.toml -> build/src/<name> (only committed files, no history). Each repo becomes one
package (nfua_iso/packages.py): `stage = "install"` (K1 install.py --system --destdir, the default)
or `stage = "copy"` (the export, or its `subdir`, copied to `dest`); `package` is the binary
package's name (it must match the K2 file); `session = true` marks the repo whose staging gets the
K3 hotkey table."""
import io
import os
import re
import subprocess
import tarfile
import tomllib

from . import config, paths, runner

NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]*$")              # the repo folder (nfua-*, or e.g. snip)
COMMIT_RX = re.compile(r"^[0-9a-f]{40}$")
DEST_RX = re.compile(r"^usr/(?:lib|share)/[A-Za-z0-9._/-]+$")
STAGES = ("install", "copy")
KEYS = {"name", "package", "commit", "stage", "dest", "subdir", "parts", "exclude", "needs", "session", "installer"}
INSTALLER_RX = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*\.py$")
PACKAGE_RX = re.compile(r"^(?:(?:nfua-|python3-nfua-)[a-z0-9][a-z0-9+.-]*|linux-gamecapture)$")
PART_RX = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")


def _rel_ok(p):
    return bool(PART_RX.match(p)) and ".." not in p.split("/") and not p.endswith("/")


def repos():
    """The entries of config/repos.toml, checked (ConfigError on anything unexpected)."""
    path = os.path.join(paths.CONFIG, "repos.toml")
    with open(path, "rb") as f:
        data = tomllib.load(f)
    out = []
    extra = sorted(set(data) - {"repo"})
    if extra:
        raise config.ConfigError("%s: unknown key(s): %s" % (path, ", ".join(extra)))
    for r in data.get("repo", []):
        name = r.get("name", "")
        if not NAME_RX.match(name):
            raise config.ConfigError("%s: bad repo name %r" % (path, name))
        bad = sorted(set(r) - KEYS)
        if bad:
            raise config.ConfigError("%s: %s: unknown key(s): %s" % (path, name, ", ".join(bad)))
        if not COMMIT_RX.match(r.get("commit", "")):
            raise config.ConfigError("%s: %s: commit must be a full 40-character id" % (path, name))
        pkg = r.get("package", "")
        if not isinstance(pkg, str) or not PACKAGE_RX.match(pkg):
            raise config.ConfigError("%s: %s: package must be an NFUA package name (nfua-*, python3-nfua-*, linux-gamecapture)" % (path, name))
        stage = r.get("stage", "install")
        if stage not in STAGES:
            raise config.ConfigError("%s: %s: stage must be one of %s" % (path, name, ", ".join(STAGES)))
        dest = r.get("dest", "")
        if stage == "copy" and (not DEST_RX.match(dest) or ".." in dest.split("/")):
            raise config.ConfigError("%s: %s: dest must be a folder under usr/lib/ or usr/share/" % (path, name))
        if stage == "install" and (dest or r.get("subdir")):
            raise config.ConfigError("%s: %s: dest / subdir are for stage = \"copy\" (install.py decides)" % (path, name))
        sub = r.get("subdir", "")
        if sub and not _rel_ok(sub):
            raise config.ConfigError("%s: %s: bad subdir %r" % (path, name, sub))
        installer = r.get("installer", "install.py")
        if not isinstance(installer, str) or not INSTALLER_RX.match(installer) or (stage == "copy" and "installer" in r):
            raise config.ConfigError("%s: %s: installer must be a .py file name at the repo root (stage install)" % (path, name))
        if not isinstance(r.get("session", False), bool) or (r.get("session") and stage != "install"):
            raise config.ConfigError("%s: %s: session must be true / false (and stage install)" % (path, name))
        for key in ("parts", "exclude"):
            for p in r.get(key, []):
                if not _rel_ok(p):
                    raise config.ConfigError("%s: %s: bad %s path %r" % (path, name, key, p))
        for f in r.get("needs", {}):
            if not _rel_ok(f):
                raise config.ConfigError("%s: %s: bad needs file %r" % (path, name, f))
        out.append({"name": name, "package": pkg, "commit": r["commit"], "stage": stage, "dest": dest, "subdir": sub,
                    "parts": list(r.get("parts", [])), "exclude": list(r.get("exclude", [])),
                    "needs": dict(r.get("needs", {})), "session": bool(r.get("session", False)),
                    "installer": installer})
    if len({r["name"] for r in out}) != len(out):
        raise config.ConfigError("%s: a repo is listed twice" % path)
    if len({r["package"] for r in out}) != len(out):
        raise config.ConfigError("%s: two repos build the same package" % path)
    if sum(r["session"] for r in out) > 1:
        raise config.ConfigError("%s: only one repo can be the session" % path)
    return out


def default_apps_dirs():
    """The apps folder without $NFUA_ISO_APPS: next to this repo, then $NFUA_APPS_DIR / $NFUA_SHELL_ROOT."""
    out = [os.path.dirname(paths.REPO)]
    for var in ("NFUA_APPS_DIR", "NFUA_SHELL_ROOT"):
        val = os.environ.get(var)
        if val and val not in out:
            out.append(val)
    return out


def apps_dirs(environ=None):
    """Where the repos are: $NFUA_ISO_APPS, else the folder next to this repo and any parent
    workspace root in $NFUA_APPS_DIR or $NFUA_SHELL_ROOT (harness exports run outside the main tree)."""
    env = (environ if environ is not None else os.environ).get("NFUA_ISO_APPS")
    if env:
        return [env]
    return default_apps_dirs()


def repo_dir(name):
    for base in apps_dirs():
        d = os.path.join(base, name)
        if os.path.exists(os.path.join(d, ".git")):
            return d
    raise runner.BuildError("repo %s not found (looked in %s)" % (name, ", ".join(apps_dirs())))


def _excluded(member, exclude):
    n = member[2:] if member.startswith("./") else member
    return any(n == e or n.startswith(e + "/") for e in exclude) or "__pycache__" in n.split("/")


def export(r):
    """build/src/<name> = the files of commit r["commit"] (parts only, exclusions dropped)."""
    src = repo_dir(r["name"])
    git = ["git", "-C", src]
    env = runner.clean_env({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    if subprocess.call(git + ["cat-file", "-e", r["commit"] + "^{commit}"], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) != 0:
        raise runner.BuildError("%s: commit %s is not in %s" % (r["name"], r["commit"], src))
    parts = list(r["parts"])
    if parts:                            # gate A reads the root licence even when only parts ship
        ls = subprocess.run(git + ["ls-tree", "--name-only", r["commit"]], env=env, capture_output=True, text=True,
                            stdin=subprocess.DEVNULL)
        parts += [n for n in ls.stdout.split("\n") if re.match(r"^(?:LICEN[CS]E|COPYING)(?:\.[A-Za-z]+)?$", n)
                  and n not in parts]
    p = subprocess.run(git + ["archive", "--format=tar", r["commit"], "--"] + parts, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise runner.BuildError("%s: git archive failed: %s" % (r["name"], p.stderr.decode(errors="replace").strip()))
    out = paths.sub("src", r["name"])
    runner.remove_tree(out)
    os.makedirs(out)
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
        members = [m for m in t.getmembers() if not _excluded(m.name, r["exclude"])]
        t.extractall(out, members=members, filter="data")
    for f, text in r["needs"].items():
        fp = os.path.join(out, f)
        try:
            with open(fp, encoding="utf-8", errors="replace") as fh:
                found = text in fh.read()
        except FileNotFoundError:
            found = False
        if not found:
            raise runner.BuildError("%s %s: %s has no %r, which the installer needs: pin a commit that has it "
                                    "(config/repos.toml)" % (r["name"], r["commit"][:7], f, text))
    return out


def export_all():
    """Export every repo of config/repos.toml to build/src/<name> (emptied first)."""
    rs = repos()
    runner.remove_tree(paths.sub("src"))
    paths.folder("src")
    for r in rs:
        export(r)
        runner.say("sources: %s %s -> package %s" % (r["name"], r["commit"][:7], r["package"]))
    return rs
