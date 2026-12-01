"""The stand-in world for window tests (inside nfua_hidden: private screen, private session bus,
throwaway HOME): the helper + hostnamed + systemd stand-ins on private buses, a throwaway root,
stand-in tools (xfconf-query, nfua-fonts, nfua-devmgr, nfua-desktop, xfce4-session-logout,
nfua-accounts), fake environment.d files in the sandbox home, a smb.conf. Import it first."""

import json
import os
import pwd
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
HOME = os.environ["HOME"]
if os.path.realpath(HOME) == os.path.realpath(REAL_HOME):
    sys.exit("FAIL the harness HOME is the real home")

import fixture                                          # noqa: E402

W = os.environ["W"]
BEFORE = fixture.host_checks()
FX = fixture.start(os.path.join(W, "sp"), stop_pid=os.getpid())
os.environ.update(FX.env)
STATE = os.path.join(W, "tools-state")
os.makedirs(STATE, exist_ok=True)
os.environ["NFUA_SP_TOOLS_STATE"] = STATE
os.environ["NFUA_SYSPROP_TOOLS_DIR"] = os.path.join(HERE, "bin")
os.makedirs(os.path.join(FX.root, "etc", "samba"), exist_ok=True)
with open(os.path.join(FX.root, "etc", "samba", "smb.conf"), "w") as f:
    f.write("[global]\n   workgroup = WORKGROUP\n   server string = %h server (Samba, Ubuntu)\n[printers]\n   workgroup = NOT\n")
ENVD = os.path.join(HOME, ".config", "environment.d")
os.makedirs(ENVD, exist_ok=True)
with open(os.path.join(ENVD, "fps-limit.conf"), "w") as f:
    f.write("DXVK_FRAME_RATE=156\nVKD3D_FRAME_RATE=156\n")
with open(os.path.join(ENVD, "shader-cache.conf"), "w") as f:
    f.write("# Bigger shader cache (test copy)\n__GL_SHADER_DISK_CACHE_SIZE=10737418240\n"
            "__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1\n")
os.makedirs(os.path.join(HOME, ".config", "nfua", "sysprop"), exist_ok=True)
shutil.copy(os.path.join(HERE, "fixtures", "backups.json"), os.path.join(HOME, ".config", "nfua", "sysprop"))
DESK = os.path.join(HOME, ".config", "nfua", "desktop")
os.makedirs(DESK, exist_ok=True)
with open(os.path.join(DESK, "config.json"), "w") as f:
    json.dump({"label": {"font": "Arial", "shadow": True, "lines": 2}, "thumbnails": True, "auto_arrange": False}, f)
os.environ.setdefault("XCURSOR_THEME", "Windows10-cursors")
os.environ.setdefault("XCURSOR_SIZE", "60")


def tool_calls(tool=None):
    try:
        with open(os.path.join(STATE, "calls.jsonl")) as f:
            rows = [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []
    return [r for r in rows if tool is None or r["tool"] == tool]


def rd(rel):
    with open(os.path.join(FX.root, rel.lstrip("/"))) as f:
        return f.read()


def finish(t):
    FX.stop()
    t.eq(fixture.host_checks(), BEFORE, "the real /etc, /boot, ~/.config/environment.d and ~/.xsessionrc did not change")
    shutil.rmtree(os.path.join(W, "sp"), ignore_errors=True)
