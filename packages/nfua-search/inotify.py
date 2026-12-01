"""Minimal inotify binding (ctypes, no extra packages)."""
import ctypes
import ctypes.util
import errno
import os
import struct

IN_ACCESS, IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE = 0x1, 0x2, 0x4, 0x8
IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x40, 0x80, 0x100, 0x200
IN_DELETE_SELF, IN_MOVE_SELF = 0x400, 0x800
IN_UNMOUNT, IN_Q_OVERFLOW, IN_IGNORED = 0x2000, 0x4000, 0x8000
IN_ONLYDIR, IN_DONT_FOLLOW, IN_EXCL_UNLINK = 0x1000000, 0x2000000, 0x4000000
IN_ISDIR = 0x40000000
IN_NONBLOCK, IN_CLOEXEC = 0o4000, 0o2000000

# what a watched folder reports: entries appearing, going, being renamed, and files finished writing
WATCH_MASK = (IN_CREATE | IN_DELETE | IN_MOVED_FROM | IN_MOVED_TO | IN_CLOSE_WRITE | IN_DELETE_SELF |
              IN_MOVE_SELF | IN_ONLYDIR | IN_DONT_FOLLOW | IN_EXCL_UNLINK)

_libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
_libc.inotify_init1.argtypes = [ctypes.c_int]
_libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
_libc.inotify_rm_watch.argtypes = [ctypes.c_int, ctypes.c_int]
_HDR = struct.Struct("iIII")


def kernel_limit():
    try:
        with open("/proc/sys/fs/inotify/max_user_watches") as f:
            return int(f.read())
    except (OSError, ValueError):
        return 8192


class Inotify:
    def __init__(self):
        self.fd = _libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if self.fd < 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))

    def fileno(self):
        return self.fd

    def add(self, path, mask=WATCH_MASK):
        """Watch descriptor for `path`.  Raises OSError (ENOSPC = out of watches, ENOENT, EACCES...)."""
        wd = _libc.inotify_add_watch(self.fd, os.fsencode(path), mask)
        if wd < 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e), path)
        return wd

    def remove(self, wd):
        _libc.inotify_rm_watch(self.fd, wd)

    def read(self):
        """All queued events as (wd, mask, cookie, name).  [] when none are waiting."""
        out = []
        while True:
            try:
                buf = os.read(self.fd, 1 << 18)
            except BlockingIOError:
                break
            except OSError as e:
                if e.errno == errno.EINTR:
                    continue
                raise
            if not buf:
                break
            pos, n = 0, len(buf)
            while pos + 16 <= n:
                wd, mask, cookie, ln = _HDR.unpack_from(buf, pos)
                pos += 16
                name = buf[pos:pos + ln].split(b"\0", 1)[0] if ln else b""
                pos += ln
                out.append((wd, mask, cookie, os.fsdecode(name)))
            if n < (1 << 18) - 4096:
                break
        return out

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
