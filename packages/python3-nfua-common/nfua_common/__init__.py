"""Shared plumbing of the NFUA OS shell apps (<apps>/nfua-*).

Importing this package loads nothing but this file: every module is independent and is imported
by name (`from nfua_common import instance`). Toolkit-neutral modules sit at the top level and
import only the standard library; PyQt6 code is in `nfua_common.qt`, GTK 3 code in
`nfua_common.gtk`, test helpers in `nfua_common.testing`.

How an app finds the package (the ONE way, see README.md "Finding the library"):

    import os, pwd, sys
    sys.path.insert(0, os.environ.get("NFUA_COMMON") or
                    os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "<apps>", "nfua-common"))
"""

__version__ = "0.2.52"
API = 1          # raised only when an existing call changes meaning; apps may check `require()`


def require(api=1, version=None):
    """Fail with one clear line when the library is older than the app needs."""
    if api > API or (version and _tuple(version) > _tuple(__version__)):
        raise SystemExit("nfua_common %s (API %d) is too old: this app needs API %d%s. "
                         "Update the nfua-common library." %
                         (__version__, API, api, " / version " + version if version else ""))
    return __version__


def _tuple(v):
    return tuple(int(p) for p in v.split(".") if p.isdigit())
