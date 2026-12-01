"""The one guard every category deletes through (standard library only: the root helper loads it too).

A Fence holds the roots of ONE category. Nothing outside them can be removed through it:

    f = Fence(["/home/jdoe/.cache/thumbnails"], home="/home/jdoe")
    f.remove_file("/home/jdoe/.cache/thumbnails/large/abc.png")    # bytes freed
    f.remove_empty_dir("/home/jdoe/.cache/thumbnails/large")       # True when it was empty

Rules (each one refuses with `Refused`, nothing is touched):
- a root must be an absolute, normalised, existing real folder: no link anywhere in its path, never
  "/", never the home folder itself, never a top-level system folder; a root under the home folder
  must lie in a hidden folder (`~/.cache/...`, `~/.local/...`), so every visible folder of the home
  (Desktop, Documents, project folders ...) is out of reach whatever the environment says;
- a root may not be, hold or lie inside a protected path (`protect=`), nor hold a git repository;
- a path must be absolute, normalised (no `..`, no `//`), strictly inside one root;
- removal walks down from the root with O_NOFOLLOW at every step (a folder swapped for a link
  mid-way stops the walk), never crosses into another file system, and never follows a link;
- a link is removed only when its target stays inside the same root (a link leading out is refused);
- folders are only removed when empty, and never the root itself.
"""

import errno
import os
import stat

SYSTEM_TOPS = {"/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64", "/media", "/mnt",
               "/opt", "/proc", "/root", "/run", "/sbin", "/srv", "/sys", "/usr", "/var", "/snap"}
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


class Refused(Exception):
    """A path or root the guard will not touch."""


def normal(path):
    """True for an absolute path written the one way (no '.', '..', '//', trailing '/')."""
    return isinstance(path, str) and path.startswith("/") and "\0" not in path and \
        os.path.normpath(path) == path and not path.startswith("//")


def inside(path, folder):
    """`path` is `folder` or below it (both normalised)."""
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def has_link(path):
    """True when some component of an existing absolute path is a symbolic link."""
    cur = "/"
    for part in [p for p in path.split("/") if p]:
        cur = os.path.join(cur, part)
        try:
            if stat.S_ISLNK(os.lstat(cur).st_mode):
                return True
        except OSError:
            return False
    return False


class Fence:
    def __init__(self, roots, home=None, protect=(), system_root="/"):
        """`roots`: the category's folders. `home`: the user's home (None for root's categories).
        `protect`: extra folders that must never be reached. `system_root`: "/" for real, a test's
        stand-in tree otherwise (system tops are then taken under it)."""
        self.home = os.path.normpath(home) if home else None
        self.system_root = os.path.normpath(system_root)
        self.protect = [os.path.normpath(p) for p in protect if p]
        self.roots = []
        self.dev = {}
        for r in roots:
            self._add_root(r)

    # ------------------------------------------------------------------ roots
    def _tops(self):
        if self.system_root == "/":
            return SYSTEM_TOPS
        return {self.system_root} | {self.system_root + t for t in SYSTEM_TOPS if t != "/"}

    def root_problem(self, r):
        """Why `r` cannot be a root, or None."""
        if not normal(r):
            return "not an absolute, normalised path: %r" % (r,)
        if r in self._tops():
            return "a system folder itself: %s" % r
        if self.home and (r == self.home or inside(self.home, r)):
            return "the home folder or a folder above it: %s" % r
        if self.home and inside(r, self.home):
            first = r[len(self.home):].lstrip("/").split("/")[0]
            if not first.startswith("."):
                return "a visible folder of the home (%s): never cleaned" % first
        for p in self.protect:
            if inside(r, p) or inside(p, r):
                return "protected: %s" % p
        if has_link(r):
            return "its path goes through a link: %s" % r
        try:
            st = os.lstat(r)
        except OSError as e:
            return "cannot be read: %s" % e.strerror
        if not stat.S_ISDIR(st.st_mode):
            return "not a folder: %s" % r
        if os.path.lexists(os.path.join(r, ".git")):
            return "holds a git repository: %s" % r
        return None

    def _add_root(self, r):
        why = self.root_problem(r)
        if why:
            raise Refused(why)
        self.roots.append(r)
        self.dev[r] = os.lstat(r).st_dev

    def root_of(self, path):
        """The root that holds `path` (strictly inside it), else Refused."""
        if not normal(path):
            raise Refused("not an absolute, normalised path: %r" % (path,))
        for p in self.protect:
            if inside(path, p):
                raise Refused("protected: %s" % p)
        for r in self.roots:
            if path != r and inside(path, r):
                return r
        raise Refused("outside this category's folders: %s" % path)

    def link_stays(self, path):
        """True when the link at `path` points somewhere inside its own root (never followed)."""
        try:
            root = self.root_of(path)
            full = os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
        except (Refused, OSError):
            return False
        return inside(full, root) and full != root

    def allows(self, path):
        try:
            self.root_of(path)
            return True
        except Refused:
            return False

    # ------------------------------------------------------------------ the walk down
    def _open_parent(self, path):
        """(fd of the parent folder, last name, root). Every step O_NOFOLLOW, same file system."""
        root = self.root_of(path)
        parts = path[len(root):].strip("/").split("/")
        fd = os.open(root, DIR_FLAGS)
        try:
            if os.fstat(fd).st_dev != self.dev[root]:
                raise Refused("the root changed under the guard: %s" % root)
            for part in parts[:-1]:
                try:
                    nfd = os.open(part, DIR_FLAGS, dir_fd=fd)
                except OSError as e:
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise Refused("a link or file on the way: %s" % path)
                    raise
                os.close(fd)
                fd = nfd
                if os.fstat(fd).st_dev != self.dev[root]:
                    raise Refused("another file system on the way: %s" % path)
        except BaseException:
            os.close(fd)
            raise
        return fd, parts[-1], root

    def _link_ok(self, fd, name, path, root):
        target = os.readlink(name, dir_fd=fd)
        full = os.path.normpath(os.path.join(os.path.dirname(path), target))
        return inside(full, root) and full != root

    def remove_file(self, path, keep=None):
        """Remove one file (or a link that stays inside the root). `keep(st)` -> True: leave it.
        Returns the bytes freed (allocated size), 0 when it was gone or kept."""
        fd, name, root = self._open_parent(path)
        try:
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return 0
            if stat.S_ISDIR(st.st_mode):
                raise Refused("a folder, not a file: %s" % path)
            if st.st_dev != self.dev[root]:
                raise Refused("another file system: %s" % path)
            if stat.S_ISLNK(st.st_mode) and not self._link_ok(fd, name, path, root):
                raise Refused("a link leading out of the category's folder: %s" % path)
            if keep and keep(st):
                return 0
            os.unlink(name, dir_fd=fd)
            return allocated(st)
        finally:
            os.close(fd)

    def remove_empty_dir(self, path, keep=None):
        """Remove a folder only when it is empty (never a root). True when removed."""
        fd, name, root = self._open_parent(path)
        try:
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return False
            if not stat.S_ISDIR(st.st_mode):
                raise Refused("not a folder: %s" % path)
            if keep and keep(st):
                return False
            try:
                os.rmdir(name, dir_fd=fd)
                return True
            except OSError as e:
                if e.errno in (errno.ENOTEMPTY, errno.EEXIST, errno.EBUSY):
                    return False
                raise
        finally:
            os.close(fd)

    def remove_tree(self, path, report=None):
        """Remove a file, or a folder with everything in it, through the guard (bottom-up, each
        entry on its own walk from the root). Returns (bytes freed, files removed, problems)."""
        freed = count = 0
        problems = []
        self.root_of(path)

        def one(fn, p):
            nonlocal freed, count
            try:
                r = fn(p)
                if fn == self.remove_file:
                    freed += r
                    count += 1 if r or not os.path.lexists(p) else 0
            except (Refused, OSError) as e:
                problems.append("%s: %s" % (p, getattr(e, "strerror", None) or e))
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return 0, 0, []
        if not stat.S_ISDIR(st.st_mode):
            one(self.remove_file, path)
            return freed, count, problems
        for top, dirs, files in walk(path, self.dev[self.root_of(path)]):
            for f in files:
                one(self.remove_file, os.path.join(top, f))
            if report:
                report(freed)
        for top in sorted(all_dirs(path, self.dev[self.root_of(path)]), key=len, reverse=True):
            one(self.remove_empty_dir, top)
        return freed, count, problems


def allocated(st):
    """Bytes a file takes on disk (what removing it gives back)."""
    blocks = getattr(st, "st_blocks", None)
    return blocks * 512 if blocks is not None else st.st_size


def walk(top, dev=None):
    """os.walk bottom-up that never follows links and never leaves the file system `dev`.
    Yields (folder, sub folders, files incl. links and special files)."""
    stack = [top]
    out = []
    while stack:
        d = stack.pop()
        dirs, files = [], []
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if dev is not None and e.stat(follow_symlinks=False).st_dev != dev:
                                continue
                            dirs.append(e.name)
                            stack.append(e.path)
                        else:
                            files.append(e.name)
                    except OSError:
                        continue
        except OSError:
            continue
        out.append((d, dirs, files))
    return reversed(out)


def all_dirs(top, dev=None):
    return [d for d, _s, _f in walk(top, dev) if d != top] + [top]
