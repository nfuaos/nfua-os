#!/usr/bin/env python3
"""--status / --get / --set, one start at a time, --quit, against real viewer processes (offscreen,
own socket and config, never the real session).

    python3 tests/test_hooks.py
"""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _isolate  # noqa: E402  private bus / HOME first
RUN = os.path.join(os.path.dirname(HERE), "run.py")
box = tempfile.mkdtemp(prefix="pvhooks-")
env = {k: v for k, v in os.environ.items()
       if k not in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER", "XDG_CONFIG_HOME") and not k.startswith("CLAUDE")}
env.update(QT_QPA_PLATFORM="offscreen", NFUA_PHOTOVIEWER_SERVER=os.path.join(box, "v.sock"),
           NFUA_PHOTOVIEWER_CONFIG=os.path.join(box, "config.json"), NFUA_PHOTOVIEWER_LOG=os.path.join(box, "err.log"),
           XDG_RUNTIME_DIR=box, XDG_DATA_HOME=os.path.join(box, "data"))
CFG = env["NFUA_PHOTOVIEWER_CONFIG"]
fails = []
passed = [0]
procs = []


def run(*a, timeout=30):
    r = subprocess.run([sys.executable, RUN, *a], env=env, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def check(c, m):
    print(("ok   " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
    else:
        passed[0] += 1


def start(*a):
    p = subprocess.Popen([sys.executable, RUN, *a], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    procs.append(p)
    return p


def status():
    rc, out, _ = run("--status")
    return json.loads(out)


def wait_running(n=100):
    for _ in range(n):
        if status()["running"]:
            return True
        time.sleep(0.2)
    return False


def file_cfg():
    return json.load(open(CFG))


try:
    open(CFG, "w").write(json.dumps({"keep_zoom": True, "geometry": [1, 2, 3, 4]}))
    before = open(CFG).read()
    rc, out, _ = run("--status")                       # not running
    st = json.loads(out)
    check(rc == 0 and st["running"] is False and st["settings"]["keep_zoom"] is True, "status while not running (from file)")
    check(open(CFG).read() == before, "status wrote nothing")
    rc, out, _ = run("--get", "transparency")
    check(rc == 0 and out == '"checker"', "get while not running")

    # --set while not running: validated like the viewer, edits the file, keeps the other keys
    rc, _, err = run("--set", "loop", "false", "geometry", "1")
    check(rc != 0 and err and open(CFG).read() == before, "bad set while not running changes nothing")
    rc, _, err = run("--set", "slideshow_speed=5")
    check(rc != 0 and "\n" not in err and open(CFG).read() == before, "out of range refused offline")
    rc, _, _ = run("--set", "loop", "false")
    f = file_cfg()
    check(rc == 0 and f["loop"] is False and f["keep_zoom"] is True and f["geometry"] == [1, 2, 3, 4],
          "set KEY VALUE while not running writes the file, keeps other keys")
    rc, _, _ = run("--set", "slideshow_speed=3000")
    check(rc == 0 and file_cfg()["slideshow_speed"] == 3000 and file_cfg()["loop"] is False, "set KEY=VALUE while not running")
    rc, _, _ = run("--set", "targets=" + json.dumps(["/tmp/off-line"]))
    check(rc == 0 and file_cfg()["targets"] == ["/tmp/off-line"] and file_cfg()["geometry"] == [1, 2, 3, 4],
          "targets set while not running")
    run("--set", "targets", "[]")
    check(not [n for n in os.listdir(box) if ".tmp" in n], "no temp file left")

    # two starts at the same moment leave ONE viewer, both pictures shown
    pic = os.path.join(_isolate.ROOT, "corpus", "jpeg_basic.jpg")
    pic2 = os.path.join(_isolate.ROOT, "corpus", "png_rgba.png")
    a, b = start(pic), start(pic2)
    check(wait_running(), "viewer is up after two simultaneous starts")
    deadline = time.time() + 15
    while time.time() < deadline and status()["windows"] < 2:
        time.sleep(0.2)
    st = status()
    time.sleep(1.5)
    left = [p for p in procs if p.poll() is None]
    check(len(left) == 1 and left[0].pid == st["pid"], f"exactly one viewer process remains ({len(left)})")
    check(st["windows"] == 2, f"both pictures opened in it ({st['windows']} windows)")
    check(a.returncode in (0, None) and b.returncode in (0, None), "the second start ended without an error")
    pid = st["pid"]

    st = status()
    check(st["running"] and st["pid"] == pid and st["settings"]["keep_zoom"] is True, "status while running")
    t = time.time()
    status()
    check(time.time() - t < 1.5, "status is quick")
    for kv in (("transparency", "dark"), ("loop", "false"), ("slideshow_speed", "2000"), ("info_panel", "on")):
        rc, _, _ = run("--set", *kv)
        check(rc == 0, f"set {kv[0]}")
    saved = file_cfg()
    check(saved["transparency"] == "dark" and saved["loop"] is False and saved["slideshow_speed"] == 2000
          and saved["info_panel"] is True and saved["geometry"] == [1, 2, 3, 4], "saved, other keys kept")
    check(run("--get", "transparency")[1] == '"dark"', "get follows set")
    check(status()["settings"]["transparency"] == "dark", "status follows set")
    for bad, why in ((("transparency", "pink"), "bad word"), (("loop", "maybe"), "bad bool"),
                     (("slideshow_speed", "5"), "range"), (("geometry", "1"), "unknown key"),
                     (("targets", "/etc"), "path key not exposed")):
        rc, _, err = run("--set", *bad)
        check(rc != 0 and err and "\n" not in err, f"rejected: {why}")
    check(file_cfg()["transparency"] == "dark", "refused values changed nothing")
    check(run("--get", "nope")[0] != 0, "get unknown key fails")

    # targets: a checked list of absolute folder paths, applied to the running viewer and saved
    T = ["/tmp/pv-a", "/tmp/pv-b/c"]
    rc, out, _ = run("--set", "targets=" + json.dumps(T + ["/tmp/pv-a/", "/tmp/x/../pv-a"]))
    check(rc == 0 and json.loads(out) == T, f"targets set: normalised, no duplicates ({out})")
    check(file_cfg()["targets"] == T and run("--get", "targets")[1] == json.dumps(T), "targets saved and read back")
    check(status()["settings"]["targets"] == T, "status lists targets in order")
    for bad, why in (("[\"rel/dir\"]", "relative path"), ("[\"\"]", "empty path"), ("/tmp/a", "not JSON"),
                     ("{\"a\": 1}", "not a list"), ("[1]", "not strings"), ("[\"/a\\nb\"]", "control character"),
                     (json.dumps(["/tmp/d%d" % i for i in range(10)]), "more than 9")):
        rc, _, err = run("--set", "targets=" + bad)
        check(rc != 0 and err and "\n" not in err, f"targets rejected: {why}")
    check(file_cfg()["targets"] == T, "refused targets changed nothing")
    rc, out, _ = run("--set", "targets", "[]")
    check(rc == 0 and file_cfg()["targets"] == [] and status()["settings"]["targets"] == [], "empty list clears")
    run("--set", "targets=" + json.dumps(T))

    # an outside edit of the file survives a later save by the running viewer
    f = file_cfg()
    f["shuffle"] = True
    json.dump(f, open(CFG, "w"))
    run("--set", "filmstrip", "true")
    f = file_cfg()
    check(f["shuffle"] is True and f["filmstrip"] is True, "an outside file edit survives a save by the running viewer")
    # the viewer's own window state is saved when a window closes, without undoing outside keys
    f["loop"] = True
    json.dump(f, open(CFG, "w"))
    run("--quit")
    for p in procs:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
    f = file_cfg()
    check(f["loop"] is True and f["shuffle"] is True and f["transparency"] == "dark", "outside edit kept at quit")
    check(not os.path.exists(env["NFUA_PHOTOVIEWER_SERVER"]), "socket removed at quit")

    # a copy that holds the socket but never answers is not replaced by a second one
    import socket
    held = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    held.bind(env["NFUA_PHOTOVIEWER_SERVER"])
    held.listen(5)
    sys.path.insert(0, os.path.dirname(HERE))
    os.environ.update(NFUA_PHOTOVIEWER_SERVER=env["NFUA_PHOTOVIEWER_SERVER"], XDG_RUNTIME_DIR=box)
    import wire
    fd = wire.instance.lock(wire.APP)
    t = time.time()
    rc, _, err = run(pic, timeout=40)
    check(rc == 1 and "did not answer" in err and time.time() - t < 20, f"silent copy: no second viewer, clear message ({rc} {err!r})")
    held.close()
    os.unlink(env["NFUA_PHOTOVIEWER_SERVER"])

    # a BUSY copy (answers OPEN only after 3.5 s): the picture is sent once, not again and again
    import threading
    got = []
    busy = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    busy.bind(env["NFUA_PHOTOVIEWER_SERVER"])
    busy.listen(8)

    def serve_busy():
        while True:
            try:
                c, _ = busy.accept()
            except OSError:
                return
            line = c.makefile("rb").readline().decode().strip()
            got.append(line.split("\t")[0])
            if line.startswith("OPEN"):
                time.sleep(3.5)
            try:
                c.sendall(b"OK\n")
            except OSError:
                pass
            c.close()
    threading.Thread(target=serve_busy, daemon=True).start()
    rc, _, err = run(pic, timeout=40)
    check(rc == 0 and got.count("OPEN") == 1, f"busy copy: one OPEN, then it is left alone (rc {rc}, lines {got})")
    busy.close()
    os.close(fd)

    # the installer and the settings migration (tests/test_install.py, its own throwaway HOME)
    r = subprocess.run([sys.executable, os.path.join(HERE, "test_install.py")], capture_output=True, text=True, timeout=240)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    check(r.returncode == 0, f"installer + settings migration ({last})")
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-1500:])

    # the app icon: the user's set picture, installed byte for byte (tests/appicon_test.py, own throwaway HOME)
    ibox = os.path.join(box, "appicon")
    os.makedirs(os.path.join(ibox, "home"))
    os.makedirs(os.path.join(ibox, "run"), mode=0o700)
    ienv = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "XDG_", "DISPLAY", "DBUS"))}
    ienv.update(HOME=os.path.join(ibox, "home"), QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=os.path.join(ibox, "run"),
                PATH="/usr/bin:/bin")
    r = subprocess.run([sys.executable, os.path.join(HERE, "appicon_test.py")], capture_output=True, text=True,
                       timeout=240, env=ienv)
    last = (r.stdout.strip().splitlines() or [""])[-1]
    check(r.returncode == 0, f"app icon = the user's set picture ({last})")
    if r.returncode:
        print(r.stdout[-3000:], r.stderr[-1500:])
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()
    subprocess.run([sys.executable, RUN, "--quit"], env=env)
    shutil.rmtree(box, ignore_errors=True)
print(f"{passed[0]} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
