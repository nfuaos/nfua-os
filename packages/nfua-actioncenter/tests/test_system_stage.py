#!/usr/bin/env python3
"""The package's staged install (M3 wave 1, contract K1): `install.py --system --destdir DIR`
into a fresh folder with a fresh HOME (nfua_common.testing.stage), the layout lint, the client
built with the INSTALLED run.py baked in, the session-only autostart entry, the D-Bus activation
file, the icons, nothing of the repo-only parts; plain `install.py` changes nothing and points at
install.sh (the development PC's user install, unchanged)."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(REPO), "nfua-common")):
    if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
        sys.path.insert(0, d)
        break
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-actioncenter"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
t = Checks("system stage")

run = stage.run(os.path.join(REPO, "install.py"))
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/notifications-activate",
        "/usr/share/dbus-1/services/org.freedesktop.Notifications.service"]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="amd64", must=must, autostart=[APP])
staged = set(run.staged)


def read(p, mode="r"):
    with open(run.dest + p, mode) as f:
        return f.read()


def keys(p, section="[Desktop Entry]"):
    out, inside = {}, False
    for line in read(p).splitlines():
        if line.startswith("["):
            inside = line.strip() == section
        elif inside and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


if run.rc == 0:
    client = read("/usr/bin/" + APP, "rb")
    t.ok(client[:4] == b"\x7fELF", "the command is the compiled client (ELF)")
    t.ok((LIB + "/run.py").encode() in client, "the client has the installed run.py baked in")
    t.ok(REPO.encode() not in client and os.path.realpath(REPO).encode() not in client,
         "the client names no checkout folder")
    t.eq(rep["elf"], ["/usr/bin/" + APP], "the client is the only ELF file (the repo's prebuilt `client` is not shipped)")
    a = keys("/etc/xdg/xdg-nfua/autostart/%s.desktop" % APP)
    t.eq(a.get("Exec"), "/usr/bin/python3 %s/run.py --daemon" % LIB, "autostart starts the installed daemon", a)
    t.eq((a.get("OnlyShowIn"), a.get("NoDisplay"), a.get("StartupNotify")), ("XFCE;", "true", "false"),
         "autostart keys of the NFUA session folder", a)
    m = keys("/usr/share/applications/%s.desktop" % APP)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("NoDisplay")), (APP, APP, "true"), "menu entry = the app's identity", m)
    s = keys("/usr/share/dbus-1/services/org.freedesktop.Notifications.service", "[D-BUS Service]")
    t.eq(s, {"Name": "org.freedesktop.Notifications", "Exec": LIB + "/notifications-activate"},
         "D-Bus activation of the notification server runs the installed activation script", s)
    t.ok(os.access(run.dest + LIB + "/notifications-activate", os.X_OK), "the activation script is executable")
    for z in SIZES:
        with open(os.path.join(REPO, "icons", "app", "app-actioncenter_%d.png" % z), "rb") as f:
            src = f.read()
        if read("/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") != src:
            t.ok(False, "icon %d px is the carried PNG byte for byte" % z)
            break
    else:
        t.ok(True, "every icon size is the carried PNG byte for byte")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and
                 p[len(LIB) + 1:].split("/")[0] in ("backup", "shots", "xfce", "client", "client.c", "install.sh",
                                                    "install.py", ".git", "packaging", "tests")]
    t.eq(repo_only, [], "no repo-only part is staged (backups, shots, the old panel plugin, the prebuilt client, installers)")
    t.eq([p for p in staged if p.startswith(("/etc/xdg/autostart/", "/usr/share/dbus-1/system"))], [],
         "nothing in the plain autostart folder or on the system bus")
run.cleanup()

# plain install.py: no user install of its own; install.sh (this PC's path) is not run
home = tempfile.mkdtemp(prefix="ac-plain-home-", dir=os.environ.get("XDG_CACHE_HOME") or None)
env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "XDG_CONFIG_HOME": home + "/.config",
       "XDG_DATA_HOME": home + "/.local/share", "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
for argv in ([], ["--undo"], ["--status"]):
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(REPO, "install.py")] + argv, env=env,
                       capture_output=True, text=True, timeout=60)
    t.ok(r.returncode == 2 and "install.sh" in r.stderr, "install.py %s: exit 2, points at install.sh"
         % (" ".join(argv) or "(no argument)"), (r.returncode, r.stderr[-200:]))
t.eq(sorted(os.listdir(home)), [], "plain install.py wrote nothing into the fake HOME")
os.rmdir(home)
with open(os.path.join(REPO, "install.sh")) as f:
    sh = f.read()
t.ok("--system" not in sh and "install.py" not in sh, "install.sh (the user install) has no packaging path")
sys.exit(t.finish())
