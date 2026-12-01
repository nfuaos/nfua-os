#!/usr/bin/python3
"""The doctor on the distro layout (M3 wave 0b): the library's layout check is REPORT ONLY (a checkout
on this development PC, python3-nfua-common in dist-packages on the distro, both side by side, helpers in
/usr/libexec/nfua or /usr/local/libexec/nfua-<app>); the helper-copy check under the distro layout and
with this PC's new helper path; the root LICENSE check per repo (gate A, Q2; distro = false left out);
the root-call check without the test harness. Stand-in answers only: nothing real is asked except one
probe of the real library (read only)."""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault("NFUA_SHELL_NO_CACHE_MOVE", "1")
import licences  # noqa: E402
import nfua_shell as S  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, str(detail)[:600]))


CHECKOUT = {"root": "/src/apps/nfua-common", "version": "0.2.42", "installed": False, "apps_dir": "/src/apps",
            "layout": "local", "helper_dir": "/usr/libexec/nfua", "local_root": "/usr/local/libexec"}
DISTRO = {"root": "/usr/lib/python3/dist-packages", "version": "0.2.42", "installed": True, "apps_dir": "/usr/lib/nfua",
          "layout": "distro", "helper_dir": "/usr/libexec/nfua", "local_root": "/usr/local/libexec"}
OLD = {"root": "/src/apps/nfua-common", "version": "0.2.41", "installed": False, "apps_dir": "/src/apps"}


def lister(distro=(), local=()):
    def ls(d):
        if d == S.DISTRO_HELPER_DIR:
            if distro is None:
                raise FileNotFoundError(d)
            return list(distro)
        if d == S.LOCAL_HELPER_ROOT:
            return list(local)
        raise FileNotFoundError(d)
    return ls


# ---- the layout check: report only, never a problem
name, bad, detail, note, lay = S.library_layout_check([], {"apps": CHECKOUT, "plain": None, "folder": "/src/apps/nfua-common"},
                                                      lister(None, ["nfua-accounts", "nfua-devmgr", "other"]))
check("development PC: no problem, layout local, this PC's helper place named",
      not bad and lay == "local" and "checkout" in detail and "/usr/local/libexec/nfua-<app>/<name>" in detail
      and "no installed library" in detail and "2 folders /usr/local/libexec/nfua-*" in detail and not note, (detail, note))
name, bad, detail, note, lay = S.library_layout_check([], {"apps": DISTRO, "plain": DISTRO, "folder": ""},
                                                      lister(["nfua-devmgr-helper", "nfua-firewall-helper"], []))
check("distro: no problem, layout distro, /usr/libexec/nfua named", not bad and lay == "distro"
      and "installed package" in detail and "/usr/libexec/nfua/<name>" in detail and "2 in /usr/libexec/nfua" in detail
      and not note, (detail, note))
name, bad, detail, note, lay = S.library_layout_check([], {"apps": CHECKOUT, "plain": DISTRO, "folder": "/src/apps/nfua-common"},
                                                      lister(["nfua-devmgr-helper"], ["nfua-devmgr"]))
check("both on one PC (checkout + dist-packages, packaged helpers): REPORTED in the note, not a problem",
      not bad and lay == "local" and "installed library" in note and "packaged helpers in /usr/libexec/nfua" in note, (detail, note))
name, bad, detail, note, lay = S.library_layout_check([], {"apps": DISTRO, "plain": DISTRO, "folder": ""},
                                                      lister([], ["nfua-devmgr"]))
check("distro with old /usr/local helper folders: said in the note", not bad and "old helper folders" in note, note)
name, bad, detail, note, lay = S.library_layout_check([], {"apps": OLD, "plain": None, "folder": "/src/apps/nfua-common"},
                                                      lister(None, []))
check("a library without paths.helper_layout (0.2.41): no problem, the reason said", not bad and lay == "local"
      and "0.2.42+" in detail, detail)
name, bad, detail, note, lay = S.library_layout_check([], {"apps": {"error": "ImportError: x"}, "plain": None, "folder": "/x"},
                                                      lister(None, []))
check("a library that does not answer: still no problem (the import check reports it)", not bad and "could not be asked" in detail, detail)

# ---- the probe on the real library (read only)
apps = S.load_apps()
st = S.library_layout(apps)
a = st.get("apps") or {}
check("the real probe answers: version and layout of the library the apps import",
      bool(a.get("version") or a.get("error")), st)
check("the real probe: this checkout's library is no installed package", a.get("installed") in (False, None), a)

# ---- helper copies
H_NEW = "/usr/local/libexec/nfua-accounts/nfua-accounts-helper"
name, bad, ok = S.helper_copies_check(exists=lambda p: False, layout="distro")
check("distro layout: packaged helpers are not compared (dpkg owns them)", not bad and "packaged helpers" in ok, ok)
seen = []
name, bad, ok = S.helper_copies_check(status_of=lambda a: (seen.append(a), '{"helper_current": false, "helper_files": {}}')[1],
                                      exists=lambda p: p == H_NEW)
check("this PC's helper under its new name is found (the old marker never was)", seen == ["accounts"] and len(bad) == 1
      and H_NEW in bad[0], (seen, bad))

# ---- LICENSE per repo
tmp = tempfile.mkdtemp(prefix="nfua-doctor-lic-")
try:
    def repo(name, lic=None):
        p = os.path.join(tmp, name)
        os.makedirs(p)
        if lic:
            open(os.path.join(p, "LICENSE"), "w").write(lic)
        return p
    fake = [{"id": "a", "dir": "nfua-a", "path": repo("nfua-a", licences.UNLICENSE_TEXT)},
            {"id": "b", "dir": "nfua-b", "path": repo("nfua-b")},
            {"id": "b2", "dir": "nfua-b", "path": os.path.join(tmp, "nfua-b")},
            {"id": "c", "dir": "nfua-c", "path": repo("nfua-c", "Permission is hereby granted, free of charge, to any person\n")},
            {"id": "p", "dir": "nfua-p", "path": repo("nfua-p"), "distro": False},
            {"id": "gone", "dir": "nfua-gone", "path": os.path.join(tmp, "nfua-gone")}]
    name, bad, detail, known, note = S.licence_files_check(fake)
    check("LICENSE: a missing one and a non-Unlicense one are listed, once per repo",
          bad == ["no root LICENSE in 1 repo: nfua-b", "root LICENSE is not the Unlicense: nfua-c (MIT in LICENSE)"], bad)
    check("LICENSE: KNOWN while the sweep runs (gate A is the hard stop), counts said", "1 of 3" in known, known)
    check("LICENSE: distro = false repos named in the note, not counted", "nfua-p" in note and "nfua-p" not in " ".join(bad), note)
    name, bad, detail, known, note = S.licence_files_check(fake[:1])
    check("LICENSE: all present = OK, not known", not bad and not known and "1 repos" in detail, (bad, known, detail))
    check("the LICENSE check is dev-only (a packaged system has no repos)", S.LICENCE_CHECK in S.DEV_ONLY_CHECKS)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ---- the test harness missing (package nfua-shell without nfua-shell-dev)
keep = S.SUDO_SHIM, S.HERE
empty = tempfile.mkdtemp(prefix="nfua-noharness-")
try:
    S.SUDO_SHIM = os.path.join(empty, "tools", "test-sudo")
    S.HERE = empty
    why = S.test_harness()
    check("no harness: the reason names nfua-shell-dev", "nfua-shell-dev" in why and "test-sudo" in why, why)
    import contextlib
    import io
    import types
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = S.cmd_test([], types.SimpleNamespace(profile=None, names=[]))
    check("no harness: --test refuses with exit 2", rc == 2 and "nfua-shell-dev" in err.getvalue(), (rc, err.getvalue()))
finally:
    S.SUDO_SHIM, S.HERE = keep
    shutil.rmtree(empty, ignore_errors=True)
check("this repo has the harness", S.test_harness() == "", S.test_harness())

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
