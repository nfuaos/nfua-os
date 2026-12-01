"""Back-end helpers for the optional features (see features.py).

Nothing here touches the UI; most functions are meant to run off the UI thread."""

import configparser
import glob
import hashlib
import ipaddress
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime

from PyQt6.QtCore import QThread, pyqtSignal

import core

HOME = os.path.expanduser("~")
UID = os.getuid()


def _run(args, timeout=30, **kw):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, **kw)
    except Exception as e:                         # noqa: BLE001 - reported to the caller
        return subprocess.CompletedProcess(args, 1, "", str(e))


# --------------------------------------------------------------------------
# Recently used files
# --------------------------------------------------------------------------

def _xbel_path():
    try:
        from nfua_common import recent
        return recent.default_path()
    except Exception:
        return os.path.join(HOME, ".local/share/recently-used.xbel")


def recent_items(cfg, limit=60):
    """Recently used files and folders, newest first: what this explorer opened plus
    the desktop's own list ($XDG_DATA_HOME/recently-used.xbel)."""
    seen, out = set(), []
    stamps = []
    for path, ts in cfg.get("recent", []):
        stamps.append((ts, path))
    try:
        root = ET.parse(_xbel_path()).getroot()
        for b in root.findall("bookmark"):
            href = b.get("href", "")
            if not href.startswith("file://"):
                continue
            path = urllib.parse.unquote(href[7:])
            when = b.get("visited") or b.get("modified") or ""
            try:
                ts = datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp()
            except ValueError:
                ts = 0
            stamps.append((ts, path))
    except (OSError, ET.ParseError):
        pass
    for ts, path in sorted(stamps, reverse=True):
        if path in seen or not os.path.exists(path):
            continue
        seen.add(path)
        out.append(path)
        if len(out) >= limit:
            break
    return out


def record_recent(cfg, path):
    rec = [r for r in cfg.get("recent", []) if r[0] != path]
    cfg["recent"] = ([[path, time.time()]] + rec)[:80]


def clear_recent(cfg):
    cfg["recent"] = []
    xbel = _xbel_path()
    try:
        with open(xbel, "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0"\n'
                    '  xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"\n'
                    '  xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info">\n</xbel>\n')
    except OSError:
        pass


# --------------------------------------------------------------------------
# Recycle Bin (freedesktop trash: ~/.local/share/Trash and .Trash-UID on drives)
# --------------------------------------------------------------------------

# Network shares (core.NET_FS: SMB, NFS, sshfs) keep a .Trash-UID of their own too: `gio trash`,
# which the Explorer's Delete runs, makes one at the top of a share.  So their bins belong to the
# Recycle Bin (listing, size, Empty, Restore, Undo), but a sleeping or unreachable server can make
# any look at the share hang for a minute or more.  Hence (audit H-10):
#   - trash_dirs() (the default) = the home bin + the local drives' bins: no share is touched;
#   - trash_dirs(network=True) adds the shares' bins, each looked at through _net_bins (one look
#     per share at a time, given up after NET_TIMEOUT s): only for work that runs on a worker
#     thread (listing, size, emptying, undo);
#   - trash_full() is safe on the UI thread: local bins now, the shares' part from the last look
#     made on a worker thread (_kick_net_full).

MOUNTS = "/proc/self/mounts"
DRIVE_ROOTS = ("/run/media/", "/media/", "/mnt/")
NET_TIMEOUT = 2.0              # seconds a look at one share's bin may take before it is skipped
NET_FULL_TTL = 30.0            # the shares' "anything in the bin" answer is looked at again after this


def trash_dirs(network=False):
    """The Recycle Bin folders: ~/.local/share/Trash and the local drives' .Trash-UID; with
    `network` also the network shares' bins that answer within NET_TIMEOUT (a stalled share is
    left out this time).  `network` is for worker threads only: never call it on the UI thread."""
    dirs = [os.path.join(HOME, ".local/share/Trash")]
    for mount, net in _mount_points():
        if not net:
            dirs += [c for c, _full in _bins_on(mount, look_inside=False)]
        elif network:
            dirs += [c for c, _full in _net_bins(mount) or []]
    return dirs


def _bins_on(mount, look_inside=True):
    """[(bin folder, has items)] of this drive's own bins (.Trash-UID, .Trash/UID)."""
    out = []
    for cand in (os.path.join(mount, f".Trash-{UID}"), os.path.join(mount, ".Trash", str(UID))):
        files = os.path.join(cand, "files")
        if os.path.isdir(files):
            out.append((cand, _has_items(files) if look_inside else None))
    return out


def _has_items(folder):
    try:
        with os.scandir(folder) as it:
            return next(it, None) is not None
    except OSError:
        return False


_probe_lock = threading.Lock()
_probing = {}                  # share -> {"ev": Event, "r": result} of the look running now


def _net_bins(mount, timeout=None):
    """_bins_on(mount) for a network share, on a daemon thread of its own: the result, or None
    when it takes longer than `timeout` (the share is stalled).  One look per share at a time:
    a caller that comes while one runs waits for that one (so a stalled share never piles up
    threads, and two callers at once both get the bins)."""
    with _probe_lock:
        rec = _probing.get(mount)
        start = rec is None
        if start:
            rec = _probing[mount] = {"ev": threading.Event(), "r": None}
    if start:
        def work():
            try:
                rec["r"] = _bins_on(mount)
            except Exception:                  # noqa: BLE001 - a share that fails has no bin
                rec["r"] = []
            finally:
                with _probe_lock:
                    _probing.pop(mount, None)
                rec["ev"].set()
        threading.Thread(target=work, daemon=True, name="recycle-bin-share").start()
    if rec["ev"].wait(NET_TIMEOUT if timeout is None else timeout):
        return rec["r"]
    return None


_net_full = {"value": False, "at": 0.0, "running": False}
_full_listeners = []


def on_trash_full_change(fn):
    """fn() is called on the UI thread when the shares' part of trash_full() changes (needs
    core.init_async; the Explorer redraws the navigation pane, the Desktop its bin icon)."""
    if fn not in _full_listeners:
        _full_listeners.append(fn)


def trash_full():
    """Is anything in the Recycle Bin?  Safe on the UI thread: the home bin and the local drives'
    bins are looked at now (local disks only); the network shares' part is the answer of the last
    look on a worker thread, started here when it is older than NET_FULL_TTL or after
    trash_changed().  A stalled share never blocks the caller."""
    nets = []
    full = _has_items(os.path.join(HOME, ".local/share/Trash", "files"))
    for mount, net in _mount_points():
        if net:
            nets.append(mount)
        elif not full:
            full = any(f for _c, f in _bins_on(mount))
    if not nets:
        _net_full.update(value=False, at=time.monotonic())
        return full
    _kick_net_full(nets)
    return full or _net_full["value"]


def trash_changed():
    """Something was recycled, restored or emptied: the shares' bins are looked at again."""
    _net_full["at"] = 0.0
    nets = [m for m, net in _mount_points() if net]
    if nets:
        _kick_net_full(nets)


def _kick_net_full(nets):
    with _probe_lock:
        if _net_full["running"] or (_net_full["at"] and time.monotonic() - _net_full["at"] < NET_FULL_TTL):
            return
        _net_full["running"] = True

    def work():
        return any(any(f for _c, f in _net_bins(m) or []) for m in nets)

    def done(full):
        full = full is True
        changed = full != _net_full["value"]
        _net_full.update(value=full, at=time.monotonic(), running=False)
        if changed:
            for fn in list(_full_listeners):
                try:
                    fn()
                except Exception:              # noqa: BLE001 - a listener's fault is its own
                    pass
    if core._bridge is not None:
        core.run_async(work, done)
    else:                                      # no Qt loop (a command line): only the answer is kept
        def plain():
            try:
                r = work()
            except Exception:                  # noqa: BLE001
                r = False
            _net_full.update(value=r is True, at=time.monotonic(), running=False)
        threading.Thread(target=plain, daemon=True, name="recycle-bin-shares").start()


def _mount_points():
    """[(mount folder, is a network share)] of the mounted drives whose own Recycle Bin
    (.Trash-UID) counts.  Tests never see the machine's real drives: with
    NFUA_EXPLORER_FAKE_DRIVES the fake drives' mount folders (the same list This PC shows),
    otherwise none in a throwaway HOME, so a test's bin icon never depends on the real drives'
    bins and a test's Empty Recycle Bin can never reach them."""
    import devices                          # imports core itself
    import exwire
    fake = exwire.env("FAKE_DRIVES")
    if fake:
        try:
            with open(fake, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        return [(d["mount"], kind == "network") for kind in ("local", "network") for d in data.get(kind, [])
                if d.get("mount") and d.get("mounted", True)]
    if devices.in_test() and MOUNTS == "/proc/self/mounts":
        return []
    out = []
    try:
        with open(MOUNTS, encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) > 2 and parts[2] not in ("proc", "sysfs", "tmpfs", "devtmpfs", "cgroup2",
                                                       "autofs", "fuse.portal", "squashfs", "overlay"):
                    mp = parts[1].replace("\\040", " ")
                    if mp.startswith(DRIVE_ROOTS):
                        out.append((mp, parts[2] in core.NET_FS))
    except OSError:
        pass
    return out


class TrashEntry(core.Entry):
    __slots__ = ("orig", "deleted", "info")


def list_trash():
    """Entries of every Recycle Bin; .path is the file inside the bin, .orig where it came from.
    Worker threads only (network shares' bins are included)."""
    out = []
    for tdir in trash_dirs(network=True):
        files = os.path.join(tdir, "files")
        info = os.path.join(tdir, "info")
        base = os.path.dirname(os.path.dirname(tdir)) if tdir.endswith(f".Trash/{UID}") else os.path.dirname(tdir)
        try:
            names = os.listdir(files)
        except OSError:
            continue
        for name in names:
            path = os.path.join(files, name)
            inf = os.path.join(info, name + ".trashinfo")
            orig, deleted = "", 0
            try:
                cp = configparser.ConfigParser(interpolation=None)
                with open(inf, "r", encoding="utf-8", errors="surrogateescape") as _f:
                    cp.read_file(_f)
                orig = os.fsdecode(urllib.parse.unquote_to_bytes(cp.get("Trash Info", "Path", fallback="")))
                if orig and not orig.startswith("/"):
                    orig = os.path.join(base, orig)
                d = cp.get("Trash Info", "DeletionDate", fallback="")
                deleted = datetime.fromisoformat(d).timestamp() if d else 0
            except (configparser.Error, ValueError, OSError):
                pass
            e = core.make_entry(path)
            t = TrashEntry(os.path.basename(orig) or name, path, e.is_dir, e.size, deleted or e.mtime, e.link,
                           icon_=core.icon_name_for(orig or path, e.is_dir))
            t.orig, t.deleted, t.info = orig, deleted, inf
            out.append(t)
    return out


def trash_size():
    total = 0
    for tdir in trash_dirs(network=True):
        total += core.folder_stats([os.path.join(tdir, "files")], None)[0]
    return total


def restore_trash(entries):
    """Move trashed entries back.  Returns (restored paths, errors)."""
    done, errors = [], []
    for e in entries:
        target = e.orig
        if not target:
            errors.append(f"{e.name}: original location unknown")
            continue
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.lexists(target):
                target = core.unique_path(os.path.dirname(target), os.path.basename(target))
            shutil.move(e.path, target)
            try:
                os.unlink(e.info)
            except OSError:
                pass
            done.append(target)
        except OSError as ex:
            errors.append(f"{e.name}: {ex.strerror or ex}")
    return done, errors


def _delete_trash_entries(entries):
    errors, failed_infos = [], set()

    def _unlock_retry(fn, path, exc):
        if not isinstance(exc, PermissionError):
            raise exc
        target = path if fn in (os.open, os.scandir) else os.path.dirname(path)
        try:
            st = os.lstat(target)
            if st.st_uid == os.getuid() and not stat.S_ISLNK(st.st_mode):
                os.chmod(target, stat.S_IMODE(st.st_mode) | stat.S_IRWXU)
        except OSError:
            raise exc
        if fn in (os.open, os.scandir):
            return
        if fn is os.rmdir or fn is os.unlink or getattr(fn, "__qualname__", "").startswith("safe_rmtree."):
            fn(path)
        else:
            raise exc

    for e in entries:
        try:
            if not os.path.islink(e.path):
                core.safe_rmtree(e.path, onexc=_unlock_retry)
            else:
                os.unlink(e.path)
            try:
                os.unlink(e.info)
            except OSError:
                pass
        except OSError as ex:
            errors.append(f"{e.name}: {ex.strerror or ex}")
            if e.info:
                failed_infos.add(os.path.normpath(e.info))
    return errors, failed_infos


def delete_from_trash(entries):
    return _delete_trash_entries(entries)[0]


def empty_trash():
    errors, failed_infos = _delete_trash_entries(list_trash())
    for tdir in trash_dirs(network=True):
        files_dir = os.path.join(tdir, "files")
        for f in glob.glob(os.path.join(tdir, "info", "*.trashinfo")):
            if os.path.normpath(f) in failed_infos:
                continue
            stem = os.path.basename(f)[:-len(".trashinfo")]
            if os.path.lexists(os.path.join(files_dir, stem)):
                continue
            try:
                os.unlink(f)
            except OSError:
                pass
        if not any(os.path.normpath(p).startswith(os.path.normpath(tdir) + os.sep) for p in failed_infos):
            try:
                os.unlink(os.path.join(tdir, "directorysizes"))
            except OSError:
                pass
    return errors


def find_trashed(orig_paths, since):
    """Recycle Bin entries that came from these paths and were deleted after `since`."""
    want = set(orig_paths)
    return [t for t in list_trash() if t.orig in want and (not t.deleted or t.deleted >= since - 2)]


def trash_location_key(path, cfg=None):
    """Map a local path to its Recycle Bin location key ('home' or mountpoint path).
    For symlinks, resolves the parent directory so deleting a symlink on ~/ pointing to
    another drive uses the symlink's own location, never its target."""
    if not path:
        return "home"
    if os.path.islink(path):
        parent = os.path.realpath(os.path.dirname(os.path.abspath(path)))
        rp = os.path.join(parent, os.path.basename(path))
    else:
        rp = os.path.realpath(path)
    home_rp = os.path.realpath(HOME)
    if rp == home_rp or rp.startswith(home_rp + os.sep):
        return "home"
    mounts = [mp for mp, net in _mount_points() if not net]
    if cfg is not None:
        try:
            local, _ = core.list_drives(cfg, unlettered=True)
            for d in local:
                mp = d.get("mount")
                if mp and d.get("mounted") and not d.get("network"):
                    mounts.append(mp)
        except Exception:
            pass
    best = None
    for mp in mounts:
        rmp = os.path.realpath(mp)
        if rp == rmp or rp.startswith(rmp + os.sep):
            if best is None or len(rmp) > len(best):
                best = rmp
    return best or "home"


def trash_policy_for(cfg, loc_key):
    """Return {'max_mb': int_or_None, 'immediate': bool} for a trash location key."""
    limits = cfg.get("trash_limits") or {}
    entry = limits.get(loc_key) if isinstance(limits, dict) else None
    if not isinstance(entry, dict):
        return {"max_mb": None, "immediate": False}
    mb = entry.get("max_mb")
    try:
        mb = int(mb) if mb is not None else None
        if mb is not None and mb <= 0:
            mb = None
    except (TypeError, ValueError):
        mb = None
    return {"max_mb": mb, "immediate": bool(entry.get("immediate", False))}


def partition_trash_targets(cfg, paths):
    """Split `paths` into (to_trash, to_delete_immediately) per per-location Recycle Bin policy."""
    to_trash, to_imm = [], []
    for p in paths:
        pol = trash_policy_for(cfg, trash_location_key(p, cfg))
        (to_imm if pol["immediate"] else to_trash).append(p)
    return to_trash, to_imm


def _dir_size(path):
    try:
        return core.folder_stats([path], None)[0]
    except Exception:
        return 0


def trash_locations_info(cfg):
    """Per-location Recycle Bin descriptors for Recycle Bin Properties (importable by Desktop too)."""
    home_bin = os.path.join(HOME, ".local/share/Trash")
    home_free = None
    try:
        st = core._statvfs(HOME)
        home_free = st[1] if st else None
    except Exception:
        pass
    pol_h = trash_policy_for(cfg, "home")
    out = [{
        "key": "home",
        "label": "Home folder (C:)",
        "mount": HOME,
        "tdir": home_bin,
        "used": _dir_size(os.path.join(home_bin, "files")),
        "free": home_free,
        "max_mb": pol_h["max_mb"],
        "immediate": pol_h["immediate"],
    }]
    seen = {"home", os.path.realpath(HOME)}
    try:
        local, _net = core.list_drives(cfg, unlettered=True)
    except Exception:
        local = []
    for d in local:
        mp = d.get("mount")
        if not mp or d.get("kind") in ("os", "optical", "phone", "camera") or not d.get("mounted"):
            continue
        rmp = os.path.realpath(mp)
        if rmp in seen:
            continue
        seen.add(rmp)
        tdir = os.path.join(mp, f".Trash-{UID}")
        pol = trash_policy_for(cfg, rmp)
        out.append({
            "key": rmp,
            "label": d.get("name") or d.get("label") or os.path.basename(mp),
            "mount": mp,
            "tdir": tdir,
            "used": _dir_size(os.path.join(tdir, "files")) if os.path.isdir(tdir) else 0,
            "free": d.get("free"),
            "max_mb": pol["max_mb"],
            "immediate": pol["immediate"],
        })
    return out


def _entries_in_bin(tdir):
    files = os.path.join(tdir, "files")
    info = os.path.join(tdir, "info")
    if not os.path.isdir(files):
        return []
    out = []
    try:
        names = os.listdir(files)
    except OSError:
        return []
    for name in names:
        path = os.path.join(files, name)
        inf = os.path.join(info, name + ".trashinfo")
        deleted = 0
        try:
            cp = configparser.ConfigParser(interpolation=None)
            cp.read(inf, encoding="utf-8")
            d = cp.get("Trash Info", "DeletionDate", fallback="")
            deleted = datetime.fromisoformat(d).timestamp() if d else 0
        except (configparser.Error, ValueError, OSError):
            pass
        e = core.make_entry(path)
        size = _dir_size(path) if e.is_dir else e.size
        t = TrashEntry(name, path, e.is_dir, size, deleted or e.mtime, e.link)
        t.orig, t.deleted, t.info = "", deleted or e.mtime, inf
        out.append(t)
    out.sort(key=lambda x: (x.deleted or 0, x.name))
    return out


def _safe_trash_dir(tdir):
    """True iff `tdir` (and its files/ & info/ subdirs if present) is a real dir owned by UID (no symlinks)."""
    try:
        st = os.lstat(tdir)
    except OSError:
        return False
    if os.path.islink(tdir) or not os.path.isdir(tdir) or st.st_uid != UID:
        return False
    for sub in ("files", "info"):
        sp = os.path.join(tdir, sub)
        if os.path.lexists(sp):
            try:
                sst = os.lstat(sp)
            except OSError:
                return False
            if os.path.islink(sp) or not os.path.isdir(sp) or sst.st_uid != UID:
                return False
    return True


def enforce_trash_limits(cfg):
    """Evict oldest items from any Recycle Bin location whose size exceeds its `max_mb` cap."""
    evicted = 0
    for loc in trash_locations_info(cfg):
        cap_mb = loc.get("max_mb")
        if loc.get("immediate") or not cap_mb or not _safe_trash_dir(loc["tdir"]):
            continue
        cap_bytes = int(cap_mb) * 1024 * 1024
        entries = _entries_in_bin(loc["tdir"])
        used = sum(e.size for e in entries)
        if used <= cap_bytes:
            continue
        for e in entries:
            if used <= cap_bytes:
                break
            errs, _fi = _delete_trash_entries([e])
            if not errs:
                used -= e.size
                evicted += 1
    return evicted


# --------------------------------------------------------------------------
# Archives (7-Zip handles zip, 7z, rar, tar, gz, xz, iso, ...)
# --------------------------------------------------------------------------

ARCHIVE_EXT = (".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2",
               ".tar.zst", ".gz", ".xz", ".bz2", ".zst", ".cab", ".arj", ".lzh", ".001", ".jar", ".apk")
SEVENZIP = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")


def is_archive(name):
    low = name.lower()
    return any(low.endswith(x) for x in ARCHIVE_EXT)


def archive_stem(name):
    low = name.lower()
    for x in sorted(ARCHIVE_EXT, key=len, reverse=True):
        if low.endswith(x):
            return name[:-len(x)] or name
    return os.path.splitext(name)[0] or name


class ArchiveJob(QThread):
    """Extract or compress with 7-Zip / tar, with the same signals as core.FileJob."""
    progress = pyqtSignal(float, str, str)
    conflict = pyqtSignal(str, str)
    finished_job = pyqtSignal(list, list)

    def __init__(self, mode, sources, dest, fmt=None, parent=None):
        super().__init__(parent)
        self.mode, self.sources, self.dest, self.fmt = mode, list(sources), dest, fmt
        self.cancelled = False
        self.proc = None
        self.created, self.errors = [], []
        self.created_mtimes = {}
        self.no_undo = False
        import threading
        self._ev, self._answer, self._always, self.asking = threading.Event(), "skip", None, False
        self.failed = []                # items 7-Zip reported as not extracted (its own names)
        self.members, self.strip, self.pwd = None, "", None    # extract: only these entries, ...
        self.targets = []                  # extract: the folder each archive went into

    def headline(self):
        n = len(self.sources)
        verb = "Extracting" if self.mode == "extract" else "Compressing"
        return f"{verb} {n} item{'s' if n != 1 else ''}"

    # ---- the Replace or Skip question, as core.FileJob asks it
    def answer(self, choice="skip", always=False):
        if always:
            self._always = choice
        self._answer = choice
        self._ev.set()

    def _ask(self, src, dst):
        if self._always:
            return self._always
        self._ev.clear()
        self.asking = True
        self.conflict.emit(src, dst)
        while not self._ev.wait(0.25):
            if self.cancelled:
                break
        self.asking = False
        return "skip" if self.cancelled else self._answer

    def cancel(self):
        self.cancelled = True
        self._answer = "skip"
        self._ev.set()
        if self.proc is not None:
            try:
                self.proc.terminate()
            except OSError:
                pass

    def _spawn(self, args, **kw):
        """Start a process; if Cancel came before or while starting it, stop it at once
        (cancel() can only terminate a process that already exists)."""
        if self.cancelled:
            return None
        self.proc = subprocess.Popen(args, **kw)
        if self.cancelled:
            try:
                self.proc.terminate()
            except OSError:
                pass
        return self.proc

    def _pipe(self, args, name, cwd=None, feed=None):
        """feed: text for the program's standard input (the password: never an argument)."""
        if self._spawn(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       stdin=subprocess.DEVNULL if feed is None else subprocess.PIPE,
                       text=True, errors="replace", bufsize=1, cwd=cwd) is None:
            return False
        proc = self.proc
        try:
            if feed is not None:
                try:
                    proc.stdin.write(feed)
                    proc.stdin.close()
                except OSError:
                    pass
            tail = []
            buf = ""
            while True:
                ch = proc.stdout.read(1)
                if not ch:
                    break
                if ch in "\r\n\b":
                    m = re.search(r"(\d+)%", buf)
                    if m:
                        self.progress.emit(int(m.group(1)) / 100.0, self.headline(), f"Name: {name}")
                    elif buf.strip():
                        tail.append(buf.strip())
                        tail = tail[-6:]
                        m = re.match(r"ERROR: (.+?) : (.+)$", buf.strip())     # "ERROR: CRC Failed : folder/file"
                        if m:
                            self.failed.append(m.group(2).split(" : ", 1)[0])
                    buf = ""
                else:
                    buf += ch
            rc = proc.wait()
            if rc != 0 and not self.cancelled:
                self.errors.append(f"{name}: " + ("; ".join(t for t in tail if "ERROR" in t or "rror" in t)
                                                  or f"7-Zip stopped with code {rc}"))
            return rc == 0
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass

    def _extract_one(self, src):
        """7-Zip never writes into the destination itself: it extracts into a fresh folder next
        to it, that folder is checked (links leading out and special files are removed), and
        only then its items are moved over, under a free name when one is taken."""
        import tempfile
        name = os.path.basename(src)
        import archive
        info = archive.inspect(src, self.pwd)
        if info["bomb"] and not getattr(self, "allow_bomb", False):
            raise archive.ArchiveError(f"{name} looks like a decompression bomb; extraction refused")
        target, strip = self.dest, self.strip
        if self.fmt == "folder":
            target = os.path.join(self.dest, archive_stem(name))
            if os.path.lexists(target) and (os.path.islink(target) or not os.path.isdir(target)):
                target = core.unique_path(self.dest, archive_stem(name))
        elif self.fmt == "smart":                  # Extract here: the same rule as for zip and tar
            target, strip = archive.here_target(info["entries"], self.dest, name, core.unique_path)
        elif os.path.islink(target):
            raise archive.ArchiveError(f"A link named '{os.path.basename(target)}' is in the way")
        fresh = not os.path.lexists(target)
        if fresh:
            self.created.append(target)
        os.makedirs(target, exist_ok=True)
        self.targets.append(target)
        del self.failed[:]
        hold = tempfile.mkdtemp(prefix=".nfx-extract-", dir=target)
        try:
            self.progress.emit(-1.0, self.headline(), f"Name: {name}")
            args = [SEVENZIP, "x", "-y", "-spd", "-bsp1", "-bso0", f"-o{hold}", "--", src]
            self._pipe(args + [m for m in (self.members or [])], name, feed=(self.pwd or "") + "\n")
            if self.cancelled:
                return
            root = os.path.realpath(hold)
            # what 7-Zip could not extract (wrong password, damaged data, a method it does not
            # know) it still leaves as a broken or empty file: such a file is never handed over
            for rel in self.failed:
                p = os.path.join(hold, rel)
                rp = os.path.realpath(os.path.dirname(p))
                if (rp == root or rp.startswith(root + os.sep)) and os.path.isfile(p) and not os.path.islink(p):
                    os.unlink(p)
            base = os.path.join(hold, strip) if strip else hold
            if os.path.islink(base):
                raise archive.ArchiveError(f"{strip}: link pointing outside the archive, left out")
            real_base = os.path.realpath(base)
            if not (real_base == root or real_base.startswith(root + os.sep)):
                raise archive.ArchiveError("archive root escapes holding folder")
            if os.path.isdir(base):
                for dp, dn, fn in os.walk(base):
                    for n in dn + fn:
                        p = os.path.join(dp, n)
                        st = os.lstat(p)
                        if os.path.islink(p):
                            rp = os.path.realpath(p)
                            if (os.path.isabs(os.readlink(p))
                                    or not (rp == real_base or rp.startswith(real_base + os.sep))):
                                os.unlink(p)
                                self.errors.append(f"{n}: link pointing outside the archive, left out")
                                if n in dn:
                                    dn.remove(n)
                        elif not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                            os.unlink(p)
                            self.errors.append(f"{n}: not a file or folder, left out")
                        elif st.st_mode & 0o7000:
                            os.chmod(p, stat.S_IMODE(st.st_mode) & 0o777)
                new_items = [] if target not in self.created else None
                self._merge(base, target, created_out=new_items)
                if new_items:
                    self.created.extend(new_items)
        finally:
            if os.path.basename(hold).startswith(".nfx-extract-") and os.path.dirname(hold) == target:
                shutil.rmtree(hold, ignore_errors=True)
            if fresh and self.failed and not any(fn for _dp, _dn, fn in os.walk(target)):
                # nothing good came out: the folder made for this archive does not stay behind
                # (only folders this job made, and only empty ones: removed bottom up, never rmtree)
                for dp, _dn, _fn in os.walk(target, topdown=False):
                    try:
                        os.rmdir(dp)
                    except OSError:
                        pass
                if not os.path.lexists(target):
                    self.created = [c for c in self.created if c != target and not c.startswith(target + os.sep)]
                    self.targets = [t for t in self.targets if t != target]

    def _merge(self, base, target, created_out=None):
        """Move the checked items into the destination; an existing file is only replaced
        after the Replace or Skip question."""
        new_dirs = []

        def _under_new(p):
            return any(p == d or p.startswith(d + os.sep) for d in new_dirs)

        for dp, dn, fn in os.walk(base):
            rel = os.path.relpath(dp, base)
            tdir = target if rel == "." else os.path.join(target, rel)
            if os.path.lexists(tdir) and (os.path.islink(tdir) or not os.path.isdir(tdir)):
                self.errors.append(f"{rel}: a file with this name is in the way")
                dn[:] = []
                continue
            dir_existed = os.path.lexists(tdir)
            os.makedirs(tdir, exist_ok=True)
            if created_out is not None and not dir_existed and rel != "." and not _under_new(tdir):
                new_dirs.append(tdir)
                created_out.append(tdir)
            links = [n for n in dn if os.path.islink(os.path.join(dp, n))]
            dn[:] = [n for n in dn if n not in links]
            for n in sorted(fn + links):
                if self.cancelled:
                    return
                src, dst = os.path.join(dp, n), os.path.join(tdir, n)
                try:
                    existed = os.path.lexists(dst)
                    if existed:
                        if os.path.isdir(dst) and not os.path.islink(dst):
                            raise OSError("a folder with this name is in the way")
                        choice = self._ask(src, dst)
                        if choice == "skip":
                            continue
                        if choice == "keep":
                            dst = core.unique_path(tdir, n)
                            existed = False
                    os.replace(src, dst)
                    if created_out is not None and not existed and not _under_new(dst):
                        created_out.append(dst)
                except OSError as ex:
                    self.errors.append(f"{n}: {ex.strerror or ex}")

    def run(self):
        try:
            if self.cancelled:                     # cancelled while waiting in the queue
                pass
            elif self.mode == "extract":
                for src in self.sources:
                    if self.cancelled:
                        break
                    self._extract_one(src)
            else:
                import archive
                dest, fmt = self.dest, self.fmt
                folder = os.path.dirname(self.sources[0])
                rel = [os.path.relpath(s, folder) for s in self.sources]
                name = os.path.basename(dest)
                part = archive._part_name(dest)
                if os.path.lexists(part):
                    try:
                        os.unlink(part)
                    except OSError:
                        pass
                self.progress.emit(-1.0, self.headline(), f"Name: {name}")
                try:
                    ok = False
                    if fmt == "tar.gz":
                        p = self._spawn(["tar", "-czf", part, "--"] + rel, cwd=folder,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                        text=True, errors="replace")
                        _out, err = p.communicate() if p else ("", "")
                        if p and p.returncode != 0 and not self.cancelled:
                            self.errors.append(f"{name}: {err.strip()[:300]}")
                        ok = bool(p and p.returncode == 0 and not self.cancelled and os.path.isfile(part))
                    else:
                        ok = self._pipe([SEVENZIP, "a", "-spd", "-snl", "-bsp1", "-bso0",
                                         "-t" + ("7z" if fmt == "7z" else "zip"),
                                         part, "--"] + rel, name, cwd=folder)
                        ok = ok and not self.cancelled and os.path.isfile(part)
                    if ok:
                        if os.path.lexists(dest):
                            dest = core.unique_path(os.path.dirname(dest), name)
                        os.replace(part, dest)
                        self.dest = dest
                        self.created.append(dest)
                finally:
                    if os.path.lexists(part):
                        try:
                            os.unlink(part)
                        except OSError:
                            pass
        except Exception as e:                     # noqa: BLE001
            self.errors.append(str(e))
        if not self.no_undo and self.created:
            mtimes = {}
            for p in self.created:
                try:
                    st = os.lstat(p)
                    if stat.S_ISREG(st.st_mode):
                        mtimes[p] = st.st_mtime_ns
                except OSError:
                    pass
            self.created_mtimes = mtimes
        self.finished_job.emit(self.created, self.errors)


# --------------------------------------------------------------------------
# Undo / redo of file operations
# --------------------------------------------------------------------------

class UndoStack:
    """Records finished operations; each record knows how to reverse itself.

    kinds:  move   [(src, dst)]       undo: move dst back to src
            copy   [dst]              undo: dst to the Recycle Bin
            rename [(old, new)]       undo: rename back
            create [path]             undo: path to the Recycle Bin (only while still empty)
            trash  [orig paths], t    undo: restore those from the Recycle Bin"""

    def __init__(self):
        self.done, self.undone = [], []

    def push(self, kind, items, **extra):
        if items:
            self.done.append(dict(kind=kind, items=list(items), **extra))
            self.done = self.done[-100:]
            self.undone.clear()

    @staticmethod
    def describe(rec):
        n = len(rec["items"])
        what = {"move": "Move", "copy": "Copy", "rename": "Rename", "create": "New item",
                "trash": "Delete"}[rec["kind"]]
        return f"{what} ({n} item{'s' if n != 1 else ''})" if n != 1 else what

    @staticmethod
    def _move(pairs):
        done, errors = [], []
        for src, dst in pairs:
            try:
                if os.path.lexists(dst):
                    raise OSError(f"'{os.path.basename(dst)}' already exists")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.move(src, dst)
                done.append(dst)
            except OSError as e:
                errors.append(f"{os.path.basename(src)}: {e.strerror or e}")
        return done, errors

    @staticmethod
    def _filled_folder(p):
        """True for a real folder (not a link to one) with anything in it, or one that cannot be
        read (then it cannot be shown to be empty)."""
        if os.path.islink(p) or not os.path.isdir(p):
            return False
        try:
            with os.scandir(p) as it:
                return next(it, None) is not None
        except OSError:
            return True

    @staticmethod
    def _edited_created_file(p, rec):
        """True when a created regular file (not a symlink) was edited/filled since creation."""
        if os.path.islink(p) or not os.path.isfile(p):
            return False
        try:
            st = os.lstat(p)
        except OSError:
            return True
        orig_sz = (rec.get("sizes") or {}).get(p, 0)
        orig_mt = (rec.get("mtimes") or {}).get(p)
        if st.st_size != orig_sz:
            return True
        if orig_mt is not None and st.st_mtime_ns != orig_mt:
            return True
        return False

    @classmethod
    def reverse(cls, rec):
        """Undo one record.  Returns (redo record or None, touched paths, errors)."""
        k, items = rec["kind"], rec["items"]
        if k == "move":
            done, errors = cls._move([(d, s) for s, d in items])
            return dict(rec), done, errors
        if k == "rename":
            done, errors = core.rename_pairs([(n, o) for o, n in items])
            redo = dict(rec, items=[(o, n) for n, o in done]) if done else None
            return redo, [o for _n, o in done], errors
        if k in ("copy", "create"):
            t0 = time.time()
            live = [p for p in items if os.path.lexists(p)]
            errors = []
            if k == "create":
                # a new folder or file that has been filled/edited since is no longer "the new item":
                # Undo leaves it alone, it never takes the user's work along
                full = [p for p in live if cls._filled_folder(p)]
                edited = [p for p in live if p not in full and cls._edited_created_file(p, rec)]
                skip = set(full) | set(edited)
                live = [p for p in live if p not in skip]
                errors += [f"{os.path.basename(p)}: the folder is not empty any more, left as it is"
                           for p in full]
                errors += [f"{os.path.basename(p)}: the file is not empty any more, left as it is"
                           for p in edited]
            elif k == "copy" and rec.get("mtimes"):
                mtimes = rec["mtimes"]
                modified = []
                for p in live:
                    if p in mtimes and not os.path.islink(p) and os.path.isfile(p):
                        try:
                            if os.lstat(p).st_mtime_ns != mtimes[p]:
                                modified.append(p)
                        except OSError:
                            modified.append(p)
                if modified:
                    mod_set = set(modified)
                    live = [p for p in live if p not in mod_set]
                    errors += [f"{os.path.basename(p)}: the file has been modified since, left as it is"
                               for p in modified]
            for i in range(0, len(live), 500):     # many items of a merge: argv stays small
                r = _run(["gio", "trash", "--"] + live[i:i + 500])
                if r is not None and r.returncode != 0:
                    errors.append(r.stderr.strip()[:300])
            return dict(rec, trashed_at=t0), [os.path.dirname(p) for p in live], errors
        if k == "trash":
            done, errors = restore_trash(find_trashed(items, rec.get("t", 0)))
            return dict(rec), done, errors
        return None, [], ["Unknown operation"]

    @classmethod
    def replay(cls, rec):
        """Redo one record that was undone."""
        k, items = rec["kind"], rec["items"]
        if k == "move":
            done, errors = cls._move(items)
            return done, errors
        if k == "rename":
            done, errors = core.rename_pairs(items)
            return [n for _o, n in done], errors
        if k in ("copy", "create"):
            done, errors = restore_trash(find_trashed(items, rec.get("trashed_at", 0)))
            return done, errors
        if k == "trash":
            live = [p for p in items if os.path.lexists(p)]
            r = _run(["gio", "trash", "--"] + live) if live else None
            rec["t"] = time.time()
            return [os.path.dirname(p) for p in live], [] if r is None or r.returncode == 0 else [r.stderr[:300]]
        return [], ["Unknown operation"]


# --------------------------------------------------------------------------
# Extra right-click actions from action files (.desktop files with "Actions=")
# The folder name is the standard kio/servicemenus directory used by action files (e.g. Desktop).
# --------------------------------------------------------------------------

def _servicemenu_dirs():
    dirs = [os.path.join(HOME, ".local/share/kio/servicemenus")]
    for d in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        dirs.append(os.path.join(d, "kio/servicemenus"))
    return dirs


_SM_CACHE = {"t": 0, "items": []}


def _sm_runnable(cmd, de, act):
    """False when the action's program is not installed, or the file is for another desktop."""
    try:
        prog = exec_tokens(cmd)[0][0]       # the same reading run_service_action uses
    except (ValueError, IndexError):
        return False
    try_exec = act.get("TryExec") or de.get("TryExec")
    for p in filter(None, (prog, try_exec)):
        if not (shutil.which(p) or (os.path.isabs(p) and os.access(p, os.X_OK))):
            return False
    only = [d for d in de.get("OnlyShowIn", "").split(";") if d]
    return not only or any(core.desktop_is(d) for d in only)


def service_menus():
    """[{name, icon, exec, mimes, submenu, min, max}] from every service menu file."""
    if time.time() - _SM_CACHE["t"] < 30:
        return _SM_CACHE["items"]
    out, seen = [], set()
    for d in _servicemenu_dirs():
        for f in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            base = os.path.basename(f)
            if base in seen:
                continue
            seen.add(base)
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            cp.optionxform = str
            try:
                cp.read(f, encoding="utf-8")
            except (configparser.Error, OSError):
                continue
            if "Desktop Entry" not in cp:
                continue
            de = cp["Desktop Entry"]
            mimes = [m.strip() for m in (de.get("MimeType", "") + ";" + de.get("ServiceTypes", "")).split(";")
                     if m.strip() and not m.startswith("KonqPopupMenu")]
            sub = de.get("X-KDE-Submenu", "")
            for act in [a.strip() for a in de.get("Actions", "").split(";") if a.strip()]:
                sec = f"Desktop Action {act}"
                if sec not in cp:
                    continue
                a = cp[sec]
                if "Exec" not in a or not _sm_runnable(a["Exec"], de, a):
                    continue
                out.append({"name": a.get("Name", act), "icon": a.get("Icon", de.get("Icon", "")),
                            "exec": a["Exec"], "file": f, "mimes": mimes or ["all/all"], "submenu": sub,
                            "min": int(de.get("X-KDE-MinNumberOfUrls", "0") or 0),
                            "max": int(de.get("X-KDE-MaxNumberOfUrls", "0") or 0)})
    _SM_CACHE.update(t=time.time(), items=out)
    return out


def _mime_matches(mime, is_dir, patterns):
    for pat in patterns:
        if pat in ("all/all", "*", "application/octet-stream" if False else "\0"):
            return True
        if pat == "all/allfiles" and not is_dir:
            return True
        if pat == "inode/directory" and is_dir:
            return True
        if pat.endswith("/*") and mime.startswith(pat[:-1]):
            return True
        if pat == mime:
            return True
    return False


def service_actions_for(entries):
    from PyQt6.QtCore import QMimeDatabase
    db = QMimeDatabase()
    infos = [(db.mimeTypeForFile(e.path).name(), e.is_dir) for e in entries]
    out = []
    for a in service_menus():
        if a["min"] and len(entries) < a["min"] or a["max"] and len(entries) > a["max"]:
            continue
        if all(_mime_matches(m, d, a["mimes"]) for m, d in infos):
            out.append(a)
    return out


def exec_tokens(cmd):
    """Split an Exec line the Desktop Entry way: blanks separate arguments, "..." quotes (inside,
    a backslash escapes the next character), '...' quotes literally (accepted, as KDE does),
    a backslash outside quotes escapes the next character.  Returns [(text, quoted)]; quoted is
    True when any part of the argument was quoted.  ValueError on an open quote."""
    out, cur, quoted, have, i, n = [], [], False, False, 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c in " \t\n":
            if have:
                out.append(("".join(cur), quoted))
            cur, quoted, have = [], False, False
            i += 1
        elif c == '"':
            j, quoted, have = i + 1, True, True
            while j < n and cmd[j] != '"':
                if cmd[j] == "\\" and j + 1 < n:
                    j += 1
                cur.append(cmd[j])
                j += 1
            if j >= n:
                raise ValueError("open quote in Exec")
            i = j + 1
        elif c == "'":
            j = cmd.find("'", i + 1)
            if j < 0:
                raise ValueError("open quote in Exec")
            cur.append(cmd[i + 1:j])
            quoted, have, i = True, True, j + 1
        elif c == "\\" and i + 1 < n:
            cur.append(cmd[i + 1])
            have, i = True, i + 2
        else:
            cur.append(c)
            have, i = True, i + 1
    if have:
        out.append(("".join(cur), quoted))
    return out


def exec_argv(cmd, paths, icon="", name="", location=""):
    """The argument list of an Exec line for these files, without any shell: every file name is
    one argument as it is (spaces, quotes, $, ;, newlines, control characters and % in a name
    stay plain text).  %F / %U standing alone become one argument per file, %f / %u the first
    file, %i "--icon <icon>", %c the name, %k the file the action came from, %% a percent sign;
    old codes (%d %D %n %N %v %m) are dropped.  Each code is read once from the Exec line
    itself, never from text a code put in.  A quoted argument keeps its codes as they are
    (the specification does not allow them there; expanding a name into e.g. `sh -c "... %f"`
    would make the name shell code)."""
    urls = ["file://" + urllib.parse.quote(p) for p in paths]
    one = {"f": paths[:1], "u": urls[:1], "c": [name] if name else [], "k": [location] if location else []}
    argv = []
    for text, quoted in exec_tokens(cmd):
        if quoted:
            argv.append(text.replace("%%", "%"))
            continue
        if text in ("%F", "%U"):
            argv.extend(paths if text == "%F" else urls)
            continue
        if text == "%i":
            if icon:
                argv += ["--icon", icon]
            continue
        if len(text) == 2 and text[0] == "%" and text[1] in "fuckdDnNvm":
            argv.extend(one.get(text[1], []))
            continue
        out, i = [], 0
        while i < len(text):
            if text[i] == "%" and i + 1 < len(text):
                code = text[i + 1]
                if code == "%":
                    out.append("%")
                elif code in "fF":
                    out.append(paths[0] if paths else "")
                elif code in "uU":
                    out.append(urls[0] if urls else "")
                elif code in "ck":
                    out.extend(one[code])
                # %i and the old codes inside an argument: dropped
                i += 2
            else:
                out.append(text[i])
                i += 1
        argv.append("".join(out))
    return argv


def run_service_action(action, paths):
    """Start a service-menu action for these files: its own program with an argument list,
    never `sh -c` (a file name could otherwise run commands)."""
    try:
        argv = exec_argv(action["exec"], list(paths), action.get("icon", ""), action.get("name", ""),
                         action.get("file", ""))
    except ValueError:
        return False
    if not argv:
        return False
    return core._spawn(argv, cwd=os.path.dirname(paths[0]) if paths else None)


# --------------------------------------------------------------------------
# Disk images
# --------------------------------------------------------------------------

IMAGE_EXT = (".iso", ".img")


def mount_image(path):
    """Attach a disk image read-only and mount it.  Returns (mount point, error)."""
    r = _run(["udisksctl", "loop-setup", "-r", "--no-user-interaction", "-f", path], timeout=30)
    m = re.search(r"as (/dev/loop\d+)", r.stdout)
    if not m:
        return None, (r.stderr or r.stdout).strip() or "Could not attach the image"
    dev = m.group(1)
    for _ in range(20):                   # it is often mounted automatically
        mp = _mount_of(dev)
        if mp:
            return mp, None
        time.sleep(0.15)
    r = _run(["udisksctl", "mount", "--no-user-interaction", "-b", dev], timeout=30)
    m = re.search(r" at (.+?)\.?$", r.stdout.strip())
    if m:
        return m.group(1), None
    mp = _mount_of(dev)
    return (mp, None) if mp else (None, (r.stderr or r.stdout).strip() or "Could not mount the image")


def _mount_of(dev):
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if parts and parts[0] == dev:
                    return parts[1].replace("\\040", " ")
    except OSError:
        pass
    return None


def image_loop_devices(path):
    """Loop devices that have this image file attached."""
    out = []
    for back in glob.glob("/sys/block/loop*/loop/backing_file"):
        try:
            with open(back, encoding="utf-8") as f:
                if os.path.realpath(f.read().strip()) == os.path.realpath(path):
                    out.append("/dev/" + back.split("/")[3])
        except OSError:
            pass
    return out


def unmount_image(path=None, dev=None):
    devs = [dev] if dev else image_loop_devices(path)
    errors = []
    for d in devs:
        if _mount_of(d):
            r = _run(["udisksctl", "unmount", "--no-user-interaction", "-b", d])
            if r.returncode != 0:
                errors.append(r.stderr.strip())
                continue
        _run(["udisksctl", "loop-delete", "--no-user-interaction", "-b", d])
    return "; ".join(errors)


# --------------------------------------------------------------------------
# Network: PCs and SMB shares
# --------------------------------------------------------------------------

import exwire as _EW                                   # noqa: E402
NET_DIR = _EW.cache_path("net")


def known_hosts(cfg):
    hosts = list(cfg.get("hosts", {}).keys())
    try:
        with open("/etc/fstab", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*//([^/\s]+)/", line)
                if m and m.group(1) not in hosts:
                    hosts.append(m.group(1))
    except OSError:
        pass
    for h in cfg.get("net_hosts", []):
        if h not in hosts:
            hosts.append(h)
    return hosts


def discover_hosts(cfg, timeout=4):
    """Known PCs plus the ones that answer a NetBIOS broadcast."""
    hosts = known_hosts(cfg)
    r = _run(["nmblookup", "-M", "--", "-"], timeout=timeout)
    for line in r.stdout.splitlines():
        m = re.match(r"(\d+\.\d+\.\d+\.\d+)\s", line)
        if m and m.group(1) not in hosts:
            hosts.append(m.group(1))
    return hosts


def list_shares(host, timeout=10):
    """[(name, comment)] of the disk shares a PC offers to a guest.  Raises OSError."""
    if not shutil.which("smbclient"):
        raise OSError("smbclient is not installed")
    r = _run(["smbclient", "-L", f"//{host}", "-N", "-g"], timeout=timeout)
    shares = []
    for line in r.stdout.splitlines():
        parts = line.split("|")
        if len(parts) >= 2 and parts[0] == "Disk" and not parts[1].endswith("$"):
            shares.append((parts[1], parts[2] if len(parts) > 2 else ""))
    if not shares and r.returncode != 0:
        raise OSError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                      else f"{host} does not answer")
    return shares


def share_mount_point(host, share):
    """Where //host/share is mounted already (fstab or by us), else None."""
    want = f"//{host}/{share}".lower()
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) > 2 and parts[2] in ("cifs", "smb3", "smbfs"):
                    if parts[0].replace("\\040", " ").lower() == want:
                        return parts[1].replace("\\040", " ")
    except OSError:
        pass
    try:
        with open("/etc/fstab", encoding="utf-8") as f:     # automount entries not mounted yet
            for line in f:
                parts = line.split()
                if len(parts) > 2 and parts[0].replace("\\040", " ").lower() == want:
                    return parts[1].replace("\\040", " ")
    except OSError:
        pass
    return None


# (\\\\server\\share used to be mounted here with sudo mount -t cifs; since 2026-11-20 it goes
# through gvfs in user space: netmap.mount, explorer_features.open_share)


NET_URL = re.compile(r"(smb|sftp|ssh|ftp)://", re.I)


def is_net_url(text):
    """True for the network addresses the Explorer takes from outside (run.py, the socket's OPEN):
    smb://, sftp://, ssh://, ftp:// and the UNC form \\\\server\\share."""
    t = (text or "").strip()
    return t.startswith("\\\\") or bool(NET_URL.match(t))


def parse_net_url(text):
    """smb://host/share/path, \\\\host\\share\\path, sftp://user@host/path (also ftp://, which
    cannot be opened: go_network_address says so) -> dict or None."""
    t = text.strip()
    if t.startswith("\\\\"):
        t = "smb://" + t[2:].replace("\\", "/")
    m = re.match(
        r"(smb|sftp|ssh|ftp)://(?:([^@/]+)@)?(\[[^\[\]]+\]|[^/:\[\]\s]+)(?::(\d+))?(/.*)?$",
        t,
        re.I,
    )
    if not m:
        return None
    scheme, user, raw_host, port, rest = m.groups()
    if raw_host.startswith("[") and raw_host.endswith("]"):
        bare_host, _ = _normalize_sftp_host(raw_host)
        if bare_host is None:
            return None
        host = bare_host
    else:
        host = raw_host
    parts = [urllib.parse.unquote(p) for p in (rest or "/").split("/") if p]
    return {"scheme": scheme.lower(), "user": user, "host": host, "port": port, "parts": parts}


def _has_bad_chars(value):
    return any(ord(c) < 32 or ord(c) == 127 or c.isspace() or c in "/\\?#@[]" for c in value)


def _normalize_sftp_host(host):
    """Return (bare_host, uri_host) for a validated hostname/IPv4/IPv6 literal, else (None, None)."""
    if not isinstance(host, str):
        return None, None
    h = host.strip()
    if not h or host != h:
        return None, None
    bracketed = h.startswith("[") and h.endswith("]")
    bare = h[1:-1] if bracketed else h
    if not bare or ".." in bare or _has_bad_chars(bare):
        return None, None
    if ":" in bare:
        addr = bare.split("%", 1)[0]
        try:
            ipaddress.IPv6Address(addr)
        except ValueError:
            return None, None
        return bare, f"[{bare}]"
    if bracketed:
        return None, None
    return bare, bare


def _validate_sftp_user(user):
    """Return (normalized_user, error) for an optional SFTP username."""
    if user is None or user == "":
        return "", None
    if not isinstance(user, str) or ".." in user or _has_bad_chars(user):
        return None, f"Invalid SFTP user: {user!r}"
    return user, None


def _validate_sftp_port(port):
    """Return (port_str, error) for an optional SFTP port (1..65535)."""
    if port is None or port == "":
        return "", None
    if isinstance(port, bool):
        return None, f"Invalid SFTP port: {port!r}"
    if isinstance(port, int):
        p = port
    elif isinstance(port, str) and port.isascii() and port.isdigit():
        p = int(port)
    else:
        return None, f"Invalid SFTP port: {port!r}"
    if not (1 <= p <= 65535):
        return None, f"Invalid SFTP port: {port!r}"
    return str(p), None


def _validate_sftp_remote(remote):
    """Validate remote path has no NUL bytes or '..' traversal components."""
    if remote is None:
        return "/", None
    if not isinstance(remote, str) or "\0" in remote:
        return None, f"Invalid remote path: {remote!r}"
    norm = remote.replace("\\", "/")
    if ".." in norm.split("/"):
        return None, f"Invalid remote path: {remote}"
    return remote or "/", None


def _c_locale_env():
    """Environment copy forcing English output from gio regardless of session locale."""
    env = {k: v for k, v in os.environ.items() if k not in ("LANGUAGE", "LC_MESSAGES")}
    env["LC_ALL"] = "C.UTF-8"
    return env


def _sftp_uri(user, host, port):
    """Build the enclosing sftp:// root URI for gio mount."""
    u, err_u = _validate_sftp_user(user)
    if err_u:
        raise ValueError(err_u)
    bare_host, uri_host = _normalize_sftp_host(host)
    if bare_host is None:
        raise ValueError(f"Invalid SFTP host: {host!r}")
    p, err_p = _validate_sftp_port(port)
    if err_p:
        raise ValueError(err_p)
    auth = f"{urllib.parse.quote(u, safe='')}@" if u else ""
    port_part = f":{p}" if p else ""
    return f"sftp://{auth}{uri_host}{port_part}/"


def _hosts_equal(a, b):
    """Compare two normalized bare hostnames / IPv6 addresses."""
    if not a or not b:
        return False
    if a.lower() == b.lower():
        return True
    if ":" in a and ":" in b:
        try:
            return ipaddress.IPv6Address(a.split("%", 1)[0]) == ipaddress.IPv6Address(b.split("%", 1)[0])
        except ValueError:
            return False
    return False


def _gvfs_sftp_path(user, host, port):
    """Resolve an existing gvfs-fuse folder for an sftp mount, else None."""
    import netmap as NM
    bare_host, _ = _normalize_sftp_host(host)
    if not bare_host:
        return None
    want_user, err_u = _validate_sftp_user(user)
    want_port_raw, err_p = _validate_sftp_port(port)
    if err_u or err_p:
        return None
    want_port = want_port_raw if want_port_raw and want_port_raw != "22" else ""
    d = NM.gvfs_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return None
    fallback = None
    for name in names:
        if not name.lower().startswith("sftp:"):
            continue
        kv = {}
        for part in name[5:].split(","):
            k, sep, v = part.partition("=")
            if sep:
                kv[k.strip().lower()] = urllib.parse.unquote(v.strip())
        got_host_raw = kv.get("host", "").strip()
        if not got_host_raw:
            continue
        got_host, _ = _normalize_sftp_host(got_host_raw)
        if not got_host or not _hosts_equal(got_host, bare_host):
            continue
        got_port = kv.get("port", "")
        if want_port:
            if got_port != want_port:
                continue
        elif got_port and got_port != "22":
            continue
        got_user = kv.get("user", "")
        if want_user:
            if got_user == want_user:
                return os.path.join(d, name)
        else:
            if not got_user:
                return os.path.join(d, name)
            if fallback is None:
                fallback = os.path.join(d, name)
    return fallback


def _gio_sftp_local_path(uri):
    """Ask `gio info` for the local gvfs-fuse path of a mounted sftp URI, else None."""
    r = _run(["gio", "info", uri], timeout=10, stdin=subprocess.DEVNULL, env=_c_locale_env())
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        m = re.match(r"^\s*local path:\s*(.+?)\s*$", line, re.I)
        if m and os.path.isdir(m.group(1)):
            return m.group(1)
    return None


def _gio_error_text(r):
    """Return (whole_output, last_error_line) without gvfs volume-monitor proxy noise."""
    def _clean(text):
        return [l.strip() for l in (text or "").splitlines()
                if l.strip() and not l.startswith("Error creating proxy")]
    err_lines = _clean(r.stderr)
    out_lines = _clean(r.stdout)
    whole = "\n".join(out_lines + err_lines)
    last = (err_lines or out_lines)[-1] if (err_lines or out_lines) else ""
    return whole, re.sub(r"^gio: (\S+: )?", "", last)


def _mount_sftp_gio(user, host, port, remote="/"):
    """Mount an sftp:// location via gvfs (`gio mount`) and return (local_path, error)."""
    import netmap as NM
    uri = _sftp_uri(user, host, port)
    mp = _gvfs_sftp_path(user, host, port)
    if not mp:
        r = _run(["gio", "mount", uri], timeout=25, stdin=subprocess.DEVNULL, env=_c_locale_env())
        if r.returncode != 0:
            whole, msg = _gio_error_text(r)
            if "already mounted" not in whole.lower():
                return None, msg or "Could not connect"
        mp = _gvfs_sftp_path(user, host, port) or _gio_sftp_local_path(uri)
        if not mp and NM.fuse_ready():
            for _ in range(8):
                time.sleep(0.05)
                mp = _gvfs_sftp_path(user, host, port) or _gio_sftp_local_path(uri)
                if mp:
                    break
    if not mp:
        return None, "SFTP mounted via gio, but gvfs-fuse is unavailable (install gvfs-fuse or sshfs)"
    real_mp = os.path.realpath(mp)
    sub = (remote or "/").lstrip("/")
    if not sub:
        return real_mp, None
    real_target = os.path.realpath(os.path.join(real_mp, sub))
    try:
        inside = os.path.commonpath([real_mp, real_target]) == real_mp
    except ValueError:
        inside = False
    if not inside:
        return None, f"Invalid remote path: {remote}"
    return (real_target if os.path.isdir(real_target) else real_mp), None


def mount_sftp(user, host, port, remote="/"):
    u, err_u = _validate_sftp_user(user)
    if err_u:
        return None, err_u
    bare_host, uri_host = _normalize_sftp_host(host)
    if bare_host is None:
        return None, f"Invalid SFTP host: {host!r}"
    p, err_p = _validate_sftp_port(port)
    if err_p:
        return None, err_p
    rem, err_r = _validate_sftp_remote(remote)
    if err_r:
        return None, err_r
    if shutil.which("sshfs"):
        mp = os.path.join(NET_DIR, "sftp", f"{u + '@' if u else ''}{bare_host}")
        if os.path.ismount(mp):
            return mp, None
        os.makedirs(mp, exist_ok=True)
        args = ["sshfs", f"{u + '@' if u else ''}{uri_host}:{rem}", mp, "-o", "reconnect,BatchMode=yes"]
        if p:
            args += ["-p", p]
        r = _run(args, timeout=25)
        return (mp, None) if r.returncode == 0 else (None, r.stderr.strip() or "Could not connect")
    if shutil.which("gio"):
        return _mount_sftp_gio(u, bare_host, p, rem)
    return None, "Neither gio (gvfs-backends/gvfs-fuse) nor sshfs is installed (install gvfs-backends gvfs-fuse or sshfs)"


# --------------------------------------------------------------------------
# Tags and ratings (the extended attributes Dolphin / Baloo use)
# --------------------------------------------------------------------------

def get_tags(path):
    try:
        raw = os.getxattr(path, "user.xdg.tags").decode("utf-8", "replace")
        return [t.strip() for t in raw.split(",") if t.strip()]
    except OSError:
        return []


def set_tags(path, tags):
    tags = [t.strip() for t in tags if t.strip()]
    if tags:
        os.setxattr(path, "user.xdg.tags", ",".join(dict.fromkeys(tags)).encode("utf-8"))
    else:
        try:
            os.removexattr(path, "user.xdg.tags")
        except OSError:
            pass


def get_rating(path):
    """0..10 (half stars), 0 = not rated."""
    try:
        return max(0, min(10, int(os.getxattr(path, "user.baloo.rating").decode() or 0)))
    except (OSError, ValueError):
        return 0


def set_rating(path, rating):
    if rating:
        os.setxattr(path, "user.baloo.rating", str(int(rating)).encode())
    else:
        try:
            os.removexattr(path, "user.baloo.rating")
        except OSError:
            pass


def all_tags(paths):
    tags = set()
    for p in paths:
        tags.update(get_tags(p))
    return sorted(tags, key=str.lower)


# --------------------------------------------------------------------------
# Media details, checksums
# --------------------------------------------------------------------------

def fmt_duration(sec):
    sec = int(round(sec or 0))
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def media_info(path):
    """[(label, value)] for a picture, video or audio file; [] when there is nothing to say."""
    ext = core.ext_of(os.path.basename(path))
    out = []
    if ext in core.THUMB_EXT:
        from PyQt6.QtGui import QImageReader
        r = QImageReader(path)
        sz = r.size()
        if sz.isValid():
            out.append(("Dimensions", f"{sz.width()} x {sz.height()}"))
        return out
    if ext not in core.VIDEO_EXT | core.AUDIO_EXT or not shutil.which("ffprobe"):
        return out
    r = _run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
              "-print_format", "json", "-show_format", "-show_streams", "--", "file:" + os.path.abspath(path)],
             timeout=20, stdin=subprocess.DEVNULL)
    try:
        info = json.loads(r.stdout or "{}")
    except ValueError:
        return out
    fmt = info.get("format", {})
    dur = float(fmt.get("duration") or 0)
    if dur:
        out.append(("Length", fmt_duration(dur)))
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v:
        out.append(("Frame size", f"{v.get('width')} x {v.get('height')}"))
        rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
        try:
            n, d = rate.split("/")
            fps = float(n) / float(d) if float(d) else 0
            if fps:
                out.append(("Frame rate", core.fmt_num(fps, max_decimals=3) + " fps"))
        except ValueError:
            pass
        codec = (v.get("codec_name") or "").upper()
        if v.get("pix_fmt", "").endswith(("10le", "10be")):
            codec += " 10-bit"
        if (v.get("color_transfer") or "") in ("smpte2084", "arib-std-b67"):
            codec += " HDR"
        out.append(("Video", codec))
    if a:
        ch = a.get("channels")
        lay = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(ch, f"{ch} ch" if ch else "")
        out.append(("Audio", " ".join(x for x in ((a.get("codec_name") or "").upper(), lay) if x)))
    br = int(fmt.get("bit_rate") or 0)
    if br:
        out.append(("Bit rate", core.fmt_num(br / 1e6, 1) + " Mbit/s" if br >= 1e6 else core.fmt_num(br // 1000) + " kbit/s"))
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    for key, label in (("title", "Title"), ("artist", "Artist"), ("album", "Album"), ("date", "Year"),
                       ("genre", "Genre")):
        if tags.get(key):
            out.append((label, tags[key]))
    nsubs = sum(1 for s in info.get("streams", []) if s.get("codec_type") == "subtitle")
    if nsubs:
        out.append(("Subtitles", str(nsubs)))
    return out


def checksum(path, algo, stop):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        while True:
            if stop:
                return None
            buf = f.read(4 * 1024 * 1024)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


# --------------------------------------------------------------------------
# Batch rename
# --------------------------------------------------------------------------

def numbered_names(names, base, start=1, digits=0, keep_ext=True):
    """Numbered pattern: 'Holiday (1).jpg', 'Holiday (2).jpg' ... or with '#' as the number."""
    out = []
    for i, n in enumerate(names):
        num = str(start + i).zfill(digits) if digits else str(start + i)
        ext = os.path.splitext(n)[1] if keep_ext else ""
        out.append((base.replace("#", num) if "#" in base else f"{base} ({num})") + ext)
    return out


def replaced_names(names, find, repl, regex=False, case=False, whole_name=False):
    out = []
    for n in names:
        stem, ext = (n, "") if whole_name else os.path.splitext(n)
        if not find:
            out.append(n)
            continue
        if regex:
            try:
                stem = re.sub(find, repl, stem, flags=0 if case else re.I)
            except re.error:
                pass
        elif case:
            stem = stem.replace(find, repl)
        else:
            stem = re.sub(re.escape(find), lambda _m: repl, stem, flags=re.I)
        out.append(stem + ext)
    return out


# --------------------------------------------------------------------------
# Content search
# --------------------------------------------------------------------------

TEXT_LIMIT = 8 * 1024 * 1024


def file_contains(path, needle_low):
    """Case-insensitive search in a text file (binary files are skipped)."""
    try:
        if os.path.getsize(path) > TEXT_LIMIT:
            return False
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    if b"\0" in data[:4096]:
        return False
    return needle_low in data.decode("utf-8", "ignore").lower()


# --------------------------------------------------------------------------
# Smart media playlist ("Play with mpv" / configured media player)
# --------------------------------------------------------------------------

MEDIA_EXT = core.VIDEO_EXT | core.AUDIO_EXT
MAX_PLAYLIST_ITEMS = 2000


def is_media_file(path):
    return bool(path) and core.ext_of(os.path.basename(path)) in MEDIA_EXT


def _is_slow_or_network_path(path):
    """True when `path` resides on a GVFS / network mount so context menus never stall."""
    if not path:
        return True
    try:
        import exwire
        rt = exwire.runtime_dir()
        if rt and os.path.realpath(path).startswith(os.path.realpath(os.path.join(rt, "gvfs")) + os.sep):
            return True
    except Exception:
        pass
    try:
        mounts = core._mounted_table()
        rp = os.path.realpath(path)
        best_mp, best_fs = "", ""
        for mp, (_src, fs) in mounts.items():
            if rp == mp or rp.startswith(mp.rstrip("/") + "/"):
                if len(mp) > len(best_mp):
                    best_mp, best_fs = mp, fs
        if best_fs in core.NET_FS or best_fs.startswith("fuse.gvfs"):
            return True
    except Exception:
        pass
    return False


def _scan_media(folder, cap_entries=300, max_depth=2, first_only=False, cap_total=MAX_PLAYLIST_ITEMS):
    """Fast bounded os.scandir helper collecting media files up to `max_depth` and `cap_entries`.
    Never follows directory symlinks inside subtrees or crosses mount boundaries."""
    found = []
    seen_dirs = 0
    visited = 0
    try:
        root_dev = os.stat(folder).st_dev
    except OSError:
        return []
    queue = [(folder, 0)]
    while queue and visited < cap_entries and len(found) < cap_total:
        cur, depth = queue.pop(0)
        if seen_dirs >= 64:
            break
        seen_dirs += 1
        subdirs = []
        try:
            with os.scandir(cur) as it:
                for de in it:
                    visited += 1
                    if visited > cap_entries or len(found) >= cap_total:
                        break
                    name = de.name
                    if name.startswith("."):
                        continue
                    try:
                        is_dir = de.is_dir(follow_symlinks=False)
                        is_file = (not is_dir) and de.is_file(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if depth + 1 < max_depth:
                            try:
                                if de.stat(follow_symlinks=False).st_dev == root_dev:
                                    subdirs.append(de.path)
                            except OSError:
                                pass
                    elif is_file and core.ext_of(name) in MEDIA_EXT:
                        found.append(de.path)
                        if first_only:
                            return found
        except OSError:
            continue
        if subdirs:
            subdirs.sort(key=lambda p: core.natural_key(os.path.basename(p)))
            for sd in subdirs:
                queue.append((sd, depth + 1))
    found.sort(key=lambda p: core.natural_key(os.path.relpath(p, folder)))
    return found


def folder_has_media(folder, cap_entries=250, max_depth=2, skip_network=True):
    """Fast check returning True iff `folder` contains at least one media file within bounds."""
    if not folder or not os.path.isdir(folder):
        return False
    if skip_network and _is_slow_or_network_path(folder):
        return False
    return bool(_scan_media(folder, cap_entries=cap_entries, max_depth=max_depth, first_only=True))


def folder_media_files(folder, cap_entries=2000, max_depth=2, cap_total=MAX_PLAYLIST_ITEMS):
    """Naturally-sorted bounded list of media files under `folder`."""
    if not folder or not os.path.isdir(folder):
        return []
    return _scan_media(folder, cap_entries=cap_entries, max_depth=max_depth, first_only=False, cap_total=cap_total)


def collect_media_playlist(paths, cap_entries=2000, max_depth=2, cap_total=MAX_PLAYLIST_ITEMS):
    """Produce a naturally-sorted playlist of playable media files from file/folder selection."""
    out, seen = [], set()
    items = sorted(paths or [], key=lambda p: core.natural_key(os.path.basename(p)))
    for p in items:
        if len(out) >= cap_total:
            break
        if os.path.isdir(p):
            for mp in folder_media_files(p, cap_entries=cap_entries, max_depth=max_depth, cap_total=cap_total - len(out)):
                if mp not in seen:
                    seen.add(mp)
                    out.append(mp)
                    if len(out) >= cap_total:
                        break
        elif is_media_file(p) and os.path.isfile(p):
            if p not in seen:
                seen.add(p)
                out.append(p)
    return out


def resolve_media_player(sample_path=None, prefer_audio=False):
    """Return {'label': 'Play with ...', 'cmd': str|None, 'app': App|None, 'icon': QIcon}."""
    import openwith as OW
    from PyQt6.QtGui import QIcon
    app = None
    if sample_path and os.path.isfile(sample_path):
        app = OW.default_app(OW.mime_of(sample_path))
    else:
        first, second = ("audio/mpeg", "video/mp4") if prefer_audio else ("video/mp4", "audio/mpeg")
        app = OW.default_app(first) or OW.default_app(second)
    if app is not None and app.id.lower() != "mpv.desktop":
        return {
            "label": "Play with %s" % app.name,
            "app": app,
            "cmd": None,
            "icon": app.icon(),
        }
    mpv_app = OW.app_by_id("mpv.desktop")
    mpv_bin = shutil.which("mpv")
    if mpv_app is not None or mpv_bin:
        ic = mpv_app.icon() if mpv_app is not None else QIcon.fromTheme("mpv", core.icon("file_video"))
        return {
            "label": "Play with mpv",
            "app": mpv_app,
            "cmd": mpv_bin,
            "icon": ic,
        }
    if app is not None:
        return {"label": "Play with %s" % app.name, "app": app, "cmd": None, "icon": app.icon()}
    return None


def play_media_playlist(paths, player=None):
    """Launch the naturally-sorted media playlist in mpv or the configured default player."""
    files = collect_media_playlist(paths)
    if not files:
        return False, "No playable media files found."
    pl = player or resolve_media_player(files[0], prefer_audio=(core.ext_of(files[0]) in core.AUDIO_EXT))
    if pl is None:
        return False, "No media player found (mpv or default video player)."
    if pl.get("cmd") and ("mpv" in os.path.basename(pl["cmd"]).lower()):
        ok = core._spawn([pl["cmd"], "--"] + files)
        return (ok, None if ok else "Could not start %s." % pl["cmd"])
    if pl.get("app") is not None:
        import openwith as OW
        ok = OW.launch(pl["app"], files)
        return (ok, None if ok else "Could not start %s." % pl["app"].name)
    return False, "No media player found."


# --------------------------------------------------------------------------
# Image convert / resize helper
# --------------------------------------------------------------------------

MAX_CONVERT_DIM = 16384
MAX_CONVERT_PIXELS = 100_000_000
MAX_CONVERT_BYTES = 256 * 1024 * 1024


def convert_image(src_path, dest_path, fmt=None, max_dim=None, quality=90, strip_exif=True, overwrite=True):
    """Convert and/or resize an image safely to `dest_path`.  Returns (ok, error_or_None)."""
    from PyQt6.QtCore import QSize, Qt
    from PyQt6.QtGui import QImageReader
    if not src_path or not os.path.isfile(src_path):
        return False, "Source file not found."
    if os.path.realpath(src_path) == os.path.realpath(dest_path):
        return False, "Destination must differ from source file."
    if not overwrite and os.path.lexists(dest_path):
        return False, "Destination file already exists."
    try:
        if os.path.getsize(src_path) > MAX_CONVERT_BYTES:
            return False, "Source image file exceeds size limit."
    except OSError as e:
        return False, str(e)
    reader = QImageReader(src_path)
    reader.setAutoTransform(True)
    sz = reader.size()
    if sz.isValid():
        w, h = sz.width(), sz.height()
        if w <= 0 or h <= 0 or w > MAX_CONVERT_DIM or h > MAX_CONVERT_DIM or w * h > MAX_CONVERT_PIXELS:
            return False, "Image dimensions exceed safety limit."
        if max_dim and max_dim > 0 and (w > max_dim or h > max_dim):
            reader.setScaledSize(sz.scaled(int(max_dim), int(max_dim), Qt.AspectRatioMode.KeepAspectRatio))
    elif core.ext_of(os.path.basename(src_path)) == "svg":
        cap = int(max_dim) if (max_dim and max_dim > 0) else 2048
        cap = max(1, min(cap, MAX_CONVERT_DIM))
        reader.setScaledSize(QSize(cap, cap))
    img = reader.read()
    if img.isNull():
        return False, reader.errorString() or "Could not decode image."
    if (img.width() <= 0 or img.height() <= 0 or img.width() > MAX_CONVERT_DIM
            or img.height() > MAX_CONVERT_DIM or img.width() * img.height() > MAX_CONVERT_PIXELS):
        return False, "Decoded image exceeds safety limit."
    if max_dim and max_dim > 0 and (img.width() > max_dim or img.height() > max_dim):
        img = img.scaled(QSize(int(max_dim), int(max_dim)),
                         Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    ext = (fmt or os.path.splitext(dest_path)[1].lstrip(".") or "png").upper()
    if ext == "JPG":
        ext = "JPEG"
    if ext == "JPEG" and img.hasAlphaChannel():
        from PyQt6.QtGui import QColor, QImage, QPainter
        flat = QImage(img.size(), QImage.Format.Format_RGB32)
        flat.fill(QColor(255, 255, 255))
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        img = flat
    # Re-encoding QImage drops EXIF/metadata; strip_exif=True also clears Qt text chunks
    if strip_exif:
        for k in list(img.textKeys()):
            img.setText(k, "")
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    tmp = dest_path + ".tmp-%d" % os.getpid()
    try:
        os.makedirs(dest_dir, exist_ok=True)
        ok = img.save(tmp, ext, int(quality) if ext in ("JPEG", "WEBP") else -1)
        if not ok:
            return False, "Could not save %s image." % ext
        os.replace(tmp, dest_path)
    except OSError as e:
        return False, str(e)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return True, None
