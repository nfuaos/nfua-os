"""The NFUA repo packages (plan 2.3 steps 4-6, README 3 step 3): one binary package per pinned repo
of config/repos.toml, from its `git archive` export in build/src/<repo>.

Per repo:
  * stage: `install` (K1, the default) = `install.py --system --destdir` inside the builder tree's
    user namespace (builder.stage); `copy` = the export (or its `subdir`) copied to `dest` (for repos
    whose installer has no K1 mode yet: library, hwsetup, boot splash);
  * metadata: K2 `packaging/package.toml` of the repo, or for a `copy` repo the pipeline's own
    `config/packaging/<repo>/` (never both); version `<base>+<YYYYMMDD>.<HHMMSS>.g<short id>` from the
    pinned commit's committer time (UTC);
  * DEBIAN/control, md5sums, conffiles (every file under /etc), maintainer scripts (the repo's
    fragments wrapped, plus the Q10 byte-code steps), /usr/share/doc/<pkg>/copyright (DEP-5 from the
    shell's licence classifier on the exported tree) and changelog.gz;
  * dpkg-deb (root:root, fixed modes and times), then debs.lint() (owners, paths, wiring, ELF, ...).
The K3 hotkey table of every package.toml goes to the session repo's staging (`--hotkeys FILE`)."""
import gzip
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import time

from . import builder, config, paths, pkgtoml, runner, sources

OWN_RX = re.compile(r"^(?:nfua-|python3-nfua-|linux-gamecapture$)")
MAINTAINER = "NFUA OS <hinoobfromua@gmail.com>"
OVERLAY = os.path.join(paths.CONFIG, "packaging")
# Q10: the package's own Python folders get byte code in postinst (users cannot write there)
CODE_ROOTS = ("usr/lib/nfua/", "usr/lib/python3/dist-packages/nfua_common")
# `copy` repos: what never ships (README 5.8, plan 3.1 step 1)
COPY_SKIP_DIRS = {"tests", "test", "shots", "design", "scratch", "packaging", ".git", ".github", "__pycache__"}
COPY_SKIP_FILES = {".gitignore", ".gitattributes", "LICENSE"}
DEP5 = "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"


def own(name):
    """True for a package name of ours (gate B never trusts its files as archive content)."""
    return bool(OWN_RX.match(name))


def rel_files(root):
    """Sorted relative paths of every file and link under ROOT."""
    out = []
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for n in sorted(files) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            out.append(os.path.relpath(os.path.join(d, n), root))
    return sorted(out)


# ---- metadata ------------------------------------------------------------------------------

def packaging_dir(r, src):
    """The folder holding package.toml (+ maintainer fragments) for repo R exported to SRC."""
    mine = os.path.join(src, "packaging")
    overlay = os.path.join(OVERLAY, r["name"])
    has_mine = os.path.isfile(os.path.join(mine, "package.toml"))
    has_overlay = os.path.isfile(os.path.join(overlay, "package.toml"))
    if has_mine and has_overlay:
        raise runner.BuildError("%s: both packaging/package.toml and config/packaging/%s exist: drop the "
                                "pipeline's copy" % (r["name"], r["name"]))
    if has_mine:
        return mine
    if has_overlay:
        return overlay
    raise runner.BuildError("%s %s: no packaging/package.toml (K2) and no config/packaging/%s" %
                            (r["name"], r["commit"][:7], r["name"]))


def metadata(r, src, brand_check=None):
    """(K2 dict, {script: fragment}) of repo R."""
    folder = packaging_dir(r, src)
    try:
        cfg = pkgtoml.load(os.path.join(folder, "package.toml"), brand_check)
        frags = pkgtoml.fragments(folder)
    except pkgtoml.PackageTomlError as e:
        raise runner.BuildError(str(e))
    if r.get("package") and cfg["name"] != r["package"]:
        raise runner.BuildError("%s: package.toml names %r, config/repos.toml %r" % (r["name"], cfg["name"], r["package"]))
    return cfg, frags


def commit_time(r):
    """The pinned commit's committer time (Unix seconds)."""
    src = sources.repo_dir(r["name"])
    env = runner.clean_env({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    p = subprocess.run(["git", "-C", src, "show", "-s", "--format=%ct", r["commit"]], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL)
    if p.returncode != 0 or not p.stdout.strip().isdigit():
        raise runner.BuildError("%s: no committer time for %s" % (r["name"], r["commit"]))
    return int(p.stdout.strip())


def full_version(base, when, commit):
    """`<base>+<YYYYMMDD>.<HHMMSS>.g<short id>` (plan 2.2; native, no Debian revision)."""
    return "%s+%s.g%s" % (base, time.strftime("%Y%m%d.%H%M%S", time.gmtime(when)), commit[:7])


# ---- the copyright file (DEP-5) ------------------------------------------------------------

def shell_dir(environ=None):
    """$NFUA_SHELL, else nfua-shell next to this repo / in the apps folder (its main folder)."""
    env = (environ if environ is not None else os.environ).get("NFUA_SHELL")
    ok = lambda d: bool(d) and os.path.isfile(os.path.join(d, "licences.py"))
    if ok(env):
        return env
    for base in sources.apps_dirs(environ) + sources.default_apps_dirs():
        if ok(os.path.join(base, "nfua-shell")):
            return os.path.join(base, "nfua-shell")
    return None


_LICENCES = {}


def licences():
    """The shell's licence classifier (`nfua-shell --copyright` uses the same functions)."""
    d = shell_dir()
    if not d:
        raise runner.BuildError("the shell's licences.py was not found (set NFUA_SHELL): no copyright files")
    if d not in _LICENCES:
        spec = importlib.util.spec_from_file_location("nfua_iso_shell_licences", os.path.join(d, "licences.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _LICENCES[d] = mod
    return _LICENCES[d]


def classify(src):
    """The licence classes of every file of an exported tree (no git needed: the file list is a walk)."""
    lic = licences()
    return lic.classify(src, files=rel_files(src))


def shell_ok(d=None):
    """True when the shell knows exported trees (wave 0b: --brand-check --tree DIR --shipped --json,
    --copyright APP --tree DIR --json); older shells get the in-process fallback."""
    d = d or shell_dir()
    try:
        with open(os.path.join(d, "nfua_shell.py"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except (OSError, TypeError):
        return False
    return "--shipped" in text and "exported" in text and os.path.isfile(os.path.join(d, "nfua-shell"))


def shell_env():
    """The shell's environment for its read-only checks: the account's real HOME (its local personal
    rules file lives in its config folder), no display, session or assistant variables."""
    import pwd
    env = {"PATH": runner.CLEAN_PATH, "HOME": pwd.getpwuid(os.getuid()).pw_dir, "LANG": "C.UTF-8"}
    for k in ("XDG_CONFIG_HOME", "NFUA_BRAND_PERSONAL", "NFUA_COMMON"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def shell_json(args, timeout=1800):
    """(exit code, parsed JSON or None, stderr) of `nfua-shell ARGS`."""
    d = shell_dir()
    p = subprocess.run(["python3", "-B", os.path.join(d, "nfua-shell")] + list(args), capture_output=True, text=True,
                       env=shell_env(), stdin=subprocess.DEVNULL, timeout=timeout)
    try:
        data = json.loads(p.stdout) if p.stdout.strip() else None
    except ValueError:
        data = None
    return p.returncode, data, p.stderr


def copyright_text(r, src):
    """The DEP-5 copyright file of repo R exported to SRC: `nfua-shell --copyright <repo> --tree SRC
    --json` (one source of truth with gate A), else (an older shell, a repo the shell does not know)
    the shell's own licence classifier in-process on the exported file list."""
    if shell_ok():
        rc, data, _err = shell_json(["--copyright", r["name"], "--tree", src, "--json"], timeout=600)
        if rc in (0, 1) and isinstance(data, dict) and str(data.get("text", "")).startswith(DEP5):
            return data["text"]
    return licences().dep5(r["name"], classify(src), ())


def changelog_gz(pkg, version, repo, commit, when):
    """The native package's changelog.gz (one entry for the pinned commit), reproducible."""
    stamp = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(when))
    text = ("%s (%s) resolute; urgency=medium\n\n  * Built from %s commit %s.\n\n -- %s  %s\n"
            % (pkg, version, repo, commit[:12], MAINTAINER, stamp))
    import io
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=0) as g:
        g.write(text.encode())
    return buf.getvalue()


# ---- staging -------------------------------------------------------------------------------

def stage_copy(r, src, out):
    """`copy` repos: the export (its `subdir`, if set) under OUT/<dest>, without docs, tests, the
    repo's own LICENSE (it goes into the copyright file) and packaging/."""
    base = os.path.join(src, r["subdir"]) if r.get("subdir") else src
    if not os.path.isdir(base):
        raise runner.BuildError("%s: subdir %s is not in the export" % (r["name"], r.get("subdir")))
    dest = os.path.join(out, r["dest"])
    runner.remove_tree(out)
    os.makedirs(dest)
    for d, dirs, files in os.walk(base):
        dirs[:] = sorted(x for x in dirs if x not in COPY_SKIP_DIRS)
        rel = os.path.relpath(d, base)
        tgt = dest if rel == "." else os.path.join(dest, rel)
        os.makedirs(tgt, exist_ok=True)
        for n in sorted(files):
            if n in COPY_SKIP_FILES and rel == "." or n.endswith((".md", ".pyc")):
                continue
            p = os.path.join(d, n)
            if os.path.islink(p):
                os.symlink(os.readlink(p), os.path.join(tgt, n))
            else:
                shutil.copy2(p, os.path.join(tgt, n))
    return out


def normalize(tree, when):
    """Fixed modes (folders 0755; files 0755 when any execute bit is set, else 0644; links kept),
    fixed times; anything else (devices, pipes, sockets) is refused."""
    for d, dirs, files in os.walk(tree):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                continue
            if stat.S_ISDIR(st.st_mode):
                os.chmod(p, 0o755)
            elif stat.S_ISREG(st.st_mode):
                os.chmod(p, 0o755 if st.st_mode & 0o111 else 0o644)
            else:
                raise runner.BuildError("%s: not a file, folder or link" % os.path.relpath(p, tree))
    for d, dirs, files in os.walk(tree):
        for n in dirs + files:
            os.utime(os.path.join(d, n), (when, when), follow_symlinks=False)
    os.chmod(tree, 0o755)
    os.utime(tree, (when, when))


def code_roots(tree):
    """The package's own Python folders (Q10), as absolute paths of the installed system."""
    out = []
    nfua = os.path.join(tree, "usr", "lib", "nfua")
    if os.path.isdir(nfua):
        out += ["/usr/lib/nfua/" + n for n in sorted(os.listdir(nfua)) if os.path.isdir(os.path.join(nfua, n))]
    if os.path.isdir(os.path.join(tree, CODE_ROOTS[1])):
        out.append("/" + CODE_ROOTS[1])
    return [r for r in out if any(f.endswith(".py") for f in rel_files(os.path.join(tree, r.lstrip("/"))))]


EXEC_SCRIPTS = ("preinst", "postinst", "prerm", "postrm")


def scripts(frags, roots, sys_units=False, user_units=False):
    """{script: text}: the repo's fragments wrapped (#!/bin/sh, set -e) with the Q10 byte-code
    steps first (postinst compiles the package's own folders on configure; prerm removes their
    __pycache__ before the files go or are replaced), plus systemd daemon-reload when shipping
    system/user units, and verbatim `triggers` (deb-triggers(5), never #!/bin/sh)."""
    out = {}
    q = " ".join("'%s'" % r for r in roots)
    for name in EXEC_SCRIPTS:
        body = []
        if roots and name == "postinst":
            body += ["# byte code for the package's own Python folders (users cannot write there: Q10)",
                     'if [ "$1" = configure ] && [ -x /usr/bin/python3 ]; then',
                     "    for d in %s; do" % q,
                     '        [ -d "${DPKG_ROOT:-}$d" ] && (cd / && /usr/bin/python3 -I -m compileall -q "${DPKG_ROOT:-}$d") >/dev/null 2>&1 || true',
                     "    done",
                     "fi"]
        if roots and name == "prerm":
            body += ["# the byte code postinst made (dpkg does not own it: Q10)",
                     "for d in %s; do" % q,
                     '    [ -d "${DPKG_ROOT:-}$d" ] && find "${DPKG_ROOT:-}$d" -depth -type d -name __pycache__ -exec rm -rf -- {} + || true',
                     "done"]
        if name in frags:
            body += ["# ---- the package's own %s part (packaging/) ----" % name, frags[name].rstrip("\n")]
        if sys_units and name == "postinst":
            body += ["# reload systemd manager configuration for shipped system units (never requires DISPLAY)",
                     'if [ "$1" = configure ]; then',
                     '    [ -z "${DPKG_ROOT:-}" ] && [ -d /run/systemd/system ] && systemctl --system daemon-reload >/dev/null 2>&1 || true',
                     "fi"]
        if user_units and name == "postinst":
            body += ["# reload active user systemd managers for shipped user units (never requires DISPLAY)",
                     'if [ "$1" = configure ] && [ -z "${DPKG_ROOT:-}" ] && [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then',
                     "    for u in /run/user/[0-9]*; do",
                     '        [ -S "$u/systemd/private" ] || continue',
                     '        systemctl --machine="${u##*/}@.host" --user daemon-reload >/dev/null 2>&1 || true',
                     "    done",
                     "fi"]
        if body:
            out[name] = "#!/bin/sh\nset -e\n" + "\n".join(body) + "\n"
    if "triggers" in frags:
        out["triggers"] = frags["triggers"].rstrip("\n") + "\n"
    return out


def control_text(cfg, version, size, depends):
    lines = ["Package: " + cfg["name"], "Version: " + version, "Architecture: " + cfg["architecture"],
             "Maintainer: " + MAINTAINER, "Installed-Size: %d" % size]
    for key, field in (("depends", "Depends"), ("recommends", "Recommends"), ("suggests", "Suggests"),
                       ("enhances", "Enhances"), ("conflicts", "Conflicts"), ("breaks", "Breaks"),
                       ("replaces", "Replaces"), ("provides", "Provides")):
        val = depends if key == "depends" else cfg[key]
        if val:
            lines.append("%s: %s" % (field, ", ".join(val)))
    lines += ["Section: " + cfg["section"], "Priority: optional",
              "Description: " + cfg["summary"], cfg["description"]]
    return "\n".join(lines) + "\n"


def assemble(r, cfg, frags, staged, copyright_file, out_dir, when, commit_when):
    """Package tree from the STAGED data + metadata -> OUT_DIR/<pkg>_<version>_<arch>.deb."""
    name = cfg["name"]
    try:
        base = pkgtoml.base_version(paths.sub("src", r["name"]), name, cfg["version"], cfg.get("main"))
    except pkgtoml.PackageTomlError as e:
        raise runner.BuildError(str(e))
    version = full_version(base, commit_when, r["commit"])
    doc = os.path.join(staged, "usr", "share", "doc", name)
    os.makedirs(doc, exist_ok=True)
    for n in ("copyright", "changelog.gz"):
        if os.path.lexists(os.path.join(doc, n)):
            raise runner.BuildError("%s: the staged tree has its own %s (the pipeline writes it)" % (name, n))
    with open(os.path.join(doc, "copyright"), "w", encoding="utf-8") as f:
        f.write(copyright_file)
    with open(os.path.join(doc, "changelog.gz"), "wb") as f:
        f.write(changelog_gz(name, version, r["name"], r["commit"], commit_when))
    normalize(staged, when)
    ctl = os.path.join(staged, "DEBIAN")
    if os.path.lexists(ctl):
        raise runner.BuildError("%s: the staged tree has a DEBIAN folder" % name)
    os.makedirs(ctl)
    sums, size, conf = [], 0, []
    rels = rel_files(staged)
    for rel in rels:
        if rel.startswith("DEBIAN/"):
            continue
        p = os.path.join(staged, rel)
        size += 1
        if os.path.islink(p):
            continue
        with open(p, "rb") as f:
            data = f.read()
        sums.append("%s  %s" % (hashlib.md5(data).hexdigest(), rel))
        size += (len(data) + 1023) // 1024
        if rel.startswith("etc/"):
            conf.append("/" + rel)
    depends = list(cfg["depends"])
    roots = code_roots(staged)
    if roots and not any(re.split(r"[\s(|]", d)[0] == "python3" for d in depends):
        depends.insert(0, "python3")
    files = {"md5sums": "".join(s + "\n" for s in sums), "control": control_text(cfg, version, size, depends)}
    if conf:
        files["conffiles"] = "".join(c + "\n" for c in conf)
    sys_units = any(rel.startswith("usr/lib/systemd/system/") for rel in rels)
    user_units = any(rel.startswith("usr/lib/systemd/user/") for rel in rels)
    files.update(scripts(frags, roots, sys_units=sys_units, user_units=user_units))
    for n, text in files.items():
        with open(os.path.join(ctl, n), "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(os.path.join(ctl, n), 0o755 if n in EXEC_SCRIPTS else 0o644)
        os.utime(os.path.join(ctl, n), (when, when))
    os.utime(ctl, (when, when))
    out = os.path.join(out_dir, "%s_%s_%s.deb" % (name, version, cfg["architecture"]))
    env = dict(runner.clean_env(), SOURCE_DATE_EPOCH=str(when), LC_ALL="C")
    p = subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", staged, out], capture_output=True,
                       text=True, env=env)
    if p.returncode != 0:
        raise runner.BuildError("dpkg-deb failed for %s: %s" % (name, (p.stderr or p.stdout).strip()))
    return out


def elf_files(tree):
    """Relative paths of the ELF files (no links) of a staged tree."""
    out = []
    for rel in rel_files(tree):
        p = os.path.join(tree, rel)
        if os.path.islink(p) or not os.path.isfile(p):
            continue
        with open(p, "rb") as f:
            if f.read(4) == b"\x7fELF":
                out.append(rel)
    return out


STRIP_SH = r"""set -e
for f in "$@"; do
    case "$f" in
        *.so|*.so.*) strip --remove-section=.comment --remove-section=.note --strip-unneeded "/pkg/$f" ;;
        *) strip --remove-section=.comment --remove-section=.note "/pkg/$f" ;;
    esac
done
"""


def strip(tree, staged, rels, log, extra_binds=()):
    """Strip the staged ELF files with the builder tree's binutils (what dh_strip does: no symbol
    tables or .comment / .note sections in a package; lintian's unstripped-binary-or-object)."""
    cmd = runner.chroot_cmd(tree, ["sh", "-c", STRIP_SH, "strip"] + list(rels),
                            binds=list(extra_binds) + [(staged, "/pkg", "rw")])
    rc = runner.run(cmd, log, env=runner.clean_env(), check=False)
    if rc != 0:
        raise runner.BuildError("%s: strip failed (exit %d), log: %s" % (os.path.basename(staged), rc, log))


def hotkeys(cfgs):
    """The K3 table: every package's [[hotkey]] rows, in package order."""
    out = []
    for cfg in cfgs:
        out += cfg["hotkeys"]
    return out


def build_all(v, repos, out_dir, brand_check=None, stage_hook=None, tree=None, extra_binds=()):
    """Stage + package every repo of REPOS (already exported to build/src) into OUT_DIR.
    STAGE_HOOK(r, cfg, staged) runs after staging. TREE = the builder tree (made when an install
    repo needs it); EXTRA_BINDS go to every staging run (the tests' stand-in tree). Returns
    [(repo entry, K2 dict, .deb path)]."""
    metas = []
    for r in repos:
        src = paths.sub("src", r["name"])
        cfg, frags = metadata(r, src, brand_check)
        metas.append((r, src, cfg, frags))
    names = [m[2]["name"] for m in metas]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise runner.BuildError("two repos build the same package: %s" % ", ".join(dup))
    # the library first (install-mode repos import it), the session last (it gets every hotkey)
    metas.sort(key=lambda m: (0 if m[0]["name"] == "nfua-common" else 2 if m[0].get("session") else 1))
    table = hotkeys([m[2] for m in metas])
    when = int(os.environ.get("SOURCE_DATE_EPOCH") or 0) or None
    library = None
    built = []
    for r, src, cfg, frags in metas:
        staged = paths.sub("stage", cfg["name"])
        log = runner.log_path("stage-" + cfg["name"])
        if os.path.exists(log):
            os.unlink(log)
        runner.say("packages: staging %s (%s, %s)" % (cfg["name"], r["stage"], r["commit"][:7]))
        if r["stage"] == "copy":
            stage_copy(r, src, staged)
        else:
            if tree is None:
                tree = builder.ensure(v)
            extra, binds, env_extra = [], list(extra_binds), {}
            if r["name"] == "nfua-scroll":
                dl_dir = os.path.join(sources.repo_dir("nfua-scroll"), "driver", "dl")
                if os.path.isdir(dl_dir):
                    binds.append((dl_dir, "/dl", "ro"))
                    env_extra["NFUA_SCROLL_DL"] = "/dl"
            if r.get("session"):
                hk = paths.sub("stage", "hotkeys.json")
                with open(hk, "w", encoding="utf-8") as f:
                    json.dump(table, f, indent=1)
                extra = ["--hotkeys", "/hotkeys.json"]
                binds.append((hk, "/hotkeys.json", "ro"))
            try:
                builder.stage(tree, src, staged, log, library=library, extra=extra, extra_binds=binds,
                              env_extra=env_extra, installer=r.get("installer", "install.py"))
            except builder.StageError as e:
                if r.get("session") and e.rc == 2:
                    raise runner.BuildError("%s: the hotkey table was refused (exit 2: a key two packages "
                                            "use): %s" % (cfg["name"], _tail(log)))
                raise
        if r["name"] == "nfua-common":
            lib = os.path.join(staged, CODE_ROOTS[1])
            library = lib if os.path.isdir(lib) else None
        elf = elf_files(staged)
        if elf:
            if tree is None:
                tree = builder.ensure(v)
            strip(tree, staged, elf, log, extra_binds)
        if stage_hook:
            stage_hook(r, cfg, staged)
        cw = commit_time(r)
        deb = assemble(r, cfg, frags, staged, copyright_text(r, src), out_dir, when or cw, cw)
        built.append((r, cfg, deb))
        runner.say("packages: %s" % os.path.basename(deb))
    check_file_overlaps([deb for _r, _c, deb in built])
    return built


def _rel_targets(field_val):
    out = set()
    for item in (field_val or "").split(","):
        s = item.strip()
        if not s:
            continue
        out.add(s.split("(", 1)[0].strip().split()[0].split(":", 1)[0])
    return out


def check_file_overlaps(deb_paths, prev_manifest=None):
    """Verify no two .deb archives in DEB_PATHS stage the same file or link path; when
    PREV_MANIFEST ({rel_path: old_pkg}) is supplied, any path moved across packages must declare
    both Breaks and Replaces on the previous owner."""
    from . import debs
    owners = {}
    pkg_rels = {}
    for deb in sorted(deb_paths):
        r = subprocess.run(["dpkg-deb", "-f", deb, "Package", "Breaks", "Replaces"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise runner.BuildError("dpkg-deb -f failed for %s: %s" % (deb, r.stderr.strip()))
        meta = debs.control(r.stdout)
        pkg = meta.get("Package", os.path.basename(deb))
        pkg_rels[pkg] = (_rel_targets(meta.get("Breaks")), _rel_targets(meta.get("Replaces")))
        for m, _data in debs.data_members(deb):
            if m.isdir():
                continue
            rel = m.name[2:] if m.name.startswith("./") else m.name.lstrip("/")
            if not rel:
                continue
            if rel in owners:
                raise runner.BuildError(
                    "file overlap across packages: /%s shipped by both %s and %s"
                    % (rel, owners[rel], pkg)
                )
            owners[rel] = pkg
    if prev_manifest:
        for rel, new_pkg in sorted(owners.items()):
            norm_rel = rel.lstrip("/")
            old_pkg = prev_manifest.get(norm_rel)
            if old_pkg and old_pkg != new_pkg:
                breaks, replaces = pkg_rels.get(new_pkg, (set(), set()))
                if old_pkg not in breaks or old_pkg not in replaces:
                    raise runner.BuildError(
                        "file /%s moved from %s to %s without Breaks+Replaces on %s"
                        % (norm_rel, old_pkg, new_pkg, old_pkg)
                    )
    return owners


def _tail(log, n=5):
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            lines = [x for x in f.read().splitlines() if x.strip() and not x.startswith("$ ")]
    except OSError:
        return ""
    return " / ".join(lines[-n:])


def stage_repos():
    """The repos of config/repos.toml that become packages (all of them since wave 0c)."""
    return [r for r in sources.repos()]


def known_names():
    """Every package name the pipeline builds: debs/ folders + the repos' package names."""
    from . import debs
    out = set(debs.names())
    for r in sources.repos():
        if r.get("package"):
            out.add(r["package"])
    return out


__all__ = ["build_all", "check_file_overlaps", "metadata", "full_version", "assemble", "scripts", "own", "config"]
