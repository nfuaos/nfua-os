"""Test helpers: `hidden` (private Xvfb + private D-Bus + throwaway HOME; also `hidden.sh` for
bash suites), `offscreen` (Qt without any screen), `check` (PASS / FAIL counting with one
result line). Importing this package imports nothing but `os` and `sys`.

`qt_exit(t)` (0.1.26): the last line of a Qt test file, in place of `sys.exit(t.finish())`.

`sudo_shim()` (0.1.27): every harness puts a "no root for tests" sudo first on PATH (the shell
tools' allow-list shim, else the library's own refuse-all fallback) and sets NFUA_TEST_NO_ROOT.

`no_core_dumps()` (0.1.29): RLIMIT_CORE = 1 byte, so a test crash never reaches the journal.

`require_harness()` (0.1.23): the first line of every test file that can write anything.

    from nfua_common.testing import require_harness; require_harness()

It exits at once (code 2, nothing done) unless the file runs under a harness: nfua_noscreen /
nfua_offscreen (hidden.sh), nfua_hidden (hidden.py) or after `offscreen.setup()` in the same
process. They set `NFUA_HARNESS`. A test file that never needs it (a helper started with a clean
environment that writes only where its caller says) carries the line
    # nfua-harness: exempt (<why>)
instead, so the shell doctor's check can tell the two apart (EXEMPT_MARKS also holds the old
spelling while apps move).
"""
import os
import sys
from nfua_common import legacy

HARNESS = "NFUA_HARNESS"
EXEMPT_MARK = "# nfua-harness: exempt"
EXEMPT_MARKS = (EXEMPT_MARK,) + tuple("# %s: exempt" % o for o in legacy.old("name", "nfua-harness"))


def harness_problems(env=None):
    """What says this process is NOT inside a test harness ([] = inside one)."""
    e = os.environ if env is None else env
    out = []
    if not legacy.getenv(HARNESS, None, e):
        out.append("no harness mark ($%s)" % HARNESS)
    if e.get("DISPLAY", "") in (":0", ":0.0", ":"):
        out.append("DISPLAY is the real screen %s" % e.get("DISPLAY"))
    bus = e.get("DBUS_SESSION_BUS_ADDRESS", "")
    if not bus:
        out.append("no DBUS_SESSION_BUS_ADDRESS (libraries would fall back to the real bus)")
    elif "/run/user/" in bus:
        out.append("the real session bus (%s)" % bus)
    return out


def require_harness(what=None):
    """Exit at once (code 2) unless this runs inside a test harness. Call it before anything
    else in a test file (an offscreen test: right after offscreen.setup())."""
    bad = harness_problems()
    if bad:
        name = what or os.path.basename(sys.argv[0] or "this test")
        sys.stderr.write("%s: refusing to run outside the test harness: %s.\n"
                         "  Run it through the suite (tests/all.sh, nfua-shell --test) or nfua_noscreen /\n"
                         "  nfua_offscreen / nfua_hidden (nfua_common/testing/hidden.sh).\n" % (name, "; ".join(bad)))
        sys.exit(2)


def qt_exit(result=0, app=None, threads=(), close=False):
    """End a Qt test file cleanly (0.1.26): `result` is a `check.Checks` (its finish() prints
    the result line and gives the code) or an exit code. Workers ended, every top-level window
    HIDDEN (no closeEvent: an app window with unsaved changes would otherwise open its "Save
    changes?" prompt and hang the test, found by Paint, 0.1.30; `close=True` closes them as
    before, for a test that wants the app's own close path) and deleted while the
    QApplication stands, app.quit(), the cleanups registered with
    nfua_common.qt.leave.at_exit (offscreen.setup's throwaway folders among them), stdout /
    stderr flushed, then os._exit(code): PyQt's own teardown never runs, which is what
    segfaulted test processes at exit (coredumpctl, 2026-11-16). Never returns.

        sys.exit(t.finish())   ->   qt_exit(t)
    """
    code = result.finish() if hasattr(result, "finish") else result
    from nfua_common.qt import leave
    leave.shutdown(code, app=app, threads=threads, close=close)


# ---------------------------------------------------------------------------- no root in tests
# 0.1.27: a test removed real root files with passwordless sudo (devmgr's install test ran
# `install.py --undo` before switching to its fake root, 2026-11-16 15:58). Every harness of the
# library (hidden.py, hidden.sh's nfua_noscreen / nfua_offscreen, offscreen.setup) puts a sudo
# stand-in FIRST on PATH: the shell tools' allow-list shim, which `nfua-shell --test` names in
# $NFUA_TEST_SUDO_SHIM, else <apps>/nfua-shell/tools/test-sudo, else the library's own
# testing/nosudo (refuses everything). A program that runs /usr/bin/sudo by full path must check
# NFUA_TEST_NO_ROOT itself.
ROOT_VARS = ("NFUA_TEST_NO_ROOT", "NFUA_TEST_ROOT", "NFUA_TEST_ROOT_LOG", "NFUA_TEST_SUDO_SHIM")
FALLBACK_SHIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nosudo")


def _shim_ok(folder):
    p = os.path.join(folder or "", "sudo")
    return bool(folder) and os.path.isfile(p) and os.access(p, os.X_OK)


def default_shim():
    shell = legacy.project_folder("nfua-shell") or os.path.join(legacy.apps_dir(), "nfua-shell")
    return os.path.join(shell, "tools", "test-sudo")


def sudo_shim(src=None):
    """(folder, variables) for a test environment built from `src` (default os.environ):
    - $NFUA_TEST_SUDO_SHIM names a folder with an executable `sudo` (nfua-shell --test): that
      folder, and the four NFUA_TEST_* variables passed through unchanged (NFUA_TEST_NO_ROOT
      defaults to 1);
    - else (a suite run by hand): the shell tools' shim if installed, else the library's
      fallback; NFUA_TEST_NO_ROOT=1, NFUA_TEST_ROOT empty (no root at all), NFUA_TEST_ROOT_LOG
      passed through when set."""
    s = os.environ if src is None else src
    given = legacy.getenv("NFUA_TEST_SUDO_SHIM", "", s)
    if _shim_ok(given):
        out = {k: legacy.getenv(k, None, s) for k in ROOT_VARS if legacy.hasenv(k, s)}
        out.setdefault("NFUA_TEST_NO_ROOT", "1")
        return given, out
    folder = default_shim()
    if not _shim_ok(folder):
        folder = FALLBACK_SHIM
    out = {"NFUA_TEST_NO_ROOT": "1", "NFUA_TEST_ROOT": "", "NFUA_TEST_SUDO_SHIM": folder}
    if legacy.getenv("NFUA_TEST_ROOT_LOG", None, s):
        out["NFUA_TEST_ROOT_LOG"] = legacy.getenv("NFUA_TEST_ROOT_LOG", None, s)
    return folder, out


def real_sudo(folder):
    """True when <folder>/sudo is the system's sudo (the same file as /usr/bin/sudo, or a
    set-user-ID root program): what the shim must come before."""
    p = os.path.join(folder or "", "sudo")
    try:
        st = os.stat(p)
    except OSError:
        return False
    try:
        if os.path.samefile(p, "/usr/bin/sudo"):
            return True
    except OSError:
        pass
    import stat as _stat
    return bool(st.st_mode & _stat.S_ISUID) and st.st_uid == 0


def apply_sudo_shim(env, src=None):
    """Put the sudo shim on env["PATH"] right BEFORE the first folder whose sudo is the real
    one (first of all when there is none), and set the NFUA_TEST_* variables (in place). A
    test's own sudo stand-in earlier on PATH (its $W/bin, a --path folder) keeps winning: it is
    the test's, and safe; only the real sudo is shadowed (0.1.27, found by Settings'
    region_test, whose own stand-in the shim had pushed aside)."""
    folder, values = sudo_shim(env if src is None else src)
    parts = [p for p in env.get("PATH", "/usr/bin:/bin").split(":") if p and p != folder]
    at = next((i for i, p in enumerate(parts) if real_sudo(p)), 0)
    env["PATH"] = ":".join(parts[:at] + [folder] + parts[at:])
    for k, v in values.items():                  # 0.2.0: old names too while apps move
        legacy.setenv(k, v, env)
    return env


# ---------------------------------------------------------------------------- no core dumps
# 0.1.29: test crashes stayed out of the user's journal. With core_pattern piped to
# systemd-coredump, every crash of a test process (quick starts, Qt exits, crash stand-ins:
# ~127 on 2026-11-16) became a journal entry, which the user's Event Viewer tray watcher counts
# as a critical error. RLIMIT_CORE = 0 does not stop that (systemd-coredump still logs, it only
# skips storing); a limit of exactly 1 BYTE makes the kernel skip the pipe altogether (found by
# the shell tools chat, e7c6cd9). Shell `ulimit -c 1` is 1 KB: not the same. Every harness sets
# it (hidden.py, nfua_noscreen / nfua_offscreen through prlimit, offscreen.setup, startquit), soft
# and hard, so a suite cannot raise it by accident; crashes still show as exit status / signal.


def no_core_dumps():
    """RLIMIT_CORE = 1 byte (soft and hard) for this process and all it starts. True when set."""
    import resource
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
        return True
    except (ValueError, OSError):              # a hard limit already below 1 (0): nothing more to do
        return resource.getrlimit(resource.RLIMIT_CORE)[0] <= 1
