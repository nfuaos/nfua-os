"""The stand-in machine: two stand-in systemd managers (system, user) with known services, a
stand-in apps.toml of the shell tool and a stand-in dpkg-query. Nothing real is reached.

    env, procs = fixture.start(base)    # writes under `base`, starts both managers
    os.environ.update(env)
    ...
    fixture.stop(procs)                 # by pid

Both managers are peer-to-peer D-Bus servers on sockets under `base`
($NFUA_SERVICES_SYSTEM_ADDRESS / $NFUA_SERVICES_USER_ADDRESS)."""

import json
import os
import signal
import subprocess
import sys
import time

# the folder next to this repo, where the shell's apps live (as model.SHELL_ROOT)
SHELL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

HERE = os.path.dirname(os.path.realpath(__file__))
FAKE = os.path.join(HERE, "fake", "fakesysd.py")

# what the stand-in machine shows
COUNTS = {"system": 11, "user": 10}
RUNNING = {"system": 5, "user": 8}


def _w(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def system_units(base):
    lib = "/usr/lib/systemd/system/"
    return {
        "NetworkManager.service": dict(Description="Network Manager", ActiveState="active", SubState="running",
                                       UnitFileState="enabled", FragmentPath=lib + "NetworkManager.service",
                                       ExecStart=[["/usr/sbin/NetworkManager", ["/usr/sbin/NetworkManager", "--no-daemon"]]],
                                       MainPID=811, CanStart=True, CanStop=True, WantedBy=["multi-user.target"],
                                       Before=["network.target"], Type="dbus", Restart="on-failure", RestartUSec=100000),
        "cups.service": dict(Description="CUPS Scheduler", ActiveState="active", SubState="running", UnitFileState="enabled",
                             FragmentPath=lib + "cups.service", TriggeredBy=["cups.socket", "cups.path"],
                             ExecStart=[["/usr/sbin/cupsd", ["/usr/sbin/cupsd", "-l"]]], MainPID=1201, CanStart=True,
                             CanStop=True, CanFreeze=True, RequiredBy=["cups-browsed.service"], Requires=["cups.socket"],
                             Wants=["cups.path"], After=["network.target", "cups.socket"], Before=["cups-browsed.service"],
                             WantedBy=["multi-user.target", "printer.target"], Restart="on-failure",
                             RestartUSec=100000, Documentation=["man:cupsd(8)"]),
        "cups-browsed.service": dict(Description="Make remote CUPS printers available locally", ActiveState="active",
                                     SubState="running", UnitFileState="enabled", FragmentPath=lib + "cups-browsed.service",
                                     ExecStart=[["/usr/sbin/cups-browsed", ["/usr/sbin/cups-browsed"]]], MainPID=1250,
                                     CanStart=True, CanStop=True, Requires=["cups.service"], After=["cups.service"],
                                     WantedBy=["multi-user.target"]),
        "ssh.service": dict(Description="OpenBSD Secure Shell server", ActiveState="inactive", SubState="dead",
                            UnitFileState="disabled", FragmentPath=lib + "ssh.service", CanStart=True, CanStop=True,
                            ExecStart=[["/usr/sbin/sshd", ["/usr/sbin/sshd", "-D", "$SSHD_OPTS"]]],
                            WantedBy=["multi-user.target"], Restart="on-failure"),
        "bluetooth.service": dict(UnitFileState="masked", loaded=False, FragmentPath="/etc/systemd/system/bluetooth.service"),
        "rsync.service": dict(UnitFileState="disabled", loaded=False, FragmentPath=os.path.join(base, "lib", "rsync.service")),
        "colord.service": dict(Description="Manage, Install and Generate Color Profiles", ActiveState="inactive",
                               SubState="dead", UnitFileState="static", FragmentPath=lib + "colord.service",
                               CanStart=True, CanStop=True, ExecStart=[["/usr/libexec/colord", ["/usr/libexec/colord"]]],
                               User="colord"),
        "systemd-timesyncd.service": dict(Description="Network Time Synchronization", ActiveState="active",
                                          SubState="running", UnitFileState="enabled",
                                          FragmentPath=lib + "systemd-timesyncd.service", CanStart=True, CanStop=True,
                                          User="systemd-timesync", MainPID=640,
                                          ExecStart=[["/usr/lib/systemd/systemd-timesyncd",
                                                      ["/usr/lib/systemd/systemd-timesyncd"]]]),
        "lightdm.service": dict(Description="Light Display Manager", ActiveState="active", SubState="running",
                                UnitFileState="static", FragmentPath=lib + "lightdm.service", CanStart=True, CanStop=True,
                                MainPID=990, ExecStart=[["/usr/sbin/lightdm", ["/usr/sbin/lightdm"]]]),
        "anacron.service": dict(Description="Run anacron jobs", ActiveState="inactive", SubState="dead",
                                UnitFileState="enabled", FragmentPath=lib + "anacron.service", CanStart=True, CanStop=True,
                                TriggeredBy=["anacron.timer"], ExecStart=[["/usr/sbin/anacron", ["/usr/sbin/anacron", "-d", "-q"]]]),
        "nas-backup.service": dict(Description="Backup to the NAS", ActiveState="inactive", SubState="dead",
                                   UnitFileState="enabled", FragmentPath="/etc/systemd/system/nas-backup.service",
                                   CanStart=True, CanStop=True, fail_start=True, DynamicUser=True, User="nasbackup",
                                   ExecStart=[["/usr/local/bin/nas-backup", ["/usr/local/bin/nas-backup", "--all"]]]),
    }


def user_units(home):
    ud = os.path.join(home, ".config", "systemd", "user") + "/"
    ul = "/usr/lib/systemd/user/"
    py = "/usr/bin/python3"
    return {
        "nfua-search.service": dict(Description="Search: search service", ActiveState="active",
                                    SubState="running", UnitFileState="enabled", FragmentPath=ud + "nfua-search.service",
                                    MainPID=3301, CanStart=True, CanStop=True,
                                    ExecStart=[[py, [py, SHELL + "/nfua-search/searchd.py"]]]),
        "nfua-notepad-101010.service": dict(Description="[systemd-run] " + home + "/.local/bin/nfua-notepad",
                                            ActiveState="active", SubState="running", Transient=True, MainPID=3402,
                                            CanStart=True, CanStop=True,
                                            ExecStart=[[py, [py, SHELL + "/nfua-notepad/notepad.py"]]]),
        "pipewire.service": dict(Description="PipeWire Multimedia Service", ActiveState="active", SubState="running",
                                 UnitFileState="enabled", FragmentPath=ul + "pipewire.service", TriggeredBy=["pipewire.socket"],
                                 CanStart=True, CanStop=True, MainPID=2101,
                                 ExecStart=[["/usr/bin/pipewire", ["/usr/bin/pipewire"]]]),
        "gnome-keyring-daemon.service": dict(Description="GNOME Keyring daemon", ActiveState="active", SubState="running",
                                             UnitFileState="enabled", FragmentPath=ul + "gnome-keyring-daemon.service",
                                             CanStart=True, CanStop=True, MainPID=2050,
                                             ExecStart=[["/usr/bin/gnome-keyring-daemon",
                                                         ["/usr/bin/gnome-keyring-daemon", "--foreground"]]]),
        "dbus.service": dict(Description="D-Bus User Message Bus", ActiveState="active", SubState="running",
                             UnitFileState="static", FragmentPath=ul + "dbus.service", CanStart=True, CanStop=False,
                             MainPID=2001, ExecStart=[["/usr/bin/dbus-daemon", ["/usr/bin/dbus-daemon", "--session"]]]),
        "syncthing.service": dict(Description="Syncthing - Open Source Continuous File Synchronization",
                                  ActiveState="active", SubState="running", UnitFileState="enabled",
                                  FragmentPath=ud + "syncthing.service", CanStart=True, CanStop=True, CanFreeze=True,
                                  MainPID=2777, Restart="on-failure", RestartUSec=1000000,
                                  ExecStart=[["/usr/bin/syncthing", ["/usr/bin/syncthing", "serve", "--no-browser"]]],
                                  WantedBy=["default.target"]),
        "photo-backup.service": dict(Description="Copy new pictures", ActiveState="inactive", SubState="dead",
                                     UnitFileState="disabled", FragmentPath=ud + "photo-backup.service", CanStart=True,
                                     CanStop=True, ExecStart=[["/usr/bin/rsync", ["/usr/bin/rsync", "-a", "/mnt/photos/",
                                                                                  home + "/Pictures/backup/"]]],
                                     WantedBy=["default.target"]),
        "xdg-document-portal.service": dict(Description="flatpak document portal service", ActiveState="active",
                                            SubState="running", UnitFileState="static",
                                            FragmentPath=ul + "xdg-document-portal.service", CanStart=True, CanStop=True,
                                            MainPID=2201, ExecStart=[["/usr/libexec/xdg-document-portal",
                                                                      ["/usr/libexec/xdg-document-portal"]]]),
        "nfua-power.service": dict(Description="Power Options: power button handler", ActiveState="active",
                                   SubState="running", UnitFileState="static", FragmentPath=ud + "nfua-power.service",
                                   CanStart=True, CanStop=True, MainPID=3501,
                                   ExecStart=[[py, [py, SHELL + "/nfua-power/handler.py"]]]),
        "gpg-agent.service": dict(Description="GnuPG cryptographic agent and passphrase cache", ActiveState="inactive",
                                  SubState="dead", UnitFileState="static", FragmentPath=ul + "gpg-agent.service",
                                  TriggeredBy=["gpg-agent.socket"], CanStart=True, CanStop=True,
                                  ExecStart=[["/usr/bin/gpg-agent", ["/usr/bin/gpg-agent", "--supervised"]]]),
    }


APPS_TOML = """# stand-in apps.toml of the shell tool
[[app]]
id = "search"
name = "Search"
dir = "nfua-search"
kind = "resident"
launcher = "nfua-search"
unit = "nfua-search.service"

[[app]]
id = "notepad"
name = "Notepad"
dir = "nfua-notepad"
kind = "ondemand"
launcher = "nfua-notepad"
"""

PACKAGES = {"/usr/lib/systemd/system/NetworkManager.service": ("network-manager",
                                                              "network management framework (daemon and userspace tools)"),
            "/usr/lib/systemd/system/cups.service": ("cups-daemon", "Common UNIX Printing System(tm) - daemon"),
            "/usr/lib/systemd/system/cups-browsed.service": ("cups-browsed", "OpenPrinting cups-browsed"),
            "/usr/lib/systemd/system/ssh.service": ("openssh-server", "secure shell (SSH) server, for secure access from remote machines"),
            "/usr/lib/systemd/user/pipewire.service": ("pipewire", "audio and video processing engine multimedia server")}

DPKG = r'''#!/usr/bin/python3
# stand-in dpkg-query: -S PATH... and -W -f FORMAT PKG... from a JSON map
import json, os, sys
m = json.load(open(os.environ["NFUA_SERVICES_FAKE_DPKG"]))
a = sys.argv[1:]
if a[:1] == ["-S"]:
    hit = [p for p in a[1:] if p in m]
    for p in hit:
        print("%s: %s" % (m[p][0], p))
    sys.exit(0 if hit else 1)
if a[:1] == ["-W"]:
    summ = {v[0]: v[1] for v in m.values()}
    for p in a[3:]:
        if p in summ:
            print("%s\t%s" % (p, summ[p]))
    sys.exit(0)
sys.exit(2)
'''


def build(base, home=None):
    """Write the stand-in files; returns (env, states)."""
    home = home or os.environ.get("HOME")
    os.makedirs(base, exist_ok=True)
    _w(os.path.join(base, "lib", "rsync.service"),
       "[Unit]\nDescription=fast remote file copy program daemon\n\n[Service]\nExecStart=/usr/bin/rsync --daemon\n\n"
       "[Install]\nWantedBy=multi-user.target\n")
    states = {"system": {"polkit": "allow", "units": system_units(base)},
              "user": {"polkit": "allow", "units": user_units(home)}}
    for k, st in states.items():
        _w(os.path.join(base, "%s.json" % k), json.dumps(st, indent=1))
    _w(os.path.join(base, "apps.toml"), APPS_TOML)
    _w(os.path.join(base, "dpkg.json"), json.dumps(PACKAGES))
    _w(os.path.join(base, "bin", "dpkg-query"), DPKG, 0o755)
    env = {"NFUA_SERVICES_SYSTEM_ADDRESS": "unix:path=" + os.path.join(base, "system.sock"),
           "NFUA_SERVICES_USER_ADDRESS": "unix:path=" + os.path.join(base, "user.sock"),
           "NFUA_SERVICES_APPS_TOML": os.path.join(base, "apps.toml"),
           "NFUA_SERVICES_DPKG_QUERY": os.path.join(base, "bin", "dpkg-query"),
           "NFUA_SERVICES_FAKE_DPKG": os.path.join(base, "dpkg.json"),
           "NFUA_SERVICES_CALLS": os.path.join(base, "calls.jsonl"),
           "NFUA_SERVICES_ETC": os.path.join(base, "etc"),
           "NFUA_SERVICES_XFPM": "absent"}
    return env, states


def start(base, home=None):
    env, _ = build(base, home)
    home = home or os.environ.get("HOME")
    extra = {"system": ["--etc", env["NFUA_SERVICES_ETC"], "--dropins",
                        os.path.join(env["NFUA_SERVICES_ETC"], "systemd", "system"),
                        "--dropins-as", "/etc/systemd/system"],
             "user": ["--dropins", os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"),
                                                "systemd", "user")]}
    procs = []
    for k in ("system", "user"):
        sock = os.path.join(base, "%s.sock" % k)
        if os.path.exists(sock):
            os.unlink(sock)
        p = subprocess.Popen([sys.executable, FAKE, env["NFUA_SERVICES_%s_ADDRESS" % k.upper()],
                              os.path.join(base, "%s.json" % k), env["NFUA_SERVICES_CALLS"], "--scope", k] + extra[k],
                             stdout=subprocess.PIPE, stderr=open(os.path.join(base, "fake-%s.log" % k), "a"),
                             start_new_session=True)
        line = p.stdout.readline().decode().strip()
        if line != "ready":
            raise RuntimeError("stand-in %s manager did not start: %r" % (k, line))
        procs.append(p)
    with open(os.path.join(base, "fake.pids"), "w") as f:
        f.write(" ".join(str(p.pid) for p in procs))
    return env, procs


def stop(procs):
    for p in procs:
        try:
            os.kill(p.pid, signal.SIGTERM)
            p.wait(timeout=5)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass


def calls(env=None):
    """Every call the stand-ins received (list of dicts)."""
    path = (env or os.environ)["NFUA_SERVICES_CALLS"]
    try:
        with open(path) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


WRITES = ("StartUnit", "StopUnit", "RestartUnit", "FreezeUnit", "ThawUnit", "EnableUnitFiles", "DisableUnitFiles",
          "MaskUnitFiles", "UnmaskUnitFiles", "Reload", "StartTransientUnit", "ResetFailedUnit")


def writes(env=None):
    return [c for c in calls(env) if c["method"] in WRITES]


def control(scope, method, *args, env=None):
    """Call the stand-in's test interface (SetPolkit / Set / Dump)."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    e = env or os.environ
    c = Gio.DBusConnection.new_for_address_sync(e["NFUA_SERVICES_%s_ADDRESS" % scope.upper()],
                                                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT, None, None)
    sig = "(" + "s" * len(args) + ")" if args else None
    r = c.call_sync(None, "/org/freedesktop/systemd1", "org.nfuaservices.Fake", method,
                    GLib.Variant(sig, args) if sig else None, None, 0, 5000, None)
    c.close_sync(None)
    out = r.unpack() if r is not None else ()
    return json.loads(out[0]) if method == "Dump" else None


if __name__ == "__main__":                      # bash tests: eval "$(python3 tests/fixture.py BASE)"
    env, procs = start(sys.argv[1])
    for k, v in env.items():
        print("export %s=%s" % (k, json.dumps(v)))
    print("export NFUA_SERVICES_FAKE_PIDS=%s" % json.dumps(" ".join(str(p.pid) for p in procs)))
    sys.stdout.flush()
    os._exit(0)
