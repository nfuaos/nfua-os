"""The NFUA OS update channel (client side). NFUA OS ships as signed .debs in its own apt repository
(Release Origin "NFUA OS", key in /usr/share/keyrings/nfuaos-archive-keyring.gpg or symlink
/usr/share/keyrings/nfuaos.gpg, /etc/apt/sources.list.d/nfuaos.sources):
its updates then go through the same engine (check, install, undo, automatic runs, hooks) and apt checks the
signatures. This module only says what the "NFUA OS" section of the page shows.

A development install (the shell run from a git checkout, as on the PC the project is built on) is updated by
the coordinator: read only here, and never touched by App Installer.
"""

import os
import subprocess

from nfua_common import paths
from nfua_install import names

DEV_WORDS = "Development install: updated by the coordinator"
NONE_WORDS = "No NFUA releases published yet"
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def root():
    return paths.test_env("NFUA_INSTALL_ROOT")


def dev_install():
    v = paths.test_env("NFUA_INSTALL_DEV_INSTALL")
    if v in ("0", "1"):
        return v == "1"
    return os.path.exists(os.path.join(HERE, ".git"))


def release_version():
    """The installed NFUA OS version: the release package's, else /etc/nfua-release's VERSION=, else None."""
    try:
        r = subprocess.run(["dpkg-query", "-W", "-f", "${Version}\\t${db:Status-Status}\\n", names.NFUA_RELEASE_PACKAGE],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30)
        for line in r.stdout.splitlines():
            ver, _t, st = line.partition("\t")
            if st == "installed" and ver:
                return ver
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        with open(root() + "/etc/nfua-release", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VERSION="):
                    return line.split("=", 1)[1].strip().strip('"') or None
    except OSError:
        pass
    return None


def repo_state():
    """{"configured": the sources file exists, "signed": it names an NFUA keyring and the key is there}."""
    src = root() + names.NFUA_SOURCES
    try:
        with open(src, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return {"configured": False, "signed": False}
    signed_by = set()
    for line in text.splitlines():
        if line.strip().startswith("Signed-By:"):
            val = line.split(":", 1)[1]
            for part in val.replace(",", " ").split():
                signed_by.add(part.strip())
    signed = any(kr in signed_by and os.path.isfile(root() + kr) for kr in names.NFUA_KEYRINGS)
    return {"configured": True, "signed": signed}


def _git_version():
    try:
        r = subprocess.run(["git", "-C", HERE, "log", "-1", "--format=%h %cs"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, timeout=10)
        return r.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def info():
    """The NFUA OS section without its updates: {"id", "name", "version", "message", "dev_install",
    "read_only", "repo": {...}}."""
    dev = dev_install()
    repo = repo_state()
    if dev:
        g = _git_version()
        return {"id": "nfua", "name": "NFUA OS", "version": "development" + (" (%s)" % g if g else ""),
                "message": DEV_WORDS, "dev_install": True, "read_only": True, "repo": repo}
    ver = release_version()
    if not repo["configured"]:
        msg = NONE_WORDS
    elif not repo["signed"]:
        msg = "The NFUA OS repository is set up without its signing key; its updates are not offered"
    else:
        msg = ""
    return {"id": "nfua", "name": "NFUA OS", "version": ver or "not installed from packages", "message": msg,
            "dev_install": False, "read_only": False, "repo": repo}
