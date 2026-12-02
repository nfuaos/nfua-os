#!/usr/bin/python3
"""The toolkit-neutral modules: no display, no D-Bus, everything inside a throwaway folder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import io
import json
import os
import pwd
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)
for k in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_PID", "SESSION_MANAGER"):
    os.environ.pop(k, None)
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent/nfua-common-no-bus"   # unset would fall back to the real bus

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (the test's own folder under ~/.cache)
BASE = os.path.join(REAL_HOME, ".cache", "nfua-common-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="n-", dir=BASE)
for name, sub in (("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"), ("XDG_DATA_HOME", "home/.local/share"),
                  ("XDG_CACHE_HOME", "home/.cache"), ("XDG_RUNTIME_DIR", "run")):
    os.makedirs(os.path.join(TMP, sub), exist_ok=True)
    os.environ[name] = os.path.join(TMP, sub)

import nfua_common
from nfua_common import cli, config, fmt, instance, installer, restart, scale, theme, winstate
from nfua_common.testing.check import Checks

t = Checks("neutral")


# ---------------------------------------------------------------------------- package
def test_package():
    t.ok(nfua_common.__version__.count(".") in (2, 3) and all(p.isdigit() for p in nfua_common.__version__.split(".")), "package has a version (x.y.z, a hotfix x.y.z.n)", nfua_common.__version__)
    t.eq(nfua_common.require(1), nfua_common.__version__, "require(1) passes")
    t.raises(SystemExit, lambda: nfua_common.require(99), "require() of a newer API fails with a message")
    code = ("import sys; sys.path.insert(0, %r); import nfua_common\n"
            "from nfua_common import instance, cli, config, recent, restart, scale, theme, winstate, x11, installer\n"
            "from nfua_common.testing import hidden, offscreen, check\n"
            "bad = [m for m in sys.modules if m.split('.')[0] in ('PyQt6', 'gi', 'dbus')]\n"
            "print(bad)" % ROOT)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    t.eq(r.stdout.strip(), "[]", "neutral modules import no toolkit")
    snippet = ("import os, pwd, sys\n"
               "sys.path.insert(0, os.environ.get('NFUA_COMMON') or "
               "os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))\n"
               "import nfua_common; print(os.path.dirname(os.path.dirname(nfua_common.__file__)))")
    live = os.path.join(REAL_HOME, "Claude", "nfua-common")
    ways = [("NFUA_COMMON override", ["/usr/bin/python3", "-c", snippet], {"NFUA_COMMON": ROOT})]
    if os.path.isdir(live):          # 0.2.0: the folder gets its new name at the live switch
        ways += [("empty environment + private HOME", ["/usr/bin/python3", "-c", snippet], {"HOME": os.environ["HOME"]}),
                 ("isolated python (-I)", ["/usr/bin/python3", "-I", "-c", snippet], {"HOME": "/nonexistent"})]
    else:
        print("note: %s does not exist yet (live switch): the snippet's folder fallback is checked after it" % live)
    for what, cmd, env in ways:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd="/")
        want = ROOT if "NFUA_COMMON" in env else live
        t.ok(r.returncode == 0 and os.path.realpath(r.stdout.strip()) == os.path.realpath(want),
             "the finding snippet works: " + what, r.stdout + r.stderr)


# ---------------------------------------------------------------------------- instance
def test_instance():
    path = os.path.join(TMP, "run", "t.sock")
    t.eq(instance.ask(path, "PING"), None, "ask: nobody there -> None")
    seen = []

    def handler(line, pid):
        seen.append((line, pid))
        if line == "BOOM":
            raise RuntimeError("bad\nthing")
        if line == "QUIT":
            return "OK bye", lambda: seen.append("after")
        if line == "SLOW":
            time.sleep(1.2)
        if line == "BYTES":
            return b"OK raw\n"
        return "OK " + line

    srv = instance.SelectLineServer(path, handler)
    t.ok(srv.listen(), "server listens")
    t.eq(stat.S_IMODE(os.stat(path).st_mode), 0o600, "socket file is 0600")
    th = srv.start_thread()
    t.eq(instance.ask(path, "PING"), "OK PING", "ask: one line in, one line out")
    t.eq(seen[-1], ("PING", os.getpid()), "handler gets the line and the peer pid")
    t.eq(instance.ask(path, "SHOW\tprogrammer mode\n"), "OK SHOW\tprogrammer mode", "tabs and spaces survive")
    t.eq(instance.ask(path, "це тест ✓"), "OK це тест ✓", "UTF-8 survives")
    t.eq(instance.ask(path, "BYTES"), "OK raw", "bytes replies are taken as they are")
    t.eq(instance.ask(path, "BOOM"), "ERR bad thing", "a handler exception becomes one ERR line")
    t.eq(instance.ask(path, "PING"), "OK PING", "the server lives on after it")
    t.eq(instance.ask(path, "SLOW", timeout=0.3), "", "ask: connected but no answer in time -> ''")
    time.sleep(1.2)
    # a second server on the same path must not steal the socket
    srv2 = instance.SelectLineServer(path, handler)
    t.eq(srv2.listen(), False, "a second server does not take a live socket")
    t.eq(instance.ask(path, "PING"), "OK PING", "the first still answers")
    # junk: a long line without newline is dropped, the server stays up
    s = socket.socket(socket.AF_UNIX)
    s.connect(path)
    try:
        s.sendall(b"x" * (instance.MAX_LINE + 10000))
    except OSError:
        pass
    s.close()
    s = socket.socket(socket.AF_UNIX)       # a client that connects and says nothing
    s.connect(path)
    t.eq(instance.ask(path, "PING"), "OK PING", "junk and silent clients do not block others")
    time.sleep(instance.IDLE_S + 1.6)
    t.ok(len(srv.clients) == 0, "a silent client is dropped after the idle time", srv.clients)
    s.close()
    # many clients at once
    got = []
    ths = [threading.Thread(target=lambda i=i: got.append(instance.ask(path, "N%d" % i))) for i in range(40)]
    [x.start() for x in ths]
    [x.join() for x in ths]
    t.eq(sorted(got), sorted("OK N%d" % i for i in range(40)), "40 clients at once all get their own answer")
    t.eq(instance.ask(path, "QUIT"), "OK bye", "reply of (reply, after)")
    time.sleep(0.2)
    t.eq(seen[-1], "after", "after() runs once the reply is sent")
    srv.stop()
    th.join(3)
    t.ok(not os.path.exists(path), "the socket file is removed on close")
    # stale file of a crashed process
    dead = socket.socket(socket.AF_UNIX)
    dead.bind(path)
    dead.close()
    t.ok(os.path.exists(path), "(a stale socket file exists)")
    srv3 = instance.SelectLineServer(path, lambda l, p: "OK")
    t.ok(srv3.listen(), "a stale socket file is replaced")
    srv3.close()
    # lock
    fd = instance.lock("t-app")
    t.ok(fd is not None, "lifetime lock taken")
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nfrom nfua_common import instance\n"
                        "print(instance.lock('t-app'))" % ROOT], capture_output=True, text=True)
    t.eq(r.stdout.strip(), "None", "a second process cannot take the lock")
    os.close(fd)
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nfrom nfua_common import instance\n"
                        "print(instance.lock('t-app') is not None)" % ROOT], capture_output=True, text=True)
    t.eq(r.stdout.strip(), "True", "the lock is free again once its holder let go")
    # paths
    t.eq(instance.socket_path("nfua-calc"), os.path.join(TMP, "run", "nfua-calc-%d.sock" % os.getuid()),
         "socket path is <runtime>/<app>-<uid>.sock")
    os.environ["NFUA_CALC_SERVER"] = "/x/y.sock"
    t.eq(instance.socket_path("nfua-calc"), "/x/y.sock", "$<APP>_SERVER overrides (full path)")
    os.environ["NFUA_CALC_SERVER"] = "other"
    t.eq(instance.socket_path("nfua-calc"), os.path.join(TMP, "run", "other.sock"), "$<APP>_SERVER as a bare name")
    del os.environ["NFUA_CALC_SERVER"]
    t.eq([instance.display_id(d) for d in (":0", ":0.0", "host:12.1", "", "junk")], ["0", "0", "12", "none", "none"],
         "display ids are normalised one way")
    # the lock follows the socket override (0.1.1)
    t.eq(instance.lock_path("nfua-calc"), os.path.join(TMP, "run", "nfua-calc-%d.lock" % os.getuid()),
         "lock path without an override is the 0.1.0 one")
    os.environ["NFUA_CALC_SERVER"] = os.path.join(TMP, "run", "other", "c.sock")
    os.makedirs(os.path.join(TMP, "run", "other"))
    t.eq(instance.lock_path("nfua-calc"), os.path.join(TMP, "run", "other", "c.lock"),
         "with $<APP>_SERVER the lock sits next to that socket")
    a = instance.lock("nfua-calc")
    del os.environ["NFUA_CALC_SERVER"]
    b = instance.lock("nfua-calc")
    t.ok(a is not None and b is not None, "an instance with its own socket does not block the default one")
    os.close(a); os.close(b)
    # hand_over waits for an instance that is still starting
    late = instance.SelectLineServer(path, lambda l, p: "OK late")
    threading.Timer(0.6, lambda: (late.listen(), late.start_thread())).start()
    t.eq(instance.hand_over(path, "SHOW", wait=4), "OK late", "hand_over waits for a starting instance")
    late.stop()
    t.eq(instance.hand_over(os.path.join(TMP, "run", "none.sock"), "X", wait=0.3), None, "hand_over gives up -> None")


def test_glib_server():
    try:
        import gi
        from gi.repository import GLib
    except ImportError:
        t.ok(True, "GLib server (skipped: no gi)")
        return
    from nfua_common.gtk.instance import GLibLineServer
    path = os.path.join(TMP, "run", "g.sock")
    loop = GLib.MainLoop()
    srv = GLibLineServer(path, lambda l, p: ("OK " + l, loop.quit) if l == "QUIT" else "OK " + l)
    t.ok(srv.listen(), "GLib server listens")
    got = []
    threading.Thread(target=lambda: got.extend([instance.ask(path, "A"), instance.ask(path, "QUIT")])).start()
    GLib.timeout_add_seconds(5, loop.quit)
    loop.run()
    time.sleep(0.1)
    t.eq(got, ["OK A", "OK QUIT"], "GLib server answers on the GLib main loop")
    srv.close()


# ---------------------------------------------------------------------------- config
def test_config():
    p = os.path.join(TMP, "cfg", "app", "config.json")
    D = {"mode": "standard", "size": 25, "tasks": {"gap": 2, "previews": True}}
    c = config.Config(p, D)
    t.eq((c.data, c.user, c.error), (D, {}, None), "no file = defaults, no error")
    t.ok(not os.path.exists(p), "loading writes nothing")
    c.set("mode", "programmer")
    t.eq(json.load(open(p)), {"mode": "programmer"}, "only the changed key is written")
    t.eq(c.data["size"], 25, "defaults stay in force for the rest")
    t.ok(not c.changed_on_disk(), "its own write is not an outside change")
    # an outside change of another key must survive the app's next save
    time.sleep(0.01)
    config.merge_write(p, {"size": 99})
    t.ok(c.changed_on_disk(), "an outside write is seen")
    c.set("tasks.gap", 7)
    disk = json.load(open(p))
    t.eq(disk, {"mode": "programmer", "size": 99, "tasks": {"gap": 7}}, "a save never writes an old value back")
    t.eq((c.data["size"], c.data["tasks"]), (99, {"gap": 7, "previews": True}),
         "the outside change is picked up, nested defaults kept")
    config.merge_write(p, {"mode": "standard"})
    t.eq(c.reload(), {"mode"}, "reload reports the keys that changed")
    t.eq(c.get("tasks.previews"), True, "dotted get")
    c.change({}, remove=["size"])
    t.ok("size" not in json.load(open(p)) and c.data["size"] == 25, "a removed key falls back to its default")
    # broken file: last good stays in force, the broken file is not overwritten
    with open(p, "w") as f:
        f.write('{"mode": "programmer", ')
    changed = c.reload()
    t.ok(c.error and c.fallback == "the last good settings stay in force" and c.data["mode"] == "standard",
         "a broken file changes nothing: last good settings stay", (c.error, c.fallback, changed))
    t.raises(ValueError, lambda: c.set("size", 3), "saving over a broken file is refused")
    t.eq(open(p).read(), '{"mode": "programmer", ', "the broken file is left for the user to fix")
    c2 = config.Config(p, D)
    t.ok(c2.data["tasks"]["gap"] == 7 and c2.fallback, "a new process starts from <file>.lastgood",
         (c2.data, c2.fallback))
    os.unlink(p + ".lastgood")
    c3 = config.Config(p, D)
    t.eq((c3.data, c3.fallback), (D, "defaults in use"), "without any good copy: defaults")
    with open(p, "w") as f:
        f.write("[1, 2]")
    t.ok(config.Config(p, D).error, "a JSON file that is not an object is an error")
    os.unlink(p)
    # clean hook
    c4 = config.Config(p, D, clean=lambda d: dict(d, size=max(1, min(500, d["size"]))))
    c4.set("size", 100000)
    t.eq(c4.data["size"], 500, "clean() clamps after every load and save")
    # no temp files left, atomic
    left = [f for f in os.listdir(os.path.dirname(p)) if ".tmp" in f]
    t.eq(left, [], "no temp files left behind")
    # many writers at once: every key survives
    code = ("import sys; sys.path.insert(0, %r)\nfrom nfua_common import config\n"
            "for i in range(40): config.merge_write(%r, {'k%%s_%%d' %% (sys.argv[1], i): i})" % (ROOT, p))
    procs = [subprocess.Popen([sys.executable, "-c", code, str(n)]) for n in range(6)]
    [x.wait() for x in procs]
    disk = json.load(open(p))
    t.eq(len([k for k in disk if k.startswith("k")]), 240, "6 processes x 40 writes: no change lost")
    # replace_broken (0.1.1): for apps whose policy is "a broken settings file is replaced"
    pb = os.path.join(TMP, "cfg", "broken", "s.json")
    os.makedirs(os.path.dirname(pb))
    open(pb, "w").write("{oops")
    t.raises(ValueError, lambda: config.merge_write(pb, {"a": 1}), "default: a broken file is refused")
    t.eq(config.merge_write(pb, {"a": 1}, replace_broken=True), {"a": 1}, "replace_broken=True starts from an empty object")
    t.eq(open(pb + ".broken").read(), "{oops", "the broken text is kept as <file>.broken")
    open(pb, "w").write("[]")
    t.eq(config.merge_write(pb, {"a.b": 2}, replace_broken={"mode": "x", "a": {"c": 3}}),
         {"mode": "x", "a": {"c": 3, "b": 2}}, "replace_broken=<dict> starts from the app's state")
    t.eq(config.merge_write(pb, {"z": 1}, replace_broken=True), {"mode": "x", "a": {"c": 3, "b": 2}, "z": 1},
         "a readable file is merged as always, whatever replace_broken says")
    open(pb, "w").write("{oops")
    cb = config.Config(pb, {"mode": "std"}, replace_broken=True, lastgood=False)
    cb.set("mode", "prog")
    t.eq(json.load(open(pb)), {"mode": "prog"}, "Config(replace_broken=True).set replaces a broken file")
    # leaves / baseline / diff / save_changes (0.1.1): saving a whole state by its changed leaves
    state = {"mode": "std", "programmer": {"word": "QWORD", "base": "DEC"}, "geometry": {"x": 1, "y": 2},
             "units": {}, "list": [1, 2]}
    t.eq(config.leaves(state), {"mode": "std", "programmer.word": "QWORD", "programmer.base": "DEC",
                                "geometry.x": 1, "geometry.y": 2, "units": {}, "list": [1, 2]},
         "leaves(): every non-empty object opened")
    t.eq(config.leaves(state, nested=("programmer",))["geometry"], {"x": 1, "y": 2},
         "leaves(nested=...): other objects are one value")
    ps = os.path.join(TMP, "cfg", "state", "s.json")
    config.atomic_write(ps, {"mode": "prog", "maximized": True, "programmer": {"word": "BYTE"}})
    own = {"mode": "std", "maximized": False, "dock_tab": "history", "programmer": {"word": "QWORD", "base": "DEC"}}
    since = config.baseline(config.read(ps), own)
    t.eq(since, {"mode": "prog", "maximized": True, "dock_tab": "history", "programmer": {"word": "BYTE", "base": "DEC"}},
         "baseline(): the file's values, the app's own for keys the file lacks")
    config.merge_write(ps, {"dock_tab": "memory", "programmer.base": "HEX"})            # from outside
    now = {"mode": "prog", "maximized": False, "dock_tab": "history", "programmer": {"word": "WORD", "base": "DEC"}}
    t.eq(config.diff(now, since, nested=("programmer",)), ({"maximized": False, "programmer.word": "WORD"}, []),
         "diff(): only the leaves that changed")
    since2 = config.save_changes(ps, now, since, nested=("programmer",))
    t.eq(json.load(open(ps)), {"mode": "prog", "maximized": False, "dock_tab": "memory",
                               "programmer": {"word": "WORD", "base": "HEX"}},
         "save_changes(): own changes written, outside changes kept, also of a sibling inside a nested object")
    t.ok(since2 == now and since2 is not now, "save_changes() returns the new baseline (a copy)")
    sig = config.signature(ps)
    config.save_changes(ps, now, since2, nested=("programmer",))
    t.eq(config.signature(ps), sig, "nothing changed: nothing written")
    open(ps, "w").write("{oops")
    t.raises(ValueError, lambda: config.save_changes(ps, dict(now, mode="x"), since2), "a broken file is refused by default")
    config.save_changes(ps, now, since2, nested=("programmer",), replace_broken=True)
    t.eq(json.load(open(ps)), now, "replace_broken=True: replaced by the whole state even when nothing changed")
    gone = dict(now); del gone["dock_tab"]
    config.save_changes(ps, gone, now, remove_missing=True)
    t.ok("dock_tab" not in json.load(open(ps)), "remove_missing=True drops keys the state no longer has")
    # env override and XDG
    t.eq(config.path("nfua-calc", "settings.json"),
         os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua-calc", "settings.json"), "path honours XDG_CONFIG_HOME")
    os.environ["NFUA_CALC_CONFIG"] = "/x/c.json"
    t.eq(config.path("nfua-calc"), "/x/c.json", "$<APP>_CONFIG overrides")
    del os.environ["NFUA_CALC_CONFIG"]


# ---------------------------------------------------------------------------- cli
KEYS = {
    "history_size": cli.Int(25, 1, 500, "items kept"),
    "toast_ms": cli.Int(5000, 1000, 60000, "toast time", also=(0,)),
    "persistence": cli.Bool(True, "keep history"),
    "position": cli.Word("tray", ("tray", "screen", "window", "mouse"), "where it opens"),
    "excluded": cli.Names([], "apps left out"),
    "ratio": cli.Num(1.0, 0.5, 4, "zoom"),
    "title": cli.Text("", "caption", max=20),
    "tasks.gap": cli.Int(2, 0, 100, "gap"),
    "even": cli.Custom(2, lambda v: int(v) if int(v) % 2 == 0 else (_ for _ in ()).throw(ValueError("must be even")),
                       "an even number", takes="even number"),
}


def run_cli(args, sock, cfg):
    import io
    out, err = io.StringIO(), io.StringIO()
    rc = cli.run_hooks(args, "testapp", KEYS, sock, cfg, out=out, err=err)
    return rc, out.getvalue().strip(), err.getvalue().strip()


def test_cli():
    for key, text, want in (("history_size", " 30 ", 30), ("toast_ms", "0", 0), ("persistence", "Off", False),
                            ("persistence", "yes", True), ("position", "Mouse", "mouse"),
                            ("excluded", "a, b,,a", ["a", "b"]), ("excluded", '["x y", "z"]', ["x y", "z"]),
                            ("ratio", "1.5", 1.5), ("title", "hi", "hi"), ("even", "4", 4), ("tasks.gap", 5, 5)):
        t.eq(cli.parse(KEYS, key, text), want, "parse %s %r" % (key, text))
    W = cli.Word("QWORD", ("QWORD", "DWORD", "Byte", 8))
    t.eq([W.parse(v) for v in ("qword", " DWORD ", "byte", "BYTE", 8)], ["QWORD", "DWORD", "Byte", "Byte", 8],
         "Word matches without regard to case and returns the choice as written")
    t.raises(cli.Bad, lambda: W.parse("word"), "Word still refuses an unknown choice")
    t.eq(W.effective("dword"), "DWORD", "Word.effective() normalises a file value")
    for key, text in (("history_size", "0"), ("history_size", "abc"), ("history_size", True), ("toast_ms", "500"),
                      ("persistence", "maybe"), ("position", "top"), ("excluded", "[1]"), ("excluded", "[bad"),
                      ("ratio", "nan"), ("ratio", "9"), ("title", "x" * 21), ("title", "a\nb"), ("even", "3"),
                      ("nokey", "1")):
        t.raises(cli.Bad, lambda key=key, text=text: cli.parse(KEYS, key, text), "refuse %s %r" % (key, text))
    eff = cli.effective(KEYS, {"history_size": 9999, "persistence": "x", "position": "screen", "tasks": {"gap": 9}})
    t.eq((eff["history_size"], eff["persistence"], eff["position"], eff["tasks.gap"]), (25, True, "screen", 9),
         "effective(): invalid file values fall back to the default, valid ones count")
    t.ok("| `history_size` | 1..500 | `25` | items kept |" in cli.markdown_table(KEYS), "README table row")

    cfg = os.path.join(TMP, "cli", "config.json")
    sock = os.path.join(TMP, "run", "cli.sock")
    # --- not running
    t.eq(run_cli(["x", "y"], sock, cfg)[0], None, "no hook in the arguments -> None")
    rc, out, err = run_cli(["--status"], sock, cfg)
    st = json.loads(out)
    t.ok(rc == 0 and st["running"] is False and st["pid"] == 0 and st["settings"]["history_size"] == 25,
         "--status when not running: JSON, exit 0", out)
    t.ok(not os.path.exists(cfg) and not os.path.exists(os.path.dirname(cfg)), "--status writes nothing")
    t.eq(run_cli(["--get", "position"], sock, cfg), (0, '"tray"', ""), "--get prints JSON")
    rc, out, err = run_cli(["--get", "nokey"], sock, cfg)
    t.ok(rc == 1 and err.startswith("testapp: unknown key") and "\n" not in err, "--get unknown key: exit 1, one line", err)
    t.eq(run_cli(["--set", "history_size", "40"], sock, cfg)[:2], (0, "40"), "--set when not running writes the file")
    t.eq(json.load(open(cfg)), {"history_size": 40}, "the file has the value")
    t.eq(run_cli(["--set", "position=mouse"], sock, cfg)[:2], (0, '"mouse"'), "--set KEY=VALUE")
    t.eq(run_cli(["--set", "tasks.gap", "8"], sock, cfg)[0], 0, "--set of a dotted key")
    t.eq(json.load(open(cfg)), {"history_size": 40, "position": "mouse", "tasks": {"gap": 8}}, "merged into the file")
    rc, out, err = run_cli(["--set", "history_size", "0"], sock, cfg)
    t.ok(rc == 1 and "history_size" in err and out == "", "--set bad value: exit 1 with the reason", err)
    t.eq(json.load(open(cfg))["history_size"], 40, "a bad value changes nothing")
    t.eq(run_cli(["--set", "history_size"], sock, cfg)[0], 2, "--set with a missing value: exit 2 (usage)")
    t.eq(run_cli(["--get"], sock, cfg)[0], 2, "--get without a key: exit 2")
    # --- running
    live = config.Config(cfg, {})
    applied = []

    def apply(key, value):
        applied.append((key, value))
        live.set(key, value)

    def handler(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: live.data, apply=apply, state=lambda: {"visible": True})
        return r if r is not None else "ERR unknown command"

    srv = instance.SelectLineServer(sock, handler)
    srv.listen()
    srv.start_thread()
    rc, out, err = run_cli(["--status"], sock, cfg)
    st = json.loads(out)
    t.ok(rc == 0 and st["running"] is True and st["pid"] == os.getpid() and st["visible"] is True
         and st["settings"]["history_size"] == 40, "--status from the running app", out)
    t.eq(run_cli(["--set", "history_size", "77"], sock, cfg)[:2], (0, "77"), "--set goes to the running app")
    t.eq(applied[-1], ("history_size", 77), "through the app's own apply()")
    t.eq(run_cli(["--get", "history_size"], sock, cfg)[:2], (0, "77"), "--get asks the running app")
    t.eq(json.load(open(cfg))["position"], "mouse", "the app's save kept the other keys")
    rc, out, err = run_cli(["--set", "even", "5"], sock, cfg)
    t.ok(rc == 1 and "must be even" in err, "a custom key's reason reaches stderr", err)
    t.eq(instance.ask(sock, "SET history_size 12"), "OK 12", "wire: SET with a typed JSON value")
    t.eq(instance.ask(sock, 'SET history_size "x"'), "ERR history_size: needs a whole number 1..500", "wire: ERR reason")
    t.eq(instance.ask(sock, "GET position"), 'OK "mouse"', "wire: GET")
    t.eq(instance.ask(sock, "OTHER"), "ERR unknown command", "other lines are left to the app")
    srv.stop()
    # strict mode (0.1.3): a hook word only as the first argument
    t.ok(cli.wants_hook(["echo", "--status"]) and not cli.wants_hook(["echo", "--status"], strict=True)
         and cli.wants_hook(["--status"], strict=True) and not cli.wants_hook([], strict=True), "wants_hook(strict=True)")
    import io as _io
    t.eq(cli.run_hooks(["echo", "--set", "a", "b"], "testapp", KEYS, None, cfg, strict=True, out=_io.StringIO()), None,
         "strict: free text that contains a hook word is not a hook")
    t.eq(cli.run_hooks(["--get", "position"], "testapp", KEYS, None, cfg, strict=True, out=_io.StringIO()), 0,
         "strict: the hook as first argument works")
    # actions (0.1.3)
    AK = dict(KEYS, clear_history=cli.Action("forget everything"),
              open_page=cli.Action("show a page", arg=cli.Word("home", ("home", "About"))))
    done = []

    def act(name, arg):
        done.append((name, arg))
        return {"cleared": 3} if name == "clear_history" else None

    def run_a(args, sock_, do=None):
        out, err = _io.StringIO(), _io.StringIO()
        rc = cli.run_hooks(args, "testapp", AK, sock_, cfg, out=out, err=err, do=do)
        return rc, out.getvalue().strip(), err.getvalue().strip()

    st = json.loads(run_a(["--status"], None)[1])
    t.ok(st["actions"] == ["clear_history", "open_page"] and "clear_history" not in st["settings"],
         "actions are listed in the status, never among the settings", st)
    t.eq(run_a(["--do", "clear_history"], None, act), (0, '{"cleared": 3}', ""), "--do when not running uses do()")
    t.eq(run_a(["--do", "open_page", "about"], None, act)[0], 0, "--do with a checked argument")
    t.eq(done, [("clear_history", None), ("open_page", "About")], "do() got the name and the checked argument")
    t.eq(run_a(["--do", "clear_history"], None)[0], 1, "--do without do() and no running app: exit 1")
    for args, what in ((["--do", "nope"], "unknown action"), (["--do", "open_page"], "missing argument"),
                       (["--do", "open_page", "x"], "bad argument"), (["--do", "clear_history", "x"], "argument not taken"),
                       (["--set", "clear_history", "1"], "--set of an action"), (["--get", "clear_history"], "--get of an action")):
        rc, out, err = run_a(args, None, act)
        t.ok(rc == 1 and err and "\n" not in err and out == "", "refused: " + what, err)
    t.eq(run_a(["--do"], None, act)[0], 2, "--do without a name: usage, exit 2")
    asock = os.path.join(TMP, "run", "act.sock")
    asrv = instance.SelectLineServer(asock, lambda line, pid: cli.serve_hook(
        line, AK, settings=dict, apply=lambda k, v: None, do=act) or "ERR unknown command")
    asrv.listen(); asrv.start_thread()
    del done[:]
    t.eq(run_a(["--do", "clear_history"], asock), (0, '{"cleared": 3}', ""), "--do goes to the running app")
    t.eq(run_a(["--do", "open_page", "HOME"], asock)[0], 0, "--do with an argument over the socket")
    t.eq(done, [("clear_history", None), ("open_page", "home")], "the running app's do() got them")
    t.eq(instance.ask(asock, "DO nope"), "ERR unknown action 'nope' (known: clear_history, open_page)", "wire: DO of an unknown action")
    t.ok(json.loads(instance.ask(asock, "STATUS"))["actions"] == ["clear_history", "open_page"], "wire: STATUS lists actions")
    t.ok("action" in cli.markdown_table(AK), "README table shows actions")
    asrv.stop()
    # an app with status only (0.1.2)
    import io
    def only(args, sock_):
        out, err = io.StringIO(), io.StringIO()
        rc = cli.run_hooks(args, "viewer", {}, sock_, None, stopped=lambda: {"visible": False}, out=out, err=err)
        return rc, out.getvalue().strip(), err.getvalue().strip()
    rc, out, err = only(["--status"], os.path.join(TMP, "run", "nobody.sock"))
    t.eq((rc, json.loads(out)), (0, {"running": False, "pid": 0, "visible": False, "settings": {}}),
         "status-only app: --status with no keys and no settings file")
    t.eq(only(["--get", "x"], None), (1, "", "viewer: viewer has no settings (only --status)"), "status-only app: --get says so")
    t.eq(only(["--set", "x", "1"], None)[0], 1, "status-only app: --set exits 1")
    out, err = io.StringIO(), io.StringIO()
    rc = cli.run_hooks(["--set", "history_size", "3"], "testapp", KEYS, None, lambda: {}, out=out, err=err)
    t.ok(rc == 1 and "no settings file" in err.getvalue(), "--set with settings from a function and no running app: clear error")
    out = io.StringIO()
    rc = cli.run_hooks(["--status"], "testapp", KEYS, None, lambda: {"history_size": 7}, out=out)
    t.eq(json.loads(out.getvalue())["settings"]["history_size"], 7, "cfg may be a function returning the settings")


def test_restart_display_0232():
    """0.2.32 (H-38): no donor on :0 -> only this user's own logind graphical session display
    (never :99 / :100+); a scope start is watched for an early failure and reaped. Stand-ins only:
    a fake /proc, a fake loginctl, a stand-in systemd-run on a private PATH (never the real one)."""
    saved_mode = os.environ.pop(restart.TEST, None)
    saved_claude = os.environ.get("CLAUDECODE")
    try:
        uid = os.getuid()

        def lc(session):
            def run(args):
                if args[0] == "show-user":
                    return "Display=7\n"
                return "".join("%s=%s\n" % kv for kv in dict({"User": str(uid), "Remote": "no", "Type": "x11",
                                                               "Class": "user", "State": "active"}, **session).items())
            return run
        L = restart.logind_display
        t.eq((L(lc({"Display": ":1"})), L(lc({"Display": ":2.0"})), L(lc({"Display": ":1", "State": "online"}))),
             (":1", ":2", ":1"), "logind: this user's local x11 session on :1 / :2.0, active or online (Switch user)")
        bad = [{"Display": ":99"}, {"Display": ":100"}, {"Display": ":0"}, {"Display": ":1", "Remote": "yes"},
               {"Display": ":1", "User": str(uid + 1)}, {"Display": ":1", "Type": "wayland"}, {"Display": ":1", "Class": "greeter"},
               {"Display": ":1", "State": "closing"}, {"Display": ""}, {"Display": "host:1"}]
        t.eq([L(lc(b)) for b in bad], [None] * len(bad),
             "logind: never :99 (Claude's browser), :100+ (tests), :0, remote, another user, wayland, greeter, closing, empty, host:N")
        t.eq(L(lambda args: ""), None, "loginctl unavailable / no graphical session: None")
        proc = os.path.join(TMP, "proc-0232")
        home = restart.real_home()

        def fake(pid, comm, env):
            d = os.path.join(proc, str(pid))
            os.makedirs(d)
            open(os.path.join(d, "comm"), "w").write(comm + "\n")
            open(os.path.join(d, "environ"), "wb").write(b"\0".join(("%s=%s" % kv).encode() for kv in env.items()) + b"\0")
        good = {"HOME": home, "XDG_RUNTIME_DIR": "/run/user/1"}
        fake(20, "xfwm4", dict(good, DISPLAY=":1", MARK="one"))
        fake(21, "xfsettingsd", dict(good, DISPLAY=":99", MARK="browser"))
        fake(22, "xfce4-session", dict(good, DISPLAY=":100", MARK="test"))
        os.environ["CLAUDECODE"] = "1"
        t.eq(restart.session_env(proc=proc, logind=lambda: None), (None, ""), "no donor on :0 and no logind session: none (as before)")
        env, donor = restart.session_env(proc=proc, logind=lambda: ":1")
        t.ok(env and env.get("MARK") == "one" and "xfwm4 (pid 20) on :1" in donor,
             "no donor on :0: the donor on this user's logind display :1 (xfwm4), not the :99 / :100 ones", donor)
        t.eq((restart.session_env(proc=proc, logind=lambda: ":99"), restart.session_env(proc=proc, logind=lambda: ":100")),
             ((None, ""), (None, "")), "a logind answer of :99 / :100 is refused by session_env too")
        t.eq(restart.session_env(proc=proc, logind=lambda: ":1", displays=(":5",)), (None, ""),
             "a caller's own displays list: no logind fallback")
        fake(23, "xfsettingsd", dict(good, DISPLAY=":0", MARK="zero"))

        def boom():
            raise AssertionError("logind asked although :0 has a donor")
        env, donor = restart.session_env(proc=proc, logind=boom)
        t.eq((env.get("MARK"), donor), ("zero", "xfsettingsd (pid 23)"), ":0 has a donor: logind is not asked")
        # a scope start: an early failure is reported, a running one is reaped when it ends
        ok, why, p = restart._scope_start(["/bin/sh", "-c", "exit 3"], {"HOME": TMP}, settle=5)
        t.ok(not ok and "exited with 3" in why and p.returncode == 3, "scope: systemd-run exiting 3 at once -> failure", why)
        ok, why, p = restart._scope_start(["/bin/sleep", "0.6"], {"HOME": TMP}, settle=0.1)
        t.ok(ok and why == "running", "scope: still running after the settle time -> started", why)
        restart.wait_until(lambda: p.returncode is not None, 5)
        t.ok(p.returncode == 0 and _not_zombie(p.pid),
             "...and reaped by its thread when it ends (no zombie)", p.returncode)
        ok, why, p = restart._scope_start(["/nonexistent/systemd-run"], {"HOME": TMP})
        t.ok(not ok and p is None and "could not be started" in why, "scope: systemd-run missing -> failure", why)
        # start_unit's real scope branch, in a child, with a stand-in systemd-run on a private PATH
        sb = os.path.join(TMP, "standin-0232")
        os.makedirs(os.path.join(sb, "bin"))
        os.makedirs(os.path.join(sb, "run", "systemd"))
        open(os.path.join(sb, "run", "systemd", "private"), "w").close()
        srun = os.path.join(sb, "bin", "systemd-run")
        with open(srun, "w") as f:
            f.write('#!/bin/sh\necho "$@" >> "%s/args"\n[ "$STANDIN_FAIL" = 1 ] && exit 1\nexit 0\n' % sb)
        os.chmod(srun, 0o755)
        child = "\n".join([
            "import sys", "sys.path.insert(0, %r)" % ROOT,
            "from nfua_common import restart",
            "env = {'PATH': %r, 'HOME': %r, 'XDG_RUNTIME_DIR': %r, 'STANDIN_FAIL': sys.argv[1]}" % (
                os.path.join(sb, "bin"), sb, os.path.join(sb, "run")),
            "print(restart.start_unit(['/bin/true'], 'nfua-scope-test', env=env, fixed=False, scope=True))", ""])
        cenv = {"PATH": os.path.join(sb, "bin") + ":/usr/bin:/bin", "HOME": sb, "XDG_RUNTIME_DIR": os.path.join(sb, "run")}
        r1 = subprocess.run([sys.executable, "-c", child, "1"], capture_output=True, text=True, env=cenv, timeout=60)
        r0 = subprocess.run([sys.executable, "-c", child, "0"], capture_output=True, text=True, env=cenv, timeout=60)
        args = open(os.path.join(sb, "args")).read() if os.path.exists(os.path.join(sb, "args")) else ""
        t.ok("(False, 'scope nfua-scope-test-" in r1.stdout and "exited with 1" in r1.stdout
             and "(True, 'scope nfua-scope-test-" in r0.stdout and args.count("--scope") == 2,
             "start_unit(scope=True): a refused scope is reported as a failure (it used to say ok)",
             (r1.stdout, r1.stderr[-300:], r0.stdout, args))
    finally:
        if saved_mode is not None:
            os.environ[restart.TEST] = saved_mode
        if saved_claude is None:
            os.environ.pop("CLAUDECODE", None)
        else:
            os.environ["CLAUDECODE"] = saved_claude


def _not_zombie(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


# ---------------------------------------------------------------------------- restart
def test_restart():
    saved_mode = os.environ.pop(restart.TEST, None)      # the real code paths here (nothing real is started:
    try:                                                 # runner= and a private runtime folder); test mode has its own test
        _test_restart()
    finally:
        if saved_mode is not None:
            os.environ[restart.TEST] = saved_mode


def _test_restart():
    env = {"HOME": "/h", "DISPLAY": ":0", "CLAUDECODE": "1", "CLAUDE_X": "y",
           "ANTIGRAVITY_AGENT": "1", "AGY_TOKEN": "tok", "_": "/usr/bin/x", "__GL_SYNC": "1",
           "INVOCATION_ID": "abc", "JOURNAL_STREAM": "1:2", "MULTI": "a\nb", "PATH": "/usr/bin", "NFUA_X_TEST": "1"}
    c = restart.clean_env(env, drop_prefixes=("NFUA_X_",))
    t.eq(sorted(c), ["DISPLAY", "HOME", "PATH", "__GL_SYNC"],
         "clean_env drops CLAUDE*, ANTIGRAVITY_*, AGY_*, systemd's, `_`, newline values, extra prefixes; keeps __GL_*")
    t.eq(restart.AGENT_ENV_PREFIXES, ("CLAUDE", "ANTIGRAVITY_", "AGY_"), "AGENT_ENV_PREFIXES matches all 3 prefixes")
    t.ok(restart.is_agent_env_key("CLAUDECODE") and restart.is_agent_env_key("ANTIGRAVITY_AGENT")
         and restart.is_agent_env_key("AGY_FOO") and not restart.is_agent_env_key("PATH"),
         "is_agent_env_key covers CLAUDE*, ANTIGRAVITY_*, AGY_*")
    t.eq(restart.agent_env_vars(env), ["AGY_TOKEN", "ANTIGRAVITY_AGENT", "CLAUDECODE", "CLAUDE_X"],
         "agent_env_vars returns sorted agent keys")
    from nfua_common import automation
    t.ok(automation.in_environ({"ANTIGRAVITY_AGENT": "1"}) and automation.in_environ({"AGY_X": "1"}),
         "automation.in_environ detects ANTIGRAVITY_* and AGY_* too")
    # a fake /proc: the donor must be a session program, right user/home/display, no agent vars
    proc = os.path.join(TMP, "proc")
    home = restart.real_home()

    def fake(pid, comm, env):
        d = os.path.join(proc, str(pid))
        os.makedirs(d)
        open(os.path.join(d, "comm"), "w").write(comm + "\n")
        open(os.path.join(d, "environ"), "wb").write(b"\0".join(("%s=%s" % kv).encode() for kv in env.items()) + b"\0")

    good = {"HOME": home, "DISPLAY": ":0", "XDG_RUNTIME_DIR": "/run/user/1", "__NV_X": "1", "_": "x"}
    fake(10, "bash", good)
    fake(11, "xfwm4", dict(good, CLAUDECODE="1"))
    fake(16, "xfwm4", dict(good, ANTIGRAVITY_AGENT="1"))
    fake(17, "xfsettingsd", dict(good, AGY_SESSION="1"))
    fake(12, "xfsettingsd", dict(good, DISPLAY=":7"))
    fake(13, "xfce4-session", dict(good, HOME="/other"))
    os.environ["CLAUDECODE"] = "1"
    t.eq(restart.session_env(proc=proc), (None, ""), "no donor: agent-started, hidden-screen and foreign ones are refused")
    fake(14, "xfwm4", dict(good, MARK="wm"))
    fake(15, "xfsettingsd", dict(good, MARK="settings"))
    env, donor = restart.session_env(proc=proc)
    t.ok(env and env.get("MARK") == "settings" and donor == "xfsettingsd (pid 15)" and "_" not in env
         and env.get("__NV_X") == "1", "donor order: xfce4-session, xfsettingsd, xfwm4; cleaned", (donor, env))
    saved = {k: os.environ.pop(k) for k in list(os.environ) if restart.is_agent_env_key(k)}
    os.environ["DISPLAY"] = ":5"
    env, donor = restart.session_env(proc=proc)
    t.eq(donor, "own environment", "an already clean environment is used as it is")
    del os.environ["DISPLAY"]
    os.environ.update(saved)
    cmd = restart.unit_command(["/usr/bin/python3", "/x/app.py", "--daemon"], "nfua-x", {"A": "1", "B": "2 3"},
                               restart_on_failure=True, description="X")
    t.eq(cmd, ["systemd-run", "--user", "--collect", "--quiet", "--unit=nfua-x", "--description=X",
               "-p", "KillMode=process", "-p", "Restart=on-failure", "-p", "RestartSec=1",
               "-p", "SuccessExitStatus=SIGTERM 143",
               "--setenv=A=1", "--setenv=B=2 3", "--", "/usr/bin/python3", "/x/app.py", "--daemon"],
         "the service command line")
    cmd = restart.unit_command(["/x"], "u", {"A": "1"}, scope=True)
    t.ok("--scope" in cmd and not any(c.startswith("--setenv") for c in cmd) and "KillMode=process" not in cmd,
         "the scope command line carries no environment and no service properties", cmd)
    # in this sandbox there is no user manager: detached fallback, with exactly the given environment
    out = os.path.join(TMP, "started.txt")
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"], "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"], "MARK": "m1"}
    t.eq(restart.have_user_manager(env), False, "(no user manager in the sandbox)")
    ok, detail = restart.start_unit(["/bin/sh", "-c", 'echo "$MARK ${CLAUDECODE:-none}" > %s' % out], "t-unit", env)
    t.ok(ok and detail == "detached", "start_unit falls back to a detached start", detail)
    restart.wait_until(lambda: os.path.exists(out) and open(out).read(), 3)
    t.eq(open(out).read().strip(), "m1 none", "the started program got the given environment only")
    t.eq(restart.start_unit(["/bin/true"], "t-unit", env, fallback=False), (False, "no systemd user manager"),
         "fallback=False reports the missing user manager")
    seen = []
    env2 = dict(env, XDG_RUNTIME_DIR=os.path.join(TMP, "fakerun"))
    os.makedirs(os.path.join(env2["XDG_RUNTIME_DIR"], "systemd"))
    open(os.path.join(env2["XDG_RUNTIME_DIR"], "systemd", "private"), "w").close()
    ok, detail = restart.start_unit(["/x"], "t-unit", env2, fixed=False,
                                    runner=lambda cmd, e: (seen.append(cmd), (True, "ran"))[1])
    t.ok(ok and seen and seen[0][4].startswith("--unit=t-unit-1"), "fixed=False gives a time-stamped unit name", seen)
    # restart(): never start while the old copy lives
    state = {"alive": True, "started": 0}
    ok, detail = restart.restart(["/bin/true"], "t-unit", quit=lambda: None, alive=lambda: state["alive"], env=env,
                                 quit_wait=0.3)
    t.ok(not ok and "did not quit" in detail, "restart refuses to start while the old copy is alive", detail)

    def quit():
        state["alive"] = False

    marker = os.path.join(TMP, "restarted.txt")
    ok, detail = restart.restart(["/bin/sh", "-c", "echo up > %s" % marker], "t-unit", quit=quit,
                                 alive=lambda: state["alive"], ready=lambda: os.path.exists(marker), env=env)
    t.ok(ok, "restart: quit, wait, start, wait until ready", detail)
    ok, detail = restart.restart(["/bin/true"], "t-unit", env=env, ready=lambda: False, ready_wait=0.3)
    t.ok(not ok and "not answering" in detail, "restart reports a copy that never answers", detail)


# ---------------------------------------------------------------------------- scale / theme / winstate
def test_scale():
    for text, want in (("2", 2.0), ("2;2", 2.0), ("HDMI-0=2;DP-1=1.5", 2.0), ("1.5", 1.5), ("", None), ("x", None)):
        t.eq(scale.from_qt_env({"QT_SCREEN_SCALE_FACTORS": text}), want, "Qt scale from %r" % text)
    t.eq(scale.desktop_scale({"QT_SCALE_FACTOR": "2"}, ask_xfconf=False), 2.0, "QT_SCALE_FACTOR counts too")
    t.eq(scale.desktop_scale({"GDK_SCALE": "2"}, ask_xfconf=False), 2.0, "GDK_SCALE is the next source")
    t.eq(scale.desktop_scale({}, ask_xfconf=False), 1.0, "nothing set -> 1")
    t.eq(scale.desktop_scale({"QT_SCALE_FACTOR": "9"}, ask_xfconf=False), 4.0, "clamped to 1..4")
    t.eq(scale.app_scale("nfua-calc", {"NFUA_CALC_SCALE": "3", "QT_SCALE_FACTOR": "2"}), 3.0, "$<APP>_SCALE wins")
    t.eq(scale.app_scale("nfua-calc", {"GDK_SCALE": "2"}, configured=1.5, ask_xfconf=False), 1.5, "then the config value")
    real = scale.from_xfconf
    asked = []
    scale.from_xfconf = lambda *a, **k: asked.append(1) or 3.0
    t.eq((scale.app_scale("nfua-calc", {}), asked), (1.0, []), "app_scale starts no program by default (0.1.1)")
    t.eq((scale.app_scale("nfua-calc", {}, ask_xfconf=True), asked), (3.0, [1]), "ask_xfconf=True asks xfconf")
    t.eq(scale.desktop_scale({}), 3.0, "desktop_scale still asks xfconf by default")
    scale.from_xfconf = real
    env = {"QT_SCREEN_SCALE_FACTORS": "2", "QT_SCALE_FACTOR": "2", "QT_AUTO_SCREEN_SCALE_FACTOR": "1"}
    t.eq(scale.qt_scaling_off("nfua-calc", env), 2.0, "qt_scaling_off returns the factor")
    shown = {k: v for k, v in env.items() if k != scale.SAVED}
    t.eq(shown, {"NFUA_CALC_SCALE": "2", "QT_ENABLE_HIGHDPI_SCALING": "0"}, "Qt's scale variables are gone, the factor is kept")
    # 0.1.3: what a started program gets
    start = {"QT_SCREEN_SCALE_FACTORS": "2", "QT_SCALE_FACTOR": "2", "QT_AUTO_SCREEN_SCALE_FACTOR": "1"}
    t.eq(scale.original_env(env), start, "original_env() gives back exactly the environment before qt_scaling_off")
    scale.qt_scaling_off("nfua-calc", env)                     # a second call must not forget the originals
    t.eq(scale.original_env(env), start, "also after a second qt_scaling_off")
    env2 = {"PATH": "/usr/bin", "QT_SCREEN_SCALE_FACTORS": "2", "QT_ENABLE_HIGHDPI_SCALING": "1", "NFUA_X_TEST": "1",
            "CLAUDECODE": "1", "DESKTOP_STARTUP_ID": "abc", "__GL_SYNC": "1"}
    scale.qt_scaling_off("nfua-x", env2)
    t.eq(scale.child_env(env2, drop_prefixes=("NFUA_X_",), extra={"A": "b"}),
         {"PATH": "/usr/bin", "QT_SCREEN_SCALE_FACTORS": "2", "QT_ENABLE_HIGHDPI_SCALING": "1", "__GL_SYNC": "1", "A": "b"},
         "child_env(): the session's Qt scaling back, the app's own / CLAUDE* / startup-id variables out")
    plain = {"PATH": "/usr/bin", "QT_SCREEN_SCALE_FACTORS": "2"}
    t.eq(scale.child_env(plain), plain, "child_env() of an app that never turned scaling off: unchanged")
    # the real thing: a process turns Qt scaling off, then starts programs
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "scale_child.py"), ROOT,
                        os.path.join(TMP, "launched.txt")], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"], "QT_SCREEN_SCALE_FACTORS": "2"})
    lines = dict(l.split(" ", 1) for l in r.stdout.strip().splitlines())
    t.ok(lines.get("leak") == "None 0 2 True", "(without child_env a started program inherits scaling off: the defect)", r.stdout + r.stderr[-300:])
    t.eq(lines.get("child"), "2 None None False", "with child_env() a started program gets the session's scaling")
    t.eq(lines.get("grand"), "2 None", "a process started the leaky way can still rebuild the session's environment")
    t.eq(open(os.path.join(TMP, "launched.txt")).read().strip(), "2 unset", "restart.launch() starts programs with child_env()")
    m = scale.Metrics(2)
    t.eq((m.px(34), m.px(0.2), m.quantize(27), scale.guess_from_screen(3840), scale.guess_from_screen(1920)),
         (68, 1, 26, 2.0, 1.0), "Metrics.px / quantize / screen guess")


def test_theme():
    t.eq(theme.DARK["accent"], "#0078d7", "accent")
    t.ok(all(v.startswith("#") and len(v) == 7 for v in list(theme.DARK.values()) + list(theme.LIGHT.values())),
         "every colour is #rrggbb")
    t.eq(set(theme.LIGHT), set(theme.DARK), "light and dark have the same roles")
    t.eq(theme.rgb("#0078d7"), (0, 120, 215), "rgb()")
    t.eq([theme.DARK[k] for k in ("dialog", "dialog_strip", "dialog_strip_line", "button_default_border", "field",
                                  "field_border", "list_border")],
         ["#202020", "#2b2b2b", "#3a3a3a", "#0078d7", "#191919", "#9b9b9b", "#767676"], "dialog roles (0.1.3)")
    t.eq((theme.DARK["button"], theme.DARK["button_border"], theme.METRICS["default_button_border"]),
         ("#333333", "#9b9b9b", 2), "dialog button face, border and default-button border width")
    qss = theme.style_sheet()
    t.ok("QMenu { background:#2b2b2b; color:#ffffff; border:1px solid #a0a0a0; padding:2px 0; }" in qss
         and "QMenu::item { padding:4px 34px 4px 32px; background:transparent; }" in qss
         and "QMenu::separator { height:1px; background:#808080; margin:3px 0 3px 30px; }" in qss,
         "menu style sheet equals the Explorer's", qss[:400])
    t.ok("QScrollBar:vertical { background:#171717; width:17px; margin:0; }" in qss
         and "QToolTip { background:#2b2b2b; color:#ffffff; border:1px solid #767676; padding:2px 4px; }" in qss
         and "QPushButton:default { border:2px solid #0078d7; }" in qss, "scroll bar, tooltip, button rules")
    t.ok("font-family" not in qss and "font-family:'Arial'" in theme.style_sheet(font="Arial"), "font only on request")
    t.ok("QMenu" not in theme.style_sheet(menus=False) and "#f2f2f2" not in theme.style_sheet(light=True)
         and "#8c8c8c" in theme.style_sheet(light=True), "parts can be left out; light set")


def test_winstate():
    S = [(0, 0, 1920, 1040), (1920, 0, 1920, 1080)]
    t.eq(winstate.parse([10, 20, 300, 200]), {"x": 10, "y": 20, "w": 300, "h": 200, "max": False}, "list form")
    t.eq(winstate.parse({"x": 1, "y": 2, "w": 3, "h": 4, "max": True})["max"], True, "dict form")
    for bad in (None, "x", [1, 2, 3], [1, 2, 0, 5], {"x": 1}, {"x": True, "y": 1, "w": 5, "h": 5}, [1, 2, "a", 4]):
        t.eq(winstate.parse(bad), None, "bad geometry %r is refused" % (bad,))
    t.eq(winstate.fit([100, 80, 900, 600], S), (100, 80, 900, 600), "a place on a screen is kept exactly")
    t.eq(winstate.fit([2500, 100, 900, 600], S), (2500, 100, 900, 600), "also on the second screen")
    t.eq(winstate.fit([1500, 900, 900, 600], S), (1500, 900, 900, 600), "hanging over the edge is the user's choice")
    t.eq(winstate.fit([5000, 100, 900, 600], S), (2940, 100, 900, 600), "off to the right: back inside the nearest screen")
    t.eq(winstate.fit([-3000, -500, 900, 600], S), (0, 0, 900, 600), "off to the top left")
    t.eq(winstate.fit([2500, 100, 900, 600], S[:1]), (1020, 100, 900, 600), "second screen gone: onto the first")
    t.eq(winstate.fit([0, 0, 5000, 3000], S[:1]), (0, 0, 5000, 3000), "an on-screen grip keeps even a huge window")
    t.eq(winstate.fit([9000, 0, 5000, 3000], S[:1]), (0, 0, 1920, 1040), "off-screen and too large: shrunk to the screen")
    t.eq(winstate.fit([100, 80, 50, 40], S, min_size=(240, 320)), (100, 80, 240, 320), "minimum size applies")
    t.eq(winstate.fit(None, S, default=(900, 600)), (510, 220, 900, 600), "no stored place: centred default")
    t.eq(winstate.fit(None, S), None, "no stored place, no default -> None")
    t.eq(winstate.pack(1.0, 2, 3, 4, 1), {"x": 1, "y": 2, "w": 3, "h": 4, "max": True}, "pack()")


# ---------------------------------------------------------------------------- installer
def test_installer():
    home = os.environ["HOME"]
    here = os.path.join(TMP, "proj")
    os.makedirs(here)
    old_bin = os.path.join(home, ".local", "bin", "tapp")
    os.makedirs(os.path.dirname(old_bin), exist_ok=True)
    with open(old_bin, "w") as f:
        f.write("#!/bin/sh\necho old\n")
    os.chmod(old_bin, 0o750)
    os.makedirs(os.path.join(home, ".config", "autostart"))
    os.symlink("/nonexistent/x", os.path.join(home, ".config", "autostart", "tapp.desktop"))

    def tree():
        out = {}
        for base, dirs, files in os.walk(home):
            for f in files:
                if f in ("mimeinfo.cache", "icon-theme.cache"):      # made by the refresh commands
                    continue
                p = os.path.join(base, f)
                out[p] = ("link", os.readlink(p)) if os.path.islink(p) else (open(p, "rb").read(), os.stat(p).st_mode & 0o777)
        return out

    before = tree()
    ins = installer.Installer("tapp", here=here, fence=TMP, quiet=True)
    ins.launcher("tapp", ["/usr/bin/python3", here + "/run it.py"])
    ins.desktop_entry("tapp", Name="T App", Exec=ins.bin("tapp"), Icon="tapp", Categories=["Utility", "X"],
                      actions={"prog": {"Name": "Programmer", "Exec": ins.bin("tapp") + " --mode programmer"}})
    ins.autostart("tapp", Name="T App", Exec="/usr/bin/python3 %s/run.py --daemon" % here)
    ins.icon_bytes("tapp", 48, b"\x89PNG fake \xff\xfe")
    ins.finish()
    t.eq(open(old_bin).read(), "#!/bin/sh\nexec /usr/bin/python3 '%s/run it.py' \"$@\"\n" % here, "launcher text (quoted)")
    t.ok(os.access(old_bin, os.X_OK), "launcher is executable")
    r = subprocess.run(["/bin/sh", "-n", old_bin])
    t.eq(r.returncode, 0, "launcher is valid sh")
    d = open(ins.applications("tapp")).read()
    t.ok(d.startswith("[Desktop Entry]\nType=Application\nName=T App\n") and "Categories=Utility;X;\n" in d
         and "Actions=prog;\n" in d and "[Desktop Action prog]\nName=Programmer\n" in d, ".desktop text", d)
    a = open(ins.autostart_path("tapp")).read()
    t.ok("NoDisplay=true\n" in a and "StartupNotify=false\n" in a and "OnlyShowIn=XFCE;\n" in a
         and "Exec=/usr/bin/python3 " in a and "X-KDE" not in a and not os.path.islink(ins.autostart_path("tapp")),
         "autostart text has the house keys", a)
    t.eq(sorted(s for _p, s in ins.status()), ["installed"] * 4, "status: all installed")
    # a second install must not forget the originals
    ins2 = installer.Installer("tapp", here=here, fence=TMP, quiet=True)
    ins2.launcher("tapp", ["/usr/bin/python3", here + "/run.py"])
    ins2.finish()
    ins3 = installer.Installer("tapp", here=here, fence=TMP, quiet=True)
    t.ok(ins3.undo(), "undo reports success")
    t.eq(tree(), before, "undo after two installs restores every file exactly (text, mode, link, absent)")
    # a file the user changed since is left alone
    ins = installer.Installer("tapp", here=here, fence=TMP, quiet=True)
    ins.launcher("tapp", ["/x"])
    ins.desktop_entry("tapp", Name="T")
    with open(ins.applications("tapp"), "a") as f:
        f.write("X-User=1\n")
    ins = installer.Installer("tapp", here=here, fence=TMP, quiet=True)
    import contextlib, io
    with contextlib.redirect_stderr(io.StringIO()) as e:
        ok = ins.undo()
    t.ok(not ok and "changed since the install" in e.getvalue() and os.path.exists(ins.applications("tapp"))
         and open(old_bin).read() == "#!/bin/sh\necho old\n", "undo leaves a file the user changed and says so", e.getvalue())
    t.eq([s for _p, s in installer.Installer("tapp", fence=TMP, quiet=True).status()], ["changed"], "status: changed")
    # fence
    os.environ["XDG_DATA_HOME"] = "/tmp/elsewhere-nfua_common"
    t.raises(SystemExit, lambda: installer.Installer("tapp", fence=TMP, quiet=True).desktop_entry("tapp", Name="T"),
             "the fence refuses a write outside it")
    os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
    t.eq([installer.exit_code(v) for v in (None, True, False, 0, 1, 3)], [0, 0, 1, 0, 1, 3],
         "exit_code(): True and None are success (0.1.3)")
    t.eq(installer.main_flags(["--undo"], lambda: 0, lambda: True), 0, "main_flags: `return ins.undo()` (True) exits 0")
    t.eq(installer.main_flags(["--undo"], lambda: 0, lambda: False), 1, "main_flags: False exits 1")
    # Xfce hotkey with exact undo, against a stand-in xfconf-query
    fake = os.path.join(TMP, "fakebin")
    os.makedirs(fake)
    store = os.path.join(TMP, "xfconf.json")
    with open(os.path.join(fake, "xfconf-query"), "w") as f:
        f.write("""#!/usr/bin/python3
import json, sys
a = sys.argv[1:]
try: d = json.load(open(%r))
except OSError: d = {}
p = a[a.index("-p") + 1]
if "-r" in a: d.pop(p, None)
elif "-s" in a: d[p] = a[a.index("-s") + 1]
else:
    if p not in d: sys.exit(1)
    print(d[p]); sys.exit(0)
json.dump(d, open(%r, "w"))
""" % (store, store))
    os.chmod(os.path.join(fake, "xfconf-query"), 0o755)
    old_path = os.environ["PATH"]
    os.environ["PATH"] = fake + ":" + old_path
    P = "/commands/custom/<Super>r"
    json.dump({P: "xfce4-appfinder -c", P + "/startup-notify": "true", "/commands/custom/<Alt>F2": "x"}, open(store, "w"))
    before_keys = json.load(open(store))
    ins = installer.Installer("hk", fence=TMP, quiet=True)
    ins.xfce_hotkey("<Super>r", "/home/x/.local/bin/nfua-run")
    ins.xfce_hotkey("<Super>e", "/home/x/.local/bin/exp", startup_notify=True)
    now = json.load(open(store))
    t.eq((now[P], now[P + "/startup-notify"], now["/commands/custom/<Super>e"], now["/commands/custom/<Super>e/startup-notify"]),
         ("/home/x/.local/bin/nfua-run", "false", "/home/x/.local/bin/exp", "true"), "xfce_hotkey sets the command and the flag")
    installer.Installer("hk", fence=TMP, quiet=True).xfce_hotkey("<Super>r", "/other/path")      # a second install
    t.eq([s for _p, s, _c in installer.Installer("hk", fence=TMP, quiet=True).hotkey_status()], ["installed", "installed"],
         "hotkey_status()")
    t.ok(installer.Installer("hk", fence=TMP, quiet=True).undo(), "undo of hotkeys reports success")
    t.eq(json.load(open(store)), before_keys, "undo puts back the old command and flag, and removes a key that was free")
    ins = installer.Installer("hk", fence=TMP, quiet=True)
    ins.xfce_hotkey("<Super>r", "/mine")
    d = json.load(open(store)); d[P] = "/someone/else"; json.dump(d, open(store, "w"))
    with contextlib.redirect_stderr(io.StringIO()) as e:
        ok = installer.Installer("hk", fence=TMP, quiet=True).undo()
    t.ok(not ok and "left as it is" in e.getvalue() and json.load(open(store))[P] == "/someone/else",
         "a hotkey someone re-bound since is left alone and reported", e.getvalue())
    os.environ["PATH"] = old_path
    t.eq(installer.main_flags(["--bogus"], lambda: 0, lambda: 0), 2, "unknown installer flag: exit 2")
    t.eq(installer.main_flags(["--undo"], lambda: 1, lambda: 0), 0, "--undo runs undo")


def test_fmt():
    """0.1.4 texts with numbers = en_US (pinned through the environment, no file read)."""
    import locale
    os.environ["NFUA_SHELL_REGION"] = "en_US"
    for name in ("uk_UA.UTF-8", "de_DE.UTF-8"):          # the helpers must not follow the PROCESS locale
        try:
            locale.setlocale(locale.LC_ALL, name)
            break
        except locale.Error:
            name = None
    t.ok(True, "(process locale for this test: %s)" % (name or "C: no comma-decimal locale installed"))
    t.eq([fmt.num(1234567), fmt.num(1053.8), fmt.num(4, 2), fmt.num(2.0), fmt.num(-1234567.891, 1), fmt.num(0.1 + 0.2)],
         ["1,234,567", "1,053.8", "4.00", "2", "-1,234,567.9", "0.3"], "num(): decimal point, comma thousands")
    t.eq([fmt.num(1234.5, group=False), fmt.num(None), fmt.num(True), fmt.num(-0.001), fmt.num(-0.001, 2),
          fmt.num(12345678901234567890), fmt.num(float("inf")), fmt.num("x")],
         ["1234.5", "", "1", "0", "0.00", "12,345,678,901,234,567,890", "inf", "x"], "num(): edges")
    t.eq([fmt.size(n) for n in (0, 1023, 1024, 1536, 10240, 102400, 999 * 1024, 1000 * 1024, 1213486160,
                                662 * 2 ** 30, 16095389941, 1500 * 2 ** 50, -2048, None)],
         ["0 bytes", "1023 bytes", "1.00 KB", "1.50 KB", "10.0 KB", "100 KB", "999 KB", "0.97 MB", "1.13 GB",
          "662 GB", "14.9 GB", "1,500 PB", "-2.00 KB", ""], "size(): three digits, cut off, unit change at 1,000")
    t.eq(fmt.size(2 ** 30 - 1), "0.99 GB", "size() never rounds up")
    t.eq([fmt.size_kb(0), fmt.size_kb(1), fmt.size_kb(1263616), fmt.size_kb(None), fmt.byte_count(1263616)],
         ["0 KB", "1 KB", "1,234 KB", "", "1,263,616 bytes"], "size_kb() rounds up, byte_count()")
    t.eq([fmt.rate(512), fmt.rate(1536000), fmt.rate(None)], ["512 bytes/s", "1.46 MB/s", ""], "rate() in bytes")
    t.eq([fmt.rate(v, bits=True) for v in (0, 1062.5, 12500, 125000, 13e6, 124.99e6, 125e6)],
         ["0 Kbps", "8.5 Kbps", "100 Kbps", "1.0 Mbps", "104 Mbps", "1.0 Gbps", "1.0 Gbps"], "rate() in bits")
    t.eq([fmt.percent(45.2), fmt.percent(0.452, 1, ratio=True), fmt.percent(100), fmt.percent(None)],
         ["45%", "45.2%", "100%", ""], "percent()")
    t.eq(locale.setlocale(locale.LC_NUMERIC).partition(".")[0], (name or "C").partition(".")[0],
         "the process locale is left as the app set it")
    locale.setlocale(locale.LC_ALL, "C")
    t.eq(fmt.region()["pinned"], True, "region(): pinned by $NFUA_SHELL_REGION")


def test_fmt_region():
    """The region file (a private one), other formats, dates, following a change."""
    import datetime
    import locale
    NB = " "
    saved = {k: os.environ.get(k) for k in ("NFUA_SHELL_REGION", "NFUA_SHELL_REGION_FILE", "XDG_CONFIG_HOME",
                                             "LC_ALL", "LC_NUMERIC", "LC_TIME", "LANG", "PATH")}
    os.environ["NFUA_SHELL_REGION"] = ""                 # no pin: the file decides
    os.environ.pop("NFUA_SHELL_REGION_FILE", None)
    os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "regioncfg")
    f = fmt.region_file()
    from nfua_common import paths
    t.eq(f, paths.shell_file("region.json"), "region_file() is the shell-wide file (nfua_common.paths)")
    t.ok(f.startswith(os.path.join(TMP, "regioncfg") + "/"), "region_file() is in the config folder", f)
    t.ok(not f.startswith(os.path.join(restart.real_home(), ".config")), "(the real region file is out of reach)")
    have = set(fmt.locales())
    t.ok({"en_US", "uk_UA", "en_GB"} <= have, "locales(): the installed names, without encoding", sorted(have))
    # ---- no file = system
    os.environ.pop("LC_ALL", None)
    os.environ.update(LC_NUMERIC="uk_UA.UTF-8", LC_TIME="en_GB.UTF-8", LANG="en_US.UTF-8")
    r = fmt.region()
    t.eq((r["numbers"], r["dates"], r["settings"], r["pinned"]),
         ("uk_UA", "en_GB", {"numbers": "system", "dates": "system", "clock": "system", "week_start": "system"}, False), "no file: the session's LC_NUMERIC / LC_TIME")
    t.eq(fmt.num(1234567.5), "1" + NB + "234" + NB + "567,5", "uk_UA numbers: decimal comma, no-break space groups")
    os.environ["LC_NUMERIC"] = "en_US.UTF-8"
    t.eq(fmt.num(1234567.5), "1,234,567.5", "'system' follows a change of the environment in this process")
    os.environ["LC_ALL"] = "uk_UA.UTF-8"
    t.eq((fmt.region()["numbers"], fmt.region()["dates"]), ("uk_UA", "uk_UA"), "LC_ALL wins over LC_NUMERIC / LC_TIME")
    os.environ.pop("LC_ALL")
    # ---- the file
    os.makedirs(os.path.dirname(f))
    with open(f, "w") as fh:
        json.dump({"numbers": "en_US", "dates": "system", "comment": "kept"}, fh)
    t.eq((fmt.region()["numbers"], fmt.region()["dates"], fmt.num(1234.5)), ("en_US", "en_GB", "1,234.5"),
         "a new file is read at the next call")
    when = time.mktime((2026, 11, 5, 14, 5, 9, 0, 0, -1))
    t.eq([fmt.date(when), fmt.date(when, long=True), fmt.time(when), fmt.time(when, long=True), fmt.datetime(when),
          fmt.datetime(when, long=True)],
         ["05/11/2026", "5 November 2026", "14:05", "14:05:09", "05/11/2026 14:05", "5 November 2026 14:05:09"],
         "en_GB dates and times (dates = system = LC_TIME)")
    r = fmt.set_region(numbers="uk_UA", dates="en_US")
    t.eq((r["numbers"], r["dates"], json.load(open(f))), ("uk_UA", "en_US", {"numbers": "uk_UA", "dates": "en_US", "comment": "kept"}),
         "set_region() writes both and keeps unknown keys")
    t.eq([fmt.num(4, 2), fmt.size(1213486160), fmt.size_kb(1263616), fmt.byte_count(1263616), fmt.percent(45.25, 1),
          fmt.rate(1062.5, bits=True), fmt.num(1234.5, group=False), fmt.num(999), fmt.num(-1234)],
         ["4,00", "1,13 GB", "1" + NB + "234 KB", "1" + NB + "263" + NB + "616 bytes", "45,2%", "8,5 Kbps", "1234,5", "999",
          "-1" + NB + "234"], "every number helper follows the setting")
    t.eq([fmt.date(when), fmt.date(when, long=True), fmt.time(when), fmt.time(when, long=True), fmt.datetime(when)],
         ["11/05/2026", "Thursday, November 5, 2026", "2:05 PM", "2:05:09 PM", "11/05/2026 2:05 PM"], "en_US dates and times")
    t.eq([fmt.time(time.mktime((2026, 1, 1, h, 0, 0, 0, 0, -1))) for h in (0, 11, 12, 23)],
         ["12:00 AM", "11:00 AM", "12:00 PM", "11:00 PM"], "12-hour clock edges")
    fmt.set_region(dates="uk_UA")
    t.eq(json.load(open(f))["numbers"], "uk_UA", "set_region(dates=...) leaves numbers alone")
    t.eq([fmt.date(when), fmt.date(when, long=True), fmt.time(when), fmt.datetime(when, long=True), fmt.first_weekday()],
         ["05.11.2026", "5 листопада 2026 р.", "14:05", "5 листопада 2026 р. 14:05:09", 0], "uk_UA dates, week starts on Monday")
    t.eq([fmt.strftime("%A %a %B %OB %b %-d %e|%y %H %I %p %j %%", when)],
         ["четвер чт листопада листопад лис 5  5|26 14 02  309 %"], "strftime() with the region's names")
    d = datetime.datetime(2026, 11, 5, 14, 5, 9)
    t.eq([fmt.datetime(d), fmt.date(datetime.date(2026, 11, 5)), fmt.date(time.localtime(when)), bool(fmt.date())],
         ["05.11.2026 14:05", "05.11.2026", "05.11.2026", True], "times as datetime, date, struct_time, None")
    t.eq(fmt.Region("en_US", "en_US").first_weekday, 6, "en_US: week starts on Sunday")
    t.eq((fmt.Region("en_IN", "en_IN").num(1234567.5) if "en_IN" in have else "12,34,567.5"), "12,34,567.5",
         "grouping sizes come from the locale (en_IN: 3 then 2)")
    t.eq([fmt.Region("C", "C").num(1234567.5), fmt.Region("en_GB", "uk_UA").num(1234.5)], ["1234567.5", "1,234.5"],
         "Region(numbers, dates): a fixed format, C has no grouping")
    t.raises(ValueError, lambda: fmt.set_region(numbers="zz_ZZ"), "set_region() refuses a locale that is not installed")
    t.eq(json.load(open(f))["numbers"], "uk_UA", "...and writes nothing")
    # ---- outside changes, bad content
    time.sleep(0.01)
    with open(f + ".new", "w") as fh:
        json.dump({"numbers": "en_GB", "dates": "zz_ZZ"}, fh)
    os.replace(f + ".new", f)
    r = fmt.region()
    t.eq((r["numbers"], r["dates"], r["settings"]["dates"], fmt.num(1234.5)), ("en_GB", "en_GB", "zz_ZZ", "1,234.5"),
         "another program's write is seen; an unknown name falls back to the session's")
    with open(f, "w") as fh:
        fh.write("{ broken")
    t.eq(fmt.region()["settings"], {"numbers": "system", "dates": "system", "clock": "system", "week_start": "system"}, "an unreadable file counts as 'system'")
    with open(f, "w") as fh:
        json.dump({"numbers": 5, "dates": ""}, fh)
    t.eq(fmt.region()["settings"], {"numbers": "system", "dates": "system", "clock": "system", "week_start": "system"}, "values that are not names count as 'system'")
    os.environ["NFUA_SHELL_REGION_FILE"] = os.path.join(TMP, "other-region.json")
    with open(os.environ["NFUA_SHELL_REGION_FILE"], "w") as fh:
        json.dump({"numbers": "uk_UA"}, fh)
    t.eq((fmt.region()["numbers"], fmt.region()["file"]), ("uk_UA", os.environ["NFUA_SHELL_REGION_FILE"]),
         "$NFUA_SHELL_REGION_FILE names another file")
    os.environ["NFUA_SHELL_REGION"] = "en_US:uk_UA"
    t.eq((fmt.num(1234.5), fmt.date(when), fmt.region()["pinned"]), ("1,234.5", "05.11.2026", True),
         "$NFUA_SHELL_REGION pins numbers:dates over any file")
    os.environ["NFUA_SHELL_REGION"] = ""
    t.eq(fmt.num(1234.5), "1" + NB + "234,5", "...and the file counts again when the pin is gone")
    t.eq(locale.setlocale(locale.LC_NUMERIC), "C", "setlocale was never called for any of this")
    # ---- change notice on the GLib loop (the taskbar's)
    os.environ.pop("NFUA_SHELL_REGION_FILE")
    try:
        import gi
        gi.require_version("GLib", "2.0")
        from gi.repository import GLib
    except (ImportError, ValueError):
        GLib = None
    if GLib is not None:
        calls = []
        off = fmt.on_change(lambda: calls.append(fmt.region()["numbers"]))
        loop = GLib.MainLoop()
        GLib.timeout_add(100, lambda: fmt.set_region(numbers="en_GB") and False)
        GLib.timeout_add(900, loop.quit)
        loop.run()
        t.eq(calls, ["en_GB"], "on_change() calls back once after a change (GLib loop)")
        off()
        t.ok(fmt._watch["impl"] is None, "the watcher is gone when the last callback is removed")
        GLib.timeout_add(100, lambda: fmt.set_region(numbers="en_US") and False)
        GLib.timeout_add(500, loop.quit)
        loop.run()
        t.eq(calls, ["en_GB"], "a removed callback is not called")
    # ---- the `locale` program cannot be run: the built-in table
    fmt._cache.update(installed=None, data={}, sig=False, region=None)
    os.environ["PATH"] = os.path.join(TMP, "nothing-here")
    b = fmt.Region("uk_UA", "en_US")
    t.eq([b.num(1234.5), b.date(when), b.time(when), fmt.Region("en_GB", "en_GB").date(when, True),
          fmt.Region("xx_XX", "xx_XX").numbers],
         ["1" + NB + "234,5", "11/05/2026", "2:05 PM", "5 November 2026", "en_US"],
         "without the `locale` program: built-in data for en_US, en_GB, uk_UA; an unknown name = the session's")
    os.environ.update(LC_NUMERIC="xx_XX.UTF-8")
    t.eq(fmt.Region("yy_YY", "system").numbers, "C", "...and C when the session's is unknown too")
    fmt._cache.update(installed=None, data={}, sig=False, region=None)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_theme_metrics():
    old = ("QToolTip { background:#2b2b2b; color:#ffffff; border:1px solid #767676; padding:2px 4px; }\n"
           "QMenu { background:#2b2b2b; color:#ffffff; border:1px solid #a0a0a0; padding:2px 0; }\n"
           "QMenu::item { padding:4px 34px 4px 32px; background:transparent; }\n"
           "QMenu::item:selected { background:#414141; }\n"
           "QMenu::item:disabled { color:#6d6d6d; }\n"
           "QMenu::separator { height:1px; background:#808080; margin:3px 0 3px 30px; }\n"
           "QMenu::icon { padding-left:8px; }\n"
           "QMenu::indicator { width:14px; height:14px; left:9px; }\n"
           "QMenu::right-arrow { margin-right:8px; }\n")
    t.eq(theme.style_sheet(scrollbars=False, buttons=False), old, "the default style sheet text is the 0.1.3 one")
    import hashlib
    t.eq([hashlib.sha1(theme.style_sheet(**kw).encode()).hexdigest()[:12]
          for kw in ({}, {"font": "Arial"}, {"light": True}, {"metrics": {"scrollbar": 34}})],
         ["82adf6981f71", "1d8be319f32e", "3765870c69aa", "e7a7015cc6fd"], "...for every 0.1.3 way of calling it")
    m = theme.scaled(2)
    t.eq((m["scrollbar"], m["border"], m["menu_row_pad"], m["menu_separator_margin"], m["menu_indicator"]),
         (34, 2, (8, 68, 8, 64), (6, 0, 6, 60), 28), "scaled(2): every length doubled, 0 stays 0")
    t.eq((theme.scaled(1.25)["border"], theme.scaled(1.5)["scrollbar"], theme.scaled(2, {"scrollbar": 10})["scrollbar"]),
         (1, 26, 20), "scaled(): whole pixels, never 0; own values are scaled too")
    b = theme.style_sheet(scale=2, font="Arial", font_px=12)
    import re
    t.eq(sorted(set(re.findall(r"\b(\d+)px", b)) - {"24", "2", "4", "8", "68", "64", "6", "60", "16", "28", "18", "34",
                                                     "48", "32", "104", "30"}), [],
         "style_sheet(scale=2): no length is left at its unscaled value", b)
    t.ok("border:2px solid #a0a0a0" in b and "QMenu::indicator { width:28px; height:28px; left:18px; }" in b
         and "font-size:24px" in b and "QPushButton:default { border:4px" in b, "...menu border, indicator, font, default button")
    t.ok("border:1px" in theme.menu_qss(theme.DARK, {"menu_row_pad": (1, 2, 3, 4), "menu_separator_margin": (0, 0, 0, 0)}),
         "a caller's own metrics dict without the new names still works")


def test_offscreen_models():
    from nfua_common.testing import offscreen
    base = {"DISPLAY": ":0", "QT_QPA_PLATFORM": "xcb", "QT_SCREEN_SCALE_FACTORS": "2", "CLAUDECODE": "1"}
    a = dict(base); offscreen.setup(app="nfua-x", sandbox=False, env=a)
    t.eq((a.get("QT_SCALE_FACTOR"), a.get("QT_ENABLE_HIGHDPI_SCALING"), a.get("NFUA_X_SCALE"), a["QT_QPA_PLATFORM"],
          "DISPLAY" in a), ("2", None, None, "offscreen", False), "offscreen.setup() model A: Qt scales by 2")
    b = dict(base, QT_SCALE_FACTOR="2"); offscreen.setup(app="nfua-x", sandbox=False, env=b, model="B")
    t.eq((b.get("QT_SCALE_FACTOR"), b.get("QT_ENABLE_HIGHDPI_SCALING"), b.get("NFUA_X_SCALE")), (None, "0", "2"),
         "offscreen.setup(model='B'): Qt at 1:1, the factor in $<APP>_SCALE")
    t.eq(scale.app_scale("nfua-x", env=b), 2.0, "...which scale.app_scale() reads")
    c = dict(base, NFUA_X_SCALE="3"); offscreen.setup(app="nfua-x", sandbox=False, env=c, model="B", scale=None)
    t.eq((c.get("NFUA_X_SCALE"), c.get("QT_ENABLE_HIGHDPI_SCALING")), (None, "0"), "model B with scale=None: unscaled")
    d = dict(base); offscreen.setup(app="nfua-x", sandbox=False, env=d, scale=None)
    t.eq((d.get("QT_SCALE_FACTOR"), d.get("NFUA_X_SCALE")), (None, None), "the 0.1.3 way (scale=None) is unchanged")
    t.raises(ValueError, lambda: offscreen.setup(sandbox=False, env=dict(base), model="B"), "model B without app= is refused")
    t.raises(ValueError, lambda: offscreen.setup(app="x", sandbox=False, env=dict(base), model="C"), "an unknown model is refused")


def test_instance_016():
    """0.1.6: names that are not UTF-8, PING, busy vs hung."""
    path = os.path.join(TMP, "run", "b.sock")
    seen = []

    def handler(line, pid):
        seen.append(line)
        if line.startswith("SLOW"):
            time.sleep(1.2)
            return "OK slow"
        if line == "EMPTY":
            return ""
        if line.startswith("ECHO\t"):
            return line[5:]
        return "OK " + line if line != "PING" else None

    srv = instance.SelectLineServer(path, handler)
    t.ok(srv.listen(), "(server listens)")
    th = srv.start_thread()
    raw = b"/tmp/caf\xe9 \xff\xfe.jpg"                      # Latin-1 bytes: not valid UTF-8
    name = os.fsdecode(raw)
    r = instance.ask(path, "ECHO\t" + name)
    t.eq(seen[-1], "ECHO\t" + name, "a file name that is not UTF-8 reaches the handler unchanged")
    t.eq((r, os.fsencode(r)), (name, raw), "...and comes back unchanged in the reply (same bytes)")
    t.eq(instance.ask(path, "ECHO\tпривіт ✓"), "привіт ✓", "ordinary UTF-8 is untouched")
    t.eq(instance.ask(path, "PING"), "PONG", "a server whose handler has no PING answer says PONG")
    t.eq(instance.deliver(path, "HELLO"), "OK HELLO", "deliver(): a free copy answers the request itself")
    t.ok(not isinstance(instance.deliver(path, "HELLO"), instance.Late), "...not marked Late")
    # busy: the request is taken, answered too late for the first try, and must not be sent twice
    del seen[:]
    t0 = time.monotonic()
    r = instance.deliver(path, "SLOW 1", wait=6, timeout=0.3)
    t.ok(isinstance(r, instance.Late) and r == "PONG" and 1.0 < time.monotonic() - t0 < 4, "deliver(): a busy copy -> Late('PONG') once it is free",
         (r, time.monotonic() - t0))
    time.sleep(0.3)
    t.eq([s for s in seen if s.startswith("SLOW")], ["SLOW 1"], "the request was sent exactly once")
    t.ok(set(seen) <= {"SLOW 1", "PING"} and "PING" in seen, "only PING followed it", seen)
    del seen[:]
    r = instance.hand_over(path, "SLOW 2", wait=6, timeout=0.3)
    time.sleep(0.3)
    t.ok(isinstance(r, instance.Late) and bool(r) and [s for s in seen if s.startswith("SLOW")] == ["SLOW 2"],
         "hand_over(): a busy copy gets the request once too, the result is true", (r, seen))
    t.eq(instance.hand_over(path, "HELLO", ok=lambda r: r.startswith("OK")), "OK HELLO", "hand_over(): a direct answer as before")
    del seen[:]
    t.eq(instance.deliver(path, "EMPTY", wait=3, timeout=0.5), "PONG", "an empty answer counts as taken: PING confirms the copy is alive")
    t.eq(seen.count("EMPTY"), 1, "...and it is not sent again")
    srv.stop(); th.join(3)
    # hung: a listener that never reads
    hung = os.path.join(TMP, "run", "hung.sock")
    ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ls.bind(hung); ls.listen(8)
    t0 = time.monotonic()
    r = instance.deliver(hung, "OPEN x", wait=1.2, timeout=0.3)
    t.ok(r == "" and 1.0 < time.monotonic() - t0 < 3, "deliver(): a copy that never answers -> '' after the limit", (r, time.monotonic() - t0))
    t.eq(instance.hand_over(hung, "OPEN x", wait=0.8, timeout=0.3), None, "hand_over(): the same case -> None, as before")
    got = b""
    while True:
        c, _a = ls.accept()
        c.settimeout(0.3)
        try:
            data = c.recv(100)
        except OSError:
            data = b""
        c.close()
        got += data
        ls.settimeout(0.2)
        try:
            ls.getsockname()
            r2, _w, _x = __import__("select").select([ls], [], [], 0.2)
        except OSError:
            r2 = []
        if not r2:
            break
    ls.close()
    t.eq(got.count(b"OPEN x"), 2, "the hung copy holds each request once (one from deliver, one from hand_over)", got)
    t.eq(instance.deliver(os.path.join(TMP, "run", "nobody.sock"), "X", wait=0.3), None, "deliver(): nobody there -> None")
    t0 = time.monotonic()
    t.eq(instance.deliver(os.path.join(TMP, "run", "nobody.sock"), "X", wait=5, starting=False), None,
         "deliver(starting=False): no waiting for a copy that is not there")
    t.ok(time.monotonic() - t0 < 1, "...at once")
    t.eq(instance.hung_text("nfua-x"), "nfua-x is running but did not answer within 10 seconds", "hung_text()")


def test_cli_setmany():
    keys = {"zoom": cli.Int(100, 10, 400, "zoom"), "wrap": cli.Bool(False, "wrap"), "mode": cli.Word("a", ("a", "B"), "mode")}
    cfg = os.path.join(TMP, "many.json")
    with open(cfg, "w") as f:
        json.dump({"zoom": 150, "other": 1}, f)

    def run(*args, **kw):
        out, err = io.StringIO(), io.StringIO()
        rc = cli.run_hooks(list(args), "app", keys, kw.pop("sock", None), cfg, out=out, err=err, **kw)
        return rc, out.getvalue().strip(), err.getvalue().strip()

    rc, out, err = run("--set", "zoom=200", "wrap=on", "mode=b")
    t.eq((rc, json.loads(out), json.load(open(cfg))), (0, {"zoom": 200, "wrap": True, "mode": "B"},
         {"zoom": 200, "other": 1, "wrap": True, "mode": "B"}), "--set K=V K=V K=V: all written, other keys kept, one JSON object out")
    before = open(cfg).read()
    rc, out, err = run("--set", "zoom=250", "wrap=maybe", "nope=1")
    t.ok(rc == 1 and "wrap" in err and "nope" in err and "nothing was changed" in err and open(cfg).read() == before,
         "one bad value: exit 1, every wrong key named, nothing written", (rc, err))
    t.eq(run("--set", "zoom=1", "zoom=2")[0], 2, "the same key twice: usage error")
    t.eq(run("--set", "zoom=1", "wrap")[0], 2, "a mix of K=V and a bare word: usage error")
    rc, out, err = run("--set", "zoom", "300")
    t.eq((rc, out), (0, "300"), "--set KEY VALUE works as before")
    t.eq(run("--set", "zoom=310")[:2], (0, "310"), "--set KEY=VALUE works as before")
    calls = []
    rc, out, err = run("--set", "zoom=120", "wrap=off", write_many=lambda d: calls.append(d))
    t.eq((rc, calls), (0, [{"zoom": 120, "wrap": False}]), "write_many() gets all values in one call")
    calls = []
    rc, out, err = run("--set", "zoom=120", "wrap=off", write=lambda k, v: calls.append((k, v)))
    t.eq(calls, [("zoom", 120), ("wrap", False)], "without write_many, write() is called per key after all were checked")
    # the running app
    state = {"zoom": 100, "wrap": False, "mode": "a"}
    applied = []

    def handler(line, pid):
        return cli.serve_hook(line, keys, lambda: state, lambda k, v: (applied.append((k, v)), state.__setitem__(k, v)))

    path = os.path.join(TMP, "run", "many.sock")
    srv = instance.SelectLineServer(path, handler)
    srv.listen(); th = srv.start_thread()
    rc, out, err = run("--set", "zoom=180", "mode=B", sock=path)
    t.eq((rc, json.loads(out), applied, state["zoom"]), (0, {"zoom": 180, "mode": "B"}, [("zoom", 180), ("mode", "B")], 180),
         "running app: one SETMANY line, apply() per key, values in force come back")
    del applied[:]
    r = instance.ask(path, 'SETMANY {"zoom": "190", "wrap": "what"}')
    t.ok(r.startswith("ERR") and "wrap" in r and applied == [] and state["zoom"] == 180, "SETMANY with one bad value changes nothing", r)
    t.ok(instance.ask(path, "SETMANY []").startswith("ERR usage"), "SETMANY needs an object")
    srv.stop(); th.join(3)
    many = []
    r = cli.serve_hook('SETMANY {"zoom": 130, "wrap": true}', keys, lambda: state, None, apply_many=lambda d: (many.append(dict(d)), state.update(d)))
    t.eq((many, r), ([{"zoom": 130, "wrap": True}], 'OK {"zoom": 130, "wrap": true}'), "apply_many() gets all values in one call")


def test_keys_refuse():
    from nfua_common.testing import keys
    for env, why in (({"DISPLAY": ":0", "NFUA_HIDDEN_DISPLAY": ":0"}, "the real desktop, even when named as the harness's"),
                     ({"DISPLAY": ":0.0"}, "the real desktop"), ({}, "no display"),
                     ({"DISPLAY": ":99"}, "a display without the harness marker"),
                     ({"DISPLAY": ":98", "NFUA_HIDDEN_DISPLAY": ":97"}, "a display that is not the harness's own"),
                     ({"DISPLAY": ":4242", "NFUA_HIDDEN_DISPLAY": ":4242"}, "a display whose server is not an Xvfb")):
        t.raises(keys.Refused, lambda env=env: keys.check_display(env=env), "keys refuse %s" % why)
    old = {k: os.environ.get(k) for k in ("DISPLAY", "NFUA_HIDDEN_DISPLAY")}
    os.environ.update(DISPLAY=":0", NFUA_HIDDEN_DISPLAY=":0")
    for fn in (lambda: keys.press("a"), lambda: keys.hold("alt"), lambda: keys.release("alt"), lambda: keys.type_text("x"),
               lambda: keys.layouts("us"), lambda: keys.group(1), keys.active_window):
        t.raises(keys.Refused, fn, "with DISPLAY=:0 every call is refused before any connection")
    t.eq(keys.main(["press", "a"]), 3, "the command form exits 3")
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_shot_refuses_real_screen():
    from nfua_common.testing import hidden
    old = os.environ.get("DISPLAY")
    for d in (":0", ":0.0", "", "host:1"):
        os.environ["DISPLAY"] = d
        t.raises(RuntimeError, lambda: hidden.shot(os.path.join(TMP, "no.png")), "hidden.shot() refuses display %r" % d)
    t.raises(RuntimeError, lambda: hidden.shot(os.path.join(TMP, "no.png"), display=":0"), "...also when named")
    t.ok(not os.path.exists(os.path.join(TMP, "no.png")), "...and writes nothing")
    if old is None:
        os.environ.pop("DISPLAY", None)
    else:
        os.environ["DISPLAY"] = old


def test_cli_017():
    """0.1.7: ReadOnly, Num keeps whole numbers, running= for an app without a socket, exit codes."""
    t.eq((cli.OK, cli.REFUSED, cli.USAGE), (0, 1, 2), "the three exit codes")
    keys = {"folder": cli.ReadOnly("/default/folder", "the folder is fixed", "where it keeps things"),
            "state": cli.ReadOnly("idle"),
            "delay": cli.Num(10, 0, 60, "seconds"), "ratio": cli.Num(1.0, 0, 4, "ratio"), "count": cli.Int(3, 0, 9, "count"),
            "clear": cli.Action("clear")}
    cfg = os.path.join(TMP, "ro.json")
    with open(cfg, "w") as f:
        json.dump({"folder": "/actual/folder", "delay": 20}, f)

    def run(*args, **kw):
        out, err = io.StringIO(), io.StringIO()
        rc = cli.run_hooks(list(args), "watcher", keys, kw.pop("sock", None), cfg, out=out, err=err, **kw)
        return rc, out.getvalue().strip(), err.getvalue().strip()

    st = json.loads(run("--status")[1])
    t.eq((st["settings"]["folder"], st["settings"]["state"]), ("/actual/folder", "idle"),
         "ReadOnly: --status shows the value the settings hold, the default when they hold none")
    t.eq(run("--get", "folder")[:2], (0, '"/actual/folder"'), "ReadOnly: --get gives the value")
    rc, out, err = run("--set", "folder", "/x")
    t.ok(rc == cli.REFUSED and "the folder is fixed" in err and json.load(open(cfg))["folder"] == "/actual/folder",
         "ReadOnly: --set is refused with the reason, exit 1, nothing written", (rc, err))
    rc, out, err = run("--set", "state=busy", "count=4")
    t.ok(rc == 1 and "read-only" in err and "count" not in json.load(open(cfg)), "ReadOnly in a multi-key --set refuses all of it", err)
    t.eq((keys["folder"].takes(), keys["folder"].kind), ("read-only", "read-only"), "ReadOnly in the key table")
    t.ok("read-only" in cli.markdown_table(keys), "...and in the README table")
    # Num
    t.eq([keys["delay"].parse(v) for v in (10, "10", 10.0, "10.0", "2.5", 2.5)], [10, 10, 10, 10, 2.5, 2.5],
         "Num with a whole default keeps whole numbers whole")
    t.eq([type(keys["delay"].parse(v)).__name__ for v in (10, "10", 10.0, "2.5")], ["int", "int", "int", "float"], "...as int")
    t.eq([repr(keys["ratio"].parse(v)) for v in (2, "2", 2.5)], ["2.0", "2.0", "2.5"], "Num with a float default: floats, as before")
    t.eq(run("--set", "delay", "30")[:2], (0, "30"), "--set of a whole Num prints 30, not 30.0")
    t.eq(json.load(open(cfg))["delay"], 30, "...and the file holds 30")
    t.raises(cli.Bad, lambda: keys["delay"].parse("61"), "the range still holds")
    t.raises(cli.Bad, lambda: keys["delay"].parse(True), "a bool is not a number")
    # exit codes: refused = 1, usage = 2
    for args, code, what in ((("--get", "nope"), 1, "unknown key"), (("--set", "count", "99"), 1, "value out of range"),
                             (("--set", "nope", "1"), 1, "unknown key in --set"), (("--do", "nope"), 1, "unknown action"),
                             (("--do", "clear"), 1, "action that needs the running app"), (("--get", "clear"), 1, "--get of an action"),
                             (("--get",), 2, "--get without a key"), (("--set", "count"), 2, "--set without a value"),
                             (("--set", "a=1", "b"), 2, "--set mixing forms"), (("--do",), 2, "--do without a name")):
        t.eq(run(*args)[0], code, "exit %d: %s" % (code, what))
    # an app without a socket, found by its lock
    lockp = os.path.join(TMP, "run", "watcher.lock")
    t.eq(instance.lock_pid(path=lockp), None, "lock_pid(): no lock file -> None")
    st = json.loads(run("--status", running=lambda: instance.lock_pid(path=lockp), stopped=lambda: {"inbox": 3})[1])
    t.eq((st["running"], st["pid"], st["inbox"]), (False, 0, 3), "running= says not running; stopped() fields are added")
    child = subprocess.Popen([sys.executable, "-c", "import sys, time\nsys.path.insert(0, %r)\nfrom nfua_common import instance\n"
                              "fd = instance.lock(path=%r)\nprint('held', flush=True)\ntime.sleep(30)" % (ROOT, lockp)],
                             stdout=subprocess.PIPE, text=True)
    child.stdout.readline()
    t.eq(instance.lock_pid(path=lockp), child.pid, "lock_pid(): the holder's pid")
    st = json.loads(run("--status", running=lambda: instance.lock_pid(path=lockp), stopped=lambda: {"inbox": 3})[1])
    t.eq((st["running"], st["pid"], st["inbox"], st["settings"]["delay"]), (True, child.pid, 3, 30),
         "running=: --status of an app without a socket reports running and the pid")
    t.eq(run("--set", "count", "5", running=lambda: instance.lock_pid(path=lockp))[:2], (0, "5"), "...and --set writes the file")
    t.eq(instance.lock(path=lockp), None, "(the lock is still held by the app: lock_pid did not take it)")
    child.kill(); child.wait()
    t.eq(instance.lock_pid(path=lockp), None, "lock_pid(): after the holder ended -> None")
    t.eq(json.loads(run("--status", running=lambda: 0)[1])["running"], True, "running() -> 0 (held, pid unknown) counts as running")


def test_fixed_units_0216():
    """0.2.16: the fixed resident names (data/units.json == the shell's units.toml), unit_for, and
    old names an app passes turned into the fixed name in test mode (systemd never touched)."""
    import tomllib
    rows = restart.units()
    from nfua_common import apps as _apps
    shell = os.path.join(_apps.folder("nfua-shell") or os.path.join(legacy.apps_dir(), "nfua-shell"), "units.toml")
    if os.path.isfile(shell):
        with open(shell, "rb") as f:
            toml_rows = tomllib.load(f)["unit"]
        # the library leads for these rows until the shell's units.toml follows (0.2.27, wave 2a: the
        # residents start by their new commands nfua-taskmgr / nfua-settings); every other row must match
        ahead = set()                                   # 0.2.28: the shell's 40fb5ea is live: every row strict
        lib_rows = [u for u in rows if u["name"] not in ahead]
        shell_rows = [u for u in toml_rows if u["name"] not in ahead]
        t.eq(lib_rows, shell_rows, "units.json has the same rows as the shell's units.toml (read only; %d rows the "
             "library leads: %s)" % (len(ahead), ", ".join(sorted(ahead))))
    else:
        t.ok(False, "the shell's units.toml not found next to the library", shell)
    t.ok(len(rows) == 23 and len({u["name"] for u in rows}) == 23 and not any(any(c.isdigit() for c in u["name"]) for u in rows),
         "23 residents (0.2.25: + nfua-keys, nfua-scroll), unique fixed names, no numbers")
    t.ok(not [u["name"] for u in rows if any(("win10" in a or "win7" in a) for a in u["exec"])],
         "0.2.27 (wave 2a): no resident starts by an old command or script name")
    t.eq((restart.unit_for("win10keys")[0], restart.unit_for("scroll")[0], restart.unit_row("nfua-lockscreen")["exec"][1]),
         ("nfua-keys", "nfua-scroll", "nfua-lockscreen/nfua-lockscreen"), "0.2.25: keys / scroll units, the lock screen's renamed script")
    t.ok(all(u["description"] and "systemd-run" not in u["description"] and "/" not in u["description"]
             and "windows" not in u["description"].lower() for u in rows), "plain descriptions (no command, no old brand)")
    for asked, want in (("alttab", "nfua-alttab"), ("win10alttab", "nfua-alttab"), ("win10alttab-1795119022", "nfua-alttab"),
                        ("nfua-alttab", "nfua-alttab"), ("win7startmenu", "nfua-startmenu"), ("snip-daemon", "nfua-snip"),
                        ("edge-grab-4242", "nfua-edge-grab"), ("win10taskmgr-69069394", "nfua-taskmgr"),
                        ("win10power.service", "nfua-power"), ("win10settings-project", "nfua-settings-display-switcher")):
        t.eq(restart.unit_for(asked)[0], want, "unit_for(%r)" % asked)
    t.eq(restart.unit_for("win10clipboard"), ("nfua-clipboard", "Clipboard history"), "unit_for gives the plain description")
    t.eq(restart.unit_for("win10explorer-fmproxy"), ("win10explorer-fmproxy", ""), "a named sibling is not an old copy")
    t.eq(restart.unit_for("nightly-backup.service"), ("nightly-backup", ""), "not a shell resident: as it is, no description")
    old = os.environ.get(restart.TEST)
    rec = os.path.join(TMP, "restart-calls-0216")
    os.environ[restart.TEST] = rec
    open(rec, "w").close()
    real = []
    orig_run = subprocess.run

    def spy_run(cmd, *a, **kw):
        if cmd and os.path.basename(str(cmd[0])) in ("systemctl", "systemd-run"):
            real.append(list(cmd))
        return orig_run(cmd, *a, **kw)

    subprocess.run = spy_run
    try:
        ok, _d = restart.restart(["true"], "win10alttab", restart_on_failure=True, description="[systemd-run] /usr/bin/python3 x")
        calls = restart.test_calls(clear=True)
        st = [c for c in calls if c["op"] == "start"][-1]
        t.ok(ok and st["unit"] == "win10alttab" and st["real_unit"] == "nfua-alttab"
             and st["real_description"] == "Task switcher (Alt+Tab)" and "--unit=nfua-alttab" in st["command"]
             and "--description=Task switcher (Alt+Tab)" in st["command"],
             "restart('win10alttab'): systemd would get nfua-alttab with the table's description", st)
        stops = [c for c in calls if c["op"] == "stop"]
        t.ok(stops and all(c["real_unit"] == "nfua-alttab" and "win10alttab" in c["old"] and "win10alttab-[0-9]*" in c["old"]
                           for c in stops), "...and every stop also clears the old names", stops)
        restart.start_unit(["true"], "edge-grab", fixed=False)
        st = restart.test_calls(clear=True)[-1]
        t.ok(st["real_unit"] == "nfua-edge-grab" and st["fixed"] and "--unit=nfua-edge-grab" in st["command"],
             "a resident is never numbered (fixed=False ignored for table units)", st)
        restart.start_unit(["true"], "nfua-other", fixed=False)
        st = restart.test_calls(clear=True)[-1]
        t.ok(st["real_unit"].startswith("nfua-other-") and not st["fixed"], "other units keep their own naming", st)
        restart.stop_unit("snip-daemon")
        st = restart.test_calls(clear=True)[-1]
        t.eq((st["unit"], st["real_unit"]), ("snip-daemon", "nfua-snip"), "stop_unit maps an old name too")
        t.eq(real, [], "systemctl / systemd-run were never called")
    finally:
        subprocess.run = orig_run
        if old is None:
            os.environ.pop(restart.TEST, None)
        else:
            os.environ[restart.TEST] = old


def test_adopt_0221():
    """0.2.21: restart.adopt moves a resident its login autostart started from the session into its
    fixed unit; every reason to stay inline; test mode records; nothing real is started."""
    real = pwd.getpwuid(os.getuid()).pw_dir
    rt = os.path.join(TMP, "adopt-runtime")
    os.makedirs(os.path.join(rt, "systemd"), exist_ok=True)
    open(os.path.join(rt, "systemd", "private"), "w").close()
    good = {"HOME": real, "PATH": "/usr/bin:/bin", "DISPLAY": ":0", "XDG_RUNTIME_DIR": rt}
    R = restart.adopt_reason
    t.eq(R("clipboard", good, "session-2.scope", True, "inactive"), "", "from the session, unit not running: adopt")
    for env, cg, man, act, word in (
            (dict(good, CLAUDECODE="1"), "session-2.scope", True, "inactive", "automation"),
            (dict(good, ANTIGRAVITY_AGENT="1"), "session-2.scope", True, "inactive", "automation"),
            (dict(good, AGY_TOKEN="1"), "session-2.scope", True, "inactive", "automation"),
            (dict(good, NFUA_HARNESS="noscreen"), "session-2.scope", True, "inactive", "harness"),
            (dict(good, HOME=os.path.join(TMP, "sandbox-home")), "session-2.scope", True, "inactive", "sandbox"),
            (dict(good, NFUA_IN_UNIT="nfua-clipboard"), "session-2.scope", True, "inactive", "already started"),
            (good, "nfua-clipboard.service", True, "inactive", "already in its unit"),
            (good, "nfua-clipboard-1795119022.service", True, "inactive", "already in its unit"),
            (good, "win10clipboard.service", True, "inactive", "old unit"),
            (good, "session-2.scope", False, "inactive", "user manager"),
            (good, "session-2.scope", True, "active", "already active")):
        t.ok(word in R("clipboard", env, cg, man, act), "inline: %s" % word, R("clipboard", env, cg, man, act))
    t.eq(R("nightly-backup", good, "session-2.scope", True, "inactive"), "not a shell resident", "not in the table: inline")
    calls = []

    def runner(cmd, env):
        calls.append((cmd, env))
        return True, "recorded"

    ok = restart.adopt("clipboard", ["/usr/bin/python3", "/x/nfua-clipboard/run.py", "--daemon"], env=dict(good, CLAUDE_X=""),
                       cgroup="session-2.scope", manager=True, active="inactive", runner=runner)
    t.ok(not ok and not calls, "a CLAUDE* variable keeps it inline even with everything else right")
    ok = restart.adopt("win10clipboard", ["/usr/bin/python3", "/x/nfua-clipboard/run.py", "--daemon"], env=good,
                       cgroup="session-2.scope", manager=True, active="inactive", runner=runner)
    cmd = calls[-1][0] if calls else []
    t.ok(ok and "--unit=nfua-clipboard" in cmd and "--description=Clipboard history" in cmd
         and "--setenv=NFUA_IN_UNIT=nfua-clipboard" in cmd and cmd[-3:] == ["/usr/bin/python3", "/x/nfua-clipboard/run.py", "--daemon"],
         "adopt: the same command as the fixed unit, its description, the marker; True (the caller exits)", cmd)
    old = os.environ.get(restart.TEST)
    rec = os.path.join(TMP, "restart-calls-0221")
    os.environ[restart.TEST] = rec
    open(rec, "w").close()
    try:
        t.eq(restart.adopt("osd", ["true"]), False, "test mode: never adopts")
        t.eq(restart.test_calls(clear=True), [{"op": "adopt", "unit": "nfua-osd", "argv": ["true"], "reason": "test mode"}],
             "...the call is recorded")
    finally:
        if old is None:
            os.environ.pop(restart.TEST, None)
        else:
            os.environ[restart.TEST] = old
    t.ok(restart.cgroup_unit().endswith((".scope", ".service", ".slice")) or restart.cgroup_unit() == "",
         "cgroup_unit() reads this process's unit", restart.cgroup_unit())


def test_restart_test_mode():
    old = os.environ.get(restart.TEST)
    rec = os.path.join(TMP, "restart-calls")
    os.environ[restart.TEST] = rec
    open(rec, "w").close()
    t.eq(restart.test_file(), rec, "test mode is on when $NFUA_COMMON_RESTART_TEST names a file")
    env, donor = restart.session_env()
    t.ok("test mode" in donor and not any(k.startswith("CLAUDE") for k in env), "session_env(): own environment in test mode", donor)
    real = []
    orig_run, orig_popen = subprocess.run, subprocess.Popen
    marker = os.path.join(TMP, "started-by-restart")

    def spy_run(cmd, *a, **kw):
        if cmd and os.path.basename(str(cmd[0])) in ("systemctl", "systemd-run"):
            real.append(list(cmd))
        return orig_run(cmd, *a, **kw)

    subprocess.run = spy_run
    try:
        state = {"alive": True}
        ok, detail = restart.restart(
            [sys.executable, "-c", "open(%r, 'w').write('up')" % marker], "nfua-x",
            quit=lambda: state.__setitem__("alive", False), alive=lambda: state["alive"],
            ready=lambda: os.path.exists(marker), restart_on_failure=True, description="X", properties=("Nice=5",))
        t.ok(ok and "test mode" in detail, "restart() in test mode: quit, wait, start, ready", detail)
        calls = restart.test_calls()
        t.eq([(c["op"], c["unit"]) for c in calls], [("stop", "nfua-x"), ("stop", "nfua-x"), ("start", "nfua-x")],
             "the unit calls are recorded in order (stop before start)")
        c = calls[-1]
        t.eq((c["fixed"], c["scope"], c["restart_on_failure"], c["description"], c["properties"], c["argv"][0]),
             (True, False, True, "X", ["Nice=5"], sys.executable), "the start record has every option")
        t.ok(c["command"][:4] == ["systemd-run", "--user", "--collect", "--quiet"] and "--unit=nfua-x" in c["command"]
             and "Restart=on-failure" in c["command"] and "HOME" in c["env"], "...the systemd-run line that was not run, and the env names")
        t.eq(open(marker).read(), "up", "the command itself really ran (detached), so ready() can be checked")
        t.eq(real, [], "systemctl / systemd-run were never called")
        t.eq(len(restart.test_calls(clear=True)), 3, "test_calls(clear=True) returns and empties the record")
        ok, detail = restart.start_unit(["true"], "nfua-y", fixed=False, scope=True)
        c = restart.test_calls()[-1]
        t.ok(ok and c["unit"].startswith("nfua-y-") and c["scope"] and "--scope" in c["command"] and len(restart.test_calls()) == 1,
             "a scope with a dated name is recorded too, without a stop", c)
        ok, detail = restart.start_unit(["true"], "nfua-z", fallback=False)
        t.ok(ok, "fallback=False still succeeds in test mode (no user manager is needed)")
        state["alive"] = True
        ok, detail = restart.restart(["true"], "nfua-x", quit=None, alive=lambda: True, quit_wait=0.3)
        t.ok(not ok and "did not quit" in detail and restart.test_calls()[-1]["op"] == "stop",
             "an old copy that stays alive: nothing is started, as outside test mode", detail)
        restart.stop_unit("nfua-q")
        t.eq(real, [], "stop_unit() alone is recorded, not run")
    finally:
        subprocess.run = orig_run
        if old is None:
            os.environ.pop(restart.TEST, None)
        else:
            os.environ[restart.TEST] = old
    t.ok(os.environ.get(restart.TEST), "the neutral harness (nfua_noscreen) switches test mode on by default", os.environ.get(restart.TEST))
    from nfua_common.testing import offscreen
    e = {"DISPLAY": ":0"}
    offscreen.setup(app="nfua-x", sandbox=False, env=e)
    t.eq(e[restart.TEST], os.devnull, "offscreen.setup() switches test mode on")


def test_later_and_ping():
    """0.1.8: deferred replies, PING when the handler has an error text for unknown lines."""
    path = os.path.join(TMP, "run", "later.sock")
    box = {}
    order = []

    def handler(line, pid):
        if line == "WAIT":
            box["later"] = instance.Later(limit=3.0)
            return box["later"]
        if line == "SHORT":
            box["short"] = instance.Later(limit=0.4, fallback="ERR too slow")
            return box["short"]
        if line == "EARLY":
            later = instance.Later()
            later.reply("early ok", after=lambda: order.append("after"))
            return later
        if line == "FAST":
            return "fast"
        return "ERR unknown command"                 # also for PING: the library must still say PONG

    srv = instance.SelectLineServer(path, handler)
    srv.listen(); th = srv.start_thread()
    got = {}
    c = threading.Thread(target=lambda: got.__setitem__("wait", instance.ask(path, "WAIT", timeout=5)))
    c.start()
    time.sleep(0.3)
    t.ok("later" in box and "wait" not in got and len(srv.pending) == 1, "a handler that returns Later leaves the client waiting")
    t.eq(instance.ask(path, "FAST"), "fast", "...and the server answers other clients meanwhile")
    t.eq(box["later"].reply("ok painted"), True, "Later.reply() sends the answer")
    c.join(3)
    t.eq((got.get("wait"), box["later"].done, len(srv.pending)), ("ok painted", True, 0), "the waiting client gets it")
    t.eq(box["later"].reply("again"), False, "a second reply is refused")
    t0 = time.monotonic()
    r = instance.ask(path, "SHORT", timeout=5)
    t.ok(r == "ERR too slow" and 0.3 < time.monotonic() - t0 < 1.2, "no reply within the limit: the fallback text is sent at the limit",
         (r, time.monotonic() - t0))
    t.eq(box["short"].reply("late"), False, "...and a reply after the limit is refused")
    r = instance.ask(path, "EARLY")
    time.sleep(0.2)                                  # after() runs in the server's thread once the reply is out
    t.eq((r, order), ("early ok", ["after"]), "reply() before the handler returned works, after() runs")
    t.eq(instance.ask(path, "PING"), "PONG", "PING is PONG also when the handler says ERR for unknown lines")
    t.eq(instance.ask(path, "OTHER"), "ERR unknown command", "...other unknown lines keep the handler's text")
    c = threading.Thread(target=lambda: got.__setitem__("closing", instance.ask(path, "WAIT", timeout=5)))
    c.start()
    time.sleep(0.3)
    srv.stop(); th.join(3); c.join(3)
    t.eq(got.get("closing"), "", "a server that closes answers its waiting clients with the fallback")
    own = instance.SelectLineServer(path, lambda line, pid: "OK" if line == "PING" else None)
    own.listen(); th = own.start_thread()
    t.eq(instance.ask(path, "PING"), "OK", "a handler's own PING answer is kept")
    own.stop(); th.join(3)


def test_detached_no_warning():
    code = ("import sys, time, gc, warnings\nsys.path.insert(0, %r)\nfrom nfua_common import restart\n"
            "warnings.simplefilter('error', ResourceWarning)\n"
            "restart.start_detached(['sleep', '1.5'], {'PATH': '/usr/bin:/bin', 'HOME': %r})\n"
            "restart.start_detached(['true'], {'PATH': '/usr/bin:/bin', 'HOME': %r})\n"
            "gc.collect(); time.sleep(0.4); gc.collect()\n"
            "import subprocess\nprint(subprocess.run(['ps', '-o', 'stat=', '--ppid', str(__import__('os').getpid())], capture_output=True, text=True).stdout.split())\n"
            % (ROOT, TMP, TMP))
    r = subprocess.run([sys.executable, "-X", "dev", "-W", "error::ResourceWarning", "-c", code], capture_output=True, text=True)
    t.ok(r.returncode == 0 and "ResourceWarning" not in r.stderr and "still running" not in r.stderr,
         "start_detached: no ResourceWarning under dev mode while the child runs or at exit", r.stderr[-300:])
    t.ok("Z" not in "".join(r.stdout.split()), "...and a finished child is not left as a zombie", r.stdout)


IDLE_CHILD = r"""
import os, sys
sys.path.insert(0, %(root)r)
kind, path = sys.argv[1], sys.argv[2]
from nfua_common import instance
handler = lambda line, pid: "OK " + line
if kind == "select":
    srv = instance.SelectLineServer(path, handler)
    srv.listen()
    print("ready", flush=True)
    srv.serve_forever()
elif kind == "qt":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.pop("DISPLAY", None)
    from PyQt6.QtCore import QCoreApplication
    from nfua_common.qt.instance import QtLineServer
    app = QCoreApplication([])
    srv = QtLineServer(path, handler, parent=app)
    srv.listen()
    print("ready", flush=True)
    app.exec()
else:
    from gi.repository import GLib
    from nfua_common.gtk.instance import GLibLineServer
    srv = GLibLineServer(path, handler)
    srv.listen()
    print("ready", flush=True)
    GLib.MainLoop().run()
"""


def test_idle_servers_do_not_wake():
    """The rule for resident apps: zero work while idle. A server that has served a client and
    is idle again must not wake up at all for 5 seconds (voluntary context switches of its
    main thread)."""
    def switches(pid):
        with open("/proc/%d/task/%d/status" % (pid, pid)) as f:
            for line in f:
                if line.startswith("voluntary_ctxt_switches"):
                    return int(line.split()[1])

    kids = {}
    for kind in ("select", "qt", "glib"):
        path = os.path.join(TMP, "run", "idle-%s.sock" % kind)
        p = subprocess.Popen([sys.executable, "-c", IDLE_CHILD % {"root": ROOT}, kind, path], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
        kids[kind] = (p, path)
    try:
        for kind, (p, path) in kids.items():
            t.eq(p.stdout.readline().strip(), "ready", "(%s server child is up)" % kind)
            t.eq(instance.ask(path, "HELLO"), "OK HELLO", "(%s server answers a client)" % kind)
        time.sleep(2.5)                              # the reaper's last tick after the client left
        before = {k: switches(p.pid) for k, (p, _s) in kids.items()}
        time.sleep(5.0)
        after = {k: switches(p.pid) for k, (p, _s) in kids.items()}
        for kind in kids:
            t.eq(after[kind] - before[kind], 0, "%s server, idle for 5 s after a client: 0 wake-ups" % kind)
        for kind, (p, path) in kids.items():
            t.eq(instance.ask(path, "AGAIN"), "OK AGAIN", "%s server still answers after sleeping" % kind)
        # the real case: a client that connects and then stays connected and silent. No tick
        # while it is there; one wake-up when its time is up (IDLE_S = 5 s) and it is dropped.
        socks = {}
        for kind, (p, path) in kids.items():
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(path)
            socks[kind] = s
        time.sleep(0.6)
        before = {k: switches(p.pid) for k, (p, _s) in kids.items()}
        time.sleep(3.5)
        during = {k: switches(p.pid) for k, (p, _s) in kids.items()}
        for kind in kids:
            t.eq(during[kind] - before[kind], 0, "%s server with a connected, silent client: 0 wake-ups in 3.5 s (no tick)" % kind)
        for kind, s in socks.items():
            s.settimeout(4)
            t.eq(s.recv(10), b"", "%s server drops the silent client when its 5 s are up" % kind)
            s.close()
        time.sleep(0.5)
        after = {k: switches(p.pid) for k, (p, _s) in kids.items()}
        for kind in kids:
            t.ok(1 <= after[kind] - during[kind] <= 3, "%s server woke only for that drop" % kind, after[kind] - during[kind])
        before = after
        time.sleep(3.0)
        for kind, (p, _s) in kids.items():
            t.eq(switches(p.pid) - before[kind], 0, "%s server: idle again afterwards, 0 wake-ups in 3 s" % kind)
    finally:
        for p, _s in kids.values():
            p.kill(); p.wait()
    # the reaper still does its job while a client is connected: a silent client is dropped
    path = os.path.join(TMP, "run", "reap.sock")
    srv = instance.SelectLineServer(path, lambda line, pid: "OK")
    srv.listen(); th = srv.start_thread()
    t.eq(srv.busy(), False, "busy() is False with no client")
    old_idle, instance.IDLE_S = instance.IDLE_S, 0.5
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(path)
        time.sleep(0.2)
        t.eq(srv.busy(), True, "busy() is True while a client is connected")
        s.settimeout(4)
        t.eq(s.recv(10), b"", "a client that sends nothing is still dropped by the reaper")
        s.close()
        time.sleep(0.2)
        t.eq(srv.busy(), False, "...and the server is idle again")
    finally:
        instance.IDLE_S = old_idle
        srv.stop(); th.join(3)


def test_long_socket_path():
    deep = os.path.join(TMP, "run", "a-very-long-folder-name-" + "x" * 40, "another-long-folder-name-" + "y" * 40)
    os.makedirs(deep)
    path = os.path.join(deep, "app-1000.sock")
    t.ok(len(os.fsencode(path)) > 108, "(the socket path is longer than the kernel limit: %d bytes)" % len(os.fsencode(path)))
    raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        raw.bind(path)
        plain = True
    except OSError:
        plain = False
    raw.close()
    t.ok(not plain, "(a plain bind of that path fails)")
    t.eq(instance.ask(path, "PING"), None, "ask() on a long path with nobody there -> None")
    srv = instance.SelectLineServer(path, lambda line, pid: "OK " + line)
    t.ok(srv.listen() and os.path.exists(path), "listen() binds a socket path over the limit (through its folder)")
    th = srv.start_thread()
    t.eq(instance.ask(path, "HELLO"), "OK HELLO", "ask() reaches it")
    t.eq(instance.deliver(path, "X"), "OK X", "deliver() too")
    other = instance.SelectLineServer(path, lambda line, pid: "other")
    t.eq(other.listen(), False, "a second server on the same long path is refused (the first answers)")
    srv.stop(); th.join(3)
    t.ok(not os.path.exists(path), "close() removes the socket file")
    open(path, "w").close()
    srv2 = instance.SelectLineServer(path, lambda line, pid: "two")
    t.ok(srv2.listen(), "a stale file on a long path is replaced")
    srv2.close()
    name = os.path.join(TMP, "run", "n" * 120 + ".sock")
    t.raises(OSError, lambda: instance.listen_socket(name), "a socket FILE NAME over the limit is an error (no way around it)")


def test_clamp_and_mouse_guard():
    k = cli.Num(10, 0, 60, "seconds", clamp=True)
    t.eq([k.effective(v) for v in (100, -5, 30, "70", "x", None, 2.5)], [60, 0, 30, 60, 10, 10, 2.5],
         "Num(clamp=True): an out-of-range stored value counts as the nearest bound, rubbish as the default")
    t.raises(cli.Bad, lambda: k.parse(100), "...while --set still refuses it")
    t.eq([cli.Num(10, 0, 60).effective(100), cli.Int(3, 1, 9, clamp=True).effective(50), cli.Int(3, 1, 9).effective(50)],
         [10, 9, 3], "without clamp the default is in force; Int takes clamp too")
    t.eq(cli.effective({"d": k}, {"d": 999}), {"d": 60}, "cli.effective() / --status show the clamped value")
    from nfua_common.testing import keys, mouse
    old = {n: os.environ.get(n) for n in ("DISPLAY", "NFUA_HIDDEN_DISPLAY")}
    os.environ.update(DISPLAY=":0", NFUA_HIDDEN_DISPLAY=":0")
    for fn in (lambda: mouse.move(1, 1), lambda: mouse.click(1, 1), lambda: mouse.drag((1, 1), (2, 2)), lambda: mouse.scroll(1),
               mouse.position, lambda: mouse.down(1), lambda: keys.down("a"), lambda: keys.up("a")):
        t.raises(keys.Refused, fn, "with DISPLAY=:0 the mouse and the bare key events are refused")
    t.eq(mouse.main(["click", "5", "5"]), 3, "nfua_mouse exits 3 there")
    for n, v in old.items():
        if v is None:
            os.environ.pop(n, None)
        else:
            os.environ[n] = v


def test_no_unclosed_sockets():
    """Every front-end call against a socket nobody listens on, and against a busy and a hung
    copy, with ResourceWarning as an error and Python's dev mode on (what a crash suite runs)."""
    code = r"""
import gc, os, socket, sys, time, warnings
sys.path.insert(0, %(root)r)
from nfua_common import cli, instance
tmp = %(tmp)r
missing = os.path.join(tmp, "run", "nobody-here.sock")
stale = os.path.join(tmp, "run", "stale-file.sock")
open(stale, "w").close()
deep = os.path.join(tmp, "run", "d" * 60, "e" * 60)
os.makedirs(deep, exist_ok=True)
long_missing = os.path.join(deep, "x.sock")
for path in (missing, stale, long_missing, os.path.join(tmp, "no-such-folder", "x.sock"), os.path.join(deep, "n" * 120)):
    assert instance.ask(path, "PING") is None
    assert instance.deliver(path, "PING", wait=0.2) is None
    assert instance.deliver(path, "PING", wait=0.2, starting=False) is None
    assert instance.hand_over(path, "PING", wait=0.2) is None
    cli.status({}, path, None)
assert instance.lock_pid(path=os.path.join(tmp, "run", "no.lock")) is None
keys = {"n": cli.Int(1, 0, 9, "n")}
cfg = os.path.join(tmp, "warn.json")
import io
for args in (["--status"], ["--get", "n"], ["--set", "n", "2"], ["--set", "n=3", "n2=4"], ["--do", "x"]):
    cli.run_hooks(args, "app", keys, missing, cfg, out=io.StringIO(), err=io.StringIO())
# a copy that takes the connection and never answers, then goes away
hung = os.path.join(tmp, "run", "hung-w-" + str(os.getpid()) + ".sock")
ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); ls.bind(hung); ls.listen(4)
assert instance.ask(hung, "X", timeout=0.2) == ""
assert instance.deliver(hung, "X", wait=0.5, timeout=0.2) == ""
assert instance.hand_over(hung, "X", wait=0.5, timeout=0.2) is None
ls.close()
os.unlink(hung)
# servers: listen, serve, refuse a second one, close
srv = instance.SelectLineServer(os.path.join(tmp, "run", "w.sock"), lambda line, pid: "OK")
assert srv.listen()
th = srv.start_thread()
assert instance.ask(srv.path, "A") == "OK"
other = instance.SelectLineServer(srv.path, lambda line, pid: "no")
assert other.listen() is False
srv.stop(); th.join(3)
for i in range(3):
    gc.collect()
print("clean")
""" % {"root": ROOT, "tmp": TMP}
    for flags in (["-W", "error::ResourceWarning"], ["-X", "dev", "-W", "error::ResourceWarning"]):
        r = subprocess.run([sys.executable] + flags + ["-c", code], capture_output=True, text=True, timeout=120)
        t.ok(r.returncode == 0 and r.stdout.strip() == "clean" and "ResourceWarning" not in r.stderr and "unclosed" not in r.stderr,
             "no unclosed socket or file in any front-end call (python %s)" % " ".join(flags), r.stderr[-400:])
    r = subprocess.run([sys.executable, "-W", "always", "-c",
                        "import sys, gc\nsys.path.insert(0, %r)\nfrom nfua_common import instance\n"
                        "instance.ask('/tmp/none-%d.sock', 'PING'); gc.collect()" % (ROOT, os.getpid())], capture_output=True, text=True)
    t.eq(r.stderr.strip(), "", "the reported case: ask() on a missing socket leaves nothing unclosed")


def test_0111():
    from nfua_common import cli, config, installer
    # ---- config.cached / Config.fresh
    p = os.path.join(TMP, "cached-%d.json" % os.getpid())
    t.eq(config.cached(p), {}, "cached(): a missing file is {}")
    config.atomic_write(p, {"a": 1})
    d1 = config.cached(p)
    t.eq(d1, {"a": 1}, "cached(): reads the file")
    t.ok(config.cached(p) is d1, "cached(): the same dict while the file is unchanged (no re-read)")
    opened = []
    import builtins
    orig = builtins.open
    def spy(f, *a, **k):
        opened.append(f)
        return orig(f, *a, **k)
    builtins.open = spy
    try:
        for _ in range(50):
            config.cached(p)
    finally:
        builtins.open = orig
    t.eq([f for f in opened if f == p], [], "cached(): 50 calls open the file 0 times")
    config.merge_write(p, {"b": 2})
    t.eq(config.cached(p), {"a": 1, "b": 2}, "cached(): a change on disk is seen at the next call")
    with open(p, "w") as f:
        f.write("{ broken")
    t.eq(config.cached(p), {"a": 1, "b": 2}, "cached(): a broken file keeps the last good dict")
    os.unlink(p)
    t.eq(config.cached(p), {}, "cached(): a removed file is {} again")
    config.atomic_write(p, {"x": 5})
    c = config.Config(p, {"x": 1, "y": 2})
    f1 = c.fresh()
    t.ok(f1 == {"x": 5, "y": 2} and c.fresh() is f1, "Config.fresh(): defaults + file, same dict while unchanged")
    config.merge_write(p, {"y": 9})
    t.eq(c.fresh(), {"x": 5, "y": 9}, "Config.fresh(): re-reads after an outside change")
    t.ok(os.path.exists(p + ".lock"), "merge_write leaves <file>.lock beside the settings file (documented)")
    for f in (p, p + ".lock", p + ".lastgood"):
        try:
            os.unlink(f)
        except OSError:
            pass
    # ---- documented behaviours of the key kinds
    t.eq(cli.Names([]).effective("one"), ["one"], "Names: a plain string in the file is a one-item list")
    t.eq(cli.Names([]).effective("a, b"), ["a", "b"], "Names: a comma string in the file is split")
    seen = []
    def parser(v):
        seen.append(v)
        if isinstance(v, str):
            v = [x for x in v.split("+") if x]
        if not isinstance(v, list):
            raise ValueError("needs a list")
        return v
    spec = cli.Custom([], parser)
    t.eq(spec.effective(["a", "b"]), ["a", "b"], "Custom.effective() hands the STORED (typed) value to the app's parser")
    t.ok(seen == [["a", "b"]], "...as it is in the file, not as text", seen)
    t.eq(cli.Custom([], lambda v: v.split("+")).effective(["a"]), [], "a Custom parser that only takes text falls back to the default for a stored list")
    # ---- installer.main_flags with extra actions and switches
    calls = []
    def mk(name, rc=None):
        return lambda *a: (calls.append((name,) + a), rc)[1]
    extra = {"--purge": mk("purge"), "--restart": mk("restart", False)}
    t.eq(installer.main_flags(["--purge"], mk("install"), mk("undo"), extra=extra), 0, "main_flags: an extra action runs")
    t.eq(installer.main_flags(["--restart"], mk("install"), mk("undo"), extra=extra), 1, "...and its False is exit 1")
    t.eq(calls, [("purge",), ("restart",)], "...called without arguments when there are no switches", calls)
    del calls[:]
    opts = ("--taskbar-button", "--no-autostart")
    t.eq(installer.main_flags(["--taskbar-button"], mk("install"), mk("undo"), extra=extra, options=opts), 0, "main_flags: a switch alone = install with it")
    t.eq(installer.main_flags(["--undo", "--no-autostart", "--taskbar-button"], mk("install"), mk("undo"), options=opts), 0, "...a switch with --undo")
    t.eq(installer.main_flags([], mk("install"), mk("undo"), options=opts), 0, "...no argument")
    t.eq(calls, [("install", frozenset(["--taskbar-button"])), ("undo", frozenset(opts)), ("install", frozenset())],
         "with options every action gets the set of switches given", calls)
    del calls[:]
    err = io.StringIO()
    old, sys.stderr = sys.stderr, err
    try:
        rcs = [installer.main_flags(a, mk("install"), mk("undo"), mk("status"), extra=extra, options=opts)
               for a in (["--purge", "--undo"], ["--bogus"], ["--taskbar-button", "--taskbar-button"], ["--purge", "--restart"])]
    finally:
        sys.stderr = old
    t.eq(rcs, [2, 2, 2, 2], "two actions, an unknown flag, a switch twice: exit 2")
    t.eq(calls, [], "...and nothing ran")
    t.ok("--undo | --status | --purge | --restart" in err.getvalue() and "[--taskbar-button]" in err.getvalue(),
         "the usage line names every action and switch", err.getvalue()[:200])
    t.raises(ValueError, lambda: installer.main_flags([], mk("i"), mk("u"), extra={"--undo": mk("x")}), "an extra flag may not shadow --undo")
    t.raises(ValueError, lambda: installer.main_flags([], mk("i"), mk("u"), extra={"purge": mk("x")}), "an extra flag must start with --")
    t.eq(installer.main_flags(["--undo"], lambda: 0, lambda: True), 0, "the 0.1.3 form still works")


IMPORT_ALL = r"""
import builtins, dis, importlib, os, pkgutil, sys, types, warnings
warnings.simplefilter("error")
import gi                                           # PyGObject warns about ITS OWN overrides on import
warnings.filterwarnings("ignore", category=gi.PyGIDeprecationWarning)
sys.path.insert(0, sys.argv[1])
import nfua_common
SCRIPTS = ("__main__",)                             # runs on import by design (python3 -m nfua_common)
bad, n = [], 0


def codes(code):
    yield code
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            yield from codes(c)


for m in pkgutil.walk_packages(nfua_common.__path__, "nfua_common."):
    if m.name.rsplit(".", 1)[-1] in SCRIPTS:
        with open(importlib.util.find_spec(m.name).origin) as f:
            compile(f.read(), m.name, "exec")
        continue
    try:
        mod = importlib.import_module(m.name)
    except BaseException as e:
        bad.append("%s: %s: %s" % (m.name, type(e).__name__, e))
        continue
    n += 1
    with open(mod.__file__) as f:
        top = compile(f.read(), mod.__file__, "exec")
    for code in codes(top):                         # a name used in a function but never imported
        for ins in dis.get_instructions(code):
            if ins.opname in ("LOAD_GLOBAL", "LOAD_NAME") and code is not top:
                name = ins.argval
                if not hasattr(mod, name) and not hasattr(builtins, name):
                    bad.append("%s: %s() uses the name %r that the module never defines or imports"
                               % (m.name, code.co_name, name))
print("\n".join(sorted(set(bad))) or "ok %d" % n)
"""


def test_every_module_imports():
    """The live folder is what the apps import at every start: a module that does not import
    (0.1.11's first draft: a class based on QObject without the import) must never be
    committed."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "PYTHONPATH", "SESSION_MANAGER")}
    env["QT_QPA_PLATFORM"] = "offscreen"
    for flags in ([], ["-X", "dev"]):
        r = subprocess.run([sys.executable] + flags + ["-c", IMPORT_ALL, ROOT], capture_output=True, text=True, timeout=120, env=env)
        out = r.stdout.strip()
        t.ok(r.returncode == 0 and out.startswith("ok ") and int(out.split()[1]) >= 32,
             "every module imports with warnings as errors%s, and no function uses a name its module lacks" % (" (-X dev)" if flags else ""),
             (out + " | " + r.stderr[-300:])[:900])
    r = subprocess.run([sys.executable, os.path.join(ROOT, "nfua_common", "testing", "fake_sni_watcher.py"), os.path.join(TMP, "sni.log")],
                       capture_output=True, text=True, timeout=60, env=dict(env, XDG_RUNTIME_DIR="/run/user/%d" % os.getuid()))
    t.ok(r.returncode != 0 and "refusing" in r.stderr and not os.path.exists(os.path.join(TMP, "sni.log")),
         "fake_sni_watcher run as a command still refuses the real session bus (importing it does nothing)", r.stderr[-200:])
    broken = os.path.join(TMP, "brokenlib-%d" % os.getpid())
    os.makedirs(os.path.join(broken, "nfua_common"))
    with open(os.path.join(broken, "nfua_common", "__init__.py"), "w") as f:
        f.write("__version__ = '0'\n")
    with open(os.path.join(broken, "nfua_common", "a.py"), "w") as f:
        f.write("class Watch(QObject):\n    pass\n")
    with open(os.path.join(broken, "nfua_common", "b.py"), "w") as f:
        f.write("import os\ndef late():\n    return QApplication.instance(), os.sep\n")
    r = subprocess.run([sys.executable, "-c", IMPORT_ALL, broken], capture_output=True, text=True, timeout=60, env=env)
    t.ok("nfua_common.a: NameError" in r.stdout and "late() uses the name 'QApplication'" in r.stdout,
         "the check catches both kinds: a class on a base that was not imported, a function with a missing import", r.stdout[:400] + r.stderr[-200:])


NO_DISPLAY = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.join(sys.argv[1], "tests"))
from standin_display import StandIn
mode = sys.argv[3]
with StandIn(sys.argv[2]) as s:
    os.environ["DISPLAY"] = s.name                   # what a shell with DISPLAY=:0 would hand down
    os.environ["NFUA_HIDDEN_DISPLAY"] = s.name        # even a suite that claims it as "its" screen
    argv = ["t"]
    if mode == "env":
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    elif mode == "arg":
        os.environ.pop("QT_QPA_PLATFORM", None)
        argv += ["-platform", "offscreen"]
    from nfua_common import x11
    out = []
    if mode == "control":                            # no platform named: an X program, the display IS opened
        os.environ.pop("QT_QPA_PLATFORM", None)
        x11.wm_running()
        time.sleep(0.3)
        print("control", s.count())
        sys.exit(0)
    from PyQt6.QtWidgets import QApplication, QWidget
    from nfua_common.qt import widgets, winstate as qwinstate
    from nfua_common import winstate, scale
    app = QApplication(argv)
    w = QWidget(); w.resize(200, 100); w.show(); app.processEvents()
    out.append(("raise_window", widgets.raise_window(w)))
    out.append(("activate(winId)", x11.activate(int(w.winId()))))
    out.append(("activate(real-looking id)", x11.activate(0x400001)))
    out.append(("active_window", x11.active_window()))
    out.append(("wm_running", x11.wm_running()))
    out.append(("compositor_running", x11.compositor_running()))
    with x11.Display() as d:
        out.append(("Display().ok", d.ok))
        out.append(("cardinals", d.cardinals(1, "_NET_WM_DESKTOP")))
        out.append(("text", d.text(1, "WM_NAME")))
        out.append(("root_message", d.root_message("_NET_ACTIVE_WINDOW", 1, [2, 0, 0])))
    tr = qwinstate.NormalTracker(w) if hasattr(qwinstate, "NormalTracker") else None
    w.showMaximized(); app.processEvents(); w.showNormal(); app.processEvents()
    scale.desktop_scale(ask_xfconf=False)
    from nfua_common.testing import keys, mouse, hidden
    for name, fn in (("keys.press", lambda: keys.press("a")), ("keys.type_text", lambda: keys.type_text("a")),
                     ("keys.layouts", lambda: keys.layouts("us")), ("mouse.click", lambda: mouse.click(5, 5)),
                     ("mouse.position", lambda: mouse.position()), ("hidden.shot", lambda: hidden.shot(os.path.join(sys.argv[2], "no.png"))),
                     ("hidden.wait_painted", lambda: hidden.wait_painted(1, 0.1))):
        try:
            fn()
            out.append((name, "ran"))
        except (keys.Refused, RuntimeError) as e:
            out.append((name, "refused"))
    time.sleep(0.4)
    print(repr(out))
    print("hits", s.count())
"""


def test_offscreen_never_opens_display():
    """An offscreen process whose shell exports DISPLAY (the Claude shell: :0) must not reach
    that display through the library. The display here is a stand-in socket that records
    every connection (reported 2026-11-15: raise_window offscreen sent xid 1 to :0)."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "PYTHONPATH", "SESSION_MANAGER", "QT_QPA_PLATFORM", "NFUA_COMMON_DEBUG")}
    env["QT_NO_XDG_DESKTOP_PORTAL"] = "1"
    r = subprocess.run([sys.executable, "-c", NO_DISPLAY, ROOT, TMP, "control"], capture_output=True, text=True, timeout=60, env=env)
    t.eq(r.stdout.strip(), "control 1", "control: without a platform the stand-in display records the connection (the test can see one)", r.stderr[-300:])
    for mode, label in (("env", "QT_QPA_PLATFORM=offscreen"), ("arg", "QApplication -platform offscreen")):
        r = subprocess.run([sys.executable, "-c", NO_DISPLAY, ROOT, TMP, mode], capture_output=True, text=True, timeout=120,
                           env=dict(env, NFUA_COMMON_DEBUG="1"))
        lines = r.stdout.strip().splitlines()
        t.ok(r.returncode == 0 and lines and lines[-1] == "hits 0",
             "%s: raise_window, every x11 call, keys, mouse, shot: NO connection to $DISPLAY" % label, (r.stdout[-300:] + " | " + r.stderr[-300:]))
        got = dict(eval(lines[0])) if len(lines) > 1 else {}
        t.ok(got.get("raise_window") is False and got.get("activate(winId)") is False and got.get("activate(real-looking id)") is False
             and got.get("Display().ok") is False and got.get("wm_running") is False and got.get("active_window") == 0,
             "...they answer as with no display at all (False / 0)", got)
        t.ok(all(got.get(k) == "refused" for k in ("keys.press", "keys.type_text", "keys.layouts", "mouse.click", "mouse.position", "hidden.shot", "hidden.wait_painted")),
             "...and the key, mouse and picture helpers refuse a display that is not the harness's Xvfb", got)
        t.ok("not on the xcb platform" in r.stderr, "...NFUA_COMMON_DEBUG=1 says why nothing was opened", r.stderr[-300:])
    from nfua_common import x11
    old = {k: os.environ.get(k) for k in ("QT_QPA_PLATFORM", "DISPLAY")}
    try:
        os.environ["DISPLAY"] = ":77777"
        for value, want in (("offscreen", ""), ("minimal", ""), ("offscreen:size=1x1", ""), ("xcb", ":77777"), ("wayland;xcb", ":77777")):
            os.environ["QT_QPA_PLATFORM"] = value
            t.eq(x11.default_display(), want, "default_display() with QT_QPA_PLATFORM=%s" % value)
        os.environ.pop("QT_QPA_PLATFORM")
        t.eq(x11.default_display(), ":77777", "default_display() with no Qt platform named (GTK, plain Python): $DISPLAY")
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        t.eq(x11.Display(":5").name, ":5", "a display the caller NAMES is still used offscreen")
        t.ok(x11.activate(5) is False and x11.activate(0) is False, "activate() refuses ids that cannot be X client windows (1, 2, 3...)")
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    from nfua_common.testing import offscreen
    e = {"DISPLAY": ":0", "SESSION_MANAGER": "x", "QT_SCREEN_SCALE_FACTORS": "2",
         "WINIT_X11_SCALE_FACTOR": "2", "CLAUDECODE": "1", "PATH": "/usr/bin"}
    offscreen.setup(sandbox=False, env=e)
    t.ok(not any(k in e for k in ("DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS", "WINIT_X11_SCALE_FACTOR", "CLAUDECODE"))
         and e["QT_QPA_PLATFORM"] == "offscreen",
         "offscreen.setup() drops DISPLAY, SESSION_MANAGER, QT_SCREEN_SCALE_FACTORS and WINIT_X11_SCALE_FACTOR", e)
    r = subprocess.run(["bash", "-c", '. nfua_common/testing/hidden.sh; DISPLAY=:0 SESSION_MANAGER=x QT_SCREEN_SCALE_FACTORS=2 WINIT_X11_SCALE_FACTOR=2 nfua_offscreen sh -c \'echo "${DISPLAY-none} ${SESSION_MANAGER-none} ${QT_SCREEN_SCALE_FACTORS-none} ${WINIT_X11_SCALE_FACTOR-none} $QT_QPA_PLATFORM"\''],
                       capture_output=True, text=True, cwd=ROOT)
    t.eq(r.stdout.strip(), "none none none none offscreen", "nfua_offscreen drops them too")


def test_0113():
    """0.1.13: a probe of the lifetime lock never stands in a start's way; status of a silent copy."""
    import fcntl
    run = os.path.join(TMP, "run")
    # ---- the holder's mark
    lp = os.path.join(run, "mark.lock")
    fd = instance.lock(path=lp)
    t.ok(fd is not None and instance.lock_pid(path=lp) == os.getpid(), "lock(): held, lock_pid() names the holder (also from its own process)")
    t0 = time.monotonic()
    t.ok(instance.lock(path=lp) is None and time.monotonic() - t0 < 0.03,
         "a second lock() against a real holder is refused at once (no retry wait)", time.monotonic() - t0)
    probe = os.open(lp, os.O_RDWR)
    try:
        fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
        shared = True
    except OSError:
        shared = False
    os.close(probe)
    t.ok(not shared, "(the flock itself is still held, as before 0.1.13)")
    os.close(fd)
    t.eq(instance.lock_pid(path=lp), None, "released: lock_pid() -> None (the stale pid in the file is not reported)")
    # ---- a holder from before 0.1.13 (flock only, no mark)
    old = os.open(lp, os.O_RDWR)
    fcntl.flock(old, fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.pwrite(old, b"4242\n", 0)
    os.ftruncate(old, 5)
    t.eq(instance.lock_pid(path=lp), 4242, "a holder older than 0.1.13 is still found")
    t0 = time.monotonic()
    got = instance.lock(path=lp)
    t.ok(got is None and 0.05 <= time.monotonic() - t0 < 0.5, "...and lock() against it gives up after its short retry", time.monotonic() - t0)
    t.ok(instance.lock(path=lp, wait=0) is None, "wait=0: one attempt, as before 0.1.13")
    os.close(old)
    # ---- a lock taken for an instant, exactly: held without a mark for 20 ms, then released
    ip = os.path.join(run, "instant.lock")
    brief = os.open(ip, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(brief, fcntl.LOCK_EX | fcntl.LOCK_NB)
    t.ok(instance.lock(path=ip, wait=0) is None, "a start that meets an instant probe: one attempt gives up (the defect)")
    timer = threading.Timer(0.02, lambda: fcntl.flock(brief, fcntl.LOCK_UN))
    timer.start()
    got = instance.lock(path=ip)
    timer.join()
    t.ok(got is not None and instance.lock_pid(path=ip) == os.getpid(), "...lock() waits the probe out and becomes the holder")
    os.close(got); os.close(brief)
    # ---- the same under load (the old probe, thousands a second) while starts happen
    hammer = ("import fcntl, os, sys, time\nfd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\nprint('go', flush=True)\n"
              "end = time.monotonic() + float(sys.argv[2])\n"
              "while time.monotonic() < end:\n"
              "    try:\n        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n    except OSError:\n        continue\n"
              "    for _ in range(200):\n        pass\n"
              "    fcntl.flock(fd, fcntl.LOCK_UN)\n    time.sleep(0.0001)\n")     # thousands of probes a second
    hp = os.path.join(run, "hammer.lock")
    procs = [subprocess.Popen([sys.executable, "-c", hammer, hp, "6"], stdout=subprocess.PIPE, text=True) for _ in range(2)]
    for pr in procs:
        pr.stdout.readline()
    once = retried = 0
    N = 1500
    for _ in range(N):
        a = instance.lock(path=hp, wait=0)
        if a is None:
            once += 1
        else:
            os.close(a)
        b = instance.lock(path=hp)
        if b is None:
            retried += 1
        else:
            os.close(b)
    for pr in procs:
        pr.kill(); pr.wait(); pr.stdout.close()
    t.ok(True, "(without the retry %d of %d starts met an instant probe and gave up)" % (once, N))
    t.eq(retried, 0, "lock() with its retry: no start of %d is lost to an instant probe" % N)
    # ---- the new probe, hammering, against starts and against other probes
    poll = ("import sys, time\nsys.path.insert(0, %r)\nfrom nfua_common import instance\nprint('go', flush=True)\nseen = 0\n"
            "end = time.monotonic() + float(sys.argv[2])\n"
            "while time.monotonic() < end:\n    seen += instance.lock_pid(path=sys.argv[1]) is not None\n"
            "print(seen, flush=True)\n" % ROOT)
    pp = os.path.join(run, "poll.lock")
    fd = instance.lock(path=pp)
    os.close(fd)                                    # the file holds a stale pid now, nobody holds the lock
    procs = [subprocess.Popen([sys.executable, "-c", poll, pp, "1.5"], stdout=subprocess.PIPE, text=True) for _ in range(3)]
    for pr in procs:
        pr.stdout.readline()
    seen = sum(int(pr.communicate()[0].strip() or 0) for pr in procs)
    t.eq(seen, 0, "three probes polling a free lock never take each other for a holder")
    procs = [subprocess.Popen([sys.executable, "-c", poll, pp, "30"], stdout=subprocess.PIPE, text=True) for _ in range(3)]
    for pr in procs:
        pr.stdout.readline()
    lost = 0
    for _ in range(1500):
        a = instance.lock(path=pp)
        if a is None:
            lost += 1
        else:
            os.close(a)
    fd = instance.lock(path=pp)
    held = [instance.lock(path=pp, wait=0) for _ in range(300)]
    for pr in procs:
        pr.kill(); pr.wait(); pr.stdout.close()
    t.eq(lost, 0, "1500 starts under three polling probes: every one gets the lock")
    t.ok(fd is not None and not any(h is not None for h in held), "...and while a copy holds it, polling probes never let a second one in")
    os.close(fd)
    # ---- status of a copy that holds the socket but is silent
    sp = os.path.join(run, "silent.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sp)
    srv.listen(8)                                   # connections are taken by the kernel, nobody answers
    keys = {"count": cli.Int(3, 0, 9, "count")}
    cfg = os.path.join(TMP, "silent.json")
    st = cli.status(keys, sp, cfg, timeout=0.3)
    t.ok(st["running"] is False and "did not answer" in st.get("note", "") and "answering" not in st,
         "status of a silent copy without running=: as before (running false + note)", st)
    lk = instance.lock(path=os.path.join(run, "silent.lock"))
    st = cli.status(keys, sp, cfg, timeout=0.3, running=lambda: instance.lock_pid(path=os.path.join(run, "silent.lock")),
                    stopped=lambda: {"windows": 0})
    t.eq((st["running"], st["pid"], st.get("answering"), st.get("note"), st["windows"], st["settings"]["count"]),
         (True, os.getpid(), False, "running but did not answer", 0, 3),
         "status of a silent copy with running=: running, its pid, answering false, the note")
    os.close(lk)
    st = cli.status(keys, sp, cfg, timeout=0.3, running=lambda: instance.lock_pid(path=os.path.join(run, "silent.lock")))
    t.ok(st["running"] is False and "holds the socket" in st.get("note", ""), "...and when the lock is free too: not running, the old note", st)
    out = io.StringIO()
    rc = cli.run_hooks(["--status"], "silent", keys, sp, cfg, out=out, running=lambda: 77)
    t.ok(rc == 0 and json.loads(out.getvalue())["answering"] is False, "run_hooks --status passes running= on for a silent copy")
    srv.close()
    os.unlink(sp)


STUB_APP = r"""
import os, resource, signal, sys
sys.path.insert(0, %r)
from nfua_common import instance
sock, counter, mode = sys.argv[1:4]
n = int(open(counter).read() or 0) + 1 if os.path.exists(counter) else 1
open(counter, "w").write(str(n))
open(counter + ".core", "w").write(str(resource.getrlimit(resource.RLIMIT_CORE)[0]))
def handler(line, pid):
    if line == "QUIT" and mode != "deaf":
        return "OK", srv.stop
srv = instance.SelectLineServer(sock, handler)
srv.listen()
srv.serve_forever()
if mode == "crash" and n %% 3 == 0:
    os.kill(os.getpid(), signal.SIGSEGV)          # the crash at exit
"""

LEAVE_APP = r"""
import atexit, os, sys, threading, time
sys.path.insert(0, %r)
from PyQt6.QtCore import QThread, QTimer
from PyQt6.QtWidgets import QApplication, QWidget
from nfua_common.qt import leave
out = sys.argv[1]
class Win(QWidget):
    def closeEvent(self, e):
        open(out + ".closed", "w").write("1")
class Worker(QThread):
    def run(self):
        while not self.isInterruptionRequested():
            time.sleep(0.01)
        open(out + ".qthread", "w").write("1")
def slow():
    time.sleep(0.3)
    open(out + ".thread", "w").write("1")
def main():
    app = QApplication(sys.argv[:1])
    win = Win(); win.show()
    w = Worker(); w.start()
    th = threading.Thread(target=slow); th.start()
    atexit.register(lambda: open(out + ".atexit", "w").write("1"))
    leave.at_exit(lambda: open(out + ".ours1", "w").write("1"))
    leave.at_exit(lambda: 1 / 0)
    leave.at_exit(lambda name: open(out + name, "w").write(str(os.path.exists(out + ".ours1"))), ".ours2")
    QTimer.singleShot(50, app.quit)
    app.exec()
    print("before", flush=False)
    try:
        return leave.leave(3, threads=[w, th, lambda: open(out + ".fn", "w").write("1")])
    finally:
        open(out + ".finally", "w").write("1")
rc = main()
print("returned", rc)
"""


def test_0114():
    """0.1.14: deliver's default, leaving without taking Qt apart, N quick starts and quits."""
    from nfua_common.testing import startquit
    run = os.path.join(TMP, "run")
    t0 = time.monotonic()
    t.ok(instance.deliver(os.path.join(run, "cold.sock"), "SHOW") is None and time.monotonic() - t0 < 0.5,
         "deliver() with nobody listening: None at once by default (was a 10 s wait)", time.monotonic() - t0)
    # ---- startquit: where it may run
    t.raises(startquit.Refused, lambda: startquit.run(["true"], n=1, sock="x", env={"DISPLAY": ":0"}), "startquit refuses the real desktop")
    t.raises(startquit.Refused, lambda: startquit.run(["true"], n=1, sock="x", env={}), "...and a place that is neither hidden nor offscreen")
    t.raises(startquit.Refused, lambda: startquit.run(["true"], n=1, window="X", env={"QT_QPA_PLATFORM": "offscreen", "DISPLAY": ":0"}),
             "...and the window way without the harness's own screen")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    stub = os.path.join(TMP, "stub_app.py")
    with open(stub, "w") as f:
        f.write(STUB_APP % ROOT)

    def go(mode, n, **kw):
        sock, counter = os.path.join(run, "stub-%s.sock" % mode), os.path.join(TMP, "stub-%s.count" % mode)
        return startquit.run([sys.executable, stub, sock, counter, mode], n=n, sock=sock, env=env, **kw), counter

    r, counter = go("clean", 6)
    t.ok(r["runs"] == 6 and not r["crashed"] and not r["stuck"] and r["codes"] == {0: 6}, "6 quick starts and quits of a clean app: all ended with 0", r)
    t.eq(open(counter + ".core").read(), "1", "the starts run with core dumps off (a crash found here leaves no dump)")
    t.ok(startquit.text(r).startswith("6 quick starts and quits in ") and "0 crashed, 0 stuck" in startquit.text(r), "text(): the one line", startquit.text(r))
    r, _ = go("crash", 7)
    t.ok(r["crashed"] == [(3, "SIGSEGV"), (6, "SIGSEGV")] and r["codes"] == {0: 5} and not r["stuck"],
         "an app that crashes while leaving, 2 runs of 7: both found, by run number and signal", r)
    t.ok("run 3 SIGSEGV" in startquit.text(r), "...and named in the line", startquit.text(r))
    r, _ = go("deaf", 1, exit_wait=0.5)
    t.ok(r["stuck"] == [(1, "still running 0.5 s after the quit")] and not r["crashed"], "an app that does not end is listed as stuck (and ended)", r)
    r = startquit.run([sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGABRT)"], n=1,
                      sock=os.path.join(run, "never.sock"), env=env, ready=5)
    t.eq(r["crashed"], [(1, "SIGABRT while starting")], "a crash before the app is up is found too")
    cmd = [sys.executable, "-m", "nfua_common.testing.startquit", "-n", "3", "--sock", os.path.join(run, "stub-crash.sock"), "--",
           sys.executable, stub, os.path.join(run, "stub-crash.sock"), os.path.join(TMP, "stub-cli.count"), "crash"]
    p = subprocess.run(cmd, capture_output=True, text=True, env=dict(env, PYTHONPATH=ROOT), cwd=ROOT)
    t.ok(p.returncode == 1 and p.stdout.startswith("FAIL 3 quick starts"), "the command: exit 1 and a FAIL line when a run crashed", (p.returncode, p.stdout, p.stderr[-300:]))
    p = subprocess.run(cmd, capture_output=True, text=True, env=dict(env, PYTHONPATH=ROOT, DISPLAY=":0", QT_QPA_PLATFORM="xcb"), cwd=ROOT)
    t.ok(p.returncode == 2 and "never the real desktop" in p.stderr, "the command refuses the real desktop with exit 2", (p.returncode, p.stderr[-200:]))
    # ---- qt.leave
    app = os.path.join(TMP, "leave_app.py")
    with open(app, "w") as f:
        f.write(LEAVE_APP % ROOT)
    out = os.path.join(TMP, "leave1")
    p = subprocess.run([sys.executable, app, out], capture_output=True, text=True, env=env, timeout=60)
    made = sorted(x.rpartition(".")[2] for x in os.listdir(TMP) if x.startswith("leave1."))
    t.eq(p.returncode, 3, "leave(3): the process ends with exit code 3", p.stderr[-300:])
    t.eq(made, ["closed", "fn", "ours1", "ours2", "qthread", "thread"],
         "leave(): workers ended (QThread, thread, function), open window closed, at_exit functions ran; no finally, "
         "and NOT the atexit module's functions (PyQt's exit hook is one of them)")
    t.eq(open(os.path.join(TMP, "leave1.ours2")).read(), "False", "at_exit functions run newest first, an exception in one does not stop the rest")
    t.ok("ZeroDivisionError in an at_exit function" in p.stderr, "...and is named on stderr", p.stderr[-200:])
    t.ok("before" in p.stdout and "returned" not in p.stdout, "...output written before is flushed, nothing runs after it", p.stdout)
    out = os.path.join(TMP, "leave2")
    p = subprocess.run([sys.executable, app, out], capture_output=True, text=True, env=dict(env, NFUA_COMMON_LEAVE="return"), timeout=60)
    made = sorted(x.rpartition(".")[2] for x in os.listdir(TMP) if x.startswith("leave2."))
    t.ok(p.returncode >= 0 and "returned 3" in p.stdout and "finally" in made and "thread" in made,
         "NFUA_COMMON_LEAVE=return: leave() returns rc (for tests that call main() themselves)", (p.returncode, p.stdout, made))


def test_0116():
    """0.1.16: the hook words over the app's own transport (a function in place of the socket path)."""
    keys = {"count": cli.Int(3, 0, 9, "count"), "name": cli.Text("x", "a name"), "clear": cli.Action("clear")}
    cfg = os.path.join(TMP, "transport.json")
    state = {"count": 3, "name": "x"}
    seen = []

    def app_side(line):                               # what the running app does with a line
        return cli.serve_hook(line, keys, settings=lambda: dict(state), apply=lambda k, v: state.__setitem__(k, v),
                              state=lambda: {"visible": True}, pid=4321, do=lambda name, arg: {"cleared": 2})

    def send(line, timeout):
        seen.append((line.split(" ")[0], timeout))
        return app_side(line)

    def run(sock, *args):
        out, err = io.StringIO(), io.StringIO()
        rc = cli.run_hooks(list(args), "busapp", keys, sock, cfg, out=out, err=err)
        return rc, out.getvalue().strip(), err.getvalue().strip()

    rc, out, _ = run(send, "--status")
    st = json.loads(out)
    t.ok(rc == 0 and st["running"] is True and st["pid"] == 4321 and st["settings"]["count"] == 3 and st["visible"] is True,
         "run_hooks with a transport function: --status is the running app's answer", st)
    t.eq(run(send, "--set", "count", "7")[:2], (0, "7"), "--set goes through the function")
    t.ok(state["count"] == 7 and not os.path.exists(cfg), "...the app applied it, the file was not written behind its back", state)
    t.eq(run(send, "--get", "count")[:2], (0, "7"), "--get reads through it")
    rc, out, _ = run(send, "--set", "count=2", "name=abc")
    t.ok(rc == 0 and json.loads(out) == {"count": 2, "name": "abc"} and state == {"count": 2, "name": "abc"}, "--set K=V K=V (SETMANY) through it", out)
    rc, out, err = run(send, "--set", "count", "99")
    t.ok(rc == 1 and state["count"] == 2 and "count" in err, "a value out of range is refused before anything is sent", err)
    rc, out, _ = run(send, "--do", "clear")
    t.ok(rc == 0 and json.loads(out) == {"cleared": 2}, "--do through it", out)
    t.eq(sorted({w for w, _ in seen}), ["DO", "SET", "SETMANY", "STATUS"], "the function got the four wire lines, each with a time limit")
    t.ok(all(isinstance(tm, (int, float)) and tm > 0 for _, tm in seen), "...with a time limit each")
    rc, out, _ = run(lambda line, timeout: None, "--set", "count", "5")
    t.ok(rc == 0 and out == "5" and json.load(open(cfg))["count"] == 5, "the function says None (not running): the file is written, as with a socket")
    st = cli.status(keys, lambda line, timeout: "", cfg, running=lambda: 77)
    t.eq((st["running"], st["pid"], st.get("answering")), (True, 77, False), "the function says \"\" (no answer) + running=: running, not answering")
    rc, out, err = run(lambda line, timeout: "", "--set", "count", "6")
    t.ok(rc == 1 and "did not answer" in err, "...and --set is refused with 'did not answer'", err)
    # the region file needs the variable EMPTY (the harness pins en_US)
    r = subprocess.run(["bash", "-c", '. nfua_common/testing/hidden.sh; NFUA_SHELL_REGION= nfua_offscreen sh -c \'echo "[${NFUA_SHELL_REGION-unset}]"\'; '
                        'unset NFUA_SHELL_REGION; nfua_offscreen sh -c \'echo "[${NFUA_SHELL_REGION-unset}]"\''], capture_output=True, text=True, cwd=ROOT)
    t.eq(r.stdout.split(), ["[]", "[en_US:en_US]"], "NFUA_SHELL_REGION= (empty) reaches the test through nfua_offscreen; unset is pinned to en_US")


MODE_APP = r"""
import json, os, sys
sys.path.insert(0, %r)
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QWidget
from nfua_common import theme
from nfua_common.qt import mode as qmode
app = QApplication(sys.argv[:1])
win = QWidget(); win.show()
log = []
def restyle(c, m):
    log.append([m, c["window"], app.palette().color(QPalette.ColorRole.Window).name(), app.palette().color(QPalette.ColorRole.WindowText).name()])
stop = qmode.follow(app, restyle, which="apps")
plain = []
theme.on_change(lambda: plain.append(theme.mode("shell")))
steps = [lambda: theme.set_mode(apps="light"), lambda: theme.set_mode(shell="light"), lambda: theme.set_mode(apps="dark"),
         lambda: open(theme.mode_file(), "w").write("not json"), lambda: (stop(), theme.set_mode(apps="light"))]
def step():
    if steps:
        steps.pop(0)()
        QTimer.singleShot(500, step)
    else:
        print(json.dumps({"log": log, "plain": plain, "file": theme.mode_file(), "modes": theme.modes()}), flush=True)
        app.quit()
QTimer.singleShot(200, step)
app.exec()
os._exit(0)
"""


def test_0118():
    """0.1.18: the shell-wide dark / light mode (theme.mode, the file, the pin, on_change, qt.mode)."""
    old = {k: os.environ.get(k) for k in ("NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE")}
    try:
        os.environ.pop("NFUA_SHELL_THEME", None)
        f = os.path.join(TMP, "mode", "theme.json")
        os.environ["NFUA_SHELL_THEME_FILE"] = f
        t.eq((theme.mode(), theme.mode("shell"), theme.is_light()), ("dark", "dark", False), "no file: dark for apps and shell (the look before the switch)")
        t.eq(theme.mode_file(), f, "$NFUA_SHELL_THEME_FILE names the file")
        m = theme.set_mode(apps="light")
        t.eq((m["apps"], m["shell"], m["settings"], m["pinned"]), ("light", "dark", {"apps": "light", "shell": None}, False),
             "set_mode(apps='light') writes the file (its folder too); the other key stays unset = dark")
        t.eq(json.load(open(f)), {"apps": "light"}, "...the file holds only what was chosen")
        with open(f, "w") as fh:
            json.dump({"apps": "light", "shell": "light", "accent": "#ff0000"}, fh)
        t.eq((theme.mode("apps"), theme.mode("shell")), ("light", "light"), "a change of the file is seen at the next call (no restart)")
        theme.set_mode(shell="dark")
        t.eq(json.load(open(f)), {"apps": "light", "shell": "dark", "accent": "#ff0000"}, "set_mode keeps keys it does not know")
        t.raises(ValueError, lambda: theme.set_mode(apps="blue"), "set_mode refuses anything but dark / light")
        t.raises(ValueError, lambda: theme.mode("windows"), "mode() refuses an unknown part")
        for text in ('{"apps": "LIGHT", "shell": 1}', "[1, 2]", "not json", ""):
            with open(f, "w") as fh:
                fh.write(text)
            t.eq((theme.mode("apps"), theme.mode("shell")), ("dark", "dark"), "a bad value or a broken file means dark: %r" % text)
        theme.set_mode(apps="light")
        t.eq(json.load(open(f)), {"apps": "light"}, "set_mode replaces a broken file")
        t.ok(theme.colours_now("apps") is theme.LIGHT and theme.colours_now("shell") is theme.DARK, "colours_now(): the table of the mode in force")
        # the pin
        os.environ["NFUA_SHELL_THEME"] = "dark"
        t.eq((theme.mode("apps"), theme.modes()["pinned"]), ("dark", True), "$NFUA_SHELL_THEME=dark pins the mode: the file is not read")
        os.environ["NFUA_SHELL_THEME"] = "light:dark"
        t.eq((theme.mode("apps"), theme.mode("shell")), ("light", "dark"), "the pin as apps:shell")
        os.environ["NFUA_SHELL_THEME"] = "light"
        t.eq((theme.mode("apps"), theme.mode("shell")), ("light", "light"), "one word pins both")
        os.environ["NFUA_SHELL_THEME"] = ""
        t.eq(theme.mode("apps"), "light", "the pin EMPTY: the file is read again")
        os.environ.pop("NFUA_SHELL_THEME")
        # named colours, plain values
        d, l = theme.named("dark"), theme.named("light")
        t.eq(sorted(d), ["accent", "accent_text", "accent_text_bg", "border", "dim_text", "disabled", "hover", "pane", "selection", "text", "window"], "named(): the names of the contract (nine + the accent text pair of 0.1.19)")
        t.eq((d["window"], d["text"], l["window"], l["text"], l["pane"], d["accent"], l["accent"]),
             ("#202020", "#ffffff", "#f0f0f0", "#000000", "#ffffff", "#0078d7", "#0078d7"), "...dark and light values")
        t.eq(theme.named(), l, "named() without a mode: the one in force")
        for mname, n in (("dark", d), ("light", l)):
            t.ok(theme.contrast(n["text"], n["window"]) >= 7 and theme.contrast(n["text"], n["pane"]) >= 7
                 and theme.contrast(n["dim_text"], n["window"]) >= 4.5 and theme.contrast(n["text"], n["selection"]) >= 4.4
                 and theme.contrast(n["text"], n["hover"]) >= 4.5, "%s: text is readable on window, pane, hover and selection" % mname)
        t.eq((round(theme.contrast("#000000", "#ffffff")), round(theme.contrast("#777777", "#777777"))), (21, 1), "contrast(): 21 for black on white, 1 for the same colour")
        t.ok(set(theme.LIGHT) == set(theme.DARK), "LIGHT has every role DARK has")
        css = theme.gtk_css("light")
        t.ok(css.startswith("@define-color nfua_window #f0f0f0;\n") and css.count("@define-color") == len(theme.NAMED), "gtk_css(): the named colours as @define-color lines", css[:80])
        t.eq(theme.status_fields("apps"), {"theme": "light", "theme_which": "apps"}, "status_fields(): an app with both looks")
        t.eq(theme.status_fields("apps", has_light=False),
             {"theme": "dark", "theme_which": "apps", "theme_wanted": "light", "theme_note": "no light look yet"},
             "status_fields(has_light=False): stays dark and says so")
        t.eq(theme.status_fields("shell", has_light=False), {"theme": "dark", "theme_which": "shell"}, "...nothing to say while dark is wanted")
        r = subprocess.run([sys.executable, "-m", "nfua_common.theme", "--json"], capture_output=True, text=True, cwd=ROOT,
                           env=dict(os.environ, PYTHONPATH=ROOT))
        j = json.loads(r.stdout)
        t.ok(j["modes"]["apps"] == "light" and j["named"]["dark"]["window"] == "#202020" and len(j["light"]) == len(theme.LIGHT),
             "python3 -m nfua_common.theme --json: modes and both tables for readers that are not Python")
        r = subprocess.run([sys.executable, "-m", "nfua_common.theme", "--mode", "shell"], capture_output=True, text=True, cwd=ROOT,
                           env=dict(os.environ, PYTHONPATH=ROOT))
        t.eq(r.stdout.strip(), "dark", "--mode shell")
        # live, in a Qt app: follow() and on_change()
        os.remove(f)
        script = os.path.join(TMP, "mode_app.py")
        with open(script, "w") as fh:
            fh.write(MODE_APP % ROOT)
        r = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        try:
            got = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            got = {"log": [], "plain": [], "err": r.stderr[-400:]}
        t.eq(got["log"], [["dark", "#202020", "#202020", "#ffffff"], ["light", "#f0f0f0", "#f0f0f0", "#000000"], ["dark", "#202020", "#202020", "#ffffff"]],
             "qt.mode.follow(): palette + restyle now, after light, after dark; not for a change of the OTHER key, a broken file, or after stop()", got)
        t.eq(got["plain"], ["dark", "light", "light", "dark", "dark"], "theme.on_change(): called for every change of the file", got.get("plain"))
        from nfua_common.testing import offscreen
        e = {"PATH": "/usr/bin"}
        offscreen.setup(sandbox=False, env=e)
        t.eq(e.get("NFUA_SHELL_THEME"), "dark", "offscreen.setup() pins the mode to dark")
        e = {"PATH": "/usr/bin", "NFUA_SHELL_THEME": "light"}
        offscreen.setup(sandbox=False, env=e)
        t.eq(e.get("NFUA_SHELL_THEME"), "light", "...unless the suite asked for another")
        r = subprocess.run(["bash", "-c", '. nfua_common/testing/hidden.sh; unset NFUA_SHELL_THEME; nfua_offscreen sh -c \'echo "[$NFUA_SHELL_THEME]"\'; '
                            'NFUA_SHELL_THEME=light nfua_noscreen sh -c \'echo "[$NFUA_SHELL_THEME]"\'; NFUA_SHELL_THEME= nfua_offscreen sh -c \'echo "[${NFUA_SHELL_THEME-unset}]"\''],
                           capture_output=True, text=True, cwd=ROOT)
        t.eq(r.stdout.split(), ["[dark]", "[light]", "[]"], "nfua_offscreen / nfua_noscreen pin dark, pass a suite's own choice on, empty stays empty")
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        theme._mode_cache.update(sig=None, pin=None, modes=None)


WATCH_GC = """
import gc, json, os, resource, sys, time
resource.setrlimit(resource.RLIMIT_CORE, (1, 1))          # a crash here must leave no dump (1 byte: not even the journal)
sys.path.insert(0, %r)
from PyQt6.QtCore import QCoreApplication
from nfua_common import theme
app = QCoreApplication(sys.argv)
def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
out = {"calls": 0, "late": 0, "inside": 0, "moved": []}
state = {"on": False}
def cb():
    out["calls" if state["on"] else "late"] += 1
for rnd in range(6):
    a, b = ("light", "dark") if rnd %% 2 == 0 else ("dark", "light")
    stop = theme.on_change(cb); state["on"] = True
    theme.set_mode(apps=a)
    pump(0.3)
    theme.set_mode(shell=a)                               # a change still pending when stopping
    stop(); state["on"] = False
    stop()                                                # twice is harmless
    del stop
    gc.collect()
    theme.set_mode(apps=b)
    pump(0.3)
    gc.collect()
# stopping from inside the callback
def once():
    out["inside"] += 1
    theme.off_change(once)
theme.on_change(once)
theme.set_mode(apps="light", shell="light"); pump(0.3)
gc.collect()
theme.set_mode(apps="dark", shell="dark"); pump(0.3)
# the file variable changes while a callback listens
other = os.path.join(os.path.dirname(os.path.dirname(theme.mode_file())), "other", "theme.json")
def moved():
    out["moved"].append([theme.mode(), os.path.basename(os.path.dirname(theme.mode_file()))])
theme.on_change(moved)
os.makedirs(os.path.dirname(other))
with open(other, "w") as fh:
    json.dump({"apps": "light"}, fh)
os.environ["NFUA_SHELL_THEME_FILE"] = other
out["rewatch"] = theme.rewatch() == other
pump(0.2)
theme.set_mode(apps="dark"); pump(0.3)                    # a change of the NEW file is seen
theme.off_change(moved)
out["idle"] = theme.rewatch() is None and theme._mode_watch["impl"] is None
print(json.dumps(out), flush=True)
os._exit(0)
"""


def test_0119():
    """0.1.19: stopping theme.on_change is safe (the Explorer's segfault), rewatch(), accent_text_bg."""
    f = os.path.join(TMP, "mode19", "one", "theme.json")
    script = os.path.join(TMP, "watch_gc.py")
    with open(script, "w") as fh:
        fh.write(WATCH_GC % ROOT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", NFUA_SHELL_THEME_FILE=f)
    env.pop("NFUA_SHELL_THEME", None)
    env.pop("DISPLAY", None)
    r = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=120, env=env)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"err": r.stderr[-400:]}
    t.eq(r.returncode, 0, "on_change stopped, gc.collect(), the file changes, only processEvents pumped: no crash (0.1.18: segfault)", r.stderr[-300:])
    t.eq((got.get("calls"), got.get("late")), (6, 0), "...one call per change while listening, none after the stop function", got)
    t.eq(got.get("inside"), 1, "off_change from inside the callback: called once, never again", got)
    t.eq(got.get("moved"), [["light", "other"], ["dark", "other"]], "rewatch() after $NFUA_SHELL_THEME_FILE changed: the callback is told, later changes of the NEW file are seen", got)
    t.ok(got.get("rewatch") and got.get("idle"), "rewatch() returns the path watched; None while nobody listens", got)
    d, l = theme.named("dark"), theme.named("light")
    t.eq((d["accent_text_bg"], l["accent_text_bg"], d["accent_text"], l["accent_text"]), ("#0078d7", "#0067c0", "#ffffff", "#ffffff"),
         "accent_text_bg / accent_text: the fill under text on the accent colour (dark keeps the accent itself)")
    t.ok(theme.contrast(l["accent_text"], l["accent_text_bg"]) >= 4.5 and theme.contrast("#ffffff", theme.LIGHT["accent"]) < 4.5,
         "light: white on accent_text_bg passes 4.5 (on the accent itself it is 4.499)")
    t.ok("@define-color nfua_accent_text_bg #0067c0;" in theme.gtk_css("light"), "gtk_css() carries the pair")



PIN_APP = """
import json, os, sys, time
sys.path.insert(0, %r)
from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication, QCheckBox, QRadioButton, QStyle, QStyleOptionButton
from nfua_common import theme
from nfua_common.qt import marks, mode as qmode
app = QApplication(sys.argv)
def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
out = {"log": []}
def restyle(c, m):
    out["log"].append([m, c["window"]])
cfg = {"theme": "light"}
f = qmode.follow(app, restyle, which="apps", pin=lambda: cfg.get("theme"))
out["first"] = [f.mode, f.setting, f.status_fields()]
theme.set_mode(apps="light"); pump(0.3)                   # pinned light: the shell agreeing changes nothing
theme.set_mode(apps="dark"); pump(0.3)                    # ...nor the shell going dark
cfg["theme"] = "dark"; out["apply"] = f.apply()           # the user chose Dark in the app
cfg["theme"] = "follow"; f.apply()                        # shell is dark: no change
theme.set_mode(apps="light"); pump(0.3)                   # follows now
out["set_pin"] = f.set_pin("dark")                        # a plain value in place of the function
theme.set_mode(apps="dark"); pump(0.3)
f.set_pin(None); f.apply(force=True)                      # force: restyle although the mode is the same
out["status"] = f.status_fields()
out["palette"] = app.palette().window().color().name()
f()                                                       # stop, as the plain function did
theme.set_mode(apps="light"); pump(0.3)
plain = qmode.follow(app, restyle)                        # without a pin: as before
out["plain"] = [plain.mode, plain.setting, plain.status_fields()]
plain.stop()
# indicators at 2x
m = theme.scaled(2)
mk = marks.files(m["indicator"], theme.DARK["field_text"], folder=%r)
again = marks.files(m["indicator"], theme.DARK["field_text"], folder=%r)
from PyQt6.QtGui import QImage
img = QImage(mk["check"])
out["mark"] = [img.width(), img.height(), mk == again, sorted(os.path.basename(v) for v in mk.values()),
               sum(1 for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).alpha() > 128) > 20]
def box(sheet, cls=QCheckBox, se=QStyle.SubElement.SE_CheckBoxIndicator):
    app.setStyleSheet(sheet)
    w = cls("Text"); w.setChecked(True); w.resize(w.sizeHint()); w.ensurePolished()
    o = QStyleOptionButton(); w.initStyleOption(o)
    r = w.style().subElementRect(se, o, w)
    pic = w.grab().toImage()
    return [r.width(), r.height()], pic
size1, _ = box(theme.style_sheet(scale=2, font="Arial", font_px=12))
size2, pic = box(theme.style_sheet(scale=2, font="Arial", font_px=12, indicators=True, **mk))
size3, _ = box(theme.style_sheet(scale=2, font="Arial", font_px=12, indicators=True, **mk), QRadioButton, QStyle.SubElement.SE_RadioButtonIndicator)
out["boxes"] = [size1, size2, size3]
out["tick_drawn"] = sum(1 for x in range(4, 26) for y in range(pic.height()) if pic.pixelColor(x, y).name() == "#ffffff") > 20
print(json.dumps(out), flush=True)
os._exit(0)
"""


def test_0120():
    """0.1.20: an app's own Follow / Dark / Light switch (theme.mode_for, follow(pin=)), scaled
    check-box and radio indicators, "starting" in cli.status."""
    old = {k: os.environ.get(k) for k in ("NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE")}
    try:
        os.environ["NFUA_SHELL_THEME"] = "light:dark"
        t.eq([theme.mode_for(v) for v in ("follow", None, "dark", "light", "blue", "")], ["light", "light", "dark", "light", "light", "light"],
             "mode_for(setting): dark / light pin, anything else follows the shell")
        t.eq(theme.mode_for("follow", "shell"), "dark", "...of the part asked for")
        t.eq(theme.status_fields("apps", setting="dark"), {"theme": "dark", "theme_which": "apps", "theme_setting": "dark"}, "status_fields(setting='dark'): shows the pin")
        t.eq(theme.status_fields("apps", setting="follow"), {"theme": "light", "theme_which": "apps", "theme_setting": "follow"}, "...'follow': the shell's mode")
        t.eq(theme.status_fields("apps", setting="junk")["theme_setting"], "follow", "...a bad value reads follow")
        t.eq(theme.status_fields("apps"), {"theme": "light", "theme_which": "apps"}, "...without a setting: as in 0.1.18")
        t.eq(theme.status_fields("shell", has_light=False, setting="light"),
             {"theme": "dark", "theme_which": "shell", "theme_setting": "light", "theme_wanted": "light", "theme_note": "no light look yet"},
             "...an app without a light look and its switch on Light says so")
        # indicators, plain text
        base = theme.style_sheet()
        t.ok("::indicator:checked" not in base and "QCheckBox" not in base, "style_sheet(): no check-box rules unless asked (no pixel changes for existing apps)")
        q = theme.style_sheet(indicators=True, indicator_form="plain")
        t.ok(q.startswith(base) and "QCheckBox::indicator, QAbstractItemView::indicator, QRadioButton::indicator { width:13px; height:13px; border:1px solid #d6d6d6; background:#191919; }" in q
             and "QRadioButton::indicator { border-radius:7px; }" in q, "style_sheet(indicators=True): 13 px box, 1 px outline, round radio button", q[len(base):][:300])
        q2 = theme.style_sheet(indicators=True, indicator_form="plain", scale=2, light=True, check="/c/check.png", dot="/c/dot.png")
        t.ok("width:26px; height:26px; border:2px solid #171717; background:#ffffff;" in q2 and "border-radius:15px" in q2
             and "QCheckBox::indicator:checked, QAbstractItemView::indicator:checked { image:url(/c/check.png); }" in q2 and "QRadioButton::indicator:checked { image:url(/c/dot.png); }" in q2,
             "...scale=2, light: every length doubled, the mark pictures named", q2[-700:])
        t.eq((theme.scaled(1.5)["indicator"], theme.scaled(2)["indicator_spacing"]), (20, 12), "METRICS: indicator 13, indicator_spacing 6, scaled like the rest")
        # live, in a Qt app
        os.environ.pop("NFUA_SHELL_THEME")
        f = os.path.join(TMP, "mode20", "theme.json")
        os.environ["NFUA_SHELL_THEME_FILE"] = f
        script = os.path.join(TMP, "pin_app.py")
        marks_dir = os.path.join(TMP, "marks")
        with open(script, "w") as fh:
            fh.write(PIN_APP % (ROOT, marks_dir, marks_dir))
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_ENABLE_HIGHDPI_SCALING="0")
        env.pop("DISPLAY", None)
        for k in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_QPA_PLATFORMTHEME"):
            env.pop(k, None)
        r = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=120, env=env)
        try:
            got = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            got = {"err": r.stderr[-600:]}
        t.eq(got.get("first"), ["light", "light", {"theme": "light", "theme_which": "apps", "theme_setting": "light"}],
             "follow(pin=function): the app's switch on Light shows light although the shell is dark", got)
        t.eq(got.get("log"), [["light", "#f0f0f0"], ["dark", "#202020"], ["light", "#f0f0f0"], ["dark", "#202020"], ["dark", "#202020"], ["light", "#f0f0f0"]],
             "...restyle: pinned light (shell changes ignored), switch to Dark, Follow + shell light, set_pin('dark'), forced, then a new follow without pin; nothing after stop", got.get("log"))
        t.eq((got.get("apply"), got.get("set_pin"), got.get("palette")), ("dark", "dark", "#202020"), "apply() and set_pin() return the mode shown; the palette follows")
        t.eq(got.get("status"), {"theme": "dark", "theme_which": "apps"}, "set_pin(None): no switch any more, the status has no theme_setting")
        t.eq(got.get("plain"), ["light", "follow", {"theme": "light", "theme_which": "apps"}], "follow() without pin: as before; the result is still callable to stop")
        t.eq(got.get("mark"), [26, 26, True, ["check-ffffff-26-v2.png", "dot-ffffff-26-v2.png"], True], "marks.files(): 26 px pictures, drawn once, named by colour and size", got.get("mark"))
        b = got.get("boxes") or [None, None, None]
        t.ok(b[0] is not None and b[0][0] < 26, "model B without the rules: the check box stays small (the gap the Task Scheduler found)", b)
        t.eq(b[1:], [[30, 30], [30, 30]], "...with indicators=True at scale 2: 26 px + 2 px outline each side, check box and radio button", b)
        t.ok(got.get("tick_drawn"), "...the tick is painted in the checked box")
        # "starting" in cli.status
        from nfua_common import cli
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            keys = {"x": cli.Bool(False, "x")}
            nosock = os.path.join(TMP, "none.sock")
            st = cli.status(keys, nosock, None, running=lambda: child.pid, stopped=lambda: {"visible": False})
            t.eq((st["running"], st["pid"], st.get("starting"), st.get("visible"), "answering" in st), (True, child.pid, True, False, False),
                 "cli.status: the lock names a young process and nobody listens yet: 'starting': true", st)
            old_s, cli.STARTING_SECONDS = cli.STARTING_SECONDS, 0.0
            st = cli.status(keys, nosock, None, running=lambda: child.pid)
            cli.STARTING_SECONDS = old_s
            t.ok(st["running"] and "starting" not in st, "...an older process that does not listen: as before, no 'starting'", st)
            st = cli.status(keys, None, None, running=lambda: child.pid)
            t.ok(st["running"] and "starting" not in st, "...an app without a socket (a watcher) is never 'starting'", st)
            st = cli.status(keys, lambda line, timeout: "", None, running=lambda: child.pid)
            t.ok(st.get("answering") is False and "starting" not in st, "...a silent copy stays 'answering': false", st)
            st = cli.status(keys, nosock, None)
            t.eq((st["running"], "starting" in st), (False, False), "...nothing running: unchanged")
        finally:
            child.kill()
            child.wait()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        theme._mode_cache.update(sig=None, pin=None, modes=None)



ACCENT_APP = """
import json, os, sys
sys.path.insert(0, %r)
from PyQt6.QtWidgets import QApplication, QCheckBox, QRadioButton, QStyle, QStyleOptionButton, QWidget
from nfua_common import theme
from nfua_common.qt import marks
app = QApplication(sys.argv)
folder = %r
out = {}
for mode, c in (("dark", theme.DARK), ("light", theme.LIGHT)):
    m = theme.scaled(2)
    mk = marks.for_sheet(c, m["indicator"], folder=folder)
    out[mode + " keys"] = sorted(mk)
    out[mode + " 2x"] = all(os.path.exists(v[:-4] + "@2x.png") for v in mk.values())
    app.setStyleSheet(theme.style_sheet(scale=2, font="Arial", font_px=12, light=(mode == "light"), indicators=True, **mk))
    res = {}
    for name, cls, on, en in (("ticked", QCheckBox, True, True), ("unticked", QCheckBox, False, True), ("dis_ticked", QCheckBox, True, False),
                              ("dis", QCheckBox, False, False), ("radio", QRadioButton, True, True), ("dis_radio", QRadioButton, True, False)):
        holder = QWidget(); holder.setStyleSheet("background:%%s;" %% c["window"])
        w = cls("Text", holder); w.setChecked(on); w.setEnabled(en); w.resize(w.sizeHint()); holder.resize(w.size())
        o = QStyleOptionButton(); w.initStyleOption(o)
        se = QStyle.SubElement.SE_CheckBoxIndicator if cls is QCheckBox else QStyle.SubElement.SE_RadioButtonIndicator
        r = w.style().subElementRect(se, o, w)
        img = holder.grab().toImage()
        cy = r.top() + r.height() // 2
        res[name] = {"edge": img.pixelColor(r.left(), cy).name(), "fill": img.pixelColor(r.left() + 4, r.top() + 4).name(),
                     "centre": img.pixelColor(r.left() + r.width() // 2, cy).name(), "w": r.width()}
    from PyQt6.QtWidgets import QListWidget, QListWidgetItem
    from PyQt6.QtCore import Qt
    lw = QListWidget(); lw.resize(300, 120)
    lw.setStyleSheet("QListWidget::item { padding:4px 6px; }")   # rows tall enough for the box: Qt does not grow them
    for text, st in (("~/Documents", Qt.CheckState.Checked), ("~/Music", Qt.CheckState.Unchecked)):
        it = QListWidgetItem(text, lw); it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable); it.setCheckState(st)
    lw.show(); app.processEvents()
    img = lw.grab().toImage()
    rows = []
    for i in range(2):
        rr = lw.visualItemRect(lw.item(i))
        y = rr.top() + rr.height() // 2
        xs = [x for x in range(rr.left(), rr.left() + 60) if img.pixelColor(x + lw.viewport().x(), y + lw.viewport().y()).name() in (c["accent"], c["box_border"])]
        rows.append({"first": xs[0] - rr.left() if xs else None, "colour": img.pixelColor(xs[0] + lw.viewport().x(), y + lw.viewport().y()).name() if xs else None,
                     "width": (xs[-1] - xs[0] + 1) if xs else 0})
    res["list"] = rows
    lw.close()
    out[mode] = res
print(json.dumps(out), flush=True)
os._exit(0)
"""


def test_0121():
    """0.1.21: the shared check boxes and radio buttons in the accent form (the Event Viewer's,
    the shell's look) by default; the plain form of 0.1.20 on request."""
    d, l = theme.DARK, theme.LIGHT
    t.eq([d[k] for k in ("box_border", "box_bg", "box_hover", "box_disabled", "box_disabled_bg")], ["#c8c8c8", "#1a1a1a", "#ffffff", "#555555", "#2b2b2b"],
         "DARK: the box roles (the Event Viewer's values)")
    t.eq([l[k] for k in ("box_border", "box_bg", "box_hover", "box_disabled", "box_disabled_bg")], ["#333333", "#ffffff", "#0078d7", "#bfbfbf", "#f0f0f0"],
         "LIGHT: the box roles")
    q = theme.indicator_qss(d, check="/c.png", dot="/d.png", dot_disabled="/dd.png")
    for rule in ("QCheckBox::indicator, QAbstractItemView::indicator, QRadioButton::indicator { width:13px; height:13px; border:1px solid #c8c8c8; background:#1a1a1a; }",
                 "QCheckBox::indicator:hover, QAbstractItemView::indicator:hover, QRadioButton::indicator:hover { border-color:#ffffff; }",
                 "QCheckBox::indicator:checked, QAbstractItemView::indicator:checked { background:#0078d7; border-color:#0078d7; image:url(/c.png); }",
                 "QRadioButton::indicator:checked { border-color:#0078d7; image:url(/d.png); }",
                 "QCheckBox::indicator:disabled, QAbstractItemView::indicator:disabled, QRadioButton::indicator:disabled { border-color:#555555; background:#2b2b2b; }",
                 "QCheckBox::indicator:checked:disabled, QAbstractItemView::indicator:checked:disabled { background:#555555; border-color:#555555; }",
                 "QRadioButton::indicator:checked:disabled { border-color:#555555; image:url(/dd.png); }"):
        t.ok(rule in q, "accent form (default): " + rule.split("{")[0].strip(), q)
    t.ok(theme.style_sheet(indicators=True).endswith(theme.indicator_qss(d)), "style_sheet(indicators=True) uses the accent form")
    t.ok("background:%s; border-color:%s" % (l["accent"], l["accent"]) in theme.indicator_qss(l), "...light: the light table's accent")
    t.ok("field_border_hover" not in q and "#d6d6d6" not in q and "image:url(/dd.png)" not in theme.indicator_qss(d, form="plain", dot_disabled="/dd.png"),
         "plain form only on request (0.1.20's rules)")
    t.raises(ValueError, lambda: theme.indicator_qss(d, form="round"), "an unknown form is refused")
    own = {"text": "#eeeeee", "text_disabled": "#777777", "accent": "#ff0000"}
    t.ok("background:#ff0000" in theme.indicator_qss(own) and "#c8c8c8" in theme.indicator_qss(own), "an app's own smaller table: its accent, the library's box roles for what it lacks")
    folder = os.path.join(TMP, "marks21")
    script = os.path.join(TMP, "accent_app.py")
    with open(script, "w") as fh:
        fh.write(ACCENT_APP % (ROOT, folder))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_ENABLE_HIGHDPI_SCALING="0")
    for k in ("DISPLAY", "QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_QPA_PLATFORMTHEME"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=120, env=env)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"err": r.stderr[-600:]}
    t.eq((got.get("dark keys"), got.get("light 2x")), (["check", "dot", "dot_disabled"], True), "marks.for_sheet(): check, dot, dot_disabled, each with an @2x twin", got)
    for mode, c in (("dark", d), ("light", l)):
        g = got.get(mode) or {}
        t.eq({k: g.get(k, {}).get("fill") for k in ("ticked", "unticked", "dis_ticked", "dis")},
             {"ticked": c["accent"], "unticked": c["box_bg"], "dis_ticked": c["box_disabled"], "dis": c["box_disabled_bg"]},
             "%s, drawn at scale 2: ticked box filled with the accent, unticked box_bg, disabled ticked box_disabled, disabled box_disabled_bg" % mode, g)
        t.eq((g.get("radio", {}).get("edge"), g.get("radio", {}).get("centre"), g.get("dis_radio", {}).get("edge"), g.get("dis_radio", {}).get("centre")),
             (c["accent"], c["accent"], c["box_disabled"], c["box_disabled"]), "%s: selected radio button: accent ring and accent dot; disabled: grey ring and dot" % mode, g)
        t.eq(g.get("ticked", {}).get("w"), 30, "%s: 26 px + 2 px outline each side at scale 2" % mode)
        lst = g.get("list") or [{}, {}]
        t.eq([(row.get("colour"), row.get("width")) for row in lst], [(c["accent"], 30), (c["box_border"], 30)],
             "%s: a QListWidget's ticks: ticked = accent box, unticked = box_border outline, 30 px at scale 2 (Search's Locations list)" % mode, lst)


def test_0122():
    """0.1.22: shell-wide font smoothing: the setting file, its pin, the fontconfig edit."""
    from nfua_common import fonts
    saved = {k: os.environ.pop(k, None) for k in (fonts.ENV_PIN, fonts.ENV_FILE)}
    try:
        p = fonts.setting_file()
        from nfua_common import paths
        t.eq(p, paths.shell_file("fonts.json"), "setting file beside theme.json (nfua_common.paths)")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p):
            os.remove(p)
        t.eq(fonts.smoothing(), "on", "no file and no fontconfig choice = on (0.2.11: the distro default)")
        t.eq(fonts.setting()["written"], None, "no file: written None")
        for text, want in (('{"smoothing": "on"}', "on"), ('{"smoothing": "off"}', "off"), ('{"smoothing": "ON"}', "on"),
                           ('{"smoothing": 1}', "on"), ("[1]", "on"), ("broken", "on"), ('{"other": 1}', "on")):
            with open(p, "w") as f:
                f.write(text)
            os.utime(p, ns=(time.time_ns(), time.time_ns()))
            t.eq(fonts.smoothing(), want, "file %s -> %s" % (text, want))
        t.eq(fonts.set_smoothing("on")["smoothing"], "on", "set_smoothing on")
        t.eq(json.load(open(p)), {"other": 1, "smoothing": "on"}, "the setting added, other keys kept")
        t.ok(fonts.is_smooth(), "is_smooth after on")
        t.eq(fonts.status_fields(), {"font_smoothing": "on"}, "status_fields")
        config.merge_write(p, {"later": 5})
        t.eq(fonts.set_smoothing("off")["smoothing"], "off", "set_smoothing off")
        t.eq(json.load(open(p)), {"other": 1, "smoothing": "off", "later": 5}, "other keys kept")
        with open(p, "w") as f:
            f.write("broken")
        fonts.set_smoothing("on")
        t.eq(json.load(open(p)), {"smoothing": "on"}, "a broken file is replaced by the setting")
        fonts.set_smoothing("off")
        for bad in ("yes", True, None, "On"):
            try:
                fonts.set_smoothing(bad)
                t.ok(False, "set_smoothing(%r) refused" % (bad,))
            except ValueError:
                t.ok(True, "set_smoothing(%r) refused" % (bad,))
        os.environ[fonts.ENV_PIN] = "on"
        t.eq(fonts.smoothing(), "on", "pin on wins over the file")
        t.ok(fonts.setting()["pinned"], "pinned reported")
        os.environ[fonts.ENV_PIN] = "bad"
        t.eq(fonts.smoothing(), "off", "bad pin = off")
        del os.environ[fonts.ENV_PIN]
        other = os.path.join(TMP, "other-fonts.json")
        with open(other, "w") as f:
            f.write('{"smoothing": "on"}')
        os.environ[fonts.ENV_FILE] = other
        t.eq((fonts.setting_file(), fonts.smoothing()), (other, "on"), "NFUA_SHELL_FONTS_FILE moves the file")
        del os.environ[fonts.ENV_FILE]
        t.eq(fonts.smoothing(), "off", "back to the normal file")
        # the harness pins: offscreen.setup / nfua_noscreen give "off" (this suite runs under nfua_noscreen)
        t.eq(saved[fonts.ENV_PIN], "off", "the screenless harness pins NFUA_SHELL_FONT_SMOOTHING=off")

        # fontconfig: today's file (copy of 2026-11-16) round-trips byte for byte
        today = open(os.path.join(ROOT, "tests", "fixtures", "fonts.conf.2026-11-16")).read()
        t.eq(fonts.fontconfig_values(today), {"antialias": "false", "hinting": "true", "hintstyle": "hintslight", "rgba": "none"},
             "today's fonts.conf read")
        off = fonts.fontconfig_with(today, fonts.WANT["off"]["fontconfig"])
        t.eq(off, today.replace("<const>hintslight</const>", "<const>hintfull</const>"),
             "0.2.41: off on today's file = only hintslight -> hintfull (until 0.2.40: byte-identical, slight hinting kept)")
        on = fonts.fontconfig_with(today, fonts.WANT["on"]["fontconfig"])
        t.eq(fonts.fontconfig_values(on)["antialias"], "true", "on: antialias true")
        t.eq(fonts.fontconfig_values(on)["hintstyle"], "hintslight", "on: hintstyle kept")
        t.eq(len(today) - len(on), 1, "on: only false->true changed (one character shorter)")
        t.eq(on.replace("<bool>true</bool>\n  </edit>\n </match>\n</fontconfig>", "<bool>false</bool>\n  </edit>\n </match>\n</fontconfig>"),
             today, "on: the change is the last block's value only")
        t.eq(fonts.fontconfig_with(on, fonts.WANT["off"]["fontconfig"]), off, "on then off = off exactly")
        t.eq(fonts.fontconfig_with(off, fonts.WANT["on"]["fontconfig"]), on, "off then on = on exactly (slight hinting back)")
        t.eq(on.count("<bool>true</bool>"), today.count("<bool>true</bool>") + 1, "embolden blocks untouched")
        bare = fonts.fontconfig_with(None, fonts.WANT["on"]["fontconfig"])
        t.eq(fonts.fontconfig_values(bare), {"antialias": "true", "hintstyle": "hintslight"}, "no file: minimal file with the blocks")
        nohint = "<fontconfig>\n</fontconfig>\n"
        t.eq(fonts.fontconfig_values(fonts.fontconfig_with(nohint, {"antialias": "false"})), {"antialias": "false"},
             "missing block appended")
        cond = '<fontconfig><match target="font"><test name="family"><string>X</string></test><edit mode="assign" name="antialias"><bool>true</bool></edit></match></fontconfig>'
        t.eq(fonts.fontconfig_values(cond), {}, "a conditional antialias block is not the global one")
        try:
            fonts.fontconfig_with("<notfontconfig/>", {"antialias": "true"})
            t.ok(False, "a file without </fontconfig> is refused")
        except ValueError:
            t.ok(True, "a file without </fontconfig> is refused")
        t.eq(fonts._display_key(":0.0"), fonts._display_key(":0"), ":0.0 and :0 are one display")
        t.ok(fonts._display_key(":99") != fonts._display_key(":0"), ":99 is another display")
        t.eq(fonts.xresources_values(), None, "no DISPLAY: X resources not read")
        st = fonts.layers()
        t.eq(st["fontconfig"]["file"], os.path.join(os.environ["XDG_CONFIG_HOME"], "fontconfig", "fonts.conf"),
             "layers() reads the sandbox's fonts.conf")
        t.eq(st["xresources"]["agree"], None, "no display: X resources do not count")

        # the guard of nfua-fonts (0.1.22): a test never changes the real session
        real = REAL_HOME
        sand = {"HOME": os.environ["HOME"], "XDG_CONFIG_HOME": os.environ["XDG_CONFIG_HOME"], "DISPLAY": ":99",
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/nfua-private/bus"}
        t.eq(fonts.guard(sand), "sandbox", "guard: sandbox HOME + private display + private bus = sandbox")
        t.eq(fonts.guard(dict(sand, DISPLAY="")), "sandbox", "guard: sandbox without a display = sandbox")
        for change, why in (({"DISPLAY": ":0"}, "sandbox HOME on :0"), ({"DISPLAY": ":0.0"}, "sandbox HOME on :0.0"),
                            ({"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/%d/bus" % os.getuid()}, "sandbox HOME on the real bus"),
                            ({"DBUS_SESSION_BUS_ADDRESS": ""}, "sandbox HOME, no bus address (falls back to the real one)"),
                            ({"XDG_CONFIG_HOME": os.path.join(real, ".config")}, "sandbox HOME with the real config folder"),
                            ({"HOME": real, "XDG_CONFIG_HOME": ""}, "real HOME without the launcher"),
                            ({"HOME": real, "XDG_CONFIG_HOME": "", "NFUA_FONTS_LAUNCHER": "1", "NFUA_COMMON_RESTART_TEST": "1"},
                             "real HOME through the launcher but from a test (restart test mode)"),
                            ({"HOME": real, "XDG_CONFIG_HOME": "", "NFUA_FONTS_LAUNCHER": "1", "NFUA_SHELL_FONT_SMOOTHING": "off"},
                             "real HOME through the launcher but pinned (a harness)"),
                            ({"HOME": real, "XDG_CONFIG_HOME": "/tmp/x", "NFUA_FONTS_LAUNCHER": "1"}, "real HOME with another config folder")):
            try:
                fonts.guard(dict(sand, **change))
                t.ok(False, "guard refuses: " + why)
            except fonts.Refused:
                t.ok(True, "guard refuses: " + why)
        t.eq(fonts.guard({"HOME": real, "DISPLAY": ":0", "NFUA_FONTS_LAUNCHER": "1",
                          "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/%d/bus" % os.getuid()}), "real",
             "guard: the real session through the launcher, no test marks = real (only judged, nothing run)")
        r = subprocess.run([sys.executable, "-m", "nfua_common.fonts", "--smoothing", "on"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, HOME=real, XDG_CONFIG_HOME="", PYTHONPATH=ROOT))
        t.eq(r.returncode, 3, "the command, real HOME, without the launcher: refused with exit 3", r.stderr)
        r = subprocess.run([sys.executable, "-m", "nfua_common.fonts", "--bogus"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PYTHONPATH=ROOT))
        t.eq(r.returncode, 2, "a bad argument: exit 2")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_0123():
    """0.1.23: the shell-wide scale setting, desktop_scale / screen_or_shell, the sign-in step's text."""
    from nfua_common import fonts, signin
    keys = (scale.ENV_SCALE_PIN, scale.ENV_SCALE_FILE) + scale.QT_SCALE_VARS + ("GDK_SCALE",)
    saved = {k: os.environ.pop(k, None) for k in keys}
    try:
        p = scale.shell_scale_file()
        from nfua_common import paths
        t.eq(p, paths.shell_file("scale.json"), "scale.json beside theme.json (nfua_common.paths)")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p):
            os.remove(p)
        t.eq(scale.shell_scale(), 2.0, "no file = 2 (today)")
        t.eq(scale.shell_scale_if_set(), None, "no file: shell_scale_if_set None")
        t.eq(scale.desktop_scale(ask_xfconf=False), 1.0, "no file, no variables: desktop_scale's default as before")
        t.eq((scale.screen_or_shell(3840), scale.screen_or_shell(1920)), (2.0, 1.0), "no file: screen_or_shell = the screen guess")
        for text, want in (('{"scale": 1}', 1.0), ('{"scale": 2}', 2.0), ('{"scale": 1.5}', 1.5), ('{"scale": "1.25"}', 1.25),
                           ('{"scale": 1.3}', 1.25), ('{"scale": 9}', 4.0), ('{"scale": 0.5}', 1.0), ('{"scale": 0}', 2.0),
                           ('{"scale": true}', 2.0), ('{"scale": "big"}', 2.0), ('{"scale": NaN}', 2.0), ("[1]", 2.0),
                           ("broken", 2.0), ('{"other": 1}', 2.0)):
            with open(p, "w") as f:
                f.write(text)
            os.utime(p, ns=(time.time_ns(), time.time_ns()))
            t.eq(scale.shell_scale(), want, "file %s -> %s" % (text, want))
        with open(p, "w") as f:
            f.write('{"scale": 1}')
        os.utime(p, ns=(time.time_ns(), time.time_ns()))
        t.eq((scale.screen_or_shell(3840), scale.desktop_scale(ask_xfconf=False)), (1.0, 1.0),
             "with a file: screen_or_shell and desktop_scale take it (the screen guess is no longer the last word)")
        os.environ["QT_SCREEN_SCALE_FACTORS"] = "2"
        t.eq(scale.desktop_scale(ask_xfconf=False), 2.0, "the session's Qt variable still wins over the file")
        os.environ.pop("QT_SCREEN_SCALE_FACTORS")
        t.eq(scale.set_shell_scale(2)["scale"], 2.0, "set_shell_scale 2")
        t.eq(json.load(open(p)), {"scale": 2}, "stored as a whole number: {\"scale\": 2}")
        config.merge_write(p, {"later": 5})
        scale.set_shell_scale("1.5")
        t.eq(json.load(open(p)), {"scale": 1.5, "later": 5}, "other keys kept")
        with open(p, "w") as f:
            f.write("broken")
        scale.set_shell_scale(1)
        t.eq(json.load(open(p)), {"scale": 1}, "a broken file is replaced by the setting")
        for bad in ("big", True, None, 0, float("nan")):
            try:
                scale.set_shell_scale(bad)
                t.ok(False, "set_shell_scale(%r) refused" % (bad,))
            except ValueError:
                t.ok(True, "set_shell_scale(%r) refused" % (bad,))
        t.eq(scale.status_fields(), {"shell_scale": 1.0}, "status_fields")
        os.environ[scale.ENV_SCALE_PIN] = "2.5"
        t.eq((scale.shell_scale(), scale.shell_scale_setting()["pinned"]), (2.5, True), "the pin wins over the file")
        os.environ.pop(scale.ENV_SCALE_PIN)
        os.remove(p)
        t.eq(scale.STEPS, (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0),
             "0.2.33: the scales Settings offers, 100 % to 300 % in 25 % steps")
        t.eq(scale.STAGE1, scale.STEPS, "the old name STAGE1 is the same list (was (1, 2) until 0.2.32)")
        # the sign-in step's text (0.2.40: no cursor theme readable here = the exact 32 x S; 0.2.54: WINIT_X11_SCALE_FACTOR)
        os.environ["XCURSOR_PATH"] = os.path.join(TMP, "no-cursor-themes")
        t.eq(signin.sh_lines(2.0), "export QT_SCREEN_SCALE_FACTORS='2;2;2;2;2;2;2;2'\nexport XCURSOR_SIZE=64\nexport WINIT_X11_SCALE_FACTOR=2\n",
             "S=2: the exports of today's ~/.xsessionrc line, the factor once per screen slot (0.2.37), cursor 64 (0.2.40), winit 2 (0.2.54)")
        t.eq(signin.sh_lines(1.0), "export QT_SCREEN_SCALE_FACTORS='1;1;1;1;1;1;1;1'\nexport XCURSOR_SIZE=32\nexport WINIT_X11_SCALE_FACTOR=1\n", "S=1")
        t.eq(signin.sh_lines(2.5), "export QT_SCREEN_SCALE_FACTORS='2.5;2.5;2.5;2.5;2.5;2.5;2.5;2.5'\nexport XCURSOR_SIZE=80\nexport WINIT_X11_SCALE_FACTOR=2.5\nexport QT_FONT_DPI=96\n", "S=2.5")
        t.eq((signin.theme_for(2.0), signin.theme_for(1.0), signin.theme_for(1.5)),
             ("NFUA", "NFUA-100", "NFUA-150"), "theme names per scale")
        t.eq(signin.our_bases()[0], "NFUA", "our theme is NFUA; its old names come from the legacy table")
        t.eq([signin.base_of(n) for n in signin.our_bases()[1:]], signin.our_bases()[1:],
             "...a current theme of an old name keeps its family")
        tg = signin.targets(1.5, "Other", state={})
        t.eq(tg[signin.DPI_KEY], ("int", "144"), "1.5: /Xft/DPI 144 dpi")
        t.ok(("xfwm4", "/general/theme") not in tg, "a theme not ours: never in the targets")
        t.ok(signin.DPI_KEY not in signin.targets(2.0, "Other", state={}), "a whole scale: /Xft/DPI not touched")
        t.eq(signin.targets(2.0, "Other", state={"dpi_written": True, "dpi_before": ["empty", None]})[signin.DPI_KEY],
             ("remove", None), "a whole scale after a fractional one: the own DPI value removed")
        # the command
        real = os.path.realpath(REAL_HOME)
        r = subprocess.run([sys.executable, "-m", "nfua_common.signin", "--sh"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, HOME=real, XDG_CONFIG_HOME="", XDG_STATE_HOME="", PYTHONPATH=ROOT))
        t.eq((r.returncode, r.stdout), (3, ""), "--sh, real HOME, without the launcher: refused (exit 3), nothing printed", r.stderr)
        t.ok(not os.environ.get("NFUA_FONTS_LAUNCHER")
             and not os.environ.get("NFUA_SCALE_LAUNCHER"), "no launcher variable in the test environment")
        r = subprocess.run([sys.executable, "-m", "nfua_common.signin", "--bogus"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PYTHONPATH=ROOT))
        t.eq(r.returncode, 2, "a bad argument: exit 2")
        # require_harness: the harness marks, a by-hand run refused, every test file covered
        from nfua_common import testing
        t.eq(testing.harness_problems(os.environ), [], "this suite runs inside its harness (nfua_noscreen sets NFUA_HARNESS)")
        t.eq(len(testing.harness_problems({"DISPLAY": ":0", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"})), 3,
             "a plain shell: no mark, :0, the real bus = three problems")
        t.eq(len(testing.harness_problems({"NFUA_HARNESS": "noscreen"})), 1, "a mark without any bus address is still refused")
        byhand = {k: v for k, v in os.environ.items() if k != "NFUA_HARNESS"}
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "hidden_scale.py")], capture_output=True, text=True,
                           timeout=60, env=dict(byhand, DISPLAY=":0", DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/%d/bus" % os.getuid()))
        t.ok(r.returncode == 2 and "refusing to run outside the test harness" in r.stderr and not r.stdout,
             "a test file run by hand stops at once (exit 2), nothing done", (r.returncode, r.stderr[-200:]))
        import glob as _glob
        missing = []
        for f in sorted(_glob.glob(os.path.join(ROOT, "tests", "*.py"))):
            text = open(f, encoding="utf-8").read()
            if "nfua_common" in text and "require_harness()" not in text and testing.EXEMPT_MARK not in text:
                missing.append(os.path.basename(f))
        t.eq(missing, [], "every library test file calls require_harness() or carries the exempt line")
        try:
            signin.guard({"HOME": real, "DISPLAY": ":0", "NFUA_SCALE_LAUNCHER": "1", "W": "/x"})
            t.ok(False, "guard: real HOME + launcher + a test mark refused (only judged, nothing run)")
        except fonts.Refused:
            t.ok(True, "guard: real HOME + launcher + a test mark refused (only judged, nothing run)")
        t.eq(signin.guard({"HOME": real, "DISPLAY": ":0", "NFUA_SCALE_LAUNCHER": "1"}), "real",
             "guard: the launcher alone = real (only judged, nothing run)")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_0124():
    """0.1.24: nfua_common.taskbar without a screen: the path, geometry() parsing, workarea() fallbacks."""
    from nfua_common import taskbar
    saved = os.environ.pop(taskbar.ENV_FILE, None)
    try:
        from nfua_common import legacy
        t.eq(taskbar.geometry_file(), os.path.join(legacy.xdg_dir("runtime", "nfua/taskbar"), "geometry.json"),
             "the path is under this run's runtime folder (never the real /run/user here)")
        p = os.path.join(TMP, "tb", "geometry.json")
        os.environ[taskbar.ENV_FILE] = p
        t.eq((taskbar.geometry(), taskbar.workarea()), (None, None), "no file and no display: None, None")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        g = {"version": 1, "edge": "top", "workarea": [0, 92, 3840, 2068], "parts": {"clock": [1, 2, 3, 4]}, "new": 1}
        with open(p, "w") as f:
            json.dump(g, f)
        t.eq(taskbar.geometry(), g, "a good file, unknown keys kept")
        t.eq((taskbar.edge(), taskbar.part("clock"), taskbar.part("start"), taskbar.workarea()),
             ("top", [1, 2, 3, 4], None, [0, 92, 3840, 2068]), "edge / part / workarea from the file")
        for bad in ('{"workarea": [1, 2, 3]}', '{"workarea": "x"}', '{"workarea": [true, 0, 1, 1]}'):
            with open(p, "w") as f:
                f.write(bad)
            t.eq(taskbar.workarea(), None, "a bad workarea %s: the fallbacks (none here)" % bad)
        t.eq(taskbar.POPUPS_OPEN, {"bottom": "up", "top": "down", "left": "right", "right": "left"}, "popups_open per edge")
        try:
            taskbar.watch(lambda g: None, flavour="tk", path=p)
            t.ok(False, "watch: an unknown flavour refused")
        except ValueError:
            t.ok(True, "watch: an unknown flavour refused")
    finally:
        if saved is None:
            os.environ.pop(taskbar.ENV_FILE, None)
        else:
            os.environ[taskbar.ENV_FILE] = saved


def test_0125():
    """0.1.25: restart with a fixed unit name survives systemd's "already loaded" (stand-in
    systemctl / systemd-run first on PATH, a fake user manager; real systemd is never asked)."""
    import shutil
    stub = os.path.join(TMP, "sd-stub")
    run = os.path.join(TMP, "sd-run")
    os.makedirs(os.path.join(run, "systemd"), exist_ok=True)
    open(os.path.join(run, "systemd", "private"), "w").close()
    os.makedirs(stub, exist_ok=True)
    log = os.path.join(stub, "calls")
    with open(os.path.join(stub, "systemctl"), "w") as f:
        f.write('#!/bin/sh\necho "systemctl $*" >> "%s"\n'
                'case "$*" in *"show -p LoadState"*)\n'
                '  n=$(cat "%s/loaded" 2>/dev/null || echo 0)\n'
                '  if [ "$n" -gt 0 ]; then echo $((n-1)) > "%s/loaded"; echo loaded; else echo not-found; fi;;\n'
                'esac\nexit 0\n' % (log, stub, stub))
    with open(os.path.join(stub, "systemd-run"), "w") as f:
        f.write('#!/bin/sh\necho "systemd-run $*" >> "%s"\n'
                'for a in "$@"; do case "$a" in --unit=*) u=${a#--unit=};; esac; done\n'
                'n=$(cat "%s/taken-$u" 2>/dev/null || echo 0)\n'
                'if [ "$n" -gt 0 ]; then echo $((n-1)) > "%s/taken-$u"\n'
                '  echo "Failed to start transient service unit: Unit $u.service was already loaded or has a fragment file." >&2; exit 1; fi\n'
                'if [ -e "%s/noconnect" ]; then echo "Failed to connect to bus" >&2; exit 1; fi\n'
                'exit 0\n' % (log, stub, stub, stub))
    for n in ("systemctl", "systemd-run"):
        os.chmod(os.path.join(stub, n), 0o755)
    saved = {k: os.environ.get(k) for k in ("PATH", restart.TEST)}
    os.environ["PATH"] = stub + ":" + os.environ["PATH"]
    os.environ.pop(restart.TEST, None)
    try:
        t.eq((shutil.which("systemctl"), shutil.which("systemd-run")),
             (os.path.join(stub, "systemctl"), os.path.join(stub, "systemd-run")), "the stand-ins are what runs")
        env = {"HOME": os.environ["HOME"], "XDG_RUNTIME_DIR": run, "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + run + "/bus",
               "PATH": os.environ["PATH"], "DISPLAY": ":99"}
        t.ok(restart.have_user_manager(env), "the fake user manager counts as one")

        def calls(clear=True):
            try:
                out = open(log).read().splitlines()
            except OSError:
                out = []
            if clear and os.path.exists(log):
                os.remove(log)
            return out

        def setn(name, n):
            with open(os.path.join(stub, name), "w") as f:
                f.write(str(n))

        # stop_unit waits until the unit is gone
        setn("loaded", 3)
        t.ok(restart.stop_unit("nfua-x", env=env, settle=3.0), "stop_unit: waits until LoadState is not-found")
        c = calls()
        t.ok(c[0].startswith("systemctl --user stop nfua-x.service nfua-x-[0-9]*.service") and
             sum("LoadState" in x for x in c) == 4, "stop, then the name and its fallback copies; asked 4 times", c)
        setn("loaded", 1000)
        t0 = time.time()
        t.eq(restart.stop_unit("nfua-x", env=env, settle=0.5), False, "stop_unit: a unit that stays loaded: False after the bound")
        t.ok(time.time() - t0 < 2.5, "and the wait is bounded", round(time.time() - t0, 2))
        setn("loaded", 0)
        calls()
        # "already loaded" once: the same fixed name again after a reset
        setn("taken-nfua-x", 1)
        ok, detail = restart.start_unit(["/bin/true"], "nfua-x", env=env)
        c = calls()
        runs = [x for x in c if x.startswith("systemd-run")]
        t.eq((ok, detail, len(runs)), (True, "unit nfua-x", 2), "already loaded once: cleared, started under its own name", c)
        # always taken: the fallback name, never down
        setn("taken-nfua-x", 1000)
        ok, detail = restart.start_unit(["/bin/true"], "nfua-x", env=env, restart_on_failure=True)
        c = calls()
        runs = [x for x in c if x.startswith("systemd-run")]
        t.ok(ok and "nfua-x-" in detail and "fallback" in detail and "--unit=nfua-x-" in runs[-1]
             and "Restart=on-failure" in runs[-1], "the name stays taken: started as nfua-x-<time> with the same options", (detail, runs))
        setn("taken-nfua-x", 0)
        # restart(): old copy quits, the name is taken once, the new copy comes up
        state = {"alive": True}
        setn("taken-nfua-x", 1)
        ok, detail = restart.restart(["/bin/true"], "nfua-x", env=env, quit=lambda: state.update(alive=False),
                                     alive=lambda: state["alive"], ready=lambda: True)
        t.eq((ok, detail), (True, "unit nfua-x"), "restart(): through one 'already loaded'", calls())
        # another failure: reported, no fallback
        open(os.path.join(stub, "noconnect"), "w").close()
        ok, detail = restart.start_unit(["/bin/true"], "nfua-x", env=env)
        c = calls()
        t.ok(not ok and "connect" in detail and sum(x.startswith("systemd-run") for x in c) == 1,
             "another systemd-run error: reported, no retry, no fallback name", (detail, c))
        os.remove(os.path.join(stub, "noconnect"))
        # fixed=False is never stopped by pattern
        ok, detail = restart.start_unit(["/bin/true"], "nfua-y", env=env, fixed=False)
        t.ok(ok and not any("stop" in x for x in calls()), "fixed=False: no stop at all")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_0126():
    """0.1.26: embed.parse; the sweep of leftover throwaway folders; leave / qt_exit remove the
    offscreen folders and end without PyQt's teardown."""
    from nfua_common import embed
    a = ["run.py", "--embed-into", "0x400010", "x.txt", "--embed-top=4194311", "--", "--embed-into", "7"]
    sp = embed.parse(a)
    t.eq((sp.slot, sp.top, a), (0x400010, 4194311, ["run.py", "x.txt", "--", "--embed-into", "7"]),
         "embed.parse: both forms removed, nothing after a lone -- touched")
    a = ["run.py", "--show"]
    t.eq((embed.parse(a), a), (None, ["run.py", "--show"]), "embed.parse: not embedded -> None, argv as it was")
    a = ["run.py", "--embed-top", "5"]
    t.eq((embed.parse(a), a), (None, ["run.py"]), "only --embed-top: None (no slot), the option still removed")
    for bad in (["--embed-into"], ["--embed-into", "zz"], ["--embed-into=0"], ["--embed-into", "-3"]):
        try:
            embed.parse(["run.py"] + bad)
            t.ok(False, "embed.parse %r: ValueError" % bad)
        except ValueError:
            t.ok(True, "embed.parse %r: ValueError" % bad)

    # ---- leftovers / sweep, on stand-in folders (tmp= / cache= parameters)
    from nfua_common.testing import offscreen
    root = os.path.join(TMP, "sweep")
    tmpd, cache = os.path.join(root, "tmp"), os.path.join(root, "cache")
    old = time.time() - 7200

    def mk(p, age=True, inner=None):
        os.makedirs(p, exist_ok=True)
        if inner:
            with open(os.path.join(p, inner), "w") as f:
                f.write("x")
        for top, dirs, files in os.walk(p, topdown=False):
            for n in files + dirs:
                if age:
                    os.utime(os.path.join(top, n), (old, old))
        if age:
            os.utime(p, (old, old))
        return p
    r_old = mk(os.path.join(tmpd, "nfua-run-aaaaaaaa"), inner="bus")
    r_new = mk(os.path.join(tmpd, "nfua-run-bbbbbbbb"), age=False)
    r_cwd = mk(os.path.join(tmpd, "nfua-run-cccccccc"))
    r_env = mk(os.path.join(tmpd, "nfua-run-dddddddd"))
    r_fd = mk(os.path.join(tmpd, "nfua-run-eeeeeeee"), inner="held")
    outside = mk(os.path.join(root, "outside"), inner="precious")
    os.symlink(outside, os.path.join(tmpd, "nfua-run-link0000"))
    o_old = mk(os.path.join(cache, "x-test", "off-aaaaaaaa", "home", ".config"), inner="c")
    o_old = os.path.dirname(os.path.dirname(o_old))
    for top, dirs, files in os.walk(o_old, topdown=False):
        for n in dirs + files:
            os.utime(os.path.join(top, n), (old, old))
    os.utime(o_old, (old, old))
    o_deep = mk(os.path.join(cache, "x-test", "off-bbbbbbbb", "home"))
    with open(os.path.join(o_deep, "fresh"), "w") as f:
        f.write("now")
    o_deep = os.path.dirname(o_deep)
    os.utime(o_deep, (old, old))
    keep1 = mk(os.path.join(cache, "x-test", "keep-me"))
    keep2 = mk(os.path.join(cache, "notest", "off-cccccccc"))
    holders = [subprocess.Popen(["sleep", "60"], cwd=r_cwd),
               subprocess.Popen(["sleep", "60"], env=dict(os.environ, XDG_RUNTIME_DIR=r_env)),
               subprocess.Popen(["sleep", "60"], stdin=open(os.path.join(r_fd, "held")))]
    try:
        time.sleep(0.2)
        got = sorted(offscreen.leftovers(tmp=tmpd, cache=cache))
        t.eq(got, sorted(os.path.realpath(p) for p in (r_old, o_old)),
             "leftovers: only old, unused nfua-run-* / <x>-test/off-* folders (not new, not deep-new, not in use "
             "by cwd / environment / open file, no link, no other names)")
        gone = offscreen.sweep(tmp=tmpd, cache=cache)
        t.ok(not os.path.exists(r_old) and not os.path.exists(o_old) and len(gone) == 2,
             "sweep removes exactly those", gone)
        t.ok(all(os.path.exists(p) for p in (r_new, r_cwd, r_env, r_fd, o_deep, keep1, keep2,
                                              os.path.join(outside, "precious"))),
             "everything else is still there (the link's target untouched)")
    finally:
        for h in holders:
            h.kill()
            h.wait()

    # ---- leave.leave and testing.qt_exit end through os._exit and still remove offscreen's folders
    child = os.path.join(TMP, "exit_child.py")
    with open(child, "w") as f:
        f.write(r"""import os, sys
sys.path.insert(0, %r)
from nfua_common.testing import offscreen
how = sys.argv[1]
tmp = offscreen.setup(app="nfua-common", sandbox=how != "bare")
run = os.environ["XDG_RUNTIME_DIR"]
print("FOLDERS", tmp or run, run, flush=True)
from PyQt6.QtWidgets import QApplication, QMainWindow, QDialog, QLineEdit
from PyQt6.QtCore import QThread
app = QApplication(sys.argv)
wins = [QMainWindow() for _ in range(3)]
for w in wins:
    w.setCentralWidget(QLineEdit("x"))
    w.show()
d = QDialog(wins[0]); d.show()
th = QThread(); th.start()
app.processEvents()
from nfua_common.testing.check import Checks
from nfua_common import testing
t = Checks("child")
t.ok(True, "one")
if how == "fail":
    t.ok(False, "two")
if how in ("ok", "fail", "bare"):
    testing.qt_exit(t, threads=[th])
elif how == "code":
    testing.qt_exit(7, threads=[th])
elif how == "leave":
    from nfua_common.qt import leave
    leave.leave(3, threads=[th])
print("NOT REACHED")
""" % ROOT)
    import resource

    def child_run(how):
        env = dict(os.environ)
        if how == "bare":
            env.pop("XDG_RUNTIME_DIR", None)       # sandbox=False makes a /tmp/nfua-run-* folder then
        r = subprocess.run([sys.executable, child, how], capture_output=True, text=True, timeout=60, env=env,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (1, 1)))
        folders = [l.split()[1:] for l in r.stdout.splitlines() if l.startswith("FOLDERS")]
        return r, (folders[0] if folders else [])
    for how, rc, line in (("ok", 0, "1 passed, 0 failed"), ("fail", 1, "1 passed, 1 failed"),
                          ("code", 7, None), ("leave", 3, None), ("bare", 0, "1 passed, 0 failed")):
        r, fold = child_run(how)
        t.ok(r.returncode == rc and (line is None or line in r.stdout) and "NOT REACHED" not in r.stdout,
             "%s: exit %d%s, never returns" % (how, rc, ", the result line reaches a pipe" if line else ""),
             (r.returncode, r.stdout[-300:], r.stderr[-300:]))
        if how == "bare":
            t.ok(len(fold) == 2 and os.path.basename(fold[1]).startswith("nfua-run-"), "bare: the runtime folder is a nfua-run-* one", fold)
        t.ok(len(fold) == 2 and not any(os.path.exists(p) for p in fold),
             "%s: offscreen.setup's sandbox and runtime folder are removed (os._exit skips atexit)" % how, fold)
    crashed = []
    for i in range(15):
        r, _ = child_run("ok")
        if r.returncode != 0:
            crashed.append(r.returncode)
    t.eq(crashed, [], "15 runs ending in qt_exit with 3 windows, a dialog and a running QThread: none crashed")


def test_0127():
    """0.1.27: no root for tests: the sudo shim of every harness."""
    import shutil
    from nfua_common import testing
    from nfua_common.testing import offscreen
    fake = os.path.join(TMP, "fake-shim")
    os.makedirs(fake, exist_ok=True)
    with open(os.path.join(fake, "sudo"), "w") as f:
        f.write("#!/bin/sh\necho fake-shim \"$@\"\nexit 1\n")
    os.chmod(os.path.join(fake, "sudo"), 0o755)
    here = shutil.which("sudo")
    t.ok(here is not None and os.path.realpath(here) != "/usr/bin/sudo" and os.environ.get("NFUA_TEST_NO_ROOT") == "1",
         "inside nfua_noscreen: `sudo` is a shim, not /usr/bin/sudo, and NFUA_TEST_NO_ROOT=1", (here, os.environ.get("NFUA_TEST_NO_ROOT")))
    src = {"NFUA_TEST_SUDO_SHIM": fake, "NFUA_TEST_NO_ROOT": "1", "NFUA_TEST_ROOT": "fonts,install", "NFUA_TEST_ROOT_LOG": "/x/log", "OTHER": "1"}
    t.eq(testing.sudo_shim(src), (fake, {k: src[k] for k in testing.ROOT_VARS}),
         "shim named by nfua-shell --test: that folder, the four variables unchanged")
    default = testing.default_shim() if testing._shim_ok(testing.default_shim()) else testing.FALLBACK_SHIM
    for what, src in (("not set", {}), ("a folder without sudo", {"NFUA_TEST_SUDO_SHIM": TMP, "NFUA_TEST_ROOT": "all"})):
        folder, v = testing.sudo_shim(src)
        t.eq((folder, v), (default, {"NFUA_TEST_NO_ROOT": "1", "NFUA_TEST_ROOT": "", "NFUA_TEST_SUDO_SHIM": default}),
             "%s: the shell tools' installed shim, else the library's fallback; no root at all" % what)
    t.eq(testing.sudo_shim({"NFUA_TEST_ROOT_LOG": "/x/l"})[1].get("NFUA_TEST_ROOT_LOG"), "/x/l", "a root log set by hand is kept")
    e = {"PATH": "/usr/bin:%s:/bin" % fake, "NFUA_TEST_SUDO_SHIM": fake}
    testing.apply_sudo_shim(e)
    t.eq(e["PATH"], "%s:/usr/bin:/bin" % fake, "apply_sudo_shim: the shim first, once")
    own = os.path.join(TMP, "own-standin")
    os.makedirs(own, exist_ok=True)
    with open(os.path.join(own, "sudo"), "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(os.path.join(own, "sudo"), 0o755)
    e = {"PATH": "%s:/usr/local/bin:/usr/bin:/bin" % own, "NFUA_TEST_SUDO_SHIM": fake}
    testing.apply_sudo_shim(e)
    t.eq(e["PATH"], "%s:/usr/local/bin:%s:/usr/bin:/bin" % (own, fake),
         "a test's own sudo stand-in earlier on PATH keeps winning; the shim goes right before the real sudo")
    t.ok(testing.real_sudo("/usr/bin") and not testing.real_sudo(own) and not testing.real_sudo(fake), "real_sudo tells them apart")
    e = {"PATH": "/usr/bin:/bin", "NFUA_TEST_SUDO_SHIM": fake, "XDG_RUNTIME_DIR": os.path.join(TMP, "run")}
    offscreen.setup(app="nfua-common", sandbox=False, env=e)
    t.ok(e["PATH"].startswith(fake + ":") and e["NFUA_TEST_NO_ROOT"] == "1", "offscreen.setup(env=...): shim first", e["PATH"])
    log = os.path.join(TMP, "root.log")
    r = subprocess.run([os.path.join(testing.FALLBACK_SHIM, "sudo"), "-n", "rm", "/usr/lib/x"], capture_output=True, text=True,
                       env=dict(os.environ, NFUA_TEST_ROOT_LOG=log))
    t.ok(r.returncode == 1 and "refused" in r.stderr and "rm /usr/lib/x" in open(log).read(),
         "the library's fallback sudo refuses: exit 1, a line on stderr and in the root log", (r.returncode, r.stderr))


def test_0128():
    """0.1.28: data/protected.txt (shared with Task Manager, nfua-cad, nfua-keys) and its reader."""
    import re
    from nfua_common import protected
    raw = open(protected.FILE, encoding="utf-8").read()
    words = [l.split("#", 1)[0].split()[0] for l in raw.splitlines() if l.split("#", 1)[0].split()]
    t.ok(len(words) >= 20, "the file parses: %d names" % len(words))
    t.eq(sorted({w for w in words if words.count(w) > 1}), [], "no name twice")
    cut = [w[:protected.COMM_LEN] for w in words]
    t.eq(sorted({w for w in cut if cut.count(w) > 1}), [], "no two names alike after comm's 15 bytes")
    t.ok(all(len(l.split("#", 1)[0].split()) <= 1 for l in raw.splitlines()), "at most one word per line before a comment")
    t.eq(protected.names(protected.FILE), protected.names(),
         "names(FILE) = names(): an app that passes FILE itself gets the old names too (win10cad)")
    t.ok(protected.names() >= frozenset(words), "names() = the file's words (+ their old names while apps move)")
    sh = subprocess.run(["sh", "-c", "sed 's/#.*//' \"$1\" | awk 'NF{print $1}'", "sh", protected.FILE],
                        capture_output=True, text=True).stdout.split()
    t.eq(sh, words, "a two-tool shell reader (sed + awk, as a C reader would do it) gets the same names")
    for n in ("Xorg", "xfce4-session", "xfwm4", "systemd-logind", "nfua-lockscreen", "xsecurelock", "nfua-power",
              "nfua-keys", "nfua-cad", "dbus-daemon", "(sd-pam)", "nfua-scroll", "nfua-scroll-watch"):
        t.ok(n in protected.names(), "protected: %s" % n)
    t.ok(protected.matches("nfua-scroll-wat", ["/x/nfua-scroll/nfua-scroll-watch"]) and
         protected.matches("win10scroll-wat", ["/x/win10scroll/win10scroll-watch"]),
         "0.2.25: the scroll helper is protected under its new and its old name (comm cut to 15 bytes)")
    apps = os.path.join(REAL_HOME, "Claude", "nfua-taskmgr", "src", "apps.cpp")
    if os.path.exists(apps):
        m = re.search(r"criticalNames\(\)\s*\{[^{]*\{([^}]*)\}", open(apps, encoding="utf-8").read())
        crit = set(re.findall(r'"([^"]+)"', m.group(1))) if m else set()
        t.ok(crit and crit <= protected.names(), "Task Manager's criticalNames() are all in the file (read-only look)",
             sorted(crit - protected.names()))
    t.ok(protected.matches("lightdm-gtk-gre") and protected.matches("systemd-journal"), "comm cut to 15 bytes matches")
    t.ok(protected.matches("python3", ["/usr/bin/python3", "/home/u/Claude/nfua-power/run.py"])
         and protected.matches("python3", ["python3", "/x/nfua-lockscreen/run.py", "--daemon"]),
         "a Python resident: matched on its project folder")
    t.ok(not protected.matches("python3", ["python3", "-c", "x"]) and not protected.matches("python3", ["python3", "/x/nfua-calc/run.py"])
         and not protected.matches("bash") and not protected.matches("nfua-power-x"), "others are not protected")
    t.ok(protected.is_protected(1) and protected.is_protected(2) and not protected.is_protected(os.getpid()),
         "is_protected: pid 1 and kthreadd (a kernel thread) yes, this test no")
    alt = os.path.join(TMP, "prot.txt")
    with open(alt, "w") as f:
        f.write("# c\n\n  one   # x\ntwo\none\n")
    t.eq(protected.names(alt), frozenset({"one", "two"}), "names(path): comments, blank lines, indent, a repeat")
    r = subprocess.run([sys.executable, "-m", "nfua_common.protected", "--json"], capture_output=True, text=True,
                       cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT))
    t.eq(json.loads(r.stdout or "[]"), sorted(protected.names()), "python3 -m nfua_common.protected --json")


def test_0128_vfs():
    """0.1.28: GIO_USE_VFS=local in screenless runs; vfs_leftovers reports gvfs / wsdd of a session."""
    import shutil
    from nfua_common.testing import hidden
    t.eq(os.environ.get("GIO_USE_VFS"), "local", "inside nfua_noscreen: GIO_USE_VFS=local (no gvfs, so no wsdd)")
    e = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": os.path.join(TMP, "run")}
    from nfua_common.testing import offscreen
    offscreen.setup(app="nfua-common", sandbox=False, env=e)
    t.eq(e.get("GIO_USE_VFS"), "local", "offscreen.setup(env=...): GIO_USE_VFS=local")
    d = os.path.join(TMP, "vfs")
    os.makedirs(d, exist_ok=True)
    fake = os.path.join(d, "wsdd")             # a script: its comm is "wsdd" (/bin/sleep is multi-call here)
    with open(fake, "w") as f:
        f.write("#!/bin/sh\nread x\n")
    os.chmod(fake, 0o755)

    def run_fake(home):
        return subprocess.Popen([fake], env={"HOME": home, "PATH": "/usr/bin:/bin"}, stdin=subprocess.PIPE)
    before = run_fake("/x-session")
    time.sleep(1.1)                                   # clock ticks are 1/100 s; leave a clear gap
    since = hidden._start_ticks(before.pid) + 50
    ours = run_fake("/x-session")
    other = run_fake("/someone-else")
    try:
        time.sleep(0.3)
        alive = [p.poll() is None for p in (before, ours, other)]
        t.eq(alive, [True, True, True], "the three stand-ins named wsdd are running")
        got = hidden.vfs_leftovers(since, ["HOME=/x-session"])
        t.eq(got, [(ours.pid, "wsdd")], "vfs_leftovers: the one started after the session with its mark; "
             "not one started before, not a readable one without the mark", got)
        t.ok((other.pid, "wsdd") in hidden.vfs_leftovers(since), "without marks: start time alone")
    finally:
        for p in (before, ours, other):
            p.kill()
            p.wait()


def test_0130():
    """0.1.30: qt_exit hides windows instead of closing them: an app window whose closeEvent
    asks "Save changes?" (a modal dialog) does not hang the end of a test; close=True still
    runs the app's own close path."""
    import resource
    child = os.path.join(TMP, "unsaved_child.py")
    mark = os.path.join(TMP, "closeevent.mark")
    with open(child, "w") as f:
        f.write(r"""import os, sys
sys.path.insert(0, %r)
from nfua_common.testing import offscreen
offscreen.setup(app="nfua-common")
how, mark = sys.argv[1], sys.argv[2]
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QLineEdit
app = QApplication(sys.argv)

class Unsaved(QMainWindow):
    def closeEvent(self, ev):
        with open(mark, "a") as f:
            f.write("closeEvent ran\n")
        if how == "dialog":
            QMessageBox.question(self, "Paint", "Save changes to Untitled?")   # modal: waits for a person
        ev.accept()

w = Unsaved(); w.setCentralWidget(QLineEdit("unsaved")); w.show()
w2 = Unsaved(); w2.show()
app.processEvents()
from nfua_common.testing.check import Checks
from nfua_common import testing
t = Checks("unsaved")
t.ok(True, "the test itself")
testing.qt_exit(t, close=(how == "close"))
""" % ROOT)
    for how, want_mark in (("dialog", False), ("close", True)):
        if os.path.exists(mark):
            os.remove(mark)
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, child, how, mark], capture_output=True, text=True, timeout=30,
                               preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (1, 1)))
            rc, out = r.returncode, r.stdout
        except subprocess.TimeoutExpired:
            rc, out = "hung", ""
        ran = os.path.exists(mark)
        if how == "dialog":
            t.ok(rc == 0 and "1 passed, 0 failed" in out and not ran,
                 "qt_exit with an app window whose closeEvent opens a modal \"Save changes?\": ends at once "
                 "(%.1f s), exit 0, closeEvent not run" % (time.time() - t0), (rc, out[-200:], ran))
        else:
            t.ok(rc == 0 and ran and open(mark).read().count("closeEvent ran") == 2,
                 "qt_exit(t, close=True): the app's closeEvent runs for each window (as before 0.1.30)", (rc, ran))


def test_region_keys_0223():
    """0.2.23: region.json keys of the Settings Region page rework: date_short / date_long patterns,
    decimal / group separators, units (temperature follows) and country (stored only); "" = the
    format's own; bad values refused by set_region and ignored in the file."""
    saved = {k: os.environ.get(k) for k in ("NFUA_SHELL_REGION", "NFUA_SHELL_REGION_FILE", "LC_ALL", "LC_NUMERIC", "LC_TIME", "LANG")}
    try:
        os.environ["NFUA_SHELL_REGION"] = ""
        os.environ["NFUA_SHELL_REGION_FILE"] = os.path.join(TMP, "regionkeys", "region.json")
        os.environ.pop("LC_ALL", None)
        os.environ.update(LC_NUMERIC="en_US.UTF-8", LC_TIME="en_US.UTF-8", LANG="en_US.UTF-8")
        fmt._cache.update(installed=None, data={}, sig=False, region=None)
        import datetime as _dtm
        when = _dtm.datetime(2026, 11, 15, 14, 5, 9)
        fmt.set_region(numbers="en_US", dates="en_US")
        base = (fmt.num(1234567.5), fmt.date(when), fmt.date(when, True), fmt.temperature(21), fmt.units())
        t.eq(base, ("1,234,567.5", "11/15/2026", "Sunday, November 15, 2026", "70 °F", "us"),
             "en_US with no extra keys: its own separators, dates and US units")
        fmt.set_region(decimal=",")
        t.eq(fmt.num(1234567.5), "1234567,5", "decimal ',' alone: the format's own ',' group would clash, so no group")
        fmt.set_region(group=".")
        t.eq(fmt.num(1234567.5), "1.234.567,5", "decimal ',' and group '.': the user's own separators")
        fmt.set_region(date_short="%Y-%m-%d", date_long="%-d %B %Y")
        t.eq((fmt.date(when), fmt.date(when, True)), ("2026-11-15", "15 November 2026"), "date_short / date_long patterns")
        fmt.set_region(units="metric")
        t.eq((fmt.temperature(21), fmt.temperature(-3.4, 1), fmt.units()), ("21 °C", "-3,4 °C", "metric"),
             "units metric: °C (with the user's decimal)")
        fmt.set_region(country="ua")
        r = fmt.region()
        t.eq((r["country"], r["settings"].get("country"), fmt.num(1234567.5)), ("UA", "UA", "1.234.567,5"),
             "country: stored upper case, no effect on formats")
        t.eq((r["decimal"], r["group"], r["date_short"], r["units"]), (",", ".", "%Y-%m-%d", "metric"), "region() reports them")
        fmt.set_region(decimal="", group="", date_short="", date_long="", units="")
        t.eq((fmt.num(1234567.5), fmt.date(when), fmt.date(when, True), fmt.temperature(21)), base[:4],
             '"" goes back to the format\'s own for each key')
        for bad, word in ((dict(decimal=".."), "one character"), (dict(group="ab"), "one character"),
                          (dict(decimal="5"), "digit"), (dict(units="imperial"), "units"),
                          (dict(country="Ukraine"), "ISO"), (dict(date_short="YYYY"), "strftime"),
                          (dict(decimal=",", group=","), "same")):
            try:
                fmt.set_region(**bad)
                t.ok(False, "refused: %r" % bad)
            except ValueError as e:
                t.ok(word in str(e), "refused: %r (%s)" % (bad, e))
        with open(fmt.region_file(), "w") as f:
            json.dump({"numbers": "en_US", "dates": "en_US", "decimal": "::", "units": "kelvin", "group": 5,
                       "date_short": "no pattern"}, f)
        fmt._cache.update(sig=False)
        t.eq((fmt.num(1234567.5), fmt.date(when), fmt.units()), ("1,234,567.5", "11/15/2026", "us"),
             "bad values in the file are ignored (the format's own), never a crash")
        t.eq(fmt.Region("en_US", "en_US", decimal=",", group=",").group, "", "Region(): a group equal to the decimal is dropped")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        fmt._cache.update(installed=None, data={}, sig=False, region=None)


def test_clock_week_027():
    """0.2.7: the clock (12 h / 24 h / system) and week start (any weekday / system) settings in
    the region file (keys agreed with the Settings chat); "system" keeps the dates region's look."""
    saved = {k: os.environ.get(k) for k in ("NFUA_SHELL_REGION", "NFUA_SHELL_REGION_FILE", "XDG_CONFIG_HOME",
                                             "LC_ALL", "LC_NUMERIC", "LC_TIME", "LANG", "PATH")}
    try:
        os.environ["NFUA_SHELL_REGION"] = ""
        os.environ["NFUA_SHELL_REGION_FILE"] = os.path.join(TMP, "clockweek", "region.json")
        os.environ.pop("LC_ALL", None)
        os.environ.update(LC_NUMERIC="uk_UA.UTF-8", LC_TIME="uk_UA.UTF-8", LANG="en_US.UTF-8")
        fmt._cache.update(installed=None, data={}, sig=False, region=None)
        import datetime as _dtm
        when = _dtm.datetime(2026, 11, 15, 14, 5, 9)
        base_uk = fmt.Region("uk_UA", "uk_UA")
        r = fmt.region()
        t.eq((r["clock"], r["week_start"], fmt.twelve_hour(), fmt.first_weekday(), fmt.time(when), fmt.time(when, True)),
             ("24", "monday", False, 0, base_uk.time(when), base_uk.time(when, True)),
             "this PC's case (LC_TIME uk_UA), no file: 24 h, Monday first, the same look as before")
        t.eq(r["settings"], {"numbers": "system", "dates": "system", "clock": "system", "week_start": "system"},
             "...the settings read 'system'")
        fmt.set_clock("12")
        fmt.set_week_start("sunday")
        t.eq((fmt.twelve_hour(), fmt.first_weekday(), fmt.region()["clock"], fmt.region()["week_start"]),
             (True, 6, "12", "sunday"), "set_clock('12'), set_week_start('sunday') over uk_UA")
        t.ok(fmt.time(when).endswith(fmt.am_pm()[1]) and fmt.time(when).startswith("2:05") and all(fmt.am_pm()),
             "...times get a 12 h clock with the region's AM / PM words (or AM / PM)", (fmt.time(when), fmt.am_pm()))
        t.eq(fmt.date(when), base_uk.date(when), "...dates themselves stay the region's")
        with open(fmt.region_file()) as f:
            on_disk = json.load(f)
        t.eq((on_disk.get("clock"), on_disk.get("week_start"), on_disk.get("numbers")), ("12", "sunday", None),
             "the file holds the two keys (numbers / dates left alone)")
        fmt.set_region(numbers="en_GB")
        t.eq((fmt.region()["settings"]["clock"], fmt.region()["numbers"]), ("12", "en_GB"), "writing another key keeps them")
        fmt.set_region(week_start="saturday")
        t.eq((fmt.first_weekday(), fmt.region()["week_start"]), (5, "saturday"), "any weekday can start the week")
        fmt.set_region(clock="system", week_start="system")
        t.eq((fmt.twelve_hour(), fmt.first_weekday(), fmt.time(when)), (False, 0, base_uk.time(when)),
             "'system' again: back to uk_UA's own look")
        en = fmt.Region("en_US", "en_US")
        t.eq((en.twelve_hour, en.first_weekday, en.time(when)), (True, 6, "2:05 PM"), "en_US region: 12 h, Sunday (unchanged)")
        en24 = fmt.Region("en_US", "en_US", clock="24", week_start="monday")
        t.eq((en24.time(when), en24.time(when, True), en24.first_weekday, en24.am_pm), ("14:05", "14:05:09", 0, ["", ""]),
             "en_US with clock 24, week monday")
        t.eq(fmt.Region("en_US", "en_US", clock="13", week_start="fri").settings,
             {"numbers": "en_US", "dates": "en_US", "clock": "system", "week_start": "system"},
             "Region(): a value that is not offered counts as 'system'")
        t.raises(ValueError, lambda: fmt.set_region(clock="13"), "set_region: a clock that is not offered is refused")
        t.raises(ValueError, lambda: fmt.set_week_start("fri"), "...and a week start that is not")
        os.environ["NFUA_SHELL_REGION"] = "en_US:en_US:24:monday"
        t.eq((fmt.time(when), fmt.first_weekday(), fmt.region()["pinned"]), ("14:05", 0, True), "the pin takes numbers:dates:clock:week_start")
        os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
        t.eq((fmt.time(when), fmt.first_weekday()), ("2:05 PM", 6), "...and a pin without them follows the region")
        t.eq((fmt.CLOCKS, fmt.WEEK_STARTS[:2], len(fmt.WEEK_STARTS)), (("system", "12", "24"), ("system", "monday"), 8), "the offered choices")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        fmt._cache.update(sig=False, region=None, pin=None)


def test_signin_theme_029():
    """0.2.9: the sign-in step accepts both theme name families and moves to the NFUA name for the
    scale when that theme is installed (stand-in theme folders in a private XDG_DATA_HOME)."""
    import shutil
    from nfua_common import signin
    saved = os.environ.get("XDG_DATA_HOME")
    data = os.path.join(TMP, "themes-029")
    os.environ["XDG_DATA_HOME"] = data
    old = signin.our_bases()[-1]                     # the oldest name of the family (legacy table)

    def mk(name):
        p = os.path.join(data, "themes", name, "xfwm4", "themerc")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
    try:
        for n in (old, old + "-100", old + "-150"):
            mk(n)
        t.eq((signin.wanted_theme(2.0, old), signin.wanted_theme(1.5, old + "-100")), (old, old + "-150"),
             "NFUA themes not installed: the old family is kept per scale")
        t.eq(signin.wanted_theme(2.0, "Default"), None, "a theme that is not ours: None")
        for n in ("NFUA", "NFUA-100", "NFUA-150"):
            mk(n)
        t.eq((signin.wanted_theme(2.0, old), signin.wanted_theme(1.5, old + "-100"), signin.wanted_theme(1.0, "NFUA-150")),
             ("NFUA", "NFUA-150", "NFUA-100"), "NFUA installed: either family moves to the NFUA name for the scale")
        t.eq(signin.targets(2.0, old, state={}).get(("xfwm4", "/general/theme")), ("string", "NFUA"),
             "targets(): the old 200 % theme -> NFUA")
        t.ok(("xfwm4", "/general/theme") not in signin.targets(2.0, "NFUA", state={}), "...and nothing when it is NFUA already")
        t.eq(signin.theme_choice(1.5, old + "-100"), ("NFUA-150", "exact"), "theme_choice: the NFUA theme for S is installed")
        mk(old + "-175")
        t.eq(signin.theme_choice(1.75, "NFUA-100"), ("NFUA", "nearest installed"),
             "0.2.32 (H-23): no NFUA-175, current NFUA-100: the nearest installed NFUA theme (200 %; never the stale "
             "NFUA-100, never back to the old family's 175)")
        t.eq(signin.theme_choice(1.75, old + "-100"), (old + "-175", "current family"), "...the old family's theme for S still wins over a guess")
        t.eq(signin.wanted_theme(1.25, old), "NFUA-150", "1.25 between NFUA-100 and NFUA-150: a tie takes the larger")
        t.eq(signin.targets(1.75, "NFUA-100", state={}).get(("xfwm4", "/general/theme")), ("string", "NFUA"),
             "targets() writes the nearest installed theme (it used to leave the stale one)")
        for n in ("NFUA", "NFUA-150"):
            shutil.rmtree(os.path.join(data, "themes", n))
        t.eq(signin.theme_choice(2.0, "NFUA-100"), ("NFUA-100", "nearest installed"), "only NFUA-100 of the new family at S=2: NFUA-100")
        t.eq(signin.theme_choice(3.0, "NFUA-100")[0], "NFUA-100", "3.0 with only NFUA-100 of the NFUA family: NFUA-100 (the old family's 200 % is not a candidate)")
        for n in ("NFUA-100", old, old + "-100", old + "-150", old + "-175"):
            shutil.rmtree(os.path.join(data, "themes", n))
        t.eq(signin.theme_choice(1.5, "NFUA-100"), ("NFUA-150", "none installed"), "nothing of ours installed: the name, never written")
        t.ok(("xfwm4", "/general/theme") not in signin.targets(1.5, "NFUA-100", state={}), "...and targets() leaves the theme alone")
    finally:
        os.environ.pop("XDG_DATA_HOME", None) if saved is None else os.environ.__setitem__("XDG_DATA_HOME", saved)


def test_hidden_screen_0210():
    """0.2.10: the hidden screen's size from --screen, else $NFUA_TEST_SCREEN (the shell's
    --profile small), else 3840x2160; WxHxDEPTH sets the depth."""
    from nfua_common.testing import hidden
    saved = os.environ.pop("NFUA_TEST_SCREEN", None)
    try:
        t.eq(hidden.screen_size(), ("3840x2160", 24), "default 3840x2160 at depth 24")
        os.environ["NFUA_TEST_SCREEN"] = "1366x768"
        t.eq(hidden.screen_size(), ("1366x768", 24), "$NFUA_TEST_SCREEN (profile small)")
        t.eq(hidden.screen_size("1920x1080"), ("1920x1080", 24), "an explicit --screen still wins")
        os.environ["NFUA_TEST_SCREEN"] = "1280x800x16"
        t.eq(hidden.screen_size(), ("1280x800", 16), "WxHxDEPTH")
        t.raises(ValueError, lambda: hidden.screen_size("big"), "anything else is an error")
    finally:
        os.environ.pop("NFUA_TEST_SCREEN", None)
        if saved is not None:
            os.environ["NFUA_TEST_SCREEN"] = saved


def test_fonts_default_0211():
    """0.2.11: smooth text by default for a fresh user; a PC whose fonts.conf says antialias false
    (this PC) stays "off" even with fonts.json missing or broken; the live switch's folder
    migration carries fonts.json; the harness pin still wins."""
    from nfua_common import fonts, paths
    saved = {k: os.environ.pop(k, None) for k in (fonts.ENV_PIN, fonts.ENV_FILE, "XDG_CONFIG_HOME")}
    cfg = os.path.join(TMP, "fonts-0211", ".config")
    os.environ["XDG_CONFIG_HOME"] = cfg
    try:
        fc = fonts.fontconfig_file()
        t.ok(fc.startswith(cfg + os.sep), "(fontconfig file in the private config folder)", fc)
        fonts._cache.update(sig=None, value=None)
        t.eq((fonts.smoothing(), fonts.setting()["from"]), ("on", "default"), "fresh user: no fonts.json, no fonts.conf -> on")
        os.makedirs(os.path.dirname(fc), exist_ok=True)
        with open(fc, "w") as f:
            f.write(fonts.fontconfig_with('<?xml version="1.0"?>\n<fontconfig>\n</fontconfig>\n', {"antialias": "false"}))
        t.eq((fonts.smoothing(), fonts.setting()["from"]), ("off", "fontconfig"),
             "this PC's case: fonts.json missing but fonts.conf antialias false -> off (no silent flip)")
        p = fonts.setting_file()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("{broken")
        t.eq(fonts.smoothing(), "off", "...a corrupt fonts.json too")
        with open(p, "w") as f:
            f.write('{"smoothing": "on"}')
        t.eq((fonts.smoothing(), fonts.setting()["from"]), ("on", "file"), "a valid fonts.json wins over fonts.conf")
        os.remove(p)
        os.remove(fc)
        # 0.2.41: the fresh user's file was in the NEW shell folder (until 0.2.40 in the old name's
        # folder, so this migration found no new folder); the migration case starts without it
        t.eq(os.path.dirname(p), os.path.join(cfg, "nfua", "shell"), "0.2.41: a fresh user's fonts.json is in the new shell folder")
        os.rmdir(os.path.dirname(p))
        old = os.path.join(TMP, "fonts-0211", "old-shell")
        os.makedirs(old)
        with open(os.path.join(old, "fonts.json"), "w") as f:
            f.write('{"smoothing": "off"}')
        r = paths.migrate("shell", old, environ=dict(os.environ))
        t.ok(r.get("done") if isinstance(r, dict) else bool(r), "migrate(): the old shell folder copied to the new one", r)
        t.eq((fonts.smoothing(), fonts.setting()["from"]), ("off", "file"), "...fonts.json carried: 'off' survives the switch")
        os.environ[fonts.ENV_PIN] = "off"
        os.remove(fonts.setting_file())
        t.eq(fonts.smoothing(), "off", "the harness pin (NFUA_SHELL_FONT_SMOOTHING=off) still wins over the new default")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        fonts._cache.update(sig=None, value=None)


# ---------------------------------------------------------------------------- 0.2.37: scale fixes (Wave B)
def _fake_xfconf(folder, values):
    """A stand-in xfconf-query on PATH answering `-c xsettings -p PROP` from VALUES (missing = exit 1)."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "values.json"), "w") as f:
        json.dump(values, f)
    exe = os.path.join(folder, "xfconf-query")
    with open(exe, "w") as f:
        f.write("#!%s\nimport json, sys\nv = json.load(open(%r))\np = sys.argv[sys.argv.index('-p') + 1]\n"
                "if p in v:\n    print(v[p])\nelse:\n    print('Property \"%%s\" does not exist' %% p, file=sys.stderr)\n"
                "    sys.exit(1)\n" % (sys.executable, os.path.join(folder, "values.json")))
    os.chmod(exe, 0o755)


def test_scale_xfconf_0237():
    """scale.from_xfconf() = window scaling factor x /Xft/DPI / 96 (before: the factor alone)."""
    folder = os.path.join(TMP, "xfconf-standin")
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = folder + ":" + old_path
    try:
        cases = (({"/Gdk/WindowScalingFactor": "1", "/Xft/DPI": "144"}, 1.5, "150 %: factor 1, DPI 144 -> 1.5 (was 1)"),
                 ({"/Gdk/WindowScalingFactor": "1", "/Xft/DPI": "120"}, 1.25, "125 %: factor 1, DPI 120 -> 1.25"),
                 ({"/Gdk/WindowScalingFactor": "1", "/Xft/DPI": "168"}, 1.75, "175 %: factor 1, DPI 168 -> 1.75"),
                 ({"/Gdk/WindowScalingFactor": "2", "/Xft/DPI": "120"}, 2.5, "250 %: factor 2, DPI 120 -> 2.5"),
                 ({"/Gdk/WindowScalingFactor": "2", "/Xft/DPI": "96"}, 2.0, "this PC (factor 2, DPI 96): 2, unchanged"),
                 ({"/Gdk/WindowScalingFactor": "2"}, 2.0, "factor 2, no DPI property: 2, unchanged"),
                 ({"/Gdk/WindowScalingFactor": "2", "/Xft/DPI": "-1"}, 2.0, "a DPI of -1 (Xfce's 'unset'): the factor"),
                 ({"/Gdk/WindowScalingFactor": "2", "/Xft/DPI": "x"}, 2.0, "a DPI that is no number: the factor"),
                 ({"/Gdk/WindowScalingFactor": "1"}, 1.0, "factor 1, no DPI: 1"),
                 ({"/Xft/DPI": "144"}, None, "no factor: None (as before, the DPI alone says nothing)"),
                 ({"/Gdk/WindowScalingFactor": "1.5"}, None, "a factor that is no whole number: None (as before)"),
                 ({"/Gdk/WindowScalingFactor": "0", "/Xft/DPI": "144"}, None, "factor 0: None"))
        for values, want, what in cases:
            _fake_xfconf(folder, values)
            t.eq(scale.from_xfconf(), want, what)
        _fake_xfconf(folder, {"/Gdk/WindowScalingFactor": "1", "/Xft/DPI": "144"})
        t.eq(scale.desktop_scale({}), 1.5, "desktop_scale() with no Qt / GDK variable at 150 %: 1.5 (was 1)")
        t.eq(scale.desktop_scale({"QT_SCREEN_SCALE_FACTORS": "2"}), 2.0, "...a Qt variable still wins")
        t.eq(scale.app_scale("nfua-x", {}, ask_xfconf=True), 1.5, "app_scale(ask_xfconf=True): 1.5")
        t.eq(scale.app_scale("nfua-x", {}), 1.0, "app_scale() without ask_xfconf: no program, the default as before")
    finally:
        os.environ["PATH"] = old_path


def test_signin_screens_0237():
    """The sign-in's Qt factor once per screen slot (a lone value scaled only the first monitor)."""
    from nfua_common import signin
    v = signin.env_values(1.5)["QT_SCREEN_SCALE_FACTORS"]
    t.eq(v.split(";"), ["1.5"] * signin.SCREEN_SLOTS, "1.5: the factor once per screen slot")
    t.ok(signin.SCREEN_SLOTS >= 4, "at least 4 slots (a laptop and three monitors)", signin.SCREEN_SLOTS)
    t.eq(scale.from_qt_env({"QT_SCREEN_SCALE_FACTORS": v}), 1.5, "the library still reads it as 1.5")
    os.environ["XCURSOR_PATH"] = os.path.join(TMP, "no-cursor-themes")
    t.eq(signin.env_values(2.0), {"QT_SCREEN_SCALE_FACTORS": "2;2;2;2;2;2;2;2", "XCURSOR_SIZE": "64", "WINIT_X11_SCALE_FACTOR": "2"},
         "this PC (one 4K screen, 2.0): the same factor 2 for its screen, cursor 64 (0.2.40; was 60), winit 2 (0.2.54), no QT_FONT_DPI")
    t.eq(signin.qt_screen_factors(1.75, slots=1), "1.75", "one slot: the old single value")
    for s_ in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5):
        text = signin.sh_lines(s_)
        r = subprocess.run(["sh", "-c", text + 'printf "%s|%s|%s|%s" "$QT_SCREEN_SCALE_FACTORS" "$XCURSOR_SIZE" "$WINIT_X11_SCALE_FACTOR" "${QT_FONT_DPI:-none}"'],
                           capture_output=True, text=True, timeout=10, env={"PATH": "/usr/bin:/bin"})
        want = "%s|%d|%g|%s" % (";".join(["%g" % s_] * signin.SCREEN_SLOTS), int(32 * s_ + 0.5), s_, "96" if s_ != int(s_) else "none")
        t.eq((r.returncode, r.stdout, r.stderr), (0, want, ""), "S=%g: eval in sh sets exactly the values, runs nothing else" % s_)
    t.ok("export QT_SCREEN_SCALE_FACTORS='" in signin.sh_lines(1.5), "the list is quoted (a bare ; would end the export)")
    for bad in ("1;rm", "1.5;", "2;;2", "$(x)"):
        t.eq(signin._plain_numbers(bad), False, "not plain numbers: %r" % bad)


def test_hidden_gdk_dpi_0237():
    """testing.hidden: GDK_DPI_SCALE = S / whole S at a fractional --scale (GTK text was 96 dpi)."""
    from nfua_common.testing import hidden
    t.eq(hidden.gtk_scale_env("1.5"), {"GDK_SCALE": "1", "GDK_DPI_SCALE": "1.5"}, "1.5: GDK 1 + text 1.5")
    t.eq(hidden.gtk_scale_env("1.25"), {"GDK_SCALE": "1", "GDK_DPI_SCALE": "1.25"}, "1.25")
    t.eq(hidden.gtk_scale_env("1.75"), {"GDK_SCALE": "1", "GDK_DPI_SCALE": "1.75"}, "1.75")
    t.eq(hidden.gtk_scale_env("2.5"), {"GDK_SCALE": "2", "GDK_DPI_SCALE": "1.25"}, "2.5: GDK 2 + text 1.25 (as the sign-in's 120 dpi)")
    t.eq(hidden.gtk_scale_env("2"), {"GDK_SCALE": "2"}, "2: no GDK_DPI_SCALE (as before)")
    t.eq(hidden.gtk_scale_env("1"), {"GDK_SCALE": "1"}, "1: no GDK_DPI_SCALE")
    t.eq((hidden.gtk_scale_env(""), hidden.gtk_scale_env("x")), ({}, {}), "no scale / not a number: nothing")


def _xcursor_file(path, sizes):
    """A minimal Xcursor file holding one 1x1 picture per size (header + table of contents + images)."""
    import struct
    n = len(sizes)
    hsize = 16
    pos = hsize + 12 * n
    head = b"Xcur" + struct.pack("<III", hsize, 0x10000, n)
    toc, imgs = b"", b""
    for z in sizes:
        toc += struct.pack("<III", 0xFFFD0002, z, pos + len(imgs))
        imgs += struct.pack("<IIIIIIIII", 36, 0xFFFD0002, z, 1, 1, 1, 0, 0, 0) + b"\0\0\0\0"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(head + toc + imgs)


def test_signin_cursor_0240():
    """0.2.40: the sign-in's cursor size is 32 x S snapped to the sizes the ACTIVE cursor theme ships
    (its Xcursor files' table of contents; was round(30 x S): 30 / 38 / 45 / 52 / 60, none in our
    themes), the exact 32 x S when the theme cannot be read. Fake cursor folders and a fake
    xsettings file only (the harness HOME); the real ~/.icons is never read."""
    from nfua_common import signin
    saved = {k: os.environ.get(k) for k in ("XCURSOR_PATH", "XCURSOR_THEME", "XDG_CONFIG_HOME")}
    base = tempfile.mkdtemp(prefix="cursors-", dir=TMP)
    try:
        new = [24, 30, 32, 36, 40, 42, 48, 56, 64, 72, 96]
        old = [24, 32, 48, 64, 72, 96]
        _xcursor_file(os.path.join(base, "icons", "NFUA-Cursors", "cursors", "default"), new)
        _xcursor_file(os.path.join(base, "icons", "Old-Six", "cursors", "left_ptr"), old)
        os.makedirs(os.path.join(base, "icons", "default"))
        with open(os.path.join(base, "icons", "default", "index.theme"), "w") as f:
            f.write("[Icon Theme]\nName=Default\nInherits=Old-Six\n")
        os.makedirs(os.path.join(base, "icons", "Broken", "cursors"))
        with open(os.path.join(base, "icons", "Broken", "cursors", "default"), "wb") as f:
            f.write(b"not an xcursor file")
        os.environ["XCURSOR_PATH"] = os.path.join(base, "nothing") + ":" + os.path.join(base, "icons")
        os.environ.pop("XCURSOR_THEME", None)
        t.eq(signin.xcursor_sizes(os.path.join(base, "icons", "NFUA-Cursors", "cursors", "default")), new,
             "xcursor_sizes reads the table of contents")
        t.eq(signin.xcursor_sizes(os.path.join(base, "icons", "Broken", "cursors", "default")), [], "not an Xcursor file: []")
        t.eq(signin.theme_cursor_sizes("NFUA-Cursors"), new, "the theme's sizes, found on $XCURSOR_PATH")
        t.eq(signin.theme_cursor_sizes("default"), old, "a theme without pictures: the theme it inherits")
        t.eq(signin.theme_cursor_sizes("Missing"), [], "a theme that is not there: []")
        t.eq(signin.theme_cursor_sizes("../icons/NFUA-Cursors"), [], "a name with a slash is never looked up")
        # the 0.2.40 sizes of NFUA Cursors: every scale step its own size
        got = [signin.cursor_choice(s_, "NFUA-Cursors")[0] for s_ in (0.75, 1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 3)]
        t.eq(got, [24, 32, 40, 48, 56, 64, 72, 72, 96], "NFUA Cursors (11 sizes): 24 32 40 48 56 64 72 72 96 at 75 ... 300 %")
        old_way = [int(round(30 * s_)) for s_ in (1, 1.25, 1.5, 1.75, 2)]
        t.eq(old_way, [30, 38, 45, 52, 60], "(for the record) until 0.2.39: 30 38 45 52 60, none of them in the theme")
        got = [signin.cursor_choice(s_, "Old-Six")[0] for s_ in (1, 1.25, 1.5, 1.75, 2)]
        t.eq(got, [32, 48, 48, 64, 64], "the 6-size theme: 40 between 32 and 48 = a tie, the larger; 56 -> 64")
        t.eq(signin.cursor_choice(2, "Missing"), (64, signin.cursor_choice(2, "Missing")[1]), "unreadable theme: exact 64")
        t.ok("not readable" in signin.cursor_choice(2, "Missing")[1], "...and it says so", signin.cursor_choice(2, "Missing")[1])
        t.eq(signin.cursor_choice(1.25, "Missing")[0], 40, "unreadable theme at 125 %: exact 40")
        # which theme is active: xsettings, else $XCURSOR_THEME, else "default"
        cfg = os.path.join(base, "config")
        os.environ["XDG_CONFIG_HOME"] = cfg
        t.eq(signin.active_cursor_theme(), "default", "no setting: libXcursor's default theme")
        t.eq(signin.cursor_size(1.25), 48, "...which inherits the 6-size theme here: 48 at 125 %")
        os.environ["XCURSOR_THEME"] = "Old-Six"
        t.eq(signin.active_cursor_theme(), "Old-Six", "$XCURSOR_THEME when xsettings names none")
        xd = os.path.join(cfg, "xfce4", "xfconf", "xfce-perchannel-xml")
        os.makedirs(xd)
        with open(os.path.join(xd, "xsettings.xml"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0">\n'
                    ' <property name="Gtk" type="empty">\n  <property name="CursorThemeName" type="string" value="NFUA-Cursors"/>\n'
                    '  <property name="CursorThemeSize" type="int" value="60"/>\n </property>\n</channel>\n')
        t.eq(signin.active_cursor_theme(), "NFUA-Cursors", "xsettings /Gtk/CursorThemeName wins")
        t.eq(signin.env_values(2.0)["XCURSOR_SIZE"], "64", "this PC (NFUA Cursors, 200 %): XCURSOR_SIZE 64 (was 60)")
        t.eq(signin.env_values(1.75)["XCURSOR_SIZE"], "56", "175 %: 56 (was 52)")
        t.eq(signin.targets(2.0, "Other", state={})[("xsettings", "/Gtk/CursorThemeSize")], ("int", "64"),
             "the xsettings target follows: 64")
        t.ok("nearest of NFUA-Cursors" in signin.plan(2.0)["cursor_size"], "the plan says how the size was chosen",
             signin.plan(2.0)["cursor_size"])
        t.eq(signin.plan(2.0)["differs_in_files"].get("xsettings:/Gtk/CursorThemeSize"), ("int", "64"),
             "a sign-in at 200 % with the old 60 in the file changes it to 64 once")
        os.environ["XCURSOR_PATH"] = os.path.join(base, "nothing")
        t.eq(signin.env_values(1.5)["XCURSOR_SIZE"], "48", "theme not on the path: the exact 48 at 150 %")
        os.environ.pop("XCURSOR_PATH")
        home = os.environ.get("HOME", "")
        t.eq(signin.cursor_path()[:1], [home + "/.icons"], "without $XCURSOR_PATH: libXcursor's own path (~/.icons first)")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_autostart_keeps_off_0240():
    """0.2.40: Installer.autostart() keeps the user's on / off lines (Hidden, X-GNOME-Autostart-enabled,
    X-XFCE-Autostart-Override) of the entry it replaces: NFUA Startup's Low-RAM profile turns entries
    off with Hidden=true and a reinstall turned them back on. Exec and the other keys still update,
    an entry turned back on stays on, --undo puts the file back. In a fenced folder of the harness HOME."""
    home = os.environ["HOME"]
    here = os.path.join(TMP, "proj-0240")
    os.makedirs(here, exist_ok=True)
    adir = os.path.join(home, ".config", "autostart")
    os.makedirs(adir, exist_ok=True)

    def entry(name):
        with open(os.path.join(adir, name + ".desktop"), encoding="utf-8") as f:
            return f.read()

    def put(name, text):
        with open(os.path.join(adir, name + ".desktop"), "w", encoding="utf-8") as f:
            f.write(text)

    ins = installer.Installer("tapp0240", here=here, fence=TMP, quiet=True)
    ins.autostart("tapp0240-a", Name="A", Exec="/usr/bin/python3 %s/run.py --daemon" % here)
    first = entry("tapp0240-a")
    t.ok("Hidden" not in first and "X-GNOME" not in first, "a new entry is on (no Hidden line)", first)
    # NFUA Startup turns it off in place (engine: Hidden=true added to the file)
    put("tapp0240-a", first + "Hidden=true\n")
    ins.autostart("tapp0240-a", Name="A", Exec="/usr/bin/python3 %s/run.py --daemon --new-flag" % here)
    a = entry("tapp0240-a")
    t.ok("Hidden=true\n" in a and "--new-flag" in a and "NoDisplay=true\n" in a,
         "reinstall: Hidden=true kept, Exec updated, house keys there", a)
    t.eq(a.count("Hidden="), 1, "one Hidden line")
    # another tool's off switch
    ins.autostart("tapp0240-b", Name="B", Exec="/usr/bin/b")
    put("tapp0240-b", entry("tapp0240-b") + "X-GNOME-Autostart-enabled=false\n")
    ins.autostart("tapp0240-b", Name="B", Exec="/usr/bin/b --two", Comment="new comment")
    b = entry("tapp0240-b")
    t.ok("X-GNOME-Autostart-enabled=false\n" in b and "Exec=/usr/bin/b --two\n" in b and "Comment=new comment\n" in b,
         "reinstall: X-GNOME-Autostart-enabled=false kept, the other keys new", b)
    # turned back on by the user (Startup: Hidden removed, X-GNOME...=true): stays on
    put("tapp0240-b", b.replace("X-GNOME-Autostart-enabled=false", "X-GNOME-Autostart-enabled=true"))
    ins.autostart("tapp0240-b", Name="B", Exec="/usr/bin/b --three")
    b = entry("tapp0240-b")
    t.ok("X-GNOME-Autostart-enabled=true\n" in b and "X-GNOME-Autostart-enabled=false" not in b, "an entry turned back on stays on", b)
    put("tapp0240-a", entry("tapp0240-a").replace("Hidden=true\n", ""))
    ins.autostart("tapp0240-a", Name="A", Exec="/usr/bin/a")
    t.ok("Hidden" not in entry("tapp0240-a"), "Hidden removed by the user: the reinstall leaves it out")
    # a key of another section is not taken; the last line of a key wins; Xfce's override kept
    put("tapp0240-c", "[Desktop Entry]\nType=Application\nName=C\nHidden=false\nHidden=true\n"
        "X-XFCE-Autostart-Override=true\n\n[Desktop Action x]\nX-GNOME-Autostart-enabled=false\n")
    ins.autostart("tapp0240-c", Name="C", Exec="/usr/bin/c")
    c = entry("tapp0240-c")
    t.ok("Hidden=true\n" in c and "X-XFCE-Autostart-Override=true\n" in c and "X-GNOME" not in c
         and "[Desktop Action" not in c, "only [Desktop Entry] lines; the last Hidden wins; the Xfce override kept", c)
    t.eq(installer.desktop_keys(os.path.join(adir, "missing.desktop"), installer.AUTOSTART_USER_KEYS), {},
         "desktop_keys of a missing file: {}")
    ins.finish()
    ins.undo()
    t.ok(not os.path.exists(os.path.join(adir, "tapp0240-a.desktop")) and not os.path.exists(os.path.join(adir, "tapp0240-b.desktop")),
         "--undo removes the entries it made")
    t.eq(entry("tapp0240-c"), "[Desktop Entry]\nType=Application\nName=C\nHidden=false\nHidden=true\n"
         "X-XFCE-Autostart-Override=true\n\n[Desktop Action x]\nX-GNOME-Autostart-enabled=false\n",
         "--undo puts a file that was there back as it was")
    os.unlink(os.path.join(adir, "tapp0240-c.desktop"))


FMT_WATCH_GC = r"""
import gc, json, os, resource, sys, time
resource.setrlimit(resource.RLIMIT_CORE, (1, 1))          # a crash here must leave no dump (1 byte: not even the journal)
sys.path.insert(0, %r)
from PyQt6.QtCore import QCoreApplication
from nfua_common import fmt
app = QCoreApplication(sys.argv[:1])
def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
def wds():
    n = 0
    for fd in os.listdir("/proc/self/fd"):
        try:
            if os.readlink("/proc/self/fd/" + fd) != "anon_inode:inotify":
                continue
            with open("/proc/self/fdinfo/" + fd) as f:
                n += sum(1 for l in f if l.startswith("inotify wd:"))
        except OSError:
            pass
    return n
out = {"calls": 0, "late": 0, "inside": 0, "moved": [], "wds": []}
state = {"on": False}
def cb():
    out["calls" if state["on"] else "late"] += 1
for rnd in range(6):
    a, b = ("en_GB", "en_US") if rnd %% 2 == 0 else ("en_US", "en_GB")
    stop = fmt.on_change(cb); state["on"] = True
    fmt.set_region(numbers=a)
    pump(0.3)
    fmt.set_region(dates=a)                               # a change still pending when stopping
    stop(); state["on"] = False
    stop()                                                # twice is harmless
    del stop
    gc.collect()
    out["wds"].append(wds())                              # nothing watched once nobody listens
    fmt.set_region(numbers=b)
    pump(0.3)
    gc.collect()
def once():
    out["inside"] += 1
    fmt.off_change(once)
fmt.on_change(once)
fmt.set_region(numbers="en_GB", dates="en_GB"); pump(0.3)
gc.collect()
fmt.set_region(numbers="en_US", dates="en_US"); pump(0.3)
other = os.path.join(os.path.dirname(os.path.dirname(fmt.region_file())), "other", "region.json")
def moved():
    out["moved"].append([fmt.region()["numbers"], os.path.basename(os.path.dirname(fmt.region_file()))])
fmt.on_change(moved)
os.makedirs(os.path.dirname(other))
with open(other, "w") as fh:
    json.dump({"numbers": "en_GB"}, fh)
os.environ["NFUA_SHELL_REGION_FILE"] = other
out["rewatch"] = getattr(fmt, "rewatch", lambda: None)() == other
pump(0.2)
fmt.set_region(numbers="en_US"); pump(0.3)
fmt.off_change(moved)
out["idle"] = getattr(fmt, "rewatch", lambda: 1)() is None and fmt._watch["impl"] is None
print(json.dumps(out), flush=True)
os._exit(0)
"""


def test_fmt_watch_0241():
    """0.2.41: stopping fmt.on_change is safe (the theme watcher's teardown: signals blocked and
    disconnected, paths removed), fmt.rewatch()."""
    f = os.path.join(TMP, "region41", "one", "region.json")
    script = os.path.join(TMP, "fmt_watch_gc.py")
    with open(script, "w") as fh:
        fh.write(FMT_WATCH_GC % ROOT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", NFUA_SHELL_REGION_FILE=f)
    env.pop("NFUA_SHELL_REGION", None)
    env.pop("DISPLAY", None)
    r = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=120, env=env)
    try:
        got = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        got = {"err": r.stderr[-400:]}
    t.eq(r.returncode, 0, "fmt.on_change stopped, gc.collect(), the file changes, only processEvents pumped: no crash "
         "(until 0.2.40: segfault)", "rc %s %s" % (r.returncode, r.stderr[-300:]))
    t.eq((got.get("calls"), got.get("late")), (6, 0), "...one call per change while listening, none after the stop function", got)
    t.eq(got.get("wds"), [0] * 6, "...and the folder is no longer watched once nobody listens", got)
    t.eq(got.get("inside"), 1, "off_change from inside the callback: called once, never again", got)
    t.eq(got.get("moved"), [["en_GB", "other"], ["en_US", "other"]],
         "fmt.rewatch() after $NFUA_SHELL_REGION_FILE changed: told at once, later changes of the NEW file are seen", got)
    t.ok(got.get("rewatch") and got.get("idle"), "rewatch() returns the path watched; None while nobody listens", got)


def test_fonts_hintfull_0241():
    """0.2.41: hard pixels get full hinting in fontconfig too (the switch's plan, layers' agreement)."""
    from nfua_common import fonts
    t.eq(fonts.WANT["off"]["fontconfig"], {"antialias": "false", "hintstyle": "hintfull"},
         "off: fontconfig antialias false + hintstyle hintfull (until 0.2.40 antialias only: hintslight stayed)")
    t.eq(fonts.WANT["on"]["fontconfig"], {"antialias": "true", "hintstyle": "hintslight"}, "on: antialias true + hintslight")
    t.eq(fonts.WANT["off"]["fontconfig"]["hintstyle"], fonts.WANT["off"]["xsettings"]["HintStyle"],
         "fontconfig and xsettings ask the same hint style")
    fc = os.path.join(TMP, "fc41", "fontconfig", "fonts.conf")
    os.makedirs(os.path.dirname(fc))
    today = open(os.path.join(ROOT, "tests", "fixtures", "fonts.conf.2026-11-16")).read()
    saved = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", fonts.ENV_PIN)}
    os.environ["XDG_CONFIG_HOME"] = os.path.dirname(os.path.dirname(fc))
    os.environ[fonts.ENV_PIN] = "off"
    try:
        t.eq(fonts.fontconfig_file(), fc, "the test's own fonts.conf")
        with open(fc, "w") as f:
            f.write(today)
        L = fonts.layers()["fontconfig"]
        t.eq((L["values"]["antialias"], L["values"]["hintstyle"], L["agree"]), ("false", "hintslight", False),
             "today's file under off: antialias agrees, hintslight does not: the layer disagrees until the next switch")
        with open(fc, "w") as f:
            f.write(fonts.fontconfig_with(today, fonts.WANT["off"]["fontconfig"]))
        t.ok(fonts.layers()["fontconfig"]["agree"], "after the switch's write: agrees")
        with open(fc, "w") as f:
            f.write("<fontconfig>\n" + ' <match target="font">\n  <edit mode="assign" name="antialias">\n   <bool>true</bool>\n'
                    "  </edit>\n </match>\n</fontconfig>\n")
        os.environ[fonts.ENV_PIN] = "on"
        t.ok(fonts.layers()["fontconfig"]["agree"], "on with no hintstyle block: fontconfig's own hintslight counts")
        os.environ[fonts.ENV_PIN] = "off"
        t.eq(fonts.layers()["fontconfig"]["agree"], False, "off with antialias true: disagrees")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_config_windows_0241():
    """0.2.41: $<APP>_CONFIG names the settings file only; windows.json never becomes it."""
    saved = os.environ.get("NFUA_CALC_CONFIG")
    try:
        os.environ.pop("NFUA_CALC_CONFIG", None)
        t.eq(config.path("nfua-calc", "windows.json"), os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua-calc", "windows.json"),
             "no override: windows.json in the app's folder")
        cfg = os.path.join(TMP, "cfg41", "calc.json")
        os.environ["NFUA_CALC_CONFIG"] = cfg
        t.eq(config.path("nfua-calc", "settings.json"), cfg, "the override still names the settings file")
        t.eq(config.path("nfua-calc", "windows.json"), os.path.join(TMP, "cfg41", "calc.windows.json"),
             "...but windows.json is its own file beside it (until 0.2.40: the settings file itself)")
        os.environ["NFUA_CALC_CONFIG"] = os.path.join(TMP, "cfg41", "noext")
        t.eq(config.path("nfua-calc", config.PLACES_FILE), os.path.join(TMP, "cfg41", "noext.windows.json"), "an override without .json")
    finally:
        os.environ.pop("NFUA_CALC_CONFIG", None) if saved is None else os.environ.__setitem__("NFUA_CALC_CONFIG", saved)


def test_atomic_write_dir_fsync_0244():
    """0.2.44 (M-67): atomic_write fsyncs the parent directory after os.replace, and tolerates OSError."""
    import errno
    p = os.path.join(TMP, "fsync44", "state.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    calls = []
    orig_fsync = os.fsync
    orig_replace = os.replace
    replaced = []

    def wrap_replace(src, dst):
        replaced.append((src, dst))
        return orig_replace(src, dst)

    def wrap_fsync(fd):
        calls.append((fd, len(replaced)))
        return orig_fsync(fd)

    os.replace = wrap_replace
    os.fsync = wrap_fsync
    try:
        config.atomic_write(p, {"ok": True})
    finally:
        os.replace = orig_replace
        os.fsync = orig_fsync
    t.ok(len(calls) == 2 and calls[0][1] == 0 and calls[1][1] == 1,
         "atomic_write fsyncs file before os.replace and parent dir after os.replace", calls)
    t.eq(json.load(open(p)), {"ok": True}, "file written cleanly")

    def fail_dir_fsync(fd):
        if len(replaced) >= 2:
            raise OSError(errno.EINVAL, "dir fsync unsupported")
        return orig_fsync(fd)

    os.replace = wrap_replace
    os.fsync = fail_dir_fsync
    try:
        config.atomic_write(p, {"ok": 2})
    finally:
        os.replace = orig_replace
        os.fsync = orig_fsync
    t.eq(json.load(open(p)), {"ok": 2}, "OSError on parent-dir fsync is safely ignored")
    left = [f for f in os.listdir(os.path.dirname(p)) if ".tmp" in f]
    t.eq(left, [], "no temp files left after atomic_write")


def test_atomic_write_0245():
    """0.2.45 (AUD-87, AUD-47): atomic_write follows symlinks, preserves st_mode, uses unique temp files;
    fonts.undo() keeps backup on partial failure, skips corrupt backups, writes state.json last."""
    import threading
    from nfua_common import fonts as cfonts

    d = os.path.join(TMP, "aw0245")
    os.makedirs(d, exist_ok=True)
    real_cfg = os.path.join(d, "target.json")
    link_cfg = os.path.join(d, "link.json")
    open(real_cfg, "w").write('{"v": 0}\n')
    os.chmod(real_cfg, 0o600)
    os.symlink(real_cfg, link_cfg)

    config.atomic_write(link_cfg, {"v": 1})
    t.ok(os.path.islink(link_cfg) and os.path.realpath(link_cfg) == os.path.realpath(real_cfg),
         "atomic_write preserves symlink instead of replacing it", os.path.islink(link_cfg))
    t.eq(json.load(open(real_cfg)), {"v": 1}, "atomic_write updates symlink target content")
    t.eq(os.stat(real_cfg).st_mode & 0o777, 0o600, "atomic_write preserves st_mode 0o600")

    errs = []
    conc = os.path.join(d, "concurrent.json")
    def writer(i):
        try:
            for k in range(10):
                config.atomic_write(conc, {"w": i, "k": k})
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    for th in ts:
        th.start()
    for th in ts:
        th.join(10)
    t.eq(errs, [], "concurrent atomic_write calls succeed with unique temp names", errs)
    t.ok(isinstance(json.load(open(conc)), dict), "concurrent atomic_write leaves valid JSON")

    # fonts.py AUD-47: corrupt backup skipped, partial failure keeps backup intact
    broot = os.path.join(TMP, "fbackup0245")
    bad_dir = os.path.join(broot, "20261128-999999-000001")
    good_dir = os.path.join(broot, "20261128-100000-000001")
    os.makedirs(bad_dir, exist_ok=True)
    open(os.path.join(bad_dir, "state.json"), "w").write("{broken")
    fc_file = os.path.join(TMP, "fcfg0245", "fonts.conf")
    set_file = os.path.join(TMP, "fcfg0245", "fonts.json")
    snap = {"fontconfig": b"<fontconfig/>", "setting": b'{"smoothing": "off"}\n',
            "xsettings": {"antialias": 0}, "xresources": None}
    orig_br = cfonts.backup_root
    orig_fc = cfonts.fontconfig_file
    orig_sf = cfonts.setting_file
    orig_guard = cfonts.guard
    orig_wl = cfonts._write_layers
    cfonts.backup_root = lambda: broot
    cfonts.fontconfig_file = lambda: fc_file
    cfonts.setting_file = lambda: set_file
    cfonts.guard = lambda: "sandbox"
    try:
        cfonts._save(good_dir, snap)
        t.ok(os.path.isfile(os.path.join(good_dir, "state.json")), "_save creates state.json last atomically")

        cfonts._write_layers = lambda *a: {"fontconfig": "written", "xsettings": "failed: timeout", "xresources": "nothing to restore"}
        rep = cfonts.undo()
        t.ok(rep.get("partial") is True and os.path.isdir(good_dir) and not os.path.exists(good_dir + ".undone"),
             "partial undo failure skips corrupt backup and keeps valid backup (not marked .undone)", rep)

        # Missing payload file when *_exists=True must skip backup, NOT pass None & delete config
        incomplete_dir = os.path.join(broot, "20261128-200000-000001")
        os.makedirs(incomplete_dir, exist_ok=True)
        config.atomic_write(os.path.join(incomplete_dir, "state.json"), {
            "fontconfig_file": fc_file, "setting_file": set_file,
            "fontconfig_exists": True, "setting_exists": False,
            "xsettings": None, "xresources": None,
        })
        called_with = []
        def rec_wl(*a):
            called_with.append(a)
            return {"fontconfig": "written", "xsettings": "written", "xresources": "nothing to restore"}
        cfonts._write_layers = rec_wl
        rep2 = cfonts.undo()
        t.ok(not rep2.get("partial") and os.path.isdir(good_dir + ".undone") and called_with and called_with[0][0] == b"<fontconfig/>",
             "missing payload backup skipped (no config deletion); clean undo marks backup .undone", (rep2, called_with))
    finally:
        cfonts.backup_root = orig_br
        cfonts.fontconfig_file = orig_fc
        cfonts.setting_file = orig_sf
        cfonts.guard = orig_guard
        cfonts._write_layers = orig_wl


def test_recent_0247():
    """0.2.47 (M-141): nfua_common.recent XBEL 1.0 atomic writer & reader."""
    import html
    import re
    import xml.etree.ElementTree as ET
    from nfua_common import recent

    # 1. default_path respects XDG_DATA_HOME
    xdg = os.path.join(TMP, "recent-xdg")
    os.makedirs(xdg, exist_ok=True)
    t.eq(recent.default_path({"XDG_DATA_HOME": xdg, "HOME": os.environ["HOME"]}),
         os.path.join(xdg, "recently-used.xbel"),
         "recent.default_path() respects XDG_DATA_HOME")

    # 2. Recording existing file + MIME guessing + explicit MIME + special characters
    work = os.path.join(TMP, "recent-work")
    os.makedirs(work, exist_ok=True)
    f_txt = os.path.join(work, "a&b #1?.txt")
    f_bin = os.path.join(work, "blob.customext")
    d_sub = os.path.join(work, "folder item")
    os.makedirs(d_sub, exist_ok=True)
    open(f_txt, "w", encoding="utf-8").write("hello\n")
    open(f_bin, "wb").write(b"\x00\x01")
    xbel = os.path.join(xdg, "recently-used.xbel")

    old_xdg = os.environ.get("XDG_DATA_HOME")
    os.environ["XDG_DATA_HOME"] = xdg
    try:
        t.ok(recent.record(f_txt, app_name="nfua-notepad", now=1700000100),
             "record() writes default XDG_DATA_HOME/recently-used.xbel")
    finally:
        if old_xdg is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = old_xdg

    t.ok(os.path.isfile(xbel), "recently-used.xbel created in XDG_DATA_HOME")
    t.eq([n for n in os.listdir(xdg) if n.startswith(".")], [],
         "atomic write leaves no temporary files behind")

    # Verify XML structure + Start Menu regex compatibility
    raw = open(xbel, encoding="utf-8").read()
    root = ET.fromstring(raw)
    t.eq((root.tag, root.get("version")), ("xbel", "1.0"), "XBEL 1.0 root element")
    t.ok('xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"' in raw
         and 'xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info"' in raw,
         "XBEL declares bookmark and mime namespaces cleanly")
    m = re.search(r'<bookmark\s+([^>]*)>', raw)
    t.ok(m is not None, "bookmark element matches Start Menu scanner pattern")
    attrs = {k: html.unescape(v) for k, v in re.findall(r'(\w+)="([^"]*)"', m.group(1))}
    t.eq(attrs.get("modified"), "2023-11-14T22:15:00Z", "ISO-8601 UTC modified timestamp")

    items = recent.read(xbel_path=xbel)
    t.eq(len(items), 1, "read() returns 1 recorded item")
    t.eq((items[0]["path"], items[0]["mime"]), (os.path.realpath(f_txt), "text/plain"),
         "read() unquotes special chars (&, #, ?) and detects text/plain MIME")
    t.eq(items[0]["apps"], [{"name": "nfua-notepad", "exec": "'nfua-notepad %u'",
                             "modified": "2023-11-14T22:15:00Z", "count": 1}],
         "bookmark:application metadata recorded")

    # 3. Deduping by href & incrementing count & multi-app entries & explicit MIME override
    t.ok(recent.record(f_txt, app_name="nfua-notepad", xbel_path=xbel, now=1700000200),
         "re-recording same file updates existing entry")
    t.ok(recent.record(f_txt, app_name="nfua-explorer", mime="text/markdown", xbel_path=xbel, now=1700000300),
         "second app with explicit mime updates metadata")
    items = recent.read(xbel_path=xbel)
    t.eq(len(items), 1, "deduped by href (still 1 entry)")
    t.eq((items[0]["added"], items[0]["modified"], items[0]["mime"]),
         ("2023-11-14T22:15:00Z", "2023-11-14T22:18:20Z", "text/markdown"),
         "added timestamp preserved, modified updated, explicit mime overrides")
    t.eq([(a["name"], a["count"]) for a in items[0]["apps"]],
         [("nfua-notepad", 2), ("nfua-explorer", 1)],
         "app count incremented and second app appended")

    # 4. Directory and unknown extension MIME fallbacks
    t.ok(recent.record(d_sub, app_name="nfua-explorer", xbel_path=xbel, now=1700000400),
         "record() accepts directory path")
    t.ok(recent.record(f_bin, app_name="nfua-app", xbel_path=xbel, now=1700000500),
         "record() accepts unknown extension file")
    all_items = recent.read(xbel_path=xbel)
    t.eq([(x["path"], x["mime"]) for x in all_items],
         [(os.path.realpath(f_bin), "application/octet-stream"),
          (os.path.realpath(d_sub), "inode/directory"),
          (os.path.realpath(f_txt), "text/markdown")],
         "newest-first order, inode/directory for dirs, octet-stream fallback")
    t.eq([x["path"] for x in recent.read(xbel_path=xbel, include_dirs=False)],
         [os.path.realpath(f_bin), os.path.realpath(f_txt)],
         "read(include_dirs=False) filters out directories")

    # 5. Non-existent path ignored gracefully without crashing or changing file
    before = open(xbel, encoding="utf-8").read()
    t.eq(recent.record(os.path.join(work, "does-not-exist.txt"), app_name="nfua-notepad", xbel_path=xbel),
         False, "non-existent path returns False")
    t.eq(recent.record("", app_name="nfua-notepad", xbel_path=xbel), False, "empty path returns False")
    t.eq(open(xbel, encoding="utf-8").read(), before, "XBEL file untouched for non-existent path")

    # 6. Deleted recorded file skipped when existing_only=True, visible when existing_only=False
    os.unlink(f_bin)
    t.eq([x["path"] for x in recent.read(xbel_path=xbel, existing_only=True)],
         [os.path.realpath(d_sub), os.path.realpath(f_txt)],
         "read(existing_only=True) skips deleted files")
    t.eq(len(recent.read(xbel_path=xbel, existing_only=False)), 3,
         "read(existing_only=False) keeps deleted entries")

    # 7. Capping to limit (200 default, tested with explicit cap and >200 entries)
    cap_xbel = os.path.join(TMP, "recent-cap", "recently-used.xbel")
    cap_files = []
    for i in range(205):
        fp = os.path.join(work, "f_%03d.txt" % i)
        open(fp, "w").write("x")
        cap_files.append(fp)
    # Seed 204 entries quickly via XML and record the 205th via record() to test default 200 cap
    os.makedirs(os.path.dirname(cap_xbel), exist_ok=True)
    seed_root = ET.Element("xbel", {"version": "1.0"})
    for i in range(204):
        ts = "2023-11-14T00:%02d:%02dZ" % (i // 60, i % 60)
        ET.SubElement(seed_root, "bookmark", {"href": recent.Path(cap_files[i]).resolve().as_uri(),
                                              "added": ts, "modified": ts, "visited": ts})
    ET.ElementTree(seed_root).write(cap_xbel, encoding="utf-8", xml_declaration=True)
    t.ok(recent.record(cap_files[204], app_name="nfua-notepad", xbel_path=cap_xbel, now=1700001000),
         "record() succeeds when capping over 200 entries")
    capped = recent.read(xbel_path=cap_xbel)
    t.eq(len(capped), recent.DEFAULT_LIMIT, "caps to DEFAULT_LIMIT (200) newest entries")
    t.eq((capped[0]["path"], capped[-1]["path"]),
         (os.path.realpath(cap_files[204]), os.path.realpath(cap_files[5])),
         "capping drops oldest 5 entries and keeps 200 newest")

    # 8. Corrupt/missing XML handled cleanly, unwritable target handled cleanly
    corrupt = os.path.join(TMP, "recent-corrupt.xbel")
    open(corrupt, "w").write("<xbel><broken")
    t.eq(recent.read(xbel_path=corrupt), [], "corrupt XBEL read() returns []")
    t.eq(recent.read(xbel_path=os.path.join(TMP, "no-such.xbel")), [], "missing XBEL read() returns []")
    t.ok(recent.record(f_txt, app_name="nfua-notepad", xbel_path=corrupt, now=1700002000),
         "record() recovers cleanly from corrupt XBEL")
    t.eq(len(recent.read(xbel_path=corrupt)), 1, "recovered XBEL contains recorded item")
    t.eq(recent.record(f_txt, app_name="nfua-notepad", xbel_path="/proc/1/nonexistent/recently-used.xbel"),
         False, "unwritable xbel_path returns False without crashing")

    # 9. XML 1.0 illegal control characters & surrogates sanitized across round-trip
    ctrl_xbel = os.path.join(TMP, "recent-ctrl.xbel")
    t.ok(recent.record(f_txt, app_name="nfua\x00-\x01\x0bapp", exec_cmd="run\x00\x0c %u",
                       mime="text/\x00plain\x0b", xbel_path=ctrl_xbel, now=1700003000),
         "record() succeeds when inputs contain XML 1.0 illegal control chars")
    t.ok(recent.record(d_sub, app_name="nfua\udc80-dir", xbel_path=ctrl_xbel, now=1700003001),
         "subsequent record() preserves history without ParseError after control chars/surrogates")
    ctrl_items = recent.read(xbel_path=ctrl_xbel)
    t.eq(len(ctrl_items), 2, "both entries survive XML round-trip after control-char sanitization")
    t.eq((ctrl_items[1]["mime"], ctrl_items[1]["apps"][0]["name"], ctrl_items[1]["apps"][0]["exec"]),
         ("text/plain", "nfua-app", "run %u"),
         "control chars stripped from mime, app_name, and exec_cmd")

    # 10. file://localhost/... decoding and metadata owner preference in read()
    host_xbel = os.path.join(TMP, "recent-localhost.xbel")
    local_uri = "file://localhost" + recent.Path(f_txt).resolve().as_uri()[7:]
    with open(host_xbel, "w", encoding="utf-8") as fh:
        fh.write(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<xbel version="1.0" xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks"'
            ' xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info">\n'
            f'  <bookmark href="{html.escape(local_uri)}" added="2023-11-14T22:15:00Z"'
            ' modified="2023-11-14T22:15:00Z" visited="2023-11-14T22:15:00Z">\n'
            '    <info>\n'
            '      <metadata owner="http://example.org/other"><mime:mime-type type="application/x-other"/></metadata>\n'
            '      <metadata owner="http://freedesktop.org"><mime:mime-type type="text/plain"/></metadata>\n'
            '    </info>\n'
            '  </bookmark>\n'
            '</xbel>\n'
        )
    host_items = recent.read(xbel_path=host_xbel)
    t.eq(len(host_items), 1, "read() accepts file://localhost/... URIs")
    t.eq((host_items[0]["path"], host_items[0]["mime"]),
         (os.path.realpath(f_txt), "text/plain"),
         "read() decodes file://localhost/... and prefers freedesktop.org metadata")

    # 11. PermissionError on existing XBEL fails cleanly without overwriting
    perm_xbel = os.path.join(TMP, "recent-perm.xbel")
    t.ok(recent.record(f_txt, app_name="nfua-notepad", xbel_path=perm_xbel, now=1700004000),
         "create XBEL before PermissionError check")
    orig_perm_text = open(perm_xbel, encoding="utf-8").read()
    os.chmod(perm_xbel, 0o000)
    try:
        # Only meaningful as non-root (root bypasses DAC read bits)
        if os.geteuid() != 0:
            t.eq(recent.record(d_sub, app_name="nfua-explorer", xbel_path=perm_xbel, now=1700004001),
                 False, "PermissionError on existing XBEL returns False without overwriting")
            t.eq(recent.read(xbel_path=perm_xbel), [],
                 "PermissionError on existing XBEL returns [] in read()")
    finally:
        os.chmod(perm_xbel, 0o644)
    t.eq(open(perm_xbel, encoding="utf-8").read(), orig_perm_text,
         "unreadable XBEL content preserved untouched after PermissionError")

    # 12. Real-home write suppression under agent_in_tree() (both harnessed and unharnessed)
    real_data = os.path.join(REAL_HOME, ".local", "share")
    real_xbel = os.path.join(real_data, "recently-used.xbel")
    before_sig = config.signature(real_xbel)
    old_xdg_2 = os.environ.get("XDG_DATA_HOME")
    os.environ["XDG_DATA_HOME"] = real_data
    try:
        t.eq(recent.record(f_txt, app_name="nfua-notepad"), False,
             "harnessed record() suppresses write when XDG_DATA_HOME points to real home")
    finally:
        if old_xdg_2 is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = old_xdg_2
    t.eq(config.signature(real_xbel), before_sig, "real ~/.local/share/recently-used.xbel untouched (harnessed)")

    # Unharnessed subshell inside agent session (NFUA_HARNESS unset, HOME=REAL_HOME, XDG_DATA_HOME=real_data)
    from nfua_common import automation
    marker = automation.prefixes()[0]
    sub_code = "\n".join([
        "import sys",
        "sys.path.insert(0, %r)" % ROOT,
        "from nfua_common import recent",
        "print('RES', recent.record(%r, app_name='nfua-notepad'))" % f_txt,
    ])
    sub_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": REAL_HOME,
        "XDG_DATA_HOME": real_data,
        marker + "AGENT": "1",
    }
    r_sub = subprocess.run([sys.executable, "-c", sub_code], capture_output=True, text=True, timeout=30, env=sub_env)
    t.ok(r_sub.returncode == 0 and r_sub.stdout.strip() == "RES False",
         "unharnessed agent subshell suppresses write to real ~/.local/share/recently-used.xbel",
         (r_sub.returncode, r_sub.stdout, r_sub.stderr))
    t.eq(config.signature(real_xbel), before_sig, "real ~/.local/share/recently-used.xbel untouched (unharnessed)")

    # Verify _is_real_home_blocked explicitly against a simulated real_home when agent_in_tree() is truthy vs falsy
    sim_real = os.path.join(TMP, "sim-real-home")
    sim_target = os.path.join(sim_real, ".local", "share", "recently-used.xbel")
    os.makedirs(os.path.dirname(sim_target), exist_ok=True)
    orig_agent_in_tree = automation.agent_in_tree
    orig_in_test = recent.paths.in_test
    try:
        recent.paths.in_test = lambda _env=None: False
        automation.agent_in_tree = lambda *a, **kw: 99999
        t.eq(recent._is_real_home_blocked(sim_target, environ={"HOME": sim_real}, real_home=sim_real), True,
             "_is_real_home_blocked is True when agent_in_tree() is truthy and target is in real home")
        automation.agent_in_tree = lambda *a, **kw: None
        t.eq(recent._is_real_home_blocked(sim_target, environ={"HOME": sim_real}, real_home=sim_real), False,
             "_is_real_home_blocked is False on clean normal desktop (agent_in_tree() is None)")
    finally:
        automation.agent_in_tree = orig_agent_in_tree
        recent.paths.in_test = orig_in_test


def test_signin_alt_theme_0250():
    """M-182: signin recognizes -Alt A/B theme slots in base_of, is_our_theme, theme_choice, targets and plan."""
    import shutil
    from nfua_common import signin
    saved = {k: os.environ.get(k) for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", signin.ENV_SYSTEM_XFCONF_DIR)}
    root = os.path.join(TMP, "themes-alt-0250")
    data = os.path.join(root, "data")
    cfg = os.path.join(root, "cfg")
    os.environ["XDG_DATA_HOME"] = data
    os.environ["XDG_CONFIG_HOME"] = cfg
    os.environ[signin.ENV_SYSTEM_XFCONF_DIR] = os.path.join(root, "sysxfconf")
    old = signin.our_bases()[-1]

    def mk(name):
        p = os.path.join(data, "themes", name, "xfwm4", "themerc")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()

    def write_xfwm4_theme(name):
        xf = signin.xfconf_dir()
        os.makedirs(xf, exist_ok=True)
        with open(os.path.join(xf, "xfwm4.xml"), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<channel name="xfwm4" version="1.0">\n'
                    '  <property name="general" type="empty">\n'
                    '    <property name="theme" type="string" value="%s"/>\n'
                    '  </property>\n'
                    '</channel>\n' % name)

    try:
        # 1. base_of and is_our_theme with -Alt slots (NFUA + legacy families) and non-matches
        t.eq((signin.base_of("NFUA-Alt"), signin.base_of("NFUA-150-Alt"), signin.base_of("NFUA-100-Alt")),
             ("NFUA", "NFUA", "NFUA"), "base_of strips -Alt from NFUA and NFUA-<pct>-Alt")
        t.eq((signin.is_our_theme("NFUA-Alt"), signin.is_our_theme("NFUA-150-Alt")),
             (True, True), "is_our_theme accepts NFUA-Alt and NFUA-150-Alt")
        for b in signin.our_bases()[1:]:
            t.eq((signin.base_of(b + "-Alt"), signin.base_of(b + "-150-Alt"),
                  signin.is_our_theme(b + "-Alt"), signin.is_our_theme(b + "-150-Alt")),
                 (b, b, True, True), "legacy -Alt family recognized: %s" % b)
        for bad in ("Default-Alt", "-Alt", "NFUA-Alt-Alt", "NFUA--Alt", "NFUA-abc-Alt", "NFUA-150-Alt2", "", None):
            t.eq((signin.base_of(bad), signin.is_our_theme(bad)), (None, False),
                 "invalid or foreign -Alt rejected: %r" % (bad,))

        # 2. theme_choice / targets / plan with NFUA-Alt and NFUA-150-Alt
        for n in ("NFUA", "NFUA-Alt", "NFUA-150", "NFUA-150-Alt"):
            mk(n)
        t.eq(signin.theme_choice(2.0, "NFUA-Alt"), ("NFUA-Alt", "exact"),
             "same scale on NFUA-Alt stays on NFUA-Alt (no needless slot bounce)")
        t.eq(signin.theme_choice(1.5, "NFUA-150-Alt"), ("NFUA-150-Alt", "exact"),
             "same scale on NFUA-150-Alt stays on NFUA-150-Alt")
        t.ok(("xfwm4", "/general/theme") not in signin.targets(2.0, "NFUA-Alt", state={}),
             "targets() does not bounce NFUA-Alt at scale 2.0")
        t.ok(("xfwm4", "/general/theme") not in signin.targets(1.5, "NFUA-150-Alt", state={}),
             "targets() does not bounce NFUA-150-Alt at scale 1.5")

        # Scale changed: switches cleanly to target scale's theme
        t.eq(signin.theme_choice(1.5, "NFUA-Alt"), ("NFUA-150", "exact"),
             "scale change 2.0 -> 1.5 from NFUA-Alt selects NFUA-150")
        t.eq(signin.theme_choice(2.0, "NFUA-150-Alt"), ("NFUA", "exact"),
             "scale change 1.5 -> 2.0 from NFUA-150-Alt selects NFUA")
        t.eq(signin.targets(1.5, "NFUA-Alt", state={}).get(("xfwm4", "/general/theme")),
             ("string", "NFUA-150"), "targets() writes NFUA-150 when scale changes from NFUA-Alt")

        # plan() checks
        write_xfwm4_theme("NFUA-Alt")
        p_same = signin.plan(2.0)
        t.eq((p_same["theme_now"], p_same["theme_choice"], p_same["theme_for_scale"], p_same["theme_folder_exists"]),
             ("NFUA-Alt", "exact", "NFUA-Alt", True), "plan(2.0) on NFUA-Alt keeps NFUA-Alt")
        t.ok("xfwm4:/general/theme" not in p_same["targets"] and "xfwm4:/general/theme" not in p_same["differs_in_files"],
             "plan(2.0) on NFUA-Alt has no theme diff")
        p_chg = signin.plan(1.5)
        t.eq((p_chg["theme_now"], p_chg["theme_choice"], p_chg["theme_for_scale"], p_chg["theme_folder_exists"]),
             ("NFUA-Alt", "exact", "NFUA-150", True), "plan(1.5) on NFUA-Alt targets NFUA-150")
        t.eq(p_chg["targets"].get("xfwm4:/general/theme"), ("string", "NFUA-150"),
             "plan(1.5) writes NFUA-150 into targets")

        # Only -Alt exists for target scale (base NFUA-150 removed)
        shutil.rmtree(os.path.join(data, "themes", "NFUA-150"))
        t.eq(signin.theme_choice(1.5, "NFUA-Alt"), ("NFUA-150-Alt", "exact"),
             "when only NFUA-150-Alt exists, scale change selects NFUA-150-Alt")
        t.eq(signin.theme_choice(1.5, "NFUA"), ("NFUA-150-Alt", "exact"),
             "when only NFUA-150-Alt exists, NFUA -> NFUA-150-Alt")

        # Current -Alt deleted while base exists -> recovers to base
        shutil.rmtree(os.path.join(data, "themes", "NFUA-Alt"))
        t.eq(signin.theme_choice(2.0, "NFUA-Alt"), ("NFUA", "exact"),
             "missing NFUA-Alt falls back to installed NFUA")

        # Nearest installed with -Alt slot
        shutil.rmtree(os.path.join(data, "themes", "NFUA"))
        mk("NFUA-100")
        t.eq(signin.theme_choice(1.75, "NFUA-150-Alt"), ("NFUA-150-Alt", "nearest installed"),
             "nearest installed keeps current NFUA-150-Alt when it is nearest")
        t.eq(signin.theme_choice(1.25, "NFUA-100"), ("NFUA-150-Alt", "nearest installed"),
             "nearest installed tie at 1.25 picks larger NFUA-150-Alt")

        # Legacy family -Alt fallback when no NFUA themes are installed
        shutil.rmtree(os.path.join(data, "themes", "NFUA-150-Alt"))
        shutil.rmtree(os.path.join(data, "themes", "NFUA-100"))
        mk(old + "-Alt")
        mk(old + "-150")
        t.eq(signin.theme_choice(2.0, old + "-Alt"), (old + "-Alt", "current family"),
             "legacy -Alt stays on current family -Alt when scale unchanged and NFUA absent")
        t.eq(signin.theme_choice(1.5, old + "-Alt"), (old + "-150", "current family"),
             "legacy -Alt switches to legacy scale theme when scale changes and NFUA absent")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_r20_winit_scale_0254():
    """0.2.54 (R20): signin exports WINIT_X11_SCALE_FACTOR cleanly across scales; offscreen/noscreen drop it."""
    from nfua_common import signin
    from nfua_common.testing import offscreen
    for s_, want in ((1.0, "1"), (1.25, "1.25"), (1.5, "1.5"), (1.75, "1.75"), (2.0, "2"), (2.5, "2.5"), (3.0, "3")):
        ev = signin.env_values(s_)
        t.eq(ev.get("WINIT_X11_SCALE_FACTOR"), want, "env_values(%g) sets WINIT_X11_SCALE_FACTOR=%s (no trailing .0)" % (s_, want))
        t.ok(("export WINIT_X11_SCALE_FACTOR=%s\n" % want) in signin.sh_lines(s_),
             "sh_lines(%g) exports WINIT_X11_SCALE_FACTOR=%s" % (s_, want))
    t.ok("WINIT_X11_SCALE_FACTOR" in offscreen.DROP, "offscreen.DROP includes WINIT_X11_SCALE_FACTOR")
    e = {"WINIT_X11_SCALE_FACTOR": "1.5", "DISPLAY": ":0", "PATH": "/usr/bin"}
    offscreen.setup(sandbox=False, env=e)
    t.ok("WINIT_X11_SCALE_FACTOR" not in e, "offscreen.setup() drops WINIT_X11_SCALE_FACTOR", e)
    r = subprocess.run(["bash", "-c", '. nfua_common/testing/hidden.sh; WINIT_X11_SCALE_FACTOR=1.5 nfua_noscreen sh -c \'echo "${WINIT_X11_SCALE_FACTOR-none}"\''],
                       capture_output=True, text=True, cwd=ROOT)
    t.eq(r.stdout.strip(), "none", "nfua_noscreen drops WINIT_X11_SCALE_FACTOR")


for fn in (test_package, test_instance, test_glib_server, test_config, test_cli, test_restart, test_restart_display_0232, test_fixed_units_0216, test_adopt_0221, test_scale, test_theme,
           test_winstate, test_installer, test_instance_016, test_cli_setmany, test_shot_refuses_real_screen, test_keys_refuse, test_cli_017, test_restart_test_mode, test_later_and_ping, test_detached_no_warning, test_idle_servers_do_not_wake,
           test_long_socket_path, test_clamp_and_mouse_guard, test_no_unclosed_sockets, test_fmt, test_fmt_region, test_clock_week_027, test_region_keys_0223, test_signin_theme_029, test_signin_alt_theme_0250, test_hidden_screen_0210, test_fonts_default_0211, test_theme_metrics, test_offscreen_models, test_0111, test_every_module_imports, test_offscreen_never_opens_display, test_0113, test_0114, test_0116, test_0118, test_0119, test_0120, test_0121, test_0122, test_0123, test_0124, test_0125, test_0126, test_0127, test_0128, test_0128_vfs, test_0130, test_scale_xfconf_0237, test_signin_screens_0237, test_hidden_gdk_dpi_0237, test_signin_cursor_0240,
           test_autostart_keeps_off_0240, test_fmt_watch_0241, test_fonts_hintfull_0241, test_config_windows_0241, test_atomic_write_dir_fsync_0244, test_atomic_write_0245, test_recent_0247, test_r20_winit_scale_0254):
    t.section(fn)

import shutil
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
