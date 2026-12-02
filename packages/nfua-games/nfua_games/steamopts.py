"""Steam launch options set by the Game Library (opt-in, the user's request 2026-11-20):
`nfua-games --run -- … %command%` written into each chosen game's LaunchOptions in every Steam
account's `userdata/<id>/config/localconfig.vdf`, chained with what is there, never twice.

Which games: a game's own choice (`profiles` field steam_option on / off), else the setting
`steam_options_all` (all Steam games, new ones at the next apply).

Rules:
- Steam must be closed while the file is written (it rewrites the file when it exits and would
  drop the change). Running Steam: refused unless the caller closes it with Steam's own
  `steam -shutdown` (close_steam=True: waits for it to exit; never kills it) or waits for it
  (`wait_and_apply`: blocks on the process with a pidfd, no polling).
- Before the first write a copy of the file is kept (`<state>/steam-backups/<id>-localconfig.original.vdf`,
  never overwritten) plus one per apply (the 5 newest); every game's old text is recorded
  (`<state>/steam-launch-options.json`), and undo puts it back exactly (a key or block the Game
  Library added is removed again). A text the user edited by hand afterwards: only our part
  (`…nfua-games --run [--]`) is taken out.
- Everything else of the file stays byte for byte (vdfedit).
- Gate: refused in an automation session / read-only mode; in a test harness only files inside
  $NFUA_GAMES_FENCE are written. `plan()` is read only and allowed everywhere.
"""
import glob
import json
import os
import re
import select
import shutil
import subprocess
import time

from nfua_common import config, paths

from . import SHORT, launch, profiles, steam, store, vdfedit

APPS_PATH = ("UserLocalConfigStore", "Software", "Valve", "Steam")
KEY = "LaunchOptions"
KEEP_BACKUPS = 5
OURS = re.compile(r"(?:(?<=\s)|^)(?:\S*/)?nfua-games\s+--run(?:\s+--game\s+\S+)?(?:\s+--(?=\s))?\s*")


def records_file():
    return os.path.join(paths.state_dir(SHORT), "steam-launch-options.json")


def backup_dir():
    return os.path.join(paths.state_dir(SHORT), "steam-backups")


def records():
    d = config.read(records_file()) or {}
    g = d.get("games") if isinstance(d, dict) else None
    return g if isinstance(g, dict) else {}


def _save_records(recs):
    config.atomic_write(records_file(), {"format": 1, "games": recs})


def accounts(sroot):
    """[(account id, localconfig path)] of every Steam account found."""
    out = []
    for d in sorted(glob.glob(os.path.join(sroot, "userdata", "*"))):
        acc = os.path.basename(d)
        f = os.path.join(d, "config", "localconfig.vdf")
        if acc.isdigit() and acc != "0" and os.path.isfile(f):
            out.append((acc, f))
    return out


def wanted(games, settings=None, profs=None):
    """{appid: True / False / None} for every Steam game: True = the line should be there; False =
    switched off for this game (the line goes, even one the user put in by hand); None = not chosen
    (a line the Game Library wrote goes, one put in by hand stays)."""
    settings = settings if settings is not None else store.settings()
    out = {}
    for g in games:
        if g["source"] != "steam" or not g.get("appid") or not (g.get("installed", True) or g.get("installing")):
            continue                             # owned but not installed: set up once it is installed
        p = (profs or {}).get(g["id"]) if profs is not None else profiles.get(g["id"])
        choice = (p or {}).get("steam_option", "default")
        if choice == "off":
            out[g["appid"]] = False          # switched off on purpose: also a line put in by hand is taken out
        else:
            out[g["appid"]] = choice == "on" or (choice == "default" and bool(settings.get("steam_options_all"))) or None
    return out


def compose(current):
    """The text with the Game Library's wrapper chained in (None when it is there already)."""
    g = {"launch_options": current or ""}
    if launch.has_wrapper(g):
        return None
    return launch.launch_option(g)


def strip_ours(text):
    """TEXT without the Game Library's wrapper words (a text the user edited by hand)."""
    t = OURS.sub("", text or "", count=1)
    return re.sub(r"[ \t]+", " ", t).strip()


def _gate_write(path):
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    if paths.in_test():
        fence = os.environ.get("NFUA_GAMES_FENCE")
        if not fence or not (os.path.realpath(path) + os.sep).startswith(os.path.realpath(fence) + os.sep):
            raise launch.Refused("test harness: %s is outside $NFUA_GAMES_FENCE, never written" % path)


def _actions(doc, appids_want, recs, acc, names):
    """[(appid, action, before, after)] for one account; edits are made on DOC."""
    steam_blk = doc.find(*APPS_PATH)
    out = []
    if steam_blk is None:
        return out, None
    apps = steam_blk.block("apps")
    todo = dict(appids_want)
    for rk in recs:                      # games written earlier but not in the library any more: undo
        a, _, aid = rk.partition(":")
        if a == acc and aid not in todo:
            todo[aid] = False
    for aid, want in sorted(todo.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        rk = "%s:%s" % (acc, aid)
        rec = recs.get(rk)
        app = apps.block(aid) if apps is not None else None
        cur = app.value(KEY) if app is not None else None
        if want:
            new = compose(cur)
            if new is None:
                out.append((aid, "already", cur, cur, None))
                continue
            out.append((aid, "set", cur, new, {"old": cur, "new": new,
                                               "created": "key" if app is not None and cur is None else
                                               ("app" if app is None else None)}))
        elif rec is None and want is False and cur and launch.has_wrapper({"launch_options": cur}):
            out.append((aid, "unwrap", cur, strip_ours(cur), {}))   # put in by hand, switched off here
        elif rec is not None:
            if cur is None:
                out.append((aid, "forget", cur, cur, None))          # gone already (Steam removed it)
            elif cur == rec.get("new"):
                out.append((aid, "undo", cur, rec.get("old"), rec))
            elif launch.has_wrapper({"launch_options": cur}):
                out.append((aid, "unwrap", cur, strip_ours(cur), rec))
            else:
                out.append((aid, "forget", cur, cur, None))          # the user took it out already
    return out, apps


def plan(lib=None, settings=None, environ=None):
    """Read only: per account and game what an apply would change ({"accounts": [...]})."""
    from . import library
    sroot = steam.root(environ)
    res = {"steam_root": sroot or "", "steam_running": bool(sroot) and steam.steam_running(), "accounts": [],
           "changes": 0}
    if not sroot:
        return res
    lib = lib or library.scan(environ, with_running=False)
    names = {g["appid"]: g["name"] for g in lib["games"] if g["source"] == "steam"}
    want = wanted(lib["games"], settings)
    recs = records()
    for acc, f in accounts(sroot):
        with open(f, "rb") as fh:
            doc = vdfedit.Doc(fh.read())
        acts, _apps = _actions(doc, want, recs, acc, names)
        rows = [{"appid": a, "name": names.get(a, a), "action": act, "before": b, "after": af}
                for a, act, b, af, _r in acts]
        res["accounts"].append({"account": acc, "file": f, "games": rows})
        res["changes"] += sum(1 for r in rows if r["action"] in ("set", "undo", "unwrap"))
    return res


def _backup(acc, path, raw):
    d = backup_dir()
    os.makedirs(d, exist_ok=True)
    orig = os.path.join(d, "%s-localconfig.original.vdf" % acc)
    if not os.path.exists(orig):
        with open(orig, "wb") as f:
            f.write(raw)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with open(os.path.join(d, "%s-localconfig.%s.vdf" % (acc, stamp)), "wb") as f:
        f.write(raw)
    olds = sorted(glob.glob(os.path.join(d, "%s-localconfig.2*.vdf" % acc)))
    for p in olds[:-KEEP_BACKUPS]:
        os.remove(p)
    return orig


def _write(path, raw, before_stat):
    st = os.stat(path)
    if (st.st_size, st.st_mtime_ns) != before_stat:
        raise launch.Refused("%s changed while it was being edited (Steam running?): nothing written" % path)
    tmp = os.path.join(os.path.dirname(path), ".localconfig.vdf.nfua-games-tmp")
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, path)


def close_steam(timeout=None):
    """Steam's own `steam -shutdown`, then wait until no Steam process is left. Never kills."""
    if not steam.steam_running():
        return True
    argv = [launch.steam_cmd(), "-shutdown"]
    why = launch.fenced(argv)
    if why:
        raise launch.Refused(why)
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    end = time.monotonic() + float(timeout or os.environ.get("NFUA_GAMES_STEAM_EXIT_WAIT") or 90)
    while time.monotonic() < end:
        if not steam.steam_running():
            time.sleep(0.5)                       # let it finish its own file writes
            return True
        time.sleep(0.25)
    return False


class GameRunning(launch.Refused):
    """Steam cannot be closed now: a Steam game runs (closing Steam would end it)."""


def steam_busy(lib=None, exclude_appid=None, environ=None):
    """Check if Steam is running and busy with another Steam game or an active Steam download.
    Returns {"running": [(appid, name), ...], "downloads": [(appid, name), ...]}.
    When Steam is not running, returns empty lists (no Steam shutdown is needed)."""
    if not steam.steam_running():
        return {"running": [], "downloads": []}
    names = {}
    if lib:
        for g in lib.get("games", []):
            if g.get("appid"):
                names[str(g["appid"])] = g.get("name") or ("Steam app %s" % g["appid"])
    ex = str(exclude_appid) if exclude_appid else None
    run_ids = sorted(a for a in steam.running_appids() if a != ex)
    running = [(a, names.get(a, "Steam app %s" % a)) for a in run_ids]
    dl_map = {a: n for a, n in steam.active_downloads(environ=environ) if a != ex}
    downloads = [(a, dl_map[a]) for a in sorted(dl_map)]
    return {"running": running, "downloads": downloads}


class _ApplyLock:
    """Short file lock serializing localconfig/config VDF writes between the window and watcher."""

    def __init__(self):
        self.fd = None

    def __enter__(self):
        import fcntl
        try:
            lf = os.path.join(paths.runtime_dir(SHORT, create=True), "steam-apply.lock")
            self.fd = os.open(lf, os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        except OSError:
            if self.fd is not None:
                try:
                    os.close(self.fd)
                except OSError:
                    pass
                self.fd = None
        return self

    def __exit__(self, *_):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


def reopen_steam():
    """Start Steam again quietly (`steam -silent`), gated and fenced. Returns True if started."""
    if launch.gate():
        return False
    argv = [launch.steam_cmd(), "-silent"]
    if launch.fenced(argv):
        return False
    from nfua_common import restart, scale
    env = dict(os.environ) if paths.in_test() else scale.child_env()
    restart.start_detached(argv, env)
    return True


def apply(close=False, lib=None, settings=None, reopen=False, allow_running=False):
    """Write what `plan` says (gated). Steam running: refused, or closed first with close=True
    (never while a Steam game runs unless allow_running=True: GameRunning) and, with reopen=True,
    started again quietly afterwards (`steam -silent`). Returns {"written", "accounts",
    "steam_closed", "steam_reopened"}."""
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    closed = False
    if steam.steam_running():
        if not close:
            raise launch.Refused("Steam is running: it saves its settings when it closes and would drop the change. "
                                 "Close Steam first (or let the Game Library close it).")
        if not allow_running and steam.running_appids():
            raise GameRunning("A Steam game is running, so Steam is not closed now: the games are set up as soon "
                              "as Steam has closed.")
        if not close_steam():
            raise launch.Refused("Steam did not close in time: nothing written.")
        closed = True
    with _ApplyLock():
        if steam.steam_running():
            raise launch.Refused("Steam started while settings were being applied: nothing written.")
        try:
            from . import shaders
            shaders.apply_default_once()
        except Exception:
            pass
        res = _apply(lib, settings)
    res["steam_closed"] = closed
    res["steam_reopened"] = False
    if closed and reopen:
        res["steam_reopened"] = reopen_steam()
    return res


def _apply(lib=None, settings=None):
    from . import library
    sroot = steam.root()
    if not sroot:
        return {"written": [], "accounts": []}
    lib = lib or library.scan(with_running=False)
    names = {x["appid"]: x["name"] for x in lib["games"] if x["source"] == "steam"}
    want = wanted(lib["games"], settings)
    recs = records()
    written, report = [], []
    for acc, f in accounts(sroot):
        _gate_write(f)
        with open(f, "rb") as fh:
            raw = fh.read()
        st = os.stat(f)
        doc = vdfedit.Doc(raw)
        acts, apps = _actions(doc, want, recs, acc, names)
        changes = []
        for aid, act, before, after, rec in acts:
            rk = "%s:%s" % (acc, aid)
            if act == "set":
                if apps is None:
                    continue
                app = apps.block(aid)
                if app is None:
                    app = doc.add_block(apps, aid)
                doc.set_value(app, KEY, after)
                recs[rk] = dict(rec, at=int(time.time()))
                changes.append((aid, act, before, after))
            elif act == "undo":
                app = apps.block(aid)
                if rec.get("created") == "app" and len(app.items) == 1:
                    doc.remove_block(apps, aid)
                elif rec.get("created") in ("key", "app"):
                    doc.remove_key(app, KEY)
                else:
                    doc.set_value(app, KEY, rec.get("old") or "")
                recs.pop(rk, None)
                changes.append((aid, act, before, rec.get("old")))
            elif act == "unwrap":
                doc.set_value(apps.block(aid), KEY, after)
                recs.pop(rk, None)
                changes.append((aid, act, before, after))
            elif act == "forget":
                recs.pop(rk, None)
        new = doc.result()
        if new != raw:
            _backup(acc, f, raw)
            _write(f, new, (st.st_size, st.st_mtime_ns))
        for aid, act, before, after in changes:
            written.append({"account": acc, "appid": aid, "name": names.get(aid, aid), "action": act,
                            "before": before, "after": after})
        report.append({"account": acc, "file": f, "changed": new != raw})
    _save_records(recs)
    if written and not _IN_WATCHER[0]:
        wake_watcher()
    return {"written": written, "accounts": report}


_IN_WATCHER = [False]


def set_all(on):
    """The all-games box: on = every Steam game (games' own choices cleared, so "all" means all;
    a game unticked afterwards stays out); off = only games ticked one by one. Gated."""
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    config.merge_write(store.settings_path(), {"steam_options_all": bool(on)})
    if on:
        for gid, p in profiles.all_profiles().items():
            if p.get("steam_option") != "default":
                profiles.set_fields(gid, {"steam_option": "default"})
    wake_watcher()


def undo_all():
    """Every game back as it was before the Game Library wrote it: the all-games setting off, every
    game's own choice cleared, then apply (gated; Steam must be closed)."""
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    config.merge_write(store.settings_path(), {"steam_options_all": False})
    for gid, p in profiles.all_profiles().items():
        if p.get("steam_option") != "default":
            profiles.set_fields(gid, {"steam_option": "default"})
    wake_watcher()


def steam_pids():
    return steam.steam_pids()


def enabled(settings=None):
    """Anything for the watcher to keep up: the automatic setup on, a game ticked, or records to undo."""
    settings = settings if settings is not None else store.settings()
    return bool(settings.get("steam_options_all") or records()
                or any(p.get("steam_option") == "on" for p in profiles.all_profiles().values()))


def pid_dir():
    """Where Steam writes steam.pid when it starts ($NFUA_GAMES_STEAM_PIDDIR in tests)."""
    return os.environ.get("NFUA_GAMES_STEAM_PIDDIR") or os.path.join(os.path.expanduser("~"), ".steam")


def _wait_exit(pids):
    fds = []
    for pid in pids:
        try:
            fds.append(os.pidfd_open(pid))
        except OSError:
            pass
    if fds:
        select.select(fds, [], [])
        for f in fds:
            os.close(f)


def wake_file():
    return os.path.join(paths.runtime_dir(SHORT, create=True), "steam-watch.wake")


def wake_watcher():
    """Tell a waiting watcher to look again (the setup changed): a write in our own runtime folder."""
    try:
        with open(wake_file(), "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def _wait_start(folders, fallback=600):
    """Block until something is written in one of FOLDERS (Steam writes steam.pid in its folder
    when it starts; the Game Library writes its wake file): inotify, no polling; a slow fallback
    sleep when none can be watched."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        time.sleep(fallback)
        return
    try:
        IN_CLOSE_WRITE, IN_MOVED_TO, IN_CREATE = 0x8, 0x80, 0x100
        n = 0
        for folder in folders:
            if os.path.isdir(folder) and libc.inotify_add_watch(
                    fd, os.fsencode(folder), IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE) >= 0:
                n += 1
        if not n:
            time.sleep(fallback)
            return
        os.read(fd, 4096)
    finally:
        os.close(fd)


def log(text):
    try:
        p = os.path.join(paths.state_dir(SHORT), "steam-watch.log")
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def _watch_apply_locked():
    """Run one guarded watcher VDF pass under _ApplyLock; re-checks Steam running inside the lock
    so a Steam launch racing with lock acquisition never causes writes while Steam is running."""
    from . import shaders
    with _ApplyLock():
        if steam.steam_running():
            return None
        try:
            shaders.apply_default_once()
        except Exception as e:
            log("shader-default error: %s: %s" % (type(e).__name__, e))
        try:
            pl = plan()
            if pl["steam_running"]:
                return None
            if pl["changes"]:
                last = _apply()
                log("written: %s" % ", ".join("%s:%s %s" % (w["account"], w["appid"], w["action"])
                                              for w in last["written"]) or "nothing")
                return last
        except launch.Refused as e:
            log("refused: %s" % e)
        except Exception as e:                # a broken file must not end the watcher in a loop
            log("error: %s: %s" % (type(e).__name__, e))
    return None


def watch(once=False, lock_name="steam-watch"):
    """The automatic setup: whenever Steam is not running, write what is missing (new games too);
    while Steam runs, wait for it to exit (pidfd); while it is closed, wait for it to start
    (inotify on steam.pid's folder). No polling. Ends when nothing is enabled any more, and at once
    when another watcher runs. once=True: one pass (wait for Steam to close, write, return)."""
    import fcntl
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    lf = os.path.join(paths.runtime_dir(SHORT, create=True), lock_name + ".lock")
    fd = os.open(lf, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    last = None
    _IN_WATCHER[0] = True
    try:
        try:
            launch.recover()
        except Exception as e:
            log("session-recover error: %s: %s" % (type(e).__name__, e))
        while enabled():
            pids = steam.steam_pids()
            if pids:
                _wait_exit(pids)
                time.sleep(1.0)                  # Steam writes its files on the way out
                continue
            res = _watch_apply_locked()
            if res is not None:
                last = res
            elif steam.steam_running():
                continue
            if once:
                return last or {"written": [], "accounts": []}
            if not enabled():
                break
            _wait_start([pid_dir(), os.path.dirname(wake_file())])
            time.sleep(0.5)
        return last
    finally:
        os.close(fd)


def watcher_status():
    """{"running", "pid", "enabled", "log"}: read only (the lock is held while it runs)."""
    import fcntl
    lf = os.path.join(paths.runtime_dir(SHORT, create=True), "steam-watch.lock")
    running, pid = False, None
    try:
        fd = os.open(lf, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        fd = None
    if fd is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            running = True
            try:
                pid = int(os.pread(fd, 32, 0).decode().strip() or 0) or None
            except (OSError, ValueError):
                pid = None
        os.close(fd)
    return {"running": running, "pid": pid, "enabled": enabled(),
            "log": os.path.join(paths.state_dir(SHORT), "steam-watch.log")}


def stop_watcher(timeout=5.0):
    """SIGTERM to the watcher's own pid (from its lock file); it ends at once. Gated."""
    import signal
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    st = watcher_status()
    if not st["running"] or not st["pid"]:
        return {"stopped": False, "was_running": st["running"]}
    try:
        with open("/proc/%d/cmdline" % st["pid"], "rb") as f:
            if b"--steam-watch" not in f.read():
                raise launch.Refused("pid %d is not the Steam setup watcher" % st["pid"])
        os.kill(st["pid"], signal.SIGTERM)
    except OSError:
        pass
    end = time.monotonic() + timeout
    while time.monotonic() < end and watcher_status()["running"]:
        time.sleep(0.05)
    return {"stopped": not watcher_status()["running"], "was_running": True, "pid": st["pid"]}


def wait_and_apply():
    return watch(once=True)


UNIT = "nfua-games-watch"
UNIT_DESCRIPTION = "Game Library (Steam watcher)"


def start_watcher(force=False):
    """The watcher as the user unit `nfua-games-watch` ("Game Library (Steam watcher)"), through the
    library's restart helper: a fixed name (old numbered `nfua-games-watch-<n>` units are stopped
    first), the session's environment. Nothing happens when a watcher already runs (force=True
    restarts it). In a test harness only the helper's test mode is used ($NFUA_COMMON_RESTART_TEST:
    the call is recorded and the watcher started detached), never the real units."""
    import sys
    from nfua_common import restart
    g = launch.gate()
    if g:
        raise launch.Refused(g)
    argv = [sys.executable, launch.OWN_RUN, "--steam-watch"]
    why = launch.fenced(argv)
    if why:
        raise launch.Refused(why)
    if not force and watcher_status()["running"]:
        return False
    env = None
    if paths.in_test():
        if not restart.test_file():
            raise launch.Refused("test harness without $NFUA_COMMON_RESTART_TEST: no unit is started")
        env = dict(os.environ)
    ok, detail = restart.start_unit(argv, UNIT, env=env, fixed=True, description=UNIT_DESCRIPTION)
    if not ok:
        raise launch.Refused("The Steam watcher could not be started: %s" % detail)
    return True


start_waiter = start_watcher


_ = shutil
