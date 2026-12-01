"""Where things are. Every file a build writes is under build_dir()."""
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(REPO, "config")
ARCHIVE_KEYRING = "/usr/share/keyrings/ubuntu-archive-keyring.gpg"


class PathError(Exception):
    pass


def build_dir():
    """$NFUA_ISO_BUILD (tests) or <repo>/build (a link to a cache folder). It must exist."""
    b = os.environ.get("NFUA_ISO_BUILD") or os.path.join(REPO, "build")
    real = os.path.realpath(b)
    home = os.path.realpath(os.path.expanduser("~"))
    if real in ("/", home) or not os.path.isdir(real):
        raise PathError("build folder missing or unsafe: %s (make it a folder or a link to one)" % b)
    if " " in real:
        raise PathError("build folder path must not contain spaces: %s" % real)
    return real


def sub(*parts):
    """A folder or file under the build folder (folders are made)."""
    p = os.path.join(build_dir(), *parts)
    inside(p)
    return p


def folder(*parts):
    p = sub(*parts)
    os.makedirs(p, exist_ok=True)
    return p


def inside(path):
    """Raise unless PATH is inside the build folder."""
    b = build_dir()
    real = os.path.realpath(path)
    if real != b and not real.startswith(b + os.sep):
        raise PathError("refusing to write outside the build folder: %s" % path)
    return real
