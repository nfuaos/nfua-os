#!/usr/bin/env python3
"""Options from outside: --keys, --status, --get, --set (running and not running), --restart; the
text font by the shell's UI font role (Options > Font "Shell font", font = "")."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403

KEYS = ["whiteMode", "alwaysOnTop", "minimizeOnUse", "hideWhenMinimized", "trayIcon", "keepRunning", "appHistory",
        "confirmEndTask", "font", "textSize", "netUnit", "updateSpeed", "graphSpan", "defaultTab", "searchUrl"]
BOOLS = KEYS[:8]


def run(s, *args):
    p = subprocess.run([BIN] + list(args), env=s.app_env, capture_output=True, text=True, timeout=15)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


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
            if f"NFUA_TASKMGR_INSTANCE={s.instance}".encode() in open(f"/proc/{p}/environ", "rb").read():
                res.append(int(p))
        except OSError:
            pass
    return res


def checked(s, name):
    r = s.tm("checked", name) or {}
    return r.get("checked") if r.get("ok") else None


def keys_part():
    """--keys [--json] with no display, no running copy, a throwaway HOME: the table of every key in
    the shell's common form; nothing started, nothing written; the defaults are what --get answers."""
    tmp = tempfile.mkdtemp(prefix="nfua-tm-keys.")
    try:
        home, rt = os.path.join(tmp, "home"), os.path.join(tmp, "run")
        for d in (home, rt):
            os.makedirs(d, mode=0o700)
        inst = f"keys{os.getpid()}"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "XDG_", "DBUS_")) and "TASKMGR_" not in k
               and k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS")}   # (the app's variables, any name)
        env.update(HOME=home, XDG_RUNTIME_DIR=rt, QT_QPA_PLATFORM="xcb", NFUA_TASKMGR_INSTANCE=inst, NFUA_TASKMGR_TEST="1")

        def go(*args):
            p = subprocess.run([BIN] + list(args), env=env, capture_output=True, text=True, timeout=15)
            return p.returncode, p.stdout.strip(), p.stderr.strip()
        rc, out, err = go("--keys")
        lines = out.splitlines()
        check("--keys: exit 0 with no display and no running copy", rc == 0, (rc, err))
        check("--keys: the README table form", lines[:2] == ["| key | values | default | what it does |", "|---|---|---|---|"], lines[:2])
        rows = [l.split("|")[1].strip().strip("`") for l in lines[2:]]
        check("--keys: one row per option, themeMode first", rows == ["themeMode"] + KEYS, rows)
        rc, out, err = go("--keys", "--json")
        try:
            d = json.loads(out)
        except ValueError:
            d = {}
        check("--keys --json: every option, in the table's order", rc == 0 and list(d) == ["themeMode"] + KEYS, (rc, list(d), err))
        check("--keys --json: kind, default, help and takes for each",
              d and all({"kind", "default", "help", "takes"} <= set(v) and v["help"] for v in d.values()), d)
        check("--keys --json: the on / off options are bool", d and all(d[k]["kind"] == "bool" and d[k]["takes"] == "on/off" for k in BOOLS), d)
        check("--keys --json: font is text, empty by default (the shell's UI font)",
              d.get("font", {}).get("kind") == "text" and d["font"]["default"] == "" and d["font"].get("empty") is True, d.get("font"))
        check("--keys --json: limits (textSize choices, netUnit / updateSpeed ranges, graphSpan choices)",
              d.get("textSize", {}).get("choices") == [9, 10.5, 12] and (d["netUnit"]["min"], d["netUnit"]["max"]) == (0, 5)
              and (d["updateSpeed"]["min"], d["updateSpeed"]["max"]) == (0, 3) and d["graphSpan"]["choices"] == [30, 60, 120, 300, 900]
              and d["themeMode"]["choices"] == ["follow", "dark", "light"], d)
        for bad in (["--keys", "--yaml"], ["--keys", "--json", "x"]):
            rc, out, err = go(*bad)
            check("--keys usage error exits 2: " + " ".join(bad), rc == 2 and "usage" in err and not out, (rc, out, err))
        made = [os.path.relpath(os.path.join(a, n), tmp) for a, ds, fs in os.walk(tmp) for n in ds + fs]
        check("--keys: nothing written (no folder, socket or lock)", sorted(made) == ["home", "run"], made)
        alive_now = [p for p in subprocess.run(["pgrep", "-x", "nfua-taskmgr"], capture_output=True, text=True).stdout.split()
                     if f"NFUA_TASKMGR_INSTANCE={inst}".encode() in open(f"/proc/{p}/environ", "rb").read()]
        check("--keys: no copy started", not alive_now, alive_now)
        rc, out, err = go("--help")
        vendor = [w for w in ("win" + "dows", "micro" + "soft") if w in out.lower()]
        check("--help names no other vendor's system as this one", rc == 0 and "--keys" in out and not vendor, vendor)
        for k, v in d.items():                          # what the table says is what a fresh --get answers
            want = {True: "true", False: "false"}.get(v["default"], v["default"]) if isinstance(v["default"], bool) else v["default"]
            rc, out, err = go("--get", k)
            check(f"--keys default of {k} = fresh --get", rc == 0 and out == (want if isinstance(want, str) else ("%g" % want)), (k, out, want))
        check("trayIcon defaults to true on missing config", d.get("trayIcon", {}).get("default") is True and go("--get", "trayIcon")[1] == "true", d.get("trayIcon"))
    finally:
        if tmp.startswith(os.path.join(tempfile.gettempdir(), "nfua-tm-keys.")):
            shutil.rmtree(tmp, ignore_errors=True)


def fonts_part():
    """font = "" (the default): the shell's UI font role, through tools/bridge.py and nfua_common.fonts.
    A roles file of the test chooses an installed free family; --set font FAMILY pins one; --set font ""
    goes back; the Options > Font menu lists "Shell font (FAMILY)" first and names no other family."""
    roles = tempfile.mkdtemp(prefix="nfua-tm-roles.")
    free = next((f for f in ("DejaVu Sans", "Liberation Sans", "Noto Sans")
                 if subprocess.run(["fc-list", ":family=" + f, "family"], capture_output=True, text=True).stdout.strip()), None)
    check("an installed free family to choose", free)
    if not free:
        return
    rf = os.path.join(roles, "font-roles.json")
    with open(rf, "w") as f:
        json.dump({"ui": free}, f)
    s = Session(extra_env={"NFUA_SHELL_FONT_ROLES_FILE": rf})
    try:
        s.start()
        # the window opens with a font known at once (the library's last answer, else Qt's general
        # font); the library is asked in the background and its answer switches the font
        d = wait_for(lambda: (lambda x: x if x.get("font") == free else None)(s.dump()), 8) or s.dump()
        check("no saved family: the shell's UI font role (asked in the background)", d.get("font") == free and d.get("fontChoice") == "" and d.get("shellFont") == free, d.get("font"))
        cache = os.path.join(s.env["XDG_CACHE_HOME"], "nfua", "taskmgr", "shell-font")
        check("the library's answer is kept for the next start", wait_for(lambda: os.path.isfile(cache) and open(cache).read().strip() == free, 5),
              open(cache).read() if os.path.isfile(cache) else None)
        st = json.loads(run(s, "--status")[1])
        check("--status: font empty, fontInUse the role's family", st.get("font") == "" and st.get("fontInUse") == free, (st.get("font"), st.get("fontInUse")))
        rc, out, err = run(s, "--set", "font", "liberation mono")
        check("--set font FAMILY pins it", rc == 0 and out == "Liberation Mono" and s.dump()["font"] == "Liberation Mono", (rc, out, err))
        rc, out, err = run(s, "--set", "font", "")
        check("--set font \"\": back to the shell's UI font", rc == 0 and out == "" and s.dump()["font"] == free and s.dump()["fontChoice"] == "", (rc, out, err))
        run(s, "--set", "textSize", "12")
        check("a text size change keeps following the role", s.dump()["fontChoice"] == "" and s.dump()["fontSize"] == 12, s.dump().get("fontChoice"))
        run(s, "--set", "textSize", "9")
        run(s, "--quit")
        s.app.wait(6)
        s.start()
        check("next start: the kept answer at once (no wait for the library)", s.dump().get("font") == free, s.dump().get("font"))
        run(s, "--quit")
        s.app.wait(6)
        rc, out, err = run(s, "--set", "font", "")
        check("not running: --set font \"\" accepted", rc == 0 and out == "", (rc, out, err))
    finally:
        s.close()
        shutil.rmtree(roles, ignore_errors=True)
    words = "se" + "goe"                    # spelled apart so this file does not match itself
    hits = []
    for top, dirs, names in os.walk(ROOT):
        dirs[:] = [x for x in dirs if x not in (".git", "__pycache__") and not x.startswith("build")]
        for n in names:
            try:
                with open(os.path.join(top, n), "rb") as f:
                    if words.encode() in f.read().lower():
                        hits.append(os.path.relpath(os.path.join(top, n), ROOT))
            except OSError:
                pass
    check("no source, test or doc names a proprietary UI font", not hits, hits)


def main():
    keys_part()
    fonts_part()
    s = Session()
    try:
        s.start()
        # ---------------------------------------------------------------- running
        t = time.monotonic()
        rc, out, err = run(s, "--status")
        took = time.monotonic() - t
        st = json.loads(out)
        check("--status: running, pid, every option", rc == 0 and st.get("running") is True and st["pid"] == s.app.pid and all(k in st for k in KEYS), out)
        check("fresh start: trayIcon defaults to true (tray active, menu checked)",
              st.get("trayIcon") is True and st.get("tray") is True and s.dump().get("tray") is True and checked(s, "trayIcon") is True,
              (st.get("trayIcon"), st.get("tray"), checked(s, "trayIcon")))
        check("--status answers in under a second", took < 1, took)
        before = config_text(s)
        visible = s.dump()["visible"]
        run(s, "--status")
        check("--status is read only", config_text(s) == before and s.dump()["visible"] == visible)
        rc, out, err = run(s, "--keys")
        check("running: --keys prints the table and leaves the window alone",
              rc == 0 and out.startswith("| key |") and s.dump()["visible"] == visible and config_text(s) == before, (rc, err, s.dump()["visible"]))
        for k in BOOLS:
            old = st[k]
            rc, out, err = run(s, "--set", k, "false" if old else "true")
            check(f"--set {k}: applied", rc == 0 and out == ("false" if old else "true"), (rc, out, err))
            check(f"--set {k}: menu check mark follows", checked(s, k) == (not old), checked(s, k))
            check(f"--get {k}", run(s, "--get", k)[1] == ("false" if old else "true"))
            rc, out, err = run(s, f"--set", f"{k}={'on' if old else 'off'}")
            check(f"--set {k}=...: back", rc == 0 and json.loads(run(s, "--status")[1])[k] == old and checked(s, k) == old, (rc, out, err))
        run(s, "--set", "whiteMode", "true")
        check("whiteMode: the window is restyled", s.dump().get("whiteMode", json.loads(run(s, "--status")[1])["whiteMode"]) is True)
        check("saved at once", "whiteMode=true" in config_text(s), config_text(s)[:200])
        run(s, "--set", "whiteMode", "false")
        rc, out, err = run(s, "--set", "updateSpeed", "2")
        check("--set updateSpeed", rc == 0 and s.dump()["speed"] == 2 and "updateSpeed=2" in config_text(s), (rc, out, err))
        run(s, "--set", "updateSpeed", "1")
        rc, out, err = run(s, "--set", "graphSpan", "300")
        s.tab("performance")
        check("--set graphSpan", rc == 0 and s.dump()["data"]["span"] == 300, (rc, out, err))
        run(s, "--set", "graphSpan", "60")
        rc, out, err = run(s, "--set", "netUnit", "3")
        check("--set netUnit", rc == 0 and run(s, "--get", "netUnit")[1] == "3" and "netUnit=3" in config_text(s), (rc, out, err))
        rc, out, err = run(s, "--set", "textSize", "12")
        check("--set textSize", rc == 0 and run(s, "--get", "textSize")[1] == "12", (rc, out, err))
        run(s, "--set", "textSize", "9")
        rc, out, err = run(s, "--set", "font", "dejavu sans")
        check("--set font: installed family, any case", rc == 0 and out == "DejaVu Sans", (rc, out, err))
        rc, out, err = run(s, "--set", "defaultTab", "details")
        check("--set defaultTab", rc == 0 and checked(s, "defaultTab:details") is True and "defaultTab=details" in config_text(s), (rc, out, err))
        rc, out, err = run(s, "--set", "defaultTab", "last")
        check("--set defaultTab last", rc == 0 and out == "" and checked(s, "defaultTab:") is True, (rc, out, err))
        bad = [("whiteMode", "maybe"), ("updateSpeed", "7"), ("graphSpan", "61"), ("netUnit", "-1"), ("textSize", "11"),
               ("font", "No Such Font 123"), ("font", "/etc/passwd"), ("defaultTab", "nowhere"), ("nosuchkey", "1"), ("window/geometry", "x")]
        before = config_text(s)
        for k, v in bad:
            rc, out, err = run(s, "--set", k, v)
            check(f"running: --set {k} {v} is refused with a reason", rc != 0 and out == "" and len(err.splitlines()) == 1 and err, (rc, out, err))
        rc, out, err = run(s, "--get", "nosuchkey")
        check("running: --get of an unknown key is refused", rc != 0 and err, (rc, out, err))
        check("refused values change nothing", config_text(s) == before)
        check("--set / --get without arguments", run(s, "--set")[0] != 0 and run(s, "--get")[0] != 0 and run(s, "--set", "whiteMode")[0] != 0)
        check("the window was never opened or closed by them", s.dump()["visible"] == visible)

        # the app does not write old values back over an outside change on its way out
        run(s, "--set", "confirmEndTask", "false")
        run(s, "--quit")
        s.app.wait(6)
        check("still set after the app has exited", "confirmEndTask=false" in config_text(s), config_text(s)[:300])

        # ---------------------------------------------------------------- not running
        t = time.monotonic()
        rc, out, err = run(s, "--status")
        took = time.monotonic() - t
        st = json.loads(out)
        check("not running: --status says so, with the saved options", rc == 1 and st.get("running") is False and "pid" not in st and st["confirmEndTask"] is False and st["font"] == "DejaVu Sans" and all(k in st for k in KEYS), out)
        check("not running: --status in under a second, starts nothing", took < 1 and not app_pids(s), (took, app_pids(s)))
        rc, out, err = run(s, "--get", "updateSpeed")
        check("not running: --get", rc == 0 and out == "1", (rc, out, err))
        rc, out, err = run(s, "--set", "updateSpeed", "2")
        check("not running: --set writes the file", rc == 0 and out == "2" and "updateSpeed=2" in config_text(s), (rc, out, err))
        rc, out, err = run(s, "--set", "font", "liberation sans")
        fam = out
        check("not running: --set font checks the family", rc == 0 and run(s, "--set", "font", "No Such Font 123")[0] != 0, (rc, out, err))
        before = config_text(s)
        for k, v in bad:
            rc, out, err = run(s, "--set", k, v)
            check(f"not running: --set {k} {v} is refused", rc != 0 and out == "" and err, (rc, out, err))
        check("not running: refused values change nothing, nothing started", config_text(s) == before and not app_pids(s))
        leftovers = [f for f in os.listdir(os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr")) if f != "config.ini" and "config" in f]
        check("no temp file left next to the settings", not leftovers, leftovers)
        s.start()
        check("the next start uses them", s.dump()["speed"] == 2 and json.loads(run(s, "--status")[1])["font"] == fam, s.dump()["speed"])

        st = json.loads(run(s, "--status")[1])
        check("values loaded from the file keep their types in --status",
              all(isinstance(st[k], bool) for k in BOOLS) and all(isinstance(st[k], (int, float)) and not isinstance(st[k], bool) for k in ("textSize", "netUnit", "updateSpeed", "graphSpan")), st)
        # ---------------------------------------------------------------- restart (tests: no systemd unit)
        run(s, "--set", "updateSpeed", "1")
        old = s.app.pid
        p = subprocess.Popen([BIN, "--restart", "--hidden"],
                             env=dict(s.app_env, CLAUDE_TEST_MARK="1", ANTIGRAVITY_AGENT="1", AGY_SESSION="1"),
                             stdout=subprocess.DEVNULL, stderr=s.err, start_new_session=True)
        ok = wait_for(lambda: not alive(old) and s.tm("dump", quiet=True) is not None, 8)
        s.app.wait(3)
        s.app = p
        check("--restart --hidden: a new copy, window not opened", ok and app_pids(s) == [p.pid] and not s.dump()["visible"], app_pids(s))
        st_hidden = json.loads(run(s, "--status")[1])
        check("--restart --hidden with default trayIcon=true starts with tickMs == 2000",
              s.dump().get("tray") is True and s.dump().get("tickMs") == 2000 and st_hidden.get("tickMs") == 2000,
              (s.dump().get("tray"), s.dump().get("tickMs"), st_hidden.get("tickMs")))
        env = open(f"/proc/{p.pid}/environ", "rb").read().split(b"\0")
        leaked = [e for e in env if e.startswith((b"CLAUDE", b"ANTIGRAVITY_", b"AGY_"))]
        check("the new copy has no agent variables (CLAUDE* / ANTIGRAVITY_* / AGY_*)", not leaked, leaked)

        # explicit trayIcon=false in user config is preserved across restarts
        run(s, "--set", "trayIcon", "false")
        run(s, "--quit")
        s.app.wait(6)
        check("not running: explicit trayIcon=false preserved in config and --status",
              "trayIcon=false" in config_text(s) and run(s, "--get", "trayIcon")[1] == "false" and json.loads(run(s, "--status")[1])["trayIcon"] is False,
              config_text(s)[:300])
        s.start()
        st = json.loads(run(s, "--status")[1])
        check("restart with explicit trayIcon=false keeps tray off",
              st["trayIcon"] is False and st["tray"] is False and s.dump()["tray"] is False and checked(s, "trayIcon") is False and "trayIcon=false" in config_text(s),
              (st["trayIcon"], st["tray"], checked(s, "trayIcon")))
    finally:
        s.close()

    # fresh --hidden start (autostart / --resident path) with default trayIcon=true also sets tickMs == 2000
    s = Session()
    try:
        s.start("--hidden")
        d = s.dump()
        st = json.loads(run(s, "--status")[1])
        check("fresh --hidden start: tray active and tickMs == 2000",
              not d.get("visible") and d.get("tray") is True and d.get("tickMs") == 2000 and st.get("tickMs") == 2000,
              (d.get("visible"), d.get("tray"), d.get("tickMs"), st.get("tickMs")))
    finally:
        s.close()
    return summary("hooks")


if __name__ == "__main__":
    sys.exit(main())
