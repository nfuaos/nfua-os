"""Shared parts of the setup tests: the stand-in compatibility tool / bwrap / gio / polkit wired
into a fixture tree, and synthetic setup files with a payload (see standin_setup.py)."""
import json
import os
import sys

import fixtures
import pebuild as B

HERE = os.path.dirname(os.path.realpath(__file__))
STANDIN = os.path.join(HERE, "standin_setup.py")


def wrapper(path, which):
    fixtures.write(path, "#!/bin/sh\nNFUA_STANDIN_ARGV0=\"$0\" exec %s '%s' %s \"$@\"\n" % (sys.executable, STANDIN,
                                                                                          which), 0o755)


def wire(P, tool_name="GE-Proton10-99"):
    """The stand-in tool (newest GE-Proton of the tree) and the stand-in programs on PATH."""
    tool = os.path.join(P["steam"], "compatibilitytools.d", tool_name)
    fixtures.write(os.path.join(tool, "compatibilitytool.vdf"), fixtures.kv({"compatibilitytools": {"compat_tools": {
        tool_name: {"install_path": ".", "display_name": tool_name, "from_oslist": "windows",
                    "to_oslist": "linux"}}}}))
    wrapper(os.path.join(tool, "proton"), "proton")
    for name in ("bwrap", "gio", "pkaction", "pkcheck"):
        wrapper(os.path.join(P["bin"], name), name)
    home = os.path.expanduser("~")
    for d in ("Desktop", "Downloads"):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    return tool


def exe(bits=32, product=None, pad=0, icon=True, console=False):
    return {"pe": {"bits": bits, "version": {"ProductName": product} if product else None, "pad": pad,
                   "icon": icon, "console": console}}


def setup_file(folder, name, kind, files, company=None, **extra):
    """A fake setup of kind inno / gog / nsis / msi / own with a payload of files."""
    over = {"inno": B.INNO_OVERLAY, "gog": B.INNO_OVERLAY, "nsis": B.NSIS_OVERLAY}.get(kind, b"")
    pl = dict(extra, files=files)
    version = {"ProductName": name}
    if company:
        version["CompanyName"] = company
    if kind == "gog":
        version["CompanyName"] = "GOG.com"
    if kind == "msi":
        data = B.msi({3: name, 4: company or ""}) + B.payload(pl)
    else:
        data = B.pe(32, version, overlay=over + B.payload(pl))
    fname = {"own": "%s_setup.exe", "msi": "%s.msi"}.get(kind, "setup_%s.exe") % name.lower().replace(" ", "_")
    os.makedirs(folder, exist_ok=True)
    return B.write(os.path.join(folder, fname), data)


def calls(path, prog=None):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("{"):
                    d = json.loads(line)
                    if prog is None or d.get("prog") == prog:
                        out.append(d)
    except OSError:
        pass
    return out
