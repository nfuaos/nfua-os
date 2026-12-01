#!/usr/bin/env python3
"""The move to the new names, in a throwaway HOME (run through tests/all.sh):

- wire.migrate() copies the former settings file and history folder once (the old ones stay,
  the settings file is renamed to clipboard.json inside ~/.config/nfua/clipboard), a second run
  changes nothing, a changed new copy is never overwritten;
- the socket / env names: the new ones first, the former variable still read;
- install.py: launcher built, the former command a link, menu entry / autostart / icons written, the
  former hand-made menu + autostart entries retired; --undo puts every one of them back."""
import json
import os
import pwd
import subprocess
import sys

HOME = os.environ.get("HOME", "")
if not HOME or os.path.realpath(HOME) == os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir):
    sys.exit("refusing: run through tests/all.sh (sandbox HOME)")
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402

if not wire.old_names():
    _apps_dir = os.path.join(HOME, "legacy-apps")
    os.makedirs(os.path.join(_apps_dir, "nfua-shell"), exist_ok=True)
    with open(os.path.join(_apps_dir, "nfua-shell", "legacy-names.txt"), "w") as _f:
        _f.write("command nfua-clipboard legacyclipboard\nfolder nfua-clipboard legacyclipboard\n")
    os.environ["NFUA_APPS_DIR"] = _apps_dir

OLD = wire.old_names()[0]
OLD_ENV_LOG = OLD.upper() + "_LOG"

fails = 0


def check(name, ok, info=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + str(info)))
    fails += 0 if ok else 1


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def r(path):
    with open(path) as f:
        return f.read()


cfg, data = os.environ["XDG_CONFIG_HOME"], os.environ["XDG_DATA_HOME"]
w(os.path.join(cfg, OLD + ".json"), '{"position": "mouse"}')
w(os.path.join(data, OLD, "index.json"), '{"version": 1, "items": []}')
w(os.path.join(data, OLD, "data", "f0"), "pinned text")

res = wire.migrate()
check("migrate: both copied", res and res["config"]["done"] and res["data"]["done"], res)
check("migrate: settings renamed to clipboard.json", r(wire.config_file()) == '{"position": "mouse"}')
check("migrate: history copied", r(os.path.join(wire.data_dir(), "data", "f0")) == "pinned text")
check("migrate: old file and folder stay", os.path.isfile(os.path.join(cfg, OLD + ".json"))
      and os.path.isdir(os.path.join(data, OLD)))
w(wire.config_file(), '{"position": "tray"}')
check("migrate: second run does nothing", wire.migrate() is None and r(wire.config_file()) == '{"position": "tray"}')
import settings  # noqa: E402
check("settings.path is the new file", settings.path() == wire.config_file())
import store  # noqa: E402
check("store.default_dir is the new folder", store.default_dir() == os.path.join(data, "nfua", "clipboard"))

# the folder exists (install.py made it first) but the settings file is not in it
import shutil  # noqa: E402
shutil.rmtree(os.path.dirname(wire.config_file()))
os.makedirs(os.path.dirname(wire.config_file()))
w(os.path.join(cfg, OLD + ".json"), '{"position": "window"}')
res = wire.migrate()
check("migrate: file copied into an existing, empty folder", r(wire.config_file()) == '{"position": "window"}', res)
w(wire.config_file(), '{"position": "screen"}')
check("migrate: an existing new file is never overwritten", wire.migrate() is None and r(wire.config_file()) == '{"position": "screen"}')

check("socket: new name", os.path.basename(wire.socket_path()) == "nfua-clipboard-%d.sock" % os.getuid(), wire.socket_path())
check("socket: former name known", os.path.basename(wire.old_socket_path() or "") == "%s-%d.sock" % (OLD, os.getuid()))
os.environ[OLD_ENV_LOG] = "/x/old.log"
check("env: former variable still read", wire.log_file() == "/x/old.log")
os.environ["NFUA_CLIPBOARD_LOG"] = "/x/new.log"
check("env: new variable first", wire.log_file() == "/x/new.log")
del os.environ[OLD_ENV_LOG], os.environ["NFUA_CLIPBOARD_LOG"]

# ---------------------------------------------------------------- install.py
bindir = os.path.join(HOME, ".local", "bin")
app = os.path.join(data, "applications")
auto = os.path.join(cfg, "autostart")
os.makedirs(bindir, exist_ok=True)
w(os.path.join(bindir, OLD), "old launcher")
w(os.path.join(app, "net.local.%s.desktop" % OLD), "[Desktop Entry]\nName=old\n")
w(os.path.join(auto, OLD + ".desktop"), "[Desktop Entry]\nName=old autostart\n")
# a stand-in xfconf-query over a file (the real channel is never touched)
fake = os.path.join(HOME, "fakebin")
store_f = os.path.join(HOME, "xfconf.json")
os.makedirs(fake)
w(os.path.join(fake, "xfconf-query"), """#!/usr/bin/env python3
import json, os, sys
f = os.environ["FAKE_XFCONF"]
d = json.load(open(f)) if os.path.exists(f) else {}
a = sys.argv[1:]
prop = a[a.index("-p") + 1]
if "-r" in a:
    d.pop(prop, None)
elif "-s" in a:
    d[prop] = a[a.index("-s") + 1]
else:
    if prop not in d:
        sys.exit(1)
    print(d[prop])
json.dump(d, open(f, "w"))
""")
os.chmod(os.path.join(fake, "xfconf-query"), 0o755)
OLDCMD = os.path.join(bindir, OLD)
w(store_f, json.dumps({"/commands/custom/Insert": OLDCMD, "/commands/custom/<Super>v": OLDCMD,
                       "/commands/custom/<Super>period": OLDCMD + " --emoji"}))
env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME, FAKE_XFCONF=store_f, PATH=fake + os.pathsep + os.environ["PATH"])
inst = [sys.executable, os.path.join(ROOT, "install.py")]
p = subprocess.run(inst, env=env, capture_output=True, text=True)
check("install: exit 0", p.returncode == 0, p.stderr[-300:])
check("install: launcher built", os.access(os.path.join(bindir, "nfua-clipboard"), os.X_OK))
check("install: a former command still there is left alone", r(os.path.join(bindir, OLD)) == "old launcher")
check("install: menu entry + autostart + icon", all(os.path.isfile(x) for x in (
    os.path.join(app, "nfua-clipboard.desktop"), os.path.join(auto, "nfua-clipboard.desktop"),
    os.path.join(data, "icons", "hicolor", "48x48", "apps", "nfua-clipboard.png"),
    os.path.join(data, "icons", "hicolor", "48x48@2", "apps", "nfua-clipboard.png"))))
check("install: autostart runs this folder's daemon", "run.py --daemon" in r(os.path.join(auto, "nfua-clipboard.desktop")))
check("install: former entries retired", not os.path.lexists(os.path.join(app, "net.local.%s.desktop" % OLD))
      and not os.path.lexists(os.path.join(auto, OLD + ".desktop")))
xf = json.load(open(store_f))
NEW = os.path.join(bindir, "nfua-clipboard")
check("install: Insert and <Super>v call nfua-clipboard", xf.get("/commands/custom/Insert") == NEW
      and xf.get("/commands/custom/<Super>v") == NEW, xf)
check("install: a bound emoji key follows, an unbound one stays unbound",
      xf.get("/commands/custom/<Super>period") == NEW + " --emoji" and "/commands/custom/<Super>semicolon" not in xf, xf)
p = subprocess.run(inst, env=env, capture_output=True, text=True)
check("install: runs again over itself", p.returncode == 0, p.stderr[-300:])
p = subprocess.run(inst + ["--undo"], env=env, capture_output=True, text=True)
check("undo: exit 0", p.returncode == 0, p.stderr[-300:])
xf = json.load(open(store_f))
check("undo: the shortcuts call the former command again", xf.get("/commands/custom/Insert") == OLDCMD
      and xf.get("/commands/custom/<Super>v") == OLDCMD and xf.get("/commands/custom/<Super>period") == OLDCMD + " --emoji", xf)
check("undo: former launcher back", r(os.path.join(bindir, OLD)) == "old launcher"
      and not os.path.lexists(os.path.join(bindir, "nfua-clipboard")))
check("undo: former entries back", "old autostart" in r(os.path.join(auto, OLD + ".desktop"))
      and "name=old" in r(os.path.join(app, "net.local.%s.desktop" % OLD)).lower())
check("undo: new files gone", not any(os.path.lexists(x) for x in (
    os.path.join(app, "nfua-clipboard.desktop"), os.path.join(auto, "nfua-clipboard.desktop"),
    os.path.join(data, "icons", "hicolor", "48x48", "apps", "nfua-clipboard.png"))))
os.unlink(os.path.join(bindir, OLD))
p = subprocess.run(inst, env=env, capture_output=True, text=True)
check("install: the former command is not brought back", p.returncode == 0 and not os.path.lexists(os.path.join(bindir, OLD)), p.stderr[-200:])
p = subprocess.run(inst + ["--status"], env=env, capture_output=True, text=True)
check("status: the former command is not listed", p.returncode == 0 and (".local/bin/" + OLD) not in p.stdout, p.stdout[-300:])
print("migrate: %s" % ("FAIL %d" % fails if fails else "all passed"))
sys.exit(1 if fails else 0)
