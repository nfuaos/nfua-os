"""The model on the stand-in managers (no screen, no bus): reading both scopes, the classic columns,
the startup type mapping, this shell's units, protection, dependents, every change and its log
line, polkit's interactive flag and refusal, the gates (Claude session, read-only, harness), the
package descriptions. Everything written goes to a scratch HOME; nothing real is reached."""

import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("model")
work = tempfile.mkdtemp(prefix="services-model-", dir=os.environ.get("W") or None)
home = os.path.join(work, "home")
os.makedirs(home)
os.environ.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                  XDG_DATA_HOME=os.path.join(home, ".local", "share"))

import fixture   # noqa: E402
env, procs = fixture.start(os.path.join(work, "fake"), home)
os.environ.update(env)

import model     # noqa: E402
import protect   # noqa: E402
import wire      # noqa: E402
import sysbus    # noqa: E402
from gi.repository import GLib   # noqa: E402


def svc(sc, scope, name):
    return sc.by_id()["%s:%s" % (scope, name)]


def log_lines():
    try:
        with open(model.changes_log_path()) as f:
            return [x.rstrip("\n").split("\t") for x in f]
    except OSError:
        return []


def reading():
    sc = model.scan()
    t.eq(sc.errors, {}, "both stand-in managers read")
    c = sc.counts()
    for k in ("system", "user"):
        t.eq(c[k]["services"], fixture.COUNTS[k], "%s services counted" % k, c)
        t.eq(c[k]["running"], fixture.RUNNING[k], "%s services running" % k, c)
    t.ok(sc.took < 3, "scan is quick", sc.took)
    cups = svc(sc, "system", "cups.service")
    t.eq((cups.display, cups.status, cups.startup, cups.logon),
         ("CUPS Scheduler", "Running", "Automatic (Trigger Start)", "Local System"), "cups: the classic columns")
    t.eq(model.long_text(cups), "Common UNIX Printing System(tm) - daemon", "Description column from the package")
    t.eq(cups.package, "cups-daemon", "package found by dpkg-query -S")
    t.eq(cups.command, "/usr/sbin/cupsd -l", "Path to executable from ExecStart")
    ssh = svc(sc, "system", "ssh.service")
    t.eq((ssh.status, ssh.startup), ("", "Manual"), "a disabled, stopped service: blank status, Manual")
    t.eq(svc(sc, "system", "bluetooth.service").startup, "Disabled", "masked: Disabled")
    t.eq(svc(sc, "system", "colord.service").startup, "Manual", "static: Manual")
    t.eq(svc(sc, "system", "colord.service").logon, "colord", "User= shown as Log On As")
    t.eq(svc(sc, "system", "nas-backup.service").logon, "Dynamic User (nasbackup)", "DynamicUser shown")
    t.eq(svc(sc, "system", "anacron.service").startup, "Automatic (Trigger Start)", "enabled + timer: Trigger Start")
    t.eq(svc(sc, "user", "gpg-agent.service").startup, "Manual (Trigger Start)", "static + socket: Manual (Trigger Start)")
    rs = svc(sc, "system", "rsync.service")
    t.eq((rs.display, rs.load), ("fast remote file copy program daemon", "not-loaded"),
         "a unit file not loaded: Description read from the file")
    t.eq(svc(sc, "user", "syncthing.service").logon, model.me(), "user services log on as you")
    t.eq(model.startup_type("enabled-runtime", []), "Automatic", "enabled-runtime: Automatic")
    t.eq(model.startup_type("indirect", []), "Manual", "indirect: Manual")
    t.eq(model.startup_type("masked-runtime", ["x.socket"]), "Disabled", "masked wins over triggers")
    t.ok(all(not s.startup.startswith("Automatic (Delayed") for s in sc.services), "no Delayed Start is ever shown")


def shell_units():
    sc = model.scan()
    srch = svc(sc, "user", "nfua-search.service")
    t.ok(srch.is_shell and srch.shell_app["id"] == "search", "nfua-search.service is this shell's app 'search'")
    t.ok(srch.protected and (protect.shell_tool() + " --restart search") in srch.protected, "a resident shell app points to the shell tool's --restart",
         srch.protected)
    t.eq(model.long_text(srch), "NFUA shell: Search", "shell app's Description column")
    np = svc(sc, "user", "nfua-notepad-101010.service")
    t.ok(np.is_shell and np.shell_app["id"] == "notepad" and not np.protected,
         "a systemd-run unit of an on-demand app: this shell's, not protected")
    t.eq(np.startup, "Manual", "transient unit: Manual")
    t.ok(not np.allowed()["startup"][0], "transient unit: startup type cannot change")
    t.ok(not svc(sc, "user", "syncthing.service").is_shell, "syncthing is not this shell's")
    t.eq(sorted(s.name for s in sc.services if s.is_shell), ["nfua-notepad-101010.service", "nfua-power.service",
                                                                  "nfua-search.service"],
         "this shell's services node")


def protection():
    sc = model.scan()
    # warnings: allowed, but the warning must be confirmed
    for scope, name in (("system", "NetworkManager.service"), ("user", "pipewire.service"),
                        ("user", "gnome-keyring-daemon.service"), ("user", "xdg-document-portal.service")):
        s = svc(sc, scope, name)
        t.ok(s.protected and not s.blocks, "%s: a warning, no hard block" % name, (s.protected, s.blocks))
        al = s.allowed()
        t.ok(al["stop"][0] and al["startup"][0], "%s: stop and startup offered (full control)" % name)
        w = model.warning(s, "stop")
        t.ok(w and not w["typed"] and s.protected in w["text"], "%s: the warning says what happens" % name)
        t.eq(model.warning(s, "start"), None, "%s: Start is never warned about" % name)
    # hard blocks: lightdm (display manager)
    lm = svc(sc, "system", "lightdm.service")
    al = lm.allowed()
    t.ok(not al["stop"][0] and not al["restart"][0] and "break the running session" in al["stop"][1],
         "lightdm: Stop and Restart blocked with the reason", al["stop"])
    t.ok(al["startup"][0] and lm.startup_choices()["Disabled"][0] and lm.critical,
         "lightdm: Disabled offered, as a critical (typed) change")
    w = model.warning(lm, "startup", "Disabled")
    t.ok(w["typed"] == "lightdm" and "sudo systemctl unmask lightdm.service" in w["recovery"] and
         "Ctrl+Alt+F3" in w["text"], "lightdm Disabled: typed name and the console recovery command", w)
    t.eq(model.warning(lm, "startup", "Manual")["typed"], None, "lightdm Manual: warning without typing")
    # user dbus, nfua-power
    db = svc(sc, "user", "dbus.service")
    t.eq(sorted(db.blocks), ["pause", "restart", "stop"], "user dbus: stop / restart / pause blocked")
    wp = svc(sc, "user", "nfua-power.service")
    t.eq(sorted(wp.blocks), ["disabled", "stop"], "nfua-power without xfce4-power-manager: stop and Disabled blocked")
    t.ok(not wp.allowed()["stop"][0] and wp.allowed()["restart"][0], "... Restart stays (with its warning)")
    t.ok(not wp.startup_choices()["Disabled"][0] and "power button" in wp.startup_choices()["Disabled"][1],
         "... Disabled greyed in the box with the reason")
    os.environ["NFUA_SERVICES_XFPM"] = "running"
    t.eq(protect.blocks("user", "nfua-power.service"), {}, "with xfce4-power-manager running: no block")
    os.environ["NFUA_SERVICES_XFPM"] = "absent"
    # the rules
    me = os.getuid()
    t.eq(sorted(protect.blocks("system", "user@%d.service" % me)), ["pause", "restart", "stop"], "own user@: blocked")
    t.eq(protect.blocks("system", "user@%d.service" % (me + 1)), {}, "another user's user@: a warning only")
    t.ok(protect.reason("system", "user@%d.service" % (me + 1)), "... with its warning")
    t.eq(sorted(protect.blocks("system", "user-runtime-dir@%d.service" % me)), ["restart", "stop"], "own runtime dir")
    t.eq(sorted(protect.blocks("system", "polkit.service")), ["pause", "restart", "stop"], "polkit: the prompt itself")
    t.eq(sorted(protect.blocks("system", "systemd-journald.service")), ["pause"], "journald: Pause only")
    t.eq(sorted(protect.blocks("system", "systemd-logind.service")), ["pause", "restart", "stop"], "logind")
    t.eq(sorted(protect.blocks("system", "dbus.service")), ["pause", "restart", "stop"], "system dbus")
    t.eq(protect.blocks("system", "NetworkManager.service"), {}, "NetworkManager: no hard block")
    for name in ("display-manager.service", "systemd-logind.service", "dbus.service", "nvidia-persistenced.service",
                 "systemd-journald.service", "systemd-udevd.service", "polkit.service", "user@1000.service",
                 "NetworkManager-dispatcher.service"):
        t.ok(protect.reason("system", name), "warning covers system %s" % name)
    for name in ("wireplumber.service", "pipewire-pulse.service", "ssh-agent.service", "xfconfd.service"):
        t.ok(protect.reason("user", name), "warning covers user %s" % name)
    t.eq(protect.reason("system", "cups.service"), None, "cups has no warning")
    cups = svc(sc, "system", "cups.service")
    t.ok(not cups.protected and model.warning(cups, "stop") is None, "cups: no warning in the scan")
    j = protect.patterns()
    t.ok(j["system"]["blocks"] and j["user"]["warnings"], "patterns() lists blocks and warnings")


def dependents():
    sc = model.scan()
    deps = model.dependents(sc.services, svc(sc, "system", "cups.service"))
    t.eq([d.name for d in deps], ["cups-browsed.service"], "stopping cups stops cups-browsed too")
    t.eq(model.dependents(sc.services, svc(sc, "system", "ssh.service")), [], "nothing depends on ssh")


def changes():
    ch = model.Changes()
    sc = model.scan()
    n0 = len(fixture.writes())
    # a warned one without the confirmation: refused before anything is sent, logged
    try:
        ch.do(svc(sc, "system", "NetworkManager.service"), "restart")
        t.ok(False, "unconfirmed warned restart refused")
    except model.ChangeRefused as e:
        t.ok("not confirmed" in str(e), "warned restart refused without the confirmation", str(e))
    t.eq(len(fixture.writes()), n0, "... nothing sent to the manager")
    t.eq(log_lines()[-1][2:5], ["NetworkManager.service", "restart", "refused"], "... and the refusal is logged")
    ch.do(svc(sc, "system", "NetworkManager.service"), "restart", confirmed=True)
    w = fixture.writes()[-1]
    t.eq((w["method"], w["args"][0], w["interactive"]), ("RestartUnit", "NetworkManager.service", True),
         "confirmed: the warned restart is sent (polkit asks)")
    # a hard block: refused even when confirmed
    n0 = len(fixture.writes())
    t.raises(model.ChangeRefused, lambda: ch.do(svc(sc, "system", "lightdm.service"), "stop", confirmed=True),
             "lightdm stop refused even when confirmed")
    t.ok("break the running session" in log_lines()[-1][-1], "... logged with the reason", log_lines()[-1])
    # critical Disabled: the typed name
    lm = svc(sc, "system", "lightdm.service")
    t.raises(model.ChangeRefused, lambda: ch.do(lm, "startup", "Disabled", confirmed=True),
             "lightdm Disabled refused without the typed name")
    t.raises(model.ChangeRefused, lambda: ch.do(lm, "startup", "Disabled", confirmed="lightdx"),
             "... and with a wrong name")
    t.eq(len(fixture.writes()), n0, "... nothing sent")
    ch.do(lm, "startup", "Disabled", confirmed="LightDM")
    t.eq([w["method"] for w in fixture.writes()[-2:]], ["MaskUnitFiles", "Reload"], "typed name: masked")
    lm = svc(model.scan(), "system", "lightdm.service")
    t.eq(lm.startup, "Disabled", "lightdm now Disabled")
    ch.do(lm, "startup", "Manual", confirmed=True)
    t.eq(svc(model.scan(), "system", "lightdm.service").file_state, "static", "back to static (unmasked)")
    # stop cups (system): interactive flag set, cups-browsed stops too
    line = ch.do(svc(sc, "system", "cups.service"), "stop")
    w = fixture.writes()[-1]
    t.eq((w["scope"], w["method"], w["args"][0], w["interactive"]), ("system", "StopUnit", "cups.service", True),
         "system stop goes with ALLOW_INTERACTIVE_AUTHORIZATION (polkit asks)")
    t.ok("\tdone\t" in line and "systemctl start cups.service" in line, "log line with the undo hint", line)
    sc = model.scan()
    t.eq((svc(sc, "system", "cups.service").status, svc(sc, "system", "cups-browsed.service").status), ("", ""),
         "cups and cups-browsed stopped")
    # start it again
    ch.do(svc(sc, "system", "cups.service"), "start")
    sc = model.scan()
    t.eq(svc(sc, "system", "cups.service").status, "Running", "started again")
    # pause / resume (freeze / thaw) on a user unit: no polkit
    ch.do(svc(sc, "user", "syncthing.service"), "pause")
    w = fixture.writes()[-1]
    t.eq((w["method"], w["interactive"]), ("FreezeUnit", False), "user changes go without polkit")
    sc = model.scan()
    s = svc(sc, "user", "syncthing.service")
    t.eq(s.status, "Paused", "frozen = Paused")
    t.ok(s.allowed()["resume"][0] and not s.allowed()["pause"][0], "Paused: Resume yes, Pause no")
    ch.do(s, "resume")
    t.eq(svc(model.scan(), "user", "syncthing.service").status, "Running", "thawed = Running")
    t.ok(not svc(sc, "system", "ssh.service").allowed()["pause"][0], "no freezer: Pause greyed")
    # restart
    ch.do(svc(sc, "system", "systemd-timesyncd.service"), "restart")
    t.eq(fixture.writes()[-1]["method"], "RestartUnit", "restart sent")
    # startup types
    sc = model.scan()
    ch.do(svc(sc, "user", "photo-backup.service"), "startup", "Automatic")
    t.eq([w["method"] for w in fixture.writes()[-2:]], ["EnableUnitFiles", "Reload"], "Manual -> Automatic: enable + reload")
    sc = model.scan()
    t.eq(svc(sc, "user", "photo-backup.service").startup, "Automatic", "now Automatic")
    ch.do(svc(sc, "user", "photo-backup.service"), "startup", "Disabled")
    t.eq([w["method"] for w in fixture.writes()[-3:]], ["DisableUnitFiles", "MaskUnitFiles", "Reload"],
         "Automatic -> Disabled: disable + mask + reload")
    sc = model.scan()
    t.eq(svc(sc, "user", "photo-backup.service").startup, "Disabled", "now Disabled (masked)")
    t.ok(not svc(sc, "user", "photo-backup.service").allowed()["start"][0], "a Disabled service cannot start")
    ch.do(svc(sc, "user", "photo-backup.service"), "startup", "Manual")
    t.eq([w["method"] for w in fixture.writes()[-2:]], ["UnmaskUnitFiles", "Reload"], "Disabled -> Manual: unmask")
    sc = model.scan()
    t.eq(svc(sc, "user", "photo-backup.service").startup, "Manual", "back to Manual (disabled)")
    col = svc(sc, "system", "colord.service")
    t.ok(not col.startup_choices()["Automatic"][0], "static unit: Automatic greyed with the reason")
    t.raises(model.ChangeRefused, lambda: ch.do(col, "startup", "Automatic"), "static -> Automatic refused")
    t.raises(model.ChangeRefused, lambda: ch.do(col, "startup", "Automatic (Delayed Start)"), "Delayed Start refused")
    # a start that fails: the error comes back, the log says failed
    try:
        ch.do(svc(sc, "system", "nas-backup.service"), "start")
        t.ok(False, "failing start raises")
    except GLib.Error as e:
        t.ok("failed" in sysbus.error_text(e), "failing start: systemd's words", sysbus.error_text(e))
    t.eq(log_lines()[-1][3:5], ["start", "failed"], "... logged as failed")
    t.eq(svc(model.scan(), "system", "nas-backup.service").status, "Failed", "status Failed")
    # polkit says no
    fixture.control("system", "SetPolkit", "deny")
    try:
        ch.do(svc(model.scan(), "system", "ssh.service"), "start")
        t.ok(False, "polkit refusal raises")
    except GLib.Error as e:
        t.ok(sysbus.access_denied(e) and "Access is denied" in sysbus.error_text(e), "polkit refusal in words",
             sysbus.error_text(e))
    t.eq(log_lines()[-1][3:5], ["start", "denied"], "... logged as denied")
    fixture.control("system", "SetPolkit", "allow")
    # without the interactive flag systemd would refuse: the stand-in checks the flag
    m = sysbus.Manager("system")
    try:
        m.manager("StartUnit", ("ssh.service", "replace"), "(ss)")
        t.ok(False, "no interactive flag refused")
    except GLib.Error as e:
        t.ok("InteractiveAuthorizationRequired" in str(e), "the stand-in refuses a system change without the flag")


def recovery():
    ch = model.Changes()
    sc = model.scan()
    ssh = svc(sc, "system", "ssh.service")
    t.eq(ssh.recovery()["restart"], "on-failure", "ssh: Restart=on-failure read")
    t.ok(not ssh.recovery()["ours"], "no drop-in of ours yet")
    rec = {"restart": "always", "restart_sec": 5, "burst": 3, "interval_sec": 60}
    n0 = len(fixture.calls())
    line = ch.do(ssh, "recovery", rec)
    new = [c for c in fixture.calls()[n0:] if c["method"] in fixture.WRITES]
    t.eq([c["method"] for c in new], ["StartTransientUnit", "Reload"], "system recovery: root helper, then reload")
    t.ok(all(c["interactive"] for c in new), "... both with the interactive flag (polkit asks)")
    st = new[0]["args"]
    t.ok(st[1] == "fail" and "/etc/systemd/system/ssh.service.d/90-nfua-services.conf" in json.dumps(st),
         "... the helper writes our drop-in path only")
    ex = [v for k, v in st[2] if k == "ExecStartEx"][0][0]
    t.ok(ex[0] == "/bin/sh" and ex[1][:2] == ["/bin/sh", "-c"] and ex[1][2] == sysbus.ROOT_SCRIPT,
         "root runs only /bin/sh with the fixed inline script", ex[:2])
    t.ok("no-env-expand" in ex[2], "ExecStartEx sets no-env-expand", ex[2])
    t.ok("dirname --" in sysbus.ROOT_SCRIPT and "trap 'rm -f -- \"$tmp\"' EXIT" in sysbus.ROOT_SCRIPT,
         "ROOT_SCRIPT uses dirname -- and EXIT cleanup trap")
    t.ok(not any(w in json.dumps(ex) for w in ("python", "/Claude/", os.environ["HOME"])),
         "nothing from the home folder runs as root")
    words = set(re.findall(r"\b[a-z][a-z0-9-]+\b", sysbus.ROOT_SCRIPT.split("case")[0] + sysbus.ROOT_SCRIPT))
    t.ok({"mkdir", "mktemp", "base64", "chmod", "mv", "rm", "rmdir"} <= words and
         all(os.stat(shutil.which(x)).st_uid == 0 for x in ("sh", "mkdir", "mktemp", "base64", "chmod", "mv", "rm", "rmdir")),
         "its tools are root-owned system programs")
    real = os.path.join(os.environ["NFUA_SERVICES_ETC"], "systemd", "system", "ssh.service.d", model.DROPIN)
    text = open(real).read()
    t.ok("Restart=always" in text and "RestartSec=5" in text and "StartLimitBurst=3" in text and
         "StartLimitIntervalSec=60" in text and "[Unit]" in text, "drop-in written", text)
    t.eq(oct(os.stat(real).st_mode & 0o777), "0o644", "drop-in 0644")
    t.ok("\tdone\t" in line and "Use the unit file's settings" in line, "logged with the undo", line)
    s = svc(model.scan(), "system", "ssh.service")
    r = s.recovery()
    t.eq((r["restart"], r["restart_sec"], r["burst"], r["interval_sec"], r["ours"]), ("always", 5, 3, 60, True),
         "after reload the service has the new settings, from our drop-in")
    # a second change backs the first file up
    ch.do(s, "recovery", dict(rec, restart="on-abnormal"))
    backups = [os.path.join(dp, f) for dp, _d, fs in os.walk(model.backup_dir()) for f in fs]
    t.ok(any("ssh.service" in b and "Restart=always" in open(b).read() for b in backups),
         "the previous drop-in is kept in backups/", backups)
    t.ok("copy " in log_lines()[-1][-1], "... and the undo says where", log_lines()[-1])
    # remove: back to the unit file
    ch.do(svc(model.scan(), "system", "ssh.service"), "recovery", "remove")
    t.ok(not os.path.exists(real) and not os.path.exists(os.path.dirname(real)), "drop-in and its folder removed")
    r = svc(model.scan(), "system", "ssh.service").recovery()
    t.eq((r["restart"], r["ours"]), ("on-failure", False), "back to the unit file's own settings")
    t.raises(model.ChangeRefused, lambda: ch.do(svc(model.scan(), "system", "ssh.service"), "recovery", "remove"),
             "nothing of ours to remove: refused")
    # bad values, polkit says no, the helper fails
    t.raises(model.ChangeRefused, lambda: ch.do(s, "recovery", dict(rec, restart="sometimes")), "unknown Restart refused")
    t.raises(model.ChangeRefused, lambda: ch.do(s, "recovery", dict(rec, burst=5000)), "out of range refused")
    fixture.control("system", "SetPolkit", "deny")
    t.raises(GLib.Error, lambda: ch.do(svc(model.scan(), "system", "ssh.service"), "recovery", rec), "polkit no: raises")
    t.eq(log_lines()[-1][4], "denied", "... logged as denied")
    t.ok(not os.path.exists(real), "... nothing written")
    fixture.control("system", "SetPolkit", "allow")
    # the root helper fails: failed, the failed transient unit reset, nothing written
    fixture.control("system", "SetPolkit", "fail-helper")
    t.raises(sysbus.RootWriteFailed, lambda: ch.do(svc(model.scan(), "system", "ssh.service"), "recovery", rec),
             "a failing root helper raises")
    t.eq(log_lines()[-1][4], "failed", "... logged as failed")
    t.eq(fixture.calls()[-1]["method"], "ResetFailedUnit", "... its failed unit is reset")
    fixture.control("system", "SetPolkit", "allow")
    # the helper refuses any other path
    m = sysbus.Manager("system")
    for bad in ("/etc/passwd", "/etc/systemd/system/ssh.service.d/../../../passwd",
                "/etc/systemd/system/ssh.service.d/override.conf", "/usr/lib/systemd/system/ssh.service.d/90-nfua-services.conf"):
        t.raises(ValueError, lambda bad=bad: m.root_file("write", bad, "x"), "root path refused: %s" % bad)
    t.raises(ValueError, lambda: sysbus.Manager("user").root_file("write", "/etc/systemd/system/a.service.d/90-nfua-services.conf", "x"),
             "no root writes for the user manager")
    # a user service: written directly, no polkit, no root helper
    sy = svc(model.scan(), "user", "syncthing.service")
    n0 = len(fixture.calls())
    ch.do(sy, "recovery", {"restart": "on-failure", "restart_sec": 10, "burst": 0, "interval_sec": 0})
    new = [c for c in fixture.calls()[n0:] if c["method"] in fixture.WRITES]
    t.eq([(c["method"], c["interactive"]) for c in new], [("Reload", False)], "user recovery: file + reload, no polkit")
    up = os.path.join(os.environ["XDG_CONFIG_HOME"], "systemd", "user", "syncthing.service.d", model.DROPIN)
    t.ok(os.path.exists(up) and "RestartSec=10" in open(up).read(), "user drop-in in ~/.config/systemd/user")
    t.eq(svc(model.scan(), "user", "syncthing.service").recovery()["restart_sec"], 10, "user service reloaded")
    ch.do(svc(model.scan(), "user", "syncthing.service"), "recovery", "remove")
    t.ok(not os.path.exists(up), "user drop-in removed")
    # a warned service needs the confirmation for recovery too
    pw = svc(model.scan(), "user", "pipewire.service")
    t.raises(model.ChangeRefused, lambda: ch.do(pw, "recovery", rec), "pipewire recovery: needs the confirmation")
    t.ok(not svc(model.scan(), "user", "nfua-notepad-101010.service").allowed()["recovery"][0],
         "transient unit: no recovery settings")
    t.eq(model.parse_dropin(text)["restart"], "always", "parse_dropin reads our file")


def chain():
    import subprocess
    import tempfile
    import time
    from nfua_common import automation
    clean = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        p = subprocess.Popen(["/bin/sh", "-c", "env -i /bin/sleep 20 & wait"], env=dict(clean, **{marker: "1"}))
        try:
            kid = None
            for _ in range(100):
                try:
                    kid = int(open("/proc/%d/task/%d/children" % (p.pid, p.pid)).read().split()[0])
                    break
                except (OSError, IndexError, ValueError):
                    time.sleep(0.02)
            t.ok(kid, "a grandchild with a clean environment started (%s)" % marker)
            hit = model.agent_in_chain(kid)
            t.ok(hit and hit.startswith("%d " % p.pid), "env -i under %s parent: the parent is found" % marker, hit)
        finally:
            os.kill(p.pid, 15)
            p.wait()
    with tempfile.TemporaryDirectory() as fake:
        for pid, ppid, envb in ((50, 40, b"A=1"), (40, 1, b"B=2")):
            os.makedirs(os.path.join(fake, str(pid)), exist_ok=True)
            open(os.path.join(fake, str(pid), "environ"), "wb").write(envb)
            open(os.path.join(fake, str(pid), "stat"), "w").write("%d (x) S %d 1\n" % (pid, ppid))
        t.eq(model.agent_in_chain(50, proc=fake), None, "clean fake proc chain passes")
        open(os.path.join(fake, "40", "stat"), "w").write("40 (x) S 0 1\n")
        t.ok(model.agent_in_chain(50, proc=fake), "ppid=0 before pid 1 fails closed")
        t.ok(model.agent_in_chain(0, proc=fake), "pid=0 fails closed")
        open(os.path.join(fake, "40", "stat"), "w").write("40 (x) S 50 1\n")
        t.ok(model.agent_in_chain(50, proc=fake), "cycle in proc chain fails closed")
        os.unlink(os.path.join(fake, "40", "stat"))
        t.ok(model.agent_in_chain(50, proc=fake), "missing stat fails closed")


def gates():
    import subprocess
    from nfua_common import automation
    saved = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("NFUA_SERVICES_") and k.endswith("_ADDRESS")}
    try:
        os.environ["NFUA_COMMON_RESTART_TEST"] = os.environ.get("NFUA_COMMON_RESTART_TEST") or "1"
        m = sysbus.Manager("system")
        t.ok(not m.fake, "no stand-in address: the real manager would be used")
        t.raises(sysbus.BusRefused, m.conn, "inside a harness the real manager is never reached")
        t.ok("harness" in (model.gate(m) or ""), "inside a harness a real change is refused")
        sc = model.scan({k: sysbus.Manager(k) for k in sysbus.SCOPES}, packages=False)
        t.eq(sorted(sc.errors), ["system", "user"], "a scan in a harness without stand-ins reads nothing", sc.errors)
        del os.environ["NFUA_COMMON_RESTART_TEST"]
        os.environ.pop("NFUA_NO_BUS", None)
        os.environ.pop("NFUA_HIDDEN_DISPLAY", None)
        base = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
        for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
            code = ("import sys; sys.path.insert(0, %r); import model, sysbus; "
                    "print(model.gate(sysbus.Manager('system')) or '')" % os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
            out = subprocess.run([sys.executable, "-c", code], env=dict(base, **{marker: "1"}),
                                 capture_output=True, text=True, timeout=20).stdout
            t.ok(automation.label() in out, "from %s a real change is refused" % marker, out)
        os.environ["NFUA_SERVICES_READONLY"] = "1"
        t.ok("read-only" in (model.gate(m) or ""), "NFUA_SERVICES_READONLY refuses")
        del os.environ["NFUA_SERVICES_READONLY"]
    finally:
        os.environ.update(saved)
        os.environ["NFUA_COMMON_RESTART_TEST"] = "1"
    t.eq(model.gate(sysbus.Manager("system")), None, "a stand-in manager may be changed (tests)")


def words():
    t.eq(model.exec_text([("/usr/bin/a b", ["a b", "x y", "-q"], False, 0, 0, 0, 0, 0, 0, 0)]),
         '"/usr/bin/a b" "x y" -q', "ExecStart quoted")
    sc = model.scan()
    t.eq(model.match(sc.services, "ssh").name, "ssh.service", "match by unit name without .service")
    t.eq(model.match(sc.services, "CUPS Scheduler").name, "cups.service", "match by display name")
    t.eq(model.match(sc.services, "nothing-like-this"), None, "no match: None")
    t.eq(sysbus.unit_object_path("cups-browsed.service"), "/org/freedesktop/systemd1/unit/cups_2dbrowsed_2eservice",
         "object path escaping")
    j = svc(sc, "system", "cups.service").as_json()
    t.ok(all(k in j for k in ("display_name", "long_description", "status", "startup_type", "log_on_as", "protected",
                              "allowed", "this_shell")), "as_json fields", sorted(j))
    t.ok(json.dumps([s.as_json() for s in sc.services]), "every service serialises")


def old_names():
    """Names from before the rename come from the shell's transition table: the power handler's
    old unit keeps its block, an old app unit is this shell's, an old recovery drop-in is ours and
    goes when the new one is written."""
    old = wire.old_names()
    t.ok(bool(old), "the old app name comes from the transition table", old)
    if not old:
        return
    pu = wire.unit_names("nfua-power")
    t.ok(len(pu) >= 2 and pu[0] == "nfua-power.service", "the power handler's unit: new and old name", pu)
    os.environ["NFUA_SERVICES_XFPM"] = "absent"
    for u in pu:
        t.eq(sorted(protect.blocks("user", u)), ["disabled", "stop"], "power handler %s: stop and Disabled blocked" % u)
        t.ok(protect.reason("user", u), "power handler %s: a warning" % u)
    os.environ["NFUA_SERVICES_XFPM"] = "running"
    t.eq(protect.blocks("user", pu[-1]), {}, "... none while xfce4-power-manager runs")
    from nfua_common import apps
    olds = apps.names("nfua-search", "folder")[1:]
    if olds:
        a, shell = model.shell_match(olds[0] + ".service", [], [], os.environ["HOME"])
        t.ok(shell, "a unit with an old app name is this shell's", olds[0])
    # an old recovery drop-in of a user service
    sy = svc(model.scan(), "user", "syncthing.service")
    d = os.path.join(os.environ["XDG_CONFIG_HOME"], "systemd", "user", "syncthing.service.d")
    os.makedirs(d, exist_ok=True)
    op = os.path.join(d, "90-%s.conf" % old[0])
    with open(op, "w") as fh:
        fh.write("[Service]\nRestart=always\nRestartSec=3\n")
    t.ok(sysbus.ROOT_PATHS.match("/etc/systemd/system/x.service.d/90-%s.conf" % old[0]) and
         sysbus.ROOT_PATHS.match("/etc/systemd/system/x.service.d/" + model.DROPIN), "root helper allows both drop-in names")
    ch = model.Changes()
    ch.do(sy, "recovery", {"restart": "on-failure", "restart_sec": 7, "burst": 0, "interval_sec": 0})
    t.ok(not os.path.exists(op) and os.path.exists(os.path.join(d, model.DROPIN)),
         "writing recovery settings replaces the old drop-in with the new one")
    with open(op, "w") as fh:
        fh.write("[Service]\nRestart=always\n")
    ch.do(svc(model.scan(), "user", "syncthing.service"), "recovery", "remove")
    t.ok(not os.path.exists(op) and not os.path.exists(os.path.join(d, model.DROPIN)),
         "Use the unit file's settings removes both")
    os.makedirs(d, exist_ok=True)                  # the empty folder went with them
    with open(op, "w") as fh:
        fh.write("[Service]\nRestart=always\n")
    ch.do(svc(model.scan(), "user", "syncthing.service"), "recovery", "remove")
    t.ok(not os.path.exists(op), "an old drop-in alone can be removed")


def code():
    src = "".join(open(os.path.join(HERE, n)).read() for n in ("model.py", "sysbus.py", "app.py", "dialogs.py", "run.py"))
    import re
    bare = re.sub(r"(#.*|\"\"\".*?\"\"\"|\"[^\"\n]*\")", "", src, flags=re.S)
    t.ok("sudo" not in bare and "pkexec" not in bare, "no sudo / pkexec in the code")
    t.ok("subprocess" not in open(os.path.join(HERE, "sysbus.py")).read(), "sysbus talks D-Bus only (no systemctl)")


try:
    for fn, name in ((reading, "reading"), (shell_units, "this shell"), (protection, "protected"),
                     (dependents, "dependents"), (changes, "changes"), (recovery, "recovery"), (chain, "Claude in a parent"), (gates, "gates"), (words, "words"), (old_names, "names from before the rename"),
                     (code, "code")):
        t.section(fn, name)
finally:
    fixture.stop(procs)
sys.exit(t.finish())
