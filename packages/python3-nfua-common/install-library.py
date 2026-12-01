#!/usr/bin/python3
"""Installs the library's commands in ~/.local/bin (rebrand phase 4, 0.2.26: the new names):
  nfua-common        version, folder, tests (python3 -m nfua_common)
  nfua-fonts         shell-wide font smoothing; the launcher sets NFUA_FONTS_LAUNCHER=1, without which the
                     command refuses to change the real session (0.1.22)
  nfua-scale-signin  the sign-in step of the shell-wide scale (NFUA_SCALE_LAUNCHER=1, 0.1.23)
No old names are installed any more (0.2.31, rebrand wave 2c); legacy command names
are removed when they are still the files this installer wrote (REMOVED). The installer's own
record moves from the legacy config folder to ~/.config/nfua/common (paths.migrate, once); the old folder
is then renamed to <legacy>.migrated-<date> (paths.retire) and put back by --undo.
Apps do NOT need any of this: they find the library by its folder (README.md, "Finding the library").

    python3 install-library.py            install
    python3 install-library.py --status   what is installed
    python3 install-library.py --undo     remove exactly what was installed
    python3 install-library.py --system --destdir DIR
                                          packaging only (NFUA OS M3, contract K1, 0.2.43): the
                                          python3-nfua-common layout under DIR and nothing else:
                                          nfua_common -> DIR/usr/lib/python3/dist-packages/nfua_common
                                          (no tests, *.md, data/legacy-names.txt, data/brand-banned.txt) and the same three
                                          commands in DIR/usr/bin, running the installed module

0.2.32 (H-31): this file was `install.py` until 0.2.31. The library's folder is on every app's
sys.path, so an app's `import install` loaded THIS file instead of its own installer. The hyphen
makes the name unimportable; nothing importable named `install` may sit at the library's root.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_common.installer import Installer, main_flags  # noqa: E402
from nfua_common import legacy  # noqa: E402

CONFIG_APP = "common"                         # ~/.config/nfua/common
_OLD_FOLDER = (legacy.old("folder", "nfua-common") or [""])[0]
OLD_CONFIG = ("~/.config/" + _OLD_FOLDER) if _OLD_FOLDER else ""
COMMANDS = (                                   # (command, module, launcher mark)
    ("nfua-common", "nfua_common", None),
    ("nfua-fonts", "nfua_common.fonts", "NFUA_FONTS_LAUNCHER=1"),
    ("nfua-scale-signin", "nfua_common.signin", "NFUA_SCALE_LAUNCHER=1"),
)
KEPT = ()                                      # (old command, new command, its caller): none since 0.2.31
                                               # (wave 2c: ~/.xsessionrc, Settings, System Properties use the new)
REMOVED = tuple(o for cmd, _m, _k in COMMANDS for o in legacy.old("name", cmd)[:1])


def argv(module, mark):
    return ["/usr/bin/env", "PYTHONPATH=" + HERE] + ([mark] if mark else []) + ["/usr/bin/python3", "-m", module]


# ------------------------------------------------------------------ packaging (NFUA OS M3, contract K1, 0.2.43)
SYS_PACKAGE_DIR = "/usr/lib/python3/dist-packages/nfua_common"   # on python3's own path: no PYTHONPATH needed
# the rename's table of pre-rebrand names and the brand-check word list stay out of the runtime
# package (staged into nfua-shell-dev instead)
SYS_SKIP = ("./data/legacy-names.txt", "./data/brand-banned.txt")


def system_argv(module, mark):
    """The packaged command: the same module and launcher mark as the user install, from the installed
    package. -P: the folder the command is started in is not put on sys.path (a nfua_common folder
    there would be imported instead of the package)."""
    return (["/usr/bin/env", mark] if mark else []) + ["/usr/bin/python3", "-P", "-m", module]


def system(st):
    """`install-library.py --system --destdir DIR`: python3-nfua-common's layout under DIR."""
    st.code(source=os.path.join(HERE, "nfua_common"), dest=SYS_PACKAGE_DIR, extra_skip=SYS_SKIP)
    for cmd, module, mark in COMMANDS:
        st.launcher(cmd, argv=system_argv(module, mark))
    return 0


def installer(quiet=False):
    from nfua_common import paths
    if OLD_CONFIG:
        paths.migrate(CONFIG_APP, OLD_CONFIG)  # the old record, copied once (undo knows the old launchers)
    return Installer("nfua-common", here=HERE, quiet=quiet,
                     state_file=paths.config_dir(CONFIG_APP, "install-state.json"))


def install():
    from nfua_common import paths
    ins = installer()
    by_new = {}
    for cmd, module, mark in COMMANDS:
        ins.launcher(cmd, argv(module, mark))
        by_new[cmd] = (module, mark)
    for old, new, _caller in KEPT:
        ins.launcher(old, argv(*by_new[new]))
    for old in REMOVED:
        p = ins.bin(old)
        rec = ins.state["files"].get(p)
        if rec is not None and os.path.lexists(p) and ins._is_ours(p, rec):
            os.unlink(p)                       # only a file this installer wrote and nobody changed
            ins.say("removed", p)
    ins.finish()
    if OLD_CONFIG:
        retired = paths.retire(CONFIG_APP, OLD_CONFIG)
        if retired:
            ins.say("old record folder renamed:", retired)
    return 0


def undo():
    from nfua_common import paths
    ok = installer().undo()
    if OLD_CONFIG:
        back = paths.unretire(OLD_CONFIG)
        if back:
            print("restored", back)
    return 0 if ok else 1


def status():
    rows = installer(quiet=True).status()
    for path, state in rows:
        print("%-10s %s" % (state, path))
    if not rows:
        print("not installed")
    for old, new, caller in KEPT:
        print("kept       %s (old name of %s; called by %s)" % (old, new, caller))
    return 0


if __name__ == "__main__":
    sys.exit(main_flags(sys.argv[1:], install, undo, status, usage=__doc__.strip(), system=system, app="nfua-common"))
