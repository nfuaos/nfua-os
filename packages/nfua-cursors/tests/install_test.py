#!/usr/bin/env python3
"""install.py in the throwaway home of nfua_hidden only (fenced): install, the ~/.icons links
(a hand-made link to our folder taken over, anything else of that name left alone, ~/.icons made
and removed again when it was missing), the cursors found by libXcursor's own search path with
our hot spots and pictures (catches a silent fallback to another theme), status, a second
install, undo, a build/ older than the sources (rebuilt first, flagged by --status), and the
guard that keeps a test run out of the real home. It installs the themes
test_build.py built ($NFUA_CURSORS_WORK/build). The Unlicense: see LICENSE.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import build  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-cursors install")
W = os.environ.get("W", "")
HOME = os.path.realpath(os.path.expanduser("~"))
WORK = os.environ.get("NFUA_CURSORS_WORK", "")
DATA = build.load_data()
DATA_SIZES = DATA["sizes"]
read_xcursor = build.read_xcursor
THEMES = [th["dir"] for th in DATA["themes"].values()]


def files_under(root):
    out = set()
    for top, dirs, files in os.walk(root):
        for f in files + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            out.add(os.path.relpath(os.path.join(top, f), root))
    return out


def lookup(theme, name, size):
    """The cursor as X programs find it (tests/xcursor_lookup.py, a fresh process each time)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("XCURSOR")}
    r = subprocess.run([sys.executable, os.path.join(HERE, "tests", "xcursor_lookup.py"), theme, name, str(size)],
                       capture_output=True, text=True, env=env)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": (r.stdout + r.stderr)[-200:]}


def inst(*args, build_dir=None):
    env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME, NFUA_CURSORS_BUILD=build_dir or os.path.join(WORK, "build"))
    r = subprocess.run([sys.executable, os.path.join(HERE, "install.py")] + list(args), capture_output=True,
                       text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def main():
    if not W or not (HOME + os.sep).startswith(os.path.realpath(W) + os.sep):
        t.ok(False, "runs in the throwaway home of the harness", HOME)
        return t.finish()
    t.ok(True, "runs in the throwaway home of the harness")
    built = os.path.join(WORK, "build")
    icons = os.path.join(HOME, ".local", "share", "icons")
    legacy = os.path.join(HOME, ".icons")
    before = files_under(HOME)
    # a link to where the theme goes, made by hand (absolute) before the install: taken over
    os.makedirs(legacy)
    os.symlink(os.path.join(icons, THEMES[0]), os.path.join(legacy, THEMES[0]))
    rc, out = inst()
    t.eq(rc, 0, "install.py installs", out.strip()[-300:])
    for theme in THEMES:
        src, dst = os.path.join(built, theme), os.path.join(icons, theme)
        same = files_under(src) == files_under(dst)
        t.ok(same, "%s: every file and alias link is installed" % theme)
        links_ok = all(os.readlink(os.path.join(dst, "cursors", n)) == os.readlink(os.path.join(src, "cursors", n))
                       for n in os.listdir(os.path.join(src, "cursors")) if os.path.islink(os.path.join(src, "cursors", n)))
        t.ok(links_ok, "%s: aliases stay relative links" % theme)
        with open(os.path.join(src, "cursors", "default"), "rb") as a, open(os.path.join(dst, "cursors", "default"), "rb") as b:
            t.ok(a.read() == b.read(), "%s: the cursor files are the built ones" % theme)
        link = os.path.join(legacy, theme)
        t.ok(os.path.islink(link) and os.readlink(link) == os.path.join("..", ".local", "share", "icons", theme),
             "%s: ~/.icons/%s is a relative link to it (libXcursor searches ~/.icons)%s"
             % (theme, theme, ", the hand-made one taken over" if theme == THEMES[0] else ""),
             os.readlink(link) if os.path.islink(link) else "no link")
    # the cursors as X programs find them: libXcursor's own search path, no XCURSOR_PATH
    for theme in THEMES:
        for name, shape, size in (("left_ptr", "default", 48), ("watch", "wait", 48), ("hand2", "pointer", 24)):
            got = lookup(theme, name, size)
            if got.get("dir"):
                got["dir"] = os.path.realpath(got["dir"])
            ims = [im for im in build.read_xcursor(os.path.join(built, theme, "cursors", shape)) if im[0] == size]
            want = {"dir": legacy, "found": True, "nimage": len(ims), "width": size, "xhot": ims[0][3],
                    "yhot": ims[0][4], "delay": ims[0][5], "sha256": hashlib.sha256(ims[0][6]).hexdigest()}
            t.eq({k: got.get(k) for k in want}, want, "%s: libXcursor finds %s at %d px in ~/.icons with our "
                 "hot spot %d,%d and pictures (no silent fallback; its path: %s)"
                 % (theme, name, size, ims[0][3], ims[0][4], got.get("path")))
    new = files_under(HOME) - before
    stray = sorted(p for p in new if not (p.startswith(os.path.join(".local", "share", "icons", "NFUA-Cursors"))
                                          or p.startswith(os.path.join(".icons", "NFUA-Cursors"))
                                          or p.startswith(os.path.join(".config", "nfua", "cursors") + os.sep)))
    t.ok(not stray, "nothing else is written (the theme in use, xsettings stay untouched)", stray[:5])
    t.eq(sorted(os.listdir(legacy)), sorted(THEMES), "~/.icons holds only the two links (no default theme pointer)")
    rc, out = inst("--status")
    t.ok(rc == 0 and out.count("installed (") == len(THEMES), "--status: both themes installed", out.strip())
    rc, out = inst()
    t.eq(rc, 0, "a second install runs", out.strip()[-200:])
    rc, out = inst("--status")
    t.eq(rc, 0, "--status after the second install", out.strip())
    # a file someone else changed is left alone by --undo
    victim = os.path.join(icons, THEMES[0], "index.theme")
    with open(victim, "a") as f:
        f.write("# changed by hand\n")
    rc, out = inst("--status")
    t.ok(rc == 1 and "changed" in out, "--status notices a changed file", out.strip())
    rc, out = inst("--undo")
    t.ok(os.path.isfile(victim) and "changed since the install" in out, "--undo leaves a file changed by hand", out.strip()[-200:])
    os.unlink(victim)
    os.rmdir(os.path.dirname(victim))           # the hand-made leftover goes by hand too
    for theme in THEMES[1:]:
        t.ok(not os.path.lexists(os.path.join(icons, theme)), "--undo removed %s completely" % theme)
    t.ok(not any(os.path.lexists(os.path.join(legacy, th)) for th in THEMES),
         "--undo removed both ~/.icons links (the taken-over one too)", os.listdir(legacy))
    left = files_under(HOME) - before
    left = sorted(p for p in left if not p.startswith(os.path.join(".config", "nfua", "cursors") + os.sep))
    t.ok(not left, "--undo removed every installed file and link", left[:5])
    # clean state for the next steps: forget the leftover state of the changed file
    state = os.path.join(HOME, ".config", "nfua", "cursors", "install-state.json")
    if os.path.isfile(state):
        os.unlink(state)
    rc, out = inst("--status")
    t.eq(rc, 1, "--status: not installed", out.strip())
    # something else of the same name in ~/.icons is left alone
    other = os.path.join(legacy, THEMES[1])
    os.makedirs(other)
    with open(os.path.join(other, "keep"), "w") as f:
        f.write("not ours\n")
    rc, out = inst()
    t.ok(rc == 1 and "is not ours: left alone" in out and not os.path.islink(other)
         and os.path.isfile(os.path.join(other, "keep")),
         "a folder of the same name in ~/.icons that is not ours is left alone (and reported)", out.strip()[-200:])
    rc, out = inst("--status")
    t.ok(rc == 1 and "NOT in ~/.icons" in out, "--status says that theme is not on the cursor path", out.strip())
    rc, out = inst("--undo")
    t.ok(rc == 0 and os.path.isfile(os.path.join(other, "keep")), "--undo leaves that folder too", out.strip()[-200:])
    os.unlink(os.path.join(other, "keep"))
    os.rmdir(other)
    # no ~/.icons at all: the install makes it, --undo takes it away again (empty)
    os.rmdir(legacy)
    rc, out = inst()
    t.ok(rc == 0 and os.path.isdir(legacy), "without ~/.icons the install makes it", out.strip()[-200:])
    rc, out = inst("--undo")
    t.ok(rc == 0 and not os.path.lexists(legacy), "--undo removes the ~/.icons it made", out.strip()[-200:])
    # a build/ older than the sources (2026-11-19: one was installed as if new): --status says
    # OUTDATED, the install builds it again first (same options) and installs the new pictures
    stale = os.path.join(WORK, "stale-build")
    shutil.copytree(built, stale, symlinks=True)
    info_path = os.path.join(stale, "build-info.json")
    with open(info_path, encoding="utf-8") as f:
        info = json.load(f)
    info["sources"] = "0" * 64
    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(info, f)
    old_default = os.path.join(stale, THEMES[0], "cursors", "default")
    os.unlink(old_default)
    shutil.copyfile(os.path.join(built, THEMES[0], "cursors", "wait"), old_default)   # an "old" picture
    rc, out = inst()
    rc2, out2 = inst("--status", build_dir=stale)
    t.ok(rc == 0 and rc2 == 1 and "OUTDATED: the sources changed" in out2,
         "--status says OUTDATED when build/ is older than the sources", out2.strip()[-200:])
    rc, out = inst(build_dir=stale)
    pics = []
    for path in (os.path.join(built, THEMES[0], "cursors", "default"), old_default,
                 os.path.join(icons, THEMES[0], "cursors", "default")):
        with open(path, "rb") as f:
            pics.append(f.read())
    t.ok(rc == 0 and "building first (the sources changed" in out and pics[0] == pics[1] == pics[2],
         "the install builds an outdated build/ again first and installs the current pictures", out.strip()[-300:])
    rc, out = inst("--status", build_dir=stale)
    t.ok(rc == 0 and "OUTDATED" not in out, "--status after that: up to date", out.strip())
    with open(info_path, encoding="utf-8") as f:
        rebuilt = json.load(f)
    t.eq(rebuilt["sizes"], DATA_SIZES, "the rebuild has every size of cursors.json (%s)" % ",".join(map(str, DATA_SIZES)))
    # 2026-11-26: a build/ of the old list (6 sizes, a build-info without "sizes_chosen", as on this PC
    # before 0.2.40) is rebuilt with the whole new list; sizes someone chose are kept
    import install as installer_mod
    t.eq(installer_mod.keep_sizes({"sizes": [24, 32, 48, 64, 72, 96]}, DATA_SIZES), False,
         "an old build of the old default list (no sizes_chosen) follows cursors.json's new list")
    t.eq(installer_mod.keep_sizes({"sizes": [24, 128]}, DATA_SIZES), True,
         "an old build with a size the list does not have was chosen: kept")
    t.eq(installer_mod.keep_sizes({"sizes": [48], "sizes_chosen": True}, DATA_SIZES), True, "--sizes chosen: kept")
    t.eq(installer_mod.keep_sizes({"sizes": [24, 32], "sizes_chosen": False}, DATA_SIZES), False,
         "sizes_chosen false: follows the list")
    rebuilt["sources"] = "0" * 64
    rebuilt["sizes"] = [24, 32, 48, 64, 72, 96]
    rebuilt.pop("sizes_chosen", None)
    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(rebuilt, f)
    rc, out = inst(build_dir=stale)
    with open(info_path, encoding="utf-8") as f:
        again = json.load(f)
    got = sorted({im[0] for im in read_xcursor(os.path.join(icons, THEMES[0], "cursors", "default"))})
    t.ok(rc == 0 and again["sizes"] == DATA_SIZES and got == DATA_SIZES,
         "an outdated build/ of the old 6 sizes is rebuilt and installed with all %d sizes" % len(DATA_SIZES),
         (out.strip()[-200:], again.get("sizes"), got))
    rc, out = inst("--status")
    t.ok(rc == 0, "... and the same as the suite's build", out.strip())
    os.unlink(os.path.join(icons, THEMES[0], "cursors", "default"))
    shutil.copyfile(os.path.join(built, THEMES[0], "cursors", "wait"), os.path.join(icons, THEMES[0], "cursors", "default"))
    rc, out = inst("--status")
    t.ok(rc == 1 and "OUTDATED: %s/cursors/default differs" % THEMES[0] in out,
         "--status says OUTDATED when an installed picture is not the built one", out.strip()[-200:])
    rc, out = inst("--undo")
    t.ok(not os.path.lexists(os.path.join(icons, THEMES[1])) and not any(
        os.path.lexists(os.path.join(legacy, th)) for th in THEMES),
         "--undo after that (the replaced picture is left, as a changed file)", out.strip()[-200:])
    leftover = os.path.join(icons, THEMES[0], "cursors", "default")
    if os.path.isfile(leftover):
        os.unlink(leftover)
    for top in (os.path.join(icons, THEMES[0], "cursors"), os.path.join(icons, THEMES[0]), legacy):
        if os.path.isdir(top) and not os.listdir(top):
            os.rmdir(top)
    if os.path.isfile(state):
        os.unlink(state)
    # the guard: with a home that counts as the real one, a test run refuses to write
    spec = importlib.util.spec_from_file_location("nfua_cursors_install", os.path.join(HERE, "install.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class Fake:
        pw_dir = HOME
    mod.pwd = type("P", (), {"getpwuid": staticmethod(lambda uid: Fake)})
    os.environ["NFUA_HARNESS"] = "test"
    os.environ.pop("W", None)                   # the sandbox home now counts as the real one
    t.raises(SystemExit, mod.guard, "inside a test run, install.py refuses the real home folder")
    t.raises(SystemExit, mod.install, "... and installs nothing there")
    t.ok(not os.path.lexists(os.path.join(icons, THEMES[0])), "nothing was written by the refused install")
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
