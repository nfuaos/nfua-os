"""A fenced fake world for the tests: a home of 'jdoe' with sample files, a stand-in USB drive
(mountinfo + by-uuid links), stand-ins for systemctl and notify-send that only log, Game Mode /
power stand-ins. Every write of the program is fenced into this folder ($NFUA_BACKUP_FENCE).

The real files this program could touch are fingerprinted before and checked after (real_check)."""
import hashlib
import os
import pwd
import shutil
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
REAL_FILES = [os.path.join(REAL_HOME, ".config", "nfua", "backup"),
              os.path.join(REAL_HOME, ".local", "state", "nfua", "backup"),
              os.path.join(REAL_HOME, ".config", "systemd", "user", "nfua-backup.service"),
              os.path.join(REAL_HOME, ".config", "systemd", "user", "nfua-backup.timer"),
              os.path.join(REAL_HOME, ".config", "systemd", "user", "nfua-backup.timer.d")]
UUID = "0A1B-2C3D"


def fingerprint(paths=REAL_FILES):
    out = {}
    for p in paths:
        if os.path.isdir(p):
            for r, _d, fs in os.walk(p):
                for f in fs:
                    q = os.path.join(r, f)
                    try:
                        with open(q, "rb") as fh:
                            out[q] = hashlib.sha1(fh.read()).hexdigest()
                    except OSError:
                        out[q] = "?"
        elif os.path.lexists(p):
            with open(p, "rb") as fh:
                out[p] = hashlib.sha1(fh.read()).hexdigest()
        else:
            out[p] = None
    return out


def write(p, text, mtime=None):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    if mtime:
        os.utime(p, (mtime, mtime))


class World:
    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="nfua-backup-test-"))
        r = self.root
        self.home = os.path.join(r, "home", "jdoe")
        self.usb = os.path.join(r, "media", "jdoe", "STICK")
        self.dev = os.path.join(r, "dev", "sdz1")
        self.log = os.path.join(r, "calls.log")
        for d in (self.home, self.usb, os.path.join(r, "dev", "by-uuid"), os.path.join(r, "dev", "by-label"),
                  os.path.join(r, "bin"), os.path.join(r, "sys"), os.path.join(r, "run")):
            os.makedirs(d, exist_ok=True)
        os.chmod(os.path.join(r, "run"), 0o700)
        write(self.dev, "")
        write(os.path.join(r, "dev", "rootdisk"), "")
        os.symlink(self.dev, os.path.join(r, "dev", "by-uuid", UUID))
        os.symlink(self.dev, os.path.join(r, "dev", "by-label", "STICK"))
        self.mount(True)
        for name in ("systemctl", "notify-send"):
            p = os.path.join(r, "bin", name)
            write(p, '#!/bin/sh\necho "%s $*" >> "%s"\nexit 0\n' % (name, self.log))
            os.chmod(p, 0o755)
        self.secrets = os.path.join(r, "keyring.json")
        p = os.path.join(r, "bin", "secret-tool")
        write(p, """#!/usr/bin/env python3
# stand-in for secret-tool: one JSON file in the test folder, never the real keyring
import json, os, sys
f = %r
try:
    d = json.load(open(f))
except (OSError, ValueError):
    d = {}
a = sys.argv[1:]
cmd, rest = a[0], a[1:]
if cmd == "store":
    i = rest.index("--label"); rest = rest[:i] + rest[i + 2:]
key = "|".join(rest)
open(%r, "a").write("secret-tool %%s %%s\\n" %% (cmd, key))
if cmd == "store":
    d[key] = sys.stdin.read(); json.dump(d, open(f, "w")); sys.exit(0)
if cmd == "lookup":
    if key in d:
        sys.stdout.write(d[key]); sys.exit(0)
    sys.exit(1)
if cmd == "clear":
    d.pop(key, None); json.dump(d, open(f, "w")); sys.exit(0)
sys.exit(2)
""" % (self.secrets, self.log))
        os.chmod(p, 0o755)
        h = self.home
        write(os.path.join(h, "Documents", "report.txt"), "quarterly numbers\n", 1700000000)
        write(os.path.join(h, "Documents", "notes", "todo.md"), "- milk\n", 1700000000)
        write(os.path.join(h, "Documents", "big.bin"), "x" * 200000, 1700000000)
        write(os.path.join(h, "Pictures", "cat.png"), "PNG...", 1700000000)
        os.symlink("report.txt", os.path.join(h, "Documents", "latest-report"))
        write(os.path.join(h, ".config", "nfua", "taskbar", "settings.json"), '{"size": 40}\n', 1700000000)
        write(os.path.join(h, ".config", "someapp", "Cache", "blob"), "cache", 1700000000)
        write(os.path.join(h, ".bashrc"), "alias ll='ls -l'\n", 1700000000)
        write(os.path.join(h, ".cache", "junk"), "junk")
        write(os.path.join(h, "Documents", "proj", "node_modules", "dep.js"), "dep")
        write(os.path.join(h, "Documents", "secret.txt"), "locked")
        os.chmod(os.path.join(h, "Documents", "secret.txt"), 0)
        self.outside = os.path.join(r, "srv", "data")
        write(os.path.join(self.outside, "db.txt"), "rows\n", 1700000000)

    def mount(self, usb=True, fstype="ext4"):
        r = self.root
        lines = ["20 1 8:1 / / rw,relatime shared:1 - ext4 %s rw" % os.path.join(r, "dev", "rootdisk")]
        if usb:
            lines.append("40 20 8:33 / %s rw,relatime shared:9 - %s %s rw" % (self.usb, fstype, self.dev))
        write(os.path.join(r, "mountinfo"), "\n".join(lines) + "\n")

    def env(self, **more):
        from nfua_common import automation
        r = self.root
        e = {k: v for k, v in os.environ.items()
             if not automation.is_marker(k) and not k.startswith(("NFUA_BACKUP_", "XDG_"))}
        e.update(HOME=self.home, USER="jdoe", XDG_CONFIG_HOME=os.path.join(self.home, ".config"),
                 XDG_STATE_HOME=os.path.join(self.home, ".local", "state"),
                 XDG_DATA_HOME=os.path.join(self.home, ".local", "share"),
                 XDG_CACHE_HOME=os.path.join(self.home, ".cache"), XDG_RUNTIME_DIR=os.path.join(r, "run"),
                 NFUA_BACKUP_TEST="1", NFUA_BACKUP_FENCE=r, NFUA_BACKUP_HOST="testpc",
                 NFUA_BACKUP_MOUNTINFO=os.path.join(r, "mountinfo"),
                 NFUA_BACKUP_BYUUID=os.path.join(r, "dev", "by-uuid"),
                 NFUA_BACKUP_BYLABEL=os.path.join(r, "dev", "by-label"),
                 NFUA_BACKUP_SYSTEMCTL=os.path.join(r, "bin", "systemctl"),
                 NFUA_BACKUP_NOTIFY=os.path.join(r, "bin", "notify-send"),
                 NFUA_BACKUP_SECRET_TOOL=os.path.join(r, "bin", "secret-tool"),
                 NFUA_BACKUP_GAMEMODE="off", NFUA_BACKUP_POWER_PROFILE="balanced",
                 NFUA_BACKUP_SYSFS=os.path.join(r, "sys"), TMPDIR=r)
        e.update({k: str(v) for k, v in more.items()})
        return e

    def apply(self, **more):
        """Use this world in the test process itself."""
        from nfua_common import automation
        for k in [k for k in os.environ if automation.is_marker(k) or k.startswith("NFUA_BACKUP_")]:
            del os.environ[k]
        os.environ.update(self.env(**more))

    def calls(self):
        try:
            with open(self.log) as f:
                return f.read()
        except OSError:
            return ""

    def close(self):
        def fix(func, p, _e):
            try:
                os.chmod(os.path.dirname(p), 0o700)
                os.chmod(p, stat.S_IRWXU)
                func(p)
            except OSError:
                pass
        if self.root.startswith(os.path.realpath(tempfile.gettempdir()) + "/nfua-backup-test-") or \
                "/nfua-backup-test-" in self.root:
            shutil.rmtree(self.root, onexc=fix)
