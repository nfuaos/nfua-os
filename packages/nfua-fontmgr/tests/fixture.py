"""The test world: a private fontconfig that sees only a few copied "system" fonts in the work
folder, the throwaway HOME's own font folder and its own conf.d (where the hidden list goes),
a stand-in dpkg, and a folder of font files to install.

Everything is under $W or the throwaway $HOME. Real font files are only READ (copied from
/usr/share/fonts). Nothing here or in the tests runs fc-cache on anything but the sandbox's
own font folder; fontdb refuses writes into the real home (NFUA_FONTMGR_TEST=1)."""

import os
import pwd
import shutil
import stat
import sys

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SRC = "/usr/share/fonts/truetype"
SYSTEM = {   # copied name: (source, stand-in package)
    "Lato-Regular.ttf": ("lato/Lato-Regular.ttf", "fonts-lato"),
    "Lato-Bold.ttf": ("lato/Lato-Bold.ttf", "fonts-lato"),
    "Lato-Italic.ttf": ("lato/Lato-Italic.ttf", "fonts-lato"),
    "Lato-BoldItalic.ttf": ("lato/Lato-BoldItalic.ttf", "fonts-lato"),
    "DejaVuSans.ttf": ("dejavu/DejaVuSans.ttf", "fonts-dejavu-core"),
    "DejaVuSans-Bold.ttf": ("dejavu/DejaVuSans-Bold.ttf", "fonts-dejavu-core"),
    "DejaVuSerif.ttf": ("dejavu/DejaVuSerif.ttf", "fonts-dejavu-core"),
    "LiberationMono-Regular.ttf": ("liberation/LiberationMono-Regular.ttf", "fonts-liberation"),
    "NotoSansThai-Regular.ttf": ("noto/NotoSansThai-Regular.ttf", "fonts-noto-core"),
}
DOWNLOADS = {   # to install
    "LiberationSerif-Regular.ttf": "liberation/LiberationSerif-Regular.ttf",
    "LiberationSerif-Bold.ttf": "liberation/LiberationSerif-Bold.ttf",
    "LiberationSerif-Italic.ttf": "liberation/LiberationSerif-Italic.ttf",
    "pack/LiberationSans-Regular.ttf": "liberation/LiberationSans-Regular.ttf",
    "pack/sub/LiberationSans-Bold.ttf": "liberation/LiberationSans-Bold.ttf",
    "DejaVuSans.ttf": "dejavu/DejaVuSans.ttf",                # a system font already
    "NotoSansArmenian-Regular.ttf": "noto/NotoSansArmenian-Regular.ttf",
}

CONF = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
 <dir>%(sys)s</dir>
 <dir>%(user)s</dir>
 <cachedir>%(cache)s</cachedir>
 <include ignore_missing="yes">%(confd)s</include>
 <match target="font"><edit mode="assign" name="rgba"><const>none</const></edit></match>
 <match target="font"><edit mode="assign" name="hinting"><bool>true</bool></edit></match>
 <match target="font"><edit mode="assign" name="hintstyle"><const>hintslight</const></edit></match>
 <match target="font"><edit mode="assign" name="antialias"><bool>false</bool></edit></match>
 <alias><family>sans-serif</family><prefer><family>Lato</family></prefer></alias>
</fontconfig>
"""

DPKG = """#!/bin/sh
# stand-in for dpkg -S: answers from the fixture's table, never the real database
[ "$1" = "-S" ] || exit 2
shift
rc=1
for p in "$@"; do
  case "$p" in
%(cases)s
    *) echo "dpkg-query: no path found matching pattern $p" >&2 ;;
  esac
done
exit $rc
"""


def build(W):
    home = os.environ["HOME"]
    if os.path.realpath(home) == os.path.realpath(REAL_HOME):
        sys.exit("FAIL fixture: HOME is the real home")
    sysd = os.path.join(W, "sysfonts")
    dl = os.path.join(W, "downloads")
    os.makedirs(sysd, exist_ok=True)
    cases = []
    for name, (src, pkg) in SYSTEM.items():
        dst = os.path.join(sysd, name)
        if not os.path.exists(dst):
            shutil.copyfile(os.path.join(SRC, src), dst)
        cases.append('    "%s") echo "%s: %s"; rc=0 ;;' % (dst, pkg, dst))
    alias = os.path.join(sysd, "latoi.ttf")        # a second name for one file (as some font packages ship)
    if not os.path.lexists(alias):
        os.symlink("Lato-Italic.ttf", alias)
    cases.append('    "%s") echo "fonts-lato: %s"; rc=0 ;;' % (alias, alias))
    for name, src in DOWNLOADS.items():
        dst = os.path.join(dl, name)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if not os.path.exists(dst):
            shutil.copyfile(os.path.join(SRC, src), dst)
    with open(os.path.join(dl, "broken.ttf"), "w") as f:
        f.write("this is not a font\n")
    with open(os.path.join(dl, "readme.txt"), "w") as f:
        f.write("not a font either\n")
    cache = os.path.join(W, "fc-cache")
    os.makedirs(cache, exist_ok=True)
    conf = os.path.join(W, "fonts.conf")
    with open(conf, "w") as f:
        f.write(CONF % {"sys": sysd, "cache": cache,
                        "user": os.path.join(home, ".local", "share", "fonts"),
                        "confd": os.path.join(home, ".config", "fontconfig", "conf.d")})
    dp = os.path.join(W, "dpkg")
    with open(dp, "w") as f:
        f.write(DPKG % {"cases": "\n".join(cases)})
    os.chmod(dp, os.stat(dp).st_mode | stat.S_IXUSR)
    info = os.path.join(W, "dpkginfo")
    os.makedirs(info, exist_ok=True)
    os.makedirs(os.path.join(home, ".local", "share", "fonts"), exist_ok=True)
    # the user's own fontconfig folder: only what the test writes (a copy of the real one
    # may sit there from the harness; the private FONTCONFIG_FILE decides what is read)
    os.makedirs(os.path.join(home, ".config", "fontconfig", "conf.d"), exist_ok=True)
    roles = os.path.join(W, "font-roles.json")      # the shell's ui font here: Lato (not the harness's desktop font)
    with open(roles, "w") as f:
        f.write('{"ui": "Lato"}\n')
    env = {"NFUA_SHELL_FONT_ROLES_FILE": roles, "FONTCONFIG_FILE": conf, "NFUA_FONTMGR_DPKG": dp, "NFUA_FONTMGR_DPKG_INFO": info,
           "NFUA_FONTMGR_TEST": "1", "NFUA_FONTMGR_LAUNCH_LOG": os.path.join(W, "launched.jsonl"),
           "NFUA_FONTMGR_SERVER": os.path.join(W, "fontmgr.sock"),
           "NFUA_FONTMGR_CONFIG": os.path.join(home, ".config", "nfua-fontmgr", "config.json")}
    os.environ.update(env)
    return {"sys": sysd, "downloads": dl, "conf": conf, "env": env,
            "user": os.path.join(home, ".local", "share", "fonts")}
