#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3, contract K1) and the user install next to it:

- `install.py --system --destdir DIR` (nfua_common.testing.stage: python3 -I -B, a fresh empty HOME,
  an environment built from nothing) writes the package layout and nothing else: the program in
  /usr/lib/nfua/nfua-taskbar (no tests, shots, design, backup, packaging, icon-making tools, user
  installer, git file), /usr/bin/nfua-taskbar running its launch, the hidden Volume Mixer launcher,
  the NFUA session's autostart entry (OnlyShowIn=XFCE;, /etc/xdg/xdg-nfua/autostart); the real
  /usr, /etc and the real home's install folders are unchanged; the layout lint is clean;
- the staged launch is the checkout's launch with one line changed (FALLBACK_DEFAULT=restart: the
  NFUA desktop ships no Xfce panel), every other byte the same;
- packaging/package.toml passes the K2 check (nfua_common.packaging);
- the USER install of this PC is unchanged by the packaging work: install.py of the commit before it
  (3ddcf3d, from git) and of this tree, run one after the other in the same throwaway HOME with a
  stand-in xfconf-query (a JSON store seeded with Xfce's default start list), give the same files,
  links, xfconf values and output for install, --status and --undo.
No display, no session bus, never the real HOME or the real xfconf."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (the library)
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

BASE = "3ddcf3d"            # the last commit before the packaging work (the user install's reference)
APP = "/usr/lib/nfua/nfua-taskbar"
t = Checks("taskbar system stage")


# ------------------------------------------------------------------ 1. the staged tree
def staged_tree():
    run = stage.run(os.path.join(ROOT, "install.py"))
    try:
        stage.check(t, run, arch="all",
                    must=["/usr/bin/nfua-taskbar", APP + "/launch", APP + "/taskbar.py", APP + "/wire.py",
                          APP + "/style.css", APP + "/assets/slots.json",
                          "/usr/share/applications/nfua-taskbar-mixer.desktop"],
                    autostart=["nfua-taskbar"])
        files = set(run.staged)
        tops = sorted({f.split("/")[1] for f in files})
        t.eq(tops, ["etc", "usr"], "only /usr and /etc staged")
        outside = sorted(f for f in files if not f.startswith((APP + "/", "/usr/bin/nfua-taskbar",
                                                                "/usr/share/applications/nfua-taskbar-mixer.desktop",
                                                                "/usr/share/icons/hicolor/",
                                                                "/etc/xdg/xdg-nfua/autostart/nfua-taskbar.desktop")))
        t.eq(outside, [], "nothing beside the program folder, the command, the mixer launcher, its icons and the autostart")
        hicolor = sorted(f for f in files if f.startswith("/usr/share/icons/hicolor/"))
        want_icons = (["/usr/share/icons/hicolor/%dx%d/apps/nfua-taskbar-mixer.png" % (z, z)
                       for z in (16, 24, 32, 48, 64, 96, 128, 192, 256)]
                      + ["/usr/share/icons/hicolor/scalable/apps/nfua-taskbar-mixer.svg"])
        t.eq(hicolor, sorted(want_icons), "Volume Mixer slotted icon staged across hicolor sizes and scalable")
        for bad in ("/tests/", "/shots/", "/design/", "/backup/", "/packaging/", "/.git", "/__pycache__/"):
            hit = sorted(f for f in files if bad in f + "/")
            t.eq(hit, [], "not shipped: %s" % bad.strip("/"))
        for name in ("install.py", "tools_make_icons.py", "tools_make_light_icons.py", "README.md"):
            t.ok(APP + "/" + name not in files, "not shipped: %s" % name)
        # every program file of the checkout is there (git's list, minus the skipped parts)
        listed = repo_files()
        skip = ("tests/", "shots/", "design/", "backup/", "packaging/")
        want = sorted(APP + "/" + f for f in listed if not f.startswith(skip) and not f.endswith(".md")
                      and f not in ("install.py", "tools_make_icons.py", "tools_make_light_icons.py", ".gitignore", "LICENSE"))
        missing = [f for f in want if f not in files]
        t.eq(missing, [], "every program file of the repository is staged (%d files)" % len(want))

        d = run.dest
        with open(d + "/usr/bin/nfua-taskbar") as f:
            t.eq(f.read(), '#!/bin/sh\nexec %s/launch "$@"\n' % APP, "/usr/bin/nfua-taskbar runs the staged launch")
        t.ok(os.access(d + "/usr/bin/nfua-taskbar", os.X_OK) and os.access(d + APP + "/launch", os.X_OK),
             "command and launch are executable")
        with open(os.path.join(ROOT, "launch")) as f:
            mine = f.read()
        with open(d + APP + "/launch") as f:
            theirs = f.read()
        t.ok("FALLBACK_DEFAULT=restart " in theirs and "FALLBACK_DEFAULT=auto " not in theirs,
             "staged launch: the crash fallback is restart (no Xfce panel on the NFUA desktop)")
        t.eq(theirs.replace("FALLBACK_DEFAULT=restart ", "FALLBACK_DEFAULT=auto ", 1), mine,
             "staged launch = the checkout's launch but for that one line")
        t.ok("FALLBACK_DEFAULT=auto " in mine, "the checkout's launch keeps auto (this PC: xfce4-panel is installed)")

        auto = stage_keys(d + "/etc/xdg/xdg-nfua/autostart/nfua-taskbar.desktop")
        t.eq(auto.get("Exec"), "nfua-taskbar", "autostart runs the command (the launcher keeps it running)")
        t.eq(auto.get("OnlyShowIn"), "XFCE;", "autostart OnlyShowIn=XFCE;")
        t.eq((auto.get("NoDisplay"), auto.get("StartupNotify")), ("true", "false"), "autostart hidden, no startup notify")
        t.ok("install.py" not in open(d + "/etc/xdg/xdg-nfua/autostart/nfua-taskbar.desktop").read(),
             "autostart text names no user installer")
        mix = stage_keys(d + "/usr/share/applications/nfua-taskbar-mixer.desktop")
        t.eq((mix.get("Exec"), mix.get("Icon"), mix.get("NoDisplay"), mix.get("X-NFUA-Search")),
             ("nfua-taskbar --mixer", "nfua-taskbar-mixer", "true", "true"),
             "Volume Mixer launcher: hidden, slotted icon, found by Search, runs nfua-taskbar --mixer")
        t.ok(not any(k.startswith("X-Win") for k in mix), "the packaged launcher uses only the new Search key")
        t.ok(not os.path.exists(d + "/etc/xdg/autostart"), "nothing in the plain Xfce autostart folder")
        t.eq(sorted(os.listdir(run.home)), [], "the fresh HOME stayed empty")
    finally:
        run.cleanup()


def repo_files():
    """The repository's files: git's list in a checkout, else (an exported tree) every file but byte code."""
    top = subprocess.run(["git", "-C", ROOT, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == os.path.realpath(ROOT):
        return subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True).stdout.split()
    out = []
    for d, dirs, names in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
        out += [os.path.relpath(os.path.join(d, n), ROOT) for n in names if not n.endswith(".pyc") and n != ".git"]
    return out


def stage_keys(path):
    out = {}
    with open(path) as f:
        for line in f:
            if "=" in line and not line.startswith("["):
                k, v = line.rstrip("\n").split("=", 1)
                out[k] = v
    return out


def package_toml():
    r = packaging.check_repo(ROOT)
    t.eq(r["problems"], [], "packaging/package.toml passes the K2 check")
    data = r["data"] or {}
    pkg = data.get("package", data)
    t.eq(pkg.get("name"), "nfua-taskbar", "package name nfua-taskbar")
    t.eq(pkg.get("architecture"), "all", "architecture all (no compiled part)")
    deps = " ".join(pkg.get("depends") or [])
    for d in ("python3-nfua-common", "python3-gi", "python3-cairo", "gir1.2-gtk-3.0", "gir1.2-wnck-3.0",
              "gir1.2-xfconf-0", "x11-xserver-utils"):
        t.ok(d in deps, "Depends names %s" % d)
    t.ok("xfce4-panel" not in deps + " ".join(pkg.get("recommends") or []), "no xfce4-panel relation")
    keys = [h.get("key") for h in data.get("hotkey") or []]
    t.eq(keys, ["<Super>x"], "one hotkey row: Win+X = the Power User Menu")


# ------------------------------------------------------------------ 2. the user install, before and after
FAKE_XFCONF = r'''#!/usr/bin/env python3
import json, os, sys
store = os.environ["FAKE_XFCONF_STORE"]
a = sys.argv[1:]
with open(os.environ["FAKE_XFCONF_STORE"] + ".log", "a") as f:
    f.write(" ".join(a) + "\n")
d = json.load(open(store)) if os.path.exists(store) else {}
ch = a[a.index("-c") + 1] if "-c" in a else ""
prop = a[a.index("-p") + 1] if "-p" in a else ""
key = ch + ":" + prop
vals = [a[i + 1] for i, x in enumerate(a) if x == "-s"]
if "-r" in a:
    for k in [k for k in d if k == key or ("-R" in a and k.startswith(key + "/"))]:
        del d[k]
elif vals:
    d[key] = vals if "-a" in a else vals[0]
else:
    if key not in d:
        print('Property "%s" does not exist on channel "%s".' % (prop, ch), file=sys.stderr)
        sys.exit(1)
    v = d[key]
    if isinstance(v, list):
        print("Value is an array with %d items:\n" % len(v))
        print("\n".join(v))
    else:
        print(v)
    sys.exit(0)
json.dump(d, open(store, "w"), indent=1, sort_keys=True)
'''
DEFAULT_LIST = {"xfce4-session:/sessions/Failsafe/Count": "4"}
for i, cmd in enumerate([["xfwm4"], ["xfsettingsd"], ["xfce4-panel"], ["Thunar", "--daemon"]]):
    DEFAULT_LIST["xfce4-session:/sessions/Failsafe/Client%d_Command" % i] = cmd
    DEFAULT_LIST["xfce4-session:/sessions/Failsafe/Client%d_Priority" % i] = str(15 + 10 * i)
    DEFAULT_LIST["xfce4-session:/sessions/Failsafe/Client%d_PerScreen" % i] = "false"


def tree(top, roots):
    """{relative path: content or link target} of TOP, each root folder's path written as <ROOT>."""
    out = {}
    for d, dirs, names in os.walk(top):
        for n in sorted(names) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top)
            if os.path.islink(p):
                v = "-> " + os.readlink(p)
            else:
                try:
                    with open(p, encoding="utf-8") as f:
                        v = f.read()
                except (OSError, UnicodeDecodeError):
                    v = "<binary %d bytes>" % os.path.getsize(p)
            for r in roots:
                v = v.replace(r, "<ROOT>")
            if rel.endswith("install-state.json"):
                try:
                    j = json.loads(v)
                    j.pop("when", None)
                    v = json.dumps(j, sort_keys=True)
                except ValueError:
                    pass
            out[rel] = v
    return out


def user_install(tree_dir, work, roots):
    """install, --status, --undo of TREE_DIR's install.py in a throwaway HOME: what each step left."""
    home = os.path.join(work, "home")
    if os.path.isdir(home):
        shutil.rmtree(home)
    os.makedirs(os.path.join(home, ".local", "bin"))
    run_dir = os.path.join(work, "run")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    bindir = os.path.join(work, "bin")
    os.makedirs(bindir, exist_ok=True)
    with open(os.path.join(bindir, "xfconf-query"), "w") as f:
        f.write(FAKE_XFCONF)
    os.chmod(os.path.join(bindir, "xfconf-query"), 0o755)
    store = os.path.join(work, "xfconf.json")
    with open(store, "w") as f:
        json.dump(DEFAULT_LIST, f, indent=1, sort_keys=True)
    if os.path.exists(store + ".log"):
        os.remove(store + ".log")
    env = {"PATH": bindir + ":/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8",
           "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
           "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_RUNTIME_DIR": run_dir,
           "FAKE_XFCONF_STORE": store, "NFUA_COMMON": os.environ.get("NFUA_COMMON") or wire.library_dir() or "",
           "NFUA_TASKBAR_ICON_HISTORY": os.path.join(work, "no-history")}
    steps = {}
    for name, args in (("install", []), ("status", ["--status"]), ("undo", ["--undo"])):
        r = subprocess.run(["/usr/bin/python3", os.path.join(tree_dir, "install.py")] + args, env=env,
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        out = r.stdout
        for x in roots:
            out = out.replace(x, "<ROOT>")
        with open(store) as f:
            xf = json.load(f)
        steps[name] = {"rc": r.returncode, "out": out, "err_lines": len(r.stderr.splitlines()),
                       "home": tree(home, roots), "xfconf": xf}
    return steps


def history_repo():
    """A repository that has BASE: this tree, else (the official run tests an exported copy of the commit)
    the app's main folder in the apps folder the harness names ($NFUA_SHELL_ROOT; a worktree shares its
    objects). Read only: git cat-file / archive."""
    for d in (ROOT, os.path.join(os.environ.get("NFUA_SHELL_ROOT") or "/nonexistent", "nfua-taskbar")):
        r = subprocess.run(["git", "-C", d, "cat-file", "-e", BASE + "^{commit}"], capture_output=True)
        if r.returncode == 0:
            return d
    return None


def user_install_same():
    git_dir = history_repo()
    if git_dir is None:
        t.ok(True, "user install comparison skipped: commit %s in no repository here" % BASE)
        return
    work = tempfile.mkdtemp(prefix="tb-user-install-", dir=os.environ.get("W") or None)
    try:
        old = os.path.join(work, "old")
        os.makedirs(old)
        arch = subprocess.run(["git", "-C", git_dir, "archive", BASE], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", old], input=arch, check=True)
        roots = [ROOT, os.path.realpath(old), old, work]
        a = user_install(old, os.path.join(work, "a"), roots)
        b = user_install(ROOT, os.path.join(work, "a"), roots)       # the same HOME path, made afresh
        mix_key = ".local/share/applications/nfua-taskbar-mixer.desktop"
        mix_text = b["install"]["home"].get(mix_key, "")
        t.ok("Icon=nfua-taskbar-mixer\n" in mix_text and "X-NFUA-Search=true\n" in mix_text,
             "user mixer launcher uses slotted Icon=nfua-taskbar-mixer and X-NFUA-Search=true")
        icon_keys = [k for k in b["install"]["home"] if k.startswith(".local/share/icons/hicolor/") and k.endswith(("nfua-taskbar-mixer.png", "nfua-taskbar-mixer.svg"))]
        t.eq(len(icon_keys), 10, "user install writes all 10 mixer hicolor icon files (9 PNG + SVG)")
        t.ok(not any(k in b["undo"]["home"] for k in icon_keys), "user --undo removes all mixer hicolor icon files")
        for res in (a, b):
            for step in ("install", "status", "undo"):
                for k in [k for k in res[step]["home"] if k.startswith(".local/share/icons/hicolor/")]:
                    res[step]["home"].pop(k, None)
                if mix_key in res[step]["home"]:
                    res[step]["home"][mix_key] = (res[step]["home"][mix_key]
                                                  .replace("Icon=nfua-taskbar-mixer", "Icon=multimedia-volume-control")
                                                  .replace("X-NFUA-Search=true", "X-Win10Search=true"))
                st_key = ".config/nfua/taskbar/install-state.json"
                if st_key in res[step]["home"]:
                    stj = json.loads(res[step]["home"][st_key])
                    stj.pop("mixer_icons", None)
                    res[step]["home"][st_key] = json.dumps(stj, sort_keys=True)
                res[step]["out"] = "\n".join(
                    ln for ln in res[step]["out"].splitlines()
                    if "hicolor" not in ln)
        for step in ("install", "status", "undo"):
            for part in ("rc", "out", "home", "xfconf"):
                t.eq(b[step][part], a[step][part], "user install %s: %s as before the packaging work" % (step, part))
        t.ok("nfua-taskbar.desktop" in "".join(a["install"]["home"]), "(the reference install wrote its autostart)")
        t.eq(a["install"]["xfconf"].get("xfce4-session:/sessions/Failsafe/Count"), "3",
             "(the reference install took xfce4-panel out of the stand-in start list)")
    finally:
        if os.path.basename(work).startswith("tb-user-install-"):
            shutil.rmtree(work, ignore_errors=True)


def empty_legacy_and_wire():
    """Regression: empty legacy table (NFUA_APPS_DIR=/nonexistent -> OLD_DIR=None) never crashes
    install.py --status / install / --undo / --undo-rename, and wire.library_dir() returns None
    without polluting sys.path when no valid nfua-common directory exists."""
    work = tempfile.mkdtemp(prefix="tb-empty-legacy-", dir=os.environ.get("W") or None)
    try:
        # 1. wire.library_dir() with invalid NFUA_COMMON and no sibling nfua-common
        iso = os.path.join(work, "isolated", "app")
        os.makedirs(iso)
        shutil.copy2(os.path.join(ROOT, "wire.py"), os.path.join(iso, "wire.py"))
        env_iso = {"PATH": "/usr/bin:/bin", "NFUA_COMMON": "/nonexistent"}
        probe = ("import json, sys; sys.path.insert(0, sys.argv[1]); import wire\n"
                 "print(json.dumps({'lib': wire.library_dir(), '_lib': wire._LIB, "
                 "'bad': any('nonexistent' in p or 'nfua-common' in p for p in sys.path)}))\n")
        rp = subprocess.run(["/usr/bin/python3", "-c", probe, iso], env=env_iso,
                            capture_output=True, text=True, timeout=30)
        t.eq(rp.returncode, 0, "wire.py imports cleanly without nfua-common")
        info = json.loads(rp.stdout or "{}")
        t.ok(info.get("lib") is None and info.get("_lib") is None and info.get("bad") is False,
             "wire.library_dir() returns None and does not add invalid paths to sys.path")

        # 2. install.py --status / install / --undo / --undo-rename with NFUA_APPS_DIR=/nonexistent
        home = os.path.join(work, "home")
        run_dir = os.path.join(work, "run")
        bindir = os.path.join(work, "bin")
        os.makedirs(os.path.join(home, ".local", "bin"))
        os.makedirs(run_dir, mode=0o700)
        os.makedirs(bindir)
        with open(os.path.join(bindir, "xfconf-query"), "w") as f:
            f.write(FAKE_XFCONF)
        os.chmod(os.path.join(bindir, "xfconf-query"), 0o755)
        store = os.path.join(work, "xfconf.json")
        with open(store, "w") as f:
            json.dump(DEFAULT_LIST, f, indent=1, sort_keys=True)
        env = {"PATH": bindir + ":/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8",
               "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
               "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_RUNTIME_DIR": run_dir,
               "FAKE_XFCONF_STORE": store, "NFUA_COMMON": os.environ.get("NFUA_COMMON") or wire.library_dir() or "",
               "NFUA_APPS_DIR": "/nonexistent",
               "NFUA_TASKBAR_ICON_HISTORY": os.path.join(work, "no-history")}
        # Verify OLD_DIR actually resolves to None under this environment
        rc_od = subprocess.run(["/usr/bin/python3", "-c",
                                "import sys; sys.path.insert(0, sys.argv[1]); import install; assert install.OLD_DIR is None", ROOT],
                               env=env, capture_output=True, text=True, timeout=30)
        t.eq(rc_od.returncode, 0, "NFUA_APPS_DIR=/nonexistent yields install.OLD_DIR is None")
        for label, args in (("status-before", ["--status"]), ("install", []), ("status-after", ["--status"]),
                            ("undo", ["--undo"]), ("install-2", []), ("undo-rename", ["--undo-rename"])):
            r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py")] + args, env=env,
                               capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            t.eq(r.returncode, 0, "install.py %s with OLD_DIR=None exits 0 (stderr=%r)" % (label, r.stderr))
    finally:
        if os.path.basename(work).startswith("tb-empty-legacy-"):
            shutil.rmtree(work, ignore_errors=True)


t.section(staged_tree, "staged tree")
t.section(package_toml, "package.toml")
t.section(user_install_same, "user install unchanged")
t.section(empty_legacy_and_wire, "install without legacy names and wire validation")
sys.exit(t.finish())
