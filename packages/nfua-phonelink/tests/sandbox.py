"""A throwaway world for one test process: work folder, HOME, fence, and the real state to compare.

The real Phone Link folder (`~/.config/nfua/phonelink` of the account, from the password
database) is fingerprinted before and after; a test fails when it changed.
"""
import hashlib
import os
import pwd
import shutil
import tempfile

PREFIX = "nfua-run-phonelink-"


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def real_paths():
    h = real_home()
    return [os.path.join(h, ".config", "nfua", "phonelink"), os.path.join(h, ".local", "share", "nfua", "phonelink")]


def fingerprint(paths=None):
    out = {}
    for p in paths or real_paths():
        if not os.path.exists(p):
            out[p] = None
            continue
        h = hashlib.sha256()
        for root, dirs, files in os.walk(p):
            dirs.sort()
            for f in sorted(files):
                fp = os.path.join(root, f)
                try:
                    st = os.lstat(fp)
                    h.update(("%s %d %d\n" % (os.path.relpath(fp, p), st.st_size, st.st_mtime_ns)).encode())
                except OSError:
                    pass
        out[p] = h.hexdigest()
    return out


class World:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix=PREFIX, dir="/tmp")
        self.home = os.path.join(self.root, "home")
        self.config = os.path.join(self.home, ".config", "nfua", "phonelink")
        self.downloads = os.path.join(self.home, "Downloads")
        os.makedirs(self.downloads)

    def apply(self):
        from nfua_common import automation
        for k in [k for k in os.environ if automation.is_marker(k) or k.startswith(("NFUA_PHONELINK_", "XDG_"))]:
            del os.environ[k]
        os.environ.update({
            "HOME": self.home,
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
            "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
            "XDG_CACHE_HOME": os.path.join(self.home, ".cache"),
            "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"),
            "NFUA_PHONELINK_TEST": "1",
            "NFUA_PHONELINK_FENCE": self.root,
        })
        return self

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def remove(self):
        real = os.path.realpath(self.root)
        if os.path.basename(real).startswith(PREFIX) and os.path.dirname(real) == "/tmp":
            shutil.rmtree(real, ignore_errors=True)
