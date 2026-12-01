#!/usr/bin/env python3
"""Launcher for NFUA Settings (single instance).

    nfua-settings                    open (or raise) the window
    nfua-settings --page <name>      open that page; also accepts ms-settings:<name>
    nfua-settings ms-settings:<name> same
                                     network-ethernet / -wifi / -airplanemode / -mobilehotspot / -vpn /
                                     -proxy (and their ms-settings names) start the Network Settings
                                     app (nfua-network --page …) directly instead of this window
    nfua-settings --list-pages       print every page name and its aliases
    nfua-settings --list-pages --json   the same for programs (read-only, no window): a JSON list of
                                     {"name", "title", "group", "aliases", "keywords", "exec", "kind"}
                                     for every page and the two classic windows; keywords include
                                     the titles and keywords of the page's controls (pagelist.py)
    nfua-settings --quit             close the running window
    nfua-settings --status           JSON: running, pid, visible, page (read-only; also when not running)
    nfua-settings --system           the classic Control Panel > System window (own single instance;
                                     a second call re-reads the values and raises it)
    nfua-settings --system --quit | --system --status
    nfua-settings --mouse [--tab buttons|pointers|options|wheel|hardware]
                                     the classic Mouse Properties window (own single instance; a
                                     second call shows the real values again and raises it)
    nfua-settings --mouse --quit | --mouse --status
    nfua-settings --control [home|all|tools|CATEGORY]
                                     the classic Control Panel (All Control Panel Items, Category view,
                                     System Tools); also --page control / control-panel / all-control-panel-items
    nfua-settings --control --item ID   start one Control Panel item's own program (no window): the
                                     `exec` of the cpl-ID entries of --list-pages --json
    nfua-settings --control --quit | --control --status
    nfua-settings --apply-hotkeys [--check]
                                     replay the user's keyboard-shortcut changes
                                     (~/.config/nfua/settings/hotkeys.json) onto the live Xfce channel; the
                                     record apply-hotkeys.sh calls it at its end. --check: JSON of every
                                     command in it (for nfua-shell --doctor), writes nothing
    nfua-settings --project          Win+P: the Project flyout (PC screen only / Duplicate / Extend /
                                     Second screen only); again while shown = the next choice
    nfua-settings --project --restart    quit the Display switcher (Win+P) and start it again as its unit
    nfua-settings --project --resident   the copy started at login: opens at once and shows the
                                     choices when a display is connected (projectflyout.py)
    nfua-settings --project --quit | --status
    nfua-settings --auto-timezone    the sign-in run of Date & time > "Set time zone automatically" (its
                                     autostart entry): only while that switch is on, asks GeoClue once and
                                     sets the time zone through timedate1 when it differs; prints one line
    nfua-settings --apply-display-mode [--dry-run]
                                     the sign-in run of Display > resolution and refresh rate (its
                                     autostart entry): restores the kept mode from
                                     ~/.config/nfua/settings/display-mode.json when the output is connected,
                                     advertises that mode, and is not already running it (--dry-run plans
                                     without changing anything); prints one line
    nfua-settings --mouse-restore    put back every mouse / cursor / wheel setting as it was before
                                     the first change made from here (the backup is in
                                     ~/.local/share/nfua/settings/backup/mouse-<date>/)

When a window is already running the request goes to it over its local socket and this
process ends without loading Qt.
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                    # finds nfua-common; standard library only, no Qt  # noqa: E402
from wire import KEYS, SOCK, answered          # noqa: E402
from nfua_common import automation, cli, instance, theme   # noqa: E402


def system(args):
    """The classic System window (classic.py): ask the running one, else become it."""
    rc = cli.run_hooks(args, wire.SYS_APP, KEYS, wire.SYS_SOCK, lambda: {},
                       stopped=lambda: {**theme.status_fields("apps", has_light=True), "visible": False, "page": None})
    if rc is not None:
        return rc
    if "--quit" in args:
        wire.ask(wire.SYS_SOCK, "QUIT", timeout=3)
        return 0
    reply = wire.ask(wire.SYS_SOCK, "SHOW", timeout=3)
    if reply == "":
        print("nfua-settings: the running System window does not answer", file=sys.stderr)
        return 1
    if reply is not None:
        return 0
    import classic
    return classic.main()


def control(args):
    """The classic Control Panel (controlpanel.py): ask the running one, else become it."""
    rc = cli.run_hooks(args, wire.CP_APP, KEYS, wire.CP_SOCK, lambda: {},
                       stopped=lambda: {**theme.status_fields("apps", has_light=True), "visible": False, "page": None})
    if rc is not None:
        return rc
    if "--quit" in args:
        wire.ask(wire.CP_SOCK, "QUIT", timeout=3)
        return 0
    if "--item" in args:
        i = args.index("--item")
        import cpitems
        it = cpitems.by_name(args[i + 1] if i + 1 < len(args) else "")
        if it is None:
            print("nfua-settings: no Control Panel item %r with a working program here" % (args[i + 1:i + 2] or [""])[0],
                  file=sys.stderr)
            return 2
        if it[4][0] == "view":
            return control([it[4][1]])
        import subprocess
        from nfua_common import scale
        try:
            subprocess.Popen(it[4], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=scale.child_env())
        except OSError as e:
            print("nfua-settings: %s could not be started: %s" % (it[1], e), file=sys.stderr)
            return 1
        return 0
    where = next((a for a in args if not a.startswith("--")), "")
    reply = wire.ask(wire.CP_SOCK, "SHOW\t%s" % where, timeout=3)
    if reply == "":
        print("nfua-settings: the running Control Panel does not answer", file=sys.stderr)
        return 1
    if reply is not None:
        return 0
    import controlpanel
    return controlpanel.main(where)


def mouse_window(args):
    """The classic Mouse Properties window (mouseprops.py): ask the running one, else become it."""
    rc = cli.run_hooks(args, wire.MOUSE_APP, KEYS, wire.MOUSE_SOCK, lambda: {},
                       stopped=lambda: {**theme.status_fields("apps", has_light=True), "visible": False, "page": None})
    if rc is not None:
        return rc
    if "--quit" in args:
        wire.ask(wire.MOUSE_SOCK, "QUIT", timeout=3)
        return 0
    tab = ""
    if "--tab" in args:
        i = args.index("--tab")
        if i + 1 >= len(args):
            print("nfua-settings: --tab needs a name (buttons, pointers, options, wheel, hardware)", file=sys.stderr)
            return 2
        tab = args[i + 1]
    reply = wire.ask(wire.MOUSE_SOCK, "SHOW\t%s" % tab, timeout=5)
    if reply == "":
        print("nfua-settings: the running Mouse Properties window does not answer", file=sys.stderr)
        return 1
    if reply is not None:
        return 0
    import mouseprops
    return mouseprops.main(tab)


def mouse_restore():
    import mouse
    try:
        for line in mouse.restore():
            print(line)
    except (mouse.MouseError, OSError) as e:
        print("nfua-settings: %s" % e, file=sys.stderr)
        return 1
    return 0


PROJECT_UNIT = "nfua-settings-display-switcher"          # fixed unit (notes/briefs/fixed-unit-names.md)
PROJECT_DESC = "Display switcher (Win+P)"
def _old_project_units():
    try:
        from nfua_common import apps
        return tuple(n + "-project" for n in apps.names("nfua-settings", kind="folder")[1:])
    except Exception:
        return ()


PROJECT_OLD_UNITS = _old_project_units()          # any legacy raw unit name (before the fixed unit), if still loaded


def _cgroup_unit():
    """The unit this process runs in (the last part of its cgroup path), "" when unknown.
    $NFUA_SETTINGS_CGROUP_FILE stands in for /proc/self/cgroup in tests."""
    try:
        with open(os.environ.get("NFUA_SETTINGS_CGROUP_FILE") or "/proc/self/cgroup") as f:
            return f.read().strip().rsplit("/", 1)[-1]
    except OSError:
        return ""


def _inside_project_unit(args):
    """True for the copy that runs inside the Display switcher's unit: started with --in-unit, or by any other
    path (nfua-shell --restart, a units table without --in-unit) whose cgroup is that unit. Such a copy must
    never start the unit again: systemd would stop the unit it runs in (2026-11-20 deploy)."""
    if "--in-unit" in args:
        return True
    unit = _cgroup_unit()
    return unit == PROJECT_UNIT + ".service" or unit.startswith(PROJECT_UNIT + "-")


def _project_resident(args, sock):
    """The resident Win+P copy runs as the fixed user unit PROJECT_UNIT, started through the library's restart
    helper with the desktop session's environment. `--project --resident` (the autostart entry) starts it when
    no copy answers; `--project --restart` quits the running copy and starts a clean one. The copy inside the
    unit gets `--in-unit`. Tests: $NFUA_COMMON_RESTART_TEST (the library records the unit calls; never systemd)."""
    from nfua_common import restart
    alive = lambda: wire.ask(sock, "PING", timeout=1) is not None
    argv = [sys.executable, os.path.realpath(__file__), "--project", "--resident", "--in-unit"]
    opts = dict(description=PROJECT_DESC, restart_on_failure=True,
                kill_children=True)                      # a stop takes the udevadm child along (no orphans)
    if "--restart" not in args and alive():
        return 0                                         # already there: login twice, or started by hand
    for old in PROJECT_OLD_UNITS:                        # the old raw unit name, if it is still loaded
        try:
            restart.stop_unit(old)
        except Exception:
            pass
    if "--restart" in args:
        _project_end(sock, alive)                        # the old copy really gone first, never two, never none
    ok, detail = restart.start_unit(argv, PROJECT_UNIT, **opts)
    ok = ok and restart.wait_until(alive, 10.0)
    if not ok:
        print("nfua-settings: the Display switcher did not start: %s" % detail, file=sys.stderr)
        return 1
    return 0


QUIT_WAIT_S = 10.0          # how long a quitting switcher may take before it is ended by its pid
TERM_WAIT_S = 3.0


def _switcher_pid(sock):
    """The running switcher's pid from its own --status (0 when it does not answer)."""
    import json
    try:
        line = wire.ask(sock, "STATUS", timeout=2)
        return int(json.loads(line or "{}").get("pid") or 0)
    except (ValueError, TypeError):
        return 0


def _is_switcher(pid):
    """Only ever a process of ours that is this switcher (its command line has run.py --project)."""
    try:
        st = os.stat("/proc/%d" % pid)
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            cmd = f.read().split(b"\0")
    except OSError:
        return False
    return st.st_uid == os.getuid() and b"--project" in cmd and any(c.endswith(b"run.py") for c in cmd)


def _project_end(sock, alive):
    """Quit the running switcher and wait until its PROCESS is gone (not only its socket); a copy that does not
    end in QUIT_WAIT_S gets SIGTERM, then SIGKILL, by its own pid only."""
    import signal
    import time
    pid = _switcher_pid(sock)
    gone = (lambda: not os.path.exists("/proc/%d" % pid)) if pid else (lambda: not alive())
    wire.ask(sock, "QUIT", timeout=3)
    end = time.monotonic() + QUIT_WAIT_S
    while not gone() and time.monotonic() < end:
        time.sleep(0.1)
    for sig, wait in ((signal.SIGTERM, TERM_WAIT_S), (signal.SIGKILL, 2.0)):
        if gone() or not pid or not _is_switcher(pid):
            break
        try:
            os.kill(pid, sig)
        except OSError:
            break
        end = time.monotonic() + wait
        while not gone() and time.monotonic() < end:
            time.sleep(0.1)


def project_switcher(args):
    """Win+P (projectflyout.py): ask the running copy (resident or not), else become it."""
    sock = instance.socket_path(wire.PROJECT_APP)
    rc = cli.run_hooks(args, wire.PROJECT_APP, KEYS, sock, lambda: {},
                       stopped=lambda: {"visible": False, "resident": False, "running": False})
    if rc is not None:
        return rc
    if "--quit" in args:
        wire.ask(sock, "QUIT", timeout=3)
        return 0
    inside = _inside_project_unit(args)
    if ("--resident" in args or "--restart" in args) and not inside:
        return _project_resident(args, sock)
    if inside:                                           # the unit's copy: become the resident, never show it
        if instance.ask(sock, "PING", timeout=1) is not None:
            return 0                                     # another copy already serves Win+P
        import projectflyout
        return projectflyout.main(resident=True)
    reply = wire.ask(sock, "SHOW", timeout=3)
    if reply == "":
        print("nfua-settings: the running Project switcher does not answer", file=sys.stderr)
        return 1
    if reply is not None:
        return 0
    import projectflyout
    return projectflyout.main(resident="--resident" in args)


def main():
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(__doc__.strip())
        return 0
    if not automation.in_environ():
        import store
        store.migrate()                 # once: legacy config/data copied to
                                        # ~/.config/nfua/settings and ~/.local/share/nfua/settings (never in an automation session)
    if "--system" in args:
        return system([a for a in args if a != "--system"])
    if "--control" in args:
        return control([a for a in args if a != "--control"])
    if "--project" in args:
        return project_switcher([a for a in args if a != "--project"])
    if "--mouse-restore" in args:
        return mouse_restore()
    if "--auto-timezone" in args:
        import timedate
        print(timedate.detect_and_set())
        return 0
    if "--apply-display-mode" in args:
        import display
        print(display.apply_saved_mode(plan_only="--dry-run" in args))
        return 0
    if "--apply-hotkeys" in args:
        import shortcuts
        try:
            rc, text = shortcuts.replay(check="--check" in args)
        except shortcuts.ShortcutError as e:
            rc, text = 1, str(e)
        print(text)
        return rc
    if "--mouse" in args:
        return mouse_window([a for a in args if a != "--mouse"])
    import store
    rc = cli.run_hooks(args, "nfua-settings", KEYS, SOCK, lambda: {k: store.own_get(k) for k in KEYS if store.own_get(k) is not None},
                       write=lambda k, v: store.own_set(k, v),
                       stopped=lambda: {**theme.status_fields("apps", has_light=True), "visible": False, "page": None})
    if rc is not None:
        return rc
    if "--list-pages" in args:
        import pages
        if "--json" in args:
            import json
            import pagelist
            print(json.dumps(pagelist.entries(pages.registry()), indent=1, ensure_ascii=False))
            return 0
        for c in pages.registry().categories:
            print(c.title)
            for p in c.pages:
                print("  %-22s %s%s" % (p.id, p.title, ("   (also: %s)" % ", ".join(p.aliases)) if p.aliases else ""))
        return 0
    if "--quit" in args:
        wire.ask(SOCK, "QUIT", timeout=3)
        return 0
    page = None
    if "--page" in args:
        i = args.index("--page")
        if i + 1 >= len(args):
            print("nfua-settings: --page needs a name (see --list-pages)", file=sys.stderr)
            return 2
        page = args[i + 1]
    else:
        plain = [a for a in args if not a.startswith("--")]
        if plain:
            page = plain[0]
    if page:                                   # a classic window's name from --list-pages --json
        import pagelist
        c = pagelist.classic(page[len("ms-settings:"):] if page.lower().startswith("ms-settings:") else page)
        if c:
            if c["flag"] == "--control-item":
                return control(["--item", c["item"]])
            return {"--system": system, "--mouse": mouse_window, "--control": control}[c["flag"]](list(c.get("args", [])))
    if page:                                   # Ethernet, Wi-Fi, VPN … live in the Network Settings app
        from pages.others import network_redirect
        argv = network_redirect(page)
        if argv:
            import store
            return 0 if store.spawn(argv) else 1
    reply = wire.ask(SOCK, "PAGE\t%s" % (page or ""), timeout=3)
    if reply == "":
        print("nfua-settings: the running window does not answer", file=sys.stderr)
        return 1
    if reply is not None:
        return answered(reply, page)
    import app
    return app.main(page)


if __name__ == "__main__":
    sys.exit(main())
