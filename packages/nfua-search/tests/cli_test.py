#!/usr/bin/env python3
"""The launcher's command line: only the options Search has reach the flyout; anything else is a
usage error (exit 2) that sends NOTHING to the flyout and starts nothing (2026-11-26: an unknown
option, `nfua-search --keys`, was sent as TOGGLE and opened the flyout on the real screen).

Both launchers are checked: the C client (client.c, built here into the work folder, what
~/.local/bin/nfua-search is) and run.py (the Python launcher and what the client hands over to).
The flyout is a stand-in socket in the work folder that records every line and answers OK; run.py
for the C client is a stand-in that records its arguments (except for --help / --keys, which the
client hands to the real run.py). No display, no real flyout, no real socket, no unit.

    python3 tests/cli_test.py          (tests/all.sh install, through nfua_noscreen)
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import libpath  # noqa: E402,F401
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("cli")
W = tempfile.mkdtemp(prefix="nfua-search-cli.")
SOCK = os.path.join(W, "flyout.sock")
RUNLOG = os.path.join(W, "runner.log")
STANDIN_RUN = os.path.join(W, "standin_run.py")
RUN_PY = os.path.join(HERE, "run.py")
got = []                                       # lines the stand-in flyout received


def serve():
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    srv.listen(8)
    while True:
        c, _ = srv.accept()
        with c:
            data = b""
            c.settimeout(2)
            try:
                while not data.endswith(b"\n"):
                    chunk = c.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            except OSError:
                pass
            got.append(data.decode("utf-8", "replace").rstrip("\n"))
            try:
                c.sendall(b"OK\n")
            except OSError:
                pass


threading.Thread(target=serve, daemon=True).start()
for _ in range(100):
    if os.path.exists(SOCK):
        break
    time.sleep(0.02)
with open(STANDIN_RUN, "w") as f:
    f.write("import sys\nopen(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n" % RUNLOG)

ENV = {k: v for k, v in os.environ.items()
       if k not in ("DISPLAY", "WAYLAND_DISPLAY") and not k.startswith("NFUA_SEARCH_")}
ENV.update(NFUA_SEARCH_FLYOUT_SOCKET=SOCK, NFUA_SEARCH_RUNTIME_DIR=W, QT_QPA_PLATFORM="offscreen",
           NFUA_SEARCH_LOG=os.path.join(W, "log.txt"),
           # the settings words read / write config.json and ask searchd: the work folder's, never the real ones
           NFUA_SEARCH_CONFIG_DIR=os.path.join(W, "cfg"), NFUA_SEARCH_CACHE_DIR=os.path.join(W, "cache"),
           NFUA_SEARCH_DATA_DIR=os.path.join(W, "data"), NFUA_SEARCH_SOCKET=os.path.join(W, "no-searchd.sock"),
           XDG_CONFIG_HOME=os.path.join(W, "xdg"))
CFG = os.path.join(W, "cfg", "config.json")
STARTUP = os.path.join(W, "xdg", "nfua", "startup", "config.json")


def runner_calls():
    try:
        return open(RUNLOG).read().splitlines()
    except OSError:
        return []


def run(argv, run_py=None):
    """(exit code, stdout, stderr, lines the flyout got, run.py stand-in calls) for one command line."""
    n0, r0 = len(got), len(runner_calls())
    env = dict(ENV)
    if run_py:
        env["NFUA_SEARCH_RUN"] = run_py
    p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=20, stdin=subprocess.DEVNULL)
    time.sleep(0.05)
    return p.returncode, p.stdout, p.stderr, got[n0:], runner_calls()[r0:]


# ---------------------------------------------------------------- the C client
CLIENT = os.path.join(W, "nfua-search")
cc = shutil.which("cc") or shutil.which("gcc")
built = bool(cc) and subprocess.run([cc, "-O2", "-o", CLIENT, os.path.join(HERE, "client.c"),
                                     '-DRUN_PY="%s"' % STANDIN_RUN], capture_output=True).returncode == 0
t.ok(built, "client.c builds (%s)" % cc)

BAD = (["--keys-x"], ["--bogus"], ["--do", "x"], ["--settings"], ["--stat"], ["--get-x"], ["--sets"],
       ["foo"], ["--show", "--bogus"], ["--toggle", "x"], ["--daemon", "--now"], ["--quit", "now"], ["--stats", "-v"],
       ["-x"], ["--Show"], ["--version"])
GOOD = (([], "TOGGLE"), (["--toggle"], "TOGGLE"), (["--show"], "SHOW"), (["--query", "inv", "2026"], "QUERY inv 2026"),
        (["--query", "--quit"], "QUERY --quit"), (["--query"], "QUERY"))

if built:
    for bad in BAD:
        rc, out, err, sent, ran = run([CLIENT] + bad, STANDIN_RUN)
        t.ok(rc == 2 and ("unknown option" in err or "unexpected argument" in err) and "--help" in err,
             "C client %s: usage error, exit 2, says what is wrong" % " ".join(bad), (rc, err.strip()))
        t.eq((sent, ran), ([], []), "C client %s: nothing sent to the flyout, no run.py started" % " ".join(bad))
    for args, line in GOOD:
        rc, out, err, sent, ran = run([CLIENT] + args, STANDIN_RUN)
        t.eq((rc, [s.rstrip() for s in sent], ran), (0, [line], []),
             "C client %s: the flyout gets %s" % (" ".join(args) or "(no option)", line), err)
    for args in (["--quit"], ["--stats"], ["--daemon"]):
        rc, out, err, sent, ran = run([CLIENT] + args, STANDIN_RUN)
        t.eq((rc, sent, ran), (0, [], [args[0]]), "C client %s: handed to run.py as it is" % args[0], err)
    # --help / --keys: handed to the real run.py, which prints them; never the flyout
    rc, out, err, sent, ran = run([CLIENT, "--help"], RUN_PY)
    t.ok(rc == 0 and "--keys" in out and "--query TEXT" in out and sent == [], "C client --help: the usage, exit 0, nothing sent",
         (rc, out[:120], err[-200:], sent))
    rc, out, err, sent, ran = run([CLIENT, "--keys"], RUN_PY)
    t.ok(rc == 0 and out.startswith("| key |") and "`memory_cap`" in out and sent == [],
         "C client --keys: the key table (memory_cap), nothing sent", (rc, out, err, sent))
    rc, out, err, sent, ran = run([CLIENT, "--keys", "--json"], RUN_PY)
    t.ok(rc == 0 and list(json.loads(out or "{}")) == ["memory_cap", "flyout.layout"] and sent == [],
         "C client --keys --json: memory_cap + flyout.layout, nothing sent",
         (rc, out, err, sent))
    for args in (["--get", "memory_cap"], ["--set", "memory_cap", "on"], ["--set", "memory_cap=off"], ["--status"],
                 ["--get", "flyout.layout"], ["--set", "flyout.layout", "compact"]):
        rc, out, err, sent, ran = run([CLIENT] + args, STANDIN_RUN)
        t.eq((rc, sent, ran), (0, [], [" ".join(args)]), "C client %s: handed to run.py as it is" % " ".join(args), err)
    rc, out, err, sent, ran = run([CLIENT, "--get", "memory_cap"], RUN_PY)
    t.ok(rc == 0 and out.strip() == '"auto"' and sent == [], "C client --get memory_cap: \"auto\" (run.py), nothing sent",
         (rc, out, err, sent))
    rc, out, err, sent, ran = run([CLIENT, "--keys", "--bogus"], RUN_PY)
    t.ok(rc == 2 and sent == [], "C client --keys --bogus: usage error from run.py, nothing sent", (rc, err, sent))

# ---------------------------------------------------------------- run.py
PY = sys.executable
for bad in BAD:
    rc, out, err, sent, ran = run([PY, RUN_PY] + bad)
    t.ok(rc == 2 and ("unknown option" in err or "unexpected argument" in err),
         "run.py %s: usage error, exit 2" % " ".join(bad), (rc, err.strip()[-200:]))
    t.eq(sent, [], "run.py %s: nothing sent to the flyout" % " ".join(bad))
for args, line in GOOD:
    rc, out, err, sent, ran = run([PY, RUN_PY] + args)
    t.eq((rc, [s.rstrip() for s in sent]), (0, [line]), "run.py %s: the flyout gets %s" % (" ".join(args) or "(no option)", line), err)
for args, line in ((["--quit"], "QUIT"), (["--stats"], "STATS"), (["--daemon"], "PING")):
    rc, out, err, sent, ran = run([PY, RUN_PY] + args)
    t.eq((rc, sent), (0, [line]), "run.py %s: asks the flyout %s" % (args[0], line), err)
for h in ("--help", "-h"):
    rc, out, err, sent, ran = run([PY, RUN_PY, h])
    t.ok(rc == 0 and "--keys [--json]" in out and "--daemon" in out and sent == [], "run.py %s: the usage, exit 0, nothing sent" % h,
         (rc, out[:120], sent))
rc, out, err, sent, ran = run([PY, RUN_PY, "--help", "--bogus"])
t.eq((rc, sent), (2, []), "run.py --help --bogus: usage error")
rc, out, err, sent, ran = run([PY, RUN_PY, "--keys"])
t.ok(rc == 0 and out.startswith("| key | values | default | what it does |\n|---|---|---|---|\n| `memory_cap` | auto, on, off | `\"auto\"` |")
     and sent == [], "run.py --keys: the table, one row memory_cap (auto, on, off; default auto)", (rc, out, err, sent))
rc, out, err, sent, ran = run([PY, RUN_PY, "--keys", "--json"])
kj = json.loads(out or "{}") if rc == 0 else {}
t.ok(rc == 0 and list(kj) == ["memory_cap", "flyout.layout"] and kj["memory_cap"].get("choices") == ["auto", "on", "off"]
     and kj["memory_cap"].get("default") == "auto" and kj["memory_cap"].get("kind") == "word" and sent == [],
     "run.py --keys --json: memory_cap, a word auto / on / off, default auto", (rc, out, sent))
lay = kj.get("flyout.layout") or {}
t.ok(lay.get("kind") == "word" and lay.get("choices") == ["auto", "full", "compact"] and lay.get("default") == "auto",
     "run.py --keys --json: flyout.layout, a word auto / full / compact, default auto (Wave A item 5)", lay)
t.ok("| `flyout.layout` | auto, full, compact | `\"auto\"` |" in run([PY, RUN_PY, "--keys"])[1],
     "run.py --keys: the table has the row flyout.layout (auto, full, compact; default auto)")

# ---------------------------------------------------------------- the settings words (work folder's config only)
def cfg_file():
    try:
        return open(CFG).read()
    except OSError:
        return None


rc, out, err, sent, ran = run([PY, RUN_PY, "--get", "memory_cap"])
t.ok(rc == 0 and out.strip() == '"auto"' and cfg_file() is None and sent == [], "run.py --get memory_cap: \"auto\", nothing written",
     (rc, out, err))
rc, out, err, sent, ran = run([PY, RUN_PY, "--status"])
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and st.get("memory_cap", {}).get("on") is False and st["memory_cap"].get("limits", {}).get("pool") == 4
     and st.get("running") is False and st.get("settings") == {"memory_cap": "auto", "flyout.layout": "auto"} and sent == []
     and cfg_file() is None,
     "run.py --status: cap off, today's limits, searchd not running, nothing written", (rc, out[:300], err))
rc, out, err, sent, ran = run([PY, RUN_PY, "--set", "memory_cap", "on"])
t.ok(rc == 0 and json.loads(cfg_file() or "{}") == {"memory_cap": "on"} and sent == [], "run.py --set memory_cap on: config.json holds it",
     (rc, out, err, cfg_file()))
rc, out, err, sent, ran = run([PY, RUN_PY, "--status"])
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and st.get("memory_cap", {}).get("on") is True and st["memory_cap"].get("limits", {}).get("pool") == 1
     and st["memory_cap"].get("watch_budget") == 20000, "run.py --status after --set on: cap on, capped limits", (rc, out[:300]))
rc, out, err, sent, ran = run([PY, RUN_PY, "--set", "memory_cap=auto"])
t.ok(rc == 0 and json.loads(cfg_file() or "{}") == {"memory_cap": "auto"}, "run.py --set memory_cap=auto", (rc, err))
# flyout.layout (Wave A item 5): stored where config.py keeps it (the "flyout" section), read back by --get
rc, out, err, sent, ran = run([PY, RUN_PY, "--get", "flyout.layout"])
t.ok(rc == 0 and out.strip() == '"auto"' and sent == [], "run.py --get flyout.layout: \"auto\" (the default)", (rc, out, err))
for v in ("compact", "full", "auto"):
    rc, out, err, sent, ran = run([PY, RUN_PY, "--set", "flyout.layout", v])
    back = run([PY, RUN_PY, "--get", "flyout.layout"])[1].strip()
    t.ok(rc == 0 and json.loads(cfg_file() or "{}") == {"memory_cap": "auto", "flyout": {"layout": v}} and back == '"%s"' % v
         and sent == [], "run.py --set flyout.layout %s: config.json flyout.layout = %s, --get says so, nothing sent" % (v, v),
         (rc, out, err, cfg_file()))
before = cfg_file()
for args in (["--set", "flyout.layout", "wide"], ["--set", "flyout.layout=narrow"], ["--set", "layout", "compact"]):
    rc, out, err, sent, ran = run([PY, RUN_PY] + args)
    t.ok(rc == 1 and cfg_file() == before and sent == [], "run.py %s: refused (exit 1), config.json unchanged" % " ".join(args),
         (rc, err.strip()))
rc, out, err, sent, ran = run([PY, RUN_PY, "--set", "flyout.layout=compact", "memory_cap=on"])
t.ok(rc == 0 and json.loads(cfg_file() or "{}") == {"memory_cap": "on", "flyout": {"layout": "compact"}},
     "run.py --set flyout.layout=compact memory_cap=on: both written", (rc, err, cfg_file()))
run([PY, RUN_PY, "--set", "flyout.layout=auto", "memory_cap=auto"])
os.makedirs(os.path.dirname(STARTUP), exist_ok=True)
with open(STARTUP, "w") as f:
    json.dump({"profile": "low-ram"}, f)
rc, out, err, sent, ran = run([PY, RUN_PY, "--status"])
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and st.get("memory_cap", {}).get("on") is True and "Low-RAM" in st["memory_cap"].get("why", ""),
     "run.py --status, auto + a stand-in Low-RAM profile: cap on, says why", (rc, out[:300]))
os.unlink(STARTUP)
before = cfg_file()
for args, code in ((["--set", "memory_cap", "bogus"], 1), (["--set", "nope", "on"], 1), (["--get", "nope"], 1),
                   (["--set"], 2), (["--set", "memory_cap"], 2), (["--get"], 2), (["--status", "x"], 0)):
    rc, out, err, sent, ran = run([PY, RUN_PY] + args)
    t.ok(rc == code and cfg_file() == before and sent == [], "run.py %s: exit %d, config.json unchanged, nothing sent"
         % (" ".join(args), code), (rc, err.strip()))
with open(CFG, "w") as f:
    f.write("{ a typo")
rc, out, err, sent, ran = run([PY, RUN_PY, "--set", "memory_cap", "off"])
t.ok(rc == 1 and cfg_file() == "{ a typo" and "cannot be read" in err, "run.py --set with a broken config.json: refused, the file is kept",
     (rc, err.strip()))
os.unlink(CFG)
rc, out, err, sent, ran = run([PY, RUN_PY, "--keys", "--json", "x"])
t.eq((rc, sent), (2, []), "run.py --keys --json x: usage error")

# every command line the shell's own callers use (hotkey, menu entry, autostart, the Action Center,
# the Start menu, voice commands, the Run box, the shell's tools): still accepted
for args in ([], ["--show"], ["--query", "notes"], ["--daemon"], ["--quit"], ["--stats"]):
    rc, out, err, sent, ran = run([PY, RUN_PY] + args)
    t.eq(rc, 0, "a real caller's command line still works: run.py %s" % (" ".join(args) or "(none)"), err)

# AUD-51: broken config preservation (.broken / .broken.<timestamp>) and locked merge_write
import config as C  # noqa: E402

aud_dir = os.path.join(W, "aud51")
os.makedirs(aud_dir, exist_ok=True)
aud_cfg = os.path.join(aud_dir, "config.json")

# 1. Corrupt JSON preserved to .broken (and second corrupt file to .broken.<timestamp>) rather than overwritten
with open(aud_cfg, "w", encoding="utf-8") as f:
    f.write('{"memory_cap": "on"\n')   # broken JSON before any lastgood
c_broken = C.Config(aud_cfg)
t.ok(bool(c_broken.error), "AUD-51: broken config.json sets Config.error")
c_broken.set("flyout.layout", "compact")
t.ok(os.path.isfile(aud_cfg + ".broken") and '{"memory_cap": "on"' in open(aud_cfg + ".broken").read(),
     "AUD-51: first corrupted config.json preserved as .broken before writing")
t.eq(json.load(open(aud_cfg)), {"flyout": {"layout": "compact"}}, "AUD-51: new setting written cleanly after preserving .broken")

with open(aud_cfg, "w", encoding="utf-8") as f:
    f.write("not json at all")
C.Config(aud_cfg).set("memory_cap", "off")
extra_broken = [n for n in os.listdir(aud_dir) if n.startswith("config.json.broken.")]
t.ok(len(extra_broken) == 1 and '{"memory_cap": "on"' in open(aud_cfg + ".broken").read()
     and open(os.path.join(aud_dir, extra_broken[0])).read() == "not json at all",
     "AUD-51: second corrupted file preserved as .broken.<timestamp> without clobbering .broken", extra_broken)
t.eq(json.load(open(aud_cfg)).get("flyout"), {"layout": "compact"},
     "AUD-51: lastgood preserved across corrupt-file recovery on set()")

# 2. Concurrent writers (stale Config instance + external merge_write) do not lose each other's keys
c_stale = C.Config(aud_cfg)   # loaded {"flyout": {"layout": "compact"}, "memory_cap": "off"}
C.merge_write(aud_cfg, {"web.enabled": False, "custom_other": 42})
c_stale.set("flyout.layout", "full")
disk = json.load(open(aud_cfg))
t.ok(disk.get("flyout", {}).get("layout") == "full" and disk.get("web", {}).get("enabled") is False
     and disk.get("custom_other") == 42 and disk.get("memory_cap") == "off",
     "AUD-51: Config.set() preserves keys written concurrently by another writer", disk)

# 3. Parallel threaded merge_write calls under .lock never drop keys
errs = []
def worker(idx):
    try:
        for j in range(10):
            C.merge_write(aud_cfg, {"parallel.k_%d_%d" % (idx, j): idx * 100 + j})
    except Exception as exc:
        errs.append(exc)

threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
for th in threads:
    th.start()
for th in threads:
    th.join(10)
disk = json.load(open(aud_cfg))
par = disk.get("parallel", {})
t.ok(not errs and len(par) == 40 and all(par.get("k_%d_%d" % (i, j)) == i * 100 + j for i in range(4) for j in range(10)),
     "AUD-51: concurrent locked merge_write keeps all 40 keys from 4 threads", (errs, len(par)))
t.ok(os.path.isfile(aud_cfg + ".lock"), "AUD-51: lock file <config>.lock used")

# 4. Symlink target preservation, <realpath>.lock, st_mode preservation, and nested Config.save()
sym_dir = os.path.join(aud_dir, "sym")
os.makedirs(sym_dir, exist_ok=True)
real_cfg = os.path.join(sym_dir, "real-config.json")
link_cfg = os.path.join(sym_dir, "link-config.json")
with open(real_cfg, "w", encoding="utf-8") as f:
    json.dump({"flyout": {"layout": "full", "width": 790}}, f)
os.chmod(real_cfg, 0o640)
os.symlink(real_cfg, link_cfg)

c_sym = C.Config(link_cfg)
# Concurrent writer updates sibling nested key flyout.height on disk
C.merge_write(link_cfg, {"flyout.height": 680, "web.enabled": False})
# Stale Config updates sibling nested key flyout.layout via Config.save()
c_sym.user.setdefault("flyout", {})["layout"] = "compact"
c_sym.save()

t.ok(os.path.islink(link_cfg) and os.path.realpath(link_cfg) == os.path.realpath(real_cfg),
     "AUD-51: symlink link_cfg stays a symlink after Config.save()")
t.ok(os.path.isfile(real_cfg + ".lock") and not os.path.exists(link_cfg + ".lock"),
     "AUD-51: lock file created at <realpath>.lock, not <symlink>.lock")
t.eq((os.stat(real_cfg).st_mode & 0o777), 0o640,
     "AUD-51: atomic_write preserves existing st_mode (0640)")
sym_disk = json.load(open(real_cfg))
t.eq(sym_disk, {"flyout": {"layout": "compact", "width": 790, "height": 680}, "web": {"enabled": False}},
     "AUD-51: Config.save() nested leaf diff preserves concurrent sibling sub-keys", sym_disk)

# Broken symlink target is preserved as <realpath>.broken without breaking the symlink
with open(real_cfg, "w", encoding="utf-8") as f:
    f.write("{corrupt via symlink")
C.merge_write(link_cfg, {"memory_cap": "on"}, fallback_data={"flyout": {"layout": "compact"}})
t.ok(os.path.islink(link_cfg) and os.path.isfile(real_cfg + ".broken")
     and open(real_cfg + ".broken").read() == "{corrupt via symlink",
     "AUD-51: corrupt symlink target preserved as <realpath>.broken while symlink remains intact")
t.eq(json.load(open(real_cfg)), {"flyout": {"layout": "compact"}, "memory_cap": "on"},
     "AUD-51: new config written to symlink target after preserving <realpath>.broken")

if W.startswith(os.path.join(tempfile.gettempdir(), "nfua-search-cli.")):
    shutil.rmtree(W, ignore_errors=True)
rc = t.finish()
print("%d checks passed, %d failed" % (t.passed, t.failed))   # the line tests/all.sh counts
sys.exit(rc)
