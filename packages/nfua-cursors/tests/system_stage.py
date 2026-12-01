#!/usr/bin/env python3
"""The package stage (`install.py --system --destdir DIR`, contract K1) and that the user install of
this PC did not change with it. The Unlicense: see LICENSE.

  1. nfua_common.testing.stage: python3 -I -B install.py --system --destdir DIR with a fresh, empty HOME
     and a clean environment (as the ISO pipeline runs it): exit 0, nothing in HOME, the real /usr, /etc
     and the home's install folders unchanged, the library's layout lint clean (architecture all: no
     ELF file), both themes under /usr/share/icons.
  2. The staged themes are exactly a build of the sources: every file byte for byte and every alias
     link (relative, inside the theme, resolving) as build.py makes them into a folder of the test's own.
  3. The user install is unchanged: install() of this tree and of the commit before the package stage
     (BASELINE, a git archive of it) into two throwaway homes give the same files, links, output and
     install record (with the home folder's name taken out). Needs git; an exported tree says NOT TESTED.
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import contextlib

# GIO stays local and off the session bus (no metadata daemon writing into the throwaway homes)
os.environ["GIO_USE_VFS"] = "local"
os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
if os.environ.get("NFUA_COMMON") and os.environ["NFUA_COMMON"] not in sys.path:
    sys.path.insert(1, os.environ["NFUA_COMMON"])        # tests/all.sh exports the library folder
import build  # noqa: E402
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASELINE = "5480d8a"          # main before the package stage (2026-11-27)
t = Checks("nfua-cursors system stage")
THEMES = [th["dir"] for th in build.load_data()["themes"].values()]
WORK = tempfile.mkdtemp(prefix="nfua-cursors-stage-")


def tree(root):
    """{relative path: ("link", target) | ("file", bytes)} of everything under ROOT."""
    out = {}
    for top, dirs, files in os.walk(root):
        for n in files + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            p = os.path.join(top, n)
            rel = os.path.relpath(p, root)
            if rel.startswith(".local/share/gvfs-metadata/") or rel == ".config/nfua/cursors/install-state.json":
                continue                       # GIO's own bookkeeping; the record is compared on its own
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p))
            else:
                with open(p, "rb") as f:
                    out[rel] = ("file", f.read())
    return out


def stage_part():
    must = ["/usr/share/icons/%s/%s" % (th, n) for th in THEMES for n in ("index.theme", "cursor.theme", "LICENSE", "cursors/default")]
    run = stage.run(os.path.join(HERE, "install.py"))
    try:
        stage.check(t, run, arch="all", must=must, allow_warnings=False)
        t.ok(all(p.startswith("/usr/share/icons/NFUA-Cursors") for p in run.staged),
             "everything staged is one of the two themes under /usr/share/icons",
             [p for p in run.staged if not p.startswith("/usr/share/icons/NFUA-Cursors")][:5])
        ref = os.path.join(WORK, "build")
        r = subprocess.run([sys.executable, os.path.join(HERE, "build.py"), "--no-preview", "--writer", "python",
                            "--out", ref], capture_output=True, text=True)
        t.eq(r.returncode, 0, "a reference build of the sources", r.stderr[-300:])
        for th in THEMES:
            got = tree(os.path.join(run.dest, "usr", "share", "icons", th))
            want = tree(os.path.join(ref, th))
            t.eq(got.pop("cursor.theme", None), ("file", ("[Icon Theme]\nInherits=%s\n" % th).encode("utf-8")),
                 "%s staged cursor.theme inherits %s" % (th, th))
            t.ok(got == want and len(got) > 100, "%s staged = the build of the sources (%d entries, byte for byte, "
                 "links as made)" % (th, len(want)), sorted(set(got) ^ set(want))[:5] or
                 [k for k in got if got.get(k) != want.get(k)][:5])
            links = {k: v[1] for k, v in got.items() if v[0] == "link"}
            base = os.path.join(run.dest, "usr", "share", "icons", th)
            bad = [k for k, v in links.items() if os.path.isabs(v) or ".." in v.split("/")
                   or not os.path.isfile(os.path.join(base, os.path.dirname(k), v))]
            t.ok(links and not bad, "%s: %d alias links, every one relative and resolving inside the theme"
                 % (th, len(links)), bad[:5])
        t.ok(not os.path.exists(os.path.join(run.dest, ".nfua-build")), "no build scratch left in DESTDIR")
        mode_bad = [p for p in run.files if not os.path.islink(os.path.join(run.dest, p))
                    and os.stat(os.path.join(run.dest, p)).st_mode & 0o777 != 0o644]
        t.ok(not mode_bad, "every staged file is 644 (data only)", mode_bad[:5])
    finally:
        run.cleanup()


def load_install(folder, tag):
    spec = importlib.util.spec_from_file_location("install_" + tag, os.path.join(folder, "install.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def user_install(folder, tag, home):
    """install() of FOLDER's install.py into the throwaway HOME (its own build/ in WORK)."""
    keep = dict(os.environ)
    os.makedirs(home)
    os.environ.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                      XDG_DATA_HOME=os.path.join(home, ".local", "share"),
                      NFUA_CURSORS_BUILD=os.path.join(WORK, "build-" + tag))
    buf = io.StringIO()
    try:
        mod = load_install(folder, tag)
        with contextlib.redirect_stdout(buf):
            ok = mod.install()
    finally:
        os.environ.clear()
        os.environ.update(keep)
    text = buf.getvalue().replace(home, "<home>").replace(os.path.join(WORK, "build-" + tag), "<build>")
    text = "\n".join(l for l in text.splitlines() if not l.startswith(("building first", "wrote ", "  ")))
    rec_path = os.path.join(home, ".config", "nfua", "cursors", "install-state.json")
    with open(rec_path) as f:
        rec = f.read().replace(home, "<home>")
    return ok, tree(home), text, json.loads(rec)


def user_part():
    try:
        r = subprocess.run(["git", "-C", HERE, "rev-parse", "--verify", BASELINE + "^{commit}"], capture_output=True)
    except OSError:
        r = None
    if r is None or r.returncode != 0:
        print("NOT TESTED the user install against %s (no git history here)" % BASELINE)
        return
    old = os.path.join(WORK, "baseline")
    os.makedirs(old)
    a = subprocess.run(["git", "-C", HERE, "archive", "--format=tar", BASELINE], capture_output=True)
    t.eq(a.returncode, 0, "the baseline %s exported" % BASELINE, a.stderr[-200:])
    with tarfile.open(fileobj=io.BytesIO(a.stdout)) as tf:
        tf.extractall(old, filter="data")
    got_old = user_install(old, "old", os.path.join(WORK, "home-old"))
    got_new = user_install(HERE, "new", os.path.join(WORK, "home-new"))
    t.ok(got_old[0] in (True, None) and got_new[0] in (True, None), "both user installs succeed", (got_old[0], got_new[0]))
    t.ok(got_new[1] == got_old[1] and len(got_new[1]) > 200,
         "user install: the same files and ~/.icons links as before the package stage (%d entries)" % len(got_new[1]),
         sorted(set(got_new[1]) ^ set(got_old[1]))[:5] or [k for k in got_new[1] if got_new[1][k] != got_old[1].get(k)][:5])
    t.eq(got_new[2], got_old[2], "user install: the same output")
    t.eq(got_new[3], got_old[3], "user install: the same install record")


def packaging_part():
    rep = packaging.check_repo(HERE)
    t.eq(rep["problems"], [], "packaging/package.toml + scripts pass packaging.check_repo")
    for name in ("postinst", "prerm"):
        p = os.path.join(HERE, "packaging", name)
        t.ok(os.path.isfile(p), "packaging/%s exists" % name)
        txt = open(p, encoding="utf-8").read()
        t.ok(not txt.startswith("#!"), "packaging/%s is a K2 fragment (no shebang)" % name)
        r = subprocess.run(["sh", "-n", p], capture_output=True, text=True)
        t.eq(r.returncode, 0, "packaging/%s passes sh -n" % name, r.stderr)
    post = open(os.path.join(HERE, "packaging", "postinst"), encoding="utf-8").read()
    prerm = open(os.path.join(HERE, "packaging", "prerm"), encoding="utf-8").read()
    t.ok("update-alternatives --install /usr/share/icons/default/index.theme" in post
         and "x-cursor-theme /usr/share/icons/NFUA-Cursors/cursor.theme 120" in post
         and "x-cursor-theme /usr/share/icons/NFUA-Cursors-Dark/cursor.theme 110" in post,
         "postinst registers NFUA-Cursors (120) and NFUA-Cursors-Dark (110) above Adwaita (90)")
    t.ok("update-alternatives --remove x-cursor-theme /usr/share/icons/NFUA-Cursors/cursor.theme" in prerm
         and "update-alternatives --remove x-cursor-theme /usr/share/icons/NFUA-Cursors-Dark/cursor.theme" in prerm,
         "prerm removes both x-cursor-theme alternatives cleanly")


t.section(stage_part, "stage")
t.section(packaging_part, "packaging")
t.section(user_part, "user install unchanged")
real = os.path.realpath(WORK)
if os.path.basename(real).startswith("nfua-cursors-stage-") and os.path.dirname(real) == os.path.realpath(tempfile.gettempdir()):
    shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
