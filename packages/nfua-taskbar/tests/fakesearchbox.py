#!/usr/bin/env python3
"""fakesearchbox.py SOCKET LOGFILE [ok | old]
A stand-in for the Search flyout's socket, protocol P1 (the taskbar's search box, M-39); never the real
flyout. Every line it gets is appended to LOGFILE. "ok": BOX / BOXTEXT / BOXKEY / BOXCLOSE answered OK, the
BOX connection kept open; BOXKEY Escape / Return end box mode as the flyout does (CLOSED on the BOX
connection, then it is closed); a file LOGFILE + ".cmd" sends CLOSED by itself (a click on a result), or,
with LOGFILE + ".cmd.word" saying "forget", drops the box silently (BOXTEXT / BOXKEY then answer
"ERR no box open"). "old": a flyout older than P1 (ERR unknown command)."""
import os
import socket
import sys
import threading
import time

path, log = sys.argv[1], sys.argv[2]
mode = sys.argv[3] if len(sys.argv) > 3 else "ok"
if os.path.exists(path):
    os.remove(path)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(path)
srv.listen(8)
box = {"conn": None}
lock = threading.Lock()


def note(line):
    with lock, open(log, "a") as f:
        f.write(line + "\n")


def closed(conn):
    try:
        conn.sendall(b"CLOSED\n")
        conn.close()
    except OSError:
        pass
    if box["conn"] is conn:
        box["conn"] = None


def serve(conn):
    buf = b""
    while True:
        try:
            chunk = conn.recv(4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        while b"\n" in buf:
            raw, _s, buf = buf.partition(b"\n")
            line = raw.decode("utf-8", "replace")
            note(line)
            word = line.split(" ", 1)[0]
            if mode == "old" and word.startswith("BOX"):
                conn.sendall(b"ERR unknown command\n")
                continue
            if word == "BOX":
                box["conn"] = conn
            elif word in ("BOXTEXT", "BOXKEY") and box["conn"] is None:
                conn.sendall(b"ERR no box open\n")
                continue
            try:
                conn.sendall(b"OK\n")
            except OSError:
                return
            if line in ("BOXKEY Escape", "BOXKEY Return") and box["conn"] is not None:
                closed(box["conn"])
                return
            if word == "BOXCLOSE":
                if box["conn"] is not None and box["conn"] is not conn:
                    closed(box["conn"])
                box["conn"] = None
    if box["conn"] is conn:
        box["conn"] = None
        note("(hung up)")


def commands():
    cmd = log + ".cmd"
    while True:
        time.sleep(0.1)
        if os.path.exists(cmd):
            os.remove(cmd)
            with open(cmd + ".word" if os.path.exists(cmd + ".word") else os.devnull) as f:
                word = f.read().strip()
            if word == "forget":                     # box mode ends without CLOSED reaching the taskbar
                box["conn"] = None
                note("(forgot the box)")
            elif box["conn"] is not None:
                note("(sent CLOSED)")
                closed(box["conn"])


threading.Thread(target=commands, daemon=True).start()
print("ready", flush=True)
while True:
    c, _a = srv.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
