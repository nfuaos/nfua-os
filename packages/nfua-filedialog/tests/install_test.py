#!/usr/bin/env python3
"""install.py in a throwaway HOME only (fence on): files, the merged portals.conf, an existing
user file kept and put back by --undo, idempotent second install, the sign-in block in
~/.xsessionrc (added once, the user's lines kept, backed up, taken out by --undo), the switch-over
from the old names (an install made under the old names is taken over: its settings folder copied
and renamed, its records adopted, its old-name files MOVED to the backup folder and never written
again (H-29), --undo back to before), the settings copy at the app's start (and none from a Claude
session), the real home untouched."""
import json, os, pwd, subprocess, sys
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import fdwire                                         # noqa: E402  (library path)
fdwire.setup()
from nfua_common.testing import offscreen           # noqa: E402
TMP = offscreen.setup(app="nfua-filedialog", sandbox=True)
from nfua_common import automation, installer, paths  # noqa: E402
from nfua_common.testing.check import Checks         # noqa: E402

t = Checks("nfua-filedialog install")
HOME = os.path.expanduser("~")
REAL = pwd.getpwuid(os.getuid()).pw_dir
t.ok(HOME != REAL and os.environ.get("XDG_CONFIG_HOME", "").startswith(HOME), "throwaway HOME and XDG folders", HOME)
real_conf = os.path.join(REAL, ".config", "xdg-desktop-portal")
real_before = sorted(os.listdir(real_conf)) if os.path.isdir(real_conf) else None
real_cfg = os.path.join(REAL, ".config")
real_cfg_before = sorted(n for n in os.listdir(real_cfg) if "filedialog" in n)
real_xrc = os.path.join(REAL, ".xsessionrc")
real_xrc_before = open(real_xrc, "rb").read() if os.path.exists(real_xrc) else None
sysdir = os.path.join(HOME, "sys-portals")
os.makedirs(sysdir)
SYSTEXT = "[preferred]\ndefault=gtk;\norg.freedesktop.impl.portal.Secret=gnome-keyring;gtk;\norg.freedesktop.impl.portal.Settings=xapp;gtk;\n"
open(os.path.join(sysdir, "xfce-portals.conf"), "w").write(SYSTEXT)
env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
env.update(NFUA_FILEDIALOG_SYSTEM_PORTALS=sysdir, NFUA_COMMON_INSTALL_FENCE=HOME, XDG_CURRENT_DESKTOP="XFCE")


def inst(*a):
    return subprocess.run([sys.executable, os.path.join(HERE, "install.py")] + list(a), env=env,
                          capture_output=True, text=True, timeout=60)


CFG = os.environ["XDG_CONFIG_HOME"]
CONF = os.path.join(CFG, "xdg-desktop-portal", "xfce-portals.conf")
DATA = os.environ["XDG_DATA_HOME"]
BIN = os.path.join(HOME, ".local", "bin")
NEW = {"portal": os.path.join(DATA, "xdg-desktop-portal", "portals", "nfua.portal"),
       "activation": os.path.join(DATA, "dbus-1", "services", "org.freedesktop.impl.portal.desktop.nfua.service"),
       "unit": os.path.join(CFG, "systemd", "user", "nfua-filedialog.service"),
       "entry": os.path.join(DATA, "applications", "nfua-filedialog.desktop"),
       "bin": os.path.join(BIN, "nfua-filedialog"),
       "signin": os.path.join(BIN, "nfua-filedialog-signin")}
OLD = {"portal": os.path.join(DATA, "xdg-desktop-portal", "portals", "win10.portal"),
       "activation": os.path.join(DATA, "dbus-1", "services", "org.freedesktop.impl.portal.desktop.win10.service"),
       "unit": os.path.join(CFG, "systemd", "user", "win10filedialog.service"),
       "bin": os.path.join(BIN, "win10filedialog")}
OLD_ENTRY = os.path.join(DATA, "applications", "win10filedialog.desktop")
LINE = "org.freedesktop.impl.portal.FileChooser=nfua;gtk;"
OLDS = list(OLD.values())                              # H-29: never written; an earlier install's are moved away
ALL = list(NEW.values()) + [CONF]
XRC = os.path.join(HOME, ".xsessionrc")
XRC_BEGIN = "# >>> nfua-filedialog: a fresh desktop portal at every sign-in (install.py --undo removes this block)"
RETIRED_ROOT = paths.state_dir("filedialog", "retired-old-names")
NEWCFG = os.path.join(CFG, "nfua", "filedialog")
OLDCFG = os.path.join(CFG, "win10filedialog")


def lexists(paths):
    return [p for p in paths if os.path.lexists(p)]


# ------------------------------------------------------------------ 1. a fresh install
r = inst()
t.eq(r.returncode, 0, "install exit 0", r.stderr[-400:])
t.ok("skipped (test)" in r.stdout, "no systemd call in a test", r.stdout)
t.ok(all(os.path.lexists(f) for f in ALL), "every file written", [f for f in ALL if not os.path.lexists(f)])
t.eq(lexists(OLDS), [], "H-29: no file under an old name (portal id win10, its bus name, old unit, old command)")
t.ok(not os.path.lexists(OLD_ENTRY), "no old hidden .desktop entry", OLD_ENTRY)
conf = open(CONF).read()
t.ok(LINE in conf and conf.count("FileChooser=") == 1 and "win10" not in conf,
     "H-29: FileChooser line: nfua first, GTK as the fallback, no old id", conf)
t.ok("Secret=gnome-keyring;gtk;" in conf and "default=gtk;" in conf and "Settings=xapp;gtk;" in conf,
     "the system's lines are repeated (a user file replaces the system one)", conf)
t.ok(conf.startswith("# nfua-filedialog install.py:"), "the mark line has the new name", conf[:80])
entry = open(NEW["entry"]).read()
t.ok("Comment=Open / Save As / Select Folder dialog\n" in entry and "Windows" not in entry and "win10" not in entry,
     "menu entry: plain comment, no old name", entry)
t.ok("StartupWMClass=nfua-filedialog\n" in entry and "Icon=nfua-explorer\n" in entry, "menu entry: new window class + icon", entry)
bus = "org.freedesktop.impl.portal.desktop.nfua"
portal = open(NEW["portal"]).read()
t.ok("DBusName=%s\n" % bus in portal and "Interfaces=org.freedesktop.impl.portal.FileChooser;" in portal, ".portal file", portal)
svc = open(NEW["activation"]).read()
t.ok("Name=%s\n" % bus in svc and "SystemdService=nfua-filedialog.service" in svc and HERE + "/run.py --serve" in svc,
     "D-Bus activation file starts the unit", svc)
t.ok(os.access(NEW["signin"], os.X_OK) and HERE + "/signin.sh" in open(NEW["signin"]).read(),
     "launcher nfua-filedialog-signin runs this signin.sh")
xrc = open(XRC).read() if os.path.exists(XRC) else ""
t.ok(xrc.count(XRC_BEGIN) == 1 and '"$HOME/.local/bin/nfua-filedialog-signin"' in xrc and xrc.endswith("# <<< nfua-filedialog\n"),
     "~/.xsessionrc made with the sign-in block (there was none)", xrc)
unit = open(NEW["unit"]).read()
t.ok("Type=dbus" in unit and "BusName=org.freedesktop.impl.portal.desktop.nfua\n" in unit, "user unit", unit)
t.ok(os.access(NEW["bin"], os.X_OK) and HERE + "/run.py" in open(NEW["bin"]).read(), "launcher nfua-filedialog runs this run.py")
r2 = inst()
t.eq((r2.returncode, open(CONF).read(), open(XRC).read()), (0, conf, xrc), "second install changes nothing (portals.conf, ~/.xsessionrc)")
st = json.loads(inst("--status").stdout)
t.eq((st["filechooser_line"], sorted(set(st["files"].values())), st["signin_block"]), (LINE, ["installed"], True), "--status")
t.eq((st["old_names_moved"], st["old_names_left"]), ({}, {}), "--status: no old name moved or left on a fresh install")
t.ok(os.path.isfile(os.path.join(NEWCFG, "install-state.json")) and not os.path.lexists(OLDCFG),
     "install records in ~/.config/nfua/filedialog, no old folder made", os.listdir(CFG))
r = inst("--undo")
t.eq(r.returncode, 0, "undo exit 0", r.stderr[-300:])
t.eq(lexists(ALL + [XRC]), [], "undo removes every file (~/.xsessionrc too: it held only our block)")

# ------------------------------------------------------------------ 1b. ~/.xsessionrc of the user's own
OWN_XRC = "# mine\nexport FOO=1\n[ -x x ] && x || true"           # no final newline on purpose
open(XRC, "w").write(OWN_XRC)
os.chmod(XRC, 0o640)
r = inst()
xrc = open(XRC).read()
t.ok(r.returncode == 0 and xrc.startswith(OWN_XRC + "\n" + XRC_BEGIN + "\n") and xrc.count(XRC_BEGIN) == 1,
     "own ~/.xsessionrc: every line kept, the block added at the end", xrc)
t.eq(os.stat(XRC).st_mode & 0o777, 0o640, "own ~/.xsessionrc keeps its mode")
st = json.loads(inst("--status").stdout)
bk = (st.get("xsessionrc") or {}).get("backup")
t.ok(bk and os.path.isfile(bk) and open(bk).read() == OWN_XRC, "own ~/.xsessionrc backed up before the change", st.get("xsessionrc"))
open(XRC, "a").write("export LATER=2\n")                 # the user edits it after the install
t.eq(inst().returncode, 0, "install again after the user's edit")
xrc = open(XRC).read()
t.ok(xrc.count(XRC_BEGIN) == 1 and "export LATER=2\n" in xrc and xrc.endswith("# <<< nfua-filedialog\n"),
     "still one block (moved to the end), the user's later line kept", xrc)
inst("--undo")
t.eq(open(XRC).read(), OWN_XRC + "\nexport LATER=2\n", "undo takes only the block out (the later edit stays)")
os.unlink(XRC)

# ------------------------------------------------------------------ 2. a user file of their own
os.makedirs(os.path.dirname(CONF), exist_ok=True)
OWN = "[preferred]\ndefault=gtk;\norg.freedesktop.impl.portal.FileChooser=kde;\norg.freedesktop.impl.portal.Screenshot=mine;\n"
open(CONF, "w").write(OWN)
r = inst()
conf = open(CONF).read()
t.ok(LINE in conf and "FileChooser=kde" not in conf and "Screenshot=mine;" in conf
     and "Secret=" not in conf, "an own file: its lines kept, FileChooser replaced", conf)
inst("--undo")
t.eq(open(CONF).read(), OWN, "undo puts the own file back byte for byte")
os.unlink(CONF)

# ------------------------------------------------------------------ 3. over the live state of the old names
# what the old install.py wrote (the same library's Installer, under the old app name and folder)
OLD_RUN = "/home/x/Claude/win10filedialog/run.py"
OLD_SERVE = "/usr/bin/python3 %s --serve" % OLD_RUN
OLD_CONF = ("# win10filedialog install.py: the system preferences plus the FileChooser line (install.py --undo puts back what was here)\n"
            + SYSTEXT + "org.freedesktop.impl.portal.FileChooser=win10;gtk;\n")
old = installer.Installer("win10filedialog", state_file=os.path.join(OLDCFG, "install-state.json"), quiet=True, fence=HOME)
old.launcher("win10filedialog", ["/usr/bin/python3", OLD_RUN])
old.desktop_entry("win10filedialog", Name="File dialog", Exec=OLD_SERVE, NoDisplay="true", StartupWMClass="win10filedialog")
old.write(OLD["portal"], "[portal]\nDBusName=org.freedesktop.impl.portal.desktop.win10\nInterfaces=org.freedesktop.impl.portal.FileChooser;\n")
old.write(OLD["activation"], "[D-BUS Service]\nName=org.freedesktop.impl.portal.desktop.win10\nExec=%s\n"
          "SystemdService=win10filedialog.service\n" % OLD_SERVE)
old.write(OLD["unit"], "[Service]\nType=dbus\nBusName=org.freedesktop.impl.portal.desktop.win10\nExecStart=%s\n" % OLD_SERVE)
old.write(CONF, OLD_CONF)
old.finish()
SETTINGS = {"view": "large", "last_folder": {"gedit": "/tmp"}, "idle_minutes": 7}
json.dump(SETTINGS, open(os.path.join(OLDCFG, "config.json"), "w"))
old_files = sorted(old.state["files"])
r = inst()
t.eq(r.returncode, 0, "install over the old names: exit 0", (r.stdout[-300:], r.stderr[-400:]))
t.eq(json.load(open(os.path.join(NEWCFG, "config.json"))), SETTINGS, "settings copied to ~/.config/nfua/filedialog")
moved = [n for n in os.listdir(CFG) if n.startswith("win10filedialog.migrated-")]
t.ok(not os.path.lexists(OLDCFG) and len(moved) == 1, "old settings folder renamed to win10filedialog.migrated-<date>", os.listdir(CFG))
t.ok(moved and os.path.isfile(os.path.join(CFG, moved[0], "config.json")), "the renamed old folder still has its settings")
t.ok(not os.path.lexists(OLD_ENTRY), "the old hidden .desktop entry is removed")
t.ok(all(os.path.lexists(f) for f in ALL), "every new file present", [f for f in ALL if not os.path.lexists(f)])
t.eq(lexists(OLDS), [], "H-29: the old install's files under old names are gone from their places")
moved_dirs = os.listdir(RETIRED_ROOT) if os.path.isdir(RETIRED_ROOT) else []
bdir = os.path.join(RETIRED_ROOT, moved_dirs[0]) if len(moved_dirs) == 1 else ""


def backup_of(path):
    return os.path.join(bdir, os.path.relpath(path, HOME))


t.ok(bdir and OLD_RUN in open(backup_of(OLD["bin"])).read() and OLD_SERVE in open(backup_of(OLD["unit"])).read()
     and "DBusName=org.freedesktop.impl.portal.desktop.win10" in open(backup_of(OLD["portal"])).read()
     and "Name=org.freedesktop.impl.portal.desktop.win10" in open(backup_of(OLD["activation"])).read(),
     "H-29: ... moved (not deleted) to ~/.local/state/nfua/filedialog/retired-old-names/<time>/, contents kept",
     (moved_dirs, os.listdir(bdir) if bdir else None))
conf = open(CONF).read()
t.ok(LINE in conf and conf.count("install.py:") == 1 and "# win10filedialog" not in conf and conf.count("FileChooser=") == 1,
     "portals.conf: one mark, one FileChooser line", conf)
st = json.loads(inst("--status").stdout)
t.eq(sorted(set(st["files"].values())), ["installed"], "--status: everything installed", st["files"])
t.ok(set(old_files) - {OLD_ENTRY} - set(OLDS) <= set(st["files"]) and CONF in old_files,
     "old install records adopted (the moved old-name files' records dropped)", sorted(st["files"]))
t.ok(st.get("settings_renamed") and st["settings_renamed"]["from"] == OLDCFG, "--status says where the old folder went", st.get("settings_renamed"))
t.eq((sorted(st["old_names_moved"]), st["old_names_left"]), (sorted(OLDS), {}), "--status: the moved old names, none left",
     (st.get("old_names_moved"), st.get("old_names_left")))
t.ok(not set(OLDS) & set(json.load(open(os.path.join(NEWCFG, "install-state.json")))["files"]), "records of the moved old files dropped")
t.eq((inst().returncode, lexists(OLDS), os.listdir(RETIRED_ROOT)), (0, [], moved_dirs), "a third install writes no old name and moves nothing more")
# an old-name file no install of ours wrote (or one the user changed) is left alone and reported
open(OLD["portal"], "w").write("[portal]\nDBusName=org.example.Mine\nInterfaces=org.freedesktop.impl.portal.FileChooser;\n")
t.eq(inst().returncode, 0, "install with a foreign old-name file there")
st = json.loads(inst("--status").stdout)
t.ok(os.path.isfile(OLD["portal"]) and "org.example.Mine" in open(OLD["portal"]).read()
     and st["old_names_left"].get(OLD["portal"]) == "not written by this installer", "a foreign old-name file is left alone and listed",
     st["old_names_left"])
os.unlink(OLD["portal"])
r = inst("--undo")
t.eq(r.returncode, 0, "undo exit 0", (r.stdout[-300:], r.stderr[-400:]))
t.eq(lexists(ALL + OLDS + [OLD_ENTRY, XRC]), [], "undo: every file back to before the first (old) install")
t.ok(bdir and os.path.isfile(backup_of(OLD["portal"])), "undo leaves the moved old files in their backup folder")
t.ok(os.path.isfile(os.path.join(OLDCFG, "config.json")) and not [n for n in os.listdir(CFG) if ".migrated-" in n],
     "undo: the old settings folder is back under its name", os.listdir(CFG))

# ------------------------------------------------------------------ 4. the settings copy at the app's start
import shutil                                         # noqa: E402
shutil.rmtree(NEWCFG)
code = "import sys; sys.path.insert(0, %r); import fdwire; fdwire.setup(); print(fdwire.config_file())" % HERE
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    r = subprocess.run([sys.executable, "-c", code], env=dict(env, **{marker: "1"}), capture_output=True, text=True, timeout=30)
    t.eq((r.stdout.strip(), os.path.lexists(NEWCFG)), (os.path.join(OLDCFG, "config.json"), False),
         "agent session (%s) reads the old file and copies nothing" % marker, r.stderr[-300:])
    r_try = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--try", "open"],
                           env=dict(env, **{marker: "1"}), capture_output=True, text=True, timeout=30)
    t.ok(r_try.returncode == 1 and "automation session" in r_try.stderr,
         "--try open refused under %s with automation label" % marker, r_try.stderr)
r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
t.eq(r.stdout.strip(), os.path.join(NEWCFG, "config.json"), "the app's start: the new file", r.stderr[-300:])
t.eq(json.load(open(os.path.join(NEWCFG, "config.json"))), SETTINGS, "the app's start copies the old settings once")
t.ok(os.path.isfile(os.path.join(OLDCFG, "config.json")), "the copy leaves the old folder alone")

# ------------------------------------------------------------------ 5. empty legacy (no legacy-names.txt) & library_dir() None
noleg_apps = os.path.join(HOME, "noleg-apps")
noleg_lib = os.path.join(noleg_apps, "nfua-common")
shutil.copytree(fdwire.LIB, noleg_lib, ignore=shutil.ignore_patterns("__pycache__", ".git", "tests"))
noleg_table = os.path.join(noleg_lib, "nfua_common", "data", "legacy-names.txt")
if os.path.exists(noleg_table):
    os.unlink(noleg_table)
noleg_home = os.path.join(HOME, "noleg-home")
os.makedirs(noleg_home)
noleg_env = {k: v for k, v in env.items() if not k.startswith(("XDG_", "NFUA_COMMON", "NFUA_APPS"))}
noleg_env.update(
    HOME=noleg_home,
    XDG_CONFIG_HOME=os.path.join(noleg_home, ".config"),
    XDG_DATA_HOME=os.path.join(noleg_home, ".local", "share"),
    XDG_CACHE_HOME=os.path.join(noleg_home, ".cache"),
    XDG_STATE_HOME=os.path.join(noleg_home, ".local", "state"),
    NFUA_COMMON=noleg_lib,
    NFUA_APPS_DIR=noleg_apps,
    NFUA_COMMON_INSTALL_FENCE=noleg_home,
)
noleg_probe = (
    "import json, sys; sys.path.insert(0, %r); import fdwire; fdwire.setup(); "
    "print(json.dumps({'old': [fdwire.OLD_APP, fdwire.OLD_PORTAL_ID, fdwire.OLD_BUS_NAME, fdwire.old_config_dir()], "
    "'mig': fdwire.migrate_config(), 'cfg': fdwire.config_file()}))" % HERE
)
rp = subprocess.run([sys.executable, "-c", noleg_probe], env=noleg_env, capture_output=True, text=True, timeout=30)
t.eq(rp.returncode, 0, "empty legacy fdwire probe exits 0", rp.stderr[-300:])
pd = json.loads(rp.stdout)
t.eq(pd["old"], [None, None, None, None], "empty legacy: all OLD_* and old_config_dir() are None")
t.eq(pd["mig"], {"done": False, "why": "no legacy name"}, "empty legacy: migrate_config() is a clean no-op")
want_cfg = os.path.join(noleg_home, ".config", "nfua", "filedialog", "config.json")
t.eq(pd["cfg"], want_cfg, "empty legacy: config_file() returns the new path")
rp_auto = subprocess.run([sys.executable, "-c", noleg_probe], env=dict(noleg_env, CLAUDECODE="1"),
                         capture_output=True, text=True, timeout=30)
t.ok(rp_auto.returncode == 0 and json.loads(rp_auto.stdout)["cfg"] == want_cfg,
     "empty legacy under automation marker: config_file() succeeds with no old folder", rp_auto.stderr[-300:])

r_ni = subprocess.run([sys.executable, os.path.join(HERE, "install.py")], env=noleg_env,
                      capture_output=True, text=True, timeout=60)
t.eq(r_ni.returncode, 0, "empty legacy: install.py exits 0", r_ni.stderr[-400:])
st_ni = json.loads(subprocess.run([sys.executable, os.path.join(HERE, "install.py"), "--status"],
                                  env=noleg_env, capture_output=True, text=True, timeout=30).stdout)
t.eq((st_ni["filechooser_line"], st_ni["old_names_moved"], st_ni["old_names_left"], st_ni["settings_renamed"], st_ni["signin_block"]),
     (LINE, {}, {}, None, True), "empty legacy: --status clean")
r_nu = subprocess.run([sys.executable, os.path.join(HERE, "install.py"), "--undo"], env=noleg_env,
                      capture_output=True, text=True, timeout=60)
t.eq(r_nu.returncode, 0, "empty legacy: install.py --undo exits 0", r_nu.stderr[-300:])
t.ok(not os.path.exists(os.path.join(noleg_home, ".xsessionrc")), "empty legacy: --undo removes .xsessionrc")

solo = os.path.join(HOME, "solo-fd")
os.makedirs(solo)
shutil.copy2(os.path.join(HERE, "fdwire.py"), os.path.join(solo, "fdwire.py"))
solo_env = {k: v for k, v in noleg_env.items() if k != "NFUA_COMMON"}
solo_code = ("import json, sys; sys.path.insert(0, %r); import fdwire; "
             "print(json.dumps([fdwire.library_dir(), fdwire.setup(), None in sys.path]))" % solo)
rs = subprocess.run([sys.executable, "-c", solo_code], env=solo_env, capture_output=True, text=True, timeout=30)
t.eq((rs.returncode, json.loads(rs.stdout)), (0, [None, None, False]),
     "fdwire.library_dir() returns None and leaves sys.path clean when no checkout exists", rs.stderr[-300:])

t.eq(sorted(os.listdir(real_conf)) if os.path.isdir(real_conf) else None, real_before, "the real ~/.config/xdg-desktop-portal untouched")
t.eq(sorted(n for n in os.listdir(real_cfg) if "filedialog" in n), real_cfg_before, "the real ~/.config file dialog folders untouched")
t.eq(open(real_xrc, "rb").read() if os.path.exists(real_xrc) else None, real_xrc_before, "the real ~/.xsessionrc untouched")
sys.exit(t.finish())
