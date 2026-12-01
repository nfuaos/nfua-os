"""A fake world for the tests, built inside the test's own folder (never the real home or system):

    fx = fixture.build(folder)      # fx.home, fx.root, fx.proc, fx.decoys (paths that must survive)
    ctx = fx.ctx()                  # a Ctx on it, with the stand-in commands on PATH

Layout (all under `folder`):
    root/                       stand-in for "/": tmp, var/tmp, var/crash, var/cache/apt/archives,
                                var/log/journal, var/lib/systemd/coredump, var/lib/snapd/snaps, dev/disk/by-label
    root/home/jdoe              the fake HOME, with planted files for every user category and decoys
                                (Desktop, Documents, a project folder, a music folder, a git repo in .cache)
    proc/                       stand-in /proc: self/mountinfo, and one live pid (this process)
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
# Restore points as the nfua-restore stand-in reports them (newest first; the oldest is pinned)
RESTORE = {"enabled": True, "used_bytes": 3 * 1024 ** 3, "points": [
    {"id": "20261120-090000", "time": 1795165200, "description": "Before installing gimp", "type": "install",
     "pinned": False},
    {"id": "20261119-090000", "time": 1795078800, "description": "Weekly point", "type": "scheduled",
     "pinned": False},
    {"id": "20261110-090000", "time": 1794301200, "description": "Before the driver update", "type": "driver",
     "pinned": True}]}
STANDINS = os.path.join(HERE, "standins")
DAY = 86400
OLD = 30 * DAY


def put(path, size=1000, age=0, data=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if data is not None else b"x" * size)
    if age:
        t = time.time() - age
        os.utime(path, (t, t))
    return path


def age_dir(path, age):
    t = time.time() - age
    os.utime(path, (t, t))


class World:
    def __init__(self, folder):
        self.folder = os.path.realpath(folder)
        self.root = os.path.join(self.folder, "root")
        self.home = os.path.join(self.root, "home", "jdoe")
        self.proc = os.path.join(self.folder, "proc")
        self.log = os.path.join(self.folder, "standin-calls.jsonl")
        self.decoys = []

    def env(self, **extra):
        from nfua_common import automation
        e = {k: v for k, v in os.environ.items()
             if not automation.is_marker(k) and not k.startswith(("XDG_CACHE", "XDG_DATA_HOME",
                                                                   "XDG_STATE", "XDG_CONFIG_HOME"))}
        e.update(HOME=self.home, NFUA_CLEANUP_ROOT=self.root, NFUA_CLEANUP_PROC=self.proc,
                 NFUA_CLEANUP_UNAME="6.8.0-50-generic",
                 NFUA_CLEANUP_SYSTEMCTL=os.path.join(STANDINS, "systemctl"),
                 STANDIN_LOG=self.log,
                 PATH=STANDINS + ":" + os.environ.get("PATH", "/usr/bin:/bin"))
        e.update(extra)
        return e

    def ctx(self, **kw):
        sys.path.insert(0, REPO)
        from nfua_cleanup import base
        env = self.env()
        kw.setdefault("env", env)

        def run(argv, timeout=120):
            import subprocess
            p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=timeout)
            return p.returncode, p.stdout, p.stderr
        kw.setdefault("run", run)
        return base.Ctx(home=self.home, root=self.root, proc=self.proc, **kw)

    def calls(self):
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def decoy(self, path, size=777):
        self.decoys.append(put(path, size))
        return path

    def decoys_intact(self):
        return [d for d in self.decoys if not os.path.isfile(d) or os.path.getsize(d) != 777]


def build(folder):
    w = World(folder)
    h, r = w.home, w.root
    # --- decoys: must survive every test
    for p in ("Desktop/notes.txt", "Documents/report.odt", "Claude/project/main.py", "superMPV/config.lua",
              "Music/song.flac", "Downloads/file.iso", ".config/app/settings.json", ".ssh/id_test",
              ".local/share/keyrings/login.keyring"):
        w.decoy(os.path.join(h, p))
    w.decoy(os.path.join(r, "etc/fstab"))
    w.decoy(os.path.join(r, "run/media/jdoe/BACKUP/backup.tar"))
    # --- user categories
    tr = os.path.join(h, ".local/share/Trash")
    put(os.path.join(tr, "files/old photo.jpg"), 5000)
    put(os.path.join(tr, "info/old photo.jpg.trashinfo"),
        data=b"[Trash Info]\nPath=/home/jdoe/Pictures/old%20photo.jpg\nDeletionDate=2026-01-02T03:04:05\n")
    put(os.path.join(tr, "files/folder/inner.txt"), 3000)
    put(os.path.join(tr, "info/folder.trashinfo"),
        data=b"[Trash Info]\nPath=/home/jdoe/folder\nDeletionDate=2026-01-03T00:00:00\n")
    put(os.path.join(h, ".cache/thumbnails/large/a.png"), 4000)
    put(os.path.join(h, ".cache/thumbnails/normal/b.png"), 2000)
    put(os.path.join(r, "tmp/old-mine.txt"), 1500, age=OLD)
    put(os.path.join(r, "tmp/new-mine.txt"), 1500)
    put(os.path.join(r, "tmp/olddir/inside.bin"), 2500, age=OLD)
    age_dir(os.path.join(r, "tmp/olddir"), OLD)
    put(os.path.join(r, "var/tmp/old2.txt"), 900, age=OLD)
    os.makedirs(os.path.join(r, "tmp/.X11-unix"), exist_ok=True)
    put(os.path.join(r, "tmp/.X11-unix/X0"), 10, age=OLD)
    put(os.path.join(h, ".cache/pip/http/1/a.whl"), 7000)
    put(os.path.join(h, ".npm/_cacache/content-v2/x"), 3000)
    w.decoy(os.path.join(h, ".npm/_logs/keep.log"))       # .npm outside _cacache is not a root
    put(os.path.join(h, ".cache/fontconfig/x.cache-9"), 800)
    put(os.path.join(h, ".cache/mesa_shader_cache/index"), 6000)
    put(os.path.join(h, ".nv/GLCache/abc/def"), 2000)
    put(os.path.join(h, ".cache/google-chrome/Default/Cache/Cache_Data/data_1"), 9000)
    put(os.path.join(h, ".cache/chromium/Default/Cache/f_000001"), 4000)
    os.makedirs(os.path.join(h, ".config/google-chrome"), exist_ok=True)
    os.makedirs(os.path.join(h, ".config/chromium"), exist_ok=True)
    os.symlink("jdoe-pc-%d" % os.getpid(), os.path.join(h, ".config/chromium/SingletonLock"))   # running
    os.symlink("jdoe-pc-999999", os.path.join(h, ".config/google-chrome/SingletonLock"))         # stale
    put(os.path.join(h, ".cache/mozilla/firefox/abcd.default/cache2/entries/E1"), 3000)
    os.makedirs(os.path.join(h, ".mozilla/firefox/abcd.default"), exist_ok=True)
    # a browser's own menu entry gives its shown name (one in the user's folder, one system-wide)
    os.makedirs(os.path.join(h, ".local/share/applications"), exist_ok=True)
    with open(os.path.join(h, ".local/share/applications/google-chrome.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Example Browser\nName[de]=Beispiel\nExec=x\n"
                "[Desktop Action new-window]\nName=New Window\n")
    os.makedirs(os.path.join(r, "usr/share/applications"), exist_ok=True)
    with open(os.path.join(r, "usr/share/applications/firefox.desktop"), "w") as f:
        f.write("[Desktop Action private]\nName=Private\n[Desktop Entry]\nName=Other Browser\nExec=y\n")
    put(os.path.join(r, "var/crash/_usr_bin_app.%d.crash" % os.getuid()), 4000, age=OLD)
    put(os.path.join(r, "var/crash/_usr_bin_new.%d.crash" % os.getuid()), 4000)
    put(os.path.join(h, ".local/state/nfua/taskbar/taskbar.log.1"), 1200, age=OLD)
    put(os.path.join(h, ".local/state/nfua/taskbar/taskbar.log"), 1200)
    w.decoy(os.path.join(h, ".local/state/nfua/taskbar/state.json"))
    # a git repository inside a cache root: that root is refused as a whole
    put(os.path.join(h, ".cache/yarn/.git/HEAD"), 40)
    put(os.path.join(h, ".cache/yarn/v6/pkg.tgz"), 5000)
    # links leading out of a root (never followed, never removed)
    os.symlink(os.path.join(h, "Desktop"), os.path.join(h, ".cache/thumbnails/to-desktop"))
    os.symlink(os.path.join(h, "Desktop/notes.txt"), os.path.join(h, ".cache/thumbnails/note-link"))
    os.symlink(os.path.join(h, ".cache/thumbnails/large/a.png"), os.path.join(h, ".cache/thumbnails/inner-link"))
    # --- system categories
    put(os.path.join(r, "var/cache/apt/archives/pkg_1.0_amd64.deb"), 20000)
    put(os.path.join(r, "var/cache/apt/archives/lib_2.0_amd64.deb"), 10000)
    put(os.path.join(r, "var/cache/apt/archives/lock"), 0)
    os.makedirs(os.path.join(r, "var/cache/apt/archives/partial"), exist_ok=True)
    for i, days in enumerate((45, 25, 15, 5)):
        put(os.path.join(r, "var/log/journal/abc/system@%d.journal" % i), 50000, age=days * DAY)
    put(os.path.join(r, "var/lib/systemd/coredump/core.app.1000.zst"), 30000)
    put(os.path.join(r, "var/crash/_usr_sbin_svc.0.crash"), 2000, age=OLD)
    put(os.path.join(r, "var/lib/snapd/snaps/core22_100.snap"), 40000)
    put(os.path.join(r, "var/lib/snapd/snaps/core22_120.snap"), 40000)
    put(os.path.join(r, "standin/restore.json"), data=json.dumps(RESTORE).encode())
    put(os.path.join(r, "standin/snaps.tsv"), data=b"core22\t100\tdisabled\ncore22\t120\t-\n")
    put(os.path.join(r, "standin/dpkg.tsv"), data=(
        "linux-image-6.8.0-40-generic\tinstall ok installed\t15000\n"
        "linux-modules-6.8.0-40-generic\tinstall ok installed\t100000\n"
        "linux-headers-6.8.0-40\tinstall ok installed\t80000\n"
        "linux-headers-6.8.0-40-generic\tinstall ok installed\t20000\n"
        "linux-image-6.8.0-45-generic\tinstall ok installed\t15000\n"
        "linux-modules-6.8.0-45-generic\tinstall ok installed\t100000\n"
        "linux-image-6.8.0-50-generic\tinstall ok installed\t15000\n"
        "linux-modules-6.8.0-50-generic\tinstall ok installed\t100000\n"
        "linux-image-6.8.0-30-generic\tdeinstall ok config-files\t15000\n"
        "linux-image-generic\tinstall ok installed\t13\n").encode())
    # --- drives and /proc
    os.makedirs(os.path.join(r, "dev/disk/by-label"), exist_ok=True)
    os.symlink("../../sda2", os.path.join(r, "dev/disk/by-label/Test\\x20System"))
    os.makedirs(os.path.join(r, "run/media/jdoe/NTFSDRIVE"), exist_ok=True)
    os.makedirs(os.path.join(w.proc, "self"), exist_ok=True)
    os.makedirs(os.path.join(w.proc, str(os.getpid())), exist_ok=True)
    with open(os.path.join(w.proc, "self", "mountinfo"), "w") as f:
        f.write("26 1 259:2 / / rw,relatime shared:1 - ext4 /dev/sda2 rw\n"
                "30 26 0:30 / /tmp rw shared:2 - tmpfs tmpfs rw\n"
                "40 26 0:40 / /run/media/jdoe/NTFSDRIVE rw - fuseblk /dev/sdb1 rw\n"
                "41 26 0:41 / /mnt/share rw - cifs //192.0.2.10/share rw\n"
                "42 26 7:1 / /snap/core22/100 ro - squashfs /dev/loop1 ro\n")
    return w
