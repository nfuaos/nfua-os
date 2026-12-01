"""install.py in a throwaway home (fenced): the new command, no old command created (an old link left alone,
a retired one from an older install not reported missing), a
second install, --status and the exact --undo. The real home is never written (checked)."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

from nfua_common import apps, restart  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate install")
REAL_BIN = os.path.join(restart.real_home(), ".local", "bin")


def real_state():
    out = {}
    for n in apps.names("nfua-dictate", "command"):
        p = os.path.join(REAL_BIN, n)
        out[n] = os.readlink(p) if os.path.islink(p) else os.path.exists(p)
    return out


before_real = real_state()
OLDS = apps.names("nfua-dictate", "command")[1:]
t.ok(OLDS, "the transition table knows the old command name", OLDS)
OLD = OLDS[0] if OLDS else "old-dictate"

W = tempfile.mkdtemp(prefix="nfua-dictate-install-")
HOME = os.path.join(W, "home")
BIN = os.path.join(HOME, ".local", "bin")
os.makedirs(BIN)
OLD_TARGET = os.path.join(W, "apps", OLD, OLD)              # the old hand-made link (to the old file)
os.symlink(OLD_TARGET, os.path.join(BIN, OLD))
ENV = dict(os.environ, HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"),
           XDG_DATA_HOME=os.path.join(HOME, ".local", "share"), XDG_CACHE_HOME=os.path.join(HOME, ".cache"),
           NFUA_COMMON_INSTALL_FENCE=HOME)


def run(*args):
    r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py"), *args], env=ENV,
                       capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


rc, out = run()
t.eq(rc, 0, "install runs", out)
t.eq(os.readlink(os.path.join(BIN, "nfua-dictate")), os.path.join(ROOT, "nfua-dictate"),
     "nfua-dictate -> the client here")
t.eq(os.readlink(os.path.join(BIN, OLD)), OLD_TARGET, "an old command link already there is left alone")
rc, out = run()
t.eq(rc, 0, "a second install runs", out)
rc, out = run("--status")
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and set(st.get("files", {}).values()) == {"installed"}, "--status: every file installed", out)
t.ok(os.path.join(BIN, OLD) not in st.get("files", {}), "--status: no old command recorded by this install", out)
t.eq(st.get("venv_python"), os.path.join(ROOT, ".venv", "bin", "python"), "--status names this folder's venv")

# the client: it resolves to this folder (no daemon: --status of a test socket)
env = dict(ENV, NFUA_DICTATE_SOCK=os.path.join(W, "none.sock"))
r = subprocess.run([os.path.join(BIN, "nfua-dictate"), "--status"], env=env, capture_output=True, text=True, timeout=30)
try:
    st = json.loads(r.stdout)
except ValueError:
    st = {}
t.ok(r.returncode == 0 and st.get("daemon") == {"ok": False, "running": False} and "settings" in st,
     "the command starts the client here (settings; no daemon on its socket)", (r.returncode, r.stdout[:200], r.stderr))

rc, out = run("--undo")
t.eq(rc, 0, "undo runs", out)
t.ok(not os.path.lexists(os.path.join(BIN, "nfua-dictate")), "undo removes nfua-dictate")
t.eq(os.readlink(os.path.join(BIN, OLD)), OLD_TARGET, "undo leaves the old command's own link as it was")

# an install from before wave 2c recorded the old command as its link; the coordinator moved it away
# (wave 2b): a new install never makes it again, --status says "retired" (not missing), and --undo
# still puts back the state before the rename (the old hand-made link: that is the undo)
os.unlink(os.path.join(BIN, OLD))
rc, out = run()
t.eq(rc, 0, "install (no old link there)", out)
t.ok(not os.path.lexists(os.path.join(BIN, OLD)), "no old command is created", os.listdir(BIN))
STATE = os.path.join(HOME, ".config", "nfua", "dictate", "install-state.json")
with open(STATE) as f:
    state = json.load(f)
state["files"][os.path.join(BIN, OLD)] = {"before": {"kind": "link", "target": OLD_TARGET},
                                          "ours": "link:" + os.path.join(BIN, "nfua-dictate")}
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
t.ok(not os.path.lexists(os.path.join(BIN, "nfua-dictate")), "undo removes nfua-dictate again")
t.ok(not os.path.exists(os.path.join(HOME, ".config", "nfua", "dictate", "install-state.json")),
     "undo leaves no install state")

# step 15: the shared speech engine's install: planned steps; never run from a Claude session / harness
r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py"), "--speech-engine", "--cpu", "--plan"],
                   env=ENV, capture_output=True, text=True, timeout=60)
plan = json.loads(r.stdout) if r.returncode == 0 else []
venv = os.path.join(HOME, ".local", "share", "nfua", "speech", "venv")
t.ok(plan and plan[0]["argv"][-1] == venv and not any("nvidia" in " ".join(x["argv"]) for x in plan)
     and any("download_model" in " ".join(x["argv"]) for x in plan),
     "--plan: a venv in ~/.local/share/nfua/speech, CPU only without CUDA wheels, the models", r.stdout[:300] + r.stderr)
r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py"), "--speech-engine", "--plan"],
                   env=dict(ENV, PATH=ENV["PATH"]), capture_output=True, text=True, timeout=60)
r2 = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py"), "--speech-engine", "--cpu"],
                    env=ENV, capture_output=True, text=True, timeout=60)
t.ok(r2.returncode == 1 and "run it yourself" in r2.stderr and not os.path.exists(venv),
     "the real install (downloads) is refused inside a harness; nothing made", r2.stderr)
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    e_m = {k: v for k, v in ENV.items() if k != "NFUA_HARNESS"}
    e_m[marker] = "1"
    r_m = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py"), "--speech-engine", "--cpu"],
                         env=e_m, capture_output=True, text=True, timeout=60)
    t.ok(r_m.returncode == 1 and "run it yourself" in r_m.stderr,
         "--speech-engine refused under %s" % marker, r_m.stderr)
os.makedirs(os.path.join(venv, "bin"))
open(os.path.join(venv, "bin", "python"), "w").close()
r = subprocess.run(["/usr/bin/python3", "-c", "import wire; print(wire.venv_python())"], cwd=ROOT, env=ENV,
                   capture_output=True, text=True, timeout=30)
t.eq(r.stdout.strip(), os.path.join(venv, "bin", "python"), "a shared engine venv is used first", r.stderr)

# the CUDA wheels only when NVIDIA's driver drives a card, never on a stale /dev/nvidiactl + nvidia-smi (audit H-19)
GROOT = os.path.join(W, "gpu-root")
SMI = os.path.join(W, "smi-bin")
os.makedirs(os.path.join(GROOT, "dev"))
open(os.path.join(GROOT, "dev", "nvidiactl"), "w").close()
os.makedirs(os.path.join(GROOT, "sys", "class", "drm"))
os.makedirs(SMI)
with open(os.path.join(SMI, "nvidia-smi"), "w") as f:
    f.write("#!/bin/sh\nexit 9\n")
os.chmod(os.path.join(SMI, "nvidia-smi"), 0o755)


def cuda_planned():
    r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "install.py"), "--speech-engine", "--plan"],
                       env=dict(ENV, NFUA_GPU_ROOT=GROOT, PATH=SMI + os.pathsep + ENV["PATH"]),
                       capture_output=True, text=True, timeout=60)
    steps = json.loads(r.stdout) if r.returncode == 0 else []
    return bool(steps) and any("nvidia-cublas-cu12" in " ".join(x["argv"]) for x in steps), r.stderr


got, err = cuda_planned()
t.eq(got, False, "stale /dev/nvidiactl + an nvidia-smi on PATH, no NVIDIA card: CPU only, no CUDA wheels", err)
os.makedirs(os.path.join(GROOT, "proc", "driver", "nvidia", "gpus", "0000:01:00.0"))
got, err = cuda_planned()
t.eq(got, True, "an entry in /proc/driver/nvidia/gpus: the CUDA wheels", err)
shutil.rmtree(os.path.join(GROOT, "proc"))
card = os.path.join(GROOT, "sys", "class", "drm", "card0", "device")
os.makedirs(os.path.join(GROOT, "sys", "bus", "pci", "drivers", "nvidia"))
os.makedirs(card)
with open(os.path.join(card, "vendor"), "w") as f:
    f.write("0x10de\n")
os.symlink("../../../../bus/pci/drivers/nvidia", os.path.join(card, "driver"))
got, err = cuda_planned()
t.eq(got, True, "a 0x10de card bound to nvidia: the CUDA wheels", err)

t.eq(real_state(), before_real, "the real ~/.local/bin is unchanged")
shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
