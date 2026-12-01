"""Install test helper: plant an install made under the OLD name (before the rename), the way the old
install.py left it: launcher, menu entry, icons in 9 sizes, its state file in the old settings folder.
Runs only with a throwaway HOME (the install test's h3); refuses the real one."""
import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import installer  # noqa: E402

if os.path.realpath(os.environ.get("HOME", "/")) == os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir):
    sys.exit("plant_old_install: refusing the real HOME")
old = sys.argv[1]
if "--links" in sys.argv[2:]:
    # what install.py did between phase 2b and wave 2c: the old command a link to the new one, the old
    # entry hidden, recorded in the NEW state file
    import install
    i = install.ins()
    i.link(i.bin(old), i.bin(wire.APP))
    i.desktop_entry(old, Name="Device Manager", Exec=i.bin(wire.APP), Icon=wire.APP, NoDisplay=True)
    sys.exit(0)
i = installer.Installer(old, state_file=os.path.join(installer.config_home(), old, "install-state.json"), quiet=True)
i.launcher(old, ["/usr/bin/python3", "/old/folder/run.py"])
i.desktop_entry(old, Name="Device Manager", Exec=i.bin(old), Icon=old, Terminal=False)
for s in (16, 22, 24, 32, 48, 64, 96, 128, 256):
    i.icon_bytes(old, s, b"old icon %d" % s)
i.finish()
