"""What every category is made of (standard library only: the root helper loads it too).

    ctx = Ctx(home="/home/jdoe", uid=1000)            # the real machine: Ctx.for_user()
    cat.scan(ctx)  -> Scan                              # read only, never changes anything
    cat.clean(ctx, options) -> Cleaned                  # through the category's Fence only

A test gives `root=` (a stand-in tree for /tmp, /var ...), `proc=` (a stand-in /proc), `now=`, and a
`run=` function for the stand-in commands; nothing here reads $HOME or the environment by itself.
"""

import os
import pwd
import stat
import subprocess
import time

from nfua_cleanup import guard

DAY = 86400
SAMPLE = 200            # file names kept per category for "View Files" / the plan


class Ctx:
    def __init__(self, home=None, uid=None, root="/", proc="/proc", now=None, env=None, run=None, protect=()):
        self.uid = os.getuid() if uid is None else uid
        self.home = os.path.normpath(home) if home else None
        self.root = os.path.normpath(root)
        self.proc = proc
        self._now = now
        self.env = dict(os.environ if env is None else env)
        self.runner = run or default_run
        self.protect = list(protect)

    @classmethod
    def for_user(cls, **kw):
        """The running user: home from $HOME (a test's throwaway HOME counts), root "/"."""
        home = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
        root = os.environ.get("NFUA_CLEANUP_ROOT") or "/"
        proc = os.environ.get("NFUA_CLEANUP_PROC") or "/proc"
        return cls(home=home, root=root, proc=proc, **kw)

    @property
    def now(self):
        return self._now if self._now is not None else time.time()

    def at(self, path):
        """A system path under the context's root ("/" for real)."""
        return path if self.root == "/" else self.root + "/" + path.lstrip("/")

    def xdg(self, var, default):
        """An XDG base folder of the user: the variable when it is an absolute path below the home,
        else the default below the home (a variable that points elsewhere is not trusted)."""
        v = self.env.get(var, "")
        if v and guard.normal(v) and self.home and guard.inside(v, self.home) and v != self.home:
            return v
        return os.path.join(self.home, default)

    def cache_home(self):
        return self.xdg("XDG_CACHE_HOME", ".cache")

    def data_home(self):
        return self.xdg("XDG_DATA_HOME", ".local/share")

    def state_home(self):
        return self.xdg("XDG_STATE_HOME", ".local/state")

    def config_home(self):
        return self.xdg("XDG_CONFIG_HOME", ".config")

    def run(self, argv, timeout=120):
        return self.runner(argv, timeout)

    def fence(self, roots, system=False):
        return guard.Fence(roots, home=None if system else self.home, protect=self.protect, system_root=self.root)


def default_run(argv, timeout=120):
    """(exit code, stdout, stderr) of a command; 127 when it is not installed. No shell, C locale."""
    env = dict(os.environ, LC_ALL="C", LANG="C", DEBIAN_FRONTEND="noninteractive")
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "%s: not installed" % argv[0]
    except subprocess.TimeoutExpired:
        return 124, "", "%s: no answer in %d s" % (argv[0], timeout)


class Scan:
    """What a category would free. `available` False = greyed, with `reason`."""

    def __init__(self, size=0, files=0, items=None, available=True, reason="", view=None, options=None,
                 extra=None, estimate=False):
        self.size, self.files = size, files
        self.items = items or []
        self.available, self.reason = available, reason
        self.view = view                 # folder for "View Files"
        self.options = options or {}     # what the user may choose (journal target, kernel list ...)
        self.extra = extra or {}
        self.estimate = estimate

    def json(self):
        return {"size": self.size, "files": self.files, "available": self.available, "reason": self.reason,
                "view": self.view, "items": self.items[:SAMPLE], "options": self.options, "estimate": self.estimate,
                **self.extra}


class Cleaned:
    def __init__(self, freed=0, files=0, problems=None, skipped=None, detail=""):
        self.freed, self.files = freed, files
        self.problems = problems or []
        self.skipped = skipped or []
        self.detail = detail

    def json(self):
        return {"freed": self.freed, "files": self.files, "problems": self.problems[:50],
                "skipped": self.skipped[:50], "detail": self.detail}


class Category:
    id = ""
    name = ""
    description = ""
    system = False          # True: needs the root helper to clean
    default = False         # ticked when the list opens
    hidden_when_absent = False   # leave it out of the list when the tool is not installed

    def roots(self, ctx):
        return []

    def scan(self, ctx):
        raise NotImplementedError

    def clean(self, ctx, options=None):
        raise NotImplementedError

    def meta(self):
        return {"id": self.id, "name": self.name, "description": self.description, "system": self.system,
                "default": self.default}


# --------------------------------------------------------------------------- file-walk categories
class FileCategory(Category):
    """Every file below the roots that `wanted(ctx, path, st)` accepts (default: all). Clean walks
    again (never trusts an old list), removes through the Fence, then removes folders left empty."""

    keep_dirs = False         # True: leave the folder tree, remove only files
    min_age_days = 0          # >0: a file must be older than this (newest of modification and access time)
    owner_only = False        # True: only files of the user (for shared folders like /tmp)
    kept_subdirs = ()         # folders (relative to a root) that stay even when empty

    def wanted(self, ctx, path, st):
        if self.owner_only and st.st_uid != ctx.uid:
            return False
        if stat.S_ISSOCK(st.st_mode) or stat.S_ISFIFO(st.st_mode) or stat.S_ISCHR(st.st_mode) \
                or stat.S_ISBLK(st.st_mode):
            return False
        if self.min_age_days and ctx.now - max(st.st_mtime, st.st_atime) < self.min_age_days * DAY:
            return False
        return True

    def dir_wanted(self, ctx, path, st):
        return self.wanted(ctx, path, st) if (self.min_age_days or self.owner_only) else True

    def usable_roots(self, ctx):
        """(fence or None, roots, why): roots that exist and pass the guard."""
        roots = [r for r in self.roots(ctx) if os.path.isdir(r) and not os.path.islink(r)]
        if not roots:
            return None, [], ""
        good, why = [], ""
        for r in roots:
            try:
                ctx.fence([r], system=self.system)
                good.append(r)
            except guard.Refused as e:
                why = str(e)
        if not good:
            return None, [], why
        return ctx.fence(good, system=self.system), good, why

    def files(self, ctx, fence, roots):
        for r in roots:
            dev = fence.dev[r]
            for top, _dirs, names in guard.walk(r, dev):
                for n in names:
                    p = os.path.join(top, n)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    if stat.S_ISLNK(st.st_mode) and not fence.link_stays(p):
                        continue
                    if self.wanted(ctx, p, st):
                        yield p, st

    def scan(self, ctx):
        fence, roots, why = self.usable_roots(ctx)
        if not fence:
            return Scan(available=not why, reason=why, view=(self.roots(ctx) or [None])[0])
        size = n = 0
        items = []
        for p, st in self.files(ctx, fence, roots):
            size += guard.allocated(st)
            n += 1
            if len(items) < SAMPLE:
                items.append(p)
        return Scan(size=size, files=n, items=items, view=roots[0], reason=why)

    def clean(self, ctx, options=None, report=None):
        fence, roots, why = self.usable_roots(ctx)
        if not fence:
            return Cleaned(detail=why or "nothing to clean")
        out = Cleaned()
        old_dirs = set()                 # folders that qualified BEFORE their files went (mtime changes)
        if not self.keep_dirs:
            for r in roots:
                for d in guard.all_dirs(r, fence.dev[r]):
                    try:
                        if d != r and os.path.relpath(d, r) not in self.kept_subdirs \
                                and self.dir_wanted(ctx, d, os.lstat(d)):
                            old_dirs.add(d)
                    except OSError:
                        pass
        for p, _st in list(self.files(ctx, fence, roots)):
            try:
                freed = fence.remove_file(p, keep=lambda st, p=p: not self.wanted(ctx, p, st))
                if freed or not os.path.lexists(p):
                    out.freed += freed
                    out.files += 1
            except (guard.Refused, OSError) as e:
                out.problems.append("%s: %s" % (p, getattr(e, "strerror", None) or e))
            if report:
                report(out.freed)
        for d in sorted(old_dirs, key=len, reverse=True):
            try:
                fence.remove_empty_dir(d)
            except (guard.Refused, OSError):
                pass
        return out


def pid_alive(ctx, pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    return pid > 0 and os.path.isdir(os.path.join(ctx.proc, str(pid)))
