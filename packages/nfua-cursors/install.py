#!/usr/bin/env python3
"""Install NFUA Cursors for this user: both themes (NFUA-Cursors, NFUA-Cursors-Dark) into
~/.local/share/icons/<theme>/ (index.theme, LICENSE, cursors/ with the alias links), and a link
~/.icons/<theme> -> ../.local/share/icons/<theme> for each: libXcursor (which X, GTK and Qt use to
load cursors) searches ~/.icons, /usr/share/icons and /usr/share/pixmaps, not ~/.local/share/icons,
and silently falls back to the default cursors for a theme it cannot find. An existing
~/.icons/<theme> that is a link to our folder is taken over; anything else there is left alone
(and reported).

    python3 install.py            install (builds first when build/ has no themes yet or was
                                  built from older sources than these)
    python3 install.py --status   what is installed (exit 0 = both themes complete and built
                                  from the current sources)
    python3 install.py --undo     remove exactly what was installed

    python3 install.py --system --destdir DIR
                                  the package (nfua-cursors): both themes built from the sources
                                  now (build.py into a scratch folder inside DIR) and staged as
                                  DIR/usr/share/icons/<theme>/ (index.theme, LICENSE, cursors/ with
                                  the alias links); libXcursor searches /usr/share/icons itself, so
                                  nothing else is needed. Writes nothing outside DIR, no home folder.

It never changes which cursor theme is in use (no xsettings, no ~/.icons/default, no
X resources): picking a theme is the job of Settings (on NFUA OS the session's defaults name
NFUA-Cursors). Inside a test harness it refuses to write into the real home folder. No root part.
The Unlicense: see LICENSE.
"""
import json
import os
import pwd
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
APP, SHORT = "nfua-cursors", "cursors"


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """$NFUA_COMMON; the parent folder's nfua-common; else a sibling folder that holds
    nfua_common (not a -dev worktree)."""
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
    base = os.path.dirname(HERE)
    if _has_lib(os.path.join(base, "nfua-common")):
        return os.path.join(base, "nfua-common")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    for n in names:
        if not n.endswith("-dev") and _has_lib(os.path.join(base, n)):
            return os.path.join(base, n)
    return None


LIB = library_dir()
if LIB and LIB not in sys.path:
    sys.path.insert(0, LIB)
try:
    from nfua_common import installer, paths  # noqa: E402
except ImportError:
    sys.exit("install.py: the shared library nfua_common was not found (set NFUA_COMMON)")


def data():
    with open(os.path.join(HERE, "cursors.json"), encoding="utf-8") as f:
        return json.load(f)


def theme_dirs():
    return [t["dir"] for t in data()["themes"].values()]


def build_dir():
    """$NFUA_CURSORS_BUILD (tests: a build in their own folder) or build/ next to this file."""
    return os.environ.get("NFUA_CURSORS_BUILD") or os.path.join(HERE, "build")


def icons_root():
    return os.path.join(installer.data_home(), "icons")


def legacy_root():
    """The folder libXcursor searches in the home (its path: ~/.icons:/usr/share/icons:...)."""
    return os.path.join(os.path.expanduser("~"), ".icons")


def link_of(theme):
    return os.path.join(legacy_root(), theme)


def link_text(theme):
    """Relative, so the link survives a moved or renamed home folder."""
    return os.path.relpath(os.path.join(icons_root(), theme), legacy_root())


def points_to_ours(theme):
    p = link_of(theme)
    return os.path.islink(p) and os.path.realpath(p) == os.path.realpath(os.path.join(icons_root(), theme))


def guard():
    """Inside a test run (the harness sets $NFUA_HARNESS or $W) only a throwaway home may be
    written to: the target must not be the real home's own icon folder (a work folder of the
    harness, ~/.cache or the temp folder is fine)."""
    if not (os.environ.get("NFUA_HARNESS") or os.environ.get("W")):
        return
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)

    def inside(p, root):
        return (p + os.sep).startswith(os.path.realpath(root) + os.sep)
    scratch = [os.environ.get("W"), os.path.join(real, ".cache"), tempfile.gettempdir()]
    for target in (os.path.realpath(icons_root()), os.path.realpath(legacy_root())):
        if inside(target, real) and not any(d and inside(target, d) for d in scratch):
            sys.exit("install.py: refusing to install into the real home folder from a test run (%s)" % target)


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(SHORT), "install-state.json"),
                               quiet=True)


def stale_reason():
    """Why build/ cannot be installed as it is (None: it can): a theme missing, no build-info,
    a partial build (--only, one variant), or sources changed since it was built (build-info's
    "sources" stamp; on 2026-11-19 a build/ older than the sources was installed as if new)."""
    missing = [d for d in theme_dirs() if not os.path.isfile(os.path.join(build_dir(), d, "index.theme"))]
    if missing:
        return "%s missing in build/" % ", ".join(missing)
    try:
        with open(os.path.join(build_dir(), "build-info.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return "build/ has no build-info.json"
    if info.get("only") or len(info.get("themes") or {}) < len(theme_dirs()):
        return "build/ holds a partial build"
    sys.path.insert(0, HERE)
    import build
    if info.get("sources") != build.source_stamp():
        return "the sources changed since build/ was built"
    return None


def keep_sizes(old, default):
    """Whether a rebuild keeps the sizes of the build it replaces: only sizes someone chose
    (`build.py --sizes`, build-info "sizes_chosen"). A build of cursors.json's own list follows
    the list: on 2026-11-26 it grew from 6 to 11 sizes and a rebuild that kept the old 6 would
    have installed none of the new ones. A build-info older than the field: kept only when it
    holds a size the list does not have (so it was chosen)."""
    sizes = old.get("sizes") or []
    if not sizes:
        return False
    if "sizes_chosen" in old:
        return bool(old["sizes_chosen"])
    return not set(sizes) <= set(default)


def ensure_built():
    reason = stale_reason()
    if reason is None:
        return
    print("building first (%s)" % reason)
    sys.path.insert(0, HERE)
    import build
    args = ["--no-preview", "--out", build_dir()]
    try:                                    # keep the options of the build being replaced
        with open(os.path.join(build_dir(), "build-info.json"), encoding="utf-8") as f:
            old = json.load(f)
        if old.get("accent"):
            args += ["--accent", old["accent"]]
        if old.get("busy_style"):
            args += ["--busy-style", old["busy_style"]]
        if keep_sizes(old, build.load_data().get("sizes") or []):
            args += ["--sizes", ",".join(str(v) for v in old["sizes"])]
    except (OSError, ValueError):
        pass
    if build.main(args) != 0:
        sys.exit("install.py: the build failed")


def install():
    guard()
    ensure_built()
    i = ins()
    count = 0
    for theme in theme_dirs():
        src = os.path.join(build_dir(), theme)
        dst = os.path.join(icons_root(), theme)
        for top, dirs, files in os.walk(src):
            dirs.sort()
            for name in sorted(files + [d for d in dirs if os.path.islink(os.path.join(top, d))]):
                s = os.path.join(top, name)
                rel = os.path.relpath(s, src)
                t = os.path.join(dst, rel)
                if os.path.islink(s):
                    i.link(t, os.readlink(s))
                else:
                    with open(s, "rb") as f:
                        i.write(t, f.read())
                count += 1
        print("installed %s (%s)" % (theme, dst))
    left_alone = []
    for theme in theme_dirs():
        path, text = link_of(theme), link_text(theme)
        rec = i.state["files"].get(path)
        if os.path.lexists(path):
            ours_before = rec is not None and os.path.islink(path) and "link:" + os.readlink(path) == rec.get("ours")
            if not ours_before and not points_to_ours(theme):
                left_alone.append(path)
                continue
            if rec is None:                     # a link to our folder made by hand: taken over
                i.state["files"][path] = {"before": {"kind": "absent"}, "adopted": os.readlink(path)}
        elif not os.path.isdir(legacy_root()):
            made = i.state.setdefault("made_dirs", [])
            if legacy_root() not in made:
                made.append(legacy_root())
        i.link(path, text)
        print("linked %s -> %s (libXcursor searches ~/.icons)" % (path, text))
    i.finish()
    print("%d files and links; the cursor theme in use was not changed" % count)
    for path in left_alone:
        print("install.py: %s exists and is not ours: left alone, so cursor programs may not find "
              "this theme there" % path, file=sys.stderr)
    return not left_alone


def _prune_empty():
    for theme in theme_dirs():
        root = os.path.join(icons_root(), theme)
        for sub in (os.path.join(root, "cursors"), root):
            try:
                os.rmdir(sub)                    # only when empty: nothing of anyone else is removed
            except OSError:
                pass


def undo():
    guard()
    i = ins()
    made = list(i.state.get("made_dirs", []))
    ok = i.undo()
    _prune_empty()
    for d in made:
        if ok:
            try:
                os.rmdir(d)                      # ~/.icons only when install made it and it is empty
            except OSError:
                pass
    print("removed" if ok else "removed what was still ours (see the messages above)")
    return ok


def status_rows():
    rows = ins().status()
    out = {}
    for theme in theme_dirs():
        root = os.path.join(icons_root(), theme) + os.sep
        mine = [st for p, st in rows if p.startswith(root) or p == link_of(theme)]
        out[theme] = {"files": len(mine), "installed": mine.count("installed"),
                      "missing": mine.count("missing"), "changed": mine.count("changed"),
                      "on_cursor_path": points_to_ours(theme)}
    return out


def outdated():
    """Why the installed themes are not today's build (None: they are): build/ itself is stale,
    or an installed cursor file differs from build/'s."""
    reason = stale_reason()
    if reason:
        return reason
    for theme in theme_dirs():
        src = os.path.join(build_dir(), theme, "cursors")
        for n in sorted(os.listdir(src)):
            a, b = os.path.join(src, n), os.path.join(icons_root(), theme, "cursors", n)
            if os.path.islink(a) or not os.path.isfile(b) or os.path.islink(b):
                continue
            with open(a, "rb") as fa, open(b, "rb") as fb:
                if fa.read() != fb.read():
                    return "%s/cursors/%s differs from build/" % (theme, n)
    return None


def status():
    rows = status_rows()
    good = True
    for theme, r in rows.items():
        if not r["files"]:
            print("%-20s not installed" % theme)
            good = False
            continue
        whole = r["installed"] == r["files"] and r["on_cursor_path"]
        good = good and whole
        print("%-20s %s (%d of %d files%s%s%s)" % (theme, "installed" if whole else "incomplete", r["installed"],
                                                   r["files"], ", %d missing" % r["missing"] if r["missing"] else "",
                                                   ", %d changed" % r["changed"] if r["changed"] else "",
                                                   "" if r["on_cursor_path"] else ", NOT in ~/.icons: cursor programs "
                                                   "will not find it"))
    if any(r["files"] for r in rows.values()):
        why = outdated()
        if why:
            print("OUTDATED: %s; python3 install.py builds and installs the current version" % why)
            good = False
    return 0 if good else 1


SYSTEM_ICONS = "/usr/share/icons"       # on libXcursor's built-in path (no ~/.icons link needed there)


def _stage_link(st, abs_path, target):
    """A relative link inside a staged theme (an alias name -> its shape's file). The library's Stage
    has no link step yet: the path goes through st.path() (only /usr or /etc, only inside DESTDIR)."""
    if not target or os.path.isabs(target) or ".." in target.split("/"):
        raise SystemExit("install.py --system: the alias %s -> %r leaves its folder" % (abs_path, target))
    out = st.path(abs_path)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if os.path.lexists(out):
        os.unlink(out)
    os.symlink(target, out)
    if abs_path not in st.files:
        st.files.append(abs_path)
    return out


def system(st):
    """install.py --system --destdir DIR: build both themes from the sources (the package build, with
    cursors.json's own accent, busy style and sizes; the Python Xcursor writer, so the result does not
    depend on xcursorgen being in the build tree) and stage them under /usr/share/icons."""
    out = st.scratch("cursors")
    st.build([sys.executable, os.path.join(HERE, "build.py"), "--no-preview", "--writer", "python", "--out", out])
    count = 0
    for theme in theme_dirs():
        src = os.path.join(out, theme)
        if not os.path.isfile(os.path.join(src, "index.theme")):
            raise SystemExit("install.py --system: the build made no %s" % theme)
        for top, dirs, files in os.walk(src):
            dirs.sort()
            for name in sorted(files + [d for d in dirs if os.path.islink(os.path.join(top, d))]):
                s = os.path.join(top, name)
                dest = "%s/%s/%s" % (SYSTEM_ICONS, theme, os.path.relpath(s, src))
                if os.path.islink(s):
                    _stage_link(st, dest, os.readlink(s))
                else:
                    st.file(dest, s, 0o644)
                count += 1
        st.write("%s/%s/cursor.theme" % (SYSTEM_ICONS, theme),
                 "[Icon Theme]\nInherits=%s\n" % theme, 0o644)
        count += 1
    print("staged %d files and links of %s under %s%s" % (count, ", ".join(theme_dirs()), st.destdir, SYSTEM_ICONS))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
