"""The restore point engine. Standard library only: the root helper, the boot step and the apt hook run it as
root; tests run the very same code as the user on a fake root tree (Ctx(root=<folder>)).

ext4 and every other file system: rsync with hard links (RsyncEngine). A point is a copy of the system tree
in /var/lib/nfua-restore/snapshots/<id>/root (root only, 0700). The first point is a full copy; each later
one hard-links every file that did not change since the newest point (rsync --link-dest), so it only stores
changed files. rsync -x never leaves the root file system; excludes.LEFT_OUT leaves out personal folders,
caches, logs and the points themselves. A point is built under .partial-<id> and renamed into place only
when rsync finished: a half-made point is never listed and is removed at the next start.

btrfs root with an @ subvolume (BtrfsEngine): a read-only snapshot of @ in the top-level volume
(@nfua-restore/<id>), instant. Restoring renames the current @ to the undo point and makes a writable
snapshot of the chosen point the new @, then carries the kept paths over; it takes effect at the restart.

Space: a new point is refused when free space would fall under the floor (max(floor_gb, 2 % of the disk));
the oldest unpinned automatic points are pruned first. While rsync runs, a watchdog stops it the moment
free space reaches the floor, and the half-made point is removed: the disk is never filled.
"""

import ctypes
import errno
import fcntl
import glob
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time

from nfua_restore import config, excludes, names, packages

GB = 1024 ** 3
OK_RSYNC = (0, 24)                      # 24: files vanished while copying (a running system)
STATS = {"files": re.compile(r"^Number of files: ([\d,.]+)"),
         "total_bytes": re.compile(r"^Total file size: ([\d,.]+)"),
         "new_bytes": re.compile(r"^Total transferred file size: ([\d,.]+)"),
         "new_files": re.compile(r"^Number of regular files transferred: ([\d,.]+)")}
PERCENT = re.compile(r"\s(\d{1,3})%")
HARNESS_VARS = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST", "NFUA_TEST_NO_ROOT")
MARKERS = ("etc", "usr/bin", "var/lib/dpkg/status")      # a tree that lacks one is never restored
BTRFS_SUBVOL_INO = 256                  # the root folder of every btrfs subvolume has this inode number
ALLOWED_NESTED = frozenset(("var/lib/docker", "var/lib/containers", "var/lib/machines", "var/lib/portables"))
LOG_MAX_BYTES = 1024 * 1024             # cap changes.log at 1 MiB (+ one rotated .1 backup)
AT_FDCWD = -100
RENAME_EXCHANGE = 2
_SYS_RENAMEAT2 = {"x86_64": 316, "aarch64": 276, "riscv64": 276}


def _rename_exchange(path_a, path_b):
    """Atomically swap two existing paths via Linux renameat2(..., RENAME_EXCHANGE)."""
    libc = None
    for soname in ("libc.so.6", None):
        try:
            libc = ctypes.CDLL(soname, use_errno=True)
            break
        except OSError:
            continue
    if libc is None:
        raise OSError(errno.ENOSYS, "C library unavailable for renameat2")
    ba, bb = os.fsencode(path_a), os.fsencode(path_b)
    fn = getattr(libc, "renameat2", None)
    if fn is not None:
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        rc = fn(AT_FDCWD, ba, AT_FDCWD, bb, RENAME_EXCHANGE)
    else:
        arch = os.uname().machine
        sysno = _SYS_RENAMEAT2.get(arch)
        if sysno is None:
            raise OSError(errno.ENOSYS, "renameat2 syscall number unknown for %s" % arch)
        sc = libc.syscall
        sc.restype = ctypes.c_long
        rc = sc(ctypes.c_long(sysno), ctypes.c_int(AT_FDCWD), ctypes.c_char_p(ba),
                ctypes.c_int(AT_FDCWD), ctypes.c_char_p(bb), ctypes.c_uint(RENAME_EXCHANGE))
    if rc != 0:
        err = ctypes.get_errno() or errno.EINVAL
        raise OSError(err, os.strerror(err), path_a, None, path_b)


def has_separate_boot(ctx):
    """True when /boot is its own mount point (separate from /)."""
    return "/boot" in ctx.mount_points()


def _kernels_in_dir(boot_dir):
    try:
        names_ = os.listdir(boot_dir)
    except OSError:
        return []
    return sorted(m.group(1) for m in (packages.KERNEL_RE.fullmatch(n) for n in names_) if m)


def _has_modules_dep(tree, ver):
    return any(os.path.isfile(os.path.join(tree, sub, ver, "modules.dep"))
               for sub in ("usr/lib/modules", "lib/modules"))


def verify_boot_modules(ctx, target_tree, boot_archive, pid):
    """Verify kernel/module consistency before committing a restore when /boot is a separate mount."""
    if not has_separate_boot(ctx):
        return
    has_arch = bool(boot_archive and os.path.isdir(boot_archive))
    boot_dir = boot_archive if has_arch else ctx.p("/boot")
    kernels = _kernels_in_dir(boot_dir)
    if not kernels:
        return
    if not any(_has_modules_dep(target_tree, ver) for ver in kernels):
        src_desc = "archived /boot in restore point %s" % pid if has_arch else "separate /boot"
        raise Failure(
            "Refused",
            "%s kernel(s) (%s) have no matching modules.dep in restore point %s; "
            "restoring would leave the system unbootable" % (src_desc, ", ".join(kernels), pid),
        )


def _device_tag(spec):
    """Parse UUID=/PARTUUID=/LABEL=/PARTLABEL= or /dev/disk/by-* into (kind, value) or None."""
    s = spec.strip()
    for prefix, kind, lower in (
        ("UUID=", "uuid", True),
        ("PARTUUID=", "partuuid", True),
        ("LABEL=", "label", False),
        ("PARTLABEL=", "partlabel", False),
    ):
        if s.upper().startswith(prefix):
            val = s[len(prefix):].strip().strip('"').strip("'").replace("\\040", " ")
            return (kind, val.lower() if lower else val) if val else None
    for prefix, kind, lower in (
        ("/dev/disk/by-uuid/", "uuid", True),
        ("/dev/disk/by-partuuid/", "partuuid", True),
        ("/dev/disk/by-label/", "label", False),
        ("/dev/disk/by-partlabel/", "partlabel", False),
    ):
        if s.startswith(prefix):
            val = s[len(prefix):].strip()
            return (kind, val.lower() if lower else val) if val else None
    return None


def _blkid_devices(ctx):
    """Discover present block-device UUID/PARTUUID/LABEL/PARTLABEL tags via blkid and /dev/disk/by-*."""
    known = {"uuid": set(), "partuuid": set(), "label": set(), "partlabel": set()}
    probed = False
    try:
        r = ctx.run(["blkid", "-o", "export"], capture_output=True, text=True, timeout=15)
        if r.returncode in (0, 2):
            probed = r.returncode == 0
            for raw in (r.stdout or "").splitlines():
                line = raw.strip()
                if not line:
                    continue
                if "=" in line and ":" not in line.split("=", 1)[0]:
                    k, _, v = line.partition("=")
                    k_low = k.strip().lower()
                    if k_low in known and v.strip():
                        known[k_low].add(v.strip().lower() if k_low in ("uuid", "partuuid") else v.strip())
                else:
                    for tok in re.findall(r'\b(UUID|PARTUUID|LABEL|PARTLABEL)=("[^"]*"|\S+)', line):
                        k_low = tok[0].lower()
                        val = tok[1].strip('"')
                        if val:
                            known[k_low].add(val.lower() if k_low in ("uuid", "partuuid") else val)
    except (OSError, subprocess.SubprocessError):
        pass
    for sub, kind, lower in (
        ("by-uuid", "uuid", True),
        ("by-partuuid", "partuuid", True),
        ("by-label", "label", False),
        ("by-partlabel", "partlabel", False),
    ):
        d = ctx.p("/dev/disk/" + sub)
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        probed = True
        for name in entries:
            known[kind].add(name.lower() if lower else name)
    return known, probed or any(known.values())


def _table_entry(parts, kind):
    if kind == "fstab":
        if len(parts) < 4:
            return None
        key = ("swap",) if (parts[2] == "swap" or parts[1] == "swap") else ("mp", parts[1])
        opts = [o.strip() for o in parts[3].split(",") if o.strip()]
        return key, parts[0], parts[1], opts
    if len(parts) < 2:
        return None
    opts = [o.strip() for o in parts[3].split(",") if o.strip()] if len(parts) >= 4 else []
    return parts[0], parts[1], parts[0], opts


def _reconcile_table(target_text, host_text, known, kind):
    """Validate non-nofail UUID/PARTUUID/LABEL entries in target_text against blkid; preserve valid host lines."""
    host_valid = {}
    for line in (host_text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parsed = _table_entry(stripped.split(), kind)
        if not parsed:
            continue
        key, spec, _label, _opts = parsed
        tag = _device_tag(spec)
        if tag is None or tag[1] in known[tag[0]]:
            host_valid[key] = line
    out_lines = []
    changed = False
    preserved = []
    unresolved = []
    for line in (target_text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue
        parsed = _table_entry(stripped.split(), kind)
        if not parsed:
            out_lines.append(line)
            continue
        key, spec, label, opts = parsed
        if "nofail" in opts or "noauto" in opts:
            out_lines.append(line)
            continue
        tag = _device_tag(spec)
        if tag is not None and tag[1] not in known[tag[0]]:
            if key in host_valid:
                out_lines.append(host_valid[key])
                changed = True
                preserved.append("%s %s (%s)" % (kind, label, spec))
            else:
                unresolved.append("%s %s (%s)" % (kind, label, spec))
                out_lines.append(line)
        else:
            out_lines.append(line)
    trailing = "\n" if (target_text or "").endswith("\n") and out_lines else ""
    return ("\n".join(out_lines) + trailing if changed else None), preserved, unresolved


def reconcile_boot_tables(ctx, target_tree, host_tree, pid):
    """Validate target /etc/fstab and /etc/crypttab against active blkid devices; preserve working host UUIDs
    for stale non-nofail entries, or raise Failure('Refused', ...) if any entry remains unresolved."""
    known, probed = _blkid_devices(ctx)
    if not probed:
        return {"updates": {}, "preserved": []}
    updates = {}
    preserved = []
    unresolved = []
    for rel, kind in (("etc/fstab", "fstab"), ("etc/crypttab", "crypttab")):
        t_path = os.path.join(target_tree, rel)
        if not os.path.isfile(t_path):
            continue
        t_text = ctx.read(t_path)
        h_text = ctx.read(os.path.join(host_tree, rel))
        new_text, pres, unres = _reconcile_table(t_text, h_text, known, kind)
        unresolved.extend(unres)
        preserved.extend(pres)
        if new_text is not None:
            try:
                mode = stat.S_IMODE(os.stat(t_path).st_mode)
            except OSError:
                mode = 0o644
            updates[rel] = (new_text, t_text, mode)
    if unresolved:
        raise Failure(
            "Refused",
            "restore point %s references missing device(s) (%s); refusing to prevent an unbootable emergency shell"
            % (pid, ", ".join(unresolved[:5])),
        )
    return {"updates": updates, "preserved": preserved}


def _write_text_atomic(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _apply_reconciled_tables(state_dir, dest_tree, plan, index, log=print):
    updates = (plan or {}).get("updates") or {}
    if not updates:
        return
    os.makedirs(state_dir, mode=0o755, exist_ok=True)
    for rel, (new_text, orig_text, mode) in updates.items():
        backup_name = os.path.basename(rel) + ".snapshot-backup"
        _write_text_atomic(os.path.join(state_dir, backup_name), orig_text, 0o600)
        _write_text_atomic(os.path.join(dest_tree, rel), new_text, mode)
    msg = "preserved active host UUIDs in %s" % ", ".join(plan.get("preserved") or sorted(updates))
    log(msg)
    if index is not None:
        index.log(msg)


class Failure(Exception):
    """`changed`: True when the system was already changed when it failed (the boot step must never say
    "nothing was changed" then)."""

    def __init__(self, kind, message, changed=False):
        super().__init__(message)
        self.kind, self.message, self.changed = kind, message, changed


def gb(n):
    return "%.1f GB" % (n / GB)


class Ctx:
    """Where and how the engine works. root="" is the real system (root only); a test gives a fake root
    folder that holds a `standin` folder."""

    def __init__(self, root="", env=None, proc="/proc", now=time.time, statvfs=None, tick=1.0,
                 helper_version=names.VERSION, uname=None, subvolume=None):
        self.root = (root or "").rstrip("/")
        self._subvolume = subvolume
        self.env = dict(os.environ if env is None else env)
        self.proc = proc
        self.now = now
        self._statvfs = statvfs
        self.tick = tick
        self.helper_version = helper_version
        self._uname = uname

    def p(self, path):
        return self.root + path

    def tree(self):
        return (self.root or "") + "/"

    def statvfs(self, path):
        if self._statvfs:
            return self._statvfs(path)
        while not os.path.exists(path) and path not in ("", "/"):
            path = os.path.dirname(path)
        return os.statvfs(path or "/")

    def disk(self):
        """(total, free) bytes of the disk that holds the points."""
        st = self.statvfs(self.p(names.STATE_DIR))
        return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize

    def uname(self):
        return self._uname or os.uname().release

    def guard(self):
        """The last check before anything is written: the real system only as root outside any test
        harness; a fake root only when it is a test's (it holds `standin/`) and is not /."""
        if self.root:
            if os.path.realpath(self.root) == "/" or not os.path.isdir(os.path.join(self.root, "standin")):
                raise Failure("Invalid", "refused: %s is not a test root" % self.root)
            return
        if os.geteuid() != 0:
            raise Failure("NotRoot", "restore points are made by the root helper only")
        prefixes = names.agent_prefixes()
        if any(self.env.get(k) for k in HARNESS_VARS) or not prefixes or any(k.startswith(prefixes) for k in self.env):
            raise Failure("Refused", "refused inside a test harness or an automation session")

    def run(self, argv, **kw):
        kw.setdefault("env", self.env)
        return subprocess.run(argv, **kw)

    def popen(self, argv, **kw):
        kw.setdefault("env", self.env)
        return subprocess.Popen(argv, **kw)

    def read(self, path, default=""):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return default

    def mount_points(self):
        """Every mount point in <proc>/self/mountinfo (octal escapes such as \\040 decoded)."""
        out = []
        for line in self.read(os.path.join(self.proc, "self", "mountinfo")).splitlines():
            f = line.partition(" - ")[0].split()
            if len(f) >= 5:
                out.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), f[4]))
        return out

    def is_subvolume(self, path):
        """True when `path` is the root folder of a btrfs subvolume other than the one of / (a nested
        subvolume): its inode is 256 and its device differs from the root's. Needs no root rights."""
        if self._subvolume:
            return bool(self._subvolume(path))
        try:
            st, top = os.lstat(path), os.lstat(self.tree())
        except OSError:
            return False
        return stat.S_ISDIR(st.st_mode) and st.st_ino == BTRFS_SUBVOL_INO and st.st_dev != top.st_dev

    def mountinfo_root(self):
        """(fstype, subvolume root, source) of the mount at / from <proc>/self/mountinfo."""
        for line in self.read(os.path.join(self.proc, "self", "mountinfo")).splitlines():
            a, _, b = line.partition(" - ")
            f, g = a.split(), b.split()
            if len(f) >= 5 and f[4] == "/" and len(g) >= 2:
                return g[0], f[3], g[1]
        return "", "", ""


# ---------------------------------------------------------------------------- small file helpers
def write_json(path, data, mode=0o644):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def safe_rmtree(path, inside):
    """Remove `path` (a folder strictly inside `inside`), never following links and never crossing into
    another file system (a mount inside is left alone and reported). Returns the paths left behind."""
    real, base = os.path.realpath(path), os.path.realpath(inside)
    if not real.startswith(base + os.sep) or real == base:
        raise Failure("Invalid", "refused to remove %s: not inside %s" % (path, inside))
    try:
        dev = os.lstat(path).st_dev
    except FileNotFoundError:
        return []
    left = []

    def walk(d):
        try:
            it = list(os.scandir(d))
        except OSError:
            left.append(d)
            return
        for e in it:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                if st.st_dev != dev:
                    left.append(e.path)
                    continue
                walk(e.path)
                try:
                    os.rmdir(e.path)
                except OSError:
                    left.append(e.path)
            else:
                try:
                    os.unlink(e.path)
                except OSError:
                    left.append(e.path)
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
        return []
    walk(path)
    try:
        os.rmdir(path)
    except OSError:
        left.append(path)
    return left


class Lock:
    """One job at a time across the D-Bus helper, the timer, the apt hook and the boot step."""

    def __init__(self, ctx, wait=0.0):
        """wait: seconds to wait for a short job of someone else (settings, pin) before answering Busy."""
        d = ctx.p(names.STATE_DIR)
        os.makedirs(d, mode=0o755, exist_ok=True)
        self.f = open(os.path.join(d, "job.lock"), "a")
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if time.monotonic() >= end:
                    self.f.close()
                    raise Failure("Busy", "another restore point job is running; wait until it has finished") from None
                time.sleep(0.1)

    def release(self):
        try:
            self.f.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.release()


# ---------------------------------------------------------------------------- the readable index
class Index:
    """points/<id>/point.json + packages.tsv (0644): what --list and the wizard read as any user."""

    def __init__(self, ctx, state_dir=None):
        self.ctx = ctx
        self.dir = state_dir or ctx.p(names.STATE_DIR)

    def points_dir(self):
        return os.path.join(self.dir, "points")

    def all(self):
        out = []
        try:
            ids = os.listdir(self.points_dir())
        except OSError:
            return out
        for i in ids:
            if names.ID_RE.fullmatch(i):
                m = read_json(os.path.join(self.points_dir(), i, "point.json"))
                if m and m.get("id") == i and m.get("complete"):
                    out.append(m)
        out.sort(key=lambda m: (m.get("time", 0), m["id"]))
        return out

    def get(self, pid):
        m = read_json(os.path.join(self.points_dir(), names.check_id(pid), "point.json"))
        return m if m and m.get("complete") else None

    def put(self, meta, pkgs=None):
        d = os.path.join(self.points_dir(), meta["id"])
        os.makedirs(d, mode=0o755, exist_ok=True)
        os.chmod(self.points_dir(), 0o755)
        if pkgs is not None:
            tmp = os.path.join(d, "packages.tsv.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(packages.to_tsv(pkgs))
            os.chmod(tmp, 0o644)
            os.replace(tmp, os.path.join(d, "packages.tsv"))
        write_json(os.path.join(d, "point.json"), meta)

    def drop(self, pid):
        d = os.path.join(self.points_dir(), names.check_id(pid))
        for n in ("point.json", "packages.tsv", "point.json.tmp", "packages.tsv.tmp"):
            try:
                os.unlink(os.path.join(d, n))
            except OSError:
                pass
        try:
            os.rmdir(d)
        except OSError:
            pass

    def packages(self, pid):
        t = self.ctx.read(os.path.join(self.points_dir(), names.check_id(pid), "packages.tsv"), None)
        return None if t is None else packages.from_tsv(t)

    def log(self, line):
        try:
            os.makedirs(self.dir, mode=0o755, exist_ok=True)
            path = os.path.join(self.dir, "changes.log")
            try:
                if os.path.getsize(path) >= LOG_MAX_BYTES:
                    os.replace(path, path + ".1")
            except OSError:
                pass
            clean = re.sub(r"[\x00-\x1f\x7f]", " ", str(line))[:1000]
            with open(path, "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.ctx.now())), clean))
        except OSError:
            pass


# ---------------------------------------------------------------------------- engines
class Engine:
    kind = "?"

    def __init__(self, ctx, cfg=None):
        self.ctx = ctx
        self.cfg = cfg if cfg is not None else config.load(ctx.root)
        self.index = Index(ctx)

    # ---- shared
    def floor(self):
        total, _free = self.ctx.disk()
        return max(int(self.cfg["floor_gb"]) * GB, int(total * 0.02))

    def new_id(self):
        base = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.ctx.now()))
        pid, n = base, 1
        while self.exists(pid) or os.path.isdir(os.path.join(self.index.points_dir(), pid)):
            n += 1
            pid = "%s-%d" % (base, n)
        return pid

    def points(self):
        return [m for m in self.index.all() if m.get("engine", self.kind) == self.kind]

    def swaps(self):
        return excludes.swap_files(self.ctx.read(os.path.join(self.ctx.proc, "swaps")))

    def meta(self, pid, description, ptype, pinned, tree, stats=None):
        t = self.ctx.now()
        m = {"id": pid, "time": t, "created": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)),
             "description": description, "type": ptype, "pinned": bool(pinned), "engine": self.kind,
             "kernels": packages.kernels(tree), "running_kernel": self.ctx.uname(), "complete": True,
             "helper": self.ctx.helper_version}
        m.update(stats or {})
        return m

    def candidates(self, keep=()):
        """Points that may be pruned, in order: unpinned automatic ones oldest first, then manual ones."""
        pts = [m for m in self.points() if not m.get("pinned") and m["id"] not in keep]
        return ([m for m in pts if m.get("type") != names.MANUAL] + [m for m in pts if m.get("type") == names.MANUAL])

    def make_room(self, log=print):
        """Free space above floor + 1 GB, pruning the oldest unpinned AUTOMATIC points; Failure NoSpace else."""
        floor = self.floor()
        total, free = self.ctx.disk()
        gone = []
        while free < floor + GB:
            auto = [m for m in self.candidates() if m.get("type") != names.MANUAL]
            if not auto:
                raise Failure("NoSpace", "not enough free space for a restore point: %s free, %s must stay free"
                              % (gb(free), gb(floor)))
            self.delete(auto[0]["id"])
            gone.append(auto[0]["id"])
            log("removed the oldest automatic restore point %s to make room" % auto[0]["id"])
            total, free = self.ctx.disk()
        return gone

    def prune(self, keep=(), log=print):
        """Apply keep_count and max_percent; the newest point (keep) and pinned points stay."""
        gone = []
        while len(self.points()) > int(self.cfg["keep_count"]):
            c = self.candidates(keep)
            if not c:
                break
            self.delete(c[0]["id"])
            gone.append(c[0]["id"])
        pct = int(self.cfg["max_percent"])
        if pct:
            total, _free = self.ctx.disk()
            limit = total * pct / 100.0
            used = self.usage()
            while used is not None and used > limit and len(self.points()) > 1:
                c = self.candidates(keep)
                if not c:
                    break
                freed = self.exclusive_bytes(c[0]["id"])
                self.delete(c[0]["id"])
                gone.append(c[0]["id"])
                used = max(0, used - freed)
        for g in gone:
            log("pruned restore point %s (space and count limits)" % g)
        if gone:
            self.measure()
        return gone

    def usage(self):
        u = read_json(os.path.join(self.ctx.p(names.STATE_DIR), "usage.json"))
        return u.get("bytes") if u else None

    def set_pinned(self, pid, pinned):
        m = self.index.get(pid)
        if m is None:
            raise Failure("NotFound", "there is no restore point %s" % pid)
        m["pinned"] = bool(pinned)
        self.index.put(m)
        return m

    def check_space_for_restore(self):
        _total, free = self.ctx.disk()
        if free < GB:
            raise Failure("NoSpace", "only %s free on the system disk: a restore needs room to work" % gb(free))

    def _boot_rsync(self, argv):
        r = self.ctx.run(argv, capture_output=True, text=True, timeout=1800)
        return r.returncode, ((r.stderr or r.stdout or "").strip()[:300])

    def _archive_boot(self, dst, link_dest=None):
        boot_src = self.ctx.p("/boot")
        if not has_separate_boot(self.ctx) or not os.path.isdir(boot_src):
            return False
        os.makedirs(dst, mode=0o700, exist_ok=True)
        os.chmod(dst, 0o700)
        if os.geteuid() == 0:
            os.chown(dst, 0, 0)
        argv = (["rsync", "-aHAXx", "--numeric-ids", "--modify-window=-1"]
                + excludes.args(excludes.boot_archive_excludes()))
        if link_dest and os.path.isdir(link_dest):
            argv.append("--link-dest=" + link_dest)
        argv += [boot_src.rstrip("/") + "/", dst.rstrip("/") + "/"]
        rc, err = self._boot_rsync(argv)
        if rc not in OK_RSYNC:
            raise Failure("Failed", "could not archive separate /boot (code %d): %s" % (rc, err))
        return True

    def _restore_boot(self, src_archive, log=print):
        if not has_separate_boot(self.ctx) or not os.path.isdir(src_archive):
            return False
        boot_dst = self.ctx.p("/boot")
        os.makedirs(boot_dst, mode=0o755, exist_ok=True)
        argv = (["rsync", "-aHAXx", "--numeric-ids", "--modify-window=-1", "--delete"]
                + excludes.args(excludes.boot_restore_excludes())
                + [src_archive.rstrip("/") + "/", boot_dst.rstrip("/") + "/"])
        rc, err = self._boot_rsync(argv)
        if rc != 0:
            raise Failure("Failed", "could not restore separate /boot (code %d): %s" % (rc, err))
        try:
            r = self.ctx.run(["update-grub"], capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                log("update-grub returned %d after restoring /boot: %s" % (
                    r.returncode, (r.stderr or "").strip()[:200]))
        except (OSError, subprocess.SubprocessError) as e:
            log("could not run update-grub after restoring /boot: %s" % e)
        return True


class RsyncEngine(Engine):
    kind = "rsync"

    def snaps(self):
        return self.ctx.p(names.SNAP_DIR)

    def snap_root(self, pid):
        return os.path.join(self.snaps(), names.check_id(pid), "root")

    def boot_archive(self, pid):
        return os.path.join(self.snaps(), names.check_id(pid), ".nfua-boot-archive")

    def exists(self, pid):
        return os.path.isdir(os.path.join(self.snaps(), pid))

    def non_root_excludes(self):
        """Detect user-owned (uid >= 1000) or world-writable directories on the root filesystem (F-2)."""
        tree = self.ctx.tree()
        try:
            root_st = os.lstat(tree)
        except OSError:
            return []
        root_dev, tree_uid = root_st.st_dev, root_st.st_uid
        skip = set(excludes.static_skip_dirs())
        for p in list(self.cfg.get("extra_excludes") or ()) + list(self.swaps()):
            skip.add("/" + str(p).strip("/"))
        found = []
        stack = [tree.rstrip("/") or "/"]
        while stack:
            d = stack.pop()
            try:
                it = os.scandir(d)
            except OSError:
                continue
            with it:
                for e in it:
                    try:
                        if not e.is_dir(follow_symlinks=False):
                            continue
                        st = os.lstat(e.path)
                    except OSError:
                        continue
                    if st.st_dev != root_dev or not stat.S_ISDIR(st.st_mode):
                        continue
                    rel = "/" + os.path.relpath(e.path, tree).replace(os.sep, "/")
                    if rel in skip:
                        continue
                    if (st.st_mode & 0o002) != 0 or (st.st_uid >= 1000 and (tree_uid == 0 or st.st_uid != tree_uid)):
                        found.append(rel)
                        continue
                    stack.append(e.path)
        return sorted(found)

    def prepare(self):
        d = self.snaps()
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        os.chmod(self.ctx.p(names.STATE_DIR), 0o755)
        if os.geteuid() == 0:
            os.chown(d, 0, 0)
            os.chown(self.ctx.p(names.STATE_DIR), 0, 0)

    def leftovers(self, log=print):
        """Half-made (.partial-*) and half-deleted (.deleting-*) points of an interrupted job go; points
        whose index entry is missing get it back from the copy's own point.json."""
        try:
            entries = os.listdir(self.snaps())
        except OSError:
            return
        for n in entries:
            full = os.path.join(self.snaps(), n)
            if n.startswith((".partial-", ".deleting-")):
                safe_rmtree(full, self.snaps())
                log("removed the leftover %s" % n)
            elif names.ID_RE.match(n) and self.index.get(n) is None:
                m = read_json(os.path.join(full, "point.json"))
                if m and m.get("id") == n and m.get("complete"):
                    self.index.put(m, packages.read_status(os.path.join(full, "root")) or {})

    def rsync_base(self):
        # --modify-window=-1: nanoseconds count, so a file changed within the same second (same size) is
        # never taken for unchanged (it would be hard-linked to the older copy, or skipped by a restore)
        return ["rsync", "-aHAXx", "--numeric-ids", "--modify-window=-1", "--info=progress2", "--no-inc-recursive",
                "--stats"]

    def _rsync(self, argv, progress=None, watchdog=None, should_stop=None, phase="copy"):
        """Run rsync; (rc, stats, why) where why is None, "NoSpace" or "Cancelled"."""
        proc = self.ctx.popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        why = [None]
        done = threading.Event()
        errs = []

        def watch():
            while not done.wait(self.ctx.tick):
                if should_stop and should_stop():
                    why[0] = "Cancelled"
                elif watchdog is not None:
                    _t, free = self.ctx.disk()
                    if free < watchdog:
                        why[0] = "NoSpace"
                if why[0] and proc.poll() is None:
                    proc.terminate()
                    return

        def drain():
            for line in proc.stderr:
                errs.append(line.decode("utf-8", "replace").rstrip())
                del errs[:-40]
        threading.Thread(target=watch, daemon=True).start()
        te = threading.Thread(target=drain, daemon=True)
        te.start()
        stats, buf, last = {}, b"", -1
        while True:
            chunk = proc.stdout.read1(65536) if hasattr(proc.stdout, "read1") else proc.stdout.read(65536)
            if not chunk:
                break
            buf += chunk
            parts = re.split(rb"[\r\n]", buf)
            buf = parts.pop()
            for raw in parts:
                line = raw.decode("utf-8", "replace").strip()
                m = PERCENT.search(" " + line)
                if m and progress:
                    pc = min(100, int(m.group(1)))
                    if pc != last:
                        last = pc
                        progress(phase, pc, "")
                for k, rx in STATS.items():
                    s = rx.match(line)
                    if s:
                        stats[k] = int(s.group(1).replace(",", "").replace(".", ""))
        rc = proc.wait()
        done.set()
        te.join(5)
        stats["errors"] = errs[-10:]
        return rc, stats, why[0]

    def create(self, description, ptype, pinned=False, progress=None, should_stop=None, log=print, prune=True):
        """Make a point of the running system. Returns its meta. Failure on any problem; nothing half-made
        stays behind."""
        self.ctx.guard()
        self.prepare()
        self.leftovers(log)
        self.make_room(log)
        pid = self.new_id()
        partial = os.path.join(self.snaps(), ".partial-" + pid)
        os.makedirs(os.path.join(partial, "root"), mode=0o755)
        prev = [m for m in self.points() if os.path.isdir(self.snap_root(m["id"]))]
        auto_excl = self.non_root_excludes()
        extra = list(self.cfg["extra_excludes"]) + auto_excl
        argv = self.rsync_base() + excludes.args(excludes.create_rules(extra, self.swaps()))
        if prev:
            argv.append("--link-dest=" + self.snap_root(prev[-1]["id"]))
        argv += [self.ctx.tree(), os.path.join(partial, "root") + "/"]
        if progress:
            progress("copy", 0, "Making the restore point" + (" (first one: a full copy)" if not prev else ""))
        try:
            rc, stats, why = self._rsync(argv, progress, watchdog=self.floor(), should_stop=should_stop)
        except BaseException:
            safe_rmtree(partial, self.snaps())
            raise
        if why or rc not in OK_RSYNC:
            safe_rmtree(partial, self.snaps())
            if why == "Cancelled":
                raise Failure("Cancelled", "the restore point was not made (cancelled); nothing was kept")
            if why == "NoSpace":
                raise Failure("NoSpace", "stopped: free space reached the safe floor (%s); the half-made point was "
                                         "removed" % gb(self.floor()))
            raise Failure("Failed", "rsync stopped with code %d: %s" % (rc, " / ".join(stats.get("errors", [])[-3:])))
        tree = os.path.join(partial, "root")
        missing = [m for m in MARKERS if not os.path.exists(os.path.join(tree, m))]
        if missing:
            safe_rmtree(partial, self.snaps())
            raise Failure("Failed", "the copy is not a system (missing %s); nothing was kept" % ", ".join(missing))
        prev_ba = self.boot_archive(prev[-1]["id"]) if prev else None
        try:
            boot_archived = self._archive_boot(os.path.join(partial, ".nfua-boot-archive"), link_dest=prev_ba)
        except BaseException:
            safe_rmtree(partial, self.snaps())
            raise
        st = {k: v for k, v in stats.items() if k != "errors"}
        st["linked_to"] = prev[-1]["id"] if prev else None
        if auto_excl:
            st["auto_excludes"] = auto_excl
        if boot_archived:
            st["boot_archived"] = True
        meta = self.meta(pid, description, ptype, pinned, tree, st)
        pkgs = packages.read_status(tree) or {}
        write_json(os.path.join(partial, "point.json"), meta, 0o600)
        os.rename(partial, os.path.join(self.snaps(), pid))
        self.index.put(meta, pkgs)
        self.index.log("created %s (%s) %r" % (pid, ptype, str(description)[:40]))
        if prune:
            self.prune(keep=(pid,), log=log)
        self.measure()
        return meta

    def delete(self, pid):
        self.ctx.guard()
        names.check_id(pid)
        src = os.path.join(self.snaps(), pid)
        gone = os.path.join(self.snaps(), ".deleting-" + pid)
        if os.path.isdir(src):
            os.rename(src, gone)
        self.index.drop(pid)
        if os.path.isdir(gone):
            left = safe_rmtree(gone, self.snaps())
            if left:
                self.index.log("deleted %s, but left %d item(s) on another file system" % (pid, len(left)))
        self.index.log("deleted %s" % pid)

    def exclusive_bytes(self, pid):
        """Bytes that deleting this point frees (files no other point links to)."""
        n = 0
        for d, _dirs, files in os.walk(self.snap_root(pid)):
            for f in files:
                try:
                    st = os.lstat(os.path.join(d, f))
                except OSError:
                    continue
                if st.st_nlink == 1 and stat.S_ISREG(st.st_mode):
                    n += st.st_blocks * 512
        return n

    def measure(self):
        """Real space of every point together (hard links counted once) into usage.json."""
        try:
            r = self.ctx.run(["du", "-s", "-x", "-B1", self.snaps()], capture_output=True, text=True, timeout=3600)
            used = int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout.split() else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            used = None
        write_json(os.path.join(self.ctx.p(names.STATE_DIR), "usage.json"),
                   {"bytes": used, "time": self.ctx.now(), "points": len(self.points())})
        return used

    def check_point(self, pid):
        m = self.index.get(pid)
        tree = self.snap_root(pid)
        if m is None or not os.path.isdir(tree):
            raise Failure("NotFound", "there is no complete restore point %s" % pid)
        missing = [x for x in MARKERS if not os.path.exists(os.path.join(tree, x))]
        if missing:
            raise Failure("Damaged", "restore point %s is damaged (missing %s); it is never applied"
                          % (pid, ", ".join(missing)))
        verify_boot_modules(self.ctx, tree, self.boot_archive(pid), pid)
        reconcile_boot_tables(self.ctx, tree, self.ctx.tree(), pid)
        return m

    def apply(self, pid, progress=None, log=print):
        """Copy the point back over the system (rsync --delete); kept and left-out paths are not touched.
        Returns (ok, message)."""
        self.ctx.guard()
        m = self.check_point(pid)
        extra = sorted(set(self.cfg["extra_excludes"])
                       | set(m.get("auto_excludes") or ())
                       | set(self.non_root_excludes()))
        argv = self.rsync_base() + ["--delete"] + excludes.args(
            excludes.restore_rules(extra, self.swaps()))
        argv += [self.snap_root(pid) + "/", self.ctx.tree()]
        rc, stats, _why = self._rsync(argv, progress, phase="restore")
        if rc != 0:
            return False, "rsync stopped with code %d: %s" % (rc, " / ".join(stats.get("errors", [])[-3:]))
        try:
            self._restore_boot(self.boot_archive(pid), log=log)
        except Failure as e:
            return False, e.message
        return True, "%d files restored" % stats.get("new_files", 0)

    def restore(self, pid, progress=None, log=print, undo_id=None):
        """The whole restore: an undo point of the current state first (skipped when `undo_id` is given: an
        interrupted restore that already made it), then the point; when applying fails, the undo point is
        applied back so nothing is changed. Returns the result dict."""
        target = self.check_point(pid)
        self.check_space_for_restore()
        tables = reconcile_boot_tables(self.ctx, self.snap_root(pid), self.ctx.tree(), pid)
        res = {"id": pid, "description": target.get("description", ""), "engine": self.kind, "undo_id": undo_id,
               "ok": False, "changed": False}
        if undo_id is None:
            try:
                u = self.create("Before restoring to: %s" % target.get("description", pid)[:80], "Undo",
                                progress=progress, log=log, prune=False)
            except Failure as e:
                res["message"] = "The undo point could not be made (%s). Nothing was changed." % e.message
                return res
            res["undo_id"] = u["id"]
            if progress:
                progress("undo-made", 100, u["id"])
        ok, msg = self.apply(pid, progress)
        if ok:
            _apply_reconciled_tables(self.ctx.p(names.STATE_DIR), self.ctx.tree(), tables, self.index, log=log)
            res.update(ok=True, changed=True, message="Restored to %s. %s." % (pid, msg))
            self.index.log("restored %s (undo point %s)" % (pid, res["undo_id"]))
            return res
        log("restore of %s failed: %s; putting the undo point back" % (pid, msg))
        try:
            ok2, msg2 = self.apply(res["undo_id"], progress)
        except Failure as e:                              # e.g. a damaged undo point: never "nothing changed"
            ok2, msg2 = False, e.message
        if ok2:
            res["message"] = "The restore did not finish (%s). Your system was put back; nothing was changed." % msg
        else:
            res["changed"] = True
            res["message"] = ("The restore did not finish (%s) and putting the undo point %s back failed too (%s). "
                              "Run: sudo %s --restore %s" % (msg, res["undo_id"], msg2, names.HELPER, res["undo_id"]))
        self.index.log("restore of %s failed: %s" % (pid, res["message"]))
        return res


class BtrfsEngine(Engine):
    """btrfs root mounted from the @ subvolume. Points are read-only snapshots of @.

    NFUA OS layout (agreed with the distro image, 2026-11-20): the subvolume @restore is mounted at
    /var/lib/nfua-restore/snapshots, outside @, so restoring @ never deletes points, and a point is made
    without touching the top-level volume. Older layouts without @restore keep the points in the top-level
    folder @nfua-restore. A restore (at the next start) mounts the top-level volume (subvolid=5, root only),
    moves the current @ into the store as the Undo point, makes a writable snapshot of the chosen point the new
    @, carries the kept paths over, and moves nested subvolumes (container data) from the old @ to the new one.
    """
    kind = "btrfs"
    CARRY = ("/var/lib/nfua-restore", "/var/log") + tuple(r for r, _w in excludes.KEPT_ON_RESTORE)

    _top = None

    # ---- where things are
    def restore_subvol(self):
        """The subvolume mounted at the snapshots folder ("/@restore"), or None (older layout)."""
        for line in self.ctx.read(os.path.join(self.ctx.proc, "self", "mountinfo")).splitlines():
            a, _, b = line.partition(" - ")
            f, g = a.split(), b.split()
            if len(f) >= 5 and f[4] == names.SNAP_DIR and g[:1] == ["btrfs"]:
                return f[3]
        return None

    def top(self):
        """The mounted top-level volume (resolved: renaming @ never changes this path)."""
        if self._top is None:
            self.mount_top()
        return self._top

    def store(self):
        """Where the points are as seen by the running system."""
        if self.restore_subvol():
            return self.ctx.p(names.SNAP_DIR)
        return os.path.join(self.top(), "@nfua-restore")

    def top_store(self):
        """The same folder as seen from the top-level volume (for a restore)."""
        sub = self.restore_subvol()
        return os.path.join(self.top(), sub.strip("/") if sub else "@nfua-restore")

    def snap_root(self, pid):
        return os.path.join(self.store(), names.check_id(pid))

    def boot_archive(self, pid, store=None):
        return os.path.join(store or self.store(), ".nfua-boot-archive-" + names.check_id(pid))

    def exists(self, pid):
        return os.path.isdir(os.path.join(self.store(), pid))

    def mount_top(self):
        top = self.ctx.p("/run/nfua-restore/top")
        if not os.path.isdir(os.path.join(top, "@")):
            _fs, _sub, dev = self.ctx.mountinfo_root()
            os.makedirs(top, mode=0o700, exist_ok=True)
            os.chmod(top, 0o700)
            if os.geteuid() == 0:
                os.chown(top, 0, 0)
            r = self.ctx.run(["mount", "-o", "subvolid=5", dev, top], capture_output=True, text=True)
            if r.returncode != 0 or not os.path.isdir(os.path.join(top, "@")):
                raise Failure("Failed", "the btrfs top-level volume could not be mounted: %s"
                              % (r.stderr or "").strip())
        self._top = os.path.realpath(top)
        return self._top

    def btrfs(self, *args):
        r = self.ctx.run(["btrfs"] + list(args), capture_output=True, text=True)
        if r.returncode != 0:
            raise Failure("Failed", "btrfs %s: %s" % (args[0] if args else "", (r.stderr or "").strip()[:300]))
        return r

    def nested(self, path):
        """Subvolumes inside the subvolume at `path` (paths relative to it): not part of any snapshot."""
        try:
            r = self.ctx.run(["btrfs", "subvolume", "list", "-o", path], capture_output=True, text=True)
        except OSError:
            return None
        if r.returncode != 0:
            return None
        out = []
        for line in r.stdout.splitlines():
            m = re.search(r" path (.+)$", line)
            if not m:
                continue
            raw = m.group(1)
            if any(ord(c) < 32 or ord(c) == 127 for c in raw):
                continue
            rel = raw.strip()
            for pre in ("<FS_TREE>/", "@/"):
                if rel.startswith(pre):
                    rel = rel[len(pre):]
            if rel.startswith("@/"):
                rel = rel[2:]
            if not valid_nested_rel(rel):
                continue
            out.append(rel)
        return sorted(out)

    def leftovers(self, log=print):
        pass

    # ---- points
    def create(self, description, ptype, pinned=False, progress=None, should_stop=None, log=print, prune=True):
        self.ctx.guard()
        self.check_home()
        if self.restore_subvol():
            source = self.ctx.tree()                          # the running @, no top-level mount needed
        else:
            source = os.path.join(self.top(), "@")
        store = self.store()
        os.makedirs(store, mode=0o700, exist_ok=True)
        os.chmod(store, 0o700)
        if os.geteuid() == 0:
            os.chown(store, 0, 0)
            parent = os.path.dirname(store)
            os.chown(parent, 0, 0)
            os.chmod(parent, 0o755 if self.restore_subvol() else 0o700)
        self.make_room(log)
        pid = self.new_id()
        if progress:
            progress("copy", 0, "Making the restore point (btrfs snapshot)")
        nested = self.nested(source)
        self.btrfs("subvolume", "snapshot", "-r", source.rstrip("/") or "/", self.snap_root(pid))
        tree = self.snap_root(pid)
        ba = self.boot_archive(pid)
        try:
            boot_archived = self._archive_boot(ba)
        except BaseException:
            try:
                self.btrfs("subvolume", "delete", tree)
            except Failure:
                pass
            if os.path.lexists(ba):
                safe_rmtree(ba, store)
            raise
        extra = {"new_bytes": None, "nested_subvolumes": nested}
        if boot_archived:
            extra["boot_archived"] = True
        meta = self.meta(pid, description, ptype, pinned, tree, extra)
        self.index.put(meta, packages.read_status(tree) or {})
        self.index.log("created %s (%s) %r" % (pid, ptype, str(description)[:40]))
        if progress:
            progress("copy", 100, "")
        if prune:
            self.prune(keep=(pid,), log=log)
        return meta

    def delete(self, pid):
        self.ctx.guard()
        names.check_id(pid)
        if self.exists(pid):
            self.btrfs("subvolume", "delete", self.snap_root(pid))
        ba = self.boot_archive(pid)
        if os.path.lexists(ba):
            safe_rmtree(ba, self.store())
        self.index.drop(pid)
        self.index.log("deleted %s" % pid)

    def exclusive_bytes(self, pid):
        return 0

    def usage(self):
        return None

    def measure(self):
        return None

    def check_home(self):
        """Refuse when /home is inside @: a snapshot would hold the personal files and a restore would roll
        them back (the rsync engine leaves /home out instead)."""
        ok, why = home_apart(self.ctx)
        if not ok:
            raise Failure("Refused", HOME_INSIDE % why)

    def check_point(self, pid):
        m = self.index.get(pid)
        if m is None or not self.exists(pid):
            raise Failure("NotFound", "there is no complete restore point %s" % pid)
        self.check_home()
        fstab = self.ctx.read(self.ctx.p("/etc/fstab"))
        if re.search(r"^\S+\s+/\s+btrfs\s+\S*subvolid=", fstab, re.M):
            raise Failure("Refused", "/etc/fstab mounts / by subvolume number; restoring needs subvol=@")
        tree = self.snap_root(pid)
        verify_boot_modules(self.ctx, tree, self.boot_archive(pid), pid)
        reconcile_boot_tables(self.ctx, tree, self.ctx.tree(), pid)
        return m

    def restore(self, pid, progress=None, log=print, undo_id=None):
        """Swap @ atomically: snapshot the target point to <top>/@.nfua-new, sync, exchange <top>/@ and
        <top>/@.nfua-new via renameat2(..., RENAME_EXCHANGE), move the old @ to the Undo point, carry kept
        paths over and move nested subvolumes. When any step after the swap fails, the swap is undone:
        "nothing was changed" is only said when that worked."""
        self.ctx.guard()
        target = self.check_point(pid)
        top = self.mount_top()
        store = self.top_store()
        res = {"id": pid, "description": target.get("description", ""), "engine": self.kind, "ok": False,
               "changed": False, "undo_id": None}
        cur = os.path.join(top, "@")
        staging = os.path.join(top, "@.nfua-new")
        nested = self.nested(cur) or []
        uid = self.new_id()
        undo = os.path.join(store, uid)
        src = os.path.join(store, pid)
        src_boot = self.boot_archive(pid, store)
        undo_boot = self.boot_archive(uid, store)
        tables = reconcile_boot_tables(self.ctx, src, cur, pid)
        undo_boot_saved = False
        if has_separate_boot(self.ctx) and os.path.isdir(self.ctx.p("/boot")):
            try:
                undo_boot_saved = self._archive_boot(undo_boot)
            except Failure as e:
                if os.path.lexists(undo_boot):
                    safe_rmtree(undo_boot, store)
                res["message"] = "The restore did not start (%s). Nothing was changed." % e.message
                return res
        try:
            if os.path.lexists(staging):
                if os.path.isdir(staging) and not os.path.islink(staging):
                    self.btrfs("subvolume", "delete", staging)
                else:
                    os.unlink(staging)
            self.btrfs("subvolume", "snapshot", src, staging)
            os.sync()
        except (Failure, OSError) as e:
            why = e.message if isinstance(e, Failure) else str(e)
            if os.path.lexists(undo_boot):
                safe_rmtree(undo_boot, store)
            res["message"] = "The restore did not start (%s). Nothing was changed." % why
            return res
        try:
            _rename_exchange(cur, staging)
        except OSError as e:
            try:
                self.btrfs("subvolume", "delete", staging)
            except Failure:
                pass
            if os.path.lexists(undo_boot):
                safe_rmtree(undo_boot, store)
            res["message"] = "The restore did not start (%s). Nothing was changed." % e
            return res
        try:
            os.rename(staging, undo)
        except OSError as e:
            try:
                _rename_exchange(cur, staging)
                self.btrfs("subvolume", "delete", staging)
                if os.path.lexists(undo_boot):
                    safe_rmtree(undo_boot, store)
                res["message"] = "The restore did not start (%s). Nothing was changed." % e
                return res
            except (OSError, Failure) as e2:
                return self._failed(res, "the restore did not start (%s / %s)" % (e, e2), top, store, uid,
                                    staging, cur, [], nested, log)
        moved, skipped = [], []
        boot_restored = False
        try:
            self.carry_over(undo, cur)
            self.move_nested(undo, cur, nested, log, moved=moved, skipped=skipped)
            nxt = Index(self.ctx, os.path.join(cur, names.STATE_DIR.lstrip("/")))
            _apply_reconciled_tables(nxt.dir, cur, tables, nxt, log=log)
            if os.path.isdir(src_boot):
                boot_restored = True
                self._restore_boot(src_boot, log=log)
            undo_extra = {"new_bytes": None, "nested_subvolumes": nested}
            if undo_boot_saved:
                undo_extra["boot_archived"] = True
            meta = self.meta(uid, "Before restoring to: %s" % target.get("description", pid)[:80], "Undo", False,
                             undo, undo_extra)
            nxt.put(meta, packages.read_status(undo) or {})
            extra = "; left in undo point: %s" % ", ".join(s["path"] for s in skipped) if skipped else ""
            nxt.log("restored %s (undo point %s; nested subvolumes moved: %s%s)"
                    % (pid, uid, ", ".join(moved) or "none", extra))
        except Exception as e:                            # noqa: BLE001 any failure after the swap is put back
            if boot_restored and undo_boot_saved and os.path.isdir(undo_boot):
                try:
                    self._restore_boot(undo_boot, log=log)
                except Failure as e2:
                    log("could not restore separate /boot from undo archive: %s" % e2.message)
            why = e.message if isinstance(e, Failure) else "%s: %s" % (type(e).__name__, e)
            out = self._failed(res, "the restore did not finish (%s)" % why, top, store, uid, undo, cur, moved,
                               nested, log)
            if not out.get("changed") and os.path.lexists(undo_boot):
                safe_rmtree(undo_boot, store)
            return out
        try:
            self.btrfs("property", "set", "-ts", undo, "ro", "true")
        except Failure as e:
            log("could not make the undo point read-only: %s" % e.message)
        warnings = ["Nested subvolume %s was left in undo point %s (%s)." % (s["path"], uid, s["reason"])
                    for s in skipped]
        msg = "Restored to %s." % pid
        if warnings:
            msg += " %d nested subvolume(s) left in undo point %s." % (len(warnings), uid)
        res.update(ok=True, changed=True, undo_id=uid, message=msg, next_state_dir=nxt.dir,
                   nested_moved=moved, nested_skipped=skipped, warnings=warnings)
        return res

    def _failed(self, res, why, top, store, uid, undo, cur, moved, nested, log):
        """A step after `@` was renamed failed: put the old @ back. The result says "nothing was changed" only
        when that worked; otherwise changed=True, the undo point is listed in the system that starts next and
        the message names the way back."""
        log("restore failed: %s; putting the system back" % why)
        back = self._put_back(store, uid, undo, cur, moved, log)
        why = why[:1].upper() + why[1:]
        if back is None:
            res["message"] = "%s. Your system was put back; nothing was changed." % why
            self.index.log("restore of %s failed and was put back: %s" % (res["id"], why))
            return res
        res.update(changed=True, undo_id=uid)
        if os.path.isdir(cur):
            res["message"] = (
                "%s, and putting the system back failed too (%s). The computer starts from a half-restored "
                "system; the system as it was is kept as the undo point %s. Go back to it: System Restore > %s, "
                "or run: sudo %s --restore %s, then restart." % (why, back, uid, uid, names.HELPER, uid))
            try:                                          # list the undo point where the next start sees it
                nxt = Index(self.ctx, os.path.join(cur, names.STATE_DIR.lstrip("/")))
                nxt.put(self.meta(uid, "System before the failed restore to %s" % res["id"], "Undo", True, undo,
                                  {"new_bytes": None, "nested_subvolumes": nested}),
                        packages.read_status(undo) or {})
                nxt.log("restore of %s failed and could not be put back: %s / %s" % (res["id"], why, back))
                res["next_state_dir"] = nxt.dir
            except Exception as e:                        # noqa: BLE001 the message still names the way back
                log("could not list the undo point in the half-restored system: %s" % e)
        else:
            res["message"] = (
                "%s, and putting the system back failed too (%s). No system is set to start: from a live system, "
                "mount the btrfs top-level volume and rename %s to @." % (why, back, os.path.relpath(undo, top)))
        self.index.log("restore of %s failed and could NOT be put back: %s / %s" % (res["id"], why, back))
        return res

    def _put_back(self, store, uid, undo, cur, moved, log):
        """Undo a half-done swap: nested subvolumes back into the old @, the half-built @ moved aside and
        deleted, the old @ renamed back to @. Returns None when the old @ is @ again, else what went wrong."""
        stuck = []
        for rel in reversed(moved):
            try:
                os.rename(os.path.join(cur, rel), os.path.join(undo, rel))
            except OSError as e:
                stuck.append(rel)
                log("nested subvolume %s could not be moved back: %s" % (rel, e))
        aside = None
        if os.path.lexists(cur):
            aside = os.path.join(store, ".failed-" + uid)
            try:
                os.rename(cur, aside)
            except OSError as e:
                return "the half-restored @ could not be moved aside: %s" % e
        try:
            os.rename(undo, cur)
        except OSError as e:
            if aside:
                try:
                    os.rename(aside, cur)
                except OSError:
                    pass
            return "the old @ could not be renamed back: %s" % e
        if aside and stuck:
            log("the half-restored copy %s is kept: it still holds the nested subvolumes %s"
                % (aside, ", ".join(stuck)))
        elif aside:
            try:
                self.btrfs("subvolume", "delete", aside)
            except Failure as e:
                log("the half-restored copy %s could not be removed: %s" % (aside, e.message))
        return None

    def move_nested(self, old, new, nested, log=print, moved=None, skipped=None):
        """Nested subvolumes (allow-listed container/machine paths or root-owned non-writable chains) go from
        the old @ to the new @ without following symlinks; unsafe or non-matching ones stay in the Undo point
        and are recorded in `skipped`. `moved` is filled as they go, so a failure later can move them back."""
        moved = [] if moved is None else moved
        skipped = [] if skipped is None else skipped
        moved_prefixes = list(moved)
        for rel in nested:
            if any(rel == m or rel.startswith(m + "/") for m in moved_prefixes):
                continue
            rel_safe = re.sub(r"[\x00-\x1f\x7f]", "?", str(rel))[:120]
            ok, why = _check_nested_source(old, rel)
            if ok is None:
                continue
            if not ok:
                skipped.append({"path": rel_safe, "reason": why})
                log("nested subvolume %s left in the undo point: %s" % (rel_safe, why))
                continue
            a, b = os.path.join(old, rel), os.path.join(new, rel)
            try:
                parent_fd, leaf = _open_dest_parent(new, rel)
            except OSError as e:
                why = "unsafe destination parent (%s)" % (e.strerror or e)
                skipped.append({"path": rel_safe, "reason": why})
                log("nested subvolume %s left in the undo point: %s" % (rel_safe, why))
                continue
            try:
                try:
                    st_b = os.lstat(leaf, dir_fd=parent_fd)
                except FileNotFoundError:
                    st_b = None
                if st_b is not None:
                    empty_dir = False
                    if stat.S_ISDIR(st_b.st_mode):
                        b_fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC,
                                       dir_fd=parent_fd)
                        try:
                            empty_dir = not os.listdir(b_fd)
                        finally:
                            os.close(b_fd)
                    if empty_dir:
                        os.rmdir(leaf, dir_fd=parent_fd)
                    else:
                        skipped.append({"path": rel_safe, "reason": "not empty in the restored system"})
                        log("nested subvolume %s left in the undo point: %s is not empty in the restored system"
                            % (rel_safe, rel_safe))
                        continue
                os.rename(a, b)
                moved.append(rel)
                moved_prefixes.append(rel)
            except OSError as e:
                skipped.append({"path": rel_safe, "reason": str(e)})
                log("nested subvolume %s left in the undo point: %s" % (rel_safe, e))
            finally:
                os.close(parent_fd)
        return moved

    def carry_over(self, old, new):
        for pat in self.CARRY:
            rel = pat.lstrip("/")
            for src in glob.glob(os.path.join(old, rel)):
                dst = os.path.join(new, os.path.relpath(src, old))
                if os.path.lexists(dst):
                    if os.path.isdir(dst) and not os.path.islink(dst):
                        if safe_rmtree(dst, new):                 # never through a mount or nested subvolume
                            raise Failure("Failed", "could not replace %s in the restored system" % pat)
                    else:
                        os.unlink(dst)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                r = self.ctx.run(["cp", "-a", "--reflink=auto", src, dst], capture_output=True, text=True)
                if r.returncode != 0:
                    raise Failure("Failed", "could not carry %s over: %s" % (pat, r.stderr.strip()[:200]))
        for n in ("pending.json", "running.json"):
            try:
                os.unlink(os.path.join(new, names.STATE_DIR.lstrip("/"), n))
            except OSError:
                pass


def valid_nested_rel(rel):
    """True when `rel` is a safe relative path inside `@` (no leading `/`, `..`, `.`, empty segment, or
    control character)."""
    if not isinstance(rel, str) or not rel or rel.startswith("/"):
        return False
    if any(ord(c) < 32 or ord(c) == 127 for c in rel):
        return False
    parts = rel.split("/")
    return not any(p in ("", ".", "..") for p in parts)


def _check_nested_source(old, rel):
    """Verify the source path `old`/`rel` has no symlinks from `old` up to the subvolume root and meets the
    allow-list or root-owned non-writable policy. Returns (ok, reason), or (None, 'missing') if absent."""
    if not valid_nested_rel(rel):
        return False, "invalid relative path"
    parts = rel.split("/")
    allow_listed = any(rel == p or rel.startswith(p + "/") for p in ALLOWED_NESTED)
    chain = [old]
    cur = old
    for p in parts:
        cur = os.path.join(cur, p)
        chain.append(cur)
    stats = []
    for idx, p in enumerate(chain):
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            return (None, "missing") if idx == len(chain) - 1 else (False, "missing parent along source path")
        except OSError as e:
            return False, str(e)
        if stat.S_ISLNK(st.st_mode):
            return False, "symlink along source path"
        if not stat.S_ISDIR(st.st_mode):
            return False, "non-directory along source path"
        stats.append(st)
    if not allow_listed:
        for st in stats:
            if st.st_uid != 0 or (stat.S_IMODE(st.st_mode) & 0o022) != 0:
                return False, "not allow-listed and not root-owned non-writable"
    return True, ""


def _open_dest_parent(new, rel):
    """Safely open (creating missing directories under `new`) the destination parent directory of `new`/`rel`
    without following symlinks. Returns `(parent_fd, leaf_name)`."""
    parts = rel.split("/")
    parent_parts, leaf = parts[:-1], parts[-1]
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC
    fd = os.open(new, flags)
    try:
        for part in parent_parts:
            try:
                nxt = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
                nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        new_real = os.path.realpath(new)
        parent_rel = os.path.dirname(rel)
        expected_parent = os.path.join(new_real, parent_rel) if parent_rel else new_real
        b = os.path.join(new, rel)
        actual_parent = os.path.realpath(os.path.dirname(b))
        if actual_parent != expected_parent:
            raise OSError(errno.ELOOP, "destination parent resolved outside target", actual_parent)
        return fd, leaf
    except BaseException:
        os.close(fd)
        raise


def _logical(ctx, path, hops=8):
    """`path` with its links followed inside the system tree (a link to /var/home stays inside the root)."""
    for _ in range(hops):
        full = ctx.p(path)
        if not os.path.islink(full):
            return path
        target = os.readlink(full)
        path = os.path.normpath(target if target.startswith("/") else os.path.join(os.path.dirname(path), target))
    return path


def home_apart(ctx):
    """(True, how) when the personal folders (/home) are outside the root subvolume: their own mount (any file
    system) or a nested btrfs subvolume, so neither a snapshot of @ nor a restore of @ ever holds or changes
    them; (False, why) when /home is a plain folder inside @."""
    try:
        home = _logical(ctx, "/home")
    except OSError as e:
        return False, "/home could not be read (%s)" % e
    if not os.path.lexists(ctx.p(home)):
        return True, "there is no /home"
    for m in ctx.mount_points():
        if m != "/" and (home == m or home.startswith(m.rstrip("/") + "/")):
            return True, "/home is on its own mount (%s)" % m
    d = home
    while d not in ("/", ""):
        if ctx.is_subvolume(ctx.p(d)):
            return True, "/home is on its own btrfs subvolume (%s)" % d
        d = os.path.dirname(d)
    return False, ("/home is a plain folder inside the @ subvolume (not its own subvolume or mount), so a "
                   "snapshot of @ would hold the personal files and a restore would roll them back")


HOME_INSIDE = ("Restore points are refused on this computer: %s. Move /home to its own subvolume (@home, "
               "mounted at /home) first.")


def detect(ctx):
    """(engine class, why) for this system's root file system."""
    fs, sub, _dev = ctx.mountinfo_root()
    if fs == "btrfs":
        if sub == "/@":
            ok, why = home_apart(ctx)
            if not ok:
                return BtrfsEngine, "btrfs root on the @ subvolume, but %s: restore points are refused" % why
            return BtrfsEngine, "btrfs root on the @ subvolume: instant snapshots"
        return RsyncEngine, "btrfs root without an @ subvolume: copies with hard links"
    return RsyncEngine, "%s root: copies with hard links (rsync)" % (fs or "unknown")


def engine_for(ctx, cfg=None):
    cls, _why = detect(ctx)
    return cls(ctx, cfg)
