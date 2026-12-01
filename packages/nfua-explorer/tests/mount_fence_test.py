"""AUD-17 unit tests: device-fenced safe_rmtree, Shift+Delete, Recycle Bin delete/empty,
same-fs / file bind mounts via mountinfo, TOCTOU symlink defense, and folder merge move.
Runs offscreen in a throwaway sandbox inside ~/.cache; mocks st_dev / ismount / mountinfo cleanly.
    python3 tests/mount_fence_test.py
"""
import errno
import os
import pwd
import shutil
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(
    0,
    os.environ.get("NFUA_COMMON") or os.path.join(REAL_HOME, "Claude", "nfua-common"),
)
from nfua_common.testing import offscreen  # noqa: E402

offscreen.setup(app="nfua-explorer")

import core    # noqa: E402
import extras  # noqa: E402

SB = tempfile.mkdtemp(prefix="nfx-mnt-", dir=os.path.expanduser("~/.cache"))
FAILS = []


def check(cond, msg, detail=None):
    print(("PASS " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail!r}"))
    if not cond:
        FAILS.append(msg)


def fresh(name):
    d = os.path.join(SB, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def encode_mount_field(p):
    return p.replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011").replace("\n", "\\012")


class _FakeStat:
    def __init__(self, st, dev):
        self._st = st
        self.st_dev = dev

    def __getattr__(self, name):
        return getattr(self._st, name)


class _MountMock:
    """Context manager mocking st_dev (lstat/stat/fstat), os.path.ismount, mountinfo, and scandir."""

    def __init__(self, dev_map=None, mount_paths=None, mountinfo_paths=None, forbid_scandir=None):
        self.dev_map = {os.path.normpath(k): v for k, v in (dev_map or {}).items()}
        self.mount_paths = {os.path.normpath(p) for p in (mount_paths or ())}
        self.mountinfo_paths = list(mountinfo_paths or ())
        self.forbid_scandir = {os.path.normpath(p) for p in (forbid_scandir or ())}
        self.scandir_hits = []
        self._fd_paths = {}
        self._mi_file = None

    def _resolve(self, path, dir_fd=None):
        p = os.fspath(path)
        if dir_fd is not None and not os.path.isabs(p):
            base = self._fd_paths.get(dir_fd)
            if base is not None:
                return os.path.normpath(os.path.join(base, p))
        return os.path.normpath(p)

    def __enter__(self):
        self._real_lstat = os.lstat
        self._real_stat = os.stat
        self._real_fstat = os.fstat
        self._real_open = os.open
        self._real_close = os.close
        self._real_ismount = os.path.ismount
        self._real_scandir = os.scandir
        self._real_mountinfo = core.MOUNTINFO

        if self.mountinfo_paths:
            fd, mi = tempfile.mkstemp(prefix="mountinfo-", dir=SB)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("33 2 259:2 / / rw - ext4 /dev/root rw\n")
                for idx, mp in enumerate(self.mountinfo_paths, 200):
                    f.write(f"{idx} 33 259:2 / {encode_mount_field(os.path.normpath(mp))} rw - ext4 /dev/bind rw\n")
            self._mi_file = mi
            core.MOUNTINFO = mi

        def fake_open(path, flags, *a, dir_fd=None, **kw):
            fd = self._real_open(path, flags, *a, dir_fd=dir_fd, **kw)
            self._fd_paths[fd] = self._resolve(path, dir_fd)
            return fd

        def fake_close(fd):
            self._fd_paths.pop(fd, None)
            return self._real_close(fd)

        def fake_lstat(path, *a, **kw):
            st = self._real_lstat(path, *a, **kw)
            np = self._resolve(path, kw.get("dir_fd"))
            if np in self.dev_map:
                return _FakeStat(st, self.dev_map[np])
            return st

        def fake_stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
            st = self._real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
            np = self._resolve(path, dir_fd)
            if np in self.dev_map:
                return _FakeStat(st, self.dev_map[np])
            return st

        def fake_fstat(fd):
            st = self._real_fstat(fd)
            np = self._fd_paths.get(fd)
            if np in self.dev_map:
                return _FakeStat(st, self.dev_map[np])
            return st

        def fake_ismount(path):
            np = os.path.normpath(os.fspath(path))
            if np in self.mount_paths:
                return True
            return self._real_ismount(path)

        def fake_scandir(path="."):
            if isinstance(path, int):
                np = self._fd_paths.get(path, f"<fd:{path}>")
            else:
                np = os.path.normpath(os.fspath(path))
            if np in self.forbid_scandir:
                self.scandir_hits.append(np)
                raise AssertionError(f"scandir descended into forbidden submount: {np}")
            return self._real_scandir(path)

        os.open = fake_open
        os.close = fake_close
        os.lstat = fake_lstat
        os.stat = fake_stat
        os.fstat = fake_fstat
        os.path.ismount = fake_ismount
        os.scandir = fake_scandir
        return self

    def __exit__(self, *exc):
        os.open = self._real_open
        os.close = self._real_close
        os.lstat = self._real_lstat
        os.stat = self._real_stat
        os.fstat = self._real_fstat
        os.path.ismount = self._real_ismount
        os.scandir = self._real_scandir
        core.MOUNTINFO = self._real_mountinfo
        if self._mi_file and os.path.exists(self._mi_file):
            os.unlink(self._mi_file)


def make_unlock_writable(job):
    """Simulate _writable unlocking read-only/0o000/0o100/0o300 dirs on local ext4."""
    orig_writable = job._writable

    def fake_writable(folder):
        try:
            st = os.stat(folder)
            if stat.S_ISDIR(st.st_mode) and (st.st_mode & 0o700) != 0o700:
                os.chmod(folder, stat.S_IMODE(st.st_mode) | 0o700)
        except OSError:
            pass
        orig_writable(folder)

    job._writable = fake_writable


try:
    # 1. safe_rmtree: root itself is a mountpoint -> refused immediately
    t = fresh("t_root_mnt")
    mnt = os.path.join(t, "mnt")
    write(os.path.join(mnt, "keep.txt"), b"SAFE")
    with _MountMock(mount_paths=[mnt], forbid_scandir=[mnt]) as mm:
        raised = None
        try:
            core.safe_rmtree(mnt)
        except core.MountBoundaryError as e:
            raised = e
    check(
        raised is not None and "Skipped mounted filesystem" in str(raised)
        and read(os.path.join(mnt, "keep.txt")) == b"SAFE" and not mm.scandir_hits,
        "safe_rmtree refuses top-level mountpoint without entering or deleting it",
        (raised, mm.scandir_hits),
    )

    # 2. safe_rmtree: symlink to mountpoint -> unlinks symlink only, target untouched
    t = fresh("t_symlink_root")
    target = os.path.join(t, "real_mnt")
    write(os.path.join(target, "keep.txt"), b"TARGET")
    link = os.path.join(t, "link_mnt")
    os.symlink(target, link)
    with _MountMock(mount_paths=[target], forbid_scandir=[target]):
        core.safe_rmtree(link + "/")  # trailing slash must still detect symlink
    check(
        not os.path.lexists(link) and read(os.path.join(target, "keep.txt")) == b"TARGET",
        "safe_rmtree unlinks symlink to mountpoint (even with trailing slash) and keeps target",
    )

    # 3. safe_rmtree: submount detected via st_dev mismatch -> never entered, siblings deleted, parent kept
    t = fresh("t_st_dev")
    tree = os.path.join(t, "tree")
    sub1 = os.path.join(tree, "sib_dir")
    sub2 = os.path.join(tree, "parent_of_mnt")
    sub_mnt = os.path.join(sub2, "usb_mnt")
    link_to_mnt = os.path.join(tree, "dir_symlink")
    outside = os.path.join(t, "outside_mnt")
    write(os.path.join(tree, "top.txt"), b"1")
    write(os.path.join(sub1, "nested.txt"), b"2")
    write(os.path.join(sub2, "sib_file.txt"), b"3")
    write(os.path.join(sub_mnt, "secret.txt"), b"SECRET")
    write(os.path.join(outside, "ext.txt"), b"OUTSIDE")
    os.symlink(outside, link_to_mnt)
    real_dev = os.lstat(tree).st_dev
    other_dev = real_dev + 999

    with _MountMock(dev_map={sub_mnt: other_dev}, forbid_scandir=[sub_mnt, outside]) as mm:
        raised = None
        try:
            core.safe_rmtree(tree)
        except core.MountBoundaryError as e:
            raised = e
    check(
        raised is not None
        and "Skipped mounted filesystem" in str(raised)
        and sub_mnt in str(raised)
        and not os.path.lexists(os.path.join(tree, "top.txt"))
        and not os.path.lexists(sub1)
        and not os.path.lexists(os.path.join(sub2, "sib_file.txt"))
        and not os.path.lexists(link_to_mnt)
        and os.path.isdir(sub2)
        and read(os.path.join(sub_mnt, "secret.txt")) == b"SECRET"
        and read(os.path.join(outside, "ext.txt")) == b"OUTSIDE"
        and not mm.scandir_hits,
        "safe_rmtree stops at st_dev boundary, deletes siblings/symlinks, keeps submount and ancestors",
        (raised, mm.scandir_hits),
    )

    # 4. safe_rmtree: submount detected via ismount even with same st_dev
    t = fresh("t_ismount")
    tree = os.path.join(t, "tree")
    sub_mnt = os.path.join(tree, "bind_mnt")
    write(os.path.join(tree, "a.txt"), b"A")
    write(os.path.join(sub_mnt, "keep.txt"), b"BIND")
    with _MountMock(mount_paths=[sub_mnt], forbid_scandir=[sub_mnt]) as mm:
        raised = None
        try:
            core.safe_rmtree(tree)
        except core.MountBoundaryError as e:
            raised = e
    check(
        raised is not None
        and not os.path.lexists(os.path.join(tree, "a.txt"))
        and read(os.path.join(sub_mnt, "keep.txt")) == b"BIND"
        and not mm.scandir_hits,
        "safe_rmtree stops at ismount boundary without entering submount",
    )

    # 5. Shift+Delete (FileJob mode="delete"): submount skipped and error recorded, read-only retry works
    t = fresh("t_shift_del")
    tree = os.path.join(t, "folder")
    ro_dir = os.path.join(tree, "ro")
    sub_mnt = os.path.join(tree, "mnt")
    write(os.path.join(ro_dir, "f.txt"), b"RO")
    write(os.path.join(sub_mnt, "keep.txt"), b"KEEP")
    os.chmod(ro_dir, 0o500)
    real_dev = os.lstat(tree).st_dev
    j = core.FileJob("delete", [tree])
    make_unlock_writable(j)
    try:
        with _MountMock(dev_map={sub_mnt: real_dev + 5}, forbid_scandir=[sub_mnt]):
            j.run()
    finally:
        if os.path.isdir(ro_dir):
            os.chmod(ro_dir, 0o700)
    check(
        len(j.errors) == 1
        and "Skipped mounted filesystem" in j.errors[0]
        and not os.path.lexists(ro_dir)
        and read(os.path.join(sub_mnt, "keep.txt")) == b"KEEP",
        "Shift+Delete deletes read-only sibling dir, skips submount, records error",
        j.errors,
    )

    # 6. Recycle Bin delete (extras.delete_from_trash): submount kept, .trashinfo kept, error returned
    t = fresh("t_trash_del")
    info1 = os.path.join(t, "a.trashinfo")
    path1 = os.path.join(t, "a")
    write(info1, b"[Trash Info]\nPath=/tmp/a\n")
    write(os.path.join(path1, "sib.txt"), b"SIB")
    trash_mnt = os.path.join(path1, "mnt")
    write(os.path.join(trash_mnt, "precious.txt"), b"PRECIOUS")

    info2 = os.path.join(t, "b.trashinfo")
    path2 = os.path.join(t, "b")
    write(info2, b"[Trash Info]\nPath=/tmp/b\n")
    write(os.path.join(path2, "gone.txt"), b"GONE")

    e1 = extras.TrashEntry("a", path1, True, 0, 0, False)
    e1.orig, e1.deleted, e1.info = "/tmp/a", 0, info1
    e2 = extras.TrashEntry("b", path2, True, 0, 0, False)
    e2.orig, e2.deleted, e2.info = "/tmp/b", 0, info2
    real_dev = os.lstat(path1).st_dev
    with _MountMock(dev_map={trash_mnt: real_dev + 7}, forbid_scandir=[trash_mnt]):
        errs = extras.delete_from_trash([e1, e2])
    check(
        len(errs) == 1
        and "Skipped mounted filesystem" in errs[0]
        and not os.path.lexists(os.path.join(path1, "sib.txt"))
        and os.path.exists(info1)
        and read(os.path.join(trash_mnt, "precious.txt")) == b"PRECIOUS"
        and not os.path.lexists(path2)
        and not os.path.lexists(info2),
        "Recycle Bin delete removes normal entry + siblings, skips submount and keeps its .trashinfo",
        errs,
    )

    # 7. Cross-device move (EXDEV): submount inside moved tree skipped, source inside submount untouched
    real_rename, real_replace = os.rename, os.replace

    def xdev(a, b):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    for flush_mode in (True, False):
        t = fresh(f"t_xdev_move_{flush_mode}")
        src = os.path.join(t, "src", "pack")
        dst_dir = os.path.join(t, "dst")
        os.makedirs(dst_dir)
        write(os.path.join(src, "sib.txt"), b"MOVE_ME")
        write(os.path.join(src, "sub", "deep.txt"), b"DEEP")
        sub_mnt = os.path.join(src, "nested", "usb")
        write(os.path.join(src, "nested", "also_move.txt"), b"ALSO")
        write(os.path.join(sub_mnt, "stay.txt"), b"STAY_ON_MOUNT")
        real_dev = os.lstat(src).st_dev
        os.rename = os.replace = xdev
        try:
            j = core.FileJob("move", [src], dst_dir)
            j.flush_moves = flush_mode
            with _MountMock(dev_map={sub_mnt: real_dev + 11}, forbid_scandir=[sub_mnt]) as mm:
                j.run()
        finally:
            os.rename, os.replace = real_rename, real_replace
        dst_pack = os.path.join(dst_dir, "pack")
        check(
            len(j.errors) == 1
            and "Skipped mounted filesystem" in j.errors[0]
            and read(os.path.join(dst_pack, "sib.txt")) == b"MOVE_ME"
            and read(os.path.join(dst_pack, "sub", "deep.txt")) == b"DEEP"
            and read(os.path.join(dst_pack, "nested", "also_move.txt")) == b"ALSO"
            and not os.path.lexists(os.path.join(src, "sib.txt"))
            and not os.path.lexists(os.path.join(src, "sub"))
            and not os.path.lexists(os.path.join(src, "nested", "also_move.txt"))
            and not os.path.lexists(os.path.join(dst_pack, "nested", "usb"))
            and os.path.isdir(os.path.join(src, "nested"))
            and read(os.path.join(sub_mnt, "stay.txt")) == b"STAY_ON_MOUNT"
            and not mm.scandir_hits,
            f"EXDEV move (flush={flush_mode}) moves siblings, skips submount, keeps submount + ancestors intact",
            (j.errors, mm.scandir_hits),
        )

    # 8. Cross-device move of a top-level mountpoint itself -> refused cleanly
    t = fresh("t_xdev_top_mnt")
    mnt = os.path.join(t, "usb_top")
    dst_dir = os.path.join(t, "dst")
    os.makedirs(dst_dir)
    write(os.path.join(mnt, "keep.txt"), b"TOP")
    os.rename = os.replace = xdev
    try:
        j = core.FileJob("move", [mnt], dst_dir)
        with _MountMock(mount_paths=[mnt], forbid_scandir=[mnt]) as mm:
            j.run()
    finally:
        os.rename, os.replace = real_rename, real_replace
    check(
        len(j.errors) == 1
        and "Skipped mounted filesystem" in j.errors[0]
        and not os.path.lexists(os.path.join(dst_dir, "usb_top"))
        and read(os.path.join(mnt, "keep.txt")) == b"TOP"
        and not mm.scandir_hits,
        "EXDEV move refuses top-level mountpoint without creating dst or deleting source",
        j.errors,
    )

    # 9. Same-fs directory bind mount detected via mocked /proc/self/mountinfo (with octal escapes)
    t = fresh("t_samefs_bind")
    tree = os.path.join(t, "tree")
    bind_dir = os.path.join(tree, "sub", "bind dir\\with\tchars")
    write(os.path.join(tree, "sib.txt"), b"DEL")
    write(os.path.join(bind_dir, "secret.txt"), b"BIND_KEEP")
    with _MountMock(mountinfo_paths=[bind_dir], forbid_scandir=[bind_dir]) as mm:
        pts = core._mount_points()
        raised = None
        try:
            core.safe_rmtree(tree)
        except core.MountBoundaryError as e:
            raised = e
    check(
        os.path.normpath(bind_dir) in pts
        and raised is not None
        and "Skipped mounted filesystem" in str(raised)
        and not os.path.lexists(os.path.join(tree, "sib.txt"))
        and read(os.path.join(bind_dir, "secret.txt")) == b"BIND_KEEP"
        and not mm.scandir_hits,
        "safe_rmtree detects same-fs bind mount via /proc/self/mountinfo (octal escapes decoded)",
        (raised, mm.scandir_hits),
    )

    # Same-fs bind mount skipped during EXDEV move as well
    t = fresh("t_samefs_bind_move")
    src = os.path.join(t, "src", "pack")
    dst_dir = os.path.join(t, "dst")
    os.makedirs(dst_dir)
    bind_dir = os.path.join(src, "bind sub")
    write(os.path.join(src, "ok.txt"), b"OK")
    write(os.path.join(bind_dir, "keep.txt"), b"KEEP_BIND")
    os.rename = os.replace = xdev
    try:
        j = core.FileJob("move", [src], dst_dir)
        with _MountMock(mountinfo_paths=[bind_dir], forbid_scandir=[bind_dir]) as mm:
            j.run()
    finally:
        os.rename, os.replace = real_rename, real_replace
    check(
        len(j.errors) == 1
        and "Skipped mounted filesystem" in j.errors[0]
        and read(os.path.join(dst_dir, "pack", "ok.txt")) == b"OK"
        and not os.path.lexists(os.path.join(src, "ok.txt"))
        and read(os.path.join(bind_dir, "keep.txt")) == b"KEEP_BIND"
        and not mm.scandir_hits,
        "EXDEV move detects same-fs bind mount via /proc/self/mountinfo and skips it",
        (j.errors, mm.scandir_hits),
    )

    # 10. Regular file bind mount detected via /proc/self/mountinfo -> refused in safe_rmtree & EXDEV move
    t = fresh("t_file_bind")
    tree = os.path.join(t, "tree")
    bind_file = os.path.join(tree, "nested", "etc_hosts.conf")
    sib_file = os.path.join(tree, "nested", "trash.txt")
    write(bind_file, b"HOST_CONFIG")
    write(sib_file, b"TRASH")
    with _MountMock(mountinfo_paths=[bind_file]):
        raised_tree = None
        try:
            core.safe_rmtree(tree)
        except core.MountBoundaryError as e:
            raised_tree = e
        raised_top = None
        try:
            core.safe_rmtree(bind_file)
        except core.MountBoundaryError as e:
            raised_top = e
    check(
        raised_tree is not None
        and raised_top is not None
        and not os.path.lexists(sib_file)
        and read(bind_file) == b"HOST_CONFIG"
        and os.path.isdir(os.path.dirname(bind_file)),
        "safe_rmtree protects regular file bind mount (both nested and top-level) and preserves parents",
        (raised_tree, raised_top),
    )

    t = fresh("t_file_bind_move")
    src = os.path.join(t, "src", "pack")
    dst_dir = os.path.join(t, "dst")
    os.makedirs(dst_dir)
    bind_file = os.path.join(src, "bind.conf")
    write(bind_file, b"HOST_FILE")
    write(os.path.join(src, "sib.txt"), b"MOVE")
    os.rename = os.replace = xdev
    try:
        j = core.FileJob("move", [src], dst_dir)
        with _MountMock(mountinfo_paths=[bind_file]):
            j.run()
    finally:
        os.rename, os.replace = real_rename, real_replace
    check(
        len(j.errors) == 1
        and "Skipped mounted filesystem" in j.errors[0]
        and read(os.path.join(dst_dir, "pack", "sib.txt")) == b"MOVE"
        and not os.path.lexists(os.path.join(dst_dir, "pack", "bind.conf"))
        and read(bind_file) == b"HOST_FILE",
        "EXDEV move protects regular file bind mount and keeps source + parent intact",
        j.errors,
    )

    # 11. TOCTOU symlink replacement (scandir saw dir -> swapped to symlink before _transfer / safe_rmtree)
    for mode in ("copy", "move"):
        t = fresh(f"t_toctou_{mode}")
        outside = os.path.join(t, "outside")
        write(os.path.join(outside, "secret.txt"), b"SECRET_TARGET")
        src = os.path.join(t, "src")
        dst = os.path.join(t, "dst")
        os.makedirs(dst)
        race_dir = os.path.join(src, "1_dir")
        write(os.path.join(race_dir, "orig.txt"), b"ORIG")

        j = core.FileJob(mode, [src], dst)
        swapped = [False]
        real_makedirs = os.makedirs

        def swap_after_scandir(name, mode=0o777, exist_ok=False):
            res = real_makedirs(name, mode=mode, exist_ok=exist_ok)
            if not swapped[0] and os.path.normpath(name) == os.path.normpath(os.path.join(dst, "src")):
                swapped[0] = True
                shutil.rmtree(race_dir)
                os.symlink(outside, race_dir)
            return res

        os.makedirs = swap_after_scandir
        if mode == "move":
            os.rename = os.replace = xdev
        try:
            with _MountMock(forbid_scandir=[outside]) as mm:
                j.run()
        finally:
            os.makedirs = real_makedirs
            if mode == "move":
                os.rename, os.replace = real_rename, real_replace

        copied_link = os.path.join(dst, "src", "1_dir")
        check(
            not j.errors
            and swapped[0]
            and os.path.islink(copied_link)
            and os.readlink(copied_link) == outside
            and read(os.path.join(outside, "secret.txt")) == b"SECRET_TARGET"
            and not mm.scandir_hits,
            f"TOCTOU symlink replacement during {mode}: handles as symlink, never scandirs target",
            (j.errors, mm.scandir_hits),
        )

    # Direct _transfer call with stale kind="dir" when src is a symlink -> treated strictly as symlink
    t = fresh("t_stale_kind_dir")
    outside = os.path.join(t, "outside")
    write(os.path.join(outside, "secret.txt"), b"NO_DESCEND")
    link = os.path.join(t, "link_dir")
    os.symlink(outside, link)
    dst_link = os.path.join(t, "dst_link")
    j = core.FileJob("copy", [link], t)
    with _MountMock(forbid_scandir=[outside]) as mm:
        res = j._transfer(link, dst_link, move=False, kind="dir")
    check(
        res is True
        and os.path.islink(dst_link)
        and os.readlink(dst_link) == outside
        and not mm.scandir_hits,
        "_transfer with stale kind='dir' on symlink still handles strictly as symlink",
        mm.scandir_hits,
    )

    # safe_rmtree TOCTOU: dir replaced by symlink to outside between stat and open(O_NOFOLLOW) -> unlinks symlink only
    t = fresh("t_toctou_rmtree")
    outside = os.path.join(t, "outside")
    write(os.path.join(outside, "secret.txt"), b"STAY")
    tree = os.path.join(t, "tree")
    race_dir = os.path.join(tree, "1_dir")
    write(os.path.join(race_dir, "inner.txt"), b"IN")
    did_swap = [False]

    with _MountMock(forbid_scandir=[outside]) as mm:
        hooked_stat = os.stat

        def swap_after_stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
            st = hooked_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
            if not did_swap[0] and os.fspath(path) == "1_dir":
                did_swap[0] = True
                shutil.rmtree(race_dir)
                os.symlink(outside, race_dir)
            return st

        os.stat = swap_after_stat
        try:
            core.safe_rmtree(tree)
        finally:
            os.stat = hooked_stat
    check(
        did_swap[0]
        and not os.path.lexists(tree)
        and read(os.path.join(outside, "secret.txt")) == b"STAY"
        and not mm.scandir_hits,
        "safe_rmtree handles TOCTOU dir->symlink swap without entering or deleting target",
        mm.scandir_hits,
    )

    # 12. 0o100 / 0o300 / 0o000 dirs unlocked cleanly by FileJob("delete") while submount preserved
    t = fresh("t_perm_dirs")
    tree = os.path.join(t, "tree")
    d100 = os.path.join(tree, "d100")
    d300 = os.path.join(tree, "d300")
    d000 = os.path.join(tree, "d000")
    d000_sub = os.path.join(d000, "deep")
    sub_mnt = os.path.join(tree, "mnt")
    write(os.path.join(d100, "f1.txt"), b"1")
    write(os.path.join(d300, "f3.txt"), b"3")
    write(os.path.join(d000_sub, "f0.txt"), b"0")
    write(os.path.join(sub_mnt, "keep.txt"), b"KEEP_MNT")
    os.chmod(d100, 0o100)
    os.chmod(d300, 0o300)
    os.chmod(d000_sub, 0o000)
    os.chmod(d000, 0o000)
    real_dev = os.lstat(tree).st_dev
    j = core.FileJob("delete", [tree])
    make_unlock_writable(j)
    try:
        with _MountMock(dev_map={sub_mnt: real_dev + 19}, forbid_scandir=[sub_mnt]):
            j.run()
    finally:
        for p in (d000, d000_sub, d100, d300):
            if os.path.lexists(p):
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
    check(
        len(j.errors) == 1
        and "Skipped mounted filesystem" in j.errors[0]
        and not os.path.lexists(d100)
        and not os.path.lexists(d300)
        and not os.path.lexists(d000)
        and read(os.path.join(sub_mnt, "keep.txt")) == b"KEEP_MNT",
        "Shift+Delete unlocks and deletes 0o100, 0o300, and nested 0o000 dirs while skipping submount",
        j.errors,
    )

    # 13. extras.empty_trash keeps .trashinfo for entries that failed due to submount, deletes succeeded ones
    t = fresh("t_empty_trash")
    tdir = os.path.join(t, "Trash")
    files_dir = os.path.join(tdir, "files")
    info_dir = os.path.join(tdir, "info")
    os.makedirs(files_dir)
    os.makedirs(info_dir)
    write(os.path.join(tdir, "directorysizes"), b"123 a\n")

    fail_item = os.path.join(files_dir, "a")
    fail_mnt = os.path.join(fail_item, "mnt")
    fail_info = os.path.join(info_dir, "a.trashinfo")
    write(os.path.join(fail_item, "sib.txt"), b"SIB")
    write(os.path.join(fail_mnt, "precious.txt"), b"PRECIOUS")
    write(fail_info, b"[Trash Info]\nPath=/tmp/a\n")

    ok_dir = os.path.join(files_dir, "b")
    ok_dir_info = os.path.join(info_dir, "b.trashinfo")
    write(os.path.join(ok_dir, "gone.txt"), b"GONE")
    write(ok_dir_info, b"[Trash Info]\nPath=/tmp/b\n")

    ok_file = os.path.join(files_dir, "c.txt")
    ok_file_info = os.path.join(info_dir, "c.txt.trashinfo")
    write(ok_file, b"C")
    write(ok_file_info, b"[Trash Info]\nPath=/tmp/c.txt\n")

    orig_trash_dirs = extras.trash_dirs
    extras.trash_dirs = lambda network=True: [tdir]
    real_dev = os.lstat(fail_item).st_dev
    try:
        with _MountMock(dev_map={fail_mnt: real_dev + 23}, forbid_scandir=[fail_mnt]):
            errs = extras.empty_trash()
    finally:
        extras.trash_dirs = orig_trash_dirs
    check(
        len(errs) == 1
        and "Skipped mounted filesystem" in errs[0]
        and os.path.exists(fail_info)
        and not os.path.lexists(os.path.join(fail_item, "sib.txt"))
        and read(os.path.join(fail_mnt, "precious.txt")) == b"PRECIOUS"
        and not os.path.lexists(ok_dir)
        and not os.path.lexists(ok_dir_info)
        and not os.path.lexists(ok_file)
        and not os.path.lexists(ok_file_info),
        "empty_trash keeps .trashinfo for failed submount entry and removes succeeded entries + their .trashinfo",
        errs,
    )

    # 14. Regression (#3): same-device folder merge move deletes emptied source dir cleanly
    for flush_mode in (True, False):
        t = fresh(f"t_same_dev_merge_move_{flush_mode}")
        src_pack = os.path.join(t, "src", "pack")
        dst_dir = os.path.join(t, "dst")
        dst_pack = os.path.join(dst_dir, "pack")
        write(os.path.join(src_pack, "f1.txt"), b"F1")
        write(os.path.join(src_pack, "sub", "f2.txt"), b"F2")
        write(os.path.join(dst_pack, "existing.txt"), b"EXIST")

        j = core.FileJob("move", [src_pack], dst_dir)
        j.flush_moves = flush_mode
        j.run()
        check(
            not j.errors
            and not os.path.lexists(src_pack)
            and read(os.path.join(dst_pack, "existing.txt")) == b"EXIST"
            and read(os.path.join(dst_pack, "f1.txt")) == b"F1"
            and read(os.path.join(dst_pack, "sub", "f2.txt")) == b"F2",
            f"Same-device folder merge move (flush={flush_mode}) deletes emptied src dir cleanly",
            j.errors,
        )
finally:
    shutil.rmtree(SB, ignore_errors=True)

print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
