#!/usr/bin/python3
"""nfua-shell's installer: the staged system install for packaging only (contract K1 of NFUA OS M3).

    install.py --system --destdir DIR                          package nfua-shell (the command)
    install.py --system --destdir DIR --package nfua-shell-dev the test harness (never on the ISO)
    install.py --status                                        what this installer does (JSON, read only)

The split (M3 plan 2.1):
  * nfua-shell      /usr/lib/nfua/nfua-shell/ with the command and the modules --status, --restart,
                    --doctor, --units, --copyright and --brand-check need (SHELL_FILES), and the wrapper
                    /usr/bin/nfua-shell. `nfua-shell --test` there says the harness is not installed.
  * nfua-shell-dev  the test harness into the same folder: tests/, tools/ (the sudo shim tools/test-sudo,
                    the scale audit, the slots demo), profiles.py and the old-name table the harness
                    still reads. A developer package: never in the image (it carries tests/, which the
                    image's gate refuses).
Not in either: README.md, LICENSE (the pipeline writes /usr/share/doc/<pkg>/copyright from it),
packaging*/, this file, the old-name link win10shell.py and the folder's nfua-shell link.

There is no user install: on a development PC the command is the link ~/.local/bin/nfua-shell to
nfua_shell.py in the live folder (the coordinator makes it). Plain `install.py` and `--undo` say so.
Staging writes only under DIR (the library's installer.Stage refuses anything else), needs no root,
no network, and never touches HOME, /usr or /etc.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)


def _library():
    """The library checkout to import (the wire.py order): $NFUA_COMMON, the nfua-common folder beside
    this one, else the installed python3-nfua-common."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            return d
    return None


_LIB_DIR = _library()
from nfua_common import installer  # noqa: E402

import licences  # noqa: E402
import snapshot  # noqa: E402

APP_DIR = "/usr/lib/nfua/nfua-shell"
BRAND_RULES_DEST = os.path.join(APP_DIR, "dev", "brand-banned.txt")
PACKAGES = ("nfua-shell", "nfua-shell-dev")
# package nfua-shell: the command and what it imports (apps.toml `not_shipped` of the shell = the rest)
SHELL_FILES = ("nfua_shell.py", "snapshot.py", "units.py", "licences.py", "apps.toml", "units.toml")
# never packaged (repo files only)
REPO_ONLY = ("install.py", "win10shell.py", "nfua-shell")
HARNESS_ROOT_FILES = ("profiles.py", "legacy-names.txt")
HARNESS_DIRS = ("tests/", "tools/")


def _brand_rules_src():
    """Path to <nfua-common>/nfua_common/data/brand-banned.txt for nfua-shell-dev, or None."""
    cands = (
        _LIB_DIR,
        os.environ.get("NFUA_COMMON"),
        os.path.join(os.path.dirname(HERE), "nfua-common"),
        os.path.join(snapshot.apps_root(HERE), "nfua-common"),
    )
    for d in cands:
        if not d:
            continue
        p = os.path.join(os.path.abspath(os.path.expanduser(d)), "nfua_common", "data", "brand-banned.txt")
        if os.path.isfile(p):
            return p
    return None


def repo_files():
    """The repo's files: tracked ones of a git work tree, or every file of an exported tree."""
    return licences.repo_files(HERE)


def plan(package, require_rules=False):
    """[(source path relative to HERE or absolute, installed path, mode)] of PACKAGE."""
    files = repo_files()
    if package == "nfua-shell":
        picked = [f for f in SHELL_FILES if f in files]
        missing = sorted(set(SHELL_FILES) - set(picked))
        if missing:
            raise SystemExit("nfua-shell install --system: missing in the source: %s" % ", ".join(missing))
    else:
        picked = [f for f in files if f in HARNESS_ROOT_FILES or f.startswith(HARNESS_DIRS)]
        picked = [f for f in picked if "/__pycache__/" not in "/" + f and not f.endswith((".pyc", ".pyo", ".md"))]
    out = []
    for rel in picked:
        src = os.path.join(HERE, rel)
        if os.path.islink(src) or not os.path.isfile(src):
            continue
        out.append((rel, os.path.join(APP_DIR, rel), 0o755 if os.access(src, os.X_OK) else 0o644))
    if package == "nfua-shell-dev":
        rules = _brand_rules_src()
        if rules:
            out.append((rules, BRAND_RULES_DEST, 0o644))
        elif require_rules:
            raise SystemExit("nfua-shell-dev install --system: missing nfua_common/data/brand-banned.txt (set NFUA_COMMON)")
    return out


def stage_for(package):
    def system(st):
        for rel, dest, mode in plan(package, require_rules=True):
            src = rel if os.path.isabs(rel) else os.path.join(HERE, rel)
            st.file(dest, src, mode)
        if package == "nfua-shell":
            st.launcher("nfua-shell", argv=["/usr/bin/python3", APP_DIR + "/nfua_shell.py"])
        return 0
    return system


def status():
    print(json.dumps({"user_install": None,
                      "why": "no user install: ~/.local/bin/nfua-shell is a link to nfua_shell.py (made by the coordinator)",
                      "system": "install.py --system --destdir DIR [--package %s]" % "|".join(PACKAGES),
                      "packages": {p: len(plan(p)) for p in PACKAGES}}, indent=1))
    return 0


def no_user_install():
    print("nfua-shell has no user install: ~/.local/bin/nfua-shell is a link to nfua_shell.py.\n"
          "Packaging: install.py --system --destdir DIR [--package %s]" % "|".join(PACKAGES), file=sys.stderr)
    return 2


def main(argv):
    argv = list(argv)
    package = "nfua-shell"
    for i, a in enumerate(list(argv)):
        if a == "--package" and i + 1 < len(argv):
            package = argv[i + 1]
            del argv[i:i + 2]
            break
        if a.startswith("--package="):
            package = a.split("=", 1)[1]
            del argv[i]
            break
    if package not in PACKAGES:
        print("install.py: --package is one of %s, not %r" % (", ".join(PACKAGES), package), file=sys.stderr)
        return 2
    if package != "nfua-shell" and "--system" not in argv:
        print("install.py: --package goes with --system --destdir DIR", file=sys.stderr)
        return 2
    return installer.main_flags(argv, no_user_install, no_user_install, status, system=stage_for(package), app=package)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
