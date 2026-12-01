#!/usr/bin/env python3
"""Back-end tests in a sandbox session (fake HOME, fake systemctl, dummy daemons).
Nothing touches the real session; the only real-system check is a read-only inventory."""
import filecmp
import json
import os
import random
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from sandbox import Sandbox, REAL_HOME  # noqa: E402

import engine  # noqa: E402
import inifile  # noqa: E402

RESULTS = []


def check(cond, what):
    RESULTS.append((bool(cond), what))
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    return cond


def new_engine():
    return engine.Engine()


def running(sb, fragment):
    """sb.running(FRAGMENT) under any name its app folder has (rename waves): "nfua-explorer/run.py"
    also finds a process of the old folder name."""
    import catalog
    head, _, rest = fragment.partition("/")
    return [p for v in catalog.name_variants(head) for p in sb.running(v + ("/" + rest if rest else ""))]


def app_named(fragment, arg):
    """ARG names the app folder FRAGMENT under any of its names."""
    import catalog
    return any("/%s/" % v in arg for v in catalog.name_variants(fragment))


def asfile(sb, name):
    """The sandbox's autostart file NAME, under the name it has now (rename waves: new name if present)."""
    import catalog
    d = os.path.join(sb.config, "autostart")
    for v in catalog.name_variants(name):
        if os.path.lexists(os.path.join(d, v)):
            return os.path.join(d, v)
    return os.path.join(d, name)


def snapshot(sb):
    """{relative path: bytes} of every config file the engine may touch."""
    out = {}
    for root, _dirs, files in os.walk(sb.config):
        if os.path.relpath(root, sb.config).split(os.sep)[:2] == ["nfua", "startup"]:
            continue                # our own config
        for f in files:
            p = os.path.join(root, f)
            out[os.path.relpath(p, sb.config)] = open(p, "rb").read()
    return out


# ============================================================================== tests
def t_real_inventory():
    """Read-only: the real inventory matches what runs on this PC."""
    import shutil
    import tempfile
    env_backup = dict(os.environ)
    # a throwaway HOME (other suites may run at the same time; nothing here may write the real one):
    # copies of the real autostart folder and user catalog, the real ~/.local/bin linked in so the
    # programs' real paths still match the running processes; the engine is read-only and may only
    # run `systemctl show`
    home = tempfile.mkdtemp(prefix="nfua-startup-realinv-", dir=os.path.join(REAL_HOME, ".cache"))
    try:
        cfg = os.path.join(home, ".config")
        shutil.copytree(os.path.join(REAL_HOME, ".config", "autostart"), os.path.join(cfg, "autostart"),
                        symlinks=True)
        own = os.path.join(cfg, "nfua", "startup")
        os.makedirs(own)
        for real_cat in (os.path.join(REAL_HOME, ".config", "nfua", "startup", "catalog.json"),
                         os.path.join(REAL_HOME, ".config", engine.OLD_NAME, "catalog.json")):    # before the move
            if os.path.exists(real_cat):
                shutil.copy(real_cat, os.path.join(own, "catalog.json"))
                break
        os.makedirs(os.path.join(home, ".local"))
        os.symlink(os.path.join(REAL_HOME, ".local", "bin"), os.path.join(home, ".local", "bin"))
        for k in list(os.environ):
            if k.startswith("NFUA_STARTUP"):
                del os.environ[k]
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=cfg, XDG_DATA_HOME=os.path.join(home, ".local", "share"),
                   XDG_CACHE_HOME=os.path.join(home, ".cache"))
        e = engine.Engine(env=env, readonly=True)
        st = e.status()
        ids = {it["id"] for it in e.items}
        check({"clipboard", "eventwatcher", "snipdaemon", "startmenu", "explorer", "photoviewer", "actioncenter",
               "snipwatch"} <= ids, "real: every shell item is in the inventory")
        absent = {d["id"] for d in e.catalog.items if d.get("optional") and d["id"] in e.catalog.user_ids
                  and d["id"] not in ids}        # an optional item whose file is gone has no row by design
        check(not e.catalog.errors and set(e.catalog.user_ids) <= ids | {it["id"] for it in e.gone} | absent,
              f"real: the user catalog loads without errors ({len(e.catalog.user_ids)} items) {e.catalog.errors}")
        has_xfce = os.path.exists("/usr/bin/xfce4-session")
        check(all(st[i]["installed"] for i in ids if not i.startswith("other:")
                  and (has_xfce or not e.item(i)["group"].startswith("Xfce"))), "real: every catalog item is installed")
        missing = []
        for it in e.items:
            if it["kind"] == "xdg" and st[it["id"]]["on_disk"] and not it.get("oneshot") and \
                    st[it["id"]]["active"] == "active" and not st[it["id"]]["pids"]:
                missing.append(it["id"])
        check(not missing, f"real: every running autostart unit has its process found {missing}")
        check(all(c["argv"][0] == "systemctl" and c["argv"][2] == "show" for c in e.run.log),
              "real: reading the inventory ran only `systemctl show`")
        check(not os.listdir(own) or os.listdir(own) == ["catalog.json"], "real: the read-only engine wrote nothing")
    finally:
        os.environ.clear()
        os.environ.update(env_backup)
        shutil.rmtree(home, ignore_errors=True)


def t_inventory(sb):
    e = new_engine()
    st = e.status()
    for iid in ("startmenu", "explorer", "clipboard", "snipdaemon", "ctrlshift", "imwheel", "eventwatcher"):
        check(st[iid]["on_disk"] and st[iid]["pids"], f"sandbox: {iid} on and running after login")
    check(not st["gadget"]["on_disk"], "sandbox: gadget off (no autostart file)")
    check(not st["sys-xiccd"]["on_disk"], "sandbox: xiccd kept off")
    check(os.environ.get("NFUA_STARTUP_SYSROOT") == sb.sysroot and
          all(it["id"] in st for it in e.items) and not e.gone,
          "sandbox: own system root, every kept-off row present whatever the real packages")
    check(st["example-tunnel"]["on_disk"] and st["example-tweak"]["on_disk"], "sandbox: units enabled")
    check(st["imwheel"]["pids"], "sandbox: imwheel found although it rewrites its argv")


def t_other_entry(sb):
    p = asfile(sb, "zz-newproject.desktop")
    open(p, "w").write("[Desktop Entry]\nType=Application\nName=New daemon\nExec=/bin/true\n")
    e = new_engine()
    it = e.item("other:zz-newproject")
    check(it["group"] == "Other" and e.enabled_on_disk(it), "unknown autostart file is listed under Other")
    e.apply({"other:zz-newproject": False})
    check("Hidden=true" in open(p).read(), "unknown entry can be switched off too")
    e.apply({"other:zz-newproject": True})
    check(open(p).read() == "[Desktop Entry]\nType=Application\nName=New daemon\nExec=/bin/true\n",
          "…and back on byte for byte")
    os.unlink(p)


def t_xdg_toggle_relogin(sb):
    f = asfile(sb, "snip-daemon.desktop")
    orig = open(f, "rb").read()
    e = new_engine()
    rep = e.apply({"snipdaemon": False})
    txt = open(f).read()
    check("Hidden=true" in txt, "off: Hidden=true added")
    check(txt.replace("Hidden=true\n", "").encode() == orig, "off: nothing else in the file changed")
    cfg = json.load(open(e.p.config_file))
    check(cfg["choices"].get("snipdaemon") is False, "off: choice saved in config.json")
    bk = [r for r, _d, fs in os.walk(e.p.backups) for x in fs if x == "snip-daemon.desktop"]
    check(bk, "off: backup of the autostart file taken")
    check(sb.running("snip"), "off without apply-now: still running this session")
    sb.login()
    check(not [p for p, a in sb.procs() if a[-1] == "--daemon" and a[-2].endswith(".local/bin/snip")],
          "after re-login: Snip daemon not started")
    check(sb.running("snip-print-watch"), "after re-login: other items still start")
    e = new_engine()
    e.apply({"snipdaemon": True})
    check(open(f, "rb").read() == orig, "on: file byte-identical to the original")
    sb.login()
    check([p for p, a in sb.procs() if a[-1] == "--daemon" and a[-2].endswith(".local/bin/snip")],
          "after re-login: Snip daemon starts again")


def t_reinstall_wins(sb):
    f = asfile(sb, "nfua-photoviewer-background.desktop")
    orig = open(f).read()
    e = new_engine()
    e.apply({"photoviewer": False})
    open(f, "w").write(orig)                   # the project's install.py puts its file back
    out = sb.login()
    check("photoviewer" in out, "login check reports the re-applied item")
    check("Hidden=true" in open(f).read(), "login check: saved choice (off) written back")
    check(not running(sb, "nfua-photoviewer/run.py"), "login check: the process the reinstall started is stopped")
    e = new_engine()
    check(any("Photo Viewer" in ev["text"] and "Login check" in ev["text"] for ev in e.cfg["events"]),
          "login check: noted in the history")
    check("photoviewer" in e.cfg["last_check"]["fixed"], "login check: last_check lists it (banner)")
    e.apply({"photoviewer": True})
    # and the other way: a choice of ON wins over something that hid it
    open(f, "w").write(orig + "Hidden=true\n")
    sb.login()
    check(not engine.is_hidden(open(f).read()) and running(sb, "nfua-photoviewer/run.py"),
          "login check: saved ON re-applied and started")


def t_live_exact_match(sb):
    decoys = [
        subprocess.Popen(["python3", "-c", "import time; time.sleep(60)", new_engine().item("explorer")["script"]],
                         env=sb.env(), start_new_session=True),
        subprocess.Popen(["python3", f"{sb.home}/.local/bin/snip-print-watch", "--other"], env=sb.env(),
                         start_new_session=True),
    ]
    time.sleep(0.3)
    e = new_engine()
    rep = dict(e.apply({"explorer": False, "snipwatch": False}, live=True))
    time.sleep(0.2)
    check(not [p for p, a in sb.procs() if a[-1] == "--background" and app_named("nfua-explorer", a[-2])],
          "apply now: Explorer background stopped")
    check(not [p for p, a in sb.procs() if len(a) == 2 and a[1].endswith("snip-print-watch")],
          "apply now: Snip watcher (exact argv) stopped")
    check(all(d.poll() is None for d in decoys), "apply now: look-alike processes left alone")
    e = new_engine()
    e.apply({"explorer": True, "snipwatch": True}, live=True)
    time.sleep(0.5)
    calls = [c for c in sb.calls() if c[0] == "systemd-run"]
    check(calls and all("--collect" in c for c in calls), "apply now: started through systemd-run --user --collect")
    check([p for p, a in sb.procs() if a[-1] == "--background" and app_named("nfua-explorer", a[-2])],
          "apply now: Explorer background running again")
    for d in decoys:
        d.kill()
        d.wait()


def t_xfce(sb):
    """Xfce only: the clipboard switch is a plain autostart toggle."""
    e = new_engine()
    check(e.p.desktop == "XFCE", "xfce: desktop detected")
    st = e.status()
    check(not st["xcape-meta"].get("only") and not st["xfce-keyboard"].get("only"), "xfce: Xfce items apply here")
    check("notification server" in e.item("actioncenter")["off_means"] and e.item("actioncenter").get("warn"),
          "xfce: Action Center explains it is the notification server and warns how to really stop it")
    rep = dict(e.apply({"clipboard": False}, live=True))
    time.sleep(0.2)
    check("Hidden=true" in open(asfile(sb, "nfua-clipboard.desktop")).read(), "xfce: clipboard autostart dropped")
    check(not running(sb, "nfua-clipboard/run.py"), f"xfce: Win+V daemon stopped ({rep['clipboard']})")
    e.check(live=True)
    e.apply({"clipboard": True}, live=True)
    time.sleep(0.3)
    check(running(sb, "nfua-clipboard/run.py"), "xfce: Win+V daemon started again")
    # Xfce kept-off overrides
    # The engine hides a kept-off row whose package is gone (xfce4-clipman was purged 2026-11-14),
    # so this check only runs while Clipman is installed.
    if any(it["id"] == "xfce-clipman" for it in e.items):
        f = asfile(sb, "xfce4-clipman-plugin-autostart.desktop")
        orig = open(f, "rb").read()
        e.apply({"xfce-clipman": True})
        check(not os.path.exists(f), "xfce kept-off: on = override moved to the stash")
        e.apply({"xfce-clipman": False})
        check(open(f, "rb").read() == orig, "xfce kept-off: off = override back byte-identical")
    else:
        print("skip: xfce kept-off check (xfce4-clipman not installed)")
    lock = e.item("xfce-lock")
    lf = asfile(sb, "xfce4-screensaver.desktop")
    if e.installed(lock):
        # works from either real state (xfce4-screensaver on, or hidden since the lock screen) and ends in it
        start_on = e.enabled_on_disk(lock)
        before = open(lf, "rb").read() if os.path.exists(lf) else None
        e.apply({"xfce-lock": False})
        check("Hidden=true" in open(lf).read(), "screen lock: off = Hidden=true override")
        e.apply({"xfce-lock": True})
        check(e.enabled_on_disk(lock), "screen lock: on again = override out of the way")
        e.apply({"xfce-lock": start_on})
        after = open(lf, "rb").read() if os.path.exists(lf) else None
        check(after == before, "screen lock: back to the starting state byte-identical")


def t_gone_rows(sb):
    """Kept-off rows whose program was uninstalled are hidden (apt leaves the system entry)."""
    import tempfile
    root = tempfile.mkdtemp(prefix="sysroot-", dir=sb.root)
    auto = os.path.join(root, "etc/xdg/autostart")
    os.makedirs(auto)
    os.makedirs(os.path.join(root, "usr/bin"))
    for name, ex in (("xiccd.desktop", "xiccd"),
                     ("geoclue-demo-agent.desktop", "/usr/libexec/geoclue-2.0/demos/agent"),
                     ("xfce4-notifyd.desktop", "sh -c 'exec /usr/lib/notifyd'"),
                     ("nvidia-settings-autostart.desktop", "nvidia-settings --load-config-only")):
        open(os.path.join(auto, name), "w").write(f"[Desktop Entry]\nType=Application\nExec={ex}\n"
                                                  + ("TryExec=nvidia-settings\n" if "nvidia" in name else ""))
    for prog in ("xiccd", "nvidia-settings"):
        open(os.path.join(root, "usr/bin", prog), "w").write("")
    os.makedirs(os.path.join(root, "usr/lib"))
    open(os.path.join(root, "usr/lib/notifyd"), "w").write("")
    kup = asfile(sb, "geoclue-demo-agent.desktop")
    kup_orig = open(kup, "rb").read() if os.path.exists(kup) else None
    open(kup, "w").write("[Desktop Entry]\nHidden=true\n")
    kup_bytes = open(kup, "rb").read()
    old = os.environ.get("NFUA_STARTUP_SYSROOT")
    os.environ["NFUA_STARTUP_SYSROOT"] = root
    try:
        e = new_engine()
        ids = {it["id"] for it in e.items}
        gone = {it["id"] for it in e.gone}
        check("sys-xiccd" in ids and "sys-nvidia-settings" in ids, "gone rows: program present (PATH, TryExec) = row shown")
        check("sys-geoclue" in gone and "sys-geoclue" not in ids,
              "gone rows: removed program (absolute path) = row hidden")
        check("xfce-notifyd" in ids, "gone rows: a sh -c Exec whose exec'd program exists keeps the row")
        os.unlink(os.path.join(root, "usr/lib/notifyd"))
        check("xfce-notifyd" in {it["id"] for it in new_engine().gone},
              "gone rows: a sh -c Exec whose exec'd program was removed (xfce4-notifyd, 2026-11-16) = hidden")
        check(engine.entry_programs('[Desktop Entry]\nExec=sh -c "sleep 2; echo hi"\n') == [],
              "gone rows: a sh -c line naming no program path = can't tell (row kept)")
        check("sys-spice" in gone, "gone rows: no system entry at all = hidden")
        check(not [i for i in ids if i.startswith("other:geoclue")], "gone rows: hidden override not listed under Other")
        e.cfg["choices"]["sys-geoclue"] = True        # a stale saved choice for a hidden row
        e.save_config()
        new_engine().check(live=False)
        check(open(kup, "rb").read() == kup_bytes, "gone rows: login check leaves the leftover override alone")
        e = new_engine()
        e.cfg["choices"].pop("sys-geoclue", None)
        e.save_config()
        check(not new_engine().restore_defaults_changes().get("sys-geoclue"), "gone rows: restore defaults skips them")
        e = new_engine()
        try:
            e.item("sys-geoclue")
            check(False, "gone rows: item() on a hidden row raises NoSuchItem")
        except engine.NoSuchItem as err:
            check("not installed" in str(err), f"gone rows: item() on a hidden row says not installed ({err})")
        rep = dict(e.apply({"sys-geoclue": True, "no-such-id": True}))
        check(rep.get("sys-geoclue", "").startswith("failed: ") and "not installed" in rep["sys-geoclue"]
              and "unknown item id" in rep.get("no-such-id", ""),
              f"gone rows: apply() on a hidden / unknown id reports it, no crash {rep}")
        check(open(kup, "rb").read() == kup_bytes and "no-such-id" not in new_engine().cfg["choices"],
              "gone rows: apply() on them changes no file and saves no choice")
        cp = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "run.py"), "--set", "sys-geoclue", "on"],
                            capture_output=True, text=True, env=dict(os.environ))
        check(cp.returncode == 2 and "not installed" in cp.stderr, f"gone rows: run.py --set on one: exit 2 + clear text {cp.stderr.strip()!r}")
    finally:
        if kup_orig is None:
            os.unlink(kup)
        else:
            open(kup, "wb").write(kup_orig)
        if old is None:
            os.environ.pop("NFUA_STARTUP_SYSROOT", None)
        else:
            os.environ["NFUA_STARTUP_SYSROOT"] = old


def ui_engine():
    """An engine as the window has it: a system unit may ask for the administrator password."""
    e = engine.Engine()
    e.interactive = True
    return e


def t_units(sb):
    sb.set_polkit("ask")
    e = ui_engine()
    sb.calls_before = len(sb.calls())
    e.apply({"example-tunnel": False, "example-tweak": False, "example-check": False}, live=True)
    s = sb.state_json()
    new = sb.calls()[sb.calls_before:]
    check(s["user"]["example-tunnel.service"]["enabled"] is False, "user unit disabled")
    check(s["user"]["example-check.timer"]["enabled"] is False, "timer disabled")
    check(s["system"]["example-tweak.service"]["enabled"] is False, "system unit disabled through systemd's D-Bus interface")
    check(["dbus", "DisableUnitFiles", ["example-tweak.service"], False, "interactive"] in new
          and ["dbus", "Reload", "interactive"] in new,
          "system unit: DisableUnitFiles + Reload, allowed to ask for the password (polkit)")
    check(not any(c[0] == "sudo" for c in sb.calls()), "system unit: never sudo")
    e = ui_engine()
    e.apply({"example-tunnel": True, "example-tweak": True, "example-check": True})
    s = sb.state_json()
    check(s["user"]["example-tunnel.service"]["enabled"] and s["system"]["example-tweak.service"]["enabled"],
          "units enabled again")
    check(["dbus", "EnableUnitFiles", ["example-tweak.service"], False, False, "interactive"] in sb.calls(),
          "system unit: EnableUnitFiles")
    # scheduled items: plain Save (not live) still stops the TIMER at once; the service is never named
    e = ui_engine()
    sb.calls_before = len(sb.calls())
    e.apply({"example-offsite": False, "example-snapshot": False})
    s = sb.state_json()
    check(not s["user"]["example-offsite.timer"]["enabled"] and not s["user"]["example-offsite.timer"]["active"],
          "scheduled: user timer disabled and stopped by a plain Save")
    check(not s["system"]["example-snapshot.timer"]["enabled"] and not s["system"]["example-snapshot.timer"]["active"],
          "scheduled: system timer disabled and stopped (DisableUnitFiles + StopUnit)")
    new = sb.calls()[sb.calls_before:]
    check(["systemctl", "--user", "disable", "--now", "example-offsite.timer"] in new
          and ["dbus", "StopUnit", "example-snapshot.timer", "replace", "interactive"] in new,
          "scheduled: exact disable --now steps")
    check(not any(a.endswith(".service") for c in new for a in c if isinstance(a, str) and
                  ("example-snapshot" in a or "example-offsite" in a)),
          "scheduled: the timers' services never touched")
    st = new_engine().status()
    check(not st["example-offsite"]["on_disk"] and st["example-offsite"]["active"] == "inactive", "scheduled: status shows off")
    e = ui_engine()
    e.apply({"example-offsite": True, "example-snapshot": True}, live=True)
    s = sb.state_json()
    check(s["user"]["example-offsite.timer"]["active"] and s["system"]["example-snapshot.timer"]["active"],
          "scheduled: enable --now starts the timers again")
    st = new_engine().status()
    check(st["example-offsite"]["next"] and st["example-snapshot"]["on_disk"], "scheduled: next run reported")


def t_system_polkit(sb):
    """X1: polkit says no / the prompt is closed / no prompt allowed: a clear "failed: ..." line, the
    unit unchanged; a live start that is refused says why; the login check never asks."""
    import sysunits
    sb.set_polkit("no")
    rep = dict(ui_engine().apply({"example-tweak": False}))
    s = sb.state_json()
    check(rep["example-tweak"].startswith("failed: not changed: the administrator password was not given"),
          "polkit no / prompt closed: a clear reason, " + repr(rep["example-tweak"]))
    check(s["system"]["example-tweak.service"]["enabled"] is True, "polkit no: the unit stays as it was")
    # not interactive (the login check at sign-in): never a prompt; reported instead
    sb.set_polkit("ask")
    e = new_engine()
    check(e.interactive is False, "a plain engine (login check) never asks for the password")
    rep = dict(e.apply({"example-tweak": False}))
    check(rep["example-tweak"].startswith("failed: not changed: this needs the administrator password"),
          "no prompt allowed: says it needs the password, " + repr(rep["example-tweak"]))
    check(sb.state_json()["system"]["example-tweak.service"]["enabled"] is True, "no prompt allowed: unchanged")
    check(["dbus", "DisableUnitFiles", ["example-tweak.service"], False, "plain"] in sb.calls(),
          "the login check calls without interactive authorization")
    # the login check re-applying a saved choice: the system unit is reported, the rest goes on
    e = ui_engine()
    e.apply({"example-tweak": False})
    sb.state_json()
    st = sb.state_json()
    st["system"]["example-tweak.service"]["enabled"] = True        # switched back on outside the app
    json.dump(st, open(sb.state, "w"))
    e = new_engine()
    fixed = e.check(live=False)
    check("example-tweak" not in fixed and any("could not re-apply" in ev["text"] and "administrator password" in ev["text"]
                                               for ev in e.cfg["events"]),
          "login check: a system unit that needs the password is noted, never prompted")
    # a live start refused: the message says why
    sb.set_polkit("ask")
    e = ui_engine()
    e.apply({"example-tweak": False})
    sb.set_polkit("no")
    e = ui_engine()
    it = e.item("example-tweak")
    check(e.start_now(it).startswith("could not start: not changed"), "live start refused: says why")
    sb.set_polkit("ask")
    ui_engine().apply({"example-tweak": True})
    # the gate: an agent session never reaches polkit on the real bus; a sandbox never uses the real bus
    from nfua_common import automation
    saved = dict(os.environ)
    try:
        os.environ.pop("NFUA_STARTUP_SYSTEM_BUS", None)
        for k in automation.keys():
            os.environ.pop(k)
        for marker in ("CLAUDE_TEST_GATE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
            os.environ[marker] = "1"
            check(sysunits.gate() and automation.label() in sysunits.gate(), "%s: system units read-only" % marker)
            try:
                sysunits.enable("example-tweak.service")
                ok = False
            except sysunits.Refused as err:
                ok = automation.label() in str(err)
            check(ok, "%s: enable refused before any bus call" % marker)
            os.environ.pop(marker)
        try:
            sysunits._bus()
            ok = False
        except sysunits.Unavailable as err:
            ok = "never used" in str(err)
        check(ok, "a test sandbox without the stand-in bus never falls back to the real system bus")
        os.environ.pop("NFUA_STARTUP_SANDBOX")
        os.environ["NFUA_STARTUP_SYSTEM_BUS"] = sb.sysbus
        check(sysunits.standin_address() == "", "the bus override only counts inside the tests' sandbox")
    finally:
        os.environ.clear()
        os.environ.update(saved)
    # the parent walk (fake /proc): any agent marker variable in a parent counts, and errors fail closed
    fake = os.path.join(sb.root, "fakeproc")
    for pid, ppid, envb in ((50, 40, b"A=1"), (40, 30, b"CLAUDECODE=1\0B=2"), (30, 1, b"")):
        os.makedirs(os.path.join(fake, str(pid)), exist_ok=True)
        open(os.path.join(fake, str(pid), "environ"), "wb").write(envb)
        open(os.path.join(fake, str(pid), "status"), "w").write("Name:\tx\nPPid:\t%d\n" % ppid)
    saved = dict(os.environ)
    try:
        for k in automation.keys():
            os.environ.pop(k)
        for envb, label in ((b"CLAUDECODE=1\0B=2", "CLAUDECODE"), (b"ANTIGRAVITY_AGENT=1\0B=2", "ANTIGRAVITY_AGENT"),
                            (b"AGY_SESSION=1\0B=2", "AGY_SESSION")):
            open(os.path.join(fake, "40", "environ"), "wb").write(envb)
            check(sysunits.agent_in_tree(pid=50, proc=fake), "parent walk: %s two levels up counts" % label)
        open(os.path.join(fake, "40", "environ"), "wb").write(b"B=2")
        check(not sysunits.agent_in_tree(pid=50, proc=fake), "parent walk: a clean chain passes")
        open(os.path.join(fake, "40", "status"), "w").write("Name:\tx\nPPid:\t0\n")
        check(sysunits.agent_in_tree(pid=50, proc=fake), "parent walk: ppid=0 fails closed")
        check(sysunits.agent_in_tree(pid=0, proc=fake), "parent walk: pid=0 fails closed")
        deep_fake = os.path.join(sb.root, "fakedeep")
        for i in range(129):
            pid = 1000 + i
            ppid = pid + 1 if i < 128 else 1
            os.makedirs(os.path.join(deep_fake, str(pid)), exist_ok=True)
            open(os.path.join(deep_fake, str(pid), "environ"), "wb").write(b"A=1")
            open(os.path.join(deep_fake, str(pid), "status"), "w").write("Name:\tx\nPPid:\t%d\n" % ppid)
        check(sysunits.agent_in_tree(pid=1000, proc=deep_fake), "parent walk: depth > 128 fails closed")
        check(not sysunits.agent_in_tree(pid=1001, proc=deep_fake), "parent walk: depth == 128 clean passes")
    finally:
        os.environ.clear()
        os.environ.update(saved)
    # Runner.env() strips all agent markers
    os.environ.update(CLAUDECODE="1", ANTIGRAVITY_AGENT="1", AGY_SESSION="1")
    try:
        eenv = engine.Runner(engine.Paths()).env()
        check(not any(automation.is_marker(k) for k in eenv), "Runner.env() drops all agent markers")
    finally:
        for k in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
            os.environ.pop(k, None)


def t_keptoff_gadget(sb):
    e = new_engine()
    k = asfile(sb, "xiccd.desktop")
    korig = open(k, "rb").read()
    e.apply({"sys-xiccd": True})
    check(not os.path.exists(k) and os.path.exists(os.path.join(e.p.stash, "xiccd.desktop")),
          "kept-off item on: override moved to the stash (not deleted)")
    e.apply({"sys-xiccd": False})
    check(open(k, "rb").read() == korig, "kept-off item off again: override restored identical")
    g = asfile(sb, "example-gadget.desktop")
    e.apply({"gadget": True})
    check(os.path.exists(g) and "example-gadget/run.sh" in open(g).read(), "gadget on: autostart file written like the gadget does")
    e.apply({"gadget": False})
    check(not os.path.exists(g) and os.path.exists(os.path.join(e.p.stash, "example-gadget.desktop")),
          "gadget off: file kept in the stash")
    e.apply({"gadget": True})
    check(os.path.exists(g), "gadget on again: restored from the stash")
    e.apply({"gadget": False})


def t_restore_defaults(sb, initial):
    e = new_engine()
    e.apply({"startmenu": False, "imwheel": False, "sys-spice": True, "clipboard": False,
             "example-tunnel": False})
    e = new_engine()
    ch = e.restore_defaults_changes()
    check(set(ch) >= {"startmenu", "imwheel", "sys-spice", "clipboard", "example-tunnel"},
          "restore defaults: all changed items listed")
    e.restore_defaults()
    now = snapshot(sb)
    diff = [k for k in set(now) | set(initial) if now.get(k) != initial.get(k)]
    check(not diff, f"restore defaults: every config file byte-identical to the start {diff[:5]}")
    check(new_engine().cfg["choices"] == {}, "restore defaults: saved choices cleared")
    orig = os.path.join(e.p.originals, os.path.abspath(asfile(sb, "imwheel.desktop")).lstrip("/"))
    check(os.path.exists(orig), "originals/ keeps the first copy of every touched file")


def t_failures(sb):
    # a plain (not `optional`) item: an optional one simply has no row while its file is missing
    f = asfile(sb, "mouse-flat-guard.desktop")
    os.rename(f, f + ".away")
    e = new_engine()
    e.apply({"mouse-flat-guard": False})
    rep = dict(e.apply({"mouse-flat-guard": True, "startmenu": False}))
    os.rename(f + ".away", f)
    check(rep["mouse-flat-guard"].startswith("failed"), "switching on a missing autostart file is reported as failed")
    check(rep["startmenu"].startswith("won't"), "a failing item doesn't stop the others")
    e.apply({"startmenu": True})
    # damaged config
    open(e.p.config_file, "w").write("{broken")
    e2 = new_engine()
    check(isinstance(e2.cfg["defaults"], dict) and e2.cfg["defaults"], "damaged config.json: fresh start, defaults re-read")
    check(any(n.startswith("config.json.damaged-") for n in os.listdir(e.p.app_config)), "damaged config kept for inspection")
    # stale temp file of a killed writer
    stale = os.path.join(sb.config, "autostart", ".imwheel.desktop.art-999999")
    open(stale, "w").write("x")
    new_engine()
    check(not os.path.exists(stale), "temp file of a killed writer cleaned up")
    # the guard: sandbox HOME without the fake bin dir is refused
    saved = os.environ.pop("NFUA_STARTUP_FAKE_BIN")
    try:
        try:
            engine.Engine()
            ok = False
        except RuntimeError:
            ok = True
        check(ok, "guard: fake HOME without fake bin refuses to run commands")
    finally:
        os.environ["NFUA_STARTUP_FAKE_BIN"] = saved
    try:
        engine.Runner(engine.Paths()).run(["xfconf-query", "-l"])
        ok = False
    except RuntimeError:
        ok = True
    check(ok, "guard: a command missing from the fake bin dir is refused (not run for real)")


def t_concurrent(sb):
    errs = []

    def worker(iid):
        try:
            engine.Engine().apply({iid: False})
        except Exception as ex:     # noqa: BLE001
            errs.append(ex)
    ts = [threading.Thread(target=worker, args=(i,)) for i in ("startmenu", "imwheel", "actioncenter", "snipwatch")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    c = new_engine().cfg["choices"]
    check(not errs and all(c.get(i) is False for i in ("startmenu", "imwheel", "actioncenter", "snipwatch")),
          "four writers at once: every choice kept (lock + merge)")
    new_engine().apply({i: True for i in ("startmenu", "imwheel", "actioncenter", "snipwatch")})


def t_stress(sb, rounds=120):
    rnd = random.Random(7)
    e = new_engine()
    pool = [it["id"] for it in e.items if it["id"] not in ("clipboard",) and not it["id"].startswith("other:")]
    t0 = time.monotonic()
    bad = []
    for r in range(rounds):
        e = ui_engine()
        ch = {i: rnd.random() < 0.5 for i in rnd.sample(pool, 4)}
        e.apply(ch, live=rnd.random() < 0.3)
        for i, v in ch.items():
            if e.enabled_on_disk(e.item(i)) != v:
                bad.append((r, i, v))
        if r % 40 == 39:
            sb.login()
            e = new_engine()
            for i, v in e.cfg["choices"].items():
                if e.enabled_on_disk(e.item(i)) != v:
                    bad.append(("login", r, i))
    check(not bad, f"stress: {rounds} random apply rounds + re-logins, disk always matches choices {bad[:3]}")
    temps = [n for root, _d, fs in os.walk(sb.config) for n in fs if ".art-" in n]
    check(not temps, "stress: no temp files left")
    print(f"       ({(time.monotonic() - t0) / rounds * 1000:.0f} ms per round)")
    ui_engine().restore_defaults()


def _tree(root):
    """{path: (size, mtime_ns, bytes-hash)} of every file under root (read-only check)."""
    import hashlib
    out = {}
    for d, _dirs, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            try:
                out[p] = hashlib.sha1(open(p, "rb").read()).hexdigest()
            except OSError:
                pass
    return out


def t_cli(sb):
    """run.py --status [--json] / --get are strictly read-only; --set uses the window's guards."""
    import json
    run = os.path.join(os.path.dirname(HERE), "run.py")

    def cli(*a):
        r = subprocess.run(["python3", run, *a], env=sb.env(), capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout, r.stderr
    e = new_engine()
    e.cfg["defaults"].pop("imwheel", None)          # a missing first-seen default must NOT be written
    e.save_config()
    want_ids = {it["id"] for it in e.items}
    before = _tree(sb.home)
    t0 = time.monotonic()
    rc, out, err = cli("--status", "--json")
    dt = time.monotonic() - t0
    check(rc == 0, f"cli: --status --json exit 0 {err[-300:]}")
    d = json.loads(out)
    ids = {r["id"] for r in d["items"]}
    check(ids == want_ids, "cli: json lists every item")
    keys = {"id", "name", "group", "kind", "on", "running", "warn", "confirm", "essential"}
    check(all(keys <= set(r) for r in d["items"]), "cli: json rows carry id/name/group/kind/on/running/warn")
    runs = []
    for _ in range(3):
        t1 = time.monotonic()
        cli("--status", "--json")
        runs.append(time.monotonic() - t1)
    best = min([dt] + runs)
    check(best < 0.4 and dt < 1.0, f"cli: --status --json under 0.4 s (best {best:.2f} s, first {dt:.2f} s)")
    rc2, out2, _ = cli("--status")
    rc3, out3, _ = cli("--get", "imwheel")
    check(rc2 == 0 and rc3 == 0 and out3.strip() in ("on", "off"), "cli: --status / --get exit 0")
    after = _tree(sb.home)
    diff = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    check(not diff, f"cli: --status, --json and --get wrote nothing {diff[:5]}")
    check("imwheel" not in json.load(open(e.p.config_file))["defaults"], "cli: first-seen default not written")
    check(cli("--get", "nope")[0] == 2, "cli: --get unknown id fails")
    # --set
    check(cli("--set", "nope", "on")[0] == 2, "cli: --set unknown id fails")
    check(cli("--set", "imwheel", "maybe")[0] == 2, "cli: --set bad value fails")
    f = asfile(sb, "imwheel.desktop")
    rc, out, err = cli("--set", "imwheel", "off")
    check(rc == 0 and "Hidden=true" in open(f).read(), f"cli: --set off hides the entry {err[-200:]}")
    check(new_engine().cfg["choices"].get("imwheel") is False, "cli: --set records the choice")
    rc, out, err = cli("--set", "imwheel", "on")
    check(rc == 0 and "Hidden=true" not in open(f).read(), "cli: --set on again")
    ess = [it for it in new_engine().items if it.get("essential") and new_engine().enabled_on_disk(it)]
    if ess:
        iid = ess[0]["id"]
        snap = _tree(sb.home)
        rc, out, err = cli("--set", iid, "off")
        check(rc == 3 and "--yes" in err and _tree(sb.home) == snap, f"cli: essential {iid} refused without --yes")
        rc, out, err = cli("--set", iid, "off", "--yes")
        check(rc == 0 and not new_engine().enabled_on_disk(new_engine().item(iid)), f"cli: essential {iid} off with --yes")
        check(cli("--set", iid, "on")[0] == 0, f"cli: essential {iid} back on")
    rc, out, err = cli("--set", "imwheel", "off", "--now")
    check(rc == 3, "cli: --now asks first like Save and apply now")


def t_kill_mid_check(sb):
    """SIGKILL the login check at random moments: files stay whole and the next check finishes the job."""
    e = new_engine()
    e.apply({"startmenu": False, "imwheel": False, "explorer": False})
    orig = {n: open(asfile(sb, n)).read() for n in os.listdir(os.path.join(sb.config, "autostart")) if n.endswith(".desktop")}
    rnd = random.Random(3)
    broken = []
    for i in range(12):
        for n in ("nfua-startmenu.desktop", "imwheel.desktop", "nfua-explorer-background.desktop"):
            open(asfile(sb, n), "w").write(orig[os.path.basename(asfile(sb, n))].replace("Hidden=true\n", ""))
        p = subprocess.Popen(["python3", os.path.join(os.path.dirname(HERE), "run.py"), "--check", "--no-wait"],
                             env=sb.env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(rnd.uniform(0.02, 0.35))
        p.kill()
        p.wait()
        for n in os.listdir(os.path.join(sb.config, "autostart")):
            if n.endswith(".desktop"):
                t = open(asfile(sb, n)).read()
                if "[Desktop Entry]" not in t:
                    broken.append(n)
        try:
            json.load(open(e.p.config_file))
        except ValueError:
            broken.append("config.json")
    check(not broken, f"killed login checks never left a broken file {broken[:3]}")
    subprocess.run(["python3", os.path.join(os.path.dirname(HERE), "run.py"), "--check", "--no-wait", "--no-live"],
                   env=sb.env(), capture_output=True)
    e = new_engine()
    check(all(engine.is_hidden(open(asfile(sb, n)).read()) for n in
              ("nfua-startmenu.desktop", "imwheel.desktop", "nfua-explorer-background.desktop")),
          "next login check completes the job")
    e.restore_defaults()


def t_costs(sb):
    e = new_engine()
    d = e.snapshot_costs()
    check(d["items"].get("example-tunnel", {}).get("cpu_ms") == 123, "start cost snapshot from systemd accounting")
    st = new_engine().status()
    check(st["example-tunnel"].get("cost"), "start cost shown in the status")


def t_user_catalog(sb):
    """The user's own items come from ~/.config/nfua/startup/catalog.json, merged after the shell's."""
    import catalog
    e = new_engine()
    ids = [it["id"] for it in e.items]
    fixture_ids = [d["id"] for d in sb.fixture]
    check(e.catalog.user_ids == fixture_ids and not e.catalog.errors, "user catalog: every fixture item loaded")
    check(all(e.item(i).get("user") for i in fixture_ids if i in ids) and not e.item("startmenu").get("user"),
          "user catalog: user rows are marked, shell rows are not")
    check(e.catalog.groups[-2:] == ["My items", "Other"], "user catalog: a group of its own goes before Other")
    check(e.item("example-tunnel")["group"] == "My items", "user catalog: item keeps its own group")
    sm = e.item("startmenu")["script"]
    check(os.path.dirname(os.path.dirname(sm)) == sb.projects and os.path.exists(sm),
          "{projects} = the folder holding the shell apps")
    check(sb.projects in e.item("nfua-taskbar")["confirm"] and "{projects}" not in e.item("nfua-taskbar")["confirm"],
          "{projects} expanded in texts too")
    junk = asfile(sb, "example-ignored.desktop")
    open(junk, "w").write("[Desktop Entry]\nType=Application\nName=x\nExec=/bin/true\n")
    check("other:example-ignored" not in [it["id"] for it in new_engine().items], "user catalog: ignored_files honoured")
    os.unlink(junk)
    path = e.catalog.user_file
    good = open(path, "rb").read()
    try:
        bad = json.loads(good)
        bad["items"] += [{"id": "startmenu", "kind": "xdg", "name": "x", "group": "Helpers", "file": "{config}/x"},
                         {"id": "nokind", "name": "x", "group": "Helpers"},
                         {"id": "other:x", "kind": "xdg", "name": "x", "group": "Helpers", "file": "y"},
                         {"id": "nounit", "kind": "user-unit", "name": "x", "group": "Helpers"},
                         "not an object"]
        open(path, "w").write(json.dumps(bad))
        c = catalog.load(os.path.dirname(path))
        check(len(c.errors) == 5 and c.user_ids == fixture_ids, f"user catalog: bad entries skipped and reported {c.errors}")
        check(sum(1 for d in c.items if d["id"] == "startmenu") == 1 and
              not next(d for d in c.items if d["id"] == "startmenu").get("user"), "user catalog: shell ids always win")
        open(path, "w").write("{broken")
        e2 = new_engine()
        check(e2.catalog.errors and not e2.catalog.user_ids and "startmenu" in [it["id"] for it in e2.items],
              "user catalog: a broken file is reported, the shell rows still load")
        os.unlink(path)
        c = catalog.load(os.path.dirname(path))
        check(not c.errors and not c.user_ids and len(c.items) == len(catalog.ITEMS), "user catalog: no file = shell rows only")
        r = subprocess.run(["python3", os.path.join(os.path.dirname(HERE), "run.py"), "--status", "--json"],
                           env=sb.env(), capture_output=True, text=True)
        uc = json.loads(r.stdout)["user_catalog"]
        check(uc["file"] == path and not uc["exists"] and uc["items"] == [], "--status --json reports the user catalog")
    finally:
        open(path, "wb").write(good)
    check(new_engine().catalog.user_ids == fixture_ids, "user catalog restored")


def main():
    print("== real system (read only)")
    try:
        t_real_inventory()
    except Exception:
        traceback.print_exc()
        check(False, "real inventory crashed")
    sb = Sandbox(keep="--keep" in sys.argv)
    print(f"== sandbox {sb.root}")
    try:
        sb.enter()
        outside = []
        for n in sorted(os.listdir(os.path.join(sb.config, "autostart"))):
            for line in open(os.path.join(sb.config, "autostart", n)).read().splitlines():
                if line.startswith("Exec="):
                    outside += [w for w in line[5:].replace("=", " ").split()
                                if w.strip("'\"").startswith(REAL_HOME + "/") and not w.strip("'\"").startswith(sb.root + "/")]
        check(not outside, f"sandbox: no autostart copy starts a program from the real home {outside[:3]}")
        check(not os.path.relpath(sb.projects, sb.home).startswith((".", ".cache")) and sb.projects == os.path.join(sb.home, "Claude"),
              f"sandbox: the apps folder is <sandbox home>/Claude, never nested ({sb.projects})")
        sb.login(check=False)
        sm = new_engine().item("startmenu")["script"]
        check(sm.startswith(sb.projects + "/") and running(sb, sm[len(sb.projects) + 1:]),
              f"sandbox: the Start menu stand-in runs where the catalog names it ({sm})")
        initial = snapshot(sb)
        new_engine()            # first run: records the defaults
        tests = [t_inventory, t_other_entry, t_xdg_toggle_relogin, t_reinstall_wins, t_live_exact_match,
                 t_xfce, t_gone_rows, t_user_catalog, t_units, t_system_polkit, t_keptoff_gadget, t_failures, t_concurrent, t_costs,
                 t_cli, t_kill_mid_check, t_stress]
        for t in tests:
            print(f"-- {t.__name__}")
            try:
                t(sb)
            except Exception:
                traceback.print_exc()
                check(False, f"{t.__name__} crashed")
        print("-- t_restore_defaults")
        try:
            t_restore_defaults(sb, initial)
        except Exception:
            traceback.print_exc()
            check(False, "restore defaults crashed")
    finally:
        sb.leave()
        leaks = sb.cleanup()
    check(not leaks, f"nothing outlives the test: every sandbox process stopped at log-out {leaks[:3]}")
    print(f"   (orphans of earlier killed runs stopped at start: {len(sb.swept)})")
    results = [r for r in RESULTS if r[1]]
    bad = [w for ok, w in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} checks passed")
    for w in bad:
        print("  FAILED:", w)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
