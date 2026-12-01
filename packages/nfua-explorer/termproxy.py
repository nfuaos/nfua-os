#!/usr/bin/env python3
"""Runs inside the explorer's terminal panel: starts bash on its own pseudo-terminal and
passes everything through, so the explorer can ask (over a local socket) for a `cd`
when the folder changes.  The cd is typed only while bash sits at its prompt.

    termproxy.py <socket path> <bash rc file>
"""

import fcntl
import os
import pty
import select
import signal
import socket
import stat
import struct
import sys
import tempfile
import termios
import tty


def runtime_sock_dir():
    """Return a private 0700 directory owned by current UID for terminal proxy sockets."""
    uid = os.geteuid()
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    base = None
    if xdg:
        try:
            st = os.lstat(xdg)
            if stat.S_ISDIR(st.st_mode) and st.st_uid == uid:
                base = os.path.join(xdg, "nfua", "explorer")
        except OSError:
            base = None
    if not base:
        base = os.path.join(tempfile.gettempdir(), f"nfua-explorer-{uid}")
    os.makedirs(base, mode=0o700, exist_ok=True)
    st = os.lstat(base)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid:
        raise PermissionError(f"Unsafe runtime socket directory: {base}")
    os.chmod(base, 0o700)
    return base


def peer_allowed(conn):
    """Verify AF_UNIX peer credentials via SO_PEERCRED match our effective UID."""
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _pid, uid, _gid = struct.unpack("3i", creds)
        return uid == os.geteuid()
    except OSError:
        return False


def cd_keys(path):
    r"""The keys typed into bash for `cd path`, or None for a path that is not absolute.
    Every byte of the name that is not plain printable ASCII (control characters such as
    \r \n Ctrl+C Ctrl+U Esc, DEL, any byte >= 0x80) and every quote, backslash or `!` is
    written as a \xHH escape inside bash's $'...' quoting, so the line editor only ever
    receives printable ASCII (and no `!` for history expansion): a folder name can neither
    end the line early nor run an editing command, and the shell gets the exact name back.
    Ctrl+E Ctrl+U first clear what was typed; the leading space keeps it out of history."""
    if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
        return None
    raw = path.encode("utf-8", "surrogateescape")
    quoted = "".join(chr(b) if 0x20 <= b < 0x7f and b not in (0x21, 0x27, 0x5c) else "\\x%02x" % b for b in raw)
    return ("\x05\x15 cd -- $'" + quoted + "'\r").encode("ascii")


def read_request(data):
    r"""The folder of one "CD\t<path>\n" request (only the final newline is the end of the
    request: a name may end in blanks), else None."""
    line = data.decode("utf-8", "surrogateescape")
    if line.endswith("\n"):
        line = line[:-1]
    return line[3:] if line.startswith("CD\t") else None


def main():
    sock_path, rcfile = sys.argv[1], sys.argv[2]
    pid, master = pty.fork()
    if pid == 0:
        os.environ["TERM"] = os.environ.get("TERM", "xterm-256color")
        os.execvp("bash", ["bash", "--rcfile", rcfile, "-i"])

    stdin = sys.stdin.fileno()

    def sync_size(*_):
        try:
            size = fcntl.ioctl(stdin, termios.TIOCGWINSZ, b"\0" * 8)
            fcntl.ioctl(master, termios.TIOCSWINSZ, size)
            os.kill(pid, signal.SIGWINCH)
        except OSError:
            pass
    signal.signal(signal.SIGWINCH, sync_size)
    sync_size()
    old = termios.tcgetattr(stdin)
    tty.setraw(stdin)
    parent = os.path.dirname(os.path.abspath(sock_path))
    st_dir = os.lstat(parent)
    if not stat.S_ISDIR(st_dir.st_mode) or st_dir.st_uid != os.geteuid():
        raise PermissionError(f"Unsafe socket directory: {parent}")
    try:
        os.unlink(sock_path)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old_umask = os.umask(0o177)
    try:
        srv.bind(sock_path)
    finally:
        os.umask(old_umask)
    os.chmod(sock_path, 0o600)
    srv.listen(4)
    pending = None
    try:
        while True:
            try:
                r, _, _ = select.select([stdin, master, srv], [], [], 0.25)
            except InterruptedError:
                continue
            if master in r:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                os.write(sys.stdout.fileno(), data)
            if stdin in r:
                data = os.read(stdin, 65536)
                if not data:
                    break
                os.write(master, data)
            if srv in r:
                conn, _ = srv.accept()
                try:
                    if not peer_allowed(conn):
                        continue
                    conn.settimeout(0.5)
                    req = read_request(conn.recv(8192))
                    if req is not None:
                        pending = req
                except OSError:
                    pass
                finally:
                    conn.close()
            if pending:
                try:
                    idle = os.tcgetpgrp(master) == pid
                except OSError:
                    idle = False
                if idle:
                    keys = cd_keys(pending)
                    if keys:
                        os.write(master, keys)
                    pending = None
            try:
                done, _ = os.waitpid(pid, os.WNOHANG)
                if done:
                    break
            except ChildProcessError:
                break
    finally:
        termios.tcsetattr(stdin, termios.TCSADRAIN, old)
        try:
            os.unlink(sock_path)
        except OSError:
            pass


if __name__ == "__main__":
    main()
