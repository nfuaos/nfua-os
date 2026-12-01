#!/usr/bin/python3
"""The package split (M3 wave 0b, contract K1 + K2): `install.py --system --destdir DIR` stages package
nfua-shell (the command only), `--package nfua-shell-dev` the test harness; both only under DIR (a
fresh HOME, the real /usr, /etc and home install folders unchanged: nfua_common.testing.stage). The
staged command runs (--help, --list, --copyright / --brand-check on an exported tree) and refuses
--test without the harness; with both packages staged together --test --list works. The two
package.toml files follow the K2 schema. Needs nfua_common 0.2.42 (testing.stage, packaging)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault("NFUA_SHELL_NO_CACHE_MOVE", "1")
import licences  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, str(detail)[:600]))


lib = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")
sys.path.insert(0, lib)
try:
    from nfua_common import packaging
    from nfua_common.testing import stage
    from nfua_common.testing.check import Checks
except ImportError as e:
    check("the library has nfua_common.packaging + testing.stage (0.2.42+): %s" % e, False)
    print("%d passed, %d failed" % (passed, failed))
    sys.exit(1)

APP = "/usr/lib/nfua/nfua-shell"
with open(os.path.join(HERE, "apps.toml"), "rb") as f:
    shell_row = next(a for a in tomllib.load(f)["app"] if a["id"] == "shell")
repo = licences.repo_files(HERE)


class Into(Checks):
    """The library's checks, counted in this file's own totals."""
    def ok(self, cond, what, detail=None):
        check(what, cond, detail)
        return bool(cond)


t = Into("package")
tmp = tempfile.mkdtemp(prefix="nfua-shell-pkg-")
runs = []
try:
    # ---- package nfua-shell: the command only
    r1 = stage.run(os.path.join(HERE, "install.py"))
    runs.append(r1)
    stage.check(t, r1, arch="all", must=["/usr/bin/nfua-shell", APP + "/nfua_shell.py", APP + "/apps.toml"])
    got = sorted(r1.staged)
    want = sorted(["/usr/bin/nfua-shell"] + [APP + "/" + f for f in
                                             __import__("install").SHELL_FILES])
    check("nfua-shell stages exactly the command, its modules and tables", got == want, got)
    shipped = sorted(APP + "/" + f for f in licences.shipped(repo, shell_row.get("not_shipped", ()))
                     if not os.path.islink(os.path.join(HERE, f)))        # links are never packaged (nor scanned)
    check("the brand check's shipped files of this repo = what package nfua-shell stages (apps.toml not_shipped)",
          shipped == sorted(p for p in got if p.startswith(APP + "/")), (shipped, got))
    check("nfua-shell carries no harness: no tests/, tools/, profiles.py, sudo shim",
          not [p for p in got if p.startswith((APP + "/tests/", APP + "/tools/")) or p.endswith("/profiles.py")])
    check("nfua-shell NEVER includes brand-banned.txt",
          not [p for p in got if os.path.basename(p) == "brand-banned.txt"], got)
    wrapper = open(r1.dest + "/usr/bin/nfua-shell").read()
    check("the wrapper runs the packaged command", 'exec /usr/bin/python3 %s/nfua_shell.py "$@"' % APP in wrapper, wrapper)

    # ---- package nfua-shell-dev: the harness, into the same folder
    r2 = stage.run(os.path.join(HERE, "install.py"), args=["--package", "nfua-shell-dev"])
    runs.append(r2)
    check("nfua-shell-dev: install.py exits 0", r2.rc == 0, (r2.err or r2.out)[-400:])
    check("nfua-shell-dev: nothing written into the fresh HOME", r2.home_files == [], r2.home_files)
    check("nfua-shell-dev: the real /usr, /etc and home install folders unchanged", r2.real_changed == [], r2.real_changed)
    dev = sorted(r2.staged)
    brand_dest = APP + "/dev/brand-banned.txt"
    brand_src = os.path.join(lib, "nfua_common", "data", "brand-banned.txt")
    check("nfua-shell-dev: the sudo shim, its allow list, profiles.py, the shell's tests, brand-banned.txt",
          {APP + "/tools/test-sudo/sudo", APP + "/tools/test-sudo/allow.py", APP + "/profiles.py",
           APP + "/tests/test_package.py", brand_dest} <= set(dev), dev[:12])
    check("nfua-shell-dev: brand-banned.txt is 0644 and matches nfua-common/nfua_common/data/brand-banned.txt",
          (os.stat(r2.dest + brand_dest).st_mode & 0o777) == 0o644
          and open(r2.dest + brand_dest, "rb").read() == open(brand_src, "rb").read(),
          oct(os.stat(r2.dest + brand_dest).st_mode & 0o777))
    check("the two packages share no file", not set(dev) & set(got), sorted(set(dev) & set(got)))
    rep = packaging.stage_report(r2.dest, "all")
    check("nfua-shell-dev's only lint problem is its tests/ folder (a developer package, never on the ISO)",
          rep["problems"] == ["%s/tests: not shipped (tests, git, byte code)" % APP], rep["problems"])
    check("the sudo shim keeps its execute bit", os.access(r2.dest + APP + "/tools/test-sudo/sudo", os.X_OK))
    covered = {p[len(APP) + 1:] for p in got + dev if p.startswith(APP + "/")}
    left = sorted(f for f in repo if f not in covered)
    allowed_left = {"README.md", "LICENSE", ".gitignore", "install.py", "win10shell.py", "nfua-shell"}
    check("every repo file is in one package or a repo-only file (README, LICENSE, packaging, install.py, the links)",
          all(f in allowed_left or f.startswith(("packaging/", "packaging-dev/")) for f in left), left)

    # ---- the staged command runs on its own
    run_home = os.path.join(tmp, "home")
    os.makedirs(run_home)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": run_home, "LANG": "C.UTF-8",
           "XDG_CACHE_HOME": os.path.join(run_home, ".cache"), "XDG_CONFIG_HOME": os.path.join(run_home, ".config"),
           "NFUA_SHELL_NO_CACHE_MOVE": "1", "NFUA_COMMON": lib}

    def cmd(dest, *a):
        p = subprocess.run(["/usr/bin/python3", dest + APP + "/nfua_shell.py"] + list(a), capture_output=True, text=True,
                           env=env, timeout=120, cwd=tmp, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr

    rc, so, se = cmd(r1.dest, "--help")
    check("staged nfua-shell --help", rc == 0 and "--doctor" in so, (rc, se[-300:]))
    rc, so, se = cmd(r1.dest, "--list")
    check("staged nfua-shell --list: the apps of its apps.toml", rc == 0 and "shell" in so.split() and "session" in so.split(), (rc, se[-300:]))
    rc, so, se = cmd(r1.dest, "--test", "shell", "--list")
    check("staged nfua-shell --test without nfua-shell-dev: refused, naming the package", rc == 2 and "nfua-shell-dev" in se, (rc, se[-300:]))
    exp = os.path.join(tmp, "build", "src", "nfua-shell")
    os.makedirs(exp)
    for rel in repo:                                       # an exported tree of this repo (no .git)
        src = os.path.join(HERE, rel)
        if os.path.isfile(src) and not os.path.islink(src):
            os.makedirs(os.path.dirname(os.path.join(exp, rel)), exist_ok=True)
            shutil.copy2(src, os.path.join(exp, rel))
    rc, so, se = cmd(r1.dest, "--copyright", "shell", "--tree", exp, "--json")
    try:
        d = json.loads(so)
    except ValueError:
        d = {}
    check("staged nfua-shell --copyright shell --tree EXPORT --json", rc == 0 and d.get("exported") is True
          and d.get("text", "").startswith("Format: "), (rc, so[:200], se[-300:]))
    rc, so, se = cmd(r1.dest, "--brand-check", "--shipped", "--json", "--tree", exp)
    try:
        rows = json.loads(so)
    except ValueError:
        rows = []
    check("staged nfua-shell --brand-check --shipped --json --tree EXPORT: one row, counts per scope",
          len(rows) == 1 and rows[0]["repo"] == "nfua-shell" and rows[0]["scope"] == "shipped"
          and rows[0]["shipped"]["files"] == len(__import__("install").SHELL_FILES), (rc, so[:300], se[-300:]))
    # both packages in one tree: the harness is there again
    both = os.path.join(tmp, "both")
    shutil.copytree(r1.dest, both, symlinks=True)
    shutil.copytree(r2.dest, both, symlinks=True, dirs_exist_ok=True)
    rc, so, se = cmd(both, "--test", "shell", "--list")
    check("nfua-shell + nfua-shell-dev: --test --list works", rc == 0 and "shell" in so, (rc, se[-300:]))
    rc, so, se = cmd(both, "--brand-check", "--shipped", "--json", "--tree", exp)
    try:
        brows = json.loads(so)
    except ValueError:
        brows = []
    check("nfua-shell + nfua-shell-dev: --brand-check --shipped on exported tree passes",
          rc in (0, 1) and len(brows) == 1 and brows[0]["brand"] == 0
          and not brows[0]["report"].get("rule_problems"), (rc, so[:300], se[-300:]))
    # Without data/brand-banned.txt in nfua_common (like python3-nfua-common), brand-check falls back to _SHELL_DEV_RULES
    pkg_lib = os.path.join(tmp, "pkg_lib")
    shutil.copytree(os.path.join(lib, "nfua_common"), os.path.join(pkg_lib, "nfua_common"),
                    ignore=shutil.ignore_patterns("__pycache__", "brand-banned.txt", "legacy-names.txt"))
    probe = (
        "import json, sys\n"
        "sys.path.insert(0, %r)\n"
        "sys.path.insert(0, %r)\n"
        "from nfua_common import brand\n"
        "brand._SHELL_DEV_RULES = brand.RULES_FILE = %r\n"
        "assert brand.default_rules_file() == %r\n"
        "import nfua_shell\n"
        "rc = nfua_shell.main(['--brand-check', '--shipped', '--json', '--tree', %r])\n"
        "sys.exit(rc)\n"
    ) % (pkg_lib, both + APP, both + brand_dest, both + brand_dest, exp)
    env_pkg = dict(env, NFUA_COMMON=pkg_lib)
    p_pkg = subprocess.run(["/usr/bin/python3", "-c", probe], capture_output=True, text=True,
                           env=env_pkg, timeout=120, cwd=tmp, stdin=subprocess.DEVNULL)
    try:
        prows = json.loads(p_pkg.stdout)
    except ValueError:
        prows = []
    check("staged nfua-shell + nfua-shell-dev --brand-check finds dev/brand-banned.txt when checkout copy absent",
          p_pkg.returncode in (0, 1) and len(prows) == 1 and prows[0]["brand"] == 0
          and not prows[0]["report"].get("rule_problems"),
          (p_pkg.returncode, p_pkg.stdout[:300], p_pkg.stderr[-300:]))

    # ---- install.py's other words
    def inst(*a):
        p = subprocess.run(["/usr/bin/python3", "-I", "-B", os.path.join(HERE, "install.py")] + list(a), capture_output=True,
                           text=True, env=env, timeout=60, cwd=tmp, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    rc, so, se = inst("--status")
    try:
        d = json.loads(so)
    except ValueError:
        d = {}
    check("install.py --status: JSON, no user install, both packages", rc == 0 and d.get("user_install") is None
          and set(d.get("packages", {})) == {"nfua-shell", "nfua-shell-dev"}, (rc, so[:200], se[-200:]))
    rc, so, se = inst()
    check("install.py with no word: no user install (exit 2, says why)", rc == 2 and "no user install" in se, (rc, se[-200:]))
    rc, so, se = inst("--package", "nfua-shell-dev")
    check("--package without --system: refused", rc == 2, (rc, se[-200:]))
    rc, so, se = inst("--system", "--destdir", os.path.join(tmp, "x"), "--package", "nope")
    check("--package of no package: refused", rc == 2 and not os.path.exists(os.path.join(tmp, "x")), (rc, se[-200:]))
    rc, so, se = inst("--system", "--destdir", "/")
    check("--destdir / is refused (the library's Stage)", rc != 0 and "real root" in (se + so), (rc, se[-200:]))

    # ---- K2: the two package.toml files
    r = packaging.check_repo(HERE)
    check("packaging/package.toml follows K2 (nfua-shell)", not r["problems"] and r["data"]["name"] == "nfua-shell",
          r["problems"] + r["warnings"])
    r = packaging.check_repo(os.path.join(HERE, "packaging-dev", "package.toml"))
    check("packaging-dev/package.toml follows K2 (nfua-shell-dev, depends on nfua-shell)",
          not r["problems"] and r["data"]["name"] == "nfua-shell-dev" and "nfua-shell" in r["data"]["depends"],
          r["problems"] + r["warnings"])
finally:
    for r in runs:
        r.cleanup()
    shutil.rmtree(tmp, ignore_errors=True)

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
