#!/usr/bin/python3
# nfua-harness: exempt (a module imported by test_neutral (which requires the harness), not run as a script)
"""A stand-in X display for tests: a socket that RECORDS every connection and answers nothing.
`with StandIn(folder) as s:` then DISPLAY=s.name; `s.count()` = connections so far. libxcb takes
a DISPLAY that is the path of a socket file, so nothing is created in /tmp/.X11-unix and no
real display number is used."""
import os
import socket
import threading


class StandIn:
    def __init__(self, folder):
        self.name = os.path.join(folder, "standin-display-%d" % os.getpid())
        self.hits = []
        self.sock = None

    def __enter__(self):
        if os.path.exists(self.name):
            os.unlink(self.name)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.name)
        self.sock.listen(16)
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def _loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            try:
                c.settimeout(0.5)
                try:
                    first = c.recv(64)
                except OSError:
                    first = b""
                self.hits.append(first)
            finally:
                c.close()

    def count(self):
        return len(self.hits)

    def __exit__(self, *exc):
        self.sock.close()
        try:
            os.unlink(self.name)
        except OSError:
            pass
