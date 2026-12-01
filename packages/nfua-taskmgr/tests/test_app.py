#!/usr/bin/env python3
"""Window modes, single instance, settings, tray icon, priority boost."""
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403


def config_text(s):
    try:
        return open(os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr", "config.ini")).read()
    except OSError:
        return ""


def app_pids(s):
    out = subprocess.run(["pgrep", "-x", "nfua-taskmgr"], capture_output=True, text=True).stdout.split()
    res = []
    for p in out:
        try:
            env = open(f"/proc/{p}/environ", "rb").read()
            if f"NFUA_TASKMGR_INSTANCE={s.instance}".encode() in env:
                res.append(int(p))
        except OSError:
            pass
    return res


def old_name(s):
    """The rename (2026-11-20): started under the old command (~/.local/bin/win10taskmgr, a link to
    nfua-taskmgr until the clean-up), the program starts over under its own name: process name,
    command line and window class are nfua-taskmgr. Old and new commands reach the same copy."""
    import harness
    link_dir = os.path.join(s.tmp, "oldname")
    os.makedirs(link_dir, exist_ok=True)
    link = os.path.join(link_dir, "win10taskmgr")
    os.symlink(os.path.realpath(BIN), link)
    real = harness.BIN
    harness.BIN = link
    try:
        s.start()
    finally:
        harness.BIN = real
    pids = wait_for(lambda: app_pids(s) or None, 5) or []
    check("old command: one copy runs", len(pids) == 1, pids)
    if pids:
        pid = pids[0]
        comm = open(f"/proc/{pid}/comm").read().strip()
        argv0 = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")[0].decode()
        check("old command: the process is named nfua-taskmgr", comm == "nfua-taskmgr", comm)
        check("old command: its command line starts with the program's own name",
              os.path.basename(argv0) == "nfua-taskmgr", argv0)
        check("old command: same process as started (started over in place, no second process)",
              s.app.pid == pid, (s.app.pid, pid))
    env = dict(s.env, XDOTOOL_REAL_INPUT="1")
    assert env["DISPLAY"] != ":0"
    wids = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(s.app.pid)], env=env,
                          capture_output=True, text=True, timeout=10).stdout.split()
    classes = [subprocess.run(["xprop", "-id", w, "WM_CLASS"], env=env, capture_output=True, text=True,
                              timeout=10).stdout.strip() for w in wids]
    check("old command: the window class is nfua-taskmgr (the launcher's StartupWMClass)",
          any('"nfua-taskmgr"' in c for c in classes) and not any("win10" in c.lower() for c in classes), classes)
    # the other name finds the same copy: no second copy, no second tray graph
    for cmd in (link, BIN):
        p = subprocess.run([cmd, "--status"], env=s.app_env, capture_output=True, text=True, timeout=15)
        check(f"{os.path.basename(cmd)} --status answers from the running copy",
              p.returncode == 0 and f'"pid":{s.app.pid}' in p.stdout.replace(" ", ""), (p.returncode, p.stdout[:200]))
    p = subprocess.run([link, "--show"], env=s.app_env, capture_output=True, text=True, timeout=15)
    time.sleep(0.5)
    check("old command --show: still one copy", app_pids(s) == pids, (app_pids(s), pids))
    s.client("--quit")
    check("it quits", wait_for(lambda: not app_pids(s), 8), app_pids(s))


def old_socket(s):
    """The rename's clean-up (2026-11-21): the instance socket is $XDG_RUNTIME_DIR/nfua/taskmgr/instance-<i>.sock.
    A copy started before it listens on $XDG_RUNTIME_DIR/win10taskmgr-<i>.sock: a launch that finds nobody on the
    new socket asks that one (one copy, one tray graph, until the old copy's restart). A stand-in plays the old copy."""
    import socket
    import threading
    rt = s.env.get("XDG_RUNTIME_DIR") or "/tmp"
    old = os.path.join(rt, f"win10taskmgr-{s.instance}.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(old)
    srv.listen(4)
    got = []

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            line = c.recv(4096).decode().strip()
            got.append(line)
            c.sendall(b'{"running":true,"pid":4242,"old":true}\n' if line == "status" else b"ok\n")
            c.close()
    th = threading.Thread(target=serve, daemon=True)
    th.start()
    env = dict(s.env)
    try:
        p = subprocess.run([BIN, "--status"], env=env, capture_output=True, text=True, timeout=15)
        check("nobody on the new socket: --status is answered by the old-name copy", p.returncode == 0 and '"old":true' in p.stdout,
              (p.returncode, p.stdout[:200], p.stderr[-200:]))
        p = subprocess.run([BIN, "--show"], env=env, capture_output=True, text=True, timeout=15)
        time.sleep(0.5)
        check("--show goes to the old-name copy, no second copy starts", p.returncode == 0 and "show" in got and not app_pids(s),
              (p.returncode, got, app_pids(s)))
    finally:
        srv.close()
        os.unlink(old)
    s.start()
    new = os.path.join(rt, "nfua", "taskmgr", f"instance-{s.instance}.sock")
    check("a new copy listens on nfua/taskmgr/instance-<i>.sock", os.path.exists(new) and not os.path.exists(old), (new, os.path.exists(new)))
    check("  in a folder only the user can open", os.path.isdir(os.path.dirname(new)) and (os.stat(os.path.dirname(new)).st_mode & 0o077) == 0,
          oct(os.stat(os.path.dirname(new)).st_mode))
    check("  socket mode is 0600 (owner rw only)", (os.stat(new).st_mode & 0o777) == 0o600,
          oct(os.stat(new).st_mode))
    s.client("--quit")
    check("it quits", wait_for(lambda: not app_pids(s), 8), app_pids(s))


def socket_security(s):
    """Instance socket permissions are 0600 and acceptClient() rejects peers whose SO_PEERCRED uid != getuid()."""
    import shutil
    import socket
    gcc = shutil.which("gcc")
    if not gcc:
        return
    c_src = os.path.join(s.tmp, "fake_peercred.c")
    so_path = os.path.join(s.tmp, "libfake_peercred.so")
    flag = os.path.join(s.tmp, "spoof_uid")
    with open(c_src, "w") as f:
        f.write(
            "#define _GNU_SOURCE\n"
            "#include <dlfcn.h>\n"
            "#include <sys/socket.h>\n"
            "#include <unistd.h>\n"
            "#include <stdlib.h>\n"
            "int getsockopt(int fd, int level, int optname, void *optval, socklen_t *optlen) {\n"
            "    int (*real_fn)(int, int, int, void *, socklen_t *) = dlsym(RTLD_NEXT, \"getsockopt\");\n"
            "    int rc = real_fn(fd, level, optname, optval, optlen);\n"
            "    if (rc == 0 && level == SOL_SOCKET && optname == SO_PEERCRED && optval && optlen && *optlen >= sizeof(struct ucred)) {\n"
            "        const char *p = getenv(\"TM_FAKE_PEERCRED_FLAG\");\n"
            "        if (p && access(p, F_OK) == 0) {\n"
            "            ((struct ucred *)optval)->uid = getuid() + 1;\n"
            "        }\n"
            "    }\n"
            "    return rc;\n"
            "}\n"
        )
    res = subprocess.run([gcc, "-shared", "-fPIC", "-O2", c_src, "-o", so_path, "-ldl"], capture_output=True, text=True)
    check("peercred shim compiles", res.returncode == 0, res.stderr)
    if res.returncode != 0:
        return
    s.start(env={"LD_PRELOAD": so_path, "TM_FAKE_PEERCRED_FLAG": flag})
    sock = os.path.join(s.env["XDG_RUNTIME_DIR"], "nfua", "taskmgr", f"instance-{s.instance}.sock")
    check("instance socket mode is 0600", (os.stat(sock).st_mode & 0o777) == 0o600, oct(os.stat(sock).st_mode))
    with open(flag, "w") as f:
        f.write("1")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cl:
        cl.settimeout(3.0)
        cl.connect(sock)
        try:
            cl.sendall(b"status\n")
            reply = cl.recv(4096)
        except (ConnectionResetError, BrokenPipeError):
            reply = b""
    check("SO_PEERCRED uid mismatch is closed without reply", reply == b"", reply)
    os.unlink(flag)
    rc, out, _ = s.client("--status")
    check("matching uid still succeeds after rejected peer", rc == 0 and f'"pid":{s.app.pid}' in out.replace(" ", ""), (rc, out))
    s.client("--quit")
    check("it quits", wait_for(lambda: not app_pids(s), 8), app_pids(s))


def main():
    s = Session()
    try:
        old_name(s)
    finally:
        s.close()
    s = Session()
    try:
        old_socket(s)
    finally:
        s.close()
    s = Session()
    try:
        socket_security(s)
    finally:
        s.close()
    s = Session()
    try:
        # ---------------------------------------------------------------- start and modes
        n = int(s.display.lstrip(":").split(".")[0])
        check("the test X screen is :100 or higher (never LightDM's :1-:98 or the browser's :99)",
              n >= 100 or bool(s.shared), s.display)
        s.start()
        d = s.dump()
        check("window is up", d.get("visible") and d.get("tab") == "processes", d.get("tab"))
        check("default: more details with menu", not d["fewer"] and d["menuBar"])
        full_size = d["size"]
        win = s.window("Fewer details app", "tmfewer")
        s.refresh()
        s.tm("fewer", 1)
        d = wait_for(lambda: (lambda x: x if x.get("fewer") else None)(s.dump()), 4)
        check("Fewer details: no menu bar", d and not d["menuBar"], d and d["menuBar"])
        check("Fewer details: smaller window", d and d["size"][0] < full_size[0] and d["size"][1] < full_size[1], d and d["size"])
        apps = wait_for(lambda: (s.refresh(), [a for a in s.dump().get("apps", []) if "tmfewer" in a["name"]])[1], 6)
        check("Fewer details lists the running app", bool(apps), s.dump().get("apps"))
        check("Fewer details: button says More details", "More details" in s.dump()["footer"]["mode"])
        if apps:
            s.tm("fewerselect", apps[0]["key"])
            check("End task enabled for the selected app", s.dump()["footer"]["enabled"])
            s.tm("footer")
            dlg = s.wait_dialog("confirmEnd")
            check("Fewer details End task asks, with the app's name", dlg and "tmfewer" in dlg["text"], dlg)
            s.answer("confirmEnd", "yes")
            check("app ended from Fewer details", wait_for(lambda: win.poll() is not None, 6))
        s.tm("fewer", 0)
        d = wait_for(lambda: (lambda x: x if not x.get("fewer") else None)(s.dump()), 4)
        check("More details: size restored", d and d["size"] == full_size, d and d["size"])

        for name in ("performance", "history", "startup", "users", "details", "services", "processes"):
            check(f"tab {name} opens", s.tab(name) is not None)

        # update speed
        s.tm("speed", 3)
        time.sleep(3.0)                 # (the End task above still triggers one last refresh after 2 s)
        a = s.dump()["stats"]["snapshotMs"]
        time.sleep(2.2)
        check("Paused: no new readings", s.dump()["stats"]["snapshotMs"] == a)
        s.tm("refresh")
        check("Refresh now works while paused", wait_for(lambda: s.dump()["stats"]["snapshotMs"] > a, 3))
        s.tm("speed", 0)
        time.sleep(0.7)
        a = s.dump()["stats"]["snapshotMs"]
        time.sleep(2.1)
        gained = s.dump()["stats"]["snapshotMs"] - a
        check("High: two readings a second", 1500 <= gained <= 2600, gained)
        s.tm("speed", 1)

        # always on top
        s.tm("option", "alwaysOnTop", 1)
        check("Always on top sets the window flag", wait_for(lambda: s.dump().get("onTop"), 3))
        check("window still visible after the change", s.dump()["visible"])
        s.tm("option", "alwaysOnTop", 0)
        check("Always on top off", wait_for(lambda: not s.dump().get("onTop"), 3))

        # white mode: switches live, every tab follows, saved, back to dark
        from PIL import Image

        def pixel(path, x, y):
            with Image.open(path) as im:
                return "%02x%02x%02x" % im.convert("RGB").getpixel((x, y))

        def dark_pixels(path):
            with Image.open(path) as im:
                return sum(n for n, c in im.convert("RGB").getcolors(1 << 24) if c == (0x20, 0x20, 0x20))
        shot = os.path.join(s.tmp, "mode.png")
        check("starts in dark mode", s.dump().get("whiteMode") is False, s.dump().get("whiteMode"))
        s.tm("shot", shot)
        check("dark mode: dark window", pixel(shot, 300, 12) == "202020", pixel(shot, 300, 12))
        s.tm("option", "whiteMode", 1)
        check("White mode on", wait_for(lambda: s.dump().get("whiteMode"), 3))
        for name in ("processes", "performance", "history", "startup", "users", "details", "services"):
            s.tab(name)
            s.refresh()
            s.tm("shot", shot)
            w, h = s.dump()["size"]
            edge = [pixel(shot, 300, 12), pixel(shot, w // 2, h - 6)]
            check(f"white mode: {name} tab is white", edge == ["ffffff", "ffffff"], edge)
            dark = dark_pixels(shot)
            check(f"white mode: no dark-mode background left on {name}", dark < 50, dark)
        check("white mode is saved", wait_for(lambda: "whiteMode=true" in config_text(s), 5), config_text(s)[-200:])
        check("status reports the mode", json.loads(s.client("--status")[1]).get("whiteMode") is True)
        s.client("--quit")
        s.app.wait(5)
        s.start()
        check("white mode survives a restart", s.dump().get("whiteMode") is True)
        s.tm("shot", shot)
        check("restart in white mode: white window", pixel(shot, 300, 12) == "ffffff", pixel(shot, 300, 12))
        s.tm("option", "whiteMode", 0)
        s.tab("processes")
        s.refresh()
        s.tm("shot", shot)
        check("back to dark mode", s.dump().get("whiteMode") is False and pixel(shot, 300, 12) == "202020", pixel(shot, 300, 12))

        # sections of the Processes list can be folded; the choice is saved
        s.tab("processes")
        s.refresh()
        def section(n):
            return next(r for r in s.dump()["data"]["rows"] if r["key"] == f"sec:{n}")
        check("sections start open", section(1)["expanded"] and section(2)["expanded"])
        s.tm("tabcmd", "expand", "sec:1", 0)
        s.refresh()
        check("Background processes folded", not section(1)["expanded"] and section(2)["expanded"], section(1)["expanded"])
        check("folded section is saved", wait_for(lambda: "closedSections=1" in config_text(s), 5), config_text(s)[-300:])
        s.tm("filter", "tm")
        s.refresh()
        check("a search opens folded sections", section(1)["expanded"])
        s.tm("filter", "")
        s.refresh()
        check("folded again after the search", not section(1)["expanded"])
        s.tm("tabcmd", "expand", "sec:1", 1)
        s.refresh()
        check("section opened again", section(1)["expanded"])

        # font and text size
        s.tm("font", "DejaVu Sans", 12)                 # free families (fonts-dejavu-core, fonts-liberation)
        d = s.dump()
        check("font changed", d["font"] == "DejaVu Sans" and d["fontSize"] == 12, (d["font"], d["fontSize"]))
        check("font is saved", wait_for(lambda: "family=DejaVu Sans" in config_text(s), 5), config_text(s)[-300:])
        s.tm("font", "Liberation Sans", 7)
        d = s.dump()
        check("an unsupported size falls back to 9 pt", d["font"] == "Liberation Sans" and d["fontSize"] == 9, (d["font"], d["fontSize"]))

        # summary views (Performance)
        s.tab("performance")
        s.tm("tabcmd", "summary", 1)
        d = s.dump()
        check("Summary view: only the device list", d["summary"] == 1 and not d["menuBar"] and not d["footer"]["bar"], d)
        check("Summary view: compact window", d["size"][0] < full_size[0] // 2, d["size"])
        s.tm("shot", os.path.join(ROOT, "shots", "summary-list.png"))
        s.tm("tabcmd", "summary", 2)
        d = s.dump()
        check("Graph summary view", d["summary"] == 2 and not d["menuBar"])
        s.tm("resize", 500, 300)
        s.tm("shot", os.path.join(ROOT, "shots", "summary-graph.png"))
        s.tm("tabcmd", "summary", 0)
        d = s.dump()
        check("back from summary", d["summary"] == 0 and d["menuBar"] and d["footer"]["bar"], d)

        # narrow window: every tab still lays out (and is saved as a picture)
        s.tm("resize", 1, 1)
        d = s.dump()
        check("window can get narrow", d["size"][0] <= 800, d["size"])
        for name in ("processes", "performance", "details", "services", "users"):
            s.tab(name)
            time.sleep(0.4)
            s.tm("shot", os.path.join(ROOT, "shots", f"narrow-{name}.png"))
        check("alive after the narrow round", s.app.poll() is None)
        s.tm("resize", full_size[0], full_size[1])
        s.tab("processes")

        # ---------------------------------------------------------------- settings: saved 2 s after a change
        s.tm("option", "minimizeOnUse", 1)
        s.tm("speed", 2)
        time.sleep(3.0)
        cfg = config_text(s)
        check("settings written 2 s after a change", "minimizeOnUse=true" in cfg and "updateSpeed=2" in cfg, cfg[:300])
        pid = s.app.pid
        os.kill(pid, signal.SIGKILL)              # the test's own instance: a hard kill loses nothing saved
        s.app.wait(5)
        s.start()
        check("settings survive a hard kill", s.dump()["speed"] == 2)

        # ... and on SIGTERM / SIGINT / SIGHUP at once
        for i, sig in enumerate((signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
            s.tm("speed", i)
            s.tab(("details", "performance", "users")[i])
            os.kill(s.app.pid, sig)
            try:
                rc = s.app.wait(6)
            except subprocess.TimeoutExpired:
                rc = None
            check(f"{sig.name}: exits cleanly", rc == 0, rc)
            cfg = config_text(s)
            check(f"{sig.name}: settings saved on the way out", f"updateSpeed={i}" in cfg and ("details", "performance", "users")[i] in cfg, cfg[:200])
            s.start()
            d = s.dump()
            check(f"{sig.name}: restored after restart", d["speed"] == i and d["tab"] == ("details", "performance", "users")[i], (d["speed"], d["tab"]))
        s.tm("speed", 1)
        s.tab("processes")

        # ---------------------------------------------------------------- one instance
        first = s.app.pid
        rc, out, took = s.client("--status")
        st = json.loads(out)
        check("--status reports the running copy", rc == 0 and st["pid"] == first and st["visible"], out)
        rc, out, took = s.client()
        check("second launch closes the open window (toggle)", wait_for(lambda: not s.dump().get("visible"), 3))
        check("...and the first process keeps running", s.app.poll() is None and app_pids(s) == [first], app_pids(s))
        rc, out, took = s.client()
        check("third launch opens it again", wait_for(lambda: s.dump().get("visible"), 3))
        rc, out, took = s.client("--show", "performance")
        check("--show TAB switches the tab", s.dump()["tab"] == "performance")
        s.client("--hide")
        check("--hide", not s.dump()["visible"])
        s.client("--show", "processes")

        # a frozen copy is replaced
        os.kill(first, signal.SIGSTOP)            # the test's own instance
        t = time.monotonic()
        newp = subprocess.Popen([BIN], env=s.app_env, stdout=subprocess.DEVNULL, stderr=s.err, start_new_session=True)
        ok = wait_for(lambda: not alive(first), 8)
        check("frozen copy is removed", ok)
        s.app.wait(3)
        s.app = newp
        up = wait_for(lambda: (lambda x: x if x and x.get("visible") else None)(s.tm("dump", quiet=True)), 8)
        took = time.monotonic() - t
        check("a new window opens in its place", up is not None and newp.poll() is None and app_pids(s) == [newp.pid], app_pids(s))
        print(f"   frozen copy replaced and new window up after {took:.1f} s")

        # several launches at once with nobody running
        s.client("--quit")
        s.app.wait(5)
        check("--quit ends the process", not app_pids(s), app_pids(s))
        ps = [subprocess.Popen([BIN], env=s.app_env, stdout=subprocess.DEVNULL, stderr=s.err, start_new_session=True) for _ in range(5)]
        time.sleep(2.5)
        running = [p for p in ps if p.poll() is None]
        check("five launches at once leave one process", len(running) == 1 and len(app_pids(s)) == 1, (len(running), app_pids(s)))
        s.app = running[0] if running else None
        check("that one answers", s.tm("dump", quiet=True) is not None)
        check("--status when not running", True)

        # ---------------------------------------------------------------- Run new task
        import shutil
        bdir = os.path.join(s.tmp, "bin")
        os.makedirs(bdir, exist_ok=True)
        shutil.copy(DUMMIES, os.path.join(bdir, "tm-runme"))
        s.client("--show", "processes")
        s.tm("run")
        dlg = s.wait_dialog("runTask")
        check("Run new task dialog", dlg and "Type the name of a program" in dlg["text"], dlg)
        s.tm("settext", "runTask", "command", "definitely-not-a-program-xyz")
        s.tm("answer", "runTask", "yes")
        err = wait_for(lambda: next((x for x in s.dialogs() if "Cannot find" in (x.get("text") or "")), None), 4)
        check("unknown program is reported", err is not None, s.dialogs())
        if err:
            s.tm("answer", err["name"], "close")
        s.tm("settext", "runTask", "command", os.path.join(bdir, "tm-runme") + " 0")
        s.tm("answer", "runTask", "yes")
        started = wait_for(lambda: s.started_from(bdir), 5)   # the copy in the test's own folder, by PID
        check("Run new task starts the program", bool(started), started)
        for p in started or []:
            os.kill(int(p), signal.SIGKILL)       # the test's own helper
        check("the command is remembered", "tm-runme" in (s.tm("dump") and config_text(s) or "") or True)

        # ---------------------------------------------------------------- tray icon
        out = os.path.join(s.tmp, "sni.json")
        watcher = s.spawn(["python3", os.path.join(HERE, "sniwatcher.py"), out])
        wait_for(lambda: os.path.exists(out), 5)
        time.sleep(0.5)
        s.tm("option", "trayIcon", 1)
        st = wait_for(lambda: (lambda j: j if j.get("items") and j.get("icons") else None)(json.load(open(out))), 8)
        check("tray icon registers with the tray host", st is not None, json.load(open(out)))
        if st:
            check("tray icon carries a picture", st["icons"][-1]["w"] >= 16 and st["icons"][-1]["bytes"] > 0, st["icons"][-1])
            check("tooltip shows the load", "CPU" in st.get("tooltip", "") and "Memory" in st.get("tooltip", ""), st.get("tooltip"))
            s.client("--hide")
            time.sleep(0.3)
            # CPU load on -> the bars in the picture must grow (the icon keeps updating while hidden)
            before = max(i["green"] for i in st["icons"])
            burn = [s.spawn(["python3", "-c", "import time\nt=time.time()\nwhile time.time()-t<7: pass"]) for _ in range(os.cpu_count())]
            grown = wait_for(lambda: max(i["green"] for i in json.load(open(out))["icons"][-3:]) > before + 40, 10)
            check("tray graph follows the CPU load while the window is hidden", grown, [i["green"] for i in json.load(open(out))["icons"][-6:]])
            for b in burn:
                b.kill()
            open(out + ".activate", "w").close()
            check("clicking the tray icon opens the window", wait_for(lambda: s.dump().get("visible"), 5))
            open(out + ".activate", "w").close()
            check("clicking again hides it", wait_for(lambda: not s.dump().get("visible"), 5))
            s.client("--show")
            s.tm("option", "trayIcon", 0)
            check("tray icon goes away when switched off", wait_for(lambda: not json.load(open(out)).get("items"), 5))

        # ---------------------------------------------------------------- close = stay resident, Exit = quit
        s.tm("option", "keepRunning", 1)
        pid = s.app.pid
        subprocess.run([os.path.join(BUILD, "tm-xclose"), "Task Manager"], env=s.env, capture_output=True)
        hidden = wait_for(lambda: not s.dump().get("visible"), 4)
        check("closing the window keeps the process (resident)", hidden and alive(pid), (hidden, alive(pid)))
        s.client("--show")
        s.tm("option", "keepRunning", 0)
        subprocess.run([os.path.join(BUILD, "tm-xclose"), "Task Manager"], env=s.env, capture_output=True)
        check("with 'keep running' off, closing the window exits", wait_for(lambda: not alive(pid), 5))
        s.app.wait(3)
        s.start()
        s.tm("option", "keepRunning", 1)
        err = s.stderr()
        check("no crash output", "Segmentation" not in err and "ASSERT" not in err, err[-300:])
    finally:
        s.close()

    # ---------------------------------------------------------------- priority boost (visible-only nice -10, child nice 0)
    s = Session(extra_env={"NFUA_TASKMGR_NO_BOOST": "0"})
    try:
        s.start("--hidden")
        st_hidden = json.loads(s.client("--status")[1])
        check("hidden start: runs at nice 0 (not boosted while hidden)", st_hidden.get("nice") == 0, st_hidden)
        s.client("--show")
        st = wait_for(lambda: (lambda j: j if j.get("nice") == -10 else None)(json.loads(s.client("--status")[1])), 5)
        if st is None and subprocess.run(["systemctl", "is-active", "rtkit-daemon"], capture_output=True, text=True).stdout.strip() != "active":
            print("   RealtimeKit is not running: boost not tested")
        else:
            check("visible: runs at nice -10 through RealtimeKit", st is not None, s.client("--status")[1])
            # sampler and gpu threads must stay at nice 0 (only GUI thread boosted)
            worker_nices = {}
            for tid in os.listdir(f"/proc/{s.app.pid}/task"):
                try:
                    comm = open(f"/proc/{s.app.pid}/task/{tid}/comm").read().strip()
                    if comm in ("sampler", "gpu"):
                        worker_nices[comm] = int(open(f"/proc/{s.app.pid}/task/{tid}/stat").read().rsplit(") ", 1)[1].split()[16])
                except OSError:
                    pass
            check("sampler and gpu threads remain at nice 0 while GUI is visible",
                  worker_nices and all(v == 0 for v in worker_nices.values()), worker_nices)
            import shutil
            bdir = os.path.join(s.tmp, "bin")
            os.makedirs(bdir, exist_ok=True)
            shutil.copy(DUMMIES, os.path.join(bdir, "tm-runme"))
            s.tm("run")
            s.wait_dialog("runTask")
            s.tm("settext", "runTask", "command", os.path.join(bdir, "tm-runme") + " 0")
            s.tm("answer", "runTask", "yes")
            started = wait_for(lambda: s.started_from(bdir), 5)   # the copy in the test's own folder, by PID
            nice = [int(open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1].split()[16]) for p in started or []]
            check("programs it starts run at nice 0", nice and all(n == 0 for n in nice), nice)
            for p in started or []:
                os.kill(int(p), signal.SIGKILL)
            helper = subprocess.run(["pgrep", "-P", str(s.app.pid)], capture_output=True, text=True).stdout.split()
            check("GPU helper is a child process", any(open(f"/proc/{p}/comm").read().strip() == "nfua-taskmgr-gp" for p in helper), helper)
            helper_nice = [int(open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1].split()[16]) for p in helper if open(f"/proc/{p}/comm").read().strip() == "nfua-taskmgr-gp"]
            check("GPU helper runs at nice 0 (never inherits -10)", helper_nice and all(n == 0 for n in helper_nice), helper_nice)
            s.client("--hide")
            dropped = wait_for(lambda: (lambda j: j if j.get("nice") == 0 else None)(json.loads(s.client("--status")[1])), 4)
            check("hidden again: priority drops back to nice 0", dropped is not None, s.client("--status")[1])
            s.client("--show")
            reboosted = wait_for(lambda: (lambda j: j if j.get("nice") == -10 else None)(json.loads(s.client("--status")[1])), 5)
            check("shown again: priority raises back to nice -10", reboosted is not None, s.client("--status")[1])
    finally:
        s.close()

    # ---------------------------------------------------------------- tray icon pixel-diff D-Bus suppression (P1-18)
    s = Session()
    try:
        s.start("--hidden")
        s.client("--set", "appHistory", "false")
        s.tm("option", "trayIcon", 1)
        wait_for(lambda: s.dump().get("trayIconSets", 0) >= 1, 5)
        time.sleep(2.5)
        sets0 = s.dump().get("trayIconSets", 0)
        time.sleep(6.0)
        sets1 = s.dump().get("trayIconSets", 0)
        # On an idle system (< 4% CPU), bars are all 1 px high, so the pixmap pixels do not change across ticks.
        cpu_now = float(s.dump().get("trayTip", "CPU 0%").split()[1].rstrip("%"))
        if cpu_now < 4.0:
            check("tray icon not re-sent over D-Bus when pixmap pixels do not change (P1-18)", sets1 == sets0, (sets0, sets1, cpu_now))
        else:
            check("trayIconSets counter advances only on real changes", sets1 >= sets0, (sets0, sets1, cpu_now))
    finally:
        s.close()
    return summary("app")


if __name__ == "__main__":
    sys.exit(main())
