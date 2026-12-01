"""The staged-install test of an app's own suite (0.2.42, plan 3.1 step 8; standard library only).

    from nfua_common.testing import stage
    from nfua_common.testing.check import Checks
    t = Checks("system stage")
    run = stage.run(os.path.join(HERE, "install.py"))      # python3 -I -B install.py --system --destdir DIR
    stage.check(t, run, arch="all", must=["/usr/bin/nfua-calc", "/usr/share/applications/nfua-calc.desktop"],
                autostart=["nfua-calc-daemon"])
    run.cleanup()
    raise SystemExit(t.finish())

`run()` stages into a fresh folder with a fresh, empty HOME (the XDG_*_HOME folders inside it), an
environment built from nothing (PATH, LANG, NFUA_COMMON, the harness markers) and `python3 -I -B`,
exactly as the ISO pipeline runs it. It records the state of the real places before and after:
the real /usr and /etc path of every staged file (and their parent folders), and the install
folders of the account's real home (~/.local/bin, ~/.local/share/applications, ~/.config/autostart,
~/.config/systemd/user, ~/.local/share/icons/hicolor; the names in ~/.config/nfua and
~/.local/share/nfua, where running apps keep writing).

`check()` adds the checks: exit 0; nothing written into the fresh HOME; the real places unchanged;
`nfua_common.packaging.stage_report` has no problem (layout, autostart keys and folder, wrappers,
Exec lines, D-Bus / polkit files, ELF vs arch, no tests / *.md / byte code / scratch); the MUST
paths are staged; each AUTOSTART name is /etc/xdg/xdg-nfua/autostart/<name>.desktop.
Bash suites: `python3 -m nfua_common.testing.stage <install.py> [--arch all|amd64] [--must PATH]...
[--autostart NAME]...` prints PASS / FAIL lines and the result line.
"""
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time

REAL_HOME_PLACES = (".local/bin", ".local/share/applications", ".config/autostart", ".config/systemd/user",
                    ".local/share/icons/hicolor")
# the running apps write inside their own folders here all the time: only new or removed names count
REAL_HOME_NAMES = (".config/nfua", ".local/share/nfua")
SYSTEM_PLACES = ("/usr/lib/nfua", "/usr/libexec/nfua", "/etc/xdg/xdg-nfua", "/etc/xdg/nfua", "/usr/share/nfua")
PASS_ENV = ("NFUA_COMMON", "NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "SOURCE_DATE_EPOCH")
MARK = "nfua-stage-"


def _real_home():
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def _state(path):
    try:
        st = os.lstat(path)
        return (st.st_mtime_ns, st.st_size, st.st_mode, st.st_ino)
    except OSError:
        return None


def _folder_state(path):
    """{name: state} of a folder's direct entries (None when the folder is not there)."""
    try:
        names = os.listdir(path)
    except OSError:
        return None
    return {n: _state(os.path.join(path, n)) for n in sorted(names)}


def _walk(root):
    out = []
    for d, _dirs, names in os.walk(root):
        for n in names:
            out.append(os.path.relpath(os.path.join(d, n), root))
        for x in _dirs:
            p = os.path.join(d, x)
            if os.path.islink(p):
                out.append(os.path.relpath(p, root))
    return sorted(out)


def _base_dir():
    cache = os.environ.get("XDG_CACHE_HOME")
    if cache and os.path.isdir(cache):
        d = os.path.join(cache, "nfua-stage-test")
        os.makedirs(d, exist_ok=True)
        return d
    return tempfile.gettempdir()


class StageRun:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    @property
    def staged(self):
        """The staged files as absolute installed paths ("/usr/bin/nfua-x", ...)."""
        return ["/" + r for r in self.files]

    def report(self, arch=None):
        from nfua_common import packaging
        return packaging.stage_report(self.dest, arch)

    def cleanup(self):
        """Remove this run's own folder (only a folder this module made)."""
        real = os.path.realpath(self.base)
        if os.path.basename(real).startswith(MARK) and os.path.isdir(real):
            shutil.rmtree(real, ignore_errors=True)


def _real_snapshot(paths):
    home = _real_home()
    snap = {"home": {p: _folder_state(os.path.join(home, p)) for p in REAL_HOME_PLACES}}
    for p in REAL_HOME_NAMES:
        st = _folder_state(os.path.join(home, p))
        snap["home"][p] = None if st is None else sorted(st)
    sysp = set(SYSTEM_PLACES)
    for p in paths:
        sysp.add(p)
        sysp.add(os.path.dirname(p))
    snap["system"] = {p: _state(p) for p in sorted(sysp)}
    return snap


def run(install_py, args=(), env=None, base=None, timeout=600, python="/usr/bin/python3", predicted=()):
    """Stage INSTALL_PY into a fresh DESTDIR (see the module text). PREDICTED: installed paths to
    watch on the real system besides the default places (the staged ones are watched too, after
    the run, against their state before it)."""
    install_py = os.path.realpath(install_py)
    top = tempfile.mkdtemp(prefix=MARK, dir=base or _base_dir())
    dest, home = os.path.join(top, "destdir"), os.path.join(top, "home")
    os.makedirs(home)
    e = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": home,
         "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
         "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
         "XDG_RUNTIME_DIR": os.path.join(top, "runtime")}
    for k in PASS_ENV:
        if os.environ.get(k):
            e[k] = os.environ[k]
    e.update(env or {})
    # the real places this kind of package stages to, plus the caller's own list
    before = _real_snapshot(list(predicted))
    started = time.time_ns()
    try:
        r = subprocess.run([python, "-I", "-B", install_py, "--system", "--destdir", dest] + list(args),
                           capture_output=True, text=True, env=e, timeout=timeout, cwd=top,
                           stdin=subprocess.DEVNULL)
        rc, out, err = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as x:
        rc, out, err = -9, x.stdout or "", "timed out after %ss" % timeout
    files = _walk(dest) if os.path.isdir(dest) else []
    staged_abs = ["/" + f for f in files]
    after = _real_snapshot(list(predicted))
    changed = [p for p, s in after["system"].items() if before["system"].get(p) != s]
    changed += ["~/" + p for p, s in after["home"].items() if before["home"].get(p) != s]
    # each staged path on the real system (and its folder): not created or changed during the run
    for p in staged_abs:
        for q in (p, os.path.dirname(p)):
            s = _state(q)
            if s is not None and s[0] >= started and q not in changed:
                changed.append(q)
    return StageRun(rc=rc, out=out, err=err, dest=dest, home=home, base=top, files=files,
                    home_files=_walk(home), real_changed=sorted(changed), install_py=install_py)


def check(t, run, arch=None, must=(), autostart=(), allow_warnings=True):
    """Add the standard checks of a staged install to T (a testing.check.Checks)."""
    t.eq(run.rc, 0, "install.py --system --destdir DIR exits 0", (run.err or run.out)[-600:])
    t.eq(run.home_files, [], "nothing written into the (fresh) HOME")
    t.eq(run.real_changed, [], "the real /usr, /etc and the real home's install folders are unchanged")
    t.ok(bool(run.files), "something was staged", run.err[-300:])
    rep = run.report(arch)
    t.eq(rep["problems"], [], "the staged tree passes the layout lint (nfua_common.packaging.stage_report)")
    if not allow_warnings:
        t.eq(rep["warnings"], [], "no lint warnings")
    staged = set(run.staged)
    for p in must:
        t.ok(p in staged, "staged: %s" % p, sorted(staged)[:40])
    for name in autostart:
        p = "/etc/xdg/xdg-nfua/autostart/%s.desktop" % name
        t.ok(p in staged, "autostart entry in the NFUA session folder: %s" % p)
    return rep


def main(argv):
    from nfua_common.testing.check import Checks
    if not argv or argv[0].startswith("-"):
        print("usage: python3 -m nfua_common.testing.stage INSTALL_PY [--arch all|amd64] [--must PATH]... "
              "[--autostart NAME]... [--keep]", file=sys.stderr)
        return 2
    install_py, rest = argv[0], argv[1:]
    arch, must, auto, keep = None, [], [], False
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == "--keep":
            keep = True
            i += 1
            continue
        if a in ("--arch", "--must", "--autostart") and i + 1 < len(rest):
            v = rest[i + 1]
            if a == "--arch":
                arch = v
            elif a == "--must":
                must.append(v)
            else:
                auto.append(v)
            i += 2
            continue
        print("stage: unknown argument %r" % a, file=sys.stderr)
        return 2
    t = Checks("system stage %s" % os.path.basename(os.path.dirname(os.path.realpath(install_py))))
    r = run(install_py)
    check(t, r, arch=arch, must=must, autostart=auto)
    if keep:
        print("kept:", r.dest)
    else:
        r.cleanup()
    return t.finish()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
