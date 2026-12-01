#!/usr/bin/env python3
"""No GUI: the storage layer in a throwaway HOME (backup once, atomic, line-exact ini edits)."""
import json
import os
import stat
import sys
import tempfile

tmp = tempfile.mkdtemp(prefix="w10s-store-")
os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", XDG_DATA_HOME=tmp + "/.local/share")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import store  # noqa: E402

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
        print("FAIL", name, extra)


os.makedirs(tmp + "/.config/app")
p = tmp + "/.config/app/config.json"
open(p, "w").write('{\n "a": 1,\n "nest": {"x": true, "keep": [1, 2]},\n "z": "last"\n}\n')
os.chmod(p, 0o600)
store.json_set(p, ["nest", "x"], False)
d = json.load(open(p))
check("json value", d["nest"]["x"] is False)
check("json other keys kept", d["a"] == 1 and d["nest"]["keep"] == [1, 2] and d["z"] == "last")
check("json key order kept", list(d) == ["a", "nest", "z"])
check("mode kept", stat.S_IMODE(os.stat(p).st_mode) == 0o600)
b = os.path.join(store.BACKUP_DIR(), p.strip("/").replace("/", "__"))
check("backup made", os.path.isfile(b))
check("backup is the ORIGINAL", json.load(open(b))["nest"]["x"] is True)
store.json_set(p, "a", 2)
check("backup not overwritten by 2nd write", json.load(open(b))["a"] == 1)
check("no temp files left", [n for n in os.listdir(os.path.dirname(p)) if n.startswith(".win10settings")] == [])
store.json_set(p, ["new", "deep"], 5)
check("nested create", json.load(open(p))["new"] == {"deep": 5})
try:
    store.json_set(tmp + "/.config/app/none.json", "k", 1)
    check("missing file refused without create", False)
except store.Missing:
    pass
store.json_set(tmp + "/.config/app/made.json", "k", 1, create=True)
check("create", json.load(open(tmp + "/.config/app/made.json")) == {"k": 1})
open(tmp + "/.config/app/bad.json", "w").write("{broken")
try:
    store.json_set(tmp + "/.config/app/bad.json", "k", 1, create=True)
    check("broken file never overwritten", False)
except store.Missing:
    check("broken file untouched", open(tmp + "/.config/app/bad.json").read() == "{broken")

ini = tmp + "/.config/app/notifyrc"
orig = "[Applications][a]\nSeen=true\n\n[Applications][b]\nSeen=true\nShowPopups=false\n\n[Notifications]\nPopupTimeout=1000\n"
open(ini, "w").write(orig)
store.ini_set(ini, "Applications][a", "ShowPopups", "false")
t = open(ini).read()
check("ini add in section", t == orig.replace("[Applications][a]\nSeen=true\n", "[Applications][a]\nSeen=true\nShowPopups=false\n"), repr(t))
check("ini get", store.ini_get(ini, "Applications][a", "ShowPopups") == "false")
check("ini remove", store.ini_remove(ini, "Applications][a", "ShowPopups") and open(ini).read() == orig)
check("ini remove absent = False", store.ini_remove(ini, "Applications][a", "ShowPopups") is False)
store.ini_set(ini, "Applications][new", "ShowPopups", "false")
check("ini new section", open(ini).read() == orig + "\n[Applications][new]\nShowPopups=false\n", repr(open(ini).read()))
store.ini_set(ini, "Notifications", "PopupTimeout", "5")
check("ini change", "PopupTimeout=5\n" in open(ini).read() and "1000" not in open(ini).read())

link = tmp + "/.config/app/link.json"
os.symlink(p, link)
store.json_set(link, "a", 9)
check("symlink kept, target written", os.path.islink(link) and json.load(open(p))["a"] == 9)

# ---- AUD-51: advisory <realpath>.lock around json_set preserves peer keys under contention
import fcntl  # noqa: E402
import threading  # noqa: E402
lockp = tmp + "/.config/app/locked.json"
open(lockp, "w").write('{"peer": 1}\n')
store.json_set(lockp, "mine", 2)
check("json_set creates <path>.lock", os.path.isfile(lockp + ".lock"))
check("json_set preserved peer key", json.load(open(lockp)) == {"peer": 1, "mine": 2})

with open(lockp + ".lock", "a+") as lf:
    fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
    done = []

    def writer():
        store.json_set(lockp, "second", 3)
        done.append(True)

    th = threading.Thread(target=writer, daemon=True)
    th.start()
    th.join(0.15)
    blocked = not done
    # Simulate peer updating the JSON while holding the same advisory lock
    open(lockp, "w").write(json.dumps({"peer": 99, "mine": 2}) + "\n")
    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
th.join(5)
d_locked = json.load(open(lockp))
check("json_set blocks on <path>.lock and preserves peer changes after release",
      blocked and done == [True] and d_locked == {"peer": 99, "mine": 2, "second": 3}, (blocked, d_locked))

src = tmp + "/conf.py"
open(src, "w").write("import os\nX = os.getcwd()\nDEFAULTS = {'a': {'b': 3}, 'l': [1]}\nNAME = 'light'\n")
check("py_defaults without running code", store.py_defaults(src) == {"a": {"b": 3}, "l": [1]})
check("py_constant", store.py_constant(src, "NAME") == "light")
check("change log written", os.path.getsize(store.LOG_FILE()) > 0)
check("run never raises", store.run(["/nonexistent/x"])[0] == -1)

# ---- portability (audit 2026-11-19): LUKS / LVM roots, every GPU
import storage  # noqa: E402
disk = {"name": "nvme0n1", "type": "disk", "children": [
    {"name": "p1", "fstype": "vfat", "mountpoints": ["/boot/efi"]},
    {"name": "p2", "fstype": "crypto_LUKS", "children": [
        {"name": "luks", "fstype": "LVM2_member", "children": [
            {"name": "vg-root", "fstype": "ext4", "mountpoints": ["/"]},
            {"name": "vg-swap", "fstype": "swap"}]}]}]}
got = [v["name"] for v in storage._nested(disk) if v.get("fstype") and v["fstype"] not in storage.CONTAINERS]
check("an encrypted LVM root is found inside its partition", got == ["p1", "vg-root"], str(got))
import sysinfo  # noqa: E402
_orig = (sysinfo.command, sysinfo.root, sysinfo.read)
sysinfo.command = lambda key, argv, *a, **k: ('00:02.0 "VGA compatible controller" "Intel Corporation" "Raptor Lake-P [Iris Xe Graphics]"\n'
                                             '01:00.0 "3D controller" "NVIDIA Corporation" "AD107M [GeForce RTX 4060 Max-Q]"\n')
sysinfo.root = lambda p: "/nonexistent-test-root" + p
check("a hybrid laptop: both cards listed", sysinfo.graphics() == "Intel Corporation Raptor Lake-P [Iris Xe Graphics], "
      "NVIDIA Corporation AD107M [GeForce RTX 4060 Max-Q]", sysinfo.graphics())
sysinfo.command, sysinfo.root, sysinfo.read = _orig

import shutil  # noqa: E402
if tmp.startswith(tempfile.gettempdir() + "/w10s-store-"):
    shutil.rmtree(tmp)
print("store: %s" % ("ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
