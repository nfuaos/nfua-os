#!/usr/bin/env python3
"""`--keys [--json]` through BOTH entries: the C launcher (~/.local/bin/nfua-clipboard, built here into a
throwaway folder) and run.py.  No display (DISPLAY unset, QT_QPA_PLATFORM=xcb: a window would abort),
a throwaway HOME, a private runtime folder.

  - both print the settings table of settings.KEYS (nfua_common.cli form; --json = keys_json);
  - a stand-in daemon on the private socket: the launcher sends it NOTHING for --keys / --status
    (the old launcher sent SHOW, i.e. opened the flyout), and SHOW for a bare launch and --show;
  - run.py --keys imports no toolkit and writes nothing (no one-time settings copy either);
  - wrong usage exits 2.

    tests/keys_test.py        (tests/all.sh runs it under nfua_noscreen)"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "run.py")
sys.path.insert(0, ROOT)
import settings  # noqa: E402  (no Qt)
import wire  # noqa: E402
from wire import cli, instance  # noqa: E402

PASS = 0
FAIL = []


def ok(cond, what, detail=""):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL:", what, str(detail)[-400:])


def files(top):
    out = {}
    for d, _dirs, names in os.walk(top):
        for n in names:
            p = os.path.join(d, n)
            if p.endswith(".sock"):
                continue
            st = os.lstat(p)
            out[os.path.relpath(p, top)] = (st.st_size, st.st_mtime_ns)
        for n in _dirs:
            out[os.path.relpath(os.path.join(d, n), top) + "/"] = None
    return out


class StandIn:
    """Listens where the daemon would; records every line and answers OK."""

    def __init__(self, path):
        self.lines = []
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(path)
        self.s.listen(8)
        self.s.settimeout(0.2)
        self.stop = False
        self.t = threading.Thread(target=self.loop, daemon=True)
        self.t.start()

    def loop(self):
        while not self.stop:
            try:
                c, _ = self.s.accept()
            except OSError:
                continue
            with c:
                c.settimeout(2)
                try:
                    data = c.recv(4096).decode(errors="replace")
                    self.lines += [x for x in data.splitlines() if x]
                    c.sendall(b"OK\n")
                except OSError:
                    pass

    def close(self):
        self.stop = True
        self.t.join(2)
        self.s.close()


tmp = tempfile.mkdtemp(prefix="nfua-clipboard-keys.")
standin = None
try:
    home, rt, out = (os.path.join(tmp, n) for n in ("home", "run", "bin"))
    for d in (home, rt, out):
        os.makedirs(d, mode=0o700)
    client = os.path.join(out, "nfua-clipboard")
    b = subprocess.run(["sh", os.path.join(ROOT, "build-client.sh"), client], capture_output=True, text=True, timeout=120)
    ok(b.returncode == 0 and os.access(client, os.X_OK), "launcher builds", b.stderr)
    # the settings file of the former name: a run.py that copies it would make ~/.config/nfua/clipboard
    os.makedirs(os.path.join(home, ".config"))
    old_cfg = wire.old_config_file()
    if old_cfg:
        with open(os.path.join(home, ".config", os.path.basename(old_cfg)), "w") as f:
            f.write('{"position": "mouse"}')
    own = tuple(instance.env_name(n, "") for n in [wire.APP] + wire.old_names())     # the app's variables, both names
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "XDG_", "DBUS_") + own)
           and k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS")}
    env.update(HOME=home, XDG_RUNTIME_DIR=rt, QT_QPA_PLATFORM="xcb", QT_NO_XDG_DESKTOP_PORTAL="1")
    before = files(tmp)
    table, as_json = cli.markdown_table(settings.KEYS), cli.keys_json(settings.KEYS)

    def run(argv, timeout=60):
        return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout)

    for name, base in (("launcher", [client]), ("run.py", [sys.executable, RUN])):
        p = run(base + ["--keys"])
        ok(p.returncode == 0 and p.stdout.strip() == table, f"{name} --keys: the settings table, no display", (p.returncode, p.stdout[:200], p.stderr))
        p = run(base + ["--keys", "--json"])
        try:
            got = json.loads(p.stdout)
        except ValueError:
            got = None
        ok(p.returncode == 0 and got == as_json, f"{name} --keys --json: keys_json(settings.KEYS)", (p.returncode, p.stdout[:200], p.stderr))
        ok(got is not None and list(got) == list(settings.KEYS), f"{name} --keys --json: every key, in the table's order", list(got or {}))
        for bad in (["--keys", "--yaml"], ["--keys", "--json", "x"]):
            p = run(base + bad)
            ok(p.returncode == 2 and "usage" in p.stderr, f"{name} usage error exits 2: " + " ".join(bad), (p.returncode, p.stderr))
    ok(files(tmp) == before, "--keys wrote nothing (no settings copy, no folders)", sorted(set(files(tmp)) ^ set(before))[:6])

    # run.py --keys in-process: no toolkit
    probe = ("import runpy, sys, io, contextlib\n"
             "sys.argv = [%r, '--keys', '--json']\n"
             "rc = None\n"
             "with contextlib.redirect_stdout(io.StringIO()):\n"
             "    try:\n"
             "        runpy.run_path(%r, run_name='__main__')\n"
             "    except SystemExit as e:\n"
             "        rc = e.code\n"
             "print('RC', rc, 'QT', any(m.startswith(('PyQt6', 'PyQt5', 'PySide')) for m in sys.modules))\n") % (RUN, RUN)
    p = run([sys.executable, "-c", probe])
    ok(p.stdout.strip().endswith("RC 0 QT False"), "run.py --keys: no toolkit imported", (p.stdout[-200:], p.stderr[-300:]))

    # a running daemon (stand-in): the launcher never sends it SHOW for a hook word
    standin = StandIn(os.path.join(rt, "nfua-clipboard-%d.sock" % os.getuid()))
    p = run([client, "--keys"])
    ok(p.returncode == 0 and p.stdout.strip() == table, "daemon running: launcher --keys still prints the table", (p.returncode, p.stderr))
    p = run([client, "--status"], timeout=30)
    ok("SHOW" not in standin.lines and "TOGGLE" not in standin.lines,
       "daemon running: launcher --keys / --status open nothing (no SHOW / TOGGLE sent)", standin.lines)
    ok(any(x.startswith("STATUS") for x in standin.lines), "daemon running: launcher --status asks the daemon (run.py's hook)", standin.lines)
    n = len(standin.lines)
    p = run([client])
    ok(p.returncode == 0 and standin.lines[n:] == ["SHOW"], "bare launcher: SHOW to the daemon (the Meta+V fast path)", standin.lines[n:])
    n = len(standin.lines)
    p = run([client, "--show"])
    ok(p.returncode == 0 and standin.lines[n:] == ["SHOW"], "launcher --show: SHOW (the Action Center tile)", standin.lines[n:])
    n = len(standin.lines)
    p = run([client, "--emoji", "--toggle"])
    ok(p.returncode == 0 and standin.lines[n:] == ["EMOJI_TOGGLE"], "launcher --emoji --toggle: EMOJI_TOGGLE", standin.lines[n:])
finally:
    if standin:
        standin.close()
    if tmp.startswith(os.path.join(tempfile.gettempdir(), "nfua-clipboard-keys.")):
        shutil.rmtree(tmp, ignore_errors=True)

print("keys: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
