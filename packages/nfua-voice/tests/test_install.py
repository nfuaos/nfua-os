"""install.py in a throwaway home (fenced): the new command, no old command created (an old link left alone,
a retired one from an older install not reported missing), the
one-time settings copy, a second install, --status and the exact --undo. The real home is never
written (checked at the end)."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from nfua_common import apps, restart  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("voice install")
REAL_BIN = os.path.join(restart.real_home(), ".local", "bin")


def real_state():
    out = {}
    for n in apps.names("nfua-voice", "command"):
        p = os.path.join(REAL_BIN, n)
        out[n] = os.readlink(p) if os.path.islink(p) else os.path.exists(p)
    return out


before_real = real_state()
OLDS = apps.names("nfua-voice", "command")[1:]
t.ok(OLDS, "the transition table knows the old command name", OLDS)
OLD = OLDS[0] if OLDS else "old-voice"

W = tempfile.mkdtemp(prefix="nfua-voice-install-")
HOME = os.path.join(W, "home")
CFG = os.path.join(HOME, ".config")
BIN = os.path.join(HOME, ".local", "bin")
os.makedirs(BIN)
os.makedirs(os.path.join(HOME, "Work"))
os.makedirs(os.path.join(CFG, OLD))
with open(os.path.join(CFG, OLD, "aliases.conf"), "w") as f:
    f.write("my game = Some Game\n")
OLD_TARGET = os.path.join(W, "apps", OLD, OLD)              # the old hand-made link (to the old file)
os.symlink(OLD_TARGET, os.path.join(BIN, OLD))
ENV = dict(os.environ, HOME=HOME, XDG_CONFIG_HOME=CFG, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
           XDG_CACHE_HOME=os.path.join(HOME, ".cache"), NFUA_COMMON_INSTALL_FENCE=HOME)


def run(*args):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), *args], env=ENV,
                       capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


NEW_CFG = os.path.join(CFG, "nfua", "voice")
rc, out = run()
t.eq(rc, 0, "install runs", out)
t.eq(os.readlink(os.path.join(BIN, "nfua-voice")), os.path.join(ROOT, "nfua-voice"), "nfua-voice -> the client here")
t.eq(os.readlink(os.path.join(BIN, OLD)), OLD_TARGET, "an old command link already there is left alone")
t.ok(os.path.isfile(os.path.join(NEW_CFG, "aliases.conf")), "the old settings folder is copied once")
t.ok(os.path.isfile(os.path.join(NEW_CFG, ".migrated-from")), "the copy says where it came from")
t.ok(os.path.isfile(os.path.join(CFG, OLD, "aliases.conf")), "the old settings folder stays")

with open(os.path.join(NEW_CFG, "aliases.conf"), "a") as f:
    f.write("work = folder:~/Work\n")
rc, out = run()
t.eq(rc, 0, "a second install runs", out)
with open(os.path.join(NEW_CFG, "aliases.conf")) as f:
    t.ok("work" in f.read(), "a second install never copies over the new settings")

rc, out = run("--status")
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and set(st.get("files", {}).values()) == {"installed"}, "--status: every file installed", out)
t.ok(os.path.join(BIN, OLD) not in st.get("files", {}), "--status: no old command recorded by this install", out)
t.eq(st.get("settings"), NEW_CFG, "--status names the new settings folder")

# the client: it resolves to this folder and plans (dry run, no daemon)
env = dict(ENV, NFUA_VOICE_DATA_DIRS=os.path.join(W, "none"), NFUA_VOICE_STEAM_LIBS="", NFUA_VOICE_CONFIG_TEST="1")
r = subprocess.run([os.path.join(BIN, "nfua-voice"), "--plan", "open work"], env=env, capture_output=True, text=True, timeout=60)
plan = json.loads(r.stdout) if r.returncode == 0 else {}
t.eq([a.get("path") for a in plan.get("actions", [])], [os.path.join(HOME, "Work")],
     "the command starts the client here, which reads the new settings", r.stdout + r.stderr)

rc, out = run("--undo")
t.eq(rc, 0, "undo runs", out)
t.ok(not os.path.lexists(os.path.join(BIN, "nfua-voice")), "undo removes nfua-voice")
t.eq(os.readlink(os.path.join(BIN, OLD)), OLD_TARGET, "undo leaves the old command's own link as it was")

# an install from before wave 2c recorded the old command as its link; the coordinator moved it away
# (wave 2b): a new install never makes it again, --status says "retired" (not missing), and --undo
# still puts back the state before the rename (the old hand-made link: that is the undo)
os.unlink(os.path.join(BIN, OLD))
rc, out = run()
t.eq(rc, 0, "install (no old link there)", out)
t.ok(not os.path.lexists(os.path.join(BIN, OLD)), "no old command is created", os.listdir(BIN))
STATE = os.path.join(NEW_CFG, "install-state.json")
with open(STATE) as f:
    state = json.load(f)
state["files"][os.path.join(BIN, OLD)] = {"before": {"kind": "link", "target": OLD_TARGET},
                                          "ours": "link:" + os.path.join(BIN, "nfua-voice")}
with open(STATE, "w") as f:
    json.dump(state, f)
rc, out = run()
t.eq(rc, 0, "a re-install over an older install's record", out)
t.ok(not os.path.lexists(os.path.join(BIN, OLD)), "the moved-away old command is not brought back", os.listdir(BIN))
rc, out = run("--status")
st = json.loads(out) if rc == 0 else {}
t.eq(st.get("files", {}).get(os.path.join(BIN, OLD)), "retired", "--status: the moved-away old command is retired", out)
t.ok("missing" not in st.get("files", {}).values(), "--status reports nothing missing", out)
rc, out = run("--undo")
t.eq(rc, 0, "undo of the older install runs", out)
t.eq(os.readlink(os.path.join(BIN, OLD)), OLD_TARGET, "undo puts the state before the rename back (the old link)")
t.ok(not os.path.lexists(os.path.join(BIN, "nfua-voice")), "undo removes nfua-voice again")
t.ok(not os.path.exists(os.path.join(NEW_CFG, "install-state.json")), "undo leaves no install state")

# settings read before any copy: a Claude session / test never writes the real settings itself
H2 = os.path.join(W, "home2")
os.makedirs(os.path.join(H2, ".config", OLD))
with open(os.path.join(H2, ".config", OLD, "aliases.conf"), "w") as f:
    f.write("stuff = folder:~/Stuff\n")
code = "import wire; print(wire.config_dir())"
r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30,
                   env=dict(os.environ, HOME=H2, XDG_CONFIG_HOME=os.path.join(H2, ".config")))
t.eq(r.stdout.strip(), os.path.join(H2, ".config", OLD), "inside a harness the old folder is read, nothing copied",
     r.stderr)
t.ok(not os.path.exists(os.path.join(H2, ".config", "nfua")), "no new folder was made")
r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30,
                   env=dict(os.environ, HOME=H2, XDG_CONFIG_HOME=os.path.join(H2, ".config"), NFUA_VOICE_CONFIG_TEST="1"))
t.eq(r.stdout.strip(), os.path.join(H2, ".config", "nfua", "voice"), "a start that may write copies the folder once",
     r.stderr)
r2 = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30,
                    env=dict(os.environ, HOME=H2, XDG_CONFIG_HOME=os.path.join(H2, ".config"), NFUA_VOICE_CONFIG_TEST="1"))
t.eq(r2.stdout.strip(), os.path.join(H2, ".config", "nfua", "voice"), "the second start uses the copy")

# step 15: the shared speech engine's venv is found first
shared = os.path.join(H2, ".local", "share", "nfua", "speech", "venv", "bin")
os.makedirs(shared)
open(os.path.join(shared, "python"), "w").close()
r = subprocess.run([sys.executable, "-c", "import wire; print(wire.whisper_python())"], cwd=ROOT, capture_output=True,
                   text=True, timeout=30, env=dict(os.environ, HOME=H2, XDG_DATA_HOME=os.path.join(H2, ".local", "share")))
t.eq(r.stdout.strip(), os.path.join(shared, "python"), "the shared speech engine's venv comes first", r.stderr)

for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    e_real = {"PATH": "/usr/bin:/bin", "HOME": restart.real_home(), marker: "1",
              "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
    for extra_args in ([], ["--undo"]):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), *extra_args],
                           env=e_real, capture_output=True, text=True, timeout=30)
        t.eq(r.returncode, 3, "install.py %s refused on real HOME under %s" % (extra_args, marker), r.stderr)
    e_cli = {"PATH": "/usr/bin:/bin", "HOME": H2, marker: "1",
             "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
    for flag in ("--toggle", "--listen-once"):
        r = subprocess.run([os.path.join(ROOT, "nfua-voice"), flag],
                           env=e_cli, capture_output=True, text=True, timeout=30)
        t.eq(r.returncode, 2, "nfua-voice %s refused under %s" % (flag, marker), r.stderr)

t.eq(real_state(), before_real, "the real ~/.local/bin is unchanged")
shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
