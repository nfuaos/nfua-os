"""Versions on the backup drive and the copying itself (rsync).

Layout on the drive (plain folders: any file manager can read a version without this program):

    <target>/NFUA Backup/<user>-<computer>/
        2026-11-19_190000/          one version: manifest.json, home/... (relative to the home
                                    folder), root/... (folders outside it, by absolute path)
        .partial-2026-11-19_200000  a version being written (renamed when complete)
        .deleting-...               a version being removed
        settings.json               a copy of what this computer backs up (for a new install)

A new version hard-links every file that did not change since the newest version
(`rsync --link-dest`), so each version is complete but costs only the changed files. On a drive
without hard links (FAT / exFAT) every version is a full copy, and links are skipped.
"""
import datetime
import errno
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import time

from . import FOLDER, VERSION, drives, safety, settings

STAMP = "%Y-%m-%d_%H%M%S"
NAME_RE = re.compile(r"^\d{4}-\d\d-\d\d_\d{6}$")
PROGRESS_RE = re.compile(r"^\s*([\d,]+)\s+(\d+)%\s+(\S+)\s+(\d+:\d\d:\d\d)")
OK_CODES = (0, 23, 24)          # 23 / 24: some files unreadable or gone during the copy: warnings


class Failed(Exception):
    pass


def rsync_bin():
    return os.environ.get("NFUA_BACKUP_RSYNC") or shutil.which("rsync")


def rsync_version():
    b = rsync_bin()
    if not b:
        return None
    try:
        out = subprocess.run([b, "--version"], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"version\s+(\S+)", out)
        return m.group(1) if m else "?"
    except (OSError, subprocess.SubprocessError):
        return None


def set_name():
    user = os.environ.get("USER") or os.path.basename(settings.home()) or "user"
    host = os.environ.get("NFUA_BACKUP_HOST") or socket.gethostname() or "computer"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", "%s-%s" % (user, host))


def set_dir(target):
    return os.path.join(target, FOLDER, set_name())


def stamp(t=None):
    return time.strftime(STAMP, time.localtime(t))


def parse_stamp(name):
    try:
        return time.mktime(time.strptime(name, STAMP))
    except ValueError:
        return None


# ------------------------------------------------------------------ versions
def read_manifest(snap):
    try:
        with open(os.path.join(snap, "manifest.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def snapshots(sdir):
    """Complete versions, newest first: [{name, path, time, manifest}]."""
    out = []
    try:
        names = os.listdir(sdir)
    except OSError:
        return out
    for n in names:
        if NAME_RE.match(n) and os.path.isdir(os.path.join(sdir, n)):
            p = os.path.join(sdir, n)
            out.append({"name": n, "path": p, "time": parse_stamp(n), "manifest": read_manifest(p)})
    out.sort(key=lambda s: s["name"], reverse=True)
    return out


def find(sdir, name):
    """A version by name, or by a date / time prefix ('2026-11-19', 'latest')."""
    snaps = snapshots(sdir)
    if not snaps:
        return None
    if name in (None, "", "latest", "newest"):
        return snaps[0]
    for s in snaps:
        if s["name"] == name:
            return s
    hits = [s for s in snaps if s["name"].startswith(name.replace(" ", "_").replace(":", ""))]
    return hits[0] if hits else None


def prune_plan(snaps, keep, now=None):
    """(keep names, delete names) by the keep rules; the newest version is always kept."""
    now = now or time.time()
    snaps = sorted(snaps, key=lambda s: s["name"], reverse=True)
    kept = set(s["name"] for s in snaps[:max(1, keep.get("keep_last", 10))])
    rules = (("keep_daily", 1, lambda t: time.strftime("%Y-%m-%d", time.localtime(t))),
             ("keep_weekly", 7, lambda t: "%d-%02d" % datetime.date.fromtimestamp(t).isocalendar()[:2]),
             ("keep_monthly", 31, lambda t: time.strftime("%Y-%m", time.localtime(t))))
    for key, days, period in rules:
        n = keep.get(key, 0)
        if n <= 0:
            continue
        seen = set()
        for s in snaps:
            t = s["time"] or 0
            if t < now - n * days * 86400:
                break
            k = period(t)
            if k not in seen:
                seen.add(k)
                kept.add(s["name"])
    return ([s["name"] for s in snaps if s["name"] in kept],
            [s["name"] for s in snaps if s["name"] not in kept])


def _rmtree(path):
    def fix(func, p, _exc):
        try:
            os.chmod(os.path.dirname(p), 0o700)
            if os.path.isdir(p) and not os.path.islink(p):
                os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onexc=fix)


def delete(sdir, name):
    """Remove one version (renamed first, so it leaves the list at once)."""
    safety.require()
    if not NAME_RE.match(name):
        raise safety.Refused("not a version name: %r" % name)
    src = os.path.join(sdir, name)
    if not os.path.isdir(src) or not os.path.isfile(os.path.join(src, "manifest.json")):
        raise safety.Refused("no such version: %s" % name)
    safety.check_write(src)
    gone = os.path.join(sdir, ".deleting-" + name)
    os.rename(src, gone)
    _rmtree(gone)


def sweep(sdir):
    """Leftovers of an interrupted run or delete."""
    try:
        names = os.listdir(sdir)
    except OSError:
        return
    for n in names:
        if n.startswith((".partial-", ".deleting-")):
            p = os.path.join(sdir, n)
            safety.check_write(p)
            _rmtree(p)


# ------------------------------------------------------------------ the copy
def _exclude_lines(s, target, sources):
    """rsync patterns: the standard list, the user's, the backup folder itself and mounts of other
    drives below a backed-up home (only for the whole-home source)."""
    h = settings.home()
    lines = settings.excludes(s)
    t = os.path.realpath(target)
    for kind, p in sources:
        base = os.path.join(h, p) if kind == "home" else p
        base = os.path.realpath(base)
        if t == base or t.startswith(base.rstrip("/") + "/"):
            rel = os.path.relpath(t, h) if kind == "home" else t.lstrip("/")
            lines.append("/" + rel.strip("/") + "/")
    if ("home", "") in sources:
        for m in drives.mounts():
            mp = m["mount"]
            if mp.startswith(h + "/"):
                lines.append("/" + os.path.relpath(mp, h) + "/")
    return list(dict.fromkeys(lines))


def groups(sources):
    h = settings.home()
    out = []
    home = [(h + "/./" + p) if p else h + "/./" for k, p in sources if k == "home"]
    root = ["/./" + p.lstrip("/") for k, p in sources if k == "root"]
    if home:
        out.append(("home", home))
    if root:
        out.append(("root", root))
    return out


def base_args(linked):
    if linked:
        return ["-a", "--relative", "--no-inc-recursive"]
    return ["-rt", "--modify-window=2", "--relative", "--no-inc-recursive", "--safe-links"]


def parse_stats(text):
    def num(label):
        m = re.search(r"^%s:\s*([\d,.]+)" % re.escape(label), text, re.M)
        return int(m.group(1).replace(",", "").split(".")[0]) if m else 0
    return {"files": num("Number of files"), "files_new": num("Number of regular files transferred"),
            "bytes": num("Total file size"), "bytes_new": num("Total transferred file size")}


def _env():
    e = dict(os.environ, LC_ALL="C")
    return e


def plan(s, target, sdir=None, latest=None):
    """What a backup would do now (a dry run of rsync; nothing written but an empty temp folder)."""
    src_all = settings.sources(s)
    src = settings.present_sources(src_all)
    missing = [p for p in src_all if p not in src]
    ex = _exclude_lines(s, target, src)
    out = {"sources": [{"kind": k, "path": p} for k, p in src],
           "missing": [{"kind": k, "path": p} for k, p in missing], "excludes": ex,
           "files": 0, "bytes": 0, "files_new": 0, "bytes_new": 0, "groups": {}}
    b = rsync_bin()
    if not b:
        out["error"] = "rsync is not installed"
        return out
    if not src:
        out["error"] = "nothing to back up: none of the chosen folders exists"
        return out
    with tempfile.TemporaryDirectory(prefix="nfua-backup-plan-") as tmp:
        exf = os.path.join(tmp, "excludes")
        with open(exf, "w", encoding="utf-8") as f:
            f.write("\n".join(ex) + "\n")
        for g, srcs in groups(src):
            dest = os.path.join(tmp, "dest", g)
            os.makedirs(dest)
            argv = [b] + base_args(True) + ["--dry-run", "--stats", "--exclude-from=" + exf]
            if latest and os.path.isdir(os.path.join(latest, g)):
                argv.append("--link-dest=" + os.path.join(latest, g))
            r = subprocess.run(argv + srcs + [dest + "/"], capture_output=True, text=True, env=_env(),
                               timeout=3600)
            st = parse_stats(r.stdout)
            st["rc"] = r.returncode
            out["groups"][g] = st
            for k in ("files", "bytes", "files_new", "bytes_new"):
                out[k] += st[k]
    if not latest:
        out["bytes_new"] = out["bytes"]
    return out


def _chmod_private(path, mode):
    try:
        os.chmod(path, mode)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM):
            raise


def _write_private(path, writer):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        fh = os.fdopen(fd, "w", encoding="utf-8")
    except BaseException:
        os.close(fd)
        raise
    with fh as f:
        writer(f)
    _chmod_private(path, 0o600)


class Backup:
    """One run: copy into .partial-<stamp>, write the manifest, rename, then the keep rules.

    progress(dict) is called with {phase, percent, bytes_done, rate, eta}; stop() -> True ends it."""

    def __init__(self, s, target, drive=None, progress=None, stop=None, log=None):
        self.s, self.target, self.drive = s, target, drive or {}
        self.progress = progress or (lambda d: None)
        self.stop = stop or (lambda: False)
        self.log = log or (lambda text: None)
        self.proc = None
        self.sdir = set_dir(target)

    def cancel(self):
        p = self.proc
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass

    def _rsync(self, argv, phase, weight, done_before):
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(),
                                     start_new_session=True)
        errors, buf, stats_text = [], b"", []
        import selectors
        sel = selectors.DefaultSelector()
        sel.register(self.proc.stdout, selectors.EVENT_READ, "out")
        sel.register(self.proc.stderr, selectors.EVENT_READ, "err")
        ebuf = b""
        open_ = 2
        last = 0
        while open_:
            if self.stop():
                self.cancel()
            for key, _ in sel.select(timeout=0.5):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    sel.unregister(key.fileobj)
                    open_ -= 1
                    continue
                if key.data == "err":
                    ebuf += chunk
                    *lines, ebuf = ebuf.split(b"\n")
                    for ln in lines:
                        t = ln.decode("utf-8", "replace").strip()
                        if t and len(errors) < 200:
                            errors.append(t)
                    continue
                buf += chunk
                parts = re.split(rb"[\r\n]", buf)
                buf = parts.pop()
                for ln in parts:
                    t = ln.decode("utf-8", "replace")
                    m = PROGRESS_RE.match(t)
                    if m:
                        now = time.monotonic()
                        if now - last >= 0.5:
                            last = now
                            pct = int(m.group(2))
                            self.progress({"phase": phase, "percent": min(99.0, done_before + weight * pct / 100.0),
                                           "rate": m.group(3), "eta": m.group(4)})
                    elif t.strip():
                        stats_text.append(t)
        rc = self.proc.wait()
        self.proc = None
        if ebuf.strip():
            errors.append(ebuf.decode("utf-8", "replace").strip())
        return rc, parse_stats("\n".join(stats_text)), errors

    def run(self, estimate=None):
        safety.require()
        b = rsync_bin()
        if not b:
            raise Failed("rsync is not installed")
        os.makedirs(self.sdir, mode=0o700, exist_ok=True)
        _chmod_private(self.sdir, 0o700)
        safety.check_write(self.sdir)
        sweep(self.sdir)
        linked = drives.links_work(self.sdir)
        snaps = snapshots(self.sdir)
        latest = snaps[0]["path"] if snaps and linked else None
        src = settings.present_sources(settings.sources(self.s))
        if not src:
            raise Failed("Nothing to back up: none of the chosen folders exists.")
        started = time.time()
        name = stamp(started)
        while os.path.exists(os.path.join(self.sdir, name)):
            started += 1
            name = stamp(started)
        part = os.path.join(self.sdir, ".partial-" + name)
        os.makedirs(part, mode=0o700)
        _chmod_private(part, 0o700)
        exf = os.path.join(part, ".excludes")
        ex = _exclude_lines(self.s, self.target, src)
        _write_private(exf, lambda f: f.write("\n".join(ex) + "\n"))
        gs = groups(src)
        est = (estimate or {}).get("groups") or {}
        total = sum(max(1, est.get(g, {}).get("bytes", 1)) for g, _ in gs)
        done, stats, errors, rc_all = 0.0, {"files": 0, "bytes": 0, "files_new": 0, "bytes_new": 0}, [], 0
        lead = []
        if shutil.which("nice"):
            lead = ["nice", "-n", "10"]
        if shutil.which("ionice"):
            lead += ["ionice", "-c2", "-n7"]
        try:
            for g, srcs in gs:
                dest = os.path.join(part, g)
                os.makedirs(dest, mode=0o700, exist_ok=True)
                _chmod_private(dest, 0o700)
                argv = lead + [b] + base_args(linked) + ["--info=progress2", "--stats", "--exclude-from=" + exf]
                if latest and os.path.isdir(os.path.join(latest, g)):
                    argv.append("--link-dest=" + os.path.join(latest, g))
                weight = 100.0 * max(1, est.get(g, {}).get("bytes", 1)) / total
                self.log("rsync %s" % " ".join(argv[len(lead):]))
                rc, st, errs = self._rsync(argv + srcs + [dest + "/"], g, weight, done)
                done += weight
                if self.stop():
                    raise Failed("cancelled")
                if rc not in OK_CODES:
                    raise Failed("rsync stopped with code %d: %s" % (rc, (errs[-1] if errs else "no message")))
                rc_all = max(rc_all, rc)
                errors += errs
                for k in stats:
                    stats[k] += st[k]
            os.unlink(exf)
            man = {"format": 1, "program": "nfua-backup", "version": VERSION, "name": name,
                   "started": started, "finished": time.time(), "home": settings.home(),
                   "user": os.environ.get("USER", ""), "computer": socket.gethostname(),
                   "sources": [{"kind": k, "path": p} for k, p in src], "excludes": ex,
                   "mode": "linked" if linked else "full", "based_on": os.path.basename(latest) if latest else None,
                   "status": "warnings" if (rc_all or errors) else "ok", "warnings": errors[:50],
                   "warning_count": len(errors), "rsync": rsync_version(), **stats}
            def _write_man(f):
                json.dump(man, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
            _write_private(os.path.join(part, "manifest.json"), _write_man)
            final = os.path.join(self.sdir, name)
            os.rename(part, final)
        except BaseException:
            try:
                _rmtree(part)
            except OSError:
                pass
            raise
        try:
            _write_private(os.path.join(self.sdir, "settings.json"), lambda f: json.dump(self.s, f, indent=1))
        except OSError:
            pass
        pruned = self.prune()
        man["pruned"] = pruned
        return man

    def prune(self):
        keep = {k: self.s.get(k, 0) for k in ("keep_last", "keep_daily", "keep_weekly", "keep_monthly")}
        _keep, gone = prune_plan(snapshots(self.sdir), keep)
        done = []
        for n in gone:
            try:
                delete(self.sdir, n)
                done.append(n)
            except (OSError, safety.Refused) as e:
                self.log("could not remove %s: %s" % (n, e))
        return done


def snapshot_size(path):
    """Bytes only this version holds (files with one link) and all bytes; a walk, so slow."""
    own = total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                st = os.lstat(os.path.join(root, f))
            except OSError:
                continue
            total += st.st_size
            if st.st_nlink == 1:
                own += st.st_size
    return own, total
