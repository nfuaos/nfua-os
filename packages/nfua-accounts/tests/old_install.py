"""A stand-in of the live state from before the rename, in the test's throwaway HOME: the user part
installed under the OLD name (command, three menu entries, icons, recorded in the old settings
folder's install-state.json, as the old install.py did), the old settings folder with settings and
a change journal, the old data folder with the helper's manifest. Run by tests/install_test.sh.

    python3 tests/old_install.py OLDNAME
"""
import json
import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import installer  # noqa: E402

old = sys.argv[1]
home = os.path.realpath(os.path.expanduser("~"))
if home == os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir) or not os.environ.get("W"):
    sys.exit("old_install: refusing: not in the harness's throwaway HOME")
cfg = os.path.join(installer.config_home(), old)
os.makedirs(cfg, exist_ok=True)
i = installer.Installer(old, state_file=os.path.join(cfg, "install-state.json"), fence=home, quiet=True)
i.launcher(old, ["/usr/bin/python3", "/nonexistent/old/run.py"])
for name, args in ((old, ""), (old + "-netplwiz", " --netplwiz"), (old + "-lusrmgr", " --lusrmgr")):
    i.desktop_entry(name, Name="User Accounts", Exec=i.bin(old) + args, Icon=old, StartupWMClass=old)
for size in (16, 22, 24, 32, 48, 64, 96, 128, 256):
    i.icon_bytes(old, size, b"old icon %d" % size)
i.state.setdefault("files", {})
i._save()                                  # no cache refresh needed for a stand-in
with open(os.path.join(cfg, "settings.json"), "w") as f:
    json.dump({"theme": "light"}, f)
with open(os.path.join(cfg, "journal.json"), "w") as f:
    json.dump([], f)
mine = i.applications(old + "-mine")        # a file of the user's that no install made
with open(mine, "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Mine\nExec=true\n")
data = os.path.join(installer.data_home(), old)
os.makedirs(data, exist_ok=True)
with open(os.path.join(data, "install-root.json"), "w") as f:
    json.dump({"files": {}, "state_created": False}, f)
print("old_install: %s installed in %s" % (old, home))
