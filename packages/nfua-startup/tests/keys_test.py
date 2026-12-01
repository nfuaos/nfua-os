#!/usr/bin/env python3
"""`run.py --keys [--json]`: the keys --get / --set take, in the shell's common form (nfua_common.cli).

Checked on a throwaway HOME with no display at all (DISPLAY unset, QT_QPA_PLATFORM=xcb: a window
would abort): the table prints, the JSON form has one on / off key per item id that
`--status --json` lists, Qt is never imported, nothing is written, wrong usage exits 2."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
RUN = os.path.join(ROOT, "run.py")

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
            try:
                st = os.lstat(p)
            except OSError:
                continue
            out[os.path.relpath(p, top)] = (st.st_size, st.st_mtime_ns)
    return out


tmp = tempfile.mkdtemp(prefix="nfua-startup-keys.")
try:
    home = os.path.join(tmp, "home")
    rt = os.path.join(tmp, "run")
    for d in (home, rt):
        os.makedirs(d, mode=0o700)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "XDG_", "DBUS_"))
           and k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS")}
    env.update(HOME=home, XDG_RUNTIME_DIR=rt, QT_QPA_PLATFORM="xcb", QT_NO_XDG_DESKTOP_PORTAL="1")
    before = files(tmp)

    def run(*args):
        return subprocess.run([sys.executable, RUN] + list(args), env=env, capture_output=True, text=True, timeout=60)

    p = run("--keys")
    ok(p.returncode == 0, "--keys: exit 0 without a display", (p.returncode, p.stderr))
    lines = p.stdout.splitlines()
    ok(lines[:2] == ["| key | values | default | what it does |", "|---|---|---|---|"], "--keys: the README table form", lines[:2])

    p = run("--keys", "--json")
    ok(p.returncode == 0, "--keys --json: exit 0 without a display", (p.returncode, p.stderr))
    try:
        keys = json.loads(p.stdout)
    except ValueError:
        keys = {}
    st = run("--status", "--json")
    try:
        ids = [r["id"] for r in json.loads(st.stdout)["items"]]
    except (ValueError, KeyError):
        ids = []
    ok(ids and list(keys) == ids, "--keys --json: one key per item id of --status --json, same order", (list(keys)[:5], ids[:5]))
    ok(keys and all(v.get("kind") == "bool" and v.get("takes") == "on/off" and isinstance(v.get("default"), bool)
                    and isinstance(v.get("help"), str) and v["help"] for v in keys.values()),
       "--keys --json: every key on / off with a default and a text", list(keys.values())[:2])
    ok(len(lines) == len(keys) + 2, "--keys: one table row per key", (len(lines), len(keys)))

    # in-process: Qt is never imported (no window can open)
    probe = ("import runpy, sys, io, contextlib\n"
             "sys.argv = [%r, '--keys', '--json']\n"
             "buf = io.StringIO()\n"
             "with contextlib.redirect_stdout(buf):\n"
             "    try:\n"
             "        runpy.run_path(%r, run_name='__main__')\n"
             "    except SystemExit as e:\n"
             "        rc = e.code\n"
             "print('RC', rc, 'QT', any(m.startswith(('PyQt6', 'PyQt5', 'PySide')) for m in sys.modules))\n") % (RUN, RUN)
    p = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True, text=True, timeout=60)
    ok(p.stdout.strip().endswith("RC 0 QT False"), "--keys --json: no toolkit imported", (p.stdout[-200:], p.stderr[-300:]))

    for bad in (["--keys", "--yaml"], ["--keys", "--json", "x"], ["--status", "--keys"]):
        p = run(*bad)
        ok(p.returncode == 2 and "usage" in p.stderr, "usage error exits 2: " + " ".join(bad), (p.returncode, p.stderr))

    # --help prints the usage and an unknown option is a usage error: neither opens the window
    # (QT_QPA_PLATFORM=xcb with no DISPLAY: a window attempt aborts, so exit 0 / 2 proves no window)
    p = run("--help")
    ok(p.returncode == 0 and "--keys" in p.stdout and "open the window" in p.stdout, "--help: usage text, exit 0", (p.returncode, p.stdout[:120], p.stderr[-200:]))
    p = run("-h")
    ok(p.returncode == 0 and "--status" in p.stdout, "-h: usage text, exit 0", (p.returncode, p.stderr[-200:]))
    p = run("--bogus")
    ok(p.returncode == 2 and "unknown option --bogus" in p.stderr, "unknown option: exit 2, no window", (p.returncode, p.stderr[-200:]))

    ok(files(tmp) == before, "nothing written to the throwaway HOME", sorted(set(files(tmp)) ^ set(before))[:5])
finally:
    if tmp.startswith(os.path.join(tempfile.gettempdir(), "nfua-startup-keys.")):
        shutil.rmtree(tmp, ignore_errors=True)

print("keys: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
