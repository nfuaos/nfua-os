"""Package files (.deb): what is inside (for the window) and the root helper's verified copy.

Standard library only (the root helper loads a root-owned copy). The helper never installs the user's
file in place, and root never opens the user's path itself: a short-lived child process with the
caller's own uid, gid and groups (dropped between fork and exec, so the helper's other threads keep
root) walks the path from / one part at a time without following any link and opens the file; the
kernel checks every permission as for the caller (search rights on every folder, ACLs, groups). The
child hands the open file back over a socket; the helper checks it is a regular file, copies it into
its own root-only folder while hashing, and installs that copy only when the hash equals the one the
user was shown."""

import hashlib
import os
import pwd
import socket
import stat
import subprocess
import sys

from nfua_install import names

FIELDS = ("Package", "Version", "Architecture", "Maintainer", "Installed-Size", "Depends", "Pre-Depends",
          "Recommends", "Conflicts", "Breaks", "Replaces", "Section", "Homepage", "Description")


class Refused(Exception):
    pass


def sha256_of(path, limit=names.MAX_DEB_BYTES):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            n += len(b)
            if n > limit:
                raise Refused("the file is larger than %d bytes" % limit)
            h.update(b)
    return h.hexdigest()


def fields(path, run=subprocess.run):
    """The control fields of a package file (dpkg-deb, read only), {} when it is not a package."""
    try:
        r = run(["dpkg-deb", "-f", "--", path] + list(FIELDS), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, timeout=60, env={"LC_ALL": "C", "PATH": os.environ.get("PATH", "/usr/bin:/bin")})
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if r.returncode != 0:
        return {}
    out, last = {}, None
    for line in r.stdout.splitlines():
        if line[:1] in (" ", "\t") and last:
            out[last] += "\n" + line[1:]
        elif ":" in line:
            k, v = line.split(":", 1)
            last = k.strip()
            out[last] = v.strip()
    return out


def inspect(path):
    """What the window shows before Install: fields, size, sha256, problems (a list of plain sentences)."""
    info = {"path": path, "problems": [], "fields": {}, "size": None, "sha256": None}
    try:
        st = os.stat(path)
    except OSError as e:
        info["problems"].append("The file cannot be read: %s." % (e.strerror or e))
        return info
    if not stat.S_ISREG(st.st_mode):
        info["problems"].append("This is not a regular file.")
        return info
    info["size"] = st.st_size
    if st.st_size > names.MAX_DEB_BYTES:
        info["problems"].append("The file is too large to be a package.")
        return info
    try:
        info["sha256"] = sha256_of(path)
    except (OSError, Refused) as e:
        info["problems"].append("The file cannot be read: %s." % e)
        return info
    f = fields(path)
    if not f.get("Package") or not f.get("Version"):
        info["problems"].append("This file is not a valid package (.deb).")
        return info
    if not names.valid_package(f["Package"]) or not names.valid_version(f["Version"]):
        info["problems"].append("The package name or version inside the file is not valid.")
    info["fields"] = f
    desc = f.get("Description", "")
    info["summary"], _nl, rest = desc.partition("\n")
    info["description"] = "\n".join("" if l.strip() == "." else l.strip() for l in rest.splitlines()).strip()
    return info


# Runs as the caller (python3 -I -S): walk `path` from / with O_PATH|O_DIRECTORY|O_NOFOLLOW per folder
# (search right needed, no read right, no link followed), open the last part O_RDONLY|O_NOFOLLOW and send
# the descriptor back over the socket (fd number in argv[1]). Answers b"ok" + fd, or b"E<errno> <why>".
OPENER = r"""
import errno, os, socket, stat, sys
s = socket.socket(fileno=int(sys.argv[1]))
path = sys.argv[2]
d = None
try:
    parts = [p for p in path.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise OSError(errno.EINVAL, "not a plain path")
    d = os.open("/", os.O_PATH | os.O_DIRECTORY)
    for i, p in enumerate(parts):
        last = i == len(parts) - 1
        try:
            fl = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY if last else \
                os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
            n = os.open(p, fl, dir_fd=d)
        except OSError as e:
            try:
                link = stat.S_ISLNK(os.stat(p, dir_fd=d, follow_symlinks=False).st_mode)
            except OSError:
                link = False
            if link:
                raise OSError(errno.ELOOP, "the path goes through a link")
            raise
        if not last and not stat.S_ISDIR(os.fstat(n).st_mode):
            os.close(n)
            raise OSError(errno.ELOOP, "the path goes through a link")
        os.close(d)
        d = n
    socket.send_fds(s, [b"ok"], [d])
except OSError as e:
    s.sendall(("E%d %s" % (e.errno or 0, e.strerror or e)).encode()[:400])
"""
OPEN_TIMEOUT = 30


def _caller_identity(caller_uid):
    """Popen keywords that make the opener the caller: uid, primary gid and login groups (as a fresh
    login would get them). Root helper only; when the helper is not root it can only act as itself."""
    if os.geteuid() != 0:
        if caller_uid == os.geteuid():
            return {}
        raise Refused("the file cannot be opened as the caller (the helper is not root)")
    if caller_uid == 0:
        return {}
    try:
        pw = pwd.getpwuid(caller_uid)
        groups = os.getgrouplist(pw.pw_name, pw.pw_gid)
    except (KeyError, OSError):
        raise Refused("the caller's account is unknown")
    return {"user": caller_uid, "group": pw.pw_gid, "extra_groups": groups}


def open_as_caller(path, caller_uid):
    """An O_RDONLY descriptor of `path` opened by a child that runs as the caller, or Refused. Root never
    resolves the path itself, so no link swapped in mid-path and no folder the caller cannot enter counts."""
    ident = _caller_identity(caller_uid)
    mine, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    proc = None
    try:
        try:
            proc = subprocess.Popen([sys.executable or "/usr/bin/python3", "-I", "-S", "-B", "-c", OPENER,
                                     str(theirs.fileno()), path], pass_fds=(theirs.fileno(),), cwd="/",
                                    env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **ident)
        except (OSError, subprocess.SubprocessError) as e:
            raise Refused("the file cannot be opened as the caller: %s" % e)
        theirs.close()
        mine.settimeout(OPEN_TIMEOUT)
        try:
            msg, fds, _flags, _addr = socket.recv_fds(mine, 512, 4)
        except (OSError, socket.timeout) as e:
            raise Refused("the file cannot be opened: %s" % e)
        if msg == b"ok" and len(fds) == 1:
            return fds[0]
        for f in fds:
            os.close(f)
        why = msg[1:].decode("utf-8", "replace").partition(" ")[2] if msg.startswith(b"E") else "no answer"
        if "link" in why:
            raise Refused("the path goes through a link")
        raise Refused("the file cannot be opened: %s" % (why or "no answer"))
    finally:
        mine.close()
        theirs.close()
        if proc is not None:
            try:
                proc.wait(timeout=OPEN_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def write_all(fd, data):
    """os.write until every byte is written: a short write (a signal, a pipe, a full-ish disk) never drops the
    rest silently; a write that makes no progress raises OSError."""
    view = memoryview(data)
    while view:
        k = os.write(fd, view)
        if k <= 0:
            raise OSError("write made no progress")
        view = view[k:]


def stage(path, sha, dest_dir, caller_uid):
    """Copy the caller's file into `dest_dir` (root-only) and return the copy's path. Refused when: the path
    is not plain and absolute, any part of it is a link, the caller could not open it (no search right on a
    folder on the way, no read right on the file: checked by the kernel, see open_as_caller), it is not a
    regular file, it is too large, or its sha256 is not the one the user was shown."""
    path = names.check_deb_path(path)
    fd = open_as_caller(path, caller_uid)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Refused("not a regular file")
        if st.st_size > names.MAX_DEB_BYTES:
            raise Refused("the file is too large")
        os.makedirs(dest_dir, mode=0o700, exist_ok=True)
        os.chmod(dest_dir, 0o700)
        dest = os.path.join(dest_dir, "%s.deb" % sha)
        tmp = dest + ".part"
        h = hashlib.sha256()
        n = 0
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            try:
                while True:
                    b = os.read(fd, 1 << 20)
                    if not b:
                        break
                    n += len(b)
                    if n > names.MAX_DEB_BYTES:
                        raise Refused("the file is too large")
                    h.update(b)
                    write_all(out, b)
            finally:
                os.close(out)
            if h.hexdigest() != sha:
                raise Refused("the file changed after it was shown (its checksum differs)")
            os.replace(tmp, dest)
        except BaseException:                     # a full disk, a refusal, anything: no half copy stays behind
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return dest
    finally:
        os.close(fd)


def unstage(dest_dir, path):
    if path and os.path.dirname(path) == dest_dir:
        try:
            os.unlink(path)
        except OSError:
            pass
