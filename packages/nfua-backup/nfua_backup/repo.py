"""The two backup types behind one face, so runner, command line and window do not care which:

* `folders` (default): plain folders with shared unchanged files (engine.py, rsync).
* `encrypted`: a restic repository `<target>/NFUA Backup/<user>-<computer>.encrypted`; the password
  is asked once and kept in the keyring (keyring.py). restic encrypts, de-duplicates and
  compresses; a version can only be read with the password.

A version is a dict: {name (local YYYY-MM-DD_HHMMSS), id, time, status, files, bytes, bytes_new,
warnings, mode, path (folders only)}. Paths inside a version are the same for both types:
`home/<path below the home folder>`, `root/<absolute path without the leading />`.
"""
import contextlib
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time

from nfua_common import paths

from . import CFG_APP, FOLDER, drives, engine, keyring, restore, safety, settings

KINDS = ("folders", "encrypted")
HOME_TAG = "nfua-home:"
TAG = "nfua"


class NeedPassword(Exception):
    """The encrypted backup has no password in the keyring (or a wrong one)."""


def open_repo(s, target):
    return ResticRepo(s, target) if s.get("kind") == "encrypted" else FolderRepo(s, target)


# ====================================================================== plain folders
class FolderRepo:
    kind = "folders"

    def __init__(self, s, target):
        self.s, self.target = s, target
        self.sdir = engine.set_dir(target)
        self.job = None

    def _row(self, sn):
        m = sn["manifest"]
        return {"name": sn["name"], "id": sn["name"], "time": sn["time"], "status": m.get("status", "?"),
                "files": m.get("files", 0), "bytes": m.get("bytes", 0), "bytes_new": m.get("bytes_new", 0),
                "warnings": m.get("warning_count", 0), "mode": m.get("mode"), "path": sn["path"],
                "warning_list": m.get("warnings", [])}

    def versions(self):
        return [self._row(sn) for sn in engine.snapshots(self.sdir)]

    def find(self, name):
        sn = engine.find(self.sdir, name)
        return self._row(sn) if sn else None

    def plan(self):
        snaps = engine.snapshots(self.sdir)
        return engine.plan(self.s, self.target, self.sdir, snaps[0]["path"] if snaps else None)

    def need_room(self, est):
        return int(est["bytes_new"] * 1.05) + 64 * 1024 * 1024

    def backup(self, est, progress, stop):
        self.job = engine.Backup(self.s, self.target, progress=progress, stop=stop)
        man = self.job.run(est)
        return {"name": man["name"], "status": man["status"], "files": man["files"], "bytes": man["bytes"],
                "bytes_new": man["bytes_new"], "files_new": man["files_new"], "warnings": man["warning_count"],
                "pruned": man.get("pruned", []), "mode": man["mode"]}

    def cancel(self):
        if self.job:
            self.job.cancel()

    def prune_plan(self):
        keep = {k: self.s[k] for k in ("keep_last", "keep_daily", "keep_weekly", "keep_monthly")}
        fake = engine.snapshots(self.sdir) + [{"name": engine.stamp(), "time": time.time(), "path": "", "manifest": {}}]
        return engine.prune_plan(fake, keep)[1]

    def delete(self, v):
        engine.delete(self.sdir, v["name"])

    def links(self):
        return drives.links_work(self.sdir) if os.path.isdir(self.sdir) else drives.identify(self.target)["links"]

    @contextlib.contextmanager
    def opened(self, v, items):
        """A folder whose `home/` and `root/` hold (at least) the items."""
        yield v["path"]

    def exists(self, v, rel):
        return os.path.lexists(os.path.join(v["path"], rel))

    def head(self, v, rel, limit=16384):
        try:
            with open(os.path.join(v["path"], rel), "rb") as f:
                return f.read(limit)
        except OSError:
            return b""


# ====================================================================== restic
MISSING_RESTIC = "restic is not installed. Install the restic package to use encrypted backups."


def restic_bin():
    return os.environ.get("NFUA_BACKUP_RESTIC") or shutil.which("restic")


def restic_version():
    b = restic_bin()
    if not b:
        return None
    try:
        out = subprocess.run([b, "version"], capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"restic\s+(\S+)", out)
        return m.group(1) if m else "?"
    except (OSError, subprocess.SubprocessError):
        return None


def repo_key(target):
    """What the keyring entry is found by: the drive (UUID / network source) + the folder."""
    from . import runner
    rem = runner.remembered()
    base = rem.get("uuid") or rem.get("source") or ""
    sub = rem.get("subpath", "") if base else os.path.realpath(target)
    return "%s:%s/%s/%s.encrypted" % (base or "path", sub.strip("/"), FOLDER, engine.set_name())


def to_view(abs_path, home):
    """'/home/jdoe/Documents' -> 'home/Documents'; '/srv/x' -> 'root/srv/x'; ancestors of home -> None."""
    if abs_path == home:
        return "home"
    if abs_path.startswith(home + "/"):
        return "home/" + abs_path[len(home) + 1:]
    if home.startswith(abs_path.rstrip("/") + "/"):
        return None
    return "root/" + abs_path.lstrip("/")


def to_abs(view, home):
    kind, _, rest = view.partition("/")
    if kind == "home":
        return os.path.join(home, rest) if rest else home
    return "/" + rest


def escape_restic_pattern(path):
    """Escape glob metacharacters so restic treats `path` as a literal path."""
    return re.sub(r"([*?\[\]\\])", r"\\\1", path)


def restic_excludes(lines, home):
    """rsync patterns (settings.DEFAULT_EXCLUDES form) -> restic patterns."""
    out = []
    for p in lines:
        q = p.rstrip("/")
        if not q:
            continue
        if q.startswith("/"):
            q = home + q
        out.append(q)
    return out


def _ts(text):
    try:
        return datetime.datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", text)).timestamp()
    except (TypeError, ValueError):
        return None


class ResticRepo:
    kind = "encrypted"

    def __init__(self, s, target, password=None):
        self.s, self.target = s, target
        self.repo = engine.set_dir(target) + ".encrypted"
        self.key = repo_key(target)
        self._pw = password
        self.proc = None
        self._cancel_sent = None
        self._cancel_lock = threading.Lock()
        self._ls = {}

    # ---------------------------------------------------------------- plumbing
    def password(self):
        if self._pw is None:
            self._pw = keyring.lookup(self.key)
        if not self._pw:
            raise NeedPassword("The encrypted backup needs its password (it is not in the keyring yet).")
        return self._pw

    def env(self):
        e = dict(os.environ, RESTIC_PASSWORD=self.password(), RESTIC_REPOSITORY=self.repo,
                 RESTIC_CACHE_DIR=paths.cache_dir(CFG_APP, "restic"), RESTIC_PROGRESS_FPS="2", LC_ALL="C")
        e.pop("RESTIC_PASSWORD_FILE", None)
        e.pop("RESTIC_PASSWORD_COMMAND", None)
        return e

    def run(self, *args, check=True, timeout=600, text=True):
        b = restic_bin()
        if not b:
            raise engine.Failed(MISSING_RESTIC)
        try:
            r = subprocess.run([b] + list(args), capture_output=True, text=text, env=self.env(), timeout=timeout)
        except OSError as e:
            raise engine.Failed("restic could not be started: %s" % (e.strerror or e))
        if check and r.returncode != 0:
            err = (r.stderr if text else r.stderr.decode("utf-8", "replace")).strip()
            if r.returncode == 12 or "wrong password" in err or "no key found" in err:
                raise NeedPassword("The password does not open this encrypted backup.")
            raise engine.Failed("restic %s: %s" % (args[0], err.splitlines()[-1] if err else "code %d" % r.returncode))
        return r

    def exists_repo(self):
        return os.path.isfile(os.path.join(self.repo, "config"))

    def check_password(self, password):
        """True when `password` opens the repository (or there is none yet)."""
        if not self.exists_repo():
            return True
        old = self._pw
        self._pw = password
        try:
            self.run("cat", "config")
            return True
        except NeedPassword:
            return False
        finally:
            self._pw = old

    def set_password(self, password):
        """Remember the password (checked against an existing repository first)."""
        safety.require()
        if not restic_bin():
            raise engine.Failed(MISSING_RESTIC)
        if not self.check_password(password):
            raise NeedPassword("This password does not open the encrypted backup on this drive.")
        keyring.store(self.key, password)
        self._pw = password

    def init(self):
        if self.exists_repo():
            return
        safety.check_write(self.repo)
        os.makedirs(os.path.dirname(self.repo), exist_ok=True)
        self.run("init")

    # ---------------------------------------------------------------- versions
    def _filter(self):
        return ["--tag", TAG, "--host", engine.set_name()]

    def versions(self):
        if not self.exists_repo():
            return []
        r = self.run("snapshots", "--json", "--no-lock", *self._filter())
        out = []
        for sn in json.loads(r.stdout or "[]"):
            t = _ts(sn.get("time"))
            sm = sn.get("summary") or {}
            home = next((x[len(HOME_TAG):] for x in sn.get("tags") or [] if x.startswith(HOME_TAG)), settings.home())
            warn = next((int(x[len("nfua-warnings:"):]) for x in sn.get("tags") or [] if x.startswith("nfua-warnings:")), 0)
            out.append({"name": engine.stamp(t), "id": sn.get("id"), "short_id": sn.get("short_id"), "time": t,
                        "status": "warnings" if warn else "ok", "files": sm.get("total_files_processed", 0),
                        "bytes": sm.get("total_bytes_processed", 0), "bytes_new": sm.get("data_added_packed", 0),
                        "warnings": warn, "mode": "encrypted", "path": None, "home": home,
                        "paths": sn.get("paths") or []})
        out.sort(key=lambda v: v["time"] or 0, reverse=True)
        return out

    def find(self, name):
        vs = self.versions()
        if not vs:
            return None
        if name in (None, "", "latest", "newest"):
            return vs[0]
        for v in vs:
            if name in (v["name"], v["id"], v["short_id"]):
                return v
        n = name.replace(" ", "_").replace(":", "")
        hits = [v for v in vs if v["name"].startswith(n) or (v["id"] or "").startswith(name)]
        return hits[0] if hits else None

    # ---------------------------------------------------------------- backup
    def plan(self):
        est = engine.plan(self.s, self.target, None, None)      # counts only (restic finds the new part itself)
        est["bytes_new"] = est.get("bytes", 0)
        est["note"] = "encrypted: only changed parts are stored, compressed; the new size is known after the backup"
        return est

    def need_room(self, est):
        return 64 * 1024 * 1024

    # Cancel: ONE SIGINT (restic writes no snapshot and removes its lock). A second SIGINT makes restic quit at
    # once and leave its lock behind, so nothing more is sent until CANCEL_GRACE has passed; then one SIGTERM,
    # and KILL_GRACE later SIGKILL for a restic that hangs (its lock is then stale: the next backup's
    # `restic unlock` removes it).
    CANCEL_GRACE = 30.0
    KILL_GRACE = 30.0

    def cancel(self):
        """Safe to call any number of times (the backup loop calls it on every turn while stop() is true, the
        runner's SIGTERM / SIGINT handler calls it too): each signal of the ladder goes once per process."""
        if not self._cancel_lock.acquire(blocking=False):
            return                                  # a call in progress (e.g. a signal handler inside it) sends
        try:
            p = self.proc
            if not p or p.poll() is not None:
                return
            now = time.monotonic()
            st = self._cancel_sent                  # (pid, signal, when) of the last one sent
            if st is None or st[0] != p.pid:
                sig = signal.SIGINT
            elif st[1] == signal.SIGINT and now - st[2] >= self.CANCEL_GRACE:
                sig = signal.SIGTERM
            elif st[1] == signal.SIGTERM and now - st[2] >= self.KILL_GRACE:
                sig = signal.SIGKILL
            else:
                return
            self._cancel_sent = (p.pid, sig, now)
            try:
                os.killpg(p.pid, sig)
            except OSError:
                pass
        finally:
            self._cancel_lock.release()

    def backup(self, est, progress, stop):
        safety.require()
        b = restic_bin()
        if not b:
            raise engine.Failed(MISSING_RESTIC)
        self.password()
        self.init()
        safety.check_write(self.repo)
        self.run("unlock", check=False)
        home = settings.home()
        src = settings.present_sources(settings.sources(self.s))
        if not src:
            raise engine.Failed("Nothing to back up: none of the chosen folders exists.")
        abs_src = [os.path.join(home, p) if (k == "home" and p) else (home if k == "home" else p) for k, p in src]
        ex = restic_excludes(engine._exclude_lines(self.s, self.target, src), home) + [escape_restic_pattern(self.repo)]
        exf = os.path.join(paths.cache_dir(CFG_APP, create=True), "restic-excludes")
        with open(exf, "w", encoding="utf-8") as f:
            f.write("\n".join(ex) + "\n")
        lead = (["nice", "-n", "10"] if shutil.which("nice") else []) + \
               (["ionice", "-c2", "-n7"] if shutil.which("ionice") else [])
        argv = lead + [b, "backup", "--json", "--host", engine.set_name(), "--tag", TAG,
                       "--tag", HOME_TAG + home, "--exclude-file", exf, "--exclude-caches"] + abs_src
        try:
            self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(),
                                         start_new_session=True)
        except OSError as e:
            raise engine.Failed("restic could not be started: %s" % (e.strerror or e))
        errors, summary = [], {}
        import selectors
        err_lines = []

        def read_err():
            for ln in self.proc.stderr:
                if len(err_lines) < 200:
                    err_lines.append(ln.decode("utf-8", "replace").strip())
        th = threading.Thread(target=read_err, daemon=True)
        th.start()
        sel = selectors.DefaultSelector()
        sel.register(self.proc.stdout, selectors.EVENT_READ)
        buf = b""
        last = 0.0
        while True:
            if stop():
                self.cancel()
            if not sel.select(timeout=0.5):
                if self.proc.poll() is not None:
                    pass
                else:
                    continue
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for ln in lines:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                mt = d.get("message_type")
                if mt == "status":
                    now = time.monotonic()
                    if now - last >= 0.5:
                        last = now
                        secs = int(d.get("seconds_remaining") or 0)
                        progress({"phase": "encrypted", "percent": min(99.0, 100.0 * float(d.get("percent_done") or 0)),
                                  "rate": None, "eta": "%d:%02d:%02d" % (secs // 3600, secs // 60 % 60, secs % 60)})
                elif mt == "error":
                    e = d.get("error") or {}
                    errors.append("%s: %s" % (d.get("item", ""), e.get("message", e) if isinstance(e, dict) else e))
                elif mt == "summary":
                    summary = d
        rc = self.proc.wait()
        th.join(timeout=2)
        self.proc = None
        for ln in err_lines:                       # --json puts the per-file errors on stderr
            try:
                d = json.loads(ln)
            except ValueError:
                if ln.startswith("error"):
                    errors.append(ln)
                continue
            if isinstance(d, dict) and d.get("message_type") == "error":
                e = d.get("error") or {}
                errors.append("%s: %s" % (d.get("item", ""), e.get("message", e) if isinstance(e, dict) else e))
        if rc == 3 and not errors:
            errors.append("some files could not be read")
        if stop():
            raise engine.Failed("cancelled")
        if rc not in (0, 3) or not summary.get("snapshot_id"):
            msg = next((x for x in reversed(err_lines) if x and not x.startswith("{")), "code %d" % rc)
            if rc == 12 or "wrong password" in msg:
                raise NeedPassword("The password does not open this encrypted backup.")
            raise engine.Failed("restic stopped: %s" % msg)
        sid = summary["snapshot_id"]
        if errors:
            self.run("tag", "--add", "nfua-warnings:%d" % len(errors), sid, check=False)
        pruned = self.prune()
        t = _ts(summary.get("backup_start")) or time.time()
        return {"name": engine.stamp(t), "id": sid, "status": "warnings" if errors else "ok",
                "files": summary.get("total_files_processed", 0), "bytes": summary.get("total_bytes_processed", 0),
                "bytes_new": summary.get("data_added_packed", 0), "files_new": summary.get("files_new", 0),
                "warnings": len(errors), "warning_list": errors[:50], "pruned": pruned, "mode": "encrypted"}

    def keep_args(self):
        s = self.s
        a = ["--keep-last", str(max(1, s["keep_last"]))]
        for k, unit, flag in (("keep_daily", "d", "--keep-within-daily"), ("keep_weekly", "d", "--keep-within-weekly"),
                              ("keep_monthly", "m", "--keep-within-monthly")):
            n = s[k]
            if n > 0:
                a += [flag, "%d%s" % (n * 7 if k == "keep_weekly" else n, unit)]
        return a

    def prune_plan(self):
        if not self.exists_repo():
            return []
        r = self.run("forget", "--dry-run", "--json", "--no-lock", *self._filter(), "--group-by", "host",
                     *self.keep_args(), check=False)
        try:
            groups = json.loads(r.stdout or "[]")
        except ValueError:
            return []
        out = []
        for g in groups or []:
            for sn in g.get("remove") or []:
                out.append(engine.stamp(_ts(sn.get("time"))))
        return out

    def prune(self):
        before = {v["id"]: v["name"] for v in self.versions()}
        safety.check_write(self.repo)
        self.run("forget", "--prune", *self._filter(), "--group-by", "host", *self.keep_args(), check=False,
                 timeout=3600)
        after = {v["id"] for v in self.versions()}
        return [n for i, n in before.items() if i not in after]

    def delete(self, v):
        safety.require()
        safety.check_write(self.repo)
        self.run("unlock", check=False)
        self.run("forget", "--prune", v["id"], timeout=3600)

    def links(self):
        return True

    # ---------------------------------------------------------------- browsing / restore
    def listing(self, v):
        """{view path: [(name, is_dir, size, mtime)]} of one version (cached)."""
        if v["id"] in self._ls:
            return self._ls[v["id"]]
        r = self.run("ls", "--json", "--no-lock", v["id"], timeout=1800)
        home = v.get("home") or settings.home()
        kids = {}
        for ln in r.stdout.splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if d.get("struct_type") != "node":
                continue
            vp = to_view(d.get("path", ""), home)
            if vp is None or vp == "home":
                continue
            parent = os.path.dirname(vp)
            kids.setdefault(parent, []).append((d.get("name"), d.get("type") == "dir", d.get("size") or 0,
                                                _ts(d.get("mtime"))))
        for k in list(kids):
            if not k.startswith("root/"):
                continue
            cur = k
            while "/" in cur:
                parent, name = os.path.split(cur)
                if not any(n == name for n, *_ in kids.get(parent, [])):
                    kids.setdefault(parent, []).append((name, True, 0, None))
                cur = parent
        if "home" in kids or any(k.startswith("home/") for k in kids):
            kids.setdefault("", []).append(("home", True, 0, None))
        if "root" in kids or any(k.startswith("root/") for k in kids):
            kids.setdefault("", []).append(("root", True, 0, None))
        self._ls[v["id"]] = kids
        return kids

    def exists(self, v, rel):
        kids = self.listing(v)
        parent, name = os.path.split(rel)
        return any(n == name for n, *_ in kids.get(parent, []))

    def head(self, v, rel, limit=16384):
        b = restic_bin()
        if not b:
            raise engine.Failed(MISSING_RESTIC)
        try:
            p = subprocess.Popen([b, "dump", "--no-lock", v["id"], to_abs(rel, v.get("home") or settings.home())],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=self.env())
        except OSError as e:
            raise engine.Failed("restic could not be started: %s" % (e.strerror or e))
        try:
            data = p.stdout.read(limit)
        finally:
            p.kill()
            p.wait()
        return data

    @contextlib.contextmanager
    def opened(self, v, items):
        """restic restores the items into a staging folder of the cache, laid out as home/ root/."""
        home = v.get("home") or settings.home()
        base = os.path.join(paths.cache_dir(CFG_APP, create=True), "staging-%s-%d" % (engine.stamp(), os.getpid()))
        safety.check_write(base)
        stage, view = os.path.join(base, "stage"), os.path.join(base, "view")
        os.makedirs(stage)
        os.makedirs(view)
        try:
            inc = []
            for it in items:
                inc += ["--include", escape_restic_pattern(to_abs(restore.check_item(it), home))]
            self.run("restore", "--no-lock", v["id"], "--target", stage, *inc, timeout=24 * 3600)
            h = os.path.join(stage, home.lstrip("/"))
            if os.path.isdir(h):
                os.rename(h, os.path.join(view, "home"))
            os.rename(stage, os.path.join(view, "root"))
            yield view
        finally:
            engine._rmtree(base)
