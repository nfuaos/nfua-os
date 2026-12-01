#!/usr/bin/env python3
"""install.py over the live state of the move (old + new names), its re-run and its --undo, the
one-time settings copy, and a window started before the update (old socket). Sandbox HOME only
(run through tests/all.sh: nfua_hidden); the installer is fenced into it; the account's own
files are compared before and after."""
import glob
import json
import os
import pwd
import socket
import subprocess
import sys
import threading

HOME = os.environ.get("HOME", "")
REAL = pwd.getpwuid(os.getuid()).pw_dir
if not HOME or os.path.realpath(HOME) == os.path.realpath(REAL):
    sys.exit("refusing: run through tests/all.sh (sandbox HOME)")

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402
from nfua_common import instance, testing  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
testing.require_harness()

t = Checks("nfua-compmgmt install")
for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
    os.environ.pop(k, None)
env = dict(os.environ, NFUA_COMMON_INSTALL_FENCE=HOME)
OLD = "win10compmgmt"
NEW = "nfua-compmgmt"
BIN = os.path.join(HOME, ".local", "bin")
APPS = os.path.join(HOME, ".local", "share", "applications")
CFG = os.path.join(HOME, ".config")


def real_state():
    """The account's own files this app could touch (compared, never written)."""
    out = {}
    for p in (os.path.join(REAL, ".local", "bin", OLD), os.path.join(REAL, ".local", "bin", NEW),
              os.path.join(REAL, ".local", "share", "applications", OLD + ".desktop"),
              os.path.join(REAL, ".local", "share", "applications", NEW + ".desktop"),
              os.path.join(REAL, ".config", OLD), os.path.join(REAL, ".config", "nfua", "compmgmt")):
        try:
            st = os.lstat(p)
            out[p] = (st.st_mode, st.st_size, st.st_mtime_ns)
        except OSError:
            out[p] = None
    return out


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def run(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "install.py")] + list(args), env=env,
                          capture_output=True, text=True, timeout=120)


before_real = real_state()

# ---- the live state before this install: the old launcher, menu entry and settings folder
os.makedirs(BIN, exist_ok=True)
os.makedirs(APPS, exist_ok=True)
old_launcher = '#!/bin/sh\nexec /usr/bin/python3 "/somewhere/win10compmgmt/run.py" "$@"\n'
with open(os.path.join(BIN, OLD), "w") as f:
    f.write(old_launcher)
os.chmod(os.path.join(BIN, OLD), 0o755)
old_desktop = "[Desktop Entry]\nType=Application\nName=Computer Management\nExec=%s\n" % os.path.join(BIN, OLD)
with open(os.path.join(APPS, OLD + ".desktop"), "w") as f:
    f.write(old_desktop)
oldcfg = os.path.join(CFG, OLD)
os.makedirs(oldcfg)
with open(os.path.join(oldcfg, "settings.json"), "w") as f:
    json.dump({"theme": "dark", "statusbar": False}, f)
with open(os.path.join(oldcfg, "install-state.json"), "w") as f:
    json.dump({"files": {os.path.join(BIN, OLD): {"before": {"kind": "absent"}, "ours": "x"}}}, f)

t.ok(OLD in wire.old_names(), "the old name is known (shell table)", detail=wire.old_names())

# ---- install
r = run()
t.eq(r.returncode, 0, "install over the old + new state", detail=r.stderr[-400:])
t.ok(os.access(os.path.join(BIN, NEW), os.X_OK) and os.path.join(ROOT, "run.py") in read(os.path.join(BIN, NEW)),
     "~/.local/bin/nfua-compmgmt runs this folder's run.py")
d = read(os.path.join(APPS, NEW + ".desktop"))
t.ok("StartupWMClass=%s" % NEW in d and "Icon=%s" % NEW in d and "compmgmt.msc" in d,
     "nfua-compmgmt.desktop: window class, icon, keyword")
t.eq(read(os.path.join(BIN, OLD)) if not os.path.islink(os.path.join(BIN, OLD)) else "a link",
     old_launcher, "an old command that is there is left alone (not made a link, not removed)")
t.eq(read(os.path.join(APPS, OLD + ".desktop")), old_desktop, "an old menu entry that is there is left alone")
newcfg = os.path.join(CFG, "nfua", "compmgmt")
t.eq(json.loads(read(os.path.join(newcfg, "settings.json"))).get("statusbar"), False,
     "the settings were copied to ~/.config/nfua/compmgmt")
t.ok(not os.path.exists(os.path.join(newcfg, "install-state.json")) and
     os.path.exists(os.path.join(newcfg, "install-state.json.old-install")),
     "the old installer's record in the copy is set aside (not taken as ours)")
t.ok(os.path.isfile(os.path.join(newcfg, "install.json")), "our install record: install.json")
moved = glob.glob(oldcfg + ".migrated-*")
t.ok(not os.path.exists(oldcfg) and len(moved) == 1 and os.path.isfile(os.path.join(moved[0], "settings.json")),
     "the old settings folder is renamed <old>.migrated-<date>, not deleted", detail=moved)
t.ok(glob.glob(os.path.join(HOME, ".local", "share", "icons", "hicolor", "*", "apps", NEW + ".png")),
     "icons under the new name")

# ---- a re-run changes nothing that matters
r = run()
t.eq(r.returncode, 0, "install again", detail=r.stderr[-400:])
st = json.loads(run("--status").stdout)
t.eq(len(st["renamed"]), 1, "one rename record after two installs")
t.ok(st["files"] and all(v == "installed" for v in st["files"].values()), "--status: every file installed",
     detail=st["files"])
t.eq(st["kept_old"], {}, "--status: no old names kept")

# ---- run.py reads the migrated settings
g = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "statusbar"], env=env,
                   capture_output=True, text=True, timeout=60)
t.eq(g.stdout.strip(), "false", "run.py --get reads the new settings folder", detail=g.stderr[-300:])

# ---- a window started before the update still answers on its old socket
got = []
old_sock = instance.socket_path(OLD)
os.makedirs(os.path.dirname(old_sock), exist_ok=True)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
if os.path.lexists(old_sock):
    os.unlink(old_sock)
srv.bind(old_sock)
srv.listen(4)


def serve():
    while True:
        try:
            c, _ = srv.accept()
        except OSError:
            return
        line = c.makefile().readline().strip()
        got.append(line)
        c.sendall(b"OK\n")
        c.close()


threading.Thread(target=serve, daemon=True).start()
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "devmgmt.msc"], env=env, capture_output=True,
                   text=True, timeout=60)
t.ok(r.returncode == 0 and got == ["SELECT\tdevmgmt.msc"], "nfua-compmgmt hands a snap-in to the old window",
     detail=(r.returncode, got, r.stderr[-300:]))
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--quit"], env=env, capture_output=True,
                   text=True, timeout=60)
t.ok(r.returncode == 0 and got[-1:] == ["QUIT"], "--quit reaches the old window too", detail=got)
srv.close()
os.unlink(old_sock)

# ---- undo puts the old state back
r = run("--undo")
t.eq(r.returncode, 0, "--undo", detail=(r.stdout[-300:], r.stderr[-300:]))
t.eq(read(os.path.join(BIN, OLD)) if os.path.isfile(os.path.join(BIN, OLD)) and not os.path.islink(os.path.join(BIN, OLD))
     else None, old_launcher, "--undo: the old launcher is back as it was")
t.eq(read(os.path.join(APPS, OLD + ".desktop")), old_desktop, "--undo: the old menu entry is back as it was")
t.ok(not os.path.lexists(os.path.join(BIN, NEW)) and not os.path.lexists(os.path.join(APPS, NEW + ".desktop")),
     "--undo: the new launcher and menu entry are gone")
t.ok(os.path.isdir(oldcfg) and json.loads(read(os.path.join(oldcfg, "settings.json"))).get("statusbar") is False
     and not glob.glob(oldcfg + ".migrated-*"), "--undo: the old settings folder has its name back")
t.ok(not glob.glob(os.path.join(HOME, ".local", "share", "icons", "hicolor", "*", "apps", NEW + ".png")),
     "--undo: the new icons are gone")

# ---- and once more: install after an undo
r = run()
t.eq(r.returncode, 0, "install after --undo", detail=r.stderr[-300:])
t.ok(not os.path.islink(os.path.join(BIN, OLD)) and len(glob.glob(oldcfg + ".migrated-*")) == 1,
     "... no old command link, the old folder renamed again")
t.eq(run("--undo").returncode, 0, "... and --undo again")

# ---- the state after wave 1 + 2b: an earlier install made the old link (its record says so), the
# coordinator moved the link out; installing again must not bring it back, --status must not call
# it a problem, --undo still restores the state before the rename
os.unlink(os.path.join(BIN, OLD))
os.unlink(os.path.join(APPS, OLD + ".desktop"))
with open(os.path.join(BIN, OLD), "w") as f:
    f.write(old_launcher)
os.chmod(os.path.join(BIN, OLD), 0o755)
with open(os.path.join(APPS, OLD + ".desktop"), "w") as f:
    f.write(old_desktop)
t.eq(run().returncode, 0, "install (fresh)")
state_file = os.path.join(newcfg, "install.json")
rec = json.loads(read(state_file))
for path, kind in ((os.path.join(BIN, OLD), "link"), (os.path.join(APPS, OLD + ".desktop"), "desktop")):
    before = {"kind": "text", "text": read(path), "mode": 0o755 if kind == "link" else 0o644}
    if kind == "link":
        os.unlink(path)
        os.symlink(os.path.join(BIN, NEW), path)
        ours = "link:" + os.path.join(BIN, NEW)
    else:
        with open(path, "w") as f:
            f.write("[Desktop Entry]\nNoDisplay=true\n")
        import hashlib
        ours = hashlib.sha256(read(path).encode()).hexdigest()
    rec["files"][path] = {"before": before, "ours": ours}
with open(state_file, "w") as f:
    json.dump(rec, f)
# wave 2b: the coordinator moves the old link and the hidden entry out
os.unlink(os.path.join(BIN, OLD))
os.unlink(os.path.join(APPS, OLD + ".desktop"))
r = run()
t.eq(r.returncode, 0, "install over the wave-2b state", detail=r.stderr[-300:])
t.ok(not os.path.lexists(os.path.join(BIN, OLD)) and not os.path.lexists(os.path.join(APPS, OLD + ".desktop")),
     "the moved-out old command and menu entry are not made again")
st = json.loads(run("--status").stdout)
t.ok(all(v == "installed" for v in st["files"].values()) and not any(OLD in p for p in st["files"]),
     "--status: the missing old link is not reported as a problem of ours", detail=st["files"])
t.eq(sorted(os.path.basename(p) for p in st["old_names_earlier_install"]), [OLD, OLD + ".desktop"],
     "--status lists the earlier install's old-name records apart")
r = run("--undo")
t.eq(r.returncode, 0, "--undo after wave 2b", detail=r.stderr[-300:])
t.eq(read(os.path.join(BIN, OLD)) if os.path.isfile(os.path.join(BIN, OLD)) else None, old_launcher,
     "--undo still puts back the launcher from before the rename")
t.eq(read(os.path.join(APPS, OLD + ".desktop")) if os.path.isfile(os.path.join(APPS, OLD + ".desktop")) else None,
     old_desktop, "... and the menu entry from before the rename")

t.eq(real_state(), before_real, "the account's own files are untouched")
sys.exit(t.finish())
