"""JSON settings files: load with defaults, atomic save, merge-on-save, re-read on outside change
(standard library only).

    path = config.path("nfua-calc", "settings.json")     # $NFUA_CALC_CONFIG overrides (tests)
    cfg = config.Config(path, DEFAULTS)                   # cfg.data = defaults + file
    cfg.change({"mode": "programmer"})                    # writes ONLY that key into the file
    if cfg.changed_on_disk():                             # someone else wrote the file
        changed = cfg.reload()                            # -> set of top-level keys that differ

The rule from the hook round: a running app must never write an old value back over a change
made from outside. So nothing here dumps the whole in-memory dict: `change()` re-reads the file
under a lock, replaces the named keys and renames a fsynced temp file over it.

Model: nfua-paint/cfgcli.py `merge_write` (flock + pid temp name + fsync + rename),
nfua-search/config.py `Config.load` (a file that cannot be read changes nothing: the last good
settings stay in force, also across restarts through `<file>.lastgood`), nfua-desktop's
(mtime_ns, size) signature to tell its own writes from outside ones.
"""

import copy
import fcntl
import json
import os
import stat
import tempfile

from nfua_common.instance import env_name


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


PLACES_FILE = "windows.json"           # the window places of nfua_common.qt.winstate.remember


def path(app, name="config.json"):
    """`$<APP>_CONFIG` when set, else `$XDG_CONFIG_HOME/<app>/<name>`. `$<APP>_CONFIG` names the
    app's SETTINGS file: it never stands for the window places file (PLACES_FILE, 0.2.41: until
    0.2.40 the window places were merged into the settings file the variable named, and a broken
    one was replaced). With the variable set, that file is `<its folder>/<its name without .json>.
    windows.json`, beside the overridden file (a test's folder stays the test's)."""
    given = os.environ.get(env_name(app, "CONFIG"))
    if given and name == PLACES_FILE:
        stem = os.path.basename(given)
        stem = stem[:-5] if stem.endswith(".json") else stem
        return os.path.join(os.path.dirname(given), "%s.%s" % (stem or "config", PLACES_FILE))
    return given or os.path.join(config_home(), app, name)


def signature(p):
    """(mtime_ns, size, inode) of the file, None when it is missing."""
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def read_checked(p):
    """(dict, error): ({}, None) when the file is missing, ({}, "reason") when it is not a JSON
    object."""
    try:
        with open(p, encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        return {}, None
    except OSError as e:
        return {}, "%s: %s" % (p, e)
    try:
        data = json.loads(raw)
    except ValueError as e:
        return {}, "%s: %s" % (p, e)
    if not isinstance(data, dict):
        return {}, "%s: must hold one { } object" % p
    return data, None


def read(p):
    """The file as a dict; {} when missing or unreadable."""
    return read_checked(p)[0]


_cache = {}


def cached(p):
    """The file as a dict, read again only when the file changed: one os.stat per call, for a
    hot path that asks for a setting often (a key handler, a paint, a clipboard event).
    The SAME dict comes back until the file changes: treat it as read only. {} when the file
    is missing; a file that cannot be read keeps the last good dict in force (as Config does).

        if config.cached(PATH).get("sounds", True): ...

    With defaults and a clean hook: `Config(...).fresh()`."""
    sig = signature(p)
    hit = _cache.get(p)
    if hit and hit[0] == sig:
        return hit[1]
    data, err = read_checked(p)
    if err and hit:
        data = hit[1]
    _cache[p] = (sig, data)
    return data


def atomic_write(p, data, indent=1):
    """Write `data` (a dict, or ready text) to `p` through a fsynced unique temp file + rename.
    Follows symlinks (`os.path.realpath`) and preserves existing file permissions (`st_mode`)."""
    target = os.path.realpath(p) if os.path.islink(p) else p
    folder = os.path.dirname(target) or "."
    os.makedirs(folder, exist_ok=True)
    mode = 0o644
    try:
        mode = stat.S_IMODE(os.stat(target).st_mode)
    except OSError:
        pass
    text = data if isinstance(data, str) else json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    prefix = ".%s.tmp." % (os.path.basename(target) or "cfg")
    fd, tmp = tempfile.mkstemp(prefix=prefix, dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
        dir_fd = os.open(folder, flags)
    except OSError:
        dir_fd = None
    if dir_fd is not None:
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
        finally:
            os.close(dir_fd)


# ------------------------------------------------------------------ dotted keys
def get_in(data, key, default=None):
    """`get_in(d, "tasks.gap")` = d["tasks"]["gap"]."""
    cur = data
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def set_in(data, key, value):
    parts = key.split(".")
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = cur[part] = {}
        cur = nxt
    cur[parts[-1]] = value


def del_in(data, key):
    parts = key.split(".")
    cur = data
    for part in parts[:-1]:
        cur = cur.get(part) if isinstance(cur, dict) else None
        if not isinstance(cur, dict):
            return
    cur.pop(parts[-1], None)


def merge_write(p, changes, remove=(), indent=1, replace_broken=False):
    """Put `changes` (key -> value; dotted keys reach into nested objects) into the file and
    drop the keys in `remove`, keeping every other key as the file has it NOW. Locked against
    other writers that use this function, and atomic. Returns the merged dict.

    A file that cannot be read as a JSON object is not overwritten: ValueError. For apps whose
    policy is "a broken settings file is replaced": `replace_broken=True` starts again from an
    empty object, `replace_broken=<dict>` from that dict (the app's whole state); the broken
    text is kept once as `<file>.broken`."""
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data, err = read_checked(p)
        if err:
            if replace_broken is False or replace_broken is None:
                raise ValueError(err)
            try:
                os.replace(p, p + ".broken")
            except OSError:
                pass
            data = copy.deepcopy(replace_broken) if isinstance(replace_broken, dict) else {}
        for k, v in changes.items():
            set_in(data, k, v)
        for k in remove:
            del_in(data, k)
        atomic_write(p, data, indent)
        return data


# ------------------------------------------------------------------ saving a whole state
_MISSING = object()


def leaves(data, nested=None, _prefix=""):
    """A settings dict as {dotted key: value}. `nested=None`: every non-empty object is opened;
    `nested=("programmer", "units")`: only those (dotted) keys are opened, any other object is
    one value (a geometry dict, a list of anything)."""
    out = {}
    for k, v in data.items():
        key = _prefix + k
        if isinstance(v, dict) and v and (nested is None or key in nested):
            out.update(leaves(v, nested, key + "."))
        else:
            out[key] = v
    return out


def baseline(file_data, own_state):
    """What to compare a later state against so that only real changes are written: the file's
    values, plus the app's own current values for keys the file does not have (a default nobody
    touched is then never written, and a value the app changes away from the file's is).
    Take it right after loading: `since = config.baseline(config.read(path), window_state())`."""
    return deep_merge(copy.deepcopy(own_state), copy.deepcopy(file_data))


def diff(now, since, nested=None):
    """(changes, removed): the leaves of `now` that differ from `since`, as dotted keys, and
    the leaves of `since` that `now` no longer has."""
    a, b = leaves(now, nested), leaves(since, nested)
    changes = {k: v for k, v in a.items() if b.get(k, _MISSING) != v}
    return changes, [k for k in b if k not in a]


def save_changes(p, now, since, nested=None, replace_broken=False, remove_missing=False):
    """Write the leaves of the app's state `now` that changed since `since` (see baseline) into
    the file; every other key, and every sibling inside a nested object, stays as the file has
    it now. Nothing is written when nothing changed (but a broken file is still replaced when
    `replace_broken` is set: True = by `now`). Returns the new baseline: a copy of `now`.

        self.since = config.save_changes(path, self.state(), self.since, nested=("programmer",))"""
    changes, removed = diff(now, since, nested)
    if replace_broken is True:
        replace_broken = now
    removed = removed if remove_missing else ()
    if changes or removed or (replace_broken is not False and read_checked(p)[1]):
        merge_write(p, changes, removed, replace_broken=replace_broken)
    return copy.deepcopy(now)


def deep_merge(base, over):
    """`over` laid on `base` in place: objects merge key by key, everything else replaces."""
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


class Config:
    """A settings file with defaults.

    data      defaults + file (what the app uses)
    user      what the file holds
    error     None, or why the file could not be read (then `fallback` says what is in force)
    clean(data) -> data: optional hook that validates / clamps after every load."""

    def __init__(self, p, defaults=None, clean=None, lastgood=True, replace_broken=False):
        self.path = p
        self.defaults = defaults or {}
        self.clean = clean
        self.lastgood = lastgood
        self.replace_broken = replace_broken      # True: change() replaces a broken file
        self.data, self.user = copy.deepcopy(self.defaults), {}
        self.error = self.fallback = None
        self.sig = None
        self._good = None
        self.load()

    # ------------------------------------------------------------------ reading
    def _build(self, user):
        data = deep_merge(copy.deepcopy(self.defaults), copy.deepcopy(user))
        return self.clean(data) if self.clean else data

    def load(self):
        had = self._good
        self.error = self.fallback = None
        self.sig = signature(self.path)
        user, err = read_checked(self.path)
        if err is None:
            self.data, self.user = self._build(user), user
            self._good = (self.data, self.user)
            if self.lastgood and user:
                self._keep_copy()
            return self
        self.error = err                      # a typo in the file must not reset the settings
        good = had or self._read_copy()
        if good:
            self.data, self.user = good
            self._good = good
            self.fallback = "the last good settings stay in force"
        else:
            self.data, self.user = self._build({}), {}
            self.fallback = "defaults in use"
        return self

    def _keep_copy(self):
        good = self.path + ".lastgood"
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = f.read()
            try:
                with open(good, encoding="utf-8") as f:
                    if f.read() == raw:
                        return
            except OSError:
                pass
            atomic_write(good, raw)
        except OSError:
            pass

    def _read_copy(self):
        user, err = read_checked(self.path + ".lastgood")
        if err or not user:
            return None
        return self._build(user), user

    def changed_on_disk(self):
        """True when the file is not the one this object last read or wrote."""
        return signature(self.path) != self.sig

    def reload(self):
        """Re-read the file; returns the set of top-level keys whose value changed."""
        old = self.data
        self.load()
        return {k for k in set(old) | set(self.data) if old.get(k) != self.data.get(k)}

    def get(self, key, default=None):
        return get_in(self.data, key, default)

    def fresh(self):
        """`data`, re-read first when the file changed since the last look (one os.stat per
        call: the cached reader for a hot path). The dict is replaced, not edited, on a change:
        `cfg.fresh() is cfg.fresh()` while the file stays the same."""
        if signature(self.path) != self.sig:
            self.load()
        return self.data

    # ------------------------------------------------------------------ writing
    def change(self, changes, remove=()):
        """Set keys (dotted keys allowed) in memory and in the file; only these keys are written,
        everything else in the file stays as it is on disk now. Outside changes to OTHER keys
        are picked up into `data` on the way. Raises ValueError when the file on disk is broken
        (it is left alone; with `replace_broken=True` it is replaced by the last settings this
        object could read plus the change), OSError when it cannot be written."""
        merged = merge_write(self.path, changes, remove,
                             replace_broken=self.user if self.replace_broken else False)
        self.sig = signature(self.path)
        self.user = merged
        self.data = self._build(merged)
        self._good = (self.data, self.user)
        self.error = self.fallback = None
        return self.data

    def set(self, key, value):
        return self.change({key: value})
