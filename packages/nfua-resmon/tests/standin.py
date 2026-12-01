"""Stand-in processes for the tests (the only processes a test may signal; by pid only).

    standin.py sleep                 sleeps (suspend / resume / end)
    standin.py tree N                sleeps with N sleeping children (end process tree)
    standin.py writer FILE           writes FILE sequentially (disk activity per process and file)
    standin.py net                   a TCP listener on 127.0.0.1 and a connection to itself with
                                     traffic both ways (network activity, connections, listening)
    standin.py pipe                  blocks reading its stdin (wait chain)
Every one prints "READY <info>" and carries NFUA_RESMON_STANDIN in its environment.
"""
import os
import socket
import sys
import threading
import time


def ready(info=""):
    print("READY %s" % info, flush=True)


def main():
    if os.environ.get("NFUA_RESMON_STANDIN") is None:
        sys.exit("standin.py: start me with NFUA_RESMON_STANDIN set")
    mode = sys.argv[1]
    end = time.monotonic() + float(os.environ.get("STANDIN_LIFETIME", "120"))
    if mode == "sleep":
        ready()
        while time.monotonic() < end:
            time.sleep(0.2)
    elif mode == "tree":
        kids = []
        parent = os.getpid()
        for _ in range(int(sys.argv[2])):
            pid = os.fork()
            if pid == 0:
                while time.monotonic() < end and os.getppid() == parent:
                    time.sleep(0.2)
                os._exit(0)
            kids.append(pid)
        ready(" ".join(str(k) for k in kids))
        while time.monotonic() < end:
            time.sleep(0.2)
    elif mode == "writer":
        block = os.urandom(65536)
        with open(sys.argv[2], "wb") as f:
            ready()
            n = 0
            while time.monotonic() < end:
                f.write(block)
                f.flush()
                os.fsync(f.fileno())
                n += 1
                time.sleep(0.03)
    elif mode == "net":
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = srv.getsockname()[1]
        cli = socket.create_connection(("127.0.0.1", port))
        con, _ = srv.accept()
        data = b"x" * 32768

        def pump(a, b):
            while time.monotonic() < end:
                try:
                    a.sendall(data)
                    got = 0
                    while got < len(data):
                        got += len(b.recv(65536))
                except OSError:
                    return
                time.sleep(0.02)
        threading.Thread(target=pump, args=(cli, con), daemon=True).start()
        threading.Thread(target=pump, args=(con, cli), daemon=True).start()
        ready("%d %d" % (port, cli.getsockname()[1]))
        while time.monotonic() < end:
            time.sleep(0.2)
    elif mode == "pipe":
        ready()
        sys.stdin.buffer.read(1)
    else:
        sys.exit("unknown mode")


if __name__ == "__main__":
    main()
