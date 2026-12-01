#!/usr/bin/env python3
"""NOT RUN by the suite: a manual picture tool (it lists the real ~/Desktop, so its result
depends on the user's files and is nothing a sweep can judge).
A dress rehearsal with a LOOK-ALIKE of the real desktop (inside tests/hidden.sh):
the sandbox Desktop gets the same names as the real ~/Desktop (launcher files copied, every
other file as an empty stand-in, folders empty), xfdesktop's real icon positions rewritten to
the sandbox paths, the real Qt icon theme settings.  The real folder is only listed and its
launchers read; nothing in it is opened for writing.

    tests/hidden.sh <dir> python3 tests/preview_real.py     ->  <dir>/preview.png, <dir>/preview.json
"""
import json
import os
import shutil
import subprocess
import sys
import time

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
W, HOME, REAL = os.environ["W"], os.environ["HOME"], os.environ["REAL_HOME"]
assert HOME == os.path.join(W, "home")
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
real_desk, desk = os.path.join(REAL, "Desktop"), os.path.join(HOME, "Desktop")
os.makedirs(desk, exist_ok=True)
for n in os.listdir(real_desk):
    src, dst = os.path.join(real_desk, n), os.path.join(desk, n)
    if os.path.lexists(dst):
        continue
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)
    elif os.path.isdir(src):
        os.mkdir(dst)
    elif n.endswith(".desktop") or n == ".hidden":
        shutil.copyfile(src, dst)
        shutil.copymode(src, dst)
    else:
        open(dst, "w").close()
# xfdesktop's positions, with the sandbox's paths
yaml_src = os.path.join(REAL, ".config/xfce4/desktop/icons.screen0.yaml")
yaml_dst = os.path.join(HOME, ".config/xfce4/desktop/icons.screen0.yaml")
os.makedirs(os.path.dirname(yaml_dst), exist_ok=True)
with open(yaml_src) as f:
    text = f.read().replace('"' + real_desk + "/", '"' + desk + "/")
with open(yaml_dst, "w") as f:
    f.write(text)
for d in ("qt6ct",):
    if os.path.isdir(os.path.join(REAL, ".config", d)) and not os.path.exists(os.path.join(HOME, ".config", d)):
        shutil.copytree(os.path.join(REAL, ".config", d), os.path.join(HOME, ".config", d))
os.environ["QT_QPA_PLATFORMTHEME"] = "qt6ct"
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "desktop.py")])
st = None
for _ in range(80):
    out = subprocess.run([sys.executable, os.path.join(ROOT, "desktop.py"), "--status"], capture_output=True, text=True).stdout
    if out.startswith("{") and json.loads(out).get("running"):
        st = json.loads(out)
        if len(st["items"]) > 3:
            break
    time.sleep(0.2)
time.sleep(2.5)                                    # thumbnails, launcher icons
out = subprocess.run([sys.executable, os.path.join(ROOT, "desktop.py"), "--status"], capture_output=True, text=True).stdout
open(os.path.join(W, "preview.json"), "w").write(out)
subprocess.run([sys.executable, os.path.join(ROOT, "tests", "shot.py"), os.path.join(W, "preview.png")])
subprocess.run([sys.executable, os.path.join(ROOT, "desktop.py"), "--quit"])
p.wait(timeout=10)
st = json.loads(out)
for i in st["items"]:
    print("%-58s %-8s %s" % (i["id"][:58], i["cell"], i["lines"]))
print("twins", st["twins"], "| health", st["health"])
