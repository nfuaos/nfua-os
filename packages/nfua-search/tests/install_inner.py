#!/usr/bin/env python3
"""install.py end to end in a throwaway HOME (inside nfua_hidden: private screen, private bus with
xfconfd, restart test mode): what it writes, the Win+S binding, the flyout's start as a unit,
--status, and an exact --undo.  systemd is never touched (NFUA_COMMON_RESTART_TEST).

    tests/install.sh            (runs this through nfua_hidden)
"""
import json
import os
import pwd
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from harness import Check
from nfua_common import instance, restart

check = Check()
HOME = os.environ["HOME"]
REAL = pwd.getpwuid(os.getuid()).pw_dir
assert os.environ.get("NFUA_COMMON_HIDDEN") == "1" and os.environ.get(restart.TEST), "run through nfua_hidden"
assert int((os.environ.get("DISPLAY") or ":0").lstrip(":").split(".")[0] or 0) >= 100, "test screens are :100 and up"
assert os.path.realpath(HOME) != os.path.realpath(REAL), "refusing to run with the real HOME"
assert os.environ.get("DISPLAY") not in (None, ":0", ":0.0")
PY = sys.executable
CONF, DATA, BIN = HOME + "/.config", HOME + "/.local/share", HOME + "/.local/bin"
CLIENT = BIN + "/nfua-search"
OLD_CLIENT = BIN + "/win10search"                       # the old command: never created (wave 2c)
FILES = [CLIENT, DATA + "/applications/nfua-search.desktop", DATA + "/applications/nfua-search-settings.desktop",
         CONF + "/autostart/nfua-search-flyout.desktop", CONF + "/systemd/user/nfua-search.service"] + \
        [DATA + "/icons/hicolor/%dx%d/apps/%s.png" % (n, n, name) for n in (16, 24, 32, 48, 64, 128, 256)
         for name in ("nfua-search",)]
OLD_ICONS = [DATA + "/icons/hicolor/%dx%d/apps/win10search.png" % (n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
OLD_LAUNCHERS = [DATA + "/applications/win10search.desktop", DATA + "/applications/win10search-settings.desktop",
                 CONF + "/autostart/win10search-flyout.desktop"]
STATE = CONF + "/nfua/search/install-state.json"
SOCK = os.environ["XDG_RUNTIME_DIR"] + "/nfua-search-flyout-%d.sock" % os.getuid()
HOTKEY = "/commands/custom/<Super>s"
ENV = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME)     # the installer may not write outside HOME


def inst(*args):
    return subprocess.run([PY, os.path.join(W, "install.py"), *args], capture_output=True, text=True,
                          timeout=120, env=ENV)


def xget(prop):
    r = subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", prop], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def keys(path):
    out = {}
    with open(path) as f:
        for line in f:
            if "=" in line and not line.startswith("["):
                k, v = line.rstrip("\n").split("=", 1)
                out[k] = v
    return out


def wait(fn, t=10):
    end = time.time() + t
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def main():
    check.section("install")
    subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", HOTKEY, "-n", "-t", "string",
                    "-s", "/usr/bin/true old-win-s"], capture_output=True)
    check(xget(HOTKEY) == "/usr/bin/true old-win-s", "the sandbox has a Win+S binding of its own before", xget(HOTKEY))
    r = inst()
    check(r.returncode == 0, "install.py exits 0", (r.stdout + r.stderr)[-600:])
    missing = [p for p in FILES if not os.path.exists(p)]
    check(not missing, "every file is written (command + its old-name link, 2 launchers, autostart, unit, 7 icons x 2 names)", missing)
    check(not os.path.lexists(OLD_CLIENT) and not [p for p in OLD_ICONS if os.path.lexists(p)],
          "no old command name, no old icon name is created", [p for p in [OLD_CLIENT] + OLD_ICONS if os.path.lexists(p)])
    check(not [p for p in OLD_LAUNCHERS if os.path.lexists(p)], "no launcher / autostart under the old name",
          [p for p in OLD_LAUNCHERS if os.path.lexists(p)])
    for n in (16, 24, 32, 48, 64, 128, 256):     # the user's set picture (icons/app), byte for byte
        got = DATA + "/icons/hicolor/%dx%d/apps/nfua-search.png" % (n, n)
        want = os.path.join(W, "icons", "app", "app-search_%d.png" % n)
        check(os.path.isfile(got) and open(got, "rb").read() == open(want, "rb").read(),
              "icon %d px = the set's app-search_%d.png" % (n, n))
    check(os.access(CLIENT, os.X_OK), "the command is executable")
    k = keys(DATA + "/applications/nfua-search.desktop")
    check(k.get("Name") == "Search" and k.get("Exec") == CLIENT + " --show" and k.get("Icon") == "nfua-search"
          and k.get("Keywords") == "find;search;files;locate;", "the Search launcher has the same keys as before", k)
    brandless = [f for f in (DATA + "/applications/nfua-search.desktop", DATA + "/applications/nfua-search-settings.desktop",
                             CONF + "/autostart/nfua-search-flyout.desktop", CONF + "/systemd/user/nfua-search.service")
                 if "Windows" in open(f).read() or "Win10" in open(f).read()]
    check(not brandless, "launchers, autostart and unit carry no brand word", brandless)
    k = keys(DATA + "/applications/nfua-search-settings.desktop")
    check(k.get("Name") == "Search settings" and k.get("StartupWMClass") == "nfua-search-settings"
          and k.get("Exec", "").endswith("/settings.py"), "the settings launcher too", k)
    k = keys(CONF + "/autostart/nfua-search-flyout.desktop")
    check(k.get("Exec", "").endswith("/run.py --daemon") and k.get("NoDisplay") == "true"
          and k.get("OnlyShowIn") == "XFCE;" and k.get("StartupNotify") == "false", "the autostart entry", k)
    unit = open(FILES[4]).read()
    check("ExecStart=%s %s/searchd.py" % ("/usr/bin/python3", os.path.realpath(W)) in unit and "KillMode=mixed" in unit,
          "the searchd unit file runs searchd.py as before")
    check("\nDescription=Search index service\n" in unit, "... named nfua-search.service, 'Search index service'",
          [l for l in unit.splitlines() if l.startswith("Description")])
    k = keys(CONF + "/autostart/nfua-search-flyout.desktop")
    check(k.get("Name") == "Search box (Win+S)", "the autostart entry's name is the unit's description", k.get("Name"))
    check(xget(HOTKEY) == CLIENT, "Win+S runs the command", xget(HOTKEY))
    st = json.load(open(STATE))
    check(st.get("hotkey_before") == "/usr/bin/true old-win-s" and st.get("installed") and
          sorted(st.get("files", {})) == sorted(FILES), "the state file: the old binding, the time, every file", st.keys())
    calls = restart.test_calls()
    starts = [c for c in calls if c.get("op") == "start"]
    check(starts and starts[-1]["unit"] == "nfua-search-flyout" and starts[-1]["argv"][-1] == "--daemon"
          and starts[-1]["description"] == "Search box (Win+S)" and not starts[-1]["kill_children"],
          "the flyout is started as the unit nfua-search-flyout, 'Search box (Win+S)' (KillMode=process)",
          starts[-1:] if starts else calls)
    stops = [c["unit"] for c in calls if c.get("op") == "stop"]
    check("win10search-flyout" in stops, "... after the old unit name win10search-flyout is stopped", stops)
    check(wait(lambda: (instance.ask(SOCK, "PING") or "").startswith("OK")), "... and answers on its socket")
    check("test mode" in r.stdout and "systemctl" in r.stdout, "systemd is not touched in a test",
          [l for l in r.stdout.splitlines() if "systemctl" in l][:3])

    check.section("status, second install")
    r = inst("--status")
    check(r.returncode == 0 and "files:          %d installed" % len(FILES) in r.stdout, "--status lists the files",
          r.stdout[-500:])
    r = inst()
    st = json.load(open(STATE))
    check(r.returncode == 0 and st.get("hotkey_before") == "/usr/bin/true old-win-s",
          "a second install keeps the original binding as 'before'")
    check(wait(lambda: (instance.ask(SOCK, "PING") or "").startswith("OK")), "... and the flyout runs again")

    check.section("undo")
    r = inst("--undo")
    check(r.returncode == 0, "install.py --undo exits 0", (r.stdout + r.stderr)[-600:])
    left = [p for p in FILES if os.path.lexists(p)]
    check(not left, "every file is gone again", left)
    check(xget(HOTKEY) == "/usr/bin/true old-win-s", "Win+S runs what it ran before", xget(HOTKEY))
    check(not os.path.exists(STATE), "the state file is gone")
    check(wait(lambda: instance.ask(SOCK, "PING") is None), "the flyout is stopped")

    check.section("upgrade: searchd's old unit file win10search.service")
    from nfua_common import installer as I
    old = CONF + "/systemd/user/win10search.service"
    pre = I.Installer("nfua-search", state_file=STATE, quiet=True, fence=HOME)
    pre.write(old, "[Unit]\nDescription=old searchd\n")            # what the earlier install.py left
    r = inst()
    check(r.returncode == 0 and not os.path.lexists(old) and os.path.exists(FILES[4]),
          "install: the old unit file is removed, nfua-search.service written", (r.stdout + r.stderr)[-400:])
    check("systemctl --user disable --now win10search.service" in r.stdout,
          "... after the old unit is stopped and disabled", [l for l in r.stdout.splitlines() if "win10search.service" in l])
    st = json.load(open(STATE))
    check(old not in st.get("files", {}) and FILES[4] in st.get("files", {}),
          "... and the state file lists only the new unit", sorted(st.get("files", {})))
    r = inst("--undo")
    check(r.returncode == 0 and not [p for p in FILES + [old] if os.path.lexists(p)],
          "--undo afterwards removes everything, the old name included")
    with open(old, "w") as f:                                       # a file this installer never wrote
        f.write("[Unit]\nDescription=someone else's\n")
    r = inst()
    check(open(old).read().startswith("[Unit]\nDescription=someone else's"),
          "an old-named unit file the installer did not write is stopped but left as it is", r.stdout[-300:])
    inst("--undo")
    os.unlink(old)

    check.section("run.py: a new flyout starts as the fixed unit")
    sys.path.insert(0, W)
    import run as runpy_mod
    from nfua_common import restart as RR
    seen = {}
    saved_env = dict(os.environ)
    saved = (RR.have_user_manager, RR.start_unit, RR.stop_unit)
    try:
        for k in [k for k in os.environ if k.startswith(("NFUA_SEARCH_", "CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
            del os.environ[k]
        RR.have_user_manager = lambda env=None: True
        RR.stop_unit = lambda unit, env=None, settle=3.0: seen.setdefault("stops", []).append(unit) or True
        RR.start_unit = lambda argv, unit, env=None, **kw: (seen.update(argv=argv, unit=unit, env=env, kw=kw), (True, "x"))[1]
        ok = runpy_mod.start_as_unit(["--show"])
        check(ok and seen.get("unit") == "nfua-search-flyout" and seen["argv"][-1] == "--show"
              and seen["argv"][-2].endswith("/run.py") and seen["kw"].get("description") == "Search box (Win+S)"
              and not seen["kw"].get("kill_children"),
              "outside the unit: run.py --show handed to nfua-search-flyout, 'Search box (Win+S)'", seen)
        check(seen.get("stops") == ["win10search-flyout"] and seen["env"].get("NFUA_SEARCH_IN_UNIT") == "1",
              "... the old unit name stopped first; the unit's copy is marked so it never loops", seen.get("stops"))
        seen.clear()
        for var in ("NFUA_SEARCH_IN_UNIT",):
            os.environ[var] = "1"
            check(not runpy_mod.start_as_unit(["--daemon"]) and not seen, "with %s set (tests, the unit): inline" % var)
            del os.environ[var]
        for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TOKEN"):
            os.environ[var] = "1"
            check(not runpy_mod.start_as_unit(["--daemon"]) and not seen, "from an agent session (%s): inline" % var)
            del os.environ[var]
        RR.have_user_manager = lambda env=None: False
        check(not runpy_mod.start_as_unit(["--daemon"]) and not seen, "no systemd user manager: inline")
    finally:
        RR.have_user_manager, RR.start_unit, RR.stop_unit = saved
        os.environ.clear()
        os.environ.update(saved_env)

    phase4()

    check.section("state file from before the move")
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump({"hotkey_before": "/usr/bin/true old-win-s", "installed": "2026-11-13 12:00:00"}, open(STATE, "w"))
    subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", HOTKEY, "-s", CLIENT], capture_output=True)
    r = inst()
    st = json.load(open(STATE))
    check(st.get("hotkey_before") == "/usr/bin/true old-win-s", "its own keys survive the first new install", st.keys())
    inst("--undo")
    check(xget(HOTKEY) == "/usr/bin/true old-win-s" and not [p for p in FILES if os.path.lexists(p)],
          "... and its undo still puts the old binding back")
    return check.done()


def phase4():
    """The rename's phase 4 over a live-like old install: old folders with an index, history and
    settings, launchers + state under the old names, Win+S and the taskbar button on the old command."""
    check.section("phase 4: the old folders and names move")
    from nfua_common import installer as I
    import stat as S
    oconf, odata, ocache = CONF + "/win10search", DATA + "/win10search", HOME + "/.cache/win10search"
    nconf, ndata, ncache = CONF + "/nfua/search", DATA + "/nfua/search", HOME + "/.cache/nfua/search"
    for d in (nconf, ndata, ncache):              # what the earlier sections left: as on a live system, the
        _rmtree_in_home(d)                       # new folders are not there before the move
    for d in (oconf, odata, ocache):
        os.makedirs(d, exist_ok=True)
    json.dump({"locations": ["~/Documents"], "flyout": {"web": False}}, open(oconf + "/config.json", "w"))
    open(odata + "/usage.db", "wb").write(b"history" * 100)
    open(ocache + "/index.db", "wb").write(b"index" * 1000)
    ino = os.stat(ocache + "/index.db").st_ino
    ostate = oconf + "/install-state.json"
    pre = I.Installer("win10search", state_file=ostate, quiet=True, fence=HOME)
    for p in OLD_LAUNCHERS:                                          # what the earlier install.py left
        pre.write(p, "[Desktop Entry]\nName=old\n")
    pre.write(OLD_CLIENT, "#!/bin/sh\nexit 0\n", 0o755)
    pre.state["hotkey_before"] = "/usr/bin/true old-win-s"
    pre._save()
    subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", HOTKEY, "-n", "-t", "string",
                    "-s", OLD_CLIENT], capture_output=True)
    tbc = CONF + "/win10taskbar/config.json"
    os.makedirs(os.path.dirname(tbc), exist_ok=True)
    json.dump({"items": ["start", "search", "tasks"], "custom": {"search": {"type": "launcher", "command": OLD_CLIENT}}},
              open(tbc, "w"))
    r = inst()
    check(r.returncode == 0, "install over the old install exits 0", (r.stdout + r.stderr)[-800:])
    check("systemctl --user stop nfua-search.service" in r.stdout, "searchd is stopped before the move",
          [l for l in r.stdout.splitlines() if "stop" in l][:4])
    for old, new in ((oconf, nconf), (odata, ndata), (ocache, ncache)):
        check(not os.path.lexists(old) and os.path.isdir(new) and not os.path.islink(new),
              "%s moved to %s, no link left at the old name" % (old[len(HOME):], new[len(HOME):]))
    check(json.load(open(nconf + "/config.json")).get("locations") == ["~/Documents"], "the settings are there")
    check(open(ndata + "/usage.db", "rb").read() == b"history" * 100, "the history is there")
    check(os.stat(ncache + "/index.db").st_ino == ino, "the index is the same file (renamed, not copied: no re-index)")
    baks = [n for n in os.listdir(CONF) if n.startswith("win10search.migrated-")]
    dbaks = [n for n in os.listdir(DATA) if n.startswith("win10search.migrated-")]
    check(len(baks) == 1 and len(dbaks) == 1 and os.path.exists(CONF + "/" + baks[0] + "/config.json"),
          "the old settings and history are kept as <old>.migrated-<time>", (baks, dbaks))
    check(not [n for n in os.listdir(HOME + "/.cache") if n.startswith("win10search.migrated")],
          "no second copy of the index")
    check(not [p for p in OLD_LAUNCHERS if os.path.lexists(p)], "the old-name launchers / autostart are gone")
    check(open(OLD_CLIENT).read() == "#!/bin/sh\nexit 0\n", "the old command an earlier install left is left alone")
    check(xget(HOTKEY) == CLIENT, "Win+S runs nfua-search", xget(HOTKEY))
    tb = json.load(open(tbc))["custom"]["search"]
    check(tb.get("command") == CLIENT, "the taskbar button runs nfua-search", tb)
    st = json.load(open(STATE))
    check(st.get("hotkey_before") == "/usr/bin/true old-win-s" and set(st.get("moved", {})) == {"config", "data", "cache"},
          "the state (new folder) keeps 'before' and records the move", {k: st.get(k) for k in ("hotkey_before", "moved")})
    check(not [p for p in OLD_LAUNCHERS if p in st.get("files", {})], "... and no old-name launcher")
    r = inst("--status")
    check(("cache folder:   %s" % ncache) in r.stdout and "missing" not in r.stdout, "--status shows the moved folders",
          r.stdout[-600:])
    os.unlink(OLD_CLIENT)                          # the coordinator's clean-up moves the old command out
    r = inst("--status")
    check("missing" not in r.stdout, "--status does not call a removed old name missing", r.stdout[-400:])
    r = inst()
    st2 = json.load(open(STATE))
    check(r.returncode == 0 and not os.path.lexists(OLD_CLIENT) and OLD_CLIENT not in st2.get("files", {}),
          "install neither brings it back nor keeps it in the state file", (r.stdout + r.stderr)[-300:])
    r = inst()
    check(r.returncode == 0 and "folder:" not in r.stdout.split("command:")[0], "a second install moves nothing again",
          r.stdout[:400])

    check.section("phase 4: undo puts the old names back")
    json.dump({"locations": ["~/Music"]}, open(nconf + "/config.json", "w"))   # a change made after the move
    r = inst("--undo")
    check(r.returncode == 0, "--undo exits 0", (r.stdout + r.stderr)[-600:])
    for old, new in ((oconf, nconf), (odata, ndata), (ocache, ncache)):
        check(os.path.isdir(old) and not os.path.islink(old) and not os.path.lexists(new),
              "%s is a folder again, %s gone" % (old[len(HOME):], new[len(HOME):]))
    check(json.load(open(oconf + "/config.json")).get("locations") == ["~/Music"], "with the changes made since")
    check(os.stat(ocache + "/index.db").st_ino == ino, "the index is the same file still")
    check(os.path.isdir(CONF + "/" + baks[0]), "the .migrated copy is kept")
    check(not os.path.lexists(OLD_CLIENT) and not os.path.lexists(CLIENT), "both command names are gone")
    check(xget(HOTKEY) == "/usr/bin/true old-win-s", "Win+S runs what it ran before", xget(HOTKEY))
    for d in (oconf, odata, ocache, CONF + "/" + baks[0], DATA + "/" + dbaks[0]):
        _rmtree_in_home(d)
    os.unlink(tbc)


def _rmtree_in_home(path):
    import shutil
    real = os.path.realpath(path)
    assert real.startswith(os.path.realpath(HOME) + os.sep), real
    if os.path.islink(path):
        os.unlink(path)
    elif os.path.isdir(real):
        shutil.rmtree(real)


if __name__ == "__main__":
    sys.exit(main())
