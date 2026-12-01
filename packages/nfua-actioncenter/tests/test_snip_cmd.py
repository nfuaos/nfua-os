"""The Screen snip tile's command (M3 W-FIX f): the package's `nfua-snip` (/usr/bin on NFUA OS) is looked up
before this PC's `snip` (~/.local/bin/snip -> the snip checkout); with neither, the old fallback
~/.local/bin/snip. Stand-in PATH folders and a throwaway HOME; this PC's real PATH is only read.

    tests/all.sh   (section snip-cmd)"""
import common
from common import check
import os
import shutil
import stat
import sys

import tiles as T  # noqa: E402

check(T.SNIP_NAMES == ("nfua-snip", "snip"), "the tile asks for nfua-snip first, then snip", T.SNIP_NAMES)


def tool(folder, name):
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    return p


top = os.path.join(common.TMP, "snipcmd")
home = os.path.join(top, "home")
usr = os.path.join(top, "usr-bin")
local = os.path.join(home, ".local", "bin")
os.makedirs(home, exist_ok=True)
env = {"HOME": home, "PATH": usr}

dev = tool(local, "snip")                                    # a development PC: only ~/.local/bin/snip
check(T.app_cmd_first(T.SNIP_NAMES, environ=env) == [dev], "only snip installed (this PC's kind): the tile runs snip",
      T.app_cmd_first(T.SNIP_NAMES, environ=env))
pkg = tool(usr, "nfua-snip")                                 # the package's wrapper as well
check(T.app_cmd_first(T.SNIP_NAMES, environ=env) == [pkg], "nfua-snip installed too: the package's command wins",
      T.app_cmd_first(T.SNIP_NAMES, environ=env))
os.remove(dev)
check(T.app_cmd_first(T.SNIP_NAMES, environ=env) == [pkg], "NFUA OS (only /usr/bin/nfua-snip): the tile runs nfua-snip")
check(T.app_cmd_first(T.SNIP_NAMES, "--x", environ=env) == [pkg, "--x"], "arguments follow the command")
os.remove(pkg)
got = T.app_cmd_first(T.SNIP_NAMES, environ=env)
check(len(got) == 1 and got[0].endswith(os.path.join(".local", "bin", "snip")),
      "neither installed: the old fallback ~/.local/bin/snip", got)

# this PC (its real PATH and ~/.local/bin, read only): the same command as the old lookup (app_cmd("snip"))
import pwd  # noqa: E402
real = {"HOME": pwd.getpwuid(os.getuid()).pw_dir, "PATH": os.environ.get("PATH", "")}
from nfua_common import apps  # noqa: E402
if apps.command("nfua-snip", environ=real) is None:
    check(T.app_cmd_first(T.SNIP_NAMES, environ=real) == (apps.run_args("snip", environ=real)
                                                            or [os.path.join(T.BIN, "snip")]),
          "this PC (no nfua-snip): the tile's command is the one the old lookup gave")
else:
    print("NOTE this PC has an nfua-snip command: the tile now runs it (the package's or a renamed snip)")
shutil.rmtree(top, ignore_errors=True)
sys.exit(common.done("snip command"))
